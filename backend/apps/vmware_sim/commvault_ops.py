"""Commvault operations model: the CommCell configuration that decides whether a job can run at all.

`state["cvx"]` holds what a backup administrator really works with and the first `commvault_engine` did not model:
operation windows and activity control, client network reachability (host firewall, port 8400, proxy route, services),
deduplication databases (volume headroom, recovery, sealing), disk mount paths and MediaAgent data paths with failover,
cloud library credentials, data aging with its rules (aux copy pending, legal hold), SQL log backups and the log chain,
server plans with RPO and an SLA report, CommServe disaster-recovery backup, roles and associations, SMTP and alerts,
network throttling, selective copies and the browse index.

Everything here is derived: a blocker is computed from the configuration each time a job is evaluated, never a flag the
lab clears. The simulated clock (`cvx["clock"]`) only moves when the learner advances it ("advance_time"), so operation
windows and schedules are testable without waiting.

It models CONFIGURATION CONSEQUENCES, not the Commvault software: names follow the product's documentation, the
behaviour is the part of it a lab needs (see each lab's `limitations`). It was not compared with a licensed install.
"""

from __future__ import annotations

import copy
import time

HOUR = 3600.0
DAY = 86400.0
CLIENT_PORT = 8400


# ── seed ────────────────────────────────────────────────────────────────────

def seed() -> dict:
    """A healthy CommCell: nothing here blocks a job, so legacy labs behave exactly as before."""
    return {
        "clock": {"hour": 10, "offset_s": 0.0},
        "activity": {"commcell": {"backup": True, "restore": True}, "clients": {}},
        "op_windows": [
            {"id": "ow1", "name": "Patch-Window", "scope": "commcell", "operations": ["backup"], "start": 1, "end": 3,
             "enabled": True},
        ],
        "net": {
            name: {"managed": False, "services": "running", "route": "direct",
                   "fw_enabled": True, "fw": [{"port": 22, "action": "allow"}, {"port": CLIENT_PORT, "action": "allow"}]}
            for name in ("web01", "db01", "app01")
        },
        "ma": {"MA-01": {"services": "running", "hw_down": False, "boot_epoch": 1, "boot_ts": time.time() - 3 * DAY},
               "MA-02": {"services": "running", "hw_down": False, "boot_epoch": 1, "boot_ts": time.time() - 3 * DAY}},
        "commserve": {"boot_epoch": 1, "boot_ts": time.time() - 9 * DAY},
        "library_paths": {"DiskLib-01": {"accessible_from": ["MA-01"], "failover": False},
                          "CloudLib-S3": {"accessible_from": ["MA-02"], "failover": False}},
        "mount_paths": [{"library": "DiskLib-01", "path": "/ddn/ma01/dir1", "ma": "MA-01", "write": True, "note": ""}],
        "cloud": {"CloudLib-S3": {"key_id": "cvlab-key-2026-q2", "valid": True}},
        "ddbs": [{"name": "DDB-01", "policy": "Gold-Retention-30d", "ma": "MA-01", "volume": "/ddb", "capacity_gb": 600,
                  "used_gb": 150, "status": "online", "generation": 1, "recovered": False, "sealed": False}],
        "dedup": {"Gold-Retention-30d": "DDB-01"},
        "required_copies": {},
        "aging": {"last_run": None, "log": []},
        "sql": [],
        "plans": [{"name": "Server-Gold", "rpo_hours": 24, "retention_days": 30, "subclients": []}],
        "sla_scope": [],
        "dr": {"enabled": False, "export_path": "/opt/commvault/CommServeDR", "retain_days": 3, "schedule": "", "upload": False,
               "last_ok": None, "last_error": ""},
        "security": {
            "users": [{"name": "admin", "role": "Master"}],
            "roles": {"Master": {"permissions": ["*"], "system": True}},
            "client_groups": {"Linux-Servers": ["web01"], "DB-Servers": ["db01"]},
            "associations": [],
            "access_checks": [],
        },
        "alerts": {"smtp": {"server": "smtp.corp.local", "port": 587, "tls": "starttls", "sender": "commvault@corp.local",
                            "relay_port": 587, "relay_tls": "starttls", "tested_ok": True},
                   "rules": [], "log": []},
        "throttle": [], "aux_window_h": 8,
        "index": {},
        "restores": [],
        "ev": [],
    }


def ensure(state: dict) -> dict:
    if "cvx" not in state:
        state["cvx"] = seed()
    return state["cvx"]


def cvx(state: dict) -> dict:
    return state.get("cvx") or {}


# ── clock ───────────────────────────────────────────────────────────────────

def sim_now(state: dict) -> float:
    return time.time() + float(cvx(state).get("clock", {}).get("offset_s") or 0.0)


def sim_hour(state: dict) -> int:
    return int(cvx(state).get("clock", {}).get("hour", 10)) % 24


def _hour_in(start: int, end: int, hour: int) -> bool:
    start, end = int(start) % 24, int(end) % 24
    if start == end:
        return False
    return start <= hour < end if start < end else (hour >= start or hour < end)


# ── helpers over the engine state ───────────────────────────────────────────

def _client(state: dict, name: str) -> dict | None:
    return next((c for c in state.get("clients", []) if c.get("name") == name), None)


def _policy(state: dict, name: str) -> dict | None:
    return next((p for p in state.get("storage_policies", []) if p.get("name") == name), None)


def _library(state: dict, name: str) -> dict | None:
    return next((l for l in state.get("libraries", []) if l.get("name") == name), None)


def _ma_status(state: dict, name: str) -> str:
    ma = cvx(state).get("ma", {}).get(name, {})
    if ma.get("hw_down") or ma.get("services") != "running":
        return "offline"
    row = next((m for m in state.get("media_agents", []) if m.get("name") == name), None)
    return (row or {}).get("status", "online")


def _ddb(state: dict, name: str) -> dict | None:
    return next((d for d in cvx(state).get("ddbs", []) if d.get("name") == name), None)


def _fw_blocks(net: dict, port: int) -> bool:
    if not net.get("fw_enabled", True):
        return False
    rule = next((r for r in net.get("fw", []) if int(r.get("port", -1)) == port), None)
    return rule is None or rule.get("action") != "allow"


def ddb_free_pct(d: dict) -> float:
    cap = float(d.get("capacity_gb") or 1)
    return round(100.0 * (cap - float(d.get("used_gb") or 0)) / cap, 1)


def add_event(state: dict, message: str, severity: str = "info") -> None:
    from . import commvault_engine as eng
    eng._event(state, message, severity)


def note(state: dict, tag: str) -> None:
    ev = ensure(state).setdefault("ev", [])
    if tag not in ev:
        ev.append(tag)


# ── derived status ──────────────────────────────────────────────────────────

