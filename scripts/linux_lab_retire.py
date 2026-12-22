#!/usr/bin/env python3  # run with backend/.venv/bin/python
"""Retire the Linux-family scenarios whose grader does not check what the lab says.

Rule (see scripts/linux_lab_audit.py): an ACTIVE scenario of rhel-linux / linux / shell-script is retired when its primary
audit verdict is anything but `sound`, i.e. when
  * its check.sh probes a different subject than the lab's title/objectives (mismatch),
  * it can be passed by a marker file / planted sentinel (marker),
  * it passes on an untouched session (untouched),
  * the simulated validation can never pass (dead),
  * it is a coding lab whose hidden tests are vacuous or in the wrong language (vacuous).
Retirement appends `is_active: false` and a `retired_reason:` line; all content stays.  Graded registry labs (lx-*, sh-*)
and `sound` scenarios are never touched.

    backend/.venv/bin/python scripts/linux_lab_retire.py --dry-run
    backend/.venv/bin/python scripts/linux_lab_retire.py
"""
from __future__ import annotations

import argparse
import pathlib
import sys
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

REASONS = {
    "mismatch": "Grader probes {subj} but the lab is about {topic}; it cannot tell whether the lab's own fault was fixed. "
                "Replaced by the state-graded lx-* / sh-* labs (see docs/implementation-progress.md).",
    "marker": "Graded by a planted marker/sentinel file, so it can be passed without doing the work. "
              "Replaced by the state-graded lx-* / sh-* labs (see docs/implementation-progress.md).",
    "untouched": "The check passes on an untouched session (fail-open). Replaced by the state-graded lx-* / sh-* labs "
                 "(see docs/implementation-progress.md).",
    "dead": "No check the training shell understands can ever pass for this lab (unsolvable as shipped). "
            "Replaced by the state-graded lx-* / sh-* labs (see docs/implementation-progress.md).",
    "vacuous": "Coding lab whose hidden tests are vacuous (assert(true)) and written in {lang} for a shell-scripting technology; "
               "replaced by the sh-* labs that run the learner's bash script against hidden inputs "
               "(see docs/implementation-progress.md).",
}


def reason_for(row: dict) -> str:
    v = row["verdict"]
    return REASONS[v].format(subj=", ".join(row.get("grader_things", [])[:2]) or "an unrelated service or file",
                             topic=", ".join(row.get("topics", [])[:2]) or row["title"], lang=row.get("lang", "JavaScript"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    import linux_lab_audit as audit
    rows = audit.audit(list(audit.TECHS), run_sim=True, workers=6)
    counts: Counter = Counter()
    for r in rows:
        key = (r["tech"], r["verdict"])
        counts[key] += 1
        if r["verdict"] in ("sound", "registry"):
            continue
        path = ROOT / "scenarios" / r["tech"] / r["slug"] / "scenario.yaml"
        text = path.read_text(encoding="utf-8")
        if "\nis_active: false" in text:
            continue
        if not text.endswith("\n"):
            text += "\n"
        line = reason_for(r).replace("'", "''")
        if not a.dry_run:
            path.write_text(text + "is_active: false\nretired_reason: '" + line + "'\n", encoding="utf-8")
    for tech in audit.TECHS:
        kept = counts[(tech, "sound")]
        reg = counts[(tech, "registry")]
        retired = sum(v for (t, verdict), v in counts.items() if t == tech and verdict not in ("sound", "registry"))
        detail = {verdict: v for (t, verdict), v in counts.items() if t == tech and verdict not in ("sound", "registry")}
        print(f"{tech:<12} kept(sound)={kept:<4} new graded labs={reg:<3} retired={retired:<4} {detail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
