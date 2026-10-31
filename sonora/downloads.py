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
            return {"audio/mp4": "m4a", "video/mp4": "mp4", "audio/webm": "webm"}.get(info["type"], "m4a")
        except urllib.error.HTTPError as e:
            if e.code != 403 or attempt == 3:
                raise


def _download_song(job, t, number):
    name = _song_file_name(t)
    folder = pathlib.Path(job["folder"])
    legacy = _safe_name(f'{t.get("artist", "").split(",")[0].strip()} - {t.get("title", "")}')   # older naming ("Tyler - ...")
    if any(f.suffix != ".part" for n in {name, legacy} for f in folder.glob(f"{glob_escape(n)}.*")):
        return "skipped"   # already downloaded (a .part is a half-finished one from an interrupted download)
    part = folder / (name + ".part")
    # The matched video first; if YouTube won't hand over its audio, fall back to the next-best match.
    candidates = [(t.get("video") or {}).get("videoId")] if (t.get("video") or {}).get("videoId") else []
    try:
        ranked = youtube._cache.get(f'{t.get("artist", "")} - {t["title"]}'.lower()) or youtube._rank_youtube(t["title"], t.get("artist", ""), t.get("durationMs", 0))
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
    return "done"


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
    for n, t in enumerate(job["tracks"], 1):
        if job["cancel"]:
            break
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
