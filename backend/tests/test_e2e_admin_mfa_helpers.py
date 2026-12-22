"""The post-deploy API E2E signs in the staff admin through MFA (scripts/e2e_production_test.py).

Staff MFA is mandatory outside DEBUG, so the E2E admin either has a TOTP device (SUPERUSER_TOTP_SECRET) or its admin checks must say
loudly that they did not run. The TOTP helper is a standalone RFC 6238 implementation (the E2E runs against a remote host and cannot
import the server's MfaDevice), so it is pinned against pyotp, the library the server verifies with.
"""
import importlib.util
import sys
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

ROOT = Path(settings.BASE_DIR).parent


def _load():
    scripts = str(ROOT / "scripts")
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    spec = importlib.util.spec_from_file_location("e2e_production_test_under_test", ROOT / "scripts" / "e2e_production_test.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # @dataclass resolves annotations through sys.modules
    spec.loader.exec_module(mod)
    return mod


class TotpHelperTests(SimpleTestCase):
    def test_matches_pyotp_across_secrets_and_times(self):
        import pyotp

        mod = _load()
        for secret in ("JBSWY3DPEHPK3PXP", "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", "MFRGGZDFMZTWQ2LK"):
            for now in (0, 59, 1_700_000_000, 1_900_000_029):
                self.assertEqual(mod._totp(secret, now), pyotp.TOTP(secret, digits=6, interval=30).at(now), (secret, now))

    def test_rfc6238_sha1_vector(self):
        # RFC 6238 appendix B, SHA-1, secret "12345678901234567890" (base32 GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ), T=59 -> 94287082 (8 digits).
        mod = _load()
        self.assertEqual(mod._totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 59, digits=8), "94287082")


class AdminBlockedReportingTests(SimpleTestCase):
    def test_blocked_admin_checks_skip_by_default_and_fail_when_required(self):
        import os
        from unittest import mock

        mod = _load()
        suite = mod.Suite()
        with mock.patch.dict(os.environ, {"E2E_REQUIRE_ADMIN_API": "0"}):
            mod.admin_api_blocked(suite, "Admin tabs", "mfa_enrollment_required")
        self.assertEqual(suite.failed, [])
        self.assertIn("NOT VERIFIED", suite.results[-1].detail)
        with mock.patch.dict(os.environ, {"E2E_REQUIRE_ADMIN_API": "1"}):
            mod.admin_api_blocked(suite, "Admin tabs", "mfa_secret_missing")
        self.assertEqual(len(suite.failed), 1)
