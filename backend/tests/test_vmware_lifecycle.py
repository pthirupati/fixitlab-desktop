"""vCenter lifecycle (disconnect and remove a host, delete a cluster or distributed switch) and load-derived graphs."""
import copy

from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import engine, vmware_perf

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "vmware-lifecycle"}}


@override_settings(CACHES=LOCMEM)
class VmwareLifecycleTests(SimpleTestCase):
    sid = "vm-lifecycle"

    def setUp(self):
        engine.drop_session(self.sid)
        engine.get_state(self.sid)

    def inv(self):
        return engine.get_state(self.sid)["inventory"]

    def act(self, action, **payload):
        return engine.apply_action(self.sid, action, payload)

    def test_disconnect_blocks_management_until_reconnected(self):
        vm = next(v for v in self.inv()["vms"] if v["host_id"] == "host-02")
        self.assertTrue(self.act("disconnect_host", host_id="host-02")["ok"])
        self.assertIn("disconnected", self.act("power_off", vm_id=vm["id"])["error"])
        self.assertTrue(self.act("reconnect_host", host_id="host-02")["ok"])
        host = next(h for h in self.inv()["hosts"] if h["id"] == "host-02")
        self.assertEqual(host["status"], "connected")

    def test_remove_host_needs_maintenance_or_disconnect(self):
        self.assertFalse(self.act("remove_host", host_id="host-02")["ok"])
        self.act("disconnect_host", host_id="host-02")
        self.assertTrue(self.act("remove_host", host_id="host-02")["ok"])
        inv = self.inv()
        self.assertEqual([h["id"] for h in inv["hosts"]], ["host-01"])
        self.assertFalse([v for v in inv["vms"] if v["host_id"] == "host-02"])
        self.assertFalse(self.act("remove_host", host_id="host-01")["ok"])

    def test_delete_cluster_only_when_empty(self):
        self.assertIn("Remove the hosts first", self.act("delete_cluster", name="Cluster-01")["error"])
        self.assertTrue(self.act("create_cluster", name="Edge")["ok"])
        self.assertTrue(self.act("delete_cluster", name="Edge")["ok"])
        self.assertNotIn("Edge", [c["name"] for d in self.inv()["datacenters"] for c in d["clusters"]])

    def test_delete_distributed_switch(self):
        inv = self.inv()
        dvs = next(v for v in inv["vswitches"] if v.get("type") == "distributed")
        groups = {n["id"] for n in inv["networks"] if n.get("switch") == dvs["name"]}
        standard = next(n["id"] for n in inv["networks"] if n["id"] not in groups)
        result = self.act("remove_vswitch", vswitch_id=dvs["id"])
        if not result["ok"]:  # still in use: move every user off it, then it must go
            self.assertIn("in use", result["error"])
            entry = engine._load_session(self.sid)
            for vm in [*entry["state"]["vms"], *entry["state"].get("templates", [])]:
                if vm.get("network_id") in groups:
                    vm["network_id"] = standard
                for nic in vm.get("nics") or []:
                    if nic.get("network_id") in groups:
                        nic["network_id"] = standard
            for host in entry["state"]["hosts"]:
                host["vmks"] = [k for k in host.get("vmks") or [] if k.get("switch") != dvs["name"]]
            engine._save_session(self.sid, entry)
            result = self.act("remove_vswitch", vswitch_id=dvs["id"])
        self.assertTrue(result["ok"], result)
        after = self.inv()
        self.assertNotIn(dvs["name"], [v["name"] for v in after["vswitches"]])
        self.assertFalse([n for n in after["networks"] if n["id"] in groups])


class VmwarePerfTests(SimpleTestCase):
    def setUp(self):
        self.state = engine._base_inventory()
        engine._enrich_inventory(self.state)
        vmware_perf.calibrate(self.state)

    def view(self, at):
        view = copy.deepcopy(self.state)
        vmware_perf.derive(self.state, view, now=at)
        return view

    def test_host_load_follows_its_virtual_machines(self):
        first = self.view(1000.0)
        vm = next(v for v in self.state["vms"] if v["power"] == "poweredOn")
        before = next(h for h in first["hosts"] if h["id"] == vm["host_id"])
        vm["cpu_pct"] = 100
        vm["cpu"] = 8
        busy = self.view(1020.0)
        after = next(h for h in busy["hosts"] if h["id"] == vm["host_id"])
        self.assertGreater(after["cpu_pct"], before["cpu_pct"] + 20)
        self.assertEqual(len(after["perf_history"]["cpu"]), vmware_perf.SAMPLES)
        self.assertEqual(after["perf_history"]["cpu"][-2], before["perf_history"]["cpu"][-1])
        vm["power"] = "poweredOff"
        off = self.view(1040.0)
        shown = next(v for v in off["vms"] if v["id"] == vm["id"])
        self.assertEqual((shown["cpu_pct"], shown["perf_history"]["cpu"][-1]), (0, 0))
        self.assertLess(next(h for h in off["hosts"] if h["id"] == vm["host_id"])["cpu_pct"], after["cpu_pct"])

    def test_same_interval_gives_the_same_samples_and_stored_values_are_untouched(self):
        graded = [(h["cpu_pct"], h["mem_pct"]) for h in self.state["hosts"]]
        self.assertEqual(self.view(2000.0)["hosts"][0]["perf_history"], self.view(2005.0)["hosts"][0]["perf_history"])
        self.assertEqual([(h["cpu_pct"], h["mem_pct"]) for h in self.state["hosts"]], graded)
