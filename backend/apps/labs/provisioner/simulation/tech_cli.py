"""Technology CLIs in the lab terminal that the base RHEL shell does not implement.

Every tool reads and changes this session's state (the shell's filesystem, services and block devices, its Kubernetes cluster,
or the same Commvault / PowerMax session the console shows), accepts the real tool's subcommands and flags that are modelled,
and fails the way the tool fails on anything else. Installed after the lab-specific handlers, so a graded lab that models one of
these commands itself keeps its own version.
"""
from __future__ import annotations

from .lw_core import CmdOut, lx

__all__ = ["CmdOut", "Usage", "flags", "install", "store"]


class Usage(Exception):
    def __init__(self, message: str, code: int = 1):
        super().__init__(message)
        self.message, self.code = message, code


def store(shell, name: str, default):
    """JSON-safe per-session state of one tool; kept in lx(state) so it survives the engine snapshot."""
    box = lx(shell.state).setdefault("tech_cli", {})
    if name not in box:
        box[name] = default() if callable(default) else default
    return box[name]


def flags(args: list[str], values: tuple = (), switches: tuple = (), prog: str = "") -> tuple[dict, list[str]]:
    """Split argv into {flag: value|True} and positionals; a flag that is neither is the tool's "unknown flag" error."""
    opts: dict = {}
    pos: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a.startswith("-") and len(a) > 1:
            name, eq, val = a.partition("=")
            if name in values:
                if not eq:
                    if i + 1 >= len(args):
                        raise Usage(f"Error: flag needs an argument: {name}")
                    i += 1
                    val = args[i]
                opts[name] = val
            elif name in switches:
                opts[name] = val.lower() != "false" if eq else True
            else:
                raise Usage(f"Error: unknown flag: {name}" + (f"\nRun '{prog} --help' for usage." if prog else ""))
        else:
            pos.append(a)
        i += 1
    return opts, pos


def unknown(prog: str, sub: str) -> Usage:
    return Usage(f'Error: unknown command "{sub}" for "{prog}"\nRun \'{prog} --help\' for usage.')


def install(shell) -> None:
    from . import tech_cli_console, tech_cli_files, tech_cli_host, tech_cli_lint, tech_cli_platform, tech_cli_supply, tech_cli_utils
    from .tech_cli_files import OTEL_CONFIG

    table = {**tech_cli_utils.COMMANDS, **tech_cli_supply.COMMANDS, **tech_cli_lint.COMMANDS, **tech_cli_platform.COMMANDS,
             **tech_cli_host.COMMANDS}

    def handler(parts: list[str], line: str):
        words = list(parts)
        while words and words[0] == "sudo":
            words = words[1:]
        if not words:
            return None
        prog = words[0].rsplit("/", 1)[-1]
        if OTEL_CONFIG.rsplit("/", 1)[0] in line:
            tech_cli_files.refresh_otel(shell)
        if prog in ("kubectl", "istioctl", "linkerd"):
            if prog == "istioctl":
                answer = tech_cli_files.mesh_command(shell, line.removeprefix("sudo "))
                if answer is not None:
                    return CmdOut(answer[1], 0 if answer[0] else 1)
            tech_cli_files.seed_mesh(shell)
        fn = table.get(prog)
        if fn is None:
            return None
        try:
            out = fn(shell, words)
        except Usage as exc:
            return CmdOut(exc.message, exc.code)
        if out is None or isinstance(out, CmdOut):
            return out
        return CmdOut(out, 0)

    tech_cli_host.seed(shell)
    tech_cli_files.seed(shell)
    tech_cli_console.install(shell)  # before the general tools: a console-graded lab lints its own project
    shell.register_handler(handler)
