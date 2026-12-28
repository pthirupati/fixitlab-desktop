"""Hardening and workload-feature labs fail untouched and pass after their solutions; Pod Security Admission behaviour."""
import pathlib
import uuid

import yaml
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import k8s_engine as ke

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "k8s-security"}}
ROOT = pathlib.Path(__file__).resolve().parents[2] / "scenarios" / "kubernetes"
SLUGS = ["k8s-psa-restricted-rollout", "k8s-gateway-route-not-attached"]
FIX = {slug: yaml.safe_load((ROOT / slug / "scenario.yaml").read_text())["solution"]["commands_run"] for slug in SLUGS}


@override_settings(CACHES=LOCMEM_CACHE)
class K8sSecurityTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        ke.get_state(sid, slug)
        return sid

    def ok(self, sid, line):
        res = ke.run_command(sid, line)
        self.assertEqual(res["exit_code"], 0, f"{line}: {res['output']}")
        return res["output"]

    def run_cmds(self, sid, steps):
        for step in steps:
            self.ok(sid, step)

    def test_untouched_fails_and_the_commands_solve(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                self.assertFalse(ke.validate_k8s_lab(sid, slug)[0])
                self.run_cmds(sid, FIX[slug])
                self.assertTrue(ke.validate_k8s_lab(sid, slug)[0], ke.validate_k8s_lab(sid, slug)[1])

    def test_a_privileged_pod_is_refused_where_restricted_is_enforced(self):
        sid = self.start("k8s-psa-restricted-rollout")
        res = ke.run_command(sid, "kubectl run shell --image=docker.io/library/nginx:1.25 -n payments")
        self.assertNotEqual(res["exit_code"], 0)
        self.assertIn('violates PodSecurity "restricted:latest"', res["output"])
