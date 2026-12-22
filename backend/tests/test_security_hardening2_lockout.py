"""Security hardening pass 2, item 2: per-account progressive login lockout.

The IP+email login throttle does not cap credential guessing spread over many IPs.
These tests pin the per-account control: it keys on the email alone, is checked
before the password (so a correct guess during a lock is refused too), answers
identically for real and unknown emails, backs off progressively up to a short cap
(so an attacker cannot lock a victim out for long), resets on success, and has an
admin unlock path.
"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

User = get_user_model()
PASSWORD = "Str0ng-Pass-1"
URL = "/api/auth/login/"


class LoginLockoutTests(TestCase):
    def setUp(self):
        cache.clear()
        self.alice = User.objects.create_user(
            username="alice", email="alice@example.com", password=PASSWORD
        )
        self.client = APIClient()

    def _login(self, email, password, ip="10.0.0.1"):
        return APIClient().post(  # fresh client: no cookies from earlier logins
            URL, {"email": email, "password": password}, format="json",
            REMOTE_ADDR=ip,
        )

    def _spray(self, email, n, start=1):
        """n wrong guesses, every one from a different IP."""
        last = None
        for i in range(start, start + n):
            last = self._login(email, "wrong-password", ip=f"198.51.100.{i}")
        return last

    def test_guessing_spread_across_ips_locks_the_account(self):
        self._spray("alice@example.com", 12)
        resp = self._login("alice@example.com", PASSWORD, ip="203.0.113.77")
        self.assertEqual(resp.status_code, 429, "no per-account lockout")
        self.assertIn("Retry-After", resp)
        self.assertLessEqual(int(resp["Retry-After"]), 900)

    def test_unknown_email_is_locked_identically(self):
        self._spray("alice@example.com", 12)
        self._spray("ghost@example.com", 12)
        real = self._login("alice@example.com", PASSWORD, ip="203.0.113.1")
        ghost = self._login("ghost@example.com", PASSWORD, ip="203.0.113.2")
        self.assertEqual(real.status_code, ghost.status_code)
        self.assertEqual(real.json(), ghost.json())

    def test_lock_message_is_generic(self):
        self._spray("alice@example.com", 12)
        body = self._login("alice@example.com", PASSWORD).json()["error"].lower()
        self.assertNotIn("alice", body)
        self.assertNotIn("locked", body)

    def test_success_resets_the_counter(self):
        self._spray("alice@example.com", 4)
        self.assertEqual(self._login("alice@example.com", PASSWORD).status_code, 200)
        self._spray("alice@example.com", 4, start=50)
        self.assertEqual(self._login("alice@example.com", PASSWORD).status_code, 200)

    def test_failures_below_threshold_do_not_lock(self):
        self._spray("alice@example.com", 4)
        self.assertEqual(self._login("alice@example.com", PASSWORD).status_code, 200)

    def test_backoff_is_progressive_and_capped(self):
        from apps.accounts import login_lockout as lo

        clock = [1_000_000.0]
        waits = []
        with mock.patch.object(lo, "_now", lambda: clock[0]):
            for _ in range(12):
                for i in range(30):
                    r = self._login("alice@example.com", "wrong-password", ip=f"192.0.2.{i}")
                    if r.status_code == 429:
                        waits.append(int(r["Retry-After"]))
                        clock[0] += waits[-1] + 1  # wait the lock out
                        break
        self.assertGreaterEqual(len(waits), 3)
        self.assertGreater(waits[1], waits[0], "backoff did not grow")
        self.assertLessEqual(max(waits), 900, "cooldown is not capped")

    def test_lock_expires(self):
        from apps.accounts import login_lockout as lo

        clock = [2_000_000.0]
        with mock.patch.object(lo, "_now", lambda: clock[0]):
            self._spray("alice@example.com", 12)
            r = self._login("alice@example.com", PASSWORD)
            self.assertEqual(r.status_code, 429)
            clock[0] += int(r["Retry-After"]) + 1
            self.assertEqual(self._login("alice@example.com", PASSWORD).status_code, 200)

    def test_admin_can_unlock(self):
        self._spray("alice@example.com", 12)
        admin = User.objects.create_user(
            username="root", email="root@example.com", password=PASSWORD,
            is_staff=True, is_superuser=True,
        )
        ac = APIClient()
        ac.force_authenticate(admin)
        resp = ac.post(f"/api/admin/users/{self.alice.pk}/unlock-login/")
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(self._login("alice@example.com", PASSWORD).status_code, 200)

    def test_non_admin_cannot_unlock(self):
        learner = User.objects.create_user(
            username="bob", email="bob@example.com", password=PASSWORD
        )
        c = APIClient()
        c.force_authenticate(learner)
        resp = c.post(f"/api/admin/users/{self.alice.pk}/unlock-login/")
        self.assertIn(resp.status_code, (401, 403))

    def test_staff_cannot_unlock_a_superuser(self):
        boss = User.objects.create_user(
            username="boss", email="boss@example.com", password=PASSWORD,
            is_staff=True, is_superuser=True,
        )
        staff = User.objects.create_user(
            username="st", email="st@example.com", password=PASSWORD, is_staff=True,
        )
        c = APIClient()
        c.force_authenticate(staff)
        self.assertEqual(
            c.post(f"/api/admin/users/{boss.pk}/unlock-login/").status_code, 403
        )
