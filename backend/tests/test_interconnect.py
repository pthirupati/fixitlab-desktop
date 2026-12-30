"""One environment, several technologies: a change made in one console through its HTTP route is seen in another
console or in the terminal (docs/INTEGRATION.md). Every console starts from its seeded state, as a learner finds it."""

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from rest_framework.test import APIClient

from apps.itsm import company
from apps.labs.models import LabSession
from apps.labs.provisioner.simulation import company_env
from apps.labs.provisioner.simulation.rhel_shell import RHELShell
from apps.question_bank.models import Scenario

from .test_sim_store import GRADED_SLUG, LOCMEM, SimStoreTestCase


# These tests follow a change from one technology to another; change control has its own tests (test_change_policy).
_UNGOVERNED = override_settings(ITSM_CHANGE_CONTROL=False)


def setUpModule():
    _UNGOVERNED.enable()


def tearDownModule():
    _UNGOVERNED.disable()


@override_settings(CACHES=LOCMEM)
class EnvironmentCase(SimStoreTestCase):
    slug = ""

    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_superuser("ops", "ops@example.com", "pass12345")
        if self.slug:
            self.scenario = Scenario.objects.create(title=self.slug, slug=self.slug, technology=self.tech,
                                                    description="x", is_active=True)
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.sid = str(self._session().id)

    def url(self, console: str) -> str:
        return f"/api/vmware/{console + '/' if console else ''}sessions/{self.sid}/"

    def open(self, console: str) -> dict:
        response = self.client.get(self.url(console))
        self.assertEqual(response.status_code, 200, response.content)
        return response.data

    def act(self, console: str, action: str, payload: dict | None = None, ok: bool = True) -> dict:
        response = self.client.post(self.url(console) + "action/", {"action": action, "payload": payload or {}},
                                    format="json")
        if ok:
            self.assertEqual(response.status_code, 200, response.content)
            self.assertTrue(response.data.get("ok"), response.data)
        return response.data

    def shell(self) -> RHELShell:
        shell = RHELShell(hostname="rhel-app01")
        shell.state.session_id = self.sid
        return shell

    def floor_power(self, asset: str, mode: str) -> None:
        self.act("datacenter", "bmc_power", {"asset_id": asset, "mode": mode})

    def node(self, name: str) -> str:
        return next(n["status"] for n in self.open("k8s")["cluster"]["nodes"] if n["name"] == name)


class MachineDownTests(EnvironmentCase):
    def test_a_seeded_fault_is_not_carried_into_other_technologies(self):
        self.open("datacenter")  # web-prod-02 starts powered off on the floor
        self.open("")
        self.assertEqual(company_env.outages(self.sid), [])

    def test_a_vm_powered_off_in_vcenter_is_unreachable_from_the_terminal_until_it_is_back(self):
        self.open("")
        self.act("", "power_off", {"vm_name": "api-prod-01"})
        cache.clear()  # as after an app update
        self.assertIn("vmware reports api-prod-01 down", self.shell().run("ssh root@api-prod-01"))
        self.assertIn("Unreachable", str(self.shell().run("ping -c 1 api-prod-01")))
        self.act("", "power_on", {"vm_name": "api-prod-01"})
        self.assertIsNone(company_env.outage(self.sid, "api-prod-01"))

    def test_a_server_failed_on_the_floor_takes_its_cluster_node_down(self):
        self.open("datacenter")
        self.assertEqual(self.node("node2"), "Ready")
        self.floor_power("srv-r05-u10", "off")  # app-prod-01 runs node2
        self.assertEqual(self.node("node2"), "NotReady")
        self.floor_power("srv-r05-u10", "on")
        self.assertEqual(self.node("node2"), "Ready")

    def test_an_agent_backup_of_a_powered_off_server_fails_and_says_why(self):
        self.open("datacenter")
        self.floor_power("srv-r02-u10", "off")
        self.act("commvault", "login", {"user": "admin"})
        self.act("commvault", "run_backup", {"client": "db-prod-01"})
        jobs = self.open("commvault")["state"]["jobs"]
        self.assertTrue(any("datacenter reports db-prod-01 down" in str(j) for j in jobs), jobs[:2])


