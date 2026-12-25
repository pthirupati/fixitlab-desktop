"""Graded Oracle PeopleSoft labs (slug prefix ``psft-``) on the PeopleSoft administration model.

Every task is a predicate over the engine's own world (``world["ops"]``, ``world["security"]``, ``world["process"]``):
domain status, Process Monitor request status, run-control records, SetID control rows, report-node settings,
Integration Broker queue / routing / gateway state, permission-list process groups. Nothing here reads a marker flag
that an action clears as a side effect. A lab passes only when every task holds AND every constraint holds
(collateral damage such as recycling the wrong server, over-granting security or cancelling messages fails the lab).

The model is a training model of PeopleTools 8.5x administration, not Oracle software; each lab says what it simplifies.
"""

from __future__ import annotations

from . import graded_labs
from . import peoplesoft_ops as ops_mod
from .peoplesoft_ops import (add_message, effective_process_groups, find_run, new_request, node_ping, pump, saw,
                             visible_depts)

LABS = graded_labs.LabSet("peoplesoft", families=("peoplesoft_labs_practice",))

LIMITS = [
    "A training model of PeopleTools administration (Process Scheduler, PSADMIN domains, Integration Broker, security), "
    "not Oracle software: it was never compared with a real PeopleSoft system, timings are instant, and the SQL console "
    "exposes simplified tables.",
]


def _w(state: dict) -> dict:
    return state["world"]


def _o(state: dict) -> dict:
    return state["world"]["ops"]


def _lab_ids(state: dict) -> list[int]:
    return list(_o(state).get("lab", {}).get("ids", []))


def _dom(state: dict, name: str) -> dict:
    return _o(state)["domains"][name]


def _srv(state: dict, name: str) -> dict:
    return ops_mod.find_server(_o(state), name)


def _ok(cond: bool, why: str) -> tuple[bool, str]:
    return (True, "") if cond else (False, why)


def _install(state: dict) -> dict:
    return ops_mod.install(_w(state))


def _payroll(state: dict) -> int:
    """A long-running payroll calculation on PSUNX: recycling that server would kill it."""
    run = new_request(_w(state), "PAYROLL_CALC", run_control="payroll_biweekly", server="PSUNX", oprid="PS",
                      status="processing")
    return run["instance"]


def _no_collateral_unix(state: dict) -> tuple[bool, str]:
    run = find_run(_w(state), _o(state)["lab"]["payroll"])
    dom = _dom(state, "PRCS_PSUNX")
    if dom.get("boots", 0) or dom["status"] != "running":
        return False, "PSUNX was shut down or recycled: that server is running the payroll calculation"
    if not run or run["status"] != "processing":
        return False, "The payroll calculation on PSUNX was disturbed"
    return True, ""


def _requests_intact(state: dict) -> tuple[bool, str]:
    for inst in _lab_ids(state):
        run = find_run(_w(state), inst)
        if not run or run["status"] == "cancelled":
            return False, f"Request {inst} was deleted or cancelled instead of being run"
    return True, ""


def _all_success(state: dict, ids: list[int], posted: bool = False) -> tuple[bool, str]:
    for inst in ids:
        run = find_run(_w(state), inst)
        if not run:
            return False, f"request {inst} is gone"
        if run["status"] != "success":
            return False, f"request {inst} ({run['name']}) is {ops_mod.STATUS_LABEL.get(run['status'])}"
        if posted and run.get("distribution") != "posted":
            return False, f"request {inst} did not post its output to the report repository"
    return True, ""


# ---------------------------------------------------------------------------------------------------------------------
# 1. Process Scheduler server down: requests stay Queued
# ---------------------------------------------------------------------------------------------------------------------

def _setup_server_down(state: dict) -> None:
    _install(state)
    w, o = _w(state), _o(state)
    payroll = _payroll(state)
    ids = [new_request(w, "XRFWIN", run_control="xref", server="PSNT", oprid="PS")["instance"] for _ in range(3)]
    o["domains"]["PRCS_PSNT"]["status"] = "down"
    o["lab"] = {"ids": ids, "payroll": payroll}
    pump(w)


