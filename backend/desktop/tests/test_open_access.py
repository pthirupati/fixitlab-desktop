"""Regression: the desktop app has no free/paid concept. Every scenario is open."""
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.question_bank.models import Scenario, Technology
from desktop.local_user import ensure_local_user


@override_settings(ROOT_URLCONF="config.urls_desktop", DESKTOP_MODE=True)
class OpenAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = ensure_local_user()
        cls.paid = Technology.objects.create(name="Paid Tech", price=999, is_free=False)
        cls.free = Technology.objects.create(name="Free Tech", price=0, is_free=True)
        cls.scenarios = []
        for tech in (cls.paid, cls.free):
            for flag in (False, True):
                cls.scenarios.append(Scenario.objects.create(
                    title=f"{tech.name} {flag}", slug=f"s-{tech.slug}-{flag}".lower(),
                    technology=tech, description="d", objectives=["o"], is_free=flag, is_active=True,
                ))

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_list_marks_every_scenario_accessible(self):
        r = self.client.get("/api/scenarios/?page_size=100")
        self.assertEqual(r.status_code, 200, r.content)
        results = r.json()["results"] if isinstance(r.json(), dict) else r.json()
        self.assertGreaterEqual(len(results), len(self.scenarios))
        for item in results:
            self.assertTrue(item.get("is_accessible"), item.get("slug"))

    def test_detail_is_full_and_accessible_for_every_scenario(self):
        for sc in self.scenarios:
            r = self.client.get(f"/api/scenarios/{sc.slug}/")
            self.assertEqual(r.status_code, 200, sc.slug)
            d = r.json()
            self.assertTrue(d["is_accessible"], sc.slug)
            self.assertFalse(d.get("subscription_required"), sc.slug)
            self.assertEqual(d["description"], "d", sc.slug)

    def test_anonymous_requests_are_open_too(self):
        r = APIClient().get(f"/api/scenarios/{self.scenarios[0].slug}/")
        self.assertTrue(r.json()["is_accessible"])

    def test_every_scenario_passes_the_lab_start_gate(self):
        from apps.labs.start_gates import lab_start_block_reason

        for sc in self.scenarios:
            reason = lab_start_block_reason(self.user, sc)
            self.assertNotEqual((reason or {}).get("code"), "SUBSCRIPTION_REQUIRED", sc.slug)
            self.assertNotEqual((reason or {}).get("code"), "LIMIT_REACHED", sc.slug)

    def test_no_daily_or_extension_or_interview_or_cert_limits(self):
        from apps.billing.services import can_extend_lab, can_start_lab
        from apps.certifications.services.access import user_has_cert_scenario_access
        from apps.interviews.services.entitlements import consume_interview_credit, user_has_interview_access

        self.assertTrue(can_start_lab(self.user, 100000))
        self.assertTrue(can_extend_lab(self.user, 100000))
        self.assertTrue(user_has_interview_access(self.user))
        self.assertTrue(consume_interview_credit(self.user))
        self.assertTrue(user_has_cert_scenario_access(self.user, self.scenarios[0]))


class ComplimentaryOnlyTests(TestCase):
    """Even without DESKTOP_MODE the local user's complimentary flag opens every gate."""

    def test_paid_scenario_start_gate(self):
        from apps.labs.start_gates import lab_start_block_reason

        user = ensure_local_user()
        tech = Technology.objects.create(name="Paid2", price=500, is_free=False)
        sc = Scenario.objects.create(title="p", slug="p-2", technology=tech, description="d",
                                     objectives=["o"], is_free=False)
        self.assertNotEqual((lab_start_block_reason(user, sc) or {}).get("code"), "SUBSCRIPTION_REQUIRED")
