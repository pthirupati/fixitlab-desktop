"""vCenter-family labs: certificate, database, SSO, VAMI patching, RBAC, linked mode, content library, wizard, templates.

`FIXES` is collected by test_vmware_lab_dispatch (fail untouched / pass after own fix / no other lab's fix passes it).
The mechanics tests pin the derived behaviour: wrong and partial fixes must not pass, and a second valid route must.
"""
import time

from django.test import SimpleTestCase

from apps.vmware_sim import engine as vmw
from apps.vmware_sim import vmware_labs_vcenter as vc
from tests.test_vmware_labs import _Lab

ADMIN = "administrator@vsphere.local"
STRONG = "Fixit#Lab2026"


def _fix_cert(lab):
    lab.act("renew_machine_cert", validity_days=730)
    lab.act("vami_service", service="all", operation="restart")
    lab.act("renew_host_cert", host_id="host-02")


def _grow_and_extend(lab):
    assert lab.act("edit_disk", vm_name=vc.VCSA, disk_id="vm-vcsa-d6", size_gb=60)["ok"]
    assert lab.act("vami_extend_disk", mount=vc.SEAT)["ok"]
    assert lab.act("vami_service", service="vmware-vpxd", operation="start")["ok"]


def _fix_sso(lab):
    lab.act("sso_unlock_user", username=ADMIN)
    lab.act("reset_user_password", username=ADMIN, password=STRONG)
    lab.act("sso_set_lockout_policy", max_failed=5, interval_s=180, unlock_s=900)


def _fix_vami(lab):
    lab.act("vami_check_patches")
    lab.act("vami_backup", location="sftp://backup.fixitlab.local/vcsa")
    lab.act("vami_stage_patches")
    for _ in range(4):
        lab.act("vami_advance_stage", step=25)
    lab.act("vami_install_patches")
    lab.act("vami_reboot")


def _fix_rbac(lab):
    for vm in ("web-prod-01", "api-prod-01"):
        lab.act("assign_permission", entity=vm, entity_type="vm", principal="jdoe", role="Virtual Machine User", propagate=False)
    lab.act("revoke_permission", permission_id="perm-jdoe-db")


def _fix_elm(lab):
    lab.act("elm_sync_dr_time", ntp_server=vc.NTP_SERVER)
    lab.act("elm_join", vcenter=vc.DR_FQDN, sso_domain=vc.SSO_DOMAIN)
    lab.act("assign_permission", entity="DC-DR", entity_type="datacenter", principal="lab_vmware", role="Virtual Machine User", propagate=True)


def _fix_ovf(lab):
    r = lab.act("deploy_ovf", ovf_name=vc.OVF_ITEM, vm_name=vc.OVF_VM, host_id="host-02", datastore_id="ds-02", network_id="net-02", power_on=True)
    assert r["ok"], r


WIZARD = dict(name=vc.WIZ_VM, host_id="host-02", datastore_id="ds-02", network_id="net-02", cpu=4, memory_mb=16384, disk_gb=80,
              disk_provisioning="thin", guest_os="Red Hat Enterprise Linux 8 (64-bit)", firmware="EFI", power="poweredOn")


def _fix_wizard(lab):
    r = lab.act("create_vm_wizard", **WIZARD)
    assert r["ok"], r


def _fix_template(lab):
    for snap in list(lab.vm(vc.GOLD)["snapshots"]):
        lab.act("delete_snapshot", vm_name=vc.GOLD, snapshot_id=snap["id"])
    assert lab.act("power_off_guest", vm_name=vc.GOLD)["ok"]
    assert lab.act("convert_to_template", vm_name=vc.GOLD)["ok"]
    r = lab.act("deploy_from_template", template_name=vc.GOLD_TPL, vm_name=vc.GOLD_TEST, host_id="host-01", datastore_id="ds-01",
                network_id="net-02")
    assert r["ok"], r


def _deploy_clones(lab, hosts=("host-01", "host-02"), power=True):
    for (name, ip), host in zip(vc.CLONES.items(), hosts):
        r = lab.act("deploy_from_template", template_name=vc.SRC_TPL, vm_name=name, host_id=host, datastore_id="ds-02",
                    network_id="net-02", customization={"hostname": name, "ip": ip}, power_on=power)
        assert r["ok"], r


