"""Keeps yt-dlp current in the installed version (Sonora.exe), which has no pip.

YouTube changes often and yt-dlp releases follow, so Sonora.exe ships yt-dlp (and yt-dlp-ejs, which it needs) as
plain Python files instead of building them in. Once a day it checks PyPI (where pip gets them too) for a newer
release, downloads it, checks it against the sha256 PyPI lists, and unpacks it into the data folder; the next
start uses it. It only takes releases that have been out for two days (a bad release is usually pulled by then).
If a new copy ever fails to load, Sonora goes back to the one it came with.
The source version (python app.py) updates yt-dlp with pip instead (see app.py)."""
import datetime
import hashlib
import io
import json
import re
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

from . import storage

FROZEN = bool(getattr(sys, "frozen", False))
BUNDLED = Path(getattr(sys, "_MEIPASS", ".")) / "tools"   # the yt-dlp that came with this copy of Sonora.exe
_active = {"path": None}


def _tools():
    return storage.DATA_DIR / "tools"


def _current_update():
    try:
        name = (_tools() / "current").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    folder = _tools() / name
    return folder if re.fullmatch(r"yt-dlp-[\w.]+", name) and (folder / "yt_dlp" / "__init__.py").exists() else None


def _copy_version(folder):
    """The version of the yt-dlp copy in a folder, e.g. (2026, 12, 12); () if there isn't one."""
    try:
        text = (folder / "yt_dlp" / "version.py").read_text(encoding="utf-8")
    except OSError:
        return ()
    m = re.search(r"__version__\s*=\s*['\"]([\d.]+)", text)
    return _version(m.group(1)) if m else ()


def use_newest_ytdlp():
    """Call before yt-dlp is first imported: puts the newest copy (a downloaded update, else the bundled one) on
    the import path, and clears out older downloaded copies."""
    if not FROZEN:
        return
    newest = _current_update()
    if newest and _copy_version(BUNDLED) and _copy_version(BUNDLED) >= _copy_version(newest):
        newest = None   # this Sonora came with a newer (or the same) yt-dlp than the one downloaded earlier
        (_tools() / "current").unlink(missing_ok=True)
    if _tools().exists():
        for old in _tools().glob("yt-dlp-*"):
            if old != newest:
                shutil.rmtree(old, ignore_errors=True)
    for folder in (newest, BUNDLED):
        if folder and (folder / "yt_dlp" / "__init__.py").exists():
            sys.path.insert(0, str(folder))
            _active["path"] = folder
            return


def import_ytdlp():
    """yt-dlp, from the copy use_newest_ytdlp picked. A downloaded update that won't load falls back to the
    bundled copy (and is forgotten, so the next check downloads a fresh one)."""
    try:
        import yt_dlp
        return yt_dlp
    except Exception:
        if not FROZEN or _active["path"] in (None, BUNDLED):
            raise
        print("The downloaded yt-dlp update didn't load; using the one Sonora came with")
        sys.path.remove(str(_active["path"]))
        for name in [m for m in sys.modules if m == "yt_dlp" or m.startswith(("yt_dlp.", "yt_dlp_ejs"))]:
            del sys.modules[name]
        (_tools() / "current").unlink(missing_ok=True)
        sys.path.insert(0, str(BUNDLED))
        _active["path"] = BUNDLED
        import yt_dlp
        return yt_dlp


def _version(text):
    return tuple(int(x) for x in re.findall(r"\d+", text))


def _pypi(name):
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/json", timeout=20) as r:
        return json.loads(r.read())


def _wheel(files):
    """The pure-Python wheel from a PyPI file list, downloaded and checked against PyPI's sha256."""
    w = next((f for f in files if f["packagetype"] == "bdist_wheel" and f["filename"].endswith("-py3-none-any.whl")), None)
    if not w:
        raise ValueError("this release has no plain-Python download to use")
    with urllib.request.urlopen(w["url"], timeout=120) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != w["digests"]["sha256"]:
        raise ValueError(f"{w['filename']} didn't match PyPI's checksum; not using it")
    return zipfile.ZipFile(io.BytesIO(data))


def _unpack(wheel, package, dest):
    for item in wheel.infolist():
        if item.filename.startswith(package + "/") and not item.is_dir():
            target = dest / item.filename
            if dest.resolve() not in target.resolve().parents:   # never write outside the folder
                raise ValueError(f"unexpected path in the download: {item.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(wheel.read(item))


SETTLE_HOURS = 48


def _settled_release(releases, current):
    """(version, files) of the newest release that's newer than `current` and has been out for SETTLE_HOURS, else
    (None, None). Waiting a couple of days means a bad release (say, from a hijacked account) has usually been
    noticed and pulled before Sonora would ever download it. Pulled ("yanked") releases are skipped."""
    now = datetime.datetime.now(datetime.timezone.utc)
    for version in sorted(releases, key=_version, reverse=True):
        if _version(version) <= current:
            break
        files = [f for f in releases[version] if not f.get("yanked")]
        if not files or not re.fullmatch(r"[\d.]+", version):   # (no pre-releases)
            continue
        uploaded = min(datetime.datetime.fromisoformat(f["upload_time_iso_8601"].replace("Z", "+00:00")) for f in files)
        if (now - uploaded).total_seconds() >= SETTLE_HOURS * 3600:
            return version, files
    return None, None


def update_ytdlp():
    """Download a newer yt-dlp if there is one (used from the next start). Returns its version, or None."""
    if not FROZEN:
        return None
    yt_dlp = import_ytdlp()
    meta = _pypi("yt-dlp")
    latest, files = _settled_release(meta["releases"], _version(yt_dlp.version.__version__))
    if not latest:
        return None
    main = _wheel(files)
    # the yt-dlp-ejs version this release asks for (its "default" extra pins one exactly)
    info = next(n for n in main.namelist() if n.endswith(".dist-info/METADATA"))
    pin = re.search(r"^Requires-Dist: yt-dlp-ejs==([\w.]+)", main.read(info).decode("utf-8", "replace"), re.M)
    dest = _tools() / f"yt-dlp-{latest}"
    work = dest.with_name(dest.name + ".partial")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        _unpack(main, "yt_dlp", work)
        if pin:
            ejs = _pypi("yt-dlp-ejs")["releases"].get(pin.group(1))
            if not ejs:
                raise ValueError(f"yt-dlp-ejs {pin.group(1)} isn't on PyPI")
            _unpack(_wheel(ejs), "yt_dlp_ejs", work)
        elif (BUNDLED / "yt_dlp_ejs").exists():
            shutil.copytree(BUNDLED / "yt_dlp_ejs", work / "yt_dlp_ejs")
        shutil.rmtree(dest, ignore_errors=True)
        work.rename(dest)
    except Exception:
        shutil.rmtree(work, ignore_errors=True)
        raise
    (_tools() / "current").write_text(dest.name, encoding="utf-8")
    return latest
