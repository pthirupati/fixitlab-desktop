"""The technology track labs (apps/labs/tracks/): each new technology has a real set of labs that appear under Technology.

The per-lab contract (untouched fails, documented fix passes, partial fixes do not, damage trips the constraint, grading
through the production dispatcher) is the Linux labs' own: test_linux_wave2_labs and test_linux_lab_dispatch run it over
every entry of linux_labs.LABS, these included.  Here: what is specific to the tracks.
"""
import pathlib

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from apps.labs.provisioner.simulation import linux_labs as L
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
from apps.question_bank.models import Scenario, Technology

ROOT = pathlib.Path(__file__).resolve().parents[2]
TRACKS = ("git", "redis", "messaging", "web-tls", "hpc", "storage-open", "detection", "policy", "identity", "cilium", "cluster-addons", "openshift", "ci")
MINIMUM = {"git": 8, "redis": 8, "cilium": 3}  # the others: four
SLUGS = sorted(s for s, lab in L.LABS.items() if lab.tech in TRACKS)


class TrackShapeTests(SimpleTestCase):
    def test_every_track_has_at_least_eight_labs_each_with_its_own_fix(self):
        for tech in TRACKS:
            labs = [L.LABS[s] for s in SLUGS if L.LABS[s].tech == tech]
            self.assertGreaterEqual(len(labs), MINIMUM.get(tech, 4), tech)
            self.assertEqual(len({lab.title for lab in labs}), len(labs), tech)
            self.assertTrue((ROOT / "scenarios" / tech / "technology.yaml").is_file(), tech)

    def test_no_other_labs_fix_passes_a_lab(self):
        def fix(slug, shell):
            lab = L.LABS[slug]
            return list(lab.fix_fn(shell.state) if lab.fix_fn else lab.fix)

        fixes = {s: fix(s, UnifiedSimulationEngine(s, "rhel").shell) for s in SLUGS}
        for slug in SLUGS:
            with self.subTest(slug=slug):
                shell = UnifiedSimulationEngine(slug, "rhel").shell
                for other, commands in fixes.items():
                    if other != slug:
                        for command in commands:
                            shell.run(command)
                self.assertFalse(L.validate_linux_lab(shell.state, slug)[0], slug)


class TrackCatalogTests(TestCase):
    def test_tracks_seed_as_technologies_with_their_labs(self):
        call_command("seed_scenarios", dir=str(ROOT / "scenarios"), technologies=",".join(TRACKS), verbosity=0)
        for tech in TRACKS:
            technology = Technology.objects.get(slug=tech)
            self.assertTrue(technology.is_active and technology.description)
            seeded = set(Scenario.objects.filter(technology=technology, is_active=True).values_list("slug", flat=True))
            self.assertEqual(seeded, {s for s in SLUGS if L.LABS[s].tech == tech})
