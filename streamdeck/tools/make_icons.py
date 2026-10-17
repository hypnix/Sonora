"""Draws the plugin's icons as SVG and renders them to the PNG sizes Stream Deck uses.
Run with Python (needs Pillow and Microsoft Edge): python tools/make_icons.py"""
import pathlib, subprocess, tempfile
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "com.sonora.player.sdPlugin" / "imgs"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
CORAL = "#FF5E7E"

# glyphs drawn on a 24x24 grid (white, rounded strokes)
G = {
    "play": '<path d="M8 5.5v13l10.5-6.5z" fill="currentColor" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"/>',
    "pause": '<rect x="6.5" y="5" width="4" height="14" rx="1.2" fill="currentColor"/><rect x="13.5" y="5" width="4" height="14" rx="1.2" fill="currentColor"/>',
    "next": '<path d="M6 6v12l8.5-6z" fill="currentColor" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M18 6v12" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/>',
    "prev": '<path d="M18 6v12l-8.5-6z" fill="currentColor" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M6 6v12" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/>',
    "shuffle": '<g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 18h1.4c1.3 0 2.5-.6 3.3-1.7l6.1-8.6c.7-1.1 2-1.7 3.3-1.7H22"/><path d="m18 2 4 4-4 4"/><path d="M2 6h1.9c1.5 0 2.9.9 3.6 2.2"/><path d="M22 18h-5.9c-1.3 0-2.6-.7-3.3-1.8l-.5-.8"/><path d="m18 14 4 4-4 4"/></g>',
    "repeat": '<g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m17 2 4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="m7 22-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/></g>',
    "volume": '<g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M11 4.7a.7.7 0 0 0-1.2-.5L6.41 7.59A1.4 1.4 0 0 1 5.42 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.42a1.4 1.4 0 0 1 .99.41l3.39 3.39a.7.7 0 0 0 1.2-.5z"/><path d="M16 9a5 5 0 0 1 0 6"/><path d="M19.36 18.36a9 9 0 0 0 0-12.72"/></g>',
    "seek": '<g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2.5"/><path d="M10 2h4"/></g>',
    "viz": '<g fill="currentColor"><rect x="2.5" y="11" width="3" height="9" rx="1.2"/><rect x="7.2" y="5" width="3" height="15" rx="1.2"/><rect x="11.9" y="8.5" width="3" height="11.5" rx="1.2"/><rect x="16.6" y="3" width="3" height="17" rx="1.2"/></g>',
    "track": '<g fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></g>',
}

LOGO = ('<defs><linearGradient id="h1" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="#4F7BFF"/><stop offset=".5" stop-color="#A64DFF"/><stop offset="1" stop-color="#FF4F9A"/></linearGradient>'
        '<linearGradient id="h2" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFC157"/><stop offset=".55" stop-color="#FF5E7E"/><stop offset="1" stop-color="#B23CFF"/></linearGradient></defs>'
        '<ellipse cx="50" cy="52" rx="38" ry="11" fill="none" stroke="url(#h1)" stroke-width="4" transform="rotate(-18 50 52)" stroke-opacity=".55"/>'
        '<circle cx="50" cy="50" r="20" fill="url(#h2)"/><path d="M14.7 62.6A38 11 -18 0 0 86.6 39.4" fill="none" stroke="url(#h1)" stroke-width="4"/>')


# The Sonora gradient (same as the logo's planet and the visualizer bars): purple at the bottom, pink, gold on top
GRAD = ('<linearGradient id="sg" x1="0" y1="21" x2="0" y2="3" gradientUnits="userSpaceOnUse">'
        '<stop offset="0" stop-color="#B23CFF"/><stop offset=".55" stop-color="#FF5E7E"/><stop offset="1" stop-color="#FFC157"/></linearGradient>')


def tinted(glyph, color):
    """The glyph in one colour, or in the Sonora gradient when color is 'gradient'."""
    return G[glyph].replace("currentColor", "url(#sg)") if color == "gradient" else G[glyph].replace("currentColor", color)


