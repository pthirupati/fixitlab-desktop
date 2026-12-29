"""bandwidthTest and Nsight Systems on the simulated NVIDIA node."""
from django.test import SimpleTestCase

from apps.vmware_sim import gpu_shell as sh
from tests.test_gpu_vendor_labs import fresh


class ProfilingToolTests(SimpleTestCase):
    def test_bandwidth_test_agrees_with_nvbandwidth(self):
        S = fresh("nv-nvbandwidth-link")
        out = sh.run_line(S, "/usr/local/cuda/extras/demo_suite/bandwidthTest --htod --device=all")["out"]
        self.assertIn("Host to Device Bandwidth", out)
        self.assertNotIn("Device to Host", out)
        self.assertIn("SIMULATED", out)
        total = float(out.split("33554432")[1].split()[0])
        table = sh.run_line(S, "nvbandwidth -t host_to_device_memcpy_ce")["out"].splitlines()
        row = next(line.split()[1:] for line in table if line.startswith("0 "))
        self.assertAlmostEqual(total, sum(map(float, row)) * 1000, delta=50)
        self.assertEqual(sh.run_line(S, "bandwidthTest --mode=shmoo")["exit"], 1)

    def test_nsys_profiles_a_command_and_reports_it(self):
        S = fresh("nv-nvbandwidth-link")
        self.assertIn("Nsight Systems", sh.run_line(S, "nsys --version")["out"])
        out = sh.run_line(S, "nsys profile -o /root/run1 --trace=cuda,nvtx nvidia-smi -L")
        self.assertEqual(out["exit"], 0, out["out"])
        self.assertIn("GPU 0", out["out"])
        self.assertIn("/root/run1.nsys-rep", out["out"])
        self.assertIn("CUDA GPU Kernel Summary", sh.run_line(S, "nsys stats /root/run1.nsys-rep")["out"])
        self.assertEqual(sh.run_line(S, "nsys profile no-such-program")["exit"], 127)
        self.assertEqual(sh.run_line(S, "nsys stats /root/none.nsys-rep")["exit"], 1)

    def test_amd_nodes_do_not_have_the_nvidia_tools(self):
        S = fresh("amd-rccl-multinode")
        for line in ("nsys --version", "bandwidthTest"):
            self.assertEqual(sh.run_line(S, line)["exit"], 127, line)
