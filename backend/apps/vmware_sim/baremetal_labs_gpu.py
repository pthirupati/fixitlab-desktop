"""GPU bare-metal labs: a custom deploy image built for the wrong architecture, and a GPU missing from the PCI bus.

Faults live in `baremetal_physical` state (boot_resources, hw.gpu_missing); tasks and constraints read that state.
"""

from __future__ import annotations

from . import baremetal_physical as P
from .baremetal_labs import LABS, VAULT_MAAS, bystander, deployed, node, ready, untouched

_LIM = [
    "A training model of MAAS 3.x and a GPU server, not real hardware: there is no GPU, driver or CUDA behind it. An image is "
    "judged by its name, architecture and sync state only (its contents are not modelled), and the gpu-sanity test is a "
    "presence check of the PCI slots, not a workload.",
]
_IMAGE = "custom/h100-jammy"
_STALE = "custom/h100-focal"


def _ok(cond: bool, bad: str):
    return (True, "") if cond else (False, bad)


def _resource(state: dict, name: str) -> dict | None:
    return next((r for r in state["maas"]["boot_resources"] if r["name"] == name), None)


# ── 1. custom GPU image uploaded for the wrong architecture ─────────────────

def _image_setup(state: dict) -> None:
    P.init_world(state)
    by = P.make_machine(state, 1, "gpu-node-01", power_pass=VAULT_MAAS, gpu=True)
    deployed(state, by, image=_IMAGE)
    bystander(by)
    state["maas"]["boot_resources"] += [
        {"name": _IMAGE, "architecture": "arm64/generic", "type": "Uploaded", "size_gb": 12.0, "status": "Synced",
         "source": "upload", "title": "H100 Ubuntu 22.04 (re-uploaded)"},
        {"name": _STALE, "architecture": "amd64/generic", "type": "Uploaded", "size_gb": 11.0, "status": "Synced",
         "source": "upload", "title": "H100 Ubuntu 20.04 (withdrawn)"},
    ]
    m = P.make_machine(state, 2, "gpu-node-02", power_pass=VAULT_MAAS, gpu=True)
    ready(state, m)
    m["status"], m["power"], m["owner"], m["boot_resource"] = "Failed deployment", "on", "admin", _IMAGE
    why = f"boot image {_IMAGE} is arm64/generic, the machine is amd64/generic"
    m["log"] = [{"time": "2026-10-25T22:10:00Z", "message": f"Deployment failed: {why}"}]
    m["plan_result"] = {"kind": "deploy", "outcome": "fail", "reason": why}


def _image_arch(state: dict):
    r = _resource(state, _IMAGE)
    return _ok(bool(r) and r["status"] == "Synced" and r["architecture"].startswith("amd64"),
               f"{_IMAGE} is not available as an amd64 image (the GPU nodes are amd64/generic)")


def _image_stale(state: dict):
    return _ok(_resource(state, _STALE) is None, f"the withdrawn image {_STALE} is still offered for deployment")


def _image_deployed(state: dict):
    if not _image_arch(state)[0]:
        return False, "fix the image first"
    m = node(state, "gpu-node-02")
    return _ok(m["status"] == "Deployed" and (m.get("deployed") or {}).get("image") == _IMAGE,
               f"gpu-node-02 is not deployed with {_IMAGE} (status {m['status']})")


LABS.register(
    "bm-gpu-custom-image",
    title="gpu-node-02 Fails to Deploy: the GPU Image Was Uploaded for the Wrong Architecture",
    ticket=(f"Deploying gpu-node-02 (amd64) with the team's {_IMAGE} image fails. Someone re-uploaded that image this morning. "
            f"Replace it with an amd64 build under the same name, delete the withdrawn {_STALE} image so nobody deploys it, then "
            "release gpu-node-02 and deploy it with the fixed image. gpu-node-01 is in production: do not touch it, and leave "
            "the synced Ubuntu images and the commissioning series as they are."),
    setup=_image_setup,
    tasks=[
        ("image", f"{_IMAGE} is available as an amd64 image",
         "Images: the Architecture column shows what the upload was tagged as. Upload the same name again as amd64/generic.", _image_arch),
        ("stale", f"The withdrawn {_STALE} image is deleted", "Images: Delete on that row.", _image_stale),
        ("deploy", f"gpu-node-02 is deployed with {_IMAGE}", "Release the failed machine, then Deploy and pick the image.", _image_deployed),
    ],
    constraints=[
        untouched("gpu-node-01"),
        lambda s: _ok(all((_resource(s, n) or {}).get("status") == "Synced" for n in ("ubuntu/jammy", "ubuntu/noble")),
                      "a synced Ubuntu image was removed"),
        lambda s: _ok(s["maas"]["settings"]["commissioning_distro_series"] == "jammy", "the commissioning series was changed"),
    ],
    limitations=_LIM,
)


