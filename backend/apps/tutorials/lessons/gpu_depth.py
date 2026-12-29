"""Deeper GPU lessons: operations, troubleshooting, failure and recovery for NVIDIA, AMD and the platform around them.

They run on the modelled GPU node: no GPU exists behind them and every figure is simulated.  Commands follow NVIDIA's
`nvidia-smi`, DCGM, MIG and Xid documentation and AMD's `amd-smi` documentation.  NVIDIA and AMD stay apart.
"""
from __future__ import annotations

from apps.vmware_sim import gpu_model, gpu_shell
from apps.vmware_sim.gpu_fleet.amd import host as amd_host

from .track_kit import after, lesson, see, task

_NODE = "gpu-node-07"
_NEW_KERNEL = "5.15.0-105-generic"
_DAEMONS = ("nvidia-persistenced", "nvidia-dcgm", "nvidia-fabricmanager", "dcgm-exporter")


def _run(env, line: str) -> None:
    gpu_shell.run_line(env.state, line)


def _nvidia(env):
    _run(env, "systemctl start nvidia-fabricmanager nvidia-dcgm")


def _pcie_server(env):
    """A server with PCIe cards: no NVSwitch, so no Fabric Manager holding every GPU."""
    _run(env, "systemctl disable --now nvidia-fabricmanager")
    env.state["nvswitch"] = False
    _run(env, "systemctl start nvidia-dcgm")


def _train(env, gpus, pid_from: int = 21000):
    for i in gpus:
        gpu_model.add_proc(env.state, "ml-prod", "python", "python train_llm.py --config /etc/train/llm.yaml", i, 52000, 97,
                           age=5 * 86400, pid=pid_from + i, prod=True)


def _active(env, *names) -> bool:
    return all(env.state["services"][n]["active"] == "active" for n in names)


def _schedulable(env) -> bool:
    return not env.state["k8s"]["nodes"][env.lesson.hostname]["unschedulable"]


def _seen(env, kind: str, target: str | None = None) -> bool:
    return gpu_model.seen(env.state, kind, target)


def _gpu(env, idx: int) -> dict:
    return env.state["gpus"][idx]


_MACHINE = {"sim_type": "gpu", "hostname": _NODE}


# =========================================================================== NVIDIA · beginner
def _busy_setup(env):
    _nvidia(env)
    _train(env, range(4))


def _capped(env):
    return _gpu(env, 0)["pl"] == 300, "GPU 0 does not have a 300 W power limit."


def _uncapped(env):
    if not _seen(env, "smi-pl"):
        return False, "Set the 300 W limit first."
    return _gpu(env, 0)["pl"] == 400, "GPU 0 is not back at its 400 W default."


NV_VITALS = lesson(
    "nvidia-read-the-vital-signs", "NVIDIA GPU", "beginner", "Read a GPU's vital signs with nvidia-smi",
    "Utilisation, memory, temperature, power and the processes using each card, in the table and as data.",
    "nvidia-smi is the doctor's chart of a GPU: how busy it is, how full its memory is, how hot it runs and who is using it.",
    "A car dashboard: speed, temperature and fuel, one glance each.",
    "Nearly every GPU ticket starts with reading these figures correctly. A card at 0% with full memory is a very different fault from a card that is simply idle.",
    ["utilisation | share of time a kernel was running on the GPU", "memory used | how much of the card's own memory is allocated",
     "power limit | the most the card is allowed to draw", "compute process | a program holding the GPU for calculation",
     "P-state | performance state, P0 is the fastest"],
    "flowchart LR\n  app[\"training process\"] --> drv[\"NVIDIA driver\"] --> gpu[\"GPU: compute, memory, power\"]\n  smi[\"nvidia-smi\"] --> nvml[\"NVML library\"] --> drv",
    ["nvidia-smi | reads the driver through NVML | you are blind to the card", "power limit | protects the server's power budget | breakers or throttling",
     "compute-apps query | names who holds memory | you kill the wrong process"],
    ["NVIDIA-SMI has failed to communicate with the driver | lsmod and dkms status | the kernel module is not loaded",
     "Memory full, utilisation 0 | --query-compute-apps | a process is waiting or left over",
     "Lower speed than usual | nvidia-smi -q -d PERFORMANCE | read the clocks event reasons: power or thermal"],
    "Monitoring collects these same fields continuously (DCGM exporter). Here they are modelled, not measured.",
    (see("table", "The whole node at a glance", "Read the summary table.", ["nvidia-smi"],
         how="One row per GPU: temperature, power draw against the limit, memory used and utilisation. Processes are listed below."),
     see("data", "The same facts as data", "Ask for exactly the columns you need, as CSV.",
         ["nvidia-smi --query-gpu=index,utilization.gpu,memory.used,temperature.gpu,power.draw --format=csv"],
         how="Four GPUs are busy and four are idle. Scripts should use this form, never the drawn table."),
     see("who", "Who is using them?", "List the compute processes.",
         ["nvidia-smi --query-compute-apps=pid,process_name,used_memory,gpu_bus_id --format=csv"],
         how="One training process per busy GPU, with its memory."),
     see("power", "Read the power limits", "Show GPU 0's power readings.", ["nvidia-smi -q -d POWER -i 0"],
         how="Current limit, default, minimum and maximum."),
     task("cap", "Cap one card", "The rack is near its power budget. Set GPU 0 to 300 W.", _capped,
          ["nvidia-smi -i 0 -pl 300", "nvidia-smi --query-gpu=index,power.limit --format=csv"],
          ["-pl sets the power limit in watts; -i chooses the GPU."]),
     task("uncap", "Put it back", "The budget problem is gone. Return GPU 0 to its default.", _uncapped,
          ["nvidia-smi -i 0 -pl 400"], ["The default is in the -q -d POWER output."])),
    ("A GPU shows 40 GB used and 0% utilisation. What do you do first?",
     ["Reset the GPU", "Find which process holds the memory and whether it is still doing useful work", "Reboot the server", "Raise the power limit"], 1,
     "Look before you act: the process may be loading data, waiting on a peer, or abandoned."),
    setup=_busy_setup, **_MACHINE)


