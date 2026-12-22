"""dnf repositories / GPG keys and LVM for the Linux-lab world."""
from __future__ import annotations

import hashlib
import math
import re
from typing import Optional

from .lw_core import CmdOut, UsageErr, ap, children, fail, lx, node, ok, parse_opts

# --------------------------------------------------------------------------- repositories
REPO_DIR = "/etc/yum.repos.d"


def parse_repo_file(text: str) -> list[dict]:
    repos: list[dict] = []
    cur = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        m = re.fullmatch(r"\[([^\]]+)\]", line)
        if m:
            cur = {"id": m.group(1), "name": m.group(1), "enabled": "1", "gpgcheck": "1", "baseurl": "", "gpgkey": ""}
            repos.append(cur)
            continue
        if cur is not None and "=" in line:
            k, _, v = line.partition("=")
            cur[k.strip()] = v.strip()
    return repos


def all_repos(state) -> list[dict]:
    out = []
    for nm in children(state, REPO_DIR):
        if nm.endswith(".repo"):
            for r in parse_repo_file(state.read_file(f"{REPO_DIR}/{nm}") or ""):
                r["file"] = f"{REPO_DIR}/{nm}"
                out.append(r)
    return out


def _subst(url: str) -> str:
    return url.replace("$releasever", "9").replace("${releasever}", "9").replace("$basearch", "x86_64").rstrip("/")


def _mirror(state, url: str) -> Optional[dict]:
    for k, v in lx(state).get("mirrors", {}).items():
        if _subst(k) == _subst(url):
            return v
    return None


def repo_errors(state) -> list[tuple[str, str]]:
    """[(repo id, error text)] for enabled repos whose metadata cannot be fetched."""
    errs = []
    for r in all_repos(state):
        if r.get("enabled", "1") != "1":
            continue
        bu = r.get("baseurl") or ""
        if not bu:
            errs.append((r["id"], f"Cannot prepare internal mirrorlist: No URLs in mirrorlist"))
            continue
        if _mirror(state, bu) is None:
            host = re.sub(r"^https?://", "", bu).split("/")[0]
            errs.append((r["id"], f"Status code: 404 for {_subst(bu)}/repodata/repomd.xml (IP: 10.20.0.40)"))
    return errs


def _rpmkeys(state) -> list[dict]:
    return lx(state).setdefault("rpmkeys", [])


def key_fingerprint(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:8]


def _key_problem(state, repo: dict) -> Optional[str]:
    if repo.get("gpgcheck", "1") != "1":
        return None
    keyspec = repo.get("gpgkey", "")
    if not keyspec:
        return f"Error: GPG check FAILED" if False else None
    for url in keyspec.split():
        if url.startswith("file://"):
            path = url[7:]
            text = state.read_file(path)
            if text is None:
                return (f"Curl error (37): Couldn't read a file:// file for {url} [Couldn't open file {path}]")
            if "BEGIN PGP PUBLIC KEY BLOCK" not in text:
                return f"Key import failed (code 2). Failing package is: {repo['id']}\n GPG Keys are configured as: {url}"
    return None


def _import_key_text(state, repo: dict) -> Optional[str]:
    for url in repo.get("gpgkey", "").split():
        if url.startswith("file://"):
            text = state.read_file(url[7:])
            if text:
                return text
    return None


