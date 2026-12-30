"""Kubernetes practice labs composed from independent cluster faults, one namespace per fault (see practice_ctr_combo)."""

from __future__ import annotations

import json

import yaml

from . import k8s_ctl as C
from . import k8s_model as M
from . import k8s_net as N
from . import k8s_world as W
from .k8s_labs import dep_healthy, obj, ok, reach, register
from .practice_ctr_combo import Fault, constraints_of, tasks_of, ticket_of, title_of
from .practice_kubernetes_plan import PLAN

REG = "registry.fixitlab.local"


def _image(state, name, **over):
    d = W.imgdef(8080, entrypoint=["/app/server"], binaries=W.PUBLIC_BINARIES + ["/app/server", "curl"],
                 endpoints={"/": 200, "/healthz": 200, "/ready": 200}, bodies={"/": name, "/healthz": "ok", "/ready": "ready"},
                 mem_mb=100, startup_seconds=2, log_start=f"{name} listening on :8080")
    d.update(over)
    W.add_image(state, f"{REG}/app/{name}:1.1", d, tags=("1.1", "1.0"), private=False)
    return f"{REG}/app/{name}:1.1"


def _apply(state, *docs, ns="default"):
    W.apply_yaml(state, "---\n".join(yaml.safe_dump(d, sort_keys=False) for d in docs), ns)


def _meta(name, ns, **extra):
    return {"name": name, "namespace": ns, **extra}


def _deployment(ns, name, image, replicas=2, container=None, pod=None, spec=None):
    c = {"name": "app", "image": image, "ports": [{"name": "http", "containerPort": 8080}],
         "resources": {"requests": {"cpu": "50m", "memory": "64Mi"}, "limits": {"memory": "256Mi"}}}
    c.update(container or {})
    return {"apiVersion": "apps/v1", "kind": "Deployment", "metadata": _meta(name, ns, labels={"app": name}),
            "spec": {"replicas": replicas, "selector": {"matchLabels": {"app": name}},
                     "template": {"metadata": {"labels": {"app": name}}, "spec": {"containers": [c], **(pod or {})}}, **(spec or {})}}


def _service(ns, name, selector=None, target=8080):
    return {"apiVersion": "v1", "kind": "Service", "metadata": _meta(name, ns, labels={"app": name}),
            "spec": {"selector": {"app": selector or name}, "ports": [{"name": "http", "port": 8080, "targetPort": target}]}}


def _ns(state, ns, toolbox=False):
    W.ensure_namespace(state, ns)
    if toolbox:
        W.add_toolbox(state, ns)


def _tpl(state, ns, name):
    d = obj(state, "Deployment", ns, name)
    return d["spec"]["template"]["spec"] if d else None


def _healthy(state, ns, name, replicas=2):
    return dep_healthy(state, ns, name, replicas)


def _jp(kind, name, ns, ops):
    return f"kubectl patch {kind} {name} -n {ns} --type=json -p='{json.dumps(ops)}'"


def _mp(kind, name, ns, patch):
    return f"kubectl patch {kind} {name} -n {ns} --type=merge -p '{json.dumps(patch)}'"


def _heredoc(*docs):
    return "kubectl apply -f - <<EOF\n" + "---\n".join(yaml.safe_dump(d, sort_keys=False) for d in docs) + "EOF"


C0 = "/spec/template/spec/containers/0"
FAULTS: list[Fault] = []


def fault(key, title, topics, **kw):
    FAULTS.append(Fault(key=key, title=title, topics=tuple(topics.split()), **kw))


# 1 ── scaled to zero
def _s_zero(s):
    _ns(s, "billing")
    _apply(s, _deployment("billing", "invoicer", _image(s, "invoicer"), replicas=0))


fault("zero", "invoicer scaled to zero", "learn-pods build-deployments integration-autoscaling",
      setup=_s_zero, check=lambda s: _healthy(s, "billing", "invoicer"),
      task="Deployment invoicer in namespace billing runs 2 ready replicas",
      hint="kubectl scale deployment invoicer -n billing --replicas=2",
      symptom="No invoices have been produced today: namespace `billing` has no invoicer pods. It should run 2 replicas.",
      look="kubectl get deploy,pods -n billing", cause="The invoicer Deployment was scaled to 0 and never scaled back.",
      fix=("kubectl scale deployment invoicer -n billing --replicas=2",),
      objective="Restore the replica count of a Deployment", learn="Desired state and replicas")


# 2 ── image tag that does not exist
def _s_tag(s):
    _ns(s, "catalog")
    img = _image(s, "catalog")
    _apply(s, _deployment("catalog", "products", img.replace(":1.1", ":1.9")))


