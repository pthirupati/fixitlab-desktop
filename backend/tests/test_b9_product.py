"""Interview wording and matching fixes, learner insights, search, exam review and desktop settings."""

import importlib
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.certifications.models import CertificationTrack, ExamAttempt
from apps.interviews.models import InterviewCampaign, InterviewMessage, InterviewRound
from apps.interviews.services.answer_match import normalise_numbers, tokens
from apps.interviews.services.trend import topic_trend
from apps.interviews.services.v2 import phrasing
from apps.interviews.services.v2.blueprints import tech_bank_fde, technical_deep_dive
from apps.progress.models import LearningGoal, UserScenarioProgress
from apps.question_bank.models import Project, Scenario, Technology
from apps.tutorials.models import Tutorial


class NumberToleranceTests(SimpleTestCase):
    def test_spelled_numbers_and_unit_spellings_match(self):
        self.assertEqual(tokens("thirty seconds"), tokens("30s"))
        self.assertEqual(tokens("ninety percent"), tokens("90%"))
        self.assertEqual(tokens("64 GB"), tokens("64gb"))
        self.assertEqual(tokens("5,000 requests"), tokens("5000 requests"))

    def test_names_with_digits_are_left_alone(self):
        for name in ("k8s", "s3", "ec2", "http2"):
            self.assertIn(name, normalise_numbers(name))


class HookWordingTests(SimpleTestCase):
    def test_small_counts_are_said_as_words(self):
        self.assertEqual(phrasing._spoken_numbers("built 1 team"), "built one team")
        self.assertEqual(phrasing._spoken_numbers("cut time by 60%"), "cut time by 60%")

    def test_a_clause_with_its_own_subject_is_not_quoted(self):
        self.assertFalse(phrasing._quotable("1 team had to wait a quarter"))
        self.assertFalse(phrasing._quotable("the release was late"))
        self.assertTrue(phrasing._quotable("cutting deploy time by 60%"))
        self.assertTrue(phrasing._quotable("migrated the billing service"))


class QuestionBankTests(SimpleTestCase):
    def test_fde_bank_has_at_least_twenty_questions(self):
        self.assertGreaterEqual(len(tech_bank_fde.TRACKS["fde"]), 20)

    def test_security_is_split_into_tracks(self):
        for track in ("appsec", "blueteam", "offensive", "cloudsec"):
            self.assertGreaterEqual(len(technical_deep_dive.BANK[track]), 5, track)
        ids = [q.id for q in technical_deep_dive.all_questions()]
        self.assertEqual(len(ids), len(set(ids)))
        profile = {"primary_technology_name": "Penetration testing"}
        self.assertEqual(technical_deep_dive.pick_tracks(profile)[0], "offensive")


class DesktopSettingsTests(SimpleTestCase):
    def test_nothing_is_throttled(self):
        rest = importlib.import_module("config.settings_desktop").REST_FRAMEWORK
        self.assertEqual(rest["DEFAULT_THROTTLE_CLASSES"], [])
        self.assertEqual(set(rest["DEFAULT_THROTTLE_RATES"].values()), {None})

    def test_no_view_throttle_writes_any_history(self):
        from rest_framework.throttling import SimpleRateThrottle

        from common import throttles
        from common.testing import real_throttling

        rates = importlib.import_module("config.settings_desktop").REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]
        classes = [c for c in vars(throttles).values() if isinstance(c, type) and issubclass(c, SimpleRateThrottle)
                   and c.__module__ == throttles.__name__ and not c.__name__.startswith("_")]
        request = SimpleNamespace(method="POST", META={"REMOTE_ADDR": "127.0.0.1"}, data={"email": "a@b.c"},
                                  user=SimpleNamespace(is_authenticated=True, is_staff=False, is_superuser=False, pk=1))
        view = SimpleNamespace(kwargs={})
        with real_throttling(**rates), mock.patch("django.core.cache.cache.set") as cache_set:
            for cls in classes:
                throttle = cls()
                self.assertTrue(throttle.allow_request(request, view), cls.__name__)
                getattr(throttle, "record_failure", lambda *a: None)(request, view)
        self.assertGreaterEqual(len(classes), 15)
        cache_set.assert_not_called()


