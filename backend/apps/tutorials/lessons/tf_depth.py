"""Terraform lessons on the company platform team's workspaces, each built by running the modelled Terraform itself.

Tasks are judged on the files, the state, the modelled AWS account and a scratch plan."""
from __future__ import annotations

from apps.vmware_sim import terraform_cli as cli
from apps.vmware_sim import terraform_labs as tl
from apps.vmware_sim.terraform_graded import Probe

from ..lesson_consoles_depth import world
from ._kit import write
from .track_kit import engine_state, lesson, see, task

_W = "terraform-world"
_CWD = "/root/infra"
_INIT_APPLY = ["terraform init", "terraform apply -auto-approve"]

_HEAD = '''terraform {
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


def _workspace(key: str, before: str, **options):
    """Register a world: `before` is applied by the modelled CLI, then `options` change the files and the account."""
    def build(state: dict) -> None:
        tl.bootstrap(state, before, **{"steps": _INIT_APPLY, **options})
        state["graded"] = True
    world(key)(build)


def _probe(test, why: str):
    """`test(probe)` is true."""
    def check(env):
        try:
            done = bool(test(Probe(engine_state(env, _W))))
        except (KeyError, TypeError, AttributeError):
            done = False
        return done, "" if done else why
    return check


def _all(*checks):
    def check(env):
        for one in checks:
            done, why = one(env)
            if not done:
                return False, why
        return True, ""
    return check


def _clean(why: str = "terraform plan still proposes changes."):
    return _probe(lambda p: p.plan().clean, why)


def _initialised(env):
    return bool(engine_state(env, _W)["tfw"]["init"]["done"]), "The directory has not been initialised yet."


# =========================================================================== beginner 1: from code to resources
_FIRST = _HEAD + '''
resource "aws_cloudwatch_log_group" "web" {
  name           = "/shop/web"
  retention_days = 14
}

resource "aws_sqs_queue" "orders" {
  name = "shop-orders"
}
'''
_workspace("tf-first-apply", _FIRST, steps=[])

TF_FIRST = lesson(
    "terraform-first-apply", "Terraform", "beginner", "From a file to real resources",
    "Initialise a directory, fix a validation error, read the plan and create two resources.",
    "You describe what should exist in .tf files. Terraform compares that with what it built before and makes up the difference.",
    "An order form: you list what you want, and the supplier works out what still has to be delivered.",
    "init, validate, plan, apply is the loop behind every Terraform change you will ever make.",
    ["provider | the plugin that talks to a cloud", "resource | one object to manage", "init | download providers and set up the backend",
     "plan | the changes apply would make"],
    "flowchart LR\n  tf[\"main.tf\"] -->|init| prov[\"provider\"] -->|plan| diff[\"changes\"] -->|apply| aws[\"log group + queue\"]",
    ["init | fetches the provider | nothing else runs", "validate | checks the code alone | mistakes surface late",
     "plan | preview | surprises in the account"],
    ["Plan says run init | the provider is not installed | terraform init", "Unsupported argument | the name is wrong | check the provider documentation",
     "Apply asks for approval | the console is not interactive | review the plan, then -auto-approve"],
    "Teams run plan in a pull request so a colleague reads the changes before anyone applies them.",
    (see("read", "Read the code", "See what the file asks for.", ["cat main.tf"], how="Two resources: a log group and a queue."),
     task("init", "Initialise", "Install the provider this code needs.", _initialised, ["terraform init"], ["The first command in any new directory."]),
     see("validate", "Validate", "Check the code.", ["terraform validate"], ok_codes=(1,),
         how="An argument name is wrong. The message gives the file and line."),
     task("fix", "Fix the argument", "The log group's argument is called retention_in_days.",
          _probe(lambda p: "retention_in_days = 14" in p.files()["main.tf"] and p.plan().ok, "The configuration still does not validate."),
          ["sed -i 's/retention_days/retention_in_days/' main.tf", "terraform validate"], ["sed -i 's/OLD/NEW/' main.tf"]),
     see("plan", "Preview", "Read what would be created.", ["terraform plan"], how="2 to add, 0 to change, 0 to destroy."),
     task("apply", "Create them", "Apply the configuration.",
          _all(_probe(lambda p: p.res("aws_sqs_queue.orders") and p.res("aws_cloudwatch_log_group.web"), "The resources do not exist yet."), _clean()),
          ["terraform apply -auto-approve", "terraform state list"], ["terraform apply -auto-approve"])),
    ("What does terraform plan change in the account?",
     ["Creates missing resources", "Nothing: it only previews", "Deletes drift", "The provider version"], 1, "Only apply changes things."),
    consoles=((_W, "tf-first-apply"),), cwd=_CWD, minutes=15)


# =========================================================================== beginner 2: variables and outputs
_VARS = _HEAD + '''
variable "environment" {
  type = string
  validation {
    condition     = contains(["staging", "prod"], var.environment)
    error_message = "environment must be staging or prod."
  }
}

