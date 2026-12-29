from django.core.management import call_command
from django.test import TestCase

from apps.tutorials.deep_dives import DEEP_DIVES
from apps.tutorials.models import Tutorial


class DeepDiveTest(TestCase):
    def test_every_deep_dive_is_seeded_once_on_the_first_section(self):
        call_command("seed_tutorials", verbosity=0)
        for slug in DEEP_DIVES:
            tutorial = Tutorial.objects.get(slug=slug)
            bodies = [s.body for s in tutorial.sections.all()]
            self.assertIn("### Go deeper", bodies[0], slug)
            self.assertEqual(sum(b.count("### Go deeper") for b in bodies), 1, slug)
