"""PeopleSoft administration model for graded labs: Process Scheduler, PSADMIN domains, Integration Broker, security.

This is a training model of PeopleTools 8.5x administration, not Oracle software. It is installed under ``world["ops"]``
only for graded (``psft-*``) labs; the flat legacy world that the older ``ps-*`` labs read is left untouched.

What is modelled, with the PeopleBooks term for each (Oracle PeopleTools Process Scheduler / Integration Broker guides):
  - Process Monitor request statuses: Queued, Initiated, Processing, Success, Error, No Success, Hold, Cancelled, Blocked.
    A request stays Queued until a Process Scheduler *server agent* picks it up; the Server List shows Running / Down.
    "No Success" is the restartable state of an Application Engine program that was interrupted, e.g. when the
    scheduler server stopped under it; "Error" is not restartable: fix the cause and submit a new request.
  - Request dispatch outcome is computed from world state (server domain, run control record, business unit / ledger
    group / SetID control, output destination, report distribution node), never from a flag a button clears.
  - PSADMIN domains (application server, PIA web server, Process Scheduler). A configuration change only takes effect
    when the domain is restarted (``cfg`` is what is saved, ``running_cfg`` is what is live).
  - Integration Broker: gateway (URL + loaded connectors), nodes (active + ping), queues (Run / Pause, ordered),
    routings, and the Service Operations Monitor message statuses New, Done, Error, Retry, Timeout, Cancel. In an
    ordered queue an Error / Timeout / Edited message blocks the messages behind it.
  - Security: user profile Process Profile and Row Security permission lists, permission-list process groups.
  - A read-only SQL console over simplified PeopleTools tables.

The legacy one-click verbs (rerun_process, run_process, restart_ib_node, activate_node, start_node) are refused in a
graded lab: they clear a fault flag without the work.
"""

from __future__ import annotations

import copy
import re
import time
from typing import Any

from . import peoplesoft_adm as adm_mod

GRADED_REFUSAL = ("This lab is graded on the real state of the PeopleSoft environment. One-click fix verbs (rerun, "
                  "restart node) are disabled: find the cause (Server List, message log, Service Operations Monitor, "
                  "SQL) and correct it where it lives.")

REFUSED_LEGACY = {"rerun_process", "rerun", "restart_process", "run_process", "run",
                  "restart_ib_node", "activate_node", "start_node"}

STATUS_LABEL = {"queued": "Queued", "initiated": "Initiated", "processing": "Processing", "success": "Success",
                "error": "Error", "no_success": "No Success", "hold": "Hold", "cancelled": "Cancelled",
                "blocked": "Blocked", "running": "Processing"}

# Actions that work even when the PIA web/app tier is unreachable (they run in PSADMIN / SQL*Plus, not in the browser).
OUT_OF_BAND = {"domain_admin", "domain_configure", "view_domain", "run_sql", "view_servers", "reset"}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _ago(seconds: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - seconds))


# ---------------------------------------------------------------------------------------------------------------------
# base world
# ---------------------------------------------------------------------------------------------------------------------

def _definitions() -> dict:
    return {
        "GL_JOURNAL_POST": {"type": "Application Engine", "category": "Application Engine", "group": "GLPOST",
                            "os": ["Unix", "Windows"], "restartable": True, "report": False,
                            "params": ["BUSINESS_UNIT", "LEDGER_GROUP"], "setid_groups": ["GL_LEDGER", "GL_CALENDAR"]},
        "AP_PSTVCHR": {"type": "Application Engine", "category": "Application Engine", "group": "APPOST",
                       "os": ["Unix", "Windows"], "restartable": True, "report": False, "params": [], "setid_groups": []},
        "PAYROLL_CALC": {"type": "Application Engine", "category": "Application Engine", "group": "PAYROLL",
                         "os": ["Unix", "Windows"], "restartable": True, "report": False, "params": [], "setid_groups": []},
        "XRFWIN": {"type": "SQR Report", "category": "SQR Report", "group": "XRFGRP", "os": ["Windows"],
                   "restartable": False, "report": True, "params": [], "setid_groups": []},
    }


def new_ops() -> dict:
    gw_url = "http://psweb01:8000/PSIGW/PeopleSoftListeningConnector"
    return {
        "domains": {
            "APPSRV": {"label": "Application Server domain HCM92 (PSAPPSRV, JSL)", "kind": "app", "status": "running",
                       "cfg": {"JSL_PORT": 9010, "PUBSUB": "Yes"}, "running_cfg": {"JSL_PORT": 9010, "PUBSUB": "Yes"},
                       "recycles": 0},
            "WEB": {"label": "PIA web server domain peoplesoft (WebLogic)", "kind": "web", "status": "running",
                    "cfg": {"HTTP_PORT": 8000, "PSSERVER_PORT": 9010},
                    "running_cfg": {"HTTP_PORT": 8000, "PSSERVER_PORT": 9010}, "recycles": 0},
            "PRCS_PSNT": {"label": "Process Scheduler domain HCM92NT (server PSNT)", "kind": "prcs", "status": "running",
                          "cfg": {}, "running_cfg": {}, "recycles": 0},
            "PRCS_PSUNX": {"label": "Process Scheduler domain HCM92UX (server PSUNX)", "kind": "prcs", "status": "running",
                           "cfg": {}, "running_cfg": {}, "recycles": 0},
        },
        "servers": [
            {"name": "PSNT", "os": "Windows", "domain": "PRCS_PSNT", "hung": False, "distribution_node": "PSFT_RPT",
             "categories": {"Application Engine": 5, "SQR Report": 5}, "output_dirs": ["/psoft/out/hcm", "/psoft/out/fin"]},
            {"name": "PSUNX", "os": "Unix", "domain": "PRCS_PSUNX", "hung": False, "distribution_node": "PSFT_RPT",
             "categories": {"Application Engine": 5, "SQR Report": 5}, "output_dirs": ["/psoft/out/hcm", "/psoft/out/fin"]},
        ],
        "definitions": _definitions(),
        "run_controls": [
            {"id": "gl_post_jun", "oprid": "PS", "process": "GL_JOURNAL_POST",
             "params": {"BUSINESS_UNIT": "US001", "LEDGER_GROUP": "ACTUALS"}},
            {"id": "gl_post_eu", "oprid": "PS", "process": "GL_JOURNAL_POST",
             "params": {"BUSINESS_UNIT": "EU001", "LEDGER_GROUP": "ACTUALS"}},
            {"id": "fin_gl_post", "oprid": "FINUSER", "process": "GL_JOURNAL_POST",
             "params": {"BUSINESS_UNIT": "US001", "LEDGER_GROUP": "ACTUALS"}},
            {"id": "gl_nightly", "oprid": "PS", "process": "GL_JOURNAL_POST",
             "params": {"BUSINESS_UNIT": "US001", "LEDGER_GROUP": "ACTUALS"}},
            {"id": "xref", "oprid": "PS", "process": "XRFWIN", "params": {}},
            {"id": "payroll_biweekly", "oprid": "PS", "process": "PAYROLL_CALC", "params": {}},
        ],
        "recurrences": [{"name": "WEEKLY_SUN", "every_hours": 168, "start_time": "01:00", "active": True}],
        "report_nodes": {"PSFT_RPT": {"host": "psweb01", "port": 8000, "protocol": "http"}},
        "business_units": {"US001": {"descr": "United States", "default_setid": "SHARE"},
                           "EU001": {"descr": "Europe", "default_setid": "SHARE"}},
        "setids": ["SHARE", "US001", "EU001"],
        "ledger_groups": ["ACTUALS", "BUDGETS"],
        "set_control": [
            {"business_unit": "US001", "record_group": "GL_LEDGER", "setid": "SHARE"},
            {"business_unit": "US001", "record_group": "GL_CALENDAR", "setid": "SHARE"},
        ],
        "ib": {
            "gateways": [{"id": "LOCAL", "url": gw_url, "connectors_loaded": True}],
            "queues": [{"name": "PERSON_Q", "status": "run", "ordered": True},
                       {"name": "FIN_Q", "status": "run", "ordered": True}],
            "service_ops": [{"name": "PERSON_BASIC_SYNC", "active": True, "queue": "PERSON_Q"},
                            {"name": "VOUCHER_PUB", "active": True, "queue": "FIN_Q"}],
            "routings": [
                {"id": "PERSON_BASIC_SYNC_HR_EP", "service_op": "PERSON_BASIC_SYNC", "sender": "PSFT_HR",
                 "receiver": "PSFT_EP", "active": True},
                {"id": "VOUCHER_PUB_EP_HR", "service_op": "VOUCHER_PUB", "sender": "PSFT_EP", "receiver": "PSFT_HR",
                 "active": True},
            ],
            "messages": [],
            "next_msg": 3001,
        },
        "rowsec_classes": {"HCRS_ALL": {"descr": "All departments", "depts": "*"},
                           "HCRS_ITOPS": {"descr": "IT and Infrastructure", "depts": ["IT"]},
                           "HCRS_FIN": {"descr": "Finance", "depts": ["FIN"]},
                           "HCRS_EXEC": {"descr": "Executive", "depts": ["EXEC"]}},
        "job_rows": [
            {"emplid": "00001001", "name": "Ada Lovelace", "dept": "IT"},
            {"emplid": "00001002", "name": "Grace Hopper", "dept": "IT"},
            {"emplid": "00002001", "name": "Meera Iyer", "dept": "FIN"},
            {"emplid": "00002002", "name": "Tom Becker", "dept": "FIN"},
            {"emplid": "00002003", "name": "Lina Park", "dept": "FIN"},
            {"emplid": "00009001", "name": "Chief Executive", "dept": "EXEC"},
        ],
        "evidence": [],
        "last_search": None,
        "next_instance": 1010,
    }


