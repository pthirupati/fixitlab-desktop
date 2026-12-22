"""Boot epoch, processes and reboot semantics of the graded Windows model.

One rule set, applied by every path that restarts a host (Restart-Computer, shutdown /r, the Start menu, the GUI):

  * A reboot starts a NEW BOOT EPOCH: `host["boot"] = {"at": <epoch>, "count": n}`. Uptime, `systeminfo` "System Boot Time",
    `Win32_OperatingSystem.LastBootUpTime`, `Get-ComputerInfo.OsLastBootUpTime` and event 6005/6006/6009/12/1074 all derive from it.
  * Services come up per their StartType: Automatic first, Automatic (Delayed Start) after them, Manual and Disabled stay stopped.
    Dependencies, logon failures and a disabled dependency are evaluated at boot with the same rules as Start-Service, and the
    Service Control Manager events 7000/7001/7038 are written.
  * Volatile state is lost: running processes that nothing restarts, the DNS client cache, the ARP cache, PowerShell session variables,
    the working directory, interactive logons, the applied-Group-Policy snapshot (refreshed at boot), pending-reboot flags.
  * Persistent state survives: files, registry, Active Directory, service configuration, firewall rules, event logs, installed updates.
  * Remote hosts are unreachable for ~90 simulated seconds after a restart.

Nothing here measures a real machine; durations and event texts follow the documented behaviour of Windows Server 2022.
"""

from __future__ import annotations

import hashlib

from . import windows_model as m

REBOOT_DOWNTIME_S = 90
BOOT_TO_UP_S = 35

# callables(world, win, host_name, host_obj) run at the end of boot (lab families register their own volatile/startup behaviour)
BOOT_HOOKS: list = []

UPTIME_DAYS = {"DC01": 41, "DC02": 41, "FS01": 23, "WIN-SRV-APP01": 9, "DHCP01": 17, "WS-ENG-04": 3, "ADMIN-WS01": 2}


def seed_boot(win: dict) -> None:
    for name, h in win["hosts"].items():
        if not h.get("boot") or (h["boot"].get("count", 0) == 0 and name in UPTIME_DAYS):
            h["boot"] = {"at": win["clock"] - UPTIME_DAYS.get(name, 12) * m.DAY - 3600 * (len(name) % 7), "count": 0}


def ensure_boot(win: dict, host: str) -> dict:
    h = m.host_obj(win, host)
    return h.setdefault("boot", {"at": win["clock"] - 12 * m.DAY, "count": 0})


def uptime_seconds(win: dict, host: str) -> float:
    return max(0.0, win["clock"] - ensure_boot(win, host)["at"])


def uptime_text(win: dict, host: str) -> str:
    s = int(uptime_seconds(win, host))
    d, rem = divmod(s, 86400)
    hh, rem = divmod(rem, 3600)
    mm, ss = divmod(rem, 60)
    return f"{d} Days, {hh} Hours, {mm} Minutes, {ss} Seconds"


# ── processes ───────────────────────────────────────────────────────────────────

_BASE_PROCS = [
    # name, cpu_s_per_day, ws_mb, user, protected, critical
    ("System", 90, 0.1, "NT AUTHORITY\\SYSTEM", True, True),
    ("Registry", 5, 60, "NT AUTHORITY\\SYSTEM", True, True),
    ("smss", 0.2, 1, "NT AUTHORITY\\SYSTEM", True, True),
    ("csrss", 40, 5, "NT AUTHORITY\\SYSTEM", True, True),
    ("wininit", 0.1, 5, "NT AUTHORITY\\SYSTEM", True, True),
    ("services", 30, 9, "NT AUTHORITY\\SYSTEM", True, True),
    ("lsass", 60, 38, "NT AUTHORITY\\SYSTEM", True, True),
    ("winlogon", 0.5, 11, "NT AUTHORITY\\SYSTEM", True, True),
    ("svchost", 60, 14, "NT AUTHORITY\\SYSTEM", False, False),
    ("svchost", 120, 42, "NT AUTHORITY\\NETWORK SERVICE", False, False),
    ("svchost", 20, 11, "NT AUTHORITY\\LOCAL SERVICE", False, False),
    ("dwm", 90, 55, "Window Manager\\DWM-1", True, True),
    ("spoolsv", 3, 12, "NT AUTHORITY\\SYSTEM", False, False),
    ("MsMpEng", 300, 190, "NT AUTHORITY\\SYSTEM", False, False),
    ("explorer", 20, 90, "CORP\\Administrator", False, False),
]


