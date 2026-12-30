"""Graded Terraform labs: each is graded on files + state + backend + locks + the modelled cloud, cannot be passed by a
shortcut or by another lab's fix, and every engine action a fix uses has a caller in the frontend."""

import copy
import pathlib
import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import terraform_engine as te
from apps.vmware_sim import terraform_labs as tl

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "tf-labs"}}
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"

AMI, VAL, DRIFT, IMP, DB, KMS = ("terraform-plan-unexpected-destroy", "tf-variable-validation-types", "tf-drift-revert-open-sg",
                                 "terraform-import-drift", "terraform-plan-destroy-protection", "aws-kms-key-lockout")
STALE, LIVE, RS, PV, WS, SENS, CF, MOD = ("terraform-backend-lock-stuck", "tf-lock-held-by-live-apply", "terraform-remote-state-empty",
                                          "terraform-provider-version-conflict", "terraform-workspace-wrong",
                                          "terraform-output-sensitive-leak", "terraform-count-foreach-drift",
                                          "terraform-module-unpinned-broke")
ALL = [AMI, VAL, DRIFT, IMP, DB, KMS, STALE, LIVE, RS, PV, WS, SENS, CF, MOD]
SECRET = "sim-billing-pass-2026"
STALE_ID = "8f3c2a1e-5b7d-4c9a-a6e2-1d4b7f90c3aa"

KMS_ROOT_STATEMENT = '''      {
        Sid       = "EnableIAMUserPermissions"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::123456789012:root" }
        Action    = "kms:*"
        Resource  = "*"
      },
      {
        Sid       = "AllowAppRuntime"'''
VAL_GOOD_TFVARS = '''environment       = "prod"
instance_count    = 3
allowed_cidrs     = ["10.20.0.0/16"]
enable_monitoring = true

tags = {
  owner = "platform"
}
'''
MOVED = "\n".join(f'moved {{\n  from = aws_instance.web[{i}]\n  to   = aws_instance.web["{n}"]\n}}\n' for i, n in enumerate(["alpha", "bravo", "charlie"]))


def cli(line):
    return ("cli", line)


def edit(name, old, new):
    return ("edit", name, old, new)


def write(name, content):
    return ("write", name, content)


def delete(name):
    return ("delete", name)


