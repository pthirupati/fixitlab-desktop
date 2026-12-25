"""Registry and bootstrap helpers for graded Terraform labs.

A lab is a real workspace: HCL files, a state file, a backend, a lock table and a modelled AWS account. `bootstrap` builds
the starting world by running the real CLI (`terraform init`, `terraform apply`) on the lab's *previous* configuration, then
swaps in the lab's current (faulty) files and applies any out-of-band changes. Nothing is a flag the learner can clear: tasks
are predicates over files, state, backend, locks and cloud (see `terraform_graded.Probe`).
"""

from __future__ import annotations

import copy
from typing import Callable

from . import graded_labs
from . import terraform_cli as cli
from . import terraform_provider as prov

LABS = graded_labs.LabSet("terraform", families=("terraform_labs_core", "terraform_labs_ops", "terraform_labs_struct", "terraform_labs_refactor", "terraform_labs_lang", "terraform_labs_practice"))

LIMITATIONS = [
    "A training model of Terraform 1.7 and the AWS provider, not the real binaries: only a subset of the language, resource types and CLI flags exists, and anything else fails with an explicit error.",
    "The AWS account is an in-session model; IDs, ARNs and timings are generated, and nothing is created in a real cloud.",
    "The console is non-interactive: `terraform apply` needs -auto-approve or a saved plan, and prompts such as force-unlock confirmation need -force.",
]

OLD_AMI = "ami-0a1b2c3d4e5f60010"
NEW_AMI = "ami-0a1b2c3d4e5f60011"


def ami_registry(extra_new: bool = False) -> list[dict]:
    reg = [{"id": OLD_AMI, "name": "app-golden-2026-07-15", "owner": "self", "creation_date": "2026-07-15T00:00:00Z", "state": "available", "architecture": "x86_64"},
           {"id": "ami-0c55b159cbfafe1f0", "name": "amzn2-ami-hvm-2026", "owner": "amazon", "creation_date": "2026-06-01T00:00:00Z", "state": "available", "architecture": "x86_64"}]
    if extra_new:
        reg.insert(0, {"id": NEW_AMI, "name": "app-golden-2026-08-01", "owner": "self", "creation_date": "2026-08-01T00:00:00Z", "state": "available", "architecture": "x86_64"})
    return reg


def bootstrap(state: dict, before: dict, *, steps: list[str], after: dict | None = None, runbook: str = "", remote_bucket: str = "",
              lock_table: str = "", mutate: Callable[[dict], None] | None = None, drop_lock: bool = False, registry: list | None = None,
              workspace: str = "default", active: str = "main.tf") -> None:
    """Build the starting world. `steps` run against `before`; then `after` becomes the workspace and `mutate` edits the world."""
    tfw = cli.fresh_world()
    state["tfw"] = tfw
    before = {"main.tf": before} if isinstance(before, str) else before
    after = {"main.tf": after} if isinstance(after, str) else after
    state["files"] = dict(before)
    state["active_file"] = active
    if remote_bucket:
        tfw["remote"]["buckets"][remote_bucket] = {"objects": {}}
    if lock_table:
        tfw["remote"]["tables"][lock_table] = {"for": remote_bucket}
    if registry is not None:
        tfw["ami_registry"] = registry
    for cmd in steps:
        rc, out = cli.run(state, cmd)
        if rc != 0:
            raise RuntimeError(f"terraform lab bootstrap failed on `{cmd}` (exit {rc}):\n{out}")
    if after is not None:
        lock = state["files"].get(cli.LOCK_FILE)
        state["files"] = dict(after)
        if lock and not drop_lock and cli.LOCK_FILE not in after:
            state["files"][cli.LOCK_FILE] = lock
    tfw["audit"] = cli.fresh_world()["audit"]
    tfw["clock"] = 0
    tfw["history"] = []
    tfw["last_changes"] = []
    tfw["runbook"] = runbook
    tfw["workspace"] = workspace
    state["lab_files_initial"] = sorted(state["files"])
    if mutate:
        mutate(state)


def tfw_of(state: dict) -> dict:
    return state["tfw"]


def cloud_of(state: dict) -> prov.Cloud:
    return prov.Cloud(state["tfw"])


def record_ids(state: dict, *addrs: str, ws: str | None = None) -> dict:
    """Remember resource ids (and the creation generation of the real object) at the start of the lab so predicates can prove a
    resource was never replaced, even when its id is a natural key such as a bucket or queue name."""
    from .terraform_graded import Probe
    p = Probe(state)
    ids, gens = {}, {}
    for a in addrs:
        key = f"{ws}:{a}" if ws else a
        r = p.res(a, ws)
        ids[key] = (r or {}).get("id")
        if r:
            gens[key] = (state["tfw"].get("cloud", {}).get(f"{r['type']}/{r['id']}") or {}).get("gen")
    lab = state["tfw"].setdefault("lab", {})
    lab.setdefault("ids", {}).update(ids)
    lab.setdefault("gens", {}).update(gens)
    return ids


def baseline_id(state: dict, addr: str) -> str | None:
    return (state["tfw"].get("lab") or {}).get("ids", {}).get(addr)


def same_object(state: dict, addr: str, baseline_addr: str | None = None, ws: str | None = None) -> bool:
    """True when the object now at `addr` is the very object recorded at `baseline_addr` (default: the same address) at lab start."""
    from .terraform_graded import Probe
    lab = state["tfw"].get("lab") or {}
    key = baseline_addr or addr
    key = f"{ws}:{key}" if ws else key
    r = Probe(state).res(addr, ws)
    if not r or r["id"] != (lab.get("ids") or {}).get(key):
        return False
    row = state["tfw"].get("cloud", {}).get(f"{r['type']}/{r['id']}")
    return bool(row) and row.get("gen") == (lab.get("gens") or {}).get(key)