# =========================================================================== NVIDIA · intermediate
def _mig_enabled(env):
    return _gpu(env, 7)["mig_mode"] == "Enabled", "MIG mode is not enabled on GPU 7."


def _mig_two(env):
    ready = [g for g in _gpu(env, 7)["gis"] if g["profile"] == 19 and g["cis"]]
    return len(ready) == 2, "GPU 7 needs two 1g.10gb GPU instances, each with a compute instance."


def _mig_off(env):
    if not _seen(env, "mig-create"):
        return False, "Create the instances first."
    g = _gpu(env, 7)
    if g["mig_mode"] != "Disabled" or g["gis"]:
        return False, "GPU 7 is still in MIG mode or still has instances."
    return _active(env, "nvidia-persistenced", "nvidia-dcgm"), "Start nvidia-persistenced and nvidia-dcgm again."


def _mig_setup(env):
    _pcie_server(env)
    _train(env, range(7))


NV_MIG = lesson(
    "nvidia-mig-partition", "NVIDIA GPU", "intermediate", "Slice one GPU with MIG",
    "Turn an idle A100 into isolated smaller GPUs, then hand the whole card back.",
    "Multi-Instance GPU cuts one physical GPU into several smaller ones with their own memory and compute, so small jobs do not waste a whole card.",
    "Splitting one large office into private rooms, each with its own door.",
    "Inference services often need a fraction of a GPU. Without partitioning, each one takes a whole card.",
    ["MIG mode | the card can be partitioned", "GPU instance | a slice of memory and compute", "compute instance | the runnable part inside a GPU instance",
     "profile | a slice size such as 1g.10gb (1 compute slice, 10 GB)"],
    "flowchart TB\n  gpu[\"A100 80GB, MIG enabled\"] --> gi1[\"GPU instance 1g.10gb\"] --> ci1[\"compute instance\"] --> pod1[\"service A\"]\n  gpu --> gi2[\"GPU instance 1g.10gb\"] --> ci2[\"compute instance\"] --> pod2[\"service B\"]",
    ["MIG mode | allows partitioning | every job gets the whole card", "GPU instance | hardware isolation of memory | one job can starve another",
     "compute instance | what a program is given | the slice exists but nothing can use it"],
    ["Unable to enable MIG Mode: In use by another client | fuser -v /dev/nvidia7 | stop the daemons or jobs using that GPU",
     "Insufficient Resources | nvidia-smi mig -lgi | the card has no room left for that profile",
     "Unable to destroy GPU instance | a compute instance still exists | destroy compute instances first (-dci), then -dgi"],
    "Changing the MIG layout is a maintenance action: drain the workload, change it, verify, then give the node back. On Hopper and later no reset is needed; on Ampere cards enabling MIG needs the GPU to be idle.",
    (see("idle", "Choose an idle card", "GPUs 0 to 6 are training. Confirm GPU 7 is free.",
         ["nvidia-smi --query-gpu=index,memory.used,utilization.gpu,mig.mode.current --format=csv"], how="Only GPU 7 is idle and MIG is Disabled."),
     task("enable", "Enable MIG on GPU 7", "Stop the monitoring and persistence daemons that hold the card, then enable MIG on GPU 7 only.",
          _mig_enabled, ["systemctl stop dcgm-exporter nvidia-dcgm nvidia-persistenced", "nvidia-smi -i 7 -mig 1"],
          ["The daemons keep the device open.", "nvidia-smi -i 7 -mig 1"]),
     see("profiles", "What sizes exist?", "List the GPU instance profiles of this card.", ["nvidia-smi mig -i 7 -lgip"],
         how="ID 19 is the smallest slice, 1g.10gb; up to seven fit."),
     task("create", "Create two slices", "Create two 1g.10gb GPU instances with their compute instances.", _mig_two,
          ["nvidia-smi mig -i 7 -cgi 19,19 -C", "nvidia-smi mig -i 7 -lgi"],
          ["-cgi takes profile IDs or names, comma separated.", "-C creates the compute instances at the same time."]),
     task("restore", "Hand the card back", "Destroy the compute instances, then the GPU instances, disable MIG and restart the daemons.", _mig_off,
          ["nvidia-smi mig -i 7 -dci", "nvidia-smi mig -i 7 -dgi", "nvidia-smi -i 7 -mig 0", "systemctl start nvidia-persistenced nvidia-dcgm dcgm-exporter"],
          ["Order matters: -dci before -dgi.", "Then -mig 0 and start the services you stopped."])),
    ("What makes MIG different from just running two processes on one GPU?",
     ["It is faster", "Each instance has its own memory and compute, so one cannot starve or crash into the other", "It needs no driver", "It doubles the memory"], 1,
     "Isolation is the point."),
    setup=_mig_setup, **_MACHINE)


_ORPHAN = 31337


def _orphan_setup(env):
    _nvidia(env)
    _train(env, range(4))
    gpu_model.add_proc(env.state, "research", "python", "python -m ipykernel_launcher -f /home/research/kernel-7.json", 4, 41000, 0,
                       age=3 * 86400, pid=_ORPHAN)


def _freed(env):
    pids = {p["pid"] for p in env.state["procs"]}
    if _ORPHAN in pids:
        return False, "The abandoned process still holds memory on GPU 4."
    return all(21000 + i in pids for i in range(4)), "A training job was stopped as well. Only the abandoned process should go."


