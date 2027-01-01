"""Security workbench: a small project the learner edits, a console for the defensive tooling, and a grader that runs things.

Every lab (technologies `security` and `devsecops-supplychain`) is a miniature repository: vulnerable code, a web server or
CI config, a policy file. The learner edits the files in an IDE pane and runs the lab's console commands (`run-tests`,
`scan`, `ci run`, `git log`, ...). Nothing is a flag: the task list is a set of predicates over the CURRENT FILES, evaluated by
running the code against hidden attack payloads and hidden legitimate-use cases in the coding sandbox
(`secops_sandbox`), or by running the file through a deterministic model of the target (a TLS handshake model, a CSP
evaluator, an IAM evaluator, a git history, a CI pipeline with stubbed scanners). A fix that blocks everything fails the
legitimate cases; a string-match fix fails the variants it did not anticipate.

Sessions live in the Django cache (SESSION_TTL=7200), like the other simulator engines.
"""

from __future__ import annotations

import shlex
import time

from apps.labs.provisioner.simulation import sim_adapters, sim_store

from . import graded_labs, secops_shell
from .secops_labs import LABS, META

SESSION_TTL = 7200
MAX_FILES = 40
MAX_FILE_BYTES = 120_000
CONSOLE_KEEP = 40
OUT_CAP = 9000

GRADED_REFUSAL = ("This lab is graded by running your files against hidden attack and legitimate-use cases. There is no "
                  "one-click fix: change the code or the configuration yourself.")


def _key(session_id: str) -> str:
    return f"secops_session:{session_id}"


def _load_session(session_id: str) -> dict | None:
    return sim_store.load(session_id, "secops")


def _save_session(session_id: str, entry: dict) -> None:
    sim_store.save(session_id, "secops", entry)


def _blank_state() -> dict:
    return {"lab_slug": "", "graded": False, "files": {}, "starter": {}, "readonly": [], "active_file": "", "console": [],
            "events": [], "world": {}, "goal": {}}


@sim_store.locked
def _ensure_session(session_id: str, scenario_slug: str = "") -> dict:
    entry = _load_session(str(session_id))
    if entry is not None:
        return entry
    state = _blank_state()
    slug = (scenario_slug or "").lower()
    if LABS.has_lab(slug):
        LABS.setup_lab(state, slug)
        state["starter"] = dict(state["files"])
        if not state.get("active_file"):
            state["active_file"] = META[slug].get("open") or next(iter(state["files"]), "")
    entry = {"state": state, "created": time.time()}
    _save_session(str(session_id), entry)
    return entry


_ensure = _ensure_session


@sim_store.locked
def drop_session(session_id: str) -> None:
    sim_store.delete(session_id, "secops")


def _meta(state: dict) -> dict:
    return META.get(state.get("lab_slug") or "", {})


# ── console ──────────────────────────────────────────────────────────────────

def _log(state: dict, cmd: str, out: str, rc: int) -> None:
    state["console"].append({"cmd": cmd, "out": out[:OUT_CAP], "rc": rc, "at": time.strftime("%H:%M:%S")})
    del state["console"][:-CONSOLE_KEEP]


def event(state: dict, kind: str, **data) -> None:
    """Record evidence of a command the learner ran (the grader reads it; the learner cannot write it directly)."""
    seq = int(state.get("seq", 0)) + 1
    state["seq"] = seq
    state["events"].append({"seq": seq, "kind": kind, **data})
    del state["events"][:-200]


def run_command(state: dict, line: str) -> tuple[int, str]:
    line = str(line or "").strip()[:600]
    if not line:
        return 0, ""
    try:
        argv = shlex.split(line)
    except ValueError as exc:
        return 2, f"parse error: {exc}"
    if not argv:
        return 0, ""
    name, args = argv[0], argv[1:]
    meta = _meta(state)
    cmds = meta.get("commands", {})
    files = state["files"]
    if name == "help":
        rows = ["Console commands for this lab:"] + [f"  {k:<14} {v[1]}" for k, v in sorted(cmds.items())]
        rows += [f"  {k:<14} {v}" for k, v in secops_shell.HELP if k not in cmds]
        rows += ["  ls             list the project files", "  cat <file>     print a file",
                 "  reset <file>   restore a file to its starting content", "  clear          clear the console"]
        return 0, "\n".join(rows)
    if name == "ls":
        return 0, "\n".join(f"{'r-' if p in state['readonly'] else 'rw'}  {len(files[p]):>6}  {p}" for p in sorted(files))
    if name == "cat":
        if len(args) != 1 or args[0] not in files:
            return 1, f"cat: {args[0] if args else ''}: no such file in this project"
        return 0, files[args[0]]
    if name == "reset":
        path = args[0] if args else ""
        if path not in state["starter"] or path in state["readonly"]:
            return 1, f"reset: {path or '<file>'}: not an editable starting file"
        files[path] = state["starter"][path]
        return 0, f"{path} restored to its starting content"
    if name in cmds:
        try:
            rc, out = cmds[name][0](state, args)
        except Exception as exc:  # noqa: BLE001 - a bug in a console model must not take the session down
            return 70, f"{name}: internal error ({exc.__class__.__name__}): {exc}"
        return rc, out
    if name in secops_shell.COMMANDS:  # after the lab's own, so a lab command of the same name wins
        return secops_shell.COMMANDS[name](state, args)
    return 127, f"{name}: command not found. Type help for the commands this lab provides."


