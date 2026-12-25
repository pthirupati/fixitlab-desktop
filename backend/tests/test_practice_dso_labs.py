"""The three-module workbench repair labs: every module is broken as seeded, repaired by its reference, and not by a shortcut;
every lab is a distinct combination, fails untouched and passes only with all three repairs."""
from __future__ import annotations

from pathlib import Path

import yaml
from django.test import SimpleTestCase

from apps.vmware_sim import practice_dso_kit as kit
from apps.vmware_sim import practice_dso_labs as pl
from apps.vmware_sim import secops_engine as eng


ROOT = Path(__file__).resolve().parents[2]


def _session(slug: str) -> str:
    sid = f"p-{slug}"
    eng.drop_session(sid)
    eng._ensure_session(sid, slug)
    return sid


class ModuleTests(SimpleTestCase):
    def test_pools_are_large_and_paths_never_collide(self):
        for tech, pool in pl.POOLS.items():
            self.assertGreaterEqual(len(pool), 18, tech)
            self.assertEqual(len({m.path for m in pool}), len(pool), tech)
            self.assertEqual(len({m.key for m in pool}), len(pool), tech)

    def test_each_module_is_broken_then_repaired_and_keep_holds_on_both(self):
        for tech, pool in pl.POOLS.items():
            for m in pool:
                with self.subTest(tech=tech, module=m.key):
                    self.assertIsNone(kit.problem(m, {m.path: m.bad}, keep_only=True))
                    self.assertTrue(kit.problem(m, {m.path: m.bad}))
                    self.assertIsNone(kit.problem(m, {m.path: m.good}))

    def test_deleting_or_emptying_the_file_never_passes(self):
        for tech, pool in pl.POOLS.items():
            for m in pool:
                for name, files in (("deleted", {}), ("emptied", {m.path: ""}), ("comment only", {m.path: "# fixed\n"})):
                    with self.subTest(tech=tech, module=m.key, shortcut=name):
                        self.assertTrue(kit.problem(m, files))


class LabTests(SimpleTestCase):
    def test_every_lab_is_a_distinct_combination(self):
        self.assertEqual(len({(t, k) for t, k in pl.MAP.values()}), len(pl.MAP))

    def test_every_lab_fails_untouched_and_passes_only_with_all_repairs(self):
        for slug in pl.SLUGS:
            with self.subTest(slug=slug):
                sid = _session(slug)
                self.assertFalse(any(r["done"] for r in eng.lab_task_results(sid, slug)))
                ref = pl.reference_files(slug)
                partial = dict(list(ref.items())[:2])
                self.assertTrue(eng.apply_action(sid, "save_files", {"files": partial})["ok"])
                self.assertFalse(eng.validate_secops_lab(sid, slug)[0])
                self.assertTrue(eng.apply_action(sid, "save_files", {"files": ref})["ok"])
                ok, msg = eng.validate_secops_lab(sid, slug)
                self.assertTrue(ok, msg)
                eng.drop_session(sid)

class ScenarioFileTests(SimpleTestCase):
    def test_scenario_files_match_the_registry(self):
        from apps.vmware_sim import secops_labs as sl
        sl.LABS._load()
        loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
        files = {}
        for tech in pl.POOLS:
            for path in (ROOT / "scenarios" / tech).glob("*/scenario.yaml"):
                data = yaml.load(path.read_text(encoding="utf-8"), Loader=loader)
                files[data["slug"]] = data
        for slug, (tech, _keys) in pl.MAP.items():
            with self.subTest(slug=slug):
                d = files[slug]
                lab = sl.LABS.labs[slug]
                self.assertEqual((d["simulation_type"], d["consoles"], d["technology"]), ("secops", ["secops"], tech))
                self.assertEqual((d["title"], d["limitations"]), (lab["title"], lab["limitations"]))
                self.assertEqual(d["objectives"], [t[1] for t in lab["tasks"]])
                self.assertNotIn("is_active", d)
                for key in ("cross_technology", "requires_companion_hosts", "awx_link"):  # these open other consoles
                    self.assertFalse(d.get(key), key)
                self.assertEqual(len(d["hints"]), 5)


# plausible wrong repairs: (technology, module) -> the good file with one thing replaced
SHORTCUTS = {
    ("devops", "needs"): ("needs: [unit]", "needs: [unit]\n    if: always()"),
    ("devops", "secret"): ("${{ secrets.REGISTRY_PASSWORD }}", "Sup3rS3cret!"),
    ("devops", "concurrency"): ("group: production", "group: deploy-${{ github.run_id }}"),
    ("devops", "drift"): ("terraform apply -input=false tfplan", "terraform apply -auto-approve"),
    ("gitops", "ignore"): ("selfHeal: true", "selfHeal: false"),
    ("gitops", "window"): ("kind: deny", "kind: allow"),
    ("ansible", "changed"): ("changed_when: false", "changed_when: false\n      ignore_errors: true"),
    ("ansible", "secretlog"): ("no_log: true", "no_log: false"),
    ("devsecops-supplychain", "scanner"): ('["^test/fixtures/"]', "[]"),
    ("devsecops-supplychain", "trivy"): ("id: CVE-2023-4911", "id: 'CVE-*'"),
    ("security", "sshd"): ("PubkeyAuthentication yes", "PubkeyAuthentication no"),
    ("security", "iptables"): ("-s 10.0.0.0/24 --dport 22", "--dport 22"),
    ("security", "docker"): ("cap_drop: [ALL]", "privileged: true\n    cap_drop: [ALL]"),
    ("soc", "bruteforce"): ("threshold: 10", "threshold: 1"),
    ("soc", "log4shell"): ("  - uri|contains: '${jndi:'\n", ""),
    ("soc", "blocklist"): ("198.51.100.77/32", "198.51.100.0/24"),
}


class ShortcutTests(SimpleTestCase):
    def test_plausible_but_wrong_repairs_do_not_pass(self):
        for (tech, key), (old, new) in SHORTCUTS.items():
            with self.subTest(tech=tech, module=key):
                m = pl.MODS[tech][key]
                self.assertIn(old, m.good)
                self.assertTrue(kit.problem(m, {m.path: m.good.replace(old, new)}))
