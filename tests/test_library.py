"""Listening history, Wrapped, downloads, YouTube failures and title parsing (no internet needed)."""
import datetime
import json
import time
import unittest
from unittest import mock

import urllib.error

from helpers import SonoraTest, downloads, history, library, names, net, spotify, storage, youtube


def listen(**kw):
    e = {"ts": int(time.time()) - 3600, "title": "Song", "artist": "Artist", "album": "", "image": "",
         "secs": 200, "duration": 200, "finished": True, "skipped": False}
    e.update(kw)
    return e


class History(SonoraTest):
    def write(self, *events):
        storage.LISTENS_FILE.write_text("".join((e if isinstance(e, str) else json.dumps(e)) + "\n" for e in events),
                                       encoding="utf-8")

    def test_bad_lines_are_skipped_not_fatal(self):
        self.write(listen(), json.dumps({"ts": 2, "title": "No artist"}), "{half a line", "5", "null",
                   json.dumps({"title": "No time"}), json.dumps({"ts": "x", "title": "Bad time"}), listen(title="Other"))
        self.assertEqual({e["title"] for e in history._read_listens()}, {"Song", "No artist", "Other"})
        for check in (history.song_history, history.home_data, lambda: history.listening_stats(30),
                      lambda: history.listening_stats(0), lambda: history.wrapped_playlist(30)):
            check()   # none of these may fail

    def test_record_and_count_a_listen(self):
        self.assertTrue(history.record_listen({"title": "Song", "artist": "A", "secs": 200, "finished": True})["ok"])
        self.assertFalse(history.record_listen({"title": "Too short", "secs": 1})["ok"])
        stats = history.listening_stats(7)
        self.assertEqual((stats["plays"], stats["songs"]), (1, 1))

    def test_streaks(self):
        today = datetime.date.today()
        days = {today - datetime.timedelta(days=d) for d in (0, 1, 2, 5, 6, 7, 8)}
        self.assertEqual(history._streaks(days), (3, 4))
        self.assertEqual(history._streaks({today - datetime.timedelta(days=1)}), (1, 1))   # today isn't over yet
        self.assertEqual(history._streaks(set()), (0, 0))

    def test_all_time_chart_crosses_year_boundaries(self):
        self.write(listen(ts=int(datetime.datetime(2025, 12, 30, 20).timestamp())), listen())
        points = history.listening_stats(0)["overTime"]["points"]
        self.assertEqual(points[0]["date"], "2025-12-01")
        self.assertEqual(len({p["date"] for p in points}), len(points))

    def test_wrapped_playlist_updates_the_same_playlist(self):
        self.write(listen(), listen(title="Two"))
        first = history.wrapped_playlist(30)
        second = history.wrapped_playlist(30)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(library.playlists_api("GET", None, {})), 1)


