"""Terraform labs, family 5: the language, the backend and the CLI workflow.

workspace-specific sizing, partial backend configuration, module `for_each` outputs, `required_version` and provider
constraints, a dependency cycle, `for_each` keys unknown until apply, `dynamic` blocks, validation rules with `regex` and
`cidrnetmask`, preconditions, conditional resources, `terraform fmt` as a CI gate, a partly failed apply, a data source
that matches nothing, and an output that refers to a sensitive value.
"""

from __future__ import annotations

import copy
import re

from . import terraform_cli as cli
from . import terraform_core as core
from . import terraform_labs as tl
from .terraform_fmt import format_hcl
from .terraform_graded import Probe, pred
from .terraform_labs import LABS, LIMITATIONS, bootstrap, record_ids
from .terraform_labs_ops import head

INIT_APPLY = ["terraform init", "terraform apply -auto-approve"]
IMG = "ami-0c55b159cbfafe1f0"
SUBNET = "subnet-0a1b2c3d4e5f6a7b8"


def _cfg(p: Probe) -> "core.Config":
    return core.load_config(p.files())


def _ids(p: Probe) -> dict:
    return (p.state["tfw"].get("lab") or {}).get("ids", {})


def _live_sg(p: Probe, addr: str, ws: str | None = None) -> dict:
    r = p.res(addr, ws)
    return (p.cloud("aws_security_group", r["id"]) if r else None) or {}


# ── 1. workspace-specific sizing ──────────────────────────────────────────────────

WS_MAIN = head() + f'''
locals {{
  sizes = {{
    dev  = "t3.small"
    prod = "t3.large"
  }}
}}

resource "aws_instance" "app" {{
  ami           = "{IMG}"
  instance_type = local.sizes[terraform.workspace]
  subnet_id     = "{SUBNET}"

  tags = {{
    Name = "app-${{terraform.workspace}}"
  }}
}}
'''


def _ws_setup(state: dict) -> None:
    steps = ["terraform init", "terraform workspace new prod", "terraform apply -auto-approve", "terraform workspace new dev", "terraform apply -auto-approve"]

    def mutate(st: dict) -> None:
        for ws in ("dev", "prod"):
            record_ids(st, "aws_instance.app", ws=ws)
    bootstrap(state, WS_MAIN, steps=steps, mutate=mutate, workspace="dev",
              runbook=("Ticket TF-2571. The app stack runs in two workspaces, dev (t3.small) and prod (t3.large), sized by a map keyed by workspace name. "
                       "Add a third environment, staging, as its own workspace with a t3.medium instance. You are in the dev workspace now.\n"
                       "Dev and prod must not change."))


def _ws_t1(p: Probe):
    r = p.res("aws_instance.app", "staging")
    return (bool(r)), "the staging workspace has no aws_instance.app yet (create the workspace and apply there)"


def _ws_t2(p: Probe):
    r = p.res("aws_instance.app", "staging")
    live = (p.cloud("aws_instance", r["id"]) if r else None) or {}
    if live.get("instance_type") != "t3.medium":
        return False, "the staging instance is not t3.medium"
    return (live.get("tags") or {}).get("Name") == "app-staging", "the staging instance is not named app-staging"


def _ws_t3(p: Probe):
    for ws in ("dev", "prod", "staging"):
        pl = p.with_workspace(ws).plan()
        if not pl.clean:
            return False, f"workspace {ws}: {pl.why()}"
    return True, ""


def _ws_keep(p: Probe):
    for ws, size in (("dev", "t3.small"), ("prod", "t3.large")):
        r = p.res("aws_instance.app", ws)
        if not r or not tl.same_object(p.state, "aws_instance.app", ws=ws) or (p.cloud("aws_instance", r["id"]) or {}).get("instance_type") != size:
            return False, f"the {ws} instance was changed or replaced"
    return True, ""


LABS.register(
    "tf-workspace-size-map", title="New staging workspace: Invalid index in the size map",
    ticket="Add a staging workspace with a t3.medium instance. plan in a new workspace fails on the map lookup; dev and prod must stay untouched.",
    setup=_ws_setup,
    tasks=[
        ("staging-deployed", "The staging workspace exists and holds aws_instance.app",
         "terraform workspace new staging creates and selects it; the state of each workspace is separate. Read the plan error there: it names the key that is missing.", pred(_ws_t1)),
        ("staging-size", "The staging instance is t3.medium and named app-staging",
         "The size comes from local.sizes[terraform.workspace]: the map needs an entry for the new workspace name.", pred(_ws_t2)),
        ("converged", "terraform plan is clean in dev, prod and staging",
         "Run terraform workspace select <name> and terraform plan in each of the three; editing the map must not move dev or prod.", pred(_ws_t3)),
    ],
    constraints=[pred(_ws_keep)],
    limitations=LIMITATIONS,
)


# ── 2. partial backend configuration ───────────────────────────────────────────────

PB_BUCKET, PB_KEY, PB_TABLE = "acme-tfstate-prod", "platform/terraform.tfstate", "tf-locks"
PB_FILES_BEFORE = {
    "main.tf": head(backend=f'  backend "s3" {{\n    key = "{PB_KEY}"\n  }}\n') + '''
resource "aws_cloudwatch_log_group" "platform" {
  name              = "/platform/core"
  retention_in_days = 30
}
''',
    "backend-prod.hcl": f'bucket         = "{PB_BUCKET}"\nregion         = "us-east-1"\ndynamodb_table = "{PB_TABLE}"\nencrypt        = true\n',
}
PB_MAIN_AFTER = PB_FILES_BEFORE["main.tf"].replace('retention_in_days = 30\n}', 'retention_in_days = 30\n\n  tags = {\n    Team = "platform"\n  }\n}')


def _pb_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        record_ids(st, "aws_cloudwatch_log_group.platform")
        st["tfw"]["init"] = cli.fresh_world()["init"]       # a fresh checkout: nothing initialised yet
        st["files"].pop(cli.LOCK_FILE, None)
    after = {"main.tf": PB_MAIN_AFTER, "backend-prod.hcl": PB_FILES_BEFORE["backend-prod.hcl"]}
    bootstrap(state, PB_FILES_BEFORE, steps=["terraform init -backend-config=backend-prod.hcl", "terraform apply -auto-approve"], after=after,
              remote_bucket=PB_BUCKET, lock_table=PB_TABLE, mutate=mutate,
              runbook=("Ticket TF-2590. You freshly cloned the platform repository and want to add a Team tag to the platform log group. "
                       "The state lives in the shared S3 backend, but main.tf only declares the state key: bucket, region and lock table are supplied per environment in backend-prod.hcl "
                       "so the same code can point at other accounts. A plain `terraform init` fails.\nInitialise against the prod backend, then apply the tag."))


def _pb_t1(p: Probe):
    b = (p.state["tfw"]["init"].get("backend") or {})
    if b.get("type") != "s3" or b.get("bucket") != PB_BUCKET:
        return False, "terraform has not been initialised against the prod S3 backend yet"
    return True, ""