def install(world: dict) -> dict:
    """Attach the ops sub-world and the security extensions (process groups, process profile, row security)."""
    ops = new_ops()
    world["ops"] = ops
    sec = world["security"]
    extra = {"PTPT_ALLPRCS": ["GLPOST", "APPOST", "XRFGRP", "PAYROLL", "SECADM"],
             "HCPRCS1": ["XRFGRP"], "FNPRCS1": ["APPOST"]}
    for pid, groups in extra.items():
        sec["permission_lists"].append({"id": pid, "name": pid, "description": "Process profile", "permissions": [],
                                        "components": [], "process_groups": list(groups)})
    for pl in sec["permission_lists"]:
        pl.setdefault("process_groups", [])
    prof = {"PS": ("PTPT_ALLPRCS", "HCRS_ALL"), "HCMADMIN": ("HCPRCS1", "HCRS_ALL"), "FINUSER": ("FNPRCS1", "HCRS_FIN")}
    for u in sec["users"]:
        pp, rs = prof.get(u["oprid"], ("", ""))
        u["process_profile"], u["rowsec"] = pp, rs
    sec["users"].append({"oprid": "CONTRACT1", "name": "Contract AP Clerk", "roles": ["FIN_ANALYST"], "locked": False,
                         "enabled": True, "email": "contract1@fixitlab.example", "failed_logins": 0,
                         "process_profile": "FNPRCS1", "rowsec": "HCRS_FIN"})
    return ops


# ---------------------------------------------------------------------------------------------------------------------
# lookups and derived state
# ---------------------------------------------------------------------------------------------------------------------

def ops_of(world: dict) -> dict | None:
    return world.get("ops")


def find_server(ops: dict, name: str) -> dict | None:
    return next((s for s in ops["servers"] if s["name"].lower() == (name or "").lower()), None)


def find_run(world: dict, instance: Any) -> dict | None:
    try:
        inst = int(instance)
    except (TypeError, ValueError):
        return None
    return next((r for r in world["process"]["runs"] if r["instance"] == inst), None)


def find_user(world: dict, oprid: str) -> dict | None:
    return next((u for u in world["security"]["users"] if u["oprid"].lower() == (oprid or "").lower()), None)


def find_permlist(world: dict, pid: str) -> dict | None:
    return next((p for p in world["security"]["permission_lists"] if p["id"].lower() == (pid or "").lower()), None)


def find_node(world: dict, name: str) -> dict | None:
    return next((n for n in world["integration"]["nodes"] if n["name"].lower() == (name or "").lower()), None)


def find_rc(ops: dict, rc_id: str, oprid: str | None = None) -> dict | None:
    rcs = [r for r in ops["run_controls"] if r["id"].lower() == (rc_id or "").lower()]
    if oprid:
        mine = [r for r in rcs if r["oprid"].lower() == oprid.lower()]
        if mine:
            return mine[0]
    return rcs[0] if rcs else None


def server_status(ops: dict, srv: dict) -> str:
    return "Running" if ops["domains"][srv["domain"]]["status"] == "running" else "Down"


def server_view(ops: dict, srv: dict) -> dict:
    running = server_status(ops, srv) == "Running"
    age = 7200 + 480 if srv.get("hung") else (6 if running else None)
    return {"name": srv["name"], "os": srv["os"], "domain": srv["domain"], "status": server_status(ops, srv),
            "last_update": _ago(age) if age is not None else "", "heartbeat_age_s": age,
            "distribution_node": srv["distribution_node"], "categories": dict(srv["categories"]),
            "output_dirs": list(srv["output_dirs"])}


def process_groups_of(world: dict, user: dict | None) -> set[str]:
    if not user:
        return set()
    pl = find_permlist(world, user.get("process_profile", ""))
    return set((pl or {}).get("process_groups") or [])


def effective_process_groups(world: dict, oprid: str) -> set[str]:
    return process_groups_of(world, find_user(world, oprid))


def visible_depts(ops: dict, user: dict | None) -> set[str] | str:
    cls = (ops["rowsec_classes"].get((user or {}).get("rowsec", "")) or {}).get("depts")
    if cls == "*":
        return "*"
    return set(cls or [])


def visible_job_rows(world: dict, oprid: str) -> list[dict]:
    ops = world["ops"]
    depts = visible_depts(ops, find_user(world, oprid))
    return [r for r in ops["job_rows"] if depts == "*" or r["dept"] in depts]


def pia_available(world: dict) -> tuple[bool, str]:
    d = world["ops"]["domains"]
    if d["APPSRV"]["status"] != "running":
        return False, "Unable to connect to the application server: the PSAPPSRV domain HCM92 is down."
    if d["WEB"]["status"] != "running":
        return False, "The PIA web server (WebLogic) is down: the browser cannot reach the sign-in page."
    want = d["WEB"]["running_cfg"]["PSSERVER_PORT"]
    have = d["APPSRV"]["running_cfg"]["JSL_PORT"]
    if want != have:
        return False, (f"Unable to connect to the application server: the web profile points at port {want} but the "
                       f"domain's Jolt listener (JSL) is on port {have}.")
    return True, ""


