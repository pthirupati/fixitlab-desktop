"""Wireshark labs must reach the Wireshark grader through the production dispatcher.

`SimulationProvisioner.run_validation` has many slug-substring branches (dns/dhcp/http/tls words appear in several
other technologies). This provisions each graded Wireshark lab as a real LabSession and grades it through that
dispatcher: it must fail with no work, pass after the lab's documented solve, and answer the per-task checks
("Check this task") from the same engine.
"""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import wireshark_engine as we
from tests import AuthMixin, ScenarioMixin
from tests.test_wireshark_labs import SLUGS, solve

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class WiresharkLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"Wireshark {slug[-14:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="wireshark", lab_mode="simulation",
                                        validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_each_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                sid = str(lab.id)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    tasks = prov.task_results(resource_id, slug)
                    self.assertIsNotNone(tasks, f"{slug}: no per-task results from the dispatcher")
                    self.assertGreaterEqual(len(tasks), 4)
                    we.get_state(sid, slug)
                    for action, payload in solve(slug):
                        res = we.apply_action(sid, action, payload)
                        self.assertTrue(res.get("ok"), (slug, action, res))
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its solve: {msg}")
                    first = prov.task_results(resource_id, slug)[0]["id"]
                    ok, _ = prov.validate_task(resource_id, slug, first)
                    self.assertTrue(ok)
                finally:
                    prov.terminate(resource_id)
                    we.drop_session(sid)