def _fix_clone(lab):
    _deploy_clones(lab)


FIXES = {
    "vcenter-certificate-expired": _fix_cert,
    "vcenter-db-full": _grow_and_extend,
    "vcenter-sso-account-lockout": _fix_sso,
    "vcenter-vami-patch": _fix_vami,
    "vmware-vcenter-rbac-missing": _fix_rbac,
    "linked-mode-datacenter": _fix_elm,
    "vmware-ovf-content-library": _fix_ovf,
    "create-vm-wizard-do": _fix_wizard,
    "template-convert-failed": _fix_template,
    "vm-clone-from-template": _fix_clone,
}


class VcenterLabsTests(SimpleTestCase):
    def test_every_lab_fails_untouched_passes_after_its_fix_and_all_tasks_turn_green(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                lab = _Lab(slug)
                ok, msg = lab.verdict()
                self.assertFalse(ok, f"{slug} auto-passed: {msg}")
                self.assertFalse(all(lab.tasks().values()))
                fix(lab)
                ok, msg = lab.verdict()
                self.assertTrue(ok, f"{slug}: {msg}")
                self.assertTrue(all(lab.tasks().values()), lab.tasks())


class CertificateTests(SimpleTestCase):
    def test_renewal_alone_leaves_services_on_the_old_certificate_and_the_host_expired(self):
        lab = _Lab("vcenter-certificate-expired")
        self.assertFalse(lab.tasks()["cert"])
        lab.act("renew_machine_cert", validity_days=365)
        t = lab.tasks()
        self.assertTrue(t["cert"])
        self.assertFalse(t["services"])
        self.assertFalse(t["host"])
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("previous certificate", msg)

    def test_a_short_certificate_is_not_enough_and_bad_input_is_refused(self):
        lab = _Lab("vcenter-certificate-expired")
        self.assertIn("between 30 and 730", lab.act("renew_machine_cert", validity_days=10)["error"])
        self.assertIn("between 30 and 730", lab.act("renew_machine_cert", validity_days=5000)["error"])
        self.assertIn("required", lab.act("renew_machine_cert", validity_days=None)["error"])
        self.assertIn("whole number", lab.act("renew_machine_cert", validity_days="abc")["error"])
        self.assertEqual(lab.state()["vcenter"]["cert"]["serial"], 1, "refused renewals change nothing")

    def test_restarting_before_renewing_does_not_help_and_a_stopped_service_fails_the_lab(self):
        lab = _Lab("vcenter-certificate-expired")
        lab.act("vami_service", service="all", operation="restart")
        self.assertFalse(lab.tasks()["cert"])
        lab.act("vami_service", service="vsphere-ui", operation="stop")
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("vsphere-ui", msg)
        self.assertIn("Unknown service", lab.act("vami_service", service="nope", operation="restart")["error"])
        self.assertIn("start, stop or restart", lab.act("vami_service", service="all", operation="bounce")["error"])

    def test_the_legacy_banner_follows_the_certificate(self):
        lab = _Lab("vcenter-certificate-expired")
        self.assertTrue(vmw.get_state(lab.sid, lab.slug)["inventory"]["vcenter_cert_expired"])
        lab.act("renew_machine_cert", validity_days=730)
        self.assertFalse(vmw.get_state(lab.sid, lab.slug)["inventory"]["vcenter_cert_expired"])


class DatabaseTests(SimpleTestCase):
    def test_the_partition_is_full_and_vpxd_refuses_to_start(self):
        lab = _Lab("vcenter-db-full")
        self.assertGreaterEqual(vc.seat_used_pct(lab.state()), 95)
        res = lab.act("vami_service", service="vmware-vpxd", operation="start")
        self.assertFalse(res["ok"])
        self.assertIn("full", res["error"])

    def test_extending_the_partition_needs_the_vm_disk_to_grow_first(self):
        lab = _Lab("vcenter-db-full")
        res = lab.act("vami_extend_disk", mount=vc.SEAT)
        self.assertFalse(res["ok"])
        self.assertIn("Grow the disk", res["error"])
        self.assertFalse(lab.tasks()["space"])
        lab.act("edit_disk", vm_name=vc.VCSA, disk_id="vm-vcsa-d6", size_gb=50)
        self.assertFalse(lab.tasks()["space"], "growing the disk alone does not grow the partition")
        self.assertTrue(lab.act("vami_extend_disk", mount=vc.SEAT)["ok"])
        self.assertTrue(lab.tasks()["space"])
        self.assertFalse(lab.tasks()["vpxd"])
        self.assertTrue(lab.act("vami_service", service="vmware-vpxd", operation="start")["ok"])
        self.assertTrue(lab.verdict()[0])

    def test_cutting_retention_is_the_second_route_but_not_below_the_audit_floor(self):
        lab = _Lab("vcenter-db-full")
        self.assertTrue(lab.act("set_db_retention", retention_days=60)["ok"])
        lab.act("vami_service", service="vmware-vpxd", operation="start")
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])
        lab2 = _Lab("vcenter-db-full")
        lab2.act("set_db_retention", retention_days=7)
        lab2.act("vami_service", service="vmware-vpxd", operation="start")
        ok, msg = lab2.verdict()
        self.assertFalse(ok)
        self.assertIn("30-day", msg)
        self.assertIn("between 1 and 365", lab2.act("set_db_retention", retention_days=0)["error"])

    def test_powering_off_the_appliance_fails_the_constraint(self):
        lab = _Lab("vcenter-db-full")
        _grow_and_extend(lab)
        lab.act("power_off", vm_name=vc.VCSA)
        self.assertIn("appliance", lab.verdict()[1])