def client_unreachable(state: dict, name: str) -> str:
    """Why the CommServe cannot talk to a client ('' = it can). Only clients the lab manages are evaluated."""
    net = cvx(state).get("net", {}).get(name)
    if not net or not net.get("managed"):
        return ""
    if net.get("services") != "running":
        return f"Commvault services (cvd) are not running on {name}"
    if _fw_blocks(net, CLIENT_PORT):
        via = net.get("route") or "direct"
        if via != "direct":
            if _ma_status(state, via) != "online":
                return f"proxy MediaAgent {via} is offline, so {name} cannot be reached"
            return ""
        return (f"cannot reach {name} on port {CLIENT_PORT}: the host firewall drops it "
                "(open the port, or route the client through a proxy)")
    return ""


def refresh(state: dict) -> None:
    """Derive client and MediaAgent status from the configuration (idempotent; called on every read)."""
    x = cvx(state)
    if not x:
        return
    for client in state.get("clients", []):
        net = x.get("net", {}).get(client.get("name"))
        if not net or not net.get("managed"):
            continue
        why = client_unreachable(state, client["name"])
        client["net_reason"] = why
        client["status"] = "offline" if why else "online"
    for row in state.get("media_agents", []):
        ma = x.get("ma", {}).get(row.get("name"))
        if ma is None:
            continue
        if ma.get("hw_down") or ma.get("services") != "running":
            row["status"] = "offline"
        elif row.get("status") == "offline":
            row["status"] = "online"
    for lib in state.get("libraries", []):
        paths = [m for m in x.get("mount_paths", []) if m.get("library") == lib.get("name")]
        lib["mount_paths"] = [dict(m) for m in paths]
        cred = x.get("cloud", {}).get(lib.get("name"))
        if cred is not None:
            lib["credential_valid"] = bool(cred.get("valid"))


# ── blockers ────────────────────────────────────────────────────────────────

def window_block(state: dict, operation: str, client: str) -> str:
    hour = sim_hour(state)
    for w in cvx(state).get("op_windows", []):
        if not w.get("enabled") or operation not in (w.get("operations") or []):
            continue
        scope = w.get("scope") or "commcell"
        if scope != "commcell" and scope != client:
            continue
        if _hour_in(w.get("start", 0), w.get("end", 0), hour):
            return (f"Operation window '{w['name']}' ({int(w['start']):02d}:00-{int(w['end']):02d}:00) blocks {operation} "
                    f"jobs at {hour:02d}:00")
    return ""


def activity_block(state: dict, operation: str, client: str) -> str:
    act = cvx(state).get("activity", {})
    if not act.get("commcell", {}).get(operation, True):
        return f"{operation.capitalize()} activity is disabled for the CommCell"
    if not act.get("clients", {}).get(client, {}).get(operation, True):
        return f"{operation.capitalize()} activity is disabled for client {client}"
    return ""


def library_of(state: dict, policy_name: str) -> dict | None:
    pol = _policy(state, policy_name or "")
    return _library(state, (pol or {}).get("library") or "")


def datapath_block(state: dict, library: dict | None) -> tuple[str, str]:
    """Returns (kind, reason): kind '' | 'wait' | 'fail'."""
    if not library:
        return "", ""
    x = cvx(state)
    name = library["name"]
    cred = x.get("cloud", {}).get(name)
    if cred is not None and not cred.get("valid"):
        return "fail", f"Cloud storage authentication failed for library {name}: the access credentials have expired"
    lp = x.get("library_paths", {}).get(name) or {}
    accessible = list(lp.get("accessible_from") or ([library.get("media_agent")] if library.get("media_agent") else []))
    preferred = library.get("media_agent")
    if accessible:
        online = [m for m in accessible if _ma_status(state, m) == "online"]
        if not online:
            return "wait", f"MediaAgent {', '.join(accessible)} offline: library {name} has no available data path"
        if preferred and preferred not in online:
            if not lp.get("failover"):
                return "wait", (f"MediaAgent {preferred} is offline and data path failover is disabled for {name} "
                                f"(alternate path: {', '.join(online)})")
    mps = [m for m in x.get("mount_paths", []) if m.get("library") == name]
    if mps and not any(m.get("write") for m in mps):
        return "wait", f"No mount path of library {name} is enabled for writing"
    return "", ""


def ddb_block(state: dict, policy_name: str) -> tuple[str, str]:
    x = cvx(state)
    ddb_name = x.get("dedup", {}).get(policy_name or "")
    if not ddb_name:
        return "", ""
    d = _ddb(state, ddb_name)
    if not d:
        return "", ""
    if d.get("status") != "online":
        return "fail", f"Deduplication database {d['name']} is {d.get('status')}: reconstruct it before jobs can use the copy"
    if _ma_status(state, d.get("ma") or "") != "online":
        return "wait", f"MediaAgent {d.get('ma')} hosting {d['name']} is offline"
    if ddb_free_pct(d) < 10.0:
        return "wait", (f"DDB volume {d.get('volume')} of {d['name']} has {ddb_free_pct(d):.0f}% free (below the 10% "
                        "safety threshold): new deduplicated data is held")
    return "", ""


def launch_check(state: dict, client: str, policy_name: str) -> tuple[str, str]:
    """Checked when a backup is launched: ('fail', why) makes the job fail at once, ('wait', why) is re-evaluated by blocker()."""
    if not cvx(state):
        return "", ""
    why = client_unreachable(state, client)
    if why:
        return "fail", f"Failed to connect to client {client}: {why}"
    kind, reason = ddb_block(state, policy_name)
    if kind == "fail":
        return kind, reason
    kind, reason = datapath_block(state, library_of(state, policy_name))
    if kind == "fail":
        return kind, reason
    return "", ""


def blocker(state: dict, job: dict) -> str:
    """Why an unfinished job holds in 'waiting' ('' = nothing blocks it). Evaluated on every poll."""
    x = cvx(state)
    if not x or job.get("kind") not in ("backup", "aux_copy"):
        return ""
    if job.get("kind") == "aux_copy":
        return ""
    client = (job.get("subclient") or "").split("(")[-1].rstrip(")")
    for fn in (lambda: activity_block(state, "backup", client), lambda: window_block(state, "backup", client)):
        why = fn()
        if why:
            return why
    kind, why = ddb_block(state, job.get("policy") or "")
    if kind == "wait":
        return why
    kind, why = datapath_block(state, library_of(state, job.get("policy") or ""))
    if kind == "wait":
        return why
    return ""


def fail_reason(state: dict, job: dict) -> str:
    """A reason an in-flight job must now FAIL (credentials expire, DDB goes offline, client unreachable)."""
    if not cvx(state) or job.get("kind") != "backup":
        return ""
    client = (job.get("subclient") or "").split("(")[-1].rstrip(")")
    why = client_unreachable(state, client)
    if why:
        return f"Failed to connect to client {client}: {why}"
    kind, why = ddb_block(state, job.get("policy") or "")
    if kind == "fail":
        return why
    kind, why = datapath_block(state, library_of(state, job.get("policy") or ""))
    return why if kind == "fail" else ""


