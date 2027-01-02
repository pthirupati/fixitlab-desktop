"""The ordinary Linux chores on a GPU node: looking packages up, installing and removing them, listing units, reading logs.

Everything answers from the node state; no package is fetched and no real log exists. The wrappers only take over the forms
the earlier modules did not have and hand every other command line to the command that was registered before.
"""
from __future__ import annotations

import re
import time

from . import gpu_model as M
from . import host_pkgs
from . import gpu_ops as ops
from . import gpu_shell as sh
from .gpu_fleet import load_fleet
from .gpu_fleet.amd import host as amd_host

def _store(S: dict) -> dict:
    return S.setdefault("hostpkgs", {}).setdefault(S["host"]["name"], {})


def _base() -> tuple:
    """The Ubuntu base plus the packages of the commands this node already answers."""
    have = tuple(name for name, command in (("ipmitool", "ipmitool"), ("nvme-cli", "nvme"), ("ethtool", "ethtool"),
                                            ("pciutils", "lspci"), ("numactl", "numactl"), ("jq", "jq"),
                                            ("vim", "vim"), ("git", "git")) if command in sh.COMMANDS)
    return host_pkgs.BASE + have


class _NodeHost(host_pkgs.Host):
    def __init__(self, S: dict):
        self.S = S

    def put(self, path, content, mode):
        if path not in self.S["fs"]:
            M.put_file(self.S, path, content, "0" + mode[-3:])

    def drop(self, path):
        self.S["fs"].pop(path, None)

    def append(self, path, text):
        log_line(self.S, path, text)

    def unit(self, name, desc, installed):
        if not installed:
            self.S["services"].pop(name, None)
        elif name not in self.S["services"]:
            M.svc_add(self.S, name, active=True, desc=desc)  # Ubuntu enables and starts a service as it installs it


def installed(S: dict) -> list[tuple[str, str]]:
    """(name, version) of the vendor packages the hardware model knows to be installed."""
    node = amd_host.managed(S)
    out = [(k, v) for k, v in S["drv"]["pkgs"].items() if v]
    if node:
        out += [(k, amd_host.RELEASES[v]) for k, v in node["pkgs"].items() if v]
    return sorted(out)


def log_line(S: dict, path: str, line: str) -> None:
    old = (S["fs"].get(path) or {}).get("c", "")
    M.put_file(S, path, (old + line).strip("\n"))


def stamp(S: dict) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(S["clock"]))


def log_pkg(S: dict, verb: str, name: str, version: str) -> None:
    log_line(S, "/var/log/dpkg.log", f"\n{stamp(S)} {verb} {name}:amd64 {version}\n")
    log_line(S, "/var/log/apt/history.log", f"\nStart-Date: {stamp(S)}\nCommandline: apt-get {verb} {name}\nEnd-Date: {stamp(S)}\n")


# ── apt and dpkg ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _shared(S: dict, argv: list[str]) -> sh.R:
    out, code = host_pkgs.run(_store(S), _NodeHost(S), argv, base=_base(), vendor=dict(installed(S)), hostname=S["host"]["name"])
    return sh.ok(out) if code == 0 else sh.fail(out, code)


def _broken(S: dict) -> bool:
    """An interrupted upgrade blocks every package change until it is repaired."""
    node = amd_host.managed(S)
    return bool(S.get("nv_broken") or (node and node.get("broken")))


