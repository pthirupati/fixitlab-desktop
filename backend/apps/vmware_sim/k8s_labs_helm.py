"""Helm labs on the lab terminal's `helm` (see k8s_helm.py): a bad upgrade that must be rolled back, and an install that collides with
objects Helm does not own. Both are graded on the release Secrets and the live objects, never on what was typed."""

from __future__ import annotations

import re

from . import k8s_ctl as C
from . import k8s_helm as H
from . import k8s_kubectl as K
from . import k8s_model as M
from . import k8s_world as W
from .k8s_labs import audit_has, dep_healthy, obj, ok, reach, register, shop_world

PUBLIC = W.PUBLIC_BINARIES
REG = "registry.fixitlab.local"

WEB_DEF = W.imgdef(80, entrypoint=["/docker-entrypoint.sh", "nginx"], binaries=PUBLIC + ["/docker-entrypoint.sh", "nginx", "curl"], endpoints={"/": 200},
                   bodies={"/": "web ok"}, mem_mb=40, startup_seconds=1, log_start="web ready")


def _facts(state: dict) -> dict:
    return state.setdefault("facts", {})


def _helm(state: dict, line: str) -> None:
    text, rc = K.run_line(state, line)
    if rc != 0:
        raise RuntimeError(f"lab setup command failed: {line}: {text}")


def _latest(state: dict, name: str, ns: str = "shop") -> dict | None:
    revs = H.revisions(state, name, ns)
    return revs[-1] if revs else None


def _manifest_image(rel: dict, kind: str = "Deployment") -> str:
    for d in M.load_yaml_docs(re.sub(r"^# Source:.*$", "", rel["manifest"], flags=re.M)):
        if d["kind"] == kind:
            return d["spec"]["template"]["spec"]["containers"][0]["image"]
    return ""


# =========================================================================== 1. A bad `helm upgrade` that must be rolled back

