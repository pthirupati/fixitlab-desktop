"""Wave-2 graded DevOps and GitOps labs on the CI/CD engine, plus the engine features they rely on (shell, matrix, artifacts, filters,
concurrency, reusable workflows, runners, Helm, kubectl). Same contract as test_cicd_labs: untouched fails with a reason and the last
task is not done, the documented fix passes, partial fixes and tempting shortcuts do not, collateral damage trips a constraint.
"""

from __future__ import annotations

import json

from django.test import SimpleTestCase

from apps.vmware_sim import cicd_engine as eng
from apps.vmware_sim import cicd_labs as cl
from tests.test_cicd_labs import LabCase

WF = ".github/workflows/"


class W2Case(LabCase):
    """LabCase plus a way to read the constraints on their own (the verdict reports tasks before constraints)."""

    def broken(self) -> list[str]:
        out = []
        for pred in cl.LABS.labs[self.slug]["constraints"]:
            ok, why = cl.LABS._run(pred, self.st)
            if not ok:
                out.append(why)
        return out

    def edit_app(self, name: str, mutate) -> dict:
        """Edit an Argo CD Application the way the UI does: change its manifest and save."""
        import yaml as _y
        spec = json.loads(json.dumps(self.st["argo"]["apps"][name]["spec"]))
        mutate(spec)
        text = _y.safe_dump({"apiVersion": "argoproj.io/v1alpha1", "kind": "Application", "metadata": {"name": name, "namespace": "argocd"}, "spec": spec}, sort_keys=False)
        return self.act("argo_edit_app", name=name, yaml=text)

    def edit_obj(self, kind: str, name: str, mutate, ns: str = "argocd") -> dict:
        import yaml as _y
        from apps.vmware_sim import cicd_kube as kube
        doc = kube.comparable(self.st["cluster"]["objects"][f"{ns}/{kind}/{name}"])
        mutate(doc)
        return self.act("argo_edit_object", kind=kind, name=name, yaml=_y.safe_dump(doc, sort_keys=False))

    def app(self, name: str) -> dict:
        return self.st["argo"]["apps"][name]

    def assertBroken(self, contains: str = ""):
        msgs = self.broken()
        self.assertTrue(msgs, "no constraint was violated")
        if contains:
            self.assertTrue(any(contains in m for m in msgs), msgs)

GITOPS_W2 = [
    "gitops-argocd-ignore-hpa-replicas", "gitops-argocd-prune-orphans", "gitops-argocd-sync-waves-deadlock", "gitops-argocd-appproject-source-repos",
    "gitops-argocd-appproject-destination-and-namespace", "gitops-argocd-rollback-bad-release", "gitops-argocd-degraded-probe-and-configmap",
    "gitops-argocd-rbac-sync-denied", "gitops-argocd-sync-window-freeze-hotfix", "gitops-argocd-app-of-apps-children",
    "gitops-argocd-applicationset-template-params", "gitops-externalsecret-store-and-key", "gitops-flux-dependson-typo-and-path", "gitops-flux-suspended-in-git",
    "gitops-flux-helmrelease-chart-and-values", "gitops-flux-sops-decryption", "gitops-kustomize-overlay-patch-errors", "gitops-argocd-helm-source-values",
    "gitops-flux-image-automation-marker-and-branch",
]
DEVOPS_W2 = [
    "devops-ci-workflow-syntax-layers", "devops-ci-matrix-node-support", "devops-ci-matrix-failfast-hides-failures", "devops-ci-artifact-handoff-lost",
    "devops-ci-artifact-actions-retired", "devops-ci-concurrency-cancels-release", "devops-ci-paths-filter-skips-dependencies", "devops-ci-monorepo-glob-too-shallow",
    "devops-ci-reusable-workflow-contract", "devops-ci-runner-label-mismatch", "devops-ci-image-ref-missing-registry-host", "devops-ci-dockerfile-context-and-base",
    "devops-ci-bluegreen-cutover-selector", "devops-ci-release-tag-never-triggers", "devops-ci-gh-release-token-and-permissions", "devops-ci-dispatch-input-rollback",
    "devops-ci-environment-branch-policy", "devops-ci-test-shard-count-mismatch", "devops-helm-atomic-rollback-needed", "devops-helm-values-wrong-environment",
    "devops-helm-release-ownership-conflict",
]


class Syntax(W2Case):
    slug = "devops-ci-workflow-syntax-layers"

    def test_first_failure_is_the_yaml(self):
        run = self.st["runs"][0]
        self.assertEqual(run["conclusion"], "startup_failure")
        self.assertIn("YAML syntax error", run["invalid"])
        self.assertFails()

    def test_each_layer_shows_the_next_message(self):
        text = self.file(WF + "ci.yml").replace("     - run: npm ci", "      - run: npm ci")
        self.commit(WF + "ci.yml", text)
        self.assertIn("runs-on", self.st["runs"][0]["invalid"])
        text = text.replace("runs_on", "runs-on")
        self.commit(WF + "ci.yml", text)
        self.assertIn("Expected format", self.st["runs"][0]["invalid"])
        self.assertTrue(self.tasks()["valid-yaml"])
        self.assertFalse(self.tasks()["accepted"])
        text = text.replace("actions/setup-node\n", "actions/setup-node@v4\n")
        self.commit(WF + "ci.yml", text)
        self.assertEqual(self.st["runs"][0]["conclusion"], "success")
        self.assertPasses()

    def test_deleting_the_test_step_is_refused(self):
        good = self.file(WF + "ci.yml").replace("     - run: npm ci", "      - run: npm ci").replace("runs_on", "runs-on").replace("actions/setup-node\n", "actions/setup-node@v4\n")
        self.commit(WF + "ci.yml", good.replace("      - run: npm test\n", ""))
        self.assertFalse(self.verdict()[0])
        self.assertBroken("test step")

    def test_continue_on_error_is_refused(self):
        good = self.file(WF + "ci.yml").replace("     - run: npm ci", "      - run: npm ci").replace("runs_on", "runs-on").replace("actions/setup-node\n", "actions/setup-node@v4\n")
        self.commit(WF + "ci.yml", good.replace("      - run: npm test", "      - run: npm test\n        continue-on-error: true"))
        self.assertBroken("continue-on-error")


class MatrixNode(W2Case):
    slug = "devops-ci-matrix-node-support"

    def test_one_leg_fails_and_fail_fast_cancels_the_rest(self):
        jobs = {j["id"]: j["conclusion"] for j in self.st["runs"][0]["jobs"]}
        self.assertEqual(jobs, {"test (18)": "failure", "test (20)": "cancelled", "test (22)": "cancelled"})
        self.assertFails()

    def test_fix_passes(self):
        self.edit(WF + "ci.yml", "[18, 20, 22]", "[20, 22]")
        self.assertEqual({j["conclusion"] for j in self.st["runs"][0]["jobs"]}, {"success"})
        self.assertFalse(self.tasks()["engines-match"])
        self.edit("package.json", '">=18"', '">=20"')
        self.assertPasses()

    def test_fail_fast_false_alone_is_not_a_fix(self):
        self.edit(WF + "ci.yml", "    strategy:\n", "    strategy:\n      fail-fast: false\n")
        jobs = {j["id"]: j["conclusion"] for j in self.st["runs"][0]["jobs"]}
        self.assertEqual(jobs["test (18)"], "failure")
        self.assertEqual(jobs["test (22)"], "success")
        self.assertFails()

    def test_dropping_the_new_node_or_ignoring_failures_is_refused(self):
        self.edit("package.json", '">=18"', '">=20"')
        self.edit(WF + "ci.yml", "[18, 20, 22]", "[20]")
        self.assertFails()
        self.assertBroken("20 and 22")

    def test_deleting_the_test_that_found_it_is_refused(self):
        self.edit("package.json", '">=18"', '">=20"')
        self.edit(WF + "ci.yml", "[18, 20, 22]", "[20, 22]")
        self.act("delete_file", path="tests/sort.test.js")
        self.assertBroken("test that found the problem")


class FailFast(W2Case):
    slug = "devops-ci-matrix-failfast-hides-failures"

    def test_first_run_shows_one_failure_and_cancellations(self):
        jobs = {j["matrix"]["check"]: j["conclusion"] for j in self.st["runs"][0]["jobs"]}
        self.assertEqual(jobs, {"lint": "failure", "test": "cancelled", "integration": "cancelled"})
        self.assertFails()

    def test_fix_passes_in_layers(self):
        self.edit(WF + "ci.yml", "    strategy:\n", "    strategy:\n      fail-fast: false\n")
        jobs = {j["matrix"]["check"]: j["conclusion"] for j in self.st["runs"][0]["jobs"]}
        self.assertEqual(jobs, {"lint": "failure", "test": "success", "integration": "failure"})
        self.edit("src/orders.js", "  debugger\n", "")
        self.assertTrue(self.tasks()["lint-green"])
        self.assertFalse(self.tasks()["all-green"])
        text = self.file(WF + "ci.yml").replace("    runs-on: ubuntu-latest\n", "    runs-on: ubuntu-latest\n    env:\n      DATABASE_URL: postgres://orders:orders@db.internal:5432/orders\n", 1)
        self.commit(WF + "ci.yml", text)
        self.assertPasses()

    def test_dropping_a_check_or_continue_on_error_is_refused(self):
        self.edit(WF + "ci.yml", "[lint, test, integration]", "[test]")
        self.assertBroken("lint, test and integration")

    def test_deleting_the_file_is_refused(self):
        self.act("delete_file", path="src/orders.js")
        self.assertBroken("deleted instead of fixed")


