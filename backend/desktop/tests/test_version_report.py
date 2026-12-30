import json
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from desktop import config_store, version_report

_TMP = tempfile.mkdtemp(prefix="fxl-vr-")


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def day(month, d=1):
    return datetime(2027, month, d, tzinfo=timezone.utc)


@override_settings(ROOT_URLCONF="config.urls_desktop", DATA_DIR=Path(_TMP), FIXITLAB_APP_VERSION="1.5.0",
                   VERSION_REPORT_URL="https://example.invalid/api/version-report")
class VersionReportTests(TestCase):
    def setUp(self):
        for name in ("config.json", "version_report.json"):
            (Path(_TMP) / name).unlink(missing_ok=True)
        patcher = mock.patch.object(version_report, "_post")
        self.post = patcher.start()
        self.addCleanup(patcher.stop)

    def agree(self, answer="yes"):
        config_store.save({"version_report": answer})

    def test_nothing_is_sent_without_a_yes(self):
        self.assertEqual(config_store.load()["version_report"], "")
        self.assertFalse(version_report.maybe_send(day(1)))
        self.agree("no")
        self.assertFalse(version_report.maybe_send(day(1)))
        self.post.assert_not_called()

    def test_body_is_only_version_and_os(self):
        self.agree()
        self.assertTrue(version_report.maybe_send(day(1)))
        url, body = self.post.call_args.args
        self.assertEqual(url, "https://example.invalid/api/version-report")
        self.assertEqual(sorted(body), ["os", "version"])
        self.assertEqual(body["version"], "1.5.0")
        self.assertIn(body["os"], ("macos", "windows", "linux"))

    def test_once_per_version_per_month(self):
        self.agree()
        self.assertTrue(version_report.maybe_send(day(1)))
        self.assertFalse(version_report.maybe_send(day(1)))
        self.assertFalse(version_report.maybe_send(day(1, 20)))
        with override_settings(FIXITLAB_APP_VERSION="1.6.0"):
            self.assertTrue(version_report.maybe_send(day(1, 20)))
        self.assertFalse(version_report.maybe_send(day(1, 21)))  # going back adds no second count
        self.assertTrue(version_report.maybe_send(day(2)))
        self.assertEqual(self.post.call_count, 3)

    def test_only_the_first_report_after_an_update_names_the_previous_version(self):
        self.agree()
        version_report.maybe_send(day(1))
        with override_settings(FIXITLAB_APP_VERSION="1.6.0"):
            self.post.side_effect = OSError("offline")
            version_report.maybe_send(day(2))
            self.post.side_effect = None
            version_report.maybe_send(day(2, 2))  # the retry still knows where it came from
            version_report.maybe_send(day(3))
        self.assertEqual([c.args[1].get("from") for c in self.post.call_args_list], [None, "1.5.0", "1.5.0", None])
        version_report.maybe_send(day(4))  # back on 1.5.0: not an upgrade
        self.assertNotIn("from", self.post.call_args.args[1])

    def test_a_version_run_without_consent_is_never_named(self):
        version_report.maybe_send(day(1))
        self.agree()
        with override_settings(FIXITLAB_APP_VERSION="1.6.0"):
            version_report.maybe_send(day(2))
        self.assertNotIn("from", self.post.call_args.args[1])

    def test_failure_is_silent_and_retried_the_next_day_only(self):
        self.agree()
        self.post.side_effect = OSError("offline")
        self.assertFalse(version_report.maybe_send(day(1)))
        self.assertFalse(version_report.maybe_send(day(1)))
        self.assertEqual(self.post.call_count, 1)
        self.post.side_effect = None
        self.assertTrue(version_report.maybe_send(day(1, 2)))

    def test_damaged_state_does_not_raise(self):
        self.agree()
        (Path(_TMP) / "version_report.json").write_text(json.dumps({"month": "2027-01", "sent": "junk"}))
        self.assertTrue(version_report.maybe_send(day(1)))

    def test_plain_http_is_refused(self):
        with mock.patch.dict("os.environ", {"FIXITLAB_ALLOW_INSECURE_TEST_URLS": ""}):
            with self.assertRaises(ValueError):
                _real_post("http://example.invalid/", {})

    def test_setting_accepts_only_the_three_answers(self):
        client = APIClient()
        with mock.patch.object(version_report, "send_in_background") as send:
            self.assertEqual(client.post("/api/desktop/setup/", {"version_report": True}, format="json").status_code, 400)
            self.assertEqual(client.post("/api/desktop/setup/", {"version_report": "no"}, format="json").status_code, 200)
            send.assert_not_called()
            self.assertEqual(client.post("/api/desktop/setup/", {"version_report": "yes"}, format="json").status_code, 200)
            send.assert_called_once_with()


_real_post = version_report._post