def aux_check(state: dict, aux: dict) -> tuple[str, str]:
    """Pre-flight of an auxiliary copy: ('fail', why) | ('wait', why) | ('', '')."""
    x = cvx(state)
    if not x:
        return "", ""
    lib = _library(state, aux.get("dest_library") or "")
    kind, why = datapath_block(state, lib)
    if kind:
        return kind, why
    src = library_of(state, aux.get("source_policy") or "")
    if src:
        kind, why = datapath_block(state, src)
        if kind:
            return kind, why
    backlog = aux_backlog_gb(state, aux)
    for rule in x.get("throttle", []):
        if rule.get("to") != aux.get("dest_library"):
            continue
        mbps = float(rule.get("mbps") or 0)
        if mbps <= 0:
            continue
        hours = backlog * 8000.0 / mbps / 3600.0
        window = float(x.get("aux_window_h") or 8)
        if hours > window:
            return "fail", (f"Auxiliary copy {aux['name']} would not finish inside its {window:.0f} h copy window: "
                            f"{backlog:.0f} GB at the {mbps:g} Mbps throttle '{rule.get('name')}' needs {hours:.1f} h")
    return "", ""


def copy_label(aux: dict) -> str:
    return aux["name"] if aux.get("select") in ("monthly_full", "weekly_full") else (aux.get("dest_library") or aux["name"])


def copy_retention_days(state: dict, copy_name: str) -> int | None:
    """Retention of a selective copy, which can exceed the primary copy's (extended retention)."""
    aux = next((a for a in state.get("aux_copies", []) if a.get("name") == copy_name and a.get("retention_days")), None)
    return int(aux["retention_days"]) if aux else None


def aux_backlog_gb(state: dict, aux: dict) -> float:
    label = copy_label(aux)
    total = 0.0
    for p in state.get("recovery_points", []):
        if p.get("policy") == aux.get("source_policy") and label not in (p.get("copies") or []):
            total += float(p.get("size_gb") or 5.0)
    return total


# ── data aging ──────────────────────────────────────────────────────────────

def run_data_aging(state: dict) -> dict:
    """Prune recovery points past retention, except those still needed: not yet copied to a required copy, or on hold."""
    from . import commvault_engine as eng
    x = ensure(state)
    kept: list[dict] = []
    removed = 0
    freed = 0.0
    log = []
    for p in state.get("recovery_points", []):
        if not all(eng._is_expired(state, p, c) for c in (p.get("copies") or ["primary"])):
            kept.append(p)
            continue
        if p.get("hold"):
            log.append(f"{p['id']}: retained, {p['hold']}")
            kept.append(p)
            continue
        need = [c for c in x.get("required_copies", {}).get(p.get("policy"), []) if c not in (p.get("copies") or [])]
        if need:
            log.append(f"{p['id']}: retained, not yet copied to {', '.join(need)}")
            kept.append(p)
            continue
        removed += 1
        size = float(p.get("size_gb") or 0)
        freed += size
        lib = library_of(state, p.get("policy") or "")
        if lib:
            lib["used_gb"] = round(max(0.0, float(lib.get("used_gb") or 0) - size), 1)
        ddb_name = x.get("dedup", {}).get(p.get("policy") or "")
        d = _ddb(state, ddb_name) if ddb_name else None
        if d:
            d["used_gb"] = round(max(0.0, float(d.get("used_gb") or 0) - size * 0.02), 1)
        log.append(f"{p['id']}: aged ({size:g} GB freed)")
    state["recovery_points"] = kept
    if any("not yet copied" in line for line in log):
        note(state, "aging_blocked_seen")
    x["aging"] = {"last_run": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "log": log[:60],
                  "removed": removed, "freed_gb": round(freed, 1)}
    add_event(state, f"Data aging removed {removed} job(s), {freed:g} GB freed; "
                     f"{sum(1 for line in log if 'retained' in line)} retained", "info" if removed else "warning")
    return {"ok": True, "message": f"Data aging finished: {removed} job(s) aged, {freed:g} GB freed", "removed": removed}


# ── scheduling and clock ────────────────────────────────────────────────────

def advance_time(state: dict, hours: int) -> dict:
    x = ensure(state)
    hours = int(hours)
    if hours < 1 or hours > 72:
        return {"ok": False, "error": "hours must be between 1 and 72"}
    clock = x["clock"]
    started = clock["hour"]
    for step in range(1, hours + 1):
        clock["hour"] = (started + step) % 24
        clock["offset_s"] = float(clock.get("offset_s") or 0) + HOUR
        _run_due_schedules(state, clock["hour"])
        _grow_sql_logs(state)
    add_event(state, f"Simulated time advanced {hours} h: it is now {clock['hour']:02d}:00 on the CommServe", "info")
    return {"ok": True, "message": f"Simulated clock advanced {hours} h (now {clock['hour']:02d}:00)"}


def _cron_matches(cron: str, hour: int) -> bool:
    """Hour field of a five-field cron string: N, *, */N or a comma list."""
    parts = (cron or "").split()
    if len(parts) < 2:
        return False
    field = parts[1]
    if field == "*":
        return True
    if field.startswith("*/") and field[2:].isdigit() and int(field[2:]) > 0:
        return hour % int(field[2:]) == 0
    return any(tok.isdigit() and int(tok) % 24 == hour for tok in field.split(","))


def _run_due_schedules(state: dict, hour: int) -> None:
    from . import commvault_engine as eng
    for sch in state.get("schedules", []):
        if not sch.get("enabled") or not _cron_matches(sch.get("cron"), hour):
            continue
        client = sch.get("client") or ""
        if not _client(state, client):
            continue
        sub = next((s for s in state.get("subclients", []) if s.get("client") == client), None)
        if not sub or sub.get("enabled") is False:
            continue
        eng_state_launch(state, client, sub.get("policy") or sch.get("policy") or "", sch.get("type") or "Incremental",
                         origin=f"schedule {sch['name']}")


def eng_state_launch(state: dict, client: str, policy: str, job_type: str, origin: str = "") -> dict:
    """Create a backup job for a Static client the way run_backup does (schedules and SQL use this)."""
    from . import commvault_engine as eng
    kind, why = launch_check(state, client, policy)
    job = eng._make_job(state, kind="backup", subclient=f"default ({client})", policy=policy, job_type=job_type,
                        will_fail=(kind == "fail"))
    if origin:
        job["origin"] = origin
    if kind == "fail":
        job["fail_reason"] = why
    else:
        job["pending_point"] = {"client": client, "policy": policy, "corrupt": False, "incomplete": False}
    state.setdefault("jobs", []).insert(0, job)
    add_event(state, f"Backup job {job['id']} started for {client}" + (f" by {origin}" if origin else ""), "info")
    return job


# ── SQL agent ───────────────────────────────────────────────────────────────

def _grow_sql_logs(state: dict) -> None:
    for db in cvx(state).get("sql", []):
        if db.get("recovery_model") != "FULL":
            continue
        db["log_used_pct"] = min(100.0, float(db.get("log_used_pct") or 0) + float(db.get("log_growth_pct_per_h") or 0))
        db["log_disk_free_gb"] = round(max(0.0, float(db.get("log_disk_free_gb") or 0) - float(db.get("log_growth_pct_per_h") or 0) * 0.05), 2)
        db["state"] = "read-only (transaction log full)" if db["log_used_pct"] >= 100 else "online"


