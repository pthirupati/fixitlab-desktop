"""A reboot or shutdown typed in an ``ssh`` session to another machine is done to that machine on its own platform:
the ESXi host in vCenter and on the data center floor, the virtual machine in vCenter, the floor server at its BMC,
the cloud instance in its console. The platform's record then says the same as the shell.

The lab's own server is not handled here (``RHELShell`` already reports it), only a machine reached from it.
"""
from __future__ import annotations

import logging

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
    except Exception:  # noqa: BLE001 - the shell's own reboot still happens
        logger.warning("could not tell the platform of %s about its power", name, exc_info=True)
    return False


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
