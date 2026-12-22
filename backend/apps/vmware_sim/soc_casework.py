"""Analyst casework for the SOC / SIEM engine: dispositions, evidence, containment with consequences, cases.

What a real Tier-1/Tier-2 analyst does, as server-side state the graders read:

* every log search is recorded, and only log lines the analyst actually retrieved can be cited as evidence;
* an alert gets a disposition (true positive / false positive / benign true positive) plus an attack type and the
  cited evidence — the engine never decides whether the judgement is RIGHT, the lab grader does;
* escalation carries an analyst-chosen severity and an owning team;
* containment (isolate host, block IP, block domain, disable account, reset credentials, purge email) changes the
  environment, and business services that depend on the thing you contained go DOWN. Those outages are recorded in
  `state["outages"]` and cannot be undone by releasing the host afterwards (the interruption already happened);
* an ordered analyst journal (`state["journal"]`) lets a grader ask "did you scope the incident BEFORE you contained";
* cases carry notes (with cited evidence), a scope and closure criteria.

Everything here is a training model: there is no real EDR, firewall or mail gateway behind it (see each lab's
`limitations`). In graded labs the legacy one-click shortcuts are refused (see `GRADED_REFUSAL`).
"""

from __future__ import annotations

import ipaddress
import re
import time

from . import graded_labs

TEAMS = [
    {"id": "soc-tier1", "name": "SOC Tier 1 (triage)"},
    {"id": "ir-tier2", "name": "Incident Response (Tier 2)"},
    {"id": "it-helpdesk", "name": "IT Helpdesk"},
    {"id": "network-ops", "name": "Network Operations"},
    {"id": "identity-team", "name": "Identity and Access team"},
    {"id": "app-owners", "name": "Application owners"},
]
SEVERITIES = ("low", "medium", "high", "critical")
DISPOSITIONS = ("true_positive", "false_positive", "benign_true_positive")
ATTACK_TYPES = ("none", "reconnaissance", "brute_force", "password_spray", "phishing", "malware_c2",
                "lateral_movement", "ransomware", "credential_theft", "data_exfiltration", "web_attack", "insider_threat",
                "dns_tunneling", "cloud_abuse")
RESOLUTIONS = ("contained", "false_positive", "benign", "duplicate")
# The house severity policy shown to the analyst (the grader applies the same rule to the planted facts).
SEVERITY_MATRIX = [
    {"severity": "critical", "when": "Confirmed attacker activity (C2, exfiltration, ransomware) on a host that holds restricted data "
                                     "or backs a business-critical service, or any confirmed domain-admin compromise."},
    {"severity": "high", "when": "Confirmed attacker activity on an ordinary host or a confirmed credential compromise with no spread yet."},
    {"severity": "medium", "when": "Suspicious activity that is not yet confirmed, or confirmed hostile activity that was blocked at the edge."},
    {"severity": "low", "when": "Reconnaissance or noise with no sign of access."},
]
_PLAYBOOK_KIND = {"pb-malware-contain": "host", "pb-brute-force": "ip", "pb-phishing": "message"}
_LOG_ID = re.compile(r"^[A-Za-z0-9_.-]{2,40}$")
GRADED_REFUSAL = graded_labs.GRADED_REFUSAL
_GRADED_ONLY = {"acknowledge_alert", "escalate_incident", "quarantine_host", "unquarantine_host", "block_ip", "unblock_ip",
                "close_incident", "run_playbook"}
_ALWAYS = {"create_case", "set_disposition", "add_case_note", "set_case_scope", "close_case", "block_domain", "unblock_domain",
           "disable_account", "enable_account", "reset_credentials", "purge_email"}
_REFUSED_IN_GRADED = {"mark_vuln_fixed"}


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def ensure(state: dict) -> None:
    for key, default in (("journal", []), ("searches", []), ("seen_logs", []), ("accounts", []), ("services", []),
                         ("mailboxes", []), ("known_ips", []), ("blocked_domains", []), ("forensics", []),
                         ("playbook_runs", []), ("outages", [])):
        state.setdefault(key, default)
    state.setdefault("journal_seq", 0)
    state["teams"], state["severity_matrix"] = TEAMS, SEVERITY_MATRIX
    state["vocab"] = {"dispositions": list(DISPOSITIONS), "attack_types": list(ATTACK_TYPES),
                      "resolutions": list(RESOLUTIONS), "severities": list(SEVERITIES)}


