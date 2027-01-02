"""Rules applied to a scenario when the catalogue is seeded (docs/catalog-rules.md)."""
from __future__ import annotations

from django.test import SimpleTestCase, TestCase
from rest_framework.test import APIClient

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


class WrittenOutcomeTest(SimpleTestCase):
    """step_outcomes.py against the scenario files, and a ceiling on steps still repeating their title."""

    # Steps with no outcome yet (the guide hides the line). Lower it when outcomes are added; never raise it.
    STILL_REPEATING = 3486

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from pathlib import Path

        import yaml

        loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
        cls.labs = {}
        for path in (Path(__file__).resolve().parents[2] / "scenarios").glob("*/*/scenario.yaml"):
            data = yaml.load(path.read_text(encoding="utf-8"), Loader=loader)
            cls.labs[data.get("slug") or path.parent.name] = data

    def test_repeats_do_not_grow(self):
        left = sum(rules.repeats_title(s) for d in self.labs.values() for s in rules.guided_mode(d).get("steps") or [])
        self.assertLessEqual(left, self.STILL_REPEATING)

    def test_every_written_outcome_replaces_a_step_of_its_lab(self):
        import re

        banned = re.compile(r"(?i)\b(simulation|simulator|simulated|demo|mock|fake)\b")
        problems = []
        for slug, written in rules.OUTCOMES.items():
            data = self.labs.get(slug) or {}
            steps = {str(s.get("task")): s for s in (data.get("guided_mode") or {}).get("steps") or []}
            for task, text in written.items():
                step = steps.get(task)
                if not step or not rules.repeats_title(step):
                    problems.append(f"{slug}:{task}: no step that repeats its title")
                elif rules.repeats_title({**step, "expected_output": text}) or banned.search(text):
                    problems.append(f"{slug}:{task}: {text}")
        self.assertEqual(problems, [])


class PracticeSetTest(SimpleTestCase):
    def test_labs_of_one_topic_are_numbered_in_series_order(self):
        labs = [("aws", "academy-aws-011-build-ec2-2"), ("aws", "academy-aws-001-learn-ec2"),
                ("aws", "academy-aws-002-build-s3"), ("aws", "aws-nacl-blocks-https")]
        self.assertEqual(rules.practice_sets(labs), {"academy-aws-001-learn-ec2": ("aws:ec2", 1, 2),
                                                     "academy-aws-011-build-ec2-2": ("aws:ec2", 2, 2)})


class PracticeSetListTest(TestCase):
    def test_the_list_can_show_one_lab_of_each_set(self):
        from apps.question_bank.models import Scenario, Technology

        tech = Technology.objects.create(name="Sets", slug="sets", icon="x")
        for number in (1, 2):
            Scenario.objects.create(technology=tech, slug=f"s-{number}", title=f"S{number}", category="Fix", difficulty="easy",
                                    description="d", practice_set="sets:one", set_number=number, set_size=2)
        Scenario.objects.create(technology=tech, slug="alone", title="Alone", category="Fix", difficulty="easy", description="d")
        client = APIClient()
        url = "/api/scenarios/?technology_slug=sets"
        self.assertEqual(client.get(url).json()["count"], 3)
        self.assertEqual(sorted(r["slug"] for r in client.get(url + "&one_per_set=1").json()["results"]), ["alone", "s-1"])
        self.assertEqual(client.get(url + "&practice_set=sets:one").json()["count"], 2)


class ExamObjectiveMappingTest(SimpleTestCase):
    def test_every_mapped_practice_set_has_labs(self):
        from pathlib import Path

        import yaml

        root = Path(__file__).resolve().parents[2]
        slugs = [(p.parent.parent.name, p.parent.name) for p in (root / "scenarios").glob("*/academy-*/scenario.yaml")]
        have = {key for key, _, _ in rules.practice_sets(slugs).values()}
        mapped = [key for path in (root / "backend/apps/certifications/management/commands/data").glob("*.yaml")
                  for objective in yaml.safe_load(path.read_text(encoding="utf-8"))["objectives"]
                  for key in objective.get("practice_sets") or []]
        self.assertGreater(len(mapped), 100)
        self.assertEqual([key for key in mapped if key not in have], [])
