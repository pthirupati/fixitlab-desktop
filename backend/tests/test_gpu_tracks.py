"""The separate NVIDIA and AMD tracks: every link in them points at something that exists and every command runs."""

import pathlib
import re

import yaml
from django.test import SimpleTestCase

from apps.question_bank.management.commands.seed_learning_journeys import JOURNEYS
from apps.tutorials.lessons.gpu import LESSONS
from apps.vmware_sim import gpu_shell as sh
from tests.test_gpu_vendor_labs import ROOT, fresh

PANEL = ROOT / "frontend/src/components/layout/GpuTrackPanel.jsx"
PROJECTS = ROOT / "backend/apps/question_bank/management/commands/data/projects"
TRACKS = {"gpu": ("nvidia-gpu-operations", "nvidia-gpu-node-architecture", "nv-driver-upgrade"),
          "amd": ("amd-rocm-operations", "amd-rocm-node-architecture", "amd-rocm-upgrade")}


def panel_commands(tech):
    text = PANEL.read_text()
    block = re.search(rf"\n  {tech}: \{{(.*?)\n  \}},\n", text, re.S).group(1)
    groups = re.findall(r"\['[^']+', \[(.*?)\]\]", block)
    return [c for g in groups for c in re.findall(r"'([^']+)'", g)]


class TrackTests(SimpleTestCase):
    def test_each_vendor_has_a_journey_of_its_own_content(self):
        by_slug = {j["slug"]: j for j in JOURNEYS}
        for tech, (journey, lesson, _) in TRACKS.items():
            with self.subTest(tech=tech):
                spec = by_slug[journey]
                self.assertEqual(spec["primary_tech"], tech)
                self.assertIn(lesson, [x.slug for x in LESSONS])
                self.assertIn(lesson, PANEL.read_text())
                self.assertIn(journey, PANEL.read_text())
                for step in spec["steps"]:
                    for ref in step.get("refs", []):
                        doc = yaml.safe_load((pathlib.Path(ROOT) / "scenarios" / tech / ref / "scenario.yaml").read_text())
                        self.assertNotEqual(doc.get("is_active"), False, ref)
                    if step["kind"] == "project":
                        doc = yaml.safe_load((PROJECTS / f"{step['ref']}.yaml").read_text())
                        self.assertEqual(doc["technology_slug"], tech)

    def test_every_listed_command_runs_on_that_vendors_node(self):
        for tech, (_, _, lab) in TRACKS.items():
            commands = panel_commands(tech)
            self.assertGreater(len(commands), 10)
            S = fresh(lab)
            for line in commands:
                with self.subTest(tech=tech, line=line):
                    res = sh.run_line(S, line)
                    for bad in ("command not found", "unsupported", "is not modelled", "unknown option"):
                        self.assertNotIn(bad, res["out"].lower())
