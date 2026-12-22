"""Graded DevOps labs, wave 2 (part 3): Helm releases deployed from a pipeline (failed upgrades, values per environment, resource ownership)."""

from __future__ import annotations

import re

from . import cicd_actions as actions
from . import cicd_helm as helm
from . import cicd_labs as cl
from . import cicd_repo as repo
from .cicd_graded import P, pred
from .cicd_labs import APP_IMAGE, LABS, REGISTRY
from .cicd_labs_ci import KUBECONFIG, WF, app_files, tasks_ui
from .cicd_labs_w2_ci import TOKEN, _green_head, _has_run, _head_run, _steps, _wf_job

CHART_YAML = "apiVersion: v2\nname: app\ndescription: The orders API\ntype: application\nversion: 0.3.0\nappVersion: \"2.3.0\"\n"
VALUES = ("replicaCount: 1\nimage:\n  repository: registry.fixitlab.local/app\n  tag: \"\"\nservice:\n  port: 80\n  targetPort: 8080\nprobe:\n  path: /health\nenv: dev\n"
          "host: dev.orders.fixitlab.local\n")
DEPLOYMENT_TPL = '''apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ .Release.Name }}
  namespace: {{ .Release.Namespace }}
  labels:
    app: {{ .Release.Name }}
    env: {{ .Values.env }}
spec:
  replicas: {{ .Values.replicaCount }}
  selector:
    matchLabels:
      app: {{ .Release.Name }}
  template:
    metadata:
      labels:
        app: {{ .Release.Name }}
    spec:
      containers:
        - name: app
          image: "{{ .Values.image.repository }}:{{ .Values.image.tag | required "image.tag is required" }}"
          ports:
            - containerPort: {{ .Values.service.targetPort }}
          readinessProbe:
            httpGet:
              path: {{ .Values.probe.path }}
              port: {{ .Values.service.targetPort }}
'''
SERVICE_TPL = '''apiVersion: v1
kind: Service
metadata:
  name: {{ .Release.Name }}
  namespace: {{ .Release.Namespace }}
spec:
  selector:
    app: {{ .Release.Name }}
  ports:
    - port: {{ .Values.service.port }}
      targetPort: {{ .Values.service.targetPort }}
'''
CONFIGMAP_TPL = '''apiVersion: v1
kind: ConfigMap
metadata:
  name: {{ .Release.Name }}-config
  namespace: {{ .Release.Namespace }}
data:
  APP_ENV: {{ .Values.env | quote }}
  PUBLIC_HOST: {{ .Values.host | quote }}
'''


def chart_files(extra: dict | None = None) -> dict[str, str]:
    files = {"chart/Chart.yaml": CHART_YAML, "chart/values.yaml": VALUES, "chart/templates/deployment.yaml": DEPLOYMENT_TPL,
             "chart/templates/service.yaml": SERVICE_TPL, "chart/templates/configmap.yaml": CONFIGMAP_TPL}
    files.update(extra or {})
    return files


def values_prod(tag: str = "2.2.0", probe: str = "/health", replicas: int = 2) -> str:
    return (f"replicaCount: {replicas}\nimage:\n  tag: {tag}\nprobe:\n  path: {probe}\nenv: production\nhost: orders.fixitlab.local\n")


def seed_images(state: dict, tags=("2.2.0", "2.3.0", "2.4.0")) -> None:
    for t in tags:
        cl.add_image(state, APP_IMAGE, t, serves=["/health", "/orders"], port=8080, built_from=f"release-{t}")


def _release(p: P, ns: str = "production", name: str = "app") -> dict | None:
    return helm.current(p.s, ns, name)


def _prod_values_probe(p: P) -> str:
    obj, _err = repo.parse(p.file("chart/values-prod.yaml") or "")
    return str(((obj or {}).get("probe") or {}).get("path", ""))


# ── H1. the pipeline's helm upgrade left the release failed ────────────────────────────────

H1_WF = '''name: Deploy
on:
  push:
    branches: [main]
jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: azure/k8s-set-context@v4
        with:
          kubeconfig: ${{ secrets.KUBE_CONFIG }}
      - name: Upgrade the release
        run: helm upgrade --install app ./chart -f chart/values-prod.yaml -n production --wait --timeout 60s
'''