def sql_backup(state: dict, payload: dict) -> dict:
    x = ensure(state)
    db = next((d for d in x.get("sql", []) if d.get("db") == payload.get("db")), None)
    if not db:
        return {"ok": False, "error": f"Database '{payload.get('db')}' is not in the SQL instance inventory"}
    kind = str(payload.get("type") or "full").lower()
    if kind not in ("full", "log"):
        return {"ok": False, "error": "type must be full or log"}
    client = db["client"]
    if kind == "log":
        if db.get("recovery_model") != "FULL":
            return {"ok": False, "error": f"Log backups need the FULL recovery model ({db['db']} is {db.get('recovery_model')})"}
        if not db.get("chain_ok"):
            msg = f"Cannot back up the log of {db['db']}: there is no full backup to anchor the log chain; run a full backup first"
            add_event(state, msg, "error")
            return {"ok": False, "error": msg}
    job = eng_state_launch(state, client, db.get("policy") or "Gold-Retention-30d", "Full" if kind == "full" else "Incremental",
                           origin=f"SQL {kind} backup of {db['db']}")
    job["sql"] = {"db": db["db"], "type": kind}
    job["subclient"] = f"{db['db']} ({client})"
    return {"ok": True, "message": f"SQL {kind} backup of {db['db']} started", "job_id": job["id"]}


def on_backup_complete(state: dict, job: dict, point: dict) -> None:
    x = cvx(state)
    if not x:
        return
    point["size_gb"] = float(job.get("size_gb") or 0)
    spec = job.get("sql") or {}
    for db in x.get("sql", []):
        if db.get("db") == spec.get("db"):
            now = sim_now(state)
            if spec.get("type") == "full":
                db["last_full_ts"], db["chain_ok"] = now, True
            else:
                db["last_log_ts"] = now
                db["log_used_pct"] = 4.0
                db["log_disk_free_gb"] = max(float(db.get("log_disk_free_gb") or 0), 40.0)
                db["state"] = "online"
    ddb_name = x.get("dedup", {}).get(job.get("policy") or "")
    d = _ddb(state, ddb_name) if ddb_name else None
    if d:
        d["used_gb"] = round(float(d.get("used_gb") or 0) + float(job.get("size_gb") or 0) * 0.05, 1)


# ── SLA ─────────────────────────────────────────────────────────────────────

def plan_of(state: dict, client: str) -> dict | None:
    return next((p for p in cvx(state).get("plans", []) if client in (p.get("subclients") or [])), None)


def sla_rows(state: dict) -> list[dict]:
    x = cvx(state)
    now = sim_now(state)
    rows = []
    for name in x.get("sla_scope", []):
        plan = plan_of(state, name)
        last = None
        for j in state.get("jobs", []):
            if j.get("kind") == "backup" and j.get("status") == "completed" and j.get("subclient", "").endswith(f"({name})"):
                ts = float(j.get("sim_ts") or j.get("started_ts") or 0)
                last = ts if last is None else max(last, ts)
        sch = next((s for s in state.get("schedules", []) if s.get("client") == name), None)
        if not plan:
            status, why = "Not protected", "no plan is associated with this server"
        elif last is None or (now - last) > float(plan["rpo_hours"]) * HOUR:
            status, why = "Missed", f"no completed backup in the last {plan['rpo_hours']} h"
        else:
            status, why = "Met", "backed up inside the RPO"
        rows.append({"client": name, "plan": plan["name"] if plan else "", "rpo_hours": plan["rpo_hours"] if plan else None,
                     "last_backup_h_ago": None if last is None else round((now - last) / HOUR, 1),
                     "schedule": (sch or {}).get("name", ""), "schedule_enabled": bool((sch or {}).get("enabled")),
                     "status": status, "why": why})
    return rows


# ── security ────────────────────────────────────────────────────────────────

def user_can(state: dict, user: str, permission: str, client: str) -> bool:
    sec = cvx(state).get("security", {})
    for a in sec.get("associations", []):
        if a.get("user") != user:
            continue
        ent = a.get("entity") or {}
        covered = (ent.get("type") == "client" and ent.get("name") == client) or (
            ent.get("type") == "client_group" and client in sec.get("client_groups", {}).get(ent.get("name"), []))
        if ent.get("type") == "commcell":
            covered = True
        if not covered:
            continue
        perms = sec.get("roles", {}).get(a.get("role"), {}).get("permissions") or []
        if "*" in perms or permission in perms:
            return True
    return False


# ── alerts ──────────────────────────────────────────────────────────────────

def _valid_email(addr: str) -> bool:
    local, _, domain = (addr or "").partition("@")
    return bool(local) and domain.endswith((".local", ".com", ".org", ".net")) and "." in domain


def sweep_alerts(state: dict) -> None:
    x = cvx(state)
    if not x:
        return
    al = x.get("alerts", {})
    for job in state.get("jobs", []):
        if job.get("status") != "failed" or job.get("alerted"):
            continue
        job["alerted"] = True
        for rule in al.get("rules", []):
            if not rule.get("enabled") or rule.get("criteria") != "Job Failed":
                continue
            smtp = al.get("smtp", {})
            for addr in rule.get("recipients", []):
                if not smtp.get("tested_ok"):
                    status = f"not delivered: mail server {smtp.get('server')}:{smtp.get('port')} is not working"
                elif not _valid_email(addr):
                    status = "not delivered: recipient address is invalid"
                else:
                    status = "delivered"
                al.setdefault("log", []).insert(0, {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                                    "alert": rule["name"], "job": job.get("id"), "to": addr, "status": status})
        al["log"] = al.get("log", [])[:100]


def smtp_ok(smtp: dict) -> tuple[bool, str]:
    if int(smtp.get("port") or 0) != int(smtp.get("relay_port") or 587):
        return False, f"connection to {smtp.get('server')}:{smtp.get('port')} refused (the relay listens on {smtp.get('relay_port')})"
    if str(smtp.get("tls") or "none") != str(smtp.get("relay_tls") or "starttls"):
        return False, f"{smtp.get('server')} requires {smtp.get('relay_tls')} (configured: {smtp.get('tls')})"
    if not _valid_email(smtp.get("sender") or ""):
        return False, "the sender address is not valid"
    return True, f"test message accepted by {smtp.get('server')}:{smtp.get('port')}"


# ── actions ─────────────────────────────────────────────────────────────────

def _bad(msg: str) -> dict:
    return {"ok": False, "error": msg}


def _int(payload: dict, key: str, lo: int, hi: int):
    try:
        v = int(payload.get(key))
    except (TypeError, ValueError):
        return None, _bad(f"{key} must be a whole number")
    if v < lo or v > hi:
        return None, _bad(f"{key} must be between {lo} and {hi}")
    return v, None


