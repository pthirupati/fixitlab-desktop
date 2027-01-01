"""Service level, release and continual improvement management, all read from the same tickets and CMDB.

No figure here is stored or invented: availability is the time incidents say a service was out, compliance is
resolution times against their targets, and suggestions come from the incidents and the dependency graph.
"""
from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from . import company
from . import constants as C
from .change import company_changes, data_of
from .models import ItsmTicket, ItsmWorkNote
from .operations import TIERS, upstream_map
from .services import add_note, open_ticket

AVAILABILITY_TARGETS = {1: 99.9, 2: 99.5, 3: 99.0}
WINDOW_DAYS = 30


def company_incidents(user) -> list[ItsmTicket]:
    return list(ItsmTicket.objects.filter(user=user, scenario__isnull=True, parent__isnull=True,
                                          ticket_type=C.TYPE_INCIDENT).exclude(state=C.STATE_CANCELLED))


def _ended(ticket: ItsmTicket):
    return ticket.resolved_at or ticket.closed_at


def _union_seconds(spans: list[tuple]) -> float:
    total, end = 0.0, None
    for first, last in sorted(spans):
        if end is None or first > end:
            total += (last - first).total_seconds()
            end = last
        elif last > end:
            total += (last - end).total_seconds()
            end = last
    return total


def service_levels(user, items: list[dict], incidents: list[ItsmTicket]) -> dict:
    now = timezone.now()
    start = max(now - timedelta(days=WINDOW_DAYS), user.date_joined)
    window = max((now - start).total_seconds(), 3600.0)
    by_id = {i["id"]: i for i in items}
    services = []
    for ident, tier in TIERS.items():
        item = by_id.get(ident)
        if item is None:
            continue
        hit = [t for t in incidents if ident in (t.action_params or {}).get("services", [])]
        spans = [(max(t.opened_at, start), _ended(t) or now) for t in hit
                 if (t.action_params or {}).get("outage") and (_ended(t) or now) > start]
        down = _union_seconds(spans)
        available = round(100 * max(0.0, 1 - down / window), 3)
        services.append({"id": ident, "name": item["name"], "tier": tier, "status": item["status"],
                         "target": AVAILABILITY_TARGETS[tier], "availability": available,
                         "downtime_minutes": round(down / 60, 1), "incidents": len(hit),
                         "met": available >= AVAILABILITY_TARGETS[tier]})
    done = [t for t in incidents if _ended(t) and t.sla_due_at]
    met = sum(1 for t in done if _ended(t) <= t.sla_due_at)
    return {"window_hours": round(window / 3600, 1), "services": services,
            "resolved": len(done), "resolved_in_target": met,
            "resolution_compliance": round(100 * met / len(done), 1) if done else None,
            "open": sum(1 for t in incidents if t.is_active),
            "open_breached": sum(1 for t in incidents if t.is_active and t.sla_breached)}


def problem_suggestions(items: list[dict], incidents: list[ItsmTicket]) -> list[dict]:
    """Items hit by more than one incident with no problem investigating it: a problem record is the next step,
    raised from the latest of those incidents."""
    names = {i["id"]: i["name"] for i in items}
    by_ci: dict[str, list[ItsmTicket]] = {}
    for t in sorted(incidents, key=lambda t: t.opened_at):
        ci = (t.action_params or {}).get("ci")
        if ci in names:
            by_ci.setdefault(ci, []).append(t)
    investigated = set(ItsmTicket.objects.filter(
        parent_id__in=[t.pk for t in incidents], ticket_type=C.TYPE_PROBLEM,
    ).exclude(state=C.STATE_CANCELLED).values_list("parent_id", flat=True))
    out = []
    for ci, hits in sorted(by_ci.items(), key=lambda kv: -len(kv[1])):
        if len(hits) < 2 or any(t.pk in investigated for t in hits):
            continue
        out.append({"ci": ci, "name": names[ci], "count": len(hits), "incidents": [t.number for t in hits][-10:],
                    "ticket_id": str(hits[-1].pk)})
    return out[:20]


def lab_incidents(user) -> list[ItsmTicket]:
    """The incidents of the running labs: the fault each lab starts with, on record."""
    from apps.labs.provisioner.simulation import sim_store

    return list(ItsmTicket.objects.filter(
        user=user, scenario__isnull=False, parent__isnull=True, session__status__in=sim_store.ACTIVE_LAB_STATUSES,
    ).exclude(state__in=list(C.TERMINAL_STATES)).select_related("scenario").order_by("-opened_at")[:20])


