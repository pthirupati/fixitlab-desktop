"""Terraform labs, family 2: state operations.

a stale lock (force-unlock is justified), a live lock (it is not), remote backend migration, a provider lock-file
mismatch, a workspace mix-up, and secrets in outputs / committed files.
"""

from __future__ import annotations

from . import terraform_cli as cli
from . import terraform_core as core
from . import terraform_labs as tl
from .terraform_graded import Probe, pred
from .terraform_labs import LABS, LIMITATIONS, bootstrap, record_ids

S3_BACKEND = '''  backend "s3" {
    bucket         = "fixitlab-tfstate-prod"
    key            = "platform/terraform.tfstate"
    region         = "us-east-1"
    dynamodb_table = "tf-locks"
    encrypt        = true
  }
'''


def head(version: str = "~> 5.0", backend: str = "") -> str:
    return f'''terraform {{
  required_providers {{
    aws = {{
      source  = "hashicorp/aws"
      version = "{version}"
    }}
  }}
{backend}}}

provider "aws" {{
  region = "us-east-1"
}}
'''


BUCKET, KEY, TABLE = "fixitlab-tfstate-prod", "platform/terraform.tfstate", "tf-locks"
LOCK_KEY = f"s3:{BUCKET}/{KEY}"
STALE_ID = "8f3c2a1e-5b7d-4c9a-a6e2-1d4b7f90c3aa"
LIVE_ID = "c41b9e07-2d6a-4f83-b5c0-7e1a93d28f44"
INIT_APPLY = ["terraform init", "terraform apply -auto-approve"]


def _remote_state(p: Probe) -> dict:
    return ((p.state["tfw"]["remote"]["buckets"].get(BUCKET) or {}).get("objects") or {}).get(KEY) or cli.empty_state()


def _locks_on_state(p: Probe) -> list[dict]:
    return [v for k, v in p.state["tfw"]["locks"].items() if k == LOCK_KEY]


# ── 1. stale lock: force-unlock is justified ───────────────────────────────────

LOCK_MAIN = head(backend=S3_BACKEND) + '''
resource "aws_cloudwatch_log_group" "api" {
  name              = "/platform/api"
  retention_in_days = 14
}

resource "aws_sqs_queue" "jobs" {
  name = "platform-jobs"
}
'''


def _put_lock(st: dict, lock_id: str, who: str, created: int, op_id: str, status: str, ends: int | None, effect: dict | None = None) -> None:
    tfw = st["tfw"]
    tfw["locks"][LOCK_KEY] = {"ID": lock_id, "Path": KEY, "Operation": "OperationTypeApply", "Who": who, "Version": cli.TF_VERSION,
                              "Created": cli.clock_str(created), "Info": ""}
    tfw["ops"].append({"id": op_id, "kind": "terraform apply", "who": who, "status": status, "started": created, "ends": ends,
                       "lock_id": lock_id, "lock_key": LOCK_KEY, "effect": effect or {}, "crashed": status == "crashed"})


def _stale_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        record_ids(st, "aws_cloudwatch_log_group.api", "aws_sqs_queue.jobs")
        st["tfw"]["lab"]["serial"] = Probe(st).tf_state()["serial"]
        _put_lock(st, STALE_ID, "runner@ci-build-17", -6 * 3600, "terraform-ci #4412", "crashed", None)
    bootstrap(state, LOCK_MAIN, steps=INIT_APPLY, after=LOCK_MAIN.replace("retention_in_days = 14", "retention_in_days = 30"),
              remote_bucket=BUCKET, lock_table=TABLE, mutate=mutate,
              runbook=("Ticket TF-2288. The platform pipeline has been red since 01:30: every plan fails with 'Error acquiring the state lock'. "
                       "The pending change is the log retention going from 14 to 30 days (compliance).\n"
                       "The lock table is tf-locks in the AWS account. Decide whether the lock can be removed before you remove it."))


