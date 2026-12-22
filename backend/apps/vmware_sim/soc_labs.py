"""Graded SOC / SIEM labs: the registry, world builders and predicate helpers shared by the lab families.

A lab plants a world (assets with business criticality, accounts, business services, mailboxes, logs that tell a story,
alerts) in the engine state and lists tasks; every task is a predicate over that state — alert dispositions, the
evidence the analyst cited, the containment actually applied, the outages it caused, the case notes and the analyst
journal. Nothing here reads a marker flag. The engine never judges the analyst's call; these predicates do, and the
"right answer" lives in the closures below, never in the state the browser receives.

Families (registered at import time through `LABS`):  soc_labs_triage, soc_labs_response.
"""

from __future__ import annotations

import hashlib
import random
from typing import Callable, Iterable

from . import graded_labs
from . import soc_casework as cw

LABS = graded_labs.LabSet("soc", families=("soc_labs_triage", "soc_labs_response", "soc_labs_more"))
Pred = Callable[[dict], "tuple[bool, str]"]

OWNERSHIP = [
    {"owner": "ir-tier2", "for": "A host or server is compromised (malware, C2, ransomware, lateral movement)."},
    {"owner": "identity-team", "for": "A user credential is confirmed stolen (phishing submit, spray success)."},
    {"owner": "network-ops", "for": "A perimeter block or routing change is needed and nothing inside is compromised."},
    {"owner": "soc-tier1", "for": "Detection tuning and noise: no owner outside the SOC is needed."},
    {"owner": "it-helpdesk", "for": "A user needs support but there is no security impact."},
]

LIM_COMMON = [
    "A training model of a SOC console, not a real SIEM, EDR, firewall or mail gateway: it was never compared with a real product, "
    "and the logs are authored for this lab (a real environment has orders of magnitude more noise).",
    "Containment actions change this model's state and its business-service dependencies only; nothing is blocked on a real network.",
]


# ── builders ────────────────────────────────────────────────────────────────

def T(h: int, m: int = 0, s: int = 0, day: int = 26) -> str:
    return f"2026-10-{day:02d}T{h:02d}:{m:02d}:{s:02d}Z"


def asset(name: str, ip: str, role: str, *, criticality: str = "normal", owner: str = "app-owners", data: str = "internal",
          isolation: str = "allowed", risk: str = "") -> dict:
    risk = risk or {"critical": "critical", "high": "high"}.get(criticality, "medium")
    return {"name": name, "ip": ip, "role": role, "criticality": criticality, "owner_team": owner, "data_class": data,
            "isolation_policy": isolation, "risk": risk, "quarantined": False}


def account(user: str, role: str = "employee", *, privileged: bool = False, service: bool = False) -> dict:
    return {"user": user, "role": role, "privileged": privileged, "service": service, "enabled": True,
            "must_change_password": False, "sessions_revoked": False}


def service(sid: str, name: str, criticality: str, *, hosts: Iterable[str] = (), ips: Iterable[str] = (),
            domains: Iterable[str] = (), accounts: Iterable[str] = ()) -> dict:
    return {"id": sid, "name": name, "criticality": criticality, "depends_on": list(hosts), "depends_on_ips": list(ips),
            "depends_on_domains": list(domains), "depends_on_accounts": list(accounts), "status": "up", "reason": ""}


def log(lid: str, when: str, source: str, host: str, message: str, **fields) -> dict:
    return {"id": lid, "time": when, "source": source, "host": host, "message": message, **fields}


def alert(aid: str, title: str, severity: str, asset_name: str, source_ip: str = "", **extra) -> dict:
    return {"id": aid, "title": title, "severity": severity, "asset": asset_name, "status": "new", "acknowledged": False,
            "source_ip": source_ip, **extra}


def mail(mid: str, sender: str, subject: str, recipients: list[str], url: str = "", attachment: str = "") -> dict:
    return {"id": mid, "sender": sender, "sender_domain": sender.split("@")[-1], "subject": subject, "recipients": recipients,
            "url": url, "attachment": attachment, "status": "delivered"}


