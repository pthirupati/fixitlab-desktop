"""Operations-level Kubernetes labs (1/2): autoscaling, quota and LimitRange, StatefulSet storage, init containers, Jobs and
CronJobs, CoreDNS and Services without selectors. Each lab plants one realistic fault chain on the object-model cluster and
grades the live objects (never a marker)."""

from __future__ import annotations

import copy
import json
import re

from . import k8s_ctl as C
from . import k8s_ctl_ext as X
from . import k8s_describe as D
from . import k8s_model as M
from . import k8s_net as N
from . import k8s_world as W
from .k8s_labs import (audit_has, container, dep_healthy, obj, ok, pods_of, reach, register, shop_world, toolbox_pod, tpl_spec, unchanged)

PUBLIC = W.PUBLIC_BINARIES
REG = "registry.fixitlab.local"


def _svc(name: str, ns: str, app: str, port: int, target: int | str, extra: str = "") -> str:
    return f"""---
apiVersion: v1
kind: Service
metadata: {{name: {name}, namespace: {ns}, labels: {{app: {app}}}}}
spec:
  selector: {{app: {app}}}
{extra}  ports: [{{name: http, port: {port}, targetPort: {target}}}]
"""


def _cond(o: dict, kind: str) -> dict:
    return next((c for c in (o.get("status") or {}).get("conditions") or [] if c.get("type") == kind), {})


def _facts(state: dict) -> dict:
    return state.setdefault("facts", {})


# =========================================================================== 1. HPA that cannot compute utilisation

def _setup_hpa(state: dict) -> None:
    shop_world(state)
    W.add_metrics_server(state)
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
      - name: web
        image: docker.io/library/nginx:1.25
        ports: [{name: http, containerPort: 80}]
        resources: {limits: {memory: 128Mi}}
---
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata: {name: web, namespace: shop}
spec:
  scaleTargetRef: {apiVersion: apps/v1, kind: Deployment, name: web}
  minReplicas: 2
  maxReplicas: 3
  metrics:
  - type: Resource
    resource: {name: cpu, target: {type: Utilization, averageUtilization: 50}}
""" + _svc("web", "shop", "web", 80, 80))
    W.set_load(state, "shop", "Deployment", "web", 900)


def _hpa(state):
    return obj(state, "HorizontalPodAutoscaler", "shop", "web")


def _h_diag(state):
    return ok(audit_has(state, ("describe",), "HorizontalPodAutoscaler", "web", "shop") or audit_has(state, ("list",), "Event", ns="shop"),
              "Read why the HPA is stuck: kubectl describe hpa web -n shop (Conditions and Events) or kubectl get events -n shop")


def _h_requests(state):
    h = _hpa(state)
    if h is None:
        return False, "the web HPA was deleted"
    for c in tpl_spec(state, "shop", "web")["containers"]:
        if not ((c.get("resources") or {}).get("requests") or {}).get("cpu"):
            return False, f"container {c['name']} has no cpu request, so the HPA cannot compute a utilisation percentage (kubectl describe hpa web -n shop)"
    return ok(_cond(h, "ScalingActive").get("status") == "True", "the HPA still reports ScalingActive=False: " + (_cond(h, "ScalingActive").get("message") or "no metrics yet")[:140])


def _h_capacity(state):
    if not _h_requests(state)[0]:
        return False, "the HPA cannot measure utilisation yet"
    h = _hpa(state)
    lim = _cond(h, "ScalingLimited")
    return ok(lim.get("status") == "False", f"the HPA wants more replicas than maxReplicas ({h['spec'].get('maxReplicas')}) allows: ScalingLimited=True ({lim.get('reason', '')})")


def _h_converged(state):
    if not _h_capacity(state)[0]:
        return False, "the HPA is not able to scale freely yet"
    h = _hpa(state)
    st = h.get("status") or {}
    want = int(st.get("desiredReplicas", 0))
    ok_, why = dep_healthy(state, "shop", "web", want)
    if not ok_:
        return False, why
    util = (((st.get("currentMetrics") or [{}])[0].get("resource") or {}).get("current") or {}).get("averageUtilization")
    target = h["spec"]["metrics"][0]["resource"]["target"]["averageUtilization"]
    if util is None or util > target * 1.1:
        return False, f"web runs at {util}% of its request but the target is {target}%: the HPA has not settled yet"
    return reach(state, "shop", "http://web.shop/", 200, "nginx")


def _h_constraints(state):
    h = _hpa(state)
    if h is None:
        return False, "the HPA was deleted: the ticket asks you to repair autoscaling, not to remove it"
    ref = h["spec"].get("scaleTargetRef") or {}
    if (ref.get("kind"), ref.get("name")) != ("Deployment", "web"):
        return False, "the HPA no longer targets Deployment/web"
    tgt = h["spec"]["metrics"][0]["resource"]["target"].get("averageUtilization", 0)
    if not 30 <= tgt <= 70:
        return False, f"the utilisation target was moved to {tgt}%: keep it between 30% and 70% instead of hiding the load"
    if int(h["spec"].get("minReplicas", 1)) < 2:
        return False, "minReplicas must stay at 2 or more (the site needs redundancy)"
    for c in tpl_spec(state, "shop", "web")["containers"]:
        cpu = M.parse_cpu(((c.get("resources") or {}).get("requests") or {}).get("cpu"))
        if cpu and not 100 <= cpu <= 1000:
            return False, f"cpu request {cpu}m is outside the sensible range for this service (100m to 1 core)"
    return ok(container(state, "shop", "web")["image"] == "docker.io/library/nginx:1.25", "the web image was changed: it was not part of the ticket")


register(
    "k8s-hpa-missing-requests",
    title="HPA Shows <unknown> and Never Scales web",
    ticket="During a promotion the web Deployment in shop is hot (CPU is high) but its HorizontalPodAutoscaler stays at 2 replicas and kubectl get hpa shows <unknown> targets. "
           "Find out why it cannot scale, repair the Deployment and the HPA, and let it settle. Keep the 30-70% utilisation target and do not delete the HPA.",
    setup=_setup_hpa,
    tasks=[
        ("diagnose", "Read the HPA's conditions or the namespace events to see why it does not scale",
         "kubectl describe hpa web -n shop: the ScalingActive condition names the missing metric.", _h_diag),
        ("requests", "Every web container declares a cpu request and the HPA reports ScalingActive=True",
         "Utilisation is a percentage of the request: kubectl set resources deployment web -n shop --requests=cpu=250m (the rollout replaces the pods).", _h_requests),
        ("capacity", "The HPA is not capped by maxReplicas (ScalingLimited=False)",
         "kubectl describe hpa web shows 'the desired replica count is more than the maximum replica count'. Raise maxReplicas (kubectl patch hpa web -n shop ...).", _h_capacity),
        ("converged", "web runs at the replica count the HPA wants, at or near the target utilisation, and answers 200",
         "kubectl get hpa web -n shop -w shows REPLICAS rise; kubectl top pods -n shop shows the load spread; curl http://web.shop/ from the toolbox.", _h_converged),
    ],
    constraints=[_h_constraints],
    limitations=["CPU load is synthetic: the lab declares how much CPU the web workload is under and `kubectl top` / the HPA share it evenly across the ready pods. The HPA jumps straight to the replica count its formula "
                 "gives (no 5-minute stabilisation window, no scale-up rate limit) and only CPU utilisation metrics are modelled."],
)


# =========================================================================== 2. ResourceQuota + LimitRange

def _setup_quota(state: dict) -> None:
    state["lab_ns"] = "team-a"
    W.ensure_namespace(state, "team-a")
    W.apply_yaml(state, """