class SsoTests(SimpleTestCase):
    def test_unlocking_alone_leaves_an_expired_password_and_a_one_strike_policy(self):
        lab = _Lab("vcenter-sso-account-lockout")
        self.assertTrue(lab.act("sso_unlock_user", username=ADMIN)["ok"])
        self.assertEqual(lab.tasks(), {"unlock": True, "password": False, "policy": False})
        self.assertFalse(lab.verdict()[0])
        self.assertIn("not locked", lab.act("sso_unlock_user", username=ADMIN)["error"])

    def test_password_policy_is_enforced(self):
        lab = _Lab("vcenter-sso-account-lockout")
        for pw, hint in (("short1!", "at least 8"), ("alllowercase1!", "upper and lower"), ("Administrator1!", "user name")):
            self.assertIn(hint, lab.act("reset_user_password", username=ADMIN, password=pw)["error"])
        self.assertTrue(lab.act("reset_user_password", username=ADMIN, password=STRONG)["ok"])
        self.assertTrue(lab.tasks()["password"])
        self.assertFalse(lab.tasks()["unlock"], "resetting the password does not unlock the account")

    def test_the_lockout_policy_has_bounds_and_cannot_be_disabled_or_weakened_into_the_standard(self):
        lab = _Lab("vcenter-sso-account-lockout")
        self.assertIn("between 1 and 100", lab.act("sso_set_lockout_policy", max_failed=0, interval_s=180, unlock_s=900)["error"])
        lab.act("sso_set_lockout_policy", max_failed=50, interval_s=180, unlock_s=900)
        self.assertIn("3 to 10", vc._t_policy(lab.state())[1])
        lab.act("sso_set_lockout_policy", max_failed=5, interval_s=180, unlock_s=0)
        self.assertIn("by hand", vc._t_policy(lab.state())[1])
        lab.act("sso_set_lockout_policy", max_failed=5, interval_s=180, unlock_s=900)
        self.assertTrue(vc._t_policy(lab.state())[0])

    def test_the_account_must_stay_an_enabled_administrator(self):
        lab = _Lab("vcenter-sso-account-lockout")
        _fix_sso(lab)
        lab.act("assign_user_role", username=ADMIN, role="Read Only")
        self.assertIn("Administrator role", lab.verdict()[1])

    def test_the_user_table_status_reflects_lock_and_expiry(self):
        lab = _Lab("vcenter-sso-account-lockout")
        users = vmw.get_state(lab.sid, lab.slug)["inventory"]["vcenter_users"]
        self.assertEqual(next(u for u in users if u["username"] == ADMIN)["sso_status"], "Locked")
        lab.act("sso_unlock_user", username=ADMIN)
        users = vmw.get_state(lab.sid, lab.slug)["inventory"]["vcenter_users"]
        self.assertEqual(next(u for u in users if u["username"] == ADMIN)["sso_status"], "Password expired")


