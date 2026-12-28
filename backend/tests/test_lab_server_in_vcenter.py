"""A VMware-hosted Lab Server and its vCenter VM are one machine: hardware changed on one side shows on the other."""
from django.core.cache import cache
from django.test import TestCase

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation.shell import get_sim_session_by_resource
from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
from apps.question_bank.models import Technology
from apps.vmware_sim import engine as vmw
from tests import AuthMixin, ScenarioMixin

SLUG = "linux-disk-create-filesystem"


class LabServerInVcenterTests(TestCase, AuthMixin, ScenarioMixin):
    def setUp(self):
        cache.clear()
        tech, _ = Technology.objects.get_or_create(slug="linux", defaults={"name": "Linux"})
        scenario = self.create_scenario(tech=tech, slug=SLUG, simulation_type="rhel", lab_mode="simulation")
        session = LabSession.objects.create(user=self.create_user(), scenario=scenario, status="RUNNING")
        self.sid = str(session.id)
        self.provisioner = SimulationProvisioner()
        self.resource_id, _ = self.provisioner.provision(session)
        self.addCleanup(self.provisioner.terminate, self.resource_id)

    def run_line(self, line):
        return str(get_sim_session_by_resource(self.resource_id)["state"]["engine"].shell.run(line))

    def vm(self):
        inventory = vmw.get_state(self.sid, SLUG)["inventory"]
        return next(v for v in inventory["vms"] if v.get("lab_primary"))

    def act(self, action, **payload):
        result = vmw.apply_action(self.sid, action, {"vm_id": self.vm()["id"], **payload})
        self.assertTrue(result["ok"], result)
        return result

    def test_the_vm_has_the_servers_disks(self):
        vm = self.vm()
        self.assertEqual(vm["hostname"], "srv-63")
        self.assertEqual(sorted(d["capacity_gb"] for d in vm["disks"]), [10, 50])  # sda and the new sdi

    def test_a_disk_added_in_vcenter_appears_after_a_rescan_and_goes_when_removed(self):
        self.assertIn("/dev/sdc", self.act("add_disk", size_gb=25)["message"])
        self.assertNotIn("sdc", self.run_line("lsblk"))
        self.run_line('echo "- - -" > /sys/class/scsi_host/host0/scan')
        self.assertIn("sdc", self.run_line("lsblk"))
        self.run_line("mkfs.ext4 /dev/sdc")
        self.run_line("mkdir -p /mnt/new")
        self.run_line("mount /dev/sdc /mnt/new")
        self.assertIn("/mnt/new", self.run_line("lsblk"))

        disk = max(self.vm()["disks"], key=lambda d: d["scsi_unit"])
        self.act("edit_disk", disk_id=disk["id"], size_gb=40)
        self.assertIn("25G", self.run_line("lsblk /dev/sdc"))  # not before a rescan
        self.run_line("echo 1 > /sys/class/block/sdc/device/rescan")
        self.assertIn("40G", self.run_line("lsblk /dev/sdc"))

        self.act("remove_disk", disk_id=disk["id"])
        self.assertNotIn("sdc", self.run_line("lsblk"))
        self.assertNotIn("/mnt/new", self.run_line("df -h"))

    def test_cpu_and_memory_edits_reach_the_guest(self):
        self.act("power_off")
        self.act("edit_vm", cpu=8, memory_mb=8192)
        state = get_sim_session_by_resource(self.resource_id)["state"]["engine"].shell.state
        state.sync_hypervisor()
        self.assertEqual((state.cpu_count, state.mem_mb), (8, 8192))
        self.assertIn("8388608", state.read_file("/proc/meminfo"))
