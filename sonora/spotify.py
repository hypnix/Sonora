"""Spotify: reading public playlists and albums from Spotify's web pages (no account needed), keeping
saved copies so they open instantly, and the playlist links from your profile."""
import json
import re
import threading
import time
import urllib.parse
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import net, storage


PAGE_SIZE = 1000  # Spotify happily returns 1000 playlist songs per request


# ---------- Spotify ----------

def parse_spotify_url(url):
    m = re.search(r"(playlist|album|track)[/:]([A-Za-z0-9]{22})", url)
    if not m:
        raise ValueError("That doesn't look like a Spotify playlist/album link.")
    return m.group(1), m.group(2)


GRAPHQL_URL = "https://api-partner.spotify.com/pathfinder/v2/query"
FALLBACK_PLAYLIST_HASH = "8964e8eafb21aa992a7d951d256d83285c04be2105d209262901de70cb97584a"
_playlist_hash = None


def _image(sources):
    sources = [s for s in (sources or []) if s.get("url")]
    if not sources:
        return ""
    # Prefer ~300px images: big enough for the now-playing card, small enough to load fast.
    return min(sources, key=lambda s: abs((s.get("width") or s.get("maxWidth") or 300) - 300))["url"]


def _get_playlist_hash():
    """The web player's persisted-query hash changes occasionally, so read it from its JS bundle."""
    global _playlist_hash
    if _playlist_hash:
        return _playlist_hash
    try:
        html = net.fetch("https://open.spotify.com/")
        for js in set(re.findall(r"https://open\.spotifycdn\.com/cdn/build/web-player/[\w.\-/]+\.js", html)):
            m = re.search(r'"fetchPlaylist","query","([0-9a-f]{64})"', net.fetch(js))
            if m:
                _playlist_hash = m.group(1)
                return _playlist_hash
    except Exception:
        pass
    return FALLBACK_PLAYLIST_HASH


def _graphql_playlist_page(token, sid, offset, limit=100):
    body = json.dumps({
        "operationName": "fetchPlaylist",
        "variables": {"uri": f"spotify:playlist:{sid}", "offset": offset, "limit": limit,
                      "enableWatchFeedEntrypoint": False},
        "extensions": {"persistedQuery": {"version": 1, "sha256Hash": _get_playlist_hash()}},
    }).encode()
    req = urllib.request.Request(GRAPHQL_URL, data=body, headers={
        **net.HEADERS, "Authorization": "Bearer " + token,
        "Content-Type": "application/json;charset=UTF-8", "App-Platform": "WebPlayer",
    })
    with urllib.request.urlopen(req, timeout=20) as r:
        content = json.loads(r.read())["data"]["playlistV2"]["content"]
    tracks = []
    for item in content["items"]:
        added = (item.get("addedAt") or {}).get("isoString", "")
        t = (item.get("itemV2") or {}).get("data") or {}
        if t.get("__typename") != "Track" or not t.get("name"):
            continue  # skip podcast episodes, local files, removed songs
        tracks.append({
            "title": t["name"],
            "artist": ", ".join(a["profile"]["name"] for a in t.get("artists", {}).get("items", [])),
            "durationMs": (t.get("trackDuration") or {}).get("totalMilliseconds", 0),
            "album": (t.get("albumOfTrack") or {}).get("name", ""),
            "image": _image(((t.get("albumOfTrack") or {}).get("coverArt") or {}).get("sources")),
            "id": t.get("uri", ""),
            "addedAt": added,   # when it was added to the playlist on Spotify
        })
    return tracks, content.get("totalCount", 0), len(content["items"])


SPOTIFY_CHANGED = ("Spotify changed how its playlist pages work, so Sonora can't read them right now. "
                   "Your saved copies still play; a Sonora update will fix it.")


def _spotify_page(kind, sid):
    """The data Spotify's embed page carries: (page state, entity). Turns Spotify's errors and page changes into
    messages that say what happened, instead of a confusing "KeyError: 'props'"."""
    try:
        html = net.fetch(f"https://open.spotify.com/embed/{kind}/{sid}")
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):
            raise ValueError("Spotify couldn't find that playlist. Check the link, and that the playlist is public.") from None
        raise ValueError(f"Spotify isn't answering right now (error {e.code}). Try again in a moment.") from None
    except OSError:
        raise ValueError(net.OFFLINE.format("Spotify")) from None
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html, re.S)
    if not m:
        raise ValueError(SPOTIFY_CHANGED)
    try:
        state = json.loads(m.group(1))["props"]["pageProps"]["state"]
        entity = state["data"]["entity"]
    except (ValueError, KeyError, TypeError):
        if '"status":404' in m.group(1) or "not found" in m.group(1).lower():
            raise ValueError("Spotify couldn't find that playlist. Check the link, and that the playlist is public.") from None
        raise ValueError(SPOTIFY_CHANGED) from None
    if not isinstance(entity, dict):
        raise ValueError(SPOTIFY_CHANGED)
    return state, entity


