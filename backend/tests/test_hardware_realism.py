"""A machine is one machine: its faults, its power and its boots read the same in every view that shows it
(docs/INTEGRATION.md)."""
import time
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.itsm import policy
from apps.labs.provisioner.simulation import hw_faults
from apps.labs.provisioner.simulation.company_env import PLACEMENT
from apps.labs.provisioner.simulation.k8s_cluster import K8sCluster
from apps.labs.provisioner.simulation.rhel_shell import RHELShell
from apps.vmware_sim import azure_engine, datacenter_engine, gcp_engine, gpu_engine, gpu_stack, k8s_engine

from .test_platform_guest import GuestCase
from .test_sim_store import LOCMEM

HOST = "gpu-node-07"
SLUG = "gn-xid79-drain-cycle"


@override_settings(CACHES=LOCMEM)
class GpuNodeInTheCompanyClusterTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        gpu_engine.get_state(self.sid, SLUG)

    def node(self, line: str) -> str:
        res = gpu_engine.apply_action(self.sid, "cli", {"line": line})
        self.assertTrue(res["ok"], res)
        return res["output"].strip()

    def console(self, line: str) -> str:
        return k8s_engine.run_command(self.sid, line, SLUG)["output"]

    def floor(self, action: str, **payload) -> dict:
        servers = datacenter_engine.get_state(self.sid)["state"]["servers"]
        asset = next(s["id"] for s in servers if s["hostname"] == HOST)
        res = datacenter_engine.apply_action(self.sid, action, {"asset_id": asset, **payload})
        self.assertTrue(res["ok"], res)
        return res

    def row(self, listing: str, name: str) -> list[str]:
        return next(line for line in listing.splitlines() if line.startswith(name)).split()

    def test_console_and_node_list_one_cluster(self):
        for listing in (self.console("kubectl get nodes"), self.node("kubectl get nodes")):
            for name in ("node1", "node2", "node3", HOST):
                self.row(listing, name)
        self.console(f"kubectl cordon {HOST}")
        self.assertIn("SchedulingDisabled", self.row(self.node("kubectl get nodes"), HOST)[1])
        self.console(f"kubectl uncordon {HOST}")
        self.node("kubectl cordon node2")
        self.assertIn("SchedulingDisabled", self.row(self.console("kubectl get nodes"), "node2")[1])

    def test_a_server_powered_off_at_the_floor_is_gone_from_every_view_until_it_boots_again(self):
        self.floor("bmc_power", mode="off")
        res = gpu_engine.apply_action(self.sid, "cli", {"line": "uptime"})
        self.assertEqual(res["exit"], 255)
        self.assertIn("No route to host", res["output"])
        self.assertIn("No route to host", self.console(f"ssh {HOST} uptime"))
        self.assertIn("NotReady", self.row(self.console("kubectl get nodes"), HOST)[1])
        self.assertIn("Chassis Power is off", self.node("ipmitool chassis power status"))
        self.floor("bmc_power", mode="on")
        self.assertIn(self.node("uptime -p"), ("up 0 days, 0 hours, 1 minutes", "up 0 days, 0 hours, 0 minutes"))
        self.assertNotIn("NotReady", self.row(self.console("kubectl get nodes"), HOST)[1])

    def test_powering_off_from_the_shell_switches_the_floor_server_off(self):
        self.node("poweroff")
        servers = datacenter_engine.get_state(self.sid)["state"]["servers"]
        self.assertEqual(next(s for s in servers if s["hostname"] == HOST)["power_state"], "off")
        self.node("ipmitool chassis power on")
        servers = datacenter_engine.get_state(self.sid)["state"]["servers"]
        self.assertEqual(next(s for s in servers if s["hostname"] == HOST)["power_state"], "on")

    def test_a_pod_on_a_lost_card_crashes_where_it_is_and_is_not_evicted(self):
        self.floor("bmc_power", mode="cycle")  # clears the lab's own fault
        self.node(f"kubectl uncordon {HOST}")
        S = gpu_engine._load(self.sid)["state"]  # noqa: SLF001
        gpu_stack.assign_devices(S)
        holder = next((p for p in S["k8s"]["pods"] if p.get("devices")), None)
        self.assertIsNotNone(holder, "the lab has no running GPU pod after the power cycle")
        self.floor("raise_hw_fault", kind="gpu_missing", gpu=holder["devices"][0])
        for listing in (self.node(f"kubectl get pod {holder['name']} -n {holder['ns']}"),
                        self.console(f"kubectl get pods -n {holder['ns']}")):
            self.assertIn("CrashLoopBackOff", " ".join(self.row(listing, holder["name"])), listing)


