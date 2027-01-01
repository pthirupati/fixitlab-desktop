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