def apply(state: dict, action: str, payload: dict) -> dict | None:
    """Handle the operations actions. Returns None for an action that is not ours. The caller saves the state."""
    handler = ACTIONS.get(action)
    if handler is None:
        return None
    ensure(state)
    try:
        res = handler(state, payload)
    except (KeyError, TypeError, ValueError) as exc:
        return _bad(f"invalid request ({exc.__class__.__name__})")
    refresh(state)
    return res


def _a_set_activity(state, p):
    scope, op = p.get("scope") or "commcell", p.get("operation") or "backup"
    if op not in ("backup", "restore"):
        return _bad("operation must be backup or restore")
    enabled = bool(p.get("enabled"))
    act = cvx(state)["activity"]
    if scope == "commcell":
        act["commcell"][op] = enabled
    else:
        if not _client(state, p.get("client") or ""):
            return _bad(f"Client '{p.get('client')}' not found")
        act["clients"].setdefault(p["client"], {})[op] = enabled
    add_event(state, f"{op.capitalize()} activity {'enabled' if enabled else 'disabled'} for "
                     f"{'the CommCell' if scope == 'commcell' else 'client ' + p['client']}", "info")
    return {"ok": True, "message": f"{op.capitalize()} activity {'enabled' if enabled else 'disabled'}"}


def _a_op_window_update(state, p):
    w = next((w for w in cvx(state)["op_windows"] if w["id"] == p.get("id")), None)
    if not w:
        return _bad(f"Operation window '{p.get('id')}' not found")
    for key in ("start", "end"):
        if key in p:
            v, err = _int(p, key, 0, 23)
            if err:
                return err
            w[key] = v
    if "enabled" in p:
        w["enabled"] = bool(p["enabled"])
    add_event(state, f"Operation window {w['name']} changed to {int(w['start']):02d}:00-{int(w['end']):02d}:00"
                     f"{'' if w['enabled'] else ' (disabled)'}", "info")
    return {"ok": True, "message": f"Operation window {w['name']} updated"}


def _a_op_window_delete(state, p):
    wins = cvx(state)["op_windows"]
    w = next((w for w in wins if w["id"] == p.get("id")), None)
    if not w:
        return _bad(f"Operation window '{p.get('id')}' not found")
    wins.remove(w)
    add_event(state, f"Operation window {w['name']} deleted", "warning")
    return {"ok": True, "message": f"Operation window {w['name']} deleted"}


def _a_op_window_create(state, p):
    start, err = _int(p, "start", 0, 23)
    if err:
        return err
    end, err = _int(p, "end", 0, 23)
    if err:
        return err
    wins = cvx(state)["op_windows"]
    wid = f"ow{max([int(w['id'][2:]) for w in wins] or [0]) + 1}"
    wins.append({"id": wid, "name": str(p.get("name") or wid)[:40], "scope": p.get("scope") or "commcell",
                 "operations": ["backup"], "start": start, "end": end, "enabled": True})
    add_event(state, f"Operation window {p.get('name') or wid} created", "info")
    return {"ok": True, "message": "Operation window created", "id": wid}


def _a_advance_time(state, p):
    return advance_time(state, p.get("hours"))


def _net(state, p):
    name = p.get("client") or ""
    net = cvx(state)["net"].get(name)
    if not net:
        return None, _bad(f"Client '{name}' has no managed network configuration")
    return net, None


def _a_client_firewall(state, p):
    net, err = _net(state, p)
    if err:
        return err
    port = p.get("port")
    action = p.get("rule")
    if action not in ("allow", "block"):
        return _bad("rule must be allow or block")
    port, err = _int({"port": port}, "port", 1, 65535)
    if err:
        return err
    rule = next((r for r in net["fw"] if int(r["port"]) == port), None)
    if rule:
        rule["action"] = action
    else:
        net["fw"].append({"port": port, "action": action})
    add_event(state, f"Host firewall on {p['client']}: port {port} {action}", "info")
    return {"ok": True, "message": f"Port {port} set to {action} on {p['client']}"}


def _a_client_firewall_power(state, p):
    net, err = _net(state, p)
    if err:
        return err
    net["fw_enabled"] = bool(p.get("enabled"))
    add_event(state, f"Host firewall on {p['client']} {'enabled' if net['fw_enabled'] else 'DISABLED'}",
              "info" if net["fw_enabled"] else "warning")
    return {"ok": True, "message": f"Host firewall {'enabled' if net['fw_enabled'] else 'disabled'}"}


def _a_client_route(state, p):
    net, err = _net(state, p)
    if err:
        return err
    via = p.get("via") or "direct"
    if via != "direct" and via not in cvx(state)["ma"]:
        return _bad(f"'{via}' is not a MediaAgent that can proxy")
    net["route"] = via
    add_event(state, f"Network route for {p['client']} set to {via}", "info")
    return {"ok": True, "message": f"{p['client']} now connects {'directly' if via == 'direct' else 'through ' + via}"}


def _a_client_services(state, p):
    net, err = _net(state, p)
    if err:
        return err
    op = p.get("op")
    if op not in ("start", "stop", "restart"):
        return _bad("op must be start, stop or restart")
    net["services"] = "stopped" if op == "stop" else "running"
    add_event(state, f"Commvault services {op} on {p['client']}", "info")
    return {"ok": True, "message": f"Services {op} on {p['client']}"}


def _a_ma_services(state, p):
    name = p.get("name") or ""
    ma = cvx(state)["ma"].get(name)
    if not ma:
        return _bad(f"MediaAgent '{name}' not found")
    op = p.get("op")
    if op not in ("start", "stop", "restart"):
        return _bad("op must be start, stop or restart")
    if op != "stop" and ma.get("hw_down"):
        msg = f"Cannot reach host of {name}: the server does not answer (hardware or power failure); services cannot be started remotely"
        add_event(state, msg, "error")
        return _bad(msg)
    was_running = ma.get("services") == "running"
    ma["services"] = "stopped" if op == "stop" else "running"
    if op == "restart" or (op == "start" and not was_running):
        ma["boot_epoch"] = int(ma.get("boot_epoch") or 1) + 1
        ma["boot_ts"] = sim_now(state)
        restarted = _restart_inflight(state, lambda j: (library_of(state, j.get("policy") or "") or {}).get("media_agent") == name)
        add_event(state, f"MediaAgent services {op} on {name}: uptime restarted (boot {ma['boot_epoch']})"
                         + (f"; {restarted} running job(s) went pending and restart" if restarted else ""), "info")
    else:
        add_event(state, f"MediaAgent services {op} on {name}", "info")
    return {"ok": True, "message": f"MediaAgent {name}: services {op}"}


def _restart_inflight(state: dict, match) -> int:
    """Jobs in flight lose their data stream when a component restarts: they go pending and start over (job restartability)."""
    n = 0
    for j in state.get("jobs", []):
        if j.get("status") in ("pending", "running") and match(j):
            j["status"], j["progress"], j["started_ts"] = "pending", 0, time.time()
            j["restarts"] = int(j.get("restarts") or 0) + 1
            n += 1
    return n


