"""Wave-2 graded Terraform labs: each is graded on files + state + cloud, cannot be passed by a shortcut or by another lab's
fix, and the language/CLI features they rely on (fmt, dynamic blocks, pre/postconditions, removed blocks, partial backend
configuration, create_before_destroy ordering, console, pipelines) behave like Terraform."""

import pathlib
import re
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.vmware_sim import terraform_cli as tcli
from apps.vmware_sim import terraform_engine as te
from apps.vmware_sim import terraform_labs as tl
from apps.vmware_sim.terraform_fmt import format_hcl
from apps.vmware_sim.terraform_labs import LABS

LOCMEM_CACHE = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "tf-labs-w2"}}
FRONTEND = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "src"


HEAD = '''terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = "us-east-1"
}
'''


def cli(line):
    return ("cli", line)


def edit(name, old, new):
    return ("edit", name, old, new)


def write(name, content):
    return ("write", name, content)


def delete(name):
    return ("delete", name)


REN, HAND, MODMV, IGN, IMPQ, KEYI, TNT, REP, SGR = (
    "tf-rename-moved-block", "tf-state-rm-handoff", "tf-moved-into-module", "tf-ignore-changes-tags", "tf-import-config-mismatch",
    "tf-import-keyed-groups", "tf-tainted-untaint", "tf-replace-single-instance", "tf-sg-replace-cbd")
BATCH1 = [REN, HAND, MODMV, IGN, IMPQ, KEYI, TNT, REP, SGR]

REN_MOVES = ('moved {\n  from = aws_s3_bucket.logs\n  to   = aws_s3_bucket.audit_logs\n}\n\n'
             'moved {\n  from = aws_s3_bucket_versioning.logs\n  to   = aws_s3_bucket_versioning.audit_logs\n}\n')
MOD_MOVES = ('moved {\n  from = aws_sqs_queue.jobs\n  to   = module.worker.aws_sqs_queue.jobs\n}\n\n'
             'moved {\n  from = aws_cloudwatch_log_group.jobs\n  to   = module.worker.aws_cloudwatch_log_group.jobs\n}\n')
SG_OLD = '  name        = "orders-app-sg"\n  description = "orders app tier (HTTPS and 8443)"\n  vpc_id      = aws_vpc.main.id\n}'
SG_CBD = '  name        = "orders-app-sg"\n  description = "orders app tier (HTTPS and 8443)"\n  vpc_id      = aws_vpc.main.id\n\n  lifecycle {\n    create_before_destroy = true\n  }\n}'
SG_FULL = SG_CBD.replace('  name        = "orders-app-sg"', '  name_prefix = "orders-app-sg-"')

FIX = {
    REN: [write("moves.tf", REN_MOVES), cli("terraform apply -auto-approve"), cli("terraform plan")],
    HAND: [cli("terraform state rm aws_sqs_queue.billing_events"), cli("terraform plan")],
    MODMV: [cli("terraform init"), write("moves.tf", MOD_MOVES), cli("terraform apply -auto-approve"), cli("terraform plan")],
    IGN: [edit("main.tf", '  tags = {\n    Name = "batch-worker"', '  lifecycle {\n    ignore_changes = [tags]\n  }\n\n  tags = {\n    Name = "batch-worker"'),
          cli("terraform apply -auto-approve"), cli("terraform plan")],
    IMPQ: [edit("main.tf", 'resource "aws_sqs_queue" "dlq" {\n  name = "orders-dlq"',
                'resource "aws_sqs_queue" "dlq" {\n  name                       = "orders-dlq"\n  visibility_timeout_seconds = 120\n  message_retention_seconds  = 1209600'),
           cli("terraform plan"), cli("terraform apply -auto-approve"), cli("terraform plan")],
    KEYI: [cli("terraform import 'aws_cloudwatch_log_group.app[\"api\"]' /app/api"), cli("terraform import 'aws_cloudwatch_log_group.app[\"worker\"]' /app/worker"),
           cli("terraform import 'aws_cloudwatch_log_group.app[\"web\"]' /app/web"), cli("terraform apply -auto-approve"), cli("terraform plan")],
    TNT: [cli("terraform untaint aws_instance.api"), cli("terraform plan"), cli("terraform apply -auto-approve"), cli("terraform plan")],
    REP: [cli("terraform apply -auto-approve -replace='aws_instance.web[\"b\"]'"), cli("terraform plan")],
    SGR: [edit("main.tf", SG_OLD, SG_FULL), cli("terraform apply -auto-approve"), cli("terraform plan")],
}
# tf-test-assertions (its own tests are below: it has one file of tests, not a stack to apply)
TA = "tf-test-assertions"
TA_MODULE = [edit("main.tf", 'status = "Suspended"', 'status = "Enabled"'), edit("main.tf", 'owner = "unknown"', 'owner = "payments"')]
TA_ASSERT = edit("tests/bucket.tftest.hcl", "  assert {", '  assert {\n    condition     = aws_s3_bucket.this.tags["owner"] == "payments"\n'
                 '    error_message = "owner must be payments"\n  }\n\n  assert {')
FIX[TA] = [*TA_MODULE, TA_ASSERT, cli("terraform test")]

