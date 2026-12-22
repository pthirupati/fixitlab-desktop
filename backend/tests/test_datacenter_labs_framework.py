"""Cross-family invariants for the graded data-centre labs."""
import pathlib
import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.vmware_sim import datacenter_engine as dc
from apps.vmware_sim import datacenter_labs as dl

SCEN = pathlib.Path(__file__).resolve().parent.parent.parent / "scenarios" / "datacenter"


class DatacenterLabFrameworkTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_every_registered_lab_has_a_scenario_and_fails_untouched(self):
        dl._load_families()
        self.assertGreaterEqual(len(dl.LABS), 18)
        for slug, lab in dl.LABS.items():
            with self.subTest(slug=slug):
                self.assertTrue(slug.startswith(("dc-", "dc2-")), slug)
                self.assertTrue((SCEN / slug / "scenario.yaml").exists(), f"{slug} has no scenario file")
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

    def test_retired_clones_are_inactive_and_keep_their_content(self):
        clones = sorted(SCEN.glob("academy-datacenter-*/scenario.yaml"))
        self.assertGreaterEqual(len(clones), 148)
        for f in clones:
            text = f.read_text()
            self.assertRegex(text, r"(?m)^is_active: false$", f.parent.name)
            self.assertIn("retired_reason:", text)
            self.assertTrue(re.search(r"(?m)^description:", text), f"{f.parent.name} lost its description")
