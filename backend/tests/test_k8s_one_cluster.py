"""One cluster for the terminal, the console and the data center view, outside a Kubernetes lab."""
import uuid
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.labs.provisioner.simulation import hw_faults
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
from apps.vmware_sim import datacenter_engine, k8s_engine

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "k8s-one-cluster"}}
GPUS = "kubectl get node node3 -o jsonpath='{.status.allocatable.nvidia\\.com/gpu}'"


@override_settings(CACHES=LOCMEM)
class OneClusterTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())

    def terminal(self):
        sim = UnifiedSimulationEngine(scenario_slug="dc-hardware-walkdown", simulation_type="baremetal")
        sim.shell.state.session_id = self.sid
        return sim.shell

    def console_node(self, name):
        return next(n for n in k8s_engine.get_state(self.sid)["cluster"]["nodes"] if n["name"] == name)

    def test_a_cordon_in_the_terminal_shows_in_the_console(self):
        shell = self.terminal()
        self.assertIn("node3", shell.run("kubectl get nodes"))
        self.assertIn("cordoned", shell.run("kubectl cordon node2"))
        self.assertTrue(self.console_node("node2")["unschedulable"])

    def test_a_lost_gpu_shows_the_same_in_kubectl_the_console_and_the_data_center(self):
        shell = self.terminal()
        self.assertEqual(str(shell.run(GPUS)).strip(), "8")
        ok, message, fault = hw_faults.raise_fault(self.sid, "gpu-node-01", "gpu_overheat", gpu=2)
        self.assertTrue(ok, message)
        with mock.patch.object(hw_faults, "now", return_value=fault["raised_at"] + 200):
            floor = datacenter_engine.get_state(self.sid)["state"]["hardware_faults"]
            self.assertEqual([(f["host"], f["stage"]) for f in floor], [("gpu-node-01", "off the bus")])
            self.assertEqual(str(self.console_node("node3")["allocatable"]["nvidia.com/gpu"]), "7")
            self.assertEqual(str(shell.run(GPUS)).strip(), "7")
