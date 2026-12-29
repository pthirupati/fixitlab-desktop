"""Commvault protects what the cloud consoles hold: instances, disks and volumes, buckets, storage accounts and
databases, on demand or by the schedule and retention of a protection policy.

A backup copies the object as the cloud console has it into the CommCell; a restore puts that copy back into the
console, replacing what is there now or bringing back what was deleted. For an instance, a disk or a volume the data
in the machine is kept too: its terminal holds a copy from the time of the backup and restores it (the files of the
whole machine, or of the file systems on that disk).
"""
from __future__ import annotations

import copy
import time

from apps.labs.provisioner.simulation import company_env, server_identity, sim_store

# (engine, kind) -> where its list is in the console's state, and the field an object is known by.
OBJECTS = {
    ("aws", "instance"): (("instances",), "name"), ("aws", "disk"): (("volumes",), "id"),
    ("aws", "bucket"): (("s3Buckets",), "name"), ("aws", "database"): (("genericResources", "rds", "databases"), "name"),
    ("azure", "instance"): (("vms",), "name"), ("azure", "disk"): (("disks",), "name"),
    ("azure", "bucket"): (("storage_accounts",), "name"), ("azure", "database"): (("sql_servers",), "name"),
    ("gcp", "instance"): (("instances",), "name"), ("gcp", "disk"): (("disks",), "name"),
    ("gcp", "bucket"): (("buckets",), "name"), ("gcp", "database"): (("cloud_sql_instances",), "name"),
    ("openstack", "instance"): (("instances",), "name"), ("openstack", "volume"): (("volumes",), "name"),
}
# engine -> (the list of an instance's disks, the disk field naming its instance, the instance field it names)
DISKS = {"aws": ("volumes", "attachedTo", "id"), "azure": ("disks", "attached_to", "name"),
         "gcp": ("disks", "attached_to", "name"), "openstack": ("volumes", "attached_to", "id")}
POLICY_ACTIONS = ("cloud_policy_create", "cloud_policy_assign", "cloud_policy_unassign", "cloud_policy_delete",
                  "cloud_policy_run")
ACTIONS = ("cloud_list", "cloud_backup", "cloud_restore", *POLICY_ACTIONS)


def _now() -> float:
    return time.time()


def _rows(state: dict, path: tuple) -> list:
    for part in path[:-1]:
        state = state.setdefault(part, {})
    return state.setdefault(path[-1], [])


def _console(session_id: str, engine: str) -> dict | None:
    sim_store._load_engines()  # noqa: SLF001
    entry = sim_store.load(str(session_id), engine)
    return entry if isinstance(entry, dict) and isinstance(entry.get("state"), dict) else None


def _gone(row) -> bool:
    return row is None or str(row.get("state") or "").lower() == "terminated"


def inventory(session_id: str) -> list[dict]:
    out = []
    for (engine, kind), (path, key) in OBJECTS.items():
        entry = _console(session_id, engine)
        if entry:
            out += [{"engine": engine, "kind": kind, "name": str(r[key])}
                    for r in _rows(entry["state"], path) if isinstance(r, dict) and r.get(key) and not _gone(r)]
    return out


def _machine_of(engine: str, kind: str, state: dict, found: dict) -> dict | None:
    """The instance whose data this object is: itself, or the one a disk or volume is attached to."""
    if kind == "instance":
        return found
    if kind not in ("disk", "volume"):
        return None
    _, field, key = DISKS[engine]
    rows, _ = OBJECTS[(engine, "instance")]
    return next((i for i in _rows(state, rows) if found.get(field) and i.get(key) == found.get(field)), None)


def _guest_event(session_id: str, engine: str, machine: dict, op: str, copy_id: str, disk: str = "") -> None:
    address = next((machine[k] for k in ("privateIp", "private_ip", "internal_ip") if machine.get(k)), "")
    event = {"engine": engine, "name": str(machine.get("name") or machine.get("id")), "uid": "", "ip": str(address),
             "op": op, "snapshot": copy_id}
    company_env.add_machine_events(session_id, [{**event, **({"disk": disk} if disk else {})}])


