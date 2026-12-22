"""prom-* and graf-* labs must reach the monitoring grader through the production dispatcher.

`SimulationProvisioner.run_validation` has many slug-substring branches ahead of the monitoring one. This provisions each lab
as a real LabSession and grades it through that dispatcher: it must fail with no work and pass after the lab's own fix, so a
substring collision cannot silently reroute a lab to an unrelated grader (and the stub check.sh `exit 0` can never pass it)."""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import monitoring_engine as mon
from tests import AuthMixin, ScenarioMixin
from tests.monitoring_lab_helpers import Lab
from tests.test_monitoring_labs_graf import FIXES as GRAF_FIXES
from tests.test_monitoring_labs_prom import FIXES as PROM_FIXES

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class MonitoringLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug, sim_type):
        tech = self.create_tech(name=f"Monitoring {slug[-14:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type=sim_type, lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def _run(self, fixes, sim_type):
        for slug, fix in fixes.items():
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug, sim_type)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    self.assertNotEqual(msg, "NO_VALIDATION_SCRIPT", slug)
                    results = prov.task_results(resource_id, slug)
                    self.assertTrue(results and len(results) >= 3, f"{slug}: provisioner returns no per-task results")
                    adapter = Lab.__new__(Lab)
                    adapter.slug, adapter.sid = slug, str(lab.id)
                    mon.get_state(adapter.sid, slug)
                    fix(adapter)
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    results = prov.task_results(resource_id, slug)
                    self.assertTrue(all(t["done"] for t in results), slug)
                    ok, why = prov.validate_task(resource_id, slug, results[0]["id"])
                    self.assertTrue(ok, why)
                finally:
                    prov.terminate(resource_id)
                    mon.drop_session(str(lab.id))

    def test_prometheus_labs_grade_through_the_dispatcher_fail_then_pass(self):
        self._run(PROM_FIXES, "prometheus")

    def test_grafana_labs_grade_through_the_dispatcher_fail_then_pass(self):
        self._run(GRAF_FIXES, "grafana")
