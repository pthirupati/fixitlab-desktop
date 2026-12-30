"""A capstone project can be worked through: tasks move to done, stages open, the project completes."""
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.labs.models import LabSession
from apps.question_bank.models import (
    Project, ProjectStage, ProjectTask, Scenario, Technology, UserProjectProgress,
)
from desktop.local_user import ensure_local_user


@override_settings(ROOT_URLCONF="config.urls_desktop")
class ProjectBoardTests(TestCase):
    def setUp(self):
        self.user = ensure_local_user()
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        tech = Technology.objects.create(slug="board", name="Board", is_free=True)
        self.lab = Scenario.objects.create(slug="board-lab", title="Board lab", technology=tech,
                                           description="d", validation_script="true")
        self.project = Project.objects.create(technology=tech, slug="board-project", title="Board", description="d")
        first = ProjectStage.objects.create(project=self.project, order=1, title="One")
        second = ProjectStage.objects.create(project=self.project, order=2, title="Two", lab_scenario=self.lab)
        self.one = ProjectTask.objects.create(project=self.project, stage=first, jira_key="B-1", title="a",
                                              description="do a", hint="h", order=1)
        self.two = ProjectTask.objects.create(project=self.project, stage=second, jira_key="B-2", title="b",
                                              description="do b", order=2)

    def _update(self, task, status):
        return self.api.post(f"/api/projects/{self.project.id}/tasks/{task.id}/update/", {"status": status},
                             format="json")

    def _detail(self):
        return self.api.get("/api/projects/board-project/").json()

    def test_tasks_stages_and_completion(self):
        detail = self._detail()
        self.assertEqual(detail["tasks"][0]["hint"], "h")
        self.assertEqual(detail["tasks"][1]["check_lab"]["passed"], False)
        self.assertEqual(self._update(self.one, "done").status_code, 200)
        self.assertEqual(self._detail()["current_stage_id"], self.two.stage_id)
        self.assertEqual(self._update(self.two, "done").status_code, 409)  # the stage lab is not passed
        LabSession.objects.create(user=self.user, scenario=self.lab, status="COMPLETED", validation_passed=True)
        self.assertEqual(self._update(self.two, "done").json()["project_status"], "completed")
        # Done without ever pressing Start still counts; reopening a task takes completion back.
        self.assertEqual(self._update(self.one, "todo").json()["project_status"], "in_progress")
        self.assertIsNone(UserProjectProgress.objects.get(user=self.user).completed_at)

    def test_a_later_stage_cannot_be_opened_early(self):
        response = self.api.post(f"/api/projects/{self.project.id}/start/", {"stage_id": self.two.stage_id},
                                 format="json")
        self.assertEqual(response.status_code, 400)
