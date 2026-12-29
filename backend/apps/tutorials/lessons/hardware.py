"""GPU hardware, driver qualification, AI infrastructure and provisioning lessons.

GPU lessons run on the modelled GPU node: no GPU exists behind them and every figure is simulated.
"""
from __future__ import annotations

from apps.labs.provisioner.simulation.linux_labs import add_unit, mkdir, mkfile
from apps.vmware_sim import gpu_model
from apps.vmware_sim import gpu_shell
from apps.vmware_sim.gpu_fleet.amd import host as amd_host

from .base import Lesson, quiz, run, task
from .track_kit import after
from .util import service_is, text_of


def _values(env, path: str) -> dict:
    """name=value words of a file on a GPU node."""
    content = (env.state["fs"].get(path) or {}).get("c") or ""
    return dict(w.split("=", 1) for w in content.split() if "=" in w)


def _expect(path: str, wanted):
    """Task check: the file states these values; `wanted(env)` reads the truth from the node."""
    def check(env):
        got, truth = _values(env, path), wanted(env)
        return all(got.get(k) == v for k, v in truth.items()), f"{path} needs correct values for: {', '.join(truth)}."
    return check


# =========================================================================== NVIDIA hardware
def _nvidia_setup(env):
    gpu_shell.run_line(env.state, "systemctl start nvidia-fabricmanager nvidia-dcgm")


def _nvidia_inventory(env):
    gpus = env.state["gpus"]
    return {"gpus": str(len(gpus)), "nvswitches": str(gpu_model.sku_of(gpus[0])["nvswitch"][1])}


NVIDIA_HW = Lesson(
    slug="nvidia-hardware-inventory", tech="NVIDIA GPU", title="Read the hardware of an 8-GPU server", level="intermediate",
    minutes=20, summary="Count GPUs and NVSwitches on PCIe, read the NVLink fabric and check the management controller.",
    simple="An HGX server is a board of GPUs joined by switch chips, attached to the CPUs through PCIe.",
    analogy="A round table where everyone can talk to anyone, with one door to the rest of the building.",
    why="Acceptance, repairs and capacity plans all start from an accurate inventory.",
    words=(("PCIe", "the bus between CPU and devices"), ("NVSwitch", "chip that connects all GPUs over NVLink"),
           ("BMC", "management controller that works even when the OS is down"), ("SXM", "socketed GPU module on a baseboard")),
    diagram="flowchart TB\n  cpu[\"CPUs\"] --> pcie[\"PCIe switches\"]\n  pcie --> g[\"8 x GPU\"]\n  pcie --> nic[\"network adapters\"]\n  g <--> nvs[\"NVSwitch chips\"]\n  bmc[\"BMC\"] -.power and sensors.- g",
    parts=(("GPU module", "does the compute", "capacity is lost"), ("NVSwitch", "all-to-all bandwidth", "multi-GPU jobs fail"),
           ("PCIe", "host access", "a GPU disappears"), ("BMC", "out-of-band control", "a hung node needs a visit")),
    failures=(("Seven GPUs instead of eight", "lspci and dmesg", "drain, reset, then replace"), ("NVLink inactive", "nvidia-smi nvlink -s",
              "check Fabric Manager and the board"), ("Thermal slowdown", "temperatures and fans", "fix airflow")),
    real_world="Record serial numbers and firmware versions with the inventory; support cases ask for them.",
    setup=_nvidia_setup, sim_type="gpu", hostname="gpu-node-07",
    steps=(
        run("pci", "What is on the bus", "List PCI devices.", ["lspci"], [r"lspci"], how="3D controllers are GPUs; bridges to NVSwitch are listed too."),
        run("fabric", "Read the fabric", "Show the topology and the NVLink status.", ["nvidia-smi topo -m", "nvidia-smi nvlink -s"],
            [r"nvidia-smi\s+topo", r"nvidia-smi\s+nvlink"], how="Every GPU pair should use NVLink."),
        task("inventory", "Record the inventory", "Write gpus=N and nvswitches=N into /root/inventory.txt.",
             after(_expect("/root/inventory.txt", _nvidia_inventory), (r"lspci", "lspci")), ["echo gpus=8 nvswitches=6 > /root/inventory.txt"],
             ["Count the lines in lspci.", "echo gpus=... nvswitches=... > /root/inventory.txt"]),
        run("bmc", "Ask the controller", "Check chassis power and the hardware event log.",
            ["ipmitool chassis power status", "ipmitool sel list"], [r"ipmitool\s+chassis", r"ipmitool\s+sel"],
            how="This works through the BMC even if Linux is hung."),
        quiz("quiz", "Check your understanding", "What does NVSwitch add over direct links between pairs?",
             ["More video outputs", "Any GPU reaches any other at full bandwidth", "Lower power only", "A second CPU"], 1,
             "It makes the eight GPUs one fabric."),
    ),
)


