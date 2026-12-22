"""gcp-* labs must reach their own grader through the production dispatcher.

`SimulationProvisioner.run_validation` has many slug-substring branches (iam, disk, storage, nat, firewall ...).
This provisions each gcp-* lab as a real LabSession and grades it through that dispatcher: it must fail with no
work and pass after the lab's own documented fix, and the per-task API must agree."""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import gcp_engine as ge
from tests import AuthMixin, ScenarioMixin
from tests.test_gcp_labs import FIX

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class GcpLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug, sim_type="gcp"):
        tech = self.create_tech(name=f"GCP {slug} {sim_type}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type=sim_type, lab_mode="simulation",
                                        validation_script=STUB_CHECK)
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
            else:
                res = ge.apply_action(sid, action, payload)
                self.assertTrue(res.get("ok"), f"{action}: {res}")
        self._settle(sid)

    def _grade(self, slug, steps, sim_type):
        prov, resource_id, lab = self._provision(slug, sim_type)
        sid = str(lab.id)
        try:
            passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
            self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
            self.assertNotIn("not found", msg.lower())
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

    def test_each_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug, steps in FIX.items():
            with self.subTest(slug=slug):
                self._grade(slug, steps, "gcp")

    def test_generic_simulation_type_still_reaches_the_gcp_grader(self):
        slug = "gcp-iam-overbroad-service-account"
        self._grade(slug, FIX[slug], "generic")
