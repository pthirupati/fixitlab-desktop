"""Graded Kubernetes labs whose nodes are VMware virtual machines: one step happens in the VMware console.

`state["vm_nodes"]` names the nodes that are VMs; `k8s_engine._sync_vm_nodes` folds power on / off / reset from the VMware
console into the cluster, so kubectl, the Kubernetes console and the grader all see the same nodes. No kubectl command
can do what the hypervisor step does.
"""
from __future__ import annotations

from . import k8s_ctl as C
from . import k8s_model as M
from . import k8s_world as W
from .k8s_labs import dep_healthy, obj, ok, register

REG = "registry.fixitlab.local"
LIMITS = ["The VMware step is modelled as power on and reset of a named virtual machine; a joining node needs no kubeadm join here."]


def _image(state: dict, name: str, port: int) -> str:
    W.add_image(state, f"{REG}/{name}:1.0", W.imgdef(port, entrypoint=["/app/svc"], binaries=W.PUBLIC_BINARIES + ["/app/svc", "curl"],
                                                       endpoints={"/": 200, "/healthz": 200}, bodies={"/": "ok"}, mem_mb=60), tags=("1.0",), private=False)
    return f"{REG}/{name}:1.0"


def _remove_node(state: dict, name: str) -> None:
    M.objs(state, "Node").pop(M.key("Node", "", name), None)
    for key, pod in list(M.objs(state, "Pod").items()):
        if pod["spec"].get("nodeName") == name:
            del M.objs(state, "Pod")[key]


def _app(name: str, image: str, replicas: int, port: int, cpu: str, extra: str = "") -> str:
    return f"""---
apiVersion: apps/v1
kind: Deployment
metadata: {{name: {name}, namespace: default, labels: {{app: {name}}}}}
spec:
  replicas: {replicas}
  selector: {{matchLabels: {{app: {name}}}}}
  template:
    metadata: {{labels: {{app: {name}}}}}
    spec:
{extra}      containers:
      - name: {name}
        image: {image}
        ports: [{{containerPort: {port}}}]
        resources: {{requests: {{cpu: {cpu}, memory: 128Mi}}}}
---
apiVersion: v1
kind: Service
metadata: {{name: {name}, namespace: default}}
spec:
  selector: {{app: {name}}}
  ports: [{{port: 80, targetPort: {port}}}]
"""


def _control_plane_kept(state: dict) -> tuple[bool, str]:
    node = obj(state, "Node", "", "cp-1")
    taints = (node or {}).get("spec", {}).get("taints") or []
    return ok(any(t["key"] == "node-role.kubernetes.io/control-plane" for t in taints),
              "the control plane was opened to application pods: that was not part of the ticket")


def _node_ready(name: str):
    def pred(state: dict) -> tuple[bool, str]:
        from . import k8s_api as A
        node = obj(state, "Node", "", name)
        if node is None:
            return False, f"there is no node {name} in the cluster yet"
        return ok(A.node_ready(node), f"node {name} is not Ready (kubectl describe node {name})")
    return pred


def _healthy(name: str, replicas: int, *first):
    def pred(state: dict) -> tuple[bool, str]:
        for prev in first:
            done, why = prev(state)
            if not done:
                return False, why
        return dep_healthy(state, "default", name, replicas)
    return pred


def _request_kept(name: str, cpu: str):
    def pred(state: dict) -> tuple[bool, str]:
        d = obj(state, "Deployment", "default", name)
        if d is None:
            return False, f"deployment {name} was deleted"
        req = (d["spec"]["template"]["spec"]["containers"][0].get("resources") or {}).get("requests") or {}
        return ok(M.parse_cpu(req.get("cpu")) == M.parse_cpu(cpu), f"the CPU request of {name} was changed: add capacity instead of shrinking the workload")
    return pred


# --------------------------------------------------------------------------- hung worker VM

def _setup_reset(state: dict) -> None:
    _remove_node(state, "worker-3")
    image = _image(state, "shop/payments", 8080)
    one_per_node = """      affinity:
        podAntiAffinity:
          requiredDuringSchedulingIgnoredDuringExecution:
          - {labelSelector: {matchLabels: {app: payments}}, topologyKey: kubernetes.io/hostname}
"""
    W.apply_yaml(state, _app("payments", image, 2, 8080, "100m", one_per_node))
    C.reconcile(state)
    M.get(state, "Node", "", "worker-1")["_host"]["hung"] = True
    state["vm_nodes"] = {"worker-1": {"idx": 1}}


