"""Workload-level Kubernetes labs: containers that crash, never start, never become ready or cannot be scheduled."""

from __future__ import annotations

import copy

from . import k8s_ctl as C
from . import k8s_describe as D
from . import k8s_model as M
from . import k8s_net as N
from . import k8s_world as W
from .k8s_labs import (audit_has, container, dep_healthy, dep_status, obj, ok, pods_of, reach, register, shop_world, tpl_spec, unchanged)

PUBLIC = W.PUBLIC_BINARIES
REG = "registry.fixitlab.local"

API_DEF = W.imgdef(8080, entrypoint=["/app/server"], binaries=PUBLIC + ["/app/server", "/app/migrate", "curl"],
                   endpoints={"/": 200, "/healthz": 200, "/ready": 200, "/api/items": 200},
                   bodies={"/": "shop-api", "/healthz": "ok", "/ready": "ready", "/api/items": '[{"id":1,"name":"widget"},{"id":2,"name":"gadget"}]'},
                   mem_mb=120, startup_seconds=5, log_start="shop-api listening on :8080")


def _api_image(state: dict, name: str = "api", tags: tuple[str, ...] = ("2.3.0", "2.2.9"), **over) -> None:
    d = copy.deepcopy(API_DEF)
    d.update(over)
    W.add_image(state, f"{REG}/shop/{name}:{tags[0]}", d, tags=tags, private=False)


def _svc(name: str, ns: str, selector_app: str, port: int, target: int | str) -> str:
    return f"""---
apiVersion: v1
kind: Service
metadata: {{name: {name}, namespace: {ns}, labels: {{app: {selector_app}}}}}
spec:
  selector: {{app: {selector_app}}}
  ports: [{{name: http, port: {port}, targetPort: {target}}}]
"""


# =========================================================================== 1. bad command

def _setup_bad_command(state: dict) -> None:
    shop_world(state)
    _api_image(state)
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: Deployment
metadata: {name: api, namespace: shop, labels: {app: api}}
spec:
  replicas: 3
  selector: {matchLabels: {app: api}}
  template:
    metadata: {labels: {app: api}}
    spec:
      containers:
      - name: api
        image: registry.fixitlab.local/shop/api:2.3.0
        command: ["/app/serv", "--port=8080"]
        ports: [{name: http, containerPort: 8080}]
        resources: {requests: {cpu: 100m, memory: 128Mi}, limits: {memory: 256Mi}}
""" + _svc("api", "shop", "api", 8080, 8080))


def _bc_diag(state):
    return ok(audit_has(state, ("describe", "logs"), "Pod", "api-"),
              "Read the failure first: describe a crashing api pod (kubectl describe pod) or read its logs, and note the exit reason")


def _bc_command(state):
    c = container(state, "shop", "api")
    _, _, defn = M.lookup_image(state, c["image"])
    cmd = list(c.get("command") or defn.get("entrypoint") or [])
    return ok(cmd and C._binary_exists(defn, cmd[0]), f"the container command {cmd[:1]} is not an executable in the image (kubectl describe pod shows the start error)")


def _bc_rollout(state):
    return dep_healthy(state, "shop", "api", 3)


def _bc_e2e(state):
    a = _bc_command(state)
    if not a[0]:
        return a
    b = _bc_rollout(state)
    if not b[0]:
        return False, "the api deployment is not fully rolled out yet"
    return reach(state, "shop", "http://api.shop:8080/api/items", 200, "widget")


def _bc_constraints(state):
    c = container(state, "shop", "api")
    return ok(c["image"] == f"{REG}/shop/api:2.3.0", "the image was swapped: the ticket is about the command, the release image must stay 2.3.0")


register(
    "k8s-crashloop-bad-command",
    title="api CrashLoopBackOff After Friday's Release",
    ticket="Storefront returns 503. In namespace shop the api Deployment (3 replicas, image shop/api:2.3.0) has every pod in CrashLoopBackOff since the last "
           "manifest change. Find out why the container never starts, fix the manifest, and prove the API answers at http://api.shop:8080/api/items.",
    setup=_setup_bad_command,
    tasks=[
        ("diagnose", "Read why the api pods fail (describe a pod or read its logs)",
         "kubectl get pods -n shop, then kubectl describe pod <api pod> -n shop and look at Last State and the Events.", _bc_diag),
        ("command", "The api container command points at an executable that exists in the image",
         "The image ships /app/server. Correct the command in the Deployment (kubectl patch, kubectl set, or edit the manifest and apply it).", _bc_command),
        ("rollout", "All 3 api replicas are Running and Ready on the corrected pod template",
         "After the fix the Deployment rolls new pods; kubectl rollout status deployment/api -n shop tells you when it is done.", _bc_rollout),
        ("serve", "http://api.shop:8080/api/items answers 200 with the item list from inside the cluster",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://api.shop:8080/api/items", _bc_e2e),
    ],
    constraints=[_bc_constraints, lambda s: unchanged(s, "Service", "shop", "api", "the api Service")],
    limitations=["The container runtime is not modelled: a command that does not exist in the image fails with the runtime's start error, as the kubelet reports it."],
)


# =========================================================================== 2. missing env / config / secret

ORDERS_DEF = W.imgdef(8081, entrypoint=["/app/orders"], binaries=PUBLIC + ["/app/orders", "curl"],
                      endpoints={"/": 200, "/healthz": 200, "/ready": 200}, bodies={"/healthz": "ok"},
                      env_required=["DB_HOST", "DB_PASSWORD"], env_service={"DB_HOST": 5432}, mem_mb=100, startup_seconds=3,
                      log_start="orders-service listening on :8081")


def _setup_missing_env(state: dict) -> None:
    shop_world(state)
    W.ensure_namespace(state, "staging")
    W.add_image(state, f"{REG}/shop/orders:1.8.2", ORDERS_DEF, tags=("1.8.2",), private=False)
    W.add_image(state, "docker.io/library/postgres:16", W.imgdef(5432, entrypoint=["docker-entrypoint.sh", "postgres"],
                                                                  binaries=PUBLIC + ["docker-entrypoint.sh", "postgres"], endpoints={}, mem_mb=150, startup_seconds=2,
                                                                  log_start="database system is ready to accept connections"), tags=("16",))
    W.apply_yaml(state, """
apiVersion: v1
kind: ConfigMap
metadata: {name: orders-config, namespace: shop}
data:
  DB_HOSTNAME: postgress.shop.svc.cluster.local
  LOG_LEVEL: info
