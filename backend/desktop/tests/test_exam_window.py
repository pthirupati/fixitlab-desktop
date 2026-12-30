"""A practice exam is graded on what was solved inside the window, however late it is submitted."""
from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.account_data.models import LabCompletionEvent
from apps.certifications.models import CertificationTrack, CertObjective, ExamAttempt, TrackScenario
from apps.question_bank.models import Scenario, Technology
from desktop.local_user import ensure_local_user


@override_settings(ROOT_URLCONF="config.urls_desktop", DESKTOP_MODE=True)
class ExamWindowTests(TestCase):
    def setUp(self):
        self.user = ensure_local_user()
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        tech = Technology.objects.create(slug="exam", name="Exam")
        self.scenario = Scenario.objects.create(slug="exam-lab", title="Lab", technology=tech, description="d")
        self.track = CertificationTrack.objects.create(slug="exam-track", code="EX", name="Ex", passing_score=70)
        objective = CertObjective.objects.create(track=self.track, code="ex.one", title="One")
        TrackScenario.objects.create(objective=objective, scenario=self.scenario)

    def _attempt(self, solved_minutes_before_end):
        now = timezone.now()
        attempt = ExamAttempt.objects.create(
            user=self.user, track=self.track, expires_at=now - timedelta(minutes=30),
            results={"scenarios": [{"scenario_id": self.scenario.id, "slug": "exam-lab", "objective_code": "ex.one"}]})
        ExamAttempt.objects.filter(pk=attempt.pk).update(started_at=now - timedelta(minutes=90))
        LabCompletionEvent.objects.create(
            user=self.user, session_id="00000000-0000-0000-0000-000000000001", scenario_slug="exam-lab",
            completed_at=now - timedelta(minutes=30 + solved_minutes_before_end))
        return attempt

    def test_opening_the_page_after_time_out_grades_the_attempt(self):
        attempt = self._attempt(5)
        data = self.api.get("/api/certifications/exam-track/").json()
        self.assertTrue(data["last_result"]["passed"])
        self.assertTrue(data["earned_certificate"])
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, "passed")

    def test_a_solve_after_the_clock_does_not_count(self):
        attempt = self._attempt(-5)
        self.api.post(f"/api/certifications/exam/{attempt.id}/submit/")
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, "failed")
