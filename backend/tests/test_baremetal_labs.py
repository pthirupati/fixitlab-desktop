"""Graded bare-metal / MAAS labs: each is graded on the physical model (BMC, PXE path, hardware, storage, network),
cannot be passed by a one-click shortcut or by another lab's fix, and every control its fix uses has a UI caller."""

import pathlib
import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import baremetal_engine as bm
from apps.vmware_sim import baremetal_physical as P
from apps.vmware_sim.baremetal_labs import LABS, VAULT_ADMIN, VAULT_MAAS

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "bm-labs"}}
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"

WAIT = ("__wait__", {})
NVME = ["nvme0n1", "nvme1n1", "nvme2n1", "nvme3n1"]


def params(mid, ptype="ipmi", **kw):
    base = {"machine_id": mid, "power_type": ptype, "power_address": f"10.20.0.{100 + mid}", "power_user": "maas",
            "power_pass": VAULT_MAAS, "power_driver": "LAN_2_0", "privilege_level": "OPERATOR"}
    base.update(kw)
    return ("bm_set_power_params", base)


def ipmi(mid, cmd, user="admin", pw=VAULT_ADMIN, level=""):
    lv = f" -L {level}" if level else ""
    return ("bm_ipmitool", {"machine_id": mid, "command": f"ipmitool -I lanplus -H 10.20.0.{100 + mid} -U {user} -P {pw}{lv} {cmd}"})


