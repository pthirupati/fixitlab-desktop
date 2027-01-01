"""GPU nodes for the learner's own Kubernetes clusters: NVIDIA (GPU Operator) and AMD (ROCm device plugin).

A GPU node carries its vendor's device record from `gpu_fleet` / `gpu_model` in `_host["gpu"]`. The node advertises
`nvidia.com/gpu` or `amd.com/gpu` only while the vendor's device plugin pod is ready on it and a driver is loaded; the
scheduler then allocates whole devices, never more than the node has. `nvidia-smi` / `amd-smi` output comes from the
same device record, shows only the devices a container was given, and is modelled: nothing here touches real hardware.

Grounded in the GPU Operator getting-started page (chart v26.7.3, `driver.enabled=false`, the cuda-vectoradd sample)
and ROCm/k8s-device-plugin (k8s-ds-amdgpu-dp.yaml). Operand image tags other than the chart's are assumed.
"""
from __future__ import annotations

import copy
from typing import Any

from . import gpu_model as GM
from . import gpu_shell as sh
from . import gpu_smi
from . import k8s_model as M
from .gpu_fleet.amd import cli as amd_cli
from .gpu_fleet.amd import node as amd_node

VENDORS = {"nvidia": "nvidia.com/gpu", "amd": "amd.com/gpu"}
NVIDIA_REPO = "https://helm.ngc.nvidia.com/nvidia"
OPERATOR_VERSION = "v26.7.3"
NVIDIA_DRIVER = "550.54.15"
PRESENT_LABEL = "feature.node.kubernetes.io/pci-10de.present"
AMD_LABEL = "feature.node.kubernetes.io/amd-gpu"
AMD_REPO = "https://rocm.github.io/gpu-operator"
AMD_OPERATOR_VERSION = "v1.4.0"
TOOLS = ("nvidia-smi", "amd-smi", "rocm-smi", "rocminfo")
NOTE = "[simulated] This lab has no GPU hardware: the values above are modelled, not measured."

_OPERATOR = ("nvcr.io", "nvidia/gpu-operator")
_DRIVER = ("nvcr.io", "nvidia/driver")
_TOOLKIT = ("nvcr.io", "nvidia/k8s/container-toolkit")
_GFD = ("nvcr.io", "nvidia/gpu-feature-discovery")
_AMD_OPERATOR = ("docker.io", "rocm/gpu-operator")
_LABELLER = ("docker.io", "rocm/k8s-node-labeller")
_GFD_KEYS = ("nvidia.com/gpu.present", "nvidia.com/gpu.product", "nvidia.com/gpu.count", "nvidia.com/gpu.memory", "nvidia.com/gpu.family")
_LABELLER_KEYS = ("amd.com/gpu.product-name", "amd.com/gpu.family", "amd.com/gpu.vram")
_PLUGIN = {"nvidia": ("nvcr.io", "nvidia/k8s-device-plugin"), "amd": ("docker.io", "rocm/k8s-device-plugin")}


# --------------------------------------------------------------------------- nodes and images

def add_nodes(state: dict, vendor: str, count: int, first_idx: int) -> None:
    from . import k8s_world
    for i in range(1, count + 1):
        name = f"gpu-worker-{i}"
        node = k8s_world.add_node(state, name, "32", "256Gi", zone=("zone-a", "zone-b")[(i - 1) % 2], idx=first_idx + i - 1)
        if vendor == "nvidia":
            record = GM.new_node(f"{state['seed']}:{name}", sku="a100-80", gpus=8, hostname=name, driver=NVIDIA_DRIVER)
        else:
            record = amd_node.new_node()
        node["_host"]["gpu"] = {"vendor": vendor, "record": record}


