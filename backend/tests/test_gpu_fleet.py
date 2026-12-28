"""The device layer: per-part NVIDIA behaviour, the part each ticket names, and the AMD MI300X provider."""
from django.test import SimpleTestCase

from apps.vmware_sim import gpu_engine  # noqa: F401  (registers the node commands)
from apps.vmware_sim import gpu_shell as sh
from apps.vmware_sim import gpu_topics as T
from apps.vmware_sim import gpu_world as W


def node(sku="a100-80", nvswitch=True):
    return W.base_world("fleet-test", sku=sku, nvswitch=nvswitch)


def with_faults(*keys):
    S = W.base_world("fleet-test")
    for key in keys:
        T.part(key)["setup"](S)
    W.clean_trace(S)
    return S


def out(S, line):
    return sh.run_line(S, line)["out"]


class NvidiaPartTests(SimpleTestCase):
    def test_links_follow_the_part(self):
        for sku, count, speed in (("a100-80", 12, "25 GB/s"), ("h100-80", 18, "26.562 GB/s"), ("h200-141", 18, "26.562 GB/s")):
            with self.subTest(sku):
                text = out(node(sku), "nvidia-smi nvlink --status -i 0")
                self.assertEqual(text.count(speed), count)
        for sku in ("l40s", "v100-pcie-32", "a100-pcie-80"):
            with self.subTest(sku):
                S = node(sku, nvswitch=False)
                self.assertNotIn("Link 0", out(S, "nvidia-smi nvlink --status -i 0"))
                self.assertNotIn("NV12", out(S, "nvidia-smi topo -m"))

    def test_nvswitch_matches_the_platform(self):
        self.assertEqual(out(node("a100-80"), "lspci").count("A100 NVSwitch"), 6)
        self.assertEqual(out(node("h100-80"), "lspci").count("H100 NVSwitch"), 4)

    def test_mig_only_where_supported_with_that_parts_profiles(self):
        self.assertIn("1g.10gb", out(node("a100-80"), "nvidia-smi mig -lgip -i 0"))
        self.assertIn("1g.18gb", out(node("h200-141"), "nvidia-smi mig -lgip -i 0"))
        for sku in ("l40s", "v100-pcie-32"):
            with self.subTest(sku):
                S = node(sku, nvswitch=False)
                self.assertIn("Not Supported", out(S, "nvidia-smi -i 0 -mig 1"))
                self.assertEqual(S["gpus"][0]["mig_mode"], "Disabled")
                self.assertNotEqual(sh.run_line(S, "nvidia-smi mig -lgip -i 0")["exit"], 0)

    def test_row_remapping_replaced_page_retirement_from_ampere(self):
        query = "nvidia-smi --query-gpu=retired_pages.pending -i 0 --format=csv,noheader"
        self.assertEqual(out(node("a100-80"), query), "[N/A]")
        self.assertEqual(out(node("v100-pcie-32", nvswitch=False), query), "No")
        self.assertIn("Remapped Rows", out(node("h100-80"), "nvidia-smi -q -i 0 -d ROW_REMAPPER"))

    def test_the_node_is_the_part_the_ticket_names(self):
        for key, name in (("gpu-h100-hbm3-ecc-uncorrectable", "H100"), ("gpu-h200-hbm3e-row-remap-pending", "H200"),
                          ("gpu-ecc-pages-retired", "V100"), ("gpu-nvlink-lane-down-h100", "H100")):
            with self.subTest(key):
                self.assertIn(name, out(with_faults(key), "nvidia-smi -L"))
        # two tickets that need different parts stay on the default node, whichever is planted first
        for pair in (("gpu-h200-hbm3e-row-remap-pending", "gpu-power-cap-cluster"), ("gpu-power-cap-cluster", "gpu-h200-hbm3e-row-remap-pending")):
            self.assertEqual({g["sku"] for g in with_faults(*pair)["gpus"]}, {"a100-80"})
        # a ticket that names no board follows the other one
        for pair in (("gpu-h100-fallen-off-bus-pcie", "gpu-vbios-mismatch"), ("gpu-vbios-mismatch", "gpu-h100-fallen-off-bus-pcie")):
            self.assertEqual({g["sku"] for g in with_faults(*pair)["gpus"]}, {"h100-80"})

    def test_combined_tickets_tell_one_story_in_every_nvidia_smi_view(self):
        S = with_faults("gpu-h100-fallen-off-bus-pcie", "gpu-vbios-mismatch")
        self.assertIn("Unable to determine the device handle", out(S, "nvidia-smi"))
        self.assertIn("rev ff", out(S, "lspci"))
        for line in T.solution("gpu-h100-fallen-off-bus-pcie"):
            sh.run_line(S, line)
        self.assertIn("H100", out(S, "nvidia-smi"))
        self.assertNotIn("rev ff", out(S, "lspci"))

        S = with_faults("gpu-h200-hbm3e-row-remap-pending", "gpu-power-cap-cluster")
        query = "nvidia-smi --query-remapped-rows=gpu_bus_id,remapped_rows.pending --format=csv"
        self.assertIn("00000000:47:00.0, Yes", out(S, query))
        self.assertIn("inference-worker", out(S, "nvidia-smi --query-compute-apps=process_name --format=csv"))
        section = out(S, "nvidia-smi -q -i 2 -d ROW_REMAPPER")
        self.assertRegex(section, r"Pending\s+: Yes")
        self.assertNotEqual(sh.run_line(S, "nvidia-smi --gpu-reset -i 2")["exit"], 0)
        for line in T.solution("gpu-h200-hbm3e-row-remap-pending"):
            sh.run_line(S, line)
        self.assertIn("00000000:47:00.0, No", out(S, query))
        self.assertRegex(out(S, "nvidia-smi -q -i 2 -d ROW_REMAPPER"), r"Pending\s+: No")

    def test_new_parts(self):
        for sku, total in (("h200-141", "143771MiB"), ("b300-288", "294912MiB"), ("gb300-288", "294912MiB")):
            with self.subTest(sku):
                self.assertIn(total, out(node(sku, nvswitch=False), "nvidia-smi"))

    def test_a_lane_down_shows_until_the_gpu_is_reset(self):
        S = with_faults("gpu-nvlink-lane-down-h100")
        self.assertIn("Link 7: <inactive>", out(S, "nvidia-smi nvlink --status -i 2"))
        for line in T.solution("gpu-nvlink-lane-down-h100"):
            sh.run_line(S, line)
        self.assertNotIn("<inactive>", out(S, "nvidia-smi nvlink --status -i 2"))