def _pid(host: str, key: str, taken: set[int]) -> int:
    n = int.from_bytes(hashlib.blake2b(f"{host}|{key}".encode(), digest_size=4).digest(), "big")
    pid = 4 + (n % 9000) * 4
    while pid in taken:
        pid += 4
    taken.add(pid)
    return pid


def resolve_service_exe(h: dict, binary: str) -> str:
    """The file the Service Control Manager would really execute for ImagePath `binary` (the unquoted-path search order)."""
    b = (binary or "").strip()
    fs = h.get("fs", {})
    exists = lambda p: any(k.lower() == p.lower() for k in fs)  # noqa: E731
    if b.startswith('"'):
        end = b.find('"', 1)
        p = b[1:end] if end > 0 else b[1:]
        return p if exists(p) else ""
    if exists(b):
        return b
    words = b.split(" ")
    for i in range(1, len(words) + 1):
        cand = " ".join(words[:i])
        for c in (cand, cand + ".exe"):
            if exists(c):
                return c
    return ""


def _svc_proc_name(s: dict) -> str:
    if s.get("resolved_exe"):
        return s["resolved_exe"].rsplit("\\", 1)[-1].rsplit(".", 1)[0]
    b = (s.get("binary") or "").replace('"', "")
    if b and "svchost" not in b.lower():
        return b.rsplit("\\", 1)[-1].split(" ")[0].rsplit(".", 1)[0]
    return ""


def processes(world: dict, host: str) -> list[dict]:
    """The live process list of `host`: base OS processes, one per running service with its own executable, plus lab processes."""
    win = world["win"]
    h = m.host_obj(win, host)
    boot = ensure_boot(win, host)
    up = max(1.0, win["clock"] - boot["at"])
    taken: set[int] = set()
    out: list[dict] = []
    kind = h.get("kind", "member")
    for name, cpu_day, ws, user, prot, crit in _BASE_PROCS:
        if name == "explorer" and kind == "dc":
            continue
        if name == "spoolsv":
            sp = m.find_service(world, host, "Spooler")
            if sp is None or sp["status"] != "running":
                continue
        idx = sum(1 for p in out if p["ProcessName"] == name)
        out.append({"ProcessName": name, "Id": 4 if name == "System" else _pid(host, f"{name}{idx}", taken), "CPU": round(cpu_day * up / 86400.0 + 0.4, 2), "WS": int(ws * (1 << 20)),
                    "UserName": user, "StartTime": boot["at"] + 12 + len(out), "Path": f"C:\\Windows\\System32\\{name}.exe", "protected": prot, "critical": crit,
                    "cpu_pct": 0.1, "starter": None, "svc": ""})
    for s in m.host_services(world, host):
        pn = _svc_proc_name(s)
        if pn and s["status"] == "running":
            out.append({"ProcessName": pn, "Id": _pid(host, f"svc:{s['name']}", taken), "CPU": round(0.5 + up / 3600.0, 2), "WS": 60 * (1 << 20),
                        "UserName": s.get("logon") or "NT AUTHORITY\\SYSTEM", "StartTime": s.get("started_at", boot["at"] + 40), "Path": s.get("resolved_exe") or (s.get("binary") or "").replace('"', ""),
                        "protected": False, "critical": False, "cpu_pct": s.get("cpu_pct", 0.5), "starter": {"kind": "service", "name": s["name"]}, "svc": s["name"]})
    for d in h.get("procs", []):
        if not d.get("alive", True):
            continue
        run = max(1.0, win["clock"] - d.get("start", boot["at"]))
        out.append({"ProcessName": d["name"], "Id": d.get("pid") or _pid(host, "x:" + d["name"], taken), "CPU": round(d.get("cpu_pct", 1) / 100.0 * run + 1, 2),
                    "WS": int(d.get("ws_mb", 40) * (1 << 20)), "UserName": d.get("user", "NT AUTHORITY\\SYSTEM"), "StartTime": d.get("start", boot["at"]),
                    "Path": d.get("path", f"C:\\Program Files\\{d['name']}\\{d['name']}.exe"), "protected": bool(d.get("protected")), "critical": bool(d.get("critical")),
                    "cpu_pct": d.get("cpu_pct", 1), "starter": d.get("starter"), "svc": (d.get("starter") or {}).get("name", "") if (d.get("starter") or {}).get("kind") == "service" else "",
                    "_def": d})
        taken.add(out[-1]["Id"])
    return out


