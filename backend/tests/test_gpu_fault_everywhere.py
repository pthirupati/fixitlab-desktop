"""A GPU fault reads the same on the data center floor, in Kubernetes and on the node, on every lab terminal."""
import uuid
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.labs.provisioner.simulation import hw_faults
from apps.labs.provisioner.simulation.k8s_cluster import K8sCluster
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
from apps.vmware_sim import datacenter_engine, gpu_engine, mesh_engine

from .test_sim_store import LOCMEM

HOST = "gpu-node-07"
PATH = "kubectl get node {} -o jsonpath='{{.status.{}.nvidia\\.com/gpu}}'"


class _Case(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())


@override_settings(CACHES=LOCMEM)
class GpuNodeLabTests(_Case):
    """The single-node cluster of a GPU lab, and that lab's floor."""

    def node(self, line):
        res = gpu_engine.apply_action(self.sid, "cli", {"line": line})
        self.assertTrue(res["ok"], res)
        return res["output"].strip()

    def floor(self):
        state = datacenter_engine.get_state(self.sid)["state"]
        return next(s for s in state["servers"] if s["hostname"] == HOST)

    def console(self, action, **payload):
        return datacenter_engine.apply_action(self.sid, action, {"asset_id": self.floor()["id"], **payload})

    def advertised(self, field="allocatable"):
        return self.node(PATH.format(HOST, field))

    def test_a_gpu_the_lab_lost_shows_on_the_floor_and_the_floor_console_is_the_node(self):
        gpu_engine.get_state(self.sid, "gn-xid79-drain-cycle")
        self.assertEqual((self.advertised(), self.advertised("capacity")), ("7", "8"))
        server = self.floor()
        self.assertEqual([u["status"] for u in server["hardware"]["gpus"]],
                         ["healthy"] * 6 + ["failed", "healthy"])
        self.assertEqual(server["components"]["gpu"], "failed")
        for line in ("nvidia-smi", "kubectl describe node gpu-node-07"):
            self.assertEqual(self.console("hw_shell", command=line)["output"].strip(), self.node(line), line)
        self.assertIn("GpuHealthy   False", self.node("kubectl describe node gpu-node-07"))
        self.assertFalse(self.console("replace_gpu")["ok"])
        # The repair the lab asks for, with the power cycle pressed on the floor's BMC.
        self.node("kubectl drain gpu-node-07 --ignore-daemonsets --delete-emptydir-data")
        self.assertTrue(self.console("bmc_power", mode="cycle")["ok"])
        self.node("kubectl uncordon gpu-node-07")
        self.assertEqual(self.advertised(), "8")
        server = self.floor()
        self.assertEqual((server["power_state"], server["components"]["gpu"]), ("on", "healthy"))

    def test_a_fault_raised_on_the_floor_reaches_the_node_and_its_repair_clears_it(self):
        gpu_engine.get_state(self.sid, "gn-xid79-drain-cycle")
        self.assertTrue(self.console("bmc_power", mode="cycle")["ok"])
        self.assertEqual(self.advertised(), "8")
        raised = self.console("raise_hw_fault", kind="gpu_missing", gpu=2)
        self.assertTrue(raised["ok"], raised)
        self.assertEqual((self.advertised(), self.advertised("capacity")), ("7", "8"))
        self.assertIn("Xid (PCI:0000:47:00): 79", self.node("dmesg"))
        self.assertIn("Unable to determine the device handle", self.node("nvidia-smi"))
        self.assertIn("GPU 2 off the bus", self.node("kubectl get events"))
        self.node("reboot")
        self.assertEqual(self.advertised(), "7", "a reboot does not bring a failed card back")
        self.assertIn("not drained", self.console("replace_gpu")["error"])
        hw_faults.part_replaced(self.sid, HOST, "gpu")
        self.node("reboot")
        self.assertEqual(hw_faults.active(self.sid, HOST), [])
        self.assertEqual(self.advertised(), "8")
        self.assertEqual(self.floor()["components"]["gpu"], "healthy")

    def test_an_overheating_gpu_reads_the_same_temperature_on_the_node_and_the_floor(self):
        gpu_engine.get_state(self.sid, "gn-xid79-drain-cycle")
        self.console("bmc_power", mode="cycle")
        ok, message, fault = hw_faults.raise_fault(self.sid, HOST, "gpu_overheat", gpu=1)
        self.assertTrue(ok, message)
        with mock.patch.object(hw_faults, "now", return_value=fault["raised_at"] + 120):
            self.assertEqual(self.node("nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader -i 1"), "88")
            self.assertEqual(self.floor()["bmc"]["sensors"]["gpu_c"], 88)
        with mock.patch.object(hw_faults, "now", return_value=fault["raised_at"] + 200):
            self.assertEqual(self.advertised(), "7")