def cmd_dnf(shell, args: list[str]):
    state = shell.state
    if "mirrors" not in lx(state):
        return None
    flags = [a for a in args if a.startswith("-")]
    words = [a for a in args if not a.startswith("-")]
    if not words:
        return None
    sub = words[0]
    needs_repo = {"install", "makecache", "repolist", "update", "upgrade", "info", "search", "check-update", "list", "provides",
                  "reinstall", "downgrade", "groupinstall", "module"}
    if sub == "config-manager":
        return _config_manager(state, args[args.index("config-manager") + 1:])
    if sub == "clean":
        return ok("0 files removed" if "all" not in words else "27 files removed")
    if sub not in needs_repo:
        return None
    errs = repo_errors(state)
    if sub == "repolist":
        mode = words[1] if len(words) > 1 else "enabled"
        rows = []
        broken = {i for i, _e in errs}
        lines = []
        if errs:
            for rid, e in errs:
                lines.append(f"Errors during downloading metadata for repository '{rid}':\n  - {e}\n"
                             f"  - Cannot download repodata/repomd.xml: Cannot download repodata/repomd.xml: All mirrors were tried")
            lines.append(f"Error: Failed to download metadata for repo '{errs[0][0]}': Cannot download repomd.xml: Cannot download "
                         f"repodata/repomd.xml: All mirrors were tried")
            return CmdOut("\n".join(lines), 1)
        for r in all_repos(state):
            if mode == "all" or r.get("enabled", "1") == "1":
                rows.append((r["id"], r.get("name", r["id"]), "enabled" if r.get("enabled", "1") == "1" else "disabled"))
        head = "repo id".ljust(max([7] + [len(r[0]) for r in rows])) + "   repo name" + ("    status" if mode == "all" else "")
        w = max([7] + [len(r[0]) for r in rows])
        lines = [head] + [f"{rid.ljust(w)}   {nm}" + (f"    {st}" if mode == "all" else "") for rid, nm, st in rows]
        return ok("\n".join(lines))
    if errs:
        lines = []
        for rid, e in errs:
            lines.append(f"Errors during downloading metadata for repository '{rid}':\n  - {e}")
        lines.append(f"Error: Failed to download metadata for repo '{errs[0][0]}': Cannot download repomd.xml: Cannot download "
                     f"repodata/repomd.xml: All mirrors were tried")
        return CmdOut("\n".join(lines), 1)
    if sub == "makecache":
        return ok("Metadata cache created.")
    msgs: list[str] = []
    if sub in ("install", "reinstall", "update", "upgrade", "groupinstall") and "--nogpgcheck" not in flags:
        for r in all_repos(state):
            if r.get("enabled", "1") != "1" or r.get("gpgcheck", "1") != "1":
                continue
            if sub in ("install", "reinstall"):
                wanted = {w for w in words[1:]}
                mir = _mirror(state, r.get("baseurl", ""))
                if mir is None or not (wanted & set(mir.get("packages", []))):
                    continue  # nothing is taken from this repo, so its key is not needed
            mir_ = _mirror(state, r.get("baseurl", ""))
            kfp = (mir_ or {}).get("key_fp")
            if kfp and kfp in {k["fp"] for k in _rpmkeys(state)}:
                continue  # the repo's signing key is already trusted; nothing to fetch
            problem = _key_problem(state, r)
            if problem:
                return CmdOut(problem if problem.startswith(("Curl", "Key")) else problem, 1)
            text = _import_key_text(state, r)
            if text:
                fp = key_fingerprint(text)
                if fp not in {k["fp"] for k in _rpmkeys(state)}:
                    if not any(f in ("-y", "--assumeyes") for f in flags):
                        return CmdOut(f"Importing GPG key 0x{fp.upper()}:\n Userid     : \"{r['id']} signing key\"\n From       : {r.get('gpgkey', '')}\n"
                                      f"Is this ok [y/N]: Operation aborted.", 1)
                    msgs.append(f"Importing GPG key 0x{fp.upper()}:\n Userid     : \"{r['id']} signing key\"\n From       : {r.get('gpgkey', '')}\nKey imported successfully")
                    _rpmkeys(state).append({"fp": fp, "path": r.get("gpgkey", "")})
    if sub == "install":
        # a package only offered by a mirror that is not enabled -> no match
        names = [w for w in words[1:]]
        offered = set()
        for r in all_repos(state):
            if r.get("enabled", "1") == "1":
                mir = _mirror(state, r.get("baseurl", ""))
                if mir:
                    offered |= set(mir.get("packages", []))
        for nm in names:
            if nm in lx(state).get("mirror_only_pkgs", []) and nm not in offered:
                return CmdOut(f"Updating Subscription Management repositories.\nLast metadata expiration check: 0:03:11 ago on Mon 26 Oct 2026 02:05:00 PM UTC.\nNo match for argument: {nm}\nError: Unable to find a match: {nm}", 1)
    return CmdOut("\n".join(msgs), 0) if msgs and False else _delegate_dnf(shell, args, msgs)


