"""Hints and Check through the real HTTP endpoints for every published VMware, Commvault, NetApp and data-centre lab.

The browser harness has no /api/labs routes, so this covers what it could not: each lab's session provisions
through the production provisioner, the hints endpoint reveals real, distinct hint text tier by tier, and the
validate endpoint answers an untouched lab with a fail (never an auto-pass, never a 5xx) plus a reason.
"""
from pathlib import Path
from unittest.mock import MagicMock

from django.conf import settings
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.question_bank.models import Scenario
from django.test import TestCase
from tests import AuthMixin


class HintsAndCheckHttpTests(TestCase, AuthMixin):
    @classmethod
    def setUpTestData(cls):
        root = Path(settings.BASE_DIR).parent / "scenarios"
        call_command("seed_scenarios", dir=str(root), technologies="vmware,commvault,netapp,dellemc,datacenter,soc,openstack,azure,gcp,aws,windows,baremetal,peoplesoft,docker,terraform,kubernetes,grafana,prometheus,nmap,wireshark,ansible,devops,gitops,ai-ml,prompt-engineering,networking,database,mysql,postgresql,sqlite,opentelemetry,service-mesh,security,devsecops-supplychain,gpu,ai-infra,linux,rhel-linux,shell-script", verbosity=0)

    def test_every_published_lab_serves_hints_and_fails_check_untouched(self):
        user = self.create_user()
        client = APIClient()
        client.force_authenticate(user=user)
        scenarios = list(Scenario.objects.filter(technology__slug__in=["vmware", "commvault", "netapp", "dellemc", "datacenter", "soc", "openstack", "azure", "gcp", "aws", "windows", "baremetal", "peoplesoft", "docker", "terraform", "kubernetes", "grafana", "prometheus", "nmap", "wireshark", "ansible", "devops", "gitops", "ai-ml", "prompt-engineering", "networking", "database", "mysql", "postgresql", "sqlite", "opentelemetry", "service-mesh", "security", "devsecops-supplychain", "gpu", "ai-infra", "linux", "rhel-linux", "shell-script"], is_active=True))
        self.assertGreaterEqual(len(scenarios), 900)  # 912 active after the 2026-10 retirement waves (was 1200 before ~600 forgeable or duplicate labs were retired)
        for sc in scenarios:
            with self.subTest(slug=sc.slug):
                lab = LabSession.objects.create(user=user, scenario=sc, status="RUNNING", provider="simulation")
                session = MagicMock()
                session.id, session.scenario = lab.id, sc
                prov = SimulationProvisioner()
                resource_id, _ = prov.provision(session)
                LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
                try:
                    texts = []
                    for _ in range(3):
                        res = client.post(f"/api/labs/{lab.id}/hints/")
                        self.assertEqual(res.status_code, 200, (sc.slug, res.content[:200]))
                        texts.append(res.data["hint"]["content"])
                    self.assertEqual(len(texts), 3, f"{sc.slug}: expected 3 revealed hints, got {len(texts)}")
                    self.assertEqual(len(set(texts)), 3, f"{sc.slug}: hints repeat")
                    self.assertTrue(all(len(t) > 25 for t in texts), sc.slug)
                    res = client.post(f"/api/labs/{lab.id}/validate/")
                    self.assertEqual(res.status_code, 200, (sc.slug, res.content[:300]))
                    self.assertFalse(res.data.get("passed"), f"{sc.slug} auto-passed untouched: {res.data}")
                    self.assertTrue(res.data.get("message") or res.data.get("output"), f"{sc.slug}: no reason given")
                finally:
                    prov.terminate(resource_id)


class DatacenterSupportAndGpuHintsAndCheckHttpTests(TestCase, AuthMixin):
    """Explicit, named coverage for the dc2-* (support workflow) and dcgpu-* (GPU hall) labs.

    They are also swept by the big test above (technology "datacenter"), but that test only asserts a global
    floor, so a family could silently drop out of it. This one pins both families and runs the same HTTP flow.
    """

    @classmethod
    def setUpTestData(cls):
        root = Path(settings.BASE_DIR).parent / "scenarios"
        call_command("seed_scenarios", dir=str(root), technologies="datacenter", verbosity=0)

    def test_dc2_and_dcgpu_labs_serve_hints_and_fail_check_untouched(self):
        user = self.create_user()
        client = APIClient()
        client.force_authenticate(user=user)
        scenarios = list(Scenario.objects.filter(technology__slug="datacenter", is_active=True).filter(slug__startswith="dc2-") | Scenario.objects.filter(technology__slug="datacenter", is_active=True).filter(slug__startswith="dcgpu-"))
        dc2 = [s for s in scenarios if s.slug.startswith("dc2-")]
        gpu = [s for s in scenarios if s.slug.startswith("dcgpu-")]
        self.assertGreaterEqual(len(dc2), 10, [s.slug for s in dc2])
        self.assertGreaterEqual(len(gpu), 8, [s.slug for s in gpu])
        for sc in scenarios:
            with self.subTest(slug=sc.slug):
                lab = LabSession.objects.create(user=user, scenario=sc, status="RUNNING", provider="simulation")
                session = MagicMock()
                session.id, session.scenario = lab.id, sc
                prov = SimulationProvisioner()
                resource_id, _ = prov.provision(session)
                LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
                try:
                    texts = []
                    for _ in range(3):
                        res = client.post(f"/api/labs/{lab.id}/hints/")
                        self.assertEqual(res.status_code, 200, (sc.slug, res.content[:200]))
                        texts.append(res.data["hint"]["content"])
                    self.assertEqual(len(set(texts)), 3, f"{sc.slug}: hints repeat")
                    self.assertTrue(all(len(t) > 25 for t in texts), sc.slug)
                    res = client.post(f"/api/labs/{lab.id}/validate/")
                    self.assertEqual(res.status_code, 200, (sc.slug, res.content[:300]))
                    self.assertFalse(res.data.get("passed"), f"{sc.slug} auto-passed untouched: {res.data}")
                    self.assertTrue(res.data.get("message") or res.data.get("output"), f"{sc.slug}: no reason given")
                finally:
                    prov.terminate(resource_id)