NV_STUCK = lesson(
    "nvidia-free-a-held-gpu", "NVIDIA GPU", "intermediate", "A GPU is full but nothing is running",
    "Find the abandoned process holding GPU memory and stop it without touching production jobs.",
    "GPU memory belongs to the process that allocated it. An abandoned notebook can keep a card full for days.",
    "A meeting room booked by someone who went home.",
    "New jobs fail with CUDA out of memory while dashboards show the card idle.",
    ["out of memory | the allocation did not fit on the card", "PID | the process number", "owner | the user who started the process",
     "SIGTERM | a polite request to exit; SIGKILL cannot be refused"],
    "flowchart LR\n  nb[\"abandoned notebook\"] -->|holds 40 GB| gpu4[\"GPU 4\"]\n  job[\"new job\"] -->|CUDA out of memory| gpu4\n  you[\"operator\"] --> smi[\"compute-apps, ps, fuser\"] --> nb",
    ["compute-apps query | names PID and memory | guessing", "ps | shows owner and command line | killing someone's live work",
     "kill | ends the process and frees memory | the card stays full"],
    ["CUDA out of memory on an idle card | nvidia-smi --query-compute-apps | stop the holder, after agreeing with its owner",
     "No process listed but memory used | fuser -v /dev/nvidia* | a process outside the compute list holds the device",
     "Memory stays used after kill | ps state D | the process is stuck in the kernel; drain and reset"],
    "Ask the owner before killing anything that is not yours. Scheduled clusters avoid this by freeing GPUs when the job ends.",
    (see("see", "Find the odd card", "Compare memory with utilisation.", ["nvidia-smi --query-gpu=index,memory.used,utilization.gpu --format=csv"],
         how="GPU 4 has a large allocation and 0% utilisation."),
     see("holder", "Who holds it?", "List compute processes, then everything with GPU 4's device file open.",
         ["nvidia-smi --query-compute-apps=pid,process_name,used_memory,gpu_bus_id --format=csv", "fuser -v /dev/nvidia4"],
         how="PID 31337 belongs to the user research; the other names on that device are system daemons."),
     see("what", "What is it?", "Read the process's command line.", ["ps aux"], how="A Jupyter kernel started three days ago."),
     task("free", "Free the card", "Its owner confirms it is abandoned. Stop only that process.",
          after(_freed, (r"(?:fuser|ps|nvidia-smi\s+--query-compute-apps)", "a command that shows who holds the GPU")),
          [f"kill {_ORPHAN}", "nvidia-smi --query-gpu=index,memory.used --format=csv"], ["kill PID sends SIGTERM."])),
    ("Why not simply reboot the node to free the memory?",
     ["Reboots do not free memory", "It would also kill every production job on the other GPUs", "It takes a licence", "nvidia-smi forbids it"], 1,
     "Use the narrowest action that fixes the fault."),
    setup=_orphan_setup, **_MACHINE)


# =========================================================================== NVIDIA · advanced
def _new_kernel_setup(env):
    s = env.state
    old = s["host"]["kernel"]
    for name in _DAEMONS:
        _run(env, f"systemctl stop {name}")
        s["services"][name]["active"] = "failed"
    s["host"]["kernel"] = _NEW_KERNEL
    s["drv"].update(dkms={s["drv"]["lib"]: [old]}, headers=[old], kmod=None, modules=[])
    s["kernlog"].append(f"[    4.200000] nvidia: no module built for kernel {_NEW_KERNEL}")


def _headers(env):
    return _NEW_KERNEL in env.state["drv"].get("headers", []), "The headers of the running kernel are not installed."


def _module_loaded(env):
    drv = env.state["drv"]
    built = _NEW_KERNEL in drv.get("dkms", {}).get(drv["lib"], [])
    return built and drv["kmod"] == drv["lib"], "The driver module is not built for this kernel and loaded."


def _services_back(env):
    if not _active(env, "nvidia-fabricmanager", "nvidia-persistenced", "nvidia-dcgm"):
        return False, "Fabric Manager, persistence and DCGM are not all running."
    return _seen(env, "dcgmi-diag"), "Prove the node with a DCGM diagnostic."


NV_DKMS = lesson(
    "nvidia-kernel-update-broke-driver", "NVIDIA GPU", "advanced", "A kernel update broke the GPU driver",
    "nvidia-smi fails after patching: find the missing module, build it and bring the node back.",
    "The NVIDIA driver is a kernel module, and a module is built for one exact kernel. A new kernel needs its own build.",
    "A key cut for the old lock: the door was replaced, the key must be cut again.",
    "Unplanned kernel updates are one of the commonest ways a whole GPU fleet loses its drivers at once.",
    ["kernel module | code loaded into the kernel", "DKMS | rebuilds modules when a kernel is installed", "kernel headers | files needed to build a module",
     "uname -r | the running kernel's version"],
    "flowchart TB\n  upd[\"apt upgrade installs a new kernel\"] --> boot[\"reboot\"] --> q{\"module built for it?\"}\n  q -- no --> fail[\"nvidia-smi: cannot communicate with the driver\"]\n  q -- yes --> ok[\"GPUs work\"]\n  hdr[\"linux-headers\"] --> dkms[\"DKMS build\"] --> q",
    ["headers package | lets DKMS compile | the build fails or never runs", "DKMS | keeps modules in step with kernels | manual rebuild after every update",
     "package hold | stops surprise kernel changes | the fleet breaks again next patch night"],
    ["NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver | lsmod and dkms status | build the module for the running kernel",
     "DKMS: kernel headers cannot be found | the exact linux-headers package | install linux-headers-$(uname -r)",
     "Module loads, daemons still failed | systemctl status | restart Fabric Manager, persistence and DCGM"],
    "Test kernel updates on one canary node first and pin both the kernel and the driver packages. Simulated node.",
    (see("symptom", "See the symptom", "Run nvidia-smi.", ["nvidia-smi"], ok_codes=(9,), how="The library cannot reach a kernel driver."),
     see("compare", "Compare kernel and build", "Which kernel is running, and which kernels have a module?", ["uname -r", "dkms status", "lsmod"],
         how="DKMS built the module only for the previous kernel, and nvidia is not loaded."),
     task("headers", "Install the headers", "Install the headers of the running kernel.", _headers,
          [f"apt-get install -y linux-headers-{_NEW_KERNEL}"], ["The package name ends with the output of uname -r."]),
     task("build", "Build and load", "Build the module with DKMS and load it.", _module_loaded,
          ["dkms autoinstall", "modprobe nvidia", "nvidia-smi"], ["dkms autoinstall builds for the running kernel.", "modprobe nvidia loads it."]),
     task("services", "Bring the services back", "Start Fabric Manager, persistence and DCGM, then run a diagnostic.", _services_back,
          ["systemctl restart nvidia-fabricmanager nvidia-persistenced nvidia-dcgm", "dcgmi diag -r 1"],
          ["They failed while there was no driver; they do not come back by themselves."])),
    ("Why did the driver vanish although its package is still installed?",
     ["The GPU was removed", "The module is compiled per kernel, and none was built for the new one", "The licence expired", "CUDA was upgraded"], 1,
     "Installed packages and a loadable module are not the same thing."),
    setup=_new_kernel_setup, **_MACHINE)


