"""PeopleSoft administration model, part 2 (`world["ops"]["adm"]`): the objects a PeopleSoft administrator tunes besides the
Process Scheduler: Tuxedo PSAPPSRV sizing and the JVM heap against the user load, the application-server cache, database
tablespaces, PS Query access groups, nVision scopes, workflow approvals, LDAP authentication, report-repository space and
process-category concurrency, plus a `psadmin` / `tmadmin` command line over the domains.

Everything is derived from configuration (a domain only uses a saved value after a restart, a cache is only cleared by a
purge boot, a request fails because the tablespace really is full); nothing is a flag a click clears. A training model of
PeopleTools 8.5x, not Oracle software: it was never compared with a real system.
"""

from __future__ import annotations

import math
import time

HOST_RAM_GB = 24
USERS_PER_PSAPPSRV = 12


def seed() -> dict:
    return {
        "load_users": 60,
        "cache": {"stale": False, "purges": 0},
        "tablespaces": {
            "PSDEFAULT": {"size_mb": 8192, "used_mb": 3100, "autoextend": True, "max_mb": 32768, "datafiles": 2},
            "APLARGE": {"size_mb": 8192, "used_mb": 3400, "autoextend": True, "max_mb": 32768, "datafiles": 2},
        },
        "tables": {"PS_VOUCHER": 482113, "PS_LEDGER": 2210450, "PS_JRNL_LN": 1560220},
        "query": {
            "queries": [{"name": "AP_OPEN_VOUCHERS", "records": ["VOUCHER"], "group": "AP_TABLES",
                         "rows": [{"VOUCHER_ID": "00004711", "VENDOR": "Acme Supply", "AMOUNT": 1820.50},
                                  {"VOUCHER_ID": "00004712", "VENDOR": "Globex", "AMOUNT": 640.00}]}],
            "groups": ["AP_TABLES", "GL_TABLES", "HR_TABLES", "ALL_TABLES"],
            "permlist_groups": {"FNPRCS1": ["GL_TABLES"], "HCPRCS1": ["HR_TABLES"], "PTPT_ALLPRCS": ["ALL_TABLES"]},
        },
        "nvision": {"layouts": {"FIN_TRIAL_BAL": {"business_units": ["US001"], "descr": "Trial balance, US entity"}},
                    "scopes": {"SCOPE_US": {"business_units": ["US002"]}}, "last_run": None},
        "workflow": {"items": [], "oprs": {}},
        "ldap": {"host": "ldap.corp.local", "port": 636, "ssl": True, "bind_dn": "cn=psfeed,ou=svc,dc=corp,dc=local",
                 "bind_state": "ok", "auth_enabled": True, "last_test": "", "tested_ok": True, "bind_password_set": True},
        "repo": {"capacity_gb": 500, "reports": []},
        "categories": {},
    }


def ensure(world: dict) -> dict:
    ops = world["ops"]
    if "adm" in ops:
        return ops["adm"]
    adm = seed()
    ops["adm"] = adm
    app = ops["domains"]["APPSRV"]
    app["cfg"].update(PSAPPSRV_MAX=10, PSAPPSRV_MIN=3)
    app["running_cfg"].update(PSAPPSRV_MAX=10, PSAPPSRV_MIN=3)
    web = ops["domains"]["WEB"]
    web["cfg"]["JVM_HEAP_MB"] = 2048
    web["running_cfg"]["JVM_HEAP_MB"] = 2048
    for dom in ops["domains"].values():
        dom.setdefault("boot_epoch", 1)
        dom.setdefault("started", time.time() - 2 * 86400)
    sec = world["security"]
    have = {u["oprid"] for u in sec["users"]}
    for oprid, name, roles, locked in (("MGR_OKAFOR", "Chidi Okafor (left the company)", ["EX_APPROVER"], True),
                                       ("MGR_SILVA", "Marta Silva", ["EX_APPROVER"], False),
                                       ("CLERK_DEV", "Dev Clerk", ["FIN_ANALYST"], False)):
        if oprid not in have:
            sec["users"].append({"oprid": oprid, "name": name, "roles": roles, "locked": locked, "enabled": True,
                                 "email": f"{oprid.lower()}@fixitlab.example", "failed_logins": 0, "process_profile": "FNPRCS1",
                                 "rowsec": "HCRS_FIN"})
    return adm


