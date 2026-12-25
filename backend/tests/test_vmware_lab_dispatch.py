"""Rebuilt vSphere labs through the production dispatcher: Check, per-task results and the seed command."""
from unittest.mock import MagicMock

from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.vmware_sim import engine as vmw
from apps.vmware_sim import vmware_labs as vl
from apps.vmware_sim.practice_vmware_map import MAP as COMPOSED
from tests import AuthMixin, ScenarioMixin
import importlib
import pkgutil

import tests as _tests_pkg
from tests.test_vmware_labs import FIXES as _CORE_FIXES, _Lab


def _all_fixes() -> dict:
    """Core fixes plus every family's `FIXES` from tests/test_vmware_labs_<family>.py."""
    merged = dict(_CORE_FIXES)
    for mod in pkgutil.iter_modules(_tests_pkg.__path__):
        if mod.name.startswith("test_vmware_labs_"):
            merged.update(getattr(importlib.import_module(f"tests.{mod.name}"), "FIXES", {}))
    return merged


FIXES = _all_fixes()

# (lab, other): the other lab's fix legitimately includes this lab's whole fix, so it passes it too.
# vmware-enable-ha-drs also asks for fully automated DRS, which is exactly drs-disabled's fix.
LEGIT_OVERLAP = {("drs-disabled", "vmware-enable-ha-drs")}

STUB_CHECK = "#!/usr/bin/env bash\nexit 0\n"


class AllFamiliesTests(TestCase):
    """Engine-level checks over every registered lab, whichever family module registered it."""

    def test_every_registered_lab_has_a_fix_in_the_tests(self):
        self.assertEqual(set(vl.LABS), set(FIXES), "every lab needs a FIXES entry in its family's test module")

    def test_every_lab_fails_untouched_passes_after_its_fix_and_no_other_fix_passes_it(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug, step="own fix"):
                lab = _Lab(slug)
                self.assertFalse(lab.verdict()[0], f"{slug} auto-passed")
                fix(lab)
                ok, msg = lab.verdict()
                self.assertTrue(ok, f"{slug}: {msg}")
        for slug in FIXES:
            for other, fix in FIXES.items():
                if other == slug or (slug in COMPOSED and other in COMPOSED):
                    continue  # composed against composed: distinct fault sets, and leaving any one out is tested with them
                with self.subTest(slug=slug, other=other):
                    lab = _Lab(slug)
                    try:
                        fix(lab)
                    except (StopIteration, KeyError, IndexError, AttributeError, TypeError, AssertionError):
                        continue  # the other lab's objects do not exist here (or its own checks refuse), which is the point
                    if (slug, other) in LEGIT_OVERLAP:
                        continue
                    self.assertFalse(lab.verdict()[0], f"{other}'s fix passed {slug}")


    def test_every_action_a_fix_uses_has_a_caller_in_the_frontend(self):
        """A lab whose fix needs an operation no screen can send is unsolvable in the browser (the old one-click panel
        was removed, which orphaned several labs). Record the actions each fix sends and look for them in the UI."""
        import re
        from pathlib import Path

        from django.conf import settings

        src_root = Path(settings.BASE_DIR).parent / "frontend" / "src"
        ui = "\n".join(p.read_text(errors="ignore") for p in src_root.rglob("*")
                        if p.suffix in (".js", ".jsx") and ".test." not in p.name
                        and any(k in str(p).lower() for k in ("vmware", "vsphere", "vcenter", "sim/shared")))
        sent: dict[str, set] = {}
        original = vmw.apply_action
        current = {}

        def spy(session_id, action, payload=None):
            sent.setdefault(current["slug"], set()).add(action)
            return original(session_id, action, payload)

        vmw.apply_action = spy
        try:
            for slug, fix in FIXES.items():
                current["slug"] = slug
                try:
                    fix(_Lab(slug))
                except Exception:  # noqa: BLE001 - failures are asserted elsewhere
                    pass
        finally:
            vmw.apply_action = original
        self.assertEqual(set(sent), set(FIXES), "every fix must send at least one action")
        orphans = {}
        for slug, actions in sent.items():
            missing = sorted(a for a in actions if not re.search(r"""['"`]%s['"`]""" % re.escape(a), ui))
            if missing:
                orphans[slug] = missing
        self.assertEqual(orphans, {}, "fix actions with no frontend caller (the lab cannot be solved in the browser)")


class VmwareLabDispatchTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        self.user = self.create_user()

    def _provision(self, slug):
        tech = self.create_tech(name=f"VMware {slug}")
        scenario = self.create_scenario(tech=tech, slug=slug, simulation_type="vmware", lab_mode="simulation",
                                        validation_script=STUB_CHECK)
        lab = LabSession.objects.create(user=self.user, scenario=scenario, status="RUNNING")
        session = MagicMock()
        session.id = lab.id
        session.scenario = scenario
        prov = SimulationProvisioner()
        resource_id, _ = prov.provision(session)
        LabSession.objects.filter(pk=lab.pk).update(container_id=resource_id)
        return prov, resource_id, lab

    def test_each_lab_checks_fail_then_pass_through_the_dispatcher_with_live_tasks(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                prov, rid, lab = self._provision(slug)
                try:
                    passed, msg = prov.run_validation(rid, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed with no work: {msg}")
                    tasks = prov.task_results(rid, slug)
                    self.assertTrue(tasks and not all(t["done"] for t in tasks))
                    first = tasks[0]
                    ok, why = prov.validate_task(rid, slug, first["id"])
                    self.assertFalse(ok)
                    self.assertTrue(why)
                    adapter = _Lab.__new__(_Lab)
                    adapter.slug, adapter.sid = slug, str(lab.id)
                    vmw._ensure_session(adapter.sid, slug)
                    fix(adapter)
                    passed, msg = prov.run_validation(rid, STUB_CHECK, slug)
                    self.assertTrue(passed, f"{slug} did not pass after its fix: {msg}")
                    self.assertTrue(all(t["done"] for t in prov.task_results(rid, slug)))
                    self.assertTrue(prov.validate_task(rid, slug, first["id"])[0])
                finally:
                    prov.terminate(rid)
                    vmw.drop_session(str(lab.id)) if hasattr(vmw, "drop_session") else None

    def test_every_active_vsphere_slug_reaches_the_vcenter_grader_and_fails_untouched(self):
        """Slugs without the word "vmware" (vm-*, esxi-*, vcenter-*, ...) used to answer 'Validation not configured'."""
        from pathlib import Path

        import yaml
        from django.conf import settings

        root = Path(settings.BASE_DIR).parent / "scenarios" / "vmware"
        slugs = []
        for f in sorted(root.glob("*/scenario.yaml")):
            d = yaml.safe_load(f.read_text())
            if d.get("is_active", True) and d.get("simulation_type") == "vmware":
                slugs.append(d["slug"])
        self.assertGreaterEqual(len(slugs), 39)
        for slug in slugs:
            with self.subTest(slug=slug):
                prov, rid, lab = self._provision(slug)
                try:
                    passed, msg = prov.run_validation(rid, STUB_CHECK, slug)
                    self.assertFalse(passed, f"{slug} auto-passed: {msg}")
                    self.assertNotIn("not configured", msg)
                    self.assertNotIn("not found", msg.lower().replace("vm web", ""))
                finally:
                    prov.terminate(rid)

    def test_unknown_task_id_is_reported(self):
        slug = "vm-tools-outdated"
        prov, rid, lab = self._provision(slug)
        try:
            ok, msg = prov.validate_task(rid, slug, "nope")
            self.assertFalse(ok)
            self.assertIn("Unknown task", msg)
        finally:
            prov.terminate(rid)


class VmwareSeedTests(TestCase):
    def test_seed_publishes_rebuilt_labs_and_retires_clones(self):
        from pathlib import Path

        from django.conf import settings
        from django.core.management import call_command

        from apps.question_bank.models import Scenario

        root = Path(settings.BASE_DIR).parent / "scenarios"
        call_command("seed_scenarios", dir=str(root), technologies="vmware", verbosity=0)
        active = set(Scenario.objects.filter(technology__slug="vmware", is_active=True).values_list("slug", flat=True))
        self.assertTrue(set(vl.LABS) <= active)
        self.assertFalse([s for s in active if s.startswith("academy-vmware-") and s not in COMPOSED])
        self.assertEqual(len(COMPOSED), 112)
        self.assertTrue(set(COMPOSED) <= active)
        self.assertFalse(Scenario.objects.filter(technology__slug="vmware", is_active=False).exists())
        for slug in vl.LABS:
            sc = Scenario.objects.get(slug=slug)
            self.assertGreaterEqual(len(sc.objectives or []), 3)
            hints = list(sc.hints.all()) if hasattr(sc.hints, "all") else list(sc.hints or [])
            self.assertEqual(len(hints), 5)
