"""Glue between the Terraform lab engine and graded labs: action routing, the learner-facing view, and probe helpers.

A graded lab never routes through the legacy one-click actions: `force_unlock` without a lock ID, a plan/apply that
passes on any config, flag clearing. Every action is either an edit to the workspace files or a Terraform CLI command
executed by `terraform_cli.run`, so the lab is graded on files + state + backend + lock table + the modelled cloud.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from . import graded_labs
from . import terraform_cli as cli
from . import terraform_core as core

EDITABLE_SUFFIXES = (".tf", ".tfvars", ".hcl")
BUTTON_COMMANDS = {
    "terraform_init": "terraform init",
    "terraform_validate": "terraform validate",
    "terraform_plan": "terraform plan",
    "terraform_apply": "terraform apply -auto-approve",
    "terraform_destroy": "terraform destroy -auto-approve",
}
COMMAND_ACTIONS = ("terraform_cli", "aws_cli", *BUTTON_COMMANDS)
MAX_FILES = 60
MAX_FILE_BYTES = 200_000


def _result(rc: int, out: str) -> dict:
    return {"ok": True, "rc": rc, "output": out, "message": "Command succeeded" if rc == 0 else f"Command failed (exit {rc})"}


def handle_action(state: dict, action: str, payload: dict) -> dict | None:
    files = state.setdefault("files", {})
    if action == "save_files":
        incoming = payload.get("files") or {}
        if not isinstance(incoming, dict):
            return {"ok": False, "error": "Invalid files payload"}
        for path, content in incoming.items():
            if not (isinstance(path, str) and path.endswith(EDITABLE_SUFFIXES) and isinstance(content, str)):
                continue
            if len(content) > MAX_FILE_BYTES or ".." in path.split("/") or path.startswith("/"):
                return {"ok": False, "error": f"{path}: file too large or path not allowed"}
            if path not in files and len(files) >= MAX_FILES:
                return {"ok": False, "error": "Too many files in the workspace"}
            files[path] = content
        if payload.get("active_file") in files:
            state["active_file"] = payload["active_file"]
        return {"ok": True, "message": "Files saved"}
    if action == "delete_file":
        path = payload.get("path") or ""
        if path not in files:
            return {"ok": False, "error": "File not found"}
        del files[path]
        if state.get("active_file") == path:
            state["active_file"] = next(iter(sorted(files)), "main.tf")
        return {"ok": True, "message": f"Deleted {path}"}
    if action == "set_active_file":
        path = payload.get("path") or ""
        if path in files:
            state["active_file"] = path
            return {"ok": True}
        return {"ok": False, "error": "File not found"}
    if action == "terraform_cli":
        line = str(payload.get("command") or "")[:2000]
        rc, out = cli.run(state, line)
        return _result(rc, out)
    if action in BUTTON_COMMANDS:
        rc, out = cli.run(state, BUTTON_COMMANDS[action])
        return _result(rc, out)
    if action == "force_unlock":
        return {"ok": False, "error": "This lab is graded on the real lock state. Read the lock ID from the failing plan and run: terraform force-unlock -force <LOCK_ID> (only once you have confirmed the lock is stale)."}
    if action == "aws_cli":
        rc, out = cli.run(state, str(payload.get("command") or "")[:1000])
        return _result(rc, out)
    return None


# ── learner-facing view ──────────────────────────────────────────────────────

def current_backend(state: dict) -> dict:
    tfw = state.get("tfw") or {}
    return (tfw.get("init") or {}).get("backend") or {"type": "local"}


def current_state_obj(state: dict) -> dict:
    """The state of the current workspace through the backend Terraform last initialised (never raises)."""
    tfw = state.get("tfw")
    if not tfw:
        return cli.empty_state()
    sess = cli.Session(state)
    try:
        return sess.read_state(current_backend(state), tfw["workspace"])
    except Exception:  # noqa: BLE001 - a missing bucket must not break the console
        return cli.empty_state()


def runbook_text(state: dict) -> str:
    tfw = state.get("tfw") or {}
    parts = [tfw.get("runbook") or ""]
    ops = tfw.get("ops") or []
    if ops:
        parts.append("\nCI pipeline (read-only)")
        for op in ops:
            if op["status"] == "running":
                left = max(0, int(op.get("ends", 0)) - int(tfw.get("clock", 0))) if op.get("ends") is not None else None
                tail = f"; expected to finish in about {left}s" if left is not None else "; no heartbeat for over 6 hours"
                if op.get("crashed"):
                    tail = "; runner heartbeat stopped, process no longer exists"
                parts.append(f"  {op['id']}  {op['kind']}  by {op['who']}  RUNNING since {cli.clock_str(op['started'])}{tail}")
            elif op["status"] == "crashed":
                parts.append(f"  {op['id']}  {op['kind']}  by {op['who']}  FAILED: runner was terminated (OOM-kill), the job process no longer exists")
            elif op["status"] == "done":
                parts.append(f"  {op['id']}  {op['kind']}  by {op['who']}  SUCCEEDED")
            else:
                parts.append(f"  {op['id']}  {op['kind']}  by {op['who']}  {op['status'].upper()}")
    return "\n".join(p for p in parts if p).strip()


def view(state: dict) -> dict:
    tfw = state.get("tfw")
    if not tfw:
        return {}
    from . import terraform_mirror
    st = current_state_obj(state)
    backend = current_backend(state)
    outs = {k: ({"sensitive": True, "value": None} if v.get("sensitive") else {"sensitive": False, "value": v.get("value")})
            for k, v in (st.get("outputs") or {}).items()}
    return {
        "workspace": tfw["workspace"], "backend": backend, "initialized": bool((tfw.get("init") or {}).get("done")),
        "providers": (tfw.get("init") or {}).get("providers") or {},
        "serial": st.get("serial", 0),
        "resources": [{"address": a, "type": e["type"], "id": e.get("id"), "tainted": bool(e.get("tainted"))} for a, e in sorted(st["resources"].items())],
        "outputs": outs,
        "console_links": terraform_mirror.console_links(state),
        "locks": [{"key": k, "id": v["ID"], "who": v["Who"], "operation": v["Operation"], "created": v["Created"]}
                  for k, v in (tfw.get("locks") or {}).items() if not v.get("mine")],
        "runbook": runbook_text(state),
        "history": (tfw.get("audit") or {}).get("commands", [])[-25:],
        "clock": cli.clock_str(tfw.get("clock", 0)),
    }


# ── probes for lab predicates (never mutate the live state) ───────────────────

class Probe:
    def __init__(self, state: dict):
        self.state = state
        self.tfw = state["tfw"]

    @property
    def audit(self) -> dict:
        return self.tfw["audit"]

    def backend(self) -> dict:
        return current_backend(self.state)

    def tf_state(self, ws: str | None = None) -> dict:
        sess = cli.Session(self.state)
        try:
            return sess.read_state(self.backend(), ws or self.tfw["workspace"])
        except Exception:  # noqa: BLE001
            return cli.empty_state()

    def ws_state(self, ws: str) -> dict:
        """State of workspace `ws` through the initialised backend, or the lab's configured one when never initialised."""
        return self.tf_state(ws)

    def res(self, addr: str, ws: str | None = None) -> dict | None:
        return self.tf_state(ws)["resources"].get(addr)

    def addrs(self, ws: str | None = None) -> list[str]:
        return sorted(self.tf_state(ws)["resources"])

    def cloud(self, rtype: str, rid: str) -> dict | None:
        row = (self.tfw.get("cloud") or {}).get(f"{rtype}/{rid}")
        return None if row is None else row["attrs"]

    def cloud_all(self, rtype: str) -> list[dict]:
        return [r["attrs"] for r in (self.tfw.get("cloud") or {}).values() if r["type"] == rtype]

    def files(self) -> dict:
        return self.state.get("files") or {}

    def plan(self, args: str = "", env: dict | None = None) -> "PlanProbe":
        """Run `terraform plan` on a scratch copy of the session and report what it would do."""
        scratch = copy.deepcopy(self.state)
        if env:
            scratch["tfw"]["env"].update(env)
        rc, out = cli.run(scratch, f"terraform plan {args}".strip())
        changes = scratch["tfw"].get("last_changes") or []
        return PlanProbe(rc, out, changes)

    def with_workspace(self, ws: str) -> "Probe":
        scratch = copy.deepcopy(self.state)
        scratch["tfw"]["workspace"] = ws
        return Probe(scratch)


