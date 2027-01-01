"""AMD gaps: SR-IOV virtual functions and the AMD GPU Operator."""
from .product_kit import NAME, plab, verdict


def _sriov(w):
    b, d, v = w["bios"]["host"], w["driver"]["gim"], w["gpu"]["0000:c1:00.0"]
    good = b["iommu"] and b["sriov"] and d["loaded"] and v["num-vfs"] == 1 and w["vm"]["ml-vm-01"]["device"] == "0000:c1:02.0"
    return verdict(good, "guest ml-vm-01: amd-smi list shows one GPU (VF)", "guest ml-vm-01: no AMD GPU present")


plab("amd", "amd-sriov-virtual-function", "hard", "Virtual Machine Sees No AMD GPU Virtual Function",
     ticket="CHG-9601: share an Instinct GPU with ml-vm-01 through SR-IOV. BIOS virtualisation options are off and no virtual function exists.", symptom="The guest has no GPU.",
     goal="One virtual function is created and assigned to ml-vm-01.",
     world={"bios": {"host": {"iommu": False, "sriov": False}}, "driver": {"gim": {"loaded": False}}, "gpu": {"0000:c1:00.0": {"num-vfs": 0, "total-vfs": 8}}, "vm": {"ml-vm-01": {"device": "-"}}},
     verbs=[("show", "bios-settings show", "bios"), ("set", "bios-settings set", "bios", {"--iommu": "iommu", "--sriov": "sriov"}), ("show", "lsmod-gim", "driver"), ("set", "modprobe", "driver", {"--load": "loaded"}),
            ("show", "lspci-sriov", "gpu"), ("do", "sriov-numvfs", lambda w, n, o: _numvfs(w, o), {"--count": "n"}), ("set", "virsh attach-device", "vm", {"--domain": NAME, "--pci": ("device", ["0000:c1:02.0", "0000:c1:00.0"])}),
            ("run", "guest-amd-smi", _sriov)],
     tasks=[("IOMMU and SR-IOV are enabled in firmware", [("bios/host/iommu", True), ("bios/host/sriov", True)]), ("The host driver is loaded and one VF exists", [("driver/gim/loaded", True), ("gpu/0000:c1:00.0/num-vfs", 1)]), ("The VF is assigned and visible in the guest", lambda w: _sriov(w)[0])],
     keep=("The physical function is not passed through to the guest", ("vm/ml-vm-01/device", lambda v: v != "0000:c1:00.0")),
     fix=["bios-settings set host --iommu true --sriov true", "modprobe gim --load true", "sriov-numvfs --count 1", "virsh attach-device --domain ml-vm-01 --pci 0000:c1:02.0", "guest-amd-smi"],
     damage=[["virsh attach-device --domain ml-vm-01 --pci 0000:c1:00.0"]],
     hints=["Check firmware, driver, then VFs.", "Without IOMMU and SR-IOV no VF can be created.", "Assign the virtual function (…:02.0), not the physical one."], learn=["SR-IOV", "Passing a VF to a guest"], limits=("`bios-settings` and `sriov-numvfs` stand in for firmware setup and writing sriov_numvfs.",))


def _numvfs(w, opts):
    if not (w["bios"]["host"]["sriov"] and w["driver"]["gim"]["loaded"]):
        return False, "write error: Function not implemented (SR-IOV disabled or no host driver)"
    w["gpu"]["0000:c1:00.0"]["num-vfs"] = int(str(opts.get("--count", "0")) if str(opts.get("--count", "0")).isdigit() else 0)
    return True, ""


def _op(w):
    n, c, p = w["label"]["gpu-worker-01"], w["deviceconfig"]["default"], w["pod"]["rocm-train"]
    good = n["feature.node.kubernetes.io/amd-gpu"] == "true" and c["device-plugin"] and c["driver-version"] == "6.4" and p["resource"] == "amd.com/gpu"
    return verdict(good, "kubectl get pod rocm-train: Running on gpu-worker-01", "kubectl describe pod rocm-train: 0/3 nodes: Insufficient amd.com/gpu (or nvidia.com/gpu)")


plab("amd", "amd-gpu-operator-deviceconfig", "medium", "ROCm Pod Stays Pending Under the AMD GPU Operator",
     ticket="INC-9608: rocm-train is Pending. The AMD GPU Operator is installed but the node is unlabelled, the DeviceConfig has the device plugin off, and the pod asks for an NVIDIA resource.",
     symptom="0/3 nodes are available.", goal="The node advertises amd.com/gpu and the pod runs.",
     world={"label": {"gpu-worker-01": {"feature.node.kubernetes.io/amd-gpu": "false"}}, "deviceconfig": {"default": {"driver-version": "6.4", "device-plugin": False}}, "pod": {"rocm-train": {"resource": "nvidia.com/gpu", "limit": 1}}},
     verbs=[("show", "kubectl get node-labels", "label"), ("set", "kubectl label node", "label", {"--node": NAME, "--amd-gpu": "feature.node.kubernetes.io/amd-gpu"}),
            ("show", "kubectl get deviceconfig", "deviceconfig"), ("set", "kubectl patch deviceconfig", "deviceconfig", {"--name": NAME, "--enable-device-plugin": "device-plugin", "--driver-version": "driver-version"}),
            ("show", "kubectl get pod-spec", "pod"), ("set", "kubectl set resources", "pod", {"--pod": NAME, "--resource": "resource", "--limit": "limit"}), ("run", "kubectl describe pod", _op)],
     tasks=[("The node carries the AMD GPU label", ("label/gpu-worker-01/feature.node.kubernetes.io/amd-gpu", "true")), ("The DeviceConfig runs the device plugin", ("deviceconfig/default/device-plugin", True)), ("The pod requests amd.com/gpu and runs", lambda w: _op(w)[0])],
     keep=("The driver version stays pinned and the pod asks for one GPU", [("deviceconfig/default/driver-version", "6.4"), ("pod/rocm-train/limit", 1)]),
     fix=["kubectl label node gpu-worker-01 --amd-gpu true", "kubectl patch deviceconfig default --enable-device-plugin true", "kubectl set resources rocm-train --resource amd.com/gpu", "kubectl describe pod"],
     damage=[["kubectl set resources rocm-train --limit 8"]],
     hints=["Describe the pod.", "The operator acts on labelled nodes according to the DeviceConfig.", "AMD's resource name is amd.com/gpu."], learn=["AMD GPU Operator", "Extended resources"], limits=("`kubectl get node-labels` and `pod-spec` show just the fields that matter here.",))
