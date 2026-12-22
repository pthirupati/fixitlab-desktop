"""Cluster-operations labs: a stuck rollout, a node drain that refuses to finish, and a node that went NotReady."""

from __future__ import annotations

from . import k8s_ctl as C
from . import k8s_describe as D
from . import k8s_model as M
from . import k8s_net as N
from . import k8s_world as W
from .k8s_labs import (audit_has, container, dep_healthy, obj, ok, pods_of, reach, register, shop_world, tpl_spec, unchanged)
from .k8s_labs_workloads import PUBLIC, REG, _svc

# =========================================================================== 14. stuck rollout

CHECKOUT_DEF = W.imgdef(8088, entrypoint=["/app/checkout"], binaries=PUBLIC + ["/app/checkout", "curl"],
                        endpoints={"/": 200, "/healthz": 200, "/ready": 200, "/cart": 200}, bodies={"/": "checkout 3.0.4", "/cart": "cart v3.0.4"},
                        mem_mb=90, startup_seconds=3, log_start="checkout 3.0.4 listening on :8088")


def _checkout_dep(tag: str) -> str:
    return f"""
apiVersion: apps/v1
kind: Deployment
metadata:
  name: checkout
  namespace: shop
  labels: {{app: checkout}}
  annotations: {{kubernetes.io/change-cause: "deploy checkout {tag}"}}
spec:
  replicas: 4
  progressDeadlineSeconds: 120
  strategy:
    type: RollingUpdate
    rollingUpdate: {{maxSurge: 1, maxUnavailable: 0}}
  selector: {{matchLabels: {{app: checkout}}}}
  template:
    metadata: {{labels: {{app: checkout}}}}
    spec:
      containers:
      - name: checkout
        image: {REG}/shop/checkout:{tag}
        ports: [{{name: http, containerPort: 8088}}]
        readinessProbe: {{httpGet: {{path: /ready, port: http}}, periodSeconds: 5}}
        livenessProbe: {{httpGet: {{path: /healthz, port: http}}, initialDelaySeconds: 10, periodSeconds: 10}}
        resources: {{requests: {{cpu: 100m, memory: 96Mi}}, limits: {{memory: 192Mi}}}}
"""