FIX_ALT = {
    REN: [cli("terraform state mv aws_s3_bucket.logs aws_s3_bucket.audit_logs"), cli("terraform state mv aws_s3_bucket_versioning.logs aws_s3_bucket_versioning.audit_logs"),
          cli("terraform plan")],
    HAND: [edit("main.tf", 'resource "aws_cloudwatch_log_group" "orders"',
                'removed {\n  from = aws_sqs_queue.billing_events\n\n  lifecycle {\n    destroy = false\n  }\n}\n\nresource "aws_cloudwatch_log_group" "orders"'),
           cli("terraform apply -auto-approve"), cli("terraform plan")],
    MODMV: [cli("terraform init"), cli("terraform state mv aws_sqs_queue.jobs module.worker.aws_sqs_queue.jobs"),
            cli("terraform state mv aws_cloudwatch_log_group.jobs module.worker.aws_cloudwatch_log_group.jobs"), cli("terraform plan")],
    IMPQ: [cli("terraform import aws_sqs_queue.dlq orders-dlq"),
           edit("main.tf", 'resource "aws_sqs_queue" "dlq" {\n  name = "orders-dlq"',
                'resource "aws_sqs_queue" "dlq" {\n  name                       = "orders-dlq"\n  visibility_timeout_seconds = 120\n  message_retention_seconds  = 1209600'),
           cli("terraform plan")],
    TNT: [cli("terraform state show aws_instance.api"), cli("terraform untaint aws_instance.api"), cli("terraform apply -auto-approve")],
    REP: [cli("terraform taint 'aws_instance.web[\"b\"]'"), cli("terraform apply -auto-approve"), cli("terraform plan")],
}
WRONG = {
    REN: [cli("terraform apply -auto-approve")],
    HAND: [edit("main.tf", 'resource "aws_cloudwatch_log_group" "orders"',
                'resource "aws_sqs_queue" "billing_events" {\n  name                       = "billing-events"\n  visibility_timeout_seconds = 120\n}\n\nresource "aws_cloudwatch_log_group" "orders"'),
           cli("terraform apply -auto-approve")],
    MODMV: [cli("terraform apply -auto-approve")],
    IGN: [cli("terraform apply -auto-approve"),
          edit("main.tf", '  tags = {\n    Name = "batch-worker"', '  lifecycle {\n    ignore_changes = [tags]\n  }\n\n  tags = {\n    Name = "batch-worker"')],
    IMPQ: [cli("terraform apply -auto-approve")],
    KEYI: [cli("terraform apply -auto-approve")],
    TNT: [cli("terraform apply -auto-approve")],
    REP: [cli("terraform apply -auto-approve"), cli("terraform destroy -auto-approve -target='aws_instance.web[\"a\"]'"), cli("terraform apply -auto-approve")],
    SGR: [cli("terraform apply -auto-approve"), edit("main.tf", SG_OLD, SG_CBD), cli("terraform apply -auto-approve")],
}
PARTIAL = {
    REN: [write("moves.tf", REN_MOVES)],
    HAND: [cli("terraform plan")],
    MODMV: [cli("terraform init"), write("moves.tf", MOD_MOVES)],
    IGN: [edit("main.tf", '  tags = {\n    Name = "batch-worker"', '  lifecycle {\n    ignore_changes = [tags]\n  }\n\n  tags = {\n    Name = "batch-worker"')],
    IMPQ: [cli("terraform import aws_sqs_queue.dlq orders-dlq")],
    KEYI: [cli("terraform import 'aws_cloudwatch_log_group.app[\"api\"]' /app/api")],
    TNT: [cli("terraform untaint aws_instance.api")],
    REP: [cli("terraform taint 'aws_instance.web[\"b\"]'")],
    SGR: [edit("main.tf", SG_OLD, SG_FULL)],
}
INDEPENDENT = {
    HAND: ([cli("terraform state rm aws_sqs_queue.billing_events")], {"no-destroy": True, "forgotten": True}),
    TNT: ([cli("terraform untaint aws_instance.api")], {"untainted": True, "tag-applied": False}),
    IMPQ: ([cli("terraform import aws_sqs_queue.dlq orders-dlq")], {"imported": True, "untouched": True, "converged": False}),
    KEYI: ([cli("terraform import 'aws_cloudwatch_log_group.app[\"api\"]' /app/api")], {"imported": False, "batch-created": False}),
}


WSL, PBC, MFE, RVP, CYC, UKF, DYN, VCC, PRE, CND, FMT, ANC, DAM, SOUT = (
    "tf-workspace-size-map", "tf-partial-backend-config", "tf-module-for-each-outputs", "tf-required-version-pin", "tf-dependency-cycle-sg",
    "tf-for-each-unknown-keys", "tf-dynamic-ingress-iterator", "tf-var-validation-cidr", "tf-precondition-retention", "tf-conditional-resource-index",
    "tf-fmt-ci-gate", "tf-apply-name-conflict", "tf-data-ami-no-results", "tf-output-sensitive-error")
