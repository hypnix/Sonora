"""Sonora's local server: plays your Spotify playlists (and anything on YouTube) through YouTube.

Run:  python server.py   then open http://localhost:8765   (the desktop app, app.py, runs this for you)
Needs the packages in requirements.txt (yt-dlp for audio, search and downloads; mutagen for tags).

Only this PC can reach it: it listens on 127.0.0.1, answers only requests addressed to localhost /
127.0.0.1, refuses requests that web pages from other sites send to it, and its API answers only requests that
carry Sonora's key (kept in the data folder, which other Windows accounts can't read). See Handler._allowed.
"""
import datetime
import hmac
import json
import pathlib
import queue
import os
import random
import re
import secrets
import shutil
import socket
import sys
import threading
import time
import urllib.parse
import urllib.error
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 8765
ROOT = Path(__file__).parent
STATIC = ROOT / "static"
# Your data lives in a local folder that OneDrive doesn't sync (this app's folder is on the Desktop,
# which OneDrive uploads every time a file changes, and the queue and match files change constantly).
LOCAL_APPDATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
DATA_DIR = LOCAL_APPDATA / "Sonora"
OLD_DATA_DIR = LOCAL_APPDATA / "Playlist Queue"   # the app's name before it became Sonora
CACHE_FILE = DATA_DIR / "yt_cache.json"
STATE_FILE = DATA_DIR / "queue_state.json"
PLAYLISTS_FILE = DATA_DIR / "playlists.json"
PROFILE_FILE = DATA_DIR / "profile.json"
FOCUS_HANDLER = None   # set by the desktop app (app.py) to show its window
MINI_HANDLER = None    # set by the desktop app: open (True), close (False) or toggle ("toggle") the mini player,
                       # or resize it ("tall" while choosing a playlist, "short")

# ---------- Remote control (e.g. the separate Stream Deck plugin) ----------
# POST /api/control {"action": "next"}       -> passed to the Sonora window that's playing
# GET  /api/nowplaying                        -> title, artist, cover, playing, volume, position...
# Each open Sonora window listens on /api/control/events and reports what it's playing.
CONTROL_ACTIONS = {"playpause", "play", "pause", "next", "prev", "prevtrack", "volume", "volup", "voldown", "mute",
                   "seek", "seekto", "shuffle", "repeat", "radio", "video", "fullscreen", "savesong"}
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


SETTINGS_FILE = DATA_DIR / "browser_settings.json"  # the browser version's settings, so the desktop app can copy them
LIBRARY_FILE = DATA_DIR / "library.json"  # pinned playlists, and songs you added to Spotify playlists here
LISTENS_FILE = DATA_DIR / "listens.jsonl"  # your listening history (one line per song you played), for Wrapped
PLAYLIST_CACHE = DATA_DIR / "cache"  # copies of Spotify playlists, so ones you've opened before load instantly
DATA_FILES = ("yt_cache.json", "queue_state.json", "playlists.json", "profile.json", "listens.jsonl", "cache", "library.json")
PAGE_SIZE = 1000  # Spotify happily returns 1000 playlist songs per request

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9",
}

_cache_lock = threading.Lock()
_state_lock = threading.Lock()
_settings_lock = threading.Lock()
_state_mem = {"state": None, "dirty": False, "timer": None}   # the queue, kept in memory; written to disk shortly after changes


# ---------- Data files (shared by everything below) ----------

_file_locks = {}
_file_locks_lock = threading.Lock()


def _file_lock(path):
    """One lock per data file, held while reading or replacing it: on Windows a file can't be replaced while
    it's open, and can't be opened while it's being replaced."""
    with _file_locks_lock:
        return _file_locks.setdefault(str(path), threading.RLock())


def _retry(fn, tries=8):
    """Windows briefly refuses a file that something outside Sonora has open (antivirus, backup or search
    indexing tools): wait a moment and try again, for up to about a second."""
    for attempt in range(tries):
        try:
            return fn()
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(0.03 * (attempt + 1))


def _backup(path):
    return path.with_name(path.name + ".bak")


def _read_json(path, default):
    """A data file's contents. Never loses data: a file that can't be read (damaged, or not the kind of data
    expected) is set aside as <name>.corrupt-<date> instead of being overwritten by the next save, and the
    previous version (<name>.bak, kept by _write_json) is used instead."""
    with _file_lock(path):
        try:
            data = json.loads(_retry(lambda: path.read_text(encoding="utf-8")))
            if default is None or isinstance(data, type(default)):
                return data
            damaged = True   # valid JSON, but not what this file holds
        except FileNotFoundError:
            damaged = False  # missing: if Sonora stopped between the two renames in _write_json, the .bak is the latest copy
        except ValueError:
            damaged = True
        if damaged:
            bad = path.with_name(f"{path.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
            _retry(lambda: path.replace(bad))
            print(f"{path.name} couldn't be read; kept it as {bad.name}")
        try:
            saved = json.loads(_backup(path).read_text(encoding="utf-8"))
            if default is not None and not isinstance(saved, type(default)):
                return default
        except (FileNotFoundError, ValueError):
            return default
        _retry(lambda: shutil.copyfile(_backup(path), path))
        print(f"Restored {path.name} from its backup")
        return saved


def _write_text_atomic(path, text):
    """Replace a file in one step (a crash can't leave half a file), keeping the previous version as <name>.bak."""
    with _file_lock(path):
        tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
        try:
            tmp.write_text(text, encoding="utf-8")
            if path.exists():
                _retry(lambda: os.replace(path, _backup(path)))
            _retry(lambda: os.replace(tmp, path))
        finally:
            tmp.unlink(missing_ok=True)


def _write_json(path, data):
    _write_text_atomic(path, json.dumps(data))


def _state_cached():
    if _state_mem["state"] is None:
        _state_mem["state"] = _read_json(STATE_FILE, {})
    return _state_mem["state"]


_state_write_lock = threading.Lock()


def flush_state():
    """Write the queue to disk now, if it changed (also called when Sonora closes)."""
    with _state_write_lock:
        with _state_lock:
            if not _state_mem["dirty"]:
                return
            data = json.dumps(_state_mem["state"])
            _state_mem["dirty"] = False
        try:
            _write_text_atomic(STATE_FILE, data)
        except OSError:
            with _state_lock:
                _state_mem["dirty"] = True   # try again with the next change (or when Sonora closes)
            raise


_state_timer_lock = threading.Lock()


def _schedule_state_write():
    """Changes come in bursts (a song starts, its match arrives, the next two get matched): write once, 2 s later."""
    with _state_timer_lock:
        if _state_mem["timer"]:
            return   # a write is already coming
        t = _state_mem["timer"] = threading.Timer(2, _timed_flush)
        t.daemon = True
        t.start()


def _timed_flush():
    with _state_timer_lock:
        _state_mem["timer"] = None   # from now on, a change schedules another write (even one made during this one)
    flush_state()


_playlists_lock = threading.Lock()
_listens_lock = threading.Lock()
_profile_lock = threading.Lock()   # profile.json is updated by Sync and by background playlist refreshes


# ---------- Sonora's key ----------
# Every API request must carry this random key (X-Sonora-Token header, or ?t= where a header can't be set, like an
# <audio> source). Sonora's windows get it when they open; the Stream Deck plugin and the taskbar buttons read it
# from the data folder. It stays the same between runs, so a browser that has connected once stays connected.

_token = {"path": None, "value": None}


def api_token():
    path = DATA_DIR / "api_token"
    if _token["path"] != path:
        value = ""
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError:
            pass
        if not re.fullmatch(r"[\w-]{24,}", value):
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            value = secrets.token_urlsafe(24)
            try:   # create it only if it doesn't exist yet, so two copies of Sonora starting at once agree on one key
                with open(path, "x", encoding="utf-8") as f:
                    f.write(value)
            except FileExistsError:
                time.sleep(0.2)
                value = path.read_text(encoding="utf-8").strip() or value
        _token.update(path=path, value=value)
    return _token["value"]


def migrate_data():
    """Move data from older versions into DATA_DIR, once: the "Playlist Queue" folders from before the app
    was called Sonora, and files that very early versions kept next to server.py (inside OneDrive)."""
    moved = []
    for old, new in ((OLD_DATA_DIR, DATA_DIR), (OLD_DOWNLOAD_ROOT, DOWNLOAD_ROOT)):
        if old.exists() and not new.exists():
            try:
                old.rename(new)
                moved.append(str(new))
            except OSError as e:   # e.g. the folder is open in File Explorer; try again next start
                print(f"Couldn't rename {old} to {new.name} yet: {e}")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for leftover in [*DATA_DIR.glob("*.tmp"), *DATA_DIR.glob("cache/*.tmp")]:
        try:   # half-done saves from an interrupted run (the real file is intact); old ones only, in case
            if time.time() - leftover.stat().st_mtime > 60:   # another copy of Sonora is saving right now
                leftover.unlink()
        except OSError:
            pass
    for name in DATA_FILES:
        old, new = ROOT / name, DATA_DIR / name
        if old.exists() and not new.exists():
            shutil.move(str(old), str(new))
            moved.append(name)
    return moved


def _load_cache():
    global _cache
    _cache = _read_json(CACHE_FILE, {})
    # Video mode used to mark every match YouTube wouldn't embed as wrong, until a song had none left
    # ("Couldn't find ..., skipping"). Forget those once: a song with every match marked wrong.
    rejects = _cache.get("!rejects", {})
    if rejects and not _cache.get("!rejects_fixed"):
        for key in [k for k, bad in rejects.items() if _cache.get(k) and all(c["videoId"] in bad for c in _cache[k])]:
            del rejects[key]
        _cache["!rejects_fixed"] = True
    # Videos used to be blocked for good after any "Video unavailable", which can be temporary. Give them
    # another chance once: ones that are really gone get blocked again the first time they fail.
    if not _cache.get("!blocked_v2"):
        _cache.pop("!blocked", None)
        _cache["!blocked_v2"] = True


_load_cache()


def fetch(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read().decode("utf-8", errors="replace")


# ---------- Spotify ----------

def parse_spotify_url(url):
    m = re.search(r"(playlist|album|track)[/:]([A-Za-z0-9]{22})", url)
    if not m:
        raise ValueError("That doesn't look like a Spotify playlist/album link.")
    return m.group(1), m.group(2)


GRAPHQL_URL = "https://api-partner.spotify.com/pathfinder/v2/query"
FALLBACK_PLAYLIST_HASH = "8964e8eafb21aa992a7d951d256d83285c04be2105d209262901de70cb97584a"
_playlist_hash = None


def _image(sources):
    sources = [s for s in (sources or []) if s.get("url")]
    if not sources:
        return ""
    # Prefer ~300px images: big enough for the now-playing card, small enough to load fast.
    return min(sources, key=lambda s: abs((s.get("width") or s.get("maxWidth") or 300) - 300))["url"]


def _get_playlist_hash():
    """The web player's persisted-query hash changes occasionally, so read it from its JS bundle."""
    global _playlist_hash
    if _playlist_hash:
        return _playlist_hash
    try:
        html = fetch("https://open.spotify.com/")
        for js in set(re.findall(r"https://open\.spotifycdn\.com/cdn/build/web-player/[\w.\-/]+\.js", html)):
            m = re.search(r'"fetchPlaylist","query","([0-9a-f]{64})"', fetch(js))
            if m:
                _playlist_hash = m.group(1)
                return _playlist_hash
    except Exception:
        pass
    return FALLBACK_PLAYLIST_HASH


def _graphql_playlist_page(token, sid, offset, limit=100):
    body = json.dumps({
        "operationName": "fetchPlaylist",
        "variables": {"uri": f"spotify:playlist:{sid}", "offset": offset, "limit": limit,
                      "enableWatchFeedEntrypoint": False},
        "extensions": {"persistedQuery": {"version": 1, "sha256Hash": _get_playlist_hash()}},
    }).encode()
    req = urllib.request.Request(GRAPHQL_URL, data=body, headers={
        **HEADERS, "Authorization": "Bearer " + token,
        "Content-Type": "application/json;charset=UTF-8", "App-Platform": "WebPlayer",
    })
    with urllib.request.urlopen(req, timeout=20) as r:
        content = json.loads(r.read())["data"]["playlistV2"]["content"]
    tracks = []
    for item in content["items"]:
        added = (item.get("addedAt") or {}).get("isoString", "")
        t = (item.get("itemV2") or {}).get("data") or {}
        if t.get("__typename") != "Track" or not t.get("name"):
            continue  # skip podcast episodes, local files, removed songs
        tracks.append({
            "title": t["name"],
            "artist": ", ".join(a["profile"]["name"] for a in t.get("artists", {}).get("items", [])),
            "durationMs": (t.get("trackDuration") or {}).get("totalMilliseconds", 0),
            "album": (t.get("albumOfTrack") or {}).get("name", ""),
            "image": _image(((t.get("albumOfTrack") or {}).get("coverArt") or {}).get("sources")),
            "id": t.get("uri", ""),
            "addedAt": added,   # when it was added to the playlist on Spotify
        })
    return tracks, content.get("totalCount", 0), len(content["items"])


SPOTIFY_CHANGED = ("Spotify changed how its playlist pages work, so Sonora can't read them right now. "
                   "Your saved copies still play; a Sonora update will fix it.")
YOUTUBE_CHANGED = ("YouTube changed how its search page works, so Sonora can't find songs right now. "
                   "A Sonora update will fix it.")
OFFLINE = "Couldn't reach {}. Check your internet connection."


def _spotify_page(kind, sid):
    """The data Spotify's embed page carries: (page state, entity). Turns Spotify's errors and page changes into
    messages that say what happened, instead of a confusing "KeyError: 'props'"."""
    try:
        html = fetch(f"https://open.spotify.com/embed/{kind}/{sid}")
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):
            raise ValueError("Spotify couldn't find that playlist. Check the link, and that the playlist is public.") from None
        raise ValueError(f"Spotify isn't answering right now (error {e.code}). Try again in a moment.") from None
    except OSError:
        raise ValueError(OFFLINE.format("Spotify")) from None
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html, re.S)
    if not m:
        raise ValueError(SPOTIFY_CHANGED)
    try:
        state = json.loads(m.group(1))["props"]["pageProps"]["state"]
        entity = state["data"]["entity"]
    except (ValueError, KeyError, TypeError):
        if '"status":404' in m.group(1) or "not found" in m.group(1).lower():
            raise ValueError("Spotify couldn't find that playlist. Check the link, and that the playlist is public.") from None
        raise ValueError(SPOTIFY_CHANGED) from None
    if not isinstance(entity, dict):
        raise ValueError(SPOTIFY_CHANGED)
    return state, entity


