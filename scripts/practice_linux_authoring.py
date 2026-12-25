#!/usr/bin/env python3  # run with backend/.venv/bin/python
"""Write scenario.yaml + check.sh for the graded linux / rhel-linux / shell-script practice tickets.

Text, tasks and hints come from the lab registry (`backend/apps/labs/linux_practice_labs.py`), so what the learner reads
is what the grader checks.  Rerunning changes nothing.

    backend/.venv/bin/python scripts/practice_linux_authoring.py            # all
    backend/.venv/bin/python scripts/practice_linux_authoring.py <slug> ...
"""
from __future__ import annotations

import os
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "scripts"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")
FAMILY = "linux_practice"
KEEP = ("category", "cross_technology")


def main(only: set | None = None) -> int:
    import django
    django.setup()
    from linux_lab_authoring import build, clean, stub
    from apps.labs.linux_practice_labs import PRACTICE

    dirs = {}
    for tech in ("linux", "rhel-linux", "shell-script"):
        for path in sorted((ROOT / "scenarios" / tech).glob("*/scenario.yaml")):
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            dirs[data.get("slug")] = (path.parent, data)
    wrote = 0
    for slug, lab in PRACTICE.items():
        if only and slug not in only:
            continue
        directory, old = dirs[slug]
        family = "shell_practice" if lab.tech == "shell-script" else FAMILY
        if not (old.get("is_active") is False or old.get("graded_family") == family):
            raise SystemExit(f"{slug}: not a practice lab, refusing to overwrite")
        d = build(lab)
        for key in KEEP:
            if key in old:
                d[key] = old[key]
        d["graded_family"] = family
        d["solution_explanation"] = clean(lab.solution)
        target = ROOT / "scenarios" / lab.tech / slug
        if directory != target:
            directory.rename(target)
        text = yaml.safe_dump(d, sort_keys=False, allow_unicode=True, width=110)
        files = {"scenario.yaml": text, "check.sh": stub(lab)}
        for name, body in files.items():
            f = target / name
            if not f.exists() or f.read_text(encoding="utf-8") != body:
                f.write_text(body, encoding="utf-8")
                wrote += 1
        (target / "check.sh").chmod(0o755)
    print("files written:", wrote)
    return 0


if __name__ == "__main__":
    sys.exit(main(set(sys.argv[1:]) or None))