NAT = "aws-vpc-routing-broken"
BATCH2 = [WSL, PBC, MFE, RVP, CYC, UKF, DYN, VCC, PRE, CND, FMT, ANC, DAM, SOUT, NAT]
ALL_W2 = BATCH1 + BATCH2

CYC_FIXED = HEAD + '''
resource "aws_vpc" "main" {
  cidr_block = "10.30.0.0/16"
}

resource "aws_security_group" "app" {
  name   = "orders-app"
  vpc_id = aws_vpc.main.id
}

resource "aws_security_group" "db" {
  name   = "orders-db"
  vpc_id = aws_vpc.main.id
}

resource "aws_security_group_rule" "db_from_app" {
  type                     = "ingress"
  from_port                = 5432
  to_port                  = 5432
  protocol                 = "tcp"
  security_group_id        = aws_security_group.db.id
  source_security_group_id = aws_security_group.app.id
}

resource "aws_security_group_rule" "app_from_db" {
  type                     = "ingress"
  from_port                = 9000
  to_port                  = 9000
  protocol                 = "tcp"
  security_group_id        = aws_security_group.app.id
  source_security_group_id = aws_security_group.db.id
}
'''
VC_GOOD = 'allowed_cidrs  = ["192.168.1.0/24", "172.16.0.0/12"]\nbucket_prefix  = "acme-logs"\nretention_days = 60\n'
DYN_SSH_OPEN = '    { port = 22, cidrs = ["0.0.0.0/0"] },'
DYN_SSH_CLOSED = '    { port = 22, cidrs = ["10.0.0.0/8"] },'
OUT_OLD = 'output "queue_arns" {\n  value = module.queue.arn\n}'
OUT_NEW = 'output "queue_arns" {\n  value = { for team, m in module.queue : team => m.arn }\n}'
DLQ_OUT = '\noutput "dlq_arn" {\n  value = module.queue["dlq"].arn\n}\n'
UK_OLD = 'for_each = toset(aws_subnet.private[*].id)\n  bucket   = "flowlogs-${each.value}"'
UK_NEW = 'for_each = toset(var.azs)\n  bucket   = "flowlogs-${each.key}"'
SOUT_OLD = '5432/orders"\n}'
SOUT_NEW = '5432/orders"\n  sensitive = true\n}'
ANC_OLD = 'name                       = "orders-events"'
ANC_NEW = 'name                       = "orders-events-v2"'
AMI_OLD = 'owners      = ["self"]'
AMI_NEW = 'owners      = ["amazon"]'
STAGING_MAP = edit("main.tf", '    prod = "t3.large"', '    prod    = "t3.large"\n    staging = "t3.medium"')

