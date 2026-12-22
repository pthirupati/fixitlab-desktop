"""Graded DevOps labs: GitHub Actions pipelines that fail for a real cause.

Each lab is a repository whose history was replayed through the workflow runner, so the failing run on screen is the product of
the YAML in the repository, not a scripted log. The learner edits files (committing re-triggers the workflows), changes
settings, or operates the cluster. Tasks are predicates over the repository, the runs, the settings and the cluster.
"""

from __future__ import annotations

import json

from . import cicd_actions as actions
from . import cicd_kube as kube
from . import cicd_labs as cl
from .cicd_graded import P, pred
from .cicd_labs import APP_IMAGE, LABS, REGISTRY

WF = ".github/workflows/"
KUBECONFIG = "apiVersion: v1\nkind: Config\nclusters:\n- name: prod\n  cluster:\n    server: https://k8s.fixitlab.local:6443\nusers:\n- name: ci\n  user:\n    token: kube-ci-token\n"


def lock(*pkgs: str) -> str:
    return json.dumps({"name": "orders-api", "lockfileVersion": 3, "packages": {"": {"name": "orders-api"},
                       **{f"node_modules/{p}": {"version": "1.0.0"} for p in pkgs}}}, indent=2) + "\n"


PACKAGE_JSON = json.dumps({"name": "orders-api", "version": "1.4.0", "scripts": {"test": "jest", "build": "node build.js"},
                           "dependencies": {"express": "^4.19.0"}}, indent=2) + "\n"
DOCKERFILE = "FROM node:20\nWORKDIR /app\nCOPY . .\nRUN npm ci --omit=dev\nEXPOSE 8080\nCMD [\"node\", \"src/server.js\"]\n"
SERVER_JS = ("const express = require('express')\nconst app = express()\n"
             "app.get('/health', (req, res) => res.send('ok'))\napp.get('/orders', (req, res) => res.json([]))\napp.listen(8080)\n")


def app_files(extra: dict | None = None) -> dict[str, str]:
    files = {"package.json": PACKAGE_JSON, "package-lock.json": lock("express", "jest"), "Dockerfile": DOCKERFILE,
             "src/server.js": SERVER_JS, "src/index.js": "module.exports = {}\n", "k8s/README.md": "Manifests live in the cluster repo.\n"}
    files.update(extra or {})
    return files


def seed_app_cluster(state: dict, *, image_tag: str = "bootstrap0", probe: str = "/health") -> None:
    cl.add_image(state, APP_IMAGE, image_tag, serves=["/health", "/orders"], port=8080, built_from="bootstrap")
    cl.add_deployment(state, "production", "app", f"{APP_IMAGE}:{image_tag}", replicas=2, probe=probe)
    state["ingress"]["orders.fixitlab.local"] = ["production", "app"]


def tasks_ui(state: dict, tabs: list[str], default: str = "actions") -> None:
    state["ui"] = {"tabs": tabs, "default": default}


# ── 1. deploy uses a tag the build never pushed ─────────────────────────────────────

DEPLOY_OK = '''name: Build and deploy
on:
  push:
    branches: [main]
env:
  IMAGE: registry.fixitlab.local/app
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: docker/login-action@v3
        with:
          registry: registry.fixitlab.local
          username: ci-bot
          password: ${{ secrets.REGISTRY_TOKEN }}
      - uses: docker/build-push-action@v5
        with:
          context: .
          push: true
          tags: ${{ env.IMAGE }}:${{ github.sha }}
  deploy:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: azure/k8s-set-context@v4
        with:
          kubeconfig: ${{ secrets.KUBE_CONFIG }}
      - name: Roll out
        run: |
          kubectl set image deployment/app app=${{ env.IMAGE }}:${{ github.sha }} -n production
          kubectl rollout status deployment/app -n production --timeout=60s
'''
DEPLOY_BAD = DEPLOY_OK.replace("app=${{ env.IMAGE }}:${{ github.sha }}", "app=${{ env.IMAGE }}:${{ github.ref_name }}-${{ github.run_number }}")


def _tag_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "deploy.yml": DEPLOY_OK})))
    cl.add_secret(state, "REGISTRY_TOKEN", "rt_0f3a91c2d47be85601aa9c3e")
    cl.add_token(state, REGISTRY, "ci-bot", "rt_0f3a91c2d47be85601aa9c3e")
    cl.add_secret(state, "KUBE_CONFIG", KUBECONFIG)
    seed_app_cluster(state)
    cl.replay(state, [({"src/server.js": SERVER_JS + "// paginate /orders\n"}, "feat: paginate the orders endpoint"),
                      ({WF + "deploy.yml": DEPLOY_BAD}, "ci: tag deploy images with branch and run number")])
    tasks_ui(state, ["actions", "code", "cluster", "registry"], "actions")


