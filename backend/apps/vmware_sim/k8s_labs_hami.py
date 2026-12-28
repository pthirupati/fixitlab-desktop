"""HAMi GPU sharing labs on nvml-mock GPUs (see `k8s_hami`), following the HAMi project's nvml-mock tutorial."""

from __future__ import annotations

from . import k8s_ctl as C
from . import k8s_hami as H
from . import k8s_model as M
from . import k8s_world as W
from .k8s_labs import audit_has, obj, ok, register

LIMIT = ("GPUs are mocked (nvml-mock, four GB300 per node) and HAMi is modelled: this is scheduling only. There is no CUDA, memory and "
         "core limits are not enforced at run time and there are no DCGM metrics.")
MOCK_INSTALL = f"helm install nvml-mock {H.MOCK_CHART_REF} --version {H.MOCK_VERSION} --namespace nvml-mock --create-namespace --wait"
HAMI_INSTALL = (f"helm install hami hami-charts/hami --namespace hami-system --create-namespace --version {H.HAMI_VERSION} "
                "--set devicePlugin.nvidiaNodeSelector.gpu=null")
ROOT_FLAG = f"--set devicePlugin.nvidiaDriverRoot={H.DRIVER_ROOT}"
BUSYBOX = "docker.io/library/busybox:1.36"


def _gpu_pod(name: str, limits: str, annotations: str = "", app: str = "") -> str:
    meta = f"{{name: {name}, namespace: default, labels: {{app: {app or name}}}{annotations}}}"
    return f"""apiVersion: v1
kind: Pod
metadata: {meta}
spec:
  containers:
  - name: {app or name}
    image: {BUSYBOX}
    command: ["sleep", "3600"]
    env: [{{name: CUDA_DISABLE_CONTROL, value: "true"}}]
    resources: {{limits: {{{limits}}}}}
"""


def _one_worker(state: dict) -> None:
    """A small cluster like the tutorial's: one schedulable node."""
    for name in ("worker-2", "worker-3"):
        M.objs(state, "Node").pop(M.key("Node", "", name), None)
        for key, pod in list(M.objs(state, "Pod").items()):
            if pod["spec"].get("nodeName") == name:
                del M.objs(state, "Pod")[key]


def _install(state: dict, root: bool = True) -> None:
    from . import k8s_kubectl
    for line in (MOCK_INSTALL, f"helm repo add hami-charts {H.HAMI_REPO}", HAMI_INSTALL + (f" {ROOT_FLAG}" if root else "")):
        text, rc = k8s_kubectl.run_line(state, line)
        if rc:
            raise RuntimeError(text)


def _capacity(state):
    node = obj(state, "Node", "", "worker-1") or {}
    have = ((node.get("status") or {}).get("allocatable") or {}).get(H.RESOURCE, "0")
    return ok(have == str(H.CARDS * 10), f"worker-1 advertises {have} {H.RESOURCE}; four cards split 10 ways are 40")


def _cards(state: dict, pod: dict) -> list[int]:
    return [c[0] for c in pod["metadata"].get("_hami") or []]


def _running(state: dict, name: str) -> dict | None:
    pod = obj(state, "Pod", "default", name)
    return pod if pod and C.pod_ready(pod) and pod["metadata"].get("_hami") else None


# =========================================================================== install

def _setup_install(state: dict) -> None:
    _one_worker(state)
    state["files"]["/home/lab/hami/gpu-test.yaml"] = _gpu_pod("gpu-test-1", 'nvidia.com/gpu: "1"')


def _mock_up(state):
    pods = [p for p in M.objs(state, "Pod").values() if any(c["image"] == H.MOCK_IMAGE for c in p["spec"]["containers"])]
    return ok(pods and all(C.pod_ready(p) for p in pods), "the nvml-mock DaemonSet is not running")


