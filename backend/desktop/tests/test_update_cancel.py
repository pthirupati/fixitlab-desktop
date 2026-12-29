"""A download can be cancelled, is not repeated after a restart, and automatic updates install once."""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings

from desktop import config_store, jobs, self_update, updater


def _wait(job):
    for _ in range(200):
        if job.state != "running":
            return job
        time.sleep(0.01)
    raise AssertionError("job did not finish")


class CancelTests(TestCase):
    def setUp(self):
        jobs.reset()
        self.addCleanup(jobs.reset)

    def test_a_cancelled_job_stops_at_its_next_checkpoint(self):
        def forever(job):
            while True:
                job.checkpoint()
                time.sleep(0.005)

        job = jobs.start("app-download", forever)
        jobs.cancel(job.id)
        self.assertEqual(_wait(job).state, "cancelled")
        self.assertEqual(job.error, "")

    def test_cancelling_an_unknown_job_is_not_an_error_in_the_registry(self):
        self.assertIsNone(jobs.cancel("nope"))


@override_settings(FIXITLAB_APP_VERSION="1.0.0", DATA_DIR=Path(tempfile.mkdtemp(prefix="fxl-upd-")))
class DownloadedTests(TestCase):
    def setUp(self):
        self.name = "FixItLab-2.0.0-linux-x64.AppImage"
        folder = updater.downloads_dir()
        (folder / self.name).write_bytes(b"x")
        (folder / "last.json").write_text(json.dumps({"file": self.name, "version": "2.0.0", "sha256": "0" * 64}))
        for name in (self.name, "last.json", "auto.txt"):
            self.addCleanup((folder / name).unlink, missing_ok=True)

    def test_a_finished_download_is_still_known_after_a_restart(self):
        self.assertEqual(updater.downloaded_version(), "2.0.0")
        (updater.downloads_dir() / self.name).unlink()
        self.assertEqual(updater.downloaded_version(), "")

    def test_automatic_update_is_off_by_default(self):
        with mock.patch.object(self_update, "apply_update") as apply:
            self_update.auto_update_on_start()
        apply.assert_not_called()

    def test_automatic_update_installs_a_version_once(self):
        config_store.save({"auto_update": True})
        self.addCleanup(config_store.save, {"auto_update": False})
        with mock.patch.object(self_update, "install_target", return_value=("linux", updater.downloads_dir())), \
                mock.patch.object(self_update, "failed_version", return_value=""), \
                mock.patch.object(updater, "check", return_value={"app": {"latest": "2.0.0"}}), \
                mock.patch.object(self_update, "apply_update") as apply:
            self_update.auto_update_on_start()
            self_update.auto_update_on_start()
        apply.assert_called_once_with()


class AutoFetchTests(TestCase):
    """A check made while the app is open downloads what it found, only with the switch on."""

    RES = {"app": {"update_available": True, "download_url": "https://example.invalid/x", "latest": "2.0.0"},
           "packs": [{"id": "old", "update_available": False, "compatible": True},
                     {"id": "new", "update_available": True, "compatible": True}]}

    def setUp(self):
        jobs.reset()
        self.addCleanup(jobs.reset)

    def _fetch(self, on, res=None):
        with mock.patch.object(config_store, "load", return_value={"auto_update": on}), \
                mock.patch.object(updater, "downloaded_version", return_value=""), \
                mock.patch.object(jobs, "start") as start:
            self_update.auto_fetch(res or self.RES)
        return [c.args[0] for c in start.call_args_list]

    def test_nothing_starts_with_the_switch_off_or_offline(self):
        self.assertEqual(self._fetch(False), [])
        self.assertEqual(self._fetch(True, {**self.RES, "offline": True}), [])

    def test_the_app_and_the_new_pack_are_fetched(self):
        self.assertEqual(self._fetch(True), ["app-download", "pack-install"])

    def test_a_cancelled_download_is_not_started_again(self):
        def stop(job):
            raise jobs.Cancelled()

        _wait(jobs.start("app-download", stop))
        self.assertEqual(self._fetch(True), ["pack-install"])
