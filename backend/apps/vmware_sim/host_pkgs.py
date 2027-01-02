"""The shared package database on the Ubuntu hosts of the GPU terminal and the datacenter AI hall.

Ordinary packages go through the same model as the Linux lab terminal (``apps.labs.provisioner.simulation.pkgsys`` and
``pkgcmds``): root is needed, apt and dpkg keep history, files and commands appear and go.  Vendor packages (drivers,
CUDA, ROCm, fabric manager) stay with the hardware models that own them; they are passed in as ``vendor`` rows so that
``apt list``, ``dpkg -l`` and ``dpkg -s`` show one list.  Only a small JSON record is kept on the host.
"""
from __future__ import annotations

from apps.labs.provisioner.simulation import pkgcmds, pkgdata, pkgsys
from apps.labs.provisioner.simulation.rhel_os import PACKAGE_CATALOG, RHELOSState, resolve_package_name

# What an Ubuntu server carries before anyone installs anything.
BASE = (
    "bash", "coreutils", "sudo", "systemd", "glibc", "openssh-server", "openssh-clients", "python3", "python3-pip", "chrony", "curl",
    "bind-utils", "lsof", "tar", "procps-ng", "util-linux", "iproute", "iputils", "which", "grep", "sed", "gawk", "findutils",
    "shadow-utils", "passwd", "kmod", "cronie", "rsyslog",
)
TOOLS = ("apt", "apt-get", "apt-cache", "dpkg", "dpkg-query")
_LOGS = ("/var/log/apt/history.log", "/var/log/dpkg.log")
_LOCK = ("E: Could not open lock file /var/lib/dpkg/lock-frontend - open (13: Permission denied)\n"
         "E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), are you root?")


class Host:
    """How a terminal's own file system and services are reached.  Subclasses say where things live."""

    def put(self, path: str, content: str, mode: str) -> None:
        """Write a file the package ships, unless it is already there."""

    def drop(self, path: str) -> None:
        """Delete a file."""

    def append(self, path: str, text: str) -> None:
        """Add to a log file."""

    def unit(self, name: str, desc: str, installed: bool) -> None:
        """A systemd unit appeared or went."""


def record_of(store: dict) -> dict:
    return store.setdefault("pkgdb", {"added": {}, "removed": [], "rc": [], "deps": [], "hist": [], "removed_bins": []})


class _State(RHELOSState):
    """As much of a guest as the package model touches, rebuilt from the record for one command."""

    def __init__(self, rec: dict, base: tuple, hostname: str, user: str):  # noqa: D107 - deliberately not the full guest
        self.hostname, self.current_user, self.cwd = hostname, user, "/"
        self.vfs, self.services, self.users, self.groups = {}, {}, {}, {}
        self.installed_binaries, self.pending_confirm, self.last_exit_code = {}, None, 0
        self.__dict__["rt"] = {"boot": None, "units": {}, "journal": [], "pkg_hist": rec["hist"], "pkg_rc": rec["rc"],
                               "pkg_deps": rec["deps"], "removed_bins": rec["removed_bins"]}
        self.write_file("/etc/os-release", "ID=ubuntu\n")
        self.installed_packages = {n: self.catalog_nvra(n) for n in base if n not in rec["removed"]}
        self.installed_packages.update(rec["added"])
        for name in self.installed_packages:
            for command, path in pkgsys.binaries_of(self, name):
                self.installed_binaries[command] = path

    def save(self, rec: dict, base: tuple, vendor: set) -> None:
        mine = {n: v for n, v in self.installed_packages.items() if n not in vendor}
        rec["added"] = {n: v for n, v in mine.items() if n not in base}
        rec["removed"] = sorted(n for n in base if n not in mine)
        rt = self.__dict__["rt"]
        rec["hist"], rec["rc"], rec["deps"] = rt.get("pkg_hist", []), rt.get("pkg_rc", []), rt.get("pkg_deps", [])
        rec["removed_bins"] = rt.get("removed_bins", [])


