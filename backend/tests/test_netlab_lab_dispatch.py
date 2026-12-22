"""net-* labs must reach the network-lab grader through the production dispatcher (not the terminal check.sh path), with per-task
results served for the checklist; retired template clones and old slugs must not reach it."""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import netlab_engine as ne
from tests import AuthMixin, ScenarioMixin
from tests.netlab_fixtures import FIX as MORE_FIX
from tests.test_netlab_labs import FIX

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class NetlabLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug, sim_type="networking"):
        tech = self.create_tech(name=f"Networking {slug[-14:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type=sim_type, lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def _apply(self, sid, steps):
        for dev, line in steps:
            ne.apply_action(sid, "cli", {"device": dev, "line": line})

    def test_each_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug, fix in {**FIX, **MORE_FIX}.items():
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    self.assertNotEqual(msg, "NO_VALIDATION_SCRIPT")
                    self.assertNotIn("No validation checks matched", msg)
                    results = prov.task_results(resource_id, slug)
                    self.assertTrue(results and not results[-1]["done"])
                    self.assertEqual(prov.validate_task(resource_id, slug, results[0]["id"])[0], results[0]["done"])
                    self._apply(str(lab.id), fix)
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    self.assertTrue(all(t["done"] for t in prov.task_results(resource_id, slug)))
                    self.assertTrue(prov.validate_task(resource_id, slug, results[-1]["id"])[0])
                finally:
                    prov.terminate(resource_id)
                    ne.drop_session(str(lab.id))

    def test_generic_simulation_type_still_reaches_the_network_grader(self):
        slug = "net-acl-order-guest-portal"
        prov, resource_id, lab = self._provision(slug, sim_type="generic")
        try:
            passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
            self.assertFalse(passed)
            self.assertIn("GUEST1", msg)
        finally:
            prov.terminate(resource_id)
            ne.drop_session(str(lab.id))

    def test_old_networking_slugs_do_not_reach_the_network_grader(self):
        prov, resource_id, lab = self._provision("networking-bgp-as-mismatch")
        try:
            self.assertIsNone(prov.task_results(resource_id, "networking-bgp-as-mismatch"))
        finally:
            prov.terminate(resource_id)
