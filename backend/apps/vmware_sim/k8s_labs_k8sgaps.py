"""Labs for admission policies and webhooks, the VerticalPodAutoscaler, `kubectl debug` and `cp`, Helm charts of your own,
and a Node.js application that is really run."""
from __future__ import annotations

import copy
from urllib.parse import quote

from . import k8s_api as A
from . import k8s_build
from . import k8s_helm as H
from . import k8s_kubectl as K
from . import k8s_model as M
from . import k8s_net as N
from . import k8s_world as W
from .k8s_labs import audit_has, dep_healthy, obj, ok, register, shop_world, toolbox_pod, unchanged

NS = "shop"


def _sh(state: dict, line: str) -> None:
    text, rc = K.run_line(state, line)
    if rc != 0:
        raise RuntimeError(f"lab setup command failed: {line}: {text}")


def _files(state: dict, files: dict) -> None:
    state.setdefault("files", {}).update({f"/home/lab/{path}": text for path, text in files.items()})


def _deployment(name: str, image: str, *, replicas: int = 2, port: int = 80, labels: str = "", extra: str = "",
                ns: str = NS) -> str:
    return (f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: {name}\n  namespace: {ns}\n"
            f"  labels: {{app: {name}{labels}}}\nspec:\n  replicas: {replicas}\n  selector:\n    matchLabels: {{app: {name}}}\n"
            f"  template:\n    metadata:\n      labels: {{app: {name}{labels}}}\n    spec:\n      containers:\n"
            f"      - name: {name}\n        image: {image}\n        ports:\n        - containerPort: {port}\n{extra}")


def _service(name: str, port: int, target: int, ns: str = NS) -> str:
    return (f"apiVersion: v1\nkind: Service\nmetadata:\n  name: {name}\n  namespace: {ns}\nspec:\n  selector: {{app: {name}}}\n"
            f"  ports:\n  - port: {port}\n    targetPort: {target}\n")


def _get(state: dict, url: str, ns: str = NS) -> dict:
    pod = toolbox_pod(state, ns)
    if pod is None:
        return {"ok": False, "status": None, "body": "", "error": "the toolbox pod is not running"}
    return N.http_request(state, pod, url)


def _says(state: dict, url: str, text: str, status: int = 200) -> tuple[bool, str]:
    res = _get(state, url)
    if not res["ok"]:
        return False, f"{url}: {res['error']}"
    return ok(res["status"] == status and text in res["body"], f"{url} answered HTTP {res['status']}: {res['body'].strip()[:200]!r}")


def _refusal(state: dict, ns: str, manifest: dict) -> str:
    """What the API server answers to this object, tried on a throw-away copy of the cluster ("" when it is accepted)."""
    other = copy.deepcopy(state)
    try:
        A.create(other, manifest, ns)
    except M.K8sError as exc:
        return str(exc)
    return ""


def _probe_deployment(image: str, replicas: int = 1) -> dict:
    labels = {"app": "admission-probe"}
    return {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": "admission-probe"},
            "spec": {"replicas": replicas, "selector": {"matchLabels": labels},
                     "template": {"metadata": {"labels": labels}, "spec": {"containers": [{"name": "c", "image": image}]}}}}


# =========================================================================== 1. Write a ValidatingAdmissionPolicy (K11)

def _setup_policy(state: dict) -> None:
    shop_world(state, NS)
    W.ensure_namespace(state, "staging")
    state["objs"]["Namespace"]["/shop"]["metadata"].setdefault("labels", {})["env"] = "prod"
    _files(state, {"policy/README.md": "Write your ValidatingAdmissionPolicy and its binding in this folder.\n"
                                       "They must apply to namespaces labelled env=prod.\n",
                   "web.yaml": _deployment("web", "nginx:1.27")})
    _sh(state, "kubectl apply -f web.yaml")


def _a_latest(state):
    said = _refusal(state, NS, _probe_deployment("nginx:latest"))
    return ok("ValidatingAdmissionPolicy" in said, "a Deployment with image nginx:latest is still accepted in shop")


def _a_replicas(state):
    said = _refusal(state, NS, _probe_deployment("nginx:1.27", 6))
    return ok("ValidatingAdmissionPolicy" in said, "a Deployment with 6 replicas is still accepted in shop")


