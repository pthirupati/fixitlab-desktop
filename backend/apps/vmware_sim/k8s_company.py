"""The company's own cluster (`fixitlab-prod` in the CMDB), on the same object model as the graded labs.

An environment that is not a Kubernetes lab shows this cluster in its Kubernetes console and in `kubectl` on the terminal.
Its nodes are node1..node3, which `company_env.PLACEMENT` puts on floor servers; node3 runs on the GPU server, so it
carries that server's GPU record and a fault raised on the floor shows on the node.
"""
from __future__ import annotations

import re

import yaml

from . import gpu_model as GM
from . import k8s_ctl as C
from . import k8s_gpu, k8s_openshift, k8s_world
from . import k8s_model as M

NAME = "fixitlab-prod"
NODES = ("node1", "node2", "node3")
GPU_NODE = "node3"
REGISTRY = "registry.fixitlab.local"

# name -> (namespace, replicas, image, port, environment)
_APPS = (
    ("nginx", "production", 3, "nginx:1.25.3", 80, {}),
    ("api", "production", 3, f"{REGISTRY}/prod/api:v2.4.1", 8080, {"APP_ENV": "production"}),
    ("frontend", "production", 2, f"{REGISTRY}/prod/frontend:v1.8.0", 3000, {}),
    ("db", "production", 1, "docker.io/library/postgres:15.4", 5432, {"POSTGRES_DB": "fixitlab"}),
    ("redis", "production", 2, "redis:7.2", 6379, {}),
    ("worker", "production", 2, f"{REGISTRY}/prod/worker:v1.2.0", 9000, {}),
    ("gateway", "production", 2, f"{REGISTRY}/prod/gateway:v3.0.1", 8443, {}),
    ("metrics", "monitoring", 1, "docker.io/prom/prometheus:v2.47.0", 9090, {}),
)


def image_for(state: dict, ref: str, port: int = 8080, name: str = "app") -> None:
    """Put a company image into the cluster's registry catalogue, so a pod of it starts."""
    host, repo, tag = M.parse_image(ref)
    entry = ((state.get("registry") or {}).get(host) or {}).get("repos", {}).get(repo)
    if entry and tag in entry.get("tags", {}):
        return
    defn = None if entry else k8s_world.imgdef(port, entrypoint=["/app/server"], binaries=k8s_world.PUBLIC_BINARIES + ["/app/server", "curl"],
                                              endpoints={"/": 200, "/healthz": 200}, bodies={"/": name, "/healthz": "ok"},
                                              mem_mb=80, log_start=f"{name} listening on :{port}")
    k8s_world.add_image(state, ref, defn)


def _docs() -> list[dict]:
    out: list[dict] = [{"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": n}}
                       for n in ("production", "staging", "monitoring")]
    for name, ns, replicas, image, port, env in _APPS:
        container = {"name": name, "image": image, "ports": [{"containerPort": port}],
                     "env": [{"name": k, "value": v} for k, v in env.items()],
                     "resources": {"requests": {"cpu": "50m", "memory": "64Mi"}, "limits": {"memory": "512Mi"}}}
        out.append({"apiVersion": "apps/v1", "kind": "Deployment", "metadata": {"name": name, "namespace": ns, "labels": {"app": name}},
                    "spec": {"replicas": replicas, "selector": {"matchLabels": {"app": name}},
                             "template": {"metadata": {"labels": {"app": name}}, "spec": {"containers": [container]}}}})
        out.append({"apiVersion": "v1", "kind": "Service", "metadata": {"name": name, "namespace": ns, "labels": {"app": name}},
                    "spec": {"type": "LoadBalancer" if name in ("nginx", "frontend", "gateway") else "ClusterIP",
                             "selector": {"app": name}, "ports": [{"port": port, "targetPort": port}]}})
    out.append({"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "app-config", "namespace": "production"},
                "data": {"LOG_LEVEL": "info", "MAX_CONNECTIONS": "100", "REDIS_HOST": "redis.production.svc.cluster.local"}})
    out.append({"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "db-credentials", "namespace": "production"},
                "stringData": {"POSTGRES_USER": "app", "POSTGRES_PASSWORD": "company-db-pass"}})  # SIMULATED-CREDENTIAL
    out.append({"apiVersion": "networking.k8s.io/v1", "kind": "Ingress", "metadata": {"name": "production-ingress", "namespace": "production"},
                "spec": {"ingressClassName": "nginx", "rules": [
                    {"host": host, "http": {"paths": [{"path": "/", "pathType": "Prefix",
                                                       "backend": {"service": {"name": svc, "port": {"number": port}}}}]}}
                    for host, svc, port in (("app.fixitlab.io", "frontend", 3000), ("api.fixitlab.io", "api", 8080))]}})
    rbac = "rbac.authorization.k8s.io"
    for name, group, resources, verbs in (("pod-reader", "", ["pods"], ["get", "list", "watch"]),
                                          ("deployment-manager", "apps", ["deployments", "replicasets"], ["get", "list", "watch", "create", "update", "patch", "delete"]),
                                          ("secret-reader", "", ["secrets"], ["get", "list"])):
        out.append({"apiVersion": f"{rbac}/v1", "kind": "Role", "metadata": {"name": name, "namespace": "production"},
                    "rules": [{"apiGroups": [group], "resources": resources, "verbs": verbs}]})
    for role, subject in (("pod-reader", {"kind": "ServiceAccount", "name": "monitoring-sa", "namespace": "monitoring"}),
                          ("deployment-manager", {"kind": "User", "name": "deploy-bot", "apiGroup": rbac})):
        out.append({"apiVersion": f"{rbac}/v1", "kind": "RoleBinding", "metadata": {"name": f"{role}-binding", "namespace": "production"},
                    "roleRef": {"apiGroup": rbac, "kind": "Role", "name": role}, "subjects": [subject]})
    # Only the application tier reaches the database.
    out.append({"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": {"name": "allow-app-to-db", "namespace": "production"},
                "spec": {"podSelector": {"matchLabels": {"app": "db"}}, "policyTypes": ["Ingress"],
                         "ingress": [{"from": [{"podSelector": {"matchLabels": {"app": a}}} for a in ("api", "worker")],
                                      "ports": [{"port": 5432}]}]}})
    out.append({"apiVersion": "autoscaling/v2", "kind": "HorizontalPodAutoscaler", "metadata": {"name": "api", "namespace": "production"},
                "spec": {"scaleTargetRef": {"apiVersion": "apps/v1", "kind": "Deployment", "name": "api"}, "minReplicas": 3, "maxReplicas": 8,
                         "metrics": [{"type": "Resource", "resource": {"name": "cpu", "target": {"type": "Utilization", "averageUtilization": 70}}}]}})
    # One claim the default class serves, and one on a class without a provisioner, waiting for a volume.
    for name, storage_class, size in (("db-data", "standard", "50Gi"), ("worker-logs", "manual", "10Gi")):
        out.append({"apiVersion": "v1", "kind": "PersistentVolumeClaim", "metadata": {"name": name, "namespace": "production"},
                    "spec": {"accessModes": ["ReadWriteOnce"], "storageClassName": storage_class, "resources": {"requests": {"storage": size}}}})
    return out