class GradedClusterTests(EnvironmentCase):
    slug = GRADED_SLUG

    def test_the_graded_cluster_follows_the_floor_and_recovers(self):
        self.open("datacenter")
        self.assertEqual(self.node("worker-1"), "Ready")
        self.floor_power("srv-r05-u10", "off")
        self.assertEqual(self.node("worker-1"), "NotReady")
        self.floor_power("srv-r05-u10", "on")
        self.assertEqual(self.node("worker-1"), "Ready")


class DomainTests(EnvironmentCase):
    def test_an_account_made_in_active_directory_is_known_on_the_linux_server(self):
        self.open("windows")
        shell = self.shell()
        self.assertIn("no such user", shell.run("id priya"))
        self.act("windows", "create_ad_user", {"name": "priya"})
        self.assertIn("domain users", shell.run("id priya"))
        self.assertIn("priya:*:", shell.run("getent passwd priya"))
        self.act("windows", "disable_ad_user", {"user": "priya"})
        self.assertIn("account disabled in Active Directory", shell.run("ssh priya@rhel-app01"))

    def test_a_dns_record_made_on_the_domain_resolves_in_the_terminal(self):
        self.open("windows")
        shell = self.shell()
        self.assertIn("NXDOMAIN", shell.run("nslookup billing.lab.local"))
        self.act("windows", "dns_add_record",
                 {"name": "billing", "type": "A", "data": "10.20.30.77", "zone": "lab.local"})
        self.assertIn("10.20.30.77", shell.run("nslookup billing.lab.local"))
        self.assertIn("10.20.30.77", str(shell.run("ping -c 1 billing.lab.local")))


class CloudFirewallTests(EnvironmentCase):
    def test_removing_the_ssh_rule_of_a_security_group_closes_the_terminal_out(self):
        vm = self.open("azure")["state"]["vms"][0]
        self.assertEqual(company_env.ssh_firewall(self.sid, vm["private_ip"]), "")
        self.act("azure", "login", {"user": "admin"})
        self.act("azure", "remove_nsg_rule", {"nsg_name": vm["nsg"], "name": "AllowSSH"})
        out = self.shell().run(f"ssh azureuser@{vm['private_ip']}")
        self.assertIn("Connection timed out", out)
        self.assertIn("DenyAllInbound", out)


class InFlightTests(EnvironmentCase):
    def test_a_disk_added_in_vcenter_and_not_yet_rescanned_survives_an_app_update(self):
        self.open("")
        self.act("", "add_disk", {"vm_name": "web-prod-01", "size_gb": 25})  # it starts powered off here
        cache.clear()
        self.act("", "power_on", {"vm_name": "web-prod-01"})
        shell = RHELShell(hostname="web-prod-01")  # the VM that was given the disk
        shell.state.session_id = self.sid
        shell.run('echo "- - -" > /sys/class/scsi_host/host0/scan')
        self.assertIn("25G", shell.run("lsblk"))

    def test_an_injected_fault_survives_an_app_update(self):
        from apps.labs.provisioner.simulation import chaos_engine

        chaos_engine.inject(self.sid, "drop_nic", "eth0")
        cache.clear()
        self.assertEqual([f["target"] for f in chaos_engine.list_faults(self.sid, active_only=True)], ["eth0"])


class ProtectionTests(EnvironmentCase):
    def protection(self) -> dict:
        return {(p["kind"], p["name"]): p["protected"] for p in company.snapshot(self.user)["protection"]}

    def test_a_cloud_snapshot_protects_the_disk_in_the_company_view(self):
        LabSession.objects.filter(id=self.sid).update(status="RUNNING")
        volume = self.open("aws")["state"]["volumes"][0]["id"]
        self.assertFalse(self.protection()[("disk", volume)])
        self.act("aws", "create_snapshot", {"volume_id": volume})
        self.assertTrue(self.protection()[("disk", volume)])
