"""Shared checks for a module of graded Kubernetes labs. Not collected by itself: mix into a SimpleTestCase that sets
``SLUGS`` and ``FIX``. A step is a terminal line, or ("write", path, text): what the learner saves in the editor."""
import pathlib
import uuid

import yaml
from django.core.cache import cache

from apps.vmware_sim import k8s_engine as ke
from apps.vmware_sim import k8s_labs as kl

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "k8s-lab-case"}}
ROOT = pathlib.Path(__file__).resolve().parents[2]
REG = "registry.local:5000"


def ship(image, folder, deployment, tag="v2"):
    return [f"docker build -t {REG}/{image}:{tag} {folder} && docker push {REG}/{image}:{tag}",
            f"kubectl set image deployment/{deployment} {deployment}={REG}/{image}:{tag}"]


class LabChecks:
    SLUGS: list = []
    FIX: dict = {}

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        ke.get_state(sid, slug)
        return sid

    def run_cmds(self, sid, steps):
        for step in steps:
            if isinstance(step, tuple):
                res = ke.apply_action(sid, "save_manifest", {"name": step[1], "text": step[2]})
                self.assertTrue(res["ok"], res)
            else:
                res = ke.run_command(sid, step)
                self.assertEqual(res["exit_code"], 0, f"{step!r} failed: {res['output']}")

    def output(self, sid, line):
        return ke.run_command(sid, line)["output"]

    def failed_tasks(self, sid, slug):
        return [t for t in ke.lab_task_results(sid, slug) if not t["done"]]

    def assert_fails(self, sid, slug):
        passed, message = ke.validate_k8s_lab(sid, slug)
        self.assertFalse(passed, message)

    def test_each_lab_fails_untouched_and_passes_after_its_solution(self):
        for slug in self.SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                self.assert_fails(sid, slug)
                self.run_cmds(sid, self.FIX[slug])
                passed, message = ke.validate_k8s_lab(sid, slug)
                self.assertTrue(passed, f"{message}: {self.failed_tasks(sid, slug)}")

    def test_every_lab_has_a_complete_scenario(self):
        kl.LABS._load()
        for slug in self.SLUGS:
            with self.subTest(slug):
                folder = ROOT / "scenarios" / "kubernetes" / slug
                y = yaml.safe_load((folder / "scenario.yaml").read_text(encoding="utf-8"))
                self.assertEqual((y["slug"], y["technology"], y["simulation_type"]), (slug, "kubernetes", "kubernetes"))
                self.assertEqual(len(y["hints"]), 5)
                self.assertTrue(y["solution"]["summary"])
                self.assertEqual([s["task"] for s in y["guided_mode"]["steps"]], [t[0] for t in kl.LABS.labs[slug]["tasks"]])
                self.assertTrue((folder / "check.sh").exists())