def _wrap_apt(name: str) -> None:
    orig = sh.COMMANDS[name]

    def run(S, args, stdin, env, _orig=orig, _name=name):
        words = [a for a in args if not a.startswith("-")]
        sub, names = (words[0], words[1:]) if words else ("", [])
        if sub in ("list", "search", "show", "policy"):
            if sub == "list":
                M.note(S, "apt-list")
            return _shared(S, [_name, *args])
        if sub == "upgrade":
            held = S["drv"].get("holds", [])
            return sh.ok("Reading package lists... Done\nCalculating upgrade... Done" +
                         (f"\nThe following packages have been kept back:\n  {' '.join(held)}" if held else "") +
                         "\n0 upgraded, 0 newly installed, 0 to remove.")
        ordinary = [n for n in names if host_pkgs.is_ordinary(n)] if sub in ("install", "remove", "purge") else []
        vendor = [n for n in names if n not in ordinary]
        shared = None
        if ordinary and not _broken(S):
            shared = _shared(S, [_name, sub, *ordinary])
            for n in ordinary:
                if shared.code == 0:
                    M.note(S, f"apt-{'install' if sub == 'install' else 'remove'}", n)
            if not vendor or shared.code:
                return shared
            args = [a for a in args if a not in ordinary]
        before = dict(installed(S))
        res = _orig(S, args, stdin, env)
        after = dict(installed(S))
        for n in sorted(set(before) | set(after)):
            if before.get(n) != after.get(n):
                log_pkg(S, "install" if n in after else "remove", n, after.get(n) or before[n])
        if shared:
            res = sh.R(shared.out + res.out, shared.err + res.err, res.code)
        return res

    sh.COMMANDS[name] = run


for _name in ("apt-get", "apt"):
    _wrap_apt(_name)


_orig_dpkg = sh.COMMANDS["dpkg"]


def c_dpkg(S, args, stdin, env):
    words = [a for a in args if not a.startswith("-")]
    if args[:1] in (["-s"], ["--status"]) and len(args) == 2:
        have = dict(installed(S))
        key = ops.PKGS.get(args[1], (args[1],))[0]
        if key in have:
            return sh.ok(f"Package: {args[1]}\nStatus: install ok installed\nArchitecture: amd64\nVersion: {have[key]}")
        return _shared(S, ["dpkg", *args])
    if args[:1] in (["-L"], ["-S"], ["--listfiles"], ["--search"]):
        return _shared(S, ["dpkg", *args])
    res = _orig_dpkg(S, args, stdin, env)
    if args[:1] in (["-l"], ["--list"]) and res.code == 0:
        rows = [m.groups() for m in (re.match(r"^([a-zA-Z]{2,3})\s+(\S+)\s+(\S+)", line) for line in res.out.splitlines()) if m]
        text = host_pkgs.dpkg_list(_store(S), vendor_rows=rows, patterns=words, base=_base(), hostname=S["host"]["name"])
        return sh.fail(text) if text.startswith("dpkg-query:") else sh.ok(text)
    return res


sh.COMMANDS["dpkg"] = c_dpkg
sh.COMMANDS["dpkg-query"] = lambda S, args, stdin, env: c_dpkg(S, args, stdin, env)

_orig_cache = sh.COMMANDS["apt-cache"]


def c_apt_cache(S, args, stdin, env):
    names = [a for a in args if not a.startswith("-")][1:]
    if names and all(n in ops.PKGS for n in names):
        return _orig_cache(S, args, stdin, env)
    return _shared(S, ["apt-cache", *args])


sh.COMMANDS["apt-cache"] = c_apt_cache


_orig_which = sh.COMMANDS["which"]


def c_which(S, args, stdin, env):
    names = [a for a in args if not a.startswith("-")]
    have, gone = host_pkgs.binaries(_store(S), _base())
    out = [have.get(n) or (f"/usr/bin/{n}" if n in sh.COMMANDS and n not in gone else "") for n in names]
    return sh.R("".join(f"{o}\n" for o in out if o), "", 0 if out and all(out) else 1)


for _name in ("which", "type", "command"):
    sh.COMMANDS[_name] = c_which


def installed_command(S: dict, argv: list[str]) -> sh.R | None:
    """Before the shell looks a command up: a removed package's command is gone, and an installed program is there."""
    name = argv[0].rsplit("/", 1)[-1]
    if "hostpkgs" not in S:
        return None
    _have, gone = host_pkgs.binaries(_store(S), _base())
    if name in gone:
        return sh.fail(f"bash: {argv[0]}: command not found", 127)
    if name in sh.COMMANDS:
        return None
    said = host_pkgs.answer(_store(S), argv, base=_base())
    return None if said is None else (sh.ok(said[0]) if said[1] == 0 else sh.fail(said[0], said[1]))