def total_cpu_pct(world: dict, host: str) -> float:
    return min(100.0, round(sum(p["cpu_pct"] for p in processes(world, host)) + 2.0, 1))


def add_proc(win: dict, host: str, name: str, *, cpu_pct: float = 1.0, ws_mb: float = 40, user: str = "NT AUTHORITY\\SYSTEM", starter: dict | None = None,
             respawn_s: float | None = None, path: str = "", protected: bool = False, critical: bool = False, pid: int = 0) -> dict:
    h = m.host_obj(win, host)
    d = {"name": name, "cpu_pct": cpu_pct, "ws_mb": ws_mb, "user": user, "starter": starter, "respawn_s": respawn_s, "alive": True,
         "start": win["clock"] - 3600, "protected": protected, "critical": critical}
    if path:
        d["path"] = path
    if pid:
        d["pid"] = pid
    h.setdefault("procs", []).append(d)
    return d


def starter_active(world: dict, host: str, starter: dict | None) -> bool:
    if not starter:
        return False
    win = world["win"]
    h = m.host_obj(win, host)
    if starter["kind"] == "task":
        t = next((x for x in h.get("tasks", []) if x["name"].lower() == starter["name"].lower()), None)
        return bool(t and t.get("state") in ("Ready", "Running"))
    if starter["kind"] == "service":
        s = m.find_service(world, host, starter["name"])
        return bool(s and s["startup"] != "disabled")
    if starter["kind"] == "run":
        return starter["name"] in (h.get("run_keys") or {})
    return False


def kill_process(world: dict, host: str, proc: dict) -> str:
    """Terminate `proc`; returns '' or an error message (Windows wording)."""
    win = world["win"]
    if proc.get("critical"):
        return "Cannot stop process \"%s (%d)\" because of the following error: Access is denied" % (proc["ProcessName"], proc["Id"])
    if proc.get("protected"):
        return "Cannot stop process \"%s (%d)\" because of the following error: Access is denied" % (proc["ProcessName"], proc["Id"])
    st = proc.get("starter")
    if st and st["kind"] == "service":
        s = m.find_service(world, host, st["name"])
        if s and s["status"] == "running":
            s["status"] = "stopped"
            s["killed_at"] = win["clock"]
            m.add_event(win, host, "System", 7034, "Error", "Service Control Manager",
                        f"The {s['display']} service terminated unexpectedly.  It has done this 1 time(s).")
            if s.get("recovery_restart"):
                s["restart_at"] = win["clock"] + float(s["recovery_restart"])
        return ""
    d = proc.get("_def")
    if d is not None:
        d["alive"] = False
        d["killed_at"] = win["clock"]
    return ""


def settle_procs(world: dict) -> None:
    win = world["win"]
    for hn, h in win["hosts"].items():
        for d in h.get("procs", []):
            if d.get("alive", True) or not d.get("respawn_s") or d.get("never"):
                continue
            if win["clock"] - d.get("killed_at", 0) >= d["respawn_s"] and starter_active(world, hn, d.get("starter")):
                d["alive"] = True
                d["start"] = win["clock"]
                d.pop("pid", None)
        for s in m.host_services(world, hn):
            ra = s.get("restart_at")
            if ra and win["clock"] >= ra and s["status"] != "running":
                s["status"] = "running"
                s.pop("restart_at", None)
                if s.pop("crashed", False):
                    s["recovered_count"] = s.get("recovered_count", 0) + 1
                m.add_event(win, hn, "System", 7036, "Information", "Service Control Manager", f"The {s['display']} service entered the running state.")
            fl = s.get("flaky_at")
            if fl and win["clock"] >= fl and s["status"] == "running":
                s.pop("flaky_at", None)
                s["status"] = "stopped"
                s["crashed"] = True
                m.add_event(win, hn, "System", 7034, "Error", "Service Control Manager", f"The {s['display']} service terminated unexpectedly.  It has done this 1 time(s).")
                if s.get("recovery_restart"):
                    m.add_event(win, hn, "System", 7031, "Error", "Service Control Manager",
                                f"The {s['display']} service terminated unexpectedly.  It has done this 1 time(s).  The following corrective action will be taken in "
                                f"{int(float(s['recovery_restart']) * 1000)} milliseconds: Restart the service.")
                    s["restart_at"] = win["clock"] + float(s["recovery_restart"])