def _setup_upgrade(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/web:2.3.0", WEB_DEF, tags=("2.3.0", "2.2.9"), private=False)
    state["helm"] = {"repos": {"fixitlab": H.REPO_URL}}
    _helm(state, "helm install web fixitlab/webapp -n shop --set replicaCount=2")
    _helm(state, "helm upgrade web fixitlab/webapp -n shop --reuse-values --set image.tag=2.4.0-rc1 --set replicaCount=3")
    C.reconcile(state)


def _u_diag(state):
    return ok(audit_has(state, ("helm-history", "helm-status", "helm-get"), "Release", "web", "shop") or audit_has(state, ("describe",), "Pod", "web-", "shop"),
              "Look at the release first: helm history web -n shop, helm get values web -n shop, or kubectl describe pod on the stuck web pod")


def _u_recovered(state):
    rel = _latest(state, "web")
    if rel is None:
        return False, "the web release no longer exists: recover it with a rollback or a corrected upgrade, not by uninstalling it"
    tag = H.merge(H.CHARTS["fixitlab/webapp"]["values"], rel["config"])["image"]
    ref = f'{tag["repository"]}:{tag["tag"]}'
    _, why, _ = M.lookup_image(state, ref)
    if why:
        return False, f"the current release revision {rel['version']} still deploys image {ref}, which cannot be pulled (kubectl describe pod shows ImagePullBackOff)"
    return ok(rel["status"] == "deployed", f"release revision {rel['version']} is {rel['status']}, not deployed")


def _u_managed(state):
    if not _u_recovered(state)[0]:
        return False, "the release still deploys an image that cannot be pulled"
    rel = _latest(state, "web")
    d = obj(state, "Deployment", "shop", "web")
    if d is None:
        return False, "the web Deployment is missing"
    live = d["spec"]["template"]["spec"]["containers"][0]["image"]
    want = _manifest_image(rel)
    if live != want:
        return False, f"the live Deployment runs {live} but release revision {rel['version']} says {want}: the cluster has drifted from the release (repair it through helm, not kubectl edits)"
    return True, ""


def _u_serve(state):
    if not _u_managed(state)[0]:
        return False, "the release and the cluster do not agree yet"
    rel = _latest(state, "web")
    replicas = int(H.merge(H.CHARTS["fixitlab/webapp"]["values"], rel["config"])["replicaCount"])
    ok_, why = dep_healthy(state, "shop", "web", replicas)
    if not ok_:
        return False, why
    return reach(state, "shop", "http://web.shop/", 200, "web ok")


def _u_constraints(state):
    revs = H.revisions(state, "web", "shop")
    if len(revs) < 3 or revs[0]["version"] != 1:
        return False, "the release history was thrown away (uninstall and reinstall): roll back or upgrade the existing release so its history stays intact"
    rel = revs[-1]
    cfg = H.merge(H.CHARTS["fixitlab/webapp"]["values"], rel["config"])
    if not 2 <= int(cfg["replicaCount"]) <= 6:
        return False, "replicaCount must stay between 2 and 6"
    if obj(state, "Service", "shop", "web") is None:
        return False, "the web Service was deleted"
    return ok(rel["chart"]["ref"] == "fixitlab/webapp", "the release must keep using the fixitlab/webapp chart")


register(
    "k8s-helm-bad-upgrade-rollback",
    title="web Release Broken by helm upgrade: ImagePullBackOff",
    ticket="Last night's helm upgrade of the web release in shop (chart fixitlab/webapp) moved it to a release-candidate image and 3 replicas. A new pod is stuck in ImagePullBackOff and the rollout never finished. "
           "Recover the release with Helm - keep its history, do not uninstall it and do not patch the Deployment by hand - and prove web answers at http://web.shop/.",
    setup=_setup_upgrade,
    tasks=[
        ("diagnose", "Look at the release's history or values, or at the stuck pod",
         "helm history web -n shop; helm get values web -n shop; kubectl describe pod -n shop -l app.kubernetes.io/instance=web.", _u_diag),
        ("recovered", "The latest release revision deploys an image that exists and is 'deployed'",
         "helm rollback web 1 -n shop (creates a new revision from revision 1), or helm upgrade web fixitlab/webapp -n shop --reuse-values --set image.tag=2.3.0.", _u_recovered),
        ("managed", "The live Deployment matches the release's manifest (no drift)",
         "Fixing the image with kubectl set image would leave the cluster different from what Helm recorded: repair it through helm so helm get manifest web -n shop and the cluster agree.", _u_managed),
        ("serve", "web runs all its replicas Ready and http://web.shop/ answers 200",
         "kubectl get pods -n shop; kubectl exec -n shop deploy/toolbox -- curl -s http://web.shop/", _u_serve),
    ],
    constraints=[_u_constraints],
    limitations=["`helm` is a small model of Helm 3: one built-in repository (fixitlab) with two charts, releases stored as Secrets, install/upgrade/rollback/uninstall/list/history/status/get/template/show/repo/search. No chart downloads, dependencies, hooks or tests; "
                 "--wait checks Deployment readiness."],
)


# =========================================================================== 2. helm install over objects Helm does not own

def _setup_conflict(state: dict) -> None:
    shop_world(state)
    state["helm"] = {"repos": {"fixitlab": H.REPO_URL}}
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: Deployment
metadata: {name: catalog, namespace: shop, labels: {app: catalog}}
spec:
  replicas: 1
  selector: {matchLabels: {app: catalog}}
  template:
    metadata: {labels: {app: catalog}}
    spec:
      containers:
      - {name: catalog, image: "docker.io/library/nginx:1.25", ports: [{name: http, containerPort: 80}]}
---
apiVersion: v1
kind: Service
metadata: {name: catalog, namespace: shop, labels: {app: catalog}}
spec:
  selector: {app: catalog}
  ports: [{name: http, port: 80, targetPort: http}]
---
apiVersion: v1
kind: Service
metadata: {name: catalog-metrics, namespace: shop, labels: {app: catalog}}
spec:
  selector: {app: catalog}
  ports: [{name: metrics, port: 9100, targetPort: http}]
""")
    C.reconcile(state)
    _facts(state)["metrics_uid"] = obj(state, "Service", "shop", "catalog-metrics")["metadata"]["uid"]


def _c_diag(state):
    return ok(audit_has(state, ("helm-attempt",), "Release", "catalog", "shop"),
              "Try the install and read the error: helm install catalog fixitlab/webapp -n shop ... (the failure names the object and the missing ownership metadata)")


def _owned(state, kind: str) -> bool:
    o = obj(state, kind, "shop", "catalog")
    return bool(o) and not H._owned_by(o, "catalog", "shop")


def _c_resolved(state):
    for kind in ("Deployment", "Service"):
        o = obj(state, kind, "shop", "catalog")
        if o is not None and H._owned_by(o, "catalog", "shop"):
            return False, f'{kind} "catalog" exists and is not owned by a Helm release: Helm refuses to take it over. Remove it (kubectl delete) or give it Helm\'s ownership labels and annotations, then install'
    return True, ""


def _c_installed(state):
    if not _c_resolved(state)[0]:
        return False, "the unmanaged objects still block the release"
    rel = _latest(state, "catalog")
    if rel is None or rel["status"] != "deployed":
        return False, "there is no deployed Helm release named catalog (helm list -n shop)"
    cfg = H.merge(H.CHARTS["fixitlab/webapp"]["values"], rel["config"])
    bad = []
    if int(cfg["replicaCount"]) != 3:
        bad.append("replicaCount must be 3")
    if int(cfg["service"]["port"]) != 8080:
        bad.append("service.port must be 8080")
    if cfg["image"]["repository"] != "docker.io/library/nginx" or str(cfg["image"]["tag"]) != "1.25":
        bad.append("the image must be docker.io/library/nginx:1.25")
    return ok(not bad, "the release values are not what the ticket asks for: " + "; ".join(bad))


def _c_serving(state):
    if not _c_installed(state)[0]:
        return False, "the release is not installed with the right values yet"
    rel = _latest(state, "catalog")
    d = obj(state, "Deployment", "shop", "catalog")
    if d is None or d["spec"]["template"]["spec"]["containers"][0]["image"] != _manifest_image(rel) or int(d["spec"].get("replicas", 1)) != 3:
        return False, "the live Deployment does not match the release manifest (drift)"
    ok_, why = dep_healthy(state, "shop", "catalog", 3)
    if not ok_:
        return False, why
    return reach(state, "shop", "http://catalog.shop:8080/", 200)


def _c_constraints(state):
    if obj(state, "Service", "shop", "catalog-metrics") is None or obj(state, "Service", "shop", "catalog-metrics")["metadata"]["uid"] != _facts(state).get("metrics_uid"):
        return False, "the unrelated catalog-metrics Service was deleted or recreated: only the catalog Deployment and Service block the release"
    names = {r["name"] for r in H.all_releases(state, "shop")}
    if names - {"catalog"}:
        return False, "install exactly one release named catalog (no extra releases)"
    return True, ""


register(
    "k8s-helm-install-ownership-conflict",
    title="helm install catalog Fails: Object Exists and Cannot Be Imported",
    ticket="Platform policy: catalog in shop must be a Helm release named catalog from chart fixitlab/webapp, 3 replicas, image docker.io/library/nginx:1.25 and Service port 8080. "
           "A hand-made catalog Deployment and Service already exist, so the install fails. Get the release installed and healthy. The catalog-metrics Service belongs to someone else.",
    setup=_setup_conflict,
    tasks=[
        ("diagnose", "Run the install and read the error",
         "helm install catalog fixitlab/webapp -n shop --set replicaCount=3 ... fails and names the object that is in the way.", _c_diag),
        ("resolved", "No unmanaged catalog Deployment or Service remains in the way",
         "Helm only takes over objects that carry its ownership metadata. The simplest repair is kubectl delete deployment catalog -n shop && kubectl delete service catalog -n shop.", _c_resolved),
        ("installed", "Release catalog is deployed with replicaCount 3, service.port 8080 and image nginx:1.25",
         "helm install catalog fixitlab/webapp -n shop --set replicaCount=3 --set service.port=8080 --set image.repository=docker.io/library/nginx --set image.tag=1.25; helm get values catalog -n shop.", _c_installed),
        ("serving", "catalog runs 3 Ready replicas, matches the release, and answers on port 8080",
         "kubectl get pods -n shop; kubectl exec -n shop deploy/toolbox -- curl -s http://catalog.shop:8080/", _c_serving),
    ],
    constraints=[_c_constraints],
    limitations=["`helm` is a small model of Helm 3: ownership is checked from the managed-by label and the meta.helm.sh annotations exactly as Helm does, but there is one built-in repository (fixitlab) and no chart downloads, dependencies, hooks or tests."],
)
