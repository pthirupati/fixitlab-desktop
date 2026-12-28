"""Security advisories in the Linux-lab world: the scan (`dnf updateinfo`) and the remediation (`dnf update`).

A lab seeds `lx(state)["advisories"]` (what the errata feed reports) and `lx(state)["updates"]` (newer non-security
builds).  Installed versions live in `state.installed_packages`, so `rpm -q` agrees with what was patched.  A patched
library stays "stale" in a running service until that service is restarted, and a patched kernel is only running after a
reboot.  Every handler returns None for a lab that seeded nothing, so other labs keep their own `dnf`.
"""
from __future__ import annotations

from . import lw_sys
from .lw_core import CmdOut, fail, lx, ok

_HEADER = "Last metadata expiration check: 0:03:11 ago on Mon 26 Oct 2026 02:05:00 PM UTC."
_VERBS = ("updateinfo", "update", "upgrade", "check-update", "needs-restarting", "list")


def seed(state, advisories: list, updates: dict | None = None) -> None:
    lx(state)["advisories"] = [dict(a) for a in advisories]
    lx(state)["updates"] = dict(updates or {})
    lx(state)["stale"] = {}
    lx(state).pop("kernel_pending", None)


def version_of(nevra: str, pkg: str) -> str:
    return nevra[len(pkg) + 1:]


def pending(state) -> list[dict]:
    """Advisories whose fixed build is not installed yet."""
    have = state.installed_packages
    return [a for a in lx(state).get("advisories", []) if a["pkg"] in have and have[a["pkg"]] != a["fixed"]]


def is_stale(state, unit: str) -> bool:
    """True while `unit` still runs a process that started before its library was patched."""
    old = set(lx(state).get("stale", {}).get(unit, []))
    return bool(old & set(lw_sys.sd(state)["pids"].get(unit, [])))


def on_reboot(state) -> None:
    kernel = lx(state).pop("kernel_pending", None)
    if kernel:
        state.kernel = kernel
        lx(state).pop("grub", None)  # the new kernel is the default entry; a boot list read earlier is out of date
    if "stale" in lx(state):
        lx(state)["stale"] = {}


def _needs_reboot(state) -> bool:
    return bool(lx(state).get("kernel_pending"))


def _severity(a: dict) -> str:
    return f"{a['severity']}/Sec."


def _updateinfo(state, words: list[str], flags: list[str]) -> CmdOut:
    todo = pending(state)
    mode = words[0] if words else "summary"
    wanted = words[1:]
    if wanted:
        todo = [a for a in todo if a["id"] in wanted or a["cve"] in wanted or a["pkg"] in wanted]
    if mode == "summary":
        if not todo:
            return ok(_HEADER)
        rows = [_HEADER, "Updates Information Summary: available", f"    {len(todo)} Security notice(s)"]
        for sev in ("Critical", "Important", "Moderate", "Low"):
            n = sum(1 for a in todo if a["severity"] == sev)
            if n:
                rows.append(f"        {n} {sev} Security notice(s)")
        return ok("\n".join(rows))
    if mode == "list":
        cves = "cves" in wanted or "--with-cve" in flags or "--cve" in flags
        todo = pending(state) if "cves" in wanted else todo
        return ok("\n".join([_HEADER] + [f"{a['cve'] if cves else a['id']:<15} {_severity(a):<15} {a['fixed']}" for a in todo]))
    if mode == "info":
        blocks = [_HEADER]
        for a in todo:
            blocks.append("\n".join([
                "===============================================================================",
                f"  {a['severity']}: {a['title']}",
                "===============================================================================",
                f"  Update ID: {a['id']}", "       Type: security", f"   Severity: {a['severity']}",
                f"       CVEs: {a['cve']}", f"    Package: {a['fixed']}",
                f"Description: {a['title']}." + (" A reboot is needed to run the fixed kernel." if a["pkg"] == "kernel" else "")
                + (f" Restart {a['restart']} to load the fixed library." if a.get("restart") else ""),
            ]))
        return ok("\n".join(blocks))
    return fail(f"dnf updateinfo: unknown mode '{mode}'. Use summary, list or info.", 1)


def _options(args: list[str]) -> tuple[list[str], list[str], dict]:
    """(words, flags, {advisory/cve/exclude: [values]})."""
    words, flags, picked = [], [], {"--advisory": [], "--cve": [], "--exclude": []}
    i = 0
    while i < len(args):
        a = args[i]
        name, sep, value = a.partition("=")
        name = "--exclude" if name == "-x" else "--advisory" if name == "--advisories" else name
        if name in picked and (sep or (i + 1 < len(args) and not args[i + 1].startswith("-") and args[i + 1] not in _VERBS)):
            if not sep:
                i += 1
                value = args[i]
            picked[name] += [v for v in value.split(",") if v]
        elif a.startswith("-"):
            flags.append(a)
        else:
            words.append(a)
        i += 1
    return words, flags, picked


