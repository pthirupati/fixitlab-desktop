"""Every non-academy data-science lab must be solvable and not already solved.

Replaces 41 placeholder labs whose tests were all `assert solution() is not None`
(so `def solution(): return 1` passed). For each: the buggy starter must FAIL, the reference
must PASS every visible and hidden test, and no test may be satisfiable by returning a constant.
"""
import sys
from pathlib import Path

from django.test import SimpleTestCase

from apps.labs.code_exec import grade_submission

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import data_science_fix_catalog as cat  # noqa: E402
from build_coding_labs import load, tests as spec_tests  # noqa: E402

# Labs that replaced a repeat of a catalog task have their own source in scripts/coding_specs/data_science.py.
OWN_SPECS = {lab["slug"]: lab for lab in load("data-science")}


def _tests(spec):
    return ([{"name": n, "code": c, "hidden": False} for n, c in spec["visible"]]
            + [{"name": n, "code": c, "hidden": True} for n, c in spec["hidden"]])


def _all_specs():
    for slug in cat.NAMED:
        yield slug, cat.build(slug)
    for i in range(36):
        yield f"generic-{i}", cat.build("data-science-lab-x", i)


class DataScienceFixLabTests(SimpleTestCase):
    def test_every_lab_is_solvable_and_the_starter_is_buggy(self):
        problems = []
        for slug, spec in _all_specs():
            tests = _tests(spec)
            ref = grade_submission("python", spec["reference"], tests, timeout=20)
            if not ref.all_passed:
                bad = [(o.name, o.message) for o in ref.outcomes if not o.passed]
                problems.append(f"{slug}: reference fails {ref.error or bad[:3]}")
            stub = grade_submission("python", spec["stub"], tests, timeout=20)
            if stub.all_passed:
                problems.append(f"{slug}: BUGGY STARTER ALREADY PASSES")
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_no_lab_can_be_passed_by_returning_a_constant(self):
        """The defect being fixed: a constant-returning stub must never satisfy a lab."""
        for slug, spec in _all_specs():
            tests = _tests(spec)
            fn = spec["fn"]
            lazy = f"def {fn}(*a, **k):\n    return 1\n"
            self.assertFalse(grade_submission("python", lazy, tests, timeout=20).all_passed, slug)
            lazy_none = f"def {fn}(*a, **k):\n    return None\n"
            self.assertFalse(grade_submission("python", lazy_none, tests, timeout=20).all_passed, slug)

    def test_the_starters_really_are_runnable_code(self):
        """A 'fix the bug' starter must load (a SyntaxError would fail every test and hide the bug)."""
        for slug, spec in _all_specs():
            compile(spec["stub"], f"<{slug}>", "exec")

    def test_each_generic_task_appears_three_times(self):
        from collections import Counter
        c = Counter(cat.build("data-science-lab-x", i)["fn"] for i in range(36))
        self.assertEqual(set(c.values()), {3})
        self.assertEqual(len(c), 12)


class DataScienceFixScenarioFileTests(SimpleTestCase):
    """The written scenario.yaml files must match the catalog and be gradeable as shipped."""

    def _files(self):
        import yaml
        root = Path(__file__).resolve().parents[2] / "scenarios" / "data-science"
        for f in sorted(root.glob("*/scenario.yaml")):
            if f.parent.name.startswith("academy-"):
                continue
            yield f, yaml.safe_load(f.read_text(encoding="utf-8"))

    def test_no_data_science_lab_is_graded_by_a_constant_check(self):
        """Nothing under scenarios/data-science may keep an `is not None`-only test."""
        offenders = []
        for f, d in self._files():
            spec = d.get("coding_spec") or {}
            tests = [t.get("code", "") for t in (spec.get("visible_tests") or []) + (spec.get("hidden_tests") or [])]
            if tests and all("is not None" in t for t in tests):
                offenders.append(d["slug"])
        self.assertEqual(offenders, [])

    def test_shipped_files_match_the_catalog_and_the_starter_fails(self):
        import re
        generic = sorted(
            (d["slug"] for _, d in self._files() if re.fullmatch(r"data-science-lab-\d+", d["slug"])),
            key=lambda s: int(s.rsplit("-", 1)[1]),
        )
        index = {s: i for i, s in enumerate(generic)}
        problems = []
        checked = 0
        for f, d in self._files():
            slug = d["slug"]
            if slug in cat.NAMED or slug in index:
                own = OWN_SPECS.get(slug)
                if own:
                    codes = [t["code"] for t in spec_tests("data-science", own)]
                    want = {"visible": [(None, c) for c in codes], "hidden": [], "stub": own["starter"].rstrip() + "\n"}
                else:
                    want = cat.build(slug, index.get(slug))
            else:
                continue  # ds-csv-*, ds-dashboard-*, … were already real labs
            checked += 1
            spec = d["coding_spec"]
            got = spec["visible_tests"] + spec["hidden_tests"]
            if [t["code"] for t in got] != [c for _, c in want["visible"] + want["hidden"]]:
                problems.append(f"{slug}: tests differ from catalog")
            if spec["files"][0]["content"] != want["stub"]:
                problems.append(f"{slug}: starter differs from catalog")
            tests = ([{"name": t["name"], "code": t["code"], "hidden": False} for t in spec["visible_tests"]]
                     + [{"name": t["name"], "code": t["code"], "hidden": True} for t in spec["hidden_tests"]])
            if grade_submission("python", spec["files"][0]["content"], tests, timeout=20).all_passed:
                problems.append(f"{slug}: shipped starter already passes")
        self.assertEqual(checked, 41)
        self.assertEqual(problems, [], "\n" + "\n".join(problems))