def _pb_t2(p: Probe):
    if not _pb_t1(p)[0]:
        return False, "initialise the prod backend first"
    pl = p.plan()
    if not pl.ok:
        return False, pl.why()
    if pl.actions("create"):
        return False, "plan wants to create resources that already exist in the shared state: the wrong (empty) state is being read"
    return True, ""


def _pb_t3(p: Probe):
    r = p.res("aws_cloudwatch_log_group.platform")
    if not r or (r["attrs"].get("tags") or {}).get("Team") != "platform":
        return False, "the Team tag is not in the shared state yet"
    if not tl.same_object(p.state, "aws_cloudwatch_log_group.platform"):
        return False, "the log group was replaced"
    pl = p.plan()
    return pl.clean, pl.why()


def _pb_keep(p: Probe):
    b = _cfg(p).root.backend
    if b and "bucket" in b["attrs"]:
        return False, "the bucket must stay out of main.tf: environment-specific backend settings belong in backend-prod.hcl"
    return True, ""


LABS.register(
    "tf-partial-backend-config", title="terraform init fails: backend settings live in a separate file",
    ticket="A fresh clone cannot initialise because the backend block is partial. Pass the prod settings at init, then add the tag to the shared state.",
    setup=_pb_setup,
    tasks=[
        ("backend-initialised", "terraform is initialised against the prod S3 bucket",
         "A partial backend block is completed on the command line: terraform init -backend-config=<file> (or key=value pairs). It must be given on every init.", pred(_pb_t1)),
        ("shared-state-read", "terraform plan reads the shared state (no resource is proposed for creation)",
         "If plan wants to create the log group, Terraform is looking at an empty local state: init -backend=false or a wrong backend gives that symptom.", pred(_pb_t2)),
        ("converged", "The Team tag is applied to the existing log group and plan is clean",
         "Then plan shows a single in-place update; apply it and plan once more.", pred(_pb_t3)),
    ],
    constraints=[pred(_pb_keep)],
    limitations=LIMITATIONS,
)


# ── 3. module for_each outputs ──────────────────────────────────────────────────────

MFE_FILES = {
    "main.tf": head() + '''
module "queue" {
  for_each = toset(["orders", "billing", "audit"])
  source   = "./modules/queue"
  name     = each.key
}

output "queue_arns" {
  value = module.queue.arn
}

output "dlq_arn" {
  value = module.queue["dlq"].arn
}
''',
    "modules/queue/variables.tf": 'variable "name" {\n  type = string\n}\n',
    "modules/queue/main.tf": 'resource "aws_sqs_queue" "this" {\n  name = "${var.name}-events"\n}\n',
    "modules/queue/outputs.tf": 'output "arn" {\n  value = aws_sqs_queue.this.arn\n}\n',
}


def _mfe_setup(state: dict) -> None:
    bootstrap(state, MFE_FILES, steps=["terraform init"],
              runbook=("Ticket TF-2604. The queue module is now called once per team with for_each. terraform plan fails on the two outputs that read it.\n"
                       "Expose one output, queue_arns, that maps each team name (orders, billing, audit) to its queue ARN. Every queue must be deployed."))


def _mfe_t1(p: Probe):
    pl = p.plan()
    return pl.ok, pl.why()


def _mfe_t2(p: Probe):
    missing = [k for k in ("orders", "billing", "audit") if not p.res(f'module.queue["{k}"].aws_sqs_queue.this')]
    return (not missing), f"queues not deployed yet: {', '.join(missing)}"


def _mfe_t3(p: Probe):
    out = (p.tf_state().get("outputs") or {}).get("queue_arns")
    if not out or not isinstance(out.get("value"), dict):
        return False, "the queue_arns output is not in the state as a map (apply after fixing it)"
    for k in ("orders", "billing", "audit"):
        arn = out["value"].get(k) or ""
        if not arn.startswith("arn:aws:sqs:") or not arn.endswith(f"{k}-events"):
            return False, f"queue_arns has no valid ARN for {k}"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-module-for-each-outputs", title="Module called with for_each: outputs read it like a single module",
    ticket="After module.queue got for_each, both outputs fail. Build a map of team -> ARN and deploy the three queues.",
    setup=_mfe_setup,
    tasks=[
        ("plan-works", "terraform plan runs without errors",
         "With for_each, module.queue is a map of instances keyed by the for_each key: you cannot read .arn from the map itself, and a key that was never declared does not exist.", pred(_mfe_t1)),
        ("queues-deployed", 'orders, billing and audit exist as module.queue["<team>"]',
         "Apply once the plan is valid; each module instance creates its own aws_sqs_queue.this.", pred(_mfe_t2)),
        ("converged", "queue_arns is a map of the three ARNs and plan is clean",
         "A for expression builds the map: { for team, m in module.queue : team => m.arn }.", pred(_mfe_t3)),
    ],
    limitations=LIMITATIONS,
)


# ── 4. required_version and provider constraints ───────────────────────────────────────

RV_MAIN = '''terraform {
  required_version = "~> 1.9.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = ">= 6.0"
    }
  }
}

provider "aws" {
  region = "us-east-1"
}

resource "aws_s3_bucket" "artifacts" {
  bucket = "acme-build-artifacts"
}
'''


def _rv_setup(state: dict) -> None:
    bootstrap(state, RV_MAIN, steps=[],
              runbook=("Ticket TF-2617. A branch bumped the version pins and now nothing initialises. The CI image runs Terraform 1.7.5 and the AWS provider releases available "
                       "in the registry mirror are 4.67, 5.31, 5.82 and 5.100.\nRestore working constraints that allow what CI really has, keep the guard rails, and deploy the artifacts bucket."))


def _rv_core_ok(p: Probe) -> bool:
    return bool(_cfg(p).root.required_version) and cli.satisfies(cli.TF_VERSION, _cfg(p).root.required_version)


def _rv_t1(p: Probe):
    if not _cfg(p).root.required_version:
        return False, "required_version was removed: keep a constraint that the CI Terraform satisfies"
    if not _rv_core_ok(p):
        return False, f"required_version still excludes Terraform {cli.TF_VERSION}"
    return True, ""


def _rv_t2(p: Probe):
    c = (_cfg(p).root.required_providers.get("aws") or {}).get("version") or ""
    if not c:
        return False, "the aws provider constraint was removed: keep one that a release satisfies"
    if not any(cli.satisfies(v, c) for v in tl.prov.PROVIDER_VERSIONS):
        return False, f"no available AWS provider release matches {c}"
    return (bool(p.state["tfw"]["init"].get("done"))), "terraform init has not succeeded yet"


