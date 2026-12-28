"""The graded CI/CD and GitOps workstation terminal, the working copy it shares with the editor, the delivery chain, and change
control on releases, with problem records and the audit trail."""

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from apps.itsm import change as change_control
from apps.itsm import constants as C
from apps.itsm.services import ensure_scenario_ticket, raise_problem, transition_ticket, update_problem
from apps.labs.models import LabSession
from apps.question_bank.models import Scenario, Technology
from apps.vmware_sim import awx_cli, awx_engine as awx
from apps.vmware_sim import cicd_engine as eng
from apps.vmware_sim import cicd_repo as repo

_LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "devops-console-tests"}}
CM = "apps/web-frontend/configmap.yaml"


@override_settings(CACHES=_LOCMEM)
class TerminalTests(SimpleTestCase):
    sid = "term-gitops-config-drift"

    def setUp(self):
        cache.clear()
        eng._ensure(self.sid, "gitops-config-drift")

    def tearDown(self):
        eng.drop_session(self.sid)

    @property
    def state(self):
        return eng._load(self.sid)["state"]

    def cli(self, command, rc=0):
        res = eng.apply_action(self.sid, "cli", {"command": command})
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["rc"], rc, f"{command}: {res['lines']}")
        return "\n".join(res["lines"])

    def test_editor_save_is_seen_by_the_terminal_and_reaches_the_cluster_only_on_push(self):
        text = repo.files_at(self.state["repo"], "main")[CM].replace('"50"', '"200"')
        self.assertTrue(eng.apply_action(self.sid, "write_file", {"branch": "main", "path": CM, "content": text})["ok"])
        self.assertIn('RATE_LIMIT_RPS: "200"', self.cli(f"cat {CM}"))
        self.assertIn(f"modified:   {CM}", self.cli("git status"))
        self.assertIn('+  RATE_LIMIT_RPS: "200"', self.cli("git diff"))
        self.cli('git commit -am "raise the limit"')
        live = lambda: self.state["cluster"]["objects"]["web/ConfigMap/web-frontend-config"]["data"]["RATE_LIMIT_RPS"]
        self.assertEqual(live(), "50")
        self.assertIn("Committed", self.cli("git push"))
        self.assertEqual(live(), "200")
        self.assertEqual(eng.get_state(self.sid)["view"]["cli"]["changes"], {})

    def test_drift_made_with_kubectl_is_audited_and_healed(self):
        self.cli("""kubectl patch configmap web-frontend-config -n web --type merge -p '{"data":{"RATE_LIMIT_RPS":"999"}}'""")
        self.assertEqual(self.state["cluster"]["objects"]["web/ConfigMap/web-frontend-config"]["data"]["RATE_LIMIT_RPS"], "50")
        self.assertIn("web-frontend", self.cli("argocd app list"))

    def test_shell_grammar_and_refusals(self):
        self.assertIn("web-frontend", self.cli("cd apps && ls"))
        self.assertIn("web-frontend", self.cli("kubectl -n web get deployments"))
        self.cli("nonsense", rc=127)
        self.cli("kubectl exec -it x -- sh", rc=1)
        self.cli("cat missing.yaml", rc=1)
        self.assertIn("kind: ConfigMap", self.cli("cat web-frontend/configmap.yaml | grep kind"))

    def test_delivery_chain_follows_every_deployment(self):
        chains = eng.get_state(self.sid)["view"]["delivery"]
        web = next(c for c in chains if c["name"] == "web-frontend")
        self.assertEqual(web["artifact"]["image"], "registry.fixitlab.local/web:1.8.0")
        self.assertIn(web["monitor"]["health"], ("Healthy", "Progressing", "Degraded"))

    def test_release_actions_wait_for_an_approved_change(self):
        cache.set(f"change_gate:{self.sid}", {"required": ["deploy"], "approved": [], "number": "INC1"})
        res = eng.apply_action(self.sid, "save_file", {"branch": "main", "path": CM, "content": "x: 1\n"})
        self.assertFalse(res["ok"])
        self.assertIn("approved change", res["error"])
        self.cli("echo x >> README.md")
        self.cli('git add . && git commit -m "try"')
        self.assertIn("rejected", self.cli("git push", rc=1))
        cache.set(f"change_gate:{self.sid}", {"required": ["deploy"], "approved": ["deploy"], "number": "INC1"})
        self.cli("git push")