def _h1_setup(state: dict) -> None:
    files = app_files({**chart_files({"chart/values-prod.yaml": values_prod("2.2.0")}), WF + "deploy.yml": H1_WF})
    state.clear()
    state.update(cl.new_world(files))
    seed_images(state)
    cl.add_secret(state, "KUBE_CONFIG", KUBECONFIG)
    state["ingress"]["orders.fixitlab.local"] = ["production", "app"]
    cl.replay(state, [({"chart/values-prod.yaml": values_prod("2.2.0")}, "release: 2.2.0"), ({"chart/values-prod.yaml": values_prod("2.3.0")}, "release: 2.3.0"),
                      ({"chart/values-prod.yaml": values_prod("2.3.0", probe="/healthz")}, "ops: use the new /healthz probe path")])
    tasks_ui(state, ["actions", "helm", "cluster", "code"], "actions")


def _h1_t1(p: P):
    rel = _release(p)
    if rel is None:
        return False, "There is no Helm release app in production"
    if rel["status"] != "deployed":
        return False, f"Release app is {rel['status']} (revision {rel['revision']}): {rel['description']}"
    st = p.status("production", "Deployment", "app")
    return st["health"] == "Healthy", f"production/app is {st['health']}: {st.get('reason', '')}"


def _h1_t2(p: P):
    path = _prod_values_probe(p)
    if path != "/health":
        return False, f"values-prod.yaml sets the readiness probe to {path or '(nothing)'}, but the image serves /health"
    return True, ""


def _h1_t3(p: P):
    text = " ".join(str(s.get("run", "")) for s in _steps(p, WF + "deploy.yml", "deploy"))
    if "--atomic" not in text:
        return False, "The helm upgrade does not use --atomic: a failed upgrade leaves the release failed instead of rolling back"
    if "--wait" not in text and "--atomic" not in text:
        return False, "The helm upgrade does not wait for the rollout"
    run, why = _green_head(p, WF + "deploy.yml", "Deploy workflow")
    if run is None:
        return False, why
    if "has been upgraded" not in p.log_text(run):
        return False, "The run on the current commit did not upgrade the release"
    return True, ""


def _h1_keep(p: P):
    text = " ".join(str(s.get("run", "")) for s in _steps(p, WF + "deploy.yml", "deploy"))
    if "--wait" not in text and "--atomic" not in text:
        return False, "The pipeline must still wait for the rollout"
    if not re.search(r"helm upgrade --install app\s", text) or "-n production" not in text:
        return False, "The release name or namespace changed: this is a repair of release app in production"
    if helm.current(p.s, "production", "app") is None:
        return False, "The release was uninstalled instead of repaired"
    return True, ""


LABS.register(
    "devops-helm-atomic-rollback-needed", title="Helm upgrade failed in CI and left the release in 'failed' state",
    ticket="The last deploy ran `helm upgrade --wait`, timed out, and the release is stuck in 'failed'. The previous version is still answering but nothing new can ship. "
           "Get the release deployed again, correct what broke it, and make the pipeline recover from this by itself next time.",
    setup=_h1_setup,
    tasks=[
        ("release-deployed", "Release app is deployed and production/app is Healthy",
         "Open the Helm tab: the history shows each revision and why the last one failed. A failed upgrade can be undone with a rollback to the last revision that worked.", pred(_h1_t1)),
        ("values-fixed", "values-prod.yaml no longer asks for a probe path the image does not serve",
         "The failing pods report a readiness probe error. Compare the probe path in chart/values-prod.yaml with what the image serves (it answers /health).", pred(_h1_t2)),
        ("atomic-pipeline", "The pipeline uses --atomic and its run on the current commit is green",
         "`helm upgrade --atomic` rolls the release back by itself when the upgrade fails. Add it to the command, commit to main, and read the run.", pred(_h1_t3)),
    ],
    constraints=[pred(_h1_keep)],
    limitations=["Helm is modelled: charts render with Go-template subset functions, releases keep a revision history, `--wait` checks the rollout of Deployments and `--atomic` rolls back on failure. Hooks, subcharts and OCI registries are not modelled."],
)


# ── H2. production deployed with staging values and a chart that demands a tag ──────────────

H2_WF = '''name: Deploy production
on:
  push:
    branches: [main]
env:
  IMAGE: registry.fixitlab.local/app
jobs:
  deploy:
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
      - uses: azure/k8s-set-context@v4
        with:
          kubeconfig: ${{ secrets.KUBE_CONFIG }}
      - name: Lint the chart
        run: helm lint ./chart -f chart/values-staging.yaml
      - name: Deploy
        run: helm upgrade --install app ./chart -f chart/values-staging.yaml -n production --atomic --wait
'''
VALUES_STAGING = "replicaCount: 1\nenv: staging\nhost: staging.orders.fixitlab.local\n"
VALUES_PROD2 = "replicaCount: 3\nenv: production\nhost: orders.fixitlab.local\n"


