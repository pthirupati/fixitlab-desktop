"""NVIDIA gaps: GPUDirect, vGPU and DGX tooling."""
from .product_kit import NAME, plab, verdict


def _gdr(w):
    m, n, a = w["module"]["nvidia_peermem"], w["nccl"]["env"], w["platform"]["acs"]
    good = m["loaded"] and n["NCCL_NET_GDR_LEVEL"] != "0" and not a["enabled"] and n["NCCL_IB_DISABLE"] == "0"
    return verdict(good, "NCCL INFO Channel 00: via NET/IB/0/GDRDMA; 2-node allreduce 24 GB/s", "NCCL INFO: via NET/Socket or NET/IB/0 (no GDRDMA); 2-node allreduce 3 GB/s")


plab("gpu", "gpu-gpudirect-rdma-off", "hard", "Multi-Node Training Bounces Through Host Memory",
     ticket="INC-9501: two-node training runs at a fraction of the expected bandwidth: GPUDirect RDMA is not in use.", symptom="NCCL does not report GDRDMA.",
     goal="NCCL moves data GPU to NIC directly over InfiniBand.",
     world={"module": {"nvidia_peermem": {"loaded": False}}, "platform": {"acs": {"enabled": True}}, "nccl": {"env": {"NCCL_NET_GDR_LEVEL": "0", "NCCL_IB_DISABLE": "1", "NCCL_SOCKET_IFNAME": "eth0"}}},
     verbs=[("show", "lsmod-peermem", "module"), ("set", "modprobe", "module", {"--load": "loaded"}), ("show", "pci-acs show", "platform"), ("set", "pci-acs set", "platform", {"--enabled": "enabled"}),
            ("show", "job-env show", "nccl"), ("set", "job-env set", "nccl", {"--gdr-level": "NCCL_NET_GDR_LEVEL", "--ib-disable": "NCCL_IB_DISABLE", "--socket-ifname": "NCCL_SOCKET_IFNAME"}),
            ("run", "nccl-test", _gdr)],
     tasks=[("The peer memory module is loaded", ("module/nvidia_peermem/loaded", True)), ("PCIe ACS is off on the switch ports", ("platform/acs/enabled", False)),
            ("NCCL uses InfiniBand with GPUDirect allowed", [("nccl/env/NCCL_IB_DISABLE", "0"), ("nccl/env/NCCL_NET_GDR_LEVEL", lambda v: v != "0")]), ("The test reports GDRDMA", lambda w: _gdr(w)[0])],
     keep=("The control network interface is unchanged", ("nccl/env/NCCL_SOCKET_IFNAME", "eth0")),
     fix=["modprobe nvidia_peermem --load true", "pci-acs set acs --enabled false", "job-env set env --gdr-level PHB --ib-disable 0", "nccl-test"],
     damage=[["job-env set env --socket-ifname lo"]],
     hints=["`nccl-test` shows the path NCCL picks.", "Check the kernel module, ACS and the job environment.", "nvidia_peermem lets the NIC register GPU memory."], learn=["GPUDirect RDMA prerequisites", "NCCL transport selection"])


def _vgpu(w):
    h, v = w["host"]["esxi-01"], w["vm"]["vdi-gpu-01"]
    good = h["graphics-type"] == "shared-direct" and h["manager-version"].split(".")[0] == v["guest-driver"].split(".")[0] and v["profile"] == "grid_a100-8c" and v["license"] == "licensed"
    return verdict(good, "nvidia-smi vgpu: 1 vGPU A100-8C; guest licensed, full speed", "guest: driver fails to load or runs unlicensed (throttled)")


def _vgpu_lic(w, name, opts):
    v = w["vm"]["vdi-gpu-01"]
    if w["license-client"]["token"]["server"] != "dls.fixitlab.local":
        return False, "failed to acquire license: cannot reach the license server"
    v["license"] = "licensed"
    return True, "License acquired"