def get_spotify_tracks(url):
    kind, sid = parse_spotify_url(url)
    state, entity = _spotify_page(kind, sid)
    token = (state.get("settings") or {}).get("session", {}).get("accessToken")
    cover = _image((entity.get("coverArt") or {}).get("sources")) or _image(
        (entity.get("visualIdentity") or {}).get("image"))
    name = entity.get("name") or entity.get("title") or "Playlist"
    result = {"name": name, "image": cover, "owner": entity.get("subtitle", ""), "url": url, "partial": False}

    # Playlists: page through the full list (the embed page alone stops at 100 songs).
    if kind == "playlist" and token:
        try:
            tracks, total, raw = _graphql_playlist_page(token, sid, 0, PAGE_SIZE)
            # Fetch the remaining pages in parallel so huge (10k-song) playlists load in seconds.
            offsets = range(raw, total, PAGE_SIZE) if raw else []
            with ThreadPoolExecutor(max_workers=5) as pool:
                for page, _, _ in pool.map(lambda o: _graphql_playlist_page(token, sid, o, PAGE_SIZE), offsets):
                    tracks += page
            if tracks:
                return {**result, "tracks": tracks}
        except Exception as e:
            print("Full playlist fetch failed, falling back to first 100 songs:", e)

    items = entity.get("trackList") or [{
        "title": entity.get("name"),
        "subtitle": ", ".join(a["name"] for a in entity.get("artists", [])),
        "duration": entity.get("duration"),
        "uri": entity.get("uri"),
    }]
    tracks = [{
        "title": t.get("title", ""),
        "artist": t.get("subtitle", ""),
        "durationMs": t.get("duration") or 0,
        "album": name if kind == "album" else "",
        "image": cover if kind != "playlist" else "",
        "id": t.get("uri", ""),
    } for t in items if t.get("title")]
    return {**result, "tracks": tracks, "partial": kind == "playlist" and len(tracks) >= 100}


RECHECK_AFTER = 10 * 60   # don't re-download a playlist from Spotify more than once every 10 minutes
_checks = {}              # cache path -> {"event": Event, "result": changes or None}
_checks_lock = threading.Lock()


def _diff(old, new):
    old_ids = {t.get("id") or (t["title"], t["artist"]) for t in old.get("tracks", [])}
    new_ids = {t.get("id") or (t["title"], t["artist"]) for t in new.get("tracks", [])}
    added = [t for t in new.get("tracks", []) if (t.get("id") or (t["title"], t["artist"])) not in old_ids]
    return {"changed": bool(added) or old_ids != new_ids, "added": added,
            "removed": len(old_ids - new_ids), "count": len(new.get("tracks", [])), "name": new.get("name", "")}


def _update_profile_count(url, data):
    """Keep the sidebar's song count for this playlist in step with Spotify."""
    _, sid = parse_spotify_url(url)
    with _profile_lock:
        profile = _read_json(PROFILE_FILE, None)
        if not profile:
            return
        for pl in profile.get("playlists", []):
            if sid in pl.get("url", ""):
                pl["count"] = len(data.get("tracks", []))
                pl["image"] = data.get("image") or pl.get("image", "")
                _write_json(PROFILE_FILE, profile)
                return


def get_spotify_tracks_cached(url):
    """Serve a saved copy instantly when we have one. If it hasn't been checked in the last
    10 minutes, re-download it from Spotify in the background; the page can then ask
    /api/playlist/changes for what changed (no extra requests to Spotify)."""
    kind, sid = parse_spotify_url(url)
    path = PLAYLIST_CACHE / f"{kind}-{sid}.json"
    cached = _read_json(path, None)

    def fetch():
        data = get_spotify_tracks(url)
        data["checked"] = time.time()
        if not data.get("partial"):
            PLAYLIST_CACHE.mkdir(exist_ok=True)
            _write_json(path, data)
        _update_profile_count(url, data)
        return data

    if cached and kind == "playlist" and cached.get("tracks") and "addedAt" not in cached["tracks"][0]:
        cached = None    # saved before "date added" was recorded: fetch a fresh copy
    if cached is None:   # first time: nothing saved yet, so fetch now
        return {**fetch(), "refreshing": False}
    if time.time() - cached.get("checked", 0) < RECHECK_AFTER:
        return {**cached, "refreshing": False}

    with _checks_lock:
        check = _checks.get(path)
        if not check or check["event"].is_set():
            check = _checks[path] = {"event": threading.Event(), "result": None}

            def background():
                try:
                    check["result"] = _diff(cached, fetch())
                except Exception as e:
                    print("Background playlist refresh failed:", e)
                    check["result"] = {"changed": False, "error": str(e)}
                finally:
                    check["event"].set()

            threading.Thread(target=background, daemon=True).start()
    return {**cached, "refreshing": True}


def playlist_changes(url, wait=30):
    """Wait (up to `wait` s) for a background check started by get_spotify_tracks_cached and
    report what changed compared with the copy the page was given."""
    kind, sid = parse_spotify_url(url)
    check = _checks.get(PLAYLIST_CACHE / f"{kind}-{sid}.json")
    if not check:
        return {"changed": False}
    check["event"].wait(wait)
    return check["result"] or {"changed": False, "pending": True}


def _quiet(fn):
    try:
        fn()
    except Exception as e:
        print("Background playlist refresh failed:", e)


# ---------- YouTube ----------

_save_timer = None


def _save_cache():
    with _cache_lock:
        data = json.dumps(_cache)
    _write_text_atomic(CACHE_FILE, data)


def _schedule_cache_save():
    """Batch cache writes instead of rewriting the whole file after every search."""
    global _save_timer
    with _cache_lock:
        if _save_timer and _save_timer.is_alive():
            return
        _save_timer = threading.Timer(5, _save_cache)
        _save_timer.daemon = True
        _save_timer.start()


def _dur_to_sec(text):
    secs = 0
    for part in text.split(":"):
        secs = secs * 60 + int(part)
    return secs


def _norm(s):
    return re.sub(r"[^a-z0-9 ]", "", s.lower())


def search_youtube(title, artist, duration_ms, reject=None, skip=()):
    """Best YouTube match for a song. `reject` marks a video as wrong for this song; that choice is
    remembered so the song never matches it again, even after reloading the playlist. `skip` passes
    over videos just this once (e.g. one whose audio couldn't be fetched right now)."""
    key = f"{artist} - {title}".lower()
    with _cache_lock:
        ranked = _cache.get(key)
        rejects = _cache.setdefault("!rejects", {})
        if reject and reject not in rejects.setdefault(key, []):
            rejects[key].append(reject)
        bad = set(rejects.get(key, [])) | set(skip) | set(_cache.get("!blocked", []))
    if reject:
        _schedule_cache_save()
    if ranked is None:
        ranked = _rank_youtube(title, artist, duration_ms)
        with _cache_lock:
            _cache[key] = ranked
        _schedule_cache_save()
    for c in ranked:
        if c["videoId"] not in bad:
            return c
    raise ValueError("No more YouTube matches")


def search_music_video(title, artist, duration_ms):
    """A watchable video for video mode. Song matches are mostly label audio uploads, which YouTube
    usually won't show outside youtube.com, so look for the music video instead."""
    key = f"!mv:{artist} - {title}".lower()
    with _cache_lock:
        ranked = _cache.get(key)
    if ranked is None:
        ranked = _rank_youtube(title, artist, duration_ms, video=True)
        with _cache_lock:
            _cache[key] = ranked
        _schedule_cache_save()
    if not ranked:
        raise ValueError("No music video")
    return ranked[0]


