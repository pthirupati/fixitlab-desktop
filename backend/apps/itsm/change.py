"""Change enablement: the gate, the approvals, the lifecycle and the audit trail.

On by default (``policy``): in a scored lab a major action is refused until an approved change that covers it is being
implemented; pre-approved standard actions run at once and are logged with their policy id. A scenario may tighten this
with ``itsm_config: {change_required: [...]}``: those classes are then never pre-approved.

The change is a child ticket of type ``change``; its lifecycle lives in ``action_params["change"]`` and is mirrored
onto the ticket state so the parent cannot be resolved while the change is still open. Other modules need only
``require`` (may this happen?) and ``raise_for_session`` (raise the change for a lab).
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import approvals, policy
from . import constants as C
from .models import ItsmTicket, ItsmWorkNote

logger = logging.getLogger(__name__)

ACTIONS = policy.ALL
# Technologies whose labs are the learner's own sandbox (code, queries, packet analysis): nothing there is the company's.
SANDBOX_TECHNOLOGIES = {"shell-script", "python", "javascript", "java", "html", "react", "nodejs", "sqlite",
                        "prompt-engineering", "data-science", "ai-ml", "wireshark", "git"}  # git: the learner's own repository
SCOPE_TTL = 3600
GATE_TTL = 12 * 3600

# What the implementation plan has to mention for each thing it asks permission for.
_PLAN_WORDS = {
    "reboot": ("reboot", "restart", "shutdown", "shut down", "power", "drain", "reload", "reset"),
    "poweroff": ("reboot", "restart", "shutdown", "shut down", "power", "stop"),
    "patch": ("patch", "update", "upgrade", "dnf", "firmware"),
    "deploy": ("deploy", "release", "sync", "merge", "promot", "rollout", "commit", "push", "launch", "playbook"),
    "rollback": ("roll back", "rollback", "revert", "undo", "previous"),
    "delete": ("delete", "remove", "prune", "decommission", "destroy"),
    "firewall": ("firewall", "rule", "security group", "port"),
    "network": ("network", "route", "interface", "configur", "vlan", "subnet", "address", "dns"),
    "access": ("access", "role", "permission", "user", "group", "policy", "binding"),
    "database": ("database", "table", "schema", "sql", "query"),
    "storage": ("storage", "failover", "takeover", "volume", "mirror", "lv"),
    "config": ("config", "file", "script", "edit", "setting", "unit"),
}

STAGE_REJECTED = "rejected"
STAGE_AUTHORIZE = "authorize"
STAGE_SCHEDULED = "scheduled"
STAGE_IMPLEMENT = "implement"
STAGE_CLOSED = "closed"
STAGE_CANCELLED = "cancelled"

_STATE_FOR_STAGE = {
    STAGE_REJECTED: C.STATE_ON_HOLD,
    STAGE_AUTHORIZE: C.STATE_ON_HOLD,
    STAGE_SCHEDULED: C.STATE_IN_PROGRESS,
    STAGE_IMPLEMENT: C.STATE_IN_PROGRESS,
    STAGE_CLOSED: C.STATE_CLOSED,
    STAGE_CANCELLED: C.STATE_CANCELLED,
}

CHANGE_TYPES = ("standard", "normal", "emergency")
FIELDS = ("justification", "implementation_plan", "backout_plan", "verification_plan", "impact")
SCHEDULE = ("planned_start", "planned_end")  # optional; both or neither


def relaxed() -> bool:
    """The learner switched enforcement off in Settings (desktop app only; enforced unless they did)."""
    if not getattr(settings, "DATA_DIR", None):
        return False
    from desktop import config_store

    return config_store.load()["change_mode"] == "relaxed"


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
    """Remember the incident of ``parent``'s lab session and drop what was cached about its approvals."""
    if not parent.session_id or not parent.scenario:
        return
    cache.set(_ticket_key(parent.session_id), str(parent.pk), GATE_TTL)
    cache.delete(_approved_key(parent.session_id))
    declared = required_actions(parent.scenario)
    if not declared:
        cache.delete(_gate_key(parent.session_id))
        return
    approved = sorted({a for actions, _cis in _approved(parent.session_id) for a in actions})
    cache.set(_gate_key(parent.session_id), {"required": declared, "approved": approved, "number": parent.number},
              GATE_TTL)


