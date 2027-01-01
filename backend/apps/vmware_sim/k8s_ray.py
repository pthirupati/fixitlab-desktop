"""KubeRay: the `kuberay/kuberay-operator` Helm chart installs the RayCluster CustomResourceDefinition and the operator;
while the operator pod is ready, each RayCluster gets its head pod, worker pods and head Service, and `ray status`
in a Ray pod reports the cluster's nodes and resources.

Simulated: no Ray processes run. RayJob, RayService, autoscaling, the dashboard and the `ray` Python API are not
modelled.
"""
from __future__ import annotations

from . import k8s_model as M

CHART_REF = "kuberay/kuberay-operator"
REPO = "https://ray-project.github.io/kuberay-helm/"
VERSION = "1.3.0"
OPERATOR_REPO = "kuberay/operator"
OPERATOR_IMAGE = f"quay.io/{OPERATOR_REPO}:v{VERSION}"
RAY_VERSION = "2.41.0"
RAY_IMAGE = f"docker.io/rayproject/ray:{RAY_VERSION}"
CHART = {
    "name": "kuberay-operator", "version": VERSION, "appVersion": VERSION, "repo": REPO.rstrip("/"),
    "description": "The KubeRay operator (simulated: RayCluster only)", "values": {},
    "templates": {"deployment.yaml": f"""apiVersion: apps/v1
kind: Deployment
metadata:
  name: kuberay-operator
  labels: {{app.kubernetes.io/name: kuberay-operator}}
spec:
  replicas: 1
  selector: {{matchLabels: {{app.kubernetes.io/name: kuberay-operator}}}}
  template:
    metadata: {{labels: {{app.kubernetes.io/name: kuberay-operator}}}}
    spec:
      containers:
      - name: kuberay-operator
        image: {OPERATOR_IMAGE}
"""},
}
_GROUP = ("replicas: {type: integer, minimum: 0, default: 0}, minReplicas: {type: integer}, maxReplicas: {type: integer}, "
          "rayStartParams: {type: object, additionalProperties: {type: string}}, "
          "template: {type: object, x-kubernetes-preserve-unknown-fields: true}")
_COLUMNS = (("desired workers", "integer", ".status.desiredWorkerReplicas"), ("available workers", "integer", ".status.availableWorkerReplicas"),
            ("cpus", "string", ".status.desiredCPU"), ("memory", "string", ".status.desiredMemory"), ("gpus", "string", ".status.desiredGPU"),
            ("status", "string", ".status.state"), ("age", "date", ".metadata.creationTimestamp"))
CRD = f"""apiVersion: apiextensions.k8s.io/v1
kind: CustomResourceDefinition
metadata: {{name: rayclusters.ray.io}}
spec:
  group: ray.io
  scope: Namespaced
  names: {{plural: rayclusters, singular: raycluster, kind: RayCluster}}
  versions:
  - name: v1
    served: true
    storage: true
    subresources: {{status: {{}}}}
    additionalPrinterColumns:
""" + "".join(f"    - {{name: {n}, type: {t}, jsonPath: {p}}}\n" for n, t, p in _COLUMNS) + f"""    schema:
      openAPIV3Schema:
        type: object
        properties:
          status: {{type: object, x-kubernetes-preserve-unknown-fields: true}}
          spec:
            type: object
            required: [headGroupSpec]
            properties:
              rayVersion: {{type: string}}
              headGroupSpec:
                type: object
                required: [template]
                properties:
                  rayStartParams: {{type: object, additionalProperties: {{type: string}}}}
                  template: {{type: object, x-kubernetes-preserve-unknown-fields: true}}
              workerGroupSpecs:
                type: array
                items: {{type: object, required: [groupName, template], properties: {{groupName: {{type: string}}, {_GROUP}}}}}
"""


def install(state: dict) -> None:
    """What `helm install` adds besides the chart's templates: the chart's CRD and the images."""
    from . import k8s_api as A
    from . import k8s_world as W
    W.add_image(state, OPERATOR_IMAGE, W.imgdef(0, entrypoint=["/manager"], binaries=W.PUBLIC_BINARIES + ["/manager"],
                                                 log_start="starting manager"))
    W.add_image(state, RAY_IMAGE, W.imgdef(0, entrypoint=["bash"], binaries=W.PUBLIC_BINARIES + ["bash", "ray", "python"]))
    for doc in M.load_yaml_docs(CRD):
        A.apply(state, doc, "default")


def _operator_ready(state: dict) -> bool:
    from . import k8s_ctl as C
    return any(C.pod_ready(p) and any(OPERATOR_REPO in c["image"] for c in p["spec"].get("containers") or [])
               for p in M.objs(state, "Pod").values())


def _groups(cluster: dict) -> list[tuple[str, str, int, dict]]:
    """[(node type, group name, replicas, pod template)]."""
    spec = cluster["spec"]
    out = [("head", "headgroup", 1, spec["headGroupSpec"]["template"])]
    out += [("worker", g["groupName"], int(g.get("replicas", 0)), g["template"]) for g in spec.get("workerGroupSpecs") or []]
    return out


def _pods(state: dict, cluster: dict) -> list[dict]:
    return [p for p in M.listing(state, "Pod", M.ns_of(cluster)) if M.labels_of(p).get("ray.io/cluster") == M.name_of(cluster)]


