"""Shared setup for Sonora's tests: every test runs against a fresh, empty data folder in a temp directory,
so your real playlists, queue and history are never read or touched. Nothing here goes to the internet."""
import atexit
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
_HOME = tempfile.mkdtemp(prefix="sonora-tests-")
atexit.register(shutil.rmtree, _HOME, True)
os.environ["LOCALAPPDATA"] = _HOME   # must be set before server is imported: it decides where the data folder is
sys.path.insert(0, str(ROOT))

import server  # noqa: E402

assert pathlib.Path(_HOME) in server.DATA_DIR.parents, "tests must never use the real data folder"

_FILES = {"CACHE_FILE": "yt_cache.json", "STATE_FILE": "queue_state.json", "PLAYLISTS_FILE": "playlists.json",
          "PROFILE_FILE": "profile.json", "SETTINGS_FILE": "browser_settings.json", "LIBRARY_FILE": "library.json",
          "LISTENS_FILE": "listens.jsonl", "LYRICS_FILE": "lyrics_cache.json"}


class SonoraTest(unittest.TestCase):
    """Points every data file at a new empty folder and clears what the server keeps in memory."""

    def setUp(self):
        self.dir = pathlib.Path(tempfile.mkdtemp(dir=_HOME))
        self.saved = {name: getattr(server, name) for name in (*_FILES, "DATA_DIR", "PLAYLIST_CACHE", "DOWNLOAD_ROOT",
                                                               "OLD_DATA_DIR", "OLD_DOWNLOAD_ROOT")}
        server.DATA_DIR = self.dir
        for name, file in _FILES.items():
            setattr(server, name, self.dir / file)
        server.PLAYLIST_CACHE = self.dir / "cache"
        server.DOWNLOAD_ROOT = self.dir / "Music" / "Sonora"
        server.OLD_DATA_DIR = self.dir / "old-data"
        server.OLD_DOWNLOAD_ROOT = self.dir / "old-music"
        server._state_mem.update(state=None, dirty=False, timer=None)
        server._listens_memo.update(sig=None, events=[])
        server._library_memo.update(sig=None, tracks=[])
        server._known_artists.update(at=0, names=[])
        server._lyrics_cache = None
        server._cache = {}
        server._audio_failed.clear()
        server._audio_cache.clear()

    def tearDown(self):
        for t in (server._state_mem.get("timer"), server._save_timer):   # background saves a test set off
            if t:
                t.cancel()
        for name, value in self.saved.items():
            setattr(server, name, value)
        shutil.rmtree(self.dir, ignore_errors=True)
