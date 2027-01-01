"""Keep learner code away from the owner's account and the internet (desktop: macOS and Linux).

Coding labs and playgrounds run real programs as the signed-in user. Resource
limits alone would let such a program (a pasted snippet, or script injected into
the app's own window) read SSH keys, change documents or send data away. On
macOS the child is therefore started under the system's Seatbelt sandbox:

* no network at all, this machine included: programs cannot listen (Seatbelt cannot limit that to the
  loopback interface), so all a localhost connection could reach is other people's services and the app;
* no writes outside the working folder and /tmp; of the user's own temporary folder, where other applications
  keep private files, only the working folder and what ``mktemp`` makes there can be used;
* no reads under /Users or /Volumes, apart from the interpreters and PATH folders;
* no asking another process to act for it: no system services beyond user and
  group lookup (so no LaunchServices, Apple events, preferences, launchd jobs,
  clipboard, keychain, camera, microphone or screen);
* no signalling or inspecting processes outside its own sandbox.

On Linux the child is started under bubblewrap (``bwrap``), if the system has it and it works:

* its own network namespace (only its own loopback), process, IPC and user namespaces;
* a new filesystem holding the system folders, the interpreters and PATH folders read-only, a private /tmp and the
  one working folder; the home folder, /run (so no Docker, D-Bus or display sockets) and the app's data are not in it;
* no terminal of the caller, a fresh kernel session keyring, and everything in it dies with the parent.

Where neither can be used (always on Windows, and on a Linux whose bubblewrap is missing or blocked) programs run
compiled to WebAssembly under wasmtime instead (common/wasm_sandbox.py): no sockets, no processes, one throwaway
folder, capped memory and time. It is never a fall-back to unconfined execution: if that cannot start either, the
program is refused with the reason. SQL is different: see common/sql_guard.py.

``FIXITLAB_LEARNER_ROUTE=wasm`` uses the WebAssembly route even where the system sandbox works (to test it).
"""
from __future__ import annotations

import ctypes
import functools
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings

from common import wasm_sandbox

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


def _runtime_dirs(argv: list[str]) -> list[str]:
    """Folders holding the interpreters in use and the programs on PATH (as given, not resolved)."""
    runtimes = [sys.prefix, sys.base_prefix, sys.exec_prefix, str(Path(sys.executable).parent),
                getattr(sys, "_MEIPASS", ""), _bundle_or_prefix(sys.executable)]
    for program in (argv[0], os.path.realpath(argv[0]), os.environ.get("FIXITLAB_NODE", "")):
        if os.path.isabs(program):
            runtimes.append(_bundle_or_prefix(program))
    # Folders of programs on PATH: learner scripts call them, even ones installed under the home folder.
    runtimes += [p for p in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(p)]
    return [r for r in runtimes if r]


def _holds_home(path: str, home: str) -> bool:
    """Whether opening `path` would open the whole home folder (or everything)."""
    return path == "/" or (home + "/").startswith(path + "/")


def _others_in_tmp(cwd: str, limit: int = 500) -> list[str]:
    """What is already in the shared /tmp: other programs' files.  The learner's program may make its own files there
    (scripts do), but it neither reads nor changes what was there before it started."""
    tmp, mine = os.path.realpath("/tmp"), os.path.realpath(cwd)
    try:
        with os.scandir(tmp) as entries:
            paths = [e.path for _, e in zip(range(limit), entries)]
    except OSError:
        return []
    return sorted(p for p in paths if not (mine + "/").startswith(p + "/"))


