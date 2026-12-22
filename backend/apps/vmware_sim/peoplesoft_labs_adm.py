"""PeopleSoft administration labs, family 2 (12 labs on `peoplesoft_adm`): Tuxedo and JVM sizing, application-server cache,
tablespaces, PS Query access, nVision scope, workflow approvals, LDAP sign-on, process-category concurrency, a domain that
will not boot, report-repository space and SQR output directories. Registered in the same `LABS` as the first family."""

from __future__ import annotations

from . import peoplesoft_adm as adm
from . import peoplesoft_ops as ops_mod
from .peoplesoft_labs import LABS, LIMITS, _dom, _install, _lab_ids, _no_collateral_unix, _o, _payroll, _requests_intact, _w
from .peoplesoft_ops import find_run, new_request, pump, saw


def _ok(cond: bool, a: str, b: str | None = None) -> tuple[bool, str]:
    """_ok(cond, why) or _ok(cond, good_text, why)."""
    return (True, "") if cond else (False, a if b is None else b)


def _A(s: dict) -> dict:
    return _o(s)["adm"]


def _base(state: dict) -> dict:
    _install(state)
    a = adm.ensure(_w(state))
    _o(state)["lab"] = {"payroll": _payroll(state), "ids": []}
    return a


def _set_load(state: dict, users: int, max_inst: int, heap: int) -> None:
    a = _A(state) if "adm" in _o(state) else adm.ensure(_w(state))
    a["load_users"] = users
    d = _o(state)["domains"]
    for k in ("cfg", "running_cfg"):
        d["APPSRV"][k]["PSAPPSRV_MAX"] = max_inst
        d["WEB"][k]["JVM_HEAP_MB"] = heap


def _cfg(s: dict, dom: str, key: str):
    return _dom(s, dom)["cfg"][key]


def _run(s: dict, dom: str, key: str):
    return _dom(s, dom)["running_cfg"][key]


def _untouched_others(*names: str):
    def p(s: dict):
        for n in names:
            if _dom(s, n).get("recycles", 0) or _dom(s, n).get("boots", 0):
                return False, f"domain {n} was recycled, which drops the sessions and jobs running on it"
        return True, ""
    return p


# ── 1. Tuxedo queue saturated ───────────────────────────────────────────────

def _setup_tux(state):
    _base(state)
    _set_load(state, 170, 4, 4096)


LABS.register(
    "psft-psappsrv-queue-saturated",
    title="PIA times out at month-end: PSAPPSRV is capped at 4 instances",
    ticket=("About 170 people are signed in and every page takes 30 seconds or times out. The web server is healthy. The application "
            "server host has 24 GB of RAM and each PSAPPSRV instance needs about 1 GB with the 4 GB JVM already using 4. Size the pool "
            "for the load without exhausting memory, and without recycling the web server or the Process Scheduler (payroll is running)."),
    setup=_setup_tux,
    tasks=[
        ("look", "Read the Tuxedo queue with tmadmin (psr and pq)", "Console: `tmadmin pq` shows queued requests on APPQ; `tmadmin psr` shows the servers.",
         lambda s: _ok(saw(_w(s), "tmadmin"), "run tmadmin psr or tmadmin pq in the PSADMIN console")),
        ("size", "Raise PSAPPSRV_MAX to about one instance per 12 users (15 to 20)", "PSADMIN Domains, APPSRV: PSAPPSRV_MAX. Do not exceed what the host's RAM allows.",
         lambda s: _ok(15 <= int(_cfg(s, "APPSRV", "PSAPPSRV_MAX")) <= 20, f"saved PSAPPSRV_MAX is {_cfg(s, 'APPSRV', 'PSAPPSRV_MAX')}")),
        ("restart", "Restart only the APPSRV domain so the saved value is live", "A saved domain setting applies after a restart: `psadmin -c restart -d HCM92`.",
         lambda s: _ok(int(_run(s, "APPSRV", "PSAPPSRV_MAX")) >= 15, "the running domain still has the old PSAPPSRV_MAX")),
        ("done", "PIA is responsive for the current load", "Check the performance banner and `tmadmin pq`: nothing should be queued.",
         lambda s: (lambda r: (r[0], r[1]))(adm.perf(_w(s)))),
    ],
    constraints=[lambda s: _ok(int(_run(s, "APPSRV", "PSAPPSRV_MAX")) + int(_run(s, "WEB", "JVM_HEAP_MB")) // 1024 <= 22, "within host memory",
                               "PSAPPSRV instances plus the JVM heap exceed the 24 GB host: it would swap"),
                 _untouched_others("WEB", "PRCS_PSUNX")],
    limitations=LIMITS + ["Capacity is modelled as about 12 users per PSAPPSRV instance; real sizing depends on the workload."])


