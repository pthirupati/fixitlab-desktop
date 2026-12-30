"""Graded PeopleSoft labs composed from independent faults (see `practice_combo`).

Each fault owns its own queue, routing, setting, user or definition, and every check reads the administration model.
"""

from __future__ import annotations

from . import peoplesoft_adm as adm_mod
from . import peoplesoft_ops as ops_mod
from . import practice_combo as pc
from .peoplesoft_labs import LABS, LIMITS

POOL: dict[str, pc.Fault] = {}
PRIVILEGED = ("PTPT_ALLPRCS", "HCRS_ALL")


def F(key, short, symptom, task, look, cause, diag, fix, say, why, topics, seed, pred, keep=None, res=()):
    POOL[key] = pc.Fault(key=key, short=short, symptom=symptom, task=task, look=look, cause=cause, diag=diag, fix=fix,
                         solution=say, why=why, seed=seed, pred=pred, keep=keep, topics=topics, res=tuple(res) or (key,))


def yes(ok: bool, why: str):
    return (True, "") if ok else (False, why)


def _w(s):
    return s["world"]


def _o(s):
    return s["world"]["ops"]


def _adm(s):
    return s["world"]["ops"]["adm"]


def _user(s, oprid):
    return ops_mod.find_user(_w(s), oprid)


def _add_user(s, oprid, name, profile="FNPRCS1", rowsec="HCRS_FIN"):
    _w(s)["security"]["users"].append({"oprid": oprid, "name": name, "roles": ["FIN_ANALYST"], "locked": False, "enabled": True,
                                       "email": f"{oprid.lower()}@fixitlab.example", "failed_logins": 0,
                                       "process_profile": profile, "rowsec": rowsec})


def base(state: dict) -> None:
    ops_mod.install(_w(state))
    adm_mod.ensure(_w(state))


def finish(state: dict, mods: list) -> None:
    _o(state)["practice"] = {
        "privileged": sorted(f"{u['oprid']}:{v}" for u in _w(state)["security"]["users"]
                             for v in (u.get("process_profile"), u.get("rowsec")) if v in PRIVILEGED),
        "groups": {p["id"]: sorted(p.get("process_groups") or []) for p in _w(state)["security"]["permission_lists"]},
    }


def base_keep(state: dict):
    was = _o(state).get("practice") or {}
    down = [n for n, d in _o(state)["domains"].items() if d["status"] != "running"]
    if down:
        return False, f"the domain {down[0]} is left shut down"
    now = {f"{u['oprid']}:{v}" for u in _w(state)["security"]["users"]
           for v in (u.get("process_profile"), u.get("rowsec")) if v in PRIVILEGED}
    if now - set(was.get("privileged", [])):
        return False, "a user was given an all-access permission list"
    for p in _w(state)["security"]["permission_lists"]:
        if p["id"] in was.get("groups", {}) and set(p.get("process_groups") or []) - set(was["groups"][p["id"]]):
            return False, f"the shared permission list {p['id']} was widened"
    if any(m["status"] == "cancel" for m in _o(state)["ib"]["messages"]):
        return False, "a service operation was cancelled: its data will never arrive"
    return True, ""


def _restart(domain):
    return ("domain_admin", {"domain": domain, "op": "restart"})


def _config(domain, key, value):
    return ("domain_configure", {"domain": domain, "key": key, "value": value})


def _live(s, domain, key):
    return _o(s)["domains"][domain]["running_cfg"].get(key)


# -- process scheduler -------------------------------------------------------------------------------------------------------

def _down(domain):
    return lambda s: _o(s)["domains"][domain].update(status="down")


def _up(domain, label):
    return lambda s: yes(_o(s)["domains"][domain]["status"] == "running", f"the {label} scheduler domain is still down")


F("psnt-down", "a stopped Windows process scheduler", "Requests sent to server PSNT stay Queued.",
  "The PSNT Process Scheduler domain is running", "Open the Server List in Process Monitor.", "The PSNT scheduler domain is down.",
  "Process Monitor > Server List", [("domain_admin", {"domain": "PRCS_PSNT", "op": "start"})], "Boot the Process Scheduler domain PRCS_PSNT (server PSNT) in PSADMIN.",
  "A request stays Queued until a scheduler agent picks it up.", ("app", "engine", "process", "scheduler"),
  _down("PRCS_PSNT"), _up("PRCS_PSNT", "PSNT"), res=("psnt",))

