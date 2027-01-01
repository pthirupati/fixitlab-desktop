"""The topic coding labs (scripts/dev_coding_*.py): the starter fails, the reference passes, the files match the specs."""
import shutil
import sys
from pathlib import Path

import yaml
from django.test import SimpleTestCase

from apps.labs.code_exec import grade_submission, resolve_runtime

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import dev_coding_common as coding  # noqa: E402
import dev_lab_authoring as author  # noqa: E402


class TopicCodeLabTests(SimpleTestCase):
    def test_starter_fails_and_reference_passes(self):
        for lab in coding.load():
            doc = author.code_lab(lab)
            spec = doc["coding_spec"]
            tests = [{**t, "hidden": False} for t in spec["visible_tests"] + spec["hidden_tests"]]
            runtime = resolve_runtime(spec)
            if runtime != "python" and shutil.which("node") is None:
                self.skipTest("node is not installed here")
            with self.subTest(slug=lab["slug"]):
                self.assertFalse(grade_submission(runtime, lab["starter"], tests, timeout=15).all_passed)
                good = grade_submission(runtime, lab["solution"], tests, timeout=15)
                self.assertTrue(good.all_passed, (good.error, [(o.name, o.message) for o in good.outcomes if not o.passed]))

    def test_files_are_what_the_specs_generate(self):
        for lab in coding.load():
            with self.subTest(slug=lab["slug"]):
                path = ROOT / "scenarios" / lab["tech"] / lab["slug"] / "scenario.yaml"
                self.assertEqual(yaml.safe_load(path.read_text(encoding="utf-8")), author.code_lab(lab), "re-run scripts/dev_lab_authoring.py")
