"""Wave-2 gcp-* labs reach their own grader through the production dispatcher (SimulationProvisioner.run_validation): they fail
with no work, pass after their documented fix, and the per-task API agrees. Probes that are expected to fail before the fix
(kubectl, ssh) are allowed to report ok=False, exactly as the console shows them."""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import gcp_engine as ge
from tests import AuthMixin, ScenarioMixin
from tests.test_gcp_labs_wave2 import FIX2

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"
MAY_FAIL = ("gke_kubectl", "ssh_exec")


class GcpWave2DispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"GCP {slug}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="gcp", lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def _settle(self, sid):
        entry = ge._load(sid)
        for i in entry["state"]["instances"]:
            if i.get("_transition"):
                i["_transition"]["started_ts"] = 0
        ge._save(sid, entry)
        ge.get_state(sid)

    def _fix(self, sid, steps):
        ge.apply_action(sid, "login", {"user": "admin@fixitlab.io"})
        for action, payload in steps:
            if action == "settle":
                self._settle(sid)
                continue
            res = ge.apply_action(sid, action, payload)
            if action not in MAY_FAIL:
                self.assertTrue(res.get("ok"), f"{action}: {res}")
        self._settle(sid)

    def test_each_wave2_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug, steps in FIX2.items():
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                sid = str(lab.id)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    tasks = prov.task_results(resource_id, slug)
                    self.assertIsNotNone(tasks, f"{slug}: no per-task results from the provisioner")
                    self.assertFalse(tasks[-1]["done"])
                    self._fix(sid, steps)
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    for t in prov.task_results(resource_id, slug):
                        ok, _ = prov.validate_task(resource_id, slug, t["id"])
                        self.assertTrue(ok, f"{slug}/{t['id']}")
                finally:
                    prov.terminate(resource_id)
                    ge.drop_session(sid)
