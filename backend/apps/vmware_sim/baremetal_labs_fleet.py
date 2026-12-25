"""GPU-fleet labs: MAAS node bring-up, LXD instances and the GPU image factory.

Each lab has its own planted fault and end state; the tasks are predicates over the MAAS, BMC, LXD and image-factory
state (see `graded_labs.py`).
"""

from __future__ import annotations

import yaml

from . import baremetal_physical as P
from . import packer_factory
from .baremetal_labs import (LABS, VAULT_MAAS, bystander, commissioned_ok, deployed, failed_commission, node, power_ok,
                             ready, seed_fan_sel, untouched)

_LIM = ["A training model of MAAS 3.x, IPMI and a server rack, not real hardware: commissioning, testing and deployment "
        "take seconds and their outcome is derived from the BMC, network and hardware state in the model."]
_LIM_LXD = ["A training model of LXD: instances, devices, profiles and addresses are tracked, but nothing is actually run "
            "inside a container."]
_LIM_IMG = ["A training model of a Packer image pipeline and MAAS boot resources: the templates are inspected, no image is "
            "really built."]


def _ok(cond, bad: str):
    return (True, "") if cond else (False, bad)


def _gpu_node(state: dict, mid: int, host: str, sku: str, **kw) -> dict:
    m = P.make_machine(state, mid, host, power_pass=kw.pop("power_pass", VAULT_MAAS), gpu=True, **kw)
    m["gpu_key"] = sku
    return m


def _neighbour(state: dict, mid: int = 9, host: str = "storage-01") -> None:
    other = P.make_machine(state, mid, host, power_pass=VAULT_MAAS)
    ready(state, other)
    bystander(other)


def _is_commissioned(name: str):
    return lambda s: commissioned_ok(s, name)


def _is_deployed(name: str, image: str = "ubuntu/jammy", kernel: str | None = None):
    def pred(state: dict):
        m = node(state, name)
        dep = m.get("deployed") or {}
        if m["status"] != "Deployed" or not dep:
            return False, f"{name} is {m['status']}, not Deployed" + (
                f": {(m.get('plan_result') or {}).get('reason')}" if (m.get("plan_result") or {}).get("reason") else "")
        if dep.get("image") != image:
            return False, f"{name} runs {dep.get('image')}; the ticket asks for {image}"
        if kernel and dep.get("kernel") != kernel:
            return False, f"{name} was deployed with kernel {dep.get('kernel')}, not {kernel}"
        return True, ""
    return pred


def _in_pool(name: str, pool: str):
    def pred(state: dict):
        if not commissioned_ok(state, name)[0]:
            return False, f"bring {name} up first"
        return _ok(node(state, name).get("pool") == pool, f"{name} is in pool {node(state, name).get('pool')!r}, not {pool!r}")
    return pred


_OTHERS = untouched("storage-01")


# ── 1. H100: the BMC password was rotated ───────────────────────────────────

def _h100_setup(state: dict) -> None:
    P.init_world(state)
    m = _gpu_node(state, 1, "h100-gpu-01", "h100")
    m["power_params"]["power_pass"] = "Maas-2025-old"
    _neighbour(state)


LABS.register(
    "ai-infra-maas-commission-h100",
    title="h100-gpu-01 Cannot Be Commissioned: MAAS Holds a Rotated BMC Password",
    ticket=(f"Security rotated the `maas` BMC account password to `{VAULT_MAAS}`. MAAS still stores the old one for the new "
            "production node h100-gpu-01, so every power query fails. Update the power configuration (keep the maas user), "
            "commission the node, deploy ubuntu/jammy and place it in the resource pool `production`."),
    setup=_h100_setup,
    tasks=[
        ("power", "MAAS can control power on h100-gpu-01 with the rotated password",
         "Machine > Configuration: update the power password, then Check power.", power_ok("h100-gpu-01", "ipmi")),
        ("deploy", "h100-gpu-01 is commissioned and Deployed with ubuntu/jammy", "Commission, then Deploy.",
         _is_deployed("h100-gpu-01")),
        ("pool", "h100-gpu-01 is in the production pool", "Set the pool to production.", _in_pool("h100-gpu-01", "production")),
    ],
    constraints=[_OTHERS, lambda s: _ok(node(s, "h100-gpu-01")["power_params"]["power_user"] == "maas",
                                        "MAAS must keep using the dedicated maas BMC account")],
    limitations=_LIM,
)


