"""Dell EMC platform consoles beside PowerMax: Data Domain, PowerStore, VxRail and iDRAC.

SIMULATED, product-shaped behaviour from general knowledge (not compared with live systems). Each is a SMALL model of
the workflows a storage/infrastructure admin actually performs, with real refusals and consequences; none is a
free-floating table.

- Data Domain: MTrees with logical/physical usage and a dedupe ratio, quotas, retention lock (governance or
  compliance), a garbage-collection "cleaning" cycle that is the only thing that returns deleted space, and MTree
  replication contexts to a second system (add, initialize, copy as simulated time passes, break). Not
  modelled: collection and directory replication, throttling, recovery from the replica, Cloud Tier, DD Boost internals beyond a storage unit, Secure multi-tenancy.
- PowerStore: volumes, hosts, host mappings (a volume is visible only when mapped to a host that has an
  initiator), volume groups, protection policies with snapshot rules that create snapshots as simulated time passes,
  restore of a volume from one of its snapshots and thin clones.
  Not modelled: appliances in a cluster, metro volumes, vVols, NAS.
- VxRail: a 4-node cluster and an LCM upgrade with prechecks (node health, vSAN resync, free capacity) and a rolling
  node-by-node upgrade driven by simulated time. Not modelled: vCenter integration, add/remove node, stretched cluster.
- iDRAC: one server's power, fans, PSUs, thermals (CPU temperature follows fan health and load) and system event
  log. Not modelled: virtual console, firmware updates, RAID/BOSS controllers.
"""

from __future__ import annotations

import re
from typing import Any

from . import dellemc_model as m

_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_PATH = re.compile(r"^/data/col1/[A-Za-z0-9_-]{1,48}$")
DEDUPE = 10.0
DD_USABLE_GB = 100000.0
VX_NODES = ["vxrail-node-01", "vxrail-node-02", "vxrail-node-03", "vxrail-node-04"]
VX_CURRENT, VX_BUNDLE = "8.0.300", "8.0.310"
RESYNC_GB_PER_H = 200.0
DD_REPL_GB_PER_H = 3000.0
DD_REMOTE = "dd9400-dr"
_REPL_DEST = re.compile(r"^mtree://dd9400-dr/data/col1/[A-Za-z0-9_-]{1,48}$")
TEMP_CRIT_C = 85


def _err(msg: str) -> dict:
    return {"ok": False, "error": msg}


def _ok(msg: str, **extra: Any) -> dict:
    return {"ok": True, "message": msg, **extra}


def _num(v: Any, name: str) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number")
    if x != x or x in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be a finite number")
    return x


def seed() -> dict[str, Any]:
    return {
        "dd": {
            "system": "dd9400-prod", "usable_gb": DD_USABLE_GB, "baseline_gb": 0.0, "reclaimable_gb": 0.0, "last_clean_h": -168,
            "mtrees": [
                {"name": "/data/col1/backup", "quota_gb": None, "logical_gb": 90000.0, "physical_gb": 9000.0, "lock": None},
                {"name": "/data/col1/archive", "quota_gb": None, "logical_gb": 40000.0, "physical_gb": 4000.0, "lock": {"mode": "compliance", "min_days": 30, "max_days": 3650}},
            ],
            "files": [{"mtree": "/data/col1/archive", "path": "ledger-2026.tar", "logical_gb": 500.0, "locked_until_h": 24 * 25}],
            "boost_units": [{"name": "SU-Backup", "user": "ddboost", "mtree": "/data/col1/backup"}],
            "replication": [],
            "filesys": {"status": "enabled", "boot_epoch": 1, "boot_h": -24 * 60, "boost_sessions": 14, "cache_warm_pct": 90},
        },
        "ps": {
            "cluster": "ps-prod", "usable_gb": 20000.0,
            "hosts": [{"name": "ps-app01", "os": "Linux", "initiators": ["iqn.1994-05.com.redhat:psapp01"]}, {"name": "ps-app02", "os": "Linux", "initiators": []}],
            "volumes": [{"name": "vol_orders", "size_gb": 500.0, "used_gb": 220.0, "mapped": ["ps-app01"], "policy": "Gold", "group": None},
                        {"name": "vol_reports", "size_gb": 300.0, "used_gb": 90.0, "mapped": [], "policy": None, "group": None}],
            "volume_groups": [],
            "policies": [{"name": "Gold", "interval_h": 6, "keep": 8}, {"name": "Bronze", "interval_h": 24, "keep": 3}],
            "snapshots": [],
            "last_snap_h": {},
        },
        "vx": {
            "cluster": "vxrail-prod", "version": VX_CURRENT, "bundle": VX_BUNDLE, "usable_gb": 40000.0, "used_gb": 22000.0, "resync_gb": 0.0,
            "nodes": [{"name": n, "state": "ok", "version": VX_CURRENT, "disks_ok": True} for n in VX_NODES],
            "lcm": {"status": "Idle", "progress": [], "log": []},
        },
        "idrac": {
            "service_tag": "ABC1234", "host": "esxi-01", "power": "On", "load_pct": 55, "inlet_c": 22,
            "fans": [{"name": f"Fan{i}", "state": "ok", "rpm": 6000} for i in (1, 2, 3, 4)],
            "psus": [{"name": "PSU1", "state": "ok", "watts": 420}, {"name": "PSU2", "state": "ok", "watts": 420}],
            "sel": [{"time": m.now(), "sev": "INFO", "msg": "System power on"}],
            "boot_epoch": 1, "boot_h": -24 * 30, "post": "complete", "bmc_boot_h": -24 * 90,
        },
    }


