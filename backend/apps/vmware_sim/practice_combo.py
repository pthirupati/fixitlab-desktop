"""Compose graded labs from independent fault modules.

A technology declares a pool of `Fault`s. Each one plants a single real fault in its own corner of the environment,
reads the live state to decide whether it has been repaired, and carries its reference fix and learner text. A lab is a
unique combination of two or three faults that do not touch the same resource; `assign` picks the combinations (the
result is written to a `practice_*_map.py` module by the authoring script) and `register` adds them to a `LabSet`.
"""

from __future__ import annotations

import hashlib
import itertools
from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class Fault:
    key: str
    short: str                      # title fragment, lower case: "PC with the wrong default gateway"
    symptom: str                    # ticket sentence the learner sees
    task: str                       # what must be true
    look: str                       # where to look (hint 1-2)
    cause: str                      # what kind of thing is wrong (hint 3-4)
    fix: Any                        # reference solution steps, in the format the technology's driver takes
    solution: str                   # the same, readable
    why: str                        # explanation of the underlying idea
    seed: Callable[[dict], None]
    pred: Callable[[dict], "tuple[bool, str]"]
    keep: Callable[[dict], "tuple[bool, str]"] | None = None
    topics: tuple = ()
    res: tuple = ()                 # resources this fault owns: two faults sharing one are never combined
    diag: str = ""                  # a concrete command or screen that shows the fault (hint 2)


def _rank(slug: str, keys: tuple) -> int:
    return int(hashlib.sha256(f"{slug}|{'|'.join(keys)}".encode()).hexdigest()[:12], 16)


def assign(labs: list[tuple[str, tuple, int]], pool: dict[str, Fault], existing: dict[str, list[str]] | None = None) -> dict[str, list[str]]:
    """labs = [(slug, topics, how_many)]. Every lab gets a combination no other lab has, preferring faults of its own topic and
    spreading the pool evenly. Entries already in `existing` are kept."""
    out = {s: list(k) for s, k in (existing or {}).items() if all(x in pool for x in k)}
    usage = {k: 0 for k in pool}
    taken = set()
    for keys in out.values():
        taken.add(frozenset(keys))
        for k in keys:
            usage[k] += 1
    combos: dict[int, list] = {}
    for slug, topics, n in sorted(labs):
        if slug in out:
            continue
        if n not in combos:
            combos[n] = [c for c in itertools.combinations(sorted(pool), n)
                         if len({r for k in c for r in pool[k].res}) == sum(len(pool[k].res) for k in c)]
        best, best_score = None, None
        for c in combos[n]:
            if frozenset(c) in taken:
                continue
            hit = 0 if (not topics or any(set(pool[k].topics) & set(topics) for k in c)) else 1
            score = (hit, sum(usage[k] for k in c), _rank(slug, c))
            if best_score is None or score < best_score:
                best, best_score = c, score
        if best is None:
            raise RuntimeError(f"{slug}: the pool is too small for a unique combination")
        order = sorted(best, key=lambda k: (not (set(pool[k].topics) & set(topics)), _rank(slug, (k,))))
        out[slug] = list(order)
        taken.add(frozenset(best))
        for k in best:
            usage[k] += 1
    return dict(sorted(out.items()))


def join_short(mods: list[Fault]) -> str:
    parts = [m.short for m in mods]
    text = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return text[0].upper() + text[1:]


def title_for(mods: list[Fault]) -> str:
    return join_short(mods)


def ticket_for(mods: list[Fault]) -> str:
    return (f"{len(mods)} problems have been reported. "
            + " ".join(f"({i}) {m.symptom}" for i, m in enumerate(mods, 1))
            + " Fix all of them without breaking or loosening anything that works today.")


def register(labset, pool: dict[str, Fault], mapping: dict[str, list[str]], *, base: Callable[[dict], None],
             finish: Callable[[dict, list], None], base_keep: Callable[[dict], "tuple[bool, str]"] | None = None,
             limitations: list[str] | None = None) -> None:
    for slug, keys in mapping.items():
        mods = [pool[k] for k in keys]

        def setup(state: dict, mods=mods) -> None:
            base(state)
            for m in mods:
                m.seed(state)
            finish(state, mods)

        labset.register(slug, title=title_for(mods), ticket=ticket_for(mods), setup=setup,
                        tasks=[(m.key, m.task, m.look, m.pred) for m in mods],
                        constraints=([base_keep] if base_keep else []) + [m.keep for m in mods if m.keep],
                        limitations=limitations)


def reference(pool: dict[str, Fault], keys: list[str]) -> list:
    return [step for k in keys for step in pool[k].fix]
