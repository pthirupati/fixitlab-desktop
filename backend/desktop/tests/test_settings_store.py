"""Wizard settings store, the update check, and the learner's calendar day."""
import http.client
import json
import re
import tempfile
import threading
from datetime import datetime, timezone as tz
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase, TestCase, override_settings

from apps.progress.services import learner_date
from desktop import config_store, updater


class Folder(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        o = override_settings(DATA_DIR=self.dir)
        o.enable()
        self.addCleanup(o.disable)


class ConfigStoreTests(Folder):
    def test_damaged_file_gives_defaults(self):
        for text in ("[]", '"x"', "{", '{"packs": "no", "setup_complete": "yes"}'):
            (self.dir / "config.json").write_text(text)
            self.assertEqual(config_store.load(), config_store.DEFAULTS, text)

    def test_value_of_the_wrong_type_is_refused_not_a_crash(self):
        for key in ("lab_runtime", "interview_llm", "update_channel"):
            with self.assertRaises(ValueError):
                config_store.save({key: ["docker"]})

    def test_saves_from_two_threads_do_not_undo_each_other(self):
        real = json.dump
        entered, release = threading.Event(), threading.Event()

        def slow_dump(data, f, **kwargs):
            if data.get("catalog_version") == "v2" and not entered.is_set():
                entered.set()
                release.wait(5)
            real(data, f, **kwargs)

        with mock.patch.object(config_store.json, "dump", slow_dump):
            first = threading.Thread(target=config_store.save, args=({"catalog_version": "v2"},))
            first.start()
            self.assertTrue(entered.wait(5))
            second = threading.Thread(target=config_store.save, args=({"setup_complete": True},))
            second.start()
            second.join(0.3)
            release.set()
            first.join(5)
            second.join(5)
        saved = config_store.load()
        self.assertEqual((saved["catalog_version"], saved["setup_complete"]), ("v2", True))


class UpdateCheckTests(Folder):
    def test_a_cut_off_answer_is_reported_not_raised(self):
        with mock.patch.object(updater, "_open", side_effect=http.client.IncompleteRead(b"")), \
                override_settings(UPDATE_MANIFEST_URL="https://example.invalid/manifest.json"):
            result = updater.check(force=True)
        self.assertFalse(result["app"]["update_available"])
        self.assertTrue(result["offline"])

    def test_an_unwritable_cache_does_not_fail_the_check(self):
        with mock.patch.object(Path, "write_text", side_effect=OSError("full")):
            updater._write_state({"checked_at": 1})


class LearnerDayTests(SimpleTestCase):
    def test_the_day_is_the_learners_not_utc(self):
        evening_utc = datetime(2026, 3, 4, 20, 0, tzinfo=tz.utc)
        with override_settings(LEARNER_TIME_ZONE="Asia/Kolkata"):
            self.assertEqual(learner_date(evening_utc).isoformat(), "2026-03-05")
        with override_settings(LEARNER_TIME_ZONE=""):
            self.assertEqual(learner_date(evening_utc).isoformat(), "2026-03-04")


@override_settings(ROOT_URLCONF="config.urls_desktop")
class HostileInputTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient

        from desktop.local_user import ensure_local_user

        self.client = APIClient()
        self.client.force_authenticate(ensure_local_user())

    def test_a_body_that_is_not_an_object_is_refused(self):
        for url in ("/api/bookmarks/", "/api/ratings/rate/", "/api/support/chat/", "/api/interviews/campaigns/"):
            for body in ("[]", '"x"', "null"):
                response = self.client.post(url, body, content_type="application/json")
                self.assertEqual(response.status_code, 400, (url, body))

    def test_an_absurd_history_page_is_not_a_server_error(self):
        response = self.client.get("/api/labs/history/?page=999999999999999999999")
        self.assertEqual(response.status_code, 200)

    def test_wrongly_typed_fields_are_not_a_server_error(self):
        for url, body in (("/api/bookmarks/", {"scenario_id": [1]}), ("/api/support/chat/", {"message": [1, 2]}),
                          ("/api/support/feedback/", {"message": 5, "reply": {}})):
            self.assertLess(self.client.post(url, body, format="json").status_code, 500, url)
        response = self.client.put("/api/auth/profile/", "[]", content_type="application/json")
        self.assertEqual(response.status_code, 400)


class VersionTests(SimpleTestCase):
    def test_the_engine_and_the_app_shell_agree_on_the_version(self):
        root = Path(__file__).resolve().parents[3] / "desktop-app"
        shell = json.loads((root / "package.json").read_text())["version"]
        lock = json.loads((root / "package-lock.json").read_text())
        default = re.search(r'"FIXITLAB_APP_VERSION", "([^"]+)"\)',
                            (root.parent / "backend" / "config" / "settings_desktop.py").read_text()).group(1)
        self.assertEqual((default, lock["version"], lock["packages"][""]["version"]), (shell, shell, shell))


class SiteClaimTests(SimpleTestCase):
    """The website states the voice download sizes; they must match the pinned files."""

    def test_the_voice_sizes_match_the_packs(self):
        from apps.interviews.services.speech.packs import LANGUAGE_PACKS, PACKS

        sizes = {lang: round(sum(f[2] for pack in packs for f in PACKS[pack][2]) / 1e6)
                 for lang, packs in LANGUAGE_PACKS.items()}
        total = round(sum(f[2] for packs in LANGUAGE_PACKS.values() for pack in packs for f in PACKS[pack][2]) / 1e6)
        root = Path(__file__).resolve().parents[3]
        for name in ("site-src/src/pages/FAQ.jsx", "site-src/src/pages/Home.jsx",
                     "tools/site_pages/download.html", "tools/site_pages/mock-interviews.html"):
            text = (root / name).read_text(encoding="utf-8")
            for mb in (*sizes.values(), total):
                self.assertIn(f"{mb} MB", text, name)