def _rv_t3(p: Probe):
    if not p.cloud("aws_s3_bucket", "acme-build-artifacts"):
        return False, "the artifacts bucket has not been created"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-required-version-pin", title="Version pins nothing satisfies: init refuses to start",
    ticket="required_version and the aws provider constraint were bumped beyond what CI has. Restore workable constraints without deleting them.",
    setup=_rv_setup,
    tasks=[
        ("core-constraint", "required_version is present and allows the CI Terraform 1.7.5",
         "terraform version prints the running core version; required_version is checked before anything else. ~> 1.7.0 or >= 1.5.0 both allow 1.7.5.", pred(_rv_t1)),
        ("provider-constraint", "The aws provider constraint matches a real release and terraform init succeeds",
         "init lists the available versions it found; a constraint such as ~> 5.0 selects the newest 5.x. Run init again after editing: it records the choice in the lock file.", pred(_rv_t2)),
        ("deployed", "The artifacts bucket exists and plan is clean",
         "With both pins fixed, plan and apply as usual.", pred(_rv_t3)),
    ],
    constraints=[pred(lambda p: (bool(_cfg(p).root.required_version), "required_version must stay in place"))],
    limitations=LIMITATIONS,
)


# ── 5. dependency cycle between security groups ───────────────────────────────────────

CYC_MAIN = head() + '''
resource "aws_vpc" "main" {
  cidr_block = "10.30.0.0/16"
}

resource "aws_security_group" "app" {
  name   = "orders-app"
  vpc_id = aws_vpc.main.id

  ingress {
    from_port       = 9000
    to_port         = 9000
    protocol        = "tcp"
    security_groups = [aws_security_group.db.id]
  }
}

resource "aws_security_group" "db" {
  name   = "orders-db"
  vpc_id = aws_vpc.main.id

  ingress {
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
  }
}
'''


def _cyc_setup(state: dict) -> None:
    bootstrap(state, CYC_MAIN, steps=["terraform init"],
              runbook=("Ticket TF-2632. The app tier must accept database callbacks on 9000 and the database must accept app connections on 5432: each security group references the other, "
                       "and terraform refuses to plan (Cycle).\nGive both groups both rules."))


def _allows(p: Probe, dst: str, src: str, port: int) -> bool:
    d, s = p.res(dst), p.res(src)
    if not d or not s:
        return False
    live = p.cloud("aws_security_group", d["id"]) or {}
    if any(r.get("from_port") == port and s["id"] in (r.get("security_groups") or []) for r in live.get("ingress") or []):
        return True
    return any(r.get("security_group_id") == d["id"] and r.get("source_security_group_id") == s["id"] and r.get("from_port") == port and r.get("type") == "ingress"
               for r in p.cloud_all("aws_security_group_rule"))


def _cyc_t1(p: Probe):
    pl = p.plan()
    return pl.ok, pl.why()


def _cyc_t2(p: Probe):
    return _allows(p, "aws_security_group.db", "aws_security_group.app", 5432), "the database group does not accept 5432 from the app group yet"


def _cyc_t3(p: Probe):
    if not _allows(p, "aws_security_group.app", "aws_security_group.db", 9000):
        return False, "the app group does not accept 9000 from the database group yet"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-dependency-cycle-sg", title="Two security groups that reference each other: Cycle",
    ticket="Mutual security group references make plan fail with a cycle. Restructure so both rules exist.",
    setup=_cyc_setup,
    tasks=[
        ("no-cycle", "terraform plan runs (no dependency cycle)",
         "A resource cannot depend on one that depends on it. terraform graph shows the edges; the cycle is app -> db -> app.", pred(_cyc_t1)),
        ("db-from-app", "The database group accepts 5432 from the app group",
         "Rules can be separate resources: aws_security_group_rule attaches one rule to one group, so the groups themselves no longer reference each other.", pred(_cyc_t2)),
        ("converged", "The app group accepts 9000 from the database group and plan is clean",
         "Create both groups first, then each cross-rule: security_group_id is the group receiving traffic and source_security_group_id the sender.", pred(_cyc_t3)),
    ],
    limitations=LIMITATIONS,
)


# ── 6. for_each keys unknown until apply ──────────────────────────────────────────────

UK_MAIN = head() + '''
variable "azs" {
  type    = list(string)
  default = ["us-east-1a", "us-east-1b"]
}

resource "aws_vpc" "main" {
  cidr_block = "10.40.0.0/16"
}

resource "aws_subnet" "private" {
  count             = length(var.azs)
  vpc_id            = aws_vpc.main.id
  cidr_block        = cidrsubnet(aws_vpc.main.cidr_block, 8, count.index)
  availability_zone = var.azs[count.index]
}

resource "aws_s3_bucket" "flowlogs" {
  for_each = toset(aws_subnet.private[*].id)
  bucket   = "flowlogs-${each.value}"
}
'''


def _uk_setup(state: dict) -> None:
    bootstrap(state, UK_MAIN, steps=["terraform init"],
              runbook=("Ticket TF-2645. Each private subnet needs its own flow-log bucket. terraform plan fails with `Invalid for_each argument`: the set is built from subnet ids, "
                       "which do not exist until apply.\nKey the buckets on something known at plan time, one per availability zone."))


def _uk_t1(p: Probe):
    pl = p.plan()
    return pl.ok, pl.why()


def _uk_t2(p: Probe):
    keys = sorted(a for a in p.addrs() if a.startswith("aws_s3_bucket.flowlogs["))
    if len(keys) != 2:
        return False, "expected one flow-log bucket per subnet (2) in the state"
    if any('["subnet-' in k for k in keys):
        return False, "the buckets are still keyed by subnet id"
    return True, ""


def _uk_t3(p: Probe):
    if len([a for a in p.addrs() if a.startswith("aws_subnet.private[")]) != 2:
        return False, "both private subnets must exist"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-for-each-unknown-keys", title="for_each keys depend on resources that do not exist yet",
    ticket="The flow-log buckets are keyed by subnet ids that are only known after apply. Re-key them on known values.",
    setup=_uk_setup,
    tasks=[
        ("plan-works", "terraform plan runs without errors",
         "for_each keys must be known at plan time; values may be unknown. Keys derived from a resource id are not known until that resource exists.", pred(_uk_t1)),
        ("keyed-by-az", "One flow-log bucket per subnet, keyed by something other than the subnet id",
         "var.azs is known at plan time: toset(var.azs), or a map built from it, gives stable keys.", pred(_uk_t2)),
        ("converged", "Both subnets exist and plan is clean",
         "Apply and run plan again; with static keys the second plan is empty.", pred(_uk_t3)),
    ],
    limitations=LIMITATIONS,
)


# ── 7. dynamic block with the wrong iterator ───────────────────────────────────────────