# ── 2. a GPU that is not on the PCI bus ─────────────────────────────────────

def _bus_setup(state: dict) -> None:
    P.init_world(state)
    by = P.make_machine(state, 1, "gpu-node-01", power_pass=VAULT_MAAS, gpu=True)
    deployed(state, by)
    bystander(by)
    m = P.make_machine(state, 3, "gpu-node-03", power_pass=VAULT_MAAS, gpu=True)
    m["hw"]["gpu_missing"] = ["GPU3"]
    ready(state, m)
    P.add_sel(m, "GPU3", "Slot presence: device not detected on the PCIe bus")


def _bus_broken(state: dict):
    marks = node(state, "gpu-node-03")["marks"]
    return _ok(bool(marks.get("broken")) and "gpu3" in marks.get("broken_comment", "").lower().replace(" ", ""),
               "gpu-node-03 has not been marked Broken with a comment naming the missing GPU slot")


def _bus_repair(state: dict):
    m = node(state, "gpu-node-03")
    return _ok(not m["hw"].get("gpu_missing") and "GPU3" in m["hw"]["replaced"],
               "DC-Ops has not reseated the GPU that is missing from the bus")


def _bus_verified(state: dict):
    m = node(state, "gpu-node-03")
    marks = m["marks"]
    last = marks.get("last_test") or {}
    if not _bus_repair(state)[0]:
        return False, "repair the GPU first"
    if marks.get("commissioned", 0) <= marks.get("repaired", 0):
        return False, "gpu-node-03 has not been recommissioned since the repair"
    return _ok(bool(last.get("ok")) and "gpu-sanity" in last.get("tests", []) and last.get("seq", 0) > marks["commissioned"],
               "no passing gpu-sanity test since the recommissioning")


def _bus_deployed(state: dict):
    if not _bus_verified(state)[0]:
        return False, "verify the repaired node before it goes back into service"
    m = node(state, "gpu-node-03")
    return _ok(m["status"] == "Deployed", f"gpu-node-03 is not deployed (status {m['status']})")


LABS.register(
    "bm-gpu-missing-on-bus",
    title="gpu-node-03 Is Ready With Seven GPUs Instead of Eight",
    ticket=("The scheduler team refuses gpu-node-03: it is an 8-GPU server and only seven show up. MAAS still says Ready, because "
            "commissioning records what it finds. Find the empty slot (PCI devices, BMC event log), mark the node Broken with a "
            "comment naming the slot, have DC-Ops reseat that GPU, recommission, run the gpu-sanity test and deploy. "
            "gpu-node-01 is in production: leave it alone."),
    setup=_bus_setup,
    tasks=[
        ("diagnose", "gpu-node-03 is marked Broken with a comment naming the missing slot",
         "Machine > PCI devices counts the GPUs; the BMC event log (ipmitool sel list) names the slot.", _bus_broken),
        ("repair", "DC-Ops reseated the missing GPU", "Work order on the Broken, powered-off machine: reseat_gpu and the slot.", _bus_repair),
        ("verify", "gpu-node-03 was recommissioned and passed gpu-sanity", "Mark fixed, Commission, then Tests with gpu-sanity.", _bus_verified),
        ("deploy", "gpu-node-03 is deployed", "Deploy it once the test passes.", _bus_deployed),
    ],
    constraints=[
        untouched("gpu-node-01"),
        lambda s: _ok(node(s, "gpu-node-03")["hw"]["replaced"] in ([], ["GPU3"]), "only the missing GPU should be reseated"),
        lambda s: _ok(not node(s, "gpu-node-03")["marks"].get("overridden"), "a failed test was overridden"),
    ],
    limitations=_LIM + ["Hardware repair is a DC-Ops work order that completes instantly."],
)
