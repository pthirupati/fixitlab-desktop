"""`rpm`, `dnf list/remove/history`, `apt` and `dpkg` over the one package database (pkgsys).

Formats follow the documented output of rpm, dnf, apt and dpkg.  What is not modelled says so and exits non-zero.
"""
from __future__ import annotations

import re
import time
from fnmatch import fnmatchcase

from . import pkgsys
from .lw_core import CmdOut

_ROOT = "This command has to be run with superuser privileges (under the root user on most systems)."
BOOT_PACKAGES = ("bash", "chrony", "coreutils", "dnf", "firewalld", "glibc", "kernel", "rpm", "systemd")


def _fail(text: str, code: int = 1) -> CmdOut:
    return CmdOut(text, code)


def _ok(text: str = "") -> CmdOut:
    return CmdOut(text, 0)


def _match(state, name: str, patterns: list[str]) -> bool:
    shown = pkgsys.display_name(state, name)
    return any(fnmatchcase(shown, p) or fnmatchcase(name, p) for p in patterns)


def _stamp(ts: float | None, fmt: str) -> str:
    return time.strftime(fmt, time.gmtime(ts if ts else 1_767_225_600))


def _all_rows(state) -> list[tuple[str, str]]:
    rows = [(name, nvra) for name, nvra in state.installed_packages.items()]
    rows += [("kernel", f"kernel-{v}") for v in pkgsys._rt(state).get("old_kernels", [])]  # noqa: SLF001
    return sorted(rows, key=lambda r: r[1])


# ── rpm ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _info(state, name: str) -> str:
    spec = pkgsys.spec_of(name)
    version, release, arch = pkgsys.split(state, name)
    summary = spec.summary if spec and spec.summary else f"{name} package"
    size = (spec.size_kb if spec else 512) * 1024
    rows = [("Name", name), ("Version", version), ("Release", release), ("Architecture", arch),
            ("Install Date", _stamp(pkgsys.installed_at(state, name), "%a %d %b %Y %I:%M:%S %p UTC")), ("Group", "Unspecified"),
            ("Size", str(size)), ("License", "GPLv2+"), ("Signature", "RSA/SHA256, Red Hat, Inc."),
            ("Source RPM", f"{name}-{version}-{release}.src.rpm"), ("Vendor", "Red Hat, Inc."), ("URL", "https://www.redhat.com"),
            ("Summary", summary)]
    return "\n".join(f"{k:<12}: {v}" for k, v in rows) + f"\nDescription :\n{summary}."


def _format(state, name: str, nvra: str, fmt: str) -> str:
    version, release, arch = pkgsys.split(state, name)
    spec = pkgsys.spec_of(name)
    values = {"NAME": name, "VERSION": version, "RELEASE": release, "ARCH": arch,
              "SUMMARY": spec.summary if spec else f"{name} package", "SIZE": str((spec.size_kb if spec else 512) * 1024)}

    def sub(m):
        value = values.get(m[2].upper(), "(none)")
        width = m[1]
        return (value.ljust(-int(width)) if width.startswith("-") else value.rjust(int(width))) if width else value

    return re.sub(r"%(-?\d*)\{([A-Za-z]+)\}", sub, fmt.replace("\\n", "\n").replace("\\t", "\t"))


def owner_of(state, path: str) -> str | None:
    full = state.resolve_path(path)
    # /bin and /sbin are links to the /usr directories on this release.
    if re.match(r"/s?bin/", full):
        full = "/usr" + full
    for name in state.installed_packages:
        if any(p == full for p, _k in pkgsys.files_of(state, name)):
            return name
    return None


def _verify(state, names: list[str]) -> list[str]:
    lines = []
    for name in names:
        config = pkgsys.config_of(state, name)
        for path, kind in pkgsys.files_of(state, name):
            if kind == "log":
                continue
            mark = "c" if kind == "config" else "d" if kind == "doc" else " "
            node = state.vfs.get(path)
            if node is None:
                lines.append(f"missing   {mark} {path}")
                continue
            flags = ["."] * 9
            if kind == "config" and node.get("content") != config[path]:
                if len(node.get("content", "")) != len(config[path]):
                    flags[0] = "S"
                flags[2], flags[7] = "5", "T"
            if kind == "bin":
                if str(node.get("mode", "755"))[-3:] != "755":
                    flags[1] = "M"
                if node.get("content") != pkgsys.ELF:
                    flags[0], flags[2], flags[7] = "S", "5", "T"
            if any(f != "." for f in flags):
                lines.append(f"{''.join(flags)}  {mark} {path}")
    return lines