fault("imagetag", "products cannot pull its image", "learn-pods build-deployments troubleshoot-ingress",
      setup=_s_tag, check=lambda s: _healthy(s, "catalog", "products"),
      task="Deployment products in namespace catalog runs 2 ready replicas from an image tag that exists",
      hint=f"The released tag is 1.1: kubectl set image deployment/products app={REG}/app/catalog:1.1 -n catalog",
      symptom="Pods of `products` in namespace `catalog` are stuck in ImagePullBackOff. The released version is 1.1.",
      look="kubectl describe pod -n catalog (Events section)", cause="The Deployment names tag 1.9, which was never pushed.",
      fix=(f"kubectl set image deployment/products app={REG}/app/catalog:1.1 -n catalog",),
      objective="Diagnose an image pull failure", learn="ImagePullBackOff and set image")


# 3 ── wrong command
def _s_cmd(s):
    _ns(s, "reports")
    _apply(s, _deployment("reports", "exporter", _image(s, "exporter"), container={"command": ["/app/serv"]}))


fault("command", "exporter crash loops on a bad command", "learn-pods build-deployments observability-rbac",
      setup=_s_cmd, check=lambda s: _healthy(s, "reports", "exporter"),
      task="Deployment exporter in namespace reports is running (2 ready replicas)",
      hint="The image already has the right entrypoint: remove the command override from the Deployment.",
      symptom="`exporter` in namespace `reports` never starts; its pods restart over and over.",
      look="kubectl describe pod -n reports", cause="The command override points at /app/serv, which is not in the image.",
      fix=(_jp("deployment", "exporter", "reports", [{"op": "remove", "path": C0 + "/command"}]),),
      objective="Fix a container command", learn="command versus the image entrypoint")


# 4 ── selector mismatch
def _s_selector(s):
    _ns(s, "search", toolbox=True)
    _apply(s, _deployment("search", "query", _image(s, "query")), _service("search", "query", selector="querry"))


fault("selector", "the query Service has no endpoints", "operate-services troubleshoot-ingress learn-pods",
      setup=_s_selector, check=lambda s: reach(s, "search", "http://query.search:8080/"),
      task="http://query.search:8080/ answers from inside the cluster",
      hint="Make the Service selector match the pod label app=query.",
      symptom="Calls to the Service `query` in namespace `search` fail although its pods are Running.",
      look="kubectl get endpoints query -n search; kubectl get pods -n search --show-labels",
      cause="The Service selects app=querry, a label no pod carries.",
      fix=(_mp("service", "query", "search", {"spec": {"selector": {"app": "query"}}}),),
      objective="Match a Service selector to pod labels", learn="How Services find pods")


# 5 ── targetPort
def _s_target(s):
    _ns(s, "cart", toolbox=True)
    _apply(s, _deployment("cart", "basket", _image(s, "basket")), _service("cart", "basket", target=9090))


fault("targetport", "the basket Service forwards to the wrong port", "operate-services troubleshoot-ingress",
      setup=_s_target, check=lambda s: reach(s, "cart", "http://basket.cart:8080/"),
      task="http://basket.cart:8080/ answers from inside the cluster",
      hint="The container listens on 8080: set the Service targetPort to 8080.",
      symptom="The Service `basket` in namespace `cart` refuses connections; the pods behind it are healthy.",
      look="kubectl describe service basket -n cart", cause="targetPort is 9090 while the application listens on 8080.",
      fix=(_mp("service", "basket", "cart", {"spec": {"ports": [{"name": "http", "port": 8080, "targetPort": 8080}]}}),),
      objective="Correct a Service target port", learn="port versus targetPort")


# 6 ── missing ConfigMap
def _s_cm(s):
    _ns(s, "mail")
    _apply(s, _deployment("mail", "sender", _image(s, "sender", env_required=["SMTP_HOST"]), container={
        "env": [{"name": "SMTP_HOST", "valueFrom": {"configMapKeyRef": {"name": "sender-config", "key": "smtp_host"}}}]}))


def _c_cm(s):
    cm = obj(s, "ConfigMap", "mail", "sender-config")
    if not cm or (cm.get("data") or {}).get("smtp_host") != "smtp.internal.example":
        return False, "ConfigMap sender-config in mail must define smtp_host=smtp.internal.example"
    return _healthy(s, "mail", "sender")


fault("configmap", "sender is missing its ConfigMap", "production-configmaps learn-pods",
      setup=_s_cm, check=_c_cm,
      task="ConfigMap sender-config provides smtp_host=smtp.internal.example and sender runs 2 ready replicas",
      hint="kubectl create configmap sender-config -n mail --from-literal=smtp_host=smtp.internal.example",
      symptom="`sender` in namespace `mail` is stuck in CreateContainerConfigError. The relay it must use is smtp.internal.example.",
      look="kubectl describe pod -n mail", cause="The Deployment reads key smtp_host from a ConfigMap that does not exist.",
      fix=("kubectl create configmap sender-config -n mail --from-literal=smtp_host=smtp.internal.example",),
      objective="Supply configuration through a ConfigMap", learn="configMapKeyRef")


