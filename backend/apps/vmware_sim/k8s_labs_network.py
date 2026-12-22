"""Service, NetworkPolicy, Ingress and RBAC labs: traffic that does not arrive and access that is refused."""

from __future__ import annotations

import copy

from . import k8s_ctl as C
from . import k8s_model as M
from . import k8s_net as N
from . import k8s_world as W
from .k8s_labs import (container, dep_healthy, obj, ok, pods_of, reach, register, shop_world, tpl_spec, toolbox_pod, unchanged)
from .k8s_labs_workloads import API_DEF, PUBLIC, REG, _api_image, _svc

# =========================================================================== 8. Service selector and targetPort

INV_DEF = W.imgdef(8086, entrypoint=["/app/inventory"], binaries=PUBLIC + ["/app/inventory", "curl"], endpoints={"/": 200, "/healthz": 200, "/items": 200},
                   bodies={"/items": '[{"sku":"A-100","qty":12},{"sku":"B-200","qty":0}]'}, mem_mb=80, startup_seconds=1, log_start="inventory listening on :8086")


def _setup_service(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/inventory:1.1.0", INV_DEF, tags=("1.1.0",), private=False)
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: Deployment
metadata: {name: inventory, namespace: shop, labels: {app: inventory}}
spec:
  replicas: 2
  selector: {matchLabels: {app: inventory}}
  template:
    metadata: {labels: {app: inventory, tier: backend}}
    spec:
      containers:
      - name: inventory
        image: registry.fixitlab.local/shop/inventory:1.1.0
        ports: [{name: http, containerPort: 8086}]
        readinessProbe: {httpGet: {path: /healthz, port: http}}
        resources: {requests: {cpu: 50m, memory: 64Mi}, limits: {memory: 128Mi}}
---
apiVersion: v1
kind: Service
metadata: {name: inventory, namespace: shop, labels: {app: inventory}}
spec:
  selector: {app: inventory-api}
  ports: [{name: http, port: 80, targetPort: 80}]
---
apiVersion: v1
kind: Service
metadata: {name: inventory-metrics, namespace: shop}
spec:
  selector: {app: inventory}
  ports: [{name: metrics, port: 9100, targetPort: 8086}]
""")


def _sv_selector(state):
    svc = obj(state, "Service", "shop", "inventory")
    if svc is None:
        return False, "the inventory Service was deleted"
    sel = svc["spec"].get("selector") or {}
    pods = [p for p in pods_of(state, "shop") if M.sel_match(sel, M.labels_of(p)) and "inventory" in M.name_of(p)]
    return ok(bool(sel) and pods, f"the Service selector {sel} matches no inventory pod (kubectl get pods -n shop --show-labels)")


def _sv_endpoints(state):
    if not _sv_selector(state)[0]:
        return False, "the Service selector still matches nothing"
    ep = obj(state, "Endpoints", "shop", "inventory")
    n = sum(len(s.get("addresses") or []) for s in (ep or {}).get("subsets") or [])
    return ok(n == 2, f"the Service has {n} ready endpoints, expected 2 (kubectl get endpoints inventory -n shop)")


def _sv_port(state):
    if not _sv_endpoints(state)[0]:
        return False, "the Service has no endpoints yet"
    ep = obj(state, "Endpoints", "shop", "inventory")
    ports = {p["port"] for s in ep.get("subsets") or [] for p in s.get("ports") or []}
    return ok(ports == {8086}, f"the Service forwards to port(s) {sorted(ports)} but the container listens on 8086 (kubectl describe service shows TargetPort)")


def _sv_serve(state):
    if not _sv_port(state)[0]:
        return False, "the Service does not forward to the right port yet"
    return reach(state, "shop", "http://inventory.shop/items", 200, "A-100")


def _sv_constraints(state):
    svc = obj(state, "Service", "shop", "inventory")
    d = obj(state, "Deployment", "shop", "inventory")
    tl = d["spec"]["template"]["metadata"]["labels"]
    if tl != {"app": "inventory", "tier": "backend"}:
        return False, "the Deployment's pod labels were changed: fix the Service, not the workload"
    if not set((svc["spec"].get("selector") or {}).items()) <= set(tl.items()):
        return False, "the Service selector must match the Deployment's pod template labels"
    for p in pods_of(state, "shop", app="inventory"):
        if set(M.labels_of(p)) - set(tl) - {"pod-template-hash"}:
            return False, f"pod {M.name_of(p)} was relabelled by hand: that change disappears with the next restart"
    ok_, why = unchanged(state, "Service", "shop", "inventory-metrics", "the inventory-metrics Service")
    if not ok_:
        return ok_, why
    return ok(svc["spec"]["ports"][0].get("port") == 80, "the Service must keep serving on port 80")


register(
    "k8s-service-selector-typo",
    title="inventory Service Has No Endpoints",
    ticket="Storefront calls to http://inventory.shop fail with 'connection refused' although both inventory pods are Running and Ready. Find why the Service routes nowhere "
           "and repair it on the Service side (the Deployment is correct and must not change).",
    setup=_setup_service,
    tasks=[
        ("selector", "The Service selector matches the inventory pods",
         "kubectl describe service inventory -n shop shows Endpoints: <none>. Compare its Selector with kubectl get pods -n shop --show-labels.", _sv_selector),
        ("endpoints", "kubectl get endpoints lists both pods",
         "Once the selector is right both pods appear as ready endpoints.", _sv_endpoints),
        ("port", "The endpoints use the port the container listens on",
         "The endpoint port is 80 but the application listens on 8086 (containerPort http). Fix targetPort (a number or the port name http).", _sv_port),
        ("serve", "http://inventory.shop/items answers 200",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://inventory.shop/items", _sv_serve),
    ],
    constraints=[_sv_constraints],
)


# =========================================================================== 9. NetworkPolicy: egress deny + ingress label mismatch

DB_DEF = W.imgdef(5432, entrypoint=["/app/db"], binaries=PUBLIC + ["/app/db"], endpoints={}, mem_mb=80, log_start="db ready")
CACHE_DEF = W.imgdef(6379, entrypoint=["/app/cache"], binaries=PUBLIC + ["/app/cache"], endpoints={}, mem_mb=40, log_start="cache ready")


def _setup_netpol(state: dict) -> None:
    shop_world(state)
    _api_image(state, "api")
    W.add_image(state, f"{REG}/shop/db:15", DB_DEF, tags=("15",), private=False)
    W.add_image(state, f"{REG}/shop/cache:7", CACHE_DEF, tags=("7",), private=False)
    W.add_image(state, f"{REG}/shop/web:1.0", W.imgdef(8080, entrypoint=["/app/web"], binaries=PUBLIC + ["/app/web", "curl", "wget", "nslookup"], endpoints={"/": 200, "/healthz": 200},
                                                           bodies={"/": "web"}, mem_mb=40), tags=("1.0",), private=False)

    def dep(name: str, image: str, port: int, replicas: int = 1) -> str:
        return f"""---
apiVersion: apps/v1
kind: Deployment
metadata: {{name: {name}, namespace: shop, labels: {{app: {name}}}}}
spec:
  replicas: {replicas}
  selector: {{matchLabels: {{app: {name}}}}}
  template:
    metadata: {{labels: {{app: {name}}}}}
    spec:
      containers:
      - name: {name}
        image: {image}
        ports: [{{containerPort: {port}}}]
        resources: {{requests: {{cpu: 20m, memory: 32Mi}}, limits: {{memory: 256Mi}}}}
"""
    W.apply_yaml(state, dep("web", f"{REG}/shop/web:1.0", 8080, 2) + dep("api", f"{REG}/shop/api:2.3.0", 8080) + dep("cache", f"{REG}/shop/cache:7", 6379)
                 + dep("db", f"{REG}/shop/db:15", 5432)
                 + _svc("api", "shop", "api", 8080, 8080) + _svc("cache", "shop", "cache", 6379, 6379) + _svc("db", "shop", "db", 5432, 5432) + _svc("web", "shop", "web", 80, 8080)
                 + """---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: web-egress-default-deny, namespace: shop}