def ensure(state: dict) -> None:
    for k, v in seed().items():
        state.setdefault(k, v)
    for k, v in seed()["idrac"].items():
        state["idrac"].setdefault(k, v)
    state["dd"].setdefault("replication", [])
    for k, v in seed()["dd"]["filesys"].items():
        state["dd"].setdefault("filesys", {}).setdefault(k, v)


def _clock(state: dict) -> int:
    return int(state.get("clock_h", 0))


def _fmt_uptime(h: int) -> str:
    return f"{h // 24} days, {h % 24} hours" if h >= 24 else f"{h} hours"


# ── derived views ───────────────────────────────────────────────────────────

def dd_stats(state: dict) -> dict:
    dd = state["dd"]
    phys = sum(t["physical_gb"] for t in dd["mtrees"]) + dd["reclaimable_gb"] + dd["baseline_gb"]
    fs = dd["filesys"]
    up = max(0, _clock(state) - int(fs["boot_h"])) if fs["status"] == "enabled" else 0
    return {"filesys_status": fs["status"], "filesys_boot_epoch": fs["boot_epoch"], "filesys_uptime": _fmt_uptime(up) if fs["status"] == "enabled" else "-",
            "boost_sessions": fs["boost_sessions"] if fs["status"] == "enabled" else 0, "cache_warm_pct": fs["cache_warm_pct"],
            "used_gb": round(phys, 1), "usable_gb": dd["usable_gb"], "used_pct": round(phys / dd["usable_gb"] * 100, 1),
            "reclaimable_gb": round(dd["reclaimable_gb"], 1), "dedupe": round(sum(t["logical_gb"] for t in dd["mtrees"]) / max(1.0, sum(t["physical_gb"] for t in dd["mtrees"])), 1)}


def ps_visibility(state: dict, host: str) -> list[str]:
    ps = state["ps"]
    h = m.find(ps["hosts"], "name", host)
    if not h or not h["initiators"]:
        return []
    return [v["name"] for v in ps["volumes"] if host in v["mapped"]]


def idrac_status(state: dict) -> dict:
    d = state["idrac"]
    bad_fans = [f for f in d["fans"] if f["state"] != "ok"]
    bad_psu = [p for p in d["psus"] if p["state"] != "ok"]
    base = 45 + d["load_pct"] * 0.2
    cpu = base + len(bad_fans) * 14 + (25 if d["power"] != "On" else 0) * 0 + max(0, d["inlet_c"] - 25) * 1.5
    cpu = 25.0 if d["power"] != "On" else round(cpu, 1)
    health = "Critical" if cpu >= TEMP_CRIT_C else ("Warning" if bad_fans or bad_psu else "OK")
    up = max(0, _clock(state) - int(d["boot_h"])) if d["power"] == "On" else 0
    return {"boot_epoch": d["boot_epoch"], "post": d["post"], "uptime": _fmt_uptime(up) if d["power"] == "On" else "-",
            "bmc_uptime": _fmt_uptime(max(0, _clock(state) - int(d["bmc_boot_h"]))),
            "cpu_temp_c": cpu, "health": health, "throttling": cpu >= TEMP_CRIT_C, "bad_fans": [f["name"] for f in bad_fans],
            "bad_psus": [p["name"] for p in bad_psu], "redundant_power": not bad_psu}


