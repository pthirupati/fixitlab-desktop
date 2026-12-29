"""Behaviour closed after comparing the other simulators with upstream projects (docs/SIMULATION-REFERENCES.md)."""
import json
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings

from apps.vmware_sim import azure_engine as ae
from apps.vmware_sim import datacenter_engine as dc
from apps.vmware_sim import engine as vmw
from apps.vmware_sim import gcp_engine as ge
from apps.vmware_sim import netlab_engine as ne
from apps.vmware_sim import terraform_cli as tcli
from apps.vmware_sim import terraform_labs as tl

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "sim-gaps-other"}}

CHECKS = """variable "replicas" {
  default = 1
}

check "redundancy" {
  assert {
    condition     = var.replicas > 1
    error_message = "Run at least two replicas, not ${var.replicas}."
  }
}
"""

FUNCS = """locals {
  cfg = yamldecode("name: api\\nports: [80, 443]\\n")
}

output "pairs" {
  value = setproduct(["dev", "prod"], local.cfg.ports)
}

output "rows" {
  value = csvdecode("host,role\\nweb1,frontend\\n")[0].role
}

output "yaml" {
  value = yamlencode({ name = local.cfg.name, count = 2 })
}

output "bits" {
  value = [basename("modules/net/main.tf"), dirname("modules/net/main.tf"), strrev("abc"), timecmp("2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z")]
}
"""


class TerraformCheckAndFunctionTests(SimpleTestCase):
    def world(self, text):
        state = {}
        tl.bootstrap(state, text, steps=["terraform init"])
        return state

    def test_failed_check_is_a_warning_and_apply_still_succeeds(self):
        state = self.world(CHECKS)
        for line in ("terraform plan", "terraform apply -auto-approve"):
            rc, out = tcli.run(state, line)
            self.assertEqual(rc, 0, out)
            self.assertIn("Warning: Check block assertion failed", out)
            self.assertIn("Run at least two replicas, not 1.", out)
        rc, out = tcli.run(state, "terraform plan -var replicas=3")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("Check block assertion", out)

    def test_check_block_is_validated(self):
        state = self.world(CHECKS)
        state["files"]["main.tf"] = CHECKS.replace("var.replicas > 1", "var.missing > 1")
        rc, out = tcli.run(state, "terraform validate")
        self.assertEqual(rc, 1)
        self.assertIn("undeclared input variable", out)

    def test_new_functions(self):
        state = self.world(FUNCS)
        rc, out = tcli.run(state, "terraform apply -auto-approve")
        self.assertEqual(rc, 0, out)
        rc, out = tcli.run(state, "terraform output -json")
        values = {k: v["value"] for k, v in json.loads(out).items()}
        self.assertEqual(values["pairs"], [["dev", 80], ["dev", 443], ["prod", 80], ["prod", 443]])
        self.assertEqual(values["rows"], "frontend")
        self.assertEqual(values["yaml"], '"count": 2\n"name": "api"\n')
        self.assertEqual(values["bits"], ["main.tf", "modules/net", "cba", -1])


