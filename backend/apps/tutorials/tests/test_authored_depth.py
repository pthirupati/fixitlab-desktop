"""The hand-written depth and the tutorials built from the lesson tracks reach the seeded library."""
import re

from django.core.management import call_command
from django.db.models import Q
from django.test import TestCase

from apps.tutorials.completeness import validate_tutorial
from apps.tutorials.enrichments import ENTRIES, simulator_outputs
from apps.tutorials.models import Tutorial
from apps.tutorials.tests.test_quiz_bank import assert_well_formed
from apps.tutorials.track_tutorials import TECHNOLOGIES


class AuthoredDepthTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_tutorials", verbosity=0)

    def test_every_entry_reaches_its_tutorial_once(self):
        for slug, entry in ENTRIES.items():
            with self.subTest(slug=slug):
                sections = list(Tutorial.objects.get(slug=slug).sections.all())
                blob = "\n".join(s.body for s in sections)
                self.assertEqual(blob.count("### Worked example"), 1)
                self.assertEqual(blob.count("### Troubleshooting by symptom"), 1)
                quiz = next(s.quiz_json for s in sections if s.quiz_json)
                self.assertEqual(len(quiz["questions"]), 5)
                self.assertEqual(quiz["questions"][0]["question"], entry.quiz[0][0])
                for question in quiz["questions"]:
                    self.assertLess(question["answer"], len(question["options"]))

    def test_written_quizzes_are_well_formed(self):
        written = Tutorial.objects.filter(Q(slug__in=ENTRIES) | Q(course_slug__endswith="-track"))
        for tutorial in written:
            with self.subTest(slug=tutorial.slug):
                assert_well_formed(self, next(s.quiz_json for s in tutorial.sections.all() if s.quiz_json))

    def test_course_modules_keep_their_six_sections(self):
        for tutorial in Tutorial.objects.filter(slug__in=ENTRIES, course_slug="gpu-nvidia-zero-hero"):
            self.assertEqual(tutorial.sections.count(), 6, tutorial.slug)

    def test_every_simulator_command_succeeds(self):
        failed = [f"{slug}: {command!r} exit {code}: {output[:200]}"
                  for slug in ENTRIES
                  for command, output, code in simulator_outputs(slug) if code != 0]
        self.assertEqual(failed, [], "\n".join(failed))

    def test_every_technology_has_a_written_track(self):
        for topic, prefix, _ in TECHNOLOGIES.values():
            with self.subTest(topic=topic):
                track = Tutorial.objects.filter(course_slug=f"{prefix}-track")
                self.assertEqual({t.level_track for t in track},
                                 {"beginner", "intermediate", "advanced", "enterprise"})
                for tutorial in track:
                    self.assertEqual(tutorial.topic, topic)
                    # No scenarios are seeded in this test, so the seeder has no lab to link.
                    # A lesson may draw its architecture as a sequence, which the gate does not count.
                    gaps = [g for g in validate_tutorial(tutorial).gaps
                            if "linked lab" not in g and "(flowchart) diagram, found 0" not in g]
                    self.assertEqual(gaps, [], tutorial.slug)

    def test_track_walkthroughs_print_real_output(self):
        silent = []
        for tutorial in Tutorial.objects.filter(course_slug__endswith="-track"):
            walk = tutorial.sections.get(heading="Hands-on walkthrough").body
            if not re.search(r"(?m)^\$ .+\n(?!\$ |```).+", walk):
                silent.append(tutorial.slug)
            self.assertNotIn("could not run that command", walk, tutorial.slug)
        self.assertEqual(silent, [])
