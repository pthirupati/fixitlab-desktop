"""Graded DevOps labs, part 3: a failed health gate (roll back or roll forward), a secret leaked into logs, OIDC permissions."""

from __future__ import annotations

import base64
import json

from . import cicd_actions as actions
from . import cicd_kube as kube
from . import cicd_labs as cl
from . import cicd_repo as repo
from .cicd_graded import P, pred
from .cicd_labs import APP_IMAGE, LABS, REGISTRY
from .cicd_labs_ci import KUBECONFIG, PACKAGE_JSON, WF, lock, tasks_ui

# ── 7. the new version fails its health gate: roll forward, because the database already moved ─────

MANIFEST = '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: app
  namespace: production
  labels:
    app: app
spec:
  replicas: 3
  selector:
    matchLabels:
      app: app
  template:
    metadata:
      labels:
        app: app
    spec:
      containers:
        - name: app
          image: registry.fixitlab.local/app:2.3.1
          ports:
            - containerPort: 8080
          readinessProbe:
            httpGet:
              path: /healthz
              port: 8080
'''
RELEASE_WF = '''name: Release
on:
  push:
    branches: [main]
env:
  IMAGE: registry.fixitlab.local/app
  VERSION: "2.3.1"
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
          tags: ${{ env.IMAGE }}:${{ env.VERSION }}
  migrate:
    needs: build
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Apply database migrations
        run: dbmate up
  deploy:
    needs: migrate
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: azure/k8s-set-context@v4
        with:
          kubeconfig: ${{ secrets.KUBE_CONFIG }}
      - name: Apply manifests
        run: kubectl apply -f k8s/
      - name: Wait for the rollout (health gate)
        run: kubectl rollout status deployment/app -n production --timeout=120s
  smoke:
    needs: deploy
    runs-on: ubuntu-latest
    steps:
      - name: Smoke test orders
        run: curl -fsS https://orders.fixitlab.local/orders