def register_images(state: dict) -> None:
    from . import k8s_world as W

    def image(ref: str, entrypoint: list[str], **kw: Any) -> None:
        kw.setdefault("binaries", W.PUBLIC_BINARIES + entrypoint[:1])
        W.add_image(state, ref, W.imgdef(0, entrypoint=entrypoint, **kw))

    image(f"nvcr.io/nvidia/gpu-operator:{OPERATOR_VERSION}", ["gpu-operator"], log_start="starting manager")
    image(f"nvcr.io/nvidia/driver:{NVIDIA_DRIVER}-ubuntu22.04", ["nvidia-driver", "init"], log_start="Loading NVIDIA driver kernel modules...")
    image("nvcr.io/nvidia/k8s/container-toolkit:v1.18.0", ["nvidia-toolkit"], log_start="Setting up runtime")
    image("nvcr.io/nvidia/gpu-feature-discovery:v0.18.0", ["gpu-feature-discovery"], log_start="Writing labels to the node")
    image(f"docker.io/rocm/gpu-operator:{AMD_OPERATOR_VERSION}", ["manager"], log_start="starting manager")
    image("docker.io/rocm/k8s-node-labeller:latest", ["./k8s-node-labeller"], log_start="Labelling node")
    image("nvcr.io/nvidia/k8s-device-plugin:v0.18.0", ["nvidia-device-plugin"], log_start="Starting to serve 'nvidia.com/gpu'")
    W.add_image(state, "docker.io/rocm/k8s-device-plugin:latest",
                W.imgdef(0, entrypoint=["./k8s-device-plugin"], binaries=["./k8s-device-plugin"], log_start="Starting device plugin manager"))
    cuda = ["/cuda-samples/vectorAdd"]
    image("nvcr.io/nvidia/k8s/cuda-sample:vectoradd-cuda12.5.0-ubuntu22.04", cuda, needs_gpu=True, batch={"log": [
        "[Vector addition of 50000 elements]", "Copy input data from the host memory to the CUDA device",
        "CUDA kernel launch with 196 blocks of 256 threads", "Copy output data from the CUDA device to the host memory",
        "Test PASSED", "Done"]})
    W.add_image(state, "docker.io/library/ubuntu:22.04", W.imgdef(0, entrypoint=["bash"], binaries=W.PUBLIC_BINARIES + ["bash", "nslookup"]))
    W.add_image(state, "docker.io/rocm/pytorch:latest",
                W.imgdef(0, entrypoint=["bash"], binaries=W.PUBLIC_BINARIES + ["bash", "amd-smi", "rocm-smi", "rocminfo"], rocm_tools=True))


# --------------------------------------------------------------------------- extended resources

def pod_requests(pod: dict) -> dict[str, int]:
    """Extended resources a pod asks for (limits and requests are equal for them)."""
    out: dict[str, int] = {}
    for c in pod["spec"].get("containers") or []:
        res = c.get("resources") or {}
        for name, qty in {**(res.get("requests") or {}), **(res.get("limits") or {})}.items():
            if "/" in name:
                out[name] = out.get(name, 0) + int(str(qty))
    return out


def _live(state: dict, node_name: str, skip: dict | None = None):
    for p in M.objs(state, "Pod").values():
        if p is not skip and p["spec"].get("nodeName") == node_name and (p.get("status") or {}).get("phase") not in ("Succeeded", "Failed"):
            yield p


def used(state: dict, node_name: str, resource: str, skip: dict | None = None) -> int:
    return sum(pod_requests(p).get(resource, 0) for p in _live(state, node_name, skip))


def shortages(state: dict, pod: dict, node: dict) -> list[str]:
    alloc = (node.get("status") or {}).get("allocatable") or {}
    name = M.name_of(node)
    from . import k8s_hami
    shared = k8s_hami.VIRTUAL if k8s_hami.is_hami_node(node) else ()  # HAMi accounts these per card itself
    return [f"Insufficient {res}" for res, n in sorted(pod_requests(pod).items())
            if res not in shared and n and used(state, name, res, pod) + n > int(str(alloc.get(res, 0)))]


def allocate(state: dict, pod: dict, node: dict) -> None:
    gpu = (node.get("_host") or {}).get("gpu")
    if not gpu or "_devices" in pod["metadata"]:
        return
    wanted = pod_requests(pod).get(VENDORS[gpu["vendor"]], 0)
    if not wanted:
        return
    taken = {i for p in _live(state, M.name_of(node), pod) for i in p["metadata"].get("_devices") or []}
    sick = set((gpu.get("unhealthy") or {}).get("cards") or [])
    free = [i for i, g in enumerate(gpu["record"]["gpus"]) if i not in taken and "floor_failed" not in g and i not in sick]
    if len(free) >= wanted:
        pod["metadata"]["_devices"] = free[:wanted]


