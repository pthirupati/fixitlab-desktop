#!/usr/bin/env python3
"""Replace explanation prose in ``solution.commands_run`` of the registry labs with their commands (LB-05).

Only the ``commands_run`` list is rewritten; every other line of each scenario.yaml is left as it is. Needs Django.

    backend/.venv/bin/python scripts/fix_prose_solutions.py          # rewrite
    backend/.venv/bin/python scripts/fix_prose_solutions.py --check  # list what would change, exit 1 if anything would

What a learner is shown does not depend on this: it is built from the registry at reveal time
(``apps.labs.shown_solution``).
"""
from __future__ import annotations

import os
import pathlib
import re
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

# the key and its list items with their continuation lines
_BLOCK = re.compile(r"^  commands_run:\n(?:  - .*\n(?:(?:    .*)?\n)*?(?=  - |  \S|\S|\Z))+", re.M)


def rewritten(text: str, lines: list[str]) -> str:
    block = yaml.safe_dump({"commands_run": lines}, allow_unicode=True, width=110)
    block = "".join(f"  {row}\n" if row else "\n" for row in block.rstrip("\n").split("\n"))
    return _BLOCK.sub(lambda _m: block, text, count=1)


def main(check: bool) -> int:
    import django
    django.setup()
    from apps.labs.provisioner.simulation.linux_labs import LABS
    from apps.labs.shown_solution import fix_lines

    changed = 0
    for slug, lab in LABS.items():
        path = ROOT / "scenarios" / lab.tech / slug / "scenario.yaml"
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        lines = fix_lines(lab)[0]
        if not lines or (yaml.safe_load(text).get("solution") or {}).get("commands_run") == lines:
            continue
        new = rewritten(text, lines)
        if (yaml.safe_load(new).get("solution") or {}).get("commands_run") != lines:
            print("could not rewrite", path.relative_to(ROOT))
            return 2
        changed += 1
        print(path.relative_to(ROOT))
        if not check:
            path.write_text(new, encoding="utf-8")
    print(f"{changed} file(s) {'need' if check else 'had'} new commands")
    return 1 if check and changed else 0


if __name__ == "__main__":
    sys.exit(main("--check" in sys.argv[1:]))
