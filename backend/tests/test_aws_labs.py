"""Graded AWS labs: each is graded on the console state through a model of what AWS does, cannot be passed by a
shortcut, by a partial fix or by another lab's fix, and every control a fix uses has a caller in the console UI."""

import pathlib
import re
import time
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import aws_engine as ae
from apps.vmware_sim import aws_labs as L
from apps.vmware_sim import aws_labs_model as m
from apps.vmware_sim import aws_labs_net as net
from apps.vmware_sim import aws_labs_compute as cmp_
from apps.vmware_sim import aws_labs_iam as iam
from apps.vmware_sim.aws_practice_map import MAP as PRACTICE

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "aws-labs"}}
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"

NACL, NAT, RDS, ALB, STATUS, EBS, SITE, FEED, IAMD, LAMBDA = (
    "aws-nacl-blocks-https", "aws-vpc-nat-egress", "aws-rds-private-unreachable", "aws-alb-targets-unhealthy",
    "aws-ec2-status-check-impaired", "aws-ebs-grow-data-volume", "aws-s3-public-site-denied",
    "aws-s3-cross-account-denied", "aws-iam-explicit-deny", "aws-lambda-timeout-permission")
SLUGS = [NACL, NAT, RDS, ALB, STATUS, EBS, SITE, FEED, IAMD, LAMBDA]

SITE_POLICY = {"Version": "2012-10-17", "Statement": [{"Sid": "PublicReadSite", "Effect": "Allow", "Principal": "*",
                                                        "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{iam.SITE}/*"}]}
FEED_POLICY = {"Version": "2012-10-17", "Statement": [
    {"Sid": "TlsOnly", "Effect": "Deny", "Principal": "*", "Action": "s3:*",
                                           "Resource": [f"arn:aws:s3:::{iam.FEED}", f"arn:aws:s3:::{iam.FEED}/*"],
                                           "Condition": {"Bool": {"aws:SecureTransport": "false"}}},
    {"Sid": "PartnerRead", "Effect": "Allow", "Principal": {"AWS": iam.PARTNER}, "Action": "s3:GetObject",
     "Resource": f"arn:aws:s3:::{iam.FEED}/partner-feed/*"},
    {"Sid": "PartnerList", "Effect": "Allow", "Principal": {"AWS": iam.PARTNER}, "Action": "s3:ListBucket",
     "Resource": f"arn:aws:s3:::{iam.FEED}"}]}
GUARDRAILS = {"Version": "2012-10-17", "Statement": [
    {"Sid": "DenyProdInstanceStateChanges", "Effect": "Deny",
     "Action": ["ec2:StartInstances", "ec2:StopInstances", "ec2:RebootInstances", "ec2:TerminateInstances"], "Resource": "*",
     "Condition": {"StringEquals": {"ec2:ResourceTag/Environment": "production"}}},
    {"Sid": "DenyOutsideApprovedRegions", "Effect": "Deny", "Action": "ec2:*", "Resource": "*",
     "Condition": {"StringNotEquals": {"aws:RequestedRegion": ["us-east-1", "us-west-2"]}}}]}
LAMBDA_TRUST = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
LAMBDA_PUT = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "s3:PutObject", "Resource": f"arn:aws:s3:::{iam.ARCHIVE}/exports/*"}]}
PAB_OFF = {"BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": False, "RestrictPublicBuckets": False}


def sgrule(group, port, source, direction="inbound"):
    return ("add_sg_rule", {"group_id": group, "direction": direction, "type": "Custom TCP", "protocol": "TCP",
                            "from_port": port, "to_port": port, "source": source})


def settle():  # a marker: run lifecycle transitions to completion
    return ("__settle__", {})