def _a_commserve_restart(state, p):
    cs = cvx(state)["commserve"]
    cs["boot_epoch"] = int(cs.get("boot_epoch") or 1) + 1
    cs["boot_ts"] = sim_now(state)
    restarted = _restart_inflight(state, lambda j: True)
    state["session"] = {"logged_in": False, "user": ""}
    add_event(state, f"CommServe services restarted: uptime restarted (boot {cs['boot_epoch']}); Command Center sessions were closed"
                     + (f"; {restarted} job(s) went pending and restart" if restarted else ""), "warning")
    return {"ok": True, "message": "CommServe services restarted. Sign in to Command Center again.", "restarted_jobs": restarted}


def _a_ddb_expand(state, p):
    d = _ddb(state, p.get("name") or "")
    if not d:
        return _bad(f"Deduplication database '{p.get('name')}' not found")
    add, err = _int(p, "add_gb", 1, 5000)
    if err:
        return err
    limit = d.get("max_gb")
    if limit and int(d["capacity_gb"]) + add > int(limit):
        msg = f"The LUN under {d['volume']} can only be extended to {limit} GB (requested {int(d['capacity_gb']) + add} GB)"
        add_event(state, msg, "error")
        return _bad(msg)
    d["capacity_gb"] = int(d["capacity_gb"]) + add
    add_event(state, f"DDB volume {d['volume']} of {d['name']} extended by {add} GB", "success")
    return {"ok": True, "message": f"{d['name']} volume extended to {d['capacity_gb']} GB"}


def _a_ddb_recover(state, p):
    d = _ddb(state, p.get("name") or "")
    if not d:
        return _bad(f"Deduplication database '{p.get('name')}' not found")
    if d["status"] == "online":
        return _bad(f"{d['name']} is already online")
    if _ma_status(state, d.get("ma") or "") != "online":
        msg = f"Cannot reconstruct {d['name']}: its MediaAgent {d.get('ma')} is offline"
        add_event(state, msg, "error")
        return _bad(msg)
    d.update(status="online", recovered=True)
    add_event(state, f"DDB {d['name']} reconstructed from its last good snapshot; jobs may use it again", "success")
    return {"ok": True, "message": f"{d['name']} reconstructed and online"}


def _a_ddb_seal(state, p):
    d = _ddb(state, p.get("name") or "")
    if not d:
        return _bad(f"Deduplication database '{p.get('name')}' not found")
    d.update(status="online", sealed=True, generation=int(d.get("generation") or 1) + 1)
    d["used_gb"] = 2.0
    for lib in state.get("libraries", []):
        if lib.get("name") == (library_of(state, d.get("policy") or "") or {}).get("name"):
            lib["rebaseline_penalty_gb"] = round(float(lib.get("capacity_gb") or 0) * 0.15, 1)
    add_event(state, f"DDB {d['name']} sealed: a new deduplication store starts and every client re-sends a full baseline", "warning")
    return {"ok": True, "message": f"{d['name']} sealed (new store generation {d['generation']})"}


def _a_mount_path_write(state, p):
    mp = next((m for m in cvx(state)["mount_paths"] if m["library"] == p.get("library") and m["path"] == p.get("path")), None)
    if not mp:
        return _bad(f"Mount path '{p.get('path')}' not found on library '{p.get('library')}'")
    mp["write"] = bool(p.get("enabled"))
    add_event(state, f"Mount path {mp['path']} {'enabled' if mp['write'] else 'disabled'} for writing", "info")
    return {"ok": True, "message": f"Mount path {mp['path']} {'enabled' if mp['write'] else 'disabled'} for write"}


def _a_library_share_path(state, p):
    lp = cvx(state)["library_paths"].get(p.get("library") or "")
    if lp is None:
        return _bad(f"Library '{p.get('library')}' not found")
    ma = p.get("ma") or ""
    if ma not in cvx(state)["ma"]:
        return _bad(f"MediaAgent '{ma}' not found")
    if ma not in lp["accessible_from"]:
        lp["accessible_from"].append(ma)
    add_event(state, f"Library {p['library']} mount path shared with MediaAgent {ma}", "success")
    return {"ok": True, "message": f"{ma} can now reach library {p['library']}"}


def _a_library_failover(state, p):
    lp = cvx(state)["library_paths"].get(p.get("library") or "")
    if lp is None:
        return _bad(f"Library '{p.get('library')}' not found")
    lp["failover"] = bool(p.get("enabled"))
    add_event(state, f"Data path failover {'enabled' if lp['failover'] else 'disabled'} for {p['library']}", "info")
    return {"ok": True, "message": f"Data path failover {'enabled' if lp['failover'] else 'disabled'}"}


def _a_library_credentials(state, p):
    lib = p.get("library") or ""
    cred = cvx(state)["cloud"].get(lib)
    if cred is None:
        return _bad(f"Library '{lib}' is not a cloud library")
    key, secret = str(p.get("key_id") or "").strip(), str(p.get("secret") or "")
    if len(key) < 12 or len(secret) < 8:
        return _bad("Enter the access key ID (12+ characters) and the secret (8+ characters)")
    if key == cred.get("key_id") and not cred.get("valid"):
        return _bad("Authentication failed: that key was revoked by the cloud provider")
    if key != cred.get("accepted_key", key):
        return _bad("Authentication failed: the cloud account rejected this key")
    cred.update(key_id=key, valid=True)
    add_event(state, f"Credentials of cloud library {lib} updated and verified", "success")
    return {"ok": True, "message": f"Credentials for {lib} verified"}


def _a_run_data_aging(state, p):
    return run_data_aging(state)


def _a_point_hold(state, p):
    pt = next((q for q in state.get("recovery_points", []) if q.get("id") == p.get("id")), None)
    if not pt:
        return _bad(f"Recovery point '{p.get('id')}' not found")
    pt["hold"] = str(p.get("reason") or "manual hold") if p.get("hold") else ""
    add_event(state, f"Recovery point {pt['id']} {'held' if pt['hold'] else 'released'}", "warning")
    return {"ok": True, "message": "Hold updated"}


def _a_sql_backup(state, p):
    return sql_backup(state, p)


def _a_sql_recovery_model(state, p):
    db = next((d for d in cvx(state)["sql"] if d.get("db") == p.get("db")), None)
    if not db:
        return _bad(f"Database '{p.get('db')}' not found")
    model = str(p.get("model") or "").upper()
    if model not in ("FULL", "SIMPLE", "BULK_LOGGED"):
        return _bad("model must be FULL, SIMPLE or BULK_LOGGED")
    if model != db["recovery_model"]:
        db["recovery_model"] = model
        db["chain_ok"] = False
        if model == "SIMPLE":
            db["log_used_pct"] = min(float(db.get("log_used_pct") or 0), 5.0)
    add_event(state, f"Recovery model of {db['db']} set to {model}", "warning" if model == "SIMPLE" else "info")
    return {"ok": True, "message": f"{db['db']} recovery model: {model}"}


