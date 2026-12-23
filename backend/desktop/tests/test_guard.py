import os
import tempfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase, override_settings

from desktop.guard import refusal

GUARD = "desktop.guard.LocalGuardMiddleware"


@override_settings(ROOT_URLCONF="config.urls_desktop", DESKTOP_MODE=True, DATA_DIR=Path(tempfile.gettempdir()),
                   MIDDLEWARE=[GUARD, *[m for m in settings.MIDDLEWARE if m != GUARD]])
class GuardTests(SimpleTestCase):
    def test_web_page_cannot_post_code_to_the_engine(self):
        r = self.client.post("/api/playgrounds/python/run/", {"input": "print(1)"},
                             HTTP_HOST="127.0.0.1", HTTP_ORIGIN="https://evil.example",
                             HTTP_SEC_FETCH_SITE="cross-site")
        self.assertEqual(r.status_code, 403)

    def test_launch_token_is_required_when_the_shell_sets_one(self):
        with mock.patch.dict(os.environ, {"FIXITLAB_LAUNCH_TOKEN": "s3cret"}):
            self.assertEqual(self.client.get("/api/desktop/status/", HTTP_HOST="127.0.0.1").status_code, 403)
            ok = self.client.get("/api/desktop/status/", HTTP_HOST="127.0.0.1", HTTP_X_FIXITLAB_TOKEN="s3cret")
            self.assertEqual(ok.status_code, 200)

    def test_rules(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(refusal("POST", "/api/x/", "127.0.0.1:1", "http://127.0.0.1:1", "same-origin", ""), "")
            self.assertEqual(refusal("GET", "/dashboard", "127.0.0.1:1", "", "cross-site", ""), "")
            self.assertTrue(refusal("GET", "/ws/x/", "127.0.0.1:1", "http://localhost:5173", "same-site", ""))