def suggestions(items: list[dict], incidents: list[ItsmTicket], levels: dict) -> list[dict]:
    by_id = {i["id"]: i for i in items}
    out = []
    repeats: dict[str, int] = {}
    for t in incidents:
        ci = (t.action_params or {}).get("ci")
        if ci in by_id:
            repeats[ci] = repeats.get(ci, 0) + 1
    for ci, count in sorted(repeats.items(), key=lambda kv: -kv[1]):
        if count > 1:
            out.append({"key": f"repeat:{ci}", "title": f"Remove the cause of repeated incidents on {by_id[ci]['name']}",
                        "detail": f"{count} incidents have been recorded on it. Raise a problem and fix the root cause."})
    for s in levels["services"]:
        if not s["met"]:
            out.append({"key": f"sla:{s['id']}", "title": f"Bring {s['name']} back within its availability target",
                        "detail": f"{s['availability']}% against {s['target']}%, {s['downtime_minutes']} minutes out."})
    upstream = upstream_map(items)
    for item in items:
        if item["kind"] not in ("storage", "datastore", "hypervisor") or item.get("environment") != "production":
            continue
        carried = [by_id[i]["name"] for i in TIERS if i in upstream and item["id"] in upstream[i]]
        if len(carried) >= 2:
            out.append({"key": f"spof:{item['id']}", "title": f"Reduce the dependence on {item['name']}",
                        "detail": f"Losing it degrades {len(carried)} business services: {', '.join(carried)}."})
    return out[:20]


# ── releases ─────────────────────────────────────────────────────────────

_RELEASE_OPS = {  # op -> (stages it may be used in, stage it leads to, ticket state)
    "test": (("planning",), "tested", C.STATE_IN_PROGRESS),
    "deploy": (("tested",), "deployed", C.STATE_IN_PROGRESS),
    "rollback": (("deployed",), "rolled_back", C.STATE_CANCELLED),
    "close": (("deployed",), "closed", C.STATE_CLOSED),
    "cancel": (("planning", "tested"), "cancelled", C.STATE_CANCELLED),
}


def _text(payload: dict, key: str, limit: int = 2000) -> str:
    return str(payload.get(key) or "").strip()[:limit]


def _changes(user, numbers: list[str]) -> list[ItsmTicket]:
    found = list(ItsmTicket.objects.filter(user=user, ticket_type=C.TYPE_CHANGE, number__in=numbers))
    missing = sorted(set(numbers) - {t.number for t in found})
    if missing:
        raise ValueError(f"No change {', '.join(missing)}.")
    return found


@transaction.atomic
def create_release(user, payload: dict) -> ItsmTicket:
    name, plan, backout = _text(payload, "name", 200), _text(payload, "plan"), _text(payload, "backout")
    known = {i["id"]: i for i in company.snapshot(user, series=False)["items"]}
    cis = [c for c in payload.get("cis") or [] if isinstance(c, str)]
    numbers = [str(n).strip().upper() for n in payload.get("changes") or [] if str(n).strip()]
    if len(name) < 5:
        raise ValueError("Name the release (5 characters or more).")
    if not cis or any(c not in known for c in cis):
        raise ValueError("Pick at least one configuration item from the CMDB.")
    if len(plan) < 20 or len(backout) < 20:
        raise ValueError("Write the deployment plan and the backout plan (20 characters or more each).")
    _changes(user, numbers)
    release = open_ticket(
        user=user, ticket_type=C.TYPE_RELEASE, short_description=name, description=plan,
        priority=C.PRIORITY_MODERATE, assignment_group=C.TEAM_APP, author_user=user,
        action_params={"release": {"stage": "planning", "cis": cis, "changes": numbers, "plan": plan,
                                   "backout": backout, "planned_date": _text(payload, "planned_date", 20)}},
    )
    return release


@transaction.atomic
def step_release(release: ItsmTicket, payload: dict, *, user) -> ItsmTicket:
    info = dict((release.action_params or {}).get("release") or {})
    op, notes = _text(payload, "op", 20), _text(payload, "notes")
    if release.ticket_type != C.TYPE_RELEASE or op not in _RELEASE_OPS:
        raise ValueError("Not a release step.")
    allowed, stage, state = _RELEASE_OPS[op]
    if info.get("stage") not in allowed:
        raise ValueError(f"Cannot {op} a release that is {str(info.get('stage')).replace('_', ' ')}.")
    if op != "cancel" and len(notes) < 15:
        raise ValueError("Write the evidence: what you ran or checked (15 characters or more).")
    added = [str(n).strip().upper() for n in payload.get("changes") or [] if str(n).strip()]
    info["changes"] = sorted({*info.get("changes", []), *added})
    changes = _changes(user, info["changes"])
    if op in ("deploy", "close"):
        items = {i["id"]: i for i in company.snapshot(user, series=False)["items"]}
        unhealthy = [items[c]["name"] for c in info["cis"] if c in items and items[c]["status"] != "up"]
        if unhealthy:
            raise ValueError(f"Not healthy: {', '.join(unhealthy)}. Restore them first.")
    if op == "deploy":
        if not changes:
            raise ValueError("A deployment needs a change: add the number of a change in implementation.")
        waiting = [c.number for c in changes if data_of(c).get("stage") not in ("implement", "closed")]
        if waiting:
            raise ValueError(f"{', '.join(waiting)} is not approved and in implementation.")
    info["stage"] = stage
    release.action_params = {**(release.action_params or {}), "release": info}
    release.state = state
    if state == C.STATE_CLOSED:
        release.closed_at = release.resolved_at = timezone.now()
    release.save()
    verb = {"test": "Tested", "deploy": "Deployed (simulated)", "rollback": "Rolled back", "close": "Closed",
            "cancel": "Cancelled"}[op]
    add_note(release, f"{verb}. {notes}".strip(), kind=ItsmWorkNote.KIND_STATE, author=user.get_username(),
             author_user=user)
    return release


