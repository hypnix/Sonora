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
            for page in ("index.html", "mini.html"):
                html = (ROOT / "static" / page).read_text(encoding="utf-8")
                scripts = re.findall(r"<script(?![^>]*src)[^>]*>(.*?)</script>", html, re.S)
                self.assertTrue(scripts, page)
                f = Path(tmp) / (page + ".js")
                f.write_text("\n;\n".join(scripts), encoding="utf-8")
                files.append(str(f))
            files.append(str(ROOT / "static" / "connect.js"))
            files.append(str(ROOT / "streamdeck" / "com.sonora.player.sdPlugin" / "bin" / "plugin.js"))
            check = Path(tmp) / "check.js"
            check.write_text(CHECK, encoding="utf-8")
            r = subprocess.run([DENO, "run", "--quiet", f"--allow-read={tmp},{ROOT}", str(check), *files],
                               capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