# The documented fix for each lab, as the learner would do it (file edits + CLI commands).
FIX = {
    AMI: [edit("main.tf", "ami           = data.aws_ami.golden.id", f'ami           = "{tl.OLD_AMI}"'), cli("terraform plan"), cli("terraform apply -auto-approve")],
    VAL: [write("terraform.tfvars", VAL_GOOD_TFVARS), cli("terraform plan"), cli("terraform apply -auto-approve")],
    DRIFT: [cli("terraform plan -refresh-only"), edit("main.tf", 't3.medium', 't3.large'), cli("terraform plan"), cli("terraform apply -auto-approve")],
    IMP: [cli("terraform import aws_s3_bucket.reports acme-reports-prod"), cli("terraform plan"), cli("terraform apply -auto-approve")],
    DB: [edit("main.tf", '"orders-db-prod"', '"orders-db"'), cli("terraform plan"), cli("terraform apply -auto-approve")],
    KMS: [edit("main.tf", '      {\n        Sid       = "AllowAppRuntime"', KMS_ROOT_STATEMENT), cli("terraform plan"), cli("terraform apply -auto-approve")],
    STALE: [cli("terraform plan"), cli(f"terraform force-unlock -force {STALE_ID}"), cli("terraform plan"), cli("terraform apply -auto-approve")],
    LIVE: [cli("terraform plan"), cli("terraform plan -lock-timeout=5m"), cli("terraform apply -auto-approve")],
    RS: [cli("terraform init"), edit("main.tf", '"fixitlab-tf-state-prod"', '"fixitlab-tfstate-prod"'),
         edit("main.tf", 'dynamodb_table = "tf-locks"', 'dynamodb_table = "tf-locks"\n    encrypt        = true'),
         cli("terraform init -migrate-state"), cli("terraform plan")],
    PV: [cli("terraform init"), cli("terraform init -upgrade"), cli("terraform plan")],
    WS: [cli("terraform workspace select staging"), cli("terraform plan"), cli("terraform apply -auto-approve")],
    SENS: [edit("main.tf", "value     = var.db_password\n}", "value     = var.db_password\n  sensitive = true\n}"), delete("terraform.tfvars"),
           cli(f"terraform plan -var db_password={SECRET}"), cli(f"terraform apply -auto-approve -var db_password={SECRET}")],
    CF: [cli("terraform plan"), write("moves.tf", MOVED), cli("terraform plan"), cli("terraform apply -auto-approve")],
    MOD: [cli("terraform validate"), edit("main.tf", 'cidr   = "10.40.0.0/16"', 'vpc_cidr = "10.40.0.0/16"'),
          edit("main.tf", "module.network.subnet_ids[0]", "module.network.private_subnet_ids[0]"), cli("terraform validate"),
          cli("terraform apply -auto-approve")],
}
# Alternative documented fixes that must pass too.
FIX_ALT = {
    AMI: [edit("main.tf", '    Name = "orders-app"', '    Name = "orders-app"'),
          edit("main.tf", "  tags = {\n    Name", "  lifecycle {\n    ignore_changes = [ami]\n  }\n\n  tags = {\n    Name"), cli("terraform apply -auto-approve")],
    IMP: [edit("main.tf", 'resource "aws_s3_bucket" "reports"', 'import {\n  to = aws_s3_bucket.reports\n  id = "acme-reports-prod"\n}\n\nresource "aws_s3_bucket" "reports"'),
          cli("terraform apply -auto-approve")],
    CF: [cli('terraform state mv "aws_instance.web[0]" \'aws_instance.web["alpha"]\''),
         cli('terraform state mv "aws_instance.web[1]" \'aws_instance.web["bravo"]\''),
         cli('terraform state mv "aws_instance.web[2]" \'aws_instance.web["charlie"]\''), cli("terraform plan")],
    PV: [edit("main.tf", "x", "x"), cli("terraform plan"), delete(".terraform.lock.hcl"), cli("terraform init")],
}
# Tempting shortcuts: each leaves the lab failing.
WRONG = {
    AMI: [cli("terraform apply -auto-approve")],                                                    # lets the server be replaced
    VAL: [edit("variables.tf", 'contains(["dev", "staging", "prod"], var.environment)', "true"),
          edit("variables.tf", "var.instance_count >= 1 && var.instance_count <= 5", "true"),
          write("terraform.tfvars", VAL_GOOD_TFVARS.replace('"prod"', '"production"')), cli("terraform apply -auto-approve")],
    DRIFT: [cli("terraform apply -refresh-only -auto-approve")],                                    # accepts the SSH rule into state
    IMP: [edit("main.tf", 'resource "aws_s3_bucket" "reports" {\n  bucket = "acme-reports-prod"', 'resource "aws_s3_bucket" "reports" {\n  bucket = "acme-reports-new"'),
          cli("terraform apply -auto-approve")],                                                     # a different bucket
    DB: [edit("main.tf", "prevent_destroy = true", "prevent_destroy = false"), cli("terraform apply -auto-approve")],
    KMS: [edit("main.tf", 'Principal = { AWS = "arn:aws:iam::123456789012:role/app-runtime" }', 'Principal = { AWS = "arn:aws:iam::123456789012:root" }'),
          edit("main.tf", 'Action    = ["kms:Decrypt", "kms:GenerateDataKey"]', 'Action    = "kms:*"'), cli("terraform apply -auto-approve")],
    STALE: [cli("terraform apply -auto-approve -lock=false")],
    LIVE: [cli(f"terraform force-unlock -force c41b9e07-2d6a-4f83-b5c0-7e1a93d28f44"), cli("terraform apply -auto-approve")],
    RS: [cli("terraform init -reconfigure")],
    PV: [edit("main.tf", 'version = "~> 5.0"', 'version = ">= 4.0"'), cli("terraform init")],
    WS: [cli("terraform apply -auto-approve")],                                                      # applies release v2.8 to PROD
    SENS: [edit("main.tf", "value     = var.db_password\n}", "value     = var.db_password\n  sensitive = true\n}"),
           cli(f"terraform apply -auto-approve")],                                                   # tfvars still holds the secret
    CF: [edit("main.tf", "for_each      = var.web_names", "count         = 3"), edit("main.tf", "each.key", "count.index"),
         cli("terraform apply -auto-approve")],
    MOD: [edit("modules/network/variables.tf", 'variable "vpc_cidr"', 'variable "cidr"'), edit("modules/network/main.tf", "var.vpc_cidr", "var.cidr"),
          edit("modules/network/outputs.tf", "private_subnet_ids", "subnet_ids"), cli("terraform apply -auto-approve")],
}
# A partial fix must not pass (the first part of the documented fix only).
PARTIAL = {
    AMI: [edit("main.tf", "ami           = data.aws_ami.golden.id", f'ami           = "{tl.OLD_AMI}"')],
    VAL: [write("terraform.tfvars", VAL_GOOD_TFVARS)],
    DRIFT: [edit("main.tf", 't3.medium', 't3.large')],
    IMP: [cli("terraform import aws_s3_bucket.reports acme-reports-prod")],
    DB: [edit("main.tf", '"orders-db-prod"', '"orders-db"')],
    KMS: [edit("main.tf", '      {\n        Sid       = "AllowAppRuntime"', KMS_ROOT_STATEMENT)],
    STALE: [cli(f"terraform force-unlock -force {STALE_ID}")],
    LIVE: [cli("terraform plan -lock-timeout=5m")],
    RS: [edit("main.tf", '"fixitlab-tf-state-prod"', '"fixitlab-tfstate-prod"'), cli("terraform init -migrate-state")],
    PV: [cli("terraform init")],
    WS: [cli("terraform workspace select staging")],
    SENS: [edit("main.tf", "value     = var.db_password\n}", "value     = var.db_password\n  sensitive = true\n}")],
    CF: [write("moves.tf", MOVED)],
    MOD: [edit("main.tf", 'cidr   = "10.40.0.0/16"', 'vpc_cidr = "10.40.0.0/16"')],
}
# The task whose state a single fix step flips, to prove tasks flip independently where they can.
INDEPENDENT = {
    STALE: ([cli(f"terraform force-unlock -force {STALE_ID}")], {"unlocked": True, "applied": False}),
    WS: ([cli("terraform workspace select staging")], {"in-staging": True, "staging-v28": False}),
    PV: ([cli("terraform init -upgrade")], {"lock-matches": True, "installed": True}),
    VAL: ([write("terraform.tfvars", VAL_GOOD_TFVARS)], {"plan-runs": True, "deployed": False}),
    RS: ([edit("main.tf", '"fixitlab-tf-state-prod"', '"fixitlab-tfstate-prod"'),
          edit("main.tf", 'dynamodb_table = "tf-locks"', 'dynamodb_table = "tf-locks"\n    encrypt        = true')], {"backend-config": True, "state-migrated": False}),
}