def vx_precheck(state: dict) -> list[str]:
    vx = state["vx"]
    out = []
    for n in vx["nodes"]:
        if n["state"] != "ok" or not n["disks_ok"]:
            out.append(f"{n['name']} is {n['state']}" + ("" if n["disks_ok"] else " with a failed capacity disk"))
    if vx["resync_gb"] > 0:
        out.append(f"vSAN is resynchronizing {round(vx['resync_gb'])} GB")
    free_pct = (vx["usable_gb"] - vx["used_gb"]) / vx["usable_gb"] * 100
    if free_pct < 30:
        out.append(f"vSAN free capacity is {round(free_pct)}% (30% needed for a rolling upgrade)")
    return out


def derived(state: dict) -> dict:
    ensure(state)
    return {"dd": dd_stats(state), "ps": {h["name"]: ps_visibility(state, h["name"]) for h in state["ps"]["hosts"]},
            "idrac": idrac_status(state), "vx": {"precheck": vx_precheck(state), "mixed_version": len({n["version"] for n in state["vx"]["nodes"]}) > 1}}


# ── actions ─────────────────────────────────────────────────────────────────

def apply(state: dict, action: str, p: dict) -> dict | None:
    if not action.startswith(("dd_", "ps_", "vx_", "idrac_")):
        return None
    ensure(state)
    return _dd(state, action, p) or _ps(state, action, p) or _vx(state, action, p) or _idrac(state, action, p)


def _mtree(dd: dict, name: Any) -> dict | None:
    return m.find(dd["mtrees"], "name", name)


