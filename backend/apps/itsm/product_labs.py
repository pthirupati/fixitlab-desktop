"""Product and topic labs in the company: alert, incident and change control for a lab declared with ``product_kit``,
``windows_product`` or ``devkit``.

The lab's incident (raised when it starts, like any scored lab's) names the configuration item the fault is on, and the
event bus holds that item degraded until the lab's own tasks and constraint are all true.  The fault stays in the lab's
environment: it is on an object of the lab's own, so no other lab or company machine is changed by it.
"""
from __future__ import annotations

import logging

from apps.labs.provisioner.simulation import event_bus
from apps.labs.tracks import devkit, product_company, product_kit

from . import config_changes, inventory, policy
from . import constants as C
from .models import ItsmTicket, ItsmWorkNote

logger = logging.getLogger(__name__)

SOURCE = "lab"  # the bus source: these faults open no second incident (operations.reconcile)
_AUTO = "Monitoring saw every task of the lab true again."


def _world(state) -> dict | None:
    from apps.labs.provisioner.simulation.lw_core import lx

    return lx(state).get("track", {}).get(product_kit.KEY) if state is not None else None


def _topic(state) -> dict | None:
    """The declaration of the topic lab this terminal runs (``devkit``), or None."""
    from apps.labs.provisioner.simulation.lw_core import lx

    data = lx(state).get("track", {}).get("dev") if state is not None else None
    return devkit.INFO.get(data["lab"]) if data else None


# ── change control ───────────────────────────────────────────────────────

def save_classes(state, path: str) -> list[str]:
    """The change a topic lab needs to write this file: it is the live setting of a running system."""
    info = _topic(state)
    if not info or not info["change"] or info["apply"] or path not in info["live"]:
        return []
    return [info["change"]]


def _topic_classes(state, line: str) -> list[str]:
    """The change a typed line needs in a topic lab: it writes a live file, or runs the command that applies it."""
    info = _topic(state)
    if not info or not info["change"]:
        return []
    cwd = getattr(state, "cwd", "") or "/root"
    for segment in policy._segments(line):
        words = segment[1:] if segment[0] == "sudo" else segment
        if not words:
            continue
        words = [words[0].rsplit("/", 1)[-1], *words[1:]]
        if words[0] == "cd" and len(words) > 1:
            cwd = config_changes.resolve(words[1], cwd)
        elif info["apply"]:
            if words[0] == info["apply"]:
                return [info["change"]]
        elif any(save_classes(state, config_changes.resolve(p, cwd)) for p in config_changes.written(words)):
            return [info["change"]]
    return []

def live_guard(state):
    """Holds the live files of a topic lab over one terminal line. The returned call, made when the line has run, puts
    back any of them that the line changed without an approved change and gives the refusal ("" when there is nothing
    to refuse). It looks at the files, not at the command, so a script, a variable or any program that writes them is
    held like a redirect."""
    sid = getattr(state, "session_id", None)
    info = _topic(state) if sid else None
    if not info or not info["change"] or info["apply"]:
        return None
    before = {p: dict(state.vfs[p]) for p in info["live"] if p in state.vfs}

    def check() -> str:
        changed = [p for p in info["live"] if (state.vfs.get(p) or {}).get("content") != before.get(p, {}).get("content")]
        if not changed:
            return ""
        from . import change

        refusal = change.require(sid, [info["change"]])
        if not refusal:
            return ""
        for path in changed:
            if path in before:
                state.vfs[path] = before[path]
            else:
                state.vfs.pop(path, None)
        return f"{', '.join(changed)}: not changed.\n{refusal}"

    return check


def apply_refusal(state) -> str:
    """The refusal for a topic lab's data load (``apply=``) run without its change, also from inside a script."""
    sid = getattr(state, "session_id", None)
    info = _topic(state) if sid else None
    if not info or not info["change"]:
        return ""
    from . import change

    return change.require(sid, [info["change"]]) or ""


def terminal_classes(state, line: str) -> list[str]:
    """The classes of the lab's own changes in a typed line that the change policy does not name itself."""
    data = _world(state)
    if not data:
        return _topic_classes(state, line)
    verbs = sorted(product_kit.SPECS[data["slug"]]["verbs"], key=lambda v: -len(v[1].split()))
    found: list[str] = []
    for segment in policy._segments(line):
        for command in policy._normalise(segment, 0):
            typed = command.split()
            if "--help" in typed or "-h" in typed or policy.classify_command(command):
                continue
            verb = next((v for v in verbs if typed[:len(v[1].split())] == v[1].split()), None)
            kind = product_company.change_class(verb) if verb else None
            if kind and kind not in found:
                found.append(kind)
    return found


def cmdlet_classes(line: str) -> list[str]:
    """The same for the product cmdlets typed in the Windows console (their names belong to one family each)."""
    from apps.vmware_sim.windows_product import WLABS

    typed = {word.lower() for segment in policy._segments(line) for word in segment[:1]}
    found = (product_company.change_class(v) for d in WLABS.values() for v in d["verbs"] if v[1].lower() in typed)
    return list(dict.fromkeys(k for k in found if k and not policy.classify_command(line)))