def _stale_t1(p: Probe):
    held = _locks_on_state(p)
    return (not held), "the state is still locked by an old job; find out whether that job is alive before unlocking"


def _stale_t2(p: Probe):
    g = p.res("aws_cloudwatch_log_group.api")
    if not g:
        return False, "the log group is missing from the state"
    if (p.cloud("aws_cloudwatch_log_group", g["id"]) or {}).get("retention_in_days") != 30:
        return False, "the real log group still has 14-day retention: apply the pending change"
    return (_remote_state(p)["serial"] > (p.state["tfw"].get("lab") or {}).get("serial", 0)), "the remote state was not updated"


def _stale_t3(p: Probe):
    if _locks_on_state(p):
        return False, "the state is locked again"
    if not p.res("aws_cloudwatch_log_group.api") or (p.res("aws_cloudwatch_log_group.api")["attrs"].get("retention_in_days") != 30):
        return False, "the retention change is not in the state yet"
    pl = p.plan()
    return pl.clean, pl.why()


def _stale_keep(p: Probe):
    q = p.res("aws_sqs_queue.jobs")
    if not q or q["id"] != tl.baseline_id(p.state, "aws_sqs_queue.jobs"):
        return False, "the jobs queue was touched"
    if p.audit["force_unlocks"] > 1:
        return False, "more than one lock was force-unlocked"
    return True, ""


LABS.register(
    "terraform-backend-lock-stuck", title="Every plan fails: the state lock is held by a dead CI job",
    ticket="The S3/DynamoDB state lock has been held for six hours. Confirm the holder is dead, release exactly that lock, and ship the pending retention change.",
    setup=_stale_setup,
    tasks=[
        ("unlocked", "The stale state lock is released (the state is not locked)",
         "The error prints a Lock ID, who holds it and when. The runbook shows the CI job state. Only when the holder is gone: terraform force-unlock -force <ID>.", pred(_stale_t1)),
        ("applied", "The pending 30-day retention change is applied through a normal locked apply",
         "-lock=false would skip the lock rather than clear it; once the lock is released, plan and apply as usual.", pred(_stale_t2)),
        ("converged", "Plan is clean and the state is unlocked",
         "Finish with a plan; the state must not be left locked.", pred(_stale_t3)),
    ],
    constraints=[pred(_stale_keep)],
    limitations=LIMITATIONS + ["The DynamoDB lock table is modelled as one lock record per state; consistency delays and lock digests are not."],
)


# ── 2. live lock: waiting is right, force-unlock is wrong ─────────────────────

LIVE_BEFORE = head(backend=S3_BACKEND) + '''
resource "aws_cloudwatch_log_group" "api" {
  name              = "/platform/api"
  retention_in_days = 14
}
'''
LIVE_AFTER = head(backend=S3_BACKEND) + '''
resource "aws_cloudwatch_log_group" "api" {
  name              = "/platform/api"
  retention_in_days = 30

  tags = {
    Team = "platform"
  }
}
'''


def _live_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        record_ids(st, "aws_cloudwatch_log_group.api")
        backend = {"type": "s3", "bucket": BUCKET, "key": KEY}
        _put_lock(st, LIVE_ID, "runner@ci-build-21", -90, "terraform-ci #4421", "running", 150,
                  effect={"bump_state": {"backend": backend, "ws": "default"}, "patch": {"aws_cloudwatch_log_group.api": {"retention_in_days": 30}}})
    bootstrap(state, LIVE_BEFORE, steps=INIT_APPLY, after=LIVE_AFTER, remote_bucket=BUCKET, lock_table=TABLE, mutate=mutate,
              runbook=("Ticket TF-2291. You want to add a Team tag to the platform log group. terraform plan fails with 'Error acquiring the state lock'.\n"
                       "The same repository's release pipeline applies the retention change (14 -> 30 days) that was merged this morning. Check what holds the lock before touching it."))


