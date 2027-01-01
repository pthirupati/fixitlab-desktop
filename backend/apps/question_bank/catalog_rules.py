"""What the catalogue derives from a scenario.yaml when it is seeded (docs/catalog-rules.md).

Applied by ``seed_scenarios`` so that the app, the website and every generator agree without each generator carrying
its own copy of the rule.
"""
from __future__ import annotations

# The first objective of a series lab. Its other objectives are lines shared with the sister labs that draw on the same
# faults; this one names the lab's own set. The checklist ticks it when every other objective is ticked.
OWN_PREFIX = "Close this ticket in full: "


def is_series_lab(data: dict) -> bool:
    slug = str(data.get("slug") or "")
    return slug.startswith("academy-") or slug.startswith("ai-ml-lab-")


def objectives(data: dict) -> list:
    own = data.get("objectives") or []
    title = str(data.get("title") or "").strip().rstrip(".")
    if not (is_series_lab(data) and title and isinstance(own, list) and own):
        return own
    return [f"{OWN_PREFIX}{title}.", *own]


def problems(data: dict) -> int:
    """How many separate problems the lab grades (each must be found and fixed on its own)."""
    family = str(data.get("graded_family") or "")
    tasks = len(data.get("tasks") or [])
    if family == "practice_composite":
        return max(2, tasks)  # two seeded faults, whatever the number of criteria that check them
    if family in ("linux_practice", "shell_practice"):
        return 3  # three seeded faults, each checked by one or more steps
    steps = (data.get("guided_mode") or {}).get("steps") or []
    checked = len([s for s in steps if isinstance(s, dict) and s.get("task")])
    if checked:
        return checked
    if tasks > 1:
        return tasks
    if family.endswith(("practice", "practice_labs")):
        return max(1, len(data.get("objectives") or []))
    return 1


def difficulty(data: dict) -> str:
    """The rating of docs/catalog-rules.md; a lab the rules do not cover keeps its author's rating."""
    rated = data.get("difficulty", "easy")
    if not is_series_lab(data) or rated == "expert":
        return rated
    count = problems(data)
    learn = data.get("category") == "Learn" or "-learn-" in str(data.get("slug") or "")
    if learn:
        level = 0 if count <= 3 else 1
    elif count >= 4:
        level = 2
    elif count >= 2:
        level = 1
    else:
        return rated  # one exercise: how hard it is to solve is the author's judgement
    if data.get("graded_family") == "crosstech":
        level += 1  # the fault has to be followed across two systems
    return ("easy", "medium", "hard")[min(level, 2)]