def _backup(state: dict, session_id: str, engine: str, kind: str, name: str, now: str, policy: str = "") -> dict:
    spec, entry = OBJECTS.get((engine, kind)), _console(session_id, engine)
    if not spec or not entry:
        return {"ok": False, "error": f"No {engine or 'cloud'} {kind or 'object'} to protect: open that console first"}
    path, key = spec
    found = next((r for r in _rows(entry["state"], path) if str(r.get(key)) == name), None)
    if _gone(found):
        return {"ok": False, "error": f"Backup failed: {engine} has no {kind} called {name}"}
    state["cloud_seq"] = state.get("cloud_seq", 0) + 1
    point = {"id": f"crp-{state['cloud_seq']}", "engine": engine, "kind": kind, "name": name, "created": now,
             "policy": policy, "object": copy.deepcopy(found)}
    if kind == "instance" and engine in DISKS:
        rows, field, ref = DISKS[engine]
        point["disks"] = copy.deepcopy([d for d in entry["state"].get(rows) or [] if d.get(field) == found.get(ref)])
    machine = _machine_of(engine, kind, entry["state"], found)
    if machine:
        _guest_event(session_id, engine, machine, "snapshot", f"cv:{point['id']}")
    state.setdefault("cloud_points", []).append(point)
    return {"ok": True, "message": f"Backed up {engine} {kind} {name}", "recovery_point": point["id"]}


def _restore(state: dict, session_id: str, point: dict) -> dict:
    engine, kind = point["engine"], point["kind"]
    path, key = OBJECTS[(engine, kind)]
    entry = _console(session_id, engine)
    if not entry:
        return {"ok": False, "error": f"Restore failed: the {engine} console is not open in this lab"}
    rows = _rows(entry["state"], path)
    restored = copy.deepcopy(point["object"])
    restored.pop("_transition", None)
    at = next((i for i, r in enumerate(rows) if str(r.get(key)) == point["name"]), None)
    if kind == "instance":
        current = rows[at] if at is not None else restored
        restored["boots"] = (current.get("boots") or 0) + 1  # it is powered on again from the restored disks
    if at is None:
        rows.append(restored)
    else:
        rows[at] = restored
    if point.get("disks"):
        table = entry["state"].setdefault(DISKS[engine][0], [])
        for disk in point["disks"]:
            where = next((i for i, d in enumerate(table) if d.get("name") == disk.get("name")
                          and d.get("id") == disk.get("id")), None)
            if where is None:
                table.append(copy.deepcopy(disk))
            else:
                table[where] = copy.deepcopy(disk)
    machine = _machine_of(engine, kind, entry["state"], restored)
    if machine:  # before the console is saved: the boot that may follow starts from the restored data
        disk = "" if kind == "instance" else str(restored.get("name" if engine != "aws" else "id"))
        _guest_event(session_id, engine, machine, "revert", f"cv:{point['id']}", disk)
    sim_store.save(str(session_id), engine, entry)
    if kind == "instance" and engine in DISKS:  # terminals learn power from the server registry
        sync = getattr(server_identity, "sync_azure_vm" if engine == "azure" else f"sync_{engine}_instance")
        sync(str(session_id), restored)
    return {"ok": True, "message": f"Restored {engine} {kind} {point['name']} from {point['id']}"}


# ── policies ─────────────────────────────────────────────────────────────

def _policy_backup(state: dict, session_id: str, policy: dict, item: dict, now: str) -> bool:
    result = _backup(state, session_id, item["engine"], item["kind"], item["name"], now, policy["name"])
    item["last_run"] = _now()
    item["status"] = "completed" if result["ok"] else result["error"]
    held = [p for p in state.get("cloud_points", []) if p.get("policy") == policy["name"]
            and (p["engine"], p["kind"], p["name"]) == (item["engine"], item["kind"], item["name"])]
    for old in held[:-policy["retention"]]:  # past the retention: pruned
        state["cloud_points"].remove(old)
    return result["ok"]