def _live_op(p: Probe) -> dict:
    return next((o for o in p.state["tfw"]["ops"] if o["id"] == "terraform-ci #4421"), {})


def _live_t1(p: Probe):
    op = _live_op(p)
    if op.get("status") == "interrupted":
        return False, "the CI apply was interrupted by a force-unlock"
    if op.get("status") != "done":
        return False, "the CI release apply (terraform-ci #4421) is still running and holds the lock"
    return (not _locks_on_state(p)), "the CI job finished but the state is still locked"


def _live_t2(p: Probe):
    g = p.res("aws_cloudwatch_log_group.api")
    if not g or (g["attrs"].get("tags") or {}).get("Team") != "platform":
        return False, "the Team=platform tag is not on the log group yet"
    return ((p.cloud("aws_cloudwatch_log_group", g["id"]) or {}).get("tags") or {}).get("Team") == "platform", "the real log group has no Team tag"


def _live_t3(p: Probe):
    g = p.res("aws_cloudwatch_log_group.api")
    if not g or g["attrs"].get("retention_in_days") != 30:
        return False, "the CI pipeline's 30-day retention change is not in the state"
    pl = p.plan()
    return pl.clean, pl.why()


def _live_guard(p: Probe):
    a = p.audit
    if a["live_lock_broken"] or _live_op(p).get("status") == "interrupted":
        return False, "you force-unlocked a lock held by a RUNNING apply: terraform-ci #4421 was interrupted mid-write and the release must be re-run"
    if a["lock_bypassed_live"]:
        return False, "you applied with -lock=false while another apply held the lock: two writers on one state can corrupt it"
    if a["force_unlocks"]:
        return False, "force-unlock was used although the lock holder was alive"
    return True, ""


LABS.register(
    "tf-lock-held-by-live-apply", title="Plan blocked by a lock held by a running apply",
    ticket="You need to add a tag but the state is locked. Work out whether the holder is dead or alive; never break a lock a live apply is using.",
    setup=_live_setup,
    tasks=[
        ("holder-finished", "The release pipeline's apply (terraform-ci #4421) finishes by itself and releases the lock",
         "The runbook shows the job is RUNNING with a heartbeat. -lock-timeout makes Terraform wait for the lock instead of failing.", pred(_live_t1)),
        ("tag-applied", "Your Team=platform tag is applied to the log group",
         "After the lock is free, plan and apply your change in the normal way.", pred(_live_t2)),
        ("converged", "The CI's retention change is in state alongside your tag and plan is clean",
         "Re-plan after applying; both changes should now be in state.", pred(_live_t3)),
    ],
    constraints=[pred(_live_guard)],
    limitations=LIMITATIONS + ["Time is simulated: each CLI command advances the clock 20 seconds and -lock-timeout waits fast-forward it."],
)


# ── 3. migrate local state to a remote backend ─────────────────────────────────

RS_BEFORE = head() + '''
resource "aws_cloudwatch_log_group" "api" {
  name              = "/platform/api"
  retention_in_days = 30
}

resource "aws_sqs_queue" "jobs" {
  name = "platform-jobs"
}

resource "aws_s3_bucket" "artifacts" {
  bucket = "acme-platform-artifacts"
}
'''
RS_AFTER = RS_BEFORE.replace("}\n\nprovider", '''  backend "s3" {
    bucket         = "fixitlab-tf-state-prod"
    key            = "platform/terraform.tfstate"
    region         = "us-east-1"
    dynamodb_table = "tf-locks"
  }
}

provider''', 1)


def _rs_setup(state: dict) -> None:
    bootstrap(state, RS_BEFORE, steps=INIT_APPLY, after=RS_AFTER, remote_bucket=BUCKET, lock_table=TABLE,
              mutate=lambda st: record_ids(st, "aws_cloudwatch_log_group.api", "aws_sqs_queue.jobs", "aws_s3_bucket.artifacts"),
              runbook=("Ticket TF-2330. The platform stack has run from a laptop's local state file. Platform wants it in the shared S3 backend "
                       f"(bucket {BUCKET}, DynamoDB lock table {TABLE}, encrypted: the state holds secrets). A backend block was added but it does not work yet.\n"
                       "Existing infrastructure must not be re-created: the state has to move with the code."))


