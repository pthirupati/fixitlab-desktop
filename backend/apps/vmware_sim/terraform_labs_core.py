"""Terraform labs, family 1: reading a plan and the state it came from.

force-new replacement, variable validation and type errors, drift (revert vs accept), importing an unmanaged object,
prevent_destroy, and a KMS key policy. Every task is a predicate over files / state / cloud / a scratch plan.
"""

from __future__ import annotations

import json

from . import terraform_core as core
from . import terraform_labs as tl
from .terraform_graded import Probe, pred
from .terraform_labs import LABS, LIMITATIONS, OLD_AMI, bootstrap, record_ids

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
INIT_APPLY = ["terraform init", "terraform apply -auto-approve"]


def _no(p: Probe, why: str) -> tuple[bool, str]:
    return False, why


# ── 1. a routine plan wants to replace the production server ───────────────────

AMI_BEFORE = HEAD + '''
data "aws_ami" "golden" {
  most_recent = true
  owners      = ["self"]

  filter {
    name   = "name"
    values = ["app-golden-*"]
  }
}

resource "aws_instance" "app" {
  ami           = data.aws_ami.golden.id
  instance_type = "t3.medium"
  subnet_id     = "subnet-0a1b2c3d4e5f6a7b8"

  tags = {
    Name = "orders-app"
    Env  = "prod"
  }
}

resource "aws_cloudwatch_log_group" "app" {
  name              = "/orders/app"
  retention_in_days = 30
}
'''
AMI_AFTER = AMI_BEFORE.replace('    Env  = "prod"\n', '    Env  = "prod"\n    CostCenter = "payments"\n')


def _ami_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        st["tfw"]["ami_registry"] = tl.ami_registry(True)       # a newer golden image was published after the instance launched
        record_ids(st, "aws_instance.app", "aws_cloudwatch_log_group.app")
    bootstrap(state, AMI_BEFORE, steps=INIT_APPLY, after=AMI_AFTER, registry=tl.ami_registry(False), mutate=mutate,
              runbook=("Ticket TF-2041. orders-app (i-... in state) runs the prod order API on a 200 GB local cache that is warmed over 6 hours.\n"
                       "Platform added a CostCenter tag to it. The pipeline's plan now shows the instance being destroyed and re-created. "
                       "Nobody asked for a new server: find out why and make the plan do only the tag change."))


def _ami_t1(p: Probe):
    pl = p.plan()
    if not pl.ok:
        return False, pl.why()
    bad = [a for a in pl.actions("replace", "delete") if a == "aws_instance.app"]
    return (not bad), "terraform plan still wants to destroy and re-create aws_instance.app" if bad else ""


def _ami_t2(p: Probe):
    r = p.res("aws_instance.app")
    if not r:
        return False, "aws_instance.app is not in the state"
    if (r["attrs"].get("tags") or {}).get("CostCenter") != "payments":
        return False, "the CostCenter=payments tag is not on the instance in state yet; apply the change"
    live = p.cloud("aws_instance", r["id"]) or {}
    return ((live.get("tags") or {}).get("CostCenter") == "payments"), "the real instance has no CostCenter tag"


def _ami_t3(p: Probe):
    r = p.res("aws_instance.app")
    if not r or r["id"] != tl.baseline_id(p.state, "aws_instance.app"):
        return False, "aws_instance.app is not the original instance any more (it was replaced)"
    if (p.cloud("aws_instance", r["id"]) or {}).get("ami") != OLD_AMI:
        return False, "the running instance's image was changed"
    pl = p.plan()
    return pl.clean, pl.why()


def _ami_keep(p: Probe):
    g = p.res("aws_cloudwatch_log_group.app")
    if not g or g["id"] != tl.baseline_id(p.state, "aws_cloudwatch_log_group.app"):
        return False, "the log group was touched: only the instance tag change was requested"
    return True, ""