def _h2_setup(state: dict) -> None:
    files = app_files({**chart_files({"chart/values-staging.yaml": VALUES_STAGING, "chart/values-prod.yaml": VALUES_PROD2}), WF + "deploy.yml": H2_WF})
    state.clear()
    state.update(cl.new_world(files))
    cl.add_secret(state, "REGISTRY_TOKEN", TOKEN)
    cl.add_token(state, REGISTRY, "ci-bot", TOKEN)
    cl.add_secret(state, "KUBE_CONFIG", KUBECONFIG)
    cl.replay(state, [({"src/server.js": files["src/server.js"] + "// helm 1\n"}, "feat: deploy production with Helm")])
    tasks_ui(state, ["actions", "helm", "cluster", "code"], "actions")


def _h2_cmd(p: P, name: str) -> str:
    return " ".join(str(s.get("run", "")) for s in _steps(p, WF + "deploy.yml", "deploy") if s.get("name") == name)


def _h2_t1(p: P):
    run = _head_run(p, WF + "deploy.yml")
    if run is None:
        return False, "No run has used the current commit of main yet: commit your change to main"
    job = next(iter(run["jobs"]), None)
    lint = next((s for s in (job or {}).get("steps", []) if s["name"] == "Lint the chart"), None)
    if lint is None or lint["conclusion"] != "success":
        errs = [ln for ln in (lint or {}).get("lines", []) if "[ERROR]" in ln]
        return False, ("helm lint fails: " + (errs[0].split("[ERROR]")[-1].strip() if errs else "see the log")[:200]) if lint else "The chart lint step did not run"
    return True, ""


def _h2_t2(p: P):
    cm = p.obj("production", "ConfigMap", "app-config")
    dep = p.obj("production", "Deployment", "app")
    if cm is None or dep is None:
        return False, "The chart's objects are not in production yet"
    if (cm.get("data") or {}).get("APP_ENV") != "production" or int(dep["spec"].get("replicas", 0)) != 3:
        return False, (f"Production runs with APP_ENV={(cm.get('data') or {}).get('APP_ENV')} and {dep['spec'].get('replicas')} replica(s): "
                       "it was deployed with another environment's values file")
    return True, ""


def _h2_t3(p: P):
    run, why = _green_head(p, WF + "deploy.yml", "Deploy production workflow")
    if run is None:
        return False, why
    rel = _release(p)
    img = [o for o in (rel or {}).get("objects", []) if o["kind"] == "Deployment"]
    if not rel or rel["status"] != "deployed" or not img or not img[0]["spec"]["template"]["spec"]["containers"][0]["image"].endswith(":" + actions.full_sha(p.head())):
        return False, "Release app does not run the image built from the current commit"
    return True, ""


def _h2_keep(p: P):
    if p.file("chart/values-staging.yaml") != VALUES_STAGING or p.file("chart/values-prod.yaml") != VALUES_PROD2:
        return False, "A values file was edited: pick the right file for production instead of changing the other environment's values"
    if p.file("chart/templates/deployment.yaml") != DEPLOYMENT_TPL:
        return False, "The chart template was changed: it must keep demanding image.tag"
    if "--atomic" not in _h2_cmd(p, "Deploy"):
        return False, "The deploy command must keep --atomic"
    return True, ""


LABS.register(
    "devops-helm-values-wrong-environment", title="Production deploy is red at `helm lint`, and once green it runs with staging values",
    ticket="The Deploy production workflow fails at the chart lint step. Make it deploy the chart with production's values and the image this commit built, "
           "without changing the chart or the other environment's values.",
    setup=_h2_setup,
    tasks=[
        ("lint-passes", "The chart lint step passes on the current commit",
         "Read the lint error: the chart's template requires a value that no values file provides. The pipeline builds an image tagged with the commit; pass that tag with `--set image.tag=...`.", pred(_h2_t1)),
        ("prod-values", "Production runs with production's configuration (APP_ENV=production, 3 replicas)",
         "Look at which values file the deploy command passes with `-f`: the repository has one per environment.", pred(_h2_t2)),
        ("release-current", "The run is green and release app runs the image built from the current commit",
         "Both the lint step and the deploy step need the values file and the tag; commit to main and read the Helm tab.", pred(_h2_t3)),
    ],
    constraints=[pred(_h2_keep)],
    limitations=["The chart is rendered with the lab's Go-template subset; `required`, `default`, `quote`, `toYaml | nindent`, `include`, `if`, `range` and `with` are supported."],
)