class _Shell:
    """The two RHELShell methods that install through apt, on a host state."""

    def __init__(self, state):
        from apps.labs.provisioner.simulation.rhel_shell import RHELShell

        self.state = state
        self._apt_install = RHELShell._apt_install.__get__(self)
        self._render_apt_transaction = RHELShell._render_apt_transaction.__get__(self)
        self._apt_size = RHELShell._apt_size


def is_ordinary(name: str) -> bool:
    """A package the shared catalog carries, as opposed to one of the vendor stacks the hardware models own."""
    from apps.labs.provisioner.simulation.catalogs import PACKAGES

    low = name.lower()
    if low.endswith(".deb") or "*" in low or low.startswith(("nvidia", "libnvidia", "cuda", "libcudnn", "amdgpu", "rocm", "amd-smi",
                                                              "linux-headers", "datacenter-gpu", "xserver")):
        return False
    return low in PACKAGES or resolve_package_name(low) in PACKAGE_CATALOG


def _vendor_state(rec: dict, base: tuple, hostname: str, user: str, vendor: dict) -> _State:
    state = _State(rec, base, hostname, user)
    state.__dict__["deb_versions"] = dict(vendor)
    for name, version in vendor.items():
        state.installed_packages.setdefault(name, f"{name}-{version}")
    return state


def _table(state, vendor_rows: list[tuple[str, str, str]], patterns: list[str]) -> str:
    """`dpkg -l`: the hardware model's rows (status kept) and the shared ones in one table."""
    mine = {name for _s, name, _v in vendor_rows}
    rows = [(s, name, ver, f"{name} package") for s, name, ver in vendor_rows]
    keys = [(n, "ii") for n in state.installed_packages] + [(n, "rc") for n in state.__dict__["rt"]["pkg_rc"]]
    for name, status in keys:
        shown = pkgsys.display_name(state, name)
        if shown not in mine and name not in state.__dict__.get("deb_versions", {}):
            rows.append((status, shown, pkgsys.deb_version(state, name), pkgcmds._summary(state, name)))  # noqa: SLF001
    if patterns:
        from fnmatch import fnmatchcase

        rows = [r for r in rows if any(fnmatchcase(r[1], p) for p in patterns)]
        if not rows:
            return f"dpkg-query: no packages found matching {patterns[0]}"
    rows.sort(key=lambda r: r[1])
    w1 = max([14] + [len(r[1]) for r in rows])
    w2 = max([12] + [len(r[2]) for r in rows])
    head = ["Desired=Unknown/Install/Remove/Purge/Hold",
            "| Status=Not/Inst/Conf-files/Unpacked/halF-conf/Half-inst/trig-aWait/Trig-pend",
            "|/ Err?=(none)/Reinst-required (Status,Err: uppercase=bad)",
            f"||/ {'Name':<{w1}} {'Version':<{w2}} Architecture Description",
            f"+++-{'=' * w1}-{'=' * w2}-============-{'=' * 33}"]
    return "\n".join(head + [f"{s:<3} {n:<{w1}} {v:<{w2}} {'amd64':<12} {d}" for s, n, v, d in rows])


def dpkg_list(store: dict, *, vendor_rows: list, patterns: list[str], base: tuple = BASE, hostname: str = "host") -> str:
    return _table(_State(record_of(store), base, hostname, "root"), vendor_rows, patterns)