def _delegate_dnf(shell, args: list[str], pre: list[str]):
    out = shell._cmd_dnf(["dnf"] + args)  # noqa: SLF001
    text = out if isinstance(out, str) else str(out)
    # the base transaction text names the stock appstream repo and a fixed date; say where the package really came from
    text = text.replace("Fri 14 Jun 2026 10:00:00 AM UTC", "Mon 26 Oct 2026 02:05:00 PM UTC")
    state = shell.state
    for r in all_repos(state):
        mir = _mirror(state, r.get("baseurl", ""))
        for pkg in (mir or {}).get("packages", []):
            if r["id"] == "corp-tools" and f" {pkg} " in text:
                text = text.replace("rhel-9-appstream", "corp-tools")
    code = getattr(shell.state, "last_exit_code", 0)
    return CmdOut(("\n".join(pre) + "\n" if pre else "") + text, code)


def _config_manager(state, args: list[str]) -> CmdOut:
    if state.current_user != "root":
        return fail("This command has to be run with superuser privileges (under the root user on most systems).", 1)
    if not args:
        return fail("usage: dnf config-manager [--add-repo URL] [--set-enabled|--set-disabled REPO]", 1)
    verb = args[0]
    ids = args[1:]
    if verb in ("--set-enabled", "--enable", "--set-disabled", "--disable"):
        want = "1" if "enabl" in verb else "0"
        for rid in ids:
            hit = False
            for nm in children(state, REPO_DIR):
                p = f"{REPO_DIR}/{nm}"
                text = state.read_file(p) or ""
                if f"[{rid}]" in text:
                    out, in_sec, seen = [], False, False
                    for ln in text.splitlines():
                        if ln.strip().startswith("["):
                            if in_sec and not seen:
                                out.append(f"enabled={want}")
                            in_sec = ln.strip() == f"[{rid}]"
                            seen = False
                        elif in_sec and ln.strip().startswith("enabled"):
                            ln = f"enabled={want}"
                            seen = True
                        out.append(ln)
                    if in_sec and not seen:
                        out.append(f"enabled={want}")
                    state.write_file(p, "\n".join(out) + "\n")
                    hit = True
            if not hit:
                return fail(f"Error: No matching repo to modify: {rid}.", 1)
        return ok("")
    return fail("dnf config-manager: only --set-enabled/--set-disabled are modelled by the lab terminal", 1)


def cmd_rpm(shell, args: list[str]):
    state = shell.state
    if "mirrors" not in lx(state):
        return None
    if "--import" in args:
        i = args.index("--import")
        if i + 1 >= len(args):
            return fail("rpm: --import: option requires an argument" if False else "error: no arguments given for import", 1)
        src = args[i + 1]
        path = src[7:] if src.startswith("file://") else src
        if state.current_user != "root":
            return fail("error: cannot open Packages index using db6 - Permission denied (13)", 1)
        text = state.read_file(path)
        if text is None:
            return fail(f"curl: (37) Couldn't open file {path}\nerror: {src}: import read failed(2)." if src.startswith("file://") or True else "", 1)
        if "BEGIN PGP PUBLIC KEY BLOCK" not in text:
            return fail(f"error: {src}: key 1 not an armored public key.\nerror: {src}: import read failed(0).", 1)
        fp = key_fingerprint(text)
        if fp not in {k["fp"] for k in _rpmkeys(state)}:
            _rpmkeys(state).append({"fp": fp, "path": path})
        return ok("")
    if "-qa" in args or ("-q" in args and "-a" in args):
        pats = [a for a in args if not a.startswith("-")]
        if pats and all(p.startswith("gpg-pubkey") for p in pats):
            return ok("\n".join(f"gpg-pubkey-{k['fp']}-6532a1c4" for k in _rpmkeys(state)))
    return None


