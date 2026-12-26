"""Sonora's local web server: who may talk to it (Handler._allowed), and every /api/ address the page uses."""
import hmac
import http.client
import json
import pathlib
import queue
import os
import re
import socket
import sys
import threading
import time
import urllib.parse
import urllib.error
import urllib.request
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from . import downloads, history, library, lyrics, radio, remote, spotify, storage, youtube


PORT = int(os.environ.get("SONORA_PORT") or 8765)   # (SONORA_PORT: only for testing a second copy side by side)
STATIC = storage.ROOT / "static"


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
        return hmac.compare_digest(given.encode(), storage.api_token().encode())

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
        if parsed.path == "/app.js":
            return self._page_script()
        try:
            if parsed.path == "/api/state":
                with storage._state_lock:
                    body = json.dumps(storage._state_cached()).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                return self.wfile.write(body)
            if parsed.path == "/api/ytsearch":
                return self._json(200, youtube.youtube_search(qs.get("q", [""])[0]))
            if parsed.path == "/api/youtube":
                return self._json(200, youtube.youtube_import(qs.get("url", [""])[0]))
            if parsed.path == "/api/playlist/changes":
                return self._json(200, spotify.playlist_changes(qs.get("url", [""])[0]))
            if parsed.path == "/api/playlist":
                url = qs.get("url", [""])[0]
                return self._json(200, library.with_extras(url, spotify.get_spotify_tracks_cached(url)))
            if parsed.path == "/api/library":
                return self._json(200, library.library_api())
            if parsed.path == "/api/like":
                return self._json(200, library.liked_api())
            if parsed.path == "/api/ping":   # a window checking that it's connected
                return self._json(200, {"ok": True})
            if parsed.path == "/api/nowplaying":
                return self._json(200, remote.now_playing())
            if parsed.path == "/api/viz/stream":
                return self._viz_stream()
            if parsed.path == "/api/control/events":
                return self._control_events(qs.get("id", [""])[0][:40] or str(time.time()))
            if parsed.path == "/api/settings":
                return self._json(200, storage._read_json(storage.SETTINGS_FILE, {}))
            if parsed.path == "/api/lyrics":
                return self._json(200, lyrics.lyrics(qs.get("title", [""])[0], qs.get("artist", [""])[0],
                                              qs.get("album", [""])[0], float(qs.get("dur", ["0"])[0] or 0)))
            if parsed.path == "/api/discord":
                import discord_status
                return self._json(200, discord_status.status(storage.DATA_DIR))
            if parsed.path == "/api/search":
                return self._json(200, youtube.search_youtube(
                    qs.get("title", [""])[0],
                    qs.get("artist", [""])[0],
                    int(qs.get("ms", ["0"])[0] or 0),
                    qs.get("reject", [""])[0] or None,
                    [v for v in qs.get("skip", [""])[0].split(",") if v],
                ))
            if parsed.path == "/api/musicvideo":
                return self._json(200, youtube.search_music_video(
                    qs.get("title", [""])[0], qs.get("artist", [""])[0], int(qs.get("ms", ["0"])[0] or 0)))
            if parsed.path == "/api/prep":  # warm up the next song's audio so it starts instantly
                video = qs.get("v", [""])[0]
                if not downloads.local_file(video):
                    youtube.audio_info(video)
                return self._json(200, {"ok": True})
            if parsed.path.startswith("/api/audio/"):
                return self._stream_audio(parsed.path.rsplit("/", 1)[1])
            if parsed.path.startswith("/api/playlists"):
                return self._json(200, library.playlists_api("GET", self._pid(parsed.path), {}))
            if parsed.path == "/api/downloads":
                return self._json(200, downloads.list_downloads())
            if parsed.path == "/api/home":
                return self._json(200, history.home_data())
            if parsed.path == "/api/history":
                return self._json(200, history.song_history())
            if parsed.path == "/api/stats":
                return self._json(200, history.listening_stats(int(qs.get("days", ["0"])[0] or 0)))
            if parsed.path == "/api/profile":
                return self._json(200, storage._read_json(storage.PROFILE_FILE, {"playlists": []}))
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except Exception as e:  # surface errors to the UI
            try:
                return self._json(400, {"error": str(e)})
            except OSError:
                return
        return super().do_GET()

    def _page_script(self):
        """The player's code: static/js/*.js joined in order into one script. The parts are kept as separate files
        to work on, but the browser gets them as one script, exactly as when they were one file (so code in one part
        can use functions from any other, and nothing runs in between them)."""
        body = "\n".join(f"// ===== js/{p.name} =====\n" + p.read_text(encoding="utf-8")
                         for p in sorted((STATIC / "js").glob("*.js"))).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/javascript; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _control_events(self, client):
        """A Sonora window listens here for remote-control commands (Server-Sent Events)."""
        q = queue.Queue()
        with remote._control_lock:
            remote._control_clients.pop(client, None)
            remote._control_clients[client] = q
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.close_connection = True
        if remote._viz["subscribers"]:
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
            with remote._control_lock:
                if remote._control_clients.get(client) is q:
                    del remote._control_clients[client]

    def _viz_stream(self):
        """The Stream Deck plugin (or any remote) receives live visualizer levels here, ~12 times a second."""
        with remote._control_lock:
            remote._viz["subscribers"] += 1
            first = remote._viz["subscribers"] == 1
        if first:
            remote._broadcast({"action": "vizon"})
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
                if remote._viz["at"] > sent:
                    sent = remote._viz["at"]; quiet = 0
                    self.wfile.write(f"data: {json.dumps(remote._viz['bands'])}\n\n".encode())
                else:
                    quiet += 1
                    if quiet % 12:
                        continue
                    self.wfile.write(b": idle\n\n")   # once a second when there's nothing new
                self.wfile.flush()
        except OSError:
            pass
        finally:
            with remote._control_lock:
                remote._viz["subscribers"] -= 1
                last = remote._viz["subscribers"] == 0
            if last:
                remote._broadcast({"action": "vizoff"})

    @staticmethod
    def _pid(path):
        parts = path.strip("/").split("/")
        return parts[2] if len(parts) > 2 else None

    def _send_file(self, path):
        """A downloaded song, straight from disk (whole, or the part the player asks for)."""
        with path.open("rb") as f:
            size = os.fstat(f.fileno()).st_size
            start, end, status = 0, size - 1, 200
            asked = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
            if asked and any(asked.groups()):
                a, b = asked.groups()
                start, end = (int(a), min(int(b), size - 1) if b else size - 1) if a else (max(0, size - int(b)), size - 1)
                status = 206 if start <= end and start < size else 416
            self.send_response(status)
            self.send_header("Content-Type", downloads.AUDIO_TYPES[path.suffix.lower()])
            self.send_header("Accept-Ranges", "bytes")
            if status == 416:
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            left = end - start + 1
            self.send_header("Content-Length", str(left))
            self.close_connection = True
            self.end_headers()
            f.seek(start)
            try:
                while left > 0 and (chunk := f.read(min(left, 256 * 1024))):
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except OSError:
                pass   # skipped to another song, or the file went away: closing the connection says so

    def _stream_audio(self, video_id):
        saved = downloads.local_file(video_id)
        if saved:
            try:
                return self._send_file(saved)
            except PermissionError:
                pass   # another program has it open: stream it instead
        for attempt in range(3):
            info = youtube.audio_info(video_id, refresh=attempt > 0)
            youtube.wait_until_ready(info)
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
            # If YouTube drops the connection partway, closing ours is what tells the player the song isn't complete:
            # it then asks for the rest. (Left open, it would wait forever.)
            self.close_connection = True
            self.send_response(upstream.status)
            self.send_header("Content-Type", info["type"])
            for h in ("Content-Length", "Content-Range"):
                if upstream.headers.get(h):
                    self.send_header(h, upstream.headers[h])
            if not upstream.headers.get("Content-Length"):
                self.send_header("Connection", "close")  # no length: the end of the stream marks the end
            self.send_header("Accept-Ranges", "bytes")
            self.end_headers()
            try:
                while chunk := upstream.read(64 * 1024):
                    self.wfile.write(chunk)
            except (OSError, http.client.HTTPException):
                pass   # dropped or timed out (or the page moved on): never write an error into the middle of a song

    def do_DELETE(self):
        if not self._allowed():
            return
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/downloads/"):  # cancel a download
            job = downloads._jobs.get(self._pid(path))
            if job:
                job["cancel"] = True
            return self._json(200, {"ok": bool(job)})
        if path == "/api/listens":  # "Clear history" in Wrapped
            with storage._listens_lock:
                storage._retry(lambda: storage.LISTENS_FILE.unlink(missing_ok=True))
            return self._json(200, {"ok": True})
        if not path.startswith("/api/playlists/"):
            return self._json(404, {"error": "not found"})
        try:
            return self._json(200, library.playlists_api("DELETE", self._pid(path), {}))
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
                return self._json(200, radio.radio_tracks(json.loads(self._body() or b"{}")))
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/like":
            try:
                return self._json(200, library.liked_api(json.loads(self._body(100_000) or b"{}")))
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/downloads":
            try:
                return self._json(200, downloads.start_download(json.loads(self._body() or b"{}")))
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/downloads/open":   # show the downloads folder in File Explorer
            self._body()
            job = downloads._jobs.get(urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("id", [""])[0])
            target = pathlib.Path(job["folder"]) if job else storage.DOWNLOAD_ROOT
            target.mkdir(parents=True, exist_ok=True)
            os.startfile(str(target))
            return self._json(200, {"ok": True})
        if path == "/api/listen":
            try:
                return self._json(200, history.record_listen(json.loads(self._body() or b"{}")))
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
                return self._json(200, remote.control(action, body.get("value")))
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/viz":   # a Sonora window sending its visualizer levels (only while a remote shows them)
            try:
                bands = json.loads(self._body(4000) or b"{}").get("b", [])
                remote._viz["bands"] = [max(0, min(100, int(v))) for v in bands[:64]]
                remote._viz["at"] = time.time()
                return self._json(200, {"ok": True})
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/nowplaying":   # a Sonora window reporting what it's playing
            try:
                body = json.loads(self._body() or b"{}")
                with remote._control_lock:
                    cur = remote._now_playing
                    # With two Sonora windows open (say the app and a browser tab), the one that's playing
                    # stays in charge: a paused window can't take over while another is playing.
                    busy = (cur.get("playing") and cur.get("client") != body.get("client") and not body.get("playing")
                            and cur.get("client") in remote._control_clients and time.time() - cur.get("at", 0) < 20)
                    if not busy:
                        remote._now_playing.clear(); remote._now_playing.update(body); remote._now_playing["at"] = time.time()
                return self._json(200, {"ok": True})
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/wrapped/playlist":   # Wrapped > Save as playlist
            try:
                body = json.loads(self._body(1000) or b"{}")
                return self._json(200, history.wrapped_playlist(int(body.get("days", 30))))
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/discord":   # save the Discord application ID (Look > Show on Discord)
            try:
                cid = str(json.loads(self._body(1000) or b"{}").get("clientId", "")).strip()
                if not re.fullmatch(r"\d{15,22}", cid):
                    raise ValueError("That doesn't look like an Application ID (it's a long number)")
                storage._write_json(storage.DATA_DIR / "discord.json", {"clientId": cid})
                return self._json(200, {"ok": True})
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path == "/api/mini":   # the desktop app's mini player window
            body = json.loads(self._body(1000) or b"{}")
            if not remote.MINI_HANDLER:
                return self._json(400, {"error": "The mini player window is part of the desktop app"})
            return self._json(200, {"open": remote.MINI_HANDLER(body.get("open", "toggle"), body.get("size"))})
        if path == "/api/pair":   # a browser tab without the key: open Sonora in a new tab that has it
            self._body(1000)
            if time.time() - _pair["at"] > 3:
                _pair["at"] = time.time()
                port = self.server.server_address[1]
                webbrowser.open(f"http://localhost:{port}/#token={storage.api_token()}")
            return self._json(200, {"ok": True})
        if path == "/api/focus":   # the desktop app was opened again: bring its window to the front
            self._body()
            if remote.FOCUS_HANDLER:
                remote.FOCUS_HANDLER()
            return self._json(200, {"ok": bool(remote.FOCUS_HANDLER)})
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
                    with storage._settings_lock:
                        cur = storage._read_json(storage.SETTINGS_FILE, {})
                        cur.update({str(k): str(v) for k, v in changes.items()})
                        for k in remove:
                            cur.pop(str(k), None)
                        storage._write_json(storage.SETTINGS_FILE, cur)
                return self._json(200, {"ok": True})
            except Exception as e:
                return self._json(400, {"error": str(e)})
        if path.startswith("/api/playlists") or path in ("/api/profile", "/api/library"):
            try:
                body = json.loads(self._body() or b"{}")
                if path == "/api/library":
                    return self._json(200, library.library_api(body))
                if path == "/api/profile":
                    return self._json(200, spotify.save_profile(body))
                return self._json(200, library.playlists_api("POST", self._pid(path), body))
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
        with storage._state_lock:
            cur = storage._state_cached()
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
                new = {**cur, **{k: new[k] for k in ("idx", "source", "pos") if k in new}}
            new["rev"] = rev + 1
            storage._state_mem["state"] = new
            storage._state_mem["dirty"] = True
        storage._schedule_state_write()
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
            youtube.warm_up()
        except Exception as e:
            print(e)
    threading.Thread(target=warm_up, daemon=True, name="load-yt-dlp").start()
    try:
        import discord_status
        discord_status.start(remote.now_playing, storage.DATA_DIR, storage.SETTINGS_FILE, storage._read_json)
    except Exception as e:
        print("Discord status unavailable:", e)
