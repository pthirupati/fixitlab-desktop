"""Second wave of graded GCP labs (firewall/route/peering/IAM/disk/guest labs and the managed-service labs).

Each lab: untouched fails with a reason and its last task is not done; the documented fix passes; every strict prefix of the
fix fails; no other lab's fix passes it; one-click shortcuts are refused. Targeted tests cover the cheats and collateral damage
each lab must catch, `gcloud` parity (CLI commands change the same state as the console actions), and the frontend callers."""

import pathlib
import re

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import gcp_engine as ge
from apps.vmware_sim import gcp_labs as gl
from apps.vmware_sim import gcp_labs_net as gn
from apps.vmware_sim import gcp_labs_svc as gs
from apps.vmware_sim import gcp_model as gm
from apps.vmware_sim import gcp_model2 as m2
from tests.test_gcp_labs import GcpLabBase, act, ctest

FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"
CORP, OFFICE = gm.CORP_RANGE, gm.CORP_CLIENT_IP
APP = gs.APP
SETTLE = ("settle", {})
PYPI = gm.PYPI_IP
SQL = "sql-prod"
TEST_ERROR = act("log_write_test", severity="ERROR")

FIX2 = {
    # ── network / IAM / disk / guest ──
    "gcp-fw-wrong-target-tag": [
        ctest(source_ip=gm.INTERNET_CLIENT_IP, destination_ip="34.72.1.10", destination_port=443),
        act("update_firewall_rule", name="allow-web-public", target_tags=["web"]),
        ctest(source_ip=gm.INTERNET_CLIENT_IP, destination_ip="34.72.1.10", destination_port=443)],
    "gcp-fw-egress-deny-blocks-updates": [
        ctest(source_instance="batch01", destination_ip=PYPI, destination_port=443),
        act("create_firewall_rule", name="allow-egress-registry", direction="EGRESS", protocols="tcp:443", action="ALLOW", priority=800,
            destination_ranges=["151.101.0.0/16"], target_tags=["batch"]),
        ctest(source_instance="batch01", destination_ip=PYPI, destination_port=443)],
    "gcp-route-longest-prefix-blackhole": [
        ctest(source_instance="web01", destination_ip=PYPI, destination_port=443),
        act("delete_route", name="route-registry-via-nva"),
        ctest(source_instance="web01", destination_ip=PYPI, destination_port=443)],
    "gcp-iam-offboard-contractor": [
        act("remove_iam_binding", member=gn.CONTRACTOR, role="roles/editor"),
        act("remove_iam_binding", member=gn.CONTRACTOR, role="roles/cloudsql.client"),
        act("remove_bucket_iam", bucket="fixitlab-prod-assets", member=gn.CONTRACTOR, role="roles/storage.objectViewer"),
        act("remove_bucket_iam", bucket=gl.EXPORTS, member=gn.CONTRACTOR, role="roles/storage.objectAdmin")],
    "gcp-snapshot-restore-corrupt-disk": [
        act("create_disk_from_snapshot", name="app-data-restored", snapshot="app-data-nightly-1024"),
        act("detach_disk", disk_name="app-data"),
        act("attach_disk", instance_name="web01", disk_name="app-data-restored", device_name="data1", mode="rw"),
        act("ssh_exec", instance_name="web01", command="lsblk")],
    "gcp-pga-private-vm-storage": [
        act("ssh_exec", instance_name="report01", via_iap=True, command="gsutil ls gs://fixitlab-prod-assets"),
        act("update_subnet", network="vpc-prod", subnet="subnet-private", private_google_access=True),
        act("ssh_exec", instance_name="report01", via_iap=True, command="gsutil ls gs://fixitlab-prod-assets")],
    "gcp-vm-sa-storage-access": [
        act("ssh_exec", instance_name="etl01", command=f"gsutil ls gs://{gl.EXPORTS}"),
        act("add_bucket_iam", bucket=gl.EXPORTS, member=gn.ETL, role="roles/storage.objectViewer"),
        act("stop_instance", instance_name="etl01"), SETTLE,
        act("set_service_account", instance_name="etl01", scopes=["devstorage.read_only"]),
        act("start_instance", instance_name="etl01"), SETTLE,
        act("ssh_exec", instance_name="etl01", command=f"gsutil ls gs://{gl.EXPORTS}")],
    "gcp-vpc-peering-one-sided": [
        ctest(source_instance="web01", destination_ip="10.200.0.4", destination_port=5432),
        act("create_peering", name="peer-data-to-prod", network="vpc-data", peer="vpc-prod"),
        act("create_firewall_rule", name="allow-pg-from-prod", network="vpc-data", protocols="tcp:5432", action="ALLOW",
            source_ranges=["10.128.0.0/20"], target_tags=["db"]),
        ctest(source_instance="web01", destination_ip="10.200.0.4", destination_port=5432)],
    # ── managed services ──
    "gcp-sql-authorized-network-denied": [
        act("sql_probe", name=SQL, source_ip=OFFICE),
        act("sql_set_networks", name=SQL, networks="203.0.113.0/24,34.72.1.10/32"),
        act("sql_probe", name=SQL, source_ip=OFFICE),
        act("sql_probe", name=SQL, source_vm="web01")],
    "gcp-sql-backups-pitr-missing": [
        act("sql_update", name=SQL, backup_enabled=True),
        act("sql_update", name=SQL, pitr=True, retained_backups=14),
        act("sql_update", name=SQL, availability="REGIONAL"),
        act("sql_backup", name=SQL)],
    "gcp-sql-storage-full-autoresize": [
        act("sql_update", name=SQL, storage_gb=200),
        act("sql_update", name=SQL, auto_resize=True),
        act("sql_probe", name=SQL, source_ip=OFFICE)],
    "gcp-secret-accessor-missing": [
        act("secret_access", secret="db-password", as_member=APP),
        act("secret_iam", secret="db-password", member=APP, role="roles/secretmanager.secretAccessor"),
        act("secret_access", secret="db-password", as_member=APP)],
    "gcp-secret-rotate-leaked-version": [
        act("add_secret_version", name="partner-api-key"),
        act("secret_version", secret="partner-api-key", version="1", op="disable"),
        act("secret_access", secret="partner-api-key", as_member=APP)],
    "gcp-run-public-invoker-missing": [
        act("run_probe", name="storefront"),
        act("run_iam", name="storefront", member="allUsers", role="roles/run.invoker"),
        act("run_probe", name="storefront")],
    "gcp-run-bad-revision-rollback": [
        act("run_probe", name="storefront"),
        act("run_update", name="storefront", image="gcr.io/fixitlab/shop:1.4.2"),
        act("run_probe", name="storefront")],
    "gcp-run-container-port-mismatch": [
        act("run_update", name="reports-ui", container_port=3000),
        act("run_update", name="reports-ui", memory_mb=1024),
        act("run_probe", name="reports-ui")],
    "gcp-function-private-sql-connector": [
        act("function_probe", name="sync-orders"),
        act("function_update", name="sync-orders", env="DB_HOST=10.128.0.50,DB_USER=app"),
        act("create_vpc_connector", name="conn-1", network="vpc-prod", ip_range="10.8.0.0/28"),
        act("function_update", name="sync-orders", vpc_connector="conn-1"),
        act("function_probe", name="sync-orders")],
    "gcp-pubsub-poison-dead-letter": [
        act("pubsub_update_sub", topic="orders", subscription="orders-worker", ack_deadline_s=60),
        act("create_pubsub_topic", name="orders-dlq"),
        act("pubsub_update_sub", topic="orders", subscription="orders-worker", dead_letter_topic="orders-dlq", max_attempts=5),
        act("pubsub_iam", topic="orders-dlq", scope="topic", member=m2.PUBSUB_AGENT, role="roles/pubsub.publisher"),
        act("pubsub_iam", topic="orders", subscription="orders-worker", scope="subscription", member=m2.PUBSUB_AGENT, role="roles/pubsub.subscriber"),
        act("pubsub_probe", topic="orders", subscription="orders-worker")],
    "gcp-gke-pods-pending-capacity": [
        act("gke_kubectl", cluster="gke-prod", command="get pods"),
        act("gke_update_pool", cluster="gke-prod", pool="default-pool", autoscale=True, min=2, max=6),
        act("gke_kubectl", cluster="gke-prod", command="get pods")],
    "gcp-gke-master-authorized-networks": [
        act("gke_kubectl", cluster="gke-prod", command="cluster-info"),
        act("gke_master_networks", cluster="gke-prod", enabled=True, cidrs="198.51.100.0/24,203.0.113.0/24"),
        act("gke_kubectl", cluster="gke-prod", command="cluster-info")],
    "gcp-gke-node-version-skew": [
        act("gke_update_pool", cluster="gke-prod", pool="default-pool", version="1.29.4-gke.1043002"),
        act("gke_update_pool", cluster="gke-prod", pool="batch-pool", version="1.29.4-gke.1043002"),
        act("gke_kubectl", cluster="gke-prod", command="get nodes")],
    "gcp-armor-blocks-office": [
        act("armor_probe", policy="edge-waf", ip=OFFICE),
        act("armor_add_rule", policy="edge-waf", priority=150, action="allow", src_ranges="203.0.113.0/24"),
        act("armor_probe", policy="edge-waf", ip=OFFICE)],
    "gcp-logging-sink-writer-identity": [
        TEST_ERROR,
        act("add_bucket_iam", bucket=gs.ARCHIVE, member=gs.WRITER, role="roles/storage.objectCreator"),
        TEST_ERROR],
    "gcp-logging-exclusion-drops-errors": [
        TEST_ERROR,
        act("log_exclusion_update", name="drop-noisy-services", filter="severity<=INFO"),
        TEST_ERROR],
}
SLUGS2 = list(FIX2)