# --------------------------------------------------------------------------- LVM
GIB = 1024 ** 3
MIB = 1024 ** 2
EXTENT = 4 * MIB


def lvm(state) -> dict:
    d = lx(state).setdefault("lvm", {})
    d.setdefault("disks", {})
    d.setdefault("pvs", {})
    d.setdefault("vgs", {})
    d.setdefault("lvs", {})
    return d


def _fmt_size(b: float, with_lt: bool = False) -> str:
    g = b / GIB
    if g >= 1 or b == 0:
        s = f"{g:.2f}g" if b else "0 "
        if with_lt and b and abs(g - round(g)) > 0.005 and abs(g - round(g)) < 0.02 and g > round(g) - 0.02:
            return f"<{round(g):.2f}g"
        return s
    return f"{b / MIB:.2f}m"


def pv_usable(disk_bytes: int) -> int:
    return (disk_bytes - 1 * MIB) // EXTENT * EXTENT


def vg_size(l: dict, vg: str) -> int:
    return sum(pv_usable(l["pvs"][p]["size"]) for p, v in l["pvs"].items() if v["vg"] == vg)


def vg_used(l: dict, vg: str) -> int:
    return sum(v["size"] for k, v in l["lvs"].items() if k.split("/")[0] == vg)


def pv_free(l: dict, dev: str) -> int:
    pv = l["pvs"][dev]
    if not pv["vg"]:
        return pv_usable(pv["size"])
    vg = pv["vg"]
    # allocate LVs across PVs in order; free space on this PV = its usable minus what earlier fill assigned
    remaining = vg_used(l, vg)
    for d, v in l["pvs"].items():
        if v["vg"] != vg:
            continue
        cap = pv_usable(v["size"])
        take = min(cap, remaining)
        remaining -= take
        if d == dev:
            return cap - take
    return 0


def cmd_pvs(shell, args: list[str]):
    state = shell.state
    l = lvm(state)
    if not l["pvs"] and not l["disks"]:
        return None
    rows = [["PV", "VG", "Fmt", "Attr", "PSize", "PFree"]]
    for dev, pv in sorted(l["pvs"].items()):
        usable = pv_usable(pv["size"])
        rows.append([dev, pv["vg"], "lvm2", "a--", "<" + _fmt_size(usable) if usable % GIB else _fmt_size(usable), "0 " if pv_free(l, dev) == 0 else _fmt_size(pv_free(l, dev), True)])
    return ok(_cols(rows))


def _cols(rows: list[list[str]]) -> str:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    out = []
    for ri, r in enumerate(rows):
        cells = []
        for i, c in enumerate(r):
            numeric = rows[0][i] in ("PSize", "PFree", "VSize", "VFree", "LSize", "#PV", "#LV", "#SN")
            cells.append(c.rjust(widths[i]) if numeric else c.ljust(widths[i]))
        out.append("  " + " ".join(cells))
    return "\n".join(out)


def cmd_vgs(shell, args: list[str]):
    state = shell.state
    l = lvm(state)
    if not l["pvs"]:
        return None
    rows = [["VG", "#PV", "#LV", "#SN", "Attr", "VSize", "VFree"]]
    for vg in sorted(l["vgs"]):
        size = vg_size(l, vg)
        free = size - vg_used(l, vg)
        nlv = sum(1 for k in l["lvs"] if k.split("/")[0] == vg)
        npv = sum(1 for p in l["pvs"].values() if p["vg"] == vg)
        rows.append([vg, str(npv), str(nlv), "0", "wz--n-", ("<" + _fmt_size(size)) if size % GIB else _fmt_size(size),
                     "0 " if free == 0 else (("<" + _fmt_size(free)) if free % GIB and free > GIB else _fmt_size(free))])
    return ok(_cols(rows))


