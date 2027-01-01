"""Draining a node in the company cluster, from the console actions.

`drain` cordons the node and evicts its pods, DaemonSet pods stay, and `uncordon` opens the node again.
"""

from django.core.cache import cache
from django.test import TestCase

from apps.vmware_sim import k8s_engine as k8s


class NodeDrainTests(TestCase):
    def setUp(self):
        cache.clear()
        self.sid = "test-k8s-drain"
        k8s.drop_session(self.sid)
        k8s.get_state(self.sid)

    def tearDown(self):
        cache.clear()

    def _node(self, name):
        cluster = k8s.get_state(self.sid)["cluster"]
        return next(n for n in cluster["nodes"] if n["name"] == name)

    def _pods_on(self, name):
        cluster = k8s.get_state(self.sid)["cluster"]
        return [p for p in cluster["pods"] if p.get("node") == name]

    def _drain(self, name, **flags):
        return k8s.apply_action(self.sid, "drain_node", {"name": name, **flags})

    def test_drain_refuses_daemonset_pods_without_the_flag(self):
        res = self._drain("node2")
        self.assertFalse(res["ok"], res)
        self.assertIn("DaemonSet", res["error"])

    def test_drain_cordons_evicts_and_keeps_daemonset_pods(self):
        before = {p["name"] for p in self._pods_on("node2") if p.get("labels", {}).get("k8s-app") != "kube-proxy"}
        self.assertTrue(before, "node2 should host pods to evict")
        res = self._drain("node2", ignore_daemonsets=True, delete_emptydir_data=True)
        self.assertTrue(res["ok"], res)
        self.assertTrue(self._node("node2")["unschedulable"])
        left = self._pods_on("node2")
        self.assertFalse(before & {p["name"] for p in left})
        self.assertTrue([p for p in left if p.get("labels", {}).get("k8s-app") == "kube-proxy"])

    def test_uncordon_opens_the_node_again(self):
        self._drain("node2", ignore_daemonsets=True, delete_emptydir_data=True)
        self.assertTrue(k8s.apply_action(self.sid, "uncordon_node", {"name": "node2"})["ok"])
        self.assertFalse(self._node("node2")["unschedulable"])