# ── 2. JVM heap ─────────────────────────────────────────────────────────────

def _setup_heap(state):
    _base(state)
    _set_load(state, 170, 15, 1024)


LABS.register(
    "psft-pia-slow-jvm-heap",
    title="PIA freezes every few minutes: the WebLogic heap is 1 GB for 170 sessions",
    ticket=("Pages hang for 20 seconds every few minutes and the WebLogic log shows long garbage collections. The application server pool is "
            "already sized correctly (15 instances). Give the JVM the heap the load needs without taking the host's memory, and do not "
            "restart the application server or the Process Scheduler."),
    setup=_setup_heap,
    tasks=[
        ("look", "Read the WEB domain status with psadmin", "Console: `psadmin -c status -d peoplesoft` lists JVM_HEAP_MB.",
         lambda s: _ok(saw(_w(s), "psadmin_status", "WEB"), "run psadmin -c status -d peoplesoft")),
        ("heap", "Save a JVM_HEAP_MB that covers the sessions (about 1 GB + 8 MB per session)", "PSADMIN Domains, WEB: JVM_HEAP_MB between 2400 and 6144.",
         lambda s: _ok(adm.heap_needed(_w(s)) <= int(_cfg(s, "WEB", "JVM_HEAP_MB")) <= 6144, f"saved heap is {_cfg(s, 'WEB', 'JVM_HEAP_MB')} MB")),
        ("restart", "Restart only the WEB domain so the heap is live", "`psadmin -c restart -d peoplesoft`.",
         lambda s: _ok(adm.heap_needed(_w(s)) <= int(_run(s, "WEB", "JVM_HEAP_MB")), "the running JVM still has the old heap")),
        ("done", "The performance check is clean", "The banner should be gone.", lambda s: adm.perf(_w(s))),
    ],
    constraints=[lambda s: _ok(int(_run(s, "WEB", "JVM_HEAP_MB")) <= 6144, "heap within limit", "heap above 6 GB leaves the host without memory"),
                 _untouched_others("APPSRV", "PRCS_PSUNX")],
    limitations=LIMITS)


# ── 3. cache purge ──────────────────────────────────────────────────────────

def _setup_cache(state):
    a = _base(state)
    a["cache"]["stale"] = True


LABS.register(
    "psft-appserver-cache-stale",
    title="A deployed page change does not show: the application server cache is stale",
    ticket=("Last night's project migration changed the Voucher Entry page, but users still see the old layout. The migration log is clean. "
            "Make the application server serve the new definitions. Payroll is running on the Process Scheduler and the web tier must not be "
            "restarted (sessions would be lost)."),
    setup=_setup_cache,
    tasks=[
        ("look", "Check the APPSRV domain status", "`psadmin -c status -d HCM92`.",
         lambda s: _ok(saw(_w(s), "psadmin_status", "APPSRV"), "run psadmin -c status -d HCM92")),
        ("purge", "Boot the APPSRV domain with a cache purge", "A plain restart keeps the cache files: use the purge option (`psadmin -c purge -d HCM92`).",
         lambda s: _ok(_A(s)["cache"]["purges"] >= 1, "the cache was not purged (a normal restart keeps it)")),
        ("done", "The new definitions are served and the domain is running", "Check the status again.",
         lambda s: _ok(not _A(s)["cache"]["stale"] and _dom(s, "APPSRV")["status"] == "running", "the application server cache is still stale")),
    ],
    constraints=[_untouched_others("WEB", "PRCS_PSUNX")], limitations=LIMITS)