def journal(state: dict, kind: str, **fields) -> int:
    seq = int(state.get("journal_seq") or 0) + 1
    state["journal_seq"] = seq
    entry = {"seq": seq, "time": _now_iso(), "kind": kind, **fields}
    log = state.setdefault("journal", [])
    log.append(entry)
    del log[:-500]
    return seq


def entries(state: dict, kind: str, **match) -> list[dict]:
    return [j for j in state.get("journal", []) if j.get("kind") == kind
            and all(j.get(k) == v for k, v in match.items())]


def find(items: list[dict], key: str, value) -> dict | None:
    return next((i for i in items if i.get(key) == value), None)


# ── logs and searches ───────────────────────────────────────────────────────

def assign_log_ids(rows: list[dict]) -> None:
    taken = {r.get("id") for r in rows if r.get("id")}
    n = 0
    for r in rows:
        if r.get("id"):
            continue
        while True:
            n += 1
            cand = f"L-{n:04d}"
            if cand not in taken:
                break
        r["id"] = cand
        taken.add(cand)


def record_search(state: dict, query: str, results: list[dict]) -> None:
    """Remember what the analyst actually retrieved. `stats` and `fields` reshape rows, so only rows that still carry
    an id count as retrieved evidence."""
    ids = [r["id"] for r in results if isinstance(r, dict) and r.get("id")]
    seq = journal(state, "search", query=query, count=len(results))
    log_by_id = {r.get("id"): r for r in state.get("log_index", [])}
    sources = sorted({str(log_by_id[i].get("source")) for i in ids if i in log_by_id})
    hosts = sorted({str(log_by_id[i].get("host")) for i in ids if i in log_by_id and log_by_id[i].get("host")})
    state.setdefault("searches", []).append({"seq": seq, "query": query, "ids": ids[:300], "sources": sources, "hosts": hosts})
    del state["searches"][:-300]
    sm = soc_eng.siem(state)
    sm["search_cache"] = min(500, sm["search_cache"] + 1)
    seen = state.setdefault("seen_logs", [])
    have = set(seen)
    seen.extend(i for i in ids if i not in have)
    del seen[:-3000]


def _check_evidence(state: dict, evidence) -> tuple[list[str] | None, str]:
    if evidence in (None, ""):
        return [], ""
    if not isinstance(evidence, list):
        return None, "evidence must be a list of log ids"
    ids = [str(e).strip() for e in evidence if str(e).strip()]
    known = {r.get("id") for r in state.get("log_index", [])}
    seen = set(state.get("seen_logs") or [])
    for i in ids:
        if not _LOG_ID.match(i) or i not in known:
            return None, f"{i} is not a log line in this index"
        if i not in seen:
            return None, f"you can only cite log lines you have retrieved with a search; {i} has not been returned by any of your searches"
    return list(dict.fromkeys(ids)), ""


# ── business impact of containment ──────────────────────────────────────────

def recompute_services(state: dict) -> None:
    blocked_ips, blocked_dom = set(state.get("blocked_ips") or []), set(state.get("blocked_domains") or [])
    quarantined = {a["name"] for a in state.get("assets", []) if a.get("quarantined")}
    disabled = {a["user"] for a in state.get("accounts", []) if not a.get("enabled", True)}
    for svc in state.get("services", []):
        causes = [f"host {n} isolated" for n in svc.get("depends_on", []) if n in quarantined]
        causes += [f"IP {n} blocked" for n in svc.get("depends_on_ips", []) if n in blocked_ips]
        causes += [f"domain {n} blocked" for n in svc.get("depends_on_domains", []) if n in blocked_dom]
        causes += [f"account {n} disabled" for n in svc.get("depends_on_accounts", []) if n in disabled]
        was = svc.get("status", "up")
        svc["status"] = "down" if causes else "up"
        svc["reason"] = "; ".join(causes)
        if was != "down" and causes:
            seq = journal(state, "outage", service=svc["id"], cause=svc["reason"])
            state.setdefault("outages", []).append({"seq": seq, "service": svc["id"], "name": svc.get("name"),
                                                    "criticality": svc.get("criticality"), "cause": svc["reason"]})