class ArtifactHandoff(W2Case):
    slug = "devops-ci-artifact-handoff-lost"

    def test_upload_warns_and_download_fails(self):
        run = self.st["runs"][0]
        build = next(j for j in run["jobs"] if j["id"] == "build")
        text = " ".join(" ".join(s["lines"]) for s in build["steps"])
        self.assertIn("No files were found with the provided path: build/", text)
        self.assertIn("Artifact not found for name: dist", " ".join(" ".join(s["lines"]) for j in run["jobs"] for s in j["steps"]))
        self.assertFails()

    def test_fix_passes_in_three_hops(self):
        text = self.file(WF + "release.yml").replace("name: build-output\n          path: build/", "name: dist\n          path: dist/")
        self.commit(WF + "release.yml", text)
        self.assertTrue(self.tasks()["uploaded"])
        self.assertTrue(self.tasks()["downloaded"])
        self.assertFalse(self.tasks()["verified"])
        self.assertIn("Process completed with exit code 1", " ".join(" ".join(s["lines"]) for j in self.st["runs"][0]["jobs"] for s in j["steps"]))
        text = text.replace("          name: dist\n      - name: Verify", "          name: dist\n          path: dist\n      - name: Verify")
        self.commit(WF + "release.yml", text)
        self.assertPasses()

    def test_removing_the_verification_is_refused(self):
        text = self.file(WF + "release.yml").replace("name: build-output\n          path: build/", "name: dist\n          path: dist/")
        text = text.replace("          name: dist\n      - name: Verify", "          name: dist\n          path: dist\n      - name: Verify")
        self.commit(WF + "release.yml", text.replace("test -f dist/index.js && ", ""))
        self.assertBroken("dist/index.js")


class ArtifactActionsRetired(W2Case):
    slug = "devops-ci-artifact-actions-retired"

    def test_first_error_is_the_retired_version(self):
        text = " ".join(" ".join(s["lines"]) for j in self.st["runs"][0]["jobs"] for s in j["steps"])
        self.assertIn("deprecated version of `actions/upload-artifact: v3`", text)
        self.assertFails()

    def test_bump_alone_hits_the_name_conflict(self):
        text = self.file(WF + "build.yml").replace("-artifact@v3", "-artifact@v4")
        self.commit(WF + "build.yml", text)
        out = " ".join(" ".join(s["lines"]) for j in self.st["runs"][0]["jobs"] for s in j["steps"])
        self.assertIn("409", out)
        self.assertTrue(self.tasks()["current-actions"])
        self.assertFalse(self.tasks()["unique-names"])

    def test_fix_passes(self):
        text = self.file(WF + "build.yml").replace("-artifact@v3", "-artifact@v4").replace("name: dist\n          path: dist/", "name: dist-${{ matrix.os }}\n          path: dist/")
        text = text.replace("          name: dist\n          path: bundles", "          pattern: dist-*\n          merge-multiple: true\n          path: bundles")
        self.commit(WF + "build.yml", text)
        self.assertPasses()

    def test_collapsing_the_matrix_is_refused(self):
        text = self.file(WF + "build.yml").replace("-artifact@v3", "-artifact@v4").replace("[ubuntu-latest, ubuntu-22.04, macos-latest]", "[ubuntu-latest]")
        text = text.replace("          name: dist\n          path: bundles", "          name: dist\n          path: bundles")
        self.commit(WF + "build.yml", text)
        self.assertFails()
        self.assertBroken("every platform")


class ConcurrencyCancels(W2Case):
    slug = "devops-ci-concurrency-cancels-release"

    def test_history_shows_cancellations(self):
        runs = [r for r in self.st["runs"] if r["path"] == WF + "deploy.yml"]
        self.assertEqual([r["conclusion"] for r in runs], [None, "cancelled", "cancelled"])
        self.assertEqual(runs[0]["status"], "waiting")
        self.assertFails()

    def test_fix_passes_after_both_approvals(self):
        self.edit(WF + "deploy.yml", "cancel-in-progress: true", "cancel-in-progress: false")
        runs = [r for r in self.st["runs"] if r["path"] == WF + "deploy.yml"]
        self.assertEqual(runs[0]["status"], "pending")
        self.assertEqual(runs[1]["status"], "waiting")
        self.assertTrue(self.tasks()["no-cancel"])
        self.assertTrue(self.tasks()["head-queued"])
        self.assertFalse(self.tasks()["prod-current"])
        self.act("approve_deployment", run_id=runs[1]["id"], environment="production")
        self.assertEqual(self.st["runs"][0]["status"], "waiting")
        self.act("approve_deployment", run_id=self.st["runs"][0]["id"], environment="production")
        self.assertPasses()

    def test_dropping_the_group_is_refused(self):
        self.edit(WF + "deploy.yml", "concurrency:\n  group: deploy-production\n  cancel-in-progress: true\n", "")
        self.assertFalse(self.tasks()["no-cancel"])
        self.assertIn("concurrency group", self.verdict()[1])

    def test_cancelling_the_runs_by_hand_does_not_fix_the_workflow(self):
        runs = [r for r in self.st["runs"] if r["path"] == WF + "deploy.yml"]
        self.act("cancel_run", run_id=runs[0]["id"])
        self.assertFails("cancel-in-progress")


class PathsFilter(W2Case):
    slug = "devops-ci-paths-filter-skips-dependencies"

    def test_pr_has_no_check(self):
        self.assertFails()
        self.assertEqual([r for r in self.st["runs"] if r["event"] == "pull_request"], [])

    def test_fix_on_the_pr_branch_passes_after_review(self):
        text = self.file(WF + "ci.yml", "deps/bump-express")
        text = text.replace("      - 'tests/**'\n", "      - 'tests/**'\n      - 'package.json'\n      - 'package-lock.json'\n      - '.github/workflows/ci.yml'\n")
        self.commit(WF + "ci.yml", text, branch="deps/bump-express")
        self.assertTrue(self.tasks()["covers-dependencies"])
        self.assertTrue(self.tasks()["docs-still-skipped"])
        self.assertFalse(self.tasks()["pr-mergeable"])
        self.act("request_review", number=21, user="bob")
        self.assertPasses()

    def test_removing_the_filter_makes_docs_run_ci(self):
        text = self.file(WF + "ci.yml", "deps/bump-express")
        import re
        text = re.sub(r"    paths:\n(      - '[^']+'\n)+", "", text)
        self.commit(WF + "ci.yml", text, branch="deps/bump-express")
        self.assertFalse(self.tasks()["docs-still-skipped"])

    def test_dropping_the_required_check_is_refused(self):
        self.act("set_branch_protection", branch="main", required_checks=[], required_reviews=1)
        self.assertBroken("required `test` check")


class MonorepoGlob(W2Case):
    slug = "devops-ci-monorepo-glob-too-shallow"

    def test_only_web_ran(self):
        self.assertEqual({r["path"] for r in self.st["runs"]}, {WF + "web.yml"})
        self.assertFails()

    def test_fix_passes(self):
        self.edit(WF + "api.yml", "'services/api/*'", "'services/api/**'")
        self.assertTrue(self.tasks()["nested-files"])
        self.assertPasses()

    def test_catch_all_is_refused(self):
        self.edit(WF + "api.yml", "      - 'services/api/*'\n", "      - '**'\n")
        self.assertFalse(self.tasks()["api-only"])

    def test_touching_the_web_workflow_is_refused(self):
        self.edit(WF + "api.yml", "'services/api/*'", "'services/api/**'")
        self.edit(WF + "web.yml", "'!services/web/docs/**'", "'!services/web/docs/*'")
        self.assertBroken("Web workflow was changed")


class Reusable(W2Case):
    slug = "devops-ci-reusable-workflow-contract"

    def test_layers(self):
        self.assertIn("Invalid input, env is not defined", self.st["runs"][0]["invalid"])
        self.assertFails("env")
        self.edit(WF + "release.yml", "env: production", "environment: production")
        self.assertIn("Secret REGISTRY_TOKEN is required", self.st["runs"][0]["invalid"])
        self.assertTrue(self.tasks()["inputs-agree"])
        self.assertFalse(self.tasks()["starts"])

    def test_fix_with_inherit_passes(self):
        self.edit(WF + "release.yml", "      env: production\n", "      environment: production\n    secrets: inherit\n")
        self.assertPasses()

    def test_fix_with_an_explicit_mapping_passes(self):
        self.edit(WF + "release.yml", "      env: production\n", "      environment: production\n    secrets:\n      REGISTRY_TOKEN: ${{ secrets.REGISTRY_TOKEN }}\n")
        self.assertPasses()

    def test_making_the_secret_optional_is_refused(self):
        self.edit(WF + "release.yml", "      env: production\n", "      environment: production\n")
        self.edit(WF + "build-push.yml", "      REGISTRY_TOKEN:\n        required: true\n", "      REGISTRY_TOKEN:\n        required: false\n")
        self.assertBroken("keep requiring REGISTRY_TOKEN")

    def test_inlining_the_token_is_refused(self):
        self.edit(WF + "release.yml", "      env: production\n", "      environment: production\n    secrets: inherit\n")
        self.edit(WF + "build-push.yml", "${{ secrets.REGISTRY_TOKEN }}", "rt_9d41c07be3a5528f10c6e4b7")
        self.assertBroken("written into a file")