def _a_plan_assign(state, p):
    x = cvx(state)
    plan = next((q for q in x["plans"] if q["name"] == p.get("plan")), None)
    if not plan:
        return _bad(f"Plan '{p.get('plan')}' not found")
    client = p.get("client") or ""
    if not _client(state, client):
        return _bad(f"Client '{client}' not found")
    for other in x["plans"]:
        if client in other["subclients"]:
            other["subclients"].remove(client)
    if p.get("unassign"):
        add_event(state, f"{client} removed from plan {plan['name']}", "warning")
        return {"ok": True, "message": f"{client} removed from {plan['name']}"}
    plan["subclients"].append(client)
    sub = next((s for s in state.get("subclients", []) if s.get("client") == client), None)
    if sub is not None:
        sub["policy"] = sub.get("policy") or "Gold-Retention-30d"
    add_event(state, f"{client} associated with plan {plan['name']}", "success")
    return {"ok": True, "message": f"{client} associated with {plan['name']}"}


def _a_plan_update(state, p):
    plan = next((q for q in cvx(state)["plans"] if q["name"] == p.get("plan")), None)
    if not plan:
        return _bad(f"Plan '{p.get('plan')}' not found")
    if "rpo_hours" in p:
        v, err = _int(p, "rpo_hours", 1, 168)
        if err:
            return err
        plan["rpo_hours"] = v
    add_event(state, f"Plan {plan['name']} updated (RPO {plan['rpo_hours']} h)", "info")
    return {"ok": True, "message": f"Plan {plan['name']} updated"}


def _a_subclient_enable(state, p):
    sub = next((s for s in state.get("subclients", []) if s.get("client") == p.get("client")), None)
    if not sub:
        return _bad(f"Client '{p.get('client')}' has no subclient")
    sub["enabled"] = bool(p.get("enabled", True))
    add_event(state, f"Subclient of {sub['client']} {'enabled' if sub['enabled'] else 'disabled'} for backup", "info")
    return {"ok": True, "message": "Subclient updated"}


def _a_dr_configure(state, p):
    dr = cvx(state)["dr"]
    if "export_path" in p:
        dr["export_path"] = str(p["export_path"]).strip()
    if "retain_days" in p:
        v, err = _int(p, "retain_days", 1, 365)
        if err:
            return err
        dr["retain_days"] = v
    if "schedule" in p:
        dr["schedule"] = str(p["schedule"]).strip()
    if "enabled" in p:
        dr["enabled"] = bool(p["enabled"])
    if "upload" in p:
        dr["upload"] = bool(p["upload"])
    add_event(state, "CommServe disaster recovery backup settings saved", "info")
    return {"ok": True, "message": "DR backup settings saved"}


def dr_path_problem(dr: dict) -> str:
    path = dr.get("export_path") or ""
    if not path.startswith("/"):
        return "the export location must be an absolute path"
    if path.startswith(("/opt/commvault", "/var/lib/commvault", "/var/log")):
        return f"{path} is on the same volume as the CommServe database; a DR set that dies with the server is useless"
    if not path.startswith(("/mnt/dr-share", "/backup/dr")):
        return f"{path} is not a mounted share or backup volume the CommServe can write to"
    return ""


def _a_dr_run(state, p):
    dr = cvx(state)["dr"]
    problem = dr_path_problem(dr)
    if problem:
        dr["last_error"] = f"DR backup failed validation: {problem}"
        add_event(state, dr["last_error"], "error")
        return _bad(dr["last_error"])
    dr.update(last_ok=sim_now(state), last_error="", last_path=dr["export_path"], last_size_mb=412)
    add_event(state, f"CommServe DR backup written to {dr['export_path']}", "success")
    return {"ok": True, "message": f"DR backup completed to {dr['export_path']}"}


def _a_assoc_add(state, p):
    sec = cvx(state)["security"]
    user, role = p.get("user") or "", p.get("role") or ""
    if user not in [u["name"] for u in sec["users"]]:
        return _bad(f"User '{user}' not found")
    if role not in sec["roles"]:
        return _bad(f"Role '{role}' not found")
    etype, ename = p.get("entity_type") or "", p.get("entity") or ""
    if etype == "client" and not _client(state, ename):
        return _bad(f"Client '{ename}' not found")
    if etype == "client_group" and ename not in sec["client_groups"]:
        return _bad(f"Client group '{ename}' not found")
    if etype not in ("client", "client_group", "commcell"):
        return _bad("entity_type must be client, client_group or commcell")
    rec = {"user": user, "role": role, "entity": {"type": etype, "name": ename}}
    if rec not in sec["associations"]:
        sec["associations"].append(rec)
    add_event(state, f"Security association added: {user} / {role} on {etype} {ename}", "info")
    return {"ok": True, "message": "Association added"}


def _a_assoc_remove(state, p):
    sec = cvx(state)["security"]
    before = len(sec["associations"])
    sec["associations"] = [a for a in sec["associations"] if not (
        a["user"] == p.get("user") and a["role"] == p.get("role")
        and a["entity"]["type"] == p.get("entity_type") and a["entity"]["name"] == (p.get("entity") or ""))]
    if len(sec["associations"]) == before:
        return _bad("No such association")
    return {"ok": True, "message": "Association removed"}


def _a_role_permission(state, p):
    sec = cvx(state)["security"]
    role = sec["roles"].get(p.get("role") or "")
    if role is None:
        return _bad(f"Role '{p.get('role')}' not found")
    if role.get("system"):
        return _bad("Built-in roles cannot be edited; create a custom role")
    perm = str(p.get("permission") or "")
    if perm not in PERMISSIONS:
        return _bad(f"Unknown permission '{perm}'")
    if p.get("grant", True):
        if perm not in role["permissions"]:
            role["permissions"].append(perm)
    else:
        role["permissions"] = [q for q in role["permissions"] if q != perm]
    add_event(state, f"Role {p['role']}: permission {perm} {'granted' if p.get('grant', True) else 'revoked'}", "info")
    return {"ok": True, "message": f"Role {p['role']} updated"}


PERMISSIONS = ["View", "Browse", "In Place Recover", "Out of Place Recover", "Backup", "Agent Management", "Delete", "Administrative Management"]


def _a_effective_access(state, p):
    user, client = p.get("user") or "", p.get("client") or ""
    sec = cvx(state)["security"]
    if user not in [u["name"] for u in sec["users"]]:
        return _bad(f"User '{user}' not found")
    if not _client(state, client):
        return _bad(f"Client '{client}' not found")
    perms = [q for q in PERMISSIONS if user_can(state, user, q, client)]
    sec["access_checks"].append({"user": user, "client": client, "permissions": perms})
    sec["access_checks"] = sec["access_checks"][-30:]
    return {"ok": True, "message": f"{user} on {client}: " + (", ".join(perms) if perms else "no access"), "permissions": perms}


def _a_smtp_configure(state, p):
    smtp = cvx(state)["alerts"]["smtp"]
    if "server" in p:
        smtp["server"] = str(p["server"]).strip()
    if "port" in p:
        v, err = _int(p, "port", 1, 65535)
        if err:
            return err
        smtp["port"] = v
    if "tls" in p:
        if p["tls"] not in ("none", "starttls", "ssl"):
            return _bad("tls must be none, starttls or ssl")
        smtp["tls"] = p["tls"]
    if "sender" in p:
        smtp["sender"] = str(p["sender"]).strip()
    smtp["tested_ok"] = False
    add_event(state, "Email server settings saved (send a test message to verify)", "info")
    return {"ok": True, "message": "Email server saved"}


