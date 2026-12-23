import json
import shutil
import tempfile
from pathlib import Path

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.account_data.models import UserNote, UserPreference
from apps.progress.models import UserAchievement, UserScenarioProgress
from apps.question_bank.models import Bookmark, Scenario, Technology
from desktop import backup, diagnostics
from desktop.local_user import ensure_local_user

_TMP = tempfile.mkdtemp(prefix="fxl-support-")


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


@override_settings(ROOT_URLCONF="config.urls_desktop", DATA_DIR=Path(_TMP), LAB_RUNTIME="simulation")
class DiagnosticsTests(TestCase):
    def _log(self, *lines):
        logs = Path(_TMP) / "logs"
        logs.mkdir(exist_ok=True)
        (logs / "fixitlab.log").write_text("\n".join(lines) + "\n")

    def test_only_redacted_error_lines_are_returned(self):
        stamp = "2026-01-01 10:00:00,000"
        self._log(
            f"{stamp} INFO app: password=visible-only-if-info-leaks",
            f"{stamp} ERROR app: login failed for jane@example.com password=hunter2",
            f"{stamp} ERROR app: Authorization: Bearer abc.def",
            f"{stamp} CRITICAL app: cannot open {_TMP}/fixitlab.sqlite3 and /Users/jane/x",
            f"{stamp} ERROR app: GET https://example.com/a?token=zzz key " + "a1" * 30,
            "Traceback (most recent call last): secret-learner-input",
        )
        res = APIClient().get("/api/desktop/diagnostics/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["lab_runtime"], "simulation")
        self.assertEqual(len(res.data["recent_errors"]), 4)
        text = json.dumps(res.data)
        for private in ("jane", "hunter2", "abc.def", "zzz", "a1a1a1", _TMP, "learner-input", "visible-only"):
            self.assertNotIn(private, text)

    def test_missing_log_is_empty_and_remote_callers_are_refused(self):
        shutil.rmtree(Path(_TMP) / "logs", ignore_errors=True)
        self.assertEqual(diagnostics.recent_errors(), [])
        res = APIClient().get("/api/desktop/diagnostics/", REMOTE_ADDR="10.0.0.5")
        self.assertEqual(res.status_code, 403)


@override_settings(ROOT_URLCONF="config.urls_desktop", DATA_DIR=Path(_TMP))
class BackupTests(TestCase):
    def setUp(self):
        self.user = ensure_local_user()
        tech = Technology.objects.create(name="Linux", slug="bk-linux")
        self.scenario = Scenario.objects.create(technology=tech, title="Disk full", slug="bk-disk-full")
        self.api = APIClient()

    def _restore(self, data, **extra):
        return self.api.post("/api/desktop/backup/", data, format="json", **extra)

    def _make_progress(self):
        UserScenarioProgress.objects.create(user=self.user, scenario=self.scenario, attempts=3,
                                            completed=True, best_score=90, best_time=120)
        UserAchievement.objects.create(user=self.user, achievement="first_solve")
        Bookmark.objects.create(user=self.user, scenario=self.scenario)
        UserNote.objects.create(user=self.user, scenario_slug="bk-disk-full", title="n",
                                body="SELECT * FROM t; rm -rf / <script>")
        UserPreference.objects.create(user=self.user, key="theme", value={"v": "dark"})

    def test_round_trip_onto_a_fresh_install(self):
        self._make_progress()
        data = self.api.get("/api/desktop/backup/").json()
        self.assertNotIn("password", json.dumps(data))
        for model in (UserScenarioProgress, UserAchievement, Bookmark, UserNote, UserPreference):
            model.objects.all().delete()

        res = self._restore(data)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.data, {"scenarios": 1, "tutorials": 0, "achievements": 1,
                                    "bookmarks": 1, "notes": 1, "skipped": 0})
        p = UserScenarioProgress.objects.get(user=self.user)
        self.assertEqual((p.attempts, p.completed, p.best_score, p.best_time), (3, True, 90, 120))
        self.assertIn("<script>", UserNote.objects.get().body)
        self.assertEqual(UserPreference.objects.get().value, {"v": "dark"})

    def test_restore_never_lowers_progress_and_is_repeatable(self):
        self._make_progress()
        old = backup.export_backup(self.user, "0")
        old["scenarios"][0].update(attempts=1, completed=False, best_score=10, best_time=500)
        old["preferences"] = {"theme": {"v": "light"}}
        for _ in range(2):
            self.assertEqual(self._restore(old).status_code, 200)
        p = UserScenarioProgress.objects.get(user=self.user)
        self.assertEqual((p.attempts, p.completed, p.best_score, p.best_time), (3, True, 90, 120))
        self.assertEqual((Bookmark.objects.count(), UserNote.objects.count()), (1, 1))
        self.assertEqual(UserPreference.objects.get().value, {"v": "dark"})

    def test_unknown_content_is_skipped(self):
        res = self._restore({"format": backup.FORMAT, "version": 1, "bookmarks": ["gone"],
                             "scenarios": [{"slug": "gone", "completed": True}]})
        self.assertEqual((res.status_code, res.data["skipped"]), (200, 2))

    def test_bad_files_are_refused_and_change_nothing(self):
        good = {"slug": "bk-disk-full", "completed": True}
        for data in ({"format": "something-else"}, {"format": backup.FORMAT, "version": 2},
                     {"format": backup.FORMAT, "version": 1, "scenarios": [good], "notes": "nope"}, [1, 2]):
            self.assertEqual(self._restore(data).status_code, 400, data)
        self.assertFalse(UserScenarioProgress.objects.exists())

    def test_cross_site_requests_are_refused(self):
        res = self._restore({"format": backup.FORMAT, "version": 1}, HTTP_ORIGIN="https://evil.example")
        self.assertEqual(res.status_code, 403)