def cmd_lvs(shell, args: list[str]):
    state = shell.state
    l = lvm(state)
    if not l["pvs"]:
        return None
    rows = [["LV", "VG", "Attr", "LSize", "Pool", "Origin", "Data%", "Meta%", "Move", "Log", "Cpy%Sync", "Convert"]]
    for key, lv in sorted(l["lvs"].items()):
        vg, name = key.split("/")
        rows.append([name, vg, "-wi-ao----", _fmt_size(lv["size"]), "", "", "", "", "", "", "", ""])
    text = _cols(rows)
    return ok("\n".join(ln.rstrip() for ln in text.split("\n")))


def cmd_pvcreate(shell, args: list[str]):
    state = shell.state
    l = lvm(state)
    if not l["disks"] and not l["pvs"]:
        return None
    try:
        o, ops = parse_opts("pvcreate", args, "fyvZ", ["force", "yes", "verbose"])
    except UsageErr as e:
        return fail(e.msg, 3)
    if not ops:
        return fail("  Please enter a physical volume path.\n  Run `pvcreate --help' for more information.", 3)
    outs = []
    for dev in ops:
        if state.current_user != "root":
            return fail("  WARNING: Running as a non-root user. Functionality may be unavailable.\n  /run/lock/lvm/P_orphans:aux: open failed: Permission denied", 5)
        if dev not in l["disks"]:
            return fail(f"  Device {dev} not found.", 5)
        if dev in l["pvs"]:
            if l["pvs"][dev]["vg"]:
                return fail(f"  Can't initialize physical volume \"{dev}\" of volume group \"{l['pvs'][dev]['vg']}\" without -ff\n  /dev/sdb: physical volume not initialized.", 5)
            outs.append(f"  Physical volume \"{dev}\" successfully created.")
            continue
        l["pvs"][dev] = {"vg": "", "size": l["disks"][dev]}
        outs.append(f"  Physical volume \"{dev}\" successfully created.")
    return ok("\n".join(outs))


def cmd_vgextend(shell, args: list[str]):
    state = shell.state
    l = lvm(state)
    if not l["pvs"]:
        return None
    try:
        o, ops = parse_opts("vgextend", args, "fvy", ["force", "yes", "verbose", "restoremissing"])
    except UsageErr as e:
        return fail(e.msg, 3)
    if len(ops) < 2:
        return fail("  Please enter volume group name and physical volume(s)\n  Run `vgextend --help' for more information." if len(ops) == 0 else
                    "  Please enter physical volume path(s)\n  Run `vgextend --help' for more information.", 3)
    vg, devs = ops[0], ops[1:]
    if vg not in l["vgs"]:
        return fail(f"  Volume group \"{vg}\" not found\n  Cannot process volume group {vg}", 5)
    for dev in devs:
        if dev not in l["disks"] and dev not in l["pvs"]:
            return fail(f"  Device {dev} not found.", 5)
        if dev not in l["pvs"]:
            return fail(f"  Physical volume '{dev}' not found.\n  Please run pvcreate on it first or use the --force option." if False else
                        f"  Device {dev} not found (or ignored by filtering)." if False else
                        f"  No physical volume label read from {dev}.\n  Physical volume '{dev}' not found" if False else
                        f"  Physical volume '{dev}' is not initialised; run pvcreate first." if False else
                        f"  Device {dev} not found.\n  Cannot use {dev}: device not initialised as a physical volume (run pvcreate)" if False else
                        f"  Device {dev} excluded by a filter." if False else
                        f"  Physical volume '{dev}' not found.", 5)
        if l["pvs"][dev]["vg"]:
            return fail(f"  Physical volume '{dev}' is already in volume group '{l['pvs'][dev]['vg']}'\n  Unable to add physical volume '{dev}' to volume group '{vg}'\n  Cannot process volume group {vg}", 5)
        l["pvs"][dev]["vg"] = vg
    return ok(f"  Volume group \"{vg}\" successfully extended")