def validate_resources(containers: list[dict], path: str, inv) -> None:
    """The API server's rules for extended resources: whole numbers, a limit, and requests equal to it."""
    for i, c in enumerate(containers):
        res = c.get("resources") or {}
        lim, req = res.get("limits") or {}, res.get("requests") or {}
        for name in sorted({n for n in [*lim, *req] if "/" in n}):
            field = f"{path}[{i}].resources.{'limits' if name in lim else 'requests'}[{name}]"
            for qty in (lim.get(name), req.get(name)):
                if qty is not None and not str(qty).isdigit():
                    raise inv(field, f'Invalid value: "{qty}": must be an integer')
            if name not in lim:
                raise inv(f"{path}[{i}].resources.limits", "Required value: Limit must be set for non overcommitable resources")
            if name in req and str(req[name]) != str(lim[name]):
                raise inv(f"{path}[{i}].resources.requests", f'Invalid value: "{req[name]}": must be equal to {name} limit of {lim[name]}')


# --------------------------------------------------------------------------- driver and plugin state

def _images(pod: dict) -> set[tuple[str, str]]:
    return {M.parse_image(c["image"])[:2] for c in pod["spec"].get("containers") or []}


def _ready_on(state: dict, node_name: str, image: tuple[str, str]) -> bool:
    from . import k8s_ctl as C
    return any(C.pod_ready(p) and image in _images(p) for p in _live(state, node_name))


def driver_loaded(state: dict, node: dict) -> bool:
    gpu = node["_host"]["gpu"]
    if gpu["vendor"] == "amd":
        return bool(gpu["record"].get("driver_loaded"))
    return _ready_on(state, M.name_of(node), _DRIVER)


def waiting_for_driver(state: dict, pod: dict, node: dict) -> str:
    """The init step a GPU Operator operand is stuck in on this node, or '' when it can start."""
    gpu = (node.get("_host") or {}).get("gpu")
    if not gpu or gpu["vendor"] != "nvidia":
        return ""
    images = _images(pod)
    if not images & {_TOOLKIT, _PLUGIN["nvidia"], _GFD}:
        return ""
    if not driver_loaded(state, node):
        return "driver-validation"
    if images & {_PLUGIN["nvidia"], _GFD} and not _ready_on(state, M.name_of(node), _TOOLKIT):
        return "toolkit-validation"
    return ""


def sync(state: dict) -> None:
    """Update what GPU nodes advertise from the pods running on them. Called by the controllers before scheduling."""
    nodes = [n for n in M.listing(state, "Node") if (n.get("_host") or {}).get("gpu")]
    if not nodes:
        return
    from . import k8s_ctl as C
    running = set().union(*(_images(p) for p in M.objs(state, "Pod").values() if C.pod_ready(p)))
    _device_configs(state, _AMD_OPERATOR in running)
    for node in nodes:
        vendor = node["_host"]["gpu"]["vendor"]
        labels = node["metadata"]["labels"]
        if _OPERATOR in running and vendor == "nvidia":
            labels[PRESENT_LABEL] = "true"
        if _AMD_OPERATOR in running and vendor == "amd":
            labels[AMD_LABEL] = "true"
        _feature_labels(state, node, labels)
        resource = VENDORS[vendor]
        status = node["status"]
        healthy = _ready_on(state, M.name_of(node), _PLUGIN[vendor]) and driver_loaded(state, node)
        if healthy:
            usable = _usable(node["_host"]["gpu"]["record"])
            status["capacity"][resource] = str(len(usable))
            status["allocatable"][resource] = str(len(usable) - len(_unhealthy(state, node, _PLUGIN[vendor])))
        elif resource in status["capacity"]:
            status["capacity"][resource] = status["allocatable"][resource] = "0"
        for pod in _live(state, M.name_of(node)):
            allocate(state, pod, node)


# --------------------------------------------------------------------------- run-time fault injection (nvml-mock-ctl)

FAULT_MODES = ("healthy", "lost", "fallen_off_bus", "ecc_uncorrectable")
APPLICATION_XIDS = (13, 31, 43, 45, 68, 109)  # the device plugin's health check ignores these


def _marks_unhealthy(fault: dict | None) -> bool:
    if not fault:
        return False
    xid = fault.get("xid")
    return fault["mode"] in ("lost", "fallen_off_bus") or (xid is not None and xid not in APPLICATION_XIDS)