def _a_allows(state):
    for ns, image, replicas, what in ((NS, "nginx:1.27", 5, "a compliant Deployment in shop"),
                                      ("staging", "nginx:latest", 8, "anything in staging, which is not env=prod")):
        said = _refusal(state, ns, _probe_deployment(image, replicas))
        if said:
            return False, f"the policy refuses {what}: {said}"
    return ok(M.listing(state, "ValidatingAdmissionPolicy"), "there is no policy yet")


register(
    "k8s-admission-policy",
    title="Write an Admission Policy: No :latest and No More Than Five Replicas in Production",
    ticket="Two incidents came from Deployments in production namespaces (labelled env=prod, today only shop): one ran an image "
           "tagged :latest, one asked for 40 replicas. Write a ValidatingAdmissionPolicy and its binding so the API server "
           "refuses both, without affecting other namespaces.",
    setup=_setup_policy,
    tasks=[
        ("latest", "An image tagged :latest is refused in production",
         "apiVersion admissionregistration.k8s.io/v1; matchConstraints on apps/v1 deployments, CREATE and UPDATE. Expression: "
         "object.spec.template.spec.containers.all(c, !c.image.endsWith(':latest')); the binding needs validationActions: [Deny].",
         _a_latest),
        ("replicas", "More than five replicas is refused in production", "object.spec.replicas <= 5", _a_replicas),
        ("scoped", "Compliant Deployments and other namespaces are unaffected",
         "Bind with matchResources.namespaceSelector matchLabels env: prod.", _a_allows),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", NS, "web", "the web deployment")],
    limitations=["A subset of CEL is evaluated, and only the Deny action is enforced."],
)


# =========================================================================== 2. A validating webhook that is down (K11)

_HOOK_IMAGE = "policy.local/owner-webhook:1.0"

_HOOK_CONFIG = """apiVersion: admissionregistration.k8s.io/v1
kind: ValidatingWebhookConfiguration
metadata:
  name: require-owner
webhooks:
- name: require-owner.policy.example.com
  admissionReviewVersions: ["v1"]
  sideEffects: None
  failurePolicy: Fail
  clientConfig:
    service: {name: owner-webhook, namespace: policy-system, path: /validate, port: 443}
  rules:
  - apiGroups: [""]
    apiVersions: ["v1"]
    operations: ["CREATE"]
    resources: ["pods"]
"""


def _setup_webhook(state: dict) -> None:
    W.add_image(state, _HOOK_IMAGE, W.imgdef(8443, entrypoint=["/webhook"], binaries=["/webhook"], endpoints={"/healthz": 200},
                                             log_start="listening on :8443", mem_mb=30,
                                             admission_rule=["has(object.metadata.labels.owner)", "every pod must carry an owner label"]))
    W.ensure_namespace(state, NS)
    W.ensure_namespace(state, "policy-system")
    _files(state, {"platform/webhook.yaml": _deployment("owner-webhook", _HOOK_IMAGE, replicas=1, port=8443, labels=", owner: platform",
                                                        ns="policy-system") + "---\n" + _service("owner-webhook", 443, 8443, "policy-system"),
                   "platform/webhook-config.yaml": _HOOK_CONFIG,
                   "web.yaml": _deployment("web", "nginx:1.27", replicas=3, labels=", owner: shop") + "---\n" + _service("web", 80, 80)})
    for path in ("platform/webhook.yaml", "web.yaml", "platform/webhook-config.yaml"):
        _sh(state, f"kubectl apply -f {path}")
    # the node maintenance that took every pod with it: none of them can be created again
    for key, pod in list(state["objs"]["Pod"].items()):
        if M.ns_of(pod) in (NS, "policy-system"):
            state["objs"]["Pod"].pop(key)


def _w_diag(state):
    return ok(audit_has(state, ("describe",), "ReplicaSet") or audit_has(state, ("describe",), "ValidatingWebhookConfiguration"),
              "find the error: kubectl -n shop describe replicaset (or describe the webhook configuration)")


def _w_hook(state):
    good, why = dep_healthy(state, "policy-system", "owner-webhook", 1)
    return (good, why)


def _w_web(state):
    return dep_healthy(state, NS, "web", 3)


def _w_enforced(state):
    if not _w_hook(state)[0]:
        return False, "the webhook is not running"
    bare = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "no-owner"},
            "spec": {"containers": [{"name": "c", "image": "nginx:1.27"}]}}
    for ns in (NS, "default"):
        if "owner label" not in _refusal(state, ns, bare):
            return False, f"a pod without an owner label is accepted in {ns}: the rule is no longer enforced"
    return True, ""


