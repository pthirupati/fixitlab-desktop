from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from apps.tutorials.stack_tutorials import COURSES, build_stack_specs

SCENARIOS = Path(settings.BASE_DIR).parent / "scenarios"
STACKS = ("platform-ops", "k8s-platform", "web-identity", "sec-engineering", "hpc-storage")


class StackTutorialTests(SimpleTestCase):
    def test_each_stack_has_a_course_that_its_labs_link_to(self):
        self.assertEqual(set(COURSES), {f"{s}-zero-hero" for s in STACKS})
        for stack in STACKS:
            labs = list((SCENARIOS / stack).glob("*/scenario.yaml"))
            self.assertGreaterEqual(len(labs), 8)
            for lab in labs:
                self.assertIn(f"linked_tutorial: {stack}-zero-hero\n", lab.read_text(), lab)

    def test_lessons_name_real_labs_and_have_five_question_quizzes(self):
        specs = build_stack_specs()
        self.assertEqual(len(specs), 20)
        for spec in specs:
            stack = spec["course_slug"].removesuffix("-zero-hero")
            self.assertTrue((SCENARIOS / stack / spec["scenario_slug"] / "scenario.yaml").is_file(), spec["slug"])
            quiz = spec["sections"][-1]["quiz_json"]["questions"]
            self.assertEqual(len(quiz), 5, spec["slug"])
            for q in quiz:
                self.assertEqual(len(q["options"]), 4, (spec["slug"], q["question"]))