def _xid_setup(env):
    _pcie_server(env)
    s = env.state
    s["kernlog"] += [f"[9037.000000] NVRM: Xid (PCI:0000:0f): 13, Graphics Engine Exception",
                     f"[9222.000000] NVRM: Xid (PCI:0000:b7): 48, Double Bit ECC Error at address 0x2c41000"]
    _gpu(env, 6)["ecc_c"].update(vol_dbe=1, agg_dbe=1)


def _bundle(env):
    return _seen(env, "bug-report"), "No bug report has been captured yet."


def _reset_done(env):
    if not _seen(env, "smi-reset", "6") or _gpu(env, 6)["ecc_c"]["vol_dbe"]:
        return False, "GPU 6 has not been reset; its uncorrectable error count is still set."
    return True, ""


def _node_back(env):
    if not _active(env, "nvidia-persistenced", "nvidia-dcgm"):
        return False, "Persistence and DCGM are not running."
    if not _schedulable(env):
        return False, "The node is still cordoned."
    return _seen(env, "dcgmi-diag"), "Run a diagnostic before you give the node back."


NV_XID = lesson(
    "nvidia-xid-triage", "NVIDIA GPU", "advanced", "Triage an Xid error and reset one GPU",
    "Read Xid lines from the kernel log, decide which needs action, collect evidence and reset only the affected GPU.",
    "When something goes wrong the NVIDIA driver writes an Xid line to the kernel log: a number for the class of fault and the PCI address of the GPU.",
    "An error code on a washing machine: it says which part to look at.",
    "Not every Xid is a broken card. Treating each one the same wastes hardware, or leaves a bad GPU in service.",
    ["Xid | the driver's error report number", "Xid 13 | a graphics engine exception, usually the application", "Xid 48 | double-bit ECC error: drain and reset",
     "Xid 79 | the GPU has fallen off the bus", "ECC | memory error detection and correction"],
    "flowchart LR\n  log[\"dmesg: Xid line\"] --> class{\"which number?\"}\n  class -->|13| app[\"restart the application\"]\n  class -->|48| drain[\"evidence, drain, reset GPU\"] --> check[\"diagnostic\"] --> back[\"uncordon\"]",
    ["kernel log | records Xid with the PCI address | the fault is invisible", "bug report | evidence for the vendor | it is lost at reboot",
     "drain | moves work away | the reset kills a job", "reset | clears the volatile error state | the fault stays"],
    ["CUDA job dies with ECC error | dmesg for Xid 48 | drain, reset, watch for repeats", "Reset refused: in use by another client | fuser -v on the device | stop daemons and jobs first",
     "Same GPU faults again | the aggregate ECC count | open a hardware case"],
    "NVIDIA publishes the recommended action for each Xid; follow that table and your site's runbook. Simulated log and hardware.",
    (see("log", "Read the kernel log", "Find the Xid lines.", ["dmesg | grep Xid"],
         how="Two events: 13 on PCI 0000:0f (an application fault) and 48 on PCI 0000:b7 (uncorrectable memory error)."),
     see("which", "Map the address to a GPU", "Match the PCI address to an index and read its ECC counters.",
         ["nvidia-smi --query-gpu=index,pci.bus_id,ecc.errors.uncorrected.volatile.total --format=csv", "nvidia-smi -q -i 6 -d ECC"],
         how="PCI 0000:b7 is GPU 6 and it has one uncorrectable error."),
     task("evidence", "Capture evidence first", "Collect a bug report before changing anything.", _bundle,
          ["nvidia-bug-report.sh --output-file /root/xid48.log"], ["nvidia-bug-report.sh --output-file FILE"]),
     see("drain", "Stop new work", "Cordon and drain the node.", ["kubectl cordon gpu-node-07", "kubectl drain gpu-node-07 --ignore-daemonsets"],
         how="Nothing new is scheduled here until you uncordon."),
     task("reset", "Reset only GPU 6", "Release the device and reset GPU 6.", _reset_done,
          ["systemctl stop dcgm-exporter nvidia-dcgm nvidia-persistenced", "nvidia-smi --gpu-reset -i 6"],
          ["The persistence, DCGM and exporter daemons hold every GPU.", "nvidia-smi --gpu-reset -i 6"]),
     task("back", "Prove it and return the node", "Start the daemons, run a diagnostic and uncordon.", _node_back,
          ["systemctl start nvidia-persistenced nvidia-dcgm dcgm-exporter", "dcgmi diag -r 1", "kubectl uncordon gpu-node-07"],
          ["Start the services, diagnose, then uncordon."])),
    ("Xid 13 appears once after a user's job crashed. What is the usual response?",
     ["Replace the GPU", "Restart the application and watch for repeats; it is usually the program", "Reboot the rack", "Disable ECC"], 1,
     "The number tells you where to look first."),
    setup=_xid_setup, minutes=25, **_MACHINE)


def _narrow_link_setup(env):
    _nvidia(env)
    env.state["nv_ext"] = True
    env.state["pcie_retrain"] = True
    _gpu(env, 2)["pcie"]["w_cur"] = 8


def _link_found(env):
    return _seen(env, "dcgmi-diag-fail"), "Run the level 3 diagnostic and read what it reports."


def _link_repaired(env):
    if _gpu(env, 2)["pcie"]["w_cur"] != _gpu(env, 2)["pcie"]["w_max"]:
        return False, "GPU 2 still trains at reduced width."
    return bool(env.state["serving"].get("diag_last", {}).get("ok")), "Pass dcgmi diag -r 3 after the repair."


def _link_returned(env):
    if not _seen(env, "bmc-power-cycle"):
        return False, "Repair the link first."
    return _schedulable(env), "The node is still cordoned."


