"""dock-* labs must reach the Docker grader through the production dispatcher (not the terminal check.sh path),
with per-task results served for the checklist, and the retired academy clones must not."""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import docker_engine as de
from tests import AuthMixin, ScenarioMixin
from tests.test_docker_labs import FIX

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class DockerLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"Docker {slug[-14:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="docker", lab_mode="simulation",
                                        validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def _apply(self, sid, steps):
        for step in steps:
            if step[0] == "cli":
                de.apply_action(sid, "cli", {"line": step[1]})
            else:
                de.apply_action(sid, "write_file", {"path": step[1], "content": step[2]})

    def test_each_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug, fix in FIX.items():
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    self.assertNotEqual(msg, "NO_VALIDATION_SCRIPT")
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
                    de.drop_session(str(lab.id))

    def test_unregistered_docker_labs_keep_the_terminal_grader(self):
        prov, resource_id, lab = self._provision("docker-unregistered-lab")
        try:
            self.assertIsNone(prov.task_results(resource_id, "docker-unregistered-lab"))
        finally:
            prov.terminate(resource_id)
