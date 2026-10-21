"""Radio: keeps playing similar songs when the queue ends, using YouTube's own mixes."""
import re
from concurrent.futures import ThreadPoolExecutor

from . import names, youtube


def _mix_entries(video_id):
    opts = {**youtube._ydl_opts(), "extract_flat": "in_playlist", "playlistend": 50, "noplaylist": False}
    opts.pop("format", None)
    with youtube.yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}&list=RD{video_id}", download=False)
    return info.get("entries") or []


def radio_tracks(body):
    youtube._need_ytdlp("Radio needs")
    seeds = [v for v in body.get("seeds", []) if re.fullmatch(r"[\w-]{11}", v or "")][:4]
    if not seeds and body.get("seedSongs"):   # e.g. "radio from this artist": look up their songs on YouTube first
        def vid(t):
            try:
                return youtube.search_youtube(t["title"], t.get("artist", ""), t.get("durationMs", 0))["videoId"]
            except Exception:
                return None
        with ThreadPoolExecutor(max_workers=3) as pool:
            seeds = [v for v in pool.map(vid, body["seedSongs"][:3]) if v]
    if not seeds:
        raise ValueError("Play a song first so radio knows what you like")
    exclude = set(body.get("exclude", []))
    avoid = {names._main_artist(a) for a in body.get("avoidArtists", [])}
    known = {names._main_artist(a) for a in body.get("recentArtists", [])}
    focus = names._main_artist(body.get("focusArtist", ""))   # artist radio: that artist may take up to 5 spots
    want = min(int(body.get("count") or 10), 25)

    with ThreadPoolExecutor(max_workers=len(seeds)) as pool:
        mixes = list(pool.map(lambda v: _quiet_list(_mix_entries, v), seeds))
    # Interleave the mixes so no single seed dominates, skipping each mix's first entry (the seed itself).
    candidates, seen = [], set()
    for i in range(1, 51):
        for mix in mixes:
            if i < len(mix):
                e = mix[i]
                if e.get("id") and e["id"] not in seen:
                    seen.add(e["id"]); candidates.append(e)

    picks, per_artist, last_artist = [], {}, None
    for e in candidates:
        vid, dur = e["id"], e.get("duration") or 0
        raw = e.get("title") or ""
        if vid in exclude or not 60 <= dur <= 600:
            continue
        if any(w in raw.lower() for w in youtube._RADIO_JUNK_WORDS):
            continue
        artist, title = youtube._parse_video_title(raw, e.get("channel") or e.get("uploader") or "")
        a = names._main_artist(artist)
        cap = 5 if a and a == focus else 2
        if not title or a in avoid or per_artist.get(a, 0) >= cap or a == last_artist:
            continue   # spread across artists: at most 2 per batch (5 for the artist you picked), never twice in a row
        if a in known and per_artist.get(a, 0) >= 1:
            continue   # artists you just heard get at most one spot
        picks.append({
            "title": title, "artist": artist, "durationMs": int(dur * 1000), "radio": True,
            "image": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
            "video": {"videoId": vid, "title": raw, "channel": e.get("channel") or e.get("uploader") or "", "seconds": int(dur)},
        })
        per_artist[a] = per_artist.get(a, 0) + 1
        last_artist = a
        if len(picks) >= want:
            break
    return {"tracks": picks}


def _quiet_list(fn, arg):
    try:
        return fn(arg)
    except Exception as e:
        print("Radio mix failed:", e)
        return []