def _rank_youtube(title, artist, duration_ms, video=False):

    clean = re.sub(r"\s*[-(\[][^-()\[\]]*(remaster|version|mono|stereo)[^)\]]*[)\]]?\s*$", "", title, flags=re.I)
    title = clean or title
    q = f"{_first_artist(artist)} {title} {'official video' if video else 'audio'}"
    # YouTube occasionally returns an odd page or times out; retry before giving up on a song.
    m, reached = None, False
    for attempt in range(3):
        try:
            html = fetch("https://www.youtube.com/results?search_query=" + urllib.parse.quote(q))
            reached = True
            m = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
        except OSError:
            m = None
        if m:
            break
        time.sleep(1 + attempt)
    if not m:   # it answered, but not with what Sonora reads: YouTube changed its page
        raise ValueError(YOUTUBE_CHANGED if reached else OFFLINE.format("YouTube"))
    try:
        data = json.loads(m.group(1))
    except ValueError:
        raise ValueError(YOUTUBE_CHANGED) from None

    candidates = []

    def walk(node):
        if isinstance(node, dict):
            vr = node.get("videoRenderer")
            if vr and vr.get("videoId") and vr.get("lengthText"):
                candidates.append({
                    "videoId": vr["videoId"],
                    "title": "".join(r.get("text", "") for r in vr.get("title", {}).get("runs", [])),
                    "channel": "".join(r.get("text", "") for r in vr.get("ownerText", {}).get("runs", [])),
                    "seconds": _dur_to_sec(vr["lengthText"].get("simpleText", "0")),
                })
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    if not candidates:
        raise ValueError("No YouTube results")

    # Score: prefer results whose length matches the Spotify track, that mention
    # the title, and that look like official audio; avoid live/cover/remix versions.
    target = (duration_ms or 0) / 1000
    t_title, t_artist = _norm(title), _norm(_first_artist(artist))
    bad_words = ["live", "cover", "remix", "sped up", "slowed", "nightcore", "karaoke", "reaction", "8d"]

    def score(c, rank):
        s = -rank * 2
        ct = _norm(c["title"])
        if target:   # (music videos often run longer, with an intro or a skit)
            s -= min(abs(c["seconds"] - target), 120) / (8 if video else 4)
        if t_title and t_title in ct:
            s += 10
        if t_artist and (t_artist in ct or t_artist in _norm(c["channel"])):
            s += 6
        if c["channel"].endswith(" - Topic"):
            s += -30 if video else 8   # "Topic" uploads are audio with a still picture
        if video and re.search(r"official (music )?video|\(video\)", c["title"], re.I):
            s += 8
        for w in bad_words:
            if w in ct and w not in t_title:
                s -= 15
        return s

    ranked = sorted(enumerate(candidates[:12]), key=lambda rc: -score(rc[1], rc[0]))
    return [c for _, c in ranked[:5]]


# ---------- Audio-only playback ----------
# Pulls just the audio stream for a video with yt-dlp and relays it to the page's <audio> player,
# so there are no YouTube ads and playback keeps going in the background.

yt_dlp = None   # loaded in the background once the server starts (importing it takes ~0.5 s), or on first use
_ytdlp_lock = threading.Lock()


def _need_ytdlp(feature="Audio-only mode needs"):
    """yt-dlp, importing it the first time it's needed."""
    global yt_dlp
    if yt_dlp is None:
        with _ytdlp_lock:
            if yt_dlp is None:
                try:
                    import yt_dlp as module
                except ImportError:
                    raise RuntimeError(f"{feature} yt-dlp: run  python -m pip install -r requirements.txt") from None
                yt_dlp = module
    return yt_dlp

_audio_cache = {}           # videoId -> {"url", "headers", "type", "expires"}
_audio_failed = {}          # videoId -> (retry after, reason): don't hammer YouTube for a video that just failed
_audio_locks = {}
_audio_locks_lock = threading.Lock()


def _ydl_opts():
    # Some videos have no separate audio stream; "best" (video+audio) still plays in an <audio> tag.
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True,
            "format": "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best"}
    try:
        import deno  # pip-installed JS runtime that keeps YouTube extraction reliable
        opts["js_runtimes"] = {"deno": {"path": deno.find_deno_bin()}}
    except Exception:
        pass
    return opts


_ydl_pool = queue.SimpleQueue()


def _extract(video_id):
    # Creating a YoutubeDL is slow (~0.5 s), so reuse them. Each one is used by one thread at a time.
    try:
        ydl = _ydl_pool.get_nowait()
    except queue.Empty:
        ydl = yt_dlp.YoutubeDL(_ydl_opts())
    try:
        return ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    finally:
        _ydl_pool.put(ydl)


# Why YouTube wouldn't hand over a video's audio, and how long to wait before asking again:
_GONE = re.compile(r"confirm your age|age.restricted|inappropriate for some users|Private video|has been removed|"
                   r"been terminated|no longer available|video has been deleted", re.I)        # for good
_RATE_LIMITED = re.compile(r"not a bot|HTTP Error 429|Too Many Requests", re.I)               # slow down
_TOOLS_OUTDATED = re.compile(r"Signature extraction failed|nsig extraction failed|Unable to extract|"
                             r"Failed to extract any player response|Requested format is not available|"
                             r"Please report this issue", re.I)
_UNAVAILABLE = re.compile(r"Video unavailable|not (made )?available in your country|blocked it in", re.I)   # maybe later


def _classify_failure(video_id, error):
    """(message for the page, seconds before trying this video again). Only videos that are truly gone or
    age-restricted are blocked for good; a dropped connection or a busy YouTube is retried soon."""
    gone = _GONE.search(error)
    if gone:   # never pick it as a song's match again
        with _cache_lock:
            bad = _cache.setdefault("!blocked", [])
            if video_id not in bad:
                bad.append(video_id)
        _schedule_cache_save()
        return ("YouTube won't play this video here (" + ("age-restricted" if "age" in gone.group(0).lower() or
                "inappropriate" in gone.group(0).lower() else "removed or private") + ")", 3600)
    if _RATE_LIMITED.search(error):
        return "YouTube is asking Sonora to slow down; trying again in a few minutes", 300
    if _TOOLS_OUTDATED.search(error):
        return ("YouTube changed something, so audio-only mode can't play this right now. Sonora updates its "
                "YouTube tools once a day, which usually fixes it; video mode still works"), 120
    if _UNAVAILABLE.search(error):
        return "YouTube won't play this video here right now (unavailable)", 3600
    return OFFLINE.format("YouTube") if re.search(r"getaddrinfo|timed out|Connection|urlopen error|Network", error, re.I) \
        else "Couldn't get this song from YouTube just now", 30   # e.g. a dropped connection: retry soon


def audio_info(video_id, refresh=False):
    _need_ytdlp("Audio-only mode needs")
    if not re.fullmatch(r"[\w-]{11}", video_id or ""):
        raise ValueError("bad video id")
    with _audio_locks_lock:
        lock = _audio_locks.setdefault(video_id, threading.Lock())
    with lock:  # the page pre-loads the next song, so avoid extracting the same video twice at once
        info = _audio_cache.get(video_id)
        if info and not refresh and info["expires"] > time.time():
            return info
        failed = _audio_failed.get(video_id)
        if failed and failed[0] > time.time():   # failed a moment ago: don't ask YouTube again yet
            raise RuntimeError(failed[1])
        try:
            data = _extract(video_id)
        except Exception as e:
            msg, wait = _classify_failure(video_id, str(e))
            if len(_audio_failed) > 500:   # forget old failures
                for k in [k for k, (until, _) in _audio_failed.items() if until < time.time()]:
                    del _audio_failed[k]
            _audio_failed[video_id] = (time.time() + wait, msg)
            raise RuntimeError(msg) from None
        _audio_failed.pop(video_id, None)
        exp = re.search(r"[?&]expire=(\d+)", data["url"])
        info = {
            "url": data["url"],
            "headers": data.get("http_headers") or {},
            "type": {"m4a": "audio/mp4", "mp4": "video/mp4", "webm": "audio/webm"}.get(data.get("ext"), "audio/mp4"),
            "expires": (int(exp.group(1)) if exp else time.time() + 3600) - 300,
        }
        if len(_audio_cache) > 2000:   # links expire after a few hours anyway: drop the expired ones
            for k in [k for k, v in _audio_cache.items() if v["expires"] < time.time()]:
                _audio_cache.pop(k, None)
        _audio_cache[video_id] = info
        return info


# ---------- Saved playlists ----------



def _clean_tracks(tracks):
    keep = ("title", "artist", "album", "image", "durationMs", "id", "video", "addedAt")
    return [{k: t[k] for k in keep if t.get(k)} for t in tracks if isinstance(t, dict) and t.get("title")]


def _summary(p):
    images = []
    for t in p["tracks"]:
        if t.get("image") and t["image"] not in images:
            images.append(t["image"])
        if len(images) == 4:
            break
    return {"id": p["id"], "name": p["name"], "count": len(p["tracks"]), "images": images,
            "durationMs": sum(t.get("durationMs", 0) for t in p["tracks"]), "updated": p["updated"]}


def playlists_api(method, pid, body):
    with _playlists_lock:
        items = _read_json(PLAYLISTS_FILE, [])
        found = next((p for p in items if p["id"] == pid), None) if pid else None
        if pid and not found:
            raise ValueError("Playlist not found")
        if method == "GET":
            return found if found else [_summary(p) for p in items]
        if method == "DELETE":
            items.remove(found)
            _write_json(PLAYLISTS_FILE, items)
            return {"ok": True}
        # POST: create (no id) or update (rename / replace tracks / append tracks)
        if not found:
            found = {"id": os.urandom(6).hex(), "name": "My playlist", "tracks": [], "created": time.time()}
            items.append(found)
        if (body.get("name") or "").strip():
            found["name"] = body["name"].strip()[:100]
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if "tracks" in body:
            found["tracks"] = [{"addedAt": now, **t} for t in _clean_tracks(body["tracks"])]
        if body.get("append"):   # "date added" for a saved playlist = when you added it here
            found["tracks"] += [{**t, "addedAt": now} for t in _clean_tracks(body["append"])]
        found["updated"] = time.time()
        items.sort(key=lambda p: -p["updated"])
        _write_json(PLAYLISTS_FILE, items)
        return _summary(found)


# ---------- Pins, and your own songs on top of Spotify playlists ----------
# We can't change a playlist on Spotify itself (that needs a Spotify login), so songs you add to one
# here are kept in library.json and appended every time the playlist loads. Spotify changes still
# come through as before; your added songs just ride along at the end.

def _spotify_key(url):
    kind, sid = parse_spotify_url(url)
    return f"{kind}-{sid}"


def _song_key(t):
    return ((t.get("title") or "").lower().strip(), _main_artist(t.get("artist") or ""))


def with_extras(url, pl):
    extras = _read_json(LIBRARY_FILE, {}).get("extras", {}).get(_spotify_key(url))
    if not extras:
        return pl
    have = {_song_key(t) for t in pl["tracks"]}
    mine = [{**t, "extra": True} for t in extras if _song_key(t) not in have]   # now on Spotify too: don't double up
    return {**pl, "tracks": pl["tracks"] + mine, "extras": len(mine)}


def library_api(body=None):
    with _playlists_lock:
        lib = _read_json(LIBRARY_FILE, {})
        lib.setdefault("pins", []); lib.setdefault("extras", {}); lib.setdefault("recent", [])
        if not lib["recent"] and "recent" not in (body or {}):   # first time: take the browser version's recent links
            try:
                lib["recent"] = [r for r in json.loads(_read_json(SETTINGS_FILE, {}).get("library", "[]")) if isinstance(r, dict) and r.get("url")][:30]
            except ValueError:
                pass
        if body is None:
            return {"pins": lib["pins"], "extras": {k: len(v) for k, v in lib["extras"].items()}, "recent": lib["recent"]}
        if isinstance(body.get("recent"), list):   # "Recent links" (kept here so the browser and the app share them)
            lib["recent"] = [{k: str(r.get(k) or "")[:500] for k in ("url", "name", "image", "owner")} | {"count": int(r.get("count") or 0)}
                             for r in body["recent"][:30] if isinstance(r, dict) and r.get("url")]
        if "pin" in body:
            key = str(body["pin"])[:300]
            lib["pins"] = [k for k in lib["pins"] if k != key] + ([key] if body.get("on") else [])
        if body.get("playlist"):   # a Spotify playlist link
            key = _spotify_key(body["playlist"])
            now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            cur = lib["extras"].get(key, [])
            if "tracks" in body:   # edited: the full list of your added songs
                cur = [{"addedAt": now, **t} for t in _clean_tracks(body["tracks"])]
            if body.get("append"):
                cur += [{**t, "addedAt": now} for t in _clean_tracks(body["append"])]
            if cur:
                lib["extras"][key] = cur
            else:
                lib["extras"].pop(key, None)
        _write_json(LIBRARY_FILE, lib)
        return {"pins": lib["pins"], "extras": {k: len(v) for k, v in lib["extras"].items()}, "recent": lib["recent"]}


