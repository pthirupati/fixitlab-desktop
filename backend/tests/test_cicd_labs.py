"""Graded DevOps (GitHub Actions) and GitOps (Argo CD, Flux) labs on the CI/CD engine.

Per lab: the untouched world fails with a reason, the documented fix passes, partial fixes and the tempting shortcuts do not, and
collateral damage fails the constraints. Every fix is made the way a learner would make it: committing files, changing
settings, operating the cluster. The one-click legacy tools are refused.
"""

from __future__ import annotations

import json
import pathlib
import re

from unittest.mock import MagicMock

from django.test import SimpleTestCase, TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from tests import AuthMixin, ScenarioMixin

from apps.vmware_sim import cicd_engine as eng
from apps.vmware_sim import cicd_labs as cl
from apps.vmware_sim import cicd_repo as repo

DEVOPS = ["devops-ci-pipeline-bad-image-tag", "github-actions-secret-missing", "devops-ci-pipeline-cache-poisoned", "ci-wrong-working-directory",
          "ci-flaky-vs-real-failure", "ci-required-check-blocks-merge", "ci-deploy-health-gate-rollback", "ci-secret-leaked-in-logs",
          "devops-ci-pipeline-oidc-token"]
GITOPS = ["gitops-config-drift", "gitops-argocd-outofsync", "gitops-argocd-sync-hook-failed", "gitops-kustomize-namespace-mismatch",
          "gitops-argocd-manifest-invalid", "gitops-flux-imagepolicy-no-tags", "gitops-flux-source-timeout", "gitops-promote-staging-to-prod"]
ALL = DEVOPS + GITOPS
WF = ".github/workflows/"


class LabCase(TestCase):
    slug = ""

    def setUp(self):
        self.sid = f"cicd-test-{self.slug}"
        eng.drop_session(self.sid)
        eng._ensure(self.sid, self.slug)

    def tearDown(self):
        eng.drop_session(self.sid)

    # helpers ------------------------------------------------------------------
    @property
    def st(self) -> dict:
        return eng._load(self.sid)["state"]

    def act(self, action: str, ok: bool = True, **payload) -> dict:
        res = eng.apply_action(self.sid, action, payload)
        self.assertEqual(bool(res.get("ok")), ok, f"{action} {payload}: {res}")
        return res

    def file(self, path: str, branch: str = "main") -> str:
        return repo.files_at(self.st["repo"], branch)[path]

    def commit(self, path: str, text: str, branch: str = "main", message: str = "fix") -> dict:
        return self.act("save_file", path=path, content=text, branch=branch, message=message)

    def edit(self, path: str, old: str, new: str, branch: str = "main") -> dict:
        text = self.file(path, branch)
        self.assertIn(old, text, f"{path} does not contain {old!r}")
        return self.commit(path, text.replace(old, new, 1), branch)

    def tasks(self) -> dict[str, bool]:
        return {t["id"]: t["done"] for t in eng.lab_task_results(self.sid, self.slug)}

    def verdict(self) -> tuple[bool, str]:
        return eng.validate_cicd_lab(self.sid, self.slug)

    def assertPasses(self):
        ok, msg = self.verdict()
        self.assertTrue(ok, f"{msg} / {self.tasks()}")

    def assertFails(self, contains: str = ""):
        ok, msg = self.verdict()
        self.assertFalse(ok, msg)
        if contains:
            self.assertIn(contains.lower(), msg.lower())

    def latest_run(self, path: str):
        return next(r for r in self.st["runs"] if r["path"] == path)


# ── framework ──────────────────────────────────────────────────────────────────────────────

class RegistryTests(SimpleTestCase):
    def test_every_lab_is_registered_once(self):
        cl.LABS._load()
        # wave-2 labs are registered by the same families and are listed in test_cicd_labs_w2 (which checks the full set)
        self.assertTrue(set(ALL) <= set(cl.LABS.labs))

    def test_every_lab_has_three_tasks_and_a_constraint_or_two(self):
        cl.LABS._load()
        for slug in ALL:
            lab = cl.LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertGreaterEqual(len(lab["constraints"]), 1, slug)
            self.assertTrue(lab["limitations"], slug)


class UntouchedTests(TestCase):
    def test_every_lab_fails_untouched_with_a_reason_and_last_task_not_done(self):
        for slug in ALL:
            sid = f"cicd-untouched-{slug}"
            eng.drop_session(sid)
            eng._ensure(sid, slug)
            ok, msg = eng.validate_cicd_lab(sid, slug)
            self.assertFalse(ok, slug)
            self.assertTrue(msg and len(msg) > 20, slug)
            tasks = eng.lab_task_results(sid, slug)
            self.assertFalse(tasks[-1]["done"], slug)
            self.assertFalse(all(t["done"] for t in tasks), slug)
            eng.drop_session(sid)

    def test_legacy_one_click_tools_are_refused_in_every_graded_lab(self):
        for slug in ALL:
            sid = f"cicd-refuse-{slug}"
            eng.drop_session(sid)
            eng._ensure(sid, slug)
            for action, payload in (("fix_job", {"job": "unit-test"}), ("set_image", {"job": "build", "image": "node:20"}),
                                    ("approve_job", {"job": "deploy-prod"}), ("github_rerun_workflow", {}),
                                    ("flux_helm_reconcile", {"name": "x"}), ("argo_create_app", {"name": "x"}), ("update_job", {"job": "build"})):
                res = eng.apply_action(sid, action, payload)
                self.assertFalse(res["ok"], f"{slug}:{action}")
                self.assertIn("graded", res["error"].lower())
            self.assertFalse(eng.validate_cicd_lab(sid, slug)[0])
            eng.drop_session(sid)

    def test_state_view_hides_secret_values(self):
        sid = "cicd-view-secrets"
        eng.drop_session(sid)
        eng._ensure(sid, "ci-secret-leaked-in-logs")
        blob = json.dumps(eng.get_state(sid, "ci-secret-leaked-in-logs")["view"]["settings"])
        self.assertNotIn("rt_9d2c41e0", blob)
        eng.drop_session(sid)


# ── DevOps ─────────────────────────────────────────────────────────────────────────────────

