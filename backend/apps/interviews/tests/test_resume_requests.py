"""The profile requests exactly as the frontend sends them (api/interviews.js), and removing a resume."""

import json
import shutil
import tempfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.interviews.models import CandidateProfile, InterviewCampaign, InterviewMessage
from apps.interviews.services.campaign_builder import create_campaign_rounds

PROFILE = "/api/interviews/profile/"
RESUME = "/api/interviews/profile/resume/"
TEXT = b"Priya Rao. Linux admin with 6 years experience at Initech. Kubernetes, Docker, Terraform and Ansible daily."


def resume_form(**fields):
    """The multipart body of interviewsApi.updateProfile(profilePayload(), file): every value a string."""
    body = {
        "primary_technology": "", "secondary_technologies": json.dumps(["Docker", "Terraform"]),
        "experience_level": "mid", "years_experience": "3", "current_company": "Initech",
        "current_package_lpa": "", "target_role": "SRE", "location": "", "notice_period_days": "",
        "voice_id": "indian-female",
        "resume": SimpleUploadedFile("cv.txt", TEXT, content_type="text/plain"),
    }
    body.update(fields)
    return body


class ResumeTestCase(TestCase):
    def setUp(self):
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)
        self.user, self.client = self.learner("resume")

    def learner(self, name):
        user = get_user_model().objects.create_user(name, f"{name}@example.com", "x")
        client = APIClient()
        client.force_authenticate(user)
        return user, client

    def upload(self, client=None, **fields):
        response = (client or self.client).put(PROFILE, resume_form(**fields), format="multipart")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()


class ProfileRequestTest(ResumeTestCase):
    def test_resume_upload_with_technologies_selected(self):
        data = self.upload()
        self.assertEqual(data["secondary_technologies"], ["Docker", "Terraform"])
        self.assertTrue(data["has_resume"])
        self.assertTrue(data["resume_name"].endswith(".txt"))
        self.assertIn("Priya Rao", data["resume_text"])

    def test_resume_upload_with_target_companies(self):
        data = self.upload(target_companies=json.dumps(["Initech", "Globex"]))
        self.assertEqual(data["target_companies"], ["Initech", "Globex"])

    def test_resume_upload_with_nothing_selected(self):
        self.assertEqual(self.upload(secondary_technologies="[]")["secondary_technologies"], [])

    def test_the_upload_is_accepted_whatever_the_field_holds(self):
        for value in ('["C++"]', "Docker, Terraform", "Docker", ""):
            with self.subTest(value=value):
                self.upload(secondary_technologies=value)

    def test_the_setup_form_without_a_file(self):
        body = {
            "primary_technology": None, "secondary_technologies": ["Docker"], "experience_level": "senior",
            "years_experience": 8, "current_company": "", "current_package_lpa": None, "target_role": "SRE",
            "location": "", "notice_period_days": None, "voice_id": "indian-male",
        }
        response = self.client.put(PROFILE, body, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["secondary_technologies"], ["Docker"])

    def test_saving_the_form_again_keeps_what_was_read_from_the_resume(self):
        self.upload(target_companies=json.dumps(["Initech"]))
        data = self.client.put(PROFILE, {"target_role": "Platform engineer"}, format="json").json()
        self.assertIn("Priya Rao", data["resume_text"])
        self.assertEqual(data["target_companies"], ["Initech"])
        self.assertEqual(data["secondary_technologies"], ["Docker", "Terraform"])
        self.assertEqual(data["years_experience"], 3)

    def test_replacing_sends_only_the_file(self):
        self.upload()
        new = SimpleUploadedFile("second.txt", TEXT.replace(b"Priya", b"Meena"), content_type="text/plain")
        data = self.client.put(PROFILE, {"resume": new}, format="multipart").json()
        self.assertIn("Meena Rao", data["resume_text"])
        self.assertEqual(data["target_role"], "SRE")
        self.assertEqual(data["years_experience"], 3)