# ── 2. H200: training scratch volume ────────────────────────────────────────

_H200_NVME = {"nvme0n1", "nvme1n1", "nvme2n1", "nvme3n1"}


def _h200_setup(state: dict) -> None:
    P.init_world(state)
    m = _gpu_node(state, 1, "h200-gpu-01", "h200")
    ready(state, m)
    _neighbour(state)


def _h200_scratch(state: dict):
    cfg = node(state, "h200-gpu-01").get("storage_cfg") or {}
    dev = (cfg.get("mounts") or {}).get("/scratch")
    raid = next((r for r in cfg.get("raids", []) if r["name"] == dev), None)
    if not raid or raid["level"] != 0 or set(raid["devices"]) != _H200_NVME:
        return False, "there is no RAID 0 of the four NVMe drives mounted at /scratch"
    return _ok((cfg.get("fs") or {}).get(dev) == "xfs", "/scratch must be formatted xfs")


def _h200_deploy(state: dict):
    ok, why = _is_deployed("h200-gpu-01")(state)
    if not ok:
        return ok, why
    cfg = node(state, "h200-gpu-01")["deployed"].get("storage") or {}
    return _ok("/scratch" in (cfg.get("mounts") or {}), "the node was deployed without /scratch: release it, fix storage and redeploy")


LABS.register(
    "ai-infra-maas-commission-h200",
    title="h200-gpu-01 Needs an NVMe Scratch Volume Before It Joins the Training Cluster",
    ticket=("h200-gpu-01 is commissioned and Ready. The training scheduler expects a /scratch filesystem (xfs) striped "
            "(RAID 0) across all four NVMe drives. Build it in MAAS, then deploy ubuntu/jammy."),
    setup=_h200_setup,
    tasks=[
        ("scratch", "A RAID 0 of nvme0n1-nvme3n1 is formatted xfs and mounted at /scratch",
         "Machine > Storage: create the RAID, then format and mount it.", _h200_scratch),
        ("deploy", "h200-gpu-01 is Deployed with that layout", "Deploy ubuntu/jammy.", _h200_deploy),
    ],
    constraints=[_OTHERS, lambda s: _ok("sda" == node(s, "h200-gpu-01")["storage_cfg"].get("boot_disk"), "the boot disk was moved off sda")],
    limitations=_LIM,
)


# ── 3. B300: NIC needs the HWE kernel ───────────────────────────────────────

def _b300_setup(state: dict) -> None:
    P.init_world(state)
    _gpu_node(state, 1, "b300-gpu-01", "b300", nic_kernel="hwe-22.04")
    _neighbour(state)


LABS.register(
    "ai-infra-maas-commission-b300",
    title="b300-gpu-01 Fails Deployment: Its NIC Needs the HWE Kernel",
    ticket=("The inference cluster's new node b300-gpu-01 has ConnectX-8 NICs that the GA 22.04 kernel cannot drive: a deploy "
            "with ga-22.04 never calls home. Commission it, deploy ubuntu/jammy with the hwe-22.04 kernel and tag it "
            "`inference`."),
    setup=_b300_setup,
    tasks=[
        ("commission", "b300-gpu-01 is commissioned", "Commission it from Machines.", _is_commissioned("b300-gpu-01")),
        ("deploy", "b300-gpu-01 is Deployed with ubuntu/jammy on hwe-22.04", "Pick the kernel in the Deploy dialog.",
         _is_deployed("b300-gpu-01", kernel="hwe-22.04")),
        ("tag", "b300-gpu-01 carries the tag inference", "Tags: tag the machine.",
         lambda s: _ok("inference" in (node(s, "b300-gpu-01").get("tags") or []), "b300-gpu-01 has no `inference` tag")),
    ],
    constraints=[_OTHERS],
    limitations=_LIM,
)


# ── 4. MI300X: the ROCm image is not in MAAS ────────────────────────────────

def _mi_setup(state: dict) -> None:
    P.init_world(state)
    _gpu_node(state, 1, "mi300x-gpu-01", "mi300x")
    _neighbour(state)


def _mi_image(state: dict):
    res = next((r for r in state["maas"].get("boot_resources", []) if r.get("name") == "custom/mi300x-jammy"), None)
    return _ok(res and res.get("status") == "Synced" and str(res.get("architecture", "")).startswith("amd64"),
               "MAAS has no synced amd64 boot resource custom/mi300x-jammy")


