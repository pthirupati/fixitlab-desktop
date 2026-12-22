"""Terraform labs, family 3: restructuring code without touching infrastructure.

count -> for_each with `moved` blocks / `terraform state mv`, and re-wiring a root module to a refactored child module.
"""

from __future__ import annotations

import copy

from . import terraform_cli as cli
from . import terraform_core as core
from . import terraform_labs as tl
from .terraform_graded import Probe, pred
from .terraform_labs import LABS, LIMITATIONS, bootstrap, record_ids
from .terraform_labs_ops import head

INIT_APPLY = ["terraform init", "terraform apply -auto-approve"]

# ── 1. count -> for_each ────────────────────────────────────────────────────────

CF_BEFORE = head() + '''
variable "web_names" {
  type    = list(string)
  default = ["alpha", "bravo", "charlie"]
}

resource "aws_instance" "web" {
  count         = length(var.web_names)
  ami           = "ami-0c55b159cbfafe1f0"
  instance_type = "t3.small"

  tags = {
    Name = "web-${var.web_names[count.index]}"
  }
}
'''
CF_AFTER = head() + '''
variable "web_names" {
  type    = set(string)
  default = ["alpha", "bravo", "charlie"]
}

resource "aws_instance" "web" {
  for_each      = var.web_names
  ami           = "ami-0c55b159cbfafe1f0"
  instance_type = "t3.small"

  tags = {
    Name = "web-${each.key}"
  }
}
'''
NAMES = ["alpha", "bravo", "charlie"]


def _cf_setup(state: dict) -> None:
    def mutate(st: dict) -> None:
        record_ids(st, "aws_instance.web[0]", "aws_instance.web[1]", "aws_instance.web[2]")
    bootstrap(state, CF_BEFORE, steps=INIT_APPLY, after=CF_AFTER, mutate=mutate,
              runbook=("Ticket TF-2350. The web tier was refactored from count to for_each so that removing one server no longer shifts the others' addresses. "
                       "The code is right, but terraform plan now destroys all three production web servers and creates three new ones.\n"
                       "Teach Terraform that aws_instance.web[0] is now aws_instance.web[\"alpha\"], [1] is \"bravo\" and [2] is \"charlie\": no server may be destroyed."))


def _cf_ids(p: Probe) -> dict:
    return (p.state["tfw"].get("lab") or {}).get("ids", {})


def _cf_t1(p: Probe):
    pl = p.plan()
    if not pl.ok:
        return False, pl.why()
    bad = [a for a in pl.actions("delete", "replace") if a.startswith("aws_instance.web")]
    return (not bad), f"terraform plan still destroys {', '.join(bad[:3])}"


def _cf_t2(p: Probe):
    for i, n in enumerate(NAMES):
        r = p.res(f'aws_instance.web["{n}"]')
        if not r:
            return False, f'aws_instance.web["{n}"] is not in the state: the old address has not been moved'
        if r["id"] != _cf_ids(p).get(f"aws_instance.web[{i}]"):
            return False, f'aws_instance.web["{n}"] is a different server from the old aws_instance.web[{i}]'
    return True, ""


def _cf_t3(p: Probe):
    for rid in _cf_ids(p).values():
        if not p.cloud("aws_instance", rid):
            return False, "one of the original web servers no longer exists"
    pl = p.plan()
    return pl.clean, pl.why()


def _cf_keep(p: Probe):
    cfg = core.load_config(p.files())
    rb = cfg.root.resources.get("aws_instance.web")
    if rb is None or rb.for_each is None or rb.count is not None:
        return False, "the web tier must keep using for_each: reverting the refactor is not the fix"
    return True, ""


LABS.register(
    "terraform-count-foreach-drift", title="count to for_each refactor wants to destroy all web servers",
    ticket="The count -> for_each refactor changed every resource address, so plan destroys and re-creates the web tier. Move the addresses instead.",
    setup=_cf_setup,
    tasks=[
        ("no-destroy", "terraform plan no longer destroys any aws_instance.web",
         "Terraform identifies resources by address. A moved block (from/to) or terraform state mv tells it an existing object has a new address.", pred(_cf_t1)),
        ("keyed-by-name", 'State is keyed by name: web["alpha"], web["bravo"], web["charlie"], each with its original server',
         "Map index to name in order: [0] alpha, [1] bravo, [2] charlie. moved blocks are recorded in state by an apply; state mv edits it directly.", pred(_cf_t2)),
        ("converged", "All three original servers still exist and plan is clean",
         "Finish with a plan; a clean plan proves no server was replaced.", pred(_cf_t3)),
    ],
    constraints=[pred(_cf_keep)],
    limitations=LIMITATIONS + ["`moved` blocks are honoured in the root module only; module-qualified moves are not simulated."],
)


# ── 2. module wiring ──────────────────────────────────────────────────────────────