# ── H3. helm install refuses to adopt objects created by kubectl apply ─────────────────────

H3_WF = '''name: Deploy
on:
  push:
    branches: [main]
jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: azure/k8s-set-context@v4
        with:
          kubeconfig: ${{ secrets.KUBE_CONFIG }}
      - name: Install the chart
        run: helm upgrade --install app ./chart -f chart/values-prod.yaml -n production --set image.tag=2.4.0 --atomic --wait
'''


def _h3_setup(state: dict) -> None:
    files = app_files({**chart_files({"chart/values-prod.yaml": values_prod("2.4.0", replicas=3)}), WF + "deploy.yml": H3_WF})
    state.clear()
    state.update(cl.new_world(files))
    seed_images(state)
    cl.add_secret(state, "KUBE_CONFIG", KUBECONFIG)
    # the old way: objects applied by hand with kubectl, no Helm metadata
    cl.add_deployment(state, "production", "app", f"{APP_IMAGE}:2.2.0", replicas=1, probe="/health", container="app")
    cl.add_service(state, "production", "app", {"app": "app"}, host="orders.fixitlab.local")
    import copy
    secret = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "app-db", "namespace": "production"}, "data": {"url": "cG9zdGdyZXM6Ly9sYWI="}}
    actions.kube.apply_object(state, copy.deepcopy(secret), "production")
    cl.replay(state, [({"CHANGELOG.md": "migrate to Helm\n"}, "ops: deploy production with the Helm chart")])
    tasks_ui(state, ["actions", "helm", "cluster", "code"], "actions")


def _owned(live: dict | None, name: str = "app", ns: str = "production") -> bool:
    md = (live or {}).get("metadata") or {}
    return ((md.get("labels") or {}).get(helm.MANAGED) == "Helm" and (md.get("annotations") or {}).get(helm.REL_NAME) == name
            and (md.get("annotations") or {}).get(helm.REL_NS) == ns)


def _h3_t1(p: P):
    for kind in ("Deployment", "Service"):
        live = p.obj("production", kind, "app")
        if live is not None and not _owned(live):
            return False, f"{kind} app exists in production without Helm's ownership metadata, so `helm upgrade --install` refuses to import it"
    return True, ""


def _h3_t2(p: P):
    rel = _release(p)
    if rel is None or rel["status"] != "deployed":
        return False, "Release app is not deployed" if rel is None else f"Release app is {rel['status']}: {rel['description']}"
    return True, ""


def _h3_t3(p: P):
    run, why = _green_head(p, WF + "deploy.yml", "Deploy workflow")
    if run is None:
        return False, why
    dep = p.obj("production", "Deployment", "app")
    st = p.status("production", "Deployment", "app")
    if dep is None or int(dep["spec"].get("replicas", 0)) != 3 or st["health"] != "Healthy":
        return False, "production/app does not have the chart's 3 healthy replicas yet"
    return True, ""


def _h3_keep(p: P):
    if p.obj("production", "Secret", "app-db") is None:
        return False, "The app-db Secret was deleted: it holds the production database URL and is not part of the chart"
    if p.file("chart/values-prod.yaml") != values_prod("2.4.0", replicas=3):
        return False, "values-prod.yaml was changed"
    return True, ""


LABS.register(
    "devops-helm-release-ownership-conflict", title="`helm upgrade --install` fails: resource exists and cannot be imported into the release",
    ticket="Production was deployed with `kubectl apply`; the team is moving to the Helm chart and the pipeline fails with 'invalid ownership metadata'. "
           "Bring the existing objects under Helm's management and finish the deploy, without touching the database Secret.",
    setup=_h3_setup,
    tasks=[
        ("no-conflicts", "No object the chart renders is blocked by an unmanaged copy in the cluster",
         "Helm only adopts objects that carry its labels and annotations. Open the Cluster tab: the Deployment and the Service were created without them. There is one error per object, one at a time.", pred(_h3_t1)),
        ("release-deployed", "Release app is deployed", "Once nothing conflicts, re-run the failed run or push a commit: the upgrade creates the release.", pred(_h3_t2)),
        ("pipeline-green", "The run on the current commit is green and production/app has the chart's 3 healthy replicas",
         "Check the Cluster tab: the chart sets replicaCount 3 through values-prod.yaml.", pred(_h3_t3)),
    ],
    constraints=[pred(_h3_keep)],
    limitations=["Helm's ownership check compares the `app.kubernetes.io/managed-by: Helm` label and the `meta.helm.sh/release-name` / `release-namespace` annotations of an existing object."],
)
