"""Checks that Sonora can still talk to Spotify, YouTube and LRCLIB (these change without warning).
Unlike the tests, this uses the internet. Your own data is never touched (a temp folder is used).

    python tests/live_check.py
"""
import sys
import time

from helpers import lyrics, spotify, storage, youtube   # (points Sonora's data folder at a temp folder)

storage.DATA_DIR.mkdir(parents=True, exist_ok=True)

PLAYLIST = "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"   # Spotify's public "Today's Top Hits"
results = []


def check(name, fn):
    t0 = time.time()
    try:
        detail = fn()
        results.append(True)
        print(f"  OK    {name}  ({time.time() - t0:.1f} s) {detail or ''}")
    except Exception as e:
        results.append(False)
        print(f"  FAIL  {name}: {e}")


def check_spotify():
    data = spotify.get_spotify_tracks(PLAYLIST)
    assert len(data["tracks"]) > 0, "no songs"
    full = "" if not data.get("partial") else " (only the first 100: the full list couldn't be read)"
    check.first = data["tracks"][0]
    return f"{len(data['tracks'])} songs{full}"


def youtube_match():
    t = getattr(check, "first", {"title": "Blinding Lights", "artist": "The Weeknd", "durationMs": 200000})
    check.match = youtube._rank_youtube(t["title"], t["artist"], t.get("durationMs", 0))[0]
    return f"{t['artist']} - {t['title']} -> {check.match['title']!r}"


def youtube_audio():
    vid = getattr(check, "match", {}).get("videoId") or "4NRXx6U8ABQ"
    info = youtube.audio_info(vid)
    return info["type"]


def youtube_search():
    return f"{len(youtube.youtube_search('daft punk')['tracks'])} results"


def check_lyrics():
    found = lyrics.lyrics("Blinding Lights", "The Weeknd", "After Hours", 200)
    assert found["synced"] or found["plain"], "no lyrics found"
    return "synced" if found["synced"] else "plain"


print("Sonora live check")
check("Spotify playlist", check_spotify)
check("YouTube song match", youtube_match)
check("YouTube audio (audio-only mode)", youtube_audio)
check("YouTube search", youtube_search)
check("Lyrics (LRCLIB)", check_lyrics)
print(f"{sum(results)}/{len(results)} working")
sys.exit(0 if all(results) else 1)