# 7 ── missing Secret
def _s_secret(s):
    _ns(s, "auth")
    _apply(s, _deployment("auth", "tokens", _image(s, "tokens", env_required=["SIGNING_KEY"]), container={
        "env": [{"name": "SIGNING_KEY", "valueFrom": {"secretKeyRef": {"name": "token-keys", "key": "signing-key"}}}]}))


def _c_secret(s):
    if obj(s, "Secret", "auth", "token-keys") is None:
        return False, "Secret token-keys does not exist in namespace auth"
    return _healthy(s, "auth", "tokens")


fault("secret", "tokens is missing its Secret", "security-secrets learn-pods",
      setup=_s_secret, check=_c_secret,
      task="Secret token-keys (key signing-key) exists and tokens runs 2 ready replicas",
      hint="kubectl create secret generic token-keys -n auth --from-literal=signing-key=<value>",
      symptom="`tokens` in namespace `auth` cannot start: it expects a signing key from a Secret. Any non-empty value will do in this lab.",
      look="kubectl describe pod -n auth", cause="Secret token-keys was never created.",
      fix=("kubectl create secret generic token-keys -n auth --from-literal=signing-key=lab-only-signing-key",),
      objective="Create the Secret a workload depends on", learn="secretKeyRef")


# 8 ── readiness probe
def _s_ready(s):
    _ns(s, "profile")
    _apply(s, _deployment("profile", "avatars", _image(s, "avatars"), container={
        "readinessProbe": {"httpGet": {"path": "/redy", "port": 8080}, "periodSeconds": 5}}))


def _c_ready(s):
    c = (_tpl(s, "profile", "avatars") or {}).get("containers", [{}])[0]
    if not c.get("readinessProbe"):
        return False, "keep a readiness probe: removing it is not a fix"
    return _healthy(s, "profile", "avatars")


fault("readiness", "avatars pods never become ready", "learn-pods operate-services observability-rbac",
      setup=_s_ready, check=_c_ready,
      task="avatars runs 2 ready replicas and still has a readiness probe",
      hint="The application serves /ready: correct the probe path.",
      symptom="`avatars` in namespace `profile` shows Running but 0/1 ready, so it receives no traffic.",
      look="kubectl describe pod -n profile (probe failures in Events)", cause="The readiness probe requests /redy, which returns 404.",
      fix=(_jp("deployment", "avatars", "profile", [{"op": "replace", "path": C0 + "/readinessProbe/httpGet/path", "value": "/ready"}]),),
      objective="Repair a readiness probe", learn="Readiness controls endpoints")


# 9 ── liveness probe
def _s_live(s):
    _ns(s, "stream")
    _apply(s, _deployment("stream", "relay", _image(s, "relay"), container={
        "livenessProbe": {"httpGet": {"path": "/healthz", "port": 9999}, "periodSeconds": 5, "failureThreshold": 3}}))


def _c_live(s):
    c = (_tpl(s, "stream", "relay") or {}).get("containers", [{}])[0]
    if not c.get("livenessProbe"):
        return False, "keep a liveness probe: removing it is not a fix"
    return _healthy(s, "stream", "relay")


fault("liveness", "relay is restarted by its liveness probe", "learn-pods observability-rbac build-deployments",
      setup=_s_live, check=_c_live,
      task="relay runs 2 ready replicas and keeps a liveness probe",
      hint="The application listens on 8080: point the liveness probe there.",
      symptom="`relay` in namespace `stream` is restarted again and again although it logs a normal start.",
      look="kubectl describe pod -n stream", cause="The liveness probe checks port 9999, where nothing listens.",
      fix=(_jp("deployment", "relay", "stream", [{"op": "replace", "path": C0 + "/livenessProbe/httpGet/port", "value": 8080}]),),
      objective="Repair a liveness probe", learn="Liveness failures restart containers")


# 10 ── OOMKilled
def _s_oom(s):
    _ns(s, "render")
    _apply(s, _deployment("render", "painter", _image(s, "painter", mem_mb=200), container={
        "resources": {"requests": {"cpu": "50m", "memory": "64Mi"}, "limits": {"memory": "96Mi"}}}))


def _c_oom(s):
    spec = _tpl(s, "render", "painter")
    lim = ((spec or {}).get("containers", [{}])[0].get("resources") or {}).get("limits", {}).get("memory")
    if not lim or not 200 * 2 ** 20 <= M.parse_mem(lim) <= 512 * 2 ** 20:
        return False, "painter needs a memory limit between 200Mi and 512Mi"
    return _healthy(s, "render", "painter")