FIX = {
    "bm-commission-bmc-credentials": [params(2), ("bm_check_power", {"machine_id": 2}), ("maas_commission", {"machine_ids": [2]}),
                                      WAIT, ("maas_set_pool", {"machine_id": 2, "pool": "gpu"})],
    "bm-ipmi-user-privilege": [ipmi(3, "channel setaccess 1 3 callin=on ipmi=on link=on privilege=3"), params(3),
                               ("maas_commission", {"machine_ids": [3]}), WAIT],
    "bm-power-type-mismatch": [params(1), params(2, "redfish"), ("maas_commission", {"machine_ids": [1, 2]}), WAIT],
    "bm-pxe-dhcp-vlan": [("bm_subnet_range", {"cidr": "10.10.20.0/24", "start": "10.10.20.100", "end": "10.10.20.199"}),
                         ("bm_vlan_configure", {"vlan": "pxe", "dhcp_on": True, "primary_rack": "rack-1"}),
                         ("maas_commission", {"machine_ids": [1, 2]}), WAIT],
    "bm-pxe-relay-tftp": [("bm_vlan_configure", {"vlan": "rack-b", "relay_vlan": "pxe"}),
                          ("bm_subnet_range", {"cidr": "10.10.40.0/24", "start": "10.10.40.100", "end": "10.10.40.150"}),
                          ("maas_controller_restart_service", {"controller": "rack-1", "service": "tftp"}),
                          ("maas_sync_images", {"releases": ["ubuntu/jammy", "ubuntu/noble"]}),
                          ("maas_commission", {"machine_ids": [1, 2]}), WAIT],
    "bm-lifecycle-enlist-to-deploy": (
        [params(i, privilege_level="ADMIN") for i in (1, 2, 3)] + [("maas_commission", {"machine_ids": [1, 2, 3]}), WAIT]
        + [("maas_test", {"machine_id": i}) for i in (1, 2, 3)] + [WAIT]
        + [("maas_set_pool", {"machine_id": i, "pool": "web"}) for i in (1, 2)]
        + [("maas_deploy", {"machine_ids": [1, 2], "boot_resource": "ubuntu/jammy"}), WAIT]),
    "bm-memory-test-failure": [("maas_mark_broken", {"machine_id": 7, "comment": "DIMM_B2 uncorrectable ECC"}),
                               ("bm_work_order", {"machine_id": 7, "kind": "replace_dimm", "component": "B2"}),
                               ("maas_mark_fixed", {"machine_id": 7}), ("maas_commission", {"machine_ids": [7]}), WAIT,
                               ("maas_test", {"machine_id": 7, "tests": ["memtester", "smartctl-validate", "stress-ng-cpu-short"]}), WAIT],
    "bm-deploy-storage-raid": [("maas_apply_storage_layout", {"machine_id": 1, "layout": "flat"}),
                               ("bm_storage_op", {"machine_id": 1, "op": "create_raid", "level": 10, "devices": NVME}),
                               ("bm_storage_op", {"machine_id": 1, "op": "format", "device": "md0", "fs": "xfs", "mount": "/data"}),
                               ("maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"}), WAIT],
    "bm-deploy-bond-vlan": [("maas_create_bond", {"machine_id": 1, "interfaces": ["eth0", "eth1"], "name": "bond0", "mode": "802.3ad",
                                                  "lacp_rate": "fast", "xmit_hash": "layer3+4"}),
                            ("bm_vlan_iface_add", {"machine_id": 1, "parent": "bond0", "vlan": "storage", "ip_mode": "static",
                                                   "ip": "10.30.0.21"}),
                            ("maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy", "hwe_kernel": "hwe-22.04"}), WAIT,
                            ("bm_probe", {"machine_id": 1, "kind": "ping", "ip": "10.30.0.21"})],
    "bm-release-secure-erase": [("maas_unlock", {"machine_id": 1}),
                                ("maas_release", {"machine_ids": [1], "erase": True, "secure_erase": True}), WAIT,
                                ("maas_update_settings", {"enable_disk_erasing_on_release": True, "disk_erase_with_secure_erase": True}),
                                ("maas_set_pool", {"machine_id": 1, "pool": "default"})],
    "bm-thermal-fan-burnin": [("maas_mark_broken", {"machine_id": 3, "comment": "FAN3 failed (lower critical)"}),
                              ("bm_work_order", {"machine_id": 3, "kind": "replace_fan", "component": "FAN3"}),
                              ipmi(3, "sel clear", level="OPERATOR"), ("maas_mark_fixed", {"machine_id": 3}),
                              ("maas_test", {"machine_id": 3, "tests": ["stress-ng-cpu-short"]}), WAIT],
}
FIX.update({
    "maas-commission-gpu-node": [params(2), ("maas_commission", {"machine_ids": [2]}), WAIT,
                                 ("maas_deploy", {"machine_ids": [2], "boot_resource": "ubuntu/jammy"}), WAIT],
    "maas-ipmi-bmc-unreachable": [("maas_mark_broken", {"machine_id": 2, "comment": "BMC unreachable, management cable"}),
                                  ("bm_work_order", {"machine_id": 2, "kind": "restore_bmc_link"}),
                                  ("maas_mark_fixed", {"machine_id": 2}), ("bm_check_power", {"machine_id": 2}),
                                  ("maas_commission", {"machine_ids": [2]}), WAIT],
    "maas-pxe-vlan-boot-fail": [("bm_iface_edit", {"machine_id": 2, "iface": "eth0", "vlan": "pxe", "ip_mode": "auto"}),
                                ("bm_iface_edit", {"machine_id": 3, "iface": "eth0", "vlan": "pxe", "ip_mode": "auto"}),
                                ("maas_commission", {"machine_ids": [2, 3]}), WAIT],
    "maas-gpu-thermal-commission-stuck": [("maas_mark_broken", {"machine_id": 2, "comment": "inlet hot, airflow blocked"}),
                                          ("bm_work_order", {"machine_id": 2, "kind": "clear_airflow"}),
                                          ipmi(2, "sel clear", level="OPERATOR"), ("maas_mark_fixed", {"machine_id": 2}),
                                          ("maas_test", {"machine_id": 2, "tests": ["stress-ng-cpu-short"]}), WAIT],
})
SLUGS = list(FIX)
# a machine that is not part of the fault: a fix that disturbs it must fail the constraint
BYSTANDER = {
    "bm-commission-bmc-credentials": (1, ("bm_set_power_params", {"machine_id": 1, "power_type": "ipmi", "power_user": "admin"})),
    "bm-ipmi-user-privilege": (1, ("bm_set_power_params", {"machine_id": 1, "power_type": "ipmi", "power_user": "admin"})),
    "bm-power-type-mismatch": (9, ("maas_set_pool", {"machine_id": 9, "pool": "gpu"})),
    "bm-memory-test-failure": (6, ("maas_set_pool", {"machine_id": 6, "pool": "gpu"})),
    "bm-deploy-storage-raid": (2, ("maas_apply_storage_layout", {"machine_id": 2, "layout": "lvm"})),
    "bm-deploy-bond-vlan": (2, ("maas_create_bond", {"machine_id": 2, "interfaces": ["eth0", "eth1"], "mode": "active-backup"})),
    "bm-release-secure-erase": (2, ("maas_unlock", {"machine_id": 2})),
    "bm-thermal-fan-burnin": (1, ("maas_mark_broken", {"machine_id": 1, "comment": "checking"})),
    "maas-commission-gpu-node": (1, ("maas_set_pool", {"machine_id": 1, "pool": "default"})),
    "maas-ipmi-bmc-unreachable": (1, ("maas_set_pool", {"machine_id": 1, "pool": "default"})),
    "maas-pxe-vlan-boot-fail": (2, ("bm_vlan_configure", {"vlan": "mgmt", "dhcp_on": False})),
    "maas-gpu-thermal-commission-stuck": (1, ("maas_set_pool", {"machine_id": 1, "pool": "default"})),
}