def _w_policy(state):
    hooks = [h for c in M.listing(state, "ValidatingWebhookConfiguration") for h in c.get("webhooks") or []]
    return ok(hooks and all((h.get("failurePolicy") or "Fail") == "Fail" for h in hooks),
              "the webhook was removed or set to failurePolicy Ignore: unchecked pods could now be created whenever it is down")


register(
    "k8s-admission-webhook-outage",
    title="No Pod Can Start: The Validating Webhook Is Blocking Itself",
    ticket="After last night's node maintenance, shop's web Deployment has 0 pods, and nothing new starts anywhere. A validating "
           "webhook checks that every pod has an owner label. Get web back and keep the rule enforced: the security team does "
           "not allow failurePolicy Ignore or removing the webhook.",
    setup=_setup_webhook,
    tasks=[
        ("diagnose", "Find why pods are not created", "kubectl -n shop get rs, then kubectl -n shop describe replicaset <name>", _w_diag),
        ("webhook", "The webhook's own pod is running",
         "The webhook reviews the pods of its own namespace too. Exclude policy-system with a namespaceSelector on "
         "kubernetes.io/metadata.name (operator NotIn).", _w_hook),
        ("web", "web has its 3 replicas again", "The ReplicaSet retries on its own once the webhook answers.", _w_web),
        ("enforced", "A pod without an owner label is still refused", "Keep the rules and failurePolicy: Fail.", _w_enforced),
    ],
    constraints=[_w_policy, lambda s: unchanged(s, "Deployment", NS, "web", "the web deployment"),
                 lambda s: unchanged(s, "Deployment", "policy-system", "owner-webhook", "the webhook deployment")],
)


# =========================================================================== 3. VerticalPodAutoscaler (K15)

_API_IMAGE = "registry.example.com/shop/api:2.1"


def _setup_vpa(state: dict) -> None:
    W.add_image(state, _API_IMAGE, W.imgdef(8080, entrypoint=["/api"], binaries=["/api"], endpoints={"/": 200, "/healthz": 200},
                                            mem_mb=300, log_start="loading product catalogue"))
    shop_world(state, NS)
    W.add_metrics_server(state)
    resources = ("        resources:\n          requests: {cpu: 800m, memory: 128Mi}\n          limits: {memory: 128Mi}\n")
    _files(state, {"api.yaml": _deployment("api", _API_IMAGE, replicas=3, port=8080, extra=resources) + "---\n" + _service("api", 80, 8080)})
    W.set_load(state, NS, "Deployment", "api", 300, 900)
    _sh(state, "kubectl apply -f api.yaml")


def _vpa(state):
    for v in M.listing(state, "VerticalPodAutoscaler", NS):
        ref = (v.get("spec") or {}).get("targetRef") or {}
        if ref.get("kind") == "Deployment" and ref.get("name") == "api":
            return v
    return None


def _v_exists(state):
    v = _vpa(state)
    if v is None:
        return False, "there is no VerticalPodAutoscaler targeting deployment/api"
    policies = ((v["spec"].get("resourcePolicy") or {}).get("containerPolicies")) or []
    caps = [p.get("maxAllowed", {}).get("memory") for p in policies if p.get("containerName") in ("api", "*")]
    return ok(caps and caps[0] and M.parse_mem(caps[0]) <= M.parse_mem("1Gi"),
              "cap what it may ask for: resourcePolicy.containerPolicies with maxAllowed memory of 1Gi or less")


def _v_read(state):
    return ok(audit_has(state, ("describe", "get"), "VerticalPodAutoscaler"), "read the recommendation: kubectl -n shop describe vpa")