# ---------- Spotify profile ----------
# Spotify no longer lets apps list someone's playlists, so the page sends us the playlist links
# (collected from the profile page in the user's own browser) and we fill in covers and song counts.

def playlist_meta(url):
    kind, sid = parse_spotify_url(url)
    state, entity = _spotify_page(kind, sid)
    count = len(entity.get("trackList") or [])
    token = (state.get("settings") or {}).get("session", {}).get("accessToken")
    if kind == "playlist" and token and count >= 100:
        try:
            count = _graphql_playlist_page(token, sid, 0, 1)[1]
        except Exception:
            pass
    return {"url": f"https://open.spotify.com/{kind}/{sid}", "name": entity.get("name") or "Playlist",
            "image": _image((entity.get("coverArt") or {}).get("sources")), "count": count,
            "owner": entity.get("subtitle", "")}


def save_profile(body):
    with _profile_lock:
        return _save_profile(body)


def _save_profile(body):
    old = _read_json(PROFILE_FILE, {})
    hidden = set(old.get("hidden", []))
    if body.get("hide"):  # hide one playlist from the list (and from future syncs)
        url = body["hide"]
        hidden.add(url)
        old["playlists"] = [p for p in old.get("playlists", []) if p["url"] != url]
        old["hidden"] = sorted(hidden)
        _write_json(PROFILE_FILE, old)
        return old
    pasted = bool(body.get("pasted"))
    links = []
    for item in body.get("playlists", []):
        url = item.get("url") if isinstance(item, dict) else item
        try:
            kind, sid = parse_spotify_url(url or "")
        except ValueError:
            continue
        full = f"https://open.spotify.com/{kind}/{sid}"
        if pasted:
            hidden.discard(full)  # pasting a link on purpose brings a hidden playlist back
        if kind != "track" and full not in hidden and sid not in {l[1] for l in links}:
            links.append((kind, sid, item.get("name", "") if isinstance(item, dict) else ""))
    if not links:
        raise ValueError("No Spotify playlist links found")

    def meta(link):
        kind, sid, name = link
        try:
            return playlist_meta(f"https://open.spotify.com/{kind}/{sid}")
        except Exception:
            return {"url": f"https://open.spotify.com/{kind}/{sid}", "name": name or "Playlist", "image": "", "count": 0}

    with ThreadPoolExecutor(max_workers=6) as pool:
        playlists = list(pool.map(meta, links))
    # Spotify shows its own generated playlists (e.g. "Top Song Lyrics") on profiles; only keep yours.
    # Links you paste on purpose are always kept.
    if not pasted:
        playlists = [p for p in playlists if p.get("owner") != "Spotify"]
    profile = {"user": body.get("user") or old.get("user", ""),
               "playlists": playlists, "hidden": sorted(hidden), "synced": time.time()}
    _write_json(PROFILE_FILE, profile)
    return profile


# ---------- Downloads (save songs as audio files for offline listening) ----------
# Each download job works through its songs in the background: find the YouTube match if needed,
# save the audio as .m4a with yt-dlp, then write title/artist/album/cover art into the file.

DOWNLOAD_ROOT = pathlib.Path.home() / "Music" / "Sonora"
OLD_DOWNLOAD_ROOT = pathlib.Path.home() / "Music" / "Playlist Queue"
_jobs = {}                 # id -> job dict (see start_download)
_jobs_lock = threading.Lock()
_download_queue = queue.Queue()


class _Cancelled(Exception):
    pass


def _safe_name(text, limit=120):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text).strip().rstrip(".")
    return (text or "Untitled")[:limit]


def _big_cover(url):
    # Spotify cover URLs encode the size; ask for the 640px version for the file's artwork.
    return url.replace("ab67616d00001e02", "ab67616d0000b273") if url else url


def _tag_m4a(path, t, number, total):
    from mutagen.mp4 import MP4, MP4Cover
    audio = MP4(str(path))
    audio["\xa9nam"] = [t.get("title", "")]
    audio["\xa9ART"] = [t.get("artist", "")]
    if t.get("album"):
        audio["\xa9alb"] = [t["album"]]
    audio["trkn"] = [(number, total)]
    if str(t.get("image") or "").startswith("https://"):   # (never a file or a device on your network)
        try:
            data = urllib.request.urlopen(urllib.request.Request(_big_cover(t["image"]), headers=HEADERS), timeout=15).read()
            audio["covr"] = [MP4Cover(data, imageformat=MP4Cover.FORMAT_JPEG)]
        except Exception:
            pass
    audio.save()


