"""A two cluster lab: move an application from one context to another."""

from __future__ import annotations

from . import k8s_api as A
from . import k8s_ctl as C
from . import k8s_model as M
from . import k8s_world as W
from .k8s_labs import dep_healthy, obj, ok, register

SHOP = """apiVersion: v1
kind: Namespace
metadata: {name: shop}
---
apiVersion: v1
kind: ConfigMap
metadata: {name: web-config, namespace: shop}
data: {CURRENCY: "%s"}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: web, namespace: shop, labels: {app: web}}
spec:
  replicas: %d
  selector: {matchLabels: {app: web}}
  template:
    metadata: {labels: {app: web}}
    spec:
      containers:
      - name: web
        image: docker.io/library/nginx:1.25
        envFrom: [{configMapRef: {name: web-config}}]
        ports: [{containerPort: 80}]
---
apiVersion: v1
kind: Service
metadata: {name: web, namespace: shop}
spec:
  type: LoadBalancer
  selector: {app: web}
  ports: [{name: http, port: 80, targetPort: 80}]
"""


def _setup(state: dict) -> None:
    old = W.new_world(seed=f"{state.get('seed', 'k8s')}:legacy")
    W.apply_yaml(old, SHOP % ("CHF", 3))
    W._namespace_defaults(old)
    C.reconcile(old)
    old["_setup"] = False
    A.tick(old, 2400)
    C.reconcile(old)
    old.pop("files", None)
    old["audit"] = []
    state["home_context"] = "platform"
    state["peers"] = {"legacy": old}
    state["files"]["/home/lab/shop/web.yaml"] = SHOP % ("EUR", 2)


def _legacy(state: dict) -> dict:
    return state["peers"]["legacy"]


def _looked(state):
    return ok(any(a["kind"] == "ConfigMap" and a["verb"] in ("get", "list", "describe") for a in _legacy(state).get("audit") or []),
              "look at the live configuration on the legacy cluster first")


def _moved(state):
    cm = obj(state, "ConfigMap", "shop", "web-config")
    if not cm or (cm.get("data") or {}).get("CURRENCY") != "CHF":
        return False, "web-config on platform does not hold the value legacy runs with"
    good, why = dep_healthy(state, "shop", "web", 3)
    if not good:
        return False, why
    svc = obj(state, "Service", "shop", "web")
    return ok(svc and ((svc.get("status") or {}).get("loadBalancer") or {}).get("ingress"), "web on platform has no external address")


def _retired(state):
    if not _moved(state)[0]:
        return False, "platform does not serve web yet: keep legacy running"
    dep = M.get(_legacy(state), "Deployment", "shop", "web")
    return ok(dep and int(dep["spec"].get("replicas", 1)) == 0, "web on legacy still runs")


register(
    "k8s-multicluster-migrate",
    title="Move the Shop to a New Cluster",
    ticket="web in shop must move from the legacy cluster to the platform cluster (both are contexts in your kubeconfig). The repository copy "
           "shop/web.yaml is out of date: platform must run with the same configuration and replica count as legacy does now. Once platform "
           "serves it, scale web on legacy to 0. Do not delete anything on legacy.",
    setup=_setup,
    tasks=[
        ("inspect", "Read what legacy really runs", "kubectl config get-contexts; kubectl --context legacy get configmap,deployment -n shop -o yaml", _looked),
        ("deploy", "platform runs web with the legacy configuration and replicas",
         "Edit shop/web.yaml (currency and replicas), then kubectl --context platform apply -f shop/web.yaml.", _moved),
        ("retire", "web on legacy is scaled to 0", "kubectl --context legacy scale deployment web -n shop --replicas=0", _retired),
    ],
    constraints=[lambda s: ok(M.get(_legacy(s), "Deployment", "shop", "web") and M.get(_legacy(s), "ConfigMap", "shop", "web-config"),
                              "something was deleted on legacy")],
    limitations=["Two independent lab clusters; no data or traffic moves between them."],
)