spec:
  podSelector: {matchLabels: {app: web}}
  policyTypes: [Egress]
  egress:
  - to: [{podSelector: {matchLabels: {app: cache}}}]
    ports: [{port: 6379, protocol: TCP}]
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: api-allow-frontend, namespace: shop}
spec:
  podSelector: {matchLabels: {app: api}}
  policyTypes: [Ingress]
  ingress:
  - from: [{podSelector: {matchLabels: {app: frontend}}}]
    ports: [{port: 8080, protocol: TCP}]
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: db-allow-api, namespace: shop}
spec:
  podSelector: {matchLabels: {app: db}}
  policyTypes: [Ingress]
  ingress:
  - from: [{podSelector: {matchLabels: {app: api}}}]
    ports: [{port: 5432, protocol: TCP}]
""")


def _web_pod(state):
    return toolbox_pod(state, "shop", "web")


def _np_dns(state):
    pod = _web_pod(state)
    if pod is None:
        return False, "no web pod is running"
    ok_, why = N.dns_ok(state, pod)
    return ok(ok_, f"web cannot resolve cluster DNS names: {why}")


def _np_api(state):
    if not _np_dns(state)[0]:
        return False, "web cannot resolve DNS yet, so it cannot find api"
    pod = _web_pod(state)
    res = N.http_request(state, pod, "http://api.shop:8080/healthz")
    if not res["ok"]:
        return False, f"web cannot reach api: {res['error']} ({'; '.join(res['trace'])})"
    return ok(res["status"] == 200, f"api answered {res['status']}")


def _np_cache(state):
    for prev in (_np_dns, _np_api):
        if not prev(state)[0]:
            return False, "web cannot resolve and reach api yet"
    pod = _web_pod(state)
    res = N.http_request(state, pod, "http://cache.shop:6379/")
    return ok(res["ok"], f"web lost its path to the cache: {res['error']}")


def _np_constraints(state):
    pod = _web_pod(state)
    if pod is None:
        return False, "no web pod"
    for name in ("web-egress-default-deny", "db-allow-api"):
        if obj(state, "NetworkPolicy", "shop", name) is None:
            return False, f"NetworkPolicy {name} was deleted: it is part of the security design"
    res = N.http_request(state, pod, "http://db.shop:5432/")
    if res["ok"]:
        return False, "web can now reach the database directly: it must only be reachable from api"
    tb = toolbox_pod(state, "shop", "toolbox")
    if tb is not None:
        r2 = N.http_request(state, tb, "http://api.shop:8080/healthz")
        if r2["ok"]:
            return False, "api is now reachable from any pod: allow web only, not everything"
    for pol in M.listing(state, "NetworkPolicy", "shop"):
        for rule in (pol["spec"].get("ingress") or []) + (pol["spec"].get("egress") or []):
            if rule == {}:
                return False, f"NetworkPolicy {M.name_of(pol)} contains an allow-all rule"
    return True, ""


register(
    "k8s-netpol-block-egress",
    title="web Cannot Reach api: NetworkPolicy Blocks the Traffic",
    ticket="After the security team added NetworkPolicies to shop, the web pods can no longer call api (curl: could not resolve host, then timeouts). web may talk only to cache, "
           "api and DNS; api accepts only web; db accepts only api. Repair the policies to allow exactly that, keeping default-deny in place.",
    setup=_setup_netpol,
    tasks=[
        ("dns", "web pods can resolve cluster DNS names",
         "kubectl exec -n shop deploy/web -- nslookup api.shop times out: the egress policy omits DNS. Add an egress rule to the kube-dns pods in kube-system on port 53 (UDP and TCP).", _np_dns),
        ("api", "web can call http://api.shop:8080/healthz",
         "Two policies are involved: web's egress must allow api:8080, and api's ingress allows pods labelled app=frontend, but the web pods are labelled app=web.", _np_api),
        ("cache", "web still reaches cache and the whole path works together",
         "Do not replace the existing cache rule: add to it.", _np_cache),
    ],
    constraints=[_np_constraints],
    limitations=["NetworkPolicy is evaluated as the Kubernetes API defines it (selectors, namespaceSelector, ports, ipBlock); the network plugin itself is not modelled."],
)


# =========================================================================== 10. Ingress: pathType, class, backend port

ADMIN_DEF = W.imgdef(8090, entrypoint=["/app/admin"], binaries=PUBLIC + ["/app/admin", "curl"], endpoints={"/": 200, "/healthz": 200}, bodies={"/": "admin console"}, mem_mb=50)


def _setup_ingress(state: dict) -> None:
    shop_world(state)
    _api_image(state, "api")
    W.add_image(state, f"{REG}/shop/admin:1.0", ADMIN_DEF, tags=("1.0",), private=False)
    state["external_dns"].update({"shop.example.com": "lb", "admin.shop.example.com": "lb"})
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: Deployment
metadata: {name: web, namespace: shop, labels: {app: web}}
spec:
  replicas: 2
  selector: {matchLabels: {app: web}}
  template:
    metadata: {labels: {app: web}}
    spec:
      containers:
      - {name: web, image: docker.io/library/nginx:1.25, ports: [{containerPort: 80}]}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: api, namespace: shop, labels: {app: api}}
spec:
  replicas: 2
  selector: {matchLabels: {app: api}}
  template:
    metadata: {labels: {app: api}}
    spec:
      containers:
      - {name: api, image: "registry.fixitlab.local/shop/api:2.3.0", ports: [{containerPort: 8080}]}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: admin, namespace: shop, labels: {app: admin}}
spec:
  replicas: 1
  selector: {matchLabels: {app: admin}}
  template:
    metadata: {labels: {app: admin}}
    spec:
      containers:
      - {name: admin, image: "registry.fixitlab.local/shop/admin:1.0", ports: [{containerPort: 8090}]}
---
apiVersion: v1
kind: Service
metadata: {name: web, namespace: shop}
spec:
  selector: {app: web}
  ports: [{name: http, port: 80, targetPort: 80}]
---
apiVersion: v1
kind: Service
metadata: {name: api, namespace: shop}
spec:
  selector: {app: api}
  ports: [{name: http, port: 8080, targetPort: 8080}]
---
apiVersion: v1
kind: Service
metadata: {name: admin, namespace: shop}
spec:
  selector: {app: admin}
  ports: [{name: http, port: 80, targetPort: 8090}]
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: {name: shop, namespace: shop}
spec:
  ingressClassName: nginx
  rules:
  - host: shop.example.com
    http:
      paths:
      - {path: /api, pathType: Exact, backend: {service: {name: api, port: {number: 8080}}}}
      - {path: /, pathType: Prefix, backend: {service: {name: web, port: {number: 80}}}}
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata: {name: shop-admin, namespace: shop}
spec:
  ingressClassName: nginx-internal
  rules:
  - host: admin.shop.example.com
    http:
      paths:
      - {path: /, pathType: Prefix, backend: {service: {name: admin, port: {name: admin-ui}}}}
""")