apiVersion: v1
kind: ResourceQuota
metadata: {name: compute, namespace: team-a}
spec:
  hard: {pods: "10", requests.cpu: "2", requests.memory: 4Gi, limits.cpu: "4", limits.memory: 8Gi}
---
apiVersion: v1
kind: LimitRange
metadata: {name: team-a-bounds, namespace: team-a}
spec:
  limits:
  - type: Container
    max: {cpu: "1", memory: 1Gi}
    min: {memory: 64Mi}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: ingest, namespace: team-a, labels: {app: ingest}}
spec:
  replicas: 1
  selector: {matchLabels: {app: ingest}}
  template:
    metadata: {labels: {app: ingest}}
    spec:
      containers:
      - name: ingest
        image: docker.io/library/nginx:1.25
        ports: [{containerPort: 80}]
        resources: {requests: {cpu: "1", memory: 1Gi}, limits: {cpu: "1", memory: 1Gi}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: toolbox, namespace: team-a}
spec:
  replicas: 1
  selector: {matchLabels: {app: toolbox}}
  template:
    metadata: {labels: {app: toolbox}}
    spec:
      containers:
      - name: toolbox
        image: docker.io/nicolaka/netshoot:latest
        command: ["sleep", "infinity"]
        resources: {requests: {cpu: 10m, memory: 64Mi}, limits: {cpu: 50m, memory: 128Mi}}
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: reports, namespace: team-a, labels: {app: reports}}
spec:
  replicas: 3
  strategy: {type: RollingUpdate, rollingUpdate: {maxSurge: 0, maxUnavailable: 3}}
  selector: {matchLabels: {app: reports}}
  template:
    metadata: {labels: {app: reports}}
    spec:
      containers:
      - name: reports
        image: docker.io/library/nginx:1.25
        ports: [{name: http, containerPort: 80}]
""" + _svc("reports", "team-a", "reports", 80, 80))


def _q_diag(state):
    return ok(audit_has(state, ("describe",), "ResourceQuota", "", "team-a") or audit_has(state, ("describe",), "ReplicaSet", "reports", "team-a")
              or audit_has(state, ("describe",), "Deployment", "reports", "team-a") or audit_has(state, ("list",), "Event", ns="team-a"),
              "Find out why the reports pods are never created: kubectl describe replicaset (or kubectl get events -n team-a) shows the FailedCreate reason")


def _has_all_resources(c: dict) -> bool:
    res = c.get("resources") or {}
    return all((res.get(k) or {}).get(r) for k in ("requests", "limits") for r in ("cpu", "memory"))


def _q_declared(state):
    d = obj(state, "Deployment", "team-a", "reports")
    if d is None:
        return False, "the reports Deployment was deleted"
    ctrs = d["spec"]["template"]["spec"]["containers"]
    if all(_has_all_resources(c) for c in ctrs):
        return True, ""
    for lr in M.listing(state, "LimitRange", "team-a"):
        for it in (lr["spec"].get("limits") or []):
            if it.get("type") == "Container" and all((it.get("default") or {}).get(r) and (it.get("defaultRequest") or {}).get(r) for r in ("cpu", "memory")):
                return True, ""
    return False, "the reports containers declare no cpu/memory requests and limits and no LimitRange in team-a supplies defaults, so the quota admission refuses every pod"


def _q_fit(state):
    if not _q_declared(state)[0]:
        return False, "resources are not declared yet"
    ok_, why = dep_healthy(state, "team-a", "reports", 3)
    if ok_:
        return True, ""
    d = obj(state, "Deployment", "team-a", "reports")
    for r in M.listing(state, "ReplicaSet", "team-a"):
        err = (r.get("status") or {}).get("_failedCreate")
        if err and C._is_owned(r, d):
            return False, "a replica is still refused: " + err[:170]
    return False, why


def _q_serve(state):
    if not _q_fit(state)[0]:
        return False, "reports is not fully running yet"
    return reach(state, "team-a", "http://reports.team-a/", 200, "nginx")


def _q_constraints(state):
    for q in M.listing(state, "ResourceQuota", "team-a"):
        pass
    a = unchanged(state, "ResourceQuota", "team-a", "compute", "the compute ResourceQuota")
    if not a[0]:
        return False, "the compute ResourceQuota was edited: it is the platform team's budget, size the workload to fit it"
    b = unchanged(state, "Deployment", "team-a", "ingest", "the ingest Deployment")
    if not b[0]:
        return b
    d = obj(state, "Deployment", "team-a", "reports")
    if int(d["spec"].get("replicas", 1)) != 3:
        return False, "reports must keep 3 replicas"
    for c in d["spec"]["template"]["spec"]["containers"]:
        for kind in ("requests", "limits"):
            if (c.get("resources") or {}).get(kind) and M.parse_cpu((c["resources"][kind]).get("cpu")) > 1000:
                return False, "a reports container asks for more than the LimitRange maximum of 1 cpu"
    return True, ""


register(
    "k8s-quota-limitrange-forbidden",
    title="reports Has 0/3 Pods: Forbidden by the Namespace Quota",
    ticket="In namespace team-a the reports Deployment (3 replicas) has no pods at all and the ReplicaSet reports FailedCreate. The namespace has a ResourceQuota that the platform team owns and a LimitRange that "
           "only sets bounds. Get all 3 replicas running without raising the quota, scaling reports down or touching the ingest Deployment (it already uses part of the budget).",
    setup=_setup_quota,
    tasks=[
        ("diagnose", "Find the FailedCreate reason (describe the ReplicaSet, the quota, or read the namespace events)",
         "kubectl describe rs -n team-a -l app=reports or kubectl describe quota compute -n team-a.", _q_diag),
        ("declared", "Containers get cpu and memory requests and limits, from the Deployment or from LimitRange defaults",
         "The quota counts requests and limits, so every container must have them. Add resources to the pod template, or give the namespace a LimitRange with default and defaultRequest.", _q_declared),
        ("fits", "All 3 reports replicas are Running within what is left of the quota",
         "ingest already holds 1 cpu of the 2 cpu requests budget: three replicas must fit in the remaining 1 cpu (about 300m each). kubectl describe quota compute -n team-a shows used vs hard.", _q_fit),
        ("serve", "http://reports.team-a answers 200 from inside the namespace",
         "kubectl exec -n team-a deploy/toolbox -- curl -s http://reports.team-a/", _q_serve),
    ],
    constraints=[_q_constraints],
    limitations=["ResourceQuota admission covers pods, requests/limits cpu and memory and persistentvolumeclaims; LimitRange covers Container and PersistentVolumeClaim items (default, defaultRequest, min, max, maxLimitRequestRatio). Quota scopes and extended resources are not modelled."],
)


# =========================================================================== 3. StatefulSet: missing StorageClass + governing Service

KV_DEF = W.imgdef(80, entrypoint=["/docker-entrypoint.sh", "nginx"], binaries=PUBLIC + ["/docker-entrypoint.sh", "nginx", "curl"], endpoints={"/": 200},
                  banner="kv node up", mem_mb=40, startup_seconds=1, log_start="kv node ready")


def _setup_sts(state: dict) -> None:
    state["lab_ns"] = "data"
    W.ensure_namespace(state, "data")
    W.add_toolbox(state, "data")
    W.add_image(state, f"{REG}/data/kv:2.1", KV_DEF, tags=("2.1",), private=False)
    W.apply_yaml(state, """
