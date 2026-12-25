"""`conftest test` for the everyday subset of Rego.

Rules (`deny`, `violation`, `warn`) over YAML or JSON input, made of comparisons, `not`, presence tests, `startswith`,
`endswith`, `contains`, `:=` with `[_]` iteration and `msg := sprintf(...)`. A policy using anything else is refused with
the line that could not be evaluated: it is never reported as passing.
"""
from __future__ import annotations

import json
import re

import yaml

from .tech_cli import CmdOut, Usage, flags

_RULE = re.compile(r"^(deny|violation|warn)(?:_\w+)?\s*(?:\[\s*(\w+)\s*\]|\s+contains\s+(\w+))(?:\s+if)?\s*\{$")
_REF = r"[A-Za-z_]\w*(?:\.[\w-]+|\[(?:_|\d+|\"[^\"]*\")\])*"
_STRING = r'"(?:\\.|[^"\\])*"'
MAX_BINDINGS = 1000


class _Unsupported(Exception):
    pass


def _rules(text: str, name: str) -> list:
    rules, body, kind, msg = [], None, "", ""
    for number, raw in enumerate(text.splitlines(), 1):
        line = re.sub(rf"({_STRING})|#.*", lambda m: m.group(1) or "", raw).strip()
        if not line:
            continue
        if body is None:
            if re.match(r"(package|import)\s", line):
                continue
            m = _RULE.match(line)
            if not m:
                raise _Unsupported(f"{name}:{number}: {line}")
            kind, msg, body = m.group(1), m.group(2) or m.group(3), []
        elif line == "}":
            rules.append((kind, msg, body))
            body = None
        else:
            body += [(f"{name}:{number}", part.strip()) for part in line.split(";") if part.strip()]
    if body is not None:
        raise _Unsupported(f"{name}: unexpected end of file (missing '}}')")
    return rules


def _values(ref: str, env: dict) -> list:
    """Every value a reference can take; [] when it is undefined."""
    parts = re.findall(r'^\w+|\.[\w-]+|\[[^\]]*\]', ref)
    if parts[0] not in env:
        raise _Unsupported(ref)
    found = [env[parts[0]]]
    for part in parts[1:]:
        key = part[1:] if part[0] == "." else part[1:-1].strip('"')
        step = []
        for value in found:
            if part == "[_]":
                step += list(value.values()) if isinstance(value, dict) else value if isinstance(value, list) else []
            elif isinstance(value, dict) and key in value:
                step.append(value[key])
            elif isinstance(value, list) and key.isdigit() and int(key) < len(value):
                step.append(value[int(key)])
        found = step[:MAX_BINDINGS]
    return found


def _operand(text: str, env: dict) -> list:
    if re.fullmatch(_STRING + r"|-?\d+(\.\d+)?|true|false|null", text):
        return [json.loads(text)]
    if re.fullmatch(_REF, text):
        return _values(text, env)
    raise _Unsupported(text)


def _solve(body: list, env: dict):
    """Yield every set of bindings that satisfies all statements."""
    if not body:
        yield env
        return
    (where, line), rest = body[0], body[1:]
    try:
        m = re.fullmatch(r"(\w+)\s*:?=\s*sprintf\((" + _STRING + r")\s*,\s*\[(.*)\]\)", line)
        if m:
            args = [_operand(a.strip(), env) for a in m.group(3).split(",") if a.strip()]
            if all(args):
                pieces = iter(a[0] for a in args)
                text = re.sub(r"%[sdv]", lambda _: str(next(pieces, "")), json.loads(m.group(2)))
                yield from _solve(rest, {**env, m.group(1): text})
            return
        m = re.fullmatch(r"(\w+)\s*:=\s*(.+)", line)
        if m:
            for value in _operand(m.group(2), env):
                yield from _solve(rest, {**env, m.group(1): value})
            return
        negated = line.startswith("not ")
        test = line[4:].strip() if negated else line
        m = re.fullmatch(r"(startswith|endswith|contains)\((.+?),\s*(" + _STRING + r")\)", test)
        if m:
            check = {"startswith": str.startswith, "endswith": str.endswith, "contains": str.__contains__}[m.group(1)]
            needle = json.loads(m.group(3))
            holds = any(isinstance(v, str) and check(v, needle) for v in _operand(m.group(2), env))
        else:
            m = re.fullmatch(r"(.+?)\s*(==|!=|>=|<=|>|<)\s*(.+)", test)
            if m:
                pairs = [(a, b) for a in _operand(m.group(1), env) for b in _operand(m.group(3), env)]
                op = m.group(2)
                holds = any(a == b if op == "==" else a != b if op == "!=" else
                            isinstance(a, (int, float)) and isinstance(b, (int, float))
                            and {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op] for a, b in pairs)
            elif "[_]" in test:
                raise _Unsupported(line)
            else:
                holds = any(v is not False for v in _operand(test, env))
        if holds != negated:
            yield from _solve(rest, env)
    except _Unsupported:
        raise _Unsupported(f"{where}: {line}") from None