---
apiVersion: v1
kind: Secret
metadata: {name: orders-db, namespace: staging}
stringData: {password: staging-db-pass}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: postgres, namespace: shop, labels: {app: postgres}}
spec:
  replicas: 1
  selector: {matchLabels: {app: postgres}}
  template:
    metadata: {labels: {app: postgres}}
    spec:
      containers:
      - name: postgres
        image: docker.io/library/postgres:16
        env: [{name: POSTGRES_PASSWORD, value: lab-only}]
        ports: [{containerPort: 5432}]
---
apiVersion: v1
kind: Service
metadata: {name: postgres, namespace: shop}
spec:
  selector: {app: postgres}
  ports: [{port: 5432, targetPort: 5432}]
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: orders, namespace: shop, labels: {app: orders}}
spec:
  replicas: 2
  selector: {matchLabels: {app: orders}}
  template:
    metadata: {labels: {app: orders}}
    spec:
      containers:
      - name: orders
        image: registry.fixitlab.local/shop/orders:1.8.2
        ports: [{containerPort: 8081}]
        env:
        - name: DB_HOST
          valueFrom: {configMapKeyRef: {name: orders-config, key: DB_HOST}}
        - name: DB_PASSWORD
          valueFrom: {secretKeyRef: {name: orders-db, key: password}}
""" + _svc("orders", "shop", "orders", 8081, 8081))


def _env_refs(state):
    d = obj(state, "Deployment", "shop", "orders")
    if d is None:
        return False, "the orders Deployment was deleted"
    c = container(state, "shop", "orders")
    for e in c.get("env") or []:
        r = (e.get("valueFrom") or {}).get("configMapKeyRef")
        if r:
            cm = obj(state, "ConfigMap", "shop", r["name"])
            if cm is None:
                return False, f"ConfigMap {r['name']} is referenced by {e['name']} but does not exist in shop"
            if r["key"] not in (cm.get("data") or {}):
                return False, f"{e['name']} reads key {r['key']} from ConfigMap {r['name']}, which has no such key (it has {sorted((cm.get('data') or {}))})"
    return True, ""


def _env_secret(state):
    c = container(state, "shop", "orders")
    ref = next(((e["valueFrom"]["secretKeyRef"]) for e in c.get("env") or [] if (e.get("valueFrom") or {}).get("secretKeyRef")), None)
    if ref is None:
        return False, "DB_PASSWORD no longer comes from a Secret"
    sec = obj(state, "Secret", "shop", ref["name"])
    if sec is None:
        return False, f"Secret {ref['name']} does not exist in namespace shop (the one the ticket mentions lives in staging)"
    if not M.unb64((sec.get("data") or {}).get(ref["key"], "")):
        return False, f"Secret {ref['name']} has no non-empty key {ref['key']}"
    return True, ""


def _env_hostvalue(state):
    a = _env_refs(state)
    if not a[0]:
        return a
    c = container(state, "shop", "orders")
    env: dict = {}
    C._env_value(state, "shop", c, env)
    host = env.get("DB_HOST", "")
    svc = N.resolve_service_name(state, host, "shop")
    return ok(svc is not None and M.name_of(svc) == "postgres", f"DB_HOST is '{host}', which is not the name of a Service in the cluster (kubectl get svc -n shop)")


def _env_running(state):
    for prev in (_env_refs, _env_secret, _env_hostvalue):
        r = prev(state)
        if not r[0]:
            return False, "the configuration is not complete yet (see the tasks above)"
    return dep_healthy(state, "shop", "orders", 2)


def _env_constraints(state):
    c = container(state, "shop", "orders")
    for e in c.get("env") or []:
        r = (e.get("valueFrom") or {})
        for k in ("configMapKeyRef", "secretKeyRef"):
            if r.get(k, {}).get("optional"):
                return False, f"{e['name']} was made optional to hide the missing value: fix the value, not the check"
    pw = next((e for e in c.get("env") or [] if e["name"] == "DB_PASSWORD"), None)
    if not pw or "value" in pw or not (pw.get("valueFrom") or {}).get("secretKeyRef"):
        return False, "DB_PASSWORD must keep coming from a Secret, never a plaintext value in the Deployment"
    return True, ""


register(
    "k8s-crashloop-missing-env",
    title="orders Will Not Start: Missing Configuration",
    ticket="After the namespace move the orders Deployment (2 replicas) in shop never becomes Ready. Its pods report configuration errors, then crash once the "
           "configuration is found. Repair the configuration the right way (no plaintext password, no optional hacks) and make orders healthy.",
    setup=_setup_missing_env,
    tasks=[
        ("config", "Every ConfigMap key the Deployment reads exists",
         "kubectl describe pod shows 'couldn't find key ...'. Either add the key to the ConfigMap or point the Deployment at the key that exists.", _env_refs),
        ("secret", "The database password Secret exists in shop with a non-empty password",
         "The Secret lives in the staging namespace; create one named in the Deployment in shop (kubectl create secret generic ... --from-literal).", _env_secret),
        ("dbhost", "DB_HOST resolves to the postgres Service",
         "After the config loads the app logs a DNS error for the database host. Read kubectl logs and compare the value with kubectl get svc -n shop.", _env_hostvalue),
        ("healthy", "Both orders replicas are Ready and /healthz answers",
         "Crash-looping pods re-read the configuration on every restart; roll the Deployment if you changed its template.", _env_running),
    ],
    constraints=[_env_constraints, lambda s: unchanged(s, "Service", "shop", "orders", "the orders Service")],
    limitations=["Secret values are base64 text; the password value itself is not validated by the application."],
)


# =========================================================================== 3. liveness probe

CATALOG_DEF = W.imgdef(8080, entrypoint=["/app/catalog"], binaries=PUBLIC + ["/app/catalog", "curl"],
                       endpoints={"/": 200, "/healthz": 200, "/readyz": 200, "/api/products": 200},
                       bodies={"/api/products": '[{"sku":"A-100"},{"sku":"B-200"}]'}, mem_mb=140, startup_seconds=25,
                       log_start="catalog warming caches (25s) ... listening on :8080")


def _setup_bad_liveness(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/catalog:4.0.1", CATALOG_DEF, tags=("4.0.1",), private=False)
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: Deployment
metadata: {name: catalog, namespace: shop, labels: {app: catalog}}
spec:
  replicas: 3
  selector: {matchLabels: {app: catalog}}
  template:
    metadata: {labels: {app: catalog}}
    spec:
      containers:
      - name: catalog
        image: registry.fixitlab.local/shop/catalog:4.0.1
        ports: [{name: http, containerPort: 8080}]
        readinessProbe:
          httpGet: {path: /readyz, port: http}
          periodSeconds: 5
        livenessProbe:
          httpGet: {path: /health, port: http}
          initialDelaySeconds: 3
          periodSeconds: 5
          failureThreshold: 2
        resources: {requests: {cpu: 100m, memory: 160Mi}, limits: {memory: 256Mi}}
""" + _svc("catalog", "shop", "catalog", 80, "http"))


