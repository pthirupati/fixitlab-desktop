"""The Java project and web deployment repair labs: every lab fails untouched, passes with its reference repair, and is not
satisfied by deleting files, planting text or taking the usual shortcut."""
from __future__ import annotations

from pathlib import Path

import yaml
from django.test import SimpleTestCase

from apps.vmware_sim import practice_java_labs as pl
from apps.vmware_sim import secops_engine as eng

ROOT = Path(__file__).resolve().parents[2]


def _seed(lab) -> dict:
    return {**lab.evidence, **lab.files}


def _fixed(lab) -> dict:
    files = _seed(lab)
    for path, content in lab.reference().items():
        if content is None:
            del files[path]
        else:
            files[path] = content
    return files


def _passes(lab, files: dict) -> bool:
    return all(pl.evaluate(lab, files, t.ok) for t in lab.tasks) and not pl.damage(lab, files)


class LabTests(SimpleTestCase):
    def test_every_requirement_is_unmet_untouched_and_met_by_the_reference(self):
        for slug, lab in pl.ALL.items():
            with self.subTest(slug=slug):
                self.assertEqual(pl.damage(lab, _seed(lab)), "")
                self.assertEqual([t.text for t in lab.tasks if pl.evaluate(lab, _seed(lab), t.ok)], [])
                self.assertEqual([t.text for t in lab.tasks if not pl.evaluate(lab, _fixed(lab), t.ok)], [])
                self.assertEqual(pl.damage(lab, _fixed(lab)), "")

    def test_a_session_fails_then_passes(self):
        for slug, lab in pl.ALL.items():
            with self.subTest(slug=slug):
                sid = f"pj-{slug}"
                eng.drop_session(sid)
                eng._ensure_session(sid, slug)
                self.assertFalse(eng.validate_secops_lab(sid, slug)[0])
                ref = lab.reference()
                self.assertTrue(eng.apply_action(sid, "save_files", {"files": {p: c for p, c in ref.items() if c is not None}})["ok"])
                for path in (p for p, c in ref.items() if c is None):
                    self.assertTrue(eng.apply_action(sid, "delete_file", {"path": path})["ok"])
                ok, msg = eng.validate_secops_lab(sid, slug)
                self.assertTrue(ok, msg)
                eng.drop_session(sid)

    def test_emptied_or_commented_files_never_pass(self):
        for slug, lab in pl.ALL.items():
            for name, text in (("empty", ""), ("note", "# FIXED-OK\n")):
                with self.subTest(slug=slug, shortcut=name):
                    self.assertFalse(_passes(lab, {**_seed(lab), **{p: text for p in lab.files}}))
                    self.assertFalse(_passes(lab, {}))


# plausible wrong repairs: slug -> (file of the reference solution, text in it, what the shortcut would write instead)
SHORTCUTS = {
    "actuator-health-failing": (0, "          include: readinessState,db", "          include: readinessState"),
    "sim-java-oom": (1, "          limits:\n            memory: 2Gi", "          limits:\n            memory: 8Gi"),
    "sim-java-deadlock": (0, "Account second = from.getId() < to.getId() ? to : from;", "Account second = to;"),
    "java-hibernate-lazy-init-exception": (0, "@Transactional(readOnly = true)", ""),
    "java-jdbc-pool-leak": (0, "try (ResultSet rs = ps.executeQuery()) {\n                rs.next();", "{ ResultSet rs = ps.executeQuery();\n                rs.next();"),
    "java-spring-actuator-exposed": (1, '.hasRole("OPS")', ".permitAll()"),
    "thread-deadlock": (0, "return cache.computeIfAbsent(key, loader::load);",
                        "synchronized (this) { return cache.computeIfAbsent(key, loader::load); }"),
    "java-spring-transaction-rollback": (0, "self.pay(payment);", "this.pay(payment);"),
    "java-truststore-expired-cert": (0, "truststore-2026.p12", "truststore-staging.p12"),
    "sim-java-compile-error": (0, "double report = total(prices);", "double report = 0;"),
    "java-gradle-dependency-conflict": (0, "32.1.3-jre", "20.0"),
    "gradle-build-cache-corrupt": (0, "/root/.gradle/build-cache", "/mnt/nfs/cache2"),
    "sim-html-nginx-root": (0, "alias /var/www/shop/shared/assets/;", "root /var/www/shop/shared/assets/;"),
    "terraform-vmware-vm-clone-from-template": (0, "vsan-prod-01", "nfs-prod-arch"),
    "deploy-html-site-do": (1, "/assets/site.css", "/Assets/site.css"),
}


class ShortcutTests(SimpleTestCase):
    def test_plausible_but_wrong_repairs_do_not_pass(self):
        for slug, (index, old, new) in SHORTCUTS.items():
            with self.subTest(slug=slug):
                lab = pl.ALL[slug]
                changed = [p for p, c in lab.reference().items() if c is not None]
                path = changed[index]
                files = _fixed(lab)
                self.assertIn(old, files[path])
                files[path] = files[path].replace(old, new)
                self.assertFalse(_passes(lab, files))


class ScenarioFileTests(SimpleTestCase):
    def test_scenario_files_match_the_registry(self):
        loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
        files = {}
        for tech in ("java", "html", "terraform"):
            for path in (ROOT / "scenarios" / tech).glob("*/scenario.yaml"):
                data = yaml.load(path.read_text(encoding="utf-8"), Loader=loader)
                files[data["slug"]] = data
        for slug, lab in pl.ALL.items():
            with self.subTest(slug=slug):
                d = files[slug]
                self.assertEqual((d["simulation_type"], d["consoles"], d["technology"]), ("secops", ["secops"], pl.tech_of(slug)))
                self.assertEqual((d["title"], d["objectives"]), (lab.title, [t.text for t in lab.tasks]))
                self.assertNotIn("is_active", d)
                self.assertNotIn("coding_mode", d)
                self.assertEqual(len(d["hints"]), 5)
                for content in (c for c in lab.reference().values() if c is not None):
                    self.assertIn(content.rstrip(), d["hints"][-1]["content"])