def _warn_impact(state: dict, before_down: set[str]) -> str:
    now = [s for s in state.get("services", []) if s.get("status") == "down" and s["id"] not in before_down]
    if not now:
        return ""
    return " WARNING: business service(s) went down: " + ", ".join(f"{s.get('name', s['id'])} ({s.get('reason')})" for s in now)


def _down(state: dict) -> set[str]:
    return {s["id"] for s in state.get("services", []) if s.get("status") == "down"}


# ── the action handler ──────────────────────────────────────────────────────

def handles(state: dict, action: str) -> bool:
    if action in _ALWAYS:
        return True
    if state.get("graded") and (action in _GRADED_ONLY or action in _REFUSED_IN_GRADED):
        return True
    return False


def handle(state: dict, action: str, payload: dict, ev) -> dict:
    """Run one casework action. `ev(state, message, severity)` writes the activity log. Never raises."""
    if action in _REFUSED_IN_GRADED:
        return {"ok": False, "error": GRADED_REFUSAL}
    fn = _ACTIONS.get(action)
    if fn is None:
        return {"ok": False, "error": f"Unknown action: {action}"}
    ensure(state)
    return fn(state, payload or {}, ev)


def _alert(state, alert_id):
    return find(state.get("alerts", []), "id", alert_id)


def _need_alert(state, payload):
    alert_id = str(payload.get("alert_id") or "").strip()
    if not alert_id:
        return None, {"ok": False, "error": "Name the alert (alert_id) — there is no default alert in a graded lab"}
    alert = _alert(state, alert_id)
    if not alert:
        return None, {"ok": False, "error": f"Alert {alert_id} not found"}
    return alert, None


def _ack(state, p, ev):
    alert, err = _need_alert(state, p)
    if err:
        return err
    alert["acknowledged"] = True
    if alert.get("status") == "new":
        alert["status"] = "acknowledged"
    journal(state, "acknowledge", alert_id=alert["id"])
    ev(state, f"Alert {alert['id']} acknowledged", "info")
    return {"ok": True, "message": "Alert acknowledged"}


def _disposition(state, p, ev):
    alert, err = _need_alert(state, p)
    if err:
        return err
    disp = str(p.get("disposition") or "").strip()
    if disp not in DISPOSITIONS:
        return {"ok": False, "error": f"disposition must be one of {', '.join(DISPOSITIONS)}"}
    attack = str(p.get("attack_type") or ("none" if disp == "false_positive" else "")).strip()
    if disp != "false_positive" and attack not in ATTACK_TYPES:
        return {"ok": False, "error": f"a {disp.replace('_', ' ')} needs an attack_type: {', '.join(ATTACK_TYPES)}"}
    if attack and attack not in ATTACK_TYPES:
        return {"ok": False, "error": f"attack_type must be one of {', '.join(ATTACK_TYPES)}"}
    ids, why = _check_evidence(state, p.get("evidence"))
    if ids is None:
        return {"ok": False, "error": why}
    if not ids:
        return {"ok": False, "error": "cite at least one log line as evidence — a disposition from a guess is not accepted"}
    rationale = str(p.get("rationale") or "").strip()
    seq = journal(state, "disposition", alert_id=alert["id"], disposition=disp, attack_type=attack, evidence=ids)
    alert.update(disposition=disp, attack_type=attack, evidence=ids, rationale=rationale, disposition_seq=seq)
    if alert.get("status") in ("new", "acknowledged"):
        alert["status"] = "triaged"
    alert["acknowledged"] = True
    ev(state, f"Alert {alert['id']} dispositioned {disp} ({attack or 'n/a'}) citing {len(ids)} log line(s)", "info")
    return {"ok": True, "message": f"{alert['id']} marked {disp.replace('_', ' ')}"}