register(
    "k8s-hami-install-nvml-mock",
    title="Share GPUs with HAMi: Install on Mock GB300 GPUs",
    ticket="The platform team wants to try HAMi GPU sharing before the hardware arrives. Put mock GPUs on worker-1 with the nvml-mock chart, "
           "install HAMi 2.11.0 pointed at the mock driver, confirm the node offers 40 vGPUs and run hami/gpu-test.yaml.",
    setup=_setup_install,
    tasks=[
        ("mock", "nvml-mock runs and provides mock GPUs", f"{MOCK_INSTALL}; then kubectl -n nvml-mock exec daemonset/nvml-mock -- nvidia-smi -L.", _mock_up),
        ("hami", "worker-1 offers 40 nvidia.com/gpu",
         f"helm repo add hami-charts {H.HAMI_REPO}, then install hami-charts/hami with the driver root {H.DRIVER_ROOT} and no GPU node selector.", _capacity),
        ("pod", "gpu-test-1 runs with a HAMi device allocation", "kubectl apply -f hami/gpu-test.yaml, then kubectl describe pod gpu-test-1.",
         lambda s: ok(_running(s, "gpu-test-1"), "gpu-test-1 is not running with a HAMi allocation")),
    ],
    limitations=[LIMIT],
)


# =========================================================================== wrong driver root

def _setup_root(state: dict) -> None:
    _one_worker(state)
    _install(state, root=False)
    W.apply_yaml(state, _gpu_pod("infer", 'nvidia.com/gpu: "1", nvidia.com/gpumem: "20000"'))


register(
    "k8s-hami-driver-root",
    title="HAMi Is Installed but the Node Offers No GPUs",
    ticket="HAMi and nvml-mock are installed, yet the pod infer stays Pending with Insufficient nvidia.com/gpu and worker-1 offers no GPUs. "
           "Repair the HAMi release so the device plugin finds the mock driver. Do not uninstall anything or edit the pod.",
    setup=_setup_root,
    tasks=[
        ("capacity", "worker-1 offers 40 nvidia.com/gpu",
         "helm get values hami -n hami-system; kubectl -n hami-system describe daemonset hami-device-plugin; helm upgrade with --reuse-values.", _capacity),
        ("pod", "infer runs on a shared GPU", "kubectl get pod infer; kubectl describe pod infer.",
         lambda s: ok(_capacity(s)[0] and _running(s, "infer"), "infer is not running with a HAMi allocation")),
    ],
    constraints=[lambda s: ok(obj(s, "Pod", "default", "infer") is not None, "the infer pod was removed")],
    limitations=[LIMIT],
)


# =========================================================================== sharing and binpack

EMBED_YAML = """apiVersion: apps/v1
kind: Deployment
metadata: {name: embed, namespace: default, labels: {app: embed}}
spec:
  replicas: 5
  strategy: {type: Recreate}
  selector: {matchLabels: {app: embed}}
  template:
    metadata:
      labels: {app: embed}
    spec:
      containers:
      - name: embed
        image: docker.io/library/busybox:1.36
        command: ["sleep", "3600"]
        env: [{name: CUDA_DISABLE_CONTROL, value: "true"}]
        resources:
          limits:
            nvidia.com/gpu: "1"
"""


def _setup_share(state: dict) -> None:
    _one_worker(state)
    _install(state)
    state["files"]["/home/lab/hami/embed.yaml"] = EMBED_YAML
    W.apply_yaml(state, EMBED_YAML)
    C.reconcile(state)
    W.apply_yaml(state, _gpu_pod("finetune", 'nvidia.com/gpu: "3"'))


def _embeds(state: dict) -> list[dict]:
    return [p for p in M.listing(state, "Pod", "default") if M.labels_of(p).get("app") == "embed" and C.pod_ready(p)]


def _shared(state):
    pods = _embeds(state)
    mems = [c[1] for p in pods for c in p["metadata"].get("_hami") or []]
    return ok(len(pods) == 5 and mems == [20000] * 5, f"{len(pods)} of 5 embed pods run; each must ask for 20000 MiB of one vGPU")


def _packed(state):
    if not _shared(state)[0]:
        return _shared(state)
    return ok(len({i for p in _embeds(state) for i in _cards(state, p)}) == 1, "the embed pods are spread over more than one card")


