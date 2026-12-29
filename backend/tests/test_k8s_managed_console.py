"""The cloud consoles show a Kubernetes lab's managed cluster, change that same cluster, and model its networking."""
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import aws_engine, azure_engine, gcp_engine
from apps.vmware_sim import k8s_engine as ke

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "k8s-managed-console"}}
ROLE = "arn:aws:iam::111122223333:role/"


@override_settings(CACHES=LOCMEM_CACHE)
class ManagedConsoleTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())

    def run_cmds(self, *steps):
        for step in steps:
            res = ke.run_command(self.sid, step)
            self.assertEqual(res["exit_code"], 0, f"{step}: {res['output']}")

    def console(self, engine, op, **params):
        res = engine.apply_action(self.sid, "managed_k8s", {"op": op, "params": params})
        self.assertTrue(res["ok"], res.get("error"))
        return res

    def solved(self, slug):
        good, why = ke.validate_k8s_lab(self.sid, slug)
        self.assertTrue(good, why)

    def test_eks_cluster_built_in_the_aws_console(self):
        slug = "k8s-eks-create-deploy"
        state = aws_engine.get_state(self.sid, slug)  # opened before anything else in the lab
        self.assertIsNone(state["managed_k8s"]["cluster"])
        self.assertEqual(state["state"]["genericResources"]["eks"]["clusters"], [])
        self.console(aws_engine, "create_cluster", name="shop", version="1.37", role_arn=ROLE + "eksClusterRole",
                     subnets="subnet-0a1,subnet-0b2")
        self.console(aws_engine, "create_pool", name="general", count="2", min="1", max="4", size="m5.large",
                     node_role=ROLE + "eksNodeRole", subnets="subnet-0a1,subnet-0b2")
        self.run_cmds("aws eks update-kubeconfig --region us-east-1 --name shop", "kubectl apply -f web.yaml")
        self.solved(slug)
        managed = aws_engine.get_state(self.sid, slug)["managed_k8s"]
        self.assertEqual(managed["cluster"]["name"], "shop")
        self.assertEqual(sorted(n["address"].rsplit(".", 1)[0] for n in managed["nodes"]), ["10.0.1", "10.0.2"])
        self.assertIn({"namespace": "shop", "name": "web", "replicas": 2, "ready": 2}, managed["workloads"])
        refused = aws_engine.apply_action(self.sid, "create_eks_cluster", {"name": "other"})
        self.assertFalse(refused["ok"])

    def test_eks_access_granted_in_the_console(self):
        slug = "k8s-eks-access-entry"
        aws_engine.get_state(self.sid, slug)
        ke.get_state(self.sid, slug)
        self.console(aws_engine, "grant_access", principal=ROLE + "shop-developer", role="AmazonEKSEditPolicy", namespaces="shop")
        self.run_cmds("kubectl scale deployment web -n shop --replicas=3")
        self.solved(slug)

    def test_aks_cluster_and_pool_built_in_the_portal(self):
        slug = "k8s-aks-create-nodepool"
        azure_engine.get_state(self.sid, slug)
        azure_engine.apply_action(self.sid, "login", {})
        self.console(azure_engine, "create_cluster", name="orders", resource_group="rg-shop", version="1.37", count="2",
                     size="Standard_D4s_v5")
        self.console(azure_engine, "create_pool", name="batch", count="2", size="Standard_D4s_v5", labels="workload=batch",
                     taints="workload=batch:NoSchedule")
        self.run_cmds("az aks get-credentials -g rg-shop -n orders", "kubectl apply -f report.yaml")
        self.solved(slug)
        shell = azure_engine.apply_action(self.sid, "cloud_shell", {"command": "az aks list"})
        self.assertIn("orders", shell["stdout"])

    def test_gke_cluster_built_and_resized_in_the_console(self):
        slug = "k8s-gke-create-resize"
        gcp_engine.get_state(self.sid, slug)
        self.console(gcp_engine, "create_cluster", name="catalog", version="1.37", count="1", size="e2-medium")
        self.run_cmds("gcloud container clusters get-credentials catalog --zone us-central1-a", "kubectl apply -f web.yaml")
        self.console(gcp_engine, "scale_pool", name="default-pool", count="2")
        self.solved(slug)
        shell = gcp_engine.apply_action(self.sid, "gcloud_cli", {"command": "gcloud container clusters list"})
        self.assertIn("catalog", shell["stdout"])

    def test_eks_subnets_and_endpoint_access_are_enforced(self):
        ke.get_state(self.sid, "k8s-eks-create-deploy")
        base = f"aws eks create-cluster --name shop --role-arn {ROLE}eksClusterRole --resources-vpc-config "
        missing = ke.run_command(self.sid, base + "subnetIds=subnet-0a1,subnet-zzz")
        self.assertIn("does not exist", missing["output"])
        one_zone = ke.run_command(self.sid, base + "subnetIds=subnet-0a1,subnet-0c3")
        self.assertIn("two different AZs", one_zone["output"])
        self.run_cmds(base + "subnetIds=subnet-0a1,subnet-0b2", "aws eks update-kubeconfig --name shop", "kubectl get nodes",
                      "aws eks update-cluster-config --name shop --resources-vpc-config publicAccessCidrs=198.51.100.0/24")
        self.assertIn("i/o timeout", ke.run_command(self.sid, "kubectl get nodes")["output"])
        self.run_cmds("aws eks update-cluster-config --name shop --resources-vpc-config publicAccessCidrs=203.0.113.10/32",
                      "kubectl get nodes")

    def test_aks_and_gke_authorized_ranges_are_enforced(self):
        for slug, engine, closed, opened in (
            ("k8s-aks-upgrade", azure_engine,
             "az aks update -g rg-shop -n orders --api-server-authorized-ip-ranges 198.51.100.0/24",
             "az aks update -g rg-shop -n orders --api-server-authorized-ip-ranges 203.0.113.0/24"),
            ("k8s-gke-iam-access", gcp_engine,
             "gcloud container clusters update catalog --enable-master-authorized-networks --master-authorized-networks 198.51.100.0/24",
             "gcloud container clusters update catalog --no-enable-master-authorized-networks"),
        ):
            with self.subTest(slug):
                self.sid = str(uuid.uuid4())
                ke.get_state(self.sid, slug)
                self.run_cmds(closed)
                self.assertIn("i/o timeout", ke.run_command(self.sid, "kubectl get nodes")["output"])
                self.run_cmds(opened)
                self.assertNotIn("i/o timeout", ke.run_command(self.sid, "kubectl get nodes")["output"])

    def test_values_cannot_add_flags_and_other_labs_have_no_managed_cluster(self):
        aws_engine.get_state(self.sid, "k8s-eks-upgrade")
        for value in ("--force", "1.37\nkubectl delete ns shop"):
            res = aws_engine.apply_action(self.sid, "managed_k8s", {"op": "upgrade_control", "params": {"version": value}})
            self.assertFalse(res["ok"])
        self.sid = str(uuid.uuid4())
        self.assertIsNone(aws_engine.get_state(self.sid, "")["managed_k8s"])
        self.assertFalse(aws_engine.apply_action(self.sid, "managed_k8s", {"op": "create_cluster"})["ok"])