fault("oom", "painter is OOMKilled", "integration-autoscaling learn-pods observability-rbac",
      setup=_s_oom, check=_c_oom,
      task="painter runs 2 ready replicas with a memory limit of 200Mi to 512Mi",
      hint="kubectl set resources deployment painter -n render --requests=memory=256Mi --limits=memory=384Mi",
      symptom="`painter` in namespace `render` is repeatedly killed; it needs about 200Mi and must not be allowed more than 512Mi.",
      look="kubectl describe pod -n render (Last State)", cause="The memory limit of 96Mi is below the working set.",
      fix=("kubectl set resources deployment painter -n render --requests=memory=256Mi --limits=memory=384Mi",),
      objective="Size memory requests and limits", learn="OOMKilled")


# 11 ── request too large
def _s_pending(s):
    _ns(s, "etl")
    _apply(s, _deployment("etl", "loader", _image(s, "loader"), container={
        "resources": {"requests": {"cpu": "16", "memory": "64Mi"}}}))


def _c_pending(s):
    spec = _tpl(s, "etl", "loader")
    cpu = ((spec or {}).get("containers", [{}])[0].get("resources") or {}).get("requests", {}).get("cpu")
    if not cpu or not 0 < M.parse_cpu(cpu) <= 1000:
        return False, "loader must request CPU, no more than 1 core"
    return _healthy(s, "etl", "loader")


fault("pending", "loader asks for more CPU than any node has", "integration-autoscaling learn-pods automation-storage",
      setup=_s_pending, check=_c_pending,
      task="loader runs 2 ready replicas with a CPU request of 1 core or less",
      hint="kubectl set resources deployment loader -n etl --requests=cpu=200m,memory=64Mi",
      symptom="`loader` pods in namespace `etl` stay Pending.",
      look="kubectl describe pod -n etl", cause="Each pod requests 16 CPUs; the nodes have 4.",
      fix=("kubectl set resources deployment loader -n etl --requests=cpu=200m,memory=64Mi",),
      objective="Make a workload schedulable", learn="Requests drive scheduling")


# 12 ── nodeSelector
def _s_nodesel(s):
    _ns(s, "media")
    _apply(s, _deployment("media", "encoder", _image(s, "encoder"), pod={"nodeSelector": {"accel": "fast"}}))


fault("nodeselector", "encoder matches no node", "learn-pods build-deployments",
      setup=_s_nodesel, check=lambda s: _healthy(s, "media", "encoder"),
      task="encoder in namespace media runs 2 ready replicas",
      hint="No node is labelled accel=fast. Remove the nodeSelector (or label a worker).",
      symptom="`encoder` pods in namespace `media` are Pending.",
      look="kubectl describe pod -n media; kubectl get nodes --show-labels", cause="The pods require the label accel=fast, which no node has.",
      fix=(_jp("deployment", "encoder", "media", [{"op": "remove", "path": "/spec/template/spec/nodeSelector"}]),),
      objective="Fix a node selector", learn="nodeSelector and labels")


# 13 ── taint / toleration
def _s_taint(s):
    _ns(s, "batch")
    W.add_node(s, "batch-1", "4", "8Gi", labels={"pool": "batch"}, taints=[{"key": "dedicated", "value": "batch", "effect": "NoSchedule"}], idx=7)
    _apply(s, _deployment("batch", "cruncher", _image(s, "cruncher"), pod={"nodeSelector": {"pool": "batch"}}))


def _c_taint(s):
    node = obj(s, "Node", "", "batch-1")
    if not node or not any(t.get("key") == "dedicated" for t in node["spec"].get("taints") or []):
        return False, "node batch-1 must keep its dedicated=batch taint"
    good = _healthy(s, "batch", "cruncher")
    if not good[0]:
        return good
    pods = C.pods_of_deployment(s, obj(s, "Deployment", "batch", "cruncher"))
    return ok(all(p["spec"].get("nodeName") == "batch-1" for p in pods if not C.is_terminating(p)), "cruncher must run on the batch node")


fault("taint", "cruncher cannot use its dedicated node", "learn-pods security-secrets integration-autoscaling",
      setup=_s_taint, check=_c_taint,
      task="cruncher runs on the dedicated node batch-1, which keeps its taint",
      hint="Add a toleration for dedicated=batch:NoSchedule to the pod template.",
      symptom="`cruncher` in namespace `batch` must run on the reserved node batch-1 but its pods are Pending.",
      look="kubectl describe node batch-1; kubectl describe pod -n batch", cause="The node is tainted dedicated=batch and the pods do not tolerate it.",
      fix=(_jp("deployment", "cruncher", "batch", [{"op": "add", "path": "/spec/template/spec/tolerations", "value": [{"key": "dedicated", "operator": "Equal", "value": "batch", "effect": "NoSchedule"}]}]),),
      objective="Tolerate a taint instead of removing it", learn="Taints and tolerations")


# 14 ── network policy
def _s_netpol(s):
    _ns(s, "vault", toolbox=True)
    _apply(s, _deployment("vault", "keeper", _image(s, "keeper")), _service("vault", "keeper"),
           {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": _meta("default-deny", "vault"),
            "spec": {"podSelector": {"matchLabels": {"app": "keeper"}}, "policyTypes": ["Ingress"]}})