def key_svg(glyph, color="gradient", badge=""):
    """A key image: glyph centred on a dark tile."""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 144 144"><defs>{GRAD}</defs><rect width="144" height="144" fill="#0B0B10"/>'
            f'<g transform="translate(36 36) scale(3)">{tinted(glyph, color)}</g>{badge}</svg>')


def dial_svg(glyph):
    """A dial icon on the touch strip, in the Sonora gradient."""
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><defs>{GRAD}</defs>{tinted(glyph, "gradient")}</svg>'


def list_svg(glyph):
    """An icon for the actions list (white on transparent, as Stream Deck's guidelines ask)."""
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" style="color:#FFFFFF">{G[glyph]}</svg>'


ONE = '<defs><linearGradient id="og" x1="0" y1="121" x2="0" y2="87" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#B23CFF"/><stop offset="1" stop-color="#FF5E7E"/></linearGradient></defs><circle cx="104" cy="104" r="17" fill="url(#og)"/><text x="104" y="111" font-family="Segoe UI, Arial" font-weight="700" font-size="21" text-anchor="middle" fill="#FFFFFF">1</text>'

FILES = {
    # key images (72 px, @2x 144 px)
    "keys/play": (key_svg("play"), 144, 72),
    "keys/pause": (key_svg("pause"), 144, 72),
    "keys/next": (key_svg("next"), 144, 72),
    "keys/prev": (key_svg("prev"), 144, 72),
    "keys/shuffle": (key_svg("shuffle"), 144, 72),
    "keys/repeat-off": (key_svg("repeat", "#6E7280"), 144, 72),
    "keys/repeat-all": (key_svg("repeat"), 144, 72),
    "keys/repeat-one": (key_svg("repeat", badge=ONE), 144, 72),
    "keys/nowplaying": (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 144 144"><rect width="144" height="144" fill="#0B0B10"/><g transform="translate(12 12) scale(1.2)">{LOGO}</g></svg>', 144, 72),
    # dial icons (shown on the touch strip, 48 px)
    "dials/volume": (dial_svg("volume"), 96, 48),
    "dials/seek": (dial_svg("seek"), 96, 48),
    "dials/track": (dial_svg("track"), 96, 48),
    "dials/viz": (dial_svg("viz"), 96, 48),
    "keys/viz": (key_svg("viz"), 144, 72),
    # actions list icons (20 px, @2x 40 px)
    **{f"actions/{g}": (list_svg(g), 40, 20) for g in ("play", "next", "prev", "shuffle", "repeat", "volume", "seek", "track", "viz")},
    "actions/nowplaying": (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">{LOGO}</svg>', 40, 20),
    # plugin + category icons
    "plugin/icon": (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" rx="24" fill="#0B0B10"/>{LOGO}</svg>', 512, 256),
    "plugin/category": (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">{LOGO}</svg>', 56, 28),
}


def render(svg_text, size, out_png):
    pathlib.Path(out_png).unlink(missing_ok=True)   # so we wait for the new image, not find the old one
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        html = pathlib.Path(tmp) / "i.html"
        html.write_text(f'<!doctype html><html><body style="margin:0;background:transparent">'
                        f'{svg_text.replace("<svg ", f"<svg width=\"{size}\" height=\"{size}\" ", 1)}</body></html>', encoding="utf-8")
        subprocess.run([EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--default-background-color=00000000",
                        f"--window-size={size},{size}", f"--user-data-dir={tmp}\\edge", f"--screenshot={out_png}", html.as_uri()],
                       capture_output=True, timeout=60)
        import time
        for _ in range(100):   # Edge can hand the work to another process and return early
            if pathlib.Path(out_png).exists() and pathlib.Path(out_png).stat().st_size:
                time.sleep(0.2)
                return
            time.sleep(0.15)
        raise RuntimeError(f"Edge didn't render {out_png}")


for name, (svg, big, small) in FILES.items():
    target = OUT / name
    target.parent.mkdir(parents=True, exist_ok=True)
    (target.parent / (target.name + ".svg")).write_text(svg, encoding="utf-8")   # keep the source too
    png2x = target.parent / f"{target.name}@2x.png"
    render(svg, big, png2x)
    Image.open(png2x).convert("RGBA").resize((small, small), Image.LANCZOS).save(target.parent / f"{target.name}.png")
    print("made", name)
