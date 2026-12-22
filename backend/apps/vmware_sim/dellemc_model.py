"""Dell EMC PowerMax model for the Unisphere simulator: seed state and the facts derived from it.

SIMULATED, PowerMax/Unisphere-shaped behaviour from general knowledge of PowerMaxOS 10 / Unisphere 10 and
Solutions Enabler (not compared with a live array). The simulator keeps the objects an administrator works with
and DERIVES what a host actually experiences from them, so a lab cannot be "solved" by flipping a flag:

- Provisioning chain: a thin volume belongs to a storage group (SG); a masking view (MV) binds SG + initiator group
  (a host) + port group (PG). A host sees a LUN only if the chain is complete AND an initiator of that host is
  logged in to an online front-end port of the port group (login needs an active fabric zone between the
  initiator and that port) AND the volume is Ready.
- Capacity: the SRP (storage resource pool) has usable capacity; thin volumes allocate as data is written;
  snapshots and a baseline of other tenants consume it too. Creating volumes is limited by the SRP subscription
  limit; writes fail when the SRP is full.
- SnapVX: snapshots of a storage group with generations, optional links to a target SG, restore sessions.
- SRDF: replication groups with mode and a pair state machine; the link can fail.
- Not modelled: directors/cores, FAST tiering internals, metro/active-active, SRDF/Star, vVols, NVMe-oF, real
  multipathing, device WWN uniqueness rules, per-command RBAC beyond the three Unisphere roles used here.
"""

from __future__ import annotations

import time
from typing import Any

