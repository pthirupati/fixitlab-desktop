"""Storage-efficiency, aggregate/HA and replication model for the NetApp simulator.

All SIMULATED state with ONTAP-shaped behaviour from general knowledge of ONTAP 9.x (nothing was
compared against a live cluster; where this simplifies real ONTAP the line says so):
- Aggregates are built from spare disks (RAID-DP: 2 parity disks, RAID-TEC: 3 — real ONTAP applies
  parity per RAID group; this model applies it once per aggregate). Right-sized disk capacity is a
  fixed 625 GB so the seeded 10-disk RAID-DP aggregate is the 5000 GB the rest of the lab uses.
- Space guarantee: a `volume`-guaranteed (thick) volume reserves its full size in the aggregate at
  creation; a `none` (thin) volume reserves nothing and consumes aggregate space only as it is
  written, so a thin volume can fail with ENOSPC while the volume itself shows free space.
- Autosize grows a volume by 5% of its size (min 1 GB) when it passes 85% used, up to `max_gb`
  and only if the aggregate has room. Shrink is not modelled.
- Quotas are enforced only while quotas are `on` for the volume (real ONTAP: `volume quota on`).
- Snapshot policies create snapshots as simulated time advances (`advance_time`); retention is
  per schedule. There is no real clock: nothing changes until the learner advances time.
- SnapMirror: create -> uninitialized -> initialize -> snapmirrored; needs an SVM peer, a DP
  destination volume at least as large as the source's used data. Transfers are instant.
- HA: each node has a partner. A down node's aggregates are unavailable until the partner takes
  over; giveback needs the node booted. LIFs follow takeover (to the partner's e0a) and revert.
"""

from __future__ import annotations

import math
import time
from typing import Any

DISK_GB = 625
SIM_HOURS_KEY = "sim_hours"
SCHEDULE_HOURS = {"hourly": 1, "daily": 24, "weekly": 168}
AUTOSIZE_THRESHOLD = 0.85
PARTNER = {"node-01": "node-02", "node-02": "node-01"}
RAID_PARITY = {"raid_dp": 2, "raid_tec": 3, "raid4": 1}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def refresh_uptime(state: dict, nd: dict) -> None:
    """Uptime is derived from the node's boot time on the simulated clock (a down node has none)."""
    if nd.get("state") == "down":
        nd["uptime"] = "-"
        return
    hours = max(0, int(state.get(SIM_HOURS_KEY, 0)) - int(nd.get("boot_at_h", 0)))
    nd["uptime"] = f"{hours // 24}d {hours % 24}h" if hours >= 24 else f"{hours}h"


def _booted(state: dict, nd: dict) -> None:
    """A boot starts a new epoch: uptime restarts and volatile state (flash cache warmth) is lost; configuration persists."""
    nd["boot_epoch"] = int(nd.get("boot_epoch", 1)) + 1
    nd["boot_at_h"] = int(state.get(SIM_HOURS_KEY, 0))
    nd["cache_hit_pct"] = 12
    ems(state, "kern.boot", f"{nd['name']} booted (boot epoch {nd['boot_epoch']})", "notice", nd["name"])


def _err(message: str) -> dict:
    return {"ok": False, "error": message}


# ── seeding / migration of older session state ───────────────────────────────

def ensure_storage(state: dict) -> None:
    state.setdefault(SIM_HOURS_KEY, 0)
    state.setdefault("snapshot_policies", [
        {"name": "default", "schedules": [{"name": "hourly", "count": 6}, {"name": "daily", "count": 2},
                                          {"name": "weekly", "count": 2}]},
        {"name": "none", "schedules": []},
    ])
    state.setdefault("quotas", [])
    state.setdefault("svm_peers", [{"svm": "svm-prod", "peer": "svm-dr", "applications": ["snapmirror"],
                                    "state": "peered"}])
    state.setdefault("ems", [])
    state.setdefault("write_tests", [])
    for node in state.get("nodes", []):
        node.setdefault("ha_partner", PARTNER.get(node["name"], ""))
        node.setdefault("taken_over_by", None)
        node.setdefault("boot_epoch", 1)
        node.setdefault("boot_at_h", state[SIM_HOURS_KEY] - 42 * 24)
        node.setdefault("cache_hit_pct", 91)
        refresh_uptime(state, node)
    owner = {"aggr1": "node-01", "aggr2": "node-02"}
    for aggr in state.get("aggregates", []):
        aggr.setdefault("node", owner.get(aggr["name"], "node-01"))
        aggr.setdefault("raid", "raid_dp")
    for vol in state.get("volumes", []):
        vol.setdefault("guarantee", "volume")
        vol.setdefault("autosize", {"mode": "off", "max_gb": None})
        vol.setdefault("snapshot_reserve_pct", 5)
        vol.setdefault("snapshot_policy", "default")
        vol.setdefault("efficiency", {"dedupe": True, "compression": True})
        vol.setdefault("quota", "off")
        vol.setdefault("junction_path", f"/{vol['name']}")
    for qt in state.get("qtrees", []):
        qt.setdefault("used_gb", 0)
    for lif in state.get("network_interfaces", []):
        node = "node-02" if lif.get("svm") == "svm-dr" else "node-01"
        lif.setdefault("home_node", node)
        lif.setdefault("current_node", lif["home_node"])
        lif.setdefault("current_port", lif.get("home_port", "e0a"))
    for sm in state.get("snapmirrors", []):
        sm.setdefault("policy", "MirrorAllSnapshots")
        sm.setdefault("schedule", "hourly")


