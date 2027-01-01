"""Event correlation: from what is broken to alerts, one incident per cause, and recovery.

Alerts are derived from the company view on every read, so they clear the moment the state does. An incident is
opened for each *cause*: an item something happened to (see ``event_bus``) with nothing it depends on also broken.
Everything that only fails because of it is listed on that incident instead of getting one of its own. Items a lab
was seeded broken with raise alerts but no incident, so starting a lab opens nothing.

Everything here is a simulation.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.labs.provisioner.simulation import event_bus, sim_store

from . import constants as C
from .models import ItsmTicket, ItsmWorkNote

logger = logging.getLogger(__name__)

MONITOR = "Monitoring"
# Business services by tier: what losing one costs. Priority and the availability target follow from it.
TIERS = {"svc-web": 1, "svc-api": 1, "svc-db": 1, "svc-mon": 2, "svc-cicd": 2, "svc-psft": 2, "svc-mesh": 3, "svc-ml": 3, "svc-netauto": 3}
PRODUCTION = ("production", "dr")

_RUNBOOKS = {
    "hypervisor": ["Check the host in vCenter or on its BMC: power, hardware events, network link.",
                   "Raise the change the recovery needs, then power on or reconnect the host.",
                   "Confirm its virtual machines are powered on, then check the services on them."],
    "vm": ["Check the machine's power state and console in the platform that runs it.",
           "Raise the change the recovery needs, then start the machine.",
           "Sign in, read the journal for why it stopped, and confirm its services are running."],
    "k8s_node": ["kubectl get nodes and kubectl describe node, then check the server under it.",
                 "Drain the node under a change if it cannot be recovered in place.",
                 "Confirm it is Ready and that workloads were rescheduled."],
    "datastore": ["Check the datastore and its backing array for capacity and path errors.",
                  "Restore access or move the affected disks under a change.",
                  "Confirm the hosts see the datastore and the virtual machines resume."],
    "storage": ["Check array health, controller failover state and data LIFs.",
                "Fail over or repair under a change.",
                "Confirm datastores are mounted again on every host."],
    "service": ["On the server that runs it: systemctl status, then journalctl -u for the unit.",
                "Fix the cause, then start the unit under a change.",
                "Confirm the service answers and its dependants recover."],
}
_DEFAULT_RUNBOOK = ["Confirm the fault in the console that owns the item and read its events.",
                    "Raise the change the recovery needs and restore the item.",
                    "Confirm every dependant listed here is healthy again."]


def upstream_map(items: list[dict]) -> dict[str, set[str]]:
    """{id: every id it depends on, directly or through others}."""
    direct = {i["id"]: [d for d in i.get("depends_on") or []] for i in items}
    memo: dict[str, set[str]] = {}

    def walk(ident: str) -> set[str]:
        if ident not in memo:
            memo[ident] = set()  # a cycle ends here
            found: set[str] = set()
            for dep in direct.get(ident, []):
                if dep in direct:
                    found.add(dep)
                    found |= walk(dep)
            memo[ident] = found
        return memo[ident]

    return {ident: walk(ident) - {ident} for ident in direct}


def recovery_order(root: str, affected: list[str], items: dict[str, dict]) -> list[str]:
    """The cause first, then each dependant after everything it needs."""
    wanted = {root, *affected}
    out: list[str] = []

    def place(ident: str, path: frozenset) -> None:
        if ident in out or ident in path:
            return
        for dep in items[ident].get("depends_on") or []:
            if dep in wanted:
                place(dep, path | {ident})
        out.append(ident)

    for ident in [root, *sorted(affected)]:
        place(ident, frozenset())
    return out


def alerts(items: list[dict], tickets: list[dict]) -> list[dict]:
    """One alert per item that is not healthy: the cause, or a symptom naming what causes it."""
    incident_of: dict[str, str] = {}
    for ticket in tickets:
        if ticket["type"] == C.TYPE_INCIDENT:
            for ci in [ticket.get("ci"), *ticket.get("affected", [])]:
                if ci:
                    incident_of.setdefault(ci, ticket["number"])
    out = []
    for item in items:
        if item["status"] == "up":
            continue
        item["incident"] = incident_of.get(item["id"], "")
        cause = not item.get("impacted_by")
        reasons = [f["reason"] for f in item.get("faults") or []]
        summary = (reasons[0] if reasons else f"{item['name']} is {item['status']}") if cause else (
            f"{item['name']} is {item['status']} because of {', '.join(item['impacted_by'])}")
        out.append({"ci": item["id"], "name": item["name"], "status": item["status"],
                    "severity": "critical" if item["status"] == "down" else "warning",
                    "kind": "cause" if cause else "symptom", "summary": summary, "lab": item.get("lab", ""),
                    "incident": item["incident"]})
    return sorted(out, key=lambda a: (a["severity"] != "critical", a["kind"] != "cause", a["name"]))


def priority_for(root: dict, affected: list[dict]) -> str:
    """From impact: the best tier of business service lost, then whether it is production."""
    hit = [TIERS[i["id"]] for i in [root, *affected] if i["id"] in TIERS]
    if root.get("environment") not in PRODUCTION:
        return C.PRIORITY_LOW
    if hit and min(hit) == 1:
        return C.PRIORITY_CRITICAL if root["status"] == "down" else C.PRIORITY_HIGH
    if hit:
        return C.PRIORITY_HIGH if root["status"] == "down" else C.PRIORITY_MODERATE
    return C.PRIORITY_MODERATE


def _note(ticket: ItsmTicket, body: str, *, once: bool = False) -> None:
    if once and ticket.notes.filter(body=body).exists():
        return
    ItsmWorkNote.objects.create(ticket=ticket, kind=ItsmWorkNote.KIND_SYSTEM, author=MONITOR, body=body)


def _names(ids, items: dict[str, dict]) -> str:
    return ", ".join(items[i]["name"] for i in ids if i in items)


def _open(user, root: dict, affected: list[dict], items: dict[str, dict], episode: float) -> ItsmTicket:
    from .company_incidents import team_for
    from .services import open_ticket

    ids = [a["id"] for a in affected]
    order = recovery_order(root["id"], ids, items)
    services = [i for i in [root["id"], *ids] if i in TIERS]
    runbook = _RUNBOOKS.get(root["kind"], _DEFAULT_RUNBOOK)
    lines = [f"{root['name']} is {root['status']}."]
    lines += [f"Seen: {f['reason']} ({f['lab']})." for f in root["faults"]]
    lines.append(f"Affected business services: {_names(services, items) or 'none'}.")
    if ids:
        lines.append(f"Depends on it: {_names(ids[:20], items)}{' and more' if len(ids) > 20 else ''}.")
    lines.append("Recovery order: " + " -> ".join(items[i]["name"] for i in order[:12]) + ".")
    lines += [f"{n}. {step}" for n, step in enumerate(runbook, 1)]
    earlier = [t.number for t in ItsmTicket.objects.filter(
        user=user, scenario__isnull=True, ticket_type=C.TYPE_INCIDENT, action_params__ci=root["id"],
        opened_at__gte=timezone.now() - timedelta(days=30)).exclude(state=C.STATE_CANCELLED)]
    if earlier:
        lines.append(f"Repeated: {', '.join(earlier[:5])} also hit {root['name']}. Raise a problem to find the root cause.")
    lines.append("Raised automatically by event correlation (simulation).")
    return open_ticket(
        user=user, short_description=f"{root['name']} is {root['status']}", description="\n".join(lines),
        priority=priority_for(root, affected), assignment_group=team_for(root),
        action_params={"ci": root["id"], "auto": True, "episode": episode, "affected": ids, "services": services,
                       "outage": root["status"] == "down", "recovery_order": order, "runbook": runbook},
    )


def _covering(tickets, ci: str):
    return next((t for t in tickets if (t.action_params or {}).get("ci") == ci and t.state in C.ACTIVE_STATES), None)


@transaction.atomic
def reconcile(user) -> None:
    """Open, extend and recover the company incidents so they match what is broken now."""
    from . import company
    from .services import transition_ticket

    tickets = list(ItsmTicket.objects.filter(user=user, scenario__isnull=True, parent__isnull=True,
                                             ticket_type=C.TYPE_INCIDENT).exclude(state=C.STATE_CANCELLED))
    live = [t for t in tickets if t.state in C.ACTIVE_STATES and (t.action_params or {}).get("auto")]
    if not live and not company.faults(user):
        return
    view = company.snapshot(user, series=False)
    items = {i["id"]: i for i in view["items"]}
    upstream = upstream_map(view["items"])
    # A product lab's own fault already has the lab's incident (product_labs): it is not a cause to open another for.
    eventful = {i["id"] for i in view["items"]
                if any(f["source"] != "lab" for f in i["faults"]) and i.get("environment") in PRODUCTION}
    roots = [i for i in eventful if not upstream[i] & eventful]

    for root_id in sorted(roots):
        root = items[root_id]
        affected = [i for i in view["items"] if root_id in upstream[i["id"]] and i["status"] != "up"]
        episode = min(f["since"] for f in root["faults"])
        ticket = _covering(tickets, root_id)
        if ticket is None:
            if any((t.action_params or {}).get("ci") == root_id and (t.action_params or {}).get("episode") == episode
                   for t in tickets):
                continue  # closed by hand while still broken: not raised twice for one fault
            tickets.append(_open(user, root, affected, items, episode))
            continue
        params = dict(ticket.action_params or {})
        if not params.get("auto"):
            continue
        new = [a["id"] for a in affected if a["id"] not in params.get("affected", [])]
        if new:
            params["affected"] = [*params.get("affected", []), *new]
            params["services"] = [i for i in [root_id, *params["affected"]] if i in TIERS]
            params["recovery_order"] = recovery_order(root_id, [i for i in params["affected"] if i in items], items)
            ticket.action_params = params
            priority = priority_for(root, affected)
            if priority < ticket.priority:
                ticket.priority = priority
                ticket.set_sla_from_priority()
            ticket.save()
            _note(ticket, f"Impact grew: {_names(new, items)} now affected.")

    for ticket in [t for t in tickets if t.state in C.ACTIVE_STATES]:
        params = ticket.action_params or {}
        root_id = params.get("ci")
        if not params.get("auto") or root_id in roots or root_id not in items:
            continue
        causes = sorted(upstream[root_id] & set(roots))
        if causes and root_id in eventful:
            parent = _covering(tickets, causes[0])
            if parent and parent.pk != ticket.pk and ticket.state == C.STATE_NEW:
                _note(ticket, f"Cancelled: a symptom of {parent.number} ({items[causes[0]]['name']}).")
                transition_ticket(ticket, C.STATE_CANCELLED)
            continue
        if root_id in eventful:
            continue
        # Only what is unhealthy because of something that happened holds the incident open: a dependant that also
        # needs an item its lab was seeded with broken stays unhealthy for that other reason.
        waiting = [i for i in [root_id, *params.get("affected", [])]
                   if i in items and items[i]["status"] != "up" and (i in eventful or upstream[i] & eventful)]
        if waiting:
            _note(ticket, f"{items[root_id]['name']}: cause cleared. Still not healthy: {_names(waiting, items)}.",
                  once=True)
            continue
        order = " -> ".join(items[i]["name"] for i in params.get("recovery_order", [])[:12] if i in items)
        if ticket.state == C.STATE_NEW and not ticket.children.filter(state__in=C.ACTIVE_STATES).exists():
            _note(ticket, f"All clear. Recovered in order: {order}.")
            transition_ticket(ticket, C.STATE_IN_PROGRESS)
            transition_ticket(ticket, C.STATE_RESOLVED, close_code="solved_remote",
                              close_notes="Monitoring saw every affected item healthy again.")
        else:
            _note(ticket, f"All clear ({order}). Write what you did and resolve the incident.", once=True)


def on_change(env_id: str) -> None:
    """Event bus subscriber: correlate for whoever owns the environment that changed."""

    def run():
        from django.contrib.auth import get_user_model

        from apps.labs.models import LabSession

        owner = LabSession.objects.filter(
            pk=env_id, status__in=sim_store.ACTIVE_LAB_STATUSES).values_list("user_id", flat=True).first()
        if owner is None:
            from apps.labs.models import SimDocument

            owner = SimDocument.objects.filter(env_id=env_id).values_list("user_id", flat=True).first()
        user = get_user_model().objects.filter(pk=owner).first() if owner is not None else None
        if user is not None:
            try:
                reconcile(user)
            except Exception:  # noqa: BLE001 - the store's query wrapper would hide it
                logger.warning("could not correlate the events of %s", env_id, exc_info=True)

    if sim_store._uuid(env_id) is not None:
        sim_store._db(run)


# ── failure drills ───────────────────────────────────────────────────────

def _practice_envs(user) -> list[str]:
    """The user's running environments that are not graded: a drill reaches their terminals and consoles too."""
    from apps.labs.models import LabSession

    from .change import is_scored

    live = LabSession.objects.filter(user=user, status__in=sim_store.ACTIVE_LAB_STATUSES)
    return [str(s.id) for s in live if not is_scored(s.id)]


