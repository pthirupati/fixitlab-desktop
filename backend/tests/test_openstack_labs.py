"""Graded OpenStack labs: planted fault, documented fix through the `openstack` CLI, collateral damage, no cross-passing."""
import pathlib
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import openstack_engine as eng
from apps.vmware_sim import openstack_labs as labs
from apps.vmware_sim import openstack_world as W

PROV = "--os-username deploy-bot --os-project-name payments"
PLAT = "--os-project-name platform"
ALICE = "--os-username alice --os-project-name analytics"
GOLD = "golden-ubuntu-22.04-hardened"
MK = "server create --flavor m1.medium --image ubuntu-22.04 --network private --security-group web"

FIXES = {
    "os-quota-exceeded-launch-rejected": [
        "server delete tmp-bench-1", "server delete tmp-bench-2", "server delete tmp-bench-3",
        f"{MK} app-02", f"{MK} app-03"],
    "os-sg-ssh-icmp-blocked": [
        "security group rule create --protocol tcp --dst-port 22 --remote-ip 203.0.113.0/24 --ingress web",
        "security group rule create --protocol icmp --remote-ip 203.0.113.0/24 web",
        "ssh ubuntu@172.24.4.100", "ping 172.24.4.100"],
    "os-floating-ip-no-external-route": [
        "router set --external-gateway public edge-router", "router add subnet edge-router app-subnet",
        "server add floating ip app-01 172.24.4.120", "curl https://172.24.4.120/"],
    "os-cinder-extend-attached-volume": [
        "volume snapshot create --volume vol-pgdata --force pre-grow", "server remove volume db-01 vol-pgdata",
        "volume set --size 50 vol-pgdata", "server add volume db-01 vol-pgdata --device /dev/vdb"],
    "os-cinder-snapshot-restore-corruption": [
        "volume create --snapshot snap-app-1300 --size 30 vol-app-restored", "server remove volume app-01 vol-app-data",
        "server add volume app-01 vol-app-restored --device /dev/vdb"],
    "os-neutron-subnet-gateway-dhcp-pool": [
        "subnet set --gateway 10.20.0.1 batch-subnet",
        "subnet set --no-allocation-pool --allocation-pool start=10.20.0.10,end=10.20.0.100 batch-subnet",
        "server create --flavor m1.small --image ubuntu-22.04 --network batch-net batch-04", "server reboot batch-01"],
    "os-nova-compute-disabled-no-valid-host": [
        "compute service set --enable compute-02 nova-compute", "server delete report-01",
        "server create --flavor m1.large --image ubuntu-22.04 --network private report-01"],
    "os-drain-compute-live-migrate": [
        'compute service set --disable --disable-reason "firmware CHG-5001" compute-01 nova-compute',
        "server migrate --live-migration --host compute-03 cache-01", "server migrate --live-migration --host compute-02 web-01",
        "server migrate --live-migration --host compute-02 web-02",
        "server create --flavor m1.small --image ubuntu-22.04 --network private canary-01"],
    "os-keystone-role-deploy-bot": [
        "role add --user deploy-bot --project payments member",
        f"{PROV} server create --flavor m1.medium --image ubuntu-22.04 --network payments-net payments-api-02",
        "role remove --user deploy-bot --project analytics member"],
    "os-glance-share-private-image": [
        f"{PLAT} image set --shared {GOLD}", f"{PLAT} image add project {GOLD} analytics",
        f"{ALICE} image set --accept {GOLD}",
        f"{ALICE} server create --flavor m1.small --image {GOLD} --network analytics-net notebook-01"],
    "os-heat-stack-create-failed": [
        "stack update --existing --parameter flavor=m1.medium --parameter key_name=lab-key web-tier-v2"],
    "openstack-attach-cinder-volume": ["server add volume web-01 vol-web-data"],
    "openstack-launch-web-instance": [
        "server create --flavor m1.small --image ubuntu-22.04 --network private --security-group web --key-name lab-key app-02",
        "server add floating ip app-02 172.24.4.100", "curl https://172.24.4.100/"],
    # ── wave-2 labs (openstack_labs_more) ──
    "os-sg-wrong-group-attached": [
        "!curl https://172.24.4.110/", "server add security group portal-01 web", "curl https://172.24.4.110/"],
    "os-db-tier-exposed-to-internet": [
        "@rule:db:3306:0.0.0.0/0",
        "security group rule create --protocol tcp --dst-port 3306 --remote-ip 10.0.0.0/24 db",
        "server remove floating ip db-01 172.24.4.120"],
    "os-fip-quota-leaked-addresses": [
        "floating ip delete 172.24.4.131", "floating ip create public", "server add floating ip portal-02 172.24.4.100",
        "curl https://172.24.4.100/"],
    "os-keystone-offboard-leaver": [
        "role remove --user jdoe --project fixitlab-prod admin", "role remove --user jdoe --project payments member",
        "role remove --user jdoe --project platform member", "user set --disable jdoe"],
    "os-keystone-onboard-team": [
        "project create ml-research", "user create --project ml-research carol",
        "role add --user carol --project ml-research member",
        "quota set --instances 6 --cores 24 --ram 98304 ml-research"],
    "os-network-build-app-tier": [
        "network create app-net", "subnet create --network app-net --subnet-range 10.20.0.0/24 app-subnet",
        "router create app-router", "router set --external-gateway public app-router",
        "router add subnet app-router app-subnet",
        "server create --flavor m1.small --image ubuntu-22.04 --network app-net --security-group web --key-name lab-key app-01",
        "floating ip create public", "server add floating ip app-01 172.24.4.100", "curl https://172.24.4.100/"],
    "os-router-admin-down-maintenance": [
        "!curl https://172.24.4.100/", "router set --enable router1", "curl https://172.24.4.100/"],
    "os-router-interface-missing-data-net": [
        "router add subnet data-router data-subnet", "floating ip create public",
        "server add floating ip etl-01 172.24.4.100", "curl https://172.24.4.100/"],
    "os-launch-flavor-below-image-minimum": [
        "server create --flavor m1.medium --image ubuntu-22.04-cuda --network private --key-name lab-key gpu-prep-01"],
    "os-cinder-snapshots-eat-quota": [
        "volume snapshot delete nightly-1020", "volume snapshot delete nightly-1021", "volume create --size 200 reports-2026"],
    "os-decommission-keep-archive": [
        "server delete old-batch", "floating ip delete 172.24.4.140", "volume delete scratch-tmp"],
    "os-heat-scale-through-stack": ["stack update --existing --parameter flavor=m1.large shop"],
    "os-resize-needs-host-capacity": [
        "server migrate --live-migration --host compute-02 batch-01", "server resize --flavor m1.xlarge web-01"],
    "os-glance-public-image-leak": [
        "image set --shared payments-golden", "image add project payments-golden payments",
        "image add project payments-golden platform",
        "--os-username deploy-bot --os-project-name payments image set --accept payments-golden",
        "--os-username platform-svc --os-project-name platform image set --accept payments-golden"],
    "os-sg-audit-harden-app-tier": [
        "@rule:app-tier:22:0.0.0.0/0",
        "security group rule create --protocol tcp --dst-port 22 --remote-ip 203.0.113.0/24 app-tier",
        "@rule:app-tier:3306:0.0.0.0/0", "@rule:app-tier:8080:0.0.0.0/0",
        "ssh ubuntu@172.24.4.150", "curl https://172.24.4.150/"],
    "os-quota-approved-increase": [
        "quota set --instances 12 --cores 32 fixitlab-prod",
        *[f"server create --flavor m1.large --image ubuntu-22.04 --network private --security-group web worker-{n}" for n in range(1, 5)]],
    "os-keypair-missing-at-launch": [
        "keypair create deploy-2026",
        "server create --flavor m1.small --image ubuntu-22.04 --network private --security-group web --key-name deploy-2026 app-04",
        "server add floating ip app-04 172.24.4.160", "curl https://172.24.4.160/"],
}


