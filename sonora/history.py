"""Listening history: Wrapped, the Home screen, and what smart shuffle knows about each song."""
import datetime
import json
import random
import time

from . import library, names, storage


# ---------- Listening history & Wrapped ----------

def record_listen(body):
    secs = max(0, min(int(body.get("secs") or 0), 6 * 3600))
    if secs < 3 or not body.get("title"):
        return {"ok": False}
    finished = bool(body.get("finished"))
    event = {
        "ts": int(body.get("ts") or time.time()),
        "title": str(body["title"])[:200], "artist": str(body.get("artist") or "")[:200],
        "album": str(body.get("album") or "")[:200], "image": str(body.get("image") or "")[:500],
        "secs": secs, "duration": int(body.get("duration") or 0), "finished": finished,
        "skipped": not finished and secs < 30,   # bailed out within 30 seconds
    }
    with storage._listens_lock, storage._retry(lambda: storage.LISTENS_FILE.open("a", encoding="utf-8")) as f:
        f.write(json.dumps(event) + "\n")
    return {"ok": True}


_listens_memo = {"sig": None, "events": []}


def _clean_listen(e):
    """One history line in the shape everything else expects, or None if it isn't usable (so one bad line
    can't break Wrapped, Home or smart shuffle)."""
    if not isinstance(e, dict) or not isinstance(e.get("title"), str) or not e["title"]:
        return None
    try:
        secs, ts = max(0, int(e.get("secs") or 0)), int(e["ts"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    try:
        duration = max(0, int(e.get("duration") or 0))
    except (TypeError, ValueError, OverflowError):
        duration = 0
    text = lambda k: e[k] if isinstance(e.get(k), str) else ""
    finished = bool(e.get("finished"))
    return {"ts": ts, "title": e["title"], "artist": text("artist"), "album": text("album"), "image": text("image"),
            "secs": secs, "duration": duration, "finished": finished,
            "skipped": bool(e["skipped"]) if "skipped" in e else (not finished and secs < 30)}


def _read_listens():
    """Every song you've played (Wrapped, Home and smart shuffle all use it). Kept in memory and only re-read
    when the file changes; after a few years it's tens of thousands of lines. Treat the result as read-only."""
    try:
        st = storage.LISTENS_FILE.stat()
        sig = (st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        return []
    if sig != _listens_memo["sig"]:
        out = []
        with storage._listens_lock, storage._retry(lambda: storage.LISTENS_FILE.open(encoding="utf-8")) as f:
            for line in f:
                try:
                    e = _clean_listen(json.loads(line))
                except ValueError:
                    continue   # e.g. half a line from a crash
                if e:
                    out.append(e)
        _listens_memo.update(sig=sig, events=out)
    return _listens_memo["events"]


def song_history():
    """For smart shuffle: when each song was last played, and how often it was played or skipped."""
    out = {}
    for e in _read_listens():
        h = out.setdefault(f'{e["title"]}|{e["artist"]}'.lower(), {"last": 0, "plays": 0, "skips": 0})
        h["last"] = max(h["last"], e["ts"])
        h["plays"] += bool(e["finished"] or e["secs"] >= 30)
        h["skips"] += bool(e.get("skipped"))
    return {"songs": out}


_library_memo = {"sig": None, "tracks": []}


def _library_tracks():
    """Every song in your saved playlists and in the Spotify playlists the app has a copy of.
    Remembered until one of those files changes (big playlists alone can be thousands of songs)."""
    files = sorted(storage.PLAYLIST_CACHE.glob("*.json")) if storage.PLAYLIST_CACHE.exists() else []
    files.append(storage.PLAYLISTS_FILE)
    sig = tuple((str(f), f.stat().st_mtime) for f in files if f.exists())
    if sig != _library_memo["sig"]:
        out = []
        for f in files[:-1]:
            out += storage._read_json(f, {}).get("tracks", [])
        for pl in storage._read_json(storage.PLAYLISTS_FILE, []):
            out += pl.get("tracks", [])
        _library_memo.update(sig=sig, tracks=out)
    return _library_memo["tracks"]


def home_data():
    """The personal hub: last song, songs to rediscover, and your top artists this week."""
    events = sorted(_read_listens(), key=lambda e: e["ts"])
    now = time.time()
    counts = lambda e: e["finished"] or e["secs"] >= 30
    songs = {}
    for e in events:
        key = f'{e["title"]}|{e["artist"]}'.lower()
        sg = songs.setdefault(key, {"title": e["title"], "artist": e["artist"], "album": e.get("album", ""),
                                    "image": "", "durationMs": e.get("duration", 0) * 1000, "plays": 0, "last": 0})
        sg["plays"] += bool(counts(e)); sg["last"] = e["ts"]; sg["image"] = e.get("image") or sg["image"]

    # Rediscover: songs you played at least twice but not in the last 3 weeks...
    old = [x for x in songs.values() if x["plays"] >= 2 and now - x["last"] > 21 * 86400]
    rediscover = [{**x, "why": f'Last played {int((now - x["last"]) // 86400)} days ago'}
                  for x in sorted(old, key=lambda x: -x["plays"])[:12]]
    # ...topped up with songs from your playlists you haven't played in the app yet.
    if len(rediscover) < 12:
        seen, extra = set(songs), []
        for t in _library_tracks():
            k = f'{t.get("title", "")}|{t.get("artist", "")}'.lower()
            if t.get("title") and k not in seen:
                seen.add(k); extra.append(t)
        for t in random.sample(extra, min(len(extra), 12 - len(rediscover))):
            rediscover.append({**{k: t.get(k) for k in ("title", "artist", "album", "image", "durationMs", "id", "video")},
                               "why": "From your playlists, not played here yet"})

    # Your artists: this week if you've listened this week, otherwise all time.
    def top_artists(evs):
        artists = {}
        for e in evs:
            name = names._first_artist(e["artist"]) or "Unknown"
            a = artists.setdefault(name.lower(), {"name": name, "secs": 0, "image": "", "songs": {}})
            a["secs"] += e["secs"]; a["image"] = e.get("image") or a["image"]
            sg = a["songs"].setdefault(e["title"].lower(), {"title": e["title"], "artist": e["artist"], "album": e.get("album", ""),
                                                            "image": e.get("image", ""), "durationMs": e.get("duration", 0) * 1000, "plays": 0})
            sg["plays"] += 1
        ranked = sorted(artists.values(), key=lambda a: -a["secs"])[:8]
        return [{"name": a["name"], "minutes": round(a["secs"] / 60), "image": a["image"],
                 "songs": sorted(a["songs"].values(), key=lambda x: -x["plays"])[:3]} for a in ranked]
    week = [e for e in events if now - e["ts"] < 7 * 86400]
    return {
        "last": events[-1] if events else None,
        "rediscover": rediscover,
        "artists": top_artists(week or events),
        "artistsRange": "this week" if week else "all time",
        "librarySize": len({f'{t.get("title", "")}|{t.get("artist", "")}'.lower() for t in _library_tracks()}),
    }


def _streaks(days_with_music):
    """Current and longest run of consecutive days with at least one song."""
    if not days_with_music:
        return 0, 0
    ordered = sorted(days_with_music)
    longest = run = 1
    for a, b in zip(ordered, ordered[1:]):
        run = run + 1 if (b - a).days == 1 else 1
        longest = max(longest, run)
    today = datetime.date.today()
    day = today if today in days_with_music else today - datetime.timedelta(days=1)  # today isn't over yet
    current = 0
    while day in days_with_music:
        current += 1
        day -= datetime.timedelta(days=1)
    return current, longest


def listening_stats(days):
    events = _read_listens()
    since = time.time() - days * 86400 if days else 0
    ev = [e for e in events if e["ts"] >= since]
    counts = lambda e: e["finished"] or e["secs"] >= 30   # a "play" = finished or listened 30 s+
    primary = lambda a: names._first_artist(a) or "Unknown artist"

    artists, songs, skips = {}, {}, {}
    hours = [0.0] * 24
    for e in ev:
        a = artists.setdefault(primary(e["artist"]), {"name": primary(e["artist"]), "secs": 0, "plays": 0, "image": ""})
        a["secs"] += e["secs"]; a["plays"] += counts(e); a["image"] = e.get("image") or a["image"]
        key = (e["title"].lower(), e["artist"].lower())
        sg = songs.setdefault(key, {"title": e["title"], "artist": e["artist"], "image": "", "secs": 0, "plays": 0})
        sg["secs"] += e["secs"]; sg["plays"] += counts(e); sg["image"] = e.get("image") or sg["image"]
        if e["skipped"]:
            sk = skips.setdefault(key, {"title": e["title"], "artist": e["artist"], "image": e.get("image", ""), "skips": 0})
            sk["skips"] += 1
        hours[datetime.datetime.fromtimestamp(e["ts"]).hour] += e["secs"] / 60

    # Minutes over time: per day for short ranges, per week for a year, per month for all time.
    dates = [datetime.datetime.fromtimestamp(e["ts"]).date() for e in ev]
    today = datetime.date.today()
    if days and days <= 31:
        unit, start = "day", today - datetime.timedelta(days=days - 1)
        key_of = lambda d: d
        keys = [start + datetime.timedelta(days=i) for i in range(days)]
    elif days and days <= 366:
        unit = "week"
        key_of = lambda d: d - datetime.timedelta(days=d.weekday())
        first = key_of(today - datetime.timedelta(days=days - 1))
        keys = [first + datetime.timedelta(weeks=i) for i in range((key_of(today) - first).days // 7 + 1)]
    else:
        unit = "month"
        key_of = lambda d: d.replace(day=1)
        first = key_of(min(dates)) if dates else key_of(today)
        keys, k = [], first
        while k <= today:
            keys.append(k)
            k = (k.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    minutes = dict.fromkeys(keys, 0.0)
    for e, d in zip(ev, dates):
        k = key_of(d)
        if k in minutes:
            minutes[k] += e["secs"] / 60

    current, longest = _streaks({datetime.datetime.fromtimestamp(e["ts"]).date() for e in events if counts(e)})
    top = lambda d, key, n: sorted(d.values(), key=key, reverse=True)[:n]
    return {
        "days": days,
        "totalMinutes": round(sum(e["secs"] for e in ev) / 60),
        "plays": sum(counts(e) for e in ev),
        "artists": len(artists), "songs": len(songs),
        "streak": {"current": current, "longest": longest},
        "topArtists": [{**a, "minutes": round(a["secs"] / 60)} for a in top(artists, lambda a: a["secs"], 10)],
        "topSongs": [{**x, "minutes": round(x["secs"] / 60)} for x in top(songs, lambda x: (x["plays"], x["secs"]), 10)],
        "mostSkipped": [x for x in top(skips, lambda x: x["skips"], 5) if x["skips"] >= 2],
        "overTime": {"unit": unit, "points": [{"date": k.isoformat(), "minutes": round(v)} for k, v in minutes.items()]},
        "byHour": [round(h) for h in hours],
        "since": min((e["ts"] for e in events), default=None),
    }


WRAPPED_NAMES = {7: "Last 7 days", 30: "Last 30 days", 365: "This year", 0: "All time"}


def wrapped_playlist(days, size=50):
    """Your most played songs for a Wrapped range, saved as a playlist ("Your Top Songs · Last 30 days").
    Saving again updates the same playlist, so it stays current."""
    since = time.time() - days * 86400 if days else 0
    songs = {}
    for e in _read_listens():
        if e["ts"] < since:
            continue
        sg = songs.setdefault((e["title"].lower(), e["artist"].lower()), {
            "title": e["title"], "artist": e["artist"], "album": e.get("album", ""), "image": e.get("image", ""),
            "durationMs": (e.get("duration") or 0) * 1000, "plays": 0, "secs": 0})
        sg["plays"] += bool(e["finished"] or e["secs"] >= 30)
        sg["secs"] += e["secs"]
        sg["image"] = e.get("image") or sg["image"]
        sg["album"] = e.get("album") or sg["album"]
    top = sorted((x for x in songs.values() if x["plays"]), key=lambda x: (x["plays"], x["secs"]), reverse=True)[:size]
    if not top:
        raise ValueError("No plays in that range yet")
    name = f"Your Top Songs · {WRAPPED_NAMES.get(days, f'Last {days} days')}"
    tracks = [{k: x[k] for k in ("title", "artist", "album", "image", "durationMs")} for x in top]
    existing = next((p for p in library.playlists_api("GET", None, {}) if p["name"] == name), None)
    return library.playlists_api("POST", existing["id"] if existing else None, {"name": name, "tracks": tracks})
