"""Security audit 2026-10: session / credential lifecycle.

* Password change must revoke refresh tokens (a stolen refresh token used to mint
  fresh, session-registered access tokens after the victim changed their password).
* Password reset must apply the same policy as registration / change-password.
* Reset tokens are single use even under a race.
* Logout must kill the access token's session, not only blacklist the refresh token.
* Login must not reveal account existence through response time.
* A profile username must not be able to squat another person's email.
"""
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from apps.accounts.models import PasswordResetToken
from common.security import SessionTracker, TokenHelper

User = get_user_model()
GOOD_PW = "Str0ng-Pass-1!xyz"
NEW_PW = "An0ther-Str0ng-Pass!"


class ChangePasswordRevokesRefreshTokensTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("a@example.com", "a@example.com", GOOD_PW)

    def test_stolen_refresh_token_is_dead_after_password_change(self):
        toks = TokenHelper.create_tokens_with_session(self.user)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {toks['access']}")
        resp = c.post(
            "/api/auth/change-password/",
            {"old_password": GOOD_PW, "new_password": NEW_PW},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        attacker = APIClient()
        refreshed = attacker.post("/api/auth/refresh/", {"refresh": toks["refresh"]}, format="json")
        self.assertEqual(refreshed.status_code, 401, refreshed.content)


class ResetPasswordPolicyTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("b@example.com", "b@example.com", GOOD_PW)

    def _token(self):
        _, raw = PasswordResetToken.generate_token(self.user)
        return raw

    def test_weak_password_rejected_on_reset(self):
        for weak in ("12345678", "password1", "b@example.com"):
            resp = APIClient().post(
                "/api/auth/reset-password/", {"token": self._token(), "new_password": weak}, format="json"
            )
            self.assertEqual(resp.status_code, 400, weak)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(GOOD_PW))

    def test_strong_password_accepted_and_token_single_use(self):
        raw = self._token()
        ok = APIClient().post(
            "/api/auth/reset-password/", {"token": raw, "new_password": NEW_PW}, format="json"
        )
        self.assertEqual(ok.status_code, 200, ok.content)
        again = APIClient().post(
            "/api/auth/reset-password/", {"token": raw, "new_password": "Third-Str0ng-Pass!!"}, format="json"
        )
        self.assertEqual(again.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PW))

    def test_reset_token_consumed_atomically(self):
        """The token must be claimed with a conditional UPDATE, not read-then-write."""
        raw = self._token()
        real = PasswordResetToken.verify_token(raw)
        # Simulate a concurrent request that already consumed the token between
        # verify_token() and the write: the view must refuse.
        PasswordResetToken.objects.filter(pk=real.pk).update(used=True)
        with mock.patch.object(PasswordResetToken, "verify_token", return_value=real):
            resp = APIClient().post(
                "/api/auth/reset-password/", {"token": raw, "new_password": NEW_PW}, format="json"
            )
        self.assertEqual(resp.status_code, 400)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(GOOD_PW))


class LogoutKillsAccessSessionTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("c@example.com", "c@example.com", GOOD_PW)

    def test_access_token_rejected_after_logout_even_for_only_session(self):
        toks = TokenHelper.create_tokens_with_session(self.user)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {toks['access']}")
        self.assertEqual(c.get("/api/auth/profile/").status_code, 200)
        out = c.post("/api/auth/logout/", {"refresh": toks["refresh"]}, format="json")
        self.assertEqual(out.status_code, 200)
        self.assertEqual(c.get("/api/auth/profile/").status_code, 401)

    def test_logout_leaves_other_devices_signed_in(self):
        a = TokenHelper.create_tokens_with_session(self.user)
        b = TokenHelper.create_tokens_with_session(self.user)
        ca = APIClient()
        ca.credentials(HTTP_AUTHORIZATION=f"Bearer {a['access']}")
        cb = APIClient()
        cb.credentials(HTTP_AUTHORIZATION=f"Bearer {b['access']}")
        ca.post("/api/auth/logout/", {"refresh": a["refresh"]}, format="json")
        self.assertEqual(ca.get("/api/auth/profile/").status_code, 401)
        self.assertEqual(cb.get("/api/auth/profile/").status_code, 200)

    def test_new_login_after_sole_session_logout_works(self):
        toks = TokenHelper.create_tokens_with_session(self.user)
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION=f"Bearer {toks['access']}")
        c.post("/api/auth/logout/", {"refresh": toks["refresh"]}, format="json")
        again = APIClient().post(
            "/api/auth/login/", {"email": "c@example.com", "password": GOOD_PW}, format="json"
        )
        self.assertEqual(again.status_code, 200)
        c2 = APIClient()
        c2.credentials(HTTP_AUTHORIZATION=f"Bearer {again.json()['access']}")
        self.assertEqual(c2.get("/api/auth/profile/").status_code, 200)


class LoginTimingTests(TestCase):
    def test_unknown_email_still_burns_a_password_hash(self):
        with mock.patch("apps.accounts.views._burn_password_hash") as burn:
            resp = APIClient().post(
                "/api/auth/login/", {"email": "nobody@example.com", "password": "whatever-1"}, format="json"
            )
        self.assertEqual(resp.status_code, 401)
        burn.assert_called_once()


class UsernameSquattingTests(TestCase):
    def setUp(self):
        self.attacker = User.objects.create_user("atk", "atk@example.com", GOOD_PW)
        self.victim_email = "victim@example.com"

    def test_cannot_take_an_email_shaped_username_that_is_not_yours(self):
        c = APIClient()
        c.force_authenticate(self.attacker)
        resp = c.put("/api/auth/profile/", {"username": self.victim_email}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.attacker.refresh_from_db()
        self.assertEqual(self.attacker.username, "atk")

    def test_can_still_keep_own_email_as_username_and_pick_plain_names(self):
        c = APIClient()
        c.force_authenticate(self.attacker)
        self.assertEqual(c.put("/api/auth/profile/", {"username": "atk-renamed"}, format="json").status_code, 200)
        self.assertEqual(
            c.put("/api/auth/profile/", {"username": "atk@example.com"}, format="json").status_code, 200
        )
