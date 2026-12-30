"""Compose one container-group graded lab out of independent faults.

A technology module defines a pool of `Fault`s, each owning its own objects in the simulated environment so that any
set of them can be planted together. `plan()` gives every lab slug its own combination; the authoring script writes the
result to a `practice_<tech>_plan.py` file so it stays stable.
"""

from __future__ import annotations

import hashlib
import itertools
from dataclasses import dataclass, field
from typing import Callable

from .practice_kit import series


@dataclass(frozen=True)
class Fault:
    key: str
    title: str                       # short phrase used in the lab title
    topics: tuple                    # academy topics / categories it suits
    setup: Callable
    task: str                        # checklist line
    hint: str                        # "how to" text shown with the task
    check: Callable                  # pred(state) -> (bool, why)
    symptom: str                     # what the ticket reports
    look: str                        # hint: where to look
    cause: str                       # hint: what is wrong
    fix: tuple                       # reference steps (commands or ("edit", path, text))
    objective: str
    learn: str
    slots: tuple = ()                # two faults sharing a slot cannot be combined
    keep: tuple = field(default=())  # collateral-damage predicates


def _h(*parts) -> int:
    return int(hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:8], 16)


def plan(labs: list[tuple[str, str, str]], faults: list[Fault]) -> dict[str, list[str]]:
    """labs = [(slug, topic, difficulty)] -> {slug: [fault keys]}; no two labs get the same set."""
    used_sets: set = set()
    count = {f.key: 0 for f in faults}
    out: dict[str, list[str]] = {}
    for slug, topic, difficulty in sorted(labs):
        size = 3                                             # the house standard: a graded lab has three or more tasks
        best = None
        for combo in itertools.combinations(faults, size):
            keys = frozenset(f.key for f in combo)
            slots = [s for f in combo for s in f.slots]
            if keys in used_sets or len(slots) != len(set(slots)):
                continue
            on_topic = min(sum(1 for f in combo if topic in f.topics), size - 1)
            rank = (-on_topic, sum(count[k] for k in keys), max(count[k] for k in keys), _h(slug, *sorted(keys)))
            if best is None or rank < best[0]:
                best = (rank, combo)
        if best is None:
            raise ValueError(f"{slug}: no unused fault combination left")
        combo = sorted(best[1], key=lambda f: (topic not in f.topics, _h(slug, f.key)))
        used_sets.add(frozenset(f.key for f in combo))
        for f in combo:
            count[f.key] += 1
        out[slug] = [f.key for f in combo]
    return out


def retopic(current: dict[str, list[str]], faults: list[Fault], topics: dict[str, tuple]) -> dict[str, list[str]]:
    """A lab of an academy series in `topics` plants two of that topic's faults (one when there is only one); other labs keep theirs.
    A lab outside the academy series is listed in `topics` under its own slug."""
    out = {s: list(v) for s, v in current.items()}
    used = {frozenset(v) for v in out.values()}
    count = {f.key: 0 for f in faults}
    for keys in out.values():
        for k in keys:
            count[k] += 1
    for slug in sorted(out):
        keys = topics.get(series(slug) or slug)
        if not keys or sum(k in keys for k in out[slug]) >= min(2, len(keys)):
            continue
        need, old, best = min(2, len(keys)), set(out[slug]), None
        for combo in itertools.combinations(faults, 3):
            names = frozenset(f.key for f in combo)
            slots = [s for f in combo for s in f.slots]
            if names in used or len(slots) != len(set(slots)) or len(names & set(keys)) < need:
                continue
            rank = (sum(count[k] for k in names), -len(names & old), _h(slug, *sorted(names)))
            if best is None or rank < best[0]:
                best = (rank, combo)
        if best is None:
            raise ValueError(f"{slug}: no unused fault combination left for its topic")
        new = [f.key for f in sorted(best[1], key=lambda f: (f.key not in keys, _h(slug, f.key)))]
        for k in out[slug]:
            count[k] -= 1
        for k in new:
            count[k] += 1
        used.add(frozenset(new))
        out[slug] = new
    return out


def title_of(prefix: str, faults: list[Fault]) -> str:
    names = [f.title for f in faults]
    body = names[0] + " and " + names[1] if len(names) == 2 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"{prefix}: {body}"


def ticket_of(faults: list[Fault], scope: str) -> str:
    lines = " ".join(f"({i}) {f.symptom}" for i, f in enumerate(faults, 1))
    return f"{scope} {len(faults)} separate problems were reported. {lines}"


def tasks_of(faults: list[Fault]) -> list[tuple]:
    return [(f.key, f.task, f.hint, f.check) for f in faults]


def constraints_of(faults: list[Fault]) -> list:
    return [p for f in faults for p in f.keep]


def step_text(step) -> str:
    if isinstance(step, str):
        return step
    if step[0] == "edit":
        return f"Edit {step[1]} so that it reads:\n{step[2].rstrip()}"
    return " ".join(str(x) for x in step[1:])


def hints_of(faults: list[Fault]) -> list[tuple[int, str]]:
    """Five progressive hints. Each one covers every fault of the lab, so no two labs share a hint."""
    def numbered(texts):
        return " ".join(f"({i}) {t}" for i, t in enumerate(texts, 1))
    return [
        (0, f"Treat the {len(faults)} reports separately and inspect before changing anything. {numbered(f.look for f in faults)}"),
        (10, f"What is wrong underneath: {numbered(f.cause for f in faults)}"),
        (25, f"How to approach each repair: {numbered(f.hint for f in faults)}"),
        (40, f"What has to be true when you finish: {numbered(f.task + '.' for f in faults)}"),
        (60, "Full solution:\n" + "\n".join(step_text(s) for f in faults for s in f.fix)),
    ]


def solution_of(faults: list[Fault]) -> str:
    return "\n".join(step_text(s) for f in faults for s in f.fix)


def explanation_of(faults: list[Fault]) -> str:
    return "\n\n".join(f"{i}. {f.task}. Cause: {f.cause}\n" + "\n".join(step_text(s) for s in f.fix) for i, f in enumerate(faults, 1))


def objectives_of(faults: list[Fault]) -> list[str]:
    out = [f.objective for f in faults]
    if len(out) < 3:
        out.append("Repair only what is broken and leave the healthy workloads as they are")
    return out
