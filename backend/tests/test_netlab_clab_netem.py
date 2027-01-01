"""containerlab topology import into netlab, and netem applied to more than ping."""

import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import netlab_engine as ne

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

TOPOLOGY = """
name: two-subnets
topology:
  kinds:
    linux:
      image: alpine:3
  nodes:
    r1:
      kind: cisco_iol
      startup-config: |
        interface Gi0/1
         ip address 10.1.0.1 255.255.255.0
         no shutdown
        interface Gi0/2
         ip address 10.2.0.1 255.255.255.0
         no shutdown
        end
    pc1:
      kind: linux
      exec:
        - ip addr add 10.1.0.10/24 dev eth1
        - ip route add default via 10.1.0.1
    pc2:
      kind: linux
      image: nginx:alpine
      exec:
        - ip addr add 10.2.0.10/24 dev eth1
        - ip route add default via 10.2.0.1
  links:
    - endpoints: ["r1:eth1", "pc1:eth1"]
    - endpoints: ["r1:Ethernet0/2", "pc2:eth1"]
"""


@override_settings(CACHES=LOCMEM)
class _Base(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        ne.get_state(self.sid)

    def load(self, text):
        return ne.apply_action(self.sid, "import_clab", {"yaml": text})

    def sh(self, line, device="pc1"):
        return ne.apply_action(self.sid, "cli", {"device": device, "line": line})


class ClabImportTests(_Base):
    def test_import_builds_a_working_network(self):
        res = self.load(TOPOLOGY)
        self.assertTrue(res["ok"], res)
        state = ne.get_state(self.sid)
        self.assertEqual(sorted(d["name"] for d in state["devices"]), ["pc1", "pc2", "r1"])
        self.assertEqual(len(state["links"]), 2)
        self.assertIn("0% packet loss", self.sh("ping -c 2 10.2.0.10")["output"])

    def test_what_is_not_modelled_is_refused_and_nothing_changes(self):
        before = [d["name"] for d in ne.get_state(self.sid)["devices"]]
        cases = {
            "name: x\ntopology:\n  nodes:\n    a: {kind: nokia_srlinux}\n": "kind `nokia_srlinux` is not modelled",
            "name: x\ntopology:\n  nodes:\n    a: {kind: linux, binds: [a:b]}\n": "`binds` is not modelled",
            "name: x\ntopology:\n  nodes:\n    a: {kind: linux}\n  links:\n    - endpoints: ['a:eth0', 'a:eth1']\n": "management interface",
            "name: x\ntopology:\n  nodes:\n    a: {kind: linux}\n  links:\n    - endpoints: ['a:eth1', 'host:x1']\n": "not modelled",
            "name: x\ntopology:\n  nodes:\n    a: {kind: linux, exec: ['sysctl -w net.ipv4.ip_forward=1']}\n": "failed",
            "name: x\ntopology:\n  nodes:\n    a: {kind: cisco_iol, startup-config: r.cfg}\n": "cannot be read here",
            "name: x\ntopology: [": "YAML error",
        }
        for text, message in cases.items():
            res = self.load(text)
            self.assertFalse(res["ok"], text)
            self.assertIn(message, res["error"])
        self.assertEqual([d["name"] for d in ne.get_state(self.sid)["devices"]], before)

    def test_graded_labs_refuse_an_import(self):
        self.sid = str(uuid.uuid4())
        ne.get_state(self.sid, "net-subnet-mask-gateway")
        self.assertFalse(self.load(TOPOLOGY)["ok"])


class NetemBeyondPingTests(_Base):
    def setUp(self):
        super().setUp()
        self.assertTrue(self.load(TOPOLOGY)["ok"])
        self.assertIn("OK from pc2", self.sh("curl http://10.2.0.10")["output"])

    def test_total_loss_stops_tcp_tools(self):
        self.sh("tc qdisc add dev eth1 root netem loss 100%")
        self.assertIn("timed out", self.sh("nc -zv 10.2.0.10 80")["output"])
        self.assertIn("(28)", self.sh("curl http://10.2.0.10")["output"])

    def test_delay_shows_in_traceroute_and_curl_timing(self):
        self.sh("tc qdisc add dev eth1 root netem delay 200ms")
        self.assertIn("200.", self.sh("traceroute -n 10.2.0.10")["output"])
        out = self.sh("curl -s -o /dev/null -w '%{time_total}' http://10.2.0.10")["output"]
        self.assertNotIn("OK from", out)
        self.assertTrue(out.startswith("0.40"), out)
        self.assertIn("(28)", self.sh("curl -m 0 http://10.2.0.10")["output"])
