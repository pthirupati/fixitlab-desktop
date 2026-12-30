"""Delete actions for the Azure portal and GCP console sandboxes.

One action, `delete_resource` {kind, name, parent?}. Refusals mirror the real cloud (a resource in use cannot be deleted).
Graded labs refuse it: their graders read this state, and removing a resource must not become a way to pass.
"""
from __future__ import annotations

GRADED_REFUSAL = "Deleting this resource is locked in a graded lab."


def _no(error: str) -> dict:
    return {"ok": False, "error": error}


def _find(rows: list | None, name: str) -> dict | None:
    return next((r for r in rows or [] if r.get("name") == name), None)


def _drop(state: dict, key: str, row: dict) -> None:
    state[key] = [r for r in state.get(key) or [] if r is not row]


_AZURE = {"resource_group": "resource_groups", "vnet": "vnets", "nsg": "nsgs", "storage_account": "storage_accounts",
          "public_ip": "public_ips", "load_balancer": "load_balancers", "key_vault": "key_vaults", "snapshot": "snapshots",
          "disk": "disks"}


def azure_lock(state: dict, resource_group: str, name: str = "") -> dict | None:
    """The lock covering a resource group, or one resource in it (a group lock is inherited). Both levels stop a
    delete."""
    return next((l for l in state.get("locks") or [] if l.get("resource_group") == resource_group
                 and l.get("resource") in ("", name)), None)


# Portal actions that only read (or are about the lock itself): a ReadOnly lock lets them through.
_READS = ("login", "logout", "create_lock", "delete_lock", "cloud_shell", "az_cli", "test_connectivity",
          "storage_probe", "kv_probe", "refresh")
# Payload fields that name the resource a write lands on.
_TARGETS = ("vm_name", "vm", "disk_name", "account", "vault", "nsg_name", "nsg", "vnet_name", "vnet", "name")


def readonly_block(state: dict, action: str, payload: dict) -> dict | None:
    """The refusal when `action` would write to something a ReadOnly lock covers, or None."""
    locks = [l for l in state.get("locks") or [] if l.get("level") == "ReadOnly"]
    if not locks or action in _READS:
        return None
    named = {str(payload.get(k)) for k in _TARGETS if payload.get(k)}
    touched = [(str(payload.get("resource_group") or ""), "")]
    for rows in state.values():
        if isinstance(rows, list):
            touched += [(r.get("resource_group"), r.get("name")) for r in rows
                        if isinstance(r, dict) and r.get("resource_group") and r.get("name") in named]
    for lock in locks:
        if any(group == lock.get("resource_group") and (not lock.get("resource") or name == lock["resource"])
               for group, name in touched):
            scope = lock.get("resource") or f"resourceGroups/{lock.get('resource_group')}"
            return _no(f"ScopeLocked: The scope '{scope}' cannot perform write operation because following scope(s) "
                       f"are locked by the ReadOnly lock '{lock['name']}'. Please remove the lock and try again.")
    return None


def locked_error(lock: dict, what: str) -> dict:
    scope = lock.get("resource") or f"resource group {lock.get('resource_group')}"
    return _no(f"ScopeLocked: cannot delete {what} because the {lock.get('level') or 'CanNotDelete'} lock '{lock['name']}' is set on {scope}. "
               f"Remove it first: az lock delete --name {lock['name']} --resource-group {lock.get('resource_group')}")


def azure_locks(state: dict, action: str, payload: dict) -> dict:
    """`az lock create` / `az lock delete`."""
    name, group = str(payload.get("name") or ""), str(payload.get("resource_group") or "")
    locks = state.setdefault("locks", [])
    if not name or not group:
        return _no("the following arguments are required: --name/-n, --resource-group/-g")
    same = next((l for l in locks if l.get("name") == name and l.get("resource_group") == group), None)
    if action == "delete_lock":
        if not same:
            return _no(f"LockNotFound: no lock '{name}' in resource group '{group}'")
        locks.remove(same)
        return {"ok": True, "message": f"Lock '{name}' deleted"}
    level = payload.get("lock_type")
    if level not in ("CanNotDelete", "ReadOnly"):
        return _no("--lock-type/-t is required: CanNotDelete or ReadOnly")
    if not _find(state.get("resource_groups"), group):
        return _no(f"ResourceGroupNotFound: Resource group '{group}' could not be found.")
    if same:
        return _no(f"A lock named '{name}' already exists on this scope")
    locks.append({"name": name, "level": level, "resource_group": group, "resource": str(payload.get("resource") or "")})
    return {"ok": True, "message": f"Lock '{name}' created"}


