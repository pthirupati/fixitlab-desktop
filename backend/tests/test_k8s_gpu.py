"""GPU clusters in the learner's own environment: device plugins, extended resources and the vendor tools."""

from apps.vmware_sim import k8s_workspace as ws

from .test_k8s_workspace import WorkspaceTestCase

INSTALL = ("helm repo add nvidia https://helm.ngc.nvidia.com/nvidia && helm repo update && "
           "helm install gpu-operator -n gpu-operator --create-namespace nvidia/gpu-operator --version=v26.7.3")


def holder(name, resource, count, image):
    return (f"apiVersion: v1\nkind: Pod\nmetadata: {{name: {name}}}\nspec:\n  containers:\n  - name: main\n"
            f"    image: {image}\n    command: [\"sleep\", \"infinity\"]\n    resources:\n      limits: {{{resource}: {count}}}\n")


class GpuCase(WorkspaceTestCase):
    profile = ""

    def setUp(self):
        super().setUp()
        self.assertTrue(self.act("create_cluster", name="gpu", profile=self.profile)["ok"])

    def apply(self, text):
        self.assertTrue(self.act("save_manifest", name="t.yaml", text=text)["ok"])
        return self.ok("kubectl apply -f t.yaml")

    def pod(self, name):
        return next(p for p in self.settle()["cluster"]["pods"] if p["name"] == name)


class NvidiaClusterTests(GpuCase):
    profile = "nvidia-gpu"

    def test_gpus_are_not_offered_until_the_operator_is_installed(self):
        self.apply(holder("train", "nvidia.com/gpu", 1, "ubuntu:22.04"))
        self.assertEqual(self.pod("train")["status"], "Pending")
        self.assertIn("Insufficient nvidia.com/gpu", self.ok("kubectl describe pod train"))
        self.assertNotIn("nvidia.com/gpu", self.ok("kubectl describe node gpu-worker-1"))
        self.ok(INSTALL)
        self.assertEqual(self.pod("train")["status"], "Running")
        node = self.ok("kubectl describe node gpu-worker-1")
        self.assertRegex(node, r"nvidia\.com/gpu:\s+8")
        self.assertIn("feature.node.kubernetes.io/pci-10de.present=true", node)

    def test_nvidia_smi_shows_only_the_allocated_devices_and_says_it_is_simulated(self):
        self.ok(INSTALL)
        self.apply(holder("two", "nvidia.com/gpu", 2, "ubuntu:22.04"))
        self.settle()
        listed = self.ok("kubectl exec two -- nvidia-smi -L")
        self.assertEqual(len(listed.strip().splitlines()), 2, listed)
        self.assertIn("[simulated]", self.ok("kubectl exec two -- nvidia-smi"))
        self.assertEqual(self.run_line("kubectl exec two -- amd-smi")["exit_code"], 126)

    def test_devices_are_never_oversubscribed(self):
        self.ok(INSTALL)
        for name in ("a", "b", "c"):
            self.apply(holder(name, "nvidia.com/gpu", 8, "ubuntu:22.04"))
        self.settle()
        self.assertEqual(sorted(self.pod(n)["status"] for n in ("a", "b", "c")), ["Pending", "Running", "Running"])

    def test_the_sample_pod_completes_and_the_host_has_no_nvidia_smi(self):
        self.ok(INSTALL)
        self.settle()
        self.ok("kubectl apply -f gpu-nvidia/cuda-vectoradd.yaml")
        self.settle()
        self.assertIn("Test PASSED", self.ok("kubectl logs pod/cuda-vectoradd"))
        self.assertIn("NVIDIA Corporation", self.ok("ssh gpu-worker-1 lspci"))
        self.assertIn("command not found", self.run_line("ssh gpu-worker-1 nvidia-smi")["output"])

    def test_without_the_driver_the_operands_wait_and_an_upgrade_fixes_it(self):
        self.ok(INSTALL + " --set driver.enabled=false")
        self.settle()
        self.assertIn("Init:", self.ok("kubectl get pods -n gpu-operator"))
        self.assertNotIn("nvidia.com/gpu", self.ok("kubectl describe node gpu-worker-1"))
        self.ok("helm upgrade gpu-operator -n gpu-operator nvidia/gpu-operator --set driver.enabled=true")
        self.settle()
        self.assertRegex(self.ok("kubectl describe node gpu-worker-1"), r"nvidia\.com/gpu:\s+8")

    def test_extended_resource_rules(self):
        bad = ("apiVersion: v1\nkind: Pod\nmetadata: {name: bad}\nspec:\n  containers:\n  - name: main\n    image: ubuntu:22.04\n"
               "    resources:\n      requests: {nvidia.com/gpu: 1}\n")
        self.act("save_manifest", name="bad.yaml", text=bad)
        result = self.run_line("kubectl apply -f bad.yaml")
        self.assertNotEqual(result["exit_code"], 0)
        self.assertIn("Limit must be set", result["output"])


class AmdClusterTests(GpuCase):
    profile = "amd-gpu"

    def test_the_host_has_amd_smi_and_never_nvidia_smi(self):
        self.assertIn("MI300X", self.ok("ssh gpu-worker-1 amd-smi static --asic"))
        self.assertIn("command not found", self.run_line("ssh gpu-worker-1 nvidia-smi")["output"])
        self.assertIn("command not found", self.run_line("ssh worker-1 amd-smi")["output"])

    def test_the_device_plugin_offers_the_gpus_and_the_pod_reads_its_own(self):
        self.ok("kubectl apply -f gpu-amd/amd-smi-pod.yaml")
        self.assertEqual(self.pod("amd-smi")["status"], "Pending")
        self.assertIn("Insufficient amd.com/gpu", self.ok("kubectl describe pod amd-smi"))
        self.ok("kubectl create -f gpu-amd/k8s-ds-amdgpu-dp.yaml")
        self.settle()
        self.assertRegex(self.ok("kubectl describe node gpu-worker-1"), r"amd\.com/gpu:\s+8")
        logs = self.ok("kubectl logs pod/amd-smi")
        self.assertIn("MI300X", logs)
        self.assertIn("[simulated]", logs)

    def test_removing_the_plugin_withdraws_the_gpus(self):
        self.ok("kubectl create -f gpu-amd/k8s-ds-amdgpu-dp.yaml")
        self.settle()
        self.ok("kubectl delete daemonset amdgpu-device-plugin-daemonset -n kube-system")
        self.settle()
        self.assertRegex(self.ok("kubectl describe node gpu-worker-1"), r"amd\.com/gpu:\s+0")


class CpuClusterTests(WorkspaceTestCase):
    def test_a_cpu_cluster_never_schedules_gpu_pods(self):
        self.act("save_manifest", name="t.yaml", text=holder("train", "nvidia.com/gpu", 1, "ubuntu:22.04"))
        self.ok("kubectl apply -f t.yaml")
        self.assertIn("Insufficient nvidia.com/gpu", self.ok("kubectl describe pod train"))
        self.assertEqual(ws.PROFILES["standard"].get("gpu_nodes", 0), 0)
