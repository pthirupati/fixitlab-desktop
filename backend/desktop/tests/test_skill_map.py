"""The skill map says only what graded results show (apps.progress.skills)."""
from django.test import override_settings

from apps.labs.models import LabSession
from apps.progress import skills
from apps.progress.attempts import record_check
from apps.question_bank.models import Scenario, Tag, Technology
from tests.journey_case import JourneyCase


@override_settings(ROOT_URLCONF="config.urls_desktop", DESKTOP_MODE=True, FIXITLAB_UNTIMED_PRACTICE=True)
class SkillMapTests(JourneyCase):
    def setUp(self):
        super().setUp()
        tech = Technology.objects.create(slug="linux", name="Linux")
        tag = Tag.objects.create(name="dns")
        self.labs = []
        for i in range(5):
            lab = Scenario.objects.create(slug=f"resolver-{i}", title=f"Resolver {i}", technology=tech,
                                          description="d", difficulty="easy")
            lab.tags.add(tag)
            self.labs.append(lab)

    def graded(self, lab, checks, hints=0):
        session = LabSession.objects.create(user=self.user, scenario=lab, status="TERMINATED", hints_used=hints,
                                            validation_passed=bool(checks) and checks[-1])
        for passed in checks:
            record_check(session, passed, [{"text": "The name resolves", "done": passed}])
        return session

    def dns(self):
        return next(s for s in self.get("/api/progress/skill-map/")["skills"] if s["id"] == "dns")

    def test_two_labs_are_not_enough_to_judge(self):
        self.graded(self.labs[0], [True])
        self.graded(self.labs[1], [True])
        self.assertEqual(self.dns()["verdict"], "not_enough_data")
        self.assertIn("Not enough data: 2 graded labs", self.dns()["statement"])

    def test_passing_after_many_checks_is_trial_and_error_with_evidence(self):
        for lab in self.labs[:3]:
            self.graded(lab, [False, False, False, True])
        report = self.get("/api/progress/skill-map/")
        dns = next(s for s in report["skills"] if s["id"] == "dns")
        self.assertEqual(dns["verdict"], "guessing")
        self.assertEqual(dns["evidence"][0]["failed_checks"], 3)
        self.assertEqual(dns["evidence"][0]["failed_tasks"], ["The name resolves"])
        self.assertEqual([lab["slug"] for lab in dns["next"]], ["resolver-3", "resolver-4"])
        self.assertEqual(report["next_step"]["skill"], "DNS and name resolution")

    def test_clean_passes_can_do_and_a_later_rerun_does_not_rewrite_the_first(self):
        for lab in self.labs[:3]:
            self.graded(lab, [True])
        self.graded(self.labs[0], [False, False, False])
        self.assertEqual(self.dns()["verdict"], "can_do")

    def test_labs_never_passed_are_not_yet_and_unchecked_labs_count_for_nothing(self):
        for lab in self.labs[:3]:
            self.graded(lab, [False])
        self.graded(self.labs[3], [])
        self.assertEqual((self.dns()["verdict"], self.dns()["graded"]), ("not_yet", 3))

    def test_the_skill_of_a_lab_comes_from_its_tags_or_name(self):
        self.assertIn("disk", skills.skills_of("raid-failed-member", []))
        self.assertIn("dns", skills.skills_of("something-else", ["dns"]))
        self.assertEqual(skills.skills_of("react-todo-list", []), [])
