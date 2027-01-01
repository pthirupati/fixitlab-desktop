"""Server-hardware data-centre labs: each one is graded on the DCIM twin state, cannot be passed by a shortcut or by
another lab's fix, and every control its fix uses exists in the console UI."""

import pathlib
import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import datacenter_engine as dc
from apps.vmware_sim import datacenter_labs as dl

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "dc-labs-hw"}}
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"

PSU, DISK, NIC, FAN, DIMM, FW = ("dc-power-supply-replace", "dc-disk-replacement", "dc-failed-nic-reseat",
                                 "dc-fan-thermal-replace", "dc-dimm-ecc-replace", "dc-bios-bmc-reflash")
SLUGS = [PSU, DISK, NIC, FAN, DIMM, FW]

WEB2, WEB1, DB, APP, EDGE = "srv-r01-u14", "srv-r01-u12", "srv-r02-u10", "srv-r05-u10", "srv-r06-u08"


def svc(asset, op, **extra):
    return ("service_mode_action", {"asset_id": asset, "op": op, **extra})


# The documented fix for each lab, as engine actions in the order a technician would do them.
FIX = {
    PSU: [svc(WEB2, "extend_rails"), svc(WEB2, "open_cover"), svc(WEB2, "hotswap_psu", psu_id="PSU1"),
          svc(WEB2, "close_cover"), svc(WEB2, "retract_rails"), ("bmc_power", {"asset_id": WEB2, "mode": "on"})],
    DISK: [("raid_assign_hotspare", {"asset_id": DB, "disk_id": "PD5"}), ("raid_rebuild", {"asset_id": DB, "vd_id": "VD1"}),
           ("live_tick", {}), ("live_tick", {}), ("live_tick", {}), ("live_tick", {}), ("live_tick", {}), ("live_tick", {}),
           ("raid_assign_hotspare", {"asset_id": DB, "disk_id": "PD6"})],
    NIC: [("plug_cable", {"asset_id": WEB1, "cable_id": "NIC1-rear"}), ("plug_cable", {"asset_id": WEB1, "cable_id": "FC0"}),
          ("net_ping", {"host": "esxi-01"})],
    FAN: [("bmc_run_diagnostics", {"asset_id": APP, "suite": "Memory"}), ("replace_fan", {"asset_id": APP})],
    DIMM: [("bmc_power", {"asset_id": DB, "mode": "off"}), svc(DB, "extend_rails"), svc(DB, "open_cover"),
           ("replace_dimm_slot", {"asset_id": DB, "slot_id": "C2"}), svc(DB, "close_cover"), svc(DB, "retract_rails"),
           ("bmc_power", {"asset_id": DB, "mode": "on"}), ("bios_run_post", {"asset_id": DB})],
    FW: [("bmc_flash_target", {"asset_id": EDGE, "target": "BMC", "version": "next"}),
         ("bios_flash", {"asset_id": EDGE, "version": "2.14.0"}), ("bios_run_post", {"asset_id": EDGE})],
}
# A server that is not part of any lab's fault, used for the collateral-damage check.
BYSTANDER = {PSU: "srv-r02-u10", DISK: "srv-r05-u10", NIC: "srv-r02-u10", FAN: "srv-r02-u10", DIMM: "srv-r05-u10", FW: "srv-r02-u10"}