MOD_ROOT = head() + '''
module "network" {
  source = "./modules/network"
  cidr   = "10.40.0.0/16"
  azs    = ["us-east-1a", "us-east-1b"]
}

module "app" {
  source    = "./modules/app"
  subnet_id = module.network.subnet_ids[0]
  name      = "orders"
}

output "app_instance_id" {
  value = module.app.instance_id
}
'''
MOD_FILES = {
    "main.tf": MOD_ROOT,
    "modules/network/variables.tf": '''variable "vpc_cidr" {
  type        = string
  description = "CIDR block of the VPC"
}

variable "azs" {
  type        = list(string)
  description = "Availability zones, one private subnet each"
}
''',
    "modules/network/main.tf": '''resource "aws_vpc" "this" {
  cidr_block = var.vpc_cidr

  tags = {
    Name = "orders"
  }
}

resource "aws_subnet" "private" {
  count             = length(var.azs)
  vpc_id            = aws_vpc.this.id
  cidr_block        = cidrsubnet(var.vpc_cidr, 8, count.index)
  availability_zone = var.azs[count.index]
}
''',
    "modules/network/outputs.tf": '''output "vpc_id" {
  value = aws_vpc.this.id
}

output "private_subnet_ids" {
  value = aws_subnet.private[*].id
}
''',
    "modules/app/variables.tf": '''variable "subnet_id" {
  type = string
}

variable "name" {
  type = string
}

variable "instance_type" {
  type    = string
  default = "t3.small"
}
''',
    "modules/app/main.tf": '''resource "aws_instance" "server" {
  ami           = "ami-0c55b159cbfafe1f0"
  instance_type = var.instance_type
  subnet_id     = var.subnet_id

  tags = {
    Name = var.name
  }
}
''',
    "modules/app/outputs.tf": '''output "instance_id" {
  value = aws_instance.server.id
}
''',
}


def _mod_setup(state: dict) -> None:
    bootstrap(state, MOD_FILES, steps=["terraform init"],
              runbook=("Ticket TF-2366. The shared network module was refactored by the networking team (its interface is final and used by other teams): "
                       "the input `cidr` is now `vpc_cidr`, and the output `subnet_ids` is now `private_subnet_ids`. This root module still calls the old interface and "
                       "nothing validates. Fix the root module's wiring and deploy the orders network and app (the app must run in the first private subnet)."))


def _mod_t1(p: Probe):
    scratch = copy.deepcopy(p.state)
    rc, out = cli.run(scratch, "terraform validate")
    if rc != 0:
        first = next((ln for ln in out.split("\n") if ln.startswith("Error")), "terraform validate fails")
        return False, f"terraform validate fails: {first}"
    return True, ""


def _mod_t2(p: Probe):
    inst = p.res("module.app.aws_instance.server")
    if not inst:
        return False, "the app instance is not deployed"
    subs = [p.res(f"module.network.aws_subnet.private[{i}]") for i in range(2)]
    if not all(subs):
        return False, "the two private subnets are not deployed"
    return inst["attrs"].get("subnet_id") == subs[0]["id"], "the app instance is not in the first private subnet of the network module"


def _mod_t3(p: Probe):
    out = (p.tf_state().get("outputs") or {}).get("app_instance_id")
    inst = p.res("module.app.aws_instance.server")
    if not out or not inst or out["value"] != inst["id"]:
        return False, "the root output app_instance_id is not recorded in state: apply after fixing the wiring"
    pl = p.plan()
    return pl.clean, pl.why()


def _mod_keep(p: Probe):
    cfg = core.load_config(p.files())
    net = cfg.modules.get("modules/network")
    if net is None or "vpc_cidr" not in net.variables or "cidr" in net.variables or "private_subnet_ids" not in net.outputs or "subnet_ids" in net.outputs:
        return False, "the network module's interface was changed back: other teams depend on vpc_cidr / private_subnet_ids"
    return True, ""


LABS.register(
    "terraform-module-unpinned-broke", title="Root module no longer matches the refactored network module",
    ticket="The network module's inputs/outputs were renamed. Re-wire the root module (not the shared module) and deploy.",
    setup=_mod_setup,
    tasks=[
        ("validates", "terraform validate passes: the root module uses the module's real inputs and outputs",
         "Each error names a module argument or attribute that does not exist; compare with the module's variables.tf and outputs.tf.", pred(_mod_t1)),
        ("deployed", "The network (VPC and 2 private subnets) and the app are deployed, the app in the first private subnet",
         "Apply once validate passes. Module resources appear as module.<name>.<type>.<name> in terraform state list.", pred(_mod_t2)),
        ("converged", "The root output app_instance_id is recorded and plan is clean",
         "Outputs are written by an apply; finish with a plan.", pred(_mod_t3)),
    ],
    constraints=[pred(_mod_keep)],
    limitations=LIMITATIONS + ["Only local module paths (./modules/x) are supported; registry and git sources fail at init like an offline environment."],
)