LABS.register(
    "terraform-plan-unexpected-destroy", title="Plan wants to replace the production app server",
    ticket="A plan for a tag-only change shows aws_instance.app being destroyed and re-created. Keep the server and apply just the tag.",
    setup=_ami_setup,
    tasks=[
        ("no-replace", "terraform plan no longer proposes to destroy or replace aws_instance.app",
         "Run terraform plan and read what is marked 'forces replacement'. A data source that selects the newest image changes whenever a new image is published.",
         pred(_ami_t1)),
        ("tag-applied", "The CostCenter tag is applied to the existing instance",
         "Once the plan shows only an in-place update for the tag, apply it with terraform apply -auto-approve.", pred(_ami_t2)),
        ("same-server", "It is still the original instance (never replaced) and plan is clean",
         "Compare the instance id before and after; a clean plan after apply proves state, config and the real server agree.", pred(_ami_t3)),
    ],
    constraints=[pred(_ami_keep)],
    limitations=LIMITATIONS + ["Instance replacement is modelled as destroy then create with a new id; the 200 GB cache is not simulated."],
)


# ── 2. variable validation and type errors ─────────────────────────────────────

VAL_MAIN = HEAD + '''
resource "aws_s3_bucket" "assets" {
  bucket = "acme-assets-${var.environment}"
  tags   = merge(var.tags, { Environment = var.environment })
}

resource "aws_security_group" "web" {
  name        = "web-${var.environment}"
  description = "Web tier"

  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = var.allowed_cidrs
  }
}

resource "aws_instance" "app" {
  count                  = var.instance_count
  ami                    = "ami-0c55b159cbfafe1f0"
  instance_type          = "t3.micro"
  monitoring             = var.enable_monitoring
  vpc_security_group_ids = [aws_security_group.web.id]

  tags = {
    Name        = "app-${var.environment}-${count.index}"
    Environment = var.environment
  }
}
'''
VAL_VARS = '''variable "environment" {
  type        = string
  description = "Deployment environment"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of dev, staging or prod."
  }
}

variable "instance_count" {
  type        = number
  description = "Number of app servers"

  validation {
    condition     = var.instance_count >= 1 && var.instance_count <= 5
    error_message = "instance_count must be between 1 and 5."
  }
}

variable "allowed_cidrs" {
  type        = list(string)
  description = "Networks allowed to reach the web tier"

  validation {
    condition     = length(var.allowed_cidrs) > 0
    error_message = "At least one allowed CIDR is required."
  }
}

variable "enable_monitoring" {
  type = bool
}

variable "tags" {
  type    = map(string)
  default = {}
}
'''
VAL_TFVARS = '''environment       = "production"
instance_count    = 8
allowed_cidrs     = "10.20.0.0/16"
enable_monitoring = "yes"

tags = {
  owner = "platform"
}
'''


def _val_setup(state: dict) -> None:
    bootstrap(state, {"main.tf": VAL_MAIN, "variables.tf": VAL_VARS, "terraform.tfvars": VAL_TFVARS}, steps=["terraform init"],
              runbook=("Ticket TF-2310. Deploy the PROD stack of the web tier: environment prod, three app servers, HTTPS only from the 10.20.0.0/16 corporate network, "
                       "detailed monitoring on.\nThe values live in terraform.tfvars. The variable rules in variables.tf are the platform's guard rails: they must keep rejecting bad input."))


def _val_t1(p: Probe):
    pl = p.plan()
    return pl.ok, pl.why()


def _val_t2(p: Probe):
    insts = [a for a in p.addrs() if a.startswith("aws_instance.app[")]
    if len(insts) != 3:
        return False, f"{len(insts)} app servers exist; the prod stack needs exactly 3"
    for a in insts:
        if (p.res(a)["attrs"].get("tags") or {}).get("Environment") != "prod":
            return False, f"{a} is not tagged Environment=prod"
    if not p.res("aws_s3_bucket.assets") or p.res("aws_s3_bucket.assets")["id"] != "acme-assets-prod":
        return False, "the acme-assets-prod bucket does not exist"
    return True, ""