def rpm(shell, p: list[str]):
    state = shell.state
    args = p[1:]
    long_opts = {a for a in args if a.startswith("--")}
    flags = "".join(a[1:] for a in args if a.startswith("-") and not a.startswith("--") and len(a) > 1)
    fmt = None
    words = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--qf", "--queryformat") and i + 1 < len(args):
            fmt = args[i + 1]
            i += 2
            continue
        if not a.startswith("-"):
            words.append(a)
        i += 1
    query = "q" in flags or "--query" in long_opts
    if "--version" in long_opts:
        return _ok(f"RPM version {pkgsys.split(state, 'rpm')[0]}")
    if not query and (flags.startswith(("i", "U", "F")) or long_opts & {"--install", "--upgrade", "--reinstall"}):
        return _rpm_install(shell, words, args)
    if not query and (flags.startswith("e") or "--erase" in long_opts):
        return _rpm_erase(shell, words, "--nodeps" in long_opts)
    if "V" in flags or "--verify" in long_opts:
        if "a" in flags:
            lines = _verify(state, sorted(state.installed_packages))
        else:
            names = []
            for word in words:
                key = owner_of(state, word) if "f" in flags else pkgsys.canon(state, word)
                if key is None:
                    return _fail(f"package {word} is not installed")
                names.append(key)
            lines = _verify(state, names)
        return CmdOut("\n".join(lines), 1 if lines else 0)
    if not query:
        return _fail("rpm: no arguments given" if not args else "rpm: this option is not modelled by this lab terminal")
    if "--last" in long_opts:
        rows = sorted(_all_rows(state), key=lambda r: -(pkgsys.installed_at(state, r[0]) or 0))
        if words:
            rows = [r for r in rows if _match(state, r[0], words)]
        return _ok("\n".join(f"{n:<45} {_stamp(pkgsys.installed_at(state, k), '%a %d %b %Y %I:%M:%S %p UTC')}" for k, n in rows))
    if "a" in flags or "--all" in long_opts:
        rows = [r for r in _all_rows(state) if not words or _match(state, r[0], words)]
        if fmt is not None:
            return _ok("".join(_format(state, k, n, fmt) for k, n in rows).rstrip("\n"))
        return _ok("\n".join(n for _k, n in rows))
    if not words:
        return _fail("rpm: no arguments given for query")
    out, code = [], 0
    for word in words:
        if "f" in flags:
            name = owner_of(state, word)
            if name is None:
                full = state.resolve_path(word)
                out.append(f"file {full} is not owned by any package" if full in state.vfs
                           else f"error: file {full}: No such file or directory")
                code = 1
                continue
        else:
            name = pkgsys.canon(state, word)
            if name is None:
                out.append(f"package {word} is not installed")
                code = 1
                continue
        spec = pkgsys.spec_of(name)
        if "i" in flags or "--info" in long_opts:
            out.append(_info(state, name))
        elif "l" in flags or "--list" in long_opts:
            out.extend(path for path, _k in pkgsys.files_of(state, name))
        elif "c" in flags or "--configfiles" in long_opts:
            out.extend(sorted(pkgsys.config_of(state, name)))
        elif "d" in flags or "--docfiles" in long_opts:
            out.extend(path for path, kind in pkgsys.files_of(state, name) if kind == "doc")
        elif "R" in flags or "--requires" in long_opts:
            out.extend((spec.deps if spec else []) + ["/bin/sh", "rpmlib(CompressedFileNames) <= 3.0.4-1"])
        elif "--provides" in long_opts:
            version, release, arch = pkgsys.split(state, name)
            out.extend([f"{name} = {version}-{release}", f"{name}(x86-64) = {version}-{release}"])
        elif "--scripts" in long_opts or "--changelog" in long_opts:
            out.append("this lab terminal does not model package scripts or change logs")
            code = 1
        elif fmt is not None:
            out.append(_format(state, name, state.installed_packages[name], fmt).rstrip("\n"))
        else:
            out.extend(n for k, n in _all_rows(state) if k == name)
    return CmdOut("\n".join(out), code)