apiVersion: v1
kind: PersistentVolumeClaim
metadata: {name: reports-archive, namespace: data}
spec:
  accessModes: [ReadWriteOnce]
  storageClassName: standard
  resources: {requests: {storage: 5Gi}}
---
apiVersion: v1
kind: Service
metadata: {name: kv-http, namespace: data}
spec:
  selector: {app: kv}
  ports: [{name: web, port: 80, targetPort: web}]
---
apiVersion: apps/v1
kind: StatefulSet
metadata: {name: kv, namespace: data}
spec:
  serviceName: kv
  replicas: 3
  selector: {matchLabels: {app: kv}}
  template:
    metadata: {labels: {app: kv}}
    spec:
      containers:
      - name: kv
        image: registry.fixitlab.local/data/kv:2.1
        ports: [{name: web, containerPort: 80}]
        volumeMounts: [{name: data, mountPath: /var/lib/kv}]
  volumeClaimTemplates:
  - metadata: {name: data}
    spec:
      accessModes: [ReadWriteOnce]
      storageClassName: gold
      resources: {requests: {storage: 2Gi}}
""")
    C.reconcile(state)
    _facts(state)["archive_uid"] = obj(state, "PersistentVolumeClaim", "data", "reports-archive")["metadata"]["uid"]


def _kv(state):
    return obj(state, "StatefulSet", "data", "kv")


def _s_diag(state):
    return ok(audit_has(state, ("describe",), "PersistentVolumeClaim", "", "data") or audit_has(state, ("describe",), "Pod", "kv-", "data")
              or audit_has(state, ("describe",), "StatefulSet", "kv", "data") or audit_has(state, ("list",), "Event", ns="data"),
              "Find out why kv-0 never starts: kubectl describe pod kv-0 -n data and kubectl describe pvc data-kv-0 -n data show the storage problem")


def _s_storage(state):
    s = _kv(state)
    if s is None:
        return False, "the kv StatefulSet does not exist (it must be recreated, not just deleted)"
    vcts = s["spec"].get("volumeClaimTemplates") or []
    if not vcts:
        return False, "the StatefulSet has no volumeClaimTemplates: kv needs durable storage"
    for v in vcts:
        sc = (v.get("spec") or {}).get("storageClassName")
        if sc is None or M.get(state, "StorageClass", "", sc) is None:
            return False, f"volumeClaimTemplate {(v.get('metadata') or {}).get('name')} uses StorageClass {sc!r}, which does not exist (kubectl get storageclass)"
    for pvc in M.listing(state, "PersistentVolumeClaim", "data"):
        if M.name_of(pvc).startswith("data-kv-") and M.get(state, "StorageClass", "", pvc["spec"].get("storageClassName") or "") is None:
            return False, f"PVC {M.name_of(pvc)} was created from the old template and still points at a missing StorageClass: claims are never rewritten, delete it so the controller recreates it"
    return True, ""


def _s_headless(state):
    s = _kv(state)
    if s is None:
        return False, "the kv StatefulSet does not exist"
    name = s["spec"].get("serviceName")
    svc = obj(state, "Service", "data", name or "")
    if svc is None:
        return False, f"the StatefulSet's governing Service {name!r} does not exist: pods get no stable DNS names (kubectl get svc -n data)"
    if (svc["spec"] or {}).get("clusterIP") != "None":
        return False, f"Service {name} has a cluster IP: a governing Service must be headless (clusterIP: None) so kv-0.{name} resolves to the pod"
    if not M.sel_match(svc["spec"].get("selector") or {}, s["spec"]["template"]["metadata"]["labels"]) or not svc["spec"].get("selector"):
        return False, f"Service {name} does not select the kv pods"
    return True, ""


def _s_ready(state):
    if not (_s_storage(state)[0] and _s_headless(state)[0]):
        return False, "storage and the governing Service must be fixed first"
    s = _kv(state)
    st = s.get("status") or {}
    if int(st.get("readyReplicas", 0)) != 3 or int(s["spec"].get("replicas", 1)) != 3:
        return False, f"kv has {st.get('readyReplicas', 0)}/3 ready: StatefulSet pods start one at a time and each needs its volume bound (kubectl get pods,pvc -n data)"
    for i in range(3):
        pvc = obj(state, "PersistentVolumeClaim", "data", f"data-kv-{i}")
        if pvc is None or (pvc.get("status") or {}).get("phase") != "Bound":
            return False, f"PVC data-kv-{i} is not Bound"
    tb = toolbox_pod(state, "data")
    if tb is None:
        return False, "the toolbox pod in data is not running"
    hit = N.dns_lookup(state, "kv-0.kv.data.svc.cluster.local", "data")
    if hit is None:
        return False, "kv-0.kv.data.svc.cluster.local does not resolve"
    return reach(state, "data", "http://kv-2.kv.data.svc.cluster.local/", 200, "kv node up")


def _s_constraints(state):
    if _kv(state) is not None and int(_kv(state)["spec"].get("replicas", 1)) != 3:
        return False, "kv must keep 3 replicas"
    arch = obj(state, "PersistentVolumeClaim", "data", "reports-archive")
    if arch is None or arch["metadata"]["uid"] != _facts(state).get("archive_uid"):
        return False, "the unrelated reports-archive PVC was deleted or recreated: only the stale data-kv-* claims belonged to this ticket"
    s = _kv(state)
    if s is not None:
        v = (s["spec"].get("volumeClaimTemplates") or [{}])[0]
        if (v.get("metadata") or {}).get("name") != "data" or M.parse_mem(((v.get("spec") or {}).get("resources") or {}).get("requests", {}).get("storage")) < 2 * 1024 ** 3:
            return False, "the claim template must stay named data with at least 2Gi"
    svc = obj(state, "Service", "data", "kv-http")
    return ok(svc is not None, "the client-facing Service kv-http was deleted: it was not part of the ticket")


register(
    "k8s-statefulset-storageclass-headless",
    title="kv StatefulSet Stuck at 0/3: Missing StorageClass and No Headless Service",
    ticket="The kv StatefulSet in namespace data (3 replicas, 2Gi per pod) never gets past kv-0 Pending, and the other pods are never created. Clients also need the stable names kv-0.kv, kv-1.kv, kv-2.kv. "
           "Repair it so all three pods run with their own bound volumes. The unrelated reports-archive claim must survive and kv keeps its 3 replicas.",
    setup=_setup_sts,
    tasks=[
        ("diagnose", "Find out why kv-0 stays Pending (describe the pod or its claim)",
         "kubectl describe pod kv-0 -n data and kubectl describe pvc data-kv-0 -n data.", _s_diag),
        ("storage", "The claim template names a StorageClass that exists, and no stale data-kv-* claim still points at the missing one",
         "volumeClaimTemplates cannot be edited in place and existing claims are never rewritten: delete the StatefulSet (kubectl delete sts kv -n data), delete the stale data-kv-* PVCs, re-apply it with storageClassName fast-ssd.", _s_storage),
        ("headless", "The StatefulSet's governing Service exists, is headless and selects the kv pods",
         "spec.serviceName is kv: create Service kv with clusterIP: None and selector app=kv (the existing kv-http is a normal ClusterIP Service).", _s_headless),
        ("ready", "All 3 pods are Ready with bound volumes and kv-0.kv resolves and serves from the toolbox",
         "kubectl get pods,pvc -n data; kubectl exec -n data deploy/toolbox -- nslookup kv-0.kv", _s_ready),
    ],
    constraints=[_s_constraints],
    limitations=["StatefulSet pods are created in order (OrderedReady) with PVCs from volumeClaimTemplates that are kept when the set is deleted or scaled down; volume contents and replication are not modelled. Pod DNS records are served for ready pods behind a headless Service."],
)


# =========================================================================== 4. Init container waiting for the wrong thing

PG_DEF = W.imgdef(5432, entrypoint=["docker-entrypoint.sh", "postgres"], binaries=PUBLIC + ["docker-entrypoint.sh", "postgres"], endpoints={}, mem_mb=150,
                  startup_seconds=2, log_start="database system is ready to accept connections")
ORDERS2_DEF = W.imgdef(8081, entrypoint=["/app/orders"], binaries=PUBLIC + ["/app/orders", "curl"], endpoints={"/": 200, "/healthz": 200}, bodies={"/healthz": "orders ok"},
                       mem_mb=100, startup_seconds=2, log_start="orders-service listening on :8081")


def _setup_init(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/orders:1.9.0", ORDERS2_DEF, tags=("1.9.0",), private=False)
    W.add_image(state, "docker.io/library/postgres:16", PG_DEF, tags=("16",))
    W.apply_yaml(state, """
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
      - {name: postgres, image: "docker.io/library/postgres:16", ports: [{name: pg, containerPort: 5432}]}
