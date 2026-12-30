"""One test or group per finding of docs/audit/AUDIT-security-2026-12-30.md."""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from django.test import SimpleTestCase, TestCase, override_settings

from desktop import config_store, jobs, lifecycle, ollama, run_server, self_update, updater, views, workspaces

from .helpers import TEST_PUB_B64, Server, sign
from .test_updates_ollama import make_zip


class _Data:
    def setUp(self):
        super().setUp()
        self.dir = Path(tempfile.mkdtemp(prefix="fxl-audit-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        overrides = override_settings(DATA_DIR=self.dir, SCENARIO_PACKS_DIR=self.dir / "packs",
                                      FIXITLAB_APP_VERSION="2.0.0")
        overrides.enable()
        self.addCleanup(overrides.disable)


class OlderAppNewerDataTests(_Data, TestCase):  # REL-002
    def _future_change(self):
        recorder = MigrationRecorder(connection)
        recorder.record_applied("labs", "9999_from_the_future")

    def test_a_build_that_does_not_know_the_schema_stops_without_changing_anything(self):
        for previous in ("3.0.0", "1.1.0"):  # higher or lower number than this build's: the schema decides
            config_store.save({"app_version": previous})
            self._future_change()
            config = (self.dir / "config.json").read_bytes()
            with mock.patch.object(connection, "close"), self.assertRaisesRegex(SystemExit, previous):
                lifecycle.refuse_newer_database()
            self.assertEqual((self.dir / "config.json").read_bytes(), config)

    @override_settings(FIXITLAB_APP_VERSION="1.0.0")
    def test_data_from_1_4_0_opens_in_1_0_0(self):
        config_store.save({"app_version": "1.4.0"})
        downloaded = updater.downloads_dir() / "last.json"
        downloaded.write_text('{"version": "1.4.0", "file": "FixItLab-1.4.0-linux-x64.AppImage"}')
        (self.dir / "update_state.json").write_text("{}")
        lifecycle.refuse_newer_database()
        lifecycle.backup_before_upgrade()
        self.assertEqual(config_store.load()["app_version"], "1.0.0")
        # An installer or list left by 1.4.0 must not be offered as an update to 1.0.0.
        self.assertFalse(downloaded.exists() or (self.dir / "update_state.json").exists())

    def test_a_rolled_back_update_keeps_its_cache(self):
        config_store.save({"app_version": "3.0.0"})
        (self.dir / "update_failed").write_text("3.0.0")
        downloaded = updater.downloads_dir() / "last.json"
        downloaded.write_text("{}")
        lifecycle.backup_before_upgrade()
        self.assertTrue(downloaded.exists())


@override_settings(ROOT_URLCONF="config.urls_desktop")
class HealthCheckTests(_Data, TestCase):  # UPD-003
    def test_only_the_drawn_app_reports_that_the_version_works(self):
        views.StartedView.started_marked = False
        with mock.patch.object(self_update, "auto_update_on_start"):
            self.client.get("/api/desktop/status/", HTTP_HOST="127.0.0.1")
            self.assertFalse((self.dir / "update_ok").exists())
            self.assertEqual(self.client.post("/api/desktop/started/", HTTP_HOST="127.0.0.1").status_code, 204)
        self.assertEqual((self.dir / "update_ok").read_text(), "2.0.0")

    def test_what_was_kept_to_go_back_to_is_removed_on_the_second_start(self):
        old = self.dir / "App.AppImage.previous"
        old.write_text("old")
        (self.dir / "pre-update.sqlite3").write_text("old data")
        with mock.patch.object(self_update, "install_target", return_value=("linux", self.dir / "App.AppImage")):
            self_update.mark_started()
            self.assertTrue(old.exists() and (self.dir / "pre-update.sqlite3").exists())
            self_update.mark_started()
        self.assertFalse(old.exists() or (self.dir / "pre-update.sqlite3").exists())


class UpdateSwapTests(_Data, SimpleTestCase):  # UPD-005
    def test_a_failed_database_copy_removes_the_staged_app_and_allows_a_retry(self):
        image = self.dir / "App.AppImage"
        image.write_text("old")
        new = self.dir / "download"
        new.write_text("new")
        with mock.patch.object(self_update, "install_target", return_value=("linux", image)), \
                mock.patch.object(self_update, "verified_download", return_value=(new, "3.0.0")), \
                mock.patch.object(self_update, "_copy_database", side_effect=OSError("disk full")):
            for _ in range(2):
                with self.assertRaisesRegex(updater.UpdateError, "Could not install"):
                    self_update.apply_update()
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["App.AppImage", "download"])

    def test_the_lock_is_given_back_if_the_app_never_closes(self):
        self_update._applying.acquire()
        self_update._release_if_still_running()
        self.assertFalse(self_update._applying.locked())


