"""dc2-* labs must reach their own graders through the production dispatcher (run_validation, validate_task, task_results):
many slug-substring branches sit ahead of the datacenter one ("bios", "vmware", "firmware", ...)."""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import datacenter_engine as dc
from tests import AuthMixin, ScenarioMixin
from tests.test_dc_support import SLUGS, Fixes

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class DcSupportDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"Datacenter {slug[-14:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="datacenter", lab_mode="simulation",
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
                    self.assertTrue(tasks and not tasks[-1]["done"], slug)
                    for action, payload in Fixes(_Adapter(sid), sid).fix(slug):
                        res = dc.apply_action(sid, action, payload)
                        self.assertTrue(res.get("ok"), f"{slug}: {action} {payload}: {res}")
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    ok, _ = prov.validate_task(resource_id, slug, prov.task_results(resource_id, slug)[0]["id"])
                    self.assertTrue(ok)
                finally:
                    prov.terminate(resource_id)
                    dc.drop_session(sid)


class _Adapter:
    """Just enough of the Base test helper for Fixes to read live state."""
    def __init__(self, sid):
        self.sid = sid

    def st(self, sid):
        return dc._load(sid)["state"]

    def srv(self, sid, asset):
        from apps.vmware_sim import datacenter_labs as dl
        return dl.server(self.st(sid), asset)
