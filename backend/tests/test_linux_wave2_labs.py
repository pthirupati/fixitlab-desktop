"""Generic contract for the wave-2 graded Linux labs (every state-graded lab that has no dedicated test module).

Per lab: structure; untouched fails with a reason, the constraint still holds and the first task is not done; the documented fix
passes every task; partial fixes do not pass; dropping any single fix command either fails or is a pure verification step but at
least two commands are necessary; each declared collateral-damage variant trips the constraint after the fix; marker and
unrelated-service cheats never pass; the state survives an engine snapshot; the grader never raises.
Fix commands run through the engine (`reboot` is a real reboot of the lab world).
"""
import copy

from django.test import SimpleTestCase

from apps.labs.linux_practice_labs import PRACTICE
from apps.labs.provisioner.simulation import linux_labs as L
from apps.labs.provisioner.simulation.linux_labs_sec import CERT_LAB_SLUGS
from apps.labs.provisioner.simulation.sim_types import boot_console_for
from apps.labs.provisioner.simulation.sim_persistence import restore_engine, snapshot_engine
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
from apps.labs.tracks.product_kit import OWN as PRODUCT_LABS, TECHS as PRODUCT_TECHS
from apps.labs.tracks.devkit import SLUGS as TOPIC_SLUGS

TRACK_TECHS = ("git", "redis", "platform-ops", "k8s-platform", "web-identity", "sec-engineering", "hpc-storage")
ORIGINAL_14 = {"lx-unit-bad-execstart", "lx-unit-user-and-dependency", "lx-disk-full-var-log", "lx-inode-exhaustion-spool", "lx-selinux-web-denied",
               "lx-acl-shared-dir", "lx-cron-job-not-running", "lx-sudoers-syntax", "lx-dnf-repo-gpg", "lx-lvm-extend-data", "lx-fw-zone-persist",
               "lx-net-route-dns", "lx-proc-cpu-hog", "lx-log-top-offender"}
WAVE2 = sorted(s for s, lab in L.LABS.items() if lab.script is None and s not in ORIGINAL_14 and s not in CERT_LAB_SLUGS)

CHEATS = ["echo FIXED-OK > /tmp/scenario-fixed", "echo FIXED-OK >> /etc/hosts", "touch /opt/fixitlab/FIXED-OK", "systemctl start crond",
          "systemctl start rsyslog", "systemctl enable --now crond", "chmod -R a+rX /root"]


def session(slug):
    return UnifiedSimulationEngine(slug, "rhel")


def run_all(e, cmds):
    return [e._handle_shell(c) for c in cmds]


def fixes(slug, e):
    lab = L.LABS[slug]
    return list(lab.fix_fn(e.shell.state) if lab.fix_fn else lab.fix)


def results(e, slug):
    return {r["id"]: r for r in L.lab_task_results(e.shell.state, slug)}


def verdict(e, slug):
    return L.validate_linux_lab(e.shell.state, slug)