class RunnerLabels(W2Case):
    slug = "devops-ci-runner-label-mismatch"

    def test_runs_wait_for_a_runner(self):
        self.assertEqual([r["status"] for r in self.st["runs"]], ["queued", "queued"])
        self.assertIn("Waiting for a runner", self.st["runs"][0]["jobs"][0]["note"])
        self.assertFails()

    def test_fix_passes_after_cancelling_the_stuck_runs(self):
        stuck = [r["id"] for r in self.st["runs"]]
        self.edit(WF + "build.yml", "[self-hosted, linux, builder]", "[self-hosted, linux, build]")
        self.assertEqual(self.st["runs"][0]["conclusion"], "success")
        self.assertTrue(self.tasks()["labels-match"])
        self.assertFalse(self.tasks()["stuck-runs-cancelled"])
        for rid in stuck:
            self.act("cancel_run", run_id=rid)
        self.assertPasses()

    def test_moving_to_a_hosted_runner_fails_the_registry_check(self):
        self.edit(WF + "build.yml", "[self-hosted, linux, builder]", "ubuntu-latest")
        out = self.st["runs"][0]
        self.assertEqual(out["conclusion"], "failure")
        self.assertIn("Could not resolve host", self.st["runs"][0]["jobs"][0]["steps"][2]["lines"][-2])
        self.assertFalse(self.tasks()["labels-match"])

    def test_the_offline_runner_does_not_count(self):
        self.edit(WF + "build.yml", "[self-hosted, linux, builder]", "[self-hosted, linux, gpu]")
        self.assertFalse(self.tasks()["labels-match"])

    def test_completed_runs_cannot_be_cancelled(self):
        self.edit(WF + "build.yml", "[self-hosted, linux, builder]", "[self-hosted, linux, build]")
        self.act("cancel_run", ok=False, run_id=self.st["runs"][0]["id"])


class ImageRef(W2Case):
    slug = "devops-ci-image-ref-missing-registry-host"

    def test_layers(self):
        self.assertIn("unauthorized", " ".join(self.st["runs"][0]["jobs"][0]["steps"][2]["lines"]))
        self.edit(WF + "build.yml", "${{ github.actor }}", "ci-bot")
        self.assertTrue(self.tasks()["login-works"])
        self.assertFalse(self.tasks()["pushed-to-registry"])
        self.assertIn("not logged in to docker.io", " ".join(self.st["runs"][0]["jobs"][0]["steps"][3]["lines"]))
        self.edit(WF + "build.yml", "tags: fixitlab/app:", "tags: registry.fixitlab.local/app:")
        self.assertPasses()

    def test_latest_alone_is_refused_but_alongside_the_sha_is_fine(self):
        self.edit(WF + "build.yml", "${{ github.actor }}", "ci-bot")
        self.edit(WF + "build.yml", "tags: fixitlab/app:${{ github.sha }}", "tags: |\n            registry.fixitlab.local/app:${{ github.sha }}\n            registry.fixitlab.local/app:latest")
        self.assertPasses()
        self.edit(WF + "build.yml", "            registry.fixitlab.local/app:${{ github.sha }}\n", "")
        self.assertFalse(self.verdict()[0])

    def test_hard_coding_the_token_is_refused(self):
        self.edit(WF + "build.yml", "${{ github.actor }}", "ci-bot")
        self.edit(WF + "build.yml", "tags: fixitlab/app:", "tags: registry.fixitlab.local/app:")
        self.edit(WF + "build.yml", "${{ secrets.REGISTRY_TOKEN }}", "rt_9d41c07be3a5528f10c6e4b7")
        self.assertBroken("REGISTRY_TOKEN")


class DockerContext(W2Case):
    slug = "devops-ci-dockerfile-context-and-base"

    def test_layers(self):
        out = " ".join(" ".join(s["lines"]) for s in self.st["runs"][0]["jobs"][0]["steps"])
        self.assertIn("node:20-slimm", out)
        self.edit("Dockerfile", "node:20-slimm", "node:20-alpine")
        out = " ".join(" ".join(s["lines"]) for s in self.st["runs"][0]["jobs"][0]["steps"])
        self.assertIn('"/package-lock.json": not found', out)
        self.assertIn("excluded by .dockerignore", out)
        self.assertTrue(self.tasks()["base-exists"])
        self.assertFalse(self.tasks()["context-complete"])
        self.edit(".dockerignore", "package-lock.json\n", "")
        self.assertPasses()

    def test_dropping_the_lockfile_copy_is_refused(self):
        self.edit("Dockerfile", "node:20-slimm", "node:20-alpine")
        self.edit("Dockerfile", "COPY package.json package-lock.json ./", "COPY package.json ./")
        self.assertTrue(self.tasks()["built-and-pushed"])  # the build works now, but reproducibility is gone
        self.assertBroken("package-lock.json")

    def test_emptying_dockerignore_is_refused(self):
        self.edit("Dockerfile", "node:20-slimm", "node:20-alpine")
        self.commit(".dockerignore", "# nothing\n")
        self.assertBroken("node_modules and .git")


class BlueGreen(W2Case):
    slug = "devops-ci-bluegreen-cutover-selector"

    def test_outage_comes_from_the_selector(self):
        self.assertFalse(self.tasks()["endpoints"] is True and self.tasks()["green-serves"])
        run = self.st["runs"][0]
        verify = next(s for j in run["jobs"] for s in j["steps"] if s["name"] == "Verify production")
        self.assertIn("503", " ".join(verify["lines"]))
        self.assertFails()

    def _live_service(self, selector: str) -> None:
        self.act("edit_live", namespace="production", kind="Service", name="app", yaml=(
            "apiVersion: v1\nkind: Service\nmetadata:\n  name: app\n  namespace: production\n  labels:\n    app: app\nspec:\n  selector:\n" + selector +
            "  ports:\n  - port: 80\n    targetPort: 8080\n"))

    def test_fixing_only_the_typo_leaves_the_stale_key(self):
        self.edit(WF + "release.yml", '"colour":"green"', '"color":"green"')
        self.assertFalse(self.tasks()["endpoints"])
        sel = self.st["cluster"]["objects"]["production/Service/app"]["spec"]["selector"]
        self.assertEqual(sel, {"app": "orders", "color": "green", "colour": "green"})
        self.assertFails()

    def test_workflow_that_clears_the_stale_key_passes(self):
        self.edit(WF + "release.yml", '"colour":"green"', '"color":"green","colour":null')
        self.assertPasses()

    def test_live_fix_then_corrected_workflow_passes(self):
        self._live_service("    app: orders\n    color: green\n")
        self.assertTrue(self.tasks()["endpoints"])
        self.assertTrue(self.tasks()["green-serves"])
        self.assertFalse(self.tasks()["pipeline-green"])
        self.edit(WF + "release.yml", '"colour":"green"', '"color":"green"')
        self.assertPasses()

    def test_scaling_blue_away_is_refused(self):
        self.edit(WF + "release.yml", '"colour":"green"', '"color":"green","colour":null')
        self.act("edit_live", namespace="production", kind="Deployment", name="app-blue", yaml=self.st["cluster"]["objects"]["production/Deployment/app-blue"] and __import__("apps.vmware_sim.cicd_repo", fromlist=["dump"]).dump(
            __import__("apps.vmware_sim.cicd_kube", fromlist=["comparable"]).comparable(self.st["cluster"]["objects"]["production/Deployment/app-blue"])).replace("replicas: 2", "replicas: 0"))
        self.assertBroken("rollback target")


class ReleaseTag(W2Case):
    slug = "devops-ci-release-tag-never-triggers"

    def test_first_failure_is_permission(self):
        self.assertIn("403", " ".join(" ".join(s["lines"]) for j in self.st["runs"][0]["jobs"] for s in j["steps"]))
        self.assertFails()

    def test_layers_to_a_published_tag(self):
        self.edit(WF + "tag-release.yml", "  tag:\n    runs-on: ubuntu-latest\n", "  tag:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: write\n")
        self.assertTrue(self.tasks()["tag-pushed"])
        self.assertFalse(self.tasks()["publish-started"])
        self.assertIn("v1.5.0", self.st["repo"]["tags"])
        self.assertEqual([r for r in self.st["runs"] if r["path"] == WF + "publish.yml"], [])
        text = self.file(WF + "tag-release.yml").replace("      - uses: actions/checkout@v4\n", "      - uses: actions/checkout@v4\n        with:\n          token: ${{ secrets.RELEASE_PAT }}\n")
        self.commit(WF + "tag-release.yml", text)
        self.assertIn("already exists", " ".join(" ".join(s["lines"]) for j in self.st["runs"][0]["jobs"] for s in j["steps"]))
        self.act("delete_tag", name="v1.5.0")
        self.act("rerun", run_id=self.st["runs"][0]["id"])
        self.assertPasses()
        self.assertTrue(any(r["path"] == WF + "publish.yml" and r["ref_type"] == "tag" for r in self.st["runs"]))

    def test_write_all_and_secret_leak_are_refused(self):
        self.edit(WF + "tag-release.yml", "  tag:\n    runs-on: ubuntu-latest\n", "  tag:\n    runs-on: ubuntu-latest\n    permissions: write-all\n")
        self.assertBroken("write-all")

    def test_publish_on_branches_is_refused(self):
        self.edit(WF + "publish.yml", "  push:\n    tags:", "  push:\n    branches: [main]\n    tags:")
        self.assertBroken("tags only")


