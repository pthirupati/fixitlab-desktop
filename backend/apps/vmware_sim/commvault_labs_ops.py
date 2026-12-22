"""Graded Commvault operations labs (18): faults in the CommCell configuration, graded on the engine state.

Registered under exact slugs in `LABS` (a `graded_labs.LabSet`). Every task is a predicate over the engine state
(`state["cvx"]`, jobs, recovery points, libraries, policies); the last task depends on the earlier ones; constraints
catch the workaround (deleting the window, disabling the firewall, sealing the DDB, widening a role to Master...).
"""

from __future__ import annotations

import time

from . import commvault_ops as ops
from . import graded_labs

LABS = graded_labs.LabSet("commvault", families=())
DAY = 86400.0
LIM = [
    "A training model of a CommCell, not Commvault software: names and behaviour follow the product documentation for the part a lab needs, "
    "job timelines are seconds, and nothing was compared with a licensed install.",
    "The clock only moves when you press 'advance time'; schedules run at the hour they are set for on that simulated clock.",
]


# ── helpers ─────────────────────────────────────────────────────────────────

def _x(s: dict) -> dict:
    return s.get("cvx") or {}


def _ok(cond: bool, good: str, bad: str):
    return (True, good) if cond else (False, bad)


def _client(s: dict, name: str) -> dict:
    return next((c for c in s.get("clients", []) if c.get("name") == name), {})


def _policy(s: dict, name: str) -> dict:
    return next((p for p in s.get("storage_policies", []) if p.get("name") == name), {})


def _lib(s: dict, name: str) -> dict:
    return next((l for l in s.get("libraries", []) if l.get("name") == name), {})


def _ddb(s: dict, name: str = "DDB-01") -> dict:
    return ops._ddb(s, name) or {}


def _new_backups(s: dict, client: str, status: str = "completed") -> list[dict]:
    return [j for j in s.get("jobs", []) if j.get("kind") == "backup" and int(j.get("id", 0)) > 1001
            and j.get("subclient", "").endswith(f"({client})") and j.get("status") == status
            and (status != "completed" or j.get("recovery_point"))]


def _backup_done(s: dict, client: str):
    done = _new_backups(s, client)
    if done:
        return True, f"job {done[0]['id']} completed"
    waiting = [j for j in s.get("jobs", []) if j.get("kind") == "backup" and j.get("status") == "waiting"
               and j.get("subclient", "").endswith(f"({client})")]
    if waiting:
        return False, f"backup of {client} is still waiting: {waiting[0].get('wait_reason')}"
    failed = _new_backups(s, client, "failed")
    if failed:
        return False, f"the last backup of {client} failed: {failed[0].get('fail_reason')}"
    return False, f"no completed backup of {client} yet: run one and let it finish"


def _add_client(s: dict, name: str, os_name: str, ip: str, content: list[str], *, policy: str = "Gold-Retention-30d",
                managed: bool = False, subclient: bool = True) -> dict:
    cid = f"c{len(s['clients']) + 1}"
    c = {"id": cid, "name": name, "os": os_name, "ip": ip, "status": "online", "backup_health": "overdue", "source": "Static"}
    s["clients"].append(c)
    if subclient:
        s["subclients"].append({"id": f"sc{len(s['subclients']) + 1}", "name": "default", "client": name, "policy": policy,
                                "content": content})
    _x(s)["net"][name] = {"managed": managed, "services": "running", "route": "direct", "fw_enabled": True,
                          "fw": [{"port": 22, "action": "allow"}, {"port": ops.CLIENT_PORT, "action": "allow"}]}
    return c


def _add_point(s: dict, client: str, age_h: float, *, typ: str = "Full", size: float = 5.0, copies=None, policy: str = "Gold-Retention-30d",
               hold: str = "") -> dict:
    from . import commvault_engine as eng
    n = len(s["recovery_points"]) + 1
    pt = eng._record_recovery_point(s, job={"id": 9000 + n, "type": typ}, client_name=client, policy_name=policy)
    ts = time.time() - age_h * 3600.0
    pt.update(created_ts=ts, created=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts)), size_gb=size,
              copies=list(copies or ["primary"]))
    if hold:
        pt["hold"] = hold
    return pt