def _dd(state: dict, a: str, p: dict) -> dict | None:
    if not a.startswith("dd_"):
        return None
    dd = state["dd"]
    if a == "dd_create_mtree":
        name = (p.get("name") or "").strip()
        if not _PATH.match(name):
            return _err("An MTree path looks like /data/col1/name (letters, digits, - and _)")
        if _mtree(dd, name):
            return _err(f"MTree {name} already exists")
        quota = p.get("quota_gb")
        q = _num(quota, "quota") if quota not in (None, "") else None
        if q is not None and q <= 0:
            return _err("A quota must be greater than 0 GB")
        dd["mtrees"].append({"name": name, "quota_gb": q, "logical_gb": 0.0, "physical_gb": 0.0, "lock": None})
        return _ok(f"MTree {name} created")
    if a == "dd_filesys_restart":
        fs = dd["filesys"]
        if fs["status"] != "enabled":
            return _err("The filesystem is not enabled; run `filesys enable`")
        fs.update(boot_epoch=fs["boot_epoch"] + 1, boot_h=_clock(state), boost_sessions=0, cache_warm_pct=15)
        return _ok(f"Filesystem restarted (boot epoch {fs['boot_epoch']}): clients reconnect, caches are cold; MTrees and locks are unchanged")
    if a == "dd_filesys_disable":
        dd["filesys"]["status"] = "disabled"
        return _ok("Filesystem disabled: all MTrees are unavailable")
    if a == "dd_filesys_enable":
        fs = dd["filesys"]
        if fs["status"] == "enabled":
            return _err("The filesystem is already enabled")
        fs.update(status="enabled", boot_epoch=fs["boot_epoch"] + 1, boot_h=_clock(state), boost_sessions=0, cache_warm_pct=15)
        return _ok("Filesystem enabled")
    if a == "dd_clean":
        freed = dd["reclaimable_gb"]
        if freed <= 0:
            return _err("Nothing to clean: no deleted or expired data is waiting to be reclaimed")
        dd["reclaimable_gb"] = 0.0
        dd["last_clean_h"] = state["clock_h"]
        return _ok(f"Cleaning finished: {freed:g} GB returned to the filesystem")
    if a == "dd_create_boost_unit":
        name, user = (p.get("name") or "").strip(), (p.get("user") or "").strip()
        if not _NAME.match(name) or not _NAME.match(user):
            return _err("Storage unit and user names may use letters, digits, - and _")
        if m.find(dd["boost_units"], "name", name):
            return _err(f"Storage unit {name} already exists")
        path = f"/data/col1/{name.lower()}"
        if _mtree(dd, path):
            return _err(f"MTree {path} already exists")
        dd["mtrees"].append({"name": path, "quota_gb": None, "logical_gb": 0.0, "physical_gb": 0.0, "lock": None})
        dd["boost_units"].append({"name": name, "user": user, "mtree": path})
        return _ok(f"Storage unit {name} created on {path}")
    t = _mtree(dd, p.get("mtree") or p.get("name"))
    if not t:
        return _err(f"MTree {p.get('mtree') or p.get('name')} not found")
    if a in ("dd_repl_add", "dd_repl_initialize", "dd_repl_break"):
        ctx = m.find(dd["replication"], "source", t["name"])
        if a == "dd_repl_add":
            dest = str(p.get("destination") or "").strip()
            if ctx:
                return _err(f"A replication context for {t['name']} already exists; break it before adding another")
            if not _REPL_DEST.match(dest):
                return _err(f"The destination looks like mtree://{DD_REMOTE}/data/col1/name ({DD_REMOTE} is the only peer system)")
            if any(c["destination"] == dest for c in dd["replication"]):
                return _err(f"{dest} is already the destination of another context")
            dd["replication"].append({"source": t["name"], "destination": dest, "status": "uninitialized", "remaining_gb": 0.0})
            return _ok(f"Replication context added for {t['name']}; nothing is copied until it is initialized")
        if not ctx:
            return _err(f"{t['name']} has no replication context")
        if a == "dd_repl_break":
            dd["replication"].remove(ctx)
            return _ok(f"Replication context for {t['name']} broken; the data already on {DD_REMOTE} stays there")
        if ctx["status"] != "uninitialized":
            return _err(f"The context for {t['name']} is already {ctx['status']}")
        if dd["filesys"]["status"] != "enabled":
            return _err("The Data Domain filesystem is disabled")
        ctx.update(status="initializing", remaining_gb=round(t["physical_gb"], 2))
        if ctx["remaining_gb"] <= 0:
            ctx["status"] = "normal"
        return _ok(f"Initialization started: {ctx['remaining_gb']:g} GB to copy (advance time to let it finish)")
    if a == "dd_set_quota":
        q = _num(p.get("quota_gb"), "quota")
        if q <= 0:
            return _err("A quota must be greater than 0 GB")
        if q < t["logical_gb"]:
            return _err(f"Cannot set a {q:g} GB quota below the {t['logical_gb']:g} GB already stored in {t['name']}")
        t["quota_gb"] = q
        return _ok(f"Quota of {t['name']} set to {q:g} GB")
    if a == "dd_enable_lock":
        mode = p.get("mode")
        lo, hi = int(_num(p.get("min_days"), "minimum days")), int(_num(p.get("max_days"), "maximum days"))
        if mode not in ("governance", "compliance"):
            return _err("Lock mode must be governance or compliance")
        if not 1 <= lo <= hi <= 18250:
            return _err("Retention must satisfy 1 <= minimum <= maximum <= 18250 days")
        if t["lock"] and t["lock"]["mode"] == "compliance" and (mode != "compliance" or lo < t["lock"]["min_days"]):
            return _err("A compliance lock can only be tightened, never relaxed")
        t["lock"] = {"mode": mode, "min_days": lo, "max_days": hi}
        return _ok(f"{mode.title()} retention lock set on {t['name']} ({lo}-{hi} days)")
    if a == "dd_write":
        if dd["filesys"]["status"] != "enabled":
            return _err("Write failed: the Data Domain filesystem is disabled; MTrees are unavailable")
        gb = _num(p.get("gb"), "amount")
        if gb <= 0:
            return _err("Enter a positive number of GB")
        if t["quota_gb"] is not None and t["logical_gb"] + gb > t["quota_gb"]:
            return _err(f"Write failed: {t['name']} would exceed its {t['quota_gb']:g} GB quota (quota exceeded)")
        phys = gb / DEDUPE
        if dd_stats(state)["used_gb"] + phys > dd["usable_gb"]:
            return _err("Write failed: the Data Domain filesystem is full — run cleaning after deleting expired data")
        t["logical_gb"] += gb
        t["physical_gb"] = round(t["physical_gb"] + phys, 2)
        for ctx in dd["replication"]:
            if ctx["source"] == t["name"] and ctx["status"] != "uninitialized":
                ctx["remaining_gb"] = round(ctx["remaining_gb"] + phys, 2)
        dd.setdefault("write_log", []).insert(0, {"mtree": t["name"], "gb": gb, "clock_h": state["clock_h"]})
        name = p.get("path")
        if name:
            lock_until = state["clock_h"] + t["lock"]["min_days"] * 24 if t["lock"] else None
            dd["files"].append({"mtree": t["name"], "path": str(name), "logical_gb": gb, "locked_until_h": lock_until})
        return _ok(f"Wrote {gb:g} GB to {t['name']} (about {phys:g} GB after deduplication)")
    if a == "dd_delete_file":
        f = next((x for x in dd["files"] if x["mtree"] == t["name"] and x["path"] == p.get("path")), None)
        if not f:
            return _err(f"File {p.get('path')} not found in {t['name']}")
        if f["locked_until_h"] is not None and f["locked_until_h"] > state["clock_h"]:
            return _err(f"{f['path']} is under retention lock for another {f['locked_until_h'] - state['clock_h']} hours and cannot be deleted")
        dd["files"].remove(f)
        freed = round(f["logical_gb"] / DEDUPE, 2)
        t["logical_gb"] = max(0.0, t["logical_gb"] - f["logical_gb"])
        t["physical_gb"] = max(0.0, round(t["physical_gb"] - freed, 2))
        dd["reclaimable_gb"] = round(dd["reclaimable_gb"] + freed, 2)
        return _ok(f"Deleted {f['path']}; {freed:g} GB becomes reclaimable and is returned only by cleaning")
    if a == "dd_expire_data":
        gb = _num(p.get("gb"), "amount")
        if gb <= 0 or gb > t["logical_gb"]:
            return _err(f"Expire between 1 GB and the {t['logical_gb']:g} GB stored")
        if t["lock"] and t["lock"]["mode"] == "compliance":
            return _err(f"{t['name']} has a compliance lock: data cannot be expired early")
        freed = round(gb / DEDUPE, 2)
        t["logical_gb"] -= gb
        t["physical_gb"] = max(0.0, round(t["physical_gb"] - freed, 2))
        dd["reclaimable_gb"] = round(dd["reclaimable_gb"] + freed, 2)
        return _ok(f"Expired {gb:g} GB from {t['name']}; {freed:g} GB is reclaimable after cleaning")
    return None