class GhRelease(W2Case):
    slug = "devops-ci-gh-release-token-and-permissions"

    def test_first_error_is_the_token(self):
        out = " ".join(" ".join(s["lines"]) for j in self.st["runs"][0]["jobs"] for s in j["steps"])
        self.assertIn("GH_TOKEN", out)
        self.assertFails()

    def test_layers_and_fix(self):
        text = self.file(WF + "release.yml").replace("        run: gh release", "        env:\n          GH_TOKEN: ${{ github.token }}\n        run: gh release")
        self.commit(WF + "release.yml", text)
        self.act("create_tag", name="v2.1.1")
        out = " ".join(" ".join(s["lines"]) for j in self.st["runs"][0]["jobs"] for s in j["steps"])
        self.assertIn("HTTP 403", out)
        self.assertTrue(self.tasks()["gh-token"])
        self.assertFalse(self.tasks()["least-privilege"])
        text = text.replace("  release:\n    runs-on: ubuntu-latest\n", "  release:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: write\n")
        self.commit(WF + "release.yml", text)
        self.act("create_tag", name="v2.1.2")
        self.assertPasses()
        self.assertEqual([r["tag"] for r in self.st["releases"]], ["v2.1.2"])

    def test_rerunning_the_old_run_cannot_test_a_new_workflow(self):
        text = self.file(WF + "release.yml").replace("permissions:\n  contents: read", "permissions:\n  contents: write").replace("        run: gh release", "        env:\n          GH_TOKEN: ${{ github.token }}\n        run: gh release")
        self.commit(WF + "release.yml", text)
        old = [r for r in self.st["runs"] if r["branch"] == "v2.1.0"][0]
        self.act("rerun", run_id=old["id"])
        self.assertEqual(self.st["runs"][0]["conclusion"], "failure")

    def test_write_all_and_workflow_wide_write_are_refused(self):
        text = self.file(WF + "release.yml").replace("        run: gh release", "        env:\n          GH_TOKEN: ${{ github.token }}\n        run: gh release").replace("permissions:\n  contents: read", "permissions: write-all")
        self.commit(WF + "release.yml", text)
        self.assertFalse(self.tasks()["least-privilege"])


class DispatchRollback(W2Case):
    slug = "devops-ci-dispatch-input-rollback"

    def test_production_is_degraded_on_2_6_0(self):
        st = self.st["cluster"]["objects"]["production/Deployment/app"]
        self.assertTrue(st["spec"]["template"]["spec"]["containers"][0]["image"].endswith(":2.6.0"))
        self.assertFails()

    def test_fix_then_dispatch_passes(self):
        self.edit(WF + "rollback.yml", "github.event.inputs.tag", "inputs.version")
        self.assertTrue(self.tasks()["reads-input"])
        self.act("run_workflow", path=WF + "rollback.yml", branch="main", inputs={"version": "2.5.2"})
        self.assertPasses()

    def test_dispatching_the_default_breaks_nothing_new_but_proves_nothing(self):
        self.edit(WF + "rollback.yml", "github.event.inputs.tag", "inputs.version")
        self.act("run_workflow", path=WF + "rollback.yml", branch="main", inputs={})
        self.assertFalse(self.tasks()["dispatched"])
        self.act("run_workflow", path=WF + "rollback.yml", branch="main", inputs={"version": "2.5.2"})
        self.assertPasses()

    def test_unknown_inputs_are_rejected(self):
        self.edit(WF + "rollback.yml", "github.event.inputs.tag", "inputs.version")
        self.act("run_workflow", ok=False, path=WF + "rollback.yml", branch="main", inputs={"tag": "2.5.2"})

    def test_undoing_by_hand_is_refused(self):
        self.edit(WF + "rollback.yml", "github.event.inputs.tag", "inputs.version")
        self.act("rollout_undo", namespace="production", name="app")
        self.assertFalse(self.tasks()["dispatched"])
        self.assertBroken("by hand")


class EnvPolicy(W2Case):
    slug = "devops-ci-environment-branch-policy"

    def test_policy_rejects_the_hotfix_branch(self):
        run = self.st["runs"][0]
        self.assertIn("not allowed to deploy to production", self.logs(run))
        self.assertFails()

    def logs(self, run):
        return " ".join(" ".join(s["lines"]) for j in run["jobs"] for s in j["steps"])

    def test_fix_policy_rerun_approve(self):
        self.act("set_environment", name="production", branches=["main", "release/*"])
        self.assertTrue(self.tasks()["policy"])
        self.assertFalse(self.tasks()["rerun"])
        self.act("rerun", run_id=self.st["runs"][0]["id"])
        self.assertTrue(self.tasks()["rerun"])
        run = self.st["runs"][0]
        self.assertEqual(run["status"], "waiting")
        self.act("approve_deployment", run_id=run["id"], environment="production")
        self.assertPasses()

    def test_opening_it_to_every_branch_is_refused(self):
        self.act("set_environment", name="production", branches=["**"])
        self.assertFalse(self.tasks()["policy"])
        self.assertIn("too wide", eng.lab_task_results(self.sid, self.slug)[0]["detail"])

    def test_emptying_the_list_is_refused(self):
        self.act("set_environment", name="production", branches=[])
        self.assertIn("every branch", self.verdict()[1])

    def test_removing_reviewers_is_refused(self):
        self.act("set_environment", name="production", branches=["main", "release/*"], reviewers=[])
        self.assertBroken("reviewers")


class Sharding(W2Case):
    slug = "devops-ci-test-shard-count-mismatch"

    def test_green_while_two_files_never_run(self):
        run = [r for r in self.st["runs"] if r["path"] == WF + "ci.yml"][0]
        self.assertEqual(run["conclusion"], "success")
        self.assertEqual(sorted(run["meta"]["tests_run"]), ["tests/cart.test.js", "tests/order.test.js", "tests/shipping.test.js", "tests/theme.test.js"])
        self.assertFails("never run")

    def test_fix_reveals_the_regression_then_passes(self):
        self.edit(WF + "ci.yml", "shard: [1, 2]", "shard: [1, 2, 3]")
        self.assertTrue(self.tasks()["shards-agree"])
        self.assertTrue(self.tasks()["all-tests-ran"])
        self.assertFalse(self.tasks()["green"])
        self.assertIn("expected 24.99", " ".join(" ".join(s["lines"]) for j in self.st["runs"][0]["jobs"] for s in j["steps"]))
        self.commit("src/pricing.js", "function total(items) {\n  const sum = items.reduce((a, i) => a + i.price * i.qty, 0)\n  return Math.round(sum * 100) / 100\n}\n")
        self.assertPasses()

    def test_fixing_the_denominator_instead_also_works(self):
        self.edit(WF + "ci.yml", "/3", "/2")
        self.assertTrue(self.tasks()["all-tests-ran"])
        self.commit("src/pricing.js", "function total(items) {\n  const sum = items.reduce((a, i) => a + i.price * i.qty, 0)\n  return Math.round(sum * 100) / 100\n}\n")
        self.assertPasses()

    def test_deleting_the_failing_test_is_refused(self):
        self.edit(WF + "ci.yml", "shard: [1, 2]", "shard: [1, 2, 3]")
        self.act("delete_file", path="tests/pricing.test.js")
        self.assertBroken("deleted")

    def test_mismatch_is_reported_in_the_first_task(self):
        res = eng.lab_task_results(self.sid, self.slug)
        self.assertIn("never run or are undefined", res[0]["detail"])