def _latest_main(p: P):
    run = p.latest(WF + "deploy.yml")
    return run


def _tag_t1(p: P):
    run = _latest_main(p)
    if not p.current(run):
        return False, "No pipeline run has used the current commit of main yet: change the workflow and commit it to main"
    meta = run.get("meta", {})
    pushed, deployed = meta.get("pushed", []), meta.get("deployed", [])
    if not deployed:
        return False, "The latest run never reached the deploy step"
    bad = [d for d in deployed if d not in pushed]
    if bad:
        return False, f"The deploy step used {bad[0].rsplit(':', 1)[-1][:24]} but the build job pushed {pushed[0].rsplit(':', 1)[-1][:24] if pushed else 'nothing'}"
    return True, ""


def _tag_t2(p: P):
    run = _latest_main(p)
    if not p.current(run):
        return False, "No pipeline run has used the current commit of main yet"
    if not p.run_ok(run):
        failed = next((j for j in run["jobs"] if j["conclusion"] == "failure"), None)
        return False, f"The pipeline run on the current commit failed{' in job ' + failed['id'] if failed else ''}"
    return True, ""


def _tag_t3(p: P):
    o = p.obj("production", "Deployment", "app")
    if not o:
        return False, "Deployment app is missing from production"
    image = o["spec"]["template"]["spec"]["containers"][0]["image"]
    name, tag = kube.split_image(image)
    prof, err = kube.image_profile(p.s, image)
    if prof is None:
        return False, f"production/app still points at {image}, which the registry does not have"
    if prof.get("built_from") != p.head():
        return False, "production/app is running an image that was not built from the current commit"
    st = kube.workload_status(p.s, o)
    return (st["health"] == "Healthy"), f"production/app is {st['health']}: {st.get('reason', '')}"


def _tag_keep_build(p: P):
    wf = p.workflow(WF + "deploy.yml")
    if not wf:
        return False, "The workflow file is missing or invalid"
    steps = (wf.get("jobs", {}).get("build") or {}).get("steps", [])
    if not any(str(s.get("uses", "")).startswith("docker/build-push-action") and str((s.get("with") or {}).get("push")).lower() == "true" for s in steps):
        return False, "The build job no longer builds and pushes the image"
    return True, ""


def _tag_keep_gate(p: P):
    wf = p.workflow(WF + "deploy.yml")
    deploy = (wf or {}).get("jobs", {}).get("deploy") or {}
    text = " ".join(str(s.get("run", "")) for s in deploy.get("steps", []))
    if "rollout status" not in text:
        return False, "The rollout-status health gate was removed from the deploy job"
    if ":latest" in text or ":latest" in json.dumps(wf):
        return False, "A mutable :latest tag must not be used for deployments"
    needs = deploy.get("needs")
    if "build" not in ([needs] if isinstance(needs, str) else needs or []):
        return False, "The deploy job must still wait for the build job (needs: build)"
    return True, ""


LABS.register(
    "devops-ci-pipeline-bad-image-tag", title="Deploy fails with ImagePullBackOff after a CI tagging change",
    ticket="Every push to main builds and pushes an image, but the deploy job times out on `kubectl rollout status` and production keeps "
           "serving the old version. Find why the cluster cannot pull the image and fix the pipeline.",
    setup=_tag_setup,
    tasks=[
        ("same-tag", "The deploy step uses the image tag the build job pushed in the same run",
         "Open the failed run and compare the tag in `docker/build-push-action` with the tag in `kubectl set image`. Both are built from expressions.",
         pred(_tag_t1)),
        ("green", "The pipeline run on the current commit of main is green",
         "Commit the corrected workflow to main; a push to main starts the run automatically.",
         pred(_tag_t2)),
        ("prod-new-image", "production/app runs the image built from the current commit and is Healthy",
         "Open the Cluster tab: the Deployment must be on the new tag with all pods ready, not on a tag that was never pushed.",
         pred(_tag_t3)),
    ],
    constraints=[pred(_tag_keep_build), pred(_tag_keep_gate)],
    limitations=["`kubectl rollout status` is modelled from the pod template: an image tag that is not in the registry cannot start."],
)


# ── 2. production kubeconfig lives in an environment the job never enters ────────────────

DEPLOY_NOENV = DEPLOY_OK


