"""dcgpu-* labs must reach the GPU-hall grader through the production dispatcher (not the generic datacenter or shell path), with
per-task results for the checklist. Simulation type is `datacenter`, as in the scenario files."""
from unittest.mock import MagicMock

from django.core.cache import cache
from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import dcgpu_engine as E
from tests import AuthMixin, ScenarioMixin
from tests.test_dcgpu import FIXES

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class DcGpuDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        cache.clear()
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"dcg-{slug[-12:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="datacenter", lab_mode="simulation", validation_script=STUB_CHECK)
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
                    for act, p in fix:
                        self.assertTrue(E.apply_action(str(lab.id), act, p)["ok"], (act, p))
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    self.assertTrue(all(t["done"] for t in prov.task_results(resource_id, slug)))
                    self.assertTrue(prov.validate_task(resource_id, slug, results[-1]["id"])[0])
                finally:
                    prov.terminate(resource_id)
                    E.drop_session(str(lab.id))

    def test_marker_in_the_generic_terminal_passes_nothing(self):
        slug = "dcgpu-xid79-gpu-off-bus"
        prov, resource_id, lab = self._provision(slug)
        try:
            passed, msg = prov.run_validation(resource_id, "grep -q FIXED-OK /x\nexit 0\n", slug)
            self.assertFalse(passed)
        finally:
            prov.terminate(resource_id)
            E.drop_session(str(lab.id))