_NOISE = [
    ("DNS", "query update.microsoft.com A", {"domain": "update.microsoft.com"}),
    ("DNS", "query teams.microsoft.com A", {"domain": "teams.microsoft.com"}),
    ("Proxy", "GET https://outlook.office365.com/owa 200", {"domain": "outlook.office365.com", "event": "web"}),
    ("Proxy", "GET https://intranet.corp.example/wiki 200", {"domain": "intranet.corp.example", "event": "web"}),
    ("WinSec", "4624 logon success type=2 (interactive)", {"event": "4624", "outcome": "success"}),
    ("Firewall", "allow TCP 443 to 52.96.0.0/14 (Microsoft 365)", {"event": "allow", "dst_port": "443"}),
    ("EDR", "process chrome.exe started by explorer.exe", {"event": "process", "process": "chrome.exe"}),
    ("EDR", "scheduled task windows-update-check ran", {"event": "task"}),
]


def noise(slug: str, hosts: list[str], n: int, start_hour: int = 8) -> list[dict]:
    """Deterministic benign background (blake2b-seeded, never `hash()`), so every run of a lab sees the same index."""
    rng = random.Random(int.from_bytes(hashlib.blake2b(slug.encode(), digest_size=8).digest(), "big"))
    out = []
    for i in range(n):
        source, msg, extra = rng.choice(_NOISE)
        host = rng.choice(hosts)
        when = T(start_hour + (i * 7) % 4, (i * 13) % 60, (i * 29) % 60)
        out.append(log(f"N-{i:03d}", when, source, host, msg, **extra))
    return out


def fresh(state: dict) -> None:
    """Drop the legacy seeded world: a graded lab shows only its own."""
    for key in ("alerts", "assets", "log_index", "incidents", "cases", "blocked_ips", "blocked_domains", "iocs", "accounts",
                "services", "mailboxes", "known_ips", "journal", "searches", "seen_logs", "outages", "forensics",
                "playbook_runs", "activity_log", "events"):
        state[key] = []
    state["journal_seq"] = 0
    state["broken"] = {}
    state["ownership"] = OWNERSHIP


def build(state: dict, *, assets, alerts, logs, accounts=(), services=(), mailboxes=(), known_ips=(), iocs=(),
          goal: tuple[str, str] | None = None) -> None:
    fresh(state)
    state["assets"] = list(assets)
    state["alerts"] = list(alerts)
    state["log_index"] = sorted(logs, key=lambda r: r["time"])
    cw.assign_log_ids(state["log_index"])
    state["accounts"], state["services"] = list(accounts), list(services)
    state["mailboxes"], state["known_ips"], state["iocs"] = list(mailboxes), list(known_ips), list(iocs)
    cw.recompute_services(state)
    state["journal"], state["journal_seq"], state["outages"] = [], 0, []
    cw.ensure(state)
    if goal:
        state["goal"] = {"title": goal[0], "objective": goal[1]}


def register(slug: str, *, title: str, ticket: str, setup: Callable[[dict], None], tasks, constraints=None,
             limitations=None) -> None:
    LABS.register(slug, title=title, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints,
                  limitations=list(limitations or []) + LIM_COMMON)


# ── state readers ───────────────────────────────────────────────────────────

def alert_of(state: dict, aid: str) -> dict:
    return cw.find(state.get("alerts", []), "id", aid) or {}


def incident_for(state: dict, aid: str) -> dict:
    return next((i for i in state.get("incidents", []) if i.get("alert_id") == aid), {})


def asset_of(state: dict, name: str) -> dict:
    return cw.find(state.get("assets", []), "name", name) or {}


def acct_of(state: dict, user: str) -> dict:
    return cw.find(state.get("accounts", []), "user", user) or {}


def seq_of(state: dict, kind: str, **match) -> int:
    """Sequence number of the FIRST journal entry of this kind (0 when it never happened)."""
    e = cw.entries(state, kind, **match)
    return e[0]["seq"] if e else 0


def last_seq(state: dict, kind: str, **match) -> int:
    e = cw.entries(state, kind, **match)
    return e[-1]["seq"] if e else 0


def ever_isolated(state: dict, host: str) -> bool:
    return bool(cw.entries(state, "isolate_host", target=host))


# ── task predicates ─────────────────────────────────────────────────────────

