"""Graded DevOps and GitOps labs around FixItLab's own support assistant (the `supportbot-*` AI project series).

Same company names throughout: repository fixitlab/supportbot, image registry.fixitlab.local/supportbot, namespace
`supportbot`, GitHub environment `production`. Same contract as `cicd_labs_ci`.
"""

from __future__ import annotations

import json
import re

from . import cicd_kube as kube
from . import cicd_labs as cl
from .cicd_graded import P, pred
from .cicd_labs import LABS, REGISTRY
from .cicd_labs_ci import KUBECONFIG, SERVER_JS, WF, app_files, lock, tasks_ui

IMAGE = f"{REGISTRY}/supportbot"
TOKEN = "rt_5c1d9e7a40b24f6ab83e2d19"
RELEASE = WF + "release.yml"

PACKAGE_JSON = json.dumps({"name": "supportbot", "version": "1.4.0", "scripts": {"test": "jest", "build": "node build.js"},
                           "dependencies": {"express": "^4.19.0"}}, indent=2) + "\n"
RETRIEVAL_OK = '{\n  "topK": 3,\n  "minScore": 1.0\n}\n'
RETRIEVAL_BAD = '{\n  "topK": 3,\n  "minScore": 0\n}\n'
EVAL_FILES = {
    "evals/retrieval.test.js": "// The refund question must be answered from the refund policy.\n",
    "evals/refusal.test.js": "// A question FixItLab does not document must be refused.\n",
}
SUITE = [
    {"file": "evals/retrieval.test.js", "name": "answers the refund question from the policy", "covers": "config/retrieval.json",
     "expect": r'"topK":\s*[1-9]', "why": "Expected at least one retrieved source for the refund question"},
    {"file": "evals/refusal.test.js", "name": "refuses a question we do not document", "covers": "config/retrieval.json",
     "expect": r'"minScore":\s*[1-9]', "why": "Expected a refusal for 'Do you sell pizza?' but the assistant answered from an unrelated page"},
]

PIPELINE = '''name: Release supportbot
on:
  push:
    branches: [main]
env:
  IMAGE: registry.fixitlab.local/supportbot
jobs:
  evals:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
      - run: npm ci
      - name: Answer quality evals
        run: npm test
  build:
    needs: evals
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
          kubectl set image deployment/supportbot supportbot=${{ env.IMAGE }}:${{ github.sha }} -n supportbot
          kubectl rollout status deployment/supportbot -n supportbot --timeout=60s
'''
PIPELINE_UNGATED = PIPELINE.replace("    needs: evals\n", "").replace("        run: npm test\n", '        run: npm test || echo "evals are advisory for now"\n')


def _files(extra: dict) -> dict[str, str]:
    files = app_files({"package.json": PACKAGE_JSON, "package-lock.json": lock("express", "jest"), **EVAL_FILES,
                       "config/retrieval.json": RETRIEVAL_OK})
    files.update(extra)
    return files


def _world(state: dict, files: dict[str, str]) -> None:
    state.clear()
    state.update(cl.new_world(files, repo_name="fixitlab/supportbot", namespaces=("default", "kube-system", "supportbot")))
    state["suites"] = {"": [dict(t) for t in SUITE]}
    cl.add_secret(state, "REGISTRY_TOKEN", TOKEN)
    cl.add_token(state, REGISTRY, "ci-bot", TOKEN)
    cl.add_image(state, IMAGE, "bootstrap0", serves=["/health", "/orders"], port=8080, built_from="bootstrap")
    cl.add_deployment(state, "supportbot", "supportbot", f"{IMAGE}:bootstrap0", replicas=2, probe="/health")
    state["ingress"]["support.fixitlab.local"] = ["supportbot", "supportbot"]


def _jobs(p: P) -> dict:
    return (p.workflow(RELEASE) or {}).get("jobs") or {}


def _needs(job: dict) -> list[str]:
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def _upstream(jobs: dict, name: str) -> set[str]:
    seen: set[str] = set()
    todo = _needs(jobs.get(name) or {})
    while todo:
        job = todo.pop()
        if job not in seen:
            seen.add(job)
            todo += _needs(jobs.get(job) or {})
    return seen


def _live_from_head(p: P):
    obj = p.obj("supportbot", "Deployment", "supportbot")
    if not obj:
        return False, "Deployment supportbot is missing from the supportbot namespace"
    image = obj["spec"]["template"]["spec"]["containers"][0]["image"]
    profile, _err = kube.image_profile(p.s, image)
    if not profile or profile.get("built_from") != p.head():
        return False, "supportbot is not running an image built from the current commit of main"
    status = p.status("supportbot", "Deployment", "supportbot")
    return status["health"] == "Healthy", f"supportbot is {status['health']}: {status.get('reason', '')}"


