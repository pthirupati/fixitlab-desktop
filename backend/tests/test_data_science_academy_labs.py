"""Every academy data-science lab must be solvable and not already solved.

For each (topic, dataset): the stub must FAIL grading, the reference solution must PASS
every visible and hidden test. Replaces the placeholder labs that graded
`systemctl is-active nginx` for data cleaning, joins, group-by, etc.
"""
import sys
from pathlib import Path

from django.test import SimpleTestCase

from apps.labs.code_exec import grade_submission

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import data_science_academy_catalog as cat  # noqa: E402


def _tests(spec):
    return (
        [{"name": n, "code": c, "hidden": False} for n, c in spec["visible"]]
        + [{"name": n, "code": c, "hidden": True} for n, c in spec["hidden"]]
    )


class DataScienceAcademyLabTests(SimpleTestCase):
    def test_every_lab_is_solvable_and_unsolved(self):
        problems = []
        for topic in cat.TOPICS:
            for n in range(1, 11):
                spec = cat.catalog(topic, n)
                tests = _tests(spec)
                ref = grade_submission("python", spec["reference"], tests, timeout=20)
                if not ref.all_passed:
                    failed = [(o.name, o.message) for o in ref.outcomes if not o.passed]
                    problems.append(f"{topic}/{n}: reference fails {ref.error or failed[:3]}")
                stub = grade_submission("python", spec["stub"], tests, timeout=20)
                if stub.all_passed:
                    problems.append(f"{topic}/{n}: STARTER ALREADY PASSES")
        self.assertEqual(problems, [], "\n" + "\n".join(problems))

    def test_stub_passes_no_test(self):
        """A stub that happens to satisfy a test would hint at a decorative assertion."""
        for topic in cat.TOPICS:
            spec = cat.catalog(topic, 1)
            r = grade_submission("python", spec["stub"], _tests(spec), timeout=20)
            self.assertEqual([o.name for o in r.outcomes if o.passed], [], topic)


class DataScienceAcademyScenarioFileTests(SimpleTestCase):
    """The written scenario.yaml files must match the catalog and be gradeable as shipped."""

    def test_yaml_files_are_real_python_labs(self):
        import re

        import yaml
        root = Path(__file__).resolve().parents[2] / "scenarios" / "data-science"
        files = sorted(root.glob("academy-data-science-*/scenario.yaml"))
        self.assertEqual(len(files), 100)
        problems = []
        for f in files:
            raw = f.read_text(encoding="utf-8")
            data = yaml.safe_load(raw)
            slug = data["slug"]
            spec = data.get("coding_spec") or {}
            if spec.get("language") != "python" or not data.get("coding_mode"):
                problems.append(f"{slug}: not a python coding lab")
                continue
            if re.search(r"systemctl|nginx|jupyter", raw):
                problems.append(f"{slug}: still mentions a service")
            m = re.match(r"academy-data-science-\d{3}-(\w+)-(.+?)(?:-(\d+))?$", slug)
            topic, cycle = f"{m.group(1)}-{m.group(2)}", int(m.group(3) or 1)
            want = cat.catalog(topic, cycle)
            got = spec["visible_tests"] + spec["hidden_tests"]
            if [t["code"] for t in got] != [c for _, c in want["visible"] + want["hidden"]]:
                problems.append(f"{slug}: tests differ from catalog")
            tests = ([{"name": t["name"], "code": t["code"], "hidden": False} for t in spec["visible_tests"]]
                     + [{"name": t["name"], "code": t["code"], "hidden": True} for t in spec["hidden_tests"]])
            if grade_submission("python", spec["files"][0]["content"], tests, timeout=20).all_passed:
                problems.append(f"{slug}: shipped starter already passes")
        self.assertEqual(problems, [], "\n" + "\n".join(problems))