def _escalate(state, p, ev):
    alert, err = _need_alert(state, p)
    if err:
        return err
    disp = alert.get("disposition")
    if not disp:
        return {"ok": False, "error": f"Set a disposition on {alert['id']} (with log evidence) before escalating it"}
    if disp == "false_positive":
        return {"ok": False, "error": f"{alert['id']} is dispositioned false positive: close it instead of escalating"}
    severity, owner = str(p.get("severity") or "").strip(), str(p.get("owner") or "").strip()
    if severity not in SEVERITIES:
        return {"ok": False, "error": f"choose a severity: {', '.join(SEVERITIES)}"}
    if not find(TEAMS, "id", owner):
        return {"ok": False, "error": f"choose an owning team: {', '.join(t['id'] for t in TEAMS)}"}
    if any(i.get("alert_id") == alert["id"] for i in state.get("incidents", [])):
        return {"ok": False, "error": f"{alert['id']} is already escalated"}
    inc_id = f"INC-{len(state.get('incidents', [])) + 1001}"
    seq = journal(state, "escalate", alert_id=alert["id"], incident_id=inc_id, severity=severity, owner=owner)
    state.setdefault("incidents", []).append({
        "id": inc_id, "title": alert.get("title"), "alert_id": alert["id"], "asset": alert.get("asset"),
        "severity": severity, "owner": owner, "status": "open", "evidence": list(alert.get("evidence") or []), "opened_seq": seq})
    alert["status"] = "escalated"
    ev(state, f"Alert {alert['id']} escalated to {inc_id} as {severity}, owner {owner}", "warning")
    return {"ok": True, "message": f"Escalated to {inc_id}", "incident_id": inc_id}


def _isolate(state, name, ev, via="console"):
    asset = find(state.get("assets", []), "name", name)
    if not asset:
        return {"ok": False, "error": f"Asset {name or '(none given)'} not found"}
    if asset.get("quarantined"):
        return {"ok": False, "error": f"{name} is already isolated"}
    before = _down(state)
    asset["quarantined"] = True
    journal(state, "isolate_host", target=name, via=via)
    recompute_services(state)
    ev(state, f"Host {name} isolated from the network", "success")
    for hook in (_bridge_quarantine,):
        hook(state, name)
    return {"ok": True, "message": f"Host {name} isolated." + _warn_impact(state, before)}


def _bridge_quarantine(state, name):
    sid = state.get("_session_id")
    if not sid:
        return
    try:
        from apps.labs.provisioner.simulation import soc_bridge
        soc_bridge.record_quarantine(str(sid), name)
    except Exception:  # pragma: no cover - the terminal bridge is optional
        pass


def _quarantine(state, p, ev):
    return _isolate(state, str(p.get("asset") or "").strip(), ev)


def _unquarantine(state, p, ev):
    name = str(p.get("asset") or "").strip()
    asset = find(state.get("assets", []), "name", name)
    if not asset:
        return {"ok": False, "error": f"Asset {name or '(none given)'} not found"}
    if not asset.get("quarantined"):
        return {"ok": False, "error": f"{name} is not isolated"}
    asset["quarantined"] = False
    journal(state, "release_host", target=name)
    recompute_services(state)
    ev(state, f"Host {name} released from isolation", "info")
    return {"ok": True, "message": f"Host {name} released (any outage it caused stays on the record)"}


def _valid_ip(value: str) -> str:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return ""


def _block_ip_impl(state, ip, ev):
    ip = _valid_ip(ip or "")
    if not ip:
        return {"ok": False, "error": "Enter a valid IP address"}
    blocked = state.setdefault("blocked_ips", [])
    if ip in blocked:
        return {"ok": False, "error": f"{ip} is already blocked"}
    before = _down(state)
    blocked.append(ip)
    journal(state, "block_ip", target=ip)
    recompute_services(state)
    ev(state, f"IP {ip} blocked at the firewall", "success")
    sid = state.get("_session_id")
    if sid:
        try:
            from apps.labs.provisioner.simulation import soc_bridge
            soc_bridge.record_block_ip(str(sid), ip)
        except Exception:  # pragma: no cover
            pass
    known = find(state.get("known_ips", []), "ip", ip)
    note = f" Note: {ip} is {known['label']}." if known else ""
    return {"ok": True, "message": f"IP {ip} blocked." + note + _warn_impact(state, before)}


def _block_ip(state, p, ev):
    return _block_ip_impl(state, str(p.get("ip") or ""), ev)