def ib_domain_active(world: dict) -> bool:
    app = world["ops"]["domains"]["APPSRV"]
    return app["status"] == "running" and app["running_cfg"].get("PUBSUB") == "Yes"


def gateway_ok(world: dict, gw: dict) -> tuple[bool, str]:
    web = world["ops"]["domains"]["WEB"]
    port = web["running_cfg"]["HTTP_PORT"]
    want = f"http://psweb01:{port}/PSIGW/PeopleSoftListeningConnector"
    if web["status"] != "running" or gw["url"].rstrip("/") != want:
        return False, f"Gateway {gw['id']}: connection refused to {gw['url']} (no listener there)"
    if not gw.get("connectors_loaded"):
        return False, f"Gateway {gw['id']}: reachable, but no target connectors are loaded (run Load Gateway Connectors)"
    return True, "Gateway reachable, connectors loaded"


def node_ping(world: dict, node: dict) -> tuple[bool, str]:
    if node.get("status") != "active":
        return False, f"Node {node['name']} is not active (Active Node is cleared on the node definition)"
    gw = next((g for g in world["ops"]["ib"]["gateways"] if g["id"] == node.get("gateway_id", "LOCAL")), None)
    if gw is None:
        return False, f"Node {node['name']} has no gateway assigned"
    ok, why = gateway_ok(world, gw)
    return (True, f"Ping to {node['name']} succeeded") if ok else (False, why)


def dist_reachable(world: dict, node_name: str) -> tuple[bool, str]:
    ops = world["ops"]
    rn = ops["report_nodes"].get(node_name)
    if not rn:
        return False, f"Distribution node {node_name} is not defined"
    web = ops["domains"]["WEB"]
    full = adm_mod.repo_block(world)
    if full:
        return False, full
    if web["status"] == "running" and rn["host"] == "psweb01" and rn["port"] == web["running_cfg"]["HTTP_PORT"]:
        return True, ""
    return False, f"Report repository post failed: connection refused to {rn['protocol']}://{rn['host']}:{rn['port']}"


def saw(world: dict, kind: str, target: str | None = None, **extra: Any) -> bool:
    for ev in world["ops"]["evidence"]:
        if ev["kind"] == kind and (target is None or str(ev.get("target")) == str(target)) \
                and all(ev.get(k) == v for k, v in extra.items()):
            return True
    return False


def record(world: dict, kind: str, target: Any = "", **extra: Any) -> None:
    ev = world["ops"]["evidence"]
    ev.append({"kind": kind, "target": str(target), **extra})
    del ev[:-200]


# ---------------------------------------------------------------------------------------------------------------------
# Process Scheduler dispatch
# ---------------------------------------------------------------------------------------------------------------------

def new_request(world: dict, name: str, *, run_control: str, server: str, oprid: str, output_type: str = "Web",
                output_dest: str = "", recurrence: str = "", status: str = "queued", scheduled: bool = False) -> dict:
    ops = world["ops"]
    d = ops["definitions"][name]
    inst = max(ops["next_instance"], world["process"]["next_instance"])
    ops["next_instance"] = world["process"]["next_instance"] = inst + 1
    run = {"instance": inst, "name": name, "process_type": d["type"], "status": status, "server": server,
           "run_control": run_control, "distribution": "N/A", "message": "", "run_datetime": _now(), "ops": True,
           "oprid": oprid, "output_type": output_type, "output_dest": output_dest, "recurrence": recurrence,
           "scheduled": scheduled, "message_log": [f"Process {name} instance {inst} submitted by {oprid} to {server}"],
           "trace": [], "wait": ""}
    world["process"]["runs"].insert(0, run)
    return run


def _fail(run: dict, msg: str, trace: list[str] | None = None) -> None:
    run["status"] = "error"
    run["message"] = msg
    run["wait"] = ""
    run["message_log"].append(f"Process terminated: {msg}")
    run["trace"] = trace or [f"-- {run['name']}.MAIN.Step01 (SQL)", f"-- {msg}"]


def _try_run(world: dict, run: dict) -> None:
    ops = world["ops"]
    d = ops["definitions"].get(run["name"])
    srv = find_server(ops, run["server"])
    if d is None or srv is None:
        return _fail(run, f"Process definition or server not found ({run['name']} / {run['server']})")
    dom = ops["domains"][srv["domain"]]
    if dom["status"] != "running":
        run["wait"] = f"Process Scheduler server {srv['name']} is Down; request stays Queued"
        return
    if srv.get("hung"):
        run["wait"] = (f"Server {srv['name']} shows Running but its agent has not updated PSSERVERSTAT; "
                       "request is not picked up")
        return
    if int(srv["categories"].get(d["category"], 5)) <= 0:
        run["wait"] = f"Process category {d['category']} has Max Concurrent 0 on server {srv['name']}"
        return
    run["wait"] = ""
    run["status"] = "processing"
    if srv["os"] not in d["os"]:
        return _fail(run, f"Process type {d['type']} is not defined for operating system {srv['os']}")
    rc = find_rc(ops, run["run_control"], run.get("oprid"))
    trace = [f"-- {run['name']} started on {srv['name']}", f"-- run control {run['run_control']}"]
    if d["params"]:
        if rc is None:
            return _fail(run, f"Run control record not found for run control ID {run['run_control']}", trace)
        p = rc["params"]
        bu, lg = p.get("BUSINESS_UNIT", ""), p.get("LEDGER_GROUP", "")
        trace.append(f"SELECT 'X' FROM PS_BUS_UNIT_TBL_GL WHERE BUSINESS_UNIT = '{bu}'")
        if bu not in ops["business_units"]:
            return _fail(run, f"Business unit {bu} is not defined in PS_BUS_UNIT_TBL_GL", trace)
        trace.append(f"SELECT 'X' FROM PS_LED_GRP_TBL WHERE LEDGER_GROUP = '{lg}'")
        if lg not in ops["ledger_groups"]:
            return _fail(run, f"Ledger group {lg} is not defined in PS_LED_GRP_TBL (run control {rc['id']})", trace)
        for rg in d["setid_groups"]:
            trace.append(f"SELECT SETID FROM PS_SET_CNTRL_REC WHERE SETCNTRLVALUE = '{bu}' AND REC_GROUP_ID = '{rg}'")
            if not any(r["business_unit"] == bu and r["record_group"] == rg for r in ops["set_control"]):
                return _fail(run, f"SetID not found for business unit {bu}, record group {rg} (SET_CNTRL_REC)", trace)
    ora = adm_mod.run_check(world, run)
    if ora:
        return _fail(run, ora, trace + [f"-- {ora}"])
    if run["output_type"] == "File" and run["output_dest"] not in srv["output_dirs"]:
        return _fail(run, f"Unable to write output to {run['output_dest'] or '(blank)'}: directory does not exist or is "
                          "not writable by the Process Scheduler", trace)
    run["status"] = "success"
    run["message"] = ""
    run["message_log"].append(f"Process {run['name']} completed with return code 0")
    run["trace"] = trace + ["-- completed, return code 0"]
    run["run_datetime"] = _now()
    if d["report"]:
        ok, why = dist_reachable(world, srv["distribution_node"])
        run["distribution"] = "posted" if ok else "not_posted"
        run["dist_detail"] = why or f"Posted to report repository via node {srv['distribution_node']}"
        if not ok:
            run["message_log"].append(why)
    if run.get("recurrence") and not run.get("scheduled"):
        rec = next((r for r in ops["recurrences"] if r["name"] == run["recurrence"]), None)
        if rec and rec.get("active"):
            nxt = new_request(world, run["name"], run_control=run["run_control"], server=run["server"],
                              oprid=run["oprid"], recurrence=run["recurrence"], scheduled=True)
            nxt["message_log"].append(f"Next occurrence scheduled by recurrence {rec['name']} "
                                      f"(every {rec['every_hours']}h at {rec['start_time']})")