class Downloads(SonoraTest):
    def setUp(self):
        super().setUp()
        self.folder = self.dir / "dl"
        self.folder.mkdir()
        self.job = {"id": "j", "name": "Test", "folder": str(self.folder), "cancel": False, "total": 1, "done": 0,
                    "skipped": 0, "failed": 0, "errors": [], "current": "", "songProgress": 0, "state": "queued"}
        fake_fetch = lambda job, vid, part: (part.write_bytes(b"audio"), "webm")[1]
        for p in (mock.patch.object(downloads, "_fetch_audio", side_effect=fake_fetch),
                  mock.patch.object(youtube, "_rank_youtube", return_value=[{"videoId": "abcdefghijk"}]),
                  mock.patch.object(time, "sleep")):
            p.start()
            self.addCleanup(p.stop)

    def test_leftover_part_file_does_not_count_as_downloaded(self):
        (self.folder / "Artist - Song.part").write_bytes(b"half")
        self.assertEqual(downloads._download_song(self.job, {"title": "Song", "artist": "Artist"}, 1), "done")
        self.assertTrue((self.folder / "Artist - Song.webm").exists())
        self.assertEqual(downloads._download_song(self.job, {"title": "Song", "artist": "Artist"}, 1), "skipped")

    def test_job_cleans_stale_parts_and_writes_the_playlist_file(self):
        (self.folder / "Other - Tune.part").write_bytes(b"half")
        self.job["tracks"] = [{"title": "Tune", "artist": "Other"}]
        downloads._run_job(self.job)
        self.assertEqual((self.job["done"], self.job["skipped"], self.job["state"]), (1, 0, "finished"))
        self.assertEqual(list(self.folder.glob("*.part")), [])
        self.assertIn("Other - Tune.webm", (self.folder / "Test.m3u8").read_text())

    def test_songs_saved_under_the_old_file_naming_are_still_recognised(self):
        (self.folder / "Tyler - EARFQUAKE.m4a").write_bytes(b"\0\0\0\x09free!")   # named before "Tyler, The Creator" was one artist
        self.assertEqual(downloads._download_song(self.job, {"title": "EARFQUAKE", "artist": "Tyler, The Creator"}, 1), "skipped")
        self.assertEqual(downloads._download_song(self.job, {"title": "See You Again", "artist": "Tyler, The Creator, Kali Uchis"}, 1), "done")
        self.assertTrue((self.folder / "Tyler, The Creator - See You Again.webm").exists())

    def test_unsafe_names_become_safe_file_names(self):
        self.assertEqual(downloads._safe_name('a<b>:"/\\|?*c. '), "abc")
        self.assertEqual(downloads._safe_name("..."), "Untitled")


class YouTubeFailures(SonoraTest):
    def fail_with(self, message):
        youtube._audio_failed.clear()
        with mock.patch.object(youtube, "_need_ytdlp"), mock.patch.object(youtube, "_extract", side_effect=Exception(message)):
            with self.assertRaises(RuntimeError) as err:
                youtube.audio_info("abcdefghijk")
        until, _ = youtube._audio_failed["abcdefghijk"]
        return str(err.exception), round(until - time.time()), "abcdefghijk" in youtube._cache.get("!blocked", [])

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

    def test_a_fresh_link_is_used_only_once_youtube_says_its_ready(self):
        start = time.time()
        youtube.wait_until_ready({"ready_at": start + 0.5})
        self.assertGreaterEqual(time.time() - start, 0.5)   # waited (YouTube refuses the link before then)
        start = time.time()
        youtube.wait_until_ready({"ready_at": start - 10})
        youtube.wait_until_ready({})
        self.assertLess(time.time() - start, 0.1)           # ready already: no wait
        with mock.patch.object(youtube.time, "sleep") as slept:
            youtube.wait_until_ready({"ready_at": time.time() + 3600})
        self.assertLessEqual(slept.call_args[0][0], 15)     # never stuck for long

    def test_old_blocked_list_gets_a_fresh_start_once(self):
        storage._write_json(storage.CACHE_FILE, {"!blocked": ["abcdefghijk"]})
        youtube._load_cache()
        self.assertNotIn("!blocked", youtube._cache)
        youtube._cache["!blocked"] = ["zzzzzzzzzzz"]
        youtube._save_cache()
        youtube._load_cache()
        self.assertEqual(youtube._cache["!blocked"], ["zzzzzzzzzzz"])   # only once


class KnownArtists(SonoraTest):
    def test_artists_from_history_and_playlists_help_read_video_titles(self):
        storage._write_json(storage.PLAYLISTS_FILE, [{"id": "p", "name": "x", "tracks": [{"title": "a", "artist": "Lil Uzi Vert"}],
                                                     "created": 0, "updated": 0}])
        youtube._known_artists.update(at=0, names=[])   # make it read your library again
        self.assertIn("lil uzi vert", youtube._library_artists())
        self.assertEqual(youtube._parse_video_title("Lil Uzi Vert Buy It", "SomeChannel"), ("Lil Uzi Vert", "Buy It"))