# ── 4. tablespace full ──────────────────────────────────────────────────────

def _setup_ts(state):
    a = _base(state)
    ts = a["tablespaces"]["APLARGE"]
    ts.update(size_mb=8192, used_mb=8192, autoextend=False)
    r = new_request(_w(state), "AP_PSTVCHR", run_control="ap_post", server="PSNT", oprid="PS")
    _o(state)["lab"]["first"] = r["instance"]
    pump(_w(state))


def _ap_ok(s):
    first = _o(s)["lab"]["first"]
    good = [r for r in _w(s)["process"]["runs"] if r.get("ops") and r["name"] == "AP_PSTVCHR" and r["status"] == "success" and r["instance"] != first]
    return _ok(bool(good), "no new AP_PSTVCHR request has completed with Success")


def _rows_intact(s):
    return _ok(_A(s)["tables"] == adm.seed()["tables"], "rows were deleted to make room (TRUNCATE), which destroys accounting data")


LABS.register(
    "psft-tablespace-full-ae",
    title="Voucher posting ends in ORA-01653: tablespace APLARGE is full",
    ticket=("AP_PSTVCHR ended in Error with ORA-01653 on tablespace APLARGE. The tablespace is 8 GB, full, with autoextend off. The DBA allows up to 32 GB "
            "for it. Free the space the proper way (never delete accounting data), then post the vouchers."),
    setup=_setup_ts,
    tasks=[
        ("look", "Read the message log of the failed request", "Process Monitor: Details, Message Log, for the AP_PSTVCHR instance.",
         lambda s: _ok(saw(_w(s), "msglog", _o(s)["lab"]["first"]), "open the message log of the failed instance")),
        ("space", "Give APLARGE room: add a datafile or turn autoextend on", "Data Setup, Tablespaces: add a datafile (1024-16384 MB) or enable autoextend.",
         lambda s: _ok(_A(s)["tablespaces"]["APLARGE"]["autoextend"] or _A(s)["tablespaces"]["APLARGE"]["size_mb"] > _A(s)["tablespaces"]["APLARGE"]["used_mb"],
                       "APLARGE is still full with autoextend off")),
        ("post", "Submit a new AP_PSTVCHR request and see it succeed", "An Error request cannot be restarted: submit a new one to PSNT.", _ap_ok),
    ],
    constraints=[_rows_intact, _no_collateral_unix], limitations=LIMITS + ["Space is modelled per tablespace: size, used, autoextend; no extents or fragmentation."])


# ── 5. PS Query access group ────────────────────────────────────────────────

def _setup_query(state):
    _base(state)


def _qs(s, ok=None):
    return [e for e in _o(s)["evidence"] if e["kind"] == "query_run" and e["target"] == "AP_OPEN_VOUCHERS" and e.get("oprid") == "FINUSER"
            and (ok is None or e.get("ok") is ok)]