# ── availability helpers (used by the engine's mount/performance/dashboard code) ─

def node(state: dict, name: str) -> dict:
    return next((n for n in state.get("nodes", []) if n["name"] == name), {})


def aggr_hosted_by(state: dict, aggr: dict) -> str | None:
    """Node currently serving the aggregate, or None when nobody does."""
    owner = node(state, aggr.get("node", ""))
    if owner.get("state", "up") == "up":
        return owner["name"]
    taker = owner.get("taken_over_by")
    if taker and node(state, taker).get("state") == "up":
        return taker
    return None


def volume_unavailable_reason(state: dict, vol: dict) -> str | None:
    aggr = next((a for a in state.get("aggregates", []) if a["name"] == vol.get("aggregate")), None)
    if aggr is None:
        return f"aggregate {vol.get('aggregate')} does not exist"
    if aggr.get("state", "online") != "online":
        return f"aggregate {aggr['name']} is {aggr.get('state')}"
    if aggr_hosted_by(state, aggr) is None:
        return (f"aggregate {aggr['name']} is not being served — its owner {aggr.get('node')} is "
                f"{node(state, aggr.get('node', '')).get('state', 'down')} and no takeover has happened")
    return None


def lif_usable(state: dict, lif: dict) -> tuple[bool, str]:
    if lif.get("status") != "up":
        return False, f"LIF {lif['name']} is administratively down"
    n = node(state, lif.get("current_node", ""))
    if n.get("state", "up") != "up":
        return False, f"LIF {lif['name']} is on {n.get('name')} which is {n.get('state')}"
    port = next((p for p in state.get("ports", []) if p["node"] == lif.get("current_node")
                 and p["name"] == lif.get("current_port")), None)
    if port is None or port.get("link") != "up":
        return False, f"port {lif.get('current_node')}:{lif.get('current_port')} has no link"
    return True, ""


def ems(state: dict, name: str, message: str, severity: str = "warning", node_name: str = "node-01") -> None:
    state.setdefault("ems", []).insert(0, {"time": _now(), "node": node_name, "severity": severity,
                                           "name": name, "message": message})
    state["ems"] = state["ems"][:200]


# ── space accounting ─────────────────────────────────────────────────────────

def _aggr(state: dict, name: str) -> dict | None:
    return next((a for a in state.get("aggregates", []) if a["name"] == name), None)


def _vol(state: dict, name: str) -> dict | None:
    return next((v for v in state.get("volumes", []) if v["name"] == name), None)


def _aggr_free(aggr: dict) -> int:
    return max(0, int(aggr.get("size_gb", 0)) - int(aggr.get("used_gb", 0)))


def _num(v: Any) -> float:
    return float(v or 0)


def _tidy(x: float) -> int | float:
    return int(x) if abs(x - round(x)) < 1e-9 else round(x, 2)