class RemoveResumeTest(ResumeTestCase):
    def campaign(self, user, client):
        self.upload(client)
        response = client.post("/api/interviews/campaigns/", {"round_count": 3, "title": "t"}, format="json")
        if response.status_code == 201:
            return InterviewCampaign.objects.get(pk=response.json()["id"])
        # Server settings can require a plan; the snapshot is what matters here.
        snap = client.get(PROFILE).json()
        campaign = InterviewCampaign.objects.create(user=user, title="t", round_count=3, profile_snapshot=snap)
        create_campaign_rounds(campaign)
        return campaign

    def test_removing_deletes_the_file_and_everything_read_from_it(self):
        campaign = self.campaign(self.user, self.client)
        first = campaign.rounds.order_by("round_number").first()
        first.metadata = {"topic_agenda": ["kubernetes"], "async_prompts": [{"index": 0, "text": "q"}], "v2_kind": ""}
        first.save(update_fields=["metadata"])
        stored = CandidateProfile.objects.get(user=self.user).resume_file
        storage, name = stored.storage, stored.name
        self.assertTrue(storage.exists(name))

        self.assertEqual(self.client.delete(RESUME).status_code, 200)

        self.assertFalse(storage.exists(name))
        profile = CandidateProfile.objects.get(user=self.user)
        self.assertFalse(profile.resume_file)
        self.assertEqual((profile.resume_text, profile.resume_parsed), ("", {}))
        self.assertEqual(profile.target_role, "SRE")
        campaign.refresh_from_db()
        self.assertNotIn("resume_text", campaign.profile_snapshot)
        self.assertNotIn("resume_parsed", campaign.profile_snapshot)
        first.refresh_from_db()
        self.assertEqual(first.metadata, {"v2_kind": ""})

        data = self.client.get(PROFILE).json()
        self.assertFalse(data["has_resume"])
        self.assertEqual(data["resume_name"], "")
        score = self.client.post("/api/interviews/profile/resume-score/", {}, format="json").json()
        self.assertFalse(score["has_resume"])
        again = self.client.post("/api/interviews/campaigns/", {"round_count": 3}, format="json")
        if again.status_code == 201:
            snap = again.json()["profile_snapshot"]
            self.assertFalse(snap.get("resume_text"))
            self.assertNotIn("kubernetes", (snap.get("resume_parsed") or {}).get("skills_detected", []))

    def test_past_interviews_still_open(self):
        campaign = self.campaign(self.user, self.client)
        done = campaign.rounds.order_by("round_number").first()
        done.status = "completed"
        done.metadata = {"topic_agenda": ["kubernetes"]}
        done.save(update_fields=["status", "metadata"])
        InterviewMessage.objects.create(round=done, role="candidate", content="I drain the node first.")

        self.client.delete(RESUME)

        done.refresh_from_db()
        self.assertEqual(done.metadata, {"topic_agenda": ["kubernetes"]})
        for url in (f"/api/interviews/campaigns/{campaign.pk}/", f"/api/interviews/rounds/{done.pk}/",
                    f"/api/interviews/rounds/{done.pk}/transcript/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_one_learner_cannot_remove_anothers_resume(self):
        mine = self.campaign(self.user, self.client)
        other, other_client = self.learner("other")
        self.upload(other_client)
        # The request names no user or profile: an id sent with it is ignored.
        self.assertEqual(other_client.delete(f"{RESUME}?user={self.user.pk}", {"user": self.user.pk}, format="json")
                         .status_code, 200)
        profile = CandidateProfile.objects.get(user=self.user)
        self.assertTrue(profile.resume_file.storage.exists(profile.resume_file.name))
        self.assertIn("Priya Rao", profile.resume_text)
        mine.refresh_from_db()
        self.assertIn("resume_text", mine.profile_snapshot)

    def test_signed_out_requests_are_refused(self):
        self.upload()
        self.assertIn(APIClient().delete(RESUME).status_code, (401, 403))
        self.assertTrue(CandidateProfile.objects.get(user=self.user).resume_file)
