"""Per-task results for the Dell EMC labs (the checklist, guided-step checks and the task panel all read these)."""

from __future__ import annotations

from .dellemc_labs import LABS


def task_titles(slug: str) -> list[str]:
    entry = LABS.get((slug or "").lower())
    return [t[1] for t in entry["tasks"]] if entry else []


def task_results(state: dict, slug: str) -> list[dict] | None:
    """[{id, text, do, done, detail}] in order, or None for a lab without a task list."""
    entry = LABS.get((slug or "").lower())
    if entry is None:
        return None
    out = []
    for tid, outcome, do, pred in entry["tasks"]:
        try:
            done, detail = pred(state)
        except Exception as exc:  # a malformed state must fail the task, never crash the check
            done, detail = False, f"could not evaluate this task ({exc.__class__.__name__})"
        out.append({"id": tid, "text": outcome, "do": do, "done": bool(done), "detail": "" if done else detail})
    return out