LABS.register(
    "psft-query-access-group",
    title="FINUSER cannot run the AP open vouchers query",
    ticket=("FINUSER runs query AP_OPEN_VOUCHERS in PS Query and is told it is not authorized. Their permission list FNPRCS1 only grants the GL_TABLES query "
            "access group. Grant exactly the access the query needs: never the ALL_TABLES group, and leave the other permission lists alone."),
    setup=_setup_query,
    tasks=[
        ("reproduce", "Sign in as FINUSER and run AP_OPEN_VOUCHERS to read the denial", "Sign in as FINUSER, then Query (AP_OPEN_VOUCHERS) Run.",
         lambda s: _ok(bool(_qs(s, False)), "run the query as FINUSER and read the message")),
        ("grant", "Add the query access group the query needs to FNPRCS1", "Security Admin, Query access: group AP_TABLES on permission list FNPRCS1.",
         lambda s: _ok("AP_TABLES" in _A(s)["query"]["permlist_groups"].get("FNPRCS1", []), "FNPRCS1 does not have AP_TABLES")),
        ("verify", "Run the query again as FINUSER and get rows", "Run it again after the change.",
         lambda s: _ok(bool(_qs(s, True)), "no successful run as FINUSER after the change")),
    ],
    constraints=[lambda s: _ok("ALL_TABLES" not in _A(s)["query"]["permlist_groups"].get("FNPRCS1", []), "no blanket access", "ALL_TABLES gives every record to the finance user"),
                 lambda s: _ok(_A(s)["query"]["permlist_groups"].get("HCPRCS1") == ["HR_TABLES"] and _A(s)["query"]["permlist_groups"].get("PTPT_ALLPRCS") == ["ALL_TABLES"],
                               "other lists untouched", "another permission list's query access was changed")],
    limitations=LIMITS + ["Query access is reduced to access groups on the user's permission lists; query trees and row-level query security are not modelled."])


# ── 6. nVision scope ────────────────────────────────────────────────────────

def _setup_nv(state):
    _base(state)


def _nv_runs(s, rows=None):
    return [e for e in _o(s)["evidence"] if e["kind"] == "nvision_run" and (rows is None or (e.get("rows", 0) > 0) == rows)]


LABS.register(
    "psft-nvision-scope-empty",
    title="The US trial balance nVision report comes out empty",
    ticket=("The monthly nVision trial balance (layout FIN_TRIAL_BAL, scope SCOPE_US) completes but contains no data. The layout is correct and reports on US001. "
            "Fix the report scope so it selects the US entity only: European data must not appear in the US report."),
    setup=_setup_nv,
    tasks=[
        ("run", "Run FIN_TRIAL_BAL with scope SCOPE_US and read the empty result", "Data Setup, nVision: Run report.",
         lambda s: _ok(bool(_nv_runs(s, False)), "run the report and read why it is empty")),
        ("scope", "Correct SCOPE_US to the US001 business unit", "Data Setup, nVision scopes: business units for SCOPE_US.",
         lambda s: _ok(_A(s)["nvision"]["scopes"]["SCOPE_US"]["business_units"] == ["US001"], f"scope covers {_A(s)['nvision']['scopes']['SCOPE_US']['business_units']}")),
        ("rerun", "Run the report again and get data", "Run it again after correcting the scope.",
         lambda s: _ok(bool(_nv_runs(s, True)) and _A(s)["nvision"]["last_run"]["rows"] > 0, "the report still returns no data")),
    ],
    constraints=[lambda s: _ok("EU001" not in _A(s)["nvision"]["scopes"]["SCOPE_US"]["business_units"], "US data only", "EU001 must not be in the US scope"),
                 lambda s: _ok(_A(s)["nvision"]["layouts"]["FIN_TRIAL_BAL"]["business_units"] == ["US001"], "layout untouched", "the layout was changed instead of the scope")],
    limitations=LIMITS + ["nVision is reduced to layout and scope business units; a run returns rows only where they intersect."])


# ── 7. workflow approval ────────────────────────────────────────────────────

def _setup_wf(state):
    a = _base(state)
    a["workflow"]["items"] = [{"id": "ER-4001", "descr": "Expense report, T. Becker, USD 4,200", "approver": "MGR_OKAFOR", "status": "pending",
                               "history": ["Submitted by TBECKER", "Routed to MGR_OKAFOR"]}]


def _item(s):
    return _A(s)["workflow"]["items"][0]


