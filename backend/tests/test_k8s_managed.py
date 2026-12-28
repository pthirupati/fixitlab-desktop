"""EKS, AKS and GKE labs: each fails untouched and passes after its documented commands; access and provider limits hold."""
import pathlib
import uuid

import yaml
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import k8s_engine as ke

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "k8s-managed"}}
ROOT = pathlib.Path(__file__).resolve().parents[2] / "scenarios" / "kubernetes"
SLUGS = ["k8s-eks-create-deploy", "k8s-eks-access-entry", "k8s-eks-ebs-volume", "k8s-eks-upgrade", "k8s-aks-create-nodepool",
         "k8s-aks-upgrade", "k8s-gke-create-resize", "k8s-gke-iam-access", "k8s-multicluster-migrate", "k8s-gke-autoscale-pool"]
FIX = {slug: yaml.safe_load((ROOT / slug / "scenario.yaml").read_text())["solution"]["commands_run"] for slug in SLUGS}


@override_settings(CACHES=LOCMEM_CACHE)
class K8sManagedTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        ke.get_state(sid, slug)
        return sid

    def run_cmds(self, sid, steps):
        for step in steps:
            res = ke.run_command(sid, step)
            self.assertEqual(res["exit_code"], 0, f"{step}: {res['output']}")

    def test_untouched_fails_and_the_commands_solve(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                self.assertFalse(ke.validate_k8s_lab(sid, slug)[0])
                self.run_cmds(sid, FIX[slug])
                self.assertTrue(ke.validate_k8s_lab(sid, slug)[0], ke.validate_k8s_lab(sid, slug)[1])

    def test_no_context_and_no_control_plane_node_before_and_after_creation(self):
        sid = self.start("k8s-eks-create-deploy")
        self.assertIn("localhost:8080", ke.run_command(sid, "kubectl get nodes")["output"])
        self.run_cmds(sid, FIX["k8s-eks-create-deploy"])
        nodes = ke.run_command(sid, "kubectl get nodes")["output"]
        self.assertIn("ec2.internal", nodes)
        self.assertNotIn("control-plane", nodes)
        cloud = ke.get_state(sid)["cluster"]["cloud"]
        self.assertEqual(cloud["provider"], "eks")
        self.assertEqual(cloud["pools"][0]["count"], 2)
        self.assertNotEqual(ke.run_command(sid, "az aks list")["exit_code"], 0)

    def test_the_budget_blocks_a_node_group_upgrade(self):
        sid = self.start("k8s-eks-upgrade")
        self.run_cmds(sid, FIX["k8s-eks-upgrade"][:1])
        res = ke.run_command(sid, FIX["k8s-eks-upgrade"][2])
        self.assertNotEqual(res["exit_code"], 0)
        self.assertIn("PodEvictionFailure", res["output"])

    def test_a_view_role_cannot_change_anything(self):
        sid = self.start("k8s-gke-iam-access")
        self.assertIn("Forbidden", ke.run_command(sid, "kubectl get pods -n shop")["output"])
        self.run_cmds(sid, ["gcloud projects add-iam-policy-binding demo-project --member user:dana@example.com --role roles/container.viewer",
                            "kubectl get pods -n shop"])
        self.assertNotEqual(ke.run_command(sid, "kubectl rollout restart deployment web -n shop")["exit_code"], 0)

    def test_contexts_switch_between_the_two_clusters(self):
        sid = self.start("k8s-multicluster-migrate")
        self.assertIn("legacy", ke.run_command(sid, "kubectl config get-contexts")["output"])
        self.assertNotIn("web", ke.run_command(sid, "kubectl get deploy -n shop")["output"])
        self.run_cmds(sid, ["kubectl config use-context legacy"])
        self.assertIn("web", ke.run_command(sid, "kubectl get deploy -n shop")["output"])