def adm_of(world: dict) -> dict | None:
    return (world.get("ops") or {}).get("adm")


# ── derived performance ─────────────────────────────────────────────────────

def appsrv_capacity(world: dict) -> int:
    return int(world["ops"]["domains"]["APPSRV"]["running_cfg"].get("PSAPPSRV_MAX", 10)) * USERS_PER_PSAPPSRV


def heap_needed(world: dict) -> int:
    return 1024 + int(adm_of(world)["load_users"]) * 8


def perf(world: dict) -> tuple[bool, str]:
    """PIA responsiveness under the current load, from what is RUNNING (not what is only saved)."""
    adm = adm_of(world)
    if adm is None:
        return True, ""
    load = int(adm["load_users"])
    d = world["ops"]["domains"]
    if d["APPSRV"]["status"] == "running" and appsrv_capacity(world) < load:
        need = math.ceil(load / USERS_PER_PSAPPSRV)
        return False, (f"{load} concurrent users but only {d['APPSRV']['running_cfg'].get('PSAPPSRV_MAX')} PSAPPSRV instances "
                       f"are allowed (about {USERS_PER_PSAPPSRV} users each): requests wait in the APPQ queue (need about {need})")
    heap = int(d["WEB"]["running_cfg"].get("JVM_HEAP_MB", 2048))
    if d["WEB"]["status"] == "running" and heap < heap_needed(world):
        return False, (f"WebLogic JVM heap is {heap} MB for {load} sessions: long garbage-collection pauses "
                       f"(about {heap_needed(world)} MB needed)")
    return True, ""


def run_check(world: dict, run: dict) -> str:
    """A reason a process must fail at its database step ('' = fine)."""
    adm = adm_of(world)
    if adm is None:
        return ""
    if run["name"] == "AP_PSTVCHR":
        ts = adm["tablespaces"]["APLARGE"]
        if ts["used_mb"] >= ts["size_mb"] and not ts["autoextend"]:
            return "ORA-01653: unable to extend table SYSADM.PS_VOUCHER by 128 in tablespace APLARGE"
    return ""


def repo_block(world: dict) -> str:
    adm = adm_of(world)
    if adm is None:
        return ""
    used = repo_used_gb(adm)
    if used >= adm["repo"]["capacity_gb"] * 0.98:
        return f"Report repository post failed: no space left on the report repository file system ({used:.0f} of {adm['repo']['capacity_gb']} GB)"
    return ""


def repo_used_gb(adm: dict) -> float:
    return round(sum(float(r["size_gb"]) for r in adm["repo"]["reports"]), 1)


# ── boot bookkeeping (called by the domain handler) ─────────────────────────

def on_boot(world: dict, dom_id: str, purge: bool = False) -> None:
    dom = world["ops"]["domains"][dom_id]
    dom["boot_epoch"] = int(dom.get("boot_epoch") or 1) + 1
    dom["started"] = time.time()
    adm = adm_of(world)
    if adm is not None and dom["kind"] == "app" and purge:
        adm["cache"] = {"stale": False, "purges": adm["cache"].get("purges", 0) + 1}


def boot_block(world: dict, dom_id: str) -> str:
    dom = world["ops"]["domains"][dom_id]
    db = dom["cfg"].get("DBNAME")
    if db is not None and db != "HCM92":
        return f"Cannot connect to database {db}: ORA-12154: TNS:could not resolve the connect identifier specified"
    return ""