def _unhealthy(state: dict, node: dict, plugin_image: tuple[str, str]) -> set[int]:
    """Cards the running device plugin has marked Unhealthy. As in the real plugin the mark stays for the life of
    that plugin pod: clearing the fault is not enough, the plugin has to be restarted."""
    gpu = node["_host"]["gpu"]
    now = {i for i, g in enumerate(gpu["record"]["gpus"]) if _marks_unhealthy(g.get("mock_fault"))}
    plugin = sorted(p["metadata"]["uid"] for p in _live(state, M.name_of(node)) if plugin_image in _images(p))
    latch = gpu.get("unhealthy")
    if not latch or latch["plugin"] != plugin:
        latch = {"plugin": plugin, "cards": []}
    latch["cards"] = sorted(set(latch["cards"]) | now)
    if latch["cards"]:
        gpu["unhealthy"] = latch
    else:
        gpu.pop("unhealthy", None)
    return set(latch["cards"])


def nvml_mock_ctl(record: dict, args: list[str]) -> tuple[str, int]:
    """`nvml-mock-ctl fail|status|reset` from NVIDIA's k8s-test-infra mock NVML. The other subcommands are refused."""
    if not args or args[0] in ("-h", "--help", "help"):
        return "Usage: nvml-mock-ctl fail --gpu <idx|all|uuid> --mode <mode> [--xid CODE] | status [--gpu <t>] | reset --gpu <t>", 0 if args else 1
    sub_, rest, flags = args[0], list(args[1:]), {}
    if sub_ not in ("fail", "status", "reset"):
        return f'nvml-mock-ctl: "{sub_}" is not modelled in this simulator (only fail, status and reset)', 1
    while rest:
        word = rest.pop(0)
        name, eq, value = word.partition("=")
        if name not in ("--gpu", "--mode", "--xid") or (sub_ != "fail" and name != "--gpu"):
            return f"nvml-mock-ctl: unknown or unmodelled argument: {word}", 1
        if not eq:
            if not rest:
                return f"nvml-mock-ctl: flag needs an argument: {name}", 1
            value = rest.pop(0)
        flags[name] = value
    cards = record["gpus"]
    target = flags.get("--gpu")
    if target is None and sub_ != "status":
        return "nvml-mock-ctl: --gpu <idx|all|uuid> is required", 1
    chosen = [i for i, g in enumerate(cards) if target in (None, "all", str(i), g.get("uuid"))]
    if not chosen:
        return f"nvml-mock-ctl: no such GPU: {target}", 1
    if sub_ == "status":
        lines = [f"gpu {i}: failure.mode={f['mode']}" + (f" failure.xid.code={f['xid']}" if f.get("xid") is not None else "")
                 for i in chosen if (f := cards[i].get("mock_fault"))]
        return "\n".join(lines) or "no active overrides", 0
    if sub_ == "reset":
        for i in chosen:
            cards[i].pop("mock_fault", None)
        return "", 0
    mode, xid = flags.get("--mode"), flags.get("--xid")
    if mode not in FAULT_MODES:
        return "nvml-mock-ctl: --mode must be one of " + ", ".join(FAULT_MODES), 1
    if xid is not None and not xid.isdigit():
        return f"nvml-mock-ctl: invalid --xid: {xid}", 1
    for i in chosen:
        if mode == "healthy":
            cards[i].pop("mock_fault", None)
        else:
            cards[i]["mock_fault"] = {"mode": mode, "xid": int(xid) if xid is not None else None}
    return "", 0


def _xid_log(record: dict) -> str:
    return "\n".join(f"NVRM: Xid (PCI:{g['bus'][4:-2].lower()}): {g['mock_fault']['xid']}, "
                     + ("GPU has fallen off the bus." if g["mock_fault"]["xid"] == 79 else "injected by nvml-mock")
                     for g in record["gpus"] if (g.get("mock_fault") or {}).get("xid") is not None)


def _usable(record: dict) -> list[dict]:
    """The cards a device plugin offers: fitted, and not failed on the data center floor."""
    return [g for g in record["gpus"] if g.get("present", True) and "floor_failed" not in g]