def scope(session_id) -> dict:
    """Whether this lab session works on company systems, and which classes its scenario never pre-approves."""
    key = f"change_scope:{session_id}"
    found = cache.get(key)
    if found is not None:
        return found
    if not getattr(settings, "ITSM_CHANGE_CONTROL", True):
        return {"controlled": False, "strict": [], "slug": ""}
    out = _lab_scope(session_id)
    if out["slug"]:
        cache.set(key, out, SCOPE_TTL)
    return out


def is_scored(session_id) -> bool:
    """A scored lab on company systems, whether or not change control is switched on: nothing from outside the lab
    (drills, company traffic, a shared array) may reach it."""
    return _lab_scope(session_id)["controlled"]


def _lab_scope(session_id) -> dict:
    out = {"controlled": False, "strict": [], "slug": ""}
    try:
        from apps.labs.models import LabSession

        session = LabSession.objects.select_related("scenario__technology").filter(pk=session_id).first()
    except Exception:  # noqa: BLE001 - not a lab session id (a lesson environment), or no database here
        return out
    scenario = getattr(session, "scenario", None)
    if scenario is None:
        return out
    tech = getattr(getattr(scenario, "technology", None), "slug", "")
    out = {"controlled": bool(scenario.is_active and not scenario.is_practice and not scenario.coding_mode
                              and tech not in SANDBOX_TECHNOLOGIES),
           "strict": required_actions(scenario), "slug": scenario.slug}
    return out


def _approved_key(session_id) -> str:
    return f"change_approved:{session_id}"


def _in_window(info: dict) -> bool:
    """Outside its planned window an approved change does not open the gate (an emergency change has no window)."""
    if info.get("change_type") == "emergency" or not info.get("planned_start"):
        return True
    try:
        first, last = (parse_datetime(info[k]) for k in SCHEDULE)
        first, last = (v if timezone.is_aware(v) else timezone.make_aware(v) for v in (first, last))
    except (ValueError, TypeError, AttributeError):
        return True
    return first <= timezone.now() <= last


def _approved(session_id) -> list[tuple[list[str], list[str]]]:
    """(classes, named systems) of every change of this session that is being implemented now."""
    cached = cache.get(_approved_key(session_id))
    if cached is None:
        try:
            changes = ItsmTicket.objects.filter(session_id=session_id, ticket_type=C.TYPE_CHANGE)
            cached = [data_of(c) for c in changes if data_of(c).get("stage") == STAGE_IMPLEMENT]
        except Exception:  # noqa: BLE001 - not a lab session
            return []
        cache.set(_approved_key(session_id), cached, SCOPE_TTL)
    return [(list(i.get("actions") or []), list(i.get("cis") or [])) for i in cached if _in_window(i)]


def _covers(cis: list[str], target: str) -> bool:
    """A change that names systems does not cover another company system; one that names none covers the lab."""
    hit = approvals.find_ci(target)
    return not cis or hit is None or any(approvals.find_ci(c) == hit for c in cis)


def incident_for(session_id) -> ItsmTicket | None:
    """The incident of this lab session, opening it if the lab has none yet."""
    parent_id = cache.get(_ticket_key(session_id))
    if parent_id:
        found = ItsmTicket.objects.filter(pk=parent_id, session_id=session_id).first()
        if found:
            return found
    from apps.labs.models import LabSession

    from .services import ensure_scenario_ticket

    session = LabSession.objects.select_related("scenario", "user").filter(pk=session_id).first()
    if session is None or session.scenario is None:
        return None
    ticket, _created = ensure_scenario_ticket(session.user, session.scenario, session=session)
    cache.set(_ticket_key(session_id), str(ticket.pk), GATE_TTL)
    return ticket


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


def _audit(session_id, body: str) -> None:
    """``record_event``, opening the lab's incident first: nothing a controlled lab does goes unrecorded."""
    try:
        incident_for(session_id)
    except Exception:  # noqa: BLE001
        logger.warning("could not open the incident for lab session %s", session_id, exc_info=True)
    record_event(session_id, body)


def refused_actions(session_id) -> list[str]:
    return list(cache.get(f"change_refused:{session_id}") or [])