NV_PCIE = lesson(
    "nvidia-degraded-pcie-link", "NVIDIA GPU", "advanced", "One GPU is slow: a degraded PCIe link",
    "A card that works but moves data at half speed: find it with DCGM and lspci, power-cycle and prove the repair.",
    "Each GPU talks to the server over PCIe lanes. If the link trains with fewer lanes, everything works, only slower.",
    "A motorway with half its lanes closed.",
    "Silent degradation is worse than failure: one slow GPU slows the whole multi-GPU job.",
    ["PCIe width | number of lanes, x16 is full", "PCIe generation | speed per lane", "link training | how both ends agree speed and width",
     "power cycle | full power off and on, which retrains the link"],
    "flowchart LR\n  cpu[\"CPU\"] --> sw[\"PCIe switch\"] -->|x16| g1[\"GPU 0\"]\n  sw -->|\"x8: degraded\"| g3[\"GPU 2\"]\n  dcgm[\"dcgmi diag -r 3\"] -.finds.- g3",
    ["lspci LnkSta | what the link negotiated | you trust the data sheet", "DCGM level 3 | a longer diagnostic that checks the link | the fault is missed",
     "cold reset | retrains the link | the card stays narrow"],
    ["One slow GPU | pcie.link.width.current | compare with the maximum", "lspci shows (downgraded) | LnkCap against LnkSta | power cycle, then reseat or replace",
     "Returns after every boot | the same slot | a riser, slot or card fault: open a case"],
    "Generation can drop while a GPU is idle to save power; width should not. Check under load before blaming the generation. Simulated hardware.",
    (see("width", "Compare the links", "Query the width of every GPU.", ["nvidia-smi --query-gpu=index,pci.bus_id,pcie.link.width.current,pcie.link.width.max --format=csv"],
         how="GPU 2 runs x8 of x16."),
     see("pci", "Confirm on the bus", "Read the link capability and status of that device.", ["lspci -vv -s 47:00.0 | grep LnkSta"],
         how="LnkSta shows x8 (downgraded) on a card that should be x16."),
     task("diag", "Let DCGM judge it", "Run the level 3 diagnostic.", _link_found, ["dcgmi diag -r 3"], ["dcgmi diag -r 3"]),
     see("drain", "Take the node out", "Cordon and drain.", ["kubectl cordon gpu-node-07", "kubectl drain gpu-node-07 --ignore-daemonsets"],
         how="A power cycle kills anything still running."),
     task("repair", "Power cycle and prove", "Power cycle through the BMC, then confirm width and diagnostic.", _link_repaired,
          ["ipmitool chassis power cycle", "nvidia-smi --query-gpu=index,pcie.link.width.current --format=csv", "dcgmi diag -r 3"],
          ["ipmitool chassis power cycle", "Run dcgmi diag -r 3 again."]),
     task("return", "Give the node back", "Uncordon it.", _link_returned, ["kubectl uncordon gpu-node-07"], ["kubectl uncordon NODE"])),
    ("A GPU passes a level 1 diagnostic but training is slow. Why run level 3?",
     ["It is newer", "Longer levels stress the hardware and check things level 1 does not", "Level 1 is wrong", "It repairs the GPU"], 1,
     "Level 1 is a quick readiness check, not a stress test."),
    setup=_narrow_link_setup, minutes=25, **_MACHINE)


# =========================================================================== NVIDIA · production
def _upgraded(env):
    drv = env.state["drv"]
    want = "550.54.15"
    ok = drv["kmod"] == drv["lib"] == want and drv["pkgs"].get("nvidia-fabricmanager") == want
    return ok, "The loaded module, the library and Fabric Manager are not all on 550.54.15."


def _upgrade_verified(env):
    if not _upgraded(env)[0]:
        return False, "Finish the upgrade first."
    if not _active(env, "nvidia-fabricmanager", "nvidia-persistenced", "nvidia-dcgm"):
        return False, "Fabric Manager, persistence and DCGM are not all running."
    if not env.state["serving"].get("diag_last", {}).get("ok"):
        return False, "No passing diagnostic yet."
    return _schedulable(env), "The node is still cordoned."


def _drained(env):
    return not _schedulable(env) and _seen(env, "k8s-drain"), "Cordon and drain the node first."


NV_UPGRADE = lesson(
    "nvidia-driver-upgrade", "NVIDIA GPU", "production", "Upgrade a driver on a live cluster node",
    "Drain, stop the GPU services, install matching driver and Fabric Manager, reload, verify and return the node.",
    "Replacing a driver means replacing a module that running programs are using, so the node is emptied first.",
    "Changing a lift's motor: close it to passengers, swap, test-run, reopen.",
    "A half-done upgrade leaves a new library talking to an old module, and every GPU job on the node fails.",
    ["version mismatch | user-space library and kernel module differ", "Fabric Manager | must be the same version as the driver on NVSwitch systems",
     "module reload | unload and load without a reboot", "rollback | returning to the previous packages"],
    "flowchart LR\n  drain --> stop[\"stop GPU services\"] --> inst[\"install driver and Fabric Manager\"] --> reload[\"reload module\"] --> start[\"start services\"] --> diag --> uncordon\n  diag -- fail --> rollback[\"reinstall previous version\"]",
    ["drain | no jobs on the node | jobs die mid-upgrade", "stop services | the module can be unloaded | rmmod: module is in use",
     "matching packages | driver and fabric agree | Fabric Manager refuses to start", "diagnostic | proof before return | users find the fault"],
    ["Failed to initialize NVML: Driver/library version mismatch | the old module is still loaded | reload the module or reboot",
     "rmmod: Module nvidia is in use | fuser -v /dev/nvidia* | stop the services and jobs holding it",
     "Fabric Manager fails after upgrade | journalctl -u nvidia-fabricmanager | install the matching version"],
    "Upgrade one canary node, run real jobs, then roll out in rings, keeping the previous packages for rollback. Simulated node.",
    (see("before", "Record the baseline", "What runs now?", ["nvidia-smi", "dpkg -l"], how="Driver and Fabric Manager are 535.129.03."),
     task("drain", "Empty the node", "Cordon and drain it.", _drained,
          ["kubectl cordon gpu-node-07", "kubectl drain gpu-node-07 --ignore-daemonsets"], ["kubectl cordon, then kubectl drain."]),
     task("install", "Stop services and install", "Stop the GPU services and install the 550 driver with its Fabric Manager.",
          lambda env: (env.state["drv"]["lib"] == "550.54.15" and env.state["drv"]["pkgs"].get("nvidia-fabricmanager") == "550.54.15",
                       "Both 550 packages are not installed."),
          ["systemctl stop dcgm-exporter nvidia-dcgm nvidia-persistenced nvidia-fabricmanager",
           "apt-get install -y nvidia-driver-550-server nvidia-fabricmanager-550"],
          ["Four services hold the module.", "Install both packages in one command."]),
     see("mismatch", "Why is it not finished?", "Run nvidia-smi now.", ["nvidia-smi"], ok_codes=(18,),
         how="The new library meets the old module that is still loaded."),
     task("reload", "Load the new module", "Unload the old modules and load the new one.", _upgraded,
          ["rmmod nvidia_drm nvidia_modeset nvidia_uvm nvidia", "modprobe nvidia", "nvidia-smi"],
          ["Unload dependants first: drm, modeset, uvm, then nvidia."]),
     task("verify", "Start, diagnose, return", "Start the services, pass a diagnostic and uncordon.", _upgrade_verified,
          ["systemctl start nvidia-fabricmanager nvidia-persistenced nvidia-dcgm dcgm-exporter", "dcgmi diag -r 1",
           "kubectl uncordon gpu-node-07"], ["Fabric Manager first, then the others."])),
    ("nvidia-smi reports a driver/library version mismatch right after an upgrade. What is wrong?",
     ["The GPUs are broken", "The old kernel module is still loaded under the new library", "Kubernetes is down", "The licence expired"], 1,
     "Reload the module, or reboot."),
    setup=_nvidia, minutes=30, **_MACHINE)


