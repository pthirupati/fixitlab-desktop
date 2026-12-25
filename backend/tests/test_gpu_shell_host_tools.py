"""lsblk, rocm-smi and maas in the GPU lab shell: answers come from the modelled node."""
import json

from django.test import SimpleTestCase

from apps.vmware_sim import gpu_engine  # noqa: F401  (registers the node commands)
from apps.vmware_sim import gpu_shell as sh
from apps.vmware_sim import gpu_world as W


class GpuHostToolTests(SimpleTestCase):
    def setUp(self):
        self.node = W.base_world("gn-vram-oom-holder")

    def run_line(self, line):
        return sh.run_line(self.node, line)

    def test_lsblk_lists_disks_and_partitions(self):
        out = self.run_line("lsblk")["out"]
        self.assertTrue(out.splitlines()[0].startswith("NAME"))
        self.assertIn("/data", out)
        self.assertEqual(len(self.run_line("lsblk -d")["out"].splitlines()), 3)
        self.assertIn("xfs", self.run_line("lsblk -f /dev/nvme1n1")["out"])
        self.assertNotEqual(self.run_line("lsblk /dev/sdz")["exit"], 0)

    def test_rocm_smi_reports_no_amd_driver_on_an_nvidia_node(self):
        res = self.run_line("rocm-smi")
        self.assertEqual(res["exit"], 2)
        self.assertIn("amdgpu not found", res["out"])

    def test_maas_describes_this_node_and_refuses_changes(self):
        machines = json.loads(self.run_line("maas admin machines read")["out"])
        self.assertEqual(machines[0]["hostname"], self.node["host"]["name"])
        self.assertEqual(machines[0]["gpu_count"], len(self.node["gpus"]))
        res = self.run_line(f"maas admin machine release {machines[0]['system_id']}")
        self.assertNotEqual(res["exit"], 0)
        self.assertIn("bare-metal labs", res["out"])