def blocked(session_id, action: str, target: str = "", *, declared_only: bool = False) -> str | None:
    """The refusal message for ``action`` on this lab session, or None when it may go ahead.

    Call it at the moment the action is attempted: every outcome goes into the audit trail. ``declared_only`` is for
    code that engines share with the company's own machinery (faults, team fulfilment): there only what the scenario or
    lesson declares is held.
    """
    if not session_id:
        return None
    gate = cache.get(_gate_key(session_id))
    info = None
    if gate and action in gate.get("required", []):
        if action in gate.get("approved", []) or any(action in a and _covers(c, target) for a, c in _approved(session_id)):
            record_event(session_id, f"Change-controlled action under an approved change: {action}.")
            return None
    else:
        if declared_only:
            return None
        info = scope(session_id)
        if not info["controlled"]:
            return None
        strict = action in info["strict"]
        if action in policy.STANDARD and not strict:
            ident, entry = policy.STANDARD[action]
            _audit(session_id, f"Standard change, pre-approved by policy {ident} ({entry}): {action}.")
            return None
        if any(action in a and _covers(c, target) for a, c in _approved(session_id)):
            _audit(session_id, f"Change-controlled action under an approved change: {action}.")
            return None
    if relaxed():
        # Nothing is approved: the action runs, and the incident says it ran without a change.
        (_audit if info else record_event)(
            session_id, f"Change control is relaxed in Settings: {action} ran without an approved change.")
        return None
    cache.set(f"change_refused:{session_id}", sorted({*refused_actions(session_id), action}), SCOPE_TTL)
    message = f"Refused: {action} attempted without an approved change."
    (_audit if info else record_event)(session_id, message)
    what = policy.NORMAL.get(action) or f"{action} here"
    number = f" for {gate['number']}" if gate and gate.get("number") else ""
    return (
        f"Change control: you may not {what} without an approved change.\n"
        f"Raise one{number}: in a terminal run `chg raise --wait actions={action}`, in a console press Raise change."
    )


def require(session_id, actions: list[str], target: str = "") -> str | None:
    """The gate for several classes at once: the first refusal, or None. This is what both doors call."""
    for action in actions:
        refusal = blocked(session_id, action, target)
        if refusal:
            return refusal
    return None


# ── CAB ───────────────────────────────────────────────────────────────────────

def _major(parent) -> bool:
    """A live major incident: priority 1 or 2 and not yet resolved."""
    if getattr(parent, "state", None) in (C.STATE_RESOLVED, C.STATE_CLOSED, C.STATE_CANCELLED):
        return False
    urgent = str(getattr(getattr(parent, "scenario", None), "jira_priority", "")) in ("Highest", "Critical", "High")
    return parent.priority in (C.PRIORITY_CRITICAL, C.PRIORITY_HIGH) or urgent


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
    if emergency and not _major(parent):
        problems.append("Emergency changes are only for a live major incident (priority 1 or 2). Raise it as a normal change.")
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

def _note(ticket, body: str, *, author: str = "Change management (modelled)", kind: str = ItsmWorkNote.KIND_SYSTEM) -> None:
    if ticket is not None:  # a company change may belong to no incident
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
    cis = payload.get("cis")
    info["cis"] = [str(c).strip()[:80] for c in cis if str(c).strip()][:20] if isinstance(cis, list) else []
    return info


def _freeze(info: dict) -> list[str]:
    """The month-end finance freeze (the 29th onwards): no planned normal change may start in it."""
    start = parse_datetime(str(info.get("planned_start") or "")) if info.get("planned_start") else None
    return ["the month-end change freeze"] if start and start.day >= 29 and info.get("change_type") != "emergency" else []