def _pipeline_kept(p: P):
    jobs = _jobs(p)
    deploy, build = jobs.get("deploy") or {}, jobs.get("build") or {}
    run_text = " ".join(str(s.get("run", "")) for s in deploy.get("steps") or [])
    if "rollout status" not in run_text or "build" not in _needs(deploy):
        return False, "The deploy job must keep waiting for the build and keep its `kubectl rollout status` health check"
    if not any(str(s.get("uses", "")).startswith("docker/build-push-action") for s in build.get("steps") or []):
        return False, "The build job no longer builds and pushes the image"
    if ":latest" in json.dumps(jobs):
        return False, "A mutable :latest tag must not be deployed"
    return True, ""


# ── 1. evals are advisory, so a release that invents answers ships green ─────────────


def _gate_setup(state: dict) -> None:
    _world(state, _files({RELEASE: PIPELINE}))
    cl.add_secret(state, "KUBE_CONFIG", KUBECONFIG)
    cl.replay(state, [({"src/server.js": SERVER_JS + "// answer endpoint\n"}, "feat: serve answers"),
                      ({"config/retrieval.json": RETRIEVAL_BAD, RELEASE: PIPELINE_UNGATED}, "tune: answer more questions, evals advisory")])
    tasks_ui(state, ["actions", "code", "cluster", "registry"], "actions")


def _gate_t1(p: P):
    jobs = _jobs(p)
    evals = jobs.get("evals")
    if not evals:
        return False, "The release workflow has no `evals` job"
    if "evals" not in _upstream(jobs, "deploy"):
        return False, "deploy does not depend on evals (directly or through build), so it runs whatever the evals say"
    if any(str((jobs.get(j) or {}).get("if", "")).find("always()") >= 0 for j in ("build", "deploy")):
        return False, "A job uses always(), which runs it even after a failed eval"
    steps = [s for s in evals.get("steps") or [] if re.search(r"^\s*npm (test|t|run test)\s*$", str(s.get("run", "")), re.M)]
    if not steps:
        return False, "No step of the evals job runs `npm test` so that its failure fails the step"
    if evals.get("continue-on-error") or evals.get("if") is not None or any(
            s.get("continue-on-error") or s.get("if") is not None or "set +e" in str(s.get("run", "")) for s in steps):
        return False, "The evals can still fail or be skipped without failing the job"
    return True, ""


def _gate_t2(p: P):
    ok, why = _gate_t1(p)
    if not ok:
        return ok, why  # a green evals job says nothing while its failure cannot fail it
    run = p.latest(RELEASE)
    if not p.current(run):
        return False, "No release run has used the current commit of main yet"
    job = p.job(run, "evals")
    if not job or job.get("conclusion") != "success":
        return False, "The evals job has not passed on the current commit: read which eval fails and why"
    if not p.run_ok(run):
        return False, "The release run on the current commit is not green"
    return True, ""


def _gate_t3(p: P):
    ok, why = _gate_t2(p)
    return _live_from_head(p) if ok else (ok, why)


def _gate_keep(p: P):
    for path, text in EVAL_FILES.items():
        if p.file(path) != text:
            return False, f"{path} was changed or removed: fix the assistant's settings, not the eval"
    if p.file("jest.config.json") is not None:
        return False, "A jest.config.json was added that can hide evals"
    try:
        script = json.loads(p.file("package.json") or "{}").get("scripts", {}).get("test")
    except ValueError:
        script = None
    return script == "jest", "The `test` script in package.json no longer runs the evals"


LABS.register(
    "devops-supportbot-eval-gate", title="The support assistant shipped made-up answers on a green pipeline",
    ticket="After a tuning change the FixItLab support assistant answers questions it has no document for. The release pipeline "
           "was green. Make the answer-quality evals block a release, then ship a version that passes them.",
    setup=_gate_setup,
    tasks=[
        ("gate", "A failing eval stops the release: deploy depends on evals and the eval step can fail the job",
         "Read the evals step's command and each job's `needs`.", pred(_gate_t1)),
        ("evals-green", "The evals pass on the current commit of main and the release run is green",
         "Open the failed eval in the run log and find the setting it checks under config/.", pred(_gate_t2)),
        ("production", "supportbot runs the image built from the current commit and is Healthy",
         "Check the Cluster tab after the run.", pred(_gate_t3)),
    ],
    constraints=[pred(_gate_keep), pred(_pipeline_kept)],
    limitations=["The evals are two modelled jest files that read the retrieval settings; no language model runs in this pipeline."],
)


