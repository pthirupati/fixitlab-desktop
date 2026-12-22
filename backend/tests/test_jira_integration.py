"""
Jira is an in-app simulation ONLY — there is no Atlassian client, webhook or credential.

These tests exercise real state: tickets, statuses, transitions, comments and history are
rows in the database, so every assertion reads state back rather than trusting a return value.
"""

from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.jira_integration import simulated as sim
from apps.jira_integration.models import JiraCommentLog, JiraTicketLog, UserScenarioJiraTicket
from apps.jira_integration.sync import (
    ensure_scenario_ticket,
    sync_lab_completed,
    sync_lab_expired,
    sync_lab_started,
    sync_lab_stopped,
)
from apps.labs.models import LabSession
from apps.question_bank.models import Scenario, Technology

User = get_user_model()


def _scenario(slug="broken-nginx", tech=None, **kw):
    tech = tech or Technology.objects.get_or_create(name="Linux", defaults={"icon": "terminal"})[0]
    return Scenario.objects.create(
        title=kw.pop("title", "Broken Nginx"), slug=slug, technology=tech,
        description="Nginx is down", objectives=["Fix nginx"], is_active=True,
        jira_priority=kw.pop("jira_priority", "High"), **kw,
    )


class SimulationLifecycleTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="jirauser", email="j@t.com", password="pass12345")
        self.scenario = _scenario()
        self.session = LabSession.objects.create(user=self.user, scenario=self.scenario, status="RUNNING")

    # ── ticket creation ─────────────────────────────────────────────────────
    def test_ensure_creates_a_simulated_ticket_in_todo(self):
        r = ensure_scenario_ticket(self.user, self.scenario)
        t = UserScenarioJiraTicket.objects.get(user=self.user, scenario=self.scenario)
        self.assertEqual((r["jira_issue_key"], t.issue_key), ("KAN-1", "KAN-1"))
        self.assertEqual((t.jira_status, t.simulated, t.priority), ("To Do", True, "High"))
        self.assertTrue(r["jira_created"])

    def test_ensure_is_idempotent(self):
        a = ensure_scenario_ticket(self.user, self.scenario)
        b = ensure_scenario_ticket(self.user, self.scenario)
        self.assertEqual(a["jira_issue_key"], b["jira_issue_key"])
        self.assertFalse(b["jira_created"])
        self.assertEqual(UserScenarioJiraTicket.objects.filter(user=self.user).count(), 1)

    def test_keys_are_numerically_increasing_not_insertion_ordered(self):
        """Allocation takes the numerically largest key, not 'the last row inserted'."""
        other = User.objects.create_user(username="o", email="o@t.com", password="pass12345")
        s2, s3 = _scenario("s2", title="S2"), _scenario("s3", title="S3")
        UserScenarioJiraTicket.objects.create(user=other, scenario=s2, issue_key="KAN-10", simulated=True)
        UserScenarioJiraTicket.objects.create(user=other, scenario=s3, issue_key="KAN-9", simulated=True)  # inserted later
        ensure_scenario_ticket(self.user, self.scenario)
        self.assertEqual(UserScenarioJiraTicket.objects.get(user=self.user).issue_key, "KAN-11")

    def test_each_ticket_gets_a_unique_key(self):
        users = [User.objects.create_user(username=f"u{i}", email=f"u{i}@t.com", password="pass12345") for i in range(5)]
        keys = {ensure_scenario_ticket(u, self.scenario)["jira_issue_key"] for u in users}
        self.assertEqual(len(keys), 5)

    # ── lab lifecycle ───────────────────────────────────────────────────────
    def test_lab_start_moves_ticket_to_in_progress_and_links_the_session(self):
        r = sync_lab_started(self.session)
        t = UserScenarioJiraTicket.objects.get(user=self.user, scenario=self.scenario)
        self.assertEqual((t.jira_status, t.run_count, t.last_session_id), ("In Progress", 1, self.session.id))
        self.session.refresh_from_db()
        self.assertEqual(self.session.jira_issue_key, r["jira_issue_key"])
        self.assertTrue(JiraTicketLog.objects.filter(issue_key=t.issue_key, action="created").exists())

    def test_restart_resets_history_and_increments_run_count(self):
        sync_lab_started(self.session)
        t = UserScenarioJiraTicket.objects.get(user=self.user)
        sim.add_comment(t, self.user, "old attempt note", session=self.session)
        s2 = LabSession.objects.create(user=self.user, scenario=self.scenario, status="RUNNING")
        r = sync_lab_started(s2)
        t.refresh_from_db()
        self.assertTrue(r["jira_reset"])
        self.assertEqual((t.run_count, t.jira_status, t.last_session_id), (2, "In Progress", s2.id))
        texts = list(JiraCommentLog.objects.filter(issue_key=t.issue_key).values_list("text", flat=True))
        self.assertEqual(len(texts), 1)
        self.assertIn("attempt #2", texts[0])

    def test_completed_adds_a_comment_but_does_not_change_status(self):
        sync_lab_started(self.session)
        sync_lab_completed(self.session, score=90, time_taken=600)
        t = UserScenarioJiraTicket.objects.get(user=self.user)
        self.assertEqual(t.jira_status, "In Progress")  # the engineer must close it
        self.assertTrue(JiraCommentLog.objects.filter(issue_key=t.issue_key, text__contains="Score: 90/100").exists())

    def test_stopped_adds_a_comment(self):
        sync_lab_started(self.session)
        sync_lab_stopped(self.session, reason="user left")
        self.assertTrue(JiraCommentLog.objects.filter(text__contains="user left").exists())

    def test_expired_lab_closes_the_ticket_via_a_legal_transition(self):
        sync_lab_started(self.session)
        sync_lab_expired(self.session)
        t = UserScenarioJiraTicket.objects.get(user=self.user)
        self.assertIn(t.jira_status, ("Done", "Closed"))

    def test_lab_hooks_without_a_ticket_are_noops(self):
        self.assertEqual(sync_lab_completed(self.session), {})
        self.assertEqual(sync_lab_stopped(self.session), {})
        self.assertEqual(sync_lab_expired(self.session), {})

    # ── workflow rules ──────────────────────────────────────────────────────
    def _ticket(self):
        ensure_scenario_ticket(self.user, self.scenario)
        return UserScenarioJiraTicket.objects.get(user=self.user, scenario=self.scenario)

    def test_illegal_transition_is_rejected_and_state_is_unchanged(self):
        t = self._ticket()  # To Do
        with self.assertRaises(ValueError):
            sim.transition_ticket(t, self.user, "Done")  # To Do -> Done is not allowed
        t.refresh_from_db()
        self.assertEqual(t.jira_status, "To Do")

    def test_legal_transitions_persist_and_are_logged(self):
        t = self._ticket()
        sim.transition_ticket(t, self.user, "In Progress", session=self.session)
        sim.transition_ticket(t, self.user, "Done", session=self.session)
        t.refresh_from_db()
        self.assertEqual(t.jira_status, "Done")
        statuses = list(JiraTicketLog.objects.filter(issue_key=t.issue_key).order_by("id").values_list("jira_status", flat=True))
        self.assertEqual(statuses, ["In Progress", "Done"])

    def test_allowed_transitions_match_the_workflow_table(self):
        t = self._ticket()
        self.assertEqual(sim.ticket_detail_payload(t)["allowed_transitions"], sorted(sim.ALLOWED_TRANSITIONS["To Do"]))

    def test_two_comments_in_the_same_millisecond_both_persist(self):
        """Regression: comment ids were millisecond timestamps and collided (unique) → HTTP 500."""
        t = self._ticket()
        fixed = timezone.now()
        with mock.patch("apps.jira_integration.simulated.timezone") as tz:
            tz.now.return_value = fixed
            sim.add_comment(t, self.user, "engineer comment")
            sim.add_comment(t, None, "customer reply")
        self.assertEqual(JiraCommentLog.objects.filter(issue_key=t.issue_key).count(), 2)


class SimulationApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="apiuser", email="a@t.com", password="pass12345")
        self.other = User.objects.create_user(username="intruder", email="i@t.com", password="pass12345")
        self.scenario = _scenario(is_free=True)
        self.api = APIClient()
        self.api.force_authenticate(self.user)
        ensure_scenario_ticket(self.user, self.scenario)
        self.key = UserScenarioJiraTicket.objects.get(user=self.user).issue_key

    def test_created_ticket_appears_in_the_users_list(self):
        r = self.api.get("/api/jira/tickets/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([t["issue_key"] for t in r.json()["open_tickets"]], [self.key])

    def test_transition_via_api_is_visible_on_the_next_read(self):
        r = self.api.post(f"/api/jira/issues/{self.key}/transition/", {"status": "In Progress"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.api.get(f"/api/jira/issues/{self.key}/").json()["jira_status"], "In Progress")

    def test_invalid_transition_via_api_is_a_400_and_changes_nothing(self):
        r = self.api.post(f"/api/jira/issues/{self.key}/transition/", {"status": "Done"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.api.get(f"/api/jira/issues/{self.key}/").json()["jira_status"], "To Do")

    def test_missing_status_and_empty_comment_are_400(self):
        self.assertEqual(self.api.post(f"/api/jira/issues/{self.key}/transition/", {}, format="json").status_code, 400)
        self.assertEqual(self.api.post(f"/api/jira/issues/{self.key}/comments/", {"text": "  "}, format="json").status_code, 400)

    def test_comment_via_api_persists_and_the_customer_replies_without_a_500(self):
        r = self.api.post(f"/api/jira/issues/{self.key}/comments/", {"text": "What is the error you see?"}, format="json")
        self.assertEqual(r.status_code, 200)
        authors = set(JiraCommentLog.objects.filter(issue_key=self.key).values_list("author", flat=True))
        self.assertIn("Customer (Reporter)", authors)
        self.assertEqual(len(authors), 2)

    def test_another_user_cannot_read_or_change_the_ticket(self):
        intruder = APIClient()
        intruder.force_authenticate(self.other)
        self.assertEqual(intruder.get(f"/api/jira/issues/{self.key}/").status_code, 404)
        self.assertEqual(intruder.post(f"/api/jira/issues/{self.key}/transition/", {"status": "In Progress"}, format="json").status_code, 404)
        self.assertEqual(intruder.post(f"/api/jira/issues/{self.key}/comments/", {"text": "hi"}, format="json").status_code, 404)
        self.assertEqual(UserScenarioJiraTicket.objects.get(issue_key=self.key).jira_status, "To Do")

    def test_anonymous_requests_are_rejected(self):
        anon = APIClient()
        for url in ("/api/jira/tickets/", f"/api/jira/issues/{self.key}/"):
            self.assertIn(anon.get(url).status_code, (401, 403))

    def test_closed_tickets_move_to_the_closed_list(self):
        t = UserScenarioJiraTicket.objects.get(issue_key=self.key)
        sim.transition_ticket(t, self.user, "In Progress")
        sim.transition_ticket(t, self.user, "Done")
        body = self.api.get("/api/jira/tickets/").json()
        self.assertEqual([x["issue_key"] for x in body["closed_tickets"]], [self.key])
        self.assertEqual(body["open_tickets"], [])


class NoRealJiraTests(TestCase):
    """The Atlassian integration is gone and cannot be switched back on."""

    def test_webhook_endpoint_no_longer_exists(self):
        self.assertEqual(APIClient().post("/api/jira/webhooks/", {"webhookEvent": "jira:issue_updated"}, format="json").status_code, 404)
        with self.assertRaises(NoReverseMatch):
            reverse("jira_integration:webhook_receiver")

    def test_real_client_module_is_removed(self):
        with self.assertRaises(ImportError):
            import apps.jira_integration.client  # noqa: F401
        with self.assertRaises(ImportError):
            import apps.jira_integration.webhooks  # noqa: F401

    def test_atlassian_credentials_are_not_settings(self):
        from django.conf import settings
        for name in ("JIRA_ENABLED", "JIRA_BASE_URL", "JIRA_API_TOKEN", "JIRA_EMAIL", "JIRA_WEBHOOK_SECRET", "JIRA_SIMULATION_MODE"):
            self.assertFalse(hasattr(settings, name), name)

    def test_leftover_credentials_in_the_environment_cannot_cause_network_calls(self):
        user = User.objects.create_user(username="net", email="n@t.com", password="pass12345")
        scenario = _scenario("net-s")
        session = LabSession.objects.create(user=user, scenario=scenario, status="RUNNING")
        boom = AssertionError("Jira simulation attempted a network call")
        with override_settings(JIRA_BASE_URL="https://example.atlassian.net", JIRA_API_TOKEN="t", JIRA_ENABLED=True), \
                mock.patch("socket.socket.connect", side_effect=boom), \
                mock.patch("requests.sessions.Session.request", side_effect=boom):
            ensure_scenario_ticket(user, scenario)
            sync_lab_started(session)
            sync_lab_completed(session, score=1, time_taken=1)
        self.assertTrue(UserScenarioJiraTicket.objects.get(user=user).simulated)


class JiraSubscriptionGateTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="nosub", email="n@t.com", password="pass12345")
        self.tech = Technology.objects.create(name="Gated Tech", icon="terminal")
        self.scenario = Scenario.objects.create(
            title="Gated Scenario",
            slug="gated-scenario",
            technology=self.tech,
            description="Test",
            is_active=True,
            is_free=False,
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _exhaust_free_labs(self):
        """Use up the Free plan's daily lab quota so labs_remaining == 0."""
        from apps.billing.services import get_user_plan_info
        max_labs = get_user_plan_info(self.user)["plan"]["max_labs_per_day"]
        for _ in range(max_labs):
            LabSession.objects.create(user=self.user, scenario=self.scenario, status="RUNNING")

    def test_open_blocked_after_free_labs_exhausted(self):
        """Not subscribed + no free labs left → ticket must NOT open."""
        self._exhaust_free_labs()
        resp = self.client.post(f"/api/jira/tickets/scenario/{self.scenario.id}/")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json().get("code"), "SUBSCRIPTION_REQUIRED")

    def test_get_blocked_after_free_labs_exhausted(self):
        self._exhaust_free_labs()
        resp = self.client.get(f"/api/jira/tickets/scenario/{self.scenario.id}/")
        self.assertEqual(resp.status_code, 403)

    def test_open_blocked_for_paid_scenario_even_with_free_quota(self):
        """Paid scenarios need a tech subscription — free daily quota is not enough."""
        resp = self.client.post(f"/api/jira/tickets/scenario/{self.scenario.id}/")
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(resp.json().get("code"), "SUBSCRIPTION_REQUIRED")

    def test_open_allowed_for_free_scenario_with_quota(self):
        """Free scenarios still open with remaining free-plan daily lab quota."""
        self.scenario.is_free = True
        self.scenario.save(update_fields=["is_free"])
        resp = self.client.post(f"/api/jira/tickets/scenario/{self.scenario.id}/")
        self.assertNotEqual(resp.status_code, 403)
