"""Facility data-centre labs: each is solvable through the real engine, is not solvable by a shortcut, and every
control it needs has a caller in the console UI."""

import pathlib
import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import datacenter_engine as dc
from apps.vmware_sim import datacenter_labs as dl
from apps.vmware_sim.datacenter_ops_platform import build_dr_platform

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "dc-labs-facility"}}
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"

OVERLOAD, CRAC, SINGLE, HOTSPOT, OUTAGE, LEAK = (
    "dc-fac-pdu-overload-trip", "dc-fac-crac-chilled-water-loss", "dc-fac-single-corded-feed-loss",
    "dc-fac-hotspot-containment-gaps", "dc-fac-utility-loss-generator-ride", "dc-fac-underfloor-leak-response")
SLUGS = (OVERLOAD, CRAC, SINGLE, HOTSPOT, OUTAGE, LEAK)

_STEPS = build_dr_platform()["runbook_steps"][:5]
FIX = {
    OVERLOAD: [
        ("set_server_power_feeds", {"asset_id": "srv-r05-u16", "power_feeds": ["A", "B"]}),
        ("set_server_power_feeds", {"asset_id": "srv-r05-u10", "power_feeds": ["A", "B"]}),
        ("restore_pdu", {"pdu_id": "PDU-R05"}),
        ("bmc_power", {"asset_id": "srv-r05-u10", "mode": "on"}),
        ("bmc_power", {"asset_id": "srv-r05-u16", "mode": "on"}),
    ],
    CRAC: [
        ("campus_plant_ops", {"op": "start_chiller", "chiller_id": "CH-2"}),
        ("restore_crac", {"crac_id": "CRAC-1"}),
        ("restore_crac", {"crac_id": "CRAC-2"}),
        ("bmc_power", {"asset_id": "srv-r03-u08", "mode": "on"}),
    ],
    SINGLE: [
        ("restore_pdu", {"pdu_id": "PDU-R02"}),
        ("bmc_power", {"asset_id": "srv-r02-u10", "mode": "on"}),
        ("set_server_power_feeds", {"asset_id": "srv-r02-u10", "power_feeds": ["A", "B"]}),
    ],
    HOTSPOT: [
        ("containment_ops", {"op": "toggle_door", "aisle_id": "CA-A"}),
        ("containment_ops", {"op": "toggle_curtain", "aisle_id": "CA-A"}),
        *[("install_blanking", {"rack_id": "R03", "u": u}) for u in (11, 17, 22)],
        ("live_tick", {}),
    ],
    OUTAGE: [
        ("dr_ops", {"op": "start_generator"}),
        ("dr_ops", {"op": "restore_utility"}),
        *[("dr_ops", {"op": "complete_step", "step": s}) for s in _STEPS],
    ],
    LEAK: [
        ("liquid_cooling_ops", {"op": "start_cdu", "cdu_id": "CDU-2"}),
        ("liquid_cooling_ops", {"op": "stop_cdu", "cdu_id": "CDU-1"}),
        ("environmental_ops", {"op": "clear_leak"}),
        ("liquid_cooling_ops", {"op": "clear_leak"}),
    ],
}