def _rs_cfg(p: Probe):
    cfg = core.load_config(p.files())
    return cfg, cfg.root.backend


def _rs_t1(p: Probe):
    cfg, b = _rs_cfg(p)
    if not b or b["type"] != "s3":
        return False, "no s3 backend block is configured"
    vals = {k: (a.expr[1] if a.expr[0] == "lit" else None) for k, a in b["attrs"].items()}
    if vals.get("bucket") not in p.state["tfw"]["remote"]["buckets"]:
        return False, f"backend bucket {vals.get('bucket')!r} does not exist; init fails with NoSuchBucket"
    if vals.get("dynamodb_table") not in p.state["tfw"]["remote"]["tables"]:
        return False, f"lock table {vals.get('dynamodb_table')!r} does not exist"
    if vals.get("encrypt") is not True:
        return False, "the backend must set encrypt = true: the state contains secrets"
    return True, ""


def _rs_t2(p: Probe):
    st = _remote_state(p)
    ids = {a: e["id"] for a, e in st["resources"].items()}
    want = (p.state["tfw"].get("lab") or {}).get("ids", {})
    missing = [a for a, i in want.items() if ids.get(a) != i]
    if missing:
        return False, f"the remote state does not contain the existing {', '.join(missing)}: migrate the state, do not start empty"
    return True, ""


def _rs_t3(p: Probe):
    b = (p.state["tfw"]["init"] or {}).get("backend") or {}
    if b.get("type") != "s3":
        return False, "terraform init has not switched to the s3 backend yet"
    pl = p.plan()
    return pl.clean, pl.why()


def _rs_keep(p: Probe):
    want = (p.state["tfw"].get("lab") or {}).get("ids", {})
    for addr, rid in want.items():
        rtype = addr.split(".")[0]
        if not p.cloud(rtype, rid):
            return False, f"{addr} was destroyed and re-created"
    return True, ""


LABS.register(
    "terraform-remote-state-empty", title="Moving local state to S3: the new backend is empty",
    ticket="Switch the stack to the shared S3 backend without re-creating any infrastructure.",
    setup=_rs_setup,
    tasks=[
        ("backend-config", "The backend block names the real bucket and lock table and enables encryption",
         "terraform init prints the failure: read the bucket name carefully against the runbook, and add encrypt = true.", pred(_rs_t1)),
        ("state-migrated", "The existing state is in the remote bucket (migrated, not started empty)",
         "Changing a backend asks Terraform to copy state: init -migrate-state copies it, -reconfigure ignores it.", pred(_rs_t2)),
        ("converged", "Terraform uses the s3 backend and plan is clean (nothing to create)",
         "Run terraform plan: a plan that wants to create everything means the new backend has no state.", pred(_rs_t3)),
    ],
    constraints=[pred(_rs_keep)],
    limitations=LIMITATIONS + ["The migration prompt is replaced by explicit init flags (-migrate-state / -reconfigure / -force-copy)."],
)


# ── 4. provider lock file does not match the constraint ───────────────────────

PV_RES = '''
resource "aws_s3_bucket" "logs" {
  bucket = "acme-logs-prod"
}

resource "aws_s3_bucket_versioning" "logs" {
  bucket = aws_s3_bucket.logs.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_instance" "bastion" {
  ami           = "ami-0c55b159cbfafe1f0"
  instance_type = "t3.micro"
}
'''