ARRAY_ID = "000297900123"
REMOTE_ARRAY_ID = "000297900456"
SRP = "SRP_1"
SLO_RESPONSE_MS = {"Diamond": 0.6, "Platinum": 1.0, "Gold": 2.0, "Silver": 4.0, "Bronze": 8.0, "Optimized": 3.0}
SLOS = list(SLO_RESPONSE_MS)
ARRAY_IOPS_BUDGET = 60000
ROLES = ("Monitor", "StorageAdmin", "SecurityAdmin", "Admin")


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def seed_state() -> dict[str, Any]:
    t = now()
    return {
        "session": {"logged_in": False, "user": "", "role": ""},
        "summary": {"version": "Unisphere for PowerMax 10.2", "array": ARRAY_ID},
        "arrays": [{"id": ARRAY_ID, "model": "PowerMax 2500", "health": "normal", "srp": SRP,
                    "usable_gb": 10240, "subscription_limit_pct": 200, "baseline_used_gb": 3000,
                    "baseline_subscribed_gb": 8000, "capacity_tb": 10, "used_tb": 3.5}],
        "storage_groups": [
            {"name": "SG_web_prod", "array": ARRAY_ID, "volumes": ["0001", "0002"], "slo": "Diamond", "compression": False,
             "host_io_limit": None, "parent": None},
            {"name": "SG_db_prod", "array": ARRAY_ID, "volumes": ["0003"], "slo": "Platinum", "compression": False,
             "host_io_limit": None, "parent": None},
        ],
        "volumes": [
            {"id": "0001", "size_gb": 100, "allocated_gb": 60, "storage_group": "SG_web_prod", "status": "Ready", "emulation": "FBA"},
            {"id": "0002", "size_gb": 200, "allocated_gb": 120, "storage_group": "SG_web_prod", "status": "Ready", "emulation": "FBA"},
            {"id": "0003", "size_gb": 500, "allocated_gb": 380, "storage_group": "SG_db_prod", "status": "Ready", "emulation": "FBA"},
            {"id": "0004", "size_gb": 250, "allocated_gb": 0, "storage_group": None, "status": "Ready", "emulation": "FBA"},
        ],
        "hosts": [
            {"name": "web01", "initiators": ["10:00:00:00:c9:aa:bb:01"], "host_type": "Linux"},
            {"name": "db01", "initiators": ["10:00:00:00:c9:aa:bb:02"], "host_type": "Linux"},
        ],
        "ports": [{"id": p, "director": p.split(":")[0], "status": "online", "speed": "32Gb/s"}
                  for p in ("FA-1D:4", "FA-2D:4", "FA-1D:5", "FA-2D:5")],
        "port_groups": [{"name": "PG_web", "ports": ["FA-1D:4", "FA-2D:4"]}, {"name": "PG_db", "ports": ["FA-1D:5", "FA-2D:5"]}],
        "zones": [
            {"name": "z_web01_1D4", "initiator": "10:00:00:00:c9:aa:bb:01", "port": "FA-1D:4", "active": True},
            {"name": "z_web01_2D4", "initiator": "10:00:00:00:c9:aa:bb:01", "port": "FA-2D:4", "active": True},
            {"name": "z_db01_1D5", "initiator": "10:00:00:00:c9:aa:bb:02", "port": "FA-1D:5", "active": True},
            {"name": "z_db01_2D5", "initiator": "10:00:00:00:c9:aa:bb:02", "port": "FA-2D:5", "active": True},
        ],
        "masking_views": [
            {"name": "MV_web01", "storage_group": "SG_web_prod", "host": "web01", "port_group": "PG_web"},
            {"name": "MV_db01", "storage_group": "SG_db_prod", "host": "db01", "port_group": "PG_db"},
        ],
        "snapshots": [
            {"name": "db_daily", "storage_group": "SG_db_prod", "generation": 0, "created": t, "allocated_gb": 12, "links": [], "restored": False},
            {"name": "db_daily", "storage_group": "SG_db_prod", "generation": 1, "created": t, "allocated_gb": 9, "links": [], "restored": False},
        ],
        "srdf": [{"name": "RDFG-10", "rdfg": 10, "remote_array": REMOTE_ARRAY_ID, "mode": "Asynchronous", "state": "Consistent",
                  "link": "online", "pairs": [{"local_volume": "0003", "remote_volume": "0A03", "invalids_gb": 0}],
                  "storage_group": "SG_db_prod"}],
        "remote": {"array": REMOTE_ARRAY_ID, "volumes": [{"id": "0A03", "size_gb": 500, "write_enabled": False, "storage_group": "SG_dr_db"}],
                   "hosts": [{"name": "dr01", "initiators": ["10:00:00:00:c9:dd:ee:01"]}],
                   "masking_views": [{"name": "MV_dr01", "storage_group": "SG_dr_db", "host": "dr01"}],
                   "storage_groups": [{"name": "SG_dr_db", "volumes": ["0A03"]}]},
        "workloads": {"SG_web_prod": 4000, "SG_db_prod": 9000},
        "users": [{"name": "admin", "role": "Admin", "locked": False}, {"name": "storage_ops", "role": "StorageAdmin", "locked": False},
                  {"name": "monitor", "role": "Monitor", "locked": False}],
        "auth_denials": [],
        "host_scans": {"web01": ["0001", "0002"], "db01": ["0003"]},
        "srdf_log": [],
        "activity_log": [],
        "events": [],
        "goal": {"title": "Dell EMC PowerMax", "objective": "Unisphere for PowerMax training array."},
        "broken": {},
        "clock_h": 0,
    }


# ── lookups ─────────────────────────────────────────────────────────────────

def find(items: list, key: str, value: Any) -> dict | None:
    return next((i for i in items if i.get(key) == value), None)


def array(state: dict) -> dict:
    return state["arrays"][0]


def volume(state: dict, vid: str) -> dict | None:
    return find(state["volumes"], "id", vid)


def sg(state: dict, name: str) -> dict | None:
    return find(state["storage_groups"], "name", name)


def host(state: dict, name: str) -> dict | None:
    return find(state["hosts"], "name", name)


