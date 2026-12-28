"""HAMi GPU sharing on nvml-mock GPUs: the flow of https://project-hami.io/tutorials/labs/nvml-mock.

The `nvml-mock` chart puts four mock GB300 GPUs on every node its DaemonSet runs on; the HAMi chart (v2.11.0) then
advertises each as 10 vGPUs (`nvidia.com/gpu`) and its scheduler places pods on physical cards by memory
(`nvidia.com/gpumem` MiB or `-percentage`), cores (`nvidia.com/gpucores`) and free slots, writing
`hami.io/vgpu-devices-allocated`. As in the tutorial this is scheduling only: there is no CUDA, so memory and core
limits are never enforced at run time, and no DCGM metrics exist. Simplified: one container per pod gets devices, the
scoring is plain binpack/spread, and HAMi's webhook and scheduler-extender processes are represented by its pods.
"""
from __future__ import annotations

import hashlib
from typing import Any

from . import k8s_model as M

MOCK_CHART_REF = "oci://ghcr.io/nvidia/k8s-test-infra/chart/nvml-mock"
MOCK_VERSION = "0.7.0"
HAMI_REPO = "https://project-hami.github.io/HAMi/"
HAMI_VERSION = "2.11.0"
MOCK_IMAGE = f"ghcr.io/nvidia/nvml-mock:{MOCK_VERSION}"
PLUGIN_IMAGE = f"docker.io/projecthami/hami:v{HAMI_VERSION}"
DRIVER_ROOT = "/var/lib/nvml-mock/driver"
GPU_MODEL = "NVIDIA GB300 NVL"
GPU_MEMORY = 284672  # MiB per card, the value the tutorial shows
CARDS = 4
RESOURCE = "nvidia.com/gpu"
MEM, MEM_PCT, CORES = "nvidia.com/gpumem", "nvidia.com/gpumem-percentage", "nvidia.com/gpucores"
VIRTUAL = (MEM, MEM_PCT, CORES)
ANNOTATION = "hami.io/vgpu-devices-allocated"

_MOCK_TPL = f"""apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: nvml-mock
spec:
  selector:
    matchLabels:
      app: nvml-mock
  template:
    metadata:
      labels:
        app: nvml-mock
    spec:
      containers:
      - name: nvml-mock
        image: {MOCK_IMAGE}
"""

_PLUGIN_TPL = f"""apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: hami-device-plugin
spec:
  selector:
    matchLabels:
      app: hami-device-plugin
  template:
    metadata:
      labels:
        app: hami-device-plugin
    spec:
      {{{{- if .Values.devicePlugin.nvidiaNodeSelector.gpu }}}}
      nodeSelector:
        gpu: {{{{ .Values.devicePlugin.nvidiaNodeSelector.gpu | quote }}}}
      {{{{- end }}}}
      containers:
      - name: device-plugin
        image: {PLUGIN_IMAGE}
        env:
        - name: NVIDIA_DRIVER_ROOT
          value: {{{{ .Values.devicePlugin.nvidiaDriverRoot | quote }}}}
        - name: DEVICE_SPLIT_COUNT
          value: {{{{ .Values.devicePlugin.deviceSplitCount | quote }}}}
"""

_SCHEDULER_TPL = f"""apiVersion: apps/v1
kind: Deployment
metadata:
  name: hami-scheduler
spec:
  replicas: 1
  selector:
    matchLabels:
      app: hami-scheduler
  template:
    metadata:
      labels:
        app: hami-scheduler
    spec:
      containers:
      - name: vgpu-scheduler-extender
        image: {PLUGIN_IMAGE}
"""

CHARTS = {
    MOCK_CHART_REF: {"name": "nvml-mock", "version": MOCK_VERSION, "appVersion": MOCK_VERSION, "description": "Mock NVML: fake GB300 GPUs (simulated)",
                     "values": {}, "templates": {"daemonset.yaml": _MOCK_TPL}},
    "hami-charts/hami": {
        "name": "hami", "version": HAMI_VERSION, "appVersion": HAMI_VERSION, "repo": HAMI_REPO.rstrip("/"),
        "description": "Heterogeneous AI Computing Virtualization Middleware (simulated: scheduler and NVIDIA device plugin)",
        "values": {"devicePlugin": {"nvidiaDriverRoot": "/", "deviceSplitCount": 10, "nvidiaNodeSelector": {"gpu": "on"}}},
        "templates": {"device-plugin.yaml": _PLUGIN_TPL, "scheduler.yaml": _SCHEDULER_TPL},
    },
}


