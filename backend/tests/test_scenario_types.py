"""Every lab uses a type the catalogue column can hold (Postgres rejects longer values when seeding)."""
import pathlib
import re

from django.test import SimpleTestCase

from apps.question_bank.models import Scenario

ROOT = pathlib.Path(__file__).resolve().parents[2] / "scenarios"


class ScenarioTypeTests(SimpleTestCase):
    def test_every_scenario_type_is_a_known_choice(self):
        allowed = {value for value, _label in Scenario.TYPE_CHOICES} | {"build"}  # project labs
        limit = Scenario._meta.get_field("scenario_type").max_length
        self.assertTrue(all(len(value) <= limit for value in allowed))
        bad = {}
        for path in ROOT.glob("*/*/scenario.yaml"):
            found = re.search(r"^scenario_type:\s*['\"]?([\w-]+)", path.read_text(), re.M)
            if found and found[1] not in allowed:
                bad[path.parent.name] = found[1]
        self.assertEqual(bad, {})
