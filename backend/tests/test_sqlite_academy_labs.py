"""Every academy SQLite lab must be solvable and not already solved.

For each (topic, domain): the starter script must FAIL grading, the reference
solution must PASS every visible and hidden test. This is what separates a real
lab from the placeholder 'systemctl is-active postgresql' labs it replaced.
"""
import sys
from pathlib import Path

from django.test import SimpleTestCase

from apps.labs.code_exec import grade_submission

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import sqlite_academy_catalog as cat  # noqa: E402
from build_coding_labs import load  # noqa: E402

# Labs that replaced a repeat of a catalog task have their own source in scripts/coding_specs/sqlite.py.
OWN_SPECS = {lab["slug"]: lab for lab in load("sqlite")}


def _tests(spec):
    return (
        [{"name": n, "code": c, "hidden": False} for n, c in spec["visible"]]
        + [{"name": n, "code": c, "hidden": True} for n, c in spec["hidden"]]
    )


class SqliteAcademyLabTests(SimpleTestCase):
    def test_every_lab_is_solvable_and_unsolved(self):
        problems = []
        for topic in cat.TOPICS:
            for n in range(1, 11):
                spec = cat.catalog(topic, n)
                tests = _tests(spec)
                ref = grade_submission("sql", spec["solution"], tests, timeout=20)
                if not ref.all_passed:
                    failed = [(o.name, o.message) for o in ref.outcomes if not o.passed]
                    problems.append(f"{topic}/{n}: reference fails {ref.error or failed[:2]}")
                stub = grade_submission("sql", spec["stub"], tests, timeout=20)
                if stub.all_passed:
                    problems.append(f"{topic}/{n}: STARTER ALREADY PASSES")
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_stub_fails_most_tests_not_just_one(self):
        """A starter that fails a single incidental test would be a near-solved lab."""
        for topic in cat.TOPICS:
            spec = cat.catalog(topic, 1)
            r = grade_submission("sql", spec["stub"], _tests(spec), timeout=20)
            passed = sum(1 for x in r.outcomes if x.passed)
            total = len(spec["visible"]) + len(spec["hidden"])
            self.assertLess(passed, total, topic)


class SqliteAcademyScenarioFileTests(SimpleTestCase):
    """The written scenario.yaml files must match the catalog and be gradeable as shipped."""

    def test_yaml_files_are_real_sql_labs(self):
        import yaml
        import re
        root = Path(__file__).resolve().parents[2] / "scenarios" / "sqlite"
        files = sorted(root.glob("academy-sqlite-*/scenario.yaml"))
        self.assertEqual(len(files), 100)
        problems = []
        for f in files:
            data = yaml.safe_load(f.read_text(encoding="utf-8"))
            if data.get("simulation_type") != "database":
                continue
            spec = data.get("coding_spec") or {}
            slug = data["slug"]
            if spec.get("language") != "sql" or not data.get("coding_mode"):
                problems.append(f"{slug}: not a sql coding lab")
                continue
            if "systemctl" in f.read_text(encoding="utf-8"):
                problems.append(f"{slug}: still mentions systemctl")
            m = re.match(r"academy-sqlite-\d{3}-(\w+)-(.+?)(?:-(\d+))?$", slug)
            topic, cycle = f"{m.group(1)}-{m.group(2)}", int(m.group(3) or 1)
            if slug in OWN_SPECS:
                want_codes = [c for _, c in OWN_SPECS[slug]["cases"]]
                solved = grade_submission("sql", OWN_SPECS[slug]["ref"],
                                          spec["visible_tests"] + spec["hidden_tests"], timeout=20)
                if not solved.all_passed:
                    problems.append(f"{slug}: reference fails")
            else:
                want = cat.catalog(topic, cycle)
                want_codes = [c for _, c in want["visible"] + want["hidden"]]
            got_tests = spec["visible_tests"] + spec["hidden_tests"]
            if [t["code"].strip() for t in got_tests] != [c.strip() for c in want_codes]:
                problems.append(f"{slug}: tests differ from catalog")
            starter = spec["files"][0]["content"]
            tests = ([{"name": t["name"], "code": t["code"], "hidden": False} for t in spec["visible_tests"]]
                     + [{"name": t["name"], "code": t["code"], "hidden": True} for t in spec["hidden_tests"]])
            if grade_submission("sql", starter, tests, timeout=20).all_passed:
                problems.append(f"{slug}: shipped starter already passes")
        self.assertEqual(problems, [], "\n" + "\n".join(problems))