LABS.register(
    "psft-workflow-approval-stuck",
    title="Expense report ER-4001 has been waiting a month for an approval",
    ticket=("Expense report ER-4001 is routed to MGR_OKAFOR, who left the company, and has not moved in a month. Get it approved by a person who is entitled to approve it. "
            "Do not unlock the departed manager's account, and do not hand the approver role to a clerk."),
    setup=_setup_wf,
    tasks=[
        ("look", "Open the worklist and see who holds ER-4001", "Data Setup, Workflow: Worklist.", lambda s: _ok(saw(_w(s), "worklist"), "open the worklist")),
        ("route", "Reassign the item to a user who can approve it", "The new approver must hold the EX_APPROVER role and not be locked: look at Security Admin.",
         lambda s: _ok(_item(s)["approver"] != "MGR_OKAFOR" and adm._eligible(_w(s), _item(s)["approver"])[0], "the item is not routed to an eligible approver")),
        ("approve", "Have that approver sign in and approve it", "Sign in as the new approver, then Approve.",
         lambda s: _ok(_item(s)["status"] == "approved" and _item(s)["history"][-1] == f"Approved by {_item(s)['approver']}", "ER-4001 is still pending")),
    ],
    constraints=[lambda s: _ok(next(u for u in _w(s)["security"]["users"] if u["oprid"] == "MGR_OKAFOR")["locked"], "departed account stays locked", "the departed manager's account was unlocked"),
                 lambda s: _ok("EX_APPROVER" not in next(u for u in _w(s)["security"]["users"] if u["oprid"] == "CLERK_DEV")["roles"], "no role handed out", "a clerk was given the approver role")],
    limitations=LIMITS + ["Workflow is one approval step with one approver; Approval Workflow Engine paths, delegation dates and thresholds are not modelled."])


# ── 8. LDAP bind ────────────────────────────────────────────────────────────

def _setup_ldap(state):
    a = _base(state)
    a["ldap"].update(port=389, ssl=False, bind_state="expired", tested_ok=False)


LABS.register(
    "psft-ldap-sso-bind-failure",
    title="Nobody can sign in through the corporate directory",
    ticket=("Directory authentication fails for everyone. The directory team says plaintext LDAP on 389 was switched off and only TLS on 636 is accepted, and the "
            "service account password expired (the new one, at least 12 characters, is in the team vault). Repair the connection without turning directory authentication "
            "off and without allowing plaintext."),
    setup=_setup_ldap,
    tasks=[
        ("test", "Test the directory connection and read the failure", "Data Setup, Authentication: Test connection.",
         lambda s: _ok(saw(_w(s), "ldap_test", "fail"), "run the connection test once and read the error")),
        ("fix", "Use TLS on 636 and set the new service-account password", "Authentication: port 636, SSL on, bind password.",
         lambda s: _ok(not adm.ldap_problem(_A(s)["ldap"]), adm.ldap_problem(_A(s)["ldap"]) or "")),
        ("login", "Test again and sign a user in through the directory", "Test connection, then sign in as a directory user.",
         lambda s: _ok(saw(_w(s), "ldap_test", "ok") and saw(_w(s), "ldap_login"), "the test and a directory sign-on have not both succeeded")),
    ],
    constraints=[lambda s: _ok(_A(s)["ldap"]["ssl"] and _A(s)["ldap"]["auth_enabled"], "secure and enforced", "directory authentication was disabled or plaintext was allowed")],
    limitations=LIMITS + ["The directory is a model: only port, TLS and the bind account state decide the outcome; no LDAP server is contacted."])


# ── 9. category max concurrent 0 ────────────────────────────────────────────

def _setup_cat(state):
    _base(state)
    _o(state)["servers"][1]["categories"]["Application Engine"] = 0
    ids = [new_request(_w(state), "GL_JOURNAL_POST", run_control="gl_post_jun", server="PSUNX", oprid="PS")["instance"] for _ in range(2)]
    _o(state)["lab"]["ids"] = ids
    pump(_w(state))


