"""The post-deploy graded-lab probes (scripts/e2e_graded_labs.py) must themselves work.

The production E2E drives a sample of the rebuilt, engine-graded labs with their documented fixes, checks that retired
labs cannot be started, that code is graded in the sandbox and that Check is rate-limited per session. Those probes only
run after a deploy, so a rename, a retirement or an engine change could break them unnoticed until the next release.
This module runs the SAME probe code against the seeded catalog inside the unit-test suite, with the provisioner
standing in for StartLabView (the way test_vsphere_commvault_hints_and_check_http.py does).

The documented fixes are read from tests/test_<tech>_labs.py (the unit tests that prove them), so this file also pins
that every probed engine still has at least one lab whose fix can be driven over HTTP.
"""
import importlib.util
import sys
from pathlib import Path
from unittest.mock import MagicMock

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from tests import AuthMixin

ROOT = Path(settings.BASE_DIR).parent
# Technology directories that hold the probed labs (aws alone is 400+ files, so the list is kept to what is probed).
TECH_DIRS = "gcp,aws,azure,datacenter,networking,docker,terraform,soc,nmap,kubernetes,python"
# Engines whose every documented fix needs simulated time (a job queue / commissioning clock); verified by their own
# unit tests with a rewound clock, so there is deliberately no HTTP probe for them.
NO_HTTP_PROBE = {"baremetal", "awx"}


def _probes():
    spec = importlib.util.spec_from_file_location("e2e_graded_labs", ROOT / "scripts" / "e2e_graded_labs.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("e2e_graded_labs", mod)
    spec.loader.exec_module(mod)
    return mod


class GradedProbeBase(TestCase, AuthMixin):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_scenarios", dir=str(ROOT / "scenarios"), technologies=TECH_DIRS, verbosity=0)

    def setUp(self):
        self.probes = _probes()
        self.user = self.create_user(email="probe@test.com", is_staff=True)
        self.prov = SimulationProvisioner()
        self.resources = {}

        def start(user, scenario):
            lab = LabSession.objects.create(user=user, scenario=scenario, status="RUNNING", provider="simulation")
            session = MagicMock()
            session.id, session.scenario = lab.id, scenario
            resource_id, _ = self.prov.provision(session)
            LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
            self.resources[str(lab.id)] = resource_id
            return str(lab.id)

        def stop(sid, user):
            rid = self.resources.pop(str(sid), None)
            if rid:
                self.prov.terminate(rid)

        self.hooks = self.probes.Hooks(start=start, stop=stop)
        self.stats = self.probes.Stats()

    def assert_clean(self, minimum_passes):
        self.assertEqual(self.stats.failed, 0, self.stats.errors)
        self.assertGreaterEqual(self.stats.passed, minimum_passes)


class DocumentedFixProbeTests(GradedProbeBase):
    def test_every_http_drivable_engine_has_a_probe_lab(self):
        picks, skips = self.probes.pick_probe_labs(1)
        probed = {e.key for e, _sc, _steps in picks}
        missing_from_seed = set(self.probes.ENGINES) - NO_HTTP_PROBE - probed
        self.assertFalse(missing_from_seed, f"engines with no active, HTTP-drivable probe lab: {missing_from_seed}; skips={skips}")

    def test_documented_fixes_pass_through_the_production_validate_api(self):
        n = self.probes.probe_graded_fixes(self.stats, self.user, self.hooks, per_engine=1)
        self.assertGreaterEqual(n, len(set(self.probes.ENGINES) - NO_HTTP_PROBE))
        # per probed lab: fresh fails, fix applied, validate passes, session completed
        self.assert_clean(minimum_passes=4 * n)

    def test_fix_that_needs_simulated_time_is_reported_as_a_skip_not_driven(self):
        found = self.probes.documented_fix("gcp-spot-vm-preempted")
        self.assertIsNotNone(found)
        self.assertIsInstance(found[1], str)
        self.assertIn("time", found[1])
        self.assertIsNone(self.probes.documented_fix("not-a-real-lab-slug"))

    def test_a_wrong_or_partial_fix_is_caught_not_waved_through(self):
        """The probe must be able to fail. A different lab's fix is refused by the engine; the diagnostic step alone is
        accepted by the engine but must not pass validate (only the real change does)."""
        from apps.question_bank.models import Scenario

        engine = self.probes.ENGINES["gcp"]
        fixes = self.probes.load_fixes(engine)
        sc = Scenario.objects.get(slug="gcp-firewall-blocks-ssh")

        wrong = engine.adapt(fixes["gcp-iam-overbroad-service-account"])
        self.probes.probe_one_graded(self.stats, self.user, sc, engine, wrong, self.hooks)
        self.assertEqual(self.stats.failed, 1, self.stats.errors)
        self.assertTrue(any("documented fix" in e for e in self.stats.errors), self.stats.errors)

        partial = engine.adapt(fixes["gcp-firewall-blocks-ssh"])[:1]  # only the Connectivity Test, no firewall rule
        self.probes.probe_one_graded(self.stats, self.user, sc, engine, partial, self.hooks)
        self.assertEqual(self.stats.failed, 2, self.stats.errors)
        self.assertTrue(any("validate PASS" in e for e in self.stats.errors), self.stats.errors)


class RetiredAndGuardProbeTests(GradedProbeBase):
    def test_retired_labs_are_not_startable(self):
        # Every catalogue lab is published now, so the probe's population is made here.
        from apps.question_bank.models import Scenario

        ids = list(Scenario.objects.filter(is_practice=False).order_by("slug").values_list("id", flat=True)[:4])
        Scenario.objects.filter(id__in=ids).update(is_active=False)
        self.probes.probe_retired_not_startable(self.stats, self.user, sample=30)
        self.assert_clean(minimum_passes=2)

    def test_check_lockout_engages_after_the_free_failures(self):
        self.probes.probe_check_lockout(self.stats, self.user, self.hooks, "nmap")
        self.assert_clean(minimum_passes=1)

    def test_sandbox_grades_a_python_lab_fail_then_pass(self):
        done = self.probes.probe_sandbox_grading(self.stats, self.user, self.hooks, languages=("python",))
        self.assert_clean(minimum_passes=2)
        self.assertIn("python", done)
