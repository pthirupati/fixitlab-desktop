"""Host-level models for graded Linux labs: listening sockets (ss / netstat / lsof -i / fuser), swap (mkswap / swapon / free),
file preallocation (fallocate / dd), ulimit and limits.conf, systemd timers and `systemd-analyze calendar`, the system CA trust
store (update-ca-trust) and the journald storage mode.

Everything is derived from the lab world: a listener belongs to a unit (shown only while the unit runs) or to a stray process pid
(shown while that pid exists); swap and trust-store state live in `lx(state)` and are reset by the boot model (lw_boot) the way the
real ones are; nothing here knows about a particular lab.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import math
import re
import time
from typing import Optional

from .lw_core import CmdOut, UsageErr, ap, children, exists, fail, file_bytes, is_dir, lx, mode_of, node, ok, parse_opts

GIB = 1024 ** 3
MIB = 1024 ** 2


# =========================================================================== listening sockets
def listeners(state) -> list[dict]:
    """[{proto, addr, port, pid, comm, user}] of everything currently listening."""
    out = []
    procs = {p.pid: p for p in state.processes}
    sd = lx(state).get("sd", {})
    svc = state.services
    if svc.get("sshd") and svc["sshd"].active == "active":
        pid = (sd.get("pids", {}).get("sshd") or [891])[0]
        for a in ("0.0.0.0", "[::]"):
            out.append({"proto": "tcp", "addr": a, "port": 22, "pid": pid, "comm": "sshd", "user": "root"})
    if svc.get("chronyd") and svc["chronyd"].active == "active":
        pid = (sd.get("pids", {}).get("chronyd") or [702])[0]
        out.append({"proto": "udp", "addr": "127.0.0.1", "port": 323, "pid": pid, "comm": "chronyd", "user": "chrony"})
        out.append({"proto": "udp", "addr": "[::1]", "port": 323, "pid": pid, "comm": "chronyd", "user": "chrony"})
    declared = lx(state).get("listen", [])
    for unit, conf, pattern in (("nginx", "/etc/nginx/nginx.conf", r"(?m)^\s*listen\s+(\d+)"),
                                ("httpd", "/etc/httpd/conf/httpd.conf", r"(?m)^\s*Listen\s+(\d+)")):
        s_ = svc.get(unit)
        pids = sd.get("pids", {}).get(unit) or []
        if not s_ or s_.active != "active" or not pids or any(e.get("unit") == unit or int(e.get("port", 0)) == 80 for e in declared):
            continue
        m = re.search(pattern, state.read_file(conf) or "")
        out.append({"proto": "tcp", "addr": "0.0.0.0", "port": int(m.group(1)) if m else 80, "pid": pids[0], "comm": unit, "user": "root"})
    for e in declared:
        pid = e.get("pid")
        comm = e.get("comm", "")
        user = e.get("user", "root")
        if e.get("unit"):
            u = e["unit"]
            s = svc.get(u)
            if not s or s.active != "active":
                continue
            pids = sd.get("pids", {}).get(u) or []
            if not pids:
                continue
            pid = pids[0]
            pr = procs.get(pid)
            comm = comm or ((pr.command.split()[0].rsplit("/", 1)[-1]) if pr else u)
            user = pr.user if pr else user
        else:
            if pid not in procs:
                continue
            pr = procs[pid]
            comm = comm or pr.command.split()[0].rsplit("/", 1)[-1]
            user = pr.user
        out.append({"proto": e.get("proto", "tcp"), "addr": e.get("addr", "0.0.0.0"), "port": int(e["port"]), "pid": pid, "comm": comm[:15], "user": user})
    return out


def add_listener(state, port: int, *, unit: Optional[str] = None, pid: Optional[int] = None, proto: str = "tcp", addr: str = "0.0.0.0", comm: str = "") -> None:
    lx(state).setdefault("listen", []).append({"port": port, "unit": unit, "pid": pid, "proto": proto, "addr": addr, "comm": comm})


def spawn_stray(state, command: str, user: str, port: int, proto: str = "tcp", cpu: float = 0.1) -> int:
    """A process started by hand (not by systemd) that holds a port: shows up in ps, ss, lsof and dies at reboot."""
    from .rhel_os import SimProcess
    state.pid_counter = max(getattr(state, "pid_counter", 900), 900) + 11
    pid = state.pid_counter
    state.processes.append(SimProcess(pid, user, cpu, 0.3, command))
    lx(state).setdefault("proc", {})[str(pid)] = {"ppid": 1, "stat": "S", "cpu_base": cpu, "nice": 0}
    add_listener(state, port, pid=pid, proto=proto)
    return pid


def port_holder(state, port: int, proto: str = "tcp") -> Optional[dict]:
    return next((l for l in listeners(state) if l["port"] == port and l["proto"] == proto), None)


def bind_failure(state, unit: str, port: int, ident: str = "") -> Optional[dict]:
    """START_HOOKS helper: the failure a daemon reports when its port is held by someone else."""
    h = port_holder(state, port)
    if h is None:
        return None
    return {"status": "1/FAILURE", "ident": ident or unit,
            "journal": [f"{ident or unit}: listen tcp 0.0.0.0:{port}: bind: address already in use",
                        f"{ident or unit}: fatal: could not bind to port {port}, exiting"]}


def _ss_rows(state, flags: str, only_port: Optional[int] = None):
    want_t = "t" in flags or not any(c in flags for c in "tu")
    want_u = "u" in flags or not any(c in flags for c in "tu")
    rows = []
    for l in sorted(listeners(state), key=lambda x: (x["proto"] != "tcp", x["port"], x["addr"])):
        if (l["proto"] == "tcp" and not want_t) or (l["proto"] == "udp" and not want_u):
            continue
        if only_port is not None and l["port"] != only_port:
            continue
        rows.append(l)
    return rows


def cmd_ss(shell, args):
    st = shell.state
    flags = "".join(a.lstrip("-") for a in args if a.startswith("-") and not a.startswith("--"))
    longs = [a for a in args if a.startswith("--")]
    if "--listening" in longs:
        flags += "l"
    if "--tcp" in longs:
        flags += "t"
    if "--udp" in longs:
        flags += "u"
    if "--numeric" in longs:
        flags += "n"
    if "--processes" in longs:
        flags += "p"
    for a in longs:
        if a not in ("--listening", "--tcp", "--udp", "--numeric", "--processes", "--all", "--no-header", "--summary", "--ipv4", "--ipv6", "--extended"):
            return fail(f"ss: unrecognized option '{a}'\nUsage: ss [ OPTIONS ]\n       ss [ OPTIONS ] [ FILTER ]", 1)
    unknown = [c for c in flags if c not in "ltunpaH46seoSrx"]
    if unknown:
        return fail(f"ss: invalid option -- '{unknown[0]}'\nUsage: ss [ OPTIONS ]\n       ss [ OPTIONS ] [ FILTER ]", 1)
    pos = [a for a in args if not a.startswith("-")]
    only_port = None
    for i, w in enumerate(pos):
        m = re.fullmatch(r"(?:sport|dport)", w)
        if m and i + 2 < len(pos) + 0:
            pass
    joined = " ".join(pos)
    m = re.search(r"sport\s*[=:]?\s*:?(\d+)", joined) or re.search(r"\( ?sport = :(\d+) ?\)", joined)
    if m:
        only_port = int(m.group(1))
    if "l" not in flags and "a" not in flags:
        # no established connections are modelled besides the learner's own SSH session
        hdr = "State Recv-Q Send-Q Local Address:Port Peer Address:Port Process" if "t" in flags and "u" not in flags else "Netid State Recv-Q Send-Q Local Address:Port Peer Address:Port Process"
        rows = [["ESTAB", "0", "0", "10.20.0.15:22", "10.0.0.5:51234"]]
        if "t" not in flags and "u" in flags:
            return ok("Recv-Q Send-Q Local Address:Port Peer Address:Port Process" if False else "Netid State Recv-Q Send-Q Local Address:Port Peer Address:Port Process")
        head = hdr.split()
        table = [["State", "Recv-Q", "Send-Q", "Local Address:Port", "Peer Address:Port", "Process"]] if "t" in flags and "u" not in flags else [["Netid", "State", "Recv-Q", "Send-Q", "Local Address:Port", "Peer Address:Port", "Process"]]
        row = rows[0] if len(table[0]) == 6 else ["tcp"] + rows[0]
        if "p" in flags:
            row = row + ['users:(("sshd",pid=1020,fd=4),("sshd",pid=1017,fd=4))']
        elif len(table[0]) == 7 or True:
            row = row + [""] if False else row
        table.append(row)
        _ = head
        return ok(_cols(table, "H" in flags))
    rows = _ss_rows(st, flags, only_port)
    show_p = "p" in flags
    one_proto = ("t" in flags) != ("u" in flags)
    head = ["State", "Recv-Q", "Send-Q", "Local Address:Port", "Peer Address:Port", "Process"] if one_proto else \
        ["Netid", "State", "Recv-Q", "Send-Q", "Local Address:Port", "Peer Address:Port", "Process"]
    table = [head]
    for l in rows:
        state_s = "LISTEN" if l["proto"] == "tcp" else "UNCONN"
        qs = "128" if l["proto"] == "tcp" else "0"
        peer = "0.0.0.0:*" if "[" not in l["addr"] else "[::]:*"
        cells = [state_s, "0", qs, f"{l['addr']}:{l['port']}", peer, f'users:(("{l["comm"]}",pid={l["pid"]},fd=3))' if show_p else ""]
        if not one_proto:
            cells = [l["proto"]] + cells
        table.append(cells)
    return ok(_cols(table, "H" in flags))


def _cols(table: list[list[str]], no_header: bool = False) -> str:
    w = [max(len(r[i]) for r in table) for i in range(len(table[0]))]
    lines = ["  ".join(c.ljust(w[i]) for i, c in enumerate(r)).rstrip() for r in table]
    return "\n".join(lines[1:] if no_header else lines)


def cmd_netstat(shell, args):
    st = shell.state
    flags = "".join(a.lstrip("-") for a in args if a.startswith("-") and not a.startswith("--"))
    rows = _ss_rows(st, flags if any(c in flags for c in "tu") else "tu")
    if "l" not in flags and "a" not in flags:
        return ok("Active Internet connections (w/o servers)\nProto Recv-Q Send-Q Local Address           Foreign Address         State\n"
                  "tcp        0      0 10.20.0.15:22           10.0.0.5:51234          ESTABLISHED")
    hdr = "Active Internet connections (only servers)\nProto Recv-Q Send-Q Local Address           Foreign Address         State" + \
          ("       PID/Program name" if "p" in flags else "")
    lines = [hdr]
    for l in rows:
        proto = l["proto"] + ("6" if "[" in l["addr"] else "")
        addr = l["addr"].replace("[::]", ":::").replace("[::1]", "::1")
        loc = f"{addr}:{l['port']}"
        foreign = "0.0.0.0:*" if "[" not in l["addr"] else ":::*"
        row = f"{proto:<5} {0:>6} {0:>6} {loc:<23} {foreign:<23} " + (f"{'LISTEN':<11}" if l["proto"] == "tcp" else f"{'':<11}")
        if "p" in flags:
            row += f"{l['pid']}/{l['comm']}"
        lines.append(row.rstrip())
    return ok("\n".join(lines))


def cmd_lsof_i(shell, args):
    """lsof -i [:port] [-P -n -sTCP:LISTEN]; other forms fall through to the strict lsof."""
    st = shell.state
    itoks = [a for a in args if a.startswith("-i")]
    if not itoks:
        return None
    spec = itoks[0][2:]
    if not spec:
        k = args.index(itoks[0])
        spec = args[k + 1] if k + 1 < len(args) and not args[k + 1].startswith("-") else ""
    port = None
    m = re.search(r":(\d+)", spec)
    if m:
        port = int(m.group(1))
    proto = "udp" if spec.lower().startswith("udp") else "tcp" if spec.lower().startswith("tcp") else None
    rows = [l for l in listeners(st) if (port is None or l["port"] == port) and (proto is None or l["proto"] == proto)]
    if not rows:
        return CmdOut("", 1)
    hdr = "COMMAND   PID USER   FD   TYPE DEVICE SIZE/OFF NODE NAME"
    lines = [hdr]
    for l in rows:
        v6 = "[" in l["addr"]
        name = f"{'*' if l['addr'] in ('0.0.0.0', '[::]') else l['addr'].strip('[]')}:{l['port']}" + (" (LISTEN)" if l["proto"] == "tcp" else "")
        lines.append(f"{l['comm'][:9]:<9} {l['pid']:>4} {l['user']:<6} {3:>2}u  IPv{6 if v6 else 4} {20000 + l['port']:>6}      0t0  {l['proto'].upper()} {name}")
    return ok("\n".join(lines))


def cmd_fuser_port(shell, args):
    ops = [a for a in args if not a.startswith("-")]
    if not ops or not re.fullmatch(r"(\d+)/(tcp|udp)", ops[0]) and "-n" not in args:
        return None
    if "-n" in args:
        k = args.index("-n")
        proto = args[k + 1] if k + 1 < len(args) else "tcp"
        port = int(ops[-1]) if ops[-1].isdigit() else None
    else:
        port, proto = int(ops[0].split("/")[0]), ops[0].split("/")[1]
    if port is None:
        return None
    h = port_holder(shell.state, port, proto)
    if h is None:
        return CmdOut("", 1)
    return ok(f"{port}/{proto}: {h['pid']}" if "-v" not in args else f"{'':<22}USER        PID ACCESS COMMAND\n{port}/{proto}:{'':<10}{h['user']:<8} {h['pid']:>6} F.... {h['comm']}")


# =========================================================================== fallocate / dd
def _parse_size(spec: str) -> Optional[int]:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([KMGTkmgt]?)(i?B?)?", spec.strip())
    if not m:
        return None
    mult = {"": 1, "K": 1024, "M": MIB, "G": GIB, "T": 1024 * GIB}[m.group(2).upper()]
    return int(float(m.group(1)) * mult)


def _new_file(state, path: str, size: int) -> None:
    p = ap(state, path)
    existed = p in state.vfs
    state.write_file(p, "")
    n = state.vfs[p]
    if not existed:
        try:
            from .lw_fs import new_object
            new_object(state, p, "file", state.current_user)
        except Exception:  # noqa: BLE001
            n.update({"mode": "644", "owner": "root", "group": "root"})
        try:
            from .lw_misc import apply_umask
            apply_umask(state, p, "file")
        except Exception:  # noqa: BLE001
            pass
    n["reported_bytes"] = size
    n.pop("swap", None)


def cmd_fallocate(shell, args):
    st = shell.state
    size = None
    ops = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-l", "--length") and i + 1 < len(args):
            size = _parse_size(args[i + 1])
            i += 2
            continue
        if a.startswith("-l") and len(a) > 2:
            size = _parse_size(a[2:])
        elif a.startswith("-"):
            pass
        else:
            ops.append(a)
        i += 1
    if size is None or not ops:
        return fail("fallocate: no length argument specified\nTry 'fallocate --help' for more information." if size is None else "fallocate: no filename specified.", 1)
    parent = ap(st, ops[0]).rsplit("/", 1)[0] or "/"
    if not is_dir(st, parent):
        return fail(f"fallocate: cannot open {ops[0]}: No such file or directory", 1)
    from .lw_fs import fs_table, mount_of
    fs = fs_table(st)
    mp = mount_of(st, ap(st, ops[0]))
    if mp in fs:
        used = fs[mp].get("base_used_kb", 0)
        if (used + size // 1024) > fs[mp]["size_kb"] * 0.995:
            return fail(f"fallocate: fallocate failed: No space left on device", 1)
    _new_file(st, ops[0], size)
    return ok("")


def cmd_dd(shell, args):
    st = shell.state
    kv = {}
    for a in args:
        if "=" in a:
            k, v = a.split("=", 1)
            kv[k] = v
    if "of" not in kv:
        return None
    bs = _parse_size(kv.get("bs", "512")) or 512
    count = int(kv["count"]) if kv.get("count", "").isdigit() else None
    seek = int(kv["seek"]) if kv.get("seek", "").isdigit() else 0
    src = kv.get("if", "")
    if src not in ("/dev/zero", "/dev/urandom", "/dev/random") and count is None:
        return None
    if count is None:
        return fail("dd: infinite copy from a device is not available in this lab terminal; give count=N", 1)
    size = bs * (count + seek)
    out_path = kv["of"]
    if out_path == "/dev/null":
        pass
    else:
        parent = ap(st, out_path).rsplit("/", 1)[0] or "/"
        if not is_dir(st, parent):
            return fail(f"dd: failed to open '{out_path}': No such file or directory", 1)
        from .lw_fs import fs_table, mount_of
        fs = fs_table(st)
        mp = mount_of(st, ap(st, out_path))
        if mp in fs:
            from .lw_fs import file_bytes, fs_usage
            old = st.vfs.get(ap(st, out_path))
            room = fs_usage(st, mp)[2] * 1024 + (file_bytes(old) if old else 0)
            if size > room:
                _new_file(st, out_path, room)
                full = room // bs
                partial = 1 if room % bs else 0
                return CmdOut(f"dd: error writing '{out_path}': No space left on device\n{full + partial}+0 records in\n{full}+{partial} records out\n"
                              f"{room} bytes ({room / 1e9:.1f} GB, {room / GIB:.1f} GiB) copied, {max(0.3, room / (450 * MIB)):.4g} s, 472 MB/s", 1)
        _new_file(st, out_path, size)
    total = bs * count
    secs = max(0.3, total / (450 * MIB))
    human = f"{total / 1e9:.1f} GB, {total / GIB:.1f} GiB" if total >= GIB else f"{total / 1e6:.1f} MB, {total / MIB:.1f} MiB"
    return CmdOut(f"{count}+0 records in\n{count}+0 records out\n{total} bytes ({human}) copied, {secs:.4g} s, {total / secs / 1e6:.0f} MB/s", 0)


# =========================================================================== swap
def swaps(state) -> dict:
    d = lx(state).setdefault("swap", {})
    d.setdefault("active", [])
    d.setdefault("sig", {})        # path -> uuid of a swap signature written by mkswap
    d.setdefault("init", False)
    return d


def _ensure_swap_defaults(state) -> dict:
    sw = swaps(state)
    if not sw["init"]:
        sw["init"] = True
        if state.services.get("rsyslog") is not None or True:
            if any("rhel-swap" in (ln or "") for ln in (state.read_file("/etc/fstab") or "").splitlines()):
                sw["active"].append({"path": "/dev/mapper/rhel-swap", "type": "partition", "size_kb": 2 * 1024 * 1024, "used_kb": 0, "prio": -2})
    return sw


def swap_total_kb(state) -> int:
    return sum(a["size_kb"] for a in _ensure_swap_defaults(state)["active"])


def cmd_mkswap(shell, args):
    st = shell.state
    ops = [a for a in args if not a.startswith("-")]
    if not ops:
        return fail("Usage:\n mkswap [options] device [size]", 1)
    path = ap(st, ops[0])
    n = node(st, path)
    if n is None:
        return fail(f"mkswap: cannot open {ops[0]}: No such file or directory", 1)
    if st.current_user != "root":
        return fail(f"mkswap: cannot open {ops[0]}: Permission denied", 1)
    size = file_bytes(n)
    sw = swaps(st)
    if any(a["path"] == path for a in sw["active"]):
        return fail(f"mkswap: {ops[0]}: warning: wiping old swap signature.\nmkswap: error: {ops[0]} is mounted; will not make swapspace", 1)
    if size < 40960:
        return fail(f"mkswap: error: swap area needs to be at least 40 KiB", 1)
    uuid = hashlib.md5((path + str(size)).encode()).hexdigest()
    uuid = f"{uuid[:8]}-{uuid[8:12]}-{uuid[12:16]}-{uuid[16:20]}-{uuid[20:32]}"
    sw["sig"][path] = uuid
    warn = ""
    perm = mode_of(st, path)[-3:]
    if perm not in ("600", "400"):
        warn = f"mkswap: {ops[0]}: insecure permissions 0{perm}, 0600 suggested.\n"
    return ok(f"{warn}Setting up swapspace version 1, size = {_h(size)} ({size} bytes)\nno label, UUID={uuid}")


def _h(b: int) -> str:
    if b >= GIB:
        v = b / GIB
        return f"{v:.0f} GiB" if v == int(v) else f"{v:.1f} GiB"
    return f"{b / MIB:.0f} MiB"


def _swapon_one(state, path_spec: str) -> Optional[str]:
    sw = _ensure_swap_defaults(state)
    path = ap(state, path_spec) if not path_spec.startswith("/dev/") else path_spec
    if any(a["path"] == path for a in sw["active"]):
        return None
    n = node(state, path)
    if n is None and not path.startswith("/dev/"):
        return f"swapon: cannot open {path_spec}: No such file or directory"
    if path.startswith("/dev/"):
        from . import lw_mount
        dev = lw_mount.resolve(state, path)
        if dev is None:
            return f"swapon: cannot open {path_spec}: No such file or directory"
        d = lw_mount.devices(state)[dev]
        if d.get("fstype") != "swap":
            return f"swapon: {path_spec}: read swap header failed"
        sw["active"].append({"path": dev, "type": "partition", "size_kb": d.get("size_kb") or 1048576, "used_kb": 0, "prio": -2 - len(sw["active"])})
        return None
    if path not in sw["sig"]:
        return f"swapon: {path_spec}: read swap header failed"
    perm = mode_of(state, path)[-3:]
    warn = ""
    if perm not in ("600", "400"):
        warn = f"swapon: {path_spec}: insecure permissions 0{perm}, 0600 suggested."
    size = file_bytes(n)
    if n.get("type") == "file" and size % 4096 and False:
        return f"swapon: {path_spec}: swapon failed: Invalid argument"
    sw["active"].append({"path": path, "type": "file", "size_kb": size // 1024, "used_kb": 0, "prio": -2 - len(sw["active"])})
    return warn or None


def cmd_swapon(shell, args):
    st = shell.state
    sw = _ensure_swap_defaults(st)
    ops = [a for a in args if not a.startswith("-")]
    if "--show" in args or (not ops and "-a" not in args and "--all" not in args and "-s" not in args):
        rows = [["NAME", "TYPE", "SIZE", "USED", "PRIO"]]
        for a in sw["active"]:
            rows.append([a["path"], a["type"], _h(a["size_kb"] * 1024).replace(" ", ""), f"{a['used_kb'] // 1024}M" if a["used_kb"] else "0B", str(a["prio"])])
        if len(rows) == 1:
            return ok("")
        w = [max(len(r[i]) for r in rows) for i in range(5)]
        return ok("\n".join(" ".join(c.ljust(w[i]) if i in (0, 1) else c.rjust(w[i]) for i, c in enumerate(r)) for r in rows))
    if "-s" in args:
        return ok("Filename\t\t\t\tType\t\tSize\t\tUsed\t\tPriority\n" + "\n".join(f"{a['path']}\t\t{a['type']}\t\t{a['size_kb']}\t{a['used_kb']}\t{a['prio']}" for a in sw["active"]))
    if st.current_user != "root":
        return fail("swapon: Permission denied" if ops else "", 1)
    errs = []
    if "-a" in args or "--all" in args:
        from . import lw_boot
        for e in lw_boot.fstab_entries(st):
            if e["fstype"] == "swap" and "noauto" not in e["opts"]:
                msg = _swapon_one(st, e["dev"] if e["dev"].startswith("/dev/") else e["dev"])
                if msg:
                    errs.append(msg)
        return CmdOut("\n".join(errs), 255 if any("failed" in e or "cannot" in e for e in errs) else 0)
    for o in ops:
        msg = _swapon_one(st, o)
        if msg:
            errs.append(msg)
    hard = [e for e in errs if "insecure" not in e]
    return CmdOut("\n".join(errs), 255 if hard else 0)


def cmd_swapoff(shell, args):
    st = shell.state
    sw = _ensure_swap_defaults(st)
    ops = [a for a in args if not a.startswith("-")]
    if st.current_user != "root":
        return fail("swapoff: Permission denied", 1)
    if "-a" in args or "--all" in args:
        sw["active"].clear()
        return ok("")
    errs = []
    for o in ops:
        path = ap(st, o) if not o.startswith("/dev/") else o
        hit = next((a for a in sw["active"] if a["path"] == path), None)
        if hit is None:
            errs.append(f"swapoff: {o}: swapoff failed: Invalid argument")
        else:
            sw["active"].remove(hit)
    return CmdOut("\n".join(errs), 255 if errs else 0)


def cmd_free(shell, args):
    st = shell.state
    sw = _ensure_swap_defaults(st)
    flags = "".join(a.lstrip("-") for a in args if a.startswith("-") and not a.startswith("--"))
    total_mem = 16 * 1024 * 1024
    used_mem, shared, cache = 1_288_000, 18_000, 2_104_000
    free_mem = total_mem - used_mem - cache
    avail = free_mem + cache - 200_000
    stot = swap_total_kb(st)
    sused = sum(a["used_kb"] for a in sw["active"])

    def cell(kb: int) -> str:
        if "h" in flags or "--human" in args:
            b = kb * 1024
            return f"{b / GIB:.1f}Gi" if b >= GIB else f"{b / MIB:.0f}Mi" if b >= MIB else f"{kb}Ki"
        if "m" in flags:
            return str(kb // 1024)
        if "g" in flags:
            return str(kb // 1024 // 1024)
        if "b" in flags:
            return str(kb * 1024)
        return str(kb)
    hdr = "               total        used        free      shared  buff/cache   available"
    mem = f"Mem:    {cell(total_mem):>12}{cell(used_mem):>12}{cell(free_mem):>12}{cell(shared):>12}{cell(cache):>12}{cell(avail):>12}"
    swp = f"Swap:   {cell(stot):>12}{cell(sused):>12}{cell(stot - sused):>12}"
    return ok(f"{hdr}\n{mem}\n{swp}")


def swap_boot(state) -> None:
    """Reboot: swap is whatever /etc/fstab lists (`swapon -a` at boot); hand-made swap is gone."""
    from . import lw_boot
    sw = swaps(state)
    sw["active"] = []
    sw["init"] = True
    for e in lw_boot.fstab_entries(state):
        if e["fstype"] == "swap" and "noauto" not in e["opts"]:
            _swapon_one(state, e["dev"])


# =========================================================================== ulimit / limits.conf
LIMIT_KEYS = {"c": ("core", 0), "d": ("data", "unlimited"), "e": ("nice", 0), "f": ("fsize", "unlimited"), "i": ("sigpending", 62862), "l": ("memlock", 8192),
              "m": ("rss", "unlimited"), "n": ("nofile", 1024), "q": ("msgqueue", 819200), "r": ("rtprio", 0), "s": ("stack", 8192), "t": ("cpu", "unlimited"),
              "u": ("nproc", 62862), "v": ("as", "unlimited"), "x": ("locks", "unlimited")}
HARD_DEFAULT = {"nofile": 524288}


def _limits_rules(state) -> list[tuple]:
    files = ["/etc/security/limits.conf"] + [f"/etc/security/limits.d/{n}" for n in children(state, "/etc/security/limits.d") if n.endswith(".conf")]
    rules = []
    for f in files:
        for raw in (state.read_file(f) or "").splitlines():
            ln = raw.split("#", 1)[0].split()
            if len(ln) == 4:
                rules.append((ln[0], ln[1], ln[2], ln[3]))
    return rules


def limit_for(state, user: str, item: str, kind: str):
    """Value of `item` ('soft' or 'hard') for a login session of `user` as PAM would set it."""
    from .lw_core import user_groups
    _u, _g, groups = user_groups(state, user)
    soft_default = {k: v for _s, (k, v) in LIMIT_KEYS.items()}.get(item, "unlimited")
    val = {"soft": soft_default, "hard": HARD_DEFAULT.get(item, "unlimited")}
    for dom, typ, it, v in _limits_rules(state):
        if it != item:
            continue
        if not (dom == "*" or dom == user or (dom.startswith("@") and dom[1:] in groups)):
            continue
        for kd in ("soft", "hard"):
            if typ in (kd, "-"):
                val[kd] = v if not v.isdigit() else int(v)
    if kind == "soft" and isinstance(val["soft"], int) and isinstance(val["hard"], int) and val["soft"] > val["hard"]:
        val["soft"] = val["hard"]
    return val[kind]


def cmd_ulimit(shell, args):
    st = shell.state
    kind = "hard" if any(a in ("-H",) or (a.startswith("-") and "H" in a[1:] and not a.startswith("--")) for a in args) and not any("S" in a[1:] for a in args if a.startswith("-")) else "soft"
    flags = "".join(a.lstrip("-") for a in args if a.startswith("-"))
    letters = [c for c in flags if c in LIMIT_KEYS]
    if "a" in flags:
        lines = []
        for c, (name, _d) in LIMIT_KEYS.items():
            v = limit_for(st, st.current_user, name, kind)
            lines.append(f"{name:<22}(-{c}) {v}")
        return ok("\n".join(lines))
    if not letters:
        return ok("unlimited")
    vals = [a for a in args if not a.startswith("-")]
    if vals:
        new = vals[0]
        name = LIMIT_KEYS[letters[0]][0]
        hard = limit_for(st, st.current_user, name, "hard")
        if isinstance(hard, int) and new.isdigit() and int(new) > hard:
            return fail(f"bash: ulimit: {LIMIT_KEYS[letters[0]][0].replace('nofile', 'open files')}: cannot modify limit: Operation not permitted", 1)
        return ok("")
    return ok("\n".join(str(limit_for(st, st.current_user, LIMIT_KEYS[c][0], kind)) for c in letters))


# =========================================================================== systemd timers
CAL_SHORT = {"minutely": "*-*-* *:*:00", "hourly": "*-*-* *:00:00", "daily": "*-*-* 00:00:00", "weekly": "Mon *-*-* 00:00:00",
             "monthly": "*-*-01 00:00:00", "quarterly": "*-01,04,07,10-01 00:00:00", "yearly": "*-01-01 00:00:00", "annually": "*-01-01 00:00:00"}
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def parse_calendar(expr: str):
    """Returns (normalized string, predicate over datetime) or raises ValueError."""
    e = expr.strip()
    if not e:
        raise ValueError("empty")
    if e in CAL_SHORT:
        e = CAL_SHORT[e]
    toks = e.split()
    dow = None
    date_part, time_part = None, None
    for t in toks:
        if re.fullmatch(r"(?i)(mon|tue|wed|thu|fri|sat|sun)([a-z]*)(?:(?:\.\.|,)(mon|tue|wed|thu|fri|sat|sun)[a-z]*)*", t):
            dow = t
        elif re.fullmatch(r"[\d*]+(?:[,/][\d*]+)*-[\d*]+(?:[,/][\d*]+)*(?:-[\d*]+(?:[,/][\d*]+)*)?", t) and "-" in t and ":" not in t:
            date_part = t
        elif re.fullmatch(r"[\d*]+(?:[,/.][\d*]+)*:[\d*]+(?:[,/][\d*]+)*(?::[\d*]+(?:[,/][\d*]+)*)?", t):
            time_part = t
        else:
            raise ValueError(t)
    if date_part is None and time_part is None and dow is None:
        raise ValueError(e)
    dows = set(range(7))
    if dow:
        names = [d.lower()[:3] for d in re.split(r"\.\.|,", dow)]
        idx = [DAYS.index(n.capitalize()) for n in names]
        if ".." in dow:
            dows = set(range(idx[0], idx[1] + 1)) if idx[0] <= idx[1] else set(range(idx[0], 7)) | set(range(0, idx[1] + 1))
        else:
            dows = set(idx)
    hh, mm, ss = "*", "00", "00"
    if time_part:
        parts = time_part.split(":")
        hh, mm = parts[0], parts[1]
        ss = parts[2] if len(parts) > 2 else "00"
    elif not date_part:
        hh, mm, ss = "00", "00", "00"
    elif date_part and not time_part:
        hh, mm, ss = "00", "00", "00"
    dp = (date_part or "*-*-*").split("-")
    if len(dp) == 2:
        dp = ["*"] + dp
    y, mo, d = dp

    def match(field: str, value: int, lo: int = 0) -> bool:
        if field == "*":
            return True
        for piece in field.split(","):
            if "/" in piece:
                base, step = piece.split("/")
                start = lo if base == "*" else int(base)
                if value >= start and (value - start) % int(step) == 0:
                    return True
            elif piece.isdigit() and int(piece) == value:
                return True
        return False

    def pred(t: _dt.datetime) -> bool:
        return (t.weekday() in dows and match(y, t.year) and match(mo, t.month, 1) and match(d, t.day, 1) and match(hh, t.hour) and match(mm, t.minute)
                and match(ss, t.second))
    dn = (dow + " ") if dow else ""
    norm = f"{dn}{y}-{mo.zfill(2) if mo.isdigit() else mo}-{d.zfill(2) if d.isdigit() else d} {hh.zfill(2) if hh.isdigit() else hh}:{mm.zfill(2) if mm.isdigit() else mm}:{ss.zfill(2) if ss.isdigit() else ss}"
    return norm, pred


def next_elapse(pred, after: _dt.datetime, limit_days: int = 400) -> Optional[_dt.datetime]:
    t = after.replace(second=0, microsecond=0) + _dt.timedelta(minutes=1)
    for _ in range(limit_days * 24 * 60):
        for s in (0,):
            c = t.replace(second=s)
            if pred(c):
                return c
        t += _dt.timedelta(minutes=1)
    return None


def _now(state) -> _dt.datetime:
    from .lw_misc import local_now
    return local_now(state).replace(tzinfo=None)


def timer_info(state, name: str) -> dict:
    """Parse /etc/systemd/system|/usr/lib/systemd/system/<name>.timer."""
    from . import lw_sys
    text = None
    for d in ("/etc/systemd/system", "/usr/lib/systemd/system"):
        t = state.read_file(f"{d}/{name}.timer")
        if t is not None:
            text, path = t, f"{d}/{name}.timer"
            break
    if text is None:
        return {"exists": False}
    sections, err = lw_sys.parse_unit(text)
    t = sections.get("Timer", {})
    info = {"exists": True, "path": path, "text": text, "err": err, "cal": [], "bad": [], "persistent": (t.get("Persistent") or ["false"])[-1].lower() in ("true", "yes", "1", "on"),
            "unit": (t.get("Unit") or [name + ".service"])[-1], "install": sections.get("Install", {}), "boot": (t.get("OnBootSec") or [None])[-1],
            "active_sec": (t.get("OnUnitActiveSec") or [None])[-1], "desc": (sections.get("Unit", {}).get("Description") or [name])[-1]}
    for v in t.get("OnCalendar", []):
        try:
            info["cal"].append((v,) + parse_calendar(v))
        except ValueError:
            info["bad"].append(v)
    return info


def timers_state(state) -> dict:
    d = lx(state).setdefault("timers", {})
    return d  # name -> {"enabled": bool, "active": bool}


def timer_unit_names(state) -> list[str]:
    names = set(timers_state(state))
    for d in ("/etc/systemd/system", "/usr/lib/systemd/system"):
        for n in children(state, d):
            if n.endswith(".timer"):
                names.add(n[:-6])
    return sorted(names)


def timer_cmd(shell, verb: str, name: str, flags: list[str]):
    st = shell.state
    ts = timers_state(st)
    info = timer_info(st, name)
    if not info["exists"]:
        return fail(f"Failed to {verb} {name}.timer: Unit {name}.timer not found." if verb in ("start", "stop", "restart", "enable", "disable") else f"Unit {name}.timer could not be found.", 1 if verb != "status" else 4)
    rec = ts.setdefault(name, {"enabled": False, "active": False})
    from . import lw_sys
    if verb in ("start", "restart"):
        if info["bad"] and not info["cal"] and not info["boot"] and not info["active_sec"]:
            lw_sys.jlog(st, name, "systemd[1]", f"/etc/systemd/system/{name}.timer: Failed to parse calendar specification, ignoring: {info['bad'][0]}", 4)
            lw_sys.jlog(st, name, "systemd[1]", f"{name}.timer: Timer unit lacks value setting. Refusing.", 3)
            lw_sys.jlog(st, name, "systemd[1]", f"Failed to start {info['desc']}.", 3)
            rec["active"] = False
            return fail(f"Failed to start {name}.timer: Unit {name}.timer has a bad unit file setting.\nSee system logs and 'systemctl status {name}.timer' for details.", 1)
        rec["active"] = True
        return ok("")
    if verb == "stop":
        rec["active"] = False
        return ok("")
    if verb == "enable":
        wb = info["install"].get("WantedBy")
        if not wb:
            return ok("The unit files have no installation config (WantedBy=, RequiredBy=, Also=,\nAlias= settings in the [Install] section, and DefaultInstance= for template units).\n"
                      "This means they are not meant to be enabled or disabled using systemctl.")
        rec["enabled"] = True
        out = f"Created symlink /etc/systemd/system/{wb[-1]}.wants/{name}.timer → {info['path']}."
        if "--now" in flags:
            r = timer_cmd(shell, "start", name, [])
            if r.code:
                return CmdOut(out + "\n" + str(r), r.code)
        return ok(out)
    if verb == "disable":
        rec["enabled"] = False
        if "--now" in flags:
            rec["active"] = False
        return ok(f"Removed /etc/systemd/system/timers.target.wants/{name}.timer.")
    if verb in ("is-active", "is-enabled"):
        if verb == "is-active":
            return CmdOut("active" if rec["active"] else "inactive", 0 if rec["active"] else 3)
        return CmdOut("enabled" if rec["enabled"] else "disabled", 0 if rec["enabled"] else 1)
    if verb == "cat":
        return ok(f"# {info['path']}\n" + info["text"].rstrip("\n"))
    if verb == "status":
        act = "active (waiting)" if rec["active"] else "inactive (dead)"
        lines = [f"{'●' if rec['active'] else '○'} {name}.timer - {info['desc']}",
                 f"     Loaded: loaded ({info['path']}; {'enabled' if rec['enabled'] else 'disabled'}; preset: disabled)",
                 f"     Active: {act}"]
        if rec["active"]:
            nxt = _next_for(st, info)
            lines.append(f"    Trigger: {nxt.strftime('%a %Y-%m-%d %H:%M:%S %Z') if nxt else 'n/a'}")
            lines.append(f"   Triggers: ● {info['unit']}")
        return ok("\n".join(lines))
    return None


def _next_for(state, info: dict) -> Optional[_dt.datetime]:
    now = _now(state)
    cands = []
    for _v, _n, pred in info["cal"]:
        n = next_elapse(pred, now)
        if n:
            cands.append(n)
    return min(cands) if cands else None


def cmd_list_timers(shell, args):
    st = shell.state
    ts = timers_state(st)
    now = _now(st)
    rows = [["NEXT", "LEFT", "LAST", "PASSED", "UNIT", "ACTIVATES"]]
    for name in timer_unit_names(st):
        rec = ts.get(name, {})
        if not rec.get("active"):
            continue
        info = timer_info(st, name)
        nxt = _next_for(st, info)
        if nxt is None:
            continue
        delta = nxt - now
        hrs = int(delta.total_seconds() // 3600)
        left = f"{hrs}h left" if hrs < 48 else f"{delta.days} days left"
        rows.append([nxt.strftime("%a %Y-%m-%d %H:%M:%S UTC"), left, "n/a", "n/a", f"{name}.timer", info["unit"]])
    if len(rows) == 1:
        return ok("0 timers listed.\nPass --all to see loaded but inactive timers, too.")
    w = [max(len(r[i]) for r in rows) for i in range(6)]
    body = "\n".join("  ".join(c.ljust(w[i]) for i, c in enumerate(r)).rstrip() for r in rows)
    return ok(body + f"\n\n{len(rows) - 1} timers listed.\nPass --all to see loaded but inactive timers, too.")


def cmd_systemd_analyze(shell, args):
    st = shell.state
    words = [a for a in args if not a.startswith("-")]
    verb = words[0] if words else "time"
    if verb == "calendar":
        if len(words) < 2:
            return fail("Expects at least one calendar specification.", 1)
        out = []
        for expr in words[1:]:
            try:
                norm, pred = parse_calendar(expr)
            except ValueError:
                return fail(f"Failed to parse calendar specification '{expr}': Invalid argument", 1)
            nxt = next_elapse(pred, _now(st))
            out.append(f"  Original form: {expr}\nNormalized form: {norm}\n    Next elapse: {nxt.strftime('%a %Y-%m-%d %H:%M:%S UTC') if nxt else 'never'}\n"
                       f"       (in UTC): {nxt.strftime('%a %Y-%m-%d %H:%M:%S UTC') if nxt else 'never'}\n       From now: {_rel(nxt - _now(st)) if nxt else 'never'}")
        return ok("\n\n".join(out))
    if verb == "verify":
        issues = []
        for f in words[1:]:
            text = st.read_file(ap(st, f))
            if text is None:
                issues.append(f"Failed to load {f}: No such file or directory")
                continue
            for ln_no, ln in enumerate(text.splitlines(), 1):
                m = re.match(r"\s*OnCalendar=(.*)", ln)
                if m:
                    try:
                        parse_calendar(m.group(1))
                    except ValueError:
                        issues.append(f"{f}:{ln_no}: Failed to parse calendar specification, ignoring: {m.group(1).strip()}")
        return CmdOut("\n".join(issues), 1 if issues else 0)
    if verb in ("time", "blame", "critical-chain"):
        b = lx(st).get("boot", {})
        if verb == "time":
            return ok("Startup finished in 1.812s (kernel) + 4.205s (initrd) + 9.481s (userspace) = 15.499s\nmulti-user.target reached after 9.447s in userspace.")
        started = [s for s in sorted(st.services) if st.services[s].active == "active"]
        return ok("\n".join(f"{(1200 + 237 * i) / 1000:.3f}s {s}.service" for i, s in enumerate(started[::-1])))
    return fail(f"Unknown command '{verb}'.", 1)


def _rel(d: _dt.timedelta) -> str:
    s = int(d.total_seconds())
    days, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    bits = ([f"{days}d"] if days else []) + ([f"{h}h"] if h else []) + ([f"{m}min"] if m else []) + ([f"{s}s"] if s and not days else [])
    return " ".join(bits) or "0"


# =========================================================================== CA trust store
ANCHOR_DIR = "/etc/pki/ca-trust/source/anchors"
BUNDLE = "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem"


def ca_cn(pem: str) -> Optional[str]:
    m = re.search(r"CN=([^,\n]+)", pem or "")
    return m.group(1).strip() if m else None


def trusted_cas(state) -> set[str]:
    """CA common names in the extracted bundle (what curl and openssl use)."""
    names = {"Red Hat Enterprise Linux CA", "DigiCert Global Root G2", "ISRG Root X1", "GlobalSign Root CA"}
    names |= set(lx(state).get("trust_extracted", []))
    return names


def cmd_update_ca_trust(shell, args):
    st = shell.state
    if st.current_user != "root":
        return fail("update-ca-trust: Permission denied", 1)
    words = [a for a in args if not a.startswith("-")]
    if words and words[0] not in ("extract", "enable", "disable", "check"):
        return fail("Usage: update-ca-trust [extract] [force]", 1)
    names = []
    for n in children(st, ANCHOR_DIR):
        if n.endswith((".pem", ".crt", ".cer")):
            pem = st.read_file(f"{ANCHOR_DIR}/{n}") or ""
            if "BEGIN CERTIFICATE" not in pem:
                continue
            cn = ca_cn(pem)
            if cn:
                names.append(cn)
    lx(st)["trust_extracted"] = names
    st.write_file(BUNDLE, "# extracted trust bundle\n" + "\n".join(f"# {n}" for n in sorted(trusted_cas(st))) + "\n")
    return ok("")


def cmd_trust(shell, args):
    st = shell.state
    if args[:1] == ["list"]:
        return ok("\n".join(f"pkcs11:id=%{hashlib.md5(n.encode()).hexdigest()[:8]};type=cert\n    type: certificate\n    label: {n}\n    trust: anchor\n    category: authority\n"
                            for n in sorted(trusted_cas(st))))
    return fail("trust: only `trust list` is available in this lab terminal", 1)


# =========================================================================== journald storage
def journald_setting(state, key: str, default: str = "") -> str:
    """Last assignment of `key` in journald.conf and its drop-ins (a drop-in sorts after the main file)."""
    val = default
    files = ["/etc/systemd/journald.conf"] + [f"/etc/systemd/journald.conf.d/{n}" for n in children(state, "/etc/systemd/journald.conf.d") if n.endswith(".conf")]
    for f in files:
        for ln in (state.read_file(f) or "").splitlines():
            m = re.match(rf"\s*{key}\s*=\s*(\S+)", ln)
            if m:
                val = m.group(1)
    return val


def journald_storage(state) -> str:
    """'persistent', 'volatile', 'auto' or 'none' from journald.conf and drop-ins (the last assignment wins)."""
    return journald_setting(state, "Storage", "auto").lower()


def journald_is_persistent(state) -> bool:
    st = journald_storage(state)
    if st == "persistent":
        return True
    if st in ("volatile", "none"):
        return False
    return "/var/log/journal" in state.vfs


# =========================================================================== registry
def _chain(*fns):
    def run(shell, args):
        for fn in fns:
            r = fn(shell, args)
            if r is not None:
                return r
        return None
    return run


HANDLERS = {
    "ss": cmd_ss, "netstat": cmd_netstat, "fallocate": cmd_fallocate, "dd": cmd_dd, "mkswap": cmd_mkswap, "swapon": cmd_swapon, "swapoff": cmd_swapoff,
    "free": cmd_free, "ulimit": cmd_ulimit, "systemd-analyze": cmd_systemd_analyze, "update-ca-trust": cmd_update_ca_trust, "trust": cmd_trust,
}
_ = (math, UsageErr, exists, parse_opts, time, mode_of)