def _fetch_audio(job, video_id, part_path):
    """Save one video's audio stream to part_path; returns its file extension.
    Uses the same stream lookup as playback, with a byte-range request (YouTube refuses some plain
    full-file requests). YouTube intermittently refuses a link (403), so on 403 it waits a moment
    and tries a fresh link, up to 4 times."""
    for attempt in range(4):
        if attempt:
            time.sleep(1.5 * attempt)
        info = audio_info(video_id, refresh=attempt > 0)
        req = urllib.request.Request(info["url"], headers={**info["headers"], "Range": "bytes=0-"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp, part_path.open("wb") as out:
                total = int((resp.headers.get("Content-Range") or "/0").rsplit("/", 1)[-1] or 0) or int(resp.headers.get("Content-Length") or 0)
                got = 0
                while chunk := resp.read(256 * 1024):
                    if job["cancel"]:
                        raise _Cancelled()
                    out.write(chunk)
                    got += len(chunk)
                    job["songProgress"] = round(got / total, 3) if total else 0
            return {"audio/mp4": "m4a", "video/mp4": "mp4", "audio/webm": "webm"}.get(info["type"], "m4a")
        except urllib.error.HTTPError as e:
            if e.code != 403 or attempt == 3:
                raise


def _download_song(job, t, number):
    name = _song_file_name(t)
    folder = pathlib.Path(job["folder"])
    legacy = _safe_name(f'{t.get("artist", "").split(",")[0].strip()} - {t.get("title", "")}')   # older naming ("Tyler - ...")
    if any(f.suffix != ".part" for n in {name, legacy} for f in folder.glob(f"{glob_escape(n)}.*")):
        return "skipped"   # already downloaded (a .part is a half-finished one from an interrupted download)
    part = folder / (name + ".part")
    # The matched video first; if YouTube won't hand over its audio, fall back to the next-best match.
    candidates = [(t.get("video") or {}).get("videoId")] if (t.get("video") or {}).get("videoId") else []
    try:
        ranked = _cache.get(f'{t.get("artist", "")} - {t["title"]}'.lower()) or _rank_youtube(t["title"], t.get("artist", ""), t.get("durationMs", 0))
        candidates += [c["videoId"] for c in ranked if c["videoId"] not in candidates][:2]
    except Exception:
        pass
    if not candidates:
        raise ValueError("No YouTube match found")
    error = None
    for video in candidates:
        try:
            ext = _fetch_audio(job, video, part)
            break
        except _Cancelled:
            part.unlink(missing_ok=True)
            raise
        except Exception as e:
            error = e
            part.unlink(missing_ok=True)
    else:
        raise error
    path = folder / f"{name}.{ext}"
    part.replace(path)
    if ext in ("m4a", "mp4"):
        _tag_m4a(path, t, number, job["total"])
    return "done"


def _song_file_name(t):
    return _safe_name(f'{_first_artist(t.get("artist", ""))} - {t.get("title", "")}')


def glob_escape(text):
    return re.sub(r"([\[\]*?])", r"[\1]", text)


def _run_job(job):
    folder = pathlib.Path(job["folder"])
    folder.mkdir(parents=True, exist_ok=True)
    for leftover in folder.glob("*.part"):   # left by a download that was interrupted (e.g. Sonora was closed)
        leftover.unlink(missing_ok=True)
    job["state"] = "running"
    names = []
    for n, t in enumerate(job["tracks"], 1):
        if job["cancel"]:
            break
        job["current"] = f'{t.get("title", "")} · {t.get("artist", "")}'
        job["songProgress"] = 0
        try:
            result = _download_song(job, t, n)
            job[result] += 1
            saved = next((f for f in folder.glob(glob_escape(_song_file_name(t)) + ".*") if f.suffix != ".part"), None)
            if saved:
                names.append(saved.name)
        except _Cancelled:
            break
        except Exception as e:
            job["failed"] += 1
            job["errors"].append(f'{t.get("title", "")}: {str(e)[:120]}')
        time.sleep(0.5)   # be gentle with YouTube
    for leftover in folder.glob("*.part"):   # half-finished file from a cancelled download
        leftover.unlink(missing_ok=True)
    if names:   # playlist file so music players open the songs in this order
        (folder / f'{_safe_name(job["name"])}.m3u8').write_text("#EXTM3U\n" + "\n".join(names) + "\n", encoding="utf-8")
    job["state"] = "cancelled" if job["cancel"] else "finished"
    job["current"] = ""
    job.pop("tracks", None)


def _download_worker():
    while True:
        job = _download_queue.get()
        if not job["cancel"]:
            try:
                _run_job(job)
            except Exception as e:
                job["state"] = "failed"; job["errors"].append(str(e)[:200])
        else:
            job["state"] = "cancelled"


def start_download(body):
    _need_ytdlp("Downloads need")
    tracks = [t for t in body.get("tracks", []) if isinstance(t, dict) and t.get("title")]
    if not tracks:
        raise ValueError("Nothing to download")
    name = _safe_name(body.get("name") or "Downloads", 80)
    job = {"id": os.urandom(5).hex(), "name": name, "folder": str(DOWNLOAD_ROOT / name), "tracks": tracks,
           "total": len(tracks), "done": 0, "skipped": 0, "failed": 0, "errors": [], "current": "",
           "songProgress": 0, "state": "queued", "cancel": False, "started": time.time()}
    with _jobs_lock:
        if not any(th.name == "downloads" for th in threading.enumerate()):
            threading.Thread(target=_download_worker, name="downloads", daemon=True).start()
        _jobs[job["id"]] = job
    _download_queue.put(job)
    return _public(job)


def _public(job):
    return {k: v for k, v in job.items() if k != "tracks"}


def list_downloads():
    with _jobs_lock:
        jobs = sorted(_jobs.values(), key=lambda j: -j["started"])
    return {"root": str(DOWNLOAD_ROOT), "jobs": [_public(j) for j in jobs]}


# ---------- Radio (keep playing similar songs when the queue ends) ----------
# Uses YouTube's own "Mix" for a few recent songs, then filters out live versions, covers, long
# compilations and songs already queued, cleans up the titles and spreads the picks across artists.

_RADIO_JUNK_WORDS = ("live", "cover", "karaoke", "nightcore", "sped up", "slowed", "8d audio", "reaction",
                     "full album", "hour", "compilation", "instrumental", "type beat", "playlist")
_TITLE_NOISE = re.compile(r"\s*[\(\[][^)\]]*(official|video|audio|lyric|visuali[sz]er|\bhd\b|4k|mv\b|music|explicit|clean|shot by|prod\.|prod by|produced by|dir\.|directed)[^)\]]*[\)\]]", re.I)
# " - ", "– ", " —", and "Lil Uzi Vert- Dolly" (but not hyphens inside words, like Jay-Z)
_DASH = re.compile(r"\s+[-\u2013\u2014]\s*|\s*[\u2013\u2014]\s+|(?<=\w)-\s+")
_known_artists = {"at": 0, "names": []}


def _library_artists():
    """Artist names from your playlists and history, longest first (refreshed every minute)."""
    if time.time() - _known_artists["at"] > 60:
        names = {_main_artist(t.get("artist", "")) for t in _library_tracks()} | {_main_artist(e["artist"]) for e in _read_listens()}
        _known_artists.update(at=time.time(), names=sorted((n for n in names if len(n) > 2), key=len, reverse=True))
    return _known_artists["names"]


def _clean_artist(name):
    name = re.sub(r"\s*-\s*Topic$|VEVO$|\s*Official$", "", name or "", flags=re.I).strip()
    return re.sub(r"(?<=[a-z])Music$", "", name)   # "EminemMusic" -> "Eminem"


def _parse_video_title(raw, channel):
    """'Journey - Wheel in the Sky (Official HD Video - 1978)' -> ('Journey', 'Wheel in the Sky')"""
    text = _TITLE_NOISE.sub("", raw or "")
    text = re.sub(r'["“”]', "", text).strip()
    parts = _DASH.split(text, maxsplit=1)
    if len(parts) == 2 and all(x.strip() for x in parts):
        artist, title = (x.strip() for x in parts)
        ch = _clean_artist(channel).lower()
        known = set(_library_artists())
        if ch and ch in title.lower() and ch not in artist.lower():
            artist, title = title, artist   # it was "Song - Artist"
        elif _main_artist(title) in known and _main_artist(artist) not in known:
            artist, title = title, artist   # "Yo Voy - Lil Uzi Vert": an artist you listen to is after the dash
    else:
        artist, title = _clean_artist(channel), text.strip()
        low = title.lower()
        for name in _library_artists():   # "Lil Uzi Vert Buy It" uploaded on someone else's channel
            if low.startswith(name + " ") and len(title) > len(name) + 1:
                artist, title = title[:len(name)], title[len(name):].strip(" :-")
                break
    for sep in (" | ", " // "):   # 'TWO DOOR CINEMA CLUB | WHAT YOU KNOW'
        if sep in title:
            parts = [x.strip() for x in title.split(sep) if x.strip()]
            title = ([x for x in parts if x.lower() != artist.lower()] or parts)[-1]
    if title.lower().startswith(artist.lower() + " "):   # 'Dominic Fike Babydoll' -> 'Babydoll'
        title = title[len(artist):].strip()
    if title.isupper() and len(title) > 3:
        title = title.title()
    return artist, title


# Artists whose name has a comma in it (Spotify lists several artists as "A, B", so a comma usually starts the next one)
_COMMA_NAMES = ("tyler, the creator", "earth, wind & fire", "crosby, stills, nash & young", "crosby, stills & nash",
                "emerson, lake & palmer", "peter, paul and mary", "blood, sweat & tears")


def _first_artist(artist):
    """'Kendrick Lamar, SZA' -> 'Kendrick Lamar', but 'Tyler, The Creator, Kali Uchis' -> 'Tyler, The Creator'."""
    artist = (artist or "").strip()
    low = artist.lower()
    for name in _COMMA_NAMES:
        if low.startswith(name) and low[len(name):len(name) + 1] in ("", ",", " "):
            return artist[:len(name)]
    return artist.split(",")[0].strip()


def _main_artist(name):
    """'Juice WRLD ft. Halsey' / 'Juice WRLD & The Weeknd' / 'Juice WRLD x Marshmello' -> 'juice wrld' (so features
    don't count as a new artist). An "x" only joins two artists when a name follows it, so 'Lil Nas X' stays whole."""
    first = _first_artist(name)
    if first.lower() in _COMMA_NAMES:
        return first.lower()
    return re.split(r"\s*(?:&|\bft\.?|\bfeat\.?|\bfeaturing\b|\bwith\b)\s*|\s+x\s+(?=\w)", first, maxsplit=1,
                    flags=re.I)[0].strip().lower()


def _mix_entries(video_id):
    opts = {**_ydl_opts(), "extract_flat": "in_playlist", "playlistend": 50, "noplaylist": False}
    opts.pop("format", None)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}&list=RD{video_id}", download=False)
    return info.get("entries") or []


def radio_tracks(body):
    _need_ytdlp("Radio needs")
    seeds = [v for v in body.get("seeds", []) if re.fullmatch(r"[\w-]{11}", v or "")][:4]
    if not seeds and body.get("seedSongs"):   # e.g. "radio from this artist": look up their songs on YouTube first
        def vid(t):
            try:
                return search_youtube(t["title"], t.get("artist", ""), t.get("durationMs", 0))["videoId"]
            except Exception:
                return None
        with ThreadPoolExecutor(max_workers=3) as pool:
            seeds = [v for v in pool.map(vid, body["seedSongs"][:3]) if v]
    if not seeds:
        raise ValueError("Play a song first so radio knows what you like")
    exclude = set(body.get("exclude", []))
    avoid = {_main_artist(a) for a in body.get("avoidArtists", [])}
    known = {_main_artist(a) for a in body.get("recentArtists", [])}
    focus = _main_artist(body.get("focusArtist", ""))   # artist radio: that artist may take up to 5 spots
    want = min(int(body.get("count") or 10), 25)

    with ThreadPoolExecutor(max_workers=len(seeds)) as pool:
        mixes = list(pool.map(lambda v: _quiet_list(_mix_entries, v), seeds))
    # Interleave the mixes so no single seed dominates, skipping each mix's first entry (the seed itself).
    candidates, seen = [], set()
    for i in range(1, 51):
        for mix in mixes:
            if i < len(mix):
                e = mix[i]
                if e.get("id") and e["id"] not in seen:
                    seen.add(e["id"]); candidates.append(e)

    picks, per_artist, last_artist = [], {}, None
    for e in candidates:
        vid, dur = e["id"], e.get("duration") or 0
        raw = e.get("title") or ""
        if vid in exclude or not 60 <= dur <= 600:
            continue
        if any(w in raw.lower() for w in _RADIO_JUNK_WORDS):
            continue
        artist, title = _parse_video_title(raw, e.get("channel") or e.get("uploader") or "")
        a = _main_artist(artist)
        cap = 5 if a and a == focus else 2
        if not title or a in avoid or per_artist.get(a, 0) >= cap or a == last_artist:
            continue   # spread across artists: at most 2 per batch (5 for the artist you picked), never twice in a row
        if a in known and per_artist.get(a, 0) >= 1:
            continue   # artists you just heard get at most one spot
        picks.append({
            "title": title, "artist": artist, "durationMs": int(dur * 1000), "radio": True,
            "image": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
            "video": {"videoId": vid, "title": raw, "channel": e.get("channel") or e.get("uploader") or "", "seconds": int(dur)},
        })
        per_artist[a] = per_artist.get(a, 0) + 1
        last_artist = a
        if len(picks) >= want:
            break
    return {"tracks": picks}


def _quiet_list(fn, arg):
    try:
        return fn(arg)
    except Exception as e:
        print("Radio mix failed:", e)
        return []


# ---------- Importing from YouTube links ----------

def _yt_track(video_id, raw_title, channel, seconds, track=None, artists=None, album=""):
    if track and artists:   # YouTube Music gives proper song/artist names
        artist, title = ", ".join(artists), track
    else:
        artist, title = _parse_video_title(raw_title, channel)
    return {"title": title or raw_title, "artist": artist or _clean_artist(channel), "album": album or "",
            "durationMs": int((seconds or 0) * 1000), "image": f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg",
            "id": f"yt:{video_id}",
            "video": {"videoId": video_id, "title": raw_title, "channel": channel or "", "seconds": int(seconds or 0)}}


def youtube_import(url):
    """A YouTube / YouTube Music video or playlist link -> {name, tracks}, in the same shape as Spotify playlists."""
    _need_ytdlp("YouTube links need")
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not (host in ("youtu.be", "youtube.com") or host.endswith(".youtube.com")):
        raise ValueError("That doesn't look like a YouTube link")
    qs = urllib.parse.parse_qs(parsed.query)
    vid = qs.get("v", [""])[0] or (parsed.path.strip("/").split("/")[-1] if "youtu.be" in parsed.netloc or "/shorts/" in parsed.path else "")
    opts = {**_ydl_opts(), "noplaylist": True}
    opts.pop("format", None)
    if re.fullmatch(r"[\w-]{11}", vid or ""):   # a single video (a shared link may also carry a playlist id; play just the video)
        with yt_dlp.YoutubeDL(opts) as ydl:
            i = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False, process=False)
        t = _yt_track(vid, i.get("title", ""), i.get("channel") or i.get("uploader", ""), i.get("duration"),
                      i.get("track"), i.get("artists") or ([i["artist"]] if i.get("artist") else None), i.get("album"))
        return {"name": t["title"], "image": t["image"], "owner": "YouTube", "url": url, "tracks": [t]}
    if qs.get("list") or "/browse/MPREb" in parsed.path:   # a playlist, or a YouTube Music album page
        flat = {**opts, "extract_flat": "in_playlist", "noplaylist": False, "playlistend": 5000}
        target = f"https://www.youtube.com/playlist?list={qs['list'][0]}" if qs.get("list") else url
        with yt_dlp.YoutubeDL(flat) as ydl:
            p = ydl.extract_info(target, download=False)
            if p.get("_type") == "url" and p.get("url"):   # album page -> its playlist
                p = ydl.extract_info(p["url"], download=False)
        tracks = [_yt_track(e["id"], e.get("title", ""), e.get("channel") or e.get("uploader", ""), e.get("duration"))
                  for e in (p.get("entries") or []) if e and e.get("id") and e.get("title") not in ("[Private video]", "[Deleted video]")]
        if not tracks:
            raise ValueError("That YouTube playlist is empty or private")
        return {"name": re.sub(r"^Album - ", "", p.get("title") or "YouTube playlist"), "image": tracks[0]["image"],
                "owner": p.get("channel") or p.get("uploader") or "YouTube", "url": url, "tracks": tracks}
    raise ValueError("That doesn't look like a YouTube video or playlist link")


def youtube_search(query, limit=20):
    """Search YouTube for songs: drops long mixes/compilations and anything that isn't song-length.
    Words like "live" or "remix" are only filtered out if you didn't search for them."""
    _need_ytdlp("Search needs")
    query = (query or "").strip()[:150]
    if not query:
        raise ValueError("Type something to search for")
    opts = {**_ydl_opts(), "extract_flat": "in_playlist", "noplaylist": False}
    opts.pop("format", None)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch40:{query}", download=False)
    q = query.lower()
    junk = [w for w in _RADIO_JUNK_WORDS if w not in q]
    tracks, seen = [], set()
    for e in info.get("entries") or []:
        dur, raw = e.get("duration") or 0, e.get("title") or ""
        if not e.get("id") or not 45 <= dur <= 900 or any(w in raw.lower() for w in junk):
            continue
        t = _yt_track(e["id"], raw, e.get("channel") or e.get("uploader", ""), dur)
        key = (t["title"].lower(), _main_artist(t["artist"]))
        if key in seen:
            continue   # the same song uploaded twice
        seen.add(key); tracks.append(t)
        if len(tracks) >= limit:
            break
    if len(tracks) < 8:   # "2000s throwback", "late night vibes": YouTube mostly has long mixes, so use playlists instead
        search_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query) + "&sp=EgIQAw%3D%3D"
        with yt_dlp.YoutubeDL({**opts, "playlistend": 3}) as ydl:
            lists = [e for e in (ydl.extract_info(search_url, download=False).get("entries") or []) if e.get("id")][:2]
        for pl in lists:
            try:
                with yt_dlp.YoutubeDL({**opts, "playlistend": 60}) as ydl:
                    entries = ydl.extract_info(f"https://www.youtube.com/playlist?list={pl['id']}", download=False).get("entries") or []
            except Exception:
                continue
            for e in entries:
                dur, raw = (e or {}).get("duration") or 0, (e or {}).get("title") or ""
                if not e or not e.get("id") or not 45 <= dur <= 900 or any(w in raw.lower() for w in junk):
                    continue
                t = _yt_track(e["id"], raw, e.get("channel") or e.get("uploader", ""), dur)
                key = (t["title"].lower(), _main_artist(t["artist"]))
                if key not in seen:
                    seen.add(key); tracks.append(t)
        random.shuffle(tracks)   # mix the playlists together
        tracks = tracks[:max(limit, 30)]
    return {"query": query, "tracks": tracks}


