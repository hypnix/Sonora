"""YouTube: finding the right video for each song, audio-only playback with yt-dlp, why a video won't play,
importing YouTube links, searching, and turning video titles into artist and song names."""
import json
import pathlib
import queue
import random
import re
import sys
import threading
import time
import urllib.parse
import urllib.error
import urllib.request

from . import history, names, net, storage, updates


_cache_lock = threading.Lock()


def _load_cache():
    global _cache
    _cache = storage._read_json(storage.CACHE_FILE, {})
    # Video mode used to mark every match YouTube wouldn't embed as wrong, until a song had none left
    # ("Couldn't find ..., skipping"). Forget those once: a song with every match marked wrong.
    rejects = _cache.get("!rejects", {})
    if rejects and not _cache.get("!rejects_fixed"):
        for key in [k for k, bad in rejects.items() if _cache.get(k) and all(c["videoId"] in bad for c in _cache[k])]:
            del rejects[key]
        _cache["!rejects_fixed"] = True
    # Videos used to be blocked for good after any "Video unavailable", which can be temporary. Give them
    # another chance once: ones that are really gone get blocked again the first time they fail.
    if not _cache.get("!blocked_v2"):
        _cache.pop("!blocked", None)
        _cache["!blocked_v2"] = True


_load_cache()
YOUTUBE_CHANGED = ("YouTube changed how its search page works, so Sonora can't find songs right now. "
                   "A Sonora update will fix it.")


# ---------- YouTube ----------

_save_timer = None


def _save_cache():
    with _cache_lock:
        data = json.dumps(_cache)
    storage._write_text_atomic(storage.CACHE_FILE, data)


def _schedule_cache_save():
    """Batch cache writes instead of rewriting the whole file after every search."""
    global _save_timer
    with _cache_lock:
        if _save_timer and _save_timer.is_alive():
            return
        _save_timer = threading.Timer(5, _save_cache)
        _save_timer.daemon = True
        _save_timer.start()


def _dur_to_sec(text):
    secs = 0
    for part in text.split(":"):
        secs = secs * 60 + int(part)
    return secs


def _norm(s):
    return re.sub(r"[^a-z0-9 ]", "", s.lower())


def search_youtube(title, artist, duration_ms, reject=None, skip=()):
    """Best YouTube match for a song. `reject` marks a video as wrong for this song; that choice is
    remembered so the song never matches it again, even after reloading the playlist. `skip` passes
    over videos just this once (e.g. one whose audio couldn't be fetched right now)."""
    key = f"{artist} - {title}".lower()
    with _cache_lock:
        if reject and reject not in _cache.setdefault("!rejects", {}).setdefault(key, []):
            _cache["!rejects"][key].append(reject)
    if reject:
        _schedule_cache_save()
    return ranked_matches(title, artist, duration_ms, skip)[0]


_researched = {}   # song -> when it was last searched again because all its matches were used up


def ranked_matches(title, artist, duration_ms, skip=()):
    """The song's YouTube matches, best first, without the ones you said were wrong, removed videos and `skip`.
    When every match it had is wrong or gone, searches again (at most once a day per song)."""
    key = f"{artist} - {title}".lower()
    with _cache_lock:
        ranked = _cache.get(key)
        gone = set(_cache.get("!rejects", {}).get(key, [])) | set(_cache.get("!blocked", []))
    used_up = ranked is not None and all(c["videoId"] in gone for c in ranked) and time.time() - _researched.get(key, 0) > 86400
    if ranked is None or used_up:
        if used_up:
            _researched[key] = time.time()
        ranked = _rank_youtube(title, artist, duration_ms, exclude=gone)
        with _cache_lock:
            _cache[key] = ranked
        _schedule_cache_save()
    good = [c for c in ranked if c["videoId"] not in gone and c["videoId"] not in skip]
    if not good:
        raise ValueError("No more YouTube matches")
    return good