def _rpm_install(shell, words: list[str], args: list[str]):
    state = shell.state
    if state.current_user != "root":
        return _fail("error: can't create transaction lock on /var/lib/rpm/.rpm.lock (Permission denied)")
    if not words:
        return _fail("rpm: no packages given for install")
    from .catalogs import unknown_packages
    from .rhel_os import resolve_package_name

    done = []
    for target in words:
        base = target.rsplit("/", 1)[-1]
        stem = re.sub(r"\.(x86_64|noarch)$", "", base[:-4] if base.endswith(".rpm") else base)
        name = (re.match(r"^(.*?)-\d", stem) or [None, stem])[1]
        if state.read_file(state.resolve_path(target)) is None and "://" not in target and unknown_packages(shell, [name]):
            return _fail(f"error: open of {target} failed: No such file or directory")
        key = resolve_package_name(name)
        if key in state.installed_packages and not ({"--reinstall", "--force", "--replacepkgs"} & set(args)):
            return _fail(f"\tpackage {state.installed_packages[key]} is already installed")
        missing = [d for d in pkgsys._needs(key) if d not in state.installed_packages]  # noqa: SLF001
        if missing and "--nodeps" not in args:
            return _fail("error: Failed dependencies:\n" + "\n".join(
                f"\t{d} is needed by {state.catalog_nvra(key)}" for d in missing))
        saved, state.installed_packages = state.installed_packages, dict(state.installed_packages)
        state.installed_packages.pop(key, None)
        saved[key] = state.catalog_nvra(key)
        state.installed_packages = saved
        pkgsys.materialize(state, key)
        state.register_package_service(key)
        done.append(key)
    pkgsys.record(state, "rpm " + " ".join(args), [("Installed", n, pkgsys.nevra(state, n)) for n in done])
    return _ok("Verifying...                          ################################# [100%]\n"
               "Preparing...                          ################################# [100%]\n"
               "Updating / installing...\n" + "\n".join(
                   f"{i:>4}:{pkgsys.nevra(state, n):<34}################################# [100%]" for i, n in enumerate(done, 1)))


def _rpm_erase(shell, words: list[str], nodeps: bool):
    state = shell.state
    if state.current_user != "root":
        return _fail("error: can't create transaction lock on /var/lib/rpm/.rpm.lock (Permission denied)")
    if not words:
        return _fail("rpm: no packages given for erase")
    keys = []
    for word in words:
        key = pkgsys.canon(state, word)
        if key is None:
            return _fail(f"error: package {word} is not installed")
        keys.append(key)
    if not nodeps:
        needed = [f"\t{dep} is needed by (installed) {state.installed_packages[other]}"
                  for other in sorted(state.installed_packages) if other not in keys
                  for dep in pkgsys._needs(other) if dep in keys]  # noqa: SLF001
        protected = [k for k in keys if k in ("rpm", "glibc", "bash", "systemd")]
        if needed or protected:
            rows = needed or [f"\t{k} is needed by (installed) the running system" for k in protected]
            return _fail("error: Failed dependencies:\n" + "\n".join(rows))
    altered = [("Removed", k, pkgsys.nevra(state, k)) for k in keys]
    warnings: list[str] = []
    for key in keys:
        warnings += pkgsys.remove(state, key)
    pkgsys.record(state, "rpm -e " + " ".join(words), altered)
    return _ok("\n".join(warnings))


# ── dnf ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _repo_of(state, name: str) -> str:
    return "@rhel-9-appstream" if pkgsys.installed_at(state, name) else "@anaconda"


def dnf_list_installed(state, patterns: list[str]):
    rows = []
    for name, nvra in _all_rows(state):
        if patterns and not _match(state, name, patterns):
            continue
        arch = nvra.rsplit(".", 1)[-1] if nvra.rsplit(".", 1)[-1] in ("noarch", "x86_64") else "x86_64"
        body = nvra[len(name) + 1:] if nvra.startswith(name + "-") else nvra
        body = body[:-len(arch) - 1] if body.endswith("." + arch) else body
        rows.append(f"{name + '.' + arch:<39} {body:<32} {_repo_of(state, name)}")
    if patterns and not rows:
        return _fail("Error: No matching Packages to list")
    return _ok("\n".join(["Installed Packages"] + rows))


