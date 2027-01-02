"""Command drills: every drill fails untouched and passes with its own answer, and the schedule moves on real results."""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.progress import drills
from apps.progress.models import DrillCard


class EveryDrillTest(SimpleTestCase):
    def test_the_untouched_host_fails_and_the_answer_passes(self):
        wrong = []
        for drill in drills.DRILLS:
            if drills.run(drill, ["true"])["passed"]:
                wrong.append(f"{drill.id}: passes without doing anything")
            answered = drills.run(drill, [drill.answer])
            if not answered["passed"]:
                wrong.append(f"{drill.id}: answer fails: {answered['outputs']}")
        self.assertEqual(wrong, [])

    def test_ids_are_unique(self):
        self.assertEqual(len(drills.BY_ID), len(drills.DRILLS))


class ScheduleTest(TestCase):
    def setUp(self):
        # SIMULATED-CREDENTIAL: a throwaway account in the test database.
        self.user = get_user_model().objects.create_user(username="drill", email="drill@example.com", password="x-Long-pass-123")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def attempt(self, **body):
        return self.client.post("/api/progress/drills/user-add/", body, format="json").json()

    def test_a_solve_spaces_the_card_once_and_an_answer_sends_it_back(self):
        self.assertFalse(self.attempt(lines=["id amara"])["passed"])
        self.assertFalse(DrillCard.objects.exists())
        self.assertTrue(self.attempt(lines=["useradd amara"])["passed"])
        self.attempt(lines=["useradd amara"])  # not due yet: no second promotion
        card = DrillCard.objects.get(user=self.user, drill_id="user-add")
        self.assertEqual((card.box, card.reps), (1, 1))
        self.assertNotIn("user-add", [d["id"] for d in self.client.get("/api/progress/drills/").json()["ready"]])
        card.due_at = timezone.now() - timedelta(minutes=1)
        card.save()
        self.assertEqual(self.client.get("/api/progress/drills/").json()["ready"][0]["id"], "user-add")
        self.assertEqual(self.attempt(reveal=True)["answer"], "useradd amara")
        self.assertEqual(DrillCard.objects.get(pk=card.pk).box, 0)

    def test_bad_requests_are_refused(self):
        self.assertEqual(self.client.post("/api/progress/drills/nope/", {}, format="json").status_code, 404)
        self.assertEqual(self.client.post("/api/progress/drills/user-add/", {"lines": ["x"] * 21}, format="json").status_code, 400)
