"""Bare-metal operations labs (baremetal_labs_ops.py): untouched fails, the documented fix passes and no prefix of it does,
bystanders and policy constraints hold, cheats fail, no other lab's fix passes."""
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import baremetal_engine as bm
from apps.vmware_sim.baremetal_labs import LABS, VAULT_MAAS

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "bm-ops-labs"}}
WAIT = ("__wait__", {})


def params(mid, ptype="ipmi", **kw):
    base = {"machine_id": mid, "power_type": ptype, "power_address": f"10.20.0.{100 + mid}", "power_user": "maas",
            "power_pass": VAULT_MAAS, "power_driver": "LAN_2_0", "privilege_level": "OPERATOR"}
    base.update(kw)
    return ("bm_set_power_params", base)


POOL = ("bm_subnet_range", {"cidr": "10.10.20.0/24", "start": "10.10.20.100", "end": "10.10.20.199"})
FIX = {
    "bm-bmc-ipmi-lan-disabled": [("bm_check_power", {"machine_id": 1}), params(1, "redfish"), ("maas_commission", {"machine_ids": [1]}), WAIT],
    "bm-ipmi-version-driver": [("bm_check_power", {"machine_id": 1}), params(1, power_driver="LAN"), ("maas_commission", {"machine_ids": [1]}), WAIT],
    "bm-pxe-range-exhausted": [("bm_subnet_range", {"cidr": "10.10.20.0/24", "op": "remove", "start": "10.10.20.100"}), POOL,
                               ("maas_commission", {"machine_ids": [1, 2, 3]}), WAIT],
    "bm-pxe-boot-nic-uncabled": [("maas_set_boot_interface", {"machine_id": 1, "interface": "eth1"}), ("maas_commission", {"machine_ids": [1]}), WAIT],
    "bm-rack-services-down": [("maas_controller_restart_service", {"controller": "rack-1", "service": "dhcpd"}),
                              ("maas_controller_restart_service", {"controller": "rack-1", "service": "tftp"}),
                              ("maas_commission", {"machine_ids": [1, 2]}), WAIT],
    "bm-boot-image-not-synced": [("maas_sync_images", {"releases": ["ubuntu/focal", "ubuntu/jammy", "ubuntu/noble"]}),
                                 ("maas_commission", {"machine_ids": [1, 2]}), WAIT],
    "bm-disk-smart-replace": [("maas_mark_broken", {"machine_id": 1, "comment": "nvme2n1 predictive failure"}),
                              ("bm_work_order", {"machine_id": 1, "kind": "replace_disk", "component": "nvme2n1"}),
                              ("maas_mark_fixed", {"machine_id": 1}), ("maas_commission", {"machine_ids": [1]}), WAIT,
                              ("maas_test", {"machine_id": 1, "tests": ["smartctl-validate", "memtester", "stress-ng-cpu-short", "fio"]}), WAIT],
    "bm-static-ip-conflict": [("bm_iface_edit", {"machine_id": 1, "iface": "eth1", "ip_mode": "static", "ip": "10.30.0.21"}),
                              ("maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"}), WAIT],
    "bm-locked-machine-pool": [("maas_unlock", {"machine_id": 1}), ("maas_set_pool", {"machine_id": 1, "pool": "web"}),
                               ("maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"}), WAIT],
    "bm-dhcp-primary-rack-wrong": [("bm_vlan_configure", {"vlan": "pxe", "dhcp_on": True, "primary_rack": "rack-1"}),
                                   ("maas_commission", {"machine_ids": [1, 2]}), WAIT],
    "bm-recommission-after-hw-change": [("maas_commission", {"machine_ids": [1]}), WAIT,
                                        ("maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"}), WAIT],
    "bm-failed-deployment-recover": [("maas_release", {"machine_ids": [1]}), WAIT, ("maas_apply_storage_layout", {"machine_id": 1, "layout": "flat"}),
                                     ("maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"}), WAIT],
    "bm-boot-order-previous-os": [("bm_ipmitool", {"machine_id": 1, "command": f"ipmitool -I lanplus -H 10.20.0.101 -U maas -P {VAULT_MAAS} -L OPERATOR chassis bootdev pxe"}),
                                  ("maas_commission", {"machine_ids": [1]}), WAIT],
}
CHEAT = {
    "bm-bmc-ipmi-lan-disabled": [("bm_ipmitool", {"machine_id": 1, "command": "ipmitool -I lanplus -H 10.20.0.101 -U admin -P Rack-A-admin-26 lan print"}),
                                 params(1, "manual"), ("maas_commission", {"machine_ids": [1]}), WAIT],
    "bm-ipmi-version-driver": [params(1, "redfish"), ("maas_commission", {"machine_ids": [1]}), WAIT],
    "bm-pxe-range-exhausted": [("maas_commission", {"machine_ids": [1, 2, 3]}), WAIT],
    "bm-pxe-boot-nic-uncabled": [("maas_set_boot_interface", {"machine_id": 1, "interface": "eth0"}), ("maas_commission", {"machine_ids": [1]}), WAIT],
    "bm-rack-services-down": [("maas_controller_restart_service", {"controller": "rack-1", "service": "ntp"}), ("maas_commission", {"machine_ids": [1, 2]}), WAIT],
    "bm-boot-image-not-synced": [("maas_update_settings", {"commissioning_distro_series": "jammy"}), ("maas_commission", {"machine_ids": [1, 2]}), WAIT],
    "bm-disk-smart-replace": [("maas_override_failed_testing", {"machine_id": 1})],
    "bm-static-ip-conflict": [("bm_iface_edit", {"machine_id": 1, "iface": "eth1", "ip_mode": "dhcp"}), ("maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"}), WAIT],
    "bm-locked-machine-pool": [("maas_unlock", {"machine_id": 1}), ("maas_unlock", {"machine_id": 2}), ("maas_set_pool", {"machine_id": 1, "pool": "web"}),
                               ("maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"}), WAIT],
    "bm-dhcp-primary-rack-wrong": [("bm_vlan_configure", {"vlan": "pxe", "dhcp_on": False}), ("maas_commission", {"machine_ids": [1, 2]}), WAIT],
    "bm-boot-order-previous-os": [("maas_commission", {"machine_ids": [1]}), WAIT],
    "bm-recommission-after-hw-change": [("maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"}), WAIT],
    "bm-failed-deployment-recover": [("maas_release", {"machine_ids": [1], "erase": True, "secure_erase": True}), WAIT,
                                     ("maas_apply_storage_layout", {"machine_id": 1, "layout": "flat"}),
                                     ("maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"}), WAIT],
}
SLUGS = list(FIX)