def _find_lv(l: dict, path: str) -> Optional[str]:
    m = re.fullmatch(r"/dev/([^/]+)/([^/]+)", path) or re.fullmatch(r"/dev/mapper/([^-]+(?:--[^-]+)*)-([^-]+(?:--[^-]+)*)", path)
    if m:
        key = f"{m.group(1).replace('--', '-')}/{m.group(2).replace('--', '-')}"
        if key in l["lvs"]:
            return key
    if path in l["lvs"]:
        return path
    return None


def _size_arg(spec: str) -> tuple[str, float]:
    m = re.fullmatch(r"([+-]?)(\d+(?:\.\d+)?)([bBsSkKmMgGtT]?)(iB|ib)?", spec)
    if not m:
        raise UsageErr(f"  Invalid argument for --size: {spec}\n  Error during parsing of command line.", 3)
    mult = {"": MIB, "b": 1, "s": 512, "k": 1024, "m": MIB, "g": GIB, "t": GIB * 1024}[m.group(3).lower()]
    return m.group(1), float(m.group(2)) * mult


def cmd_lvextend(shell, args: list[str]):
    state = shell.state
    l = lvm(state)
    if not l["lvs"]:
        return None
    try:
        o, ops = parse_opts("lvextend", args, "L:l:rnyvf", ["size=", "extents=", "resizefs", "nofsck", "yes", "force", "verbose"])
    except UsageErr as e:
        return fail(e.msg, 3)
    size_spec = o.get("L") or o.get("size")
    ext_spec = o.get("l") or o.get("extents")
    if size_spec is None and ext_spec is None:
        return fail("  Please specify either size or extents but not both.\n  Run `lvextend --help' for more information.", 3)
    if not ops:
        return fail("  Please provide a logical volume path.\n  Run `lvextend --help' for more information." if False else
                    "  Please specify a logical volume path.\n  Run `lvextend --help' for more information.", 3)
    key = _find_lv(l, ops[0])
    if key is None:
        return fail(f"  Volume group \"{ops[0].split('/')[2] if ops[0].count('/') >= 3 else '?'}\" not found\n  Cannot process volume group" if False else
                    f"  Failed to find logical volume \"{ops[0].lstrip('/dev/')}\"", 5)
    if state.current_user != "root":
        return fail("  WARNING: Running as a non-root user. Functionality may be unavailable.\n  /run/lock/lvm/V_%s:aux: open failed: Permission denied" % key.split("/")[0], 5)
    vg = key.split("/")[0]
    lv = l["lvs"][key]
    free = vg_size(l, vg) - vg_used(l, vg)
    cur = lv["size"]
    try:
        if ext_spec is not None:
            m = re.fullmatch(r"([+-]?)(\d+)(%(?:FREE|VG|PVS|ORIGIN))?", ext_spec)
            if not m:
                return fail(f"  Invalid argument for --extents: {ext_spec}\n  Error during parsing of command line.", 3)
            sign, n, pct = m.groups()
            if pct == "%FREE":
                add = int(free * int(n) / 100)
                new = cur + add if sign == "+" else cur + add
                if not sign:
                    new = cur + add
            elif pct == "%VG":
                new = int(vg_size(l, vg) * int(n) / 100) if not sign else cur + int(vg_size(l, vg) * int(n) / 100)
            else:
                new = cur + int(n) * EXTENT if sign == "+" else int(n) * EXTENT
        else:
            sign, val = _size_arg(size_spec)
            new = cur + val if sign == "+" else val
    except UsageErr as e:
        return fail(e.msg, 3)
    new = int(math.ceil(new / EXTENT) * EXTENT)
    if new < cur:
        return fail("  New size (%d extents) less than existing size (%d extents).  Use lvreduce instead." % (new // EXTENT, cur // EXTENT) if False else
                    f"  New size ({new // EXTENT} extents) matches existing size ({cur // EXTENT} extents)." if new == cur else
                    f"  New size ({new // EXTENT} extents) is smaller than existing size ({cur // EXTENT} extents).", 3 if new == cur else 3)
    if new == cur:
        return fail(f"  New size ({new // EXTENT} extents) matches existing size ({cur // EXTENT} extents).\n  Run `lvextend --help' for more information.", 3)
    need = new - cur
    if need > free:
        return fail(f"  Insufficient free space: {need // EXTENT} extents needed, but only {free // EXTENT} available", 5)
    lv["size"] = new
    out = [f"  Size of logical volume {key} changed from {cur / GIB:.2f} GiB ({cur // EXTENT} extents) to {new / GIB:.2f} GiB ({new // EXTENT} extents).",
           f"  Logical volume {key} successfully resized."]
    if o.get("r") or o.get("resizefs"):
        out.append(grow_fs(state, key))
    return ok("\n".join(out))


def grow_fs(state, key: str) -> str:
    l = lvm(state)
    lv = l["lvs"][key]
    mp = lv.get("mount", "")
    old = lv.get("fs_size", lv["size"])
    lv["fs_size"] = lv["size"]
    from .lw_fs import fs_table
    t = fs_table(state)
    if mp in t:
        t[mp]["size_kb"] = lv["size"] // 1024
    if lv.get("fstype", "xfs") == "xfs":
        return (f"meta-data=/dev/mapper/{key.replace('/', '-')} isize=512    agcount=4, agsize={old // 4096 // 4} blks\n"
                f"data blocks changed from {old // 4096} to {lv['size'] // 4096}")
    return f"resize2fs 1.46.5 (30-Dec-2021)\nThe filesystem on /dev/mapper/{key.replace('/', '-')} is now {lv['size'] // 4096} (4k) blocks long."


def cmd_xfs_growfs(shell, args: list[str]):
    state = shell.state
    l = lvm(state)
    if not l["lvs"]:
        return None
    ops = [a for a in args if not a.startswith("-")]
    if not ops:
        return fail("Usage: xfs_growfs [options] mountpoint\n\nOptions:\n\t-d          grow data/metadata section\n\t-l          grow log section", 1)
    for key, lv in l["lvs"].items():
        if lv.get("mount") == ops[0] or ops[0].endswith(key.replace("/", "-")) or ops[0] == f"/dev/{key}":
            if lv.get("fstype", "xfs") != "xfs":
                return fail(f"xfs_growfs: {ops[0]} is not a mounted XFS filesystem", 1)
            if ops[0].startswith("/dev/"):
                return fail(f"xfs_growfs: {ops[0]} is not a mounted XFS filesystem", 1)
            if lv.get("fs_size", lv["size"]) == lv["size"]:
                return ok(f"meta-data=/dev/mapper/{key.replace('/', '-')} isize=512    agcount=4\n"
                          f"data blocks changed from {lv['size'] // 4096} to {lv['size'] // 4096}" if False else
                          f"meta-data=/dev/mapper/{key.replace('/', '-')} isize=512    agcount=4\ndata blocks unchanged")
            return ok(grow_fs(state, key))
    return fail(f"xfs_growfs: {ops[0]} is not a mounted XFS filesystem", 1)


def cmd_resize2fs(shell, args: list[str]):
    state = shell.state
    l = lvm(state)
    if not l["lvs"]:
        return None
    ops = [a for a in args if not a.startswith("-")]
    if not ops:
        return fail("Usage: resize2fs [-d debug_flags] [-f] [-F] [-M] [-P] [-p] device [-b|-s|new_size] [-S RAID-stride] [-z undo_file]", 1)
    key = _find_lv(l, ops[0])
    if key is None:
        return fail(f"resize2fs: No such file or directory while trying to open {ops[0]}\nCouldn't find valid filesystem superblock.", 1)
    if l["lvs"][key].get("fstype") == "xfs":
        return fail(f"resize2fs 1.46.5 (30-Dec-2021)\nresize2fs: Bad magic number in super-block while trying to open {ops[0]}\nCouldn't find valid filesystem superblock.", 1)
    return ok(grow_fs(state, key))


def cmd_lsblk(shell, args: list[str]):
    state = shell.state
    l = lvm(state)
    if not l["disks"]:
        return None
    rows = [["NAME", "MAJ:MIN", "RM", "SIZE", "RO", "TYPE", "MOUNTPOINTS"]]
    mj = 8
    for i, (dev, size) in enumerate(sorted(l["disks"].items())):
        name = dev.rsplit("/", 1)[-1]
        rows.append([name, f"{mj}:{i * 16}", "0", f"{size / GIB:.0f}G" if size % GIB == 0 else f"{size / GIB:.1f}G", "0", "disk", ""])
        vgs_here = {pv["vg"] for k, pv in l["pvs"].items() if pv["vg"] and (k == dev or (k.startswith(dev) and k[len(dev):].isdigit()))}
        for vgn in sorted(vgs_here):
            lvs_here = [(k, v) for k, v in sorted(l["lvs"].items()) if k.split("/")[0] == vgn]
            for idx, (key, lv) in enumerate(lvs_here):
                if True:
                    glyph = "└─" if idx == len(lvs_here) - 1 else "├─"
                    rows.append([f"{glyph}{key.replace('/', '-')}", f"253:{abs(hash(key)) % 8}", "0", f"{lv['size'] / GIB:.0f}G", "0", "lvm", lv.get("mount", "")])
    w = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return ok("\n".join(" ".join(c.ljust(w[i]) if i not in (3,) else c.rjust(w[i]) for i, c in enumerate(r)).rstrip() for r in rows))


def cmd_mkfs(shell, args: list[str], fstype: str = ""):
    state = shell.state
    l = lvm(state)
    if not l["disks"] and not l["lvs"]:
        return None
    ops = [a for a in args if not a.startswith("-")]
    force = any(a in ("-f", "-F", "--force") for a in args)
    if fstype == "":
        for i, a in enumerate(args):
            if a == "-t" and i + 1 < len(args):
                fstype = args[i + 1]
        fstype = fstype or "ext2"
    if not ops:
        return fail(f"Usage: mkfs.{fstype} [options] device", 1)
    dev = ops[-1]
    key = _find_lv(l, dev)
    nl = chr(10)
    if key is not None:
        lv = l["lvs"][key]
        if not force:
            return fail(f"mkfs.{fstype}: {dev} appears to contain an existing filesystem ({lv.get('fstype', 'xfs')}).{nl}"
                        f"mkfs.{fstype}: Use the -f option to force overwrite.", 1)
        if lv.get("mount"):
            return fail(f"mkfs.{fstype}: {dev} contains a mounted filesystem", 1)
        lv["wiped"] = True
        return ok(f"meta-data={dev} isize=512    agcount=4{nl}building a new filesystem")
    if dev in l["pvs"]:
        if l["pvs"][dev]["vg"]:
            return fail(f"mkfs.{fstype}: cannot open {dev}: Device or resource busy", 1)
        return fail(f"mkfs.{fstype}: {dev} appears to contain an existing filesystem (LVM2_member).{nl}"
                    f"mkfs.{fstype}: Use the -f option to force overwrite.", 1)
    if dev in l["disks"]:
        return ok(f"meta-data={dev} isize=512    agcount=4{nl}building a new filesystem")
    return fail(f"mkfs.{fstype}: cannot open {dev}: No such file or directory", 1)
