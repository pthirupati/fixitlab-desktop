"""The shareable incident record: only graded fault labs, and it says it is practice (apps.progress.handled)."""
from django.test import override_settings

from apps.labs.models import CommandHistory, LabSession
from apps.progress import handled
from apps.progress.attempts import record_check
from apps.question_bank.models import Scenario, Technology
from tests.journey_case import JourneyCase


@override_settings(ROOT_URLCONF="config.urls_desktop", DESKTOP_MODE=True, FIXITLAB_UNTIMED_PRACTICE=True)
class HandledExportTests(JourneyCase):
    def graded(self, slug, title, checks, kind="fix"):
        tech, _ = Technology.objects.get_or_create(slug="linux", defaults={"name": "Linux"})
        lab = Scenario.objects.create(slug=slug, title=title, technology=tech, description="d", scenario_type=kind)
        session = LabSession.objects.create(user=self.user, scenario=lab, status="COMPLETED",
                                            validation_passed=bool(checks) and checks[-1])
        for passed in checks:
            record_check(session, passed)
        return session

    def test_only_checked_fault_labs_are_listed_with_their_outcome(self):
        session = self.graded("one", "Disk full on web01", [False, True])
        CommandHistory.objects.create(session=session, command="export TOKEN=keep-out-of-the-file")
        self.graded("two", "Never checked", [])
        self.graded("three", "Build a thing", [True], kind="do")
        self.graded("four", "Still broken", [False])
        data = self.get("/api/progress/handled/")
        self.assertEqual(sorted(i["title"] for i in data["incidents"]), ["Disk full on web01", "Still broken"])
        self.assertEqual(data["summary"], {"handled": 2, "resolved": 1, "first_time_without_hints": 0})
        page = self.client.get("/api/progress/handled/export/")
        self.assertIn("attachment", page["Content-Disposition"])
        text = page.content.decode()
        self.assertIn("practice in a modelled environment", text)
        self.assertIn("Not resolved", text)
        self.assertNotIn("keep-out-of-the-file", text)

    def test_names_and_titles_cannot_inject_markup(self):
        self.graded("one", "<script>alert(1)</script>", [True])
        rows = handled.incidents(self.user)
        self.assertNotIn("<script", handled.as_html(rows, "<img src=x>"))
        self.assertNotIn("<img", handled.as_html(rows, "<img src=x>"))
        self.assertNotIn("<script", handled.as_markdown(rows))
        markdown = self.client.get("/api/progress/handled/export/?as=md&name=Sam")
        self.assertIn("# Practice incident record: Sam", markdown.content.decode())