def pump_processes(world: dict) -> None:
    for run in sorted(world["process"]["runs"], key=lambda r: r["instance"]):
        if run.get("ops") and run["status"] == "queued" and not run.get("scheduled"):
            _try_run(world, run)


def _orphan(world: dict, srv: dict) -> None:
    for run in world["process"]["runs"]:
        if run.get("ops") and run["server"] == srv["name"] and run["status"] in ("initiated", "processing"):
            run["orphaned"] = True


def _resolve_orphans(world: dict, srv: dict) -> None:
    ops = world["ops"]
    for run in world["process"]["runs"]:
        if not (run.get("ops") and run["server"] == srv["name"] and run.pop("orphaned", False)):
            continue
        d = ops["definitions"].get(run["name"], {})
        if d.get("restartable"):
            run["status"], run["message"] = "no_success", "Process was running when the Process Scheduler server stopped"
        else:
            run["status"], run["message"] = "error", "Process was running when the Process Scheduler server stopped"
        run["message_log"].append("Agent recovery: " + run["message"])


# ---------------------------------------------------------------------------------------------------------------------
# Integration Broker pump (Service Operations Monitor)
# ---------------------------------------------------------------------------------------------------------------------

def add_message(world: dict, service_op: str, sender: str, receiver: str, status: str = "new", error: str = "") -> dict:
    ib = world["ops"]["ib"]
    op = next(o for o in ib["service_ops"] if o["name"] == service_op)
    m = {"id": f"MSG-{ib['next_msg']}", "service_op": service_op, "queue": op["queue"], "sender": sender,
         "receiver": receiver, "status": status, "error": error, "note": ""}
    ib["next_msg"] += 1
    ib["messages"].append(m)
    return m


def pump_ib(world: dict) -> None:
    ib = world["ops"]["ib"]
    queues = {q["name"]: q for q in ib["queues"]}
    for m in ib["messages"]:
        if m["status"] not in ("new", "retry"):
            continue
        q = queues.get(m["queue"], {})
        if not ib_domain_active(world):
            m["note"] = "No dispatcher is active: the pub/sub servers of the domain are inactive"
            continue
        if q.get("status") == "pause":
            m["note"] = f"Queue {m['queue']} is paused"
            continue
        if q.get("ordered") and any(o is not m and o["queue"] == m["queue"] and o["id"] < m["id"]
                                    and o["status"] in ("error", "timeout", "edited") for o in ib["messages"]):
            m["note"] = f"Queue {m['queue']} is blocked by an earlier message in Error"
            continue
        op = next((o for o in ib["service_ops"] if o["name"] == m["service_op"]), None)
        if not op or not op["active"]:
            m["status"], m["error"], m["note"] = "error", f"Service operation {m['service_op']} is inactive", ""
            continue
        routing = next((r for r in ib["routings"] if r["service_op"] == m["service_op"] and r["sender"] == m["sender"]
                        and r["receiver"] == m["receiver"]), None)
        if routing is None or not routing["active"]:
            m["status"] = "error"
            m["error"] = f"No active routing for {m['service_op']} from {m['sender']} to {m['receiver']}"
            m["note"] = ""
            continue
        node = find_node(world, m["receiver"])
        if node is None:
            m["status"], m["error"], m["note"] = "error", f"Receiving node {m['receiver']} is not defined", ""
            continue
        ok, why = node_ping(world, node)
        if not ok:
            m["status"], m["error"], m["note"] = "retry", why, "Retry is automatic once an internal ping succeeds"
            continue
        m["status"], m["error"], m["note"] = "done", "", ""


def pump(world: dict) -> None:
    pump_processes(world)
    pump_ib(world)


# ---------------------------------------------------------------------------------------------------------------------
# SQL console (read-only, simplified)
# ---------------------------------------------------------------------------------------------------------------------

def _tables(world: dict) -> dict[str, list[dict]]:
    ops = world["ops"]
    sec = world["security"]
    runs = [r for r in world["process"]["runs"]]
    return {
        "PSPRCSRQST": [{"PRCSINSTANCE": r["instance"], "PRCSNAME": r["name"], "PRCSTYPE": r.get("process_type", ""),
                        "RUNSTATUS": STATUS_LABEL.get(r["status"], r["status"]),
                        "DISTSTATUS": {"posted": "Posted", "not_posted": "Not Posted"}.get(r.get("distribution"), "N/A"),
                        "SERVERNAMERUN": r.get("server", ""), "RUNCNTLID": r.get("run_control", ""),
                        "OPRID": r.get("oprid", "PS")} for r in runs],
        "PSSERVERSTAT": [{"SERVERNAME": s["name"], "SERVERSTATUS": server_view(ops, s)["status"],
                          "OPSYS": s["os"], "LASTUPDDTTM": server_view(ops, s)["last_update"],
                          "DISTNODENAME": s["distribution_node"]} for s in ops["servers"]],
        "PS_MESSAGE_LOG": [{"PROCESS_INSTANCE": r["instance"], "MESSAGE_SEQ": i + 1, "MESSAGE_TEXT": line}
                           for r in runs for i, line in enumerate(r.get("message_log") or [])],
        "SET_CNTRL_REC": [{"SETCNTRLVALUE": r["business_unit"], "REC_GROUP_ID": r["record_group"], "SETID": r["setid"]}
                          for r in ops["set_control"]],
        "PS_BUS_UNIT_TBL_GL": [{"BUSINESS_UNIT": k, "DESCR": v["descr"], "DEFAULT_SETID": v["default_setid"]}
                               for k, v in ops["business_units"].items()],
        "PS_LED_GRP_TBL": [{"LEDGER_GROUP": g} for g in ops["ledger_groups"]],
        "PSOPRDEFN": [{"OPRID": u["oprid"], "ACCTLOCK": 1 if u.get("locked") else 0,
                       "PRCSPRFLCLS": u.get("process_profile", ""), "ROWSECCLASS": u.get("rowsec", "")}
                      for u in sec["users"]],
        "PSROLEUSER": [{"ROLEUSER": u["oprid"], "ROLENAME": r} for u in sec["users"] for r in u["roles"]],
        "PSROLECLASS": [{"ROLENAME": r["id"], "CLASSID": c} for r in sec["roles"] for c in r["permission_lists"]],
        "PSPRCSPRFL_GROUPS": [{"CLASSID": p["id"], "PRCSGRP": g} for p in sec["permission_lists"]
                              for g in p.get("process_groups", [])],
        "PSQUEUEDEFN": [{"QUEUENAME": q["name"], "QUEUESTATUS": q["status"].capitalize(),
                         "ORDERED": "Y" if q["ordered"] else "N"} for q in ops["ib"]["queues"]],
        "PSMSGNODEDEFN": [{"MSGNODENAME": n["name"], "ACTIVE_NODE": "Y" if n.get("status") == "active" else "N",
                           "GATEWAY_ID": n.get("gateway_id", "LOCAL")} for n in world["integration"]["nodes"]],
        "PSAPMSGPUBHDR": [{"MESSAGE_ID": m["id"], "IB_OPERATIONNAME": m["service_op"], "QUEUENAME": m["queue"],
                           "PUBSTATUS": m["status"].capitalize(), "ERROR_TEXT": m["error"]}
                          for m in ops["ib"]["messages"]],
    }


