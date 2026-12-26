"""Builds "Sonora Setup.exe": Sonora.exe with everything it needs (PyInstaller), wrapped in a normal Windows
installer (Inno Setup).

    python installer/build_setup.py            -> dist/Sonora Setup.exe
    python installer/build_setup.py --test     -> dist/Sonora Test Setup.exe (installs as "Sonora Test", for trying it out)

Needs Inno Setup 6 (winget install JRSoftware.InnoSetup). The build happens in a temp folder outside this one
(it's a few hundred MB, and this folder may be synced by OneDrive): a private Python environment there gets
Sonora's packages and PyInstaller, so your own Python isn't touched."""
import argparse
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
HERE = ROOT / "installer"
WORK = pathlib.Path(tempfile.gettempdir()) / "sonora-build"


def version():
    text = (ROOT / "sonora" / "__init__.py").read_text(encoding="utf-8")
    return re.search(r'__version__ = "([\d.]+)"', text).group(1)


def find_iscc():
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")):
        exe = pathlib.Path(base) / ("Programs" if base == os.environ.get("LOCALAPPDATA") else "") / "Inno Setup 6" / "ISCC.exe"
        if exe.exists():
            return exe
    found = shutil.which("ISCC")
    if found:
        return pathlib.Path(found)
    sys.exit("Inno Setup 6 isn't installed. Get it with:  winget install JRSoftware.InnoSetup")


def run(*cmd, **kw):
    print(">", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true", help='build "Sonora Test Setup.exe", which installs under another name')
    ap.add_argument("--no-webview2", action="store_true", help="(test builds) act as if WebView2 were missing")
    args = ap.parse_args()
    v = version()
    iscc = find_iscc()

    py = WORK / "env" / "Scripts" / "python.exe"
    # (the build environment lives in the temp folder, which Windows cleans now and then: remake it if it's broken)
    if py.exists() and subprocess.run([str(py), "-m", "pip", "--version"], capture_output=True).returncode != 0:
        print("The build environment is broken (probably cleaned up with other temp files); making a new one")
        shutil.rmtree(WORK / "env", ignore_errors=True)
    if not py.exists():
        run(sys.executable, "-m", "venv", WORK / "env")
    run(py, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-U", "-r", ROOT / "requirements.txt", "pyinstaller")
    lock = WORK / "packages-in-this-build.txt"   # exactly which versions went into this build, for reference
    lock.write_text(subprocess.run([str(py), "-m", "pip", "freeze"], capture_output=True, text=True).stdout, encoding="utf-8")

    nums = (v.split(".") + ["0", "0", "0"])[:4]
    (HERE / "version_info.txt").write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({", ".join(nums)}), prodvers=({", ".join(nums)})),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'hypnix'), StringStruct('FileDescription', 'Sonora music player'),
    StringStruct('FileVersion', '{v}'), StringStruct('ProductName', 'Sonora'), StringStruct('ProductVersion', '{v}'),
    StringStruct('OriginalFilename', 'Sonora.exe')])]), VarFileInfo([VarStruct('Translation', [1033, 1200])])])
""", encoding="utf-8")
    try:
        run(py, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", WORK / "dist", "--workpath", WORK / "work",
            HERE / "sonora.spec")
    finally:
        (HERE / "version_info.txt").unlink(missing_ok=True)

    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    defines = [f"/DAppVersion={v}", f"/DDistDir={WORK / 'dist' / 'Sonora'}", f"/DOutDir={out}"] + (["/DTestBuild=1"] if args.test else []) +         (["/DForceNoWebView2=1"] if args.test and args.no_webview2 else [])
    run(iscc, "/Q", *defines, HERE / "sonora.iss")
    setup = out / ("Sonora Test Setup.exe" if args.test else "Sonora Setup.exe")
    print(f"\nBuilt {setup} ({setup.stat().st_size / 1e6:.0f} MB), version {v}")


if __name__ == "__main__":
    main()
