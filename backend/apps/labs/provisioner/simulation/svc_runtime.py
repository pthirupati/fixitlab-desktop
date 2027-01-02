"""Consequences of actions on the lenient base shell.

The graded Linux labs have their own world model (lw_*.py).  Every other terminal keeps services, processes, the journal,
disk usage and mounts as separate fields, so an action changed one and left the others stale.  `sync` runs around every
command and keeps them consistent: an active unit has a process (with a PID and a start time), a stopped one has none, each
change is written to the journal with the time it happened, and a reboot applies boot semantics.  Everything lives in
`state.__dict__["rt"]` (JSON-safe, saved with the session snapshot).
"""

from __future__ import annotations

import time

from .rhel_os import SimProcess

JOURNAL_MAX = 400
MAIN_COMMANDS = {
    "sshd": "/usr/sbin/sshd -D",
    "crond": "/usr/sbin/crond -n",
    "chronyd": "/usr/sbin/chronyd -F 2",
    "rsyslog": "/usr/sbin/rsyslogd -n",
    "firewalld": "/usr/sbin/firewalld --nofork --nopid",
    "nginx": "nginx: master process /usr/sbin/nginx",
    "httpd": "/usr/sbin/httpd -DFOREGROUND",
    "docker": "/usr/bin/dockerd",
}
PROCESS_NAMES = {"rsyslog": "rsyslogd"}


def applies(state) -> bool:
    return not state.__dict__.get("lx", {}).get("active")


def rt(state) -> dict:
    d = state.__dict__.get("rt")
    if d is None:
        d = state.__dict__["rt"] = {"boot": None, "units": {}, "journal": []}
    return d


def stamp(ts: float, fmt: str = "%b %d %H:%M:%S") -> str:
    return time.strftime(fmt, time.gmtime(ts))


def note(state, unit: str, ident: str, msg: str, ts: float | None = None) -> None:
    """Record one journal entry (and its /var/log/messages line) at the time it happened."""
    ts = time.time() if ts is None else ts
    journal = rt(state)["journal"]
    journal.append([ts, unit, ident, msg])
    del journal[:-JOURNAL_MAX]
    path = "/var/log/messages"
    current = state.read_file(path) or ""
    if len(current) < 200_000:
        state.write_file(path, f"{current}{stamp(ts, '%b %e %H:%M:%S')} {state.hostname} {ident}: {msg}\n")


def _proc_name(command: str) -> str:
    words = command.split()
    return words[0].rsplit("/", 1)[-1].rstrip(":") if words else ""


def _matching(state, unit: str) -> list[int]:
    names = {unit, PROCESS_NAMES.get(unit, unit)}
    return [p.pid for p in state.processes if _proc_name(p.command) in names]


def _new_pid(state) -> int:
    used = {p.pid for p in state.processes}
    pid = max(state.pid_counter, 900) + 7
    while pid in used:
        pid += 1
    state.pid_counter = pid
    return pid


def _spawn(state, unit: str) -> list[int]:
    pids = _matching(state, unit)
    if pids:
        return pids
    pid = _new_pid(state)
    state.processes.append(SimProcess(pid, "root", 0.0, 0.2, MAIN_COMMANDS.get(unit, f"/usr/sbin/{unit}")))
    pids = [pid]
    if unit == "nginx":
        worker = _new_pid(state)
        state.processes.append(SimProcess(worker, "nginx", 0.0, 0.2, "nginx: worker process"))
        pids.append(worker)
    return pids


def _kill(state, pids: list[int]) -> None:
    state.processes = [p for p in state.processes if p.pid not in pids]


def _description(state, unit: str) -> str:
    svc = state.services.get(unit)
    return (svc.description if svc else "") or unit


