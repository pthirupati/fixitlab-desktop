"""gn-* and inf-* labs must reach the GPU-node grader through the production dispatcher (not the generic-shell check.sh path, whose
FIXED-OK and `nvidia-smi` checks the retired clones used), with per-task results for the checklist and working HTTP views."""
from unittest.mock import MagicMock

from django.core.cache import cache
from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import gpu_engine as ge
from tests import AuthMixin, ScenarioMixin
from tests.gpu_lab_fixes import FIXES

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class GpuLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug, tech_name="gpu"):
        tech = self.create_tech(name=f"{tech_name}-{slug[-10:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="gpu", lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_each_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    self.assertNotEqual(msg, "NO_VALIDATION_SCRIPT")
                    results = prov.task_results(resource_id, slug)
                    self.assertTrue(results and not results[-1]["done"])
                    self.assertEqual(prov.validate_task(resource_id, slug, results[0]["id"])[0], results[0]["done"])
                    for line in fix:
                        ge.apply_action(str(lab.id), "cli", {"line": line})
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    self.assertTrue(all(t["done"] for t in prov.task_results(resource_id, slug)))
                    self.assertTrue(prov.validate_task(resource_id, slug, results[-1]["id"])[0])
                finally:
                    prov.terminate(resource_id)
                    ge.drop_session(str(lab.id))

    def test_a_marker_write_in_the_generic_lab_terminal_passes_nothing(self):
        prov, resource_id, lab = self._provision("gn-vram-oom-holder")
        try:
            # whatever check.sh says (a FIXED-OK grep, a bare nvidia-smi) is ignored: the dispatcher grades the node model
            passed, msg = prov.run_validation(resource_id, "grep -q FIXED-OK /opt/fixitlab/x\nexit 0\n", "gn-vram-oom-holder")
            self.assertFalse(passed)
            self.assertNotIn("FIXED-OK", msg)
        finally:
            prov.terminate(resource_id)
            ge.drop_session(str(lab.id))

    def test_former_gpu_clones_are_graded_on_the_node_model(self):
        prov, resource_id, lab = self._provision("academy-gpu-002-build-cuda")
        try:
            tasks = prov.task_results(resource_id, "academy-gpu-002-build-cuda")
            self.assertTrue(tasks)
            self.assertFalse(all(t["done"] for t in tasks))
        finally:
            prov.terminate(resource_id)

    def test_http_views_serve_state_run_commands_and_refuse_fix_actions(self):
        slug = "gn-vram-oom-holder"
        client, user = self.auth_client(self.user)
        tech = self.create_tech(name="gpu-http")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="gpu", lab_mode="simulation")
        lab = LabSession.objects.create(user=user, scenario=scenario, status="RUNNING")
        base = f"/api/vmware/gpu/sessions/{lab.id}/"
        try:
            r = client.get(base)
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r.data["modelled"])
            self.assertEqual(r.data["lab"]["total"], 3)
            r = client.post(base + "action/", {"action": "cli", "payload": {"line": "kill 3377"}}, format="json")
            self.assertEqual(r.status_code, 200)
            self.assertTrue(next(t for t in r.data["state"]["lab"]["tasks"] if t["id"] == "free")["done"])
            r = client.post(base + "action/", {"action": "clear_failure", "payload": {}}, format="json")
            self.assertEqual(r.status_code, 400)
            from rest_framework.test import APIClient
            other = APIClient()
            other.force_authenticate(user=self.create_user("other@test.com"))
            self.assertEqual(other.get(base).status_code, 404)
            self.assertEqual(client.post(base + "release/", {}, format="json").status_code, 200)
        finally:
            cache.delete(f"gpu_session:{lab.id}")
