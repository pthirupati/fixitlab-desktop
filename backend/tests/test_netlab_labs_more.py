"""Networking curriculum extension (families C-F, 36 labs): each lab fails untouched with a reason, the documented fix passes, every
indispensable fix line really is indispensable, no other lab's fix passes it, workarounds are caught by a constraint, and the
scenario files match the registry. The fix tables live in `netlab_fixtures`."""

import pathlib
import uuid

import yaml
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import netlab_engine as ne
from apps.vmware_sim import netlab_labs as nl
from apps.vmware_sim.practice_net_map import MAP as COMPOSED
from tests.netlab_fixtures import FIX, NECESSARY, SHORTCUT_ON_TOP

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "netlab-labs-more"}}
ROOT = pathlib.Path(__file__).resolve().parents[2]
SCEN = ROOT / "scenarios" / "networking"
SLUGS = sorted(FIX)


@override_settings(CACHES=LOCMEM)
class NetlabMoreLabTests(SimpleTestCase):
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

    # -- registry --------------------------------------------------------------------
    def test_every_fix_table_entry_is_a_registered_lab_with_tasks_constraints_limits(self):
        nl.LABS._load()
        self.assertEqual(len(SLUGS), 36)
        for slug in SLUGS:
            lab = nl.LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["limitations"] and lab["constraints"], slug)
            self.assertIn(slug, NECESSARY)
        self.assertEqual(len(set(nl.LABS.labs) - set(COMPOSED)), 13 + 36)

    # -- grading --------------------------------------------------------------------
    def test_untouched_fails_with_a_reason_and_the_last_task_is_not_done(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                ok, msg = ne.validate_netlab_lab(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(msg and msg != "NO_VALIDATION_SCRIPT")
                tasks = self.tasks(sid, slug)
                self.assertFalse(tasks[-1]["done"], slug)
                self.assertTrue(all(t["detail"] for t in tasks if not t["done"]), f"{slug}: a task that is not done gave no reason")

    def test_documented_fix_passes_and_every_task_is_done(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                self.do(sid, FIX[slug])
                ok, msg = ne.validate_netlab_lab(sid, slug)
                self.assertTrue(ok, f"{slug}: {msg}")
                tasks = self.tasks(sid, slug)
                self.assertTrue(all(t["done"] for t in tasks), [t for t in tasks if not t["done"]])
                self.assertTrue(ne.validate_netlab_task(sid, slug, tasks[-1]["id"])[0])

    def test_every_fix_line_that_is_necessary_really_is(self):
        for slug in SLUGS:
            for needle in NECESSARY[slug]:
                with self.subTest(slug=slug, left_out=needle):
                    dev_filter, exact = None, needle.startswith("=")
                    if exact:
                        needle = needle[1:]
                    if "::" in needle:
                        dev_filter, needle = needle.split("::", 1)
                    steps = [(d, ln) for d, ln in FIX[slug] if not ((ln == needle if exact else needle in ln) and (dev_filter is None or d == dev_filter))]
                    self.assertLess(len(steps), len(FIX[slug]), "needle matched nothing")
                    sid = self.start(slug)
                    self.do(sid, steps, strict=False)
                    self.assertFalse(self.passes(sid, slug), f"{slug} passed without '{needle}'")

    def test_workarounds_on_top_of_the_full_fix_fail_the_lab(self):
        for slug, extra in SHORTCUT_ON_TOP.items():
            with self.subTest(slug=slug):
                sid = self.start(slug)
                self.do(sid, FIX[slug])
                self.assertTrue(self.passes(sid, slug), "the plain fix must pass first")
                self.do(sid, extra, strict=False)
                ok, msg = ne.validate_netlab_lab(sid, slug)
                self.assertFalse(ok, f"{slug}: the workaround was accepted")

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in SLUGS:
            devs_of = {}
            sid = self.start(slug)
            devs = set(ne._load(sid)["state"]["devices"])
            for other in SLUGS:
                if other == slug:
                    continue
                with self.subTest(lab=slug, other_fix=other):
                    steps = [(d, ln) for d, ln in FIX[other] if d in devs]
                    if not steps:
                        continue
                    sid = self.start(slug)
                    self.do(sid, steps, strict=False)
                    self.assertFalse(self.passes(sid, slug))
            del devs_of

    def test_graded_labs_refuse_one_click_shortcuts(self):
        sid = self.start("net-hsrp-vip-mismatch")
        for action in ("reset", "clear_failure", "inject_failure", "fix"):
            res = ne.apply_action(sid, action, {})
            self.assertFalse(res["ok"], action)
            self.assertIn("graded", res["error"])

    # -- lab-specific behaviour ---------------------------------------------------------
    def test_hsrp_priority_change_alone_does_not_take_the_active_role_without_preempt(self):
        sid = self.start("net-hsrp-preempt-track")
        self.do(sid, [("R1", "configure terminal"), ("R1", "interface gi0/0"), ("R1", "standby 1 priority 120"), ("R1", "end")])
        got = {t["id"]: t["done"] for t in self.tasks(sid, "net-hsrp-preempt-track")}
        self.assertFalse(got["active"], "HSRP is not pre-emptive by default: priority alone must not take the role")

    def test_ospf_dr_is_not_preemptive_until_the_process_is_cleared(self):
        sid = self.start("net-ospf-dr-priority")
        self.do(sid, [("R1", "configure terminal"), ("R1", "interface gi0/0"), ("R1", "ip ospf priority 255"), ("R1", "end")])
        got = {t["id"]: t["done"] for t in self.tasks(sid, "net-ospf-dr-priority")}
        self.assertFalse(got["dr"], "raising a priority must not move an elected DR")
        self.do(sid, [("R3", "configure terminal"), ("R3", "interface gi0/0"), ("R3", "ip ospf priority 0"), ("R3", "end"), ("R3", "clear ip ospf process")])
        got = {t["id"]: t["done"] for t in self.tasks(sid, "net-ospf-dr-priority")}
        self.assertTrue(got["prio"])
        self.assertFalse(got["dr"], "after R3 gives up the DR role the BDR (R2) becomes DR, not R1")
        self.do(sid, [("R2", "clear ip ospf process")])
        got = {t["id"]: t["done"] for t in self.tasks(sid, "net-ospf-dr-priority")}
        self.assertTrue(got["dr"])

    def test_vtp_recreating_vlans_while_the_bench_switch_is_still_a_server_is_overwritten_later(self):
        sid = self.start("net-vtp-revision-wipe")
        self.do(sid, [("DS1", "configure terminal"), ("DS1", "vlan 10"), ("DS1", "name USERS"), ("DS1", "exit"), ("DS1", "vlan 20"), ("DS1", "name VOICE"), ("DS1", "exit"),
                      ("DS1", "vlan 30"), ("DS1", "name GUEST"), ("DS1", "exit"), ("DS1", "end")])
        got = {t["id"]: t["done"] for t in self.tasks(sid, "net-vtp-revision-wipe")}
        self.assertTrue(got["vlans"])
        self.assertFalse(got["isolate"], "the lab switch is still a VTP server in the production domain")
        # the lab switch (now holding a copy of the production database, same revision) deletes VLANs: its revision overtakes DS1's and everything is wiped again
        steps = [("LAB-SW", "configure terminal"), ("LAB-SW", "no vlan 10"), ("LAB-SW", "no vlan 20"), ("LAB-SW", "no vlan 30"), ("LAB-SW", "end")]
        self.do(sid, steps)
        got = {t["id"]: t["done"] for t in self.tasks(sid, "net-vtp-revision-wipe")}
        self.assertFalse(got["vlans"], "a higher revision on the bench switch wipes the production VLANs again")

    def test_vtp_client_refuses_vlan_creation(self):
        sid = self.start("net-vtp-domain-mismatch")
        res = ne.apply_action(sid, "cli", {"device": "ACC3", "line": "configure terminal"})
        res = ne.apply_action(sid, "cli", {"device": "ACC3", "line": "vlan 10"})
        self.assertFalse(res["accepted"])
        self.assertIn("CLIENT mode", res["output"])

    def test_snooping_without_trusting_the_uplink_drops_the_real_server_too(self):
        sid = self.start("net-dhcp-rogue-snooping")
        self.do(sid, [("SW1", "configure terminal"), ("SW1", "ip dhcp snooping"), ("SW1", "ip dhcp snooping vlan 10"), ("SW1", "end"),
                      ("PC1", "dhclient -r eth0")], strict=False)
        res = ne.apply_action(sid, "cli", {"device": "PC1", "line": "dhclient eth0"})
        self.assertIn("No DHCPOFFERS", res["output"])

    def test_gre_acl_that_permits_udp_500_does_not_pass_gre(self):
        sid = self.start("net-gre-tunnel-down")
        self.do(sid, [("R1", "configure terminal"), ("R1", "interface tunnel0"), ("R1", "tunnel destination 203.0.113.2"), ("R1", "end")])
        got = {t["id"]: t["done"] for t in self.tasks(sid, "net-gre-tunnel-down")}
        self.assertFalse(got["up"], "the branch WAN ACL still drops protocol 47")

    def test_unsaved_fix_does_not_survive_a_reload_but_the_saved_one_does(self):
        sid = self.start("net-reload-unsaved-config")
        self.do(sid, [x for x in FIX["net-reload-unsaved-config"] if "copy running-config" not in x[1]])
        got = {t["id"]: t["done"] for t in self.tasks(sid, "net-reload-unsaved-config")}
        self.assertTrue(got["route"] and got["printer"])
        self.assertFalse(got["saved"], "nothing was saved: a reload would lose both fixes")
        self.do(sid, [("BR", "copy running-config startup-config")])
        got = {t["id"]: t["done"] for t in self.tasks(sid, "net-reload-unsaved-config")}
        self.assertFalse(got["saved"], "ACC is still unsaved")

    # -- scenario files --------------------------------------------------------------------
    def test_every_new_lab_has_a_scenario_with_matching_guided_steps(self):
        nl.LABS._load()
        for slug in SLUGS:
            with self.subTest(slug=slug):
                d = yaml.safe_load((SCEN / slug / "scenario.yaml").read_text(encoding="utf-8"))
                self.assertEqual(d["slug"], slug)
                self.assertEqual(d["consoles"], ["netlab"])
                self.assertEqual(d["simulation_type"], "networking")
                self.assertEqual(d["technology"], "networking")
                self.assertGreaterEqual(len(d["objectives"]), 3)
                self.assertEqual(len(d["hints"]), 5)
                self.assertEqual([h["cost"] for h in d["hints"]], sorted(h["cost"] for h in d["hints"]))
                self.assertTrue(d["limitations"])
                self.assertEqual([s["task"] for s in d["guided_mode"]["steps"]], [t[0] for t in nl.LABS.labs[slug]["tasks"]])
                self.assertEqual(d["title"], nl.LABS.labs[slug]["title"])
                self.assertNotIn("is_active", d)
