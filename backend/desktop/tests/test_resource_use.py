"""Idle memory is given back, expired files do not pile up, and a start without migrations skips them."""
import json
import os
import tempfile
import time
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.interviews.services import local_whisper
from apps.interviews.services.speech import asr_indic, tts
from apps.labs import playground_engine
from apps.labs.provisioner.simulation import shell as sim_shell
from apps.question_bank.models import Scenario, Technology
from common import wasm_sandbox
from desktop import housekeeping, run_server
from desktop.file_cache import LockedFileCache
from desktop.local_user import ensure_local_user


class ModelReleaseTests(SimpleTestCase):
    def test_an_idle_model_is_unloaded_and_a_used_one_kept(self):
        with mock.patch.object(local_whisper, "_model", object()), \
                mock.patch.object(local_whisper, "_last_used", time.monotonic()):
            self.assertFalse(local_whisper.release_idle(600))
            self.assertIsNotNone(local_whisper._model)
            self.assertTrue(local_whisper.release_idle(0))
            self.assertIsNone(local_whisper._model)

    def test_a_model_in_use_is_left_alone(self):
        with mock.patch.object(local_whisper, "_model", object()), mock.patch.object(local_whisper, "_last_used", 0.0):
            with local_whisper._lock:
                self.assertFalse(local_whisper.release_idle(0))
            self.assertIsNotNone(local_whisper._model)

    def test_voices_recognisers_and_clips_are_dropped(self):
        with mock.patch.dict(asr_indic._models, {"hi": object()}), mock.patch.dict(tts._sessions, {"v": object()}), \
                mock.patch.dict(tts._cache, {("en", "f", "x"): b"wav"}), \
                mock.patch.object(asr_indic, "_last_used", 0.0), mock.patch.object(tts, "_last_used", 0.0):
            self.assertTrue(asr_indic.release_idle(0))
            self.assertTrue(tts.release_idle(0))
            self.assertEqual((asr_indic._models, tts._sessions, len(tts._cache)), ({}, {}, 0))

    def test_no_speech_model_takes_every_core(self):
        with mock.patch("os.cpu_count", return_value=32):
            self.assertEqual(local_whisper.model_threads(), 4)
        with mock.patch("os.cpu_count", return_value=1):
            self.assertEqual(local_whisper.model_threads(), 1)


class HousekeepingTests(SimpleTestCase):
    def test_idle_labs_without_a_terminal_are_dropped(self):
        old = {"last_access": 0, "state": {}, "streams": {}}
        watched = {"last_access": 0, "state": {}, "streams": {"a": mock.Mock()}}
        with mock.patch.dict(sim_shell._SIM_SESSIONS, {"old": old, "watched": watched}, clear=True), \
                mock.patch.object(sim_shell, "_SIM_SOFT_IDLE_SECONDS", 60):
            self.assertEqual(sim_shell.evict_idle_sim_sessions(), 1)
            self.assertEqual(list(sim_shell._SIM_SESSIONS), ["watched"])

    def test_one_failing_step_does_not_stop_the_others(self):
        with mock.patch.object(housekeeping, "_release_models", side_effect=RuntimeError("boom"), __name__="m"), \
                mock.patch.object(playground_engine, "evict_idle") as evicted, self.assertLogs("desktop.housekeeping"):
            housekeeping.run()
        evicted.assert_called_once()


class CachePruneTests(SimpleTestCase):
    def test_only_expired_files_are_removed(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = LockedFileCache(folder, {})
            cache.set("gone", 1, 1)
            cache.set("kept", 2, 600)
            cache.set("forever", 3, None)
            with mock.patch("time.time", return_value=time.time() + 60):
                self.assertEqual(cache.prune_expired(), 1)
            self.assertEqual(len(list(Path(folder).glob("*.djcache"))), 2)
            self.assertEqual((cache.get("kept"), cache.get("forever")), (2, 3))


    def test_a_full_cache_drops_the_oldest_not_a_random_third(self):
        with tempfile.TemporaryDirectory() as folder:
            cache = LockedFileCache(folder, {"OPTIONS": {"MAX_ENTRIES": 4}})
            for number in range(4):
                cache.set(f"k{number}", number, None)
                os.utime(cache._key_to_file(f"k{number}"), (1000 + number, 1000 + number))
            cache.set("new", 4, None)
            self.assertIsNone(cache.get("k0"))
            self.assertEqual([cache.get(k) for k in ("k1", "k2", "k3", "new")], [1, 2, 3, 4])


class ThrottleTests(SimpleTestCase):
    def test_an_ordinary_request_keeps_no_history(self):
        self.assertEqual(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_CLASSES"], [])


class MigrateTests(TestCase):
    def test_nothing_pending_means_no_migrate(self):
        with mock.patch("django.core.management.call_command") as command:
            self.assertFalse(run_server.migrate_if_needed())
        command.assert_not_called()


class CompiledModuleTests(SimpleTestCase):
    def test_copies_for_earlier_versions_are_removed(self):
        def compile_elsewhere(argv, **kwargs):  # the compiler runs in a process of its own
            Path(json.loads(argv[-1])["target"]).write_bytes(b"compiled")

        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "python.wasm").write_bytes(b"module")
            cache = Path(folder, "wasm-cache")
            cache.mkdir()
            (cache / "python-old.cwasm").write_bytes(b"x")
            (cache / "shell-old.cwasm").write_bytes(b"x")
            with mock.patch.dict(os.environ, {"FIXITLAB_DATA_DIR": folder, "FIXITLAB_WASM_DIR": folder}), \
                    mock.patch.object(wasm_sandbox.subprocess, "run", side_effect=compile_elsewhere):
                target = Path(wasm_sandbox._compiled(wasm_sandbox.PYTHON))
            self.assertEqual(sorted(p.name for p in cache.iterdir()), sorted([target.name, "shell-old.cwasm"]))


@override_settings(ROOT_URLCONF="config.urls_desktop")
class CatalogQueryTests(TestCase):
    """Pages the app asks for often do not load whole scenario rows, or one row at a time."""

    @classmethod
    def setUpTestData(cls):
        tech = Technology.objects.create(name="Linux", slug="linux")
        for n in range(3):
            Scenario.objects.create(technology=tech, slug=f"lab-{n}", title=f"Lab {n}", difficulty="easy",
                                    category="c", description="d")

    def test_progress_reads_only_the_columns_it_uses(self):
        client = APIClient()
        client.force_authenticate(ensure_local_user())
        cache.clear()
        with CaptureQueriesContext(connection) as seen:
            response = client.get("/api/progress/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([r["technology_slug"] for r in response.data["recommended_scenarios"]], ["linux"])
        catalog = [q["sql"] for q in seen.captured_queries if '"technology_id" IN (' in q["sql"]]
        self.assertEqual(len(catalog), 1)
        self.assertNotIn("validation_script", catalog[0])
        self.assertFalse([q for q in seen.captured_queries if '"question_bank_scenario"."id" = ' in q["sql"]])