def _unblock_ip(state, p, ev):
    ip = _valid_ip(str(p.get("ip") or ""))
    if not ip or ip not in state.get("blocked_ips", []):
        return {"ok": False, "error": f"IP {p.get('ip') or ''} is not blocked"}
    state["blocked_ips"] = [x for x in state["blocked_ips"] if x != ip]
    journal(state, "unblock_ip", target=ip)
    recompute_services(state)
    ev(state, f"IP {ip} unblocked", "info")
    return {"ok": True, "message": f"IP {ip} unblocked (any outage it caused stays on the record)"}


def _domain(value: str) -> str:
    v = (value or "").strip().lower().rstrip(".")
    return v if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", v) else ""


def _block_domain_impl(state, domain, ev):
    dom = _domain(domain)
    if not dom:
        return {"ok": False, "error": "Enter a valid domain name"}
    blocked = state.setdefault("blocked_domains", [])
    if dom in blocked:
        return {"ok": False, "error": f"{dom} is already blocked"}
    before = _down(state)
    blocked.append(dom)
    journal(state, "block_domain", target=dom)
    recompute_services(state)
    ev(state, f"Domain {dom} blocked at the proxy and DNS", "success")
    return {"ok": True, "message": f"Domain {dom} blocked." + _warn_impact(state, before)}


def _block_domain(state, p, ev):
    return _block_domain_impl(state, str(p.get("domain") or ""), ev)


def _unblock_domain(state, p, ev):
    dom = _domain(str(p.get("domain") or ""))
    if not dom or dom not in state.get("blocked_domains", []):
        return {"ok": False, "error": f"{p.get('domain') or ''} is not blocked"}
    state["blocked_domains"] = [x for x in state["blocked_domains"] if x != dom]
    journal(state, "unblock_domain", target=dom)
    recompute_services(state)
    return {"ok": True, "message": f"Domain {dom} unblocked"}


def _account(state, p):
    user = str(p.get("user") or "").strip()
    acct = find(state.get("accounts", []), "user", user)
    if not acct:
        return None, {"ok": False, "error": f"Account {user or '(none given)'} not found"}
    return acct, None


def _disable(state, p, ev):
    acct, err = _account(state, p)
    if err:
        return err
    if not acct.get("enabled", True):
        return {"ok": False, "error": f"{acct['user']} is already disabled"}
    before = _down(state)
    acct["enabled"] = False
    journal(state, "disable_account", target=acct["user"])
    recompute_services(state)
    ev(state, f"Account {acct['user']} disabled and sessions revoked", "success")
    return {"ok": True, "message": f"Account {acct['user']} disabled." + _warn_impact(state, before)}


def _enable(state, p, ev):
    acct, err = _account(state, p)
    if err:
        return err
    acct["enabled"] = True
    journal(state, "enable_account", target=acct["user"])
    recompute_services(state)
    return {"ok": True, "message": f"Account {acct['user']} enabled"}


def _reset(state, p, ev):
    acct, err = _account(state, p)
    if err:
        return err
    acct.update(must_change_password=True, sessions_revoked=True)
    journal(state, "reset_credentials", target=acct["user"])
    ev(state, f"Credentials for {acct['user']} reset, sessions revoked, MFA re-enrolment required", "success")
    return {"ok": True, "message": f"{acct['user']}: password reset, sessions revoked"}


def _purge_impl(state, message_id, ev):
    msg = find(state.get("mailboxes", []), "id", message_id)
    if not msg:
        return {"ok": False, "error": f"Message {message_id or '(none given)'} not found"}
    if msg.get("status") == "purged":
        return {"ok": False, "error": f"{message_id} is already purged"}
    msg["status"] = "purged"
    journal(state, "purge_email", target=message_id, sender=msg.get("sender"))
    ev(state, f"Message {message_id} purged from {len(msg.get('recipients') or [])} mailbox(es)", "success")
    return {"ok": True, "message": f"Message {message_id} purged from all recipient mailboxes"}


def _purge(state, p, ev):
    return _purge_impl(state, str(p.get("message_id") or "").strip(), ev)