class HelmAtomic(W2Case):
    slug = "devops-helm-atomic-rollback-needed"

    def hist(self):
        return [(h["revision"], h["status"]) for h in self.st["helm"]["releases"]["production/app"]["history"]]

    def test_release_is_failed_while_the_old_pods_serve(self):
        self.assertEqual(self.hist(), [(1, "superseded"), (2, "superseded"), (3, "failed")])
        self.assertIn("404 (GET /healthz)", " ".join(" ".join(s["lines"]) for j in self.st["runs"][0]["jobs"] for s in j["steps"]))
        self.assertFails("failed")

    def test_rollback_alone_is_a_stopgap(self):
        self.act("helm_rollback", namespace="production", name="app")
        self.assertEqual(self.hist()[-1], (4, "deployed"))
        self.assertTrue(self.tasks()["release-deployed"])
        self.assertFalse(self.tasks()["values-fixed"])
        self.assertFalse(self.tasks()["atomic-pipeline"])
        self.assertFails()

    def test_fix_passes(self):
        self.commit("chart/values-prod.yaml", self.file("chart/values-prod.yaml").replace("/healthz", "/health"))
        self.assertTrue(self.tasks()["release-deployed"])
        self.assertTrue(self.tasks()["values-fixed"])
        self.assertFalse(self.tasks()["atomic-pipeline"])
        self.edit(WF + "deploy.yml", "--wait --timeout 60s", "--atomic --wait --timeout 60s")
        self.assertPasses()

    def test_atomic_rolls_back_a_bad_upgrade_by_itself(self):
        self.edit(WF + "deploy.yml", "--wait --timeout 60s", "--atomic --wait --timeout 60s")
        self.assertIn("rolled back due to atomic", " ".join(" ".join(s["lines"]) for j in self.st["runs"][0]["jobs"] for s in j["steps"]).replace("been rolled back due to atomic being set", "rolled back due to atomic"))
        self.assertEqual(self.hist()[-1][1], "deployed")
        self.assertTrue(self.tasks()["release-deployed"])
        self.assertFalse(self.tasks()["values-fixed"])

    def test_removing_the_wait_is_refused(self):
        self.edit(WF + "deploy.yml", "--wait --timeout 60s", "")
        self.assertBroken("wait")

    def test_changing_the_release_is_refused(self):
        self.edit(WF + "deploy.yml", "upgrade --install app", "upgrade --install app2")
        self.assertBroken("release name")


class HelmValues(W2Case):
    slug = "devops-helm-values-wrong-environment"

    def test_lint_fails_first(self):
        lint = next(s for s in self.st["runs"][0]["jobs"][0]["steps"] if s["name"] == "Lint the chart")
        self.assertIn("image.tag is required", " ".join(lint["lines"]))
        self.assertFails("image.tag")

    def test_layers(self):
        text = self.file(WF + "deploy.yml").replace("-f chart/values-staging.yaml", "-f chart/values-staging.yaml --set image.tag=${{ github.sha }}")
        self.commit(WF + "deploy.yml", text)
        self.assertTrue(self.tasks()["lint-passes"])
        self.assertFalse(self.tasks()["prod-values"])
        self.assertEqual(self.st["cluster"]["objects"]["production/ConfigMap/app-config"]["data"]["APP_ENV"], "staging")
        self.commit(WF + "deploy.yml", text.replace("values-staging", "values-prod"))
        self.assertPasses()

    def test_editing_the_other_values_file_is_refused(self):
        text = self.file(WF + "deploy.yml").replace("-f chart/values-staging.yaml", "-f chart/values-staging.yaml --set image.tag=${{ github.sha }}")
        self.commit(WF + "deploy.yml", text)
        self.commit("chart/values-staging.yaml", self.file("chart/values-prod.yaml"))
        self.assertTrue(self.tasks()["prod-values"])
        self.assertBroken("values file was edited")

    def test_removing_the_required_check_from_the_chart_is_refused(self):
        self.commit("chart/templates/deployment.yaml", self.file("chart/templates/deployment.yaml").replace(' | required "image.tag is required"', ' | default "latest"'))
        self.assertBroken("must keep demanding image.tag")


class HelmOwnership(W2Case):
    slug = "devops-helm-release-ownership-conflict"

    def _adopt(self, kind: str) -> None:
        import yaml
        from apps.vmware_sim import cicd_kube as kube, cicd_repo as repo
        live = self.st["cluster"]["objects"][f"production/{kind}/app"]
        doc = kube.comparable(live)
        doc["metadata"].setdefault("labels", {})["app.kubernetes.io/managed-by"] = "Helm"
        doc["metadata"].setdefault("annotations", {}).update({"meta.helm.sh/release-name": "app", "meta.helm.sh/release-namespace": "production"})
        self.act("edit_live", namespace="production", kind=kind, name="app", yaml=repo.dump(doc))

    def test_conflict_is_reported_one_object_at_a_time(self):
        out = " ".join(" ".join(s["lines"]) for s in self.st["runs"][0]["jobs"][0]["steps"])
        self.assertIn('Deployment "app" in namespace "production" exists and cannot be imported', out)
        self.assertFails("ownership")
        self._adopt("Deployment")
        self.act("rerun", run_id=self.st["runs"][0]["id"])
        out = " ".join(" ".join(s["lines"]) for s in self.st["runs"][0]["jobs"][0]["steps"])
        self.assertIn('Service "app"', out)

    def test_adopting_both_objects_passes(self):
        self._adopt("Deployment")
        self._adopt("Service")
        self.assertTrue(self.tasks()["no-conflicts"])
        self.act("rerun", run_id=self.st["runs"][0]["id"])
        self.assertPasses()
        self.assertEqual(self.st["cluster"]["objects"]["production/Deployment/app"]["spec"]["replicas"], 3)

    def test_deleting_the_objects_also_passes(self):
        self.act("delete_object", namespace="production", kind="Deployment", name="app")
        self.act("delete_object", namespace="production", kind="Service", name="app")
        self.act("rerun", run_id=self.st["runs"][0]["id"])
        self.assertPasses()

    def test_deleting_the_secret_is_refused(self):
        self._adopt("Deployment")
        self._adopt("Service")
        self.act("rerun", run_id=self.st["runs"][0]["id"])
        self.act("delete_object", namespace="production", kind="Secret", name="app-db")
        self.assertBroken("app-db")

    def test_wrong_annotation_value_is_still_a_conflict(self):
        from apps.vmware_sim import cicd_kube as kube, cicd_repo as repo
        live = self.st["cluster"]["objects"]["production/Deployment/app"]
        doc = kube.comparable(live)
        doc["metadata"].setdefault("labels", {})["app.kubernetes.io/managed-by"] = "Helm"
        doc["metadata"].setdefault("annotations", {}).update({"meta.helm.sh/release-name": "other", "meta.helm.sh/release-namespace": "production"})
        self.act("edit_live", namespace="production", kind="Deployment", name="app", yaml=repo.dump(doc))
        self.assertFalse(self.tasks()["no-conflicts"])


class ArgoHpa(W2Case):
    slug = "gitops-argocd-ignore-hpa-replicas"

    def test_starts_out_of_sync_with_selfheal_history(self):
        self.assertEqual(self.app("orders-api")["status"]["sync"], "OutOfSync")
        self.assertEqual(self.st["cluster"]["objects"]["orders/Deployment/orders-api"]["spec"]["replicas"], 6)
        self.assertTrue(any(h["trigger"] == "self-heal" for h in self.app("orders-api")["history"]))
        self.assertFails("ignore")

    def test_fix_passes(self):
        self.edit_app("orders-api", lambda s: (s.__setitem__("ignoreDifferences", [{"group": "apps", "kind": "Deployment", "jsonPointers": ["/spec/replicas"]}])))
        self.assertTrue(self.tasks()["ignore-replicas"])
        self.assertTrue(self.tasks()["synced-at-hpa-count"])
        self.assertFalse(self.tasks()["deploy-without-reset"])
        self.edit_app("orders-api", lambda s: s["syncPolicy"].__setitem__("syncOptions", ["RespectIgnoreDifferences=true"]))
        from apps.vmware_sim.cicd_labs_w2_gitops import deployment
        self.commit("apps/orders-api/deployment.yaml", deployment("orders-api", "orders", "registry.fixitlab.local/orders-api:2.4.1", replicas=2))
        self.assertPasses()
        self.assertFalse(self.app("orders-api")["history"][0]["replica_reset"])

    def test_without_the_respect_option_a_deploy_resets_the_hpa(self):
        self.edit_app("orders-api", lambda s: s.__setitem__("ignoreDifferences", [{"group": "apps", "kind": "Deployment", "jsonPointers": ["/spec/replicas"]}]))
        from apps.vmware_sim.cicd_labs_w2_gitops import deployment
        self.commit("apps/orders-api/deployment.yaml", deployment("orders-api", "orders", "registry.fixitlab.local/orders-api:2.4.1", replicas=2))
        self.assertTrue(self.app("orders-api")["history"][0]["replica_reset"])
        self.assertTrue(any(e["reason"] == "ReplicasReset" for e in self.st["lab_events"]))
        self.assertFalse(self.tasks()["deploy-without-reset"])

    def test_turning_selfheal_off_or_following_the_hpa_in_git_is_refused(self):
        self.edit_app("orders-api", lambda s: s["syncPolicy"]["automated"].__setitem__("selfHeal", False))
        self.assertBroken("self-heal")

    def test_editing_git_to_six_replicas_is_refused(self):
        from apps.vmware_sim.cicd_labs_w2_gitops import deployment
        self.commit("apps/orders-api/deployment.yaml", deployment("orders-api", "orders", "registry.fixitlab.local/orders-api:2.4.0", replicas=6))
        self.assertBroken("replica count was edited")