@override_settings(CACHES=LOCMEM_CACHE)
class FacilityLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def _lab(self, slug):
        sid = f"fac-{uuid.uuid4()}"
        dc.get_state(sid, slug)
        return sid

    def _do(self, sid, action, payload=None):
        res = dc.apply_action(sid, action, payload or {})
        self.assertTrue(res.get("ok"), f"{action} {payload} failed: {res}")
        return res

    def _run(self, sid, steps):
        for action, payload in steps:
            self._do(sid, action, payload)

    def _tasks(self, sid, slug):
        return {t["id"]: t["done"] for t in dc.lab_task_results(sid, slug)}

    def _state(self, sid):
        return dc._load(sid)["state"]

    # (a) untouched
    def test_untouched_fails_with_a_reason_and_last_task_open(self):
        for slug in SLUGS:
            sid = self._lab(slug)
            ok, why = dc.validate_datacenter_lab(sid, slug)
            self.assertFalse(ok, slug)
            self.assertTrue(why, slug)
            tasks = dc.lab_task_results(sid, slug)
            self.assertGreaterEqual(len(tasks), 3, slug)
            self.assertFalse(tasks[-1]["done"], slug)
            self.assertFalse(tasks[0]["done"], slug)
            self.assertTrue(self._state(sid)["graded"])

    # (b) the documented fix
    def test_documented_fix_passes(self):
        for slug in SLUGS:
            sid = self._lab(slug)
            self._run(sid, FIX[slug])
            ok, why = dc.validate_datacenter_lab(sid, slug)
            self.assertTrue(ok, f"{slug}: {why}")
            self.assertTrue(all(self._tasks(sid, slug).values()), slug)

    # (c) partial fixes
    def test_partial_fixes_do_not_pass(self):
        for slug in SLUGS:
            for cut in range(len(FIX[slug])):
                sid = self._lab(slug)
                self._run(sid, FIX[slug][:cut])
                self.assertFalse(dc.validate_datacenter_lab(sid, slug)[0], f"{slug} after {cut} steps")

    def test_tasks_flip_independently_where_the_world_allows(self):
        sid = self._lab(HOTSPOT)
        self._do(sid, "containment_ops", {"op": "toggle_curtain", "aisle_id": "CA-A"})
        self.assertEqual(self._tasks(sid, HOTSPOT), {"doors": False, "curtains": True, "panels": False, "alarm": False})
        for u in (11, 17):
            self._do(sid, "install_blanking", {"rack_id": "R03", "u": u})
        self.assertFalse(self._tasks(sid, HOTSPOT)["panels"], "one gap left open")
        self._do(sid, "install_blanking", {"rack_id": "R03", "u": 22})
        self.assertTrue(self._tasks(sid, HOTSPOT)["panels"])
        sid = self._lab(CRAC)
        self._do(sid, "restore_crac", {"crac_id": "CRAC-1"})
        self._do(sid, "restore_crac", {"crac_id": "CRAC-2"})
        self.assertEqual(self._tasks(sid, CRAC), {"water": False, "cracs": False, "thermal": False, "gpu": False})
        self._do(sid, "campus_plant_ops", {"op": "start_chiller", "chiller_id": "CH-1"})
        self.assertEqual(self._tasks(sid, CRAC), {"water": True, "cracs": True, "thermal": True, "gpu": False})

    def test_overload_tripping_is_real(self):
        sid = self._lab(OVERLOAD)
        pdus = {p["id"]: p for p in self._state(sid)["power_chain"]["rack_pdus"]}
        self.assertEqual(pdus["PDU-R05"]["breaker"], "open")
        self.assertEqual(pdus["PDU-R05"]["trip_reason"], "overcurrent")
        # Closing it without fixing the cording and powering the servers back on trips it again.
        self._do(sid, "restore_pdu", {"pdu_id": "PDU-R05"})
        self._do(sid, "bmc_power", {"asset_id": "srv-r05-u10", "mode": "on"})
        self._do(sid, "bmc_power", {"asset_id": "srv-r05-u16", "mode": "on"})
        state = self._state(sid)
        pdu = next(p for p in state["power_chain"]["rack_pdus"] if p["id"] == "PDU-R05")
        self.assertEqual(pdu["breaker"], "open")
        self.assertFalse(dc.validate_datacenter_lab(sid, OVERLOAD)[0])
        # One server moved to B clears the trip but leaves feed A above the continuous limit when the GPU stays on A.
        sid = self._lab(OVERLOAD)
        self._do(sid, "set_server_power_feeds", {"asset_id": "srv-r05-u10", "power_feeds": ["B"]})
        self._run(sid, [("restore_pdu", {"pdu_id": "PDU-R05"}), ("bmc_power", {"asset_id": "srv-r05-u10", "mode": "on"}),
                        ("bmc_power", {"asset_id": "srv-r05-u16", "mode": "on"})])
        done = self._tasks(sid, OVERLOAD)
        self.assertTrue(done["cording"])
        self.assertFalse(done["margin"], "feed A at 5.4 kW is under the breaker but over the 80% continuous limit")

    def test_overload_alternative_valid_fix_passes(self):
        sid = self._lab(OVERLOAD)
        self._run(sid, [
            ("set_server_power_feeds", {"asset_id": "srv-r05-u16", "power_feeds": ["B"]}),
            ("restore_pdu", {"pdu_id": "PDU-R05"}),
            ("bmc_power", {"asset_id": "srv-r05-u10", "mode": "on"}),
            ("bmc_power", {"asset_id": "srv-r05-u16", "mode": "on"}),
        ])
        ok, why = dc.validate_datacenter_lab(sid, OVERLOAD)
        self.assertTrue(ok, why)

    def test_single_corded_server_is_graded_by_simulated_feed_loss(self):
        sid = self._lab(SINGLE)
        self.assertFalse(self._state(sid)["servers"][2]["power_state"] == "on")
        self._run(sid, FIX[SINGLE][:2])
        done = self._tasks(sid, SINGLE)
        self.assertEqual(done, {"feed": True, "up": True, "dual": False, "survive": False})
        # B-only is a single cord on a different feed: it still dies with that feed.
        self._do(sid, "set_server_power_feeds", {"asset_id": "srv-r02-u10", "power_feeds": ["B"]})
        self.assertFalse(self._tasks(sid, SINGLE)["dual"])
        self._do(sid, "set_server_power_feeds", {"asset_id": "srv-r02-u10", "power_feeds": ["A", "B"]})
        self.assertTrue(self._tasks(sid, SINGLE)["survive"])
        # The real engine agrees: tripping feed A now leaves the server running.
        self._do(sid, "trip_pdu_breaker", {"pdu_id": "PDU-R02"})
        self.assertEqual(next(s for s in self._state(sid)["servers"] if s["id"] == "srv-r02-u10")["power_state"], "on")

    def test_crac_needs_chilled_water_and_a_cool_hall(self):
        from apps.vmware_sim.datacenter_facility_ops import thermal_baseline
        sid = self._lab(CRAC)
        self.assertGreater(thermal_baseline(self._state(sid))["cold_aisle_c"], 35)
        self._run(sid, FIX[CRAC])
        state = self._state(sid)
        th = thermal_baseline(state)
        self.assertLessEqual(th["cold_aisle_c"], 27.0)
        tick = self._do(sid, "live_tick")
        cold = next(s for s in tick["environmental"]["sensors"] if s["id"] == "ENV-IN-A")
        self.assertLessEqual(cold["temp_c"], 27.0)
        self.assertEqual(cold["status"], "ok")
        # Powering the GPU node first with only one CRAC back leaves a capacity deficit.
        sid = self._lab(CRAC)
        self._run(sid, [("campus_plant_ops", {"op": "start_chiller", "chiller_id": "CH-2"}),
                        ("restore_crac", {"crac_id": "CRAC-1"}), ("bmc_power", {"asset_id": "srv-r03-u08", "mode": "on"})])
        done = self._tasks(sid, CRAC)
        self.assertTrue(done["water"])
        self.assertFalse(done["cracs"] or done["thermal"] or done["gpu"])

    def test_hotspot_grades_causes_not_the_compliance_percentage(self):
        sid = self._lab(HOTSPOT)
        self._do(sid, "containment_ops", {"op": "set_blanking_pct", "pct": 100})
        self._do(sid, "environmental_ops", {"op": "normalize"})
        self.assertFalse(self._tasks(sid, HOTSPOT)["panels"])
        self.assertFalse(self._tasks(sid, HOTSPOT)["alarm"], "alarm cannot clear while the air paths are open")
        ok, why = dc.validate_datacenter_lab(sid, HOTSPOT)
        self.assertFalse(ok)

    def test_outage_needs_generator_before_retransfer(self):
        sid = self._lab(OUTAGE)
        self._do(sid, "dr_ops", {"op": "restore_utility"})  # skipping the generator entirely
        self._run(sid, [("dr_ops", {"op": "complete_step", "step": s}) for s in _STEPS])
        done = self._tasks(sid, OUTAGE)
        self.assertFalse(done["generator"] or done["retransfer"] or done["runbook"])
        self.assertFalse(dc.validate_datacenter_lab(sid, OUTAGE)[0])
        sid = self._lab(OUTAGE)
        self._do(sid, "dr_ops", {"op": "start_generator"})
        done = self._tasks(sid, OUTAGE)
        self.assertEqual(done, {"generator": True, "load": True, "retransfer": False, "runbook": False})
        state = self._state(sid)
        self.assertEqual(state["power_chain"]["ats"]["status"], "on_generator")
        # A site failover is the wrong response to an outage handled on site.
        self._run(sid, FIX[OUTAGE][1:])
        self._do(sid, "dr_ops", {"op": "site_failover"})
        self.assertFalse(dc.validate_datacenter_lab(sid, OUTAGE)[0])

    def test_leak_acknowledgement_does_not_count_while_the_source_runs(self):
        sid = self._lab(LEAK)
        self._do(sid, "environmental_ops", {"op": "clear_leak"})
        self._do(sid, "liquid_cooling_ops", {"op": "clear_leak"})
        done = self._tasks(sid, LEAK)
        self.assertFalse(done["dry"] or done["loop"] or done["isolate"])
        # Stopping the leaking CDU before the standby is up leaves the GPU rack uncooled.
        self._do(sid, "liquid_cooling_ops", {"op": "stop_cdu", "cdu_id": "CDU-1"})
        self._do(sid, "liquid_cooling_ops", {"op": "start_cdu", "cdu_id": "CDU-2"})
        done = self._tasks(sid, LEAK)
        self.assertTrue(done["isolate"] and done["dry"] and done["loop"])
        self.assertFalse(done["cover"], "standby started after the leaking CDU stopped")
        self.assertFalse(dc.validate_datacenter_lab(sid, LEAK)[0])

    # (d) no one-click shortcuts
    def test_clear_and_inject_failure_are_refused(self):
        for slug in SLUGS:
            sid = self._lab(slug)
            before = dc.validate_datacenter_lab(sid, slug)
            for action, payload in (("clear_failure", {}), ("inject_failure", {"preset": "psu"})):
                res = dc.apply_action(sid, action, payload)
                self.assertFalse(res.get("ok"), f"{slug} {action}")
                self.assertIn("graded", res.get("error", "").lower())
            self.assertEqual(dc.validate_datacenter_lab(sid, slug), before)
            self.assertFalse(self._state(sid)["broken"])

    # (e) collateral damage
    def test_collateral_damage_fails_the_constraint(self):
        cases = {
            OVERLOAD: [("trip_pdu_breaker", {"pdu_id": "PDU-R06"})],
            CRAC: [("bmc_power", {"asset_id": "srv-r06-u08", "mode": "off"})],
            SINGLE: [("trip_pdu_breaker", {"pdu_id": "PDU-R04-B"})],
            HOTSPOT: [("containment_ops", {"op": "toggle_door", "aisle_id": "HA-A"})],
            OUTAGE: [("dr_ops", {"op": "site_failover"})],
            LEAK: [("bmc_power", {"asset_id": "srv-r04-u06", "mode": "off"})],
        }
        for slug, damage in cases.items():
            sid = self._lab(slug)
            self._run(sid, FIX[slug])
            self.assertTrue(dc.validate_datacenter_lab(sid, slug)[0], slug)
            self._run(sid, damage)
            ok, why = dc.validate_datacenter_lab(sid, slug)
            self.assertFalse(ok, f"{slug}: collateral damage still passed")
            self.assertTrue(all(self._tasks(sid, slug).values()) or why, slug)

    def test_shutting_a_server_down_to_shed_load_is_not_a_fix(self):
        sid = self._lab(OVERLOAD)
        self._run(sid, [("restore_pdu", {"pdu_id": "PDU-R05"}), ("bmc_power", {"asset_id": "srv-r05-u10", "mode": "on"})])
        ok, why = dc.validate_datacenter_lab(sid, OVERLOAD)
        self.assertFalse(ok)
        self.assertIn("cording", why)

    # (f) no other facility lab's fix passes this lab
    def test_no_other_labs_fix_passes_this_lab(self):
        for slug in SLUGS:
            for other in SLUGS:
                if other == slug:
                    continue
                sid = self._lab(slug)
                for action, payload in FIX[other]:
                    dc.apply_action(sid, action, payload)  # may be refused by the engine; that is fine
                ok, why = dc.validate_datacenter_lab(sid, slug)
                self.assertFalse(ok, f"{other}'s fix passed {slug}: {why}")

    # (g) every control a fix uses exists in the UI
    def test_every_action_has_a_ui_caller(self):
        api = (FRONTEND / "api" / "datacenter.js").read_text()
        ui = "".join(p.read_text() for p in (FRONTEND / "components" / "datacenter").glob("*.jsx"))
        method_for = {}
        for m in re.finditer(r"(\w+)\(sessionId[^)]*\)\s*\{\s*return datacenterApi\.action\(sessionId,\s*'(\w+)'", api):
            method_for.setdefault(m.group(2), set()).add(m.group(1))
        ops_needed = {
            "dr_ops": {"start_generator", "restore_utility", "complete_step"},
            "containment_ops": {"toggle_door", "toggle_curtain"},
            "liquid_cooling_ops": {"start_cdu", "stop_cdu", "clear_leak"},
            "environmental_ops": {"clear_leak"},
            "campus_plant_ops": {"start_chiller"},
        }
        seen = {action for steps in FIX.values() for action, _ in steps} - {"live_tick"}  # live_tick is driven by the NOC panel
        for action in seen:
            methods = method_for.get(action) or set()
            self.assertTrue(methods, f"no datacenterApi method for {action}")
            self.assertTrue(any(re.search(rf"datacenterApi\.{m}\(", ui) for m in methods),
                            f"{action} has no caller in the console UI")
        for action, ops in ops_needed.items():
            for op in ops:
                self.assertTrue(re.search(rf"['\"]{op}['\"]", ui), f"{action} op {op} is not offered in the UI")
        self.assertIn("setServerPowerFeeds(sessionId, selectedServer.id, feeds)", ui)
        self.assertIn("Install blanking U${p.u}", ui.replace("U{p.u}", "U${p.u}"))
        self.assertIn("onLiveTick?.()", ui)


class FacilityRegistryTests(SimpleTestCase):
    def test_labs_registered_with_constraints_limitations_and_dependent_tasks(self):
        dl._load_families()
        for slug in SLUGS:
            lab = dl.LABS[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3)
            self.assertTrue(lab["constraints"], slug)
            self.assertTrue(lab["limitations"], slug)