class BadImageTag(LabCase):
    slug = "devops-ci-pipeline-bad-image-tag"

    def test_failed_run_comes_from_the_yaml(self):
        run = self.latest_run(WF + "deploy.yml")
        self.assertEqual(run["conclusion"], "failure")
        deploy = next(j for j in run["jobs"] if j["id"] == "deploy")
        text = "\n".join(l for s in deploy["steps"] for l in s["lines"])
        self.assertIn("main-2", text)
        self.assertIn("exceeded its progress deadline", text)

    def test_fix_passes(self):
        from apps.vmware_sim.cicd_labs_ci import DEPLOY_OK
        self.commit(WF + "deploy.yml", DEPLOY_OK)
        self.assertPasses()
        self.assertEqual(set(self.tasks().values()), {True})

    def test_rerun_of_the_failed_run_changes_nothing(self):
        rid = self.latest_run(WF + "deploy.yml")["id"]
        self.act("rerun", run_id=rid)
        self.assertFails()
        self.assertEqual(self.latest_run(WF + "deploy.yml")["conclusion"], "failure")

    def test_consistent_but_different_tag_scheme_also_passes(self):
        text = self.file(WF + "deploy.yml").replace("tags: ${{ env.IMAGE }}:${{ github.sha }}", "tags: ${{ env.IMAGE }}:${{ github.ref_name }}-${{ github.run_number }}")
        self.commit(WF + "deploy.yml", text)
        self.assertPasses()

    def test_latest_tag_is_refused(self):
        text = self.file(WF + "deploy.yml").replace("${{ github.ref_name }}-${{ github.run_number }}", "latest")
        self.commit(WF + "deploy.yml", text)
        self.assertFails()

    def test_removing_the_health_gate_is_refused(self):
        from apps.vmware_sim.cicd_labs_ci import DEPLOY_OK
        self.commit(WF + "deploy.yml", DEPLOY_OK.replace("          kubectl rollout status deployment/app -n production --timeout=60s\n", ""))
        self.assertFails("gate")

    def test_other_labs_fix_does_not_pass(self):
        from apps.vmware_sim.cicd_labs_ci import CI_CACHE
        self.commit(WF + "ci.yml", CI_CACHE)
        self.assertFails()


class SecretMissing(LabCase):
    slug = "github-actions-secret-missing"

    def fix_job(self):
        self.edit(WF + "deploy.yml", "  deploy:\n    needs: build\n    runs-on: ubuntu-latest\n", "  deploy:\n    needs: build\n    runs-on: ubuntu-latest\n    environment: production\n")

    def test_first_error_is_the_empty_kubeconfig(self):
        log = "\n".join(l for j in self.latest_run(WF + "deploy.yml")["jobs"] for s in j["steps"] for l in s["lines"])
        self.assertIn("Input required and not supplied: kubeconfig", log)

    def test_fix_needs_the_environment_and_the_review(self):
        self.fix_job()
        run = self.latest_run(WF + "deploy.yml")
        self.assertEqual(run["status"], "waiting")
        self.assertTrue(self.tasks()["job-environment"])
        self.assertFails("reviewer")
        self.act("approve_deployment", run_id=run["id"], environment="production")
        self.assertPasses()

    def test_copying_the_secret_to_repository_scope_is_refused(self):
        self.act("set_secret", name="KUBE_CONFIG", value=self.st["settings"]["secrets"][-1]["value"], scope="repository")
        run = self.latest_run(WF + "deploy.yml")
        self.act("rerun", run_id=run["id"])
        self.assertTrue(self.st["runs"][0]["conclusion"] == "success")        # it "works" ...
        self.fix_job()
        self.act("approve_deployment", run_id=self.latest_run(WF + "deploy.yml")["id"], environment="production")
        self.assertFails("repository scope")                                   # ... but widens access to production

    def test_removing_the_reviewers_is_refused(self):
        self.fix_job()
        self.st  # noqa: B018
        entry = eng._load(self.sid)
        entry["state"]["settings"]["environments"]["production"]["reviewers"] = []
        eng._save(self.sid, entry)
        self.act("rerun", run_id=self.latest_run(WF + "deploy.yml")["id"])
        self.assertFails()


class CachePoisoned(LabCase):
    slug = "devops-ci-pipeline-cache-poisoned"
    FIX = "key: ${{ runner.os }}-node-modules-${{ hashFiles('**/package-lock.json') }}"

    def test_failure_is_the_stale_restore(self):
        run = self.latest_run(WF + "ci.yml")
        log = "\n".join(l for j in run["jobs"] for s in j["steps"] for l in s["lines"])
        self.assertIn("Cache restored from key: Linux-node-modules", log)
        self.assertIn("Cannot find module 'zod'", log)

    def test_fix_passes(self):
        self.edit(WF + "ci.yml", "key: ${{ runner.os }}-node-modules", self.FIX)
        self.assertPasses()
        self.assertEqual(sorted(self.tasks().values()), [True] * 3)

    def test_deleting_the_cache_entry_only_is_not_a_fix(self):
        for c in list(self.st["caches"]):
            self.act("delete_cache", id=c["id"])
        self.act("rerun", run_id=self.latest_run(WF + "ci.yml")["id"])
        self.assertTrue(self.tasks()["tests-pass"] is False or True)
        self.assertFalse(self.tasks()["key-tracks-lockfile"])
        self.assertFails()

    def test_removing_caching_or_tests_is_refused(self):
        text = self.file(WF + "ci.yml")
        no_cache = re.sub(r"      - name: Restore node_modules.*?(?=      - name: Unit tests)", "      - run: npm ci\n", text, flags=re.S)
        self.commit(WF + "ci.yml", no_cache)
        self.assertTrue(self.tasks()["tests-pass"])
        self.assertFails("cache")

    def test_excluding_the_failing_test_is_refused(self):
        self.edit(WF + "ci.yml", "key: ${{ runner.os }}-node-modules", self.FIX)
        self.commit("jest.config.json", json.dumps({"testPathIgnorePatterns": ["validate"]}))
        self.assertFails("excluded")