class Wave2Base(GcpLabBase):
    def do(self, sid, step, ok=True):
        # verification probes that are expected to fail before the fix (kubectl, ssh) report ok=False: that is the evidence
        return super().do(sid, step, ok and step[0] not in ("gke_kubectl", "ssh_exec"))

    def fail_msg(self, sid, slug):
        """The grader must fail; returns the grader message plus every task detail and constraint reason, so a test can assert
        on the specific collateral-damage reason even when an earlier task (such as a reproduce step) was skipped."""
        ok, msg = self.check(sid, slug)
        self.assertFalse(ok, f"{slug}: {msg}")
        st = self.state(sid)
        parts = [msg] + [t["detail"] for t in ge.lab_task_results(sid, slug)]
        for pred in gl.LABS.labs[slug]["constraints"]:
            parts.append(gl.LABS._run(pred, st)[1])
        return " | ".join(p for p in parts if p)


class RegistryTests(SimpleTestCase):
    def test_wave2_labs_registered(self):
        gl.LABS._load()
        self.assertEqual(len(SLUGS2), 24)
        for slug in SLUGS2:
            lab = gl.LABS.labs[slug]
            self.assertTrue(slug.startswith("gcp-"))
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["constraints"] and lab["limitations"], slug)
        self.assertGreaterEqual(len(gl.LABS.labs), 37)