def runline(sid, line):
    """Run one CLI line; `@rule:<group>:<port>:<remote>` deletes that security group rule (its ID is random)."""
    if line.startswith("@rule:"):
        _, group, port, remote = line.split(":")
        st = eng._load(sid)["state"]
        rule = next((r for g in st["security_groups"] if g["name"] == group for r in g["rules"]
                     if r["direction"] == "ingress" and str(r["port_min"]) == port and r["remote"] == remote), None)
        if rule is None:
            return {"ok": False, "stderr": f"no such rule {group}:{port}:{remote}"}
        line = f"security group rule delete {rule['id']}"
    line = line.lstrip("!")
    return eng.run_command(sid, line)


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class OpenStackLabBase(SimpleTestCase):
    def setUp(self):
        cache.clear()
        patch = mock.patch.object(W, "PENDING_SECONDS", 0)
        patch.start()
        self.addCleanup(patch.stop)
        self.n = 0

    def tearDown(self):
        cache.clear()

    def start(self, slug):
        self.n += 1
        sid = f"os-lab-{self.n}-{slug[-20:]}"
        eng.drop_session(sid)
        eng.get_state(sid, slug)
        eng.apply_action(sid, "login", {"user": "admin"})
        return sid

    def cli(self, sid, line, ok=True):
        res = runline(sid, line)
        if ok and not line.startswith("!"):
            self.assertTrue(res["ok"], f"`{line}` failed: {res.get('stderr') or res.get('error')}")
        return res

    def fix(self, sid, slug, upto=None, stop_on_error=False):
        for line in FIXES[slug][:upto]:
            res = runline(sid, line)
            if stop_on_error and not res["ok"]:
                break

    def verdict(self, sid, slug):
        return eng.validate_openstack_lab(sid, slug)

    def done(self, sid, slug):
        return {t["id"]: t["done"] for t in eng.lab_task_results(sid, slug)}