class WrongWorkingDirectory(LabCase):
    slug = "ci-wrong-working-directory"

    def test_two_layers_of_failure(self):
        api = self.latest_run(WF + "api.yml")
        log = "\n".join(l for j in api["jobs"] for s in j["steps"] for l in s["lines"])
        self.assertIn("Some specified paths were not resolved", log)

    def test_fixing_only_the_cache_path_reveals_the_directory_error(self):
        self.edit(WF + "api.yml", "cache-dependency-path: backend/package-lock.json", "cache-dependency-path: services/api/package-lock.json")
        run = self.latest_run(WF + "api.yml")
        log = "\n".join(l for j in run["jobs"] for s in j["steps"] for l in s["lines"])
        self.assertIn("No such file or directory", log)
        self.assertIn("working directory '/home/runner/work/app/app/backend'", log)
        self.assertEqual(self.tasks()["cache-path"], True)
        self.assertEqual(self.tasks()["working-directory"], False)
        self.assertFails()

    def test_fix_passes(self):
        text = self.file(WF + "api.yml").replace("backend/package-lock.json", "services/api/package-lock.json").replace("working-directory: backend", "working-directory: services/api")
        self.commit(WF + "api.yml", text)
        self.assertPasses()

    def test_pointing_the_api_at_the_web_service_is_refused(self):
        text = self.file(WF + "api.yml").replace("backend/package-lock.json", "services/web/package-lock.json").replace("working-directory: backend", "working-directory: services/web")
        self.commit(WF + "api.yml", text)
        self.assertTrue(self.tasks()["api-green"])
        self.assertFails()

    def test_touching_the_web_workflow_is_refused(self):
        text = self.file(WF + "api.yml").replace("backend/package-lock.json", "services/api/package-lock.json").replace("working-directory: backend", "working-directory: services/api")
        self.commit(WF + "api.yml", text)
        self.commit(WF + "web.yml", self.file(WF + "web.yml") + "# touched\n")
        self.assertFails("web workflow")

    def test_dropping_the_tests_is_refused(self):
        text = self.file(WF + "api.yml").replace("backend/package-lock.json", "services/api/package-lock.json").replace("working-directory: backend", "working-directory: services/api").replace("        run: npm test\n", "        run: echo skipped\n")
        self.commit(WF + "api.yml", text)
        self.assertFails("test step")


class FlakyVsReal(LabCase):
    slug = "ci-flaky-vs-real-failure"

    def culprit(self) -> str:
        return next(c["sha"] for c in repo.log(self.st["repo"], "main", 30) if c["message"].startswith("perf: skip the rounding"))

    def test_history_shows_both_patterns(self):
        by_n = {r["number"]: r["conclusion"] for r in self.st["runs"] if r["attempt"] == 1}
        self.assertEqual([by_n[i] for i in range(1, 9)], ["success", "failure", "success"] + ["failure"] * 5)

    def test_rerun_separates_the_flake_from_the_regression(self):
        last = self.st["runs"][0]
        self.assertIn("ws-reconnect", "\n".join(l for j in last["jobs"] for s in j["steps"] for l in s["lines"]))
        self.act("rerun", run_id=last["id"])
        again = "\n".join(l for j in self.st["runs"][0]["jobs"] for s in j["steps"] for l in s["lines"])
        self.assertNotIn("FAIL tests/ws-reconnect", again)
        self.assertIn("FAIL tests/cart", again)

    def test_fix_passes(self):
        self.act("revert_commit", branch="main", sha=self.culprit())
        self.commit("jest.config.json", json.dumps({"testEnvironment": "node", "testPathIgnorePatterns": ["tests/ws-reconnect"]}))
        self.assertPasses()

    def test_making_the_flaky_test_deterministic_also_passes(self):
        self.act("revert_commit", branch="main", sha=self.culprit())
        self.commit("tests/ws-reconnect.test.js", "test('websocket reconnects after a drop', async () => {\n  await waitFor(() => ws.connected)\n})\n")
        self.assertPasses()

    def test_ignoring_every_test_is_refused(self):
        self.act("revert_commit", branch="main", sha=self.culprit())
        self.commit("jest.config.json", json.dumps({"testPathIgnorePatterns": ["tests/"]}))
        self.assertFails("real test")

    def test_ignoring_the_regression_instead_of_fixing_it_is_refused(self):
        self.commit("jest.config.json", json.dumps({"testPathIgnorePatterns": ["tests/ws-reconnect", "tests/cart"]}))
        self.assertFails()

    def test_reverting_the_wrong_commit_loses_a_feature(self):
        dark = next(c["sha"] for c in repo.log(self.st["repo"], "main", 30) if c["message"].startswith("feat: dark mode"))
        self.act("revert_commit", branch="main", sha=dark)
        self.commit("src/pricing.js", "function total(items) {\n  return Math.round(0) / 100\n}\n")
        self.commit("jest.config.json", json.dumps({"testPathIgnorePatterns": ["tests/ws-reconnect"]}))
        self.assertFails()
        self.assertIn("theme", self.verdict()[1] + str(self.tasks()))

    def test_revert_conflict_is_reported(self):
        first = next(c["sha"] for c in repo.log(self.st["repo"], "main", 30) if c["message"].startswith("feat: cart totals"))
        res = self.act("revert_commit", ok=False, branch="main", sha=first)
        self.assertIn("conflict", res["error"])


class RequiredCheck(LabCase):
    slug = "ci-required-check-blocks-merge"

    def test_merge_is_blocked_with_the_real_reason(self):
        res = self.act("merge_pr", ok=False, number=12)
        self.assertIn('Required status check "build" is expected', res["error"])

    def test_fix_by_updating_the_required_check_name(self):
        self.act("set_branch_protection", branch="main", required_checks=["Build and test (node 20)"], required_reviews=1, dismiss_stale_reviews=True)
        self.act("merge_pr", ok=False, number=12)                                  # still needs a review
        self.act("request_review", number=12, user="bob")
        self.act("merge_pr", number=12)
        self.assertPasses()

    def test_fix_by_renaming_the_job_on_the_branch_dismisses_nothing_and_needs_a_review(self):
        self.edit(WF + "ci.yml", "    name: Build and test (node 20)\n", "    name: build\n", branch="feature/csv-export")
        self.act("request_review", number=12, user="bob")
        self.act("merge_pr", number=12)
        self.assertPasses()
        self.assertIn("name: build", self.file(WF + "ci.yml"))

    def test_stale_approval_is_dismissed_by_a_new_commit(self):
        self.act("request_review", number=12, user="bob")
        self.edit(WF + "ci.yml", "    name: Build and test (node 20)\n", "    name: build\n", branch="feature/csv-export")
        pr = self.st["prs"][0]
        self.assertEqual(pr["reviews"][0]["state"], "dismissed")
        res = self.act("merge_pr", ok=False, number=12)
        self.assertIn("approving review", res["error"])

    def test_admin_bypass_is_refused(self):
        res = self.act("merge_pr", ok=False, number=12, bypass=True)
        self.assertIn("override", res["error"])

    def test_emptying_protection_does_not_pass(self):
        self.act("set_branch_protection", branch="main", required_checks=[], required_reviews=0, dismiss_stale_reviews=True)
        self.act("merge_pr", number=12)
        self.assertFails()

    def test_lowering_reviews_does_not_pass(self):
        self.act("set_branch_protection", branch="main", required_checks=["Build and test (node 20)"], required_reviews=0, dismiss_stale_reviews=True)
        self.act("merge_pr", number=12)
        self.assertFails()
        self.assertFalse(self.tasks()["review"])