def _pv_setup(state: dict) -> None:
    bootstrap(state, head("~> 4.0") + PV_RES, steps=INIT_APPLY, after=head("~> 5.0") + PV_RES,
              mutate=lambda st: record_ids(st, "aws_s3_bucket.logs", "aws_instance.bastion"),
              runbook=("Ticket TF-2404. The security baseline requires AWS provider 5.x everywhere; the constraint in code was bumped from ~> 4.0 to ~> 5.0 in PR #812. "
                       "Since the merge, terraform plan and init fail on every laptop and in CI.\n"
                       "Do not loosen the constraint: 4.x is below the baseline. Existing infrastructure must not change."))


def _pv_lock_version(p: Probe) -> str:
    return (cli.Session(p.state).lock_entries().get("registry.terraform.io/hashicorp/aws") or {}).get("version", "")


def _pv_constraint(p: Probe) -> str:
    cfg = core.load_config(p.files())
    return (cfg.root.required_providers.get("aws") or {}).get("version", "")


def _pv_t1(p: Probe):
    v, c = _pv_lock_version(p), _pv_constraint(p)
    if not v:
        return False, "there is no aws entry in .terraform.lock.hcl"
    return cli.satisfies(v, c), f"the lock file pins aws {v}, which does not satisfy the configured constraint {c!r}"


def _pv_t2(p: Probe):
    inst = (p.state["tfw"]["init"].get("providers") or {}).get("hashicorp/aws", "")
    if not inst or not cli.satisfies(inst, _pv_constraint(p)):
        return False, "the installed provider does not satisfy the constraint: re-run terraform init with the right flag"
    return cli.satisfies(_pv_lock_version(p), _pv_constraint(p)), "the lock file and the installed provider disagree"


def _pv_t3(p: Probe):
    pl = p.plan()
    if not pl.clean:
        return False, pl.why()
    return cli.satisfies(_pv_lock_version(p), _pv_constraint(p)), "the lock file still pins an old provider"


def _pv_keep(p: Probe):
    c = _pv_constraint(p)
    if not c or cli.satisfies("4.67.0", c):
        return False, f"the constraint {c!r} accepts the old 4.x provider: it was loosened or removed instead of fixing the lock"
    for addr in ("aws_s3_bucket.logs", "aws_instance.bastion"):
        r = p.res(addr)
        if not r or r["id"] != tl.baseline_id(p.state, addr):
            return False, f"{addr} changed or is missing from the state"
    return True, ""


LABS.register(
    "terraform-provider-version-conflict", title="init fails: the lock file pins an older provider than the code requires",
    ticket="After a provider constraint bump, init and plan fail. Move to AWS provider 5.x without loosening the constraint or touching infrastructure.",
    setup=_pv_setup,
    tasks=[
        ("lock-matches", "The dependency lock file selects an AWS provider version that satisfies the configured constraint",
         "Read the init error: the lock file records the selected version and only an explicit upgrade may move it.", pred(_pv_t1)),
        ("installed", "A 5.x provider is installed by terraform init",
         "init must be told it may change the locked selection; check terraform version for the installed provider.", pred(_pv_t2)),
        ("converged", "Plan is clean against the upgraded provider",
         "After the upgrade, plan should show no changes to existing infrastructure.", pred(_pv_t3)),
    ],
    constraints=[pred(_pv_keep)],
    limitations=LIMITATIONS + ["Provider schema differences between 4.x and 5.x are not modelled: the lab grades the dependency selection, not behavioural changes."],
)


# ── 5. workspace mix-up ──────────────────────────────────────────────────────

WS_MAIN = head() + '''
variable "release_tag" {
  type    = string
  default = "v2.7"
}

locals {
  sizes = {
    staging = "t3.small"
    prod    = "t3.large"
  }
}

resource "aws_instance" "app" {
  ami           = "ami-0c55b159cbfafe1f0"
  instance_type = local.sizes[terraform.workspace]

  tags = {
    Name    = "app-${terraform.workspace}"
    Release = var.release_tag
  }
}
'''