@override_settings(CACHES=LOCMEM)
class RedfishBootTests(SimpleTestCase):
    BASE = "curl -k -u admin:admin@bmc https://10.40.1.12/redfish/v1"

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        dc.get_state(self.sid, "dc-dimm-ecc-replace")

    def sh(self, line):
        res = dc.apply_action(self.sid, "aihall_exec", {"line": line, "host": ""})
        self.assertTrue(res["ok"], res)
        return res["output"]

    def ipmi(self, rest):
        return self.sh(f"ipmitool -I lanplus -H 10.40.1.12 -U admin -P 'admin@bmc' {rest}")

    def system(self):
        return json.loads(self.sh(f"{self.BASE}/Systems/System.Embedded.1"))

    def patch(self, target, enabled):
        body = json.dumps({"Boot": {"BootSourceOverrideTarget": target, "BootSourceOverrideEnabled": enabled}})
        return self.sh(f"{self.BASE}/Systems/System.Embedded.1 -X PATCH -d '{body}'")

    def test_once_is_used_up_by_the_next_boot_and_continuous_is_not(self):
        self.assertIn("204", self.patch("Pxe", "Once"))
        self.assertEqual(self.system()["Boot"]["BootSourceOverrideEnabled"], "Once")
        self.ipmi("chassis power cycle")
        self.assertIn("Booting from pxe", self.ipmi("sol activate"))
        self.assertEqual(self.system()["Boot"]["BootSourceOverrideEnabled"], "Disabled")
        self.ipmi("chassis power cycle")
        self.assertIn("Booting from disk", self.ipmi("sol activate"))
        self.patch("Pxe", "Continuous")
        self.ipmi("chassis power cycle")
        self.ipmi("chassis power cycle")
        self.assertIn("Booting from pxe", self.ipmi("sol activate"))

    def test_ipmitool_persistent_option_and_bootparam(self):
        self.ipmi("chassis bootdev pxe")
        self.assertIn("only next boot", self.ipmi("chassis bootparam get 5"))
        self.ipmi("chassis bootdev pxe options=persistent")
        self.assertIn("all future boots", self.ipmi("chassis bootparam get 5"))

    def test_bad_target_is_refused(self):
        self.assertIn("BootSourceOverrideTarget must be one of", self.patch("Usb", "Once"))

    def test_virtual_media_boot(self):
        media = f"{self.BASE}/Managers/System.Embedded.1/VirtualMedia/CD"
        self.assertIn("204", self.sh(f"{media}/Actions/VirtualMedia.InsertMedia -d '{{\"Image\": \"http://10.40.0.5/rescue.iso\"}}'"))
        self.assertTrue(json.loads(self.sh(media))["Inserted"])
        self.assertIn("already inserted", self.sh(f"{media}/Actions/VirtualMedia.InsertMedia -d '{{\"Image\": \"http://10.40.0.5/x.iso\"}}'"))
        self.patch("Cd", "Once")
        self.sh(f"{self.BASE}/Systems/System.Embedded.1/Actions/ComputerSystem.Reset -d '{{\"ResetType\": \"ForceRestart\"}}'")
        self.assertIn("Booting from virtual media: http://10.40.0.5/rescue.iso", self.ipmi("sol activate"))
        self.assertIn("204", self.sh(f"{media}/Actions/VirtualMedia.EjectMedia -d '{{}}'"))
        self.assertFalse(json.loads(self.sh(media))["Inserted"])


@override_settings(CACHES=LOCMEM)
class VsphereHotAddTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        vmw._ensure_session(self.sid, "create-vm-wizard-do")
        self.assertTrue(self.act("create_vm", name="hot-01", cpu=2, memory_mb=4096)["ok"])

    def act(self, action, **payload):
        return vmw.apply_action(self.sid, action, payload)

    def test_running_vm_grows_only_when_hot_add_was_enabled_while_off(self):
        self.assertTrue(self.act("power_on", vm_name="hot-01")["ok"])
        self.assertIn("hot add is not enabled", self.act("edit_vm", vm_name="hot-01", cpu=4)["error"])
        self.assertIn("Power off", self.act("edit_vm_options", vm_name="hot-01", cpu_hot_add=True)["error"])
        self.act("power_off", vm_name="hot-01")
        self.assertTrue(self.act("edit_vm_options", vm_name="hot-01", cpu_hot_add=True)["ok"])
        self.act("power_on", vm_name="hot-01")
        self.assertTrue(self.act("edit_vm", vm_name="hot-01", cpu=4)["ok"])
        self.assertIn("can only increase", self.act("edit_vm", vm_name="hot-01", cpu=2)["error"])
        self.assertIn("memory hot add is not enabled", self.act("edit_vm", vm_name="hot-01", memory_mb=8192)["error"])