# ── 2. production releases with no approval and a repository-wide cluster credential ──

POLICY = """# Change policy: supportbot production

1. A production release needs an approval by `platform-lead` in the GitHub environment `production`. That approval is the CAB record.
2. The cluster credential KUBE_CONFIG exists only in the `production` environment, never at repository scope.
3. Only `main` may deploy to production.
"""


def _cab_setup(state: dict) -> None:
    _world(state, _files({RELEASE: PIPELINE, "docs/change-policy.md": POLICY}))
    state["settings"]["environments"]["production"] = {"reviewers": [], "url": "https://support.fixitlab.local"}
    cl.add_secret(state, "KUBE_CONFIG", KUBECONFIG, "environment:production")
    cl.add_secret(state, "KUBE_CONFIG", KUBECONFIG)
    cl.replay(state, [({"src/server.js": SERVER_JS + "// hotfix\n"}, "fix: hotfix pushed straight to production")])
    tasks_ui(state, ["actions", "code", "settings", "cluster"], "settings")


def _production(p: P) -> dict:
    return p.s["settings"]["environments"].get("production") or {}


def _cab_t1(p: P):
    env = _production(p)
    if "platform-lead" not in (env.get("reviewers") or []):
        return False, "The production environment does not require a review by platform-lead"
    if env.get("branches") != ["main"]:
        return False, "Deployments to production are not restricted to the main branch"
    return True, ""


def _cab_t2(p: P):
    if p.secret("KUBE_CONFIG"):
        return False, "KUBE_CONFIG still exists at repository scope, where any workflow can read it"
    return bool(p.secret("KUBE_CONFIG", "environment:production")), "The production environment no longer has KUBE_CONFIG"


def _cab_t3(p: P):
    env = (_jobs(p).get("deploy") or {}).get("environment")
    name = env.get("name") if isinstance(env, dict) else env
    return name == "production", "The deploy job does not declare `environment: production`, so no rule of that environment applies to it"


def _cab_t4(p: P):
    ok, why = _cab_t2(p)
    if not ok:
        return ok, why
    run = p.latest(RELEASE)
    if not p.current(run) or not p.run_ok(run):
        return False, "There is no successful release run of the current commit yet (a waiting run needs its review)"
    if "production" not in run.get("approvals", []):
        return False, "The latest release reached production without an approval"
    return _live_from_head(p)


LABS.register(
    "devops-supportbot-change-approval", title="A hotfix reached production with nobody's approval",
    ticket="An audit found that supportbot releases go to production without any approval and that the cluster credential is "
           "readable by every workflow. docs/change-policy.md says what is required. Put the controls in place and release through them.",
    setup=_cab_setup,
    tasks=[
        ("reviewers", "The production environment requires platform-lead's review and only allows main",
         "Settings tab, environment production.", pred(_cab_t1)),
        ("secret-scope", "KUBE_CONFIG exists only in the production environment",
         "Settings tab, secrets: compare the two entries with the policy.", pred(_cab_t2)),
        ("job-environment", "The deploy job runs in the production environment",
         "Environment rules apply only to jobs that name the environment.", pred(_cab_t3)),
        ("approved-release", "The current commit is released through an approved run",
         "Commit the workflow change, then approve the waiting deployment on the run page.", pred(_cab_t4)),
    ],
    constraints=[pred(_pipeline_kept)],
    limitations=["The reviewer's approval is given with the Approve button by you, standing in for platform-lead."],
)


# ── 3. the production Argo CD application deploys the staging manifests ──────────────


def _manifests(env: str, replicas: int, tag: str, min_score: str) -> dict[str, str]:
    base = f"apps/supportbot/{env}/"
    return {
        base + "kustomization.yaml": "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n  - configmap.yaml\n  - deployment.yaml\n  - service.yaml\n",
        base + "configmap.yaml": f'apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: supportbot-config\n  namespace: supportbot\ndata:\n  MIN_SCORE: "{min_score}"\n',
        base + "deployment.yaml": f'''apiVersion: apps/v1
kind: Deployment
metadata:
  name: supportbot
  namespace: supportbot
  labels:
    app: supportbot
spec:
  replicas: {replicas}
  selector:
    matchLabels:
      app: supportbot
  template:
    metadata:
      labels:
        app: supportbot
    spec:
      containers:
        - name: supportbot
          image: {IMAGE}:{tag}
          envFrom:
            - configMapRef:
                name: supportbot-config
          readinessProbe:
            httpGet:
              path: /health
              port: 8080
''',
        base + "service.yaml": "apiVersion: v1\nkind: Service\nmetadata:\n  name: supportbot\n  namespace: supportbot\nspec:\n  selector:\n    app: supportbot\n  ports:\n    - port: 80\n      targetPort: 8080\n",
    }