class VamiTests(SimpleTestCase):
    def test_the_lifecycle_is_ordered_and_install_needs_a_backup_or_snapshot(self):
        lab = _Lab("vcenter-vami-patch")
        self.assertIn("Check for updates", lab.act("vami_stage_patches")["error"])
        self.assertEqual(lab.act("vami_check_patches")["count"], 1)
        self.assertIn("Stage the update", lab.act("vami_install_patches")["error"])
        lab.act("vami_stage_patches")
        self.assertIn("already", lab.act("vami_stage_patches")["error"])
        for _ in range(4):
            lab.act("vami_advance_stage", step=25)
        res = lab.act("vami_install_patches")
        self.assertFalse(res["ok"])
        self.assertIn("no recent file-based backup and no snapshot", res["error"])

    def test_a_snapshot_of_the_appliance_vm_is_an_accepted_precheck(self):
        lab = _Lab("vcenter-vami-patch")
        lab.act("take_snapshot", vm_name=vc.VCSA, snapshot_name="pre-patch")
        self.assertTrue(lab.tasks()["protect"])
        lab.act("vami_check_patches")
        lab.act("vami_stage_patches")
        for _ in range(4):
            lab.act("vami_advance_stage", step=25)
        self.assertTrue(lab.act("vami_install_patches")["ok"])
        self.assertFalse(lab.tasks()["patch"], "installed but not rebooted")
        self.assertFalse(lab.tasks()["services"])
        lab.act("vami_reboot")
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_backup_location_is_validated_and_reboot_needs_an_install(self):
        lab = _Lab("vcenter-vami-patch")
        self.assertIn("backup location", lab.act("vami_backup", location="my-laptop")["error"])
        self.assertIn("No reboot", lab.act("vami_reboot")["error"])

    def test_legacy_sessions_keep_the_old_one_step_install(self):
        from apps.vmware_sim import engine as e
        sid = "legacy-vami"
        e._ensure_session(sid, "some-legacy-slug")
        self.assertTrue(e.apply_action(sid, "vami_install_patches", {})["ok"])


class RbacTests(SimpleTestCase):
    def test_effective_access_comes_from_the_most_specific_permission(self):
        lab = _Lab("vmware-vcenter-rbac-missing")
        s = lab.state()
        self.assertFalse(vc.can_operate(s, "jdoe", "web-prod-01")[0])
        self.assertIn("Read Only", vc.can_operate(s, "jdoe", "web-prod-01")[1])
        self.assertTrue(vc.can_operate(s, "jdoe", "db-prod-01")[0], "the stale direct permission on the db VM wins over the inherited Read Only")

    def test_granting_on_the_datacenter_needs_an_override_on_the_db_vm(self):
        lab = _Lab("vmware-vcenter-rbac-missing")
        lab.act("assign_permission", entity="DC-Prod", entity_type="datacenter", principal="jdoe", role="Virtual Machine User", propagate=True)
        t = lab.tasks()
        self.assertTrue(t["web"] and t["api"])
        self.assertFalse(t["db"], "the direct permission on db-prod-01 still wins")
        lab.act("assign_permission", entity="db-prod-01", entity_type="vm", principal="jdoe", role="No Access", propagate=False)
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_a_non_propagating_datacenter_grant_does_not_reach_the_vms(self):
        lab = _Lab("vmware-vcenter-rbac-missing")
        lab.act("assign_permission", entity="DC-Prod", entity_type="datacenter", principal="jdoe", role="Virtual Machine User", propagate=False)
        self.assertFalse(lab.tasks()["web"])

    def test_administrator_for_jdoe_fails_the_constraint_even_when_the_tasks_pass(self):
        lab = _Lab("vmware-vcenter-rbac-missing")
        _fix_rbac(lab)
        lab.act("assign_permission", entity="DC-Prod", entity_type="datacenter", principal="jdoe", role="Administrator", propagate=True)
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("least privilege", msg)

    def test_removing_the_platform_teams_permission_fails_the_constraint(self):
        lab = _Lab("vmware-vcenter-rbac-missing")
        _fix_rbac(lab)
        lab.act("revoke_permission", permission_id="perm-root")
        self.assertIn("existing permission", lab.verdict()[1])

    def test_assignment_validates_object_user_and_role_and_updates_in_place(self):
        lab = _Lab("vmware-vcenter-rbac-missing")
        self.assertIn("does not exist", lab.act("assign_permission", entity="no-such-vm", principal="jdoe", role="Read Only")["error"])
        self.assertIn("was not found", lab.act("assign_permission", entity="web-prod-01", principal="ghost", role="Read Only")["error"])
        self.assertIn("Unknown role", lab.act("assign_permission", entity="web-prod-01", principal="jdoe", role="Wizard")["error"])
        before = len(lab.state()["permissions"])
        lab.act("assign_permission", entity="DC-Prod", principal="jdoe", role="Virtual Machine User")
        self.assertEqual(len(lab.state()["permissions"]), before, "same principal and object replaces the permission")

    def test_role_privilege_arithmetic(self):
        self.assertTrue(vc.role_allows("Administrator", "Anything.at.all"))
        self.assertTrue(vc.role_allows("Virtual Machine Administrator", "Virtual machine.Interaction"))
        self.assertFalse(vc.role_allows("Read Only", "Virtual machine.Interaction"))
        self.assertFalse(vc.role_allows("No Access", "System.View"))
        self.assertFalse(vc.role_allows(None, "System.View"))