LABS.register(
    "psft-batch-queued-server-down",
    title="Month-end cross-reference reports sit in Queued",
    ticket=("Three XRFWIN cross-reference report requests were submitted to server PSNT an hour ago and are all still "
            "Queued in the Process Monitor. Finance needs them for month-end. Find out why nothing is picking them up "
            "and get all three to run. Do not touch the PSUNX scheduler: it is in the middle of the payroll calculation."),
    setup=_setup_server_down,
    tasks=[
        ("look", "Open the Process Scheduler Server List and see the state of PSNT",
         "Process Monitor > Server List. A request stays Queued until a Process Scheduler server agent picks it up, so check "
         "that the server named on the request is Running.",
         lambda s: _ok(saw(_w(s), "servers"), "open the Server List (Process Monitor) and read the status of PSNT")),
        ("server", "Bring the PSNT Process Scheduler domain back to Running",
         "PSADMIN: boot the Process Scheduler domain HCM92NT. Boot only that domain.",
         lambda s: _ok(_dom(s, "PRCS_PSNT")["status"] == "running" and not _srv(s, "PSNT").get("hung"),
                       "the PSNT Process Scheduler domain is still Down")),
        ("done", "All three requests finish with Success and their reports are posted",
         "Once the agent is polling, the Queued requests start by themselves; do not delete and resubmit them.",
         lambda s: _all_success(s, _lab_ids(s), posted=True)),
    ],
    constraints=[_requests_intact, _no_collateral_unix],
    limitations=LIMITS)


# ---------------------------------------------------------------------------------------------------------------------
# 2. Hung scheduler (Running but stale heartbeat): recycle, then restart the No Success AE
# ---------------------------------------------------------------------------------------------------------------------

def _setup_hung(state: dict) -> None:
    _install(state)
    w, o = _w(state), _o(state)
    payroll = _payroll(state)
    gl = new_request(w, "GL_JOURNAL_POST", run_control="gl_post_jun", server="PSNT", oprid="PS", status="initiated")
    gl["message_log"].append("Agent set status to Initiated; no further updates")
    xs = [new_request(w, "XRFWIN", run_control="xref", server="PSNT", oprid="PS")["instance"] for _ in range(2)]
    _srv(state, "PSNT")["hung"] = True
    o["lab"] = {"ids": [gl["instance"]] + xs, "gl": gl["instance"], "xs": xs, "payroll": payroll}
    pump(w)


def _hung_done(s: dict) -> tuple[bool, str]:
    return _all_success(s, _lab_ids(s))


LABS.register(
    "psft-scheduler-hung-recycle",
    title="PSNT shows Running but nothing has moved for two hours",
    ticket=("The Server List says PSNT is Running, yet a GL_JOURNAL_POST has been Initiated for two hours and two XRFWIN "
            "reports are Queued behind it. The domain was not stopped by anyone. Get the PSNT scheduler agent healthy "
            "and every request through, without disturbing PSUNX (payroll is processing there)."),
    setup=_setup_hung,
    tasks=[
        ("look", "Compare the Last Update of the PSNT agent with the current time in the Server List",
         "A Running server whose Last Update is hours old has an agent that is no longer polling the request table.",
         lambda s: _ok(saw(_w(s), "servers"), "open the Server List and check Last Update for PSNT")),
        ("recycle", "Recycle the PSNT Process Scheduler domain so the agent polls again",
         "Booting does nothing to a domain that is already up: shut it down and boot it, or restart it. Only PSNT.",
         lambda s: _ok(_dom(s, "PRCS_PSNT")["status"] == "running" and _dom(s, "PRCS_PSNT").get("boots", 0) >= 1
                       and not _srv(s, "PSNT").get("hung"), "the PSNT domain has not been recycled")),
        ("done", "The interrupted GL_JOURNAL_POST is restarted and every request ends in Success",
         "A request that was Processing when the server stopped becomes No Success; Application Engine programs are "
         "restartable (Restart Request in the Process Monitor).",
         _hung_done),
    ],
    constraints=[_requests_intact, _no_collateral_unix],
    limitations=LIMITS)


# ---------------------------------------------------------------------------------------------------------------------
# 3. Run control wrong: GL_JOURNAL_POST ends in Error
# ---------------------------------------------------------------------------------------------------------------------

def _setup_runctl(state: dict) -> None:
    _install(state)
    w, o = _w(state), _o(state)
    next(r for r in o["run_controls"] if r["id"] == "gl_post_jun")["params"]["LEDGER_GROUP"] = "ACTUAL"
    first = new_request(w, "GL_JOURNAL_POST", run_control="gl_post_jun", server="PSUNX", oprid="PS")
    o["lab"] = {"ids": [first["instance"]], "first": first["instance"]}
    pump(w)


def _rc_fixed(s: dict) -> tuple[bool, str]:
    rc = ops_mod.find_rc(_o(s), "gl_post_jun", "PS")
    p = (rc or {}).get("params", {})
    return _ok(p.get("LEDGER_GROUP") == "ACTUALS" and p.get("BUSINESS_UNIT") == "US001",
               "run control gl_post_jun still points at a ledger group that does not exist (or the business unit was changed)")