def _run_playbook(state, p, ev):
    pb_id, target = str(p.get("playbook_id") or "").strip(), str(p.get("target") or "").strip()
    pb = find(state.get("playbooks", []), "id", pb_id)
    if not pb:
        return {"ok": False, "error": f"Playbook {pb_id or '(none given)'} not found"}
    if not target:
        return {"ok": False, "error": f"{pb['name']} needs a target {pb.get('target_kind', '')} — it has no default in a graded lab"}
    kind = _PLAYBOOK_KIND.get(pb_id)
    if kind == "host":
        res = _isolate(state, target, ev, via=pb_id)
        if not res["ok"] and (find(state.get("assets", []), "name", target) or {}).get("quarantined"):
            res = {"ok": True, "message": f"{target} was already isolated; the playbook skipped that step."}
        if res["ok"]:
            state.setdefault("forensics", []).append({"host": target, "seq": journal(state, "forensics", target=target)})
    elif kind == "ip":
        res = _block_ip_impl(state, target, ev)
    elif kind == "message":
        res = _purge_impl(state, target, ev)
    else:
        res = {"ok": True, "message": "Playbook executed"}
    if res["ok"]:
        journal(state, "playbook", playbook_id=pb_id, target=target)
        state.setdefault("playbook_runs", []).append({"playbook_id": pb_id, "target": target})
        ev(state, f"Playbook {pb['name']} executed against {target}", "success")
        res["message"] = f"Playbook {pb['name']} executed against {target}. " + res["message"]
        res["steps"] = pb.get("steps", [])
    return res


def _create_case(state, p, ev):
    title = str(p.get("title") or "").strip()
    if len(title) < 5:
        return {"ok": False, "error": "Give the case a descriptive title"}
    ids = p.get("alert_ids")
    if ids is None:
        ids = [p["alert_id"]] if p.get("alert_id") else []
    if not isinstance(ids, list):
        return {"ok": False, "error": "alert_ids must be a list"}
    for a in ids:
        if not _alert(state, a):
            return {"ok": False, "error": f"Alert {a} not found"}
    case_id = f"CASE-{len(state.get('cases', [])) + 1001}"
    journal(state, "case_open", case_id=case_id, alert_ids=list(ids))
    state.setdefault("cases", []).append({
        "id": case_id, "title": title, "status": "open", "alert_ids": list(ids), "alert_id": ids[0] if ids else "",
        "notes": [], "scope": {"hosts": [], "accounts": [], "iocs": []}, "created": _now_iso()})
    ev(state, f"Case {case_id} opened", "info")
    return {"ok": True, "message": "Case created", "case_id": case_id}


def _case(state, p):
    case = find(state.get("cases", []), "id", str(p.get("case_id") or "").strip())
    if not case:
        return None, {"ok": False, "error": "Case not found — open a case first"}
    return case, None


def _note(state, p, ev):
    case, err = _case(state, p)
    if err:
        return err
    text = str(p.get("text") or "").strip()
    if len(text) < 15:
        return {"ok": False, "error": "A case note should say what you found and why (at least 15 characters)"}
    ids, why = _check_evidence(state, p.get("evidence"))
    if ids is None:
        return {"ok": False, "error": why}
    seq = journal(state, "case_note", case_id=case["id"], evidence=ids)
    case.setdefault("notes", []).append({"seq": seq, "time": _now_iso(), "text": text, "evidence": ids})
    return {"ok": True, "message": "Note added to the case timeline"}


def _scope(state, p, ev):
    case, err = _case(state, p)
    if err:
        return err
    names = {a["name"] for a in state.get("assets", [])}
    users = {a["user"] for a in state.get("accounts", [])}
    hosts = [str(h).strip() for h in (p.get("hosts") or [])]
    accts = [str(a).strip() for a in (p.get("accounts") or [])]
    iocs = [str(i).strip() for i in (p.get("iocs") or []) if str(i).strip()]
    for h in hosts:
        if h not in names:
            return {"ok": False, "error": f"Host {h} is not a monitored asset"}
    for a in accts:
        if a not in users:
            return {"ok": False, "error": f"Account {a} not found"}
    seq = journal(state, "case_scope", case_id=case["id"], hosts=hosts, accounts=accts, iocs=iocs)
    case["scope"] = {"hosts": hosts, "accounts": accts, "iocs": iocs, "seq": seq}
    return {"ok": True, "message": "Case scope recorded"}