# ---------- Listening history & Wrapped ----------

def record_listen(body):
    secs = max(0, min(int(body.get("secs") or 0), 6 * 3600))
    if secs < 3 or not body.get("title"):
        return {"ok": False}
    finished = bool(body.get("finished"))
    event = {
        "ts": int(body.get("ts") or time.time()),
        "title": str(body["title"])[:200], "artist": str(body.get("artist") or "")[:200],
        "album": str(body.get("album") or "")[:200], "image": str(body.get("image") or "")[:500],
        "secs": secs, "duration": int(body.get("duration") or 0), "finished": finished,
        "skipped": not finished and secs < 30,   # bailed out within 30 seconds
    }
    with _listens_lock, _retry(lambda: LISTENS_FILE.open("a", encoding="utf-8")) as f:
        f.write(json.dumps(event) + "\n")
    return {"ok": True}


_listens_memo = {"sig": None, "events": []}


def _clean_listen(e):
    """One history line in the shape everything else expects, or None if it isn't usable (so one bad line
    can't break Wrapped, Home or smart shuffle)."""
    if not isinstance(e, dict) or not isinstance(e.get("title"), str) or not e["title"]:
        return None
    try:
        secs, ts = max(0, int(e.get("secs") or 0)), int(e["ts"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    try:
        duration = max(0, int(e.get("duration") or 0))
    except (TypeError, ValueError, OverflowError):
        duration = 0
    text = lambda k: e[k] if isinstance(e.get(k), str) else ""
    finished = bool(e.get("finished"))
    return {"ts": ts, "title": e["title"], "artist": text("artist"), "album": text("album"), "image": text("image"),
            "secs": secs, "duration": duration, "finished": finished,
            "skipped": bool(e["skipped"]) if "skipped" in e else (not finished and secs < 30)}


def _read_listens():
    """Every song you've played (Wrapped, Home and smart shuffle all use it). Kept in memory and only re-read
    when the file changes; after a few years it's tens of thousands of lines. Treat the result as read-only."""
    try:
        st = LISTENS_FILE.stat()
        sig = (st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        return []
    if sig != _listens_memo["sig"]:
        out = []
        with _listens_lock, _retry(lambda: LISTENS_FILE.open(encoding="utf-8")) as f:
            for line in f:
                try:
                    e = _clean_listen(json.loads(line))
                except ValueError:
                    continue   # e.g. half a line from a crash
                if e:
                    out.append(e)
        _listens_memo.update(sig=sig, events=out)
    return _listens_memo["events"]


def song_history():
    """For smart shuffle: when each song was last played, and how often it was played or skipped."""
    out = {}
    for e in _read_listens():
        h = out.setdefault(f'{e["title"]}|{e["artist"]}'.lower(), {"last": 0, "plays": 0, "skips": 0})
        h["last"] = max(h["last"], e["ts"])
        h["plays"] += bool(e["finished"] or e["secs"] >= 30)
        h["skips"] += bool(e.get("skipped"))
    return {"songs": out}


_library_memo = {"sig": None, "tracks": []}


def _library_tracks():
    """Every song in your saved playlists and in the Spotify playlists the app has a copy of.
    Remembered until one of those files changes (big playlists alone can be thousands of songs)."""
    files = sorted(PLAYLIST_CACHE.glob("*.json")) if PLAYLIST_CACHE.exists() else []
    files.append(PLAYLISTS_FILE)
    sig = tuple((str(f), f.stat().st_mtime) for f in files if f.exists())
    if sig != _library_memo["sig"]:
        out = []
        for f in files[:-1]:
            out += _read_json(f, {}).get("tracks", [])
        for pl in _read_json(PLAYLISTS_FILE, []):
            out += pl.get("tracks", [])
        _library_memo.update(sig=sig, tracks=out)
    return _library_memo["tracks"]


def home_data():
    """The personal hub: last song, songs to rediscover, and your top artists this week."""
    events = sorted(_read_listens(), key=lambda e: e["ts"])
    now = time.time()
    counts = lambda e: e["finished"] or e["secs"] >= 30
    songs = {}
    for e in events:
        key = f'{e["title"]}|{e["artist"]}'.lower()
        sg = songs.setdefault(key, {"title": e["title"], "artist": e["artist"], "album": e.get("album", ""),
                                    "image": "", "durationMs": e.get("duration", 0) * 1000, "plays": 0, "last": 0})
        sg["plays"] += bool(counts(e)); sg["last"] = e["ts"]; sg["image"] = e.get("image") or sg["image"]

    # Rediscover: songs you played at least twice but not in the last 3 weeks...
    old = [x for x in songs.values() if x["plays"] >= 2 and now - x["last"] > 21 * 86400]
    rediscover = [{**x, "why": f'Last played {int((now - x["last"]) // 86400)} days ago'}
                  for x in sorted(old, key=lambda x: -x["plays"])[:12]]
    # ...topped up with songs from your playlists you haven't played in the app yet.
    if len(rediscover) < 12:
        seen, extra = set(songs), []
        for t in _library_tracks():
            k = f'{t.get("title", "")}|{t.get("artist", "")}'.lower()
            if t.get("title") and k not in seen:
                seen.add(k); extra.append(t)
        for t in random.sample(extra, min(len(extra), 12 - len(rediscover))):
            rediscover.append({**{k: t.get(k) for k in ("title", "artist", "album", "image", "durationMs", "id", "video")},
                               "why": "From your playlists, not played here yet"})

    # Your artists: this week if you've listened this week, otherwise all time.
    def top_artists(evs):
        artists = {}
        for e in evs:
            name = _first_artist(e["artist"]) or "Unknown"
            a = artists.setdefault(name.lower(), {"name": name, "secs": 0, "image": "", "songs": {}})
            a["secs"] += e["secs"]; a["image"] = e.get("image") or a["image"]
            sg = a["songs"].setdefault(e["title"].lower(), {"title": e["title"], "artist": e["artist"], "album": e.get("album", ""),
                                                            "image": e.get("image", ""), "durationMs": e.get("duration", 0) * 1000, "plays": 0})
            sg["plays"] += 1
        ranked = sorted(artists.values(), key=lambda a: -a["secs"])[:8]
        return [{"name": a["name"], "minutes": round(a["secs"] / 60), "image": a["image"],
                 "songs": sorted(a["songs"].values(), key=lambda x: -x["plays"])[:3]} for a in ranked]
    week = [e for e in events if now - e["ts"] < 7 * 86400]
    return {
        "last": events[-1] if events else None,
        "rediscover": rediscover,
        "artists": top_artists(week or events),
        "artistsRange": "this week" if week else "all time",
        "librarySize": len({f'{t.get("title", "")}|{t.get("artist", "")}'.lower() for t in _library_tracks()}),
    }


def _streaks(days_with_music):
    """Current and longest run of consecutive days with at least one song."""
    if not days_with_music:
        return 0, 0
    ordered = sorted(days_with_music)
    longest = run = 1
    for a, b in zip(ordered, ordered[1:]):
        run = run + 1 if (b - a).days == 1 else 1
        longest = max(longest, run)
    today = datetime.date.today()
    day = today if today in days_with_music else today - datetime.timedelta(days=1)  # today isn't over yet
    current = 0
    while day in days_with_music:
        current += 1
        day -= datetime.timedelta(days=1)
    return current, longest


def listening_stats(days):
    events = _read_listens()
    since = time.time() - days * 86400 if days else 0
    ev = [e for e in events if e["ts"] >= since]
    counts = lambda e: e["finished"] or e["secs"] >= 30   # a "play" = finished or listened 30 s+
    primary = lambda a: _first_artist(a) or "Unknown artist"

    artists, songs, skips = {}, {}, {}
    hours = [0.0] * 24
    for e in ev:
        a = artists.setdefault(primary(e["artist"]), {"name": primary(e["artist"]), "secs": 0, "plays": 0, "image": ""})
        a["secs"] += e["secs"]; a["plays"] += counts(e); a["image"] = e.get("image") or a["image"]
        key = (e["title"].lower(), e["artist"].lower())
        sg = songs.setdefault(key, {"title": e["title"], "artist": e["artist"], "image": "", "secs": 0, "plays": 0})
        sg["secs"] += e["secs"]; sg["plays"] += counts(e); sg["image"] = e.get("image") or sg["image"]
        if e["skipped"]:
            sk = skips.setdefault(key, {"title": e["title"], "artist": e["artist"], "image": e.get("image", ""), "skips": 0})
            sk["skips"] += 1
        hours[datetime.datetime.fromtimestamp(e["ts"]).hour] += e["secs"] / 60

    # Minutes over time: per day for short ranges, per week for a year, per month for all time.
    dates = [datetime.datetime.fromtimestamp(e["ts"]).date() for e in ev]
    today = datetime.date.today()
    if days and days <= 31:
        unit, start = "day", today - datetime.timedelta(days=days - 1)
        key_of = lambda d: d
        keys = [start + datetime.timedelta(days=i) for i in range(days)]
    elif days and days <= 366:
        unit = "week"
        key_of = lambda d: d - datetime.timedelta(days=d.weekday())
        first = key_of(today - datetime.timedelta(days=days - 1))
        keys = [first + datetime.timedelta(weeks=i) for i in range((key_of(today) - first).days // 7 + 1)]
    else:
        unit = "month"
        key_of = lambda d: d.replace(day=1)
        first = key_of(min(dates)) if dates else key_of(today)
        keys, k = [], first
        while k <= today:
            keys.append(k)
            k = (k.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    minutes = dict.fromkeys(keys, 0.0)
    for e, d in zip(ev, dates):
        k = key_of(d)
        if k in minutes:
            minutes[k] += e["secs"] / 60

    current, longest = _streaks({datetime.datetime.fromtimestamp(e["ts"]).date() for e in events if counts(e)})
    top = lambda d, key, n: sorted(d.values(), key=key, reverse=True)[:n]
    return {
        "days": days,
        "totalMinutes": round(sum(e["secs"] for e in ev) / 60),
        "plays": sum(counts(e) for e in ev),
        "artists": len(artists), "songs": len(songs),
        "streak": {"current": current, "longest": longest},
        "topArtists": [{**a, "minutes": round(a["secs"] / 60)} for a in top(artists, lambda a: a["secs"], 10)],
        "topSongs": [{**x, "minutes": round(x["secs"] / 60)} for x in top(songs, lambda x: (x["plays"], x["secs"]), 10)],
        "mostSkipped": [x for x in top(skips, lambda x: x["skips"], 5) if x["skips"] >= 2],
        "overTime": {"unit": unit, "points": [{"date": k.isoformat(), "minutes": round(v)} for k, v in minutes.items()]},
        "byHour": [round(h) for h in hours],
        "since": min((e["ts"] for e in events), default=None),
    }


# ---------- Lyrics ----------
# Time-synced lyrics from LRCLIB (lrclib.net, a free, open lyrics database; no account). Only the song's
# title, artist, album and length are sent. Answers are kept in lyrics_cache.json so each song is looked up once.

LYRICS_FILE = DATA_DIR / "lyrics_cache.json"
_lyrics_lock = threading.Lock()
_lyrics_cache = None


def _lrclib(path, params):
    url = "https://lrclib.net/api/" + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "Sonora/1.0 (personal music player)", "Accept": "application/json"})
    for attempt in range(3):   # LRCLIB sometimes answers "busy" (503) and is fine a moment later
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code < 500 or attempt == 2:
                raise
        except urllib.error.URLError:
            if attempt == 2:
                raise
        time.sleep(0.7 * (attempt + 1))


def lyrics(title, artist, album="", duration=0):
    global _lyrics_cache
    key = f"{_main_artist(artist)} - {title}".lower().strip()
    with _lyrics_lock:
        if _lyrics_cache is None:
            _lyrics_cache = _read_json(LYRICS_FILE, {})
        hit = _lyrics_cache.get(key)
    if hit and (hit.get("synced") or hit.get("plain") or hit.get("instrumental") or time.time() - hit.get("at", 0) < 3 * 86400):
        return hit   # (not found: ask again after 3 days, in case someone has added it)

    clean = re.sub(r"\s*[-(\[][^-()\[\]]*(remaster|version|mono|stereo|feat\.?|ft\.?|with )[^)\]]*[)\]]?", "", title, flags=re.I).strip() or title
    first = _first_artist(artist)
    found = None
    if duration:   # exact lookup: title, artist, album and length (within a couple of seconds)
        try:
            found = _lrclib("get", {"track_name": clean, "artist_name": first, "album_name": album or "", "duration": round(duration)})
        except (OSError, ValueError):
            found = None   # a hiccup: the search below usually finds it anyway
    if not found or not (found.get("syncedLyrics") or found.get("plainLyrics") or found.get("instrumental")):
        results = _lrclib("search", {"track_name": clean, "artist_name": first}) or []
        def score(r):   # prefer properly synced lyrics, then the closest length
            ok = len(re.findall(r"\[\d+:\d\d", r.get("syncedLyrics") or "")) >= 3
            return (not ok, abs((r.get("duration") or 0) - duration) if duration else 0)
        results = [r for r in results if r.get("syncedLyrics") or r.get("plainLyrics") or r.get("instrumental")]
        if duration:
            results = [r for r in results if abs((r.get("duration") or 0) - duration) <= 8] or results
        found = min(results, key=score) if results else None
    synced = (found or {}).get("syncedLyrics") or ""
    if len(re.findall(r"\[\d+:\d\d(?:[.:]\d+)?\]", synced)) < 3:   # some entries have placeholder times: not really synced
        synced = ""
    out = {"synced": synced, "plain": (found or {}).get("plainLyrics") or "",
           "instrumental": bool((found or {}).get("instrumental")), "at": time.time()}
    with _lyrics_lock:
        _lyrics_cache[key] = out
        if len(_lyrics_cache) > 3000:
            for k in list(_lyrics_cache)[:500]:
                del _lyrics_cache[k]
        _write_json(LYRICS_FILE, _lyrics_cache)
    return out


WRAPPED_NAMES = {7: "Last 7 days", 30: "Last 30 days", 365: "This year", 0: "All time"}


def wrapped_playlist(days, size=50):
    """Your most played songs for a Wrapped range, saved as a playlist ("Your Top Songs · Last 30 days").
    Saving again updates the same playlist, so it stays current."""
    since = time.time() - days * 86400 if days else 0
    songs = {}
    for e in _read_listens():
        if e["ts"] < since:
            continue
        sg = songs.setdefault((e["title"].lower(), e["artist"].lower()), {
            "title": e["title"], "artist": e["artist"], "album": e.get("album", ""), "image": e.get("image", ""),
            "durationMs": (e.get("duration") or 0) * 1000, "plays": 0, "secs": 0})
        sg["plays"] += bool(e["finished"] or e["secs"] >= 30)
        sg["secs"] += e["secs"]
        sg["image"] = e.get("image") or sg["image"]
        sg["album"] = e.get("album") or sg["album"]
    top = sorted((x for x in songs.values() if x["plays"]), key=lambda x: (x["plays"], x["secs"]), reverse=True)[:size]
    if not top:
        raise ValueError("No plays in that range yet")
    name = f"Your Top Songs · {WRAPPED_NAMES.get(days, f'Last {days} days')}"
    tracks = [{k: x[k] for k in ("title", "artist", "album", "image", "durationMs")} for x in top]
    existing = next((p for p in playlists_api("GET", None, {}) if p["name"] == name), None)
    return playlists_api("POST", existing["id"] if existing else None, {"name": name, "tracks": tracks})


# ---------- HTTP ----------

TOKEN_FREE = {"/api/pair"}   # "Connect this browser": opens a new Sonora tab that has the key (it never hands it out)
_pair = {"at": 0.0}


class Handler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep connections open between requests

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(STATIC), **kw)

    def log_message(self, fmt, *args):
        pass

    # ---- Who may talk to Sonora ----
    # Listening on 127.0.0.1 keeps other devices out, but web pages open in your browser can still send
    # requests to 127.0.0.1. So: only requests addressed to localhost / 127.0.0.1 (a site that points its
    # own name at 127.0.0.1, "DNS rebinding", gets refused), and nothing a page from another site sends to
    # the API. Sonora's own pages and local programs (the desktop app, the Stream Deck plugin) are fine.
    def _allowed(self):
        port = self.server.server_address[1]
        hosts = {f"localhost:{port}", f"127.0.0.1:{port}", f"[::1]:{port}"}
        host = (self.headers.get("Host") or "").lower()
        origin = self.headers.get("Origin")
        api = urllib.parse.urlparse(self.path).path.startswith("/api/")
        reason = None
        if host not in hosts:
            reason = "Sonora only answers requests to localhost"
        elif origin is not None and origin.lower() not in {f"http://{h}" for h in hosts}:
            reason = "Requests from other websites aren't allowed"
        elif api and self.headers.get("Sec-Fetch-Site") == "cross-site":
            reason = "Requests from other websites aren't allowed"
        if reason:
            self._json(403, {"error": reason})
            return False
        if api and urllib.parse.urlparse(self.path).path not in TOKEN_FREE and not self._has_token():
            self._json(401, {"error": "This window isn't connected to Sonora", "connect": True})
            return False
        return True

    def _has_token(self):
        given = self.headers.get("X-Sonora-Token") or \
            urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("t", [""])[0]
        return hmac.compare_digest(given.encode(), api_token().encode())

    def _body(self, limit=20_000_000):
        """The request's body, refusing absurd sizes (a full 10,000-song queue is a few MB)."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > limit:
            raise ValueError("Request too large")
        return self.rfile.read(n) if n else b""

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "frame-ancestors 'self'")   # no hidden framing by other sites
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        if urllib.parse.urlparse(self.path).path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        else:   # pages and images: always check for a newer version (unchanged ones still load from cache)
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def list_directory(self, path):   # no folder listings
        self.send_error(404)
        return None

    def _json(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._allowed():
            return
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if parsed.path == "/api/state":
                with _state_lock:
                    body = json.dumps(_state_cached()).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            if parsed.path == "/api/ytsearch":
                return self._json(200, youtube_search(qs.get("q", [""])[0]))
            if parsed.path == "/api/youtube":
                return self._json(200, youtube_import(qs.get("url", [""])[0]))
            if parsed.path == "/api/playlist/changes":
                return self._json(200, playlist_changes(qs.get("url", [""])[0]))
            if parsed.path == "/api/playlist":
                url = qs.get("url", [""])[0]
                return self._json(200, with_extras(url, get_spotify_tracks_cached(url)))
            if parsed.path == "/api/library":
                return self._json(200, library_api())
            if parsed.path == "/api/ping":   # a window checking that it's connected
                return self._json(200, {"ok": True})
            if parsed.path == "/api/nowplaying":
                return self._json(200, now_playing())
            if parsed.path == "/api/viz/stream":
                return self._viz_stream()
            if parsed.path == "/api/control/events":
                return self._control_events(qs.get("id", [""])[0][:40] or str(time.time()))
            if parsed.path == "/api/settings":
                return self._json(200, _read_json(SETTINGS_FILE, {}))
            if parsed.path == "/api/lyrics":
                return self._json(200, lyrics(qs.get("title", [""])[0], qs.get("artist", [""])[0],
                                              qs.get("album", [""])[0], float(qs.get("dur", ["0"])[0] or 0)))
            if parsed.path == "/api/discord":
                import discord_status
                return self._json(200, discord_status.status(DATA_DIR))
            if parsed.path == "/api/search":
                return self._json(200, search_youtube(
                    qs.get("title", [""])[0],
                    qs.get("artist", [""])[0],
                    int(qs.get("ms", ["0"])[0] or 0),
                    qs.get("reject", [""])[0] or None,
                    [v for v in qs.get("skip", [""])[0].split(",") if v],
                ))
            if parsed.path == "/api/musicvideo":
                return self._json(200, search_music_video(
                    qs.get("title", [""])[0], qs.get("artist", [""])[0], int(qs.get("ms", ["0"])[0] or 0)))
            if parsed.path == "/api/prep":  # warm up the next song's audio so it starts instantly
                audio_info(qs.get("v", [""])[0])
                return self._json(200, {"ok": True})
            if parsed.path.startswith("/api/audio/"):
                return self._stream_audio(parsed.path.rsplit("/", 1)[1])
            if parsed.path.startswith("/api/playlists"):
                return self._json(200, playlists_api("GET", self._pid(parsed.path), {}))
            if parsed.path == "/api/downloads":
                return self._json(200, list_downloads())
            if parsed.path == "/api/home":
                return self._json(200, home_data())
            if parsed.path == "/api/history":
                return self._json(200, song_history())
            if parsed.path == "/api/stats":
                return self._json(200, listening_stats(int(qs.get("days", ["0"])[0] or 0)))
            if parsed.path == "/api/profile":
                return self._json(200, _read_json(PROFILE_FILE, {"playlists": []}))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except Exception as e:  # surface errors to the UI
            try:
                return self._json(400, {"error": str(e)})
            except OSError:
                return
        return super().do_GET()

    def _control_events(self, client):
        """A Sonora window listens here for remote-control commands (Server-Sent Events)."""
        q = queue.Queue()
        with _control_lock:
            _control_clients.pop(client, None)
            _control_clients[client] = q
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.close_connection = True
        if _viz["subscribers"]:
            q.put({"action": "vizon"})   # a remote is already showing the visualizer
        try:
            self.wfile.write(b": connected\n\n"); self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15)
                    self.wfile.write(f"data: {json.dumps(msg)}\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")   # keeps the connection alive; fails once the window is gone
                self.wfile.flush()
        except OSError:
            pass
        finally:
            with _control_lock:
                if _control_clients.get(client) is q:
                    del _control_clients[client]

    def _viz_stream(self):
        """The Stream Deck plugin (or any remote) receives live visualizer levels here, ~12 times a second."""
        with _control_lock:
            _viz["subscribers"] += 1
            first = _viz["subscribers"] == 1
        if first:
            _broadcast({"action": "vizon"})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.close_connection = True
        sent, quiet = 0.0, 0
        try:
            self.wfile.write(b": connected\n\n"); self.wfile.flush()
            while True:
                time.sleep(0.08)
                if _viz["at"] > sent:
                    sent = _viz["at"]; quiet = 0
                    self.wfile.write(f"data: {json.dumps(_viz['bands'])}\n\n".encode())
                else:
                    quiet += 1
                    if quiet % 12:
                        continue
                    self.wfile.write(b": idle\n\n")   # once a second when there's nothing new
                self.wfile.flush()
        except OSError:
            pass
        finally:
            with _control_lock:
                _viz["subscribers"] -= 1
                last = _viz["subscribers"] == 0
            if last:
                _broadcast({"action": "vizoff"})

    @staticmethod
    def _pid(path):
        parts = path.strip("/").split("/")
        return parts[2] if len(parts) > 2 else None

    def _stream_audio(self, video_id):
        for attempt in range(3):
            info = audio_info(video_id, refresh=attempt > 0)
            headers = dict(info["headers"])
            if self.headers.get("Range"):
                headers["Range"] = self.headers["Range"]
            try:
                upstream = urllib.request.urlopen(urllib.request.Request(info["url"], headers=headers), timeout=20)
                break
            except urllib.error.HTTPError as e:
                if e.code != 403 or attempt == 2:  # 403: the link expired or YouTube refused it; try a fresh one
                    raise
        with upstream:
            self.send_response(upstream.status)
            self.send_header("Content-Type", info["type"])
            for h in ("Content-Length", "Content-Range"):
                if upstream.headers.get(h):
                    self.send_header(h, upstream.headers[h])
            if not upstream.headers.get("Content-Length"):
                self.send_header("Connection", "close")  # no length: the end of the stream marks the end
                self.close_connection = True
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            while chunk := upstream.read(64 * 1024):
                self.wfile.write(chunk)

    def do_DELETE(self):
        if not self._allowed():
            return
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/downloads/"):  # cancel a download
            job = _jobs.get(self._pid(path))
            if job:
                job["cancel"] = True
            return self._json(200, {"ok": bool(job)})
        if path == "/api/listens":  # "Clear history" in Wrapped
            with _listens_lock:
                _retry(lambda: LISTENS_FILE.unlink(missing_ok=True))
            return self._json(200, {"ok": True})
        if not path.startswith("/api/playlists/"):
            return self._json(404, {"error": "not found"})
        try:
            return self._json(200, playlists_api("DELETE", self._pid(path), {}))
        except Exception as e:
            return self._json(400, {"error": str(e)})

    def do_HEAD(self):
        if self._allowed():
            super().do_HEAD()

    def do_POST(self):
        if not self._allowed():
            return
        try:
            return self._post()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except (ValueError, RecursionError) as e:   # e.g. too large, or not JSON
            try:
                return self._json(400, {"error": str(e) or "bad request"})
            except OSError:
                return
        except Exception as e:   # never leave a request hanging or dropped
            print("Request failed:", self.path, repr(e))
            try:
                return self._json(500, {"error": "Something went wrong"})
            except OSError:
                return

    def _post(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/radio":
            try:
                return self._json(200, radio_tracks(json.loads(self._body() or b"{}")))
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/downloads":
            try:
                return self._json(200, start_download(json.loads(self._body() or b"{}")))
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/downloads/open":   # show the downloads folder in File Explorer
            self._body()
            job = _jobs.get(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id", [""])[0])
            target = pathlib.Path(job["folder"]) if job else DOWNLOAD_ROOT
            target.mkdir(parents=True, exist_ok=True)
            os.startfile(str(target))
            return self._json(200, {"ok": True})
        if path == "/api/listen":
            try:
                return self._json(200, record_listen(json.loads(self._body() or b"{}")))
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/log":   # errors from the page, so problems inside the desktop app can be seen in sonora.log
            text = self._body(20000).decode("utf-8", "replace")
            print(time.strftime("%Y-%m-%d %H:%M:%S"), "[page]", text, flush=True)
            return self._json(200, {"ok": True})
        if path == "/api/control" or path.startswith("/api/control/"):
            try:
                body = json.loads(self._body(10000) or b"{}")
                action = body.get("action") or path.rsplit("/", 1)[-1]
                return self._json(200, control(action, body.get("value")))
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/viz":   # a Sonora window sending its visualizer levels (only while a remote shows them)
            try:
                bands = json.loads(self._body(4000) or b"{}").get("b", [])
                _viz["bands"] = [max(0, min(100, int(v))) for v in bands[:64]]
                _viz["at"] = time.time()
                return self._json(200, {"ok": True})
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/nowplaying":   # a Sonora window reporting what it's playing
            try:
                body = json.loads(self._body() or b"{}")
                with _control_lock:
                    cur = _now_playing
                    # With two Sonora windows open (say the app and a browser tab), the one that's playing
                    # stays in charge: a paused window can't take over while another is playing.
                    busy = (cur.get("playing") and cur.get("client") != body.get("client") and not body.get("playing")
                            and cur.get("client") in _control_clients and time.time() - cur.get("at", 0) < 20)
                    if not busy:
                        _now_playing.clear(); _now_playing.update(body); _now_playing["at"] = time.time()
                return self._json(200, {"ok": True})
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/wrapped/playlist":   # Wrapped > Save as playlist
            try:
                body = json.loads(self._body(1000) or b"{}")
                return self._json(200, wrapped_playlist(int(body.get("days", 30))))
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/discord":   # save the Discord application ID (Look > Show on Discord)
            try:
                cid = str(json.loads(self._body(1000) or b"{}").get("clientId", "")).strip()
                if not re.fullmatch(r"\d{15,22}", cid):
                    raise ValueError("That doesn't look like an Application ID (it's a long number)")
                _write_json(DATA_DIR / "discord.json", {"clientId": cid})
                return self._json(200, {"ok": True})
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/mini":   # the desktop app's mini player window
            body = json.loads(self._body(1000) or b"{}")
            if not MINI_HANDLER:
                return self._json(400, {"error": "The mini player window is part of the desktop app"})
            return self._json(200, {"open": MINI_HANDLER(body.get("open", "toggle"), body.get("size"))})
        if path == "/api/pair":   # a browser tab without the key: open Sonora in a new tab that has it
            self._body(1000)
            if time.time() - _pair["at"] > 3:
                _pair["at"] = time.time()
                port = self.server.server_address[1]
                webbrowser.open(f"http://localhost:{port}/#token={api_token()}")
            return self._json(200, {"ok": True})
        if path == "/api/focus":   # the desktop app was opened again: bring its window to the front
            self._body()
            if FOCUS_HANDLER:
                FOCUS_HANDLER()
            return self._json(200, {"ok": bool(FOCUS_HANDLER)})
        if path == "/api/settings":   # volume, EQ, colours, recent links... from the browser version
            try:
                data = json.loads(self._body(2_000_000) or b"{}")
                if not isinstance(data, dict):
                    raise ValueError("bad settings")
                # {set: {...}, remove: [...]}: just the settings this window changed, merged into the shared copy,
                # so two open windows never undo each other. (A plain {...} from an older page is merged the same way.)
                changes = data.get("set") if isinstance(data.get("set"), dict) else \
                    ({} if "set" in data or "remove" in data else data)
                remove = data.get("remove") if isinstance(data.get("remove"), list) else []
                if changes or remove:
                    with _settings_lock:
                        cur = _read_json(SETTINGS_FILE, {})
                        cur.update({str(k): str(v) for k, v in changes.items()})
                        for k in remove:
                            cur.pop(str(k), None)
                        _write_json(SETTINGS_FILE, cur)
                return self._json(200, {"ok": True})
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path.startswith("/api/playlists") or path in ("/api/profile", "/api/library"):
            try:
                body = json.loads(self._body() or b"{}")
                if path == "/api/library":
                    return self._json(200, library_api(body))
                if path == "/api/profile":
                    return self._json(200, save_profile(body))
                return self._json(200, playlists_api("POST", self._pid(path), body))
            except Exception as e:
                return self._json(400, {"error": str(e)})
        # The queue lives in a file here instead of browser storage, which tops out around 5 MB.
        if path != "/api/state":
            return self._json(404, {"error": "not found"})
        try:
            new = json.loads(self._body(60_000_000))   # a huge queue (e.g. a 10,000-song playlist) is a few MB
        except (ValueError, RecursionError):
            return self._json(400, {"error": "bad json"})
        # The shape Sonora's page sends: {queue: [...], idx, source, rev} or {patch: true, idx, matches, ...}
        if (not isinstance(new, dict) or not isinstance(new.get("queue", []), list)
                or not isinstance(new.get("matches", {}), dict)
                or not isinstance(new.get("idx", 0), int) or not isinstance(new.get("rev", 0), int)
                or (not new.get("patch") and "queue" not in new)):
            return self._json(400, {"error": "That isn't a queue"})
        with _state_lock:
            cur = _state_cached()
            rev = cur.get("rev", 0)
            # A tab holding an older copy of the queue (e.g. a second tab or window) must not
            # overwrite newer changes, so every save says which version it was based on.
            if "rev" in new and new["rev"] != rev:
                return self._json(409, {"error": "stale", "rev": rev})
            if new.pop("patch", False):   # same songs in the same order: the position and/or new YouTube matches
                matches = new.get("matches") or {}
                if matches:
                    for t in cur.get("queue", []):
                        key = str(t.get("seq"))
                        if key in matches:
                            if matches[key]:
                                t["video"] = matches[key]
                            else:
                                t.pop("video", None)
                new = {**cur, **{k: new[k] for k in ("idx", "source") if k in new}}
            new["rev"] = rev + 1
            _state_mem["state"] = new
            _state_mem["dirty"] = True
        _schedule_state_write()
        return self._json(200, {"ok": True, "rev": new["rev"]})


class Server(ThreadingHTTPServer):
    """The web server. Asks Windows for sole use of the port: by default a second copy of Sonora could
    quietly share it, and the two would each answer some requests."""
    allow_reuse_address = False
    daemon_threads = True

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], ConnectionError):
            return   # the other end hung up (a closed tab, a skipped song): normal, not worth a page of log
        super().handle_error(request, client_address)

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()
        _start_extras()


_extras_started = False


def _start_extras():
    """Background helpers that run while this copy of Sonora is serving (once per process)."""
    global _extras_started
    if _extras_started:
        return
    _extras_started = True
    def warm_up():
        try:
            _need_ytdlp()
        except RuntimeError as e:
            print(e)
    threading.Thread(target=warm_up, daemon=True, name="load-yt-dlp").start()
    try:
        import discord_status
        discord_status.start(now_playing, DATA_DIR, SETTINGS_FILE)
    except Exception as e:
        print("Discord status unavailable:", e)


if __name__ == "__main__":
    moved = migrate_data()
    if moved:
        print(f"Moved your data to {DATA_DIR}: {', '.join(moved)}")
        _load_cache()   # the YouTube matches file may have just moved
    url = f"http://localhost:{PORT}"
    connect = f"{url}/#token={api_token()}"   # the key rides in the part of the address that's never sent anywhere
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:   # Sonora is already running (e.g. the desktop app): open the browser onto it instead
        print(f"Sonora is already running at {url}")
        if "--no-browser" not in sys.argv:
            webbrowser.open(connect)
        sys.exit(0)
    print(f"Running at {url}  (Ctrl+C to stop)")
    if "--no-browser" not in sys.argv:
        threading.Timer(0.8, lambda: webbrowser.open(connect)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        flush_state()
        _save_cache()