variable "retention" {
  type    = number
  default = 7
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/shop/${var.environment}/api"
  retention_in_days = var.retention
}

output "log_group_name" {
  value = aws_cloudwatch_log_group.api.name
}
'''


def _vars_world(state: dict) -> None:
    tl.bootstrap(state, _VARS, steps=["terraform init"])
    state["files"]["terraform.tfvars"] = 'environment = "production"\nretention   = 30\n'
    state["graded"] = True


world("tf-variables")(_vars_world)

TF_VARS = lesson(
    "terraform-variables-outputs", "Terraform", "beginner", "One configuration, different values",
    "Read a variable's validation, set a correct value in terraform.tfvars and publish an output.",
    "Variables are the blanks in the configuration. tfvars files fill them in, and outputs hand results to people and tools.",
    "A form letter: the text stays, the name and date change.",
    "Copying a whole configuration per environment is how environments drift apart.",
    ["variable | an input with a type", "tfvars | a file of values, loaded automatically if named terraform.tfvars",
     "validation | a rule a value must pass", "output | a value shown after apply"],
    "flowchart LR\n  tfvars[\"terraform.tfvars\"] --> vars[\"var.environment\"] --> res[\"log group\"] --> out[\"output log_group_name\"]",
    ["type | rejects the wrong kind of value | a late API error", "validation | rejects a wrong value | a badly named environment",
     "output | exposes a result | people dig through state"],
    ["Invalid value for variable | read the error_message | correct the tfvars file", "Asked for a value | no default and no tfvars | set it",
     "Value ignored | the file name | only terraform.tfvars and *.auto.tfvars load by themselves"],
    "Never keep secrets in tfvars files that are committed; inject them from the pipeline's secret store.",
    (see("read", "Read the inputs", "Look at the variables and the values file.", ["cat main.tf", "cat terraform.tfvars"],
         how="The validation allows staging or prod. The file says production."),
     see("plan", "See the rejection", "Plan and read the error.", ["terraform plan"], ok_codes=(1,), how="The message is the one the author wrote."),
     task("value", "Set a valid value", "This is the production environment: set environment to prod.",
          _probe(lambda p: p.plan().ok, "terraform plan still fails."),
          ["sed -i 's/\"production\"/\"prod\"/' terraform.tfvars", "terraform plan"], ["The allowed values are in the validation block."]),
     task("apply", "Apply and read the output", "Create the log group, then print the output.",
          _all(_probe(lambda p: p.res("aws_cloudwatch_log_group.api")["attrs"]["retention_in_days"] == 30, "The log group with 30 day retention does not exist yet."), _clean()),
          ["terraform apply -auto-approve", "terraform output log_group_name"], ["apply, then terraform output NAME."])),
    ("Which value wins: a variable's default or terraform.tfvars?",
     ["The default", "terraform.tfvars", "Neither", "Whichever is shorter"], 1, "A supplied value overrides the default."),
    consoles=((_W, "tf-variables"),), cwd=_CWD, minutes=15)


# =========================================================================== intermediate 1: drift, both ways
_DRIFT = _HEAD + '''
resource "aws_cloudwatch_log_group" "payments" {
  name              = "/shop/payments"
  retention_in_days = 90
}

