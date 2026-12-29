"""Commvault protects what the cloud consoles hold: instances, disks and volumes, buckets and databases.

A backup copies the object as the cloud console has it into the CommCell; a restore puts that copy back into the
console, replacing what is there now or bringing back what was deleted. Modelled simplification: the object's
definition (and for buckets its object list) is what is kept; disk contents are not copied.
"""
from __future__ import annotations

import copy

from apps.labs.provisioner.simulation import sim_store

# (engine, kind) -> where its list is in the console's state, and the field an object is known by.
OBJECTS = {
    ("aws", "instance"): (("instances",), "name"), ("aws", "disk"): (("volumes",), "id"),
    ("aws", "bucket"): (("s3Buckets",), "name"), ("aws", "database"): (("genericResources", "rds", "databases"), "name"),
    ("azure", "instance"): (("vms",), "name"), ("azure", "disk"): (("disks",), "name"),
    ("gcp", "instance"): (("instances",), "name"), ("gcp", "disk"): (("disks",), "name"),
    ("gcp", "bucket"): (("buckets",), "name"), ("gcp", "database"): (("cloud_sql_instances",), "name"),
    ("openstack", "instance"): (("instances",), "name"), ("openstack", "volume"): (("volumes",), "name"),
}
ACTIONS = ("cloud_list", "cloud_backup", "cloud_restore")


def _rows(state: dict, path: tuple) -> list:
    for part in path[:-1]:
        state = state.setdefault(part, {})
    return state.setdefault(path[-1], [])


def _console(session_id: str, engine: str) -> dict | None:
    entry = sim_store.load(str(session_id), engine)
    return entry if isinstance(entry, dict) and isinstance(entry.get("state"), dict) else None


def inventory(session_id: str) -> list[dict]:
    out = []
    for (engine, kind), (path, key) in OBJECTS.items():
        entry = _console(session_id, engine)
        if entry:
            out += [{"engine": engine, "kind": kind, "name": str(r[key])}
                    for r in _rows(entry["state"], path) if isinstance(r, dict) and r.get(key)]
    return out


def apply(state: dict, session_id: str, action: str, payload: dict, now: str) -> dict:
    """``state`` is the CommCell's. Returns the action's result."""
    points = state.setdefault("cloud_points", [])
    if action == "cloud_list":
        return {"ok": True, "objects": inventory(session_id), "points": [
            {k: p[k] for k in ("id", "engine", "kind", "name", "created")} for p in points]}
    if action == "cloud_backup":
        engine, kind, name = (str(payload.get(k) or "") for k in ("engine", "kind", "name"))
        spec, entry = OBJECTS.get((engine, kind)), _console(session_id, engine)
        if not spec or not entry:
            return {"ok": False, "error": f"No {engine or 'cloud'} {kind or 'object'} to protect: open that console first"}
        path, key = spec
        found = next((r for r in _rows(entry["state"], path) if str(r.get(key)) == name), None)
        if found is None or str(found.get("state") or "").lower() == "terminated":
            return {"ok": False, "error": f"Backup failed: {engine} has no {kind} called {name}"}
        point = {"id": f"crp-{len(points) + 1}", "engine": engine, "kind": kind, "name": name, "created": now,
                 "object": copy.deepcopy(found)}
        points.append(point)
        return {"ok": True, "message": f"Backed up {engine} {kind} {name}", "recovery_point": point["id"]}
    point = next((p for p in points if p["id"] == payload.get("recovery_point")), None)
    if not point:
        return {"ok": False, "error": "Recovery point not found"}
    path, key = OBJECTS[(point["engine"], point["kind"])]
    entry = _console(session_id, point["engine"])
    if not entry:
        return {"ok": False, "error": f"Restore failed: the {point['engine']} console is not open in this lab"}
    rows = _rows(entry["state"], path)
    restored = copy.deepcopy(point["object"])
    restored.pop("_transition", None)
    at = next((i for i, r in enumerate(rows) if str(r.get(key)) == point["name"]), None)
    if at is None:
        rows.append(restored)
    else:
        rows[at] = restored
    sim_store.save(str(session_id), point["engine"], entry)
    return {"ok": True, "message": f"Restored {point['engine']} {point['kind']} {point['name']} from {point['id']}"}