class LinkedModeTests(SimpleTestCase):
    def test_join_is_refused_while_the_clock_is_off_and_a_wrong_domain_or_name_is_refused(self):
        lab = _Lab("linked-mode-datacenter")
        res = lab.act("elm_join", vcenter=vc.DR_FQDN, sso_domain=vc.SSO_DOMAIN)
        self.assertFalse(res["ok"])
        self.assertIn("12 minutes", res["error"])
        self.assertIn("could not be found", lab.act("elm_join", vcenter="other.local", sso_domain=vc.SSO_DOMAIN)["error"])
        self.assertIn("was not found", lab.act("elm_join", vcenter=vc.DR_FQDN, sso_domain="dr.local")["error"])
        self.assertIn("cannot reach NTP", lab.act("elm_sync_dr_time", ntp_server="pool.example.org")["error"])
        self.assertIn("Enter an NTP", lab.act("elm_sync_dr_time", ntp_server="")["error"])

    def test_the_console_shows_which_ntp_server_the_other_vcenter_must_use(self):
        lab = _Lab("linked-mode-datacenter")
        inv = vmw.get_state(lab.sid, lab.slug)["inventory"]
        self.assertEqual(inv["vcenter"]["elm"]["local_ntp"], vc.NTP_SERVER)

    def test_the_one_click_enable_is_gone_for_this_lab_and_the_flow_needs_all_four_tasks(self):
        lab = _Lab("linked-mode-datacenter")
        self.assertIn("Linked vCenter Servers", lab.act("enable_linked_mode")["error"])
        lab.act("elm_sync_dr_time", ntp_server=vc.NTP_SERVER)
        lab.act("elm_join", vcenter=vc.DR_FQDN, sso_domain=vc.SSO_DOMAIN)
        t = lab.tasks()
        self.assertEqual((t["time"], t["join"], t["visible"], t["access"]), (True, True, True, False))
        self.assertFalse(lab.verdict()[0])
        self.assertIn("already joined", lab.act("elm_join", vcenter=vc.DR_FQDN, sso_domain=vc.SSO_DOMAIN)["error"])

    def test_the_legacy_enable_still_works_outside_physics_sessions(self):
        sid = "legacy-elm"
        vmw._ensure_session(sid, "some-legacy-slug")
        self.assertTrue(vmw.apply_action(sid, "enable_linked_mode", {})["ok"])


