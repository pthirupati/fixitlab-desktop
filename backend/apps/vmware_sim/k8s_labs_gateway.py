"""A Gateway API troubleshooting lab: an HTTPRoute that is neither accepted nor resolvable."""

from __future__ import annotations

from . import k8s_gateway
from . import k8s_model as M
from . import k8s_net as N
from . import k8s_world as W
from .k8s_labs import audit_has, obj, ok, register

HOST = "shop.fixitlab.local"

EDGE = """apiVersion: v1
kind: Namespace
metadata: {name: edge}
---
apiVersion: v1
kind: Namespace
metadata: {name: shop}
---
apiVersion: gateway.networking.k8s.io/v1
kind: GatewayClass
metadata: {name: lab}
spec: {controllerName: fixitlab.local/gateway-controller}
---
apiVersion: gateway.networking.k8s.io/v1
kind: Gateway
metadata: {name: public, namespace: edge}
spec:
  gatewayClassName: lab
  listeners:
  - name: http
    protocol: HTTP
    port: 80
    allowedRoutes:
      namespaces:
        from: Selector
        selector: {matchLabels: {gateway-access: "true"}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: web, namespace: shop}
spec:
  replicas: 2
  selector: {matchLabels: {app: web}}
  template:
    metadata: {labels: {app: web}}
    spec:
      containers:
      - name: web
        image: docker.io/library/nginx:1.25
        ports: [{containerPort: 80}]
---
apiVersion: v1
kind: Service
metadata: {name: web, namespace: shop}
spec:
  selector: {app: web}
  ports: [{name: http, port: 80, targetPort: 80}]
"""

ROUTE = """apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata: {name: web, namespace: shop}
spec:
  parentRefs: [{name: public, namespace: edge}]
  hostnames: [shop.fixitlab.local]
  rules:
  - matches: [{path: {type: PathPrefix, value: /}}]
    backendRefs: [{name: web, port: %d}]
"""


def _setup(state: dict) -> None:
    W.apply_yaml(state, EDGE)
    W._namespace_defaults(state)
    W.apply_yaml(state, ROUTE % 8080)
    state["external_dns"][HOST] = True
    state["files"]["/home/lab/shop/route.yaml"] = ROUTE % 8080


def _diagnose(state):
    return ok(audit_has(state, ("get", "describe"), "HTTPRoute", "web"), "read the route's status: kubectl describe httproute web -n shop")


def _attached(state):
    route = obj(state, "HTTPRoute", "shop", "web")
    if not route:
        return False, "HTTPRoute web does not exist in shop"
    conditions = {c["type"]: c for p in (route.get("status") or {}).get("parents") or [] for c in p["conditions"]}
    for name in ("Accepted", "ResolvedRefs"):
        if (conditions.get(name) or {}).get("status") != "True":
            return False, f"{name} is not True: {(conditions.get(name) or {}).get('message', 'no status')}"
    return True, ""


def _serves(state):
    good, why = _attached(state)
    if not good:
        return False, why
    res = N.http_request(state, None, f"http://{HOST}/")
    return ok(res.get("ok") and res.get("status") == 200, f"http://{HOST}/ does not answer 200 through the gateway")


def _not_open(state):
    gw = M.get(state, "Gateway", "edge", "public")
    rules = [((l.get("allowedRoutes") or {}).get("namespaces") or {}).get("from") for l in (gw or {}).get("spec", {}).get("listeners") or []]
    return ok(gw and "All" not in rules, "the shared gateway must not be opened to every namespace")


register(
    "k8s-gateway-route-not-attached",
    title="The HTTPRoute That Never Attached",
    ticket="shop.fixitlab.local moved to the shared Gateway edge/public, and it answers 404. The route is shop/web (manifest shop/route.yaml). "
           "Make the route attach and serve the web service. Other teams share the gateway: do not open it to every namespace.",
    setup=_setup,
    tasks=[
        ("diagnose", "Read the route status", "kubectl describe httproute web -n shop", _diagnose),
        ("attach", "The route is Accepted and its references resolve",
         "The listener admits namespaces by label, and the backend port must be the Service port.", _attached),
        ("serve", "shop.fixitlab.local answers through the gateway", "curl or the Lab Browser should return 200.", _serves),
    ],
    constraints=[_not_open],
    limitations=["Gateway API models HTTP routing, attachment and status; filters, weights and ReferenceGrant are not simulated."],
)
