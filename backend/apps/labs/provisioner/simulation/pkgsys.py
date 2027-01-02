"""The package database and everything that has to agree with it.

One install or removal changes, together: the database (`rpm -qa`, `dnf list installed`, `dpkg -l`), the package's files
(`rpm -ql`, `ls`, `rpm -qf`), its commands (`which`, `--version`, `man`), its systemd unit, its service account and the
transaction history (`dnf history`, `/var/log/dnf.rpm.log`, `/var/log/apt/history.log`, `/var/log/dpkg.log`).  Every
install path (dnf, rpm, apt, image manifests, automation) goes through `RHELOSState.install_package`, which calls
`materialize` here; every removal goes through `remove`.  What is kept beyond `installed_packages` lives in
`state.__dict__["rt"]`, which is saved with the session snapshot.
"""
from __future__ import annotations

import time

from . import pkgdata

ELF = "\x7fELF\x02\x01\x01 "
_LIBRARY = ("kernel", "lib", "ca-certificates", "crypto-policies", "selinux-policy", "man-pages", "cloud-init", "glibc")


def _rt(state) -> dict:
    from . import svc_runtime  # imports rhel_os, which imports this module

    return svc_runtime.rt(state)


def is_debian(state) -> bool:
    for line in (state.read_file("/etc/os-release") or "").splitlines():
        if line.startswith("ID="):
            return line[3:].strip().strip('"') in ("ubuntu", "debian")
    return False


def spec_of(name: str):
    from .rhel_os import PACKAGE_CATALOG

    return PACKAGE_CATALOG.get(name)


def canon(state, name: str) -> str | None:
    """The database key for a name as typed (either family's name), or None when it is not installed."""
    from .rhel_os import resolve_package_name

    for key in (name, resolve_package_name(name)):
        if key in state.installed_packages:
            return key
    return None


def split(state, name: str) -> tuple[str, str, str]:
    """(version, release, arch) of an installed (or catalog) package."""
    nvra = state.installed_packages.get(name) or state.catalog_nvra(name)
    body = nvra[len(name) + 1:] if nvra.startswith(name + "-") else nvra
    body, _, arch = body.rpartition(".") if body.rsplit(".", 1)[-1] in ("x86_64", "noarch") else (body, "", "x86_64")
    version, _, release = body.rpartition("-")
    return (version or body), (release if version else "1.el9"), arch


def display_name(state, name: str) -> str:
    return pkgdata.DEB.get(name, (name,))[0] if is_debian(state) else name


def deb_version(state, name: str) -> str:
    given = state.__dict__.get("deb_versions", {}).get(name)  # a vendor package the host's hardware model owns
    if given:
        return given
    if name in pkgdata.DEB:
        return pkgdata.DEB[name][1]
    version, release, _ = split(state, name)
    return f"{version}-{release.replace('.el9', '')}ubuntu1"


def version(state, name: str) -> str:
    """The upstream version a program prints."""
    if is_debian(state):
        return deb_version(state, name).split(":")[-1].split("-")[0].split("+")[0]
    return split(state, name)[0]


def unit_name(state, unit: str) -> str:
    return pkgdata.DEB_UNITS.get(unit, unit) if is_debian(state) else unit


def unit_dir(state) -> str:
    return "/lib/systemd/system" if is_debian(state) else "/usr/lib/systemd/system"


# ── files ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def binaries_of(state, name: str) -> list[tuple[str, str]]:
    """(command, path) the package ships."""
    spec = spec_of(name)
    pairs = list(spec.binaries) if spec else []
    pairs += [(p.rsplit("/", 1)[-1], p) for p in pkgdata.CORE_BINARIES.get(name, [])]
    if not pairs and not spec and not name.startswith(_LIBRARY) and not name.endswith(("-devel", "-libs", "-common", "-headers")):
        pairs = [(name, f"/usr/bin/{name}")]
    if is_debian(state):
        pairs = [(p.rsplit("/", 1)[-1], p) for p in (pkgdata.DEB_BINARIES.get(path, path) for _c, path in pairs)]
    return pairs


def config_of(state, name: str) -> dict[str, str]:
    if is_debian(state) and name in pkgdata.DEB_CONFIG:
        return pkgdata.DEB_CONFIG[name]
    spec = spec_of(name)
    return dict(spec.config_files) if spec else {}


