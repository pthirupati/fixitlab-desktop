"""Change control for scenarios that opt in.

A scenario opts in with ``itsm_config: {change_required: [reboot, poweroff, patch, deploy, rollback, delete]}``. The learner then raises a change
request from the incident, the CAB (automated, rule based) approves or rejects it, and the listed actions are
refused until an approved change is in its implementation step. Scenarios that do not opt in are never affected.

The change is a child ticket of type ``change``; its lifecycle lives in ``action_params["change"]`` and is mirrored
onto the ticket state so the parent cannot be resolved while the change is still open. The gate the terminal and the
consoles read is a small cache entry, so it can be checked from shell code without a database query.
"""

from __future__ import annotations

import logging

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import constants as C
from .models import ItsmTicket, ItsmWorkNote

logger = logging.getLogger(__name__)

ACTIONS = ("reboot", "poweroff", "patch", "deploy", "rollback", "delete")
GATE_TTL = 12 * 3600

_HOST_ACTIONS = {"reboot": "reboot", "poweroff": "power off", "patch": "install updates on"}
_RELEASE_ACTIONS = {"deploy": "deploy to production", "rollback": "roll back production", "delete": "delete production resources"}
# What the implementation plan has to mention for each thing it asks permission for.
_PLAN_WORDS = {
    "deploy": ("deploy", "release", "sync", "merge", "promot", "rollout", "commit", "push", "launch", "playbook"),
    "rollback": ("roll back", "rollback", "revert", "undo", "previous"),
    "delete": ("delete", "remove", "prune", "decommission"),
}

STAGE_REJECTED = "rejected"
STAGE_SCHEDULED = "scheduled"
STAGE_IMPLEMENT = "implement"
STAGE_CLOSED = "closed"
STAGE_CANCELLED = "cancelled"

_STATE_FOR_STAGE = {
    STAGE_REJECTED: C.STATE_ON_HOLD,
    STAGE_SCHEDULED: C.STATE_IN_PROGRESS,
    STAGE_IMPLEMENT: C.STATE_IN_PROGRESS,
    STAGE_CLOSED: C.STATE_CLOSED,
    STAGE_CANCELLED: C.STATE_CANCELLED,
}

CHANGE_TYPES = ("normal", "emergency")
FIELDS = ("justification", "implementation_plan", "backout_plan", "verification_plan", "impact")
SCHEDULE = ("planned_start", "planned_end")  # optional; both or neither


def required_actions(scenario) -> list[str]:
    cfg = dict(getattr(scenario, "itsm_config", None) or {})
    return [a for a in cfg.get("change_required") or [] if a in ACTIONS]


def data_of(change: ItsmTicket) -> dict:
    return dict((change.action_params or {}).get("change") or {})


# ── the gate ──────────────────────────────────────────────────────────────────

def _gate_key(session_id) -> str:
    return f"change_gate:{session_id}"


def _ticket_key(session_id) -> str:
    return f"itsm_ticket:{session_id}"


def publish_gate(parent: ItsmTicket) -> None:
    """Write what the lab session of ``parent`` may do right now."""
    if not parent.session_id or not parent.scenario:
        return
    cache.set(_ticket_key(parent.session_id), str(parent.pk), GATE_TTL)
    required = required_actions(parent.scenario)
    if not required:
        cache.delete(_gate_key(parent.session_id))
        return
    approved: set[str] = set()
    for change in parent.children.filter(ticket_type=C.TYPE_CHANGE, session_id=parent.session_id):
        info = data_of(change)
        if info.get("stage") == STAGE_IMPLEMENT:
            approved.update(info.get("actions") or [])
    cache.set(_gate_key(parent.session_id), {"required": required, "approved": sorted(approved), "number": parent.number},
              GATE_TTL)


def record_event(session_id, body: str) -> None:
    """Write something that happened in the lab to the audit trail of its incident (and of the change being implemented).

    Does nothing for labs without a ticket, without touching the database. Never breaks the action being recorded.
    """
    parent_id = cache.get(_ticket_key(session_id)) if session_id else None
    if not parent_id:
        return
    try:
        with transaction.atomic():
            parent = ItsmTicket.objects.get(pk=parent_id)
            targets = [parent] + [c for c in parent.children.filter(ticket_type=C.TYPE_CHANGE, session_id=session_id)
                                  if data_of(c).get("stage") == STAGE_IMPLEMENT]
            for ticket in targets:
                last = ticket.notes.order_by("-created_at", "-id").first()
                if not last or last.body != body:
                    _note(ticket, body, author="Audit")
    except Exception:  # noqa: BLE001 - the audit trail must not change what the lab does
        logger.warning("could not write the audit note for lab session %s", session_id, exc_info=True)


