"""Terraform labs, family 4: refactoring, ownership and lifecycle.

rename with `moved`, handing an object to another team (`removed` / `state rm`), moving resources into a module, narrow
`ignore_changes`, importing with configuration that must match, keyed imports, a tainted resource, replacing exactly one
instance, and replacing a security group that is still in use (`create_before_destroy` + `name_prefix`).
Every task is a predicate over files / state / cloud / a scratch plan.
"""

from __future__ import annotations

from . import terraform_core as core
from . import terraform_labs as tl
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


def _ignored(p: Probe, key: str) -> list[str]:
    rb = _cfg(p).root.resources.get(key)
    a = (rb.lifecycle.get("ignore_changes") if rb else None)
    if a is None:
        return []
    if a.expr[0] == "trav":
        return [a.expr[1]]
    return [i[1] for i in a.expr[1] if i[0] == "trav"]


# ── 1. rename a resource with a moved block ───────────────────────────────────────

REN_BEFORE = head() + '''
resource "aws_s3_bucket" "logs" {
  bucket = "acme-audit-logs"

  tags = {
    Team = "security"
  }
}

resource "aws_s3_bucket_versioning" "logs" {
  bucket = aws_s3_bucket.logs.id

  versioning_configuration {
    status = "Enabled"
  }
}
'''
REN_AFTER = REN_BEFORE.replace('"logs"', '"audit_logs"').replace("aws_s3_bucket.logs.id", "aws_s3_bucket.audit_logs.id")


def _ren_setup(state: dict) -> None:
    bootstrap(state, REN_BEFORE, steps=INIT_APPLY, after=REN_AFTER,
              mutate=lambda st: record_ids(st, "aws_s3_bucket.logs", "aws_s3_bucket_versioning.logs"),
              runbook=("Ticket TF-2412. The audit bucket resource was renamed in code from `logs` to `audit_logs` to follow the naming standard. "
                       "terraform plan now wants to destroy acme-audit-logs and create a new, empty bucket of the same name.\n"
                       "This is a pure rename: the bucket and its versioning setting must stay exactly as they are."))


def _ren_t1(p: Probe):
    pl = p.plan()
    if not pl.ok:
        return False, pl.why()
    bad = [a for a in pl.actions("delete", "replace") if a.startswith("aws_s3_bucket")]
    return (not bad), f"terraform plan still destroys {', '.join(bad)}"


def _ren_t2(p: Probe):
    for new, old in (("aws_s3_bucket.audit_logs", "aws_s3_bucket.logs"), ("aws_s3_bucket_versioning.audit_logs", "aws_s3_bucket_versioning.logs")):
        r = p.res(new)
        if not r:
            return False, f"{new} is not in the state: the object is still recorded under {old}"
        if not tl.same_object(p.state, new, old):
            return False, f"{new} is a different object from the original {old}"
        if p.res(old):
            return False, f"{old} is still in the state as a second object"
    return True, ""


def _ren_t3(p: Probe):
    if not p.cloud("aws_s3_bucket", "acme-audit-logs"):
        return False, "the original acme-audit-logs bucket no longer exists"
    pl = p.plan()
    return pl.clean, pl.why()


def _ren_keep(p: Probe):
    rs = _cfg(p).root.resources
    if "aws_s3_bucket.audit_logs" not in rs or "aws_s3_bucket.logs" in rs:
        return False, "the rename must stay: keep the audit_logs resource and do not bring back the old name"
    return True, ""


LABS.register(
    "tf-rename-moved-block", title="Renamed resource: plan wants to destroy the audit bucket",
    ticket="A resource label was renamed in code and plan now destroys and re-creates the audit bucket. Tell Terraform it is the same object.",
    setup=_ren_setup,
    tasks=[
        ("no-destroy", "terraform plan no longer destroys or replaces any S3 bucket object",
         "Terraform tracks objects by address. A moved block (from/to) or terraform state mv records that an existing object has a new address.", pred(_ren_t1)),
        ("renamed-in-state", "State holds the bucket and its versioning under the new audit_logs addresses, with the original ids",
         "There are two resources to move: the bucket and aws_s3_bucket_versioning. The old addresses must be gone from the state afterwards.", pred(_ren_t2)),
        ("converged", "The original bucket still exists and plan is clean",
         "A moved block is recorded by an apply; state mv edits the state at once. Finish with terraform plan: it must show no changes.", pred(_ren_t3)),
    ],
    constraints=[pred(_ren_keep)],
    limitations=LIMITATIONS,
)