def _closure_check(summary: str, resolution: str) -> str:
    if resolution not in RESOLUTIONS:
        return f"choose a resolution: {', '.join(RESOLUTIONS)}"
    if len(summary.strip()) < 20:
        return "write a closing summary (at least 20 characters): what happened, what you did, what you verified"
    return ""


def _close_incident(state, p, ev):
    inc_id, alert_id = str(p.get("incident_id") or "").strip(), str(p.get("alert_id") or "").strip()
    resolution, summary = str(p.get("resolution") or "").strip(), str(p.get("summary") or "")
    bad = _closure_check(summary, resolution)
    if bad:
        return {"ok": False, "error": bad}
    incident = find(state.get("incidents", []), "id", inc_id) if inc_id else next(
        (i for i in state.get("incidents", []) if i.get("alert_id") == alert_id), None)
    alert = _alert(state, alert_id or (incident or {}).get("alert_id", ""))
    if not incident and not alert:
        return {"ok": False, "error": "Incident or alert not found"}
    if alert is not None:
        disp = alert.get("disposition")
        if not disp:
            return {"ok": False, "error": f"Set a disposition on {alert['id']} before closing it"}
        expected = {"false_positive": "false_positive", "benign_true_positive": "benign"}.get(disp)
        if expected and resolution != expected:
            return {"ok": False, "error": f"{alert['id']} was dispositioned {disp.replace('_', ' ')}; close it as '{expected}'"}
        if disp == "true_positive" and resolution not in ("contained", "duplicate"):
            return {"ok": False, "error": f"{alert['id']} is a true positive; close it as 'contained' once the threat is handled"}
    closure = {"resolution": resolution, "summary": summary.strip(), "seq": journal(
        state, "close", incident_id=(incident or {}).get("id", ""), alert_id=(alert or {}).get("id", ""), resolution=resolution)}
    if incident:
        incident["status"] = "closed"
        incident["closure"] = closure
    if alert is not None:
        alert["status"] = "closed"
        alert["closure"] = closure
    ev(state, f"{(incident or alert)['id']} closed as {resolution}", "success")
    return {"ok": True, "message": "Closed"}


def _close_case(state, p, ev):
    case, err = _case(state, p)
    if err:
        return err
    resolution, summary = str(p.get("resolution") or "").strip(), str(p.get("summary") or "")
    bad = _closure_check(summary, resolution)
    if bad:
        return {"ok": False, "error": bad}
    unmet = []
    if not case.get("notes"):
        unmet.append("the case has no notes")
    for a_id in case.get("alert_ids", []):
        alert = _alert(state, a_id)
        if alert is None or not alert.get("disposition"):
            unmet.append(f"{a_id} has no disposition")
        elif alert.get("status") != "closed":
            unmet.append(f"{a_id} is not closed")
    for inc in state.get("incidents", []):
        if inc.get("alert_id") in case.get("alert_ids", []) and inc.get("status") != "closed":
            unmet.append(f"{inc['id']} is still open")
    if unmet:
        return {"ok": False, "error": "Closure criteria not met: " + "; ".join(unmet)}
    seq = journal(state, "case_close", case_id=case["id"], resolution=resolution)
    case["status"] = "closed"
    case["closure"] = {"resolution": resolution, "summary": summary.strip(), "seq": seq}
    ev(state, f"Case {case['id']} closed as {resolution}", "success")
    return {"ok": True, "message": "Case closed"}


_ACTIONS = {
    "acknowledge_alert": _ack, "set_disposition": _disposition, "escalate_incident": _escalate,
    "quarantine_host": _quarantine, "unquarantine_host": _unquarantine, "block_ip": _block_ip, "unblock_ip": _unblock_ip,
    "block_domain": _block_domain, "unblock_domain": _unblock_domain, "disable_account": _disable,
    "enable_account": _enable, "reset_credentials": _reset, "purge_email": _purge, "run_playbook": _run_playbook,
    "create_case": _create_case, "add_case_note": _note, "set_case_scope": _scope, "close_incident": _close_incident,
    "close_case": _close_case,
}
from . import soc_eng  # noqa: E402  (circular by design: soc_eng uses this module's helpers at call time)

_ACTIONS.update(soc_eng.ACTIONS)
_ALWAYS = _ALWAYS | set(soc_eng.ACTIONS)