def _held(env):
    holds = set(env.state["drv"].get("holds") or [])
    return {"nvidia-driver-535-server", "nvidia-fabricmanager-535"} <= holds, "The driver and Fabric Manager packages are not both held."


def _versions(env):
    pkgs = env.state["drv"]["pkgs"]
    return {"driver": pkgs["nvidia-driver"], "fabricmanager": pkgs["nvidia-fabricmanager"]}


QUALIFY = Lesson(
    slug="nvidia-driver-qualification", tech="NVIDIA GPU", title="Qualify a driver, then hold it", level="advanced", minutes=20,
    summary="Record the working versions, run diagnostics and stop unplanned upgrades.",
    simple="A fleet runs one tested combination of kernel, driver, fabric software and libraries until a new one has passed tests.",
    analogy="A recipe that is changed in the test kitchen before the restaurant.",
    why="An unattended package upgrade can take a training cluster down overnight.",
    words=(("qualification", "proof that a combination works"), ("package hold", "apt will not upgrade it"), ("canary node", "the first to change")),
    diagram="flowchart LR\n  new[\"candidate driver\"] --> canary[\"canary node\"] --> diag[\"diagnostics and jobs\"] --> ring[\"rollout in rings\"]\n  ring --> hold[\"hold versions\"]",
    parts=(("version record", "the baseline", "nobody knows what changed"), ("diagnostics", "evidence", "failures found by users"),
           ("hold", "no surprise upgrades", "driver and library mismatch")),
    failures=(("Version mismatch after patching", "apt history", "reboot or reload, then hold"), ("Fabric Manager will not start",
              "its version differs from the driver", "install the matching version"), ("CUDA app fails on new driver", "compatibility matrix", "roll back")),
    real_world="Keep the previous packages available so rollback does not depend on the internet.",
    setup=_nvidia_setup, sim_type="gpu", hostname="gpu-node-07",
    steps=(
        run("versions", "Read the versions", "Show the driver and what is already held.", ["nvidia-smi", "apt-mark showhold"],
            [r"nvidia-smi", r"apt-mark\s+showhold"], how="Nothing is held."),
        run("diag", "Run diagnostics", "Level 1 check.", ["dcgmi diag -r 1"], [r"dcgmi\s+diag"], how="All tests should pass before a baseline."),
        task("record", "Record the baseline", "Write driver=V and fabricmanager=V into /root/baseline.txt.",
             after(_expect("/root/baseline.txt", _versions), (r"nvidia-smi", "nvidia-smi"), (r"dcgmi\s+diag", "dcgmi diag -r 1")), ["echo driver=535.129.03 fabricmanager=535.129.03 > /root/baseline.txt"],
             ["nvidia-smi shows the driver version.", "Both must match."]),
        task("hold", "Hold the packages", "Hold nvidia-driver-535-server and nvidia-fabricmanager-535.", _held,
             ["apt-mark hold nvidia-driver-535-server nvidia-fabricmanager-535"], ["apt-mark hold PACKAGE PACKAGE"]),
        quiz("quiz", "Check your understanding", "Why must Fabric Manager match the driver version?",
             ["Licensing", "They share an interface that changes between releases", "It does not", "To save disk"], 1,
             "A mismatched Fabric Manager fails to start."),
    ),
)