def _update(state, names: list[str], flags: list[str], picked: dict) -> CmdOut:
    if state.current_user != "root":
        return fail("Error: This command has to be run with superuser privileges (under the root user on most systems).", 1)
    chosen: dict[str, str] = {}
    security_only = any(f in flags for f in ("--security", "--secseverity")) or picked["--advisory"] or picked["--cve"]
    for a in pending(state):
        if picked["--advisory"] and a["id"] not in picked["--advisory"]:
            continue
        if picked["--cve"] and a["cve"] not in picked["--cve"]:
            continue
        chosen[a["pkg"]] = a["fixed"]
    if not security_only:
        for pkg, nevra in lx(state).get("updates", {}).items():
            if pkg in state.installed_packages and state.installed_packages[pkg] != nevra:
                chosen[pkg] = nevra
    if names:
        chosen = {p: v for p, v in chosen.items() if p in names}
    chosen = {p: v for p, v in chosen.items() if p not in picked["--exclude"]}
    if not chosen:
        return ok(f"{_HEADER}\nDependencies resolved.\nNothing to do.\nComplete!")
    table = "\n".join(["Upgrading:"] + [f"  {p:<16} x86_64  {version_of(v, p)}" for p, v in sorted(chosen.items())])
    head = f"{_HEADER}\nDependencies resolved.\n{table}\n\nTransaction Summary\nUpgrade  {len(chosen)} Package(s)\n"
    if not any(f in flags for f in ("-y", "--assumeyes")):
        return CmdOut(head + "Is this ok [y/N]: Operation aborted.", 1)
    from apps.itsm.change import blocked
    refusal = blocked(getattr(state, "session_id", None), "patch")
    if refusal:
        return CmdOut(refusal, 1)
    for a in lx(state).get("advisories", []):
        unit = a.get("restart")
        if unit and chosen.get(a["pkg"]) == a["fixed"]:
            lx(state).setdefault("stale", {})[unit] = list(lw_sys.sd(state)["pids"].get(unit, []))
    for pkg, nevra in chosen.items():
        state.installed_packages[pkg] = nevra
        if pkg == "kernel":
            lx(state)["kernel_pending"] = version_of(nevra, "kernel")
    done = "\n".join(f"  {v}" for _p, v in sorted(chosen.items()))
    return ok(f"{head}Upgraded:\n{done}\n\nComplete!")


def _needs_restarting(state, flags: list[str]) -> CmdOut:
    if "-r" in flags or "--reboothint" in flags:
        if _needs_reboot(state):
            return CmdOut("Core libraries or services have been updated since boot-up:\n  * kernel\n\n"
                          "Reboot is required to fully utilize these updates.", 1)
        return ok("No core libraries or services have been updated since boot-up.\nReboot should not be necessary.")
    units = [u for u in sorted(lx(state).get("stale", {})) if is_stale(state, u)]
    if "-s" in flags or "--services" in flags:
        return ok("\n".join(f"{u}.service" for u in units))
    return ok("\n".join(f"{pid} : {u}" for u in units for pid in lw_sys.sd(state)["pids"].get(u, [])))


def cmd_needs_restarting(shell, args: list[str]):
    if not lx(shell.state).get("advisories"):
        return None
    return _needs_restarting(shell.state, args)


def cmd_dnf(shell, args: list[str]):
    state = shell.state
    if not lx(state).get("advisories"):
        return None
    words, flags, picked = _options(args)
    if not words or words[0] not in _VERBS:
        return None
    verb, rest = words[0], words[1:]
    if verb == "updateinfo":
        return _updateinfo(state, rest, flags + (["--cve"] if "--cve" in args else []))
    if verb == "needs-restarting":
        return _needs_restarting(state, flags)
    if verb == "check-update":
        newer = {a["pkg"]: a["fixed"] for a in pending(state)}
        if "--security" not in flags:
            newer.update({p: v for p, v in lx(state).get("updates", {}).items() if state.installed_packages.get(p) != v})
        if not newer:
            return ok(_HEADER)
        return CmdOut("\n".join([_HEADER, ""] + [f"{p + '.x86_64':<26} {version_of(v, p)}" for p, v in sorted(newer.items())]), 100)
    if verb == "list":
        if "installed" not in rest and "--installed" not in flags:
            return None
        names = [w for w in rest if w != "installed"]
        rows = [f"{p + '.x86_64':<26} {version_of(v, p)}" for p, v in sorted(state.installed_packages.items())
                if not names or p in names]
        if names and not rows:
            return fail("Error: No matching Packages to list", 1)
        return ok("\n".join(["Installed Packages"] + rows))
    return _update(state, rest, flags, picked)
