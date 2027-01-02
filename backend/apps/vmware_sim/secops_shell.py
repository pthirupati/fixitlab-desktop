"""The reading tools every workbench console has beside the lab's own commands: grep, head, tail, wc, diff, find, yamllint and
the reading half of git.

They work only on the project files held in the lab session; `diff` and `git` compare a file with how the lab started it.
The project is shown as a repository with one commit (the state the ticket found it in): nothing here commits or pushes.
"""
from __future__ import annotations

import difflib
import fnmatch
import re

import yaml

HELP = [("grep", "grep [-inv c] <pattern> [file ...]   search the project files"),
        ("head / tail", "head|tail [-n N] <file>"), ("wc", "wc [-l] <file ...>"),
        ("diff", "diff [file]   what you changed since the lab started"), ("find", "find [pattern]   list files by name"),
        ("yamllint", "yamllint [file ...]   report YAML syntax errors (syntax only, no style rules)"),
        ("git", "git status | diff [file] | log | restore <file>   your changes against the starting commit")]
MAX_LINES = 400


def _grep(state: dict, args: list) -> tuple[int, str]:
    flags = {c for a in args if a.startswith("-") and len(a) > 1 for c in a[1:]}
    rest = [a for a in args if not (a.startswith("-") and len(a) > 1)]
    if not rest or flags - set("invcrE"):
        return 2, "usage: grep [-i] [-n] [-v] [-c] <pattern> [file ...]"
    pattern, files = rest[0], state["files"]
    if len(pattern) > 200:
        return 2, "grep: pattern too long"
    try:
        rx = re.compile(pattern, re.I if "i" in flags else 0)
    except re.error:
        rx = re.compile(re.escape(pattern), re.I if "i" in flags else 0)
    named = [f for f in rest[1:] if f != "."]
    missing = [f for f in named if f not in files]
    if missing:
        return 2, f"grep: {missing[0]}: no such file in this project"
    targets = named or sorted(files)
    out, total = [], 0
    for path in targets:
        hits = [(n, ln) for n, ln in enumerate(files[path].splitlines(), 1) if bool(rx.search(ln[:2000])) != ("v" in flags)]
        total += len(hits)
        prefix = f"{path}:" if len(targets) > 1 else ""
        if "c" in flags:
            out.append(f"{prefix}{len(hits)}")
        else:
            out += [f"{prefix}{f'{n}:' if 'n' in flags else ''}{ln}" for n, ln in hits]
    return (0 if total else 1), "\n".join(out[:MAX_LINES])


def _head_tail(name: str, state: dict, args: list) -> tuple[int, str]:
    count, rest, i = 10, [], 0
    while i < len(args):
        a = args[i]
        if a == "-n" and i + 1 < len(args) and args[i + 1].isdigit():
            count, i = int(args[i + 1]), i + 1
        elif re.fullmatch(r"-n?\d+", a):
            count = int(a.lstrip("-n"))
        else:
            rest.append(a)
        i += 1
    if len(rest) != 1 or rest[0] not in state["files"]:
        return 1, f"usage: {name} [-n N] <file>"
    lines = state["files"][rest[0]].splitlines()
    count = min(count, MAX_LINES)
    return 0, "\n".join(lines[:count] if name == "head" else lines[max(0, len(lines) - count):])


def _wc(state: dict, args: list) -> tuple[int, str]:
    only_lines = "-l" in args
    names = [a for a in args if a != "-l"]
    if not names or any(n not in state["files"] for n in names):
        return 1, "usage: wc [-l] <file ...>"
    rows = []
    for n in names:
        text = state["files"][n]
        rows.append(f"{text.count(chr(10))} {n}" if only_lines else f"{text.count(chr(10))} {len(text.split())} {len(text.encode())} {n}")
    return 0, "\n".join(rows)


def _diff(state: dict, args: list) -> tuple[int, str]:
    files, starter = state["files"], state["starter"]
    args = [a for a in args if a != "-u"]
    if len(args) > 1 or (args and args[0] not in files and args[0] not in starter):
        return 2, "usage: diff [file]"
    out = []
    for path in args or sorted(set(files) | set(starter)):
        out += difflib.unified_diff(starter.get(path, "").splitlines(), files.get(path, "").splitlines(),
                                    f"a/{path}", f"b/{path}", lineterm="")
    return (1, "\n".join(out[:MAX_LINES])) if out else (0, "No changes since the lab started.")


def _find(state: dict, args: list) -> tuple[int, str]:
    words = [a for a in args if a not in (".", "-name", "-type", "f")]
    if len(words) > 1:
        return 2, "usage: find [pattern]"
    pattern = words[0] if words else "*"
    hits = [p for p in sorted(state["files"]) if fnmatch.fnmatch(p, pattern) or fnmatch.fnmatch(p.rsplit("/", 1)[-1], pattern)]
    return 0, "\n".join(hits)


def _yamllint(state: dict, args: list) -> tuple[int, str]:
    files = state["files"]
    names = [a for a in args if a != "."] or [p for p in sorted(files) if p.endswith((".yml", ".yaml"))]
    missing = [n for n in names if n not in files]
    if missing:
        return 1, f"yamllint: {missing[0]}: no such file in this project"
    out = []
    for path in names:
        try:
            list(yaml.safe_load_all(files[path]))
        except yaml.YAMLError as exc:
            mark = getattr(exc, "problem_mark", None)
            where = f"{mark.line + 1}:{mark.column + 1}" if mark else "?"
            out.append(f"{path}:{where}: [error] {getattr(exc, 'problem', None) or 'not valid YAML'} (syntax)")
    return (1, "\n".join(out[:MAX_LINES])) if out else (0, "")


def _changed(state: dict) -> list[tuple[str, str]]:
    files, starter = state["files"], state["starter"]
    return [("new file" if p not in starter else "deleted" if p not in files else "modified", p)
            for p in sorted(set(files) | set(starter)) if files.get(p) != starter.get(p)]


def _git(state: dict, args: list) -> tuple[int, str]:
    verb, rest = (args[0], args[1:]) if args else ("", [])
    if verb == "status" and not rest:
        changed = _changed(state)
        if not changed:
            return 0, "On branch main\nnothing to commit, working tree clean"
        return 0, "\n".join(["On branch main", "Changes not staged for commit:", *[f"        {kind + ':':<12}{p}" for kind, p in changed]])
    if verb == "diff":
        rc, out = _diff(state, rest)
        return (rc, out) if rc == 2 else (0, out if rc else "")
    if verb == "log":
        return 0, "0000001 (HEAD -> main) The project as the ticket found it"
    if verb in ("restore", "checkout"):
        names = [a for a in rest if a != "--"]
        if len(names) != 1 or names[0] not in state["starter"] or names[0] in state["readonly"]:
            return 1, f"git {verb}: name one editable file of the starting commit"
        state["files"][names[0]] = state["starter"][names[0]]
        return 0, ""
    return 1, "git: this workbench reads history only: git status | diff [file] | log | restore <file>"


COMMANDS = {"grep": _grep, "head": lambda s, a: _head_tail("head", s, a), "tail": lambda s, a: _head_tail("tail", s, a),
            "wc": _wc, "diff": _diff, "find": _find, "yamllint": _yamllint, "git": _git}
