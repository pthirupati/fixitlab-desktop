"""Network adapter and address changes, and restoring a machine's system disk from a snapshot, on the cloud consoles.

Each platform does it its own way: EC2 replaces the root volume of a running instance (which reboots it), Azure swaps
the OS disk of a stopped VM, Compute Engine replaces the boot disk of a stopped instance and Nova rebuilds a server
from an image of it. The terminal of the machine follows: see ``guest_platform``.
"""
from __future__ import annotations

import ipaddress
import uuid

# engine -> (list in the state, payload keys that name the machine, fields it is found by)
_MACHINES = {
    "aws": ("instances", ("instance_id",), ("id", "name")),
    "azure": ("vms", ("vm_name", "vm_id", "name"), ("name", "id")),
    "gcp": ("instances", ("instance_name", "name"), ("name", "id")),
    "openstack": ("instances", ("name", "instance_id"), ("name", "id")),
}
_STATE = {"aws": "state", "azure": "power_state", "gcp": "status", "openstack": "status"}
_UP = {"aws": "running", "azure": "running", "gcp": "running", "openstack": "active"}
_ADDRESS = {"aws": "privateIp", "azure": "private_ip", "gcp": "internal_ip", "openstack": "private_ip"}
ACTIONS = {
    "aws": ("replace_root_volume", "attach_network_interface", "detach_network_interface"),
    "azure": ("swap_os_disk", "attach_nic", "detach_nic", "set_private_ip"),
    "gcp": ("restore_boot_disk", "add_network_interface", "remove_network_interface"),
    "openstack": ("create_server_image", "rebuild_instance", "attach_interface", "detach_interface"),
}


def _error(message: str) -> dict:
    return {"ok": False, "error": message}


def _find(engine: str, state: dict, payload: dict) -> dict | None:
    rows, keys, fields = _MACHINES[engine]
    ref = next((str(payload[k]) for k in keys if payload.get(k)), "")
    return next((m for m in state.get(rows) or [] if ref and ref in (str(m.get(f)) for f in fields)), None)


def _used(engine: str, state: dict) -> set[str]:
    rows = state.get(_MACHINES[engine][0]) or []
    return {str(m.get(_ADDRESS[engine]) or "") for m in rows} | {
        str(n.get("ip")) for m in rows for n in m.get("extra_nics") or []}


def _free_address(engine: str, state: dict, machine: dict) -> str:
    base = str(machine.get(_ADDRESS[engine]) or "10.0.0.10").rsplit(".", 1)[0]
    used = _used(engine, state)
    return next(f"{base}.{n}" for n in range(200, 255) if f"{base}.{n}" not in used)


def _running(engine: str, machine: dict) -> bool:
    return str(machine.get(_STATE[engine]) or "").lower() == _UP[engine]


def _restore(machine: dict, snapshot: str) -> None:
    machine["reverts"] = (machine.get("reverts") or 0) + 1
    machine["reverted_to"] = snapshot


