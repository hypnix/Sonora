"""Sonora as a desktop app: runs the local server inside this process and shows the player in its
own window (Edge WebView2) instead of a browser tab. Closing the window stops everything.

Started by the "Sonora" shortcut (pythonw.exe, or Sonora.exe when installed with Sonora Setup), so there's
no console window."""
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).parent
ICON = ROOT / "sonora.ico"

from sonora import remote, storage, updates, web, youtube  # noqa: E402  (the same server as `python server.py`)

LOG_FILE = storage.DATA_DIR / "sonora.log"
WINDOW_FILE = storage.DATA_DIR / "window.json"


def _quiet_console():
    # pythonw has no console: send prints and errors to a log file instead of nowhere
    if sys.stdout is None or sys.stderr is None:
        storage.DATA_DIR.mkdir(parents=True, exist_ok=True)
        log = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log


def _update_tools():
    # YouTube changes often and updates to yt-dlp fix playback; they take effect next time Sonora opens.
    # Once a day is plenty, so opening Sonora doesn't download anything most of the time. Only yt-dlp is
    # updated here: the other packages stay on the versions in requirements.txt, so an update can't break Sonora.
    import time
    stamp = storage.DATA_DIR / ("last_update_app" if updates.FROZEN else "last_update")   # (each kind of install keeps its own)
    try:
        if time.time() - stamp.stat().st_mtime < 20 * 3600:
            return
    except OSError:
        pass
    try:
        youtube.warm_up()   # load all of it first, so the update never swaps files mid-import
    except Exception:
        pass
    if updates.FROZEN:   # Sonora.exe: no pip, so download the new release itself (see sonora/updates.py)
        try:
            new = updates.update_ytdlp()
            if new:
                print(f"Downloaded yt-dlp {new}; it's used from the next start")
            stamp.touch()
        except Exception as e:
            print("Updating yt-dlp failed; trying again next time:", e)
        return
    python = Path(sys.executable).with_name("python.exe")
    done = subprocess.run([str(python if python.exists() else sys.executable), "-m", "pip", "install", "-q", "-U",
                           "yt-dlp[default]", "--disable-pip-version-check"],
                          cwd=ROOT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    if done.returncode == 0:
        stamp.touch()   # (failed, e.g. offline: try again next time Sonora opens)
    else:
        print("Updating yt-dlp failed; trying again next time")


def _start_server():
    httpd = web.Server(("127.0.0.1", web.PORT), web.Handler)   # this PC only, and only one copy (OSError if it's taken)
    try:
        storage.migrate_data()
        youtube._load_cache()   # another copy (the browser version) may have been saving matches until now
    except Exception:
        httpd.server_close()   # don't sit on the port without answering
        raise
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def _try_start():
    try:
        return _start_server()
    except OSError:   # another copy of Sonora is serving
        return None


def _focus_running_app():
    """If Sonora is already open, ask it to come to the front. True if it did."""
    import urllib.request
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{web.PORT}/api/focus", data=b"{}", method="POST",
                                     headers={"X-Sonora-Token": storage.api_token()})
        return json.loads(urllib.request.urlopen(req, timeout=3).read()).get("ok", False)
    except Exception:
        return False


def _window_size():
    try:
        w = json.loads(WINDOW_FILE.read_text(encoding="utf-8"))
        return max(900, int(w["width"])), max(600, int(w["height"]))
    except Exception:
        return 1440, 900


