"""apt-get, dpkg, apk and pip where they run inside a container or on a CI runner.

These are not lab guests, and they behave as such: an image ships without package lists until ``apt-get update``, there is
nobody to answer a prompt, installing needs root (apt, apk), and what is installed lives in that container's writable
layer or that job's runner - a new container or job starts without it.  ``store`` is the JSON-safe dict of that layer.
"""
from __future__ import annotations

from apps.labs.provisioner.simulation.catalogs import PACKAGES, PIP, PIP_VERSIONS
from apps.labs.provisioner.simulation.pkgdata import DEB
from apps.labs.provisioner.simulation.rhel_os import PACKAGE_CATALOG, resolve_package_name

PROGRAMS = ("apt", "apt-get", "dpkg", "apk", "pip", "pip3")
# package -> the commands it brings, where that is not just the package's name
BINS = {"netcat-openbsd": ["nc"], "netcat": ["nc"], "procps": ["ps", "top", "free"], "ca-certificates": [], "iputils-ping": ["ping"],
        "dnsutils": ["nslookup", "dig"], "bind-tools": ["nslookup", "dig"], "postgresql-client": ["psql"], "iproute2": ["ip", "ss"],
        "net-tools": ["netstat", "ifconfig"], "vim": ["vim", "vi"]}
_APT_BASE = {"apt": "2.6.1", "base-files": "12.4+deb12u5", "bash": "5.2.15-2+b2", "coreutils": "9.1-1", "dpkg": "1.21.22",
             "libc6": "2.36-9+deb12u4"}
_APK_BASE = {"alpine-baselayout": "3.4.3-r2", "apk-tools": "2.14.4-r0", "busybox": "1.36.1-r15", "musl": "1.2.4_git20230717-r4"}


def known(name: str) -> bool:
    return name in BINS or name in PACKAGES or resolve_package_name(name) in PACKAGE_CATALOG or name in ("bind-tools", "build-base")


def _version(name: str, family: str) -> str:
    canon = resolve_package_name(name)
    if canon in DEB:
        upstream = DEB[canon][1].split(":")[-1].split("-")[0].split("+")[0]
    else:
        spec = PACKAGE_CATALOG.get(canon)
        upstream = spec.version if spec else "1.0"
    return f"{upstream}-r0" if family == "apk" else f"{upstream}-1"


def bins_of(name: str) -> list[str]:
    return BINS.get(name, [name])


def run(store: dict, prog: str, args: list[str], *, root: bool, readonly: bool = False) -> tuple[int, str, list[str], list[str]]:
    """(exit status, output, commands that appeared, commands that went)."""
    words = [a for a in args if not a.startswith("-")]
    sub, names = (words[0], words[1:]) if words else ("", [])
    if prog in ("pip", "pip3"):
        return _pip(store, sub, [a for a in args[1:] if not a.startswith("-")], args, root=root, readonly=readonly)
    have = store.setdefault("apk" if prog == "apk" else "apt", {})
    if prog == "dpkg":
        if args[:1] in (["-l"], ["--list"]):
            rows = sorted({**_APT_BASE, **have}.items())
            return 0, "\n".join([f"||/ {'Name':<24} {'Version':<20} Architecture",
                                 *[f"ii  {n:<24} {v:<20} amd64" for n, v in rows]]), [], []
        if args[:1] in (["-s"], ["--status"]) and len(args) == 2:
            version = {**_APT_BASE, **have}.get(args[1])
            if not version:
                return 1, f"dpkg-query: package '{args[1]}' is not installed and no information is available", [], []
            return 0, f"Package: {args[1]}\nStatus: install ok installed\nVersion: {version}", [], []
        return 2, "dpkg: this terminal models dpkg -l and dpkg -s", [], []
    if prog == "apk":
        return _apk(have, sub, names, root=root, readonly=readonly)
    if sub == "list":
        return 0, "\n".join(["Listing... Done", *[f"{n}/now {v} amd64 [installed]" for n, v in sorted({**_APT_BASE, **have}.items())]]), [], []
    if sub not in ("update", "install", "remove", "purge", "upgrade", "autoremove"):
        return 100, f"E: Invalid operation {sub}", [], []
    if not root:
        what = "/var/lib/apt/lists/lock" if sub == "update" else "/var/lib/dpkg/lock-frontend"
        return 100, f"E: Could not open lock file {what} - open (13: Permission denied)", [], []
    if readonly:
        return 100, "E: Could not open lock file /var/lib/dpkg/lock-frontend - open (30: Read-only file system)", [], []
    if sub == "update":
        store["lists"] = True
        return 0, ("Get:1 http://deb.debian.org/debian bookworm InRelease [151 kB]\nFetched 9032 kB in 2s (4516 kB/s)\n"
                   "Reading package lists... Done"), [], []
    head = "Reading package lists... Done\nBuilding dependency tree... Done"
    if sub in ("upgrade", "autoremove") and not names:
        return 0, f"{head}\n0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.", [], []
    if sub == "install":
        missing = next((n for n in names if n not in have and not (store.get("lists") and known(n))), None)
        if missing:
            return 100, f"{head}\nE: Unable to locate package {missing}", [], []
        new = [n for n in names if n not in have]
        if not new:
            return 0, f"{head}\n" + "\n".join(f"{n} is already the newest version ({have[n]})." for n in names), [], []
        plan = (f"{head}\nThe following NEW packages will be installed:\n  {' '.join(new)}\n"
                f"0 upgraded, {len(new)} newly installed, 0 to remove and 0 not upgraded.")
        if not {"-y", "--yes", "--assume-yes", "-qq"} & set(args):
            return 1, f"{plan}\nDo you want to continue? [Y/n] Abort.", [], []
        for name in new:
            have[name] = _version(name, "apt")
        return 0, plan + "".join(f"\nSetting up {n} ({have[n]}) ..." for n in new), [b for n in new for b in bins_of(n)], []
    gone = [n for n in names if n in have]
    if not gone:
        return 0, f"{head}\n" + "\n".join(f"Package '{n}' is not installed, so not removed" for n in names), [], []
    if not {"-y", "--yes", "--assume-yes", "-qq"} & set(args):
        return 1, f"{head}\nThe following packages will be REMOVED:\n  {' '.join(gone)}\nDo you want to continue? [Y/n] Abort.", [], []
    lines = [f"Removing {n} ({have.pop(n)}) ..." for n in gone]
    return 0, "\n".join([head, *lines]), [], [b for n in gone for b in bins_of(n)]


