"""A small command table for the cloud CLI services (`gcloud`, `bq`, `az`).

Every command declares the flags it models. Anything else is refused by name, the way the real tool refuses a flag it
does not know, so nothing is ever silently ignored. The console sends the same token list as the terminal, so both
change one state in one way.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

import yaml


class Refused(Exception):
    """The command is answered with an error and nothing changes."""

    def __init__(self, message: str, rc: int = 1):
        super().__init__(message)
        self.rc = rc


@dataclass
class Command:
    words: tuple[str, ...]
    fn: Callable
    flags: dict[str, str]          # name -> v (value) | b (boolean) | m (several values) | r (repeatable)
    required: tuple[str, ...]
    args: tuple[str, ...]          # positional names; a trailing "?" makes it optional, "*" takes the rest
    write: bool = False
    confirm: bool = False          # az: needs --yes, because this terminal cannot answer a prompt


@dataclass
class Call:
    state: dict
    flags: dict = field(default_factory=dict)
    args: dict = field(default_factory=dict)

    def get(self, name: str, default=""):
        return self.flags.get(name, default)

    def arg(self, name: str) -> str:
        return self.args.get(name, "")


class Registry:
    def __init__(self, tool: str):
        self.tool = tool                      # "gcloud", "bq" or "az"
        self.commands: dict[tuple[str, ...], Command] = {}
        self.groups: set[tuple[str, ...]] = set()

    def command(self, words: str, flags: str = "", args: str = "", write: bool = False, confirm: bool = False):
        """flags: space separated `name[:kind][!]`, e.g. "region! tier size:v async:b zones:m"."""
        kinds, required = {}, []
        for item in flags.split():
            needed = item.endswith("!")
            name, _, kind = item.rstrip("!").partition(":")
            kinds[name] = kind or "v"
            if needed:
                required.append(name)
        key = tuple(words.split())

        def register(fn):
            self.commands[key] = Command(key, fn, kinds, tuple(required), tuple(args.split()), write, confirm)
            return fn
        return register

    def owns(self, tokens: list[str]) -> bool:
        return any(tuple(tokens[:len(g)]) == g for g in self.groups)

    def match(self, tokens: list[str]) -> Command | None:
        for size in range(min(len(tokens), 5), 0, -1):
            found = self.commands.get(tuple(tokens[:size]))
            if found:
                return found
        return None


AZ_SHORT = {"-n": "name", "-g": "resource-group", "-l": "location", "-o": "output", "-y": "yes", "-h": "help"}
GCLOUD_GLOBAL = {"format": "v", "project": "v", "quiet": "b", "help": "b"}
AZ_GLOBAL = {"output": "v", "subscription": "v", "help": "b"}
BQ_GLOBAL = {"format": "v", "location": "v", "project_id": "v", "help": "b"}


def _dashed(tool: str, name: str) -> str:
    return "--" + name


def parse(registry: Registry, command: Command, tokens: list[str], short: dict[str, str]) -> tuple[dict, list[str]]:
    tool = registry.tool
    extra = {"gcloud": GCLOUD_GLOBAL, "az": AZ_GLOBAL, "bq": BQ_GLOBAL}[tool]
    kinds = {**extra, **command.flags}
    if command.confirm:
        kinds["yes"] = "b"
    flags: dict = {}
    positionals: list[str] = []
    unknown: list[str] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        i += 1
        if token == "--":
            positionals.extend(tokens[i:])
            break
        if not token.startswith("-") or token == "-" or token[1:2].isdigit():
            positionals.append(token)
            continue
        raw, eq, value = token.partition("=")
        if raw in short:
            name = short[raw]
        elif raw.startswith("--"):
            name = raw[2:]
        else:
            unknown.append(token)
            continue
        negated = ""
        if name not in kinds:
            for prefix in ("no-", "no"):
                base = name[len(prefix):]
                if name.startswith(prefix) and kinds.get(base) == "b":
                    negated, name = prefix, base
                    break
        kind = kinds.get(name)
        if kind is None:
            unknown.append(raw)
            continue
        if kind == "b":
            if negated:
                flags[name] = False
            elif eq:
                flags[name] = value.lower() not in ("false", "0", "no")
            elif i < len(tokens) and tool != "gcloud" and tokens[i].lower() in ("true", "false"):
                flags[name] = tokens[i].lower() == "true"
                i += 1
            else:
                flags[name] = True
            continue
        values = [value] if eq else []
        if not eq:
            while i < len(tokens) and (not tokens[i].startswith("-") or tokens[i][1:2].isdigit()):
                values.append(tokens[i])
                i += 1
                if kind != "m":
                    break
        if not values:
            raise Refused(f"argument {_dashed(tool, name)}: expected one argument", 2)
        if kind == "m":
            flags[name] = values
        elif kind == "r":
            flags.setdefault(name, []).append(values[0])
        else:
            flags[name] = values[0]
    if unknown:
        raise Refused("unrecognized arguments: " + " ".join(unknown) + " (not a flag this lab models for this command)", 2)
    return flags, positionals


def _bind(command: Command, positionals: list[str]) -> dict:
    bound: dict = {}
    rest = list(positionals)
    for spec in command.args:
        name = spec.rstrip("?*")
        if spec.endswith("*"):
            bound[name], rest = rest, []
        elif rest:
            bound[name] = rest.pop(0)
        elif not spec.endswith("?"):
            raise Refused(f"argument {name}: Must be specified.", 2)
    if rest:
        raise Refused("unrecognized arguments: " + " ".join(rest), 2)
    return bound


def run(registry: Registry, state: dict, tokens: list[str], *, short: dict[str, str] | None = None,
        check: Callable[[Command, dict], None] | None = None) -> tuple[dict, bool]:
    """(shell-shaped result, whether the state changed)."""
    tool = registry.tool
    command = registry.match(tokens)
    label = f"({tool}.{'.'.join(command.words)}) " if command and tool == "gcloud" else ""
    try:
        if command is None:
            words = []
            for token in tokens:
                if token.startswith("-"):
                    break
                words.append(token)
            raise Refused(f"Invalid choice: '{' '.join(words)}'. This lab does not model that command." if tool != "az"
                          else f"'{' '.join(words)}' is misspelled or not recognized by the system (or not modelled in this lab).", 2)
        flags, positionals = parse(registry, command, tokens[len(command.words):], short or {})
        if flags.get("help"):
            listed = " ".join(f"--{n}" for n in command.flags) or "(none)"
            return ok(f"{tool} {' '.join(command.words)}: flags modelled in this lab: {listed}"), False
        missing = [n for n in command.required if flags.get(n) in (None, "")]
        if missing:
            if tool == "az":
                raise Refused("the following arguments are required: " + ", ".join(
                    "--" + n + {"name": "/-n", "resource-group": "/-g", "location": "/-l"}.get(n, "") for n in missing), 2)
            raise Refused(" ".join(f"argument --{n}: Must be specified." for n in missing), 2)
        if check:
            check(command, flags)
        if command.confirm and not flags.get("yes"):
            raise Refused("Are you sure you want to perform this operation? (y/n): this terminal does not answer prompts; "
                          "run it again with --yes")
        call = Call(state, flags, _bind(command, positionals))
        value = command.fn(call)
    except Refused as exc:
        return error(tool, label + str(exc), exc.rc), False
    return render(tool, command, flags, value), command.write


def ok(text: str) -> dict:
    return {"ok": True, "rc": 0, "stdout": text, "stderr": "", "message": text}


def error(tool: str, message: str, rc: int = 1) -> dict:
    prefix = "BigQuery error in command: " if tool == "bq" else "ERROR: "
    return {"ok": False, "rc": rc, "error": message, "stdout": "", "stderr": prefix + message}


@dataclass
class Table:
    """A listing: the columns of the default table and the full records behind them."""
    columns: list[tuple[str, str]]   # (heading, key)
    rows: list[dict]


def _cell(value) -> str:
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (list, tuple)):
        return ",".join(_cell(v) for v in value)
    return "" if value is None else str(value)


def table(columns: list[tuple[str, str]], rows: list[dict], rule: bool = False) -> str:
    cells = [[h for h, _ in columns]] + [[_cell(r.get(k)) for _, k in columns] for r in rows]
    widths = [max(len(line[i]) for line in cells) for i in range(len(columns))]
    lines = ["  ".join(v.ljust(w) for v, w in zip(line, widths)).rstrip() for line in cells]
    if rule:
        lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def render(tool: str, command: Command, flags: dict, value) -> dict:
    """value: a str (printed as is), a Table, or a record (dict/list)."""
    if tool == "az":
        fmt = str(flags.get("output") or "json").lower()
        if fmt not in ("json", "jsonc", "table", "none"):
            return error(tool, f"--output {fmt} is not modelled in this lab: use json or table", 2)
    else:
        fmt = str(flags.get("format") or "").lower()
        if fmt and fmt.split("(")[0] not in (("json", "yaml") if tool == "gcloud" else ("json", "prettyjson", "pretty")):
            return error(tool, f"--format={fmt} is not modelled in this lab: use json" + (" or yaml" if tool == "gcloud" else ""), 2)
    if fmt == "none":
        return ok("")
    if isinstance(value, str):
        return ok(value)
    if isinstance(value, Table):
        if fmt.endswith("json") or fmt == "jsonc" or fmt == "yaml":
            data = value.rows
        elif not value.rows:
            return ok("" if tool != "gcloud" else "Listed 0 items.")
        else:
            return ok(table(value.columns, value.rows, rule=tool != "gcloud"))
        value = data
    if value is None:
        return ok("")
    if tool == "gcloud" and not fmt.startswith("json"):
        return ok(yaml.safe_dump(value, sort_keys=False, default_flow_style=False).rstrip())
    if tool == "az" and fmt == "table":
        rows = value if isinstance(value, list) else [value]
        keys = [k for k, v in (rows[0] if rows else {}).items() if not isinstance(v, (dict, list))]
        return ok(table([(k[:1].upper() + k[1:], k) for k in keys], rows, rule=True) if rows else "")
    return ok(json.dumps(value, indent=2, default=str))