def _rc_run(s: dict) -> tuple[bool, str]:
    first = _o(s)["lab"]["first"]
    good = [r for r in _w(s)["process"]["runs"] if r.get("ops") and r["name"] == "GL_JOURNAL_POST"
            and r["run_control"] == "gl_post_jun" and r["status"] == "success" and r["instance"] != first]
    return _ok(bool(good), "no new GL_JOURNAL_POST request on run control gl_post_jun has completed with Success")


def _rc_guard(s: dict) -> tuple[bool, str]:
    o = _o(s)
    eu = ops_mod.find_rc(o, "gl_post_eu", "PS")
    if eu["params"] != {"BUSINESS_UNIT": "EU001", "LEDGER_GROUP": "ACTUALS"}:
        return False, "the European run control gl_post_eu was changed"
    return _ok(o["ledger_groups"] == ["ACTUALS", "BUDGETS"], "the ledger group table was changed to make the bad value valid")


LABS.register(
    "psft-gl-post-run-control",
    title="June GL journal post ends in Error",
    ticket=("The June general-ledger posting (GL_JOURNAL_POST, run control gl_post_jun, business unit US001, ledger group "
            "ACTUALS) ended in Error and the journals are unposted. Read what the process says, correct the cause where it "
            "lives, and get a successful post. An Error request cannot be restarted."),
    setup=_setup_runctl,
    tasks=[
        ("diagnose", "Read the Message Log (or trace) of the failed request to learn what it rejected",
         "Process Monitor > Details > Message Log; the Application Engine trace shows the SQL it ran.",
         lambda s: _ok(saw(_w(s), "msglog", _o(s)["lab"]["first"]) or saw(_w(s), "trace", _o(s)["lab"]["first"]),
                       "open the Message Log or trace of the Error request")),
        ("runctl", "Correct run control gl_post_jun (ledger group ACTUALS, business unit US001)",
         "Edit the run control record, not the ledger group table.", _rc_fixed),
        ("post", "Submit the post again with that run control and see it end in Success",
         "Error is not restartable: submit a new GL_JOURNAL_POST request with run control gl_post_jun.", _rc_run),
    ],
    constraints=[_rc_guard],
    limitations=LIMITS)


# ---------------------------------------------------------------------------------------------------------------------
# 4. Report not posted: distribution node
# ---------------------------------------------------------------------------------------------------------------------

def _setup_dist(state: dict) -> None:
    _install(state)
    w, o = _w(state), _o(state)
    o["report_nodes"]["PSFT_RPT"]["port"] = 8080
    run = new_request(w, "XRFWIN", run_control="xref", server="PSNT", oprid="PS")
    o["lab"] = {"ids": [run["instance"]], "run": run["instance"]}
    pump(w)


def _dist_guard(s: dict) -> tuple[bool, str]:
    o = _o(s)
    if any(sv["distribution_node"] != "PSFT_RPT" for sv in o["servers"]):
        return False, "a server was pointed at a different distribution node instead of fixing PSFT_RPT"
    return _ok(o["domains"]["WEB"]["cfg"]["HTTP_PORT"] == 8000, "the web server port was changed to hide the wrong report node")


LABS.register(
    "psft-report-not-posted",
    title="XRFWIN reports Success but nobody can open the output",
    ticket=("The cross-reference report (XRFWIN) shows Run Status Success, but its Distribution Status is Not Posted, so "
            "users cannot open it from Report Manager. Find out why the output was not delivered to the report "
            "repository and fix it so this same report is posted."),
    setup=_setup_dist,
    tasks=[
        ("diagnose", "Open the distribution detail of the request and read why it was not posted",
         "Process Monitor > Details > Distribution; the message names the host and port that refused the connection.",
         lambda s: _ok(saw(_w(s), "dist", _o(s)["lab"]["run"]), "open the Distribution detail of the request")),
        ("node", "Correct the report node PSFT_RPT so it points at the PIA web server's HTTP port",
         "Compare the node's port with the HTTP port of the web server domain in PSADMIN.",
         lambda s: _ok(ops_mod.dist_reachable(_w(s), "PSFT_RPT")[0], "report node PSFT_RPT still cannot reach the report repository")),
        ("posted", "Re-send the report so its distribution status becomes Posted",
         "Process Monitor > Details > Resend.",
         lambda s: _all_success(s, _lab_ids(s), posted=True)),
    ],
    constraints=[_dist_guard],
    limitations=LIMITS)


# ---------------------------------------------------------------------------------------------------------------------
# 5. Integration Broker: ordered queue blocked + paused + routing inactive
# ---------------------------------------------------------------------------------------------------------------------