class PlanProbe:
    def __init__(self, rc: int, out: str, changes: list[dict]):
        self.rc, self.out, self.changes = rc, out, changes

    @property
    def ok(self) -> bool:
        return self.rc == 0

    def actions(self, *kinds: str) -> list[str]:
        return [c["addr"] for c in self.changes if (c["action"] in kinds if kinds else c["action"] != "no-op")]

    @property
    def clean(self) -> bool:
        return self.rc == 0 and not [c for c in self.changes if c["action"] != "no-op" or c.get("importing") or c.get("moved_from")]

    def why(self) -> str:
        if self.rc != 0:
            first = next((ln for ln in self.out.split("\n") if ln.startswith("Error")), "terraform plan fails")
            return f"terraform plan fails: {first}"
        todo = [f"{c['action']} {c['addr']}" for c in self.changes if c["action"] != "no-op"]
        return "terraform plan still proposes: " + ", ".join(todo[:4]) if todo else "terraform plan still has pending work"


def probe(state: dict) -> Probe:
    return Probe(state)


def pred(fn):
    """Wrap a predicate body `fn(probe) -> (bool, why)` so labs write `lambda s: ...` against a Probe."""
    def inner(state: dict) -> tuple[bool, str]:
        return fn(Probe(state))
    return inner
