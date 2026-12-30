"""`provisioner` and `connection` blocks of a resource.

Terraform runs `local-exec` on the machine running Terraform and `remote-exec`/`file` over SSH. The lab has neither a
free shell nor SSH to the modelled instances, so the commands that run are the ones whose effect can be reproduced
exactly: `echo` (also into a workspace file), `exit`, `true` and `false`. Any other command fails the provisioner, as a
missing program would, and says so: nothing is ever reported as run when it was not.
"""
from __future__ import annotations

import re
import shlex
from typing import Any

from .terraform_lang import UNKNOWN, TFError, convert, evaluate

TYPES = {
    "local-exec": {"command", "working_dir", "interpreter", "environment", "quiet"},
    "remote-exec": {"inline", "script"},
    "file": {"source", "content", "destination"},
}
COMMON = {"when", "on_failure"}
CONNECTION = {"type", "host", "user", "password", "private_key", "port", "timeout", "agent"}


class ProvisionError(Exception):
    def __init__(self, kind: str, detail: str):
        super().__init__(detail)
        self.kind, self.detail = kind, detail


def _word(expr: Any) -> str:
    """The keyword of `when = destroy` / `on_failure = continue` (quoted forms are accepted by Terraform too)."""
    if expr[0] == "trav" and not expr[2]:
        return expr[1]
    return str(expr[1]) if expr[0] == "lit" else ""


def when_of(blk) -> str:
    a = blk.body.attrs.get("when")
    return _word(a.expr) if a is not None else "create"


def validate(rb, err) -> list[TFError]:
    """Static checks, as `terraform validate` makes them. `err(summary, detail, line)` builds a diagnostic."""
    out: list[TFError] = []

    def connection(blk) -> None:
        for name, a in blk.body.attrs.items():
            if name not in CONNECTION:
                out.append(err("Unsupported argument", f'An argument named "{name}" is not expected here, or is not modelled in this lab (connection).', a.line))
        kind = blk.body.attrs.get("type")
        if kind is not None and kind.expr != ("lit", "ssh"):
            out.append(err("Invalid connection type", 'Only "ssh" connections are modelled in this lab.', kind.line))

    if rb.connection is not None:
        connection(rb.connection)
    for blk in rb.provisioners:
        if len(blk.labels) != 1 or blk.labels[0] not in TYPES:
            name = blk.labels[0] if blk.labels else ""
            out.append(err("Invalid provisioner type", f'There is no provisioner type "{name}" in this lab. Use local-exec, remote-exec or file.', blk.line))
            continue
        kind, attrs = blk.labels[0], blk.body.attrs
        for name, a in attrs.items():
            if name not in TYPES[kind] | COMMON:
                out.append(err("Unsupported argument", f'An argument named "{name}" is not expected here.', a.line))
        for sub in blk.body.blocks:
            if sub.type == "connection":
                connection(sub)
            else:
                out.append(err("Unsupported block type", f'Blocks of type "{sub.type}" are not expected here.', sub.line))
        if kind == "local-exec" and "command" not in attrs:
            out.append(err("Missing required argument", 'The argument "command" is required, but no definition was found.', blk.line))
        if kind == "remote-exec" and ("inline" in attrs) == ("script" in attrs):
            out.append(err("Invalid provisioner arguments", 'Exactly one of "inline" or "script" must be set ("scripts" is not modelled in this lab).', blk.line))
        if kind == "file":
            if "destination" not in attrs:
                out.append(err("Missing required argument", 'The argument "destination" is required, but no definition was found.', blk.line))
            if ("source" in attrs) == ("content" in attrs):
                out.append(err("Invalid provisioner arguments", 'Exactly one of "source" or "content" must be set.', blk.line))
        if "when" in attrs and _word(attrs["when"].expr) not in ("create", "destroy"):
            out.append(err('Invalid "when" keyword', 'The "when" argument requires one of the following keywords: create or destroy.', attrs["when"].line))
        if "on_failure" in attrs and _word(attrs["on_failure"].expr) not in ("fail", "continue"):
            out.append(err('Invalid "on_failure" keyword', 'The "on_failure" argument requires one of the following keywords: continue or fail.', attrs["on_failure"].line))
    return out


def _expand(command: str, env: dict) -> str:
    """$NAME and ${NAME} outside single quotes, from the provisioner's environment."""
    parts = re.split(r"('[^']*')", command)
    return "".join(p if p.startswith("'") else re.sub(r"\$\{?([A-Za-z_]\w*)\}?", lambda m: env.get(m.group(1), ""), p)
                   for p in parts)


