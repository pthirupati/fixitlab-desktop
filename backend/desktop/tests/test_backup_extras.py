"""Projects, tickets, the interview profile and workspace folders survive a backup and restore."""
import json
import tempfile
from pathlib import Path

from django.test import TestCase, override_settings

from apps.interviews.models import CandidateProfile
from apps.itsm.models import ItsmTicket, ItsmWorkNote
from apps.jira_integration.models import JiraTicketRun
from apps.progress.models import LearningGoal
from apps.question_bank.models import (
    Project, ProjectTask, Scenario, Technology, UserProjectProgress, UserTaskProgress,
)
from desktop import backup, workspaces
from desktop.local_user import ensure_local_user


class BackupExtrasTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        scratch = override_settings(DATA_DIR=Path(tmp.name), MEDIA_ROOT=Path(tmp.name) / "media")
        scratch.enable()
        self.addCleanup(scratch.disable)
        self.user = ensure_local_user()
        self.tech = Technology.objects.create(slug="bk", name="BK")
        self.scenario = Scenario.objects.create(slug="bk-lab", title="Lab", technology=self.tech, description="d")
        project = Project.objects.create(technology=self.tech, slug="bk-project", title="P", description="d")
        self.task = ProjectTask.objects.create(project=project, jira_key="P-1", title="t", description="d")
        UserProjectProgress.objects.create(user=self.user, project=project, status="completed")
        UserTaskProgress.objects.create(user=self.user, task=self.task, status="done", notes="my note")
        JiraTicketRun.objects.create(user=self.user, scenario=self.scenario, issue_key="K-1", solved=True)
        ticket = ItsmTicket.objects.create(user=self.user, number="INC1", short_description="broken")
        ItsmWorkNote.objects.create(ticket=ticket, body="looked at it")
        CandidateProfile.objects.create(user=self.user, target_role="SRE", current_package_lpa="12.50",
                                        resume_text="private resume")
        self.ws = workspaces.create("Mine", "notes")
        (Path(self.ws["path"]) / "a.txt").write_text("hello")

    def test_round_trip_and_restoring_twice_changes_nothing(self):
        data = json.loads(json.dumps(backup.export_backup(self.user, "1.0")))
        self.assertNotIn("private resume", json.dumps(data))
        for model in (UserProjectProgress, UserTaskProgress, JiraTicketRun, ItsmTicket, CandidateProfile):
            model.objects.all().delete()
        workspaces.delete(self.ws["id"])
        for _ in range(2):
            backup.restore_backup(self.user, data)
        self.assertEqual(UserProjectProgress.objects.get().status, "completed")
        self.assertEqual((UserTaskProgress.objects.get().status, UserTaskProgress.objects.get().notes),
                         ("done", "my note"))
        self.assertEqual(JiraTicketRun.objects.count(), 1)
        self.assertEqual(ItsmTicket.objects.get().notes.count(), 1)
        self.assertEqual(str(CandidateProfile.objects.get().current_package_lpa), "12.50")
        self.assertEqual((workspaces.root() / self.ws["id"] / "a.txt").read_text(), "hello")

    def test_the_weekly_goal_comes_back_and_one_set_here_stays(self):
        LearningGoal.objects.create(user=self.user, weekly_labs=7, remind=False)
        data = json.loads(json.dumps(backup.export_backup(self.user, "1.0")))
        LearningGoal.objects.all().delete()
        backup.restore_backup(self.user, data)
        self.assertEqual((LearningGoal.objects.get().weekly_labs, LearningGoal.objects.get().remind), (7, False))
        LearningGoal.objects.update(weekly_labs=2)
        backup.restore_backup(self.user, data)
        self.assertEqual(LearningGoal.objects.get().weekly_labs, 2)

    def test_restore_never_overwrites_a_file_or_writes_outside_the_workspace(self):
        data = backup.export_backup(self.user, "1.0")
        (workspaces.root() / self.ws["id"] / "a.txt").write_text("newer")
        data["workspaces"][0]["files"].append({"path": "../../escape.txt", "data": "eA=="})
        backup.restore_backup(self.user, data)
        self.assertEqual((workspaces.root() / self.ws["id"] / "a.txt").read_text(), "newer")
        self.assertFalse((workspaces.root().parent / "escape.txt").exists())
        self.assertTrue((workspaces.root() / self.ws["id"] / "escape.txt").exists())