resource "aws_sqs_queue" "invoices" {
  name                       = "shop-invoices"
  visibility_timeout_seconds = 30
}
'''


def _drift_mutate(state: dict) -> None:
    cloud = tl.cloud_of(state)
    cloud.mutate("aws_cloudwatch_log_group", "/shop/payments", retention_in_days=1)
    cloud.mutate("aws_sqs_queue", "shop-invoices", visibility_timeout_seconds=120)


_workspace("tf-console-drift", _DRIFT, mutate=_drift_mutate,
           runbook="Ticket PLAT-311. Retention must stay 90 days (audit). The on-call raised the queue timeout to 120s on purpose during an incident.")


def _queue_timeout(p):
    return p.cloud("aws_sqs_queue", "shop-invoices")["visibility_timeout_seconds"]


TF_DRIFT = lesson(
    "terraform-review-drift", "Terraform", "intermediate", "Someone changed it by hand: keep one change, undo the other",
    "Detect drift, record the emergency change in code and revert the unsafe one.",
    "Drift is when the real object no longer matches the code. apply puts the code's version back, so wanted changes must be written into the code first.",
    "A shared recipe: if a change in the kitchen was good, write it down before someone follows the old card.",
    "Applying blindly can undo an incident fix; ignoring drift lets an audit control stay broken.",
    ["drift | reality differs from code", "refresh | read the real objects again", "-refresh-only | record reality in state without changing it",
     "in-place update | a change without replacing"],
    "flowchart LR\n  console[\"hand edit\"] --> real[\"real objects\"]\n  code --> plan{plan}\n  real --> plan",
    ["plan | shows every difference | drift goes unnoticed", "code | the intended state | the next apply surprises",
     "ticket | says which change was wanted | guessing"],
    ["Plan wants to undo a fix | the code is behind | change the code first", "Plan keeps showing the same diff | two tools manage it | pick one owner",
     "Unsure who changed it | audit logs | ask before applying"],
    "Schedule a plan that only reports, so drift is found in days, not at the next release.",
    (see("plan", "What differs?", "Plan and read both differences.", ["terraform plan"],
         how="Terraform would set retention back to 90 and the queue timeout back to 30."),
     task("keep", "Keep the wanted change", "Write the 120 second timeout into main.tf so that Terraform no longer wants to undo it.",
          _probe(lambda p: "aws_sqs_queue.invoices" not in p.plan().actions() and _queue_timeout(p) == 120, "The plan still changes the queue."),
          ["sed -i 's/visibility_timeout_seconds = 30/visibility_timeout_seconds = 120/' main.tf", "terraform plan"],
          ["Edit the code, not the queue."]),
     task("revert", "Revert the unsafe change", "Apply so that retention returns to 90 days.",
          _all(_probe(lambda p: p.cloud("aws_cloudwatch_log_group", "/shop/payments")["retention_in_days"] == 90 and _queue_timeout(p) == 120,
                      "The real objects are not yet as the ticket requires."), _clean()),
          ["terraform apply -auto-approve", "terraform plan"], ["Read the plan: only the log group should change."])),
    ("A wanted console change shows up in plan. What first?",
     ["Apply immediately", "Put it in the code", "Delete the state", "Remove the resource from state"], 1, "Code is what apply enforces."),
    consoles=((_W, "tf-console-drift"),), cwd=_CWD)


# =========================================================================== intermediate 2: count to for_each
_COUNT = _HEAD + '''
variable "queues" {
  type    = list(string)
  default = ["email", "billing", "audit"]
}