# ── 2. hand an object to another team: forget it, do not destroy it ────────────────

HAND_BEFORE = head() + '''
resource "aws_sqs_queue" "orders" {
  name                       = "orders"
  visibility_timeout_seconds = 60
}

resource "aws_sqs_queue" "billing_events" {
  name                       = "billing-events"
  visibility_timeout_seconds = 120
}

resource "aws_cloudwatch_log_group" "orders" {
  name              = "/orders/consumer"
  retention_in_days = 30
}
'''
HAND_AFTER = head() + '''
resource "aws_sqs_queue" "orders" {
  name                       = "orders"
  visibility_timeout_seconds = 60
}

resource "aws_cloudwatch_log_group" "orders" {
  name              = "/orders/consumer"
  retention_in_days = 30
}
'''


def _hand_setup(state: dict) -> None:
    bootstrap(state, HAND_BEFORE, steps=INIT_APPLY, after=HAND_AFTER,
              mutate=lambda st: record_ids(st, "aws_sqs_queue.orders", "aws_cloudwatch_log_group.orders", "aws_sqs_queue.billing_events"),
              runbook=("Ticket TF-2377. The billing team now owns the billing-events queue and manages it from their own repository. "
                       "Someone deleted its block from this stack, and terraform plan now proposes to destroy the live queue, which carries production traffic.\n"
                       "This stack must stop managing billing-events WITHOUT touching the queue itself."))


def _hand_t1(p: Probe):
    pl = p.plan()
    if not pl.ok:
        return False, pl.why()
    bad = [a for a in pl.actions("delete", "replace") if a == "aws_sqs_queue.billing_events"]
    return (not bad), "terraform plan still destroys aws_sqs_queue.billing_events"


def _hand_t2(p: Probe):
    if not p.cloud("aws_sqs_queue", "billing-events"):
        return False, "the billing-events queue was destroyed"
    if p.res("aws_sqs_queue.billing_events"):
        return False, "aws_sqs_queue.billing_events is still in this stack's state"
    return True, ""


def _hand_t3(p: Probe):
    for addr in ("aws_sqs_queue.orders", "aws_cloudwatch_log_group.orders"):
        if not tl.same_object(p.state, addr):
            return False, f"{addr} was changed or replaced: only billing-events should leave this stack"
    if p.res("aws_sqs_queue.billing_events") or not p.cloud("aws_sqs_queue", "billing-events"):
        return False, "billing-events must exist in the account and be absent from this state"
    pl = p.plan()
    return pl.clean, pl.why()


def _hand_keep(p: Probe):
    if "aws_sqs_queue.billing_events" in _cfg(p).root.resources:
        return False, "adding the resource block back keeps this stack managing the queue: the billing team owns it now"
    return True, ""


LABS.register(
    "tf-state-rm-handoff", title="Hand a queue to another team without destroying it",
    ticket="The billing-events queue moved to another team's stack. Remove it from this state; the live queue must survive.",
    setup=_hand_setup,
    tasks=[
        ("no-destroy", "terraform plan no longer proposes to destroy aws_sqs_queue.billing_events",
         "Deleting a resource block makes Terraform destroy the object. To stop managing an object you must remove it from the state, not just from code.", pred(_hand_t1)),
        ("forgotten", "billing-events still exists in the account and is no longer in this stack's state",
         "Either terraform state rm <address>, or a removed block with lifecycle { destroy = false } applied once, takes an object out of the state without destroying it.", pred(_hand_t2)),
        ("converged", "orders queue and log group untouched, plan is clean",
         "A removed block only takes effect on apply; run terraform plan afterwards and expect no changes.", pred(_hand_t3)),
    ],
    constraints=[pred(_hand_keep)],
    limitations=LIMITATIONS,
)


# ── 3. move resources into a module ──────────────────────────────────────────────