@override_settings(CACHES=LOCMEM)
class OlderClusterTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())

    def test_faults_of_any_server_reach_its_node(self):
        cluster = K8sCluster("k8s-pod-crashloop", session_id=self.sid)
        node = next(n for n in cluster.nodes if n.name in PLACEMENT and n.status == "Ready")
        host = PLACEMENT[node.name]
        ok, message, _ = hw_faults.raise_fault(self.sid, host, "nic")
        self.assertTrue(ok, message)
        cluster.sync_hardware()
        self.assertEqual(node.status, "NotReady")
        hw_faults.part_replaced(self.sid, host, "nic")
        cluster.sync_hardware()
        self.assertEqual(node.status, "Ready")
        ok, message, _ = hw_faults.raise_fault(self.sid, host, "fan")
        self.assertTrue(ok, message)
        cluster.sync_hardware()
        self.assertEqual(node.status, "Ready")
        self.assertIn("HardwareHealthy", cluster.describe_node(node.name))


class CatalogTests(SimpleTestCase):
    def test_terminal_and_console_offer_the_same_sizes(self):
        shell = RHELShell(hostname="rhel-app01")
        shell.state.session_id = str(uuid.uuid4())
        gce = str(shell.run("gcloud compute machine-types list"))
        az = str(shell.run("az vm list-sizes --location eastus -o table"))
        for name in gcp_engine.MACHINE_TYPES:
            self.assertIn(name, gce)
        for name in azure_engine.VM_SIZES:
            self.assertIn(name, az)

    def test_a_host_restart_is_a_major_action_wherever_it_is_typed(self):
        self.assertEqual(policy.classify_command("esxcli system shutdown reboot --reason patch"), ["reboot"])
        self.assertEqual(policy.classify_command("esxcli system shutdown poweroff --reason move"), ["poweroff"])
        self.assertEqual(policy.classify_action("datacenter", "hw_shell", {"command": "reboot"}), ["reboot"])
        self.assertEqual(policy.classify_action("vmware", "reboot_host"), ["reboot"])


@override_settings(CACHES=LOCMEM)
class HypervisorTests(GuestCase):
    def floor_server(self, name: str = "esxi-01") -> dict:
        return next(s for s in self.open("datacenter")["state"]["servers"] if s["hostname"] == name)

    def host(self, name: str = "esxi-01") -> dict:
        return next(h for h in self.open("")["inventory"]["hosts"] if h["name"].startswith(name))

    def test_a_host_rebooted_in_vcenter_boots_on_the_floor_too(self):
        self.open("")
        self.floor_server()
        ident = {"host_id": self.host()["id"]}
        refused = self.act("", "reboot_host", ident, ok=False)
        self.assertIn("maintenance mode", str(refused))
        self.act("", "enter_maintenance", ident)
        before = time.time()
        self.act("", "reboot_host", ident)
        self.assertGreaterEqual(self.floor_server()["booted_at"], before - 1)
        self.assertGreaterEqual(self.host()["booted_at"], before - 1)

    def test_host_power_at_the_floor_bmc_shows_in_vcenter(self):
        self.open("")
        asset = self.floor_server()["id"]
        self.floor_power(asset, "off")
        self.assertEqual(self.host()["status"], "notResponding")
        refused = self.act("", "reconnect_host", {"host_id": self.host()["id"]}, ok=False)
        self.assertIn("powered off", str(refused))
        self.floor_power(asset, "on")
        self.assertEqual(self.host()["status"], "connected")

    def test_a_reboot_typed_over_ssh_is_the_other_machines_reboot(self):
        self.open("")
        shell = self.login("api-prod-01")
        boot = shell.state.boot_time
        shell.run("echo '10.20.30.43 db-prod-01' >> /etc/hosts")
        shell._host_ips = {"10.20.30.43": "db-prod-01"}  # noqa: SLF001
        before = next(v for v in self.open("")["inventory"]["vms"] if v["name"] == "db-prod-01").get("boots") or 0
        shell.run("ssh root@db-prod-01")
        shell.run("reboot")
        after = next(v for v in self.open("")["inventory"]["vms"] if v["name"] == "db-prod-01").get("boots") or 0
        self.assertEqual(after, before + 1)
        shell.run("true")
        self.assertEqual(shell.state.hostname, "api-prod-01")
        self.assert_same_boot(shell, boot)