def search_music_video(title, artist, duration_ms):
    """A watchable video for video mode. Song matches are mostly label audio uploads, which YouTube
    usually won't show outside youtube.com, so look for the music video instead."""
    key = f"!mv:{artist} - {title}".lower()
    with _cache_lock:
        ranked = _cache.get(key)
    if ranked is None:
        ranked = _rank_youtube(title, artist, duration_ms, video=True)
        with _cache_lock:
            _cache[key] = ranked
        _schedule_cache_save()
    if not ranked:
        raise ValueError("No music video")
    return ranked[0]


def _rank_youtube(title, artist, duration_ms, video=False, exclude=()):
    clean = re.sub(r"\s*[-(\[][^-()\[\]]*(remaster|version|mono|stereo)[^)\]]*[)\]]?\s*$", "", title, flags=re.I)
    title = clean or title
    q = f"{names._first_artist(artist)} {title} {'official video' if video else 'audio'}"
    # YouTube occasionally returns an odd page or times out; retry before giving up on a song.
    m, reached = None, False
    for attempt in range(3):
        try:
            html = net.fetch("https://www.youtube.com/results?search_query=" + urllib.parse.quote(q))
            reached = True
            m = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
        except OSError:
            m = None
        if m:
            break
        time.sleep(1 + attempt)
    if not m:   # it answered, but not with what Sonora reads: YouTube changed its page
        raise ValueError(YOUTUBE_CHANGED if reached else net.OFFLINE.format("YouTube"))
    try:
        data = json.loads(m.group(1))
    except ValueError:
        raise ValueError(YOUTUBE_CHANGED) from None

    candidates = []

    def walk(node):
        if isinstance(node, dict):
            vr = node.get("videoRenderer")
            if vr and vr.get("videoId") and vr.get("lengthText"):
                candidates.append({
                    "videoId": vr["videoId"],
                    "title": "".join(r.get("text", "") for r in vr.get("title", {}).get("runs", [])),
                    "channel": "".join(r.get("text", "") for r in vr.get("ownerText", {}).get("runs", [])),
                    "seconds": _dur_to_sec(vr["lengthText"].get("simpleText", "0")),
                })
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    if not candidates:
        raise ValueError("No YouTube results")

    # Score: prefer results whose length matches the Spotify track, that mention
    # the title, and that look like official audio; avoid live/cover/remix versions.
    target = (duration_ms or 0) / 1000
    t_title, t_artist = _norm(title), _norm(names._first_artist(artist))
    bad_words = ["live", "cover", "remix", "sped up", "slowed", "nightcore", "karaoke", "reaction", "8d"]

    def score(c, rank):
        s = -rank * 2
        ct = _norm(c["title"])
        if target:   # (music videos often run longer, with an intro or a skit)
            s -= min(abs(c["seconds"] - target), 120) / (8 if video else 4)
        if t_title and t_title in ct:
            s += 10
        if t_artist and (t_artist in ct or t_artist in _norm(c["channel"])):
            s += 6
        if c["channel"].endswith(" - Topic"):
            s += -30 if video else 8   # "Topic" uploads are audio with a still picture
        if video and re.search(r"official (music )?video|\(video\)", c["title"], re.I):
            s += 8
        for w in bad_words:
            if w in ct and w not in t_title:
                s -= 15
        return s

    candidates = [c for c in candidates[:12] if c["videoId"] not in exclude]
    ranked = sorted(enumerate(candidates), key=lambda rc: -score(rc[1], rc[0]))
    return [c for _, c in ranked[:5]]


# ---------- Audio-only playback ----------
# Pulls just the audio stream for a video with yt-dlp and relays it to the page's <audio> player,
# so there are no YouTube ads and playback keeps going in the background.

yt_dlp = None   # loaded in the background once the server starts (importing it takes ~0.5 s), or on first use
_ytdlp_lock = threading.Lock()