class ChildEnvironmentTests(_Data, SimpleTestCase):  # SEC-004
    SECRETS = {"FIXITLAB_LAUNCH_TOKEN": "t", "DJANGO_SECRET_KEY": "k", "JWT_HS256_SECRET": "j"}

    def assert_clean(self, env):
        self.assertEqual([k for k in env if k.startswith(("FIXITLAB_", "DJANGO_", "JWT_"))], [])

    def test_opening_a_folder_passes_no_secrets(self):
        with mock.patch.dict(os.environ, self.SECRETS), mock.patch.object(self_update.subprocess, "Popen") as popen:
            self_update.open_external(self.dir)
        self.assert_clean(popen.call_args.kwargs["env"])

    def test_the_model_server_gets_no_secrets(self):
        with mock.patch.dict(os.environ, self.SECRETS), mock.patch.object(ollama, "running", side_effect=[False, True]), \
                mock.patch.object(ollama, "find_binary", return_value="/bin/ollama"), \
                mock.patch.object(ollama.subprocess, "Popen") as popen:
            self.assertTrue(ollama.start_server(wait=1))
        ollama._started_proc = None
        self.assert_clean(popen.call_args.kwargs["env"])


class OllamaPublisherTests(SimpleTestCase):  # SEC-005
    def test_only_ollamas_own_windows_signature_is_accepted(self):
        good = "Valid\r\nCN=Ollama Inc., O=Ollama Inc., L=Palo Alto, S=California, C=US\r\n"
        self.assertTrue(ollama._signed_by_ollama(good))
        for bad in ("Valid\nCN=Somebody, O=Somebody Else, C=US", "Valid\n", "",
                    "HashMismatch\nCN=Ollama Inc., O=Ollama Inc., C=US", "Valid\nCN=Ollama Inc., O=Evil, C=US"):
            self.assertFalse(ollama._signed_by_ollama(bad), bad)


class OllamaCancelTests(_Data, SimpleTestCase):  # REL-001
    def test_cancelling_mid_download_installs_nothing(self):
        srv = Server({"/o.zip": (200, b"x" * (1024 * 1024))})
        self.addCleanup(srv.close)
        job = jobs.Job(id="c", kind="ollama-install", cancel_requested=True)
        with mock.patch.dict(os.environ, {"FIXITLAB_ALLOW_INSECURE_TEST_URLS": "1"}), \
                mock.patch.object(sys, "platform", "darwin"), mock.patch.object(ollama, "find_binary", return_value=None), \
                mock.patch.object(ollama, "running", return_value=False), mock.patch.object(Path, "home", return_value=self.dir), \
                mock.patch.object(ollama.subprocess, "run") as run:
            with self.assertRaises(jobs.Cancelled):
                ollama.install_ollama(job, url=srv.url + "/o.zip")
        run.assert_not_called()


class PackInstallTransactionTests(_Data, TestCase):  # REL-004
    def test_a_failure_midway_leaves_database_folder_and_config_as_they_were(self):
        from apps.question_bank.models import Technology

        config_store.save({"packs": {"core": "1.0"}})
        installed = self.dir / "packs" / "core" / "1.0"
        installed.mkdir(parents=True)
        (installed / "keep").write_text("old")
        archive = make_zip({"linux/technology.yaml": b"name: Linux\n"})
        import hashlib

        srv = Server({"/pack.zip": (200, archive)})
        self.addCleanup(srv.close)
        manifest = sign({"schema": 1, "app": {"version": "2.0.0"}, "packs": [{
            "id": "core", "version": "1.0", "url": srv.url + "/pack.zip",
            "sha256": hashlib.sha256(archive).hexdigest(), "size": len(archive)}]})

        def half_seed(*_args, **_kwargs):
            Technology.objects.create(name="Half", slug="half-seeded")
            raise RuntimeError("injected")

        with mock.patch.object(updater, "TRUSTED_PUBLIC_KEYS_B64", [TEST_PUB_B64]), \
                mock.patch.dict(os.environ, {"FIXITLAB_ALLOW_INSECURE_TEST_URLS": "1"}), \
                mock.patch("django.core.management.call_command", side_effect=half_seed):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                updater.install_pack(jobs.Job(id="p", kind="pack-install"), "core", manifest=manifest)
        self.assertFalse(Technology.objects.filter(slug="half-seeded").exists())
        self.assertEqual([p.name for p in installed.iterdir()], ["keep"])
        self.assertEqual(config_store.load()["packs"], {"core": "1.0"})