MOD_BEFORE = head() + '''
resource "aws_sqs_queue" "jobs" {
  name                       = "jobs-prod"
  visibility_timeout_seconds = 120
}

resource "aws_cloudwatch_log_group" "jobs" {
  name              = "/jobs/worker"
  retention_in_days = 30
}
'''
MOD_AFTER = {
    "main.tf": head() + '''
module "worker" {
  source     = "./modules/worker"
  queue_name = "jobs-prod"
  log_group  = "/jobs/worker"
}
''',
    "modules/worker/variables.tf": '''variable "queue_name" {
  type = string
}

variable "log_group" {
  type = string
}
''',
    "modules/worker/main.tf": '''resource "aws_sqs_queue" "jobs" {
  name                       = var.queue_name
  visibility_timeout_seconds = 120
}

resource "aws_cloudwatch_log_group" "jobs" {
  name              = var.log_group
  retention_in_days = 30
}
''',
}


def _modmv_setup(state: dict) -> None:
    bootstrap(state, MOD_BEFORE, steps=INIT_APPLY, after=MOD_AFTER,
              mutate=lambda st: record_ids(st, "aws_sqs_queue.jobs", "aws_cloudwatch_log_group.jobs"),
              runbook=("Ticket TF-2440. The worker's queue and log group were moved into modules/worker so other environments can reuse them. "
                       "The module is correct, but terraform plan destroys the live jobs-prod queue and creates a new one in the module.\n"
                       "Re-address the two existing objects into the module; nothing may be destroyed."))


def _modmv_t1(p: Probe):
    pl = p.plan()
    if not pl.ok:
        return False, pl.why()
    bad = pl.actions("delete", "replace")
    return (not bad), f"terraform plan still destroys {', '.join(bad[:3])}"


def _modmv_t2(p: Probe):
    for old in ("aws_sqs_queue.jobs", "aws_cloudwatch_log_group.jobs"):
        new = f"module.worker.{old}"
        r = p.res(new)
        if not r:
            return False, f"{new} is not in the state yet"
        if not tl.same_object(p.state, new, old):
            return False, f"{new} is a different object from the original {old}"
        if p.res(old):
            return False, f"{old} is still in the state at the root"
    return True, ""


def _modmv_t3(p: Probe):
    if not (p.cloud("aws_sqs_queue", "jobs-prod") and p.cloud("aws_cloudwatch_log_group", "/jobs/worker")):
        return False, "one of the original objects no longer exists"
    pl = p.plan()
    return pl.clean, pl.why()


def _modmv_keep(p: Probe):
    if "worker" not in _cfg(p).root.modules:
        return False, "the module call must stay: moving the resources back out undoes the refactor"
    return True, ""


LABS.register(
    "tf-moved-into-module", title="Refactor into a module without destroying the queue",
    ticket="Two resources were moved into a child module and plan wants to destroy and re-create them. Re-address the existing objects.",
    setup=_modmv_setup,
    tasks=[
        ("no-destroy", "terraform plan no longer destroys anything",
         "A moved block may point into a module: to = module.<name>.<type>.<name>. terraform state mv accepts the same addresses.", pred(_modmv_t1)),
        ("in-module", "The queue and the log group are recorded under module.worker with their original ids",
         "There are two objects to move and each needs its own moved block or state mv. The root addresses must disappear from the state.", pred(_modmv_t2)),
        ("converged", "Both original objects exist and plan is clean",
         "Apply (for moved blocks) and then plan once more: no changes means code and state agree.", pred(_modmv_t3)),
    ],
    constraints=[pred(_modmv_keep)],
    limitations=LIMITATIONS,
)


# ── 4. narrow ignore_changes next to a tagging bot ──────────────────────────────────

IGN_BEFORE = head() + f'''
resource "aws_instance" "worker" {{
  ami           = "{IMG}"
  instance_type = "t3.small"
  subnet_id     = "{SUBNET}"

  tags = {{
    Name = "batch-worker"
    Env  = "prod"
  }}
}}
'''
IGN_AFTER = IGN_BEFORE.replace("t3.small", "t3.medium")


def _ign_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        iid = (Probe(st).res("aws_instance.worker") or {})["id"]
        row = tl.cloud_of(st).read("aws_instance", iid)
        tl.cloud_of(st).mutate("aws_instance", iid, tags={**row["tags"], "CostCenter": "cc-4410", "LastScan": "2026-10-26"})
        record_ids(st, "aws_instance.worker")
    bootstrap(state, IGN_BEFORE, steps=INIT_APPLY, after=IGN_AFTER, mutate=mutate,
              runbook=("Ticket TF-2461. A cost-tagging bot adds CostCenter and LastScan tags to every instance each night; Finance needs them to stay. "
                       "Every terraform apply removes them again and the nightly drift job then flags the instance.\n"
                       "Also in this change: resize batch-worker from t3.small to t3.medium, in place. Make Terraform leave the bot's tags alone WITHOUT giving up control of the rest of the instance."))


