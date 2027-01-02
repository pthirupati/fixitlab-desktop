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
import json
import logging
import re
import time

from . import company_env
from .sim_graph import short_name

logger = logging.getLogger(__name__)
# the part of the service runtime that belongs to the package database, and so to the disk
_PACKAGE_RT = ("pkg_rc", "pkg_hist", "pkg_deps", "removed_bins", "old_kernels", "kernel_pending")



def capture(state) -> dict:
    """What a virtual machine snapshot holds of the guest, as JSON so it outlives the app."""
    from dataclasses import asdict

    from .sim_persistence import _service_to_dict, _user_to_dict

    return json.loads(json.dumps({
        "vfs": state.vfs, "groups": state.groups, "mounts": state.mounts, "network_ifs": state.network_ifs,
        "lx": state.__dict__.get("lx"),
        "packages": state.installed_packages, "binaries": state.installed_binaries,
        "rt": {k: v for k, v in (state.__dict__.get("rt") or {}).items() if k in _PACKAGE_RT},
        "users": {k: _user_to_dict(v) for k, v in state.users.items()},
        "services": {k: _service_to_dict(v) for k, v in state.services.items()},
        "block_devices": {k: asdict(v) for k, v in state.block_devices.items()},
        "lvm": {part: {k: asdict(v) for k, v in getattr(state.lvm, part).items()} for part in ("pvs", "vgs", "lvs")},
        "firewall": {"runtime": state.firewall.runtime, "permanent": state.firewall.permanent},
    }, default=lambda o: sorted(o) if isinstance(o, set) else str(o)))


def restore(state, kept: dict) -> None:
    from .lvm_state import LVMState, SimLV, SimPV, SimVG
    from .rhel_os import SimBlockDevice
    from .sim_persistence import _service_from_dict, _user_from_dict

    kept = copy.deepcopy(kept)
    state.vfs, state.groups, state.mounts, state.network_ifs = (
        kept["vfs"], kept["groups"], kept["mounts"], kept["network_ifs"])
    if kept.get("lx") is not None:
        state.__dict__["lx"] = kept["lx"]
    if kept.get("packages") is not None:  # a snapshot taken by an older version holds no package database
        state.installed_packages, state.installed_binaries = kept["packages"], kept["binaries"]
        runtime = state.__dict__.get("rt")
        if runtime is not None:
            for key in _PACKAGE_RT:
                runtime.pop(key, None)
            runtime.update(kept["rt"])
        elif kept["rt"]:
            state.__dict__["rt"] = kept["rt"]
    state.users = {k: _user_from_dict(v) for k, v in kept["users"].items()}
    state.services = {k: _service_from_dict(v) for k, v in kept["services"].items()}
    state.block_devices = {k: SimBlockDevice(**v) for k, v in kept["block_devices"].items()}
    lvm = LVMState()
    for part, cls in (("pvs", SimPV), ("vgs", SimVG), ("lvs", SimLV)):
        setattr(lvm, part, {k: cls(**v) for k, v in kept["lvm"][part].items()})
    state.lvm = lvm
    state.firewall.runtime, state.firewall.permanent = kept["firewall"]["runtime"], kept["firewall"]["permanent"]


def restore_disk(state, kept: dict, disk: str) -> None:
    """Put back what was on one data disk: the files of its file systems as they were when the copy was taken, mounted
    or not. The rest of the machine stays as it is."""
    dev = state.__dict__.get("_disk_devs", {}).get(disk)
    if not dev:  # the lab server's disks arrive by the console's own bridge: its one data device, if it is clear
        data = {re.sub(r"\d+$", "", str(m.get("device"))) for point, m in (kept.get("mounts") or {}).items()
                if str(m.get("device", "")).startswith("/dev/sd") and not str(m.get("device")).startswith("/dev/sda")}
        dev = data.pop() if len(data) == 1 else ""
    if not dev:
        return
    mounted = {m.get("device"): point for point, m in state.mounts.items()}
    then = ((kept.get("lx") or {}).get("blk")) or {}
    now = (state.__dict__.get("lx") or {}).get("blk") or {}
    for point, mount in (kept.get("mounts") or {}).items():
        device = str(mount.get("device", ""))
        if not device.startswith(dev):
            continue
        inside = point.rstrip("/") + "/"
        files = {p: copy.deepcopy(v) for p, v in kept["vfs"].items() if p.startswith(inside)}
        if mounted.get(device) == point:
            for path in [p for p in state.vfs if p.startswith(inside)]:
                del state.vfs[path]
            state.vfs.update(files)
        elif device in now:
            now[device]["files"] = {p[len(inside):]: v.get("content") or "" for p, v in files.items()
                                    if v.get("type") == "file"}
    for device, entry in then.items():
        if device.startswith(dev) and device not in mounted and device in now and not any(
                m.get("device") == device for m in (kept.get("mounts") or {}).values()):
            now[device].update(copy.deepcopy(entry))


