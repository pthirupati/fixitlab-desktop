"""Composed graded labs: each lab is a unique combination of independent faults planted in one engine world.

A `Fault` is one self-contained problem (its own resources), a state predicate for "the work is done", a guard against
collateral damage, the text a learner sees and the reference fix (engine actions a console or CLI user can perform).
`register_all` turns a `{slug: [fault keys]}` map into labs of a `graded_labs.LabSet`: every fault is one task, every
keep-predicate one constraint. `assign` builds that map so that no two labs of a technology share a combination.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from typing import Any, Callable

COSTS = (0, 10, 25, 40, 60)


@dataclass(frozen=True)
class Fault:
    key: str
    topics: tuple            # slug words this fault belongs to
    name: str                # short phrase for the lab title
    symptom: str             # what the ticket reports
    task: str                # what must be true at the end (also the objective)
    setup: Callable          # setup(state): plant the fault
    pred: Callable           # pred(state) -> (ok, why)
    keep: Callable | None    # collateral-damage guard, true on the untouched lab
    look: str                # hint: where to look
    cause: str               # hint: what is wrong
    control: str             # hint: which control changes it
    target: str              # hint: the exact end state
    fix: tuple               # reference solution: ((action, payload) | command line, ...)
    cli: tuple = ()          # the same fix as command lines for the lab terminal, where the control alone is not one


def check(cond: Any, why: str) -> tuple[bool, str]:
    return bool(cond), "" if cond else why


def all_of(*pairs: tuple[Any, str]) -> tuple[bool, str]:
    for cond, why in pairs:
        if not cond:
            return False, why
    return True, ""


def catalogue(faults: list[Fault]) -> dict[str, Fault]:
    out: dict[str, Fault] = {}
    for f in faults:
        if f.key in out:
            raise ValueError(f"duplicate fault {f.key}")
        out[f.key] = f
    return out


# ── text ─────────────────────────────────────────────────────────────────────

def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def topic_label(slug: str) -> str:
    """'academy-aws-012-build-efs-2' -> 'Efs'; 'aws-alb-502-target' -> 'Alb 502 target'."""
    words = slug.split("-")
    if words[0] == "academy":
        words = words[4:]
    elif words[0] in ("aws", "azure", "gcp", "openstack", "terraform"):
        words = words[1:]
    while len(words) > 1 and words[-1].isdigit():
        words = words[:-1]
    return _cap(" ".join(words))


def title(slug: str, faults: list[Fault]) -> str:
    names = [f.name for f in faults]
    return f"{topic_label(slug)}: {', '.join(names[:-1])} and {names[-1]}"


def ticket(faults: list[Fault]) -> str:
    return " ".join(f.symptom for f in faults)


def command_text(step: Any) -> str:
    if isinstance(step, str):
        return step
    if step[0] == "__cli__":
        return step[1]
    if step[0] == "__edit__":
        return f"In {step[1]}, replace `{step[2]}` with `{step[3]}`"
    if step[0] == "__append__":
        return f"Add to {step[1]}:\n{step[2].strip()}"
    if step[0] == "__new_fip__":
        return f"openstack server add floating ip {step[1]['instance_id']} <the address the previous command printed>"
    if step[0] == "__settle__":
        return "Wait until the instance has stopped"
    action, payload = step
    args = ", ".join(f"{k}={v!r}" for k, v in payload.items())
    return f"{action}({args})"


def sentence(control: str) -> str:
    """A control as a sentence; a bare command stem ("openstack volume set --size") is marked as one."""
    if control.startswith("openstack "):
        return f"Use `{control}`."
    return control if control.endswith(".") else f"{control}."


def _steps(f: Fault) -> str:
    """One fault of the walkthrough. Commands stand on lines of their own, never inside the prose."""
    if not f.cli:
        return f"{f.name}: {f.control} {f.target}"
    typed = "".join(f"\n   `{c}`" for c in f.cli)
    return f"{f.name}:{typed}\n   Done when: {f.target}"


def _explained(f: Fault) -> str:
    if not f.cli:
        return f"{f.cause} {f.control} {f.target}"
    return f"{f.cause}\n```\n" + "\n".join(f.cli) + f"\n```\nDone when: {f.target}"


def texts(slug: str, faults: list[Fault]) -> dict:
    """Everything scenario.yaml says about one composed lab."""
    n = len(faults)
    hints = [
        "Where to look. " + " ".join(f"({i}) {f.look}" for i, f in enumerate(faults, 1)),
        "What is wrong. " + " ".join(f"({i}) {f.cause}" for i, f in enumerate(faults, 1)),
        "Which control changes it. " + " ".join(f"({i}) {sentence(f.control) if f.cli else f.control}" for i, f in enumerate(faults, 1)),
        "Target state. " + " ".join(f"({i}) {f.target}" for i, f in enumerate(faults, 1)),
        "Full walkthrough:\n" + "\n".join(f"{i}. {_steps(f)}" for i, f in enumerate(faults, 1)),
    ]
    solution = " ".join(f"{_cap(f.name)}: " + (f"{'; '.join(f.cli)}." if f.cli else f"{f.control} {f.target}") for f in faults)
    return {
        "title": title(slug, faults),
        "ticket": ticket(faults),
        "summary": f"Fix {n} problems: " + "; ".join(f.name for f in faults) + ".",
        "tasks": [{"id": f.key, "text": f.task, "do": sentence(f.control) if f.cli else f.control} for f in faults],
        "hints": [{"order": i + 1, "cost": c, "content": h} for i, (c, h) in enumerate(zip(COSTS, hints))],
        "solution": solution,
        "explanation": "\n".join(f"{i}. {_explained(f)}" for i, f in enumerate(faults, 1)),
    }


# ── registry ─────────────────────────────────────────────────────────────────

def register_all(labset, faults: dict[str, Fault], mapping: dict[str, list[str]], reset: Callable,
                 limitations: list[str], finish: Callable | None = None) -> None:
    for slug, keys in mapping.items():
        picked = [faults[k] for k in keys]

        def setup(state, picked=picked):
            reset(state)
            for f in picked:
                f.setup(state)
            if finish:
                finish(state)

        labset.register(slug, title=title(slug, picked), ticket=ticket(picked), setup=setup,
                        tasks=[(f.key, f.task, f.control, f.pred) for f in picked],
                        constraints=[f.keep for f in picked if f.keep], limitations=limitations)


# ── assignment ───────────────────────────────────────────────────────────────

def _matches(fault: Fault, slug: str) -> bool:
    return any(re.search(rf"(^|-){re.escape(t)}(-|$)", slug) for t in fault.topics)


def assign(labs: list[tuple[str, str]], faults: dict[str, Fault], existing: dict[str, list[str]] | None = None,
           clash: tuple = ()) -> dict[str, list[str]]:
    """`labs` is [(slug, difficulty)]. Keeps `existing` entries; gives every other slug an unused combination of 3 faults,
    led by a fault that matches the slug's topic. Least-used faults come first."""
    out = {s: k for s, k in (existing or {}).items() if all(x in faults for x in k) and any(faults[x].keep for x in k)}
    used = {frozenset(k) for k in out.values()}
    load = {k: 0 for k in faults}
    for keys in out.values():
        for k in keys:
            load[k] += 1
    order = list(faults)
    clashes = [frozenset(c) for c in clash]
    for slug, _difficulty in sorted(labs):
        if slug in out:
            continue
        lead = [k for k in order if _matches(faults[k], slug)] or order
        best = None
        for first in sorted(lead, key=lambda k: (load[k], order.index(k))):
            partners = sorted((k for k in order if k != first), key=lambda k: (load[k], (order.index(k) - order.index(first)) % len(order)))
            for extra in itertools.combinations(partners, 2):
                combo = frozenset((first, *extra))
                guarded = any(faults[k].keep for k in combo)  # every lab has a collateral-damage constraint
                if guarded and combo not in used and not any(c <= combo for c in clashes):
                    best = [first, *extra]
                    break
            if best:
                break
        if best is None:
            raise ValueError(f"{slug}: no unused fault combination left")
        out[slug] = best
        used.add(frozenset(best))
        for k in best:
            load[k] += 1
    return out