def blocked(session_id, action: str) -> str | None:
    """The refusal message for ``action`` on this lab session, or None when it may go ahead.

    Call it at the moment the action is attempted: both outcomes go into the ticket's audit trail.
    """
    if not session_id:
        return None
    gate = cache.get(_gate_key(session_id))
    if not gate or action not in gate.get("required", []):
        return None
    if action in gate.get("approved", []):
        record_event(session_id, f"Change-controlled action under an approved change: {action}.")
        return None
    record_event(session_id, f"Refused: {action} attempted without an approved change.")
    if action in _HOST_ACTIONS:
        head = f"Change control: you may not {_HOST_ACTIONS[action]} this server without an approved change."
    else:
        head = f"Change control: you may not {_RELEASE_ACTIONS[action]} without an approved change."
    return (
        f"{head}\n"
        f"Open the Ticket tab for {gate.get('number', 'the incident')}, raise a change request that covers the {action}, "
        "wait for CAB approval, then press Start implementation."
    )


# ── CAB ───────────────────────────────────────────────────────────────────────

def cab_review(parent: ItsmTicket, info: dict) -> tuple[bool, list[str], str]:
    """(approved, reasons to reject, risk). Deterministic rules, so the learner can learn them."""
    problems: list[str] = []
    text = {k: str(info.get(k) or "").strip() for k in FIELDS}
    actions = info.get("actions") or []
    if not actions:
        problems.append("Say what the change covers: tick at least one action.")
    if len(text["justification"]) < 20:
        problems.append("Justification is too short: explain why the change is needed (20 characters or more).")
    plan = text["implementation_plan"].lower()
    if len(plan) < 20:
        problems.append("Implementation plan is too short: list the steps (20 characters or more).")
    else:
        if {"reboot", "poweroff"} & set(actions) and not any(
                w in plan for w in ("reboot", "restart", "shutdown", "shut down", "power")):
            problems.append("Implementation plan never mentions the reboot or power-off it asks permission for.")
        if "patch" in actions and not any(w in plan for w in ("patch", "update", "upgrade", "dnf")):
            problems.append("Implementation plan never mentions the update it asks permission for.")
        for action, words in _PLAN_WORDS.items():
            if action in actions and not any(w in plan for w in words):
                problems.append(f"Implementation plan never mentions the {action} it asks permission for.")
    if len(text["backout_plan"]) < 20:
        problems.append("Backout plan is too short: say how you return to the previous state if it goes wrong.")
    if len(text["verification_plan"]) < 15:
        problems.append("Verification plan is missing: say how you will prove the service is healthy afterwards.")
    if not text["impact"]:
        problems.append("Impact is empty: name the service or users affected by the outage.")
    problems.extend(_schedule_problems(info))
    emergency = info.get("change_type") == "emergency"
    if emergency and parent.priority not in (C.PRIORITY_CRITICAL, C.PRIORITY_HIGH):
        problems.append("Emergency changes are only for priority 1 or 2 incidents. Raise it as a normal change.")
    risk = "high" if emergency or {"poweroff", "delete"} & set(actions) else "medium"
    return (not problems), problems, risk


def _schedule_problems(info: dict) -> list[str]:
    start, end = (str(info.get(k) or "").strip() for k in SCHEDULE)
    if not start and not end:
        return []
    try:
        first, last = (parse_datetime(v) for v in (start, end))
        if first is None or last is None or last <= first:
            raise ValueError
    except (ValueError, TypeError):
        return ["Schedule: give both a planned start and a planned end, with the end after the start."]
    return []


# ── lifecycle ─────────────────────────────────────────────────────────────────

def _note(ticket, body: str, *, author: str = "CAB (automated)", kind: str = ItsmWorkNote.KIND_SYSTEM) -> None:
    ItsmWorkNote.objects.create(ticket=ticket, kind=kind, author=author, body=body)


def _set_stage(change: ItsmTicket, info: dict, stage: str) -> None:
    info["stage"] = stage
    change.action_params = {**(change.action_params or {}), "change": info}
    change.state = _STATE_FOR_STAGE[stage]
    if stage == STAGE_CLOSED:
        change.closed_at = change.resolved_at = timezone.now()
        change.close_code = "closed_complete"
    change.save()