class AmdProviderTests(SimpleTestCase):
    def test_each_vendors_tools_exist_only_on_its_nodes(self):
        amd = with_faults("rocm-perf-level-low")
        for tool in ("nvidia-smi", "dcgmi", "nvidia-ctk"):
            self.assertEqual(sh.run_line(amd, tool)["exit"], 127, tool)
        for tool in ("amd-smi list", "rocminfo"):
            self.assertEqual(sh.run_line(node(), tool)["exit"], 127, tool)
        self.assertEqual(sh.run_line(amd, "amd-smi list")["exit"], 0)
        self.assertEqual(out(amd, "lspci").count("Instinct MI300X"), 8)

    def test_settings_show_in_both_tools(self):
        S = with_faults("rocm-power-cap", "rocm-compute-partition")
        self.assertEqual(out(S, "amd-smi list").count("BDF:"), 64)
        out(S, "amd-smi set --gpu all --compute-partition SPX")
        out(S, "rocm-smi --setpoweroverdrive 750")
        self.assertEqual(out(S, "amd-smi list").count("BDF:"), 8)
        self.assertIn("750 W", out(S, "amd-smi static --limit"))
        self.assertIn("750", out(S, "rocm-smi --showmaxpower"))

    def test_nothing_can_be_set_while_the_driver_is_not_loaded(self):
        S = with_faults("rocm-amdgpu-blacklisted", "rocm-compute-partition")
        self.assertNotEqual(sh.run_line(S, "amd-smi set -C SPX")["exit"], 0)
        self.assertEqual(S["fleet"]["gpus"][0]["partition"], "CPX")

    def test_missing_card_and_hsa_override(self):
        S = with_faults("gpu-amd-smi-mi300x-missing", "rocm-hsa-override")
        self.assertNotIn("0000:c1:00.0", out(S, "amd-smi list"))
        self.assertIn("0000:c1:00.0", out(S, "dmesg"))
        self.assertIn("HSA_OVERRIDE_GFX_VERSION=10.3.0", out(S, "rocminfo"))
        out(S, "sed -i '/^HSA_OVERRIDE_GFX_VERSION=/d' /etc/environment.d/rocm.conf")
        self.assertNotIn("HSA_OVERRIDE", out(S, "rocminfo"))
