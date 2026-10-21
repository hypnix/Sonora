"""Artist names: the first and main artist of a song (features and duets don't count as a new artist)."""
import re


# Artists whose name has a comma in it (Spotify lists several artists as "A, B", so a comma usually starts the next one)
_COMMA_NAMES = ("tyler, the creator", "earth, wind & fire", "crosby, stills, nash & young", "crosby, stills & nash",
                "emerson, lake & palmer", "peter, paul and mary", "blood, sweat & tears")


def _first_artist(artist):
    """'Kendrick Lamar, SZA' -> 'Kendrick Lamar', but 'Tyler, The Creator, Kali Uchis' -> 'Tyler, The Creator'."""
    artist = (artist or "").strip()
    low = artist.lower()
    for name in _COMMA_NAMES:
        if low.startswith(name) and low[len(name):len(name) + 1] in ("", ",", " "):
            return artist[:len(name)]
    return artist.split(",")[0].strip()


# Names that contain a word Sonora would otherwise read as "featuring" ("Lil Nas X x Billy Ray Cyrus")
_WHOLE_NAMES = ("lil nas x",)


def _main_artist(name):
    """'Juice WRLD ft. Halsey' / 'Juice WRLD & The Weeknd' / 'Juice WRLD x Marshmello' -> 'juice wrld' (so features
    don't count as a new artist). An "x" only joins two artists when a name follows it, so 'Lil Nas X' stays whole."""
    first = _first_artist(name)
    low = first.lower()
    if low in _COMMA_NAMES:
        return low
    for whole in _WHOLE_NAMES:
        if low == whole or low.startswith(whole + " "):
            return whole
    return re.split(r"\s*(?:&|\bft\.?|\bfeat\.?|\bfeaturing\b|\bwith\b)\s*|\s+x\s+(?=\w)", first, maxsplit=1,
                    flags=re.I)[0].strip().lower()