def _need_ytdlp(feature="Audio-only mode needs"):
    """yt-dlp, importing it the first time it's needed."""
    global yt_dlp
    if yt_dlp is None:
        with _ytdlp_lock:
            if yt_dlp is None:
                try:
                    module = updates.import_ytdlp()   # (in Sonora.exe: the newest downloaded copy, else the bundled one)
                except ImportError:
                    raise RuntimeError(f"{feature} yt-dlp: run  python -m pip install -r requirements.txt") from None
                yt_dlp = module
    return yt_dlp

_audio_cache = {}           # videoId -> {"url", "headers", "type", "expires"}
_audio_failed = {}          # videoId -> (retry after, reason): don't hammer YouTube for a video that just failed
_audio_locks = {}
_audio_locks_lock = threading.Lock()


def _ydl_opts():
    # Some videos have no separate audio stream; "best" (video+audio) still plays in an <audio> tag.
    opts = {"quiet": True, "no_warnings": True, "noplaylist": True,
            "format": "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best"}
    try:   # a JS runtime that keeps YouTube extraction reliable: bundled with Sonora.exe, or pip's deno package
        bundled = pathlib.Path(getattr(sys, "_MEIPASS", "")) / "deno.exe"
        if getattr(sys, "frozen", False) and bundled.exists():
            path = str(bundled)
        else:
            import deno
            path = deno.find_deno_bin()
        opts["js_runtimes"] = {"deno": {"path": path}}
    except Exception:
        pass
    return opts


_ydl_pool = queue.SimpleQueue()


def warm_up():
    """Load yt-dlp's YouTube code and get one downloader ready (yt-dlp loads its sites on first use), so the first
    song starts sooner, and the daily update can't swap those files halfway through loading them."""
    _need_ytdlp()
    ydl = yt_dlp.YoutubeDL(_ydl_opts())
    for site in ("Youtube", "YoutubeTab", "YoutubeSearch"):
        ydl.get_info_extractor(site)
    _ydl_pool.put(ydl)


def _extract(video_id):
    # Creating a YoutubeDL is slow (~0.5 s), so reuse them. Each one is used by one thread at a time.
    try:
        ydl = _ydl_pool.get_nowait()
    except queue.Empty:
        ydl = yt_dlp.YoutubeDL(_ydl_opts())
    try:
        return ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    finally:
        _ydl_pool.put(ydl)


# Why YouTube wouldn't hand over a video's audio, and how long to wait before asking again:
_GONE = re.compile(r"confirm your age|age.restricted|inappropriate for some users|Private video|has been removed|"
                   r"been terminated|no longer available|video has been deleted", re.I)        # for good
_RATE_LIMITED = re.compile(r"not a bot|HTTP Error 429|Too Many Requests", re.I)               # slow down
_TOOLS_OUTDATED = re.compile(r"Signature extraction failed|nsig extraction failed|Unable to extract|"
                             r"Failed to extract any player response|Requested format is not available|"
                             r"Please report this issue", re.I)
_UNAVAILABLE = re.compile(r"Video unavailable|not (made )?available in your country|blocked it in", re.I)   # maybe later


def _classify_failure(video_id, error):
    """(message for the page, seconds before trying this video again). Only videos that are truly gone or
    age-restricted are blocked for good; a dropped connection or a busy YouTube is retried soon."""
    gone = _GONE.search(error)
    if gone:   # never pick it as a song's match again
        with _cache_lock:
            bad = _cache.setdefault("!blocked", [])
            if video_id not in bad:
                bad.append(video_id)
        _schedule_cache_save()
        return ("YouTube won't play this video here (" + ("age-restricted" if "age" in gone.group(0).lower() or
                "inappropriate" in gone.group(0).lower() else "removed or private") + ")", 3600)
    if _RATE_LIMITED.search(error):
        return "YouTube is asking Sonora to slow down; trying again in a few minutes", 300
    if _TOOLS_OUTDATED.search(error):
        return ("YouTube changed something, so audio-only mode can't play this right now. Sonora updates its "
                "YouTube tools once a day, which usually fixes it; video mode still works"), 120
    if _UNAVAILABLE.search(error):
        return "YouTube won't play this video here right now (unavailable)", 3600
    return net.OFFLINE.format("YouTube") if re.search(r"getaddrinfo|timed out|Connection|urlopen error|Network", error, re.I) \
        else "Couldn't get this song from YouTube just now", 30   # e.g. a dropped connection: retry soon