def _ing_api(state):
    return reach(state, "shop", "http://shop.example.com/api/items", 200, "widget")


def _ing_class(state):
    ing = obj(state, "Ingress", "shop", "shop-admin")
    if ing is None:
        return False, "the shop-admin Ingress was deleted"
    return ok(N.ingress_class_handled(state, ing), f"no controller serves ingressClassName '{ing['spec'].get('ingressClassName')}' (kubectl get ingressclass); the ADDRESS column stays empty")


def _ing_backend(state):
    if not _ing_class(state)[0]:
        return False, "the shop-admin Ingress is still ignored by the controller"
    return reach(state, "shop", "http://admin.shop.example.com/", 200, "admin console")


def _ing_all(state):
    for prev in (_ing_api, _ing_backend):
        if not prev(state)[0]:
            return False, "the api route and the admin route must both work first"
    return reach(state, "shop", "http://shop.example.com/", 200, "Welcome to nginx")


def _ing_constraints(state):
    ing = obj(state, "Ingress", "shop", "shop")
    if ing is None or not N.ingress_class_handled(state, ing):
        return False, "the shop Ingress must keep using the nginx class"
    for rule in ing["spec"].get("rules") or []:
        for p in (rule.get("http") or {}).get("paths") or []:
            svc = ((p.get("backend") or {}).get("service") or {}).get("name")
            if p.get("path") == "/" and svc != "web":
                return False, "the root path / must keep serving the web storefront"
            if not rule.get("host"):
                return False, "ingress rules must stay host-specific"
    adm = obj(state, "Ingress", "shop", "shop-admin")
    for rule in (adm or {}).get("spec", {}).get("rules") or []:
        if rule.get("host") != "admin.shop.example.com":
            return False, "the admin console must stay on its own host"
    return True, ""


