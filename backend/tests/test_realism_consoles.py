"""Consequence probes for the cloud, storage, backup, Windows, data center, network and VMware consoles: remove, stop,
detach or disconnect something, then read it back from every view and shell (docs/REALISM.md)."""
import uuid
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase

from tests.test_docker_labs import SLUGS as DOCKER_SLUGS

from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
from apps.vmware_sim import (azure_engine, commvault_engine, datacenter_engine, dellemc_engine, docker_engine,
                             engine as vmware_engine, gcp_engine, k8s_engine, netapp_engine, netlab_engine, windows_engine)


class _Probe(SimpleTestCase):
    engine = None

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())

    def open(self, slug=""):
        self.engine.get_state(self.sid, slug)
        self.engine.apply_action(self.sid, "login", {})

    def act(self, action, ok=True, **payload):
        res = self.engine.apply_action(self.sid, action, payload)
        self.assertEqual(bool(res.get("ok")), ok, f"{action} {payload}: {res}")
        return res

    def state(self):
        return self.engine.get_state(self.sid)["state"]

    def terminal(self):
        shell = UnifiedSimulationEngine(scenario_slug="", simulation_type="rhel").shell
        shell.state.session_id = self.sid
        return shell


class Azure(_Probe):
    engine = azure_engine

    def test_delete_vm_frees_its_disks_and_public_address(self):
        self.open()
        self.act("create_vm", name="probe")
        self.act("delete_vm", vm_name="probe")
        state = self.state()
        self.assertNotIn("probe", [v["name"] for v in state["vms"]])
        self.assertEqual([p for p in state["public_ips"] if p.get("attached_to") == "probe"], [])
        self.assertEqual([d for d in state["disks"] if d.get("attached_to") == "probe"], [])
        self.act("delete_resource", kind="public_ip", name="pip-probe")

    def test_a_stopped_vm_cannot_be_restarted(self):
        self.open()
        name = self.state()["vms"][0]["name"]
        self.act("stop_vm", vm_name=name)
        self.assertIn("Cannot restart", self.act("restart_vm", ok=False, vm_name=name)["error"])


class Gcp(_Probe):
    engine = gcp_engine

    def test_delete_instance_takes_the_boot_disk_and_keeps_data_disks(self):
        self.open()
        name = self.state()["instances"][0]["name"]
        self.act("delete_instance", instance_name=name)
        disks = {d["name"]: d for d in self.state()["disks"]}
        self.assertNotIn(name, disks)
        self.assertIn("disk-data-unattached", disks)

    def test_a_stopped_instance_cannot_be_reset(self):
        self.open()
        name = self.state()["instances"][0]["name"]
        self.act("stop_instance", instance_name=name)
        self.assertIn("not ready", self.act("reset_instance", ok=False, instance_name=name)["error"])


class NetApp(_Probe):
    engine = netapp_engine

    def test_a_lun_the_array_stops_serving_leaves_the_host_at_the_next_rescan(self):
        self.open()
        self.act("mount_lun", path="/vol/vol_db_data/lun0")
        shell = self.terminal()
        shell.state.reveal_hidden_disks()
        self.assertIn("netapp0", str(shell.run("lsblk")))
        self.act("offline_volume", name="vol_db_data")
        shell.state.reveal_hidden_disks()
        self.assertNotIn("netapp0", str(shell.run("lsblk")))
        self.act("online_volume", name="vol_db_data")
        shell.state.reveal_hidden_disks()
        self.assertIn("netapp0", str(shell.run("lsblk")))


class DellEmc(_Probe):
    engine = dellemc_engine

    def test_unmasking_removes_the_device_from_the_host(self):
        self.open()
        self.act("create_volume", size_gb=10, storage_group="SG_web_prod")
        shell = self.terminal()
        shell.state.reveal_hidden_disks()
        self.assertIn("sdx", str(shell.run("lsblk")))
        self.act("delete_masking_view", name="MV_web01")
        shell.state.reveal_hidden_disks()
        self.assertNotIn("sdx", str(shell.run("lsblk")))


class Commvault(_Probe):
    engine = commvault_engine

    def test_restored_files_have_their_content(self):
        self.open("commvault-restore-web01")
        res = self.act("run_restore", client="web01")
        landed = commvault_engine._load(self.sid)["state"]["jobs"]  # noqa: SLF001
        path = next(iter(next(j for j in landed if j["id"] == res["job_id"])["materialised"]))
        shell = self.terminal()
        shell.state.reveal_hidden_disks()
        self.assertIn("web01:", str(shell.run(f"cat {path}")))

    def test_restore_to_an_offline_client_is_refused(self):
        self.open()
        offline = next(c["name"] for c in self.state()["clients"] if c.get("status") == "offline")
        res = self.act("run_restore", ok=False, client="web01", dest_client=offline)
        self.assertIn("Cannot restore", res["error"])


