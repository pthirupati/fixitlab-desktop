"""Lab quality gate (2026-10-26): static findings may only shrink, and no active lab can be passed by forging a marker.

The inventory (`scripts/lab_inventory.py`) is the canonical per-lab record; ``docs/lab-inventory/baseline-flagged.txt`` freezes
the ids that already carried a static finding when the gate was introduced.  A NEW active lab must be clean; fixing a baseline lab
requires deleting its line (this test fails on stale lines), so the list can only shrink.  A static pass is NOT validation: see
docs/lab-inventory/summary.md for what has actually been executed.
"""

from __future__ import annotations

import sys
from pathlib import Path

from django.test import SimpleTestCase

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import lab_inventory as inv  # noqa: E402

_CACHE: dict = {}


def _recs() -> list[dict]:
    if "recs" not in _CACHE:
        _CACHE["recs"] = inv.load(None)
    return _CACHE["recs"]


class LabInventoryGateTest(SimpleTestCase):
    def test_every_scenario_directory_has_a_definition(self):
        self.assertEqual([r["id"] for r in _recs() if "orphan-dir" in r["flags"]], [])

    def test_ids_are_unique(self):
        ids = [r["id"] for r in _recs()]
        self.assertEqual(len(ids), len(set(ids)))
        active_slugs = [(r["technology"], r["slug"]) for r in _recs() if r.get("active")]
        self.assertEqual(len(active_slugs), len(set(active_slugs)))

    def test_retired_labs_say_why(self):
        self.assertEqual([r["id"] for r in _recs() if "retired-no-reason" in r["flags"]], [])

    def test_no_new_active_lab_has_a_static_finding(self):
        bad = inv.gate_violations(_recs())
        self.assertEqual(bad, [], f"{len(bad)} active labs fail the static quality gate (hints grounded in the real fault, "
                                  f"specific solution, matching slug/technology, 3+ ordered hints): {bad[:10]}")

    def test_baseline_is_not_stale(self):
        by_id = {r["id"]: r for r in _recs()}
        stale = []
        for i in inv.BASELINE.read_text().split():
            r = by_id.get(i)
            if r is None or not r.get("active") or not (set(r["flags"]) & set(inv.STATIC_GATE_FLAGS)):
                stale.append(i)
        self.assertEqual(stale, [], "labs fixed or retired: delete these lines from docs/lab-inventory/baseline-flagged.txt "
                                    f"(regenerate with --write-baseline): {stale[:10]}")

    def test_static_flag_counts_do_not_grow(self):
        """Ceilings are the 2026-10-26 measurements over active labs (denominator 2202)."""
        counts: dict[str, int] = {}
        for r in _recs():
            if r.get("active"):
                for f in r["flags"]:
                    counts[f] = counts.get(f, 0) + 1
        for flag, ceiling in {"templated-hints": 1592, "hints-ungrounded": 1378, "generic-solution": 347, "no-grader": 175,
                              "slug-mismatch": 146, "no-solution": 30, "technology-mismatch": 30}.items():
            self.assertLessEqual(counts.get(flag, 0), ceiling, flag)


class ForgedMarkerTest(SimpleTestCase):
    def test_no_active_marker_graded_lab_accepts_a_forged_marker(self):
        """D-001: `echo FIXED-OK >> <file>` used to pass 69 active labs whose fault was never modelled (now retired)."""
        import grader_cheat_probe as probe

        cheats = [f"{r['technology']}/{r['slug']}" for r in probe.probe() if r["result"] == "CHEAT-PASSES"]
        self.assertEqual(cheats, [])

    def test_the_retired_placeholder_labs_stay_retired(self):
        import yaml

        for slug in ("baremetal-aspm-power-save", "gitops-app-of-apps-misconfig"):
            tech = slug.split("-")[0]
            y = yaml.safe_load((ROOT / "scenarios" / tech / slug / "scenario.yaml").read_text())
            if y.get("graded_family"):  # since rebuilt as a lab graded on state: the planted-marker check must be gone
                check = (ROOT / "scenarios" / tech / slug / "check.sh").read_text()
                self.assertNotIn("FIXED", check, slug)
                continue
            self.assertIs(y["is_active"], False, slug)
            self.assertIn("D-001", y["retired_reason"])


class PlaceholderTextTest(SimpleTestCase):
    """Generator filler that says nothing about the lab in front of the learner must not come back."""

    PLACEHOLDERS = ("Run a read-only diagnostic before changing anything", "# your fix command here",
                    "Restore healthy behavior for", "teaches systematic troubleshooting",
                    "Reproduce the defect named in the title")

    def test_no_placeholder_text_in_any_lab(self):
        root = Path(__file__).resolve().parents[2] / "scenarios"
        found = []
        for path in root.glob("*/*/scenario.yaml"):
            text = " ".join(path.read_text(encoding="utf-8").split())
            found += [f"{path.parent.name}: {p}" for p in self.PLACEHOLDERS if p in text]
        self.assertEqual(found, [], f"{len(found)} placeholders, e.g. {found[:10]}")