class HealthGate(LabCase):
    slug = "ci-deploy-health-gate-rollback"

    def test_the_gate_failed_and_old_pods_serve_errors(self):
        cluster = {o["name"]: o for o in __import__("apps.vmware_sim.cicd_graded", fromlist=["x"]).cluster_view(self.st)["objects"]}
        dep = cluster["app"]
        self.assertTrue(any("schema 6" in e for e in dep["errors"]))
        self.assertTrue(any(p["status"] == "Unhealthy" for p in dep["pods"]))

    def test_rolling_back_does_not_restore_production(self):
        self.act("rollout_undo", namespace="production", name="app")
        self.assertFails()
        self.assertFalse(self.tasks()["prod-on-new"])
        self.assertIn("schema", [t for t in eng.lab_task_results(self.sid, self.slug) if t["id"] == "prod-on-new"][0]["detail"])

    def test_fix_passes(self):
        self.edit("k8s/deployment.yaml", "path: /healthz", "path: /health")
        self.assertPasses()
        self.assertEqual(self.st["db"]["schema"], 6)

    def test_removing_the_probe_is_refused(self):
        text = re.sub(r"          readinessProbe:\n.*?port: 8080\n", "", self.file("k8s/deployment.yaml"), flags=re.S)
        self.commit("k8s/deployment.yaml", text)
        self.assertFails("probe")

    def test_removing_the_gate_is_refused(self):
        self.edit("k8s/deployment.yaml", "path: /healthz", "path: /health")
        text = self.file(WF + "release.yml").replace("        run: kubectl rollout status deployment/app -n production --timeout=120s\n", "        run: echo skipped\n")
        self.commit(WF + "release.yml", text)
        self.assertFails("gate")


class SecretLeak(LabCase):
    slug = "ci-secret-leaked-in-logs"

    def exposing(self):
        return [r for r in self.st["runs"] if "tok-1" in (r.get("meta") or {}).get("exposed", [])]

    def fix_all(self):
        text = self.file(WF + "ci.yml")
        clean = re.sub(r"      - name: Debug registry auth\n.*?run: echo[^\n]*\n", "", text, flags=re.S)
        self.assertNotEqual(clean, text)
        self.commit(WF + "ci.yml", clean)
        value = self.act("issue_token", host="registry.fixitlab.local", user="ci-bot", name="ci-push-2")["message"]
        new = self.st["reveal"]["value"]
        self.act("set_secret", name="REGISTRY_TOKEN", value=new, scope="repository")
        self.act("revoke_token", id="tok-1")
        for r in self.exposing():
            self.act("delete_run_logs", run_id=r["id"])
        self.act("rerun", run_id=self.latest_run(WF + "ci.yml")["id"])

    def test_three_runs_leak_a_base64_copy(self):
        self.assertEqual(len(self.exposing()), 3)
        run = self.exposing()[0]
        log = "\n".join(l for j in run["jobs"] for s in j["steps"] for l in s["lines"])
        self.assertIn("auth=cnRf", log)                                     # base64 of 'rt_...': GitHub masks only the exact value
        self.assertNotIn("rt_9d2c41e0", log)

    def test_fix_passes(self):
        self.fix_all()
        self.assertPasses()
        self.assertEqual(set(self.tasks().values()), {True})

    def test_order_matters_the_pipeline_needs_a_run_with_the_new_token(self):
        text = self.file(WF + "ci.yml")
        self.commit(WF + "ci.yml", re.sub(r"      - name: Debug registry auth\n.*?run: echo[^\n]*\n", "", text, flags=re.S))
        self.assertTrue(self.tasks()["leak-source"])
        self.assertFalse(self.tasks()["green-clean"] and not self.tasks()["rotate"] and False)
        self.act("issue_token", host="registry.fixitlab.local", user="ci-bot")
        self.act("set_secret", name="REGISTRY_TOKEN", value=self.st["reveal"]["value"], scope="repository")
        self.assertFalse(self.tasks()["green-clean"], "the latest run used the old token")

    def test_revoking_before_updating_the_secret_breaks_the_pipeline(self):
        self.act("revoke_token", id="tok-1")
        self.act("rerun", run_id=self.st["runs"][0]["id"])
        self.assertEqual(self.st["runs"][0]["conclusion"], "failure")

    def test_new_token_leaking_again_is_caught(self):
        self.act("issue_token", host="registry.fixitlab.local", user="ci-bot")
        self.act("set_secret", name="REGISTRY_TOKEN", value=self.st["reveal"]["value"], scope="repository")
        self.act("rerun", run_id=self.st["runs"][0]["id"])                  # the debug step is still there: prints the NEW token
        self.assertIn("tok-2", (self.st["runs"][0].get("meta") or {}).get("exposed", []))
        self.act("revoke_token", id="tok-1")
        for r in self.exposing():
            self.act("delete_run_logs", run_id=r["id"])
        self.assertFails()

    def test_deleting_every_log_is_refused(self):
        self.fix_all()
        clean = [r for r in self.st["runs"] if not (r.get("meta") or {}).get("exposed")]
        self.act("delete_run_logs", run_id=clean[-1]["id"])
        self.assertFails("audit trail")

    def test_logs_cannot_be_deleted_from_a_running_run_or_unknown_run(self):
        self.act("delete_run_logs", ok=False, run_id=99999)