def azure(state: dict, payload: dict) -> dict:
    if state.get("graded"):
        return _no(GRADED_REFUSAL)
    kind, name = str(payload.get("kind") or ""), str(payload.get("name") or "")
    vms = state.get("vms") or []
    if kind == "subnet":
        vnet = _find(state.get("vnets"), str(payload.get("parent") or ""))
        subnet = _find((vnet or {}).get("subnets"), name)
        if not subnet:
            return _no("Subnet not found")
        lock = azure_lock(state, vnet.get("resource_group") or "", vnet["name"])
        if lock:
            return locked_error(lock, f"subnet '{name}'")
        if any(v.get("vnet") == vnet["name"] and v.get("subnet") == name for v in vms):
            return _no(f"InUseSubnetCannotBeDeleted: subnet '{name}' is in use by a virtual machine")
        _drop(vnet, "subnets", subnet)
        return {"ok": True, "message": f"Subnet '{name}' deleted"}
    key = _AZURE.get(kind)
    row = _find(state.get(key), name) if key else None
    if not row:
        return _no("Resource not found")
    lock = (next((l for l in state.get("locks") or [] if l.get("resource_group") == name), None) if kind == "resource_group"
            else azure_lock(state, row.get("resource_group") or "", name))
    if lock:
        return locked_error(lock, f"{kind.replace('_', ' ')} '{name}'")
    if kind == "disk" and row.get("lock"):
        return _no(f"ScopeLocked: disk '{name}' has a {row['lock']} lock")
    if kind == "resource_group":
        held = next((d for d in state.get("disks") or [] if d.get("resource_group") == name and d.get("lock")), None)
        if held:
            return _no(f"ScopeLocked: resource group '{name}' holds disk '{held['name']}', which has a {held['lock']} lock")
        if len(state.get(key) or []) == 1:
            return _no("The lab subscription needs at least one resource group")
        for coll, rows in list(state.items()):
            if isinstance(rows, list):
                state[coll] = [r for r in rows if not (isinstance(r, dict) and r.get("resource_group") == name)]
    elif kind == "disk" and (row.get("attached_to") or row.get("state") == "Attached"):
        return _no(f"OperationNotAllowed: disk '{name}' is attached to {row.get('attached_to')}: detach it before deleting it")
    elif kind == "vnet" and any(v.get("vnet") == name for v in vms):
        return _no(f"InUseSubnetCannotBeDeleted: virtual network '{name}' is in use by a virtual machine")
    elif kind == "nsg":
        subnets = [s for v in state.get("vnets") or [] for s in v.get("subnets") or []]
        if any(v.get("nsg") == name for v in vms) or any(s.get("nsg") == name for s in subnets):
            return _no(f"InUseNetworkSecurityGroupCannotBeDeleted: '{name}' is associated with a subnet or VM")
    elif kind == "public_ip":
        owner = row.get("attached_to")
        if owner and (_find(vms, owner) or _find(state.get("load_balancers"), owner)):
            return _no(f"PublicIPAddressCannotBeDeleted: '{name}' is associated with '{owner}'")
    elif kind == "load_balancer":
        for pip in state.get("public_ips") or []:
            if pip.get("attached_to") == name:
                pip["attached_to"] = None
    _drop(state, key, row)
    return {"ok": True, "message": f"{kind.replace('_', ' ').capitalize()} '{name}' deleted"}


_GCP = {"disk": "disks", "snapshot": "snapshots", "network": "networks", "image": "images",
        "instance_template": "instance_templates", "mig": "migs", "forwarding_rule": "forwarding_rules"}


def gcp(state: dict, payload: dict) -> dict:
    if state.get("graded"):
        return _no(GRADED_REFUSAL)
    kind, name = str(payload.get("kind") or ""), str(payload.get("name") or "")
    instances = state.get("instances") or []
    if kind == "subnet":
        net = _find(state.get("networks"), str(payload.get("parent") or ""))
        subnet = _find((net or {}).get("subnets"), name)
        if not subnet:
            return _no("Subnet not found")
        if any(i.get("network") == net["name"] and i.get("subnet") == name for i in instances):
            return _no(f"The subnetwork resource '{name}' is already being used by an instance")
        _drop(net, "subnets", subnet)
        return {"ok": True, "message": f"Subnet '{name}' deleted"}
    key = _GCP.get(kind)
    row = _find(state.get(key), name) if key else None
    if not row:
        return _no("Resource not found")
    if kind == "disk" and row.get("attached_to"):
        return _no(f"The disk resource '{name}' is already being used by '{row['attached_to']}'")
    if kind == "network" and (any(i.get("network") == name for i in instances)
                              or any(f.get("network") == name for f in state.get("firewall_rules") or [])):
        return _no(f"The network resource '{name}' is already being used by an instance or firewall rule")
    if kind == "instance_template" and any(m.get("instance_template") == name for m in state.get("migs") or []):
        return _no(f"The instance_template resource '{name}' is already being used by a managed instance group")
    _drop(state, key, row)
    return {"ok": True, "message": f"{kind.replace('_', ' ').capitalize()} '{name}' deleted"}