def _v_healthy(state):
    good, why = dep_healthy(state, NS, "api", 3)
    if not good:
        return good, why
    if _vpa(state) is None:
        return False, "the pods must be sized by a VerticalPodAutoscaler"
    for p in state["objs"]["Pod"].values():
        if M.ns_of(p) == NS and M.labels_of(p).get("app") == "api":
            got = p["spec"]["containers"][0]["resources"]["requests"]
            if M.parse_cpu(got.get("cpu")) > 200 or M.parse_mem(got.get("memory")) < M.parse_mem("300Mi"):
                return False, f"a pod still requests cpu {got.get('cpu')} and memory {got.get('memory')}: the recommendation was not applied"
    return True, ""


register(
    "k8s-vpa-rightsizing",
    title="api Is OOMKilled and Reserves Far Too Much CPU: Size It with a VPA",
    ticket="shop's api pods are killed for memory, and each reserves 800m of CPU it does not use. The team wants requests to "
           "follow real usage: create a VerticalPodAutoscaler for deployment/api with a memory ceiling of 1Gi, and let it apply "
           "its recommendation. Do not set the numbers by hand in the Deployment.",
    setup=_setup_vpa,
    tasks=[
        ("vpa", "A VPA with a ceiling targets deployment/api",
         "apiVersion autoscaling.k8s.io/v1, kind VerticalPodAutoscaler, targetRef the Deployment, resourcePolicy.containerPolicies "
         "[{containerName: api, maxAllowed: {memory: 1Gi}}].", _v_exists),
        ("read", "Read what it recommends", "kubectl -n shop describe vpa api (updateMode Off only recommends).", _v_read),
        ("healthy", "Three healthy pods with the recommended requests",
         "updatePolicy.updateMode Auto: the updater evicts the pods and admission sets the new requests.", _v_healthy),
    ],
    constraints=[lambda s: unchanged(s, "Deployment", NS, "api", "the api deployment")],
    limitations=["The recommender uses the workload's declared usage plus 15%, not a usage history."],
)


# =========================================================================== 4. kubectl debug and cp (K16)

_LEDGER_IMAGE = "registry.example.com/shop/ledger:3.2"
_LEDGER_CONF = "listen = 9090\ncurrency = EUR\nbatch_window = 30s\n"


def _setup_debug(state: dict) -> None:
    W.add_image(state, _LEDGER_IMAGE, W.imgdef(9090, entrypoint=["/ledger"], binaries=["/ledger"], endpoints={"/": 200, "/healthz": 200},
                                               distroless=True, fs={"/app/ledger.conf": _LEDGER_CONF}, mem_mb=40,
                                               log_start="ledger started"))
    shop_world(state, NS)
    manifest = (_deployment("ledger", _LEDGER_IMAGE, replicas=1, port=8080).replace("kind: Deployment", "kind: StatefulSet")
                .replace("spec:\n  replicas", "spec:\n  serviceName: ledger\n  replicas") + "---\n" + _service("ledger", 80, 8080))
    _files(state, {"ledger.yaml": manifest})
    _sh(state, "kubectl apply -f ledger.yaml")


def _l_debug(state):
    pod = obj(state, "Pod", NS, "ledger-0")
    attached = [c for c in (pod or {}).get("spec", {}).get("ephemeralContainers") or [] if c.get("targetContainerName") == "ledger"]
    return ok(attached and audit_has(state, ("debug-netstat", "debug-files", "debug-ps"), "Pod", "ledger-0"),
              "attach a debug container that targets ledger and look around: kubectl debug -it ledger-0 --image=busybox --target=ledger -- netstat -tln")


def _l_reach(state):
    return _says(state, "http://ledger/healthz", "")


def _l_collected(state):
    got = [t for p, t in (state.get("files") or {}).items() if p.endswith("ledger.conf")]
    return ok(_LEDGER_CONF in got, "copy /app/ledger.conf from the running pod to your files (kubectl cp)")


def _l_workload(state):
    workload = obj(state, "StatefulSet", NS, "ledger")
    spec = (workload or {}).get("spec") or {}
    containers = ((spec.get("template") or {}).get("spec") or {}).get("containers") or [{}]
    return ok(containers[0].get("image") == _LEDGER_IMAGE and spec.get("replicas") == 1, "the ledger workload was changed")


