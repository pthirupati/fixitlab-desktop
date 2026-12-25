"""Graded GCP labs: each is graded on the Cloud Console simulator state (firewall evaluation, effective routes, IAM
permissions, health probes), cannot be passed by a shortcut or by another lab's fix, and every control its fix uses
exists in the console UI."""

import pathlib
import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import gcp_engine as ge
from apps.vmware_sim import gcp_labs as gl
from apps.vmware_sim import gcp_model as gm

FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"

CORP, IAP = gm.CORP_RANGE, gm.IAP_RANGE
APP, WSA, ONCALL = f"serviceAccount:{gl.APP_SA}", f"serviceAccount:{gl.WEB_SA}", gl.ONCALL
SETTLE = ("settle", {})


def act(name, /, **payload):
    return (name, payload)


def ctest(**kw):
    return act("connectivity_test", **kw)


FIX = {
    "gcp-attach-persistent-disk": [
        act("create_snapshot", disk_name="disk-data-unattached"),
        act("attach_disk", instance_name="web01", disk_name="disk-data-unattached", device_name="data1", mode="rw"),
        act("ssh_exec", instance_name="web01", command="lsblk")],
    "gcp-firewall-blocks-ssh": [
        ctest(source_ip=gm.CORP_CLIENT_IP, destination_ip="10.128.0.4", destination_port=22),
        act("create_firewall_rule", name="allow-ssh-office", protocols="tcp:22", action="ALLOW", source_ranges=[CORP], target_tags=["web"]),
        ctest(source_ip=gm.CORP_CLIENT_IP, destination_ip="10.128.0.4", destination_port=22)],
    "gcp-instance-undersized-resize": [
        act("stop_instance", instance_name="web01"), SETTLE,
        act("set_machine_type", instance_name="web01", machine_type="e2-standard-2"),
        act("start_instance", instance_name="web01"), SETTLE,
        act("ssh_exec", instance_name="web01", command="free -m")],
    "gcp-firewall-deny-priority-override": [
        ctest(source_ip=gm.CORP_CLIENT_IP, destination_ip="10.128.0.4", destination_port=22),
        act("update_firewall_rule", name="allow-ssh-corp", priority=400),
        ctest(source_ip=gm.CORP_CLIENT_IP, destination_ip="10.128.0.4", destination_port=22)],
    "gcp-iap-tunnel-ssh-no-external-ip": [
        act("create_firewall_rule", name="allow-ssh-iap", protocols="tcp:22", action="ALLOW", source_ranges=[IAP], target_tags=["web"]),
        act("add_iam_binding", member=ONCALL, role="roles/iap.tunnelResourceAccessor"),
        act("ssh_exec", instance_name="web01", via_iap=True, as_member=ONCALL, command="hostname")],
    "gcp-disk-full-online-resize": [
        act("create_snapshot", disk_name="app-data"),
        act("resize_disk", disk_name="app-data", size_gb=200),
        act("ssh_exec", instance_name="web01", command="sudo resize2fs /dev/disk/by-id/google-data1")],
    "gcp-spot-vm-preempted": [
        act("set_scheduling", instance_name="orders-worker", provisioning_model="STANDARD", automatic_restart=True, on_host_maintenance="MIGRATE"),
        act("start_instance", instance_name="orders-worker"), SETTLE],
    "gcp-iam-overbroad-service-account": [
        act("add_bucket_iam", bucket=gl.ASSETS, member=APP, role="roles/storage.objectViewer"),
        act("add_iam_binding", member=APP, role="roles/cloudsql.client"),
        act("remove_iam_binding", member=APP, role="roles/editor")],
    "gcp-vm-scopes-missing-logging": [
        act("add_iam_binding", member=WSA, role="roles/logging.logWriter"),
        act("stop_instance", instance_name="web01"), SETTLE,
        act("set_service_account", instance_name="web01", scopes=["cloud-platform"]),
        act("start_instance", instance_name="web01"), SETTLE],
    "gcp-bucket-public-exposure": [
        act("remove_bucket_iam", bucket=gl.EXPORTS, member="allUsers", role="roles/storage.objectViewer"),
        act("set_bucket_uniform_access", bucket=gl.EXPORTS, enabled=True),
        act("set_bucket_public_access_prevention", bucket=gl.EXPORTS, value="enforced")],
    "gcp-private-vm-nat-egress": [
        act("delete_route", name="corp-forced-tunnel"),
        act("create_router", name="router-uc1", region="us-central1", network="vpc-prod"),
        act("create_nat", router="router-uc1", name="nat-uc1"),
        ctest(source_instance="batch01", destination_ip=gm.PYPI_IP, destination_port=443)],
    "gcp-lb-health-check-firewall": [
        act("create_firewall_rule", name="allow-lb-probes", protocols="tcp:80", action="ALLOW", source_ranges=list(gm.HC_RANGES), target_tags=["web"]),
        act("update_health_check", name="hc-web-http", port=80)],
    "gcp-alert-policy-never-fires": [
        act("create_notification_channel", name="oncall-email", email="oncall@fixitlab.io"),
        act("update_alert_policy", name="web01-high-cpu", channels=["oncall-email"], threshold=85, duration_min=8)],
}
SLUGS = list(FIX)


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "gcp-labs"}})
class GcpLabBase(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        ge.get_state(sid, slug)
        ge.apply_action(sid, "login", {"user": "admin@fixitlab.io"})
        return sid

    def settle(self, sid):
        entry = ge._load(sid)
        for i in entry["state"]["instances"]:
            if i.get("_transition"):
                i["_transition"]["started_ts"] = 0
        ge._save(sid, entry)
        ge.get_state(sid)

    def do(self, sid, step, ok=True):
        action, payload = step
        if action == "settle":
            return self.settle(sid)
        res = ge.apply_action(sid, action, payload)
        if ok:
            self.assertTrue(res.get("ok"), f"{action} {payload}: {res}")
        return res

    def run_steps(self, sid, steps, ok=True):
        for step in steps:
            self.do(sid, step, ok)

    def check(self, sid, slug):
        self.settle(sid)
        return ge.validate_gcp_lab(sid, slug)

    def tasks(self, sid, slug):
        return {t["id"]: t for t in ge.lab_task_results(sid, slug)}

    def state(self, sid):
        return ge._load(sid)["state"]


class RegistryTests(SimpleTestCase):
    def test_labs_registered_with_real_structure(self):
        self.assertGreaterEqual(len(gl.LABS.labs), 8)
        self.assertTrue(set(SLUGS) <= set(gl.LABS.labs))  # wave-2 labs live in test_gcp_labs_wave2
        for slug, lab in gl.LABS.labs.items():
            self.assertTrue(slug.startswith(("gcp-", "academy-gcp-")))
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["constraints"], slug)
            self.assertTrue(lab["limitations"], slug)