def _decide(parent: ItsmTicket, change: ItsmTicket, info: dict, wait: bool) -> None:
    complete, problems, _risk = cab_review(parent, info)
    info["cab_reasons"] = problems
    declared = required_actions(getattr(parent, "scenario", None))
    actions = info.get("actions") or []
    if actions and all(a in policy.STANDARD and a not in declared for a in actions):
        ids = ", ".join(sorted({policy.STANDARD[a][0] for a in actions}))
        info.update(change_type="standard", risk="low", policy=ids, approvals=[], cab_reasons=[])
        _set_stage(change, info, STAGE_SCHEDULED)
        _note(change, f"Approved automatically: pre-approved standard change, policy {ids}.", author="Policy")
        _note(parent, f"{change.number} pre-approved by policy {ids}.", author="Policy")
        return
    emergency = info.get("change_type") == "emergency"
    if info.get("change_type") == "standard":
        info["change_type"] = "normal"  # not in the pre-approved catalogue
    clashes, info["warnings"] = collisions(change, info, parent)
    for warning in info["warnings"]:
        _note(change, warning, author="Change calendar (modelled)")
    cis = info.get("cis") or _lab_systems(parent)
    assessment = approvals.assess(actions, cis, emergency=emergency)
    info.update(risk=assessment["risk"], risk_score=assessment["score"], affected=assessment["affected"],
                assessed_impact=assessment["impact"])
    answers = approvals.decide(approvals.required(actions, assessment, emergency=emergency), problems, _freeze(info) + clashes)
    info["approvals"] = answers
    refused = [a for a in answers if a["decision"] != "approved"]
    if refused:
        info["cab_reasons"] = problems or [a["comment"] for a in refused]
        _set_stage(change, info, STAGE_REJECTED)
        _note(change, "Rejected:\n" + "\n".join(f"- {a['role']} {a['name']} (modelled) {a['decision']}: {a['comment']}"
                                               for a in refused), author="Approvals (modelled)")
        _note(parent, f"{change.number} was not approved. Fix the points on the change and resubmit.")
        return
    info["ready_at"] = (timezone.now() + timezone.timedelta(seconds=0 if wait else approvals.DELAY_SECONDS)).isoformat()
    _set_stage(change, info, STAGE_AUTHORIZE)
    _note(change, f"Risk {assessment['risk']}. {assessment['impact']} Waiting for: "
          + ", ".join(f"{a['role']} {a['name']}" for a in answers) + " (modelled).", author="Approvals (modelled)")
    if wait:
        refresh(change)


def refresh(change: ItsmTicket) -> ItsmTicket:
    """Move a change on once its simulated approvers have had time to answer."""
    info = data_of(change)
    ready = parse_datetime(str(info.get("ready_at") or ""))
    if info.get("stage") != STAGE_AUTHORIZE or (ready and ready > timezone.now()):
        return change
    _set_stage(change, info, STAGE_SCHEDULED)
    for a in info.get("approvals") or []:
        _note(change, f"{a['role']} {a['name']} (modelled) approved: {a['comment']}", author=f"{a['name']} (modelled)")
    _note(change, f"Approved. Risk assessed as {info.get('risk')}. Press Start implementation when you are ready "
          "to make the change.", author="Approvals (modelled)")
    if change.parent_id:
        _note(change.parent, f"CAB approved {change.number}.")
    return change


def _window(info: dict):
    """The planned window, or None for a change that runs as soon as it is started."""
    try:
        first, last = (parse_datetime(str(info.get(k) or "")) for k in SCHEDULE)
        first, last = (v if timezone.is_aware(v) else timezone.make_aware(v) for v in (first, last))
    except (ValueError, TypeError, AttributeError):
        return None
    return first, last


def _overlap(a: dict, b: dict) -> bool:
    first, second = _window(a), _window(b)
    now = timezone.now()
    if first is None and second is None:
        return True
    if first is None or second is None:
        window = first or second
        return window[0] <= now <= window[1]
    return first[0] < second[1] and second[0] < first[1]


def _systems(info: dict, parent) -> set[str]:
    """The systems a change touches, by CMDB id where the name is a company one."""
    names = info.get("cis") or (_lab_systems(parent) if parent is not None else [])
    return {(approvals.find_ci(n) or {}).get("id") or str(n).lower() for n in names}