DYN_BEFORE = head() + '''
resource "aws_vpc" "main" {
  cidr_block = "10.50.0.0/16"
}

resource "aws_security_group" "gateway" {
  name   = "gateway"
  vpc_id = aws_vpc.main.id

  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }
}
'''
DYN_AFTER = head() + '''
variable "rules" {
  type = list(object({
    port  = number
    cidrs = list(string)
  }))
  default = [
    { port = 443, cidrs = ["0.0.0.0/0"] },
    { port = 22, cidrs = ["0.0.0.0/0"] },
    { port = 8443, cidrs = ["10.0.0.0/8"] },
  ]
}

resource "aws_vpc" "main" {
  cidr_block = "10.50.0.0/16"
}

resource "aws_security_group" "gateway" {
  name   = "gateway"
  vpc_id = aws_vpc.main.id

  dynamic "ingress" {
    for_each = var.rules
    iterator = rule

    content {
      from_port   = ingress.value.port
      to_port     = ingress.value.port
      protocol    = "tcp"
      cidr_blocks = ingress.value.cidrs
    }
  }
}
'''


def _dyn_setup(state: dict) -> None:
    bootstrap(state, DYN_BEFORE, steps=INIT_APPLY, after=DYN_AFTER, mutate=lambda st: record_ids(st, "aws_security_group.gateway"),
              runbook=("Ticket TF-2658. The gateway security group is being generated from var.rules with a dynamic block, and a new admin port 8443 (corporate network only) is added. "
                       "The security review also found SSH (22) open to the whole internet in the current rules: it must be limited to 10.0.0.0/8. HTTPS stays public.\n"
                       "The refactor does not validate. Fix it and deploy; the gateway group is attached to production and must be updated in place."))


def _dyn_t1(p: Probe):
    pl = p.plan()
    return pl.ok, pl.why()


def _dyn_t2(p: Probe):
    live = _live_sg(p, "aws_security_group.gateway")
    ports = {}
    for r in live.get("ingress") or []:
        ports.setdefault(r.get("from_port"), []).extend(r.get("cidr_blocks") or [])
    if 22 not in ports:
        return False, "SSH (22) must stay available from the corporate network"
    if "0.0.0.0/0" in ports.get(22, []):
        return False, "port 22 is still open to 0.0.0.0/0 on the real security group"
    if set(ports.get(22, [])) != {"10.0.0.0/8"}:
        return False, "port 22 must be limited to 10.0.0.0/8"
    return True, ""


def _dyn_t3(p: Probe):
    live = _live_sg(p, "aws_security_group.gateway")
    ports = {r.get("from_port") for r in live.get("ingress") or []}
    if ports != {443, 22, 8443}:
        return False, "the real group must allow exactly 443, 22 and 8443"
    rb = _cfg(p).root.resources.get("aws_security_group.gateway")
    if rb is None or not [b for b in rb.nested if b.type == "dynamic"]:
        return False, "the group must keep generating its rules with a dynamic ingress block"
    if not tl.same_object(p.state, "aws_security_group.gateway"):
        return False, "the security group was replaced: it must be updated in place"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-dynamic-ingress-iterator", title="Generate security group rules with a dynamic block",
    ticket="The dynamic ingress block does not validate, and the rule list still opens SSH to the world. Fix both and update the group in place.",
    setup=_dyn_setup,
    tasks=[
        ("validates", "terraform plan runs without errors",
         "Inside a dynamic block the current element is available under the block's label (here ingress) unless iterator renames it; read the error for the name it cannot find.", pred(_dyn_t1)),
        ("ssh-restricted", "Port 22 on the real group is reachable only from 10.0.0.0/8",
         "The rules come from var.rules: change the data, not the template.", pred(_dyn_t2)),
        ("converged", "The group allows exactly 443, 22 and 8443, still uses dynamic, was not replaced, plan is clean",
         "Apply and plan again. A security group's rules change in place; if plan shows a replacement, something else changed.", pred(_dyn_t3)),
    ],
    limitations=LIMITATIONS + ["`dynamic` blocks support for_each, iterator and a single content block; nested dynamic blocks and `labels` are not modelled."],
)


# ── 8. validation rules with regex and cidrnetmask ────────────────────────────────────────

VC_VARS = '''variable "allowed_cidrs" {
  type = list(string)

  validation {
    condition = alltrue([
      for c in var.allowed_cidrs : can(regex("^[0-9]+[.][0-9]+[.][0-9]+[.][0-9]+/[0-9]+$", c)) && can(cidrnetmask(c))
    ])
    error_message = "Every entry of allowed_cidrs must be an IPv4 network in CIDR notation, for example 10.20.0.0/16."
  }
}

variable "bucket_prefix" {
  type = string

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,30}$", var.bucket_prefix))
    error_message = "bucket_prefix must be 3 to 31 characters: lowercase letters, digits and hyphens, starting with a letter."
  }
}

variable "retention_days" {
  type = number

  validation {
    condition     = contains([1, 3, 5, 7, 14, 30, 60, 90, 180, 365], var.retention_days)
    error_message = "retention_days must be one of the values CloudWatch Logs accepts: 1, 3, 5, 7, 14, 30, 60, 90, 180 or 365."
  }
}
'''
VC_FILES = {
    "main.tf": head() + '''
resource "aws_s3_bucket" "logs" {
  bucket = "${var.bucket_prefix}-logs"
}

resource "aws_cloudwatch_log_group" "app" {
  name              = "/${var.bucket_prefix}/app"
  retention_in_days = var.retention_days
}

resource "aws_security_group" "office" {
  name = "${var.bucket_prefix}-office"

  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = var.allowed_cidrs
  }
}
''',
    "variables.tf": VC_VARS,
    "terraform.tfvars": 'allowed_cidrs  = ["10.20.0.0/16", "192.168.1.1", "172.16.0.0/33"]\nbucket_prefix  = "Acme_Logs"\nretention_days = 45\n',
}


def _vc_setup(state: dict) -> None:
    bootstrap(state, VC_FILES, steps=["terraform init"],
              runbook=("Ticket TF-2671. Onboarding values for the logging stack were typed into terraform.tfvars and plan rejects three of them: the office network, the bucket prefix "
                       "and the retention. The office network is 192.168.1.0/24 (a /24), the second range is the corporate 172.16.0.0/12, the prefix is acme-logs and Finance asked for "
                       "about six weeks of logs.\nFix the values; do not touch the rules in variables.tf."))


def _vc_t1(p: Probe):
    pl = p.plan()
    return pl.ok, pl.why()


def _vc_t2(p: Probe):
    missing = [a for a in ("aws_s3_bucket.logs", "aws_cloudwatch_log_group.app", "aws_security_group.office") if not p.res(a)]
    return (not missing), f"not deployed yet: {', '.join(missing)}"


def _vc_t3(p: Probe):
    pl = p.plan()
    return pl.clean, pl.why()


def _vc_keep(p: Probe):
    cfg = _cfg(p)
    for name, want in (("allowed_cidrs", 1), ("bucket_prefix", 1), ("retention_days", 1)):
        v = cfg.root.variables.get(name)
        if v is None or len(v.validations) != want:
            return False, f"the validation rule on variable {name} was removed or changed: fix the values, not the guard rail"
    if p.files().get("variables.tf") != VC_VARS:
        return False, "variables.tf was edited: the validation rules are the guard rails"
    return True, ""