# ── continual improvement ────────────────────────────────────────────────

@transaction.atomic
def create_improvement(user, payload: dict) -> ItsmTicket:
    title, detail, key = _text(payload, "title", 200), _text(payload, "detail"), _text(payload, "key", 120)
    if len(title) < 10:
        raise ValueError("Say what to improve (10 characters or more).")
    open_ones = ItsmTicket.objects.filter(user=user, ticket_type=C.TYPE_IMPROVEMENT, state__in=list(C.ACTIVE_STATES))
    if key and any((t.action_params or {}).get("key") == key for t in open_ones):
        raise ValueError("That suggestion is already on the register.")
    return open_ticket(user=user, ticket_type=C.TYPE_IMPROVEMENT, short_description=title, description=detail,
                       priority=C.PRIORITY_LOW, assignment_group=C.TEAM_SERVICE_DESK, action_params={"key": key},
                       author_user=user)


@transaction.atomic
def step_improvement(ticket: ItsmTicket, payload: dict, *, user) -> ItsmTicket:
    op, notes = _text(payload, "op", 20), _text(payload, "notes")
    steps = {"start": (C.STATE_NEW, C.STATE_IN_PROGRESS), "complete": (C.STATE_IN_PROGRESS, C.STATE_RESOLVED),
             "reject": (C.STATE_NEW, C.STATE_CANCELLED)}
    if ticket.ticket_type != C.TYPE_IMPROVEMENT or op not in steps or ticket.state != steps[op][0]:
        raise ValueError("That step is not possible for this improvement.")
    if op != "start" and len(notes) < 15:
        raise ValueError("Write the outcome or the reason (15 characters or more).")
    ticket.state = steps[op][1]
    if op == "complete":
        ticket.resolved_at = timezone.now()
        ticket.close_notes = notes
    ticket.save()
    add_note(ticket, f"{op.title()}. {notes}".strip(), kind=ItsmWorkNote.KIND_STATE, author=user.get_username(),
             author_user=user)
    return ticket


# ── the page ─────────────────────────────────────────────────────────────

def overview(user) -> dict:
    from . import assets
    from .serializers import serialize_ticket

    view = company.snapshot(user, series=False)
    items = view["items"]
    incidents = company_incidents(user)
    levels = service_levels(user, items, incidents)

    def records(kind):
        return ItsmTicket.objects.filter(user=user, ticket_type=kind).order_by("-opened_at")[:50]

    def incident(t):
        params = t.action_params or {}
        problem = next((c for c in t.children.all() if c.ticket_type == C.TYPE_PROBLEM), None)
        names = {i["id"]: i["name"] for i in items}
        return {**serialize_ticket(t, include_notes=True), "ci": params.get("ci", ""),
                "ci_name": names.get(params.get("ci"), params.get("ci", "")),
                "affected": [names.get(i, i) for i in params.get("affected", [])],
                "recovery_order": [names.get(i, i) for i in params.get("recovery_order", [])],
                "problem": serialize_ticket(problem) if problem else None}

    return {
        "simulated": True,
        "alerts": view["alerts"],
        "incidents": [incident(t) for t in sorted(incidents, key=lambda t: (not t.is_active, t.priority))[:50]],
        "drills": [{"ci": f["ci"], "status": f["status"], "name": f["name"]}
                   for f in company.faults(user) if f.get("lab") == company.DRILL],
        "targets": [{"id": i["id"], "name": i["name"], "kind": i["kind"], "status": i["status"]}
                    for i in items if i["sources"] and "catalogue" in i["sources"]],
        "service_levels": levels,
        "assets": assets.register(items),
        "releases": [{**serialize_ticket(t, include_notes=True), "release": (t.action_params or {}).get("release", {})}
                     for t in records(C.TYPE_RELEASE)],
        "improvements": [serialize_ticket(t, include_notes=True) for t in records(C.TYPE_IMPROVEMENT)],
        "suggestions": suggestions(items, incidents, levels),
        "problem_suggestions": problem_suggestions(items, incidents),
        "changes": [serialize_ticket(c, include_notes=True) for c in company_changes(user)],
        "lab_incidents": [{**serialize_ticket(t), "lab": t.scenario.title, "lab_slug": t.scenario.slug,
                           "session_id": str(t.session_id)} for t in lab_incidents(user)],
    }