def collisions(change: ItsmTicket, info: dict, parent) -> tuple[list[str], list[str]]:
    """(reasons to reject, warnings) from other live changes on the same systems in an overlapping window.

    A collision within one lab, or between company changes, is refused. Between different labs, which are separate
    environments, it is only a warning on the change."""
    from apps.labs.provisioner.simulation import sim_store

    mine = _systems(info, parent)
    reject, warn = [], []
    others = (ItsmTicket.objects.filter(user_id=change.user_id, ticket_type=C.TYPE_CHANGE, state__in=list(C.ACTIVE_STATES))
              .exclude(pk=change.pk).select_related("parent", "session"))
    for other in others:
        data = data_of(other)
        if data.get("stage") not in (STAGE_AUTHORIZE, STAGE_SCHEDULED, STAGE_IMPLEMENT):
            continue
        if parent is not None and other.parent_id == parent.pk:
            continue  # a second change of the same incident covers what the first did not
        if other.session_id and other.session.status not in sim_store.ACTIVE_LAB_STATUSES:
            continue
        shared = mine & _systems(data, other.parent)
        if not shared or not _overlap(info, data):
            continue
        what = f"{other.number} on {', '.join(sorted(shared))}"
        if other.session_id == change.session_id:
            reject.append(what)
        else:
            warn.append(f"Calendar: overlaps {what} in another lab.")
    return reject, warn


def _lab_systems(parent: ItsmTicket) -> list[str]:
    """The lab's own server, for scoring impact when the change names none."""
    from apps.labs.provisioner.simulation.server_identity import get_primary

    primary = (get_primary(str(parent.session_id)) or {}) if parent is not None and parent.session_id else {}
    return [primary["hostname"]] if primary.get("hostname") else []


@transaction.atomic
def submit(parent: ItsmTicket, payload: dict, *, user, wait: bool = True) -> ItsmTicket:
    """Raise a change for ``parent`` (or resubmit its rejected one) and put it in front of its approvers.

    ``wait`` answers at once; without it a normal change stays in ``authorize`` for a few seconds.
    """
    from .services import open_ticket

    if parent.parent_id or parent.ticket_type == C.TYPE_CHANGE:
        raise ValueError("A change is raised from the incident itself.")
    if parent.is_closed:
        raise ValueError("The incident is closed.")
    if not required_actions(parent.scenario) and not (parent.session_id and scope(parent.session_id)["controlled"]):
        raise ValueError("This scenario is not under change control.")
    info = _clean(payload)
    live = [c for c in parent.children.filter(ticket_type=C.TYPE_CHANGE, session_id=parent.session_id)
            if c.state not in C.TERMINAL_STATES]
    change = next((c for c in live if data_of(c).get("stage") == STAGE_REJECTED), None)
    if change is None:
        busy = [c for c in live if data_of(c).get("stage") != STAGE_IMPLEMENT]
        if busy:
            raise ValueError(f"{busy[0].number} is already open. Finish or cancel it first.")
        change = open_ticket(
            user=user, scenario=parent.scenario, session=parent.session, parent=parent, ticket_type=C.TYPE_CHANGE,
            short_description=f"Change for {parent.number}: {parent.short_description}",
            priority=parent.priority, assignment_group=parent.assignment_group, author_user=user,
        )
    change.description = info["justification"]
    _note(change, "Submitted for approval.", author=user.get_username(), kind=ItsmWorkNote.KIND_STATE)
    _decide(parent, change, info, wait)
    publish_gate(parent)
    return change


@transaction.atomic
def advance(change: ItsmTicket, op: str, *, user, notes: str = "", outcome: str = "successful") -> ItsmTicket:
    """``start`` an approved change, ``complete`` it after checking, or ``cancel`` it."""
    if change.ticket_type != C.TYPE_CHANGE or not (change.parent_id or data_of(change).get("company")):
        raise ValueError("Not a change request.")
    info = data_of(refresh(change))
    stage = info.get("stage")
    who = user.get_username()
    if op == "start" and stage == STAGE_SCHEDULED:
        _set_stage(change, info, STAGE_IMPLEMENT)
        _note(change, "Implementation started.", author=who, kind=ItsmWorkNote.KIND_STATE)
    elif op == "start" and stage == STAGE_AUTHORIZE:
        raise ValueError("Still waiting for approval: " + ", ".join(a["role"] for a in info.get("approvals") or []) + ".")
    elif op == "complete" and stage == STAGE_IMPLEMENT:
        if len(notes.strip()) < 15:
            raise ValueError("Write what you checked after the change (15 characters or more).")
        info["review"] = notes.strip()[:2000]
        info["outcome"] = "failed" if outcome == "failed" else "successful"
        _set_stage(change, info, STAGE_CLOSED)
        _note(change, f"Post-implementation review ({info['outcome']}): {info['review']}", author=who,
              kind=ItsmWorkNote.KIND_STATE)
        if info["outcome"] == "failed":
            _note(change.parent, f"{change.number} failed verification. Carry out its backout plan: {info.get('backout_plan', '')}")
    elif op == "cancel" and stage in (STAGE_REJECTED, STAGE_AUTHORIZE, STAGE_SCHEDULED, STAGE_IMPLEMENT):
        _set_stage(change, info, STAGE_CANCELLED)
        _note(change, "Change cancelled.", author=who, kind=ItsmWorkNote.KIND_STATE)
    else:
        raise ValueError(f"Cannot {op} a change in stage '{stage or 'new'}'.")
    if change.parent_id:
        publish_gate(change.parent)
    return change


