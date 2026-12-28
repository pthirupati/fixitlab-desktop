"""kubeadm lifecycle labs: every lab fails untouched and passes after its documented commands, and shortcuts do not."""
import pathlib
import uuid

import yaml
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import k8s_engine as ke

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "k8s-labs-kubeadm"}}
ROOT = pathlib.Path(__file__).resolve().parents[2] / "scenarios" / "kubernetes"

SLUGS = ["k8s-kubeadm-join-worker", "k8s-kubeadm-init-cluster", "k8s-etcd-restore-namespace", "k8s-etcd-backup-before-change",
         "k8s-control-plane-scheduler-down", "k8s-kubeadm-certs-expired", "k8s-kubeadm-patch-upgrade", "k8s-kubeadm-minor-upgrade"]
# The documented commands of each scenario file are the reference solution.
FIX = {slug: yaml.safe_load((ROOT / slug / "scenario.yaml").read_text())["solution"]["commands_run"] for slug in SLUGS}


@override_settings(CACHES=LOCMEM_CACHE)
class K8sKubeadmLabTests(SimpleTestCase):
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
                self.assertFalse(ke.lab_task_results(sid, slug)[-1]["done"])
                self.run_cmds(sid, FIX[slug])
                self.assertTrue(ke.validate_k8s_lab(sid, slug)[0], ke.validate_k8s_lab(sid, slug)[1])

    def test_an_expired_join_token_is_refused(self):
        sid = self.start("k8s-kubeadm-join-worker")
        self.run_cmds(sid, ["ssh worker-3 sudo systemctl start containerd"])
        line = next(l for l in ke.run_command(sid, "cat runbook.md")["output"].splitlines() if "kubeadm join" in l)
        res = ke.run_command(sid, line.strip())
        self.assertNotEqual(res["exit_code"], 0)
        self.assertIn("JWS signature", res["output"])

    def test_the_api_is_unreachable_until_init_and_with_expired_certificates(self):
        for slug, text in (("k8s-kubeadm-init-cluster", "was refused"), ("k8s-kubeadm-certs-expired", "x509")):
            res = ke.run_command(self.start(slug), "kubectl get nodes")
            self.assertNotEqual(res["exit_code"], 0)
            self.assertIn(text, res["output"])

    def test_recreating_by_hand_is_not_a_restore(self):
        sid = self.start("k8s-etcd-restore-namespace")
        self.run_cmds(sid, ["kubectl create namespace payments", "kubectl create deployment api --image=docker.io/library/nginx:1.25 --replicas=2 -n payments"])
        self.assertFalse(ke.validate_k8s_lab(sid, "k8s-etcd-restore-namespace")[0])

    def test_a_manifest_pointing_at_an_empty_directory_stops_the_api(self):
        sid = self.start("k8s-etcd-restore-namespace")
        self.run_cmds(sid, ["ssh cp-1 sudo sed -i 's|path: /var/lib/etcd$|path: /var/lib/nothing|' /etc/kubernetes/manifests/etcd.yaml"])
        self.assertNotEqual(ke.run_command(sid, "kubectl get nodes")["exit_code"], 0)
        self.run_cmds(sid, ["ssh cp-1 sudo sed -i 's|path: /var/lib/nothing|path: /var/lib/etcd|' /etc/kubernetes/manifests/etcd.yaml",
                            "kubectl get nodes"])

    def test_a_snapshot_without_certificates_fails(self):
        sid = self.start("k8s-etcd-backup-before-change")
        res = ke.run_command(sid, "ssh cp-1 sudo etcdctl snapshot save /var/backups/etcd/pre-cleanup.db")
        self.assertNotEqual(res["exit_code"], 0)
        self.assertIn("--cacert", res["output"])

    def test_deleting_before_the_backup_fails_the_lab(self):
        slug = "k8s-etcd-backup-before-change"
        sid = self.start(slug)
        self.run_cmds(sid, ["kubectl delete namespace legacy", *FIX[slug][:2]])
        self.assertFalse(ke.validate_k8s_lab(sid, slug)[0])