def _ps(state: dict, a: str, p: dict) -> dict | None:
    if not a.startswith("ps_"):
        return None
    ps = state["ps"]
    if a == "ps_create_host":
        name = (p.get("name") or "").strip()
        inits = [x for x in (p.get("initiators") if isinstance(p.get("initiators"), list) else [p.get("initiators")]) if x]
        if not _NAME.match(name):
            return _err("Host name may use letters, digits, - and _")
        if m.find(ps["hosts"], "name", name):
            return _err(f"Host {name} already exists")
        if not all(isinstance(x, str) and re.match(r"^(iqn\.|[0-9a-f]{2}(:[0-9a-f]{2}){7}$)", x.lower()) for x in inits):
            return _err("Initiators must be an iSCSI IQN (iqn.…) or an FC WWPN")
        ps["hosts"].append({"name": name, "os": p.get("os") or "Linux", "initiators": [str(x).lower() if str(x).lower().startswith(("iqn", "")) else x for x in inits]})
        return _ok(f"Host {name} created")
    if a == "ps_add_initiator":
        h = m.find(ps["hosts"], "name", p.get("host"))
        w = str(p.get("initiator") or "").strip()
        if not h:
            return _err(f"Host {p.get('host')} not found")
        if not re.match(r"^(iqn\.|[0-9a-f]{2}(:[0-9a-f]{2}){7}$)", w.lower()):
            return _err("An initiator must be an iSCSI IQN (iqn.…) or an FC WWPN")
        if any(w in x["initiators"] for x in ps["hosts"]):
            return _err(f"Initiator {w} is already registered to a host")
        h["initiators"].append(w)
        return _ok(f"Initiator added to {h['name']}")
    if a == "ps_create_policy":
        name = (p.get("name") or "").strip()
        every, keep = int(_num(p.get("interval_h"), "interval")), int(_num(p.get("keep"), "retention"))
        if not _NAME.match(name) or m.find(ps["policies"], "name", name):
            return _err("Policy name is invalid or already used")
        if not 1 <= every <= 168 or not 1 <= keep <= 100:
            return _err("Interval must be 1-168 hours and retention 1-100 snapshots")
        ps["policies"].append({"name": name, "interval_h": every, "keep": keep})
        return _ok(f"Protection policy {name} created")
    if a == "ps_create_volume":
        name = (p.get("name") or "").strip()
        size = _num(p.get("size_gb"), "size")
        if not _NAME.match(name) or m.find(ps["volumes"], "name", name):
            return _err("Volume name is invalid or already used")
        if size <= 0:
            return _err("Volume size must be greater than 0 GB")
        if sum(v["size_gb"] for v in ps["volumes"]) + size > ps["usable_gb"] * 2:
            return _err("PowerStore over-provisioning limit (2x usable capacity) exceeded")
        ps["volumes"].append({"name": name, "size_gb": size, "used_gb": 0.0, "mapped": [], "policy": None, "group": None})
        return _ok(f"Volume {name} created")
    v = m.find(ps["volumes"], "name", p.get("volume") or p.get("name"))
    if not v:
        return _err(f"Volume {p.get('volume') or p.get('name')} not found")
    if a == "ps_delete_volume":
        if v["mapped"]:
            return _err(f"Volume {v['name']} is mapped to {', '.join(v['mapped'])} — unmap it first")
        ps["volumes"].remove(v)
        ps["snapshots"] = [s for s in ps["snapshots"] if s["volume"] != v["name"]]
        return _ok(f"Volume {v['name']} deleted")
    if a == "ps_resize_volume":
        new = _num(p.get("size_gb"), "size")
        if new <= v["size_gb"]:
            return _err("A volume can only be expanded")
        v["size_gb"] = new
        return _ok(f"Volume {v['name']} expanded to {new:g} GB")
    if a in ("ps_map_volume", "ps_unmap_volume"):
        h = m.find(ps["hosts"], "name", p.get("host"))
        if not h:
            return _err(f"Host {p.get('host')} not found")
        if a == "ps_map_volume":
            if h["name"] in v["mapped"]:
                return _err(f"{v['name']} is already mapped to {h['name']}")
            v["mapped"].append(h["name"])
            tail = "" if h["initiators"] else f" — but {h['name']} has no initiator, so it cannot log in"
            return _ok(f"Volume {v['name']} mapped to {h['name']}{tail}")
        if h["name"] not in v["mapped"]:
            return _err(f"{v['name']} is not mapped to {h['name']}")
        v["mapped"].remove(h["name"])
        return _ok(f"Volume {v['name']} unmapped from {h['name']}")
    if a == "ps_attach_policy":
        pol = p.get("policy")
        if pol not in (None, "") and not m.find(ps["policies"], "name", pol):
            return _err(f"Protection policy {pol} not found")
        v["policy"] = pol or None
        state["ps"]["last_snap_h"][v["name"]] = state["clock_h"]
        return _ok(f"{v['name']} is now {'protected by ' + pol if pol else 'unprotected'}")
    if a == "ps_take_snapshot":
        snap = _ps_snapshot(ps, v, "manual", state["clock_h"], "manual")
        return _ok(f"Snapshot {snap['name']} of {v['name']} taken")
    if a in ("ps_restore_snapshot", "ps_clone_volume"):
        snap = next((x for x in ps["snapshots"] if x["volume"] == v["name"] and x["name"] == p.get("snapshot")), None)
        if a == "ps_restore_snapshot":
            if not snap:
                return _err(f"Snapshot {p.get('snapshot')} of {v['name']} not found")
            if p.get("backup", True) is not False:
                _ps_snapshot(ps, v, "backup", state["clock_h"], "restore-backup")
            v["corrupted_at_h"] = None if snap.get("clean", True) else v.get("corrupted_at_h")
            v["restored_from"] = snap["name"]
            return _ok(f"{v['name']} restored from snapshot {snap['name']}; rescan the host and check the application data")
        name = (p.get("new_name") or "").strip()
        if not _NAME.match(name) or m.find(ps["volumes"], "name", name):
            return _err("Clone name is invalid or already used")
        if p.get("snapshot") and not snap:
            return _err(f"Snapshot {p.get('snapshot')} of {v['name']} not found")
        clean = snap.get("clean", True) if snap else v.get("corrupted_at_h") is None
        ps["volumes"].append({"name": name, "size_gb": v["size_gb"], "used_gb": 0.0, "mapped": [], "policy": None, "group": None,
                              "clone_of": v["name"], "corrupted_at_h": None if clean else state["clock_h"]})
        return _ok(f"Thin clone {name} created from {snap['name'] if snap else v['name']}; map it to a host to use it")
    return None


