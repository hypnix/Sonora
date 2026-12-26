"""The installed version's yt-dlp updater (sonora/updates.py), with PyPI replaced by fake downloads."""
import datetime
import hashlib
import io
import json
import sys
import types
import zipfile
from unittest import mock

from helpers import SonoraTest, updates


def wheel(files, metadata=""):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
        z.writestr("pkg-1.0.dist-info/METADATA", metadata)
    return buf.getvalue()


def days_ago(n):
    return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=n)).strftime("%Y-%m-%dT%H:%M:%S.000000Z")


def listing(data, name="x-1.0-py3-none-any.whl", sha=None, age=5, yanked=False):
    return [{"packagetype": "bdist_wheel", "filename": name, "url": "https://files.example/" + name,
             "digests": {"sha256": sha or hashlib.sha256(data).hexdigest()}, "upload_time_iso_8601": days_ago(age),
             "yanked": yanked}]


class FakePyPI:
    """Answers updates._pypi and the wheel downloads from in-memory data. `releases`: extra yt-dlp versions as
    {version: (wheel bytes, age in days, yanked)}."""
    def __init__(self, ytdlp, ejs=None, ytdlp_sha=None, latest="2030.1.2", age=5, releases=None):
        name = f"yt_dlp-{latest}-py3-none-any.whl"
        self.files = {"https://files.example/" + name: ytdlp}
        rel = {latest: listing(ytdlp, name, ytdlp_sha, age)}
        for v, (data, a, yanked) in (releases or {}).items():
            n = f"yt_dlp-{v}-py3-none-any.whl"
            self.files["https://files.example/" + n] = data
            rel[v] = listing(data, n, None, a, yanked)
        self.meta = {"yt-dlp": {"info": {"version": latest}, "releases": rel}}
        if ejs is not None:
            self.files["https://files.example/yt_dlp_ejs-0.9.0-py3-none-any.whl"] = ejs
            self.meta["yt-dlp-ejs"] = {"releases": {"0.9.0": listing(ejs, "yt_dlp_ejs-0.9.0-py3-none-any.whl")}}
        for m in self.meta.values():
            for f in m.get("urls", []) + [f for r in m.get("releases", {}).values() for f in r]:
                f["url"] = "https://files.example/" + f["filename"]

    def urlopen(self, url, timeout=None):
        if url.startswith("https://pypi.org/pypi/"):
            body = json.dumps(self.meta[url.split("/")[4]]).encode()
        else:
            body = self.files[url]
        return mock.MagicMock(__enter__=lambda s: mock.MagicMock(read=lambda: body), __exit__=lambda *a: False)


