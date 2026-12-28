"""A disk a ticket names must be a disk the learner can see in the lab terminal."""
import re

from django.test import SimpleTestCase

from apps.labs.provisioner.simulation import linux_world
from apps.labs.provisioner.simulation.block_view import nodes, split_partition
from apps.labs.provisioner.simulation.rhel_shell import RHELShell
from apps.labs.provisioner.simulation.server_identity import _scenarios_root

DEVICE = re.compile(r"/dev/(?:sd[b-z]\d*|nvme\dn\d(?:p\d)?|vd[b-z]\d*|xvd[b-z]\d*)\b")
# Tickets where the learner adds the disk in vCenter first, so the guest cannot have it yet.
ADDED_IN_VCENTER = {
    "linux-datastore-full-add-disk-vmware",
    "linux-lvm-extend-vmware-disk-reboot",
    "linux-lvm-extend-vmware-disk-rescan",
}


def _scenarios():
    root = _scenarios_root()
    for tech in ("linux", "rhel-linux", "shell-script"):
        yield from sorted(root.glob(f"{tech}/*/scenario.yaml"))


class NamedDeviceSweepTests(SimpleTestCase):
    def test_every_disk_a_linux_scenario_names_exists_in_its_terminal(self):
        checked = 0
        for path in _scenarios():
            slug = path.parent.name
            named = set(DEVICE.findall(path.read_text(encoding="utf-8")))
            if not named or slug in ADDED_IN_VCENTER:
                continue
            checked += 1
            with self.subTest(slug=slug):
                shell = RHELShell(scenario_slug=slug)
                state = shell.state
                pending = ((state.__dict__.get("lx") or {}).get("px") or {}).get("rescan") or {}
                waiting = set(state.hidden_block_devices) | {pending.get("dev")}
                listed = str(shell.run("lsblk -p"))
                # A partition the learner is asked to create is fine as long as its disk is there.
                for disk in sorted({split_partition(d)[0] for d in named}):
                    if disk not in waiting:
                        self.assertIn(disk, listed, f"{slug} names {disk}")
                for device in sorted(named & set((state.__dict__.get("lx") or {}).get("blk") or {})):
                    self.assertIn(device, listed, f"{slug} declares {device}")
        self.assertGreater(checked, 20)


class NewPartitionTests(SimpleTestCase):
    def setUp(self):
        self.shell = RHELShell(scenario_slug="linux-disk-create-filesystem")
        linux_world.install(self.shell)  # as the lab engine does: mkfs and mount belong to the Linux world

    def test_lsblk_and_fdisk_show_the_new_partition_and_its_disk(self):
        table = nodes(self.shell.state)
        self.assertEqual(table["/dev/sdi1"]["parent"], "/dev/sdi")
        self.assertEqual(table["/dev/sdi"]["size"], table["/dev/sdi1"]["size"])
        self.assertIn("sdi1", str(self.shell.run("lsblk")))
        self.assertIn("/dev/sdi1", str(self.shell.run("fdisk -l")))

    def test_lsblk_follows_mkfs_and_mount(self):
        self.shell.run("mkfs.ext4 /dev/sdi1")
        self.shell.run("mkdir -p /srv/scratch")
        self.shell.run("mount /dev/sdi1 /srv/scratch")
        out = str(self.shell.run("lsblk -f /dev/sdi1"))
        self.assertIn("ext4", out)
        self.assertIn("/srv/scratch", out)

    def test_unknown_device_is_an_error(self):
        self.assertIn("not a block device", str(self.shell.run("lsblk /dev/sdz")))
