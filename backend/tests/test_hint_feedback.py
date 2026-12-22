"""Lab hint thumbs up/down: real persistence, ownership, idempotency, admin counts."""
from django.contrib import admin
from django.test import RequestFactory, TestCase
from rest_framework.test import APIClient

from apps.hints.admin import HintAdmin
from apps.hints.models import Hint, HintFeedback
from apps.labs.models import LabSession
from tests import AuthMixin, ScenarioMixin


class HintFeedbackTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user(email="hf1@example.test")
        self.other = self.create_user(email="hf2@example.test")
        tech = self.create_tech(name="Hint Tech")
        self.scenario = self.create_scenario(tech=tech, slug="hint-fb-lab")
        self.h1 = Hint.objects.create(scenario=self.scenario, order=1, content="look here")
        self.h2 = Hint.objects.create(scenario=self.scenario, order=2, content="do this")
        self.lab = LabSession.objects.create(
            user=self.user, scenario=self.scenario, status="RUNNING", hints_used=1
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def url(self, order=1, lab=None):
        return f"/api/labs/{(lab or self.lab).id}/hints/{order}/feedback/"

    def test_anonymous_is_401(self):
        r = APIClient().post(self.url(), {"value": "up"}, format="json")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(HintFeedback.objects.count(), 0)

    def test_vote_is_stored(self):
        r = self.client.post(self.url(), {"value": "up"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"order": 1, "value": "up"})
        fb = HintFeedback.objects.get()
        self.assertEqual((fb.user, fb.hint, fb.value), (self.user, self.h1, "up"))

    def test_repeat_is_idempotent_and_change_overwrites(self):
        for _ in range(3):
            self.assertEqual(self.client.post(self.url(), {"value": "up"}, format="json").status_code, 200)
        self.assertEqual(HintFeedback.objects.count(), 1)
        self.client.post(self.url(), {"value": "down"}, format="json")
        self.assertEqual(HintFeedback.objects.count(), 1)
        self.assertEqual(HintFeedback.objects.get().value, "down")

    def test_bad_value_rejected(self):
        for body in ({"value": "meh"}, {"value": ""}, {}, {"value": None}):
            r = self.client.post(self.url(), body, format="json")
            self.assertEqual(r.status_code, 400, body)
            self.assertEqual(r.json()["code"], "BAD_VALUE")
        self.assertEqual(HintFeedback.objects.count(), 0)

    def test_other_users_session_is_404(self):
        c = APIClient()
        c.force_authenticate(self.other)
        r = c.post(self.url(), {"value": "up"}, format="json")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(HintFeedback.objects.count(), 0)
        self.assertEqual(c.delete(self.url()).status_code, 404)

    def test_unrevealed_hint_cannot_be_rated(self):
        r = self.client.post(self.url(order=2), {"value": "up"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["code"], "HINT_NOT_REVEALED")

    def test_unknown_hint_is_404(self):
        self.assertEqual(self.client.post(self.url(order=9), {"value": "up"}, format="json").status_code, 404)

    def test_delete_retracts_and_is_idempotent(self):
        self.client.post(self.url(), {"value": "up"}, format="json")
        self.assertEqual(self.client.delete(self.url()).status_code, 200)
        self.assertEqual(self.client.delete(self.url()).status_code, 200)
        self.assertEqual(HintFeedback.objects.count(), 0)

    def test_vote_is_per_user_not_per_session(self):
        lab2 = LabSession.objects.create(user=self.user, scenario=self.scenario, status="RUNNING", hints_used=1)
        self.client.post(self.url(), {"value": "up"}, format="json")
        self.client.post(self.url(lab=lab2), {"value": "down"}, format="json")
        self.assertEqual(HintFeedback.objects.filter(user=self.user, hint=self.h1).count(), 1)
        self.assertEqual(HintFeedback.objects.get().value, "down")

    def test_admin_list_exposes_aggregate_counts(self):
        HintFeedback.objects.create(user=self.user, hint=self.h1, value="up")
        HintFeedback.objects.create(user=self.other, hint=self.h1, value="down")
        ma = HintAdmin(Hint, admin.site)
        req = RequestFactory().get("/admin/hints/hint/")
        req.user = self.create_user(email="su@example.test", is_staff=True)
        row = {h.order: h for h in ma.get_queryset(req)}[1]
        self.assertEqual((ma.helpful_votes(row), ma.unhelpful_votes(row)), (1, 1))
        row2 = {h.order: h for h in ma.get_queryset(req)}[2]
        self.assertEqual((ma.helpful_votes(row2), ma.unhelpful_votes(row2)), (0, 0))

    def test_writes_are_throttled(self):
        from common.testing import real_throttling
        with real_throttling(ugc_light="2/min"):
            codes = [self.client.post(self.url(), {"value": "up"}, format="json").status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])

    def test_hints_payload_returns_my_vote_so_a_reload_keeps_it(self):
        self.client.post(self.url(), {"value": "down"}, format="json")
        tiers = self.client.get(f"/api/labs/{self.lab.id}/hints/").json()["tiers"]
        self.assertEqual({t["order"]: t["feedback"] for t in tiers}, {1: "down", 2: ""})
        c = APIClient()
        c.force_authenticate(self.other)
        other_lab = LabSession.objects.create(user=self.other, scenario=self.scenario, status="RUNNING", hints_used=1)
        tiers = c.get(f"/api/labs/{other_lab.id}/hints/").json()["tiers"]
        self.assertEqual([t["feedback"] for t in tiers], ["", ""])