sh.INSTALLED.append(installed_command)


# ── units ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
_orig_systemctl = sh.COMMANDS["systemctl"]


def c_systemctl(S, args, stdin, env):
    fl, _, pos = sh.flags_and_args(args)
    verb = pos[0] if pos else ""
    if "--failed" in args and not pos:
        verb = "list-units"
    if verb in ("list-units", "list-unit-files"):
        rows = sorted(S["services"].items())
        if verb == "list-unit-files":
            body = [f"{n + '.service':<34}{'enabled' if s['enabled'] else 'disabled'}" for n, s in rows]
            head = f"{'UNIT FILE':<34}STATE"
        else:
            if "--failed" in args or "--state=failed" in args:
                rows = [(n, s) for n, s in rows if s["active"] == "failed"]
            elif "--all" not in args:
                rows = [(n, s) for n, s in rows if s["active"] != "inactive"]
            body = [f"{n + '.service':<34}loaded {s['active']:<9}{s['desc']}" for n, s in rows]
            head = f"{'UNIT':<34}LOAD   ACTIVE   DESCRIPTION"
        M.note(S, "systemctl-list")
        return sh.ok("\n".join([head, *body, f"{len(body)} listed."]))
    return _orig_systemctl(S, args, stdin, env)


sh.COMMANDS["systemctl"] = c_systemctl


# ── logs ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def journal_lines(S: dict) -> list[str]:
    kernel = [f"{ops.hms(S)} {S['host']['name']} kernel: {line}" for line in S["kernlog"]]
    units = [line for name in sorted(S["journal"]) for line in S["journal"][name]]
    return kernel + units


_orig_journalctl = sh.COMMANDS["journalctl"]


def c_journalctl(S, args, stdin, env):
    if any(a in ("-u", "-k") or a.startswith(("-u", "--unit")) for a in args):
        return _orig_journalctl(S, args, stdin, env)
    n = None
    for i, a in enumerate(args):
        if a == "-n" and i + 1 < len(args) and args[i + 1].isdigit():
            n = int(args[i + 1])
    lines = journal_lines(S)
    if "-p" in args and "err" in args:
        lines = [x for x in lines if any(w in x.lower() for w in ("error", "fail", "rejected", "fatal"))]
    if n or any(a in ("-e", "-xe", "-ex", "--pager-end") for a in args):
        lines = lines[-(n or 40):]
    M.note(S, "journal", "all")
    return sh.ok("\n".join(lines) if lines else "-- No entries --")


sh.COMMANDS["journalctl"] = c_journalctl


def _follow_free(name: str) -> None:
    """`tail -f` cannot follow anything here: print the current end of the file and say so."""
    orig = sh.COMMANDS[name]

    def run(S, args, stdin, env, _orig=orig):
        if "-f" not in args and "-F" not in args:
            return _orig(S, args, stdin, env)
        res = _orig(S, [a for a in args if a not in ("-f", "-F")], stdin, env)
        return sh.R(res.out, res.err + "tail: following is not modelled; the current end of the file is shown\n", res.code)

    sh.COMMANDS[name] = run


_follow_free("tail")


def seed_logs(S: dict) -> None:
    """Give a node the ordinary log files, so `cat`/`tail` have something true to show."""
    if "/var/log/dpkg.log" not in S["fs"]:
        lines = "".join(f"{stamp(S)} status installed {n}:amd64 {v}\n" for n, v in installed(S))
        M.put_file(S, "/var/log/dpkg.log", lines or "# empty")
    if "/var/log/syslog" not in S["fs"]:
        M.put_file(S, "/var/log/syslog", "\n".join(journal_lines(S)) or f"{ops.hms(S)} {S['host']['name']} systemd[1]: Started Journal Service.")


_ = load_fleet