def _lp_path(state):
    p = container(state, "shop", "catalog").get("livenessProbe") or {}
    path = (p.get("httpGet") or {}).get("path")
    _, _, defn = M.lookup_image(state, container(state, "shop", "catalog")["image"])
    return ok(path in (defn.get("endpoints") or {}) and (defn["endpoints"][path] < 400), f"the liveness probe asks for {path or 'nothing'}, which the application answers with 404 (it serves /healthz)")


def _lp_timing(state):
    c = container(state, "shop", "catalog")
    _, _, defn = M.lookup_image(state, c["image"])
    sp, lp = c.get("startupProbe"), c.get("livenessProbe")
    start = int(defn.get("startup_seconds", 0))
    if sp:
        window = sp.get("initialDelaySeconds", 0) + sp.get("failureThreshold", 3) * sp.get("periodSeconds", 10)
        return ok(window >= start, f"the startup probe gives the app {window}s but it needs about {start}s to warm its caches")
    if not lp:
        return False, "the liveness probe was removed; keep it, but give the application time to start"
    window = lp.get("initialDelaySeconds", 0) + lp.get("failureThreshold", 3) * lp.get("periodSeconds", 10)
    return ok(window >= start, f"liveness gives the app {window}s (initialDelaySeconds + failureThreshold x periodSeconds) but it needs about {start}s to start, so the kubelet restarts it first")


def _lp_stable(state):
    for prev in (_lp_path, _lp_timing):
        if not prev(state)[0]:
            return False, "the probe settings are not correct yet"
    ok_, why = dep_healthy(state, "shop", "catalog", 3)
    if not ok_:
        return ok_, why
    restarts = sum(D.pod_restarts(p) for p in pods_of(state, "shop", app="catalog") if not C.is_terminating(p))
    return ok(restarts == 0, "pods are still restarting")


def _lp_serve(state):
    if not _lp_stable(state)[0]:
        return False, "catalog is not stable yet"
    return reach(state, "shop", "http://catalog.shop/api/products", 200, "A-100")


def _lp_constraints(state):
    c = container(state, "shop", "catalog")
    if not c.get("livenessProbe") and not c.get("startupProbe"):
        return False, "the health probes were removed instead of fixed"
    if not c.get("readinessProbe"):
        return False, "the readiness probe was removed"
    if (c.get("livenessProbe") or {}).get("failureThreshold", 3) == 0:
        return False, "the liveness probe was effectively disabled"
    return ok(int(obj(state, "Deployment", "shop", "catalog")["spec"].get("replicas", 1)) == 3, "catalog must keep 3 replicas")