def wait_until_ready(info):
    """Since late October 2026 YouTube makes each new audio link wait a few seconds before it works, and refuses it
    (403 Forbidden) until then; yt-dlp reports the moment as available_at. Wait for it (at most 15 s)."""
    delay = (info.get("ready_at") or 0) - time.time()
    if delay > 0:
        time.sleep(min(delay + 0.2, 15))


def audio_info(video_id, refresh=False):
    _need_ytdlp("Audio-only mode needs")
    if not re.fullmatch(r"[\w-]{11}", video_id or ""):
        raise ValueError("bad video id")
    with _audio_locks_lock:
        lock = _audio_locks.setdefault(video_id, threading.Lock())
    with lock:  # the page pre-loads the next song, so avoid extracting the same video twice at once
        info = _audio_cache.get(video_id)
        if info and not refresh and info["expires"] > time.time():
            return info
        failed = _audio_failed.get(video_id)
        if failed and failed[0] > time.time():   # failed a moment ago: don't ask YouTube again yet
            raise RuntimeError(failed[1])
        try:
            data = _extract(video_id)
        except Exception as e:
            msg, wait = _classify_failure(video_id, str(e))
            if len(_audio_failed) > 500:   # forget old failures
                for k in [k for k, (until, _) in _audio_failed.items() if until < time.time()]:
                    del _audio_failed[k]
            _audio_failed[video_id] = (time.time() + wait, msg)
            raise RuntimeError(msg) from None
        _audio_failed.pop(video_id, None)
        exp = re.search(r"[?&]expire=(\d+)", data["url"])
        info = {
            "url": data["url"],
            "headers": data.get("http_headers") or {},
            "type": {"m4a": "audio/mp4", "mp4": "video/mp4", "webm": "audio/webm"}.get(data.get("ext"), "audio/mp4"),
            "expires": (int(exp.group(1)) if exp else time.time() + 3600) - 300,
            "ready_at": data.get("available_at") or 0,   # YouTube refuses a fresh link (403) until this moment
        }
        if len(_audio_cache) > 2000:   # links expire after a few hours anyway: drop the expired ones
            for k in [k for k, v in _audio_cache.items() if v["expires"] < time.time()]:
                _audio_cache.pop(k, None)
        _audio_cache[video_id] = info
        return info


# ---------- Radio (keep playing similar songs when the queue ends) ----------
# Uses YouTube's own "Mix" for a few recent songs, then filters out live versions, covers, long
# compilations and songs already queued, cleans up the titles and spreads the picks across artists.

_RADIO_JUNK_WORDS = ("live", "cover", "karaoke", "nightcore", "sped up", "slowed", "8d audio", "reaction",
                     "full album", "hour", "compilation", "instrumental", "type beat", "playlist")
_TITLE_NOISE = re.compile(r"\s*[\(\[][^)\]]*(official|video|audio|lyric|visuali[sz]er|\bhd\b|4k|mv\b|music|explicit|clean|shot by|prod\.|prod by|produced by|dir\.|directed)[^)\]]*[\)\]]", re.I)
# " - ", "– ", " —", and "Lil Uzi Vert- Dolly" (but not hyphens inside words, like Jay-Z)
_DASH = re.compile(r"\s+[-\u2013\u2014]\s*|\s*[\u2013\u2014]\s+|(?<=\w)-\s+")
_known_artists = {"at": 0, "names": []}


def _library_artists():
    """Artist names from your playlists and history, longest first (refreshed every minute)."""
    if time.time() - _known_artists["at"] > 60:
        found = {names._main_artist(t.get("artist", "")) for t in history._library_tracks()} | {names._main_artist(e["artist"]) for e in history._read_listens()}
        _known_artists.update(at=time.time(), names=sorted((n for n in found if len(n) > 2), key=len, reverse=True))
    return _known_artists["names"]