def _fabric_down_setup(env):
    s = env.state
    _run(env, "systemctl start nvidia-dcgm")
    _run(env, "systemctl stop nvidia-fabricmanager")
    s["drv"]["pkgs"]["nvidia-fabricmanager"] = "550.54.15"
    _run(env, "systemctl start nvidia-fabricmanager")


def _fm_matched(env):
    drv = env.state["drv"]
    return drv["pkgs"].get("nvidia-fabricmanager") == drv["kmod"], "Fabric Manager's version still differs from the driver's."


def _collectives_back(env):
    if not _active(env, "nvidia-fabricmanager"):
        return False, "Fabric Manager is not running."
    return bool(env.state["nccl"].get("last", {}).get("bus")), "Run the collective test again; it must complete."


NV_FABRIC = lesson(
    "nvidia-fabric-manager-failure", "NVIDIA GPU", "production", "All GPUs look fine but no job can use them",
    "Fabric Manager failed after patching: diagnose it from the journal, restore the matching version and prove collectives work.",
    "On NVSwitch servers a service called Fabric Manager must configure the switches before CUDA can use the GPUs together.",
    "Telephones are fine but the exchange is off: nobody can connect a call.",
    "nvidia-smi looks healthy, so the fault is easy to miss while every training job fails to start.",
    ["NVSwitch | the chip that connects all GPUs", "Fabric Manager | the service that sets NVSwitch up", "error 802 | CUDA: system not yet initialized",
     "NCCL | the library GPUs use to exchange data"],
    "flowchart TB\n  job[\"training job\"] --> cuda[\"CUDA init\"] --> q{\"Fabric Manager running?\"}\n  q -- no --> err[\"system not yet initialized\"]\n  q -- yes --> nccl[\"NCCL over NVSwitch\"]",
    ["Fabric Manager | initialises the fabric | CUDA cannot start on NVSwitch systems", "version match | the service and driver share an interface | the service exits at once",
     "collective test | proves GPU-to-GPU traffic | you declare victory too early"],
    ["CUDA: system not yet initialized | systemctl status nvidia-fabricmanager | start it; if it fails read the journal",
     "driver interface version don't match | dpkg -l | install the Fabric Manager that matches the driver",
     "Fails again after next patch | unheld packages | apt-mark hold driver and Fabric Manager together"],
    "Add a health check that alerts when Fabric Manager is not active on any NVSwitch node. Simulated node and bandwidth figures.",
    (see("healthy", "The misleading view", "nvidia-smi looks fine.", ["nvidia-smi"], how="All GPUs listed, no errors."),
     see("job", "Reproduce the failure", "Run the collective benchmark the training team uses.", ["all_reduce_perf -g 8"], ok_codes=(3,),
         how="CUDA reports system not yet initialized."),
     see("why", "Read the service", "Check Fabric Manager and its journal, then the versions.",
         ["systemctl is-active nvidia-fabricmanager", "journalctl -u nvidia-fabricmanager", "dpkg -l"], ok_codes=(0, 3),
         how="The journal says the Fabric Manager interface version does not match the driver."),
     task("fix", "Restore the matching version", "Install the Fabric Manager that matches the running driver and hold both.",
          after(_fm_matched, (r"journalctl\s+-u\s+nvidia-fabricmanager", "journalctl -u nvidia-fabricmanager")),
          ["apt-get install -y nvidia-fabricmanager-535", "apt-mark hold nvidia-driver-535-server nvidia-fabricmanager-535"],
          ["The driver is 535.129.03."]),
     task("prove", "Start and prove", "Start the service and run the collective test again.", _collectives_back,
          ["systemctl restart nvidia-fabricmanager", "all_reduce_perf -g 8"], ["systemctl restart, then all_reduce_perf -g 8."])),
    ("Why did nvidia-smi look healthy while CUDA failed?",
     ["nvidia-smi is broken", "nvidia-smi reads the driver; CUDA also needs the NVSwitch fabric initialised", "CUDA was removed", "The GPUs were idle"], 1,
     "Management and compute take different paths."),
    setup=_fabric_down_setup, minutes=25, **_MACHINE)


# =========================================================================== AMD
def _amd_node(env):
    return amd_host.managed(env.state)


def _amd(env):
    amd_host.amd_world(env.state, installed="6.2")


def _amd_busy(env):
    _amd(env)
    gpu_model.add_proc(env.state, "vllm", "python", "python -m vllm.entrypoints.openai.api_server", 1, 120000, 92, pid=24001, prod=True)


def _amd_capped(env):
    return _amd_node(env)["gpus"][1]["power_cap"] == 550, "GPU 1 does not have a 550 W power cap."