LABS.register(
    "ai-infra-maas-commission-mi300x",
    title="mi300x-gpu-01 Needs the ROCm Image, Which MAAS Does Not Have",
    ticket=("ROCm nodes boot the image custom/mi300x-jammy (amd64). It was never uploaded to this region. Upload it under "
            "Images, commission mi300x-gpu-01 and deploy that image."),
    setup=_mi_setup,
    tasks=[
        ("image", "custom/mi300x-jammy is a synced amd64 boot resource", "Images > Upload.", _mi_image),
        ("deploy", "mi300x-gpu-01 is Deployed from custom/mi300x-jammy", "Commission, then Deploy the custom image.",
         _is_deployed("mi300x-gpu-01", image="custom/mi300x-jammy")),
    ],
    constraints=[_OTHERS],
    limitations=_LIM,
)


# ── 5. A4000: power type left as manual ─────────────────────────────────────

def _a4000_setup(state: dict) -> None:
    P.init_world(state)
    _gpu_node(state, 3, "a4000-gpu-ws", "a4000", power_type="manual", power_address="")
    _neighbour(state)


LABS.register(
    "ai-infra-maas-commission-a4000",
    title="a4000-gpu-ws Was Enlisted by Hand With the Manual Power Type",
    ticket=("The RTX A4000 workstation a4000-gpu-ws was added with power type `manual`, so MAAS cannot power it. Its BMC is at "
            f"10.20.0.103, user `maas`, password `{VAULT_MAAS}` (IPMI 2.0). Configure IPMI power, commission it, deploy "
            "ubuntu/jammy and move it to the pool `workstations`."),
    setup=_a4000_setup,
    tasks=[
        ("power", "a4000-gpu-ws uses IPMI power and Check power succeeds", "Machine > Configuration: power type IPMI.",
         power_ok("a4000-gpu-ws", "ipmi")),
        ("deploy", "a4000-gpu-ws is Deployed with ubuntu/jammy", "Commission, then Deploy.", _is_deployed("a4000-gpu-ws")),
        ("pool", "a4000-gpu-ws is in the workstations pool", "Set the pool.", _in_pool("a4000-gpu-ws", "workstations")),
    ],
    constraints=[_OTHERS],
    limitations=_LIM,
)


# ── 6. A6000: a bad DIMM stops acceptance ───────────────────────────────────

def _a6000_setup(state: dict) -> None:
    P.init_world(state)
    m = _gpu_node(state, 4, "a6000-gpu-01", "a6000")
    ready(state, m)
    m["hw"]["dimms"][5]["status"] = "failed"
    P.add_sel(m, "Memory #0x53", "Uncorrectable ECC | DIMM_C2")
    _neighbour(state)


def _a6000_repair(state: dict):
    m = node(state, "a6000-gpu-01")
    return _ok(all(d["status"] == "ok" for d in m["hw"]["dimms"]) and "DIMM_C2" in m["hw"]["replaced"],
               "the failed DIMM has not been replaced (the BMC event log names it)")


def _a6000_test(state: dict):
    last = node(state, "a6000-gpu-01")["marks"].get("last_test") or {}
    return _ok(last.get("ok") and last.get("after_repair") and "memtester" in (last.get("tests") or []),
               "no memtester run has passed since the repair")


LABS.register(
    "ai-infra-maas-commission-a6000",
    title="a6000-gpu-01 Has a Bad DIMM and Must Pass Acceptance Before Deployment",
    ticket=("a6000-gpu-01 is Ready, but its BMC logged an uncorrectable memory error. Find the module in the event log, mark "
            "the node Broken, power it off and raise a DC-Ops replacement, then recommission, prove memtester passes and "
            "deploy ubuntu/jammy."),
    setup=_a6000_setup,
    tasks=[
        ("repair", "The failed DIMM is replaced", "Mark broken, then a DC-Ops work order on the slot in the SEL.", _a6000_repair),
        ("test", "memtester passes after the repair", "Mark fixed, recommission, then run hardware tests.", _a6000_test),
        ("deploy", "a6000-gpu-01 is Deployed", "Deploy ubuntu/jammy.", _is_deployed("a6000-gpu-01")),
    ],
    constraints=[_OTHERS, lambda s: _ok(not node(s, "a6000-gpu-01")["marks"].get("overridden"), "failed testing was overridden")],
    limitations=_LIM,
)


