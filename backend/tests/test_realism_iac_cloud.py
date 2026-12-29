"""Consequence probes for the Terraform terminal and the OpenStack / AWS consoles."""
import uuid

from django.test import TestCase

from apps.labs.provisioner.simulation.unified_sim import UnifiedSimulationEngine
from apps.vmware_sim import aws_engine, openstack_engine


class TerraformTerminal(TestCase):
    def setUp(self):
        self.engine = UnifiedSimulationEngine(scenario_slug="", simulation_type="terraform")
        self.engine.shell.state.session_id = str(uuid.uuid4())

    def out(self, line):
        return str(self.engine._handle_shell(line))  # noqa: SLF001

    def test_files_are_on_disk_and_edits_reach_the_plan(self):
        self.assertIn("main.tf", self.out("ls"))
        self.out("terraform init")
        self.out("""echo 'resource "aws_s3_bucket" "probe" { bucket = "realism-probe" }' >> main.tf""")
        self.assertIn("aws_s3_bucket.probe", self.out("terraform plan"))
        self.out("terraform apply -auto-approve")
        self.assertIn("aws_s3_bucket.probe", self.out("terraform state list"))
        self.assertIn("realism-probe", self.out("terraform state show aws_s3_bucket.probe"))

    def test_unsupported_command_says_so(self):
        self.assertIn("not supported", self.out("terraform workspace new prod"))
        self.assertNotEqual(self.engine.shell.state.last_exit_code, 0)


class OpenStackConsole(TestCase):
    def test_deleting_an_instance_frees_its_volume_and_floating_ip(self):
        sid = str(uuid.uuid4())

        def act(action, **payload):
            return openstack_engine.apply_action(sid, action, payload)

        def state():
            return openstack_engine.get_state(sid, "")["state"]

        self.assertTrue(act("login")["ok"])
        instance = state()["instances"][0]
        volume = state()["volumes"][0]
        if volume.get("status") == "in-use":
            act("detach_volume", volume_id=volume["id"])
        self.assertTrue(act("attach_volume", volume_id=volume["id"], instance_id=instance["id"])["ok"])
        address = act("allocate_floating_ip")["floating_ip"]["address"]
        self.assertTrue(act("associate_floating_ip", address=address, instance_id=instance["id"])["ok"])
        self.assertTrue(act("delete_instance", instance_id=instance["id"])["ok"])
        after = state()
        self.assertEqual(next(v for v in after["volumes"] if v["id"] == volume["id"])["status"], "available")
        self.assertIsNone(next(f for f in after["floating_ips"] if f["address"] == address)["instance"])


class AwsConsole(TestCase):
    def test_a_terminated_instance_stays_terminated_and_releases_its_resources(self):
        sid = str(uuid.uuid4())

        def act(action, **payload):
            return aws_engine.apply_action(sid, action, payload)

        def state():
            return aws_engine.get_state(sid, "")["state"]

        aws_engine.get_state(sid, "")
        act("login")
        instance = state()["instances"][0]
        iid = instance["id"]
        eip = act("allocate_eip")
        self.assertTrue(eip["ok"], eip)
        alloc = state()["elasticIps"][-1]["allocationId"]
        self.assertTrue(act("associate_eip", allocation_id=alloc, instance_id=iid)["ok"])
        self.assertTrue(act("terminate_instance", instance_id=iid)["ok"])
        from unittest import mock
        import time
        later = time.time() + 3600
        with mock.patch.object(aws_engine, "_now", return_value=later):
            after = state()
            self.assertFalse(act("start_instance", instance_id=iid)["ok"])
            self.assertFalse(act("stop_instance", instance_id=iid)["ok"])
        self.assertEqual(next(i for i in after["instances"] if i["id"] == iid)["state"], "terminated")
        self.assertIsNone(next(e for e in after["elasticIps"] if e["allocationId"] == alloc)["associationId"])
        self.assertEqual([v for v in after["volumes"] if v.get("attachedTo") == iid], [])


class BareMetalSel(TestCase):
    def test_the_event_log_records_power_and_boot(self):
        engine = UnifiedSimulationEngine(scenario_slug="", simulation_type="baremetal")
        engine.shell.state.session_id = str(uuid.uuid4())

        def out(line):
            return str(engine._handle_shell(line))  # noqa: SLF001

        self.assertIn("System Boot", out("ipmitool sel list"))
        out("ipmitool chassis power cycle")
        self.assertIn("Power cycle", out("ipmitool sel list"))
        out("reboot")
        self.assertIn("Restart initiated by OS", out("ipmitool sel elist"))
        out("ipmitool sel clear")
        listed = out("ipmitool sel list")
        self.assertIn("Log area reset/cleared", listed)
        self.assertNotIn("Power cycle", listed)
        self.assertIn("not supported", out("ipmitool frobnicate"))


class AwsCliPolicies(TestCase):
    def test_a_customer_policy_keeps_the_account_arn(self):
        engine = UnifiedSimulationEngine(scenario_slug="", simulation_type="aws")
        engine.shell.state.session_id = str(uuid.uuid4())

        def out(line):
            return str(engine._handle_shell(line))  # noqa: SLF001

        sid = engine.shell.state.session_id
        aws_engine.get_state(sid, "")
        aws_engine.apply_action(sid, "login", {})
        aws_engine.apply_action(sid, "create_iam_user", {"name": "probe"})
        aws_engine.apply_action(sid, "create_iam_policy", {"name": "probe-policy"})
        aws_engine.apply_action(sid, "attach_user_policy", {"name": "probe", "policy": "probe-policy"})
        aws_engine.apply_action(sid, "attach_user_policy", {"name": "probe", "policy": "ReadOnlyAccess"})
        listed = out("aws iam list-attached-user-policies --user-name probe")
        self.assertRegex(listed, r"arn:aws:iam::\d{12}:policy/probe-policy")
        self.assertIn("arn:aws:iam::aws:policy/ReadOnlyAccess", listed)