def _feature_labels(state: dict, node: dict, labels: dict) -> None:
    """GPU Feature Discovery (NVIDIA) and the node labeller (AMD): the labels exist while their pod runs on the node."""
    gpu = node["_host"]["gpu"]
    present = _usable(gpu["record"])
    keys = _GFD_KEYS if gpu["vendor"] == "nvidia" else _LABELLER_KEYS
    agent = _GFD if gpu["vendor"] == "nvidia" else _LABELLER
    if not present or not _ready_on(state, M.name_of(node), agent) or not driver_loaded(state, node):
        for key in keys:
            labels.pop(key, None)
        return
    if gpu["vendor"] == "nvidia":
        spec = GM.SKUS[present[0]["sku"]]
        values = ("true", spec["name"].replace(" ", "-"), str(len(present)), str(spec["mem"]), spec["arch"].lower().replace(" ", "-"))
    else:
        spec = amd_node.sku(gpu["record"])
        values = (spec["name"].replace("AMD ", "").replace(" ", "_"), "AI", f"{spec['mem_gb']}G")
    labels.update(zip(keys, values))


# --------------------------------------------------------------------------- the AMD GPU Operator's DeviceConfig

def _owned_daemonset(state: dict, config: dict, name: str, image: str, selector: dict) -> None:
    from . import k8s_api as A
    ns = M.ns_of(config)
    found = M.get(state, "DaemonSet", ns, name)
    if found is not None:
        spec = found["spec"]["template"]["spec"]
        if spec.get("nodeSelector") != selector:
            spec["nodeSelector"] = dict(selector)
            for pod in list(M.listing(state, "Pod", ns)):
                if M.labels_of(pod).get("app") == name:
                    M.objs(state, "Pod").pop(M.key("Pod", ns, M.name_of(pod)), None)
        return
    A.create(state, {"apiVersion": "apps/v1", "kind": "DaemonSet",
                     "metadata": {"name": name, "namespace": ns, "ownerReferences": [
                         {"apiVersion": "amd.com/v1alpha1", "kind": "DeviceConfig", "name": M.name_of(config),
                          "uid": config["metadata"]["uid"], "controller": True}]},
                     "spec": {"selector": {"matchLabels": {"app": name}},
                              "template": {"metadata": {"labels": {"app": name}},
                                           "spec": {"nodeSelector": dict(selector), "containers": [{"name": "main", "image": image}]}}}},
             ns)


def _drop_daemonset(state: dict, key: str) -> None:
    """Remove a DaemonSet and its pods together: the controller loop stops before a later pass could collect the pods."""
    ds = M.objs(state, "DaemonSet").pop(key, None)
    if ds is None:
        return
    for pod_key, pod in list(M.objs(state, "Pod").items()):
        if any(r.get("uid") == ds["metadata"]["uid"] for r in pod["metadata"].get("ownerReferences") or []):
            del M.objs(state, "Pod")[pod_key]


def _device_configs(state: dict, operator_running: bool) -> None:
    configs = M.listing(state, "DeviceConfig")
    owners = {c["metadata"]["uid"] for c in configs}
    for key, ds in list(M.objs(state, "DaemonSet").items()):
        ref = next(iter(ds["metadata"].get("ownerReferences") or []), {})
        if ref.get("kind") == "DeviceConfig" and ref.get("uid") not in owners:
            _drop_daemonset(state, key)
    if not operator_running:
        return
    for config in configs:
        spec = config.get("spec") or {}
        selector = spec.get("selector") or {AMD_LABEL: "true"}
        plugin = spec.get("devicePlugin") or {}
        _owned_daemonset(state, config, f"{M.name_of(config)}-device-plugin", "docker.io/rocm/k8s-device-plugin:latest", selector)
        if plugin.get("enableNodeLabeller", True):
            _owned_daemonset(state, config, f"{M.name_of(config)}-node-labeller", "docker.io/rocm/k8s-node-labeller:latest", selector)
        else:
            _drop_daemonset(state, M.key("DaemonSet", M.ns_of(config), f"{M.name_of(config)}-node-labeller"))
        matched = [n for n in M.listing(state, "Node") if M.sel_match(selector, M.labels_of(n))]
        ready = [n for n in matched if _ready_on(state, M.name_of(n), _PLUGIN["amd"])]
        config["status"] = {"devicePlugin": {"nodesMatchingSelectorNumber": len(matched), "availableNumber": len(ready)}}


# --------------------------------------------------------------------------- tools

def _node_of(state: dict, pod: dict) -> dict | None:
    return M.get(state, "Node", "", pod["spec"].get("nodeName") or "")