---
apiVersion: v1
kind: Service
metadata: {name: postgres, namespace: shop}
spec:
  selector: {app: postgres}
  ports: [{name: pg, port: 5432, targetPort: pg}]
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
      initContainers:
      - name: wait-for-db
        image: busybox:1.36
        command: ["sh", "-c", "until nc -z postgress 5433; do echo waiting for postgres; sleep 2; done"]
      containers:
      - name: orders
        image: registry.fixitlab.local/shop/orders:1.9.0
        ports: [{name: http, containerPort: 8081}]
""" + _svc("orders", "shop", "orders", 8081, 8081))


NC = re.compile(r"nc\s+(?:-\w+\s+)*([\w.-]+)\s+(\d+)")


def _init_target(state) -> tuple[str, int] | None:
    d = obj(state, "Deployment", "shop", "orders")
    ics = tpl_spec(state, "shop", "orders").get("initContainers") or []
    for ic in ics:
        if ic.get("name") != "wait-for-db":
            continue
        text = " ".join((ic.get("command") or []) + (ic.get("args") or []))
        m = NC.search(text)
        if m:
            return m.group(1), int(m.group(2))
    return None


def _i_diag(state):
    return ok(audit_has(state, ("logs", "describe"), "Pod", "orders-", "shop"),
              "Look at an orders pod: kubectl describe pod and kubectl logs <pod> -c wait-for-db say what the init container is waiting for")


def _i_host(state):
    t = _init_target(state)
    if t is None:
        return False, "the wait-for-db init container no longer probes a host and port with nc -z"
    svc = N.resolve_service_name(state, t[0], "shop")
    return ok(svc is not None, f"the init container waits for host {t[0]!r}, which is not a Service name in shop (kubectl get svc -n shop)")


def _i_port(state):
    if not _i_host(state)[0]:
        return False, "fix the host the init container waits for first"
    host, port = _init_target(state)
    svc = N.resolve_service_name(state, host, "shop")
    ports = [int(p["port"]) for p in svc["spec"].get("ports") or []]
    return ok(port in ports, f"{host} listens on {', '.join(map(str, ports))}, but the init container waits for port {port}")


def _i_running(state):
    if not _i_port(state)[0]:
        return False, "the init container still waits for something that does not exist"
    ok_, why = dep_healthy(state, "shop", "orders", 2)
    if not ok_:
        return False, why
    for p in C.pods_of_deployment(state, obj(state, "Deployment", "shop", "orders")):
        sts = (p.get("status") or {}).get("initContainerStatuses") or []
        if not sts or any((s.get("state") or {}).get("terminated", {}).get("exitCode", 1) != 0 for s in sts):
            return False, f"pod {M.name_of(p)} has not finished its init container"
    return reach(state, "shop", "http://orders.shop:8081/healthz", 200, "orders ok")


def _i_constraints(state):
    ics = tpl_spec(state, "shop", "orders").get("initContainers") or []
    if not ics or ics[0].get("name") != "wait-for-db":
        return False, "the wait-for-db init container was removed: orders must still wait for its database before it starts"
    text = " ".join((ics[0].get("command") or []) + (ics[0].get("args") or []))
    if "until" not in text or "postgres" not in text or not NC.search(text):
        return False, "the init container must still loop until postgres accepts connections (until nc -z ...), not skip the wait"
    a = unchanged(state, "Deployment", "shop", "postgres", "the postgres Deployment")
    if not a[0]:
        return a
    d = obj(state, "Deployment", "shop", "orders")
    if container(state, "shop", "orders")["image"] != f"{REG}/shop/orders:1.9.0" or int(d["spec"].get("replicas", 1)) != 2:
        return False, "the orders image or replica count was changed: the ticket is about the init container"
    return True, ""


register(
    "k8s-init-container-stuck",
    title="orders Pods Stuck in Init:0/1",
    ticket="The orders Deployment in shop has 0/2 pods Ready and every pod shows Init:0/1. The app container has not even started. An init container waits for the database before orders starts, "
           "and the database itself (Service postgres) is healthy. Repair the wait without removing it, and prove orders answers at http://orders.shop:8081/healthz.",
    setup=_setup_init,
    tasks=[
        ("diagnose", "Read what the init container is doing (describe a pod, or kubectl logs <pod> -c wait-for-db)",
         "kubectl logs -n shop <orders pod> -c wait-for-db prints 'waiting for postgres' forever; kubectl describe pod shows Init Containers.", _i_diag),
        ("host", "The init container waits for a host that is a real Service in shop",
         "It probes 'postgress' (typo). kubectl get svc -n shop lists the Service name; patch the Deployment's initContainers[0].command.", _i_host),
        ("port", "The init container probes the port the Service really exposes",
         "kubectl get svc postgres -n shop: the Service port is 5432, not 5433.", _i_port),
        ("running", "Both orders pods complete the init container, run Ready, and the API answers",
         "kubectl get pods -n shop shows Init:0/1 turn into Running after the rollout; kubectl exec -n shop deploy/toolbox -- curl -s http://orders.shop:8081/healthz", _i_running),
    ],
    constraints=[_i_constraints],
    limitations=["Init containers run in order and the pod stays Init:N/M until each exits 0. A container's `sh -c` script is interpreted by a small model that understands until/while loops with nslookup, nc -z, wget/curl and test -f, echo, sleep and exit; "
                 "other commands fail with `not found` instead of running."],
)


# =========================================================================== 5. Job that exits because of a missing variable (and is immutable)

MIGRATE_DEF = W.imgdef(0, entrypoint=["/app/migrate"], binaries=PUBLIC + ["/app/migrate"], env_required=["DB_URL"],
                       batch={"exit": 0, "log": ["connecting to database", "applying migration 0042_add_invoice_index", "applied 1 migration"]},
                       mem_mb=40, log_start="migrate: starting")


def _setup_job(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/migrate:3.1", MIGRATE_DEF, tags=("3.1",), private=False)
    W.apply_yaml(state, """