resource "aws_sqs_queue" "worker" {
  count = length(var.queues)
  name  = "shop-${var.queues[count.index]}"
}
'''
_EACH = _COUNT.replace("count = length(var.queues)\n  name  = \"shop-${var.queues[count.index]}\"",
                       "for_each = toset(var.queues)\n  name     = \"shop-${each.key}\"")


def _each_world(state: dict) -> None:
    def remember(st: dict) -> None:
        tl.record_ids(st, "aws_sqs_queue.worker[0]", "aws_sqs_queue.worker[1]", "aws_sqs_queue.worker[2]")

    tl.bootstrap(state, _COUNT, steps=_INIT_APPLY, after=_EACH, mutate=remember)
    state["graded"] = True


world("tf-count-to-each")(_each_world)
_NAMES = ("email", "billing", "audit")


def _same_queues(p):
    return all(tl.same_object(p.state, f'aws_sqs_queue.worker["{name}"]', f"aws_sqs_queue.worker[{i}]") for i, name in enumerate(_NAMES))


TF_EACH = lesson(
    "terraform-count-to-for-each", "Terraform", "intermediate", "Refactor count to for_each without recreating anything",
    "Read a plan that would destroy three queues and tell Terraform that they only moved.",
    "With count, resources are numbered; with for_each, they are named. Changing over changes every address unless you say where each one went.",
    "Renumbering the flats in a building: without a note the post thinks the old ones were demolished.",
    "A refactor that looks harmless can delete live queues and the messages in them.",
    ["address | how state names a resource", "count | instances by position", "for_each | instances by key", "moved block | old address to new"],
    "flowchart LR\n  a[\"worker[0]\"] -->|moved| b[\"worker[email]\"]\n  c[\"worker[1]\"] -->|moved| d[\"worker[billing]\"]",
    ["moved block | keeps the real object | destroy and create", "plan review | catches it | data loss", "keys | stable names | removing one item shifts the rest"],
    ["Plan destroys and creates the same names | addresses changed | add moved blocks", "moved has no effect | the from address is wrong | terraform state list",
     "Wrong queue mapped | index order | check state show before writing"],
    "moved blocks are committed with the refactor, so every environment that applies it moves the same way. `terraform state mv` does it by hand for one state.",
    (see("list", "What is in state now?", "List the addresses and read the new code.", ["terraform state list", "cat main.tf"],
         how="State has [0], [1], [2]; the code now uses names."),
     see("plan", "Read the dangerous plan", "Plan before doing anything.", ["terraform plan"], how="3 to add and 3 to destroy. Do not apply this."),
     task("moved", "Describe the moves", "Write moved.tf with one moved block per queue: index 0 is email, 1 billing, 2 audit.",
          _probe(lambda p: p.plan().ok and not p.plan().actions("delete", "create", "replace"), "The plan would still destroy or create queues."),
          write("moved.tf", *[line for i, name in enumerate(_NAMES) for line in (
              "moved {", f"  from = aws_sqs_queue.worker[{i}]", f'  to   = aws_sqs_queue.worker["{name}"]', "}")])
          + ["terraform plan"], ["moved { from = ... to = ... }", "String keys are quoted: worker[\"email\"]."]),
     task("apply", "Record the move", "Apply: only the state should change.",
          _all(_probe(_same_queues, "The queues are not yet recorded under their new addresses."), _clean()),
          ["terraform apply -auto-approve", "terraform state list"], ["terraform apply -auto-approve"])),
    ("What does a moved block do to the real object?",
     ["Recreates it", "Nothing: it changes the address in state", "Copies it", "Tags it"], 1, "Only Terraform's record moves."),
    consoles=((_W, "tf-count-to-each"),), cwd=_CWD, minutes=25)


# =========================================================================== advanced 1: replace one broken instance
_APP = _HEAD + '''
resource "aws_instance" "worker" {
  ami           = "ami-0a1b2c3d4e5f60010"
  instance_type = "t3.medium"
  subnet_id     = "subnet-0a1b2c3d4e5f6a7b8"

  tags = {
    Name = "report-worker"
  }
}