def _ps_snapshot(ps: dict, v: dict, prefix: str, hour: int, source: str) -> dict:
    """Add a snapshot with a name that is unique for the volume. ``clean`` records whether the data was good then."""
    taken = {x["name"] for x in ps["snapshots"] if x["volume"] == v["name"]}
    name, n = f"{prefix}-{hour}", 1
    while name in taken:
        n += 1
        name = f"{prefix}-{hour}-{n}"
    bad = v.get("corrupted_at_h")
    snap = {"volume": v["name"], "name": name, "created_h": hour, "source": source, "clean": bad is None or hour < bad}
    ps["snapshots"].insert(0, snap)
    return snap


def _vx(state: dict, a: str, p: dict) -> dict | None:
    if not a.startswith("vx_"):
        return None
    vx = state["vx"]
    if a == "vx_replace_disk":
        n = m.find(vx["nodes"], "name", p.get("node"))
        if not n:
            return _err(f"Node {p.get('node')} not found")
        if n["disks_ok"]:
            return _err(f"{n['name']} has no failed disk")
        n["disks_ok"], n["state"] = True, "ok"
        vx["resync_gb"] = 600.0
        return _ok(f"Disk replaced on {n['name']}; vSAN is rebuilding 600 GB (advance time to let it finish)")
    if a == "vx_lcm_precheck":
        fails = vx_precheck(state)
        vx["lcm"]["log"].insert(0, {"time": m.now(), "event": "precheck", "result": "passed" if not fails else "failed: " + "; ".join(fails)})
        return _ok("Precheck passed" if not fails else f"Precheck failed: {fails[0]}", failures=fails)
    if a == "vx_lcm_start":
        if vx["lcm"]["status"] == "Running":
            return _err("An upgrade is already running")
        if all(n["version"] == vx["bundle"] for n in vx["nodes"]):
            return _err(f"The cluster is already at {vx['bundle']}")
        fails = vx_precheck(state)
        if fails:
            return _err(f"Upgrade refused: precheck failed — {fails[0]}")
        vx["lcm"].update(status="Running", progress=[])
        return _ok(f"Rolling upgrade to {vx['bundle']} started (one node per simulated hour)")
    return None