def files_of(state, name: str) -> list[tuple[str, str]]:
    """(path, kind) of everything the package puts on disk: bin, unit, config, log, doc."""
    spec = spec_of(name)
    shown = display_name(state, name)
    out: dict[str, str] = {}
    for command, path in binaries_of(state, name):
        out[path] = "bin"
        section = 8 if "/sbin/" in path else 1
        if name not in pkgdata.CORE_BINARIES and command == shown.split("-")[0]:
            out[f"/usr/share/man/man{section}/{command}.{section}.gz"] = "doc"
    for unit, _desc in (spec.units if spec else []):
        out[f"{unit_dir(state)}/{unit_name(state, unit)}.service"] = "unit"
    for path in config_of(state, name):
        out[path] = "config"
    for path in (spec.log_files if spec else []):
        out[path] = "log"
    if is_debian(state):
        out[f"/usr/share/doc/{shown}/copyright"] = "doc"
        out[f"/usr/share/doc/{shown}/changelog.Debian.gz"] = "doc"
    else:
        out[f"/usr/share/doc/{name}/README"] = "doc"
        out[f"/usr/share/licenses/{name}/LICENSE"] = "doc"
    return sorted(out.items())


def unit_text(state, name: str, unit: str, desc: str) -> str:
    binaries = binaries_of(state, name)
    exe = next((p for c, p in binaries if c in (unit, unit + "d", name)), binaries[0][1] if binaries else f"/usr/sbin/{unit}")
    return (f"[Unit]\nDescription={desc}\nAfter=network.target\n\n[Service]\nType=simple\nExecStart={exe}\n\n"
            "[Install]\nWantedBy=multi-user.target\n")


def _put(state, path: str, content: str, mode: str = "644", **extra) -> None:
    if path in state.vfs:
        return
    parts = path.split("/")[1:-1]
    for depth in range(1, len(parts) + 1):
        parent = "/" + "/".join(parts[:depth])
        if parent not in state.vfs:
            state._mkdir(parent)  # noqa: SLF001
    state.write_file(path, content)
    state.vfs[path]["mode"] = mode
    state.vfs[path].update(extra)


def _add_account(state, name: str) -> None:
    table = pkgdata.DEB_USERS if is_debian(state) and name in pkgdata.DEB_USERS else pkgdata.USERS
    row = table.get(name)
    if not row:
        return
    user, uid, home, shell, gecos = row
    if user in state.users:
        return
    from .rhel_os import SimUser

    state.users[user] = SimUser(user, uid, uid, home, shell, gecos)
    state.groups.setdefault(user, [uid])
    for path, line in (("/etc/passwd", f"{user}:x:{uid}:{uid}:{gecos}:{home}:{shell}"), ("/etc/group", f"{user}:x:{uid}:"),
                       ("/etc/shadow", f"{user}:!!:19000::::::")):
        text = state.read_file(path)
        if text is not None and not any(row_.startswith(user + ":") for row_ in text.splitlines()):
            state.write_file(path, text.rstrip("\n") + ("\n" if text else "") + line + "\n")


def _removed(state) -> list:
    return _rt(state).setdefault("removed_bins", [])


def materialize(state, name: str, *, preinstalled: bool = False) -> None:
    """Put the package's files, commands and account in place.  Files that already exist are left as they are."""
    spec = spec_of(name)
    desc = dict((u, d) for u, d in (spec.units if spec else []))
    units = {f"{unit_dir(state)}/{unit_name(state, u)}.service": (u, d) for u, d in desc.items()}
    for path, kind in files_of(state, name):
        command = path.rsplit("/", 1)[-1]
        if kind == "bin":
            _put(state, path, ELF, "755", pkg_bin=command)
        elif kind == "unit":
            unit, text = units[path]
            _put(state, path, unit_text(state, name, unit, text), pkg_unit=True)
        elif kind == "config":
            _put(state, path, config_of(state, name)[path])
        else:
            _put(state, path, "")
    for command, path in binaries_of(state, name):
        state.installed_binaries[command] = path
        if not preinstalled and command in _removed(state):
            _removed(state).remove(command)
    if not preinstalled and name in _rt(state).get("pkg_rc", []):
        _rt(state)["pkg_rc"].remove(name)
    _add_account(state, name)
    for unit in desc:
        real = unit_name(state, unit)
        svc = state.services.get(real)
        path = f"{unit_dir(state)}/{real}.service"
        if svc is not None and (state.vfs.get(path) or {}).get("pkg_unit"):
            svc.unit_file = state.read_file(path)


def installed_as_dependency(state, names: list[str], requested: list[str]) -> None:
    from .rhel_os import resolve_package_name

    auto = _rt(state).setdefault("pkg_deps", [])
    wanted = {resolve_package_name(n) for n in requested}
    auto[:] = sorted((set(auto) | set(names)) - wanted)


# ── removal ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _needs(name: str) -> list[str]:
    spec = spec_of(name)
    return list(spec.deps) if spec else []


def dependents(state, names: set[str]) -> list[str]:
    """Installed packages that require (directly or not) one of `names`."""
    gone, more = set(names), True
    while more:
        more = False
        for pkg in state.installed_packages:
            if pkg not in gone and gone & set(_needs(pkg)):
                gone.add(pkg)
                more = True
    return sorted(gone - set(names))