def injected(state: dict, pod: dict, program: str) -> bool:
    """nvidia-smi is put into a container by the NVIDIA runtime when devices are allocated, whatever the image."""
    node = _node_of(state, pod)
    gpu = (node or {}).get("_host", {}).get("gpu")
    return bool(program == "nvidia-smi" and gpu and gpu["vendor"] == "nvidia" and pod["metadata"].get("_devices"))


def _workload_procs(state: dict, record: dict, view: dict, devices: list[int]) -> None:
    """The simulated workloads holding these devices show up as processes, with the memory their manifest costs."""
    node_name = next((M.name_of(n) for n in M.listing(state, "Node")
                      if ((n.get("_host") or {}).get("gpu") or {}).get("record") is record), "")
    for pod in _live(state, node_name):
        for held, use in zip(pod["metadata"].get("_devices") or [], pod.get("_gpu_procs") or []):
            if held in devices:
                GM.add_proc(view, "root", "python3 (simulated)", "python3", devices.index(held), use["mem"], use["util"])


def _run_tool(state: dict, record: dict, vendor: str, devices: list[int], cmd: list[str]) -> tuple[str, int]:
    prog, args = cmd[0], list(cmd[1:])
    lost = next((record["gpus"][i] for i in devices
                 if (record["gpus"][i].get("mock_fault") or {}).get("mode") in ("lost", "fallen_off_bus")), None)
    if lost is not None and vendor == "nvidia":
        return f"Unable to determine the device handle for GPU{lost['bus'][4:]}: Unknown Error", 15
    view = copy.deepcopy(record)
    view["gpus"] = [view["gpus"][i] for i in devices]
    for n, g in enumerate(view["gpus"]):
        g["idx"] = n
        if (g.get("mock_fault") or {}).get("mode") == "ecc_uncorrectable":
            g["ecc_c"]["vol_dbe"] += 1
            g["ecc_c"]["agg_dbe"] += 1
    if vendor == "nvidia":
        view["procs"] = list(view.get("procs") or [])
        _workload_procs(state, record, view, devices)
        view["clock"] += max(0, int(state.get("clock", 0)) - 90000)
        reading = ("-L", "-q", "-i", "-h", "--help", "topo", "dmon", "pmon", "nvlink")
        first = args[0] if args else ""
        if args and not (first in reading or first.startswith(("--query-", "--format", "--id"))):
            return f"nvidia-smi: `{' '.join(args)}` is not modelled inside a pod (this lab only reads GPU state)", 2
        result = gpu_smi.nvidia_smi(view, args, "", {})
        table = not args
    else:
        fn = {"amd-smi": amd_cli.c_amd_smi, "rocm-smi": amd_cli.c_rocm_smi}.get(prog) or sh.COMMANDS.get(prog)
        result = fn({"fleet": view, "evidence": [], "clock": 0}, args, "", {})
        table = not args or args == ["monitor"]
    text = (result.out + result.err).rstrip("\n")
    if table and result.code == 0:
        text += "\n" + NOTE
    return text, result.code


def _exec_missing(prog: str) -> tuple[str, int]:
    return (f'OCI runtime exec failed: exec failed: unable to start container process: exec: "{prog}": executable file not found '
            "in $PATH: unknown\ncommand terminated with exit code 126"), 126


def exec_tool(state: dict, pod: dict, container: dict, cmd: list[str]) -> tuple[str, int]:
    """`kubectl exec POD -- nvidia-smi|amd-smi|...`, or a container whose command is one of them."""
    prog = cmd[0]
    from . import k8s_hami
    mock = k8s_hami.nvidia_smi(state, pod, cmd)
    if mock is not None:
        return mock
    node = _node_of(state, pod)
    gpu = (node or {}).get("_host", {}).get("gpu")
    defn = M.lookup_image(state, container["image"])[2] or {}
    devices = list(pod["metadata"].get("_devices") or [])
    if gpu and devices and prog in ("nvidia-smi", "amd-smi", "rocm-smi"):
        from . import hw_follow
        answer = hw_follow.node_command(state, M.name_of(node), cmd)
        if answer is not None:
            return answer
    if gpu and prog == "nvidia-smi" and gpu["vendor"] == "nvidia":
        if _DRIVER in _images(pod):
            devices = list(range(len(gpu["record"]["gpus"])))
        if devices:
            return _run_tool(state, gpu["record"], "nvidia", devices, cmd)
    elif prog != "nvidia-smi" and defn.get("rocm_tools"):
        if gpu and gpu["vendor"] == "amd" and devices:
            return _run_tool(state, gpu["record"], "amd", devices, cmd)
        return f"{prog}: no AMD GPU device is visible in this container (request amd.com/gpu)\ncommand terminated with exit code 2", 2
    return _exec_missing(prog)