_SQL = re.compile(r"^\s*select\s+(?P<cols>.+?)\s+from\s+(?P<tbl>[A-Za-z0-9_]+)"
                  r"(?:\s+where\s+(?P<where>.+?))?(?:\s+order\s+by\s+(?P<order>.+?))?\s*;?\s*$", re.I | re.S)
_COND = re.compile(r"^\s*([A-Za-z_]+)\s*(=|<>|!=|like)\s*(?:'([^']*)'|(-?\d+))\s*$", re.I)


def run_sql(world: dict, sql: str) -> dict:
    m = _SQL.match(sql or "")
    if not m:
        return {"ok": False, "error": "ORA-00900: invalid SQL statement (this console accepts SELECT ... FROM table "
                                      "[WHERE col = 'x' [AND ...]] [ORDER BY col] only)"}
    tbl = m["tbl"].upper()
    tables = _tables(world)
    if tbl not in tables:
        return {"ok": False, "error": f"ORA-00942: table or view does not exist ({tbl}); available: "
                                      + ", ".join(sorted(tables))}
    rows = tables[tbl]
    for part in re.split(r"\s+and\s+", m["where"] or "", flags=re.I) if m["where"] else []:
        c = _COND.match(part)
        if not c:
            return {"ok": False, "error": f"ORA-00920: invalid relational operator near '{part.strip()}'"}
        col, op, sval, nval = c.group(1).upper(), c.group(2).lower(), c.group(3), c.group(4)
        if rows and col not in rows[0]:
            return {"ok": False, "error": f"ORA-00904: \"{col}\": invalid identifier"}
        want = sval if sval is not None else int(nval)

        def keep(r, col=col, op=op, want=want):
            have = r[col]
            if op == "like":
                return re.fullmatch(re.escape(str(want)).replace("%", ".*"), str(have), re.I) is not None
            eq = str(have).lower() == str(want).lower()
            return eq if op == "=" else not eq
        rows = [r for r in rows if keep(r)]
    cols = [c.strip().upper() for c in m["cols"].split(",")]
    if cols == ["*"]:
        cols = list(tables[tbl][0]) if tables[tbl] else []
    for c in cols:
        if tables[tbl] and c not in tables[tbl][0]:
            return {"ok": False, "error": f"ORA-00904: \"{c}\": invalid identifier"}
    if m["order"]:
        key = m["order"].split()[0].upper()
        if rows and key in rows[0]:
            rows = sorted(rows, key=lambda r: str(r[key]), reverse=m["order"].lower().endswith("desc"))
    out = [{c: r[c] for c in cols} for r in rows]
    record(world, "sql", tbl)
    return {"ok": True, "message": f"{len(out)} row(s) selected", "columns": cols, "rows": out[:200]}


# ---------------------------------------------------------------------------------------------------------------------
# actions
# ---------------------------------------------------------------------------------------------------------------------

def _need(world: dict, key: str, what: str) -> dict | None:
    """A PIA administrative page needs the matching PeopleTools permission on the signed-in operator."""
    from .peoplesoft_engine import _current_user, _user_permissions  # local: avoid an import cycle
    user = _current_user(world)
    if user is not None and key not in _user_permissions(world, user):
        return {"ok": False, "error": f"You are not authorized to {what}: operator {user['oprid']} does not hold the "
                                      f"'{key}' permission (sign in as an administrator)."}
    return None


def _session_oprid(world: dict) -> str:
    return world.get("session", {}).get("oprid") or "PS"


def _cast(old: Any, new: Any) -> Any:
    return int(new) if isinstance(old, int) and not isinstance(old, bool) else str(new)


def handle(world: dict, state: dict, act: str, p: dict, event) -> dict | None:
    """Return a result dict when the action is owned by the ops layer, else None (legacy dispatch continues)."""
    ops = world.get("ops")
    if ops is None:
        return None
    if act in REFUSED_LEGACY:
        return {"ok": False, "error": GRADED_REFUSAL}
    if act not in OUT_OF_BAND:
        ok, why = pia_available(world)
        if not ok:  # every PIA verb needs the web and application tier
            return {"ok": False, "error": why}
    if act in ("login", "sign_in", "signon"):
        oprid = (p.get("oprid") or p.get("user") or "PS").strip() or "PS"
        record(world, "login", oprid)
        return None
    fn = _OWNED.get(act)
    if fn is None:
        return None
    res = fn(world, state, p, event)
    if res.get("ok"):
        pump(world)
    return res


def _a_domain_admin(world, state, p, event):
    ops = world["ops"]
    dom = ops["domains"].get(p.get("domain") or "")
    if not dom:
        return {"ok": False, "error": f"Unknown domain {p.get('domain')!r}; domains: {', '.join(ops['domains'])}"}
    op = (p.get("op") or "").lower()
    srv = next((s for s in ops["servers"] if s["domain"] == p.get("domain")), None)
    if op in ("stop", "shutdown"):
        if dom["status"] == "down":
            return {"ok": True, "message": f"{p['domain']} is already down"}
        dom["status"] = "down"
        if srv:
            _orphan(world, srv)
        event(state, f"PSADMIN: shut down domain {p['domain']}", "warning")
        return {"ok": True, "message": f"Domain {p['domain']} shut down"}
    if op in ("start", "boot"):
        if dom["status"] == "running":
            return {"ok": True, "message": f"{p['domain']} is already running (use restart to recycle it)"}
        blocked = adm_mod.boot_block(world, p["domain"])
        if blocked:
            dom["boot_failures"] = dom.get("boot_failures", 0) + 1
            event(state, f"PSADMIN: boot of {p['domain']} failed: {blocked}", "error")
            return {"ok": False, "error": blocked}
        dom["status"], dom["running_cfg"] = "running", copy.deepcopy(dom["cfg"])
        adm_mod.on_boot(world, p["domain"])
        dom["boots"] = dom.get("boots", 0) + 1
        if srv:
            srv["hung"] = False
            _resolve_orphans(world, srv)
        event(state, f"PSADMIN: booted domain {p['domain']}")
        return {"ok": True, "message": f"Domain {p['domain']} booted"}
    if op in ("restart", "recycle", "bounce", "purge"):
        blocked = adm_mod.boot_block(world, p["domain"])
        if blocked:
            dom["boot_failures"] = dom.get("boot_failures", 0) + 1
            if srv:
                _orphan(world, srv)
            dom["status"] = "down"
            event(state, f"PSADMIN: boot of {p['domain']} failed: {blocked}", "error")
            return {"ok": False, "error": blocked}
        if srv:
            _orphan(world, srv)
        dom["status"], dom["running_cfg"] = "running", copy.deepcopy(dom["cfg"])
        adm_mod.on_boot(world, p["domain"], purge=(op == "purge"))
        dom["recycles"] += 1
        dom["boots"] = dom.get("boots", 0) + 1
        if srv:
            srv["hung"] = False
            _resolve_orphans(world, srv)
        event(state, f"PSADMIN: recycled domain {p['domain']}", "warning")
        return {"ok": True, "message": f"Domain {p['domain']} recycled; saved configuration is now live"
                + ("; application server cache purged" if op == "purge" else "")}
    return {"ok": False, "error": "op must be start, stop, restart or purge"}