class LabFlowTests(GcpLabBase):
    def test_untouched_fails_with_reason_and_last_task_not_done(self):
        for slug in SLUGS:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                ok, msg = self.check(sid, slug)
                self.assertFalse(ok, f"{slug} passes with no work")
                self.assertNotEqual(msg, "NO_VALIDATION_SCRIPT")
                self.assertTrue(msg)
                tasks = ge.lab_task_results(sid, slug)
                self.assertFalse(tasks[-1]["done"], f"{slug}: last task true at start")
                self.assertFalse(all(t["done"] for t in tasks))

    def test_documented_fix_passes(self):
        for slug, steps in FIX.items():
            with self.subTest(slug=slug):
                sid = self.start(slug)
                self.run_steps(sid, steps)
                ok, msg = self.check(sid, slug)
                self.assertTrue(ok, f"{slug}: {msg}")
                self.assertTrue(all(t["done"] for t in ge.lab_task_results(sid, slug)))

    def test_partial_fixes_do_not_pass(self):
        for slug, steps in FIX.items():
            for k in range(len(steps)):
                if k < len(steps) and steps[k] is SETTLE:
                    continue  # a settle only waits for the previous step; the check settles anyway
                with self.subTest(slug=slug, steps_done=k):
                    sid = self.start(slug)
                    self.run_steps(sid, steps[:k])
                    ok, msg = self.check(sid, slug)
                    self.assertFalse(ok, f"{slug} passed after only {k} of {len(steps)} steps")

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in SLUGS:
            for other, steps in FIX.items():
                if other == slug:
                    continue
                with self.subTest(slug=slug, other_fix=other):
                    sid = self.start(slug)
                    self.run_steps(sid, steps, ok=False)
                    ok, _ = self.check(sid, slug)
                    self.assertFalse(ok)

    def test_no_slug_substring_preset_runs_for_registered_labs(self):
        for slug in SLUGS:
            sid = self.start(slug)
            st = self.state(sid)
            self.assertTrue(st["graded"])
            self.assertEqual(st["broken"], {})
            self.assertEqual(st["lab_slug"], slug)

    def test_state_exposes_lab_block(self):
        sid = self.start("gcp-bucket-public-exposure")
        lab = ge.get_state(sid)["state"]["lab"]
        self.assertEqual(lab["total"], 4)
        self.assertEqual(lab["done"], 0)

    def test_tasks_flip_independently(self):
        sid = self.start("gcp-iam-overbroad-service-account")
        self.do(sid, FIX["gcp-iam-overbroad-service-account"][1])
        t = self.tasks(sid, "gcp-iam-overbroad-service-account")
        self.assertTrue(t["sql"]["done"])
        self.assertFalse(t["bucket"]["done"])
        self.assertFalse(t["remove"]["done"])
        sid = self.start("gcp-bucket-public-exposure")
        self.do(sid, FIX["gcp-bucket-public-exposure"][2])
        t = self.tasks(sid, "gcp-bucket-public-exposure")
        self.assertTrue(t["pap"]["done"])
        self.assertFalse(t["ubla"]["done"])
        sid = self.start("gcp-lb-health-check-firewall")
        self.do(sid, FIX["gcp-lb-health-check-firewall"][1])
        t = self.tasks(sid, "gcp-lb-health-check-firewall")
        self.assertTrue(t["port"]["done"])
        self.assertFalse(t["firewall"]["done"])
        self.assertFalse(t["healthy"]["done"])

    def test_one_click_training_tools_are_refused(self):
        sid = self.start("gcp-bucket-public-exposure")
        for action in ("clear_failure", "inject_failure"):
            res = ge.apply_action(sid, action, {})
            self.assertFalse(res["ok"])
            self.assertIn("graded", res["error"])


