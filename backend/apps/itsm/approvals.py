"""Risk and impact of a change, scored from the CMDB, and the simulated colleagues who must approve it.

Every approver here is invented and shown as simulated. Their answers follow fixed rules, so a learner can learn them,
and the learner can never approve their own change.
"""
from __future__ import annotations

_WEIGHT = {"delete": 3, "poweroff": 3, "network": 2, "database": 3, "storage": 2, "firewall": 2, "access": 2,
           "reboot": 2, "patch": 2}
_OWNERS = {"Linux": "Priya Nair", "Virtualization": "Daniel Okafor", "Database": "Mei Tanaka", "Storage": "Luis Ortega",
           "Network": "Hana Novak", "Security": "Aisha Khan", "Platform": "Tom Becker", "Application": "Sara Lindqvist"}
CHANGE_MANAGER = "Marcus Lee"
CAB_CHAIR = "Ingrid Holm"
DUTY_MANAGER = "Ravi Shah"
SECURITY = "Aisha Khan"
# How long the simulated approvers take to answer, unless the caller waits for them.
DELAY_SECONDS = 4


def _catalogue() -> list[dict]:
    from .company import CATALOGUE

    return CATALOGUE


def find_ci(name: str) -> dict | None:
    low = str(name or "").strip().lower()
    return next((c for c in _catalogue() if low and low in (c["id"].lower(), c["name"].lower(),
                                                            c["name"].lower().split(".")[0])), None)


def dependants(ci_id: str) -> list[str]:
    """Everything that stops working, directly or not, when ``ci_id`` does."""
    seen: list[str] = []
    todo = [ci_id]
    while todo:
        current = todo.pop()
        for ci in _catalogue():
            if current in ci["depends_on"] and ci["id"] not in seen:
                seen.append(ci["id"])
                todo.append(ci["id"])
    return seen


def assess(actions: list[str], cis: list[str], *, emergency: bool = False) -> dict:
    """``{"risk", "score", "impact", "affected", "owner_team"}`` for these actions on these CMDB items."""
    found = [c for c in (find_ci(n) for n in cis) if c]
    affected = sorted({d for c in found for d in dependants(c["id"])})
    owner = found[0]["owner"] if found else "Linux"
    score = max((_WEIGHT.get(a, 1) for a in actions), default=1)
    score += 2 if len(affected) > 3 else 1 if affected else 0
    score += 1 if len(actions) > 2 else 0
    score += 1 if emergency else 0
    risk = "high" if score >= 5 else "medium" if score >= 3 else "low"
    if found:
        impact = (f"{', '.join(c['name'] for c in found)}: "
                  + (f"{len(affected)} dependent item(s) ({', '.join(affected[:6])})" if affected else
                     "no dependent items in the CMDB"))
    else:
        impact = "One lab host; no dependent items in the CMDB."
    return {"risk": risk, "score": score, "impact": impact, "affected": affected, "owner_team": owner}


def required(actions: list[str], assessment: dict, *, emergency: bool = False) -> list[dict]:
    """Who has to approve: the service owner; the change manager and CAB for high risk; security for access and
    firewall changes. An emergency change goes to the emergency approver instead of the manager and CAB."""
    owner = assessment["owner_team"]
    people = [{"role": f"Service owner ({owner})", "name": _OWNERS.get(owner, "Priya Nair")}]
    if emergency:
        people.append({"role": "Emergency approver (duty manager)", "name": DUTY_MANAGER})
    elif assessment["risk"] == "high":
        people += [{"role": "Change manager", "name": CHANGE_MANAGER}, {"role": "CAB", "name": CAB_CHAIR}]
    if {"access", "firewall"} & set(actions):
        people.append({"role": "Security", "name": SECURITY})
    return [{**p, "simulated": True, "decision": "pending", "comment": ""} for p in people]


def decide(approvers: list[dict], problems: list[str], conflicts: list[str]) -> list[dict]:
    """The answers: the service owner asks for what is missing, whoever guards the calendar rejects a collision."""
    out = [dict(a, decision="approved", comment="Plan, backout and verification accepted.") for a in approvers]
    if problems:
        out[0].update(decision="more information", comment=" ".join(problems))
    if conflicts:
        guard = next((a for a in out if a["role"] in ("Change manager", "Emergency approver (duty manager)")), out[-1])
        guard.update(decision="rejected", comment=f"Collides with {', '.join(conflicts)} already being implemented.")
    return out