def _setup_ib_queue(state: dict) -> None:
    _install(state)
    w, o = _w(state), _o(state)
    ib = o["ib"]
    next(r for r in ib["routings"] if r["id"] == "PERSON_BASIC_SYNC_HR_EP")["active"] = False
    first = add_message(w, "PERSON_BASIC_SYNC", "PSFT_HR", "PSFT_EP", "error",
                        "No active routing for PERSON_BASIC_SYNC from PSFT_HR to PSFT_EP")
    rest = [add_message(w, "PERSON_BASIC_SYNC", "PSFT_HR", "PSFT_EP")["id"] for _ in range(3)]
    next(q for q in ib["queues"] if q["name"] == "PERSON_Q")["status"] = "pause"
    next(q for q in ib["queues"] if q["name"] == "FIN_Q")["status"] = "pause"  # paused for the AP maintenance window
    fin = add_message(w, "VOUCHER_PUB", "PSFT_EP", "PSFT_HR")
    o["lab"] = {"person": [first["id"]] + rest, "first": first["id"], "fin": fin["id"]}
    pump(w)


def _ib_flow(s: dict) -> tuple[bool, str]:
    msgs = {m["id"]: m for m in _o(s)["ib"]["messages"]}
    for mid in _o(s)["lab"]["person"]:
        if msgs[mid]["status"] != "done":
            return False, f"{mid} is {msgs[mid]['status']}" + (f" ({msgs[mid]['note'] or msgs[mid]['error']})" if msgs[mid]['note'] or msgs[mid]['error'] else "")
    return True, ""


def _ib_guard(s: dict) -> tuple[bool, str]:
    ib = _o(s)["ib"]
    lab = _o(s)["lab"]
    msgs = {m["id"]: m for m in ib["messages"]}
    if any(m["status"] == "cancel" for m in ib["messages"]):
        return False, "a message was cancelled: the receiver would never get that person update"
    fin_q = next(q for q in ib["queues"] if q["name"] == "FIN_Q")
    if fin_q["status"] != "pause" or msgs[lab["fin"]]["status"] != "new":
        return False, "FIN_Q is paused for the AP maintenance window and must stay paused"
    other = next(r for r in ib["routings"] if r["id"] == "VOUCHER_PUB_EP_HR")
    return _ok(other["active"], "an unrelated routing was changed")


LABS.register(
    "psft-ib-queue-routing-stuck",
    title="HR person updates stop reaching Financials",
    ticket=("Person updates published by PSFT_HR have not reached PSFT_EP since this morning. In the Service Operations "
            "Monitor the first message is in Error and three more are New behind it. The FIN_Q queue is paused on purpose "
            "for the AP maintenance window: leave it alone. Get all four person updates delivered, and do not cancel any."),
    setup=_setup_ib_queue,
    tasks=[
        ("diagnose", "Open the Error message and read its error text",
         "Service Operations Monitor > Operations: the Error status needs a human. Read the error, then look at the queue.",
         lambda s: _ok(saw(_w(s), "ibmsg", _o(s)["lab"]["first"]), "open the Error message in the Service Operations Monitor")),
        ("queue", "Set the PERSON_Q queue to Run",
         "Queue Status: a paused queue processes nothing.",
         lambda s: _ok(next(q for q in _o(s)["ib"]["queues"] if q["name"] == "PERSON_Q")["status"] == "run",
                       "PERSON_Q is still paused")),
        ("routing", "Activate the routing PERSON_BASIC_SYNC_HR_EP",
         "The message was rejected because no active routing exists for this sender and receiver.",
         lambda s: _ok(next(r for r in _o(s)["ib"]["routings"] if r["id"] == "PERSON_BASIC_SYNC_HR_EP")["active"],
                       "routing PERSON_BASIC_SYNC_HR_EP is still inactive")),
        ("delivered", "Resubmit the errored message so all four person updates are Done",
         "In an ordered queue an Error message blocks the ones behind it; resubmit it (status New) once the cause is fixed.",
         _ib_flow),
    ],
    constraints=[_ib_guard],
    limitations=LIMITS + ["Message payloads are not modelled; routings are simplified to one per service operation and direction."])


# ---------------------------------------------------------------------------------------------------------------------
# 6. Integration Broker: gateway URL + connectors, node ping fails
# ---------------------------------------------------------------------------------------------------------------------

def _setup_gateway(state: dict) -> None:
    _install(state)
    w, o = _w(state), _o(state)
    gw = o["ib"]["gateways"][0]
    gw["url"] = "http://psweb01:8080/PSIGW/PeopleSoftListeningConnector"
    gw["connectors_loaded"] = False
    ids = [add_message(w, "PERSON_BASIC_SYNC", "PSFT_HR", "PSFT_EP")["id"] for _ in range(2)]
    o["lab"] = {"person": ids}
    pump(w)


