"""GPU node architecture: one lesson for the NVIDIA stack and one for the AMD ROCm stack.

Both run on the modelled GPU node (sim_type "gpu"): no GPU exists behind them and every figure is simulated.
"""
from __future__ import annotations

from apps.vmware_sim import gpu_shell
from apps.vmware_sim.gpu_fleet.amd import host as amd_host

from .base import Lesson, quiz, read, run, task


# =========================================================================== NVIDIA
def _nvidia_setup(env):
    S = env.state
    gpu_shell.run_line(S, "systemctl start nvidia-fabricmanager nvidia-dcgm")
    gpu_shell.run_line(S, "systemctl disable --now nvidia-persistenced")
    for g in S["gpus"]:
        g["pm"] = False


def _persistent(env):
    S = env.state
    svc = S["services"]["nvidia-persistenced"]
    ok = bool(svc["enabled"]) and svc["active"] == "active" and all(g["pm"] for g in S["gpus"])
    return ok, "nvidia-persistenced is not both enabled and running."


NVIDIA = Lesson(
    slug="nvidia-gpu-node-architecture", tech="NVIDIA GPU", title="How an NVIDIA GPU node is put together",
    level="beginner", minutes=20,
    summary="Follow the stack from the PCIe device to CUDA, NVLink, DCGM and the container runtime on a simulated node.",
    simple="A GPU is a second computer inside the server. The driver is how Linux talks to it, and CUDA is how programs "
           "give it work.",
    analogy="The GPU is a factory floor, the kernel driver is the front door, CUDA is the order form and DCGM is the "
            "health inspector.",
    why="A training or inference job fails when any one layer disagrees with the next; you fix it faster when you know "
        "the layers.",
    words=(("kernel driver", "modules (nvidia, nvidia_uvm) that control the device"),
           ("CUDA driver", "libcuda, shipped with the driver; applications bring the toolkit"),
           ("NVLink / NVSwitch", "the GPU-to-GPU fabric"), ("DCGM", "data-centre health checks and metrics"),
           ("persistence", "keeping the driver initialised while no program uses the GPU")),
    diagram="flowchart TB\n  app[\"framework: PyTorch, vLLM\"] --> cuda[\"CUDA runtime and NCCL\"]\n  cuda --> lib[\"libcuda\"]\n"
            "  lib --> mod[\"kernel modules nvidia, nvidia_uvm\"]\n  mod --> gpu[\"GPUs on PCIe\"]\n  gpu <--> nvl[\"NVLink / NVSwitch\"]\n"
            "  fm[\"Fabric Manager\"] --> nvl\n  dcgm[\"DCGM\"] --> mod\n  ctk[\"container toolkit\"] --> lib",
    parts=(("kernel driver", "drives the hardware", "nvidia-smi cannot talk to the driver"),
           ("Fabric Manager", "configures NVSwitch on multi-GPU boards", "CUDA cannot initialise on NVSwitch systems"),
           ("container toolkit", "puts devices and libraries into containers", "containers see no GPU"),
           ("DCGM", "diagnostics and telemetry", "faults are found by failed jobs instead")),
    failures=(("Driver/library version mismatch", "nvidia-smi; lsmod", "reload the modules or reboot after an upgrade"),
              ("GPU has fallen off the bus (Xid 79)", "dmesg | grep -i xid", "drain the node and collect a bug report"),
              ("Slow first start", "nvidia-smi persistence column", "run nvidia-persistenced")),
    real_world="Node acceptance is the same walk: list the devices, check the modules and fabric, run DCGM, then schedule work.",
    setup=_nvidia_setup, sim_type="gpu", hostname="gpu-node-07",
    steps=(
        read("layers", "The layers", "Read the diagram from the bottom up: hardware, kernel modules, user-space libraries, "
             "then frameworks. Upgrades must keep neighbouring layers compatible."),
        run("see", "Find the GPUs", "List the GPUs, the loaded modules and how the GPUs are connected.",
            ["nvidia-smi -L", "lsmod", "nvidia-smi topo -m"], [r"nvidia-smi\s+-L", r"lsmod", r"nvidia-smi\s+topo\s+-m"],
            how="Each GPU has a UUID; the topology matrix says whether two GPUs talk over NVLink or PCIe."),
        task("persist", "Keep the driver initialised", "Persistence is off on this node. Enable it the supported way.",
             _persistent, ["systemctl enable --now nvidia-persistenced"],
             ["It is a service, not only a flag.", "systemctl enable --now starts it now and at boot."]),
        run("health", "Ask DCGM", "Run the quick diagnostic.", ["dcgmi diag -r 1"], [r"dcgmi\s+diag"],
            how="Run level 1 is a short software and device check; longer levels stress the hardware."),
        quiz("quiz", "Check your understanding", "After a driver package upgrade nvidia-smi reports a version mismatch. Why?",
             ["The GPU is broken", "The old kernel module is still loaded under the new library", "CUDA is not installed",
              "Persistence mode is on"], 1,
             "The package replaces files at once; the running module changes only when it is reloaded or after a reboot."),
    ),
)


