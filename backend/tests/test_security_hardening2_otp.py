"""Security hardening pass 2, item 1: the OTP attempt cap must be atomic.

`EmailVerificationOTP.verify` used to read `attempts`, add one in Python and save.
Parallel requests that all read the same value each wrote the same +1, so the
5-attempt cap on a 6-digit code could be exceeded. The race is reproduced
deterministically by handing every caller a stale copy of the row (exactly what two
concurrent requests see); the cap has to hold in the database, not in Python.
"""
from unittest import mock

from django.test import TestCase

from apps.accounts.models import EmailVerificationOTP


class OtpAttemptCapIsAtomicTests(TestCase):
    def setUp(self):
        self.instance, self.code, self.token = EmailVerificationOTP.generate(
            "race@example.com"
        )

    def test_stale_reads_cannot_exceed_the_attempt_cap(self):
        stale = EmailVerificationOTP.objects.get(pk=self.instance.pk)
        wrong = "000000" if self.code != "000000" else "111111"
        def _snapshot(*a, **kw):
            return EmailVerificationOTP(
                pk=stale.pk, email=stale.email, code_hash=stale.code_hash,
                session_token=stale.session_token, expires_at=stale.expires_at,
                verified=False, attempts=0,
            )

        stale_get = _snapshot

        with mock.patch.object(EmailVerificationOTP.objects, "get", side_effect=stale_get):
            for _ in range(20):
                EmailVerificationOTP.verify(self.token, wrong)

        self.instance.refresh_from_db()
        self.assertLessEqual(self.instance.attempts, 5)
        # After the cap is spent the CORRECT code must be refused too.
        with mock.patch.object(EmailVerificationOTP.objects, "get", side_effect=stale_get):
            result, error = EmailVerificationOTP.verify(self.token, self.code)
        self.assertIsNone(result, "correct code accepted after the attempt cap was spent")
        self.instance.refresh_from_db()
        self.assertFalse(self.instance.verified)

    def test_normal_flow_still_works(self):
        result, error = EmailVerificationOTP.verify(self.token, self.code)
        self.assertIsNotNone(result, error)
        again, error = EmailVerificationOTP.verify(self.token, self.code)
        self.assertIsNone(again)

    def test_remaining_attempt_messages(self):
        wrong = "000000" if self.code != "000000" else "111111"
        _, msg = EmailVerificationOTP.verify(self.token, wrong)
        self.assertIn("4 attempts remaining", msg)
        for _ in range(4):
            _, msg = EmailVerificationOTP.verify(self.token, wrong)
        self.assertIn("Too many failed attempts", msg)


class SendOtpEnumerationCapTests(TestCase):
    """Item 8 (accepted risk): 'email already registered' stays, so the throttle is
    the compensating control. Pin that the existing-email answer is rate limited."""

    def test_existing_email_probes_are_throttled(self):
        from django.contrib.auth import get_user_model
        from rest_framework.test import APIClient

        from common.testing import real_throttling

        get_user_model().objects.create_user(
            username="taken", email="taken@example.com", password="Str0ng-Pass-1"
        )
        codes = []
        with real_throttling(otp="3/minute"):
            for _ in range(6):
                codes.append(
                    APIClient().post(
                        "/api/auth/send-otp/", {"email": "taken@example.com"}, format="json"
                    ).status_code
                )
        self.assertIn(429, codes, codes)