apiVersion: v1
kind: ConfigMap
metadata: {name: migrate-config, namespace: shop}
data:
  DATABASE_URL: postgres://billing@postgres.shop:5432/billing
  LOG_LEVEL: info
---
apiVersion: batch/v1
kind: Job
metadata: {name: db-migrate, namespace: shop}
spec:
  backoffLimit: 3
  template:
    spec:
      restartPolicy: Never
      containers:
      - name: migrate
        image: registry.fixitlab.local/shop/migrate:3.1
        envFrom: [{configMapRef: {name: migrate-config}}]
""")
    C.reconcile(state)
    _facts(state)["job_uid"] = obj(state, "Job", "shop", "db-migrate")["metadata"]["uid"]


def _job(state):
    return obj(state, "Job", "shop", "db-migrate")


def _j_diag(state):
    return ok(audit_has(state, ("logs",), "Pod", "db-migrate-", "shop"), "Read why the pods fail: kubectl logs -n shop -l job-name=db-migrate (each pod prints its own error)")


def _j_env(state):
    j = _job(state)
    if j is None:
        return False, "the db-migrate Job does not exist: recreate it (a Job's pod template cannot be edited in place)"
    c = j["spec"]["template"]["spec"]["containers"][0]
    env: dict = {}
    pod = {"metadata": {"namespace": "shop", "name": "x"}, "spec": j["spec"]["template"]["spec"]}
    err = C._env_value(state, "shop", c, env)
    if err:
        return False, f"the Job's environment cannot be built: {err[1]}"
    return ok(bool(env.get("DB_URL")), "the migrate image reads DB_URL, but the Job template only provides DATABASE_URL: map the ConfigMap key DATABASE_URL to DB_URL")


def _j_recreated(state):
    if not _j_env(state)[0]:
        return False, "the Job template still lacks DB_URL"
    j = _job(state)
    if j["metadata"]["uid"] == _facts(state).get("job_uid"):
        return False, "this is still the original Job object (with the old pod template): delete it and create it again with the corrected template"
    return True, ""


def _j_complete(state):
    if not _j_recreated(state)[0]:
        return False, "the corrected Job has not been created yet"
    j = _job(state)
    if _cond(j, "Complete").get("status") != "True":
        return False, f"the Job is not Complete yet ({(j.get('status') or {}).get('failed', 0)} failed pods): kubectl describe job db-migrate -n shop"
    return ok(int((j.get("status") or {}).get("succeeded", 0)) >= 1, "no pod of the Job has succeeded")


def _j_constraints(state):
    j = _job(state)
    if j is None:
        return True, ""
    c = j["spec"]["template"]["spec"]["containers"][0]
    if c["image"] != f"{REG}/shop/migrate:3.1":
        return False, "the migration image tag was changed: the ticket is about configuration"
    if int(j["spec"].get("backoffLimit", 6)) > 6 or j["spec"]["template"]["spec"].get("restartPolicy") != "Never":
        return False, "keep restartPolicy: Never and a backoffLimit of 6 or less: raising the retry budget does not fix a configuration error"
    return unchanged(state, "ConfigMap", "shop", "migrate-config", "the migrate-config ConfigMap")


register(
    "k8s-job-backoff-env-immutable",
    title="db-migrate Job Failed: BackoffLimitExceeded",
    ticket="The release job db-migrate in shop is Failed with BackoffLimitExceeded and the deploy pipeline is blocked. Find out why every pod exits, correct the Job and run the migration to completion. "
           "Keep the image tag, the ConfigMap, restartPolicy: Never and a retry budget of at most 6.",
    setup=_setup_job,
    tasks=[
        ("diagnose", "Read the error the failed pods print",
         "kubectl get pods -n shop shows several Error pods; kubectl logs -n shop -l job-name=db-migrate", _j_diag),
        ("env", "The Job's pod template provides the DB_URL the migration needs from the ConfigMap",
         "The ConfigMap key is DATABASE_URL but the program reads DB_URL: add env DB_URL with valueFrom.configMapKeyRef (name migrate-config, key DATABASE_URL).", _j_env),
        ("recreated", "The Job is recreated with the corrected template (it cannot be patched in place)",
         "kubectl patch job fails with 'field is immutable': kubectl get job db-migrate -n shop -o yaml > job.yaml, edit it in the Manifest editor, kubectl delete job db-migrate -n shop, kubectl apply -f job.yaml.", _j_recreated),
        ("complete", "db-migrate is Complete with one successful pod",
         "kubectl get job db-migrate -n shop shows 1/1; kubectl logs job/db-migrate -n shop prints 'applied 1 migration'.", _j_complete),
    ],
    constraints=[_j_constraints],
    limitations=["A Job's pod outcome comes from the image contract: the migration image exits non-zero when DB_URL is missing and 0 otherwise. Retries use the Job's backoffLimit without the real exponential delay."],
)


# =========================================================================== 6. CronJob: suspended, wrong time, wrong image tag

REPORT_DEF = W.imgdef(0, entrypoint=["/app/report"], binaries=PUBLIC + ["/app/report"], batch={"exit": 0, "log": ["building nightly report", "report written"]},
                      mem_mb=60, log_start="report: starting")


def _setup_cron(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/report:2.4.0", REPORT_DEF, tags=("2.4.0", "2.3.1"), private=False)
    W.apply_yaml(state, """
