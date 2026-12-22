"""Commvault per-task checklist: tasks are real assertions, the last one is the grader, and every lab is covered."""

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.vmware_sim import commvault_engine as eng
from apps.vmware_sim import commvault_labs, commvault_vmware_labs
from apps.vmware_sim import commvault_tasks as tasks
from tests.test_commvault_labs import FIXES, _Lab
from tests.test_commvault_vmware_fabric import VMWARE_FIXES


class CommvaultTaskTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_every_lab_has_tasks_and_the_last_task_is_the_grader(self):
        for slug in {**commvault_labs.LABS, **commvault_vmware_labs.LABS}:
            self.assertTrue(tasks.has_tasks(slug), slug)
            self.assertGreaterEqual(len(tasks.TASKS[slug]), 2, slug)
            for tid, text, do, pred in tasks.TASKS[slug]:
                self.assertTrue(text and do, f"{slug}/{tid} needs a title and a hint")

    def test_grader_passes_exactly_when_every_task_is_done(self):
        for slug, fix in {**FIXES, **VMWARE_FIXES}.items():
            with self.subTest(slug=slug):
                lab = _Lab(slug)
                self.addCleanup(lab.close)
                res = eng.lab_task_results(lab.sid, slug)
                self.assertFalse(any(t["done"] for t in res[-1:]), f"{slug}: final task done untouched")
                self.assertFalse(lab.done())
                fix(lab)
                lab.settle()
                self.assertTrue(lab.done(), slug)
                res = eng.lab_task_results(lab.sid, slug)
                self.assertTrue(all(t["done"] for t in res), [t for t in res if not t["done"]])

    def test_legacy_missing_client_lab_has_tasks(self):
        out = eng.get_state("cvt-3", "cv-vm-backup-missing-client")
        self.assertEqual(out["state"]["lab"]["total"], 2)

    def test_untouched_lab_has_no_task_done_but_the_milestones_move_independently(self):
        sid = "cvt-1"
        eng.get_state(sid, "cv-backup-policy-disabled")
        eng.apply_action(sid, "login", {})
        res = eng.lab_task_results(sid, "cv-backup-policy-disabled")
        self.assertEqual([t["done"] for t in res], [False, False])
        eng.apply_action(sid, "enable_policy", {"policy": "Silver-Retention-7d"})
        res = eng.lab_task_results(sid, "cv-backup-policy-disabled")
        self.assertEqual([t["done"] for t in res], [True, False])
        self.assertIn("no completed backup", res[1]["detail"])
        ok, _ = eng.validate_commvault_lab(sid, "cv-backup-policy-disabled")
        self.assertFalse(ok)

    def test_state_carries_the_lab_block_and_unknown_task_is_refused(self):
        sid = "cvt-2"
        out = eng.get_state(sid, "cv-backup-client-offline")
        lab = out["state"]["lab"]
        self.assertEqual((lab["done"], lab["total"]), (0, 2))
        self.assertFalse(eng.validate_commvault_task(sid, "cv-backup-client-offline", "nope")[0])
        self.assertFalse(eng.validate_commvault_task(sid, "cv-backup-client-offline", "online")[0])
