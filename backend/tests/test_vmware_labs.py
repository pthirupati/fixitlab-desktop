"""Rebuilt vSphere labs: faults are planted in the inventory, facts are derived, graders fail closed.

Each lab must fail untouched, fail on a wrong or partial fix, and pass only after its own fix. One lab's fix must
not satisfy another lab.
"""
import uuid

from django.test import SimpleTestCase

from apps.vmware_sim import engine as vmw
from apps.vmware_sim import vmware_labs as vl


class _Lab:
    def __init__(self, slug):
        self.slug, self.sid = slug, str(uuid.uuid4())
        vmw._ensure_session(self.sid, slug)

    def act(self, action, **p):
        return vmw.apply_action(self.sid, action, p)

    def state(self):
        s = vmw._load_session(self.sid)["state"]
        return s

    def verdict(self):
        return vmw.validate_vmware_lab(self.sid, self.slug)

    def tasks(self):
        return {t["id"]: t["done"] for t in vmw.vmware_lab_task_results(self.sid, self.slug)}

    def vm(self, name):
        return next(v for v in self.state()["vms"] if v["name"] == name)


def _fix_powered_off(lab):
    lab.act("exit_maintenance", host_name="esxi-01.fixitlab.local")
    lab.act("power_on", vm_name="web-prod-01")


def _fix_snapshots(lab):
    for s in list(lab.vm("web-prod-01")["snapshots"]):
        lab.act("delete_snapshot", vm_name="web-prod-01", snapshot_id=s["id"])
    lab.act("consolidate_snapshots", vm_name="web-prod-01")


def _fix_cpu_ready(lab):
    lab.act("migrate_vm", vm_name=vl.BATCH, target_host="esxi-02.fixitlab.local")


def _fix_network(lab):
    nic = lab.vm("web-prod-01")["nics"][0]["id"]
    lab.act("edit_nic", vm_name="web-prod-01", nic_id=nic, network_id="net-02")


def _fix_datastore(lab):
    for n in ("old-build-agent-03", "template-rhel7-old"):
        lab.act("delete_vm", vm_name=n)


def _fix_tools(lab):
    for n in ("web-prod-01", "api-prod-01", "db-prod-01"):
        lab.act("upgrade_vmware_tools", vm_name=n)  # the action the VM summary button sends


def _fix_question(lab):
    lab.act("answer_question", vm_name="web-prod-01", choice="I moved it")


FIXES = {
    "vmware-guest-powered-off": _fix_powered_off,
    "vm-snapshot-chain-long": _fix_snapshots,
    "vm-cpu-ready-high": _fix_cpu_ready,
    "vm-network-disconnected": _fix_network,
    "datastore-almost-full": _fix_datastore,
    "vm-tools-outdated": _fix_tools,
    "vm-question-pending": _fix_question,
}


class RegisteredLabTests(SimpleTestCase):
    def test_every_core_lab_is_registered(self):
        self.assertLessEqual(set(FIXES), set(vl.LABS))

    def test_fail_untouched_pass_after_own_fix(self):
        for slug, fix in FIXES.items():
            with self.subTest(slug=slug):
                lab = _Lab(slug)
                ok, msg = lab.verdict()
                self.assertFalse(ok, f"{slug} auto-passed: {msg}")
                fix(lab)
                ok, msg = lab.verdict()
                self.assertTrue(ok, f"{slug} did not pass after its fix: {msg}")
                self.assertTrue(all(lab.tasks().values()), lab.tasks())

    def test_one_labs_fix_does_not_satisfy_another(self):
        for slug in FIXES:
            for other, fix in FIXES.items():
                if other == slug:
                    continue
                with self.subTest(slug=slug, other=other):
                    lab = _Lab(slug)
                    try:
                        fix(lab)
                    except StopIteration:
                        continue  # the other lab's objects do not exist here, which is the point
                    self.assertFalse(lab.verdict()[0], f"{other}'s fix passed {slug}")

    def test_registered_graders_ignore_unknown_rules(self):
        lab = _Lab("vm-tools-outdated")
        self.assertIsNotNone(vl.validate(lab.state(), "vm-tools-outdated"))
        self.assertIsNone(vl.validate(lab.state(), "something-else"))


