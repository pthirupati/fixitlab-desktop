"""One cluster for the terminal, the console and the data center view, outside a Kubernetes lab."""
import uuid
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.labs.provisioner.simulation import hw_faults
from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
from apps.vmware_sim import datacenter_engine, k8s_engine, mesh_engine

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


@override_settings(CACHES=LOCMEM)
# A slug that keeps the general-purpose terminal (a technology prefix such as html- or aws- picks another machine).
GENERAL_LAB = "redis-bind-wrong"


class GeneralTerminalTests(SimpleTestCase):
    """The general-purpose terminal of a lab: its kubectl reads the same cluster as that lab's console."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())

    def terminal(self, slug):
        sim = UnifiedSimulationEngine(scenario_slug=slug, simulation_type="generic")
        sim.shell.state.session_id = sim.lab_session_id = self.sid
        return sim.shell

    def test_a_node_fault_shows_in_the_general_terminal(self):
        shell = self.terminal(GENERAL_LAB)
        self.assertEqual(str(shell.run(GPUS)).strip(), "8")
        ok, message, fault = hw_faults.raise_fault(self.sid, "gpu-node-01", "gpu_overheat", gpu=2)
        self.assertTrue(ok, message)
        with mock.patch.object(hw_faults, "now", return_value=fault["raised_at"] + 200):
            self.assertEqual(str(shell.run(GPUS)).strip(), "7")

    def test_mesh_lab_terminals_read_the_mesh_the_console_grades(self):
        for slug in ("academy-service-mesh-001-learn-sidecar", "mesh-sidecar-not-injected"):
            with self.subTest(slug):
                self.sid = str(uuid.uuid4())
                shell = self.terminal(slug)
                console = mesh_engine.apply_action(self.sid, "run_command", {"command": "kubectl get ns"})
                self.assertTrue(console["ok"])
                names = str(shell.run("kubectl get ns"))
                state = mesh_engine._ensure(self.sid, slug)["state"]  # noqa: SLF001
                for namespace in state["cluster"]["ns_labels"]:
                    self.assertIn(namespace, names)
                self.assertNotIn("error", names.lower())
                self.assertIn("node3", str(shell.run("kubectl get nodes")))

    def test_a_label_set_in_the_mesh_terminal_reaches_the_grader(self):
        slug = "academy-service-mesh-001-learn-sidecar"
        shell = self.terminal(slug)
        state = mesh_engine._ensure(self.sid, slug)["state"]  # noqa: SLF001
        namespace = next(iter(state["cluster"]["ns_labels"]))
        self.assertIn("labeled", str(shell.run(f"kubectl label namespace {namespace} owner=platform-team")))
        state = mesh_engine._ensure(self.sid, slug)["state"]  # noqa: SLF001
        self.assertEqual(state["cluster"]["ns_labels"][namespace]["owner"], "platform-team")

    def test_otel_lab_terminal_reads_the_collector_lab(self):
        shell = self.terminal("otel-otlp-receiver-wrong-port")
        self.assertIn("otel-collector", str(shell.run("kubectl get pods")))

    def test_istioctl_installs_into_the_company_cluster(self):
        shell = self.terminal(GENERAL_LAB)
        self.assertIn("Installation complete", str(shell.run("istioctl install -y")))
        self.assertIn("istiod", str(shell.run("kubectl get pods -n istio-system")))
        shell.run("kubectl label namespace staging istio-injection=enabled")
        shell.run("kubectl rollout restart deployment/storefront -n staging")
        self.assertIn("istio-proxy", str(shell.run("kubectl get pods -n staging -o jsonpath={.items[*].spec.containers[*].name}")))
        self.assertIn("SYNCED", str(shell.run("istioctl proxy-status")))
        shell.run("istioctl uninstall --purge -y")
        self.assertNotIn("istiod", str(shell.run("kubectl get pods -A")))