def dnf_remove(shell, p: list[str], names: list[str], auto_only: bool = False):
    state = shell.state
    if state.current_user != "root":
        return _fail("Error: " + _ROOT)
    asked, absent = [], []
    for name in names:
        key = pkgsys.canon(state, name)
        if key:
            asked.append(key)
        else:
            absent.append(name)
    if auto_only:
        auto = pkgsys._rt(state).get("pkg_deps", [])  # noqa: SLF001
        needed = {d for other in state.installed_packages for d in pkgsys._needs(other)}  # noqa: SLF001
        asked = [n for n in auto if n in state.installed_packages and n not in needed]
    elif not asked:
        return _ok("".join(f"No match for argument: {n}\n" for n in absent) +
                   "No packages marked for removal.\nDependencies resolved.\nNothing to do.\nComplete!")
    if not asked:
        return _ok("Dependencies resolved.\nNothing to do.\nComplete!")
    deps = pkgsys.dependents(state, set(asked))
    unused = pkgsys.unused(state, set(asked) | set(deps))
    every = asked + deps + unused
    from .pkgdata import PROTECTED
    blocked = [n for n in every if n in PROTECTED]
    if blocked:
        return _fail("Error: \n Problem: The operation would result in removing the following protected packages: "
                     + ", ".join(blocked))
    rows = ["=" * 80, f" {'Package':<26} {'Arch':<8} {'Version':<20} {'Repository':<18}", "=" * 80]
    for title, group in (("Removing:", asked), ("Removing dependent packages:", deps), ("Removing unused dependencies:", unused)):
        if group:
            rows.append(title)
            for name in group:
                version, release, arch = pkgsys.split(state, name)
                rows.append(f" {name:<26} {arch:<8} {version + '-' + release:<20} {_repo_of(state, name):<18}")
    noun = "Package" if len(every) == 1 else "Packages"
    table = "Dependencies resolved.\n" + "\n".join(rows + ["", "Transaction Summary", "=" * 80, f"Remove  {len(every)} {noun}", ""])

    def commit() -> str:
        altered = [("Removed", n, pkgsys.nevra(state, n)) for n in every]
        warnings: list[str] = []
        for name in every:
            warnings += pkgsys.remove(state, name)
        pkgsys.record(state, " ".join(p[1:]), altered)
        total = len(every)
        lines = ["Running transaction check", "Transaction check succeeded.", "Running transaction test",
                 "Transaction test succeeded.", "Running transaction", *warnings]
        lines += [f"  Erasing          : {full:<50} {i}/{total}" for i, (_a, _n, full) in enumerate(altered, 1)]
        lines += ["", "Removed:", *[f"  {full}" for _a, _n, full in altered], "", "Complete!"]
        return "\n".join(lines)

    if not shell._assume_yes(p):  # noqa: SLF001
        state.pending_confirm = {"on_confirm": commit, "default": "n", "abort_code": 1, "abort_message": "Operation aborted."}
        return _ok(table + "Is this ok [y/N]: ")
    return _ok(table + "\n" + commit())


