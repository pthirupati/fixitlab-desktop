"""Local AI with no account or window: Ollama's standalone server in the data folder, and automatic setup."""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import tarfile
import tempfile
import threading
import zipfile
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from desktop import config_store, downloads, jobs, ollama, ollama_server, system_probe

from .helpers import Server
from .test_download_resume import ranged
from .test_model_removal import fake_ollama
from .test_updates_ollama import make_zip


def make_tar(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o755
            tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


PROGRAM = "ollama.exe" if os.name == "nt" else "ollama"
ARCHIVE = make_tar({PROGRAM: b"#!/bin/sh\n" + os.urandom(4000), "lib/ollama/cuda_v13/big.so": b"x" * 100})


@override_settings(ROOT_URLCONF="config.urls_desktop", OLLAMA_URL="http://127.0.0.1:9")
class Base(TestCase):
    def setUp(self):
        jobs.reset()
        self.dir = Path(tempfile.mkdtemp(prefix="fxl-ai-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        data = override_settings(DATA_DIR=self.dir, SCENARIO_PACKS_DIR=self.dir / "scenario_packs")
        data.enable()
        self.addCleanup(data.disable)
        env = mock.patch.dict(os.environ, {"FIXITLAB_ALLOW_INSECURE_TEST_URLS": "1",
                                           "OLLAMA_MODELS": str(self.dir / "models")})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in ollama._ENV_KEYS])
        # Nothing of this computer: no installed Ollama, 16 GB of memory, no background retries.
        self.patch(ollama, "_found", lambda: [])
        self.patch(ollama, "_keep_trying", lambda: None)
        self.patch(system_probe, "_ram_gb", lambda: 16.0)
        self.patch(system_probe, "_gpu", lambda: "nvidia")
        self.patch(ollama_server, "has_nvidia", lambda: False)

    def patch(self, target, name, new):
        patcher = mock.patch.object(target, name, new)
        patcher.start()
        self.addCleanup(patcher.stop)
        return new

    def publish(self, archive=ARCHIVE, sha=None, **serve):
        """Stand in for the release: the pinned build becomes ``archive`` on a local server."""
        srv = Server({"/a.tar.gz": (200, ranged(archive, **serve))})
        self.addCleanup(srv.close)
        build = ollama_server.Build("a.tar.gz", len(archive), sha or hashlib.sha256(archive).hexdigest(), 1000)
        self.patch(ollama_server, "build", lambda: build)
        self.patch(ollama_server, "unsupported", lambda: "")
        self.patch(ollama_server.Build, "url", property(lambda _: srv.url + "/a.tar.gz"))
        self.patch(ollama_server, "verify_signature", mock.Mock())
        return srv

    def install(self):
        ollama_server.install(jobs.Job(id="i", kind="ai-setup"), lambda *a: None)


class ServerInstallTests(Base):
    def test_an_interrupted_download_continues_and_is_installed_in_the_data_folder(self):
        seen = []
        self.publish(drop_after=1000, seen=seen)
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.install()
        self.assertIsNone(ollama_server.binary())
        self.assertIn("partial:" + ollama_server.part_path().name, [i["id"] for i in downloads.items("all")])
        self.install()
        self.assertEqual(seen, [None, "bytes=1000-"])
        self.assertEqual(ollama_server.binary(), str(self.dir / "ollama" / ollama_server.VERSION / PROGRAM))
        self.assertEqual(ollama.find_binary(), ollama_server.binary())
        ollama_server.verify_signature.assert_called_once()
        self.assertFalse(ollama_server.part_path().exists())
        # no NVIDIA card: its libraries are not unpacked
        self.assertFalse((self.dir / "ollama" / ollama_server.VERSION / "lib" / "ollama" / "cuda_v13" / "big.so").exists())

    def test_a_download_that_is_not_the_pinned_file_is_deleted_and_never_unpacked(self):
        self.publish(sha="0" * 64)
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            self.install()
        self.assertFalse(ollama_server.part_path().exists())
        self.assertFalse((self.dir / "ollama").exists())

    def test_a_failed_signature_installs_nothing(self):
        self.publish()
        ollama_server.verify_signature.side_effect = RuntimeError("signature check failed")
        with self.assertRaisesRegex(RuntimeError, "signature"):
            self.install()
        self.assertEqual(list((self.dir / "ollama").iterdir()), [])

    def test_an_archive_may_not_write_outside_its_folder(self):
        for name, archive in (("a.tar.gz", make_tar({"../escape": b"x"})), ("a.zip", make_zip({"../escape": b"x"}))):
            path = self.dir / name
            path.write_bytes(archive)
            with self.assertRaises((RuntimeError, tarfile.TarError)):
                ollama_server._unpack(path, name, self.dir / "out" / name, jobs.Job(id="i", kind="k"))
        self.assertFalse((self.dir / "out" / "escape").exists())

    def test_zip_builds_leave_out_nvidia_libraries_without_a_card(self):
        path = self.dir / "a.zip"
        path.write_bytes(make_zip({"ollama.exe": b"x", "lib/ollama/cuda_v13/a.dll": b"y", "lib/ollama/b.dll": b"z"}))
        ollama_server._unpack(path, "a.zip", self.dir / "out", jobs.Job(id="i", kind="k"))
        self.assertTrue((self.dir / "out" / "lib" / "ollama" / "b.dll").is_file())
        self.assertFalse((self.dir / "out" / "lib" / "ollama" / "cuda_v13").exists())

    def test_every_pinned_build_is_a_full_checksum_from_ollamas_release(self):
        for build in ollama_server.BUILDS.values():
            self.assertRegex(build.sha256, r"^[0-9a-f]{64}$")
            self.assertTrue(build.url.startswith("https://github.com/ollama/ollama/releases/download/v"))

    def test_only_https_release_hosts(self):
        for bad in ("http://github.com/x", "https://evil.example.com/x", "https://notgithub.com/x",
                    "https://ollama.com/download"):
            with self.assertRaises(ValueError, msg=bad):
                ollama_server._check_url(bad)
        ollama_server._check_url("https://release-assets.githubusercontent.com/x")

    def test_old_macos_is_told_why(self):
        with mock.patch("sys.platform", "darwin"), mock.patch("platform.mac_ver", return_value=("13.6", "", "")):
            self.assertIn("macOS 14", ollama_server.unsupported())

    def test_the_server_is_listed_and_can_be_removed(self):
        self.publish()
        self.install()
        config_store.save({"interview_llm": "ollama"})
        self.assertIn("tool:ollama-server", [i["id"] for i in downloads.items("all")])
        self.assertEqual(downloads.remove(["tool:ollama-server"], "all")["failed"], [])
        self.assertIsNone(ollama_server.binary())
        self.assertEqual(config_store.load()["interview_llm"], "auto")


class WhichOllamaTests(Base):
    def test_cloud_is_off_for_our_server_and_their_own_is_left_as_it_is(self):
        self.publish()
        self.install()
        ours = ollama_server.binary()
        self.assertEqual(ollama._server_env(ours)["OLLAMA_NO_CLOUD"], "1")
        self.patch(ollama, "_found", lambda: ["/usr/local/bin/ollama"])
        self.assertEqual(ollama.find_binary(), "/usr/local/bin/ollama")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OLLAMA_NO_CLOUD", None)
            self.assertNotIn("OLLAMA_NO_CLOUD", ollama._server_env("/usr/local/bin/ollama"))

    def test_the_application_an_earlier_version_installed_comes_last(self):
        app = self.dir / "Applications" / "Ollama.app"
        (app / "Contents" / "Resources").mkdir(parents=True)
        old = str(app / "Contents" / "Resources" / "ollama")
        Path(old).write_bytes(b"x")
        self.patch(ollama, "_found", lambda: [old])
        self.patch(ollama, "installed_by_us", lambda: app)
        self.assertIsNone(ollama.user_binary())
        self.assertEqual(ollama.find_binary(), old)  # still works until replaced
        self.assertTrue(ollama.status()["old_app"])
        self.publish()
        self.install()
        self.assertEqual(ollama.find_binary(), ollama_server.binary())
        self.assertTrue(Path(old).is_file())  # never removed by itself

    def test_cloud_models_are_refused(self):
        for name in ("glm-5:cloud", "gpt-oss:120b-cloud"):
            self.assertFalse(ollama.valid_model_name(name))
            r = APIClient().post("/api/desktop/ollama/pull/", {"model": name}, format="json", HTTP_HOST="127.0.0.1")
            self.assertEqual(r.status_code, 400)


class SetupTests(Base):
    def serve_ollama(self, models=None):
        srv = fake_ollama(models if models is not None else [])
        self.addCleanup(srv.close)
        url = override_settings(OLLAMA_URL=srv.url)
        url.enable()
        self.addCleanup(url.disable)
        return srv

    def run_setup(self):
        job = jobs.Job(id="s", kind="ai-setup")
        ollama.setup_job(job)
        return job

    def test_the_plan_shows_the_total_and_falls_back_to_the_smaller_model(self):
        self.publish()
        plan = ollama.plan()
        self.assertEqual((plan["model"], plan["server_bytes"]), ("gemma3:4b", len(ARCHIVE)))
        self.assertEqual(plan["total_bytes"], len(ARCHIVE) + ollama.MODEL_BYTES["gemma3:4b"])
        with mock.patch.object(ollama.shutil, "disk_usage", return_value=mock.Mock(free=2_500_000_000)):
            small = ollama.plan()
            self.assertEqual(small["model"], "qwen2.5:1.5b")
            self.assertIn("Disk space is short", small["reason"])
        with mock.patch.object(ollama.shutil, "disk_usage", return_value=mock.Mock(free=10_000)):
            none = ollama.plan()
            self.assertFalse(none["possible"])
            self.assertIn("free disk space", none["reason"])

    def test_little_memory_means_no_model_and_says_why(self):
        self.patch(system_probe, "_ram_gb", lambda: 3.0)
        plan = ollama.plan()
        self.assertFalse(plan["possible"])
        self.assertIn("4 GB", plan["reason"])

    def test_nothing_installed_gets_the_server_then_the_model(self):
        self.publish()
        models: list = []
        steps = []

        def start(*a, **k):
            steps.append("start")
            self.serve_ollama(models)
            return True

        self.patch(ollama, "start_server", start)
        config_store.save({"ai_setup": "pending", "interview_llm": "ollama", "ollama_model": "qwen2.5:1.5b"})
        job = self.run_setup()
        self.assertEqual(job.state, "done")
        self.assertEqual(steps, ["start"])
        self.assertIsNotNone(ollama_server.binary())
        cfg = config_store.load()
        self.assertEqual((cfg["ai_setup"], cfg["ollama_model"]), ("", "qwen2.5:1.5b"))
        self.assertEqual(os.environ["INTERVIEW_LLM_MODEL"], "qwen2.5:1.5b")
        self.assertIn("qwen2.5:1.5b", cfg["downloaded_models"])

    def test_their_running_ollama_with_the_model_downloads_nothing(self):
        srv = self.serve_ollama([{"name": "gemma3:4b"}])
        self.patch(ollama_server, "install", mock.Mock(side_effect=AssertionError("no download")))
        config_store.save({"ai_setup": "pending", "interview_llm": "ollama", "ollama_model": "gemma3:4b"})
        self.run_setup()
        self.assertEqual(srv.posts, [])
        self.assertEqual(config_store.load()["downloaded_models"], {})

    def test_a_failure_stays_pending_and_is_resumed_at_start(self):
        self.publish(drop_after=10)
        config_store.save({"ai_setup": "pending", "interview_llm": "ollama", "ollama_model": "qwen2.5:1.5b"})
        with self.assertRaises(RuntimeError):
            self.run_setup()
        self.assertEqual(config_store.load()["ai_setup"], "pending")
        self.assertTrue(ollama.resume_setup())

    def test_cancelling_or_choosing_the_built_in_engine_skips_it(self):
        self.publish()
        config_store.save({"ai_setup": "pending", "interview_llm": "ollama", "ollama_model": "qwen2.5:1.5b"})
        with self.assertRaises(jobs.Cancelled):
            ollama.setup_job(jobs.Job(id="s", kind="ai-setup", cancel_requested=True))
        self.assertEqual(config_store.load()["ai_setup"], "")
        self.assertFalse(ollama.resume_setup())
        config_store.save({"ai_setup": "pending"})
        r = APIClient().post("/api/desktop/setup/", {"interview_llm": "builtin"}, format="json", HTTP_HOST="127.0.0.1")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(config_store.load()["ai_setup"], "")

    def test_nothing_is_resumed_that_was_never_asked_for(self):
        self.assertFalse(ollama.resume_setup())

    def test_finishing_the_wizard_starts_the_setup(self):
        self.patch(ollama, "setup_job", lambda job: None)
        r = APIClient().post("/api/desktop/setup/", {
            "setup_complete": True, "interview_llm": "ollama", "ollama_model": "qwen2.5:1.5b", "ai_setup": "pending",
        }, format="json", HTTP_HOST="127.0.0.1")
        self.assertEqual(r.status_code, 200)
        self.assertIsNotNone(jobs.latest("ai-setup"))
        r = APIClient().post("/api/desktop/ollama/setup/", {"model": "evil:1b"}, format="json", HTTP_HOST="127.0.0.1")
        self.assertEqual(r.status_code, 400)

class UnfinishedModelTests(Base):
    def record(self, name, n, offset, size, done):
        (self.dir / "models" / "blobs" / f"{name}-partial-{n}").write_text(
            json.dumps({"N": n, "Offset": offset, "Size": size, "Completed": done}))

    def test_a_record_cut_off_by_a_killed_server_is_rewritten_and_the_rest_kept(self):
        blobs = self.dir / "models" / "blobs"
        blobs.mkdir(parents=True)
        with open(blobs / "sha256-aa-partial", "wb") as f:
            f.truncate(250_000_000)
        self.record("sha256-aa", 0, 0, 100_000_000, 7)
        (blobs / "sha256-aa-partial-1").write_text("")
        self.record("sha256-aa", 2, 200_000_000, 50_000_000, 9)
        (blobs / "sha256-bb-partial-0").write_text("{")  # no data file yet: planned again
        ollama._repair_unfinished_models()
        kept = [json.loads((blobs / f"sha256-aa-partial-{n}").read_text()) for n in range(3)]
        self.assertEqual([p["Completed"] for p in kept], [7, 0, 9])
        self.assertEqual((kept[1]["Offset"], kept[1]["Size"]), (100_000_000, 100_000_000))
        self.assertFalse((blobs / "sha256-bb-partial-0").exists())

    def test_quitting_lets_go_of_a_download_before_stopping_the_server(self):
        order = []
        ollama._pull_idle.clear()
        self.addCleanup(ollama._pull_idle.set)

        def pull():
            ollama._closing.wait(5)
            order.append("connection closed")
            ollama._pull_idle.set()

        server = mock.Mock(pid=1)
        server.poll.return_value = None
        server.terminate.side_effect = lambda: order.append("server stopped")
        thread = threading.Thread(target=pull)
        thread.start()
        with mock.patch.object(ollama, "_started_proc", server), mock.patch("sys.platform", "linux"):
            ollama.stop_server_we_started()
        thread.join()
        self.assertEqual(order, ["connection closed", "server stopped"])