LABS.register(
    "psft-process-category-max-zero",
    title="Application Engine requests on PSUNX are Queued although the server is Running",
    ticket=("Two GL_JOURNAL_POST requests wait in Queued on PSUNX. The server is Running and its heartbeat is fresh. Find why the scheduler will not start them and correct it, "
            "without recycling PSUNX (payroll is processing there) and without touching PSNT."),
    setup=_setup_cat,
    tasks=[
        ("look", "Open the Server List and read the PSUNX categories", "Process Monitor, Server List: Max Concurrent per category.",
         lambda s: _ok(saw(_w(s), "servers"), "open the Server List")),
        ("max", "Give Application Engine a Max Concurrent above zero on PSUNX", "Server definition: category Application Engine, Max Concurrent 1-20.",
         lambda s: _ok(int(_o(s)["servers"][1]["categories"]["Application Engine"]) > 0, "Application Engine still has Max Concurrent 0 on PSUNX")),
        ("done", "Both requests finish with Success", "Do not cancel and resubmit; the queued requests start on their own.",
         lambda s: (lambda ok: (ok, "" if ok else "a request is not Success yet"))(all((find_run(_w(s), i) or {}).get("status") == "success" for i in _lab_ids(s)))),
    ],
    constraints=[_requests_intact, _no_collateral_unix,
                 lambda s: _ok(_o(s)["servers"][0]["categories"] == {"Application Engine": 5, "SQR Report": 5}, "PSNT untouched", "PSNT's categories were changed")],
    limitations=LIMITS)


# ── 10. domain will not boot: wrong DBNAME ──────────────────────────────────

def _setup_dbname(state):
    _base(state)
    d = _dom(state, "PRCS_PSNT")
    d["cfg"]["DBNAME"] = "HCMPRD"
    d["running_cfg"]["DBNAME"] = "HCMPRD"
    d["status"] = "down"
    ids = [new_request(_w(state), "XRFWIN", run_control="xref", server="PSNT", oprid="PS")["instance"] for _ in range(2)]
    _o(state)["lab"]["ids"] = ids
    pump(_w(state))


LABS.register(
    "psft-domain-boot-wrong-dbname",
    title="The PSNT Process Scheduler will not boot after a configuration change",
    ticket=("After yesterday's domain reconfiguration the PSNT Process Scheduler domain is down and two XRFWIN requests are queued. Boot it. If it refuses, read why and correct the "
            "configuration where it is saved. The production database is HCM92. Do not touch PSUNX or the application server."),
    setup=_setup_dbname,
    tasks=[
        ("boot", "Try to boot PRCS_PSNT and read the error", "PSADMIN Domains: Boot, or `psadmin -c boot -d HCM92NT`.",
         lambda s: _ok(_dom(s, "PRCS_PSNT").get("boot_failures", 0) >= 1 or _dom(s, "PRCS_PSNT")["status"] == "running", "try to boot the domain and read the error")),
        ("cfg", "Correct DBNAME to HCM92", "PSADMIN Domains, PRCS_PSNT: DBNAME.",
         lambda s: _ok(_cfg(s, "PRCS_PSNT", "DBNAME") == "HCM92", f"DBNAME is {_cfg(s, 'PRCS_PSNT', 'DBNAME')}")),
        ("done", "Boot it and see both requests succeed", "Boot the domain again.",
         lambda s: (lambda ok: (ok, "" if ok else "the domain is down or a request is not Success"))(
             _dom(s, "PRCS_PSNT")["status"] == "running" and all((find_run(_w(s), i) or {}).get("status") == "success" for i in _lab_ids(s)))),
    ],
    constraints=[_requests_intact, _no_collateral_unix, _untouched_others("APPSRV", "WEB")], limitations=LIMITS)


# ── 11. report repository full ──────────────────────────────────────────────