def _a_domain_configure(world, state, p, event):
    dom = world["ops"]["domains"].get(p.get("domain") or "")
    key = str(p.get("key") or "")
    if not dom or key not in dom["cfg"]:
        return {"ok": False, "error": f"Unknown domain/setting ({p.get('domain')}/{key})"}
    try:
        dom["cfg"][key] = _cast(dom["cfg"][key], p.get("value"))
    except (TypeError, ValueError):
        return {"ok": False, "error": f"Invalid value for {key}"}
    event(state, f"PSADMIN: saved {key}={dom['cfg'][key]} for {p['domain']} (applies after a restart)")
    return {"ok": True, "message": f"Saved {key}={dom['cfg'][key]}; restart {p['domain']} for it to take effect"}


def _a_view_domain(world, state, p, event):
    record(world, "domain", p.get("domain") or "all")
    return {"ok": True, "message": "Domain status refreshed"}


def _a_view_servers(world, state, p, event):
    record(world, "servers", "list")
    return {"ok": True, "message": "Server List refreshed"}


def _a_run_sql(world, state, p, event):
    return run_sql(world, p.get("sql") or "")


def _a_view_log(world, state, p, event):
    run = find_run(world, p.get("instance"))
    if not run:
        return {"ok": False, "error": "Process request not found"}
    record(world, "msglog", run["instance"])
    return {"ok": True, "message": f"Message log for instance {run['instance']}", "log": run.get("message_log", [])}


def _a_view_trace(world, state, p, event):
    run = find_run(world, p.get("instance"))
    if not run:
        return {"ok": False, "error": "Process request not found"}
    record(world, "trace", run["instance"])
    return {"ok": True, "message": f"Trace for instance {run['instance']}", "trace": run.get("trace", [])}


def _a_view_dist(world, state, p, event):
    run = find_run(world, p.get("instance"))
    if not run:
        return {"ok": False, "error": "Process request not found"}
    record(world, "dist", run["instance"])
    return {"ok": True, "message": run.get("dist_detail") or "No distribution detail"}


def _a_submit(world, state, p, event):
    ops = world["ops"]
    name = (p.get("name") or p.get("process") or "").strip()
    d = ops["definitions"].get(name)
    if d is None:
        return {"ok": False, "error": f"Process {name!r} is not defined; known: {', '.join(ops['definitions'])}"}
    oprid = _session_oprid(world)
    if d["group"] not in effective_process_groups(world, oprid):
        record(world, "submit_denied", name, oprid=oprid)
        return {"ok": False, "error": (f"Process {name} is not available to {oprid}: process group {d['group']} is not "
                                       "in the Process Profile permission list of the user profile.")}
    srv = find_server(ops, p.get("server") or "")
    if srv is None:
        return {"ok": False, "error": f"Server {p.get('server')!r} is not defined"}
    rc = (p.get("run_control") or "").strip()
    if not rc:
        return {"ok": False, "error": "A run control ID is required"}
    rec = (p.get("recurrence") or "").strip()
    if rec and not any(r["name"] == rec and r["active"] for r in ops["recurrences"]):
        return {"ok": False, "error": f"Recurrence {rec!r} is not defined or not active"}
    run = new_request(world, name, run_control=rc, server=srv["name"], oprid=oprid,
                      output_type=p.get("output_type") or "Web", output_dest=p.get("output_dest") or "", recurrence=rec)
    event(state, f"{oprid} submitted {name} (instance {run['instance']}) to {srv['name']}")
    return {"ok": True, "message": f"Submitted {name} as instance {run['instance']}", "instance": run["instance"]}


def _a_restart_request(world, state, p, event):
    run = find_run(world, p.get("instance"))
    if not run or not run.get("ops"):
        return {"ok": False, "error": "Process request not found"}
    d = world["ops"]["definitions"].get(run["name"], {})
    if run["status"] != "no_success" or not d.get("restartable"):
        if run["status"] == "error":
            return {"ok": False, "error": "An Error request cannot be restarted: correct the cause and submit a new "
                                          "request (only No Success Application Engine programs are restartable)."}
        return {"ok": False, "error": f"Request {run['instance']} is {STATUS_LABEL.get(run['status'])}: Restart Request "
                                      "applies to a No Success Application Engine program"}
    run["status"], run["message"] = "queued", ""
    run["message_log"].append("Restart Request: resuming from the last checkpoint")
    event(state, f"Restart Request on instance {run['instance']}")
    return {"ok": True, "message": f"Instance {run['instance']} queued to restart"}


def _a_hold(world, state, p, event):
    run = find_run(world, p.get("instance"))
    if not run or run["status"] != "queued":
        return {"ok": False, "error": "Only a Queued request can be put on Hold"}
    run["status"] = "hold"
    return {"ok": True, "message": f"Instance {run['instance']} on Hold"}


def _a_queue(world, state, p, event):
    run = find_run(world, p.get("instance"))
    if not run or run["status"] != "hold":
        return {"ok": False, "error": "Only a request on Hold can be queued again"}
    run["status"] = "queued"
    return {"ok": True, "message": f"Instance {run['instance']} queued"}


def _a_cancel(world, state, p, event):
    run = find_run(world, p.get("instance"))
    if not run or run["status"] not in ("queued", "hold", "initiated", "processing"):
        return {"ok": False, "error": "Request not found or already finished"}
    run["status"], run["scheduled"] = "cancelled", False
    run["message_log"].append("Cancel Request")
    return {"ok": True, "message": f"Instance {run['instance']} cancelled"}


def _a_delete(world, state, p, event):
    run = find_run(world, p.get("instance"))
    if not run:
        return {"ok": False, "error": "Request not found"}
    world["process"]["runs"].remove(run)
    return {"ok": True, "message": f"Instance {run['instance']} deleted from the Process Monitor"}


def _a_resend(world, state, p, event):
    run = find_run(world, p.get("instance"))
    if not run or run.get("distribution") != "not_posted":
        return {"ok": False, "error": "Only a request whose distribution status is Not Posted can be re-sent"}
    srv = find_server(world["ops"], run["server"])
    ok, why = dist_reachable(world, srv["distribution_node"])
    run["distribution"] = "posted" if ok else "not_posted"
    run["dist_detail"] = why or f"Posted to report repository via node {srv['distribution_node']}"
    run["message_log"].append("Resend: " + run["dist_detail"])
    if not ok:
        return {"ok": False, "error": why}
    return {"ok": True, "message": f"Instance {run['instance']} posted to the report repository"}