def run_due(state: dict, session_id: str, now: str) -> bool:
    """Run the scheduled backups that are due. True when the CommCell changed."""
    ran = False
    for policy in state.get("cloud_policies") or []:
        for item in policy["items"]:
            if _now() - item.get("last_run", 0) >= policy["frequency_hours"] * 3600:
                _policy_backup(state, session_id, policy, item, now)
                ran = True
    return ran


def view(state: dict) -> None:
    """The copies themselves stay in the CommCell: the console is sent what they are of."""
    for point in state.get("cloud_points") or []:
        point.pop("object", None)
        point.pop("disks", None)


def _policy_action(state: dict, session_id: str, action: str, payload: dict, now: str) -> dict:
    policies = state.setdefault("cloud_policies", [])
    name = str(payload.get("policy") or payload.get("name") if action == "cloud_policy_create"
               else payload.get("policy") or "").strip()
    policy = next((p for p in policies if p["name"] == name), None)
    if action == "cloud_policy_create":
        label = str(payload.get("name") or "").strip()
        try:
            hours, keep = int(payload.get("frequency_hours", 24)), int(payload.get("retention", 7))
        except (TypeError, ValueError):
            return {"ok": False, "error": "Frequency and retention are whole numbers"}
        if not label or any(p["name"] == label for p in policies):
            return {"ok": False, "error": "A policy needs a name of its own"}
        if not 1 <= hours <= 720 or not 1 <= keep <= 30:
            return {"ok": False, "error": "Run every 1-720 hours and keep 1-30 recovery points"}
        policies.append({"name": label, "frequency_hours": hours, "retention": keep, "items": []})
        return {"ok": True, "message": f"Policy {label}: every {hours} h, keeping {keep} recovery points"}
    if not policy:
        return {"ok": False, "error": f"No protection policy called {name}"}
    if action == "cloud_policy_delete":
        policies.remove(policy)
        return {"ok": True, "message": f"Policy {name} deleted; its recovery points are kept"}
    if action == "cloud_policy_run":
        failed = [i["name"] for i in policy["items"] if not _policy_backup(state, session_id, policy, i, now)]
        if failed:
            return {"ok": False, "error": f"Backup failed for {', '.join(failed)}"}
        return {"ok": True, "message": f"Policy {name} ran: {len(policy['items'])} object(s) backed up"}
    item = {k: str(payload.get(k) or "") for k in ("engine", "kind", "name")}
    held = next((i for i in policy["items"] if all(i[k] == item[k] for k in item)), None)
    if action == "cloud_policy_unassign":
        if not held:
            return {"ok": False, "error": f"{item['name']} is not in policy {name}"}
        policy["items"].remove(held)
        return {"ok": True, "message": f"{item['name']} removed from {name}"}
    if held:
        return {"ok": False, "error": f"{item['name']} is already in policy {name}"}
    if not any(all(o[k] == item[k] for k in item) for o in inventory(session_id)):
        return {"ok": False, "error": f"No {item['engine']} {item['kind']} called {item['name']}"}
    policy["items"].append(item)
    _policy_backup(state, session_id, policy, item, now)  # the first backup of a new member is a full one, at once
    return {"ok": True, "message": f"{item['name']} added to {name} and backed up"}


def apply(state: dict, session_id: str, action: str, payload: dict, now: str) -> dict:
    """``state`` is the CommCell's. Returns the action's result."""
    points = state.setdefault("cloud_points", [])
    if action == "cloud_list":
        return {"ok": True, "objects": inventory(session_id), "policies": state.get("cloud_policies") or [],
                "points": [{k: p.get(k, "") for k in ("id", "engine", "kind", "name", "created", "policy")}
                           for p in points]}
    if action in POLICY_ACTIONS:
        return _policy_action(state, session_id, action, payload, now)
    if action == "cloud_backup":
        engine, kind, name = (str(payload.get(k) or "") for k in ("engine", "kind", "name"))
        return _backup(state, session_id, engine, kind, name, now)
    point = next((p for p in points if p["id"] == payload.get("recovery_point")), None)
    if not point:
        return {"ok": False, "error": "Recovery point not found"}
    return _restore(state, session_id, point)