def vx_tick(state: dict, hours: int) -> None:
    """Drive resync and the rolling upgrade while simulated time passes."""
    vx = state.get("vx")
    if not vx:
        return
    if vx["resync_gb"] > 0:
        vx["resync_gb"] = max(0.0, round(vx["resync_gb"] - RESYNC_GB_PER_H * hours, 1))
    if vx["lcm"]["status"] == "Running":
        for _ in range(hours):
            nxt = next((n for n in vx["nodes"] if n["version"] != vx["bundle"]), None)
            if not nxt:
                break
            if nxt["state"] != "ok" or not nxt["disks_ok"]:
                vx["lcm"].update(status="Failed")
                vx["lcm"]["log"].insert(0, {"time": m.now(), "event": "upgrade", "result": f"failed on {nxt['name']}"})
                return
            nxt["version"] = vx["bundle"]
            vx["lcm"]["progress"].append(nxt["name"])
        if all(n["version"] == vx["bundle"] for n in vx["nodes"]):
            vx.update(version=vx["bundle"])
            vx["lcm"]["status"] = "Idle"
            vx["lcm"]["log"].insert(0, {"time": m.now(), "event": "upgrade", "result": f"completed: all nodes at {vx['bundle']}"})


def dd_tick(state: dict, hours: int) -> None:
    """Copy outstanding replication data while simulated time passes (nothing moves with the filesystem disabled)."""
    dd = state.get("dd")
    if not dd or dd["filesys"]["status"] != "enabled":
        return
    for ctx in dd.get("replication", []):
        if ctx["status"] == "uninitialized":
            continue
        ctx["remaining_gb"] = max(0.0, round(ctx["remaining_gb"] - DD_REPL_GB_PER_H * hours, 2))
        if ctx["remaining_gb"] == 0:
            ctx["status"] = "normal"