@unittest.skipUnless(sys.platform == "win32", "Windows update helper")
class WindowsHelperTests(_Data, SimpleTestCase):  # UPD-004
    """The real PowerShell helper, with batch files standing in for the installer and the app."""

    def _run(self, installer_body):
        app = self.dir / "app.cmd"
        app.write_text(f'@echo off\r\necho started> "{self.dir}\\app-ran"\r\n')
        installer = self.dir / "setup.cmd"
        installer.write_text("@echo off\r\n" + installer_body)
        with mock.patch.dict(os.environ, {"FIXITLAB_APP_PID": "999999"}), \
                mock.patch.object(self_update, "HEALTH_WAIT_SECONDS", 5), \
                mock.patch.object(self_update.subprocess, "Popen", wraps=subprocess.Popen) as popen:
            self_update._start_windows_installer(installer, app, "3.0.0", wait=60)
        self.assertEqual(popen.call_count, 1, "the helper should have run, not the fallback")
        return self.dir / "update_failed", self.dir / "app-ran"

    def _wait(self, path, seconds=60):
        deadline = time.monotonic() + seconds
        while not path.exists() and time.monotonic() < deadline:
            time.sleep(0.5)
        return path.exists()

    def test_a_failed_installer_restarts_the_app_and_says_so(self):
        failed, ran = self._run("exit /b 1\r\n")
        self.assertTrue(self._wait(ran), (self.dir / "logs" / "update.log").read_bytes())
        self.assertEqual(failed.read_text(encoding="utf-8-sig").strip(), "3.0.0")

    def test_a_version_that_comes_up_is_not_reported_as_failed(self):
        failed, ran = self._run(f'>"{self.dir}\\update_ok" echo 3.0.0\r\nexit /b 0\r\n')
        log = self.dir / "logs" / "update.log"
        deadline = time.monotonic() + 60
        while b"updated to 3.0.0" not in log.read_bytes().replace(b"\x00", b"") and time.monotonic() < deadline:
            time.sleep(0.5)
        self.assertIn(b"updated to 3.0.0", log.read_bytes().replace(b"\x00", b""))
        self.assertFalse(failed.exists() or ran.exists())


class ReplayedListTests(_Data, SimpleTestCase):  # UPD-001
    def _fetch(self, **extra):
        srv = Server({"/m.json": (200, sign({"schema": 1, "app": {"version": "2.0.0"}, **extra}))})
        self.addCleanup(srv.close)
        with mock.patch.object(updater, "TRUSTED_PUBLIC_KEYS_B64", [TEST_PUB_B64]), \
                mock.patch.dict(os.environ, {"FIXITLAB_ALLOW_INSECURE_TEST_URLS": "1"}):
            return updater.fetch_manifest(srv.url + "/m.json")

    def test_an_earlier_list_is_not_accepted_again(self):
        self._fetch()  # lists signed before numbering are fine until a numbered one is seen
        self._fetch(sequence=200)
        for extra in ({"sequence": 100}, {}):
            with self.assertRaisesRegex(updater.UpdateError, "older than one already seen"):
                self._fetch(**extra)
        self._fetch(sequence=200)

    def test_an_expired_list_is_not_used(self):
        with self.assertRaisesRegex(updater.UpdateError, "expired"):
            self._fetch(sequence=5, expires=1)
        self._fetch(sequence=4)  # the refused one was not remembered