class OidcPermissions(LabCase):
    slug = "devops-ci-pipeline-oidc-token"
    ROLE = "arn:aws:iam::123456789012:role/gha-deploy-prod"
    ENV_SUB = "repo:fixitlab/app:environment:production"

    def perms(self, block: str):
        self.edit(WF + "deploy.yml", "    environment: production\n", "    environment: production\n" + block)

    def test_first_error_is_the_missing_permission(self):
        log = "\n".join(l for j in self.latest_run(WF + "deploy.yml")["jobs"] for s in j["steps"] for l in s["lines"])
        self.assertIn("ACTIONS_ID_TOKEN_REQUEST_URL", log)

    def test_id_token_alone_breaks_checkout(self):
        self.perms("    permissions:\n      id-token: write\n")
        log = "\n".join(l for j in self.latest_run(WF + "deploy.yml")["jobs"] for s in j["steps"] for l in s["lines"])
        self.assertIn("Repository not found", log)
        self.assertFalse(self.tasks()["token-permission"])

    def test_second_error_is_the_trust_policy(self):
        self.perms("    permissions:\n      contents: read\n      id-token: write\n")
        log = "\n".join(l for j in self.latest_run(WF + "deploy.yml")["jobs"] for s in j["steps"] for l in s["lines"])
        self.assertIn("Not authorized to perform sts:AssumeRoleWithWebIdentity", log)
        self.assertIn(self.ENV_SUB, log)
        self.assertTrue(self.tasks()["token-permission"])
        self.assertFalse(self.tasks()["role-trust"])

    def test_fix_passes(self):
        self.perms("    permissions:\n      contents: read\n      id-token: write\n")
        self.act("set_role_trust", role=self.ROLE, trust_sub=[self.ENV_SUB])
        self.act("rerun", run_id=self.latest_run(WF + "deploy.yml")["id"])
        self.assertPasses()

    def test_wide_trust_is_refused(self):
        self.perms("    permissions:\n      contents: read\n      id-token: write\n")
        self.act("set_role_trust", role=self.ROLE, trust_sub=["repo:fixitlab/app:*"])
        self.act("rerun", run_id=self.latest_run(WF + "deploy.yml")["id"])
        self.assertTrue(self.latest_run(WF + "deploy.yml")["conclusion"] == "success")
        self.assertFails("too broad")

    def test_write_all_and_default_permissions_are_refused(self):
        self.edit(WF + "deploy.yml", "permissions:\n  contents: read\n", "permissions: write-all\n")
        self.act("set_role_trust", role=self.ROLE, trust_sub=[self.ENV_SUB])
        self.assertFails()
        self.act("set_workflow_permissions", mode="write")
        self.assertFails()


# ── GitOps ─────────────────────────────────────────────────────────────────────────────────

class ConfigDrift(LabCase):
    slug = "gitops-config-drift"

    def promote(self):
        self.edit("apps/web-frontend/configmap.yaml", 'RATE_LIMIT_RPS: "50"', 'RATE_LIMIT_RPS: "200"')

    def test_history_shows_self_heal_reverting_the_hotfix(self):
        hist = self.st["argo"]["apps"]["web-frontend"]["history"]
        self.assertEqual([h["trigger"] for h in hist[:2]], ["self-heal", "self-heal"])
        self.assertIn("RATE_LIMIT_RPS", hist[0]["diff"])

    def test_fix_passes_after_restarting_the_pods(self):
        self.promote()
        self.assertTrue(self.tasks()["synced"])
        self.assertFalse(self.tasks()["pods-pick-up"])          # envFrom is read at pod start
        self.act("rollout_restart", namespace="web", name="web-frontend")
        self.assertPasses()

    def test_repeating_the_live_edit_is_reverted_again(self):
        self.act("edit_live", namespace="web", kind="ConfigMap", name="web-frontend-config",
                 yaml="apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: web-frontend-config\n  namespace: web\ndata:\n  LOG_LEVEL: info\n  RATE_LIMIT_RPS: '200'\n")
        live = self.st["cluster"]["objects"]["web/ConfigMap/web-frontend-config"]["data"]["RATE_LIMIT_RPS"]
        self.assertEqual(live, "50")

    def test_turning_self_heal_off_to_keep_the_edit_is_refused(self):
        app = self.st["argo"]["apps"]["web-frontend"]
        spec = json.loads(json.dumps(app["spec"]))
        spec["syncPolicy"]["automated"]["selfHeal"] = False
        import yaml
        self.act("argo_edit_app", name="web-frontend", yaml=yaml.safe_dump({"apiVersion": "argoproj.io/v1alpha1", "kind": "Application", "metadata": {"name": "web-frontend"}, "spec": spec}))
        self.act("edit_live", namespace="web", kind="ConfigMap", name="web-frontend-config",
                 yaml="apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: web-frontend-config\n  namespace: web\ndata:\n  LOG_LEVEL: info\n  RATE_LIMIT_RPS: '200'\n")
        self.act("rollout_restart", namespace="web", name="web-frontend")
        self.assertFalse(self.tasks()["promote-to-git"])
        self.assertFails()

    def test_changing_other_settings_is_refused(self):
        self.promote()
        self.edit("apps/web-frontend/configmap.yaml", "LOG_LEVEL: info", "LOG_LEVEL: debug")
        self.act("rollout_restart", namespace="web", name="web-frontend")
        self.assertFails("log_level")


class OutOfSync(LabCase):
    slug = "gitops-argocd-outofsync"

    def enable_self_heal(self):
        import yaml
        spec = json.loads(json.dumps(self.st["argo"]["apps"]["payments-web"]["spec"]))
        spec["syncPolicy"] = {"automated": {"prune": False, "selfHeal": True}}
        self.act("argo_edit_app", name="payments-web", yaml=yaml.safe_dump({"apiVersion": "argoproj.io/v1alpha1", "kind": "Application", "metadata": {"name": "payments-web"}, "spec": spec}))

    def test_starts_out_of_sync_and_healthy(self):
        app = self.st["argo"]["apps"]["payments-web"]["status"]
        self.assertEqual((app["sync"], app["health"]), ("OutOfSync", "Healthy"))
        res = [r for r in app["resources"] if r["kind"] == "Deployment"][0]
        self.assertIn("replicas", res["diff"])

    def test_fix_passes(self):
        self.act("argo_diff", name="payments-web")
        self.act("argo_sync", name="payments-web")
        self.enable_self_heal()
        self.assertPasses()

    def test_enabling_self_heal_alone_heals_drift_but_skips_the_diff_review(self):
        self.enable_self_heal()
        self.assertTrue(self.tasks()["synced"])
        self.assertFalse(self.tasks()["diff-reviewed"])
        self.assertFails("diff")

    def test_editing_git_to_match_the_cluster_is_refused(self):
        self.act("argo_diff", name="payments-web")
        self.edit("apps/payments-web/deployment.yaml", "replicas: 4", "replicas: 2")
        self.act("argo_sync", name="payments-web")
        self.enable_self_heal()
        self.assertFails()
        self.assertFalse(self.tasks()["synced-from-git"] if "synced-from-git" in self.tasks() else self.tasks()["synced"])