def get_spotify_tracks(url):
    kind, sid = parse_spotify_url(url)
    state, entity = _spotify_page(kind, sid)
    token = (state.get("settings") or {}).get("session", {}).get("accessToken")
    cover = _image((entity.get("coverArt") or {}).get("sources")) or _image(
        (entity.get("visualIdentity") or {}).get("image"))
    name = entity.get("name") or entity.get("title") or "Playlist"
    result = {"name": name, "image": cover, "owner": entity.get("subtitle", ""), "url": url, "partial": False}

    def page(offset):   # one dropped request shouldn't cost the whole list: try each page up to 3 times
        for attempt in range(3):
            try:
                return _graphql_playlist_page(token, sid, offset, PAGE_SIZE)
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)

    # Playlists: page through the full list (the embed page alone stops at 100 songs).
    if kind == "playlist" and token:
        try:
            tracks, total, raw = page(0)
            # Fetch the remaining pages in parallel so huge (10k-song) playlists load in seconds.
            offsets = range(raw, total, PAGE_SIZE) if raw else []
            with ThreadPoolExecutor(max_workers=5) as pool:
                for more, _, _ in pool.map(page, offsets):
                    tracks += more
            if tracks or not total:
                return {**result, "tracks": tracks}
        except Exception as e:
            print("Full playlist fetch failed, falling back to first 100 songs:", e)

    items = entity.get("trackList") or [] if kind == "playlist" else entity.get("trackList") or [{
        "title": entity.get("name"),
        "subtitle": ", ".join(a["name"] for a in entity.get("artists", [])),
        "duration": entity.get("duration"),
        "uri": entity.get("uri"),
    }]
    tracks = [{
        "title": t.get("title", ""),
        "artist": t.get("subtitle", ""),
        "durationMs": t.get("duration") or 0,
        "album": name if kind == "album" else "",
        "image": cover if kind != "playlist" else "",
        "id": t.get("uri", ""),
    } for t in items if t.get("title")]
    # A playlist read this way has no covers, albums or dates, and stops at 100 songs: never saved over a full copy.
    return {**result, "tracks": tracks, "partial": kind == "playlist"}


RECHECK_AFTER = 10 * 60   # don't re-download a playlist from Spotify more than once every 10 minutes
_checks = {}              # cache path -> {"event": Event, "result": changes or None}
_checks_lock = threading.Lock()
_refreshing = threading.Semaphore(4)   # at most 4 background checks at once ("Smart shuffle everything" opens every playlist)


def _diff(old, new):
    old_ids = {t.get("id") or (t["title"], t["artist"]) for t in old.get("tracks", [])}
    new_ids = {t.get("id") or (t["title"], t["artist"]) for t in new.get("tracks", [])}
    added = [t for t in new.get("tracks", []) if (t.get("id") or (t["title"], t["artist"])) not in old_ids]
    return {"changed": bool(added) or old_ids != new_ids, "added": added,
            "removed": len(old_ids - new_ids), "count": len(new.get("tracks", [])), "name": new.get("name", "")}


def _update_profile_count(url, data):
    """Keep the sidebar's song count for this playlist in step with Spotify."""
    _, sid = parse_spotify_url(url)
    with storage._profile_lock:
        profile = storage._read_json(storage.PROFILE_FILE, None)
        if not profile:
            return
        for pl in profile.get("playlists", []):
            if sid in pl.get("url", ""):
                pl["count"] = len(data.get("tracks", []))
                pl["image"] = data.get("image") or pl.get("image", "")
                storage._write_json(storage.PROFILE_FILE, profile)
                return


def get_spotify_tracks_cached(url):
    """Serve a saved copy instantly when we have one. If it hasn't been checked in the last
    10 minutes, re-download it from Spotify in the background; the page can then ask
    /api/playlist/changes for what changed (no extra requests to Spotify)."""
    kind, sid = parse_spotify_url(url)
    path = storage.PLAYLIST_CACHE / f"{kind}-{sid}.json"
    cached = storage._read_json(path, None)

    def fetch():
        data = get_spotify_tracks(url)
        data["checked"] = time.time()
        if not data.get("partial"):
            storage.PLAYLIST_CACHE.mkdir(exist_ok=True)
            storage._write_json(path, data)
            _update_profile_count(url, data)
        return data

    if cached and kind == "playlist" and cached.get("tracks") and "addedAt" not in cached["tracks"][0]:
        try:             # saved before "date added" was recorded: fetch a fresh copy
            fresh = fetch()
            return {**(cached if fresh.get("partial") else fresh), "refreshing": False}
        except Exception:   # (or keep using this one if Spotify can't be reached)
            return {**cached, "refreshing": False}
    if cached is None:   # first time: nothing saved yet, so fetch now
        return {**fetch(), "refreshing": False}
    if time.time() - cached.get("checked", 0) < RECHECK_AFTER:
        return {**cached, "refreshing": False}

    with _checks_lock:
        check = _checks.get(path)
        if not check or check["event"].is_set():
            check = _checks[path] = {"event": threading.Event(), "result": None}

            def background():
                try:
                    with _refreshing:
                        fresh = fetch()
                    # a partial copy can't tell what changed: don't report its missing songs as removed
                    check["result"] = {"changed": False} if fresh.get("partial") else _diff(cached, fresh)
                except Exception as e:
                    print("Background playlist refresh failed:", e)
                    check["result"] = {"changed": False, "error": str(e)}
                finally:
                    check["event"].set()

            threading.Thread(target=background, daemon=True).start()
    return {**cached, "refreshing": True}


