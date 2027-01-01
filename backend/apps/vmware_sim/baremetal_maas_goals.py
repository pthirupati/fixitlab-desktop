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


# Console labs whose preset lives in `baremetal_engine._apply_preset`: graded on engine state, never on a marker file.
CONSOLE_SLUGS = frozenset({
    "ai-infra-maas-rescue-mode", "ai-infra-maas-rescue-exit", "ai-infra-maas-settings-ntp",
    "ai-infra-imagedev-matrix-h100-h200-b300-mi300", "academy-ai-infra-007-automation-pxe",
})


def _console_unmet(state: dict) -> str | None:
    slug = state.get("console_slug") or ""
    maas = state.get("maas") or {}
    if slug in ("ai-infra-maas-rescue-mode", "ai-infra-maas-rescue-exit"):
        node = next((m for m in maas.get("machines") or [] if m.get("id") == 2), None)
        if node is None:
            return "gpu-node-02 is no longer enlisted"
        if node.get("status") != "Deployed":
            return f"gpu-node-02 is {node.get('status')}; it must be back to Deployed"
        if slug.endswith("rescue-mode") and not any(
                "Exiting rescue mode" in str(e) for e in (node.get("events") or []) + (node.get("log") or [])):
            return "gpu-node-02 has not been through rescue mode yet"
    if slug == "ai-infra-maas-settings-ntp":
        settings = maas.get("settings") or {}
        if "." not in str(settings.get("ntp_servers") or ""):
            return "the NTP servers setting does not name a server"
        if str(settings.get("commissioning_distro_series") or "").strip().lower() != "jammy":
            return "the default commissioning release must be jammy"
    return None


def setup(state: dict, slug: str) -> bool:
    if slug in CONSOLE_SLUGS:
        state["console_slug"] = slug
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
        return _console_unmet(state)
    machine = next((m for m in state["maas"]["machines"] if m["id"] == goal["machine_id"]), None)
    if machine is None:
        return f"machine {goal['machine_id']} is no longer enlisted"
    if machine["status"] not in _DONE[goal["status"]]:
        return f"{machine['hostname']} is {machine['status']}; this lab needs it {goal['status']}"
    if not any(p.get("type") == "gpu" for p in machine.get("pci_devices") or []):
        return f"{machine['hostname']} has no commissioned GPU inventory yet"
    return None