class PipelineExpressionTests(SimpleTestCase):  # REL-006
    def test_expressions_that_would_stall_the_engine_are_false_at_once(self):
        from apps.vmware_sim.secops_pipeline import eval_expr

        started = time.monotonic()
        for src in ("9**9**9", "'a' * 999999999", "9 ** 9 ** 9 == 1", "github.ref.upper()", "().__class__"):
            self.assertIs(eval_expr(src, {"github": {"ref": "x"}}), False, src)
        self.assertLess(time.monotonic() - started, 1)

    def test_what_workflows_use_still_works(self):
        from apps.vmware_sim.secops_pipeline import eval_expr

        ctx = {"github": {"ref": "refs/heads/main", "event_name": "push"}, "needs": {"build": {"result": "success"}}}
        for src in ("github.ref == 'refs/heads/main' && github.event_name != 'pull_request'",
                    "startsWith(github.ref, 'refs/heads/') && success()", "contains(github.ref, 'MAIN') || failure()",
                    "needs.build.result == 'success' && !cancelled()", "always()"):
            self.assertIs(eval_expr(src, ctx), True, src)


class SandboxProfileTests(SimpleTestCase):  # SEC-006
    @unittest.skipIf(sys.platform == "win32", "Windows has no Seatbelt profile to build")
    def test_the_model_server_is_denied_after_loopback_is_allowed(self):
        from common import learner_sandbox

        with mock.patch.dict(os.environ, {"OLLAMA_URL": "http://127.0.0.1:12000"}):
            rules = learner_sandbox.profile([sys.executable], tempfile.gettempdir())
        self.assertNotIn('(remote ip "localhost:*")', rules)  # Seatbelt would then ignore the refusals
        allow = rules.index('(allow network-outbound (remote tcp4 "localhost:*"))')
        for port in (11434, 12000):
            self.assertGreater(rules.index(f'(deny network-outbound (remote ip "localhost:{port}"))'), allow)

    @unittest.skipUnless(sys.platform == "darwin", "Seatbelt")
    def test_sandboxed_code_cannot_connect_to_the_model_server(self):
        import socket

        from common import learner_sandbox

        for family, host, url_host in ((socket.AF_INET, "127.0.0.1", "127.0.0.1"), (socket.AF_INET6, "::1", "[::1]")):
            with socket.socket(family) as server, tempfile.TemporaryDirectory() as cwd:
                server.bind((host, 0))
                server.listen()
                port = server.getsockname()[1]
                code = f"import socket; socket.create_connection(({host!r}, {port}), timeout=3); print('connected')"
                argv = ["/usr/bin/python3", "-c", code]
                # Refused when it is the model server's port; any other local service is still reached.
                for url, expected in ((f"http://{url_host}:{port}", False), ("http://127.0.0.1:11434", True)):
                    with mock.patch.dict(os.environ, {"OLLAMA_URL": url}):
                        rules = learner_sandbox.profile(argv, cwd)
                    done = subprocess.run(["/usr/bin/sandbox-exec", "-p", rules, *argv], cwd=cwd,
                                          capture_output=True, text=True, timeout=60)
                    self.assertEqual("connected" in done.stdout, expected, (host, url, done.stderr))


class ReleaseWorkflowTests(SimpleTestCase):  # SEC-008, SEC-009, UPD-002
    def _text(self, name):
        return (Path(__file__).resolve().parents[3] / name).read_text(encoding="utf-8")

    def test_a_release_installs_the_lock_and_waits_for_the_audit(self):
        release = self._text(".github/workflows/release.yml")
        self.assertIn("pip install --require-hashes -r backend/requirements-lock.txt", release)
        self.assertIn("needs: [build, sbom, audit]", release)
        self.assertNotIn("--clobber", release)
        lock = self._text("backend/requirements-lock.txt")
        for name in ("django==", "pyinstaller==", "wasmtime==51.0.0"):
            self.assertIn("\n" + name, lock)
        self.assertIn("--hash=sha256:", lock)

    def test_a_release_never_takes_the_shell_machine_from_the_cache(self):
        workflow = self._text(".github/workflows/shell-vm.yml")
        step = workflow[workflow.index("- uses: actions/cache@"):]
        self.assertIn("if: ${{ !startsWith(github.ref, 'refs/tags/') }}", step[:step.index("path:")])