def profile(argv: list[str], cwd: str) -> str:
    # Never re-open the whole home folder (or a parent of it) because a runtime sits directly in it.
    home = os.path.realpath(str(Path.home()))
    readable = sorted({r for p in [*_runtime_dirs(argv), cwd] if p
                       for r in [os.path.realpath(p)] if not _holds_home(r, home)})
    writable = sorted({os.path.realpath(p) for p in (cwd, "/tmp")})
    private = sorted({os.path.realpath(p) for p in (tempfile.gettempdir(), _user_temp_dir()) if p} - {"/private/tmp"})
    # What `mktemp` and `mktemp -d` make: BSD mktemp uses the user's temporary folder whatever TMPDIR says.
    scratch = " ".join(f'(regex #"^{re.escape(p)}/tmp\\.")' for p in private)
    services = " ".join(f"(global-name {_quote(name)})" for name in _SERVICES)
    rules = [
        "(version 1)",
        "(allow default)",
        "(deny network*)",
        "(deny file-write*)",
        f'(allow file-write* {_subpaths(writable)} (literal "/dev/null") (literal "/dev/tty") (regex #"^/dev/fd/"))',
        f'(deny file-read-data (subpath "/Users") (subpath "/Volumes") (subpath {_quote(home)}))',
        # Later rules win: the user's temporary folder is closed, then the working folder opened again.
        *([f"(deny file-read-data file-write* {_subpaths(private)})",
           f"(allow file-read-data file-write* {scratch})"] if private else []),
        *([f"(deny file-read-data file-write* {_subpaths(others)})"] if (others := _others_in_tmp(cwd)) else []),
        f"(allow file-read-data {_subpaths(readable)})",
        f"(allow file-write* {_subpaths([os.path.realpath(cwd)])})",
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


# ── Linux: bubblewrap ────────────────────────────────────────────────────────

_SYSTEM_DIRS = ("/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32")
# The only parts of /etc a learner program sees.
_ETC = ("/etc/ld.so.cache", "/etc/ld.so.conf", "/etc/ld.so.conf.d", "/etc/alternatives", "/etc/passwd", "/etc/group",
        "/etc/nsswitch.conf", "/etc/localtime")
# Never opened because a PATH entry points at them: they hold sockets, devices or other processes.
_NEVER_BOUND = ("/dev", "/proc", "/sys", "/run", "/var/run")
_TMP_BYTES = str(512 * 1024 * 1024)
# Extra hardening, used when this bwrap and kernel accept it: (user namespace flags, /tmp size flags).
_HARDENING = ((["--unshare-user", "--disable-userns"], ["--size", _TMP_BYTES]), ([], ["--size", _TMP_BYTES]), ([], []))
_hardening: tuple[list[str], list[str]] = ([], [])


def _bwrap_program() -> str:
    return "/usr/bin/bwrap" if os.path.exists("/usr/bin/bwrap") else (shutil.which("bwrap") or "")


def _inside(path: str, parents) -> bool:
    return any(path == p or path.startswith(p + "/") for p in parents)


def _readable_binds(argv: list[str]) -> list[tuple[str, str]]:
    """(source, destination) pairs for the runtimes that are not already under /usr."""
    home = os.path.realpath(str(Path.home()))
    local = os.path.join(home, ".local")
    wanted: list[str] = []
    for path in _runtime_dirs(argv):
        # ~/.local is the prefix of ~/.local/bin, and also where applications keep private data.
        wanted += [os.path.join(local, "bin"), os.path.join(local, "lib")] if os.path.realpath(path) == local else [path]
    binds = {}
    for path in wanted:
        source = os.path.realpath(path)
        for dest in (os.path.abspath(path), source):
            if (os.path.isdir(source) and not _holds_home(source, home) and not _holds_home(dest, home)
                    and source != "/tmp" and not _inside(source, _NEVER_BOUND)
                    and not _inside(dest, ("/usr", *_SYSTEM_DIRS, *_NEVER_BOUND)) and not _inside(source, ("/usr",))):
                binds[dest] = source
    return [(binds[dest], dest) for dest in sorted(binds)]  # parents before their children


def bwrap_argv(argv: list[str], cwd: str) -> list[str]:
    user_flags, size_flags = _hardening
    out = [_bwrap_program(), "--unshare-all", "--die-with-parent", "--new-session", *user_flags,
           "--ro-bind", "/usr", "/usr"]
    for path in _SYSTEM_DIRS:
        if os.path.islink(path):
            out += ["--symlink", os.readlink(path), path]
        elif os.path.isdir(path):
            out += ["--ro-bind", path, path]
    for path in _ETC:
        out += ["--ro-bind-try", path, path]
    out += ["--proc", "/proc", "--dev", "/dev", *size_flags, "--tmpfs", "/tmp"]
    binds = _readable_binds(argv)
    for source, dest in binds:
        out += ["--ro-bind", source, dest]
    work = os.path.realpath(cwd)
    for dest in dict.fromkeys((work, os.path.abspath(cwd))):
        out += ["--bind", work, dest]
    data_dir = os.environ.get("FIXITLAB_DATA_DIR", "")
    if os.path.isabs(data_dir) and os.path.isdir(data_dir):
        # Only needs covering when one of the folders above contains it.
        for source, dest in [("/usr", "/usr"), *binds]:
            real = os.path.realpath(data_dir)
            if _inside(real, (source,)):
                hidden = dest + real[len(source):]
                out += ["--tmpfs", hidden, "--remount-ro", hidden]
    return [*out, "--remount-ro", "/", "--chdir", os.path.abspath(cwd), "--setenv", "HOME", "/tmp",
            "--unsetenv", "TMPDIR", "--", *argv]


def _probe_bwrap() -> bool:
    """Start this very interpreter inside bwrap: proves namespaces work and the runtime is visible there."""
    global _hardening
    if not _bwrap_program():
        return False
    error = ""
    with tempfile.TemporaryDirectory(prefix="fixitlab_probe_") as cwd:
        for _hardening in _HARDENING:
            try:
                done = subprocess.run(bwrap_argv([sys.executable, "-I", "-B", "-c", "pass"], cwd),  # noqa: S603
                                      capture_output=True, text=True, timeout=30,
                                      env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")})
            except (OSError, subprocess.SubprocessError) as exc:
                error = str(exc)
                continue
            if done.returncode == 0:
                return True
            error = done.stderr.strip()[-500:]
    logger.warning("bubblewrap cannot be used, so learner code is not run: %s", error)
    return False


def _per_sandbox_process_limit() -> bool:
    """Linux 5.14+ counts RLIMIT_NPROC per user namespace; before that it counts every process of the user."""
    try:
        major, minor = (int(x) for x in platform.release().split("-")[0].split(".")[:2])
    except ValueError:
        return False
    return (major, minor) >= (5, 14) and os.path.exists("/usr/bin/prlimit")


_LIBC = ctypes.CDLL(None) if sys.platform == "linux" else None
_SYS_KEYCTL = {"x86_64": 250, "aarch64": 219}.get(platform.machine(), 0)


def new_session_keyring() -> None:
    """Call in the child before exec (Linux): leave the desktop session's keyring behind."""
    if _LIBC is not None and _SYS_KEYCTL:
        _LIBC.syscall(_SYS_KEYCTL, 1, None)  # KEYCTL_JOIN_SESSION_KEYRING, anonymous


# ── common ───────────────────────────────────────────────────────────────────

_REINSTALL = ("The files FixItLab uses to run code safely on this computer are missing or cannot be used, so this cannot "
              "be run or checked here. Reinstalling FixItLab restores them. SQL labs and the SQL playground do work.")

_REFUSALS = {
    "darwin": ("FixItLab only runs your code inside the macOS system sandbox, which is not available on this "
               "computer, so this cannot be run or checked here."),
    "linux": ("FixItLab only runs your code inside a sandbox, and neither the built-in WebAssembly one nor bubblewrap "
              "can be used on this computer, so this cannot be run or checked here. Reinstalling FixItLab restores the "
              "built-in sandbox. You can also install bubblewrap (Debian and Ubuntu: sudo apt install bubblewrap; "
              "Fedora: sudo dnf install bubblewrap; Arch: sudo pacman -S bubblewrap). If it is already installed, this "
              "system blocks unprivileged user namespaces: see the README."),
}
NO_SANDBOX = _REFUSALS.get(sys.platform, _REINSTALL)


class SandboxUnavailable(RuntimeError):
    """Learner code would have run without a sandbox."""


def refusal(kind: str = "") -> str:
    """Why learner code (of one kind: "python", "javascript", "shell") must not be run here, or "" when it may."""
    if not getattr(settings, "LEARNER_CODE_SANDBOX", False):
        return ""
    if not available():
        return NO_SANDBOX
    if kind and portable() and not wasm_sandbox.available(kind):
        return NO_SANDBOX
    return ""


def available() -> bool:
    """Whether this process may start sandboxed children, by the system sandbox or the WebAssembly one."""
    return (not _forced_wasm() and native_available()) or _wasm_usable()


def portable() -> bool:
    """Whether learner programs go to the WebAssembly sandbox."""
    if not getattr(settings, "LEARNER_CODE_SANDBOX", False) or not available():
        return False
    return _wasm_usable() and (_forced_wasm() or not native_available())


def _forced_wasm() -> bool:
    return os.environ.get("FIXITLAB_LEARNER_ROUTE", "") == "wasm"


def _wasm_usable() -> bool:
    return bool(getattr(settings, "LEARNER_CODE_WASM", False)) and wasm_sandbox.available()


def guest_path(cwd: str) -> str:
    """The working folder as the learner's program sees it."""
    return "/work" if portable() else cwd


def time_limit(seconds: int) -> int:
    """Interpreters in WebAssembly start and run more slowly; give them the same amount of work, not of seconds."""
    return seconds * 2 + 4 if portable() else seconds


def native_available() -> bool:
    """Whether the system sandbox can start children here (not true if already sandboxed)."""
    ok = _probe()
    if not ok:  # only success is remembered: a passing failure must not lock coding labs until a restart
        _probe.cache_clear()
    return ok


@functools.lru_cache(maxsize=1)
def _probe() -> bool:
    if sys.platform == "linux":
        return _probe_bwrap()
    if sys.platform != "darwin" or not os.path.exists(_SANDBOX_EXEC):
        return False
    try:
        ok = subprocess.run([_SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"],  # noqa: S603
                            capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if not ok:
        logger.warning("sandbox-exec is unavailable: learner code is not run")
    return ok


def wrap(argv: list[str], cwd: str, max_processes: int = 0, seconds: int = 30) -> list[str]:
    """argv to start for learner code. Unchanged where the settings do not ask for a sandbox
    (the server, which has its own container); raises instead of running unconfined."""
    if not getattr(settings, "LEARNER_CODE_SANDBOX", False):
        return argv
    if not available():
        raise SandboxUnavailable(NO_SANDBOX)
    if portable():
        try:
            return wasm_sandbox.command(argv, cwd, seconds)
        except Exception as exc:  # noqa: BLE001 - whatever went wrong, the program is not started
            logger.warning("WebAssembly sandbox refused a program: %s", exc)
            raise SandboxUnavailable(f"{NO_SANDBOX} ({exc})") from exc
    if sys.platform == "linux":
        if max_processes and _per_sandbox_process_limit():
            argv = ["/usr/bin/prlimit", f"--nproc={max_processes}", "--", *argv]
        return bwrap_argv(argv, cwd)
    # Temporary files go in the working folder: the rest of the user's temporary folder is closed to the program.
    return [_SANDBOX_EXEC, "-p", profile(argv, cwd), "/usr/bin/env", f"TMPDIR={os.path.realpath(cwd)}", *argv]