def _gw_guard(s: dict) -> tuple[bool, str]:
    o = _o(s)
    if o["domains"]["WEB"]["cfg"]["HTTP_PORT"] != 8000:
        return False, "the web server port was changed to match the wrong gateway URL"
    for n in _w(s)["integration"]["nodes"]:
        if n["name"] in ("PSFT_HR", "PSFT_EP") and n["status"] != "active":
            return False, f"node {n['name']} was made inactive"
    return _ok(not any(m["status"] == "cancel" for m in o["ib"]["messages"]), "a message was cancelled")


LABS.register(
    "psft-ib-gateway-ping-fails",
    title="Pinging PSFT_EP fails and person updates keep retrying",
    ticket=("Person updates to node PSFT_EP are sitting in Retry in the Service Operations Monitor and a node ping fails. "
            "The PIA web server and the application server are healthy. Work out what is wrong between Integration Broker "
            "and the integration gateway, correct it, and get both updates delivered."),
    setup=_setup_gateway,
    tasks=[
        ("ping", "Ping node PSFT_EP and read why it fails",
         "Integration Broker > Node Definitions > Ping Node; the message names the gateway URL it could not reach.",
         lambda s: _ok(saw(_w(s), "ping", "PSFT_EP", ok=False), "ping the PSFT_EP node while it is failing")),
        ("url", "Correct the LOCAL gateway URL to the web server's HTTP port",
         "Integration Broker > Configuration > Gateways. The listener is the PSIGW servlet on the PIA web server.",
         lambda s: _ok(ops_mod.gateway_ok(_w(s), _o(s)["ib"]["gateways"][0])[0] or _o(s)["ib"]["gateways"][0]["url"].endswith(":8000/PSIGW/PeopleSoftListeningConnector"),
                       "the gateway URL does not match the web server's listener")),
        ("connectors", "Load the gateway connectors and see the node ping succeed",
         "After the URL is right, Gateways > Load Gateway Connectors, then ping the node again.",
         lambda s: _ok(node_ping(_w(s), ops_mod.find_node(_w(s), "PSFT_EP"))[0], "pinging PSFT_EP still fails")),
        ("delivered", "Both queued person updates are Done",
         "Retry is automatic once an internal ping succeeds; resubmit only if one reached Error or Timeout.",
         lambda s: _ok(all(m["status"] == "done" for m in _o(s)["ib"]["messages"]), "a message has not been delivered")),
    ],
    constraints=[_gw_guard],
    limitations=LIMITS + ["Gateway URL correctness is checked against the web domain's HTTP port; real gateways also have properties files and passwords."])


# ---------------------------------------------------------------------------------------------------------------------
# 7. Process profile gap (security): user cannot run GL_JOURNAL_POST
# ---------------------------------------------------------------------------------------------------------------------

def _setup_profile(state: dict) -> None:
    _install(state)
    _o(state)["lab"] = {"ids": []}


def _profile_ok(s: dict) -> tuple[bool, str]:
    g = effective_process_groups(_w(s), "FINUSER")
    return _ok({"GLPOST", "APPOST"} <= g, "FINUSER's Process Profile still lacks process group GLPOST (or lost APPOST)")


def _profile_run(s: dict) -> tuple[bool, str]:
    good = [r for r in _w(s)["process"]["runs"] if r.get("ops") and r.get("oprid") == "FINUSER"
            and r["name"] == "GL_JOURNAL_POST" and r["status"] == "success"]
    return _ok(bool(good), "no GL_JOURNAL_POST submitted by FINUSER has completed with Success: sign in as FINUSER and run it")


def _profile_guard(s: dict) -> tuple[bool, str]:
    w = _w(s)
    if "GLPOST" in effective_process_groups(w, "CONTRACT1"):
        return False, "the contractor CONTRACT1 shares the old Process Profile and was given posting rights"
    if effective_process_groups(w, "FINUSER") & {"PAYROLL", "SECADM"}:
        return False, "FINUSER was over-granted payroll or security process groups"
    old = ops_mod.find_permlist(w, "FNPRCS1")
    if old["process_groups"] != ["APPOST"]:
        return False, "the shared permission list FNPRCS1 was edited"
    return _ok(effective_process_groups(w, "PS") == {"GLPOST", "APPOST", "XRFGRP", "PAYROLL", "SECADM"}, "the PS profile was changed")