def sync(state: dict) -> None:
    clusters = M.listing(state, "RayCluster") if "RayCluster" in M.custom_definitions() else []
    names = {(M.ns_of(c), M.name_of(c)) for c in clusters}
    for key, svc in list(M.objs(state, "Service").items()):
        owner = (svc["metadata"].get("labels") or {}).get("ray.io/cluster")
        if owner and svc["metadata"].get("_ray") and (M.ns_of(svc), owner) not in names:
            del M.objs(state, "Service")[key]
    if not clusters or not _operator_ready(state):
        return
    from . import k8s_api as A
    for cluster in clusters:
        if cluster["metadata"].get("deletionTimestamp"):
            continue
        ns, name = M.ns_of(cluster), M.name_of(cluster)
        owner = [{"apiVersion": "ray.io/v1", "kind": "RayCluster", "name": name, "uid": cluster["metadata"]["uid"], "controller": True}]
        if M.get(state, "Service", ns, f"{name}-head-svc") is None:
            _, svc = A.create(state, {"apiVersion": "v1", "kind": "Service", "metadata": {
                "name": f"{name}-head-svc", "namespace": ns, "labels": {"ray.io/cluster": name}, "ownerReferences": owner},
                "spec": {"clusterIP": "None", "selector": {"ray.io/cluster": name, "ray.io/node-type": "head"},
                         "ports": [{"name": "gcs-server", "port": 6379}, {"name": "dashboard", "port": 8265},
                                   {"name": "client", "port": 10001}]}}, ns)
            svc["metadata"]["_ray"] = True
        for kind, group, replicas, template in _groups(cluster):
            have = [p for p in _pods(state, cluster) if M.labels_of(p).get("ray.io/group") == group]
            for extra in have[replicas:]:
                M.objs(state, "Pod").pop(M.key("Pod", ns, M.name_of(extra)), None)
            used = {M.name_of(p) for p in have}
            prefix = f"{name}-head" if kind == "head" else f"{name}-{group}-worker"
            number = 0
            for _ in range(replicas - len(have)):
                while True:
                    pod_name = f"{prefix}-{M.det_suffix(f'{ns}/{prefix}/{number}')}"
                    number += 1
                    if pod_name not in used:
                        break
                labels = {**((template.get("metadata") or {}).get("labels") or {}), "ray.io/cluster": name,
                          "ray.io/node-type": kind, "ray.io/group": group}
                try:
                    A.create(state, {"apiVersion": "v1", "kind": "Pod", "metadata": {
                        "name": pod_name, "namespace": ns, "labels": labels, "ownerReferences": [dict(owner[0])]},
                        "spec": dict(template.get("spec") or {})}, ns)
                except M.K8sError as exc:
                    A.record_event(state, cluster, "Warning", "FailedToCreatePod", str(exc))
                    break


def _resources(pod: dict) -> tuple[float, float, int]:
    """(CPUs, GiB, GPUs) a Ray node advertises: the container's limits, else its requests."""
    cpu = mem = gpu = 0
    for c in pod["spec"].get("containers") or []:
        res = c.get("resources") or {}
        have = {**(res.get("requests") or {}), **(res.get("limits") or {})}
        cpu += M.parse_cpu(have.get("cpu")) / 1000
        mem += M.parse_mem(have.get("memory")) / 1024 ** 3
        gpu += int(str(have.get("nvidia.com/gpu", 0))) + int(str(have.get("amd.com/gpu", 0)))
    return cpu, mem, gpu


def statuses(state: dict) -> None:
    if "RayCluster" not in M.custom_definitions() or not _operator_ready(state):
        return
    from . import k8s_ctl as C
    for cluster in M.listing(state, "RayCluster"):
        pods = _pods(state, cluster)
        desired = sum(n for kind, _, n, _ in _groups(cluster) if kind == "worker")
        ready = [p for p in pods if C.pod_ready(p)]
        total = [0.0, 0.0, 0]
        for _, _, n, template in _groups(cluster):
            each = _resources({"spec": template.get("spec") or {}})
            total = [t + n * e for t, e in zip(total, each)]
        cluster["status"] = {"desiredWorkerReplicas": desired,
                             "availableWorkerReplicas": sum(1 for p in pods if M.labels_of(p).get("ray.io/node-type") == "worker"),
                             "desiredCPU": f"{total[0]:g}", "desiredMemory": f"{total[1]:g}Gi", "desiredGPU": str(total[2]),
                             "state": "ready" if len(ready) == desired + 1 else ""}


def exec_ray(state: dict, pod: dict, args: list[str]) -> tuple[str, int]:
    """`kubectl exec <ray pod> -- ray status`."""
    if args != ["status"]:
        return f"ray: only `ray status` is modelled in this simulator (not `ray {' '.join(args)}`)", 2
    from . import k8s_ctl as C
    name = M.labels_of(pod).get("ray.io/cluster")
    peers = [p for p in M.listing(state, "Pod", M.ns_of(pod)) if M.labels_of(p).get("ray.io/cluster") == name]
    active = [p for p in peers if C.pod_ready(p)]
    waiting = [p for p in peers if not C.pod_ready(p)]
    total = [sum(v) for v in zip(*(_resources(p) for p in active))] or [0, 0, 0]
    lines = ["======== Autoscaler status ========", "Node status", "-" * 63, "Active:"]
    lines += [f" 1 {M.labels_of(p)['ray.io/group']}" for p in active] or [" (no active nodes)"]
    lines += ["Pending:", *([f" {M.name_of(p)}: waiting for the pod to be ready" for p in waiting] or [" (no pending nodes)"]),
              "Recent failures:", " (no failures)", "", "Resources", "-" * 63, "Usage:", f" 0.0/{float(total[0])} CPU"]
    if total[2]:
        lines.append(f" 0.0/{float(total[2])} GPU")
    lines += [f" 0B/{total[1]:.2f}GiB memory", "", "Demands:", " (no resource demands)",
              "[simulated] no Ray processes run: usage is always zero."]
    return "\n".join(lines), 0