def _clean(payload: dict) -> dict:
    info = {k: str(payload.get(k) or "").strip()[:2000] for k in FIELDS}
    actions = payload.get("actions")
    info["actions"] = [a for a in ACTIONS if isinstance(actions, list) and a in actions]
    kind = payload.get("change_type")
    info["change_type"] = kind if kind in CHANGE_TYPES else "normal"
    info.update({k: str(payload.get(k) or "").strip()[:40] for k in SCHEDULE})
    return info


def _decide(parent: ItsmTicket, change: ItsmTicket, info: dict) -> None:
    approved, problems, risk = cab_review(parent, info)
    info["risk"] = risk
    info["cab_reasons"] = problems
    if approved:
        _set_stage(change, info, STAGE_SCHEDULED)
        _note(change, f"Approved. Risk assessed as {risk}. Press Start implementation when you are ready to make the change.")
        _note(parent, f"CAB approved {change.number}.")
    else:
        _set_stage(change, info, STAGE_REJECTED)
        _note(change, "Rejected:\n" + "\n".join(f"- {p}" for p in problems))
        _note(parent, f"CAB rejected {change.number}. Fix the points on the change and resubmit.")


@transaction.atomic
def submit(parent: ItsmTicket, payload: dict, *, user) -> ItsmTicket:
    """Raise a change for ``parent`` (or resubmit its rejected one) and put it in front of the CAB."""
    from .services import open_ticket

    if parent.parent_id or parent.ticket_type == C.TYPE_CHANGE:
        raise ValueError("A change is raised from the incident itself.")
    if parent.is_closed:
        raise ValueError("The incident is closed.")
    if not required_actions(parent.scenario):
        raise ValueError("This scenario is not under change control.")
    info = _clean(payload)
    live = [c for c in parent.children.filter(ticket_type=C.TYPE_CHANGE, session_id=parent.session_id)
            if c.state not in C.TERMINAL_STATES]
    change = next((c for c in live if data_of(c).get("stage") == STAGE_REJECTED), None)
    if change is None:
        if live:
            raise ValueError(f"{live[0].number} is already open. Finish or cancel it first.")
        change = open_ticket(
            user=user, scenario=parent.scenario, session=parent.session, parent=parent, ticket_type=C.TYPE_CHANGE,
            short_description=f"Change for {parent.number}: {parent.short_description}",
            priority=parent.priority, assignment_group=parent.assignment_group, author_user=user,
        )
    change.description = info["justification"]
    _note(change, "Submitted to CAB.", author=user.get_username(), kind=ItsmWorkNote.KIND_STATE)
    _decide(parent, change, info)
    publish_gate(parent)
    return change


@transaction.atomic
def advance(change: ItsmTicket, op: str, *, user, notes: str = "") -> ItsmTicket:
    """``start`` an approved change, ``complete`` it after checking, or ``cancel`` it."""
    if change.ticket_type != C.TYPE_CHANGE or not change.parent_id:
        raise ValueError("Not a change request.")
    info = data_of(change)
    stage = info.get("stage")
    who = user.get_username()
    if op == "start" and stage == STAGE_SCHEDULED:
        _set_stage(change, info, STAGE_IMPLEMENT)
        _note(change, "Implementation started.", author=who, kind=ItsmWorkNote.KIND_STATE)
    elif op == "complete" and stage == STAGE_IMPLEMENT:
        if len(notes.strip()) < 15:
            raise ValueError("Write what you checked after the change (15 characters or more).")
        info["review"] = notes.strip()[:2000]
        _set_stage(change, info, STAGE_CLOSED)
        _note(change, f"Post-implementation review: {info['review']}", author=who, kind=ItsmWorkNote.KIND_STATE)
    elif op == "cancel" and stage in (STAGE_REJECTED, STAGE_SCHEDULED, STAGE_IMPLEMENT):
        _set_stage(change, info, STAGE_CANCELLED)
        _note(change, "Change cancelled.", author=who, kind=ItsmWorkNote.KIND_STATE)
    else:
        raise ValueError(f"Cannot {op} a change in stage '{stage or 'new'}'.")
    publish_gate(change.parent)
    return change


def cancel_stale(parent: ItsmTicket) -> None:
    """A new lab run is a new server: changes left open on an earlier run no longer apply."""
    stale = parent.children.filter(ticket_type=C.TYPE_CHANGE, state__in=C.ACTIVE_STATES).exclude(session_id=parent.session_id)
    for change in stale:
        _set_stage(change, data_of(change), STAGE_CANCELLED)
        _note(change, "Cancelled: the lab was restarted.", author="System", kind=ItsmWorkNote.KIND_STATE)