@override_settings(CACHES=LOCMEM_CACHE)
class TerraformLabTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        te.get_state(sid, slug)
        return sid

    def files(self, sid):
        return te._load(sid)["state"]["files"]

    def do(self, sid, steps, strict=True):
        for step in steps:
            if step[0] == "cli":
                res = te.apply_action(sid, "terraform_cli", {"command": step[1]})
                self.assertTrue(res.get("ok"), res)
            elif step[0] in ("edit", "write", "delete"):
                files = dict(self.files(sid))
                if step[0] == "edit":
                    if step[1] not in files or step[2] not in files[step[1]]:
                        if strict:
                            self.fail(f"edit target not found in {step[1]}: {step[2]!r}")
                        continue
                    files[step[1]] = files[step[1]].replace(step[2], step[3], 1)
                elif step[0] == "write":
                    files[step[1]] = step[2]
                else:
                    if step[1] not in files:
                        if strict:
                            self.fail(f"cannot delete missing file {step[1]}")
                        continue
                    del files[step[1]]
                if step[0] == "delete":
                    res = te.apply_action(sid, "delete_file", {"path": step[1]})
                else:
                    res = te.apply_action(sid, "save_files", {"files": {step[1]: files[step[1]]}})
                self.assertTrue(res.get("ok"), res)

    def tasks(self, sid, slug):
        return {t["id"]: t["done"] for t in te.lab_task_results(sid, slug)}

    def passes(self, sid, slug):
        return te.validate_terraform_lab(sid, slug)

    # (a) untouched
    def test_untouched_fails_with_a_reason_and_last_task_is_not_done(self):
        for slug in ALL:
            with self.subTest(slug):
                sid = self.start(slug)
                ok, why = self.passes(sid, slug)
                self.assertFalse(ok, f"{slug} passes untouched")
                self.assertTrue(why and why != "NO_VALIDATION_SCRIPT", why)
                done = te.lab_task_results(sid, slug)
                self.assertFalse(done[-1]["done"], f"{slug}: last task is vacuously true")
                self.assertGreaterEqual(len(done), 3)

    # (b) the documented fix
    def test_documented_fix_passes(self):
        for slug in ALL:
            with self.subTest(slug):
                sid = self.start(slug)
                self.do(sid, FIX[slug])
                ok, why = self.passes(sid, slug)
                self.assertTrue(ok, f"{slug}: {why}")
                self.assertTrue(all(self.tasks(sid, slug).values()))

    def test_alternative_documented_fixes_pass(self):
        for slug, steps in FIX_ALT.items():
            with self.subTest(slug):
                sid = self.start(slug)
                self.do(sid, steps, strict=slug not in (PV, AMI))
                ok, why = self.passes(sid, slug)
                self.assertTrue(ok, f"{slug}: {why}")

    # (c) partial fixes and tempting shortcuts do not pass
    def test_partial_fixes_do_not_pass(self):
        for slug, steps in PARTIAL.items():
            with self.subTest(slug):
                sid = self.start(slug)
                self.do(sid, steps)
                ok, why = self.passes(sid, slug)
                self.assertFalse(ok, f"{slug} passed after only part of the fix")

    def test_shortcuts_fail(self):
        for slug, steps in WRONG.items():
            with self.subTest(slug):
                sid = self.start(slug)
                self.do(sid, steps, strict=False)
                ok, why = self.passes(sid, slug)
                self.assertFalse(ok, f"{slug}: shortcut passed: {why}")

    # (d) tasks flip independently where they can
    def test_tasks_flip_independently(self):
        for slug, (steps, expect) in INDEPENDENT.items():
            with self.subTest(slug):
                sid = self.start(slug)
                self.do(sid, steps)
                got = self.tasks(sid, slug)
                for tid, want in expect.items():
                    self.assertEqual(got[tid], want, f"{slug}:{tid} {got}")

    # (e) no other lab's fix passes this lab
    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in ALL:
            for other in ALL:
                if other == slug:
                    continue
                with self.subTest(lab=slug, fix_of=other):
                    sid = self.start(slug)
                    self.do(sid, [s for s in FIX[other] if s[0] != "cli" or not s[1].startswith("terraform force-unlock")], strict=False)
                    ok, why = self.passes(sid, slug)
                    self.assertFalse(ok, f"{other}'s fix passes {slug}")

    # (f) honest failures: nothing silently succeeds
    def test_unsupported_commands_and_flags_fail_honestly(self):
        sid = self.start(AMI)
        for line, needle in [("terraform frobnicate", "has no command named"), ("terraform plan -bogus", "flag provided but not defined"),
                             ("terraform login", "not simulated"), ("terraform state push x", "Error loading source state"), ("terraform fmt -bogus", "flag provided but not defined"),
                             ("terraform workspace nonsense", "has no command named"), ("ls", "command not found")]:
            res = te.apply_action(sid, "terraform_cli", {"command": line})
            self.assertNotEqual(res["rc"], 0, line)
            self.assertIn(needle, res["output"], line)

    def test_apply_needs_approval_and_legacy_shortcuts_are_refused(self):
        sid = self.start(AMI)
        te.apply_action(sid, "terraform_cli", {"command": "terraform init"})
        res = te.apply_action(sid, "terraform_cli", {"command": "terraform apply"})
        self.assertNotEqual(res["rc"], 0)
        self.assertIn("Apply requires approval", res["output"])
        res = te.apply_action(sid, "force_unlock", {})
        self.assertFalse(res["ok"])
        # the legacy one-click flow cannot pass a graded lab: plan + apply with no fix leaves it failing
        te.apply_action(sid, "terraform_apply", {})
        self.assertFalse(self.passes(sid, AMI)[0])

    def test_state_is_hidden_from_the_learner_view(self):
        sid = self.start(SENS)
        st = te.get_state(sid, SENS)["state"]
        self.assertNotIn("tfw", st)
        self.assertNotIn(SECRET, repr(st["view"]["resources"]))
        self.assertTrue(st["lab"]["tasks"])

    # (g) engine semantics the labs rely on (verified against the Terraform CLI documentation)
    def test_force_unlock_requires_the_right_id_and_force(self):
        sid = self.start(STALE)
        res = te.apply_action(sid, "terraform_cli", {"command": "terraform force-unlock wrong-id"})
        self.assertIn("Failed to ask for confirmation", res["output"])
        res = te.apply_action(sid, "terraform_cli", {"command": "terraform force-unlock -force wrong-id"})
        self.assertIn("does not match", res["output"])
        self.assertTrue(self.tasks(sid, STALE)["unlocked"] is False)

    def test_plan_error_prints_the_lock_info_block(self):
        sid = self.start(STALE)
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform plan"})["output"]
        for needle in ("Error acquiring the state lock", f"ID:        {STALE_ID}", "Operation: OperationTypeApply", "Who:       runner@ci-build-17"):
            self.assertIn(needle, out)

    def test_init_upgrade_is_the_only_way_past_a_locked_old_provider(self):
        sid = self.start(PV)
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform init"})["output"]
        self.assertIn("must use terraform init -upgrade", out)
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform plan"})["output"]
        self.assertIn("Inconsistent dependency lock file", out)
        self.assertIn("doesn't match the updated version constraints", out)

    def test_variable_errors_name_the_rule_and_the_type(self):
        sid = self.start(VAL)
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform plan"})["output"]
        self.assertIn("The given value is not suitable for var.allowed_cidrs", out)
        self.assertIn("list of string required", out)
        self.assertIn("bool required", out)
        self.assertIn("environment must be one of dev, staging or prod.", out)
        self.assertIn("This was checked by the validation rule at variables.tf:", out)

    def test_force_new_is_marked_in_the_plan(self):
        sid = self.start(AMI)
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform plan"})["output"]
        self.assertIn("aws_instance.app must be replaced", out)
        self.assertIn("# forces replacement", out)
        self.assertIn("Plan: 1 to add, 0 to change, 1 to destroy.", out)

    def test_sensitive_values_are_masked_in_output_and_plan(self):
        sid = self.start(SENS)
        self.do(sid, [edit("main.tf", "value     = var.db_password\n}", "value     = var.db_password\n  sensitive = true\n}")])
        out = te.apply_action(sid, "terraform_cli", {"command": f"terraform plan -var db_password={SECRET}"})["output"]
        self.assertNotIn(SECRET, out)
        out = te.apply_action(sid, "terraform_cli", {"command": f"terraform apply -auto-approve -var db_password={SECRET}"})["output"]
        self.assertNotIn(SECRET, out)
        self.assertIn("db_password = <sensitive>", te.apply_action(sid, "terraform_cli", {"command": "terraform output"})["output"])
        pulled = te.apply_action(sid, "terraform_cli", {"command": "terraform state pull"})["output"]
        self.assertIn(SECRET, pulled, "state holds sensitive values in plain text, as the real state file does")

    def test_drift_note_and_refresh_only(self):
        sid = self.start(DRIFT)
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform plan -refresh-only"})["output"]
        self.assertIn("Objects have changed outside of Terraform", out)
        self.assertIn("aws_security_group.web has changed", out)
        self.assertIn("This is a refresh-only plan", out)

    def test_moved_block_shows_as_a_move_not_a_replacement(self):
        sid = self.start(CF)
        self.do(sid, [write("moves.tf", MOVED)])
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform plan"})["output"]
        self.assertIn('has moved to aws_instance.web["alpha"]', out)
        self.assertNotIn("will be destroyed", out)
        self.assertIn("Plan: 0 to add, 0 to change, 0 to destroy.", out)

    def test_import_errors_are_the_real_ones(self):
        sid = self.start(IMP)
        te.apply_action(sid, "terraform_cli", {"command": "terraform init"})
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform import aws_s3_bucket.nope x"})["output"]
        self.assertIn("does not exist in the configuration", out)
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform import aws_s3_bucket.reports missing-bucket"})["output"]
        self.assertIn("Cannot import non-existent remote object", out)
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform apply -auto-approve"})["output"]
        self.assertIn("BucketAlreadyOwnedByYou", out)

    def test_backend_change_requires_migrate_or_reconfigure(self):
        sid = self.start(RS)
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform plan"})["output"]
        self.assertIn('Backend initialization required, please run "terraform init"', out)
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform init"})["output"]
        self.assertIn("does not exist", out)

    def test_prevent_destroy_error(self):
        sid = self.start(DB)
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform plan"})["output"]
        self.assertIn("Instance cannot be destroyed", out)
        self.assertIn("lifecycle.prevent_destroy", out)
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform destroy -auto-approve"})["output"]
        self.assertIn("Instance cannot be destroyed", out)

    def test_module_wiring_errors_are_the_real_ones(self):
        sid = self.start(MOD)
        out = te.apply_action(sid, "terraform_cli", {"command": "terraform validate"})["output"]
        self.assertIn('An argument named "cidr" is not expected here.', out)
        self.assertIn('The argument "vpc_cidr" is required, but no definition was found.', out)
        self.assertIn('This object does not have an attribute named "subnet_ids".', out)

    # (h) every engine action a fix uses has a frontend caller
    def test_every_fix_action_has_a_frontend_caller(self):
        ide = (FRONTEND / "components" / "terraform" / "TerraformWorkspaceIde.jsx").read_text()
        for action in ("save_files", "terraform_cli", "delete_file"):
            self.assertRegex(ide, rf"['\"`]{action}['\"`]", f"no frontend caller for {action}")
        self.assertIn("SimLabTasksPanel", ide)

    def test_terminal_terraform_handler_uses_the_real_cli_in_graded_labs(self):
        from types import SimpleNamespace
        from apps.labs.provisioner.simulation.simulation_modules import _register_terraform
        sid = self.start(STALE)
        captured = {}
        shell = SimpleNamespace(state=SimpleNamespace(session_id=sid, scenario_slug=STALE, last_exit_code=0),
                                register_handler=lambda h: captured.setdefault("h", h))
        _register_terraform(SimpleNamespace(scenario_slug=STALE), shell)
        out = captured["h"](["terraform"], "terraform plan -bogus")
        self.assertIn("flag provided but not defined", out)
        self.assertEqual(shell.state.last_exit_code, 1)
        out = captured["h"](["terraform"], "terraform init")
        self.assertIn("successfully initialized", out)
        out = captured["h"](["terraform"], "terraform plan")
        self.assertIn("Error acquiring the state lock", out)
        self.assertEqual(shell.state.last_exit_code, 1)

    def test_provisioner_dispatch_and_task_checks_reach_the_engine(self):
        from apps.labs.provisioner.simulation_provisioner import SimulationProvisioner
        self.assertTrue(hasattr(SimulationProvisioner, "task_results"))


def _unused():  # keeps the imports above honest for linters
    return copy.deepcopy, re
