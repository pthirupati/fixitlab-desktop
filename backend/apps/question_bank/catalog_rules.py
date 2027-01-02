"""What the catalogue derives from a scenario.yaml when it is seeded (docs/catalog-rules.md).

Applied by ``seed_scenarios`` so that the app, the website and every generator agree without each generator carrying
its own copy of the rule.
"""
from __future__ import annotations

import re

from .step_outcomes import OUTCOMES

# The first objective of a series lab. Its other objectives are lines shared with the sister labs that draw on the same
# faults; this one names the lab's own set. The checklist ticks it when every other objective is ticked.
OWN_PREFIX = "Close this ticket in full: "


def set_of(slug: str) -> tuple[str, int]:
    """('ec2', 11) for 'academy-aws-011-build-ec2-2'; ('', 0) for a slug outside the academy series."""
    match = re.match(r"academy-[a-z-]+?-(\d{3})-[a-z]+-(.+?)(?:-\d+)?$", slug)
    return (match[2], int(match[1])) if match else ("", 0)


def practice_sets(labs: list[tuple[str, str]]) -> dict[str, tuple[str, int, int]]:
    """{slug: (set key, number, size)} for (technology, slug) pairs; a topic with one lab is not a set."""
    groups: dict[str, list[tuple[int, str]]] = {}
    for technology, slug in labs:
        topic, position = set_of(slug)
        if topic:
            groups.setdefault(f"{technology}:{topic}", []).append((position, slug))
    return {slug: (key, number, len(members))
            for key, members in groups.items() if len(members) > 1
            for number, (_, slug) in enumerate(sorted(members), 1)}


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
        return 2  # two seeded faults, whatever the number of criteria that check them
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


# ── per-step outcomes ────────────────────────────────────────────────────────
# Many generators repeat a step's title as its expected result. The same files already say, per fault, where to look,
# what shows the fault and what the repaired state is; the observable outcome of a step is built from those.

def _plain(text) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def repeats_title(step: dict) -> bool:
    return bool(step.get("expected_output")) and _plain(step["expected_output"]) == _plain(step.get("title"))


def _numbered(hint: str) -> list[str]:
    """The items of "... (1) first (2) second"; an empty list when the numbering is not 1, 2, 3 ..."""
    parts = re.split(r"(?:^|\s)\((\d)\) ", str(hint))
    if [int(n) for n in parts[1::2]] != list(range(1, len(parts) // 2 + 1)):
        return []
    return [p.strip() for p in parts[2::2]]


def _hint_items(hints: list[str], lead: str, count: int) -> list[str]:
    for text in hints:
        if text.startswith(lead):
            items = _numbered(text)
            return items if len(items) == count else []
    return []


def _linux_looks(slug: str) -> list[str]:
    """For each task of a composed Linux ticket, the command its fault says shows the state."""
    from apps.labs.linux_practice_labs import PRACTICE
    return list(getattr(PRACTICE.get(slug), "task_looks", []))


def _outcomes(data: dict, steps: list[dict]) -> list[str] | None:
    family = str(data.get("graded_family") or "")
    hints = [str(h.get("content") or "") for h in data.get("hints") or [] if isinstance(h, dict)]
    count = len(steps)

    targets = _hint_items(hints, "Target state.", count)
    where = _hint_items(hints, "Where to look.", count)
    if targets and where:
        return [f"{target.rstrip('.')}. Look in {place.rstrip('.')}." for target, place in zip(targets, where)]

    shown = _hint_items(hints, "What shows each one:", count)
    found = [re.match(r"(.+?):\s*(`.+`)\.?$", item, re.S) for item in shown]
    if found and all(found):
        if family in ("nmap_practice", "wireshark_practice"):
            return [f"{m[2]} shows {m[1]}, and your finding for it is recorded." for m in found]
        return [f"{m[2]} no longer shows {m[1]}." for m in found]

    if family == "practice_dso_labs" and hints:
        tool = re.match(r"Run (`[^`]+`) in the workbench console", hints[0])
        edits = [re.match(r"Edit ([^:]+): (.+?)\. Press Check", str(s.get("instruction") or "")) for s in steps]
        if tool and all(edits):
            return [f"{tool[1]} reports nothing more about {m[2]} in {m[1]}." for m in edits]

    if family == "shell_practice":
        contracts = dict(o.split(": ", 1) for o in data.get("objectives") or [] if isinstance(o, str) and ": " in o)
        names = [re.match(r"`([^`]+)`", str(s.get("title") or "")) for s in steps]
        if all(m and m[1] in contracts for m in names):
            return [f"Run `{m[1]}` with spaces, empty values and a failing helper: {contracts[m[1]].rstrip('.')}." for m in names]

    if family == "practice_java_labs":
        return [f"`review` in the console no longer lists: {str(s.get('title')).rstrip('.')}." for s in steps]

    if family == "linux_practice":
        looks = _linux_looks(str(data.get("slug") or ""))
        if len(looks) == count:
            return [f"Look again with {look.rstrip('.')}. It now shows: {str(s.get('title')).rstrip('.')}." if look else ""
                    for look, s in zip(looks, steps)]
    return None


def guided_mode(data: dict) -> dict:
    """The authored guided steps, with an observable outcome where a step only repeated its title."""
    guided = data.get("guided_mode") if isinstance(data.get("guided_mode"), dict) else {}
    if guided.get("authored") is not True:
        return {}
    steps = [s for s in guided.get("steps") or [] if isinstance(s, dict)]
    if not any(map(repeats_title, steps)):
        return guided
    written = OUTCOMES.get(str(data.get("slug") or ""), {})
    derived = _outcomes(data, steps) or [""] * len(steps)
    outcomes = [written.get(str(s.get("task"))) or new for s, new in zip(steps, derived)]
    return {**guided, "steps": [{**s, "expected_output": new} if new and repeats_title(s) else s for s, new in zip(steps, outcomes)]}
