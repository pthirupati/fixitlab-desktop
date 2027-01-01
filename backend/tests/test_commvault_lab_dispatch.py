"""cv-* labs must reach their own graders through the production dispatcher.

`SimulationProvisioner.run_validation` has many slug-substring branches ahead of Commvault
(vmware, awx, devops, terraform …). This provisions each cv-* lab as a real LabSession and grades
it through that dispatcher: it must fail with no work and pass after the lab's own fix, so a
substring collision cannot silently reroute a lab to an unrelated grader.
"""
from unittest.mock import MagicMock

from django.test import TestCase

from tests.composite_labs import composites
from apps.labs.tracks import product_kit
from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import commvault_engine as cv
from tests import AuthMixin, ScenarioMixin
from tests.test_commvault_labs import FIXES, _Lab
from tests.test_commvault_ops_labs import FIXES as OPS_FIXES
from tests.test_commvault_vmware_fabric import VMWARE_FIXES

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class CommvaultLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"Commvault {slug[-12:]}")
        scenario = self.create_scenario(
            tech=tech, slug=slug, simulation_type="commvault", lab_mode="simulation",
            validation_script=STUB_CHECK,
        )
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_each_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")

                    adapter = _Lab.__new__(_Lab)
                    adapter.slug, adapter.sid = slug, str(lab.id)
                    cv.get_state(adapter.sid, slug)
                    adapter.act("login")
                    fix(adapter)
                    adapter.settle()

                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                finally:
                    prov.terminate(resource_id)
                    cv.drop_session(str(lab.id))


    def test_cross_tech_labs_are_not_routed_to_the_vcenter_grader(self):
        # Their slugs contain "vmware"; they must reach the Commvault grader, fail with no work, and pass after both fixes.
        for slug, fix in VMWARE_FIXES.items():
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    adapter = _Lab.__new__(_Lab)
                    adapter.slug, adapter.sid = slug, str(lab.id)
                    cv.get_state(adapter.sid, slug)
                    adapter.act("login")
                    fix(adapter)
                    adapter.settle()
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                finally:
                    prov.terminate(resource_id)
                    cv.drop_session(str(lab.id))


class CommvaultSeedTests(TestCase):
    """The seed command must publish the real labs and keep the retired clones off."""

    def test_seed_activates_cv_labs_and_deactivates_template_clones(self):
        from pathlib import Path

        from django.conf import settings
        from django.core.management import call_command

        from apps.question_bank.models import Scenario

        root = Path(settings.BASE_DIR).parent / "scenarios"
        call_command("seed_scenarios", dir=str(root), technologies="commvault", verbosity=0)

        active = set(Scenario.objects.filter(technology__slug="commvault", is_active=True)
                     .values_list("slug", flat=True))
        self.assertEqual(active, set(FIXES) | set(VMWARE_FIXES) | set(OPS_FIXES) | composites("commvault")
                         | {"cv-vm-backup-missing-client"} | product_kit.slugs("commvault"))
        retired = Scenario.objects.filter(technology__slug="commvault", is_active=False)
        self.assertEqual(retired.count(), 0)
        self.assertEqual(len(composites("commvault")), 149)
        # Progress rows reference scenarios by FK; retiring must not delete any.
        self.assertEqual(Scenario.objects.filter(technology__slug="commvault").count(), 180 + len(product_kit.slugs("commvault")))