def register_images(state: dict) -> None:
    from . import k8s_world as W
    W.add_image(state, MOCK_IMAGE, W.imgdef(0, entrypoint=["nvml-mock"], binaries=W.PUBLIC_BINARIES + ["nvml-mock", "nvidia-smi"],
                                            log_start=f"mock driver root written to {DRIVER_ROOT}"))
    W.add_image(state, PLUGIN_IMAGE, W.imgdef(0, entrypoint=["hami"], binaries=W.PUBLIC_BINARIES + ["hami"], log_start="HAMi starting"))


def uuid_of(node: str, index: int) -> str:
    h = hashlib.sha256(f"{node}:{index}".encode()).hexdigest()
    return f"GPU-{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:32]}"


# --------------------------------------------------------------------------- what a node offers

def _pods_on(state: dict, node: str, image: str):
    from . import k8s_ctl as C
    for p in M.objs(state, "Pod").values():
        if p["spec"].get("nodeName") == node and C.pod_ready(p) and any(c.get("image") == image for c in p["spec"].get("containers") or []):
            yield p


def _env(pod: dict, name: str) -> str:
    for c in pod["spec"].get("containers") or []:
        for e in c.get("env") or []:
            if e.get("name") == name:
                return str(e.get("value", ""))
    return ""


def split_count(state: dict, node: str) -> int:
    """vGPUs per card while HAMi's device plugin runs on the node with the right driver root; 0 otherwise."""
    if not any(True for _ in _pods_on(state, node, MOCK_IMAGE)):
        return 0
    for p in _pods_on(state, node, PLUGIN_IMAGE):
        root = _env(p, "NVIDIA_DRIVER_ROOT")
        if root.rstrip("/") == DRIVER_ROOT:
            return max(1, int(_env(p, "DEVICE_SPLIT_COUNT") or 10))
    return 0


def _scheduler_up(state: dict) -> bool:
    from . import k8s_ctl as C
    return any(C.pod_ready(p) and (M.labels_of(p).get("app") == "hami-scheduler") for p in M.objs(state, "Pod").values())


def is_hami_node(node: dict) -> bool:
    return bool((node.get("_host") or {}).get("hami"))


def sync(state: dict) -> None:
    if MOCK_CHART_REF not in (state.get("hami_charts") or []):
        return
    for node in M.listing(state, "Node"):
        count = split_count(state, M.name_of(node))
        status = node["status"]
        host = node.setdefault("_host", {})
        if count:
            host["hami"] = count
            status["capacity"][RESOURCE] = status["allocatable"][RESOURCE] = str(CARDS * count)
        elif host.pop("hami", None):
            status["capacity"][RESOURCE] = status["allocatable"][RESOURCE] = "0"


# --------------------------------------------------------------------------- placement

def _request(pod: dict) -> tuple[int, int, int, int]:
    """(vGPUs, MiB per vGPU, percent cores per vGPU, init) of the first container that asks for a GPU."""
    for c in pod["spec"].get("containers") or []:
        res = c.get("resources") or {}
        all_ = {**(res.get("requests") or {}), **(res.get("limits") or {})}
        if RESOURCE in all_:
            count = int(str(all_[RESOURCE]))
            if MEM in all_:
                mem = int(str(all_[MEM]))
            elif MEM_PCT in all_:
                mem = GPU_MEMORY * int(str(all_[MEM_PCT])) // 100
            else:
                mem = GPU_MEMORY
            return count, mem, int(str(all_.get(CORES, 0))), 0
    return 0, 0, 0, 0


def usage(state: dict, node: str, skip: dict | None = None) -> list[dict]:
    """Per card on a node: vGPU slots, memory (MiB) and core percent already handed to live pods."""
    cards = [{"slots": 0, "mem": 0, "cores": 0} for _ in range(CARDS)]
    for p in M.objs(state, "Pod").values():
        if p is skip or p["spec"].get("nodeName") != node or (p.get("status") or {}).get("phase") in ("Succeeded", "Failed"):
            continue
        for index, mem, cores in p["metadata"].get("_hami") or []:
            cards[index]["slots"] += 1
            cards[index]["mem"] += mem
            cards[index]["cores"] += cores
    return cards


def _listed(pod: dict, key: str) -> list[str]:
    return [x.strip() for x in str((pod["metadata"].get("annotations") or {}).get(key, "")).split(",") if x.strip()]