ALLOW = {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": {"name": "keeper-allow-toolbox", "namespace": "vault"},
         "spec": {"podSelector": {"matchLabels": {"app": "keeper"}}, "policyTypes": ["Ingress"],
                  "ingress": [{"from": [{"podSelector": {"matchLabels": {"app": "toolbox"}}}], "ports": [{"port": 8080, "protocol": "TCP"}]}]}}


def _k_netpol(s):
    p = obj(s, "NetworkPolicy", "vault", "default-deny")
    if p is None or p["spec"].get("ingress"):
        return False, "the default-deny policy in vault must stay as it is: add an allow rule in a second policy"
    for q in M.listing(s, "NetworkPolicy", "vault"):
        for rule in q["spec"].get("ingress") or []:
            if not rule.get("from"):
                return False, f"policy {M.name_of(q)} allows every source; allow only the toolbox pods"
    return True, ""


fault("netpol", "keeper is cut off by a network policy", "backup-networkpolicy operate-services",
      setup=_s_netpol, check=lambda s: reach(s, "vault", "http://keeper.vault:8080/"),
      task="The toolbox pod can call http://keeper.vault:8080/ through an additional, specific allow policy",
      hint="Apply a NetworkPolicy that selects app=keeper and allows ingress from app=toolbox on TCP 8080. Leave default-deny in place.",
      symptom="Requests from the `toolbox` pod to `keeper` in namespace `vault` time out. Only toolbox may be allowed in.",
      look="kubectl get networkpolicy -n vault -o yaml", cause="A default-deny ingress policy selects keeper and nothing allows the caller.",
      fix=(_heredoc(ALLOW),),
      objective="Open exactly one path through a default deny", learn="Network policies are additive", keep=(_k_netpol,))