def host_command(state: dict, node: dict, cmd: list[str]) -> tuple[str, int] | None:
    """GPU commands run over ssh on a node. None when `cmd` is not one of them."""
    prog = cmd[0]
    gpu = (node.get("_host") or {}).get("gpu")
    if gpu and gpu["vendor"] == "nvidia" and prog == "nvml-mock-ctl":
        return nvml_mock_ctl(gpu["record"], cmd[1:])
    if gpu and gpu["vendor"] == "nvidia" and prog == "dmesg" and _xid_log(gpu["record"]):
        return _xid_log(gpu["record"]), 0
    if prog != "lspci" and prog not in TOOLS:
        return None
    if prog == "lspci":
        lines = ["00:00.0 Host bridge: Intel Corporation Device 09a2"]
        if gpu and gpu["vendor"] == "nvidia":
            lines += [f"{g['bus'][4:].lower()} 3D controller: NVIDIA Corporation GA100 [A100 SXM4 80GB] (rev a1)" for g in gpu["record"]["gpus"]]
        elif gpu:
            lines += [f"{g['bdf'][5:]} Processing accelerators: Advanced Micro Devices, Inc. [AMD/ATI] Aqua Vanjaram [Instinct MI300X]"
                      for g in gpu["record"]["gpus"] if g["present"]]
        return "\n".join(lines), 0
    # The AMD driver and tools are installed on the host; the Operator's NVIDIA driver lives in its own container.
    if gpu and gpu["vendor"] == "amd" and prog != "nvidia-smi":
        return _run_tool(state, gpu["record"], "amd", list(range(len(gpu["record"]["gpus"]))), cmd)
    return f"bash: {prog}: command not found", 127


# --------------------------------------------------------------------------- the GPU Operator chart and sample files

def _operand(name: str, image: str, flag: str, validation: str = "") -> str:
    init = f"\n      initContainers:\n      - name: {validation}\n        image: {image}" if validation else ""
    return f"""{{{{- if .Values.{flag}.enabled }}}}
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: {name}
spec:
  selector:
    matchLabels:
      app: {name}
  template:
    metadata:
      labels:
        app: {name}
    spec:
      nodeSelector:
        {PRESENT_LABEL}: "true"{init}
      containers:
      - name: {name.removesuffix('-daemonset')}
        image: {image}
        securityContext:
          privileged: true
{{{{- end }}}}
"""


_OPERATOR_TPL = f"""apiVersion: apps/v1
kind: Deployment
metadata:
  name: gpu-operator
spec:
  replicas: 1
  selector:
    matchLabels:
      app: gpu-operator
  template:
    metadata:
      labels:
        app: gpu-operator
    spec:
      containers:
      - name: gpu-operator
        image: nvcr.io/nvidia/gpu-operator:{OPERATOR_VERSION}
"""

OPERATOR_CHART = {
    "name": "gpu-operator", "version": OPERATOR_VERSION, "appVersion": OPERATOR_VERSION, "repo": NVIDIA_REPO,
    "description": "NVIDIA GPU Operator (simulated: driver, container toolkit and device plugin only)",
    "values": {"driver": {"enabled": True}, "toolkit": {"enabled": True}, "devicePlugin": {"enabled": True}, "gfd": {"enabled": True}},
    "templates": {
        "operator.yaml": _OPERATOR_TPL,
        "driver.yaml": _operand("nvidia-driver-daemonset", f"nvcr.io/nvidia/driver:{NVIDIA_DRIVER}-ubuntu22.04", "driver"),
        "toolkit.yaml": _operand("nvidia-container-toolkit-daemonset", "nvcr.io/nvidia/k8s/container-toolkit:v1.18.0", "toolkit", "driver-validation"),
        "device-plugin.yaml": _operand("nvidia-device-plugin-daemonset", "nvcr.io/nvidia/k8s-device-plugin:v0.18.0", "devicePlugin", "toolkit-validation"),
        "gfd.yaml": _operand("gpu-feature-discovery", "nvcr.io/nvidia/gpu-feature-discovery:v0.18.0", "gfd", "toolkit-validation"),
    },
}

