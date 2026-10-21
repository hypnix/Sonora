"""The local web server: who may talk to it, and that bad requests get clean answers (never a crash)."""
import http.client
import json
import threading
import unittest
from unittest import mock

from helpers import SonoraTest, storage, web


class Http(SonoraTest):
    def setUp(self):
        super().setUp()
        quiet = type("TestServer", (web.ThreadingHTTPServer,), {"handle_error": web.Server.handle_error})
        self.httpd = quiet(("127.0.0.1", 0), web.Handler)   # any free port (Sonora's server, minus its background helpers)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def ask(self, method, path, body=None, headers=None, raw=False, key=True):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": f"localhost:{self.port}", **({"X-Sonora-Token": storage.api_token()} if key else {}), **(headers or {})}
        data = body if raw or body is None else json.dumps(body).encode()
        if data is not None:
            h.setdefault("Content-Type", "application/json")
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        out = r.status, r.read()
        c.close()
        return out

    # ---- who may talk to Sonora ----
    def test_normal_requests_work(self):
        self.assertEqual(self.ask("GET", "/api/library")[0], 200)
        self.assertEqual(self.ask("GET", "/")[0], 200)

    def test_other_host_names_are_refused(self):   # DNS rebinding
        self.assertEqual(self.ask("GET", "/api/library", headers={"Host": f"evil.example:{self.port}"})[0], 403)

    def test_requests_from_other_websites_are_refused(self):
        self.assertEqual(self.ask("POST", "/api/control", {"action": "next"}, {"Origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.ask("POST", "/api/settings", {}, {"Origin": "null"})[0], 403)
        self.assertEqual(self.ask("GET", "/api/library", headers={"Sec-Fetch-Site": "cross-site"})[0], 403)

    def test_sonoras_own_page_is_allowed(self):
        self.assertEqual(self.ask("POST", "/api/settings", {"a": "1"}, {"Origin": f"http://localhost:{self.port}"})[0], 200)

    def test_no_files_outside_the_page_folder(self):
        for path in ("/../server.py", "/%2e%2e/server.py", "/static/../server.py", "/branding/"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)

    def test_huge_bodies_are_refused(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.putrequest("POST", "/api/state")
        c.putheader("Host", f"localhost:{self.port}")
        c.putheader("X-Sonora-Token", storage.api_token())
        c.putheader("Content-Length", "99000000")
        c.endheaders()
        self.assertEqual(c.getresponse().status, 400)
        c.close()

    # ---- Sonora's key ----
    def test_api_needs_the_key(self):
        status, body = self.ask("GET", "/api/library", key=False)
        self.assertEqual((status, json.loads(body).get("connect")), (401, True))
        self.assertEqual(self.ask("POST", "/api/control", {"action": "next"}, key=False)[0], 401)
        self.assertEqual(self.ask("GET", "/api/library", key=False, headers={"X-Sonora-Token": "wrong" * 8})[0], 401)

    def test_key_also_works_in_the_address(self):   # for <audio> sources, beacons and event streams
        self.assertEqual(self.ask("GET", "/api/ping?t=" + storage.api_token(), key=False)[0], 200)
        self.assertEqual(self.ask("GET", "/api/ping?t=nope", key=False)[0], 401)

    def test_pages_load_without_the_key(self):
        for path in ("/", "/mini.html", "/connect.js", "/app.js", "/sonora.css"):
            self.assertEqual(self.ask("GET", path, key=False)[0], 200, path)

    def test_player_script_is_the_parts_joined_in_order(self):
        text = self.ask("GET", "/app.js", key=False)[1].decode("utf-8")
        parts = sorted((web.STATIC / "js").glob("*.js"))
        positions = [text.index(f"// ===== js/{p.name} =====") for p in parts]
        self.assertEqual(positions, sorted(positions))
        for p in parts:
            self.assertIn(p.read_text(encoding="utf-8"), text)
        page = self.ask("GET", "/", key=False)[1].decode("utf-8")
        self.assertIn('<script src="/app.js">', page)
        self.assertIn('href="/sonora.css"', page)

    def test_connect_opens_a_tab_with_the_key_without_handing_it_out(self):
        with mock.patch.object(web.webbrowser, "open") as opened:
            status, body = self.ask("POST", "/api/pair", {}, key=False)
        self.assertEqual(status, 200)
        self.assertNotIn(storage.api_token(), body.decode())
        opened.assert_called_once_with(f"http://localhost:{self.port}/#token={storage.api_token()}")

    def test_key_is_kept_between_runs(self):
        first = storage.api_token()
        storage._token.update(path=None)
        self.assertEqual(storage.api_token(), first)
        self.assertGreaterEqual(len(first), 24)

    def test_key_survives_a_briefly_locked_file(self):
        first = storage.api_token()
        storage._token.update(path=None)
        real, calls = storage.pathlib.Path.read_text, []

        def locked_once(path, *a, **k):
            if path.name == "api_token" and not calls:
                calls.append(1)
                raise PermissionError("in use")
            return real(path, *a, **k)
        with mock.patch.object(storage.pathlib.Path, "read_text", locked_once):
            self.assertEqual(storage.api_token(), first)   # same key, not a new one that would lock out other windows

    # ---- settings ----
    def test_settings_changes_merge_instead_of_replacing(self):
        self.ask("POST", "/api/settings", {"set": {"volume": "70", "eqOn": "true"}})
        self.ask("POST", "/api/settings", {"set": {"volume": "40"}})          # one window changes the volume
        self.ask("POST", "/api/settings", {"set": {"lookViz": '"bars"'}})     # another changes the look
        self.ask("POST", "/api/settings", {"set": {}, "remove": ["eqOn"]})
        saved = json.loads(self.ask("GET", "/api/settings")[1])
        self.assertEqual(saved, {"volume": "40", "lookViz": '"bars"'})

    def test_old_style_full_settings_are_merged_too(self):
        self.ask("POST", "/api/settings", {"set": {"volume": "70", "repeat": '"all"'}})
        self.ask("POST", "/api/settings", {"volume": "50"})   # an older page sending everything it has
        self.assertEqual(json.loads(self.ask("GET", "/api/settings")[1]), {"volume": "50", "repeat": '"all"'})

    # ---- bad requests ----
    def test_malformed_bodies_never_crash_the_server(self):
        bodies = [b"{oops", b"[1,2,3]", b"42", b'"hi"', b"null", b"", ("[" * 5000 + "]" * 5000).encode(),
                  json.dumps({"action": 5, "tracks": "nope", "queue": "x", "idx": "a", "rev": "b", "name": ["x"],
                              "days": "x", "matches": [1], "patch": True, "pin": None, "playlist": 5, "recent": "x"}).encode()]
        paths = ["/api/state", "/api/settings", "/api/playlists", "/api/playlists/nope", "/api/library", "/api/control",
                 "/api/viz", "/api/nowplaying", "/api/listen", "/api/log", "/api/wrapped/playlist", "/api/discord",
                 "/api/mini", "/api/nothing"]
        for path in paths:
            for body in bodies:
                status, _ = self.ask("POST", path, body, raw=True)
                self.assertLess(status, 500, f"{path} {body[:20]!r}")
        self.assertEqual(self.ask("GET", "/api/library")[0], 200)   # still answering

    # ---- the queue ----
    def test_queue_saves_and_rejects_stale_copies(self):
        status, body = self.ask("POST", "/api/state", {"queue": [{"title": "A", "seq": 1}], "idx": 0, "rev": 0})
        self.assertEqual((status, json.loads(body)["rev"]), (200, 1))
        self.assertEqual(self.ask("POST", "/api/state", {"queue": [], "idx": 0, "rev": 0})[0], 409)   # an older tab
        status, _ = self.ask("POST", "/api/state", {"patch": True, "idx": 0, "rev": 1, "matches": {"1": {"videoId": "v"}}})
        self.assertEqual(status, 200)
        state = json.loads(self.ask("GET", "/api/state")[1])
        self.assertEqual((state["rev"], state["queue"][0]["video"]), (2, {"videoId": "v"}))
        self.assertEqual(self.ask("POST", "/api/state", {"queue": "nope"})[0], 400)


if __name__ == "__main__":
    unittest.main()