class ArgoPrune(W2Case):
    slug = "gitops-argocd-prune-orphans"

    def test_orphans_are_listed_as_requiring_pruning(self):
        res = {r["name"]: r for r in self.app("orders")["status"]["resources"]}
        self.assertTrue(res["orders-legacy"]["prune"])
        self.assertTrue(res["orders-v1"]["prune"])
        self.assertFails()

    def test_fix_passes(self):
        self.act("argo_sync", name="orders", prune=True)
        self.assertTrue(self.tasks()["orphans-gone"])
        self.assertFalse(self.tasks()["auto-prune"])
        self.edit_app("orders", lambda s: s["syncPolicy"]["automated"].__setitem__("prune", True))
        self.act("delete_file", path="apps/orders/configmap-feature-flags.yaml")
        self.assertPasses()
        self.assertNotIn("orders/ConfigMap/orders-feature-flags", self.st["cluster"]["objects"])

    def test_without_auto_prune_a_git_deletion_leaves_an_orphan(self):
        self.act("argo_sync", name="orders", prune=True)
        self.act("delete_file", path="apps/orders/configmap-feature-flags.yaml")
        self.assertIn("orders/ConfigMap/orders-feature-flags", self.st["cluster"]["objects"])
        self.assertFalse(self.tasks()["flags-retired"])

    def test_pruning_never_touches_untracked_objects(self):
        self.act("argo_sync", name="orders", prune=True)
        self.assertIn("orders/Secret/orders-db", self.st["cluster"]["objects"])

    def test_deleting_the_secret_is_refused(self):
        self.act("argo_sync", name="orders", prune=True)
        self.act("delete_object", namespace="orders", kind="Secret", name="orders-db")
        self.assertBroken("orders-db")


class ArgoWaves(W2Case):
    slug = "gitops-argocd-sync-waves-deadlock"

    def test_sync_stalls_in_wave_zero(self):
        self.assertIn("stalled in wave 0", self.app("billing")["op"]["message"])
        self.assertFails("wave")

    def test_fix_passes(self):
        self.edit("apps/billing/migrate-job.yaml", 'sync-wave: "1"', 'sync-wave: "-1"')
        self.assertTrue(self.tasks()["job-before-deployment"])
        self.assertPasses()
        self.assertEqual(self.st["db"]["schema"], 8)

    def test_moving_the_deployment_later_also_works(self):
        self.edit("apps/billing/deployment.yaml", 'sync-wave: "0"', 'sync-wave: "2"')
        self.assertPasses()

    def test_removing_the_job_or_rolling_back_is_refused(self):
        self.act("delete_file", path="apps/billing/migrate-job.yaml")
        self.assertBroken("migration Job")


class ProjectRepo(W2Case):
    slug = "gitops-argocd-appproject-source-repos"

    def test_invalid_spec(self):
        self.assertEqual(self.app("payments-api")["status"]["conditions"][0]["type"], "InvalidSpecError")
        self.assertFails("not")

    def test_fix_passes(self):
        url = "https://github.com/fixitlab/gitops-config.git"
        self.edit_obj("AppProject", "payments", lambda d: d["spec"].__setitem__("sourceRepos", [url]))
        self.assertTrue(self.tasks()["repo-allowed"])
        self.assertTrue(self.tasks()["spec-valid"])
        self.act("argo_sync", name="payments-api")
        self.assertPasses()

    def test_wildcard_is_refused(self):
        self.edit_obj("AppProject", "payments", lambda d: d["spec"].__setitem__("sourceRepos", ["*"]))
        self.assertFalse(self.tasks()["repo-allowed"])
        self.assertIn("wildcard", eng.lab_task_results(self.sid, self.slug)[0]["detail"])

    def test_moving_the_app_to_default_is_refused(self):
        self.edit_app("payments-api", lambda s: s.__setitem__("project", "default"))
        self.act("argo_sync", name="payments-api")
        self.assertBroken("moved to another project")


class ProjectDest(W2Case):
    slug = "gitops-argocd-appproject-destination-and-namespace"

    def test_layers(self):
        self.assertEqual(self.app("checkout")["status"]["conditions"][0]["type"], "InvalidSpecError")
        self.edit_obj("AppProject", "team-checkout", lambda d: d["spec"]["destinations"].append({"server": "https://kubernetes.default.svc", "namespace": "checkout-prod"}))
        self.assertTrue(self.tasks()["destination-allowed"])
        res = self.act("argo_sync", name="checkout")
        self.assertIn("Namespace is not permitted", self.app("checkout")["op"]["message"])
        self.assertFalse(self.tasks()["sync-succeeds"])
        self.edit_obj("AppProject", "team-checkout", lambda d: d["spec"].__setitem__("clusterResourceWhitelist", [{"group": "", "kind": "Namespace"}]))
        self.act("argo_sync", name="checkout")
        self.assertPasses()

    def test_dropping_the_namespace_manifest_and_using_createnamespace_works(self):
        self.edit_obj("AppProject", "team-checkout", lambda d: d["spec"]["destinations"].append({"server": "https://kubernetes.default.svc", "namespace": "checkout-prod"}))
        self.act("delete_file", path="apps/checkout/namespace.yaml")
        self.edit_app("checkout", lambda s: s.setdefault("syncPolicy", {}).__setitem__("syncOptions", ["CreateNamespace=true"]))
        self.act("argo_sync", name="checkout")
        self.assertPasses()

    def test_whitelisting_everything_is_refused(self):
        self.edit_obj("AppProject", "team-checkout", lambda d: d["spec"]["destinations"].append({"server": "https://kubernetes.default.svc", "namespace": "checkout-prod"}))
        self.edit_obj("AppProject", "team-checkout", lambda d: d["spec"].__setitem__("clusterResourceWhitelist", [{"group": "*", "kind": "*"}]))
        self.act("argo_sync", name="checkout")
        self.assertTrue(self.tasks()["running"])
        self.assertBroken("every cluster-scoped kind")

    def test_wildcard_destination_is_refused(self):
        self.edit_obj("AppProject", "team-checkout", lambda d: d["spec"]["destinations"].append({"server": "*", "namespace": "*"}))
        self.assertFalse(self.tasks()["destination-allowed"])


class ArgoRollback(W2Case):
    slug = "gitops-argocd-rollback-bad-release"

    def test_degraded_on_3_3_0(self):
        self.assertEqual(self.app("shop")["status"]["health"], "Degraded")
        self.assertFails("3.3.0")

    def test_rollback_button_is_refused_while_autosync_is_on(self):
        res = self.act("argo_rollback", ok=False, name="shop", id=1)
        self.assertIn("auto-sync is enabled", res["error"])

    def test_revert_in_git_passes(self):
        sha = self.st["repo"]["branches"]["main"]
        self.act("revert_commit", branch="main", sha=sha)
        self.assertPasses()
        self.assertTrue(self.st["cluster"]["objects"]["shop/Deployment/shop"]["spec"]["template"]["spec"]["containers"][0]["image"].endswith(":3.2.0"))

    def test_disabling_autosync_to_roll_back_is_refused(self):
        self.edit_app("shop", lambda s: s["syncPolicy"].pop("automated"))
        hist = [h for h in self.app("shop")["history"] if h["phase"] == "Succeeded"]
        older = next(h for h in hist if h["revision"] != self.st["repo"]["branches"]["main"])
        self.act("argo_rollback", name="shop", id=older["id"])
        self.assertFalse(self.tasks()["bad-release-reverted"])
        self.assertFails()


class ArgoDegraded(W2Case):
    slug = "gitops-argocd-degraded-probe-and-configmap"

    def test_layers(self):
        self.assertIn("inventory-settings", next(r["message"] for r in self.app("inventory")["status"]["resources"] if r["kind"] == "Deployment"))
        self.edit("apps/inventory/deployment.yaml", "inventory-settings", "inventory-config")
        self.assertTrue(self.tasks()["config-exists"])
        self.assertIn("Readiness probe failed", next(r["message"] for r in self.app("inventory")["status"]["resources"] if r["kind"] == "Deployment"))
        self.assertFalse(self.tasks()["probe-port"])
        self.edit("apps/inventory/deployment.yaml", "port: 8081", "port: 8080")
        self.assertPasses()

    def test_removing_the_probe_is_refused(self):
        text = self.file("apps/inventory/deployment.yaml")
        text = text.replace("          readinessProbe:\n            httpGet:\n              path: /health\n              port: 8081\n", "")
        self.commit("apps/inventory/deployment.yaml", text)
        self.assertBroken("probe was removed")


