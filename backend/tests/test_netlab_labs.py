"""Graded networking labs (net-*): each fails untouched, passes only after its own fix, cannot be passed by a workaround that
hides the fault, protects its collateral, and every engine action a fix uses has a caller in the frontend. Also covers the
network model (STP, loops, OSPF, BGP, ACL, NAT, PMTUD, DHCP, DNS) and the two console grammars directly."""

import json
import pathlib
import uuid

import yaml
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.labs.tracks import product_kit
from apps.vmware_sim import netlab_engine as ne
from apps.vmware_sim import netlab_labs as nl
from apps.vmware_sim import netlab_model as nm
from apps.vmware_sim.netlab_model import Net

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "netlab-labs"}}
ROOT = pathlib.Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend" / "src"
SCEN = ROOT / "scenarios" / "networking"

FIX = {
    "net-subnet-mask-gateway": [("PC-A", "ip route del default"), ("PC-A", "ip route add default via 10.20.4.1"),
                                ("PC-B", "ip addr del 10.20.4.60/28 dev eth0"), ("PC-B", "ip addr add 10.20.4.60/24 dev eth0")],
    "net-vlan-trunk-native": [("ACC1", "configure terminal"), ("ACC1", "interface gi0/1"), ("ACC1", "switchport trunk allowed vlan 10,20"), ("ACC1", "end"),
                              ("DIST", "configure terminal"), ("DIST", "vlan 20"), ("DIST", "name VOICE"), ("DIST", "exit"), ("DIST", "interface gi0/2"),
                              ("DIST", "switchport trunk native vlan 99"), ("DIST", "end")],
    "net-stp-bpdufilter-loop": [("ACC1", "configure terminal"), ("ACC1", "interface range gi0/5 - 6"), ("ACC1", "no spanning-tree bpdufilter"),
                                ("ACC1", "spanning-tree bpduguard enable"), ("ACC1", "end"), ("CORE", "configure terminal"),
                                ("CORE", "spanning-tree vlan 10 root primary"), ("CORE", "end")],
    "net-ospf-timers-area": [("R1", "configure terminal"), ("R1", "interface gi0/1"), ("R1", "no ip ospf hello-interval"), ("R1", "end"),
                             ("R3", "configure terminal"), ("R3", "router ospf 1"), ("R3", "no network 172.16.23.0 0.0.0.3 area 1"),
                             ("R3", "network 172.16.23.0 0.0.0.3 area 0"), ("R3", "end")],
    "net-ospf-mtu-auth": [("R2", "configure terminal"), ("R2", "interface gi0/0"), ("R2", "mtu 1500"), ("R2", "exit"), ("R2", "interface gi0/1"),
                          ("R2", "ip ospf message-digest-key 1 md5 Tr0ub4d0r"), ("R2", "end")],
    "net-bgp-peering-down": [("R1", "configure terminal"), ("R1", "router bgp 65001"), ("R1", "no neighbor 198.51.100.1 update-source"),
                             ("R1", "neighbor 198.51.100.1 remote-as 64500"), ("R1", "neighbor 198.51.100.1 password lab-bgp-pw"),
                             ("R1", "network 203.0.113.0 mask 255.255.255.0"), ("R1", "end")],
    "net-vpn-return-route": [("RA", "configure terminal"), ("RA", "no ip route 10.2.0.0 255.255.255.0 203.0.113.1"),
                             ("RA", "ip route 10.2.0.0 255.255.255.0 172.31.0.2"), ("RA", "end"), ("RB", "configure terminal"),
                             ("RB", "ip route 10.1.0.0 255.255.255.0 172.31.0.1"), ("RB", "end")],
    "net-acl-order-guest-portal": [("R1", "configure terminal"), ("R1", "ip access-list extended GUEST-IN"), ("R1", "no 20"),
                                   ("R1", "5 permit tcp 10.1.30.0 0.0.0.255 host 10.1.10.20 eq 443"), ("R1", "end")],
    "net-nat-pat-missing": [("R1", "configure terminal"), ("R1", "interface gi0/0"), ("R1", "ip nat inside"), ("R1", "interface gi0/2"),
                            ("R1", "ip nat outside"), ("R1", "exit"), ("R1", "no access-list 1"), ("R1", "access-list 1 permit 192.168.10.0 0.0.0.255"),
                            ("R1", "ip nat inside source list 1 interface gi0/2 overload"), ("R1", "end")],
    "net-dhcp-dns-client": [("R1", "configure terminal"), ("R1", "interface gi0/0"), ("R1", "ip helper-address 10.99.0.5"), ("R1", "end"),
                            ("PC1", "dhclient -v eth0"), ("PC2", "echo 'nameserver 10.99.0.5' > /etc/resolv.conf"),
                            ("PC2", "echo 'search corp.local' >> /etc/resolv.conf")],
    "net-mtu-pmtud-blackhole": [("R1", "configure terminal"), ("R1", "ip access-list extended PROTECT-LAN"),
                                ("R1", "5 permit icmp any any unreachable"), ("R1", "exit"), ("R1", "interface gi0/1"), ("R1", "ip tcp adjust-mss 1360"),
                                ("R1", "end")],
    "net-duplex-speed-mismatch": [("SW1", "configure terminal"), ("SW1", "interface gi0/1"), ("SW1", "no speed"), ("SW1", "no duplex"), ("SW1", "end"),
                                  ("R1", "configure terminal"), ("R1", "interface gi0/1"), ("R1", "no speed"), ("R1", "no duplex"), ("R1", "end")],
    "net-asymmetric-firewall-pair": [("R2", "configure terminal"), ("R2", "no ip route 10.1.1.0 255.255.255.0 10.0.4.1"),
                                     ("R2", "ip route 10.1.1.0 255.255.255.0 10.0.3.1"), ("R2", "ip route 10.1.1.0 255.255.255.0 10.0.4.1 250"),
                                     ("R2", "end")],
}
SLUGS = list(FIX)

