"""Fourth round of docs/INTEGRATION.md: monitoring follows what went down, GPU figures from the DCGM exporter, ITSM team
actions that show in the consoles, deployments that reach the Kubernetes console, and the platform cells not yet
asserted. Each test changes one technology and observes another."""

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.itsm.engine import run_team_action
from apps.labs.provisioner.simulation import company_env, company_machines, sim_store
from apps.labs.provisioner.simulation.rhel_shell import RHELShell
from apps.labs.provisioner.simulation.server_identity import upsert_server
from apps.vmware_sim import cicd_cmds, dcgpu_engine, fabric_k8s, monitoring_engine
from apps.vmware_sim.dcgpu_labs import LABS as DCGPU_LABS

from .test_interconnect import EnvironmentCase
from .test_platform_guest import GuestCase
from .test_sim_store import LOCMEM

SCAN = 'echo "- - -" > /sys/class/scsi_host/host0/scan'


# These tests follow a change from one technology to another; change control has its own tests (test_change_policy).
_UNGOVERNED = override_settings(ITSM_CHANGE_CONTROL=False)


def setUpModule():
    _UNGOVERNED.enable()


def tearDownModule():
    _UNGOVERNED.disable()


class Case(GuestCase):
    def targets(self) -> dict:
        data = self.open("monitoring")
        return {(t.get("job"), t["labels"].get("host") or t["instance"]): t
                for t in data.get("state", data)["prometheus"]["targets"]}


@override_settings(CACHES=LOCMEM)
class MonitoringFollowsOutagesTests(Case):
    def test_a_server_seeded_off_is_not_carried_but_one_that_goes_down_is(self):
        self.open("datacenter")  # web-prod-02 starts powered off on the floor
        self.assertEqual(self.targets()[("node", "web-prod-02")]["health"], "up")
        self.assertEqual(company_machines.find(self.sid, "web-prod-02")["status"], "up")
        self.floor_power("srv-r05-u10", "off")
        self.assertEqual(self.targets()[("node", "app-prod-01")]["health"], "down")
        self.assertEqual(company_machines.find(self.sid, "app-prod-01")["status"], "down")
        self.floor_power("srv-r05-u10", "on")
        self.assertEqual(self.targets()[("node", "app-prod-01")]["health"], "up")

    def test_a_query_over_a_range_returns_a_series(self):
        self.open("monitoring")
        result = self.act("monitoring", "query_range", {"expr": "node_memory_MemAvailable_bytes"})["result"]
        values = result["data"]["result"][0]["values"]
        self.assertEqual(len(values), 25)
        self.assertGreater(len({v for _, v in values}), 1)

    def test_the_gpu_hall_is_scraped_through_the_dcgm_exporter(self):
        slug = sorted(DCGPU_LABS.labs)[0]
        dcgpu_engine.get_state(self.sid, slug)
        monitoring_engine.get_state(self.sid)
        rows = monitoring_engine.apply_action(self.sid, "query", {"expr": "DCGM_FI_DEV_GPU_TEMP"})["result"]["data"]["result"]
        self.assertTrue(rows, slug)
        self.assertEqual(rows[0]["metric"]["job"], "dcgm-exporter")
        self.assertIn("gpu", rows[0]["metric"])
        jobs = {job for job, _ in self.targets()}
        self.assertIn("dcgm-exporter", jobs)


@override_settings(CACHES=LOCMEM)
class TeamActionTests(Case):
    def vm(self, name: str = "web-prod-01") -> dict:
        return next(v for v in self.open("")["inventory"]["vms"] if v["name"] == name)

    def test_a_disk_and_an_adapter_from_a_ticket_are_in_vcenter_and_in_the_guest(self):
        adapters = len(self.vm()["nics"])
        self.assertTrue(run_team_action("add_disk", self.sid, {"size_gb": 37}).ok)
        self.assertTrue(run_team_action("add_nic", self.sid, {"ip": "10.0.0.44/24"}).ok)
        self.assertIn(37, [d["capacity_gb"] for d in self.vm()["disks"]])
        self.assertEqual(len(self.vm()["nics"]), adapters + 1)
        shell = RHELShell(hostname="web-prod-01")
        shell.state.session_id = self.sid
        shell.run(SCAN)
        self.assertIn("37G", shell.run("lsblk"))
        self.assertIn("10.0.0.44", shell.run("ip addr"))

    def test_a_restore_with_no_live_terminal_is_kept_until_the_next_rescan(self):
        outcome = run_team_action("restore_file", self.sid, {"path": "/srv/app/orders.db", "content": "rows\n"})
        self.assertTrue(outcome.result["staged"])
        shell = self.shell()
        shell.run(SCAN)
        self.assertIn("rows", shell.run("cat /srv/app/orders.db"))

    def test_opening_a_port_removes_the_refusal_of_the_cloud_rules(self):
        vm = self.open("azure")["state"]["vms"][0]
        upsert_server(self.sid, {"id": "az-lab", "hostname": vm["name"], "primary_ip": vm["private_ip"],
                                 "tags": {"role": "primary"}}, source="test")
        self.act("azure", "login", {"user": "admin"})
        self.act("azure", "remove_nsg_rule", {"nsg_name": vm["nsg"], "name": "AllowSSH"})
        self.assertTrue(company_env.ssh_firewall(self.sid, vm["private_ip"]))
        outcome = run_team_action("open_port", self.sid, {"port": 22})
        self.assertIn("Azure network security group", outcome.result["opened_in"])
        self.assertEqual(company_env.ssh_firewall(self.sid, vm["private_ip"]), "")