def found(ids: Iterable[str], what: str) -> Pred:
    """The analyst has retrieved (searched and been shown) every one of these log lines."""
    want = list(ids)

    def p(state: dict):
        seen = set(state.get("seen_logs") or [])
        miss = [i for i in want if i not in seen]
        return (not miss, f"you have not yet retrieved {what} ({len(miss)} of {len(want)} key log line(s) still unseen)")
    return p


def disposed(aid: str, disposition: str, attacks: Iterable[str], decisive: Iterable[str],
             corroborate: Iterable[Iterable[str]] = ()) -> Pred:
    attacks, decisive = set(attacks), set(decisive)
    groups = [set(g) for g in corroborate]

    def p(state: dict):
        a = alert_of(state, aid)
        if not a.get("disposition"):
            return False, f"{aid} has no disposition yet"
        if a["disposition"] != disposition:
            return False, f"{aid}: the disposition does not match what the logs show"
        if attacks and a.get("attack_type") not in attacks:
            return False, f"{aid}: the attack type does not match the pattern in the logs"
        cited = set(a.get("evidence") or [])
        if decisive and not cited & decisive:
            return False, f"{aid}: the cited evidence does not include the log line that actually proves the call"
        for g in groups:
            if not cited & g:
                return False, f"{aid}: cite evidence from every source that corroborates it, not one source alone"
        return True, ""
    return p


def escalated(aid: str, severities: Iterable[str], owner: str) -> Pred:
    sev = set(severities)

    def p(state: dict):
        inc = incident_for(state, aid)
        if not inc:
            return False, f"{aid} has not been escalated to an incident"
        if inc.get("severity") not in sev:
            return False, f"{inc['id']}: the severity does not follow the house severity policy for these facts"
        if inc.get("owner") != owner:
            return False, f"{inc['id']}: the owning team does not match the ownership policy for this kind of incident"
        return True, ""
    return p


def isolated(*hosts: str) -> Pred:
    def p(state: dict):
        left = [h for h in hosts if not asset_of(state, h).get("quarantined")]
        return (not left, f"still connected to the network: {', '.join(left)}")
    return p


def blocked_ips(*ips: str) -> Pred:
    def p(state: dict):
        left = [i for i in ips if i not in state.get("blocked_ips", [])]
        return (not left, f"not blocked at the firewall yet: {', '.join(left)}")
    return p


def blocked_domains(*doms: str) -> Pred:
    def p(state: dict):
        left = [d for d in doms if d not in state.get("blocked_domains", [])]
        return (not left, f"not blocked at the proxy/DNS yet: {', '.join(left)}")
    return p


def credentials_reset(*users: str, or_disabled: bool = False) -> Pred:
    def p(state: dict):
        left = []
        for u in users:
            a = acct_of(state, u)
            if not (a.get("must_change_password") or (or_disabled and not a.get("enabled", True))):
                left.append(u)
        return (not left, f"credentials still usable by the attacker: {', '.join(left)}")
    return p


def disabled(*users: str) -> Pred:
    def p(state: dict):
        left = [u for u in users if acct_of(state, u).get("enabled", True)]
        return (not left, f"account(s) still enabled: {', '.join(left)}")
    return p


def purged(*ids: str) -> Pred:
    def p(state: dict):
        left = [i for i in ids if (cw.find(state.get("mailboxes", []), "id", i) or {}).get("status") != "purged"]
        return (not left, f"still sitting in mailboxes: {', '.join(left)}")
    return p


def closed(aid: str, resolution: str, *, after_kind: str = "", after_match: dict | None = None) -> Pred:
    def p(state: dict):
        a = alert_of(state, aid)
        c = a.get("closure") or {}
        if a.get("status") != "closed":
            return False, f"{aid} is still open"
        if c.get("resolution") != resolution:
            return False, f"{aid} was closed with the wrong resolution for what the evidence shows"
        if after_kind and c.get("seq", 0) < last_seq(state, after_kind, **(after_match or {})):
            return False, f"{aid} was closed before the work it depends on was done"
        return True, ""
    return p