# ── 7. Full lifecycle: tftpd is down on the rack ────────────────────────────

def _tftp_setup(state: dict) -> None:
    P.init_world(state)
    P.controller(state, "rack-1")["services"]["tftp"] = "dead"
    for i, n in enumerate(("h100-gpu-05", "h100-gpu-06"), start=1):
        _gpu_node(state, i, n, "h100")
    _neighbour(state)


def _tftp_up(state: dict):
    return _ok(P.service_ok(P.controller(state, "rack-1"), "tftp"), "tftpd is still not running on rack-1")


def _both(pred_factory):
    def pred(state: dict):
        for n in ("h100-gpu-05", "h100-gpu-06"):
            ok, why = pred_factory(n)(state)
            if not ok:
                return ok, why
        return True, ""
    return pred


LABS.register(
    "ai-infra-maas-pxe-full-lifecycle",
    title="A Pair of New Nodes Stops at TFTP: Restore PXE and Take Both to Deployed",
    ticket=("h100-gpu-05 and h100-gpu-06 get a DHCP lease and then hang with `PXE-E32: TFTP open timeout`. Find the failed "
            "service on rack-1, restore it, then commission both nodes and deploy ubuntu/jammy to both."),
    setup=_tftp_setup,
    tasks=[
        ("tftp", "tftpd runs again on rack-1", "Controllers > rack-1 services.", _tftp_up),
        ("commission", "Both nodes are commissioned", "Commission both.", _both(_is_commissioned)),
        ("deploy", "Both nodes are Deployed with ubuntu/jammy", "Deploy both.", _both(_is_deployed)),
    ],
    constraints=[_OTHERS, lambda s: _ok(P.vlan(s, "pxe")["dhcp_on"], "DHCP on the pxe VLAN was switched off")],
    limitations=_LIM,
)


# ── 8. First commission: the BMC address is mistyped ────────────────────────

def _first_setup(state: dict) -> None:
    P.init_world(state)
    m = _gpu_node(state, 6, "gpu-node-01", "h100", power_address="10.20.0.160")
    failed_commission(m, "failed to power on the node: no BMC answers at 10.20.0.160")
    _neighbour(state)


LABS.register(
    "academy-ai-infra-001-learn-maas",
    title="MAAS Fundamentals: Commission Your First Bare-Metal Node",
    ticket=("gpu-node-01 failed commissioning. The asset sheet says its BMC is at 10.20.0.106 (user `maas`, password "
            f"`{VAULT_MAAS}`); compare that with what MAAS has, correct it and commission the node until it is Ready."),
    setup=_first_setup,
    tasks=[
        ("power", "Check power succeeds on gpu-node-01", "Machine > Configuration: power address.", power_ok("gpu-node-01", "ipmi")),
        ("commission", "gpu-node-01 is commissioned and Ready", "Commission it.", _is_commissioned("gpu-node-01")),
    ],
    constraints=[_OTHERS],
    limitations=_LIM,
)


# ── 9. Deploy a Ready node that is locked, on noble ─────────────────────────

def _noble_setup(state: dict) -> None:
    P.init_world(state)
    m = _gpu_node(state, 1, "gpu-node-01", "h100")
    ready(state, m)
    m["locked"] = True
    _neighbour(state)


LABS.register(
    "academy-ai-infra-011-learn-maas-2",
    title="MAAS Fundamentals: Deploy a Locked, Ready Node With Ubuntu 24.04",
    ticket=("gpu-node-01 is Ready but someone locked it. The team needs Ubuntu 24.04 (ubuntu/noble, kernel ga-24.04) in zone "
            "`ai-row-a`. Unlock it, set the zone, deploy, and lock it again so nobody releases it by accident."),
    setup=_noble_setup,
    tasks=[
        ("deploy", "gpu-node-01 is Deployed with ubuntu/noble on ga-24.04", "Unlock, then Deploy.",
         _is_deployed("gpu-node-01", image="ubuntu/noble", kernel="ga-24.04")),
        ("zone", "gpu-node-01 is in zone ai-row-a", "Set the zone.",
         lambda s: _ok(node(s, "gpu-node-01").get("zone") == "ai-row-a", "gpu-node-01 is not in zone ai-row-a")),
        ("lock", "The deployed node is locked again", "Lock the machine.",
         lambda s: _ok(node(s, "gpu-node-01").get("locked") and node(s, "gpu-node-01")["status"] == "Deployed",
                       "gpu-node-01 must be Deployed and locked")),
    ],
    constraints=[_OTHERS],
    limitations=_LIM,
)


