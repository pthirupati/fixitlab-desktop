"""One physical fault, seen the same from the datacenter floor, Kubernetes, vCenter, monitoring and ITSM."""

import time
import uuid
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.labs.provisioner.simulation import hw_faults, hw_shell
from apps.vmware_sim import datacenter_engine, engine, hw_follow, k8s_engine

from .test_interconnect import EnvironmentCase
from .test_sim_store import LOCMEM

NODE_LAB = "xt-hw-gpu-xid79-node"


@override_settings(CACHES=LOCMEM)
class HardwareFaultTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())

    def sh(self, host, line):
        return hw_shell.run(self.sid, host, line.split())

    def test_an_overheating_gpu_warms_throttles_and_leaves_the_bus(self):
        ok, message, fault = hw_faults.raise_fault(self.sid, "gpu-node-01", "gpu_overheat", gpu=2)
        self.assertTrue(ok, message)
        stages = []
        for age in (0, 80, 110, 200):
            with mock.patch.object(hw_faults, "now", return_value=fault["raised_at"] + age):
                row = hw_faults.active(self.sid, "gpu-node-01")[0]
                stages.append(row["stage"])
        self.assertEqual(stages, ["rising", "warming", "throttling", "off the bus"])

    def test_nothing_exists_until_a_fault_is_raised_or_a_hardware_lab_is_opened(self):
        datacenter_engine.get_state(self.sid)
        k8s_engine.get_state(self.sid)
        self.assertIsNone(hw_faults.load(self.sid))
        other = str(uuid.uuid4())
        datacenter_engine.get_state(other, "dc-power-supply-replace")
        self.assertIsNone(hw_faults.load(other))

    def test_the_floor_and_the_cluster_node_print_the_same_thing(self):
        k8s_engine.get_state(self.sid, NODE_LAB)
        floor = datacenter_engine.get_state(self.sid, NODE_LAB)
        self.assertEqual([f["host"] for f in floor["state"]["hardware_faults"]], ["gpu-node-01"])
        over_ssh = k8s_engine.run_command(self.sid, "ssh gpu-worker-1 dmesg", NODE_LAB)["output"]
        console = datacenter_engine.apply_action(self.sid, "hw_shell", {"asset_id": "gpu-node-01", "command": "dmesg"})
        self.assertIn("79, GPU has fallen off the bus", over_ssh)
        self.assertEqual(over_ssh.strip(), console["output"].strip())
        lost = k8s_engine.run_command(self.sid, "ssh gpu-worker-1 nvidia-smi", NODE_LAB)["output"]
        self.assertIn("GPU is lost", lost)
        node = k8s_engine.run_command(self.sid, "kubectl describe node gpu-worker-1", NODE_LAB)["output"]
        self.assertIn("GpuHealthy", node)
        self.assertIn("H100", node)

    def test_the_floor_refuses_the_part_until_the_node_is_drained_and_a_change_is_approved(self):
        k8s_engine.get_state(self.sid, NODE_LAB)
        datacenter_engine.get_state(self.sid, NODE_LAB)

        def replace():
            return datacenter_engine.apply_action(self.sid, "replace_gpu", {"asset_id": "gpu-node-01"})

        self.assertIn("not drained", replace()["error"])
        res = k8s_engine.run_command(
            self.sid, "kubectl drain gpu-worker-1 --ignore-daemonsets --delete-emptydir-data", NODE_LAB)
        self.assertEqual(res["exit_code"], 0, res["output"])
        self.assertIn("Change control", replace()["error"])
        self.assertTrue(hw_faults.active(self.sid, "gpu-node-01"))

    def test_a_dead_hypervisor_takes_its_vms_to_the_other_host(self):
        engine.get_state(self.sid)
        datacenter_engine.get_state(self.sid)
        before = engine.get_state(self.sid)["inventory"]
        moved = [v["name"] for v in before["vms"] if v.get("host_id") == "host-01" and v.get("power") == "poweredOn"]
        self.assertTrue(moved)
        datacenter_engine.apply_action(self.sid, "bmc_power", {"asset_id": "srv-r01-u12", "mode": "off"})
        after = engine.get_state(self.sid)["inventory"]
        self.assertEqual(next(h for h in after["hosts"] if h["id"] == "host-01")["status"], "notResponding")
        self.assertEqual({v["host_id"] for v in after["vms"] if v["name"] in moved}, {"host-02"})
        datacenter_engine.apply_action(self.sid, "bmc_power", {"asset_id": "srv-r01-u12", "mode": "on"})
        self.assertEqual(next(h for h in engine.get_state(self.sid)["inventory"]["hosts"] if h["id"] == "host-01")["status"],
                         "connected")

    def test_esxcli_and_vcenter_report_the_same_failed_dimm(self):
        hw_faults.raise_fault(self.sid, "esxi-01", "dimm")
        datacenter_engine.get_state(self.sid)
        host = next(h for h in engine.get_state(self.sid)["inventory"]["hosts"] if h["id"] == "host-01")
        self.assertIn("uncorrectable", self.sh("esxi-01", "esxcli hardware memory get")[0])
        self.assertTrue(host["hardware_faults"])

    def test_alerts_list_every_open_fault(self):
        hw_faults.raise_fault(self.sid, "gpu-node-01", "gpu_missing", gpu=1)
        hw_faults.raise_fault(self.sid, "storage-01", "disk")
        self.assertEqual(sorted(a["name"] for a in hw_follow.alert_rules(self.sid)), ["DiskFailed", "GpuMissing"])


class HardwareIncidentTests(EnvironmentCase):
    def test_a_fault_raised_on_the_floor_opens_one_incident_on_the_machine(self):
        self.open("datacenter")
        first = self.act("datacenter", "raise_hw_fault", {"asset_id": "gpu-node-01", "kind": "gpu_ecc", "gpu": 1})
        self.assertRegex(first["message"], r"Incident INC\d+ opened")
        second = self.act("datacenter", "raise_hw_fault", {"asset_id": "gpu-node-01", "kind": "fan"})
        number = first["message"].rsplit("Incident ", 1)[1].split()[0]
        self.assertIn(number, second["message"])