def scope_is(case_pred: Callable[[dict], bool], hosts: Iterable[str], accounts: Iterable[str] = (), iocs: Iterable[str] = ()) -> Pred:
    hosts, accounts, iocs = set(hosts), set(accounts), set(iocs)

    def p(state: dict):
        case = next((c for c in state.get("cases", []) if case_pred(c)), None)
        if not case:
            return False, "no case has been opened for this incident"
        sc = case.get("scope") or {}
        if not any(sc.get(k) for k in ("hosts", "accounts", "iocs")):
            return False, f"{case['id']} has no scope recorded yet (affected hosts, accounts, indicators)"
        if set(sc.get("hosts", [])) != hosts:
            return False, f"{case['id']}: the affected-host list is not what the logs support (missing or extra hosts)"
        if accounts and set(sc.get("accounts", [])) != accounts:
            return False, f"{case['id']}: the affected-account list is not what the logs support"
        miss = [i for i in iocs if i not in sc.get("iocs", [])]
        if miss:
            return False, f"{case['id']}: indicators missing from the scope: {', '.join(miss)}"
        return True, ""
    return p


def case_notes(min_notes: int, evidence_any: Iterable[Iterable[str]] = (), alerts: Iterable[str] = ()) -> Pred:
    groups, alerts = [set(g) for g in evidence_any], set(alerts)

    def p(state: dict):
        cases = [c for c in state.get("cases", []) if not alerts or alerts <= set(c.get("alert_ids", []))]
        if not cases:
            return False, "no case is linked to the alert(s) of this incident"
        case = cases[0]
        notes = [n for n in case.get("notes", []) if n.get("evidence")]
        if len(notes) < min_notes:
            return False, f"{case['id']} needs at least {min_notes} timeline note(s) that cite log evidence ({len(notes)} so far)"
        cited = {e for n in notes for e in n.get("evidence", [])}
        for g in groups:
            if not cited & g:
                return False, f"{case['id']}: the timeline notes do not yet cite evidence for every phase of the incident"
        return True, ""
    return p


def all_of(*preds: Pred) -> Pred:
    def p(state: dict):
        for pr in preds:
            ok, why = pr(state)
            if not ok:
                return False, why
        return True, ""
    return p


# ── constraints (collateral damage) ─────────────────────────────────────────

def keep_hosts(*hosts: str) -> Pred:
    def p(state: dict):
        for h in hosts:
            if ever_isolated(state, h):
                return False, f"{h} was isolated, but the logs do not implicate it — containing it was collateral damage"
        return True, ""
    return p


def keep_ips(*ips: str) -> Pred:
    def p(state: dict):
        for ip in ips:
            if cw.entries(state, "block_ip", target=ip):
                return False, f"{ip} was blocked, but it is legitimate traffic — blocking it was collateral damage"
        return True, ""
    return p


def keep_domains(*doms: str) -> Pred:
    def p(state: dict):
        for d in doms:
            if cw.entries(state, "block_domain", target=d):
                return False, f"{d} was blocked, but it is not malicious — blocking it was collateral damage"
        return True, ""
    return p


def keep_accounts(*users: str) -> Pred:
    def p(state: dict):
        for u in users:
            if cw.entries(state, "disable_account", target=u):
                return False, f"{u} was disabled, but nothing shows that account is compromised — that was collateral damage"
        return True, ""
    return p


def keep_mail(*ids: str) -> Pred:
    def p(state: dict):
        for i in ids:
            if cw.entries(state, "purge_email", target=i):
                return False, f"message {i} is legitimate mail and was purged"
        return True, ""
    return p


def no_outage(levels: Iterable[str] = ("critical", "high", "medium", "low")) -> Pred:
    lv = set(levels)

    def p(state: dict):
        for o in state.get("outages", []):
            if o.get("criticality") in lv:
                return False, f"business service '{o.get('name')}' went down ({o.get('cause')}) — containment must not break critical services"
        return True, ""
    return p


def no_incident_for(*aids: str) -> Pred:
    def p(state: dict):
        for a in aids:
            if incident_for(state, a):
                return False, f"{a} was escalated, but it does not warrant an incident at this severity"
        return True, ""
    return p


def no_account_actions() -> Pred:
    def p(state: dict):
        for kind in ("disable_account", "reset_credentials"):
            e = cw.entries(state, kind)
            if e:
                return False, f"account {e[0].get('target')} was changed, but no account was compromised in this incident"
        return True, ""
    return p