# fix lines that are each indispensable: leaving any ONE of them out (everything else applied) must not pass
NECESSARY = {
    "net-subnet-mask-gateway": ["ip route add default via 10.20.4.1", "ip addr add 10.20.4.60/24 dev eth0"],
    "net-vlan-trunk-native": ["allowed vlan 10,20", "vlan 20", "native vlan 99"],
    "net-stp-bpdufilter-loop": ["no spanning-tree bpdufilter", "root primary"],
    "net-ospf-timers-area": ["no ip ospf hello-interval", "network 172.16.23.0 0.0.0.3 area 0"],
    "net-ospf-mtu-auth": ["mtu 1500", "message-digest-key"],
    "net-bgp-peering-down": ["update-source", "remote-as", "password", "network 203.0.113.0"],
    "net-vpn-return-route": ["ip route 10.2.0.0 255.255.255.0 172.31.0.2", "ip route 10.1.0.0"],
    "net-acl-order-guest-portal": ["5 permit tcp"],
    "net-nat-pat-missing": ["ip nat inside", "ip nat outside", "access-list 1 permit 192.168.10.0", "overload"],
    "net-dhcp-dns-client": ["helper-address", "dhclient", "nameserver 10.99.0.5", "search corp.local"],
    "net-mtu-pmtud-blackhole": ["5 permit icmp any any unreachable", "adjust-mss"],
    "net-duplex-speed-mismatch": ["SW1:no speed", "R1:no speed"],
    "net-asymmetric-firewall-pair": ["ip route 10.1.1.0 255.255.255.0 10.0.3.1", "250"],
}

# a workaround that makes a ping/transfer work for the wrong reason, applied on TOP of the full fix: the constraint must catch it
SHORTCUT_ON_TOP = {
    "net-vlan-trunk-native": [("ACC1", "configure terminal"), ("ACC1", "interface gi0/1"), ("ACC1", "switchport trunk allowed vlan all"), ("ACC1", "end")],
    "net-stp-bpdufilter-loop": [("ACC1", "configure terminal"), ("ACC1", "no spanning-tree vlan 10"), ("ACC1", "end")],
    "net-ospf-timers-area": [("R1", "configure terminal"), ("R1", "ip route 10.3.0.0 255.255.255.0 172.16.12.2"), ("R1", "end")],
    "net-ospf-mtu-auth": [("R2", "configure terminal"), ("R2", "interface gi0/0"), ("R2", "ip ospf mtu-ignore"), ("R2", "end")],
    "net-bgp-peering-down": [("R1", "configure terminal"), ("R1", "ip route 192.0.2.0 255.255.255.0 198.51.100.1"), ("R1", "end")],
    "net-vpn-return-route": [("RA", "configure terminal"), ("RA", "no ip route 0.0.0.0 0.0.0.0 203.0.113.1"),
                             ("RA", "ip route 0.0.0.0 0.0.0.0 172.31.0.2"), ("RA", "end")],
    "net-acl-order-guest-portal": [("R1", "configure terminal"), ("R1", "ip access-list extended GUEST-IN"), ("R1", "4 permit ip any any"), ("R1", "end")],
    "net-nat-pat-missing": [("R1", "configure terminal"), ("R1", "access-list 1 permit any"), ("R1", "end")],
    "net-mtu-pmtud-blackhole": [("R1", "configure terminal"), ("R1", "interface gi0/0"), ("R1", "no ip access-group PROTECT-LAN out"), ("R1", "end")],
    "net-asymmetric-firewall-pair": [("FW2", "configure terminal"), ("FW2", "interface gi0/0"), ("FW2", "shutdown"), ("FW2", "end")],
}


