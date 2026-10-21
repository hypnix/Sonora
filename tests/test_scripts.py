"""Install / Start / Uninstall Sonora.bat, run on copies pointed at fake Desktop, Start menu and data folders.
pip, making the private package copy, and the server are replaced with harmless stand-ins, so nothing is
installed, removed or started for real."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY_DIR = Path(sys.executable).parent
WIN = os.environ.get("SystemRoot", r"C:\Windows")
BASE_PATH = [os.path.join(WIN, "System32"), WIN, os.path.join(WIN, "System32", "WindowsPowerShell", "v1.0")]
FAKE_VENV = (r'echo   [test] venv with "%PY%" & mkdir "%ENV%\Scripts" 2>nul & type nul > "%ENV%\Scripts\python.exe" & '
             r'type nul > "%ENV%\Scripts\pythonw.exe" & rem')
CHECK = r'"%ENV%\Scripts\python.exe" -c "import sys" >nul 2>&1'   # the private copy's health check


@unittest.skipUnless(os.name == "nt", "Windows only")
class Scripts(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="sonora-bat-"))
        self.addCleanup(self.cleanup)
        app = self.root / "app"
        app.mkdir()
        for f in ("requirements.txt", "sonora.ico"):
            shutil.copy(ROOT / f, app / f)
        self.write_scripts()
        for d in ("desk", "local", "roaming/Microsoft/Windows/Start Menu/Programs", "home/Music", "bin"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        self.start_menu = self.root / "roaming/Microsoft/Windows/Start Menu/Programs/Sonora.lnk"
        self.venv_python = str(self.root / "local" / "Sonora-env" / "Scripts" / "python.exe")

    def write_scripts(self, copy_works=True):
        app = self.root / "app"
        for f in ("Install Sonora.bat", "Uninstall Sonora.bat", "Start Sonora.bat"):
            s = (ROOT / f).read_text()
            assert CHECK in s or f == "Uninstall Sonora.bat", f
            s = s.replace(CHECK, "ver >nul" if copy_works else "cmd /c exit 1")
            s = s.replace("[Environment]::GetFolderPath('Desktop')", "'" + str(self.root / "desk") + "'")
            s = s.replace('"%PY%" -m venv "%ENV%"', FAKE_VENV)
            s = s.replace('"%PY%" -m pip install', 'echo   [test] pip install with "%PY%" & rem')
            s = s.replace('"%PY%" -m pip uninstall', 'echo   [test] pip uninstall with "%PY%" & rem')
            s = s.replace('"%PY%" "%~dp0server.py"', 'echo   [test] would start server with "%PY%"')
            s = s.replace("& $env:PY (Join-Path (Get-Location) 'taskbar.py') --app-id $s.FullName",
                          "Write-Host ('  [test] app id on ' + $s.FullName)")
            (app / f).write_bytes(s.replace("\r\n", "\n").replace("\n", "\r\n").encode())

    def cleanup(self):
        junction = self.root / "local/Programs/Python/Python3test"
        if junction.exists():
            os.rmdir(junction)   # the link only: never the real Python folder
        shutil.rmtree(self.root, ignore_errors=True)

    def run_bat(self, bat, path, answers=b""):
        env = dict(os.environ, PATH=";".join(path), LOCALAPPDATA=str(self.root / "local"),
                   APPDATA=str(self.root / "roaming"), USERPROFILE=str(self.root / "home"))
        r = subprocess.run(["cmd", "/c", "call", str(self.root / "app" / bat)], input=answers + b"\r\n" * 3, env=env,
                           capture_output=True, timeout=120, cwd=str(self.root))
        return r.returncode, r.stdout.decode(errors="replace")

    def shortcut_target(self, lnk):
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            f"(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}').TargetPath"],
                           capture_output=True, text=True)
        return r.stdout.strip()

    def fake_winget(self, installs):
        lines = ["@echo off", "echo   [fake winget] %*"]
        lines += ([r'mkdir "%LOCALAPPDATA%\Programs\Python" 2>nul',
                   rf'mklink /J "%LOCALAPPDATA%\Programs\Python\Python3test" "{PY_DIR}" >nul'] if installs else ["exit /b 1"])
        (self.root / "bin" / "winget.cmd").write_text("\r\n".join(lines) + "\r\n")

    def test_install_makes_a_private_copy_and_shortcuts_to_it(self):
        code, out = self.run_bat("Install Sonora.bat", BASE_PATH + [str(PY_DIR)])
        self.assertEqual(code, 0, out)
        self.assertIn("[test] venv with", out)
        self.assertIn(f'[test] pip install with "{self.venv_python}"', out)   # packages go into Sonora's own copy
        self.assertEqual(out.count("[test] app id on"), 2)   # both shortcuts get Sonora's app ID
        for lnk in (self.root / "desk/Sonora.lnk", self.start_menu):
            self.assertTrue(self.shortcut_target(lnk).lower().endswith(r"sonora-env\scripts\pythonw.exe"), lnk)
        code, out = self.run_bat("Install Sonora.bat", BASE_PATH + [str(PY_DIR)])   # running it again
        self.assertEqual(code, 0, out)
        self.assertNotIn("[test] venv with", out)   # keeps the copy it already made

    def test_a_broken_private_copy_is_made_again(self):
        self.run_bat("Install Sonora.bat", BASE_PATH + [str(PY_DIR)])
        self.write_scripts(copy_works=False)   # e.g. the Python it was made from was removed
        code, out = self.run_bat("Start Sonora.bat", BASE_PATH + [str(PY_DIR)])
        self.assertEqual(code, 1)
        self.assertIn("Run Install Sonora.bat again", out)
        code, out = self.run_bat("Install Sonora.bat", BASE_PATH + [str(PY_DIR)])
        self.assertEqual(code, 0, out)
        self.assertIn("stopped working", out)
        self.assertIn("[test] venv with", out)   # made again

    def test_no_python_winget_installs_it_then_start_and_uninstall_work(self):
        self.fake_winget(installs=True)
        path = BASE_PATH + [str(self.root / "bin")]
        code, out = self.run_bat("Install Sonora.bat", path)
        self.assertEqual(code, 0, out)
        self.assertIn("[fake winget] install --exact --id Python.Python.3.13", out)
        self.assertIn("Python3test", out)
        code, out = self.run_bat("Start Sonora.bat", path)
        self.assertIn(f'would start server with "{self.venv_python}"', out)
        code, out = self.run_bat("Uninstall Sonora.bat", path, b"Y\r\nN\r\n")
        self.assertEqual(code, 0, out)
        self.assertIn("Removed Sonora's own copy of its packages", out)
        self.assertFalse((self.root / "local" / "Sonora-env").exists())
        self.assertNotIn("[test] pip uninstall", out)
        self.assertEqual(list(self.root.rglob("*.lnk")), [])

    def test_uninstall_after_an_older_install_offers_to_remove_its_packages(self):
        code, out = self.run_bat("Uninstall Sonora.bat", BASE_PATH + [str(PY_DIR)], b"Y\r\nN\r\nY\r\n")   # no private copy
        self.assertEqual(code, 0, out)
        self.assertIn("Older versions of Sonora", out)
        self.assertIn("[test] pip uninstall", out)

    def test_winget_failing_or_missing_explains_what_to_do(self):
        self.fake_winget(installs=False)
        code, out = self.run_bat("Install Sonora.bat", BASE_PATH + [str(self.root / "bin")])
        self.assertEqual(code, 1)
        self.assertIn("python.org", out)
        (self.root / "bin" / "winget.cmd").unlink()
        code, out = self.run_bat("Install Sonora.bat", BASE_PATH)
        self.assertEqual(code, 1)
        self.assertIn("can't install it automatically", out)
        code, out = self.run_bat("Start Sonora.bat", BASE_PATH)
        self.assertIn("Run Install Sonora.bat first", out)

    def test_uninstall_asks_before_deleting_data_and_downloads(self):
        self.run_bat("Install Sonora.bat", BASE_PATH + [str(PY_DIR)])
        data, music = self.root / "local/Sonora", self.root / "home/Music/Sonora/Road Trip"
        data.mkdir(parents=True)
        (data / "playlists.json").write_text("[]")
        music.mkdir(parents=True)
        (music / "a.mp3").write_text("x")
        code, out = self.run_bat("Uninstall Sonora.bat", BASE_PATH + [str(PY_DIR)], b"Y\r\nY\r\nN\r\n")
        self.assertEqual(code, 0, out)
        self.assertFalse(data.exists())               # said yes
        self.assertTrue((music / "a.mp3").exists())   # said no
        self.assertEqual(list(self.root.rglob("*.lnk")), [])


if __name__ == "__main__":
    unittest.main()