def dnf_history(state, words: list[str]):
    rows = pkgsys.history(state)
    if words[:1] == ["info"]:
        wanted = words[1] if len(words) > 1 else "last"
        row = rows[-1] if wanted == "last" and rows else next((r for r in rows if str(r["id"]) == wanted), None)
        if row is None:
            return _fail(f"Error: No transaction ID {wanted} in this history" if wanted not in ("1", "last") else
                         "Transaction ID : 1\nCommand Line   : (system installation)")
        altered = "\n".join(f"    {a.replace('Installed', 'Install').replace('Removed', 'Removed'):<9} {full}" for a, _n, full in row["altered"])
        return _ok(f"Transaction ID : {row['id']}\nBegin time     : {_stamp(row['ts'], '%a %d %b %Y %I:%M:%S %p UTC')}\n"
                   f"User           : root <root>\nReturn-Code    : Success\nCommand Line   : {row['cmd']}\nPackages Altered:\n{altered}")
    if words[:1] == ["userinstalled"]:
        auto = set(pkgsys._rt(state).get("pkg_deps", []))  # noqa: SLF001
        return _ok("Packages installed by user\n" + "\n".join(
            n for k, n in _all_rows(state) if k not in auto and pkgsys.installed_at(state, k)))
    if words and words[0] not in ("list",):
        return _fail(f"dnf history {words[0]}: not modelled by this lab terminal")
    out = ["ID     | Command line             | Date and time    | Action(s)      | Altered", "-" * 80]
    for row in reversed(rows):
        actions = sorted({a.replace("Installed", "Install").replace("Upgraded", "Upgrade") for a, _n, _f in row["altered"]})
        label = actions[0] if len(actions) == 1 else ", ".join(a[0] for a in actions)
        command = row["cmd"] if len(row["cmd"]) <= 24 else row["cmd"][:22] + ".."
        out.append(f"{row['id']:>6} | {command:<24} | {_stamp(row['ts'], '%Y-%m-%d %H:%M')} | {label:<14} | {len(row['altered']):>4}")
    out.append("     1 |                          | 2026-11-02 08:00 | Install        |  412 EE")
    return _ok("\n".join(out))


# ── apt and dpkg ─────────────────────────────────────────────────────────────────────────────────────────────────────────
_APT_TAIL = "0 upgraded, 0 newly installed, {n} to remove and 0 not upgraded."
_APT_HEAD = "Reading package lists... Done\nBuilding dependency tree... Done\nReading state information... Done"


def _known(shell, name: str) -> bool:
    from .catalogs import unknown_packages

    return not unknown_packages(shell, [name])


def _summary(state, name: str) -> str:
    spec = pkgsys.spec_of(name)
    return spec.summary if spec and spec.summary else f"{pkgsys.display_name(state, name)} package"


def _deb_keys(state) -> list[str]:
    return sorted(state.installed_packages, key=lambda n: pkgsys.display_name(state, n))


def apt_remove(shell, names: list[str], verb: str, assume_yes: bool):
    state = shell.state
    if state.current_user != "root":
        return _fail("E: Could not open lock file /var/lib/dpkg/lock-frontend - open (13: Permission denied)\n"
                     "E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), are you root?", 100)
    auto = pkgsys._rt(state).get("pkg_deps", [])  # noqa: SLF001
    needed = {d for other in state.installed_packages for d in pkgsys._needs(other)}  # noqa: SLF001
    rc = pkgsys._rt(state).setdefault("pkg_rc", [])  # noqa: SLF001
    asked, notes, purged_only = [], [], []
    for name in names:
        from .rhel_os import resolve_package_name

        key = pkgsys.canon(state, name)
        if key:
            asked.append(key)
        elif verb == "purge" and resolve_package_name(name) in rc:
            purged_only.append(resolve_package_name(name))
        elif _known(shell, name):
            notes.append(f"Package '{name}' is not installed, so not removed")
        else:
            return _fail(f"{_APT_HEAD}\nE: Unable to locate package {name}", 100)
    if verb == "autoremove":
        asked += [n for n in auto if n in state.installed_packages and n not in needed and n not in asked]
    every = asked + pkgsys.dependents(state, set(asked))
    if not every and not purged_only:
        return _ok("\n".join([_APT_HEAD, *notes, _APT_TAIL.format(n=0)]))
    shown = [pkgsys.display_name(state, n) for n in every + purged_only]
    mark = "*" if verb == "purge" else ""
    left = [pkgsys.display_name(state, n) for n in pkgsys.unused(state, set(every))] if verb != "autoremove" else []
    head = [_APT_HEAD]
    if left:
        head += ["The following packages were automatically installed and are no longer required:", "  " + " ".join(left),
                 "Use 'apt autoremove' to remove them."]
    head += ["The following packages will be REMOVED:", "  " + " ".join(s + mark for s in shown),
             _APT_TAIL.format(n=len(shown))]

    def commit() -> str:
        action = "Purged" if verb == "purge" else "Removed"
        altered = [(action, n, pkgsys.nevra(state, n)) for n in every + purged_only]
        pkgsys.record(state, " ".join([verb, *names]), altered)
        lines = []
        for name in every:
            lines.append(f"Removing {pkgsys.display_name(state, name)} ({pkgsys.deb_version(state, name)}) ...")
        for name in every:
            pkgsys.remove(state, name, mode="purge" if verb == "purge" else "deb")
        if verb == "purge":
            for name in every + purged_only:
                for path in pkgsys.config_of(state, name):
                    state.vfs.pop(path, None)
                if name in rc:
                    rc.remove(name)
                lines.append(f"Purging configuration files for {pkgsys.display_name(state, name)} ...")
        return "\n".join(lines)

    if not assume_yes:
        state.pending_confirm = {"on_confirm": commit, "default": "y", "abort_code": 1, "abort_message": "Abort."}
        return _ok("\n".join(head) + "\nDo you want to continue? [Y/n] ")
    return _ok("\n".join(head) + "\n" + commit())