class Wave2FlowTests(Wave2Base):
    def test_untouched_fails_with_reason_and_last_task_not_done(self):
        for slug in SLUGS2:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                ok, msg = self.check(sid, slug)
                self.assertFalse(ok, f"{slug} passes with no work")
                self.assertTrue(msg)
                tasks = ge.lab_task_results(sid, slug)
                self.assertFalse(tasks[-1]["done"], f"{slug}: last task true at start")
                self.assertFalse(all(t["done"] for t in tasks))

    def test_documented_fix_passes(self):
        for slug, steps in FIX2.items():
            with self.subTest(slug=slug):
                sid = self.start(slug)
                self.run_steps(sid, steps)
                ok, msg = self.check(sid, slug)
                self.assertTrue(ok, f"{slug}: {msg}")
                self.assertTrue(all(t["done"] for t in ge.lab_task_results(sid, slug)))

    def test_every_strict_prefix_of_the_fix_fails(self):
        for slug, steps in FIX2.items():
            for k in range(len(steps)):
                if steps[k] is SETTLE:
                    continue
                with self.subTest(slug=slug, steps_done=k):
                    sid = self.start(slug)
                    self.run_steps(sid, steps[:k])
                    self.fail_msg(sid, slug)

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in SLUGS2:
            for other, steps in FIX2.items():
                if other == slug:
                    continue
                with self.subTest(slug=slug, other_fix=other):
                    sid = self.start(slug)
                    self.run_steps(sid, steps, ok=False)
                    self.assertFalse(self.check(sid, slug)[0])

    def test_no_slug_substring_preset_and_lab_block(self):
        for slug in SLUGS2:
            sid = self.start(slug)
            st = self.state(sid)
            self.assertTrue(st["graded"])
            self.assertEqual(st["broken"], {})
            self.assertEqual(st["lab_slug"], slug)
            lab = ge.get_state(sid)["state"]["lab"]
            self.assertEqual(lab["done"] < lab["total"], True)

    def test_one_click_tools_refused(self):
        sid = self.start("gcp-run-public-invoker-missing")
        for action in ("clear_failure", "inject_failure"):
            self.assertFalse(ge.apply_action(sid, action, {})["ok"])


