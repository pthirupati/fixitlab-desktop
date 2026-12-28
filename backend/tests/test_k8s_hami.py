"""HAMi on nvml-mock: the tutorial's scheduling results, and every HAMi lab fails untouched and passes after its solution."""
import pathlib
import uuid

import yaml
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import k8s_engine as ke

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "k8s-hami"}}
ROOT = pathlib.Path(__file__).resolve().parents[2] / "scenarios" / "kubernetes"
SLUGS = ["k8s-hami-install-nvml-mock", "k8s-hami-driver-root", "k8s-hami-share-one-card", "k8s-hami-pending-vgpu"]
FIX = {slug: yaml.safe_load((ROOT / slug / "scenario.yaml").read_text())["solution"]["commands_run"] for slug in SLUGS}


@override_settings(CACHES=LOCMEM_CACHE)
class K8sHamiTests(SimpleTestCase):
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

    def test_the_tutorial_allocations(self):
        sid = self.start("k8s-hami-install-nvml-mock")
        self.run_cmds(sid, FIX["k8s-hami-install-nvml-mock"])
        self.assertIn("NVIDIA GB300 NVL", self.ok(sid, "kubectl -n nvml-mock exec daemonset/nvml-mock -- nvidia-smi -L"))
        self.assertIn(",NVIDIA,284672,0:;", self.ok(sid, "kubectl get pod gpu-test-1 -o yaml"))
        pod = ("kubectl apply -f - <<EOF\napiVersion: v1\nkind: Pod\nmetadata: {name: pct}\nspec:\n  containers:\n"
               "  - name: c\n    image: docker.io/library/busybox:1.36\n    command: [sleep, '60']\n"
               "    resources: {limits: {nvidia.com/gpu: '1', nvidia.com/gpumem-percentage: '30'}}\nEOF")
        self.ok(sid, pod)
        self.assertIn(",NVIDIA,85401,0:;", self.ok(sid, "kubectl get pod pct -o yaml"))

    def test_a_pending_pod_explains_why(self):
        sid = self.start("k8s-hami-pending-vgpu")
        self.assertIn("FilteringFailed", self.ok(sid, "kubectl describe pod report"))