# ── company changes ───────────────────────────────────────────────────────────
# A change to the company itself (an incident's recovery, a failure drill, an asset, a release) belongs to no lab.

def _names(ci: str) -> set[str]:
    low = str(ci or "").strip().lower()
    return {low, low.split(".")[0]}


@transaction.atomic
def submit_company(user, payload: dict, *, parent: ItsmTicket | None = None, wait: bool = True) -> ItsmTicket:
    """Raise a change that names configuration items of the company, prefilling what is left out."""
    from . import company
    from .services import open_ticket

    if parent is not None and (parent.scenario_id or parent.parent_id or parent.ticket_type != C.TYPE_INCIDENT):
        raise ValueError("A company change is raised from a company incident, or on its own.")
    if parent is not None and parent.is_closed:
        raise ValueError("The incident is closed.")
    info = _clean(payload)
    items = company.snapshot(user, series=False)["items"]
    wanted = info["cis"] or ([(parent.action_params or {}).get("ci", "")] if parent is not None else [])
    found = [next((i for i in items if str(c).strip().lower() in (i["id"].lower(), i["name"].lower(),
                                                                  i["name"].lower().split(".")[0])), None)
             for c in wanted if c]
    if not found or None in found:
        raise ValueError("Name at least one configuration item from the CMDB.")
    info.update(cis=[i["id"] for i in found], company=True)
    info["actions"] = info["actions"] or ["reboot"]
    names = ", ".join(i["name"] for i in found)
    defaults = {
        "justification": f"Resolve {parent.number}: {parent.short_description}" if parent is not None
        else f"Planned work on {names}.",
        "implementation_plan": "Check the current state, then "
        + "; ".join(f"{_PLAN_WORDS.get(a, (a,))[0]} as the work needs" for a in info["actions"]) + ", one step at a time.",
        "backout_plan": "Restore the previous configuration or version and confirm the service is back.",
        "verification_plan": "Check that every affected item reads healthy afterwards.",
        "impact": approvals.assess(info["actions"], info["cis"])["impact"],
    }
    info.update({k: info[k] or v for k, v in defaults.items()})
    change = open_ticket(
        user=user, parent=parent, ticket_type=C.TYPE_CHANGE, short_description=f"Company change: {names}"[:255],
        priority=parent.priority if parent is not None else C.PRIORITY_MODERATE,
        assignment_group=parent.assignment_group if parent is not None else C.TEAM_SERVICE_DESK, author_user=user,
    )
    change.description = info["justification"]
    _note(change, "Submitted for approval.", author=user.get_username(), kind=ItsmWorkNote.KIND_STATE)
    _decide(parent, change, info, wait)
    return change


def company_changes(user) -> list[ItsmTicket]:
    """The user's company changes, newest first."""
    found = ItsmTicket.objects.filter(user=user, ticket_type=C.TYPE_CHANGE, scenario__isnull=True,
                                      session__isnull=True).order_by("-opened_at")[:50]
    return [refresh(c) for c in found]


def require_company(user, item: dict, what: str) -> ItsmTicket:
    """The implementing company change that names ``item``; raises ValueError when there is none."""
    if not getattr(settings, "ITSM_CHANGE_CONTROL", True):
        return None
    wanted = _names(item["id"]) | _names(item["name"])
    for change in company_changes(user):
        info = data_of(change)
        if (info.get("stage") == STAGE_IMPLEMENT and _in_window(info)
                and any(_names(c) & wanted for c in info.get("cis") or [])):
            _note(change, f"{what.capitalize()} {item['name']}.", author="Audit")
            return change
    raise ValueError(f"Change control: to {what} {item['name']} you need a company change that names it, approved and "
                     "in implementation. Raise one under Changes on this page.")


