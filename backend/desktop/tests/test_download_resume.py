"""Interrupted downloads continue with a range request, and cleanup only removes what the app created."""
import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings

from desktop import config_store, downloads, jobs, ollama, resume, updater

from .helpers import Server

_TMP = tempfile.mkdtemp(prefix="fxl-resume-")
DATA = bytes(range(256)) * 4000


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def ranged(data, drop_after=None, honour=True, seen=None):
    """Serve ``data``; the first request can be cut off after ``drop_after`` bytes."""
    calls = {"n": 0}

    def handler(h):
        calls["n"] += 1
        asked = h.headers.get("Range")
        if seen is not None:
            seen.append(asked)
        start = int(asked[6:-1]) if asked and honour else 0
        body = data[start:]
        h.send_response(206 if start else 200)
        h.send_header("Content-Length", str(len(body)))
        if start:
            h.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        h.end_headers()
        h.wfile.write(body[:drop_after] if drop_after and calls["n"] == 1 else body)

    return handler


def _open(request, timeout):
    import urllib.request

    return urllib.request.urlopen(request, timeout=timeout)


class OllamaDownloadTests(TestCase):
    """The Ollama app download and its models are kept when a download stops part way."""

    def test_the_app_download_continues_where_it_stopped(self):
        seen = []
        srv = Server({"/app": (200, ranged(DATA, drop_after=1000, seen=seen))})
        self.addCleanup(srv.close)
        dest = Path(_TMP) / "Ollama.zip"
        with override_settings(DATA_DIR=Path(_TMP)), mock.patch.object(ollama, "_check_url"):
            job = jobs.Job(id="t", kind="ollama")
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                ollama.download(srv.url + "/app", dest, job, "Downloading")
            self.assertFalse(dest.exists())
            ollama.download(srv.url + "/app", dest, job, "Downloading")
        self.assertEqual(dest.read_bytes(), DATA)
        self.assertEqual(seen, [None, "bytes=1000-"])

    def test_the_server_the_app_starts_keeps_unfinished_models(self):
        with mock.patch.object(ollama, "running", return_value=False), \
                mock.patch.object(ollama, "find_binary", return_value="/usr/bin/ollama"), \
                mock.patch.object(ollama.subprocess, "Popen") as popen:
            popen.return_value.poll.return_value = 1
            ollama.start_server(wait=0.1)
        self.assertEqual(popen.call_args.kwargs["env"]["OLLAMA_NOPRUNE"], "1")


class FetchTests(TestCase):
    def setUp(self):
        self.part = Path(_TMP) / "file.part"
        self.part.unlink(missing_ok=True)

    def serve(self, **kwargs):
        srv = Server({"/f": (200, ranged(DATA, **kwargs))})
        self.addCleanup(srv.close)
        return srv.url + "/f"

    def test_an_interrupted_download_continues_and_the_whole_file_is_hashed(self):
        seen = []
        url = self.serve(drop_after=1000, seen=seen)
        with self.assertRaises(resume.Interrupted):
            resume.fetch(_open, url, self.part, len(DATA))
        self.assertEqual(self.part.stat().st_size, 1000)
        digest, size = resume.fetch(_open, url, self.part, len(DATA))
        self.assertEqual((digest, size), (hashlib.sha256(DATA).hexdigest(), len(DATA)))
        self.assertEqual(seen, [None, "bytes=1000-"])

    def test_a_server_without_ranges_starts_again(self):
        self.part.write_bytes(b"old" * 10)
        digest, _size = resume.fetch(_open, self.serve(honour=False), self.part, len(DATA))
        self.assertEqual(digest, hashlib.sha256(DATA).hexdigest())

    def test_the_size_limit_holds_across_a_resume(self):
        self.part.write_bytes(DATA[:10])
        with self.assertRaises(resume.TooLarge):
            resume.fetch(_open, self.serve(), self.part, 100)


@override_settings(DATA_DIR=Path(_TMP) / "data", SCENARIO_PACKS_DIR=Path(_TMP) / "data" / "scenario_packs")
class CleanupTests(TestCase):
    def setUp(self):
        jobs.reset()
        shutil.rmtree(Path(_TMP) / "data", ignore_errors=True)
        (Path(_TMP) / "data").mkdir()

    def test_files_the_app_did_not_create_are_not_listed_or_removed(self):
        folder = updater.downloads_dir()
        (folder / "my-backup.zip").write_bytes(b"mine")
        pack = Path(_TMP) / "data" / "scenario_packs" / "core"
        (pack / "1.0").mkdir(parents=True)
        (pack / "notes.txt").write_text("mine")
        config_store.save({"packs": {"core": "1.0"}})
        ids = [i["id"] for i in downloads.items("all")]
        self.assertNotIn("installer:my-backup.zip", ids)
        self.assertEqual(len(downloads.remove(["installer:my-backup.zip"], "all")["failed"]), 1)
        self.assertEqual(downloads.remove(["pack:core"], "all")["failed"], [])
        self.assertTrue((pack / "notes.txt").is_file())
        self.assertFalse((pack / "1.0").exists())
        self.assertTrue((folder / "my-backup.zip").is_file())

    def test_an_unfinished_download_can_be_removed(self):
        name = "FixItLab-9.0.0-linux-x64.AppImage.0123456789ab.part"
        (updater.downloads_dir() / name).write_bytes(b"x" * 10)
        self.assertIn(f"partial:{name}", [i["id"] for i in downloads.items("all")])
        self.assertEqual(downloads.remove([f"partial:{name}"], "all")["failed"], [])
        self.assertFalse((updater.downloads_dir() / name).exists())

    def test_only_an_ollama_we_installed_is_offered(self):
        home = Path(_TMP) / "data" / "home"
        app = home / "Applications" / "Ollama.app"
        app.mkdir(parents=True)
        with mock.patch.object(Path, "home", return_value=home), mock.patch("sys.platform", "darwin"), \
                mock.patch.object(ollama, "running", return_value=False), mock.patch.object(ollama, "downloaded", return_value=[]):
            self.assertIsNone(ollama.installed_by_us())
            with self.assertRaises(ValueError):
                ollama.uninstall()
            self.assertTrue(app.is_dir())
            config_store.save({"installed_tools": {"ollama": f"{app.stat().st_ino}|{app}"}})
            self.assertIn("tool:ollama", [i["id"] for i in downloads.items("all")])
            self.assertNotIn("tool:ollama", [i["id"] for i in downloads.items()])
            self.assertEqual(downloads.remove(["tool:ollama"], "all")["failed"], [])
        self.assertFalse(app.exists())
        self.assertEqual(json.loads((Path(_TMP) / "data" / "config.json").read_text())["installed_tools"], {})