def _finetune(state):
    pod = _running(state, "finetune")
    return ok(pod and len(set(_cards(state, pod))) == 3 and all(c[1] == H.GPU_MEMORY for c in pod["metadata"]["_hami"]),
              "finetune does not run on three whole cards")


register(
    "k8s-hami-share-one-card",
    title="Pack Small Inference Pods onto One GPU with HAMi",
    ticket="Each embed replica takes a whole GB300 although it needs about 20000 MiB, so one replica and the finetune pod (three whole GPUs) are "
           "Pending. Make all five embed replicas share a single card so finetune can run. finetune must not change.",
    setup=_setup_share,
    tasks=[
        ("shared", "All five embed replicas run with 20000 MiB each", "Add nvidia.com/gpumem: \"20000\" to the limits in hami/embed.yaml and apply it.", _shared),
        ("packed", "The five replicas sit on one physical card",
         "The pod annotation hami.io/gpu-scheduler-policy: binpack prefers the fullest card that still fits; check hami.io/vgpu-devices-allocated.", _packed),
        ("finetune", "finetune runs on three whole GPUs", "kubectl get pod finetune; kubectl describe pod finetune.",
         lambda s: _finetune(s) if _packed(s)[0] else (False, "free three cards first")),
    ],
    constraints=[lambda s: ok(obj(s, "Deployment", "default", "embed") and obj(s, "Deployment", "default", "embed")["spec"]["replicas"] == 5,
                              "embed must keep 5 replicas")],
    limitations=[LIMIT],
)


# =========================================================================== an unschedulable request

STALE = "GPU-00000000-0000-0000-0000-000000000000"
REPORT_LIMITS = 'nvidia.com/gpu: "{}", nvidia.com/gpumem: "20000", nvidia.com/gpucores: "50"'
REPORT_BAD = _gpu_pod("report", REPORT_LIMITS.format(5), f', annotations: {{nvidia.com/use-gpuuuid: "{STALE}"}}')


def _setup_pending(state: dict) -> None:
    _one_worker(state)
    _install(state)
    for name in ("serve-a", "serve-b"):
        W.apply_yaml(state, _gpu_pod(name, 'nvidia.com/gpu: "1", nvidia.com/gpumem-percentage: "30", nvidia.com/gpucores: "60"'))
        C.reconcile(state)
    state["files"]["/home/lab/hami/report.yaml"] = REPORT_BAD
    W.apply_yaml(state, REPORT_BAD)


def _report(state):
    pod = _running(state, "report")
    if not pod:
        return False, "report is not running"
    got = pod["metadata"]["_hami"]
    return ok(len({c[0] for c in got}) == 2 and all(c[1:] == [20000, 50] for c in got),
              "report needs two different cards with 20000 MiB and 50% of the cores on each")


register(
    "k8s-hami-pending-vgpu",
    title="A vGPU Job That Can Never Be Scheduled",
    ticket="The report pod needs two GPUs with 20000 MiB and half the compute on each, but its manifest (hami/report.yaml) has been Pending "
           "since it was written. worker-1 shows 40 vGPUs free enough. Find out why HAMi rejects it and fix the manifest. Do not touch the serve pods.",
    setup=_setup_pending,
    tasks=[
        ("diagnose", "Read HAMi's scheduling events for the pod", "kubectl describe pod report: look for FilteringFailed.",
         lambda s: ok(audit_has(s, ("describe",), "Pod", "report") or audit_has(s, ("list",), "Event"), "describe the pod or list the events")),
        ("running", "report runs on two cards with the required memory and cores",
         "vGPUs of one pod come from different physical cards, so at most 4 here; a pinned GPU UUID has to exist. Delete the pod and apply the corrected file.",
         _report),
    ],
    constraints=[lambda s: ok(_running(s, "serve-a") and _running(s, "serve-b"), "the serve pods were disturbed")],
    limitations=[LIMIT],
)