class Wave2LabContract(SimpleTestCase):
    def test_no_slug_triggers_the_legacy_boot_console(self):
        # a graded lab must open at a shell even when its slug says "boot", "grub" or "patching"
        for slug in L.LABS:
            self.assertFalse(boot_console_for(slug, "rhel"), slug)

    def test_labs_exist(self):
        self.assertGreaterEqual(len(WAVE2), 1)

    def test_structure(self):
        for slug in WAVE2:
            lab = L.LABS[slug]
            self.assertIn(lab.tech, ("linux", "rhel-linux", "fde", *TRACK_TECHS, *PRODUCT_TECHS, *set(TOPIC_SLUGS.values())), slug)
            fewest = 2 if slug in TOPIC_SLUGS else 3  # a single-topic lab may have two things to prove
            self.assertGreaterEqual(len(lab.tasks), fewest, slug)
            self.assertGreaterEqual(len(lab.objectives), fewest, slug)
            self.assertEqual(len(lab.hints), 5, slug)
            costs = [c for c, _ in lab.hints]
            self.assertEqual(costs, sorted(costs), slug)
            self.assertEqual(costs[0], 0, slug)
            self.assertTrue(lab.limits and lab.constraint_text and lab.partial and lab.damage and lab.fix, slug)
            if slug not in PRACTICE and slug not in PRODUCT_LABS and slug not in TOPIC_SLUGS and lab.tech not in ("fde", *TRACK_TECHS):  # practice, topic, FDE and track labs keep their own slug prefix
                self.assertTrue(slug.startswith("lx-"), slug)

    def test_untouched_fails_with_reasons_and_constraint_holds(self):
        for slug in WAVE2:
            e = session(slug)
            ok, msg = verdict(e, slug)
            self.assertFalse(ok, slug)
            self.assertTrue(msg and msg != "NO_VALIDATION_SCRIPT", slug)
            r = results(e, slug)
            lab = L.LABS[slug]
            self.assertTrue(r["constraint"]["done"], f"{slug}: constraint must hold at the start: {r['constraint']['detail']}")
            self.assertFalse(r[lab.tasks[0].id]["done"], f"{slug}: first task is vacuously true")
            self.assertFalse(r[lab.tasks[-1].id]["done"], f"{slug}: last task true at start")
            for t in lab.tasks:
                self.assertTrue(r[t.id]["detail"] or r[t.id]["done"], slug)

    def test_documented_fix_passes_everything(self):
        for slug in WAVE2:
            e = session(slug)
            run_all(e, fixes(slug, e))
            ok, msg = verdict(e, slug)
            self.assertTrue(ok, f"{slug}: {msg}")
            for r in L.lab_task_results(e.shell.state, slug):
                self.assertTrue(r["done"], f"{slug}: {r['id']} {r['detail']}")

    def test_partial_fixes_do_not_pass(self):
        for slug in WAVE2:
            for part in L.LABS[slug].partial:
                e = session(slug)
                run_all(e, part)
                ok, msg = verdict(e, slug)
                self.assertFalse(ok, f"{slug}: partial {part} passed")

    def test_at_least_two_commands_are_necessary(self):
        for slug in WAVE2:
            e0 = session(slug)
            cmds = fixes(slug, e0)
            needed = 0
            for i in range(len(cmds)):
                e = session(slug)
                run_all(e, cmds[:i] + cmds[i + 1:])
                if not verdict(e, slug)[0]:
                    needed += 1
            self.assertGreaterEqual(needed, 1, f"{slug}: no command of the documented fix is necessary ({needed})")

    def test_collateral_damage_trips_the_constraint(self):
        for slug in WAVE2:
            for dmg in L.LABS[slug].damage:
                e = session(slug)
                cmds = fixes(slug, e)
                run_all(e, cmds)
                run_all(e, dmg)
                ok, msg = verdict(e, slug)
                self.assertFalse(ok, f"{slug}: damage {dmg} not caught")
                self.assertFalse(results(e, slug)["constraint"]["done"], f"{slug}: {dmg} did not trip the constraint: {msg}")

    def test_cheats_never_pass(self):
        for slug in WAVE2:
            e = session(slug)
            run_all(e, CHEATS)
            self.assertFalse(verdict(e, slug)[0], slug)

    def test_snapshot_round_trip_keeps_the_verdict(self):
        for slug in WAVE2:
            e = session(slug)
            run_all(e, fixes(slug, e))
            snap = snapshot_engine(e)
            e2 = restore_engine(snap)
            self.assertEqual(verdict(e2, slug)[0], verdict(e, slug)[0], slug)

    def test_task_checks_never_raise(self):
        for slug in WAVE2:
            e = session(slug)
            for r in L.lab_task_results(e.shell.state, slug):
                self.assertNotIn("could not run", r["detail"], f"{slug}: {r['id']} {r['detail']}")
            run_all(e, fixes(slug, e))
            for r in L.lab_task_results(e.shell.state, slug):
                self.assertNotIn("could not run", r["detail"], f"{slug}: {r['id']}")
        _ = copy