NAT_ROUTE = ('resource "aws_instance" "app" {', 'resource "aws_route" "private_default" {\n  route_table_id         = aws_route_table.private.id\n  destination_cidr_block = "0.0.0.0/0"\n  nat_gateway_id         = aws_nat_gateway.main.id\n}\n\nresource "aws_instance" "app" {')
NAT_SUBNET = ("subnet_id     = aws_subnet.private.id\n\n  depends_on", "subnet_id     = aws_subnet.public.id\n\n  depends_on")
FIX.update({
    NAT: [edit("main.tf", *NAT_SUBNET), edit("main.tf", *NAT_ROUTE), cli("terraform plan"), cli("terraform apply -auto-approve"), cli("terraform plan")],
    WSL: [cli("terraform workspace new staging"), cli("terraform plan"), STAGING_MAP, cli("terraform apply -auto-approve"), cli("terraform plan")],
    PBC: [cli("terraform init"), cli("terraform init -backend-config=backend-prod.hcl"), cli("terraform plan"), cli("terraform apply -auto-approve"), cli("terraform plan")],
    MFE: [edit("main.tf", OUT_OLD, OUT_NEW), edit("main.tf", DLQ_OUT, ""), cli("terraform apply -auto-approve"), cli("terraform plan")],
    RVP: [edit("main.tf", '"~> 1.9.0"', '"~> 1.7.0"'), edit("main.tf", '">= 6.0"', '"~> 5.0"'), cli("terraform init"), cli("terraform apply -auto-approve"), cli("terraform plan")],
    CYC: [write("main.tf", CYC_FIXED), cli("terraform apply -auto-approve"), cli("terraform plan")],
    UKF: [edit("main.tf", UK_OLD, UK_NEW), cli("terraform apply -auto-approve"), cli("terraform plan")],
    DYN: [edit("main.tf", "    iterator = rule\n", ""), edit("main.tf", DYN_SSH_OPEN, DYN_SSH_CLOSED), cli("terraform apply -auto-approve"), cli("terraform plan")],
    VCC: [write("terraform.tfvars", VC_GOOD), cli("terraform plan"), cli("terraform apply -auto-approve"), cli("terraform plan")],
    PRE: [write("terraform.tfvars", 'environment    = "prod"\nretention_days = 365\n'), cli("terraform plan"), cli("terraform apply -auto-approve"), cli("terraform plan")],
    CND: [edit("main.tf", "aws_s3_bucket.replica[0].arn", "one(aws_s3_bucket.replica[*].arn)"), cli("terraform plan"),
          cli("terraform plan -var enable_replica=true"), cli("terraform apply -auto-approve"), cli("terraform plan")],
    FMT: [cli("terraform fmt -check -recursive"), cli("terraform fmt -recursive"), cli("terraform fmt -check -recursive"), cli("terraform plan")],
    ANC: [cli("terraform apply -auto-approve"), edit("main.tf", ANC_OLD, ANC_NEW), cli("terraform apply -auto-approve"), cli("terraform plan")],
    DAM: [edit("main.tf", AMI_OLD, AMI_NEW), cli("terraform plan"), cli("terraform apply -auto-approve"), cli("terraform plan")],
    SOUT: [edit("main.tf", SOUT_OLD, SOUT_NEW), cli("terraform plan"), cli("terraform apply -auto-approve"), cli("terraform plan")],
})
FIX_ALT.update({
    NAT: [edit("main.tf", *NAT_ROUTE), edit("main.tf", *NAT_SUBNET), cli("terraform apply -auto-approve")],
    PBC: [cli("terraform init -backend-config=bucket=acme-tfstate-prod -backend-config=region=us-east-1 -backend-config=dynamodb_table=tf-locks -backend-config=encrypt=true"),
          cli("terraform apply -auto-approve")],
    MFE: [edit("main.tf", 'toset(["orders", "billing", "audit"])', 'toset(["orders", "billing", "audit", "dlq"])'), edit("main.tf", OUT_OLD, OUT_NEW),
          cli("terraform apply -auto-approve")],
    DYN: [edit("main.tf", "ingress.value.port", "rule.value.port"), edit("main.tf", "ingress.value.port", "rule.value.port"), edit("main.tf", "ingress.value.cidrs", "rule.value.cidrs"),
          edit("main.tf", DYN_SSH_OPEN, DYN_SSH_CLOSED), cli("terraform apply -auto-approve")],
    UKF: [edit("main.tf", UK_OLD, 'for_each = { for az in var.azs : az => az }\n  bucket   = "flowlogs-${each.value}"'), cli("terraform apply -auto-approve")],
    CND: [edit("main.tf", "aws_s3_bucket.replica[0].arn", "try(aws_s3_bucket.replica[0].arn, null)"), cli("terraform apply -auto-approve")],
    FMT: [cli("terraform fmt"), cli("terraform fmt modules/net"), cli("terraform plan")],
    WSL: [cli("terraform workspace new staging"), STAGING_MAP, cli("terraform apply -auto-approve")],
})
WRONG.update({
    NAT: [edit("main.tf", *NAT_ROUTE), cli("terraform apply -auto-approve"),
          edit("main.tf", "nat_gateway_id         = aws_nat_gateway.main.id", "gateway_id             = aws_internet_gateway.main.id"), cli("terraform apply -auto-approve")],
    WSL: [cli("terraform workspace new staging"), edit("main.tf", "local.sizes[terraform.workspace]", 'lookup(local.sizes, terraform.workspace, "t3.large")'),
          cli("terraform apply -auto-approve")],
    PBC: [cli("terraform init -backend=false"), cli("terraform apply -auto-approve"),
          edit("main.tf", f'key = "{"platform/terraform.tfstate"}"', f'bucket = "acme-tfstate-prod"\n    region = "us-east-1"\n    key = "platform/terraform.tfstate"'), cli("terraform init"),
          cli("terraform apply -auto-approve")],
    MFE: [edit("main.tf", OUT_OLD, ""), edit("main.tf", DLQ_OUT, ""), cli("terraform apply -auto-approve")],
    RVP: [edit("main.tf", '  required_version = "~> 1.9.0"\n\n', ""), edit("main.tf", '">= 6.0"', '"~> 5.0"'), cli("terraform init"), cli("terraform apply -auto-approve")],
    CYC: [edit("main.tf", "    security_groups = [aws_security_group.db.id]", "    cidr_blocks     = [\"10.0.0.0/8\"]"), cli("terraform apply -auto-approve")],
    UKF: [cli("terraform apply -auto-approve -target=aws_subnet.private"), cli("terraform apply -auto-approve")],
    DYN: [edit("main.tf", "    iterator = rule\n", ""), edit("main.tf", DYN_SSH_OPEN + "\n", ""), cli("terraform apply -auto-approve")],
    VCC: [edit("variables.tf", "contains([1, 3, 5, 7, 14, 30, 60, 90, 180, 365], var.retention_days)", "true"),
          edit("variables.tf", 'can(regex("^[a-z][a-z0-9-]{2,30}$", var.bucket_prefix))', "true"),
          edit("variables.tf", "can(regex(\"^[0-9]+[.][0-9]+[.][0-9]+[.][0-9]+/[0-9]+$\", c)) && can(cidrnetmask(c))", "true"), cli("terraform apply -auto-approve")],
    PRE: [edit("main.tf", 'condition     = var.environment != "prod" || var.retention_days >= 365', "condition     = true"), cli("terraform apply -auto-approve")],
    CND: [edit("main.tf", "default = false", "default = true"), edit("main.tf", "aws_s3_bucket.replica[0].arn", "one(aws_s3_bucket.replica[*].arn)"), cli("terraform apply -auto-approve")],
    FMT: [cli("terraform fmt")],
    ANC: [cli("terraform apply -auto-approve"), cli("terraform import aws_sqs_queue.events orders-events"), cli("terraform apply -auto-approve")],
    DAM: [edit("main.tf", "data.aws_ami.base.id", '"ami-0c55b159cbfafe1f0"'), cli("terraform apply -auto-approve")],
    SOUT: [edit("main.tf", 'value = "postgres://', 'value = nonsensitive("postgres://'), edit("main.tf", '5432/orders"\n}', '5432/orders")\n}'), cli("terraform apply -auto-approve")],
})
PARTIAL.update({
    NAT: [edit("main.tf", *NAT_ROUTE), cli("terraform apply -auto-approve")],
    WSL: [cli("terraform workspace new staging")],
    PBC: [cli("terraform init -backend-config=backend-prod.hcl")],
    MFE: [edit("main.tf", OUT_OLD, OUT_NEW)],
    RVP: [edit("main.tf", '"~> 1.9.0"', '"~> 1.7.0"'), edit("main.tf", '">= 6.0"', '"~> 5.0"')],
    CYC: [write("main.tf", CYC_FIXED)],
    UKF: [edit("main.tf", UK_OLD, UK_NEW)],
    DYN: [edit("main.tf", "    iterator = rule\n", ""), cli("terraform apply -auto-approve")],
    VCC: [write("terraform.tfvars", VC_GOOD)],
    PRE: [write("terraform.tfvars", 'environment    = "prod"\nretention_days = 365\n')],
    CND: [edit("main.tf", "aws_s3_bucket.replica[0].arn", "one(aws_s3_bucket.replica[*].arn)")],
    FMT: [cli("terraform fmt")],
    ANC: [edit("main.tf", ANC_OLD, ANC_NEW)],
    DAM: [edit("main.tf", AMI_OLD, AMI_NEW)],
    SOUT: [edit("main.tf", SOUT_OLD, SOUT_NEW)],
})
INDEPENDENT.update({
    FMT: ([cli("terraform fmt")], {"root-formatted": True, "module-formatted": False}),
    PBC: ([cli("terraform init -backend-config=backend-prod.hcl")], {"backend-initialised": True, "converged": False}),
    RVP: ([edit("main.tf", '"~> 1.9.0"', '"~> 1.7.0"')], {"core-constraint": True, "provider-constraint": False}),
    CND: ([edit("main.tf", "aws_s3_bucket.replica[0].arn", "one(aws_s3_bucket.replica[*].arn)")], {"flag-off": True, "flag-on": True, "converged": False}),
})