def unused(state, removing: set[str]) -> list[str]:
    """Dependencies of `removing` that were installed only for them and that nothing else needs."""
    auto = set(_rt(state).get("pkg_deps", []))
    gone, more = set(removing), True
    while more:
        more = False
        for pkg in list(gone):
            for dep in _needs(pkg):
                if dep in gone or dep not in auto or dep not in state.installed_packages:
                    continue
                if any(dep in _needs(other) for other in state.installed_packages if other not in gone):
                    continue
                gone.add(dep)
                more = True
    return sorted(gone - set(removing))


def changed_config(state, name: str) -> list[str]:
    return [p for p, text in config_of(state, name).items() if state.read_file(p) is not None and state.read_file(p) != text]


def remove(state, name: str, *, mode: str = "rpm") -> list[str]:
    """Take one package off the machine.  mode: "rpm" (changed config kept as .rpmsave), "deb" (config files stay),
    "purge" (config goes too).  Returns the warnings a package manager prints."""
    warnings: list[str] = []
    spec = spec_of(name)
    files = files_of(state, name)
    changed = set(changed_config(state, name))
    for path, kind in files:
        if path not in state.vfs:
            continue
        if kind == "config":
            if mode == "deb":
                continue
            if mode == "rpm" and path in changed:
                state.vfs[path + ".rpmsave"] = state.vfs.pop(path)
                warnings.append(f"warning: {path} saved as {path}.rpmsave")
                continue
        elif kind == "log":
            continue
        state.vfs.pop(path, None)
    if mode == "deb" and config_of(state, name):
        _rt(state).setdefault("pkg_rc", []).append(name)
    for command, _path in binaries_of(state, name):
        state.installed_binaries.pop(command, None)
        if command not in _removed(state):
            _removed(state).append(command)
    for unit, _desc in (spec.units if spec else []):
        state.services.pop(unit_name(state, unit), None)
        state.services.pop(unit, None)
    state.installed_packages.pop(name, None)
    auto = _rt(state).get("pkg_deps", [])
    if name in auto:
        auto.remove(name)
    return warnings


# ── history and logs ─────────────────────────────────────────────────────────────────────────────────────────────────────
def history(state) -> list[dict]:
    return _rt(state).setdefault("pkg_hist", [])


def nevra(state, name: str) -> str:
    return state.installed_packages.get(name) or state.catalog_nvra(name)


def _append(state, path: str, text: str) -> None:
    current = state.read_file(path)
    if current is None:
        _put(state, path, "")
        current = ""
    if len(current) < 200_000:
        state.write_file(path, current + text)


def record(state, command: str, altered: list[tuple[str, str, str]]) -> None:
    """One transaction: altered is [(action, package, name-version-release.arch)]."""
    if not altered:
        return
    now = time.time()
    rows = history(state)
    rows.append({"id": len(rows) + 2, "cmd": command, "ts": now, "altered": [list(a) for a in altered]})
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S+0000", time.gmtime(now))
    if is_debian(state):
        when = time.strftime("%Y-%m-%d  %H:%M:%S", time.gmtime(now))
        short = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(now))
        by_action: dict[str, list[str]] = {}
        for action, name, _full in altered:
            shown, ver = display_name(state, name), deb_version(state, name)
            by_action.setdefault(action, []).append(f"{shown}:amd64 ({ver})")
            verb = {"Removed": "remove", "Purged": "purge", "Upgraded": "upgrade"}.get(action, "install")
            _append(state, "/var/log/dpkg.log", f"{short} {verb} {shown}:amd64 {ver}\n")
        body = "".join(f"{a.replace('Installed', 'Install').replace('Removed', 'Remove').replace('Purged', 'Purge')}: "
                       f"{', '.join(v)}\n" for a, v in by_action.items())
        _append(state, "/var/log/apt/history.log", f"\nStart-Date: {when}\nCommandline: apt {command}\n{body}End-Date: {when}\n")
    else:
        _append(state, "/var/log/dnf.rpm.log", "".join(f"{stamp} SUBDEBUG {a}: {full}\n" for a, _n, full in altered))
    from . import svc_runtime

    svc_runtime.note(state, "dnf", "apt" if is_debian(state) else "dnf",
                     "; ".join(f"{a}: {display_name(state, n)}" for a, n, _f in altered))


def installed_at(state, name: str) -> float | None:
    for row in reversed(history(state)):
        if any(n == name and a in ("Installed", "Reinstall", "Upgraded") for a, n, _f in row["altered"]):
            return row["ts"]
    return None


def adopt(state, names) -> None:
    """Packages that are on the image before anyone installs anything: in the database, with their files."""
    for name in names:
        if name not in state.installed_packages:
            state.installed_packages[name] = state.catalog_nvra(name)
        materialize(state, name, preinstalled=True)