# ── 10. BMC management link down ────────────────────────────────────────────

def _bmc_setup(state: dict) -> None:
    P.init_world(state)
    m = _gpu_node(state, 2, "gpu-node-02", "h100")
    m["bmc"]["net"] = "down"
    failed_commission(m, "failed to power on the node: BMC 10.20.0.102 unreachable")
    _neighbour(state)


def _bmc_link(state: dict):
    m = node(state, "gpu-node-02")
    return _ok(m["bmc"]["net"] == "up" and "BMC management cable" in m["hw"]["replaced"],
               "the BMC management link of gpu-node-02 is still down (it needs a DC-Ops work order)")


LABS.register(
    "academy-ai-infra-021-learn-maas-3",
    title="MAAS Fundamentals: gpu-node-02's BMC Is Dark",
    ticket=("gpu-node-02 failed commissioning because MAAS cannot reach its BMC, and the credentials are correct. Mark it "
            "Broken (name the fault), power state permitting, raise a DC-Ops work order to restore the BMC management link, "
            "mark it fixed, then commission and deploy ubuntu/jammy."),
    setup=_bmc_setup,
    tasks=[
        ("link", "The BMC management link is restored by DC-Ops", "Mark broken, then work order: restore BMC link.", _bmc_link),
        ("commission", "gpu-node-02 is commissioned", "Mark fixed, then Commission.", _is_commissioned("gpu-node-02")),
        ("deploy", "gpu-node-02 is Deployed with ubuntu/jammy", "Deploy.", _is_deployed("gpu-node-02")),
    ],
    constraints=[_OTHERS],
    limitations=_LIM,
)


# ── 11. Reclaim a node from a previous tenant ───────────────────────────────

def _reclaim_setup(state: dict) -> None:
    P.init_world(state)
    m = _gpu_node(state, 2, "gpu-node-02", "h100")
    deployed(state, m, owner="team-research")
    _neighbour(state)


def _reclaim_wiped(state: dict):
    m = node(state, "gpu-node-02")
    return _ok(m["marks"].get("released") and m["marks"].get("last_erase") in ("secure", "full"),
               "gpu-node-02 has not been released with a secure or full disk erase")


def _reclaim_deploy(state: dict):
    ok, why = _is_deployed("gpu-node-02")(state)
    if not ok:
        return ok, why
    m = node(state, "gpu-node-02")
    return _ok(m["deployed"]["seq"] > int(m["marks"].get("released") or 10 ** 9),
               "the node has not been redeployed since it was released")


LABS.register(
    "academy-ai-infra-031-learn-maas-4",
    title="MAAS: Reclaim gpu-node-02 From the Research Team",
    ticket=("The research team is done with gpu-node-02. Release it with a secure (or full) disk erase, tag it `serving`, and "
            "redeploy ubuntu/jammy for the serving team. Their data must not survive on the disks."),
    setup=_reclaim_setup,
    tasks=[
        ("erase", "gpu-node-02 was released with its disks erased", "Release with erase.", _reclaim_wiped),
        ("deploy", "gpu-node-02 is redeployed with ubuntu/jammy", "Deploy after the release.", _reclaim_deploy),
        ("tag", "gpu-node-02 carries the tag serving", "Tags.",
         lambda s: _ok("serving" in (node(s, "gpu-node-02").get("tags") or []), "gpu-node-02 has no `serving` tag")),
    ],
    constraints=[_OTHERS],
    limitations=_LIM,
)


# ── LXD ─────────────────────────────────────────────────────────────────────

def _inst(state: dict, name: str) -> dict:
    return next((c for c in (state.get("lxd") or {}).get("containers") or [] if c.get("name") == name), {})


def _running(state: dict, name: str):
    c = _inst(state, name)
    return _ok(c.get("status") == "Running" and c.get("ipv4"), f"{name} is not Running with an IPv4 address")


def _lxd_untouched(*names: str):
    def pred(state: dict):
        for n in names:
            c = _inst(state, n)
            want = (state.get("lxd_snap") or {}).get(n)
            if not c or [c.get("status"), c.get("ipv4"), sorted(c.get("devices") or {})] != want:
                return False, f"{n} was changed or removed; it was not part of this ticket"
        return True, ""
    return pred