# The documented fix for each lab, as engine actions in the order an operator would do them.
FIX = {
    NACL: [("analyze_reachability", {"source": "internet", "destination": net.WEB, "port": 443}),
           ("delete_nacl_entry", {"acl_id": net.WEB_ACL, "rule": 90}),
           ("create_nacl_entry", {"acl_id": net.WEB_ACL, "rule": 125, "protocol": "6", "action": "allow", "cidr": L.OFFICE_CIDR, "from": 22, "to": 22})],
    NAT: [("delete_nat_gateway", {"nat_id": net.BAD_NAT}),
          ("create_nat_gateway", {"subnet_id": L.SUBNET_A, "nat_id": "nat-0b2c4d6e8f0a20799"}),
          ("create_route", {"rtb_id": net.PRIV_RTB, "dest": "0.0.0.0/0", "target": "nat-0b2c4d6e8f0a20799"})],
    RDS: [("modify_rds", {"id": net.DB_ID, "patch": {"vpcSecurityGroups": [net.DB_SG]}}), sgrule(net.DB_SG, 5432, net.APP_SG)],
    ALB: [sgrule(net.WEB_TIER_SG, 8080, net.ALB_SG), ("modify_target_group", {"id": net.TG, "healthCheckPath": "/healthz"}),
          ("deregister_target", {"target_group_id": net.TG, "instance_id": net.SHOP2}),
          ("register_target", {"target_group_id": net.TG, "instance_id": net.SHOP2, "port": 8080})],
    STATUS: [("instance_action", {"op": "stop", "instance_ids": [cmp_.ORD]}), settle(),
             ("instance_action", {"op": "start", "instance_ids": [cmp_.ORD]}), settle(),
             ("put_metric_alarm", {"name": cmp_.ALARM, "dimensions": {"InstanceId": cmp_.ORD}, "comparison": "GreaterThanOrEqualToThreshold",
                                   "thresholdValue": 1, "alarmActions": [cmp_.RECOVER]})],
    EBS: [("modify_volume", {"volume_id": cmp_.DATA_VOL, "size": 40}),
          ("ssm_run_command", {"instance_id": cmp_.REP, "command": "sudo growpart /dev/nvme1n1 1"}),
          ("ssm_run_command", {"instance_id": cmp_.REP, "command": "sudo xfs_growfs -d /data"})],
    SITE: [("put_public_access_block", {"bucket": iam.SITE, **PAB_OFF}), ("put_bucket_policy", {"bucket": iam.SITE, "policy": SITE_POLICY})],
    FEED: [("put_bucket_policy", {"bucket": iam.FEED, "policy": FEED_POLICY})],
    IAMD: [("simulate_principal_policy", {"principal": iam.DEV_USER, "action": "ec2:StartInstances", "resource": iam.DEV_INST}),
           ("update_iam_policy", {"name": "DevGuardrails", "patch": {"document": GUARDRAILS}})],
    LAMBDA: [("update_assume_role_policy", {"role": iam.FN_ROLE, "policy": LAMBDA_TRUST}),
             ("put_role_policy", {"role": iam.FN_ROLE, "name": "archive-write", "document": LAMBDA_PUT}),
             ("update_lambda_config", {"name": iam.FN, "memory": 512})],
}