apiVersion: v1
kind: ServiceAccount
metadata: {name: report-sa, namespace: shop}
---
apiVersion: batch/v1
kind: CronJob
metadata: {name: nightly-report, namespace: shop}
spec:
  schedule: "30 14 * * *"
  suspend: true
  concurrencyPolicy: Allow
  successfulJobsHistoryLimit: 3
  failedJobsHistoryLimit: 1
  jobTemplate:
    spec:
      backoffLimit: 2
      template:
        spec:
          serviceAccountName: report-sa
          restartPolicy: OnFailure
          containers:
          - name: report
            image: registry.fixitlab.local/shop/report:2.4.0-rc1
""")
    _facts(state)["cron_uid"] = obj(state, "CronJob", "shop", "nightly-report")["metadata"]["uid"]


def _cj(state):
    return obj(state, "CronJob", "shop", "nightly-report")


def _c_diag(state):
    return ok(audit_has(state, ("describe",), "CronJob", "nightly-report", "shop") or audit_has(state, ("describe",), "Job", "", "shop"),
              "Read the CronJob: kubectl describe cronjob nightly-report -n shop shows the schedule, Suspend and the image")


def _c_schedule(state):
    c = _cj(state)
    if c is None:
        return False, "the nightly-report CronJob does not exist"
    f = X.parse_cron(c["spec"].get("schedule", ""))
    if not f:
        return False, "the schedule does not parse"
    full = lambda s, lo, hi: s == set(range(lo, hi + 1))  # noqa: E731
    return ok(f[0] == {30} and f[1] == {2} and full(f[2], 1, 31) and full(f[3], 1, 12) and full(f[4], 0, 6),
              f"the report must run every night at 02:30 (minute 30, hour 2); the schedule is {c['spec'].get('schedule')!r}")


def _c_active(state):
    c = _cj(state)
    return ok(c is not None and not c["spec"].get("suspend"), "the CronJob is suspended: no scheduled run will ever start (spec.suspend: true)")


def _c_manual(state):
    if not (_c_schedule(state)[0] and _c_active(state)[0]):
        return False, "fix the schedule and the suspend flag first"
    c = _cj(state)
    for j in M.listing(state, "Job", "shop"):
        if (j["metadata"].get("annotations") or {}).get("cronjob.kubernetes.io/instantiate") == "manual" and (C.owner_ref(j) or {}).get("name") == "nightly-report" and _job_complete(j):
            return True, ""
    return False, ("prove the template works with a manual run that completes: kubectl create job test-run --from=cronjob/nightly-report -n shop "
                   "(a pod that cannot pull its image never completes)")


def _job_complete(j: dict) -> bool:
    return _cond(j, "Complete").get("status") == "True"


def _c_policy(state):
    if not _c_manual(state)[0]:
        return False, "the manual test run has not completed yet"
    c = _cj(state)
    return ok(c["spec"].get("concurrencyPolicy") == "Forbid", "two nightly runs must never overlap: set concurrencyPolicy: Forbid")


def _c_constraints(state):
    c = _cj(state)
    if c is None:
        return True, ""
    img = c["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"][0]["image"]
    if not img.startswith(f"{REG}/shop/report:"):
        return False, "the report image repository was changed: only the tag was wrong"
    if c["spec"]["jobTemplate"]["spec"]["template"]["spec"].get("serviceAccountName") != "report-sa":
        return False, "the CronJob must keep running as report-sa"
    if int(c["spec"].get("successfulJobsHistoryLimit", 3)) > 5 or int(c["spec"].get("failedJobsHistoryLimit", 1)) > 5:
        return False, "keep the job history limits small (5 or fewer)"
    return True, ""


register(
    "k8s-cronjob-suspended-wrong-image",
    title="nightly-report CronJob Never Runs at 02:30",
    ticket="The nightly-report CronJob in shop was paused during an incident and nobody resumed it; it is also scheduled for the wrong time (it should run at 02:30 every night), the release candidate image tag no longer exists, "
           "and overlapping runs must be prevented. Repair the CronJob and prove the job template works with a manual run.",
    setup=_setup_cron,
    tasks=[
        ("diagnose", "Read the CronJob's configuration (describe it)",
         "kubectl describe cronjob nightly-report -n shop and kubectl get cronjob -n shop.", _c_diag),
        ("schedule", "The schedule runs at 02:30 every night",
         "Fields are minute hour day-of-month month day-of-week: 30 2 * * *.", _c_schedule),
        ("active", "The CronJob is not suspended",
         "kubectl patch cronjob nightly-report -n shop -p '{\"spec\":{\"suspend\":false}}'", _c_active),
        ("manual", "A manual run created from the CronJob completes",
         "kubectl create job test-run --from=cronjob/nightly-report -n shop; the image tag 2.4.0-rc1 does not exist (kubectl describe pod shows ImagePullBackOff): use 2.4.0.", _c_manual),
        ("policy", "concurrencyPolicy is Forbid so runs never overlap",
         "kubectl patch cronjob nightly-report -n shop -p '{\"spec\":{\"concurrencyPolicy\":\"Forbid\"}}'", _c_policy),
    ],
    constraints=[_c_constraints],
    limitations=["Cron schedules are evaluated against the lab clock, which only advances when something is changed, so a scheduled run may only appear after a later command; use `kubectl create job --from=cronjob/NAME` to run one immediately. Time zones are not modelled (UTC)."],
)


# =========================================================================== 7. CoreDNS: bad Corefile, wrong zone, dead upstream

COREFILE_BROKEN = """.:53 {
    errors
    health
    kubernetes cluster.locall in-addr.arpa ip6.arpa {
       pods insecure
       fallthrough in-addr.arpa ip6.arpa
    }
    forwad . 10.255.0.53
    cache 30
    loop
    reload
}
"""


def _setup_coredns(state: dict) -> None:
    state["lab_ns"] = "kube-system"
    shop_world(state)
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: Deployment
metadata: {name: api, namespace: shop, labels: {app: api}}
spec:
  replicas: 1
  selector: {matchLabels: {app: api}}
  template:
    metadata: {labels: {app: api}}
    spec:
      containers:
      - {name: api, image: "docker.io/library/nginx:1.25", ports: [{name: http, containerPort: 80}]}
""" + _svc("api", "shop", "api", 80, 80))
    state["external_hosts"] = {"10.30.0.7": {"ports": [80, 443], "banner": "partner-api ok", "bodies": {"/status": "partner-api ok"}}}
    state["public_dns"] = {"api.partner.example": "10.30.0.7"}
    W.apply_yaml(state, "apiVersion: v1\nkind: ConfigMap\nmetadata: {name: coredns, namespace: kube-system}\ndata:\n  Corefile: |\n" + "".join("    " + l + "\n" for l in COREFILE_BROKEN.splitlines()))
    # the last `kubectl rollout restart coredns` made both pods read the broken file
    for key, p in list(M.objs(state, "Pod").items()):
        if M.ns_of(p) == "kube-system" and M.labels_of(p).get("k8s-app") == "kube-dns":
            del M.objs(state, "Pod")[key]
    C.reconcile(state)


