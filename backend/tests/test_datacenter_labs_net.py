"""Graded network / optical / provisioning data-centre labs (apps/vmware_sim/datacenter_labs_net.py).

Each lab is driven through the engine's own `apply_action`, exactly as the console does, and graded through
`validate_datacenter_lab`. No lab may pass untouched, partially, through a shortcut tool, or by another lab's fix.
"""

import pathlib
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import datacenter_engine as dc
from apps.vmware_sim import datacenter_labs as dl

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "dc-labs-net"}}
REPO = pathlib.Path(__file__).resolve().parents[2]

TOR, CORE, AGG, IB = "sw-tor-01", "sw-core-01", "sw-agg-01", "sw-ib-01"


def cli(switch, command):
    return ("switch_cli", {"switch_id": switch, "command": command})


FIXES = {
    "dc-net-tor-uplink-down": [
        ("net_traceroute", {"dest": "10.20.2.10"}),
        cli(TOR, "show interfaces"),
        cli(TOR, "interface Ethernet1"),
        cli(TOR, "no shutdown"),
        ("net_ping", {"host": "10.20.2.10"}),
    ],
    "dc-net-fibre-trunk-cut": [
        ("net_traceroute", {"dest": "10.30.3.8"}),
        ("optical_ops", {"op": "otdr", "trunk_id": "TRK-MPO-03"}),
        ("optical_ops", {"op": "repair_fiber", "trunk_id": "TRK-MPO-03"}),
        cli(IB, "interface Ethernet2"),
        cli(IB, "no shutdown"),
        ("optical_ops", {"op": "otdr", "trunk_id": "TRK-MPO-03"}),
        ("net_ping", {"host": "10.30.3.8"}),
    ],
    "dc-net-vlan-isolation": [
        cli(CORE, "show interfaces"),
        cli(TOR, "show interfaces"),
        cli(CORE, "interface Ethernet1"),
        cli(CORE, "switchport access vlan 10"),
        cli(TOR, "interface Ethernet2"),
        cli(TOR, "switchport access vlan 20"),
        ("net_ping", {"host": "web-prod-01"}),
        ("net_ping", {"host": "db-prod-01"}),
    ],
    "dc-net-bgp-transit-down": [
        ("net_traceroute", {"dest": "10.99.0.10"}),
        cli(AGG, "show ip bgp summary"),
        cli(AGG, "show interfaces"),
        cli(AGG, "interface Ethernet2"),
        cli(AGG, "no shutdown"),
        ("net_fix_protocol", {"protocol": "bgp"}),
        ("net_ping", {"host": "10.99.0.10"}),
    ],
    "dc-net-pxe-bare-metal-provision": [
        ("pxe_maas_ops", {"op": "pxe_boot", "machine_id": "srv-r06-u08"}),  # fails: DHCP is down
        ("pxe_maas_ops", {"op": "fix_dhcp"}),
        ("pxe_maas_ops", {"op": "pxe_boot", "machine_id": "srv-r06-u08"}),
        ("pxe_maas_ops", {"op": "enlist", "machine_id": "srv-r06-u08"}),
        ("pxe_maas_ops", {"op": "commission", "machine_id": "srv-r06-u08"}),
        ("pxe_maas_ops", {"op": "deploy", "machine_id": "srv-r06-u08", "image": "ubuntu/22.04"}),
    ],
    "dc-net-storage-path-down": [
        ("net_traceroute", {"dest": "10.20.4.6"}),
        cli(CORE, "show interfaces"),
        cli(CORE, "interface Ethernet5"),
        cli(CORE, "no shutdown"),
        ("storage_ops", {"asset_id": "srv-r04-u06", "op": "map_lun", "lun_id": "LUN20"}),
        ("net_iperf", {"src": "srv-r01-u12", "dst": "srv-r04-u06"}),
    ],
}
SLUGS = list(FIXES)

