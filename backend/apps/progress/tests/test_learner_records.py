"""Exam grading, attempt counts, streaks, certificate IDs and tutorial content."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.account_data.models import LabCompletionEvent
from apps.certifications.views import _completed_scenario_ids
from apps.jira_integration.completion import finalize_lab_completion_if_ready
from apps.labs.models import LabSession
from apps.notifications.email import send_email
from apps.progress.models import UserScenarioProgress
from apps.progress.services import compute_current_streak, record_attempt_started
from apps.question_bank.models import Scenario, Technology
from apps.tutorials.course_diagrams import command_sequence_diagram, course_architecture_diagram
from apps.tutorials.management.commands.course_catalog import all_course_definitions
from apps.tutorials.management.commands.curriculum.section_writers import _worked_for


class LearnerRecordTests(TestCase):
    def setUp(self):
        self.tech = Technology.objects.create(name="RecTech", slug="rectech")
        self.scenario = Scenario.objects.create(
            title="Rec", slug="rec-one", technology=self.tech, difficulty="easy")
        self.user = get_user_model().objects.create_user(
            username="rec", email="rec@example.com", password="Str0ng-Pass-1")

    def _solved_long_ago(self):
        UserScenarioProgress.objects.create(
            user=self.user, scenario=self.scenario, completed=True,
            completed_at=timezone.now() - timedelta(days=30))

    def _solve_again_now(self):
        now = timezone.now()
        LabSession.objects.create(
            user=self.user, scenario=self.scenario, status="COMPLETED",
            validation_passed=True, started_at=now, ended_at=now)
        self.assertEqual(LabCompletionEvent.objects.filter(user=self.user).count(), 1)

    def test_exam_counts_a_lab_practised_before_and_solved_again_during_it(self):
        self._solved_long_ago()
        started = timezone.now()
        self.assertEqual(_completed_scenario_ids(self.user, [self.scenario.id], since=started), set())
        self._solve_again_now()
        self.assertEqual(
            _completed_scenario_ids(self.user, [self.scenario.id], since=started), {self.scenario.id})

    def test_solving_an_old_lab_again_keeps_the_streak(self):
        self._solved_long_ago()
        self.assertEqual(compute_current_streak(self.user), 0)
        self._solve_again_now()
        self.assertEqual(compute_current_streak(self.user), 1)

    def test_one_start_and_one_solve_is_one_attempt(self):
        record_attempt_started(self.user, self.scenario)
        now = timezone.now()
        session = LabSession.objects.create(
            user=self.user, scenario=self.scenario, status="COMPLETED",
            validation_passed=True, started_at=now, ended_at=now)
        finalize_lab_completion_if_ready(session)
        row = UserScenarioProgress.objects.get(user=self.user, scenario=self.scenario)
        self.assertEqual(row.attempts, 1)

    def test_certificate_id_does_not_change_when_viewed_again(self):
        self.user.is_staff = True
        self.user.save(update_fields=["is_staff"])
        self._solved_long_ago()
        client = APIClient()
        client.force_authenticate(self.user)
        first = client.get("/api/achievements/certificate/?technology=rectech")
        self.assertEqual(first.status_code, 200, first.content)
        from apps.billing.models import UserCertificate

        UserCertificate.objects.update(certificate_id="FIXIT-RECTECH-1-20250101")
        again = client.get("/api/achievements/certificate/?technology=rectech")
        self.assertEqual(again.json()["certificate_id"], "FIXIT-RECTECH-1-20250101")

    def test_unclosed_solve_survives_the_reset_and_closing_records_it(self):
        from apps.jira_integration.models import UserScenarioJiraTicket
        from apps.jira_integration.simulated import transition_ticket
        from celery_app.tasks import reset_jira_ticket_after_lab_close

        now = timezone.now()
        session = LabSession.objects.create(
            user=self.user, scenario=self.scenario, status="COMPLETED",
            validation_passed=True, started_at=now, ended_at=now, jira_issue_key="KAN-9")
        ticket = UserScenarioJiraTicket.objects.create(
            user=self.user, scenario=self.scenario, issue_key="KAN-9",
            jira_status="In Progress", simulated=True, last_session=session)
        self.assertEqual(reset_jira_ticket_after_lab_close(str(session.id)), {"skipped": "awaiting_close"})

        # State left behind by the v0.1.3 reset.
        ticket.jira_status, ticket.last_session = "To Do", None
        ticket.save()
        for status in ("In Progress", "Done"):
            transition_ticket(ticket, self.user, status)
        session.refresh_from_db()
        self.assertTrue(session.completion_finalized)

    @override_settings(DESKTOP_MODE=True)
    def test_desktop_sends_no_email(self):
        from django.core import mail

        self.assertTrue(send_email("s", "a@b.co", "emails/achievement.html", {}))
        self.assertEqual(mail.outbox, [])


class TutorialContentTests(TestCase):
    def test_diagram_labels_that_break_mermaid_are_escaped(self):
        flow = course_architecture_diagram("Bare Metal", course_slug="bare-metal")
        for line in flow.splitlines():
            if line.strip().startswith("bmc["):
                self.assertIn('["', line)
        seq = command_sequence_diagram(['python -c "import a; a.b()"'], "Python")
        self.assertNotIn(";", seq)

    def test_courses_teach_their_own_tool(self):
        topics = {c["topic"]: c.get("course_slug", "") for c in all_course_definitions()}
        for topic, tool in (("Pulumi", "pulumi"), ("Packer", "packer"), ("Helm", "helm"),
                            ("Podman", "podman"), ("ArgoCD", "argocd")):
            commands = [c for _n, c, _o in _worked_for(topic, topics[topic])]
            self.assertTrue(commands[0].startswith(tool), f"{topic}: {commands[0]}")
