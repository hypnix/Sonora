# PyInstaller recipe for Sonora.exe (run through installer/build_setup.py, which also makes Sonora Setup.exe).
# Bundles Python, Sonora and its packages into one folder. yt-dlp (and yt-dlp-ejs) go in as plain files under
# tools/ instead of being built in, so the installed app can update them itself (see sonora/updates.py).
import importlib.util
import pathlib

from PyInstaller.utils.hooks import collect_submodules

ROOT = pathlib.Path(SPECPATH).parent   # noqa: F821  (SPECPATH is set by PyInstaller)


def package_dir(name):
    return pathlib.Path(importlib.util.find_spec(name).submodule_search_locations[0])


import deno   # noqa: E402  (the JS runtime yt-dlp uses for YouTube; a single deno.exe)

a = Analysis(   # noqa: F821
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    datas=[
        (str(ROOT / "static"), "static"),
        (str(ROOT / "taskbar"), "taskbar"),
        (str(ROOT / "sonora.ico"), "."),
        (str(package_dir("yt_dlp")), "tools/yt_dlp"),
        (str(package_dir("yt_dlp_ejs")), "tools/yt_dlp_ejs"),
    ],
    binaries=[(deno.find_deno_bin(), ".")],
    # yt_dlp is listed so its own dependencies (and the parts of Python it uses) get bundled; yt_dlp itself is
    # then taken back out below. The rest are imported only when needed, so PyInstaller wouldn't see them.
    hiddenimports=["yt_dlp", "taskbar", "discord_status", "mutagen.mp4", *collect_submodules("sonora")],
    excludes=["tkinter", "test", "unittest", "pydoc_data"],
    noarchive=False,
)
a.pure = [m for m in a.pure if not (m[0] in ("yt_dlp", "yt_dlp_ejs") or m[0].startswith(("yt_dlp.", "yt_dlp_ejs.")))]
a.datas = [d for d in a.datas if "__pycache__" not in d[0]]

pyz = PYZ(a.pure)   # noqa: F821
exe = EXE(   # noqa: F821
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Sonora",
    icon=str(ROOT / "sonora.ico"),
    console=False,   # a window app: no console (prints go to sonora.log in the data folder)
    version=str(pathlib.Path(SPECPATH) / "version_info.txt"),   # noqa: F821  (written by build_setup.py)
)
coll = COLLECT(exe, a.binaries, a.datas, name="Sonora")   # noqa: F821