# 15 ── RBAC
def _s_rbac(s):
    _ns(s, "ops")
    _apply(s, {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": _meta("watcher", "ops")},
           _deployment("ops", "watcher", _image(s, "watcher"), pod={"serviceAccountName": "watcher"}))


def _c_rbac(s):
    u = "system:serviceaccount:ops:watcher"
    if not (N.can_i(s, u, "list", "pods", "ops") and N.can_i(s, u, "get", "pods", "ops") and N.can_i(s, u, "watch", "pods", "ops")):
        return False, "ServiceAccount watcher cannot get, list and watch pods in ops"
    return ok(not N.can_i(s, u, "delete", "pods", "ops") and not N.can_i(s, u, "list", "secrets", "ops") and not N.can_i(s, u, "list", "pods", "kube-system"),
              "watcher was given more than read access to pods in ops")


fault("rbac", "the watcher ServiceAccount is forbidden to list pods", "observability-rbac security-secrets",
      setup=_s_rbac, check=_c_rbac,
      task="ServiceAccount ops/watcher can get, list and watch pods in ops, and nothing more",
      hint="Create a Role on pods and a RoleBinding to ops:watcher.",
      symptom="The `watcher` app in namespace `ops` logs 'pods is forbidden'. It only needs to read pods in its own namespace.",
      look="kubectl auth can-i list pods -n ops --as=system:serviceaccount:ops:watcher", cause="No Role or binding grants the ServiceAccount anything.",
      fix=("kubectl create role pod-reader -n ops --verb=get,list,watch --resource=pods",
           "kubectl create rolebinding watcher-pods -n ops --role=pod-reader --serviceaccount=ops:watcher"),
      objective="Grant least-privilege RBAC", learn="Role and RoleBinding")


# 16 ── PVC storage class
def _claim(cls):
    return {"apiVersion": "v1", "kind": "PersistentVolumeClaim", "metadata": _meta("journal", "books"),
            "spec": {"accessModes": ["ReadWriteOnce"], "storageClassName": cls, "resources": {"requests": {"storage": "5Gi"}}}}


def _s_pvc(s):
    _ns(s, "books")
    _apply(s, _claim("gold"))


def _c_pvc(s):
    p = obj(s, "PersistentVolumeClaim", "books", "journal")
    if p is None:
        return False, "the claim journal must exist in namespace books"
    if (p.get("status") or {}).get("phase") != "Bound":
        return False, "claim journal is not Bound"
    return ok(p["spec"]["resources"]["requests"]["storage"] == "5Gi", "the claim must still ask for 5Gi")


fault("pvc", "the journal volume claim stays Pending", "automation-storage backup-networkpolicy",
      setup=_s_pvc, check=_c_pvc,
      task="PersistentVolumeClaim journal (5Gi) in namespace books is Bound",
      hint="The class of a claim cannot be edited: delete it and create it again with an existing StorageClass such as fast-ssd.",
      symptom="The claim `journal` in namespace `books` has been Pending since it was created.",
      look="kubectl describe pvc journal -n books; kubectl get storageclass", cause="It asks for StorageClass gold, which does not exist.",
      fix=("kubectl delete pvc journal -n books", _heredoc(_claim("fast-ssd"))),
      objective="Bind a volume claim", learn="StorageClasses")


# 17 ── suspended CronJob
def _s_cron(s):
    _ns(s, "archive")
    _apply(s, {"apiVersion": "batch/v1", "kind": "CronJob", "metadata": _meta("nightly-dump", "archive"),
               "spec": {"schedule": "0 2 * * *", "suspend": True, "jobTemplate": {"spec": {"template": {"spec": {
                   "restartPolicy": "OnFailure", "containers": [{"name": "dump", "image": "docker.io/library/busybox:1.36", "command": ["true"]}]}}}}}})


def _c_cron(s):
    cj = obj(s, "CronJob", "archive", "nightly-dump")
    return ok(cj and not cj["spec"].get("suspend") and cj["spec"].get("schedule") == "0 2 * * *",
              "CronJob nightly-dump must be active (not suspended) on its 0 2 * * * schedule")


fault("cronjob", "the nightly dump stopped running", "automation-storage backup-networkpolicy",
      setup=_s_cron, check=_c_cron,
      task="CronJob nightly-dump runs again on its original schedule",
      hint="kubectl patch cronjob nightly-dump -n archive with spec.suspend=false.",
      symptom="No database dump has been taken for a week, although CronJob `nightly-dump` (namespace `archive`, 02:00 daily) still exists.",
      look="kubectl get cronjob -n archive", cause="The CronJob is suspended.",
      fix=(_mp("cronjob", "nightly-dump", "archive", {"spec": {"suspend": False}}),),
      objective="Resume a suspended CronJob", learn="spec.suspend")


# 18 ── HPA
def _s_hpa(s):
    _ns(s, "front")
    W.add_metrics_server(s)
    _apply(s, _deployment("front", "edge", _image(s, "edge")))


def _c_hpa(s):
    for h in M.listing(s, "HorizontalPodAutoscaler", "front"):
        sp = h["spec"]
        if sp.get("scaleTargetRef", {}).get("name") == "edge" and sp.get("minReplicas") == 2 and sp.get("maxReplicas") == 6:
            return True, ""
    return False, "there is no HorizontalPodAutoscaler for edge with min 2 and max 6"


fault("hpa", "edge has no autoscaler", "integration-autoscaling",
      setup=_s_hpa, check=_c_hpa,
      task="A HorizontalPodAutoscaler scales deployment edge between 2 and 6 replicas at 70% CPU",
      hint="kubectl autoscale deployment edge -n front --min=2 --max=6 --cpu-percent=70",
      symptom="`edge` in namespace `front` falls over at peak. It should autoscale between 2 and 6 replicas, targeting 70% CPU.",
      look="kubectl get hpa -n front", cause="No HorizontalPodAutoscaler was created.",
      fix=("kubectl autoscale deployment edge -n front --min=2 --max=6 --cpu-percent=70",),
      objective="Add horizontal autoscaling", learn="HorizontalPodAutoscaler")


# 19 ── Ingress backend
def _s_ing(s):
    _ns(s, "portal")
    _apply(s, _deployment("portal", "web", _image(s, "web")), _service("portal", "web"),
           {"apiVersion": "networking.k8s.io/v1", "kind": "Ingress", "metadata": _meta("web", "portal"),
            "spec": {"ingressClassName": "nginx", "rules": [{"host": "portal.example.com", "http": {"paths": [
                {"path": "/", "pathType": "Prefix", "backend": {"service": {"name": "web-svc", "port": {"number": 80}}}}]}}]}})


def _c_ing(s):
    i = obj(s, "Ingress", "portal", "web")
    try:
        rule = i["spec"]["rules"][0]
        back = rule["http"]["paths"][0]["backend"]["service"]
    except (TypeError, KeyError, IndexError):
        return False, "Ingress web must keep a rule for portal.example.com"
    port = back.get("port", {})
    return ok(rule.get("host") == "portal.example.com" and back.get("name") == "web" and (port.get("number") == 8080 or port.get("name") == "http"),
              "the Ingress backend must be Service web on its port 8080 for host portal.example.com")


fault("ingress", "the portal Ingress points nowhere", "troubleshoot-ingress operate-services",
      setup=_s_ing, check=_c_ing,
      task="Ingress web routes portal.example.com to Service web on port 8080",
      hint="Point the backend at service web, port 8080.",
      symptom="http://portal.example.com returns 503. The Ingress `web` is in namespace `portal`.",
      look="kubectl describe ingress web -n portal; kubectl get service -n portal", cause="The backend names Service web-svc on port 80; the Service is web on 8080.",
      fix=(_jp("ingress", "web", "portal", [{"op": "replace", "path": "/spec/rules/0/http/paths/0/backend/service", "value": {"name": "web", "port": {"number": 8080}}}]),),
      objective="Repair an Ingress backend", learn="Ingress rules and Service ports")


# 20 ── ResourceQuota
def _s_quota(s):
    _ns(s, "team")
    _apply(s, {"apiVersion": "v1", "kind": "ResourceQuota", "metadata": _meta("team-quota", "team"), "spec": {"hard": {"pods": "2"}}},
           _deployment("team", "workers", _image(s, "workers"), replicas=4))


def _c_quota(s):
    q = obj(s, "ResourceQuota", "team", "team-quota")
    if q is None or not 4 <= int(q["spec"]["hard"].get("pods", 0)) <= 10:
        return False, "quota team-quota must stay, allowing between 4 and 10 pods"
    return _healthy(s, "team", "workers", 4)


def _quota_fix():
    return (_mp("resourcequota", "team-quota", "team", {"spec": {"hard": {"pods": "6"}}}), "kubectl rollout restart deployment/workers -n team")


fault("quota", "a quota blocks the workers", "integration-autoscaling security-secrets production-configmaps",
      setup=_s_quota, check=_c_quota,
      task="workers runs 4 ready replicas and team-quota still limits pods (4 to 10)",
      hint="Raise the pods quota to 6, then restart the rollout so the missing pods are created.",
      symptom="`workers` in namespace `team` should have 4 replicas but only 2 exist. The team is entitled to at most 10 pods.",
      look="kubectl describe quota -n team; kubectl get events -n team", cause="ResourceQuota team-quota allows only 2 pods.",
      fix=_quota_fix(),
      objective="Adjust a namespace quota", learn="ResourceQuota")


# 21 ── paused rollout
def _s_paused(s):
    _ns(s, "gate")
    img = _image(s, "doorman")
    _apply(s, _deployment("gate", "doorman", img.replace(":1.1", ":1.0")))
    C.reconcile(s)
    d = obj(s, "Deployment", "gate", "doorman")
    d["spec"]["paused"] = True
    d["spec"]["template"]["spec"]["containers"][0]["image"] = img


def _c_paused(s):
    d = obj(s, "Deployment", "gate", "doorman")
    if not d or d["spec"].get("paused"):
        return False, "the doorman rollout is still paused"
    if not d["spec"]["template"]["spec"]["containers"][0]["image"].endswith(":1.1"):
        return False, "doorman must run release 1.1"
    return _healthy(s, "gate", "doorman")


fault("paused", "the doorman rollout is paused", "build-deployments",
      setup=_s_paused, check=_c_paused,
      task="doorman has rolled out release 1.1 on all replicas",
      hint="kubectl rollout resume deployment/doorman -n gate",
      symptom="Release 1.1 of `doorman` (namespace `gate`) was applied but the pods still run 1.0.",
      look="kubectl rollout status deployment/doorman -n gate", cause="The Deployment rollout is paused.",
      fix=("kubectl rollout resume deployment/doorman -n gate",),
      objective="Resume a paused rollout", learn="rollout pause and resume")


# 22 ── plaintext credential
def _s_plain(s):
    _ns(s, "pay")
    _apply(s, _deployment("pay", "charger", _image(s, "charger", env_required=["API_KEY"]), container={"env": [{"name": "API_KEY", "value": "lab-key-8c1"}]}))


def _c_plain(s):
    spec = _tpl(s, "pay", "charger")
    env = next((e for e in (spec or {}).get("containers", [{}])[0].get("env", []) if e["name"] == "API_KEY"), None)
    ref = ((env or {}).get("valueFrom") or {}).get("secretKeyRef") or {}
    sec = obj(s, "Secret", "pay", ref.get("name", ""))
    if not env or "value" in env or sec is None or ref.get("key") not in {**(sec.get("data") or {}), **(sec.get("stringData") or {})}:
        return False, "API_KEY of charger must come from a key of an existing Secret, not a literal value"
    return _healthy(s, "pay", "charger")


fault("plaintext", "charger carries its API key in clear text", "security-secrets production-configmaps",
      setup=_s_plain, check=_c_plain,
      task="charger reads API_KEY from a Secret and runs 2 ready replicas",
      hint="Create a Secret, then replace the literal env value with valueFrom.secretKeyRef.",
      symptom="An audit found the API key of `charger` (namespace `pay`) written literally in the Deployment.",
      look="kubectl get deploy charger -n pay -o yaml", cause="API_KEY is set with `value:` instead of a Secret reference.",
      fix=("kubectl create secret generic charger-keys -n pay --from-literal=api-key=lab-key-8c1",
           _jp("deployment", "charger", "pay", [{"op": "replace", "path": C0 + "/env/0", "value": {"name": "API_KEY", "valueFrom": {"secretKeyRef": {"name": "charger-keys", "key": "api-key"}}}}])),
      objective="Move a credential into a Secret", learn="Secrets versus literal env values")


# 23 ── automounted token
def _s_token(s):
    _ns(s, "kiosk")
    _apply(s, _deployment("kiosk", "display", _image(s, "display")))


def _c_token(s):
    spec = _tpl(s, "kiosk", "display")
    if not spec or spec.get("automountServiceAccountToken") is not False:
        return False, "display pods must not mount a ServiceAccount token (automountServiceAccountToken: false in the pod spec)"
    return _healthy(s, "kiosk", "display")


fault("token", "display pods carry an API token they never use", "security-secrets observability-rbac",
      setup=_s_token, check=_c_token,
      task="display pods run without a mounted ServiceAccount token",
      hint="Set spec.template.spec.automountServiceAccountToken to false.",
      symptom="Security review: the public `display` app (namespace `kiosk`) never calls the Kubernetes API, yet its pods mount a token.",
      look="kubectl get deploy display -n kiosk -o yaml", cause="Token automounting is left at its default.",
      fix=(_mp("deployment", "display", "kiosk", {"spec": {"template": {"spec": {"automountServiceAccountToken": False}}}}),),
      objective="Remove unused API credentials from pods", learn="automountServiceAccountToken")


# 24 ── runs as root
def _s_root(s):
    _ns(s, "intake")
    _apply(s, _deployment("intake", "parser", _image(s, "parser")))


def _c_root(s):
    spec = _tpl(s, "intake", "parser") or {}
    c = (spec.get("containers") or [{}])[0]
    sc = {**(spec.get("securityContext") or {}), **(c.get("securityContext") or {})}
    if not (sc.get("runAsNonRoot") is True and int(sc.get("runAsUser") or 0) > 0):
        return False, "parser must set runAsNonRoot: true with a non-zero runAsUser"
    return _healthy(s, "intake", "parser")


fault("nonroot", "parser may run as root", "security-secrets build-deployments",
      setup=_s_root, check=_c_root,
      task="parser enforces a non-root user and runs 2 ready replicas",
      hint="Add securityContext with runAsNonRoot: true and runAsUser: 10001 to the pod template.",
      symptom="`parser` in namespace `intake` handles untrusted files; policy requires it to be forced to run as a non-root user.",
      look="kubectl get deploy parser -n intake -o yaml", cause="No securityContext is set.",
      fix=(_mp("deployment", "parser", "intake", {"spec": {"template": {"spec": {"securityContext": {"runAsNonRoot": True, "runAsUser": 10001}}}}}),),
      objective="Enforce a non-root security context", learn="runAsNonRoot")


# 25 ── ConfigMap value wrong
def _s_cmval(s):
    _ns(s, "shipping")
    _apply(s, {"apiVersion": "v1", "kind": "ConfigMap", "metadata": _meta("rates-config", "shipping"), "data": {"MODE": "fast-"}},
           _deployment("shipping", "rates", _image(s, "rates", env_required=["MODE"], env_values={"MODE": ["fast", "cheap"]}),
                       container={"envFrom": [{"configMapRef": {"name": "rates-config"}}]}))


def _c_cmval(s):
    cm = obj(s, "ConfigMap", "shipping", "rates-config")
    if not cm or (cm.get("data") or {}).get("MODE") != "fast":
        return False, "rates-config must set MODE to fast"
    good = _healthy(s, "shipping", "rates")
    return good


fault("cmvalue", "rates has an invalid setting", "production-configmaps",
      setup=_s_cmval, check=_c_cmval,
      task="rates-config sets MODE=fast and the rates pods are ready on it",
      hint="Patch the ConfigMap, then restart the rollout so the pods read the new value.",
      symptom="`rates` in namespace `shipping` fails to start correctly. The documented setting is MODE=fast.",
      look="kubectl logs -n shipping deploy/rates; kubectl get configmap rates-config -n shipping -o yaml",
      cause="The ConfigMap holds MODE=fast- (a typo).",
      fix=(_mp("configmap", "rates-config", "shipping", {"data": {"MODE": "fast"}}), "kubectl rollout restart deployment/rates -n shipping"),
      objective="Correct a ConfigMap and roll the pods", learn="Environment from a ConfigMap is read at start")


BY_KEY = {f.key: f for f in FAULTS}


def chosen(slug):
    return [BY_KEY[k] for k in PLAN[slug]]


def _register(slug):
    faults = chosen(slug)

    def setup(state):
        for f in faults:
            f.setup(state)

    register(slug, title=title_of("Kubernetes", faults), ticket=ticket_of(faults, "Several teams reported problems on the cluster."),
             setup=setup, tasks=tasks_of(faults), constraints=constraints_of(faults))


for _slug in PLAN:
    _register(_slug)


# academy series -> the faults that teach the topic in its name
TOPICS = {
    'ingress': ('ingress', 'selector', 'targetport'),
    'autoscaling': ('hpa',),
    'rbac': ('rbac', 'token'),
    'secrets': ('secret', 'plaintext'),
    'storage': ('pvc',),
}
