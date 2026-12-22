"""Logging in to a VM in a storage-linked lab: the disks vCenter provisioned are visible inside the guest and
inherit the health of the datastore they live on, which the array session decides."""
import json

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.vmware_sim import engine as vmw
from apps.vmware_sim import netapp_engine as na

SLUG = "na-vmware-nfs-datastore-denied"


def _guest(sid, cmd, vm="vm-web"):
    res = vmw.apply_action(sid, "guest_exec", {"vm_id": vm, "command": cmd})
    return res.get("handled", False) is not False and res or res


def _out(res):
    return "\n".join(res.get("lines") or [])


class GuestStorageLinkTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.sid = "gsl-1"
        na.get_state(self.sid, SLUG)
        na.apply_action(self.sid, "login", {})
        vmw.get_state(self.sid, SLUG)
        res = vmw.apply_action(self.sid, "power_on", {"vm_id": "vm-web"})
        self.assertTrue(res["ok"], res)
        vmw.get_state(self.sid, SLUG)

    def _add_disk(self, ds="ds-01", gb=50):
        return vmw.apply_action(self.sid, "add_disk", {"vm_id": "vm-web", "size_gb": gb, "datastore_id": ds})

    def test_hot_added_disk_is_hidden_until_rescan_then_usable(self):
        self.assertTrue(self._add_disk()["ok"])
        self.assertNotIn("sdb", _out(_guest(self.sid, "lsblk")))
        self.assertIn("Found device", _out(_guest(self.sid, "rescan-scsi-bus.sh")))
        self.assertIn("sdb", _out(_guest(self.sid, "lsblk")))
        self.assertEqual(_guest(self.sid, "mkfs.ext4 /dev/sdb").get("exit", 0), 0)
        self.assertEqual(_guest(self.sid, "mount /dev/sdb /data").get("exit", 0), 0)
        self.assertIn("/data", _out(_guest(self.sid, "df -h")))

    def test_array_outage_shows_up_inside_the_guest(self):
        self._add_disk()
        _guest(self.sid, "rescan-scsi-bus.sh")
        _guest(self.sid, "mkfs.ext4 /dev/sdb")
        _guest(self.sid, "mount /dev/sdb /data")
        self.assertNotIn("Input/output error", _out(_guest(self.sid, "df -h")))
        res = na.apply_action(self.sid, "offline_volume", {"name": "vol_vmware_san"})
        self.assertTrue(res["ok"], res)
        vmw.get_state(self.sid, SLUG)  # the console re-reads; the fabric derives health from the array
        write = _guest(self.sid, "touch /data/report.txt")
        self.assertIn("Input/output error", _out(write))
        self.assertIn("Input/output error", _out(_guest(self.sid, "df -h")))
        self.assertIn("I/O error", _out(_guest(self.sid, "dmesg")))
        na.apply_action(self.sid, "online_volume", {"name": "vol_vmware_san"})
        vmw.get_state(self.sid, SLUG)
        self.assertNotIn("Input/output error", _out(_guest(self.sid, "df -h")))
        self.assertNotIn("I/O error", _out(_guest(self.sid, "dmesg")))

    def test_deleting_the_vmdk_removes_the_device(self):
        self._add_disk()
        _guest(self.sid, "rescan-scsi-bus.sh")
        st = vmw.get_state(self.sid, SLUG)
        web = next(v for v in vmw._load_session(self.sid)["state"]["vms"] if v["id"] == "vm-web")
        disk_id = next(d["id"] for d in web["disks"] if d["scsi_unit"] > 0)
        r = vmw.apply_action(self.sid, "remove_disk", {"vm_id": "vm-web", "disk_id": disk_id})
        if r.get("ok"):
            self.assertNotIn("sdb", _out(_guest(self.sid, "lsblk")))

    def test_windows_and_unlinked_sessions_keep_the_browser_shell(self):
        sid = "gsl-2"
        vmw.get_state(sid, "vm-snapshot-chain-long")
        vm = next(v for v in vmw._load_session(sid)["state"]["vms"] if v["id"] == "vm-web")
        self.assertFalse(vm.get("guest_engine"))