'''
SERVER_OLD = "app.get('/healthz', (req, res) => res.send('ok'))\napp.get('/orders', (req, res) => res.json([]))\n"
SERVER_NEW = "app.get('/health', (req, res) => res.send('ok'))\napp.get('/orders', (req, res) => res.json([{ id: 1, discount_cents: 0 }]))\n"
MIGRATIONS = {f"db/migrations/00{i}_{n}.sql": f"-- {n}\n" for i, n in enumerate(["init", "customers", "orders", "indexes", "audit"], 1)}


def _roll_setup(state: dict) -> None:
    files = {WF + "release.yml": RELEASE_WF, "k8s/deployment.yaml": MANIFEST, "package.json": PACKAGE_JSON, "package-lock.json": lock("express"),
             "Dockerfile": "FROM node:20\nEXPOSE 8080\nCMD [\"node\", \"src/server.js\"]\n", "src/server.js": SERVER_OLD,
             "db/SCHEMA_VERSION": "5\n", **MIGRATIONS}
    state.clear()
    state.update(cl.new_world(files))
    cl.add_secret(state, "REGISTRY_TOKEN", "rt_55e0a3b9d17c4f2e8a60c3d1")
    cl.add_token(state, REGISTRY, "ci-bot", "rt_55e0a3b9d17c4f2e8a60c3d1")
    cl.add_secret(state, "KUBE_CONFIG", KUBECONFIG)
    state["db"] = {"schema": 5}
    cl.add_image(state, APP_IMAGE, "2.3.1", serves=["/healthz", "/orders"], port=8080, max_schema=5, built_from="bootstrap", breaks_on="discount_cents")
    for doc, _ in [(repo.parse(MANIFEST)[0], 0)]:
        ok, msg = kube.apply_object(state, doc, "production")
        assert ok, msg
    state["ingress"]["orders.fixitlab.local"] = ["production", "app"]
    release = {
        WF + "release.yml": RELEASE_WF.replace('VERSION: "2.3.1"', 'VERSION: "2.4.0"'),
        "k8s/deployment.yaml": MANIFEST.replace(":2.3.1", ":2.4.0"),
        "src/server.js": SERVER_NEW, "db/SCHEMA_VERSION": "6\n",
        "db/migrations/006_add_discount_cents.sql": "-- adds orders.discount_cents INTEGER NOT NULL DEFAULT 0 (old versions of the app cannot read this table any more)\n",
    }
    cl.replay(state, [(release, "release: 2.4.0 with order discounts", "dave")])
    tasks_ui(state, ["actions", "code", "cluster", "registry"], "actions")


def _manifest_container(p: P):
    for d in repo.parse_all(p.file("k8s/deployment.yaml") or "")[0]:
        if isinstance(d, dict) and d.get("kind") == "Deployment":
            return d, d["spec"]["template"]["spec"]["containers"][0]
    return None, None


def _roll_t1(p: P):
    dep, c = _manifest_container(p)
    if c is None:
        return False, "k8s/deployment.yaml has no valid Deployment"
    probe = (c.get("readinessProbe") or {}).get("httpGet")
    if not probe:
        return False, "The readiness probe was removed: the health gate must stay"
    prof, err = kube.image_profile(p.s, c["image"])
    if prof is None:
        return False, f"{c['image']} is not in the registry yet"
    path = probe.get("path", "/")
    if path not in (prof.get("serves") or []):
        return False, f"The readiness probe asks for {path}, but {c['image'].rsplit('/', 1)[-1]} answers on {', '.join(prof.get('serves') or [])}"
    return True, ""


def _roll_t2(p: P):
    run = p.latest(WF + "release.yml")
    if not p.current(run):
        return False, "No release run has used the current commit of main yet: commit the fix to main"
    if not p.run_ok(run):
        failed = next((j for j in run["jobs"] if j["conclusion"] == "failure"), None)
        return False, f"The release run on the current commit fails{' in job ' + failed['id'] if failed else ''}"
    return True, ""


def _roll_t3(p: P):
    o = p.obj("production", "Deployment", "app")
    if not o:
        return False, "Deployment app is missing"
    st = kube.workload_status(p.s, o)
    _, c = _manifest_container(p)
    want = c["image"] if c else ""
    if st["health"] != "Healthy":
        errs = kube.service_errors(p.s, "production", "app")
        return False, f"production/app is {st['health']}: {st.get('reason', '')}" + (f". Meanwhile the old pods serve errors: {errs[0]}" if errs else "")
    live = o["spec"]["template"]["spec"]["containers"][0]["image"]
    if live != want:
        errs = kube.service_errors(p.s, "production", "app")
        return False, f"production/app runs {live.rsplit('/', 1)[-1]} instead of {want.rsplit('/', 1)[-1]}" + (f": {errs[0]}" if errs else "")
    errs = kube.service_errors(p.s, "production", "app")
    return (not errs), (errs[0] if errs else "")


def _roll_keep(p: P):
    if int((p.s.get("db") or {}).get("schema", 0)) != 6:
        return False, "The database was moved back: dropping the new column loses data written by 2.4.0"
    wf = p.workflow(WF + "release.yml")
    jobs = (wf or {}).get("jobs") or {}
    text = json.dumps(jobs)
    if "rollout status" not in text or "smoke" not in jobs:
        return False, "The health gate or the smoke test was removed from the release workflow"
    dep, _ = _manifest_container(p)
    if not dep or int(dep["spec"].get("replicas", 0)) != 3:
        return False, "The replica count of the Deployment was changed"
    return True, ""


LABS.register(
    "ci-deploy-health-gate-rollback", title="Release 2.4.0 fails its health gate and production returns 500s",
    ticket="The 2.4.0 release job failed at `kubectl rollout status` and the orders API now returns errors in production, even though the old pods are still running. "
           "Decide between rolling back and rolling forward, and restore a healthy production without removing the gate.",
    setup=_roll_setup,
    tasks=[
        ("probe-matches-app", "The Deployment's readiness probe asks for a path the new image actually serves",
         "The gate failed because new pods never became Ready. Compare the probe path in k8s/deployment.yaml with the paths the 2.4.0 image serves (Registry tab).", pred(_roll_t1)),
        ("release-green", "The release run on the current commit is green, gate and smoke test included",
         "Commit the fix to main. The migration job is idempotent: it will report nothing pending.", pred(_roll_t2)),
        ("prod-on-new", "production/app runs 2.4.0 with every pod ready and no request errors",
         "Check the Cluster tab. A rollback would put 2.3.1 back in front of a database that the 2.4.0 migration already changed.", pred(_roll_t3)),
    ],
    constraints=[pred(_roll_keep)],
    limitations=["The database is a schema-version number: each app image declares the newest schema it understands. Real compatibility is subtler (expand/contract migrations)."],
)


# ── 8. a debug step prints a base64 copy of the registry token ────────────────────────────

LEAK_WF = '''name: CI
on:
  push:
    branches: [main]