def _transition(state, unit: str, rec: dict, new: str) -> None:
    desc, now = _description(state, unit), time.time()
    if new == "active":
        rec["pids"] = _spawn(state, unit)
        note(state, unit, "systemd[1]", f"Starting {desc}...")
        note(state, unit, f"{unit}[{rec['pids'][0]}]", "Server startup complete.")
        note(state, unit, "systemd[1]", f"Started {desc}.")
    else:
        _kill(state, rec.get("pids") or [])
        rec["pids"] = []
        if new == "failed":
            note(state, unit, "systemd[1]", f"{unit}.service: Failed with result 'exit-code'.")
            note(state, unit, "systemd[1]", f"Failed to start {desc}.")
        else:
            note(state, unit, "systemd[1]", f"Stopping {desc}...")
            note(state, unit, "systemd[1]", f"{unit}.service: Deactivated successfully.")
            note(state, unit, "systemd[1]", f"Stopped {desc}.")
    rec["active"], rec["since"] = new, now


def sync(state) -> None:
    """Bring processes and the journal in line with the service table."""
    if not applies(state):
        return
    data = rt(state)
    if data["boot"] is None:
        data["boot"] = state.boot_time
    elif abs(data["boot"] - state.boot_time) > 1:
        boot(state)
    units = data["units"]
    for unit, svc in list(state.services.items()):
        rec = units.get(unit)
        if rec is None:
            pids = _spawn(state, unit) if svc.active == "active" else []
            units[unit] = {"active": svc.active, "since": state.boot_time, "pids": pids}
        elif rec["active"] != svc.active:
            _transition(state, unit, rec, svc.active)
    for unit in [u for u in units if u not in state.services]:
        _kill(state, units.pop(unit).get("pids") or [])


def restarted(state, unit: str) -> None:
    """A restart leaves the unit active but replaces its process."""
    if not applies(state):
        return
    rec = rt(state)["units"].get(unit)
    svc = state.services.get(unit)
    if rec and svc and rec["active"] == "active" and svc.active == "active":
        _kill(state, rec["pids"])
        desc = _description(state, unit)
        note(state, unit, "systemd[1]", f"Stopping {desc}...")
        note(state, unit, "systemd[1]", f"Stopped {desc}.")
        _transition(state, unit, rec, "active")


def killed(state, pids: list[int], signal: str = "TERM") -> None:
    """The learner killed processes: a unit whose main process is gone is no longer running."""
    if not applies(state):
        return
    for unit, rec in rt(state)["units"].items():
        svc = state.services.get(unit)
        if not svc or rec["active"] != "active" or not rec["pids"] or rec["pids"][0] not in pids:
            continue
        hard = signal in ("9", "KILL", "SIGKILL")
        if hard:
            note(state, unit, "systemd[1]", f"{unit}.service: Main process exited, code=killed, status=9/KILL")
        svc.active = svc.sub_state = "failed" if hard else "inactive"
        if not hard:
            svc.sub_state = "dead"
        _transition(state, unit, rec, svc.active)


def unit_info(state, unit: str) -> tuple[int, float]:
    """(main PID or 0, time the unit entered its current state)."""
    rec = rt(state)["units"].get(unit) or {}
    pids = rec.get("pids") or []
    return (pids[0] if pids else 0), rec.get("since") or state.boot_time


def ago(since: float) -> str:
    seconds = max(0, int(time.time() - since))
    if seconds < 60:
        return f"{seconds}s ago"
    if seconds < 3600:
        return f"{seconds // 60}min {seconds % 60}s ago"
    if seconds < 86400:
        return f"{seconds // 3600}h {seconds % 3600 // 60}min ago"
    return f"{seconds // 86400} days ago"


def start_time(state, pid: int) -> str:
    for rec in rt(state)["units"].values():
        if pid in (rec.get("pids") or []):
            return stamp(rec["since"], "%H:%M")
    return stamp(state.boot_time, "%H:%M")