def _a_save_rc(world, state, p, event):
    ops = world["ops"]
    rid = (p.get("id") or p.get("run_control") or "").strip()
    if not rid:
        return {"ok": False, "error": "A run control ID is required"}
    oprid = p.get("oprid") or _session_oprid(world)
    params = p.get("params") if isinstance(p.get("params"), dict) else {}
    rc = find_rc(ops, rid, oprid)
    if rc is None or rc["oprid"].lower() != oprid.lower():
        proc = p.get("process") or (rc or {}).get("process") or ""
        if proc not in ops["definitions"]:
            return {"ok": False, "error": "A valid process name is required to create a run control"}
        rc = {"id": rid, "oprid": oprid, "process": proc, "params": {}}
        ops["run_controls"].append(rc)
    rc["params"].update({str(k).upper(): str(v) for k, v in params.items()})
    event(state, f"Saved run control {rid}")
    return {"ok": True, "message": f"Run control {rid} saved"}


def _a_save_recurrence(world, state, p, event):
    ops = world["ops"]
    name = (p.get("name") or "").strip().upper()
    try:
        hours = int(p.get("every_hours"))
    except (TypeError, ValueError):
        return {"ok": False, "error": "every_hours must be a whole number of hours"}
    if not name or hours <= 0:
        return {"ok": False, "error": "A recurrence name and a positive interval are required"}
    if any(r["name"] == name for r in ops["recurrences"]):
        return {"ok": False, "error": f"Recurrence {name} already exists; recurrence definitions are shared, create a new one"}
    ops["recurrences"].append({"name": name, "every_hours": hours, "start_time": str(p.get("start_time") or "00:00"),
                               "active": True})
    event(state, f"Created recurrence definition {name}")
    return {"ok": True, "message": f"Recurrence {name} created"}


def _a_set_control(world, state, p, event):
    ops = world["ops"]
    bu, rg, sid = (str(p.get(k) or "").strip() for k in ("business_unit", "record_group", "setid"))
    if bu not in ops["business_units"]:
        return {"ok": False, "error": f"Business unit {bu!r} is not defined"}
    if sid not in ops["setids"]:
        return {"ok": False, "error": f"SetID {sid!r} is not defined"}
    if not rg:
        return {"ok": False, "error": "A record group is required"}
    row = next((r for r in ops["set_control"] if r["business_unit"] == bu and r["record_group"] == rg), None)
    if row:
        row["setid"] = sid
    else:
        ops["set_control"].append({"business_unit": bu, "record_group": rg, "setid": sid})
    event(state, f"SetID control: {bu}/{rg} -> {sid}")
    return {"ok": True, "message": f"{bu} / {rg} now uses SetID {sid}"}


def _a_set_report_node(world, state, p, event):
    nodes = world["ops"]["report_nodes"]
    rn = nodes.get(p.get("name") or "")
    if not rn:
        return {"ok": False, "error": "Report node not found"}
    try:
        rn["port"] = int(p.get("port", rn["port"]))
    except (TypeError, ValueError):
        return {"ok": False, "error": "Port must be a number"}
    rn["host"] = str(p.get("host") or rn["host"])
    event(state, f"Saved report node {p['name']} ({rn['host']}:{rn['port']})")
    return {"ok": True, "message": f"Report node {p['name']} saved"}


def _a_set_user_permlist(world, state, p, event):
    denied = _need(world, "PT_SECURITY", "change user profiles")
    if denied:
        return denied
    user = find_user(world, p.get("oprid"))
    field = {"process_profile": "process_profile", "rowsec": "rowsec"}.get(p.get("field") or "")
    pl = p.get("permlist") or ""
    if not user or not field:
        return {"ok": False, "error": "User or field (process_profile | rowsec) not found"}
    if field == "process_profile" and not find_permlist(world, pl):
        return {"ok": False, "error": f"Permission list {pl!r} does not exist"}
    if field == "rowsec" and pl not in world["ops"]["rowsec_classes"]:
        return {"ok": False, "error": f"Row security permission list {pl!r} does not exist"}
    user[field] = pl
    event(state, f"{user['oprid']}: {field} = {pl}")
    return {"ok": True, "message": f"{user['oprid']} {field.replace('_', ' ')} set to {pl}"}


def _a_create_permlist(world, state, p, event):
    denied = _need(world, "PT_SECURITY", "create permission lists")
    if denied:
        return denied
    pid = (p.get("permission_list") or "").strip().upper()
    if not pid or find_permlist(world, pid):
        return {"ok": False, "error": "A new, unused permission list ID is required"}
    src = find_permlist(world, p.get("copy_from") or "")
    new = copy.deepcopy(src) if src else {"permissions": [], "components": [], "process_groups": []}
    new.update(id=pid, name=pid, description=f"Copy of {src['id']}" if src else "")
    world["security"]["permission_lists"].append(new)
    event(state, f"Created permission list {pid}")
    return {"ok": True, "message": f"Permission list {pid} created"}


def _a_permlist_group(world, state, p, event):
    denied = _need(world, "PT_SECURITY", "change permission lists")
    if denied:
        return denied
    pl = find_permlist(world, p.get("permission_list"))
    grp = (p.get("group") or "").strip().upper()
    if not pl or not grp:
        return {"ok": False, "error": "Permission list or process group not found"}
    if p.get("remove"):
        pl["process_groups"] = [g for g in pl.get("process_groups", []) if g != grp]
    elif grp not in pl.setdefault("process_groups", []):
        pl["process_groups"].append(grp)
    return {"ok": True, "message": f"{pl['id']} process groups: {', '.join(pl['process_groups']) or '(none)'}"}


def _a_search_job(world, state, p, event):
    oprid = _session_oprid(world)
    user = find_user(world, oprid)
    from .peoplesoft_engine import _user_permissions
    if "HC_JOB_DATA" not in _user_permissions(world, user or {"roles": []}):
        return {"ok": False, "error": f"{oprid} is not authorized to open Job Data"}
    rows = visible_job_rows(world, oprid)
    q = (p.get("name") or "").strip().lower()
    if q:
        rows = [r for r in rows if q in r["name"].lower() or q in r["dept"].lower()]
    world["ops"]["last_search"] = {"oprid": oprid, "emplids": [r["emplid"] for r in rows]}
    record(world, "search", oprid, fin=sum(1 for r in rows if r["dept"] == "FIN"))
    if not rows:
        return {"ok": True, "message": "No matching values were found.", "rows": []}
    return {"ok": True, "message": f"{len(rows)} row(s) found", "rows": rows}


def _ib_find(items, key, val):
    return next((i for i in items if i[key] == val), None)


def _a_ib_view(world, state, p, event):
    m = _ib_find(world["ops"]["ib"]["messages"], "id", p.get("message"))
    if not m:
        return {"ok": False, "error": "Message not found"}
    record(world, "ibmsg", m["id"])
    return {"ok": True, "message": m["error"] or m["note"] or f"Status {m['status']}"}


def _a_ib_queue(world, state, p, event):
    denied = _need(world, "PT_IB", "administer Integration Broker queues")
    if denied:
        return denied
    q = _ib_find(world["ops"]["ib"]["queues"], "name", p.get("queue"))
    st = (p.get("status") or "").lower()
    if not q or st not in ("run", "pause"):
        return {"ok": False, "error": "Queue not found, or status is not run/pause"}
    q["status"] = st
    event(state, f"Queue {q['name']} set to {st}")
    return {"ok": True, "message": f"Queue {q['name']} is now {'Running' if st == 'run' else 'Paused'}"}