def _clean_artist(name):
    name = re.sub(r"\s*-\s*Topic$|VEVO$|\s*Official$", "", name or "", flags=re.I).strip()
    return re.sub(r"(?<=[a-z])Music$", "", name)   # "EminemMusic" -> "Eminem"


def _parse_video_title(raw, channel):
    """'Journey - Wheel in the Sky (Official HD Video - 1978)' -> ('Journey', 'Wheel in the Sky')"""
    text = _TITLE_NOISE.sub("", raw or "")
    text = re.sub(r'["“”]', "", text).strip()
    parts = _DASH.split(text, maxsplit=1)
    if len(parts) == 2 and all(x.strip() for x in parts):
        artist, title = (x.strip() for x in parts)
        ch = _clean_artist(channel).lower()
        known = set(_library_artists())
        if ch and ch in title.lower() and ch not in artist.lower():
            artist, title = title, artist   # it was "Song - Artist"
        elif names._main_artist(title) in known and names._main_artist(artist) not in known:
            artist, title = title, artist   # "Yo Voy - Lil Uzi Vert": an artist you listen to is after the dash
    else:
        artist, title = _clean_artist(channel), text.strip()
        low = title.lower()
        for name in _library_artists():   # "Lil Uzi Vert Buy It" uploaded on someone else's channel
            if low.startswith(name + " ") and len(title) > len(name) + 1:
                artist, title = title[:len(name)], title[len(name):].strip(" :-")
                break
    for sep in (" | ", " // "):   # 'TWO DOOR CINEMA CLUB | WHAT YOU KNOW'
        if sep in title:
            parts = [x.strip() for x in title.split(sep) if x.strip()]
            title = ([x for x in parts if x.lower() != artist.lower()] or parts)[-1]
    if title.lower().startswith(artist.lower() + " "):   # 'Dominic Fike Babydoll' -> 'Babydoll'
        title = title[len(artist):].strip()
    if title.isupper() and len(title) > 3:
        title = title.title()
    return artist, title


# ---------- Importing from YouTube links ----------

def _yt_track(video_id, raw_title, channel, seconds, track=None, artists=None, album=""):
    if track and artists:   # YouTube Music gives proper song/artist names
        artist, title = ", ".join(artists), track
    else:
        artist, title = _parse_video_title(raw_title, channel)
    return {"title": title or raw_title, "artist": artist or _clean_artist(channel), "album": album or "",
            "durationMs": int((seconds or 0) * 1000), "image": f"https://i.ytimg.com/vi/{video_id}/mqdefault.jpg",
            "id": f"yt:{video_id}",
            "video": {"videoId": video_id, "title": raw_title, "channel": channel or "", "seconds": int(seconds or 0)}}


