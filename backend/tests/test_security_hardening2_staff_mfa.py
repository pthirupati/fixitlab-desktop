"""Security hardening pass 2, item 4: staff need MFA enrolled to use the admin API.

Login still succeeds for an unenrolled staff account (so they can reach the MFA
setup panel); what is refused is the privileged API, with a stable 403 code
(`mfa_enrollment_required`) the frontend handles. Enforcement is the
`ADMIN_REQUIRE_MFA` setting (default on outside DEBUG, so the wider test suite,
which runs with DEBUG on, is unaffected); these tests turn it on explicitly.
"""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.accounts.mfa_models import MfaDevice

User = get_user_model()
PW = "Str0ng-Pass-1"


@override_settings(ADMIN_REQUIRE_MFA=True)
class StaffMfaEnforcementTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username="st", email="st@example.com", password=PW, is_staff=True
        )
        self.learner = User.objects.create_user(
            username="ln", email="ln@example.com", password=PW
        )

    def _get(self, user, url):
        c = APIClient()
        c.force_authenticate(user)
        return c.get(url)

    def test_unenrolled_staff_get_a_clear_403_code(self):
        for url in ("/api/admin/users/", "/api/billing/subscription-logs/"):
            resp = self._get(self.staff, url)
            self.assertEqual(resp.status_code, 403, url)
            self.assertEqual(resp.json().get("code"), "mfa_enrollment_required", url)

    def test_pending_unconfirmed_device_does_not_count(self):
        MfaDevice.objects.create(user=self.staff, secret="JBSWY3DPEHPK3PXP", enabled=False)
        resp = self._get(self.staff, "/api/admin/users/")
        self.assertEqual(resp.json().get("code"), "mfa_enrollment_required")

    def test_enrolled_staff_pass(self):
        MfaDevice.objects.create(user=self.staff, secret="JBSWY3DPEHPK3PXP", enabled=True)
        self.assertEqual(self._get(self.staff, "/api/admin/users/").status_code, 200)

    def test_learner_is_refused_without_the_mfa_hint(self):
        resp = self._get(self.learner, "/api/admin/users/")
        self.assertEqual(resp.status_code, 403)
        self.assertNotEqual(resp.json().get("code"), "mfa_enrollment_required")

    def test_mfa_setup_endpoints_stay_reachable_for_unenrolled_staff(self):
        c = APIClient()
        c.force_authenticate(self.staff)
        resp = c.get("/api/auth/mfa/status/")
        self.assertNotEqual(resp.json().get("code") if resp.status_code == 403 else None,
                            "mfa_enrollment_required")
        self.assertNotEqual(resp.status_code, 403)

    def test_monitoring_peer_token_still_works_without_a_session(self):
        with override_settings(MONITORING_AGENT_TOKEN="peer-token-for-test"):
            resp = APIClient().get(
                "/api/admin/monitoring/metrics/", HTTP_X_MONITORING_TOKEN="peer-token-for-test"
            )
        self.assertEqual(resp.status_code, 200)

    def test_monitoring_route_requires_mfa_for_staff_sessions(self):
        resp = self._get(self.staff, "/api/admin/monitoring/metrics/")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json().get("code"), "mfa_enrollment_required")


class SettingOffLeavesExistingBehaviour(TestCase):
    @override_settings(ADMIN_REQUIRE_MFA=False)
    def test_disabled_setting_allows_unenrolled_staff(self):
        staff = User.objects.create_user(
            username="s2", email="s2@example.com", password=PW, is_staff=True
        )
        c = APIClient()
        c.force_authenticate(staff)
        self.assertEqual(c.get("/api/admin/users/").status_code, 200)