def uptime(dom: dict) -> str:
    if dom.get("status") != "running":
        return "down"
    secs = max(0, int(time.time() - float(dom.get("started") or time.time())))
    return f"{secs // 86400}d {secs % 86400 // 3600}h {secs % 3600 // 60}m"


# ── actions ─────────────────────────────────────────────────────────────────

def _bad(msg: str) -> dict:
    return {"ok": False, "error": msg}


def _need(world: dict):
    adm = adm_of(world)
    return adm if adm is not None else None


def _a_ts_add_datafile(world, state, p, event):
    adm = _need(world)
    ts = adm and adm["tablespaces"].get(p.get("tablespace") or "")
    if not ts:
        return _bad(f"Tablespace {p.get('tablespace')!r} not found")
    mb = int(p.get("size_mb") or 0)
    if mb < 256 or mb > 16384:
        return _bad("size_mb must be between 256 and 16384")
    if ts["size_mb"] + mb > ts["max_mb"]:
        return _bad(f"The storage group allows at most {ts['max_mb']} MB for {p['tablespace']}")
    ts["size_mb"] += mb
    ts["datafiles"] += 1
    event(state, f"ALTER TABLESPACE {p['tablespace']} ADD DATAFILE ({mb} MB)")
    return {"ok": True, "message": f"Added a {mb} MB datafile to {p['tablespace']} (now {ts['size_mb']} MB)"}


def _a_ts_autoextend(world, state, p, event):
    adm = _need(world)
    ts = adm and adm["tablespaces"].get(p.get("tablespace") or "")
    if not ts:
        return _bad(f"Tablespace {p.get('tablespace')!r} not found")
    ts["autoextend"] = bool(p.get("enabled"))
    event(state, f"ALTER DATABASE DATAFILE ... AUTOEXTEND {'ON' if ts['autoextend'] else 'OFF'} for {p['tablespace']}")
    return {"ok": True, "message": f"AUTOEXTEND {'on' if ts['autoextend'] else 'off'} for {p['tablespace']}"}


def _a_purge_table(world, state, p, event):
    adm = _need(world)
    t = p.get("table") or ""
    if not adm or t not in adm["tables"]:
        return _bad(f"Table {t!r} not found")
    gone = adm["tables"][t]
    adm["tables"][t] = 0
    for ts in adm["tablespaces"].values():
        ts["used_mb"] = max(0, ts["used_mb"] - 1500)
    event(state, f"TRUNCATE TABLE {t}: {gone} rows deleted", "warning")
    return {"ok": True, "message": f"{t} truncated ({gone} rows deleted)"}


def _a_run_query(world, state, p, event):
    from .peoplesoft_ops import _session_oprid, effective_process_groups, record
    adm = _need(world)
    name = p.get("query") or ""
    q = adm and next((x for x in adm["query"]["queries"] if x["name"] == name), None)
    if not q:
        return _bad(f"Query {name!r} not found")
    oprid = _session_oprid(world)
    user = next((u for u in world["security"]["users"] if u["oprid"] == oprid), None)
    groups: set[str] = set()
    for pl in (user or {}).get("permlists", []) + [(user or {}).get("process_profile", "")]:
        groups |= set(adm["query"]["permlist_groups"].get(pl, []))
    allowed = q["group"] in groups or "ALL_TABLES" in groups
    record(world, "query_run", name, oprid=oprid, ok=allowed)
    if not allowed:
        return _bad(f"You are not authorized to run query {name}: record {q['records'][0]} is not in any query access group "
                    f"granted by your permission list (needs {q['group']}).")
    return {"ok": True, "message": f"{len(q['rows'])} row(s) returned", "rows": q["rows"]}