def _val_t3(p: Probe):
    sg = p.res("aws_security_group.web")
    if not sg:
        return False, "the web security group is not deployed"
    live = p.cloud("aws_security_group", sg["id"]) or {}
    cidrs = sorted(c for rule in live.get("ingress") or [] for c in rule.get("cidr_blocks") or [])
    if cidrs != ["10.20.0.0/16"]:
        return False, f"the security group admits {cidrs}; only 10.20.0.0/16 may reach HTTPS"
    for a in [x for x in p.addrs() if x.startswith("aws_instance.app[")]:
        if p.res(a)["attrs"].get("monitoring") is not True:
            return False, f"{a} does not have detailed monitoring on"
    pl = p.plan()
    return pl.clean, pl.why()


def _val_guard(p: Probe):
    cfg = core.load_config(p.files())
    decls = cfg.root.variables
    probes = {"environment": ("production", "prod"), "instance_count": (8, 3), "allowed_cidrs": ([], ["10.0.0.0/8"])}
    for name, (bad, good) in probes.items():
        d = decls.get(name)
        if d is None or not d.validations:
            return False, f"the validation rule on var.{name} was removed: it must keep rejecting bad input"
        try:
            core.check_var_validations(d, bad, False)
            return False, f"var.{name} now accepts {bad!r}: the guard rail was weakened"
        except core.TFError:
            pass
        try:
            core.check_var_validations(d, good, False)
        except core.TFError:
            return False, f"var.{name} now rejects the valid value {good!r}"
    return True, ""


LABS.register(
    "tf-variable-validation-types", title="Plan fails on variable type and validation errors",
    ticket="terraform plan refuses the prod values in terraform.tfvars. Fix the values, not the guard rails, and deploy the prod stack.",
    setup=_val_setup,
    tasks=[
        ("plan-runs", "terraform plan accepts the variable values (no type or validation errors)",
         "Read every 'Invalid value' error: type errors name the variable and the type it needs; validation errors quote the rule's own message.", pred(_val_t1)),
        ("deployed", "The prod stack is deployed: 3 app servers tagged prod and the acme-assets-prod bucket",
         "After the plan works, apply it. The environment value must be one the rule allows and must be the prod one.", pred(_val_t2)),
        ("converged", "HTTPS is open only to 10.20.0.0/16, monitoring is on, and plan is clean",
         "allowed_cidrs is a list of strings, enable_monitoring a bool. Run a final plan to confirm there is nothing left to do.", pred(_val_t3)),
    ],
    constraints=[pred(_val_guard)],
    limitations=LIMITATIONS + ["Only the validation rules' use of var.<own name> is supported; cross-variable validation (Terraform 1.9+) is not."],
)


# ── 3. drift: revert the unapproved change, keep the approved one ──────────────

DRIFT_MAIN = HEAD + '''
resource "aws_security_group" "web" {
  name        = "web-sg"
  description = "Web tier"

  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["10.0.0.0/8"]
    description = "HTTPS from the corporate network"
  }
}

resource "aws_instance" "web" {
  ami                    = "ami-0c55b159cbfafe1f0"
  instance_type          = "t3.medium"
  vpc_security_group_ids = [aws_security_group.web.id]

  tags = {
    Name = "web-1"
  }
}
'''