@override_settings(CACHES=LOCMEM)
class DeploymentReachTests(Case):
    def deployments(self) -> dict:
        return {(d["namespace"], d["name"]): d for d in self.open("k8s")["cluster"]["deployments"]}

    def test_what_the_mesh_console_deploys_is_listed_in_the_kubernetes_console(self):
        before = self.deployments()
        world = self.open("mesh")
        self.assertEqual(set(self.deployments()), set(before))  # opening a console deploys nothing
        self.act("mesh", "run_command", {"command": "kubectl rollout restart deployment -n shop"})
        after = self.deployments()
        mirrored = [d for d in after.values() if d.get("source") == "mesh"]
        self.assertTrue(mirrored, world["views"])
        self.assertEqual(mirrored[0]["readyReplicas"], mirrored[0]["replicas"])
        self.assertIn("mesh", {r["engine"] for r in sim_store.resources(self.sid)})

    def test_a_workload_that_starts_broken_is_not_carried_and_one_that_breaks_later_shows_it(self):
        state = {"nodes": [{"name": "node1", "status": "Ready"}], "deployments": [], "pods": [], "namespaces": []}
        work = {"name": "api", "namespace": "production", "replicas": 2, "ready": 0, "healthy": False,
                "image": "app:1", "source": "cicd"}
        self.assertFalse(fabric_k8s._apply(state, work))  # noqa: SLF001
        self.assertTrue(fabric_k8s._apply(state, {**work, "ready": 2, "healthy": True}))  # noqa: SLF001
        self.assertTrue(fabric_k8s._apply(state, work))  # noqa: SLF001
        self.assertEqual(state["deployments"][0]["readyReplicas"], 0)
        self.assertEqual([p["phase"] for p in state["pods"]], ["Pending", "Pending"])


@override_settings(CACHES=LOCMEM)
class HostAndBackupTests(Case):
    def test_the_docker_daemon_is_unreachable_while_its_machine_is_down(self):
        self.open("datacenter")
        self.open("docker")
        self.floor_power("srv-r05-u10", "off")
        response = self.client.post(self.url("docker") + "action/", {"action": "login", "payload": {}}, format="json")
        self.assertEqual(response.status_code, 503, response.content)
        self.assertIn("Cannot connect to the Docker daemon", response.json()["error"])
        self.floor_power("srv-r05-u10", "on")
        self.act("docker", "login", {})

    def test_any_commcell_discovers_the_machines_of_an_open_vcenter(self):
        self.open("")
        clients = self.open("commvault")["state"]["clients"]
        self.assertIn("VMware", {c.get("source") for c in clients})

    def test_a_running_vm_reads_the_same_after_the_same_actions(self):
        self.open("")
        figures = []
        for _ in range(2):
            self.act("", "power_off", {"vm_name": "api-prod-01"})
            self.act("", "power_on", {"vm_name": "api-prod-01"})
            vm = next(v for v in self.open("")["inventory"]["vms"] if v["name"] == "api-prod-01")
            figures.append((vm["mem_pct"], vm["disk_io_mbps"]))
        self.assertEqual(figures[0], figures[1])


