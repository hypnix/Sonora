"""Saving and loading data files: concurrent saves on Windows, damaged files, backups, the queue."""
import json
import os
import threading
import time
import unittest
from unittest import mock

from helpers import SonoraTest, library, storage, youtube


class SavesUnderLoad(SonoraTest):
    def test_saves_and_reads_racing_each_other_all_succeed(self):
        path = storage.LIBRARY_FILE
        storage._write_json(path, {"pins": []})
        stop, read_errors, write_errors = threading.Event(), [], []

        def sonora_reader():
            while not stop.is_set():
                try:
                    self.assertIsInstance(storage._read_json(path, {}), dict)
                except Exception as e:
                    read_errors.append(repr(e))

        def outside_reader():   # like antivirus or the Discord status thread: opens the file without Sonora's lock
            while not stop.is_set():
                try:
                    path.read_text(encoding="utf-8")
                except OSError:
                    pass
                time.sleep(0.01)

        threads = [threading.Thread(target=sonora_reader) for _ in range(2)] + [threading.Thread(target=outside_reader)]
        for t in threads:
            t.start()
        try:
            for i in range(300):
                try:
                    storage._write_json(path, {"pins": [str(i)]})
                except Exception as e:
                    write_errors.append(repr(e))
        finally:
            stop.set()
            for t in threads:
                t.join()
        self.assertEqual(write_errors, [])
        self.assertEqual(read_errors, [])
        self.assertEqual(json.loads(path.read_text())["pins"], ["299"])
        self.assertEqual(list(self.dir.glob("*.tmp")), [])

    def test_briefly_locked_file_is_retried(self):
        calls = []

        def flaky():
            calls.append(1)
            if len(calls) < 3:
                raise PermissionError("in use")
            return "ok"
        self.assertEqual(storage._retry(flaky), "ok")
        self.assertEqual(len(calls), 3)

    def test_file_that_stays_locked_reports_the_error(self):
        with mock.patch.object(time, "sleep"):
            with self.assertRaises(PermissionError):
                storage._retry(lambda: (_ for _ in ()).throw(PermissionError("in use")))


class DamagedFiles(SonoraTest):
    def playlists(self, n):
        return [{"id": f"p{i}", "name": f"Mine {i}", "tracks": [{"title": "x"}], "created": 0, "updated": 0} for i in range(n)]

    def test_damaged_file_is_kept_aside_and_the_backup_used(self):
        storage._write_json(storage.PLAYLISTS_FILE, self.playlists(3))
        storage._write_json(storage.PLAYLISTS_FILE, self.playlists(4))   # the 3-playlist version is now the .bak
        storage.PLAYLISTS_FILE.write_text(storage.PLAYLISTS_FILE.read_text()[:-7], encoding="utf-8")
        names = [p["name"] for p in library.playlists_api("GET", None, {})]
        self.assertEqual(names, ["Mine 0", "Mine 1", "Mine 2"])
        corrupt = list(self.dir.glob("playlists.json.corrupt-*"))
        self.assertEqual(len(corrupt), 1)
        self.assertIn("Mine 3", corrupt[0].read_text())   # the damaged copy is kept, never overwritten

    def test_saving_after_a_damaged_file_never_loses_it(self):
        storage.PLAYLISTS_FILE.write_text(json.dumps(self.playlists(3))[:-5], encoding="utf-8")   # no backup at all
        library.playlists_api("POST", None, {"name": "New one", "tracks": [{"title": "y"}]})
        corrupt = list(self.dir.glob("playlists.json.corrupt-*"))
        self.assertEqual(len(corrupt), 1)
        self.assertIn("Mine 2", corrupt[0].read_text())

    def test_wrong_kind_of_data_is_treated_as_damaged(self):
        storage.SETTINGS_FILE.write_text("[]", encoding="utf-8")
        self.assertEqual(library.library_api(None)["pins"], [])
        self.assertTrue(list(self.dir.glob("browser_settings.json.corrupt-*")))

    def test_missing_file_comes_back_from_its_backup(self):
        storage._write_json(storage.PLAYLISTS_FILE, self.playlists(2))
        storage._write_json(storage.PLAYLISTS_FILE, self.playlists(3))
        storage.PLAYLISTS_FILE.unlink()   # as if Sonora stopped between the two renames of a save
        self.assertEqual(len(library.playlists_api("GET", None, {})), 2)
        self.assertTrue(storage.PLAYLISTS_FILE.exists())

    def test_nothing_saved_yet_gives_the_default(self):
        self.assertEqual(storage._read_json(self.dir / "nothing.json", {"a": 1}), {"a": 1})
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_damaged_youtube_matches_file(self):
        storage.CACHE_FILE.write_text("{nope", encoding="utf-8")
        youtube._load_cache()
        self.assertIsInstance(youtube._cache, dict)
        self.assertTrue(list(self.dir.glob("yt_cache.json.corrupt-*")))


class Startup(SonoraTest):
    def test_old_temp_files_are_cleaned_but_not_ones_being_written(self):
        old, fresh = self.dir / "library.json.111.tmp", self.dir / "library.json.222.tmp"
        old.write_text("x")
        fresh.write_text("x")
        os.utime(old, (time.time() - 3600, time.time() - 3600))
        storage.migrate_data()
        self.assertFalse(old.exists())
        self.assertTrue(fresh.exists())   # another copy of Sonora may be saving it right now


class Queue(SonoraTest):
    def test_failed_queue_save_is_tried_again(self):
        storage._state_mem.update(state={"queue": [], "rev": 5}, dirty=True)
        with mock.patch.object(storage, "_write_text_atomic", side_effect=PermissionError("locked")):
            with self.assertRaises(OSError):
                storage.flush_state()
        self.assertTrue(storage._state_mem["dirty"])
        storage.flush_state()
        self.assertEqual(json.loads(storage.STATE_FILE.read_text())["rev"], 5)

    def test_change_made_during_a_save_is_saved_too(self):
        storage._state_mem.update(state={"queue": [], "rev": 0}, dirty=True)
        real, real_timer = storage._write_text_atomic, threading.Timer
        started = threading.Event()

        def slow_write(path, text):
            started.set()
            time.sleep(0.4)
            real(path, text)
        with mock.patch.object(storage, "_write_text_atomic", side_effect=slow_write), \
                mock.patch.object(threading, "Timer", side_effect=lambda s, fn: real_timer(0.05, fn)):
            storage._schedule_state_write()
            self.assertTrue(started.wait(2))
            with storage._state_lock:   # a change arrives while the first save is still writing
                storage._state_mem["state"] = {"queue": [], "rev": 1}
                storage._state_mem["dirty"] = True
            storage._schedule_state_write()
            time.sleep(1.2)
        self.assertEqual(json.loads(storage.STATE_FILE.read_text())["rev"], 1)
        self.assertFalse(storage._state_mem["dirty"])

    def test_damaged_queue_file_loads_the_previous_queue(self):
        for rev in (5, 6):
            storage._state_mem.update(state={"queue": [], "rev": rev}, dirty=True)
            storage.flush_state()
        storage.STATE_FILE.write_text('{"queue": [', encoding="utf-8")
        storage._state_mem.update(state=None)
        self.assertEqual(storage._state_cached().get("rev"), 5)


if __name__ == "__main__":
    unittest.main()
