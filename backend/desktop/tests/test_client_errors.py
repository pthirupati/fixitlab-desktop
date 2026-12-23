from unittest import mock

from django.test import TestCase, override_settings


@override_settings(ROOT_URLCONF="config.urls_desktop")
class ClientErrorTests(TestCase):
    def test_a_crash_is_recorded_even_with_an_expired_session(self):
        with mock.patch("apps.accounts.client_errors.logger.error") as record:
            r = self.client.post("/api/client-errors/", {"message": "boom"}, content_type="application/json",
                                 HTTP_HOST="127.0.0.1", HTTP_AUTHORIZATION="Bearer expired")
        self.assertEqual((r.status_code, record.call_count), (204, 1), r.content)
