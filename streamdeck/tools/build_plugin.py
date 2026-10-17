"""Builds Sonora.streamDeckPlugin: the one-file installer (double-click it and Stream Deck installs the plugin).
It's the com.sonora.player.sdPlugin folder zipped up. Run it after changing the plugin:

    python tools/build_plugin.py
"""
import pathlib
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "com.sonora.player.sdPlugin"
OUT = ROOT / "Sonora.streamDeckPlugin"

with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    for f in sorted(SRC.rglob("*")):
        if f.is_file() and "logs" not in f.relative_to(SRC).parts:
            z.write(f, f.relative_to(ROOT).as_posix())
print(f"Built {OUT.name} ({OUT.stat().st_size // 1024} KB)")