def simulate_write(state: dict, p: dict) -> dict:
    name, qtree, gb = p.get("volume") or "", p.get("qtree") or "", _num(p.get("gb"))
    user = (p.get("user") or "").strip()
    vol = _vol(state, name)
    record = {"volume": name, "qtree": qtree, "gb": gb, "user": user, "time": _now()}

    def fail(msg: str, ems_name: str = "") -> dict:
        record.update(ok=False, message=msg)
        state["write_tests"].insert(0, record)
        state["write_tests"] = state["write_tests"][:30]
        if ems_name:
            ems(state, ems_name, msg)
        return {"ok": False, "error": msg}

    if not vol:
        return _err(f"Volume {name or '(none)'} not found")
    if gb <= 0:
        return _err("gb must be greater than 0")
    why = volume_unavailable_reason(state, vol)
    if vol.get("state") != "online":
        return fail(f"write: volume {name} is offline")
    if why:
        return fail(f"write: volume {name} is unavailable — {why}")

    qt = None
    if qtree:
        qt = next((q for q in state.get("qtrees", []) if q["name"] == qtree and q["volume"] == name), None)
        if not qt:
            return _err(f"Qtree {qtree} not found on {name}")
        if vol.get("quota") == "on":
            rule = next((q for q in state.get("quotas", []) if q["volume"] == name and q["qtree"] == qtree), None)
            if rule and _num(qt.get("used_gb")) + gb > _num(rule["limit_gb"]):
                return fail(f"write: EDQUOT — qtree {qtree} would exceed its {rule['limit_gb']} GB hard limit "
                            f"({_tidy(_num(qt.get('used_gb')))} GB used)", "quota.exceeded")

    if user:
        from .netapp_ops import user_quota_check
        denied = user_quota_check(state, vol, user, gb)
        if denied:
            return fail(denied, "quota.exceeded")

    grew = False
    auto = vol.get("autosize") or {}
    while _num(vol["used_gb"]) + gb > _num(vol["size_gb"]) or (
            auto.get("mode") in ("grow", "grow_shrink")
            and (_num(vol["used_gb"]) + gb) / _num(vol["size_gb"]) >= AUTOSIZE_THRESHOLD):
        if auto.get("mode") not in ("grow", "grow_shrink"):
            break
        max_gb = _num(auto.get("max_gb") or 0)
        step = max(1, math.ceil(_num(vol["size_gb"]) * 0.05))
        new_size = min(_num(vol["size_gb"]) + step, max_gb)
        if new_size <= _num(vol["size_gb"]):
            break
        aggr = _aggr(state, vol["aggregate"])
        if vol.get("guarantee") == "volume" and aggr and (new_size - _num(vol["size_gb"])) > _aggr_free(aggr):
            ems(state, "wafl.vol.autoSize.fail", f"Volume {name} could not grow: aggregate {aggr['name']} is full")
            break
        if vol.get("guarantee") == "volume" and aggr:
            aggr["used_gb"] = int(aggr["used_gb"]) + int(new_size - _num(vol["size_gb"]))
        vol["size_gb"] = _tidy(new_size)
        grew = True
    if _num(vol["used_gb"]) + gb > _num(vol["size_gb"]):
        from .netapp_compliance import autodelete_for_write
        removed = autodelete_for_write(state, vol, gb)
        if removed and _num(vol["used_gb"]) + gb <= _num(vol["size_gb"]):
            record["autodeleted"] = removed
    if _num(vol["used_gb"]) + gb > _num(vol["size_gb"]):
        return fail(f"write: ENOSPC — volume {name} is full ({_tidy(_num(vol['used_gb']))}/{vol['size_gb']} GB"
                    f"{'; autosize reached its maximum' if auto.get('mode') in ('grow', 'grow_shrink') else ''})",
                    "wafl.vol.full")
    if vol.get("guarantee") == "none":
        aggr = _aggr(state, vol["aggregate"])
        if aggr and gb > _aggr_free(aggr):
            return fail(f"write: ENOSPC — aggregate {aggr['name']} is full although volume {name} shows free space "
                        f"(thin provisioned: the volume cannot use space the aggregate does not have)",
                        "wafl.aggr.full")
        if aggr:
            aggr["used_gb"] = int(aggr["used_gb"]) + int(math.ceil(gb))
    vol["used_gb"] = _tidy(_num(vol["used_gb"]) + gb)
    if user:
        from .netapp_ops import user_quota_commit
        user_quota_commit(state, vol, user, gb)
    if qt is not None:
        qt["used_gb"] = _tidy(_num(qt.get("used_gb")) + gb)
    record.update(ok=True, message=f"wrote {_tidy(gb)} GB to {name}" + (f"/{qtree}" if qtree else "")
                  + (f" (autosize grew the volume to {vol['size_gb']} GB)" if grew else "")
                  + (f" (autodelete removed {record['autodeleted']} snapshot(s))" if record.get("autodeleted") else ""))
    if grew:
        ems(state, "wafl.vol.autoSize.done", f"Volume {name} grew to {vol['size_gb']} GB", "notice")
    state["write_tests"].insert(0, record)
    state["write_tests"] = state["write_tests"][:30]
    return {"ok": True, "message": record["message"]}


# ── actions ──────────────────────────────────────────────────────────────────

