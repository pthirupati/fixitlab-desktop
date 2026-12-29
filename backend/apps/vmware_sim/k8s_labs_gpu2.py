"""GPU operators on Kubernetes: GPU Feature Discovery labels with mixed GPU models, and the AMD GPU Operator."""
from __future__ import annotations

from . import gpu_model as GM
from . import k8s_ctl as C
from . import k8s_gpu as G
from . import k8s_kubectl as K
from . import k8s_model as M
from .k8s_labs import obj, ok, register, unchanged


def _sh(state: dict, line: str) -> None:
    text, rc = K.run_line(state, line)
    if rc != 0:
        raise RuntimeError(f"lab setup command failed: {line}: {text}")


def _job(name: str, image: str, resource: str, selector: str = "") -> str:
    pick = f"      nodeSelector:\n        {selector}\n" if selector else ""
    return (f"apiVersion: batch/v1\nkind: Job\nmetadata:\n  name: {name}\nspec:\n  backoffLimit: 0\n  template:\n    spec:\n"
            f"      restartPolicy: Never\n{pick}      containers:\n      - name: main\n        image: {image}\n"
            f"        resources:\n          limits:\n            {resource}: 1\n")


def _done(state: dict, name: str) -> bool:
    job = obj(state, "Job", "default", name)
    return bool(job and int((job.get("status") or {}).get("succeeded", 0)) >= 1)


def _ran_on(state: dict, job_name: str, label: str, contains: str) -> tuple[bool, str]:
    if not _done(state, job_name):
        return False, f"job {job_name} has not completed"
    for pod in M.listing(state, "Pod", "default"):
        if M.labels_of(pod).get("job-name") == job_name:
            node = M.get(state, "Node", "", pod["spec"].get("nodeName") or "")
            got = M.labels_of(node).get(label, "") if node else ""
            return ok(contains in got, f"job {job_name} ran on a node whose {label} is {got or '(none)'}")
    return False, f"job {job_name} has no pod left to show where it ran"


# =========================================================================== 1. GPU Feature Discovery (N6)

_CUDA = "nvcr.io/nvidia/k8s/cuda-sample:vectoradd-cuda12.5.0-ubuntu22.04"


def _setup_gfd(state: dict) -> None:
    G.register_images(state)
    G.add_nodes(state, "nvidia", 2, 4)
    node = M.get(state, "Node", "", "gpu-worker-2")
    node["_host"]["gpu"]["record"] = GM.new_node(f"{state['seed']}:gpu-worker-2", sku="h100-80", gpus=8, hostname="gpu-worker-2",
                                                 driver=G.NVIDIA_DRIVER)
    C.reconcile(state)
    state.setdefault("files", {})["/home/lab/jobs/train-h100.yaml"] = _job(
        "train-h100", _CUDA, "nvidia.com/gpu", "nvidia.com/gpu.product: H100")
    _sh(state, f"helm repo add nvidia {G.NVIDIA_REPO} && helm install gpu-operator -n gpu-operator --create-namespace "
               "nvidia/gpu-operator --set gfd.enabled=false")
    _sh(state, "kubectl apply -f jobs/train-h100.yaml")


def _g_labels(state):
    for name in ("gpu-worker-1", "gpu-worker-2"):
        if "nvidia.com/gpu.product" not in M.labels_of(M.get(state, "Node", "", name)):
            return False, f"node {name} has no nvidia.com/gpu.product label"
    return True, ""


def _g_job(state):
    return _ran_on(state, "train-h100", "nvidia.com/gpu.product", "H100")


register(
    "k8s-gpu-feature-discovery-scheduling",
    title="The H100 Job Never Schedules: No GPU Labels on the Nodes",
    ticket="The cluster has two GPU nodes with different GPU models. Job train-h100 (jobs/train-h100.yaml) must run on the H100 "
           "node and has been Pending since it was created. The GPU Operator is installed with the NVIDIA repository.",
    setup=_setup_gfd,
    tasks=[
        ("labels", "Both GPU nodes are labelled with their GPU model",
         "kubectl get nodes --show-labels; GPU Feature Discovery writes these labels. Check helm get values gpu-operator -n gpu-operator.",
         _g_labels),
        ("job", "train-h100 runs on the H100 node and completes",
         "A nodeSelector value must equal the label exactly. A Job's template cannot be edited: delete it and apply again.", _g_job),
    ],
    constraints=[lambda s: ok("nvidia.com/gpu.product" in ((obj(s, "Job", "default", "train-h100") or {}).get("spec", {})
                              .get("template", {}).get("spec", {}).get("nodeSelector") or {}) or not _done(s, "train-h100"),
                              "train-h100 must still select its GPU model by label, not rely on where it happens to land")],
    limitations=["GPU hardware is modelled; the two nodes have different simulated GPU models."],
)