@override_settings(ROOT_URLCONF="config.urls_desktop")
class EraseTests(_Data, SimpleTestCase):  # DATA-002
    databases = {"default"}

    def _fill(self):
        for name in ("fixitlab.sqlite3", "fixitlab.sqlite3-wal", "pre-update.sqlite3", "backups/before-1.sqlite3",
                     "media/resume.pdf", "logs/fixitlab.log", "config.json", "workspaces/a/notes", "secret.key"):
            path = self.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("learner text")

    def _left(self):
        return sorted(p.relative_to(self.dir).as_posix() for p in self.dir.rglob("*") if p.is_file())

    def test_nothing_the_learner_wrote_remains(self):
        from desktop import erase

        self._fill()
        url = "/api/desktop/erase/"
        no = self.client.post(url, {"confirm": "yes"}, content_type="application/json", HTTP_HOST="127.0.0.1")
        self.assertEqual(no.status_code, 400)
        self.assertFalse(erase.apply_pending(self.dir))
        self.client.post(url, {"confirm": "ERASE", "workspaces": True}, content_type="application/json",
                         HTTP_HOST="127.0.0.1")
        self.assertIn("fixitlab.sqlite3", self._left())  # nothing until the next start
        self.assertTrue(erase.apply_pending(self.dir))
        self.assertEqual(self._left(), ["secret.key"])

    def test_workspaces_stay_unless_asked_for(self):
        from desktop import erase

        self._fill()
        erase.request(self.dir, workspaces=False)
        erase.apply_pending(self.dir)
        self.assertEqual(self._left(), ["secret.key", "workspaces/a/notes"])


    def test_automatic_backups_in_a_chosen_folder_go_and_other_files_there_stay(self):
        from desktop import auto_backup, erase

        self.assertEqual(erase.AUTO_BACKUP_RE.pattern, auto_backup.NAME_RE.pattern)
        chosen = self.dir / "elsewhere"
        chosen.mkdir()
        for name in ("fixitlab-auto-20261230-120000.json", ".fixitlab-x.part", "my-export.json"):
            (chosen / name).write_text("learner text")
        config_store.save({"backup_folder": str(chosen)})
        (self.dir / "backups" / "auto").mkdir(parents=True)
        (self.dir / "backups" / "auto" / "fixitlab-auto-20261230-120000.json").write_text("learner text")
        erase.request(self.dir, workspaces=False)
        erase.apply_pending(self.dir)
        self.assertEqual([p.name for p in chosen.iterdir()], ["my-export.json"])
        self.assertFalse((self.dir / "backups").exists())
        self.assertFalse(erase.pending(self.dir))


class NewerDataRecoveryTests(_Data, TestCase):  # REL-002 with the recovery screen
    def test_data_from_a_later_build_is_offered_recovery_and_left_alone(self):
        MigrationRecorder(connection).record_applied("labs", "9999_from_the_future")
        config_store.save({"app_version": "1.4.0"})
        out = io.StringIO()
        with mock.patch.object(connection, "close"), mock.patch("desktop.seed.install_bundled_catalog"), \
                mock.patch.object(run_server, "migrate_if_needed") as migrate, contextlib.redirect_stdout(out):
            self.assertFalse(run_server.prepare_database())
        migrate.assert_not_called()
        self.assertEqual(config_store.load()["app_version"], "1.4.0")
        self.assertIn("FIXITLAB_RECOVERY ", out.getvalue())
        self.assertIn("later build", out.getvalue())


class NoticesTests(SimpleTestCase):
    def test_every_shipped_interface_package_is_listed_and_none_is_copyleft(self):
        import json

        root = Path(__file__).resolve().parents[3]
        package = json.loads((root / "frontend" / "package.json").read_text(encoding="utf-8"))
        notices = (root / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        section = notices[notices.index("## Frontend"):notices.index("## Backend")]
        rows = dict(line.split("|")[1:4:2] for line in section.splitlines() if line.startswith("| `"))
        licences = {name.strip().strip("`"): licence.strip() for name, licence in rows.items()}
        self.assertEqual(set(package["dependencies"]) - set(licences), set())
        self.assertEqual([n for n, l in licences.items() if "GPL" in l or l == "UNKNOWN"], [])
