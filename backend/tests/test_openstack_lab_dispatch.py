"""os-* labs must reach their own graders through the production dispatcher (many slug-substring branches come first)."""
from unittest import mock
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import openstack_engine as eng
from apps.vmware_sim import openstack_world as W
from tests import AuthMixin, ScenarioMixin
from tests.test_openstack_labs import FIXES, runline

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class OpenStackLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()
        patch = mock.patch.object(W, "PENDING_SECONDS", 0)
        patch.start()
        self.addCleanup(patch.stop)

    def _provision(self, slug):
        tech = self.create_tech(name=f"OpenStack {slug[-14:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="openstack", lab_mode="simulation",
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
        for slug, lines in FIXES.items():
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                sid = str(lab.id)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    self.assertNotEqual(msg, "NO_VALIDATION_SCRIPT")
                    tasks = prov.task_results(resource_id, slug)
                    self.assertTrue(tasks and not any(t["done"] for t in tasks))
                    eng.apply_action(sid, "login", {"user": "admin"})
                    for line in lines:
                        res = runline(sid, line)
                        if not line.startswith("!"):
                            self.assertTrue(res["ok"], f"{line}: {res.get('stderr')}")
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    first = tasks[0]["id"]
                    self.assertTrue(prov.validate_task(resource_id, slug, first)[0])
                finally:
                    prov.terminate(resource_id)
                    eng.drop_session(sid)