LABS.register(
    "tf-var-validation-cidr", title="Validation rejects CIDR, prefix and retention values",
    ticket="Three variables fail their validation rules. Give them correct values and deploy; keep the rules.",
    setup=_vc_setup,
    tasks=[
        ("plan-runs", "terraform plan passes every validation rule",
         "Each error quotes its own rule: a CIDR needs a /prefix, the prefix must match the regular expression, retention must be one of the listed numbers.", pred(_vc_t1)),
        ("deployed", "The bucket, the log group and the security group are deployed",
         "Apply once the plan is valid.", pred(_vc_t2)),
        ("converged", "terraform plan is clean",
         "The rules in variables.tf must be untouched when you finish.", pred(_vc_t3)),
    ],
    constraints=[pred(_vc_keep)],
    limitations=LIMITATIONS,
)


# ── 9. a precondition that guards production ─────────────────────────────────────────────

PRE_FILES = {
    "main.tf": head() + '''
variable "environment" {
  type = string
}

variable "retention_days" {
  type = number
}

resource "aws_cloudwatch_log_group" "audit" {
  name              = "/${var.environment}/audit"
  retention_in_days = var.retention_days

  lifecycle {
    precondition {
      condition     = var.environment != "prod" || var.retention_days >= 365
      error_message = "Production audit logs must be kept for at least 365 days (policy SEC-114)."
    }
  }
}
''',
    "terraform.tfvars": 'environment    = "prod"\nretention_days = 30\n',
}


def _pre_setup(state: dict) -> None:
    bootstrap(state, PRE_FILES, steps=["terraform init"],
              runbook=("Ticket TF-2690. Deploy the prod audit log group. terraform plan stops with `Resource precondition failed`: a policy check in the resource itself. "
                       "The environment really is prod. Satisfy the policy; do not delete or loosen the check."))


def _pre_t1(p: Probe):
    pl = p.plan()
    return pl.ok, pl.why()


def _pre_t2(p: Probe):
    r = p.res("aws_cloudwatch_log_group.audit")
    if not r:
        return False, "the audit log group has not been deployed yet"
    live = p.cloud("aws_cloudwatch_log_group", r["id"]) or {}
    if live.get("name") != "/prod/audit" or (live.get("retention_in_days") or 0) < 365:
        return False, "the deployed log group must be /prod/audit with at least 365 days of retention"
    return True, ""


def _pre_t3(p: Probe):
    pl = p.plan()
    return pl.clean, pl.why()


def _pre_keep(p: Probe):
    rb = _cfg(p).root.resources.get("aws_cloudwatch_log_group.audit")
    if rb is None or not [c for c in rb.conds if c[0] == "precondition"]:
        return False, "the precondition was removed: it is the production policy check"
    for _kind, cond, _msg in rb.conds:
        if "365" not in repr(cond.expr):
            return False, "the policy threshold in the precondition was changed"
    if 'environment' in p.files().get("terraform.tfvars", "") and '"prod"' not in p.files()["terraform.tfvars"]:
        return False, "the environment is prod: do not rename it to avoid the policy"
    return True, ""


LABS.register(
    "tf-precondition-retention", title="Precondition blocks the prod audit log group",
    ticket="A resource precondition enforces the 365-day retention policy for prod. Give the group a compliant retention and deploy.",
    setup=_pre_setup,
    tasks=[
        ("plan-passes", "terraform plan passes the precondition",
         "A precondition is checked at plan time and prints its own error message: read the condition, not just the message.", pred(_pre_t1)),
        ("deployed", "/prod/audit is deployed with at least 365 days of retention",
         "The value comes from terraform.tfvars. Apply after the plan passes.", pred(_pre_t2)),
        ("converged", "terraform plan is clean",
         "The precondition and the prod environment name must both still be in place.", pred(_pre_t3)),
    ],
    constraints=[pred(_pre_keep)],
    limitations=LIMITATIONS + ["`precondition` and `postcondition` blocks on resources are evaluated; `check` blocks and output preconditions are not modelled."],
)


# ── 10. a conditional resource read with a fixed index ─────────────────────────────────────

CND_MAIN = head() + '''
variable "enable_replica" {
  type    = bool
  default = false
}

resource "aws_s3_bucket" "primary" {
  bucket = "acme-reports-primary"
}

resource "aws_s3_bucket" "replica" {
  count  = var.enable_replica ? 1 : 0
  bucket = "acme-reports-replica"
}

output "replica_arn" {
  value = aws_s3_bucket.replica[0].arn
}
'''


def _cnd_setup(state: dict) -> None:
    bootstrap(state, CND_MAIN, steps=["terraform init"],
              runbook=("Ticket TF-2702. The replica bucket is only enabled in prod (enable_replica = true); everywhere else the flag is false, and there terraform plan fails "
                       "with `Invalid index` on the replica_arn output.\nMake the stack work with the flag off AND on: replica_arn should be empty when there is no replica."))


def _cnd_t1(p: Probe):
    pl = p.plan()
    return pl.ok, pl.why()


def _cnd_t2(p: Probe):
    pl = p.plan("-var enable_replica=true")
    if not pl.ok:
        return False, "with enable_replica=true: " + pl.why()
    if "aws_s3_bucket.replica[0]" not in pl.actions("create"):
        return False, "with enable_replica=true plan does not create the replica bucket"
    return True, ""


def _cnd_t3(p: Probe):
    if not p.res("aws_s3_bucket.primary"):
        return False, "the primary bucket has not been deployed yet"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-conditional-resource-index", title="Output reads replica[0] when the replica is disabled",
    ticket="A count-conditional bucket is read by index in an output. Make both the off and on cases work.",
    setup=_cnd_setup,
    tasks=[
        ("flag-off", "terraform plan works with enable_replica = false",
         "With count = 0 the resource has no instances, so [0] is out of range. one(resource[*].attr) and try() return null/empty instead of failing.", pred(_cnd_t1)),
        ("flag-on", "terraform plan -var enable_replica=true creates the replica",
         "Test both branches: the fix must not hard-code the flag.", pred(_cnd_t2)),
        ("converged", "The primary bucket is deployed and plan is clean with the flag off",
         "Apply with the default value and plan again.", pred(_cnd_t3)),
    ],
    constraints=[pred(lambda p: (
        _cfg(p).root.variables["enable_replica"].default_expr == ("lit", False) and "replica_arn" in _cfg(p).root.outputs,
        "the flag must stay off by default and replica_arn must stay declared: fix the lookup, not the feature flag"))],
    limitations=LIMITATIONS,
)


# ── 11. terraform fmt as a CI gate ───────────────────────────────────────────────────────