def apt_list(state, args: list[str]):
    patterns = [a for a in args if not a.startswith("-") and a != "list"]
    only_installed = "--installed" in args or not patterns
    auto = set(pkgsys._rt(state).get("pkg_deps", []))  # noqa: SLF001
    rows = ["Listing... Done"]
    for name in _deb_keys(state):
        if patterns and not _match(state, name, patterns):
            continue
        tag = "installed,automatic" if name in auto else "installed"
        rows.append(f"{pkgsys.display_name(state, name)}/jammy,now {pkgsys.deb_version(state, name)} amd64 [{tag}]")
    if not only_installed and len(rows) == 1:
        from .rhel_os import resolve_package_name
        from .pkgsys import spec_of

        for word in patterns:
            key = resolve_package_name(word)
            if spec_of(key):
                rows.append(f"{pkgsys.display_name(state, key)}/jammy {pkgsys.deb_version(state, key)} amd64")
    return _ok("\n".join(rows))


def apt_show(shell, names: list[str]):
    state = shell.state
    from .rhel_os import resolve_package_name

    out = []
    for name in names:
        key = resolve_package_name(name)
        if not (pkgsys.spec_of(key) or pkgsys.canon(state, name)):
            return _fail(f"N: Unable to locate package {name}\nE: No packages found", 100)
        spec = pkgsys.spec_of(key)
        size = spec.size_kb if spec else 512
        depends = ", ".join(pkgsys.display_name(state, d) for d in (spec.deps if spec else []))
        out.append(f"Package: {pkgsys.display_name(state, key)}\nVersion: {pkgsys.deb_version(state, key)}\nPriority: optional\n"
                   f"Installed-Size: {size * 3} kB\n" + (f"Depends: {depends}\n" if depends else "") +
                   f"Download-Size: {size} kB\nAPT-Sources: http://archive.ubuntu.com/ubuntu jammy/main amd64 Packages\n"
                   f"Description: {_summary(state, key)}")
    return _ok("\n\n".join(out))


def apt_cache(shell, p: list[str]):
    state = shell.state
    words = [a for a in p[1:] if not a.startswith("-")]
    sub, names = (words[0], words[1:]) if words else ("", [])
    from .rhel_os import PACKAGE_CATALOG, resolve_package_name

    if sub == "show" and names:
        return apt_show(shell, names)
    if sub == "policy" and names:
        out = []
        for name in names:
            key = resolve_package_name(name)
            if not (pkgsys.spec_of(key) or pkgsys.canon(state, name)):
                continue
            ver = pkgsys.deb_version(state, key)
            have = pkgsys.canon(state, name)
            rows = [f"{name}:", f"  Installed: {ver if have else '(none)'}", f"  Candidate: {ver}", "  Version table:",
                    f"{' ***' if have else '    '} {ver} 500",
                    "        500 http://archive.ubuntu.com/ubuntu jammy/main amd64 Packages"]
            if have:
                rows.append("        100 /var/lib/dpkg/status")
            out.append("\n".join(rows))
        return _ok("\n".join(out))
    if sub == "search" and names:
        term = names[0].lower()
        return _ok("\n".join(f"{pkgsys.display_name(state, k)} - {s.summary}" for k, s in sorted(PACKAGE_CATALOG.items())
                             if term in pkgsys.display_name(state, k) or term in (s.summary or "").lower()))
    return _fail("apt-cache: this lab terminal models policy, show and search", 100)