def _drift_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        cloud = tl.cloud_of(st)
        sg_id = (Probe(st).res("aws_security_group.web") or {})["id"]
        row = cloud.read("aws_security_group", sg_id)
        cloud.mutate("aws_security_group", sg_id, ingress=list(row["ingress"]) + [
            {"from_port": 22, "to_port": 22, "protocol": "tcp", "cidr_blocks": ["0.0.0.0/0"], "description": "temp debugging", "security_groups": []}])
        iid = (Probe(st).res("aws_instance.web") or {})["id"]
        cloud.mutate("aws_instance", iid, instance_type="t3.large")
        record_ids(st, "aws_security_group.web", "aws_instance.web")
    bootstrap(state, DRIFT_MAIN, steps=INIT_APPLY, mutate=mutate,
              runbook=("Ticket TF-2198. The nightly drift report flags two changes made in the console since the last apply:\n"
                       "  1. web-1 was resized t3.medium -> t3.large during incident INC-4412. The change was APPROVED and must be kept.\n"
                       "  2. Port 22 was opened to 0.0.0.0/0 on web-sg 'for debugging'. Security did NOT approve it: it must go.\n"
                       "Reconcile Terraform with reality accordingly: no server may be replaced."))


def _drift_t1(p: Probe):
    sg = p.res("aws_security_group.web")
    if not sg:
        return False, "web-sg is missing from the state"
    live = p.cloud("aws_security_group", sg["id"]) or {}
    open_world = [r for r in live.get("ingress") or [] if "0.0.0.0/0" in (r.get("cidr_blocks") or [])]
    return (not open_world), "the real security group still allows 0.0.0.0/0 (port 22): Terraform has not reverted it yet"


def _drift_t2(p: Probe):
    web = p.res("aws_instance.web")
    if not web or web["id"] != tl.baseline_id(p.state, "aws_instance.web"):
        return False, "web-1 was replaced instead of kept"
    live = p.cloud("aws_instance", web["id"]) or {}
    if live.get("instance_type") != "t3.large":
        return False, "the approved t3.large resize was reverted: record it in the configuration before applying"
    pl = p.plan()
    if "aws_instance.web" in pl.actions():
        return False, "the configuration still disagrees with the instance size: plan would change aws_instance.web"
    return True, ""


def _drift_t3(p: Probe):
    sg = p.res("aws_security_group.web")
    live = (p.cloud("aws_security_group", sg["id"]) if sg else None) or {}
    ports = [r.get("from_port") for r in live.get("ingress") or []]
    if 443 not in ports:
        return False, "the HTTPS rule must stay on the security group"
    pl = p.plan()
    return pl.clean, pl.why()


def _drift_keep(p: Probe):
    sg = p.res("aws_security_group.web")
    if not sg or sg["id"] != tl.baseline_id(p.state, "aws_security_group.web"):
        return False, "the security group was replaced: it must be updated in place"
    return True, ""


LABS.register(
    "tf-drift-revert-open-sg", title="Console drift: revert the open SSH rule, keep the approved resize",
    ticket="Two console edits drifted from code. Revert the unapproved SSH-to-the-world rule; keep the approved t3.large size and make code say so.",
    setup=_drift_setup,
    tasks=[
        ("ssh-closed", "The unapproved 0.0.0.0/0 rule is gone from the real security group",
         "terraform plan -refresh-only shows what changed outside Terraform. Whatever you do next, the plan decides whether the rule is kept or removed.", pred(_drift_t1)),
        ("resize-kept", "The approved t3.large size is kept on the original server and recorded in code",
         "A plan reverts every difference between code and reality. Make the code match the approved resize first, then apply.", pred(_drift_t2)),
        ("converged", "HTTPS rule intact and plan is clean",
         "After the apply, run terraform plan once more; a clean plan means code, state and the real account agree.", pred(_drift_t3)),
    ],
    constraints=[pred(_drift_keep)],
    limitations=LIMITATIONS,
)


# ── 4. import a bucket created by hand ──────────────────────────────────────────

IMP_BEFORE = HEAD + '''
resource "aws_cloudwatch_log_group" "reports" {
  name              = "/reports/exporter"
  retention_in_days = 14
}
'''
IMP_AFTER = IMP_BEFORE + '''
resource "aws_s3_bucket" "reports" {
  bucket = "acme-reports-prod"

  tags = {
    Team = "analytics"
    Env  = "prod"
  }
}
'''