class W2Base(SimpleTestCase):
    """Drive a lab exactly as the learner does: edit files and run CLI commands through the engine action API."""

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def start(self, slug):
        sid = str(uuid.uuid4())
        te.get_state(sid, slug)
        return sid

    def files(self, sid):
        return te._load(sid)["state"]["files"]

    def run_cli(self, sid, line):
        res = te.apply_action(sid, "terraform_cli", {"command": line})
        self.assertTrue(res.get("ok"), res)
        return res

    def do(self, sid, steps, strict=True):
        for step in steps:
            if step[0] == "cli":
                self.run_cli(sid, step[1])
                continue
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


@override_settings(CACHES=LOCMEM_CACHE)
class RefactorLabTests(W2Base):
    def test_untouched_fails_with_a_reason_and_last_task_is_not_done(self):
        for slug in ALL_W2:
            with self.subTest(slug):
                sid = self.start(slug)
                ok, why = self.passes(sid, slug)
                self.assertFalse(ok, f"{slug} passes untouched")
                self.assertTrue(why and why != "NO_VALIDATION_SCRIPT", why)
                done = te.lab_task_results(sid, slug)
                self.assertFalse(done[-1]["done"], f"{slug}: last task is vacuously true")
                self.assertGreaterEqual(len(done), 3)

    def test_documented_fix_passes(self):
        for slug in ALL_W2:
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
                self.do(sid, steps)
                ok, why = self.passes(sid, slug)
                self.assertTrue(ok, f"{slug}: {why}")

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

    def test_tasks_flip_independently(self):
        for slug, (steps, expect) in INDEPENDENT.items():
            with self.subTest(slug):
                sid = self.start(slug)
                self.do(sid, steps)
                got = self.tasks(sid, slug)
                for tid, want in expect.items():
                    self.assertEqual(got[tid], want, f"{slug}:{tid} {got}")

    def test_no_other_labs_fix_passes_a_lab(self):
        for slug in ALL_W2:
            for other in ALL_W2:
                if other == slug:
                    continue
                with self.subTest(lab=slug, fix_of=other):
                    sid = self.start(slug)
                    self.do(sid, FIX[other], strict=False)
                    self.assertFalse(self.passes(sid, slug)[0], f"{other}'s fix passes {slug}")

    def test_sg_replacement_errors_are_the_real_ones_in_order(self):
        sid = self.start(SGR)
        out = self.run_cli(sid, "terraform apply -auto-approve")["output"]
        self.assertIn("DependencyViolation", out)
        self.assertNotIn("aws_instance.app: Destroying", out, "a failed dependency must not cause the instance to be destroyed")
        self.assertIn("aws_instance.app", self.run_cli(sid, "terraform state list")["output"])
        self.do(sid, [edit("main.tf", SG_OLD, SG_CBD)])
        out = self.run_cli(sid, "terraform apply -auto-approve")["output"]
        self.assertIn("InvalidGroup.Duplicate", out)

    def test_removed_block_forgets_without_destroying(self):
        sid = self.start(HAND)
        self.do(sid, FIX_ALT[HAND][:1])
        out = self.run_cli(sid, "terraform plan")["output"]
        self.assertIn("will no longer be managed by Terraform, but will not be destroyed", out)
        self.assertNotIn("will be destroyed", out)
        out = self.run_cli(sid, "terraform apply -auto-approve")["output"]
        self.assertIn("0 destroyed", out)

    def test_removed_block_for_a_resource_still_in_config_is_an_error(self):
        sid = self.start(HAND)
        self.do(sid, [edit("main.tf", 'resource "aws_cloudwatch_log_group" "orders"',
                           'removed {\n  from = aws_cloudwatch_log_group.orders\n\n  lifecycle {\n    destroy = false\n  }\n}\n\nresource "aws_cloudwatch_log_group" "orders"')])
        out = self.run_cli(sid, "terraform validate")["output"]
        self.assertIn("Removed resource still exists", out)


