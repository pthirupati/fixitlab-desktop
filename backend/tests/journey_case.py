"""The learner's path through the product's own HTTP routes, shared by the journey and recovery tests.

Not collected by itself. `restart()` drops everything a restart of the engine would drop: the cache and the
in-process lab engines. What is left is the database, which is what a learner finds the next morning.
"""
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation import shell
from apps.progress.models import UserScenarioProgress
from apps.question_bank.models import Scenario
from apps.tutorials import lesson_runtime
from desktop.local_user import ensure_local_user

ROOT = Path(settings.BASE_DIR).parent
LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "journeys"}}


def restart() -> None:
    cache.clear()
    with shell._SIM_LOCK:
        shell._SIM_SESSIONS.clear()
    lesson_runtime._slots.clear()


@override_settings(CACHES=LOCMEM, SANDBOX_DOCKER=False)
class JourneyCase(TestCase):
    TECHNOLOGIES = ""  # scenario folders to seed, comma separated

    @classmethod
    def setUpTestData(cls):
        if cls.TECHNOLOGIES:
            call_command("seed_scenarios", dir=str(ROOT / "scenarios"), technologies=cls.TECHNOLOGIES, verbosity=0)

    def setUp(self):
        restart()
        self.addCleanup(restart)
        self.user = ensure_local_user()
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def post(self, url, data=None, status=200):
        response = self.client.post(url, data or {}, format="json")
        self.assertIn(response.status_code, (status,) if isinstance(status, int) else status,
                      f"{url}: {getattr(response, 'data', response.content)}")
        return response.data

    def get(self, url, status=200):
        response = self.client.get(url)
        self.assertEqual(response.status_code, status, f"{url}: {getattr(response, 'data', response.content)}")
        return response.data

    # ── labs ──
    def start_lab(self, slug: str) -> str:
        scenario = Scenario.objects.get(slug=slug)
        self.post(f"/api/labs/{scenario.pk}/start/", status=(200, 201))
        session = LabSession.objects.filter(user=self.user, scenario=scenario).order_by("-started_at").first()
        self.assertEqual(session.status, "RUNNING", session.status)
        return str(session.id)

    def check(self, sid: str, passed: bool) -> dict:
        result = self.post(f"/api/labs/{sid}/validate/")
        self.assertEqual(bool(result.get("passed")), passed, result)
        return result

    def stop_lab(self, sid: str) -> None:
        self.post(f"/api/labs/{sid}/stop/")

    def assert_solved(self, slug: str) -> None:
        """A passed check is recorded as solved once the learner closes the lab's ticket, so close it."""
        session = LabSession.objects.filter(
            user=self.user, scenario__slug=slug, validation_passed=True).order_by("-started_at").first()
        self.assertIsNotNone(session, slug)
        self.assertTrue(session.jira_issue_key, slug)
        self.post(f"/api/jira/issues/{session.jira_issue_key}/transition/", {"status": "Done"})
        progress = UserScenarioProgress.objects.get(user=self.user, scenario__slug=slug)
        self.assertTrue(progress.completed, slug)
        self.assertGreater(progress.best_score, 0, slug)

    # ── consoles ──
    def console(self, name: str, sid: str) -> str:
        return f"/api/vmware/{name}/sessions/{sid}/" if name else f"/api/vmware/sessions/{sid}/"

    def act(self, name: str, sid: str, action: str, payload: dict | None = None) -> dict:
        return self.post(self.console(name, sid) + "action/", {"action": action, "payload": payload or {}})

    def terminal(self, sid: str, line: str, expect: int = 0) -> str:
        """A command typed in a Kubernetes lab's terminal."""
        result = self.act("k8s", sid, "kubectl", {"line": line})
        self.assertEqual(result["exit_code"], expect, f"{line!r}: {result['output']}")
        return result["output"]

    def save_file(self, sid: str, name: str, text: str) -> None:
        self.act("k8s", sid, "save_manifest", {"name": name, "text": text})

    # ── the learner's own cluster ──
    def workspace(self, action: str, **payload) -> dict:
        return self.post("/api/vmware/k8s/workspace/action/", {"action": action, "payload": payload})

    def sh(self, line: str, expect: int = 0) -> str:
        result = self.workspace("kubectl", line=line)
        self.assertEqual(result["exit_code"], expect, f"{line!r}: {result['output']}")
        return result["output"]

    def settle(self, times: int = 6) -> dict:
        for _ in range(times):
            state = self.get("/api/vmware/k8s/workspace/")
        return state

    def browse(self, url: str) -> dict:
        page = self.workspace("http_request", url=url)["page"]
        self.assertTrue(page["ok"], page)
        return page

    def external_address(self, service: str) -> str:
        found = next(s for s in self.settle()["cluster"]["services"] if s["name"] == service)
        return found["externalIP"]