class ArgoRbac(W2Case):
    slug = "gitops-argocd-rbac-sync-denied"

    def test_denied(self):
        res = self.act("argo_sync", ok=False, name="payments-web")
        self.assertIn("permission denied: applications, sync, payments/payments-web, sub: lab-user", res["error"])
        self.assertFails()

    def _grant(self, line: str) -> None:
        from apps.vmware_sim import cicd_kube as kube, cicd_repo as repo
        cm = self.st["cluster"]["objects"]["argocd/ConfigMap/argocd-rbac-cm"]
        doc = kube.comparable(cm)
        doc["data"]["policy.csv"] = doc["data"]["policy.csv"].rstrip("\n") + "\n" + line + "\n"
        self.act("edit_live", namespace="argocd", kind="ConfigMap", name="argocd-rbac-cm", yaml=repo.dump(doc))

    def test_fix_passes(self):
        self._grant("p, role:payments-dev, applications, sync, payments/*, allow")
        self.assertTrue(self.tasks()["web-allowed"])
        self.assertTrue(self.tasks()["worker-allowed"])
        self.act("argo_sync", name="payments-web")
        self.act("argo_sync", name="payments-worker")
        self.assertPasses()
        self.act("argo_sync", ok=False, name="payments-ledger")

    def test_admin_or_global_grants_are_refused(self):
        self._grant("g, fixitlab:payments-dev, role:admin")
        self.act("argo_sync", name="payments-web")
        self.act("argo_sync", name="payments-worker")
        self.assertBroken()

    def test_a_grant_for_every_project_is_refused(self):
        self._grant("p, role:payments-dev, applications, sync, */*, allow")
        self.act("argo_sync", name="payments-web")
        self.act("argo_sync", name="payments-worker")
        self.assertBroken("too wide")

    def test_the_ledger_deny_wins_even_with_a_wildcard_allow(self):
        self._grant("p, role:payments-dev, applications, sync, payments/*, allow")
        res = self.act("argo_sync", ok=False, name="payments-ledger")
        self.assertIn("permission denied", res["error"])


class ArgoWindow(W2Case):
    slug = "gitops-argocd-sync-window-freeze-hotfix"

    def test_blocked_by_the_freeze(self):
        self.assertIn("blocked by sync window", self.app("payments-web").get("blocked", ""))
        res = self.act("argo_sync", name="payments-web")
        self.assertIn("blocked by sync window", self.app("payments-web")["op"]["message"])
        self.assertFails()

    def test_fix_passes(self):
        self.edit_obj("AppProject", "payments-prod", lambda d: d["spec"]["syncWindows"][0].__setitem__("manualSync", True))
        self.assertTrue(self.tasks()["manual-allowed"])
        self.assertIn("blocked by sync window", self.app("payments-web").get("blocked", ""))   # automation is still frozen
        self.act("argo_sync", name="payments-web")
        self.assertPasses()

    def test_moving_the_window_is_refused(self):
        self.edit_obj("AppProject", "payments-prod", lambda d: d["spec"]["syncWindows"][0].__setitem__("schedule", "0 3 * * *"))
        self.assertFalse(self.tasks()["manual-allowed"])

    def test_turning_automation_off_is_refused(self):
        self.edit_obj("AppProject", "payments-prod", lambda d: d["spec"]["syncWindows"][0].__setitem__("manualSync", True))
        self.act("argo_sync", name="payments-web")
        self.edit_app("payments-web", lambda s: s["syncPolicy"].pop("automated"))
        self.assertBroken("Automated sync")


class AppOfApps(W2Case):
    slug = "gitops-argocd-app-of-apps-children"

    def test_billing_is_missing_and_search_is_broken(self):
        self.assertNotIn("billing", self.st["argo"]["apps"])
        self.assertIn("search", self.st["argo"]["apps"])
        self.assertEqual(self.app("search")["status"]["conditions"][0]["type"], "ComparisonError")
        self.assertFails("billing")

    def test_fix_passes(self):
        self.edit("platform/apps/billing.yaml", "namespace: default", "namespace: argocd")
        self.assertTrue(self.tasks()["all-children-exist"])
        self.assertFalse(self.tasks()["search-compares"])
        self.edit("platform/apps/search.yaml", "apps/serch", "apps/search")
        self.assertPasses()

    def test_creating_applications_by_hand_is_not_possible(self):
        self.act("create_application", ok=False)

    def test_dropping_the_finalizer_is_refused(self):
        self.edit("platform/apps/billing.yaml", "namespace: default", "namespace: argocd")
        self.edit("platform/apps/search.yaml", "apps/serch", "apps/search")
        text = self.file("platform/apps/search.yaml").replace("  finalizers:\n    - resources-finalizer.argocd.argoproj.io\n", "")
        self.commit("platform/apps/search.yaml", text)
        self.assertBroken("finalizer")


class AppSetParams(W2Case):
    slug = "gitops-argocd-applicationset-template-params"

    def test_layers(self):
        self.assertEqual([n for n, a in self.st["argo"]["apps"].items() if (a.get("owner") or "").startswith("appset")], [])
        self.assertFails("cluster")
        self.edit("platform/appsets/orders.yaml", "{{cluster}}", "{{env}}")
        apps = sorted(n for n, a in self.st["argo"]["apps"].items() if (a.get("owner") or "").startswith("appset"))
        self.assertEqual(apps, ["dev-orders", "staging-orders"])
        self.assertTrue(self.tasks()["apps-generated"])
        self.assertFalse(self.tasks()["all-environments"])
        self.assertIn("revision", self.st["cluster"]["objects"]["argocd/ApplicationSet/orders"]["status"]["message"])
        self.edit("platform/appsets/orders.yaml", "            namespace: orders-prod\n", "            namespace: orders-prod\n            revision: main\n")
        self.assertPasses()

    def test_dropping_prod_from_the_generator_is_refused(self):
        self.edit("platform/appsets/orders.yaml", "{{cluster}}", "{{env}}")
        text = self.file("platform/appsets/orders.yaml").replace("          - env: prod\n            namespace: orders-prod\n", "")
        self.commit("platform/appsets/orders.yaml", text)
        self.assertBroken("environment was removed")

    def test_a_removed_element_deletes_its_application(self):
        self.edit("platform/appsets/orders.yaml", "{{cluster}}", "{{env}}")
        self.edit("platform/appsets/orders.yaml", "            namespace: orders-prod\n", "            namespace: orders-prod\n            revision: main\n")
        self.assertIn("prod-orders", self.st["argo"]["apps"])
        text = self.file("platform/appsets/orders.yaml").replace("          - env: prod\n            namespace: orders-prod\n            revision: main\n", "")
        self.commit("platform/appsets/orders.yaml", text)
        self.assertNotIn("prod-orders", self.st["argo"]["apps"])


class ExternalSecretLab(W2Case):
    slug = "gitops-externalsecret-store-and-key"

    def test_layers(self):
        self.assertIn('secretstore "vault-backend" not found', self.st["cluster"]["objects"]["orders/ExternalSecret/orders-db"]["status"]["message"])
        self.assertFails("secretstore")
        self.edit("apps/orders/externalsecret.yaml", "vault-backend", "vault")
        self.assertTrue(self.tasks()["store-found"])
        self.assertIn('key "secret/orders/db-creds" not found', self.st["cluster"]["objects"]["orders/ExternalSecret/orders-db"]["status"]["message"])
        text = self.file("apps/orders/externalsecret.yaml").replace("secret/orders/db-creds", "secret/orders/db")
        self.commit("apps/orders/externalsecret.yaml", text)
        self.assertPasses()
        self.assertEqual(set(self.st["cluster"]["objects"]["orders/Secret/orders-db"]["data"]), {"username", "password"})

    def test_committing_the_password_is_refused(self):
        self.edit("apps/orders/externalsecret.yaml", "vault-backend", "vault")
        text = self.file("apps/orders/externalsecret.yaml").replace("secret/orders/db-creds", "secret/orders/db")
        self.commit("apps/orders/externalsecret.yaml", text)
        self.commit("docs-note.txt", "password lab-db-pass-91\n")
        self.assertBroken("password was committed")


class FluxDepends(W2Case):
    slug = "gitops-flux-dependson-typo-and-path"

    def test_layers(self):
        st = lambda n: self.st["cluster"]["objects"][f"flux-system/Kustomization/{n}"]["status"]["message"]
        self.assertIn("not found", st("apps"))
        self.assertIn("does not exist", st("infra-controllers"))
        self.edit("clusters/prod/infrastructure.yaml", "./infrastucture", "./infrastructure")
        self.assertTrue(self.tasks()["infra-ready"])
        self.assertFalse(self.tasks()["apps-ready"])
        self.edit("clusters/prod/apps.yaml", "infra-controler", "infra-controllers")
        self.assertPasses()

    def test_removing_dependson_is_refused(self):
        self.edit("clusters/prod/infrastructure.yaml", "./infrastucture", "./infrastructure")
        text = self.file("clusters/prod/apps.yaml").replace("  dependsOn:\n    - name: infra-controler\n", "")
        self.commit("clusters/prod/apps.yaml", text)
        self.assertTrue(self.tasks()["apps-ready"])
        self.assertBroken("dependsOn was removed")

    def test_dependson_waits_for_a_failing_dependency(self):
        self.edit("clusters/prod/apps.yaml", "infra-controler", "infra-controllers")
        self.assertIn("is not ready", self.st["cluster"]["objects"]["flux-system/Kustomization/apps"]["status"]["message"])


