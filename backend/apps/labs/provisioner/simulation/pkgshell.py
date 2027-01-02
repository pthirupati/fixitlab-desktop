"""What the terminal does with a command because of which packages are installed."""
from __future__ import annotations

from . import pkgdata, pkgsys
from .lw_core import CmdOut

_RPM_TOOLS = ("rpm", "dnf", "yum", "microdnf")
_DEB_TOOLS = ("apt", "apt-get", "apt-cache", "apt-mark", "dpkg", "dpkg-query")


def _missing(cmd: str) -> CmdOut:
    return CmdOut(f"bash: {cmd}: command not found", 127)


def intercept(shell, line: str) -> CmdOut | None:
    """Before a command runs: the other family's package tools and removed commands are not there, and an installed
    program answers its version flag.  None lets the command run as usual."""
    words = line.split()
    if not words or "=" in words[0]:
        return None
    cmd = words[0].rsplit("/", 1)[-1]
    state = shell.state
    if cmd in _RPM_TOOLS + _DEB_TOOLS:
        debian = pkgsys.is_debian(state)
        if (cmd in _RPM_TOOLS and debian) or (cmd in _DEB_TOOLS and not debian):
            return _missing(words[0])
    removed = (state.__dict__.get("rt") or {}).get("removed_bins", ())
    if cmd in removed and cmd not in state.installed_binaries:
        return _missing(words[0])
    row = pkgdata.VERSIONS.get(cmd)
    if row and len(words) == 2 and words[1] in row[1] and cmd in state.installed_binaries:
        name = pkgsys.canon(state, row[0])
        if name:
            return CmdOut(row[2].format(v=pkgsys.version(state, name)), 0)
    return None


def installed_tool(shell, parts: list[str]) -> CmdOut | None:
    """A command the terminal has no handler for: when something installed it, say what is there rather than
    "command not found"."""
    cmd = parts[0]
    state = shell.state
    path = state.installed_binaries.get(cmd)
    if not path:
        return None
    if cmd in ("node", "npm", "npx"):
        from .npm_cli import run

        return run(shell, parts)
    for name in state.installed_packages:
        if any(command == cmd for command, _p in pkgsys.binaries_of(state, name)):
            return CmdOut(f"{cmd}: installed from {pkgsys.nevra(state, name)} at {path}; running it is not modelled by "
                          "this lab terminal", 1)
    return CmdOut(f"{cmd}: installed at {path}; running it is not modelled by this lab terminal", 1)
