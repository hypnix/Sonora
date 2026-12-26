"""Downloads: saving songs as audio files (with tags and cover art) for offline listening."""
import pathlib
import queue
import os
import re
import threading
import time
import urllib.parse
import urllib.error
import urllib.request

from . import names, net, storage, youtube


_jobs = {}                 # id -> job dict (see start_download)
_jobs_lock = threading.Lock()
_download_queue = queue.Queue()


class _Cancelled(Exception):
    pass


def _safe_name(text, limit=120):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text).strip().rstrip(".")
    return (text or "Untitled")[:limit]


def _big_cover(url):
    # Spotify cover URLs encode the size; ask for the 640px version for the file's artwork.
    return url.replace("ab67616d00001e02", "ab67616d0000b273") if url else url


def _tag_m4a(path, t, number, total):
    from mutagen.mp4 import MP4, MP4Cover
    audio = MP4(str(path))
    audio["\xa9nam"] = [t.get("title", "")]
    audio["\xa9ART"] = [t.get("artist", "")]
    if t.get("album"):
        audio["\xa9alb"] = [t["album"]]
    audio["trkn"] = [(number, total)]
    if str(t.get("image") or "").startswith("https://"):   # (never a file or a device on your network)
        try:
            data = urllib.request.urlopen(urllib.request.Request(_big_cover(t["image"]), headers=net.HEADERS), timeout=15).read()
            audio["covr"] = [MP4Cover(data, imageformat=MP4Cover.FORMAT_JPEG)]
        except Exception:
            pass
    audio.save()