def _a_set_query_group(world, state, p, event):
    adm = _need(world)
    pl, grp = p.get("permission_list") or "", p.get("group") or ""
    if not adm or grp not in adm["query"]["groups"]:
        return _bad(f"Query access group {grp!r} not found")
    cur = adm["query"]["permlist_groups"].setdefault(pl, [])
    if p.get("remove"):
        if grp in cur:
            cur.remove(grp)
    elif grp not in cur:
        cur.append(grp)
    event(state, f"Query access list of {pl}: {', '.join(cur) or '(none)'}")
    return {"ok": True, "message": f"{pl} query access groups: {', '.join(cur) or 'none'}"}


def nv_rows(adm: dict, layout: str, scope: str) -> int:
    lay = adm["nvision"]["layouts"][layout]
    sc = adm["nvision"]["scopes"][scope]
    return 120 * len(set(lay["business_units"]) & set(sc["business_units"]))


def _a_run_nvision(world, state, p, event):
    from .peoplesoft_ops import record
    adm = _need(world)
    layout, scope = p.get("layout") or "", p.get("scope") or ""
    if not adm or layout not in adm["nvision"]["layouts"] or scope not in adm["nvision"]["scopes"]:
        return _bad("Unknown layout or scope")
    n = nv_rows(adm, layout, scope)
    adm["nvision"]["last_run"] = {"layout": layout, "scope": scope, "rows": n}
    record(world, "nvision_run", layout, scope=scope, rows=n)
    msg = f"{n} row(s) of data in the report" if n else "No data selected: the scope business units do not match the layout"
    return {"ok": True, "message": msg, "rows": n}


def _a_set_nv_scope(world, state, p, event):
    adm = _need(world)
    scope = p.get("scope") or ""
    if not adm or scope not in adm["nvision"]["scopes"]:
        return _bad(f"Scope {scope!r} not found")
    bus = [b.strip() for b in (p.get("business_units") if isinstance(p.get("business_units"), list) else str(p.get("business_units") or "").split(",")) if b.strip()]
    if not bus:
        return _bad("A scope needs at least one business unit")
    known = set(world["ops"]["business_units"])
    bad = [b for b in bus if b not in known]
    if bad:
        return _bad(f"Business unit(s) not defined: {', '.join(bad)}")
    adm["nvision"]["scopes"][scope]["business_units"] = bus
    event(state, f"nVision scope {scope}: {', '.join(bus)}")
    return {"ok": True, "message": f"Scope {scope} now covers {', '.join(bus)}"}


def _a_wf_view(world, state, p, event):
    from .peoplesoft_ops import record
    record(world, "worklist", "all")
    adm = _need(world)
    return {"ok": True, "message": "Worklist loaded", "items": adm["workflow"]["items"] if adm else []}


def _eligible(world: dict, oprid: str) -> tuple[bool, str]:
    u = next((x for x in world["security"]["users"] if x["oprid"] == oprid), None)
    if not u:
        return False, f"User {oprid} not found"
    if u.get("locked") or not u.get("enabled", True):
        return False, f"{oprid} is locked out or disabled and cannot act on the worklist"
    if "EX_APPROVER" not in u.get("roles", []):
        return False, f"{oprid} does not hold the EX_APPROVER role required to approve this transaction"
    return True, ""


def _a_wf_reassign(world, state, p, event):
    adm = _need(world)
    it = adm and next((i for i in adm["workflow"]["items"] if i["id"] == p.get("id")), None)
    if not it:
        return _bad(f"Worklist item {p.get('id')!r} not found")
    ok, why = _eligible(world, p.get("to") or "")
    if not ok:
        return _bad(why)
    it["approver"] = p["to"]
    it["history"].append(f"Reassigned to {p['to']}")
    event(state, f"Approval {it['id']} reassigned to {p['to']}")
    return {"ok": True, "message": f"{it['id']} reassigned to {p['to']}"}


