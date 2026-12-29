"""Tests for tutorial richness/completeness checks."""

from django.core.management import call_command
from django.test import TestCase

from apps.tutorials.completeness import enrich_body, validate_tutorial
from apps.tutorials.quiz_bank import build_module_quiz
from apps.tutorials.models import Tutorial, TutorialSection


class TutorialCompletenessTest(TestCase):
    def test_enrich_body_adds_the_picture_and_no_text(self):
        overview = enrich_body("Kubernetes", "K8s", "## Overview\n\nWritten.", heading="Overview")
        self.assertIn("![", overview)
        for body, heading, first in (("Run the commands.", "Hands-on walkthrough", False),
                                     ("Remember these.", "Key takeaways", False)):
            self.assertEqual(enrich_body("Kubernetes", "K8s", body, heading=heading, is_first=first), body)
        flat = enrich_body("Linux", "Linux Basics", "Short lesson.", is_first=True)
        self.assertEqual(flat.split("![")[0].strip(), "Short lesson.")
        old = "Kept.\n\n## Architecture, commands & reference\n\n| generated |"
        self.assertEqual(enrich_body("Linux", "Linux Basics", old, heading="Key takeaways"), "Kept.")

    def test_generated_quiz_requires_80_percent(self):
        quiz = build_module_quiz("Linux", "Linux Basics")
        self.assertEqual(quiz["pass_score"], 0.8)
        self.assertEqual(len(quiz["questions"]), 5)

    def test_validate_tutorial_flags_gaps(self):
        tutorial = Tutorial.objects.create(
            slug="thin",
            title="Thin Tutorial",
            topic="Linux",
            summary="Thin",
            scenario_slug="",
        )
        TutorialSection.objects.create(tutorial=tutorial, order=1, heading="Intro", body="Too thin")
        gaps = validate_tutorial(tutorial).gaps
        self.assertIn("missing code or command block", gaps)
        self.assertIn("missing linked lab/scenario_slug", gaps)

    def test_check_tutorial_completeness_passes_written_lesson(self):
        tutorial = Tutorial.objects.create(
            slug="rich", title="Kubernetes: Pods", topic="Kubernetes", summary="Rich",
            course_slug="kubernetes-platform-zero-hero", module_order=1,
            scenario_slug="academy-kubernetes-001-learn-pods",
        )
        headings = ("Overview", "Key concepts", "Hands-on walkthrough", "Common pitfalls & fixes",
                    "Practice & assess", "Key takeaways")
        for i, heading in enumerate(headings):
            body = f"## {heading}\n\n" + "A pod shares one network namespace between its containers. " * 3
            if heading == "Hands-on walkthrough":
                body += "\n\n```bash\n$ kubectl get pods\nweb 1/1 Running\n```"
            TutorialSection.objects.create(tutorial=tutorial, order=i, heading=heading, body=body)
        self.assertEqual(validate_tutorial(tutorial).gaps, [])
        call_command("check_tutorial_completeness", "--all")
        tutorial.sections.filter(order=1).update(body="## Key concepts")
        self.assertIn("empty section: Key concepts", validate_tutorial(tutorial).gaps)

    def test_gate_rejects_legacy_bloat_and_duplicate_diagrams(self):
        tutorial = Tutorial.objects.create(
            slug="bloated",
            title="Old Bloated Module",
            topic="Kubernetes",
            summary="Bloat",
            course_slug="kubernetes-platform-zero-hero",
            module_order=2,
            scenario_slug="academy-kubernetes-001-learn-pods",
        )
        # Two legacy section headings.
        TutorialSection.objects.create(
            tutorial=tutorial, order=0, heading="Interactive simulations",
            body="```mermaid\nflowchart LR\n a-->b\n```",
        )
        TutorialSection.objects.create(
            tutorial=tutorial, order=1, heading="Root cause analysis",
            body="```mermaid\nflowchart TD\n c-->d\n```",
        )
        gaps = validate_tutorial(tutorial).gaps
        self.assertTrue(any("legacy 20-section bloat" in g for g in gaps), gaps)
