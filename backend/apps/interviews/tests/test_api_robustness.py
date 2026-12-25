"""Requests that used to end in a server error."""

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.interviews.models import InterviewCampaign, InterviewMessage
from apps.interviews.services.campaign_builder import create_campaign_rounds


@override_settings(DESKTOP_MODE=True)
class InterviewApiRobustnessTest(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("api", "api@example.com", "x")
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_transcripts_export_as_json_and_as_a_download(self):
        campaign = InterviewCampaign.objects.create(user=self.user, title="t", round_count=3, profile_snapshot={})
        round_obj = create_campaign_rounds(campaign)[0]
        InterviewMessage.objects.create(round=round_obj, role="candidate", content="hello")
        response = self.client.get("/api/interviews/export/transcripts/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["campaigns"][0]["rounds"][0]["messages"][0]["content"], "hello")
        download = self.client.get("/api/interviews/export/transcripts/?format=download")
        self.assertEqual(download.status_code, 200)
        self.assertIn("attachment", download["Content-Disposition"])

    def test_non_object_bodies_are_refused(self):
        for body in ([1, 2], "text", 5):
            with self.subTest(body=body):
                self.assertEqual(self.client.put("/api/interviews/profile/", body, format="json").status_code, 400)
                self.assertEqual(self.client.post("/api/interviews/profile/resume-score/", body, format="json").status_code, 400)

    def test_resume_score_with_bad_years_is_refused(self):
        response = self.client.post("/api/interviews/profile/resume-score/",
                                    {"resume_text": "Linux admin", "years_experience": "many"}, format="json")
        self.assertEqual(response.status_code, 400)