resource "aws_cloudwatch_log_group" "worker" {
  name              = "/shop/report-worker"
  retention_in_days = 30
}
'''


def _replace_world(state: dict) -> None:
    tl.bootstrap(state, _APP, steps=_INIT_APPLY, registry=tl.ami_registry(False),
                 mutate=lambda st: tl.record_ids(st, "aws_instance.worker", "aws_cloudwatch_log_group.worker"))
    state["graded"] = True


world("tf-replace-instance")(_replace_world)


def _replaced(p):
    now = p.res("aws_instance.worker")
    return bool(now) and now["id"] != tl.baseline_id(p.state, "aws_instance.worker") and tl.same_object(p.state, "aws_cloudwatch_log_group.worker")


def _saved_plan(env):
    plans = engine_state(env, _W)["tfw"].get("plans") or {}
    return "tfplan" in plans, "There is no saved plan called tfplan yet."


TF_REPLACE = lesson(
    "terraform-replace-one-instance", "Terraform", "advanced", "Rebuild one broken server, and nothing else",
    "Force a replacement with -replace, review it in a saved plan and apply exactly that plan.",
    "Sometimes the code is right and the object is broken. -replace tells Terraform to build that one object again.",
    "Changing one flat tyre, not the car.",
    "Editing code to force a rebuild, or destroying by hand, leaves surprises; a reviewed saved plan does not.",
    ["-replace | rebuild one address", "saved plan | a plan written to a file", "create_before_destroy | build the new one first",
     "blast radius | everything a change can touch"],
    "flowchart LR\n  plan[\"plan -replace -out=tfplan\"] --> review[\"review\"] --> apply[\"apply tfplan\"]",
    ["address | chooses the victim | the wrong server is rebuilt", "saved plan | apply does what was reviewed | the world changed in between",
     "lifecycle | avoids a gap | downtime during replacement"],
    ["Plan is empty | the code matches | use -replace", "Saved plan is stale | state changed after planning | plan again",
     "More than one resource replaced | a dependency | read why before applying"],
    "On current Terraform, -replace supersedes `terraform taint`: it shows the effect in the plan before anything is marked.",
    (see("state", "Find the address", "List what is managed and plan.", ["terraform state list", "terraform plan"],
         how="No changes: the configuration matches, yet the server is broken inside."),
     task("plan", "Save a replacement plan", "Plan the replacement of aws_instance.worker only and save it as tfplan.", _saved_plan,
          ["terraform plan -replace=aws_instance.worker -out=tfplan"], ["plan takes both -replace=ADDRESS and -out=FILE."]),
     task("apply", "Apply what you reviewed", "Apply the saved plan.",
          _all(_probe(_replaced, "The worker has not been replaced, or something else was."), _clean()),
          ["terraform apply tfplan", "terraform plan"], ["terraform apply FILE"])),
    ("Why apply a saved plan file?",
     ["It is faster", "Apply does exactly what was reviewed", "It skips the lock", "It needs no state"], 1,
     "A fresh plan could differ from the one you read."),
    consoles=((_W, "tf-replace-instance"),), cwd=_CWD)


# =========================================================================== advanced 2: local state to a shared backend
_BUCKET, _TABLE, _KEY = "shop-tfstate", "tf-locks", "web/terraform.tfstate"
_WEB = _HEAD + '''
resource "aws_cloudwatch_log_group" "web" {
  name              = "/shop/web"
  retention_in_days = 30
}

resource "aws_sqs_queue" "web" {
  name = "shop-web-jobs"
}
'''


def _migrate_world(state: dict) -> None:
    tl.bootstrap(state, _WEB, steps=_INIT_APPLY, remote_bucket=_BUCKET, lock_table=_TABLE,
                 mutate=lambda st: tl.record_ids(st, "aws_cloudwatch_log_group.web", "aws_sqs_queue.web"))
    state["graded"] = True


world("tf-state-migration")(_migrate_world)


def _remote(p):
    objects = p.state["tfw"]["remote"]["buckets"].get(_BUCKET, {}).get("objects", {})
    return set((objects.get(_KEY) or {}).get("resources") or {}) == {"aws_cloudwatch_log_group.web", "aws_sqs_queue.web"}


_BACKEND = ["terraform {", '  backend "s3" {', f'    bucket         = "{_BUCKET}"', f'    key            = "{_KEY}"',
            '    region         = "us-east-1"', f'    dynamodb_table = "{_TABLE}"', "    encrypt        = true", "  }", "}"]

TF_MIGRATE = lesson(
    "terraform-migrate-to-remote-state", "Terraform", "advanced", "Move state off a laptop without losing it",
    "Add an S3 backend with locking, migrate the existing state and prove nothing changed.",
    "State on one laptop means one person can safely run Terraform. A shared backend keeps it in one place and locks it.",
    "Moving the only copy of the accounts book from a desk drawer into the office safe.",
    "A lost laptop with the only state file means importing every resource by hand.",
    ["backend | where state is stored", "locking | one writer at a time", "migrate-state | copy the existing state to the new backend",
     "key | the state's path inside the bucket"],
    "flowchart LR\n  local[\"local state\"] -->|init -migrate-state| s3[\"s3://shop-tfstate\"]\n  s3 --- lock[\"lock table\"]",
    ["backend block | points at shared storage | state stays local", "migration flag | carries resources over | an empty state plans to create everything",
     "encryption and access control | protect secrets in state | leaked passwords"],
    ["Backend configuration changed | init must be told what to do | -migrate-state or -reconfigure",
     "Plan wants to create everything | the new state is empty | you used -reconfigure by mistake", "Lock errors | another run | wait for it"],
    "State holds secrets in plain text: restrict the bucket, encrypt it and turn on versioning so an earlier state can be recovered. "
    "Newer Terraform versions can also lock with a file in the bucket (use_lockfile) instead of a DynamoDB table.",
    (see("local", "Where is state now?", "List what is managed.", ["terraform state list"], how="Two resources, in a local state file."),
     task("backend", "Describe the backend", f"Write backend.tf with an s3 backend: bucket {_BUCKET}, key {_KEY}, table {_TABLE}, encrypted.",
          _probe(lambda p: all(x in p.files().get("backend.tf", "") for x in (_BUCKET, _KEY, _TABLE)), "backend.tf does not describe the backend yet."),
          write("backend.tf", *_BACKEND), ["A backend block sits inside a terraform block."]),
     see("refused", "Terraform notices", "Plan now and read the message.", ["terraform plan"], ok_codes=(1,),
         how="Terraform will not guess what to do with the existing state."),
     task("migrate", "Migrate", "Initialise again, copying the state, and confirm the plan is empty.",
          _all(_probe(lambda p: _remote(p) and p.backend().get("type") == "s3", "The state is not in the bucket yet."), _clean()),
          ["terraform init -migrate-state -force-copy", "terraform plan"], ["init -migrate-state; -force-copy answers the prompt."])),
    ("What proves a state migration worked?",
     ["init printed no error", "A plan with no changes", "The bucket exists", "The local file is gone"], 1,
     "No changes means every resource is still tracked."),
    consoles=((_W, "tf-state-migration"),), cwd=_CWD, minutes=25)


# =========================================================================== production 1: the state is gone
_LEDGER = _HEAD + '''
resource "aws_s3_bucket" "ledger" {
  bucket = "shop-ledger-archive"
}