def _a_wf_approve(world, state, p, event):
    from .peoplesoft_ops import _session_oprid
    adm = _need(world)
    it = adm and next((i for i in adm["workflow"]["items"] if i["id"] == p.get("id")), None)
    if not it:
        return _bad(f"Worklist item {p.get('id')!r} not found")
    me = _session_oprid(world)
    if it["approver"] != me:
        return _bad(f"Item {it['id']} is routed to {it['approver']}; {me} cannot approve it (administrators do not approve on behalf)")
    ok, why = _eligible(world, me)
    if not ok:
        return _bad(why)
    it["status"] = "approved"
    it["history"].append(f"Approved by {me}")
    return {"ok": True, "message": f"{it['id']} approved by {me}"}


def _a_ldap_set(world, state, p, event):
    adm = _need(world)
    if not adm:
        return _bad("LDAP is not configured")
    l = adm["ldap"]
    for k in ("host", "bind_dn"):
        if k in p:
            l[k] = str(p[k]).strip()
    if "port" in p:
        try:
            l["port"] = int(p["port"])
        except (TypeError, ValueError):
            return _bad("port must be a number")
    for k in ("ssl", "auth_enabled"):
        if k in p:
            l[k] = bool(p[k])
    if p.get("bind_password"):
        pw = str(p["bind_password"])
        if len(pw) < 12:
            return _bad("The directory password policy requires at least 12 characters")
        l["bind_password_set"] = True
        l["bind_state"] = "ok"
    l["tested_ok"] = False
    event(state, "Directory authentication settings saved (test the connection)")
    return {"ok": True, "message": "Directory settings saved"}


def ldap_problem(l: dict) -> str:
    if not (l["port"] == 636 and l["ssl"]):
        return f"connection to {l['host']}:{l['port']} failed: the directory listens for TLS on 636 and plaintext is refused on 389"
    if l["bind_state"] != "ok":
        return f"bind as {l['bind_dn']} failed: LDAP error 49, data 773 (password expired)"
    return ""


def _a_ldap_test(world, state, p, event):
    from .peoplesoft_ops import record
    adm = _need(world)
    l = adm["ldap"]
    why = ldap_problem(l)
    l["tested_ok"] = not why
    l["last_test"] = why or "bind succeeded"
    record(world, "ldap_test", "ok" if not why else "fail")
    if why:
        return _bad("Test failed: " + why)
    return {"ok": True, "message": "Test passed: bind succeeded"}


def _a_ldap_login(world, state, p, event):
    adm = _need(world)
    l = adm["ldap"]
    if not l["auth_enabled"]:
        return _bad("Directory authentication is disabled: users fall back to local passwords (policy violation)")
    why = ldap_problem(l)
    if why:
        return _bad("Sign-on failed: " + why)
    from .peoplesoft_ops import record
    record(world, "ldap_login", p.get("oprid") or "")
    return {"ok": True, "message": f"{p.get('oprid') or 'user'} authenticated against the directory"}


def _a_set_category_max(world, state, p, event):
    ops = world["ops"]
    srv = next((s for s in ops["servers"] if s["name"] == p.get("server")), None)
    cat = p.get("category") or ""
    if not srv or cat not in srv["categories"]:
        return _bad("Unknown server or process category")
    try:
        n = int(p.get("max"))
    except (TypeError, ValueError):
        return _bad("max must be a number")
    if n < 0 or n > 20:
        return _bad("Max Concurrent must be between 0 and 20")
    srv["categories"][cat] = n
    event(state, f"Server {srv['name']} category {cat}: Max Concurrent {n}")
    return {"ok": True, "message": f"{srv['name']} / {cat}: Max Concurrent {n}"}


def _a_view_repo(world, state, p, event):
    from .peoplesoft_ops import record
    adm = _need(world)
    record(world, "repo", "view")
    return {"ok": True, "message": f"Report repository: {repo_used_gb(adm):.0f} of {adm['repo']['capacity_gb']} GB used"}


