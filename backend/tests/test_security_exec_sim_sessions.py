"""Security: every simulation session endpoint is bound to the LabSession owner.

Guessing/learning another user's session UUID must not allow reading, acting on or
releasing that user's simulation; ended sessions must reject actions; anonymous
callers are refused.  Iterates EVERY ``*-state/-action/-release`` route in
apps.vmware_sim.urls so a newly added technology cannot ship unbound.
"""
import uuid
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import get_resolver, reverse
from rest_framework.test import APIClient

from apps.labs.models import LabSession
from apps.question_bank.models import Scenario, Technology

User = get_user_model()


def _session_routes():
    import apps.vmware_sim.urls as u
    out = []
    for p in u.urlpatterns:
        name = getattr(p, "name", "") or ""
        if "<uuid:session_id>" in str(p.pattern) and name:
            out.append(name)
    return sorted(set(out))


class SimSessionOwnershipTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = User.objects.create_user("simowner", "simowner@test.com", "Pass123!x")
        cls.other = User.objects.create_user("simother", "simother@test.com", "Pass123!x")
        cls.tech = Technology.objects.create(
            name="SimSec", slug="simsec", description="d", price=1, is_active=True)
        cls.scen = Scenario.objects.create(
            title="t", description="d", technology=cls.tech, slug="simsec-1",
            category="x", difficulty="easy", is_free=True, is_active=True)
        cls.running = LabSession.objects.create(user=cls.owner, scenario=cls.scen, status="RUNNING")
        cls.ended = LabSession.objects.create(user=cls.owner, scenario=cls.scen, status="COMPLETED")

    def test_route_inventory_not_empty(self):
        self.assertGreater(len(_session_routes()), 40)

    def _call(self, client, name, sid):
        url = reverse(name, kwargs={"session_id": sid})
        if name.endswith("-state") or name == "active-faults":
            return client.get(url)
        return client.post(url, {"action": "noop", "payload": {}}, format="json")

    def test_other_user_is_refused_everywhere(self):
        c = APIClient()
        c.force_authenticate(self.other)
        bad = []
        for name in _session_routes():
            r = self._call(c, name, self.running.id)
            if r.status_code not in (400, 403, 404):
                bad.append((name, r.status_code))
        self.assertEqual(bad, [])

    def test_anonymous_is_refused_everywhere(self):
        c = APIClient()
        bad = []
        for name in _session_routes():
            r = self._call(c, name, self.running.id)
            if r.status_code not in (401, 403):
                bad.append((name, r.status_code))
        self.assertEqual(bad, [])

    def test_unknown_session_id_is_refused_everywhere(self):
        c = APIClient()
        c.force_authenticate(self.owner)
        bad = []
        for name in _session_routes():
            r = self._call(c, name, uuid.uuid4())
            if r.status_code not in (400, 403, 404):
                bad.append((name, r.status_code))
        self.assertEqual(bad, [])

    def test_ended_session_rejects_actions(self):
        c = APIClient()
        c.force_authenticate(self.owner)
        bad = []
        for name in _session_routes():
            if not name.endswith("-action"):
                continue
            r = self._call(c, name, self.ended.id)
            if r.status_code not in (400, 403, 404):
                bad.append((name, r.status_code))
        self.assertEqual(bad, [])
