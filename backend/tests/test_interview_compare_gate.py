"""The UI must be able to learn whether recruiter comparison is available
without probing the 403-ing compare endpoint: analytics/me carries `can_compare`,
computed by the same rule the compare view enforces."""
from django.test import TestCase
from rest_framework.test import APIClient

from apps.interviews.models import InterviewInvitation
from tests import AuthMixin


class CanCompareFlagTests(TestCase, AuthMixin):
    def _client(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def _flag_and_compare_status(self, user):
        c = self._client(user)
        me = c.get("/api/interviews/analytics/me/")
        self.assertEqual(me.status_code, 200)
        return me.json()["can_compare"], c.get("/api/interviews/analytics/compare/").status_code

    def test_ordinary_user_is_flagged_false_and_compare_is_403(self):
        self.assertEqual(self._flag_and_compare_status(self.create_user("free@example.test")), (False, 403))

    def test_inviting_someone_flips_flag_and_compare_opens(self):
        u = self.create_user("rec@example.test")
        InterviewInvitation.objects.create(created_by=u, role_title="SRE")
        self.assertEqual(self._flag_and_compare_status(u), (True, 200))

    def test_staff_is_flagged_true(self):
        u = self.create_user("staff@example.test", is_staff=True)
        self.assertEqual(self._flag_and_compare_status(u), (True, 200))