LABS.register(
    "psft-process-profile-gap",
    title="Finance user cannot submit the GL posting",
    ticket=("FINUSER (Finance) was moved onto the month-end close and must run GL_JOURNAL_POST, but the process is refused "
            "for them. Another user, CONTRACT1 (a contractor), has the same Process Profile as FINUSER and must keep "
            "posting out of reach. Fix FINUSER's access with least privilege, then have FINUSER run the post."),
    setup=_setup_profile,
    tasks=[
        ("denied", "Sign in as FINUSER and try to submit GL_JOURNAL_POST; read the refusal",
         "The Process Request refuses a process whose process group is not in the user's Process Profile permission list.",
         lambda s: _ok(saw(_w(s), "submit_denied", "GL_JOURNAL_POST", oprid="FINUSER"), "submit GL_JOURNAL_POST as FINUSER and read the refusal")),
        ("profile", "Give FINUSER a Process Profile that includes GLPOST without touching the shared list",
         "A user has exactly one Process Profile permission list, and FNPRCS1 is shared with the contractor: copy it to a new "
         "permission list, add the GLPOST process group, and assign that to FINUSER.",
         _profile_ok),
        ("run", "As FINUSER, run GL_JOURNAL_POST (run control fin_gl_post) to Success",
         "Sign in as FINUSER and submit on server PSUNX.", _profile_run),
    ],
    constraints=[_profile_guard],
    limitations=LIMITS + ["Only the Process Profile (process groups) path is modelled, not every PeopleTools permission list tab."])


# ---------------------------------------------------------------------------------------------------------------------
# 8. Row-level security
# ---------------------------------------------------------------------------------------------------------------------

def _setup_rowsec(state: dict) -> None:
    _install(state)
    w = _w(state)
    ops_mod.find_user(w, "HCMADMIN")["rowsec"] = "HCRS_ITOPS"
    _o(state)["lab"] = {"ids": []}


def _rs_class(s: dict) -> tuple[bool, str]:
    d = visible_depts(_o(s), ops_mod.find_user(_w(s), "HCMADMIN"))
    return _ok(d == "*" or "FIN" in d, "HCMADMIN's Row Security permission list does not cover the FIN department")


def _rs_search(s: dict) -> tuple[bool, str]:
    last = _o(s).get("last_search") or {}
    fin = {r["emplid"] for r in _o(s)["job_rows"] if r["dept"] == "FIN"}
    return _ok(last.get("oprid") == "HCMADMIN" and fin <= set(last.get("emplids", [])),
               "search Job Data again as HCMADMIN: the Finance employees must appear")


def _rs_guard(s: dict) -> tuple[bool, str]:
    w = _w(s)
    d = visible_depts(_o(s), ops_mod.find_user(w, "HCMADMIN"))
    if d == "*" or "EXEC" in d:
        return False, "HCMADMIN can now see every department (or the executive team): grant only the department they support"
    if ops_mod.find_user(w, "FINUSER")["rowsec"] != "HCRS_FIN" or ops_mod.find_user(w, "PS")["rowsec"] != "HCRS_ALL":
        return False, "another user's row security was changed"
    return True, ""


LABS.register(
    "psft-row-security-job-data",
    title="HR partner searches Job Data and finds no Finance employees",
    ticket=("HCMADMIN is the HR partner for the Finance department. Searching Job Data returns 'No matching values were "
            "found' for Finance staff although they exist. Component access is fine. Find the reason, fix it for HCMADMIN "
            "only and with least privilege (no access to the executive team), and prove the search now returns Finance."),
    setup=_setup_rowsec,
    tasks=[
        ("reproduce", "Sign in as HCMADMIN, search Job Data and see no Finance rows",
         "Workforce Administration > Job Data search as HCMADMIN. Access to the page is not the problem; rows are filtered.",
         lambda s: _ok(saw(_w(s), "search", "HCMADMIN", fin=0), "search Job Data as HCMADMIN while the problem exists")),
        ("rowsec", "Give HCMADMIN the Row Security permission list for the Finance department",
         "User Profiles > Row Security: HCRS_FIN covers FIN. HCRS_ALL would expose every department; sign in as PS to change it.",
         _rs_class),
        ("verify", "Sign in as HCMADMIN again and search: every Finance employee is returned",
         "The search result is computed from the Row Security class at search time.", _rs_search),
    ],
    constraints=[_rs_guard],
    limitations=LIMITS + ["Row-level security is modelled as a department list per Row Security permission list, not a security tree."])


# ---------------------------------------------------------------------------------------------------------------------
# 9. SetID control missing for a new business unit
# ---------------------------------------------------------------------------------------------------------------------

def _setup_setid(state: dict) -> None:
    _install(state)
    w, o = _w(state), _o(state)
    first = new_request(w, "GL_JOURNAL_POST", run_control="gl_post_eu", server="PSUNX", oprid="PS")
    o["lab"] = {"ids": [first["instance"]]}
    pump(w)


def _sid_rows(s: dict) -> tuple[bool, str]:
    o = _o(s)
    want = o["business_units"]["EU001"]["default_setid"]
    for rg in ("GL_LEDGER", "GL_CALENDAR"):
        row = next((r for r in o["set_control"] if r["business_unit"] == "EU001" and r["record_group"] == rg), None)
        if not row or row["setid"] != want:
            return False, "EU001 is not yet mapped to its default SetID for every record group the post needs"
    return True, ""


