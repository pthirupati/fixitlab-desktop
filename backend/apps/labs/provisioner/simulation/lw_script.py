"""Interactive `bash script.sh` / `bash -c` for the shell-script labs: runs REAL bash in the script sandbox.

The learner's terminal is simulated, so a script cannot call simulated commands.  In a shell-script lab the files under
the lab directory are staged into the sandbox, the script runs there with real coreutils, and the files it created,
changed or deleted are mirrored back so `ls`/`cat` in the terminal show the result.
"""
from __future__ import annotations

import re
import shlex

from .lw_core import CmdOut, ap, fail, is_dir, lx, node, ok
from .lw_fs import can, new_object, remove_node

MAX_FILES = 300


def lab_dir(state) -> str:
    return lx(state).get("lab_dir", "")


def _stage(state) -> dict:
    root = lab_dir(state).rstrip("/") + "/"
    files = {}
    for k, n in state.vfs.items():
        if k.startswith(root) and isinstance(n, dict) and n.get("type") == "file":
            files[k[len(root):]] = n.get("content", "") or ""
    return files


def _cwd_rel(state) -> str:
    root = lab_dir(state).rstrip("/")
    cwd = state.cwd
    if cwd == root:
        return ""
    if cwd.startswith(root + "/"):
        return cwd[len(root) + 1:]
    return ""


def _sync_back(state, staged: dict, tree: dict) -> None:
    root = lab_dir(state).rstrip("/")
    seen = set()
    for rel, content in tree.items():
        rel = rel[2:] if rel.startswith("./") else rel
        seen.add(rel)
        path = f"{root}/{rel}"
        n = node(state, path)
        if n is None or rel not in staged:
            parent = path.rsplit("/", 1)[0]
            if not is_dir(state, parent):
                cur = ""
                for part in [p for p in parent.split("/") if p]:
                    cur += "/" + part
                    if cur not in state.vfs:
                        state._mkdir(cur)
                        new_object(state, cur, "dir", "student")
            state.write_file(path, content if not content or content.endswith("\n") or True else content)
            new_object(state, path, "file", "student")
        elif staged.get(rel) != content:
            n["content"] = content
            n.pop("reported_bytes", None)
    for rel in staged:
        if rel not in seen and len(tree) < MAX_FILES:
            remove_node(state, f"{root}/{rel}")


def run_script_text(shell, text: str, args: list[str], *, stdin_text: str = "") -> CmdOut:
    from .script_runner import run_once
    state = shell.state
    staged = _stage(state)
    ran, rc, out, err, why, tree = run_once(text, args, staged, stdin_text, cwd=_cwd_rel(state))
    if not ran:
        return fail(f"bash: {why}", 126)
    if why == "timed out":
        return fail("bash: the script did not finish within 15 seconds and was stopped", 124)
    if tree:
        _sync_back(state, staged, tree)
    text_out = out + err if not err else (out + ("" if out.endswith("\n") or not out else "\n") + err)
    return CmdOut(text_out.rstrip("\n"), rc)


def cmd_bash(shell, args: list[str]):
    """`bash [options] FILE [ARGS]` and `bash -c STRING [NAME [ARGS]]` as real bash (script labs only)."""
    state = shell.state
    if not lx(state).get("real_bash"):
        return None
    opts = []
    i = 0
    cflag = None
    while i < len(args) and args[i].startswith("-") and args[i] != "-":
        a = args[i]
        if a == "-c":
            if i + 1 >= len(args):
                return fail("bash: -c: option requires an argument", 2)
            cflag = args[i + 1]
            i += 2
            break
        if a in ("-n", "-x", "-e", "-u", "-v", "--posix", "--norc", "-eu", "-ex", "-eux", "-euo"):
            if a in ("-n", "-x", "-v"):
                return fail(f"bash: option {a} is not available in this lab terminal; run the script and read its output", 2)
            opts.append(a)
            i += 1
            continue
        if a == "-o" and i + 1 < len(args):
            opts.extend(args[i:i + 2])
            i += 2
            continue
        return fail(f"bash: {a}: invalid option\nUsage:\tbash [GNU long option] [option] ...", 2)
    stdin_text = getattr(shell, "_stdin", None) or ""
    prelude = ""
    if "-e" in opts or "-eu" in opts:
        prelude += "set -e\n"
    if "-u" in opts or "-eu" in opts:
        prelude += "set -u\n"
    if cflag is not None:
        return run_script_text(shell, prelude + cflag + "\n", args[i:], stdin_text=stdin_text)
    if i >= len(args):
        return fail("bash: interactive shells are not available here; give a script file or use bash -c 'commands'", 2)
    path = ap(state, args[i])
    n = node(state, path)
    if n is None or n.get("type") != "file":
        return fail(f"bash: {args[i]}: No such file or directory" if not is_dir(state, path) else f"bash: {args[i]}: Is a directory", 127 if not is_dir(state, path) else 126)
    if not can(state, state.current_user, path, "r"):
        return fail(f"bash: {args[i]}: Permission denied", 126)
    return run_script_text(shell, prelude + (n.get("content") or ""), args[i + 1:], stdin_text=stdin_text)


COMPOUND_START = re.compile(r"^\s*(for|while|until|if|case|select|function)\b|^\s*\w+\s*\(\)\s*\{|\$\(\(|^\s*\{")


def raw_line(shell, line: str):
    """Whole-line hook: compound commands and arithmetic go to real bash (script labs only)."""
    state = shell.state
    if not lx(state).get("real_bash"):
        return None
    if COMPOUND_START.search(line.split("\n", 1)[0] if "<<" in line.split("\n", 1)[0] else line):
        res = run_script_text(shell, line + "\n", [], stdin_text=getattr(shell, "_stdin", None) or "")
        state.last_exit_code = getattr(res, "code", 0)
        return str(res)
    return None