def shell(command: str, env: dict, files: dict, say) -> int:
    """Run the modelled commands of one `sh -c` string; returns the exit status."""
    for line in command.split("\n"):
        lex = shlex.shlex(_expand(line, env), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        try:
            tokens = list(lex)
        except ValueError as exc:
            say(f"/bin/sh: syntax error: {exc}")
            return 2
        parts: list[list[str]] = [[]]
        joins: list[str] = []
        for t in tokens:
            if t in ("&&", ";"):
                joins.append(t)
                parts.append([])
            else:
                parts[-1].append(t)
        status = 0
        for i, words in enumerate(parts):
            if not words or (i and joins[i - 1] == "&&" and status):
                continue
            target, append = "", False
            if len(words) >= 3 and words[-2] in (">", ">>"):
                target, append, words = words[-1], words[-2] == ">>", words[:-2]
            if any(set(w) <= set("&|;<>()") and w for w in words) or words[0] not in ("echo", "exit", "true", "false", ":"):
                say(f"/bin/sh: {words[0]}: not modelled in this lab (provisioners run echo, exit, true and false; "
                    "no pipes, and redirection only after echo)")
                return 127
            status = 0
            if words[0] == "false":
                status = 1
            elif words[0] == "exit":
                return int(words[1]) if len(words) > 1 and words[1].isdigit() else 0
            elif words[0] == "echo":
                text = " ".join(words[2:] if words[1:2] == ["-n"] else words[1:]) + ("" if words[1:2] == ["-n"] else "\n")
                if target:
                    if target != "/dev/null":
                        name = target[2:] if target.startswith("./") else target
                        files[name] = (files.get(name, "") if append else "") + text
                else:
                    say(text.rstrip("\n"))
        if status:
            return status
    return 0


def run(rb, ctx, address: str, files: dict, log: list, when: str = "create") -> None:
    """Run the resource's provisioners of one kind in order; raises ProvisionError unless `on_failure = continue`.

    `ctx()` builds a fresh evaluation context in which `self`, `count` and `each` are bound.
    """
    for blk in rb.provisioners:
        if when_of(blk) != when:
            continue
        kind = blk.labels[0]
        log.append(f"{address}: Provisioning with '{kind}'...")
        try:
            _one(rb, blk, kind, ctx, address, files, log)
        except ProvisionError as exc:
            on_failure = blk.body.attrs.get("on_failure")
            if on_failure is None or _word(on_failure.expr) != "continue":
                raise
            log.append(f"{address} ({kind}): {exc.detail}")


def _one(rb, blk, kind: str, ctx, address: str, files: dict, log: list) -> None:
    c = ctx()
    c.touched_sensitive = False

    def value(attr, default=None):
        if attr is None:
            return default
        v = evaluate(attr.expr, c)
        return default if v is UNKNOWN or v is None else v

    attrs = blk.body.attrs

    def say(text: str) -> None:
        shown = "(output suppressed due to sensitive value in config)" if c.touched_sensitive else text
        log.append(f"{address} ({kind}): {shown}")

    def fail(detail: str) -> ProvisionError:
        return ProvisionError(kind, detail)

    if kind == "local-exec":
        command = str(value(attrs.get("command"), ""))
        if not command:
            raise fail("local-exec provisioner command must be a non-empty string")
        interpreter = value(attrs.get("interpreter"), ["/bin/sh", "-c"])
        if list(interpreter)[:1] not in (["/bin/sh"], ["/bin/bash"], ["sh"], ["bash"]):
            raise fail(f"Error running command '{command}': only the sh and bash interpreters are modelled in this lab")
        if attrs.get("working_dir") is not None and value(attrs.get("working_dir")) not in (".", "./"):
            raise fail("working_dir other than the workspace is not modelled in this lab")
        env = {str(k): convert(v, "string") for k, v in (value(attrs.get("environment"), {}) or {}).items()}
        if value(attrs.get("quiet"), False):
            say("Executing: Suppressed by quiet=true")
        else:
            say("Executing: [" + " ".join(f'"{x}"' for x in [*interpreter, command]) + "]")
        output: list[str] = []

        def echo(text: str) -> None:
            output.append(text)
            say(text)

        status = shell(command, env, files, echo)
        if status:
            shown = "(sensitive value)" if c.touched_sensitive else command
            raise fail(f"Error running command '{shown}': exit status {status}. Output: " + "\n".join(output))
        return

    # remote-exec and file connect over SSH first
    own = next((b for b in blk.body.blocks if b.type == "connection"), None)
    settings: dict = {}
    for source in (rb.connection, own):
        if source is not None:
            settings.update({name: value(a) for name, a in source.body.attrs.items()})
    host = settings.get("host")
    if not host:
        raise fail("host for provisioner cannot be empty")
    user = settings.get("user") or "root"
    say("Connecting to remote host via SSH...")
    say(f"  Host: {host}")
    say(f"  User: {user}")
    say(f"  Password: {'true' if settings.get('password') else 'false'}")
    say(f"  Private key: {'true' if settings.get('private_key') else 'false'}")
    if not (settings.get("password") or settings.get("private_key") or settings.get("agent", True)):
        raise fail("timeout - last error: SSH authentication failed (" + f"{user}@{host}:22): ssh: handshake failed: "
                   "ssh: unable to authenticate, attempted methods [none], no supported methods remain")
    say("Connected!")
    if kind == "file":
        source = value(attrs.get("source"))
        if source is not None:
            name = str(source)[2:] if str(source).startswith("./") else str(source)
            if name not in files and not any(f.startswith(name.rstrip("/") + "/") for f in files):
                raise fail(f"file provisioner error: stat {source}: no such file or directory")
        return
    if attrs.get("script") is not None:
        script = str(value(attrs.get("script"), ""))
        name = script[2:] if script.startswith("./") else script
        if name not in files:
            raise fail(f"remote-exec provisioner error: open {script}: no such file or directory")
        commands = [ln for ln in files[name].split("\n") if ln.strip() and not ln.startswith("#")]
    else:
        commands = [str(x) for x in value(attrs.get("inline"), [])]
    remote: dict = {}   # files written on the remote host stay there, never in the workspace
    for command in commands:
        status = shell(command, {}, remote, say)
        if status:
            raise fail(f"error executing \"/tmp/terraform.sh\": Process exited with status {status}")