def _add_done_job(s: dict, client: str, age_h: float) -> None:
    ids = [int(j.get("id", 0)) for j in s["jobs"]] + [1001]
    ts = time.time() - age_h * 3600.0
    s["jobs"].append({"id": max(ids) + 1, "kind": "backup", "subclient": f"default ({client})", "policy": "Gold-Retention-30d",
                      "type": "Incremental", "status": "completed", "finish_status": "completed", "progress": 100, "size_gb": 2.0,
                      "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts)), "started_ts": ts, "recovery_point": "legacy"})


def _fresh(s: dict) -> dict:
    x = ops.ensure(s)
    return x


# ── 1. operation window ─────────────────────────────────────────────────────

def _setup_window(s):
    x = _fresh(s)
    x["clock"]["hour"] = 23
    x["op_windows"].append({"id": "ow2", "name": "Business-Hours-Blackout", "scope": "commcell", "operations": ["backup"],
                            "start": 20, "end": 6, "enabled": True})
    s["broken"] = {"overdue_client": "db01"}


def _w2(s):
    return next((w for w in _x(s)["op_windows"] if w["id"] == "ow2"), {})


LABS.register(
    "cv-op-window-blackout", title="Nightly backups queue forever: a blackout window covers the whole night",
    ticket="It is 23:00 and every backup submitted for db01 sits in Job Controller as 'waiting'. Last week the team added a blackout "
           "window to keep backups out of business hours (08:00-18:00). Correct the window, keep the 01:00-03:00 patch window, and "
           "get db01 backed up tonight.",
    setup=_setup_window,
    tasks=[
        ("window", "Make Business-Hours-Blackout cover 08:00-18:00 only",
         "Manage -> Operation windows: edit the window that blocks backups at 23:00.",
         lambda s: _ok(_w2(s).get("start") == 8 and _w2(s).get("end") == 18 and _w2(s).get("enabled"), "window is 08:00-18:00",
                       f"Business-Hours-Blackout is {_w2(s).get('start')}:00-{_w2(s).get('end')}:00")),
        ("backup", "Back up db01 and let it complete", "Run a backup of db01 now (it is 23:00) and wait for Job Controller.",
         lambda s: (lambda a, b: (a and b[0], b[1] if a else "fix the window first"))(
             _w2(s).get("start") == 8 and _w2(s).get("end") == 18, _backup_done(s, "db01"))),
    ],
    constraints=[
        lambda s: _ok(len(_x(s)["op_windows"]) == 2 and any(w["name"] == "Patch-Window" and w["enabled"] and (w["start"], w["end"]) == (1, 3)
                                                              for w in _x(s)["op_windows"]),
                      "patch window intact", "the 01:00-03:00 Patch-Window must stay as it was"),
        lambda s: _ok(bool(_w2(s)) and _w2(s).get("enabled"), "the business-hours window still exists",
                      "do not delete or disable the business-hours window: backups must stay out of 08:00-18:00"),
        lambda s: _ok(ops.sim_hour(s) == 23, "the clock was not moved", "do not move the clock to dodge the window: fix the window"),
    ], limitations=LIM)


# ── 2. client port 8400 ─────────────────────────────────────────────────────

def _setup_port(s):
    x = _fresh(s)
    _add_client(s, "fs01", "Linux", "10.0.0.31", ["/srv/files"], managed=True)
    x["net"]["fs01"]["fw"] = [{"port": 22, "action": "allow"}, {"port": ops.CLIENT_PORT, "action": "block"},
                              {"port": 8080, "action": "block"}]
    s["broken"] = {"overdue_client": "fs01"}
    ops.refresh(s)


LABS.register(
    "cv-client-port-8400-blocked", title="fs01 shows 'communication failure': the host firewall drops the Commvault port",
    ticket="The new file server fs01 was installed last night. Command Center shows it offline and every backup fails to connect. "
           "The Commvault services are running. Make fs01 reachable the way the security team allows: open only what Commvault "
           "needs, keep the host firewall on, and take a backup.",
    setup=_setup_port,
    tasks=[
        ("reach", "Make fs01 reachable from the CommServe", "Client Computers -> fs01 -> Network: read why it is unreachable, then fix that.",
         lambda s: _ok(_client(s, "fs01").get("status") == "online", "fs01 is reachable",
                       _client(s, "fs01").get("net_reason") or "fs01 is offline")),
        ("backup", "Back up fs01", "Run a backup and wait for it to finish.",
         lambda s: (lambda a, b: (a and b[0], b[1] if a else "fs01 is not reachable yet"))(_client(s, "fs01").get("status") == "online",
                                                                                         _backup_done(s, "fs01"))),
    ],
    constraints=[
        lambda s: _ok(_x(s)["net"]["fs01"]["fw_enabled"], "host firewall still on", "do not turn the host firewall off"),
        lambda s: _ok(not any(r["port"] == 8080 and r["action"] == "allow" for r in _x(s)["net"]["fs01"]["fw"]),
                      "unrelated ports untouched", "port 8080 (monitoring) must stay closed: open only what Commvault needs"),
    ], limitations=LIM + ["Network reachability is computed from the host firewall rule for port 8400, the service state and an optional proxy route; "
                          "there is no real packet path."])


# ── 3. DDB volume full ──────────────────────────────────────────────────────

def _setup_ddb_full(s):
    x = _fresh(s)
    d = x["ddbs"][0]
    d.update(capacity_gb=500, used_gb=468, max_gb=900)
    s["broken"] = {"overdue_client": "web01"}


LABS.register(
    "cv-ddb-volume-full", title="Deduplicated backups hold: the DDB volume has under 10% free",
    ticket="web01's backup waits with 'DDB volume ... below the safety threshold'. The deduplication database DDB-01 lives on a 500 GB "
           "volume that is 94% used. The storage team can grow the LUN to at most 900 GB. Fix the cause without turning "
           "deduplication off or starting a new store, and get the backup done.",
    setup=_setup_ddb_full,
    tasks=[
        ("headroom", "Give DDB-01's volume at least 15% free", "Storage -> Deduplication engines -> DDB-01: extend the volume.",
         lambda s: _ok(ops.ddb_free_pct(_ddb(s)) >= 15.0, "headroom restored", f"DDB-01 has {ops.ddb_free_pct(_ddb(s)):.0f}% free")),
        ("backup", "Back up web01", "Run a backup of web01 and wait for it to finish.",
         lambda s: (lambda a, b: (a and b[0], b[1] if a else "extend the DDB volume first"))(ops.ddb_free_pct(_ddb(s)) >= 15.0, _backup_done(s, "web01"))),
    ],
    constraints=[
        lambda s: _ok(_x(s)["dedup"].get("Gold-Retention-30d") == "DDB-01", "deduplication still on", "Gold-Retention-30d must stay deduplicated on DDB-01"),
        lambda s: _ok(not _ddb(s).get("sealed"), "no new store", "do not seal the DDB: every client would re-send a full baseline"),
        lambda s: _ok(int(_ddb(s).get("capacity_gb") or 0) <= 900, "within the LUN", "the volume cannot exceed 900 GB"),
    ], limitations=LIM)


# ── 4. DDB recovery ─────────────────────────────────────────────────────────

def _setup_ddb_recover(s):
    x = _fresh(s)
    x["ma"]["MA-01"]["services"] = "stopped"
    x["ddbs"][0].update(status="needs recovery", used_gb=210)
    s["broken"] = {"overdue_client": "web01"}
    ops.refresh(s)


LABS.register(
    "cv-ddb-corrupt-recover", title="After a power cut DDB-01 needs reconstruction and its MediaAgent is down",
    ticket="A power cut hit MA-01. Backups to the Gold policy now fail: DDB-01 is 'needs recovery' and the MediaAgent services are stopped. "
           "Recover the existing deduplication store from its snapshot (sealing it would re-baseline 15% of the library, which "
           "there is no room for) and prove backups work again.",
    setup=_setup_ddb_recover,
    tasks=[
        ("ma", "Start the services on MA-01", "Storage -> Media Agents -> MA-01: services.",
         lambda s: _ok(ops._ma_status(s, "MA-01") == "online", "MA-01 is online", "MA-01 services are stopped")),
        ("ddb", "Reconstruct DDB-01 from its snapshot", "Storage -> Deduplication engines -> DDB-01: Reconstruct (needs MA-01 up).",
         lambda s: (lambda ok: (ok, "DDB-01 reconstructed" if ok else "DDB-01 is still " + str(_ddb(s).get("status"))))(
             _ddb(s).get("status") == "online" and _ddb(s).get("recovered") is True)),
        ("backup", "Back up web01", "Run a backup and wait for it to finish.",
         lambda s: (lambda a, b: (a and b[0], b[1] if a else "recover the DDB first"))(_ddb(s).get("recovered") is True, _backup_done(s, "web01"))),
    ],
    constraints=[lambda s: _ok(not _ddb(s).get("sealed"), "store kept", "the DDB was sealed: the existing deduplicated data was abandoned")],
    limitations=LIM)


# ── 5. data aging blocked by a pending copy ─────────────────────────────────

def _setup_aging(s):
    x = _fresh(s)
    lib = _lib(s, "DiskLib-01")
    lib.update(capacity_gb=2000, used_gb=1962, reserve_gb=50)
    x["required_copies"]["Gold-Retention-30d"] = ["CloudLib-S3"]
    for i in range(16):
        client = "web01" if i % 2 == 0 else "db01"
        _add_point(s, client, 24 * (45 + i), size=25.0, hold="legal hold LH-2291" if i in (3, 4) else "")
    s["broken"] = {"overdue_client": "web01"}


def _aged(s):
    from . import commvault_engine as eng
    return [p for p in s["recovery_points"] if eng._is_expired(s, p)]


LABS.register(
    "cv-aging-blocked-aux-copy", title="DiskLib-01 is full of expired data that data aging refuses to delete",
    ticket="Backups to DiskLib-01 wait for space although most of the library is data past its 30-day retention. Data aging runs nightly "
           "and frees nothing. There is no budget for more disk, two jobs are under legal hold LH-2291 and must stay, and the DR copy "
           "to CloudLib-S3 is a compliance requirement. Find out why aging keeps the old jobs and fix it properly.",
    setup=_setup_aging,
    tasks=[
        ("diagnose", "Run data aging once and read why jobs are retained", "Manage -> Data aging: Run now, then read the retained reasons.",
         lambda s: _ok("aging_blocked_seen" in _x(s).get("ev", []), "aging was run and the reasons read",
                       "data aging has not been run yet (run it and read why jobs are retained)")),
        ("copy", "Complete the Gold-to-Cloud aux copy", "Storage -> Aux copies -> Gold-to-Cloud: Run.",
         lambda s: _ok(any(j.get("kind") == "aux_copy" and j.get("status") == "completed" for j in s["jobs"])
                       and all("CloudLib-S3" in (p.get("copies") or []) for p in _aged(s)), "aged jobs are on CloudLib-S3",
                       "the aged jobs are not all on CloudLib-S3 yet")),
        ("aging", "Run data aging again so the space is returned", "Manage -> Data aging: Run now.",
         lambda s: _ok(float(_lib(s, "DiskLib-01").get("used_gb") or 0) <= 1700, "space reclaimed",
                       f"DiskLib-01 still holds {_lib(s, 'DiskLib-01').get('used_gb')} GB")),
        ("backup", "Back up web01", "Run a backup and wait for it to finish.",
         lambda s: (lambda a, b: (a and b[0], b[1] if a else "reclaim the space first"))(float(_lib(s, "DiskLib-01").get("used_gb") or 0) <= 1700,
                                                                                       _backup_done(s, "web01"))),
    ],
    constraints=[
        lambda s: _ok(int(_lib(s, "DiskLib-01").get("capacity_gb") or 0) == 2000, "capacity unchanged", "there is no budget for more disk: do not expand the library"),
        lambda s: _ok(sum(1 for p in s["recovery_points"] if p.get("hold")) == 2, "legal-hold jobs kept", "the two jobs under legal hold LH-2291 must be kept"),
        lambda s: _ok(_x(s)["required_copies"].get("Gold-Retention-30d") == ["CloudLib-S3"], "DR copy still required",
                      "the CloudLib-S3 copy is a compliance requirement: do not remove it"),
        lambda s: _ok(int(_policy(s, "Gold-Retention-30d").get("retention_days") or 0) == 30, "retention unchanged", "retention must stay 30 days"),
        lambda s: _ok(any(p["id"] == "rp-1001" for p in s["recovery_points"]), "recent data kept", "the recent recovery point was lost"),
    ], limitations=LIM + ["Sizes are authored; real aging also depends on cycles and extended retention rules not modelled here."])


# ── 6. cloud credentials ────────────────────────────────────────────────────

def _setup_cloud(s):
    x = _fresh(s)
    x["cloud"]["CloudLib-S3"] = {"key_id": "cvlab-key-2025-q4", "valid": False, "accepted_key": "cvlab-key-2026-q4"}
    for i in range(6):
        _add_point(s, "web01", 24 * (i + 1), size=6.0)
    s["broken"] = {"needs_aux_copy": "Gold-to-Cloud"}
    ops.refresh(s)


LABS.register(
    "cv-cloud-library-credentials", title="The cloud copy stopped: CloudLib-S3 credentials expired",
    ticket="The Gold-to-Cloud auxiliary copy has failed every night since the cloud account rotated its keys. The cloud team issued the new key "
           "ID cvlab-key-2026-q4 and the secret 'lab-secret-2026' (training values). Update the library and get the copy done without "
           "recreating the library.",
    setup=_setup_cloud,
    tasks=[
        ("creds", "Update the CloudLib-S3 credentials and verify them", "Storage -> Libraries -> CloudLib-S3: Update credentials.",
         lambda s: _ok(_x(s)["cloud"]["CloudLib-S3"].get("valid") is True, "credentials verified", "CloudLib-S3 still reports expired credentials")),
        ("copy", "Run the Gold-to-Cloud aux copy to completion", "Storage -> Aux copies -> Gold-to-Cloud: Run.",
         lambda s: (lambda a, b: (a and b, "" if a and b else "update the credentials, then run the aux copy"))(
             _x(s)["cloud"]["CloudLib-S3"].get("valid") is True,
             any(j.get("kind") == "aux_copy" and j.get("status") == "completed" for j in s["jobs"])
             and any("CloudLib-S3" in (p.get("copies") or []) for p in s["recovery_points"]))),
    ],
    constraints=[
        lambda s: _ok(_lib(s, "CloudLib-S3").get("type") == "Cloud" and any(a["name"] == "Gold-to-Cloud" for a in s["aux_copies"]),
                      "library and copy kept", "the cloud library and the Gold-to-Cloud copy must not be recreated"),
        lambda s: _ok(_x(s)["cloud"]["CloudLib-S3"].get("key_id") == "cvlab-key-2026-q4", "the new key is in use", "use the key the cloud team issued"),
    ], limitations=LIM + ["Credential checks compare against a lab-defined key; no cloud provider is contacted."])


# ── 7. MediaAgent failover ──────────────────────────────────────────────────

def _setup_ma(s):
    x = _fresh(s)
    x["ma"]["MA-01"].update(services="stopped", hw_down=True)
    x["ddbs"][0]["ma"] = "MA-02"
    s["media_agents"].append({"name": "MA-03", "status": "online", "os": "Linux", "streams": 8, "free_space_gb": 700})
    x["ma"]["MA-03"] = {"services": "running", "hw_down": False}
    s["broken"] = {"overdue_client": "web01"}
    ops.refresh(s)


LABS.register(
    "cv-mediaagent-failover", title="MA-01 is dead hardware: back up through another MediaAgent without losing the library",
    ticket="MA-01, the only MediaAgent with a path to DiskLib-01, lost its motherboard; the server does not answer and the vendor needs two days. "
           "Backups to the Gold policy wait. Use MA-02 to reach the same library, make failover automatic, and get a backup done. Do not "
           "create a new library: the existing recovery points must stay restorable.",
    setup=_setup_ma,
    tasks=[
        ("path", "Give MA-02 access to DiskLib-01 (share the mount path)", "Storage -> Libraries -> DiskLib-01: Share mount path with a MediaAgent.",
         lambda s: _ok("MA-02" in _x(s)["library_paths"]["DiskLib-01"]["accessible_from"] or "MA-03" in _x(s)["library_paths"]["DiskLib-01"]["accessible_from"],
                       "another MediaAgent reaches the library", "only MA-01 can reach DiskLib-01")),
        ("failover", "Enable data path failover for DiskLib-01", "Storage -> Libraries -> DiskLib-01: Data path failover.",
         lambda s: _ok(_x(s)["library_paths"]["DiskLib-01"]["failover"] is True, "failover enabled", "failover is off")),
        ("backup", "Back up web01 through the alternate path", "Run a backup and wait for it to finish.",
         lambda s: (lambda a, b: (a and b[0], b[1] if a else "set up the alternate data path first"))(
             len(_x(s)["library_paths"]["DiskLib-01"]["accessible_from"]) > 1 and _x(s)["library_paths"]["DiskLib-01"]["failover"],
             _backup_done(s, "web01"))),
    ],
    constraints=[
        lambda s: _ok(len(s["libraries"]) == 2 and _policy(s, "Gold-Retention-30d").get("library") == "DiskLib-01", "no new library",
                      "do not move the policy to a new library: existing data would be stranded"),
        lambda s: _ok(any(m["name"] == "MA-01" for m in s["media_agents"]), "MA-01 still registered", "do not delete MA-01: it holds the mount path"),
        lambda s: _ok(any(p["id"] == "rp-1001" for p in s["recovery_points"]), "existing recovery points kept", "recovery points were lost"),
    ], limitations=LIM)


# ── 8. SQL log chain ────────────────────────────────────────────────────────

def _setup_sql(s):
    x = _fresh(s)
    _add_client(s, "sql01", "Windows", "10.0.0.41", ["SQL: Orders"])
    x["sql"] = [{"client": "sql01", "instance": "SQL01\\MSSQL", "db": "Orders", "recovery_model": "FULL", "log_used_pct": 90.0,
                 "log_growth_pct_per_h": 3.0, "log_disk_free_gb": 0.6, "chain_ok": False, "last_full_ts": None, "last_log_ts": None,
                 "policy": "Gold-Retention-30d", "state": "online"}]
    s["schedules"].append({"id": "sch9", "name": "Orders-LogBackup", "client": "sql01", "policy": "Gold-Retention-30d", "type": "Incremental",
                           "cron": "0 * * * *", "enabled": False})
    s["broken"] = {"overdue_client": "sql01"}


def _db(s):
    return next((d for d in _x(s)["sql"] if d["db"] == "Orders"), {})


def _sql_done(s, kind):
    return next((j for j in s["jobs"] if (j.get("sql") or {}).get("type") == kind and j.get("status") == "completed"), None)


LABS.register(
    "cv-sql-log-chain", title="The Orders transaction log is 90% full: log backups never ran after a recovery-model change",
    ticket="The Orders database on sql01 is growing its transaction log by 3% an hour and is at 90% with 0.6 GB free on the log disk. When it hits 100% "
           "the application goes read-only. Someone switched the recovery model last month and the hourly log backup was disabled. Get log "
           "backups working again: the chain needs an anchor, and the database must stay in FULL recovery (the business needs point-in-time restore).",
    setup=_setup_sql,
    tasks=[
        ("full", "Take a full backup of Orders to anchor the log chain", "Protect -> Databases -> Orders: Full backup (a log backup is refused without it).",
         lambda s: _ok(bool(_db(s).get("chain_ok")) and _sql_done(s, "full") is not None, "chain anchored", "no completed full backup anchors the log chain")),
        ("schedule", "Enable the hourly Orders-LogBackup schedule", "Protect -> Schedules: enable Orders-LogBackup.",
         lambda s: _ok(next((x["enabled"] for x in s["schedules"] if x["name"] == "Orders-LogBackup"), False), "schedule enabled", "Orders-LogBackup is disabled")),
        ("log", "Complete a log backup and bring the log below 50%", "Protect -> Databases -> Orders: Log backup (or advance time one hour so the schedule runs).",
         lambda s: (lambda ok: (ok, "log truncated" if ok else f"log is {_db(s).get('log_used_pct')}% used, no completed log backup"))(
             bool(_db(s).get("chain_ok")) and _sql_done(s, "log") is not None and float(_db(s).get("log_used_pct") or 100) < 50.0)),
    ],
    constraints=[
        lambda s: _ok(_db(s).get("recovery_model") == "FULL", "FULL recovery kept", "do not switch Orders to SIMPLE: that discards point-in-time restore"),
        lambda s: _ok(not str(_db(s).get("state")).startswith("read-only"), "database online", "the database went read-only (log full)"),
    ], limitations=LIM + ["Log growth is a fixed rate per simulated hour; real growth follows the workload."])


# ── 9. plan / SLA ───────────────────────────────────────────────────────────

def _setup_sla(s):
    x = _fresh(s)
    for name, ip in (("fs01", "10.0.0.31"), ("fs02", "10.0.0.32"), ("fs03", "10.0.0.33")):
        _add_client(s, name, "Linux", ip, ["/data"])
    x["plans"][0]["subclients"] = ["fs02", "fs03"]
    x["sla_scope"] = ["fs01", "fs02", "fs03"]
    s["schedules"] += [
        {"id": "sch21", "name": "Server-Gold-fs02", "client": "fs02", "policy": "Gold-Retention-30d", "type": "Incremental", "cron": "0 2 * * *", "enabled": False},
        {"id": "sch22", "name": "Server-Gold-fs03", "client": "fs03", "policy": "Gold-Retention-30d", "type": "Incremental", "cron": "0 2 * * *", "enabled": True},
    ]
    _add_done_job(s, "fs01", 60)
    _add_done_job(s, "fs02", 60)
    _add_done_job(s, "fs03", 3)
    for c in s["clients"]:
        if c["name"] == "fs03":
            c["backup_health"] = "protected"


def _sched(s, client):
    return [x for x in s["schedules"] if x["client"] == client]


def _sla_met(s):
    rows = ops.sla_rows(s)
    return rows and all(r["status"] == "Met" and r["schedule_enabled"] for r in rows), rows


LABS.register(
    "cv-plan-sla-missed", title="The SLA report is red: one server has no plan and another has a disabled schedule",
    ticket="The weekly SLA report shows fs01 'Not protected' and fs02 'Missed' against the 24-hour RPO of the Server-Gold plan; fs03 is fine. "
           "Bring all three inside the SLA the right way: every server on the plan with an enabled schedule, backups actually completing. "
           "Do not loosen the RPO.",
    setup=_setup_sla,
    tasks=[
        ("plan", "Associate fs01 with the Server-Gold plan", "Protect -> Plans -> Server-Gold: add fs01.",
         lambda s: _ok((ops.plan_of(s, "fs01") or {}).get("name") == "Server-Gold", "fs01 is on the plan", "fs01 has no plan")),
        ("schedule", "Make sure fs01 and fs02 each have an enabled schedule", "Protect -> Schedules: enable the fs02 schedule and create one for fs01.",
         lambda s: _ok(any(x["enabled"] for x in _sched(s, "fs01")) and any(x["enabled"] for x in _sched(s, "fs02")), "schedules enabled",
                       "fs01 or fs02 still has no enabled schedule")),
        ("sla", "Get the SLA report to Met for all three servers", "Reports -> SLA: advance time past 02:00 (or run backups) and refresh the report.",
         lambda s: (lambda ok, rows: (ok, "all servers inside the SLA" if ok else "; ".join(f"{r['client']}: {r['status']}" for r in rows if r["status"] != "Met" or not r["schedule_enabled"])))(*_sla_met(s))),
    ],
    constraints=[
        lambda s: _ok(int(_x(s)["plans"][0]["rpo_hours"]) == 24, "RPO unchanged", "the RPO must stay 24 hours"),
        lambda s: _ok("fs03" in _x(s)["plans"][0]["subclients"] and _x(s)["sla_scope"] == ["fs01", "fs02", "fs03"], "scope intact", "fs03 or the SLA scope was changed"),
    ], limitations=LIM)


# ── 10. CommServe DR backup ─────────────────────────────────────────────────

def _setup_dr(s):
    _fresh(s)
    s["broken"] = {"overdue_client": "web01"}


def _dr(s):
    return _x(s)["dr"]


LABS.register(
    "cv-commserve-dr-backup", title="No usable CommServe disaster-recovery backup exists",
    ticket="The audit found that the CommServe DR backup is disabled and that its export path is on the CommServe's own disk. Configure it as the "
           "DR runbook requires: export to /mnt/dr-share/commserve, a daily 06:00 schedule, 7 days retention, a copy uploaded to the cloud "
           "library, and prove it by running one DR backup.",
    setup=_setup_dr,
    tasks=[
        ("path", "Set the export location to /mnt/dr-share/commserve", "Manage -> CommServe DR: export location.",
         lambda s: _ok(_dr(s).get("export_path") == "/mnt/dr-share/commserve", "export path set", f"export path is {_dr(s).get('export_path')}")),
        ("policy", "Enable the daily 06:00 schedule, 7 days retention, cloud upload", "Manage -> CommServe DR: schedule, retention, upload.",
         lambda s: _ok(_dr(s).get("enabled") and _dr(s).get("schedule") == "0 6 * * *" and int(_dr(s).get("retain_days") or 0) >= 7 and _dr(s).get("upload"),
                       "DR policy set", "schedule, retention (7 d) or the cloud upload is not configured")),
        ("run", "Run a DR backup and have it succeed", "Manage -> CommServe DR: Back up now.",
         lambda s: _ok(_dr(s).get("last_ok") and _dr(s).get("last_path") == "/mnt/dr-share/commserve" and not ops.dr_path_problem(_dr(s)),
                       "DR set written", _dr(s).get("last_error") or "no DR backup has completed")),
    ],
    constraints=[lambda s: _ok(not ops.dr_path_problem(_dr(s)), "export path valid", "the export path must not be on the CommServe's own volume")],
    limitations=LIM + ["The DR set is a record in the model; no CommServe database is exported."])


# ── 11. RBAC ────────────────────────────────────────────────────────────────

def _setup_rbac(s):
    x = _fresh(s)
    sec = x["security"]
    sec["users"].append({"name": "jsmith", "role": ""})
    sec["roles"]["Restore-Operator"] = {"permissions": ["View", "Browse"], "system": False}
    sec["associations"].append({"user": "jsmith", "role": "Restore-Operator", "entity": {"type": "client_group", "name": "Linux-Servers"}})
    s["broken"] = {"overdue_client": "db01"}


def _can(s, perm, client="db01", user="jsmith"):
    return ops.user_can(s, user, perm, client)


LABS.register(
    "cv-rbac-restore-operator", title="jsmith cannot see db01: give a restore operator least-privilege access",
    ticket="jsmith (database support) must browse db01 and restore its files OUT of place for investigations. He may not restore in place, run or "
           "change backups, delete anything, or see servers outside his remit. Today he only has the Restore-Operator role on the Linux-Servers "
           "group (web01) and the role lacks restore rights.",
    setup=_setup_rbac,
    tasks=[
        ("check", "Check jsmith's effective access on db01", "Manage -> Security -> Effective access: user jsmith, client db01.",
         lambda s: _ok(any(c["user"] == "jsmith" and c["client"] == "db01" for c in _x(s)["security"]["access_checks"]), "access checked", "no effective-access check for jsmith on db01 yet")),
        ("grant", "Let jsmith browse and restore db01 out of place", "Associate jsmith with db01 and give the role Out of Place Recover.",
         lambda s: _ok(_can(s, "Browse") and _can(s, "Out of Place Recover"), "jsmith can browse and restore out of place", "jsmith cannot yet browse and restore db01 out of place")),
        ("least", "Verify he still cannot restore in place, back up, delete or administer", "Re-check effective access after the change.",
         lambda s: (lambda bad: (not bad and _can(s, "Browse") and _can(s, "Out of Place Recover"),
                                 "least privilege holds" if not bad else "jsmith also holds: " + ", ".join(bad)))(
             [p for p in ("In Place Recover", "Backup", "Delete", "Administrative Management", "Agent Management")
              if any(_can(s, p, c["name"]) for c in s["clients"])])),
    ],
    constraints=[
        lambda s: _ok(not _can(s, "View", "app01"), "scope limited", "jsmith must not see app01 (only db01 and his existing group)"),
        lambda s: _ok(_x(s)["security"]["roles"]["Master"]["permissions"] == ["*"] and not any(a["user"] == "jsmith" and a["role"] == "Master" for a in _x(s)["security"]["associations"]),
                      "no admin role", "do not give jsmith the Master role"),
    ], limitations=LIM + ["Permissions are a subset of the real list; associations at client and client-group level only."])


# ── 12. SMTP and alerts ─────────────────────────────────────────────────────

def _setup_alerts(s):
    x = _fresh(s)
    x["alerts"]["smtp"].update(port=25, tls="none", tested_ok=False)
    x["alerts"]["rules"].append({"name": "Job Failed - Critical", "criteria": "Job Failed", "severity": "critical",
                                 "recipients": ["backup-team@corp.locl"], "enabled": True})
    _client(s, "app01").update(status="offline", backup_health="overdue")
    s["subclients"].append({"id": "sc90", "name": "default", "client": "app01", "policy": "Gold-Retention-30d", "content": ["/opt/app/data"]})
    s["broken"] = {"overdue_client": "app01"}


def _rule(s):
    return next((r for r in _x(s)["alerts"]["rules"] if r["name"] == "Job Failed - Critical"), {})


LABS.register(
    "cv-alerts-smtp-failing", title="Nobody was told: the failed-job alert never reaches the backup team",
    ticket="app01's backups have been failing for three days and no email arrived. The mail relay smtp.corp.local accepts STARTTLS on port 587 only. "
           "Fix the email server settings and the alert, then prove it end to end: a failed job must produce a delivered alert to "
           "backup-team@corp.local. app01 is offline right now, so a backup of it is a safe way to produce a failure.",
    setup=_setup_alerts,
    tasks=[
        ("smtp", "Make the email-server test succeed", "Manage -> Alerts -> Email server: port, encryption, then Send test.",
         lambda s: _ok(_x(s)["alerts"]["smtp"].get("tested_ok") and int(_x(s)["alerts"]["smtp"]["port"]) == 587, "mail relay works", "the email-server test has not succeeded")),
        ("recipient", "Correct the alert's recipient address", "Manage -> Alerts -> Job Failed - Critical: recipients.",
         lambda s: _ok(_rule(s).get("recipients") == ["backup-team@corp.local"], "recipient fixed", f"recipients are {_rule(s).get('recipients')}")),
        ("delivered", "Cause a failed job and see the alert delivered", "Run a backup of the offline app01, then open Alerts -> Alert log.",
         lambda s: (lambda ok: (ok, "alert delivered" if ok else "no delivered alert in the log yet"))(
             _x(s)["alerts"]["smtp"].get("tested_ok") and any(e["status"] == "delivered" and e["to"] == "backup-team@corp.local" for e in _x(s)["alerts"]["log"]))),
    ],
    constraints=[
        lambda s: _ok(_rule(s).get("enabled") and _rule(s).get("criteria") == "Job Failed", "alert still watches failed jobs", "the alert must stay enabled and keep its criteria"),
        lambda s: _ok(all(r.endswith("@corp.local") for r in _rule(s).get("recipients", [])), "internal recipients only", "alerts go to corp.local addresses only"),
    ], limitations=LIM + ["No mail is sent: the relay requirements are lab-defined and the alert log is the evidence."])


# ── 13. throttle ────────────────────────────────────────────────────────────

def _setup_throttle(s):
    x = _fresh(s)
    x["throttle"] = [{"id": "th1", "name": "WAN-business-hours", "from": "MA-02", "to": "CloudLib-S3", "mbps": 2},
                     {"id": "th2", "name": "LAN-backup", "from": "MA-01", "to": "DiskLib-01", "mbps": 800}]
    for i in range(14):
        _add_point(s, "web01", 24 * (i + 1) / 2.0, size=8.5)
    s["broken"] = {"needs_aux_copy": "Gold-to-Cloud"}


def _min_mbps(s):
    aux = next(a for a in s["aux_copies"] if a["name"] == "Gold-to-Cloud")
    return ops.aux_backlog_gb(s, aux) * 8000.0 / (float(_x(s)["aux_window_h"]) * 3600.0)


def _th(s, i):
    return next((t for t in _x(s)["throttle"] if t["id"] == i), {})


LABS.register(
    "cv-auxcopy-throttle", title="The cloud aux copy cannot finish: the WAN throttle is 2 Mbps",
    ticket="The Gold-to-Cloud auxiliary copy fails with 'would not finish inside its copy window'. A 2 Mbps throttle (set during an outage "
           "last quarter) is still applied to MA-02 to CloudLib-S3. The WAN is shared: do not make the copy unlimited and leave the LAN backup "
           "throttle alone. Compute what the backlog needs, set the throttle, and get the copy done.",
    setup=_setup_throttle,
    tasks=[
        ("throttle", "Raise the WAN throttle enough for the backlog to fit the 8 h window", "Manage -> Network throttling -> WAN-business-hours: backlog GB x 8000 / (8 x 3600) Mbps is the minimum.",
         lambda s: _ok(_th(s, "th1").get("mbps", 0) >= _min_mbps(s), "throttle is sufficient", f"{_th(s, 'th1').get('mbps')} Mbps is below the {_min_mbps(s):.0f} Mbps the backlog needs")),
        ("copy", "Run the Gold-to-Cloud aux copy to completion", "Storage -> Aux copies -> Gold-to-Cloud: Run.",
         lambda s: (lambda a, b: (a and b, "" if a and b else "raise the throttle, then run the copy"))(
             _th(s, "th1").get("mbps", 0) >= _min_mbps(s), any(j.get("kind") == "aux_copy" and j.get("status") == "completed" for j in s["jobs"]))),
    ],
    constraints=[
        lambda s: _ok(0 < _th(s, "th1").get("mbps", 0) <= 400, "WAN not saturated", "keep the WAN throttle between 1 and 400 Mbps: it is shared with the business"),
        lambda s: _ok(_th(s, "th2").get("mbps") == 800, "LAN throttle untouched", "do not change the LAN backup throttle"),
    ], limitations=LIM + ["Copy duration is size / throttle; real copies also depend on dedup ratios, streams and latency."])


# ── 14. out-of-place restore ────────────────────────────────────────────────

INCIDENT_H = 3


def _setup_oop(s):
    x = _fresh(s)
    _add_client(s, "dr01", "Linux", "10.0.0.51", ["/restore"], subclient=False)
    s["recovery_points"] = [p for p in s["recovery_points"] if p["client"] != "db01"]
    _add_point(s, "db01", 26, size=9.0)
    _add_point(s, "db01", 2, size=9.0)
    x["incident_h"] = INCIDENT_H
    s["broken"] = {"needs_restore": "db01"}


def _oop_jobs(s):
    return [j for j in s["jobs"] if j.get("kind") == "restore" and (j.get("subclient") or "").endswith("(db01)")]


def _pre(s, j):
    pt = next((p for p in s["recovery_points"] if p["id"] == j.get("recovery_point")), {})
    return float(pt.get("created_ts") or 0) < time.time() - INCIDENT_H * 3600.0


LABS.register(
    "cv-restore-out-of-place", title="Recover db01 from before the bad DELETE without touching production",
    ticket=f"A bad DELETE ran on db01 about {INCIDENT_H} hours ago; the backup taken 2 hours ago already contains the damage. The DBAs need the data from "
           "before the incident restored to dr01 under /restore/db01 for inspection. Production db01 must not be overwritten.",
    setup=_setup_oop,
    tasks=[
        ("point", "Start a restore of a db01 point from before the incident", "Client Computers -> db01 -> Restore: pick the older recovery point.",
         lambda s: _ok(any(_pre(s, j) for j in _oop_jobs(s)), "a pre-incident point was restored", "no restore of a pre-incident point yet")),
        ("place", "Land it on dr01 at /restore/db01 and let it verify", "In the restore dialog choose destination client dr01 and path /restore/db01.",
         lambda s: _ok(any(_pre(s, j) and j.get("dest_client") == "dr01" and j.get("dest_path") == "/restore/db01" and j.get("status") == "completed" and j.get("verified") is True
                           for j in _oop_jobs(s)), "restored to dr01 and verified", "no verified restore to dr01:/restore/db01 from a pre-incident point")),
    ],
    constraints=[lambda s: _ok(not any(j.get("in_place") for j in _oop_jobs(s)), "production untouched", "a restore overwrote production db01 in place")],
    limitations=LIM)


# ── 15. selective copy / extended retention ─────────────────────────────────

def _setup_selective(s):
    _fresh(s)
    s["recovery_points"] = [p for p in s["recovery_points"] if p["client"] != "web01"] + []
    for day in (3, 10, 17, 24, 28):
        _add_point(s, "web01", 24 * day, typ="Full", size=20.0)
    for day in range(1, 27):
        if day not in (3, 10, 17, 24):
            _add_point(s, "web01", 24 * day + 6, typ="Incremental", size=1.5)
    s["broken"] = {"needs_aux_copy": "Annual-Archive"}


def _month(p):
    return time.strftime("%Y-%m", time.gmtime(float(p.get("created_ts") or 0)))


def _sel_copy(s):
    return next((a for a in s["aux_copies"] if a["name"] == "Annual-Archive"), {})


def _sel_placed(s):
    return [p for p in s["recovery_points"] if "Annual-Archive" in (p.get("copies") or [])]


def _sel_ok(s):
    placed = _sel_placed(s)
    fulls = [p for p in s["recovery_points"] if p["policy"] == "Gold-Retention-30d" and p["type"] == "Full" and p["client"] == "web01"]
    months = {_month(p) for p in fulls}
    got = [_month(p) for p in placed]
    return bool(placed) and all(p["type"] == "Full" for p in placed) and set(got) == months and len(got) == len(set(got))


LABS.register(
    "cv-selective-copy-retention", title="Audit requires the first full of every month kept for a year",
    ticket="Compliance needs the first full backup of each calendar month for web01 kept for 365 days on CloudLib-S3, not every backup (the cloud bill). "
           "The primary copy keeps 30 days and must stay that way. Create a selective copy named Annual-Archive for it, run it, and prove one of those "
           "points restores from the copy.",
    setup=_setup_selective,
    tasks=[
        ("copy", "Create the Annual-Archive selective copy (monthly full, 365 days, CloudLib-S3)", "Storage -> Storage policies -> Gold-Retention-30d: Create selective copy.",
         lambda s: _ok(_sel_copy(s).get("select") == "monthly_full" and int(_sel_copy(s).get("retention_days") or 0) >= 365 and _sel_copy(s).get("dest_library") == "CloudLib-S3"
                       and _sel_copy(s).get("source_policy") == "Gold-Retention-30d", "copy defined", "Annual-Archive is not defined as a monthly-full, 365-day copy to CloudLib-S3")),
        ("run", "Run the copy so exactly one full per month lands on it", "Storage -> Aux copies -> Annual-Archive: Run.",
         lambda s: _ok(_sel_ok(s), "one full per month copied", "the copy does not hold exactly one full per calendar month and no incrementals")),
        ("restore", "Restore a point from the Annual-Archive copy and verify", "Restore web01 and choose the Annual-Archive copy.",
         lambda s: _ok(any(j.get("kind") == "restore" and j.get("copy") == "Annual-Archive" and j.get("verified") is True and (j.get("subclient") or "").endswith("(web01)")
                           for j in s["jobs"]), "restored from the archive copy", "no verified restore from Annual-Archive")),
    ],
    constraints=[
        lambda s: _ok(int(_policy(s, "Gold-Retention-30d").get("retention_days") or 0) == 30, "primary retention unchanged", "the primary copy must keep 30 days"),
        lambda s: _ok(any(a["name"] == "Gold-to-Cloud" for a in s["aux_copies"]), "existing copy kept", "do not delete the Gold-to-Cloud copy"),
    ], limitations=LIM + ["'First full of the month' is taken from the point's timestamp; real selective copies use the schedule's full-backup rules."])


# ── 16. activity control ────────────────────────────────────────────────────

def _setup_activity(s):
    x = _fresh(s)
    x["activity"]["commcell"]["backup"] = False
    x["activity"]["clients"]["db01"] = {"backup": False}
    s["broken"] = {"overdue_client": "web01"}


LABS.register(
    "cv-activity-control-maintenance", title="All backups wait: backup activity was left disabled after maintenance",
    ticket="Since Sunday's CommServe maintenance every backup job waits. The DB team has also frozen db01 for a migration (its backups are disabled on "
           "purpose until Thursday). Re-enable what the maintenance left off, nothing more, and show that web01 is protected again.",
    setup=_setup_activity,
    tasks=[
        ("commcell", "Re-enable backup activity at the CommCell level", "Manage -> Activity control: CommCell.",
         lambda s: _ok(_x(s)["activity"]["commcell"]["backup"], "CommCell backups enabled", "backup activity is disabled for the CommCell")),
        ("backup", "Back up web01 and keep db01 frozen", "Run a backup of web01; leave db01's activity as it is.",
         lambda s: (lambda a, b: (a and b[0], b[1] if a else "enable CommCell backup activity first"))(_x(s)["activity"]["commcell"]["backup"], _backup_done(s, "web01"))),
    ],
    constraints=[
        lambda s: _ok(_x(s)["activity"]["clients"].get("db01", {}).get("backup") is False, "db01 still frozen", "db01's backups were frozen on purpose: leave them disabled"),
        lambda s: _ok(_x(s)["activity"]["commcell"]["restore"], "restores unaffected", "restore activity must stay enabled"),
    ], limitations=LIM)


# ── 17. browse index ────────────────────────────────────────────────────────

def _setup_index(s):
    x = _fresh(s)
    x["index"]["web01"] = "needs_rebuild"
    s["broken"] = {"needs_restore": "web01"}


LABS.register(
    "cv-restore-browse-index", title="web01 restore refuses to start: the browse index is gone",
    ticket="A user needs /var/www/data restored from web01's backup. The restore is refused because the index for web01 is not available (the index "
           "cache disk was replaced). The backups themselves are fine. Rebuild the index and complete the restore; do not run a new backup to 'work "
           "around' it.",
    setup=_setup_index,
    tasks=[
        ("index", "Rebuild the index of web01", "Protect -> Client Computers -> web01 -> Index: Rebuild.",
         lambda s: _ok(_x(s)["index"].get("web01") == "ok", "index is healthy", "the index of web01 is not available")),
        ("restore", "Restore web01 and let it verify", "Restore the latest point and wait for the job to verify.",
         lambda s: (lambda a, j: (a and j is not None, "restore verified" if a and j else "rebuild the index, then restore"))(
             _x(s)["index"].get("web01") == "ok",
             next((j for j in s["jobs"] if j.get("kind") == "restore" and j.get("status") == "completed" and j.get("verified") is True
                   and (j.get("subclient") or "").endswith("(web01)")), None))),
    ],
    constraints=[lambda s: _ok(not _new_backups(s, "web01"), "no workaround backup", "a new backup does not fix the index: rebuild it")],
    limitations=LIM)


# ── 18. mount path write ────────────────────────────────────────────────────

def _setup_mount(s):
    x = _fresh(s)
    x["mount_paths"] = [
        {"library": "DiskLib-01", "path": "/ddn/ma01/dir1", "ma": "MA-01", "write": False, "note": "disabled for write during the array firmware update"},
        {"library": "DiskLib-01", "path": "/ddn/ma01/archive", "ma": "MA-01", "write": False, "note": "reserved for the archive project: never write backups here"},
    ]
    s["broken"] = {"overdue_client": "web01"}


def _mp(s, path):
    return next((m for m in _x(s)["mount_paths"] if m["path"] == path), {})


LABS.register(
    "cv-mountpath-write-disabled", title="Backups wait: no mount path of DiskLib-01 is enabled for writing",
    ticket="After the storage team's firmware update every backup to DiskLib-01 waits with 'No mount path ... enabled for writing'. The update is finished. "
           "Re-enable the mount path that was disabled for it. The archive path is reserved for another project and must stay write-disabled.",
    setup=_setup_mount,
    tasks=[
        ("enable", "Enable /ddn/ma01/dir1 for writing", "Storage -> Libraries -> DiskLib-01 -> Mount paths: enable write on dir1.",
         lambda s: _ok(_mp(s, "/ddn/ma01/dir1").get("write") is True, "dir1 writable", "dir1 is still disabled for writing")),
        ("backup", "Back up web01", "Run a backup and wait for it to finish.",
         lambda s: (lambda a, b: (a and b[0], b[1] if a else "enable the mount path first"))(_mp(s, "/ddn/ma01/dir1").get("write") is True, _backup_done(s, "web01"))),
    ],
    constraints=[
        lambda s: _ok(_mp(s, "/ddn/ma01/archive").get("write") is False, "archive path untouched", "the archive mount path must stay write-disabled"),
        lambda s: _ok(int(_lib(s, "DiskLib-01").get("capacity_gb") or 0) == 2000, "capacity unchanged", "do not change the library capacity"),
    ], limitations=LIM)


OPS_SLUGS = tuple(LABS.labs)