def _amd_default(env):
    node = _amd_node(env)
    if not _seen(env, "amd-set"):
        return False, "Set the 550 W cap first."
    return node["gpus"][1]["power_cap"] == 750, "GPU 1 is not back at its default power cap."


AMD_VITALS = lesson(
    "amd-read-the-vital-signs", "AMD GPU", "intermediate", "Read and limit an Instinct GPU with amd-smi",
    "Temperature, power, ECC and processes per card, then a power cap and its reset.",
    "amd-smi is AMD's tool for reading and setting what each Instinct GPU is doing.",
    "A fuse board with a meter on every circuit.",
    "Capacity, power and fault tickets all begin with these readings.",
    ["HOTSPOT | the hottest point on the chip", "SOCKET_POWER | what the card draws now", "power cap | the most it may draw",
     "BDF | the PCI address of the card"],
    "flowchart LR\n  app[\"vLLM\"] --> rocm[\"ROCm\"] --> drv[\"amdgpu driver\"] --> gpu[\"MI300X\"]\n  smi[\"amd-smi\"] --> drv",
    ["amd-smi metric | readings per card | no view of heat or power", "amd-smi process | who is using a card | resetting under a job",
     "power cap | protects the rack budget | breakers or throttling"],
    ["amd-smi: driver not initialised | lsmod and dkms status | load amdgpu", "Lower throughput after capping | amd-smi metric -T | agree the cap with the workload owner",
     "One hot card | amd-smi metric -t | check airflow before blaming the card"],
    "Exporters read the same values for Prometheus. Every figure here is modelled.",
    (see("list", "Which cards?", "List the accelerators.", ["amd-smi list"], how="Eight cards with their PCI addresses."),
     see("load", "Temperature and power", "Read all cards.", ["amd-smi metric -t", "amd-smi metric -p"],
         how="One card is clearly warmer and drawing far more: it has the work."),
     see("who", "Who is on it?", "List GPU processes.", ["amd-smi process"], how="The vLLM server is on GPU 1."),
     task("cap", "Cap that card", "Limit GPU 1 to 550 W.", _amd_capped,
          ["amd-smi set --power-cap 550 --gpu 1", "amd-smi metric -p"], ["amd-smi set --power-cap WATTS --gpu N"]),
     task("reset", "Return to default", "Remove your cap.", _amd_default, ["amd-smi reset --power-cap --gpu 1"],
          ["amd-smi reset has a --power-cap option."])),
    ("Why check amd-smi process before changing a card?",
     ["It is required by law", "A change or reset can disturb the job running on it", "It speeds the card up", "To load the driver"], 1,
     "Know what you would interrupt."),
    setup=_amd_busy, **_MACHINE)


def _amd_bad_setup(env):
    _amd(env)
    card = _amd_node(env)["gpus"][3]
    card.update(ue=1, pending=2)
    env.state["kernlog"].append(f"[  912.500000] amdgpu {card['bdf']}: amdgpu: uncorrectable ECC error detected (modelled)")


def _amd_retired(env):
    card = _amd_node(env)["gpus"][3]
    return not card["pending"] and len(card["bad_pages"]) == 2 and not card["ue"], "GPU 3 still has pages pending retirement."


AMD_ECC = lesson(
    "amd-ecc-bad-pages", "AMD GPU", "advanced", "Memory errors on an Instinct card: retire the bad pages",
    "Find the card with uncorrectable errors, stop using it, reset it and confirm the pages were retired.",
    "HBM can develop bad spots. The driver records them and stops using those pages after a reset.",
    "Marking damaged seats so nobody is sold them again.",
    "A card with pending bad pages keeps crashing jobs until the pages are retired.",
    ["ECC | detects and corrects memory errors", "uncorrectable error | data could not be repaired", "bad page | a memory page taken out of use",
     "pending | marked bad, retired at the next reset"],
    "flowchart LR\n  err[\"uncorrectable ECC\"] --> pend[\"page pending\"] --> drain[\"stop workloads\"] --> reset[\"GPU reset\"] --> ret[\"page retired\"]\n  ret --> watch[\"count keeps rising? replace\"]",
    ["ECC counters | show which card | random job failures", "bad-pages list | proves retirement | guesswork", "reset | applies retirement | the bad page stays in use"],
    ["Jobs crash on one card | amd-smi metric -e | read the ECC counts and bad pages", "Reset refused | amd-smi process | stop the jobs first",
     "Bad pages keep appearing | amd-smi bad-pages over time | replace the card through the vendor"],
    "Record the counts before the reset; the vendor will ask. Simulated errors.",
    (see("log", "Read the kernel log", "Look for the fault.", ["dmesg | grep amdgpu"], how="One card reports an uncorrectable ECC error."),
     see("find", "Count errors per card", "Read ECC counters and bad pages.", ["amd-smi metric -e", "amd-smi bad-pages"],
         how="GPU 3 has one uncorrectable error and two pages pending."),
     see("idle", "Confirm it is free", "List processes.", ["amd-smi process"], how="No running processes."),
     task("reset", "Reset the card", "Reset GPU 3 so the pages are retired.",
          after(_amd_retired, (r"amd-smi\s+bad-pages", "amd-smi bad-pages")),
          ["amd-smi reset --gpureset --gpu 3"], ["amd-smi reset --gpureset --gpu N"]),
     see("verify", "Confirm", "Read the list again.", ["amd-smi bad-pages", "amd-smi metric -e"], how="Two pages RETIRED, none pending.")),
    ("Retired pages keep increasing on one card every week. What now?",
     ["Ignore them", "Plan to replace the card", "Turn ECC off", "Reboot daily"], 1, "A rising count means failing memory."),
    setup=_amd_bad_setup, **_MACHINE)


def _amd_kernel_setup(env):
    _amd(env)
    s = env.state
    s["host"]["kernel"] = _NEW_KERNEL
    node = _amd_node(env)
    node["driver_loaded"] = False
    s["drv"]["modules"] = []
    s["kernlog"].append(f"[    4.200000] amdgpu: no DKMS module built for kernel {_NEW_KERNEL}")