class Windows(_Probe):
    engine = windows_engine

    def test_disabled_and_deleted_accounts_cannot_sign_in(self):
        self.open()
        self.act("disable_ad_user", user="jsmith")
        self.assertIn("disabled", self.act("login", ok=False, user="CORP\\jsmith")["error"])
        self.act("delete_ad_user", user="agarcia")
        self.act("login", ok=False, user="agarcia")

    def test_a_removed_role_takes_its_service_with_it(self):
        self.open()
        self.act("uninstall_role", role="DNS")
        self.act("start_service", ok=False, service="DNS")
        self.assertNotIn("DNS Server", windows_engine.run_command(self.sid, "Get-Service")["stdout"])
        self.act("install_role", role="DNS")
        self.assertIn("DNS Server", windows_engine.run_command(self.sid, "Get-Service")["stdout"])

    def test_unsupported_command_says_so(self):
        self.open()
        res = windows_engine.run_command(self.sid, "Restart-Computer")
        self.assertNotEqual(res["rc"], 0)


class DataCenter(_Probe):
    engine = datacenter_engine

    def sh(self, line, host=""):
        return self.act("aihall_exec", line=line, host=host)

    def test_reboot_resets_uptime(self):
        self.open("dc-dimm-ecc-replace")
        host = self.sh("ssh 10.40.0.11")["host"]
        self.assertIn("12 days", self.sh("uptime", host)["output"])
        self.sh("reboot", host)
        host = self.sh("ssh 10.40.0.11")["host"]
        self.assertIn("up 0 min", self.sh("uptime", host)["output"])


class NetworkLab(_Probe):
    engine = netlab_engine

    def cli(self, device, *lines):
        return "\n".join(self.act("cli", device=device, line=line)["output"] for line in lines)

    def test_shutdown_is_seen_and_an_unsaved_change_is_lost_on_reload(self):
        self.engine.get_state(self.sid, "net-static-route-typo")
        self.cli("R1", "enable", "configure terminal", "interface gi0/0", "shutdown", "end")
        self.assertIn("administratively down", self.cli("R1", "show ip interface brief"))
        self.assertNotIn("GigabitEthernet0/0", self.cli("R1", "show ip route"))
        self.cli("R1", "reload", "")
        self.assertNotIn("administratively down", self.cli("R1", "enable", "show ip interface brief"))


class Docker(_Probe):
    engine = docker_engine

    def cli(self, line):
        return self.act("cli", line=line)

    def test_graded_lab_engine_shows_consequences(self):
        self.engine.get_state(self.sid, DOCKER_SLUGS[0])
        self.cli("docker run -d --name probe -p 18080:80 -v probedata:/data nginx")
        self.assertIn("in use", self.cli("docker volume rm probedata")["output"])
        self.cli("docker stop probe")
        self.assertNotIn("probe", self.cli("docker ps")["output"])
        self.assertNotEqual(self.cli("docker exec probe ls")["exit"], 0)
        self.cli("docker rm probe")
        self.assertNotIn("probe", self.cli("docker ps -a --format '{{.Names}}'")["output"].split())


class Kubernetes(_Probe):
    engine = k8s_engine

    def kubectl(self, line):
        return k8s_engine.run_command(self.sid, line)["output"]

    def test_graded_cluster_shows_consequences(self):
        self.engine.get_state(self.sid, "k8s-crashloop-bad-command")
        self.kubectl("kubectl create deployment probe --image=nginx --replicas=2")
        self.kubectl("kubectl expose deployment probe --port=80")
        self.assertIn("2/2", self.kubectl("kubectl get deployment probe"))
        self.assertEqual(self.kubectl("kubectl get endpoints probe").count(":80"), 2)
        self.kubectl("kubectl delete pod -l app=probe")
        self.assertIn("2/2", self.kubectl("kubectl get deployment probe"))
        self.kubectl("kubectl scale deployment probe --replicas=0")
        self.assertNotIn(":80", self.kubectl("kubectl get endpoints probe"))
        self.kubectl("kubectl delete deployment probe")
        self.assertNotIn("probe-", self.kubectl("kubectl get pods"))


class VMware(_Probe):
    engine = vmware_engine

    def state(self):
        return self.engine.get_state(self.sid)["inventory"]

    def test_delete_vm_frees_the_datastore_and_the_guest_is_gone(self):
        self.open()
        vm = self.state()["vms"][0]
        free = next(d for d in self.state()["datastores"] if d["id"] == vm["datastore_id"])["free_gb"]
        if vm["power"] == "poweredOn":
            self.act("power_off", vm_id=vm["id"])
        self.act("guest_exec", ok=False, vm_id=vm["id"], command="uptime")
        self.act("delete_vm", vm_id=vm["id"])
        state = self.state()
        self.assertNotIn(vm["id"], [v["id"] for v in state["vms"]])
        self.assertGreater(next(d for d in state["datastores"] if d["id"] == vm["datastore_id"])["free_gb"], free)
        self.act("power_on", ok=False, vm_id=vm["id"])


class AzureGradedPower(SimpleTestCase):
    def test_power_operations_reach_the_lab_server(self):
        from apps.vmware_sim import azure_ops
        vm = {"name": "vm1", "private_ip": "10.0.0.4", "power_state": "running"}
        with mock.patch.object(azure_ops.company_env, "lab_machine", return_value=True), \
                mock.patch("apps.labs.provisioner.simulation.azure_bridge.record_vm_power") as record:
            azure_ops.op_vm_power({"vms": [vm], "public_ips": []}, {"vm_name": "vm1"}, mode="restart", session_id="s1")
        record.assert_called_once_with("s1", "restart")
