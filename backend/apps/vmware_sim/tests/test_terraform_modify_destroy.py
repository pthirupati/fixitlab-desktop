"""Modify and destroy in the ungraded Terraform workspace change the resources the consoles show."""

from django.test import SimpleTestCase

from apps.vmware_sim import aws_engine as ae
from apps.vmware_sim import terraform_engine as te

MAIN = '''
resource "aws_instance" "web" {
  ami           = "ami-0c55b159cbfafe1f0"
  instance_type = "t3.micro"
}

resource "aws_s3_bucket" "logs" {
  bucket = "tf-modify-logs"
}
'''


class TerraformModifyDestroyTests(SimpleTestCase):
    sid = "tf-modify-destroy"

    def setUp(self):
        te.drop_session(self.sid)
        ae.drop_session(self.sid)
        te.get_state(self.sid, "tf-modify-destroy")

    def _apply(self, main):
        te.apply_action(self.sid, "save_files", {"files": {"main.tf": main}})
        te.apply_action(self.sid, "terraform_init", {})
        plan = te.apply_action(self.sid, "terraform_plan", {})
        self.assertTrue(plan.get("ok"), plan)
        return te.apply_action(self.sid, "terraform_apply", {})

    def _web(self):
        rows = ae.get_state(self.sid)["state"].get("instances") or []
        return [i for i in rows if i.get("name") == "web-server" and i.get("state") not in ("terminated", "shutting-down")]

    def _bucket(self):
        rows = ae.get_state(self.sid)["state"].get("s3Buckets") or []
        return next((b for b in rows if b.get("name") == "tf-modify-logs"), None)

    def test_change_of_type_and_removal_reach_the_console(self):
        self.assertTrue(self._apply(MAIN).get("ok"))
        self.assertEqual([i["type"] for i in self._web()], ["t3.micro"])
        self.assertIsNotNone(self._bucket())

        self.assertTrue(self._apply(MAIN.replace("t3.micro", "t3.large")).get("ok"))
        self.assertEqual([i["type"] for i in self._web()], ["t3.large"])

        self.assertTrue(self._apply(MAIN.split('resource "aws_s3_bucket"')[0]).get("ok"))
        self.assertIsNone(self._bucket())

    def test_destroy_refuses_a_bucket_that_still_holds_objects(self):
        self.assertTrue(self._apply(MAIN).get("ok"))
        put = ae.apply_action(self.sid, "put_object", {"bucket": "tf-modify-logs", "key": "a.log", "size": 1})
        self.assertTrue(put.get("ok"), put)
        res = te.apply_action(self.sid, "terraform_destroy", {})
        self.assertFalse(res.get("ok"), res)
        self.assertIn("BucketNotEmpty", res.get("output") or "")
        self.assertIsNotNone(self._bucket())
