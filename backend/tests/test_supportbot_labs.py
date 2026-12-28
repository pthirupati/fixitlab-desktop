"""The FixItLab support assistant project series (scripts/supportbot_labs.py).

Each lab is one broken module inside a working multi-file project. Proven by running the grader: the starter fails, the
working project passes, every partial fix fails, and the files under scenarios/ are what the catalog generates.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml
from django.test import SimpleTestCase

from apps.labs.code_exec import compose_user_code_from_files, grade_submission

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import supportbot_lab_author as AUTH  # noqa: E402
from supportbot_labs import LABS  # noqa: E402


def _grade(spec, module_source):
    files = AUTH.project_files()
    files[spec["module"]] = module_source
    tests = ([dict(t, hidden=False) for t in AUTH.tests(spec, "visible")]
             + [dict(t, hidden=True) for t in AUTH.tests(spec, "hidden")])
    return grade_submission("python", compose_user_code_from_files(files, "run.py"), tests, timeout=20)


class SupportbotLabTests(SimpleTestCase):
    def test_there_are_a_dozen_or_more_labs_on_different_modules(self):
        self.assertGreaterEqual(len(LABS), 12)
        self.assertEqual(len({s["module"] for s in LABS}), len(LABS))
        self.assertEqual(len({s["slug"] for s in LABS}), len(LABS))

    def test_the_working_project_passes_every_lab(self):
        files = AUTH.project_files()
        for spec in LABS:
            with self.subTest(slug=spec["slug"]):
                res = _grade(spec, files[spec["module"]])
                self.assertTrue(res.all_passed, (res.error, [(o.name, o.message) for o in res.outcomes if not o.passed]))

    def test_every_starter_loads_and_fails(self):
        for spec in LABS:
            with self.subTest(slug=spec["slug"]):
                res = _grade(spec, AUTH.starter(spec))
                self.assertTrue(res.ran, res.error)
                self.assertFalse(res.all_passed)

    def test_every_partial_fix_fails(self):
        files = AUTH.project_files()
        for spec in LABS:
            reference = files[spec["module"]]
            for old, new in spec["mutants"]:
                with self.subTest(slug=spec["slug"], edit=old):
                    self.assertEqual(reference.count(old), 1)
                    mutant = reference.replace(old, new)
                    compile(mutant, spec["module"], "exec")
                    self.assertFalse(_grade(spec, mutant).all_passed, "the partial fix passes")

    def test_files_on_disk_match_the_catalog_and_only_the_module_is_editable(self):
        for number, spec in enumerate(LABS, 1):
            with self.subTest(slug=spec["slug"]):
                path = ROOT / "scenarios" / "ai-ml" / spec["slug"] / "scenario.yaml"
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
                self.assertEqual(data, AUTH.scenario(spec, number), "re-run scripts/supportbot_lab_author.py")
                editable = [f["path"] for f in data["coding_spec"]["files"] if not f["readonly"]]
                self.assertEqual(editable, [spec["module"]])

    def test_run_shows_the_working_project(self):
        program = compose_user_code_from_files(AUTH.project_files(), "run.py")
        proc = subprocess.run([sys.executable, "-I", "-B", "-c", program], capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr[-500:])
        self.assertIn("30 days", proc.stdout)
