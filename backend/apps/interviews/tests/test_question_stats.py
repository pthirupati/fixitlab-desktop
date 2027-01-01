import json
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from apps.interviews.models import InterviewCampaign, InterviewMessage, InterviewRound
from apps.interviews.services import question_stats


class QuestionStatsTests(TestCase):
    def test_weak_and_confusing_questions_are_found(self):
        user = get_user_model().objects.create_user(username="s", email="s@example.com", password="x")
        campaign = InterviewCampaign.objects.create(user=user)
        round_obj = InterviewRound.objects.create(campaign=campaign, round_number=1, round_type="technical")
        say = lambda score, meta: InterviewMessage.objects.create(
            round=round_obj, role="candidate", content="an answer", score=score, metadata=meta)
        say(20, {"question_key": "dialogue:q1"})
        say(40, {"question_key": "dialogue:q1"})
        say(90, {"question_key": "dialogue:q2"})
        say(None, {"asked_again": "dialogue:q2"})
        later = InterviewCampaign.objects.create(user=user)
        self.assertEqual(question_stats.weak_ids(user.id, later.id), {"q1"})
        self.assertEqual(question_stats.weak_ids(user.id, campaign.id), set())
        self.assertEqual(question_stats.weak_ids(user.id + 1, later.id), set())
        out = StringIO()
        call_command("train_from_transcripts", stdout=out)
        report = json.loads(out.getvalue())
        self.assertEqual(report["questions"]["dialogue:q1"]["average"], 30)
        self.assertEqual(report["confusing"], ["dialogue:q2"])
