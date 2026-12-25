"""Cross-family invariants for the graded data-centre labs."""
import pathlib
import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.vmware_sim import datacenter_engine as dc
from apps.vmware_sim import datacenter_labs as dl
from apps.vmware_sim import infra_fault_kit, practice_composites
from tests.labsim import providers

SCEN = pathlib.Path(__file__).resolve().parent.parent.parent / "scenarios" / "datacenter"


class DatacenterLabFrameworkTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_every_registered_lab_has_a_scenario_and_fails_untouched(self):
        dl._load_families()
        self.assertGreaterEqual(len(dl.LABS), 18)
        for slug, lab in dl.LABS.items():
            with self.subTest(slug=slug):
                self.assertTrue(slug.startswith(("dc-", "dc2-")) or slug in practice_composites.table()
                                or slug.startswith(("ai-infra-", "academy-ai-infra-")), slug)
                self.assertTrue(list(SCEN.parent.glob(f"*/{slug}/scenario.yaml")), f"{slug} has no scenario file")
                self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
                self.assertTrue(lab["constraints"], f"{slug} has no collateral-damage constraint")
                self.assertTrue(lab["limitations"], f"{slug} states no limitations")
                sid = str(uuid.uuid4())
                dc.get_state(sid, slug)
                ok, why = dc.validate_datacenter_lab(sid, slug)
                self.assertFalse(ok, f"{slug} passes untouched")
                self.assertTrue(why)
                results = dc.lab_task_results(sid, slug)
                self.assertFalse(results[-1]["done"], f"{slug}: final task is done untouched")
                dc.drop_session(sid)

    def test_replaying_the_twin_journal_does_not_repair_a_graded_lab(self):
        dl._load_families()
        for slug in list(dl.LABS)[:6]:
            with self.subTest(slug=slug):
                sid = str(uuid.uuid4())
                dc.get_state(sid, slug)
                dc.apply_action(sid, "login", {"user": "t"})
                res = dc.apply_action(sid, "replay_twin_journal", {})
                self.assertTrue(res.get("ok"), res)
                self.assertFalse(dc.validate_datacenter_lab(sid, slug)[0], f"{slug} passes after a journal replay")
                self.assertTrue(dc._load(sid)["state"].get("graded"))
                self.assertFalse(dc.apply_action(sid, "clear_failure", {}).get("ok"))
                self.assertFalse(dc.apply_action(sid, "inject_failure", {"preset": "nic"}).get("ok"))
                dc.drop_session(sid)

    def test_former_clones_are_graded_two_ticket_labs(self):
        """The retired academy clones came back as engine-graded labs: fail untouched, pass with the reference solution."""
        clones = sorted(SCEN.glob("academy-datacenter-*/scenario.yaml"))
        self.assertGreaterEqual(len(clones), 148)
        dl._load_families()
        for f in clones:
            text, slug = f.read_text(), f.parent.name
            self.assertNotRegex(text, r"(?m)^(is_active: false|retired_reason:)", slug)
            self.assertRegex(text, r"(?m)^graded_family: practice_composite$", slug)
            self.assertTrue(re.search(r"(?m)^description:", text), f"{slug} lost its description")
            self.assertIn(slug, dl.LABS)
            parts = practice_composites.table()[slug]["parts"]
            self.assertEqual(len(dl.LABS[slug]["tasks"]),
                             sum(len((infra_fault_kit.part(p) if p.startswith("tf-") else dl.LABS[p])["tasks"]) for p in parts), slug)
        self.assertEqual(len({frozenset(practice_composites.table()[f.parent.name]["parts"]) for f in clones}), len(clones),
                         "two labs have the same pair of faults")
        references = {s: apply for s, _console, _source, apply in providers._engine_recipes()
                      if s in {p for f in clones for p in practice_composites.table()[f.parent.name]["parts"]}}
        for f in clones[::25]:
            slug = f.parent.name
            with self.subTest(slug=slug):
                sid = str(uuid.uuid4())
                dc.get_state(sid, slug)
                self.assertFalse(any(t["done"] for t in dc.lab_task_results(sid, slug)), f"{slug}: a task is done untouched")
                dc.apply_action(sid, "login", {"user": "t"})
                for part in practice_composites.table()[slug]["parts"]:
                    references[part](sid)
                ok, why = dc.validate_datacenter_lab(sid, slug)
                self.assertTrue(ok, f"{slug}: {why}")
                dc.drop_session(sid)