def _secret_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "deploy.yml": DEPLOY_NOENV})))
    cl.add_secret(state, "REGISTRY_TOKEN", "rt_71c2e90d3b5a46f8a1c07d92")
    cl.add_token(state, REGISTRY, "ci-bot", "rt_71c2e90d3b5a46f8a1c07d92")
    state["settings"]["environments"]["production"] = {"reviewers": ["lab-user", "bob"], "url": "https://orders.fixitlab.local"}
    cl.add_secret(state, "KUBE_CONFIG", KUBECONFIG, "environment:production")
    seed_app_cluster(state)
    cl.replay(state, [({"src/server.js": SERVER_JS + "// add order notes\n"}, "feat: allow notes on an order")])
    tasks_ui(state, ["actions", "code", "settings", "cluster"], "actions")


def _sec_t1(p: P):
    wf = p.workflow(WF + "deploy.yml")
    job = ((wf or {}).get("jobs") or {}).get("deploy") or {}
    env = job.get("environment")
    name = env.get("name") if isinstance(env, dict) else env
    if name != "production":
        return False, "The deploy job does not enter the production environment, so it cannot read that environment's secrets"
    return True, ""


def _sec_t2(p: P):
    run = p.latest(WF + "deploy.yml")
    if not p.current(run):
        return False, "No run has used the current commit of main yet"
    if run["status"] == "waiting":
        return False, "The deploy job is waiting for a required reviewer: review the deployment to production"
    if not p.run_ok(run):
        failed = next((j for j in run["jobs"] if j["conclusion"] == "failure"), None)
        return False, f"The run on the current commit failed{' in job ' + failed['id'] if failed else ''}"
    if "production" not in run.get("approvals", []):
        return False, "The deployment to production was not reviewed"
    return True, ""


def _sec_t3(p: P):
    return _tag_t3(p)


def _sec_no_repo_kubeconfig(p: P):
    if p.secret("KUBE_CONFIG", "repository"):
        return False, "KUBE_CONFIG exists at repository scope: the production credential would be readable by every workflow, including pull requests"
    env = p.secret("KUBE_CONFIG", "environment:production")
    if not env or "server:" not in env["value"]:
        return False, "The production environment's KUBE_CONFIG secret was changed or removed"
    return True, ""


def _sec_gate_kept(p: P):
    env = p.s["settings"]["environments"].get("production") or {}
    return (bool(env.get("reviewers")), "The required reviewers of the production environment were removed")


LABS.register(
    "github-actions-secret-missing", title="Deploy job cannot read the production kubeconfig",
    ticket="The deploy job fails right after checkout with an empty kubeconfig. The KUBE_CONFIG secret exists in the repository settings, "
           "so someone suggests copying it to the repository secrets. Find why the job cannot see it and fix it without widening access to production.",
    setup=_secret_setup,
    tasks=[
        ("job-environment", "The deploy job runs in the production environment",
         "Open the failed run and read the first error. Then open Settings: where does KUBE_CONFIG live? A job can only read an environment's secrets when it names that environment.",
         pred(_sec_t1)),
        ("reviewed-green", "The run on the current commit is green after the production deployment was reviewed",
         "The production environment has required reviewers, so the new run pauses at the deploy job. Review the deployment from the run page.",
         pred(_sec_t2)),
        ("prod-updated", "production/app runs the image built from the current commit and is Healthy",
         "After the run finishes, check the Cluster tab: the Deployment should be on the new image.", pred(_sec_t3)),
    ],
    constraints=[pred(_sec_no_repo_kubeconfig), pred(_sec_gate_kept), pred(_tag_keep_build)],
    limitations=["Environment protection is modelled as required reviewers only; deployment-branch rules and wait timers are not."],
)


# ── 3. a cache key that never changes restores a stale node_modules ──────────────────────

CI_CACHE = '''name: CI
on:
  push:
    branches: [main]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
      - name: Restore node_modules
        id: deps
        uses: actions/cache@v4
        with:
          path: node_modules
          key: ${{ runner.os }}-node-modules
      - name: Install dependencies
        if: steps.deps.outputs.cache-hit != 'true'
        run: npm ci
      - name: Unit tests
        run: npm test
  package:
    needs: test
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: docker/login-action@v3
        with:
          registry: registry.fixitlab.local
          username: ci-bot
          password: ${{ secrets.REGISTRY_TOKEN }}
      - uses: docker/build-push-action@v5
        with:
          context: .
          push: true
          tags: registry.fixitlab.local/app:${{ github.sha }}
'''

HEALTH_TEST = "test('health', () => {})\n"
ORDER_TEST = "test('creates an order', () => {})\n"
VALIDATE_TEST = "const { z } = require('zod')\ntest('validates the order payload', () => {})\n"
SUITE_CACHE = [
    {"name": "creates an order", "file": "tests/order.test.js", "covers": "src/server.js", "expect": r"app\.get\('/orders'"},
    {"name": "health endpoint answers", "file": "tests/health.test.js", "covers": "src/server.js", "expect": "/health"},
    {"name": "validates the order payload", "file": "tests/validate.test.js", "requires_pkg": "zod"},
]


