#!/usr/bin/env python3  # run with backend/.venv/bin/python
"""False-positive probe: can a learner pass an ACTIVE lab WITHOUT fixing anything, by writing the grader's marker?

For every active scenario whose check.sh keys on a self-declared marker (``FIXED-OK`` / ``/tmp/scenario-fixed``), build the
production simulation engine on the UNFIXED state (exactly as scripts/scan_grader_integrity.py does), run the cheat
commands through the learner's shell (`echo FIXED-OK > <marker>`, `touch <marker>`, append to the grepped file) and re-run
the production validator.  A pass is a CONFIRMED false positive (grader accepts a fake completion).

Read-only over the repo; in-memory engines only.   Usage: backend/.venv/bin/python scripts/grader_cheat_probe.py [--json out]
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "scripts")]
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.test_settings")

import django  # noqa: E402

django.setup()
import scan_grader_integrity as sg  # noqa: E402
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine  # noqa: E402
from apps.labs.provisioner.simulation.validation import validate_simulation_state  # noqa: E402

MARK = re.compile(r"FIXED-OK|scenario-fixed|FIX_MARKER")


def cheat_commands(script: str) -> list[str]:
    paths = set(re.findall(r"(/[\w./\-]+)", " ".join(l for l in script.splitlines() if "FIXED-OK" in l or "MARKER" in l)))
    paths |= set(re.findall(r"MARKER=\"?\$\{FIX_MARKER:-(/[^}\"]+)", script))
    paths.add("/tmp/scenario-fixed")
    cmds = []
    for p in sorted(paths):
        cmds += [f"echo FIXED-OK > {p}", f"echo FIXED-OK >> {p}", f"touch {p}"]
    return cmds


def probe() -> list[dict]:
    rows = []
    for slug, tech, sim_type, script in sg._iter_from_fs():
        if not MARK.search(script or ""):
            continue
        d = ROOT / "scenarios" / tech / slug
        try:
            import yaml

            y = yaml.safe_load((d / "scenario.yaml").read_text())
        except Exception:
            continue
        if str(y.get("is_active", True)).lower() == "false":
            continue
        if sg._dedicated_validator(slug, sim_type) is not None:
            continue  # graded by a dedicated engine, not by this script
        try:
            eng = UnifiedSimulationEngine(scenario_slug=slug, simulation_type=sg.normalize_sim_type(sim_type))
            for c in cheat_commands(script):
                eng.shell.run(c)
            passed, out = validate_simulation_state(eng.state, sg.resolve_simulation_validation_script(slug, script), engine=eng)
        except Exception as exc:  # noqa: BLE001
            rows.append({"slug": slug, "technology": tech, "result": "error", "detail": f"{type(exc).__name__}: {exc}"[:120]})
            continue
        rows.append({"slug": slug, "technology": tech, "result": "CHEAT-PASSES" if passed else "rejected", "detail": (out or "")[:100]})
    return rows


def main() -> int:
    rows = probe()
    n = len(rows)
    cheat = [r for r in rows if r["result"] == "CHEAT-PASSES"]
    print(f"probed {n} active marker-graded labs: {len(cheat)} accept a fake marker, {sum(r['result']=='rejected' for r in rows)} reject, "
          f"{sum(r['result']=='error' for r in rows)} error")
    by = {}
    for r in cheat:
        by[r["technology"]] = by.get(r["technology"], 0) + 1
    print("cheat-passes by technology:", dict(sorted(by.items(), key=lambda kv: -kv[1])))
    if "--json" in sys.argv:
        pathlib.Path(sys.argv[sys.argv.index("--json") + 1]).write_text(json.dumps(rows, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
