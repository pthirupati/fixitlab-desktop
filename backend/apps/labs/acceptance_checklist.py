"""Acceptance-criteria live checklist (audit X7c).

Until §G per-objective assertions exist, the checklist is all-or-nothing on
overall validation pass, with a keyword heuristic that can tick individual
objectives when the validator output clearly mentions them.
"""

from __future__ import annotations

import re
from typing import Any

from apps.question_bank.catalog_rules import OWN_PREFIX


def build_acceptance_checklist(
    objectives: Any,
    *,
    passed: bool = False,
    output: str = "",
    results: list[dict] | None = None,
) -> list[dict]:
    """Return ``[{id, text, done}]`` for the learner-facing live checklist.

    ``results`` carries REAL per-objective assertions from a simulator that publishes them (the NetApp labs):
    when present and aligned with the objectives, each item is ticked from its own assertion — never from the
    all-or-nothing flag or the keyword heuristic — and failed items carry a ``detail`` saying what is missing.
    """
    if objectives is None:
        items: list[Any] = []
    elif isinstance(objectives, str):
        items = [line.strip() for line in objectives.splitlines() if line.strip()]
    elif isinstance(objectives, list):
        items = objectives
    else:
        items = [objectives]

    out_l = (output or "").lower()
    checklist = []
    aligned = bool(results) and len(results) == len([o for o in items if str(o.get("text") if isinstance(o, dict) else o).strip()])
    for i, obj in enumerate(items):
        if isinstance(obj, dict):
            text = str(obj.get("text") or obj.get("title") or obj.get("objective") or obj)
        else:
            text = str(obj)
        text = text.strip()
        if not text:
            continue
        if aligned:
            r = results[len(checklist)]
            entry = {"id": f"obj-{i}", "text": text, "done": bool(r.get("done"))}
            if not entry["done"] and r.get("detail"):
                entry["detail"] = r["detail"]
            checklist.append(entry)
            continue
        done = bool(passed)
        # A series lab's own objective names all its faults: one of them in the output proves nothing about the set.
        if not done and out_l and not text.startswith(OWN_PREFIX):
            # Heuristic: tick when ≥2 distinctive tokens from the objective appear.
            tokens = [
                t for t in re.findall(r"[a-z0-9]{4,}", text.lower())
                if t not in {"must", "should", "ensure", "verify", "check", "that", "with", "from", "this"}
            ]
            hits = sum(1 for t in tokens[:8] if t in out_l)
            if tokens and hits >= min(2, len(tokens)):
                done = True
        checklist.append({"id": f"obj-{i}", "text": text, "done": done})
    return checklist
