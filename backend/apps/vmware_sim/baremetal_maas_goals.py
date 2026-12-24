"""MAAS commission/deploy labs: seed the node each lab's text describes and grade the state it asks for.

`setup` puts the right machine in the right starting status (with the lab's own GPU model); `unmet` reads the machine's real
status after the lifecycle clock has advanced, so starting a commission is not enough to pass.
"""
from __future__ import annotations

_DONE = {"Ready": ("Ready", "Deployed"), "Deployed": ("Deployed",)}
_GPU_KEYS = ("a4000", "a6000", "b300", "h100", "h200", "mi300x")


def _wanted(slug: str) -> tuple[int, str, str, str] | None:
    """(machine id, starting status, required status, GPU key) for a MAAS lifecycle lab."""
    if slug.startswith("ai-infra-maas-commission-"):
        sku = slug.rsplit("-", 1)[-1]
        return (1, "New", "Deployed", sku) if sku in _GPU_KEYS else None
    if slug == "ai-infra-maas-pxe-full-lifecycle":
        return 1, "New", "Deployed", "h100"
    if slug.startswith("academy-ai-infra-") and "learn-maas" in slug:
        number = slug.split("-")[3]
        if number == "001":
            return 1, "New", "Ready", "h100"
        if number == "011":
            return 1, "Ready", "Deployed", "h100"
        return 2, "Failed", "Deployed", "h100"
    return None


def setup(state: dict, slug: str) -> bool:
    want = _wanted(slug)
    if not want:
        return False
    mid, start, goal, sku = want
    machine = next(m for m in state["maas"]["machines"] if m["id"] == mid)
    machine["gpu_key"] = sku
    machine["status"] = start
    if start == "New":
        machine.update(power="off", ip="", os="", progress=0, pci_devices=[], commissioning_results=[])
    broken = {}
    if start != "Ready":
        broken["machine_needs_commission"] = mid
    if start == "Failed":
        broken["bmc_unreachable"] = True
    else:
        for bmc in state["ipmi"]["bmc_hosts"]:
            bmc.update(reachable=True, power="off")
    state["broken"] = broken
    state["maas_goal"] = {"machine_id": mid, "status": goal}
    host = machine["hostname"]
    verb = {"Ready": f"Commission {host} until it is Ready.",
            "Deployed": f"Bring {host} to Deployed." if start == "Ready" else f"Commission {host} and deploy an OS to it."}[goal]
    state["goal"] = {"title": "MAAS node lifecycle", "objective": verb}
    return True


def unmet(state: dict) -> str | None:
    goal = state.get("maas_goal")
    if not goal:
        return None
    machine = next((m for m in state["maas"]["machines"] if m["id"] == goal["machine_id"]), None)
    if machine is None:
        return f"machine {goal['machine_id']} is no longer enlisted"
    if machine["status"] not in _DONE[goal["status"]]:
        return f"{machine['hostname']} is {machine['status']}; this lab needs it {goal['status']}"
    if not any(p.get("type") == "gpu" for p in machine.get("pci_devices") or []):
        return f"{machine['hostname']} has no commissioned GPU inventory yet"
    return None