# ── reboot ──────────────────────────────────────────────────────────────────────

def is_down(win: dict, host: str) -> bool:
    h = m.host_obj(win, host)
    return bool(h and h.get("down_until") and win["clock"] < h["down_until"])


def reboot_host(world: dict, host: str, *, reason: str = "Other (Planned)", user: str | None = None, hard: bool = False, shutdown_only: bool = False, skip_shutdown: bool = False) -> dict:
    """Restart (or power off) `host`. Returns {"console": bool, "boot_at": ts}."""
    from .windows_ps import Ctx
    from .windows_ps_cmds import PSError, start_service

    win = world["win"]
    hn = m.host_name(win, host) or host
    h = m.host_obj(win, hn)
    console = hn.lower() == win["console"].lower()
    t0 = win["clock"]
    user = user or f"{m.NETBIOS}\\Administrator"
    old_boot = ensure_boot(win, hn)
    # ── shutdown side ───────────────────────────────────────────────────────────
    if skip_shutdown:
        pass
    elif hard:
        m.add_event(win, hn, "System", 41, "Critical", "Microsoft-Windows-Kernel-Power",
                    "The system has rebooted without cleanly shutting down first. This error could be caused if the system stopped responding, crashed, or lost power unexpectedly.", ts=t0 + BOOT_TO_UP_S)
        m.add_event(win, hn, "System", 6008, "Error", "EventLog",
                    f"The previous system shutdown at {m.human(t0)} on {m.human(t0)[:m.human(t0).index(' ')]} was unexpected.", ts=t0 + BOOT_TO_UP_S)
    else:
        m.add_event(win, hn, "System", 1074, "Information", "User32",
                    f"The process C:\\Windows\\system32\\shutdown.exe ({hn}) has initiated the {'power off' if shutdown_only else 'restart'} of computer {hn} on behalf of user {user} "
                    f"for the following reason: {reason}\n Reason Code: 0x80000000\n Shutdown Type: {'power off' if shutdown_only else 'restart'}\n Comment: ", ts=t0 + 1)
        m.add_event(win, hn, "System", 6006, "Information", "EventLog", "The Event log service was stopped.", ts=t0 + 12)
    # ── volatile state ──────────────────────────────────────────────────────────
    for d in h.get("procs", []):
        d["alive"] = False
        d["killed_at"] = t0
    h["arp"] = []
    h["sessions"] = []
    boot_at = t0 + (REBOOT_DOWNTIME_S - BOOT_TO_UP_S - 35)
    old_count = old_boot["count"]
    if shutdown_only:
        h["powered_off"] = True
        h["reachable"] = False
        for s in m.host_services(world, hn):
            s["status"] = "stopped"
        return {"console": console, "boot_at": None, "powered_off": True}
    h["boot"] = {"at": boot_at, "count": old_count + 1}
    h["down_until"] = t0 + REBOOT_DOWNTIME_S
    # events of the new boot
    boot_queue = [("System", 12, "Information", "Microsoft-Windows-Kernel-General", f"The operating system started at system time {m.iso(boot_at)}.000000000Z.", boot_at),
                  ("System", 6009, "Information", "EventLog", "Microsoft (R) Windows (R) 10.00. 20348  Multiprocessor Free.", boot_at + 2),
                  ("System", 6005, "Information", "EventLog", "The Event log service was started.", boot_at + 3),
                  ("System", 6013, "Information", "EventLog", f"The system uptime is {BOOT_TO_UP_S + 35} seconds.", boot_at + 70)]
    # pending-reboot flags are consumed by the boot
    for u in (world.get("updates", []) if console else []):
        if u.get("pending_reboot"):
            u["pending_reboot"] = False
    h["pending_reboot"] = []
    h["pending_file_renames"] = []
    # services come up per start type; the events they write are dated inside the boot and surface as simulated time reaches them
    ctx = Ctx(world, hn)
    n_sys = len(h["events"].setdefault("System", []))
    svcs = m.host_services(world, hn)
    for s in svcs:
        s["status"] = "stopped"
        s.pop("restart_at", None)
    now = win["clock"]
    win["clock"] = boot_at + 5
    for phase in ("automatic", "automatic-delayed"):
        for s in svcs:
            if s["startup"] != phase or s.get("never_boot"):
                continue
            try:
                start_service(ctx, hn, s)
            except PSError:
                pass
            if s["status"] == "running":
                s["started_at"] = boot_at + (20 if phase == "automatic" else 120)
                if s.get("flaky"):
                    s["flaky_at"] = boot_at + 40
        win["clock"] += 25
    win["clock"] = now
    fresh = len(h["events"]["System"]) - n_sys
    boot_events = []
    for _ in range(max(0, fresh)):
        boot_events.append(h["events"]["System"].pop(0))
    for ev in boot_events:
        h.setdefault("event_queue", []).append(("System", ev))
    for lg, eid, lvl, src, msg, ts in boot_queue:
        h.setdefault("event_queue", []).append((lg, {"id": eid, "log": lg, "level": lvl, "source": src, "ts": ts, "msg": msg, "data": {}}))
    # respawn of processes whose starter is still active (service-bound ones come back with the service)
    for d in h.get("procs", []):
        if d.get("starter") and d["starter"]["kind"] in ("task", "run") and starter_active(world, hn, d["starter"]) and d.get("on_boot", True):
            d["alive"] = True
            d["start"] = boot_at + 60
            d.pop("pid", None)
    # per-host session state
    if hn in win["computers"]:
        win["computers"][hn]["applied"] = None
        m.gpupdate(world, hn)
    if console:
        win["dns"]["cache"] = {}
        win["vars"] = {}
        win["cwd"] = "C:\\Users\\Administrator"
        sess = world.get("session")
        if sess is not None:
            sess.update(logged_in=False, locked=False, state="logged_out")
        world["rdp_sessions"] = [r for r in world.get("rdp_sessions", []) if r.get("type") == "Services"]
        win["clock"] = max(win["clock"], t0 + REBOOT_DOWNTIME_S)
        h["down_until"] = 0
        h["reachable"] = True
    for hook in BOOT_HOOKS:
        hook(world, win, hn, h)
    flush_events(win, hn)
    m.record_evidence(win, "reboot", host=hn, count=h["boot"]["count"])
    return {"console": console, "boot_at": boot_at}