def youtube_import(url):
    """A YouTube / YouTube Music video or playlist link -> {name, tracks}, in the same shape as Spotify playlists."""
    _need_ytdlp("YouTube links need")
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not (host in ("youtu.be", "youtube.com") or host.endswith(".youtube.com")):
        raise ValueError("That doesn't look like a YouTube link")
    qs = urllib.parse.parse_qs(parsed.query)
    vid = qs.get("v", [""])[0] or (parsed.path.strip("/").split("/")[-1] if "youtu.be" in parsed.netloc or "/shorts/" in parsed.path else "")
    opts = {**_ydl_opts(), "noplaylist": True}
    opts.pop("format", None)
    if re.fullmatch(r"[\w-]{11}", vid or ""):   # a single video (a shared link may also carry a playlist id; play just the video)
        with yt_dlp.YoutubeDL(opts) as ydl:
            i = ydl.extract_info(f"https://www.youtube.com/watch?v={vid}", download=False, process=False)
        t = _yt_track(vid, i.get("title", ""), i.get("channel") or i.get("uploader", ""), i.get("duration"),
                      i.get("track"), i.get("artists") or ([i["artist"]] if i.get("artist") else None), i.get("album"))
        return {"name": t["title"], "image": t["image"], "owner": "YouTube", "url": url, "tracks": [t]}
    if qs.get("list") or "/browse/MPREb" in parsed.path:   # a playlist, or a YouTube Music album page
        flat = {**opts, "extract_flat": "in_playlist", "noplaylist": False, "playlistend": 5000}
        target = f"https://www.youtube.com/playlist?list={qs['list'][0]}" if qs.get("list") else url
        with yt_dlp.YoutubeDL(flat) as ydl:
            p = ydl.extract_info(target, download=False)
            if p.get("_type") == "url" and p.get("url"):   # album page -> its playlist
                p = ydl.extract_info(p["url"], download=False)
        tracks = [_yt_track(e["id"], e.get("title", ""), e.get("channel") or e.get("uploader", ""), e.get("duration"))
                  for e in (p.get("entries") or []) if e and e.get("id") and e.get("title") not in ("[Private video]", "[Deleted video]")]
        if not tracks:
            raise ValueError("That YouTube playlist is empty or private")
        return {"name": re.sub(r"^Album - ", "", p.get("title") or "YouTube playlist"), "image": tracks[0]["image"],
                "owner": p.get("channel") or p.get("uploader") or "YouTube", "url": url, "tracks": tracks}
    raise ValueError("That doesn't look like a YouTube video or playlist link")


def youtube_search(query, limit=20):
    """Search YouTube for songs: drops long mixes/compilations and anything that isn't song-length.
    Words like "live" or "remix" are only filtered out if you didn't search for them."""
    _need_ytdlp("Search needs")
    query = (query or "").strip()[:150]
    if not query:
        raise ValueError("Type something to search for")
    opts = {**_ydl_opts(), "extract_flat": "in_playlist", "noplaylist": False}
    opts.pop("format", None)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch40:{query}", download=False)
    q = query.lower()
    junk = [w for w in _RADIO_JUNK_WORDS if w not in q]
    tracks, seen = [], set()
    for e in info.get("entries") or []:
        dur, raw = e.get("duration") or 0, e.get("title") or ""
        if not e.get("id") or not 45 <= dur <= 900 or any(w in raw.lower() for w in junk):
            continue
        t = _yt_track(e["id"], raw, e.get("channel") or e.get("uploader", ""), dur)
        key = (t["title"].lower(), names._main_artist(t["artist"]))
        if key in seen:
            continue   # the same song uploaded twice
        seen.add(key); tracks.append(t)
        if len(tracks) >= limit:
            break
    if len(tracks) < 8:   # "2000s throwback", "late night vibes": YouTube mostly has long mixes, so use playlists instead
        search_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(query) + "&sp=EgIQAw%3D%3D"
        with yt_dlp.YoutubeDL({**opts, "playlistend": 3}) as ydl:
            lists = [e for e in (ydl.extract_info(search_url, download=False).get("entries") or []) if e.get("id")][:2]
        for pl in lists:
            try:
                with yt_dlp.YoutubeDL({**opts, "playlistend": 60}) as ydl:
                    entries = ydl.extract_info(f"https://www.youtube.com/playlist?list={pl['id']}", download=False).get("entries") or []
            except Exception:
                continue
            for e in entries:
                dur, raw = (e or {}).get("duration") or 0, (e or {}).get("title") or ""
                if not e or not e.get("id") or not 45 <= dur <= 900 or any(w in raw.lower() for w in junk):
                    continue
                t = _yt_track(e["id"], raw, e.get("channel") or e.get("uploader", ""), dur)
                key = (t["title"].lower(), names._main_artist(t["artist"]))
                if key not in seen:
                    seen.add(key); tracks.append(t)
        random.shuffle(tracks)   # mix the playlists together
        tracks = tracks[:max(limit, 30)]
    return {"query": query, "tracks": tracks}