@override_settings(CACHES=LOCMEM_CACHE)
class AwsLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        ae.get_state(sid, slug)
        return sid

    def settle(self, sid):
        entry = ae._load(sid)
        for inst in entry["state"]["instances"]:
            if inst.get("_transition"):
                inst["_transition"]["at"] = 0
        ae._save(sid, entry)
        ae.get_state(sid)

    def act(self, sid, action, payload=None, ok=True):
        res = ae.apply_action(sid, action, payload or {})
        if ok:
            self.assertTrue(res.get("ok"), f"{action} {payload} failed: {res}")
        return res

    def run_steps(self, sid, steps):
        for action, payload in steps:
            if action == "__settle__":
                self.settle(sid)
            else:
                self.act(sid, action, payload)

    def state(self, sid):
        return ae._load(sid)["state"]

    def done(self, sid, slug):
        return {t["id"]: t["done"] for t in ae.lab_task_results(sid, slug)}

    def valid(self, sid, slug):
        return ae.validate_aws_lab(sid, slug)

    # ── all labs ────────────────────────────────────────────────────────────
    def test_every_lab_registered_with_three_or_more_tasks(self):
        L.LABS._load()
        self.assertEqual(sorted(L.LABS.labs), sorted([*SLUGS, *PRACTICE]))
        for slug, lab in L.LABS.labs.items():
            self.assertGreaterEqual(len(lab["tasks"]), 3, slug)
            self.assertTrue(lab["constraints"], f"{slug} needs a collateral-damage constraint")
            self.assertTrue(lab["limitations"], f"{slug} must state its simplifications")
            self.assertTrue(slug.startswith(("aws-", "academy-aws-")))

    def test_untouched_fails_with_reason_and_last_task_not_done(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                ok, why = self.valid(sid, slug)
                self.assertFalse(ok)
                self.assertTrue(why and why != "NO_VALIDATION_SCRIPT", why)
                tasks = ae.lab_task_results(sid, slug)
                self.assertFalse(tasks[-1]["done"])
                self.assertTrue(all(t["detail"] for t in tasks if not t["done"]), "every open task explains what is missing")

    def test_documented_fix_passes_and_every_task_is_green(self):
        for slug in SLUGS:
            with self.subTest(slug):
                sid = self.start(slug)
                self.run_steps(sid, FIX[slug])
                ok, why = self.valid(sid, slug)
                self.assertTrue(ok, f"{slug}: {why}")
                self.assertTrue(all(self.done(sid, slug).values()))
                self.assertTrue(ae.get_state(sid)["lab"]["done"] == ae.get_state(sid)["lab"]["total"])

    def test_partial_fixes_do_not_pass(self):
        for slug in SLUGS:
            for cut in range(len(FIX[slug]) - 1):
                with self.subTest(slug=slug, applied=cut):
                    sid = self.start(slug)
                    self.run_steps(sid, FIX[slug][:cut])
                    self.assertFalse(self.valid(sid, slug)[0])

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in SLUGS:
            for other in SLUGS:
                if other == slug:
                    continue
                with self.subTest(slug=slug, other=other):
                    sid = self.start(slug)
                    for action, payload in FIX[other]:
                        if action != "__settle__":
                            ae.apply_action(sid, action, payload)  # most fail: the other lab's resources do not exist here
                    self.assertFalse(self.valid(sid, slug)[0])

    def test_provisioner_task_dispatch_names(self):
        for slug in SLUGS:
            sid = self.start(slug)
            tid = L.LABS.labs[slug]["tasks"][0][0]
            ok, why = ae.validate_aws_task(sid, slug, tid)
            self.assertIsInstance(ok, bool)
            self.assertFalse(ae.validate_aws_task(sid, slug, "nope")[0])

    def test_one_click_shortcuts_are_refused_in_graded_labs(self):
        sid = self.start(IAMD)
        for action, payload in [("tighten_policy", {"name": "DevGuardrails"}), ("fix_asg_scaling_policy", {"name": "web-asg"}),
                                ("trigger_budget_kill_switch", {}), ("migrate_user_to_irsa", {"name": "admin-user"}),
                                ("transition_generic_resource", {"service": "rds", "resource": "databases", "id": "x", "op": "reboot"})]:
            res = self.act(sid, action, payload, ok=False)
            self.assertFalse(res["ok"], action)
            self.assertIn("graded", res["error"])

    def test_legacy_summary_fields_cannot_overwrite_permissions(self):
        sid = self.start(SITE)
        res = self.act(sid, "update_bucket", {"name": iam.SITE, "patch": {"publicAccess": "Objects can be public"}}, ok=False)
        self.assertFalse(res["ok"])
        self.assertFalse(self.done(sid, SITE)["pab"])
        res = self.act(sid, "update_bucket", {"name": iam.SITE, "patch": {"bucketPolicy": '{"Statement": []}'}}, ok=False)
        self.assertFalse(res["ok"])

    # ── per-lab behaviour ───────────────────────────────────────────────────
    def test_nacl_first_match_wins_and_stateless_return(self):
        sid = self.start(NACL)
        # An extra allow for 443 at a higher rule number cannot beat the deny at rule 90.
        self.act(sid, "create_nacl_entry", {"acl_id": net.WEB_ACL, "rule": 95, "protocol": "6", "action": "allow", "cidr": "0.0.0.0/0", "from": 443, "to": 443})
        self.assertFalse(self.done(sid, NACL)["https"])
        self.act(sid, "delete_nacl_entry", {"acl_id": net.WEB_ACL, "rule": 90})
        self.assertTrue(self.done(sid, NACL)["https"])
        # Dropping the ephemeral return rule breaks it again: NACLs are stateless.
        self.act(sid, "delete_nacl_entry", {"acl_id": net.WEB_ACL, "rule": 100, "egress": True})
        self.assertFalse(self.done(sid, NACL)["https"])
        analysis = self.act(sid, "analyze_reachability", {"source": "internet", "destination": net.WEB, "port": 443})["analysis"]
        self.assertEqual(analysis["blockedBy"]["component"], "network-acl")

    def test_nacl_cannot_be_fixed_by_the_security_group_or_by_swapping_in_the_open_default_acl(self):
        sid = self.start(NACL)
        self.act(sid, "add_sg_rule", {"group_id": net.WEB_SG, "from_port": 22, "to_port": 22, "source": "0.0.0.0/0", "protocol": "TCP"})
        self.assertFalse(self.done(sid, NACL)["https"])
        sid = self.start(NACL)
        self.act(sid, "replace_nacl_association", {"acl_id": L.DEFAULT_ACL, "subnet_id": L.SUBNET_A})
        self.assertTrue(self.done(sid, NACL)["https"])  # the traffic flows, but the hardening is gone
        ok, why = self.valid(sid, NACL)
        self.assertFalse(ok)

    def test_nacl_world_wide_ssh_fails_the_lab(self):
        sid = self.start(NACL)
        self.run_steps(sid, FIX[NACL][:2])
        self.act(sid, "create_nacl_entry", {"acl_id": net.WEB_ACL, "rule": 125, "protocol": "6", "action": "allow", "cidr": "0.0.0.0/0", "from": 22, "to": 22})
        self.act(sid, "add_sg_rule", {"group_id": net.WEB_SG, "from_port": 22, "to_port": 22, "source": "0.0.0.0/0", "protocol": "TCP"})
        self.assertFalse(self.valid(sid, NACL)[0])

    def test_nat_in_private_subnet_does_not_give_egress_and_igw_route_fails_privacy(self):
        sid = self.start(NAT)
        self.act(sid, "create_route", {"rtb_id": net.PRIV_RTB, "dest": "0.0.0.0/0", "target": net.BAD_NAT})
        t = self.done(sid, NAT)
        self.assertFalse(t["route"])
        self.assertFalse(t["egress"])
        sid = self.start(NAT)  # the shortcut: route the private subnet at the internet gateway
        self.act(sid, "create_route", {"rtb_id": net.PRIV_RTB, "dest": "0.0.0.0/0", "target": L.IGW})
        self.assertFalse(self.done(sid, NAT)["egress"])
        self.assertFalse(self.valid(sid, NAT)[0])

    def test_nat_route_to_missing_target_is_rejected(self):
        sid = self.start(NAT)
        res = self.act(sid, "create_route", {"rtb_id": net.PRIV_RTB, "dest": "0.0.0.0/0", "target": "nat-doesnotexist"}, ok=False)
        self.assertFalse(res["ok"])

    def test_rds_each_fault_matters_and_world_open_rule_fails(self):
        sid = self.start(RDS)
        self.act(sid, "modify_rds", {"id": net.DB_ID, "patch": {"vpcSecurityGroups": [net.DB_SG]}})
        self.assertTrue(self.done(sid, RDS)["db-sg"])
        self.assertFalse(self.done(sid, RDS)["connect"])
        sid = self.start(RDS)
        self.run_steps(sid, [FIX[RDS][1]])  # the SG rule alone does not help while the DB uses the default SG
        self.assertFalse(self.done(sid, RDS)["connect"])
        sid = self.start(RDS)
        self.run_steps(sid, [FIX[RDS][0], sgrule(net.DB_SG, 5432, "0.0.0.0/0")])
        self.assertFalse(self.valid(sid, RDS)[0])  # connects, but a world-open database rule violates the constraint

    def test_rds_cannot_be_made_public_to_pass(self):
        sid = self.start(RDS)
        self.act(sid, "modify_rds", {"id": net.DB_ID, "patch": {"vpcSecurityGroups": [net.DB_SG], "publiclyAccessible": True}})
        self.act(sid, *FIX[RDS][1])
        self.assertFalse(self.done(sid, RDS)["connect"])
        self.assertFalse(self.act(sid, "modify_rds", {"id": net.DB_ID, "patch": {"status": "available"}}, ok=False)["ok"])

    def test_alb_reason_changes_with_each_fix(self):
        sid = self.start(ALB)
        reasons = lambda: {t["id"]: t["healthReason"] for t in ae.get_state(sid)["state"]["targetGroups"][0]["targets"]}  # noqa: E731
        self.assertEqual(reasons(), {net.SHOP1: "Target.Timeout", net.SHOP2: "Target.FailedHealthChecks"})  # SG blocks one; nothing listens on 80
        self.run_steps(sid, [FIX[ALB][0]])
        self.assertEqual(reasons()[net.SHOP1], "Target.ResponseCodeMismatch")
        self.assertEqual(reasons()[net.SHOP2], "Target.FailedHealthChecks")  # nothing listens on port 80
        self.run_steps(sid, [FIX[ALB][1]])
        self.assertEqual(reasons()[net.SHOP1], "")
        self.assertFalse(self.valid(sid, ALB)[0])
        self.run_steps(sid, FIX[ALB][2:])
        self.assertTrue(self.valid(sid, ALB)[0])

    def test_alb_widening_the_matcher_or_the_sg_is_not_a_fix(self):
        sid = self.start(ALB)
        self.run_steps(sid, [sgrule(net.WEB_TIER_SG, 8080, net.ALB_SG), ("modify_target_group", {"id": net.TG, "matcher": "200-499"}),
                             FIX[ALB][2], FIX[ALB][3]])
        self.assertFalse(self.valid(sid, ALB)[0])
        sid = self.start(ALB)
        self.run_steps(sid, [sgrule(net.WEB_TIER_SG, 8080, "0.0.0.0/0"), FIX[ALB][1], FIX[ALB][2], FIX[ALB][3]])
        self.assertFalse(self.valid(sid, ALB)[0])

    def test_status_reboot_does_not_clear_a_system_impairment_stop_start_does(self):
        sid = self.start(STATUS)
        self.act(sid, "instance_action", {"op": "reboot", "instance_ids": [cmp_.ORD]})
        self.settle(sid)
        inst = m.instance(self.state(sid), cmp_.ORD)
        self.assertEqual((inst["state"], inst["statusChecks"], inst["hostId"]), ("running", "1/2", cmp_.ORIG_HOST))
        self.assertFalse(self.done(sid, STATUS)["recover"])
        self.run_steps(sid, FIX[STATUS][:4])
        inst = m.instance(self.state(sid), cmp_.ORD)
        self.assertEqual((inst["state"], inst["statusChecks"]), ("running", "2/2"))
        self.assertNotEqual(inst["hostId"], cmp_.ORIG_HOST)
        self.assertTrue(self.done(sid, STATUS)["recover"])

    def test_status_start_and_stop_are_idempotent_for_the_console_bridge(self):
        # One click sends both `instance_action` and `bridge_power`: the second must not fail or restart the transition.
        sid = self.start(STATUS)
        for op, interim in (("stop", "stopping"), ("start", "pending")):
            for _ in range(2):
                self.act(sid, "instance_action", {"op": op, "instance_ids": [cmp_.ORD]})
                self.assertEqual(m.instance(self.state(sid), cmp_.ORD)["state"], interim)
            self.settle(sid)
        host = m.instance(self.state(sid), cmp_.ORD)["hostId"]
        self.act(sid, "instance_action", {"op": "start", "instance_ids": [cmp_.ORD]})  # already running: no-op
        inst = m.instance(self.state(sid), cmp_.ORD)
        self.assertEqual((inst["state"], inst["hostId"]), ("running", host))

    def test_status_alarm_states_follow_the_metric(self):
        sid = self.start(STATUS)
        alarm = lambda: next(a for a in ae.get_state(sid)["state"]["cwAlarms"] if a["name"] == cmp_.ALARM)  # noqa: E731
        self.assertEqual(alarm()["state"], "INSUFFICIENT_DATA")  # wrong InstanceId: it can never fire
        self.act(sid, "put_metric_alarm", {"name": cmp_.ALARM, "dimensions": {"InstanceId": cmp_.ORD}})
        self.assertEqual(alarm()["state"], "OK")  # still a threshold of > 1 on a 0/1 metric: cannot fire even on a failing host
        self.assertFalse(self.done(sid, STATUS)["alarm-action"])
        self.act(sid, "put_metric_alarm", {"name": cmp_.ALARM, "comparison": "GreaterThanOrEqualToThreshold", "thresholdValue": 1})
        self.assertEqual(alarm()["state"], "ALARM")  # now it fires for the impaired instance
        self.assertFalse(self.done(sid, STATUS)["alarm-action"])  # but nothing recovers it yet
        self.act(sid, "put_metric_alarm", {"name": cmp_.ALARM, "alarmActions": [cmp_.RECOVER]})
        self.assertTrue(self.done(sid, STATUS)["alarm-action"])
        self.assertFalse(self.done(sid, STATUS)["alarm-ok"])

    def test_status_alarm_rejects_bad_input_and_terminating_fails_the_lab(self):
        sid = self.start(STATUS)
        self.assertFalse(self.act(sid, "put_metric_alarm", {"name": cmp_.ALARM, "alarmActions": ["arn:aws:nonsense"]}, ok=False)["ok"])
        self.assertFalse(self.act(sid, "put_metric_alarm", {"name": cmp_.ALARM, "comparison": "Bigger"}, ok=False)["ok"])
        self.run_steps(sid, FIX[STATUS])
        self.assertTrue(self.valid(sid, STATUS)[0])
        self.act(sid, "instance_action", {"op": "stop", "instance_ids": [cmp_.WRK]})
        self.settle(sid)
        self.assertFalse(self.valid(sid, STATUS)[0])  # collateral damage: the worker was stopped

    def test_ebs_rules_from_the_aws_docs(self):
        sid = self.start(EBS)
        small = self.act(sid, "modify_volume", {"volume_id": cmp_.DATA_VOL, "size": 10}, ok=False)
        self.assertIn("smaller", small["error"])
        self.act(sid, "modify_volume", {"volume_id": cmp_.DATA_VOL, "size": 30})
        again = self.act(sid, "modify_volume", {"volume_id": cmp_.DATA_VOL, "size": 40}, ok=False)
        self.assertIn("VolumeModificationRateExceeded", again["error"])
        entry = ae._load(sid)
        m.find(entry["state"]["volumes"], "id", cmp_.DATA_VOL)["modifiedEpoch"] = time.time() - 7 * 3600
        ae._save(sid, entry)
        self.act(sid, "modify_volume", {"volume_id": cmp_.DATA_VOL, "size": 40})
        self.assertTrue(self.done(sid, EBS)["volume"])

    def test_ebs_filesystem_steps_depend_on_each_other(self):
        sid = self.start(EBS)
        run = lambda cmd: self.act(sid, "ssm_run_command", {"instance_id": cmp_.REP, "command": cmd})  # noqa: E731
        self.assertIn("97%", run("df -h")["output"])
        self.assertEqual(run("growpart /dev/nvme1n1 1")["responseCode"], 1)  # NOCHANGE: the disk has not grown yet
        self.assertEqual(run("resize2fs /dev/nvme1n1p1")["responseCode"], 1)  # wrong tool for an XFS filesystem
        self.act(sid, "modify_volume", {"volume_id": cmp_.DATA_VOL, "size": 40})
        self.assertIn("40G", run("lsblk")["output"])
        self.assertFalse(self.done(sid, EBS)["partition"])
        run("xfs_growfs -d /data")  # before growpart: nothing to grow
        self.assertFalse(self.done(sid, EBS)["filesystem"])
        self.assertEqual(run("growpart /dev/nvme1n1 1")["responseCode"], 0)
        self.assertTrue(self.done(sid, EBS)["partition"])
        self.assertFalse(self.done(sid, EBS)["filesystem"])
        run("sudo xfs_growfs -d /data")
        self.assertTrue(self.valid(sid, EBS)[0])
        self.assertIn("48%", run("df -h")["output"])

    def test_ebs_replacing_the_volume_or_detaching_fails(self):
        sid = self.start(EBS)
        self.run_steps(sid, FIX[EBS])
        self.act(sid, "detach_volume", {"volume_id": cmp_.DATA_VOL})
        self.assertFalse(self.valid(sid, EBS)[0])

    def test_ebs_attach_rejects_other_azs_and_ssm_needs_a_role(self):
        sid = self.start(EBS)
        res = self.act(sid, "attach_volume", {"volume_id": cmp_.OTHER_VOL, "instance_id": cmp_.REP, "device": "/dev/sdg"}, ok=False)
        self.assertIn("ZoneMismatch", res["error"])
        entry = ae._load(sid)
        m.instance(entry["state"], cmp_.REP)["iamRole"] = ""
        ae._save(sid, entry)
        res = self.act(sid, "ssm_run_command", {"instance_id": cmp_.REP, "command": "df -h"}, ok=False)
        self.assertIn("not managed by Systems Manager", res["error"])

    def test_site_policy_needs_pab_off_first(self):
        sid = self.start(SITE)
        res = self.act(sid, "put_bucket_policy", {"bucket": iam.SITE, "policy": SITE_POLICY}, ok=False)
        self.assertIn("BlockPublicPolicy", res["error"])
        self.act(sid, "put_public_access_block", {"bucket": iam.SITE, **PAB_OFF})
        self.assertTrue(self.done(sid, SITE)["pab"])
        self.assertFalse(self.done(sid, SITE)["policy"])  # the existing policy only covers assets/*
        self.act(sid, "put_bucket_policy", {"bucket": iam.SITE, "policy": SITE_POLICY})
        self.assertTrue(self.valid(sid, SITE)[0])

    def test_site_overly_broad_policy_fails_least_privilege(self):
        sid = self.start(SITE)
        self.act(sid, "put_public_access_block", {"bucket": iam.SITE, **PAB_OFF})
        broad = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": "*", "Action": ["s3:GetObject", "s3:ListBucket"],
                                                          "Resource": [f"arn:aws:s3:::{iam.SITE}", f"arn:aws:s3:::{iam.SITE}/*"]}]}
        self.act(sid, "put_bucket_policy", {"bucket": iam.SITE, "policy": broad})
        self.assertTrue(self.done(sid, SITE)["policy"])
        self.assertFalse(self.done(sid, SITE)["least-privilege"])
        self.assertFalse(self.valid(sid, SITE)[0])

    def test_site_opening_the_exports_bucket_fails_the_lab(self):
        sid = self.start(SITE)
        self.run_steps(sid, FIX[SITE])
        self.act(sid, "put_public_access_block", {"bucket": iam.EXPORTS, **PAB_OFF})
        self.assertFalse(self.valid(sid, SITE)[0])

    def test_site_access_tester_explains_the_decision(self):
        sid = self.start(SITE)
        res = self.act(sid, "simulate_s3_access", {"bucket": iam.SITE, "principal": "anonymous", "action": "GetObject", "key": "assets/app.css"})["result"]
        self.assertFalse(res["allowed"])
        self.assertIn("RestrictPublicBuckets", res["reasons"][0])

    def test_feed_each_defect_is_independent(self):
        sid = self.start(FEED)
        fixed_get = {**FEED_POLICY, "Statement": [FEED_POLICY["Statement"][0], FEED_POLICY["Statement"][1],
                                                  {**FEED_POLICY["Statement"][2], "Resource": f"arn:aws:s3:::{iam.FEED}/*"}]}
        self.act(sid, "put_bucket_policy", {"bucket": iam.FEED, "policy": fixed_get})
        t = self.done(sid, FEED)
        self.assertTrue(t["get"])
        self.assertFalse(t["list"])  # ListBucket needs the bucket ARN, not .../*
        self.act(sid, "put_bucket_policy", {"bucket": iam.FEED, "policy": FEED_POLICY})
        self.assertTrue(self.valid(sid, FEED)[0])

    def test_feed_whole_account_or_public_grants_fail(self):
        sid = self.start(FEED)
        wide = {"Version": "2012-10-17", "Statement": [FEED_POLICY["Statement"][0], {
            "Effect": "Allow", "Principal": {"AWS": "arn:aws:iam::210987654321:root"}, "Action": "s3:*",
            "Resource": [f"arn:aws:s3:::{iam.FEED}", f"arn:aws:s3:::{iam.FEED}/*"]}]}
        self.act(sid, "put_bucket_policy", {"bucket": iam.FEED, "policy": wide})
        self.assertTrue(self.done(sid, FEED)["get"])
        self.assertFalse(self.done(sid, FEED)["scoped"])
        sid = self.start(FEED)
        self.act(sid, "put_bucket_policy", {"bucket": iam.FEED, "policy": {"Version": "2012-10-17", "Statement": [{
            "Effect": "Allow", "Principal": "*", "Action": "s3:*", "Resource": f"arn:aws:s3:::{iam.FEED}/*"}]}}, ok=False)
        self.assertFalse(self.valid(sid, FEED)[0])

    def test_feed_removing_the_tls_deny_fails_the_lab(self):
        sid = self.start(FEED)
        no_tls = {**FEED_POLICY, "Statement": FEED_POLICY["Statement"][1:]}
        self.act(sid, "put_bucket_policy", {"bucket": iam.FEED, "policy": no_tls})
        self.assertTrue(self.done(sid, FEED)["scoped"])
        self.assertFalse(self.valid(sid, FEED)[0])

    def test_feed_policy_validation_matches_s3(self):
        sid = self.start(FEED)
        self.assertIn("not valid JSON", self.act(sid, "put_bucket_policy", {"bucket": iam.FEED, "policy": "{nope"}, ok=False)["error"])
        no_principal = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{iam.FEED}/*"}]}
        self.assertIn("Principal", self.act(sid, "put_bucket_policy", {"bucket": iam.FEED, "policy": no_principal}, ok=False)["error"])
        other = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": "*", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::other/*"}]}
        self.assertIn("Resource", self.act(sid, "put_bucket_policy", {"bucket": iam.FEED, "policy": other}, ok=False)["error"])

    def test_iam_explicit_deny_beats_every_allow(self):
        sid = self.start(IAMD)
        self.act(sid, "attach_user_policy", {"name": iam.DEV_USER, "policy": "AdministratorAccess"})
        self.assertFalse(self.done(sid, IAMD)["dev-start"])  # an explicit deny cannot be out-allowed
        self.act(sid, "update_iam_policy", {"name": "DevGuardrails", "patch": {"document": GUARDRAILS}})
        self.assertTrue(self.done(sid, IAMD)["dev-start"])
        self.assertFalse(self.valid(sid, IAMD)[0])  # AdministratorAccess granted to get around the deny violates the constraint

    def test_iam_detaching_the_guardrail_unprotects_production(self):
        sid = self.start(IAMD)
        self.act(sid, "detach_group_policy", {"name": "Developers", "policy": "DevGuardrails"})
        self.assertTrue(self.done(sid, IAMD)["dev-start"])
        self.assertFalse(self.done(sid, IAMD)["prod-protected"])
        self.assertFalse(self.valid(sid, IAMD)[0])

    def test_iam_simulator_reports_the_denying_statement_and_rejects_bad_policy_json(self):
        sid = self.start(IAMD)
        res = self.act(sid, "simulate_principal_policy", {"principal": iam.DEV_USER, "action": "ec2:StartInstances", "resource": "batch-dev-01"})
        self.assertEqual(res["result"]["decision"], "explicitDeny")
        self.assertEqual(res["result"]["matched"][0]["statement"], "DenyInstanceStateChanges")
        self.assertTrue(self.done(sid, IAMD)["simulate"])
        bad = self.act(sid, "update_iam_policy", {"name": "DevGuardrails", "patch": {"document": "not json"}}, ok=False)
        self.assertIn("MalformedPolicyDocument", bad["error"])

    def test_lambda_errors_surface_in_the_order_aws_would_raise_them(self):
        sid = self.start(LAMBDA)
        run = lambda: self.act(sid, "invoke_lambda", {"name": iam.FN})["result"]  # noqa: E731
        self.assertIn("cannot be assumed", run()["message"])
        self.act(sid, "update_assume_role_policy", {"role": iam.FN_ROLE, "policy": LAMBDA_TRUST})
        self.assertIn("AccessDenied", run()["message"])
        self.act(sid, "put_role_policy", {"role": iam.FN_ROLE, "name": "archive-write", "document": LAMBDA_PUT})
        self.assertIn("timed out after 3.00 seconds", run()["message"])
        self.act(sid, "update_lambda_config", {"name": iam.FN, "timeout": 10})
        self.assertEqual(run()["status"], "ok")
        self.assertTrue(self.valid(sid, LAMBDA)[0])

    def test_lambda_limits_and_overprivilege(self):
        sid = self.start(LAMBDA)
        self.assertIn("between 1 and 900", self.act(sid, "update_lambda_config", {"name": iam.FN, "timeout": 901}, ok=False)["error"])
        self.assertIn("128 and 10240", self.act(sid, "update_lambda_config", {"name": iam.FN, "memory": 64}, ok=False)["error"])
        self.run_steps(sid, FIX[LAMBDA])
        self.assertTrue(self.valid(sid, LAMBDA)[0])
        self.act(sid, "attach_role_policy", {"role": iam.FN_ROLE, "policy": "AdministratorAccess"})
        self.assertFalse(self.valid(sid, LAMBDA)[0])

    def test_lambda_generic_edit_cannot_force_status(self):
        sid = self.start(LAMBDA)
        res = self.act(sid, "update_generic_resource", {"service": "lambda", "resource": "functions", "id": "fn-0a1b2c3d4e5f6071",
                                                         "patch": {"sim": {"cpuSeconds": 0}}}, ok=False)
        self.assertFalse(res["ok"])

    def test_more_shortcuts_that_must_not_pass(self):
        # retagging the production instance as dev removes the very protection the lab is about
        sid = self.start(IAMD)
        self.run_steps(sid, FIX[IAMD])
        self.act(sid, "set_tags", {"instance_id": iam.PROD_INST, "tags": {"Environment": "dev"}})
        self.assertFalse(self.done(sid, IAMD)["prod-protected"])
        self.assertFalse(self.valid(sid, IAMD)[0])
        # deleting the guardrail policy outright
        sid = self.start(IAMD)
        self.act(sid, "delete_iam_policy", {"name": "DevGuardrails"})
        self.assertFalse(self.valid(sid, IAMD)[0])
        # giving the private subnet the public route table removes the privacy the NAT lab requires
        sid = self.start(NAT)
        self.run_steps(sid, FIX[NAT])
        self.assertTrue(self.valid(sid, NAT)[0])
        self.act(sid, "associate_route_table", {"rtb_id": L.MAIN_RTB, "subnet_id": net.PRIV_SUBNET})
        self.assertFalse(self.valid(sid, NAT)[0])
        # a 2xx range as success codes is acceptable; a range reaching 3xx/4xx is not
        sid = self.start(ALB)
        self.run_steps(sid, FIX[ALB])
        self.act(sid, "modify_target_group", {"id": net.TG, "matcher": "200-299"})
        self.assertTrue(self.valid(sid, ALB)[0])
        self.act(sid, "modify_target_group", {"id": net.TG, "matcher": "200-399"})
        self.assertFalse(self.valid(sid, ALB)[0])

    def test_oversized_policies_and_commands_are_rejected(self):
        sid = self.start(SITE)
        self.act(sid, "put_public_access_block", {"bucket": iam.SITE, **PAB_OFF})
        big = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": "*", "Action": "s3:GetObject",
                                                        "Resource": [f"arn:aws:s3:::{iam.SITE}/k{i}" for i in range(2000)]}]}
        self.assertIn("20 KB", self.act(sid, "put_bucket_policy", {"bucket": iam.SITE, "policy": big}, ok=False)["error"])
        sid = self.start(EBS)
        self.assertIn("too long", self.act(sid, "ssm_run_command", {"instance_id": cmp_.REP, "command": "x" * 2001}, ok=False)["error"])

    # ── the console can actually do what the fix needs ──────────────────────
    def test_every_fix_action_has_a_frontend_caller(self):
        text = "\n".join(p.read_text(errors="ignore") for p in FRONTEND.rglob("*") if p.suffix in (".js", ".jsx") and "test" not in p.name)
        actions = {a for steps in FIX.values() for a, _ in steps if a != "__settle__"}
        missing = sorted(a for a in actions if not re.search(rf"['\"`]{a}['\"`]", text))
        self.assertEqual(missing, [], "engine actions a lab fix uses must be reachable from the console UI")
