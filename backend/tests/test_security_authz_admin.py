"""Security audit 2026-10: staff-vs-superuser separation in the admin API.

``IsPlatformAdmin`` is ``is_staff``. A plain staff account (no ``is_superuser``)
could previously reset a SUPERUSER's password, deactivate or delete other admins
and rewrite the platform's env secrets in Vault. Each of those is a
staff -> superuser privilege escalation (or an admin lock-out).
"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

User = get_user_model()
NEW_PW = "Tr0ub4dor-and-Three-9"


class StaffCannotTouchSuperusersTests(TestCase):
    def setUp(self):
        self.root = User.objects.create_user(
            "root@example.com", "root@example.com", "Rootpass-12345!", is_staff=True, is_superuser=True
        )
        self.staff = User.objects.create_user(
            "staff@example.com", "staff@example.com", "Staffpass-12345!", is_staff=True
        )
        self.other_staff = User.objects.create_user(
            "staff2@example.com", "staff2@example.com", "Staffpass-12345!", is_staff=True
        )
        self.learner = User.objects.create_user(
            "learner@example.com", "learner@example.com", "Learnerpass-12345!"
        )
        self.c = APIClient()
        self.c.force_authenticate(self.staff)

    def test_staff_cannot_reset_superuser_password(self):
        resp = self.c.put(f"/api/admin/users/{self.root.id}/", {"new_password": NEW_PW}, format="json")
        self.assertEqual(resp.status_code, 403)
        self.root.refresh_from_db()
        self.assertFalse(self.root.check_password(NEW_PW))

    def test_staff_cannot_reset_other_staff_password(self):
        resp = self.c.put(f"/api/admin/users/{self.other_staff.id}/", {"new_password": NEW_PW}, format="json")
        self.assertEqual(resp.status_code, 403)
        self.other_staff.refresh_from_db()
        self.assertFalse(self.other_staff.check_password(NEW_PW))

    def test_staff_cannot_deactivate_superuser(self):
        resp = self.c.put(f"/api/admin/users/{self.root.id}/", {"is_active": False}, format="json")
        self.assertEqual(resp.status_code, 403)
        self.root.refresh_from_db()
        self.assertTrue(self.root.is_active)

    def test_staff_cannot_delete_other_staff(self):
        resp = self.c.delete(f"/api/admin/users/{self.other_staff.id}/")
        self.assertEqual(resp.status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.other_staff.pk).exists())

    def test_staff_bulk_cannot_deactivate_or_delete_staff(self):
        for action in ("deactivate", "delete"):
            resp = self.c.post(
                "/api/admin/users/bulk/",
                {"action": action, "user_ids": [self.other_staff.id]},
                format="json",
            )
            self.assertEqual(resp.status_code, 400, action)
        self.other_staff.refresh_from_db()
        self.assertTrue(self.other_staff.is_active)

    def test_staff_block_user_action_cannot_target_superuser(self):
        resp = self.c.post(
            "/api/admin/security/actions/",
            {"action": "block_user", "user_id": self.root.id},
            format="json",
        )
        self.assertEqual(resp.status_code, 403)
        self.root.refresh_from_db()
        self.assertTrue(self.root.is_active)

    def test_staff_can_still_manage_ordinary_learners(self):
        resp = self.c.put(f"/api/admin/users/{self.learner.id}/", {"new_password": NEW_PW}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.learner.refresh_from_db()
        self.assertTrue(self.learner.check_password(NEW_PW))
        resp = self.c.put(f"/api/admin/users/{self.learner.id}/", {"is_active": False}, format="json")
        self.assertEqual(resp.status_code, 200)

    def test_superuser_can_still_manage_staff(self):
        c = APIClient()
        c.force_authenticate(self.root)
        resp = c.put(f"/api/admin/users/{self.other_staff.id}/", {"new_password": NEW_PW}, format="json")
        self.assertEqual(resp.status_code, 200)

    def test_admin_password_reset_revokes_existing_sessions(self):
        with mock.patch("apps.adminpanel.views.SessionTracker") as tracker, mock.patch(
            "apps.accounts.views._blacklist_all_refresh_tokens"
        ) as blacklist:
            resp = self.c.put(f"/api/admin/users/{self.learner.id}/", {"new_password": NEW_PW}, format="json")
        self.assertEqual(resp.status_code, 200)
        tracker.invalidate_all_sessions.assert_called_once_with(self.learner.id)
        blacklist.assert_called_once()


class EnvSecretsWriteIsSuperuserOnlyTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            "s@example.com", "s@example.com", "Staffpass-12345!", is_staff=True
        )
        self.root = User.objects.create_user(
            "r@example.com", "r@example.com", "Rootpass-12345!", is_staff=True, is_superuser=True
        )

    def test_staff_cannot_write_env_secrets(self):
        c = APIClient()
        c.force_authenticate(self.staff)
        with mock.patch("apps.adminpanel.views._vault_write_secrets") as write:
            resp = c.post("/api/admin/env-secrets/", {"updates": {"JWT_HS256_SECRET": "x" * 40}}, format="json")
        self.assertEqual(resp.status_code, 403)
        write.assert_not_called()
