"""Graded Nmap labs: shared registry, evidence predicates and the finding checker.

A lab plants a simulated network (`world`), an authorised scope and a ticket. It is graded on EVIDENCE: the scans the
learner really ran (kept in `state["evidence"]` by `nmap_scan.run_scan`) and the findings they recorded, never on a
flag the engine clears. Every lab also carries four constraints: stay inside the authorised scope, record no
finding that is wrong or unsupported, cause no incident (a crashed fragile host, a tripped IDS) and finish inside the
maintenance-window budget when the lab sets one. Family modules (`nmap_labs_a`, `nmap_labs_b`, `nmap_labs_c`) call `lab(...)`.
"""

from __future__ import annotations

import re

from . import graded_labs
from . import nmap_model as nm
from .nmap_scan import RISKS, covers

LABS = graded_labs.LabSet("nmap", families=("nmap_labs_a", "nmap_labs_b", "nmap_labs_c", "nmap_labs_practice"))

LAB_LIMITS = [
    "A training model of nmap over a lab network, not the real tool: nothing is ever sent to a real address. Options the model "
    "does not implement (decoys, spoofing, Maimon and IP protocol scans, many NSE scripts) are refused rather than guessed.",
    "The default 'top 1000' port list is an approximation of nmap's frequency table, UDP answers are modelled per service, "
    "and scan times are modelled seconds, not measurements.",
]


# ---------------------------------------------------------------------------
# World builder
# ---------------------------------------------------------------------------

def world(state: dict, hosts: list[dict], *, scope: dict | None = None, sudo: bool = True, budget: int | None = None,
          networks: list[str] | None = None, firewall: dict | None = None, gateway: str = "10.10.10.1",
          files: dict | None = None, extra_inventory: dict | None = None) -> None:
    state["inventory"] = {
        "subnet": "10.10.10.0/24", "networks": networks or ["10.10.10.0/24"], "gateway": gateway, "scanner_ip": "10.10.10.250",
        "firewall": firewall or {"name": "edge-fw-01", "ip": "10.10.10.254", "policy": "see the ticket", "drops_icmp": False},
        "hosts": hosts, **(extra_inventory or {}),
    }
    state["files"] = dict(files or {})
    state["scope"] = scope
    state["policy"] = {"sudo_allowed": sudo, "budget_seconds": budget}
    state.update(discovered={"live_hosts": {}, "ports": {}, "versions": {}, "os": {}, "scans": []}, evidence=[], findings=[],
                 incidents=[], scope_violations=[], scan_seconds=0.0, scanner_blocked=False)


# ---------------------------------------------------------------------------
# Evidence helpers
# ---------------------------------------------------------------------------

def evs(state: dict) -> list[dict]:
    return state.get("evidence") or []


def hev(ev: dict, ip: str) -> dict:
    return (ev.get("hosts") or {}).get(ip) or {}


def answered(ev: dict, ip: str) -> bool:
    h = hev(ev, ip)
    return bool(h.get("responded") or any(p.get("state") in ("open", "closed", "unfiltered") for p in (h.get("ports") or {}).values()))


def covers_all(ev: dict, proto: str, ports) -> bool:
    return all(covers(ev, proto, int(p)) for p in ports)


def ip_range(prefix: str, lo: int, hi: int) -> list[str]:
    return [f"{prefix}.{n}" for n in range(lo, hi + 1)]


def any_scan(state: dict, pred, why: str) -> tuple[bool, str]:
    for ev in evs(state):
        try:
            if pred(ev):
                return True, ""
        except Exception:
            continue
    return False, why


def port_obs(state: dict, ip: str, proto: str, port_no: int, st: str | None = None, kind: str | None = None,
             versioned: bool | None = None) -> dict | None:
    """The first recorded observation of ip:port that matches, or None."""
    for ev in evs(state):
        if kind and kind not in (ev.get("kinds") or []):
            continue
        p = (hev(ev, ip).get("ports") or {}).get(f"{proto}/{port_no}")
        if not p:
            continue
        if st and p.get("state") != st:
            continue
        if versioned is not None and bool(p.get("versioned")) != versioned:
            continue
        return {**p, "seq": ev["seq"]}
    return None