F("psunx-down", "a stopped Unix process scheduler", "Nothing submitted to server PSUNX starts.",
  "The PSUNX Process Scheduler domain is running", "Compare the two servers in the Server List.", "The PSUNX scheduler domain is down.",
  "Process Monitor > Server List", [("domain_admin", {"domain": "PRCS_PSUNX", "op": "start"})], "Boot the Process Scheduler domain PRCS_PSUNX (server PSUNX) in PSADMIN.",
  "Each server name has its own domain; one being up says nothing about the other.", ("process", "scheduler", "batch"),
  _down("PRCS_PSUNX"), _up("PRCS_PSUNX", "PSUNX"), res=("psunx",))


def _cat_seed(server, cat):
    return lambda s: ops_mod.find_server(_o(s), server)["categories"].update({cat: 0})


def _cat_ok(server, cat):
    return lambda s: yes(ops_mod.find_server(_o(s), server)["categories"][cat] >= 1, f"{server} still allows no {cat} requests")


for _key, _server, _cat in (("cat-ae", "PSUNX", "Application Engine"), ("cat-sqr", "PSNT", "SQR Report")):
    F(_key, f"{_cat} concurrency set to zero on {_server}", f"{_cat} requests on {_server} stay Queued although the server is up.",
      f"{_server} runs {_cat} requests again (Max Concurrent at least 1)", f"Read the process categories of server {_server}.",
      f"Max Concurrent for {_cat} on {_server} is 0.", "Process Monitor > Server List",
      [("set_category_max", {"server": _server, "category": _cat, "max": 3})],
      f"Set Max Concurrent of category {_cat} on {_server} to 3.",
      "A concurrency of 0 holds every request of that category in the queue.", ("process", "scheduler", "server"),
      _cat_seed(_server, _cat), _cat_ok(_server, _cat))

F("runcontrol", "a run control with an invalid ledger group", "The nightly journal post with run control gl_nightly ends in Error.",
  "Run control gl_nightly uses the ledger group ACTUALS", "Read the parameters of run control gl_nightly.",
  "Its ledger group is 'ACTUAL', which does not exist.", "Process Monitor > Run Control",
  [("save_run_control", {"id": "gl_nightly", "params": {"LEDGER_GROUP": "ACTUALS"}})],
  "Save run control gl_nightly with LEDGER_GROUP = ACTUALS.", "An Error request is fixed at its input, then submitted again.",
  ("app", "engine", "process", "financials"),
  lambda s: next(r for r in _o(s)["run_controls"] if r["id"] == "gl_nightly")["params"].update(LEDGER_GROUP="ACTUAL"),
  lambda s: yes(next(r for r in _o(s)["run_controls"] if r["id"] == "gl_nightly")["params"]["LEDGER_GROUP"] == "ACTUALS",
                "gl_nightly still has an invalid ledger group"))


def _rc(s, rid):
    return next(r for r in _o(s)["run_controls"] if r["id"] == rid)


F("runcontrol-bu", "a run control with an unknown business unit", "The June journal post with run control gl_post_jun ends in Error.",
  "Run control gl_post_jun uses business unit US001", "Read the parameters of run control gl_post_jun.",
  "Its business unit is 'US01', which is not defined.", "SELECT * FROM PS_BUS_UNIT_TBL_GL",
  [("save_run_control", {"id": "gl_post_jun", "params": {"BUSINESS_UNIT": "US001"}})],
  "Save run control gl_post_jun with BUSINESS_UNIT = US001.", "A process is only as good as the parameters on its run control.",
  ("process", "financials", "peoplecode", "app"),
  lambda s: _rc(s, "gl_post_jun")["params"].update(BUSINESS_UNIT="US01"),
  lambda s: yes(_rc(s, "gl_post_jun")["params"]["BUSINESS_UNIT"] == "US001", "gl_post_jun still has an unknown business unit"))

