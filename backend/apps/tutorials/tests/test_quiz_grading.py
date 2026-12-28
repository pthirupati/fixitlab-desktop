"""Answers stay on the server and a quiz passes only by answering it."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.tutorials.models import Tutorial, TutorialProgress, TutorialSection

QUIZ = {"question": "Which command lists pods?", "options": ["kubectl get pods", "kubectl pods"],
        "answer": 0, "explanation": "get is the verb that lists."}


class QuizGradingTests(TestCase):
    def setUp(self):
        self.tutorial = Tutorial.objects.create(slug="graded-quiz", title="Pods", topic="Kubernetes",
                                                is_published=True)
        TutorialSection.objects.create(tutorial=self.tutorial, order=1, heading="Intro", body="Read me.")
        TutorialSection.objects.create(tutorial=self.tutorial, order=2, heading="Checkpoint", body="Answer.",
                                       quiz_json=QUIZ)
        self.user = get_user_model().objects.create_user(username="quizzer", password="pass-word-123",
                                                         email="quizzer@example.com")
        self.client = APIClient()
        self.base = "/api/tutorials/graded-quiz/"

    def _completed(self):
        row = TutorialProgress.objects.filter(user=self.user, tutorial=self.tutorial).first()
        return list(row.completed_sections) if row else []

    def _answer(self, choice):
        return self.client.post(self.base + "quiz/", {"section_order": 2, "choices": [choice]}, format="json")

    def test_detail_hides_answers(self):
        quiz = self.client.get(self.base).json()["sections"][1]["quiz"]
        self.assertEqual(quiz["options"], QUIZ["options"])
        self.assertNotIn("answer", quiz)
        self.assertNotIn("explanation", quiz)

    def test_wrong_answer_reveals_nothing(self):
        self.client.force_authenticate(self.user)
        data = self._answer(1).json()
        self.assertFalse(data["passed"])
        self.assertEqual(data["results"], [{"correct": False}])
        self.assertNotIn(2, self._completed())

    def test_right_answer_is_recorded_and_explained(self):
        self.client.force_authenticate(self.user)
        data = self._answer(0).json()
        self.assertTrue(data["passed"])
        self.assertEqual(data["results"][0]["explanation"], QUIZ["explanation"])
        self.assertEqual(self._completed(), [2])

    def test_anonymous_can_be_graded(self):
        self.assertTrue(self._answer(0).json()["passed"])
        self.assertFalse(TutorialProgress.objects.exists())

    def test_client_cannot_claim_a_pass(self):
        self.client.force_authenticate(self.user)
        self.client.post(self.base + "progress/", {"section_order": 2, "quiz_passed": True,
                                                   "completed_sections": [1, 2]}, format="json")
        self.assertEqual(self._completed(), [1])

    def test_stale_progress_post_keeps_the_pass(self):
        self.client.force_authenticate(self.user)
        self._answer(0)
        self.client.post(self.base + "progress/", {"section_order": 1, "completed_sections": [1]}, format="json")
        self.assertEqual(self._completed(), [1, 2])