resource "aws_cloudwatch_log_group" "ledger" {
  name              = "/shop/ledger"
  retention_in_days = 365
}

resource "aws_sqs_queue" "ledger" {
  name = "shop-ledger-events"
}
'''
_LOST = (("aws_s3_bucket.ledger", "shop-ledger-archive"), ("aws_cloudwatch_log_group.ledger", "/shop/ledger"),
         ("aws_sqs_queue.ledger", "shop-ledger-events"))


def _lost_world(state: dict) -> None:
    def lose(st: dict) -> None:
        tl.record_ids(st, *[address for address, _ in _LOST])
        st["tfw"]["workspaces"]["default"] = cli.empty_state()

    tl.bootstrap(state, _LEDGER, steps=_INIT_APPLY, mutate=lose)
    state["graded"] = True


world("tf-lost-state")(_lost_world)


def _adopted(p):
    return all(tl.same_object(p.state, address) for address, _ in _LOST)


TF_LOST = lesson(
    "terraform-rebuild-lost-state", "Terraform", "production", "The state file is gone: recover without recreating",
    "Recognise an empty state, adopt every live resource with import blocks and finish with a clean plan.",
    "Without state Terraform believes nothing exists and wants to create it all again. Importing tells it what is already there.",
    "A lost inventory book: you walk the shelves and write each item down again, you do not order new stock.",
    "Applying against an empty state either fails on duplicate names or creates a second copy of production.",
    ["state | the map from code to real objects", "import block | adopt an object during apply", "ID | the provider's name for an object",
     "recovery | restoring the map, not the objects"],
    "flowchart LR\n  aws[\"live resources\"] -->|import blocks| state[\"new state\"]\n  code --> plan{\"0 to add\"}",
    ["inventory from the account | what really exists | missed resources", "import blocks | reviewable adoption | one typo at a time by hand",
     "clean plan | proof | hidden replacements"],
    ["Plan says it will create existing things | state is empty | import first", "Cannot import non-existent remote object | wrong ID | list the account again",
     "Plan shows changes after import | code and reality differ | fix the code before applying"],
    "First look for an earlier version of the state (a versioned bucket or a backup file): restoring it beats importing.",
    (see("alarm", "Read the alarming plan", "List state and plan.", ["terraform state list", "terraform plan"],
         how="There is no state at all, and Terraform wants to add three resources that are already in use.", ok_codes=(0, 1)),
     see("account", "List what really exists", "Read the account.",
         ["aws s3api list-buckets", "aws logs describe-log-groups", "aws sqs list-queues"], how="These names are the import IDs."),
     task("blocks", "Write import blocks", "Write imports.tf adopting the bucket, the log group and the queue.",
          _probe(lambda p: (lambda plan: plan.ok and not plan.actions("create", "delete", "replace") and sum(bool(c.get("importing")) for c in plan.changes) == 3)(p.plan()),
                 "The plan does not import all three yet."),
          write("imports.tf", *[line for address, rid in _LOST for line in ("import {", f"  to = {address}", f'  id = "{rid}"', "}")])
          + ["terraform plan"], ["import { to = ADDRESS  id = \"ID\" }", "The queue may be imported by name here; on AWS its ID is the queue URL."]),
     task("adopt", "Apply the imports", "Apply, then prove the plan is clean.",
          _all(_probe(_adopted, "Not every original resource is back in state."), _clean()),
          ["terraform apply -auto-approve", "terraform plan"], ["terraform apply -auto-approve"])),
    ("Why not simply apply against the empty state?",
     ["It is slow", "It would try to create duplicates of live resources", "It needs root", "It deletes the account"], 1,
     "Terraform creates whatever state does not list."),
    consoles=((_W, "tf-lost-state"),), cwd=_CWD, minutes=25)


# =========================================================================== production 2: an apply that stopped half way
_REL = _HEAD + '''
resource "aws_cloudwatch_log_group" "refunds" {
  name              = "/shop/refunds"
  retention_in_days = 30
}