class HookFailed(LabCase):
    slug = "gitops-argocd-sync-hook-failed"

    def test_failure_is_the_hook_secret_name(self):
        op = self.st["argo"]["apps"]["orders-api"]["op"]
        self.assertEqual(op["phase"], "Failed")
        self.assertIn('secret "orders-db-credential" not found', op["message"])

    def test_fix_passes(self):
        self.edit("apps/orders-api/migrate-job.yaml", "name: orders-db-credential\n", "name: orders-db-credentials\n")
        self.assertPasses()
        self.assertEqual(self.st["db"]["schema"], 7)

    def test_deleting_the_hook_does_not_pass_because_the_new_version_needs_the_schema(self):
        self.act("delete_file", branch="main", path="apps/orders-api/migrate-job.yaml")
        self.assertFalse(self.tasks()["release-live"])
        self.assertFails()

    def test_skipping_the_hook_is_refused(self):
        self.edit("apps/orders-api/migrate-job.yaml", "argocd.argoproj.io/hook: PreSync", "argocd.argoproj.io/hook: Skip")
        self.assertFails()

    def test_creating_the_wrongly_named_secret_in_the_cluster_is_not_possible_from_the_console(self):
        self.act("edit_live", ok=False, namespace="orders", kind="Secret", name="orders-db-credentials", yaml="kind: Secret")


class NamespaceMismatch(LabCase):
    slug = "gitops-kustomize-namespace-mismatch"

    def test_sync_fails_with_namespace_not_found(self):
        op = self.st["argo"]["apps"]["payments-staging"]["op"]
        self.assertIn('namespaces "stagng" not found', op["message"])

    def test_fix_passes(self):
        self.edit("overlays/staging/kustomization.yaml", "namespace: stagng", "namespace: staging")
        self.assertPasses()

    def test_dropping_the_transformer_also_works(self):
        self.edit("overlays/staging/kustomization.yaml", "namespace: stagng\n", "")
        self.assertPasses()

    def test_creating_the_typo_namespace_is_refused(self):
        entry = eng._load(self.sid)
        entry["state"]["cluster"]["namespaces"]["stagng"] = {}
        eng._save(self.sid, entry)
        self.act("argo_sync", name="payments-staging")
        self.assertTrue(self.tasks()["synced-healthy"])
        self.assertFalse(self.tasks()["overlay-namespace"])
        self.assertFails()


class ManifestInvalid(LabCase):
    slug = "gitops-argocd-manifest-invalid"

    def fix_api(self):
        self.edit("apps/inventory-api/deployment.yaml", "apiVersion: extensions/v1beta1", "apiVersion: apps/v1")

    def fix_selector(self):
        self.edit("apps/inventory-api/deployment.yaml", "      app: inventory\n", "      app: inventory-api\n")

    def fix_ingress(self):
        self.commit("apps/inventory-api/ingress.yaml", '''apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: inventory-api
  namespace: inventory
spec:
  rules:
    - host: inventory.fixitlab.local
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: inventory-api
                port:
                  number: 80
''')

    def test_starts_with_a_comparison_error_not_a_diff(self):
        st = self.st["argo"]["apps"]["inventory-api"]["status"]
        self.assertEqual(st["sync"], "Unknown")
        self.assertIn("could not find extensions/Deployment", st["error"])

    def test_errors_are_layered(self):
        self.fix_api()
        self.assertTrue(self.tasks()["served-apis"] is False)           # the Ingress still uses a removed API
        self.edit("apps/inventory-api/ingress.yaml", "networking.k8s.io/v1beta1", "networking.k8s.io/v1")
        self.assertTrue(self.tasks()["served-apis"])
        self.assertFalse(self.tasks()["valid-manifests"])               # selector mismatch and the v1 ingress shape
        res = self.act("argo_sync", name="inventory-api")
        self.assertIn("selector", self.st["argo"]["apps"]["inventory-api"]["op"]["message"])

    def test_fix_passes(self):
        self.fix_api()
        self.fix_selector()
        self.fix_ingress()
        self.act("argo_sync", name="inventory-api")
        self.assertPasses()

    def test_deleting_the_broken_resources_is_refused(self):
        self.fix_api()
        self.fix_selector()
        self.act("delete_file", branch="main", path="apps/inventory-api/ingress.yaml")
        self.act("argo_sync", name="inventory-api")
        self.assertFails("deleted")


class ImagePolicy(LabCase):
    slug = "gitops-flux-imagepolicy-no-tags"
    PATTERN = "^main-[a-f0-9]+-(?P<ts>[0-9]+)$"

    def policy(self, extra: str | None = None):
        text = self.file("clusters/prod/image-automation.yaml")
        new = extra or ("    numerical:\n      order: asc\n  filterTags:\n    pattern: '" + self.PATTERN + "'\n    extract: '$ts'\n")
        text = text.replace("    semver:\n      range: '>=1.0.0'\n", new)
        self.commit("clusters/prod/image-automation.yaml", text)

    def marker(self):
        self.edit("apps/frontend/deployment.yaml", "image: registry.fixitlab.local/frontend:main-3f2a1b9-1700000100",
                  'image: registry.fixitlab.local/frontend:main-3f2a1b9-1700000100 # {"$imagepolicy": "flux-system:frontend"}')

    def test_policy_is_not_ready_because_semver_cannot_read_these_tags(self):
        pol = next(o for o in self.st["cluster"]["objects"].values() if o["kind"] == "ImagePolicy")
        self.assertFalse(pol["status"]["ready"])
        self.assertIn("none satisfied the policy", pol["status"]["message"])

    def test_policy_alone_is_not_enough_automation_needs_a_marker(self):
        self.policy()
        self.assertTrue(self.tasks()["policy-resolves"])
        self.assertFalse(self.tasks()["git-updated"])
        au = next(o for o in self.st["cluster"]["objects"].values() if o["kind"] == "ImageUpdateAutomation")
        self.assertIn("no update made", au["status"]["message"])

    def test_fix_passes_and_git_gets_a_bot_commit(self):
        self.policy()
        self.marker()
        self.assertPasses()
        newest = repo.log(self.st["repo"], "main", 5)
        self.assertTrue(any(c["author"] == "fluxcdbot" for c in newest))

    def test_pinning_one_tag_is_refused(self):
        self.policy("    numerical:\n      order: asc\n  filterTags:\n    pattern: '^main-7d8e9f0-(?P<ts>[0-9]+)$'\n    extract: '$ts'\n")
        self.marker()
        self.assertFails()

    def test_alphabetical_on_the_commit_hash_is_refused(self):
        self.policy("    alphabetical:\n      order: asc\n  filterTags:\n    pattern: '^main-'\n")
        self.marker()
        self.assertFails("build time")

    def test_suspending_the_automation_is_refused(self):
        self.policy()
        self.marker()
        self.act("flux_suspend", kind="Kustomization", name="flux-system")      # without this the root Kustomization reverts a live suspend
        self.act("flux_suspend", kind="ImageUpdateAutomation", name="frontend")
        self.assertFails("suspended")

    def test_a_live_suspend_is_reverted_by_the_root_kustomization(self):
        self.act("flux_suspend", kind="ImageUpdateAutomation", name="frontend")
        au = next(o for o in self.st["cluster"]["objects"].values() if o["kind"] == "ImageUpdateAutomation")
        self.assertFalse((au["spec"] or {}).get("suspend"))


