"""Shows what Sonora is playing on your Discord profile ("Listening to ..."), like Spotify does.

It talks only to the Discord app on this PC, through the local pipe Discord opens for this
(\\\\.\\pipe\\discord-ipc-0). Nothing goes over the internet from Sonora; Discord itself shares
the status with your friends. Turn it on or off in Sonora (Look > Show on Discord).

Discord needs an "application" to show the status under: make one named Sonora at
https://discord.com/developers/applications and put its Application ID in discord.json in
Sonora's data folder ({"clientId": "123..."}), or in DISCORD_CLIENT_ID below."""
import ctypes
import json
import msvcrt
import os
import struct
import threading
import time
import uuid
from ctypes import wintypes

DISCORD_CLIENT_ID = ""
PIPE = r"\\.\pipe\discord-ipc-{}"   # the Discord app's local connection (0-9: one per running copy of Discord)
_kernel32 = ctypes.windll.kernel32
_kernel32.PeekNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                    ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
_connected = False


def status(data_dir):
    for _ in range(10):
        try:
            return {"configured": bool(_client_id(data_dir)), "connected": _connected}
        except _Busy:
            time.sleep(0.05)
    return {"configured": True, "connected": _connected}


class _Pipe:
    def __init__(self, client_id):
        self.f = None
        for i in range(10):
            try:
                self.f = open(PIPE.format(i), "r+b", buffering=0)
                break
            except OSError:
                continue
        if not self.f:
            raise OSError("Discord isn't running")
        try:
            self.send(0, {"v": 1, "client_id": client_id})   # handshake; Discord answers with READY
            op, reply = self.recv()
        except Exception:
            self.close()   # (never leave a half-open connection behind)
            raise
        if reply.get("evt") != "READY":
            self.close()
            raise OSError(f"Discord said no: {reply.get('data', reply)}")

    def send(self, op, payload):
        data = json.dumps(payload).encode()
        self.f.write(struct.pack("<II", op, len(data)) + data)

    def recv(self):
        """The next message from Discord. Answers Discord's pings along the way (unanswered, Discord drops the
        connection), and treats Discord closing the connection as an error."""
        while True:
            op, n = struct.unpack("<II", self._read(8))
            payload = json.loads(self._read(n) or b"{}")
            if op == 3:     # PING
                self.send(4, payload)   # PONG
                continue
            if op == 2:     # CLOSE
                raise OSError(f"Discord closed the connection: {payload.get('message') or payload}")
            return op, payload

    def _read(self, n, timeout=10):
        """Exactly n bytes, waiting at most `timeout` seconds. Only reads what Discord has already sent (a plain
        read would wait forever if Discord never answers, and Discord status would quietly stop for good)."""
        out, deadline = b"", time.time() + timeout
        handle = msvcrt.get_osfhandle(self.f.fileno())
        while len(out) < n:
            waiting = wintypes.DWORD(0)
            if not _kernel32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(waiting), None):
                raise OSError("Discord closed the connection")
            if waiting.value:
                chunk = self.f.read(min(waiting.value, n - len(out)))
                if not chunk:
                    raise OSError("Discord closed the connection")
                out += chunk
            elif time.time() > deadline:
                raise OSError("Discord didn't answer")
            else:
                time.sleep(0.02)
        return out

    def activity(self, act):
        nonce = str(uuid.uuid4())
        self.send(1, {"cmd": "SET_ACTIVITY", "args": {"pid": os.getpid(), "activity": act}, "nonce": nonce})
        while True:   # the answer to this request (skipping any other message Discord sends meanwhile)
            op, reply = self.recv()
            if reply.get("nonce") == nonce:
                break
        if reply.get("evt") == "ERROR":
            raise ValueError(reply.get("data"))

    def close(self):
        try:
            self.f.close()
        except Exception:
            pass


class _Busy(Exception):
    """A settings file is being saved this instant (Windows refuses to open it meanwhile): check again next time."""


def _client_id(data_dir):
    try:
        return str(json.loads((data_dir / "discord.json").read_text(encoding="utf-8")).get("clientId", "")).strip()
    except PermissionError:
        raise _Busy() from None
    except (OSError, ValueError, AttributeError):
        return DISCORD_CLIENT_ID


def _enabled(settings_file):
    try:
        return json.loads(json.loads(settings_file.read_text(encoding="utf-8")).get("discord", "false")) is True
    except PermissionError:
        raise _Busy() from None
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def _short(s, fallback="Sonora"):
    s = " ".join(str(s or "").split())[:128] or fallback   # Discord wants 2-128 characters, not just spaces
    return s if len(s) >= 2 else s + "\u2009"   # (a thin space makes a 1-letter name long enough)


def _activity(want, full=True):
    """The "Listening to <song>" status. full=False leaves out the extras (cover, end time, display style), for
    when Discord turns the full one down."""
    act = {"type": 2, "details": _short(want["title"], "Unknown song"), "state": _short(want["artist"], "Unknown artist"),
           "timestamps": {"start": int(want["start"] * 1000)}}
    if full:
        act["status_display_type"] = 2   # show the song (not "Sonora") in the member list
        if want["dur"] and want["dur"] > 0:
            act["timestamps"]["end"] = int((want["start"] + want["dur"]) * 1000)
        if want["image"].startswith("https://") and len(want["image"]) <= 256:
            act["assets"] = {"large_image": want["image"], "large_text": _short(want["album"] or want["title"])}
    return act


def start(now_playing, data_dir, settings_file):
    """Runs in the background for as long as Sonora does."""
    def loop():
        global _connected
        pipe, sent, retry_at = None, None, 0
        while True:
            time.sleep(2)
            try:
                client_id = _client_id(data_dir)
                on = bool(client_id) and _enabled(settings_file)
                if not on:
                    if pipe:   # turned off: closing the connection removes the status
                        pipe.close()
                        pipe, sent = None, None
                    continue
                if pipe is None:
                    if time.time() < retry_at:
                        continue
                    pipe, sent = _Pipe(client_id), None
                np = now_playing()
                want = None
                if np.get("open") and np.get("playing") and np.get("title"):
                    want = {"title": np["title"], "artist": np.get("artist", ""), "image": np.get("image", ""),
                            "album": np.get("album", ""), "start": time.time() - (np.get("position") or 0),
                            "dur": np.get("duration") or 0}
                if want == sent or (want and sent and all(want[k] == sent[k] for k in ("title", "artist", "image"))
                                    and abs(want["start"] - sent["start"]) < 3):
                    continue
                if want is None:
                    pipe.activity(None)   # paused or closed: clear the status, like Spotify
                else:
                    try:
                        pipe.activity(_activity(want))
                    except ValueError as e:   # Discord turned it down: say what, and show the simple version instead
                        print("Discord status: Discord turned down", {k: want[k] for k in ("title", "artist", "image")},
                              "-", e, "- showing it without the cover and end time")
                        pipe.activity(_activity(want, full=False))
                sent = want
            except _Busy:
                pass   # keep everything as it is until the next check
            except (OSError, ValueError) as e:
                if pipe or "isn't running" not in str(e):
                    print("Discord status:", e)
                if pipe:
                    pipe.close()
                pipe, sent, retry_at = None, None, time.time() + 15   # try again in a bit (e.g. Discord opens later)
            except Exception as e:
                print("Discord status:", e)
            finally:
                _connected = pipe is not None

    threading.Thread(target=loop, daemon=True, name="discord-status").start()
