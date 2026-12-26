"""Remote control: the Stream Deck plugin, the taskbar buttons and the mini player send commands to the
Sonora window that's playing, and read what it's playing."""
import threading
import time


FOCUS_HANDLER = None   # set by the desktop app (app.py) to show its window
MINI_HANDLER = None    # set by the desktop app: open (True), close (False) or toggle ("toggle") the mini player,
                       # or resize it ("tall" while choosing a playlist, "short")

# ---------- Remote control (e.g. the separate Stream Deck plugin) ----------
# POST /api/control {"action": "next"}       -> passed to the Sonora window that's playing
# GET  /api/nowplaying                        -> title, artist, cover, playing, volume, position...
# Each open Sonora window listens on /api/control/events and reports what it's playing.
CONTROL_ACTIONS = {"playpause", "play", "pause", "next", "prev", "prevtrack", "volume", "volup", "voldown", "mute",
                   "seek", "seekto", "shuffle", "repeat", "radio", "video", "fullscreen", "savesong", "like"}
_control_clients = {}              # window id -> queue of commands for it
_control_lock = threading.Lock()
_now_playing = {}                  # last report from a window, plus "client" and "at"
_viz = {"bands": [], "at": 0.0, "subscribers": 0}   # visualizer levels, sent only while a remote shows them


def _broadcast(msg):
    """Tell every open Sonora window something (e.g. start or stop sending visualizer levels)."""
    with _control_lock:
        queues = list(_control_clients.values())
    for q in queues:
        q.put(msg)


def control(action, value=None):
    if action not in CONTROL_ACTIONS:
        raise ValueError("unknown action")
    with _control_lock:
        target = _now_playing.get("client") if _now_playing.get("client") in _control_clients else None
        if target is None and _control_clients:
            target = list(_control_clients)[-1]   # the most recently opened window
        q = _control_clients.get(target)
    if not q:
        raise RuntimeError("Sonora isn't open")
    q.put({"action": action, "value": value})
    return {"ok": True}


def now_playing():
    np = dict(_now_playing)
    if np.get("playing") and np.get("at"):   # move the position on by the time since the last report
        np["position"] = min(np.get("duration") or 1e9, (np.get("position") or 0) + time.time() - np["at"])
    np.pop("at", None)
    np["open"] = bool(_control_clients)
    return np