class ContentLibraryTests(SimpleTestCase):
    def _deploy(self, lab, **over):
        args = dict(ovf_name=vc.OVF_ITEM, vm_name=vc.OVF_VM, host_id="host-02", datastore_id="ds-02", network_id="net-02")
        args.update(over)
        return lab.act("deploy_ovf", **args)

    def test_the_end_of_life_image_fails_the_lab_even_with_perfect_placement(self):
        lab = _Lab("vmware-ovf-content-library")
        self.assertTrue(self._deploy(lab, ovf_name=vc.OVF_EOL, power_on=True)["ok"])
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("end-of-life", msg)

    def test_a_hand_built_vm_with_the_same_name_is_not_a_library_deployment(self):
        lab = _Lab("vmware-ovf-content-library")
        lab.act("create_vm_wizard", name=vc.OVF_VM, host_id="host-02", datastore_id="ds-02", network_id="net-02", guest_os="Other Linux (64-bit)")
        self.assertFalse(lab.tasks()["image"])

    def test_wrong_placement_and_power_are_each_their_own_task(self):
        lab = _Lab("vmware-ovf-content-library")
        self._deploy(lab, host_id="host-01", datastore_id="ds-01", network_id="net-01")
        t = lab.tasks()
        self.assertEqual((t["image"], t["placement"], t["power"]), (True, False, False))
        self.assertIn("host", vc._t_ovf_placement(lab.state())[1])

    def test_deploy_validates_name_host_datastore_and_network(self):
        lab = _Lab("vmware-ovf-content-library")
        self.assertIn("must start with", self._deploy(lab, vm_name="bad name!")["error"])
        self.assertIn("compute resource", self._deploy(lab, host_id="")["error"])
        self.assertIn("datastore", self._deploy(lab, datastore_id="nope")["error"])
        self.assertIn("network", self._deploy(lab, network_id="nope")["error"])
        self.assertIn("not found", self._deploy(lab, ovf_name="ghost.ova")["error"])
        self.assertTrue(self._deploy(lab)["ok"])
        self.assertIn("already exists", self._deploy(lab)["error"])

    def test_a_full_datastore_refuses_the_deployment(self):
        lab = _Lab("vmware-ovf-content-library")
        entry = vmw._load_session(lab.sid)
        next(d for d in entry["state"]["datastores"] if d["id"] == "ds-02")["free_gb"] = 2
        vmw._save_session(lab.sid, entry)
        self.assertIn("GB free", self._deploy(lab)["error"])

    def test_deleting_a_library_item_fails_the_constraint(self):
        lab = _Lab("vmware-ovf-content-library")
        _fix_ovf(lab)
        entry = vmw._load_session(lab.sid)
        entry["state"]["content_library"][0]["items"] = [i for i in entry["state"]["content_library"][0]["items"] if i["name"] != vc.OVF_EOL]
        vmw._save_session(lab.sid, entry)
        self.assertIn("library item", lab.verdict()[1])


