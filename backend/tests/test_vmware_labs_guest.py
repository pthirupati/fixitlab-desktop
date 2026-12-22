"""Guest, NSX and SRM labs: console commands run against the engine-side guest model; DFW and SRM are graded from state.

Each lab must fail untouched, fail on a partial or wrong fix, and pass only after its own fix.
"""
from django.test import SimpleTestCase

from apps.vmware_sim import engine as vmw
from apps.vmware_sim import vmware_guest_model as gm
from apps.vmware_sim import vmware_labs as vl
from apps.vmware_sim import vmware_nsx_srm as ns
from tests.test_vmware_labs import _Lab

WEB = "web-prod-01"


def op(lab, operation, /, **payload):
    """An operation whose payload has keys called `action` or `name` cannot go through `_Lab.act(action, ...)`."""
    return vmw.apply_action(lab.sid, operation, payload)


def x(lab, cmd):
    """One console line, exactly as the console sends it (and it reboots the VM when the guest asks to)."""
    res = lab.act("guest_exec", vm_name=WEB, command=cmd)
    assert res["ok"], res
    if res.get("handled") and res.get("reboot"):
        lab.act("reboot", vm_name=WEB)
    return res


def out(lab, cmd):
    res = x(lab, cmd)
    return res.get("lines", []) if res.get("handled") else None


# ── fixes ───────────────────────────────────────────────────────────────────

def _fix_boot(lab):
    x(lab, "mount -o remount,rw /")
    x(lab, "sed -i '/data/s/^/#/' /etc/fstab")
    x(lab, "exit")


def _fix_disk(lab):
    x(lab, 'echo "- - -" > /sys/class/scsi_host/host0/scan')
    x(lab, "parted -s /dev/sdb mklabel gpt mkpart primary ext4 0% 100%")
    x(lab, "mkfs.ext4 /dev/sdb1")
    x(lab, "mkdir -p /data")
    x(lab, "mount /dev/sdb1 /data")
    uuid = [ln for ln in out(lab, "blkid") if "sdb1" in ln][0].split('UUID="')[1].split('"')[0]
    x(lab, f'echo "UUID={uuid} /data ext4 defaults,nofail 0 2" >> /etc/fstab')


def _fix_kmod(lab):
    x(lab, "modprobe br_netfilter")
    x(lab, "sysctl -w net.bridge.bridge-nf-call-iptables=1")
    x(lab, "echo br_netfilter > /etc/modules-load.d/k8s.conf")
    x(lab, 'echo "net.bridge.bridge-nf-call-iptables = 1" > /etc/sysctl.d/99-k8s.conf')
    lab.act("reboot_guest", vm_name=WEB)


def _fix_hung(lab):
    note = "Console shows hung_task warnings: sshd blocked for more than 120 seconds, CPU at 98% and the VMware Tools heartbeat is lost."
    assert lab.act("jira_add_note", kind="findings", note=note)["ok"]
    assert lab.act("confirm_customer_reboot")["ok"]
    assert lab.act("reboot", vm_name=WEB)["ok"]
    assert lab.act("jira_add_note", kind="resolution",
                   note="Reset web-prod-01 after the customer approved the change; guest and SSH are healthy again.")["ok"]


def _fix_nsx(lab):
    rules = lab.state()["nsx"]["firewall_rules"]
    temp = next(r for r in rules if r["name"].startswith("TEMP"))
    assert lab.act("nsx_rule_delete", rule_id=temp["id"])["ok"]
    assert op(lab, "nsx_rule_add", name="App-to-DB-MySQL", sources=["App-Tier"], destinations=["DB-Tier"],
                   services=["MySQL"], action="ALLOW", position=0)["ok"]


def _fix_srm(lab):
    assert lab.act("srm_pair_sites", address=ns.DR_VCENTER["address"], username=ns.DR_VCENTER["user"],
                   password=ns.DR_VCENTER["password"])["ok"]
    for vm, rpo in (("db-prod-01", 15), ("api-prod-01", 60), ("web-prod-01", 60)):
        assert lab.act("srm_set_replication", vm_name=vm, rpo_minutes=rpo)["ok"]
    assert lab.act("srm_create_protection_group", name="PG-Prod", vms=["web-prod-01", "api-prod-01", "db-prod-01"])["ok"]
    assert lab.act("srm_create_recovery_plan", name="RP-Prod-DR", groups=["PG-Prod"])["ok"]
    for vm in ("db-prod-01", "api-prod-01"):
        while lab_plan(lab)["priority"].index(vm) > TIER_INDEX[vm]:
            assert lab.act("srm_move_recovery_vm", plan="RP-Prod-DR", vm_name=vm, direction="up")["ok"]
    assert lab.act("srm_test_recovery_plan", plan="RP-Prod-DR")["test"]["result"] == "passed"
    assert lab.act("srm_cleanup_test")["ok"]


