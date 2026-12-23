"""The learner profile asked on first run: stored in existing tables, editable later."""
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from desktop.local_user import LOCAL_USERNAME, ensure_local_user


@override_settings(ROOT_URLCONF="config.urls_desktop")
class LearnerProfileTests(TestCase):
    def setUp(self):
        self.client = APIClient(REMOTE_ADDR="127.0.0.1")
        token = self.client.post("/api/desktop/session/").json()["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    def _save(self, value):
        return self.client.put(
            "/api/account/preferences/", {"preferences": {"learner.profile": {"value": value}}}, format="json",
        )

    def _load(self):
        return self.client.get("/api/account/preferences/").json()["preferences"]

    def test_unanswered_until_saved_then_editable(self):
        self.assertNotIn("learner.profile", self._load())
        first = {"experience": "beginner", "interests": ["linux", "docker"]}
        self.assertEqual(self._save(first).status_code, 200)
        self.assertEqual(self._load()["learner.profile"]["value"], first)
        second = {"experience": "advanced", "interests": []}
        self.assertEqual(self._save(second).status_code, 200)
        self.assertEqual(self._load()["learner.profile"]["value"], second)

    def test_every_technology_interest_fits_in_one_preference(self):
        interests = [f"technology-slug-{i:03d}" for i in range(100)]
        self.assertEqual(self._save({"experience": "intermediate", "interests": interests}).status_code, 200)

    def test_display_name_survives_the_next_launch(self):
        r = self.client.put(
            "/api/auth/profile/", {"username": LOCAL_USERNAME, "first_name": "Sam", "last_name": ""}, format="json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(ensure_local_user().first_name, "Sam")
        self.assertEqual(self.client.post("/api/desktop/session/").json()["user"]["first_name"], "Sam")