register(
    "k8s-debug-distroless",
    title="Debug a Distroless Pod: No Shell, No tar, Wrong Port",
    ticket="Nothing answers on Service ledger in shop, although the pod is Running. The image is distroless: kubectl exec has no "
           "shell to run. Find the port the process really listens on, fix the Service, and attach a copy of its "
           "/app/ledger.conf (save it as ledger.conf in your files). The vendor's workload must not be changed.",
    setup=_setup_debug,
    tasks=[
        ("debug", "Look inside the pod with an ephemeral container",
         "kubectl -n shop debug -it ledger-0 --image=busybox --target=ledger -c dbg -- netstat -tln", _l_debug),
        ("service", "Service ledger reaches the pod", "Set targetPort to the port netstat shows (edit ledger.yaml or kubectl patch).", _l_reach),
        ("collect", "ledger.conf is in your files",
         "kubectl cp fails on the distroless container (no tar). The debug container has it: copy from ledger-0:/proc/1/root/app/ledger.conf with -c dbg.",
         _l_collected),
    ],
    constraints=[_l_workload],
)


# =========================================================================== 5. A chart of your own (K17)

def _setup_own_chart(state: dict) -> None:
    shop_world(state, NS)
    _files(state, {"README.md": "Package the status page as your own Helm chart in ./status-page and release it as 'status' in shop.\n"})


def _o_chart(state):
    files = state.get("files") or {}
    return ok("/home/lab/status-page/Chart.yaml" in files and "/home/lab/status-page/templates/deployment.yaml" in files,
              "there is no chart in ./status-page (helm create status-page)")


def _o_lint(state):
    return ok(audit_has(state, ("helm-lint",), "Chart"), "check it before releasing: helm lint ./status-page")


def _o_release(state):
    revs = H.revisions(state, "status", NS)
    if not revs or revs[-1]["status"] != "deployed":
        return False, "there is no deployed release named status in shop"
    chart = revs[-1]["chart"]
    if chart["name"] != "status-page" or not chart["ref"].startswith("local:"):
        return False, "the release must come from your status-page chart"
    if chart.get("values", {}).get("replicaCount") != 3:
        return False, "replicaCount: 3 belongs in the chart's values.yaml, so that every install gets it"
    return dep_healthy(state, NS, "status", 3)


def _o_reach(state):
    return _says(state, "http://status", "nginx")


register(
    "k8s-helm-own-chart",
    title="Package an App as Your Own Helm Chart",
    ticket="The status page (nginx) is deployed by hand and drifts. Make a chart named status-page, set it to 3 replicas in its "
           "values, lint it and release it as 'status' in namespace shop, serving on port 80.",
    setup=_setup_own_chart,
    tasks=[
        ("chart", "A chart exists in ./status-page", "helm create status-page writes Chart.yaml, values.yaml and templates.", _o_chart),
        ("lint", "The chart passes helm lint", "helm lint ./status-page", _o_lint),
        ("release", "Release 'status' runs 3 replicas from the chart's values",
         "Edit replicaCount in status-page/values.yaml, then helm install status ./status-page -n shop", _o_release),
        ("reach", "The Service answers", "kubectl -n shop exec deploy/toolbox -- curl -s http://status", _o_reach),
    ],
    limitations=["`helm create` writes a shorter starter chart than Helm's own."],
)


# =========================================================================== 6. Hooks and dependencies (K17)

_ORDERS_CHART = """apiVersion: v2
name: orders
version: 1.2.0
appVersion: "4.0"
description: The orders API, its cache and its schema migration
dependencies:
  - name: cache
    version: 0.3.1
    repository: https://charts.fixitlab.local
"""

_ORDERS_VALUES = """replicaCount: 2
database:
  host: orders-database
cache:
  replicaCount: 1
"""

_ORDERS_HELPERS = """{{- define "orders.labels" -}}
app: {{ .Release.Name }}-api
{{- end }}
"""

_ORDERS_DEPLOYMENT = """apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ .Release.Name }}-api
spec:
  replicas: {{ .Values.replicaCount }}
  selector:
    matchLabels:
      {{- include "orders.labels" . | nindent 6 }}
  template:
    metadata:
      labels:
        {{- include "orders.labels" . | nindent 8 }}
    spec:
      containers:
      - name: api
        image: nginx:1.27
        env:
        - name: DB_HOST
          value: {{ .Values.database.host | quote }}
---
apiVersion: v1
kind: Service
metadata:
  name: {{ .Release.Name }}-api
spec:
  selector:
    {{- include "orders.labels" . | nindent 4 }}
  ports:
  - port: 80
"""