F("setid", "missing SetID control for the European unit", "Processing for business unit EU001 fails with 'SetID not found'.",
  "EU001 has SetID control rows for GL_LEDGER and GL_CALENDAR using SetID SHARE", "Query PS_SET_CNTRL_REC for EU001.",
  "EU001 has no control rows for the GL record groups.", "SELECT * FROM PS_SET_CNTRL_REC",
  [("set_set_control", {"business_unit": "EU001", "record_group": g, "setid": "SHARE"}) for g in ("GL_LEDGER", "GL_CALENDAR")],
  "Add SetID control rows EU001/GL_LEDGER and EU001/GL_CALENDAR with SetID SHARE.",
  "SetID control decides which set of setup rows a business unit reads.", ("setid", "tree", "financials", "component"),
  lambda s: None,
  lambda s: yes(all(any(r["business_unit"] == "EU001" and r["record_group"] == g and r["setid"] == "SHARE" for r in _o(s)["set_control"])
                    for g in ("GL_LEDGER", "GL_CALENDAR")), "EU001 is still missing SetID control rows"))

F("recurrence", "a missing nightly recurrence", "The nightly jobs need a recurrence definition NIGHTLY_0100; none exists.",
  "A recurrence NIGHTLY_0100 runs every 24 hours at 01:00", "Look at the recurrence definitions.", "The definition was never created.",
  "Process Scheduler > Recurrences", [("save_recurrence", {"name": "NIGHTLY_0100", "every_hours": 24, "start_time": "01:00"})],
  "Create the recurrence NIGHTLY_0100: every 24 hours, start time 01:00.",
  "Shared recurrences should be added, not edited, so other jobs keep their timing.", ("process", "scheduler", "jobs"),
  lambda s: None,
  lambda s: yes(any(r["name"] == "NIGHTLY_0100" and r["every_hours"] == 24 and r["start_time"] == "01:00" and r["active"]
                    for r in _o(s)["recurrences"]), "there is no daily 01:00 recurrence NIGHTLY_0100"),
  keep=lambda s: yes(any(r["name"] == "WEEKLY_SUN" and r["every_hours"] == 168 for r in _o(s)["recurrences"]),
                     "the shared weekly recurrence was changed"))


def _ts_seed(s):
    _adm(s)["tablespaces"]["APLARGE"].update(used_mb=8192, autoextend=False)


F("tablespace", "a full tablespace", "Voucher posting fails with ORA-01653 on tablespace APLARGE.",
  "APLARGE can grow again: it has free space or autoextend on", "Check size, used space and autoextend of APLARGE.",
  "APLARGE is full and autoextend is off.", "Database > Tablespaces",
  [("ts_autoextend", {"tablespace": "APLARGE", "enabled": True}), ("ts_add_datafile", {"tablespace": "APLARGE", "size_mb": 2048})],
  "Turn autoextend on for APLARGE and add a datafile (size_mb=2048).", "Add space; never delete business rows to free it.",
  ("app", "engine", "database", "table"), _ts_seed,
  lambda s: yes(_adm(s)["tablespaces"]["APLARGE"]["used_mb"] < _adm(s)["tablespaces"]["APLARGE"]["size_mb"]
                or _adm(s)["tablespaces"]["APLARGE"]["autoextend"], "APLARGE is still full and cannot grow"),
  keep=lambda s: yes(all(n > 0 for n in _adm(s)["tables"].values()), "a business table was purged"))


def _repo_seed(s):
    _adm(s)["repo"]["reports"] = [{"id": f"rpt-{i}", "size_gb": 61.0, "age_days": age}
                                  for i, age in enumerate((400, 380, 250, 210, 190, 20, 9, 3), 1)]


F("repo-full", "a full report repository", "Finished reports are not posted: the report repository has no space left.",
  "The report repository is below 80% full and recent reports are kept", "Open the repository usage and the report ages.",
  "Old reports fill the repository.", "Database & Repository > Report repository", [("purge_reports", {"older_than_days": 100})],
  "Purge reports older than 100 days.", "Retention has to be run, or distribution fails for everyone.",
  ("reports", "process", "report", "distribution"), _repo_seed,
  lambda s: yes(adm_mod.repo_used_gb(_adm(s)) < 0.8 * _adm(s)["repo"]["capacity_gb"], "the report repository is still nearly full"),
  keep=lambda s: yes(sum(1 for r in _adm(s)["repo"]["reports"] if r["age_days"] < 30) == 3, "reports from the last 30 days were purged"))