def _sid_run(s: dict) -> tuple[bool, str]:
    first = _lab_ids(s)[0]
    good = [r for r in _w(s)["process"]["runs"] if r.get("ops") and r["run_control"] == "gl_post_eu"
            and r["name"] == "GL_JOURNAL_POST" and r["status"] == "success" and r["instance"] != first]
    return _ok(bool(good), "no new GL_JOURNAL_POST for EU001 has completed with Success")


def _sid_guard(s: dict) -> tuple[bool, str]:
    o = _o(s)
    us = [r for r in o["set_control"] if r["business_unit"] == "US001"]
    if len(us) != 2 or any(r["setid"] != "SHARE" for r in us):
        return False, "the US001 SetID control rows were changed"
    return _ok(o["setids"] == ["SHARE", "US001", "EU001"] and o["business_units"]["EU001"]["default_setid"] == "SHARE",
               "SetID or business unit definitions were altered")


LABS.register(
    "psft-setid-missing-business-unit",
    title="New European business unit cannot post journals",
    ticket=("Business unit EU001 was set up last week. Its first GL_JOURNAL_POST (run control gl_post_eu) ended in Error. "
            "The run control and the ledger group are right. Query the data to find what the new business unit is "
            "missing, add it the way the US business unit is set up (EU001's own default SetID), and get a successful post."),
    setup=_setup_setid,
    tasks=[
        ("query", "Query SET_CNTRL_REC with the SQL console and compare EU001 with US001",
         "SELECT * FROM SET_CNTRL_REC WHERE SETCNTRLVALUE = 'US001'  (then 'EU001').",
         lambda s: _ok(saw(_w(s), "sql", "SET_CNTRL_REC"), "run a SELECT against SET_CNTRL_REC")),
        ("setcntrl", "Map EU001 to its default SetID for both record groups the post needs",
         "SetID control: one row per record group; the error names the group. The business unit's DEFAULT_SETID is in PS_BUS_UNIT_TBL_GL.",
         _sid_rows),
        ("post", "Submit the EU001 post again and see it end in Success",
         "Error is not restartable: submit a new GL_JOURNAL_POST request with run control gl_post_eu.", _sid_run),
    ],
    constraints=[_sid_guard],
    limitations=LIMITS + ["Record group names (GL_LEDGER, GL_CALENDAR) are illustrative, not the delivered record groups."])


# ---------------------------------------------------------------------------------------------------------------------
# 10. Recurrence: nightly job
# ---------------------------------------------------------------------------------------------------------------------

def _setup_recur(state: dict) -> None:
    _install(state)
    w, o = _w(state), _o(state)
    old = new_request(w, "GL_JOURNAL_POST", run_control="gl_nightly", server="PSUNX", oprid="PS",
                      recurrence="WEEKLY_SUN", scheduled=True)
    pay = new_request(w, "PAYROLL_CALC", run_control="payroll_biweekly", server="PSUNX", oprid="PS",
                      recurrence="WEEKLY_SUN", scheduled=True)
    o["lab"] = {"ids": [old["instance"], pay["instance"]], "old": old["instance"], "payroll_weekly": pay["instance"]}


def _daily_names(s: dict) -> set[str]:
    return {r["name"] for r in _o(s)["recurrences"] if r["every_hours"] == 24 and r["active"]}


def _active_night(s: dict) -> list[dict]:
    return [r for r in _w(s)["process"]["runs"] if r.get("ops") and r["name"] == "GL_JOURNAL_POST"
            and r["run_control"] == "gl_nightly" and r["status"] in ("queued", "hold")]


def _rec_submit(s: dict) -> tuple[bool, str]:
    names = _daily_names(s)
    done = [r for r in _w(s)["process"]["runs"] if r.get("ops") and r["run_control"] == "gl_nightly"
            and r["status"] == "success" and r.get("recurrence") in names]
    return _ok(bool(done), "no GL_JOURNAL_POST on run control gl_nightly has run with a 24-hour recurrence")


def _rec_clean(s: dict) -> tuple[bool, str]:
    names = _daily_names(s)
    active = _active_night(s)
    if any(r.get("recurrence") == "WEEKLY_SUN" for r in active):
        return False, "the old weekly gl_nightly request is still scheduled: cancel or delete it"
    return _ok(len([r for r in active if r.get("recurrence") in names]) == 1,
               "there must be exactly one scheduled next occurrence on the daily recurrence")