class ProductApiTests(TestCase):
    def setUp(self):
        self.tech = Technology.objects.create(name="Linux B9", slug="linux-b9")
        self.lab = Scenario.objects.create(title="=Disk full", slug="b9-disk", technology=self.tech, difficulty="easy")
        self.user = get_user_model().objects.create_user(username="b9", email="b9@example.com", password="Str0ng-Pass-1")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def _solved(self, days_ago, score=95):
        row = UserScenarioProgress.objects.create(user=self.user, scenario=self.lab, completed=True, attempts=1,
                                                  best_score=score, completed_at=timezone.now())
        when = timezone.now() - timezone.timedelta(days=days_ago)
        UserScenarioProgress.objects.filter(pk=row.pk).update(last_attempt_at=when, completed_at=when)

    def test_a_clean_solve_comes_back_for_review_after_a_month(self):
        self._solved(days_ago=10)
        self.assertEqual(self.client.get("/api/progress/insights/").data["review_queue"], [])
        UserScenarioProgress.objects.update(last_attempt_at=timezone.now() - timezone.timedelta(days=31))
        data = self.client.get("/api/progress/insights/").data
        self.assertEqual([i["slug"] for i in data["review_queue"]], ["b9-disk"])
        self.assertIn({"slug": "linux-b9", "name": "Linux B9", "total": 1, "solved": 1}, data["skill_map"])

    def test_goal_is_saved_reminds_and_rejects_nonsense(self):
        response = self.client.put("/api/progress/goal/", {"weekly_labs": 2, "remind": True}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("2 more labs", response.data["reminder"])
        self.assertEqual(LearningGoal.objects.get(user=self.user).weekly_labs, 2)
        for bad in ("many", -1, 1000):
            self.assertEqual(self.client.put("/api/progress/goal/", {"weekly_labs": bad}, format="json").status_code, 400)

    def test_report_cannot_start_a_spreadsheet_formula(self):
        self._solved(days_ago=1)
        body = self.client.get("/api/progress/report/").content.decode()
        self.assertIn("'=Disk full", body)

    def test_clearing_history_keeps_solves(self):
        from apps.labs.models import LabSession

        self._solved(days_ago=1)
        LabSession.objects.create(user=self.user, scenario=self.lab, status="COMPLETED")
        LabSession.objects.create(user=self.user, scenario=self.lab, status="RUNNING")
        self.assertEqual(self.client.post("/api/progress/history/clear/").data, {"cleared": 1})
        self.assertEqual(list(LabSession.objects.values_list("status", flat=True)), ["RUNNING"])
        self.assertTrue(UserScenarioProgress.objects.get().completed)

    def test_search_finds_tutorials(self):
        Tutorial.objects.create(title="Logical volumes explained", slug="b9-lvm")
        data = self.client.get("/api/search/?q=logical volumes").data
        self.assertEqual([t["slug"] for t in data["tutorials"]], ["b9-lvm"])

    def test_score_trend_per_topic(self):
        campaign = InterviewCampaign.objects.create(user=self.user, title="c", round_count=3)
        for number, score in ((1, 40), (2, 70)):
            rnd = InterviewRound.objects.create(campaign=campaign, round_number=number, round_type="technical", title="r",
                                                status="completed",
                                                started_at=timezone.now() - timezone.timedelta(days=3 - number))
            InterviewMessage.objects.create(round=rnd, role="interviewer", message_type="question", content="q",
                                            metadata={"topic": "kubernetes"})
            InterviewMessage.objects.create(round=rnd, role="candidate", content="a", score=score)
        topic = topic_trend(self.user)[0]
        self.assertEqual((topic["topic"], [p["score"] for p in topic["points"]], topic["change"]), ("kubernetes", [40, 70], 30))
        self.assertEqual(self.client.get("/api/interviews/trend/").data["topics"][0]["latest"], 70)

    def test_exam_labs_can_be_flagged_and_history_lists_finished_attempts(self):
        track = CertificationTrack.objects.create(slug="b9-track", code="B9", name="B9")
        attempt = ExamAttempt.objects.create(
            user=self.user, track=track, expires_at=timezone.now() + timezone.timedelta(hours=1),
            results={"scenarios": [{"scenario_id": self.lab.id, "slug": "b9-disk", "title": "Disk", "objective_code": "o",
                                    "passed": False, "score": 0}]})
        url = f"/api/certifications/exam/{attempt.id}/flag/"
        self.assertEqual(self.client.post(url, {"slug": "nope"}, format="json").status_code, 400)
        self.assertEqual(self.client.post(url, {"slug": "b9-disk"}, format="json").data, {"flagged": ["b9-disk"]})
        lab = self.client.get(f"/api/certifications/exam/{attempt.id}/").data["scenarios"][0]
        self.assertEqual((lab["flagged"], lab["completed"]), (True, False))
        self.assertEqual(self.client.get("/api/certifications/b9-track/attempts/").data["attempts"], [])
        self.client.post(f"/api/certifications/exam/{attempt.id}/submit/")
        history = self.client.get("/api/certifications/b9-track/attempts/").data["attempts"]
        self.assertEqual((history[0]["status"], history[0]["scenarios"][0]["flagged"]), ("failed", True))


class FdeEngagementTests(TestCase):
    def test_the_engagement_is_staged_over_real_labs(self):
        from django.conf import settings

        call_command("seed_scenarios", "--dir", str(settings.BASE_DIR.parent / "scenarios"), "--merge-only", verbosity=0)
        call_command("seed_projects", verbosity=0)
        project = Project.objects.get(slug="fde-engagement-northwind")
        self.assertEqual(project.stages.count(), 4)
        self.assertEqual(project.stages.filter(lab_scenario__isnull=True).count(), 0)
        self.assertEqual(project.tasks.filter(validation_scenario__isnull=False).count(), 4)
