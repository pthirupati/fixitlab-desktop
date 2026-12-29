"""Recorded audit of the simulator views (/api/vmware/): who may reach a session, what a malformed request gets, and
which simulator modules can execute anything.

Execution: the simulators are in-process models. Learner code in coding labs is run by apps.labs.code_exec (reached
through secops_sandbox); that sandbox is outside this audit.
"""
import ast
import re
import uuid
from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

from apps.labs.models import LabSession
from apps.question_bank.models import Scenario, Technology
from apps.vmware_sim import urls as sim_urls

User = get_user_model()
PACKAGE = Path(sim_urls.__file__).resolve().parent


def session_routes(session_id):
    for pattern in sim_urls.urlpatterns:
        route = str(pattern.pattern)
        if "<uuid:session_id>" in route:
            yield "/api/vmware/" + route.replace("<uuid:session_id>", str(session_id))


class SessionOwnershipTests(TestCase):
    def setUp(self):
        tech, _ = Technology.objects.get_or_create(slug="linux", defaults={"name": "Linux", "price": 0, "is_free": True})
        scenario = Scenario.objects.create(
            slug="audit-lab", title="Audit", technology=tech, lab_mode="simulation", simulation_type="linux",
            is_active=True, is_free=True, description="d", objectives=["x"], time_limit=600, max_score=100)
        self.owner = self._user("owner")
        self.session = LabSession.objects.create(user=self.owner, scenario=scenario, status="RUNNING",
                                                 provider="simulation", container_id="sim-audit", duration_limit=600)

    def _user(self, name):
        # Staff, so a refusal below is about ownership and not about a subscription.
        return User.objects.create_user(username=name, email=f"{name}@example.com", password="testpass123", is_staff=True)

    def _call(self, client, url):
        if url.endswith(("/action/", "/release/")):
            return client.post(url, {"action": "x", "payload": {}}, format="json")
        return client.get(url)

    def test_the_audit_covers_the_routes(self):
        self.assertGreaterEqual(len(list(session_routes(self.session.id))), 88)

    def test_another_user_and_an_unknown_session_are_refused_everywhere(self):
        client = APIClient()
        client.force_authenticate(user=self._user("intruder"))
        for session_id in (self.session.id, uuid.uuid4()):
            for url in session_routes(session_id):
                with self.subTest(url=url):
                    self.assertIn(self._call(client, url).status_code, (400, 403, 404))

    def test_anonymous_is_refused_everywhere(self):
        client = APIClient()
        for url in session_routes(self.session.id):
            with self.subTest(url=url):
                self.assertIn(self._call(client, url).status_code, (401, 403))

    def test_malformed_action_bodies_get_400(self):
        client = APIClient()
        client.force_authenticate(user=self.owner)
        for kind in ("aiml", "baremetal", "datacenter", "k8s"):
            url = f"/api/vmware/{kind}/sessions/{self.session.id}/action/"
            for body in ([1, 2], {"action": ["a"]}, {"action": "x", "payload": "text"}, {"action": "x", "scenario": ["s"]}):
                with self.subTest(kind=kind, body=body):
                    self.assertEqual(client.post(url, body, format="json").status_code, 400)


class ExecutionSafetyTests(SimpleTestCase):
    # module -> why it may call eval/exec
    ALLOWED = {
        "k8s_simllm.py": "exec of a constant module source kept in the file",
        "secops_pipeline.py": "eval of a workflow expression: fixed character set, no dunders, no .format, no builtins",
    }

    def test_no_simulator_module_spawns_processes_or_evaluates_input(self):
        banned = {"subprocess", "pty", "multiprocessing", "ctypes", "pickle", "marshal"}
        found = set()
        for path in PACKAGE.rglob("*.py"):
            if "tests" in path.parts:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [a.name for a in node.names] + [getattr(node, "module", None) or ""]
                    self.assertFalse(banned & {n.split(".")[0] for n in names}, f"{path.name} imports {names}")
                if isinstance(node, ast.Call):
                    f = node.func
                    if isinstance(f, ast.Name) and f.id in ("eval", "exec"):
                        found.add(path.name)
                    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "os":
                        self.assertFalse(re.match(r"system|popen|exec|spawn|fork", f.attr), f"{path.name} calls os.{f.attr}")
        self.assertEqual(found - set(self.ALLOWED), set())

    def test_workflow_expressions_cannot_reach_attributes_through_format(self):
        from apps.vmware_sim.secops_pipeline import eval_expr

        self.assertFalse(eval_expr("'{0}'.format(always)", {}))
        self.assertTrue(eval_expr("startsWith(format('refs/heads/main'), 'refs/')", {}))
