"""Finished projects and courses are ticked on a journey, not only labs."""
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.question_bank.models import (
    JourneyStep, LearningJourney, Project, Technology, UserProjectProgress,
)
from desktop.local_user import ensure_local_user


@override_settings(ROOT_URLCONF="config.urls_desktop")
class JourneyTickTests(TestCase):
    def test_a_completed_project_step_is_marked(self):
        user = ensure_local_user()
        tech = Technology.objects.create(slug="jt", name="JT")
        project = Project.objects.create(technology=tech, slug="jt-project", title="P", description="d")
        journey = LearningJourney.objects.create(slug="jt-journey", title="J", is_active=True)
        JourneyStep.objects.create(journey=journey, order=1, title="Build", kind="project", ref_slug="jt-project")
        api = APIClient()
        api.force_authenticate(user)
        reference = lambda: api.get("/api/journeys/jt-journey/").json()["steps"][0]["references"][0]
        self.assertFalse(reference()["completed"])
        UserProjectProgress.objects.create(user=user, project=project, status="completed")
        self.assertTrue(reference()["completed"])
