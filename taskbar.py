"""Previous / Play-Pause / Next buttons under Sonora's taskbar preview (hover the taskbar icon), like
Spotify's. Windows calls these "thumbnail toolbar" buttons; this talks to Windows directly with ctypes,
so nothing extra needs installing.

The buttons send the same commands as the Stream Deck (POST /api/control), and the middle one
switches between play and pause by watching /api/nowplaying."""
import ctypes
import json
import threading
import urllib.request
from ctypes import wintypes
from pathlib import Path

ICONS = Path(__file__).parent / "taskbar"
BUTTONS = [(1, "prev", "Previous"), (2, "play", "Play"), (3, "next", "Next")]   # id, action, tooltip
ACTIONS = {1: "prev", 2: "playpause", 3: "next"}

WM_COMMAND, THBN_CLICKED = 0x0111, 0x1800
WM_REFRESH = 0x8000 + 0x50E   # our own message: "redraw the play/pause button"
THB_ICON, THB_TOOLTIP, THB_FLAGS = 0x2, 0x4, 0x8
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10

LRESULT = ctypes.c_ssize_t
SUBCLASSPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                  ctypes.c_size_t, ctypes.c_size_t)


class GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16), ("d", ctypes.c_ubyte * 8)]

    def __init__(self, text):
        h = text.strip("{}").replace("-", "")
        super().__init__(int(h[:8], 16), int(h[8:12], 16), int(h[12:16], 16),
                         (ctypes.c_ubyte * 8)(*bytes.fromhex(h[16:])))


class THUMBBUTTON(ctypes.Structure):
    _fields_ = [("dwMask", wintypes.DWORD), ("iId", wintypes.UINT), ("iBitmap", wintypes.UINT),
                ("hIcon", wintypes.HICON), ("szTip", wintypes.WCHAR * 260), ("dwFlags", wintypes.DWORD)]


user32, ole32, comctl32 = ctypes.windll.user32, ctypes.windll.ole32, ctypes.windll.comctl32
user32.LoadImageW.restype = wintypes.HANDLE
user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
comctl32.SetWindowSubclass.argtypes = [wintypes.HWND, SUBCLASSPROC, ctypes.c_size_t, ctypes.c_size_t]
comctl32.DefSubclassProc.restype = LRESULT
comctl32.DefSubclassProc.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]


class _TaskbarList:
    """The bits of Windows' ITaskbarList3 we need, called through its function table."""
    def __init__(self):
        self.ptr = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(ctypes.byref(GUID("56FDF344-FD6D-11d0-958A-006097C9A090")), None, 1,
                                    ctypes.byref(GUID("EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF")), ctypes.byref(self.ptr))
        if hr:
            raise OSError(f"taskbar unavailable ({hr:#x})")
        self._call(3, [])   # HrInit

    def _call(self, slot, argtypes, *args):
        vtable = ctypes.cast(self.ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtable[slot])
        return fn(self.ptr, *args)

    def add_buttons(self, hwnd, buttons):
        return self._call(15, [wintypes.HWND, wintypes.UINT, ctypes.POINTER(THUMBBUTTON)], hwnd, len(buttons), buttons)

    def update_buttons(self, hwnd, buttons):
        return self._call(16, [wintypes.HWND, wintypes.UINT, ctypes.POINTER(THUMBBUTTON)], hwnd, len(buttons), buttons)


def install(win, port, now_playing=None, control=None, token=lambda: ""):
    """Call on the window's own thread once it's shown. Every Windows call happens on that thread; the
    background checker only posts it a message (never waits on the window, which could freeze it)."""
    state = {"hwnd": None, "tb": None, "added": False, "playing": None}
    rebuilt = user32.RegisterWindowMessageW("TaskbarButtonCreated")   # also sent when Explorer restarts

    def icon(name):
        size = round(16 * user32.GetDpiForWindow(state["hwnd"]) / 96) or 16
        return user32.LoadImageW(None, str(ICONS / f"{name}.ico"), IMAGE_ICON, size, size, LR_LOADFROMFILE)

    icons = {}

    def buttons():
        arr = (THUMBBUTTON * len(BUTTONS))()
        for b, (bid, name, tip) in zip(arr, BUTTONS):
            if bid == 2 and state["playing"]:
                name, tip = "pause", "Pause"
            if name not in icons:
                icons[name] = icon(name)
            b.dwMask, b.iId, b.hIcon, b.szTip, b.dwFlags = THB_ICON | THB_TOOLTIP | THB_FLAGS, bid, icons[name], tip, 0
        return arr

    def add():
        try:
            state["tb"] = state["tb"] or _TaskbarList()
            state["added"] = state["tb"].add_buttons(state["hwnd"], buttons()) == 0
        except OSError as e:
            print("Taskbar buttons:", e)

    def send(action):
        try:
            if control and control(action):   # the server runs in this process: no need for the network
                return
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/control", method="POST",
                                         data=json.dumps({"action": action}).encode(),
                                         headers={"Content-Type": "application/json", "X-Sonora-Token": token()})
            urllib.request.urlopen(req, timeout=3).read()
        except Exception as e:
            print("Taskbar button:", e)

    def proc(hwnd, msg, wparam, lparam, _id, _ref):
        if msg == WM_COMMAND and (wparam >> 16) & 0xFFFF == THBN_CLICKED:
            action = ACTIONS.get(wparam & 0xFFFF)
            if action:
                if action == "playpause":   # flip the icon now; the next now-playing check confirms it
                    state["playing"] = not state["playing"]
                    state["tb"].update_buttons(hwnd, buttons())
                threading.Thread(target=send, args=(action,), daemon=True).start()
                return 0
        if msg == WM_REFRESH and state["added"]:
            state["tb"].update_buttons(hwnd, buttons())
            return 0
        if msg == rebuilt:
            state["tb"], state["added"] = None, False
            add()
        return comctl32.DefSubclassProc(hwnd, msg, wparam, lparam)

    state["proc"] = SUBCLASSPROC(proc)   # keep a reference, or Windows would call freed memory

    state["hwnd"] = int(win.native.Handle.ToInt64())
    comctl32.SetWindowSubclass(state["hwnd"], state["proc"], 0x50E0, 0)
    add()

    def watch():   # keep the middle button showing ▶ or ❚❚
        while True:
            threading.Event().wait(0.7)
            try:
                np = (now_playing() if now_playing else None) or \
                    json.loads(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/nowplaying",
                                                                             headers={"X-Sonora-Token": token()}), timeout=3).read())
                playing = bool(np.get("playing"))
            except Exception:
                continue
            if playing != state["playing"] and state["added"]:
                state["playing"] = playing
                user32.PostMessageW(state["hwnd"], WM_REFRESH, 0, 0)

    threading.Thread(target=watch, daemon=True).start()
