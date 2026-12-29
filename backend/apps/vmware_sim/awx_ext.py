"""Controller features beyond projects, inventories, credentials and job templates, for graded AWX labs.

    workflows            workflow job templates: nodes linked on success / failure / always, launched through the real job path
    notifications        notification templates (Slack, Email, Webhook) attached to job templates per event, delivered into a log
    schedules            RRULE schedules and a lab clock: advancing the clock fires every schedule that came due
    RBAC                 users, teams and role assignments on templates / inventories / projects / credentials, with an access check
    inventory sources    "sourced from a project" inventory files (INI or YAML) that create hosts and groups when synced

All of it works on the engine state dict, like `awx_ops`. Delivery targets are fixtures: nothing leaves the server.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from dateutil.rrule import rrulestr

from . import awx_galaxy, awx_ops
from .awx_ops import _activity, _err, _event, _int, _next_id, finished, inventory_by, now_iso, project_by, template_by

LIMITS = [
    "Workflows run each node's job template through the same launch path as a manual launch; there are no approval or inventory-sync "
    "nodes, and convergence/any-all joins are not modelled (a node runs once, when first reached).",
    "Notification delivery is a fixture: Slack, email and webhook targets are checked for required fields and for known lab endpoints, "
    "and each attempt is written to the notification log. Nothing is sent to a real service.",
    "Schedules use RFC 5545 rules evaluated against a lab clock that only moves when you advance it; time zones other than UTC are not modelled.",
    "RBAC is the role model that matters for day-to-day access (admin, execute, use, update, read, member) with organisation and "
    "team inheritance; the access report is a training view, not an AWX page.",
]

LAB_CLOCK = "2026-10-26T09:00:00Z"
ROLE_RANK = {"read": 1, "use": 2, "update": 2, "adhoc": 2, "execute": 3, "admin": 4}
RESOURCE_ROLES = {"job_template": ("admin", "execute", "read"), "workflow": ("admin", "execute", "read"),
                  "inventory": ("admin", "use", "update", "adhoc", "read"), "project": ("admin", "use", "update", "read"),
                  "credential": ("admin", "use", "read"), "organization": ("admin", "member", "execute", "read")}
KNOWN_HOOKS = ("https://hooks.fixitlab.local/",)
KNOWN_SMTP = ("smtp.fixitlab.local",)
NOTIFY_EVENTS = ("started", "success", "error")


def _parse_ts(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def clock(state: dict) -> datetime:
    return _parse_ts(state.get("clock") or LAB_CLOCK)


def _fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ───────────────────────────── workflows ─────────────────────────────

def _wf_by(state: dict, wid: Any) -> dict | None:
    return next((w for w in state.get("workflows") or [] if str(w.get("id")) == str(wid)), None)


def _wf_validate(state: dict, nodes: list) -> tuple[list[dict] | None, str]:
    if not isinstance(nodes, list) or not nodes:
        return None, "A workflow needs at least one node."
    if len(nodes) > 20:
        return None, "A workflow in this lab is limited to 20 nodes."
    clean: list[dict] = []
    ids: set[str] = set()
    for n in nodes:
        nid = str((n or {}).get("id") or "").strip()
        if not re.match(r"^[A-Za-z0-9_-]{1,20}$", nid) or nid in ids:
            return None, f"Node id '{nid}' is missing, duplicated or invalid."
        if template_by(state, (n or {}).get("template_id")) is None:
            return None, f"Node {nid}: job template not found."
        ids.add(nid)
        clean.append({"id": nid, "template_id": template_by(state, n["template_id"])["id"],
                      "success": [str(x) for x in n.get("success") or []], "failure": [str(x) for x in n.get("failure") or []],
                      "always": [str(x) for x in n.get("always") or []]})
    for n in clean:
        for kind in ("success", "failure", "always"):
            for t in n[kind]:
                if t not in ids:
                    return None, f"Node {n['id']}: {kind} link points at unknown node {t}."
                if t == n["id"]:
                    return None, f"Node {n['id']} cannot link to itself."
    graph = {n["id"]: set(n["success"] + n["failure"] + n["always"]) for n in clean}

    def cyc(node: str, stack: tuple) -> bool:
        return node in stack or any(cyc(c, stack + (node,)) for c in graph[node])
    if any(cyc(i, ()) for i in graph):
        return None, "The workflow contains a cycle; AWX does not allow loops."
    targets = {t for n in clean for k in ("success", "failure", "always") for t in n[k]}
    if all(n["id"] in targets for n in clean):
        return None, "The workflow has no starting node."
    return clean, ""


def _action_workflow_save(state: dict, p: dict) -> dict:
    wf = _wf_by(state, p.get("workflow_id")) if p.get("workflow_id") else None
    name = str(p.get("name") or (wf or {}).get("name") or "").strip()
    if not name:
        return _err("Name is required", name="required")
    if any(w is not wf and w.get("name") == name for w in state.get("workflows") or []):
        return _err("Workflow job template with this Name already exists.", name="duplicate")
    nodes = p.get("nodes", (wf or {}).get("nodes"))
    clean, err = _wf_validate(state, nodes)
    if clean is None:
        return _err(err, nodes=err)
    if wf is None:
        wf = {"id": _next_id(state.get("workflows") or []) + 500, "name": name, "nodes": clean}
        state.setdefault("workflows", []).append(wf)
    else:
        wf["name"], wf["nodes"] = name, clean
    _activity(state, "Saved workflow job template", name)
    return {"ok": True, "message": f"Workflow {name} saved", "workflow_id": wf["id"]}


def _job_by(state: dict, jid: Any) -> dict | None:
    return next((j for j in state.get("jobs") or [] if str(j.get("id")) == str(jid)), None)


def _action_workflow_launch(state: dict, p: dict) -> dict:
    wf = _wf_by(state, p.get("workflow_id"))
    if wf is None:
        return _err("Workflow job template not found")
    nodes = {n["id"]: n for n in wf["nodes"]}
    targets = {t for n in wf["nodes"] for k in ("success", "failure", "always") for t in n[k]}
    queue = [n["id"] for n in wf["nodes"] if n["id"] not in targets]
    wfid = max([int(x.get("id", 0)) for x in state.get("workflow_jobs") or []] + [900]) + 1
    run: dict = {"id": wfid, "workflow_id": wf["id"], "name": wf["name"], "started": _fmt(clock(state)), "status": "running", "nodes": []}
    seen: set[str] = set()
    unhandled = False
    while queue:
        nid = queue.pop(0)
        if nid in seen:
            continue
        seen.add(nid)
        node = nodes[nid]
        jt = template_by(state, node["template_id"])
        res = awx_ops.launch(state, {"template_id": node["template_id"]})
        if not res.get("ok"):
            entry = {"node": nid, "template": jt["name"] if jt else "?", "job_id": None, "status": "error", "detail": res.get("error")}
            failed = True
        else:
            awx_ops.settle(state)
            job = _job_by(state, res["job_id"])
            job["launched_by"] = {"type": "workflow", "name": wf["name"], "id": wfid}
            job["workflow_job_id"] = wfid
            failed = job.get("finish_status") != "successful"
            entry = {"node": nid, "template": jt["name"] if jt else "?", "job_id": res["job_id"], "status": "failed" if failed else "successful",
                     "detail": job.get("failure_reason") or ""}
        run["nodes"].append(entry)
        if failed and not node["failure"] and not node["always"]:
            unhandled = True
        queue += node["always"] + (node["failure"] if failed else node["success"])
    run["not_run"] = [n["id"] for n in wf["nodes"] if n["id"] not in seen]
    run["status"] = "failed" if unhandled else "successful"
    state.setdefault("workflow_jobs", []).insert(0, run)
    _event(state, f"Workflow {wf['name']} {run['status']} (#{wfid})", "success" if run["status"] == "successful" else "error")
    _activity(state, f"Launched workflow {wf['name']}", f"Workflow job #{wfid}")
    return {"ok": True, "message": f"Workflow {wf['name']} {run['status']} (#{wfid})", "workflow_job_id": wfid, "status": run["status"]}


# ───────────────────────────── notifications ─────────────────────────────

def _notif_by(state: dict, nid: Any) -> dict | None:
    return next((n for n in state.get("notification_templates") or [] if str(n.get("id")) == str(nid)), None)


def notif_problem(n: dict) -> str:
    """Why delivering through this notification template would fail (empty when it would work)."""
    c = n.get("config") or {}
    kind = n.get("type")
    if kind == "slack":
        if not str(c.get("token") or "").strip():
            return "invalid_auth: the Slack bot token is missing"
        chans = [x for x in c.get("channels") or [] if str(x).strip()]
        if not chans:
            return "no channels configured"
        bad = [x for x in chans if not str(x).startswith("#")]
        if bad:
            return f"channel_not_found: {bad[0]} (channel names start with #)"
        return ""
    if kind == "email":
        if str(c.get("host") or "") not in KNOWN_SMTP:
            return f"SMTP connection to '{c.get('host') or ''}' failed: Name or service not known (use smtp.fixitlab.local)"
        if not str(c.get("sender") or "").strip() or "@" not in str(c.get("sender")):
            return "the sender address is missing or not an email address"
        rec = [x for x in c.get("recipients") or [] if str(x).strip()]
        if not rec or any("@" not in str(x) for x in rec):
            return "recipients must be email addresses"
        return ""
    if kind == "webhook":
        url = str(c.get("url") or "")
        if not url.startswith(KNOWN_HOOKS):
            return f"POST {url or '(no url)'} failed: the lab only accepts https://hooks.fixitlab.local/..."
        if str(c.get("http_method") or "POST").upper() not in ("POST", "PUT"):
            return "http_method must be POST or PUT"
        return ""
    return f"unknown notification type {kind}"


def _action_notification_save(state: dict, p: dict) -> dict:
    n = _notif_by(state, p.get("notification_id")) if p.get("notification_id") else None
    name = str(p.get("name") or (n or {}).get("name") or "").strip()
    kind = str(p.get("type") or (n or {}).get("type") or "").strip().lower()
    if not name:
        return _err("Name is required", name="required")
    if kind not in ("slack", "email", "webhook"):
        return _err("Type must be slack, email or webhook", type="invalid")
    if any(x is not n and x.get("name") == name for x in state.get("notification_templates") or []):
        return _err("Notification template with this Name already exists.", name="duplicate")
    cfg = dict((n or {}).get("config") or {}) if (n or {}).get("type") == kind else {}
    for key, val in (p.get("config") or {}).items():
        cfg[str(key)] = val
    for key in ("channels", "recipients"):
        if isinstance(cfg.get(key), str):
            cfg[key] = [x.strip() for x in cfg[key].replace("\n", ",").split(",") if x.strip()]
    if n is None:
        n = {"id": _next_id(state.get("notification_templates") or []), "name": name, "type": kind, "config": cfg}
        state.setdefault("notification_templates", []).append(n)
    else:
        n.update(name=name, type=kind, config=cfg)
    _activity(state, "Saved notification template", name)
    return {"ok": True, "message": f"Notification template {name} saved", "notification_id": n["id"]}


def _action_notification_delete(state: dict, p: dict) -> dict:
    n = _notif_by(state, p.get("notification_id"))
    if n is None:
        return _err("Notification template not found")
    state["notification_templates"] = [x for x in state["notification_templates"] if x is not n]
    for jt in state.get("job_templates") or []:
        for ev in NOTIFY_EVENTS:
            jt.get("notifications", {}).get(ev) and jt["notifications"].__setitem__(ev, [i for i in jt["notifications"][ev] if i != n["id"]])
    return {"ok": True, "message": f"Notification template {n['name']} deleted"}


def _deliver(state: dict, n: dict, event: str, job: dict | None, subject: str, body: str) -> dict:
    problem = notif_problem(n)
    rec = {"id": len(state.get("notifications_sent") or []) + 1, "time": _fmt(clock(state)), "notification_id": n["id"], "name": n["name"],
           "type": n["type"], "event": event, "job_id": (job or {}).get("id"), "subject": subject, "body": body,
           "status": "failed" if problem else "successful", "error": problem}
    state.setdefault("notifications_sent", []).insert(0, rec)
    return rec


def _action_notification_test(state: dict, p: dict) -> dict:
    n = _notif_by(state, p.get("notification_id"))
    if n is None:
        return _err("Notification template not found")
    rec = _deliver(state, n, "test", None, "AWX test notification", "This is a test notification from AWX.")
    if rec["status"] == "failed":
        return _err(f"Test notification failed: {rec['error']}")
    return {"ok": True, "message": f"Test notification sent through {n['name']}"}


def _action_template_notifications(state: dict, p: dict) -> dict:
    jt = template_by(state, p.get("template_id"))
    if jt is None:
        return _err("Job template not found")
    cur = jt.setdefault("notifications", {"started": [], "success": [], "error": []})
    for ev in NOTIFY_EVENTS:
        if ev in p:
            ids = []
            for i in p[ev] or []:
                n = _notif_by(state, i)
                if n is None:
                    return _err(f"Notification template {i} not found")
                ids.append(n["id"])
            cur[ev] = ids
    _activity(state, "Updated notifications", jt["name"])
    return {"ok": True, "message": f"Notifications for {jt['name']} saved"}


def dispatch(state: dict, jt: dict, job: dict) -> None:
    """Called when a job is created: its outcome is already decided, so started + success/error notifications go out now."""
    cfg = jt.get("notifications") or {}
    failed = job.get("finish_status") != "successful"
    for event in ("started", "error" if failed else "success"):
        for nid in cfg.get(event) or []:
            n = _notif_by(state, nid)
            if n is None:
                continue
            word = {"started": "started", "error": "failed", "success": "succeeded"}[event]
            subject = f"{'Failed' if failed and event == 'error' else 'Successful' if event == 'success' else 'Started'}: Job #{job['id']} '{jt['name']}'"
            body = f"Job {job['id']} ({jt['name']}) {word} on inventory {job.get('inventory')} — https://awx.fixitlab.local/#/jobs/playbook/{job['id']}"
            _deliver(state, n, event, job, subject, body)


# ───────────────────────────── schedules and the lab clock ─────────────────────────────

def _sched_by(state: dict, sid: Any) -> dict | None:
    return next((s for s in state.get("schedules") or [] if str(s.get("id")) == str(sid) and s.get("graded")), None)


def parse_rrule(text: str):
    t = str(text or "").strip()
    if not re.search(r"DTSTART(;TZID=UTC)?:\d{8}T\d{6}Z?", t):
        raise ValueError("Valid DTSTART required in rrule. Value should match: DTSTART:YYYYMMDDTHHMMSSZ")
    if "RRULE:" not in t:
        raise ValueError("A valid RRULE is required, e.g. DTSTART:20261026T020000Z RRULE:FREQ=DAILY;INTERVAL=1")
    if re.search(r"FREQ=SECONDLY", t):
        raise ValueError("SECONDLY is not allowed in rrules.")
    t = t.replace(";TZID=UTC", "")
    try:
        r = rrulestr(t.replace("DTSTART:", "DTSTART:").replace(" RRULE", "\nRRULE"), forceset=False)
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError(f"Invalid rrule: {exc}")
    return r


def rule_info(text: str) -> dict:
    """freq / interval / byhour / byminute / byweekday / dtstart of an rrule, for graders and the console."""
    r = parse_rrule(text)
    names = {0: "YEARLY", 1: "MONTHLY", 2: "WEEKLY", 3: "DAILY", 4: "HOURLY", 5: "MINUTELY", 6: "SECONDLY"}
    return {"freq": names.get(r._freq, "?"), "interval": r._interval, "byhour": list(r._byhour or []), "byminute": list(r._byminute or []),
            "byweekday": list(r._byweekday or []), "dtstart": _fmt(r._dtstart.replace(tzinfo=timezone.utc)), "count": r._count}


def next_runs(state: dict, sched: dict, count: int = 3) -> list[str]:
    try:
        r = parse_rrule(sched["rrule"])
    except ValueError:
        return []
    now = clock(state)
    out = []
    for dt in r.xafter(now.replace(tzinfo=timezone.utc), count):
        out.append(_fmt(dt.replace(tzinfo=timezone.utc)))
    return out


def _action_schedule_save(state: dict, p: dict) -> dict:
    sc = _sched_by(state, p.get("schedule_id")) if p.get("schedule_id") else None
    name = str(p.get("name") or (sc or {}).get("name") or "").strip()
    jt = template_by(state, p.get("template_id", (sc or {}).get("template_id")))
    if not name:
        return _err("Name is required", name="required")
    if jt is None:
        return _err("Schedules need a job template.", template="required")
    rule = str(p.get("rrule", (sc or {}).get("rrule") or ""))
    try:
        parse_rrule(rule)
    except ValueError as exc:
        return _err(str(exc), rrule=str(exc))
    extra = p.get("extra_data", (sc or {}).get("extra_data") or "")
    try:
        awx_ops.parse_vars_text(extra)
    except ValueError as exc:
        return _err(str(exc), extra_data=str(exc))
    if any(s is not sc and s.get("name") == name and s.get("graded") for s in state.get("schedules") or []):
        return _err("Schedule with this Name already exists.", name="duplicate")
    if sc is None:
        sc = {"id": _next_id([s for s in state.get("schedules") or [] if str(s.get("id")).isdigit()]), "graded": True, "enabled": True}
        state.setdefault("schedules", []).append(sc)
    sc.update(name=name, template_id=jt["id"], rrule=rule, extra_data=str(extra or ""))
    if "enabled" in p:
        sc["enabled"] = bool(p["enabled"])
    _activity(state, "Saved schedule", name)
    return {"ok": True, "message": f"Schedule {name} saved", "schedule_id": sc["id"]}


def _action_schedule_toggle(state: dict, p: dict) -> dict:
    sc = _sched_by(state, p.get("schedule_id"))
    if sc is None:
        return _err("Schedule not found")
    sc["enabled"] = not sc.get("enabled", True)
    return {"ok": True, "message": f"Schedule {sc['name']} {'enabled' if sc['enabled'] else 'disabled'}"}


def _action_schedule_delete(state: dict, p: dict) -> dict:
    sc = _sched_by(state, p.get("schedule_id"))
    if sc is None:
        return _err("Schedule not found")
    state["schedules"] = [s for s in state["schedules"] if s is not sc]
    return {"ok": True, "message": f"Schedule {sc['name']} deleted"}


def _action_clock_advance(state: dict, p: dict) -> dict:
    hours = _int(p.get("hours"), 0) + 24 * _int(p.get("days"), 0)
    if not 1 <= hours <= 24 * 14:
        return _err("Advance the lab clock by 1 hour to 14 days.")
    start = clock(state)
    end = start + timedelta(hours=hours)
    fires: list[tuple[datetime, dict]] = []
    for sc in state.get("schedules") or []:
        if not sc.get("graded") or not sc.get("enabled", True):
            continue
        try:
            r = parse_rrule(sc["rrule"])
        except ValueError:
            continue
        for dt in r.between(start, end, inc=False):
            fires.append((dt.replace(tzinfo=timezone.utc), sc))
    fires.sort(key=lambda x: x[0])
    launched, refused = 0, []
    for when, sc in fires[:60]:
        state["clock"] = _fmt(when)
        extra = awx_ops.parse_vars_text(sc.get("extra_data")) if sc.get("extra_data") else {}
        res = awx_ops.launch(state, {"template_id": sc["template_id"], "extra_vars": json.dumps(extra) if extra else None})
        if not res.get("ok"):
            refused.append(f"{sc['name']}: {res.get('error')}")
            continue
        awx_ops.settle(state)
        job = _job_by(state, res["job_id"])
        job["launched_by"] = {"type": "schedule", "name": sc["name"], "id": sc["id"]}
        job["schedule_id"] = sc["id"]
        job["started"] = _fmt(when)
        sc["last_run"] = _fmt(when)
        launched += 1
    state["clock"] = _fmt(end)
    msg = f"Lab clock is now {state['clock']}: {launched} scheduled job(s) ran"
    if refused:
        msg += f"; {len(refused)} refused ({refused[0]})"
    _event(state, msg, "info")
    return {"ok": True, "message": msg, "launched": launched, "refused": refused}


# ───────────────────────────── RBAC ─────────────────────────────

def _rbac(state: dict) -> dict:
    return state.setdefault("rbac", {"users": [], "teams": [], "assignments": []})


def _resource(state: dict, rtype: str, rid: Any) -> dict | None:
    if rtype == "job_template":
        return template_by(state, rid)
    if rtype == "workflow":
        return _wf_by(state, rid)
    if rtype == "inventory":
        return inventory_by(state, rid)
    if rtype == "project":
        return project_by(state, rid)
    if rtype == "credential":
        return awx_ops.credential_by(state, rid)
    if rtype == "organization":
        return {"id": 1, "name": "Default"} if str(rid) in ("1", "Default") else None
    return None


def user_teams(state: dict, username: str) -> list[str]:
    return [t["name"] for t in _rbac(state)["teams"] if username in (t.get("members") or [])]


def role_of(state: dict, username: str, rtype: str, rid: Any) -> str | None:
    """The highest role `username` holds on the resource, directly, through a team, or through organisation admin / superuser."""
    rb = _rbac(state)
    user = next((u for u in rb["users"] if u["username"] == username), None)
    if user is None:
        return None
    if user.get("is_superuser"):
        return "admin"
    names = {("user", username)} | {("team", t) for t in user_teams(state, username)}
    best = 0
    out = None
    for a in rb["assignments"]:
        if (a["principal"]["type"], a["principal"]["name"]) not in names:
            continue
        res = a["resource"]
        direct = res["type"] == rtype and str(res["id"]) == str(rid)
        org = res["type"] == "organization" and a["role"] in ("admin", "execute", "read") and rtype in ("job_template", "workflow", "inventory", "project", "credential")
        if direct or org:
            rank = ROLE_RANK.get(a["role"], 0)
            if org and a["role"] == "execute" and rtype not in ("job_template", "workflow"):
                continue
            if rank > best:
                best, out = rank, a["role"]
    return out


def can(state: dict, username: str, action: str, rtype: str, rid: Any) -> bool:
    role = role_of(state, username, rtype, rid)
    if role is None:
        return False
    need = {"read": 1, "launch": 3, "edit": 4, "delete": 4, "use": 2}.get(action, 4)
    if action == "use":
        return role in ("use", "admin", "execute") and ROLE_RANK[role] >= 2 or role == "admin"
    return ROLE_RANK.get(role, 0) >= need


def _action_role_grant(state: dict, p: dict) -> dict:
    rb = _rbac(state)
    ptype, pname = str(p.get("principal_type") or ""), str(p.get("principal") or "")
    rtype, rid, role = str(p.get("resource_type") or ""), p.get("resource_id"), str(p.get("role") or "")
    if ptype == "user" and not any(u["username"] == pname for u in rb["users"]):
        return _err(f"User {pname} not found")
    if ptype == "team" and not any(t["name"] == pname for t in rb["teams"]):
        return _err(f"Team {pname} not found")
    if ptype not in ("user", "team"):
        return _err("principal_type must be user or team")
    if rtype not in RESOURCE_ROLES:
        return _err("Unknown resource type")
    if role not in RESOURCE_ROLES[rtype]:
        return _err(f"{role} is not a role on a {rtype.replace('_', ' ')} (choose from {', '.join(RESOURCE_ROLES[rtype])})")
    res = _resource(state, rtype, rid)
    if res is None:
        return _err("Resource not found")
    if any(a["principal"] == {"type": ptype, "name": pname} and a["resource"] == {"type": rtype, "id": res["id"]} and a["role"] == role for a in rb["assignments"]):
        return {"ok": True, "message": "Already granted"}
    rb["assignments"].append({"id": _next_id(rb["assignments"]), "principal": {"type": ptype, "name": pname},
                              "resource": {"type": rtype, "id": res["id"]}, "role": role})
    _activity(state, f"Granted {role}", f"{pname} on {res.get('name', res['id'])}")
    return {"ok": True, "message": f"{pname} is now {role} on {res.get('name', res['id'])}"}


def _action_role_revoke(state: dict, p: dict) -> dict:
    rb = _rbac(state)
    a = next((x for x in rb["assignments"] if str(x["id"]) == str(p.get("assignment_id"))), None)
    if a is None:
        return _err("Role assignment not found")
    rb["assignments"] = [x for x in rb["assignments"] if x is not a]
    return {"ok": True, "message": "Role revoked"}


def _action_team_member(state: dict, p: dict) -> dict:
    rb = _rbac(state)
    team = next((t for t in rb["teams"] if t["name"] == p.get("team")), None)
    user = next((u for u in rb["users"] if u["username"] == p.get("username")), None)
    if team is None or user is None:
        return _err("Team or user not found")
    members = team.setdefault("members", [])
    if p.get("remove"):
        team["members"] = [m for m in members if m != user["username"]]
        return {"ok": True, "message": f"{user['username']} removed from {team['name']}"}
    if user["username"] not in members:
        members.append(user["username"])
    return {"ok": True, "message": f"{user['username']} added to {team['name']}"}


def _action_user_save(state: dict, p: dict) -> dict:
    rb = _rbac(state)
    name = str(p.get("username") or "").strip()
    u = next((x for x in rb["users"] if x["username"] == name), None)
    if not name:
        return _err("Username is required")
    if u is None:
        u = {"username": name, "name": str(p.get("name") or name), "is_superuser": False}
        rb["users"].append(u)
    if "is_superuser" in p:
        u["is_superuser"] = bool(p["is_superuser"])
    return {"ok": True, "message": f"User {name} saved"}


def _action_launch_as(state: dict, p: dict) -> dict:
    user = str(p.get("as_user") or "")
    jt = template_by(state, p.get("template_id"))
    if jt is None:
        return _err("Job template not found")
    if not any(u["username"] == user for u in _rbac(state)["users"]):
        return _err(f"User {user} not found")
    if not can(state, user, "launch", "job_template", jt["id"]):
        return _err("You do not have permission to perform this action.", detail="403")
    res = awx_ops.launch(state, {k: v for k, v in p.items() if k not in ("as_user",)})
    if res.get("ok"):
        job = _job_by(state, res["job_id"])
        if job:
            job["launched_by"] = {"type": "user", "name": user}
    return res


def access_report(state: dict) -> list[dict]:
    rows = []
    for u in _rbac(state)["users"]:
        for jt in state.get("job_templates") or []:
            rows.append({"user": u["username"], "template": jt["name"], "role": role_of(state, u["username"], "job_template", jt["id"]) or "-",
                         "launch": can(state, u["username"], "launch", "job_template", jt["id"]),
                         "edit": can(state, u["username"], "edit", "job_template", jt["id"])})
    return rows


# ───────────────────────────── inventory sources ─────────────────────────────

def _inv_source(inv: dict, sid: Any) -> dict | None:
    return next((s for s in inv.get("source_list") or [] if str(s.get("id")) == str(sid)), None)


def _action_source_save(state: dict, p: dict) -> dict:
    inv = inventory_by(state, p.get("inventory_id") or p.get("inventory"))
    if inv is None:
        return _err("Inventory not found")
    src = _inv_source(inv, p.get("source_id")) if p.get("source_id") else None
    name = str(p.get("name") or (src or {}).get("name") or "").strip()
    if not name:
        return _err("Name is required", name="required")
    proj = project_by(state, p.get("project_id", (src or {}).get("project_id")))
    if proj is None:
        return _err("A source from a project needs a project.", project="required")
    path = str(p.get("source_path", (src or {}).get("source_path") or "")).strip()
    if not path:
        return _err("Inventory file is required.", source_path="required")
    if src is None:
        src = {"id": _next_id(inv.get("source_list") or []), "status": "never updated", "overwrite": False, "overwrite_vars": False,
               "update_on_launch": False}
        inv.setdefault("source_list", []).append(src)
    src.update(name=name, project_id=proj["id"], source_path=path)
    for k in ("overwrite", "overwrite_vars", "update_on_launch"):
        if k in p:
            src[k] = bool(p[k])
    inv["sources"] = len(inv["source_list"])
    _activity(state, "Saved inventory source", f"{inv['name']}/{name}")
    return {"ok": True, "message": f"Inventory source {name} saved", "source_id": src["id"]}


def sync_source(state: dict, inv: dict, src: dict) -> dict:
    proj = project_by(state, src.get("project_id"))
    fail = None
    if proj is None or proj.get("status") != "successful":
        fail = "the project has not been synced successfully; sync it first (ERROR! the SCM revision is unavailable)"
    else:
        text = (proj.get("files") or {}).get(src["source_path"])
        if text is None:
            fail = f"ERROR! Specified inventory could not be found: {src['source_path']} is not in project {proj['name']} at {proj.get('revision')}"
    parsed = None
    if fail is None:
        parsed = awx_galaxy.parse_inventory_file(text)
        if parsed["errors"]:
            fail = "ERROR! Unable to parse the inventory file: " + parsed["errors"][0]
        elif not parsed["hosts"]:
            fail = "the inventory file defines no hosts (Inventory import failed: no hosts found)"
    src["last_sync"] = _fmt(clock(state))
    if fail:
        src["status"] = "failed"
        src["last_error"] = fail
        return {"ok": False, "error": f"Inventory update failed: {fail}"}
    hosts = state.setdefault("hosts", [])
    tag = f"Sourced from Project ({src['name']})"
    seen = set()
    for name, spec in parsed["hosts"].items():
        seen.add(name)
        h = next((x for x in hosts if x.get("inventory") == inv["name"] and x["name"] == name), None)
        if h is None:
            h = {"id": f"h{len(hosts) + 1}-{int(time.time() * 1000) % 100000}",
                 "name": name, "inventory": inv["name"], "enabled": True, "status": "ok", "ip": "", "groups": [], "vars": {}}
            hosts.append(h)
        h["source"] = tag
        h["inventory_source"] = src["id"]
        h["vars"] = {**({} if src.get("overwrite_vars") else (h.get("vars") or {})), **spec["vars"]}
        h["groups"] = sorted(set(spec["groups"]) | (set() if src.get("overwrite") else set(h.get("groups") or [])))
    groups = inv.setdefault("groups", {})
    for g, spec in parsed["groups"].items():
        cur = groups.setdefault(g, {"vars": {}, "children": []})
        cur["vars"] = {**({} if src.get("overwrite_vars") else cur["vars"]), **spec["vars"]}
        cur["children"] = sorted(set(cur["children"]) | set(spec["children"]))
    if src.get("overwrite"):
        state["hosts"] = [h for h in hosts if not (h.get("inventory") == inv["name"] and h.get("inventory_source") == src["id"] and h["name"] not in seen)]
    awx_ops._recount(state)
    src["status"] = "successful"
    src["last_error"] = ""
    _event(state, f"Inventory source {src['name']} synced: {len(seen)} host(s)", "success")
    return {"ok": True, "message": f"Inventory source {src['name']} synced: {len(seen)} host(s)", "hosts": sorted(seen)}


def _action_source_sync(state: dict, p: dict) -> dict:
    inv = inventory_by(state, p.get("inventory_id") or p.get("inventory"))
    if inv is None:
        return _err("Inventory not found")
    src = _inv_source(inv, p.get("source_id"))
    if src is None:
        return _err("Inventory source not found")
    res = sync_source(state, inv, src)
    _activity(state, "Synced inventory source", f"{inv['name']}/{src['name']}")
    return res


def sync_sources_on_launch(state: dict, inv: dict) -> str:
    for src in inv.get("source_list") or []:
        if src.get("update_on_launch"):
            res = sync_source(state, inv, src)
            if not res["ok"]:
                return res["error"]
    return ""


# ───────────────────────────── decoration for the console ─────────────────────────────

def decorate(state: dict) -> None:
    """Fields the console shows that are derived (next runs, template names, access report)."""
    for sc in state.get("schedules") or []:
        if sc.get("graded"):
            jt = template_by(state, sc.get("template_id")) or {}
            sc["template"] = jt.get("name", "?")
            sc["next_runs"] = next_runs(state, sc)
            sc["next_run"] = sc["next_runs"][0] if sc["next_runs"] else None
            try:
                parse_rrule(sc["rrule"])
                sc["rrule_ok"] = True
            except ValueError as exc:
                sc["rrule_ok"] = False
                sc["rrule_error"] = str(exc)
    for n in state.get("notification_templates") or []:
        problem = notif_problem(n)
        n["problem"] = problem
        cfg = dict(n.get("config") or {})
        if cfg.get("token"):
            cfg["token"] = "$encrypted$"
        n["config_public"] = cfg
        n.pop("config", None)
    if state.get("rbac"):
        state["access_report"] = access_report(state)


def apply(state: dict, action: str, p: dict) -> dict | None:
    table = {
        "workflow_save": _action_workflow_save, "workflow_launch": _action_workflow_launch,
        "notification_save": _action_notification_save, "notification_delete": _action_notification_delete,
        "notification_test": _action_notification_test, "template_notifications": _action_template_notifications,
        "schedule_save": _action_schedule_save, "schedule_toggle": _action_schedule_toggle, "schedule_delete": _action_schedule_delete,
        "clock_advance": _action_clock_advance,
        "role_grant": _action_role_grant, "role_revoke": _action_role_revoke, "team_member": _action_team_member,
        "user_save": _action_user_save, "launch_as": _action_launch_as,
        "source_save": _action_source_save, "source_sync": _action_source_sync,
    }
    if action in table:
        res = table[action](state, p)
        return res
    if action == "cli_write_file":
        from . import awx_cli
        return awx_cli.write_working_file(state, p)
    if action == "cli":
        from . import awx_cli
        return awx_cli.run_command(state, str(p.get("command") or ""))
    if action == "create_schedule":
        # The short form (a name and a template): a daily schedule that the lab clock really fires.
        jt = next((t for t in state.get("job_templates") or [] if str(p.get("template")) in (t.get("name"), str(t.get("id")))), None)
        start = clock(state).strftime("%Y%m%dT020000Z")
        return _action_schedule_save(state, {"name": p.get("name"), "template_id": (jt or {}).get("id"),
                                             "rrule": f"DTSTART:{start} RRULE:FREQ=DAILY;INTERVAL=1"})
    if action == "toggle_schedule":
        return _action_schedule_toggle(state, p)
    if action == "delete_schedule":
        return _action_schedule_delete(state, p)
    if action == "launch_workflow":
        return _action_workflow_launch(state, {"workflow_id": p.get("workflow_id") or p.get("id")})
    return None


def finished_jobs_by(state: dict, kind: str, ident: Any = None) -> list[dict]:
    return [j for j in state.get("jobs") or [] if j.get("graded_job") and finished(j) and (j.get("launched_by") or {}).get("type") == kind
            and (ident is None or str((j.get("launched_by") or {}).get("id")) == str(ident))]
