"""The NVIDIA (nv-*) and AMD (amd-*) lifecycle labs: they fail untouched, pass with the documented fix, ship matching
scenario files, use only commands the lab terminal models, and keep the two vendors' tools apart."""

import pathlib

import yaml
from django.test import SimpleTestCase

from apps.vmware_sim import gpu_shell as sh
from apps.vmware_sim import gpu_world as W
from apps.vmware_sim.gpu_labs import HONESTY, LABS
from apps.vmware_sim.gpu_vendor_specs import SPECS

ROOT = pathlib.Path(__file__).resolve().parents[2]


def fresh(slug):
    S = W.base_world(slug)
    LABS.setup_lab(S, slug)
    W.clean_trace(S)
    return S


def folder(slug):
    return ROOT / "scenarios" / ("amd" if slug.startswith("amd-") else "gpu") / slug


class VendorLabTests(SimpleTestCase):
    def test_untouched_fails_and_the_documented_fix_passes(self):
        for slug, spec in SPECS.items():
            with self.subTest(slug=slug):
                S = fresh(slug)
                self.assertFalse(LABS.validate(S, slug)[0])
                self.assertFalse(LABS.task_results(S, slug)[-1]["done"])
                for line in spec["solution"]:
                    out = sh.run_line(S, line)
                    self.assertNotIn("command not found", out["out"], line)
                    self.assertNotIn("unsupported", out["out"].lower(), line)
                ok, why = LABS.validate(S, slug)
                self.assertTrue(ok, f"{slug}: {why}")

    def test_every_lab_is_registered_with_honest_limitations(self):
        LABS._load()
        for slug, spec in SPECS.items():
            with self.subTest(slug=slug):
                self.assertTrue(LABS.has_lab(slug))
                self.assertEqual(LABS.labs[slug]["limitations"][0], HONESTY)
                self.assertEqual([t[0] for t in LABS.labs[slug]["tasks"]], [t[0] for t in spec["tasks"]])

    def test_scenario_files_match_the_specs(self):
        for slug, spec in SPECS.items():
            with self.subTest(slug=slug):
                doc = yaml.safe_load((folder(slug) / "scenario.yaml").read_text())
                self.assertEqual(doc["slug"], slug)
                self.assertEqual(doc["technology"], folder(slug).parent.name)
                self.assertEqual(doc["solution"]["commands_run"], spec["solution"])
                self.assertEqual([s["task"] for s in doc["guided_mode"]["steps"]], [t[0] for t in spec["tasks"]])
                self.assertTrue((folder(slug) / "check.sh").is_file())

    def test_each_vendor_node_has_only_its_own_tools(self):
        amd, nvidia = fresh("amd-ras-uncorrectable-ecc"), fresh("nv-xid-log-triage")
        self.assertNotEqual(sh.run_line(amd, "nvidia-smi")["exit"], 0)
        self.assertNotEqual(sh.run_line(nvidia, "amd-smi")["exit"], 0)
