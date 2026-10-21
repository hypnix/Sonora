"""The page's scripts parse (a single typo there blanks the whole player). Uses the deno that Sonora installs."""
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
try:
    import deno
    DENO = deno.find_deno_bin()
except Exception:
    DENO = None

CHECK = """for (const f of Deno.args) { try { new Function(Deno.readTextFileSync(f).replace(/^#!.*/, '')); }
  catch (e) { console.log(f + ': ' + e.message); Deno.exit(1); } }"""


@unittest.skipUnless(DENO, "deno isn't installed")
class PageScripts(unittest.TestCase):
    def test_scripts_parse(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            # the player: static/js/*.js, which the server joins into one script (/app.js)
            parts = sorted((ROOT / "static" / "js").glob("*.js"))
            self.assertGreater(len(parts), 10)
            joined = Path(tmp) / "app.js"
            joined.write_text("\n".join(p.read_text(encoding="utf-8") for p in parts), encoding="utf-8")
            files.append(str(joined))
            html = (ROOT / "static" / "mini.html").read_text(encoding="utf-8")   # the mini player keeps its script inline
            scripts = re.findall(r"<script(?![^>]*src)[^>]*>(.*?)</script>", html, re.S)
            self.assertTrue(scripts)
            mini = Path(tmp) / "mini.js"
            mini.write_text("\n;\n".join(scripts), encoding="utf-8")
            files.append(str(mini))
            files.append(str(ROOT / "static" / "connect.js"))
            files.append(str(ROOT / "streamdeck" / "com.sonora.player.sdPlugin" / "bin" / "plugin.js"))
            check = Path(tmp) / "check.js"
            check.write_text(CHECK, encoding="utf-8")
            r = subprocess.run([DENO, "run", "--quiet", f"--allow-read={tmp},{ROOT}", str(check), *files],
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_page_has_no_inline_player_code_left(self):
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"<script(?![^>]*src)[^>]*>", html), [])
        self.assertIn('<script src="/app.js">', html)


if __name__ == "__main__":
    unittest.main()