def handle(engine: str, state: dict, action: str, payload: dict) -> dict | None:
    """The result of a network or restore action on ``state`` (which the caller saves), or None for any other."""
    if action not in ACTIONS[engine]:
        return None
    if action == "detach_network_interface":  # named by the interface alone
        wanted = str(payload.get("interface_id") or "")
        machine = next((m for m in state.get("instances") or []
                        if any(n["name"] == wanted for n in m.get("extra_nics") or [])), None)
        if not machine:
            return _error(f"InvalidNetworkInterfaceID.NotFound: '{wanted}'")
    else:
        machine = _find(engine, state, payload)
    if not machine or str(machine.get(_STATE[engine]) or "").lower() == "terminated" and engine == "aws":
        return _error("The machine was not found")
    name = machine.get("name") or machine.get("id")
    nics = machine.setdefault("extra_nics", [])

    if action in ("attach_network_interface", "attach_nic", "add_network_interface", "attach_interface"):
        if engine in ("azure", "gcp") and _running(engine, machine):
            return _error(f"Stop {name} before adding a network interface")
        if len(nics) >= 3:
            return _error(f"{name} cannot take another network interface at this size")
        nic = f"eni-{uuid.uuid4().hex[:17]}" if engine == "aws" else f"nic{len(nics) + 1}"
        while any(n["name"] == nic for n in nics):
            nic = f"{nic}x"
        address = _free_address(engine, state, machine)
        nics.append({"name": nic, "ip": address})
        return {"ok": True, "message": f"Attached {nic} ({address}) to {name}", "interface_id": nic, "ip": address}

    if action in ("detach_network_interface", "detach_nic", "remove_network_interface", "detach_interface"):
        if engine in ("azure", "gcp") and _running(engine, machine):
            return _error(f"Stop {name} before removing a network interface")
        wanted = str(payload.get("interface_id") or payload.get("nic") or payload.get("port") or "")
        kept = [n for n in nics if n["name"] != wanted]
        if len(kept) == len(nics):
            return _error(f"{name} has no interface {wanted or 'by that name'} (the primary one cannot be removed)")
        machine["extra_nics"] = kept
        return {"ok": True, "message": f"Detached {wanted} from {name}"}

    if action == "set_private_ip":
        address = str(payload.get("ip") or "").strip()
        current = str(machine.get(_ADDRESS[engine]) or "")
        try:
            subnet = ipaddress.ip_network(f"{current}/24", strict=False)
            wanted = ipaddress.ip_address(address)
        except ValueError:
            return _error(f"'{address}' is not an IP address")
        if wanted not in subnet or int(address.rsplit(".", 1)[1]) in (0, 1, 2, 3, 255):
            return _error(f"PrivateIPAddressNotInSubnet: {address} is not a usable address of {subnet}")
        if address in _used(engine, state):
            return _error(f"PrivateIPAddressInUse: {address} is already allocated")
        machine[_ADDRESS[engine]] = address
        machine["boots"] = (machine.get("boots") or 0) + (1 if _running(engine, machine) else 0)
        return {"ok": True, "message": f"{name} now has the static private address {address}"}

    if action == "create_server_image":
        label = str(payload.get("image_name") or f"{name}-snapshot").strip()
        images = state.setdefault("images", [])
        if any(i.get("name") == label for i in images):
            return _error(f"An image named {label} already exists")
        image = {"id": str(uuid.uuid4()), "name": label, "status": "active", "visibility": "private",
                 "size_gb": 10, "min_disk": 10, "min_ram": 512, "members": [], "disk_format": "qcow2",
                 "owner": machine.get("project") or "admin", "source_instance": machine.get("id")}
        images.append(image)
        return {"ok": True, "message": f"Image {label} of {name} is active", "image": label}

    if action == "rebuild_instance":
        wanted = str(payload.get("image") or "")
        image = next((i for i in state.get("images") or [] if wanted in (i.get("id"), i.get("name"))), None)
        if not image or image.get("source_instance") != machine.get("id"):
            return _error(f"Rebuild needs an image taken of {name} (create one first)")
        _restore(machine, image["id"])
        machine["boots"] = (machine.get("boots") or 0) + (1 if _running(engine, machine) else 0)
        return {"ok": True, "message": f"Rebuilt {name} from {image['name']}"}

    # A system disk restored from one of its snapshots.
    disk = machine.get({"aws": "rootVolume", "azure": "os_disk", "gcp": "boot_disk"}[engine])
    field, key = {"aws": ("volumeId", "id"), "azure": ("source_disk", "id"), "gcp": ("source_disk", "name")}[engine]
    wanted = str(payload.get("snapshot_id") or payload.get("snapshot_name") or "")
    snapshot = next((s for s in state.get("snapshots") or []
                     if wanted in (str(s.get("id")), str(s.get("name")))), None)
    if not snapshot or not disk or snapshot.get(field) != disk:
        return _error(f"Choose a snapshot of the system disk of {name} ({disk})")
    if engine == "aws":
        if not _running(engine, machine):
            return _error("IncorrectState: root volume replacement needs a running instance")
        machine["boots"] = (machine.get("boots") or 0) + 1
    elif _running(engine, machine):
        return _error(f"Stop {name} before swapping its system disk")
    _restore(machine, snapshot[key])
    return {"ok": True, "message": f"The system disk of {name} now holds {snapshot.get('name') or snapshot[key]}"}