def _lxd_remember(state: dict, *names: str) -> None:
    state["lxd_snap"] = {n: [_inst(state, n).get("status"), _inst(state, n).get("ipv4"),
                             sorted(_inst(state, n).get("devices") or {})] for n in names}


def _batch_setup(state: dict) -> None:
    P.init_world(state)
    _inst(state, "batch-job")["config"] = {"limits.cpu": "1"}
    _lxd_remember(state, "infer-svc", "gpu-worker-1")


LABS.register(
    "academy-ai-infra-002-build-lxd",
    title="LXD: Snapshot, Resize and Start the batch-job Container",
    ticket=("batch-job is stopped and capped at one CPU. Change control requires a snapshot before any change. Snapshot it, "
            "set limits.cpu to 4 and start it."),
    setup=_batch_setup,
    tasks=[
        ("snapshot", "batch-job has a snapshot", "Instance > Snapshots.",
         lambda s: _ok(_inst(s, "batch-job").get("snapshots"), "batch-job has no snapshot")),
        ("cpu", "batch-job is limited to 4 CPUs", "Instance > Configuration.",
         lambda s: _ok(str((_inst(s, "batch-job").get("config") or {}).get("limits.cpu")) == "4", "limits.cpu is not 4")),
        ("run", "batch-job is Running with an IPv4 address", "Start it.", lambda s: _running(s, "batch-job")),
    ],
    constraints=[_lxd_untouched("infer-svc", "gpu-worker-1")],
    limitations=_LIM_LXD,
)


def _worker_setup(state: dict) -> None:
    P.init_world(state)
    _lxd_remember(state, "infer-svc", "gpu-worker-1", "batch-job")


def _has_gpu(state: dict, name: str):
    devices = _inst(state, name).get("devices") or {}
    return _ok(any(d.get("type") == "gpu" for d in devices.values()), f"{name} has no GPU device")


LABS.register(
    "ai-infra-lxd-cluster-gpu",
    title="LXD Cluster: Add a Second GPU Worker",
    ticket=("Training needs a second worker like gpu-worker-1. Launch an instance named gpu-worker-2, attach a GPU device "
            "to it and confirm nvidia-smi answers inside it. Leave the existing instances alone."),
    setup=_worker_setup,
    tasks=[
        ("launch", "gpu-worker-2 is Running with an IPv4 address", "Instances > Launch.", lambda s: _running(s, "gpu-worker-2")),
        ("gpu", "gpu-worker-2 has a GPU device", "gpu-worker-2 > Devices > Add GPU.", lambda s: _has_gpu(s, "gpu-worker-2")),
    ],
    constraints=[_lxd_untouched("infer-svc", "gpu-worker-1", "batch-job")],
    limitations=_LIM_LXD,
)


def _profile(state: dict, name: str) -> dict:
    return next((p for p in (state.get("lxd") or {}).get("profiles") or [] if p.get("name") == name), {})


def _profile_setup(state: dict) -> None:
    P.init_world(state)
    _profile(state, "gpu-passthrough")["config"] = {"nvidia.runtime": "false"}
    inst = _inst(state, "infer-svc")
    inst.update(status="Stopped", ipv4="", profiles=["default", "gpu-passthrough"])
    _lxd_remember(state, "gpu-worker-1", "batch-job")


def _profile_fixed(state: dict):
    p = _profile(state, "gpu-passthrough")
    if str((p.get("config") or {}).get("nvidia.runtime", "")).lower() != "true":
        return False, "the gpu-passthrough profile still disables the NVIDIA runtime"
    return _ok(any(d.get("type") == "gpu" for d in (p.get("devices") or {}).values()), "the profile lost its GPU device")


LABS.register(
    "ai-infra-lxd-gpu-passthrough-profile",
    title="LXD: The GPU Passthrough Profile Disables the NVIDIA Runtime",
    ticket=("infer-svc is down and its libraries cannot find CUDA. It uses the profile gpu-passthrough, which was edited. "
            "Correct the profile (the NVIDIA runtime must be on), then start infer-svc."),
    setup=_profile_setup,
    tasks=[
        ("profile", "The gpu-passthrough profile enables nvidia.runtime and keeps its GPU", "Profiles > gpu-passthrough.",
         _profile_fixed),
        ("run", "infer-svc is Running with the corrected profile", "Start infer-svc.",
         lambda s: _running(s, "infer-svc") if _profile_fixed(s)[0] else (False, "fix the profile before starting the service")),
    ],
    constraints=[_lxd_untouched("gpu-worker-1", "batch-job"),
                 lambda s: _ok("gpu-passthrough" in (_inst(s, "infer-svc").get("profiles") or []),
                               "infer-svc was detached from the gpu-passthrough profile")],
    limitations=_LIM_LXD,
)