@override_settings(CACHES=_LOCMEM)
class AwxWorkingCopyTests(SimpleTestCase):
    sid = "awx-working-copy"

    def setUp(self):
        cache.clear()
        awx._ensure(self.sid, "ans-serial-rolling-health-gate")
        awx.apply_action(self.sid, "login", {})

    def tearDown(self):
        awx.drop_session(self.sid)

    def project(self):
        return awx.get_state(self.sid)["inventory"]["projects"][0]

    def cat(self, path):
        return "\n".join(awx.apply_action(self.sid, "cli", {"command": f"cat {path}"})["lines"])

    def test_editor_and_terminal_share_the_working_copy(self):
        pid = self.project()["id"]
        res = awx.apply_action(self.sid, "cli_write_file", {"project_id": pid, "path": "notes.txt", "content": "from the editor\n"})
        self.assertTrue(res["ok"], res)
        self.assertEqual(self.cat("notes.txt"), "from the editor")
        self.assertEqual(self.project()["working"], {"notes.txt": "from the editor\n"})
        res = awx.apply_action(self.sid, "project_commit_file", {"project_id": pid, "path": "notes.txt", "content": "from the editor\n"})
        self.assertTrue(res["ok"], res)
        self.assertEqual(self.project()["working"], {})
        self.assertEqual(self.project()["pushed"], {"notes.txt": "from the editor\n"})
        self.assertEqual(self.cat("notes.txt"), "from the editor")

    def test_only_real_playbook_runs_count_as_deployments(self):
        self.assertTrue(awx_cli.deploys("ansible-playbook rollout.yml"))
        for line in ("ansible-playbook rollout.yml --check", "ansible-playbook --syntax-check rollout.yml", "ls"):
            self.assertFalse(awx_cli.deploys(line))
        cache.set(f"change_gate:{self.sid}", {"required": ["deploy"], "approved": [], "number": "INC1"})
        res = awx.apply_action(self.sid, "cli", {"command": "ansible-playbook rollout.yml"})
        self.assertFalse(res["ok"])
        self.assertIn("approved change", res["error"])


@override_settings(CACHES=_LOCMEM)
class ReleaseChangeAndProblemTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="rel", email="rel@t.com", password="pass12345")
        tech = Technology.objects.create(name="GitOps ITSM", icon="git-branch")
        self.scenario = Scenario.objects.create(
            title="Promote", slug="itsm-promote", technology=tech, description="Promote through git.", is_active=True, is_free=True,
            itsm_enabled=True, itsm_config={"change_required": ["deploy", "rollback"]})
        self.session = LabSession.objects.create(user=self.user, scenario=self.scenario, status="RUNNING")
        self.incident, _ = ensure_scenario_ticket(self.user, self.scenario, session=self.session)

    def payload(self, plan):
        return {"actions": ["deploy", "rollback"], "justification": "Release 2.5.0 has soaked in staging.", "implementation_plan": plan,
                "backout_plan": "Revert the commit and let Argo CD sync it.", "verification_plan": "Check health and the version.",
                "impact": "checkout users"}

    def test_cab_wants_every_action_in_the_plan_and_the_audit_trail_follows_the_gate(self):
        change = change_control.submit(self.incident, self.payload("Commit the new tag and sync."), user=self.user)
        self.assertEqual(change_control.data_of(change)["stage"], "rejected")
        self.assertIsNotNone(change_control.blocked(self.session.id, "deploy"))
        change = change_control.submit(self.incident, self.payload("Commit the new tag and sync; roll back if unhealthy."), user=self.user)
        change_control.advance(change, "start", user=self.user)
        self.assertIsNone(change_control.blocked(self.session.id, "deploy"))
        self.assertTrue(self.incident.notes.filter(body__startswith="Refused: deploy").exists())
        self.assertTrue(change.notes.filter(body__icontains="under an approved change: deploy").exists())

    def test_problem_record_needs_a_root_cause_and_does_not_block_the_incident(self):
        problem = raise_problem(self.incident, user=self.user)
        self.assertTrue(problem.number.startswith("PRB"))
        with self.assertRaises(ValueError):
            raise_problem(self.incident, user=self.user)
        with self.assertRaises(ValueError):
            update_problem(problem, {"resolve": True}, user=self.user)
        transition_ticket(self.incident, C.STATE_IN_PROGRESS, user=self.user)
        transition_ticket(self.incident, C.STATE_RESOLVED, user=self.user)
        update_problem(problem, {"root_cause": "The image tag was never promoted to prod.",
                                 "permanent_fix": "Promotion is now a reviewed pull request.", "resolve": True}, user=self.user)
        self.assertEqual(problem.state, C.STATE_RESOLVED)