def run(store: dict, host: Host, argv: list[str], *, user: str = "root", base: tuple = BASE, vendor: dict | None = None,
        hostname: str = "host") -> tuple[str, int]:
    """One apt, apt-get, apt-cache, dpkg or dpkg-query command line over the host's database."""
    rec = record_of(store)
    vendor = vendor or {}
    state = _vendor_state(rec, base, hostname, user, vendor)
    before, rc_before = set(state.installed_packages), set(state.__dict__["rt"]["pkg_rc"])
    shell = _Shell(state)
    cmd, args = argv[0], argv[1:]
    words = [a for a in args if not a.startswith("-")]
    sub, names = (words[0], words[1:]) if words else ("", [])
    changed = False
    if cmd in ("dpkg", "dpkg-query"):
        if args[:1] in (["-l"], ["--list"]):
            out, code = _table(state, [("ii", n, v) for n, v in sorted(vendor.items())], words), 0
        else:
            res = pkgcmds.dpkg(shell, argv)
            out, code = str(res), getattr(res, "code", 0)
    elif cmd == "apt-cache" or sub in ("search", "policy", "show"):
        res = pkgcmds.apt_cache(shell, ["apt-cache", *args])
        out, code = str(res), res.code
    elif sub == "list":
        res = pkgcmds.apt_list(state, args)
        out, code = str(res), res.code
    elif sub == "update":
        if user != "root":
            return "E: Could not open lock file /var/lib/apt/lists/lock - open (13: Permission denied)", 100
        out, code = "Hit:1 http://archive.ubuntu.com/ubuntu jammy InRelease\nReading package lists... Done", 0
    elif sub in ("upgrade", "dist-upgrade", "full-upgrade"):
        if user != "root":
            return _LOCK, 100
        out, code = ("Reading package lists... Done\nBuilding dependency tree... Done\nCalculating upgrade... Done\n"
                     "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded."), 0
    elif sub == "install":
        if not names:
            return "E: You must give at least one package to install", 100
        state.last_exit_code = 0
        out = shell._apt_install(names, assume_yes=True)  # noqa: SLF001 - this terminal cannot answer a prompt
        code, changed = state.last_exit_code, True
    elif sub in ("remove", "purge", "autoremove"):
        res = pkgcmds.apt_remove(shell, names, sub, True)
        out, code, changed = str(res), res.code, True
    else:
        return f"E: Invalid operation {sub}", 100
    if changed and code == 0:
        _apply(state, host, before, rc_before, purge=sub == "purge", vendor=set(vendor))
        state.save(rec, base, set(vendor))
    return out, code


def _apply(state, host: Host, before: set, rc_before: set, *, purge: bool, vendor: set) -> None:
    after = set(state.installed_packages)
    for name in sorted(after - before - vendor):
        spec = pkgsys.spec_of(name)
        for path, kind in pkgsys.files_of(state, name):
            if kind != "log":
                node = state.vfs.get(path) or {}
                host.put(path, node.get("content", ""), str(node.get("mode", "644")))
        for unit, desc in (spec.units if spec else []):
            host.unit(pkgsys.unit_name(state, unit), desc, True)
    for name in sorted(before - after - vendor):
        spec = pkgsys.spec_of(name)
        for path, kind in pkgsys.files_of(state, name):
            if kind != "log" and (kind != "config" or purge):
                host.drop(path)
        for unit, _desc in (spec.units if spec else []):
            host.unit(pkgsys.unit_name(state, unit), _desc, False)
    if purge:  # configuration left behind by an earlier remove
        for name in sorted(rc_before - set(state.__dict__["rt"]["pkg_rc"])):
            for path in pkgsys.config_of(state, name):
                host.drop(path)
    for path in _LOGS:
        text = state.read_file(path)
        if text:
            host.append(path, text)


def binaries(store: dict, base: tuple = BASE) -> tuple[dict, list]:
    """(command -> path of everything installed, commands whose package was removed)."""
    rec = record_of(store)
    state = _State(rec, base, "host", "root")
    return state.installed_binaries, [c for c in rec["removed_bins"] if c not in state.installed_binaries]


def answer(store: dict, argv: list[str], *, base: tuple = BASE) -> tuple[str, int] | None:
    """What an installed program the terminal has no model of says; None when no package here provides it."""
    rec = record_of(store)
    state = _State(rec, base, "host", "root")
    cmd = argv[0].rsplit("/", 1)[-1]
    path = state.installed_binaries.get(cmd)
    if not path:
        return None
    for name in state.installed_packages:
        if any(command == cmd for command, _p in pkgsys.binaries_of(state, name)):
            row = pkgdata.VERSIONS.get(cmd)
            if row and len(argv) == 2 and argv[1] in row[1]:
                return row[2].format(v=pkgsys.version(state, name)), 0
            return (f"{cmd}: installed from {pkgsys.display_name(state, name)} {pkgsys.deb_version(state, name)} at {path}; "
                    "running it is not modelled by this lab terminal"), 1
    return None