@override_settings(CACHES=LOCMEM)
class BaremetalOpsLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        bm.get_state(sid, slug)
        bm.apply_action(sid, "login", {})
        return sid

    def act(self, sid, action, payload=None):
        if action == "__wait__":
            entry = bm._load(sid)
            bm._tick(entry["state"], now=bm._now() + 10_000, session_id=sid)
            bm._save(sid, entry)
            return {"ok": True}
        return bm.apply_action(sid, action, payload or {})

    def passed(self, sid, slug):
        return bm.validate_baremetal_lab(sid, slug)

    def test_every_lab_registered_with_three_tasks_or_two_and_constraints(self):
        self.assertEqual(len(SLUGS), 13)
        for slug in SLUGS:
            lab = LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 2, slug)
            self.assertTrue(lab["constraints"] and lab["limitations"], slug)

    def test_untouched_fails_last_task_not_done(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                ok, why = self.passed(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why)
                self.assertFalse(bm.lab_task_results(sid, slug)[-1]["done"])

    def test_documented_fix_passes_and_no_prefix_does(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                for i, (a, p) in enumerate(FIX[slug]):
                    self.assertFalse(self.passed(sid, slug)[0], f"{slug} passed before step {i}")
                    res = self.act(sid, a, p)
                    self.assertTrue(res.get("ok"), f"{a} {p}: {res}")
                ok, why = self.passed(sid, slug)
                self.assertTrue(ok, why)
                self.assertTrue(all(t["done"] for t in bm.lab_task_results(sid, slug)))

    def test_cheats_fail(self):
        for slug, steps in CHEAT.items():
            with self.subTest(slug):
                sid = self.start(slug)
                for a, p in steps:
                    self.act(sid, a, p)
                self.assertFalse(self.passed(sid, slug)[0])

    def test_no_other_labs_fix_passes(self):
        for slug in SLUGS:
            for other in SLUGS:
                if other == slug:
                    continue
                with self.subTest(lab=slug, fix_of=other):
                    sid = self.start(slug)
                    for a, p in FIX[other]:
                        self.act(sid, a, p)
                    self.assertFalse(self.passed(sid, slug)[0])

    def test_one_click_shortcuts_refused(self):
        for slug in SLUGS:
            sid = self.start(slug)
            for action in ("fix_pxe_vlan", "ipmi_power_on", "clear_thermal_alert", "reset_commission"):
                self.assertFalse(self.act(sid, action, {"machine_id": 1})["ok"])

    def test_bystanders_untouched(self):
        for slug, step in (("bm-bmc-ipmi-lan-disabled", ("bm_set_power_params", {"machine_id": 2, "power_type": "ipmi", "power_user": "admin"})),
                           ("bm-pxe-boot-nic-uncabled", ("maas_set_pool", {"machine_id": 2, "pool": "gpu"})),
                           ("bm-disk-smart-replace", ("maas_set_pool", {"machine_id": 2, "pool": "gpu"})),
                           ("bm-locked-machine-pool", ("maas_unlock", {"machine_id": 2})),
                           ("bm-recommission-after-hw-change", ("maas_set_pool", {"machine_id": 2, "pool": "gpu"}))):
            with self.subTest(slug):
                sid = self.start(slug)
                for a, p in FIX[slug]:
                    self.act(sid, a, p)
                self.assertTrue(self.passed(sid, slug)[0])
                self.act(sid, *step)
                self.assertFalse(self.passed(sid, slug)[0])