@override_settings(CACHES=LOCMEM)
class RemainingAdapterCellTests(Case):
    def test_vsphere_adapter_add_and_remove_on_the_lab_vm(self):
        vm = next(v for v in self.open("")["inventory"]["vms"] if v["name"] == "web-prod-01")
        self.act("", "power_on", {"vm_name": "web-prod-01"}, ok=False)
        shell = RHELShell(hostname="web-prod-01")
        shell.state.session_id = self.sid
        shell.run("true")
        links = len(shell.state.network_ifs)
        self.act("", "add_nic", {"vm_name": "web-prod-01"})
        shell.run(SCAN)
        self.assertEqual(len(shell.state.network_ifs), links + 1)
        nics = next(v for v in self.open("")["inventory"]["vms"] if v["name"] == "web-prod-01")["nics"]
        added = next(n for n in nics if n["id"] not in {x["id"] for x in vm["nics"]})
        self.act("", "remove_nic", {"vm_name": "web-prod-01", "nic_id": added["id"]})
        shell.run(SCAN)
        self.assertEqual(len(shell.state.network_ifs), links)

    def detach_after_attach(self, console, shell, attach, attach_payload, detach, detach_payload, around=()):
        stop, start = around or (None, None)
        if stop:
            self.act(console, *stop)
        nic = self.act(console, attach, attach_payload)
        if start:
            self.act(console, *start)
        self.assertIn(nic["ip"], shell.run("ip addr"))
        if stop:
            self.act(console, *stop)
        self.act(console, detach, {**detach_payload, "nic": nic["interface_id"]})
        if start:
            self.act(console, *start)
        self.assertNotIn(nic["ip"], shell.run("ip addr"))

    def test_azure_detach_nic(self):
        name = self.open("azure")["state"]["vms"][0]["name"]
        self.act("azure", "login", {"user": "admin"})
        shell = self.login(name)
        self.detach_after_attach("azure", shell, "attach_nic", {"vm_name": name}, "detach_nic", {"vm_name": name},
                                 (("vm_action", {"vm_name": name, "op": "stop"}),
                                  ("vm_action", {"vm_name": name, "op": "start"})))

    def test_gcp_remove_network_interface(self):
        name = self.open("gcp")["state"]["instances"][0]["name"]
        self.act("gcp", "login", {"user": "admin"})
        shell = self.login(name)
        self.detach_after_attach("gcp", shell, "add_network_interface", {"instance_name": name},
                                 "remove_network_interface", {"instance_name": name},
                                 (("stop_instance", {"instance_name": name}),
                                  ("start_instance", {"instance_name": name})))

    def test_openstack_detach_interface(self):
        name = self.open("openstack")["state"]["instances"][0]["name"]
        self.act("openstack", "login", {"user": "admin"})
        shell = self.login(name)
        self.detach_after_attach("openstack", shell, "attach_interface", {"name": name}, "detach_interface",
                                 {"name": name})


@override_settings(CACHES=LOCMEM)
class DirectorySessionTests(Case):
    def post(self, console: str, action: str, payload: dict | None = None):
        return self.client.post(self.url(console) + "action/", {"action": action, "payload": payload or {}},
                                format="json")

    def sign_in(self, *consoles):
        self.open("windows")
        self.act("windows", "create_ad_user", {"name": "ravi"})
        for console in consoles:
            self.open(console)
            self.assertEqual(self.post(console, "login", {"user": "ravi"}).status_code, 200, console)

    def test_a_console_without_a_sign_out_of_its_own_can_leave_the_directory_account(self):
        self.sign_in("", "aws")
        self.act("windows", "disable_ad_user", {"name": "ravi"})
        for console, action in (("", "logout"), ("aws", "sign_out")):
            with self.subTest(console=console or "vmware"):
                self.assertEqual(self.client.get(self.url(console)).status_code, 403)
                response = self.post(console, action)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertTrue(response.json()["ok"])
                self.assertEqual(self.client.get(self.url(console)).status_code, 200)

    def test_a_disabled_account_cannot_view_a_console(self):
        self.sign_in("commvault", "awx", "monitoring")
        self.act("windows", "disable_ad_user", {"name": "ravi"})
        for console in ("commvault", "awx", "monitoring"):
            with self.subTest(console=console):
                response = self.client.get(self.url(console))
                self.assertEqual(response.status_code, 403, response.content)
                self.assertEqual(response.json()["code"], "directory_account_refused")


@override_settings(CACHES=LOCMEM)
class BmcChangeControlTests(Case):
    def test_the_floor_bmc_power_control_is_change_controlled_in_the_console(self):
        self.open("datacenter")
        cache.set(f"change_gate:{self.sid}", {"required": ["poweroff"], "approved": [], "number": "INC1"}, 60)
        payload = {"asset_id": "srv-r05-u10", "mode": "off"}
        response = self.client.post(self.url("datacenter") + "action/", {"action": "bmc_power", "payload": payload},
                                    format="json")
        self.assertEqual(response.status_code, 400, response.content)
        self.assertIn("Change control", response.json()["error"])
        self.floor_power("srv-r05-u10", "on")  # powering on changes nothing that needs approval


class ModelLimitTests(SimpleTestCase):
    def test_a_pipeline_step_that_would_run_python_says_it_cannot(self):
        said = []

        class Ctx:
            def emit(self, line):
                said.append(line)

        self.assertEqual(cicd_cmds.cmd_python(Ctx(), ["-m", "pytest"], "")[0], 127)
        self.assertIn("does not execute Python", said[0])
