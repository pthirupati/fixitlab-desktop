"""Security hardening pass 2, item 3: starting a round re-checks entitlement.

Product rule (documented in docs/security-audit.md): the credit is consumed when the
campaign is created, so a campaign made while entitled stays startable for a short
grace window (INTERVIEW_START_GRACE_DAYS, default 7) and a round already in progress
may always be resumed. Beyond that, a round that has not started needs current
interview access. When the platform kill switch is off, only staff may start.
"""
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.interviews.models import (
    InterviewCampaign,
    InterviewPlatformSettings,
    InterviewRound,
)

User = get_user_model()
ACCESS = "apps.interviews.views.user_has_interview_access"


class RoundStartEntitlementTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="lapse", email="lapse@example.com", password="Str0ng-Pass-1"
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _round(self, age_days=0, status="scheduled", user=None):
        campaign = InterviewCampaign.objects.create(
            user=user or self.user, title="t", status="scheduled", experience_level="mid"
        )
        if age_days:
            InterviewCampaign.objects.filter(pk=campaign.pk).update(
                created_at=timezone.now() - timedelta(days=age_days)
            )
        return InterviewRound.objects.create(
            campaign=campaign, round_number=1, round_type="technical", title="r",
            status=status, duration_minutes=30,
        )

    def _start(self, rnd):
        return self.client.post(
            f"/api/interviews/rounds/{rnd.id}/start/", {}, format="json"
        )

    def test_stale_campaign_cannot_start_after_entitlement_lapses(self):
        rnd = self._round(age_days=30)
        with mock.patch(ACCESS, return_value=False):
            resp = self._start(rnd)
        self.assertEqual(resp.status_code, 403, resp.content)
        self.assertEqual(resp.json().get("code"), "SUBSCRIPTION_REQUIRED")

    def test_fresh_campaign_is_honoured_within_the_grace_window(self):
        rnd = self._round(age_days=1)
        with mock.patch(ACCESS, return_value=False):
            resp = self._start(rnd)
        self.assertNotEqual(resp.status_code, 403, resp.content)

    def test_in_progress_round_can_always_be_resumed(self):
        rnd = self._round(age_days=30, status="in_progress")
        with mock.patch(ACCESS, return_value=False):
            resp = self._start(rnd)
        self.assertNotEqual(resp.status_code, 403, resp.content)

    def test_platform_kill_switch_blocks_even_a_fresh_round(self):
        settings_row, _ = InterviewPlatformSettings.objects.get_or_create(pk=1)
        settings_row.enabled = False
        settings_row.save()
        rnd = self._round(age_days=0)
        resp = self._start(rnd)
        self.assertEqual(resp.status_code, 403, resp.content)

    def test_staff_are_not_blocked(self):
        staff = User.objects.create_user(
            username="stf", email="stf@example.com", password="Str0ng-Pass-1",
            is_staff=True,
        )
        self.client.force_authenticate(user=staff)
        rnd = self._round(age_days=30, user=staff)
        with mock.patch(ACCESS, return_value=False):
            resp = self._start(rnd)
        self.assertNotEqual(resp.status_code, 403, resp.content)
