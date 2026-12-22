#!/usr/bin/env python3  # run with backend/.venv/bin/python
"""Retire the GPU / AI-infrastructure scenarios the audit (scripts/gpu_lab_audit.py) finds not sound.

Rule: every ACTIVE scenario in scenarios/gpu and scenarios/ai-infra whose verdict is not `sound` gets `is_active: false` and a
`retired_reason:` appended (content is kept; nothing is deleted). Verdicts: marker (passes after `echo FIXED-OK >> file`),
mismatch (the grader ignores the title), untouched, dead, and duplicate (same title and grader as an earlier lab). The rebuilt
gn-* and inf-* labs are never touched. Idempotent. Usage: gpu_lab_retire.py [--dry-run]
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import gpu_lab_audit as audit  # noqa: E402

REASONS = {
    "marker": "Graded only by a planted FIXED-OK marker string: the check passes after `echo FIXED-OK >> <file>` with no diagnosis and no fix; replaced by the engine-graded gn-* (GPU) and inf-* (AI infrastructure) labs, see docs/implementation-progress.md",
    "mismatch": "Template clone whose grader ignores the lab's title (it tests one fixed fault that is not what the title names); replaced by the engine-graded gn-* (GPU) and inf-* (AI infrastructure) labs, see docs/implementation-progress.md",
    "untouched": "The grader passes on an untouched environment; replaced by the engine-graded gn-* (GPU) and inf-* (AI infrastructure) labs, see docs/implementation-progress.md",
    "dead": "The grader cannot pass at all (no validation the environment understands); replaced by the engine-graded gn-* and inf-* labs, see docs/implementation-progress.md",
    "duplicate": "Exact duplicate (same title, same grader) of another lab that is kept; see docs/implementation-progress.md",
}


def main() -> int:
    dry = "--dry-run" in sys.argv
    rows = audit.audit(list(audit.TECHS), include_retired=False, workers=4)
    n = 0
    counts: dict = {}
    for r in rows:
        if r["verdict"] == "sound" or not r["active"]:
            continue
        path = ROOT / "scenarios" / r["tech"] / r["slug"] / "scenario.yaml"
        # the directory name can differ from the slug
        if not path.exists():
            cands = [p for p in (ROOT / "scenarios" / r["tech"]).glob("*/scenario.yaml") if f"slug: {r['slug']}\n" in p.read_text(encoding="utf-8")]
            if not cands:
                print("not found:", r["slug"])
                continue
            path = cands[0]
        text = path.read_text(encoding="utf-8")
        if "\nis_active: false" in text:
            continue
        counts[(r["tech"], r["verdict"])] = counts.get((r["tech"], r["verdict"]), 0) + 1
        n += 1
        if not dry:
            line = yaml.safe_dump({"retired_reason": REASONS[r["verdict"]]}, width=100000, allow_unicode=True)
            path.write_text(text.rstrip("\n") + "\nis_active: false\n" + line, encoding="utf-8")
    print(("would retire" if dry else "retired"), n)
    for k, v in sorted(counts.items()):
        print("  ", k, v)
    return 0


if __name__ == "__main__":
    sys.exit(main())