# =========================================================================== AMD
def _amd_setup(env):
    node = amd_host.amd_world(env.state, installed="6.2")
    node["users"]["vllm"] = ["vllm"]
    node["kfd_groups"] = False


def _groups(env):
    have = amd_host.managed(env.state)["users"]["vllm"]
    return {"render", "video"} <= set(have), "The vllm user is not in both the render and video groups."


AMD = Lesson(
    slug="amd-rocm-node-architecture", tech="AMD GPU", title="How an AMD Instinct ROCm node is put together",
    level="beginner", minutes=20,
    summary="Follow the stack from the accelerator to amdgpu, the KFD device, ROCm, RCCL and containers on a simulated node.",
    simple="amdgpu is the Linux driver, ROCm is the software programs use to compute, and /dev/kfd is the door between them.",
    analogy="amdgpu runs the machine room, /dev/kfd is its service hatch and group membership is the key to the hatch.",
    why="Most first failures on a ROCm node are a missing module, a release mismatch or a user without device access.",
    words=(("amdgpu", "the kernel driver, built with DKMS from the amdgpu-dkms package"),
           ("KFD", "the compute interface, /dev/kfd"), ("ROCm", "user-space libraries, compilers and tools"),
           ("RCCL", "collective communication between GPUs, the counterpart of NCCL"),
           ("xGMI", "the Infinity Fabric link between Instinct GPUs")),
    diagram="flowchart TB\n  app[\"framework: PyTorch, vLLM\"] --> rocm[\"ROCm: HIP and RCCL\"]\n  rocm --> kfd[\"/dev/kfd and /dev/dri\"]\n"
            "  kfd --> drv[\"amdgpu kernel module\"]\n  drv --> gpu[\"Instinct GPUs\"]\n  gpu <--> xgmi[\"xGMI fabric\"]\n  smi[\"amd-smi\"] --> drv",
    parts=(("amdgpu-dkms", "drives the hardware on the running kernel", "no devices after a kernel update"),
           ("render and video groups", "grant access to the device files", "permission denied for non-root users"),
           ("ROCm userspace", "HIP, RCCL and tools", "applications cannot start"),
           ("amd-smi", "management and telemetry", "no view of health or partitions")),
    failures=(("Permission denied on /dev/kfd", "id USER", "usermod -aG render,video USER, then log in again"),
              ("Module amdgpu not found", "dkms status; uname -r", "install headers and rebuild with DKMS"),
              ("Uncorrectable ECC errors", "amd-smi metric -e; amd-smi bad-pages", "drain, reset, validate, replace if it returns")),
    real_world="A container gets the same access through --device=/dev/kfd, --device=/dev/dri and the video group.",
    setup=_amd_setup, sim_type="gpu", hostname="gpu-node-07",
    steps=(
        read("layers", "The layers", "From the bottom: accelerators, the amdgpu module, the device files, ROCm, then frameworks."),
        run("see", "Find the GPUs and the driver", "List the accelerators, the modules and what DKMS has built.",
            ["amd-smi list", "lsmod", "dkms status"], [r"amd-smi\s+list", r"lsmod", r"dkms\s+status"],
            how="DKMS shows one built amdgpu module per kernel."),
        run("who", "Check device access", "Look at the groups of the service user vllm.", ["id vllm"], [r"id\s+vllm"],
            how="render and video are missing, so this user cannot open the devices."),
        task("access", "Grant access", "Add vllm to the render and video groups.", _groups, ["usermod -aG render,video vllm"],
             ["usermod -aG appends groups without removing the existing ones.", "Two groups, comma separated."]),
        run("temps", "Read the sensors", "Check temperatures with amd-smi.", ["amd-smi metric -t"], [r"amd-smi\s+metric"],
            how="These temperatures are modelled, not measured."),
        quiz("quiz", "Check your understanding", "Which device file must a ROCm compute container be given in addition to /dev/dri?",
             ["/dev/nvidia0", "/dev/kfd", "/dev/fuse", "/dev/loop0"], 1,
             "ROCm compute goes through the KFD interface, so the container needs /dev/kfd as well as /dev/dri."),
    ),
)

LESSONS = (NVIDIA, AMD)