class WizardTests(SimpleTestCase):
    def test_each_wrong_value_names_what_differs_from_the_ticket(self):
        lab = _Lab("create-vm-wizard-do")
        args = dict(WIZARD, cpu=2, memory_mb=8192, disk_provisioning="thick", guest_os="Ubuntu Linux (64-bit)", firmware="BIOS")
        assert lab.act("create_vm_wizard", **args)["ok"]
        msg = vc._t_wiz_hw(lab.state())[1]
        for part in ("2 vCPUs", "8 GB memory", "thick", "guest OS", "BIOS"):
            self.assertIn(part, msg)

    def test_a_partial_build_leaves_the_right_tasks_red(self):
        lab = _Lab("create-vm-wizard-do")
        lab.act("create_vm_wizard", **dict(WIZARD, host_id="host-01", power="poweredOff"))
        t = lab.tasks()
        self.assertEqual((t["created"], t["placement"], t["hardware"], t["network"]), (True, False, True, False))

    def test_a_vm_not_made_by_the_wizard_does_not_count(self):
        lab = _Lab("create-vm-wizard-do")
        lab.act("create_vm", name=vc.WIZ_VM)
        self.assertFalse(lab.tasks()["created"])

    def test_validation_and_datastore_accounting(self):
        lab = _Lab("create-vm-wizard-do")
        self.assertIn("must start", lab.act("create_vm_wizard", **dict(WIZARD, name="-bad"))["error"])
        self.assertIn("between 1 and", lab.act("create_vm_wizard", **dict(WIZARD, cpu=0))["error"])
        self.assertIn("Memory", lab.act("create_vm_wizard", **dict(WIZARD, memory_mb=10**9))["error"])
        self.assertIn("BIOS or EFI", lab.act("create_vm_wizard", **dict(WIZARD, firmware="UEFI2"))["error"])
        self.assertIn("guest operating system", lab.act("create_vm_wizard", **dict(WIZARD, guest_os=""))["error"])
        ds = lambda: next(d for d in lab.state()["datastores"] if d["id"] == "ds-02")["free_gb"]  # noqa: E731
        start = ds()
        lab.act("create_vm_wizard", **dict(WIZARD, power="poweredOff"))
        self.assertAlmostEqual(start - ds(), 8.0, places=1, msg="thin 80 GB reserves 10%")
        lab2 = _Lab("create-vm-wizard-do")
        start2 = next(d for d in lab2.state()["datastores"] if d["id"] == "ds-02")["free_gb"]
        lab2.act("create_vm_wizard", **dict(WIZARD, disk_provisioning="thick", power="poweredOff"))
        self.assertAlmostEqual(start2 - next(d for d in lab2.state()["datastores"] if d["id"] == "ds-02")["free_gb"], 80.0, places=1)

    def test_a_host_in_maintenance_cannot_take_the_vm(self):
        lab = _Lab("create-vm-wizard-do")
        lab.act("enter_maintenance", host_id="host-02")
        self.assertIn("cannot run virtual machines", lab.act("create_vm_wizard", **WIZARD)["error"])

    def test_legacy_sessions_keep_the_old_wizard(self):
        sid = "legacy-wiz"
        vmw._ensure_session(sid, "some-legacy-slug")
        self.assertTrue(vmw.apply_action(sid, "create_vm_wizard", {"name": "old-vm"})["ok"])


class TemplateTests(SimpleTestCase):
    def test_conversion_is_refused_while_the_vm_is_on_and_a_hard_off_fails_the_shutdown_task(self):
        lab = _Lab("template-convert-failed")
        self.assertIn("powered off", lab.act("convert_to_template", vm_name=vc.GOLD)["error"])
        lab.act("power_off", vm_name=vc.GOLD)
        self.assertFalse(lab.tasks()["shutdown"])
        self.assertIn("hard", vc._t_gold_clean(lab.state())[1])

    def test_snapshots_converted_into_the_template_fail_the_policy_task(self):
        lab = _Lab("template-convert-failed")
        lab.act("power_off_guest", vm_name=vc.GOLD)
        lab.act("convert_to_template", vm_name=vc.GOLD)
        tpl = next(t for t in lab.state()["templates"] if t["name"] == vc.GOLD_TPL)
        self.assertEqual(tpl["source_snapshots"], 2)
        self.assertTrue(tpl["clean_shutdown"])
        self.assertFalse(lab.tasks()["snapshots"])
        self.assertTrue(lab.tasks()["shutdown"] and lab.tasks()["convert"])

    def test_the_test_vm_must_come_from_the_new_template(self):
        lab = _Lab("template-convert-failed")
        _fix_template(lab)
        lab2 = _Lab("template-convert-failed")
        for snap in list(lab2.vm(vc.GOLD)["snapshots"]):
            lab2.act("delete_snapshot", vm_name=vc.GOLD, snapshot_id=snap["id"])
        lab2.act("power_off_guest", vm_name=vc.GOLD)
        lab2.act("convert_to_template", vm_name=vc.GOLD)
        lab2.act("deploy_from_template", template_name="rhel8-template", vm_name=vc.GOLD_TEST, host_id="host-01", datastore_id="ds-01", network_id="net-02")
        self.assertFalse(lab2.tasks()["verify"])

    def test_losing_another_template_fails_the_constraint(self):
        lab = _Lab("template-convert-failed")
        _fix_template(lab)
        entry = vmw._load_session(lab.sid)
        entry["state"]["templates"] = [t for t in entry["state"]["templates"] if t["name"] != "ubuntu-2204-template"]
        vmw._save_session(lab.sid, entry)
        self.assertIn("ubuntu-2204-template", lab.verdict()[1])

    def test_duplicate_template_names_are_refused(self):
        lab = _Lab("template-convert-failed")
        lab.act("power_off_guest", vm_name=vc.GOLD)
        lab.act("convert_to_template", vm_name=vc.GOLD)
        self.assertFalse(lab.act("convert_to_template", vm_name=vc.GOLD)["ok"])