F("report-node", "a wrong report distribution port", "Reports run but show Not Posted: the report node points at the wrong port.",
  "Report node PSFT_RPT points at psweb01 port 8000", "Compare the report node with the web server's HTTP port.",
  "PSFT_RPT uses port 8080 while the web server listens on 8000.", "Data Setup > Report Nodes",
  [("set_report_node", {"name": "PSFT_RPT", "host": "psweb01", "port": 8000})], "Save report node PSFT_RPT with psweb01 port 8000.",
  "Distribution is an HTTP post to the web server, so the node must match it.", ("reports", "report", "xml", "publisher", "distribution"),
  lambda s: _o(s)["report_nodes"]["PSFT_RPT"].update(port=8080),
  lambda s: yes(_o(s)["report_nodes"]["PSFT_RPT"]["host"] == "psweb01" and _o(s)["report_nodes"]["PSFT_RPT"]["port"] == 8000,
                "PSFT_RPT does not point at psweb01:8000"))

# -- application server and web server ----------------------------------------------------------------------------------------

F("pubsub", "publish/subscribe services switched off", "No integration message is processed at all.",
  "The application server runs with publish/subscribe servers enabled", "Look at the application server domain settings.",
  "PUBSUB is set to No.", "PSADMIN > HCM92 configuration", [_config("APPSRV", "PUBSUB", "Yes"), _restart("APPSRV")],
  "Set PUBSUB=Yes for the application server domain and restart it.",
  "Integration Broker's dispatchers and handlers are pub/sub server processes; configuration applies at restart.",
  ("integration", "application", "server"),
  lambda s: (_o(s)["domains"]["APPSRV"]["cfg"].update(PUBSUB="No"), _o(s)["domains"]["APPSRV"]["running_cfg"].update(PUBSUB="No")),
  lambda s: yes(_live(s, "APPSRV", "PUBSUB") == "Yes", "the running application server still has PUBSUB=No"))


def _set_both(domain, key, value):
    def seed(s):
        _o(s)["domains"][domain]["cfg"][key] = value
        _o(s)["domains"][domain]["running_cfg"][key] = value
    return seed


F("psappsrv", "too few application server processes", "Users queue at peak: only 2 PSAPPSRV instances may start for 60 users.",
  "The running application server allows at least 5 PSAPPSRV instances", "Compare the user load with PSAPPSRV max instances.",
  "PSAPPSRV_MAX is 2.", "PSADMIN > HCM92 configuration", [_config("APPSRV", "PSAPPSRV_MAX", 10), _restart("APPSRV")],
  "Set PSAPPSRV_MAX=10 and restart the application server domain.", "Requests wait in the APPQ queue when every server is busy.",
  ("tuxedo", "application", "server", "performance"), _set_both("APPSRV", "PSAPPSRV_MAX", 2),
  lambda s: yes(int(_live(s, "APPSRV", "PSAPPSRV_MAX") or 0) >= 5, "the running domain still allows too few PSAPPSRV"))

F("heap", "an undersized web server heap", "Pages freeze for seconds at a time: WebLogic has a 768 MB heap.",
  "The running web server has at least 1536 MB of JVM heap", "Check the JVM heap of the PIA web domain.", "The heap is only 768 MB.",
  "PSADMIN > web domain configuration", [_config("WEB", "JVM_HEAP_MB", 2048), _restart("WEB")],
  "Set JVM_HEAP_MB=2048 for the web domain and restart it.", "A starved heap spends its time in garbage collection.",
  ("web", "pia", "peoplecode", "performance", "component"), _set_both("WEB", "JVM_HEAP_MB", 768),
  lambda s: yes(int(_live(s, "WEB", "JVM_HEAP_MB") or 0) >= 1536, "the running web server heap is still too small"))

# -- integration broker ---------------------------------------------------------------------------------------------------------


def _queue(s, name):
    return next(q for q in _o(s)["ib"]["queues"] if q["name"] == name)


def _route(s, rid):
    return next(r for r in _o(s)["ib"]["routings"] if r["id"] == rid)


for _key, _q, _what in (("queue-person", "PERSON_Q", "Person data"), ("queue-fin", "FIN_Q", "Voucher data")):
    F(_key, f"a paused {_q} queue", f"{_what} messages pile up: nothing leaves queue {_q}.", f"Queue {_q} is running",
      "Look at the queue status in the Service Operations Monitor.", f"{_q} is paused.", "Integration Broker > Queues",
      [("ib_set_queue", {"queue": _q, "status": "run"})], f"Set queue {_q} to Run.", "A paused queue accepts messages and sends none.",
      ("integration", "broker", "queue", "messaging"),
      lambda s, q=_q: _queue(s, q).update(status="pause"),
      lambda s, q=_q: yes(_queue(s, q)["status"] == "run", f"{q} is still paused"))

