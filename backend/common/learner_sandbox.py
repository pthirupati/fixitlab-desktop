"""Keep learner code away from the owner's account and the internet (desktop, macOS).

Coding labs and playgrounds run real programs as the signed-in user. Resource
limits alone would let such a program (a pasted snippet, or script injected into
the app's own window) read SSH keys, change documents or send data away. On
macOS the child is therefore started under the system's Seatbelt sandbox:

* no network except this machine (labs may bind/connect on localhost). Seatbelt
  cannot carve one port out of that, so the app's own port is reachable; it is
  protected by the per-launch token, which this profile keeps unreadable;
* no writes outside the temporary folders;
* no reads under /Users or /Volumes, apart from the interpreters and PATH folders;
* no asking another process to act for it: no system services beyond user and
  group lookup (so no LaunchServices, Apple events, preferences, launchd jobs,
  clipboard, keychain, camera, microphone or screen);
* no signalling or inspecting processes outside its own sandbox.

Windows and Linux have no equivalent that is always present, so there learner
code still runs with the user's full file and network access (see SECURITY.md).
"""
from __future__ import annotations

import functools
import logging
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)

_SANDBOX_EXEC = "/usr/bin/sandbox-exec"


def _quote(path: str) -> str:
    return '"' + path.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _subpaths(paths) -> str:
    return " ".join(f"(subpath {_quote(p)})" for p in paths)


def _bundle_or_prefix(executable: str) -> str:
    """The .app holding an executable, else its install prefix (.../bin/node -> ...)."""
    path = Path(executable)
    for parent in path.parents:
        if parent.suffix == ".app":
            return str(parent)
    return str(path.parent.parent if path.parent.name == "bin" else path.parent)


# The only system services learner programs get: user/group names (id, whoami, getpwuid)
# and the system log.
_SERVICES = ("com.apple.system.opendirectoryd.libinfo", "com.apple.system.opendirectoryd.membership",
             "com.apple.system.logger", "com.apple.system.notification_center")


def _user_temp_dir() -> str:
    """The per-user temporary folder macOS tools use when TMPDIR is unset."""
    try:
        return os.confstr("CS_DARWIN_USER_TEMP_DIR") or os.confstr(65537) or ""
    except (OSError, ValueError):
        return ""


def profile(argv: list[str], cwd: str) -> str:
    runtimes = [sys.prefix, sys.base_prefix, sys.exec_prefix, str(Path(sys.executable).parent),
                getattr(sys, "_MEIPASS", ""), _bundle_or_prefix(sys.executable)]
    for program in (argv[0], os.path.realpath(argv[0]), os.environ.get("FIXITLAB_NODE", "")):
        if os.path.isabs(program):
            runtimes.append(_bundle_or_prefix(program))
    # Folders of programs on PATH: learner scripts call them, even ones installed under the home folder.
    runtimes += [p for p in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(p)]
    # Never re-open the whole home folder (or a parent of it) because a runtime sits directly in it.
    home = os.path.realpath(str(Path.home()))
    readable = sorted({r for p in [*runtimes, cwd, tempfile.gettempdir()] if p
                       for r in [os.path.realpath(p)] if r != "/" and not (home + "/").startswith(r + "/")})
    writable = sorted({os.path.realpath(p) for p in (cwd, tempfile.gettempdir(), "/tmp", _user_temp_dir()) if p})
    services = " ".join(f"(global-name {_quote(name)})" for name in _SERVICES)
    rules = [
        "(version 1)",
        "(allow default)",
        "(deny network*)",
        '(allow network-bind network-inbound (local ip "localhost:*"))',
        '(allow network-outbound (remote ip "localhost:*"))',
        "(deny file-write*)",
        f'(allow file-write* {_subpaths(writable)} (literal "/dev/null") (literal "/dev/tty") (regex #"^/dev/fd/"))',
        f'(deny file-read-data (subpath "/Users") (subpath "/Volumes") (subpath {_quote(home)}))',
        f"(allow file-read-data {_subpaths(readable)})",
        # Anything that has another, unsandboxed process do the work.
        "(deny lsopen)",
        "(deny appleevent-send)",
        "(deny user-preference-write)",
        "(deny job-creation)",
        "(deny mach-lookup)",
        f"(allow mach-lookup {services})",
        # Other processes: their environment holds the engine's per-launch token.
        "(deny signal)",
        "(allow signal (target same-sandbox))",
        "(deny process-info*)",
        "(allow process-info* (target same-sandbox))",
        '(deny sysctl-read (sysctl-name-prefix "kern.procargs"))',
    ]
    data_dir = os.environ.get("FIXITLAB_DATA_DIR", "")
    if os.path.isabs(data_dir):
        rules.append(f"(deny file-read-data file-write* {_subpaths([os.path.realpath(data_dir)])})")
    return "\n".join(rules)


@functools.lru_cache(maxsize=1)
def available() -> bool:
    """Whether this process may start sandboxed children (not true if already sandboxed)."""
    if sys.platform != "darwin" or not os.path.exists(_SANDBOX_EXEC):
        return False
    try:
        ok = subprocess.run([_SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"],  # noqa: S603
                            capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if not ok:
        logger.warning("sandbox-exec is unavailable: learner code runs without filesystem/network limits")
    return ok


def wrap(argv: list[str], cwd: str) -> list[str]:
    """argv to start for learner code. Unchanged outside the macOS desktop app."""
    if not (getattr(settings, "LEARNER_CODE_SANDBOX", False) and available()):
        return argv
    return [_SANDBOX_EXEC, "-p", profile(argv, cwd), *argv]