# =========================================================================== AMD hardware
def _amd_setup(env):
    amd_host.amd_world(env.state, installed="6.2")


def _amd_inventory(env):
    return {"gpus": str(len(amd_host.managed(env.state)["gpus"]))}


AMD_HW = Lesson(
    slug="amd-hardware-inventory", tech="AMD GPU", title="Read the hardware of an Instinct server", level="intermediate", minutes=20,
    summary="Inventory the accelerators, their links, partitioning and memory health.",
    simple="Instinct accelerators are joined by Infinity Fabric and can be split into partitions.",
    analogy="A team that can work as eight large desks or many small ones.",
    why="Schedulers and repairs need to know what is physically there.",
    words=(("OAM", "accelerator module form factor"), ("xGMI", "GPU-to-GPU link"), ("partition mode", "how one device is split"),
           ("bad page", "memory retired after errors")),
    diagram="flowchart TB\n  cpu[\"CPUs\"] --> pcie[\"PCIe\"] --> g[\"8 x Instinct\"]\n  g <--> x[\"xGMI mesh\"]\n  bmc[\"BMC\"] -.sensors.- g",
    parts=(("accelerator", "compute and HBM", "capacity lost"), ("xGMI", "peer bandwidth", "collectives slow down"),
           ("partitioning", "shares a device", "wasted capacity"), ("ECC", "protects memory", "silent wrong results")),
    failures=(("A link is down", "amd-smi xgmi", "reset, then replace"), ("Bad pages growing", "amd-smi bad-pages", "plan replacement"),
              ("Device missing", "lspci and dmesg", "check driver and seating")),
    real_world="Take the same readings before and after any repair and attach both to the ticket.",
    setup=_amd_setup, sim_type="gpu", hostname="gpu-node-07",
    steps=(
        run("list", "List and describe", "List the accelerators and their static data.", ["amd-smi list", "amd-smi static"],
            [r"amd-smi\s+list", r"amd-smi\s+static"], how="Each has a BDF address and UUID."),
        run("links", "Links", "Show topology and xGMI state.", ["amd-smi topology", "amd-smi xgmi"],
            [r"amd-smi\s+topology", r"amd-smi\s+xgmi"], how="All links should be up."),
        task("inventory", "Record the inventory", "Write gpus=N into /root/inventory.txt.",
             after(_expect("/root/inventory.txt", _amd_inventory), (r"amd-smi\s+list", "amd-smi list")),
             ["echo gpus=8 > /root/inventory.txt"], ["Count amd-smi list."]),
        run("health", "Memory health", "Check partitioning and retired pages.", ["amd-smi partition", "amd-smi bad-pages"],
            [r"amd-smi\s+partition", r"amd-smi\s+bad-pages"], how="A healthy card has no bad pages."),
        quiz("quiz", "Check your understanding", "What carries data between Instinct GPUs in the same server?",
             ["USB", "xGMI / Infinity Fabric", "The management network", "SATA"], 1, "It avoids going through the CPU."),
    ),
)


# =========================================================================== AI infrastructure
_CAPACITY_EVIDENCE = (r"nvidia-smi\s+-L", "nvidia-smi -L")