class CloneTests(SimpleTestCase):
    def test_each_wrong_choice_turns_exactly_its_task_red(self):
        lab = _Lab("vm-clone-from-template")
        _deploy_clones(lab, hosts=("host-01", "host-01"), power=False)
        t = lab.tasks()
        self.assertEqual(t, {"deployed": True, "spread": False, "placement": True, "identity": True, "power": False})

    def test_the_wrong_template_fails_deployment_and_the_constraint_survives_hand_built_vms(self):
        lab = _Lab("vm-clone-from-template")
        for name, ip in vc.CLONES.items():
            lab.act("deploy_from_template", template_name="ubuntu-2204-template", vm_name=name, host_id="host-01", datastore_id="ds-02",
                    network_id="net-02", customization={"hostname": name, "ip": ip}, power_on=True)
        self.assertFalse(lab.tasks()["deployed"])
        lab2 = _Lab("vm-clone-from-template")
        lab2.act("create_vm", name="web-clone-01")
        self.assertIn("not deployed from the template", lab2.verdict()[1])

    def test_customization_is_validated_and_ips_are_unique(self):
        lab = _Lab("vm-clone-from-template")
        base = dict(template_name=vc.SRC_TPL, vm_name="web-clone-01", host_id="host-01", datastore_id="ds-02", network_id="net-02", power_on=False)
        self.assertIn("valid host name", lab.act("deploy_from_template", **base, customization={"hostname": "bad_name", "ip": "10.20.30.71"})["error"])
        self.assertIn("not a valid IPv4", lab.act("deploy_from_template", **base, customization={"hostname": "web", "ip": "10.20.30.999"})["error"])
        self.assertIn("already in use", lab.act("deploy_from_template", **base, customization={"hostname": "web", "ip": "10.20.30.41"})["error"])
        self.assertIn("Enter a name", lab.act("deploy_from_template", **dict(base, vm_name=""))["error"])
        self.assertTrue(lab.act("deploy_from_template", **base, customization={"hostname": "web-clone-01", "ip": "10.20.30.71"})["ok"])
        self.assertIn("already exists", lab.act("deploy_from_template", **base, customization={"hostname": "x", "ip": "10.20.30.72"})["error"])
        self.assertIn("already in use", lab.act("deploy_from_template", **dict(base, vm_name="web-clone-02"),
                                                customization={"hostname": "y", "ip": "10.20.30.71"})["error"])

    def test_converting_the_source_template_fails_the_constraint(self):
        lab = _Lab("vm-clone-from-template")
        _fix_clone(lab)
        entry = vmw._load_session(lab.sid)
        entry["state"]["templates"] = [t for t in entry["state"]["templates"] if t["name"] != vc.SRC_TPL]
        vmw._save_session(lab.sid, entry)
        self.assertIn(vc.SRC_TPL, lab.verdict()[1])


class DefaultsTests(SimpleTestCase):
    def test_every_session_gets_a_healthy_vcenter_model_for_the_panels(self):
        sid = "plain-session"
        inv = vmw.get_state(sid, "some-legacy-slug")["inventory"]
        v = inv["vcenter"]
        self.assertTrue(v["cert_view"]["valid"])
        self.assertEqual(v["stale_services"], [])
        self.assertLess(next(p for p in v["partition_view"] if p["mount"] == vc.SEAT)["used_pct"], 80)
        self.assertEqual({u["sso_status"] for u in inv["vcenter_users"]}, {"Enabled"})
        self.assertFalse(inv["vcenter_cert_expired"] if "vcenter_cert_expired" in inv else False)

    def test_time_never_decides_a_verdict(self):
        lab = _Lab("vcenter-certificate-expired")
        before = lab.tasks()
        time.sleep(0.01)
        self.assertEqual(lab.tasks(), before)