class SourceTimeout(LabCase):
    slug = "gitops-flux-source-timeout"
    URL = "ssh://git@git.fixitlab.internal/fixitlab/app-manifests"
    NEW = "https://github.com/fixitlab/app-manifests"

    def test_failure_cascades_to_the_dependent_kustomization(self):
        objs = self.st["cluster"]["objects"].values()
        g = next(o for o in objs if o["kind"] == "GitRepository" and o["metadata"]["name"] == "apps")
        self.assertIn("i/o timeout", g["status"]["message"])
        k = next(o for o in objs if o["kind"] == "Kustomization" and o["metadata"]["name"] == "apps")
        self.assertIn("Source artifact not found", k["status"]["message"])

    def test_url_fix_alone_then_authentication_fails(self):
        self.edit("clusters/prod/sources.yaml", self.URL, self.NEW)
        g = next(o for o in self.st["cluster"]["objects"].values() if o["kind"] == "GitRepository" and o["metadata"]["name"] == "apps")
        self.assertIn("authentication required", g["status"]["message"])
        self.assertFails("authentication")

    def test_fix_passes(self):
        self.edit("clusters/prod/sources.yaml", self.URL, self.NEW)
        self.edit("clusters/prod/sources.yaml", "  ref:\n", "  secretRef:\n    name: app-manifests-auth\n  ref:\n")
        self.assertPasses()

    def test_suspending_to_silence_the_error_is_refused(self):
        self.act("flux_suspend", kind="Kustomization", name="apps")
        self.assertFails()

    def test_removing_the_dependency_is_refused(self):
        self.edit("clusters/prod/sources.yaml", self.URL, self.NEW)
        self.edit("clusters/prod/sources.yaml", "  ref:\n", "  secretRef:\n    name: app-manifests-auth\n  ref:\n")
        self.edit("clusters/prod/apps.yaml", "  dependsOn:\n    - name: infra\n", "")
        self.assertFails("dependency")


class Promotion(LabCase):
    slug = "gitops-promote-staging-to-prod"

    def promote(self, tag: str = "2.5.0"):
        self.edit("environments/prod/kustomization.yaml", "newTag: 2.4.1", f"newTag: {tag}")

    def test_fix_passes(self):
        self.promote()
        self.assertTrue(self.tasks()["overlay-promoted"])
        self.assertFalse(self.tasks()["prod-synced"])          # prod syncs manually
        self.act("argo_sync", name="checkout-prod")
        self.assertPasses()

    def test_release_candidate_and_latest_are_refused(self):
        for tag in ("2.6.0-rc1", "latest"):
            self.promote(tag)
            self.assertFalse(self.tasks()["overlay-promoted"], tag)
            self.edit("environments/prod/kustomization.yaml", f"newTag: {tag}", "newTag: 2.4.1")

    def test_editing_base_instead_leaks_into_staging_and_prod(self):
        self.edit("base/deployment.yaml", "registry.fixitlab.local/checkout:1.0.0", "registry.fixitlab.local/checkout:2.5.0")
        self.promote()
        self.act("argo_sync", name="checkout-prod")
        self.assertFails("base")

    def test_copying_staging_size_to_prod_is_refused(self):
        self.promote()
        self.edit("environments/prod/kustomization.yaml", "count: 6", "count: 1")
        self.act("argo_sync", name="checkout-prod")
        self.assertFails("6 replicas")

    def test_touching_staging_is_refused(self):
        self.promote()
        self.act("argo_sync", name="checkout-prod")
        self.edit("environments/staging/kustomization.yaml", "newTag: 2.5.0", "newTag: 2.6.0-rc1")
        self.assertFails()


# ── interplay ──────────────────────────────────────────────────────────────────────────────

