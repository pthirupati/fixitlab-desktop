"""Practice labs are listed and runnable, but no grading path may ever award anything for them."""
import tempfile
from pathlib import Path

from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import Profile
from apps.labs.completion import finalize_validated_session
from apps.labs.models import LabSession
from apps.progress.models import UserScenarioProgress
from apps.question_bank.models import Scenario
from desktop.views import ensure_local_user


def _seed(root: Path, slug: str, extra: str) -> None:
    d = root / "linux" / slug
    d.mkdir(parents=True)
    (d / "scenario.yaml").write_text(
        f"slug: {slug}\ntitle: {slug}\ndifficulty: easy\nlab_mode: simulation\ndescription: d\n{extra}"
        "hints:\n  - order: 1\n    content: h\n"
    )
    # A grader that passes without any work: exactly what must never count.
    (d / "check.sh").write_text("#!/bin/bash\nexit 0\n")


class PracticeLabTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _seed(root, "pl-scored", "")
            _seed(root, "pl-practice", "is_active: false\nretired_reason: broken grader\n")
            _seed(root, "pl-hidden", "is_active: false\n")
            call_command("seed_scenarios", "--dir", tmp, verbosity=0)
        cls.user = ensure_local_user()

    def setUp(self):
        self.api = APIClient(HTTP_HOST="127.0.0.1")
        self.api.force_authenticate(self.user)
        self.practice = Scenario.objects.get(slug="pl-practice")

    def _session(self):
        return LabSession.objects.create(
            user=self.user, scenario=self.practice, status="RUNNING", provider="simulation",
            container_id="sim-pl", duration_limit=600,
        )

    def _assert_nothing_awarded(self, session):
        session.refresh_from_db()
        self.assertFalse(session.validation_passed)
        self.assertFalse(session.score)
        self.assertFalse(UserScenarioProgress.objects.filter(user=self.user, completed=True).exists())
        self.assertFalse(Profile.objects.filter(user=self.user, xp__gt=0).exists())

    def test_seeding_marks_only_retired_labs_as_practice(self):
        flags = {s.slug: (s.is_active, s.is_practice) for s in Scenario.objects.filter(slug__startswith="pl-")}
        self.assertEqual(flags, {"pl-scored": (True, False), "pl-practice": (False, True), "pl-hidden": (False, False)})

    def test_listing_filters_by_scoring_and_defaults_to_scored(self):
        def slugs(query):
            return {r["slug"] for r in self.api.get(f"/api/scenarios/{query}").json()["results"]
                    if r["slug"].startswith("pl-")}

        self.assertEqual(slugs(""), {"pl-scored"})
        self.assertEqual(slugs("?scoring=practice"), {"pl-practice"})
        self.assertEqual(slugs("?scoring=all&search=pl-"), {"pl-scored", "pl-practice"})
        self.assertEqual(self.api.get("/api/scenarios/pl-practice/").status_code, 200)
        self.assertEqual(self.api.get("/api/scenarios/pl-hidden/").status_code, 404)
        detail = self.api.get("/api/technologies/linux/").json()
        self.assertEqual([s["slug"] for s in detail["practice_scenarios"]], ["pl-practice"])
        self.assertNotIn("pl-practice", [s["slug"] for s in detail["scenarios"]])

    def test_grading_endpoints_never_award(self):
        session = self._session()
        base = f"/api/labs/{session.id}"
        response = self.api.post(f"{base}/validate/")
        self.assertEqual((response.json()["passed"], response.json()["practice"]), (False, True))
        response = self.api.post(f"{base}/guided-step/", {"step_index": 0}, format="json")
        self.assertFalse(response.json()["passed"])
        self._assert_nothing_awarded(session)

    def test_coding_and_prompt_graders_never_award(self):
        Scenario.objects.filter(pk=self.practice.pk).update(coding_mode=True, coding_spec={"kind": "prompt"})
        session = self._session()
        for url in ("code-validate", "prompt-validate"):
            response = self.api.post(f"/api/labs/{session.id}/{url}/", {"code": "x"}, format="json")
            self.assertEqual((response.json()["passed"], response.json()["practice"]), (False, True), url)
        self._assert_nothing_awarded(session)

    def test_shared_completion_path_refuses_practice_labs(self):
        session = self._session()
        self.assertFalse(finalize_validated_session(session, self.user, None)["passed"])
        self._assert_nothing_awarded(session)

    def test_reactivated_lab_stops_being_practice(self):
        self.practice.is_active = True
        self.practice.save()
        self.assertFalse(Scenario.objects.get(pk=self.practice.pk).is_practice)