_AMD_OPERATOR_TPL = f"""apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{{{ .Release.Name }}}}-controller-manager
spec:
  replicas: 1
  selector:
    matchLabels:
      app: amd-gpu-operator
  template:
    metadata:
      labels:
        app: amd-gpu-operator
    spec:
      containers:
      - name: manager
        image: docker.io/rocm/gpu-operator:{AMD_OPERATOR_VERSION}
"""

AMD_OPERATOR_CHART = {
    "name": "gpu-operator-charts", "version": AMD_OPERATOR_VERSION, "appVersion": AMD_OPERATOR_VERSION, "repo": AMD_REPO,
    "description": "AMD GPU Operator (simulated: controller, DeviceConfig, device plugin and node labeller)",
    "values": {},
    "templates": {"operator.yaml": _AMD_OPERATOR_TPL},
}

_NVIDIA_README = f"""# NVIDIA GPUs (simulated)

The GPU nodes have no driver. Install the GPU Operator, then run the sample pod.

    helm repo add nvidia {NVIDIA_REPO} && helm repo update
    helm install --wait gpu-operator -n gpu-operator --create-namespace nvidia/gpu-operator --version={OPERATOR_VERSION}
    kubectl get pods -n gpu-operator
    kubectl describe node gpu-worker-1
    kubectl apply -f gpu-nvidia/cuda-vectoradd.yaml
    kubectl logs pod/cuda-vectoradd

nvidia-smi works inside a pod that was given a GPU, and inside the driver pod. Telemetry is modelled.
"""

_AMD_README = """# AMD GPUs (simulated)

The amdgpu driver is installed on the GPU nodes (`ssh gpu-worker-1 amd-smi`). Kubernetes does not offer the GPUs until
the ROCm device plugin runs.

    kubectl create -f gpu-amd/k8s-ds-amdgpu-dp.yaml
    kubectl describe node gpu-worker-1
    kubectl apply -f gpu-amd/amd-smi-pod.yaml
    kubectl logs pod/amd-smi

Telemetry is modelled.
"""

SAMPLE_FILES = {
    "nvidia": {
        "gpu-nvidia/README.md": _NVIDIA_README,
        "gpu-nvidia/cuda-vectoradd.yaml": """apiVersion: v1
kind: Pod
metadata:
  name: cuda-vectoradd
spec:
  restartPolicy: OnFailure
  containers:
  - name: cuda-vectoradd
    image: "nvcr.io/nvidia/k8s/cuda-sample:vectoradd-cuda12.5.0-ubuntu22.04"
    resources:
      limits:
        nvidia.com/gpu: 1
""",
    },
    "amd": {
        "gpu-amd/README.md": _AMD_README,
        "gpu-amd/k8s-ds-amdgpu-dp.yaml": """apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: amdgpu-device-plugin-daemonset
  namespace: kube-system
spec:
  selector:
    matchLabels:
      name: amdgpu-dp-ds
  template:
    metadata:
      labels:
        name: amdgpu-dp-ds
    spec:
      restartPolicy: Always
      nodeSelector:
        kubernetes.io/arch: amd64
      priorityClassName: system-node-critical
      tolerations:
      - key: CriticalAddonsOnly
        operator: Exists
      containers:
      - image: rocm/k8s-device-plugin
        name: amdgpu-dp-cntr
        securityContext:
          privileged: true
          capabilities:
            drop: ["ALL"]
        volumeMounts:
          - name: dp
            mountPath: /var/lib/kubelet/device-plugins
          - name: sys
            mountPath: /sys
      volumes:
        - name: dp
          hostPath:
            path: /var/lib/kubelet/device-plugins
        - name: sys
          hostPath:
            path: /sys
""",
        "gpu-amd/amd-smi-pod.yaml": """apiVersion: v1
kind: Pod
metadata:
  name: amd-smi
spec:
  restartPolicy: Never
  containers:
  - name: amd-smi
    image: rocm/pytorch:latest
    command: ["amd-smi"]
    resources:
      limits:
        amd.com/gpu: 1
""",
    },
}