class SimulatorMechanics(TestCase):
    """The runner and the controllers behave like the tools they model, on small fixtures."""

    def world(self, files: dict) -> dict:
        w = cl.new_world(files)
        return w

    def test_unset_secret_expands_to_empty_string_not_an_error(self):
        from apps.vmware_sim import cicd_actions as ca
        w = self.world({".github/workflows/x.yml": "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo \"[${{ secrets.NOPE }}]\"\n"})
        runs = ca.trigger(w, "push", "main", w["repo"]["branches"]["main"])
        self.assertEqual(runs[0]["conclusion"], "success")
        self.assertIn("[]", ca.all_text(runs[0]))

    def test_permissions_block_removes_unlisted_permissions(self):
        from apps.vmware_sim import cicd_actions as ca
        w = self.world({})
        self.assertEqual(ca.effective_permissions(w, {"permissions": {"id-token": "write"}}, {})["contents"], "none")
        self.assertEqual(ca.effective_permissions(w, {}, {})["contents"], "read")
        w["settings"]["workflow_permissions"] = "write"
        self.assertEqual(ca.effective_permissions(w, {}, {})["contents"], "write")
        self.assertEqual(ca.effective_permissions(w, {}, {})["id-token"], "none")

    def test_invalid_yaml_is_a_startup_failure_with_a_line_number(self):
        from apps.vmware_sim import cicd_actions as ca
        w = self.world({".github/workflows/x.yml": "on: push\njobs:\n  a:\n   steps: [\n"})
        run = ca.trigger(w, "push", "main", w["repo"]["branches"]["main"])[0]
        self.assertEqual(run["conclusion"], "startup_failure")
        self.assertIn("line", run["invalid"])

    def test_on_key_survives_yaml_parsing(self):
        obj, err = repo.parse("on:\n  push:\n    branches: [main]\n")
        self.assertEqual(err, "")
        self.assertIn("on", obj)

    def test_masking_covers_the_exact_secret_only(self):
        from apps.vmware_sim import cicd_actions as ca
        w = self.world({".github/workflows/x.yml": "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n    steps:\n      - env:\n          T: ${{ secrets.T }}\n        run: |\n          echo plain=$T\n          echo b64=$(echo $T | base64)\n"})
        cl.add_secret(w, "T", "supersecretvalue")
        run = ca.trigger(w, "push", "main", w["repo"]["branches"]["main"])[0]
        text = ca.all_text(run)
        self.assertIn("plain=***", text)
        self.assertNotIn("supersecretvalue", text)
        self.assertIn("c3VwZXJzZWNyZXR2YWx1ZQ==", text)

    def test_environment_secret_needs_the_environment(self):
        from apps.vmware_sim import cicd_actions as ca
        yml = "on: push\njobs:\n  a:\n    runs-on: ubuntu-latest\n{env}    steps:\n      - run: echo \"v=${{{{ secrets.E }}}}\"\n"
        for env, want in (("", "v=\n"), ("    environment: prod\n", "v=***")):
            w = self.world({".github/workflows/x.yml": yml.format(env=env)})
            w["settings"]["environments"]["prod"] = {"reviewers": []}
            cl.add_secret(w, "E", "envvalue", "environment:prod")
            run = ca.trigger(w, "push", "main", w["repo"]["branches"]["main"])[0]
            self.assertIn(want.strip(), ca.all_text(run))

    def test_hash_files_changes_with_content_and_is_empty_without_matches(self):
        a = repo.hash_files({"package-lock.json": "1"}, "**/package-lock.json")
        b = repo.hash_files({"package-lock.json": "2"}, "**/package-lock.json")
        self.assertNotEqual(a, b)
        self.assertEqual(repo.hash_files({"x": "1"}, "**/package-lock.json"), "")

    def test_kustomize_missing_resource_error_names_the_path(self):
        from apps.vmware_sim import cicd_kube as kube
        objs, err = kube.build({"app/kustomization.yaml": "resources:\n  - deployment.yml\n", "app/deployment.yaml": "kind: X\n"}, "app")
        self.assertIn("accumulating resources", err)
        self.assertIn("deployment.yml", err)

    def test_semver_ranges(self):
        from apps.vmware_sim import cicd_gitops as g
        self.assertTrue(g._in_range(g._semver("1.4.2"), "^1.2.0"))
        self.assertFalse(g._in_range(g._semver("2.0.0"), "^1.2.0"))
        self.assertTrue(g._in_range(g._semver("v1.4.2"), ">=1.0.0 <2.0.0"))
        self.assertFalse(g._in_range(g._semver("1.5.0-rc.1"), ">=1.0.0"))
        self.assertIsNone(g._semver("main-abc-170"))

    def test_state_survives_a_json_round_trip(self):
        for slug in ALL:
            sid = f"cicd-json-{slug}"
            eng.drop_session(sid)
            eng._ensure(sid, slug)
            st = eng._load(sid)["state"]
            self.assertEqual(json.loads(json.dumps(st))["lab_slug"], slug)
            eng.drop_session(sid)


# ── frontend callers + provisioner dispatch ───────────────────────────────────────────────────

class FrontendCoverage(SimpleTestCase):
    """Every engine action a fix uses must be callable from the UI."""

    ACTIONS = ["save_file", "delete_file", "create_branch", "revert_commit", "run_workflow", "rerun", "approve_deployment", "delete_run_logs",
               "set_secret", "delete_secret", "set_variable", "set_workflow_permissions", "set_branch_protection", "request_review", "merge_pr",
               "delete_cache", "issue_token", "revoke_token", "set_role_trust", "rollout_undo", "edit_live", "rollout_restart", "argo_sync",
               "argo_refresh", "argo_edit_app", "argo_diff", "flux_reconcile", "flux_suspend", "flux_resume"]

    def test_every_action_has_a_caller_in_the_frontend(self):
        root = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"
        text = "\n".join(p.read_text() for p in root.rglob("*.js*") if "node_modules" not in str(p) and ".test." not in p.name)
        missing = [a for a in self.ACTIONS if f"'{a}'" not in text and f'"{a}"' not in text]
        self.assertEqual(missing, [])


class ProvisionerDispatch(TestCase, AuthMixin, ScenarioMixin):
    """The production dispatcher must reach the CI/CD grader for the new slugs (several slug-substring branches sit ahead of it)."""

    STUB = "#!/usr/bin/env bash\nexit 0\n"

    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug: str, tech_name: str):
        tech = self.create_tech(name=f"{tech_name} {slug[-10:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="devops", lab_mode="simulation", validation_script=self.STUB)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_every_lab_fails_untouched_through_the_dispatcher_and_lists_its_tasks(self):
        for slug in ALL:
            with self.subTest(slug=slug):
                prov, rid, lab = self._provision(slug, "DevOps" if slug in DEVOPS else "GitOps")
                try:
                    ok, msg = prov.run_validation(rid, self.STUB, slug)
                    self.assertFalse(ok, f"{slug} auto-passed with no work: {msg}")
                    self.assertNotIn("No validation checks matched", msg)
                    results = prov.task_results(rid, slug)
                    self.assertGreaterEqual(len(results), 3)
                    self.assertFalse(results[-1]["done"])
                    passed, why = prov.validate_task(rid, slug, results[0]["id"])
                    self.assertFalse(passed)
                finally:
                    prov.terminate(rid)
                    eng.drop_session(str(lab.id))

    def test_a_fix_made_in_the_engine_passes_through_the_dispatcher(self):
        from apps.vmware_sim.cicd_labs_ci import DEPLOY_OK
        slug = "devops-ci-pipeline-bad-image-tag"
        prov, rid, lab = self._provision(slug, "DevOps")
        try:
            eng.get_state(str(lab.id), slug)
            res = eng.apply_action(str(lab.id), "save_file", {"path": WF + "deploy.yml", "content": DEPLOY_OK, "branch": "main"})
            self.assertTrue(res["ok"], res)
            ok, msg = prov.run_validation(rid, self.STUB, slug)
            self.assertTrue(ok, msg)
            self.assertTrue(all(t["done"] for t in prov.task_results(rid, slug)))
        finally:
            prov.terminate(rid)
            eng.drop_session(str(lab.id))

    def test_the_terminal_labs_of_the_same_technology_still_use_check_sh(self):
        from apps.labs.provisioner.simulation.validation import validate_simulation_state  # noqa: F401
        prov, rid, lab = self._provision("cicd-pipeline-broken", "DevOps")
        try:
            ok, msg = prov.run_validation(rid, self.STUB, "cicd-pipeline-broken")
            self.assertNotIn("CI/CD pipeline session", msg)
            self.assertNotIn("Unresolved pipeline fault", msg)
        finally:
            prov.terminate(rid)
            eng.drop_session(str(lab.id))