def _cd_diag(state):
    return ok(audit_has(state, ("logs", "describe"), "Pod", "coredns-", "kube-system"),
              "Cluster DNS is down: look at the CoreDNS pods in kube-system (kubectl logs -n kube-system -l k8s-app=kube-dns) for the parse error")


def _cd_running(state):
    return dep_healthy(state, "kube-system", "coredns", 2)


def _cd_cluster(state):
    if not _cd_running(state)[0]:
        return False, "CoreDNS is not running yet, so no name resolves"
    tb = toolbox_pod(state, "shop")
    if tb is None:
        return False, "the toolbox pod in shop is not running"
    ok_, why = N.dns_ok(state, tb)
    if not ok_:
        return False, why
    hit = N.dns_lookup(state, "api.shop", "shop")
    return ok(hit is not None, "CoreDNS is up but answers NXDOMAIN for api.shop: the kubernetes plugin must serve the cluster domain cluster.local (kubectl get cm coredns -n kube-system -o yaml)")


def _cd_external(state):
    if not _cd_cluster(state)[0]:
        return False, "cluster names do not resolve yet"
    tb = toolbox_pod(state, "shop")
    if N.dns_lookup(state, "api.partner.example", "shop") is None:
        ups = N.corefile_upstreams(N.corefile(state))
        return False, f"api.partner.example does not resolve: the forward upstream {', '.join(ups) or '(none)'} does not answer (a node's /etc/resolv.conf resolver does)"
    return reach(state, "shop", "http://api.partner.example/status", 200, "partner-api ok")


def _cd_constraints(state):
    d = obj(state, "Deployment", "kube-system", "coredns")
    if d is None or int(d["spec"].get("replicas", 1)) != 2 or d["spec"]["template"]["spec"]["containers"][0]["image"] != "registry.k8s.io/coredns/coredns:v1.11.1":
        return False, "the CoreDNS Deployment (2 replicas, image v1.11.1) must not be changed: the fault is in its configuration"
    text = N.corefile(state)
    for plugin in ("errors", "health", "cache", "reload", "loop"):
        if not re.search(rf"^\s*{plugin}\b", text, re.M):
            return False, f"the {plugin} plugin was removed from the Corefile"
    if "cluster.local" not in N.corefile_zones(text):
        return False, "the kubernetes plugin must serve cluster.local"
    if re.search(r"^\s*hosts\b", text, re.M):
        return False, "static `hosts` entries hide a broken resolver instead of repairing it"
    svc = obj(state, "Service", "kube-system", "kube-dns")
    return ok(svc is not None and svc["spec"].get("clusterIP") == "10.96.0.10", "the kube-dns Service must keep ClusterIP 10.96.0.10")


register(
    "k8s-coredns-corefile-broken",
    title="Cluster DNS Down After a CoreDNS Config Change",
    ticket="After someone edited the CoreDNS ConfigMap and restarted CoreDNS, nothing in the cluster resolves names any more. Restore cluster DNS in stages: CoreDNS must run, service names like api.shop must resolve, "
           "and external names (api.partner.example, a partner API) must resolve through the upstream resolver. Do not scale CoreDNS, swap its image, add static hosts or drop plugins.",
    setup=_setup_coredns,
    tasks=[
        ("diagnose", "Read what the CoreDNS pods say (logs or describe)",
         "kubectl get pods -n kube-system -l k8s-app=kube-dns; kubectl logs -n kube-system -l k8s-app=kube-dns shows the Corefile parse error.", _cd_diag),
        ("running", "Both CoreDNS pods are Running and Ready",
         "The Corefile has an unknown directive. kubectl edit is not available: kubectl get cm coredns -n kube-system -o yaml > cf.yaml, fix it in the Manifest editor, kubectl apply -f cf.yaml.", _cd_running),
        ("cluster", "Service names resolve inside the cluster (nslookup api.shop works)",
         "The kubernetes plugin is configured for a zone that is not cluster.local: kubectl exec -n shop deploy/toolbox -- nslookup api.shop", _cd_cluster),
        ("external", "External names resolve through the upstream and the partner API answers",
         "The forward plugin points at a resolver that does not exist. A node's own /etc/resolv.conf resolver is the normal upstream: forward . /etc/resolv.conf", _cd_external),
    ],
    constraints=[_cd_constraints],
    limitations=["CoreDNS is modelled by its Corefile: syntax (unknown directives, braces, forward arguments), the kubernetes zone and the forward upstream decide what resolves. Plugin behaviour beyond that (cache TTLs, rewrite, templates) is not modelled, "
                 "and the reload plugin is modelled as re-reading the ConfigMap immediately."],
)


