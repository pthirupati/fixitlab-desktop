"""Quit cleanup, upgrade copy, parent watchdog, mirrored preferences and local workspaces."""
import json
import os
import sqlite3
from contextlib import closing
import subprocess
import sys
import tempfile
import threading
import uuid
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings

from apps.labs.models import LabSession
from apps.question_bank.models import Scenario, Technology
from desktop import config_store, diagnostics, lifecycle, self_update, workspaces
from desktop.local_user import ensure_local_user


class _Scratch:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        scratch = override_settings(DATA_DIR=self.data, ROOT_URLCONF="config.urls_desktop")
        scratch.enable()
        self.addCleanup(scratch.disable)


def _lab(**extra):
    tech, _ = Technology.objects.get_or_create(slug="linux", defaults={"name": "Linux"})
    scenario, _ = Scenario.objects.get_or_create(slug="disk-full", defaults={
        "title": "Disk full", "technology": tech, "description": "Free some space."})
    return LabSession.objects.create(user=ensure_local_user(), scenario=scenario, **extra)


class _Container:
    def __init__(self, session_id):
        self.labels, self.id, self.gone = {"fixitlab.session_id": str(session_id)}, uuid.uuid4().hex, False

    def stop(self, timeout):
        pass

    def remove(self, force, v):
        self.gone = True


class QuitCleanupTests(_Scratch, TestCase):
    def test_only_this_installations_lab_containers_are_stopped(self):
        mine = _lab(status="RUNNING", container_id="abc", metadata={"timed": True})
        ours, theirs = _Container(mine.id), _Container(uuid.uuid4())  # theirs: another FixItLab on this Docker
        client = mock.Mock()
        client.containers.list.return_value = [ours, theirs]
        # The runtime setting has since been switched; the container must still be stopped.
        with mock.patch.object(lifecycle, "_docker_client", return_value=client), \
                mock.patch("desktop.runtime.resolve_lab_runtime", return_value="simulation"):
            self.assertEqual(lifecycle.stop_lab_containers(), 1)
        self.assertEqual((ours.gone, theirs.gone), (True, False))
        mine.refresh_from_db()
        self.assertEqual(mine.status, "TERMINATED")

    def test_simulated_labs_are_left_running_and_docker_is_not_touched(self):
        lab = _lab(status="RUNNING", provider="simulation")
        with mock.patch.object(lifecycle, "_docker_client") as client:
            response = self.client.post("/api/desktop/shutdown/")
        self.assertEqual((response.status_code, response.json()), (200, {"stopped_labs": 0}))
        client.assert_not_called()
        lab.refresh_from_db()
        self.assertEqual(lab.status, "RUNNING")


class BundleExclusionTests(SimpleTestCase):
    def test_the_app_starts_without_the_server_only_packages_the_installer_leaves_out(self):
        backend = Path(__file__).resolve().parents[2]
        blocked = ("boto3", "botocore", "s3transfer", "paramiko", "hvac", "sentry_sdk")
        spec = (backend.parent / "packaging" / "backend.spec").read_text(encoding="utf-8")
        for name in blocked:
            self.assertIn(f'"{name}"', spec)
        for name in ("readline", "_gdbm", "_dbm", "nis"):  # would pull GPL/LGPL system libraries in
            self.assertIn(f'"{name}"', spec)
        code = (f"import sys; sys.modules.update(dict.fromkeys({blocked!r}))\n"
                "import django; django.setup()\n"
                "from django.urls import get_resolver; get_resolver().url_patterns\n"
                "import config.asgi\n"
                "from apps.labs.provisioner import get_provisioner; get_provisioner('aws_ec2'); print('started')")
        with tempfile.TemporaryDirectory() as data:
            done = subprocess.run([sys.executable, "-c", code], cwd=backend, capture_output=True, text=True,
                                  timeout=300, env={**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings_desktop",
                                                    "FIXITLAB_DATA_DIR": data})
        self.assertIn("started", done.stdout, done.stderr[-2000:])