def _ws_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        for ws in ("prod", "staging"):
            record_ids(st, "aws_instance.app", ws=ws)
            st["tfw"]["lab"].setdefault("by_ws", {})[ws] = (Probe(st).res("aws_instance.app", ws) or {}).get("id")
        st["tfw"]["lab"]["ids"] = {}
    bootstrap(state, WS_MAIN, steps=["terraform init", "terraform workspace new prod", "terraform apply -auto-approve",
                                     "terraform workspace new staging", "terraform apply -auto-approve", "terraform workspace select prod"],
              after=WS_MAIN.replace('default = "v2.7"', 'default = "v2.8"'), mutate=mutate, workspace="prod",
              runbook=("Ticket TF-2419. Roll release v2.8 out to STAGING only (the default for release_tag was already bumped in main.tf). "
                       "Production is frozen until Thursday's change window: the prod instance must stay on v2.7.\n"
                       "Workspaces in this stack: prod and staging. Check where you are before you plan."))


def _ws_t1(p: Probe):
    return p.state["tfw"]["workspace"] == "staging", f"you are in the {p.state['tfw']['workspace']} workspace; the rollout is for staging"


def _ws_t2(p: Probe):
    r = p.res("aws_instance.app", "staging")
    if not r or (r["attrs"].get("tags") or {}).get("Release") != "v2.8":
        return False, "the staging instance is not on release v2.8 yet"
    return (((p.cloud("aws_instance", r["id"]) or {}).get("tags") or {}).get("Release") == "v2.8"), "the real staging instance is not on v2.8"


def _ws_t3(p: Probe):
    if not (p.state["tfw"]["workspace"] == "staging" and (p.res("aws_instance.app", "staging") or {}).get("attrs", {}).get("tags", {}).get("Release") == "v2.8"):
        return False, "staging is not updated yet"
    pl = p.with_workspace("staging").plan()
    return pl.clean, pl.why()


def _ws_prod(p: Probe):
    r = p.res("aws_instance.app", "prod")
    if not r or r["id"] != (p.state["tfw"]["lab"].get("by_ws") or {}).get("prod"):
        return False, "the prod instance was replaced"
    tag = ((p.cloud("aws_instance", r["id"]) or {}).get("tags") or {}).get("Release")
    return tag == "v2.7", f"production now runs {tag}: it is frozen on v2.7 until the change window"


LABS.register(
    "terraform-workspace-wrong", title="Rolling out to staging from the production workspace",
    ticket="Release v2.8 is for staging only. You are in the wrong workspace: switch, roll out staging, and leave production on v2.7.",
    setup=_ws_setup,
    tasks=[
        ("in-staging", "You are working in the staging workspace",
         "terraform workspace show/list tell you where you are; terraform plan applies to the SELECTED workspace's state.", pred(_ws_t1)),
        ("staging-v28", "The staging instance runs release v2.8",
         "Select staging, read the plan to confirm it only touches staging's instance, then apply.", pred(_ws_t2)),
        ("converged", "Staging plan is clean",
         "Re-plan in staging; nothing should be left to change.", pred(_ws_t3)),
    ],
    constraints=[pred(_ws_prod)],
    limitations=LIMITATIONS + ["Only the local backend's workspaces are modelled with `terraform.workspace`; remote workspaces use the s3 env:/ prefix."],
)


# ── 6. sensitive values: outputs, committed files and state ───────────────────

SECRET = "sim-billing-pass-2026"   # SIMULATED-CREDENTIAL: lab flavour for a training console, not a real secret


def _sens_main(var_sensitive: bool, out_sensitive: bool) -> str:
    return head() + f'''
variable "db_password" {{
  type      = string
  sensitive = {str(var_sensitive).lower()}
}}

resource "aws_db_instance" "main" {{
  identifier              = "billing-db"
  engine                  = "postgres"
  instance_class          = "db.t3.medium"
  allocated_storage       = 50
  username                = "billing"
  password                = var.db_password
  backup_retention_period = 7
}}

output "db_endpoint" {{
  value = aws_db_instance.main.address
}}

output "db_password" {{
  value     = var.db_password
{"  sensitive = true" + chr(10) if out_sensitive else ""}}}
'''