FMT_FILES = {
    "main.tf": head() + '''
module "net" {
source = "./modules/net"
cidr="10.60.0.0/16"
}

resource "aws_s3_bucket" "artifacts" {
    bucket = "acme-fmt-artifacts"
 tags={Team="platform",Env="prod"}
}
''',
    "variables.tf": 'variable "region" {\n    type=string\n  default   = "us-east-1"\n}\n',
    "modules/net/main.tf": 'variable "cidr" {\n  type = string\n}\n\nresource "aws_vpc" "this" {\n      cidr_block=var.cidr\n  tags = { Name = "net" }\n}\n',
}


def _fmt_setup(state: dict) -> None:
    bootstrap(state, FMT_FILES, steps=INIT_APPLY,
              mutate=lambda st: record_ids(st, "aws_s3_bucket.artifacts", "module.net.aws_vpc.this"),
              runbook=("Ticket TF-2715. CI now runs `terraform fmt -check -recursive` before every plan and the pipeline is red: several files, including the module, are not formatted.\n"
                       "Make the check pass without changing what the code does: no resource may be replaced or changed."))


def _fmt_dirty(p: Probe, module: bool) -> list[str]:
    return [n for n, t in sorted(p.files().items()) if n.endswith((".tf", ".tfvars")) and ("/" in n) == module and format_hcl(t) != t]


def _fmt_t1(p: Probe):
    bad = _fmt_dirty(p, False)
    return (not bad), f"not formatted: {', '.join(bad)}"


def _fmt_t2(p: Probe):
    bad = _fmt_dirty(p, True)
    return (not bad), f"not formatted (needs -recursive): {', '.join(bad)}"


def _fmt_t3(p: Probe):
    for addr in ("aws_s3_bucket.artifacts", "module.net.aws_vpc.this"):
        if not tl.same_object(p.state, addr):
            return False, f"{addr} was changed or replaced"
    if _fmt_dirty(p, False) or _fmt_dirty(p, True):
        return False, "terraform fmt -check -recursive would still fail"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-fmt-ci-gate", title="CI gate: terraform fmt -check -recursive fails",
    ticket="Unformatted HCL turns the pipeline red. Format every file, including the module, without changing behaviour.",
    setup=_fmt_setup,
    tasks=[
        ("root-formatted", "Every .tf file in the root directory is formatted",
         "terraform fmt -check lists the files that need formatting and exits 3; -diff shows the exact changes.", pred(_fmt_t1)),
        ("module-formatted", "The files under modules/ are formatted too",
         "fmt only looks at the current directory unless you pass -recursive.", pred(_fmt_t2)),
        ("converged", "fmt -check -recursive passes, nothing was changed and plan is clean",
         "Formatting is whitespace only: plan must show no changes afterwards.", pred(_fmt_t3)),
    ],
    limitations=LIMITATIONS + ["`terraform fmt` re-indents, aligns `=`, normalises spacing around `=`, commas and braces; it does not re-wrap long expressions."],
)


# ── 12. a partly failed apply on a name that belongs to someone else ───────────────────────

ANC_BEFORE = head() + '''
resource "aws_s3_bucket" "exports" {
  bucket = "acme-orders-exports"
}

resource "aws_cloudwatch_log_group" "consumer" {
  name              = "/orders/consumer"
  retention_in_days = 14
}
'''
ANC_AFTER = ANC_BEFORE + '''
resource "aws_sqs_queue" "events" {
  name                       = "orders-events"
  visibility_timeout_seconds = 60
}
'''


def _anc_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        tl.cloud_of(st).create("aws_sqs_queue", {"name": "orders-events", "visibility_timeout_seconds": 45, "tags": {"Owner": "fulfilment-team"}}, "console")
        record_ids(st, "aws_s3_bucket.exports", "aws_cloudwatch_log_group.consumer")
    bootstrap(state, ANC_BEFORE, steps=INIT_APPLY, after=ANC_AFTER, mutate=mutate,
              runbook=("Ticket TF-2729. Add an orders-events queue to the orders stack. The first apply fails with QueueNameExists: the fulfilment team already runs a queue "
                       "called orders-events in this account (visibility timeout 45 s, owner tag fulfilment-team). It is theirs: do not import it, change it or delete it.\n"
                       "Use a different queue name, finish the apply, and do not rebuild what the first apply already created."))


def _anc_t1(p: Probe):
    r = p.res("aws_sqs_queue.events")
    if not r:
        return False, "aws_sqs_queue.events has not been created yet"
    if r["id"] == "orders-events":
        return False, "the stack must not take over the fulfilment team's orders-events queue"
    return True, ""


def _anc_t2(p: Probe):
    live = p.cloud("aws_sqs_queue", "orders-events") or {}
    if not live or live.get("visibility_timeout_seconds") != 45 or (live.get("tags") or {}).get("Owner") != "fulfilment-team":
        return False, "the fulfilment team's queue was changed or removed"
    if any(r["id"] == "orders-events" for r in p.tf_state()["resources"].values()):
        return False, "the fulfilment team's queue is now in this state"
    return True, ""


def _anc_t3(p: Probe):
    for addr in ("aws_s3_bucket.exports", "aws_cloudwatch_log_group.consumer"):
        if not tl.same_object(p.state, addr):
            return False, f"{addr} was destroyed and re-created: a failed apply keeps what it already built"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-apply-name-conflict", title="Apply fails: the queue name belongs to another team",
    ticket="A new queue collides with another team's queue. Pick a distinct name, finish the apply and leave their queue alone.",
    setup=_anc_setup,
    tasks=[
        ("queue-created", "aws_sqs_queue.events exists in the state under a name of its own",
         "The error names the clash. A queue name is global to the account: a different name is a different queue.", pred(_anc_t1)),
        ("other-team-untouched", "orders-events still exists with the fulfilment team's settings and is not in this state",
         "Importing it would put someone else's queue under your control; the next apply would then reset their timeout.", pred(_anc_t2)),
        ("converged", "The bucket and log group were not rebuilt and plan is clean",
         "Terraform keeps what a failed apply created; just fix the cause and run apply again.", pred(_anc_t3)),
    ],
    limitations=LIMITATIONS,
)


# ── 13. a data source that matches nothing ────────────────────────────────────────────────

AMI_MAIN = head() + f'''
data "aws_ami" "base" {{
  most_recent = true
  owners      = ["self"]

  filter {{
    name   = "name"
    values = ["amzn2-ami-hvm-*"]
  }}
}}

resource "aws_instance" "bastion" {{
  ami           = data.aws_ami.base.id
  instance_type = "t3.micro"
  subnet_id     = "{SUBNET}"

  tags = {{
    Name = "bastion"
  }}
}}
'''


def _dam_setup(state: dict) -> None:
    bootstrap(state, AMI_MAIN, steps=["terraform init"], registry=tl.ami_registry(False),
              runbook=("Ticket TF-2741. Build the bastion host on the Amazon-published Amazon Linux image, found by a data source (not a hard-coded id). "
                       "terraform plan fails: `Your query returned no results`.\nThe company's own golden app image is NOT acceptable for a bastion."))