def _capacity(env):
    per_node = len(env.state["gpus"])
    return {"gpus_per_node": str(per_node), "nodes": str((30 + per_node - 1) // per_node)}


AI_ARCH = Lesson(
    slug="ai-infrastructure-architecture", tech="AI infrastructure", title="The layers of an AI platform", level="beginner", minutes=20,
    summary="Walk one node from GPU to Kubernetes and size a cluster for a job.",
    simple="An AI platform is hardware, a driver, a container runtime, an orchestrator and then the workloads.",
    analogy="A power station, the grid, the sockets and then the appliances.",
    why="You can only troubleshoot or size what you can picture layer by layer.",
    words=(("node", "one server"), ("orchestrator", "places containers on nodes"), ("training", "building a model"),
           ("inference", "serving a model")),
    diagram="flowchart TB\n  w[\"training jobs and inference services\"] --> k[\"Kubernetes or Slurm\"]\n  k --> r[\"container runtime and GPU toolkit\"]\n  r --> d[\"driver\"]\n  d --> h[\"GPUs, CPUs, NICs\"]\n  s[\"shared storage\"] --- w\n  m[\"monitoring\"] --- h",
    parts=(("compute fabric", "node to node traffic", "multi-node jobs crawl"), ("storage", "datasets and checkpoints", "GPUs wait for data"),
           ("runtime toolkit", "exposes GPUs to containers", "pods see none"), ("monitoring", "health and use", "idle or broken nodes go unseen")),
    failures=(("Pod pending: insufficient GPU", "node allocatable", "free or add capacity"), ("Low GPU utilisation", "data loading and network",
              "fix the bottleneck"), ("Job dies on one node", "that node's logs", "cordon and drain")),
    real_world="Size for failures too: one node in repair must not stop the schedule.",
    setup=_nvidia_setup, sim_type="gpu", hostname="gpu-node-07",
    steps=(
        run("gpu", "Bottom layer", "List the GPUs.", ["nvidia-smi -L"], [r"nvidia-smi\s+-L"], how="The hardware the platform sells."),
        run("runtime", "Runtime layer", "Check containerd and the kubelet.", ["systemctl status containerd", "systemctl status kubelet"],
            [r"systemctl\s+status\s+containerd", r"systemctl\s+status\s+kubelet"], how="Both must run for pods to get GPUs."),
        task("size", "Size a cluster", "A job needs 30 GPUs. Write gpus_per_node=N and nodes=N to /root/capacity.txt.",
             after(_expect("/root/capacity.txt", _capacity), _CAPACITY_EVIDENCE), ["echo gpus_per_node=8 nodes=4 > /root/capacity.txt"],
             ["Count this node's GPUs.", "Round up: part of a node is still a node."]),
        run("observe", "Watch it", "Run the diagnostic your monitoring would.", ["dcgmi diag -r 1"], [r"dcgmi\s+diag"],
            how="Fleet health is this, everywhere, continuously."),
        quiz("quiz", "Check your understanding", "GPUs sit at 20% during training. What do you check first?",
             ["Buy more GPUs", "Whether data loading or the network is keeping them waiting", "Change the model", "Reinstall Linux"], 1,
             "Idle accelerators usually wait on something else."),
    ),
)


# =========================================================================== provisioning
_ROSTER = "name,mac,ip\ngpu01,02:00:00:00:00:01,10.20.0.11\ngpu02,02:00:00:00:00:02,10.20.0.12\ngpu03,02:00:00:00:00:03,10.20.0.12\n"


def _provision_setup(env):
    s = env.state
    mkdir(s, "/srv/provision")
    mkfile(s, "/usr/sbin/dnsmasq", "dnsmasq\n", "755")
    mkfile(s, "/srv/provision/nodes.csv", _ROSTER)
    mkfile(s, "/etc/dnsmasq.conf", "interface=eth0\ndhcp-range=10.20.0.100,10.20.0.150,12h\n")
    add_unit(s, "dnsmasq", "[Unit]\nDescription=DHCP and TFTP\n\n[Service]\nExecStart=/usr/sbin/dnsmasq -k\n\n"
             "[Install]\nWantedBy=multi-user.target\n")


def _unique(env):
    rows = [x.split(",") for x in (text_of(env, "/srv/provision/nodes.csv") or "").split()[1:]]
    ok = len(rows) == 3 and all(len(r) == 3 for r in rows) and all(len({r[i] for r in rows}) == 3 for i in range(3))
    return ok, "nodes.csv needs three nodes with unique names, MACs and IP addresses."


def _pxe(env):
    lines = (text_of(env, "/etc/dnsmasq.conf") or "").split()
    ok = "enable-tftp" in lines and "tftp-root=/srv/tftp" in lines and "dhcp-boot=grubx64.efi" in lines
    return ok, "dnsmasq.conf needs enable-tftp, tftp-root=/srv/tftp and dhcp-boot=grubx64.efi."


PROVISION = Lesson(
    slug="baremetal-pxe-provisioning", tech="Bare metal", title="Prepare network installation for new nodes", level="intermediate",
    minutes=25, summary="Check the node roster, enable network boot and start the boot service.",
    simple="A new server asks the network for an address and a boot file, then installs itself.",
    analogy="A new starter who is handed a badge and a first-day script at the door.",
    why="Clusters are built by the dozen; nobody installs them with a USB stick.",
    words=(("PXE", "boot from the network"), ("DHCP", "hands out the address"), ("TFTP", "serves the boot file")),
    diagram="sequenceDiagram\n  participant N as new node\n  participant D as dnsmasq\n  N->>D: DHCP discover\n  D->>N: address and boot file name\n  N->>D: TFTP get grubx64.efi\n  N->>N: install",
    parts=(("roster", "maps MAC to name and IP", "two nodes collide"), ("DHCP", "address and file", "node sits at PXE"),
           ("TFTP root", "holds the loader", "file not found")),
    failures=(("PXE timeout", "is dnsmasq running? same VLAN?", "start it, fix the network"), ("Two nodes flap", "duplicate IP", "correct the roster"),
              ("File not found", "tftp-root and name", "put the file there")),
    real_world="Tools such as MAAS manage this, and use the BMC to power nodes on for installation.",
    setup=_provision_setup, cwd="/srv/provision",
    steps=(
        run("roster", "Read the roster", "Something is wrong in it.", ["cat nodes.csv"], [r"cat\s+\S*nodes\.csv"], how="Look at the addresses."),
        task("unique", "Fix the roster", "Give gpu03 the address 10.20.0.13.", _unique,
             ["sed -i 's/^gpu03,02:00:00:00:00:03,10.20.0.12/gpu03,02:00:00:00:00:03,10.20.0.13/' nodes.csv"], ["sed -i on the gpu03 line."]),
        task("pxe", "Enable network boot", "Add TFTP and the UEFI boot file to /etc/dnsmasq.conf.", _pxe,
             ["echo enable-tftp >> /etc/dnsmasq.conf", "echo tftp-root=/srv/tftp >> /etc/dnsmasq.conf",
              "echo dhcp-boot=grubx64.efi >> /etc/dnsmasq.conf"], ["Three lines, appended with >>."]),
        task("serve", "Start the service", "Run dnsmasq now and at boot.",
             lambda env: (service_is(env, "dnsmasq", active="active", enabled="enabled"), "dnsmasq is not active and enabled."),
             ["systemctl enable --now dnsmasq"], ["systemctl enable --now"]),
        run("logs", "Watch it", "Read its journal.", ["journalctl -u dnsmasq --no-pager"], [r"journalctl\s+.*dnsmasq"],
            how="A booting node's requests appear here."),
        quiz("quiz", "Check your understanding", "A node gets an address but no boot file. What do you check?",
             ["The monitor", "The dhcp-boot and TFTP settings", "The GPU driver", "DNS"], 1, "DHCP worked; the next stage failed."),
    ),
)

LESSONS = (NVIDIA_HW, QUALIFY, AMD_HW, AI_ARCH, PROVISION)