def _ign_t1(p: Probe):
    got = _ignored(p, "aws_instance.worker")
    if "all" in got:
        return False, "ignore_changes = all stops Terraform managing the instance at all: ignore only the tags"
    if "tags" not in got:
        return False, "the instance block does not ignore changes to tags yet"
    return True, ""


def _ign_t2(p: Probe):
    r = p.res("aws_instance.worker")
    if not r or not tl.same_object(p.state, "aws_instance.worker"):
        return False, "the instance was replaced instead of resized in place"
    live = p.cloud("aws_instance", r["id"]) or {}
    if live.get("instance_type") != "t3.medium":
        return False, "the instance is not t3.medium yet"
    if (live.get("tags") or {}).get("CostCenter") != "cc-4410" or "LastScan" not in (live.get("tags") or {}):
        return False, "the bot's CostCenter and LastScan tags were removed from the instance"
    return True, ""


def _ign_t3(p: Probe):
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-ignore-changes-tags", title="Stop fighting the tagging bot: narrow ignore_changes",
    ticket="A bot owns two tags and every apply strips them. Ignore changes to tags only, and still resize the instance in place.",
    setup=_ign_setup,
    tasks=[
        ("ignore-tags", "The instance ignores changes to tags (and not to everything)",
         "lifecycle { ignore_changes = [...] } lists the arguments Terraform must not try to correct. `all` is the sledgehammer.", pred(_ign_t1)),
        ("resized-tags-kept", "The original instance is t3.medium and still carries the bot's tags",
         "Order matters: add the lifecycle rule before applying, or the apply removes the tags first.", pred(_ign_t2)),
        ("converged", "terraform plan is clean",
         "After the apply, plan again; a clean plan with the tags present means Terraform is no longer fighting the bot.", pred(_ign_t3)),
    ],
    limitations=LIMITATIONS,
)


# ── 5. import an existing queue: configuration must match, not overwrite ───────────────

IMPQ_FILES = head() + '''
resource "aws_sqs_queue" "orders" {
  name = "orders"
}

import {
  to = aws_sqs_queue.dlq
  id = "orders-dlq"
}

resource "aws_sqs_queue" "dlq" {
  name = "orders-dlq"
}
'''


def _impq_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        tl.cloud_of(st).create("aws_sqs_queue", {"name": "orders-dlq", "visibility_timeout_seconds": 120, "message_retention_seconds": 1209600, "tags": {}}, "console")
        record_ids(st, "aws_sqs_queue.orders")
    bootstrap(state, HEAD_ORD_ONLY, steps=INIT_APPLY, after=IMPQ_FILES, mutate=mutate,
              runbook=("Ticket TF-2503. The orders dead-letter queue orders-dlq was created by hand during an incident (visibility timeout 120 s, retention 14 days) "
                       "and an import block was added to bring it under Terraform. terraform plan says `1 to import ... 1 to change`: the new resource block has no settings, "
                       "so Terraform would reset the live queue to its defaults.\nImport it WITHOUT changing the queue."))


HEAD_ORD_ONLY = head() + '''
resource "aws_sqs_queue" "orders" {
  name = "orders"
}
'''


def _impq_t1(p: Probe):
    r = p.res("aws_sqs_queue.dlq")
    return (bool(r) and r["id"] == "orders-dlq"), "aws_sqs_queue.dlq is not in the state yet (the import has not happened)"


def _impq_t2(p: Probe):
    live = p.cloud("aws_sqs_queue", "orders-dlq") or {}
    if live.get("visibility_timeout_seconds") != 120 or live.get("message_retention_seconds") != 1209600:
        return False, "the live queue's settings were changed: visibility timeout must stay 120 and retention 1209600"
    return True, ""


def _impq_t3(p: Probe):
    rb = _cfg(p).root.resources.get("aws_sqs_queue.dlq")
    if rb is None or "visibility_timeout_seconds" not in rb.attrs or "message_retention_seconds" not in rb.attrs:
        return False, "the dlq resource block does not declare the queue's real settings yet"
    pl = p.plan()
    return pl.clean, pl.why()


def _impq_keep(p: Probe):
    if not tl.same_object(p.state, "aws_sqs_queue.orders"):
        return False, "the orders queue was replaced"
    return True, ""