def session_changes(session_id) -> list[ItsmTicket]:
    """The lab session's changes, oldest first, each brought up to date with its approvers."""
    return [refresh(c) for c in ItsmTicket.objects.filter(session_id=session_id, ticket_type=C.TYPE_CHANGE)
            .select_related("parent", "scenario").order_by("opened_at")]


def prefill(parent: ItsmTicket, actions: list[str]) -> dict:
    """A complete change request for these classes, from the incident and the CMDB."""
    words = "; ".join(f"{_PLAN_WORDS.get(a, (a,))[0]} as the incident needs" for a in actions)
    cis = _lab_systems(parent)
    return {
        "actions": actions,
        "justification": f"Resolve {parent.number}: {parent.short_description}",
        "implementation_plan": f"Check the current state, then {words}, one step at a time.",
        "backout_plan": "Restore the previous configuration, version or snapshot and confirm the service is back.",
        "verification_plan": "Re-run the checks that showed the fault and confirm the service is healthy.",
        "impact": approvals.assess(actions, cis)["impact"],
    }


def draft_for_session(session_id, actions: list[str]) -> dict:
    """The change ``raise_for_session`` would raise, for the learner to read and edit first. Nothing is submitted."""
    info = scope(session_id)
    if not info["controlled"]:
        raise ValueError("This lab is not under change control.")
    from . import lab_steps

    wanted = [a for a in actions if a in ACTIONS]
    wanted = wanted or sorted({*lab_steps.actions_for(info["slug"]), *refused_actions(session_id)})
    if not wanted:
        raise ValueError("Tick what the change covers, then draft it.")
    parent = incident_for(session_id)
    if parent is None:
        raise ValueError("This lab has no incident to raise a change from.")
    return prefill(parent, wanted)


def raise_for_session(session_id, payload: dict, *, user, wait: bool = True, start: bool = True) -> ItsmTicket:
    """Raise the lab's change in one step, filling what ``payload`` leaves out; ``start`` begins it once approved.

    A change already being implemented that covers every class asked for is returned as it is.
    """
    info = scope(session_id)
    if not info["controlled"]:
        raise ValueError("This lab is not under change control.")
    from . import lab_steps

    wanted = [a for a in payload.get("actions") or [] if a in ACTIONS]
    wanted = wanted or sorted({*lab_steps.actions_for(info["slug"]), *refused_actions(session_id)})
    if not wanted:
        raise ValueError(f"Say what the change covers, for example actions=reboot. Classes: {', '.join(ACTIONS)}.")
    for change in session_changes(session_id):
        data = data_of(change)
        if data.get("stage") in (STAGE_IMPLEMENT, STAGE_SCHEDULED, STAGE_AUTHORIZE) and set(wanted) <= set(data["actions"]):
            if start and data.get("stage") == STAGE_SCHEDULED:
                advance(change, "start", user=user)
            return change
    parent = incident_for(session_id)
    if parent is None:
        raise ValueError("This lab has no incident to raise a change from.")
    if parent.is_closed:
        parent.state = C.STATE_IN_PROGRESS
        parent.save(update_fields=["state", "updated_at"])
    # A second change for the same incident covers what the first did not.
    for change in session_changes(session_id):
        if data_of(change).get("stage") in (STAGE_AUTHORIZE, STAGE_SCHEDULED):
            advance(change, "cancel", user=user)
    request = {**prefill(parent, wanted), **{k: v for k, v in payload.items() if v not in (None, "", [])}, "actions": wanted}
    change = submit(parent, request, user=user, wait=wait)
    if start and data_of(change).get("stage") == STAGE_SCHEDULED:
        advance(change, "start", user=user)
    return change


def cancel_stale(parent: ItsmTicket) -> None:
    """A new lab run is a new server: changes left open on an earlier run no longer apply."""
    stale = parent.children.filter(ticket_type=C.TYPE_CHANGE, state__in=C.ACTIVE_STATES).exclude(session_id=parent.session_id)
    for change in stale:
        _set_stage(change, data_of(change), STAGE_CANCELLED)
        _note(change, "Cancelled: the lab was restarted.", author="System", kind=ItsmWorkNote.KIND_STATE)
