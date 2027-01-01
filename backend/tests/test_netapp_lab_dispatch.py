"""na-* labs must reach their own graders through the production dispatcher.

`SimulationProvisioner.run_validation` has many slug-substring branches ahead of NetApp. This provisions
each na-* lab as a real LabSession and grades it through that dispatcher: it must fail with no work and
pass after the lab's own fix, so a substring collision cannot silently reroute a lab to another grader.
"""
from unittest.mock import MagicMock

from django.test import TestCase

from tests.composite_labs import composites
from apps.labs.tracks import product_kit
from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import netapp_engine as na
from tests import AuthMixin, ScenarioMixin
from tests.test_netapp_labs import FIXES, _Lab
from tests.test_storage_boot_labs import NA as BOOT_FIXES

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class NetappLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"NetApp {slug[-12:]}")
        scenario = self.create_scenario(
            tech=tech, slug=slug, simulation_type="netapp", lab_mode="simulation",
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
                    na.get_state(adapter.sid, slug)
                    adapter.act("login")
                    fix(adapter)

                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                finally:
                    prov.terminate(resource_id)
                    na.drop_session(str(lab.id))


class NetappSeedTests(TestCase):
    """The seed command must publish the real labs and keep the retired clones off."""

    def test_seed_activates_na_labs_and_deactivates_template_clones(self):
        from pathlib import Path

        from django.conf import settings
        from django.core.management import call_command

        from apps.question_bank.models import Scenario

        root = Path(settings.BASE_DIR).parent / "scenarios"
        call_command("seed_scenarios", dir=str(root), technologies="netapp", verbosity=0)

        active = set(Scenario.objects.filter(technology__slug="netapp", is_active=True)
                     .values_list("slug", flat=True))
        self.assertEqual(active, set(FIXES) | set(BOOT_FIXES) | composites("netapp") | {"ontap-volume-offline"} | product_kit.slugs("netapp"))
        retired = Scenario.objects.filter(technology__slug="netapp", is_active=False)
        self.assertEqual(retired.count(), 0)
        self.assertEqual(len(composites("netapp")), 149)
        self.assertEqual(Scenario.objects.filter(technology__slug="netapp").count(), 190 + len(product_kit.slugs("netapp")))