def _apk(have: dict, sub: str, names: list[str], *, root: bool, readonly: bool) -> tuple[int, str, list[str], list[str]]:
    if sub == "info":
        return 0, "\n".join(sorted({**_APK_BASE, **have})), [], []
    if sub not in ("add", "del", "update", "upgrade"):
        return 1, f"ERROR: apk: '{sub}' is not modelled by this terminal", [], []
    if not root or readonly:
        why = "Permission denied" if not root else "Read-only file system"
        return 99, f"ERROR: Unable to lock database: {why}\nERROR: Failed to open apk database: {why}", [], []
    index = "fetch https://dl-cdn.alpinelinux.org/alpine/v3.19/main/x86_64/APKINDEX.tar.gz"
    total = f"OK: {12 + len(have)} MiB in {len(_APK_BASE) + len(have)} packages"
    if sub in ("update", "upgrade"):
        return 0, f"{index}\n{total}", [], []
    if sub == "add":
        missing = next((n for n in names if not known(n)), None)
        if missing:
            return 1, f"{index}\nERROR: unable to select packages:\n  {missing} (no such package):\n    required by: world[{missing}]", [], []
        new = [n for n in names if n not in have]
        lines = []
        for number, name in enumerate(new, 1):
            have[name] = _version(name, "apk")
            lines.append(f"({number}/{len(new)}) Installing {name} ({have[name]})")
        total = f"OK: {12 + len(have)} MiB in {len(_APK_BASE) + len(have)} packages"
        return 0, "\n".join([index, *lines, total]), [b for n in new for b in bins_of(n)], []
    gone = [n for n in names if n in have]
    lines = [f"({number}/{len(gone)}) Purging {name} ({have.pop(name)})" for number, name in enumerate(gone, 1)]
    return 0, "\n".join([*lines, f"OK: {12 + len(have)} MiB in {len(_APK_BASE) + len(have)} packages"]), [], [b for n in gone for b in bins_of(n)]


def _pip(store: dict, sub: str, names: list[str], args: list[str], *, root: bool, readonly: bool) -> tuple[int, str, list[str], list[str]]:
    have = store.setdefault("pip", {})
    base = {"pip": "24.0", "setuptools": "69.5.1", "wheel": "0.43.0"}
    if sub in ("list", "freeze"):
        rows = sorted((have if sub == "freeze" else {**base, **have}).items())
        if sub == "freeze":
            return 0, "\n".join(f"{n}=={v}" for n, v in rows), [], []
        return 0, "\n".join([f"{'Package':<24} Version", f"{'-' * 24} {'-' * 10}", *[f"{n:<24} {v}" for n, v in rows]]), [], []
    if sub == "show" and names:
        version = {**base, **have}.get(names[0])
        if not version:
            return 1, f"WARNING: Package(s) not found: {names[0]}", [], []
        return 0, f"Name: {names[0]}\nVersion: {version}", [], []
    if sub not in ("install", "uninstall"):
        return 1, f'ERROR: unknown command "{sub}"', [], []
    if readonly:
        return 1, "ERROR: Could not install packages due to an OSError: [Errno 30] Read-only file system", [], []
    if sub == "uninstall":
        lines, gone = [], []
        for name in names:
            version = have.pop(name, None)
            if version is None:
                lines.append(f"WARNING: Skipping {name} as it is not installed.")
            else:
                lines.append(f"Successfully uninstalled {name}-{version}")
                gone.append(name)
        return 0, "\n".join(lines), [], gone
    if "-r" in args:
        return 1, "pip: this terminal installs named packages; requirements files are installed when the image is built", [], []
    wanted = []
    for spec in names:
        name, _, version = spec.partition("==")
        if name not in PIP and name not in PIP_VERSIONS:
            return 1, f"ERROR: No matching distribution found for {spec}", [], []
        wanted.append((name, version or PIP_VERSIONS.get(name, "1.0.0")))
    lines = [] if root else ["Defaulting to user installation because normal site-packages is not writeable"]
    new = [(n, v) for n, v in wanted if have.get(n) != v]
    lines += [f"Requirement already satisfied: {n}" for n, v in wanted if have.get(n) == v]
    have.update(dict(new))
    if new:
        lines.append("Successfully installed " + " ".join(f"{n}-{v}" for n, v in new))
    return 0, "\n".join(lines), [n for n, _v in new], []