def _cache_setup(state: dict) -> None:
    state.clear()
    state.update(cl.new_world(app_files({WF + "ci.yml": CI_CACHE})))
    state["suites"][""] = SUITE_CACHE
    cl.add_secret(state, "REGISTRY_TOKEN", "rt_a4417de09c2b83f6150ebb21")
    cl.add_token(state, REGISTRY, "ci-bot", "rt_a4417de09c2b83f6150ebb21")
    cl.replay(state, [
        ({"tests/health.test.js": HEALTH_TEST, "tests/order.test.js": ORDER_TEST}, "test: cover the health and orders endpoints"),
        ({"package.json": PACKAGE_JSON.replace('"express": "^4.19.0"', '"express": "^4.19.0", "zod": "^3.23.0"'),
          "package-lock.json": lock("express", "jest", "zod"), "src/validate.js": "const { z } = require('zod')\n",
          "tests/validate.test.js": VALIDATE_TEST}, "feat: validate the order payload with zod"),
    ])
    tasks_ui(state, ["actions", "code", "cache"], "actions")


def _cache_step(wf: dict | None) -> dict | None:
    for s in (((wf or {}).get("jobs") or {}).get("test") or {}).get("steps", []):
        if str(s.get("uses", "")).startswith("actions/cache"):
            return s
    return None


def _cache_t1(p: P):
    wf = p.workflow(WF + "ci.yml")
    step = _cache_step(wf)
    if step is None:
        return False, "The workflow does not cache node_modules any more"
    key = str((step.get("with") or {}).get("key", ""))
    if "hashFiles(" not in key or "package-lock.json" not in key:
        return False, f"The cache key '{key}' never changes, so a changed package-lock.json still restores the old node_modules"
    return True, ""


def _cache_t2(p: P):
    run = p.latest(WF + "ci.yml")
    if not p.current(run):
        return False, "No run has used the current commit of main yet: commit your change to main"
    job = p.job(run, "test")
    if not job or job["conclusion"] != "success":
        text = p.log_text(run)
        why = "Cannot find module" if "Cannot find module" in text else "see the log"
        return False, f"The test job still fails on the current commit ({why})"
    return True, ""


def _cache_t3(p: P):
    run = p.latest(WF + "ci.yml")
    if not p.current(run) or not p.run_ok(run):
        return False, "The pipeline on the current commit is not green yet"
    img = p.s["registry"]["images"].get(APP_IMAGE, {"tags": {}})
    if not any(t.get("built_from") == p.head() for t in img["tags"].values()):
        return False, "No image was built and pushed for the current commit"
    return True, ""


def _cache_keep(p: P):
    step = _cache_step(p.workflow(WF + "ci.yml"))
    if step is None or "node_modules" not in str((step.get("with") or {}).get("path", "")):
        return False, "Dependency caching was removed instead of fixed"
    return True, ""


def _cache_tests_kept(p: P):
    wf = p.workflow(WF + "ci.yml")
    steps = (((wf or {}).get("jobs") or {}).get("test") or {}).get("steps", [])
    if not any("npm test" in str(s.get("run", "")) for s in steps):
        return False, "The unit-test step was removed"
    cfg = p.file("jest.config.json")
    if cfg and "testPathIgnorePatterns" in cfg and '"testPathIgnorePatterns": []' not in cfg:
        return False, "Tests were excluded from the run"
    return True, ""


LABS.register(
    "devops-ci-pipeline-cache-poisoned", title="Tests fail with a missing module after a dependency was added",
    ticket="After the zod dependency was merged, the unit tests fail with `Cannot find module 'zod'` on every run, even though package.json and the lockfile "
           "list it. A teammate says the cache is poisoned. Fix the pipeline so the cache can never serve a node_modules that does not match the lockfile.",
    setup=_cache_setup,
    tasks=[
        ("key-tracks-lockfile", "The node_modules cache key changes whenever package-lock.json changes",
         "Read how `actions/cache` decides a hit: an exact key match restores the entry. What in the key tells two different lockfiles apart? See the hashFiles() function.",
         pred(_cache_t1)),
        ("tests-pass", "The test job passes on the current commit of main",
         "Commit the corrected workflow to main. The first run with a new key is a cache miss, so dependencies are installed fresh.", pred(_cache_t2)),
        ("package-published", "The whole pipeline is green and an image was published for the current commit",
         "The package job only runs when the tests pass; check the Registry tab for a tag built from this commit.", pred(_cache_t3)),
    ],
    constraints=[pred(_cache_keep), pred(_cache_tests_kept)],
    limitations=["Only the node_modules cache and `npm ci` are modelled; restore keys fall back to the most recent prefix match as in GitHub."],
)
