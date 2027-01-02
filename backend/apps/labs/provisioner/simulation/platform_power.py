"""A reboot or shutdown typed in an ``ssh`` session to another machine is done to that machine on its own platform:
the ESXi host in vCenter and on the data center floor, the virtual machine in vCenter, the floor server at its BMC,
the cloud instance in its console. The platform's record then says the same as the shell.

The lab's own server is not handled here (``RHELShell`` already reports it), only a machine reached from it.
"""
from __future__ import annotations

import logging
from importlib import import_module

from . import hw_faults, hw_shell, sim_store
from .sim_graph import short_name

logger = logging.getLogger(__name__)


def _saved(session_id, engine: str) -> dict:
    sim_store._load_engines()  # noqa: SLF001
    return (sim_store.load(str(session_id), engine) or {}).get("state") or {}


def apply(session_id, hostname: str, reboot: bool) -> bool:
    """True when a platform of this environment holds the machine and took the action. Scored consoles are left alone:
    what their labs can reach is part of the exercise."""
    sid, name = str(session_id or ""), short_name(hostname)
    if not sid or not name:
        return False
    try:
        vcenter = _saved(sid, "vmware")
        floor = _saved(sid, "datacenter")
        if hw_shell.is_esxi(name):
            return _hypervisor(sid, name, reboot, floor)
        vm = next((v for v in vcenter.get("vms") or [] if short_name(v.get("name")) == name), None)
        if vm is not None and not vcenter.get("graded"):
            from apps.vmware_sim import engine as vmware

            return bool(vmware.apply_action(sid, "reboot" if reboot else "power_off", {"vm_id": vm["id"]}).get("ok"))
        server = next((s for s in floor.get("servers") or [] if short_name(s.get("hostname")) == name), None)
        if server is not None and not floor.get("graded") and not server.get("lab_node"):
            from apps.vmware_sim import datacenter_engine

            return bool(datacenter_engine.apply_action(
                sid, "bmc_power", {"asset_id": server["id"], "mode": "cycle" if reboot else "off"}).get("ok"))
        if not reboot:
            from .server_identity import stop_cloud_instance

            return bool(stop_cloud_instance(sid, name))
        return cloud_reboot(sid, {name})
    except Exception:  # noqa: BLE001 - the shell's own reboot still happens
        logger.warning("could not tell the platform of %s about its power", name, exc_info=True)
    return False


# engine -> (list of machines in its state, state field, value of a running machine, address field)
_CLOUDS = {"aws": ("instances", "state", "running", "privateIp"), "azure": ("vms", "power_state", "running", "private_ip"),
           "gcp": ("instances", "status", "RUNNING", "internal_ip")}


def cloud_reboot(session_id, names: set, addresses: set = frozenset()) -> bool:
    """A reboot from inside the guest of a running cloud instance: counted on the instance and written to the
    console's event and activity log. The instance stays running, as it does in a real cloud, so no lifecycle
    transition runs and nothing a lab grades changes. True when a cloud console here holds the machine."""
    sid = str(session_id or "")
    try:
        return bool(sid) and any([_log_guest_reboot(sid, engine, names, addresses) for engine in _CLOUDS])
    except Exception:  # noqa: BLE001 - the shell's own reboot still happens
        logger.warning("could not record a guest reboot in the cloud console", exc_info=True)
        return False


def _log_guest_reboot(session_id: str, engine: str, names: set, addresses: set) -> bool:
    module = import_module(f"apps.vmware_sim.{engine}_engine")
    listing, field, running, address = _CLOUDS[engine]
    with sim_store.lock(session_id):
        entry = module._load(session_id)  # noqa: SLF001 - never seed a cloud that was not opened
        if not entry:
            return False
        state = entry["state"]
        module._advance_lifecycle(state)  # noqa: SLF001
        machine = next((m for m in state.get(listing) or []
                        if short_name(m.get("name")) in names or (m.get(address) and m.get(address) in addresses)), None)
        if machine is None or machine.get(field) != running:
            return False
        machine["boots"] = machine.get("boots", 0) + 1
        message = f"Guest OS reboot of {machine.get('name')} (from inside the instance)"
        module._event(state, message, "info")  # noqa: SLF001
        if engine == "azure":
            state["activity_log"][0]["caller"] = "guest operating system"
        if engine == "gcp":
            state.setdefault("log_entries", []).insert(
                0, {"severity": "NOTICE", "instance": machine.get("name"), "message": message})
        module._save(session_id, entry)  # noqa: SLF001
        return True


def _hypervisor(sid: str, name: str, reboot: bool, floor: dict) -> bool:
    from apps.vmware_sim import engine as vmware

    if vmware.host_power(sid, name, reboot):
        return True
    if not any(short_name(s.get("hostname")) == name for s in floor.get("servers") or []):
        return False
    if reboot:
        hw_faults.note_boot(sid, name)
    else:
        hw_faults.set_power(sid, name, False)
    vmware.follow_floor(sid)
    return True