def apply_storage_action(state: dict, action: str, p: dict) -> dict | None:
    """Return a result dict if `action` belongs to this module (state mutated in place), else None."""
    ensure_storage(state)

    if action == "simulate_write":
        return simulate_write(state, p)

    if action == "modify_volume":
        vol = _vol(state, p.get("name") or "")
        if not vol:
            return _err(f"Volume {p.get('name')} not found")
        aggr = _aggr(state, vol["aggregate"])
        if "guarantee" in p and p["guarantee"] is not None:
            g = p["guarantee"]
            if g not in ("volume", "none"):
                return _err("guarantee must be volume or none")
            if g != vol["guarantee"] and aggr:
                slack = int(math.ceil(_num(vol["size_gb"]) - _num(vol["used_gb"])))
                if g == "none":
                    aggr["used_gb"] = max(0, int(aggr["used_gb"]) - slack)
                else:
                    if slack > _aggr_free(aggr):
                        return _err(f"Aggregate {aggr['name']} has only {_aggr_free(aggr)}GB free — cannot reserve "
                                    f"{slack}GB to make {vol['name']} thick provisioned")
                    aggr["used_gb"] = int(aggr["used_gb"]) + slack
            vol["guarantee"] = g
        if p.get("autosize_mode") is not None:
            if p["autosize_mode"] not in ("off", "grow", "grow_shrink"):
                return _err("autosize mode must be off, grow or grow_shrink")
            vol["autosize"]["mode"] = p["autosize_mode"]
        if p.get("autosize_max_gb") not in (None, ""):
            mx = _num(p["autosize_max_gb"])
            if mx < _num(vol["size_gb"]):
                return _err(f"Maximum autosize ({_tidy(mx)}GB) cannot be smaller than the volume size ({vol['size_gb']}GB)")
            vol["autosize"]["max_gb"] = _tidy(mx)
        if vol["autosize"]["mode"] != "off" and not vol["autosize"].get("max_gb"):
            vol["autosize"]["max_gb"] = _tidy(_num(vol["size_gb"]) * 1.2)  # ONTAP defaults max to 120% of size
        if p.get("snapshot_reserve_pct") not in (None, ""):
            pct = int(p["snapshot_reserve_pct"])
            if not 0 <= pct <= 90:
                return _err("snapshot reserve must be between 0 and 90 percent")
            vol["snapshot_reserve_pct"] = pct
        if p.get("snapshot_policy") is not None:
            if not any(x["name"] == p["snapshot_policy"] for x in state["snapshot_policies"]):
                return _err(f"Snapshot policy {p['snapshot_policy']} not found")
            vol["snapshot_policy"] = p["snapshot_policy"]
        if p.get("efficiency") is not None:
            vol["efficiency"] = {"dedupe": bool(p["efficiency"]), "compression": bool(p["efficiency"])}
        return {"ok": True, "message": f"Volume {vol['name']} modified"}

    if action == "create_snapshot_policy":
        name = (p.get("name") or "").strip()
        scheds = p.get("schedules") or []
        if not name:
            return _err("Policy name is required")
        if any(x["name"] == name for x in state["snapshot_policies"]):
            return _err(f"Snapshot policy {name} already exists")
        for s in scheds:
            if s.get("name") not in SCHEDULE_HOURS or int(s.get("count") or 0) < 1:
                return _err("Each schedule needs a name (hourly, daily, weekly) and a count of at least 1")
        state["snapshot_policies"].append({"name": name, "schedules": [{"name": s["name"], "count": int(s["count"])} for s in scheds]})
        return {"ok": True, "message": f"Snapshot policy {name} created"}

    if action == "advance_time":
        hours = int(p.get("hours") or 0)
        if not 1 <= hours <= 24 * 60:
            return _err("hours must be between 1 and 1440")
        made = 0
        for step in range(1, hours + 1):
            now_h = state[SIM_HOURS_KEY] + step
            for vol in state["volumes"]:
                pol = next((x for x in state["snapshot_policies"] if x["name"] == vol.get("snapshot_policy")), None)
                if not pol or vol.get("state") != "online" or vol.get("type") == "dp":
                    continue
                for sched in pol["schedules"]:
                    if now_h % SCHEDULE_HOURS[sched["name"]] != 0:
                        continue
                    snaps = state["snapshots"]
                    size = round(_num(vol["used_gb"]) * 0.01, 2)
                    snaps.insert(0, {"name": f"{sched['name']}.{now_h:05d}h", "volume": vol["name"], "size_gb": size,
                                     "created": _now(), "schedule": sched["name"]})
                    vol["used_gb"] = _tidy(_num(vol["used_gb"]) + size)
                    made += 1
                    mine = [s for s in snaps if s["volume"] == vol["name"] and s.get("schedule") == sched["name"]]
                    for old in mine[sched["count"]:]:
                        snaps.remove(old)
                        vol["used_gb"] = _tidy(max(0.0, _num(vol["used_gb"]) - _num(old["size_gb"])))
        old_hours = state[SIM_HOURS_KEY]
        state[SIM_HOURS_KEY] += hours
        for nd in state.get("nodes", []):
            if nd.get("state") != "down":
                nd["cache_hit_pct"] = min(91, int(nd.get("cache_hit_pct", 91)) + 6 * hours)
            refresh_uptime(state, nd)
        from .netapp_ops import tick_time
        tick_time(state, old_hours, state[SIM_HOURS_KEY])
        return {"ok": True, "message": f"Advanced {hours}h of simulated time ({made} snapshot(s) created by policy)"}

    # quotas
    if action in ("set_quota", "delete_quota"):
        vol = _vol(state, p.get("volume") or "")
        if not vol:
            return _err(f"Volume {p.get('volume')} not found")
        qt = next((q for q in state["qtrees"] if q["name"] == p.get("qtree") and q["volume"] == vol["name"]), None)
        if not qt:
            return _err(f"Qtree {p.get('qtree')} not found on {vol['name']}")
        rule = next((q for q in state["quotas"] if q["volume"] == vol["name"] and q["qtree"] == qt["name"]), None)
        if action == "delete_quota":
            if not rule:
                return _err("No tree quota rule for that qtree")
            state["quotas"].remove(rule)
            return {"ok": True, "message": "Quota rule deleted"}
        limit = _num(p.get("limit_gb"))
        if limit <= 0:
            return _err("Hard limit must be greater than 0 GB")
        if rule:
            rule["limit_gb"] = _tidy(limit)
        else:
            state["quotas"].append({"svm": vol["svm"], "volume": vol["name"], "qtree": qt["name"], "type": "tree",
                                    "limit_gb": _tidy(limit)})
        return {"ok": True, "message": f"Tree quota for {qt['name']}: {_tidy(limit)} GB hard limit "
                                        f"(enforced only while quotas are on for {vol['name']})"}

    if action in ("quota_on", "quota_off"):
        vol = _vol(state, p.get("volume") or "")
        if not vol:
            return _err(f"Volume {p.get('volume')} not found")
        vol["quota"] = "on" if action == "quota_on" else "off"
        return {"ok": True, "message": f"Quotas {vol['quota']} on {vol['name']}"}

    # aggregates / disks
    if action == "create_aggregate":
        name, nd = (p.get("name") or "").strip(), p.get("node") or "node-01"
        count, raid = int(p.get("disks") or 0), p.get("raid_type") or "raid_dp"
        if not name or _aggr(state, name):
            return _err("Aggregate name is required and must be unique")
        if raid not in RAID_PARITY:
            return _err("raid_type must be raid_dp, raid_tec or raid4")
        spares = [d for d in state["disks"] if d["node"] == nd and d["container"] == "spare"]
        minimum = RAID_PARITY[raid] + 2
        if count < minimum:
            return _err(f"{raid} needs at least {minimum} disks")
        if count > len(spares):
            return _err(f"Node {nd} has only {len(spares)} spare disk(s); {count} requested")
        for d in spares[:count]:
            d["container"] = name
        state["aggregates"].append({"name": name, "size_gb": (count - RAID_PARITY[raid]) * DISK_GB, "used_gb": 0,
                                    "state": "online", "svm": "", "raid": raid, "node": nd})
        return {"ok": True, "message": f"Aggregate {name} created with {count} disks ({(count - RAID_PARITY[raid]) * DISK_GB} GB usable)"}

    if action == "add_disks":
        aggr = _aggr(state, p.get("aggregate") or "")
        count = int(p.get("count") or 0)
        if not aggr:
            return _err(f"Aggregate {p.get('aggregate')} not found")
        spares = [d for d in state["disks"] if d["node"] == aggr["node"] and d["container"] == "spare"]
        if count < 1:
            return _err("count must be at least 1")
        if count > len(spares):
            return _err(f"Node {aggr['node']} has only {len(spares)} spare disk(s); {count} requested")
        for d in spares[:count]:
            d["container"] = aggr["name"]
        aggr["size_gb"] = int(aggr["size_gb"]) + count * DISK_GB
        return {"ok": True, "message": f"Added {count} disk(s) to {aggr['name']} (+{count * DISK_GB} GB)"}

    if action == "move_volume":
        vol, dest = _vol(state, p.get("name") or ""), _aggr(state, p.get("aggregate") or "")
        if not vol:
            return _err(f"Volume {p.get('name')} not found")
        if not dest:
            return _err(f"Aggregate {p.get('aggregate')} not found")
        if dest["name"] == vol["aggregate"]:
            return _err(f"Volume {vol['name']} is already on {dest['name']}")
        if vol.get("state") != "online":
            return _err("Volume must be online to be moved")
        if aggr_hosted_by(state, dest) is None:
            return _err(f"Destination aggregate {dest['name']} is not being served")
        src = _aggr(state, vol["aggregate"])
        need = int(math.ceil(_num(vol["size_gb"]))) if vol["guarantee"] == "volume" else int(math.ceil(_num(vol["used_gb"])))
        if need > _aggr_free(dest):
            return _err(f"Aggregate {dest['name']} has only {_aggr_free(dest)}GB free — {vol['name']} needs {need}GB")
        if src:
            src["used_gb"] = max(0, int(src["used_gb"]) - need)
        dest["used_gb"] = int(dest["used_gb"]) + need
        old = vol["aggregate"]
        vol["aggregate"] = dest["name"]
        return {"ok": True, "message": f"Volume {vol['name']} moved from {old} to {dest['name']} (non-disruptive; LUN maps and exports unchanged)"}

    if action in ("create_clone", "split_clone"):
        if action == "create_clone":
            parent, name = _vol(state, p.get("parent") or ""), (p.get("name") or "").strip()
            if not parent or not name:
                return _err("parent volume and a clone name are required")
            if _vol(state, name):
                return _err(f"Volume {name} already exists")
            state["volumes"].append({**{k: v for k, v in parent.items() if k not in ("name", "qos_policy")},
                                     "name": name, "used_gb": 0, "guarantee": "none", "clone_of": parent["name"],
                                     "junction_path": f"/{name}"})
            return {"ok": True, "message": f"FlexClone {name} created from {parent['name']} (shares blocks; uses no space until it diverges)"}
        vol = _vol(state, p.get("name") or "")
        if not vol or not vol.get("clone_of"):
            return _err("Volume is not a FlexClone")
        parent = _vol(state, vol["clone_of"])
        aggr = _aggr(state, vol["aggregate"])
        owned = int(math.ceil(_num(parent["used_gb"]))) if parent else 0
        if aggr and owned > _aggr_free(aggr):
            return _err(f"Aggregate {aggr['name']} has only {_aggr_free(aggr)}GB free — splitting needs {owned}GB")
        if aggr:
            aggr["used_gb"] = int(aggr["used_gb"]) + owned
        vol["used_gb"] = _tidy(_num(parent["used_gb"])) if parent else vol["used_gb"]
        vol.pop("clone_of", None)
        return {"ok": True, "message": f"Clone {vol['name']} split from its parent ({owned} GB now owned)"}

    # SnapMirror lifecycle + SVM peering
    if action in ("create_svm_peer", "delete_svm_peer"):
        a, b = p.get("svm") or "", p.get("peer") or ""
        svms = {s["name"] for s in state["svms"]}
        peer_cluster = p.get("peer_cluster") or ""
        if peer_cluster:
            from .netapp_dr import is_remote_svm, peer_available
            if not peer_available(state):
                return _err(f"Cluster peer {peer_cluster} is not available — peer the clusters first")
            if a not in svms or not is_remote_svm(state, b):
                return _err("The local SVM must exist and the peer SVM must exist on the remote cluster")
        elif a not in svms or b not in svms or a == b:
            return _err("Both SVMs must exist and be different")
        existing = next((x for x in state["svm_peers"] if {x["svm"], x["peer"]} == {a, b}), None)
        if action == "delete_svm_peer":
            if not existing:
                return _err("No peer relationship between those SVMs")
            if any(m["source"].split(":")[0] in (a, b) and m["destination"].split(":")[0] in (a, b) for m in state["snapmirrors"]):
                return _err("A SnapMirror relationship depends on this peer — delete it first")
            state["svm_peers"].remove(existing)
            return {"ok": True, "message": "Vserver peer deleted"}
        if existing:
            return _err("A peer relationship already exists between those SVMs")
        apps = p.get("applications") or ["snapmirror"]
        state["svm_peers"].append({"svm": a, "peer": b, "applications": apps, "state": "peered",
                                   **({"peer_cluster": peer_cluster} if peer_cluster else {})})
        return {"ok": True, "message": f"Vserver peer {a} <-> {b} created ({', '.join(apps)})"}

    if action in ("snapmirror_initialize", "snapmirror_update", "snapmirror_quiesce", "delete_snapmirror"):
        sm = next((m for m in state["snapmirrors"] if m["id"] == p.get("id")), None)
        if not sm:
            return _err(f"SnapMirror relationship {p.get('id')} not found")
        src_svm, src_vol = sm["source"].split(":")
        dst_svm, dst_vol = sm["destination"].split(":")
        if action == "delete_snapmirror":
            if sm["state"] == "snapmirrored":
                return _err("Relationship is active — quiesce and break it before deleting")
            state["snapmirrors"].remove(sm)
            return {"ok": True, "message": "SnapMirror relationship deleted"}
        if action == "snapmirror_quiesce":
            if sm["state"] != "snapmirrored":
                return _err(f"Relationship is {sm['state']}, not snapmirrored")
            sm["state"] = "quiesced"
            return {"ok": True, "message": "SnapMirror relationship quiesced"}
        if not any({x["svm"], x["peer"]} == {src_svm, dst_svm} and "snapmirror" in x["applications"] for x in state["svm_peers"]):
            return _err(f"Vserver peer relationship between {src_svm} and {dst_svm} for snapmirror does not exist")
        from .netapp_dr import find_any_volume, remote_blocker
        s, d = _vol(state, src_vol), find_any_volume(state, dst_vol)
        if not s or not d:
            return _err("Source or destination volume does not exist")
        if sm.get("remote"):
            blocked = remote_blocker(state)
            if blocked:
                return _err(f"Transfer cannot run: {blocked}")
        if action == "snapmirror_initialize":
            if sm["state"] != "uninitialized":
                return _err(f"Relationship is {sm['state']}; only an uninitialized relationship can be initialized")
            if d.get("type") != "dp":
                return _err(f"Destination volume {dst_vol} must be of type DP")
            if _num(d["size_gb"]) < _num(s["used_gb"]):
                return _err(f"Destination volume {dst_vol} ({d['size_gb']}GB) is smaller than the source's used data ({_tidy(_num(s['used_gb']))}GB)")
            if d.get("state") != "online":
                return _err(f"Destination volume {dst_vol} is offline")
            sm.update(state="snapmirrored", lag="00:00:00", last_transfer_h=state.get(SIM_HOURS_KEY, 0))
            d["used_gb"] = _tidy(_num(s["used_gb"]))
            return {"ok": True, "message": f"Baseline transfer to {dst_svm}:{dst_vol} complete"}
        if sm["state"] != "snapmirrored":
            return _err(f"Relationship is {sm['state']}; resync or initialize it first")
        sm["lag"] = "00:00:00"
        if "last_transfer_h" in sm:
            sm["last_transfer_h"] = state.get(SIM_HOURS_KEY, 0)
        d["used_gb"] = _tidy(_num(s["used_gb"]))
        return {"ok": True, "message": "SnapMirror update complete"}

    # HA
    if action in ("halt_node", "boot_node", "takeover", "giveback", "reboot_node"):
        nd = node(state, p.get("node") or "")
        if not nd:
            return _err(f"Node {p.get('node')} not found")
        partner = node(state, nd.get("ha_partner", ""))
        if action == "reboot_node":
            if nd["state"] != "up":
                return _err(f"Node {nd['name']} is {nd['state']}; use boot")
            if nd.get("hardware_failed"):
                return _err(f"Node {nd['name']} would not come back: hardware fault (motherboard) — replacement pending")
            ptr_up = bool(partner) and partner.get("state") == "up"
            if ptr_up:  # partner takes over, the node boots, then auto-giveback returns its LIFs and aggregates
                for lif in state["network_interfaces"]:
                    if lif.get("current_node") == nd["name"]:
                        lif["current_node"], lif["current_port"] = partner["name"], "e0a"
                ems(state, "cf.takeover.done", f"{partner['name']} took over {nd['name']} for reboot", "notice", partner["name"])
            _booted(state, nd)
            stuck = []
            for lif in state["network_interfaces"]:
                if lif["home_node"] == nd["name"]:
                    if lif.get("auto_revert", True):
                        lif["current_node"], lif["current_port"] = nd["name"], lif.get("home_port", "e0a")
                    elif lif.get("current_node") != nd["name"]:
                        stuck.append(lif["name"])
            refresh_uptime(state, nd)
            tail = ("takeover and automatic giveback completed" if ptr_up else "no partner took over: clients saw an outage")
            if stuck:
                tail += f"; LIF(s) {', '.join(stuck)} have auto-revert off and stayed on the partner"
            return {"ok": True, "message": f"Node {nd['name']} rebooted (boot epoch {nd['boot_epoch']}); " + tail}
        if action == "halt_node":
            if nd["state"] != "up":
                return _err(f"Node {nd['name']} is already {nd['state']}")
            nd["state"] = "down"
            refresh_uptime(state, nd)
            ems(state, "cf.fsm.nodeDown", f"{nd['name']} halted", "alert", nd["name"])
            return {"ok": True, "message": f"Node {nd['name']} halted"}
        if action == "boot_node":
            if nd["state"] == "up":
                return _err(f"Node {nd['name']} is already up")
            if nd.get("hardware_failed"):
                return _err(f"Node {nd['name']} cannot boot: hardware fault (motherboard) — replacement pending")
            nd["state"] = "waiting-for-giveback" if nd.get("taken_over_by") else "up"
            _booted(state, nd)
            refresh_uptime(state, nd)
            if nd["state"] == "up":
                for lif in state["network_interfaces"]:
                    if lif["home_node"] == nd["name"]:
                        lif["current_node"], lif["current_port"] = nd["name"], lif.get("home_port", "e0a")
            return {"ok": True, "message": f"Node {nd['name']} booted ({nd['state']})"}
        if action == "takeover":
            if nd.get("state") == "up":
                return _err(f"Node {nd['name']} is up — takeover is only needed for a failed node")
            if nd.get("taken_over_by"):
                return _err(f"Node {nd['name']} is already taken over by {nd['taken_over_by']}")
            if not partner or partner.get("state") != "up":
                return _err(f"Partner {nd.get('ha_partner')} is not up — takeover is not possible")
            nd["taken_over_by"] = partner["name"]
            for lif in state["network_interfaces"]:
                if lif.get("current_node") == nd["name"]:
                    lif["current_node"], lif["current_port"] = partner["name"], "e0a"
            ems(state, "cf.takeover.done", f"{partner['name']} took over {nd['name']}", "notice", partner["name"])
            return {"ok": True, "message": f"{partner['name']} took over {nd['name']}'s aggregates and LIFs"}
        if not nd.get("taken_over_by"):
            return _err(f"Node {nd['name']} has not been taken over")
        if nd["state"] != "waiting-for-giveback":
            return _err(f"Node {nd['name']} is {nd['state']}; boot it before giveback")
        nd["state"], nd["taken_over_by"] = "up", None
        for lif in state["network_interfaces"]:
            if lif["home_node"] == nd["name"]:
                lif["current_node"], lif["current_port"] = nd["name"], lif.get("home_port", "e0a")
        return {"ok": True, "message": f"Giveback to {nd['name']} complete"}

    # network
    if action == "set_lif_autorevert":
        lif = next((x for x in state["network_interfaces"] if x["name"] == p.get("name")), None)
        if not lif:
            return _err(f"LIF {p.get('name')} not found")
        lif["auto_revert"] = bool(p.get("enabled"))
        return {"ok": True, "message": f"LIF {lif['name']} auto-revert {'enabled' if lif['auto_revert'] else 'disabled'}"}
    if action in ("migrate_lif", "revert_lif", "set_port_link"):
        if action == "set_port_link":
            port = next((x for x in state["ports"] if x["node"] == p.get("node") and x["name"] == p.get("port")), None)
            if not port or p.get("link") not in ("up", "down"):
                return _err("Unknown port or link state")
            port["link"] = p["link"]
            return {"ok": True, "message": f"Port {port['node']}:{port['name']} link {port['link']}"}
        lif = next((x for x in state["network_interfaces"] if x["name"] == p.get("name")), None)
        if not lif:
            return _err(f"LIF {p.get('name')} not found")
        if action == "revert_lif":
            lif["current_node"], lif["current_port"] = lif["home_node"], lif.get("home_port", "e0a")
            return {"ok": True, "message": f"LIF {lif['name']} reverted to {lif['current_node']}:{lif['current_port']}"}
        dest_node, dest_port = p.get("node") or lif["current_node"], p.get("port") or ""
        port = next((x for x in state["ports"] if x["node"] == dest_node and x["name"] == dest_port), None)
        if not port:
            return _err(f"Port {dest_node}:{dest_port or '(none)'} does not exist")
        if port["link"] != "up":
            return _err(f"Port {dest_node}:{dest_port} has no link — choose a port that is up")
        lif["current_node"], lif["current_port"] = dest_node, dest_port
        return {"ok": True, "message": f"LIF {lif['name']} migrated to {dest_node}:{dest_port}"}

    return None