def _a_purge_reports(world, state, p, event):
    adm = _need(world)
    try:
        days = int(p.get("older_than_days"))
    except (TypeError, ValueError):
        return _bad("older_than_days must be a number")
    if days < 1:
        return _bad("older_than_days must be at least 1")
    reps = adm["repo"]["reports"]
    keep = [r for r in reps if r["age_days"] < days]
    n = len(reps) - len(keep)
    adm["repo"]["reports"] = keep
    event(state, f"Report repository purge: {n} report(s) older than {days} days removed", "warning")
    return {"ok": True, "message": f"{n} report(s) older than {days} days removed", "removed": n}


# ── psadmin / tmadmin command line ──────────────────────────────────────────

_DOMAIN_ALIAS = {"hcm92": "APPSRV", "appsrv": "APPSRV", "web": "WEB", "peoplesoft": "WEB", "hcm92nt": "PRCS_PSNT", "psnt": "PRCS_PSNT",
                 "hcm92ux": "PRCS_PSUNX", "psunx": "PRCS_PSUNX", "prcs_psnt": "PRCS_PSNT", "prcs_psunx": "PRCS_PSUNX"}


def _domain_id(token: str) -> str | None:
    return _DOMAIN_ALIAS.get((token or "").lower())


def cli(world: dict, state: dict, line: str, event) -> dict:
    """A deliberately small psadmin / tmadmin: status, boot, shutdown, purge, restart, and Tuxedo psr / pq / pclt."""
    from .peoplesoft_ops import _a_domain_admin
    adm = adm_of(world) or ensure(world)
    ops = world["ops"]
    toks = line.strip().split()
    if not toks:
        return {"ok": True, "output": ""}
    prog = toks[0].lower()
    if prog == "tmadmin":
        sub = (toks[1] if len(toks) > 1 else "").lower().lstrip("-")
        app = ops["domains"]["APPSRV"]
        if app["status"] != "running":
            return {"ok": False, "output": "tmadmin: TMADMIN_CAT:296: ERROR: Cannot find the bulletin board: the application server domain is down"}
        mx = int(app["running_cfg"].get("PSAPPSRV_MAX", 10))
        mn = int(app["running_cfg"].get("PSAPPSRV_MIN", 3))
        load = int(adm["load_users"])
        busy = min(mx, math.ceil(load / USERS_PER_PSAPPSRV))
        queued = max(0, load - mx * USERS_PER_PSAPPSRV)
        from .peoplesoft_ops import record
        record(world, "tmadmin", sub or "psr")
        if sub in ("psr", "printserver"):
            rows = ["Prog Name      Queue Name  Grp Name      ID RqDone Load Done Current Service",
                    "-------------- ----------- --------- ----- ------ --------- ---------------"]
            for i in range(1, mx + 1):
                state_s = "ICPanel" if i <= busy else "( IDLE )"
                rows.append(f"PSAPPSRV.exe   APPQ        APPSRV     {i:>3} {1000 + i * 37:>6} {i * 400:>9} {state_s}" + ("" if i > mn else "  (min)"))
            return {"ok": True, "output": "\n".join(rows)}
        if sub in ("pq", "printqueue"):
            return {"ok": True, "output": ("Prog Name      Queue Name  # Serve Wk Queued # Queued Ave. Len Machine\n"
                                           "-------------- ----------- ------- ---------- -------- -------- --------\n"
                                           f"PSAPPSRV.exe   APPQ        {mx:>7} {queued:>10} {queued:>8} {queued:>8} psapp01")}
        if sub in ("pclt", "printclient"):
            return {"ok": True, "output": f"Client Name   Cur Ops Queued\n{load} connected clients (Jolt)"}
        return {"ok": False, "output": "tmadmin: usage: tmadmin psr | pq | pclt"}
    if prog == "psadmin":
        opts = {}
        i = 1
        while i < len(toks):
            if toks[i].startswith("-") and i + 1 < len(toks):
                opts[toks[i][1:]] = toks[i + 1]
                i += 2
            else:
                i += 1
        verb = (opts.get("c") or "").lower()
        dom_id = _domain_id(opts.get("d", ""))
        if verb not in ("status", "boot", "shutdown", "purge", "restart", "cfg") or dom_id is None:
            return {"ok": False, "output": "psadmin: usage: psadmin -c status|boot|shutdown|restart|purge|cfg -d <domain> "
                                           "(domains: HCM92, peoplesoft, HCM92NT, HCM92UX)"}
        dom = ops["domains"][dom_id]
        if verb == "status":
            from .peoplesoft_ops import record
            record(world, "psadmin_status", dom_id)
            out = [f"Domain {dom_id}: {dom['label']}", f"  state: {dom['status'].upper()}   uptime: {uptime(dom)}   boot: {dom.get('boot_epoch', 1)}"]
            for k, v in dom["running_cfg"].items():
                saved = dom["cfg"].get(k)
                out.append(f"  {k} = {v}" + (f"   (saved: {saved}, takes effect after restart)" if saved != v else ""))
            return {"ok": True, "output": "\n".join(out)}
        if verb == "cfg":
            return {"ok": True, "output": "\n".join(f"{k}={v}" for k, v in dom["cfg"].items()) or "(no settings)"}
        op = {"boot": "start", "shutdown": "stop", "purge": "purge", "restart": "restart"}[verb]
        res = _a_domain_admin(world, state, {"domain": dom_id, "op": op}, event)
        return {"ok": res.get("ok", False), "output": res.get("message") or res.get("error") or ""}
    return {"ok": False, "output": f"{toks[0]}: command not found (this console provides psadmin and tmadmin)"}


