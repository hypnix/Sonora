"""Time-synced lyrics from LRCLIB (lrclib.net, a free, open lyrics database; no account)."""
import json
import re
import threading
import time
import urllib.parse
import urllib.error
import urllib.request

from . import names, storage


_lyrics_lock = threading.Lock()
_lyrics_cache = None


def _lrclib(path, params):
    url = "https://lrclib.net/api/" + path + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "Sonora/1.0 (personal music player)", "Accept": "application/json"})
    for attempt in range(3):   # LRCLIB sometimes answers "busy" (503) and is fine a moment later
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code < 500 or attempt == 2:
                raise
        except urllib.error.URLError:
            if attempt == 2:
                raise
        time.sleep(0.7 * (attempt + 1))


def lyrics(title, artist, album="", duration=0):
    global _lyrics_cache
    key = f"{names._main_artist(artist)} - {title}".lower().strip()
    with _lyrics_lock:
        if _lyrics_cache is None:
            _lyrics_cache = storage._read_json(storage.LYRICS_FILE, {})
        hit = _lyrics_cache.get(key)
    if hit and (hit.get("synced") or hit.get("plain") or hit.get("instrumental") or time.time() - hit.get("at", 0) < 3 * 86400):
        return hit   # (not found: ask again after 3 days, in case someone has added it)

    clean = re.sub(r"\s*[-(\[][^-()\[\]]*(remaster|version|mono|stereo|feat\.?|ft\.?|with )[^)\]]*[)\]]?", "", title, flags=re.I).strip() or title
    first = names._first_artist(artist)
    found = None
    if duration:   # exact lookup: title, artist, album and length (within a couple of seconds)
        try:
            found = _lrclib("get", {"track_name": clean, "artist_name": first, "album_name": album or "", "duration": round(duration)})
        except (OSError, ValueError):
            found = None   # a hiccup: the search below usually finds it anyway
    if not found or not (found.get("syncedLyrics") or found.get("plainLyrics") or found.get("instrumental")):
        results = _lrclib("search", {"track_name": clean, "artist_name": first}) or []
        def score(r):   # prefer properly synced lyrics, then the closest length
            ok = len(re.findall(r"\[\d+:\d\d", r.get("syncedLyrics") or "")) >= 3
            return (not ok, abs((r.get("duration") or 0) - duration) if duration else 0)
        results = [r for r in results if r.get("syncedLyrics") or r.get("plainLyrics") or r.get("instrumental")]
        if duration:
            results = [r for r in results if abs((r.get("duration") or 0) - duration) <= 8] or results
        found = min(results, key=score) if results else None
    synced = (found or {}).get("syncedLyrics") or ""
    if len(re.findall(r"\[\d+:\d\d(?:[.:]\d+)?\]", synced)) < 3:   # some entries have placeholder times: not really synced
        synced = ""
    out = {"synced": synced, "plain": (found or {}).get("plainLyrics") or "",
           "instrumental": bool((found or {}).get("instrumental")), "at": time.time()}
    with _lyrics_lock:
        _lyrics_cache[key] = out
        if len(_lyrics_cache) > 3000:
            for k in list(_lyrics_cache)[:500]:
                del _lyrics_cache[k]
        storage._write_json(storage.LYRICS_FILE, _lyrics_cache)
    return out
