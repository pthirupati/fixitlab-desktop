"""dcgpu-* labs are reachable through the datacenter HTTP views (state overlay + action routing)."""

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.labs.models import LabSession
from apps.question_bank.models import Scenario, Technology

User = get_user_model()
SLUG = "dcgpu-xid79-gpu-off-bus"


class DcgpuHttpRouteTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        user = User.objects.create_user(username="dcgpu-http", email="dcgpu-http@example.com", password="testpass123", is_staff=True)
        self.client.force_authenticate(user=user)
        tech, _ = Technology.objects.get_or_create(slug="datacenter", defaults={"name": "Data Center", "price": 0, "is_free": True})
        scen, _ = Scenario.objects.get_or_create(slug=SLUG, defaults={
            "title": "GPU off the bus", "technology": tech, "lab_mode": "simulation", "simulation_type": "datacenter",
            "is_active": True, "is_free": True, "description": "CONTEXT: t\n\nENVIRONMENT: t\n\nOBJECTIVE: t",
            "objectives": ["x"], "time_limit": 600, "max_score": 100})
        self.session = LabSession.objects.create(user=user, scenario=scen, status="RUNNING", provider="simulation",
                                                 container_id="sim-dcgpu-http", duration_limit=600)
        self.base = f"/api/vmware/datacenter/sessions/{self.session.id}/"

    def test_state_carries_the_gpu_hall(self):
        res = self.client.get(self.base)
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data["hall"]["nodes"])
        self.assertTrue(res.data["graded"])

    def test_gpu_actions_reach_the_dcgpu_engine_and_refusals_are_400(self):
        self.client.get(self.base)
        ok = self.client.post(self.base + "action/", {"action": "dcgm_health", "payload": {"node": "dgx-01"}}, format="json")
        self.assertEqual(ok.status_code, 200)
        self.assertIn("hall", ok.data["state"])
        refused = self.client.post(self.base + "action/", {"action": "gpu_reset", "payload": {"node": "dgx-01", "gpu": 0}}, format="json")
        self.assertEqual(refused.status_code, 400)
        self.assertFalse(refused.data["ok"])
        shortcut = self.client.post(self.base + "action/", {"action": "clear_fault", "payload": {}}, format="json")
        self.assertEqual(shortcut.status_code, 400)