def sg_volumes(state: dict, name: str) -> list[dict]:
    s = sg(state, name)
    if not s:
        return []
    ids = list(s["volumes"])
    for child in state["storage_groups"]:
        if child.get("parent") == name:
            ids += child["volumes"]
    return [v for v in state["volumes"] if v["id"] in ids]


# ── capacity ────────────────────────────────────────────────────────────────

def srp_stats(state: dict) -> dict:
    a = array(state)
    alloc = sum(float(v.get("allocated_gb", 0)) for v in state["volumes"])
    snap = sum(float(s.get("allocated_gb", 0)) for s in state["snapshots"])
    used = alloc + snap + float(a["baseline_used_gb"])
    subscribed = sum(float(v["size_gb"]) for v in state["volumes"]) + float(a["baseline_subscribed_gb"])
    usable = float(a["usable_gb"])
    return {"usable_gb": usable, "used_gb": round(used, 1), "free_gb": round(max(0.0, usable - used), 1),
            "used_pct": round(used / usable * 100, 1) if usable else 100.0,
            "subscribed_gb": round(subscribed, 1), "subscription_pct": round(subscribed / usable * 100, 1) if usable else 0.0,
            "subscription_limit_pct": a["subscription_limit_pct"], "snapshot_gb": round(snap, 1), "volume_allocated_gb": round(alloc, 1)}


def sync_array_totals(state: dict) -> None:
    """Keep the legacy capacity fields (read by other consoles) in step with the SRP model."""
    st = srp_stats(state)
    a = array(state)
    a["used_tb"] = round(st["used_gb"] / 1024, 3)
    a["capacity_tb"] = round(st["usable_gb"] / 1024, 3)
    for v in state["volumes"]:
        if v["storage_group"] is None and not any(v["id"] in s["volumes"] for s in state["storage_groups"]):
            continue
        v["storage_group"] = next((s["name"] for s in state["storage_groups"] if v["id"] in s["volumes"]), v["storage_group"])


# ── what a host experiences ─────────────────────────────────────────────────

def port_online(state: dict, port: str) -> bool:
    p = find(state["ports"], "id", port)
    return bool(p) and p["status"] == "online"


def initiator_logins(state: dict, wwn: str) -> list[str]:
    """Front-end ports this initiator is logged in to: needs an active zone to a port that is online."""
    return sorted({z["port"] for z in state["zones"] if z["initiator"] == wwn and z.get("active") and port_online(state, z["port"])})


def host_view(state: dict, host_name: str) -> dict:
    """The LUNs `host_name` sees and, per masking view, the first thing standing in the way."""
    h = host(state, host_name)
    out = {"host": host_name, "luns": [], "blockers": [], "paths": 0}
    if not h:
        return {**out, "blockers": [f"host {host_name} is not registered on the array"]}
    views = [m for m in state["masking_views"] if m["host"] == host_name]
    if not views:
        out["blockers"].append(f"{host_name} is not in any masking view")
    hlu = 0
    for mv in views:
        s = sg(state, mv["storage_group"])
        pg = find(state["port_groups"], "name", mv["port_group"])
        if not s:
            out["blockers"].append(f"{mv['name']}: storage group {mv['storage_group']} does not exist")
            continue
        if not pg or not pg["ports"]:
            out["blockers"].append(f"{mv['name']}: port group {mv['port_group']} has no ports")
            continue
        logged = {p for w in h["initiators"] for p in initiator_logins(state, w)} & set(pg["ports"])
        out["paths"] += len(logged)
        vols = sg_volumes(state, s["name"])
        if not vols:
            out["blockers"].append(f"{mv['name']}: storage group {s['name']} has no volumes")
        if not logged:
            reason = "no initiator of the host is logged in to an online port of " + pg["name"]
            if not any(z["initiator"] in h["initiators"] for z in state["zones"]):
                reason += " (no fabric zone exists for it)"
            elif all(not port_online(state, p) for p in pg["ports"]):
                reason += " (all its ports are offline)"
            out["blockers"].append(f"{mv['name']}: {reason}")
            continue
        for v in sorted(vols, key=lambda x: x["id"]):
            hlu += 1
            if v["status"] != "Ready":
                out["blockers"].append(f"{mv['name']}: volume {v['id']} is {v['status']}")
                continue
            out["luns"].append({"volume": v["id"], "size_gb": v["size_gb"], "hlu": hlu, "mask": mv["name"],
                                "write_enabled": volume_writable(state, v["id"]),
                                "discovered": v["id"] in (state.get("host_scans", {}).get(host_name) or [])})
    return out


