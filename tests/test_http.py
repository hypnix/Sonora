"""The local web server: who may talk to it, and that bad requests get clean answers (never a crash)."""
import http.client
import json
import threading
import unittest

from helpers import SonoraTest, server


class Http(SonoraTest):
    def setUp(self):
        super().setUp()
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)   # any free port
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def ask(self, method, path, body=None, headers=None, raw=False):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": f"localhost:{self.port}", **(headers or {})}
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
        c.putheader("Content-Length", "99000000")
        c.endheaders()
        self.assertEqual(c.getresponse().status, 400)
        c.close()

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
