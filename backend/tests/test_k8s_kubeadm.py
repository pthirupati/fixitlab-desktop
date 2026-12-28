"""kubeadm upgrades on the learner's own cluster."""

from .test_k8s_workspace import WorkspaceTestCase

SOURCES = "/etc/apt/sources.list.d/kubernetes.list"


class UpgradeTests(WorkspaceTestCase):
    def setUp(self):
        super().setUp()
        self.assertTrue(self.act("create_cluster", name="up", version="v1.36.8", profile="small")["ok"])

    def ssh(self, node, command):
        return self.ok(f"ssh {node} sudo {command}")

    def fetch_kubeadm(self, node, minor, version):
        self.ssh(node, f"sed -i 's/v1.36/v{minor}/' {SOURCES}")
        self.ssh(node, "apt-mark unhold kubeadm")
        self.ssh(node, "apt-get update")
        self.ssh(node, f"apt-get install -y kubeadm='{version}-*'")

    def upgrade_kubelet(self, node):
        self.ssh(node, "apt-mark unhold kubelet kubectl")
        self.ssh(node, "apt-get install -y 'kubelet=1.37.4-*' 'kubectl=1.37.4-*'")
        self.ok(f"ssh {node} 'sudo systemctl daemon-reload && sudo systemctl restart kubelet'")

    def test_control_plane_then_a_drained_worker(self):
        self.fetch_kubeadm("cp-1", "1.37", "1.37.4")
        self.assertIn("kubeadm upgrade apply v1.37.4", self.ssh("cp-1", "kubeadm upgrade plan"))
        self.assertIn('upgraded to "v1.37.4"', self.ssh("cp-1", "kubeadm upgrade apply v1.37.4 -y"))
        self.assertIn("Server Version: v1.37.4", self.ok("kubectl version"))
        self.upgrade_kubelet("cp-1")
        self.fetch_kubeadm("worker-1", "1.37", "1.37.4")
        self.ssh("worker-1", "kubeadm upgrade node")
        self.ok("kubectl drain worker-1 --ignore-daemonsets --delete-emptydir-data")
        self.upgrade_kubelet("worker-1")
        self.ok("kubectl uncordon worker-1")
        versions = {line.split()[0]: line.split()[-1] for line in self.ok("kubectl get nodes").splitlines()[1:]}
        self.assertEqual(versions, {"cp-1": "v1.37.4", "worker-1": "v1.37.4", "worker-2": "v1.36.8"})

    def test_the_package_is_held_and_minors_cannot_be_skipped(self):
        self.assertIn("v1.36", self.ssh("cp-1", f"cat {SOURCES}"))
        self.ssh("cp-1", f"sed -i 's/v1.36/v1.38/' {SOURCES}")
        self.ssh("cp-1", "apt-get update")
        held = self.run_line("ssh cp-1 sudo apt-get install -y kubeadm")
        self.assertNotEqual(held["exit_code"], 0)
        self.assertIn("Held packages", held["output"])
        self.ssh("cp-1", "apt-mark unhold kubeadm")
        self.ssh("cp-1", "apt-get install -y kubeadm='1.38.0-*'")
        skipped = self.run_line("ssh cp-1 sudo kubeadm upgrade apply v1.38.0 -y")
        self.assertNotEqual(skipped["exit_code"], 0)
        self.assertIn("MINOR", skipped["output"])