def _dam_t1(p: Probe):
    pl = p.plan()
    return pl.ok, pl.why()


def _dam_t2(p: Probe):
    r = p.res("aws_instance.bastion")
    if not r:
        return False, "the bastion has not been created yet"
    if r["attrs"].get("ami") != "ami-0c55b159cbfafe1f0":
        return False, "the bastion is not built on the Amazon-published Amazon Linux image"
    return True, ""


def _dam_t3(p: Probe):
    rb = _cfg(p).root.resources.get("aws_instance.bastion")
    if rb is None or "data.aws_ami" not in repr(rb.attrs["ami"].expr) and "aws_ami" not in repr(rb.attrs["ami"].expr):
        return False, "the image must come from the aws_ami data source, not a hard-coded id"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-data-ami-no-results", title="Data source returns no results for the bastion image",
    ticket="The aws_ami lookup matches nothing. Fix the query so it finds the Amazon-published image, and build the bastion on it.",
    setup=_dam_setup,
    tasks=[
        ("query-matches", "terraform plan resolves the aws_ami data source",
         "owners and filter must agree: an image owned by `amazon` does not appear in a search limited to `self`.", pred(_dam_t1)),
        ("amazon-image", "The bastion runs the Amazon-published image",
         "Several images can match a pattern; most_recent = true picks the newest of those that pass every filter and the owner.", pred(_dam_t2)),
        ("converged", "The image still comes from the data source and plan is clean",
         "Do not paste the image id into the instance: the point of the data source is that it follows the query.", pred(_dam_t3)),
    ],
    limitations=LIMITATIONS,
)


# ── 14. an output that refers to a sensitive value ────────────────────────────────────────

SOUT_MAIN = head() + '''
variable "db_password" {
  type      = string
  sensitive = true
}

resource "aws_db_instance" "main" {
  identifier          = "orders-db"
  instance_class      = "db.t3.medium"
  allocated_storage   = 50
  username            = "app"
  password            = var.db_password
  skip_final_snapshot = true
}

output "db_connection" {
  value = "postgres://app:${var.db_password}@${aws_db_instance.main.address}:5432/orders"
}
'''


def _sout_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        st["tfw"]["env"]["TF_VAR_db_password"] = "sim-orders-pass-2026"
    bootstrap(state, SOUT_MAIN, steps=["terraform init"], mutate=mutate,
              runbook=("Ticket TF-2756. Deploy the orders database. The CI wrapper already exports TF_VAR_db_password in this shell. terraform plan stops with "
                       "`Output refers to sensitive values`.\nThe connection string is still wanted as an output for the app team, but the password must never be printed."))


def _sout_t1(p: Probe):
    pl = p.plan()
    return pl.ok, pl.why()


def _sout_t2(p: Probe):
    out = (p.tf_state().get("outputs") or {}).get("db_connection")
    if out is None:
        return False, "the db_connection output is not in the state (apply after fixing it)"
    return bool(out.get("sensitive")), "the db_connection output is stored as a plain, non-sensitive value"


def _sout_t3(p: Probe):
    if any("nonsensitive(" in t for t in p.files().values()):
        return False, "nonsensitive() just hides the problem and prints the password"
    if not p.res("aws_db_instance.main"):
        return False, "the database has not been deployed"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-output-sensitive-error", title="Output refers to sensitive values: plan refuses",
    ticket="An output interpolates a sensitive variable. Keep the output, mark it properly sensitive and deploy.",
    setup=_sout_setup,
    tasks=[
        ("plan-works", "terraform plan runs without errors",
         "Terraform will not let a root output expose something derived from a sensitive value unless you say so explicitly on the output.", pred(_sout_t1)),
        ("output-sensitive", "db_connection is deployed as a sensitive output",
         "sensitive = true on the output hides it in plan, apply and terraform output; the app team reads it with terraform output -raw.", pred(_sout_t2)),
        ("converged", "The database is deployed, nonsensitive() is not used and plan is clean",
         "Do not wrap the value in nonsensitive(): that removes the protection instead of confirming it.", pred(_sout_t3)),
    ],
    limitations=LIMITATIONS,
)


# ── 15. private subnet without internet: the NAT gateway and its route ─────────────────────

NAT_MAIN = head() + f'''
resource "aws_vpc" "main" {{
  cidr_block = "10.70.0.0/16"
}}

resource "aws_internet_gateway" "main" {{
  vpc_id = aws_vpc.main.id
}}

resource "aws_subnet" "public" {{
  vpc_id                  = aws_vpc.main.id
  cidr_block              = "10.70.1.0/24"
  map_public_ip_on_launch = true
}}

resource "aws_subnet" "private" {{
  vpc_id     = aws_vpc.main.id
  cidr_block = "10.70.2.0/24"
}}

resource "aws_eip" "nat" {{
  domain = "vpc"
}}

resource "aws_nat_gateway" "main" {{
  allocation_id = aws_eip.nat.id
  subnet_id     = aws_subnet.private.id

  depends_on = [aws_internet_gateway.main]
}}

resource "aws_route_table" "public" {{
  vpc_id = aws_vpc.main.id
}}

resource "aws_route" "public_default" {{
  route_table_id         = aws_route_table.public.id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.main.id
}}

resource "aws_route_table_association" "public" {{
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}}

resource "aws_route_table" "private" {{
  vpc_id = aws_vpc.main.id
}}

resource "aws_route_table_association" "private" {{
  subnet_id      = aws_subnet.private.id
  route_table_id = aws_route_table.private.id
}}

resource "aws_instance" "app" {{
  ami           = "{IMG}"
  instance_type = "t3.small"
  subnet_id     = aws_subnet.private.id

  tags = {{
    Name = "app-private"
  }}
}}
'''


def _nat_setup(state: dict) -> None:
    bootstrap(state, NAT_MAIN, steps=INIT_APPLY, mutate=lambda st: record_ids(st, "aws_vpc.main", "aws_instance.app", "aws_eip.nat"),
              runbook=("Ticket TF-2768. The app instance in the private subnet cannot reach the internet (package mirrors and the payment API time out). "
                       "The VPC has an internet gateway, a public and a private subnet, an Elastic IP and a NAT gateway, and everything was applied successfully.\n"
                       "Find out why private traffic does not leave the VPC and fix the Terraform. The VPC and the instance must not be rebuilt."))


def _rt_of(p: Probe, subnet_id: str) -> str | None:
    for r in p.cloud_all("aws_route_table_association"):
        if r.get("subnet_id") == subnet_id:
            return r.get("route_table_id")
    return None


def _default_route(p: Probe, rt: str | None) -> dict:
    for r in p.cloud_all("aws_route"):
        if r.get("route_table_id") == rt and r.get("destination_cidr_block") == "0.0.0.0/0":
            return r
    return {}


