"""The 18 cv-* operations labs must reach their graders through the production dispatcher (SimulationProvisioner)
and expose per-task results; a substring collision with another technology's branch must not reroute them."""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import commvault_engine as cv
from tests import AuthMixin, ScenarioMixin
from tests.test_commvault_ops_labs import FIXES, _Lab

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class CommvaultOpsDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"Commvault {slug[-12:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="commvault", lab_mode="simulation",
                                        validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_each_lab_fails_then_passes_through_the_dispatcher_with_task_results(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed: {msg}")
                    results = prov.task_results(resource_id, slug)
                    self.assertTrue(results, f"{slug}: no per-task results")
                    self.assertFalse(results[-1]["done"])

                    adapter = _Lab.__new__(_Lab)
                    adapter.slug, adapter.sid = slug, str(lab.id)
                    cv.get_state(adapter.sid, slug)
                    adapter.act("login")
                    fix(adapter)
                    adapter.settle()

                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug}: {msg}")
                    results = prov.task_results(resource_id, slug)
                    self.assertTrue(all(t["done"] for t in results))
                    ok, _ = prov.validate_task(resource_id, slug, results[0]["id"])
                    self.assertTrue(ok)
                finally:
                    prov.terminate(resource_id)
                    cv.drop_session(str(lab.id))
