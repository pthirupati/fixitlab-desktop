"""The company's own cluster (`fixitlab-prod` in the CMDB), on the same object model as the graded labs.

An environment that is not a Kubernetes lab shows this cluster in its Kubernetes console and in `kubectl` on the terminal.
Its nodes are node1..node3, which `company_env.PLACEMENT` puts on floor servers; node3 runs on the GPU server, so it
carries that server's GPU record and a fault raised on the floor shows on the node.
"""
from __future__ import annotations

import yaml

from . import gpu_model as GM
from . import k8s_ctl as C
from . import k8s_gpu, k8s_world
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
    C.reconcile(state)
    k8s_world.project(state)
    return state