def _amd_headers(env):
    return _NEW_KERNEL in _amd_node(env)["headers"], "The headers of the running kernel are not installed."


def _amd_loaded(env):
    node = _amd_node(env)
    ok = node["driver_loaded"] and _NEW_KERNEL in node["dkms"].get(node["pkgs"]["amdgpu-dkms"], [])
    return ok, "amdgpu is not built for this kernel and loaded."


AMD_DKMS = lesson(
    "amd-kernel-update-broke-driver", "AMD GPU", "production", "A kernel update removed the ROCm GPUs",
    "No GPUs after patching: build amdgpu for the new kernel, load it and stop it happening again.",
    "The amdgpu module from amdgpu-dkms is compiled for each kernel. A new kernel without that build has no GPUs.",
    "A new door frame needs the old door planed to fit.",
    "A routine patch night can take every accelerator on a fleet offline.",
    ["amdgpu-dkms | the driver source rebuilt per kernel", "DKMS | the framework that rebuilds it", "headers | needed to compile",
     "hold | stops a package from being upgraded"],
    "flowchart LR\n  kernel[\"new kernel\"] --> q{\"amdgpu built?\"}\n  q -- no --> none[\"no /dev/kfd, no GPUs\"]\n  q -- yes --> gpus[\"8 MI300X\"]",
    ["headers | allow the build | DKMS fails", "DKMS build | makes the module | modprobe: not found", "holds | keep the tested pair | it breaks again"],
    ["No GPUs after reboot | uname -r; dkms status | build for the running kernel", "DKMS cannot find headers | linux-headers package | install the matching headers",
     "rocminfo fails for a user | id USER | render and video groups"],
    "Pin kernel and ROCm together and prove an upgrade on one node before the fleet. Simulated node.",
    (see("symptom", "See the symptom", "Ask amd-smi for the cards.", ["amd-smi list"], ok_codes=(1, 2),
         how="The tool finds no driver."),
     see("compare", "Compare kernel and build", "Read both.", ["uname -r", "dkms status", "lsmod"],
         how="The module exists only for the previous kernel."),
     task("headers", "Install the headers", "Install headers for the running kernel.", _amd_headers,
          [f"apt-get install -y linux-headers-{_NEW_KERNEL}"], ["The name ends with uname -r."]),
     task("load", "Build and load", "Run DKMS and load amdgpu.", _amd_loaded, ["dkms autoinstall", "modprobe amdgpu", "amd-smi list"],
          ["dkms autoinstall, then modprobe amdgpu."]),
     task("hold", "Prevent a repeat", "Hold amdgpu-dkms and rocm.",
          lambda env: ({"amdgpu-dkms", "rocm"} <= set(env.state["drv"].get("holds") or []), "The two packages are not both held."),
          ["apt-mark hold amdgpu-dkms rocm"], ["apt-mark hold PACKAGE PACKAGE"])),
    ("After patching, lsmod has no amdgpu. Where do you look first?",
     ["The GPU fans", "Whether DKMS built the module for the running kernel", "The model weights", "The network"], 1,
     "Module and kernel versions must match."),
    setup=_amd_kernel_setup, **_MACHINE)


# =========================================================================== AI infrastructure
def _slow_nccl_setup(env):
    _nvidia(env)
    env.state["env"]["NCCL_P2P_DISABLE"] = "1"


def _nccl_fast(env):
    last = env.state["nccl"].get("last") or {}
    return bool(last.get("bus")) and not last.get("p2p_off"), "The last collective test still ran with peer-to-peer disabled."


AI_NCCL = lesson(
    "ai-infra-slow-collectives", "AI infrastructure", "intermediate", "Training is slow: measure the GPU-to-GPU path",
    "Benchmark collectives, find the environment setting that forced a slow path, remove it and measure again.",
    "In multi-GPU training the GPUs exchange data constantly. NCCL picks the path, and one leftover setting can force the slow one.",
    "A courier told to avoid the motorway still delivers, hours later.",
    "A job that is half as fast costs twice as much, and nothing reports an error.",
    ["NCCL | NVIDIA's collective communication library", "bus bandwidth | the figure nccl-tests reports for comparing with the hardware",
     "P2P | direct GPU-to-GPU transfer", "environment variable | a setting a process inherits from its shell"],
    "flowchart LR\n  g0[\"GPU 0\"] <-->|\"NVLink (P2P)\"| g1[\"GPU 1\"]\n  g0 -.\"P2P disabled: via host memory\".-> host[\"CPU and RAM\"] -.-> g1",
    ["nccl-tests | a known workload | blame lands on the model", "NCCL_DEBUG=INFO | shows the chosen path | guessing",
     "clean environment | NCCL picks the best path | a debugging flag stays forever"],
    ["Low bus bandwidth | NCCL_DEBUG=INFO | read the transport used", "Fast on one node, slow on another | print the NCCL variables with env | remove leftover settings",
     "Hang at start | network interface selection | check NCCL_SOCKET_IFNAME and fabric health"],
    "Keep a baseline result per node type and compare after every change. All bandwidth figures here are modelled.",
    (see("measure", "Measure", "Run the all-reduce benchmark.", ["all_reduce_perf -g 8"], how="Note Avg bus bandwidth."),
     see("settings", "What influences NCCL?", "Look for NCCL variables.", ["env | grep NCCL"], how="NCCL_P2P_DISABLE=1 is set: someone left a debugging flag."),
     task("fix", "Remove it and measure again", "Unset the variable and rerun the benchmark.",
          after(_nccl_fast, (r"env\b", "env to see the NCCL settings")),
          ["unset NCCL_P2P_DISABLE", "all_reduce_perf -g 8"], ["unset NAME", "Then run the same benchmark."])),
    ("Why compare with a saved baseline?",
     ["It looks professional", "Without it you cannot tell slow from normal", "NCCL requires it", "To save power"], 1,
     "A number means little on its own."),
    setup=_slow_nccl_setup, **_MACHINE)


LESSONS = (NV_VITALS, NV_MIG, NV_STUCK, NV_DKMS, NV_XID, NV_PCIE, NV_UPGRADE, NV_FABRIC, AMD_VITALS, AMD_ECC, AMD_DKMS, AI_NCCL)