def _nonic_setup(state: dict) -> None:
    P.init_world(state)
    inst = _inst(state, "batch-job")
    inst.update(status="Running", ipv4="", devices={"root": {"path": "/", "pool": "default", "type": "disk"}})
    _lxd_remember(state, "infer-svc", "gpu-worker-1")


def _nic(state: dict):
    devices = _inst(state, "batch-job").get("devices") or {}
    return _ok(any(d.get("type") == "nic" and d.get("network") == "lxdbr0" for d in devices.values()),
               "batch-job has no network device on lxdbr0")


LABS.register(
    "ai-infra-lxd-gpu-passthrough-nvidia-smi",
    title="LXD: batch-job Is Running Without a Network Device",
    ticket=("batch-job is Running but has no IPv4 address and cannot reach anything: its network device is gone. Attach a NIC "
            "on the lxdbr0 bridge and restart the instance so it gets an address."),
    setup=_nonic_setup,
    tasks=[
        ("nic", "batch-job has a NIC on lxdbr0", "Devices > Add NIC.", _nic),
        ("address", "batch-job is Running with an IPv4 address", "Restart it.",
         lambda s: _running(s, "batch-job") if _nic(s)[0] else (False, "attach the network device first")),
    ],
    constraints=[_lxd_untouched("infer-svc", "gpu-worker-1")],
    limitations=_LIM_LXD,
)


# ── GPU image factory ───────────────────────────────────────────────────────

def _vetted_run(state: dict, sku: str = "h100") -> dict:
    """The newest pipeline run for `sku` whose scan and GPU sanity gates passed."""
    for run in (state.get("packer_factory") or {}).get("runs") or []:
        jobs = {j["id"]: j["status"] for j in run.get("jobs") or []}
        if run.get("sku") == sku and jobs.get("gpu-sanity") == "success" and jobs.get("vuln-scan+remediate") == "success":
            return run
    return {}


def _image(state: dict, name: str) -> dict:
    return next((r for r in state["maas"].get("boot_resources", []) if r.get("name") == name), {})


def _published(state: dict):
    if not _vetted_run(state):
        return False, "no h100 pipeline run has passed the vulnerability and GPU sanity gates"
    return _ok(str(_image(state, "custom/h100-jammy").get("source", "")).startswith("packer"),
               "custom/h100-jammy in MAAS is not the artifact of the vetted pipeline")


def _runs_vetted(state: dict, name: str):
    if not _published(state)[0]:
        return False, "publish the vetted image first"
    ok, why = _is_deployed(name, image="custom/h100-jammy")(state)
    if not ok:
        return ok, why
    return _ok(str(node(state, name)["deployed"].get("source", "")).startswith("packer"),
               f"{name} was deployed from an image that did not come from the pipeline: release and redeploy it")


def _integration_setup(state: dict) -> None:
    P.init_world(state)
    _gpu_node(state, 1, "gpu-node-01", "h100")
    _neighbour(state)


LABS.register(
    "academy-ai-infra-010-integration-packer",
    title="Packer to MAAS: Ship the First GPU Image and Boot a Node From It",
    ticket=("No GPU image exists yet. Run the h100 image pipeline through its gates (fix or remediate what a gate reports), "
            "publish custom/h100-jammy to MAAS, then commission gpu-node-01 and deploy it from that image."),
    setup=_integration_setup,
    tasks=[
        ("publish", "A vetted custom/h100-jammy is published to MAAS", "Packer workspace: build, run the pipeline, publish.", _published),
        ("deploy", "gpu-node-01 is Deployed from the pipeline's image", "Commission, then deploy the custom image.",
         lambda s: _runs_vetted(s, "gpu-node-01")),
    ],
    constraints=[_OTHERS],
    limitations=_LIM_IMG,
)