# ── state view ───────────────────────────────────────────────────────────────

def _lab_view(state: dict) -> dict | None:
    slug = state.get("lab_slug")
    if not slug:
        return None
    block = LABS.lab_block(state, slug)
    lab = LABS.labs[slug]
    meta = META.get(slug, {})
    return {**(block or {}), "title": lab["title"], "ticket": lab["ticket"], "limitations": lab["limitations"],
            "toolbar": [{"label": lbl, "command": cmd} for lbl, cmd in meta.get("toolbar", [])],
            "grading": meta.get("grading", "")}


@sim_store.locked
def get_state(session_id: str, scenario_slug: str = "") -> dict:
    entry = _ensure_session(session_id, scenario_slug)
    state = entry["state"]
    return {
        "graded": bool(state.get("graded")), "lab_slug": state.get("lab_slug", ""), "goal": state.get("goal", {}),
        "files": state["files"], "readonly": state["readonly"], "active_file": state.get("active_file", ""),
        "console": state["console"][-CONSOLE_KEEP:], "lab": _lab_view(state),
        "technology": _meta(state).get("tech", "security"),
    }


@sim_store.locked
def apply_action(session_id: str, action: str, payload: dict | None = None) -> dict:
    payload = payload or {}
    entry = _load_session(str(session_id))
    if not entry:
        return {"ok": False, "error": "Security workbench session not found"}
    state = entry["state"]
    files = state["files"]
    if action == "save_files":
        incoming = payload.get("files") or {}
        if not isinstance(incoming, dict):
            return {"ok": False, "error": "Invalid files payload"}
        for path, content in incoming.items():
            if not isinstance(path, str) or not isinstance(content, str):
                continue
            if path in state["readonly"]:
                return {"ok": False, "error": f"{path} is read-only in this lab"}
            if ".." in path.split("/") or path.startswith("/") or len(content) > MAX_FILE_BYTES:
                return {"ok": False, "error": f"{path}: path not allowed or file too large"}
            if path not in files and len(files) >= MAX_FILES:
                return {"ok": False, "error": "Too many files in the project"}
            files[path] = content
        if payload.get("active_file") in files:
            state["active_file"] = payload["active_file"]
        _save_session(str(session_id), entry)
        return {"ok": True, "message": "Saved"}
    if action == "delete_file":
        path = payload.get("path")
        if path not in files:
            return {"ok": False, "error": "File not found"}
        if path in state["readonly"]:
            return {"ok": False, "error": f"{path} is read-only in this lab"}
        del files[path]
        if state.get("active_file") == path:
            state["active_file"] = next((p for p in sorted(files) if p not in state["readonly"]), next(iter(sorted(files)), ""))
        _save_session(str(session_id), entry)
        return {"ok": True, "message": f"Deleted {path}"}
    if action == "set_active_file":
        if payload.get("path") in files:
            state["active_file"] = payload["path"]
            _save_session(str(session_id), entry)
            return {"ok": True}
        return {"ok": False, "error": "File not found"}
    if action == "run":
        line = str(payload.get("command") or "")
        if line.strip() == "clear":
            state["console"] = []
            _save_session(str(session_id), entry)
            return {"ok": True, "message": "Console cleared", "rc": 0, "output": ""}
        rc, out = run_command(state, line)
        _log(state, line.strip(), out, rc)
        _save_session(str(session_id), entry)
        return {"ok": True, "message": "Command finished" if rc == 0 else f"Command exited {rc}", "rc": rc, "output": out}
    if action in ("fix", "clear_fault", "inject_failure", "clear_failure", "solve", "auto_fix"):
        return {"ok": False, "error": GRADED_REFUSAL}
    return {"ok": False, "error": f"unknown action: {action}"}


# ── grading ──────────────────────────────────────────────────────────────────

@sim_store.locked
def lab_task_results(session_id: str, scenario_slug: str = "") -> list[dict] | None:
    entry = _load_session(str(session_id)) or _ensure_session(session_id, scenario_slug)
    state = entry["state"]
    return LABS.task_results(state, state.get("lab_slug") or scenario_slug)


def validate_secops_task(session_id: str, scenario_slug: str, task_id: str) -> tuple[bool, str]:
    results = lab_task_results(session_id, scenario_slug)
    if results is None:
        return False, "This lab has no per-task checks"
    for r in results:
        if r["id"] == task_id:
            return (True, f"Done: {r['text']}") if r["done"] else (False, r["detail"] or f"Not done yet: {r['text']}")
    return False, f"Unknown task '{task_id}'"


@sim_store.locked
def validate_secops_lab(session_id: str, scenario_slug: str = "") -> tuple[bool, str]:
    entry = _load_session(str(session_id)) or _ensure_session(session_id, scenario_slug)
    state = entry["state"]
    verdict = LABS.validate(state, state.get("lab_slug") or scenario_slug)
    if verdict is not None:
        return verdict
    return False, ("This scenario has no graded checks in the security workbench (it was a template clone graded by a "
                   "service-state or marker check and has been retired).")


__all__ = ["get_state", "apply_action", "drop_session", "lab_task_results", "validate_secops_lab", "validate_secops_task",
           "run_command", "event", "graded_labs"]


sim_store.register("secops", prefix="secops_session", ttl=SESSION_TTL, drop=drop_session,
                   resources=sim_adapters.secops)