register(
    "k8s-ingress-pathtype-404",
    title="Ingress Returns 404 for /api and 503 for the Admin Console",
    ticket="Through the ingress controller, https://shop.example.com/api/items answers 404 from the web storefront, and admin.shop.example.com does not work at all "
           "(no address, then 503). Fix the Ingress objects: keep one host per site, keep / on the storefront, and do not expose admin under the shop host.",
    setup=_setup_ingress,
    tasks=[
        ("pathtype", "shop.example.com/api/items reaches the API through the ingress and returns the item list",
         "pathType Exact matches only the literal /api; /api/items falls through to /. Use Prefix for the API path.", _ing_api),
        ("class", "The shop-admin Ingress is claimed by the nginx controller (it gets an ADDRESS)",
         "kubectl get ingress shows no ADDRESS for shop-admin. Its ingressClassName names a class that does not exist; kubectl get ingressclass lists nginx.", _ing_class),
        ("backend", "admin.shop.example.com answers 200 with the console",
         "kubectl describe ingress shop-admin: the backend port name admin-ui does not exist on Service admin (its port is named http).", _ing_backend),
        ("all", "All three routes work together (api, storefront and admin)",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://shop.example.com/ and the same for /api/items and the admin host.", _ing_all),
    ],
    constraints=[_ing_constraints],
    limitations=["The ingress controller is modelled as ingress-nginx: host and path matching (Exact/Prefix), class selection, backend resolution and 404/502/503/504 answers. TLS termination and rewrite regexes are not modelled."],
)


# =========================================================================== 11. RBAC

RELOADER_DEF = W.imgdef(8087, entrypoint=["/app/reloader"], binaries=PUBLIC + ["/app/reloader", "curl"], endpoints={"/": 200, "/healthz": 200},
                        bodies={"/healthz": "watching configmaps"}, rbac=[("list", "configmaps"), ("watch", "configmaps")], mem_mb=40,
                        log_start="reloader: watching ConfigMaps in the namespace")


def _setup_rbac(state: dict) -> None:
    shop_world(state)
    W.ensure_namespace(state, "staging")
    W.add_image(state, f"{REG}/shop/reloader:0.7.0", RELOADER_DEF, tags=("0.7.0",), private=False)
    W.apply_yaml(state, """
apiVersion: v1
kind: ServiceAccount
metadata: {name: reloader, namespace: shop}
---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata: {name: configmap-reader, namespace: shop}
rules:
- {apiGroups: [""], resources: [configmaps], verbs: [get]}
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata: {name: reloader-binding, namespace: shop}
roleRef: {apiGroup: rbac.authorization.k8s.io, kind: Role, name: configmap-reader}
subjects:
- {kind: ServiceAccount, name: reloader, namespace: default}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: reloader, namespace: shop, labels: {app: reloader}}
spec:
  replicas: 1
  selector: {matchLabels: {app: reloader}}
  template:
    metadata: {labels: {app: reloader}}
    spec:
      serviceAccountName: reloader
      containers:
      - name: reloader
        image: registry.fixitlab.local/shop/reloader:0.7.0
        ports: [{containerPort: 8087}]
""" + _svc("reloader", "shop", "reloader", 80, 8087))


SA = "system:serviceaccount:shop:reloader"


def _rb_binding(state):
    return ok(N.can_i(state, SA, "get", "configmaps", "shop"),
              "the ServiceAccount shop/reloader has no permission on configmaps at all: check who the RoleBinding really binds (kubectl describe rolebinding reloader-binding -n shop)")


def _rb_verbs(state):
    if not _rb_binding(state)[0]:
        return False, "the ServiceAccount is not bound to the Role yet"
    miss = [v for v in ("list", "watch") if not N.can_i(state, SA, v, "configmaps", "shop")]
    return ok(not miss, f"reloader still cannot {', '.join(miss)} configmaps (kubectl auth can-i list configmaps --as={SA} -n shop)")


def _rb_running(state):
    if not _rb_verbs(state)[0]:
        return False, "the permissions are not complete yet"
    return dep_healthy(state, "shop", "reloader", 1)


def _rb_serve(state):
    if not _rb_running(state)[0]:
        return False, "reloader is not Running yet"
    return reach(state, "shop", "http://reloader.shop/healthz", 200, "watching")


def _rb_constraints(state):
    for verb, res, ns in (("delete", "configmaps", "shop"), ("update", "configmaps", "shop"), ("get", "secrets", "shop"), ("list", "secrets", "shop"),
                          ("list", "configmaps", "staging"), ("list", "pods", "shop"), ("create", "rolebindings", "shop")):
        if N.can_i(state, SA, verb, res, ns):
            return False, f"reloader can now {verb} {res} in {ns}: that is more than the ticket asked for (least privilege)"
    for crb in M.listing(state, "ClusterRoleBinding"):
        for s in crb.get("subjects") or []:
            if s.get("name") in ("reloader", "default") and s.get("kind") == "ServiceAccount":
                return False, f"ClusterRoleBinding {M.name_of(crb)} grants the ServiceAccount cluster-wide access"
    for role in M.listing(state, "Role", "shop") + M.listing(state, "ClusterRole"):
        if M.name_of(role) in ("view", "edit", "cluster-admin"):
            continue
        for rule in role.get("rules") or []:
            if "*" in (rule.get("verbs") or []) or "*" in (rule.get("resources") or []):
                return False, f"Role {M.name_of(role)} uses a wildcard: grant exactly get, list and watch on configmaps"
    return ok(tpl_spec(state, "shop", "reloader").get("serviceAccountName") == "reloader", "reloader must keep running as its own ServiceAccount (not default)")


register(
    "k8s-rbac-sa-forbidden",
    title="reloader Crashes: ServiceAccount Is Forbidden",
    ticket="The reloader Deployment in shop crashes at start with 'configmaps is forbidden'. It runs as ServiceAccount reloader and only needs to get, list and watch ConfigMaps in shop. "
           "Repair the RBAC with least privilege: no wildcards, no secrets, no cluster-wide access, nothing for other ServiceAccounts.",
    setup=_setup_rbac,
    tasks=[
        ("binding", "The reloader ServiceAccount in shop is bound to the Role",
         "kubectl auth can-i get configmaps --as=system:serviceaccount:shop:reloader -n shop says no. kubectl describe rolebinding reloader-binding -n shop: the subject is in the wrong namespace.", _rb_binding),
        ("verbs", "The Role allows get, list and watch on configmaps",
         "kubectl describe role configmap-reader -n shop shows only get. The app lists and watches: add exactly those verbs.", _rb_verbs),
        ("running", "The reloader pod is Running and Ready",
         "Crash-looping pods retry on their own; check kubectl get pods -n shop and kubectl logs.", _rb_running),
        ("serve", "http://reloader.shop/healthz answers 200",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://reloader.shop/healthz", _rb_serve),
    ],
    constraints=[_rb_constraints],
    limitations=["Authorization is evaluated from Roles, ClusterRoles and their bindings as the RBAC API defines (rules, verbs, resources, API groups); resourceNames and non-resource URLs are not modelled."],
)
