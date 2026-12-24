"""bm-* and the rebuilt maas-* labs must reach their own graders through the production dispatcher.

`SimulationProvisioner.run_validation` has many slug-substring branches ahead of the bare-metal one. This provisions each lab
as a real LabSession and grades it through that dispatcher: it must fail with no work and pass after the lab's own fix, and the
per-task endpoints (`task_results`, `validate_task`) must answer for it, so a substring collision cannot silently reroute a lab.
"""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import baremetal_engine as bm
from tests import AuthMixin, ScenarioMixin
from tests.test_baremetal_labs import FIX, SLUGS

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class BaremetalLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"Baremetal {slug[-14:]}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="baremetal", lab_mode="simulation",
                                        validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def _wait(self, sid):
        entry = bm._load(sid)
        bm._tick(entry["state"], now=bm._now() + 10_000, session_id=sid)
        bm._save(sid, entry)

    def test_each_lab_grades_through_the_dispatcher_fail_then_pass(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                prov, resource_id, lab = self._provision(slug)
                sid = str(lab.id)
                try:
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    self.assertNotEqual(msg, "NO_VALIDATION_SCRIPT")
                    tasks = prov.task_results(resource_id, slug)
                    self.assertGreaterEqual(len(tasks), 3)
                    self.assertFalse(tasks[-1]["done"])
                    bm.get_state(sid, slug)
                    bm.apply_action(sid, "login", {})
                    for action, payload in FIX[slug]:
                        if action == "__wait__":
                            self._wait(sid)
                        else:
                            res = bm.apply_action(sid, action, payload)
                            self.assertTrue(res.get("ok"), f"{action}: {res}")
                    passed, msg = prov.run_validation(resource_id, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    first = prov.task_results(resource_id, slug)[0]
                    self.assertTrue(first["done"])
                    ok, _ = prov.validate_task(resource_id, slug, first["id"])
                    self.assertTrue(ok)
                finally:
                    prov.terminate(resource_id)
                    bm.drop_session(sid)


class BaremetalSeedTests(TestCase):
    """The seed command must publish the graded labs and keep the retired clones off."""

    def test_seed_activates_graded_labs_and_deactivates_template_clones(self):
        from pathlib import Path

        from django.conf import settings
        from django.core.management import call_command

        from apps.question_bank.models import Scenario

        root = Path(settings.BASE_DIR).parent / "scenarios"
        call_command("seed_scenarios", dir=str(root), technologies="baremetal", verbosity=0)
        active = set(Scenario.objects.filter(technology__slug="baremetal", is_active=True).values_list("slug", flat=True))
        self.assertTrue(set(SLUGS) <= active)
        retired = Scenario.objects.filter(technology__slug="baremetal", is_active=False)
        self.assertEqual(retired.count(), 94 + 40 + 11)  # (vmware-guest-down now lives under vmware) + 40 FIXED-OK placeholders (D-001) + 12 forgeable legacy labs retired 2026-10-26
        self.assertEqual(sum(1 for s in retired if s.slug.startswith("academy-baremetal-")), 94)
        # the 12 legacy labs retired on 2026-10-26 keep their own prefixes (maas-, lxd-, kvm-, ...); none may be a graded slug
        self.assertFalse({s.slug for s in retired if not s.slug.startswith("academy-baremetal-")} & set(SLUGS))
        self.assertFalse(any(s.startswith("academy-baremetal-") for s in active))