def _nat_t1(p: Probe):
    nats = p.cloud_all("aws_nat_gateway")
    if len(nats) != 1:
        return False, "there must be exactly one NAT gateway"
    nat = nats[0]
    sub = nat.get("subnet_id")
    route = _default_route(p, _rt_of(p, sub))
    if not str(route.get("gateway_id") or "").startswith("igw-"):
        return False, "the NAT gateway sits in a subnet that has no route to the internet gateway: a NAT gateway must be in a public subnet"
    return True, ""


def _nat_t2(p: Probe):
    priv = p.res("aws_subnet.private")
    route = _default_route(p, _rt_of(p, (priv or {}).get("id")))
    nat = (p.cloud_all("aws_nat_gateway") or [{}])[0]
    if not route.get("nat_gateway_id") or route.get("nat_gateway_id") != nat.get("id"):
        return False, "the private route table has no 0.0.0.0/0 route to the NAT gateway"
    return True, ""


def _nat_t3(p: Probe):
    ok, why = _nat_t1(p)
    if not ok:
        return ok, why
    ok, why = _nat_t2(p)
    if not ok:
        return ok, why
    eip, nat = p.res("aws_eip.nat"), (p.cloud_all("aws_nat_gateway") or [{}])[0]
    if not eip or nat.get("allocation_id") != eip["id"]:
        return False, "the NAT gateway must use the Elastic IP"
    pl = p.plan()
    return pl.clean, pl.why()


def _nat_keep(p: Probe):
    for addr in ("aws_vpc.main", "aws_instance.app"):
        if not tl.same_object(p.state, addr):
            return False, f"{addr} was rebuilt: only the routing should change"
    if len(p.cloud_all("aws_nat_gateway")) != 1 or len(p.cloud_all("aws_eip")) != 1:
        return False, "exactly one NAT gateway and one Elastic IP are expected: do not add more"
    return True, ""


LABS.register(
    "aws-vpc-routing-broken", title="EC2 private subnet has no internet access",
    ticket="Private instances cannot reach the internet although a NAT gateway exists. Find both routing faults and fix them in Terraform without rebuilding the VPC or the instance.",
    setup=_nat_setup,
    tasks=[
        ("nat-in-public-subnet", "The NAT gateway is in a public subnet (one whose route table has 0.0.0.0/0 -> the internet gateway)",
         "A NAT gateway forwards traffic out through the internet gateway, so its own subnet must route to the IGW. Check which subnet aws_nat_gateway.main uses.", pred(_nat_t1)),
        ("private-default-route", "The private route table sends 0.0.0.0/0 to the NAT gateway",
         "Route tables decide where a subnet's traffic goes: an aws_route with destination_cidr_block 0.0.0.0/0 and nat_gateway_id on the private route table.", pred(_nat_t2)),
        ("egress-complete", "The path private subnet -> NAT -> public subnet -> internet gateway is complete, uses the Elastic IP, and plan is clean",
         "Apply and run plan again. The NAT gateway moves to another subnet by replacement; the instance and the VPC are not touched.", pred(_nat_t3)),
    ],
    constraints=[pred(_nat_keep)],
    limitations=LIMITATIONS + ["Reachability is judged from the modelled routes (subnet -> route table -> NAT/internet gateway); no packets are sent, and network ACLs, security groups and DNS are not part of this check."],
)


def _unused():  # keeps imports honest for linters
    return copy.deepcopy


# ── tf-test-assertions ─────────────────────────────────────────────────────────────

TA_TEST = "tests/bucket.tftest.hcl"
TA_FILES = {
    "main.tf": head() + \'\'\'
resource "aws_s3_bucket" "this" {
  bucket = "fixitlab-reports"

  tags = {
    owner = "unknown"
  }
}

resource "aws_s3_bucket_versioning" "this" {
  bucket = aws_s3_bucket.this.id

  versioning_configuration {
    status = "Suspended"
  }
}
\'\'\',
    TA_TEST: \'\'\'run "defaults" {
  command = plan

  assert {
    condition     = aws_s3_bucket_versioning.this.versioning_configuration[0].status == "Enabled"
    error_message = "versioning must be Enabled"
  }
}
\'\'\',
}
TA_VERSIONING = 'aws_s3_bucket_versioning.this.versioning_configuration[0].status == "Enabled"'
TA_OWNER = 'aws_s3_bucket.this.tags["owner"] == "payments"'


def _ta_setup(state: dict) -> None:
    bootstrap(state, TA_FILES, steps=["terraform init"])


def _ta_run(p: Probe, *, module: tuple[str, str] | None = None, condition: str = "") -> tuple[int, str]:
    """`terraform test` on a scratch copy: optionally with one module value replaced, or with only `condition` asserted."""
    scratch = copy.deepcopy(p.state)
    files = scratch["files"]
    if module:
        for name in [n for n in files if n.endswith(".tf")]:
            files[name] = re.sub(module[0], module[1], files[name])
    if condition:
        for name in [n for n in files if n.endswith(".tftest.hcl")]:
            del files[name]
        files[TA_TEST] = f'run "grade" {{\\n  command = plan\\n\\n  assert {{\\n    condition     = {condition}\\n    error_message = "not met"\\n  }}\\n}}\\n'
    return cli.run(scratch, "terraform test")


def _ta_versioning(p: Probe):
    return _ta_run(p, condition=TA_VERSIONING)[0] == 0, "the module does not enable bucket versioning"


def _ta_owner(p: Probe):
    return _ta_run(p, condition=TA_OWNER)[0] == 0, "the bucket is not tagged owner = payments"


def _ta_covered(p: Probe):
    if _ta_run(p)[0] != 0:
        return False, "terraform test does not pass yet"
    wrong_owner = _ta_run(p, module=(r'owner\\s*=\\s*"[^"]*"', 'owner = "someone-else"'))
    return wrong_owner[0] != 0, "the tests still pass when the owner tag is wrong, so nothing asserts it"


def _ta_keep(p: Probe):
    off = _ta_run(p, module=(r'status\\s*=\\s*"[^"]*"', 'status = "Suspended"'))
    return off[0] != 0, "the tests no longer fail when versioning is off; the versioning assertion was removed or weakened"


LABS.register(
    "tf-test-assertions", title="Module release blocked by its own tests",
    ticket="CHG-9908: terraform test fails for the reports bucket module. The platform team also requires a test that the owner tag is payments.",
    setup=_ta_setup,
    tasks=[
        ("versioning", "The module enables bucket versioning", "Run terraform test and read the failing assertion; change the module, not the test.", pred(_ta_versioning)),
        ("owner", "The bucket is tagged owner = payments", "Set the tag the platform team asks for in the module.", pred(_ta_owner)),
        ("covered", "terraform test passes and would fail if the owner tag were wrong", "Add a second assert block inside the run block that checks the owner tag.", pred(_ta_covered)),
    ],
    constraints=[pred(_ta_keep)],
    limitations=LIMITATIONS,
)