LABS.register(
    "tf-import-config-mismatch", title="Import a hand-made queue without resetting its settings",
    ticket="Importing orders-dlq would also change it, because the resource block says nothing about its settings. Make the code describe the real queue.",
    setup=_impq_setup,
    tasks=[
        ("imported", "aws_sqs_queue.dlq is in the state with id orders-dlq",
         "An import block runs on apply; terraform import aws_sqs_queue.dlq orders-dlq does it at once. Read the plan first: it lists what would change.", pred(_impq_t1)),
        ("untouched", "The live queue still has a 120 s visibility timeout and 14 days (1209600 s) retention",
         "Importing records the object; it is the apply of a differing configuration that changes it. Fix the configuration before any apply.", pred(_impq_t2)),
        ("converged", "The resource block declares the real settings and plan is clean",
         "Copy the live values into the block: visibility_timeout_seconds and message_retention_seconds. terraform state show aws_sqs_queue.dlq prints them.", pred(_impq_t3)),
    ],
    constraints=[pred(_impq_keep)],
    limitations=LIMITATIONS,
)


# ── 6. keyed imports ──────────────────────────────────────────────────────────────

KEY_MAIN = head() + '''
variable "groups" {
  type = map(number)
  default = {
    api    = 14
    worker = 30
    web    = 7
    batch  = 3
  }
}

resource "aws_cloudwatch_log_group" "app" {
  for_each          = var.groups
  name              = "/app/${each.key}"
  retention_in_days = each.value
}
'''


def _key_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        cloud = tl.cloud_of(st)
        for name, days in (("api", 14), ("worker", 30), ("web", 7)):
            cloud.create("aws_cloudwatch_log_group", {"name": f"/app/{name}", "retention_in_days": days, "tags": {}}, "console")
    bootstrap(state, KEY_MAIN, steps=["terraform init"], mutate=mutate,
              runbook=("Ticket TF-2519. Three log groups (/app/api, /app/worker, /app/web) were created by hand before this stack existed; the fourth, /app/batch, is new. "
                       "A plain apply would fail on the three that exist. Bring the existing ones under Terraform and let apply create only the new one.\n"
                       "Remember that for_each addresses carry a key: aws_cloudwatch_log_group.app[\"api\"] (quote it for the shell)."))


def _key_t1(p: Probe):
    missing = [k for k in ("api", "worker", "web") if not (p.res(f'aws_cloudwatch_log_group.app["{k}"]') or {}).get("id") == f"/app/{k}"]
    return (not missing), f"not imported yet: {', '.join(missing)}"


def _key_t2(p: Probe):
    r = p.res('aws_cloudwatch_log_group.app["batch"]')
    if not r or not p.cloud("aws_cloudwatch_log_group", "/app/batch"):
        return False, "/app/batch has not been created: it is the one group apply must create"
    return True, ""


def _key_t3(p: Probe):
    for k, days in (("api", 14), ("worker", 30), ("web", 7)):
        live = p.cloud("aws_cloudwatch_log_group", f"/app/{k}") or {}
        if live.get("retention_in_days") != days:
            return False, f"/app/{k} retention was changed from {days} days"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-import-keyed-groups", title="Import three existing log groups into a for_each resource",
    ticket="Three log groups already exist and one is new. Import the existing ones at their keyed addresses and let apply create the missing one.",
    setup=_key_setup,
    tasks=[
        ("imported", "api, worker and web are imported under aws_cloudwatch_log_group.app[...]",
         "terraform import takes the resource address (with its key, quoted) and the real id, which for a log group is its name, e.g. /app/api.", pred(_key_t1)),
        ("batch-created", "/app/batch exists and is in the state",
         "Do not import what does not exist. Once the other three are managed, apply has only one thing left to do.", pred(_key_t2)),
        ("converged", "The imported groups kept their retention and plan is clean",
         "If plan wants to change a retention after the imports, the map in variable \"groups\" disagrees with the live group; compare before applying.", pred(_key_t3)),
    ],
    limitations=LIMITATIONS,
)


# ── 7. a tainted resource that is healthy ──────────────────────────────────────────

TNT_BEFORE = head() + f'''
resource "aws_instance" "api" {{
  ami           = "{IMG}"
  instance_type = "t3.large"
  subnet_id     = "{SUBNET}"

  tags = {{
    Name = "orders-api"
    Env  = "prod"
  }}
}}
'''
TNT_AFTER = TNT_BEFORE.replace('    Env  = "prod"\n', '    Env  = "prod"\n    Owner = "payments"\n')