class Messages(SonoraTest):
    """When Spotify or YouTube change their sites, Sonora says so plainly (instead of "KeyError: 'props'")."""
    URL = "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"

    def spotify_error(self, **fetch):
        with mock.patch.object(net, "fetch", **fetch):
            with self.assertRaises(ValueError) as err:
                spotify.get_spotify_tracks(self.URL)
        return str(err.exception)

    def test_spotify_page_changed(self):
        self.assertEqual(self.spotify_error(return_value="<html>nothing Sonora knows</html>"), spotify.SPOTIFY_CHANGED)
        odd = '<script id="__NEXT_DATA__" type="application/json">{"props": {"other": 1}}</script>'
        self.assertEqual(self.spotify_error(return_value=odd), spotify.SPOTIFY_CHANGED)

    def test_spotify_playlist_missing_or_offline(self):
        missing = urllib.error.HTTPError(self.URL, 404, "Not Found", {}, None)
        self.assertIn("couldn't find that playlist", self.spotify_error(side_effect=missing))
        self.assertIn("internet connection", self.spotify_error(side_effect=OSError("getaddrinfo failed")))

    def test_youtube_search_page_changed_or_offline(self):
        with mock.patch.object(net, "fetch", return_value="<html>new layout</html>"), mock.patch.object(time, "sleep"):
            with self.assertRaises(ValueError) as err:
                youtube._rank_youtube("Song", "Artist", 0)
        self.assertEqual(str(err.exception), youtube.YOUTUBE_CHANGED)
        with mock.patch.object(net, "fetch", side_effect=OSError("offline")), mock.patch.object(time, "sleep"):
            with self.assertRaises(ValueError) as err:
                youtube._rank_youtube("Song", "Artist", 0)
        self.assertIn("internet connection", str(err.exception))

    def test_youtube_tools_out_of_date(self):
        msg, wait = youtube._classify_failure("abcdefghijk", "ERROR: [youtube] x: Signature extraction failed: Some formats")
        self.assertIn("updates its YouTube tools", msg)
        self.assertNotIn("abcdefghijk", youtube._cache.get("!blocked", []))


class Titles(unittest.TestCase):
    def setUp(self):
        youtube._known_artists.update(at=time.time(), names=[])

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
            self.assertEqual(youtube._parse_video_title(*args), want, args[0])

    def test_main_artist_ignores_features(self):
        for name in ("Juice WRLD ft. Halsey", "Juice WRLD & The Weeknd", "Juice WRLD feat. X", "Juice WRLD, Marshmello",
                     "Juice WRLD x Marshmello", "Juice WRLD with Halsey"):
            self.assertEqual(names._main_artist(name), "juice wrld", name)

    def test_artist_names_that_look_like_two_artists(self):
        cases = {"Tyler, The Creator": "tyler, the creator", "Tyler, The Creator, Kali Uchis": "tyler, the creator",
                 "Lil Nas X": "lil nas x", "Lil Nas X, Jack Harlow": "lil nas x", "Lil Nas X & Jack Harlow": "lil nas x",
                 "Lil Nas X x Billy Ray Cyrus": "lil nas x",
                 "Earth, Wind & Fire": "earth, wind & fire", "Tyler Childers": "tyler childers", "": ""}
        for name, want in cases.items():
            self.assertEqual(names._main_artist(name), want, name)
        self.assertEqual(names._first_artist("Tyler, The Creator, Kali Uchis"), "Tyler, The Creator")
        self.assertEqual(names._first_artist("Kendrick Lamar, SZA"), "Kendrick Lamar")

    def test_title_starting_with_an_artist_name_that_ends_in_x(self):
        youtube._known_artists.update(at=time.time(), names=["lil nas x"])
        self.assertEqual(youtube._parse_video_title("Lil Nas X Old Town Road", "SomeChannel"), ("Lil Nas X", "Old Town Road"))

    def test_durations(self):
        self.assertEqual((youtube._dur_to_sec("3:25"), youtube._dur_to_sec("1:02:03")), (205, 3723))


if __name__ == "__main__":
    unittest.main()
