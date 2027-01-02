import sys
import unittest
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from desktop import config_store, runtime
from desktop.local_user import LOCAL_USERNAME, ensure_local_user
from desktop.scheduler import DesktopScheduler, SKIP_TASKS
from desktop import system_probe
from desktop.system_probe import recommend

_TMP = tempfile.mkdtemp(prefix="fxl-test-")


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


@override_settings(ROOT_URLCONF="config.urls_desktop", DATA_DIR=Path(_TMP), LAB_RUNTIME="auto")
class DesktopBase(TestCase):
    def setUp(self):
        runtime.reset_cache()
        cfg = Path(_TMP) / "config.json"
        if cfg.exists():
            cfg.unlink()


class RecommendTests(TestCase):
    def test_docker_is_never_recommended(self):
        for ram in (16.0, 6.0, 3.0, None):
            self.assertEqual(recommend(ram)["lab_runtime"], "simulation", ram)

    def test_model_follows_memory(self):
        r = recommend(16.0, "apple")
        self.assertEqual(r["ollama_model"], "gemma3:4b")
        self.assertIn("Gemma Terms of Use", r["ollama_reason"])
        self.assertEqual(recommend(7.7)["ollama_model"], "qwen2.5:1.5b")  # an 8 GB laptop
        self.assertTrue(recommend(7.7)["local_ai_by_default"])
        self.assertFalse(recommend(6.0)["local_ai_by_default"])
        self.assertEqual(recommend(6.0)["ollama_model"], "qwen2.5:1.5b")
        for ram in (3.0, None):
            self.assertEqual(recommend(ram, "nvidia")["ollama_model"], "")

    def test_gemma_needs_a_graphics_processor_as_well_as_memory(self):
        r = recommend(32.0)
        self.assertEqual(r["ollama_model"], "qwen2.5:1.5b")
        self.assertTrue(r["local_ai_by_default"])
        self.assertIn("no usable graphics processor", r["ollama_reason"])
        self.assertEqual(recommend(8.0, "nvidia")["ollama_model"], "qwen2.5:1.5b")  # a GPU, short of memory

    def test_which_graphics_processors_count(self):
        def found(platform_name, machine="x86_64", smi=None, amd=False):
            run = mock.Mock(return_value=mock.Mock(returncode=0, stdout=smi or ""))
            system_probe._gpu.cache_clear()
            with mock.patch.object(system_probe.sys, "platform", platform_name), \
                    mock.patch("platform.machine", return_value=machine), \
                    mock.patch.object(system_probe.shutil, "which", return_value="nvidia-smi" if smi else None), \
                    mock.patch.object(system_probe.subprocess, "run", run), \
                    mock.patch.object(system_probe, "_amd_usable", return_value=amd):
                return system_probe.gpu()

        self.addCleanup(system_probe._gpu.cache_clear)
        self.assertEqual(found("darwin", "arm64"), "apple")
        self.assertEqual(found("darwin", "x86_64"), "")
        self.assertEqual(found("linux", smi="8188\n"), "nvidia")
        self.assertEqual(found("win32", "AMD64", smi="2048\n"), "")  # too little graphics memory
        self.assertEqual(found("linux", amd=True), "amd")
        self.assertEqual(found("linux"), "")


class ConfigStoreTests(DesktopBase):
    def test_defaults_then_roundtrip(self):
        self.assertFalse(config_store.load()["setup_complete"])
        config_store.save({"setup_complete": True, "ollama_model": "qwen2.5:1.5b"})
        cfg = config_store.load()
        self.assertTrue(cfg["setup_complete"])
        self.assertEqual(cfg["ollama_model"], "qwen2.5:1.5b")

    def test_rejects_bad_values_and_ignores_unknown_keys(self):
        with self.assertRaises(ValueError):
            config_store.save({"lab_runtime": "kubernetes"})
        with self.assertRaises(ValueError):
            config_store.save({"setup_complete": "yes"})
        config_store.save({"evil": "x"})
        self.assertNotIn("evil", config_store.load())

    def test_corrupt_file_falls_back_to_defaults(self):
        (Path(_TMP) / "config.json").write_text("{not json")
        self.assertEqual(config_store.load(), config_store.DEFAULTS)