def _tnt_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        record_ids(st, "aws_instance.api")
        rc, out = tl.cli.run(st, "terraform taint aws_instance.api")
        st["tfw"]["audit"] = tl.cli.fresh_world()["audit"]
    bootstrap(state, TNT_BEFORE, steps=INIT_APPLY, after=TNT_AFTER, mutate=mutate,
              runbook=("Ticket TF-2488. You only want to add an Owner tag to the production API server. terraform plan says `aws_instance.api is tainted, so must be replaced`. "
                       "Last week's deploy failed halfway and the server was marked tainted; it has been healthy since and serves traffic.\nAdd the tag; do NOT replace the server."))


def _tnt_t1(p: Probe):
    r = p.res("aws_instance.api")
    if not r:
        return False, "aws_instance.api is missing from the state"
    return (not r.get("tainted")), "aws_instance.api is still tainted: the next apply will destroy and re-create it"


def _tnt_t2(p: Probe):
    r = p.res("aws_instance.api")
    if not r or not tl.same_object(p.state, "aws_instance.api"):
        return False, "the production server was replaced instead of kept"
    live = p.cloud("aws_instance", r["id"]) or {}
    return (live.get("tags") or {}).get("Owner") == "payments", "the Owner tag is not on the real instance yet"


def _tnt_t3(p: Probe):
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-tainted-untaint", title="Healthy server marked tainted: add the tag without replacing it",
    ticket="A leftover taint makes every apply replace the production API server. Clear the taint, then apply only the new tag.",
    setup=_tnt_setup,
    tasks=[
        ("untainted", "aws_instance.api is no longer tainted",
         "terraform state show prints a tainted resource as `tainted`; terraform untaint <address> clears the mark without touching the server.", pred(_tnt_t1)),
        ("tag-applied", "The original server carries the Owner = payments tag",
         "With the taint gone, plan should show a single in-place update. Apply it.", pred(_tnt_t2)),
        ("converged", "terraform plan is clean",
         "Run terraform plan one more time to confirm nothing else is pending.", pred(_tnt_t3)),
    ],
    limitations=LIMITATIONS,
)


# ── 8. replace exactly one instance of a fleet ──────────────────────────────────────

REP_MAIN = head() + f'''
variable "servers" {{
  type    = set(string)
  default = ["a", "b", "c"]
}}

resource "aws_instance" "web" {{
  for_each      = var.servers
  ami           = "{IMG}"
  instance_type = "t3.small"
  subnet_id     = "{SUBNET}"

  tags = {{
    Name = "web-${{each.key}}"
  }}
}}
'''


def _rep_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        record_ids(st, 'aws_instance.web["a"]', 'aws_instance.web["b"]', 'aws_instance.web["c"]')
        tl.cloud_of(st).mutate("aws_instance", _ids(Probe(st))['aws_instance.web["b"]'], instance_state="impaired")
    bootstrap(state, REP_MAIN, steps=INIT_APPLY, mutate=mutate,
              runbook=("Ticket TF-2530. web-b is stuck in a kernel panic loop (status checks: impaired) and has to be rebuilt from the same configuration. "
                       "web-a and web-c serve production traffic and must not be touched.\nRebuild exactly one instance."))


def _rep_t1(p: Probe):
    r = p.res('aws_instance.web["b"]')
    if not r or tl.same_object(p.state, 'aws_instance.web["b"]'):
        return False, 'aws_instance.web["b"] is still the original, impaired instance'
    return True, ""


def _rep_t2(p: Probe):
    for k in ("a", "c"):
        if not tl.same_object(p.state, f'aws_instance.web["{k}"]'):
            return False, f"web-{k} was replaced: only web-b may be rebuilt"
    return True, ""


