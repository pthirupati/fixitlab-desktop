"""QEMU/KVM `virt-*` labs: untouched fails, the documented fix passes, partial fixes and collateral damage fail."""
import json

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation import kvm_labs
from apps.labs.provisioner.simulation import linux_labs as L
from apps.labs.provisioner.simulation.sim_persistence import restore_engine, snapshot_engine
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine

SLUGS = sorted(s for s in L.LABS if s.startswith("lx-virt-"))


def session(slug, cmds=()):
    engine = UnifiedSimulationEngine(slug, "rhel")
    for cmd in cmds:
        engine.shell.run(cmd)
    return engine, engine.shell


class KvmLabTests(SimpleTestCase):
    def test_there_are_at_least_fifteen_complete_labs(self):
        self.assertGreaterEqual(len(SLUGS), 15)
        for slug in SLUGS:
            lab = L.LABS[slug]
            self.assertEqual(len(lab.hints), 5, slug)
            self.assertTrue(lab.objectives and lab.solution and lab.partial and lab.damage, slug)
            self.assertIn(slug, kvm_labs.VERIFY)

    def test_untouched_no_task_is_done_and_the_constraint_holds(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                _e, sh = session(slug)
                res = L.lab_task_results(sh.state, slug)
                self.assertEqual([r["id"] for r in res if r["done"]], ["constraint"])

    def test_documented_fix_exits_zero_passes_and_survives_a_restore(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                engine, sh = session(slug)
                for cmd in L.LABS[slug].fix:
                    out = sh.run(cmd)
                    self.assertEqual(sh.state.last_exit_code, 0, f"{cmd} -> {out}")
                self.assertEqual(L.validate_linux_lab(sh.state, slug), (True, "Lab validation passed"))
                restored = restore_engine(json.loads(json.dumps(snapshot_engine(engine))))
                self.assertTrue(L.validate_linux_lab(restored.shell.state, slug)[0])

    def test_partial_fixes_do_not_pass(self):
        for slug in SLUGS:
            for cmds in L.LABS[slug].partial:
                with self.subTest(slug=slug, cmds=cmds):
                    _e, sh = session(slug, cmds)
                    self.assertFalse(L.validate_linux_lab(sh.state, slug)[0])

    def test_collateral_damage_fails_the_constraint(self):
        for slug in SLUGS:
            for cmds in L.LABS[slug].damage:
                with self.subTest(slug=slug, cmds=cmds):
                    _e, sh = session(slug, L.LABS[slug].fix + cmds)
                    self.assertFalse(L.lab_task_results(sh.state, slug)[-1]["done"])

    def test_commands_stay_silent_outside_kvm_labs(self):
        _e, sh = session("lx-unit-bad-execstart")
        self.assertIn("unknown command", sh.run("virsh start web01"))