for _key, _rid, _what in (("route-person", "PERSON_BASIC_SYNC_HR_EP", "person synchronisation"),
                          ("route-voucher", "VOUCHER_PUB_EP_HR", "voucher publishing")):
    F(_key, f"an inactive routing for {_what}", f"The {_what} service operation is published but no transaction is created.",
      f"Routing {_rid} is active", "Check the routings of the service operation.", f"Routing {_rid} is inactive.",
      "Integration Broker > Routings", [("ib_set_routing", {"routing": _rid, "active": True})], f"Activate routing {_rid}.",
      "Without an active routing a service operation has nowhere to go.", ("integration", "broker", "service", "api"),
      lambda s, r=_rid: _route(s, r).update(active=False),
      lambda s, r=_rid: yes(_route(s, r)["active"], f"routing {r} is still inactive"))


def _gw(s):
    return _o(s)["ib"]["gateways"][0]


_GW_URL = "http://psweb01:8000/PSIGW/PeopleSoftListeningConnector"
F("gateway", "a wrong Integration Gateway URL", "Node pings fail: the gateway URL points at a host that does not answer.",
  "The LOCAL gateway has the correct URL and loaded connectors", "Check the gateway URL against the web server.",
  "The URL points at port 8001 and the connectors are not loaded.", "Integration Broker > Gateways",
  [("ib_gateway_url", {"gateway": "LOCAL", "url": _GW_URL}), ("ib_load_connectors", {"gateway": "LOCAL"})],
  f"Set the LOCAL gateway URL to {_GW_URL} and load the gateway connectors.",
  "Every asynchronous message leaves through the gateway.", ("integration", "gateway", "broker", "rest"),
  lambda s: _gw(s).update(url=_GW_URL.replace(":8000", ":8001"), connectors_loaded=False),
  lambda s: yes(_gw(s)["url"].rstrip("/") == _GW_URL and _gw(s)["connectors_loaded"], "the gateway URL or connectors are not right"))

# -- security, reporting, workflow, directory --------------------------------------------------------------------------------

F("profile-empty", "a user with no process profile", "The new AP clerk APCLERK7 cannot run any process.",
  "APCLERK7 has the process profile FNPRCS1", "Compare APCLERK7's user profile with a working AP clerk.",
  "No process profile permission list is assigned.", "PeopleTools > Security > User Profiles, the process_profile field",
  [("set_user_permlist", {"oprid": "APCLERK7", "field": "process_profile", "permlist": "FNPRCS1"})],
  "Set APCLERK7's process profile to FNPRCS1.", "The process profile decides which process groups a user may run.",
  ("security", "permission", "role", "process"),
  lambda s: _add_user(s, "APCLERK7", "New AP Clerk", profile=""),
  lambda s: yes((_user(s, "APCLERK7") or {}).get("process_profile") == "FNPRCS1", "APCLERK7 does not have the FNPRCS1 profile"))

F("rowsec", "a user who can see every department", "An audit shows ITADMIN9, an IT support user, can open every employee's job data.",
  "ITADMIN9's row security is limited to IT (HCRS_ITOPS)", "Read the row security permission list of ITADMIN9.",
  "ITADMIN9 has HCRS_ALL.", "PeopleTools > Security > User Profiles",
  [("set_user_permlist", {"oprid": "ITADMIN9", "field": "rowsec", "permlist": "HCRS_ITOPS"})],
  "Set ITADMIN9's row security to HCRS_ITOPS.", "Row security decides which rows a component returns.",
  ("security", "permission", "hcm", "component"),
  lambda s: _add_user(s, "ITADMIN9", "IT Support", profile="HCPRCS1", rowsec="HCRS_ALL"),
  lambda s: yes((_user(s, "ITADMIN9") or {}).get("rowsec") == "HCRS_ITOPS", "ITADMIN9's row security is not HCRS_ITOPS"))


def _qgroups(s):
    return set(_adm(s)["query"]["permlist_groups"].get("FNPRCS1", []))


