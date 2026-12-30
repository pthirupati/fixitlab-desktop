"""Every `scenarios/<tech>/technology.yaml` is registered where the catalogue looks it up.

The known gaps are listed so that a new technology cannot be added half-registered; shrink them, never grow them.
"""
from pathlib import Path

import yaml
from django.conf import settings
from django.test import SimpleTestCase

from apps.question_bank.management.commands.seed_scenarios import TECH_META
from apps.question_bank.technology_catalog import TECH_TO_TUTORIAL_TOPICS

SCENARIOS_DIR = Path(settings.BASE_DIR).parent / "scenarios"

NO_TECH_META = {"openstack", "terraform"}          # described fully by their technology.yaml
NO_TUTORIAL_TOPICS = {"ai-infra", "amd", "aws", "azure", "commvault", "cybersecurity", "datacenter", "dellemc",
                      "devsecops-supplychain", "fde", "gcp", "gitops", "netapp", "opentelemetry", "openstack",
                      "service-mesh", "soc", "terraform"}


def _technologies() -> dict[str, dict]:
    return {p.parent.name: yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            for p in SCENARIOS_DIR.glob("*/technology.yaml")}


class TechnologyRegistrationTest(SimpleTestCase):
    def test_every_technology_file_names_itself(self):
        for folder, meta in _technologies().items():
            with self.subTest(technology=folder):
                self.assertEqual(meta.get("slug", folder), folder)
                self.assertTrue(meta.get("name") or TECH_META.get(folder, {}).get("name"))

    def test_every_technology_with_labs_has_a_technology_file(self):
        with_labs = {p.parts[-3] for p in SCENARIOS_DIR.glob("*/*/scenario.yaml")}
        self.assertEqual(with_labs - set(_technologies()) - set(TECH_META), set())

    def test_no_new_registration_gap(self):
        slugs = set(_technologies())
        self.assertEqual(slugs - set(TECH_META) - NO_TECH_META, set(), "add to seed_scenarios.TECH_META")
        self.assertEqual(slugs - set(TECH_TO_TUTORIAL_TOPICS) - NO_TUTORIAL_TOPICS, set(),
                         "add to technology_catalog.TECH_TO_TUTORIAL_TOPICS")