resource "aws_sqs_queue" "refunds" {
  name                       = "shop-refunds"
  visibility_timeout_seconds = 60
}
'''


def _partial_world(state: dict) -> None:
    tl.bootstrap(state, _REL, steps=["terraform init"],
                 mutate=lambda st: tl.cloud_of(st).create("aws_sqs_queue", {"name": "shop-refunds", "visibility_timeout_seconds": 30}, "console"))
    state["graded"] = True


world("tf-partial-apply")(_partial_world)

TF_PARTIAL = lesson(
    "terraform-recover-partial-apply", "Terraform", "production", "The release stopped half way",
    "Work out what an interrupted apply created, adopt the object that was in the way and finish the release.",
    "Apply is not all or nothing: resources made before a failure stay, and are recorded in state.",
    "A removal van that breaks down: some furniture is already in the new house.",
    "Rolling back by destroying what was created can delete something that is already serving traffic.",
    ["partial apply | some changes done, some not", "state list | what Terraform now owns", "already exists | the name is taken outside this state",
     "roll forward | finish the change instead of undoing it"],
    "flowchart LR\n  apply --> ok[\"log group: created\"]\n  apply --> fail[\"queue: already exists\"] -->|import| state",
    ["error text | names the failing resource | guessing", "state list | shows what succeeded | duplicates on retry", "import | adopts the blocker | the release cannot finish"],
    ["Apply failed | read the first error | fix that cause, then plan again", "QueueAlreadyExists | someone made it by hand | confirm the owner, then import",
     "Retry fails the same way | nothing changed | do not loop"],
    "Confirm that the existing object really belongs to this service before importing it; adopting another team's queue lets your destroy delete it.",
    (see("apply", "Run the release", "Apply and read the result.", ["terraform apply -auto-approve"], ok_codes=(1,),
         how="One resource was created and one failed."),
     see("what", "What was done?", "List state and compare with the account.", ["terraform state list", "aws sqs list-queues"],
         how="The log group is in state. The queue exists in AWS but not in state."),
     task("adopt", "Adopt the queue", "Import the existing queue shop-refunds as aws_sqs_queue.refunds.",
          _probe(lambda p: p.res("aws_sqs_queue.refunds")["id"] == "shop-refunds", "The queue is not in state yet."),
          ["terraform import aws_sqs_queue.refunds shop-refunds"], ["terraform import ADDRESS ID"]),
     task("finish", "Finish the release", "Plan, check that the change is in place (not a replacement), and apply.",
          _all(_probe(lambda p: p.cloud("aws_sqs_queue", "shop-refunds")["visibility_timeout_seconds"] == 60, "The queue's timeout is not 60 yet."), _clean()),
          ["terraform plan", "terraform apply -auto-approve"], ["Read the plan before applying."])),
    ("After a partial apply, where are the successful resources?",
     ["Rolled back", "Created and recorded in state", "Created but forgotten", "Pending"], 1, "Terraform records each success as it goes."),
    consoles=((_W, "tf-partial-apply"),), cwd=_CWD, minutes=25)


LESSONS = (TF_FIRST, TF_VARS, TF_DRIFT, TF_EACH, TF_REPLACE, TF_MIGRATE, TF_LOST, TF_PARTIAL)