def drill(user, ci_id: str, status: str) -> None:
    """Break (``down``/``degraded``) or restore (``up``) one company item in the user's own drill environment."""
    from . import company
    from .change import require_company

    if status not in ("down", "degraded", "up"):
        raise ValueError("A drill sets an item down, degraded or up.")
    item = next((i for i in company.snapshot(user, series=False)["items"] if i["id"] == ci_id), None)
    if item is None:
        raise ValueError("No such configuration item.")
    env = event_bus.company_env_id(user)
    name = item["name"].lower()
    if status != "up":
        require_company(user, item, "run a failure drill on")
    reached = _practice_envs(user) if item["kind"] != "service" else []
    for other in reached:  # a new state replaces the last one there as well
        for f in event_bus.faults(other):
            if f.get("ci") == ci_id and f["source"] == "injected" and f["status"] != status:
                event_bus.emit(other, f["name"], "up", source="injected", user=user)
    if status == "up":
        running = [f for f in event_bus.faults(env) if f.get("ci") == ci_id]
        if not running:
            raise ValueError(f"No drill is running on {item['name']}. Restore it in the console that broke it.")
        for f in running:
            event_bus.emit(env, f["name"], "up", source="injected", user=user)
    else:
        for f in event_bus.faults(env):  # one drill per item: a new one replaces it
            if f.get("ci") == ci_id and f["status"] != status:
                event_bus.emit(env, f["name"], "up", source="injected", user=user)
    for target in [] if status == "up" else [env, *reached]:
        event_bus.emit(target, name, status, source="injected", kind="power" if status == "down" else "state",
                       ci=ci_id, reason=f"Failure drill (simulated): {item['name']} {status}", user=user)
    reconcile(user)  # the drill environment may have no saved owner yet when the bus calls back


