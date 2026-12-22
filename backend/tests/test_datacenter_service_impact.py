"""Customer-facing service impact derived from the DCIM twin (read-only; never part of a lab grade)."""
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.vmware_sim import datacenter_engine as dc
from apps.vmware_sim import datacenter_service_impact as si


def _by_id(view):
    return {s["id"]: s for s in view["services"]}


class ServiceImpactTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_a_healthy_floor_has_every_service_up(self):
        from apps.vmware_sim import datacenter_labs
        state = dc._base_state()
        datacenter_labs.clean_floor(state)  # the default world plants a dead PSU and GPU for the legacy lab
        view = si.view(state)
        self.assertEqual((view["healthy"], view["total"]), (6, 6))

    def test_the_seed_raid_drill_volume_is_not_an_outage(self):
        # every server ships with a DATA volume marked degraded "awaiting hot-spare promote"; no member disk has failed
        from apps.vmware_sim import datacenter_labs
        state = dc._base_state()
        datacenter_labs.clean_floor(state)
        for srv in state["servers"]:
            self.assertEqual(si.server_health(srv)[0], "up", srv["hostname"])

    def test_losing_one_of_two_web_servers_degrades_but_does_not_down_the_storefront(self):
        from apps.vmware_sim import datacenter_labs
        state = dc._base_state()
        datacenter_labs.clean_floor(state)
        web2 = next(s for s in state["servers"] if s["hostname"] == "web-prod-02")
        web2["power_state"] = "off"
        svc = _by_id(si.view(state))["storefront"]
        self.assertEqual(svc["status"], "degraded")
        self.assertIn("web-prod-02: powered off", svc["reasons"])

    def test_a_single_instance_service_goes_down_with_its_server(self):
        state = dc._base_state()
        db = next(s for s in state["servers"] if s["hostname"] == "db-prod-01")
        db["power_state"] = "off"
        self.assertEqual(_by_id(si.view(state))["orders-db"]["status"], "down")

    def test_failed_member_disk_degrades_and_rebuild_is_reported(self):
        state = dc._base_state()
        db = next(s for s in state["servers"] if s["hostname"] == "db-prod-01")
        db["raid"]["physical_disks"][2]["status"] = "failed"
        status, why = si.server_health(db)
        self.assertEqual(status, "degraded")
        self.assertTrue(any("RAID" in w for w in why))

    def test_thermal_throttle_and_shutdown(self):
        state = dc._base_state()
        gpu = next(s for s in state["servers"] if s["hostname"] == "gpu-node-01")
        gpu["bmc"]["sensors"]["cpu1_c"] = 88
        self.assertEqual(si.server_health(gpu)[0], "degraded")
        gpu["bmc"]["sensors"]["cpu1_c"] = 97
        self.assertEqual(si.server_health(gpu)[0], "down")

    def test_downtime_is_booked_on_the_accelerated_clock_capped_and_stops_when_repaired(self):
        state = dc._base_state()
        db = next(s for s in state["servers"] if s["hostname"] == "db-prod-01")
        db["power_state"] = "off"
        si.tick(state, now=1000.0)            # first tick only sets the clock
        si.tick(state, now=1010.0)            # 10 real s -> 10 simulated minutes
        self.assertEqual(_by_id(si.view(state))["orders-db"]["down_minutes"], 10.0)
        si.tick(state, now=5000.0)            # a closed tab books at most MAX_TICK_SECONDS
        self.assertEqual(_by_id(si.view(state))["orders-db"]["down_minutes"], 10.0 + si.MAX_TICK_SECONDS)
        db["power_state"] = "on"
        before = _by_id(si.view(state))["orders-db"]["down_minutes"]
        si.tick(state, now=5010.0)
        self.assertEqual(_by_id(si.view(state))["orders-db"]["down_minutes"], before)

    def test_the_sla_budget_is_a_thirty_day_allowance_and_breaches_when_spent(self):
        state = dc._base_state()
        db = next(s for s in state["servers"] if s["hostname"] == "db-prod-01")
        db["power_state"] = "off"
        svc = _by_id(si.view(state))["orders-db"]
        self.assertAlmostEqual(svc["budget_minutes"], 4.3, places=1)  # 99.99% of 30 days
        t = 0.0
        si.tick(state, now=t)
        for _ in range(3):                    # three capped ticks = 60 simulated minutes
            t += si.MAX_TICK_SECONDS
            si.tick(state, now=t)
        self.assertTrue(_by_id(si.view(state))["orders-db"]["sla_breached"])

    def test_it_is_in_get_state_and_never_changes_a_lab_grade(self):
        sid = str(uuid.uuid4())
        out = dc.get_state(sid, "dc-power-supply-replace")
        self.assertEqual(out["state"]["service_impact"]["total"], 6)
        ok1, why1 = dc.validate_datacenter_lab(sid, "dc-power-supply-replace")
        dc.get_state(sid, "dc-power-supply-replace")
        ok2, why2 = dc.validate_datacenter_lab(sid, "dc-power-supply-replace")
        self.assertEqual((ok1, why1), (ok2, why2))
        self.assertFalse(ok1)