def conftest(shell, argv):
    args = argv[1:]
    if args[:1] in (["--version"], ["version"]):
        return "Conftest: 0.53.0"
    if args[:1] != ["test"]:
        return "Usage:\n  conftest test <file> [-p POLICY_DIR] [-o stdout|json]"
    opts, files = flags(args[1:], ("-p", "--policy", "-o", "--output", "-n", "--namespace"), ("--all-namespaces",), "conftest test")
    if not files:
        raise Usage("Error: requires at least one file to test")
    folder = opts.get("-p") or opts.get("--policy") or "policy"
    base = shell.state.resolve_path(folder)
    sources = {path: node.get("content") or "" for path, node in shell.state.vfs.items()
               if (path == base or path.startswith(base.rstrip("/") + "/")) and path.endswith(".rego")
               and isinstance(node, dict) and node.get("type") == "file" and not path.endswith("_test.rego")}
    if not sources:
        raise Usage(f"Error: running test: load: loading policies: no policies found in [{folder}]")
    total, results = 0, []
    try:
        rules = [rule for path, text in sorted(sources.items()) for rule in _rules(text[:60_000], path.rsplit("/", 1)[-1])]
        for name in files:
            text = shell.state.read_file(shell.state.resolve_path(name))
            if text is None:
                raise Usage(f"Error: running test: parse configurations: open {name}: no such file or directory")
            if not name.endswith((".yaml", ".yml", ".json")):
                raise Usage(f"Error: {name}: this terminal reads YAML and JSON input only")
            try:
                docs = [d for d in yaml.safe_load_all(text[:200_000]) if d is not None]
            except yaml.YAMLError as exc:
                raise Usage(f"Error: running test: parse configurations: {name}: {str(exc).splitlines()[0]}") from None
            found = {"filename": name, "failures": [], "warnings": []}
            for doc in docs:
                for kind, msg, body in rules:
                    total += 1
                    messages = {str(env.get(msg, "")) for env in _solve(body, {"input": doc})}
                    found["warnings" if kind == "warn" else "failures"] += [{"msg": m} for m in sorted(messages)]
            results.append(found)
    except (_Unsupported, RecursionError) as exc:
        raise Usage(f"Error: this terminal does not evaluate this Rego, so nothing was tested: {exc}") from None
    failures = sum(len(r["failures"]) for r in results)
    warnings = sum(len(r["warnings"]) for r in results)
    if (opts.get("-o") or opts.get("--output")) == "json":
        return CmdOut(json.dumps(results, indent=2), 1 if failures else 0)
    lines = [f"{label} - {r['filename']} - main - {m['msg']}" for r in results
             for label, key in (("WARN", "warnings"), ("FAIL", "failures")) for m in r[key]]
    passed = max(total - failures - warnings, 0)
    lines.append(f"\n{passed + failures + warnings} tests, {passed} passed, {warnings} warnings, {failures} failures, 0 exceptions")
    return CmdOut("\n".join(lines).strip(), 1 if failures else 0)