@override_settings(CACHES=LOCMEM)
class NetemTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.sid = str(uuid.uuid4())
        ne.get_state(self.sid, "net-subnet-mask-gateway")

    def sh(self, line, device="PC-C"):
        return ne.apply_action(self.sid, "cli", {"device": device, "line": line})

    def test_delay_and_loss_show_up_in_ping_until_the_qdisc_is_removed(self):
        self.assertNotIn("netem", self.sh("tc qdisc show dev eth0")["output"])
        self.assertTrue(self.sh("tc qdisc add dev eth0 root netem delay 100ms loss 30%")["accepted"])
        self.assertIn("delay 100ms loss 30%", self.sh("tc qdisc show dev eth0")["output"])
        self.assertIn("Exclusivity", self.sh("tc qdisc add dev eth0 root netem delay 5ms")["output"])
        out = self.sh("ping -c 10 10.30.0.10")["output"]
        self.assertIn("10 packets transmitted, 7 received, 30% packet loss", out)
        self.assertIn("time=10", out)
        self.assertTrue(self.sh("tc qdisc del dev eth0 root")["accepted"])
        out = self.sh("ping -c 4 10.30.0.10")["output"]
        self.assertIn("0% packet loss", out)
        self.assertIn("handle of zero", self.sh("tc qdisc del dev eth0 root")["output"])

    def test_reboot_clears_the_qdisc(self):
        self.sh("tc qdisc add dev eth0 root netem loss 100%")
        self.assertIn("100% packet loss", self.sh("ping -c 2 10.30.0.10")["output"])
        self.sh("reboot")
        self.assertNotIn("netem", self.sh("tc qdisc show dev eth0")["output"])


class AzureLockAndNameTests(TestCase):
    def setUp(self):
        cache.clear()
        self.sid = f"sim-gaps-az-{uuid.uuid4()}"
        ae.get_state(self.sid)
        ae.apply_action(self.sid, "login", {"user": "admin@fixitlab.io"})
        self.assertTrue(self.az("az group create -n rg-keep")["ok"])
        self.assertTrue(self.az("az group create -n rg-temp")["ok"])

    def az(self, line):
        return ae.run_command(self.sid, line)

    def test_a_delete_lock_stops_the_group_until_it_is_removed(self):
        self.assertTrue(self.az("az lock create --name keep --lock-type CanNotDelete --resource-group rg-temp")["ok"])
        self.assertIn("keep", self.az("az lock list")["stdout"])
        res = self.az("az group delete --name rg-temp --yes")
        self.assertFalse(res["ok"])
        self.assertIn("ScopeLocked", res["stderr"] or res.get("error", ""))
        self.assertTrue(self.az("az lock delete --name keep --resource-group rg-temp")["ok"])
        self.assertTrue(self.az("az group delete --name rg-temp --yes")["ok"])

    def test_storage_names_follow_azure_rules(self):
        self.assertFalse(self.az("az storage account create --name My_Store -g rg-temp")["ok"])
        self.assertTrue(self.az("az storage account create --name stgaps01 -g rg-temp")["ok"])
        self.assertFalse(self.az("az storage container create --name Bad_Name --account-name stgaps01")["ok"])
        self.assertTrue(self.az("az storage container create --name good-name --account-name stgaps01")["ok"])


class GcpRefusalTests(TestCase):
    def setUp(self):
        cache.clear()
        self.sid = f"sim-gaps-gcp-{uuid.uuid4()}"
        ge.get_state(self.sid)
        ge.apply_action(self.sid, "login", {"user": "admin@fixitlab.io"})

    def sh(self, line):
        return ge.run_command(self.sid, line)

    def test_deletion_protection(self):
        self.assertTrue(self.sh("gcloud compute instances update web01 --deletion-protection")["ok"])
        res = self.sh("gcloud compute instances delete web01")
        self.assertFalse(res["ok"])
        self.assertIn("protected against deletion", res.get("error", "") + res.get("stderr", ""))
        self.assertTrue(self.sh("gcloud compute instances update web01 --no-deletion-protection")["ok"])
        self.assertTrue(self.sh("gcloud compute instances delete web01")["ok"])

    def test_rb_refuses_a_bucket_with_objects(self):
        self.assertTrue(self.sh("gsutil mb gs://gaps-bucket")["ok"])
        entry = ge._load(self.sid)
        next(b for b in entry["state"]["buckets"] if b["name"] == "gaps-bucket")["objects"] = [{"name": "a.txt", "size_kb": 1}]
        ge._save(self.sid, entry)
        res = self.sh("gsutil rb gs://gaps-bucket")
        self.assertIn("not empty", res["stderr"])
        self.assertTrue(self.sh("gsutil rm gs://gaps-bucket/a.txt")["ok"])
        self.assertTrue(self.sh("gsutil rb gs://gaps-bucket")["ok"])
        self.assertFalse(self.sh("gsutil mb gs://Bad_Bucket!")["ok"])