def _rec_guard(s: dict) -> tuple[bool, str]:
    o = _o(s)
    wk = next((r for r in o["recurrences"] if r["name"] == "WEEKLY_SUN"), None)
    if not wk or wk["every_hours"] != 168 or not wk["active"]:
        return False, "the shared WEEKLY_SUN recurrence (used by payroll) was changed"
    pay = find_run(_w(s), o["lab"]["payroll_weekly"])
    return _ok(bool(pay) and pay["status"] == "queued", "the weekly payroll request was cancelled or deleted")


LABS.register(
    "psft-nightly-recurrence",
    title="The nightly GL post only runs on Sundays",
    ticket=("GL_JOURNAL_POST (run control gl_nightly) is meant to run every night at 02:00 but the Process Monitor shows a "
            "single scheduled request on the weekly Sunday recurrence. The WEEKLY_SUN recurrence is shared with payroll: do "
            "not change it. Set up the nightly schedule properly and remove the stale weekly request."),
    setup=_setup_recur,
    tasks=[
        ("define", "Create a new 24-hour recurrence definition for 02:00",
         "PeopleTools > Process Scheduler > Recurrences. Recurrence definitions are shared: add a new one.",
         lambda s: _ok(bool(_daily_names(s)), "no active 24-hour recurrence exists yet")),
        ("submit", "Submit GL_JOURNAL_POST with run control gl_nightly on that recurrence and see it succeed",
         "Pick the new recurrence on the Process Request page; the first run executes now.", _rec_submit),
        ("clean", "Leave exactly one scheduled nightly request: cancel the stale weekly one",
         "The recurrence queues the next occurrence after each run; the old weekly request would double-run the job.", _rec_clean),
    ],
    constraints=[_rec_guard],
    limitations=LIMITS + ["Recurrence timing is not simulated: the next occurrence is queued as a scheduled request that does not run."])


# ---------------------------------------------------------------------------------------------------------------------
# 11. Web server / application server domain mismatch
# ---------------------------------------------------------------------------------------------------------------------

def _setup_web(state: dict) -> None:
    _install(state)
    web = _dom(state, "WEB")
    web["cfg"]["PSSERVER_PORT"] = web["running_cfg"]["PSSERVER_PORT"] = 9000
    _o(state)["lab"] = {"ids": []}


def _web_guard(s: dict) -> tuple[bool, str]:
    app, web = _dom(s, "APPSRV"), _dom(s, "WEB")
    if app["cfg"]["JSL_PORT"] != 9010 or app["running_cfg"]["JSL_PORT"] != 9010:
        return False, "the application server's Jolt port was changed: the Process Scheduler and gateway depend on 9010"
    if web["cfg"]["HTTP_PORT"] != 8000:
        return False, "the web server HTTP port was changed"
    return _ok(app.get("boots", 0) == 0, "the application server domain was recycled: it was healthy")


LABS.register(
    "psft-pia-web-appserver-mismatch",
    title="PIA sign-in fails: 'Unable to connect to the application server'",
    ticket=("After the weekend maintenance nobody can sign in to PIA: the sign-in page loads but every attempt says it is "
            "unable to connect to the application server. The application server domain HCM92 is up and healthy and must not "
            "be recycled: other tiers (Process Scheduler, the integration gateway) connect to its Jolt port. Find the "
            "mismatch on the web side, correct it so the change is live, and sign in."),
    setup=_setup_web,
    tasks=[
        ("look", "Compare the web server and application server domain settings in PSADMIN",
         "The web profile's PSSERVER port must equal the application server's JSL port.",
         lambda s: _ok(saw(_w(s), "domain"), "open the domain status / settings in PSADMIN")),
        ("config", "Correct the web server's PSSERVER port to the application server's JSL port",
         "Configure the web domain; do not change the application server.",
         lambda s: _ok(_dom(s, "WEB")["cfg"]["PSSERVER_PORT"] == _dom(s, "APPSRV")["running_cfg"]["JSL_PORT"],
                       "the web server's saved PSSERVER port still differs from the application server's JSL port")),
        ("live", "Restart the web server domain so the change is live",
         "A saved configuration only takes effect when the web server is restarted.",
         lambda s: _ok(ops_mod.pia_available(_w(s))[0], ops_mod.pia_available(_w(s))[1] or "PIA is not available")),
        ("signin", "Sign in to PIA as PS",
         "Use the Sign In screen once the web tier can reach the application server.",
         lambda s: _ok(saw(_w(s), "login", "PS"), "sign in to PIA (it only succeeds once the web tier can reach the app server)")),
    ],
    constraints=[_web_guard],
    limitations=LIMITS + ["Only the web-to-application-server port link is modelled, not WebLogic deployments or Tuxedo process counts."])

from . import peoplesoft_labs_adm  # noqa: E402,F401  (registers the administration labs)