def _setup_rollout(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/checkout:3.0.4", CHECKOUT_DEF, tags=("3.0.4", "3.1.0"), private=False)
    state["registry"][REG]["repos"]["shop/checkout"]["tags"]["3.1.0"] = {
        "endpoints": {"/": 200, "/livez": 200, "/readyz": 200, "/cart": 200}, "bodies": {"/": "checkout 3.1.0", "/cart": "cart v3.1.0"},
        "log_start": "checkout 3.1.0 listening on :8088 (health endpoints are now /livez and /readyz)"}
    W.apply_yaml(state, _checkout_dep("3.0.4") + _svc("checkout", "shop", "checkout", 80, "http"))
    C.reconcile(state)
    W.apply_yaml(state, _checkout_dep("3.1.0"))


def _ro_diag(state):
    return ok(audit_has(state, ("rollout-status", "rollout-history", "describe"), "Deployment", "checkout")
              or audit_has(state, ("describe", "logs"), "Pod", "checkout-"),
              "Look at the rollout first: kubectl rollout status deployment/checkout -n shop, or describe the Deployment / a new pod")


def _ro_template(state):
    c = container(state, "shop", "checkout")
    _, _, defn = M.lookup_image(state, c["image"])
    if not defn:
        return False, f"image {c['image']} does not exist"
    for kind in ("readinessProbe", "livenessProbe"):
        p = c.get(kind)
        if not p:
            return False, f"the {kind} was removed: fix it, do not delete it"
        good, why = C.probe_check(defn, c, p, "10.0.0.1")
        if not good:
            return False, f"the new pod template's {kind} fails against image {c['image']}: {why}"
    return True, ""


def _ro_complete(state):
    if not _ro_template(state)[0]:
        return False, "the pod template still has probes that fail on its image"
    ok_, why = dep_healthy(state, "shop", "checkout", 4)
    if not ok_:
        return ok_, why
    st = obj(state, "Deployment", "shop", "checkout")["status"]
    prog = next((c for c in st.get("conditions") or [] if c["type"] == "Progressing"), {})
    return ok(prog.get("reason") == "NewReplicaSetAvailable", "the rollout has not completed (kubectl rollout status deployment/checkout -n shop)")


def _ro_serve(state):
    if not _ro_complete(state)[0]:
        return False, "the rollout is not complete yet"
    return reach(state, "shop", "http://checkout.shop/cart", 200, "cart v3")


def _ro_constraints(state):
    d = obj(state, "Deployment", "shop", "checkout")
    ru = (d["spec"].get("strategy") or {})
    if ru.get("type") != "RollingUpdate":
        return False, "the strategy was changed to Recreate: that takes the whole service down during the fix"
    if M.parse_mem("1") and int(((ru.get("rollingUpdate") or {}).get("maxUnavailable", 0)) or 0) > 1:
        return False, "maxUnavailable was raised above 1: the fix must not risk the whole service"
    if state.get("lowwater", {}).get("shop/checkout", 4) < 3:
        return False, "fewer than 3 checkout replicas were ready at some point during the fix: customers saw an outage"
    return ok(int(d["spec"].get("replicas", 1)) == 4, "checkout must keep 4 replicas")


register(
    "k8s-rollout-stuck-maxunavailable",
    title="checkout Rollout Is Stuck: New Pods Never Become Ready",
    ticket="The 3.1.0 release of checkout (4 replicas, maxSurge 1, maxUnavailable 0) has been rolling for ten minutes: one new pod is crash-looping and the old pods still serve. "
           "Either roll back or fix forward, but customers must never lose capacity (at least 3 replicas ready throughout) and the rollout must end complete.",
    setup=_setup_rollout,
    tasks=[
        ("diagnose", "Inspect the stuck rollout (rollout status, describe the Deployment or a new pod)",
         "kubectl rollout status deployment/checkout -n shop, kubectl get rs -n shop, kubectl describe pod on the new pod.", _ro_diag),
        ("template", "The pod template in use passes its own health probes",
         "Release 3.1.0 renamed its health endpoints to /livez and /readyz. Either update the probes or go back to the previous revision (kubectl rollout undo deployment/checkout).", _ro_template),
        ("complete", "The rollout is complete: 4 of 4 replicas updated, Ready and available",
         "kubectl rollout status deployment/checkout -n shop should say 'successfully rolled out'.", _ro_complete),
        ("serve", "http://checkout.shop/cart answers 200",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://checkout.shop/cart", _ro_serve),
    ],
    constraints=[_ro_constraints, lambda s: unchanged(s, "Service", "shop", "checkout", "the checkout Service")],
    limitations=["progressDeadlineSeconds is treated as already exceeded for a rollout that cannot make progress; image behaviour comes from a per-tag contract (health paths, port)."],
)


# =========================================================================== 15. node drain blocked

def _setup_drain(state: dict) -> None:
    shop_world(state)
    W.ensure_namespace(state, "monitoring")
    W.add_image(state, f"{REG}/shop/svc:1.0", W.imgdef(8089, entrypoint=["/app/svc"], binaries=PUBLIC + ["/app/svc", "curl"], endpoints={"/": 200, "/healthz": 200},
                                                          bodies={"/": "ok"}, mem_mb=40), tags=("1.0",), private=False)
    W.add_image(state, f"{REG}/ops/node-exporter:1.8", W.imgdef(9100, entrypoint=["/bin/node_exporter"], binaries=PUBLIC + ["/bin/node_exporter"], endpoints={"/metrics": 200}, mem_mb=30), tags=("1.8",), private=False)
    for n in ("worker-1", "worker-3"):
        M.get(state, "Node", "", n)["spec"]["unschedulable"] = True
    C.reconcile(state)

    def dep(name: str, replicas: int, extra: str = "") -> str:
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
        image: {REG}/shop/svc:1.0
        ports: [{{containerPort: 8089}}]
        resources: {{requests: {{cpu: 200m, memory: 128Mi}}}}
{extra}"""
    reports_extra = """        volumeMounts: [{name: scratch, mountPath: /scratch}]
      volumes: [{name: scratch, emptyDir: {}}]
"""
    W.apply_yaml(state, dep("web", 2) + dep("cache", 2) + dep("reports", 2, reports_extra) + _svc("web", "shop", "web", 80, 8089) + _svc("cache", "shop", "cache", 80, 8089)
                 + """---
apiVersion: policy/v1
kind: PodDisruptionBudget
metadata: {name: cache-pdb, namespace: shop}
spec:
  minAvailable: 2
  selector: {matchLabels: {app: cache}}
---
apiVersion: apps/v1
kind: DaemonSet
metadata: {name: node-exporter, namespace: monitoring, labels: {app: node-exporter}}
spec:
  selector: {matchLabels: {app: node-exporter}}
  template:
    metadata: {labels: {app: node-exporter}}
    spec:
      tolerations: [{operator: Exists}]
      containers:
      - {name: node-exporter, image: "registry.fixitlab.local/ops/node-exporter:1.8", ports: [{containerPort: 9100}]}
""")
    C.reconcile(state)
    for n in ("worker-1", "worker-3"):
        M.get(state, "Node", "", n)["spec"].pop("unschedulable", None)


def _non_ds_on(state: dict, node: str) -> list[dict]:
    return [p for p in M.objs(state, "Pod").values() if p["spec"].get("nodeName") == node and (C.owner_ref(p) or {}).get("kind") != "DaemonSet"]


def _dr_drained(state):
    left = _non_ds_on(state, "worker-2")
    return ok(not left, f"{len(left)} workload pod(s) still run on worker-2 (kubectl get pods -A -o wide --field-selector spec.nodeName=worker-2)")


def _dr_healthy(state):
    if not _dr_drained(state)[0]:
        return False, "worker-2 still hosts workloads"
    for name in ("web", "cache", "reports"):
        ok_, why = dep_healthy(state, "shop", name)
        if not ok_:
            return ok_, why
    pdb = obj(state, "PodDisruptionBudget", "shop", "cache-pdb")
    return ok(pdb is not None and int(pdb["status"].get("currentHealthy", 0)) >= int(pdb["spec"].get("minAvailable", 2)), "the cache is below its PodDisruptionBudget")


def _dr_back(state):
    for prev in (_dr_drained, _dr_healthy):
        if not prev(state)[0]:
            return False, "worker-2 must be drained and every workload healthy first"
    if not audit_has(state, ("patch",), "Node", "worker-2"):
        return False, "worker-2 was never cordoned or drained in this lab"
    node = obj(state, "Node", "", "worker-2")
    if node["spec"].get("unschedulable"):
        return False, "worker-2 is still cordoned: after maintenance it must accept pods again (kubectl uncordon worker-2)"
    ds = [p for p in M.objs(state, "Pod").values() if p["spec"].get("nodeName") == "worker-2" and (C.owner_ref(p) or {}).get("kind") == "DaemonSet"]
    return ok(bool(ds), "the node-exporter DaemonSet pod no longer runs on worker-2")


def _dr_constraints(state):
    ok_, why = unchanged(state, "PodDisruptionBudget", "shop", "cache-pdb", "the cache PodDisruptionBudget")
    if not ok_:
        return False, "the PodDisruptionBudget was changed or deleted: it protects the cache, make the drain respect it instead"
    for n in ("worker-1", "worker-3", "cp-1"):
        node = obj(state, "Node", "", n)
        if node is None or node["spec"].get("unschedulable"):
            return False, f"node {n} was cordoned or removed: only worker-2 is in maintenance"
    if state.get("lowwater", {}).get("shop/cache", 2) < 2:
        return False, "the cache dropped below 2 ready replicas during the drain: that violates its PodDisruptionBudget"
    return ok(obj(state, "Node", "", "worker-2") is not None, "worker-2 was deleted instead of drained")


register(
    "k8s-node-drain-blocked",
    title="Drain of worker-2 Refuses to Finish",
    ticket="worker-2 needs kernel patching. kubectl drain worker-2 fails and the node stays cordoned. Drain it correctly (a DaemonSet pod, a pod with emptyDir data and the cache's "
           "PodDisruptionBudget are in the way), keep every service healthy and the cache above its PodDisruptionBudget, then return worker-2 to service.",
    setup=_setup_drain,
    tasks=[
        ("drained", "worker-2 runs no workload pods (only DaemonSet pods remain)",
         "kubectl drain worker-2 --ignore-daemonsets --delete-emptydir-data. The cache eviction is refused by its PodDisruptionBudget (minAvailable 2 of 2): add capacity first (scale cache to 3), do not weaken the budget.", _dr_drained),
        ("healthy", "web, cache and reports are fully available on the other nodes and the cache respects its budget",
         "kubectl get pods -n shop -o wide and kubectl get pdb -n shop", _dr_healthy),
        ("service", "worker-2 is back in service: uncordoned, running its DaemonSet pod, after a real drain",
         "After the maintenance step: kubectl uncordon worker-2", _dr_back),
    ],
    constraints=[_dr_constraints],
    limitations=["Eviction honours PodDisruptionBudgets and drain's safety flags; the 'maintenance' itself is not simulated and there is no real kernel to patch. Drain reports a timeout instead of retrying for minutes."],
)


# =========================================================================== 16. node NotReady (kubelet / runtime)

API_SMALL = W.imgdef(8091, entrypoint=["/app/orders-api"], binaries=PUBLIC + ["/app/orders-api", "curl"], endpoints={"/": 200, "/healthz": 200},
                     bodies={"/": "orders-api"}, mem_mb=50, log_start="orders-api ready")


def _setup_notready(state: dict) -> None:
    shop_world(state)
    W.add_image(state, f"{REG}/shop/orders-api:1.0", API_SMALL, tags=("1.0",), private=False)
    W.apply_yaml(state, """
apiVersion: apps/v1
kind: Deployment
metadata: {name: orders-api, namespace: shop, labels: {app: orders-api}}
spec:
  replicas: 3
  selector: {matchLabels: {app: orders-api}}
  template:
    metadata: {labels: {app: orders-api}}
    spec:
      containers:
      - name: orders-api
        image: registry.fixitlab.local/shop/orders-api:1.0
        ports: [{containerPort: 8091}]
        resources: {requests: {cpu: 200m, memory: 128Mi}}
---
apiVersion: apps/v1
kind: DaemonSet
metadata: {name: node-agent, namespace: kube-system, labels: {app: node-agent}}
spec:
  selector: {matchLabels: {app: node-agent}}
  template:
    metadata: {labels: {app: node-agent}}
    spec:
      tolerations: [{operator: Exists}]
      containers:
      - {name: agent, image: "registry.fixitlab.local/shop/orders-api:1.0"}
""" + _svc("orders-api", "shop", "orders-api", 80, 8091))
    C.reconcile(state)
    # worker-3: the container runtime died (OOM kill of containerd), then the kubelet lost its socket
    node = M.get(state, "Node", "", "worker-3")
    node["_host"] = {
        "units": {"containerd": {"active": False, "state": "inactive (dead)", "process": "ExecStart=/usr/bin/containerd (code=killed, signal=KILL)"},
                  "kubelet": {"active": False, "state": "failed (Result: exit-code)", "process": "ExecStart=/usr/bin/kubelet (code=exited, status=1/FAILURE)"}},
        "blockers": {"kubelet": {"needs": "containerd"}},
        "journal": {"containerd": {"inactive": ["containerd[812]: time=\"2026-10-21T08:41:07Z\" level=info msg=\"Stop CRI service\"",
                                                "kernel: Out of memory: Killed process 812 (containerd) total-vm:2210560kB",
                                                "systemd[1]: containerd.service: Main process exited, code=killed, status=9/KILL",
                                                "systemd[1]: containerd.service: Failed with result 'signal'."],
                                   "active": ["systemd[1]: Started containerd container runtime."]},
                    "kubelet": {"inactive": ["kubelet[1190]: E1021 08:41:09 run.go:74] \"command failed\" err=\"failed to run Kubelet: validate service connection: "
                                             "validate CRI v1 runtime API for endpoint \\\"unix:///run/containerd/containerd.sock\\\": rpc error: code = Unavailable desc = "
                                             "connection error: desc = \\\"transport: Error while dialing: dial unix /run/containerd/containerd.sock: connect: no such file or directory\\\"\"",
                                             "systemd[1]: kubelet.service: Failed with result 'exit-code'."],
                                "active": ["systemd[1]: Started kubelet: The Kubernetes Node Agent."]}},
    }
    C.reconcile(state)


def _nr_runtime(state):
    n = obj(state, "Node", "", "worker-3")
    if n is None:
        return False, "node worker-3 was deleted: repair it instead"
    return ok(n["_host"]["units"]["containerd"].get("active"), "containerd is not running on worker-3 (ssh worker-3 systemctl status containerd): the kubelet cannot start without its runtime")


def _nr_ready(state):
    if not _nr_runtime(state)[0]:
        return False, "the container runtime is still down on worker-3"
    n = obj(state, "Node", "", "worker-3")
    if not n["_host"]["units"]["kubelet"].get("active"):
        return False, "the kubelet is not running on worker-3 (ssh worker-3 systemctl status kubelet)"
    return ok(A_ready(n), "worker-3 is still NotReady")


def A_ready(n: dict) -> bool:
    from . import k8s_api as A
    return bool(A.node_ready(n))


def _nr_clean(state):
    if not _nr_ready(state)[0]:
        return False, "worker-3 is not Ready yet"
    stuck = [M.name_of(p) for p in M.objs(state, "Pod").values() if C.is_terminating(p)]
    if stuck:
        return False, f"pods are still stuck Terminating: {', '.join(stuck[:3])}"
    if obj(state, "Node", "", "worker-3")["spec"].get("unschedulable"):
        return False, "worker-3 is still cordoned"
    return dep_healthy(state, "shop", "orders-api", 3)


def _nr_serve(state):
    if not _nr_clean(state)[0]:
        return False, "the cluster has not recovered yet"
    return reach(state, "shop", "http://orders-api.shop/", 200, "orders-api")


def _nr_constraints(state):
    for n in ("worker-1", "worker-2", "cp-1"):
        node = obj(state, "Node", "", n)
        if node is None or node["spec"].get("unschedulable"):
            return False, f"node {n} was cordoned or removed: it was healthy"
    return ok(int(obj(state, "Deployment", "shop", "orders-api")["spec"].get("replicas", 1)) == 3, "orders-api must keep 3 replicas")


register(
    "k8s-node-notready-kubelet",
    title="worker-3 Is NotReady and Its Pods Are Stuck Terminating",
    ticket="worker-3 went NotReady overnight. Its pods are stuck in Terminating and replacements run elsewhere. Find out why the node stopped reporting, repair the node itself "
           "(you can ssh to it: systemctl, journalctl), and leave the cluster clean: node Ready, nothing stuck, orders-api healthy.",
    setup=_setup_notready,
    tasks=[
        ("runtime", "The container runtime (containerd) is running on worker-3",
         "kubectl describe node worker-3 shows the kubelet stopped posting status. ssh worker-3 systemctl status kubelet and journalctl -u kubelet say it cannot reach containerd: start containerd first.", _nr_runtime),
        ("ready", "The kubelet runs again and worker-3 reports Ready",
         "ssh worker-3 systemctl restart kubelet (it refuses to start while containerd is down), then kubectl get nodes.", _nr_ready),
        ("clean", "No pod is stuck Terminating, worker-3 is schedulable and orders-api has 3 healthy replicas",
         "The node's kubelet finishes the pending deletions once it is back. kubectl get pods -A shows nothing in Terminating.", _nr_clean),
        ("serve", "http://orders-api.shop/ answers 200",
         "kubectl exec -n shop deploy/toolbox -- curl -s http://orders-api.shop/", _nr_serve),
    ],
    constraints=[_nr_constraints],
    limitations=["Node hosts are modelled only as the kubelet and containerd units reachable with `ssh <node> systemctl|journalctl`; there is no shell, disk or network on the node."],
)