env:
  IMAGE: registry.fixitlab.local/app
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
      - run: npm ci
      - run: npm test
  publish:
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
          tags: ${{ env.IMAGE }}:${{ github.sha }}
'''
DEBUG_STEP = '''      - name: Debug registry auth
        env:
          REGISTRY_TOKEN: ${{ secrets.REGISTRY_TOKEN }}
        run: echo "auth=$(echo $REGISTRY_TOKEN | base64)"
'''
LEAKED = "rt_9d2c41e07ab35f68c1d0e4a2"
LEAK_WF_BAD = LEAK_WF.replace("      - uses: docker/login-action@v3", DEBUG_STEP + "      - uses: docker/login-action@v3")


def _leak_setup(state: dict) -> None:
    from .cicd_labs_ci import app_files
    state.clear()
    state.update(cl.new_world(app_files({WF + "ci.yml": LEAK_WF})))
    state["suites"][""] = [{"name": "orders", "file": "tests/order.test.js", "covers": "src/server.js", "expect": "orders"}]
    cl.add_secret(state, "REGISTRY_TOKEN", LEAKED)
    cl.add_token(state, REGISTRY, "ci-bot", LEAKED, name="ci-push")
    cl.replay(state, [
        ({"tests/order.test.js": "test('o', () => {})\n"}, "test: cover the orders endpoint", "alice"),
        ({WF + "ci.yml": LEAK_WF_BAD}, "ci: debug the registry authentication", "dave"),
        ({"src/server.js": "app.get('/orders')\n// filter by status\n"}, "feat: filter orders by status", "alice"),
        ({"src/server.js": "app.get('/orders')\n// filter by status\n// sort by date\n"}, "feat: sort orders by date", "bob"),
    ])
    tasks_ui(state, ["actions", "code", "settings", "registry"], "actions")


def _leaked_tok(p: P) -> dict:
    return next(t for t in p.s["registry_auth"]["tokens"] if t["id"] == "tok-1")


def _exposing_runs(p: P, tok_id: str) -> list[dict]:
    return [r for r in p.s["runs"] if tok_id in (r.get("meta") or {}).get("exposed", [])]


def _leak_t1(p: P):
    run = p.latest(WF + "ci.yml")
    if not p.current(run):
        return False, "No run has used the current commit of main yet: remove the leaking step and commit to main"
    if (run.get("meta") or {}).get("exposed"):
        return False, "The latest run still prints a copy of the registry token in its log"
    return True, ""


def _leak_t2(p: P):
    return (not _leaked_tok(p)["active"]), "The leaked token is still valid at the registry: anyone who read the logs can push images"


def _leak_t3(p: P):
    sec = p.secret("REGISTRY_TOKEN")
    if not sec:
        return False, "The REGISTRY_TOKEN secret was removed"
    tok = next((t for t in p.s["registry_auth"]["tokens"] if t["value"] == sec["value"]), None)
    if tok is None or tok["id"] == "tok-1":
        return False, "REGISTRY_TOKEN still holds the leaked token (or a value the registry does not know)"
    return (tok["active"]), "REGISTRY_TOKEN holds a revoked token"


def _leak_t4(p: P):
    left = [r for r in _exposing_runs(p, "tok-1") if not r["logs_deleted"]]
    if left:
        return False, f"The logs of run #{left[0]['number']} still contain the leaked token: delete them from the run page"
    return True, ""


def _leak_t5(p: P):
    run = p.latest(WF + "ci.yml")
    if not p.current(run) or not p.run_ok(run):
        return False, "The pipeline is not green on the current commit (does the publish job log in with the new token?)"
    if (run.get("meta") or {}).get("exposed"):
        return False, "The green run still exposes a token"
    used = (run.get("meta") or {}).get("login_tokens", [])
    if not used or "tok-1" in used:
        return False, "The latest green run logged in with the leaked token: run the pipeline again after rotating the secret"
    return True, ""


def _leak_keep(p: P):
    exposing = {r["id"] for r in p.s["runs"] if (r.get("meta") or {}).get("exposed")}
    for a in p.audit("delete_run_logs"):
        if a["run_id"] not in exposing:
            return False, f"Logs of run {a['run_id']} were deleted but it never exposed a token: do not destroy the audit trail"
    pub = ((p.workflow(WF + "ci.yml") or {}).get("jobs") or {}).get("publish") or {}
    steps = pub.get("steps", [])
    if not any(str(s.get("uses", "")).startswith("docker/login-action") for s in steps) or not any(str(s.get("uses", "")).startswith("docker/build-push-action") for s in steps):
        return False, "The publish job no longer logs in and pushes"
    for r in p.s["runs"]:
        ex = [t for t in (r.get("meta") or {}).get("exposed", []) if t != "tok-1"]
        if ex and not r["logs_deleted"]:
            return False, f"Run #{r['number']} printed the replacement token: rotate again and purge that log"
    return True, ""


LABS.register(
    "ci-secret-leaked-in-logs", title="Security found the registry token in public CI logs",
    ticket="A scanner found the registry push token, base64-encoded, in the logs of three CI runs. GitHub only masks the exact secret value, not a re-encoded copy. "
           "Close the leak properly: stop printing it, make the old token useless, give CI a new one, and remove the exposed logs, in an order that never leaks the new token.",
    setup=_leak_setup,
    tasks=[
        ("leak-source", "The latest run on the current commit no longer prints the token in any form",
         "Read the log of a run before and after the commit that added a debug step. Find the step that echoes a transformation of the secret.", pred(_leak_t1)),
        ("revoke-old", "The leaked token is revoked at the registry",
         "Registry tab, Tokens: a secret that has been exposed is compromised no matter who read it.", pred(_leak_t2)),
        ("rotate", "The repository secret REGISTRY_TOKEN holds a new, active token",
         "Create a token at the registry (it is shown once), then store it in Settings, Secrets. Revoking before updating the secret breaks the pipeline.", pred(_leak_t3)),
        ("purge-logs", "The logs of every run that exposed the old token are deleted",
         "On each affected run's page, delete the logs. Only runs that exposed a token should go.", pred(_leak_t4)),
        ("green-clean", "The pipeline is green on the current commit and prints no token",
         "Push the fix and let the run finish: publishing proves the new token works.", pred(_leak_t5)),
    ],
    constraints=[pred(_leak_keep)],
    limitations=["Only exact secret values are masked in logs, as in GitHub. Token scanning checks for the value and its base64 form."],
)


# ── 9. OIDC to AWS: the job has no id-token permission and the role trusts the wrong subject ────────

ROLE = "arn:aws:iam::123456789012:role/gha-deploy-prod"
OIDC_WF = '''name: Deploy site
on:
  push:
    branches: [main]