F("query-group", "AP users without query access to vouchers", "AP users get 'not authorized' when they run AP_OPEN_VOUCHERS.",
  "FNPRCS1 has the query access group AP_TABLES and not ALL_TABLES", "Check the query access groups of the AP permission list.",
  "FNPRCS1 has no access to the voucher records.", "Query Manager security",
  [("set_query_group", {"permission_list": "FNPRCS1", "group": "AP_TABLES"})], "Add the query access group AP_TABLES to FNPRCS1.",
  "PS Query only shows records that are in the user's access groups.", ("query", "queries", "security", "record"),
  lambda s: None,
  lambda s: yes("AP_TABLES" in _qgroups(s) and "ALL_TABLES" not in _qgroups(s), "FNPRCS1 does not have exactly the AP access it needs"))


def _scope_bu(s):
    return _adm(s)["nvision"]["scopes"]["SCOPE_US"]["business_units"]


F("nvision", "an nVision scope on the wrong business unit", "The trial balance report prints 'No data selected'.",
  "Scope SCOPE_US selects business unit US001", "Compare the scope's business units with the layout.",
  "SCOPE_US selects US002, the layout reports US001.", "Query, nVision, Workflow > nVision",
  [("set_nv_scope", {"scope": "SCOPE_US", "business_units": ["US001"]})], "Set the business unit of scope SCOPE_US to US001.",
  "A scope that does not intersect the layout returns no rows.", ("nvision", "reports", "report", "tree"),
  lambda s: None, lambda s: yes(_scope_bu(s) == ["US001"], "SCOPE_US does not select US001"))


def _wf_item(s):
    return next(i for i in _adm(s)["workflow"]["items"] if i["id"] == "ER-5100")


def _wf_seed(s):
    _adm(s)["workflow"]["items"].append({"id": "ER-5100", "descr": "Expense report 5100", "approver": "MGR_OKAFOR",
                                         "status": "pending", "history": ["Routed to MGR_OKAFOR"]})


F("workflow", "an approval routed to someone who left", "Expense report ER-5100 has waited for weeks on an approver who left.",
  "ER-5100 is approved by an eligible approver", "Open the worklist and check who ER-5100 is routed to.",
  "It is routed to MGR_OKAFOR, whose account is locked.", "Query, nVision, Workflow > Workflow worklist",
  [("wf_reassign", {"id": "ER-5100", "to": "MGR_SILVA"}), ("login", {"oprid": "MGR_SILVA"}), ("wf_approve", {"id": "ER-5100"}),
   ("login", {"oprid": "PS"})],
  "Reassign ER-5100 to MGR_SILVA, sign in as MGR_SILVA, approve it, and sign back in as PS.",
  "Administrators reassign; the approver approves.", ("workflow", "approval", "page", "component"), _wf_seed,
  lambda s: yes(_wf_item(s)["status"] == "approved", "ER-5100 is still waiting for approval"),
  keep=lambda s: yes(bool(_user(s, "MGR_OKAFOR").get("locked")), "the leaver's account was unlocked"))


def _ldap(s):
    return _adm(s)["ldap"]


F("ldap", "directory sign-on pointing at the plaintext port", "Single sign-on fails for everyone: the directory refuses the connection.",
  "Directory authentication uses TLS on port 636", "Test the directory connection.", "It is configured for port 389 without SSL.",
  "Authentication > Test connection", [("ldap_set", {"port": 636, "ssl": True}), ("ldap_test", {})], "Set the directory port to 636 with SSL and test it.",
  "Credentials must never cross the network in clear text.", ("ldap", "sso", "security", "sign"),
  lambda s: _ldap(s).update(port=389, ssl=False, tested_ok=False),
  lambda s: yes(_ldap(s)["port"] == 636 and _ldap(s)["ssl"] and _ldap(s)["auth_enabled"], "the directory is not reached over TLS"))


try:
    from .practice_psft_map import MAP
except ImportError:  # not generated yet
    MAP = {}

# lab series (the word in the slug) -> the faults that teach it; a lab of the series gets two of them
TOPICS = {
    "process-monitor": ("psnt-down", "psunx-down", "recurrence", "runcontrol"),
    "app-engine": ("psnt-down", "runcontrol", "tablespace", "runcontrol-bu"),
    "reports": ("repo-full", "report-node", "nvision"),
    "component-security": ("profile-empty", "rowsec", "query-group"),
    "integration-broker": ("pubsub", "gateway"),
    "pia-navigation": ("heap", "workflow"),
    "roles": ("profile-empty", "ldap"),
    "scheduler": ("psnt-down", "psunx-down", "recurrence"),
}

pc.register(LABS, POOL, MAP, base=base, finish=finish, base_keep=base_keep, limitations=LIMITS)