class TranscriptRetentionTests(TestCase):
    def test_old_terminal_history_goes_and_recent_or_running_stays(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.labs.models import CommandHistory, SessionRecording
        from desktop import housekeeping

        done, running = _lab(status="COMPLETED", provider="simulation"), _lab(status="RUNNING", provider="simulation")
        old = timezone.now() - timedelta(days=housekeeping.TRANSCRIPT_DAYS + 1)
        for session in (done, running):
            SessionRecording.objects.create(session=session, events=[])
            SessionRecording.objects.filter(session=session).update(created_at=old)
            CommandHistory.objects.create(session=session, command="old")
            CommandHistory.objects.filter(session=session).update(timestamp=old)
        CommandHistory.objects.create(session=done, command="recent")
        with mock.patch.object(housekeeping, "_transcripts_at", None):
            housekeeping._prune_transcripts()
        self.assertEqual(sorted(CommandHistory.objects.values_list("command", flat=True)), ["old", "recent"])
        self.assertEqual(CommandHistory.objects.get(command="old").session_id, running.id)
        self.assertEqual(list(SessionRecording.objects.values_list("session_id", flat=True)), [running.id])
        self.assertTrue(LabSession.objects.filter(pk=done.pk).exists())


class ParentWatchTests(SimpleTestCase):
    def test_a_quit_request_ends_the_engine_only_when_the_app_started_it(self):
        ran = threading.Event()
        with mock.patch.object(lifecycle, "_exit", ran.set):
            with mock.patch.dict(os.environ, {}, clear=True):
                self.assertFalse(lifecycle.stop_engine_soon(0))
            with mock.patch.dict(os.environ, {"FIXITLAB_PARENT_PID": "1234"}):
                self.assertTrue(lifecycle.stop_engine_soon(0))
            self.assertTrue(ran.wait(5))

    def test_the_engine_notices_when_the_app_is_gone(self):
        parent = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.addCleanup(parent.kill)
        gone = threading.Event()
        lifecycle.watch_parent(parent.pid, interval=0.05, on_gone=gone.set)
        self.assertFalse(gone.wait(0.3))
        parent.kill()
        parent.wait()
        self.assertTrue(gone.wait(5))

    def test_nothing_is_watched_when_run_from_a_terminal(self):
        with mock.patch.dict(os.environ, {"FIXITLAB_PARENT_PID": ""}):
            self.assertIsNone(lifecycle.watch_parent())


class UpgradeCopyTests(_Scratch, SimpleTestCase):
    def test_a_new_version_copies_the_database_first_and_only_once(self):
        database = self.data / "fixitlab.sqlite3"
        # closing(): a sqlite3 connection's own `with` commits but leaves the file open, which Windows cannot delete.
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("create table progress(n)")
            db.execute("insert into progress values (7)")
        with override_settings(DATABASES={"default": {"NAME": database}}, FIXITLAB_APP_VERSION="9.0.0"):
            copy = lifecycle.backup_before_upgrade()
            self.assertIsNone(lifecycle.backup_before_upgrade())
        with closing(sqlite3.connect(copy)) as db:
            self.assertEqual(db.execute("select n from progress").fetchone(), (7,))
        self.assertEqual(config_store.load()["app_version"], "9.0.0")

    def test_a_database_made_a_moment_ago_is_not_copied(self):
        database = self.data / "fixitlab.sqlite3"
        database.write_bytes(b"x" * 100)
        with override_settings(DATABASES={"default": {"NAME": database}}, FIXITLAB_APP_VERSION="9.0.0"):
            self.assertIsNone(lifecycle.backup_before_upgrade(fresh=True))
        self.assertFalse((self.data / "backups").exists())
        self.assertEqual(config_store.load()["app_version"], "9.0.0")


class FailedUpgradeCopyTests(_Scratch, SimpleTestCase):
    def test_a_full_disk_stops_the_upgrade_and_leaves_no_half_copy(self):
        database = self.data / "fixitlab.sqlite3"
        database.write_bytes(b"x" * 100)  # the copy fails on it as it would on a full disk
        with override_settings(DATABASES={"default": {"NAME": database}}, FIXITLAB_APP_VERSION="9.0.0"):
            with self.assertRaises(SystemExit):
                lifecycle.backup_before_upgrade()
        self.assertEqual(list((self.data / "backups").iterdir()), [])
        self.assertNotEqual(config_store.load()["app_version"], "9.0.0")


class WindowsUpdateTests(_Scratch, SimpleTestCase):
    def test_an_installed_windows_app_is_updated_silently_and_restarted(self):
        program = self.data / "FixItLab.exe"
        program.write_bytes(b"x")
        (self.data / "Uninstall FixItLab.exe").write_bytes(b"x")
        installer = self.data / "FixItLab-9.0.0-win-x64.exe"
        env = {"FIXITLAB_APP_EXEC": str(program), "FIXITLAB_APP_PID": "123"}
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(self_update, "verified_download", return_value=(installer, "9.0.0")), \
                mock.patch.object(self_update, "_copy_database") as copy, \
                mock.patch.object(self_update.subprocess, "Popen") as popen, \
                mock.patch.object(self_update.threading, "Timer"), \
                mock.patch.object(self_update.time, "monotonic", side_effect=[0.0] + [100.0] * 9), \
                mock.patch.object(self_update, "_applying", threading.Lock()):
            self.assertEqual(self_update.apply_update(), {"restarting": True, "version": "9.0.0"})
        # The helper never said it was ready here, so the installer is started directly.
        self.assertEqual(popen.call_args.args[0], [str(installer), "/S", "--updated", "--force-run"])
        copy.assert_called_once()


class UiStateTests(_Scratch, TestCase):
    def test_preferences_are_kept_and_bad_ones_refused(self):
        url = "/api/desktop/ui-state/"
        self.assertEqual(self.client.get(url).json(), {"rev": 0, "values": {}})
        saved = self.client.put(url, json.dumps({"values": {"theme": "dark"}}), content_type="application/json")
        self.assertEqual(saved.json(), {"rev": 1})
        self.assertEqual(self.client.get(url).json(), {"rev": 1, "values": {"theme": "dark"}})
        for bad in ({"values": {"a": 1}}, {"values": "x"}, {"values": {"a": "x" * 3_000_000}}):
            response = self.client.put(url, json.dumps(bad), content_type="application/json")
            self.assertEqual(response.status_code, 400)


class WorkspaceTests(_Scratch, TestCase):
    def _post(self, url, body):
        return self.client.post(url, json.dumps(body), content_type="application/json")

    def test_create_edit_export_and_delete(self):
        made = self._post("/api/desktop/workspaces/", {"name": "My Linux notes"}).json()
        url = f"/api/desktop/workspaces/{made['id']}/"
        self.assertTrue(Path(made["path"]).is_relative_to(self.data))
        edited = self.client.patch(url, json.dumps({"name": "Renamed", "notes": "n"}), content_type="application/json")
        self.assertEqual((edited.json()["name"], edited.json()["notes"]), ("Renamed", "n"))

        lab = _lab(status="COMPLETED", validation_passed=True, simulation_snapshot={
            "ide_draft": {"files": {"main.py": "print(1)", "../../escape.py": "x"}},
            "vfs": {"/etc/fstab": {"type": "file", "content": "fstab"}, "/proc/cpuinfo": {"type": "file", "content": "c"},
                    "/home/user/../../../../x": {"type": "file", "content": "y"}, "/root": {"type": "dir"}}})
        result = self._post(url + "export-lab/", {"session_id": str(lab.id)})
        self.assertEqual(result.status_code, 201, result.content)
        folder = Path(made["path"]) / result.json()["folder"]
        self.assertEqual((folder / "code" / "main.py").read_text(), "print(1)")
        self.assertEqual((folder / "machine" / "etc" / "fstab").read_text(), "fstab")
        self.assertIn("Solved: yes", (folder / "README.md").read_text())
        written = [p.resolve() for p in self.data.rglob("*") if p.is_file()]
        self.assertTrue(all(p.is_relative_to(self.data.resolve()) for p in written))
        self.assertTrue((folder / "code" / "escape.py").is_file(), "kept inside the export folder")
        self.assertFalse((folder / "machine" / "proc").exists())

        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get("/api/desktop/workspaces/").json()["workspaces"], [])

    def test_bad_requests_are_refused(self):
        self.assertEqual(self._post("/api/desktop/workspaces/", {"name": "  "}).status_code, 400)
        for bad in ("..", "nope", "a%2F..%2Fb"):
            self.assertEqual(self.client.delete(f"/api/desktop/workspaces/{bad}/").status_code, 404, bad)
        made = workspaces.create("w")
        response = self._post(f"/api/desktop/workspaces/{made['id']}/export-lab/", {"session_id": "not-a-uuid"})
        self.assertEqual(response.status_code, 404)


class ShellLogDiagnosticsTests(_Scratch, SimpleTestCase):
    def test_window_errors_and_the_startup_time_are_included(self):
        logs = self.data / "logs"
        logs.mkdir()
        (logs / "shell.log").write_text(
            "2026-12-25 10:00:00,000 INFO startup: ready in 2100 ms\n"
            "2026-12-25 10:00:01,000 ERROR window crashed (oom) for a@b.com\n")
        self.assertEqual(diagnostics.recent_errors(), ["2026-12-25 10:00:01,000 ERROR window crashed (oom) for [email]"])
        self.assertEqual(diagnostics.startup_line(), "ready in 2100 ms")