@override_settings(CACHES=LOCMEM)
class NetlabLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        ne.get_state(sid, slug)
        return sid

    def do(self, sid, steps, strict=True):
        for dev, line in steps:
            res = ne.apply_action(sid, "cli", {"device": dev, "line": line})
            self.assertTrue(res["ok"], res)
            if strict:
                self.assertTrue(res["accepted"], f"{dev}: {line} -> {res['output']}")

    def tasks(self, sid, slug):
        return ne.lab_task_results(sid, slug)

    def passes(self, sid, slug):
        return ne.validate_netlab_lab(sid, slug)[0]

    # -- registry -----------------------------------------------------------
    def test_registry_matches_the_fix_table_and_every_lab_has_three_or_more_tasks(self):
        nl.LABS._load()
        self.assertTrue(set(SLUGS) <= set(nl.LABS.labs))
        self.assertGreaterEqual(len(SLUGS), 12)
        for slug, lab in nl.LABS.labs.items():
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["limitations"], slug)
            self.assertTrue(lab["constraints"], slug)

    # -- grading ------------------------------------------------------------
    def test_untouched_fails_with_a_reason_and_the_last_task_is_not_done(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                ok, msg = ne.validate_netlab_lab(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(msg and msg != "NO_VALIDATION_SCRIPT")
                tasks = self.tasks(sid, slug)
                self.assertFalse(tasks[-1]["done"], slug)
                self.assertTrue(all(t["detail"] for t in tasks if not t["done"]), f"{slug}: a not-done task gave no reason")

    def test_documented_fix_passes_and_every_task_is_done(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                self.do(sid, FIX[slug])
                ok, msg = ne.validate_netlab_lab(sid, slug)
                self.assertTrue(ok, f"{slug}: {msg}")
                self.assertTrue(all(t["done"] for t in self.tasks(sid, slug)))
                self.assertTrue(ne.validate_netlab_task(sid, slug, self.tasks(sid, slug)[-1]["id"])[0])

    def test_every_fix_line_that_is_necessary_really_is(self):
        for slug in SLUGS:
            for needle in NECESSARY[slug]:
                with self.subTest(slug=slug, left_out=needle):
                    sid = self.start(slug)
                    dev_filter = None
                    if ":" in needle and needle.split(":")[0] in ("SW1", "R1", "R2"):
                        dev_filter, needle = needle.split(":", 1)
                    steps = [(d, ln) for d, ln in FIX[slug] if not (needle in ln and (dev_filter is None or d == dev_filter))]
                    self.assertLess(len(steps), len(FIX[slug]), "needle matched nothing")
                    self.do(sid, steps, strict=False)
                    self.assertFalse(self.passes(sid, slug), f"{slug} passed without '{needle}'")

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in SLUGS:
            for other in SLUGS:
                if other == slug:
                    continue
                with self.subTest(lab=slug, other_fix=other):
                    sid = self.start(slug)
                    devs = set(ne._load(sid)["state"]["devices"])
                    self.do(sid, [(d, ln) for d, ln in FIX[other] if d in devs], strict=False)
                    self.assertFalse(self.passes(sid, slug))

    def test_each_task_flips_on_its_own_fix(self):
        cases = {
            "net-subnet-mask-gateway": (FIX["net-subnet-mask-gateway"][:2], {"pca"}, {"pcb", "clean"}),
            "net-ospf-timers-area": (FIX["net-ospf-timers-area"][:4], {"r1r2"}, {"r2r3", "e2e"}),
            "net-ospf-mtu-auth": (FIX["net-ospf-mtu-auth"][:4], {"exstart"}, {"auth", "full"}),
            "net-bgp-peering-down": (FIX["net-bgp-peering-down"][:5], {"session"}, {"adv", "web"}),
            "net-nat-pat-missing": (FIX["net-nat-pat-missing"][:6], {"roles"}, {"rule", "e2e"}),
            "net-mtu-pmtud-blackhole": (FIX["net-mtu-pmtud-blackhole"][:4], {"pmtud", "bulk"}, {"mss"}),
            "net-duplex-speed-mismatch": (FIX["net-duplex-speed-mismatch"][:5], {"uplink"}, {"server", "iperf"}),
            "net-acl-order-guest-portal": (FIX["net-acl-order-guest-portal"], {"portal", "shadow", "policy"}, set()),
        }
        for slug, (steps, done, notdone) in cases.items():
            with self.subTest(slug=slug):
                sid = self.start(slug)
                self.do(sid, steps)
                got = {t["id"]: t["done"] for t in self.tasks(sid, slug)}
                for t in done:
                    self.assertTrue(got[t], f"{slug}: {t} should be done")
                for t in notdone:
                    self.assertFalse(got[t], f"{slug}: {t} should not be done yet")

    def test_workarounds_that_hide_the_fault_fail_a_constraint(self):
        for slug, extra in SHORTCUT_ON_TOP.items():
            with self.subTest(slug=slug):
                sid = self.start(slug)
                self.do(sid, FIX[slug])
                self.assertTrue(self.passes(sid, slug), "the plain fix must pass first")
                self.do(sid, extra, strict=False)
                ok, msg = ne.validate_netlab_lab(sid, slug)
                self.assertFalse(ok, f"{slug}: the workaround was accepted")

    def test_a_static_route_is_not_a_fix_for_a_wrong_default_gateway(self):
        sid = self.start("net-subnet-mask-gateway")
        self.do(sid, [("PC-A", "ip route add 10.30.0.0/24 via 10.20.4.1"), ("PC-B", "ip addr del 10.20.4.60/28 dev eth0"), ("PC-B", "ip addr add 10.20.4.60/24 dev eth0"),
                      ("PC-B", "ip route add 10.30.0.0/24 via 10.20.4.1")], strict=False)
        got = {t["id"]: t["done"] for t in self.tasks(sid, "net-subnet-mask-gateway")}
        self.assertTrue(got["pca"] and got["pcb"], "the static routes do make both pings work")
        self.assertFalse(got["clean"])
        self.assertFalse(self.passes(sid, "net-subnet-mask-gateway"))

    def test_collateral_changes_fail_the_lab(self):
        sid = self.start("net-subnet-mask-gateway")
        self.do(sid, FIX["net-subnet-mask-gateway"])
        self.do(sid, [("PC-C", "ip addr del 10.20.4.200/24 dev eth0"), ("PC-C", "ip addr add 10.20.4.201/24 dev eth0")], strict=False)
        self.assertFalse(self.passes(sid, "net-subnet-mask-gateway"))
        sid = self.start("net-subnet-mask-gateway")
        self.do(sid, FIX["net-subnet-mask-gateway"][:2] + [("PC-B", "ip addr del 10.20.4.60/28 dev eth0"), ("PC-B", "ip addr add 10.20.4.50/24 dev eth0")], strict=False)
        self.assertFalse(self.passes(sid, "net-subnet-mask-gateway"), "a duplicate address must not pass")

    def test_ospf_mtu_ignore_hides_the_mismatch_but_big_packets_still_die(self):
        sid = self.start("net-ospf-mtu-auth")
        self.do(sid, [("R2", "configure terminal"), ("R2", "interface gi0/0"), ("R2", "ip ospf mtu-ignore"), ("R2", "interface gi0/1"),
                      ("R2", "ip ospf message-digest-key 1 md5 Tr0ub4d0r"), ("R2", "end")])
        got = {t["id"]: t["done"] for t in self.tasks(sid, "net-ospf-mtu-auth")}
        self.assertTrue(got["exstart"] and got["auth"])
        self.assertFalse(got["full"], "a 1500-byte packet must not cross a 1400-byte interface")

    def test_removing_ospf_authentication_is_refused_by_the_policy_constraint(self):
        sid = self.start("net-ospf-mtu-auth")
        self.do(sid, [("R2", "configure terminal"), ("R2", "interface gi0/0"), ("R2", "mtu 1500"), ("R2", "interface gi0/1"), ("R2", "no ip ospf authentication"),
                      ("R2", "end"), ("R3", "configure terminal"), ("R3", "interface gi0/0"), ("R3", "no ip ospf authentication"), ("R3", "end")])
        ok, msg = ne.validate_netlab_lab(sid, "net-ospf-mtu-auth")
        self.assertFalse(ok)
        self.assertIn("authentication", msg)

    def test_graded_labs_refuse_one_click_shortcuts(self):
        sid = self.start("net-acl-order-guest-portal")
        for action in ("reset", "clear_failure", "inject_failure", "fix"):
            res = ne.apply_action(sid, action, {})
            self.assertFalse(res["ok"], action)
            self.assertIn("graded", res["error"])

    def test_free_play_is_a_working_network_and_can_be_reset(self):
        sid = str(uuid.uuid4())
        st = ne.get_state(sid, "")
        self.assertFalse(st["graded"])
        self.assertTrue(ne.validate_netlab_lab(sid, "")[0])
        self.assertTrue(ne.apply_action(sid, "reset", {})["ok"])
        ok, msg = ne.validate_netlab_lab(sid, "net-subnet-mask-gateway")
        self.assertFalse(ok)  # a lab slug the session was not created for is not graded as free play

    def test_an_unregistered_slug_has_no_graded_checks(self):
        sid = str(uuid.uuid4())
        ne.get_state(sid, "networking-not-a-lab")
        ok, msg = ne.validate_netlab_lab(sid, "networking-not-a-lab")
        self.assertFalse(ok)
        self.assertIn("retired", msg)

    # -- scenario files -----------------------------------------------------
    def test_every_net_scenario_is_registered_with_matching_guided_steps(self):
        nl.LABS._load()
        found = {}
        for f in SCEN.glob("net-*/scenario.yaml"):
            d = yaml.safe_load(f.read_text(encoding="utf-8"))
            if d["slug"] not in product_kit.OWN:  # terminal labs, graded on the host rather than in the network console
                found[d["slug"]] = d
        self.assertEqual(sorted(found), sorted(k for k in nl.LABS.labs if k.startswith("net-")))
        for slug, d in found.items():
            with self.subTest(slug=slug):
                self.assertEqual(d["consoles"], ["netlab"])
                self.assertEqual(d["simulation_type"], "networking")
                self.assertEqual(d["technology"], "networking")
                self.assertGreaterEqual(len(d["objectives"]), 3)
                self.assertEqual(len(d["hints"]), 5)
                self.assertEqual([h["cost"] for h in d["hints"]], sorted(h["cost"] for h in d["hints"]))
                self.assertTrue(d["limitations"])
                steps = d["guided_mode"]["steps"]
                self.assertEqual([s["task"] for s in steps], [t[0] for t in nl.LABS.labs[slug]["tasks"]])
                self.assertEqual(d["title"], nl.LABS.labs[slug]["title"])
                self.assertNotIn("is_active", d)

    def test_every_networking_scenario_is_graded(self):
        active, retired, composed = [], 0, 0
        for f in SCEN.glob("*/scenario.yaml"):
            d = yaml.safe_load(f.read_text(encoding="utf-8"))
            if d.get("is_active") is False:
                retired += 1
            else:
                active.append(d["slug"])
                composed += d.get("graded_family") == "netlab_practice"
        self.assertEqual(sorted(s for s in active if not s.startswith("xt-") and s not in product_kit.OWN), sorted(nl.LABS.labs))  # xt-: cross-technology labs
        self.assertEqual(retired, 0)
        self.assertEqual(composed, 149)

    # -- frontend callers -----------------------------------------------------
    def test_every_action_a_fix_uses_has_a_caller_in_the_frontend(self):
        api = (FRONTEND / "api" / "netlab.js").read_text(encoding="utf-8")
        comp = (FRONTEND / "components" / "netlab" / "NetlabConsole.jsx").read_text(encoding="utf-8")
        self.assertIn("'cli'", api)
        self.assertIn("netlabApi.cli(sessionId, target, line)", comp)
        self.assertIn("testPrefix=\"netlab\"", comp)
        loader = (FRONTEND / "components" / "lab" / "labSimLoader.js").read_text(encoding="utf-8")
        self.assertIn("netlab: LazyNetlabConsole", loader)
        consoles = (FRONTEND / "utils" / "scenarioConsoles.js").read_text(encoding="utf-8")
        self.assertIn("netlab: 'netlab'", consoles)

    def test_state_survives_the_cache_round_trip_and_hides_nothing_secret(self):
        sid = self.start("net-bgp-peering-down")
        self.do(sid, [("R1", "show ip bgp summary")])
        st = ne.get_state(sid, "net-bgp-peering-down")
        json.dumps(st)
        self.assertEqual(st["scroll"]["R1"][0]["cmd"], "show ip bgp summary")
        self.assertEqual(st["lab"]["total"], 3)


@override_settings(CACHES=LOCMEM)
class NetlabModelTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def _basic(self):
        s = nm.new_state()
        nm.add_router(s, "R1", {"Gi0/0": ("10.1.1.1", 24), "Gi0/1": ("10.2.2.1", 24)})
        nm.add_switch(s, "SW1", ["Gi0/1", "Gi0/2", "Gi0/3"])
        nm.add_host(s, "PC1", "10.1.1.10", 24, "10.1.1.1")
        nm.add_host(s, "SRV", "10.2.2.10", 24, "10.2.2.1", kind="server", services=[80])
        nm.link(s, "R1", "Gi0/0", "SW1", "Gi0/1")
        nm.link(s, "PC1", "eth0", "SW1", "Gi0/2")
        nm.link(s, "R1", "Gi0/1", "SRV", "eth0")
        return s

    def test_routed_ping_tcp_and_refused_port(self):
        n = Net(self._basic())
        self.assertTrue(n.ping("PC1", "10.2.2.10")["ok"])
        self.assertTrue(n.tcp("PC1", "10.2.2.10", 80, bulk=True)["ok"])
        r = n.tcp("PC1", "10.2.2.10", 81)
        self.assertFalse(r["ok"])
        self.assertEqual(r["kind"], "refused")

    def test_vlan_mismatch_isolates_and_down_port_breaks_the_path(self):
        s = self._basic()
        s["devices"]["SW1"]["ifaces"]["Gi0/2"]["vlan"] = 5
        s["devices"]["SW1"]["vlans"]["5"] = "X"
        self.assertFalse(Net(s).ping("PC1", "10.2.2.10")["ok"])
        s2 = self._basic()
        s2["devices"]["SW1"]["ifaces"]["Gi0/1"]["admin_up"] = False
        r = Net(s2).ping("PC1", "10.2.2.10")
        self.assertFalse(r["ok"])

    def test_access_port_in_a_vlan_the_switch_does_not_know_does_not_forward(self):
        s = self._basic()
        s["devices"]["SW1"]["ifaces"]["Gi0/2"]["vlan"] = 77
        self.assertFalse(Net(s).ping("PC1", "10.2.2.10")["ok"])

    def test_acl_first_match_wins_and_implicit_deny(self):
        s = self._basic()
        nm.set_acl(s["devices"]["R1"], "A", [nm.acl_entry("deny", "ip", "10.1.1.0/24", "any"), nm.acl_entry("permit", "tcp", "10.1.1.0/24", "10.2.2.10/32", dport=80)])
        s["devices"]["R1"]["ifaces"]["Gi0/0"]["acl_in"] = "A"
        self.assertFalse(Net(s).tcp("PC1", "10.2.2.10", 80)["ok"])
        nm.set_acl(s["devices"]["R1"], "B", [nm.acl_entry("permit", "tcp", "10.1.1.0/24", "10.2.2.10/32", dport=80)])
        s["devices"]["R1"]["ifaces"]["Gi0/0"]["acl_in"] = "B"
        n = Net(s)
        self.assertTrue(n.tcp("PC1", "10.2.2.10", 80)["ok"])
        self.assertFalse(n.ping("PC1", "10.2.2.10")["ok"], "implicit deny at the end of B")
        self.assertEqual(nl.shadowed(s, "R1", "A"), [(20, 10)])

    def test_stp_picks_the_lowest_priority_as_root_and_blocks_one_port_of_a_triangle(self):
        s = nm.new_state()
        for n in ("S1", "S2", "S3"):
            nm.add_switch(s, n, ["Gi0/1", "Gi0/2"])
            for p in ("Gi0/1", "Gi0/2"):
                s["devices"][n]["ifaces"][p]["mode"] = "trunk"
        nm.link(s, "S1", "Gi0/1", "S2", "Gi0/1")
        nm.link(s, "S2", "Gi0/2", "S3", "Gi0/1")
        nm.link(s, "S3", "Gi0/2", "S1", "Gi0/2")
        s["devices"]["S2"]["stp"]["prio"]["1"] = 4096
        st = Net(s).stp(1)
        self.assertEqual(st["root"]["S1"], "S2")
        self.assertEqual(sum(1 for r in st["roles"].values() if r == "alternate"), 1)
        self.assertEqual(Net(s).l2_loop_domains(), [])

    def test_a_loop_with_stp_disabled_is_a_storm_and_stp_breaks_it(self):
        s = nm.new_state()
        nm.add_switch(s, "S1", ["Gi0/1", "Gi0/2"])
        nm.link(s, "S1", "Gi0/1", "S1", "Gi0/2")
        s["devices"]["S1"]["stp"]["off"] = [1]
        self.assertEqual(Net(s).l2_loop_domains(), [{"vlan": 1, "switches": ["S1"]}])
        s["devices"]["S1"]["stp"]["off"] = []
        self.assertEqual(Net(s).l2_loop_domains(), [])

    def test_bpdu_guard_err_disables_a_looped_edge_port(self):
        s = nm.new_state()
        nm.add_switch(s, "S1", ["Gi0/1", "Gi0/2"])
        nm.link(s, "S1", "Gi0/1", "S1", "Gi0/2")
        for p in ("Gi0/1", "Gi0/2"):
            s["devices"]["S1"]["ifaces"][p]["bpduguard"] = True
        msgs = nm.converge(s)
        self.assertTrue(msgs and "bpduguard" in msgs[0])
        self.assertTrue(s["devices"]["S1"]["ifaces"]["Gi0/1"]["errdisabled"])

    def test_native_vlan_mismatch_merges_two_vlans(self):
        s = nm.new_state()
        nm.add_switch(s, "A", ["Gi0/1", "Gi0/2"], {10: "x", 20: "y"})
        nm.add_switch(s, "B", ["Gi0/1", "Gi0/2"], {10: "x", 20: "y"})
        for sw, nat in (("A", 10), ("B", 20)):
            s["devices"][sw]["ifaces"]["Gi0/1"].update(mode="trunk", native=nat)
        s["devices"]["A"]["ifaces"]["Gi0/2"].update(mode="access", vlan=10)
        s["devices"]["B"]["ifaces"]["Gi0/2"].update(mode="access", vlan=20)
        nm.link(s, "A", "Gi0/1", "B", "Gi0/1")
        nm.add_host(s, "H1", "10.0.0.1", 24)
        nm.add_host(s, "H2", "10.0.0.2", 24)
        nm.link(s, "H1", "eth0", "A", "Gi0/2")
        nm.link(s, "H2", "eth0", "B", "Gi0/2")
        self.assertTrue(Net(s).ping("H1", "10.0.0.2")["ok"], "VLAN 10 and 20 leak into each other through the mismatched native VLAN")
        s["devices"]["B"]["ifaces"]["Gi0/1"]["native"] = 10
        self.assertFalse(Net(s).ping("H1", "10.0.0.2")["ok"])

    def test_nat_overload_translates_and_the_reply_comes_back(self):
        s = nm.new_state()
        nm.add_router(s, "R1", {"Gi0/0": ("192.168.0.1", 24), "Gi0/1": ("203.0.113.2", 30)})
        nm.add_router(s, "ISP", {"Gi0/0": ("203.0.113.1", 30), "Gi0/1": ("8.8.8.1", 24)})
        nm.add_host(s, "PC", "192.168.0.10", 24, "192.168.0.1")
        nm.add_host(s, "WEB", "8.8.8.8", 24, "8.8.8.1", kind="server", services=[443])
        nm.link(s, "PC", "eth0", "R1", "Gi0/0")
        nm.link(s, "R1", "Gi0/1", "ISP", "Gi0/0")
        nm.link(s, "ISP", "Gi0/1", "WEB", "eth0")
        nm.static_route(s["devices"]["R1"], "0.0.0.0/0", "203.0.113.1")
        self.assertFalse(Net(s).ping("PC", "8.8.8.8")["ok"])
        s["devices"]["R1"]["ifaces"]["Gi0/0"]["nat"] = "inside"
        s["devices"]["R1"]["ifaces"]["Gi0/1"]["nat"] = "outside"
        nm.set_acl(s["devices"]["R1"], "1", [nm.acl_entry("permit", "ip", "192.168.0.0/24", "any")])
        s["devices"]["R1"]["nat"] = {"pat": [{"acl": "1", "out_if": "Gi0/1", "overload": True}]}
        r = Net(s).ping("PC", "8.8.8.8")
        self.assertTrue(r["ok"])
        self.assertEqual(r["fwd"]["src_ip"], "203.0.113.2")

    def test_pmtud_needs_the_icmp_error_to_get_home(self):
        s = nl.LABS.labs  # registry import side effect
        sid = "x"
        st = nm.new_state()
        nl.LABS.setup_lab(st, "net-mtu-pmtud-blackhole")
        n = Net(st)
        self.assertEqual(n.tcp("CLIENT", "203.0.113.10", 443, bulk=True)["kind"], "blackhole")
        st["devices"]["R1"]["acls"]["PROTECT-LAN"].insert(0, nm.acl_entry("permit", "icmp", icmp_type="unreachable", seq=5))
        self.assertTrue(Net(st).tcp("CLIENT", "203.0.113.10", 443, bulk=True)["ok"])

    def test_giant_frames_are_dropped_silently_by_a_smaller_mtu_receiver(self):
        st = nm.new_state()
        nl.LABS.setup_lab(st, "net-ospf-mtu-auth")
        st["devices"]["R2"]["ospf"]["passive_default"] = False
        r = Net(st).trace("R1", "10.0.12.2", "icmp", size=1500, df=True)
        self.assertFalse(r["ok"])
        self.assertEqual(r["kind"], "giant")

    def test_ospf_adjacency_reasons(self):
        st = nm.new_state()
        nl.LABS.setup_lab(st, "net-ospf-timers-area")
        reasons = {tuple(sorted((a["a"][0], a["b"][0]))): a["reason"] for a in Net(st).ospf_adjacencies()}
        self.assertIn("hello interval mismatch", reasons[("R1", "R2")])
        self.assertIn("area mismatch", reasons[("R2", "R3")])

    def test_bgp_session_prerequisites(self):
        st = nm.new_state()
        nl.LABS.setup_lab(st, "net-bgp-peering-down")
        sess = Net(st).bgp_sessions()[0]
        self.assertEqual(sess["state"], "Active")
        st["devices"]["R1"]["bgp"]["neighbors"][0]["update_source"] = None
        self.assertIn("MD5", Net(st).bgp_sessions()[0]["reason"])
        st["devices"]["R1"]["bgp"]["neighbors"][0]["password"] = "lab-bgp-pw"
        self.assertEqual(Net(st).bgp_sessions()[0]["state"], "Idle")
        st["devices"]["R1"]["bgp"]["neighbors"][0]["remote_as"] = 64500
        self.assertEqual(Net(st).bgp_sessions()[0]["state"], "Established")

    def test_dhcp_relay_and_dns_resolution(self):
        st = nm.new_state()
        nl.LABS.setup_lab(st, "net-dhcp-dns-client")
        self.assertFalse(Net(st).dhcp_offer("PC1", "eth0")["ok"])
        st["devices"]["R1"]["ifaces"]["Gi0/0"]["helper"] = ["10.99.0.5"]
        off = Net(st).dhcp_offer("PC1", "eth0")
        self.assertTrue(off["ok"])
        self.assertEqual(off["lease"]["dns"], ["10.99.0.5"])
        self.assertEqual(off["lease"]["ip"], "10.10.10.100")
        self.assertFalse(Net(st).resolve("PC2", "intranet")["ok"])

    def test_stateful_firewall_drops_an_asymmetric_return(self):
        st = nm.new_state()
        nl.LABS.setup_lab(st, "net-asymmetric-firewall-pair")
        n = Net(st)
        self.assertTrue(n.ping("HC", "10.2.2.10")["ok"], "ICMP is not inspected")
        r = n.tcp("HC", "10.2.2.10", 443)
        self.assertFalse(r["ok"])
        self.assertEqual(r["kind"], "noreply")
        self.assertIn("no session", r["reason"])


@override_settings(CACHES=LOCMEM)
class NetlabConsoleTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def run_line(self, sid, dev, line):
        return ne.apply_action(sid, "cli", {"device": dev, "line": line})

    def test_ios_abbreviations_modes_and_errors(self):
        sid = str(uuid.uuid4())
        ne.get_state(sid, "net-nat-pat-missing")
        r = self.run_line(sid, "R1", "sh ip int br")
        self.assertIn("GigabitEthernet0/2", r["output"])
        r = self.run_line(sid, "R1", "conf t")
        self.assertEqual(r["prompt"], "R1(config)#")
        r = self.run_line(sid, "R1", "int gi0/2")
        self.assertEqual(r["prompt"], "R1(config-if)#")
        r = self.run_line(sid, "R1", "ip address 10.0.0.1 255.0.0.256")
        self.assertFalse(r["accepted"])
        self.assertIn("Invalid input detected", r["output"])
        r = self.run_line(sid, "R1", "do show ip interface brief | include 0/2")
        self.assertEqual(r["output"].count("\n"), 0)
        self.assertIn("GigabitEthernet0/2", r["output"])
        r = self.run_line(sid, "R1", "end")
        self.assertEqual(r["prompt"], "R1#")
        r = self.run_line(sid, "R1", "show ip ?")
        self.assertIn("route", r["output"])

    def test_unmodelled_commands_say_so(self):
        sid = str(uuid.uuid4())
        ne.get_state(sid, "net-nat-pat-missing")
        for line in ("debug ip nat", "show tech-support", "show ip eigrp neighbors", "erase startup-config"):
            r = self.run_line(sid, "R1", line)
            self.assertFalse(r["accepted"], line)
            self.assertIn("not modelled", r["output"], line)
        for line in ("systemctl restart x", "vim /etc/hosts", "netplan apply"):
            r = self.run_line(sid, "PC1", line)
            self.assertFalse(r["accepted"], line)
            self.assertIn("not modelled", r["output"], line)
        r = self.run_line(sid, "PC1", "frobnicate")
        self.assertIn("command not found", r["output"])

    def test_read_only_devices_refuse_changes_but_allow_show_and_ping(self):
        sid = str(uuid.uuid4())
        ne.get_state(sid, "net-bgp-peering-down")
        self.assertFalse(self.run_line(sid, "ISP", "configure terminal")["accepted"])
        self.assertTrue(self.run_line(sid, "ISP", "show ip bgp summary")["accepted"])
        self.assertTrue(self.run_line(sid, "ISP", "ping 198.51.100.2")["accepted"])
        self.assertFalse(self.run_line(sid, "INET", "ip addr add 1.1.1.1/24 dev eth0")["accepted"])
        self.assertIn("read-only", self.run_line(sid, "INET", "ip route add default via 192.0.2.1")["output"])

    def test_linux_ip_semantics(self):
        sid = str(uuid.uuid4())
        ne.get_state(sid, "net-subnet-mask-gateway")
        r = self.run_line(sid, "PC-B", "ip route add default via 10.20.4.1")
        self.assertIn("Nexthop has invalid gateway", r["output"])
        r = self.run_line(sid, "PC-B", "ip addr add 10.20.4.61/24 dev eth0")
        self.assertIn("one address per interface", r["output"])
        r = self.run_line(sid, "PC-A", "ping -c 2 10.30.0.10")
        self.assertIn("Destination Host Unreachable", r["output"])
        r = self.run_line(sid, "PC-C", "ping -c 1 10.30.0.10")
        self.assertIn("1 received", r["output"])
        r = self.run_line(sid, "PC-C", "traceroute -n 10.30.0.10")
        self.assertIn("10.20.4.1", r["output"])
        self.assertIn("10.30.0.10", r["output"])

    def test_resolv_conf_editing_and_dig_does_not_use_the_search_list(self):
        sid = str(uuid.uuid4())
        slug = "net-dhcp-dns-client"
        ne.get_state(sid, slug)
        self.run_line(sid, "PC2", "echo 'nameserver 10.99.0.5' > /etc/resolv.conf")
        self.run_line(sid, "PC2", "echo 'search corp.local' >> /etc/resolv.conf")
        self.assertIn("nameserver 10.99.0.5", self.run_line(sid, "PC2", "cat /etc/resolv.conf")["output"])
        self.assertIn("10.99.0.80", self.run_line(sid, "PC2", "nslookup intranet")["output"])
        self.assertIn("NXDOMAIN", self.run_line(sid, "PC2", "dig intranet")["output"])
        self.assertIn("10.99.0.80", self.run_line(sid, "PC2", "dig +short intranet.corp.local")["output"])
        self.assertIn("OK from INTRANET", self.run_line(sid, "PC2", "curl http://intranet")["output"])

    def test_show_logging_carries_the_real_clues(self):
        sid = str(uuid.uuid4())
        ne.get_state(sid, "net-ospf-timers-area")
        out = self.run_line(sid, "R2", "show logging")["output"]
        self.assertIn("mismatched hello parameters", out)
        self.assertIn("mismatch area ID", out)
        sid2 = str(uuid.uuid4())
        ne.get_state(sid2, "net-stp-bpdufilter-loop")
        self.assertIn("MACFLAP", self.run_line(sid2, "ACC1", "show logging")["output"])
        sid3 = str(uuid.uuid4())
        ne.get_state(sid3, "net-bgp-peering-down")
        self.run_line(sid3, "R1", "configure terminal")
        self.run_line(sid3, "R1", "router bgp 65001")
        self.run_line(sid3, "R1", "no neighbor 198.51.100.1 update-source")
        self.assertIn("BADAUTH", self.run_line(sid3, "ISP", "show logging")["output"])

    def test_scrollback_is_kept_per_device_and_clear_empties_it(self):
        sid = str(uuid.uuid4())
        ne.get_state(sid, "net-subnet-mask-gateway")
        self.run_line(sid, "PC-A", "ip addr")
        self.run_line(sid, "R1", "show ip route")
        st = ne.get_state(sid, "net-subnet-mask-gateway")
        self.assertEqual(len(st["scroll"]["PC-A"]), 1)
        self.assertEqual(len(st["scroll"]["R1"]), 1)
        self.run_line(sid, "PC-A", "clear")
        self.assertEqual(ne.get_state(sid, "net-subnet-mask-gateway")["scroll"]["PC-A"], [])
        self.assertFalse(ne.apply_action(sid, "cli", {"device": "NOPE", "line": "x"})["ok"])