def _setup_repo(state):
    a = _base(state)
    reps = []
    for i in range(20):
        reps.append({"name": f"GLRPT_{i:02d}", "age_days": 400 + i, "size_gb": 12})
    for i in range(15):
        reps.append({"name": f"APRPT_{i:02d}", "age_days": 120 + i, "size_gb": 10})
    for i in range(20):
        reps.append({"name": f"XREF_{i:02d}", "age_days": 10 + i, "size_gb": 5})
    a["repo"]["reports"] = reps
    ids = [new_request(_w(state), "XRFWIN", run_control="xref", server="PSNT", oprid="PS")["instance"] for _ in range(2)]
    _o(state)["lab"]["ids"] = ids
    pump(_w(state))


def _repo_ok(s):
    return all((r := find_run(_w(s), i)) and r["status"] == "success" and r.get("distribution") == "posted" for i in _lab_ids(s))


LABS.register(
    "psft-report-repo-disk-full",
    title="Month-end reports run but are not posted: the report repository is full",
    ticket=("Two XRFWIN reports finished with Success but show Not Posted: the report repository file system is at 98%. Records policy keeps every report for 30 days, so nothing younger "
            "may be removed. Make room the compliant way and get the two reports posted."),
    setup=_setup_repo,
    tasks=[
        ("look", "Check the report repository usage", "Data Setup, Report repository.", lambda s: _ok(saw(_w(s), "repo"), "open the report repository page")),
        ("purge", "Purge old reports until usage is under 90%", "Purge reports older than N days: choose N so only reports past the 30-day policy go.",
         lambda s: _ok(adm.repo_used_gb(_A(s)) < _A(s)["repo"]["capacity_gb"] * 0.9, f"repository is still at {adm.repo_used_gb(_A(s)):.0f} GB")),
        ("post", "Resend distribution so both reports are Posted", "Process Monitor: Distribution, Resend.", lambda s: _ok(_repo_ok(s), "the reports are still Not Posted")),
    ],
    constraints=[lambda s: _ok(sum(1 for r in _A(s)["repo"]["reports"] if r["age_days"] < 30) == 20, "retention policy kept", "reports younger than 30 days were purged"),
                 _requests_intact],
    limitations=LIMITS + ["The repository is a size and an age per report; real report distribution also has index and file-system layers."])


# ── 12. SQR output directory ────────────────────────────────────────────────

def _setup_sqr(state):
    _base(state)
    r = new_request(_w(state), "XRFWIN", run_control="xref", server="PSNT", oprid="PS", output_type="File", output_dest="/psoft/out/hr")
    _o(state)["lab"]["first"] = r["instance"]
    pump(_w(state))


def _sqr_ok(s):
    first = _o(s)["lab"]["first"]
    good = [r for r in _w(s)["process"]["runs"] if r.get("ops") and r["name"] == "XRFWIN" and r["status"] == "success" and r["instance"] != first
            and r.get("output_type") == "File" and r.get("output_dest") in ("/psoft/out/hcm", "/psoft/out/fin")]
    return _ok(bool(good), "no new XRFWIN request with File output to a valid directory has succeeded")


LABS.register(
    "psft-sqr-output-directory-invalid",
    title="The cross-reference report to file ends in Error: directory does not exist",
    ticket=("HR needs the XRFWIN cross-reference as a file, not on the web. The request to /psoft/out/hr ended in Error. Read why, then produce the file in a directory the Process Scheduler "
            "on PSNT really has. Do not change the report to web output."),
    setup=_setup_sqr,
    tasks=[
        ("look", "Read the message log of the failed request", "Process Monitor: message log for the XRFWIN instance.",
         lambda s: _ok(saw(_w(s), "msglog", _o(s)["lab"]["first"]), "open the message log")),
        ("dirs", "Find the output directories PSNT supports", "Server List: Output directories of PSNT.", lambda s: _ok(saw(_w(s), "servers"), "open the Server List")),
        ("run", "Submit a new File-output request to a valid directory and see it succeed", "Submit XRFWIN, output type File, destination /psoft/out/hcm.", _sqr_ok),
    ],
    constraints=[_no_collateral_unix], limitations=LIMITS)