# One collateral-damage action per lab, applied after the full fix.
COLLATERAL = {
    "dc-net-tor-uplink-down": ("core-sw-01 port 2", [cli(CORE, "interface Ethernet2"), cli(CORE, "shutdown")]),
    "dc-net-fibre-trunk-cut": ("TRK-MPO-02", [("optical_ops", {"op": "cut_fiber", "trunk_id": "TRK-MPO-02"})]),
    "dc-net-vlan-isolation": ("core-sw-01 port 2", [cli(CORE, "interface Ethernet2"), cli(CORE, "shutdown")]),
    "dc-net-bgp-transit-down": ("core-sw-01 port 5", [cli(CORE, "interface Ethernet5"), cli(CORE, "shutdown")]),
    "dc-net-pxe-bare-metal-provision": ("srv-r05-u10", [("pxe_maas_ops", {"op": "release", "machine_id": "srv-r05-u10"})]),
    "dc-net-storage-path-down": ("storage", [("storage_ops", {"asset_id": "srv-r04-u06", "op": "set_mode", "mode": "raid"})]),
}


@override_settings(CACHES=LOCMEM_CACHE)
class NetLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def new(self, slug):
        sid = str(uuid.uuid4())
        dc.get_state(sid, slug)
        return sid

    def act(self, sid, step, must_ok=True):
        action, payload = step
        res = dc.apply_action(sid, action, payload)
        if must_ok:
            self.assertTrue(res.get("ok"), f"{action} {payload} failed: {res}")
        return res

    def run_steps(self, sid, steps, must_ok=True):
        for step in steps:
            self.act(sid, step, must_ok)

    def done(self, sid, slug):
        return {t["id"]: t["done"] for t in dc.lab_task_results(sid, slug)}

    def validate(self, sid, slug):
        return dc.validate_datacenter_lab(sid, slug)

    # (a) untouched
    def test_untouched_labs_fail_with_a_reason(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.new(slug)
                ok, why = self.validate(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why)
                tasks = dc.lab_task_results(sid, slug)
                self.assertGreaterEqual(len(tasks), 3)
                self.assertFalse(tasks[-1]["done"])
                self.assertEqual(sum(t["done"] for t in tasks), 0, "no task may be vacuously true at start")

    # (b) documented fix passes
    def test_documented_fix_passes(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.new(slug)
                self.run_steps(sid, FIXES[slug], must_ok=False)  # the PXE lab's first attempt is meant to fail
                ok, why = self.validate(sid, slug)
                self.assertTrue(ok, why)

    def test_pxe_first_attempt_fails_without_booting_the_machine(self):
        slug = "dc-net-pxe-bare-metal-provision"
        sid = self.new(slug)
        res = self.act(sid, FIXES[slug][0], must_ok=False)
        self.assertFalse(res["ok"])
        machine = next(m for m in dc.get_state(sid)["state"]["pxe_maas"]["machines"] if m["id"] == "srv-r06-u08")
        self.assertFalse(machine.get("pxe_boot_ok"))
        self.assertTrue(self.done(sid, slug)["reproduce"])
        self.assertFalse(self.done(sid, slug)["pxe"])

    # (c) partial fixes never pass
    def test_every_prefix_of_the_fix_fails(self):
        for slug in SLUGS:
            steps = FIXES[slug]
            for k in range(len(steps)):
                with self.subTest(slug=slug, steps=k):
                    sid = self.new(slug)
                    self.run_steps(sid, steps[:k], must_ok=False)
                    self.assertFalse(self.validate(sid, slug)[0])

    def test_tasks_flip_independently(self):
        # VLAN lab: each port fix flips only its own task
        slug = "dc-net-vlan-isolation"
        sid = self.new(slug)
        self.run_steps(sid, [cli(CORE, "interface Ethernet1"), cli(CORE, "switchport access vlan 10")])
        d = self.done(sid, slug)
        self.assertTrue(d["web"])
        self.assertFalse(d["db"])
        self.assertFalse(d["proof"])
        # BGP lab: Restore BGP alone does not satisfy the bgp task while the link is still down
        slug = "dc-net-bgp-transit-down"
        sid = self.new(slug)
        self.act(sid, ("net_fix_protocol", {"protocol": "bgp"}))
        d = self.done(sid, slug)
        self.assertFalse(d["link"])
        self.assertFalse(d["bgp"])
        self.run_steps(sid, [cli(AGG, "interface Ethernet2"), cli(AGG, "no shutdown")])
        d = self.done(sid, slug)
        self.assertTrue(d["link"])
        self.assertTrue(d["bgp"])
        self.assertFalse(d["proof"])
        # storage lab: link and LUN are independent
        slug = "dc-net-storage-path-down"
        sid = self.new(slug)
        self.act(sid, ("storage_ops", {"asset_id": "srv-r04-u06", "op": "map_lun", "lun_id": "LUN20"}))
        d = self.done(sid, slug)
        self.assertTrue(d["lun"])
        self.assertFalse(d["link"])

    def test_diagnosis_must_be_recorded_before_the_task_counts(self):
        slug = "dc-net-tor-uplink-down"
        sid = self.new(slug)
        self.run_steps(sid, [cli(TOR, "interface Ethernet1"), cli(TOR, "no shutdown")])
        d = self.done(sid, slug)
        self.assertTrue(d["uplink"])
        self.assertFalse(d["diagnose"], "looking after the fix does not show the fault")
        self.assertFalse(d["proof"], "reachability needs a recorded ping")
        self.assertFalse(self.validate(sid, slug)[0])

    def test_wrong_fix_does_not_repair_a_fibre_fault(self):
        # bringing the port up without repairing the trunk leaves the path dead
        slug = "dc-net-fibre-trunk-cut"
        sid = self.new(slug)
        self.run_steps(sid, [cli(IB, "interface Ethernet2"), cli(IB, "no shutdown")])
        res = self.act(sid, ("net_ping", {"host": "10.30.3.8"}))
        self.assertIn("100% packet loss", "\n".join(res["output"]))
        self.assertTrue(self.done(sid, slug)["relink"])
        self.assertFalse(self.done(sid, slug)["splice"])

    def test_restore_vlan_button_does_not_fix_wrong_vlans(self):
        slug = "dc-net-vlan-isolation"
        sid = self.new(slug)
        self.act(sid, ("net_fix_protocol", {"protocol": "vlan"}))
        d = self.done(sid, slug)
        self.assertFalse(d["web"])
        self.assertFalse(d["db"])

    # (d) shortcut tools are refused
    def test_clear_and_inject_failure_are_refused(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.new(slug)
                for action in ("clear_failure", "inject_failure"):
                    res = dc.apply_action(sid, action, {"preset": "psu_fail"})
                    self.assertFalse(res.get("ok"), action)
                self.assertFalse(self.validate(sid, slug)[0])

    # (e) collateral damage
    def test_collateral_damage_fails_the_constraint(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.new(slug)
                self.run_steps(sid, FIXES[slug], must_ok=False)
                self.assertTrue(self.validate(sid, slug)[0], self.validate(sid, slug)[1])
                _what, steps = COLLATERAL[slug]
                self.run_steps(sid, steps, must_ok=False)
                ok, why = self.validate(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why)

    def test_powering_down_another_server_fails_the_constraint(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.new(slug)
                self.run_steps(sid, FIXES[slug], must_ok=False)
                self.act(sid, ("bmc_power", {"asset_id": "srv-r05-u10", "mode": "off"}))
                ok, why = self.validate(sid, slug)
                self.assertFalse(ok)
                self.assertIn("powered down", why)

    # (f) no other lab's fix passes this lab
    def test_other_labs_fixes_do_not_pass(self):
        for slug in SLUGS:
            for other in SLUGS:
                if other == slug:
                    continue
                with self.subTest(slug=slug, other=other):
                    sid = self.new(slug)
                    self.run_steps(sid, FIXES[other], must_ok=False)
                    self.assertFalse(self.validate(sid, slug)[0])

    # (g) every control a fix uses exists in the UI
    def test_every_control_has_a_frontend_caller(self):
        src = REPO / "frontend" / "src"
        api = (src / "api" / "datacenter.js").read_text()
        panels = "".join(p.read_text() for p in (src / "components" / "datacenter").glob("*.jsx"))
        actions = {a for slug in SLUGS for a, _p in FIXES[slug]}
        for action in actions:
            self.assertIn(f"'{action}'", api, f"{action} has no datacenterApi method")
        for token in ("onCli(", "onPing?.(", "onTrace?.(", "onIperf?.('srv-r01-u12', 'srv-r04-u06')", "onFixProtocol?.(",
                      "'otdr'", "'repair_fiber'", "'fix_dhcp'", "'pxe_boot'", "'enlist'", "'commission'", "'deploy'", "'map_lun'",
                      "datacenterApi.storageOps", "datacenterApi.pxeMaasOps", "datacenterApi.opticalOps", "datacenterApi.switchCli",
                      "datacenterApi.netPing", "datacenterApi.netTraceroute", "datacenterApi.netIperf",
                      "datacenterApi.netFixProtocol"):
            self.assertIn(token, panels, f"no UI control for {token}")
        # the lab text names controls that exist
        self.assertIn("OTDR trace", panels)
        self.assertIn("Fix DHCP/TFTP", panels)
        self.assertIn("Restore ", panels)


@override_settings(CACHES=LOCMEM_CACHE)
class NetEngineTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_switch_cli_interface_context(self):
        sid = str(uuid.uuid4())
        dc.get_state(sid)
        # a vlan command without an interface no longer silently rewrites port 1
        res = dc.apply_action(sid, "switch_cli", {"switch_id": CORE, "command": "switchport access vlan 77"})
        self.assertIn("No interface selected", "\n".join(res["output"]))
        core = next(s for s in dc.get_state(sid)["state"]["network"]["switches"] if s["id"] == CORE)
        self.assertNotEqual(core["ports"][0]["vlan"], 77)
        dc.apply_action(sid, "switch_cli", {"switch_id": CORE, "command": "interface Ethernet2"})
        dc.apply_action(sid, "switch_cli", {"switch_id": CORE, "command": "switchport access vlan 77"})
        core = next(s for s in dc.get_state(sid)["state"]["network"]["switches"] if s["id"] == CORE)
        self.assertEqual(core["ports"][1]["vlan"], 77)
        bad = dc.apply_action(sid, "switch_cli", {"switch_id": CORE, "command": "interface Ethernet99"})
        self.assertIn("Invalid interface", "\n".join(bad["output"]))

    def test_otdr_locates_a_cut_and_reads_a_clean_span(self):
        sid = str(uuid.uuid4())
        dc.get_state(sid)
        dc.apply_action(sid, "optical_ops", {"op": "cut_fiber", "trunk_id": "TRK-MPO-01"})
        res = dc.apply_action(sid, "optical_ops", {"op": "otdr", "trunk_id": "TRK-MPO-01"})
        self.assertIn("break", res["message"])
        dc.apply_action(sid, "optical_ops", {"op": "repair_fiber", "trunk_id": "TRK-MPO-01"})
        res = dc.apply_action(sid, "optical_ops", {"op": "otdr", "trunk_id": "TRK-MPO-01"})
        self.assertIn("clean", res["message"])
        self.assertFalse(dc.apply_action(sid, "optical_ops", {"op": "otdr", "trunk_id": "NOPE"})["ok"])

    def test_ungraded_ping_keeps_legacy_behaviour(self):
        sid = str(uuid.uuid4())
        dc.get_state(sid)
        res = dc.apply_action(sid, "net_ping", {"host": "10.0.0.1"})
        self.assertIn("0% packet loss", "\n".join(res["output"]))

    def test_registry_lists_six_labs_with_constraints_and_limitations(self):
        dl._load_families()
        for slug in SLUGS:
            lab = dl.LABS[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3)
            self.assertTrue(lab["constraints"])
            self.assertTrue(lab["limitations"])