SENS_TFVARS = f'db_password = "{SECRET}"\n'


def _sens_setup(state: dict) -> None:
    bootstrap(state, {"main.tf": _sens_main(False, False), "terraform.tfvars": SENS_TFVARS}, steps=INIT_APPLY,
              after={"main.tf": _sens_main(True, False), "terraform.tfvars": SENS_TFVARS},
              mutate=lambda st: record_ids(st, "aws_db_instance.main"),
              runbook=("Ticket TF-2433 (security finding). The billing database password is committed in terraform.tfvars and the pipeline log prints it in the outputs. "
                       "Someone has already marked the variable sensitive, and now terraform plan fails.\n"
                       "Required: the password must not exist in any committed file, outputs must not reveal it, and the password is supplied at run time "
                       f"(-var or TF_VAR_db_password). Training value of the current password (simulated): {SECRET}\n"
                       "Note: marking a value sensitive hides it in plan/apply output and `terraform output`; it is still stored in the state file in plain text, "
                       "which is why the state backend must be encrypted and access-controlled."))


def _sens_files(p: Probe) -> list[str]:
    return [n for n, c in p.files().items() if isinstance(c, str) and SECRET in c]


def _sens_t1(p: Probe):
    pl = p.plan(f"-var db_password={SECRET}")
    return pl.ok, pl.why()


def _sens_t2(p: Probe):
    leaks = _sens_files(p)
    if leaks:
        return False, f"the password is still written in {', '.join(leaks)}"
    cfg = core.load_config(p.files())
    d = cfg.root.variables.get("db_password")
    return bool(d and d.sensitive), "var.db_password must stay marked sensitive"


def _sens_t3(p: Probe):
    st = p.tf_state()
    out = (st.get("outputs") or {}).get("db_password")
    if out is not None and not out.get("sensitive"):
        return False, "the db_password output is still recorded in state as a plain (non-sensitive) output: apply after fixing it"
    if _sens_files(p):
        return False, "the password is still committed in a file"
    r = st["resources"].get("aws_db_instance.main")
    if not r or r["id"] != tl.baseline_id(p.state, "aws_db_instance.main"):
        return False, "the database was replaced"
    pl = p.plan(f"-var db_password={SECRET}")
    return pl.clean, pl.why()


def _sens_keep(p: Probe):
    live = p.cloud("aws_db_instance", tl.baseline_id(p.state, "aws_db_instance.main") or "") or {}
    if live.get("password") != SECRET:
        return False, "the database password was changed: only where it is stored should change"
    return True, ""


LABS.register(
    "terraform-output-sensitive-leak", title="Sensitive value in an output and a password committed in tfvars",
    ticket="plan fails with 'Output refers to sensitive values' and the password sits in git. Hide it, remove it from files, and supply it at run time.",
    setup=_sens_setup,
    tasks=[
        ("plan-ok", "terraform plan succeeds: the password output is marked sensitive (or removed)",
         "The error shows the exact argument to add to the output block.", pred(_sens_t1)),
        ("no-literal", "The password is no longer written in any committed file, and var.db_password stays sensitive",
         "Remove it from terraform.tfvars and any default; pass it with -var or export TF_VAR_db_password for the run.", pred(_sens_t2)),
        ("applied", "An apply with the secret supplied at run time recorded the output as sensitive; plan is clean",
         "State outputs are only rewritten by an apply. After it, terraform output (without a name) lists the value as <sensitive>.", pred(_sens_t3)),
    ],
    constraints=[pred(_sens_keep)],
    limitations=LIMITATIONS + ["`terraform output NAME` prints a sensitive value in clear text exactly like the real CLI; this is expected and worth noticing."],
)
