"""Listening history, Wrapped, downloads, YouTube failures and title parsing (no internet needed)."""
import datetime
import json
import time
import unittest
from unittest import mock

from helpers import SonoraTest, server


def listen(**kw):
    e = {"ts": int(time.time()) - 3600, "title": "Song", "artist": "Artist", "album": "", "image": "",
         "secs": 200, "duration": 200, "finished": True, "skipped": False}
    e.update(kw)
    return e


class History(SonoraTest):
    def write(self, *events):
        server.LISTENS_FILE.write_text("".join((e if isinstance(e, str) else json.dumps(e)) + "\n" for e in events),
                                       encoding="utf-8")

    def test_bad_lines_are_skipped_not_fatal(self):
        self.write(listen(), json.dumps({"ts": 2, "title": "No artist"}), "{half a line", "5", "null",
                   json.dumps({"title": "No time"}), json.dumps({"ts": "x", "title": "Bad time"}), listen(title="Other"))
        self.assertEqual({e["title"] for e in server._read_listens()}, {"Song", "No artist", "Other"})
        for check in (server.song_history, server.home_data, lambda: server.listening_stats(30),
                      lambda: server.listening_stats(0), lambda: server.wrapped_playlist(30)):
            check()   # none of these may fail

    def test_record_and_count_a_listen(self):
        self.assertTrue(server.record_listen({"title": "Song", "artist": "A", "secs": 200, "finished": True})["ok"])
        self.assertFalse(server.record_listen({"title": "Too short", "secs": 1})["ok"])
        stats = server.listening_stats(7)
        self.assertEqual((stats["plays"], stats["songs"]), (1, 1))

    def test_streaks(self):
        today = datetime.date.today()
        days = {today - datetime.timedelta(days=d) for d in (0, 1, 2, 5, 6, 7, 8)}
        self.assertEqual(server._streaks(days), (3, 4))
        self.assertEqual(server._streaks({today - datetime.timedelta(days=1)}), (1, 1))   # today isn't over yet
        self.assertEqual(server._streaks(set()), (0, 0))

    def test_all_time_chart_crosses_year_boundaries(self):
        self.write(listen(ts=int(datetime.datetime(2025, 12, 30, 20).timestamp())), listen())
        points = server.listening_stats(0)["overTime"]["points"]
        self.assertEqual(points[0]["date"], "2025-12-01")
        self.assertEqual(len({p["date"] for p in points}), len(points))

    def test_wrapped_playlist_updates_the_same_playlist(self):
        self.write(listen(), listen(title="Two"))
        first = server.wrapped_playlist(30)
        second = server.wrapped_playlist(30)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(server.playlists_api("GET", None, {})), 1)