def _a_ib_routing(world, state, p, event):
    denied = _need(world, "PT_IB", "administer Integration Broker routings")
    if denied:
        return denied
    r = _ib_find(world["ops"]["ib"]["routings"], "id", p.get("routing"))
    if not r:
        return {"ok": False, "error": "Routing not found"}
    r["active"] = bool(p.get("active", True))
    return {"ok": True, "message": f"Routing {r['id']} {'activated' if r['active'] else 'inactivated'}"}


def _a_ib_resubmit(world, state, p, event):
    denied = _need(world, "PT_IB", "resubmit service operations")
    if denied:
        return denied
    m = _ib_find(world["ops"]["ib"]["messages"], "id", p.get("message"))
    if not m or m["status"] not in ("error", "timeout", "retry", "edited"):
        return {"ok": False, "error": "Only a service operation in Error, Timeout or Retry can be resubmitted"}
    m["status"], m["error"] = "new", ""
    return {"ok": True, "message": f"{m['id']} resubmitted (status New)"}


def _a_ib_cancel(world, state, p, event):
    denied = _need(world, "PT_IB", "cancel service operations")
    if denied:
        return denied
    m = _ib_find(world["ops"]["ib"]["messages"], "id", p.get("message"))
    if not m or m["status"] in ("done", "cancel"):
        return {"ok": False, "error": "Message not found or already finished"}
    m["status"] = "cancel"
    return {"ok": True, "message": f"{m['id']} cancelled; the receiver will never get it"}


def _a_ping(world, state, p, event):
    node = find_node(world, p.get("node") or p.get("name"))
    if not node:
        return {"ok": False, "error": "Integration Broker node not found"}
    ok, why = node_ping(world, node)
    record(world, "ping", node["name"], ok=ok)
    return {"ok": ok, "message": why, "error": None if ok else why}


def _a_node_active(world, state, p, event):
    denied = _need(world, "PT_IB", "change node definitions")
    if denied:
        return denied
    node = find_node(world, p.get("node"))
    if not node:
        return {"ok": False, "error": "Node not found"}
    node["status"] = "active" if p.get("active", True) else "down"
    return {"ok": True, "message": f"Node {node['name']} Active Node = {'Y' if node['status'] == 'active' else 'N'}"}


def _a_gw_url(world, state, p, event):
    denied = _need(world, "PT_IB", "change gateway setup")
    if denied:
        return denied
    gw = _ib_find(world["ops"]["ib"]["gateways"], "id", p.get("gateway") or "LOCAL")
    if not gw or not str(p.get("url") or "").startswith("http"):
        return {"ok": False, "error": "Gateway not found or URL is not an http(s) URL"}
    gw["url"] = str(p["url"]).strip()
    return {"ok": True, "message": f"Gateway {gw['id']} URL saved"}


def _a_gw_load(world, state, p, event):
    denied = _need(world, "PT_IB", "load gateway connectors")
    if denied:
        return denied
    gw = _ib_find(world["ops"]["ib"]["gateways"], "id", p.get("gateway") or "LOCAL")
    if not gw:
        return {"ok": False, "error": "Gateway not found"}
    web = world["ops"]["domains"]["WEB"]
    if gw["url"].rstrip("/") != f"http://psweb01:{web['running_cfg']['HTTP_PORT']}/PSIGW/PeopleSoftListeningConnector":
        return {"ok": False, "error": f"Load Gateway Connectors failed: cannot reach {gw['url']}"}
    gw["connectors_loaded"] = True
    return {"ok": True, "message": "Gateway connectors loaded"}


_OWNED = {
    "domain_admin": _a_domain_admin, "domain_configure": _a_domain_configure, "view_domain": _a_view_domain,
    "view_servers": _a_view_servers, "run_sql": _a_run_sql, "view_message_log": _a_view_log,
    "view_trace": _a_view_trace, "view_distribution": _a_view_dist, "submit_process": _a_submit,
    "restart_request": _a_restart_request, "hold_request": _a_hold, "queue_request": _a_queue,
    "cancel_process": _a_cancel, "cancel": _a_cancel, "delete_request": _a_delete, "resend_distribution": _a_resend,
    "save_run_control": _a_save_rc, "save_recurrence": _a_save_recurrence, "set_set_control": _a_set_control,
    "set_report_node": _a_set_report_node, "set_user_permlist": _a_set_user_permlist,
    "create_permission_list": _a_create_permlist, "permlist_process_group": _a_permlist_group,
    "search_job_data": _a_search_job, "ib_view_message": _a_ib_view, "ib_set_queue": _a_ib_queue,
    "ib_set_routing": _a_ib_routing, "ib_resubmit": _a_ib_resubmit, "ib_cancel": _a_ib_cancel,
    "ping_node": _a_ping, "ib_ping_node": _a_ping, "ib_set_node_active": _a_node_active,
    "ib_gateway_url": _a_gw_url, "ib_load_connectors": _a_gw_load,
    **adm_mod.ACTIONS,
}
OUT_OF_BAND |= adm_mod.OUT_OF_BAND


# ---------------------------------------------------------------------------------------------------------------------
# view for the frontend
# ---------------------------------------------------------------------------------------------------------------------

def view(world: dict) -> dict | None:
    ops = world.get("ops")
    if ops is None:
        return None
    ok, why = pia_available(world)
    ib = ops["ib"]
    return {
        "pia_available": ok, "pia_error": why,
        "domains": [{"id": k, "label": v["label"], "status": v["status"], "cfg": v["cfg"], "running_cfg": v["running_cfg"],
                     "pending_restart": v["cfg"] != v["running_cfg"] and v["status"] == "running"}
                    for k, v in ops["domains"].items()],
        "servers": [server_view(ops, s) for s in ops["servers"]],
        "definitions": {k: {"type": v["type"], "group": v["group"], "os": v["os"], "restartable": v["restartable"],
                            "report": v["report"]} for k, v in ops["definitions"].items()},
        "run_controls": ops["run_controls"], "recurrences": ops["recurrences"],
        "report_nodes": ops["report_nodes"], "business_units": ops["business_units"], "setids": ops["setids"],
        "set_control": ops["set_control"],
        "ib": {"gateways": [{**g, "ok": gateway_ok(world, g)[0]} for g in ib["gateways"]], "queues": ib["queues"],
               "routings": ib["routings"], "messages": ib["messages"], "domain_active": ib_domain_active(world),
               "nodes": [{"name": n["name"], "active": n.get("status") == "active",
                          "gateway_id": n.get("gateway_id", "LOCAL")} for n in world["integration"]["nodes"]]},
        "rowsec_classes": ops["rowsec_classes"],
        "users": [{"oprid": u["oprid"], "process_profile": u.get("process_profile", ""), "rowsec": u.get("rowsec", ""),
                   "roles": u["roles"]} for u in world["security"]["users"]],
        "permission_lists": [{"id": p["id"], "process_groups": p.get("process_groups", [])}
                             for p in world["security"]["permission_lists"]],
        "last_search": ops.get("last_search"),
        "adm": adm_mod.view(world),
    }