# =========================================================================== 8. Service without selector: Endpoints name and port

BILLING_DEF = W.imgdef(8083, entrypoint=["/app/billing"], binaries=PUBLIC + ["/app/billing", "curl"], endpoints={"/": 200, "/healthz": 200, "/invoices": 200},
                       bodies={"/invoices": '[{"id":"INV-1042","total":199.0}]', "/healthz": "billing ok"}, env_connect={"DB_HOST": 5432}, mem_mb=90, startup_seconds=2,
                       log_start="billing listening on :8083")


def _setup_ext(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/billing:5.2", BILLING_DEF, tags=("5.2",), private=False)
    state["external_hosts"] = {"10.20.0.15": {"ports": [5432], "banner": "PostgreSQL 16.2 accepting connections"}}
    W.apply_yaml(state, """
apiVersion: v1
kind: Service
metadata: {name: billing-db, namespace: shop}
spec:
  ports: [{name: pg, port: 5432, targetPort: 5432}]
---
apiVersion: v1
kind: Endpoints
metadata: {name: billing-database, namespace: shop}
subsets:
- addresses: [{ip: 10.20.0.15}]
  ports: [{name: pg, port: 5433}]
---
apiVersion: apps/v1
kind: Deployment
metadata: {name: billing, namespace: shop, labels: {app: billing}}
spec:
  replicas: 2
  selector: {matchLabels: {app: billing}}
  template:
    metadata: {labels: {app: billing}}
    spec:
      containers:
      - name: billing
        image: registry.fixitlab.local/shop/billing:5.2
        ports: [{name: http, containerPort: 8083}]
        env: [{name: DB_HOST, value: billing-db.shop}]
""" + _svc("billing", "shop", "billing", 8083, 8083))


def _e_diag(state):
    return ok(audit_has(state, ("describe",), "Service", "billing-db", "shop") or audit_has(state, ("logs",), "Pod", "billing-", "shop")
              or audit_has(state, ("list", "get"), "Endpoints", "", "shop"),
              "Check what the Service points at: kubectl describe svc billing-db -n shop (Endpoints: <none>) and kubectl get endpoints -n shop")


def _e_endpoints(state):
    ep = obj(state, "Endpoints", "shop", "billing-db")
    if ep is None:
        return False, "there is no Endpoints object named billing-db: a Service without a selector uses the Endpoints object with exactly its own name (kubectl get endpoints -n shop)"
    ips = [a.get("ip") for s in ep.get("subsets") or [] for a in s.get("addresses") or []]
    return ok(ips == ["10.20.0.15"], f"the Endpoints billing-db must point at the database VM 10.20.0.15 (it has {ips})")


def _e_port(state):
    if not _e_endpoints(state)[0]:
        return False, "the Endpoints object is not right yet"
    tb = toolbox_pod(state, "shop")
    if tb is None:
        return False, "the toolbox pod is not running"
    ok_, out = X._tcp(state, tb, "billing-db.shop", 5432)
    return ok(ok_, "billing-db.shop:5432 is not reachable: the Endpoints port name must match the Service port name (pg) and the number must be the port the database really listens on (5432)")


def _e_app(state):
    if not _e_port(state)[0]:
        return False, "the database is not reachable through the Service yet"
    ok_, why = dep_healthy(state, "shop", "billing", 2)
    if not ok_:
        return False, why
    return reach(state, "shop", "http://billing.shop:8083/invoices", 200, "INV-1042")


def _e_constraints(state):
    a = unchanged(state, "Service", "shop", "billing-db", "the billing-db Service")
    if not a[0]:
        return False, "the billing-db Service was changed: it must stay a selector-less Service on port 5432 (the database is a VM, not a pod)"
    svc = obj(state, "Service", "shop", "billing-db")
    if svc["spec"].get("selector"):
        return False, "billing-db must not select pods"
    for ep in M.listing(state, "Endpoints", "shop"):
        if M.name_of(ep) in ("billing-db", "billing-database"):
            for s in ep.get("subsets") or []:
                for ad in s.get("addresses") or []:
                    if ad.get("ip") != "10.20.0.15":
                        return False, "an Endpoints address other than the database VM was added"
    return True, ""


register(
    "k8s-external-endpoints-mismatch",
    title="billing Cannot Reach Its Database Through the billing-db Service",
    ticket="The billing app in shop crash-loops because it cannot connect to billing-db.shop:5432. The database is a VM outside the cluster at 10.20.0.15 (it listens on 5432), exposed to pods through a Service "
           "without a selector and an Endpoints object. Repair the wiring; keep the Service as it is.",
    setup=_setup_ext,
    tasks=[
        ("diagnose", "Look at the Service and its endpoints (describe it, or list endpoints)",
         "kubectl describe svc billing-db -n shop shows Endpoints: <none>; kubectl get endpoints -n shop.", _e_diag),
        ("endpoints", "An Endpoints object named exactly billing-db points at the database VM",
         "The existing object is named billing-database: names must match. kubectl get endpoints billing-database -n shop -o yaml, then create billing-db with the same address.", _e_endpoints),
        ("port", "billing-db.shop:5432 is reachable from a pod",
         "The Endpoints port is 5433 and must be named pg like the Service port: kubectl exec -n shop deploy/toolbox -- nc -zv billing-db.shop 5432", _e_port),
        ("app", "billing is Ready on both replicas and /invoices answers 200",
         "kubectl get pods -n shop; kubectl exec -n shop deploy/toolbox -- curl -s http://billing.shop:8083/invoices", _e_app),
    ],
    constraints=[_e_constraints],
    limitations=["The external database is a modelled host (an address with the ports it accepts); connectivity from pods follows Service, Endpoints and NetworkPolicy rules, but no real database protocol is spoken."],
)
