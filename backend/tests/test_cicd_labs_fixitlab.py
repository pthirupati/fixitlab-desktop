"""Graded DevOps / GitOps labs around the FixItLab support assistant (apps/vmware_sim/cicd_labs_fixitlab.py)."""

from __future__ import annotations

from django.test import SimpleTestCase

from apps.vmware_sim import cicd_engine as eng
from apps.vmware_sim import cicd_labs as cl
from tests.test_cicd_labs import LabCase

WF = ".github/workflows/release.yml"
FIXITLAB = ["devops-supportbot-eval-gate", "devops-supportbot-change-approval", "gitops-supportbot-wrong-overlay"]


class Registry(SimpleTestCase):
    def test_untouched_labs_fail_and_have_tasks_and_constraints(self):
        for slug in FIXITLAB:
            sid = f"fx-untouched-{slug}"
            eng.drop_session(sid)
            eng._ensure(sid, slug)
            ok, msg = eng.validate_cicd_lab(sid, slug)
            self.assertFalse(ok, slug)
            self.assertTrue(msg, slug)
            self.assertFalse(eng.lab_task_results(sid, slug)[-1]["done"], slug)
            self.assertGreaterEqual(len(cl.LABS.labs[slug]["tasks"]), 3, slug)
            self.assertTrue(cl.LABS.labs[slug]["constraints"], slug)
            eng.drop_session(sid)


class EvalGate(LabCase):
    slug = "devops-supportbot-eval-gate"

    def gate(self):
        self.edit(WF, 'run: npm test || echo "evals are advisory for now"', "run: npm test")
        self.edit(WF, "  build:\n    runs-on", "  build:\n    needs: evals\n    runs-on")

    def test_fix_passes(self):
        self.gate()
        self.assertFails()
        self.commit("config/retrieval.json", '{\n  "topK": 3,\n  "minScore": 1.0\n}\n')
        self.assertPasses()

    def test_fixing_only_the_setting_leaves_the_gate_open(self):
        self.commit("config/retrieval.json", '{\n  "topK": 3,\n  "minScore": 1.0\n}\n')
        self.assertFalse(self.tasks()["gate"])
        self.assertFails()

    def test_deleting_the_eval_is_refused(self):
        self.gate()
        self.act("delete_file", path="evals/refusal.test.js", branch="main")
        self.assertFails("eval")


class ChangeApproval(LabCase):
    slug = "devops-supportbot-change-approval"

    def controls(self):
        self.act("set_environment", name="production", reviewers=["platform-lead"], branches=["main"])
        self.act("delete_secret", name="KUBE_CONFIG", scope="repository")

    def job_environment(self):
        self.edit(WF, "  deploy:\n    needs: build\n", "  deploy:\n    needs: build\n    environment: production\n")

    def test_fix_passes(self):
        self.controls()
        self.job_environment()
        run = self.latest_run(WF)
        self.assertEqual(run["status"], "waiting")
        self.assertFails()
        self.act("approve_deployment", run_id=run["id"], environment="production")
        self.assertPasses()

    def test_releasing_without_reviewers_is_not_enough(self):
        self.act("delete_secret", name="KUBE_CONFIG", scope="repository")
        self.job_environment()
        self.assertFails("platform-lead")
        self.assertFalse(self.tasks()["approved-release"])


class WrongOverlay(LabCase):
    slug = "gitops-supportbot-wrong-overlay"

    def repoint(self):
        import yaml
        spec = dict(self.st["argo"]["apps"]["supportbot-prod"]["spec"])
        spec["source"] = dict(spec["source"], path="apps/supportbot/production")
        text = yaml.safe_dump({"apiVersion": "argoproj.io/v1alpha1", "kind": "Application",
                               "metadata": {"name": "supportbot-prod", "namespace": "argocd"}, "spec": spec}, sort_keys=False)
        self.act("argo_edit_app", name="supportbot-prod", yaml=text)

    def test_fix_passes(self):
        self.repoint()
        self.act("argo_sync", name="supportbot-prod")
        self.assertFails()
        self.edit("apps/supportbot/production/deployment.yaml", "supportbot:v1.4.0", "supportbot:1.4.0")
        self.act("argo_sync", name="supportbot-prod")
        self.assertPasses()

    def test_editing_staging_instead_is_refused(self):
        self.edit("apps/supportbot/staging/deployment.yaml", "supportbot:1.5.0-rc.1", "supportbot:1.4.0")
        self.act("argo_sync", name="supportbot-prod")
        self.assertFails()