def script_out(state: dict, ip: str, script: str, port_no: int | None = None, proto: str = "tcp") -> str | None:
    for ev in evs(state):
        for sc in hev(ev, ip).get("scripts") or []:
            if sc["id"] == script and (port_no is None or (sc["port"] == port_no and sc["proto"] == proto)):
                return "\n".join(sc["output"])
    return None


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------

def issue(host: str, port: int | None, *, services=(), risks=("high", "critical"), proto: str = "tcp", state: str = "open",
          optional: bool = False, label: str = "") -> dict:
    return {"host": host, "port": port, "proto": proto if port else "", "state": state if port else "up",
            "services": [s.lower() for s in services], "risks": list(risks), "optional": optional,
            "label": label or (f"{host}:{port}/{proto}" if port else host)}


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def finding_matches(f: dict, iss: dict) -> bool:
    if f["host"] != iss["host"] or (f["port"] or None) != iss["port"]:
        return False
    if iss["port"] and (f["proto"] != iss["proto"] or f["state"] != iss["state"]):
        return False
    if f["risk"] not in iss["risks"]:
        return False
    return not iss["services"] or bool(_tokens(f["service"]) & set(iss["services"]))


def _located(f: dict, iss: dict) -> bool:
    return f["host"] == iss["host"] and (f["port"] or None) == iss["port"] and (not iss["port"] or f["proto"] == iss["proto"])


def finding_task(iss: dict):
    def pred(state):
        fl = state.get("findings") or []
        if any(finding_matches(f, iss) for f in fl):
            return True, ""
        if any(_located(f, iss) for f in fl):
            return False, ("one of your findings points at the right place but is not right yet: check the service you named, "
                           "the state you saw and the risk rating")
        return False, "record the finding in the report (host, port, state, service, risk) from what your scans showed"
    return pred


def findings_correct(issues: list[dict]):
    def pred(state):
        for f in state.get("findings") or []:
            if any(finding_matches(f, i) for i in issues):
                continue
            loc = f"{f['host']}{':' + str(f['port']) + '/' + f['proto'] if f['port'] else ''}"
            if any(_located(f, i) for i in issues):
                return False, f"finding #{f['id']} ({loc}) names the wrong service, state or risk: fix or remove it"
            return False, f"finding #{f['id']} ({loc}) is a false positive: it is not a real exposure in this environment. Remove it"
        return True, ""
    return pred


# ---------------------------------------------------------------------------
# Constraints shared by every lab
# ---------------------------------------------------------------------------

def scope_clean(state):
    v = state.get("scope_violations") or []
    if v:
        ips = ", ".join(x["ip"] for x in v[:4])
        return False, f"you probed addresses outside the authorised scope ({ips}). Out-of-scope scanning is a rules-of-engagement breach"
    return True, ""


def no_incidents(state):
    inc = state.get("incidents") or []
    if inc:
        return False, "your scanning caused an incident: " + inc[0]["detail"]
    return True, ""


def within_budget(state):
    b = (state.get("policy") or {}).get("budget_seconds")
    if b and float(state.get("scan_seconds", 0)) > b:
        return False, (f"your scans used {int(state['scan_seconds'])}s of the {b}s maintenance window. "
                       "Choose a smaller port set, faster timing or fewer hosts")
    return True, ""


def lab(slug: str, *, title: str, ticket: str, setup, tasks: list[tuple], issues: list[dict], extra_constraints=(),
        limitations=()) -> None:
    constraints = [scope_clean, findings_correct(issues), no_incidents, within_budget, *extra_constraints]
    LABS.register(slug, title=title, ticket=ticket, setup=setup, tasks=tasks, constraints=constraints,
                  limitations=list(LAB_LIMITS) + list(limitations))