# ── alert and incident ───────────────────────────────────────────────────

def _emit(ticket: ItsmTicket, status: str) -> None:
    params = ticket.action_params or {}
    item = inventory.lab_subject(params.get("lab_slug", ""))
    if item:
        symptom = product_company.declarations()[params["lab_slug"]]["symptom"]
        event_bus.emit(ticket.session_id, item["name"], status, source=SOURCE, ci=item["id"],
                       reason=f"{item['name']}: {symptom}", user=ticket.user)


def opened(ticket: ItsmTicket) -> None:
    """Called when a scored lab has its incident: tie it to the lab's configuration item and raise the alert."""
    from . import change
    from .company_incidents import team_for

    slug = getattr(ticket.scenario, "slug", "")
    if slug not in product_company.declarations():  # before the inventory, which is built from every console
        return
    item = inventory.lab_subject(slug)
    if item is None:
        return
    if ticket.state != C.STATE_NEW:  # an earlier run of this lab left it worked or resolved
        ticket.state = C.STATE_NEW
        ticket.resolved_at = ticket.closed_at = None
        ticket.close_code = ""
        ItsmWorkNote.objects.create(ticket=ticket, kind=ItsmWorkNote.KIND_STATE, author="System",
                                    body="Reopened for a new lab run.")
        change.cancel_stale(ticket)
    ticket.action_params = {**(ticket.action_params or {}), "ci": item["id"], "lab_slug": slug, "auto_resolved": False}
    ticket.assignment_group = team_for(item)
    ticket.save(update_fields=["state", "resolved_at", "closed_at", "close_code", "action_params",
                               "assignment_group", "updated_at"])
    _emit(ticket, "degraded")


def _note_once(ticket: ItsmTicket, body: str) -> None:
    if not ticket.notes.filter(body=body).exists():
        ItsmWorkNote.objects.create(ticket=ticket, kind=ItsmWorkNote.KIND_SYSTEM, author="Monitoring", body=body)


def sync(session_id, slug: str, fixed: bool) -> None:
    """Make the alert and the incident follow what the lab's own checks now say."""
    from .services import transition_ticket

    if not session_id:
        return
    ticket = ItsmTicket.objects.filter(session_id=session_id, parent__isnull=True, scenario__slug=slug).first()
    if ticket is None or (ticket.action_params or {}).get("lab_slug") != slug:
        return
    params = dict(ticket.action_params)
    if not fixed:
        _emit(ticket, "degraded")
        if params.get("auto_resolved") and ticket.state == C.STATE_RESOLVED:
            ticket.action_params = {**params, "auto_resolved": False}
            ticket.state, ticket.resolved_at, ticket.close_code = C.STATE_NEW, None, ""
            ticket.save(update_fields=["action_params", "state", "resolved_at", "close_code", "updated_at"])
            _note_once(ticket, "The fault is back: reopened.")
        return
    _emit(ticket, "up")
    if ticket.state not in C.ACTIVE_STATES:
        return
    if ticket.state != C.STATE_NEW or ticket.children.filter(state__in=list(C.ACTIVE_STATES)).exists():
        _note_once(ticket, "All clear: the alert has cleared. Close any open change, then resolve the incident.")
        return
    transition_ticket(ticket, C.STATE_IN_PROGRESS)
    transition_ticket(ticket, C.STATE_RESOLVED, close_code="solved_remote", close_notes=_AUTO)
    ticket.action_params = {**(ticket.action_params or {}), "auto_resolved": True}
    ticket.save(update_fields=["action_params", "updated_at"])


def observe(state, *, force: bool = False) -> None:
    """After a terminal line: sync when a product command changed something. Never breaks the terminal."""
    from apps.labs.provisioner.simulation.linux_labs import lab_task_results

    try:
        data = _world(state)
        slug = data["slug"] if data else getattr(state, "scenario_slug", "")
        # A lab graded on files has no product objects: it is looked at after every line.
        files = not data and slug in product_company.file_labs()
        if not files and not (data and (data.pop("dirty", False) or force)):
            return
        results = lab_task_results(state, slug) or []
        fixed = bool(results) and all(r["done"] for r in results)
        if files and not force and fixed == getattr(state, "_product_fixed", False):
            return
        state._product_fixed = fixed
        sync(getattr(state, "session_id", None), slug, fixed)
    except Exception:  # noqa: BLE001 - the company view follows the lab; it is not a condition of it
        logger.warning("could not follow a product lab", exc_info=True)


def observe_windows(session_id, data: dict | None) -> None:
    """The same for a product lab in the Windows console (``data`` is its ``win["product"]``)."""
    from apps.vmware_sim.windows_product import WLABS

    try:
        lab = WLABS.get((data or {}).get("slug", ""))
        if lab:
            checks = [cond for _text, _do, cond in lab["tasks"]] + [lab["keep"][1]]
            sync(session_id, data["slug"], all(product_kit.holds(data["w"], c) for c in checks))
    except Exception:  # noqa: BLE001
        logger.warning("could not follow a Windows product lab", exc_info=True)