def flush_events(win: dict, host: str) -> None:
    """Move queued boot events whose time has come into the host's logs."""
    h = m.host_obj(win, host)
    q = h.get("event_queue") or []
    keep = []
    for lg, ev in sorted(q, key=lambda x: x[1]["ts"]):
        if ev["ts"] <= win["clock"]:
            win["seq"] += 1
            ev["rid"] = win["seq"]
            h["events"].setdefault(lg, []).insert(0, ev)
        else:
            keep.append((lg, ev))
    h["event_queue"] = keep


def settle_hosts(world: dict) -> None:
    """Hosts that finished rebooting become reachable again."""
    win = world["win"]
    for hn, h in win["hosts"].items():
        if h.get("event_queue"):
            flush_events(win, hn)
        du = h.get("down_until")
        if du and win["clock"] >= du:
            h["down_until"] = 0
            h["reachable"] = not h.get("powered_off")
        elif du and win["clock"] < du:
            h["reachable"] = False
    settle_procs(world)
    try:
        from . import windows_ps_sys
        windows_ps_sys.settle_shutdown(world)
    except ImportError:
        pass


def rebooted_since(win: dict, host: str, ts: float) -> bool:
    b = ensure_boot(win, host)
    return b["count"] > 0 and b["at"] >= ts