class Downloads(SonoraTest):
    def setUp(self):
        super().setUp()
        self.folder = self.dir / "dl"
        self.folder.mkdir()
        self.job = {"id": "j", "name": "Test", "folder": str(self.folder), "cancel": False, "total": 1, "done": 0,
                    "skipped": 0, "failed": 0, "errors": [], "current": "", "songProgress": 0, "state": "queued"}
        fake_fetch = lambda job, vid, part: (part.write_bytes(b"audio"), "webm")[1]
        for p in (mock.patch.object(server, "_fetch_audio", side_effect=fake_fetch),
                  mock.patch.object(server, "_rank_youtube", return_value=[{"videoId": "abcdefghijk"}]),
                  mock.patch.object(server.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)

    def test_leftover_part_file_does_not_count_as_downloaded(self):
        (self.folder / "Artist - Song.part").write_bytes(b"half")
        self.assertEqual(server._download_song(self.job, {"title": "Song", "artist": "Artist"}, 1), "done")
        self.assertTrue((self.folder / "Artist - Song.webm").exists())
        self.assertEqual(server._download_song(self.job, {"title": "Song", "artist": "Artist"}, 1), "skipped")

    def test_job_cleans_stale_parts_and_writes_the_playlist_file(self):
        (self.folder / "Other - Tune.part").write_bytes(b"half")
        self.job["tracks"] = [{"title": "Tune", "artist": "Other"}]
        server._run_job(self.job)
        self.assertEqual((self.job["done"], self.job["skipped"], self.job["state"]), (1, 0, "finished"))
        self.assertEqual(list(self.folder.glob("*.part")), [])
        self.assertIn("Other - Tune.webm", (self.folder / "Test.m3u8").read_text())

    def test_unsafe_names_become_safe_file_names(self):
        self.assertEqual(server._safe_name('a<b>:"/\\|?*c. '), "abc")
        self.assertEqual(server._safe_name("..."), "Untitled")


class YouTubeFailures(SonoraTest):
    def fail_with(self, message):
        server._audio_failed.clear()
        with mock.patch.object(server, "_need_ytdlp"), mock.patch.object(server, "_extract", side_effect=Exception(message)):
            with self.assertRaises(RuntimeError) as err:
                server.audio_info("abcdefghijk")
        until, _ = server._audio_failed["abcdefghijk"]
        return str(err.exception), round(until - time.time()), "abcdefghijk" in server._cache.get("!blocked", [])

    def test_gone_videos_are_blocked_for_good(self):
        for msg in ("Sign in to confirm your age", "Private video", "This video has been removed by the uploader"):
            text, wait, blocked = self.fail_with(msg)
            self.assertTrue(blocked, msg)
            self.assertIn("won't play", text)

    def test_temporary_problems_are_retried_soon(self):
        text, wait, blocked = self.fail_with("Unable to download webpage: timed out")
        self.assertFalse(blocked)
        self.assertLessEqual(wait, 30)

    def test_busy_youtube_waits_a_few_minutes(self):
        _, wait, blocked = self.fail_with("Sign in to confirm you're not a bot")
        self.assertFalse(blocked)
        self.assertTrue(200 < wait <= 300)

    def test_unavailable_is_not_permanent(self):
        _, wait, blocked = self.fail_with("Video unavailable. This content isn't available.")
        self.assertFalse(blocked)
        self.assertTrue(wait > 300)

    def test_old_blocked_list_gets_a_fresh_start_once(self):
        server._write_json(server.CACHE_FILE, {"!blocked": ["abcdefghijk"]})
        server._load_cache()
        self.assertNotIn("!blocked", server._cache)
        server._cache["!blocked"] = ["zzzzzzzzzzz"]
        server._save_cache()
        server._load_cache()
        self.assertEqual(server._cache["!blocked"], ["zzzzzzzzzzz"])   # only once


class Titles(unittest.TestCase):
    def setUp(self):
        server._known_artists.update(at=time.time(), names=[])

    def test_video_titles(self):
        cases = [
            (("Journey - Wheel in the Sky (Official HD Video - 1978)", "JourneyVEVO"), ("Journey", "Wheel in the Sky")),
            (("Lil Uzi Vert- Dolly", "x"), ("Lil Uzi Vert", "Dolly")),
            (("Wheel in the Sky - Journey", "Journey"), ("Journey", "Wheel in the Sky")),
            (("Jay-Z - Empire State of Mind", "JayZVEVO"), ("Jay-Z", "Empire State of Mind")),
            (("Dominic Fike Babydoll", "Dominic Fike"), ("Dominic Fike", "Babydoll")),
            (("Song Title", "Artist - Topic"), ("Artist", "Song Title")),
        ]
        for args, want in cases:
            self.assertEqual(server._parse_video_title(*args), want, args[0])

    def test_main_artist_ignores_features(self):
        for name in ("Juice WRLD ft. Halsey", "Juice WRLD & The Weeknd", "Juice WRLD feat. X", "Juice WRLD, Marshmello"):
            self.assertEqual(server._main_artist(name), "juice wrld", name)

    def test_durations(self):
        self.assertEqual((server._dur_to_sec("3:25"), server._dur_to_sec("1:02:03")), (205, 3723))


if __name__ == "__main__":
    unittest.main()