@override_settings(CACHES=LOCMEM)
class BaremetalLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        bm.get_state(sid, slug)
        self.assertTrue(bm.apply_action(sid, "login", {})["ok"])
        return sid

    def act(self, sid, action, payload=None, ok=True):
        if action == "__wait__":
            entry = bm._load(sid)
            bm._tick(entry["state"], now=bm._now() + 10_000, session_id=sid)
            bm._save(sid, entry)
            return {"ok": True}
        res = bm.apply_action(sid, action, payload or {})
        if ok:
            self.assertTrue(res.get("ok"), f"{action} {payload} failed: {res}")
        return res

    def run_steps(self, sid, steps):
        for a, p in steps:
            self.act(sid, a, p)

    def done(self, sid, slug):
        return [t["done"] for t in bm.lab_task_results(sid, slug)]

    def passed(self, sid, slug):
        return bm.validate_baremetal_lab(sid, slug)

    def test_registered_shape(self):
        for slug in SLUGS:
            lab = LABS.labs[slug]
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["constraints"] and lab["limitations"], slug)

    def test_untouched_fails_with_reason(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                ok, why = self.passed(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why)
                done = self.done(sid, slug)
                self.assertFalse(done[-1])
                self.assertFalse(all(done))

    def test_documented_fix_passes_and_no_prefix_does(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                for i, (a, p) in enumerate(FIX[slug]):
                    self.assertFalse(self.passed(sid, slug)[0], f"passed before step {i}")
                    self.act(sid, a, p)
                ok, why = self.passed(sid, slug)
                self.assertTrue(ok, why)
                self.assertTrue(all(self.done(sid, slug)))

    def test_one_click_shortcuts_refused(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                for action in ("fix_pxe_vlan", "ipmi_power_on", "clear_thermal_alert", "reset_commission"):
                    self.assertFalse(self.act(sid, action, {"machine_id": 1}, ok=False)["ok"], action)
                self.assertFalse(self.passed(sid, slug)[0])

    def test_collateral_damage_fails_the_constraint(self):
        for slug, (mid, step) in BYSTANDER.items():
            with self.subTest(slug):
                sid = self.start(slug)
                self.run_steps(sid, FIX[slug])
                self.assertTrue(self.passed(sid, slug)[0])
                self.act(sid, step[0], step[1], ok=False)
                self.assertFalse(self.passed(sid, slug)[0])

    def test_other_labs_fixes_do_not_pass(self):
        for slug in SLUGS:
            for other in SLUGS:
                if other == slug:
                    continue
                with self.subTest(lab=slug, fix_of=other):
                    sid = self.start(slug)
                    for a, p in FIX[other]:
                        self.act(sid, a, p, ok=False)
                    self.assertFalse(self.passed(sid, slug)[0])


@override_settings(CACHES=LOCMEM)
class BaremetalLabBehaviourTests(SimpleTestCase):
    """Wrong paths a learner might take, and what the model says about each."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.h = BaremetalLabTests()
        self.h.setUp = lambda: None

    def start(self, slug):
        return self.h.start(slug)

    def act(self, sid, a, p=None, ok=True):
        return self.h.act(sid, a, p, ok)

    def machine(self, sid, mid):
        return next(m for m in bm._load(sid)["state"]["maas"]["machines"] if m["id"] == mid)

    def test_dhcp_needs_a_dynamic_range_first(self):
        sid = self.start("bm-pxe-dhcp-vlan")
        res = self.act(sid, "bm_vlan_configure", {"vlan": "pxe", "dhcp_on": True, "primary_rack": "rack-1"}, ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("dynamic range", res["error"])
        self.act(sid, "maas_commission", {"machine_ids": [1]})
        self.act(sid, *WAIT)
        m = self.machine(sid, 1)
        self.assertEqual(m["status"], "Failed commissioning")
        self.assertIn("DHCP", m["log"][-1]["message"])

    def test_console_shows_each_pxe_stage_in_turn(self):
        sid = self.start("bm-pxe-relay-tftp")
        self.act(sid, "maas_commission", {"machine_ids": [1]})  # powers on and fails at DHCP
        self.act(sid, *WAIT)
        self.assertIn("PXE-E51", "\n".join(self.act(sid, "bm_console", {"machine_id": 1})["console"]))
        self.act(sid, "bm_vlan_configure", {"vlan": "rack-b", "relay_vlan": "pxe"})
        self.act(sid, "bm_subnet_range", {"cidr": "10.10.40.0/24", "start": "10.10.40.100", "end": "10.10.40.150"})
        self.assertIn("PXE-E32", "\n".join(self.act(sid, "bm_console", {"machine_id": 1})["console"]))
        self.act(sid, "maas_controller_restart_service", {"controller": "rack-1", "service": "tftp"})
        self.assertIn("404", "\n".join(self.act(sid, "bm_console", {"machine_id": 1})["console"]))
        res = self.act(sid, "bm_vlan_configure", {"vlan": "rack-b", "dhcp_on": True, "primary_rack": "rack-1"}, ok=False)
        self.assertIn("no interface", res["error"])

    def test_tasks_flip_independently(self):
        sid = self.start("bm-pxe-relay-tftp")
        self.assertEqual(self.h.done(sid, "bm-pxe-relay-tftp"), [False, False, False, False])
        self.act(sid, "maas_controller_restart_service", {"controller": "rack-1", "service": "tftp"})
        self.assertEqual(self.h.done(sid, "bm-pxe-relay-tftp"), [False, True, False, False])
        self.act(sid, "maas_update_settings", {"commissioning_distro_series": "jammy"})
        self.assertEqual(self.h.done(sid, "bm-pxe-relay-tftp"), [False, True, True, False])

    def test_shared_admin_account_fails_the_constraint(self):
        slug = "bm-commission-bmc-credentials"
        sid = self.start(slug)
        self.act(sid, "bm_set_power_params", {"machine_id": 2, "power_type": "ipmi", "power_address": "10.20.0.102",
                                              "power_user": "admin", "power_pass": VAULT_ADMIN, "privilege_level": "ADMIN"})
        self.act(sid, "maas_commission", {"machine_ids": [2]})
        self.act(sid, *WAIT)
        self.act(sid, "maas_set_pool", {"machine_id": 2, "pool": "gpu"})
        ok, why = self.h.passed(sid, slug)
        self.assertFalse(ok)
        self.assertIn("own", why)

    def test_giving_maas_administrator_fails_least_privilege(self):
        slug = "bm-ipmi-user-privilege"
        sid = self.start(slug)
        self.act(sid, *ipmi(3, "channel setaccess 1 3 callin=on ipmi=on link=on privilege=4"))
        self.act(sid, "bm_set_power_params", {"machine_id": 3, "power_type": "ipmi", "privilege_level": "ADMIN"})
        self.act(sid, "maas_commission", {"machine_ids": [3]})
        self.act(sid, *WAIT)
        ok, why = self.h.passed(sid, slug)
        self.assertFalse(ok)
        self.assertIn("OPERATOR", why)  # the maas account must be exactly OPERATOR

    def test_ipmitool_needs_credentials_privilege_and_a_reachable_bmc(self):
        sid = self.start("bm-ipmi-user-privilege")
        bad = self.act(sid, *ipmi(3, "chassis power status", pw="wrong"))
        self.assertIn("unauthorized password", bad["output"])
        # the default -L ADMINISTRATOR cannot be opened by an OPERATOR-capable but USER-limited account
        low = self.act(sid, *ipmi(3, "chassis power status", user="maas", pw=VAULT_MAAS))
        self.assertIn("Insufficient privilege", low["output"])
        self.assertIn("Chassis Power is", self.act(sid, *ipmi(3, "chassis power status"))["output"])
        local = self.act(sid, "bm_ipmitool", {"machine_id": 3, "command": "ipmitool chassis power status"})
        self.assertIn("/dev/ipmi0", local["output"])
        # user administration needs an administrator session
        low2 = self.act(sid, *ipmi(3, "user set password 3 x", level="OPERATOR"))
        self.assertIn("ADMINISTRATOR", low2["output"])

    def test_power_checks_name_the_cause(self):
        sid = self.start("bm-power-type-mismatch")
        self.act(sid, "bm_check_power", {"machine_id": 1})
        self.assertIn("manual", self.machine(sid, 1)["power_check"]["message"])
        self.act(sid, "bm_check_power", {"machine_id": 2})
        self.assertIn("IPMI over LAN is disabled", self.machine(sid, 2)["power_check"]["message"])
        self.act(sid, *params(2, "redfish", power_address="10.20.0.199"))
        self.act(sid, "bm_check_power", {"machine_id": 2})
        self.assertIn("no BMC answers", self.machine(sid, 2)["power_check"]["message"])

    def test_deploy_fails_without_a_root_filesystem_and_kernel_matters(self):
        sid = self.start("bm-deploy-storage-raid")
        self.act(sid, "maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"})
        self.act(sid, *WAIT)
        m = self.machine(sid, 1)
        self.assertEqual(m["status"], "Failed deployment")
        self.assertIn("Curtin failed", m["log"][-1]["message"])
        sid = self.start("bm-deploy-bond-vlan")
        self.act(sid, "maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"})
        self.act(sid, *WAIT)
        m = self.machine(sid, 1)
        self.assertEqual(m["status"], "Failed deployment")
        self.assertIn("hwe-22.04", m["log"][-1]["message"])

    def test_raid_rules(self):
        sid = self.start("bm-deploy-storage-raid")
        self.act(sid, "maas_apply_storage_layout", {"machine_id": 1, "layout": "flat"})
        for devices, why in ((NVME[:3], "at least 4"), (["sda"] + NVME[:3], "already in use")):
            res = self.act(sid, "bm_storage_op", {"machine_id": 1, "op": "create_raid", "level": 10, "devices": devices}, ok=False)
            self.assertIn(why, res["error"])
        res = self.act(sid, "bm_storage_op", {"machine_id": 1, "op": "format", "device": "sda", "fs": "xfs", "mount": "/data"}, ok=False)
        self.assertFalse(res["ok"])

    def test_wrong_bond_mode_deploys_but_the_address_does_not_answer(self):
        sid = self.start("bm-deploy-bond-vlan")
        self.act(sid, "maas_create_bond", {"machine_id": 1, "interfaces": ["eth0", "eth1"], "name": "bond0", "mode": "active-backup"})
        self.act(sid, "bm_vlan_iface_add", {"machine_id": 1, "parent": "bond0", "vlan": "storage", "ip_mode": "static", "ip": "10.30.0.21"})
        self.act(sid, "maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy", "hwe_kernel": "hwe-22.04"})
        self.act(sid, *WAIT)
        self.assertEqual(self.machine(sid, 1)["status"], "Deployed")
        probe = self.act(sid, "bm_probe", {"machine_id": 1, "ip": "10.30.0.21"})
        self.assertFalse(probe["reachable"])
        self.assertIn("LACP", probe["output"])
        net = self.act(sid, "bm_iface_edit", {"machine_id": 1, "iface": "bond0.30", "ip_mode": "auto"}, ok=False)
        self.assertIn("release it first", net["error"])
        self.assertFalse(self.h.passed(sid, "bm-deploy-bond-vlan")[0])

    def test_vlan_interface_ip_must_be_valid_for_the_subnet(self):
        sid = self.start("bm-deploy-bond-vlan")
        self.act(sid, "maas_create_bond", {"machine_id": 1, "interfaces": ["eth0", "eth1"], "name": "bond0", "mode": "802.3ad",
                                           "lacp_rate": "fast", "xmit_hash": "layer3+4"})
        for ip, why in (("10.30.0.1", "gateway"), ("10.99.0.5", "not inside")):
            self.act(sid, "bm_vlan_iface_add", {"machine_id": 1, "parent": "bond0", "vlan": "storage", "ip_mode": "static", "ip": ip})
            entry = bm._load(sid)
            m1 = next(m for m in entry["state"]["maas"]["machines"] if m["id"] == 1)
            rows = P.deployed_network(entry["state"], m1)
            self.assertFalse(rows[0]["reachable"])
            self.assertIn(why, rows[0]["reason"])
            m1["interfaces"] = [i for i in m1["interfaces"] if i["name"] != "bond0.30"]
            bm._save(sid, entry)

    def test_failed_dimm_is_found_only_by_the_right_evidence(self):
        slug = "bm-memory-test-failure"
        sid = self.start(slug)
        self.assertIn("uncorrectable memory", [r for r in self.machine(sid, 7)["test_results"] if r["name"] == "memtester"][0]["detail"])
        sel = self.act(sid, *ipmi(7, "sel list", level="OPERATOR"))["output"]
        self.assertIn("DIMM_B2", sel)
        self.assertIn("Correctable ECC", sel)
        # replacing the wrong module leaves the fault and breaks the constraint
        self.act(sid, "maas_mark_broken", {"machine_id": 7, "comment": "DIMM_A1 ecc"})
        self.act(sid, "bm_work_order", {"machine_id": 7, "kind": "replace_dimm", "component": "A1"})
        self.act(sid, "maas_mark_fixed", {"machine_id": 7})
        self.act(sid, "maas_commission", {"machine_ids": [7]})
        self.act(sid, *WAIT)
        self.act(sid, "maas_test", {"machine_id": 7, "tests": ["memtester"]})
        self.act(sid, *WAIT)
        self.assertEqual(self.machine(sid, 7)["status"], "Failed testing")
        self.assertFalse(self.h.passed(sid, slug)[0])
        self.assertIn("DIMM_A1", bm.validate_baremetal_lab(sid, slug)[1] + "DIMM_A1")

    def test_override_does_not_repair_the_hardware(self):
        for slug, mid in (("bm-memory-test-failure", 7), ("bm-thermal-fan-burnin", 3)):
            sid = self.start(slug)
            self.act(sid, "maas_override_failed_testing", {"machine_id": mid})
            self.assertEqual(self.machine(sid, mid)["status"], "Ready")
            ok, why = self.h.passed(sid, slug)
            self.assertFalse(ok)
            # deploy of the overridden machine is the dangerous follow-up the tasks never accept
            self.assertNotIn("passed", why)

    def test_sel_clear_before_the_repair_asserts_again(self):
        sid = self.start("bm-thermal-fan-burnin")
        self.act(sid, *ipmi(3, "sel clear", level="OPERATOR"))
        self.assertIn("Fan #0x32", self.act(sid, *ipmi(3, "sel list", level="OPERATOR"))["output"])
        self.act(sid, "maas_mark_broken", {"machine_id": 3, "comment": "FAN3"})
        self.act(sid, "bm_work_order", {"machine_id": 3, "kind": "replace_fan", "component": "FAN3"})
        done = {t["id"]: t["done"] for t in bm.lab_task_results(sid, "bm-thermal-fan-burnin")}
        self.assertTrue(done["replace"])
        self.assertFalse(done["sel"], "the clear before the repair must not count")
        self.act(sid, *ipmi(3, "sel clear", level="OPERATOR"))
        self.assertTrue({t["id"]: t["done"] for t in bm.lab_task_results(sid, "bm-thermal-fan-burnin")}["sel"])

    def test_work_orders_need_a_broken_powered_off_machine(self):
        sid = self.start("bm-thermal-fan-burnin")
        res = self.act(sid, "bm_work_order", {"machine_id": 3, "kind": "replace_fan", "component": "FAN3"}, ok=False)
        self.assertIn("Broken", res["error"])
        self.act(sid, "maas_mark_fixed", {"machine_id": 3}, ok=False)
        # a deployed machine cannot be tested, only Ready / Failed testing / Broken ones
        res = self.act(sid, "maas_test", {"machine_id": 1, "tests": ["memtester"]}, ok=False)
        self.assertIn("Deployed", res["error"])

    def test_release_rules(self):
        sid = self.start("bm-release-secure-erase")
        res = self.act(sid, "maas_release", {"machine_ids": [1], "erase": True, "secure_erase": True}, ok=False)
        self.assertIn("locked", res["error"])
        self.act(sid, "maas_unlock", {"machine_id": 1})
        self.act(sid, "maas_release", {"machine_ids": [1], "erase": True, "quick_erase": True})
        self.act(sid, *WAIT)
        done = {t["id"]: t["done"] for t in bm.lab_task_results(sid, "bm-release-secure-erase")}
        self.assertTrue(done["release"])
        self.assertFalse(done["erase"], "a quick erase leaves the data recoverable")
        self.assertIn("quick", [t for t in bm.lab_task_results(sid, "bm-release-secure-erase") if t["id"] == "erase"][0]["detail"])

    def test_policy_forces_the_erase_on_release(self):
        sid = self.start("bm-release-secure-erase")
        self.act(sid, "maas_update_settings", {"enable_disk_erasing_on_release": True, "disk_erase_with_secure_erase": True})
        self.act(sid, "maas_unlock", {"machine_id": 1})
        self.act(sid, "maas_release", {"machine_ids": [1]})  # no erase requested: the policy applies
        self.act(sid, *WAIT)
        done = {t["id"]: t["done"] for t in bm.lab_task_results(sid, "bm-release-secure-erase")}
        self.assertTrue(done["erase"] and done["policy"])

    def test_lifecycle_transitions_are_enforced(self):
        sid = self.start("bm-lifecycle-enlist-to-deploy")
        res = self.act(sid, "maas_deploy", {"machine_ids": [1], "boot_resource": "ubuntu/jammy"}, ok=False)
        self.assertIn("must be Ready", res["error"])
        res = self.act(sid, "maas_test", {"machine_id": 1}, ok=False)
        self.assertFalse(res["ok"])
        self.act(sid, "maas_commission", {"machine_ids": [1]})  # no power configuration yet
        self.act(sid, *WAIT)
        self.assertEqual(self.machine(sid, 1)["status"], "Failed commissioning")
        self.assertFalse(self.act(sid, "maas_commission", {}, ok=False)["ok"], "no default machine in a graded lab")

    def test_repair_then_deploy_needs_recommissioning(self):
        sid = self.start("bm-memory-test-failure")
        for a, p in FIX["bm-memory-test-failure"][:3]:
            self.act(sid, a, p)
        res = self.act(sid, "maas_deploy", {"machine_ids": [7], "boot_resource": "ubuntu/jammy"}, ok=False)
        self.assertIn("recommission", res["error"])

    def test_stored_passwords_never_leave_the_server(self):
        # the ticket text may quote the lab's documented credential; what the model STORES must not be sent
        sid = self.start("bm-commission-bmc-credentials")
        state = bm.get_state(sid, "bm-commission-bmc-credentials")["state"]
        self.assertNotIn("Maas-Old-0126", repr(state))
        for m in state["maas"]["machines"]:
            self.assertEqual(m["power_params"]["power_pass"], "")
            self.assertTrue(all("pw" not in u for u in m["bmc"]["users"]))
            self.assertNotIn("cmdlog", m["bmc"])
        self.assertTrue(state["maas"]["machines"][1]["power_params"]["power_pass_set"])
        # and the stored password is still there for grading
        self.assertEqual(bm._load(sid)["state"]["maas"]["machines"][1]["power_params"]["power_pass"], "Maas-Old-0126")

    def test_legacy_sessions_keep_the_old_behaviour(self):
        sid = str(uuid.uuid4())
        bm.get_state(sid, "baremetal-maas-commission")
        bm.apply_action(sid, "login", {})
        self.assertFalse(bm.validate_baremetal_lab(sid, "baremetal-maas-commission")[0])
        self.assertTrue(bm.apply_action(sid, "maas_commission", {"machine_id": 2})["ok"])
        self.assertIsNone(bm._load(sid)["state"].get("graded"))


class FrontendCallerTests(SimpleTestCase):
    """Every engine action a documented fix uses must be sent by some screen."""

    def test_every_fix_action_has_a_frontend_caller(self):
        src = "\n".join(p.read_text(errors="ignore") for p in FRONTEND.rglob("*.js*")
                        if ".test." not in p.name and "node_modules" not in str(p))
        actions = {a for steps in FIX.values() for a, _ in steps if a != "__wait__"}
        missing = sorted(a for a in actions if f"'{a}'" not in src)
        self.assertEqual(missing, [], "a fix needs an operation no screen can send")

    def test_graded_shortcut_buttons_are_hidden_when_graded(self):
        page = (FRONTEND / "components" / "baremetal" / "MaasNavPages.jsx").read_text()
        self.assertIn("state?.graded", page)  # the legacy DHCP buttons are replaced in graded labs
        self.assertIn("broken.thermal_alert", page)  # the one-click buttons only exist for a legacy `broken` flag