def playlist_changes(url, wait=30):
    """Wait (up to `wait` s) for a background check started by get_spotify_tracks_cached and
    report what changed compared with the copy the page was given."""
    kind, sid = parse_spotify_url(url)
    check = _checks.get(storage.PLAYLIST_CACHE / f"{kind}-{sid}.json")
    if not check:
        return {"changed": False}
    check["event"].wait(wait)
    return check["result"] or {"changed": False, "pending": True}


def _quiet(fn):
    try:
        fn()
    except Exception as e:
        print("Background playlist refresh failed:", e)


# ---------- Pins, and your own songs on top of Spotify playlists ----------
# We can't change a playlist on Spotify itself (that needs a Spotify login), so songs you add to one
# here are kept in library.json and appended every time the playlist loads. Spotify changes still
# come through as before; your added songs just ride along at the end.

def _spotify_key(url):
    kind, sid = parse_spotify_url(url)
    return f"{kind}-{sid}"


# ---------- Spotify profile ----------
# Spotify no longer lets apps list someone's playlists, so the page sends us the playlist links
# (collected from the profile page in the user's own browser) and we fill in covers and song counts.

def playlist_meta(url):
    kind, sid = parse_spotify_url(url)
    state, entity = _spotify_page(kind, sid)
    count = len(entity.get("trackList") or [])
    token = (state.get("settings") or {}).get("session", {}).get("accessToken")
    if kind == "playlist" and token and count >= 100:
        try:
            count = _graphql_playlist_page(token, sid, 0, 1)[1]
        except Exception:
            pass
    return {"url": f"https://open.spotify.com/{kind}/{sid}", "name": entity.get("name") or "Playlist",
            "image": _image((entity.get("coverArt") or {}).get("sources")), "count": count,
            "owner": entity.get("subtitle", "")}


def save_profile(body):
    with storage._profile_lock:
        return _save_profile(body)


def _save_profile(body):
    old = storage._read_json(storage.PROFILE_FILE, {})
    hidden = set(old.get("hidden", []))
    if body.get("hide"):  # hide one playlist from the list (and from future syncs)
        url = body["hide"]
        hidden.add(url)
        old["playlists"] = [p for p in old.get("playlists", []) if p["url"] != url]
        old["hidden"] = sorted(hidden)
        storage._write_json(storage.PROFILE_FILE, old)
        return old
    pasted = bool(body.get("pasted"))
    links = []
    for item in body.get("playlists", []):
        url = item.get("url") if isinstance(item, dict) else item
        try:
            kind, sid = parse_spotify_url(url or "")
        except ValueError:
            continue
        full = f"https://open.spotify.com/{kind}/{sid}"
        if pasted:
            hidden.discard(full)  # pasting a link on purpose brings a hidden playlist back
        if kind != "track" and full not in hidden and sid not in {l[1] for l in links}:
            links.append((kind, sid, item.get("name", "") if isinstance(item, dict) else ""))
    if not links:
        raise ValueError("No Spotify playlist links found")

    known = {p.get("url"): p for p in old.get("playlists", [])}

    def meta(link):
        kind, sid, name = link
        url = f"https://open.spotify.com/{kind}/{sid}"
        if pasted and (known.get(url) or {}).get("count"):   # adding a link: only the new ones need looking up
            return known[url]
        try:
            return playlist_meta(url)
        except Exception:   # Spotify didn't answer: keep what's already known about it
            return known.get(url) or {"url": url, "name": name or "Playlist", "image": "", "count": 0}

    with ThreadPoolExecutor(max_workers=6) as pool:
        playlists = list(pool.map(meta, links))
    # Spotify shows its own generated playlists (e.g. "Top Song Lyrics") on profiles; only keep yours.
    # Links you paste on purpose are always kept.
    if not pasted:
        playlists = [p for p in playlists if p.get("owner") != "Spotify"]
    profile = {"user": body.get("user") or old.get("user", ""),
               "playlists": playlists, "hidden": sorted(hidden), "synced": time.time()}
    storage._write_json(storage.PROFILE_FILE, profile)
    return profile