def main():
    _quiet_console()
    import taskbar
    taskbar.set_process_app_id()   # before any window: so the taskbar shows Sonora's icon, not Python's
    updates.use_newest_ytdlp()   # (Sonora.exe only: which yt-dlp copy to load)
    import webview

    # Already open? Bring that window forward instead of opening a second copy.
    # (Just try to start: asking first whether the port is taken makes Windows wait 0.3 s each time.)
    state = {"httpd": _try_start()}
    if not state["httpd"] and _focus_running_app():
        return
    # The browser version (Start Sonora.bat) may be serving, or an old copy may still be closing: wait a moment
    # for the port, then start our own server. A watchdog below takes over if the other server goes away later,
    # so this window is never left without a server (that would make saves fail).
    for _ in range(20):
        if state["httpd"]:
            break
        threading.Event().wait(0.25)
        state["httpd"] = _try_start()

    def watchdog():
        while True:
            threading.Event().wait(2)
            if state["httpd"] is None:
                state["httpd"] = _try_start()
    threading.Thread(target=watchdog, daemon=True).start()
    threading.Thread(target=_update_tools, daemon=True).start()

    width, height = _window_size()
    win = webview.create_window("Sonora", f"http://localhost:{web.PORT}/?app#token={storage.api_token()}", width=width, height=height,
                                min_size=(900, 600), background_color="#090A0D", text_select=True)
    size = {"width": width, "height": height}

    def on_shown():
        # Runs on a helper thread while the window is still finishing its own startup. Changing the window
        # from here and waiting for it can deadlock (it froze Sonora on opening), so hand the work to the
        # window's own thread without waiting (BeginInvoke).
        from System import Action
        win.native.BeginInvoke(Action(setup_window))

    def setup_window():
        try:   # the title bar and Alt+Tab icon (the shortcut gives the taskbar its icon)
            import clr
            clr.AddReference("System.Drawing")
            from System.Drawing import Icon
            win.native.Icon = Icon(str(ICON))
        except Exception as e:
            print("Couldn't set the window icon:", e)
        try:
            follow_full_screen()
        except Exception as e:
            print("Couldn't set up full screen:", e)
        try:   # Previous / Play-Pause / Next when you hover the taskbar icon
            import taskbar
            # When this window's server is the one running, the buttons ask it directly (no network calls)
            own = lambda: state["httpd"] is not None
            taskbar.install(win, web.PORT, now_playing=lambda: remote.now_playing() if own() else None,
                            control=lambda a: own() and bool(remote.control(a)), token=storage.api_token)
        except Exception as e:
            print("Couldn't add the taskbar buttons:", e)

    def follow_full_screen():
        # When the page (or YouTube's own button) asks for full screen, WebView2 only fills the window and leaves
        # the rest to us: cover the whole screen, title bar and taskbar included, and put the window back afterwards.
        from System.Windows.Forms import FormWindowState
        form, view, before = win.native, win.native.browser.webview, {}

        def changed(sender, _args):
            try:
                want = bool(sender.ContainsFullScreenElement)
                if want == bool(form.is_fullscreen):
                    return
                if want:
                    before["maximized"] = form.WindowState == FormWindowState.Maximized
                    if before["maximized"]:   # so its normal size is what's remembered
                        form.WindowState = FormWindowState.Normal
                    form.toggle_fullscreen()
                else:
                    form.toggle_fullscreen()
                    if before.get("maximized"):
                        form.WindowState = FormWindowState.Maximized
            except Exception as e:
                print("Full screen:", e)

        def attach(*_):
            view.CoreWebView2.ContainsFullScreenElementChanged += changed
        if view.CoreWebView2:
            attach()
        else:
            view.CoreWebView2InitializationCompleted += attach

    minimized = {"on": False}

    def remember_size(w, h):
        full = getattr(win.native, "is_fullscreen", False)
        if not minimized["on"] and not full and w > 200 and h > 200:   # minimizing reports a tiny size; don't keep that
            size.update(width=w, height=h)

    def bring_to_front():
        try:
            win.restore()
            win.show()
            from System import Action
            win.native.BeginInvoke(Action(win.native.Activate))   # raise and focus the window (without waiting on it)
        except Exception as e:
            print("Couldn't bring the window forward:", e)

    remote.FOCUS_HANDLER = bring_to_front

    # The mini player: a small always-on-top window (static/mini.html) that remembers where you put it.
    try:
        size["mini"] = json.loads(WINDOW_FILE.read_text(encoding="utf-8")).get("mini")
    except Exception:
        size["mini"] = None
    mini = {"win": None}
    mini_lock = threading.Lock()

    def close_mini():
        w, mini["win"] = mini["win"], None
        if w:
            try:
                w.destroy()
            except Exception:
                pass

    MINI_W, MINI_H, MINI_TALL = 380, 104, 320

    def resize_mini(tall):
        # Grows downward for the playlist list, or upward when the mini player sits low on the screen,
        # then goes back to exactly where and how big it was.
        m = mini["win"]
        if not m:
            return
        try:
            if tall:
                if mini.get("short"):
                    return   # already tall
                x, y = size["mini"] or (m.x, m.y)
                w, h = m.width, m.height
                mini["short"] = (x, y, w, h)
                scr = next((s for s in webview.screens if s.x <= x < s.x + s.width and s.y <= y < s.y + s.height), webview.screens[0])
                extra = round(h * (MINI_TALL - MINI_H) / MINI_H)
                mini["grown_up"] = y - scr.y > scr.height // 2
                m.resize(w, h + extra)
                if mini["grown_up"]:
                    m.move(x, y - extra)
            elif mini.get("short"):
                x, y, w, h = mini.pop("short")
                mini["grown_up"] = False
                m.resize(w, h)
                m.move(x, y)
        except Exception as e:
            print("Mini player resize:", e)

    def toggle_mini(want="toggle", grow=None):
        if grow in ("tall", "short"):
            resize_mini(grow == "tall")
            return mini["win"] is not None
        with mini_lock:
            is_open = mini["win"] is not None
            if want == "toggle":
                want = not is_open
            if not want:
                close_mini()
                return False
            if is_open:
                return True
            w, h = MINI_W, MINI_H
            try:
                x, y = size["mini"]
            except (TypeError, ValueError):
                # first time: bottom right of the main screen, above the taskbar
                scr = next((s for s in webview.screens if s.x == 0 and s.y == 0), webview.screens[0])
                x, y = scr.x + scr.width - w - 24, scr.y + scr.height - h - 72
            m = webview.create_window("Sonora mini", f"http://localhost:{web.PORT}/mini.html?app#token={storage.api_token()}", width=w, height=h,
                                      x=x, y=y, resizable=False, frameless=True, easy_drag=False, on_top=True,
                                      background_color="#0D0E12")

            def mini_shown():
                def setup():
                    try:
                        import clr
                        clr.AddReference("System.Drawing")
                        from System.Drawing import Icon
                        m.native.Icon = Icon(str(ICON))
                        # No second taskbar button (the main window has one). A "tool window" style does it without
                        # rebuilding the window, which ShowInTaskbar = False would do and break its page.
                        import ctypes
                        u, hwnd = ctypes.windll.user32, int(m.native.Handle.ToInt64())
                        u.ShowWindow(hwnd, 0)
                        u.SetWindowLongW(hwnd, -20, (u.GetWindowLongW(hwnd, -20) | 0x80) & ~0x40000)
                        u.ShowWindow(hwnd, 4)   # show again without taking focus
                    except Exception as e:
                        print("Mini player setup:", e)
                from System import Action
                m.native.BeginInvoke(Action(setup))   # on its own thread, without waiting (see on_shown)

            def mini_closed():
                if mini["win"] is m:
                    mini["win"] = None

            m.events.shown += mini_shown
            m.events.closed += mini_closed
            def mini_moved(mx, my):
                if mini.get("short"):   # tall for the playlist list: remember where the short player sits
                    sx, sy, sw, sh = mini["short"]
                    if mini.get("grown_up"):
                        my += m.height - sh
                    mini["short"] = (mx, my, sw, sh)
                size.update(mini=[mx, my])
            m.events.moved += mini_moved
            mini["win"] = m
            return True

    remote.MINI_HANDLER = toggle_mini

    # Closing: hold the window for a moment so the page can save the queue and settings, then close.
    # (The closing handler runs on the window's own thread, which the page needs, so the save happens on
    # a helper thread and the close is repeated once it's done.)
    closing = {"saved": False}

    def flush_then_close():
        done = threading.Event()

        def flush():
            try:
                win.evaluate_js("window.sonoraFlush ? sonoraFlush() : true")
            except Exception as e:
                print("Couldn't save before closing:", e)
            done.set()
        threading.Thread(target=flush, daemon=True).start()
        done.wait(5)   # never hang on close
        closing["saved"] = True
        remote.MINI_HANDLER = None
        close_mini()
        win.destroy()

    def on_closing():
        remote.FOCUS_HANDLER = None   # closing: a new Sonora launched now should start fresh, not wait on us
        if closing["saved"]:
            return True
        threading.Thread(target=flush_then_close, daemon=True).start()
        return False   # not yet

    win.events.closing += on_closing
    win.events.shown += on_shown
    win.events.resized += remember_size
    win.events.minimized += lambda: minimized.update(on=True)
    win.events.restored += lambda: minimized.update(on=False)
    win.events.maximized += lambda: minimized.update(on=False)
    webview.start(private_mode=False, storage_path=str(storage.DATA_DIR / "webview"))

    # The window is closed: remember its size, save the YouTube matches, stop the server.
    try:
        WINDOW_FILE.write_text(json.dumps(size), encoding="utf-8")
    except OSError:
        pass
    httpd = state["httpd"]
    threading.Event().wait(0.4)   # let any last request (e.g. a play counted for Wrapped) finish
    if httpd:
        httpd.shutdown()
        httpd.server_close()   # free the port right away so reopening Sonora works immediately
    storage.flush_state()   # the queue is written shortly after changes; make sure the last ones are on disk
    if httpd:   # (otherwise another copy is serving, and has newer matches than this one loaded)
        youtube._save_cache()
    os._exit(0)   # don't wait on background work (the tools update); everything is already saved


if __name__ == "__main__":
    main()