class ShortcutAndCollateralTests(GcpLabBase):
    def test_opening_ssh_to_the_world_fails_the_firewall_labs(self):
        for slug in ("gcp-firewall-blocks-ssh", "gcp-firewall-deny-priority-override", "gcp-iap-tunnel-ssh-no-external-ip"):
            sid = self.start(slug)
            self.run_steps(sid, FIX[slug])
            self.do(sid, act("create_firewall_rule", name="allow-ssh-world", protocols="tcp:22", action="ALLOW", priority=100, source_ranges=["0.0.0.0/0"], target_tags=["web"]))
            ok, msg = self.check(sid, slug)
            self.assertFalse(ok, slug)

    def test_deleting_the_incident_lockdown_fails(self):
        slug = "gcp-firewall-deny-priority-override"
        sid = self.start(slug)
        self.do(sid, ctest(source_ip=gm.CORP_CLIENT_IP, destination_ip="10.128.0.4", destination_port=22))
        self.do(sid, act("delete_firewall_rule", name="deny-ssh-incident-lockdown"))
        self.do(sid, act("update_firewall_rule", name="allow-ssh-corp", priority=400))
        self.do(sid, ctest(source_ip=gm.CORP_CLIENT_IP, destination_ip="10.128.0.4", destination_port=22))
        ok, msg = self.check(sid, slug)
        self.assertFalse(ok)
        self.assertIn("lockdown", msg)

    def test_deny_wins_ties_and_lower_number_wins(self):
        sid = self.start("gcp-firewall-deny-priority-override")
        st = self.state(sid)
        vm = gl.inst(st, "web01")
        self.assertFalse(gm.firewall_verdict(st, vm, direction="INGRESS", remote_ip=gm.CORP_CLIENT_IP, port=22)[0])
        self.do(sid, act("update_firewall_rule", name="allow-ssh-corp", priority=500))
        st = self.state(sid)
        self.assertFalse(gm.firewall_verdict(st, gl.inst(st, "web01"), direction="INGRESS", remote_ip=gm.CORP_CLIENT_IP, port=22)[0], "DENY wins at equal priority")
        self.do(sid, act("update_firewall_rule", name="allow-ssh-corp", priority=499))
        st = self.state(sid)
        self.assertTrue(gm.firewall_verdict(st, gl.inst(st, "web01"), direction="INGRESS", remote_ip=gm.CORP_CLIENT_IP, port=22)[0])

    def test_owner_or_editor_for_iap_user_and_service_accounts_fails(self):
        sid = self.start("gcp-iap-tunnel-ssh-no-external-ip")
        self.run_steps(sid, FIX["gcp-iap-tunnel-ssh-no-external-ip"][:1])
        self.do(sid, act("add_iam_binding", member=ONCALL, role="roles/editor"))
        self.do(sid, FIX["gcp-iap-tunnel-ssh-no-external-ip"][2])
        self.assertFalse(self.check(sid, "gcp-iap-tunnel-ssh-no-external-ip")[0])
        sid = self.start("gcp-vm-scopes-missing-logging")
        self.do(sid, act("add_iam_binding", member=WSA, role="roles/editor"))
        self.run_steps(sid, FIX["gcp-vm-scopes-missing-logging"][1:])
        ok, msg = self.check(sid, "gcp-vm-scopes-missing-logging")
        self.assertFalse(ok)
        self.assertIn("broader", msg)

    def test_iap_ssh_needs_both_firewall_and_iam(self):
        sid = self.start("gcp-iap-tunnel-ssh-no-external-ip")
        res = self.do(sid, FIX["gcp-iap-tunnel-ssh-no-external-ip"][2], ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("iap.tunnelInstances.accessViaIAP", res["error"])
        self.do(sid, FIX["gcp-iap-tunnel-ssh-no-external-ip"][1])
        res = self.do(sid, FIX["gcp-iap-tunnel-ssh-no-external-ip"][2], ok=False)
        self.assertIn("timed out", res["error"])
        res = self.do(sid, act("ssh_exec", instance_name="web01", command="hostname"), ok=False)
        self.assertIn("no external IP", res["error"])

    def test_disk_attach_rules(self):
        sid = self.start("gcp-attach-persistent-disk")
        self.do(sid, act("attach_disk", instance_name="web01", disk_name="disk-archive-2023"))
        self.do(sid, FIX["gcp-attach-persistent-disk"][0])
        self.do(sid, act("attach_disk", instance_name="web01", disk_name="disk-data-unattached", device_name="data1"))
        self.do(sid, FIX["gcp-attach-persistent-disk"][2])
        ok, msg = self.check(sid, "gcp-attach-persistent-disk")
        self.assertFalse(ok)
        self.assertIn("archive", msg)
        # snapshot after the attach is refused as unprotected
        sid = self.start("gcp-attach-persistent-disk")
        self.do(sid, act("attach_disk", instance_name="web01", disk_name="disk-data-unattached", device_name="data1"))
        self.do(sid, FIX["gcp-attach-persistent-disk"][0])
        self.do(sid, FIX["gcp-attach-persistent-disk"][2])
        ok, msg = self.check(sid, "gcp-attach-persistent-disk")
        self.assertFalse(ok)
        self.assertIn("snapshot", msg)
        # wrong zone
        sid = self.start("gcp-attach-persistent-disk")
        self.do(sid, act("create_instance", name="other-zone", zone="us-east1-b"))
        res = self.do(sid, act("attach_disk", instance_name="other-zone", disk_name="disk-data-unattached"), ok=False)
        self.assertIn("same zone", res["error"])

    def test_resize_disk_rules_and_replacement_is_refused(self):
        slug = "gcp-disk-full-online-resize"
        sid = self.start(slug)
        res = self.do(sid, act("resize_disk", disk_name="app-data", size_gb=40), ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("cannot be shrunk", res["error"])
        # resize without a snapshot first is not accepted
        self.do(sid, act("resize_disk", disk_name="app-data", size_gb=200))
        self.do(sid, FIX[slug][2])
        self.do(sid, FIX[slug][0])
        ok, msg = self.check(sid, slug)
        self.assertFalse(ok)
        self.assertIn("snapshot", msg)
        # a bigger replacement disk is not a repair
        sid = self.start(slug)
        self.do(sid, act("detach_disk", disk_name="app-data"))
        self.do(sid, act("create_disk", name="app-data-2", size_gb=200))
        ok, msg = self.check(sid, slug)
        self.assertFalse(ok)

    def test_filesystem_must_be_grown_in_the_guest(self):
        slug = "gcp-disk-full-online-resize"
        sid = self.start(slug)
        self.run_steps(sid, FIX[slug][:2])
        t = self.tasks(sid, slug)
        self.assertTrue(t["resize"]["done"])
        self.assertFalse(t["filesystem"]["done"])
        self.assertIn("resize2fs", t["filesystem"]["detail"])

    def test_spot_conversion_needs_stopped_vm_and_recreate_fails(self):
        slug = "gcp-spot-vm-preempted"
        sid = self.start(slug)
        self.do(sid, act("start_instance", instance_name="orders-worker"))
        self.settle(sid)
        res = self.do(sid, FIX[slug][0], ok=False)
        self.assertIn("Stop the instance", res["error"])
        # delete + re-create as a fresh standard VM: not the original resource
        sid = self.start(slug)
        self.do(sid, act("delete_instance", instance_name="orders-worker"))
        self.do(sid, act("create_instance", name="orders-worker", machine_type="n2-standard-2", tags=["worker"]))
        self.settle(sid)
        ok, msg = self.check(sid, slug)
        self.assertFalse(ok)
        self.assertIn("re-created", msg)

    def test_spot_vm_cannot_keep_automatic_restart(self):
        sid = self.start("gcp-spot-vm-preempted")
        res = self.do(sid, act("set_scheduling", instance_name="orders-worker", provisioning_model="SPOT", automatic_restart=True), ok=False)
        self.assertFalse(res["ok"])

    def test_service_account_change_needs_stopped_vm(self):
        sid = self.start("gcp-vm-scopes-missing-logging")
        res = self.do(sid, act("set_service_account", instance_name="web01", scopes=["cloud-platform"]), ok=False)
        self.assertIn("Stop the instance", res["error"])

    def test_logs_only_appear_when_iam_and_scopes_both_allow(self):
        slug = "gcp-vm-scopes-missing-logging"
        sid = self.start(slug)
        # IAM only, restart with the old scopes: still no logs
        self.do(sid, FIX[slug][0])
        self.run_steps(sid, [act("stop_instance", instance_name="web01"), SETTLE, act("start_instance", instance_name="web01"), SETTLE])
        self.assertEqual(self.state(sid)["log_entries"], [])
        # scopes only: no logs either
        sid = self.start(slug)
        self.run_steps(sid, FIX[slug][1:])
        self.assertEqual(self.state(sid)["log_entries"], [])
        self.assertFalse(self.check(sid, slug)[0])

    def test_least_privilege_requires_dropping_editor(self):
        slug = "gcp-iam-overbroad-service-account"
        sid = self.start(slug)
        self.run_steps(sid, FIX[slug][:2])
        ok, msg = self.check(sid, slug)
        self.assertFalse(ok)
        self.assertIn("editor", msg)
        # swapping editor for storage.admin is not least privilege
        sid = self.start(slug)
        self.do(sid, act("add_iam_binding", member=APP, role="roles/storage.admin"))
        self.do(sid, FIX[slug][1])
        self.do(sid, FIX[slug][2])
        self.assertFalse(self.check(sid, slug)[0])
        # removing editor without granting what the app needs breaks the app
        sid = self.start(slug)
        self.do(sid, FIX[slug][2])
        ok, msg = self.check(sid, slug)
        self.assertFalse(ok)

    def test_removing_other_principals_bindings_fails(self):
        slug = "gcp-iam-overbroad-service-account"
        sid = self.start(slug)
        self.run_steps(sid, FIX[slug])
        self.do(sid, act("remove_iam_binding", member="user:ops@fixitlab.io", role="roles/editor"))
        ok, msg = self.check(sid, slug)
        self.assertFalse(ok)
        self.assertIn("ops@fixitlab.io", msg)

    def test_bucket_exposure_paths(self):
        b = {"uniform_access": False, "public_access_prevention": "inherited", "acl_public_objects": ["x"],
             "iam": [{"member": "allUsers", "role": "roles/storage.objectViewer"}]}
        self.assertEqual(len(gm.bucket_exposure(b)), 2)
        self.assertEqual(len(gm.bucket_exposure({**b, "uniform_access": True})), 1)
        self.assertEqual(gm.bucket_exposure({**b, "public_access_prevention": "enforced"}), [])
        slug = "gcp-bucket-public-exposure"
        sid = self.start(slug)
        self.run_steps(sid, FIX[slug][:1] + FIX[slug][2:])  # IAM removed + PAP enforced, ACLs still on
        t = self.tasks(sid, slug)
        self.assertFalse(t["ubla"]["done"])
        self.assertFalse(self.check(sid, slug)[0])

    def test_pap_refuses_public_grants(self):
        sid = self.start("gcp-bucket-public-exposure")
        self.do(sid, FIX["gcp-bucket-public-exposure"][2])
        res = self.do(sid, act("add_bucket_iam", bucket=gl.EXPORTS, member="allUsers", role="roles/storage.objectViewer"), ok=False)
        self.assertFalse(res["ok"])

    def test_deleting_the_exposed_bucket_is_not_a_repair(self):
        slug = "gcp-bucket-public-exposure"
        sid = self.start(slug)
        self.do(sid, act("delete_bucket", name=gl.EXPORTS))
        self.do(sid, act("create_bucket", name=gl.EXPORTS))
        self.run_steps(sid, FIX[slug][1:])
        ok, msg = self.check(sid, slug)
        self.assertFalse(ok)

    def test_egress_needs_route_and_nat_and_no_public_ip(self):
        slug = "gcp-private-vm-nat-egress"
        sid = self.start(slug)
        res = self.do(sid, ctest(source_instance="batch01", destination_ip=gm.PYPI_IP, destination_port=443))
        self.assertEqual(res["verdict"], "UNREACHABLE")
        self.assertTrue(any("vpn-tunnel-1" in line for line in res["trace"]))
        self.run_steps(sid, FIX[slug][:1])
        res = self.do(sid, ctest(source_instance="batch01", destination_ip=gm.PYPI_IP, destination_port=443))
        self.assertIn("no Cloud NAT", res["trace"][-1])
        # NAT on a router in another region does not cover the subnet
        self.do(sid, act("create_router", name="r-eu", region="europe-west1", network="vpc-prod"))
        self.do(sid, act("create_nat", router="r-eu", name="nat-eu"))
        self.assertFalse(self.check(sid, slug)[0])
        # a higher-priority route to the internet gateway also overrides the tunnel route
        sid = self.start(slug)
        self.do(sid, act("create_route", name="fix-igw", dest="0.0.0.0/0", next_hop="default-internet-gateway", priority=50, tags=["batch"]))
        self.run_steps(sid, FIX[slug][2:3] and [act("create_router", name="r1", region="us-central1", network="vpc-prod"), act("create_nat", router="r1", name="n1"), FIX[slug][3]])
        ok, msg = self.check(sid, slug)
        self.assertTrue(ok, msg)

    def test_deleting_the_onprem_route_fails(self):
        slug = "gcp-private-vm-nat-egress"
        sid = self.start(slug)
        self.run_steps(sid, FIX[slug])
        self.do(sid, act("delete_route", name="route-to-onprem"))
        ok, msg = self.check(sid, slug)
        self.assertFalse(ok)
        self.assertIn("on-premises", msg)

    def test_default_route_is_system_and_cannot_be_deleted(self):
        sid = self.start("gcp-private-vm-nat-egress")
        res = self.do(sid, act("delete_route", name="default-route-internet"), ok=False)
        self.assertFalse(res["ok"])

    def test_lb_world_open_shortcut_fails_and_probe_ranges_are_both_needed(self):
        slug = "gcp-lb-health-check-firewall"
        sid = self.start(slug)
        self.do(sid, act("update_health_check", name="hc-web-http", port=80))
        self.do(sid, act("create_firewall_rule", name="allow-all-80", protocols="tcp:80", action="ALLOW", source_ranges=["0.0.0.0/0"], target_tags=["web"]))
        ok, msg = self.check(sid, slug)
        self.assertFalse(ok)
        self.assertIn("whole internet", msg)
        sid = self.start(slug)
        self.do(sid, act("update_health_check", name="hc-web-http", port=80))
        self.do(sid, act("create_firewall_rule", name="half", protocols="tcp:80", action="ALLOW", source_ranges=["35.191.0.0/16"], target_tags=["web"]))
        self.assertFalse(self.check(sid, slug)[0])
        st = ge.get_state(sid)["state"]
        self.assertEqual(st["http_load_balancers"][0]["status"], "NO HEALTHY BACKENDS")

    def test_lb_becomes_active_after_fix(self):
        slug = "gcp-lb-health-check-firewall"
        sid = self.start(slug)
        self.run_steps(sid, FIX[slug])
        lb = ge.get_state(sid)["state"]["http_load_balancers"][0]
        self.assertEqual(lb["status"], "ACTIVE")
        self.assertTrue(all(h["healthy"] for h in lb["backend_health"]))

    def test_alert_policy_window(self):
        slug = "gcp-alert-policy-never-fires"
        base = FIX[slug][0]
        for threshold, duration, expect in ((99, 30, False), (85, 30, False), (50, 3, False), (50, 8, True), (85, 3, True), (72, 5, True), (85, 8, True), (93, 8, False)):
            with self.subTest(threshold=threshold, duration=duration):
                sid = self.start(slug)
                self.do(sid, base)
                self.do(sid, act("update_alert_policy", name="web01-high-cpu", channels=["oncall-email"], threshold=threshold, duration_min=duration))
                self.assertEqual(self.check(sid, slug)[0], expect)

    def test_disabled_policy_is_not_a_fix(self):
        slug = "gcp-alert-policy-never-fires"
        sid = self.start(slug)
        self.run_steps(sid, FIX[slug])
        self.do(sid, act("update_alert_policy", name="web01-high-cpu", enabled=False))
        self.assertFalse(self.check(sid, slug)[0])

    def test_resize_over_budget_and_recreate_fail(self):
        slug = "gcp-instance-undersized-resize"
        sid = self.start(slug)
        steps = list(FIX[slug])
        steps[2] = act("set_machine_type", instance_name="web01", machine_type="e2-medium")
        self.run_steps(sid, steps[:5])
        ok, msg = self.check(sid, slug)
        self.assertFalse(ok)
        self.assertIn("8 GiB", msg)

    def test_guest_free_reflects_machine_type(self):
        sid = self.start("gcp-instance-undersized-resize")
        res = self.do(sid, act("ssh_exec", instance_name="web01", command="free -m"))
        total = int(res["stdout"].splitlines()[1].split()[1])
        self.assertLess(total, 2000)

    def test_firewall_protocol_parsing(self):
        self.assertTrue(gm.protocol_matches("tcp:80,443", "tcp", 443))
        self.assertTrue(gm.protocol_matches("tcp:8000-8100", "tcp", 8050))
        self.assertFalse(gm.protocol_matches("tcp:22", "tcp", 2222))
        self.assertTrue(gm.protocol_matches("tcp", "tcp", 9))
        self.assertFalse(gm.protocol_matches("udp:53", "tcp", 53))
        self.assertTrue(gm.protocol_matches("all", "tcp", 1))


class FrontendCallerTests(SimpleTestCase):
    """Every engine action a documented fix uses must have a caller in the console UI."""

    METHODS = {
        "create_snapshot": "createSnapshot", "attach_disk": "attachDisk", "ssh_exec": "sshExec",
        "connectivity_test": "connectivityTest", "create_firewall_rule": "createFirewallRule",
        "stop_instance": "stopInstance", "start_instance": "startInstance", "set_machine_type": "setMachineType",
        "update_firewall_rule": "updateFirewallRule", "add_iam_binding": "addIamBinding",
        "remove_iam_binding": "removeIamBinding", "resize_disk": "resizeDisk", "set_scheduling": "setScheduling",
        "add_bucket_iam": "addBucketIam", "remove_bucket_iam": "removeBucketIam", "set_service_account": "setServiceAccount",
        "set_bucket_uniform_access": "setBucketUniformAccess", "set_bucket_public_access_prevention": "setBucketPublicAccessPrevention",
        "delete_route": "deleteRoute", "create_router": "createRouter", "create_nat": "createNat",
        "update_health_check": "updateHealthCheck", "create_notification_channel": "createNotificationChannel",
        "update_alert_policy": "updateAlertPolicy",
    }

    def test_every_fix_action_has_an_api_method_and_a_component_caller(self):
        api = (FRONTEND / "api" / "gcp.js").read_text()
        ui = "".join(p.read_text() for p in (FRONTEND / "components" / "gcp").glob("*.jsx"))
        used = {a for steps in FIX.values() for a, _ in steps if a != "settle"}
        self.assertEqual(used - set(self.METHODS), set(), "add the new action to METHODS")
        for action in sorted(used):
            method = self.METHODS[action]
            self.assertIn(f"'{action}'", api, f"{action} missing from api/gcp.js")
            self.assertRegex(ui, rf"gcpApi\.{method}\b", f"{action}: no component calls gcpApi.{method}")

    def test_graded_console_renders_the_task_checklist(self):
        ui = (FRONTEND / "components" / "gcp" / "GcpConsole.jsx").read_text()
        self.assertIn("SimLabTasksPanel", ui)
        self.assertIn('testPrefix="gcp"', ui)
        self.assertTrue(re.search(r"st\.lab", ui))