@override_settings(CACHES=LOCMEM)
class EveryTerminalTests(_Case):
    """Labs whose technology gives them another terminal than the general-purpose one."""

    def terminal(self, slug):
        sim = UnifiedSimulationEngine(scenario_slug=slug, simulation_type="generic")
        sim.shell.state.session_id = sim.lab_session_id = self.sid
        return sim

    def test_html_and_rhel_terminals_read_the_company_cluster(self):
        for slug, sim_type in (("academy-html-056-security-responsive-6", "html"), ("rhel-web-server-down", "rhel")):
            with self.subTest(sim_type):
                self.sid = str(uuid.uuid4())
                sim = UnifiedSimulationEngine(scenario_slug=slug, simulation_type=sim_type)
                self.assertEqual(sim.simulation_type, sim_type)
                sim.shell.state.session_id = sim.lab_session_id = self.sid
                self.assertEqual(str(sim.shell.run(PATH.format("node3", "allocatable"))).strip(), "8")
                ok, message, _ = hw_faults.raise_fault(self.sid, "gpu-node-01", "gpu_missing", gpu=2)
                self.assertTrue(ok, message)
                self.assertEqual(str(sim.shell.run(PATH.format("node3", "allocatable"))).strip(), "7")
                self.assertNotIn("nginx:broken", str(sim.shell.run("kubectl get pods -A -o wide")))

    def test_a_cluster_planted_in_the_terminal_loses_the_gpu_too(self):
        cluster = K8sCluster("ai-infra-k8s-device-plugin", session_id=self.sid)
        cluster.enable_gpu_device_plugin()
        node = cluster.find_node("gpu-worker-1")
        self.assertEqual(cluster.advertised_gpu(node), 8)
        hw_faults.raise_fault(self.sid, "gpu-node-01", "gpu_missing", gpu=5)
        cluster.sync_from_vmware_bridge()
        self.assertEqual(cluster.advertised_gpu(node), 7)
        self.assertIn("GpuHealthy   False", cluster.describe_node("gpu-worker-1"))

    def test_academy_mesh_istioctl_reads_the_mesh_the_console_grades(self):
        slug = "academy-service-mesh-001-learn-sidecar"
        sim = self.terminal(slug)
        shell = sim.shell
        state = mesh_engine._ensure(self.sid, slug)["state"]  # noqa: SLF001
        injected = [p for pods in state["cluster"]["pods"].values() for p in pods if p["sidecar"]]
        status = str(shell.run("istioctl proxy-status"))
        self.assertIn(f"{injected[0]['name']}.{injected[0]['ns']}", status)
        self.assertIn("data plane version", str(shell.run("istioctl version")))
        self.assertIn("Installation complete", str(shell.run("istioctl install -y")))
        self.assertIn("checked successfully", str(shell.run("istioctl verify-install")))
        self.assertIn("does not exist", str(shell.run("linkerd check")))
        view = shell.k8s_cluster()
        self.assertIn("vaultjobs", view.namespaces)
        self.assertIn(injected[0]["name"], [p.name for p in view.pods])

    def test_a_gke_lab_terminal_reads_the_projects_cluster(self):
        shell = self.terminal("gcp-gke-pods-pending-capacity").shell
        self.assertIn("Pending", str(shell.run("kubectl get pods")))
