"""Catalogue state of the Linux family after the rebuild: graded labs are authored from the registry, and every active
scenario of rhel-linux / linux / shell-script passes the static audit (no marker, mismatched or vacuous grader)."""
import pathlib
import re
import sys

import yaml
from django.test import SimpleTestCase

from apps.labs.provisioner.simulation import linux_labs as L

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCEN = ROOT / "scenarios"
sys.path.insert(0, str(ROOT / "scripts"))
BANNED = re.compile(r"\b(simulation|simulator|simulated|demo|mock|fake)\b", re.I)


def _load(tech):
    for d in sorted((SCEN / tech).iterdir()):
        y = d / "scenario.yaml"
        if y.is_file():
            yield d, yaml.safe_load(y.read_text(encoding="utf-8")) or {}


class AuthoredLabFilesTests(SimpleTestCase):
    def test_every_graded_lab_has_a_scenario_authored_from_its_registry_entry(self):
        for slug, lab in L.LABS.items():
            with self.subTest(slug=slug):
                d = yaml.safe_load((SCEN / lab.tech / slug / "scenario.yaml").read_text(encoding="utf-8"))
                self.assertNotEqual(d.get("is_active"), False)
                self.assertEqual(d["slug"], slug)
                self.assertEqual(d["technology"], lab.tech)
                self.assertEqual(d["simulation_type"], "rhel")
                self.assertEqual([s["task"] for s in d["guided_mode"]["steps"]], [t.id for t in lab.tasks])
                self.assertTrue(all(s["next_on"] == "task_check" for s in d["guided_mode"]["steps"]))
                self.assertEqual(len(d["hints"]), 5)
                self.assertIn("LIMITATIONS:", d["description"])
                self.assertIn("HOW IT IS GRADED:", d["description"])
                text = yaml.safe_dump({k: d[k] for k in ("title", "description", "objectives", "hints", "summary")})
                self.assertIsNone(BANNED.search(text), f"{slug}: banned learner word")
                self.assertTrue((SCEN / lab.tech / slug / "check.sh").read_text().startswith("#!"))

    def test_check_scripts_are_unique_per_lab(self):
        seen = {}
        for slug, lab in L.LABS.items():
            body = (SCEN / lab.tech / slug / "check.sh").read_text()
            self.assertNotIn(body, seen, f"{slug} has the same check.sh as {seen.get(body)}")
            seen[body] = slug


class RetirementTests(SimpleTestCase):
    def test_retired_scenarios_carry_a_reason_and_keep_their_content(self):
        retired = 0
        for tech in ("rhel-linux", "linux", "shell-script"):
            for d, data in _load(tech):
                if data.get("is_active") is False:
                    retired += 1
                    self.assertTrue(data.get("retired_reason"), d.name)
                    self.assertTrue(data.get("objectives") and data.get("title"), f"{d.name}: content must be kept")
        self.assertEqual(retired, 0)  # every former practice lab is now graded

    def test_no_active_scenario_has_a_marker_mismatched_or_vacuous_grader(self):
        import linux_lab_audit as audit
        bad = []
        for tech in audit.TECHS:
            reg = set(L.LABS)
            for slug, data, check in audit.load(tech):
                if slug in reg:
                    continue
                flags = audit.static_flags(tech, slug, data, check)
                if flags["marker"] or flags["mismatch"] or flags["vacuous"]:
                    bad.append((tech, slug, [k for k in ("marker", "mismatch", "vacuous") if flags[k]]))
        self.assertEqual(bad, [], "active scenarios whose grader the audit rejects must be retired (scripts/linux_lab_retire.py)")

    def test_all_shell_script_academy_javascript_clones_are_retired(self):
        active = [d.name for d, data in _load("shell-script") if data.get("is_active") is not False]
        self.assertEqual(sorted(active), sorted(s for s, lab in L.LABS.items() if lab.tech == "shell-script"))

    def test_audit_script_reports_the_registry_labs_separately(self):
        import linux_lab_audit as audit
        rows = audit.audit(["shell-script"], run_sim=False)
        self.assertEqual({r["verdict"] for r in rows}, {"registry"})
        self.assertEqual(sorted(r["slug"] for r in rows), sorted(s for s, lab in L.LABS.items() if lab.tech == "shell-script"))
        self.assertEqual(len(rows), 180)