_ORDERS_MIGRATE = """apiVersion: batch/v1
kind: Job
metadata:
  name: {{ .Release.Name }}-migrate
  annotations:
    "helm.sh/hook": pre-install,pre-upgrade
    "helm.sh/hook-weight": "0"
spec:
  backoffLimit: 0
  template:
    spec:
      restartPolicy: Never
      containers:
      - name: migrate
        image: busybox:1.36
        command: ["sh", "-c", "echo migrating schema on {{ .Values.database.host }} && nslookup {{ .Values.database.host }} && echo done"]
"""


def _setup_hooks(state: dict) -> None:
    shop_world(state, NS)
    _files(state, {"orders/Chart.yaml": _ORDERS_CHART, "orders/values.yaml": _ORDERS_VALUES,
                   "orders/templates/_helpers.tpl": _ORDERS_HELPERS, "orders/templates/app.yaml": _ORDERS_DEPLOYMENT,
                   "orders/templates/migrate-job.yaml": _ORDERS_MIGRATE,
                   "database.yaml": _deployment("orders-db", "redis:7.2.4", replicas=1, port=6379) + "---\n" + _service("orders-db", 6379, 6379)})
    _sh(state, "kubectl apply -f database.yaml")


def _h_dependency(state):
    return ok("/home/lab/orders/charts/cache/Chart.yaml" in (state.get("files") or {}),
              "the cache dependency has not been fetched into orders/charts (helm dependency update ./orders)")


def _h_read(state):
    return ok(audit_has(state, ("logs",), "Pod", "orders-migrate-"), "read why the hook failed: kubectl -n shop logs job/orders-migrate")


def _h_migrated(state):
    job = obj(state, "Job", NS, "orders-migrate")
    return ok(job and int((job.get("status") or {}).get("succeeded", 0)) >= 1, "the migration hook has not succeeded")


def _h_released(state):
    revs = H.revisions(state, "orders", NS)
    if not revs or revs[-1]["status"] != "deployed" or revs[-1]["chart"]["name"] != "orders":
        return False, "release orders is not deployed"
    for name, replicas in (("orders-api", 2), ("orders", 1)):
        good, why = dep_healthy(state, NS, name, replicas)
        if not good:
            return good, why
    return True, ""


def _h_hook_kept(state):
    text = (state.get("files") or {}).get("/home/lab/orders/templates/migrate-job.yaml", "")
    return ok('"helm.sh/hook": pre-install,pre-upgrade' in text, "the migration must stay a pre-install and pre-upgrade hook")


register(
    "k8s-helm-chart-hooks",
    title="Chart With a Dependency and a Failing Migration Hook",
    ticket="The orders chart (./orders) has to be released in shop. It depends on the cache chart from the lab repository "
           "(https://charts.fixitlab.local) and runs a schema migration as a pre-install hook. The database already runs as "
           "Service orders-db.",
    setup=_setup_hooks,
    tasks=[
        ("dependency", "The cache dependency is in the chart",
         "helm repo add fixitlab https://charts.fixitlab.local && helm dependency update ./orders", _h_dependency),
        ("diagnose", "Read why the migration hook fails", "helm install orders ./orders -n shop, then kubectl -n shop logs job/orders-migrate", _h_read),
        ("migrated", "The migration hook succeeds", "database.host in orders/values.yaml must name the database Service.", _h_migrated),
        ("released", "The release is deployed with the API and the cache running", "helm install orders ./orders -n shop; helm list -n shop", _h_released),
    ],
    constraints=[_h_hook_kept, lambda s: unchanged(s, "Deployment", NS, "orders-db", "the database")],
)


# =========================================================================== 7. A Node.js service that is really run (K21)