def _gpu_daemons() -> list[dict]:
    """The GPU node's driver, container toolkit and device plugin: without all three it advertises no `nvidia.com/gpu`."""
    return [{"apiVersion": "apps/v1", "kind": "DaemonSet",
             "metadata": {"name": name, "namespace": "kube-system", "labels": {"name": name}},
             "spec": {"selector": {"matchLabels": {"name": name}},
                      "template": {"metadata": {"labels": {"name": name}},
                                   "spec": {"nodeSelector": {"kubernetes.io/hostname": GPU_NODE},
                                            "containers": [{"name": "main", "image": image}]}}}}
            for name, image in (("nvidia-driver-daemonset", f"nvcr.io/nvidia/driver:{k8s_gpu.NVIDIA_DRIVER}-ubuntu22.04"),
                                ("nvidia-container-toolkit-daemonset", "nvcr.io/nvidia/k8s/container-toolkit:v1.18.0"),
                                ("nvidia-device-plugin", "nvcr.io/nvidia/k8s-device-plugin:v0.18.0"))]


def new_world(seed: str) -> dict:
    state = k8s_world.new_world(seed, {"name": NAME, "node_names": NODES})
    node = M.get(state, "Node", "", GPU_NODE)
    node["_host"]["gpu"] = {"vendor": "nvidia", "record": GM.new_node(f"{seed}:{GPU_NODE}", sku="h100-80", gpus=8,
                                                                    hostname=GPU_NODE, driver=k8s_gpu.NVIDIA_DRIVER)}
    k8s_gpu.register_images(state)
    for name, _ns, _replicas, image, port, _env in _APPS:
        image_for(state, image, port, name)
    k8s_world.apply_yaml(state, "---\n".join(yaml.safe_dump(d, sort_keys=False) for d in _docs() + _gpu_daemons()))
    k8s_world.finish_setup(state)
    state["company"] = True  # the console offers its one-click forms here (k8s_company_actions)
    C.reconcile(state)
    _releases(state)
    k8s_world.project(state)
    return state


def _releases(state: dict) -> None:
    """The releases the team installed in staging, as `helm install` leaves them."""
    from . import k8s_helm, k8s_kubectl
    state.setdefault("helm", {"repos": {}})["repos"]["fixitlab"] = k8s_helm.REPO_URL
    for chart in ("fixitlab/webapp", "fixitlab/cache"):
        values = k8s_helm.CHARTS[chart]["values"]
        image_for(state, f'{values["image"]["repository"]}:{values["image"]["tag"]}', values["service"]["port"], chart.split("/")[1])
    k8s_kubectl.run_line(state, "helm install storefront fixitlab/webapp -n staging && helm install session-cache fixitlab/cache -n staging")


def wants_openshift(slug: str) -> bool:
    return bool(re.search(r"openshift|ocp|okd", (slug or "").lower()))


def add_openshift(state: dict) -> None:
    """An OpenShift course looks at the company cluster as OpenShift: Routes, SCCs and `oc`."""
    k8s_openshift.install(state)
    # The company's own workloads were admitted before SCCs were switched on; their service accounts keep `anyuid`.
    state.setdefault("scc_grants", {})["anyuid"] = [f"{ns}/default" for ns in ("production", "staging", "monitoring")]
    k8s_world.apply_yaml(state, yaml.safe_dump(k8s_openshift.route(state, "api-route", "production", "api", "api.apps.fixitlab.local",
                                                                  "", "8080", "edge")))
    state.setdefault("openshift_build_log", []).append(
        {"name": "api-1", "namespace": "production", "from": "Dockerfile", "status": "Complete", "duration": 94})
    C.reconcile(state)
