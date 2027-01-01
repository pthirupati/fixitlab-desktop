"""Dependency and precondition refusals, call by call, as AWS makes them: in the CLI and in the console engine."""
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.labs.provisioner.simulation.rhel_shell import RHELShell
from apps.vmware_sim import aws_engine

VPC, SUBNET = "vpc-0a1b2c3d4e5f67890", "subnet-0a1b2c3d4e5f10001"


class Base(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        aws_engine.get_state(self.sid)
        aws_engine.apply_action(self.sid, "login", {})
        self.shell = RHELShell(hostname="rhel-app01")
        self.shell.state.session_id = self.sid

    def act(self, action, **payload):
        return aws_engine.apply_action(self.sid, action, payload)

    def state(self):
        return aws_engine.get_state(self.sid)["state"]

    def cli(self, line):
        return self.shell.run(line)

    def table(self, rows):
        for line, expected in rows:
            out = self.cli(line)
            if expected:
                self.assertIn(expected, out, line)
            else:
                self.assertNotIn("error", out.lower(), line)


class CliTableTests(Base):
    def test_iam(self):
        arn = "arn:aws:iam::aws:policy/ReadOnlyAccess"
        self.table([
            ("aws iam create-role --role-name r1 --assume-role-policy-document "
             "'{\"Statement\":[{\"Principal\":{\"Service\":\"ec2.amazonaws.com\"}}]}'", ""),
            (f"aws iam attach-role-policy --role-name r1 --policy-arn {arn}", ""),
            ("aws iam delete-role --role-name r1", "(DeleteConflict) when calling the DeleteRole operation: "
             "Cannot delete entity, must detach all policies first."),
            (f"aws iam detach-role-policy --role-name r1 --policy-arn {arn}", ""),
            ("aws iam delete-role --role-name r1", ""),
            ("aws iam delete-role --role-name r1", "NoSuchEntity"),
            ("aws iam delete-group --group-name ReadOnly", "must remove users from group first"),
            ("aws iam remove-user-from-group --user-name readonly-user --group-name ReadOnly", ""),
            ("aws iam delete-group --group-name ReadOnly", "must detach all policies first"),
            ("aws iam create-policy --policy-name p1 --policy-document '{\"Version\":\"2012-10-17\",\"Statement\":[]}'", ""),
            ("aws iam attach-group-policy --group-name ReadOnly --policy-arn arn:aws:iam::123456789012:policy/p1", ""),
            ("aws iam delete-policy --policy-arn arn:aws:iam::123456789012:policy/p1",
             "Cannot delete a policy attached to entities."),
            ("aws iam detach-group-policy --group-name ReadOnly --policy-arn arn:aws:iam::123456789012:policy/p1", ""),
            ("aws iam delete-policy --policy-arn arn:aws:iam::123456789012:policy/p1", ""),
            ("aws iam delete-login-profile --user-name readonly-user", ""),
            ("aws iam delete-login-profile --user-name readonly-user", "Login Profile for User readonly-user cannot be found"),
        ])

    def test_s3(self):
        self.table([
            ("aws s3 mb s3://conf-bucket-77", ""),
            ("aws s3api put-bucket-versioning --bucket conf-bucket-77 --versioning-configuration Status=Enabled", ""),
            ("echo hi > a.txt", ""),
            ("aws s3 cp a.txt s3://conf-bucket-77/a.txt", ""),
            ("aws s3 rb s3://conf-bucket-77", "BucketNotEmpty"),
            ("aws s3 rb s3://conf-bucket-77 --force", "You must delete all versions in the bucket."),
            ("aws s3api delete-bucket --bucket conf-bucket-77", "BucketNotEmpty"),
        ])

    def test_ec2(self):
        sg = self.act("create_security_group", name="app", vpc_id=VPC)["group_id"]
        other = self.act("create_security_group", name="db", vpc_id=VPC)["group_id"]
        self.assertTrue(self.act("add_sg_rule", group_id=other, from_port=5432, to_port=5432, source=sg)["ok"])
        rtb = self.act("create_route_table", vpc_id=VPC)["rtb_id"]
        self.assertTrue(self.act("associate_route_table", rtb_id=rtb, subnet_id=SUBNET)["ok"])
        self.table([
            (f"aws ec2 delete-security-group --group-id {sg}", "DependencyViolation"),
            ("aws ec2 delete-security-group --group-id sg-0a1b2c3default03", "CannotDelete"),
            (f"aws ec2 delete-security-group --group-id {other}", ""),
            (f"aws ec2 delete-security-group --group-id {sg}", ""),
            (f"aws ec2 delete-route-table --route-table-id {rtb}", "has dependencies and cannot be deleted"),
            ("aws ec2 delete-key-pair --key-name never-created", ""),
        ])

    def test_vpc_with_its_own_security_group(self):
        vpc = self.act("create_vpc", cidr="10.44.0.0/16")["vpc_id"]
        sg = self.act("create_security_group", name="app", vpc_id=vpc)["group_id"]
        self.table([
            (f"aws ec2 delete-vpc --vpc-id {vpc}", "DependencyViolation"),
            (f"aws ec2 delete-security-group --group-id {sg}", ""),
            (f"aws ec2 delete-vpc --vpc-id {vpc}", ""),
        ])

    def test_elb_asg_rds(self):
        self.table([
            ("aws elbv2 delete-target-group --target-group-arn tg-lab001", "ResourceInUse"),
            ("aws autoscaling delete-auto-scaling-group --auto-scaling-group-name web-asg", "ResourceInUse"),
            ("aws autoscaling delete-auto-scaling-group --auto-scaling-group-name web-asg --force-delete", ""),
            ("aws rds modify-db-instance --db-instance-identifier my-lab-db --deletion-protection", ""),
            ("aws rds delete-db-instance --db-instance-identifier my-lab-db --skip-final-snapshot",
             "Cannot delete protected DB Instance"),
            ("aws rds modify-db-instance --db-instance-identifier my-lab-db --no-deletion-protection", ""),
            ("aws rds delete-db-instance --db-instance-identifier my-lab-db", "FinalDBSnapshotIdentifier is required"),
            ("aws rds delete-db-instance --db-instance-identifier my-lab-db --skip-final-snapshot", ""),
        ])


class ConsoleEngineTests(Base):
    def refused(self, code, action, **payload):
        res = self.act(action, **payload)
        self.assertFalse(res["ok"], (action, res))
        self.assertIn(code, res["error"])

    def test_the_console_engine_makes_the_same_refusals(self):
        state = self.state()
        root = next(v for v in state["volumes"] if v.get("attachedTo"))
        other = next(i for i in state["instances"] if i["id"] != root["attachedTo"])
        self.refused("VolumeInUse", "attach_volume", volume_id=root["id"], instance_id=other["id"])
        spare = self.act("create_volume", az="us-east-1a", size=8)["volume_id"]
        self.refused("IncorrectState", "detach_volume", volume_id=spare, api=True)
        ami = self.act("create_image", instance_id=other["id"], name="held")
        snap = next(a for a in self.state()["amis"] if a["name"] == "held")["snapshotIds"]
        self.assertTrue(ami["ok"] and snap)
        self.refused("InvalidSnapshot.InUse", "delete_snapshot", snapshot_id=snap[0])
        self.refused("Gateway.NotAttached", "detach_internet_gateway",
                     igw_id=self.act("create_internet_gateway")["igw_id"])

    def test_the_console_deleting_a_policy_detaches_it(self):
        self.assertTrue(self.act("create_iam_policy", name="p2")["ok"])
        self.assertTrue(self.act("attach_group_policy", name="ReadOnly", policy="p2")["ok"])
        self.assertTrue(self.act("delete_iam_policy", name="p2")["ok"])
        group = next(g for g in self.state()["iamGroups"] if g["name"] == "ReadOnly")
        self.assertNotIn("p2", group["policies"])