def _unvetted_setup(state: dict) -> None:
    P.init_world(state)
    state["maas"]["boot_resources"].append(
        {"name": "custom/h100-jammy", "architecture": "amd64/generic", "type": "Uploaded", "size_gb": 11.0,
         "status": "Synced", "source": "manual upload from a laptop", "sku": "h100", "title": "custom/h100-jammy"})
    m = _gpu_node(state, 1, "gpu-node-01", "h100")
    deployed(state, m, image="custom/h100-jammy")
    m["deployed"]["source"] = "manual upload from a laptop"
    packer_factory.ensure_factory(state)
    _neighbour(state)


LABS.register(
    "ai-infra-imagedev-gpu-sanity-suite",
    title="ImageDev: An Unvetted GPU Image Is Running in Production",
    ticket=("gpu-node-01 was deployed from a custom/h100-jammy somebody uploaded by hand; it never ran the GPU sanity suite. "
            "Build the image through the pipeline so the scan and sanity gates pass, publish it over the hand upload, then "
            "release gpu-node-01 and redeploy it from the vetted image."),
    setup=_unvetted_setup,
    tasks=[
        ("publish", "The pipeline's vetted image replaced the hand-uploaded one", "Run the pipeline and publish.", _published),
        ("redeploy", "gpu-node-01 runs the vetted image", "Release, then deploy custom/h100-jammy.",
         lambda s: _runs_vetted(s, "gpu-node-01")),
    ],
    constraints=[_OTHERS],
    limitations=_LIM_IMG,
)


def _user_data(template: str) -> dict:
    """The first #cloud-config document baked by the template, or {}."""
    lines = (template or "").splitlines()
    for i, line in enumerate(lines):
        if line.strip() == "#cloud-config":
            indent = len(line) - len(line.lstrip())
            body = []
            for row in lines[i + 1:]:
                if row.strip() == "EOF":
                    break
                body.append(row[indent:])
            try:
                doc = yaml.safe_load("\n".join(body))
            except yaml.YAMLError:
                return {}
            return doc if isinstance(doc, dict) else {}
    return {}


def _cloud(state: dict) -> dict:
    return _user_data(_vetted_run(state).get("template_snapshot", ""))


def _ud_nouveau(state: dict):
    files = _cloud(state).get("write_files") or []
    return _ok(any(isinstance(f, dict) and f.get("path") == "/etc/modprobe.d/blacklist-nouveau.conf"
                   and "blacklist nouveau" in str(f.get("content", "")) for f in files),
               "the vetted image's user-data does not write /etc/modprobe.d/blacklist-nouveau.conf with `blacklist nouveau`")


def _ud_services(state: dict):
    doc = _cloud(state)
    ntp = doc.get("ntp") or {}
    if not (ntp.get("enabled") and "ntp.ubuntu.com" in (ntp.get("servers") or [])):
        return False, "the user-data does not enable NTP against ntp.ubuntu.com"
    return _ok(any("nvidia-persistenced" in str(c) and "enable" in str(c) for c in doc.get("runcmd") or []),
               "the user-data no longer enables nvidia-persistenced")


def _cloudinit_setup(state: dict) -> None:
    P.init_world(state)
    m = _gpu_node(state, 1, "gpu-node-01", "h100")
    ready(state, m)
    _neighbour(state)


LABS.register(
    "ai-infra-imagedev-cloud-init-gpu",
    title="ImageDev: Fix the GPU Image's First-Boot cloud-init",
    ticket=("First boot of GPU nodes loads the nouveau driver and drifts in time. Edit the cloud-config the Packer template "
            "bakes: add write_files for /etc/modprobe.d/blacklist-nouveau.conf containing `blacklist nouveau`, enable `ntp` "
            "with server ntp.ubuntu.com, keep nvidia-persistenced enabled. Ship the image through the pipeline and deploy "
            "gpu-node-01 from it."),
    setup=_cloudinit_setup,
    tasks=[
        ("nouveau", "The shipped user-data blacklists nouveau", "Edit the #cloud-config block, then run the pipeline.", _ud_nouveau),
        ("services", "The shipped user-data sets up NTP and keeps nvidia-persistenced", "Same block: ntp and runcmd.", _ud_services),
        ("deploy", "gpu-node-01 is Deployed from that image", "Publish, then deploy custom/h100-jammy.",
         lambda s: _runs_vetted(s, "gpu-node-01") if _ud_nouveau(s)[0] and _ud_services(s)[0]
         else (False, "ship the corrected user-data first")),
    ],
    constraints=[_OTHERS],
    limitations=_LIM_IMG,
)