def _imp_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        cloud = tl.cloud_of(st)
        cloud.create("aws_s3_bucket", {"bucket": "acme-reports-prod", "tags": {"Team": "analytics"}}, "console")
        cloud.mutate("aws_s3_bucket", "acme-reports-prod", creation_date="2025-11-02T09:14:00Z")
        record_ids(st, "aws_cloudwatch_log_group.reports")
    bootstrap(state, IMP_BEFORE, steps=INIT_APPLY, after=IMP_AFTER, mutate=mutate,
              runbook=("Ticket TF-2255. The analytics team created the bucket acme-reports-prod by hand last year and it holds 3 years of report archives. "
                       "Platform added it to Terraform, but terraform apply now fails. The bucket and its data must survive: bring it under Terraform management "
                       "and let Terraform add the Env=prod tag."))


def _imp_t1(p: Probe):
    r = p.res("aws_s3_bucket.reports")
    if not r:
        return False, "aws_s3_bucket.reports is not in the state: Terraform is not managing the existing bucket yet"
    return r["id"] == "acme-reports-prod", f"the state tracks {r['id']!r}, not the existing acme-reports-prod bucket"


def _imp_t2(p: Probe):
    live = p.cloud("aws_s3_bucket", "acme-reports-prod") or {}
    tags = live.get("tags") or {}
    if tags.get("Env") != "prod":
        return False, "the real bucket does not have the Env=prod tag yet"
    return tags.get("Team") == "analytics", "the Team tag was lost"


def _imp_t3(p: Probe):
    live = p.cloud("aws_s3_bucket", "acme-reports-prod")
    if not live or not live.get("creation_date"):
        return False, "the original bucket (with its archives) is gone: it was deleted and re-created"
    pl = p.plan()
    return pl.clean, pl.why()


def _imp_keep(p: Probe):
    g = p.res("aws_cloudwatch_log_group.reports")
    return bool(g and g["id"] == tl.baseline_id(p.state, "aws_cloudwatch_log_group.reports")), "the unrelated log group was disturbed"


LABS.register(
    "terraform-import-drift", title="Apply fails: the bucket already exists outside Terraform",
    ticket="terraform apply fails with BucketAlreadyOwnedByYou for acme-reports-prod. Adopt the existing bucket into state; never re-create it.",
    setup=_imp_setup,
    tasks=[
        ("adopted", "The existing acme-reports-prod bucket is tracked by aws_s3_bucket.reports in state",
         "Terraform can only manage what is in its state. terraform import ADDRESS ID (or an import block) records an existing object without creating it.", pred(_imp_t1)),
        ("tag-applied", "The Env=prod tag from the configuration is applied and the Team tag is kept",
         "After importing, plan shows what differs between the real bucket and the code: only the missing tag should be an in-place update.", pred(_imp_t2)),
        ("converged", "The original bucket is intact and plan is clean",
         "Confirm with a final plan; the bucket must be the original object, never destroyed and re-created.", pred(_imp_t3)),
    ],
    constraints=[pred(_imp_keep)],
    limitations=LIMITATIONS,
)


# ── 5. prevent_destroy ────────────────────────────────────────────────────────────

DB_BEFORE = HEAD + '''
variable "db_password" {
  type      = string
  sensitive = true
  default   = "lab-placeholder-not-a-secret"
}

resource "aws_db_instance" "main" {
  identifier              = "orders-db"
  engine                  = "postgres"
  engine_version          = "15.4"
  instance_class          = "db.t3.medium"
  allocated_storage       = 100
  username                = "orders"
  password                = var.db_password
  backup_retention_period = 7
  skip_final_snapshot     = false

  lifecycle {
    prevent_destroy = true
  }
}
'''
DB_AFTER = DB_BEFORE.replace('identifier              = "orders-db"', 'identifier              = "orders-db-prod"').replace('db.t3.medium', 'db.t3.large')


