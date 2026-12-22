"""Rack air-cooling physics must obey the sensible-heat balance."""
from django.test import SimpleTestCase

from apps.vmware_sim.datacenter_physics_ops import air_thermal, compute_rack_physics


class AirThermalTests(SimpleTestCase):
    def test_heat_balance_closes(self):
        for kw, inlet in [(4, 22), (10, 24), (30, 30)]:
            r = air_thermal(kw, inlet)
            # Q = CFM * dT / 1.755  (W); allow rounding of CFM/dT.
            q_w = r["airflow_cfm"] * r["delta_t_c"] / 1.755
            self.assertAlmostEqual(q_w, kw * 1000, delta=kw * 1000 * 0.02)

    def test_delta_t_in_realistic_server_range(self):
        for kw in (2, 8, 20):
            self.assertTrue(10 <= air_thermal(kw, 22)["delta_t_c"] <= 18)

    def test_airflow_scales_with_heat_and_is_not_floored(self):
        # 10 kW rack needs on the order of 1000 CFM, not a 200 CFM floor.
        self.assertGreater(air_thermal(10, 22)["airflow_cfm"], 900)
        self.assertGreater(air_thermal(20, 22)["airflow_cfm"], air_thermal(10, 22)["airflow_cfm"])

    def test_hotter_inlet_spins_fans_up_and_lowers_delta_t(self):
        cool, hot = air_thermal(10, 22), air_thermal(10, 32)
        self.assertGreater(hot["airflow_cfm"], cool["airflow_cfm"])
        self.assertLess(hot["delta_t_c"], cool["delta_t_c"])

    def test_zero_load(self):
        self.assertEqual(air_thermal(0, 22)["delta_t_c"], 0.0)

    def test_compute_rack_physics_uses_it(self):
        phy = compute_rack_physics({"id": "r1"}, [], [], {"load_kw": 10})
        self.assertAlmostEqual(phy["outlet_c"], phy["inlet_c"] + phy["delta_t_c"], delta=0.11)
        self.assertGreater(phy["airflow_cfm"], 900)