def dpkg(shell, p: list[str]):
    state = shell.state
    args = p[1:]
    flag = next((a for a in args if a.startswith("-")), "")
    words = [a for a in args if not a.startswith("-")]
    rc = pkgsys._rt(state).get("pkg_rc", [])  # noqa: SLF001
    query_tool = p[0].endswith("dpkg-query")
    if flag == "--version":
        return _ok("Debian 'dpkg' package management program version 1.21.1 (amd64).")
    if flag in ("-l", "--list"):
        keys = [(n, "ii ") for n in state.installed_packages] + [(n, "rc ") for n in rc]
        if words:
            keys = [(n, s) for n, s in keys if _match(state, n, words)]
            if not keys:
                return _fail(f"dpkg-query: no packages found matching {words[0]}")
        rows = [(s, pkgsys.display_name(state, n), pkgsys.deb_version(state, n), _summary(state, n)) for n, s in keys]
        rows.sort(key=lambda r: r[1])
        w1 = max([14] + [len(r[1]) for r in rows])
        w2 = max([12] + [len(r[2]) for r in rows])
        head = ["Desired=Unknown/Install/Remove/Purge/Hold",
                "| Status=Not/Inst/Conf-files/Unpacked/halF-conf/Half-inst/trig-aWait/Trig-pend",
                "|/ Err?=(none)/Reinst-required (Status,Err: uppercase=bad)",
                f"||/ {'Name':<{w1}} {'Version':<{w2}} Architecture Description",
                f"+++-{'=' * w1}-{'=' * w2}-============-{'=' * 33}"]
        return _ok("\n".join(head + [f"{s} {n:<{w1}} {v:<{w2}} {'amd64':<12} {d}" for s, n, v, d in rows]))
    if flag in ("-s", "--status") and words:
        out, code = [], 0
        for word in words:
            key = pkgsys.canon(state, word)
            if not key:
                out.append(f"dpkg-query: package '{word}' is not installed and no information is available\n"
                           "Use dpkg --info (= dpkg-deb --info) to examine archive files.")
                code = 1
                continue
            spec = pkgsys.spec_of(key)
            depends = ", ".join(pkgsys.display_name(state, d) for d in (spec.deps if spec else []))
            out.append(f"Package: {pkgsys.display_name(state, key)}\nStatus: install ok installed\nPriority: optional\n"
                       f"Installed-Size: {(spec.size_kb if spec else 512) * 3}\nArchitecture: amd64\n"
                       f"Version: {pkgsys.deb_version(state, key)}\n" + (f"Depends: {depends}\n" if depends else "") +
                       f"Description: {_summary(state, key)}")
        return CmdOut("\n\n".join(out), code)
    if flag in ("-L", "--listfiles") and words:
        key = pkgsys.canon(state, words[0])
        if not key:
            return _fail(f"dpkg-query: package '{words[0]}' is not installed\nUse dpkg --contents (= dpkg-deb --contents) to "
                         "list archive files contents.")
        files = [path for path, _k in pkgsys.files_of(state, key)]
        dirs = sorted({"/" + "/".join(f.split("/")[1:i]) for f in files for i in range(2, len(f.split("/")))})
        return _ok("\n".join(["/."] + sorted(set(dirs) | set(files))))
    if flag in ("-S", "--search") and words:
        hits = []
        for name in sorted(state.installed_packages):
            hits += [f"{pkgsys.display_name(state, name)}: {path}" for path, _k in pkgsys.files_of(state, name)
                     if path == words[0] or (not words[0].startswith("/") and words[0] in path)]
        if not hits:
            return _fail(f"dpkg-query: no path found matching pattern {words[0]}")
        return _ok("\n".join(hits))
    if query_tool and flag in ("-W", "--show") or flag == "--get-selections":
        keys = [n for n in _deb_keys(state) if not words or _match(state, n, words)]
        if not keys:
            return _fail(f"dpkg-query: no packages found matching {words[0]}")
        if flag == "--get-selections":
            return _ok("\n".join(f"{pkgsys.display_name(state, n):<47} install" for n in keys))
        return _ok("\n".join(f"{pkgsys.display_name(state, n)}\t{pkgsys.deb_version(state, n)}" for n in keys))
    return CmdOut("dpkg: this lab terminal models -l, -s, -L, -S and --get-selections; use apt to install or remove", 2)