class Updater(SonoraTest):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(updates, "FROZEN", True),
                  mock.patch.object(updates, "import_ytdlp", return_value=types.SimpleNamespace(
                      version=types.SimpleNamespace(__version__="2026.01.01"))),
                  mock.patch.object(updates, "BUNDLED", self.dir / "bundled")):
            p.start()
            self.addCleanup(p.stop)
        self.saved_path = list(sys.path)
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), self.saved_path))

    def run_update(self, pypi):
        with mock.patch.object(updates.urllib.request, "urlopen", side_effect=pypi.urlopen):
            return updates.update_ytdlp()

    def test_a_brand_new_release_waits_two_days_and_an_older_one_is_used_meanwhile(self):
        new, older = wheel({"yt_dlp/__init__.py": "new"}), wheel({"yt_dlp/__init__.py": "older"})
        pypi = FakePyPI(new, latest="2030.1.3", age=0.5, releases={"2030.1.2": (older, 4, False)})
        self.assertEqual(self.run_update(pypi), "2030.1.2")
        self.assertEqual((self.dir / "tools" / "yt-dlp-2030.1.2" / "yt_dlp" / "__init__.py").read_text(), "older")

    def test_pulled_releases_are_skipped(self):
        good, bad = wheel({"yt_dlp/__init__.py": "good"}), wheel({"yt_dlp/__init__.py": "bad"})
        pypi = FakePyPI(bad, latest="2030.1.3", releases={"2030.1.2": (good, 6, False)})
        pypi.meta["yt-dlp"]["releases"]["2030.1.3"][0]["yanked"] = True
        self.assertEqual(self.run_update(pypi), "2030.1.2")

    def test_nothing_settled_yet_means_no_update(self):
        self.assertIsNone(self.run_update(FakePyPI(wheel({"yt_dlp/__init__.py": ""}), age=1)))

    def test_downloads_a_newer_release_with_the_ejs_it_asks_for(self):
        main = wheel({"yt_dlp/__init__.py": "x = 1"}, "Requires-Dist: yt-dlp-ejs==0.9.0; extra == \"default\"\n")
        ejs = wheel({"yt_dlp_ejs/__init__.py": "y = 2"})
        self.assertEqual(self.run_update(FakePyPI(main, ejs)), "2030.1.2")
        folder = self.dir / "tools" / "yt-dlp-2030.1.2"
        self.assertEqual((self.dir / "tools" / "current").read_text(), "yt-dlp-2030.1.2")
        self.assertTrue((folder / "yt_dlp" / "__init__.py").exists())
        self.assertTrue((folder / "yt_dlp_ejs" / "__init__.py").exists())

    def test_nothing_to_do_when_already_newest(self):
        main = wheel({"yt_dlp/__init__.py": ""})
        self.assertIsNone(self.run_update(FakePyPI(main, latest="2026.1.1")))
        self.assertFalse((self.dir / "tools").exists())

    def test_download_that_doesnt_match_the_checksum_is_refused(self):
        main = wheel({"yt_dlp/__init__.py": "x = 1"})
        with self.assertRaises(ValueError):
            self.run_update(FakePyPI(main, ytdlp_sha="0" * 64))
        self.assertFalse((self.dir / "tools" / "current").exists())

    def test_download_cant_write_outside_its_folder(self):
        main = wheel({"yt_dlp/__init__.py": "", "yt_dlp/../../evil.py": "boom"})
        with self.assertRaises(ValueError):
            self.run_update(FakePyPI(main))
        self.assertFalse((self.dir / "evil.py").exists())
        self.assertFalse((self.dir / "tools" / "current").exists())

    def test_start_uses_the_downloaded_copy_and_cleans_old_ones(self):
        tools = self.dir / "tools"
        for v in ("2030.1.1", "2030.1.2"):
            (tools / f"yt-dlp-{v}" / "yt_dlp").mkdir(parents=True)
            (tools / f"yt-dlp-{v}" / "yt_dlp" / "__init__.py").write_text("")
        (tools / "current").write_text("yt-dlp-2030.1.2")
        updates.use_newest_ytdlp()
        self.assertEqual(sys.path[0], str(tools / "yt-dlp-2030.1.2"))
        self.assertFalse((tools / "yt-dlp-2030.1.1").exists())

    def test_a_newer_sonora_isnt_held_back_by_an_older_download(self):
        for folder, v in ((self.dir / "bundled", "2030.2.1"), (self.dir / "tools" / "yt-dlp-2030.1.2", "2030.1.2")):
            (folder / "yt_dlp").mkdir(parents=True)
            (folder / "yt_dlp" / "__init__.py").write_text("")
            (folder / "yt_dlp" / "version.py").write_text(f"__version__ = '{v}'")
        (self.dir / "tools" / "current").write_text("yt-dlp-2030.1.2")
        updates.use_newest_ytdlp()
        self.assertEqual(sys.path[0], str(self.dir / "bundled"))

    def test_without_a_download_the_bundled_copy_is_used(self):
        (self.dir / "bundled" / "yt_dlp").mkdir(parents=True)
        (self.dir / "bundled" / "yt_dlp" / "__init__.py").write_text("")
        updates.use_newest_ytdlp()
        self.assertEqual(sys.path[0], str(self.dir / "bundled"))

    def test_source_version_never_downloads(self):
        with mock.patch.object(updates, "FROZEN", False):
            self.assertIsNone(updates.update_ytdlp())
            updates.use_newest_ytdlp()
        self.assertEqual(sys.path, self.saved_path)