_NODE_SERVER = """const http = require("http");

// PRICES is "name=price;name=price"
const PRICES = Object.fromEntries((process.env.PRICES || "").split(";").filter(Boolean).map((p) => p.split("=")));

const server = http.createServer((req, res) => {
  const url = new URL(req.url, "http://app");
  if (url.pathname === "/healthz") return res.end("ok");
  if (url.pathname !== "/total") {
    res.statusCode = 404;
    return res.end("not found");
  }
  let total = 0;
  for (const item of String(url.searchParams.get("items") || "").split(",").filter(Boolean)) {
    const [name, quantity] = item.split(":");
    if (!(name in PRICES)) {
      res.statusCode = 404;
      return res.end(`unknown item: ${name}`);
    }
    total += Number(PRICES[name]) * Number(quantity || 1);
  }
  console.log(`total ${total} for ${url.searchParams.get("items")}`);
  res.end(`total: ${total}`);
});

server.listen(3000, "0.0.0.0", () => console.log("checkout listening on :3000"));
"""

_NODE_BROKEN = (_NODE_SERVER.replace('total += Number(PRICES[name]) * Number(quantity || 1);', 'total += Number(PRICES[name]);')
                .replace('server.listen(3000, "0.0.0.0"', 'server.listen(3000, "127.0.0.1"'))

_NODE_DOCKERFILE = """FROM node:22-alpine
WORKDIR /app
COPY server.js .
EXPOSE 3000
CMD ["node", "server.js"]
"""


def _setup_node(state: dict) -> None:
    shop_world(state, NS)
    state["_docker"] = k8s_build.new_docker(str(state.get("seed", "node")))
    state["registry"][k8s_build.REGISTRY] = {"private": False, "repos": {}}
    extra = ("        env:\n        - name: PRICES\n          valueFrom: {configMapKeyRef: {name: prices, key: PRICES}}\n"
             "        readinessProbe:\n          httpGet: {path: /healthz, port: 3000}\n")
    _files(state, {"checkout/server.js": _NODE_BROKEN, "checkout/Dockerfile": _NODE_DOCKERFILE,
                   "k8s/prices.yaml": f"apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: prices\n  namespace: {NS}\n"
                                      "data:\n  PRICES: \"apple=3;pear=5;melon=9\"\n",
                   "k8s/checkout.yaml": _deployment("checkout", f"{k8s_build.REGISTRY}/checkout:v1", port=3000, extra=extra)
                                        + "---\n" + _service("checkout", 80, 3000)})
    for line in (f"docker build -t {k8s_build.REGISTRY}/checkout:v1 checkout && docker push {k8s_build.REGISTRY}/checkout:v1",
                 "kubectl apply -f k8s/prices.yaml", "kubectl apply -f k8s/checkout.yaml"):
        _sh(state, line)


def _n_reach(state):
    return _says(state, "http://checkout/healthz", "ok")


def _n_totals(state):
    good, why = _says(state, f"http://checkout/total?items={quote('apple:2,pear:1')}", "total: 11")
    if not good:
        return good, why
    other = copy.deepcopy(state)
    M.get(other, "ConfigMap", NS, "prices")["data"]["PRICES"] = "kiwi=7;fig=4"
    good, why = _says(other, f"http://checkout/total?items={quote('kiwi:3,fig:2')}", "total: 29")
    if not good:
        return good, why
    return _says(state, "http://checkout/total?items=mango:1", "unknown item", 404)


register(
    "k8s-node-checkout",
    title="Node.js Checkout: Unreachable, Then Wrong Totals",
    ticket="checkout (checkout/server.js, Node.js) is Running but not Ready, and finance says that when it did answer, an order "
           "for two of something was charged for one. Fix the program, build and push a new tag, and roll it out in shop.",
    setup=_setup_node,
    tasks=[
        ("diagnose", "Read the application's log", "kubectl -n shop logs deploy/checkout",
         lambda s: ok(audit_has(s, ("logs",), "Pod", "checkout-"), "read the log: kubectl -n shop logs deploy/checkout")),
        ("reach", "The Service reaches the application", "A server bound to 127.0.0.1 is only reachable from inside its container.", _n_reach),
        ("totals", "Totals follow quantities and prices; unknown items are refused",
         "Multiply by the quantity. Then docker build -t registry.local:5000/checkout:v2 checkout, push and kubectl set image.", _n_totals),
    ],
    constraints=[lambda s: unchanged(s, "ConfigMap", NS, "prices", "the price list")],
    limitations=["Your JavaScript is really run by Node in a sandbox with the http, url, querystring and fs modules; there is no npm registry."],
)
