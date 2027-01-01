"""aws-* labs must reach their own graders through the production dispatcher.

`SimulationProvisioner.run_validation` has many slug-substring branches (vmware, terraform, s3-, iam-, ec2- ...) ahead of
and around AWS. This provisions each aws-* lab as a real LabSession and grades it through that dispatcher: it must fail
with no work and pass after the lab's own fix, so a substring collision cannot silently reroute a lab to an unrelated grader.
It also checks the per-task checks and that the seed command publishes the real labs and keeps the retired clones off.
"""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.tracks import product_kit
from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import aws_engine as ae
from apps.vmware_sim import aws_labs as al
from tests import AuthMixin, ScenarioMixin
from tests.test_aws_labs import FIX, SLUGS

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


def _settle(sid):
    entry = ae._load(sid)
    for inst in entry["state"]["instances"]:
        if inst.get("_transition"):
            inst["_transition"]["at"] = 0
    ae._save(sid, entry)
    ae.get_state(sid)


class AwsLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"AWS {slug[-14:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="aws", lab_mode="simulation", validation_script=STUB_CHECK)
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
                    self.assertNotEqual(msg, "NO_VALIDATION_SCRIPT")
                    ae.get_state(sid, slug)
                    for action, payload in FIX[slug]:
                        if action == "__settle__":
                            _settle(sid)
                        else:
                            res = ae.apply_action(sid, action, payload)
                            self.assertTrue(res.get("ok"), f"{slug}: {action} failed: {res}")
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                finally:
                    prov.terminate(resource_id)
                    ae.clear_session(sid)

    def test_per_task_results_and_single_task_validation_reach_the_aws_engine(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                sid = str(lab.id)
                try:
                    results = prov.task_results(resource_id, slug)
                    self.assertEqual([t["id"] for t in results], [t[0] for t in al.LABS.labs[slug]["tasks"]])
                    self.assertFalse(results[-1]["done"])
                    ok, why = prov.validate_task(resource_id, slug, results[-1]["id"])
                    self.assertFalse(ok)
                    self.assertTrue(why)
                    ae.get_state(sid, slug)
                    for action, payload in FIX[slug]:
                        if action == "__settle__":
                            _settle(sid)
                        else:
                            ae.apply_action(sid, action, payload)
                    self.assertTrue(all(t["done"] for t in prov.task_results(resource_id, slug)))
                    self.assertTrue(prov.validate_task(resource_id, slug, results[-1]["id"])[0])
                finally:
                    prov.terminate(resource_id)
                    ae.clear_session(sid)


class AwsSeedTests(TestCase):
    """The seed command must publish the real labs and keep the retired clones off."""

    def test_seed_activates_aws_labs_and_deactivates_template_clones(self):
        from pathlib import Path

        from django.conf import settings
        from django.core.management import call_command

        from apps.question_bank.models import Scenario

        root = Path(settings.BASE_DIR).parent / "scenarios"
        call_command("seed_scenarios", dir=str(root), technologies="aws", verbosity=0)
        active = set(Scenario.objects.filter(technology__slug="aws", is_active=True).values_list("slug", flat=True))
        from apps.vmware_sim.aws_practice_map import MAP

        self.assertEqual(active, set(SLUGS) | set(MAP) | product_kit.slugs("aws"))
        retired = Scenario.objects.filter(technology__slug="aws", is_active=False)
        self.assertEqual(sorted(retired.values_list("slug", flat=True)), [])