def _a_ps_cli(world, state, p, event):
    res = cli(world, state, str(p.get("line") or ""), event)
    return {"ok": res["ok"], "message": res["output"].splitlines()[0] if res["output"] else "", "output": res["output"],
            **({} if res["ok"] else {"error": res["output"]})}


ACTIONS = {
    "ts_add_datafile": _a_ts_add_datafile, "ts_autoextend": _a_ts_autoextend, "purge_table": _a_purge_table,
    "run_query": _a_run_query, "set_query_group": _a_set_query_group, "run_nvision": _a_run_nvision,
    "set_nv_scope": _a_set_nv_scope, "wf_view": _a_wf_view, "wf_reassign": _a_wf_reassign, "wf_approve": _a_wf_approve,
    "ldap_set": _a_ldap_set, "ldap_test": _a_ldap_test, "ldap_login": _a_ldap_login, "set_category_max": _a_set_category_max,
    "view_repo": _a_view_repo, "purge_reports": _a_purge_reports, "ps_cli": _a_ps_cli,
}
OUT_OF_BAND = {"ps_cli", "ts_add_datafile", "ts_autoextend", "purge_table", "ldap_set", "ldap_test", "ldap_login"}


def view(world: dict) -> dict | None:
    adm = adm_of(world)
    if adm is None:
        return None
    ok, why = perf(world)
    return {
        "load_users": adm["load_users"], "perf_ok": ok, "perf_why": why,
        "appsrv_capacity": appsrv_capacity(world), "heap_needed_mb": heap_needed(world), "host_ram_gb": HOST_RAM_GB,
        "cache": adm["cache"], "tablespaces": adm["tablespaces"], "tables": adm["tables"],
        "query": {"queries": [{"name": q["name"], "group": q["group"]} for q in adm["query"]["queries"]],
                  "groups": adm["query"]["groups"], "permlist_groups": adm["query"]["permlist_groups"]},
        "nvision": adm["nvision"], "workflow": adm["workflow"], "ldap": adm["ldap"],
        "repo": {"capacity_gb": adm["repo"]["capacity_gb"], "used_gb": repo_used_gb(adm), "reports": adm["repo"]["reports"]},
        "uptime": {k: {"uptime": uptime(d), "boot": d.get("boot_epoch", 1)} for k, d in world["ops"]["domains"].items()},
    }

