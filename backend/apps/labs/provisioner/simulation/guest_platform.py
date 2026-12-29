"""The guest of a platform machine does what the platform did to the machine.

Before each typed line the terminal applies the machine events (``company_env.machine_events``) of the machine it is
on that it has not applied yet: powered off, a new boot (``lw_boot.reboot``, the same code the in-guest ``reboot``
runs, dated at the platform's action), new CPU and RAM, a new address, a snapshot taken or reverted. Events are kept
in order, so a stop and a start made before the next command is still a new boot.

Which machine a shell is on: the one with its host name. The lab's own server is also the session's primary server
and the VM a cross-technology lab names, so a change to another machine never touches it.
"""
from __future__ import annotations

import copy
import logging
import time

from . import company_env
from .sim_graph import short_name

logger = logging.getLogger(__name__)

# What a virtual machine snapshot holds of the guest.
_DISK_STATE = ("vfs", "users", "groups", "services", "mounts", "block_devices", "lvm", "firewall", "network_ifs")


def _identity(shell) -> tuple[set, set]:
    """(names, addresses) the machine of this shell answers to on its platforms."""
    state = shell.state
    names, addresses = {short_name(state.hostname)}, set()
    if state.__dict__.get("_peer_of") is not None:
        return names, addresses
    from .server_identity import get_primary

    primary = get_primary(state.session_id)
    if primary:
        names.add(short_name(primary.get("hostname") or ""))
        addresses.add(primary.get("primary_ip") or "")
    from .vmware_bridge import cross_tech_config

    cross = cross_tech_config(state.__dict__.get("scenario_slug"))
    if cross:
        names.add(short_name(cross.get("vmware_vm") or ""))
    return names - {""}, addresses - {""}


def _mine(state, event: dict, names: set, addresses: set) -> bool:
    known = state.__dict__.setdefault("_machine_uids", set())
    key = (event["engine"], event["uid"])
    if event["uid"] and key in known:  # still the same machine after a rename
        return True
    if short_name(event["name"]) in names or (event.get("ip") and event["ip"] in addresses):
        if event["uid"]:
            known.add(key)
        return True
    return False


def follow(shell) -> str | None:
    """Apply what the platforms did since the last line. Returns text when that ended the SSH connection the shell was
    in, so the typed line must not run."""
    state = shell.state
    sid = getattr(state, "session_id", None)
    state.__dict__.setdefault("_first_boot_time", state.boot_time)
    if not sid:
        return None
    seen = state.__dict__.get("_guest_seq", 0)
    connected = state.__dict__.get("_guest_synced", False)  # not the first line of this shell
    state._guest_synced = True
    events = company_env.machine_events(sid, after=seen)
    if not events:
        return None
    state._guest_seq = events[-1]["seq"]
    names, addresses = _identity(shell)
    mine = [e for e in events if _mine(state, e, names, addresses)]
    home = state.__dict__.get("_peer_of")
    if home is not None and connected and any(e["op"] in ("off", "boot", "revert") for e in mine):
        shell.state = home
        return (f"client_loop: send disconnect: Broken pipe\r\nConnection to {state.hostname} closed by remote host.")
    for event in mine:
        try:
            _apply(shell, event)
        except Exception:  # a platform change must never break the terminal
            logger.warning("could not apply %s to the guest", event.get("op"), exc_info=True)
    return None


def _apply(shell, event: dict) -> None:
    state, op, at = shell.state, event["op"], event["at"]
    if op == "off":
        state._host_powered_off = True
        if event.get("removed"):
            state._machine_removed = True
    elif op == "resume":
        state._host_powered_off = False
        _reconnect(state)
    elif op == "boot":
        state._machine_removed = False
        state._host_powered_off = False
        _reconnect(state)
        if state.boot_time < at:  # not already booted by the console's own boot sequence
            new_boot(shell, at)
    elif op == "hardware":
        state.set_hardware(cpu=event["cpu"], mem_mb=event["mem_mb"])
    elif op == "ip":
        state.set_host_ip(event["new_ip"])
    elif op == "disk_add":
        _add_disk(state, event["disk"], int(event["size_gb"] or 10), rescan=event["engine"] == "vmware")
    elif op == "disk_remove":
        dev = state.__dict__.get("_disk_devs", {}).pop(event["disk"], None)
        if dev:
            state._drop_disk(dev)
    elif op == "snapshot":
        state.__dict__.setdefault("_vm_snapshots", {})[event["snapshot"]] = {
            name: copy.deepcopy(getattr(state, name)) for name in _DISK_STATE if hasattr(state, name)}
    elif op == "revert":
        kept = state.__dict__.get("_vm_snapshots", {}).get(event["snapshot"])
        for name, value in (kept or {}).items():
            setattr(state, name, copy.deepcopy(value))


def _add_disk(state, name: str, size_gb: int, rescan: bool = False) -> None:
    """A data disk attached in a console arrives bare, on the next free device. A vSphere hot add is there only after
    the guest rescans its SCSI bus (or reboots); a cloud attach shows at once."""
    from .rhel_os import SimBlockDevice

    devices = state.__dict__.setdefault("_disk_devs", {})
    if name in devices:
        return
    dev = next((f"/dev/sd{c}" for c in "cdefghijklmnop" if f"/dev/sd{c}" not in state.block_devices
                and f"/dev/sd{c}" not in state.hidden_block_devices), None)
    if dev:
        devices[name] = dev
        if rescan:
            state.hidden_block_devices[dev] = SimBlockDevice(dev, f"{size_gb}G", "disk", present=False)
        else:
            state.block_devices[dev] = SimBlockDevice(dev, f"{size_gb}G", "disk", present=True)
            state._register_world_disk(dev, size_gb)


def _reconnect(state) -> None:
    from .vmware_bridge import get_terminal_link_state, set_terminal_link_state

    if get_terminal_link_state(state.session_id) != "connected":
        set_terminal_link_state(state.session_id, "connected")


def new_boot(shell, at: float) -> None:
    from . import lw_boot

    state = shell.state
    state.server_hung = False
    state.reveal_hidden_disks(after_reboot=True)
    state.reveal_bridge_nic()
    lw_boot.reboot(shell, at=at)


def refresh_uptime(state) -> None:
    up = max(0.0, time.time() - state.boot_time)
    state._write_file("/proc/uptime", f"{up:.2f} {up * 0.97:.2f}\n")