def lab_plan(lab):
    return next(r for r in lab.state()["srm"]["recovery_plans"] if r["name"] == "RP-Prod-DR")


TIER_INDEX = {"db-prod-01": 0, "api-prod-01": 1, "web-prod-01": 2}

FIXES = {
    "vmware-guest-boot-failure": _fix_boot,
    "vmware-guest-disk-missing": _fix_disk,
    "vmware-guest-kernel-module": _fix_kmod,
    "vmware-guest-hung-ssh": _fix_hung,
    "nsx-microsegmentation": _fix_nsx,
    "srm-disaster-recovery": _fix_srm,
}


class FamilyLabTests(SimpleTestCase):
    def test_each_lab_fails_untouched_and_passes_after_its_own_fix(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                lab = _Lab(slug)
                ok, msg = lab.verdict()
                self.assertFalse(ok, f"{slug} auto-passed: {msg}")
                fix(lab)
                ok, msg = lab.verdict()
                self.assertTrue(ok, f"{slug} did not pass after its fix: {msg}")
                self.assertTrue(all(lab.tasks().values()), lab.tasks())

    def test_every_task_is_false_at_the_start(self):
        for slug in FIXES:
            with self.subTest(slug=slug):
                self.assertFalse(any(_Lab(slug).tasks().values()), "a task that is already done is not a task")


# ── boot failure ────────────────────────────────────────────────────────────

class BootFailureTests(SimpleTestCase):
    def test_root_is_read_only_until_remounted(self):
        lab = _Lab("vmware-guest-boot-failure")
        self.assertIn("Read-only file system", out(lab, "sed -i '/data/s/^/#/' /etc/fstab")[0])
        self.assertIn("Read-only file system", out(lab, "echo x >> /etc/fstab")[0])
        self.assertEqual(out(lab, "mount -o remount,rw /"), [])
        self.assertEqual(out(lab, "sed -i '/data/s/^/#/' /etc/fstab"), [])

    def test_journal_and_blkid_explain_the_failure(self):
        lab = _Lab("vmware-guest-boot-failure")
        self.assertTrue(any("Dependency failed for /data" in ln for ln in out(lab, "journalctl -xb")))
        self.assertFalse(any("3f6c1b7e" in ln for ln in out(lab, "blkid")))
        self.assertTrue(any("3f6c1b7e" in ln for ln in out(lab, "cat /etc/fstab")))
        self.assertTrue(any("data.mount" in ln for ln in out(lab, "systemctl --failed")))

    def test_leaving_emergency_mode_without_fixing_the_file_does_not_boot(self):
        lab = _Lab("vmware-guest-boot-failure")
        res = x(lab, "exit")
        self.assertEqual(res["exit"], 1)
        self.assertFalse(res.get("reboot"))
        self.assertIn("Dependency failed for /data", res["lines"][0])
        self.assertFalse(lab.tasks()["boot"])
        # a hard reset from vCenter drops straight back to emergency mode
        lab.act("reboot", vm_name=WEB)
        self.assertTrue(lab.vm(WEB)["boot_failure"])
        self.assertEqual(lab.vm(WEB)["guest"]["mode"], "emergency")

    def test_nofail_and_deleting_the_line_are_also_valid(self):
        for expr in ("s/defaults/defaults,nofail/", "d"):
            with self.subTest(expr=expr):
                lab = _Lab("vmware-guest-boot-failure")
                x(lab, "mount -o remount,rw /")
                x(lab, f"sed -i '/3f6c1b7e/{expr}' /etc/fstab")
                x(lab, "exit")
                ok, msg = lab.verdict()
                self.assertTrue(ok, msg)

    def test_removing_the_root_entry_is_refused_by_the_constraint(self):
        lab = _Lab("vmware-guest-boot-failure")
        x(lab, "mount -o remount,rw /")
        x(lab, "sed -i '/data/s/^/#/' /etc/fstab")
        x(lab, "sed -i '/boot/d' /etc/fstab")
        x(lab, "sed -i '/8f3b2c1a/d' /etc/fstab")
        x(lab, "exit")
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("/boot", msg)

    def test_the_legacy_one_word_fix_is_gone(self):
        lab = _Lab("vmware-guest-boot-failure")
        lab.act("guest_fix_boot", vm_name=WEB)  # the old console shortcut
        # it clears the flag but the guest state still decides the lab
        self.assertFalse(lab.verdict()[0])


# ── disk ────────────────────────────────────────────────────────────────────

class DiskTests(SimpleTestCase):
    def test_each_step_depends_on_the_previous_one(self):
        lab = _Lab("vmware-guest-disk-missing")
        self.assertNotIn("sdb", " ".join(out(lab, "lsblk")))
        self.assertIn("does not exist", out(lab, "mount /dev/sdb1 /data")[0])
        self.assertIn("Could not stat", out(lab, "parted -s /dev/sdb mklabel gpt mkpart primary ext4 0% 100%")[0])
        x(lab, "rescan-scsi-bus.sh")
        self.assertIn("sdb", " ".join(out(lab, "lsblk")))
        self.assertIn("wrong fs type", out(lab, "mount /dev/sdb /data")[0])

    def test_mount_needs_a_filesystem_and_a_mount_point(self):
        lab = _Lab("vmware-guest-disk-missing")
        x(lab, 'echo "- - -" > /sys/class/scsi_host/host1/scan')
        self.assertIn("wrong fs type", out(lab, "mount /dev/sdb /data")[0])
        x(lab, "mkfs.ext4 /dev/sdb")
        self.assertIn("mount point does not exist", out(lab, "mount /dev/sdb /data")[0])
        x(lab, "mkdir /data")
        self.assertEqual(out(lab, "mount /dev/sdb /data"), [])
        self.assertTrue(lab.tasks()["mounted"])

    def test_whole_disk_filesystem_is_accepted_and_fstab_by_device_name_is_valid(self):
        lab = _Lab("vmware-guest-disk-missing")
        x(lab, "rescan-scsi-bus.sh")
        x(lab, "mkfs.xfs /dev/sdb")
        x(lab, "mkdir /data")
        x(lab, "mount /dev/sdb /data")
        x(lab, 'echo "/dev/sdb /data xfs defaults 0 2" >> /etc/fstab')
        ok, msg = lab.verdict()
        self.assertTrue(ok, msg)

    def test_a_wrong_fstab_entry_does_not_persist_the_disk(self):
        lab = _Lab("vmware-guest-disk-missing")
        _fix_disk(lab)
        x(lab, "sed -i '/data/d' /etc/fstab")
        x(lab, 'echo "UUID=00000000-0000-4000-8000-000000000000 /data ext4 defaults,nofail 0 2" >> /etc/fstab')
        self.assertFalse(lab.tasks()["persist"])

    def test_reboot_enumerates_a_hot_added_disk(self):
        lab = _Lab("vmware-guest-disk-missing")
        lab.act("reboot_guest", vm_name=WEB)
        self.assertTrue(lab.tasks()["visible"])

    def test_formatting_a_mounted_disk_is_refused_and_removing_the_vmdk_fails_the_lab(self):
        lab = _Lab("vmware-guest-disk-missing")
        _fix_disk(lab)
        self.assertIn("mounted", out(lab, "mkfs.ext4 /dev/sdb1")[0])
        lab.act("remove_disk", vm_name=WEB, disk_id=lab.vm(WEB)["disks"][1]["id"])
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("virtual disk", msg)

    def test_a_boot_with_the_fstab_entry_mounts_the_disk_again(self):
        lab = _Lab("vmware-guest-disk-missing")
        _fix_disk(lab)
        lab.act("reboot_guest", vm_name=WEB)
        self.assertEqual(lab.vm(WEB)["guest"]["mounts"].get("/data"), "/dev/sdb1")
        self.assertEqual(lab.vm(WEB)["guest"]["mode"], "multi-user")


# ── kernel module ───────────────────────────────────────────────────────────

class KernelModuleTests(SimpleTestCase):
    def test_sysctl_does_not_exist_until_the_module_is_loaded(self):
        lab = _Lab("vmware-guest-kernel-module")
        self.assertIn("cannot stat", out(lab, "sysctl -w net.bridge.bridge-nf-call-iptables=1")[0])
        self.assertIn("not found", out(lab, "modprobe nf_conntrack_nonexistent")[0])
        self.assertIn("not found", out(lab, "modinfo nope")[0])
        self.assertEqual(out(lab, "modprobe br_netfilter"), [])
        self.assertTrue(any("br_netfilter" in ln for ln in out(lab, "lsmod | grep br_netfilter")))
        self.assertEqual(out(lab, "sysctl -w net.bridge.bridge-nf-call-iptables=1"), ["net.bridge.bridge-nf-call-iptables = 1"])

    def test_kubelet_status_follows_the_state(self):
        lab = _Lab("vmware-guest-kernel-module")
        self.assertTrue(any("does not exist" in ln for ln in out(lab, "systemctl status kubelet")))
        x(lab, "modprobe br_netfilter")
        x(lab, "sysctl -w net.bridge.bridge-nf-call-iptables=1")
        self.assertIn("active (running)", " ".join(out(lab, "systemctl status kubelet")))

    def test_restarting_kubelet_is_accepted_not_reported_missing(self):
        lab = _Lab("vmware-guest-kernel-module")
        self.assertEqual(out(lab, "systemctl restart kubelet"), [])
        self.assertTrue(any("does not exist" in ln for ln in out(lab, "systemctl status kubelet")))
        x(lab, "modprobe br_netfilter")
        x(lab, "sysctl -w net.bridge.bridge-nf-call-iptables=1")
        self.assertEqual(out(lab, "systemctl restart kubelet.service"), [])
        self.assertIn("active (running)", " ".join(out(lab, "systemctl status kubelet")))

    def test_runtime_only_changes_do_not_survive_a_reboot(self):
        lab = _Lab("vmware-guest-kernel-module")
        x(lab, "modprobe br_netfilter")
        x(lab, "sysctl -w net.bridge.bridge-nf-call-iptables=1")
        self.assertTrue(lab.tasks()["module"] and lab.tasks()["sysctl"])
        self.assertFalse(lab.tasks()["persist"])
        lab.act("reboot_guest", vm_name=WEB)
        t = lab.tasks()
        self.assertFalse(t["module"] or t["sysctl"] or t["reboot"], "the runtime-only fix must be gone after a reboot")
        self.assertFalse(lab.verdict()[0])

    def test_persisting_only_the_module_leaves_the_setting_off_after_reboot(self):
        lab = _Lab("vmware-guest-kernel-module")
        x(lab, "echo br_netfilter > /etc/modules-load.d/k8s.conf")
        lab.act("reboot_guest", vm_name=WEB)
        t = lab.tasks()
        self.assertTrue(t["module"])
        self.assertFalse(t["sysctl"] or t["persist"] or t["reboot"])

    def test_tee_and_sysctl_system_work(self):
        lab = _Lab("vmware-guest-kernel-module")
        x(lab, "echo br_netfilter | tee /etc/modules-load.d/k8s.conf")
        x(lab, "modprobe br_netfilter")
        x(lab, 'echo "net.bridge.bridge-nf-call-iptables=1" | tee /etc/sysctl.d/99-k8s.conf')
        self.assertIn("Applying", out(lab, "sysctl --system")[0])
        self.assertTrue(lab.tasks()["sysctl"])
        self.assertTrue(lab.tasks()["persist"])
        self.assertIn("k8s.conf", out(lab, "ls /etc/modules-load.d")[0])
        self.assertEqual(out(lab, "cat /etc/modules-load.d/k8s.conf"), ["br_netfilter"])


# ── hung guest ──────────────────────────────────────────────────────────────

class HungGuestTests(SimpleTestCase):
    def test_reset_is_refused_until_findings_and_approval(self):
        lab = _Lab("vmware-guest-hung-ssh")
        for action in ("reboot", "power_off", "suspend"):
            res = lab.act(action, vm_name=WEB)
            self.assertFalse(res["ok"], action)
            self.assertIn("Change control", res["error"])
            self.assertIn("record your findings", res["error"])
        self.assertTrue(lab.vm(WEB)["guest_hung"])
        self.assertFalse(lab.act("confirm_customer_reboot")["ok"])  # approval needs findings first

    def test_findings_must_cite_what_the_console_showed(self):
        lab = _Lab("vmware-guest-hung-ssh")
        for note in ("", "too short", "x" * 80, "Please reboot the server, it is not working at all and the users are angry today."):
            with self.subTest(note=note[:20]):
                self.assertFalse(lab.act("jira_add_note", kind="findings", note=note)["ok"])
        self.assertFalse(lab.act("mark_jira_updated")["ok"], "the one-click legacy button must not satisfy findings")
        self.assertTrue(lab.act("jira_add_note", kind="findings", note="hung_task messages show sshd blocked for more than 120 seconds on the console")["ok"])

    def test_approval_then_reset_recovers_and_the_order_is_recorded(self):
        lab = _Lab("vmware-guest-hung-ssh")
        _fix_hung(lab)
        wf = lab.state()["workflow"]
        self.assertLess(wf["findings_seq"], wf["approved_seq"])
        self.assertLess(wf["approved_seq"], wf["reset_seq"])
        self.assertLess(wf["reset_seq"], wf["resolution_seq"])
        self.assertTrue(lab.verdict()[0])

    def test_power_cycle_after_approval_is_also_a_reset(self):
        lab = _Lab("vmware-guest-hung-ssh")
        lab.act("jira_add_note", kind="findings", note="Console: hung_task, sshd blocked 120 seconds, heartbeat lost, CPU 98 percent.")
        lab.act("confirm_customer_reboot")
        self.assertTrue(lab.act("power_off", vm_name=WEB)["ok"])
        self.assertTrue(lab.act("power_on", vm_name=WEB)["ok"])
        self.assertTrue(lab.tasks()["recovered"])

    def test_resolution_needs_a_reset_and_an_approval_mention(self):
        lab = _Lab("vmware-guest-hung-ssh")
        self.assertIn("approved change", lab.act("jira_add_note", kind="resolution", note="y" * 60)["error"])
        lab.act("jira_add_note", kind="findings", note="Console: hung_task, sshd blocked 120 seconds, heartbeat lost, CPU 98 percent.")
        lab.act("confirm_customer_reboot")
        self.assertIn("after the guest has been reset", lab.act("jira_add_note", kind="resolution", note="y" * 60)["error"])
        lab.act("reboot", vm_name=WEB)
        self.assertIn("approved", lab.act("jira_add_note", kind="resolution", note="Restarted the server after maintenance work today.")["error"])
        self.assertTrue(lab.act("jira_add_note", kind="resolution", note="Reset web-prod-01, approved by the customer; SSH works again.")["ok"])

    def test_other_labs_keep_the_legacy_workflow_actions(self):
        lab = _Lab("vm-tools-outdated")
        self.assertTrue(lab.act("mark_jira_updated")["ok"])
        self.assertTrue(lab.act("confirm_customer_reboot")["ok"])


# ── NSX ─────────────────────────────────────────────────────────────────────

class NsxTests(SimpleTestCase):
    def test_traceflow_names_the_rule_that_decides(self):
        lab = _Lab("nsx-microsegmentation")
        r = lab.act("nsx_traceflow", source="api-prod-01", destination="db-prod-01", service="MySQL")
        self.assertEqual(r["trace"]["verdict"], "DROP")
        self.assertEqual(r["trace"]["rule"], "Default Layer3 Rule")
        r = lab.act("nsx_traceflow", source="web-prod-01", destination="db-prod-01", service="SSH")
        self.assertEqual((r["trace"]["verdict"], r["trace"]["rule"]), ("ALLOW", "TEMP-migration-web-db"))
        self.assertFalse(lab.act("nsx_traceflow", source="web-prod-01", destination="web-prod-01", service="SSH")["ok"])
        self.assertFalse(lab.act("nsx_traceflow", source="web-prod-01", destination="db-prod-01", service="ANY")["ok"])

    def test_rule_order_decides(self):
        lab = _Lab("nsx-microsegmentation")
        # a block placed BELOW the leftover allow does nothing; above it, it works
        op(lab, "nsx_rule_add", name="Block-web-db", sources=["Web-Tier"], destinations=["DB-Tier"], services=["ANY"], action="DROP", position=3)
        self.assertFalse(lab.tasks()["webdb"])
        rid = next(r["id"] for r in lab.state()["nsx"]["firewall_rules"] if r["name"] == "Block-web-db")
        self.assertTrue(lab.act("nsx_rule_move", rule_id=rid, position=0)["ok"])
        self.assertTrue(lab.tasks()["webdb"])

    def test_disabling_the_leftover_rule_is_a_valid_second_route(self):
        lab = _Lab("nsx-microsegmentation")
        temp = next(r for r in lab.state()["nsx"]["firewall_rules"] if r["name"].startswith("TEMP"))
        op(lab, "nsx_rule_edit", rule_id=temp["id"], enabled=False)
        op(lab, "nsx_rule_add", name="App-DB", sources=["App-Tier"], destinations=["DB-Tier"], services=["MySQL"], action="ALLOW", position=0)
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_allow_any_any_is_rejected_by_the_exact_check(self):
        lab = _Lab("nsx-microsegmentation")
        default = lab.state()["nsx"]["firewall_rules"][-1]
        op(lab, "nsx_rule_edit", rule_id=default["id"], action="ALLOW")
        t = lab.tasks()
        self.assertTrue(t["appdb"])
        self.assertFalse(t["exact"])
        self.assertFalse(lab.verdict()[0])

    def test_switching_the_firewall_off_is_not_a_fix(self):
        lab = _Lab("nsx-microsegmentation")
        lab.act("nsx_dfw_toggle", enabled=False)
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("switched off", msg)

    def test_rule_validation(self):
        lab = _Lab("nsx-microsegmentation")
        base = dict(name="R", sources=["App-Tier"], destinations=["DB-Tier"], services=["MySQL"], action="ALLOW")
        for bad, why in ((dict(name=""), "name"), (dict(name="Allow-SSH-Mgmt"), "already exists"), (dict(sources=["Nope-Tier"]), "not a security group"),
                         (dict(services=["GOPHER"]), "Unknown service"), (dict(action="PERMIT"), "Action"), (dict(position=99), "Position"),
                         (dict(position="x"), "number"), (dict(sources=[]), "required"), (dict(applied_to="Nope"), "Applied-to")):
            with self.subTest(why=why):
                res = op(lab, "nsx_rule_add", **{**base, **bad})
                self.assertFalse(res["ok"])
                self.assertIn(why, res["error"])
        self.assertFalse(lab.act("nsx_rule_delete", rule_id="rule-default")["ok"])
        self.assertFalse(lab.act("nsx_rule_move", rule_id="rule-default", position=0)["ok"])
        self.assertFalse(op(lab, "nsx_rule_edit", rule_id="rule-default", enabled=False)["ok"])
        self.assertFalse(lab.act("nsx_rule_move", rule_id="rule-1", position=9)["ok"])
        self.assertTrue(op(lab, "nsx_rule_add", **{**base, "sources": "App-Tier, 10.0.0.0/8"})["ok"])

    def test_cidr_and_applied_to_matching(self):
        lab = _Lab("nsx-microsegmentation")
        op(lab, "nsx_rule_add", name="By-CIDR", sources=["10.20.30.0/24"], destinations=["DB-Tier"], services=["RDP"], action="ALLOW", position=0, applied_to="DB-Tier")
        self.assertEqual(lab.act("nsx_traceflow", source="web-prod-01", destination="db-prod-01", service="RDP")["trace"]["rule"], "By-CIDR")
        op(lab, "nsx_rule_add", name="Not-applied", sources=["any"], destinations=["any"], services=["HTTP"], action="ALLOW", position=0, applied_to="Mgmt-Jump")
        r = lab.act("nsx_traceflow", source="web-prod-01", destination="api-prod-01", service="HTTP")
        self.assertEqual(r["trace"]["verdict"], "DROP")

    def test_legacy_engine_rule_action_is_untouched_for_other_labs_and_refused_here(self):
        lab = _Lab("vm-tools-outdated")
        self.assertTrue(lab.act("create_nsx_firewall_rule", name="x")["ok"])
        nsx_lab = _Lab("nsx-microsegmentation")
        n = len(nsx_lab.state()["nsx"]["firewall_rules"])
        self.assertIn("Add rule", nsx_lab.act("create_nsx_firewall_rule", name="x")["error"])
        self.assertEqual(len(nsx_lab.state()["nsx"]["firewall_rules"]), n)


# ── SRM ─────────────────────────────────────────────────────────────────────

class SrmTests(SimpleTestCase):
    def _paired(self):
        lab = _Lab("srm-disaster-recovery")
        lab.act("srm_pair_sites", address=ns.DR_VCENTER["address"], username=ns.DR_VCENTER["user"], password=ns.DR_VCENTER["password"])
        return lab

    def test_pairing_validates_address_and_credentials(self):
        lab = _Lab("srm-disaster-recovery")
        self.assertIn("required", lab.act("srm_pair_sites", address="", username="a", password="b")["error"])
        self.assertIn("Cannot connect", lab.act("srm_pair_sites", address="vcenter-x.local", username="a", password="b")["error"])
        self.assertIn("login", lab.act("srm_pair_sites", address=ns.DR_VCENTER["address"], username=ns.DR_VCENTER["user"], password="wrong")["error"])
        self.assertFalse(lab.tasks()["paired"])
        for step in ("srm_set_replication", "srm_test_recovery_plan"):
            self.assertIn("Pair the sites", lab.act(step, vm_name="db-prod-01", rpo_minutes=15, plan="x")["error"])

    def test_protection_needs_replication_and_a_plan_needs_a_group(self):
        lab = self._paired()
        self.assertIn("not replicated", lab.act("srm_create_protection_group", name="PG", vms=["db-prod-01"])["error"])
        self.assertIn("at least one", lab.act("srm_create_protection_group", name="PG", vms=[])["error"])
        self.assertIn("not found", lab.act("srm_create_recovery_plan", name="RP", groups=["PG"])["error"])
        lab.act("srm_set_replication", vm_name="db-prod-01", rpo_minutes=15)
        self.assertTrue(lab.act("srm_create_protection_group", name="PG", vms=["db-prod-01"])["ok"])
        self.assertIn("already belongs", lab.act("srm_create_protection_group", name="PG2", vms=["db-prod-01"])["error"])
        self.assertIn("already exists", lab.act("srm_create_protection_group", name="pg", vms=["db-prod-01"])["error"])

    def test_replication_validation_and_datastore_capacity(self):
        lab = self._paired()
        self.assertIn("one of", lab.act("srm_set_replication", vm_name="db-prod-01", rpo_minutes=7)["error"])
        self.assertIn("number", lab.act("srm_set_replication", vm_name="db-prod-01", rpo_minutes="x")["error"])
        self.assertIn("not found", lab.act("srm_set_replication", vm_name="ghost", rpo_minutes=15)["error"])
        free0 = lab.state()["srm"]["dr_datastore"]["free_gb"]
        lab.act("srm_set_replication", vm_name="db-prod-01", rpo_minutes=15)
        self.assertEqual(lab.state()["srm"]["dr_datastore"]["free_gb"], free0 - 500)
        lab.act("srm_set_replication", vm_name="db-prod-01", rpo_minutes=30)  # re-configuring does not double count
        self.assertEqual(lab.state()["srm"]["dr_datastore"]["free_gb"], free0 - 500)
        state = vmw._load_session(lab.sid)
        state["state"]["srm"]["dr_datastore"]["free_gb"] = 10
        vmw._save_session(lab.sid, state)
        self.assertIn("needs", lab.act("srm_set_replication", vm_name="web-prod-01", rpo_minutes=60)["error"])

    def test_loose_rpo_fails_the_task_and_the_test(self):
        lab = self._paired()
        for vm in ("db-prod-01", "api-prod-01", "web-prod-01"):
            lab.act("srm_set_replication", vm_name=vm, rpo_minutes=240)
        self.assertFalse(lab.tasks()["replication"])
        lab.act("srm_create_protection_group", name="PG", vms=["db-prod-01", "api-prod-01", "web-prod-01"])
        lab.act("srm_create_recovery_plan", name="RP", groups=["PG"])
        res = lab.act("srm_test_recovery_plan", plan="RP")
        self.assertEqual(res["test"]["result"], "failed")
        self.assertTrue(any("recovery objective" in p for p in res["test"]["problems"]))
        self.assertFalse(lab.tasks()["test"])

    def test_wrong_start_order_fails_the_test_until_reordered(self):
        lab = self._paired()
        for vm, rpo in (("web-prod-01", 60), ("api-prod-01", 60), ("db-prod-01", 15)):
            lab.act("srm_set_replication", vm_name=vm, rpo_minutes=rpo)
        lab.act("srm_create_protection_group", name="PG", vms=["web-prod-01", "api-prod-01", "db-prod-01"])
        lab.act("srm_create_recovery_plan", name="RP", groups=["PG"])
        res = lab.act("srm_test_recovery_plan", plan="RP")
        self.assertEqual(res["test"]["result"], "failed")
        self.assertTrue(any("starts before" in p for p in res["test"]["problems"]))
        self.assertFalse(lab.tasks()["plan"])
        for vm in ("db-prod-01", "db-prod-01", "api-prod-01"):
            lab.act("srm_move_recovery_vm", plan="RP", vm_name=vm, direction="up")
        self.assertTrue(lab.tasks()["plan"])
        self.assertEqual(lab.act("srm_test_recovery_plan", plan="RP")["test"]["result"], "passed")

    def test_move_validation(self):
        lab = self._paired()
        lab.act("srm_set_replication", vm_name="db-prod-01", rpo_minutes=15)
        lab.act("srm_create_protection_group", name="PG", vms=["db-prod-01"])
        lab.act("srm_create_recovery_plan", name="RP", groups=["PG"])
        self.assertIn("already first", lab.act("srm_move_recovery_vm", plan="RP", vm_name="db-prod-01", direction="up")["error"])
        self.assertIn("already last", lab.act("srm_move_recovery_vm", plan="RP", vm_name="db-prod-01", direction="down")["error"])
        self.assertIn("not part", lab.act("srm_move_recovery_vm", plan="RP", vm_name="web-prod-01", direction="up")["error"])
        self.assertIn("up or down", lab.act("srm_move_recovery_vm", plan="RP", vm_name="db-prod-01", direction="left")["error"])
        self.assertIn("not found", lab.act("srm_move_recovery_vm", plan="nope", vm_name="db-prod-01", direction="up")["error"])

    def test_a_partial_plan_fails_and_the_test_leaves_production_alone(self):
        lab = _Lab("srm-disaster-recovery")
        before = [(v["name"], v["power"], v["host_id"]) for v in lab.state()["vms"]]
        _fix_srm(lab)
        after = [(v["name"], v["power"], v["host_id"]) for v in lab.state()["vms"]]
        self.assertEqual(before, after)
        self.assertTrue(lab.verdict()[0])

    def test_cleanup_is_required_and_a_second_test_needs_it(self):
        lab = self._paired()
        for vm, rpo in (("db-prod-01", 15), ("api-prod-01", 60), ("web-prod-01", 60)):
            lab.act("srm_set_replication", vm_name=vm, rpo_minutes=rpo)
        lab.act("srm_create_protection_group", name="PG", vms=["db-prod-01", "api-prod-01", "web-prod-01"])
        lab.act("srm_create_recovery_plan", name="RP", groups=["PG"])
        self.assertIn("no test environment", lab.act("srm_cleanup_test")["error"])
        lab.act("srm_test_recovery_plan", plan="RP")
        self.assertFalse(lab.tasks()["cleanup"])
        self.assertIn("already running", lab.act("srm_test_recovery_plan", plan="RP")["error"])
        lab.act("srm_cleanup_test")
        self.assertTrue(lab.tasks()["cleanup"])
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_legacy_one_click_srm_actions_cannot_corrupt_the_model(self):
        lab = _Lab("srm-disaster-recovery")
        before = lab.state()["srm"]
        for action in ("configure_srm", "srm_test_recovery", "srm_failover"):
            self.assertFalse(lab.act(action)["ok"], action)
        self.assertEqual(lab.state()["srm"], before)
        other = _Lab("vm-tools-outdated")
        self.assertTrue(other.act("configure_srm")["ok"])

    def test_failover_is_a_constraint_violation(self):
        lab = _Lab("srm-disaster-recovery")
        _fix_srm(lab)
        entry = vmw._load_session(lab.sid)
        entry["state"]["srm"]["failover_executed"] = True
        vmw._save_session(lab.sid, entry)
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("failover", msg)


# ── guest model unit tests ──────────────────────────────────────────────────

class GuestModelTests(SimpleTestCase):
    def _vm(self):
        lab = _Lab("vmware-guest-disk-missing")
        return lab, lab.vm(WEB)

    def test_unmodelled_commands_are_declined(self):
        lab, _ = self._vm()
        for line in ("uname -r", "ps aux", "vi /etc/fstab", "echo hi; echo there", "ls /tmp", "cat /etc/hostname", "echo x > /tmp/y", "", "echo 'unterminated"):
            with self.subTest(line=line):
                self.assertFalse(lab.act("guest_exec", vm_name=WEB, command=line).get("handled"), line)

    def test_other_vms_and_other_labs_are_never_intercepted(self):
        lab = _Lab("vm-tools-outdated")
        self.assertFalse(lab.act("guest_exec", vm_name=WEB, command="cat /etc/fstab").get("handled"))
        self.assertFalse(lab.act("guest_exec", vm_name="api-prod-01", command="cat /etc/fstab").get("handled"))
        self.assertIn("not found", lab.act("guest_exec", vm_name="ghost", command="ls")["error"])
        lab2 = _Lab("vmware-guest-disk-missing")
        self.assertFalse(lab2.act("guest_exec", vm_name="api-prod-01", command="cat /etc/fstab").get("handled"))
        self.assertFalse(lab2.act("guest_exec", vm_name=WEB, command=["x"])["ok"])

    def test_powered_off_guest_runs_nothing(self):
        lab, _ = self._vm()
        lab.act("power_off", vm_name=WEB)
        self.assertFalse(lab.act("guest_exec", vm_name=WEB, command="cat /etc/fstab").get("handled"))

    def test_pipelines_and_grep(self):
        lab = _Lab("vmware-guest-disk-missing")
        self.assertEqual(out(lab, "cat /etc/fstab | grep swap"), ["/dev/mapper/rootvg-swap none swap defaults 0 0"])
        self.assertEqual(out(lab, "cat /etc/fstab | grep -v UUID | head -n 1"), ["/dev/mapper/rootvg-swap none swap defaults 0 0"])
        self.assertEqual(out(lab, "cat /etc/fstab | grep -i NOTHERE"), [])
        self.assertEqual(out(lab, "cat /etc/fstab | tail -1"), ["/dev/mapper/rootvg-swap none swap defaults 0 0"])
        self.assertIsNone(out(lab, "cat /etc/fstab | awk '{print $1}'"))

    def test_messages_for_bad_usage(self):
        lab = _Lab("vmware-guest-disk-missing")
        x(lab, "rescan-scsi-bus.sh")
        self.assertIn("No such file", out(lab, 'echo "- - -" > /sys/class/scsi_host/host9/scan')[0])
        self.assertIn("No such file", out(lab, "cat /etc/modules-load.d/none.conf")[0])
        self.assertIn("cannot open", out(lab, "mkfs.ext4 /dev/sdz1")[0])
        x(lab, "mkfs.ext4 /dev/sdb")
        self.assertIn("contains a ext4", out(lab, "mkfs.ext4 /dev/sdb")[0])
        self.assertIn("Creating filesystem", out(lab, "mkfs.ext4 -F /dev/sdb")[0])
        self.assertIn("not mounted", out(lab, "umount /data")[0])
        self.assertIn("special device", out(lab, "mount /dev/sdq /data")[0])

    def test_lsblk_df_fdisk_and_findmnt_reflect_the_state(self):
        lab = _Lab("vmware-guest-disk-missing")
        _fix_disk(lab)
        self.assertTrue(any("sdb1" in ln and "/data" in ln for ln in out(lab, "lsblk")))
        self.assertTrue(any("/data" in ln for ln in out(lab, "df -h")))
        self.assertTrue(any("sdb" in ln for ln in out(lab, "fdisk -l")))
        self.assertTrue(any("/data" in ln for ln in out(lab, "findmnt")))
        self.assertTrue(any("/data" in ln for ln in out(lab, "mount")))
        self.assertEqual(out(lab, "umount /data"), [])
        self.assertFalse(any("/data" in ln for ln in out(lab, "df -h")))

    def test_mount_a_respects_nofail_and_reports_missing_devices(self):
        lab = _Lab("vmware-guest-boot-failure")
        x(lab, "mount -o remount,rw /")
        self.assertIn("can't find", out(lab, "mount -a")[0])
        x(lab, "sed -i 's/defaults 0 2/defaults,nofail 0 2/' /etc/fstab")
        self.assertEqual(out(lab, "mount -a"), [])