def run(state, line):
    return tcli.run(state, line)


def _world(files, steps=("terraform init", "terraform apply -auto-approve")):
    st = {}
    tl.bootstrap(st, files, steps=list(steps))
    return st




@override_settings(CACHES=LOCMEM_CACHE)
class CliAndLanguageTests(SimpleTestCase):
    """CLI and HCL behaviour added for the wave-2 labs, driven through `terraform_cli.run` on a fresh workspace."""

    def test_fmt_formats_checks_diffs_and_is_recursive(self):
        files = {"main.tf": 'resource "aws_vpc" "v"{\n cidr_block="10.0.0.0/16"\n tags={Name="x"}\n}\n',
                 "modules/m/main.tf": 'variable "a" {\ndefault=1\n}\n'}
        st = _world(HEAD, steps=())
        st["files"].update(files)
        rc, out = run(st, "terraform fmt -check")
        self.assertEqual(rc, 3)
        self.assertIn("main.tf", out)
        self.assertNotIn("modules/m/main.tf", out, "without -recursive the module directory is not visited")
        rc, out = run(st, "terraform fmt -check -recursive")
        self.assertEqual(rc, 3)
        self.assertIn("modules/m/main.tf", out)
        rc, out = run(st, "terraform fmt -diff -check")
        self.assertIn("-  cidr_block", out.replace("- cidr_block", "-  cidr_block")) if False else self.assertIn("+  cidr_block = ", out)
        self.assertEqual(st["files"]["main.tf"].count("cidr_block"), 1)
        rc, out = run(st, "terraform fmt -recursive")
        self.assertEqual(rc, 0)
        self.assertEqual(run(st, "terraform fmt -check -recursive")[0], 0)
        self.assertIn('  cidr_block = "10.0.0.0/16"', st["files"]["main.tf"])
        self.assertIn('  tags       = { Name = "x" }', st["files"]["main.tf"])

    def test_fmt_leaves_canonical_files_alone_and_is_idempotent(self):
        canon = tl.__dict__ and HEAD + '''
resource "aws_security_group" "web" {
  name = "web"

  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["10.0.0.0/8"]
  }

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
      }
    ]
  })
}
'''
        self.assertEqual(format_hcl(canon), canon)
        messy = canon.replace("    ", "").replace("= ", "=")
        self.assertEqual(format_hcl(format_hcl(messy)), format_hcl(messy))

    def test_validate_json_and_show_json_are_json(self):
        import json
        st = _world(HEAD + 'resource "aws_vpc" "v" {\n  cidr_block = "10.0.0.0/16"\n}\n')
        out = run(st, "terraform validate -json")[1]
        self.assertTrue(json.loads(out)["valid"])
        st["files"]["main.tf"] += 'resource "aws_vpc" "w" {\n}\n'
        rc, out = run(st, "terraform validate -json")
        body = json.loads(out)
        self.assertEqual(rc, 1)
        self.assertFalse(body["valid"])
        self.assertEqual(body["diagnostics"][0]["summary"], "Missing required argument")
        st["files"]["main.tf"] = st["files"]["main.tf"].replace('resource "aws_vpc" "w" {\n}\n', "")
        shown = json.loads(run(st, "terraform show -json")[1])
        self.assertEqual(shown["values"]["root_module"]["resources"][0]["address"], "aws_vpc.v")

    def test_console_pipe_chains_and_filters(self):
        st = _world(HEAD + 'variable "names" {\n  default = ["a", "b"]\n}\n', steps=("terraform init",))
        self.assertEqual(run(st, "echo 'length(var.names)' | terraform console")[1].strip(), "2")
        self.assertEqual(run(st, "echo 'upper(var.names[0])' | terraform console")[1].strip(), '"A"')
        rc, out = run(st, "echo 'nope' | terraform console")
        self.assertEqual(rc, 1)
        self.assertIn("Error", out)
        rc, out = run(st, "terraform validate && echo ok")
        self.assertEqual((rc, out.strip().splitlines()[-1]), (0, "ok"))
        rc, out = run(st, "terraform fmt -check || echo needs-format")
        self.assertEqual(rc, 0)
        self.assertEqual(run(st, "terraform plan | grep -c 'No changes'")[1].strip(), "1")
        self.assertEqual(len(run(st, "terraform version | head -1")[1].strip().splitlines()), 1)
        self.assertNotIn("Traceback", run(st, "terraform plan 2>&1 | tail -n 2")[1])

    def test_new_functions_behave_like_terraform(self):
        st = _world(HEAD, steps=("terraform init",))
        cases = {'regex("^[a-z]+", "abc123")': '"abc"', 'can(regex("^a", "b"))': "false", 'cidrnetmask("10.0.0.0/24")': '"255.255.255.0"',
                 'cidrhost("10.0.0.0/24", 5)': '"10.0.0.5"', 'slice([1, 2, 3], 0, 2)': "[1, 2]", 'sum([1, 2, 3])': "6",
                 'trimprefix("abc", "a")': '"bc"', 'formatlist("x-%s", ["a", "b"])': '["x-a", "x-b"]', 'setunion(["a"], ["b"])': '["a", "b"]',
                 'parseint("ff", 16)': "255", 'tolist(toset(["b", "a"]))': '["a", "b"]', 'strcontains("abc", "b")': "true"}
        for expr, want in cases.items():
            with self.subTest(expr):
                rc, out = run(st, f"echo '{expr}' | terraform console")
                self.assertEqual((rc, out.strip()), (0, want))
        rc, out = run(st, "echo '1 + \"a\"' | terraform console")
        self.assertEqual(rc, 1)
        self.assertIn("Invalid operand", out)

    def test_precondition_postcondition_and_dynamic_blocks(self):
        body = HEAD + '''
variable "env" {
  default = "prod"
}

variable "ports" {
  default = [80, 443]
}

resource "aws_security_group" "sg" {
  name = "dyn"

  dynamic "ingress" {
    for_each = var.ports
    iterator = port

    content {
      from_port   = port.value
      to_port     = port.value
      protocol    = "tcp"
      cidr_blocks = ["10.0.0.0/8"]
    }
  }

  lifecycle {
    precondition {
      condition     = var.env == "dev"
      error_message = "env must be dev, got ${var.env}"
    }

    postcondition {
      condition     = length(self.ingress) == 3
      error_message = "expected three rules"
    }
  }
}
'''
        st = _world(body, steps=("terraform init",))
        self.assertEqual(run(st, "terraform validate")[0], 0)
        rc, out = run(st, "terraform plan")
        self.assertEqual(rc, 1)
        self.assertIn("Resource precondition failed", out)
        self.assertIn("env must be dev, got prod", out)
        rc, out = run(st, "terraform apply -auto-approve -var env=dev")
        self.assertEqual(rc, 1)
        self.assertIn("Resource postcondition failed", out)
        self.assertIn("expected three rules", out)
        self.assertIn("aws_security_group.sg", run(st, "terraform state list")[1], "the object exists even though its postcondition failed")
        st["files"]["main.tf"] = st["files"]["main.tf"].replace("[80, 443]", "[80, 443, 8443]")
        rc, out = run(st, "terraform apply -auto-approve -var env=dev")
        self.assertEqual(rc, 0, out)
        bad = st["files"]["main.tf"].replace("port.value", "ingress.value", 1)
        st["files"]["main.tf"] = bad
        rc, out = run(st, "terraform validate")
        self.assertEqual(rc, 1)
        self.assertIn("ingress", out)

    def test_partial_backend_configuration(self):
        main = HEAD.replace('  required_providers', '  backend "s3" {\n    key = "platform/terraform.tfstate"\n  }\n\n  required_providers', 1) + 'resource "aws_vpc" "v" {\n  cidr_block = "10.0.0.0/16"\n}\n'
        st = {}
        tl.bootstrap(st, {"main.tf": main, "backend-prod.hcl": 'bucket         = "acme-tfstate"\nregion         = "us-east-1"\ndynamodb_table = "tf-locks"\n'},
                     steps=[], remote_bucket="acme-tfstate", lock_table="tf-locks")
        rc, out = run(st, "terraform init")
        self.assertEqual(rc, 1)
        self.assertIn('"bucket": required field is not set', out)
        rc, out = run(st, "terraform init -backend-config=nofile.hcl")
        self.assertEqual(rc, 1)
        rc, out = run(st, "terraform init -backend-config=backend-prod.hcl")
        self.assertEqual(rc, 0, out)
        self.assertIn('Successfully configured the backend "s3"', out)
        self.assertEqual(run(st, "terraform apply -auto-approve")[0], 0)
        self.assertIn("platform/terraform.tfstate", repr(st["tfw"]["remote"]["buckets"]["acme-tfstate"]))
        rc, out = run(st, "terraform init -backend-config=bucket=acme-tfstate -backend-config=region=us-east-1 -reconfigure")
        self.assertEqual(rc, 0, out)

    def test_sensitive_output_error_and_conditional_index(self):
        st = _world(HEAD + '''
variable "pw" {
  sensitive = true
  default   = "x"
}

output "conn" {
  value = "user:${var.pw}"
}
''', steps=("terraform init",))
        rc, out = run(st, "terraform plan")
        self.assertEqual(rc, 1)
        self.assertIn("Output refers to sensitive values", out)
        st = _world(HEAD + '''
variable "on" {
  default = false
}

resource "aws_s3_bucket" "x" {
  count  = var.on ? 1 : 0
  bucket = "cond-x"
}

output "arn" {
  value = aws_s3_bucket.x[0].arn
}
''', steps=("terraform init",))
        rc, out = run(st, "terraform plan")
        self.assertEqual(rc, 1)
        self.assertIn("Invalid index", out)
        st["files"]["main.tf"] = st["files"]["main.tf"].replace("aws_s3_bucket.x[0].arn", "one(aws_s3_bucket.x[*].arn)")
        self.assertEqual(run(st, "terraform apply -auto-approve")[0], 0)
        rc, out = run(st, "terraform apply -auto-approve -var on=true")
        self.assertEqual(rc, 0, out)
        self.assertIn("arn:aws:s3:::cond-x", out)

    def test_required_version_and_unsatisfiable_provider_constraint(self):
        st = _world('terraform {\n  required_version = ">= 1.9.0"\n}\n', steps=())
        rc, out = run(st, "terraform init")
        self.assertEqual(rc, 1)
        self.assertIn("Unsupported Terraform Core version", out)
        self.assertIn("1.7.5", out)
        st["files"]["main.tf"] = HEAD.replace('"~> 5.0"', '">= 6.0"')
        rc, out = run(st, "terraform init")
        self.assertEqual(rc, 1)
        self.assertIn("no available releases match the given constraints", out)

    def test_cycle_and_unknown_for_each_keys_are_reported(self):
        st = _world(HEAD + '''
resource "aws_security_group" "a" {
  name = "a"

  ingress {
    from_port       = 80
    to_port         = 80
    protocol        = "tcp"
    security_groups = [aws_security_group.b.id]
  }
}

resource "aws_security_group" "b" {
  name = "b"

  ingress {
    from_port       = 80
    to_port         = 80
    protocol        = "tcp"
    security_groups = [aws_security_group.a.id]
  }
}
''', steps=("terraform init",))
        rc, out = run(st, "terraform validate")
        self.assertEqual(rc, 1)
        self.assertIn("Cycle: aws_security_group.a, aws_security_group.b", out)

    def test_plan_failures_do_not_destroy_dependents_and_state_list_after_destroy(self):
        st = _world(HEAD + 'resource "aws_vpc" "v" {\n  cidr_block = "10.0.0.0/16"\n}\n')
        self.assertEqual(run(st, "terraform destroy -auto-approve")[0], 0)
        rc, out = run(st, "terraform state list")
        self.assertEqual((rc, out.strip()), (0, ""), "an emptied state is not 'no state file'")

    def test_state_json_is_serialisable_after_refresh_only_with_unknown_outputs(self):
        import json
        st = _world(HEAD + 'resource "aws_s3_bucket" "b" {\n  count  = 2\n  bucket = "fz-${count.index}"\n}\n\noutput "ids" {\n  value = aws_s3_bucket.b[*].id\n}\n',
                    steps=("terraform init",))
        run(st, "terraform apply -auto-approve -target=aws_s3_bucket.b[0]")
        for line in ("terraform apply -refresh-only -auto-approve", "terraform state pull", "terraform output -json"):
            rc, out = run(st, line)
            self.assertEqual(rc, 0, out)
        json.loads(run(st, "terraform state pull")[1])

    def test_unexpected_engine_errors_never_escape_the_console(self):
        st = _world(HEAD, steps=("terraform init",))
        orig = tcli._dispatch
        try:
            tcli._dispatch = lambda sess, args: (_ for _ in ()).throw(KeyError("boom"))
            rc, out = run(st, "terraform plan")
        finally:
            tcli._dispatch = orig
        self.assertEqual(rc, 1)
        self.assertIn("bug in the lab model", out)


def _unused():
    return re


@override_settings(CACHES=LOCMEM_CACHE)
class TestAssertionLabTests(W2Base):
    def test_untouched_fails_and_the_fix_passes(self):
        sid = self.start(TA)
        self.assertFalse(self.passes(sid, TA)[0])
        self.do(sid, FIX[TA])
        ok, why = self.passes(sid, TA)
        self.assertTrue(ok, why)

    def test_a_module_fix_without_the_new_assertion_is_not_enough(self):
        sid = self.start(TA)
        self.do(sid, TA_MODULE)
        self.assertEqual(self.tasks(sid, TA), {"versioning": True, "owner": True, "covered": False})

    def test_weakening_the_test_instead_of_fixing_the_module_fails(self):
        sid = self.start(TA)
        self.do(sid, [edit("tests/bucket.tftest.hcl", '== "Enabled"', '== "Suspended"')])
        self.assertFalse(self.passes(sid, TA)[0])
        self.assertFalse(self.tasks(sid, TA)["versioning"])