def _fetch_audio(job, video_id, part_path):
    """Save one video's audio stream to part_path; returns its file extension.
    Uses the same stream lookup as playback, with a byte-range request (YouTube refuses some plain
    full-file requests). YouTube intermittently refuses a link (403), so on 403 it waits a moment
    and tries a fresh link, up to 4 times."""
    for attempt in range(4):
        if attempt:
            time.sleep(1.5 * attempt)
        info = youtube.audio_info(video_id, refresh=attempt > 0)
        youtube.wait_until_ready(info)
        req = urllib.request.Request(info["url"], headers={**info["headers"], "Range": "bytes=0-"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp, part_path.open("wb") as out:
                total = int((resp.headers.get("Content-Range") or "/0").rsplit("/", 1)[-1] or 0) or int(resp.headers.get("Content-Length") or 0)
                got = 0
                while chunk := resp.read(256 * 1024):
                    if job["cancel"]:
                        raise _Cancelled()
                    out.write(chunk)
                    got += len(chunk)
                    job["songProgress"] = round(got / total, 3) if total else 0
            if total and got != total:   # the connection dropped partway: never keep half a song
                raise OSError("the connection to YouTube dropped")
            return {"audio/mp4": "m4a", "video/mp4": "mp4", "audio/webm": "webm"}.get(info["type"], "m4a")
        except urllib.error.HTTPError as e:
            if e.code != 403 or attempt == 3:
                raise
        except OSError:
            if attempt == 3:
                raise


def _download_song(job, t, number):
    name = _song_file_name(t)
    folder = pathlib.Path(job["folder"])
    legacy = _safe_name(f'{t.get("artist", "").split(",")[0].strip()} - {t.get("title", "")}')   # older naming ("Tyler - ...")
    have = [f for n in {name, legacy} for f in folder.glob(f"{glob_escape(n)}.*") if f.suffix != ".part"]
    if any(_is_whole(f) for f in have):   # already downloaded (a cut-off file from an older version is fetched again)
        remember_existing(t, next(f for f in have if _is_whole(f)))
        return "skipped"
    part = folder / (name + ".part")
    # The matched video first; if YouTube won't hand over its audio, fall back to the next-best match.
    candidates = [(t.get("video") or {}).get("videoId")] if (t.get("video") or {}).get("videoId") else []
    try:
        ranked = youtube.ranked_matches(t["title"], t.get("artist", ""), t.get("durationMs", 0))   # (never one you said was wrong)
        candidates += [c["videoId"] for c in ranked if c["videoId"] not in candidates][:2]
    except Exception:
        pass
    if not candidates:
        raise ValueError("No YouTube match found")
    error = None
    for video in candidates:
        try:
            ext = _fetch_audio(job, video, part)
            break
        except _Cancelled:
            part.unlink(missing_ok=True)
            raise
        except Exception as e:
            error = e
            part.unlink(missing_ok=True)
    else:
        raise error
    path = folder / f"{name}.{ext}"
    part.replace(path)
    if ext in ("m4a", "mp4"):
        _tag_m4a(path, t, number, job["total"])
    _remember_file(path, video)
    return "done"


# ---------- Playing downloaded songs from this PC ----------
# downloads.json: YouTube video id -> the file it was saved to (inside Music/Sonora). Playback uses the file when
# there is one, so downloaded songs start at once and play without internet.

_index_lock = threading.Lock()
AUDIO_TYPES = {".m4a": "audio/mp4", ".mp4": "video/mp4", ".webm": "audio/webm"}


def _index_file():
    return storage.DATA_DIR / "downloads.json"


def _remember_file(path, video_id):
    if storage.DOWNLOAD_ROOT not in path.parents:
        return
    rel = path.relative_to(storage.DOWNLOAD_ROOT).as_posix()
    with _index_lock:
        index = storage._read_json(_index_file(), {})
        if index.get(video_id) == rel:
            return
        index[video_id] = rel
        storage._write_json(_index_file(), index)


def local_file(video_id):
    """The downloaded file for a YouTube video, if it's still there (and really inside the downloads folder)."""
    if not re.fullmatch(r"[\w-]{11}", video_id or ""):
        return None
    with _index_lock:
        rel = storage._read_json(_index_file(), {}).get(video_id)
    if not isinstance(rel, str):
        return None
    path = (storage.DOWNLOAD_ROOT / rel).resolve()
    ok = storage.DOWNLOAD_ROOT.resolve() in path.parents and path.suffix.lower() in AUDIO_TYPES and path.is_file()
    return path if ok else None


def _is_whole(path):
    """False for an .m4a that was cut off partway: its last block says it's longer than the file."""
    if path.suffix.lower() not in (".m4a", ".mp4"):
        return True
    try:
        size, at = path.stat().st_size, 0
        with path.open("rb") as f:
            while at < size:
                f.seek(at)
                head = f.read(16)
                if len(head) < 8:
                    return False
                n = int.from_bytes(head[:4], "big")
                if n == 1:   # a 64-bit length follows
                    n = int.from_bytes(head[8:16], "big")
                if n == 0:   # "to the end of the file"
                    return True
                if n < 8:
                    return False
                at += n
        return size > 0 and at == size
    except OSError:
        return True   # (can't be read right now: leave it alone)


def remember_existing(t, path):
    """A song downloaded before Sonora kept track of files: play it from disk too, if it's the length of its match."""
    video = t.get("video") or {}
    if path.suffix.lower() != ".m4a" or not video.get("videoId") or not video.get("seconds") or local_file(video["videoId"]):
        return
    try:
        from mutagen.mp4 import MP4
        if abs(MP4(str(path)).info.length - video["seconds"]) <= 3:
            _remember_file(path, video["videoId"])
    except Exception:
        pass


def _look_ahead(folder, t):
    """Get a song's audio link ready (it's remembered, so its download starts sooner)."""
    try:
        if any(f.suffix != ".part" for f in folder.glob(f"{glob_escape(_song_file_name(t))}.*")):
            return
        video = (t.get("video") or {}).get("videoId") or \
            youtube.ranked_matches(t["title"], t.get("artist", ""), t.get("durationMs", 0))[0]["videoId"]
        youtube.audio_info(video)
    except Exception:
        pass   # its own turn will report what's wrong


def _song_file_name(t):
    return _safe_name(f'{names._first_artist(t.get("artist", ""))} - {t.get("title", "")}')


def glob_escape(text):
    return re.sub(r"([\[\]*?])", r"[\1]", text)


def _run_job(job):
    folder = pathlib.Path(job["folder"])
    folder.mkdir(parents=True, exist_ok=True)
    for leftover in folder.glob("*.part"):   # left by a download that was interrupted (e.g. Sonora was closed)
        leftover.unlink(missing_ok=True)
    job["state"] = "running"
    saved_files = []
    ahead = None
    for n, t in enumerate(job["tracks"], 1):
        if ahead:
            ahead.join()   # one lookup at a time
        if job["cancel"]:
            break
        if n < len(job["tracks"]):   # find the next song's audio while this one downloads (most of the time is waiting)
            ahead = threading.Thread(target=_look_ahead, args=(folder, job["tracks"][n]), daemon=True)
            ahead.start()
        job["current"] = f'{t.get("title", "")} · {t.get("artist", "")}'
        job["songProgress"] = 0
        try:
            result = _download_song(job, t, n)
            job[result] += 1
            saved = next((f for f in folder.glob(glob_escape(_song_file_name(t)) + ".*") if f.suffix != ".part"), None)
            if saved:
                saved_files.append(saved.name)
        except _Cancelled:
            break
        except Exception as e:
            job["failed"] += 1
            job["errors"].append(f'{t.get("title", "")}: {str(e)[:120]}')
        time.sleep(0.5)   # be gentle with YouTube
    for leftover in folder.glob("*.part"):   # half-finished file from a cancelled download
        leftover.unlink(missing_ok=True)
    if saved_files:   # playlist file so music players open the songs in this order
        (folder / f'{_safe_name(job["name"])}.m3u8').write_text("#EXTM3U\n" + "\n".join(saved_files) + "\n", encoding="utf-8")
    job["state"] = "cancelled" if job["cancel"] else "finished"
    job["current"] = ""
    job.pop("tracks", None)


def _download_worker():
    while True:
        job = _download_queue.get()
        if not job["cancel"]:
            try:
                _run_job(job)
            except Exception as e:
                job["state"] = "failed"; job["errors"].append(str(e)[:200])
        else:
            job["state"] = "cancelled"


def start_download(body):
    youtube._need_ytdlp("Downloads need")
    tracks = [t for t in body.get("tracks", []) if isinstance(t, dict) and t.get("title")]
    if not tracks:
        raise ValueError("Nothing to download")
    name = _safe_name(body.get("name") or "Downloads", 80)
    job = {"id": os.urandom(5).hex(), "name": name, "folder": str(storage.DOWNLOAD_ROOT / name), "tracks": tracks,
           "total": len(tracks), "done": 0, "skipped": 0, "failed": 0, "errors": [], "current": "",
           "songProgress": 0, "state": "queued", "cancel": False, "started": time.time()}
    with _jobs_lock:
        if not any(th.name == "downloads" for th in threading.enumerate()):
            threading.Thread(target=_download_worker, name="downloads", daemon=True).start()
        _jobs[job["id"]] = job
    _download_queue.put(job)
    return _public(job)


def _public(job):
    return {k: v for k, v in job.items() if k != "tracks"}


def list_downloads():
    with _jobs_lock:
        jobs = sorted(_jobs.values(), key=lambda j: -j["started"])
    return {"root": str(storage.DOWNLOAD_ROOT), "jobs": [_public(j) for j in jobs]}