class MechanicsTests(SimpleTestCase):
    def test_powered_off_cause_is_the_host_and_message_says_so(self):
        lab = _Lab("vmware-guest-powered-off")
        res = lab.act("power_on", vm_name="web-prod-01")
        self.assertFalse(res["ok"])
        self.assertIn("maintenance", res["error"])
        # a different valid route: placing the VM on a host that can run it also fixes the host task
        lab.act("migrate_vm", vm_name="web-prod-01", target_host="esxi-02.fixitlab.local")
        self.assertTrue(lab.act("power_on", vm_name="web-prod-01")["ok"])
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_delete_all_snapshots_then_consolidate_is_the_manager_route(self):
        lab = _Lab("vm-snapshot-chain-long")
        self.assertTrue(lab.act("delete_all_snapshots", vm_name="web-prod-01")["ok"])
        self.assertFalse(lab.tasks()["consolidate"])
        self.assertTrue(lab.act("consolidate_snapshots", vm_name="web-prod-01")["ok"])
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])
        self.assertIn("no snapshots", lab.act("delete_all_snapshots", vm_name="web-prod-01")["error"])

    def test_stale_snapshots_revert_destroys_data_and_fails_the_lab(self):
        lab = _Lab("vm-snapshot-chain-long")
        snaps = lab.vm("web-prod-01")["snapshots"]
        lab.act("revert_snapshot", vm_name="web-prod-01", snapshot_id=snaps[0]["id"])
        _fix_snapshots(lab)
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("reverted", msg)

    def test_snapshot_space_returns_only_after_consolidation(self):
        lab = _Lab("vm-snapshot-chain-long")
        ds = lambda: next(d for d in lab.state()["datastores"] if d["name"] == "datastore-ssd-01")["free_gb"]  # noqa: E731
        start = ds()
        big = lab.vm("web-prod-01")["snapshots"][0]
        lab.act("delete_snapshot", vm_name="web-prod-01", snapshot_id=big["id"])
        self.assertTrue(lab.vm("web-prod-01")["needs_consolidation"])
        self.assertAlmostEqual(ds(), start + 38 - 38 * vl.ORPHAN_SHARE, places=1)
        self.assertFalse(lab.tasks()["consolidate"])
        self.assertTrue(lab.act("consolidate_snapshots", vm_name="web-prod-01")["ok"])
        self.assertAlmostEqual(ds(), start + 38, places=1)
        self.assertIn("does not need", lab.act("consolidate_snapshots", vm_name="web-prod-01")["error"])

    def test_cpu_ready_follows_the_host_ratio_and_powering_off_the_batch_vm_is_refused(self):
        lab = _Lab("vm-cpu-ready-high")
        self.assertGreater(vl.cpu_ready_pct(lab.state(), lab.vm("web-prod-01")), 10)
        lab.act("power_off", vm_name=vl.BATCH)
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("ETL", msg)
        # right-sizing is the other valid route
        lab2 = _Lab("vm-cpu-ready-high")
        lab2.act("power_off", vm_name=vl.BATCH)
        lab2.act("edit_vm", vm_name=vl.BATCH, cpu=12)
        lab2.act("power_on", vm_name=vl.BATCH)
        self.assertTrue(lab2.verdict()[0], lab2.verdict()[1])

    def test_moving_the_problem_to_another_host_still_fails_the_ratio_task(self):
        lab = _Lab("vm-cpu-ready-high")
        lab.act("power_off", vm_name=vl.BATCH)
        lab.act("edit_vm", vm_name=vl.BATCH, cpu=100)
        lab.act("migrate_vm", vm_name=vl.BATCH, target_host="esxi-02.fixitlab.local")
        lab.act("power_on", vm_name=vl.BATCH)
        t = lab.tasks()
        self.assertTrue(t["ready"], "web-prod-01 itself is fine now")
        self.assertFalse(t["ratio"], "but the other host is now oversubscribed")
        self.assertIn("esxi-02", lab.verdict()[1])

    def test_disconnected_adapter_stays_silent_across_perf_ticks(self):
        lab = _Lab("vm-network-disconnected")
        for _ in range(3):
            vmw.get_state(lab.sid, lab.slug)
        self.assertEqual(lab.vm("web-prod-01")["net_mbps"], 0)
        self.assertFalse(lab.tasks()["traffic"], "a VM with a dead NIC must not already show traffic")

    def test_add_disk_messages_name_the_real_device_and_the_missing_disk(self):
        lab = _Lab("vmware-add-disk")
        placement = next(t for t in vmw.vmware_lab_task_results(lab.sid, lab.slug) if t["id"] == "placement")
        self.assertFalse(placement["done"])
        self.assertIn("no new disk", str(placement))
        res = lab.act("add_disk", vm_name="web-prod-01", size_gb=120, thin=False, datastore_id="ds-02")
        self.assertTrue(res["ok"], res)
        self.assertIn("/dev/sdb", res["message"])
        self.assertNotIn("/dev/sdc", res["message"])

    def test_network_needs_both_the_adapter_and_the_vlan(self):
        lab = _Lab("vm-network-disconnected")
        nic = lab.vm("web-prod-01")["nics"][0]["id"]
        lab.act("set_nic_connected", vm_name="web-prod-01", nic_id=nic, connected=True)
        t = lab.tasks()
        self.assertTrue(t["connected"])
        self.assertFalse(t["vlan"])
        self.assertFalse(lab.verdict()[0])

    def test_datastore_lab_forbids_deleting_production(self):
        lab = _Lab("datastore-almost-full")
        lab.act("power_off", vm_name="db-prod-01")
        lab.act("delete_vm", vm_name="db-prod-01")
        for n in ("old-build-agent-03", "template-rhel7-old"):
            lab.act("delete_vm", vm_name=n)
        ok, msg = lab.verdict()
        self.assertFalse(ok)
        self.assertIn("db-prod-01", msg)

    def test_datastore_lab_accepts_adding_capacity_too(self):
        lab = _Lab("datastore-almost-full")
        lab.act("expand_datastore", datastore="datastore-ssd-01", gb=500)
        self.assertTrue(lab.verdict()[0], lab.verdict()[1])

    def test_question_answer_matters(self):
        lab = _Lab("vm-question-pending")
        res = lab.act("power_on", vm_name="web-prod-01")
        self.assertFalse(res["ok"])
        self.assertIn("question", res["error"])
        self.assertIn("Choose one", lab.act("answer_question", vm_name="web-prod-01", choice="shrug")["error"])
        self.assertIn("Choose one", lab.act("answer_question", vm_name="web-prod-01")["error"])
        self.assertTrue(lab.act("answer_question", vm_name="web-prod-01", choice="I copied it")["ok"])
        t = lab.tasks()
        self.assertTrue(t["answer"] and t["power"])
        self.assertFalse(t["identity"])
        self.assertFalse(lab.verdict()[0])

    def test_untouched_labs_report_the_next_step_not_a_constraint(self):
        """The first message a learner sees must point at the work, never at a constraint the start state 'violates'."""
        for slug in FIXES:
            with self.subTest(slug=slug):
                ok, msg = _Lab(slug).verdict()
                self.assertFalse(ok)
                self.assertNotIn("production VM", msg)

    def test_tools_labs_need_every_vm(self):
        lab = _Lab("vm-tools-outdated")
        lab.act("upgrade_vmware_tools", vm_name="web-prod-01")
        self.assertEqual(lab.tasks(), {"web": True, "api": False, "db": False})

    def test_tools_cannot_be_upgraded_on_a_powered_off_vm(self):
        lab = _Lab("vm-tools-outdated")
        lab.act("power_off", vm_name="web-prod-01")
        self.assertIn("powered on", lab.act("upgrade_vmware_tools", vm_name="web-prod-01")["error"])

    def test_state_read_exposes_the_checklist_and_ticket(self):
        lab = _Lab("vm-tools-outdated")
        view = vmw.get_state(lab.sid, lab.slug)
        self.assertEqual(view["inventory"]["lab"]["total"], 3)
        self.assertEqual(view["inventory"]["goal"]["title"], vl.LABS[lab.slug]["ticket"]["title"])


class HardeningTests(SimpleTestCase):
    def test_garbage_payloads_are_refused_not_raised(self):
        lab = _Lab("vm-tools-outdated")
        for action, payload in [("create_vcenter_user", {"username": {"a": 1}}), ("create_datastore", {"name": [1, 2]}),
                                ("set_vcenter_role", {"role": -1}), ("update_dvs", {"mtu": "host-01"}),
                                ("deploy_from_template", {"template_name": True}), ("reset_user_password", {"password": [1]})]:
            with self.subTest(action=action):
                res = lab.act(action, **payload)
                self.assertIs(res["ok"], False)
        self.assertEqual(vmw.apply_action(lab.sid, "", {})["error"], "Missing action")
        self.assertIn("payload", vmw.apply_action(lab.sid, "power_on", [1])["error"])

    def test_unknown_legacy_rule_fails_closed(self):
        sid = str(uuid.uuid4())
        entry = vmw._ensure_session(sid, "legacy-unregistered-slug")
        entry["state"]["validation"] = {"some_future_rule": True}
        vmw._save_session(sid, entry)
        ok, msg = vmw.validate_vmware_lab(sid, "legacy-unregistered-slug")
        self.assertFalse(ok)
        self.assertIn("not implemented", msg)
