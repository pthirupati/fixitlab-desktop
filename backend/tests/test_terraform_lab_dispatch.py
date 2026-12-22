"""Graded Terraform labs must reach their own grader through the production dispatcher, fail untouched and pass after the fix."""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import terraform_engine as te
from tests import AuthMixin, ScenarioMixin
from tests.test_terraform_labs import ALL, FIX

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class TerraformLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"Terraform {slug[-12:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="terraform", lab_mode="simulation", validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def _apply_fix(self, sid, steps):
        for step in steps:
            if step[0] == "cli":
                te.apply_action(sid, "terraform_cli", {"command": step[1]})
            else:
                files = dict(te._load(sid)["state"]["files"])
                if step[0] == "edit":
                    files[step[1]] = files[step[1]].replace(step[2], step[3], 1)
                    te.apply_action(sid, "save_files", {"files": {step[1]: files[step[1]]}})
                elif step[0] == "write":
                    te.apply_action(sid, "save_files", {"files": {step[1]: step[2]}})
                else:
                    te.apply_action(sid, "delete_file", {"path": step[1]})

    def test_each_lab_grades_through_the_dispatcher_fail_then_pass_and_has_task_checks(self):
        for slug in ALL:
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    tasks = prov.task_results(resource_id, slug)
                    self.assertTrue(tasks and not tasks[-1]["done"])
                    self._apply_fix(str(lab.id), FIX[slug])
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    ok, _ = prov.validate_task(resource_id, slug, tasks[0]["id"])
                    self.assertTrue(ok)
                finally:
                    prov.terminate(resource_id)
                    te.drop_session(str(lab.id))