register(
    "k8s-crashloop-bad-liveness",
    title="catalog Restarts Forever: Liveness Probe Problems",
    ticket="The catalog Deployment (3 replicas) in shop restarts every few seconds and the Service has no endpoints. The app needs about 25 seconds to warm its "
           "caches before it answers. Fix the probes without removing them, and get the catalog API serving through its Service.",
    setup=_setup_bad_liveness,
    tasks=[
        ("path", "The liveness probe checks a path the application really serves",
         "kubectl describe pod catalog-... shows 'Liveness probe failed: HTTP probe failed with statuscode: 404'. The app serves /healthz.", _lp_path),
        ("timing", "The kubelet waits long enough for the app to start (startupProbe or liveness delay)",
         "Correct path alone is not enough: initialDelaySeconds + failureThreshold x periodSeconds must exceed the ~25s startup, or add a startupProbe.", _lp_timing),
        ("stable", "All 3 catalog pods are Ready with no restarts on the new pod template",
         "Watch kubectl get pods -n shop; the RESTARTS column must stay 0 after the rollout.", _lp_stable),
        ("serve", "http://catalog.shop/api/products answers 200 through the Service",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://catalog.shop/api/products", _lp_serve),
    ],
    constraints=[_lp_constraints],
)


# =========================================================================== 4. readiness probe, no endpoints

PAY_DEF = W.imgdef(9090, entrypoint=["/app/pay"], binaries=PUBLIC + ["/app/pay", "curl"], endpoints={"/": 200, "/livez": 200, "/readyz": 200, "/pay/status": 200},
                   bodies={"/pay/status": '{"gateway":"up"}'}, mem_mb=90, startup_seconds=2, log_start="payments listening on :9090")


def _setup_readiness(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/payments:5.2.0", PAY_DEF, tags=("5.2.0",), private=False)
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: Deployment
metadata: {name: payments, namespace: shop, labels: {app: payments}}
spec:
  replicas: 2
  selector: {matchLabels: {app: payments}}
  template:
    metadata: {labels: {app: payments}}
    spec:
      containers:
      - name: payments
        image: registry.fixitlab.local/shop/payments:5.2.0
        ports: [{name: web, containerPort: 9090}]
        readinessProbe:
          httpGet: {path: /ready, port: 8080}
          periodSeconds: 5
        livenessProbe:
          httpGet: {path: /livez, port: web}
          periodSeconds: 10
          initialDelaySeconds: 5
        resources: {requests: {cpu: 50m, memory: 96Mi}, limits: {memory: 192Mi}}
""" + _svc("payments", "shop", "payments", 9090, "web"))


def _rd_probe(state):
    c = container(state, "shop", "payments")
    _, _, defn = M.lookup_image(state, c["image"])
    rp = c.get("readinessProbe")
    if not rp:
        return False, "the readiness probe was removed; fix it instead"
    ok_, why = C.probe_check(defn, c, rp, "10.0.0.1")
    return ok(ok_, f"the readiness probe fails: {why}")


def _rd_ready(state):
    if not _rd_probe(state)[0]:
        return False, "the readiness probe is still failing"
    return dep_healthy(state, "shop", "payments", 2)


def _rd_endpoints(state):
    if not _rd_ready(state)[0]:
        return False, "the payments pods are not Ready yet"
    ep = obj(state, "Endpoints", "shop", "payments")
    n = sum(len(s.get("addresses") or []) for s in (ep or {}).get("subsets") or [])
    return ok(n == 2, f"the payments Service has {n} ready endpoints, expected 2 (kubectl get endpoints payments -n shop)")


def _rd_serve(state):
    if not _rd_endpoints(state)[0]:
        return False, "the payments Service has no ready endpoints yet"
    return reach(state, "shop", "http://payments.shop:9090/pay/status", 200, "gateway")


def _rd_constraints(state):
    c = container(state, "shop", "payments")
    if not c.get("readinessProbe"):
        return False, "the readiness probe was removed"
    rp = c["readinessProbe"]
    if "exec" in rp or ("tcpSocket" in rp and "httpGet" not in rp):
        return False, "the readiness probe was weakened to a check that does not test the application"
    return ok(not (obj(state, "Deployment", "shop", "payments")["spec"].get("paused")), "the Deployment was left paused")


register(
    "k8s-readiness-probe-no-endpoints",
    title="payments Is Running but the Service Has No Endpoints",
    ticket="Checkout calls to http://payments.shop:9090 are refused. The payments pods show 0/1 Running and kubectl get endpoints payments is empty. Find out why "
           "Kubernetes keeps the pods out of the Service and restore it without removing the readiness check.",
    setup=_setup_readiness,
    tasks=[
        ("probe", "The readiness probe checks a path and port the application really serves",
         "kubectl describe pod shows 'Readiness probe failed: ... connection refused'. Compare the probe with the container port and the health path /readyz.", _rd_probe),
        ("ready", "Both payments pods are Ready",
         "Changing the probe in the Deployment rolls new pods; wait for kubectl get pods to show 1/1.", _rd_ready),
        ("endpoints", "The payments Service lists both pods as ready endpoints",
         "kubectl get endpoints payments -n shop must show two addresses.", _rd_endpoints),
        ("serve", "http://payments.shop:9090/pay/status answers 200 from the toolbox",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://payments.shop:9090/pay/status", _rd_serve),
    ],
    constraints=[_rd_constraints, lambda s: unchanged(s, "Service", "shop", "payments", "the payments Service")],
)


# =========================================================================== 5. image pull: rotated credentials + missing tag

WEB_DEF = W.imgdef(8080, entrypoint=["/app/web"], binaries=PUBLIC + ["/app/web", "curl"], endpoints={"/": 200, "/healthz": 200},
                   bodies={"/": "shop storefront"}, mem_mb=60, startup_seconds=1, log_start="storefront listening on :8080")
REG_USER, REG_OLD, REG_NEW = "ci-puller", "reg-token-v1", "reg-token-v2"


def _regcreds_yaml(ns: str, name: str, user: str, pw: str) -> str:
    import json
    cfg = {"auths": {REG: {"username": user, "password": pw, "auth": M.b64(f"{user}:{pw}")}}}
    return f"""---
apiVersion: v1
kind: Secret
metadata: {{name: {name}, namespace: {ns}}}
type: kubernetes.io/dockerconfigjson
data: {{.dockerconfigjson: {M.b64(json.dumps(cfg))}}}
"""


def _web_dep(tag: str) -> str:
    return f"""
apiVersion: apps/v1
kind: Deployment
metadata:
  name: web
  namespace: shop
  labels: {{app: web}}
  annotations: {{kubernetes.io/change-cause: "release web {tag}"}}
spec:
  replicas: 3
  selector: {{matchLabels: {{app: web}}}}
  template:
    metadata: {{labels: {{app: web}}}}
    spec:
      imagePullSecrets: [{{name: regcreds}}]
      containers:
      - name: web
        image: {REG}/shop/web:{tag}
        ports: [{{containerPort: 8080}}]
        resources: {{requests: {{cpu: 50m, memory: 64Mi}}, limits: {{memory: 128Mi}}}}
"""


def _setup_imagepull(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/web:2.3.0", WEB_DEF, tags=("2.3.0", "2.2.9"), private=True, users={REG_USER: REG_OLD})
    W.apply_yaml(state, _regcreds_yaml("shop", "regcreds", REG_USER, REG_OLD) + "---" + _web_dep("2.3.0") + _svc("web", "shop", "web", 80, 8080))
    C.reconcile(state)  # 2.3.0 starts with the valid credentials of the time
    state["registry"][REG]["users"] = {REG_USER: REG_NEW}  # the registry team rotates the robot token
    W.apply_yaml(state, _web_dep("2.3.1"))


def _reg_secret_ok(state: dict, secret_name: str, ns: str = "shop") -> bool:
    import json
    sec = obj(state, "Secret", ns, secret_name)
    if sec is None or sec.get("type") != "kubernetes.io/dockerconfigjson":
        return False
    try:
        auths = json.loads(M.unb64((sec.get("data") or {}).get(".dockerconfigjson", ""))).get("auths") or {}
    except ValueError:
        return False
    ent = auths.get(REG)
    reg = state["registry"][REG]
    return bool(ent and (reg.get("users") or {}).get(ent.get("username")) == ent.get("password"))


def _ip_creds(state):
    spec = tpl_spec(state, "shop", "web")
    names = [r["name"] for r in spec.get("imagePullSecrets") or []]
    sa = obj(state, "ServiceAccount", "shop", spec.get("serviceAccountName", "default"))
    names += [r["name"] for r in (sa or {}).get("imagePullSecrets") or []]
    if any(_reg_secret_ok(state, n) for n in names):
        return True, ""
    return False, f"none of the pull secrets used by web ({', '.join(names) or 'none'}) authenticates to {REG} with the rotated credentials (kubectl describe pod shows 'unauthorized')"


def _ip_tag(state):
    for c in tpl_spec(state, "shop", "web")["containers"]:
        reg, why, _ = M.lookup_image(state, c["image"])
        if why:
            return False, f"image {c['image']} does not exist in the registry ('not found'): ask which tags CI really published (kubectl rollout history deployment/web -n shop shows what ran before)"
    return True, ""


def _ip_rollout(state):
    for prev in (_ip_creds, _ip_tag):
        if not prev(state)[0]:
            return False, "the pull credentials and the image tag must both be right first"
    return dep_healthy(state, "shop", "web", 3)


def _ip_serve(state):
    if not _ip_rollout(state)[0]:
        return False, "web is not fully rolled out yet"
    return reach(state, "shop", "http://web.shop/", 200, "storefront")


def _ip_constraints(state):
    for c in tpl_spec(state, "shop", "web")["containers"]:
        host, repo, _ = M.parse_image(c["image"])
        if host != REG or repo != "shop/web":
            return False, "the image was swapped for one from another registry: the ticket is about pulling shop/web from the private registry"
    return ok(True, "")


register(
    "k8s-imagepull-wrong-tag",
    title="web Release Stuck in ImagePullBackOff",
    ticket="The 2.3.1 release of the storefront (web, 3 replicas, private registry registry.fixitlab.local) is stuck: the new pod is in ImagePullBackOff while the old "
           "version still serves. Yesterday the registry team rotated the ci-puller robot token to reg-token-v2, and CI reports the 2.3.1 build never published. "
           "Make web pull again and finish on an image that really exists.",
    setup=_setup_imagepull,
    tasks=[
        ("creds", "A pull secret with the rotated ci-puller credentials is attached to web",
         "kubectl describe pod on the stuck pod: the pull is 'unauthorized'. Create a docker-registry secret (kubectl create secret docker-registry) with the new token and make web use it (imagePullSecrets).", _ip_creds),
        ("tag", "The image tag web asks for exists in the registry",
         "After authentication succeeds the error changes to 'not found'. kubectl rollout history deployment/web shows the tag that ran before; 2.3.0 and 2.2.9 are published.", _ip_tag),
        ("rollout", "All 3 web replicas run the corrected pod template and are Ready",
         "kubectl rollout status deployment/web -n shop", _ip_rollout),
        ("serve", "http://web.shop/ answers 200 from inside the cluster",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://web.shop/", _ip_serve),
    ],
    constraints=[_ip_constraints, lambda s: unchanged(s, "Service", "shop", "web", "the web Service")],
    limitations=["Registry authentication is modelled as a username/password match against the secret's dockerconfigjson auth entry for the registry host."],
)


# =========================================================================== 6. pending: selector, taint, requests

REPORT_DEF = W.imgdef(8084, entrypoint=["/app/report"], binaries=PUBLIC + ["/app/report", "curl"], endpoints={"/": 200, "/healthz": 200},
                      bodies={"/": "report-gen ready"}, mem_mb=200, startup_seconds=2, log_start="report-gen listening on :8084")


def _setup_pending(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/report-gen:1.2.0", REPORT_DEF, tags=("1.2.0",), private=False)
    W.add_image(state, f"{REG}/shop/cache:3.0.0", W.imgdef(6379, entrypoint=["/app/cache"], binaries=PUBLIC + ["/app/cache"], endpoints={}, mem_mb=300), tags=("3.0.0",), private=False)
    for n, labels in (("worker-1", {"disktype": "hdd"}), ("worker-2", {"disk": "ssd"}), ("worker-3", {"disktype": "ssd"})):
        node = M.get(state, "Node", "", n)
        node["metadata"]["labels"].update(labels)
        node["metadata"]["annotations"]["inventory.fixitlab/storage"] = "hdd" if n == "worker-1" else "nvme-ssd"
    M.get(state, "Node", "", "worker-3")["spec"]["taints"].append({"key": "dedicated", "value": "batch", "effect": "NoSchedule"})
    M.get(state, "Node", "", "worker-3")["metadata"]["annotations"]["inventory.fixitlab/note"] = "reserved for the batch team"
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: Deployment
metadata: {name: cache, namespace: shop, labels: {app: cache}}
spec:
  replicas: 2
  selector: {matchLabels: {app: cache}}
  template:
    metadata: {labels: {app: cache}}
    spec:
      nodeSelector: {disk: ssd}
      containers:
      - name: cache
        image: registry.fixitlab.local/shop/cache:3.0.0
        resources: {requests: {cpu: 1500m, memory: 1Gi}, limits: {memory: 1Gi}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: report-gen, namespace: shop, labels: {app: report-gen}}
spec:
  replicas: 2
  selector: {matchLabels: {app: report-gen}}
  template:
    metadata: {labels: {app: report-gen}}
    spec:
      nodeSelector: {disktype: ssd}
      containers:
      - name: report-gen
        image: registry.fixitlab.local/shop/report-gen:1.2.0
        ports: [{containerPort: 8084}]
        resources: {requests: {cpu: 2500m, memory: 1Gi}, limits: {memory: 1Gi}}
""" + _svc("report-gen", "shop", "report-gen", 80, 8084))


def _pn_selector(state):
    sel = tpl_spec(state, "shop", "report-gen").get("nodeSelector") or {}
    cands = [n for n in M.listing(state, "Node") if M.name_of(n) not in ("worker-3", "cp-1") and C._affinity_ok({"spec": {"nodeSelector": sel}}, n)]
    return ok(bool(cands), f"no schedulable SSD node has the labels {sel}: the SSD node is labelled differently (kubectl get nodes --show-labels, kubectl describe node)")


def _pn_scheduled(state):
    if not _pn_selector(state)[0]:
        return False, "the node selector still matches no usable node"
    pods = [p for p in pods_of(state, "shop", app="report-gen") if not C.is_terminating(p)]
    pend = [p for p in pods if not p["spec"].get("nodeName")]
    if len(pods) != 2 or pend:
        msg = ((pend[0].get("status") or {}).get("conditions") or [{}])[0].get("message", "") if pend else ""
        return False, f"{len(pend)} report-gen pod(s) are still Pending: {msg[:160]}"
    return True, ""


def _pn_running(state):
    if not _pn_scheduled(state)[0]:
        return False, "report-gen pods are not scheduled yet"
    return dep_healthy(state, "shop", "report-gen", 2)


def _pn_serve(state):
    if not _pn_running(state)[0]:
        return False, "report-gen is not Running yet"
    return reach(state, "shop", "http://report-gen.shop/", 200, "report-gen")


def _pn_constraints(state):
    w3 = M.get(state, "Node", "", "worker-3")
    if not any(t["key"] == "dedicated" and t.get("value") == "batch" and t["effect"] == "NoSchedule" for t in w3["spec"].get("taints") or []):
        return False, "the dedicated=batch taint on worker-3 was removed: that node is reserved for the batch team"
    if M.labels_of(M.get(state, "Node", "", "worker-1")).get("disktype") == "ssd":
        return False, "worker-1 has hard disks: labelling it ssd sends an I/O-heavy workload to the wrong hardware"
    for p in pods_of(state, "shop", app="report-gen"):
        if p["spec"].get("nodeName") not in (None, "worker-2"):
            return False, f"report-gen pod {M.name_of(p)} runs on {p['spec']['nodeName']}, which is not the SSD node reserved for it"
    ok_, why = unchanged(state, "Deployment", "shop", "cache", "the cache Deployment")
    if not ok_:
        return ok_, why
    c = container(state, "shop", "report-gen")
    req = (c.get("resources") or {}).get("requests") or {}
    if M.parse_cpu(req.get("cpu")) < 300 or M.parse_mem(req.get("memory")) < 256 * 1024 * 1024:
        return False, "the report-gen requests were cut below what the service really uses (about 300m CPU and 256Mi): that only hides the problem"
    return ok(int(obj(state, "Deployment", "shop", "report-gen")["spec"].get("replicas", 1)) == 2, "report-gen must keep 2 replicas")


register(
    "k8s-pending-nodeselector",
    title="report-gen Pods Stay Pending",
    ticket="The report-gen Deployment (2 replicas) in shop never starts: both pods are Pending. The service needs an SSD node, and only worker-2 and worker-3 have one, but "
           "worker-3 is reserved for the batch team. Read the scheduler's reasons, fix what is wrong with the workload or the node labels, and get both pods Running on worker-2.",
    setup=_setup_pending,
    tasks=[
        ("selector", "The report-gen node selector matches the SSD node you are allowed to use",
         "kubectl describe pod report-gen-... shows 'didn't match Pod's node affinity/selector'. Compare the selector with kubectl get nodes --show-labels: worker-2 carries the label under another key.", _pn_selector),
        ("scheduled", "Both report-gen pods are scheduled (none Pending)",
         "After the selector matches, the scheduler may report Insufficient cpu: worker-2 also hosts the cache. Set requests close to real usage (about 300m CPU, 256Mi).", _pn_scheduled),
        ("running", "Both report-gen pods are Running and Ready on worker-2",
         "kubectl get pods -n shop -o wide", _pn_running),
        ("serve", "http://report-gen.shop/ answers 200",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://report-gen.shop/", _pn_serve),
    ],
    constraints=[_pn_constraints],
    limitations=["Scheduling covers resources, node selectors, node affinity, taints and tolerations and volume binding; pod affinity, spreading and preemption are not modelled."],
)


# =========================================================================== 7. PVC unbound

LEDGER_DEF = W.imgdef(8082, entrypoint=["/app/ledger"], binaries=PUBLIC + ["/app/ledger", "curl"], endpoints={"/": 200, "/healthz": 200, "/entries": 200},
                      bodies={"/entries": '{"count":0}'}, writable_paths=["/var/lib/ledger"], mem_mb=120, startup_seconds=2, log_start="ledger opened /var/lib/ledger")


def _setup_pvc(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/ledger:2.0.1", LEDGER_DEF, tags=("2.0.1",), private=False)
    W.apply_yaml(state, """
apiVersion: v1
kind: PersistentVolume
metadata: {name: ledger-archive}
spec:
  capacity: {storage: 50Gi}
  accessModes: [ReadWriteOnce]
  persistentVolumeReclaimPolicy: Retain
  storageClassName: fast-ssd
  claimRef: {kind: PersistentVolumeClaim, namespace: shop, name: ledger-old, uid: 0000-old}
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata: {name: ledger-data, namespace: shop}
spec:
  accessModes: [ReadWriteMany]
  storageClassName: fast-sdd
  resources: {requests: {storage: 20Gi}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: ledger, namespace: shop, labels: {app: ledger}}
spec:
  replicas: 1
  strategy: {type: Recreate}
  selector: {matchLabels: {app: ledger}}
  template:
    metadata: {labels: {app: ledger}}
    spec:
      containers:
      - name: ledger
        image: registry.fixitlab.local/shop/ledger:2.0.1
        ports: [{containerPort: 8082}]
        securityContext: {readOnlyRootFilesystem: true}
        volumeMounts: [{name: data, mountPath: /var/lib/ledger}]
        resources: {requests: {cpu: 100m, memory: 128Mi}, limits: {memory: 256Mi}}
      volumes:
      - name: data
        persistentVolumeClaim: {claimName: ledger-data}
""" + _svc("ledger", "shop", "ledger", 80, 8082))
    pv = M.get(state, "PersistentVolume", "", "ledger-archive")
    pv["status"] = {"phase": "Released"}


def _pv_class(state):
    pvc = obj(state, "PersistentVolumeClaim", "shop", "ledger-data")
    if pvc is None:
        return False, "the ledger-data claim does not exist (the Deployment still mounts it)"
    name = pvc["spec"].get("storageClassName")
    if name is None or name == "" or M.get(state, "StorageClass", "", name) is None:
        return False, f"the claim asks for StorageClass '{name}', which does not exist (kubectl get storageclass)"
    return True, ""


def _pv_bound(state):
    if not _pv_class(state)[0]:
        return False, "the claim still names a StorageClass that does not exist"
    pvc = obj(state, "PersistentVolumeClaim", "shop", "ledger-data")
    if (pvc.get("status") or {}).get("phase") != "Bound":
        return False, "the claim is still Pending: kubectl describe pvc ledger-data -n shop explains why the provisioner refuses it (access mode)"
    return True, ""


def _pv_running(state):
    if not _pv_bound(state)[0]:
        return False, "the claim is not Bound yet"
    return dep_healthy(state, "shop", "ledger", 1)


def _pv_serve(state):
    if not _pv_running(state)[0]:
        return False, "ledger is not Running yet"
    return reach(state, "shop", "http://ledger.shop/entries", 200, "count")


def _pv_constraints(state):
    pv = obj(state, "PersistentVolume", "", "ledger-archive")
    if pv is None or (pv.get("status") or {}).get("phase") != "Released" or (pv["spec"].get("claimRef") or {}).get("name") != "ledger-old":
        return False, "the ledger-archive volume (old data, reclaim policy Retain) was touched: it must be left alone"
    pvc = obj(state, "PersistentVolumeClaim", "shop", "ledger-data")
    if pvc and M.parse_mem(pvc["spec"]["resources"]["requests"].get("storage")) < 20 * 1024 ** 3:
        return False, "the claim was shrunk below the 20Gi the ledger needs"
    d = obj(state, "Deployment", "shop", "ledger")
    vols = [v for v in d["spec"]["template"]["spec"].get("volumes") or [] if "persistentVolumeClaim" in v]
    return ok(bool(vols), "ledger must keep its data on a PersistentVolumeClaim, not an emptyDir")


register(
    "k8s-pvc-missing-storageclass",
    title="ledger Pod Pending: Unbound PersistentVolumeClaim",
    ticket="The ledger Deployment in shop never starts: its pod is Pending with an unbound PersistentVolumeClaim. Fix the claim so ledger gets 20Gi of fast storage, "
           "and do not touch the old retained volume ledger-archive: it holds last year's data.",
    setup=_setup_pvc,
    tasks=[
        ("class", "The ledger-data claim names a StorageClass that exists",
         "kubectl describe pvc ledger-data -n shop: the class fast-sdd does not exist. A claim's spec is immutable while unbound, so delete and recreate it with the right class.", _pv_class),
        ("bound", "The claim is Bound to a volume",
         "A second problem appears once the class is right: the provisioner does not support the access mode requested. Check kubectl describe pvc and use a mode the class supports (one writer pod: ReadWriteOnce).", _pv_bound),
        ("running", "The ledger pod is Running and Ready with the claim mounted",
         "Once the claim is Bound the scheduler places the pod; kubectl get pods -n shop", _pv_running),
        ("serve", "http://ledger.shop/entries answers 200",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://ledger.shop/entries", _pv_serve),
    ],
    constraints=[_pv_constraints],
    limitations=["Dynamic provisioning is modelled per StorageClass (provisioner name plus the access modes it supports); there is no real storage backend."],
)


# =========================================================================== 12. ConfigMap / Secret mounting

SITE_DEF = W.imgdef(8085, entrypoint=["/app/site"], binaries=PUBLIC + ["/app/site", "curl"], endpoints={"/": 200, "/healthz": 200},
                    bodies={"/": "site up (tls on)"}, files_required=["/etc/site/site.conf", "/etc/site/tls/tls.crt", "/etc/site/tls/tls.key"],
                    mem_mb=60, startup_seconds=1, log_start="site: config loaded, tls certificate loaded")


def _setup_mount(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/site:1.4.0", SITE_DEF, tags=("1.4.0",), private=False)
    W.apply_yaml(state, """
apiVersion: v1
kind: ConfigMap
metadata: {name: site-config, namespace: shop}
data:
  site.cnf: |
    server_name shop.example.com;
    listen 8085;
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: site, namespace: shop, labels: {app: site}}
spec:
  replicas: 2
  selector: {matchLabels: {app: site}}
  template:
    metadata: {labels: {app: site}}
    spec:
      containers:
      - name: site
        image: registry.fixitlab.local/shop/site:1.4.0
        ports: [{containerPort: 8085}]
        volumeMounts:
        - {name: config, mountPath: /etc/site/conf.d}
        - {name: tls, mountPath: /etc/site/tls, readOnly: true}
        resources: {requests: {cpu: 50m, memory: 64Mi}, limits: {memory: 128Mi}}
      volumes:
      - name: config
        configMap:
          name: site-config
          items: [{key: site.conf, path: site.conf}]
      - name: tls
        secret: {secretName: site-tls}
""" + _svc("site", "shop", "site", 80, 8085))


def _cm_volume(state):
    d = obj(state, "Deployment", "shop", "site")
    for v in tpl_spec(state, "shop", "site").get("volumes") or []:
        if "configMap" in v:
            ref = v["configMap"]
            cm = obj(state, "ConfigMap", "shop", ref["name"])
            if cm is None:
                return False, f"ConfigMap {ref['name']} does not exist"
            for it in ref.get("items") or []:
                if it["key"] not in (cm.get("data") or {}):
                    return False, f"the volume asks for key {it['key']} but ConfigMap {ref['name']} only has {sorted(cm.get('data') or {})} (kubectl describe pod: FailedMount)"
            return True, ""
    return False, "the ConfigMap volume was removed: the configuration must still come from a ConfigMap"


def _tls_secret(state):
    for v in tpl_spec(state, "shop", "site").get("volumes") or []:
        if "secret" in v:
            sec = obj(state, "Secret", "shop", v["secret"]["secretName"])
            if sec is None:
                return False, f"Secret {v['secret']['secretName']} does not exist in shop (kubectl describe pod: FailedMount)"
            miss = [k for k in ("tls.crt", "tls.key") if k not in (sec.get("data") or {})]
            return ok(not miss, f"Secret {M.name_of(sec)} lacks the key(s) {', '.join(miss)}")
    return False, "the TLS Secret volume was removed"


def _paths(state):
    for prev in (_cm_volume, _tls_secret):
        if not prev(state)[0]:
            return False, "the volumes still have mount errors (see the tasks above)"
    d = obj(state, "Deployment", "shop", "site")
    pods = [p for p in C.pods_of_deployment(state, d) if not C.is_terminating(p)]
    if not pods:
        return False, "no site pods"
    _, _, defn = M.lookup_image(state, container(state, "shop", "site")["image"])
    files = C.mounted_files(state, pods[0], pods[0]["spec"]["containers"][0])
    for path in defn.get("files_required") or []:
        if path not in files:
            return False, f"the application opens {path}, which is not mounted there (it sees {sorted(f for f in files if not f.endswith('/'))})"
    return True, ""


def _mount_serve(state):
    if not _paths(state)[0]:
        return False, "the files are not where the application expects them yet"
    ok_, why = dep_healthy(state, "shop", "site", 2)
    if not ok_:
        return ok_, why
    return reach(state, "shop", "http://site.shop/", 200, "site up")


def _mount_constraints(state):
    vols = tpl_spec(state, "shop", "site").get("volumes") or []
    if not any("configMap" in v for v in vols) or not any("secret" in v for v in vols):
        return False, "configuration and the TLS key must stay in a ConfigMap and a Secret volume"
    for v in vols:
        if "secret" in v:
            sec = obj(state, "Secret", "shop", v["secret"]["secretName"])
            if sec is not None and sec.get("type") not in ("Opaque", "kubernetes.io/tls"):
                return False, "the TLS Secret has an unexpected type"
    return ok(int(obj(state, "Deployment", "shop", "site")["spec"].get("replicas", 1)) == 2, "site must keep 2 replicas")


register(
    "k8s-configmap-mount-error",
    title="site Stuck in ContainerCreating: ConfigMap and Secret Mount Errors",
    ticket="The site Deployment (2 replicas) in shop sits in ContainerCreating. Its pods report volume mount errors, and once those are solved the application "
           "still refuses to start because it cannot find its files. Fix the mounts so the app finds /etc/site/site.conf and its TLS files, keeping config in a ConfigMap and the key in a Secret.",
    setup=_setup_mount,
    tasks=[
        ("configmap", "The ConfigMap volume only references keys that exist",
         "kubectl describe pod site-... Events: 'configmap references non-existent config key: site.conf'. Compare with kubectl get cm site-config -n shop -o yaml.", _cm_volume),
        ("tlssecret", "The TLS Secret exists in shop with tls.crt and tls.key",
         "Events say secret \"site-tls\" not found. Create it with kubectl create secret generic site-tls -n shop --from-literal=tls.crt=... --from-literal=tls.key=... (lab values).", _tls_secret),
        ("paths", "The files are mounted where the application opens them",
         "The pod starts but logs 'open /etc/site/site.conf: no such file or directory'. The ConfigMap is mounted one directory too deep: look at mountPath.", _paths),
        ("serve", "Both site pods are Ready and http://site.shop/ answers 200",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://site.shop/", _mount_serve),
    ],
    constraints=[_mount_constraints],
)


# =========================================================================== 13. OOMKilled vs quota

THUMB_DEF = W.imgdef(8083, entrypoint=["/app/thumbs"], binaries=PUBLIC + ["/app/thumbs", "curl"], endpoints={"/": 200, "/healthz": 200, "/resize": 200},
                     bodies={"/resize": "resized"}, mem_mb=300, startup_seconds=2, log_start="thumbnailer ready")


def _setup_oom(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/thumbnailer:0.9.4", THUMB_DEF, tags=("0.9.4",), private=False)
    W.apply_yaml(state, """
apiVersion: v1
kind: ResourceQuota
metadata: {name: compute, namespace: shop}
spec:
  hard: {requests.memory: 1Gi, limits.memory: 2Gi, pods: "12"}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: thumbnailer, namespace: shop, labels: {app: thumbnailer}}
spec:
  replicas: 3
  selector: {matchLabels: {app: thumbnailer}}
  template:
    metadata: {labels: {app: thumbnailer}}
    spec:
      containers:
      - name: thumbnailer
        image: registry.fixitlab.local/shop/thumbnailer:0.9.4
        ports: [{containerPort: 8083}]
        resources: {requests: {cpu: 100m, memory: 128Mi}, limits: {memory: 128Mi}}
""" + _svc("thumbnailer", "shop", "thumbnailer", 80, 8083))
    # toolbox predates the quota and has no limits; give it one so the quota never blocks the debugging pod
    tb = M.get(state, "Deployment", "shop", "toolbox")
    tb["spec"]["template"]["spec"]["containers"][0]["resources"]["limits"] = {"memory": "64Mi"}


def _oom_limit(state):
    c = container(state, "shop", "thumbnailer")
    lim = M.parse_mem(((c.get("resources") or {}).get("limits") or {}).get("memory"))
    _, _, defn = M.lookup_image(state, c["image"])
    need = int(defn.get("mem_mb", 0)) * 1024 * 1024
    return ok(lim == 0 or lim >= need, f"the memory limit is {M.fmt_mem(lim) or 'unset'} but the service needs about {defn.get('mem_mb')}Mi: the kernel kills it (OOMKilled, exit 137)")


def _oom_quota(state):
    if not _oom_limit(state)[0]:
        return False, "the limit is still below the working set"
    d = obj(state, "Deployment", "shop", "thumbnailer")
    pods = [p for p in C.pods_of_deployment(state, d) if not C.is_terminating(p)]
    if len(pods) != 3:
        for rs in M.listing(state, "ReplicaSet", "shop"):
            err = (rs.get("status") or {}).get("_failedCreate")
            if err:
                return False, f"the ReplicaSet cannot create pods: {err[:170]}"
        return False, f"only {len(pods)} of 3 pods exist"
    q = obj(state, "ResourceQuota", "shop", "compute")
    used, hard = (q.get("status") or {}).get("used") or {}, q["spec"]["hard"]
    for k in ("requests.memory", "limits.memory"):
        if M.parse_mem(used.get(k)) > M.parse_mem(hard[k]):
            return False, f"namespace quota {k} is over its hard limit"
    return True, ""


def _oom_running(state):
    if not _oom_quota(state)[0]:
        return False, "the pods are not all created within quota yet"
    ok_, why = dep_healthy(state, "shop", "thumbnailer", 3)
    if not ok_:
        return ok_, why
    return ok(sum(D.pod_restarts(p) for p in pods_of(state, "shop", app="thumbnailer") if not C.is_terminating(p)) == 0, "pods are still restarting")


def _oom_serve(state):
    if not _oom_running(state)[0]:
        return False, "thumbnailer is not stable yet"
    return reach(state, "shop", "http://thumbnailer.shop/resize", 200, "resized")


def _oom_constraints(state):
    q = obj(state, "ResourceQuota", "shop", "compute")
    if q is None or q["spec"]["hard"] != {"requests.memory": "1Gi", "limits.memory": "2Gi", "pods": "12"}:
        return False, "the namespace ResourceQuota was changed: the fix belongs in the workload, not in the quota"
    c = container(state, "shop", "thumbnailer")
    res = c.get("resources") or {}
    if not (res.get("limits") or {}).get("memory"):
        return False, "the memory limit was removed: set a sensible limit instead"
    if M.parse_mem((res.get("requests") or {}).get("memory")) < 64 * 1024 * 1024:
        return False, "the memory request was cut to nothing"
    return ok(int(obj(state, "Deployment", "shop", "thumbnailer")["spec"].get("replicas", 1)) == 3, "thumbnailer must keep 3 replicas")


register(
    "k8s-pod-oomkilled-limit",
    title="thumbnailer Keeps Getting OOMKilled",
    ticket="The thumbnailer Deployment (3 replicas) in shop restarts constantly: its pods end with exit code 137. The service needs about 300Mi at runtime. "
           "Raise the limit properly, but the namespace has a ResourceQuota (requests.memory 1Gi, limits.memory 2Gi), so the new values must fit for all 3 replicas.",
    setup=_setup_oom,
    tasks=[
        ("limit", "The memory limit is above what the service needs",
         "kubectl describe pod thumbnailer-...: Last State Terminated, Reason OOMKilled, Exit Code 137, with a 128Mi limit. Raise limits.memory (kubectl set resources).", _oom_limit),
        ("quota", "All 3 pods can be created inside the namespace quota",
         "A limit that is too generous fails differently: kubectl describe rs shows 'exceeded quota: compute'. kubectl describe quota compute -n shop shows what is left.", _oom_quota),
        ("running", "All 3 thumbnailer pods are Ready with no restarts",
         "kubectl get pods -n shop: RESTARTS stays 0 on the new pods.", _oom_running),
        ("serve", "http://thumbnailer.shop/resize answers 200",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://thumbnailer.shop/resize", _oom_serve),
    ],
    constraints=[_oom_constraints],
    limitations=["Memory use is a fixed working set per image; the kernel OOM killer is modelled as 'limit below working set'."],
)
