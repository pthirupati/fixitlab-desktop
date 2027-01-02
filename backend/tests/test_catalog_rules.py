"""Rules applied to a scenario when the catalogue is seeded (docs/catalog-rules.md)."""
from __future__ import annotations

from django.test import SimpleTestCase

from apps.labs.acceptance_checklist import build_acceptance_checklist
from apps.public_api.views import _checklist_objectives
from apps.question_bank import catalog_rules as rules

LAB = {"slug": "academy-x-001-learn-thing", "title": "A fault and another fault.", "objectives": ["Fix the one", "The two works"]}


class OwnObjectiveTest(SimpleTestCase):
    def test_series_lab_names_its_own_set_first(self):
        lines = rules.objectives(LAB)
        self.assertEqual(lines[0], "Close this ticket in full: A fault and another fault.")
        self.assertEqual(lines[1:], LAB["objectives"])

    def test_other_labs_are_left_alone(self):
        self.assertEqual(rules.objectives({**LAB, "slug": "nginx-502"}), LAB["objectives"])

    def test_checklist_ticks_it_only_when_every_task_is_done(self):
        for done, expected in (([True, False], False), ([True, True], True)):
            lines, results = _checklist_objectives(rules.objectives(LAB), [{"done": d} for d in done])
            ticks = build_acceptance_checklist(lines, results=results)
            self.assertEqual([t["done"] for t in ticks], [expected, *done])

    def test_output_text_never_ticks_it_alone(self):
        ticks = build_acceptance_checklist(rules.objectives(LAB), output="a fault and another fault")
        self.assertFalse(ticks[0]["done"])


class DifficultyTest(SimpleTestCase):
    def lab(self, count, **extra):
        steps = [{"task": f"t{i}"} for i in range(count)]
        return {"slug": "academy-x-002-operate-thing", "difficulty": "hard", "guided_mode": {"steps": steps}, **extra}

    def test_the_table(self):
        self.assertEqual(rules.difficulty(self.lab(3)), "medium")
        self.assertEqual(rules.difficulty(self.lab(4)), "hard")
        self.assertEqual(rules.difficulty(self.lab(3, category="Learn")), "easy")
        self.assertEqual(rules.difficulty(self.lab(6, category="Learn")), "medium")
        self.assertEqual(rules.difficulty(self.lab(4, graded_family="crosstech")), "hard")
        self.assertEqual(rules.difficulty(self.lab(3, graded_family="crosstech")), "hard")

    def test_the_author_rates_single_exercises_expert_labs_and_hand_written_labs(self):
        self.assertEqual(rules.difficulty(self.lab(1)), "hard")
        self.assertEqual(rules.difficulty(self.lab(3, difficulty="expert")), "expert")
        self.assertEqual(rules.difficulty(self.lab(3, slug="nginx-502")), "hard")

    def test_no_learn_series_lab_in_the_catalogue_is_rated_hard(self):
        from pathlib import Path

        import yaml

        loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
        hard = []
        for path in (Path(__file__).resolve().parents[2] / "scenarios").glob("*/academy-*-learn-*/scenario.yaml"):
            data = yaml.load(path.read_text(encoding="utf-8"), Loader=loader)
            if rules.difficulty(data) == "hard":
                hard.append(data["slug"])
        self.assertEqual(hard, [])


class StepOutcomeTest(SimpleTestCase):
    def scenarios(self):
        from pathlib import Path

        import yaml

        loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
        for path in (Path(__file__).resolve().parents[2] / "scenarios").glob("*/academy-*/scenario.yaml"):
            yield yaml.load(path.read_text(encoding="utf-8"), Loader=loader)

    def test_covered_series_steps_no_longer_repeat_their_title(self):
        covered = ("aws_practice", "azure_practice", "gcp_practice", "openstack_practice", "terraform_practice",
                   "netlab_practice", "vmware_practice", "windows_practice", "nmap_practice", "practice_dso_labs",
                   "shell_practice", "practice_java_labs", "peoplesoft_practice")
        left, seen = [], 0
        for data in self.scenarios():
            if data.get("graded_family") in covered:
                seen += 1
                steps = rules.guided_mode(data).get("steps") or []
                if any(map(rules.repeats_title, steps)):
                    left.append(data["slug"])
        self.assertGreater(seen, 1000)
        self.assertLess(len(left), seen // 20, left[:20])

    def test_linux_ticket_steps_name_the_command_that_shows_them(self):
        data = next(d for d in self.scenarios() if d.get("graded_family") == "linux_practice")
        steps = rules.guided_mode(data)["steps"]
        self.assertTrue(all(s["expected_output"].startswith("Look again with ") for s in steps), steps)