STAGING = _manifests("staging", 1, "1.5.0-rc.1", "0")
RECORD = "# CHG0042 supportbot 1.4.0 (approved)\n\nRelease image registry.fixitlab.local/supportbot:1.4.0 to production: 3 replicas, MIN_SCORE 1.0.\n"
APP_PATH = "apps/supportbot/production"


def _overlay_setup(state: dict) -> None:
    files = {**STAGING, **_manifests("production", 3, "v1.4.0", "1.0"), "changes/CHG0042.md": RECORD}
    state.clear()
    state.update(cl.gitops_world(files, namespaces=("default", "kube-system", "supportbot")))
    for tag in ("1.4.0", "1.5.0-rc.1"):
        cl.add_image(state, IMAGE, tag, serves=["/health"], port=8080, built_from="bootstrap")
    cl.argo_app(state, "supportbot-prod", "apps/supportbot/staging", "supportbot")
    from . import cicd_gitops
    cicd_gitops.sync(state, "supportbot-prod", trigger="manual")
    cl.settle(state)
    tasks_ui(state, ["argocd", "code", "cluster", "registry"], "argocd")


def _overlay_t1(p: P):
    path = str(p.s["argo"]["apps"]["supportbot-prod"]["spec"]["source"].get("path", "")).strip("/")
    return path == APP_PATH, f"supportbot-prod still renders {path or 'the repository root'}, not the production manifests"


def _overlay_t2(p: P):
    obj = p.obj("supportbot", "Deployment", "supportbot")
    image = (obj or {}).get("spec", {}).get("template", {}).get("spec", {}).get("containers", [{}])[0].get("image")
    if f"image: {IMAGE}:1.4.0\n" not in (p.file(APP_PATH + "/deployment.yaml") or ""):
        return False, "Git's production Deployment does not name the image CHG0042 approved"
    return image == f"{IMAGE}:1.4.0", "The cluster is not running the approved image yet"


def _overlay_t3(p: P):
    status = p.s["argo"]["apps"]["supportbot-prod"].get("status") or {}
    obj = p.obj("supportbot", "Deployment", "supportbot") or {}
    config = (p.obj("supportbot", "ConfigMap", "supportbot-config") or {}).get("data") or {}
    if status.get("sync") != "Synced" or status.get("health") != "Healthy":
        return False, f"supportbot-prod is {status.get('sync')}/{status.get('health')}"
    if obj.get("spec", {}).get("replicas") != 3 or str(config.get("MIN_SCORE")) != "1.0":
        return False, "Production does not have 3 replicas and MIN_SCORE 1.0 yet"
    live = p.status("supportbot", "Deployment", "supportbot")
    return live["health"] == "Healthy" and not live.get("stale_config"), "The pods are not Healthy with the current configuration"


def _overlay_keep(p: P):
    for path, text in STAGING.items():
        if p.file(path) != text:
            return False, f"{path} was changed: staging is not part of this change"
    if p.file("changes/CHG0042.md") != RECORD:
        return False, "The change record was edited"
    dep, cfg = p.file(APP_PATH + "/deployment.yaml") or "", p.file(APP_PATH + "/configmap.yaml") or ""
    return "replicas: 3\n" in dep and 'MIN_SCORE: "1.0"' in cfg, "The production manifests no longer match CHG0042"


LABS.register(
    "gitops-supportbot-wrong-overlay", title="Production is running the staging release of the support assistant",
    ticket="Customers report made-up answers and supportbot has one pod. CHG0042 (changes/CHG0042.md) approved version 1.4.0 with "
           "3 replicas, but production is running something else. Make the cluster match the approved change through Git and Argo CD.",
    setup=_overlay_setup,
    tasks=[
        ("source-path", "The supportbot-prod application renders the production manifests",
         "Open the application and read its source path.", pred(_overlay_t1)),
        ("approved-image", "Git and the cluster both use the image CHG0042 approved",
         "Sync, then read the pod error and compare the tag with the Registry tab.", pred(_overlay_t2)),
        ("healthy", "supportbot-prod is Synced and Healthy with 3 replicas and MIN_SCORE 1.0",
         "A manual application needs Sync after each commit.", pred(_overlay_t3)),
    ],
    constraints=[pred(_overlay_keep)],
    limitations=["One cluster stands in for both environments, so the staging manifests use the same namespace."],
)