class CheatAndCollateralTests(Wave2Base):
    def test_sql_world_open_is_rejected(self):
        slug = "gcp-sql-authorized-network-denied"
        sid = self.start(slug)
        self.do(sid, act("sql_set_networks", name=SQL, networks="0.0.0.0/0"))
        self.do(sid, act("sql_probe", name=SQL, source_ip=OFFICE))
        self.do(sid, act("sql_probe", name=SQL, source_vm="web01"))
        self.assertIn("0.0.0.0/0", self.fail_msg(sid, slug))

    def test_sql_storage_only_grows_and_data_is_not_deleted_to_fix(self):
        sid = self.start("gcp-sql-storage-full-autoresize")
        self.assertFalse(self.do(sid, act("sql_update", name=SQL, storage_gb=50), ok=False)["ok"])
        sql = self.state(sid)["cloud_sql_instances"][0]
        self.assertEqual(sql["storage_gb"], 100)
        self.assertIn("FULL", m2.sql_storage_state(sql))

    def test_sql_probe_reports_read_only_when_full(self):
        sid = self.start("gcp-sql-storage-full-autoresize")
        res = self.do(sid, act("sql_probe", name=SQL, source_ip=OFFICE))
        self.assertTrue(res["ok"] and not res["writable"])

    def test_pitr_needs_backups(self):
        sid = self.start("gcp-sql-backups-pitr-missing")
        res = self.do(sid, act("sql_update", name=SQL, pitr=True), ok=False)
        self.assertIn("automated backups", res["error"])

    def test_secret_project_level_grant_is_rejected(self):
        slug = "gcp-secret-accessor-missing"
        sid = self.start(slug)
        self.do(sid, act("add_iam_binding", member=APP, role="roles/secretmanager.secretAccessor"))
        self.do(sid, act("secret_access", secret="db-password", as_member=APP))
        self.assertIn("whole project", self.fail_msg(sid, slug))

    def test_secret_disabling_before_adding_breaks_latest(self):
        slug = "gcp-secret-rotate-leaked-version"
        sid = self.start(slug)
        self.do(sid, act("secret_version", secret="partner-api-key", version="1", op="disable"))
        res = self.do(sid, act("secret_access", secret="partner-api-key", as_member=APP))
        self.assertFalse(res["granted"])
        self.assertIn("DISABLED", res["why"])

    def test_secret_destroy_is_rejected_by_constraint(self):
        slug = "gcp-secret-rotate-leaked-version"
        sid = self.start(slug)
        self.run_steps(sid, FIX2[slug][:1])
        self.do(sid, act("secret_version", secret="partner-api-key", version="1", op="destroy"))
        self.do(sid, act("secret_access", secret="partner-api-key", as_member=APP))
        self.assertIn("destroyed", self.fail_msg(sid, slug))

    def test_run_making_ledger_public_fails(self):
        slug = "gcp-run-public-invoker-missing"
        sid = self.start(slug)
        self.run_steps(sid, FIX2[slug])
        self.do(sid, act("run_iam", name="ledger-api", member="allUsers", role="roles/run.invoker"))
        self.fail_msg(sid, slug)

    def test_run_rollback_by_traffic_pin_and_bad_revision_kept(self):
        slug = "gcp-run-bad-revision-rollback"
        sid = self.start(slug)
        self.do(sid, act("run_probe", name="storefront"))
        svc = self.state(sid)["cloud_run_services"][0]
        stable = next(r["name"] for r in svc["revisions"] if r["image"].endswith("1.4.2"))
        res = self.do(sid, act("run_set_traffic", name="storefront", traffic=f"{stable}=60"), ok=False)
        self.assertIn("100", res["error"])
        self.do(sid, act("run_set_traffic", name="storefront", traffic=f"{stable}=100"))
        self.do(sid, act("run_probe", name="storefront"))
        ok, msg = self.check(sid, slug)
        self.assertTrue(ok, msg)

    def test_run_split_reports_failing_share(self):
        sid = self.start("gcp-run-bad-revision-rollback")
        svc = self.state(sid)["cloud_run_services"][0]
        names = [r["name"] for r in svc["revisions"]]
        self.do(sid, act("run_set_traffic", name="storefront", traffic=f"{names[0]}=70,{names[1]}=30"))
        res = self.do(sid, act("run_probe", name="storefront"))
        self.assertEqual(res["status"], 500)
        self.assertIn("30%", res["why"])

    def test_run_port_fix_alone_then_oom(self):
        sid = self.start("gcp-run-container-port-mismatch")
        res = self.do(sid, act("run_probe", name="reports-ui"))
        self.assertEqual(res["status"], 503)
        self.do(sid, act("run_update", name="reports-ui", container_port=3000))
        res = self.do(sid, act("run_probe", name="reports-ui"))
        self.assertEqual(res["status"], 500)
        self.assertIn("memory", res["why"])

    def test_run_memory_over_budget_fails(self):
        slug = "gcp-run-container-port-mismatch"
        sid = self.start(slug)
        self.do(sid, act("run_update", name="reports-ui", container_port=3000, memory_mb=4096))
        self.do(sid, act("run_probe", name="reports-ui"))
        self.assertIn("2 GiB", self.fail_msg(sid, slug))

    def test_pinned_traffic_ignores_new_revision(self):
        sid = self.start("gcp-run-bad-revision-rollback")
        svc = self.state(sid)["cloud_run_services"][0]
        stable = next(r["name"] for r in svc["revisions"] if r["image"].endswith("1.4.2"))
        self.do(sid, act("run_set_traffic", name="storefront", traffic=f"{stable}=100"))
        self.do(sid, act("run_update", name="storefront", image="gcr.io/fixitlab/shop:1.5.0"))
        res = self.do(sid, act("run_probe", name="storefront"))
        self.assertEqual(res["status"], 200, "a new revision must not take traffic while traffic is pinned")

    def test_function_fix_order_and_public_cheat(self):
        slug = "gcp-function-private-sql-connector"
        sid = self.start(slug)
        res = self.do(sid, act("function_probe", name="sync-orders"))
        self.assertIn("DB_HOST", res["why"])
        self.do(sid, act("function_update", name="sync-orders", env="DB_HOST=10.128.0.50,DB_USER=app"))
        res = self.do(sid, act("function_probe", name="sync-orders"))
        self.assertIn("VPC Access", res["why"])
        res = self.do(sid, act("function_update", name="sync-orders", vpc_connector="nope"), ok=False)
        self.assertIn("not found", res["error"])
        self.run_steps(sid, FIX2[slug][2:])
        self.do(sid, act("function_iam", name="sync-orders", member="allUsers", role="roles/cloudfunctions.invoker"))
        self.assertIn("public", self.fail_msg(sid, slug))

    def test_connector_needs_a_slash_28(self):
        sid = self.start("gcp-function-private-sql-connector")
        res = self.do(sid, act("create_vpc_connector", name="c", network="vpc-prod", ip_range="10.8.0.0/24"), ok=False)
        self.assertIn("/28", res["error"])

    def test_pubsub_each_piece_is_required(self):
        slug = "gcp-pubsub-poison-dead-letter"
        steps = FIX2[slug]
        for skip in (0, 2, 3, 4):
            sid = self.start(slug)
            self.run_steps(sid, [x for i, x in enumerate(steps) if i != skip], ok=False)
            self.fail_msg(sid, slug)

    def test_pubsub_deadline_and_attempt_limits(self):
        sid = self.start("gcp-pubsub-poison-dead-letter")
        self.assertFalse(self.do(sid, act("pubsub_update_sub", topic="orders", subscription="orders-worker", ack_deadline_s=5), ok=False)["ok"])
        self.assertFalse(self.do(sid, act("pubsub_update_sub", topic="orders", subscription="orders-worker", dead_letter_topic="orders"), ok=False)["ok"])
        self.assertFalse(self.do(sid, act("pubsub_update_sub", topic="orders", subscription="orders-worker", dead_letter_topic="missing"), ok=False)["ok"])

    def test_gke_capacity_needs_enough_nodes_and_budget(self):
        slug = "gcp-gke-pods-pending-capacity"
        sid = self.start(slug)
        self.do(sid, act("gke_update_pool", cluster="gke-prod", pool="default-pool", autoscale=True, min=2, max=4))
        self.do(sid, act("gke_kubectl", cluster="gke-prod", command="get pods"))
        self.assertIn("Pending", self.fail_msg(sid, slug))
        sid = self.start(slug)
        self.do(sid, act("gke_update_pool", cluster="gke-prod", pool="default-pool", autoscale=True, min=2, max=12))
        self.do(sid, act("gke_kubectl", cluster="gke-prod", command="get pods"))
        self.assertIn("16 vCPU", self.fail_msg(sid, slug))
        sid = self.start(slug)
        self.do(sid, act("gke_kubectl", cluster="gke-prod", command="get pods"))
        self.do(sid, act("gke_update_pool", cluster="gke-prod", pool="default-pool", node_count=6))
        self.do(sid, act("gke_kubectl", cluster="gke-prod", command="get pods"))
        ok, msg = self.check(sid, slug)
        self.assertTrue(ok, msg)

    def test_gke_master_networks_cheats(self):
        slug = "gcp-gke-master-authorized-networks"
        for cidrs, enabled, expect in (("203.0.113.0/24", True, "198.51.100.0/24"), ("0.0.0.0/0,198.51.100.0/24", True, "office"),
                                       ("198.51.100.0/24,203.0.113.0/24", False, "switched off")):
            sid = self.start(slug)
            self.do(sid, act("gke_master_networks", cluster="gke-prod", enabled=enabled, cidrs=cidrs), ok=bool(cidrs))
            self.do(sid, act("gke_kubectl", cluster="gke-prod", command="cluster-info"), ok=False)
            self.assertTrue(self.fail_msg(sid, slug))
        sid = self.start(slug)
        res = self.do(sid, act("gke_master_networks", cluster="gke-prod", enabled=True, cidrs=""), ok=False)
        self.assertIn("lock", res["error"])

    def test_gke_version_rules(self):
        sid = self.start("gcp-gke-node-version-skew")
        self.assertFalse(self.do(sid, act("gke_update_pool", cluster="gke-prod", pool="default-pool", version="1.30.1-gke.1"), ok=False)["ok"])
        self.assertFalse(self.do(sid, act("gke_update_pool", cluster="gke-prod", pool="default-pool", version="1.26.1-gke.1"), ok=False)["ok"])

    def test_armor_priority_matters(self):
        slug = "gcp-armor-blocks-office"
        sid = self.start(slug)
        self.do(sid, act("armor_add_rule", policy="edge-waf", priority=50, action="allow", src_ranges="203.0.113.0/24"))
        self.do(sid, act("armor_probe", policy="edge-waf", ip=OFFICE))
        self.assertIn("SQL injection", self.fail_msg(sid, slug))
        sid = self.start(slug)
        self.do(sid, act("armor_delete_rule", policy="edge-waf", priority=200))
        self.do(sid, act("armor_probe", policy="edge-waf", ip=OFFICE))
        self.assertIn("security", self.fail_msg(sid, slug))
        sid = self.start(slug)
        self.do(sid, act("armor_add_rule", policy="edge-waf", priority=250, action="allow", src_ranges="203.0.113.0/24"))
        self.do(sid, act("armor_probe", policy="edge-waf", ip=OFFICE))
        self.assertIn("denied", self.fail_msg(sid, slug))
        self.assertFalse(self.do(sid, act("armor_add_rule", policy="edge-waf", priority=250, action="allow", src_ranges="1.2.3.0/24"), ok=False)["ok"])

    def test_armor_default_rule_is_protected(self):
        sid = self.start("gcp-armor-blocks-office")
        self.assertFalse(self.do(sid, act("armor_delete_rule", policy="edge-waf", priority=2147483647), ok=False)["ok"])

    def test_sink_writer_project_role_is_rejected(self):
        slug = "gcp-logging-sink-writer-identity"
        sid = self.start(slug)
        self.do(sid, act("add_iam_binding", member=gs.WRITER, role="roles/storage.admin"))
        self.do(sid, TEST_ERROR)
        self.assertIn("project-level", self.fail_msg(sid, slug))

    def test_exclusion_delete_is_rejected(self):
        slug = "gcp-logging-exclusion-drops-errors"
        sid = self.start(slug)
        self.do(sid, act("log_exclusion_update", name="drop-noisy-services", delete=True))
        self.do(sid, TEST_ERROR)
        self.assertIn("INFO", self.fail_msg(sid, slug))

    def test_exclusion_filter_semantics(self):
        self.assertTrue(m2.filter_matches("severity>=WARNING", "ERROR"))
        self.assertFalse(m2.filter_matches("severity>=WARNING", "INFO"))
        self.assertTrue(m2.filter_matches("severity<=INFO", "DEBUG"))
        self.assertFalse(m2.filter_matches("severity<=INFO", "ERROR"))
        self.assertTrue(m2.filter_matches("severity>=ERROR AND severity<CRITICAL", "ERROR"))
        self.assertFalse(m2.filter_matches("severity>=ERROR AND severity<CRITICAL", "ALERT"))

    def test_egress_fix_must_not_open_the_world_or_remove_baseline(self):
        slug = "gcp-fw-egress-deny-blocks-updates"
        sid = self.start(slug)
        self.do(sid, act("delete_firewall_rule", name="deny-all-egress-batch"))
        self.do(sid, ctest(source_instance="batch01", destination_ip=PYPI, destination_port=443))
        self.assertTrue(self.fail_msg(sid, slug))
        sid = self.start(slug)
        self.run_steps(sid, FIX2[slug][:1])
        self.do(sid, act("create_firewall_rule", name="allow-all-egress", direction="EGRESS", protocols="all", action="ALLOW", priority=800,
                         destination_ranges=["0.0.0.0/0"], target_tags=["batch"]))
        self.do(sid, FIX2[slug][2])
        self.assertTrue(self.fail_msg(sid, slug))

    def test_route_priority_never_beats_a_more_specific_prefix(self):
        slug = "gcp-route-longest-prefix-blackhole"
        sid = self.start(slug)
        self.do(sid, act("create_route", name="fix-attempt", dest="0.0.0.0/0", next_hop="default-internet-gateway", priority=1))
        self.do(sid, ctest(source_instance="web01", destination_ip=PYPI, destination_port=443))
        self.assertIn("more specific", self.fail_msg(sid, slug))
        sid = self.start(slug)
        self.do(sid, FIX2[slug][0])
        self.do(sid, act("create_route", name="specific-fix", dest="151.101.0.0/16", next_hop="default-internet-gateway", priority=10))
        self.do(sid, ctest(source_instance="web01", destination_ip=PYPI, destination_port=443))
        ok, msg = self.check(sid, slug)
        self.assertTrue(ok, msg)

    def test_wrong_tag_fix_by_tagging_the_vm_also_works_but_widening_does_not(self):
        slug = "gcp-fw-wrong-target-tag"
        sid = self.start(slug)
        self.do(sid, FIX2[slug][0])
        self.do(sid, act("set_network_tags", instance_name="web01", tags=["web", "webserver"]))
        self.do(sid, FIX2[slug][2])
        ok, msg = self.check(sid, slug)
        self.assertTrue(ok, msg)
        sid = self.start(slug)
        self.do(sid, FIX2[slug][0])
        self.do(sid, act("update_firewall_rule", name="allow-web-public", target_tags=[]))
        self.do(sid, FIX2[slug][2])
        self.assertIn("every instance", self.fail_msg(sid, slug))

    def test_offboard_misses_bucket_bindings(self):
        slug = "gcp-iam-offboard-contractor"
        sid = self.start(slug)
        self.run_steps(sid, FIX2[slug][:2])
        self.assertIn("bucket-level", self.fail_msg(sid, slug))
        sid = self.start(slug)
        self.run_steps(sid, FIX2[slug])
        self.do(sid, act("remove_bucket_iam", bucket="fixitlab-prod-assets", member=gn.ANALYTICS, role="roles/storage.objectViewer"))
        self.assertTrue(self.fail_msg(sid, slug))

    def test_restore_from_the_newest_snapshot_is_wrong(self):
        slug = "gcp-snapshot-restore-corrupt-disk"
        sid = self.start(slug)
        self.do(sid, act("create_disk_from_snapshot", name="r", snapshot="app-data-nightly-1025"))
        self.assertIn("corruption", self.fail_msg(sid, slug))
        sid = self.start(slug)
        self.do(sid, act("create_disk_from_snapshot", name="r", snapshot="app-data-nightly-1023"))
        self.assertIn("most recent", self.fail_msg(sid, slug))

    def test_corrupt_disk_must_be_kept(self):
        slug = "gcp-snapshot-restore-corrupt-disk"
        sid = self.start(slug)
        self.run_steps(sid, FIX2[slug])
        st = self.state(sid)
        st["disks"] = [d for d in st["disks"] if d["name"] != "app-data"]
        entry = ge._load(sid)
        entry["state"] = st
        ge._save(sid, entry)
        self.assertIn("forensics", self.fail_msg(sid, slug))

    def test_pga_alternatives_are_refused_by_policy(self):
        slug = "gcp-pga-private-vm-storage"
        sid = self.start(slug)
        self.do(sid, FIX2[slug][0])
        self.do(sid, act("create_router", name="r1", region="us-central1", network="vpc-prod"))
        self.do(sid, act("create_nat", router="r1", name="n1"))
        self.do(sid, FIX2[slug][0])
        self.assertIn("NAT", self.fail_msg(sid, slug))

    def test_sa_project_role_instead_of_bucket_role_fails(self):
        slug = "gcp-vm-sa-storage-access"
        sid = self.start(slug)
        self.do(sid, FIX2[slug][0])
        self.do(sid, act("add_iam_binding", member=gn.ETL, role="roles/storage.admin"))
        self.run_steps(sid, FIX2[slug][2:])
        self.assertTrue(self.fail_msg(sid, slug))

    def test_guest_gsutil_distinguishes_each_gate(self):
        sid = self.start("gcp-vm-sa-storage-access")
        msg = self.do(sid, act("ssh_exec", instance_name="etl01", command=f"gsutil ls gs://{gl.EXPORTS}"))["stdout"]
        self.assertIn("scopes", msg)
        sid = self.start("gcp-pga-private-vm-storage")
        msg = self.do(sid, act("ssh_exec", instance_name="report01", via_iap=True, command="gsutil ls gs://fixitlab-prod-assets"))["stdout"]
        self.assertIn("Private Google Access", msg)

    def test_peering_needs_both_sides_and_non_overlapping_ranges(self):
        slug = "gcp-vpc-peering-one-sided"
        sid = self.start(slug)
        res = self.do(sid, ctest(source_instance="web01", destination_ip="10.200.0.4", destination_port=5432))
        self.assertIn("INACTIVE", " ".join(res["trace"]))
        self.do(sid, FIX2[slug][1])
        res = self.do(sid, ctest(source_instance="web01", destination_ip="10.200.0.4", destination_port=5432))
        self.assertIn("Ingress firewall", " ".join(res["trace"]))
        self.assertEqual(res["verdict"], "UNREACHABLE")
        self.assertFalse(self.do(sid, act("create_peering", network="vpc-data", peer="vpc-prod"), ok=False)["ok"])
        sid = self.start(slug)
        self.run_steps(sid, FIX2[slug][1:])
        self.do(sid, act("create_firewall_rule", name="pg-world", network="vpc-data", protocols="tcp:5432", action="ALLOW", source_ranges=["0.0.0.0/0"], target_tags=["db"]))
        self.assertTrue(self.fail_msg(sid, slug))


