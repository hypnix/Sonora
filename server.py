"""Sonora's local server: plays your Spotify playlists (and anything on YouTube) through YouTube.

Run:  python server.py   then open http://localhost:8765   (the desktop app, app.py, runs this for you)
Needs the packages in requirements.txt (yt-dlp for audio, search and downloads; mutagen for tags).

Only this PC can reach it: it listens on 127.0.0.1, answers only requests addressed to localhost /
127.0.0.1, refuses requests that web pages from other sites send to it, and its API answers only requests that
carry Sonora's key (kept in the data folder, which other Windows accounts can't read). See sonora/web.py.

The code lives in the sonora/ folder, one module per part:
    storage    the data folder: files, safe saving, backups, the queue, Sonora's key
    spotify    reading Spotify playlists          youtube    matching, audio-only playback, search
    library    saved playlists and pins           history    listening history, Wrapped, Home
    downloads  saving songs as audio files        radio      similar songs when the queue ends
    lyrics     time-synced lyrics (LRCLIB)        names      artist-name rules
    remote     Stream Deck / taskbar control      web        the web server and every /api/ address
    net        fetching web pages
"""
import sys
import threading
import webbrowser

from sonora import storage, web, youtube


def main():
    moved = storage.migrate_data()
    if moved:
        print(f"Moved your data to {storage.DATA_DIR}: {', '.join(moved)}")
        youtube._load_cache()   # the YouTube matches file may have just moved
    url = f"http://localhost:{web.PORT}"
    connect = f"{url}/#token={storage.api_token()}"   # the key rides in the part of the address that's never sent anywhere
    try:
        server = web.Server(("127.0.0.1", web.PORT), web.Handler)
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
        storage.flush_state()
        youtube._save_cache()


if __name__ == "__main__":
    main()