def _a_smtp_test(state, p):
    smtp = cvx(state)["alerts"]["smtp"]
    ok, why = smtp_ok(smtp)
    smtp["tested_ok"] = ok
    smtp["last_test"] = why
    add_event(state, f"Email server test: {why}", "success" if ok else "error")
    if not ok:
        return _bad("Test failed: " + why)
    return {"ok": True, "message": "Test message sent: " + why, "delivered": True}


def _a_alert_update(state, p):
    rule = next((r for r in cvx(state)["alerts"]["rules"] if r["name"] == p.get("name")), None)
    if not rule:
        return _bad(f"Alert '{p.get('name')}' not found")
    if "recipients" in p:
        rec = [str(r).strip() for r in (p["recipients"] if isinstance(p["recipients"], list) else str(p["recipients"]).split(",")) if str(r).strip()]
        if not rec:
            return _bad("An alert needs at least one recipient")
        rule["recipients"] = rec
    if "enabled" in p:
        rule["enabled"] = bool(p["enabled"])
    add_event(state, f"Alert {rule['name']} updated", "info")
    return {"ok": True, "message": f"Alert {rule['name']} updated"}


def _a_throttle_set(state, p):
    rule = next((r for r in cvx(state)["throttle"] if r["id"] == p.get("id")), None)
    if not rule:
        return _bad(f"Throttle rule '{p.get('id')}' not found")
    mbps, err = _int(p, "mbps", 0, 10000)
    if err:
        return err
    rule["mbps"] = mbps
    add_event(state, f"Throttle rule {rule['name']} set to {mbps if mbps else 'unlimited'} Mbps", "info")
    return {"ok": True, "message": f"{rule['name']}: {mbps if mbps else 'unlimited'} Mbps"}


def _a_copy_create(state, p):
    pol = _policy(state, p.get("policy") or "")
    if not pol:
        return _bad(f"Storage policy '{p.get('policy')}' not found")
    name = str(p.get("name") or "").strip()
    if not name or any(a["name"] == name for a in state.get("aux_copies", [])):
        return _bad("Choose a new, unique copy name")
    lib = _library(state, p.get("library") or "")
    if not lib:
        return _bad(f"Library '{p.get('library')}' not found")
    select = p.get("select") or "all"
    if select not in ("all", "monthly_full", "weekly_full"):
        return _bad("select must be all, weekly_full or monthly_full")
    days, err = _int(p, "retention_days", 1, 3650)
    if err:
        return err
    state.setdefault("aux_copies", []).append({
        "id": f"ac{len(state.get('aux_copies', [])) + 1}", "name": name, "source_policy": pol["name"],
        "dest_library": lib["name"], "status": "idle", "select": select, "retention_days": days, "kind": "selective" if select != "all" else "synchronous"})
    add_event(state, f"Copy {name} created on {pol['name']} ({select}, {days} d on {lib['name']})", "success")
    return {"ok": True, "message": f"Copy {name} created"}


def selective_pick(state: dict, aux: dict) -> list[dict]:
    """The points a selective copy takes: every full for weekly_full, the first full of each calendar month for monthly_full."""
    pts = [p for p in state.get("recovery_points", []) if p.get("policy") == aux.get("source_policy") and p.get("type") == "Full"]
    if aux.get("select") == "monthly_full":
        seen, out = set(), []
        for p in sorted(pts, key=lambda q: float(q.get("created_ts") or 0)):
            month = time.strftime("%Y-%m", time.gmtime(float(p.get("created_ts") or 0)))
            if month not in seen:
                seen.add(month)
                out.append(p)
        return out
    return pts


def _a_index_rebuild(state, p):
    idx = cvx(state)["index"]
    name = p.get("client") or ""
    if name not in idx:
        return _bad(f"Client '{name}' has no browse index to rebuild")
    if idx[name] == "ok":
        return _bad(f"The index of {name} is already healthy")
    if client_unreachable(state, name):
        return _bad(f"Cannot rebuild the index: {client_unreachable(state, name)}")
    idx[name] = "ok"
    add_event(state, f"Index of {name} rebuilt from the backup data", "success")
    return {"ok": True, "message": f"Index of {name} rebuilt"}


ACTIONS = {
    "set_activity": _a_set_activity, "op_window_update": _a_op_window_update, "op_window_delete": _a_op_window_delete,
    "op_window_create": _a_op_window_create, "advance_time": _a_advance_time, "client_firewall": _a_client_firewall,
    "client_firewall_power": _a_client_firewall_power, "client_route": _a_client_route, "client_services": _a_client_services,
    "ma_services": _a_ma_services, "ddb_expand": _a_ddb_expand, "ddb_recover": _a_ddb_recover, "ddb_seal": _a_ddb_seal,
    "mount_path_write": _a_mount_path_write, "library_share_path": _a_library_share_path, "library_failover": _a_library_failover,
    "library_credentials": _a_library_credentials, "run_data_aging": _a_run_data_aging, "point_hold": _a_point_hold,
    "sql_backup": _a_sql_backup, "sql_recovery_model": _a_sql_recovery_model, "plan_assign": _a_plan_assign,
    "plan_update": _a_plan_update, "subclient_enable": _a_subclient_enable, "dr_configure": _a_dr_configure, "dr_run": _a_dr_run,
    "assoc_add": _a_assoc_add, "assoc_remove": _a_assoc_remove, "role_permission": _a_role_permission,
    "effective_access": _a_effective_access, "smtp_configure": _a_smtp_configure, "smtp_test": _a_smtp_test,
    "commserve_restart": _a_commserve_restart, "alert_update": _a_alert_update, "throttle_set": _a_throttle_set, "copy_create": _a_copy_create, "index_rebuild": _a_index_rebuild,
}

# Actions whose refusal is itself graded evidence: the lab keeps the result even when the engine says no.
PERSIST_ON_FAIL = {"ma_services", "ddb_recover", "dr_run", "smtp_test", "library_credentials", "sql_backup"}


def view(state: dict) -> dict:
    """The part of cvx the browser may see (nothing is withheld that a console would not show)."""
    x = copy.deepcopy(cvx(state))
    if not x:
        return {}
    x["sla"] = sla_rows(state)
    now = sim_now(state)
    for name, ma in x.get("ma", {}).items():
        ma["uptime_h"] = round(max(0.0, now - float(ma.get("boot_ts") or now)) / HOUR, 1) if ma.get("services") == "running" and not ma.get("hw_down") else 0
    cs = x.get("commserve", {})
    cs["uptime_h"] = round(max(0.0, now - float(cs.get("boot_ts") or now)) / HOUR, 1)
    x["permissions"] = PERMISSIONS
    for ddb in x.get("ddbs", []):
        ddb["free_pct"] = ddb_free_pct(ddb)
    return x
