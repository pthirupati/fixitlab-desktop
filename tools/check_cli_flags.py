#!/usr/bin/env python3
"""Check that the CLI commands shown in tutorials name real subcommands and flags.

    python3 tools/check_cli_flags.py [--tools govc,aws,az,gcloud,kubectl] [--report FILE]

Nothing is sent to any cloud: each command is compared with the help text (or, for aws,
the command tables) of the installed client, so it is meant for CI. It proves that a
subcommand and its flags exist, not that the values or the described effect are right.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TUTORIALS = ROOT / "backend" / "apps" / "tutorials"
ALL = ("govc", "aws", "az", "gcloud", "kubectl")
ENV = {**os.environ, "PAGER": "cat", "CLOUDSDK_PAGER": "cat", "CLOUDSDK_CORE_DISABLE_PROMPTS": "1",
       "AZURE_EXTENSION_USE_DYNAMIC_INSTALL": "no", "AZURE_CORE_NO_COLOR": "1", "COLUMNS": "200"}
START = re.compile(r'^\s*(?:commands="""|example="""|diagram=""")?\s*(?:\$ |# |PS> |> )?(?:sudo )?(%s) +(.*)$' % "|".join(ALL))


def commands(tools):
    """Yield (file, line number, tool, argument list) for every command line found."""
    for path in sorted(TUTORIALS.rglob("*")):
        if path.suffix not in (".py", ".md") or "tests" in path.parts or "migrations" in path.parts:
            continue
        lines = path.read_text(encoding="utf-8").split("\n")
        for i, line in enumerate(lines):
            m = START.match(line)
            if not m or m.group(1) not in tools:
                continue
            rest, j = m.group(2), i
            while rest.rstrip().endswith("\\") and j + 1 < len(lines):
                j += 1
                rest = rest.rstrip().rstrip("\\") + " " + lines[j].strip()
            rest = rest.split('"""')[0]
            lex = shlex.shlex(rest, posix=True, punctuation_chars="|&;<>")
            lex.whitespace_split = True
            lex.commenters = "#"
            args = []
            try:
                for token in lex:
                    if token and set(token) <= set("|&;<>"):
                        break
                    args.append(token)
            except ValueError:
                continue  # an apostrophe in prose, not a command
            if args:
                yield str(path.relative_to(ROOT)), i + 1, m.group(1), args


@lru_cache(maxsize=None)
def help_text(*cmd):
    try:
        r = subprocess.run(cmd, env=ENV, capture_output=True, text=True, timeout=120)
    except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
        return 127, str(exc)
    return r.returncode, r.stdout + r.stderr


def flags_of(args):
    out = []
    for a in args:
        if a == "--":
            break
        if re.match(r"^--?[A-Za-z]", a):
            out.append(a.split("=")[0])
    return out


def words_of(args):
    words = []
    for a in args:
        if not re.match(r"^[a-z][a-z0-9-]*$", a):
            break
        words.append(a)
    return words


def check_govc(args):
    if args[0].startswith("-") or not re.match(r"^[a-z]+(\.[A-Za-z0-9.]+)?$", args[0]):
        return None
    _, text = help_text("govc", args[0], "-h")
    if not re.search(r"(?m)^Usage: govc ", text):
        return f"unknown command {args[0]}"
    known = {"-" + f for f in re.findall(r"(?m)^\s+-([A-Za-z0-9_.-]+)=", text)} | {"-h"}
    bad = [f for f in flags_of(args[1:]) if f not in known]
    return f"unknown flag {' '.join(bad)} for govc {args[0]}" if bad else None


def check_help(tool, args):
    """az, gcloud, kubectl: the longest leading words whose --help works are the command."""
    words = words_of(args)
    if not words or (tool == "kubectl" and words[0] == "argo"):  # a plugin, not installed here
        return None
    for n in range(len(words), 0, -1):
        status, text = help_text(tool, *words[:n], "--help")
        if status == 0:
            break
    else:
        return f"unknown command {' '.join(words)}"
    text = re.sub(r".\x08", "", text)
    if tool == "az" and re.search(r"(?m)^(Commands|Subgroups):", text) and len(words) > n:
        return f"unknown command {' '.join(words[:n + 1])}"
    if tool == "gcloud" and re.search(r"(?m)^(GROUPS|COMMANDS)$", text) and len(words) > n:
        return f"unknown command {' '.join(words[:n + 1])}"
    if tool == "kubectl":
        if "Available Commands:" in text and len(words) > n:
            return f"unknown command {' '.join(words[:n + 1])}"
        text += help_text("kubectl", "options")[1]
    known = set(re.findall(r"(?<![\w-])(--?[A-Za-z0-9][A-Za-z0-9-]*)", text))
    for name in re.findall(r"--\[no-\]([A-Za-z0-9-]+)", text):
        known |= {"--" + name, "--no-" + name}
    bad = [f for f in flags_of(args) if f not in known and not (tool == "kubectl" and len(f) > 2 and f[1] != "-")]
    return f"unknown flag {' '.join(bad)} for {tool} {' '.join(words[:n])}" if bad else None


@lru_cache(maxsize=1)
def aws_driver():
    from awscli.clidriver import create_clidriver
    return create_clidriver()


# Commands only AWS CLI version 2 has; the tables read here are version 1's.
AWS_V2_ONLY = {("sso", "login"): {"--profile", "--sso-session", "--no-browser", "--use-device-code"},
               ("logs", "tail"): {"--since", "--follow", "--format", "--filter-pattern", "--log-stream-names",
                                  "--log-stream-name-prefix", "--region", "--profile"}}


def check_aws(args):
    words = tuple(words_of(args)[:2])
    if words in AWS_V2_ONLY:
        bad = [f for f in flags_of(args) if f not in AWS_V2_ONLY[words]]
        return f"unknown flag {' '.join(bad)} for aws {' '.join(words)}" if bad else None
    driver = aws_driver()
    global_args = set(driver._get_argument_table()) | {"help"}
    table, cmd, path = driver._get_command_table(), None, []
    for a in args:
        if a.startswith("-"):
            continue
        if a in table:
            cmd, path = table[a], path + [a]
            if hasattr(cmd, "_get_command_table"):
                table = cmd._get_command_table()
            else:
                table = getattr(cmd, "subcommand_table", {})
            if not table:
                break
        elif path:
            break
    if cmd is None:
        words = words_of(args)
        return f"unknown command {words[0]}" if words else None
    if table and len(words_of(args)) > len(path) and path == words_of(args)[:len(path)]:
        return f"unknown command {' '.join(words_of(args)[:len(path) + 1])}"
    known = global_args | set(getattr(cmd, "arg_table", {}) or {})
    bad = [f for f in flags_of(args) if f.startswith("--") and f[2:] not in known]
    return f"unknown flag {' '.join(bad)} for aws {' '.join(path)}" if bad else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tools", default=",".join(ALL))
    ap.add_argument("--report", type=Path)
    opts = ap.parse_args()
    tools = [t for t in opts.tools.split(",") if t]
    checkers = {"govc": check_govc, "aws": check_aws}
    seen, bad, total = {}, [], 0
    for path, line, tool, args in commands(tools):
        total += 1
        key = (tool, tuple(args))
        if key not in seen:
            seen[key] = checkers[tool](args) if tool in checkers else check_help(tool, args)
        if seen[key]:
            bad.append({"file": path, "line": line, "command": f"{tool} {' '.join(args)}", "problem": seen[key]})
    if opts.report:
        opts.report.write_text(json.dumps(bad, indent=1), encoding="utf-8")
    for r in bad:
        print(f"{r['file']}:{r['line']}: {r['problem']}\n    {r['command']}")
    print(f"{total} commands checked, {len(bad)} with problems")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
