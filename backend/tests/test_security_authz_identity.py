"""Security audit 2026-10: public surfaces must never expose a user's email.

``RegisterSerializer.create`` sets ``username = email`` so the default username of
every self-registered account IS the user's email address. Several anonymous
endpoints echoed ``username`` verbatim (leaderboard, ratings, community authors,
certificate verification), publishing the email address and id of every ranked /
posting / certified user.
"""
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import Profile
from apps.community.models import Thread
from apps.progress.models import UserScenarioProgress
from apps.question_bank.models import Scenario, Technology
from apps.ratings.models import Rating
from common.identity import public_handle, public_holder_name

User = get_user_model()
SECRET_EMAIL = "private.person@example.org"


class PublicHandleUnitTests(TestCase):
    def test_email_is_reduced_to_local_part(self):
        self.assertEqual(public_handle(SECRET_EMAIL), "private.person")

    def test_plain_username_unchanged(self):
        self.assertEqual(public_handle("alice"), "alice")

    def test_empty_falls_back(self):
        self.assertEqual(public_handle(""), "learner")
        self.assertEqual(public_handle(None), "learner")

    def test_holder_name_never_contains_at(self):
        self.assertNotIn("@", public_holder_name(SECRET_EMAIL))
        self.assertEqual(public_holder_name("Ada Lovelace"), "Ada Lovelace")


class AnonymousEndpointsDoNotLeakEmailTests(TestCase):
    def setUp(self):
        cache.clear()
        self.tech = Technology.objects.create(name="PiiTech", slug="pii-tech")
        self.scenario = Scenario.objects.create(
            title="Pii lab", slug="pii-lab", technology=self.tech, difficulty="easy"
        )
        # Exactly what RegisterSerializer.create produces.
        self.user = User.objects.create_user(
            username=SECRET_EMAIL, email=SECRET_EMAIL, password="Str0ng-Pass-1!x"
        )
        Profile.objects.get_or_create(user=self.user)
        self.anon = APIClient()

    def tearDown(self):
        cache.clear()

    def test_leaderboard_all_time_hides_email(self):
        UserScenarioProgress.objects.create(
            user=self.user, scenario=self.scenario, completed=True, best_score=90, best_time=10
        )
        resp = self.anon.get("/api/leaderboard/")
        self.assertEqual(resp.status_code, 200)
        self.assertGreaterEqual(len(resp.json()["leaderboard"]), 1)
        self.assertNotIn(SECRET_EMAIL, resp.content.decode())
        self.assertNotIn("@", resp.content.decode())

    def test_leaderboard_user_rank_still_matches_logged_in_user(self):
        UserScenarioProgress.objects.create(
            user=self.user, scenario=self.scenario, completed=True, best_score=90, best_time=10
        )
        c = APIClient()
        c.force_authenticate(self.user)
        resp = c.get("/api/leaderboard/")
        self.assertIsNotNone(resp.json()["user_rank"])
        self.assertNotIn("@", resp.content.decode())

    def test_ratings_list_hides_email(self):
        Rating.objects.create(
            user=self.user, rating_type="platform", score=5, review="Great platform"
        )
        resp = self.anon.get("/api/ratings/?type=platform")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn(SECRET_EMAIL, resp.content.decode())

    def test_community_thread_list_and_detail_hide_email(self):
        t = Thread.objects.create(
            author=self.user, title="Help", body="please", technology=self.tech
        )
        listing = self.anon.get("/api/community/threads/")
        self.assertEqual(listing.status_code, 200)
        self.assertNotIn(SECRET_EMAIL, listing.content.decode())
        detail = self.anon.get(f"/api/community/threads/{t.id}/")
        self.assertEqual(detail.status_code, 200)
        self.assertNotIn(SECRET_EMAIL, detail.content.decode())

    def test_certification_cert_holder_defaults_to_non_email(self):
        from apps.certifications.views import ExamSubmitView  # noqa: F401  (import check)
        from apps.certifications.models import CertEarnedCertificate  # noqa: F401
        self.assertNotIn("@", public_holder_name(self.user.get_full_name() or self.user.username))