# ── dashboard additions ──────────────────────────────────────────────────────

def storage_alerts(state: dict) -> list[dict]:
    out = []
    for n in state.get("nodes", []):
        if n.get("state") != "up":
            taken = bool(n.get("taken_over_by"))
            # Once the partner serves its aggregates and LIFs, service is restored: degraded HA, not an outage.
            out.append({"severity": "warning" if taken else "error",
                        "message": f"Node {n['name']} is {n['state']}"
                        + (f" (taken over by {n['taken_over_by']}; HA is degraded)" if taken else " — no takeover yet")})
    for p in state.get("ports", []):
        if p.get("link") != "up":
            out.append({"severity": "warning", "message": f"Port {p['node']}:{p['name']} has no link"})
    for lif in state.get("network_interfaces", []):
        ok, why = lif_usable(state, lif)
        if not ok:
            out.append({"severity": "error", "message": why})
    for a in state.get("aggregates", []):
        if aggr_hosted_by(state, a) is None:
            out.append({"severity": "error", "message": f"Aggregate {a['name']} is unavailable"})
    for v in state.get("volumes", []):
        if v.get("guarantee") == "none":
            aggr = _aggr(state, v["aggregate"])
            if aggr and aggr["size_gb"] and aggr["used_gb"] / aggr["size_gb"] >= 0.9:
                out.append({"severity": "warning", "message": f"Thin volume {v['name']} sits on aggregate {aggr['name']} that is {round(aggr['used_gb'] / aggr['size_gb'] * 100)}% full"})
    for q in state.get("quotas", []):
        qt = next((x for x in state.get("qtrees", []) if x["name"] == q["qtree"] and x["volume"] == q["volume"]), None)
        if qt and q["limit_gb"] and _num(qt.get("used_gb")) / _num(q["limit_gb"]) >= 0.9:
            out.append({"severity": "warning", "message": f"Qtree {q['qtree']} is at {round(_num(qt['used_gb']) / _num(q['limit_gb']) * 100)}% of its quota"})
    return out


def performance_series(perf: dict, points: int = 24) -> list[dict]:
    """Deterministic 24-point history ending at the current load (a simulated chart, not real telemetry)."""
    out = []
    base_iops, base_lat = perf.get("cluster_iops", 0), perf.get("latency_ms", 0)
    for i in range(points):
        wobble = 1 + 0.06 * math.sin(i * 0.9) + 0.03 * math.cos(i * 2.3)
        ramp = 0.55 + 0.45 * (i / (points - 1)) if base_lat > 2 else 1.0
        out.append({"t": i - points + 1, "iops": int(base_iops * wobble * ramp), "latency_ms": round(max(0.2, base_lat * wobble * ramp), 2)})
    out[-1] = {"t": 0, "iops": base_iops, "latency_ms": base_lat}
    return out