def ps_tick(state: dict, hours: int) -> None:
    ps = state.get("ps")
    if not ps:
        return
    for v in ps["volumes"]:
        pol = m.find(ps["policies"], "name", v["policy"]) if v["policy"] else None
        if not pol:
            continue
        last = ps["last_snap_h"].get(v["name"], state["clock_h"] - hours)
        t = last
        while t + pol["interval_h"] <= state["clock_h"]:
            t += pol["interval_h"]
            _ps_snapshot(ps, v, pol["name"].lower(), t, pol["name"])
        ps["last_snap_h"][v["name"]] = t
        mine = [s for s in ps["snapshots"] if s["volume"] == v["name"] and s["source"] == pol["name"]]
        for old in mine[pol["keep"]:]:
            ps["snapshots"].remove(old)


def _boot(state: dict, d: dict, op: str) -> None:
    """Every power-on / reset starts a new boot epoch and a POST; the BMC (iDRAC) itself keeps running, so its uptime does not restart."""
    d["boot_epoch"] += 1
    d["boot_h"] = _clock(state)
    bad = [x["name"] for x in d["fans"] if x["state"] != "ok"]
    d["post"] = "complete with warnings" if bad else "complete"
    d["sel"].insert(0, {"time": m.now(), "sev": "WARNING" if bad else "INFO",
                        "msg": f"POST {d['post']} (boot {d['boot_epoch']})" + (f": {', '.join(bad)} not spinning" if bad else "")})


def _idrac(state: dict, a: str, p: dict) -> dict | None:
    if not a.startswith("idrac_"):
        return None
    d = state["idrac"]
    if a == "idrac_power":
        op = p.get("op")
        if op not in ("on", "off", "graceful", "reset", "cycle"):
            return _err("Power operation must be on, off, graceful, reset or cycle")
        if op == "on":
            if d["power"] == "On":
                return _err("The server is already on")
            if all(x["state"] != "ok" for x in d["psus"]):
                return _err("Cannot power on: no working power supply")
            d["power"] = "On"
            _boot(state, d, op)
        elif op in ("off", "graceful"):
            if d["power"] != "On":
                return _err("The server is already off")
            d["power"] = "Off"
        elif d["power"] != "On" and op == "reset":
            return _err("Cannot reset a server that is off")
        elif op in ("reset", "cycle"):
            if all(x["state"] != "ok" for x in d["psus"]):
                return _err("Cannot power on: no working power supply")
            d["power"] = "On"
            _boot(state, d, op)
        d["sel"].insert(0, {"time": m.now(), "sev": "INFO", "msg": f"Power {op}"})
        return _ok(f"Power {op} sent")
    if a == "idrac_replace_fan":
        f = m.find(d["fans"], "name", p.get("fan"))
        if not f:
            return _err(f"Fan {p.get('fan')} not found")
        if f["state"] == "ok":
            return _err(f"{f['name']} is healthy; there is nothing to replace")
        f.update(state="ok", rpm=6000)
        d["sel"].insert(0, {"time": m.now(), "sev": "INFO", "msg": f"{f['name']} replaced"})
        return _ok(f"{f['name']} replaced")
    if a == "idrac_replace_psu":
        x = m.find(d["psus"], "name", p.get("psu"))
        if not x:
            return _err(f"{p.get('psu')} not found")
        if x["state"] == "ok":
            return _err(f"{x['name']} is healthy; there is nothing to replace")
        x.update(state="ok", watts=420)
        d["sel"].insert(0, {"time": m.now(), "sev": "INFO", "msg": f"{x['name']} replaced"})
        return _ok(f"{x['name']} replaced")
    if a == "idrac_clear_sel":
        d["sel"] = [{"time": m.now(), "sev": "INFO", "msg": "System event log cleared"}]
        return _ok("System event log cleared")
    if a == "idrac_fail_component":
        kind, name = p.get("kind"), p.get("name")
        if kind == "fan":
            x = m.find(d["fans"], "name", name)
            if x:
                x.update(state="failed", rpm=0)
        elif kind == "psu":
            x = m.find(d["psus"], "name", name)
            if x:
                x.update(state="failed", watts=0)
        else:
            return _err("kind must be fan or psu")
        if not x:
            return _err(f"{name} not found")
        d["sel"].insert(0, {"time": m.now(), "sev": "CRITICAL", "msg": f"{name} failed"})
        return _ok(f"Simulator: {name} failed")
    return None
