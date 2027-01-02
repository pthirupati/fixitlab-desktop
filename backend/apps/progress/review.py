"""After a pass: the reference path, the learner's recorded commands beside it, and what they changed on the way.

Only recorded commands are described. "Not in the reference" is not "wrong": there is often more than one valid way.
"""
from __future__ import annotations

import logging
import re
from collections import Counter

from apps.itsm import change, lab_steps
from apps.itsm import constants as C
from apps.itsm.models import ItsmTicket
from apps.labs import expected_output, shown_solution
from apps.labs.common_mistakes import with_common_mistakes
from apps.labs.models import CommandHistory

from .attempts import checks, console_actions
from .command_kinds import RISKS, effects, kind, same_effect

logger = logging.getLogger(__name__)

MAX_SHOWN = 300


def reference_commands(scenario) -> tuple[list[str], str]:
    """(the reference solution's commands, a note). Empty when the lab has no command-line reference."""
    try:
        lines, note = shown_solution.fix_lines(scenario)
        if not lines:
            lines = expected_output._written_fix(scenario)  # noqa: SLF001 - the lab's own scenario.yaml
    except Exception:  # noqa: BLE001 - the review is still useful without it
        logger.warning("no reference commands for %s", scenario.slug, exc_info=True)
        return [], ""
    step = lab_steps.command(scenario.slug)
    return ([step, *lines] if step and lines else list(lines)), note


def recorded(session) -> list[dict]:
    """What the learner did, in order: terminal lines and console actions."""
    out = [{"at": c.timestamp.isoformat(), "text": c.command, "source": "terminal", "kind": kind(c.command)}
           for c in CommandHistory.objects.filter(session=session).order_by("timestamp", "id")]
    for action in console_actions(session):
        line = action.get("line")
        if line:
            out.append({"at": action["at"], "text": line, "source": action["console"], "kind": kind(line)})
        else:
            text = " ".join(x for x in (action["action"].replace("_", " "), action.get("target")) if x)
            out.append({"at": action["at"], "text": text, "source": action["console"], "kind": "change"})
    return sorted(out, key=lambda e: e["at"])


def compare(mine: list[dict], reference: list[str]) -> dict:
    wanted = [(line, effect) for line in reference for effect in effects(line)]
    used: set[int] = set()
    extra, risky = [], []
    for position, entry in enumerate(mine):
        if entry["kind"] != "change":
            continue
        found = effects(entry["text"])
        hits = {i for e in found for i, (_line, want) in enumerate(wanted) if same_effect(e, want)}
        used |= hits
        if not hits and reference:
            extra.append(entry["text"])
        for pattern, why, undo in RISKS:
            if not re.search(pattern, entry["text"]) or any(re.search(pattern, line) for line in reference):
                continue
            undone = bool(undo) and any(re.search(undo, later["text"]) for later in mine[position + 1:])
            risky.append({"command": entry["text"], "why": why, "put_back": undone})
    missed = []
    if mine:
        matched = {wanted[i][0] for i in used}
        missed = [line for line in reference
                  if effects(line) and line not in matched and kind(line) != "change_control"]
    counts = Counter(e["text"] for e in mine)
    repeats = [{"command": text, "times": n} for text, n in counts.items()
               if n >= (2 if kind(text) == "change" else 4)]
    return {"extra_changes": extra, "risky": risky, "unused_reference": missed, "repeats": repeats}


def side_effects(session) -> dict:
    """What else moved while the lab was open, from the company's own records."""
    end = session.ended_at
    incidents = ItsmTicket.objects.filter(user=session.user, ticket_type=C.TYPE_INCIDENT, scenario__isnull=True,
                                          opened_at__gte=session.started_at)
    if end:
        incidents = incidents.filter(opened_at__lte=end)
    return {
        "company_incidents": [{"number": t.number, "title": t.short_description} for t in incidents[:10]],
        "refused_without_change": change.refused_actions(session.id),
    }


def build(session) -> dict:
    scenario = session.scenario
    reference, note = reference_commands(scenario)
    mine = recorded(session)
    made = checks(session)
    failed = []
    for check in made:
        if check.get("passed"):
            break
        failed.append({"at": check.get("at"), "failed": check.get("failed") or []})
    seconds = None
    if session.ended_at:
        away = float((session.metadata or {}).get("paused_seconds") or 0)
        seconds = max(0, int((session.ended_at - session.started_at).total_seconds() - away))
    return {
        "session_id": str(session.id),
        "scenario": {"slug": scenario.slug, "title": scenario.title},
        "hints_used": session.hints_used,
        "failed_checks": failed,
        "checks_recorded": bool(made),
        "seconds": seconds,
        "reference": {"commands": reference, "note": note,
                      "explanation": with_common_mistakes(scenario) or ""},
        "yours": mine[:MAX_SHOWN],
        "yours_total": len(mine),
        "looks": sum(e["kind"] == "look" for e in mine),
        "changes": sum(e["kind"] == "change" for e in mine),
        **compare(mine, reference),
        **side_effects(session),
    }