def series(slug: str) -> str:
    """'academy-aws-012-build-route53-2' -> 'route53'; '' for a slug outside the academy series."""
    m = re.match(r"academy-[a-z-]+?-\d{3}-[a-z]+-(.+?)(-\d+)?$", slug)
    return m.group(1) if m else ""


def retopic(mapping: dict[str, list[str]], faults: dict[str, Any], topics: dict[str, tuple], clash: tuple = (),
            fits: Callable[[list], bool] | None = None) -> dict[str, list[str]]:
    """Every lab of a series in `topics` gets two of that topic's faults (one when the topic has only one), followed by
    other faults up to its old size (at least two) so no two labs are alike. The topic faults come first: an unrelated later
    fix (a full apply, say) must not be able to finish them. Labs that already teach their topic are left alone.
    `fits(combo)` vetoes combinations; by default every lab needs one collateral-damage guard."""
    out = dict(mapping)
    topical = {k for keys in topics.values() for k in keys}
    general = [k for k in faults if k not in topical] or list(faults)
    clashes = [frozenset(c) for c in clash]
    fits = fits or (lambda combo: any(faults[k].keep for k in combo))
    for topic, keys in topics.items():
        size = min(2, len(keys))
        pairs = list(itertools.combinations(keys, size))
        for i, slug in enumerate(sorted(s for s in out if series(s) == topic)):
            if sum(k in keys for k in out[slug][:size]) == size:
                continue
            used = {frozenset(v) for s, v in out.items() if s != slug}
            want = max(len(out[slug]), 2)
            others = [k for k in out[slug] if k in general] + general[i % len(general):] + general[:i % len(general)] + list(faults)
            others = [k for k in dict.fromkeys(others) if k not in keys]
            # a two-fault lab of a two-fault topic has only one possible set: such a lab grows by one task instead
            combos = ([*pairs[(i + j) % len(pairs)], *extra] for total in (want, want + 1) for j in range(len(pairs))
                      for extra in itertools.combinations(others, total - size))
            found = next((c for c in combos if frozenset(c) not in used and not any(x <= frozenset(c) for x in clashes) and fits(c)), None)
            if found is None:
                raise ValueError(f"{slug}: no unused combination for topic {topic}")
            out[slug] = found
    return out
