"""AI GPU hall: part, cable and plant changes show up in the servers' BMC and OS, and nothing else moves."""
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import datacenter_ai_hall as hall_mod
from apps.vmware_sim import datacenter_engine as dc

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "dc-ai-hall"}}
BMC = "ipmitool -I lanplus -H 10.40.1.11 -U admin -P 'admin@bmc' "


@override_settings(CACHES=LOCMEM)
class AiHallTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        dc.get_state(self.sid, "dc-dimm-ecc-replace")

    def act(self, action, ok=True, **payload):
        res = dc.apply_action(self.sid, action, payload)
        self.assertEqual(res.get("ok"), ok, f"{action} {payload}: {res}")
        return res

    def sh(self, line, host=""):
        res = self.act("aihall_exec", line=line, host=host)
        return res["output"], res["host"]

    def hall(self):
        return dc.get_state(self.sid)["state"]["ai_hall"]

    def server(self, sid):
        return next(s for s in self.hall()["servers"] if s["id"] == sid)

    def cold_swap(self, server, part):
        self.act("aihall_power", server=server, op="off")
        for i in range(6):
            self.act("aihall_cable", server=server, cable=f"psu{i}", connected=False)
        self.act("aihall_lid", server=server, open=True)
        self.act("aihall_part", server=server, part=part, op="remove")

    def restore_power(self, server):
        self.act("aihall_lid", server=server, open=False)
        for i in range(6):
            self.act("aihall_cable", server=server, cable=f"psu{i}", connected=True)
        self.act("aihall_power", server=server, op="on")

    def test_the_three_opening_faults_can_be_repaired_and_verified(self):
        self.assertEqual({i["server"] for i in self.hall()["issues"]}, {"dgx-01", "xe-01", "amd-01"})
        out, host = self.sh("ssh root@10.40.0.11")
        self.assertEqual(host, "dgx-01")
        self.assertIn("Unable to determine the device handle", self.sh("nvidia-smi", host)[0])
        self.assertIn("Xid", self.sh("dmesg | grep -i xid", host)[0])

        self.cold_swap("dgx-01", "gpu3")
        self.act("aihall_part", server="dgx-01", part="gpu3", op="install")
        self.restore_power("dgx-01")
        self.assertEqual(self.sh("nvidia-smi -L | grep -c GPU-", "dgx-01")[0], "8")

        self.act("aihall_cable", server="xe-01", cable="psu2", connected=False)
        self.act("aihall_part", server="xe-01", part="psu2", op="remove")
        self.act("aihall_part", server="xe-01", part="psu2", op="install")
        self.act("aihall_cable", server="xe-01", cable="psu2", connected=True)
        self.act("aihall_cable", server="amd-01", cable="ib1", connected=True)
        self.assertEqual(self.hall()["issues"], [])

    def test_a_pulled_gpu_leaves_lspci_and_cold_parts_need_the_server_dead(self):
        self.act("aihall_part", ok=False, server="xe-01", part="gpu0", op="remove")
        self.act("aihall_power", server="xe-01", op="off")
        refused = self.act("aihall_part", ok=False, server="xe-01", part="gpu0", op="remove")
        self.assertIn("standby power", refused["error"])
        self.cold_swap("xe-01", "gpu0")
        self.restore_power("xe-01")
        self.assertEqual(self.sh("lspci | grep -c H100", "xe-01")[0], "7")

    def test_cables_and_interfaces_drive_link_state(self):
        self.act("aihall_cable", server="dgx-01", cable="ib0", connected=False)
        self.assertIn("State: Down", self.sh("ibstat", "dgx-01")[0])
        self.act("aihall_cable", server="dgx-01", cable="eno1", connected=False)
        out, host = self.sh("hostname", "dgx-01")
        self.assertEqual(host, "workstation")
        self.assertIn("100% packet loss", self.sh("ping 10.40.0.11")[0])
        self.assertIn("No route", self.sh("ssh 10.40.0.11")[0])
        self.assertIn("System Power         : on", self.sh(BMC + "chassis status")[0])

    def test_a_downed_management_port_is_recovered_by_a_power_cycle(self):
        _, host = self.sh("ssh 10.40.0.11")
        _, host = self.sh("ip link set eno1 down", host)
        self.assertEqual(host, "workstation")
        self.assertIn("No route", self.sh("ssh 10.40.0.11")[0])
        self.sh(BMC + "chassis power cycle")
        self.assertEqual(self.sh("ssh 10.40.0.11")[1], "dgx-01")

    def test_bmc_needs_credentials_and_controls_power(self):
        self.assertIn("Unable to establish", self.sh(BMC.replace("admin@bmc", "wrong") + "sel list")[0])
        self.assertIn("fallen off the bus", self.sh(BMC + "sel list")[0])
        self.sh(BMC + "chassis power off")
        self.assertEqual(self.server("dgx-01")["status"], "off")

    def test_plant_failures_reach_the_servers(self):
        self.act("aihall_plant", unit="CRAC-1", on=False)
        self.act("aihall_plant", unit="CRAC-2", on=False)
        self.assertTrue(self.server("dgx-01")["throttling"])
        self.act("aihall_plant", unit="CRAC-1", on=True)
        self.act("aihall_plant", unit="UPS-A", on=False)
        # DGX needs 4 of 6 supplies and loses 3; the Dell needs 3 and rides through on the other feed.
        self.assertEqual(self.server("dgx-01")["status"], "off")
        self.assertEqual(self.server("xe-01")["status"], "up")

    def test_the_graded_floor_is_untouched(self):
        before = dc.lab_task_results(self.sid, "dc-dimm-ecc-replace")
        for unit in ("UPS-A", "UPS-B", "CRAC-1"):
            self.act("aihall_plant", unit=unit, on=False)
        self.assertEqual(dc.lab_task_results(self.sid, "dc-dimm-ecc-replace"), before)

    def test_shell_refuses_oversized_and_unknown_input(self):
        self.act("aihall_exec", ok=False, line="x" * (hall_mod.MAX_LINE + 1))
        self.assertIn("command not found", self.sh("rm -rf /")[0])
        self.assertIn("command not found", self.sh("rocm-smi", "dgx-01")[0])
