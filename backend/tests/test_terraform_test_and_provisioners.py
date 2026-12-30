"""`terraform test`, provisioners, the functions that were missing and `state push` / `replace-provider`."""
from django.test import SimpleTestCase

from apps.vmware_sim import terraform_cli as cli

MAIN = """
variable "name" {
  type    = string
  default = "app-logs-7731"
  validation {
    condition     = length(var.name) > 3
    error_message = "name is too short"
  }
}

resource "aws_s3_bucket" "b" {
  bucket = var.name
}

output "bucket" {
  value = aws_s3_bucket.b.bucket
}
"""

TESTS = """
run "defaults" {
  assert {
    condition     = output.bucket == "app-logs-7731"
    error_message = "wrong bucket"
  }
}

run "short_name_is_refused" {
  command = plan
  variables {
    name = "ab"
  }
  expect_failures = [var.name]
}
"""


class Base(SimpleTestCase):
    def world(self, **files):
        state = {"files": {"main.tf": MAIN, **files}}
        self.assertEqual(cli.run(state, "terraform init")[0], 0)
        return state

    def run_cmd(self, state, line, rc=0):
        code, out = cli.run(state, line)
        self.assertEqual(code, rc, out)
        return out


class TerraformTestTests(Base):
    def test_passing_file_leaves_nothing_behind(self):
        state = self.world(**{"tests/main.tftest.hcl": TESTS})
        out = self.run_cmd(state, "terraform test")
        self.assertIn('run "defaults"... pass', out)
        self.assertIn('run "short_name_is_refused"... pass', out)
        self.assertIn("Success! 2 passed, 0 failed.", out)
        self.assertEqual(state["tfw"]["cloud"], {})
        self.assertEqual(self.run_cmd(state, "terraform state list", 1).count("aws_s3_bucket"), 0)

    def test_a_failed_assertion_and_a_missing_expected_failure(self):
        bad = TESTS.replace('== "app-logs-7731"', '== "other"').replace('name = "ab"', 'name = "long-enough"')
        state = self.world(**{"main.tftest.hcl": bad})
        out = self.run_cmd(state, "terraform test", 1)
        self.assertIn("Test assertion failed", out)
        self.assertIn("Missing expected failure", out)
        self.assertIn("Failure! 0 passed, 2 failed.", out)

    def test_what_is_not_modelled_is_refused(self):
        state = self.world(**{"main.tftest.hcl": 'mock_provider "aws" {}\n'})
        self.assertIn("not modelled", self.run_cmd(state, "terraform test", 1))


class ProvisionerTests(Base):
    def test_local_exec_runs_and_writes(self):
        state = self.world()
        state["files"]["main.tf"] += '''
resource "aws_s3_bucket" "p" {
  bucket = "prov-bucket-7731"
  provisioner "local-exec" {
    command = "echo ${self.bucket} >> made.txt"
  }
  provisioner "local-exec" {
    when    = destroy
    command = "echo gone ${self.bucket} >> made.txt"
  }
}
'''
        out = self.run_cmd(state, "terraform apply -auto-approve")
        self.assertIn("aws_s3_bucket.p: Provisioning with 'local-exec'...", out)
        self.assertEqual(state["files"]["made.txt"], "prov-bucket-7731\n")
        self.run_cmd(state, "terraform destroy -auto-approve")
        self.assertIn("gone prov-bucket-7731", state["files"]["made.txt"])

    def test_a_failing_provisioner_taints_and_an_unmodelled_command_is_never_faked(self):
        state = self.world()
        state["files"]["main.tf"] += '''
resource "aws_s3_bucket" "p" {
  bucket = "prov-bucket-7731"
  provisioner "local-exec" {
    command = "apt-get install -y nginx"
  }
}
'''
        out = self.run_cmd(state, "terraform apply -auto-approve", 1)
        self.assertIn("local-exec provisioner error", out)
        self.assertIn("not modelled in this lab", out)
        self.assertIn("tainted", self.run_cmd(state, "terraform plan"))

    def test_on_failure_continue_and_remote_exec_needs_a_host(self):
        state = self.world()
        state["files"]["main.tf"] += '''
resource "aws_s3_bucket" "p" {
  bucket = "prov-bucket-7731"
  provisioner "local-exec" {
    command    = "exit 3"
    on_failure = continue
  }
  provisioner "remote-exec" {
    inline = ["echo hello"]
  }
}
'''
        out = self.run_cmd(state, "terraform apply -auto-approve", 1)
        self.assertIn("exit status 3", out)
        self.assertIn("host for provisioner cannot be empty", out)


class FunctionAndStateTests(Base):
    def test_functions(self):
        state = self.world()
        for expr, want in (('chomp("a\\n")', '"a"'), ('substr(bcrypt("pw", 4), 0, 7)', '"$2a$04$"'),
                           ('uuidv5("dns", "www.terraform.io")', '"a5008fae-b28c-5ba5-96cd-82b4c53552d6"')):
            self.assertIn(want, self.run_cmd(state, f"echo '{expr}' | terraform console"))

    def test_state_push_and_replace_provider(self):
        state = self.world()
        self.run_cmd(state, "terraform apply -auto-approve")
        self.run_cmd(state, "terraform state pull > backup.tfstate")
        self.assertIn('"aws_s3_bucket"', state["files"]["backup.tfstate"])
        self.run_cmd(state, "terraform state rm aws_s3_bucket.b")
        self.assertIn("newer state", self.run_cmd(state, "terraform state push backup.tfstate", 1))
        self.run_cmd(state, "terraform state push -force backup.tfstate")
        self.assertIn("aws_s3_bucket.b", self.run_cmd(state, "terraform state list"))
        self.assertIn("No changes", self.run_cmd(state, "terraform plan"))
        out = self.run_cmd(state, "terraform state replace-provider -auto-approve hashicorp/aws acme/aws")
        self.assertIn("Successfully replaced provider for 1 resources", out)
        self.assertIn("acme/aws", self.run_cmd(state, "terraform plan", 1))
        self.run_cmd(state, "terraform state replace-provider -auto-approve acme/aws hashicorp/aws")
        self.assertIn("No changes", self.run_cmd(state, "terraform plan"))

    def test_push_is_no_longer_a_command(self):
        self.assertIn('no command named "push"', self.run_cmd(self.world(), "terraform push", 1))