class EveryLabTests(OpenStackLabBase):
    def test_all_labs_registered_with_three_or_more_tasks(self):
        labs.LABS._load()
        from apps.vmware_sim.openstack_practice_map import MAP

        self.assertEqual(set(labs.LABS.labs), set(FIXES) | set(MAP))  # MAP labs are solved in test_cloud_practice_labs
        for slug, lab in labs.LABS.labs.items():
            self.assertGreaterEqual(len(lab["tasks"]), 2 if slug == "openstack-attach-cinder-volume" else 3, slug)

    def test_untouched_fails_with_a_reason_and_last_task_is_not_done(self):
        for slug in FIXES:
            with self.subTest(slug=slug):
                sid = self.start(slug)
                ok, msg = self.verdict(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(msg and msg != "NO_VALIDATION_SCRIPT", msg)
                tasks = eng.lab_task_results(sid, slug)
                self.assertFalse(tasks[-1]["done"])
                self.assertFalse(any(t["done"] for t in tasks), "a task is vacuously true at the start")

    def test_documented_fix_passes_through_the_cli(self):
        for slug, lines in FIXES.items():
            with self.subTest(slug=slug):
                sid = self.start(slug)
                for line in lines:
                    self.cli(sid, line)
                ok, msg = self.verdict(sid, slug)
                self.assertTrue(ok, f"{slug}: {msg}")
                self.assertTrue(all(self.done(sid, slug).values()))

    def test_partial_fixes_do_not_pass(self):
        for slug, lines in FIXES.items():
            for k in range(len(lines)):
                with self.subTest(slug=slug, skipped=lines[k]):
                    sid = self.start(slug)
                    for i, line in enumerate(lines):
                        if i != k:
                            runline(sid, line)
                    self.assertFalse(self.verdict(sid, slug)[0], f"{slug} passed without: {lines[k]}")

    def test_no_lab_fix_passes_another_lab(self):
        for a, lines in FIXES.items():
            for b in FIXES:
                if a == b:
                    continue
                with self.subTest(fix=a, lab=b):
                    sid = self.start(b)
                    for line in lines:
                        runline(sid, line)
                    self.assertFalse(self.verdict(sid, b)[0])

    def test_shortcuts_are_refused_in_a_graded_lab(self):
        sid = self.start("os-nova-compute-disabled-no-valid-host")
        res = self.cli(sid, "server set --state active report-01", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("Refused", res["stderr"])
        for action in ("clear_failure", "inject_failure", "reset_server_state"):
            self.assertFalse(eng.apply_action(sid, action, {})["ok"])
        self.assertFalse(self.verdict(sid, "os-nova-compute-disabled-no-valid-host")[0])

    def test_state_response_carries_the_task_checklist(self):
        slug = "os-quota-exceeded-launch-rejected"
        sid = self.start(slug)
        st = eng.get_state(sid, slug)["state"]
        self.assertTrue(st["graded"])
        self.assertEqual(st["lab"]["total"], 3)
        self.assertNotIn("lab_facts", st)

    def test_every_fix_action_has_a_frontend_caller(self):
        src = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"
        text = "\n".join(p.read_text(errors="ignore") for p in src.rglob("*.js*") if "test" not in p.name)
        for action in sorted(W.OWNED - {"create_security_group"}):
            self.assertIn(f"'{action}'", text, f"no frontend caller for engine action {action}")
        self.assertIn("'cli'", text)


class CollateralAndRuleTests(OpenStackLabBase):
    def test_raising_the_quota_fails_the_constraint(self):
        slug = "os-quota-exceeded-launch-rejected"
        sid = self.start(slug)
        self.cli(sid, "quota set --instances 20 --cores 80 fixitlab-prod")
        for line in FIXES[slug]:
            eng.run_command(sid, line)
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.assertIn("quota", msg)

    def test_deleting_a_production_server_to_free_quota_fails_the_constraint(self):
        slug = "os-quota-exceeded-launch-rejected"
        sid = self.start(slug)
        for line in FIXES[slug]:
            eng.run_command(sid, line)
        self.cli(sid, "server delete web-02")
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_launch_over_quota_is_a_403_and_creates_nothing(self):
        sid = self.start("os-quota-exceeded-launch-rejected")
        before = len(eng.get_state(sid)["state"]["instances"])
        res = self.cli(sid, f"{MK} app-02", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("Quota exceeded for cores", res["stderr"])
        self.assertEqual(len(eng.get_state(sid)["state"]["instances"]), before)

    def test_ssh_open_to_the_world_fails_the_constraint(self):
        slug = "os-sg-ssh-icmp-blocked"
        sid = self.start(slug)
        self.cli(sid, "security group rule create --protocol tcp --dst-port 22 --remote-ip 0.0.0.0/0 web")
        for line in FIXES[slug]:
            eng.run_command(sid, line)
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.assertIn("exposes management access", msg)

    def test_probe_names_the_layer_that_drops_the_packet(self):
        sid = self.start("os-sg-ssh-icmp-blocked")
        res = self.cli(sid, "ssh ubuntu@172.24.4.100", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("security group", res["stderr"])
        res = self.cli(sid, "curl https://172.24.4.100/")
        self.assertTrue(res["ok"])

    def test_floating_ip_association_is_refused_until_the_router_path_exists(self):
        sid = self.start("os-floating-ip-no-external-route")
        res = self.cli(sid, "server add floating ip app-01 172.24.4.120", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("not reachable from subnet", res["stderr"])
        self.cli(sid, "router set --external-gateway public edge-router")
        self.assertFalse(self.cli(sid, "server add floating ip app-01 172.24.4.120", ok=False)["ok"])

    def test_extend_needs_available_and_snapshot_needs_force_when_in_use(self):
        sid = self.start("os-cinder-extend-attached-volume")
        res = self.cli(sid, "volume set --size 50 vol-pgdata", ok=False)
        self.assertIn("must be available to extend", res["stderr"])
        res = self.cli(sid, "volume snapshot create --volume vol-pgdata s1", ok=False)
        self.assertIn("in-use", res["stderr"])
        self.cli(sid, "server remove volume db-01 vol-pgdata")
        self.assertIn("greater than current size", self.cli(sid, "volume set --size 10 vol-pgdata", ok=False)["stderr"])

    def test_deleting_and_recreating_the_volume_fails_the_constraint(self):
        slug = "os-cinder-extend-attached-volume"
        sid = self.start(slug)
        self.cli(sid, "volume snapshot create --volume vol-pgdata --force s1")
        self.cli(sid, "server remove volume db-01 vol-pgdata")
        self.cli(sid, "volume delete vol-pgdata", ok=False)  # refused: dependent snapshot
        self.assertTrue(any(v["name"] == "vol-pgdata" for v in eng.get_state(sid)["state"]["volumes"]))

    def test_restore_from_the_post_upgrade_snapshot_is_not_accepted(self):
        slug = "os-cinder-snapshot-restore-corruption"
        sid = self.start(slug)
        self.cli(sid, "volume create --snapshot snap-app-1415 --size 30 vol-bad")
        self.cli(sid, "server remove volume app-01 vol-app-data")
        self.cli(sid, "server add volume app-01 vol-bad --device /dev/vdb")
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.assertIn("snap-app-1300", msg)

    def test_restore_volume_cannot_be_smaller_than_the_snapshot(self):
        sid = self.start("os-cinder-snapshot-restore-corruption")
        res = self.cli(sid, "volume create --snapshot snap-app-1300 --size 10 v", ok=False)
        self.assertIn("smaller than the snapshot", res["stderr"])

    def test_deleting_the_corrupted_volume_fails_the_constraint(self):
        slug = "os-cinder-snapshot-restore-corruption"
        sid = self.start(slug)
        for line in FIXES[slug]:
            self.cli(sid, line)
        self.cli(sid, "server remove volume app-01 vol-app-restored")
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_gateway_in_the_pool_is_a_conflict_and_pool_outside_the_cidr_is_refused(self):
        sid = self.start("os-neutron-subnet-gateway-dhcp-pool")
        res = self.cli(sid, "subnet set --gateway 10.20.0.11 batch-subnet", ok=False)
        self.assertIn("conflicts with allocation pool", res["stderr"])
        res = self.cli(sid, "subnet set --no-allocation-pool --allocation-pool start=10.20.0.10,end=10.21.0.100 batch-subnet", ok=False)
        self.assertIn("outside subnet", res["stderr"])

    def test_exhausted_pool_launch_goes_to_error(self):
        sid = self.start("os-neutron-subnet-gateway-dhcp-pool")
        self.cli(sid, "server create --flavor m1.small --image ubuntu-22.04 --network batch-net batch-04")
        out = self.cli(sid, "server show batch-04").get("stdout", "")
        self.assertIn("no more IP addresses", out)

    def test_wrong_gateway_address_does_not_satisfy_the_gateway_task(self):
        sid = self.start("os-neutron-subnet-gateway-dhcp-pool")
        self.cli(sid, "subnet set --gateway 10.20.0.254 batch-subnet")
        self.assertFalse(self.done(sid, "os-neutron-subnet-gateway-dhcp-pool")["gateway"])

    def test_flavor_too_big_still_lands_in_error_after_enabling_the_host(self):
        slug = "os-nova-compute-disabled-no-valid-host"
        sid = self.start(slug)
        self.cli(sid, "compute service set --enable compute-02 nova-compute")
        self.cli(sid, "server delete report-01")
        self.cli(sid, "server create --flavor m1.xlarge --image ubuntu-22.04 --network private report-01")
        out = self.cli(sid, "server show report-01")["stdout"]
        self.assertIn("No valid host", out)
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_enabling_compute_03_breaks_the_open_change_constraint(self):
        slug = "os-nova-compute-disabled-no-valid-host"
        sid = self.start(slug)
        for line in FIXES[slug]:
            self.cli(sid, line)
        self.cli(sid, "compute service set --enable compute-03 nova-compute")
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.assertIn("compute-03", msg)

    def test_stop_start_instead_of_live_migration_fails_the_downtime_constraint(self):
        slug = "os-drain-compute-live-migrate"
        sid = self.start(slug)
        for line in FIXES[slug]:
            self.cli(sid, line)
        self.cli(sid, "server stop web-01")
        self.cli(sid, "server start web-01")
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)

    def test_live_migration_checks_capacity_and_status(self):
        sid = self.start("os-drain-compute-live-migrate")
        self.cli(sid, "server migrate --live-migration --host compute-02 cache-01")
        res = self.cli(sid, "server migrate --live-migration --host compute-02 web-01", ok=False)
        self.assertIn("Lack of memory", res["stderr"])
        self.cli(sid, "compute service set --disable --disable-reason maintenance compute-03 nova-compute")
        res = self.cli(sid, "server migrate --live-migration --host compute-03 web-01", ok=False)
        self.assertIn("unavailable", res["stderr"])

    def test_canary_before_disable_lands_on_compute_01(self):
        sid = self.start("os-drain-compute-live-migrate")
        self.cli(sid, "server create --flavor m1.small --image ubuntu-22.04 --network private canary-01")
        host = [i for i in eng.get_state(sid)["state"]["instances"] if i["name"] == "canary-01"][0]["host"]
        self.assertEqual(host, "compute-01")

    def test_reader_cannot_write_and_admin_role_fails_least_privilege(self):
        slug = "os-keystone-role-deploy-bot"
        sid = self.start(slug)
        res = self.cli(sid, f"{PROV} server create --flavor m1.medium --image ubuntu-22.04 --network payments-net x", ok=False)
        self.assertIn("os_compute_api:servers:create", res["stderr"])
        self.cli(sid, "role add --user deploy-bot --project payments admin")
        for line in FIXES[slug][1:]:
            self.cli(sid, line)
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.assertIn("admin", msg)

    def test_launching_as_admin_does_not_count_as_deploy_bot(self):
        slug = "os-keystone-role-deploy-bot"
        sid = self.start(slug)
        self.cli(sid, "role add --user deploy-bot --project payments member")
        self.cli(sid, "--os-project-name payments server create --flavor m1.medium --image ubuntu-22.04 --network payments-net payments-api-02")
        self.cli(sid, "role remove --user deploy-bot --project analytics member")
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_non_admin_cannot_grant_roles(self):
        sid = self.start("os-keystone-role-deploy-bot")
        res = self.cli(sid, "--os-username alice --os-project-name analytics role add --user alice --project payments admin", ok=False)
        self.assertIn("HTTP 403", res["stderr"])

    def test_image_is_invisible_until_shared_and_accepted_and_public_fails(self):
        slug = "os-glance-share-private-image"
        sid = self.start(slug)
        launch = f"{ALICE} server create --flavor m1.small --image {GOLD} --network analytics-net notebook-01"
        self.assertIn("could not be found", self.cli(sid, launch, ok=False)["stderr"])
        res = self.cli(sid, f"{PLAT} image add project {GOLD} analytics", ok=False)
        self.assertIn("Only shared images have members", res["stderr"])
        self.cli(sid, f"{PLAT} image set --shared {GOLD}")
        self.cli(sid, f"{PLAT} image add project {GOLD} analytics")
        self.assertIn("could not be found", self.cli(sid, launch, ok=False)["stderr"])  # pending, not accepted
        self.cli(sid, f"{PLAT} image set --public {GOLD}")
        for line in FIXES[slug][2:]:
            self.cli(sid, line)
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_heat_reports_the_second_failure_after_the_first_is_fixed(self):
        sid = self.start("os-heat-stack-create-failed")
        out = self.cli(sid, "stack failures list web-tier-v2")["stdout"]
        self.assertIn("m1.medum", out)
        self.cli(sid, "stack update --existing --parameter flavor=m1.medium web-tier-v2")
        out = self.cli(sid, "stack failures list web-tier-v2")["stdout"]
        self.assertIn("key_name", out)

    def test_heat_delete_and_recreate_also_passes_and_db_tier_deletion_fails(self):
        slug = "os-heat-stack-create-failed"
        sid = self.start(slug)
        self.cli(sid, "stack delete -y web-tier-v2")
        self.cli(sid, "stack create --parameter flavor=m1.medium --parameter key_name=lab-key web-tier-v2")
        self.assertTrue(self.verdict(sid, slug)[0])
        self.cli(sid, "stack delete -y db-tier")
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_attach_lab_rejects_a_second_attach_of_the_in_use_volume(self):
        sid = self.start("openstack-attach-cinder-volume")
        self.cli(sid, "server add volume web-01 vol-web-data")
        res = self.cli(sid, "server add volume web-01 vol-web-data", ok=False)
        self.assertIn("status must be available", res["stderr"])

    def test_cli_rejects_unknown_commands_loudly(self):
        sid = self.start("os-quota-exceeded-launch-rejected")
        self.assertNotEqual(self.cli(sid, "frobnicate list", ok=False)["rc"], 0)
        self.assertNotEqual(self.cli(sid, "server frobnicate x", ok=False)["rc"], 0)
        self.assertIn("Supported commands", self.cli(sid, "help")["stdout"])


class WaveTwoRuleTests(OpenStackLabBase):
    """Collateral damage, cheats and engine rules of the labs in openstack_labs_more and the actions behind them."""

    def test_editing_the_shared_web_group_instead_of_attaching_it_fails_the_constraint(self):
        slug = "os-sg-wrong-group-attached"
        sid = self.start(slug)
        runline(sid, "!curl https://172.24.4.110/")
        self.cli(sid, "server add security group portal-01 web")
        self.cli(sid, "security group rule create --protocol tcp --dst-port 22 --remote-ip 0.0.0.0/0 default")
        self.cli(sid, "curl https://172.24.4.110/")
        self.assertTrue(all(self.done(sid, slug).values()), "every task is done, so only the constraint can fail")
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.assertIn("default", msg)

    def test_db_lab_deleting_every_rule_or_keeping_the_public_ip_is_not_a_fix(self):
        slug = "os-db-tier-exposed-to-internet"
        sid = self.start(slug)
        runline(sid, "@rule:db:3306:0.0.0.0/0")
        runline(sid, "server remove floating ip db-01 172.24.4.120")
        self.assertFalse(self.verdict(sid, slug)[0], "closing the port without re-allowing the app subnet must fail")
        sid = self.start(slug)
        self.cli(sid, "security group rule create --protocol tcp --dst-port 3306 --remote-ip 10.0.0.0/24 db")
        runline(sid, "server remove floating ip db-01 172.24.4.120")
        self.assertFalse(self.verdict(sid, slug)[0], "leaving the world rule in place must fail")

    def test_offboarding_needs_the_account_disabled_and_roles_removed(self):
        slug = "os-keystone-offboard-leaver"
        sid = self.start(slug)
        self.cli(sid, "user set --disable jdoe")
        self.assertFalse(self.verdict(sid, slug)[0], "disabling alone leaves the admin role")
        res = self.cli(sid, "role remove --user jdoe --project fixitlab-prod admin", ok=False)
        self.assertTrue(res["ok"])
        res = self.cli(sid, "user show jdoe")
        self.assertIn("False", res["stdout"])
        self.assertFalse(eng.apply_action(sid, "set_user", {"user": "admin", "disable": True})["ok"])

    def test_a_disabled_user_cannot_act(self):
        sid = self.start("os-keystone-offboard-leaver")
        self.cli(sid, "user set --disable jdoe")
        res = self.cli(sid, "server list --os-username jdoe --os-project-name fixitlab-prod", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("disabled", res["stderr"])

    def test_onboarding_rejects_admin_for_the_new_user_and_out_of_range_quota(self):
        slug = "os-keystone-onboard-team"
        sid = self.start(slug)
        for line in FIXES[slug][:3]:
            self.cli(sid, line)
        self.cli(sid, "role add --user carol --project ml-research admin")
        self.cli(sid, "quota set --instances 6 --cores 24 --ram 98304 ml-research")
        self.assertFalse(self.verdict(sid, slug)[0], "an admin role for carol violates least privilege")
        sid = self.start(slug)
        for line in FIXES[slug][:3]:
            self.cli(sid, line)
        self.cli(sid, "quota set --instances 6 --cores 64 --ram 98304 ml-research")
        self.assertFalse(self.verdict(sid, slug)[0], "64 cores is above the approved ceiling")

    def test_non_admin_cannot_create_projects_users_or_raise_quota(self):
        sid = self.start("os-keystone-onboard-team")
        for line in ("project create x", "user create y", "quota set --instances 99 fixitlab-prod"):
            res = self.cli(sid, f"{line} --os-username ops-oncall --os-project-name fixitlab-prod", ok=False)
            self.assertFalse(res["ok"], line)
            self.assertIn("403", res["stderr"])

    def test_building_the_tier_on_router1_fails_the_constraint(self):
        slug = "os-network-build-app-tier"
        sid = self.start(slug)
        for line in FIXES[slug][:2]:
            self.cli(sid, line)
        self.cli(sid, "router add subnet router1 app-subnet")
        for line in ("router create app-router", "router set --external-gateway public app-router"):
            self.cli(sid, line)
        self.cli(sid, "router add subnet app-router app-subnet", ok=False)
        for line in FIXES[slug][5:]:
            self.cli(sid, line)
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)

    def test_subnet_overlap_and_bad_cidr_are_refused(self):
        sid = self.start("os-network-build-app-tier")
        self.cli(sid, "network create app-net")
        res = self.cli(sid, "subnet create --network app-net --subnet-range 10.0.0.0/24 clash", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("overlaps", res["stderr"])
        res = self.cli(sid, "subnet create --network app-net --subnet-range 10.0.0.5/24 bad", ok=False)
        self.assertFalse(res["ok"])
        self.assertFalse(self.cli(sid, "network create app-net", ok=False)["ok"])

    def test_disabled_router_blocks_traffic_and_security_groups_are_not_the_fix(self):
        slug = "os-router-admin-down-maintenance"
        sid = self.start(slug)
        res = self.cli(sid, "curl https://172.24.4.100/", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("router", res["stderr"])
        self.cli(sid, "security group rule create --protocol any --remote-ip 0.0.0.0/0 web")
        self.cli(sid, "router set --enable router1")
        self.cli(sid, "curl https://172.24.4.100/")
        self.assertFalse(self.verdict(sid, slug)[0], "editing the web group is collateral damage")

    def test_second_subnet_association_is_refused_until_the_interface_exists(self):
        sid = self.start("os-router-interface-missing-data-net")
        self.cli(sid, "floating ip create public")
        res = self.cli(sid, "server add floating ip etl-01 172.24.4.100", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("not reachable", res["stderr"])

    def test_smaller_flavor_or_edited_image_does_not_pass_the_flavor_lab(self):
        slug = "os-launch-flavor-below-image-minimum"
        sid = self.start(slug)
        res = self.cli(sid, "server create --flavor m1.small --image ubuntu-22.04-cuda --network private --key-name lab-key gpu-prep-01", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("disk is too small", res["stderr"])
        self.cli(sid, "server create --flavor m1.large --image ubuntu-22.04-cuda --network private --key-name lab-key gpu-prep-01")
        ok, msg = self.verdict(sid, slug)
        self.assertFalse(ok)
        self.assertIn("m1.medium", msg)

    def test_raising_the_gigabytes_quota_or_deleting_a_protected_snapshot_fails(self):
        slug = "os-cinder-snapshots-eat-quota"
        sid = self.start(slug)
        self.cli(sid, "quota set --gigabytes 2000 fixitlab-prod")
        self.cli(sid, "volume create --size 200 reports-2026")
        self.assertFalse(self.verdict(sid, slug)[0])
        sid = self.start(slug)
        for line in ("volume snapshot delete nightly-1020", "volume snapshot delete nightly-1021", "volume snapshot delete nightly-1023", "volume create --size 200 reports-2026"):
            self.cli(sid, line)
        self.assertFalse(self.verdict(sid, slug)[0], "nightly-1023 is one of the two newest")

    def test_deleting_the_archive_volume_fails_the_decommission_lab(self):
        slug = "os-decommission-keep-archive"
        sid = self.start(slug)
        for line in FIXES[slug]:
            self.cli(sid, line)
        self.assertTrue(self.verdict(sid, slug)[0])
        sid = self.start(slug)
        for line in FIXES[slug] + ["volume delete archive-2023"]:
            self.cli(sid, line)
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_manual_resize_does_not_satisfy_the_stack_lab(self):
        slug = "os-heat-scale-through-stack"
        sid = self.start(slug)
        self.cli(sid, "server resize --flavor m1.large shop-web_server")
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_resize_without_making_room_is_refused_and_deleting_a_server_fails(self):
        slug = "os-resize-needs-host-capacity"
        sid = self.start(slug)
        res = self.cli(sid, "server resize --flavor m1.xlarge web-01", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("No valid host", res["stderr"])
        self.cli(sid, "server delete batch-01")
        self.cli(sid, "server resize --flavor m1.xlarge web-01")
        self.assertFalse(self.verdict(sid, slug)[0], "deleting batch-01 is collateral damage")

    def test_image_stays_public_or_shared_with_analytics_fails(self):
        slug = "os-glance-public-image-leak"
        sid = self.start(slug)
        for line in FIXES[slug][:3]:
            self.cli(sid, line)
        self.cli(sid, "image add project payments-golden analytics")
        for line in FIXES[slug][3:]:
            self.cli(sid, line)
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_closing_443_or_skipping_the_ssh_replacement_fails_the_audit_lab(self):
        slug = "os-sg-audit-harden-app-tier"
        sid = self.start(slug)
        for line in ("@rule:app-tier:22:0.0.0.0/0", "@rule:app-tier:3306:0.0.0.0/0", "@rule:app-tier:8080:0.0.0.0/0", "@rule:app-tier:443:0.0.0.0/0"):
            runline(sid, line)
        self.cli(sid, "security group rule create --protocol tcp --dst-port 22 --remote-ip 203.0.113.0/24 app-tier")
        runline(sid, "ssh ubuntu@172.24.4.150")
        self.assertFalse(self.verdict(sid, slug)[0], "443 must stay open")

    def test_unlimited_or_over_ceiling_quota_fails_the_increase_lab(self):
        slug = "os-quota-approved-increase"
        sid = self.start(slug)
        self.cli(sid, "quota set --instances -1 --cores -1 fixitlab-prod")
        for line in FIXES[slug][1:]:
            self.cli(sid, line)
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_keypair_rules(self):
        sid = self.start("os-keypair-missing-at-launch")
        res = self.cli(sid, "server create --flavor m1.small --image ubuntu-22.04 --network private --key-name deploy-2026 app-04", ok=False)
        self.assertIn("Invalid key_name", res["stderr"])
        self.cli(sid, "keypair create deploy-2026")
        self.assertFalse(self.cli(sid, "keypair create deploy-2026", ok=False)["ok"])
        self.cli(sid, "keypair delete lab-key")
        self.assertFalse(self.verdict(sid, "os-keypair-missing-at-launch")[0])

    def test_floating_ip_quota_error_and_release(self):
        sid = self.start("os-fip-quota-leaked-addresses")
        res = self.cli(sid, "floating ip create public", ok=False)
        self.assertFalse(res["ok"])
        self.assertIn("Quota exceeded", res["stderr"])
        self.cli(sid, "floating ip delete 172.24.4.131")
        self.cli(sid, "floating ip create public")
        self.assertFalse(self.cli(sid, "floating ip delete 10.9.9.9", ok=False)["ok"])

    def test_releasing_the_live_floating_ip_fails_the_leak_lab(self):
        slug = "os-fip-quota-leaked-addresses"
        sid = self.start(slug)
        self.cli(sid, "floating ip delete 172.24.4.130")
        self.cli(sid, "floating ip create public")
        self.cli(sid, "server add floating ip portal-02 172.24.4.100")
        self.cli(sid, "curl https://172.24.4.100/")
        self.assertFalse(self.verdict(sid, slug)[0])

    def test_unknown_group_on_a_server_is_an_error(self):
        sid = self.start("os-sg-wrong-group-attached")
        self.assertFalse(self.cli(sid, "server add security group portal-01 nope", ok=False)["ok"])
        self.cli(sid, "server add security group portal-01 web")
        self.assertFalse(self.cli(sid, "server add security group portal-01 web", ok=False)["ok"])
        self.cli(sid, "server remove security group portal-01 web")

    def test_output_options_and_show_commands(self):
        sid = self.start("os-sg-wrong-group-attached")
        self.assertEqual(self.cli(sid, "server show web-01 -c status -f value")["stdout"], "ACTIVE")
        out = self.cli(sid, "server list -c Name -c Status -f value")["stdout"].splitlines()
        self.assertIn("web-01 ACTIVE", out)
        self.assertIn('"name": "m1.small"', self.cli(sid, "flavor show m1.small -f json -c name")["stdout"])
        self.assertFalse(self.cli(sid, "server show web-01 -c nonsense", ok=False)["ok"])
        self.assertFalse(self.cli(sid, "server list -f yaml", ok=False)["ok"])
        self.assertIn("172.24.4.110", self.cli(sid, "floating ip show 172.24.4.110")["stdout"])
        self.assertIn("lab-key", self.cli(sid, "keypair show lab-key")["stdout"])
        self.assertIn("fixitlab-prod", self.cli(sid, "project show fixitlab-prod")["stdout"])