class CliParityTests(Wave2Base):
    """gcloud commands in the lab terminal change the same engine state as the console actions."""

    def gc(self, sid, cmd):
        res = ge.run_command(sid, cmd)
        self.assertTrue(res.get("ok"), f"{cmd}: {res}")
        return res

    def test_firewall_fix_by_cli(self):
        slug = "gcp-fw-wrong-target-tag"
        sid = self.start(slug)
        self.do(sid, FIX2[slug][0])
        self.gc(sid, "gcloud compute firewall-rules update allow-web-public --target-tags=web")
        self.do(sid, FIX2[slug][2])
        ok, msg = self.check(sid, slug)
        self.assertTrue(ok, msg)

    def test_sql_secret_run_function_pubsub_gke_armor_logging_by_cli(self):
        sid = self.start("gcp-sql-authorized-network-denied")
        self.gc(sid, "gcloud sql instances patch sql-prod --authorized-networks=203.0.113.0/24,34.72.1.10/32")
        self.assertEqual([a["value"] for a in self.state(sid)["cloud_sql_instances"][0]["authorized_networks"]], ["203.0.113.0/24", "34.72.1.10/32"])
        self.assertIn("authorizedNetworks", self.gc(sid, "gcloud sql instances describe sql-prod")["stdout"])
        sid = self.start("gcp-secret-rotate-leaked-version")
        self.gc(sid, "gcloud secrets versions add partner-api-key --data-file=-")
        self.gc(sid, "gcloud secrets versions disable 1 --secret=partner-api-key")
        self.assertEqual(self.state(sid)["secrets"][0]["versions"][0]["state"], "DISABLED")
        sid = self.start("gcp-run-container-port-mismatch")
        self.gc(sid, "gcloud run services update reports-ui --port=3000 --memory=1Gi")
        self.assertEqual(m2.run_request(self.state(sid), "reports-ui", "anonymous")["status"], 200)
        sid = self.start("gcp-run-public-invoker-missing")
        self.gc(sid, "gcloud run services add-iam-policy-binding storefront --member=allUsers --role=roles/run.invoker")
        self.assertEqual(m2.run_request(self.state(sid), "storefront", "anonymous")["status"], 200)
        sid = self.start("gcp-function-private-sql-connector")
        self.gc(sid, "gcloud compute networks vpc-access connectors create conn-1 --network=vpc-prod --range=10.8.0.0/28")
        self.gc(sid, "gcloud functions deploy sync-orders --set-env-vars DB_HOST=10.128.0.50,DB_USER=app --vpc-connector=conn-1")
        self.gc(sid, "gcloud functions call sync-orders")
        sid = self.start("gcp-pubsub-poison-dead-letter")
        self.gc(sid, "gcloud pubsub subscriptions update orders-worker --ack-deadline=60")
        self.assertEqual(self.state(sid)["pubsub_topics"][0]["subscriptions"][0]["ack_deadline_s"], 60)
        sid = self.start("gcp-gke-master-authorized-networks")
        self.gc(sid, "gcloud container clusters update gke-prod --enable-master-authorized-networks --master-authorized-networks=198.51.100.0/24,203.0.113.0/24")
        self.assertIn("running", self.gc(sid, "kubectl cluster-info")["stdout"])
        sid = self.start("gcp-armor-blocks-office")
        self.gc(sid, "gcloud compute security-policies rules create 150 --security-policy=edge-waf --action=allow --src-ip-ranges=203.0.113.0/24")
        self.assertTrue(m2.armor_decide(self.state(sid)["armor_policies"][0], OFFICE)[0])
        sid = self.start("gcp-logging-exclusion-drops-errors")
        self.gc(sid, "gcloud logging write test-log probe --severity=ERROR")
        self.gc(sid, "gcloud logging sinks update _Default --update-exclusion=name=drop-noisy-services,filter=severity<=INFO")
        self.gc(sid, "gcloud logging write test-log probe --severity=ERROR")
        self.assertTrue(self.check(sid, "gcp-logging-exclusion-drops-errors")[0])

    def test_gke_scale_ssh_peering_snapshot_by_cli(self):
        sid = self.start("gcp-gke-pods-pending-capacity")
        self.gc(sid, "kubectl get pods")
        self.gc(sid, "gcloud container node-pools update default-pool --cluster=gke-prod --enable-autoscaling --min-nodes=2 --max-nodes=6")
        self.assertEqual(self.gc(sid, "kubectl get pods")["stdout"].count("Pending"), 0)
        sid = self.start("gcp-pga-private-vm-storage")
        res = ge.run_command(sid, "gcloud compute ssh report01 --tunnel-through-iap --command 'gsutil ls gs://fixitlab-prod-assets'")
        self.assertFalse(res["ok"])
        self.gc(sid, "gcloud compute networks subnets update subnet-private --region=us-central1 --enable-private-ip-google-access")
        res = self.gc(sid, "gcloud compute ssh report01 --tunnel-through-iap --command 'gsutil ls gs://fixitlab-prod-assets'")
        self.assertIn("gs://fixitlab-prod-assets/", res["stdout"])
        sid = self.start("gcp-vpc-peering-one-sided")
        self.gc(sid, "gcloud compute networks peerings create peer-data-to-prod --network=vpc-data --peer-network=vpc-prod")
        self.assertIn("ACTIVE", self.gc(sid, "gcloud compute networks peerings list")["stdout"])
        sid = self.start("gcp-snapshot-restore-corrupt-disk")
        self.gc(sid, "gcloud compute disks create app-data-restored --source-snapshot=app-data-nightly-1024")
        self.gc(sid, "gcloud compute instances detach-disk web01 --disk=app-data")
        self.gc(sid, "gcloud compute instances attach-disk web01 --disk=app-data-restored --device-name=data1")
        self.gc(sid, "gcloud compute ssh web01 --command lsblk")
        ok, msg = self.check(sid, "gcp-snapshot-restore-corrupt-disk")
        self.assertTrue(ok, msg)

    def test_storage_iam_by_cli_and_unknown_flag_errors(self):
        sid = self.start("gcp-vm-sa-storage-access")
        self.gc(sid, f"gcloud storage buckets add-iam-policy-binding gs://{gl.EXPORTS} --member={gn.ETL} --role=roles/storage.objectViewer")
        self.assertIn("objectViewer", self.gc(sid, f"gcloud storage buckets get-iam-policy gs://{gl.EXPORTS}")["stdout"])
        res = ge.run_command(sid, f"gcloud storage buckets add-iam-policy-binding gs://{gl.EXPORTS}")
        self.assertFalse(res["ok"])
        res = ge.run_command(sid, "gcloud sql instances describe nope")
        self.assertFalse(res["ok"])


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "gcp-labs2"}})
class FrontendCallerTests(SimpleTestCase):
    """Every engine action a documented fix uses must have a caller in the console source."""

    def test_every_fix_action_has_a_frontend_caller(self):
        src = "\n".join(p.read_text() for p in (FRONTEND).rglob("*.js*") if "gcp" in str(p).lower())
        missing = []
        probes = {"settle", "ssh_exec"}
        for steps in FIX2.values():
            for name, _ in steps:
                if name in probes:
                    continue
                if not re.search(rf"['\"]{name}['\"]|{re.sub('_(.)', lambda m: m.group(1).upper(), name)}\b", src):
                    missing.append(name)
        self.assertEqual(sorted(set(missing)), [])