def _db_setup(state: dict) -> None:
    bootstrap(state, DB_BEFORE, steps=INIT_APPLY, after=DB_AFTER, mutate=lambda st: record_ids(st, "aws_db_instance.main"),
              runbook=("Ticket TF-2377. Two edits are waiting in main.tf: (1) instance_class db.t3.medium -> db.t3.large for month-end load (approved), "
                       "(2) identifier renamed orders-db -> orders-db-prod to match the new naming standard (a cosmetic request from a review comment).\n"
                       "terraform plan now errors. The database holds production orders: it must not be destroyed, and its protection must stay."))


def _db_t1(p: Probe):
    pl = p.plan()
    if not pl.ok:
        return False, pl.why()
    bad = pl.actions("replace", "delete")
    return (not any(a == "aws_db_instance.main" for a in bad)), "terraform plan still wants to replace aws_db_instance.main"


def _db_t2(p: Probe):
    r = p.res("aws_db_instance.main")
    if not r or r["id"] != tl.baseline_id(p.state, "aws_db_instance.main"):
        return False, "the database was replaced instead of resized in place"
    live = p.cloud("aws_db_instance", r["id"]) or {}
    return live.get("instance_class") == "db.t3.large", "the real database is not on db.t3.large yet; apply the resize"


def _db_t3(p: Probe):
    cfg = core.load_config(p.files())
    rb = cfg.root.resources.get("aws_db_instance.main")
    guard = rb is not None and (rb.lifecycle.get("prevent_destroy") is not None and rb.lifecycle["prevent_destroy"].expr == ("lit", True))
    if not guard:
        return False, "lifecycle { prevent_destroy = true } was removed from aws_db_instance.main"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "terraform-plan-destroy-protection", title="Plan errors: Instance cannot be destroyed",
    ticket="terraform plan fails with 'Instance cannot be destroyed' on the production database. Apply the approved resize without replacing it.",
    setup=_db_setup,
    tasks=[
        ("plan-works", "terraform plan succeeds and does not replace aws_db_instance.main",
         "Read which attribute 'forces replacement'. Renaming a database identifier means a new database; decide whether that edit is worth it.", pred(_db_t1)),
        ("resized", "The approved db.t3.large resize is applied in place to the original database",
         "Changing instance_class is an in-place update. Apply it and check the instance id did not change.", pred(_db_t2)),
        ("protected", "prevent_destroy is still in place and plan is clean",
         "The guard rail exists for exactly this accident; keep it, and finish with a clean plan.", pred(_db_t3)),
    ],
    limitations=LIMITATIONS + ["RDS modifications are applied immediately in the model; maintenance windows and downtime are not simulated."],
)


# ── 6. KMS key policy that locks out the administrators ───────────────────────

KMS_MAIN = HEAD + '''
data "aws_caller_identity" "current" {}

resource "aws_kms_key" "data" {
  description             = "orders data encryption key"
  deletion_window_in_days = 30
  enable_key_rotation     = true

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowAppRuntime"
        Effect    = "Allow"
        Principal = { AWS = "arn:aws:iam::123456789012:role/app-runtime" }
        Action    = ["kms:Decrypt", "kms:GenerateDataKey"]
        Resource  = "*"
      }
    ]
  })
}

resource "aws_kms_alias" "data" {
  name          = "alias/orders-data"
  target_key_id = aws_kms_key.data.key_id
}
'''
ROOT_ARN = "arn:aws:iam::123456789012:root"


def _kms_setup(state: dict) -> None:
    bootstrap(state, {"main.tf": KMS_MAIN}, steps=INIT_APPLY, mutate=lambda st: record_ids(st, "aws_kms_key.data", "aws_kms_alias.data"),
              runbook=("Ticket TF-2402. Nobody can administer the orders KMS key: IAM policies are ignored for it because its key policy only names the app role.\n"
                       "Restore administration through the account root principal. The application role must keep its Decrypt and GenerateDataKey access, "
                       "and the key (which protects 40 TB of data) must never be re-created."))


