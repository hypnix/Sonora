"""Sonora's data folder: where each file lives, saving and loading them safely (Windows file locks,
.bak copies, damaged files set aside), the queue kept in memory, moving old data, and Sonora's key."""
import json
import pathlib
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent   # the Sonora folder (this file is in its sonora/ folder)
# Your data lives in a local folder that OneDrive doesn't sync (this app's folder is on the Desktop,
# which OneDrive uploads every time a file changes, and the queue and match files change constantly).
LOCAL_APPDATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
DATA_DIR = LOCAL_APPDATA / "Sonora"
OLD_DATA_DIR = LOCAL_APPDATA / "Playlist Queue"   # the app's name before it became Sonora
CACHE_FILE = DATA_DIR / "yt_cache.json"
STATE_FILE = DATA_DIR / "queue_state.json"
PLAYLISTS_FILE = DATA_DIR / "playlists.json"
PROFILE_FILE = DATA_DIR / "profile.json"


SETTINGS_FILE = DATA_DIR / "browser_settings.json"  # the browser version's settings, so the desktop app can copy them
LIBRARY_FILE = DATA_DIR / "library.json"  # pinned playlists, and songs you added to Spotify playlists here
LISTENS_FILE = DATA_DIR / "listens.jsonl"  # your listening history (one line per song you played), for Wrapped
PLAYLIST_CACHE = DATA_DIR / "cache"  # copies of Spotify playlists, so ones you've opened before load instantly
DATA_FILES = ("yt_cache.json", "queue_state.json", "playlists.json", "profile.json", "listens.jsonl", "cache", "library.json")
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
        try:   # (retried: antivirus can hold the file for a moment, and a new key would lock out the other windows)
            value = _retry(lambda: path.read_text(encoding="utf-8")).strip()
        except FileNotFoundError:
            pass
        if not re.fullmatch(r"[\w-]{24,}", value):
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            value = secrets.token_urlsafe(24)
            try:   # create it only if it doesn't exist yet, so two copies of Sonora starting at once agree on one key
                with open(path, "x", encoding="utf-8") as f:
                    f.write(value)
            except FileExistsError:
                time.sleep(0.2)
                value = _retry(lambda: path.read_text(encoding="utf-8")).strip() or value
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


# ---------- Downloads (save songs as audio files for offline listening) ----------
# Each download job works through its songs in the background: find the YouTube match if needed,
# save the audio as .m4a with yt-dlp, then write title/artist/album/cover art into the file.

DOWNLOAD_ROOT = pathlib.Path.home() / "Music" / "Sonora"
OLD_DOWNLOAD_ROOT = pathlib.Path.home() / "Music" / "Playlist Queue"


# ---------- Lyrics ----------
# Time-synced lyrics from LRCLIB (lrclib.net, a free, open lyrics database; no account). Only the song's
# title, artist, album and length are sent. Answers are kept in lyrics_cache.json so each song is looked up once.

LYRICS_FILE = DATA_DIR / "lyrics_cache.json"