@override_settings(CACHES=LOCMEM_CACHE)
class HwLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        dc.get_state(sid, slug)
        return sid

    def act(self, sid, action, payload=None, ok=True):
        res = dc.apply_action(sid, action, payload or {})
        if ok:
            self.assertTrue(res.get("ok"), f"{action} {payload} failed: {res}")
        return res

    def run_steps(self, sid, steps):
        for action, payload in steps:
            self.act(sid, action, payload)

    def tasks(self, sid, slug):
        return dc.lab_task_results(sid, slug)

    def done(self, sid, slug):
        return [t["done"] for t in self.tasks(sid, slug)]

    # (a) untouched
    def test_untouched_fails_with_reason(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                ok, why = dc.validate_datacenter_lab(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why)
                done = self.done(sid, slug)
                self.assertGreaterEqual(len(done), 3)
                self.assertFalse(done[-1])
                self.assertFalse(all(done))

    def test_registered_with_constraint_and_limitations(self):
        for slug in SLUGS:
            lab = dl.LABS[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["constraints"], slug)
            self.assertTrue(lab["limitations"], slug)

    # (b) the documented fix passes, and nothing but the full fix does (c)
    def test_documented_fix_passes_and_no_prefix_does(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                steps = FIX[slug]
                for i, (action, payload) in enumerate(steps):
                    self.assertFalse(dc.validate_datacenter_lab(sid, slug)[0], f"passed before step {i}")
                    self.act(sid, action, payload)
                ok, why = dc.validate_datacenter_lab(sid, slug)
                self.assertTrue(ok, why)
                self.assertTrue(all(self.done(sid, slug)))

    # (d)
    def test_one_click_tools_refused(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                self.assertFalse(self.act(sid, "clear_failure", {}, ok=False)["ok"])
                self.assertFalse(self.act(sid, "inject_failure", {"preset": "psu_failure"}, ok=False)["ok"])
                self.assertFalse(dc.validate_datacenter_lab(sid, slug)[0])

    # (e) collateral damage fails the constraint even after the full fix
    def test_powering_off_another_server_fails(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                self.run_steps(sid, FIX[slug])
                self.assertTrue(dc.validate_datacenter_lab(sid, slug)[0])
                self.act(sid, "bmc_power", {"asset_id": BYSTANDER[slug], "mode": "off"})
                ok, why = dc.validate_datacenter_lab(sid, slug)
                self.assertFalse(ok)
                self.assertIn("powered down", why)

    # (f) no other lab's fix passes this lab
    def test_other_labs_fixes_do_not_pass(self):
        for slug in SLUGS:
            for other in SLUGS:
                if other == slug:
                    continue
                with self.subTest(lab=slug, fix_of=other):
                    sid = self.start(slug)
                    for action, payload in FIX[other]:
                        self.act(sid, action, payload, ok=False)
                    self.assertFalse(dc.validate_datacenter_lab(sid, slug)[0])

    # (g) every control a fix needs is wired in the console
    def test_every_used_action_has_a_ui_caller(self):
        api = (FRONTEND / "api" / "datacenter.js").read_text()
        ui = "".join(p.read_text() for p in (FRONTEND / "components" / "datacenter").glob("*.jsx"))
        by_action = {act: m for m, _args, act in re.findall(r"(\w+)\(([^)]*)\) \{\s*return datacenterApi\.action\(sessionId, '(\w+)'", api)}
        by_action["replace_fan"] = "replaceComponent"
        used = {a for steps in FIX.values() for a, _ in steps}
        ops = {p["op"] for steps in FIX.values() for a, p in steps if a == "service_mode_action"}
        panel = (FRONTEND / "components" / "datacenter" / "ServerTwinPanels.jsx").read_text()
        for action in sorted(used):
            self.assertIn(action, by_action, f"no datacenterApi method for {action}")
            self.assertIn(f"datacenterApi.{by_action[action]}(", ui, f"{action} has no caller in the UI")
        for op in sorted(ops):
            self.assertIn(f"'{op}'", panel, f"service op {op} has no button")

    # shortcuts and per-task behaviour -------------------------------------------------
    def test_disk_replace_shortcut_and_resurrect_do_not_pass(self):
        sid = self.start(DISK)
        self.act(sid, "replace_disk", {"asset_id": DB})  # drawer shortcut: heals the pill, not the array
        self.assertFalse(self.done(sid, DISK)[1])
        self.assertFalse(dc.validate_datacenter_lab(sid, DISK)[0])
        # rebuilding with no hot spare resurrects the failed member in the model; the lab must not accept that
        sid = self.start(DISK)
        self.act(sid, "raid_rebuild", {"asset_id": DB, "vd_id": "VD1"})
        for _ in range(8):
            self.act(sid, "raid_advance_rebuild", {"asset_id": DB})
        self.assertFalse(dc.validate_datacenter_lab(sid, DISK)[0])

    def test_disk_tasks_flip_in_order_and_raid_story(self):
        sid = self.start(DISK)
        srv = dl.server(dc._load(sid)["state"], DB)
        self.assertEqual([v["status"] for v in srv["raid"]["virtual_disks"]], ["optimal", "degraded"])
        self.act(sid, "raid_assign_hotspare", {"asset_id": DB, "disk_id": "PD5"})
        self.assertEqual(self.done(sid, DISK), [True, False, False, False])
        self.act(sid, "raid_rebuild", {"asset_id": DB, "vd_id": "VD1"})
        self.assertEqual(self.done(sid, DISK), [True, True, False, False])
        for _ in range(8):
            self.act(sid, "raid_advance_rebuild", {"asset_id": DB})
        self.assertEqual(self.done(sid, DISK), [True, True, True, False])
        self.act(sid, "raid_assign_hotspare", {"asset_id": DB, "disk_id": "PD6"})
        self.assertTrue(dc.validate_datacenter_lab(sid, DISK)[0])

    def test_disk_power_cycle_or_delete_vd_fails_constraint(self):
        sid = self.start(DISK)
        self.run_steps(sid, FIX[DISK])
        self.assertTrue(dc.validate_datacenter_lab(sid, DISK)[0])
        self.act(sid, "power_cycle", {"asset_id": DB})
        self.assertIn("power-cycled", dc.validate_datacenter_lab(sid, DISK)[1])
        sid = self.start(DISK)
        self.act(sid, "raid_delete_vd", {"asset_id": DB, "vd_id": "VD0"})
        self.run_steps(sid, FIX[DISK])
        self.assertFalse(dc.validate_datacenter_lab(sid, DISK)[0])

    def test_nic_tasks_flip_independently(self):
        sid = self.start(NIC)
        self.act(sid, "plug_cable", {"asset_id": WEB1, "cable_id": "NIC1-rear"})
        self.assertEqual(self.done(sid, NIC), [True, False, False])
        out = self.act(sid, "net_ping", {"host": "esxi-01"})["output"]
        self.assertIn("0% packet loss", "\n".join(out))  # Ethernet is back, so the ping answers...
        self.assertFalse(self.done(sid, NIC)[2])  # ...but the verify task also wants the loose FC0 cable seated

    def test_nic_ping_fails_before_fix_and_reboot_is_flagged(self):
        sid = self.start(NIC)
        out = self.act(sid, "net_ping", {"host": "esxi-01"})["output"]
        self.assertIn("100% packet loss", "\n".join(out))
        self.act(sid, "bmc_power", {"asset_id": WEB1, "mode": "cycle"})
        self.run_steps(sid, FIX[NIC])
        ok, why = dc.validate_datacenter_lab(sid, NIC)
        self.assertFalse(ok)
        self.assertIn("power-cycled", why)

    def test_nic_reseat_cable_button_path(self):
        sid = self.start(NIC)
        self.act(sid, "reseat_cable", {"asset_id": WEB1})
        self.act(sid, "reseat_cable", {"asset_id": WEB1})
        self.act(sid, "net_ping", {"host": "10.20.1.12"})
        self.assertTrue(dc.validate_datacenter_lab(sid, NIC)[0])

    def test_nic_other_server_cable_pulled_fails(self):
        sid = self.start(NIC)
        self.act(sid, "unplug_cable", {"asset_id": DB, "cable_id": "FC0"})
        self.run_steps(sid, FIX[NIC])
        self.assertFalse(dc.validate_datacenter_lab(sid, NIC)[0])

    def test_fan_thermals_follow_the_fans(self):
        sid = self.start(FAN)
        sensors = dl.server(dc._load(sid)["state"], APP)["bmc"]["sensors"]
        self.assertGreaterEqual(sensors["cpu1_c"], 78)
        self.act(sid, "live_tick")  # the scrape must not hide the fault
        sensors = dl.server(dc._load(sid)["state"], APP)["bmc"]["sensors"]
        self.assertGreaterEqual(sensors["cpu1_c"], 70)
        self.assertGreaterEqual(sensors["exhaust_c"], 42)
        self.act(sid, "bmc_run_diagnostics", {"asset_id": APP, "suite": "Memory"})
        self.assertEqual(self.done(sid, FAN), [True, False, False])
        self.act(sid, "replace_fan", {"asset_id": APP})
        self.assertEqual(self.done(sid, FAN), [True, True, True])
        self.act(sid, "live_tick")
        self.assertTrue(dc.validate_datacenter_lab(sid, FAN)[0])

    def test_fan_server_shutdown_fails(self):
        sid = self.start(FAN)
        self.act(sid, "bmc_power", {"asset_id": APP, "mode": "off"})
        self.run_steps(sid, FIX[FAN])
        self.assertFalse(dc.validate_datacenter_lab(sid, FAN)[0])

    def test_dimm_not_hot_swappable_and_reseat_is_not_a_fix(self):
        sid = self.start(DIMM)
        res = self.act(sid, "replace_dimm_slot", {"asset_id": DB, "slot_id": "C2"}, ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("hot-swappable", res["error"])
        self.act(sid, "bmc_power", {"asset_id": DB, "mode": "off"})
        res = self.act(sid, "replace_dimm_slot", {"asset_id": DB, "slot_id": "C2"}, ok=False)
        self.assertIn("cover", res["error"])
        # reseating clears the counter in the model but is not a module replacement
        self.act(sid, "toggle_chassis_cover", {"asset_id": DB})
        self.act(sid, "motherboard_ops", {"asset_id": DB, "op": "reseat_dimm", "slot_id": "C2"})
        self.act(sid, "motherboard_ops", {"asset_id": DB, "op": "reseat_dimm", "slot_id": "C2"})
        self.assertFalse(self.done(sid, DIMM)[0])
        # the drawer's Replace DIMM button does not touch the slot either
        self.act(sid, "replace_dimm", {"asset_id": DB})
        self.assertFalse(self.done(sid, DIMM)[0])

    def test_dimm_tasks_flip_in_order(self):
        sid = self.start(DIMM)
        self.run_steps(sid, FIX[DIMM][:4])
        self.assertEqual(self.done(sid, DIMM), [True, False, False])
        self.run_steps(sid, FIX[DIMM][4:6])
        self.assertEqual(self.done(sid, DIMM), [True, True, False])
        self.run_steps(sid, FIX[DIMM][6:7])
        self.assertEqual(self.done(sid, DIMM), [True, True, False])  # powered on but POST not run
        self.run_steps(sid, FIX[DIMM][7:])
        self.assertTrue(dc.validate_datacenter_lab(sid, DIMM)[0])

    def test_dimm_pulling_another_module_fails(self):
        sid = self.start(DIMM)
        self.act(sid, "bmc_power", {"asset_id": DB, "mode": "off"})
        self.act(sid, "toggle_chassis_cover", {"asset_id": DB})
        self.act(sid, "motherboard_ops", {"asset_id": DB, "op": "reseat_dimm", "slot_id": "D1"})  # leaves D1 unlocked
        self.run_steps(sid, FIX[DIMM][3:])
        ok, why = dc.validate_datacenter_lab(sid, DIMM)
        self.assertFalse(ok)
        self.assertIn("D1", why)

    def test_cover_toggle_stays_closed(self):
        sid = self.start(DIMM)
        self.act(sid, "service_mode_action", {"asset_id": DB, "op": "open_cover"})
        self.act(sid, "toggle_chassis_cover", {"asset_id": DB})
        srv = dc.get_state(sid, DIMM)["state"]["servers"]
        srv = next(s for s in srv if s["id"] == DB)
        self.assertFalse(srv["motherboard"]["cover_open"])
        self.assertFalse(srv["service_mode"]["cover_open"])

    def test_firmware_shortcuts_do_not_pass(self):
        sid = self.start(FW)
        self.act(sid, "bios_cmos_reset", {"asset_id": EDGE})
        self.act(sid, "update_firmware", {"asset_id": EDGE, "version": "2.14.0"})
        self.assertFalse(self.done(sid, FW)[1])
        self.run_steps(sid, FIX[FW])
        ok, why = dc.validate_datacenter_lab(sid, FW)
        self.assertFalse(ok)
        self.assertIn("CMOS", why)

    def test_firmware_post_stops_in_recovery_until_reflash(self):
        sid = self.start(FW)
        out = self.act(sid, "bios_run_post", {"asset_id": EDGE})
        self.assertEqual(out["bios"]["post_state"], "setup")
        self.assertEqual(self.done(sid, FW), [False, False, False])
        self.act(sid, "bmc_flash_target", {"asset_id": EDGE, "target": "BMC", "version": "next"})
        self.assertEqual(self.done(sid, FW), [True, False, False])
        self.act(sid, "bios_flash", {"asset_id": EDGE, "version": "2.14.0"})
        self.assertEqual(self.done(sid, FW), [True, True, False])
        self.act(sid, "bios_run_post", {"asset_id": EDGE})
        self.assertTrue(dc.validate_datacenter_lab(sid, FW)[0])

    def test_psu_chassis_closed_depends_on_swap(self):
        sid = self.start(PSU)
        self.act(sid, "bmc_power", {"asset_id": WEB2, "mode": "on"})  # powering on a server with a dead PSU does not pass
        self.assertFalse(dc.validate_datacenter_lab(sid, PSU)[0])
        self.assertEqual(self.done(sid, PSU), [False, False, True])
        # ...but the dependent task refuses to count until the supply is swapped
        self.assertIn("swap", self.tasks(sid, PSU)[1]["detail"])

    def test_console_runs_the_live_scrape_in_graded_labs(self):
        # RAID rebuilds and thermal recovery advance on live_tick; it must not depend on visiting the NOC panel.
        sim = (FRONTEND / "components" / "datacenter" / "DatacenterSimulator.jsx").read_text()
        self.assertRegex(sim, r"gradedLab[\s\S]{0,300}setInterval\([\s\S]{0,80}onLiveTick\(\)")
