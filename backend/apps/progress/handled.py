"""The incidents the learner handled, as a file they can share. Built only from graded runs on this computer."""
from __future__ import annotations

from html import escape

from apps.itsm import constants as C
from apps.itsm.models import ItsmTicket
from apps.labs.models import LabSession

from .attempts import checks
from .services import learner_date
from .skills import LABELS, skills_of

STATEMENT = (
    "This is a record of practice in a modelled environment. The company, its systems, tickets and colleagues are "
    "invented, and none of this work was done on real or production systems. Outcomes come from automated checks in "
    "the FixItLab app on the learner's own computer. It is not a certification and nobody else has verified it."
)


def _seconds(session) -> int | None:
    if not session.ended_at:
        return None
    away = float((session.metadata or {}).get("paused_seconds") or 0)
    return max(0, int((session.ended_at - session.started_at).total_seconds() - away))


def incidents(user) -> list[dict]:
    """One entry per fault-fixing lab that was graded: the run that first passed, else the latest checked run."""
    chosen: dict[int, LabSession] = {}
    runs: dict[int, int] = {}
    sessions = (LabSession.objects.filter(user=user, scenario__scenario_type="fix")
                .select_related("scenario", "scenario__technology").order_by("started_at"))
    for session in sessions:
        if not checks(session) and not session.validation_passed:
            continue
        runs[session.scenario_id] = runs.get(session.scenario_id, 0) + 1
        kept = chosen.get(session.scenario_id)
        if kept is None or not kept.validation_passed:
            chosen[session.scenario_id] = session
    changes = {}
    for ticket in ItsmTicket.objects.filter(user=user, ticket_type=C.TYPE_CHANGE,
                                            session_id__in=[s.pk for s in chosen.values()]):
        changes.setdefault(ticket.session_id, []).append(ticket.number)
    numbers = dict(ItsmTicket.objects.filter(user=user, parent__isnull=True, scenario_id__in=list(chosen))
                   .order_by("opened_at").values_list("scenario_id", "number"))
    out = []
    for scenario_id, session in chosen.items():
        scenario, made = session.scenario, checks(session)
        failed = next((i for i, c in enumerate(made) if c.get("passed")), len(made))
        tags = scenario.tags.values_list("slug", flat=True)
        out.append({
            "slug": scenario.slug, "title": scenario.title,
            "technology": scenario.technology.name if scenario.technology_id else "",
            "priority": scenario.jira_priority or "not set",
            "date": learner_date(session.started_at).isoformat(),
            "resolved": session.validation_passed,
            "failed_checks": failed if made else None,
            "hints": session.hints_used,
            "seconds": _seconds(session),
            "runs": runs[scenario_id],
            "ticket": numbers.get(scenario_id, ""),
            "changes": sorted(changes.get(session.pk, [])),
            "skills": [LABELS[s] for s in skills_of(scenario.slug, tags)],
        })
    return sorted(out, key=lambda r: (r["date"], r["title"]), reverse=True)


def summary(rows: list[dict]) -> dict:
    return {"handled": len(rows), "resolved": sum(r["resolved"] for r in rows),
            "first_time_without_hints": sum(r["resolved"] and r["failed_checks"] == 0 and not r["hints"] for r in rows)}


def _detail(row: dict) -> list[tuple[str, str]]:
    result = "Resolved: passed the lab's check" if row["resolved"] else "Not resolved: no check passed"
    failed = row["failed_checks"]
    pairs = [("Outcome", result),
             ("Failed checks before passing" if row["resolved"] else "Failed checks",
              "not recorded" if failed is None else str(failed)),
             ("Hints used", str(row["hints"])), ("Technology", row["technology"]), ("Priority", row["priority"]),
             ("Date", row["date"])]
    if row["seconds"] is not None:
        pairs.append(("Time in the lab", f"{row['seconds'] // 60} min {row['seconds'] % 60} s"))
    if row["ticket"]:
        pairs.append(("Ticket (invented)", row["ticket"]))
    if row["changes"]:
        pairs.append(("Change records (invented)", ", ".join(row["changes"])))
    if row["skills"]:
        pairs.append(("Skills practised", ", ".join(row["skills"])))
    return pairs


def _heading(rows: list[dict]) -> str:
    counts = summary(rows)
    return (f"{counts['handled']} incidents handled, {counts['resolved']} resolved, "
            f"{counts['first_time_without_hints']} on the first check without hints.")


def _plain(text: str) -> str:
    """One line of markdown text that cannot open a heading, link or tag."""
    return " ".join(str(text).split()).replace("\\", "\\\\").replace("[", "\\[").replace("<", "&lt;")


def as_markdown(rows: list[dict], name: str = "") -> str:
    out = ["# Practice incident record" + (f": {_plain(name)}" if name else ""), "", f"> {STATEMENT}", "", _heading(rows), ""]
    for row in rows:
        out += [f"## {_plain(row['title'])}", ""]
        out += [f"- {label}: {_plain(value)}" for label, value in _detail(row)]
        out.append("")
    return "\n".join(out)


def as_html(rows: list[dict], name: str = "") -> str:
    """One self-contained page: no scripts, nothing loaded from anywhere."""
    title = "Practice incident record" + (f": {name}" if name else "")
    body = []
    for row in rows:
        facts = "".join(f"<dt>{escape(label)}</dt><dd>{escape(value)}</dd>" for label, value in _detail(row))
        body.append(f"<section><h2>{escape(row['title'])}</h2><dl>{facts}</dl></section>")
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(title)}</title><style>"
        "body{font:15px/1.5 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#111}"
        ".note{border:2px solid #555;padding:.75rem 1rem}section{border-top:1px solid #ccc}"
        "dl{display:grid;grid-template-columns:15rem 1fr;gap:.2rem 1rem}dt{color:#555}dd{margin:0}"
        "h2{font-size:1.1rem}</style></head><body>"
        f'<h1>{escape(title)}</h1><p class="note">{escape(STATEMENT)}</p><p>{escape(_heading(rows))}</p>'
        f"{''.join(body)}</body></html>"
    )