plab("gpu", "gpu-vgpu-guest-unlicensed", "medium", "vGPU Guest Is Slow and Unlicensed",
     ticket="INC-9508: vdi-gpu-01 needs an 8 GB vGPU on esxi-01. The host is set to passthrough-only mode, guest and host driver branches differ, and the licence server is wrong.",
     symptom="The guest driver does not match and no licence is held.", goal="The guest gets an 8C profile, a matching driver and a licence from dls.fixitlab.local.",
     world={"host": {"esxi-01": {"graphics-type": "shared", "manager-version": "550.90"}}, "vm": {"vdi-gpu-01": {"profile": "grid_a100-40c", "guest-driver": "535.161", "license": "unlicensed"}},
            "license-client": {"token": {"server": "nls.old.local"}}},
     verbs=[("show", "esxcli graphics host get", "host"), ("set", "esxcli graphics host set", "host", {"--host": NAME, "--default-type": ("graphics-type", ["shared", "shared-direct"]), "--manager-version": "manager-version"}),
            ("show", "nvidia-smi vgpu -q", "vm"), ("set", "govc vm.vgpu.change", "vm", {"-vm": NAME, "-profile": ("profile", ["grid_a100-4c", "grid_a100-8c", "grid_a100-40c"])}),
            ("set", "guest driver-install", "vm", {"--vm": NAME, "--version": "guest-driver"}), ("show", "guest license-config show", "license-client"), ("set", "guest license-config set", "license-client", {"--server": "server"}),
            ("do", "guest license-acquire", _vgpu_lic), ("run", "guest nvidia-smi", _vgpu)],
     tasks=[("The host uses Shared Direct graphics", ("host/esxi-01/graphics-type", "shared-direct")), ("The VM has the 8C profile and a 550 guest driver", [("vm/vdi-gpu-01/profile", "grid_a100-8c"), ("vm/vdi-gpu-01/guest-driver", lambda v: v.startswith("550."))]), ("The guest holds a licence", lambda w: _vgpu(w)[0])],
     keep=("The host vGPU manager is not changed", ("host/esxi-01/manager-version", "550.90")),
     fix=["esxcli graphics host set --host esxi-01 --default-type shared-direct", "govc vm.vgpu.change -vm vdi-gpu-01 -profile grid_a100-8c", "guest driver-install --vm vdi-gpu-01 --version 550.90",
          "guest license-config set --server dls.fixitlab.local", "guest license-acquire", "guest nvidia-smi"],
     damage=[["esxcli graphics host set --host esxi-01 --manager-version 535.00"]],
     hints=["Check host mode, VM profile, driver and licence.", "Guest and host drivers must be from the same branch (550).", "C-series profiles are for compute."], learn=["vGPU profiles", "vGPU licensing"])


def _dgx(w):
    s, b, c = w["service"], w["bmc"]["sel"], w["check"]["nvsm"]
    good = all(x["state"] == "active" for x in s.values()) and b["fan-3"] == "cleared" and c["result"] == "healthy"
    return verdict(good, "nvsm show health: Health check summary: Healthy", "nvsm show health: Unhealthy (service down, or an uncleared fan alert)")


def _nvsm_dump(w, name, opts):
    w["check"]["nvsm"]["dump"] = "collected"
    return True, "Writing output to /tmp/nvsm-health-dgx-01.tar.xz"


def _fan_replace(w, name, opts):
    if w["check"]["nvsm"]["dump"] != "collected":
        return False, "support policy: collect the health dump before replacing parts"
    w["bmc"]["sel"]["fan-3"] = "cleared"
    return True, "fan module 3 replaced; event cleared"


def _dgx_health(w, name, opts):
    good = all(x["state"] == "active" for x in w["service"].values()) and w["bmc"]["sel"]["fan-3"] == "cleared"
    w["check"]["nvsm"]["result"] = "healthy" if good else "unhealthy"
    return good, f"Health check summary: {'Healthy' if good else 'Unhealthy'}"


plab("gpu", "gpu-dgx-nvsm-health", "medium", "DGX Node Reports Unhealthy",
     ticket="INC-9515: dgx-01 is flagged Unhealthy: DCGM and NVSM services are stopped and fan module 3 raised a BMC event. NVIDIA support needs a dump before any part is replaced.",
     symptom="nvsm reports unhealthy.", goal="A support dump is collected, the fan is replaced, services run and health is clean.",
     world={"service": {"nvidia-dcgm": {"state": "inactive"}, "nvsm": {"state": "inactive"}, "nvidia-fabricmanager": {"state": "active"}}, "bmc": {"sel": {"fan-3": "asserted"}}, "check": {"nvsm": {"result": "unhealthy", "dump": "-"}}},
     verbs=[("list", "dgx-services", "service"), ("set", "dgx-service start", "service", {"--unit": NAME, "--state": ("state", ["active", "inactive"])}), ("show", "ipmitool sel", "bmc"),
            ("do", "nvsm dump health", _nvsm_dump), ("do", "dgx-fru replace-fan3", _fan_replace), ("do", "nvsm show health", _dgx_health), ("run", "dgx-status", _dgx)],
     tasks=[("The health dump is collected", ("check/nvsm/dump", "collected")), ("DCGM and NVSM are running", [("service/nvidia-dcgm/state", "active"), ("service/nvsm/state", "active")]), ("The fan event is cleared", ("bmc/sel/fan-3", "cleared")), ("nvsm reports Healthy", lambda w: _dgx(w)[0])],
     keep=("Fabric Manager stays running", ("service/nvidia-fabricmanager/state", "active")),
     fix=["nvsm dump health", "dgx-service start --unit nvidia-dcgm --state active", "dgx-service start --unit nvsm --state active", "dgx-fru replace-fan3", "nvsm show health"],
     damage=[["dgx-service start --unit nvidia-fabricmanager --state inactive"]],
     hints=["`nvsm show health` and the BMC event log.", "Collect the dump first.", "Then services and the part."], learn=["DGX NVSM", "Support data before repair"], limits=("`dgx-service` and `dgx-fru` stand in for systemctl and the hands-on replacement.",))