class LocalUserTests(DesktopBase):
    def test_idempotent_and_unlimited(self):
        from apps.billing.services import can_start_lab, get_user_plan_info
        from apps.billing.subscription_utils import user_has_complimentary_access

        a, b = ensure_local_user(), ensure_local_user()
        self.assertEqual(a.pk, b.pk)
        self.assertEqual(a.username, LOCAL_USERNAME)
        self.assertFalse(a.has_usable_password())
        self.assertFalse(a.is_staff or a.is_superuser)
        self.assertTrue(user_has_complimentary_access(a))
        self.assertTrue(can_start_lab(a, labs_started_today=10_000))
        self.assertEqual(get_user_plan_info(a)["plan"]["code"], "complimentary")


class ApiTests(DesktopBase):
    def test_session_signs_in_and_token_works(self):
        c = APIClient()
        r = c.post("/api/desktop/session/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIn("access_token", r.cookies)
        self.assertEqual(r.json()["user"]["username"], LOCAL_USERNAME)
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.json()['access']}")
        me = c.get("/api/auth/profile/")
        self.assertEqual(me.status_code, 200, me.content)

    def test_non_loopback_is_refused(self):
        c = APIClient(REMOTE_ADDR="203.0.113.9")
        for method, url in [("post", "/api/desktop/session/"), ("get", "/api/desktop/status/"),
                            ("get", "/api/desktop/probe/"), ("post", "/api/desktop/setup/")]:
            self.assertEqual(getattr(c, method)(url).status_code, 403, url)

    def test_forwarded_for_header_cannot_spoof_loopback(self):
        c = APIClient(REMOTE_ADDR="203.0.113.9", HTTP_X_FORWARDED_FOR="127.0.0.1")
        self.assertEqual(c.post("/api/desktop/session/").status_code, 403)

    def test_status_and_setup_roundtrip(self):
        c = APIClient()
        self.assertFalse(c.get("/api/desktop/status/").json()["setup_complete"])
        r = c.post("/api/desktop/setup/", {"setup_complete": True, "lab_runtime": "simulation"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["effective_lab_runtime"], "simulation")
        self.assertTrue(c.get("/api/desktop/status/").json()["setup_complete"])
        bad = c.post("/api/desktop/setup/", {"lab_runtime": "nope"}, format="json")
        self.assertEqual(bad.status_code, 400)

    def test_probe_shape(self):
        data = APIClient().get("/api/desktop/probe/").json()
        for key in ("os", "cpu_count", "ram_gb", "docker", "ollama", "recommended"):
            self.assertIn(key, data)


class RuntimeTests(DesktopBase):
    def test_simulation_choice_never_touches_docker(self):
        config_store.save({"lab_runtime": "simulation"})
        with mock.patch("desktop.system_probe._docker", side_effect=AssertionError("probed")):
            self.assertEqual(runtime.resolve_lab_runtime(), "simulation")

    def test_a_saved_docker_or_auto_choice_means_the_simulator(self):
        for choice in ("auto", "docker"):
            config_store.save({"lab_runtime": choice})
            with mock.patch("desktop.system_probe._docker", side_effect=AssertionError("probed")):
                self.assertEqual(runtime.resolve_lab_runtime(), "simulation")

    @override_settings(LAB_RUNTIME="docker")
    def test_a_developer_can_still_ask_for_docker(self):
        with mock.patch("desktop.system_probe._docker", return_value={"running": True}):
            self.assertEqual(runtime.resolve_lab_runtime(), "docker")
        runtime.reset_cache()
        with mock.patch("desktop.system_probe._docker", return_value={"running": False}):
            self.assertEqual(runtime.resolve_lab_runtime(), "simulation")
        runtime.reset_cache()

    @override_settings(DESKTOP_MODE=True, LAB_RUNTIME="simulation")
    def test_factory_routes_docker_requests_to_simulation(self):
        from apps.labs.provisioner import get_provisioner
        from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner

        self.assertIsInstance(get_provisioner("docker"), SimulationProvisioner)

    @override_settings(DESKTOP_MODE=True)
    def test_factory_never_uses_a_cloud_provider_on_desktop(self):
        from apps.labs.provisioner import get_provisioner
        from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner

        for provider in ("aws_ec2", "digitalocean"):
            self.assertIsInstance(get_provisioner(provider), SimulationProvisioner)

    @unittest.skipIf(sys.platform == "win32", "docker SDK needs AF_UNIX; server-mode only")
    @override_settings(DESKTOP_MODE=False)
    def test_factory_unchanged_on_server(self):
        from apps.labs.provisioner import get_provisioner
        from apps.labs.provisioner.docker_provisioner import DockerProvisioner

        with mock.patch("docker.DockerClient"):  # no daemon needed to check routing
            self.assertIsInstance(get_provisioner("docker"), DockerProvisioner)


class SchedulerTests(DesktopBase):
    SCHEDULE = {
        "fast": {"task": "t.fast", "schedule": 1.0},
        "slow": {"task": "t.slow", "schedule": 3600.0},
        "skipped": {"task": "celery_app.tasks.send_marketing_nurture_emails", "schedule": 1.0},
    }

    def _sched(self):
        s = DesktopScheduler(self.SCHEDULE)
        s._pool = mock.Mock()
        return s

    def test_skips_server_only_jobs(self):
        self.assertNotIn("celery_app.tasks.send_marketing_nurture_emails", self._sched().task_names)
        self.assertIn("celery_app.tasks.send_marketing_nurture_emails", SKIP_TASKS)

    def test_nothing_fires_in_a_burst_at_startup(self):
        self.assertEqual(self._sched().tick(), [])

    def test_only_due_jobs_fire(self):
        s = self._sched()
        past = datetime.now(timezone.utc) - timedelta(seconds=30)
        for e in s._entries.values():
            e["last_run"] = past
        self.assertEqual(s.tick(), ["t.fast"])  # 1s job is due; 3600s job is not
        self.assertEqual(s.tick(), [])          # and it does not refire immediately

    def test_real_schedule_loads(self):
        names = DesktopScheduler().task_names
        self.assertIn("celery_app.tasks.cleanup_expired_labs", names)
        self.assertNotIn("billing.fail_stuck_payment_transactions", names)

    def test_task_failure_is_contained(self):
        s = DesktopScheduler(self.SCHEDULE)
        s._run_task("does.not.exist")  # must log, not raise


class SpaTests(DesktopBase):
    def setUp(self):
        super().setUp()
        self.dist = Path(tempfile.mkdtemp(prefix="fxl-dist-"))
        (self.dist / "assets").mkdir()
        (self.dist / "index.html").write_text("<!doctype html><title>app</title>")
        (self.dist / "assets" / "app-abc.js").write_text("console.log(1)")
        (self.dist / "assets" / "m.wasm").write_bytes(b"\0asm")
        self.addCleanup(shutil.rmtree, self.dist, True)

    def _get(self, url):
        with override_settings(FRONTEND_DIST_DIR=str(self.dist)):
            return APIClient().get(url)

    def test_client_routes_get_the_app_shell_uncached(self):
        for url in ("/", "/dashboard", "/lab/123", "/technologies/linux"):
            r = self._get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertIn(b"<title>app</title>", b"".join(r.streaming_content), url)
            self.assertIn("no-cache", r["Cache-Control"])

    def test_hashed_assets_are_immutable_and_wasm_has_right_type(self):
        r = self._get("/assets/app-abc.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("immutable", r["Cache-Control"])
        self.assertIn("javascript", r["Content-Type"])
        self.assertEqual(self._get("/assets/m.wasm")["Content-Type"], "application/wasm")

    def test_missing_asset_is_404_not_html(self):
        self.assertEqual(self._get("/assets/gone-123.js").status_code, 404)

    def test_traversal_is_blocked(self):
        (self.dist.parent / "secret.txt").write_text("nope")
        self.addCleanup((self.dist.parent / "secret.txt").unlink)
        for url in ("/..%2fsecret.txt", "/assets/..%2f..%2fsecret.txt", "/%2e%2e/secret.txt"):
            self.assertNotEqual(self._get(url).status_code, 200, url)

    def test_api_routes_are_not_swallowed(self):
        self.assertEqual(self._get("/api/desktop/status/").status_code, 200)
        self.assertEqual(self._get("/api/health/").status_code, 200)

    def test_helpful_message_when_frontend_not_built(self):
        with override_settings(FRONTEND_DIST_DIR=str(self.dist / "nope")):
            r = APIClient().get("/dashboard")
        self.assertEqual(r.status_code, 503)