def _rep_t3(p: Probe):
    rows = p.cloud_all("aws_instance")
    if len(rows) != 3 or any(r.get("instance_state") != "running" for r in rows):
        return False, "all three instances must exist and be running"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-replace-single-instance", title="Rebuild one wedged instance of a fleet",
    ticket="web-b is impaired. Replace that one instance from the same configuration and leave web-a and web-c alone.",
    setup=_rep_setup,
    tasks=[
        ("b-rebuilt", 'aws_instance.web["b"] is a new instance',
         "terraform apply -replace=<address> plans a destroy-and-create of exactly one instance. terraform taint <address> followed by an apply does the same in two steps.", pred(_rep_t1)),
        ("others-kept", "web-a and web-c are the original instances",
         "Quote the address for the shell: -replace='aws_instance.web[\"b\"]'. An unquoted or too-broad address hits more than one instance.", pred(_rep_t2)),
        ("converged", "Three running instances and a clean plan",
         "Finish with terraform plan; the refreshed state should show no drift and no changes.", pred(_rep_t3)),
    ],
    limitations=LIMITATIONS,
)


# ── 9. replace a security group that is still in use ───────────────────────────────

SGR_BEFORE = head() + f'''
resource "aws_vpc" "main" {{
  cidr_block = "10.20.0.0/16"
}}

resource "aws_subnet" "app" {{
  vpc_id     = aws_vpc.main.id
  cidr_block = "10.20.1.0/24"
}}

resource "aws_security_group" "app" {{
  name        = "orders-app-sg"
  description = "orders app tier"
  vpc_id      = aws_vpc.main.id
}}

resource "aws_instance" "app" {{
  ami                    = "{IMG}"
  instance_type          = "t3.small"
  subnet_id              = aws_subnet.app.id
  vpc_security_group_ids = [aws_security_group.app.id]
}}
'''
SGR_AFTER = SGR_BEFORE.replace('description = "orders app tier"', 'description = "orders app tier (HTTPS and 8443)"')


def _sgr_setup(state: dict) -> None:
    bootstrap(state, SGR_BEFORE, steps=INIT_APPLY, after=SGR_AFTER,
              mutate=lambda st: record_ids(st, "aws_security_group.app", "aws_instance.app"),
              runbook=("Ticket TF-2556. The security group description was reworded. In AWS a security group's description cannot be edited, so Terraform must replace the group, "
                       "but the production instance is attached to it. The first apply fails; the obvious second try fails differently.\n"
                       "Get the description changed with NO downtime for the instance: the instance must keep running (same id) and move to the new group."))


def _sgr_t1(p: Probe):
    r = p.res("aws_security_group.app")
    if not r or tl.same_object(p.state, "aws_security_group.app"):
        return False, "the security group has not been replaced yet"
    live = p.cloud("aws_security_group", r["id"]) or {}
    if live.get("description") != "orders app tier (HTTPS and 8443)":
        return False, "the real security group does not have the new description"
    if p.cloud("aws_security_group", _ids(p).get("aws_security_group.app", "")):
        return False, "the old security group still exists next to the new one"
    return True, ""


def _sgr_t2(p: Probe):
    i, sg = p.res("aws_instance.app"), p.res("aws_security_group.app")
    if not i or not tl.same_object(p.state, "aws_instance.app"):
        return False, "the instance was replaced: it must keep running with the same id"
    live = p.cloud("aws_instance", i["id"]) or {}
    if not sg or live.get("vpc_security_group_ids") != [sg["id"]]:
        return False, "the instance is not attached to the new security group yet"
    return True, ""


def _sgr_t3(p: Probe):
    rb = _cfg(p).root.resources.get("aws_security_group.app")
    a = rb.lifecycle.get("create_before_destroy") if rb else None
    if a is None or a.expr != ("lit", True):
        return False, "the security group needs lifecycle { create_before_destroy = true } so the new group exists before the old one is deleted"
    pl = p.plan()
    return pl.clean, pl.why()


LABS.register(
    "tf-sg-replace-cbd", title="Replace a security group that the production instance uses",
    ticket="A description change forces the group to be replaced, but the instance is attached to it. Make the replacement work without touching the instance.",
    setup=_sgr_setup,
    tasks=[
        ("sg-replaced", "The security group has its new description and the old group is gone",
         "Default order is destroy-then-create, and AWS refuses to delete a group that is in use (DependencyViolation). create_before_destroy flips the order.", pred(_sgr_t1)),
        ("instance-moved", "The same instance is attached to the new group",
         "Creating the new group alongside the old one needs a different name: two groups cannot share one in a VPC. name_prefix gives each generation its own.", pred(_sgr_t2)),
        ("converged", "create_before_destroy is set and plan is clean",
         "Read each apply error before the next attempt: the first is about deleting in use, the second about a duplicate name.", pred(_sgr_t3)),
    ],
    limitations=LIMITATIONS,
)
