"""Every active vSphere scenario must be a finished lab, with no exceptions except an explicit, shrinking list.

A finished lab is registered in `vmware_labs.LABS` (faults planted in the inventory, derived facts, fail-closed
graders, per-task checks), and its scenario file agrees with the registry: specific objectives, five progressive
hints, guided steps that are exactly the registered tasks, and a description that says how it is graded.
`REMAINING` lists labs still on the older flag-based rules; each family removes its slugs as it lands, and a slug
may not be on both lists.
"""
import glob
import re
from pathlib import Path

import yaml
from django.conf import settings
from django.test import SimpleTestCase

from apps.vmware_sim import vmware_labs as vl

REMAINING = {
    "hosts": set(),
    "vcenter": set(),
    "storage": set(),
    "guest": set(),
}
TEMPLATE_MARKERS = ("ORIENT — what to observe", "APPROACH — the troubleshooting method", "Understand how",
                    "teaches systematic troubleshooting")
# Linux commands in an infrastructure lab's text are leftovers from the old Linux-flavoured template; in a lab whose task
# is to work inside the guest console they are the point.
LINUX_COMMAND_MARKERS = ("df -h", "journalctl", "systemctl")
GUEST_CONSOLE_LABS_PREFIX = "vmware-guest-"


def _scenarios() -> dict[str, tuple[Path, dict]]:
    root = Path(settings.BASE_DIR).parent / "scenarios" / "vmware"
    out = {}
    for f in sorted(glob.glob(str(root / "*" / "scenario.yaml"))):
        d = yaml.safe_load(open(f))
        if d.get("is_active", True) and d.get("simulation_type") == "vmware":
            out[d["slug"]] = (Path(f), d)
    return out


class VmwareScenarioCompletenessTests(SimpleTestCase):
    def test_every_active_scenario_is_registered_or_explicitly_pending(self):
        pending = set().union(*REMAINING.values())
        for slug in _scenarios():
            self.assertTrue(slug in vl.LABS or slug in pending, f"{slug} is neither a finished lab nor on REMAINING")

    def test_a_slug_is_never_both_finished_and_pending(self):
        both = set(vl.LABS) & set().union(*REMAINING.values())
        self.assertFalse(both, f"remove from REMAINING: {sorted(both)}")

    def test_pending_slugs_still_exist_and_are_active(self):
        active = set(_scenarios())
        for fam, slugs in REMAINING.items():
            self.assertFalse(slugs - active, f"{fam}: not active scenarios any more, drop from REMAINING: {sorted(slugs - active)}")

    def test_registered_labs_have_scenarios(self):
        active = _scenarios()
        for slug in vl.LABS:
            self.assertIn(slug, active, f"registered lab {slug} has no active scenario file")

    def test_scenario_files_agree_with_the_registry(self):
        for slug, (path, d) in _scenarios().items():
            if slug not in vl.LABS:
                continue
            with self.subTest(slug=slug):
                tasks = vl.LABS[slug]["tasks"]
                self.assertGreaterEqual(len(tasks), 2, "a lab needs at least two checked tasks")
                self.assertGreaterEqual(len(d["objectives"]), 3)
                self.assertEqual(len(set(d["objectives"])), len(d["objectives"]))
                hints = d["hints"]
                self.assertEqual([h["order"] for h in hints], [1, 2, 3, 4, 5])
                costs = [h["cost"] for h in hints]
                self.assertEqual(costs, sorted(costs))
                self.assertEqual(costs[0], 0)
                self.assertEqual(len({h["content"] for h in hints}), 5)
                steps = d["guided_mode"]["steps"]
                self.assertTrue(d["guided_mode"]["authored"] and d["guided_mode"]["enabled"])
                self.assertEqual([s["task"] for s in steps], [t[0] for t in tasks])
                self.assertTrue(all(s["next_on"] == "task_check" for s in steps))
                for blob in (d["description"], " ".join(d["objectives"]), " ".join(h["content"] for h in hints),
                             " ".join(s["instruction"] for s in steps)):
                    markers = TEMPLATE_MARKERS + (() if slug.startswith(GUEST_CONSOLE_LABS_PREFIX) else LINUX_COMMAND_MARKERS)
                    for marker in markers:
                        self.assertNotIn(marker, blob, f"template text left in {slug}: {marker}")
                self.assertIn("HOW IT IS GRADED", d["description"])
                self.assertIn("LIMITATIONS", d["description"])
                self.assertTrue(d["limitations"])
                self.assertEqual(d["lab_mode"], "simulation")
                check = (path.parent / "check.sh")
                self.assertTrue(check.exists())
                self.assertIn("exit 0", check.read_text())
                self.assertEqual(d["tasks"][0]["validation"]["script"], "check.sh")

    def test_every_registered_task_has_a_hint_and_a_do_text(self):
        for slug, lab in vl.LABS.items():
            for tid, text, do, _pred in lab["tasks"]:
                with self.subTest(slug=slug, task=tid):
                    self.assertTrue(text.strip() and do.strip())
                    self.assertFalse(re.search(r"\b(click here|simply)\b", do, re.I))

    def test_every_lab_declares_a_ticket(self):
        for slug, lab in vl.LABS.items():
            with self.subTest(slug=slug):
                self.assertTrue(lab["ticket"]["title"] and lab["ticket"]["objective"])
                self.assertTrue(lab["constraints"])