register(
    "k8s-node-notready-vmware-reset",
    title="Worker Node NotReady: Reset its VM",
    ticket="worker-1 is NotReady and one payments pod cannot be scheduled. The node is the VMware virtual machine k8s-worker-1 and its guest is hung.",
    setup=_setup_reset,
    tasks=[
        ("node", "worker-1 is Ready again", "kubectl describe node worker-1, then reset the VM k8s-worker-1 in the VMware console.", _node_ready("worker-1")),
        ("pods", "Both payments replicas are running and ready", "kubectl get pods -o wide", _healthy("payments", 2, _node_ready("worker-1"))),
    ],
    constraints=[_control_plane_kept, _request_kept("payments", "100m")],
    limitations=LIMITS,
)


# --------------------------------------------------------------------------- out of capacity

def _setup_capacity(state: dict) -> None:
    _remove_node(state, "worker-2")
    _remove_node(state, "worker-3")
    W.add_metrics_server(state)
    C.reconcile(state)
    image = _image(state, "shop/web", 8080)
    W.apply_yaml(state, _app("web", image, 2, 8080, "1500m") + """---
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata: {name: web, namespace: default}
spec:
  scaleTargetRef: {apiVersion: apps/v1, kind: Deployment, name: web}
  minReplicas: 2
  maxReplicas: 6
  metrics:
  - {type: Resource, resource: {name: cpu, target: {type: Utilization, averageUtilization: 50}}}
""")
    W.set_load(state, "default", "Deployment", "web", cpu_m=2550)
    state["vm_nodes"] = {"worker-2": {"idx": 2}}


register(
    "k8s-hpa-needs-new-node-vmware",
    title="The Autoscaler Wants More Pods than the Cluster Can Hold",
    ticket="The web HorizontalPodAutoscaler asks for 4 replicas but only 2 run. A second worker VM, k8s-worker-2, is powered off in VMware.",
    setup=_setup_capacity,
    tasks=[
        ("node", "worker-2 has joined the cluster and is Ready", "kubectl describe pod on a Pending pod, then power on k8s-worker-2 in the VMware console.", _node_ready("worker-2")),
        ("pods", "All 4 web replicas are running and ready", "kubectl get hpa; kubectl get pods -o wide", _healthy("web", 4, _node_ready("worker-2"))),
    ],
    constraints=[_control_plane_kept, _request_kept("web", "1500m")],
    limitations=LIMITS,
)


# --------------------------------------------------------------------------- maintenance with a replacement

def _setup_maintenance(state: dict) -> None:
    _remove_node(state, "worker-2")
    _remove_node(state, "worker-3")
    C.reconcile(state)
    W.apply_yaml(state, _app("billing", _image(state, "shop/billing", 8080), 3, 8080, "100m"))
    state["vm_nodes"] = {"worker-1": {"idx": 1}, "worker-2": {"idx": 2}}


def _drained(state: dict) -> tuple[bool, str]:
    done, why = _node_ready("worker-2")(state)
    if not done:
        return False, why
    node = obj(state, "Node", "", "worker-1")
    if node is None:
        return False, "worker-1 was deleted instead of drained"
    if not node["spec"].get("unschedulable"):
        return False, "worker-1 still accepts pods (kubectl drain worker-1 --ignore-daemonsets)"
    left = [p for p in M.objs(state, "Pod").values()
            if p["spec"].get("nodeName") == "worker-1" and (C.owner_ref(p) or {}).get("kind") != "DaemonSet" and not C.is_terminating(p)]
    return ok(not left, f"{len(left)} workload pod(s) still run on worker-1")


register(
    "k8s-drain-node-poweroff-vmware",
    title="Node Maintenance: Drain worker-1 onto a Replacement",
    ticket="worker-1 must be taken down for maintenance and it is the only worker. The replacement VM k8s-worker-2 is powered off in VMware.",
    setup=_setup_maintenance,
    tasks=[
        ("node", "The replacement worker-2 is Ready", "Power on k8s-worker-2 in the VMware console.", _node_ready("worker-2")),
        ("drain", "worker-1 is cordoned and holds no workload pods", "kubectl drain worker-1 --ignore-daemonsets", _drained),
        ("pods", "All 3 billing replicas are running and ready", "kubectl get pods -o wide", _healthy("billing", 3, _drained)),
    ],
    constraints=[_control_plane_kept, _request_kept("billing", "100m")],
    limitations=LIMITS,
)