# =========================================================================== 2. AMD GPU Operator (A6)

_DEVICE_CONFIG = """apiVersion: amd.com/v1alpha1
kind: DeviceConfig
metadata:
  name: deviceconfig
  namespace: kube-amd-gpu
spec:
  driver:
    enable: false   # the amdgpu driver is already installed on the hosts
  devicePlugin:
    enableNodeLabeller: false
  selector:
    feature.node.kubernetes.io/amd-vgpu: "true"
"""


def _setup_amd(state: dict) -> None:
    G.register_images(state)
    G.add_nodes(state, "amd", 2, 4)
    C.reconcile(state)
    files = state.setdefault("files", {})
    files["/home/lab/amd/deviceconfig.yaml"] = _DEVICE_CONFIG
    files["/home/lab/amd/inference.yaml"] = _job("inference", "rocm/pytorch:latest", "amd.com/gpu",
                                                 "amd.com/gpu.product-name: Instinct_MI300X")
    _sh(state, "kubectl apply -f amd/inference.yaml")


def _a_operator(state):
    d = obj(state, "Deployment", "kube-amd-gpu", "amd-gpu-operator-controller-manager")
    return ok(d and int((d.get("status") or {}).get("readyReplicas", 0)) >= 1,
              "install the chart as release amd-gpu-operator in namespace kube-amd-gpu")


def _a_resources(state):
    for name in ("gpu-worker-1", "gpu-worker-2"):
        if M.get(state, "Node", "", name)["status"]["allocatable"].get("amd.com/gpu") != "8":
            return False, f"node {name} does not offer amd.com/gpu: check the DeviceConfig's selector against the node's labels"
    return True, ""


def _a_labels(state):
    for name in ("gpu-worker-1", "gpu-worker-2"):
        if "amd.com/gpu.product-name" not in M.labels_of(M.get(state, "Node", "", name)):
            return False, f"node {name} has no amd.com/gpu.product-name label"
    return True, ""


def _a_job(state):
    return _ran_on(state, "inference", "amd.com/gpu.product-name", "MI300X")


register(
    "k8s-amd-gpu-operator",
    title="Offer the AMD GPUs with the AMD GPU Operator",
    ticket="Two MI300X nodes joined the cluster. The host driver is installed, but Kubernetes offers no amd.com/gpu and Job "
           "inference is Pending. Install the AMD GPU Operator (chart repository https://rocm.github.io/gpu-operator, chart "
           "gpu-operator-charts, release amd-gpu-operator, namespace kube-amd-gpu) and make amd/deviceconfig.yaml select the "
           "GPU nodes, with node labels.",
    setup=_setup_amd,
    tasks=[
        ("operator", "The operator's controller is running",
         "helm repo add rocm https://rocm.github.io/gpu-operator && helm install amd-gpu-operator rocm/gpu-operator-charts "
         "-n kube-amd-gpu --create-namespace", _a_operator),
        ("resources", "Both nodes offer 8 amd.com/gpu",
         "kubectl get nodes --show-labels shows the label the operator puts on AMD nodes; DeviceConfig spec.selector must match it.",
         _a_resources),
        ("labels", "Both nodes are labelled with their GPU model", "devicePlugin.enableNodeLabeller: true", _a_labels),
        ("job", "Job inference completes on an MI300X node", "It schedules once the resource and the label exist.", _a_job),
    ],
    constraints=[lambda s: unchanged_template(s)],
    limitations=["GPU hardware is modelled. The real operator also needs cert-manager and can install drivers; neither is modelled."],
)


def unchanged_template(state: dict) -> tuple[bool, str]:
    spec = ((obj(state, "Job", "default", "inference") or {}).get("spec", {}).get("template", {}).get("spec", {}))
    limits = ((spec.get("containers") or [{}])[0].get("resources") or {}).get("limits") or {}
    return ok(str(limits.get("amd.com/gpu")) == "1" and "amd.com/gpu.product-name" in (spec.get("nodeSelector") or {}),
              "job inference must still ask for one AMD GPU and select its model by label")
