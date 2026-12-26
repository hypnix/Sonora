"""Dropped connections, half answers from Spotify, downloads played from disk and liked songs."""
import http.client
import http.server
import json
import threading
import time
import unittest
from unittest import mock

from helpers import SonoraTest, downloads, library, spotify, storage, web, youtube

SPOTIFY = "https://open.spotify.com/playlist/" + "A" * 22
OTHER = "https://open.spotify.com/playlist/" + "B" * 22
VIDEO = "abcdefghijk"


class FakeYouTube(http.server.BaseHTTPRequestHandler):
    """Hands out 1,000 bytes, but hangs up after `cut` of them."""
    protocol_version = "HTTP/1.1"
    cut, asked = 1000, []

    def do_GET(self):
        FakeYouTube.asked.append(self.headers.get("Range"))
        self.send_response(206)
        self.send_header("Content-Length", "1000")
        self.send_header("Content-Range", "bytes 0-999/1000")
        self.end_headers()
        self.wfile.write(b"a" * self.cut)
        self.close_connection = True

    def log_message(self, *a):
        pass


def serve(case, handler):
    s = web.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    s.handle_error = lambda *a: None
    threading.Thread(target=s.serve_forever, daemon=True).start()
    case.addCleanup(s.server_close)
    case.addCleanup(s.shutdown)
    return s.server_address[1]


class Streaming(SonoraTest):
    def setUp(self):
        super().setUp()
        self.port = serve(self, web.Handler)
        self.info = {"url": f"http://127.0.0.1:{serve(self, FakeYouTube)}/", "headers": {}, "type": "audio/mp4",
                     "expires": time.time() + 999, "ready_at": 0}
        p = mock.patch.object(youtube, "audio_info", return_value=self.info)
        self.lookups = p.start()
        self.addCleanup(p.stop)

    def get(self, rng=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", f"/api/audio/{VIDEO}?t={storage.api_token()}",
                  headers={"Host": f"localhost:{self.port}", **({"Range": rng} if rng else {})})
        return c.getresponse()

    def test_a_dropped_song_closes_the_connection_instead_of_hanging(self):
        with mock.patch.object(FakeYouTube, "cut", 400):
            r = self.get()
            with self.assertRaises(http.client.IncompleteRead) as err:   # (a hang would be a timeout)
                r.read()
        self.assertEqual(err.exception.partial, b"a" * 400)   # and no error text mixed into the music

    def test_a_whole_song_arrives(self):
        self.assertEqual(self.get().read(), b"a" * 1000)

    def test_downloaded_songs_play_from_disk(self):
        folder = storage.DOWNLOAD_ROOT / "Mix"
        folder.mkdir(parents=True)
        (folder / "Song.m4a").write_bytes(bytes(range(200)))
        downloads._remember_file(folder / "Song.m4a", VIDEO)
        r = self.get()
        self.assertEqual((r.status, r.getheader("Content-Type"), r.read()), (200, "audio/mp4", bytes(range(200))))
        for asked, want in (("bytes=50-", (50, 200)), ("bytes=10-19", (10, 20)), ("bytes=-5", (195, 200)), ("bytes=150-999", (150, 200))):
            r = self.get(asked)
            self.assertEqual((r.status, r.read()), (206, bytes(range(*want))), asked)
            self.assertEqual(r.getheader("Content-Range"), f"bytes {want[0]}-{want[1] - 1}/200")
        self.assertEqual(self.get("bytes=500-").status, 416)
        self.lookups.assert_not_called()   # no internet needed
        (folder / "Song.m4a").unlink()     # deleted: back to streaming
        self.assertEqual(self.get().read(), b"a" * 1000)

    def test_only_files_in_the_downloads_folder_are_ever_sent(self):
        storage.DOWNLOAD_ROOT.mkdir(parents=True)
        (self.dir / "secret.m4a").write_bytes(b"no")
        (storage.DOWNLOAD_ROOT / "notes.txt").write_bytes(b"no")
        for rel in ("../../secret.m4a", str(self.dir / "secret.m4a"), "notes.txt", 5):
            storage._write_json(downloads._index_file(), {VIDEO: rel})
            self.assertIsNone(downloads.local_file(VIDEO), rel)


class Downloading(SonoraTest):
    def test_a_cut_off_download_is_never_kept(self):
        info = {"url": f"http://127.0.0.1:{serve(self, FakeYouTube)}/", "headers": {}, "type": "audio/mp4"}
        part = self.dir / "x.part"
        with mock.patch.object(youtube, "audio_info", return_value=info), mock.patch.object(downloads.time, "sleep"):
            with mock.patch.object(FakeYouTube, "cut", 300), self.assertRaises(OSError):
                downloads._fetch_audio({"cancel": False}, VIDEO, part)
            self.assertEqual(downloads._fetch_audio({"cancel": False}, VIDEO, part), "m4a")
        self.assertEqual(part.stat().st_size, 1000)

    def test_cut_off_files_from_before_are_spotted(self):
        f = self.dir / "a.m4a"
        whole = b"\0\0\0\x10ftypisom0000" + b"\0\0\0\x10mdat12345678"
        for data, ok in ((whole, True), (whole[:-3], False), (b"", False), (b"junk", False)):
            f.write_bytes(data)
            self.assertEqual(downloads._is_whole(f), ok, data)

    def test_downloads_respect_wrong_song(self):
        youtube._cache = {"a - b": [{"videoId": "badbadbadb1"}, {"videoId": "goodgoodgo1"}], "!rejects": {"a - b": ["badbadbadb1"]}}
        job = {"folder": str(storage.DOWNLOAD_ROOT / "Mix"), "cancel": False, "total": 1}
        (storage.DOWNLOAD_ROOT / "Mix").mkdir(parents=True)
        got = []
        with mock.patch.object(downloads, "_fetch_audio", side_effect=lambda j, v, p: (got.append(v), p.write_bytes(b"x"), "webm")[2]):
            downloads._download_song(job, {"title": "B", "artist": "A"}, 1)
        self.assertEqual(got, ["goodgoodgo1"])
        self.assertEqual(downloads.local_file("goodgoodgo1").name, "A - B.webm")