def remote_host_view(state: dict, host_name: str) -> dict:
    """What a host at the DR site sees through its masking view on the remote array."""
    r = state["remote"]
    out = {"host": host_name, "luns": []}
    for mv in r["masking_views"]:
        if mv["host"] != host_name:
            continue
        rsg = find(r["storage_groups"], "name", mv["storage_group"]) or {"volumes": []}
        for rv in r["volumes"]:
            if rv["id"] in rsg["volumes"]:
                out["luns"].append({"volume": rv["id"], "size_gb": rv["size_gb"], "write_enabled": rv["write_enabled"]})
    return out


def volume_writable(state: dict, vid: str) -> bool:
    for g in state["srdf"]:
        if g["state"] == "Failed Over" and any(p["local_volume"] == vid for p in g["pairs"]):
            return False
    v = volume(state, vid)
    return bool(v) and v.get("status") != "Write Disabled"


def srdf_capacity_ok(state: dict) -> bool:
    return True



def performance(state: dict) -> dict:
    """Demand vs. delivered IOPS per storage group with host I/O limits applied; latency from SLO and array load."""
    demand = state.get("workloads", {})
    rows, total = {}, 0.0
    for s in state["storage_groups"]:
        want = float(demand.get(s["name"], 0))
        lim = s.get("host_io_limit")
        got = min(want, float(lim)) if lim else want
        rows[s["name"]] = {"demand_iops": want, "iops": got, "throttled": bool(lim) and want > float(lim), "slo": s["slo"]}
        total += got
    util = total / ARRAY_IOPS_BUDGET
    for s in state["storage_groups"]:
        base = SLO_RESPONSE_MS.get(s["slo"], 3.0)
        penalty = 1.0 if util <= 0.8 else 1.0 + (util - 0.8) * 12
        rows[s["name"]]["latency_ms"] = round(base * penalty, 2)
        rows[s["name"]]["meets_slo"] = rows[s["name"]]["latency_ms"] <= base * 1.2
    return {"array_iops": round(total), "utilization_pct": round(util * 100, 1), "budget": ARRAY_IOPS_BUDGET, "storage_groups": rows}


# ── alerts / dashboard ──────────────────────────────────────────────────────

def alerts(state: dict) -> list[dict]:
    out = []
    st = srp_stats(state)
    if st["used_pct"] >= 90:
        out.append({"severity": "error", "message": f"{SRP} is {st['used_pct']}% full — writes may fail"})
    elif st["used_pct"] >= 80:
        out.append({"severity": "warning", "message": f"{SRP} is {st['used_pct']}% full"})
    for p in state["ports"]:
        if p["status"] != "online":
            out.append({"severity": "warning", "message": f"Front-end port {p['id']} is {p['status']}"})
    for g in state["srdf"]:
        if g["link"] != "online":
            out.append({"severity": "error", "message": f"SRDF link for {g['name']} is {g['link']}"})
        elif g["state"] in ("Suspended", "Split", "Partitioned"):
            out.append({"severity": "warning", "message": f"SRDF group {g['name']} is {g['state']} — the remote copy is not being updated"})
    for h in state["hosts"]:
        seen = host_view(state, h["name"])
        if any(m["host"] == h["name"] for m in state["masking_views"]) and not seen["luns"]:
            out.append({"severity": "warning", "message": f"{h['name']} is in a masking view but sees no LUNs"})
    return out