def plan(state: dict, pod: dict, node: dict) -> tuple[list[int], str]:
    """(card indexes, '') when the pod fits on the node, else ([], HAMi's reason)."""
    name = M.name_of(node)
    count, mem, cores, _ = _request(pod)
    split = int((node.get("_host") or {}).get("hami") or 0)
    if not _scheduler_up(state):
        return [], "HAMiSchedulerNotReady"
    use_uuid, no_uuid = _listed(pod, "nvidia.com/use-gpuuuid"), _listed(pod, "nvidia.com/nouse-gpuuuid")
    use_type, no_type = _listed(pod, "nvidia.com/use-gputype"), _listed(pod, "nvidia.com/nouse-gputype")
    if (use_type and not any(t.upper() in GPU_MODEL.upper() for t in use_type)) or any(t.upper() in GPU_MODEL.upper() for t in no_type):
        return [], "CardTypeMismatch"
    fits, why = [], "CardInsufficientNumber"
    for index, card in enumerate(usage(state, name, pod)):
        uid = uuid_of(name, index)
        if (use_uuid and uid not in use_uuid) or uid in no_uuid:
            why = "CardUuidMismatch"
        elif card["slots"] >= split:
            why = "CardTimeSlicingExhausted"
        elif card["mem"] + mem > GPU_MEMORY:
            why = "CardInsufficientMemory"
        elif card["cores"] + cores > 100 or (cores == 100 and card["slots"]) or (card["cores"] == 100 and cores == 0):
            why = "CardInsufficientCore"
        else:
            fits.append((card["mem"], index))
    if len(fits) < count:
        return [], why
    policy = (pod["metadata"].get("annotations") or {}).get("hami.io/gpu-scheduler-policy", "spread")
    fits.sort(key=(lambda x: (-x[0], x[1])) if policy == "binpack" else (lambda x: (x[0], x[1])))
    return sorted(index for _, index in fits[:count]), ""


def shortages(state: dict, pod: dict, node: dict) -> list[str]:
    if not is_hami_node(node) or not _request(pod)[0]:
        return []
    cards, why = plan(state, pod, node)
    return [] if cards else [why]


def score(state: dict, pod: dict, node: dict) -> float:
    """Node policy: binpack (the default) prefers the fuller node."""
    if not is_hami_node(node) or not _request(pod)[0]:
        return 0.0
    used = sum(c["mem"] for c in usage(state, M.name_of(node), pod)) / (CARDS * GPU_MEMORY)
    policy = (pod["metadata"].get("annotations") or {}).get("hami.io/node-scheduler-policy", "binpack")
    return -10 * used if policy == "binpack" else 10 * used


def allocate(state: dict, pod: dict, node: dict) -> None:
    from . import k8s_api as A
    if not is_hami_node(node) or not _request(pod)[0] or "_hami" in pod["metadata"]:
        return
    cards, _why = plan(state, pod, node)
    if not cards:
        return
    name = M.name_of(node)
    _count, mem, cores, _ = _request(pod)
    pod["metadata"]["_hami"] = [[index, mem, cores] for index in cards]
    value = "".join(f"{uuid_of(name, index)},NVIDIA,{mem},{cores}:" for index in cards) + ";"
    pod["metadata"].setdefault("annotations", {})[ANNOTATION] = value
    A.record_event(state, pod, "Normal", "FilteringSucceed", f"find fit node({name}) for {M.name_of(pod)}")
    A.record_event(state, pod, "Normal", "BindingSucceed", f"Successfully binding node [{name}] to {M.ns_of(pod)}/{M.name_of(pod)}")


def unschedulable(state: dict, pod: dict, reasons: dict) -> None:
    from . import k8s_api as A
    cards = {k: v for k, v in reasons.items() if k.startswith(("Card", "HAMi"))}
    if cards:
        detail = ", ".join(f"{n} {m}" for m, n in sorted(cards.items()))
        A.record_event(state, pod, "Warning", "FilteringFailed", f"no available node, {detail}")


def nvidia_smi(state: dict, pod: dict, cmd: list[str]) -> tuple[str, int] | None:
    """`nvidia-smi -L` in the nvml-mock pod."""
    if cmd[0] != "nvidia-smi" or not any(c.get("image") == MOCK_IMAGE for c in pod["spec"].get("containers") or []):
        return None
    node = pod["spec"].get("nodeName") or ""
    if cmd[1:] != ["-L"]:
        return "only `nvidia-smi -L` is simulated for the mock GPUs", 1
    return "\n".join(f"GPU {i}: {GPU_MODEL} (UUID: {uuid_of(node, i)})" for i in range(CARDS)), 0