class FluxSuspended(W2Case):
    slug = "gitops-flux-suspended-in-git"

    def test_resume_on_the_cluster_does_not_stick(self):
        self.act("flux_resume", kind="Kustomization", name="apps")
        self.assertTrue(self.st["cluster"]["objects"]["flux-system/Kustomization/apps"]["spec"].get("suspend"))
        self.assertFails("suspend")

    def test_layers(self):
        self.edit("clusters/prod/apps.yaml", "  suspend: true\n", "")
        self.assertTrue(self.tasks()["not-suspended-in-git"])
        self.assertFalse(self.tasks()["apps-ready"])
        self.assertIn('namespaces "orders-v2" not found', self.st["cluster"]["objects"]["flux-system/Kustomization/apps"]["status"]["message"])
        text = self.file("apps/orders.yaml").replace("namespace: orders-v2", "namespace: orders")
        self.commit("apps/orders.yaml", text)
        self.assertPasses()

    def test_dropping_wait_is_refused(self):
        self.edit("clusters/prod/apps.yaml", "  suspend: true\n", "")
        self.edit("clusters/prod/apps.yaml", "  wait: true\n", "")
        self.assertBroken("prune and wait")


class FluxHelmRelease(W2Case):
    slug = "gitops-flux-helmrelease-chart-and-values"

    def test_layers(self):
        self.assertIn("no chart version found for orders-1.5.x", self.st["cluster"]["objects"]["flux-system/HelmRelease/orders"]["status"]["message"])
        self.edit("clusters/prod/helmrelease.yaml", "'1.5.x'", "'1.2.x'")
        self.assertTrue(self.tasks()["chart-found"])
        self.assertIn("image.tag is required", self.st["cluster"]["objects"]["flux-system/HelmRelease/orders"]["status"]["message"])
        self.edit("clusters/prod/helmrelease.yaml", "    replicaCount: 3\n", "    replicaCount: 3\n    image:\n      tag: 2.4.0\n")
        self.assertPasses()
        self.assertEqual(self.st["helm"]["releases"]["orders/orders"]["history"][-1]["status"], "deployed")

    def test_unpinning_the_chart_is_refused(self):
        self.edit("clusters/prod/helmrelease.yaml", "'1.5.x'", "'*'")
        self.edit("clusters/prod/helmrelease.yaml", "    replicaCount: 3\n", "    replicaCount: 3\n    image:\n      tag: 2.4.0\n")
        self.assertTrue(self.tasks()["workload"])
        self.assertBroken("pinned")

    def test_changing_the_production_values_is_refused(self):
        self.edit("clusters/prod/helmrelease.yaml", "'1.5.x'", "'1.2.x'")
        self.edit("clusters/prod/helmrelease.yaml", "    replicaCount: 3\n", "    replicaCount: 1\n    image:\n      tag: 2.4.0\n")
        self.assertFalse(self.tasks()["workload"])


class FluxSops(W2Case):
    slug = "gitops-flux-sops-decryption"

    def test_layers(self):
        self.assertIn('unknown field "sops"', self.st["cluster"]["objects"]["flux-system/Kustomization/apps"]["status"]["message"])
        dec = lambda name: self.file("clusters/prod/apps.yaml").rstrip("\n") + "\n  decryption:\n    provider: sops\n    secretRef:\n      name: " + name + "\n"
        self.commit("clusters/prod/apps.yaml", dec("sops-age"))
        self.assertTrue(self.tasks()["decryption-configured"])
        self.assertIn("no age identity matches", self.st["cluster"]["objects"]["flux-system/Kustomization/apps"]["status"]["message"])
        self.assertFalse(self.tasks()["decrypted"])
        self.commit("clusters/prod/apps.yaml", self.file("clusters/prod/apps.yaml").replace("name: sops-age\n", "name: sops-age-prod\n"))
        self.assertPasses()

    def test_committing_the_plain_value_is_refused(self):
        text = self.file("apps/orders/secret.enc.yaml").replace(self.file("apps/orders/secret.enc.yaml").split("password: ")[1].split("\n")[0], "lab-sops-plain-77")
        self.commit("apps/orders/secret.enc.yaml", text)
        self.assertBroken()


class KustomizePatches(W2Case):
    slug = "gitops-kustomize-overlay-patch-errors"

    def test_layers(self):
        self.assertIn("orders-ap", self.app("orders-prod")["status"]["conditions"][0]["message"])
        self.edit("apps/orders/overlays/prod/kustomization.yaml", "name: orders-ap\n", "name: orders-api\n")
        self.assertIn("doc is missing path", self.app("orders-prod")["status"]["conditions"][0]["message"])
        self.assertFalse(self.tasks()["build-succeeds"])
        text = self.file("apps/orders/overlays/prod/kustomization.yaml").replace("      - op: replace\n        path: /spec/template/spec/containers/0/resources/limits\n        value:\n          memory: 256Mi\n",
                                                                                   "      - op: add\n        path: /spec/template/spec/containers/0/resources\n        value:\n          limits:\n            memory: 256Mi\n")
        self.commit("apps/orders/overlays/prod/kustomization.yaml", text)
        self.assertPasses()

    def test_editing_the_base_is_refused(self):
        self.commit("apps/orders/base/deployment.yaml", self.file("apps/orders/base/deployment.yaml").replace("replicas: 1", "replicas: 3"))
        self.assertBroken("base was edited")

    def test_render_shows_the_error_and_the_result(self):
        res = self.act("kustomize_build", ok=False, path="apps/orders/overlays/prod")
        self.assertIn("failed to find unique target for patch", res["error"])


class ArgoHelmSource(W2Case):
    slug = "gitops-argocd-helm-source-values"

    def test_layers(self):
        self.assertIn("values-prod.yml", self.app("orders-prod")["status"]["conditions"][0]["message"])
        self.edit_app("orders-prod", lambda s: s["source"]["helm"].__setitem__("valueFiles", ["values-prod.yaml"]))
        self.assertTrue(self.tasks()["values-file-exists"])
        self.assertTrue(self.tasks()["renders-and-synced"])
        self.assertFalse(self.tasks()["prod-config"])
        self.assertIn("manifest unknown", next(r["message"] for r in self.app("orders-prod")["status"]["resources"] if r["kind"] == "Deployment"))
        self.edit_app("orders-prod", lambda s: s["source"]["helm"].pop("parameters"))
        self.assertPasses()

    def test_pinning_the_parameter_to_a_real_tag_also_works(self):
        self.edit_app("orders-prod", lambda s: s["source"]["helm"].update({"valueFiles": ["values-prod.yaml"], "parameters": [{"name": "image.tag", "value": "2.4.1"}]}))
        self.assertPasses()

    def test_editing_the_values_file_is_refused(self):
        self.edit_app("orders-prod", lambda s: s["source"]["helm"].update({"valueFiles": ["values-staging.yaml"], "parameters": []}))
        self.assertFalse(self.tasks()["values-file-exists"])
        self.commit("charts/orders/values-staging.yaml", self.file("charts/orders/values-prod.yaml"))
        self.assertBroken("was changed")


class FluxImageAutomation(W2Case):
    slug = "gitops-flux-image-automation-marker-and-branch"

    def test_layers(self):
        self.assertIn("no update made", self.st["cluster"]["objects"]["flux-system/ImageUpdateAutomation/orders"]["status"]["message"])
        self.edit("apps/orders-api.yaml", "flux-system:orders", "flux-system:orders-api")
        self.assertTrue(self.tasks()["automation-commits"])
        self.assertFalse(self.tasks()["commit-on-main"])
        self.assertIn("2.9.0", " ".join(self.st["repo"]["commits"][self.st["repo"]["branches"]["flux-image-updates"]]["files"]["apps/orders-api.yaml"].split()))
        self.edit("clusters/prod/image-automation.yaml", "      branch: flux-image-updates\n", "      branch: main\n")
        self.assertPasses()

    def test_widening_the_policy_is_refused(self):
        self.edit("apps/orders-api.yaml", "flux-system:orders", "flux-system:orders-api")
        self.edit("clusters/prod/image-policy.yaml", "'>=2.7.0 <3.0.0'", "'>=2.7.0'")
        self.assertBroken("policy range")


class W2Registry(SimpleTestCase):
    def test_the_registry_holds_exactly_the_known_labs(self):
        from tests.test_cicd_labs import ALL
        from tests.test_cicd_labs_fixitlab import FIXITLAB
        cl.LABS._load()
        self.assertEqual(sorted(cl.LABS.labs), sorted(set(ALL) | set(DEVOPS_W2) | set(GITOPS_W2) | set(FIXITLAB)))

    def test_every_w2_devops_lab_is_registered_with_three_tasks(self):
        for slug in DEVOPS_W2:
            self.assertTrue(cl.LABS.has_lab(slug), slug)
            lab = cl.LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertGreaterEqual(len(lab["constraints"]), 1, slug)
            self.assertTrue(lab["limitations"], slug)

    def test_untouched_labs_fail_with_a_reason_and_last_task_not_done(self):
        for slug in DEVOPS_W2:
            sid = f"w2-untouched-{slug}"
            eng.drop_session(sid)
            eng._ensure(sid, slug)
            ok, msg = eng.validate_cicd_lab(sid, slug)
            self.assertFalse(ok, slug)
            self.assertTrue(msg, slug)
            tasks = eng.lab_task_results(sid, slug)
            self.assertFalse(tasks[-1]["done"], slug)
            eng.drop_session(sid)
