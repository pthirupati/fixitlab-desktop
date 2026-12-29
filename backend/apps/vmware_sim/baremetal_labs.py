"""Graded MAAS / bare-metal labs: registry and helpers shared by the family modules.

Families (imported lazily by `LABS`):
    baremetal_labs_power  - BMC credentials, IPMI account privilege, power type
    baremetal_labs_boot   - PXE: DHCP on the right VLAN, relay, TFTP, boot images
    baremetal_labs_life   - hardware tests, storage and network at deploy, release/erase, thermal
    baremetal_labs_gpu    - GPU hosts: a custom deploy image, a GPU missing from the PCI bus
    baremetal_labs_classic- rebuilds of the four hand-made MAAS labs (address typo, BMC link down, wrong NIC VLAN, airflow)

Every task is a predicate over the engine state (`baremetal_physical` model), never a marker the engine clears as a side
effect. See `graded_labs.py` for the contract.
"""

from __future__ import annotations

from . import baremetal_physical as P
from . import graded_labs

LABS = graded_labs.LabSet("baremetal", families=("baremetal_labs_power", "baremetal_labs_boot", "baremetal_labs_life", "baremetal_labs_classic", "baremetal_labs_ops", "baremetal_labs_fleet", "baremetal_labs_gpu"))

VAULT_MAAS = "Maas-Rotated-0426"
VAULT_ADMIN = "Rack-A-admin-26"


def node(state: dict, name: str) -> dict:
    for m in state["maas"]["machines"]:
        if m["hostname"] == name:
            return m
    raise KeyError(name)


def ready(state: dict, m: dict, *, pool: str | None = None) -> dict:
    """Make `m` a commissioned, healthy Ready machine (a bystander, or the starting point of a later phase)."""
    m["status"], m["power"] = "Ready", "off"
    marks = m.setdefault("marks", {})
    seq = P.next_seq(state)
    marks.update(seq=seq, commissioned=seq, last_commission_ok=True, hw_changed=False)
    P._fill_inventory(m)
    m["commissioning_results"] = P.commissioning_rows(m)
    if pool:
        m["pool"] = pool
    return m


def deployed(state: dict, m: dict, *, owner: str = "admin", image: str = "ubuntu/jammy", kernel: str = "ga-22.04") -> dict:
    ready(state, m)
    m["status"], m["power"], m["owner"] = "Deployed", "on", owner
    m["os"], m["boot_resource"] = "Ubuntu 22.04 LTS", image
    seq = P.next_seq(state)
    m["marks"]["deployed"] = m["marks"]["seq"] = seq
    m["deployed"] = {"os": m["os"], "image": image, "kernel": kernel, "storage": dict(m.get("storage_cfg") or {}),
                     "net": P.deployed_network(state, m), "seq": seq}
    return m


def failed_commission(m: dict, reason: str) -> None:
    m["status"], m["power"] = "Failed commissioning", "off"
    m["commissioning_results"] = [{"name": "30-maas-01-bmc-config", "status": "failed", "runtime": 0.0, "detail": reason}]
    m.setdefault("marks", {})["last_commission_ok"] = False
    m["log"] = [{"time": "2026-10-25T22:10:00Z", "message": f"Commissioning failed: {reason}"}]


def seed_fan_sel(m: dict, fan_id: str) -> None:
    n = int(fan_id[3:])
    P.add_sel(m, f"Fan #{0x2f + n:#04x}", "Lower Critical going low", "Asserted")


def commissioned_ok(state: dict, name: str):
    m = node(state, name)
    if m["status"] not in ("Ready", "Allocated", "Deploying", "Deployed") or not m["marks"].get("last_commission_ok"):
        return False, f"{name} has not finished commissioning (status {m['status']}): " + (
            (m.get("plan_result") or {}).get("reason") or "run Commission once the cause is fixed")
    return True, ""


def all_commissioned(*names: str):
    def pred(state: dict):
        for n in names:
            ok, why = commissioned_ok(state, n)
            if not ok:
                return False, why
        return True, ""
    return pred


def power_ok(name: str, ptype: str | None = None):
    def pred(state: dict):
        m = node(state, name)
        ok, why = P.power_check(state, m)
        if not ok:
            return False, f"MAAS cannot control power on {name}: {why}"
        if ptype and m["power_params"]["power_type"] != ptype:
            return False, f"{name}: power type is {m['power_params']['power_type']}, this BMC needs {ptype}"
        return True, ""
    return pred


def _snap(m: dict) -> dict:
    return {"status": m["status"], "pool": m["pool"], "locked": bool(m.get("locked")), "owner": m.get("owner", ""),
            "pp": dict(m["power_params"]), "cfg": repr(m.get("storage_cfg")), "replaced": list(m["hw"]["replaced"]),
            "net": [[i["name"], i.get("ip_mode"), i.get("ip"), i.get("vlan")] for i in m["interfaces"]],
            "wiped": [d.get("wiped") for d in m["hw"]["disks"]], "power": m["power"],
            "users": repr(m["bmc"]["users"])}


def bystander(m: dict) -> dict:
    """Record a machine's state so a constraint can prove the lab did not disturb it."""
    m.setdefault("marks", {})["snap"] = _snap(m)
    return m


def untouched(*names: str):
    def pred(state: dict):
        for n in names:
            m = node(state, n)
            if _snap(m) != m["marks"].get("snap"):
                return False, f"{n} was changed (it is not part of this fault): only the faulted machine may be touched"
        return True, ""
    return pred


def not_overridden(*names: str):
    def pred(state: dict):
        for n in names:
            if node(state, n)["marks"].get("overridden"):
                return False, f"{n}: failed testing was overridden instead of repairing the hardware"
        return True, ""
    return pred