def boot(state) -> None:
    """Apply what a reboot does: enabled units start, others stay down, runtime-only settings are lost."""
    data = rt(state)
    data["boot"] = state.boot_time
    data["journal"] = []
    if data.get("kernel_pending"):  # a kernel installed by an update is the one that boots next
        state.kernel = data.pop("kernel_pending")
    from . import kmod
    data["modules"] = kmod.boot_list(state)  # what was only modprobed is gone
    for unit, rec in data["units"].items():
        _kill(state, rec.get("pids") or [])
    data["units"] = {}
    state.processes = [p for p in state.processes if p.pid == 1]
    state.pid_counter = 640
    for unit, svc in state.services.items():
        if svc.loaded == "masked" or svc.enabled != "enabled":
            svc.active, svc.sub_state = "inactive", "dead"
        elif svc.active == "inactive":
            svc.active, svc.sub_state = "active", "running"
    jobs = getattr(state, "jobs", None)
    if isinstance(jobs, list):
        jobs.clear()
    firewall = getattr(state, "firewall", None)
    if firewall is not None:
        firewall.reload()
    sysctl = getattr(state, "sysctl", None)
    if sysctl is not None:
        del state.sysctl
    config = state.read_file("/etc/selinux/config") or ""
    mode = next((ln.split("=", 1)[1].strip() for ln in config.splitlines() if ln.startswith("SELINUX=")), "enforcing")
    state.selinux_mode = mode.capitalize()
    # Addresses added with `ip addr add` live only until the next boot.
    for name, added in data.pop("added_addrs", {}).items():
        iface = state.network_ifs.get(name)
        if iface:
            iface["addrs"] = [a for a in iface.get("addrs", []) if a not in added]
    for iface in state.network_ifs.values():
        iface["up"] = True
    fstab = state.read_file("/etc/fstab") or ""
    persisted = {c[1] for c in (ln.split() for ln in fstab.splitlines()) if len(c) > 1 and not c[0].startswith("#")}
    for mountpoint in [m for m in data.pop("manual_mounts", []) if m not in persisted]:
        info = state.mounts.pop(mountpoint, None)
        if info:
            hide(state, mountpoint, info.get("device", ""))
    note(state, "kernel", "kernel", f"Linux version {state.kernel}", ts=state.boot_time)
    note(state, "systemd", "systemd[1]", "Reached target Multi-User System.", ts=state.boot_time)
    sync(state)


# --- mounts: files written to a filesystem live on its device, not in the directory --------------------------------------

def _under(state, mountpoint: str) -> list[str]:
    prefix = mountpoint.rstrip("/") + "/"
    return [p for p in state.vfs if p.startswith(prefix)]


def hide(state, mountpoint: str, device: str) -> None:
    stash = rt(state).setdefault("volumes", {})
    stash[device] = {p[len(mountpoint):]: state.vfs.pop(p) for p in _under(state, mountpoint)}


def show(state, mountpoint: str, device: str) -> None:
    for tail, node in rt(state).setdefault("volumes", {}).pop(device, {}).items():
        state.vfs[mountpoint.rstrip("/") + tail] = node


# --- disk usage: what the learner adds or removes changes df ------------------------------------------------------------

def _size(node) -> int:
    if not isinstance(node, dict) or node.get("type") != "file":
        return 0
    return int(node.get("reported_bytes") or len(node.get("content") or ""))


def _mount_of(state, path: str) -> str:
    best = "/"
    for mountpoint in state.mounts:
        if mountpoint.startswith("/") and len(mountpoint) > len(best) and (path + "/").startswith(mountpoint.rstrip("/") + "/"):
            best = mountpoint
    return best


def bytes_on(state, mountpoint: str) -> int:
    return sum(_size(n) for p, n in state.vfs.items()
               if not p.startswith(("/proc/", "/dev/", "/sys/")) and _mount_of(state, p) == mountpoint)


def baseline(state) -> None:
    """Remember what was on disk before the first command, so `df` moves by exactly what changed since."""
    data = rt(state)
    if "base_bytes" not in data:
        data["base_bytes"] = {"/": bytes_on(state, "/")}


def usage_delta_kb(state, mountpoint: str) -> int:
    base = rt(state).get("base_bytes", {}).get(mountpoint, 0)
    return (bytes_on(state, mountpoint) - base) // 1024


def free_kb(state, path: str) -> int:
    """Space left on the filesystem holding `path`."""
    mountpoint = _mount_of(state, state.resolve_path(path))
    for line in state.lvm.format_df().splitlines()[1:]:
        cols = line.split()
        if cols and cols[-1] == mountpoint:
            return max(0, int(cols[3]) - usage_delta_kb(state, mountpoint))
    info = state.mounts.get(mountpoint) or {}
    size = int(info.get("size_kb") or 0)
    return max(0, size - int(size * 0.03) - usage_delta_kb(state, mountpoint))