def _policy_statements(doc: str | None) -> list[dict]:
    try:
        d = json.loads(doc or "{}")
    except (TypeError, ValueError):
        return []
    st = d.get("Statement") or []
    return st if isinstance(st, list) else [st]


def _grants(statements: list[dict], principal: str, action: str) -> bool:
    for s in statements:
        if s.get("Effect") != "Allow":
            continue
        pr = (s.get("Principal") or {}).get("AWS")
        pr = pr if isinstance(pr, list) else [pr]
        acts = s.get("Action")
        acts = acts if isinstance(acts, list) else [acts]
        if principal in pr and (action in acts or "kms:*" in acts):
            return True
    return False


def _kms_t1(p: Probe):
    pl = p.plan()
    if not pl.ok:
        return False, pl.why()
    ch = next((c for c in pl.changes if c["addr"] == "aws_kms_key.data"), None)
    if not ch:
        return False, "aws_kms_key.data is missing from the configuration"
    return (_grants(_policy_statements(ch["after"].get("policy")), ROOT_ARN, "kms:*"),
            "the key policy in code does not grant arn:aws:iam::123456789012:root kms:*")


def _kms_t2(p: Probe):
    r = p.res("aws_kms_key.data")
    live = (p.cloud("aws_kms_key", r["id"]) if r else None) or {}
    return (_grants(_policy_statements(live.get("policy")), ROOT_ARN, "kms:*"),
            "the real key's policy still does not let the account root administer it: apply the corrected policy")


def _kms_t3(p: Probe):
    r = p.res("aws_kms_key.data")
    if not r or r["id"] != tl.baseline_id(p.state, "aws_kms_key.data"):
        return False, "the key was replaced: it must be updated in place"
    live = p.cloud("aws_kms_key", r["id"]) or {}
    stm = _policy_statements(live.get("policy"))
    if not _grants(stm, ROOT_ARN, "kms:*"):
        return False, "the real key still lacks the account-root statement"
    if not (_grants(stm, "arn:aws:iam::123456789012:role/app-runtime", "kms:Decrypt")
            and _grants(stm, "arn:aws:iam::123456789012:role/app-runtime", "kms:GenerateDataKey")):
        return False, "the app-runtime role lost its Decrypt/GenerateDataKey access"
    pl = p.plan()
    return pl.clean, pl.why()


def _kms_alias(p: Probe):
    a = p.res("aws_kms_alias.data")
    k = p.res("aws_kms_key.data")
    if not a or not k:
        return False, "the key alias or the key is missing from the state"
    return a["id"] == "alias/orders-data" and a["attrs"].get("target_key_id") == k["id"], "alias/orders-data no longer points at the orders key"


LABS.register(
    "aws-kms-key-lockout", title="KMS key policy locked out the administrators",
    ticket="The orders KMS key policy lost the account-root statement, so no one can administer it. Restore it in code and apply, keeping app access.",
    setup=_kms_setup,
    tasks=[
        ("policy-in-code", "The key policy in code grants the account root kms:*",
         "A key policy is a resource policy: IAM only works for a key whose policy allows the account root (arn:aws:iam::<account>:root) to delegate. Add that statement.", pred(_kms_t1)),
        ("policy-applied", "The corrected policy is applied to the real key",
         "Plan should show an in-place update to aws_kms_key.data (a policy change never replaces a key). Apply it.", pred(_kms_t2)),
        ("app-kept", "The app role keeps Decrypt and GenerateDataKey, the key was not replaced, and plan is clean",
         "Add a statement rather than replacing the existing one; confirm with a final plan.", pred(_kms_t3)),
    ],
    constraints=[pred(_kms_alias)],
    limitations=LIMITATIONS + ["AWS's lockout safety check on key policies (bypass_policy_lockout_safety_check) is not modelled; IAM evaluation is not simulated, the policy document itself is graded."],
)
