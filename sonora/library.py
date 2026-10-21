"""Your saved playlists, pins, and songs you added to Spotify playlists here."""
import datetime
import json
import os
import time

from . import names, spotify, storage


# ---------- Saved playlists ----------


def _clean_tracks(tracks):
    keep = ("title", "artist", "album", "image", "durationMs", "id", "video", "addedAt")
    return [{k: t[k] for k in keep if t.get(k)} for t in tracks if isinstance(t, dict) and t.get("title")]


def _summary(p):
    images = []
    for t in p["tracks"]:
        if t.get("image") and t["image"] not in images:
            images.append(t["image"])
        if len(images) == 4:
            break
    return {"id": p["id"], "name": p["name"], "count": len(p["tracks"]), "images": images,
            "durationMs": sum(t.get("durationMs", 0) for t in p["tracks"]), "updated": p["updated"]}


def playlists_api(method, pid, body):
    with storage._playlists_lock:
        items = storage._read_json(storage.PLAYLISTS_FILE, [])
        found = next((p for p in items if p["id"] == pid), None) if pid else None
        if pid and not found:
            raise ValueError("Playlist not found")
        if method == "GET":
            return found if found else [_summary(p) for p in items]
        if method == "DELETE":
            items.remove(found)
            storage._write_json(storage.PLAYLISTS_FILE, items)
            return {"ok": True}
        # POST: create (no id) or update (rename / replace tracks / append tracks)
        if not found:
            found = {"id": os.urandom(6).hex(), "name": "My playlist", "tracks": [], "created": time.time()}
            items.append(found)
        if (body.get("name") or "").strip():
            found["name"] = body["name"].strip()[:100]
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if "tracks" in body:
            found["tracks"] = [{"addedAt": now, **t} for t in _clean_tracks(body["tracks"])]
        if body.get("append"):   # "date added" for a saved playlist = when you added it here
            found["tracks"] += [{**t, "addedAt": now} for t in _clean_tracks(body["append"])]
        found["updated"] = time.time()
        items.sort(key=lambda p: -p["updated"])
        storage._write_json(storage.PLAYLISTS_FILE, items)
        return _summary(found)


def _song_key(t):
    return ((t.get("title") or "").lower().strip(), names._main_artist(t.get("artist") or ""))


def with_extras(url, pl):
    extras = storage._read_json(storage.LIBRARY_FILE, {}).get("extras", {}).get(spotify._spotify_key(url))
    if not extras:
        return pl
    have = {_song_key(t) for t in pl["tracks"]}
    mine = [{**t, "extra": True} for t in extras if _song_key(t) not in have]   # now on Spotify too: don't double up
    return {**pl, "tracks": pl["tracks"] + mine, "extras": len(mine)}


def library_api(body=None):
    with storage._playlists_lock:
        lib = storage._read_json(storage.LIBRARY_FILE, {})
        lib.setdefault("pins", []); lib.setdefault("extras", {}); lib.setdefault("recent", [])
        if not lib["recent"] and "recent" not in (body or {}):   # first time: take the browser version's recent links
            try:
                lib["recent"] = [r for r in json.loads(storage._read_json(storage.SETTINGS_FILE, {}).get("library", "[]")) if isinstance(r, dict) and r.get("url")][:30]
            except ValueError:
                pass
        if body is None:
            return {"pins": lib["pins"], "extras": {k: len(v) for k, v in lib["extras"].items()}, "recent": lib["recent"]}
        if isinstance(body.get("recent"), list):   # "Recent links" (kept here so the browser and the app share them)
            lib["recent"] = [{k: str(r.get(k) or "")[:500] for k in ("url", "name", "image", "owner")} | {"count": int(r.get("count") or 0)}
                             for r in body["recent"][:30] if isinstance(r, dict) and r.get("url")]
        if "pin" in body:
            key = str(body["pin"])[:300]
            lib["pins"] = [k for k in lib["pins"] if k != key] + ([key] if body.get("on") else [])
        if body.get("playlist"):   # a Spotify playlist link
            key = spotify._spotify_key(body["playlist"])
            now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            cur = lib["extras"].get(key, [])
            if "tracks" in body:   # edited: the full list of your added songs
                cur = [{"addedAt": now, **t} for t in _clean_tracks(body["tracks"])]
            if body.get("append"):
                cur += [{**t, "addedAt": now} for t in _clean_tracks(body["append"])]
            if cur:
                lib["extras"][key] = cur
            else:
                lib["extras"].pop(key, None)
        storage._write_json(storage.LIBRARY_FILE, lib)
        return {"pins": lib["pins"], "extras": {k: len(v) for k, v in lib["extras"].items()}, "recent": lib["recent"]}
