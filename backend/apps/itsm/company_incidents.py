"""Incidents raised from what the simulators report about a company machine or service.

An incident can only be raised while the item is actually down or degraded, carries what was seen as its evidence,
and can only be resolved once the item is healthy again.
"""

from __future__ import annotations

from django.db import transaction

from . import company
from . import constants as C
from .models import ItsmTicket, ItsmWorkNote
from .services import add_note, open_ticket, transition_ticket

_TEAM_FOR_OWNER = {"Storage": C.TEAM_STORAGE, "Backup": C.TEAM_BACKUP, "Database": C.TEAM_DATABASE,
                   "Application": C.TEAM_APP,
                   "Network": C.TEAM_NETWORK, "Security": C.TEAM_SECURITY}


def _item(user, ci_id: str) -> tuple[dict, list[dict]]:
    items = company.snapshot(user)["items"]
    item = next((i for i in items if i["id"] == ci_id), None)
    if item is None:
        raise ValueError("No such configuration item.")
    return item, items


def team_for(item: dict) -> str:
    return _TEAM_FOR_OWNER.get(item["owner"], C.TEAM_SERVICE_DESK)


@transaction.atomic
def raise_incident(user, ci_id: str) -> ItsmTicket:
    item, items = _item(user, ci_id)
    if item["status"] == "up":
        raise ValueError(f"{item['name']} is up: there is no event to raise an incident for.")
    open_one = ItsmTicket.objects.filter(
        user=user, scenario__isnull=True, state__in=list(C.ACTIVE_STATES), action_params__ci=ci_id,
    ).first()
    if open_one:
        raise ValueError(f"{open_one.number} is already open for {item['name']}.")
    used_by = [i["name"] for i in items if ci_id in i["depends_on"]]
    evidence = [f"{item['name']} is {item['status']}."]
    if item.get("impacted_by"):
        evidence.append(f"Caused by: {', '.join(item['impacted_by'])}.")
    if used_by:
        evidence.append(f"Depends on it: {', '.join(used_by)}.")
    if item.get("lab"):
        evidence.append(f"Reported by the running lab: {item['lab']}.")
    return open_ticket(
        user=user, short_description=f"{item['name']} is {item['status']}", description="\n".join(evidence),
        priority=C.PRIORITY_HIGH if item["status"] == "down" else C.PRIORITY_MODERATE,
        assignment_group=team_for(item),
        action_params={"ci": ci_id}, author_user=user,
    )


@transaction.atomic
def resolve_incident(ticket: ItsmTicket, *, user, notes: str) -> ItsmTicket:
    ci_id = (ticket.action_params or {}).get("ci")
    if ticket.scenario_id or not ci_id:
        raise ValueError("This ticket was not raised from the company inventory.")
    if len(notes.strip()) < 15:
        raise ValueError("Write what you did and checked (15 characters or more).")
    item, _ = _item(user, ci_id)
    if item["status"] != "up":
        raise ValueError(f"{item['name']} is still {item['status']}: restore it before resolving the incident.")
    if ticket.state == C.STATE_NEW:
        transition_ticket(ticket, C.STATE_IN_PROGRESS, user=user)
    transition_ticket(ticket, C.STATE_RESOLVED, user=user, close_code="solved_permanently",
                      close_notes=notes.strip()[:2000])
    seen = "a running lab reports it up" if item.get("lab") else "no running lab reports a fault on it any more"
    add_note(ticket, f"Checked at resolution: {item['name']} is up ({seen}).", kind=ItsmWorkNote.KIND_SYSTEM,
             author="Monitoring")
    return ticket
