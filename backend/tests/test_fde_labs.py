"""Forward Deployed Engineering coding labs (scripts/fde_labs_*.py).

Proven by running the grader: the starter fails, the reference passes, known shortcuts fail, and the files under
scenarios/fde/ are what the specs generate. The two Linux labs of the track are covered by the registry contracts
(test_linux_wave2_labs.py, test_linux_lab_dispatch.py, test_linux_lab_catalog.py).
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml
from django.test import SimpleTestCase

from apps.labs.code_exec import compose_user_code_from_files, grade_submission

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import fde_common  # noqa: E402
import fde_lab_author as AUTH  # noqa: E402

LABS = fde_common.load()


def _grade(lab, source):
    files = dict(lab["files"])
    files[lab["edit"]] = source
    tests = ([dict(t, hidden=False) for t in AUTH.tests(lab, "visible")]
             + [dict(t, hidden=True) for t in AUTH.tests(lab, "hidden")])
    program = compose_user_code_from_files(files, fde_common.entrypoint(lab))
    return grade_submission(lab["language"], program, tests, timeout=30)


class FdeCodingLabTests(SimpleTestCase):
    def test_slugs_are_unique_and_every_engagement_has_several_stages(self):
        self.assertEqual(len({lab["slug"] for lab in LABS}), len(LABS))
        stages: dict[str, set] = {}
        for lab in LABS:
            stages.setdefault(lab["engagement"], set()).add(lab["slug"])
        self.assertEqual(len(stages), 5)
        self.assertTrue(all(len(v) >= 3 for v in stages.values()), {k: len(v) for k, v in stages.items()})

    def test_the_reference_passes(self):
        for lab in LABS:
            with self.subTest(slug=lab["slug"]):
                res = _grade(lab, lab["solution"])
                self.assertTrue(res.all_passed, (res.error, [(o.name, o.message) for o in res.outcomes if not o.passed]))

    def test_the_starter_loads_and_fails(self):
        for lab in LABS:
            with self.subTest(slug=lab["slug"]):
                res = _grade(lab, lab["files"][lab["edit"]])
                self.assertTrue(res.ran, res.error)
                self.assertFalse(res.all_passed)

    def test_shortcuts_fail(self):
        for lab in LABS:
            for name, source in lab["shortcuts"]:
                with self.subTest(slug=lab["slug"], shortcut=name):
                    self.assertNotEqual(source, lab["solution"])
                    self.assertFalse(_grade(lab, source).all_passed)

    def test_files_on_disk_match_the_specs_and_one_file_is_editable(self):
        for lab in LABS:
            with self.subTest(slug=lab["slug"]):
                path = ROOT / "scenarios" / "fde" / lab["slug"] / "scenario.yaml"
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
                self.assertEqual(data, AUTH.scenario(lab), "re-run scripts/fde_lab_author.py")
                self.assertEqual([f["path"] for f in data["coding_spec"]["files"] if not f["readonly"]], [lab["edit"]])
                self.assertIn(lab["edit"], data["hints"][0]["content"])