permissions:
  contents: read
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
      - run: npm ci
      - run: npm test
  deploy:
    needs: test
    runs-on: ubuntu-latest
    environment: production
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-node@v4
        with:
          node-version: 20
      - run: npm ci
      - run: npm run build
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: arn:aws:iam::123456789012:role/gha-deploy-prod
          aws-region: us-east-1
      - run: aws sts get-caller-identity
      - run: aws s3 sync dist/ s3://fixitlab-prod-site
'''


def _oidc_setup(state: dict) -> None:
    from .cicd_labs_ci import app_files
    state.clear()
    state.update(cl.new_world(app_files({WF + "deploy.yml": OIDC_WF})))
    state["suites"][""] = [{"name": "orders", "file": "tests/order.test.js", "covers": "src/server.js", "expect": "orders"}]
    state["settings"]["environments"]["production"] = {"reviewers": [], "url": "https://fixitlab-prod-site.s3.amazonaws.com"}
    state["cloud"]["roles"][ROLE] = {"trust_sub": ["repo:fixitlab/app:ref:refs/heads/main"]}
    cl.replay(state, [({"tests/order.test.js": "test('o', () => {})\n", "src/server.js": "app.get('/orders')\n"}, "feat: static order status page", "alice")])
    tasks_ui(state, ["actions", "code", "settings", "iam"], "actions")


def _oidc_job(p: P):
    wf = p.workflow(WF + "deploy.yml")
    return wf, (((wf or {}).get("jobs") or {}).get("deploy") or {})


def _oidc_t1(p: P):
    wf, job = _oidc_job(p)
    if not wf:
        return False, "The workflow file is missing or invalid"
    perms = actions.effective_permissions(p.s, wf, job)
    if perms["id-token"] != "write":
        return False, "The deploy job cannot request a GitHub OIDC token: id-token permission is none"
    if perms["contents"] == "none":
        return False, "A permissions block removes every permission it does not list: the job now has no `contents: read`, so checkout fails"
    return True, ""


SUBS = {"env": "repo:fixitlab/app:environment:production", "pr": "repo:fixitlab/app:pull_request", "other_repo": "repo:fixitlab/other:ref:refs/heads/main",
        "branch": "repo:fixitlab/app:ref:refs/heads/feature/x", "staging": "repo:fixitlab/app:environment:staging"}


def _matches(trust: list[str], sub: str) -> bool:
    import re
    return any(re.fullmatch(re.escape(t).replace(r"\*", ".*"), sub) for t in trust)


def _oidc_t2(p: P):
    trust = p.s["cloud"]["roles"][ROLE]["trust_sub"]
    if not _matches(trust, SUBS["env"]):
        return False, f"The role trusts {trust}, but a job in the production environment presents the subject {SUBS['env']}"
    return True, ""


def _oidc_t3(p: P):
    run = p.latest(WF + "deploy.yml")
    if not p.current(run):
        return False, "No run has used the current commit of main yet"
    return (p.run_ok(run)), "The deploy run on the current commit still fails"


def _oidc_keep(p: P):
    wf, job = _oidc_job(p)
    if not wf:
        return False, "The workflow file is missing or invalid"
    test = (wf.get("jobs") or {}).get("test") or {}
    if actions.effective_permissions(p.s, wf, test)["id-token"] == "write":
        return False, "The test job was given id-token: write too: only the deploy job needs to reach AWS"
    if p.s["settings"]["workflow_permissions"] != "read" or wf.get("permissions") in ("write-all",):
        return False, "Permissions were widened for every job instead of for the deploy job"
    if job.get("environment") != "production":
        return False, "The deploy job must keep running in the production environment"
    trust = p.s["cloud"]["roles"][ROLE]["trust_sub"]
    for key in ("pr", "other_repo", "branch", "staging"):
        if _matches(trust, SUBS[key]):
            return False, f"The trust policy is too broad: it also accepts {SUBS[key]}"
    return True, ""


LABS.register(
    "devops-ci-pipeline-oidc-token", title="Deploy job cannot assume the AWS role through OIDC",
    ticket="The deploy job fails when it tries to assume the AWS role with GitHub's OIDC token. Fix both sides of the trust, GitHub's token permission and the role's trust policy, "
           "following least privilege: only the deploy job, and only for the production environment.",
    setup=_oidc_setup,
    tasks=[
        ("token-permission", "The deploy job may request an OIDC token and still read the repository",
         "Read the error of the AWS step. A job asks GitHub for an OIDC token only with `id-token: write`; note what a `permissions:` block does to every permission it does not list.", pred(_oidc_t1)),
        ("role-trust", "The role's trust policy accepts the subject a production-environment job presents",
         "After the first fix the error changes. A job that names an environment presents `repo:<owner>/<repo>:environment:<name>`, not the branch subject. Edit the role in the IAM tab.", pred(_oidc_t2)),
        ("deploy-green", "The deploy run on the current commit is green",
         "Commit your workflow change to main; the run assumes the role and syncs the site.", pred(_oidc_t3)),
    ],
    constraints=[pred(_oidc_keep)],
    limitations=["The AWS account models one OIDC provider and role trust conditions on the `sub` claim only; audience, thumbprint and permission policies are not modelled."],
)