class Matching(SonoraTest):
    def test_searches_again_once_when_every_match_is_used_up(self):
        youtube._cache = {"a - b": [{"videoId": "badbadbadb1"}], "!rejects": {"a - b": ["badbadbadb1"]}}
        youtube._researched.clear()
        with mock.patch.object(youtube, "_rank_youtube", return_value=[{"videoId": "newnewnewn1"}]) as rank:
            self.assertEqual(youtube.search_youtube("B", "A", 0)["videoId"], "newnewnewn1")
            self.assertEqual(rank.call_args.kwargs["exclude"], {"badbadbadb1"})
            rank.return_value = []
            with self.assertRaises(ValueError):
                youtube.search_youtube("B", "A", 0, reject="newnewnewn1")
            self.assertEqual(rank.call_count, 1)   # not on every play


class SpotifyTrouble(SonoraTest):
    page = ({"settings": {"session": {"accessToken": "t"}}}, {"name": "Mix", "trackList": [{"title": "One", "subtitle": "A"}]})
    full = [{"title": "One", "artist": "A", "album": "Al", "image": "i", "id": "1", "addedAt": "2026"},
            {"title": "Two", "artist": "A", "album": "Al", "image": "i", "id": "2", "addedAt": "2026"}]

    def load(self, graphql, page=None):
        with mock.patch.object(spotify, "_spotify_page", return_value=page or self.page), \
                mock.patch.object(spotify, "_graphql_playlist_page", side_effect=graphql), mock.patch.object(spotify.time, "sleep"):
            out = spotify.get_spotify_tracks_cached(SPOTIFY)
            if out["refreshing"]:
                self.changes = spotify.playlist_changes(SPOTIFY)
            return out

    def test_a_hiccup_never_replaces_the_full_copy(self):
        self.load(lambda *a: (self.full, 2, 2))
        path = next(storage.PLAYLIST_CACHE.glob("*.json"))
        old = json.loads(path.read_text())
        old["checked"] = 0
        path.write_text(json.dumps(old))
        out = self.load(OSError("429"))
        self.assertEqual([t["album"] for t in out["tracks"]], ["Al", "Al"])
        self.assertEqual(self.changes, {"changed": False})
        self.assertEqual(json.loads(path.read_text())["tracks"], self.full)

    def test_one_failed_page_is_retried(self):
        answers = [OSError("blip"), (self.full, 2, 2)]
        self.assertEqual(len(self.load(answers)["tracks"]), 2)

    def test_an_empty_playlist_is_empty(self):
        self.assertEqual(self.load(lambda *a: ([], 0, 0), ({"settings": self.page[0]["settings"]}, {"name": "Mix"}))["tracks"], [])

    def test_adding_a_link_while_spotify_is_down_keeps_the_others(self):
        good = {"url": SPOTIFY, "name": "Mine", "image": "cover", "count": 40, "owner": "me"}
        storage._write_json(storage.PROFILE_FILE, {"user": "u", "playlists": [good]})
        with mock.patch.object(spotify, "playlist_meta", side_effect=OSError("offline")):
            out = spotify.save_profile({"pasted": True, "playlists": [{"url": SPOTIFY}, {"url": OTHER}]})
            self.assertEqual(out["playlists"][0], good)
            self.assertEqual(len(out["playlists"]), 2)
            out = spotify.save_profile({"playlists": [{"url": SPOTIFY, "name": "Mine"}]})   # a full sync
            self.assertEqual(out["playlists"][0], good)


class LikesAndBackups(SonoraTest):
    def test_like_and_unlike(self):
        self.assertEqual(library.liked_api(), {"songs": []})
        self.assertEqual(library.liked_api({"track": {"title": "X", "artist": "Y"}, "on": False}), {"songs": []})
        self.assertEqual(library.playlists_api("GET", None, {}), [])   # unliking never makes the playlist
        library.liked_api({"track": {"title": "One", "artist": "A, B", "id": "s1"}, "on": True})
        library.liked_api({"track": {"title": "Two", "artist": "C"}, "on": True})
        out = library.liked_api({"track": {"title": "one", "artist": "A"}, "on": True})   # the same song, from YouTube
        self.assertEqual(out["songs"], [("two", "c"), ("one", "a")])
        pl = library.playlists_api("GET", "liked", {})
        self.assertEqual((pl["name"], len(pl["tracks"])), ("Liked songs", 2))
        self.assertEqual(library.liked_api({"track": {"title": "One", "artist": "A"}, "on": False})["songs"], [("two", "c")])
        library.playlists_api("DELETE", "liked", {})
        self.assertEqual(library.liked_api(), {"songs": []})
        with self.assertRaises(ValueError):
            library.liked_api({"track": None, "on": True})


if __name__ == "__main__":
    unittest.main()
