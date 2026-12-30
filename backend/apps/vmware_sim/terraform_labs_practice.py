"""Graded Terraform labs composed from `terraform_practice_faults`; each lab's faults are recorded in `terraform_practice_map`."""

from __future__ import annotations

from . import terraform_labs as tl
from .practice_kit import register_all
from .terraform_practice_faults import BY_KEY
from .terraform_practice_map import MAP

LIMITS = ["A training model of Terraform 1.7 and the AWS provider, not the real binaries: only a subset of the language, resource types "
          "and CLI flags exists, and nothing is created in a real cloud."]

MAIN = '''terraform {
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


def reset(state: dict) -> None:
    state["_tf"] = {"files": {"main.tf": MAIN}, "cloud": [], "world": []}


def build(state: dict) -> None:
    """Apply the workspace for real, then add the objects that live only in the account."""
    parts = state.pop("_tf")

    def mutate(st: dict) -> None:
        cloud = tl.cloud_of(st)
        for rtype, attrs in parts["cloud"]:
            cloud.create(rtype, dict(attrs), f"{rtype}.manual")
        from .terraform_graded import Probe
        tl.record_ids(st, *Probe(st).addrs())
        for change in parts["world"]:
            change(st)

    tl.bootstrap(state, parts["files"], steps=["terraform init", "terraform apply -auto-approve"], after=parts["files"], mutate=mutate)


register_all(tl.LABS, BY_KEY, MAP, reset, LIMITS, finish=build)


def run_step(sid: str, slug: str, step) -> dict:
    """The reference solution edits files and runs the CLI, as a learner would."""
    from . import terraform_engine
    if step[0] == "__cli__":
        res = terraform_engine.apply_action(sid, "terraform_cli", {"command": step[1]})
        return res if res.get("rc") == 0 else {"ok": False, "error": res.get("output") or res.get("error")}
    files = terraform_engine._load(sid)["state"]["files"]
    content = files.get(step[1], "")
    if step[0] == "__edit__":
        if step[2] not in content:
            return {"ok": False, "error": f"{step[1]}: text to replace not found"}
        content = content.replace(step[2], step[3], 1)
    else:
        content += step[2]
    return terraform_engine.apply_action(sid, "save_files", {"files": {step[1]: content}})
