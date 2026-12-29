"""The ordinary Linux chores on a GPU node: looking packages up, installing and removing them, listing units, reading logs.

Everything answers from the node state; no package is fetched and no real log exists. The wrappers only take over the forms
the earlier modules did not have and hand every other command line to the command that was registered before.
"""
from __future__ import annotations

import time

from . import gpu_model as M
from . import gpu_ops as ops
from . import gpu_shell as sh
from .gpu_fleet import load_fleet
from .gpu_fleet.amd import host as amd_host

# name -> (version, one-line description). Ordinary Ubuntu tools a GPU operator installs while triaging.
GENERIC = {
    "htop": ("3.0.5-7build2", "interactive processes viewer"),
    "tmux": ("3.2a-4ubuntu0.2", "terminal multiplexer"),
    "jq": ("1.6-2.1ubuntu3", "command-line JSON processor"),
    "nvme-cli": ("1.16-3ubuntu0.3", "NVMe management tool"),
    "sysstat": ("12.5.2-2ubuntu0.2", "system performance tools for Linux"),
    "pciutils": ("1:3.7.0-6", "PCI utilities"),
    "ipmitool": ("1.8.18-11ubuntu2.2", "utility for IPMI control"),
    "iperf3": ("3.9-1+deb11u1ubuntu0.1", "network bandwidth measurement tool"),
    "numactl": ("2.0.14-3ubuntu2", "NUMA scheduling and memory placement tool"),
    "ethtool": ("1:5.16-1ubuntu0.1", "display or change Ethernet device settings"),
}


def extras(S: dict) -> dict:
    return S.setdefault("extra_pkgs", {})


def installed(S: dict) -> list[tuple[str, str]]:
    """(name, version) of every package this model knows to be installed."""
    node = amd_host.managed(S)
    out = [(k, v) for k, v in S["drv"]["pkgs"].items() if v]
    if node:
        out += [(k, amd_host.RELEASES[v]) for k, v in node["pkgs"].items() if v]
    return sorted(out + list(extras(S).items()))


def log_line(S: dict, path: str, line: str) -> None:
    old = (S["fs"].get(path) or {}).get("c", "")
    M.put_file(S, path, (old + line).strip("\n"))


def stamp(S: dict) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(S["clock"]))


def log_pkg(S: dict, verb: str, name: str, version: str) -> None:
    log_line(S, "/var/log/dpkg.log", f"{stamp(S)} {verb} {name}:amd64 {version}\n")
    log_line(S, "/var/log/apt/history.log", f"Start-Date: {stamp(S)}\nCommandline: apt-get {verb} {name}\nEnd-Date: {stamp(S)}\n")


# ── apt and dpkg ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _generic(S: dict, sub: str, names: list[str]) -> sh.R:
    out = ["Reading package lists... Done", "Building dependency tree... Done"]
    for name in names:
        ver = GENERIC[name][0]
        if sub == "install":
            if name in extras(S):
                out.append(f"{name} is already the newest version ({ver}).")
                continue
            extras(S)[name] = ver
            out.append(f"Unpacking {name} ({ver}) ...\nSetting up {name} ({ver}) ...")
        else:
            if not extras(S).pop(name, None):
                out.append(f"Package '{name}' is not installed, so not removed")
                continue
            out.append(f"Removing {name} ({ver}) ...")
        log_pkg(S, sub, name, ver)
        M.note(S, f"apt-{sub}", name)
    return sh.ok("\n".join(out))


def _search(S: dict, pattern: str) -> sh.R:
    have = dict(installed(S))
    pool = {**{k: v for k, v in GENERIC.items()}, **{k: (v[1], f"{v[0]} package") for k, v in ops.PKGS.items()}}
    rows = [f"{n}/jammy {ver}{' [installed]' if n in have else ''}\n  {desc}" for n, (ver, desc) in sorted(pool.items()) if pattern in n or pattern in desc]
    return sh.ok("\n".join(["Sorting... Done", "Full Text Search... Done", *rows]))


def _show(S: dict, name: str) -> sh.R:
    if name in GENERIC:
        ver, desc = GENERIC[name]
    elif name in ops.PKGS:
        ver, desc = ops.PKGS[name][1], f"{ops.PKGS[name][0]} package"
    else:
        return sh.fail(f"N: Unable to locate package {name}\nE: No packages found", 100)
    return sh.ok(f"Package: {name}\nVersion: {ver}\nDescription: {desc}")


def _wrap_apt(name: str) -> None:
    orig = sh.COMMANDS[name]

    def run(S, args, stdin, env, _orig=orig):
        words = [a for a in args if not a.startswith("-")]
        sub, names = (words[0], words[1:]) if words else ("", [])
        if sub == "list" and ("--installed" in args or not names):
            M.note(S, "apt-list")
            return sh.ok("\n".join(["Listing... Done", *[f"{n}/jammy,now {v} amd64 [installed]" for n, v in installed(S)]]))
        if sub == "search" and names:
            return _search(S, names[0])
        if sub == "show" and names:
            return _show(S, names[0])
        if sub == "upgrade":
            held = S["drv"].get("holds", [])
            return sh.ok("Reading package lists... Done\nCalculating upgrade... Done" +
                         (f"\nThe following packages have been kept back:\n  {' '.join(held)}" if held else "") +
                         "\n0 upgraded, 0 newly installed, 0 to remove.")
        if sub in ("install", "remove", "purge") and names and all(n in GENERIC for n in names):
            return _generic(S, "install" if sub == "install" else "remove", names)
        before = dict(installed(S))
        res = _orig(S, args, stdin, env)
        after = dict(installed(S))
        for n in sorted(set(before) | set(after)):
            if before.get(n) != after.get(n):
                log_pkg(S, "install" if n in after else "remove", n, after.get(n) or before[n])
        return res

    sh.COMMANDS[name] = run


for _name in ("apt-get", "apt"):
    _wrap_apt(_name)


_orig_dpkg = sh.COMMANDS["dpkg"]


def c_dpkg(S, args, stdin, env):
    if args[:1] in (["-s"], ["--status"]) and len(args) == 2:
        have = dict(installed(S))
        key = ops.PKGS.get(args[1], (args[1],))[0]
        if key not in have:
            return sh.fail(f"dpkg-query: package '{args[1]}' is not installed and no information is available", 1)
        return sh.ok(f"Package: {args[1]}\nStatus: install ok installed\nArchitecture: amd64\nVersion: {have[key]}")
    res = _orig_dpkg(S, args, stdin, env)
    if "-l" in args and res.code == 0:
        rows = [f"ii  {n:<25} {v}" for n, v in sorted(extras(S).items()) if f" {n} " not in res.out]
        if rows:
            return sh.ok(res.out.rstrip("\n") + "\n" + "\n".join(rows))
    return res


sh.COMMANDS["dpkg"] = c_dpkg


_orig_which = sh.COMMANDS["which"]


def c_which(S, args, stdin, env):
    names = [a for a in args if not a.startswith("-")]
    if names and all(n in GENERIC for n in names):
        out = [f"/usr/bin/{n}" for n in names if n in extras(S)]
        return sh.R("".join(f"{o}\n" for o in out), "", 0 if len(out) == len(names) else 1)
    return _orig_which(S, args, stdin, env)


sh.COMMANDS["which"] = c_which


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
        return sh.R(res.out, res.err + "tail: following is not simulated; the current end of the file is shown\n", res.code)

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