# What the terminal remembers about its platform, kept with the rest of the machine.
_KEPT = ("_guest_seq", "_guest_synced", "_disk_devs", "_vm_snapshots", "_machine_removed", "_host_powered_off",
         "_first_boot_time", "_nic_devs", "_boot_source")


def to_dict(state) -> dict:
    out = {name: state.__dict__[name] for name in _KEPT if name in state.__dict__}
    out["_machine_uids"] = [list(x) for x in state.__dict__.get("_machine_uids", ())]
    return out


def from_dict(state, data: dict) -> None:
    for name in _KEPT:
        if name in data:
            state.__dict__[name] = data[name]
    state.__dict__["_machine_uids"] = {tuple(x) for x in data.get("_machine_uids") or []}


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
    if home is not None and connected and any(e["op"] in ("off", "boot", "revert", "link_down") for e in mine):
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
        # One restart of an ESXi host is reported by two platforms (a vCenter host and a floor server): the second
        # report is not another boot.
        source = event.get("engine")
        echo = state.__dict__.get("_boot_source", source) != source and at - state.boot_time < 5
        if state.boot_time < at and not echo:  # not already booted by the console's own boot sequence
            new_boot(shell, at)
            state.__dict__["_boot_source"] = source
    elif op == "hardware":
        state.set_hardware(cpu=event["cpu"], mem_mb=event["mem_mb"])
    elif op == "ip":
        _set_address(state, event["new_ip"])
    elif op in ("link_down", "link_up"):
        if "eth0" in state.network_ifs:
            state.network_ifs["eth0"]["up"] = op == "link_up"
    elif op == "nic_add":
        nics = state.__dict__.setdefault("_nic_devs", {})
        if event["nic"] not in nics:
            nics[event["nic"]] = next(f"eth{i}" for i in range(1, 32) if f"eth{i}" not in state.network_ifs)
        _set_address(state, event["nic_ip"], nics[event["nic"]])
    elif op == "nic_remove":
        device = state.__dict__.get("_nic_devs", {}).pop(event["nic"], None)
        state.network_ifs.pop(device, None)
        for kept_addresses in _boot_addresses(state):
            kept_addresses.pop(device, None)
    elif op == "disk_add":
        _add_disk(state, event["disk"], int(event["size_gb"] or 10), rescan=event["engine"] == "vmware")
    elif op == "disk_remove":
        dev = state.__dict__.get("_disk_devs", {}).pop(event["disk"], None)
        if dev:
            state._drop_disk(dev)
    elif op == "snapshot":
        state.__dict__.setdefault("_vm_snapshots", {})[event["snapshot"]] = capture(state)
    elif op == "revert":
        kept = state.__dict__.get("_vm_snapshots", {}).get(event["snapshot"])
        if kept and event.get("disk"):
            restore_disk(state, kept, event["disk"])
        elif kept:
            adapters = state.network_ifs
            restore(state, kept)
            if event["engine"] != "vmware":  # a cloud restores the system disk; the adapters stay as they are now
                state.network_ifs = adapters
                for device, data in adapters.items():
                    for addresses in _boot_addresses(state):
                        if data.get("addrs"):
                            addresses[device] = list(data["addrs"])


def _boot_addresses(state) -> list[dict]:
    """Where the guest's network tooling keeps addresses: now, and what a boot brings back. Empty where the guest has
    no such record yet, and ``network_ifs`` alone says what it has."""
    lx = state.__dict__.get("lx") or {}
    records = ((lx.get("net") or {}).get("addrs"), ((lx.get("boot") or {}).get("base_net") or {}).get("addrs"))
    return [r for r in records if r]


def _set_address(state, ip: str, iface: str = "eth0") -> None:
    state.set_host_ip(ip, iface=iface)
    for addresses in _boot_addresses(state):
        addresses[iface] = list(state.network_ifs[iface]["addrs"])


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
