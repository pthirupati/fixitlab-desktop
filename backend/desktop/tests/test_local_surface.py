"""Hosted-product routes are not served by the local engine."""
import tempfile
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import Resolver404, resolve

from apps.question_bank.models import Scenario, Technology
from apps.question_bank.technology_catalog import sync_tutorial_scenario_links
from apps.tutorials.models import Tutorial
from config import settings_desktop
from desktop.local_user import ensure_local_user
from desktop.scheduler import SKIP_TASKS, STARTUP_TASKS, DesktopScheduler


@override_settings(ROOT_URLCONF="config.urls_desktop")
class ServerOnlyRoutesTests(SimpleTestCase):
    def test_server_only_routes_are_gone(self):
        for path in ("/django-admin/", "/api/admin/users/", "/api/admin/env-secrets/", "/api/billing/checkout/",
                     "/api/billing/webhook/stripe/", "/api/org/", "/api/community/threads/", "/api/auth/login/",
                     "/api/auth/register/", "/api/auth/forgot-password/", "/api/auth/social/github/",
                     "/api/schema/", "/api/contact/", "/api/sales/inquiry/"):
            try:
                match = resolve(path)
            except Resolver404:
                continue
            self.fail(f"{path} is still routed to {match.func}")

    def test_routes_the_app_uses_are_kept(self):
        for path in ("/api/desktop/status/", "/api/auth/profile/", "/api/auth/refresh/", "/api/auth/logout/",
                     "/api/billing/subscriptions/", "/api/account/notes/", "/api/scenarios/", "/api/notifications/",
                     "/api/support/chat/", "/api/interviews/profile/", "/api/jira/tickets/"):
            self.assertTrue(resolve(path))


class MaintenanceTests(TestCase):
    def test_overdue_cleanups_run_at_startup_and_server_jobs_do_not(self):
        scheduler = DesktopScheduler()
        with mock.patch.object(scheduler._pool, "submit") as submit:
            ran = scheduler.run_startup_tasks()
        self.assertEqual(set(ran), set(STARTUP_TASKS))
        self.assertEqual(submit.call_count, len(ran))
        self.assertFalse(SKIP_TASKS & set(scheduler.task_names))

    def test_sync_keeps_an_authored_lab_link(self):
        tech = Technology.objects.create(name="Linux", slug="linux")
        Scenario.objects.create(title="Chosen", slug="chosen-lab", technology=tech, is_active=True)
        t = Tutorial.objects.create(title="T", slug="t", topic="linux", module_order=1, scenario_slug="chosen-lab")
        with mock.patch("apps.question_bank.technology_catalog.resolve_module_scenario_slug", return_value="other"):
            sync_tutorial_scenario_links()
        t.refresh_from_db()
        self.assertEqual(t.scenario_slug, "chosen-lab")


class LabHistoryTests(TestCase):
    def test_non_numeric_page_is_not_an_error(self):
        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(ensure_local_user())
        self.assertEqual(client.get("/api/labs/history/?page=abc").status_code, 200)


class InheritedEnvironmentTests(SimpleTestCase):
    def test_another_projects_credentials_are_dropped(self):
        env = {"SENTRY_DSN": "x", "SENDGRID_API_KEY": "x", "AWS_SECRET_ACCESS_KEY": "x", "CORS_ALLOWED_ORIGINS": "x",
               "DJANGO_DEBUG": "true", "DJANGO_SETTINGS_MODULE": "x", "PATH": "/bin", "FIXITLAB_DATA_DIR": "/d",
               "FIXITLAB_LAUNCH_TOKEN": "t", "OLLAMA_URL": "u"}
        settings_desktop._drop_server_env(env)
        self.assertEqual(set(env), {"DJANGO_SETTINGS_MODULE", "PATH", "FIXITLAB_DATA_DIR", "FIXITLAB_LAUNCH_TOKEN", "OLLAMA_URL"})


@override_settings(ROOT_URLCONF="config.urls_desktop")
class HostileBackupTests(TestCase):
    def test_unstorable_values_are_refused_without_a_server_error(self):
        head = '{"format":"fixitlab-desktop-backup","version":1,'
        note = '"notes":[{"id":"00000000-0000-0000-0000-000000000001","title":"\\ud800"}]}'
        for body in (head + note, head + '"preferences":{"a":' + "[" * 1500 + "]" * 1500 + "}}",
                     head + '"preferences":{"a":' + "[" * 200_000 + "]" * 200_000 + "}}"):
            r = self.client.post("/api/desktop/backup/", body, content_type="application/json", HTTP_HOST="127.0.0.1")
            self.assertEqual(r.status_code, 400, body[:80])


@override_settings(ROOT_URLCONF="config.urls_desktop")
class SandboxedFrameTests(SimpleTestCase):
    """Learner code runs in a frame with an opaque origin (frontend utils/ide/isolatedRunner.js)."""

    def test_an_opaque_origin_may_not_use_the_api_even_with_the_token(self):
        with mock.patch.dict("os.environ", {"FIXITLAB_LAUNCH_TOKEN": "t"}):
            for extra in ({"HTTP_ORIGIN": "null"}, {"HTTP_SEC_FETCH_SITE": "cross-site"}):
                for method, path in (("get", "/api/desktop/status/"), ("get", "/api/desktop/backup/"),
                                     ("post", "/api/desktop/shutdown/")):
                    r = getattr(self.client, method)(path, HTTP_HOST="127.0.0.1", HTTP_X_FIXITLAB_TOKEN="t", **extra)
                    self.assertEqual(r.status_code, 403, (path, extra))

    def test_the_python_runtime_alone_is_readable_from_the_sandbox(self):
        with tempfile.TemporaryDirectory() as dist:
            for name in ("index.html", "pyodide/pyodide.js", "assets/app.js"):
                Path(dist, name).parent.mkdir(exist_ok=True)
                Path(dist, name).write_text("x")
            with override_settings(FRONTEND_DIST_DIR=dist):
                allowed = self.client.get("/pyodide/pyodide.js", HTTP_HOST="127.0.0.1", HTTP_ORIGIN="null")
                other = self.client.get("/assets/app.js", HTTP_HOST="127.0.0.1", HTTP_ORIGIN="null")
                allowed.close()
                other.close()  # Windows cannot remove a folder while its files are open
        self.assertEqual(allowed["Access-Control-Allow-Origin"], "*")
        self.assertFalse(other.has_header("Access-Control-Allow-Origin"))
