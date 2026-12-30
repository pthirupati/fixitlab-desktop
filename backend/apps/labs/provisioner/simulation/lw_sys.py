"""systemd, journal, processes/signals, users/groups, sudoers and cron for the Linux-lab world."""
from __future__ import annotations

import re
import time
import shlex
from typing import Callable, Optional

from .lw_core import (
    CmdOut, UsageErr, ap, children, dirname, exists, fail, group_gid, is_dir, lx, mode_of, node, ok, owner_of, parse_opts,
    user_groups,
)
from .lw_fs import can, new_object, remove_node

HOST_DATE = "Oct 26"
UNIT_DIRS = ("/etc/systemd/system", "/usr/lib/systemd/system")

# unit name -> callable(state, shell) -> None | {"status": "...", "journal": [...], "result": "exit-code"}
# Labs register start-time faults that are properties of the *environment* (a port bind blocked by SELinux ...).
START_HOOKS: dict[str, Callable] = {}
RELOAD_HOOKS: dict[str, Callable] = {}  # unit -> hook(state, shell) -> None | {"status","ident","journal"}: what a SIGHUP re-read does
# virtual executables that exist on a stock RHEL host without being VFS files
VIRTUAL_EXECS = {"/usr/sbin/crond", "/usr/sbin/sshd", "/usr/sbin/chronyd", "/usr/sbin/rsyslogd", "/usr/bin/sleep",
                 "/bin/sleep", "/usr/bin/bash", "/bin/bash", "/usr/bin/python3", "/usr/bin/true", "/bin/true",
                 "/usr/sbin/auditd", "/usr/sbin/httpd", "/usr/sbin/firewalld", "/usr/bin/redis-server", "/usr/bin/cat",
                 "/usr/bin/tail", "/usr/bin/env", "/usr/sbin/NetworkManager"}


def sd(state) -> dict:
    d = lx(state).setdefault("sd", {})
    d.setdefault("loaded", {})
    d.setdefault("fail", {})
    d.setdefault("pids", {})
    d.setdefault("stopped_by_admin", [])
    return d


def journal(state) -> list:
    return lx(state).setdefault("journal", [])


def jlog(state, unit: str, ident: str, msg: str, prio: int = 6, ts: Optional[int] = None) -> None:
    j = journal(state)
    t = ts if ts is not None else (j[-1]["t"] + 1 if j else 0)
    entry = {"t": t, "unit": unit, "ident": ident, "msg": msg, "prio": prio, "b": int(lx(state).get("boot", {}).get("n", 1))}
    if ts is None and lx(state).get("live"):
        entry["w"] = time.time()  # happened while the learner was working: stamped with the host clock
    j.append(entry)
    if len(j) > 600:
        del j[:100]


def _clock(t: int) -> str:
    base = 14 * 3600 + 2 * 60  # 14:02
    s = base + int(t)
    return f"{HOST_DATE} {s // 3600 % 24:02d}:{s // 60 % 60:02d}:{s % 60:02d}"


def _stamp(e: dict) -> str:
    if e.get("w"):
        return time.strftime("%b %d %H:%M:%S", time.gmtime(e["w"]))
    return _clock(e["t"])


# --------------------------------------------------------------------------- daemons without a modelled unit file
# The base shell keeps their state; here they get the process (and therefore ps, pgrep, ss, kill) that goes with it.
PLAIN_DAEMONS = {
    "nginx": ("nginx: master process /usr/sbin/nginx", "root"), "httpd": ("/usr/sbin/httpd -DFOREGROUND", "root"),
    "sshd": ("/usr/sbin/sshd -D", "root"), "crond": ("/usr/sbin/crond -n", "root"),
    "chronyd": ("/usr/sbin/chronyd -F 2", "chrony"), "rsyslog": ("/usr/sbin/rsyslogd -n", "root"),
    "firewalld": ("/usr/bin/python3 -s /usr/sbin/firewalld --nofork --nopid", "root"),
}


def forget_daemon(state, unit: str) -> None:
    """A restart replaces the process: drop the old one so the next sync starts a new pid."""
    s = sd(state)
    if unit in s["loaded"] or not s.get("seen", {}).get(unit):
        return
    stop_unit_processes(state, unit)
    s["seen"][unit] = False


def sync_daemons(state) -> None:
    s = sd(state)
    seen = s.setdefault("seen", {})
    live = {p.pid: p for p in state.processes}
    for unit, (exe, user) in PLAIN_DAEMONS.items():
        svc = state.services.get(unit)
        if svc is None or unit in s["loaded"] or "ExecStart" in (disk_unit(state, unit)[1] or ""):
            continue
        pids = [p for p in s["pids"].get(unit, []) if p in live]
        if svc.active != "active":
            if unit == "sshd" and 412 in live:
                pids.append(412)
            for pid in pids:
                kill_pid(state, pid)
        elif not pids and not seen.get(unit):
            if unit == "sshd" and 412 in live:
                s["pids"][unit] = [412]
                lx(state).setdefault("proc", {})["412"] = {"unit": unit, "ppid": 1, "stat": "Ss", "cpu_base": 0.1, "ignore": [], "nice": 0}
            else:
                spawn_unit_process(state, unit, exe, user)
        seen[unit] = svc.active == "active"


# --------------------------------------------------------------------------- unit files
def unit_paths(unit: str) -> list[str]:
    return [f"{d}/{unit}.service" for d in UNIT_DIRS]


def disk_unit(state, unit: str) -> tuple[Optional[str], Optional[str]]:
    """(path, composite content: main file + drop-ins) of the on-disk definition."""
    main_path, main = None, None
    for p in unit_paths(unit):
        c = state.read_file(p)
        if c is not None:
            main_path, main = p, c
            break
    drop = []
    for base in ("/usr/lib/systemd/system", "/etc/systemd/system", "/etc/systemd/system.control", "/run/systemd/system"):
        d = f"{base}/{unit}.service.d"
        for nm in children(state, d):
            if nm.endswith(".conf"):
                c = state.read_file(f"{d}/{nm}")
                if c is not None:
                    drop.append(f"# drop-in {d}/{nm}\n{c}")
    if main is None and not drop:
        return None, None
    return main_path, (main or "") + ("\n" + "\n".join(drop) if drop else "")


def parse_unit(text: str) -> tuple[dict[str, dict[str, list[str]]], Optional[str]]:
    sections: dict[str, dict[str, list[str]]] = {}
    cur = None
    for i, raw in enumerate(text.split("\n"), 1):
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("["):
            if not line.endswith("]"):
                return sections, f"Invalid section header '{line}' at line {i}"
            cur = line[1:-1]
            sections.setdefault(cur, {})
            continue
        if "=" not in line:
            return sections, f"Missing '=' in assignment '{line}' at line {i}"
        if cur is None:
            return sections, f"Assignment outside of section at line {i}"
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip()
        if v == "":
            sections[cur][k] = []
        else:
            sections[cur].setdefault(k, []).append(v)
    return sections, None


def unit_exists(state, unit: str) -> bool:
    return unit in state.services or disk_unit(state, unit)[1] is not None


def props_of(state, unit: str, use_loaded: bool = True) -> dict[str, str]:
    s = sd(state)
    text = s["loaded"].get(unit) if use_loaded else None
    if text is None:
        _p, text = disk_unit(state, unit)
    if text is None:
        return {}
    sections, err = parse_unit(text)
    out: dict[str, str] = {}
    for sec, kv in sections.items():
        for k, vals in kv.items():
            out[k] = vals[-1] if vals else ""
            out[f"{sec}.{k}"] = out[k]
    return out


def exec_ok(state, path: str) -> tuple[bool, str]:
    if not path.startswith("/"):
        return False, "Executable path is not absolute"
    if path in VIRTUAL_EXECS or path in state.installed_binaries.values():
        return True, ""
    n = node(state, path)
    if n is None or n.get("type") != "file":
        return False, "No such file or directory"
    if not int(mode_of(state, path)[-3:], 8) & 0o111:
        return False, "Permission denied"
    from .lw_fs import fs_table, mount_of
    if "noexec" in str(fs_table(state).get(mount_of(state, path), {}).get("opts", "")).split(","):
        return False, "Permission denied"
    return True, ""


def effective_cpu(state, proc) -> float:
    meta = lx(state).get("proc", {}).get(str(proc.pid), {})
    base = float(meta.get("cpu_base", proc.cpu))
    unit = meta.get("unit")
    if unit:
        q = props_of(state, unit).get("CPUQuota")
        if q and q.endswith("%"):
            try:
                base = min(base, float(q[:-1]))
            except ValueError:
                pass
    return base


# --------------------------------------------------------------------------- processes
def _new_pid(state) -> int:
    state.pid_counter = max(state.pid_counter, 900) + 7 + (state.pid_counter % 5)
    return state.pid_counter


def spawn_unit_process(state, unit: str, exe_line: str, user: str) -> int:
    from .rhel_os import SimProcess
    meta = lx(state).setdefault("proc", {})
    # a lab can declare the steady-state profile of a unit's process
    prof = lx(state).get("proc_profile", {}).get(unit, {})
    pid = _new_pid(state)
    state.processes.append(SimProcess(pid, user, float(prof.get("cpu", 0.2)), float(prof.get("mem", 0.4)), exe_line))
    meta[str(pid)] = {"unit": unit, "ppid": 1, "stat": "Ss", "cpu_base": float(prof.get("cpu", 0.2)), "started": time.time(),
                      "ignore": list(prof.get("ignore", [])), "nice": 0}
    sd(state)["pids"][unit] = [pid]
    for path in prof.get("opens", []):
        lx(state).setdefault("open", []).append({"pid": pid, "path": path})
    return pid


def kill_pid(state, pid: int, release: bool = True) -> None:
    state.processes = [p for p in state.processes if p.pid != pid]
    lx(state).get("proc", {}).pop(str(pid), None)
    lx(state)["open"] = [h for h in lx(state).get("open", []) if h["pid"] != pid]
    lx(state)["deleted_open"] = [h for h in lx(state).get("deleted_open", []) if h["pid"] != pid]
    for u, pids in sd(state)["pids"].items():
        if pid in pids:
            pids.remove(pid)


def stop_unit_processes(state, unit: str) -> None:
    for pid in list(sd(state)["pids"].get(unit, [])):
        kill_pid(state, pid)
    sd(state)["pids"][unit] = []


def activate(state, shell, unit: str, *, depth: int = 0) -> tuple[bool, list[str]]:
    """Run the start path of `unit`.  Returns (started, messages for the terminal)."""
    s = sd(state)
    svc = state.services.get(unit)
    msgs: list[str] = []
    p_path, disk = disk_unit(state, unit)
    if svc is None and disk is None:
        return False, [f"Failed to start {unit}.service: Unit {unit}.service not found."]
    if svc is None:
        from .rhel_os import SimService
        svc = state.services[unit] = SimService(unit, description=unit, unit_file="")
    if svc.loaded == "masked":
        return False, [f"Failed to start {unit}.service: Unit {unit}.service is masked."]
    managed = disk is not None and "ExecStart" in (disk or "")
    if not managed and unit not in s["loaded"]:
        return True, msgs
    loaded = s["loaded"].get(unit)
    if loaded is None:
        s["loaded"][unit] = disk or ""
        loaded = disk or ""
    drift = (disk or "") != loaded
    if drift:
        msgs.append(f"Warning: The unit file, source configuration file or drop-ins of {unit}.service changed on disk. "
                    f"Run 'systemctl daemon-reload' to reload units.")
    sections, err = parse_unit(loaded)
    desc = (sections.get("Unit", {}).get("Description") or [unit])[-1]
    if err:
        jlog(state, unit, "systemd[1]", f"{unit}.service: Failed to load configuration: {err}", 3)
        return False, msgs + [f"Failed to start {unit}.service: Unit {unit}.service has a bad unit file setting."]
    unit_sec = sections.get("Unit", {})
    svc_sec = sections.get("Service", {})
    # dependencies
    for key in ("Requires", "BindsTo", "Requisite"):
        for val in unit_sec.get(key, []):
            for dep in val.split():
                dname = dep[:-8] if dep.endswith(".service") else dep
                if dep.endswith((".target", ".socket", ".mount", ".timer", ".path")):
                    continue
                dsvc = state.services.get(dname)
                if dsvc is None and disk_unit(state, dname)[1] is None:
                    jlog(state, unit, "systemd[1]", f"{unit}.service: Job for {unit}.service failed: unit {dep} not found", 3)
                    return False, msgs + [f"Failed to start {unit}.service: Unit {dep} not found."]
                if dsvc is not None and dsvc.loaded == "masked":
                    return False, msgs + [f"Failed to start {unit}.service: Unit {dep} is masked."]
                if dsvc is None or dsvc.active != "active":
                    if depth > 4:
                        return False, msgs + ["A dependency job failed (loop)."]
                    ok_dep, dmsgs = activate(state, shell, dname, depth=depth + 1)
                    if not ok_dep:
                        jlog(state, unit, "systemd[1]", f"Dependency failed for {desc}.", 3)
                        jlog(state, unit, "systemd[1]", f"{unit}.service: Job {unit}.service/start failed with result 'dependency'.", 3)
                        s["fail"][unit] = {"status": "dependency", "result": "dependency", "exec": "", "pid": 0}
                        svc.active, svc.sub_state = "failed", "failed"
                        return False, msgs + [f"A dependency job for {unit}.service failed. See 'journalctl -xe' for details."]
    for val in unit_sec.get("Wants", []):
        for dep in val.split():
            dname = dep[:-8] if dep.endswith(".service") else dep
            dsvc = state.services.get(dname)
            if dsvc is not None and dsvc.active != "active" and dsvc.loaded != "masked" and not dep.endswith((".target", ".socket")):
                activate(state, shell, dname, depth=depth + 1)
    exec_start = (svc_sec.get("ExecStart") or [""])[-1]
    stype = (svc_sec.get("Type") or ["simple"])[-1]
    jlog(state, unit, "systemd[1]", f"Starting {desc}...", 6)
    if not exec_start:
        jlog(state, unit, "systemd[1]", f"{unit}.service: Service has no ExecStart=, ExecStop=, or SuccessAction=. Refusing.", 3)
        svc.active, svc.sub_state = "failed", "failed"
        s["fail"][unit] = {"status": "bad-setting", "result": "resources", "exec": "", "pid": 0}
        return False, msgs + [f"Failed to start {unit}.service: Unit {unit}.service has a bad unit file setting."]
    exe_line = exec_start.lstrip("-@:+!")
    exe_path = exe_line.split()[0] if exe_line.split() else ""
    # EnvironmentFile
    for val in svc_sec.get("EnvironmentFile", []):
        optional = val.startswith("-")
        fpath = val.lstrip("-")
        if not optional and state.read_file(fpath) is None:
            jlog(state, unit, "systemd[1]", f"{unit}.service: Failed to load environment files: No such file or directory", 3)
            jlog(state, unit, "systemd[1]", f"{unit}.service: Failed to run 'start' task: No such file or directory", 3)
            jlog(state, unit, "systemd[1]", f"{unit}.service: Failed with result 'resources'.", 3)
            jlog(state, unit, "systemd[1]", f"Failed to start {desc}.", 3)
            svc.active, svc.sub_state = "failed", "failed"
            s["fail"][unit] = {"status": "resources", "result": "resources", "exec": exe_line, "pid": 0}
            return False, msgs + [_job_failed(unit)]
    # User= / Group= resolution happens before exec (status 217/216)
    user = (svc_sec.get("User") or ["root"])[-1]
    group = (svc_sec.get("Group") or [""])[-1]
    if user not in state.users and not user.isdigit():
        _exec_fail(state, svc, unit, desc, exe_line, "217/USER", f"Failed at step USER spawning {exe_path}: No such process")
        return False, msgs + [_job_failed(unit)]
    if group and group not in state.groups and not group.isdigit():
        _exec_fail(state, svc, unit, desc, exe_line, "216/GROUP", f"Failed at step GROUP spawning {exe_path}: No such process")
        return False, msgs + [_job_failed(unit)]
    ok_exec, why = exec_ok(state, exe_path)
    if not ok_exec:
        if why == "Executable path is not absolute":
            jlog(state, unit, "systemd[1]", f"/etc/systemd/system/{unit}.service:{_line_of(loaded, 'ExecStart')}: "
                 f"Executable path is not absolute: {exe_line}", 3)
            svc.active, svc.sub_state = "failed", "failed"
            s["fail"][unit] = {"status": "bad-setting", "result": "resources", "exec": exe_line, "pid": 0}
            return False, msgs + [f"Failed to start {unit}.service: Unit {unit}.service has a bad unit file setting."]
        _exec_fail(state, svc, unit, desc, exe_line, "203/EXEC", f"Failed at step EXEC spawning {exe_path}: {why}")
        return False, msgs + [_job_failed(unit)]
    wd = (svc_sec.get("WorkingDirectory") or [""])[-1]
    if wd and not wd.startswith("-") and not exists(state, wd):
        _exec_fail(state, svc, unit, desc, exe_line, "200/CHDIR", f"Failed at step CHDIR spawning {exe_path}: No such file or directory")
        return False, msgs + [_job_failed(unit)]
    hook = START_HOOKS.get(unit)
    if hook:
        res = hook(state, shell)
        if res:
            for line in res.get("journal", []):
                jlog(state, unit, res.get("ident", unit), line, 3)
            jlog(state, unit, "systemd[1]", f"{unit}.service: Main process exited, code=exited, status={res['status']}", 3)
            jlog(state, unit, "systemd[1]", f"{unit}.service: Failed with result 'exit-code'.", 3)
            jlog(state, unit, "systemd[1]", f"Failed to start {desc}.", 3)
            svc.active, svc.sub_state = "failed", "failed"
            s["fail"][unit] = {"status": res["status"], "result": "exit-code", "exec": exe_line, "pid": 4000}
            return False, msgs + [_job_failed(unit)]
    stop_unit_processes(state, unit)
    pid = spawn_unit_process(state, unit, exe_line, user if user in state.users else "root")
    svc.active, svc.sub_state = "active", "running" if stype != "oneshot" else "exited"
    s["fail"].pop(unit, None)
    jlog(state, unit, "systemd[1]", f"Started {desc}.", 6)
    jlog(state, unit, unit, f"{desc} started (pid {pid})", 6)
    return True, msgs


def _line_of(text: str, key: str) -> int:
    for i, ln in enumerate(text.split("\n"), 1):
        if ln.strip().startswith(key + "="):
            return i
    return 1


def _job_failed(unit: str) -> str:
    return (f"Job for {unit}.service failed because the control process exited with error code.\n"
            f"See \"systemctl status {unit}.service\" and \"journalctl -xeu {unit}.service\" for details.")


def _exec_fail(state, svc, unit, desc, exe_line, status, step_msg):
    pid = _new_pid(state)
    jlog(state, unit, "systemd[1]", f"{unit}.service: {step_msg}", 3)
    jlog(state, unit, f"(exe)[{pid}]" if False else f"({exe_line.split()[0].rsplit('/', 1)[-1]})[{pid}]",
         f"{unit}.service: {step_msg}", 3)
    jlog(state, unit, "systemd[1]", f"{unit}.service: Main process exited, code=exited, status={status}", 3)
    jlog(state, unit, "systemd[1]", f"{unit}.service: Failed with result 'exit-code'.", 3)
    jlog(state, unit, "systemd[1]", f"Failed to start {desc}.", 3)
    svc.active, svc.sub_state = "failed", "failed"
    sd(state)["fail"][unit] = {"status": status, "result": "exit-code", "exec": exe_line, "pid": pid}


def deactivate(state, unit: str, admin: bool = True) -> None:
    svc = state.services.get(unit)
    stop_unit_processes(state, unit)
    if svc:
        svc.active, svc.sub_state = "inactive", "dead"
    sd(state)["fail"].pop(unit, None)
    if admin and unit not in sd(state)["stopped_by_admin"]:
        sd(state)["stopped_by_admin"].append(unit)
    jlog(state, unit, "systemd[1]", f"Stopped {(svc.description if svc else unit)}.", 6)


# --------------------------------------------------------------------------- systemctl
def cmd_systemctl(shell, args: list[str]):
    """Return CmdOut when the unit is a modelled one (or the verb is), else None to fall through to the base shell."""
    state = shell.state
    flags = [a for a in args if a.startswith("-")]
    words = [a for a in args if not a.startswith("-")]
    verb = words[0] if words else ""
    raw_unit = words[1] if len(words) > 1 else ""
    unit = re.sub(r"\.(service)$", "", raw_unit)
    if verb == "list-timers":
        from . import lw_host
        return lw_host.cmd_list_timers(shell, args)
    if raw_unit.endswith(".timer"):
        from . import lw_host
        r = lw_host.timer_cmd(shell, verb, raw_unit[:-6], flags)
        if r is not None:
            return r
    if raw_unit.endswith((".socket", ".timer", ".target", ".mount", ".path")) and verb not in ("set-default", "isolate"):
        return None
    if verb in ("is-active", "is-enabled", "is-failed") and len(words) > 2:
        outs, codes = [], []
        for w in words[1:]:
            res = cmd_systemctl(shell, [verb, w])
            if res is None:
                text, code = shell._cmd_systemctl(["systemctl", verb, w]), state.last_exit_code  # noqa: SLF001
            else:
                text, code = str(res), res.code
            outs.append(str(text).rstrip("\n"))
            codes.append(code or 0)
        return CmdOut("\n".join(outs), 0 if 0 in codes else codes[-1])
    s = sd(state)
    known_verbs = {"start", "stop", "restart", "reload", "try-restart", "reload-or-restart", "enable", "disable", "status",
                   "is-active", "is-enabled", "is-failed", "show", "cat", "mask", "unmask", "daemon-reload", "reset-failed",
                   "set-property", "kill", "list-units", "list-unit-files", "list-dependencies", "edit", "daemon-reexec"}
    if verb == "edit":
        return fail(f"Failed to edit: systemctl edit needs an interactive editor, which this lab terminal does not provide; create "
                    f"/etc/systemd/system/{unit or 'UNIT'}.service.d/override.conf with vi/tee and run systemctl daemon-reload", 1)
    REAL_VERBS = known_verbs | {"list-sockets", "list-timers", "isolate", "show-environment", "is-system-running", "get-default", "set-default",
                                "poweroff", "reboot", "halt", "suspend", "rescue", "emergency", "preset", "revert", "link", "cancel",
                                "freeze", "thaw", "condrestart", "default", "get-default", "reload-or-try-restart", "try-reload-or-restart", "help", "status"}
    if verb and verb not in REAL_VERBS:
        return fail(f"Unknown command verb {verb}.", 1)
    if verb == "daemon-reload":
        for u in list(s["loaded"]):
            _p, text = disk_unit(state, u)
            if text is not None:
                s["loaded"][u] = text
        for u in list(state.services):
            _p, text = disk_unit(state, u)
            if text is not None and "ExecStart" in text:
                s["loaded"][u] = text
        jlog(state, "systemd", "systemd[1]", "Reloading.", 6)
        from . import lw_mount
        lw_mount.fstab_reloaded(state)
        return ok("")
    if verb in ("default", "is-system-running") or (verb == "isolate" and raw_unit in ("multi-user.target", "default.target")):
        from . import lw_boot
        bs = lx(state).get("boot", {})
        if verb == "is-system-running":
            if bs.get("emergency"):
                return CmdOut("maintenance", 1)
            failed = [u for u, sv in state.services.items() if sv.active == "failed"]
            return CmdOut("degraded" if failed else "running", 1 if failed else 0)
        res = lw_boot.leave_emergency(shell)
        if res is None:
            return ok("")
        return CmdOut(res, 1 if res else 0)
    if verb in ("get-default", "set-default"):
        valid = ("multi-user.target", "graphical.target", "rescue.target", "emergency.target")
        if verb == "get-default":
            return ok(s.get("default", "multi-user.target"))
        if not raw_unit:
            return fail("Too few arguments.", 1)
        tgt = raw_unit if raw_unit.endswith(".target") else raw_unit + ".target"
        if tgt not in valid + ("poweroff.target", "reboot.target", "runlevel3.target", "runlevel5.target"):
            return fail(f"Failed to set default target: Unit file {tgt} does not exist.", 1)
        tgt = {"runlevel3.target": "multi-user.target", "runlevel5.target": "graphical.target"}.get(tgt, tgt)
        old_t = s.get("default", "multi-user.target")
        s["default"] = tgt
        state.write_file("/etc/systemd/system/default.target", f"-> /usr/lib/systemd/system/{tgt}\n")
        return ok(f"Removed /etc/systemd/system/default.target.\nCreated symlink /etc/systemd/system/default.target → /usr/lib/systemd/system/{tgt}." if old_t != tgt
                  else f"Removed /etc/systemd/system/default.target.\nCreated symlink /etc/systemd/system/default.target → /usr/lib/systemd/system/{tgt}.")
    if not unit:
        return None
    managed = unit in s["loaded"] or (disk_unit(state, unit)[1] is not None and "ExecStart" in (disk_unit(state, unit)[1] or ""))
    if verb not in known_verbs:
        return None
    if not managed and verb not in ("set-property", "mask", "unmask", "start", "restart"):
        return None
    if not managed and verb in ("start", "restart") and unit not in START_HOOKS:
        return None
    svc = state.services.get(unit)
    if svc is None and not managed:
        return None
    if svc is None:
        from .rhel_os import SimService
        svc = state.services[unit] = SimService(unit, description=unit)
    if verb in ("start", "restart", "try-restart", "reload-or-restart") and not managed and unit not in s["loaded"]:
        # A hooked daemon without a modelled unit file: the hook may refuse the start, everything else is the base shell's.
        hook = START_HOOKS.get(unit)
        res = hook(state, shell) if hook and svc.loaded != "masked" else None
        if not res:
            return None
        for line in res.get("journal", []):
            jlog(state, unit, res.get("ident", unit), line, 3)
        jlog(state, unit, "systemd[1]", f"{unit}.service: Failed with result 'exit-code'.", 3)
        forget_daemon(state, unit)
        svc.active, svc.sub_state = "failed", "failed"
        s["fail"][unit] = {"status": res["status"], "result": "exit-code", "exec": "", "pid": 0}
        return CmdOut(_job_failed(unit), 1)
    if verb in ("start", "restart", "try-restart", "reload-or-restart"):
        if verb == "try-restart" and svc.active != "active":
            return ok("")
        if verb in ("restart", "reload-or-restart") and svc.active == "active":
            deactivate(state, unit, admin=False)
        started, msgs = activate(state, shell, unit)
        if unit in s["stopped_by_admin"] and started:
            s["stopped_by_admin"].remove(unit)
        return CmdOut("\n".join(msgs), 0 if started else 1)
    if verb == "reload":
        if svc.active != "active":
            return fail(f"Failed to reload {unit}.service: Unit {unit}.service is not loaded properly: Job type reload is not "
                        f"applicable for unit {unit}.service.", 1)
        if "ExecReload" not in props_of(state, unit):
            return fail(f"Failed to reload {unit}.service: Job type reload is not applicable for unit {unit}.service.", 1)
        rhook = RELOAD_HOOKS.get(unit)
        res = rhook(state, shell) if rhook else None
        if res:  # the daemon re-reads its configuration on SIGHUP and exits when it cannot parse it
            for line in res.get("journal", []):
                jlog(state, unit, res.get("ident", unit), line, 3)
            jlog(state, unit, "systemd[1]", f"{unit}.service: Main process exited, code=exited, status={res['status']}", 3)
            jlog(state, unit, "systemd[1]", f"{unit}.service: Failed with result 'exit-code'.", 3)
            stop_unit_processes(state, unit)
            svc.active, svc.sub_state = "failed", "failed"
            s["fail"][unit] = {"status": res["status"], "result": "exit-code", "exec": "", "pid": 4000}
        return ok("")
    if verb == "stop":
        if svc.active == "active":
            deactivate(state, unit)
        else:
            sd(state)["fail"].pop(unit, None)
            svc.active, svc.sub_state = "inactive", "dead"
        return ok("")
    if verb == "kill":
        sig = next((a.split("=", 1)[1] for a in flags if a.startswith(("--signal=", "-s="))), "SIGTERM")
        cmd_kill_unit(state, unit, sig)
        return ok("")
    if verb == "enable":
        if svc.loaded == "masked":
            return fail(f"Failed to enable unit: Unit file /etc/systemd/system/{unit}.service is masked.", 1)
        svc.enabled = "enabled"
        _p, text = disk_unit(state, unit)
        install = parse_unit(text or "")[0].get("Install", {})
        wb = (install.get("WantedBy") or ["multi-user.target"])[-1]
        out = []
        if not install.get("WantedBy") and not install.get("RequiredBy") and not install.get("Alias") and not install.get("Also"):
            out.append(f"The unit files have no installation config (WantedBy=, RequiredBy=, Also=,\nAlias= settings in the "
                       f"[Install] section, and DefaultInstance= for template units).\nThis means they are not meant to be enabled "
                       f"or disabled using systemctl.\nPossible reasons for having this kind of units are:\n"
                       f"• A unit may be statically enabled by being symlinked from another unit's\n  .wants/ or .requires/ directory.\n"
                       f"• A unit's purpose may be to act as a helper for some other unit which has\n  a requirement dependency on it.\n"
                       f"• A unit may be started when needed via activation (socket, path, timer,\n  D-Bus, udev, scripted systemctl call, ...).\n"
                       f"• In case of template units, the unit is meant to be enabled with some\n  instance name specified.")
            svc.enabled = "static"
        else:
            out.append(f"Created symlink /etc/systemd/system/{wb}.wants/{unit}.service → {_p or '/etc/systemd/system/' + unit + '.service'}.")
        if "--now" in flags:
            if svc.active == "active":
                pass
            else:
                started, msgs = activate(state, shell, unit)
                out.extend(msgs)
                return CmdOut("\n".join(out), 0 if started else 1)
        return ok("\n".join(out))
    if verb == "disable":
        svc.enabled = "disabled"
        if "--now" in flags:
            deactivate(state, unit)
        return ok(f"Removed /etc/systemd/system/multi-user.target.wants/{unit}.service.")
    if verb == "mask":
        svc.loaded, svc.enabled = "masked", "masked"
        if svc.active == "active" and "--now" in flags:
            deactivate(state, unit)
        return ok(f"Created symlink /etc/systemd/system/{unit}.service → /dev/null.")
    if verb == "unmask":
        if svc.loaded != "masked":
            return ok("")
        svc.loaded, svc.enabled = "loaded", "disabled"
        return ok(f"Removed /etc/systemd/system/{unit}.service.")
    if verb == "reset-failed":
        if svc.active == "failed":
            svc.active, svc.sub_state = "inactive", "dead"
        s["fail"].pop(unit, None)
        return ok("")
    if verb == "is-active":
        state_word = svc.active if svc.active in ("active", "failed", "activating") else "inactive"
        return CmdOut("" if {"--quiet", "-q"} & set(flags) else state_word, 0 if svc.active == "active" else 3)
    if verb == "is-failed":
        return CmdOut("failed" if svc.active == "failed" else svc.active if svc.active == "active" else "inactive",
                      0 if svc.active == "failed" else 1)
    if verb == "is-enabled":
        if svc.loaded == "masked":
            return CmdOut("masked", 1)
        return CmdOut(svc.enabled, 0 if svc.enabled in ("enabled", "static") else 1)
    if verb == "cat":
        p, text = disk_unit(state, unit)
        if text is None:
            return fail(f"No files found for {unit}.service.", 1)
        return ok((f"# {p}\n" if p else "") + text.rstrip("\n").replace("\n# drop-in", "\n\n# drop-in"))
    if verb == "set-property":
        kv = [w for w in words[2:] if "=" in w]
        if not kv:
            return fail("Failed to set unit properties on %s.service: Invalid argument" % unit, 1)
        runtime = "--runtime" in flags
        base = "/run/systemd/system.control" if runtime else "/etc/systemd/system.control"
        path = f"{base}/{unit}.service.d/50-{kv[0].split('=')[0]}.conf"
        body = "# This is a drop-in unit file extension, created via \"systemctl set-property\".\n[Service]\n" + "\n".join(kv) + "\n"
        state.write_file(path, body)
        # set-property applies immediately (no daemon-reload needed)
        _p, text = disk_unit(state, unit)
        s["loaded"][unit] = text or ""
        return ok("")
    if verb == "show":
        wanted: list[str] = []
        for i, a in enumerate(args):
            if a in ("-p", "--property") and i + 1 < len(args):
                wanted.extend(args[i + 1].split(","))
            elif a.startswith("--property="):
                wanted.extend(a.split("=", 1)[1].split(","))
        pr = props_of(state, unit)
        pids = s["pids"].get(unit, [])
        base = {"Id": f"{unit}.service", "Names": f"{unit}.service", "Description": pr.get("Description", svc.description or unit),
                "LoadState": svc.loaded, "ActiveState": svc.active, "SubState": svc.sub_state, "UnitFileState": svc.enabled,
                "MainPID": str(pids[0]) if pids else "0", "Restart": pr.get("Restart", "no"),
                "ExecMainStatus": "0", "Result": s["fail"].get(unit, {}).get("result", "success"),
                "FragmentPath": disk_unit(state, unit)[0] or "", "CPUQuotaPerSecUSec": "infinity",
                "User": pr.get("User", ""), "Requires": pr.get("Requires", ""), "After": pr.get("After", "")}
        if pr.get("CPUQuota"):
            base["CPUQuotaPerSecUSec"] = pr["CPUQuota"]
            base["CPUQuota"] = pr["CPUQuota"]
        if unit in s["loaded"]:
            _pp, disk_text = disk_unit(state, unit)
            base["NeedDaemonReload"] = "yes" if (disk_text or "") != s["loaded"][unit] else "no"
        for k, v in pr.items():
            if "." not in k and k not in base:
                base[k] = v
        if wanted:
            return ok("\n".join(f"{k}={base.get(k, '')}" for k in wanted))
        return ok("\n".join(f"{k}={v}" for k, v in base.items()))
    if verb == "status":
        return _status(state, unit, svc, flags)
    if verb == "edit":
        return fail("Failed to edit: systemctl edit needs an interactive editor, which this lab terminal does not provide; "
                    "create /etc/systemd/system/%s.service.d/override.conf with vi/tee and run systemctl daemon-reload" % unit, 1)
    return None


def cmd_kill_unit(state, unit: str, sig: str) -> None:
    for pid in list(sd(state)["pids"].get(unit, [])):
        deliver_signal(state, pid, sig)


def _status(state, unit, svc, flags) -> CmdOut:
    s = sd(state)
    pr = props_of(state, unit)
    p_path, disk = disk_unit(state, unit)
    desc = pr.get("Description", svc.description or unit)
    drift = unit in s["loaded"] and (disk or "") != s["loaded"][unit]
    enabled = svc.enabled if svc.loaded != "masked" else "masked"
    if svc.loaded == "masked":
        loaded_line = f"   Loaded: masked (Reason: Unit {unit}.service is masked.)"
    else:
        loaded_line = f"   Loaded: loaded ({p_path or '/usr/lib/systemd/system/' + unit + '.service'}; {enabled}; preset: disabled)"
    fl = s["fail"].get(unit)
    if svc.active == "active":
        dot, active = "●", "active (running)" if svc.sub_state == "running" else f"active ({svc.sub_state})"
    elif svc.active == "failed":
        dot = "×"
        last = next((e for e in reversed(journal(state)) if e["unit"] == unit), None)
        when = _stamp(last) if last else f"{HOST_DATE} 14:02:20"
        active = f"failed (Result: {fl['result'] if fl else 'exit-code'}) since {when}; 3s ago"
    else:
        dot, active = "○", "inactive (dead)"
    lines = [f"{dot} {unit}.service - {desc}", loaded_line, f"     Active: {active}" if False else f"   Active: {active}"]
    lines[2] = f"     Active: {active}"
    lines[1] = loaded_line.replace("   Loaded", "     Loaded", 1)
    if fl and fl.get("exec"):
        lines.append(f"    Process: {fl['pid']} ExecStart={fl['exec']} (code=exited, status={fl['status']})")
        lines.append(f"   Main PID: {fl['pid']} (code=exited, status={fl['status']})")
        lines.append("        CPU: 4ms")
    pids = s["pids"].get(unit, [])
    if svc.active == "active" and pids:
        lines.append(f"   Main PID: {pids[0]} ({(pr.get('ExecStart', unit).split() or [unit])[0].rsplit('/', 1)[-1]})")
        lines.append("      Tasks: 1 (limit: 22939)")
        lines.append("     Memory: 14.2M")
        lines.append(f"        CPU: 112ms")
        lines.append(f"     CGroup: /system.slice/{unit}.service")
        lines.append(f"             └─{pids[0]} {pr.get('ExecStart', '').lstrip('-@:+!')}")
    lines.append("")
    entries = [e for e in journal(state) if e["unit"] == unit][-8:]
    for e in entries:
        lines.append(f"{_stamp(e)} {state.hostname} {e['ident']}: {e['msg']}")
    if drift:
        lines.append("")
        lines.append(f"Warning: The unit file, source configuration file or drop-ins of {unit}.service changed on disk. "
                     f"Run 'systemctl daemon-reload' to reload units.")
    code = 0 if svc.active == "active" else 3
    return CmdOut("\n".join(lines), code)


# --------------------------------------------------------------------------- journalctl
def cmd_journalctl(shell, args: list[str]):
    state = shell.state
    # boot selection: -b, -b N, -bN, --boot[=N], --list-boots (the default RHEL journal is volatile: older boots are gone
    # unless /var/log/journal exists)
    boot_sel = None
    rest_args: list[str] = []
    it = iter(range(len(args)))
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-b", "--boot"):
            boot_sel = 0
            if i + 1 < len(args) and re.fullmatch(r"-?\d+", args[i + 1]):
                boot_sel = int(args[i + 1])
                i += 1
        elif re.fullmatch(r"-b-?\d+", a):
            boot_sel = int(a[2:])
        elif a.startswith("--boot="):
            boot_sel = int(a.split("=", 1)[1]) if re.fullmatch(r"-?\d+", a.split("=", 1)[1]) else 0
        elif a == "--list-boots":
            from . import lw_boot
            return ok(lw_boot.list_boots(state))
        else:
            rest_args.append(a)
        i += 1
    args = rest_args
    if boot_sel is not None:
        from . import lw_boot
        from . import lw_host
        persistent = lw_host.journald_is_persistent(state)
        cur = lw_boot.current_boot(state)
        want = cur + boot_sel if boot_sel <= 0 else boot_sel
        if want < 1 or want > cur or (not persistent and want != cur):
            return fail(f"Data from the specified boot ({boot_sel}) is not available: No such boot ID in journal", 1)
        saved = journal(state)
        lx(state)["journal"] = [e for e in saved if int(e.get("b", 1)) == want]
        try:
            res = cmd_journalctl(shell, args)
        finally:
            lx(state)["journal"] = saved
        return res
    try:
        o, operands = parse_opts("journalctl", args, "u:n:xebfrko:p:t:S:U:q", ["unit=", "lines=", "no-pager", "since=", "until=",
                                                                              "output=", "priority=", "follow", "reverse",
                                                                              "boot", "catalog", "pager-end", "quiet", "utc",
                                                                              "dmesg", "identifier=", "system"])
    except UsageErr as e:
        return fail(e.msg.replace("Try 'journalctl --help' for more information.", "").strip() + "", 1)
    unit = o.get("u") or o.get("unit")
    unit = re.sub(r"\.service$", "", unit) if unit else None
    if unit and not (unit in sd(state)["loaded"] or unit in sd(state)["fail"] or any(e["unit"] == unit for e in journal(state))
                     or (disk_unit(state, unit)[1] or "").find("ExecStart") >= 0):
        return None
    if not unit and not (o.get("p") or o.get("priority") or o.get("t") or o.get("identifier")) and not journal(state):
        return None
    ents = journal(state)
    if unit:
        ents = [e for e in ents if e["unit"] == unit]
    pr = o.get("p") or o.get("priority")
    if pr:
        names = {"emerg": 0, "alert": 1, "crit": 2, "err": 3, "warning": 4, "notice": 5, "info": 6, "debug": 7}
        lim = names.get(pr, int(pr) if str(pr).isdigit() else 7)
        ents = [e for e in ents if e["prio"] <= lim]
    ident = o.get("t") or o.get("identifier")
    if ident:
        ents = [e for e in ents if e["ident"].split("[")[0] == ident]
    n = o.get("n") or o.get("lines")
    if o.get("e") and not n:
        n = "10"
    if n and str(n).isdigit():
        ents = ents[-int(n):]
    if o.get("r") or o.get("reverse"):
        ents = ents[::-1]
    mode = o.get("o") or o.get("output") or "short"
    lines = ["-- Logs begin at Mon 2026-10-26 08:00:01 UTC, end at Mon 2026-10-26 14:03:00 UTC. --"] if False else []
    for e in ents:
        if mode == "cat":
            lines.append(e["msg"])
        else:
            lines.append(f"{_stamp(e)} {state.hostname} {e['ident']}: {e['msg']}")
    if not lines:
        return ok("-- No entries --")
    return ok("\n".join(lines))


# --------------------------------------------------------------------------- ps / top / kill
SIGNALS = {"HUP": 1, "INT": 2, "QUIT": 3, "ILL": 4, "TRAP": 5, "ABRT": 6, "BUS": 7, "FPE": 8, "KILL": 9, "USR1": 10, "SEGV": 11,
           "USR2": 12, "PIPE": 13, "ALRM": 14, "TERM": 15, "CHLD": 17, "CONT": 18, "STOP": 19, "TSTP": 20}


def parse_signal(tok: str) -> Optional[str]:
    t = tok.upper().removeprefix("SIG")
    if t in SIGNALS:
        return t
    if tok.isdigit():
        for k, v in SIGNALS.items():
            if v == int(tok):
                return k
    return None


def deliver_signal(state, pid: int, sig: str) -> str:
    """Apply a signal to a process; returns '' or an error line."""
    pr = next((p for p in state.processes if p.pid == pid), None)
    if pr is None:
        return f"kill: ({pid}) - No such process"
    meta = lx(state).get("proc", {}).get(str(pid), {})
    if sig in ("CONT", "CHLD", "WINCH", "USR1", "USR2") and sig not in meta.get("handles", []):
        if sig in ("CONT", "CHLD"):
            return ""
    if sig != "KILL" and sig != "STOP" and sig in meta.get("ignore", []):
        return ""  # the process ignores / traps this signal and keeps running
    if sig == "HUP" and "HUP" in meta.get("handles", ["HUP"]) and meta.get("unit"):
        return ""  # daemons reload on SIGHUP
    unit = meta.get("unit")
    kill_pid(state, pid)
    if unit:
        svc = state.services.get(unit)
        props = props_of(state, unit)
        restart = props.get("Restart", "no")
        clean = sig in ("TERM",) and False
        if svc is not None and restart in ("always", "on-failure", "on-abnormal", "on-abort") and unit not in sd(state)["stopped_by_admin"]:
            jlog(state, unit, "systemd[1]", f"{unit}.service: Main process exited, code=killed, status={SIGNALS.get(sig, 15)}/{sig}", 4)
            jlog(state, unit, "systemd[1]", f"{unit}.service: Failed with result 'signal'.", 3)
            jlog(state, unit, "systemd[1]", f"{unit}.service: Scheduled restart job, restart counter is at 1.", 6)
            sd(state)["pids"][unit] = []
            started, _m = activate(state, None, unit)
            del clean
        elif svc is not None:
            svc.active, svc.sub_state = "failed" if sig != "TERM" else "inactive", "failed" if sig != "TERM" else "dead"
            jlog(state, unit, "systemd[1]", f"{unit}.service: Main process exited, code=killed, status={SIGNALS.get(sig, 15)}/{sig}", 4)
    return ""


def _proc_rows(state):
    from .rhel_os import SimProcess  # noqa: F401
    meta = lx(state).get("proc", {})
    rows = []
    for p in state.processes:
        m = meta.get(str(p.pid), {})
        comm = p.command.split()[0].rsplit("/", 1)[-1]
        if comm.endswith(":"):
            comm = comm[:-1]
        if p.command.startswith(("nginx:", "postgres:")) or ":" in p.command.split()[0]:
            comm = p.command.split(":")[0]
        rows.append({"pid": p.pid, "ppid": m.get("ppid", 1 if p.pid > 1 else 0), "user": p.user, "cpu": effective_cpu(state, p),
                     "mem": p.mem, "comm": comm[:15], "args": p.command, "stat": m.get("stat", "Ss" if p.pid > 1 else "Ss"),
                     "nice": m.get("nice", 0), "rss": int(p.mem * 163840 / 10), "vsz": int(p.mem * 163840 / 10) * 3,
                     "etime": m.get("etime", "01:12:44" if p.pid > 1 else "01:12:46"), "tty": "?",
                     "start": time.strftime("%H:%M", time.gmtime(m.get("started") or getattr(state, "boot_time", time.time()))),
                     "time": "0:03"})
    return rows


def cmd_ps(shell, args: list[str]) -> CmdOut:
    state = shell.state
    rows = _proc_rows(state)
    # BSD style (aux, axu, ax) first
    bsd = [a for a in args if not a.startswith("-") and re.fullmatch(r"[a-zA-Z]+", a) and a not in ("aux",) and set(a) <= set("auxwefl")]
    argv = list(args)
    style = "posix"
    if argv and re.fullmatch(r"[auxwefAl]+", argv[0]) and not argv[0].startswith("-"):
        style = "bsd"
        argv[0] = "-" + argv[0] if False else argv[0]
    cols = None
    sort = None
    pids = None
    users = None
    comm = None
    no_headers = False
    full = False
    i = 0
    flags_seen = set()
    if style == "bsd":
        flags_seen |= set(argv[0])
        argv = argv[1:]
    try:
        while i < len(argv):
            a = argv[i]
            if a in ("-o", "-O", "o") and i + 1 < len(argv):
                cols = argv[i + 1].split(",")
                i += 2
                continue
            if a.startswith("-o") and len(a) > 2:
                cols = a[2:].split(",")
                i += 1
                continue
            if a.startswith("--sort"):
                sort = a.split("=", 1)[1] if "=" in a else (argv[i + 1] if i + 1 < len(argv) else "")
                i += 1 if "=" in a else 2
                continue
            if a in ("-p", "--pid") and i + 1 < len(argv):
                pids = [int(x) for x in re.split(r"[ ,]", argv[i + 1]) if x.isdigit()]
                i += 2
                continue
            if a in ("-u", "-U", "--user") and i + 1 < len(argv):
                users = argv[i + 1].split(",")
                i += 2
                continue
            if a == "-C" and i + 1 < len(argv):
                comm = argv[i + 1].split(",")
                i += 2
                continue
            if a == "--no-headers" or a == "--noheaders":
                no_headers = True
                i += 1
                continue
            if a.startswith("-") and not a.startswith("--") and len(a) > 2 and "o" in a[1:] and a[1:].index("o") == len(a[1:]) - 1 and i + 1 < len(argv):
                flags_seen |= set(a[1:-1])
                cols = argv[i + 1].split(",")
                i += 2
                continue
            if a.startswith("--"):
                return fail(f"error: unknown gnu long option\n\nUsage:\n ps [options]\n\n Try 'ps --help <simple|list|output|threads|misc|all>'\n  or 'ps --help <s|l|o|t|m|a>'\n for additional help text.\n\nFor more details see ps(1).", 1)
            if a.startswith("-") and len(a) > 1:
                for c in a[1:]:
                    if c not in "efAaxlwuHLmN":
                        return fail(f"ps: invalid option -- '{c}'\n\nUsage:\n ps [options]\n\n Try 'ps --help <simple|list|output|threads|misc|all>'\n  or 'ps --help <s|l|o|t|m|a>'\n for additional help text.\n\nFor more details see ps(1).", 1)
                    flags_seen.add(c)
                i += 1
                continue
            return fail("error: garbage option\n\nUsage:\n ps [options]\n\n Try 'ps --help <simple|list|output|threads|misc|all>'\n  or 'ps --help <s|l|o|t|m|a>'\n for additional help text.\n\nFor more details see ps(1).", 1)
    except ValueError:
        return fail("error: process ID list syntax error", 1)
    sel = rows
    if pids is not None:
        sel = [r for r in sel if r["pid"] in pids]
    if users is not None:
        sel = [r for r in sel if r["user"] in users]
    if comm is not None:
        sel = [r for r in sel if r["comm"] in comm]
    if style == "posix" and pids is None and users is None and comm is None and not (flags_seen & set("eAaxu")) and cols is None:
        sel = [r for r in rows if r["pid"] in (900, 901)] or rows[-1:]
    keymap = {"%cpu": "cpu", "pcpu": "cpu", "%mem": "mem", "pmem": "mem", "pid": "pid", "ppid": "ppid", "user": "user",
              "comm": "comm", "args": "args", "cmd": "args", "command": "args", "rss": "rss", "vsz": "vsz", "stat": "stat",
              "ni": "nice", "nice": "nice", "etime": "etime", "tty": "tty", "uid": "user", "time": "time", "start": "start"}
    if sort:
        for key in sort.split(","):
            desc = key.startswith("-")
            k = keymap.get(key.lstrip("+-").lower())
            if not k:
                return fail("error: improper sort specification", 1)
            sel = sorted(sel, key=lambda r: r[k], reverse=desc)
    if cols:
        heads = {"%cpu": "%CPU", "pcpu": "%CPU", "%mem": "%MEM", "pmem": "%MEM", "pid": "PID", "ppid": "PPID", "user": "USER", "comm": "COMMAND",
                 "args": "COMMAND", "cmd": "CMD", "command": "COMMAND", "rss": "RSS", "vsz": "VSZ", "stat": "STAT", "ni": "NI",
                 "nice": "NI", "etime": "ELAPSED", "tty": "TT", "uid": "UID", "time": "TIME", "start": "STARTED"}
        names = []
        for c in cols:
            base = c.split("=")[0].lower()
            if base not in keymap:
                return fail(f"error: unknown user-defined format specifier \"{c}\"\n\nUsage:\n ps [options]\n\n Try 'ps --help <simple|list|output|threads|misc|all>'\n  or 'ps --help <s|l|o|t|m|a>'\n for additional help text.\n\nFor more details see ps(1).", 1)
            names.append(base)
        table = [[heads[n] for n in names]] if not no_headers else []
        for r in sel:
            table.append([_fmt_col(n, r[keymap[n]]) for n in names])
        return ok(_align(table, left={"user", "comm", "args", "cmd", "command", "stat", "etime"}, names=names))
    if style == "bsd" or "u" in flags_seen:
        head = ["USER", "PID", "%CPU", "%MEM", "VSZ", "RSS", "TTY", "STAT", "START", "TIME", "COMMAND"]
        table = [head] if not no_headers else []
        for r in sel:
            table.append([r["user"], str(r["pid"]), f"{r['cpu']:.1f}", f"{r['mem']:.1f}", str(r["vsz"]), str(r["rss"]), r["tty"],
                          r["stat"], r["start"], r["time"], r["args"]])
        return ok(_align(table, left={"USER", "TTY", "STAT", "START", "COMMAND"}, names=None))
    if "f" in flags_seen:
        head = ["UID", "PID", "PPID", "C", "STIME", "TTY", "TIME", "CMD"]
        table = [head] if not no_headers else []
        for r in sel:
            table.append([r["user"], str(r["pid"]), str(r["ppid"]), str(int(r["cpu"])), r["start"], r["tty"], "00:00:03", r["args"]])
        return ok(_align(table, left={"UID", "STIME", "TTY", "CMD"}, names=None))
    head = ["PID", "TTY", "TIME", "CMD"]
    table = [head] if not no_headers else []
    for r in sel:
        table.append([str(r["pid"]), r["tty"] if r["tty"] != "?" else "pts/0", "00:00:00", r["comm"]])
    return ok(_align(table, left={"TTY", "CMD"}, names=None))


def _fmt_col(name: str, v) -> str:
    if name in ("%cpu", "pcpu", "%mem", "pmem"):
        return f"{float(v):.1f}"
    return str(v)


def _align(table: list[list[str]], left: set, names) -> str:
    if not table:
        return ""
    n = len(table[0])
    widths = [max(len(r[c]) for r in table) for c in range(n)]
    out = []
    for r in table:
        cells = []
        for c, cell in enumerate(r):
            key = (names[c] if names else table[0][c])
            if c == n - 1:
                cells.append(cell)
            elif key in left or key.lower() in left:
                cells.append(cell.ljust(widths[c]))
            else:
                cells.append(cell.rjust(widths[c]))
        out.append(" ".join(cells).rstrip())
    return "\n".join(out)


def cmd_top(shell, args: list[str]) -> CmdOut:
    state = shell.state
    if "-b" not in "".join(a for a in args if a.startswith("-") and not a.startswith("--")) and "-b" not in args:
        return fail("top: this lab terminal has no interactive TTY; run `top -b -n 1` for a one-shot snapshot", 1)
    sortkey = "cpu"
    for i, a in enumerate(args):
        if a == "-o" and i + 1 < len(args):
            sortkey = {"%CPU": "cpu", "%MEM": "mem", "PID": "pid"}.get(args[i + 1].lstrip("+-").upper(), "cpu")
    rows = _proc_rows(state)
    rows.sort(key=lambda r: (-r[sortkey] if isinstance(r[sortkey], (int, float)) else 0, r["pid"]))
    total_cpu = min(100.0, sum(r["cpu"] for r in rows))
    running = sum(1 for r in rows if r["cpu"] > 1)
    lines = [f"top - 14:03:12 up  1:12,  1 user,  load average: {min(total_cpu / 25, 8):.2f}, {min(total_cpu / 30, 8):.2f}, {min(total_cpu / 40, 8):.2f}",
             f"Tasks: {len(rows):>3} total, {running:>3} running, {len(rows) - running:>3} sleeping,   0 stopped,   0 zombie",
             f"%Cpu(s): {total_cpu:4.1f} us,  {max(0.0, total_cpu / 20):3.1f} sy,  0.0 ni, {max(0.0, 100 - total_cpu - total_cpu / 20):4.1f} id,  0.0 wa,  0.0 hi,  0.0 si,  0.0 st",
             "MiB Mem :  15884.1 total,  11264.0 free,   2012.4 used,   2607.7 buff/cache",
             "MiB Swap:   8192.0 total,   8192.0 free,      0.0 used.  13512.0 avail Mem ",
             "",
             "    PID USER      PR  NI    VIRT    RES    SHR S  %CPU  %MEM     TIME+ COMMAND"]
    for r in rows[:25]:
        st = "R" if r["cpu"] > 1 else "S"
        lines.append(f"{r['pid']:>7} {r['user']:<9} 20   0 {r['vsz']:>7} {r['rss']:>6}   4096 {st} {r['cpu']:>5.1f} {r['mem']:>5.1f}   "
                     f"{'12:44.31' if r['cpu'] > 50 else '0:00.31':>8} {r['comm']}")
    return ok("\n".join(lines))


def cmd_kill(shell, args: list[str]) -> CmdOut:
    state = shell.state
    if not args:
        return fail("kill: usage: kill [-s sigspec | -n signum | -sigspec] pid | jobspec ... or kill -l [sigspec]", 2)
    if args[0] == "-l":
        return ok("\n".join(f"{v:>2}) SIG{k}" for k, v in sorted(SIGNALS.items(), key=lambda kv: kv[1])))
    sig = "TERM"
    rest = list(args)
    if rest[0] in ("-s", "-n") and len(rest) > 1:
        sg = parse_signal(rest[1])
        if sg is None:
            return fail(f"bash: kill: {rest[1]}: invalid signal specification", 1)
        sig = sg
        rest = rest[2:]
    elif rest[0].startswith("-") and len(rest[0]) > 1:
        sg = parse_signal(rest[0][1:])
        if sg is None:
            return fail(f"bash: kill: {rest[0][1:]}: invalid signal specification", 1)
        sig = sg
        rest = rest[1:]
    if not rest:
        return fail("kill: usage: kill [-s sigspec | -n signum | -sigspec] pid | jobspec ... or kill -l [sigspec]", 2)
    errs = []
    for t in rest:
        if not re.fullmatch(r"-?\d+", t):
            errs.append(f"bash: kill: {t}: arguments must be process or job IDs")
            continue
        pid = int(t)
        pr = next((p for p in state.processes if p.pid == pid), None)
        if pr is None:
            errs.append(f"bash: kill: ({pid}) - No such process")
            continue
        if state.current_user != "root" and pr.user != state.current_user:
            errs.append(f"bash: kill: ({pid}) - Operation not permitted")
            continue
        if pid == 1 and sig in ("KILL", "STOP"):
            continue
        e = deliver_signal(state, pid, sig)
        if e:
            errs.append(e)
    return CmdOut("\n".join(errs), 1 if errs else 0)


def _match_procs(state, pattern: str, full: bool, exact: bool, users: Optional[list[str]]) -> list:
    rows = _proc_rows(state)
    out = []
    try:
        rx = re.compile(pattern)
    except re.error:
        return []
    for r in rows:
        hay = r["args"] if full else r["comm"]
        hit = (hay == pattern) if exact else bool(rx.search(hay))
        if hit and (users is None or r["user"] in users):
            out.append(r)
    return out


def cmd_pgrep(shell, args: list[str], pkill: bool = False) -> CmdOut:
    state = shell.state
    cmd = "pkill" if pkill else "pgrep"
    sig = "TERM"
    full = exact = False
    users = None
    listing = ""
    rest = []
    i = 0
    while i < len(args):
        a = args[i]
        if pkill and re.fullmatch(r"-\d+|-[A-Z]{2,6}", a):
            sg = parse_signal(a[1:])
            if sg is None:
                return fail(f"pkill: invalid signal: {a[1:]}", 2)
            sig = sg
        elif a == "--signal" and i + 1 < len(args):
            sig = parse_signal(args[i + 1]) or sig
            i += 1
        elif a in ("--full", "--exact", "--list-name", "--list-full", "--count"):
            full = full or a == "--full"
            exact = exact or a == "--exact"
            listing = {"--list-name": "name", "--list-full": "full", "--count": "count"}.get(a, listing)
        elif a.startswith("--"):
            return fail(f"{cmd}: unrecognized option '{a}'", 2)
        elif a.startswith("-") and len(a) > 1:
            j = 1
            while j < len(a):
                c = a[j]
                if c == "f":
                    full = True
                elif c == "x":
                    exact = True
                elif c == "l":
                    listing = "name"
                elif c == "a":
                    listing = "full"
                elif c == "c":
                    listing = "count"
                elif c in "unvo":
                    pass
                elif c == "u":
                    pass
                else:
                    return fail(f"{cmd}: invalid option -- '{c}'", 2)
                if c == "u" and i + 1 < len(args):
                    users = args[i + 1].split(",")
                    i += 1
                j += 1
        else:
            rest.append(a)
        i += 1
    if not rest and users is None:
        return fail(f"{cmd}: no matching criteria specified\nTry `{cmd} --help' for more information.", 2)
    hits = _match_procs(state, rest[0] if rest else ".", full, exact, users)
    hits = [h for h in hits if (not pkill or h["pid"] != 1) and h["pid"] != 0]
    if not hits:
        return CmdOut("", 1)
    if pkill:
        errs = []
        for h in hits:
            if state.current_user != "root" and h["user"] != state.current_user:
                errs.append(f"pkill: killing pid {h['pid']} failed: Operation not permitted")
                continue
            e = deliver_signal(state, h["pid"], sig)
            if e:
                errs.append(e)
        return CmdOut("\n".join(errs), 1 if errs else 0)
    if listing == "count":
        return ok(str(len(hits)))
    if listing == "name":
        return ok("\n".join(f"{h['pid']} {h['comm']}" for h in hits))
    if listing == "full":
        return ok("\n".join(f"{h['pid']} {h['args']}" for h in hits))
    return ok("\n".join(str(h["pid"]) for h in hits))


def cmd_pkill(shell, args):
    return cmd_pgrep(shell, args, pkill=True)


def cmd_renice(shell, args: list[str]) -> CmdOut:
    state = shell.state
    nice = None
    pids: list[int] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-n", "--priority") and i + 1 < len(args):
            nice = int(args[i + 1])
            i += 2
            continue
        if a == "-p":
            i += 1
            continue
        if re.fullmatch(r"-?\d+", a) and nice is None:
            nice = int(a)
        elif a.isdigit():
            pids.append(int(a))
        i += 1
    if nice is None or not pids:
        return fail("Usage:\n renice [-n] <priority> [-p|--pid] <pid>...", 1)
    outs = []
    for pid in pids:
        pr = next((p for p in state.processes if p.pid == pid), None)
        if pr is None:
            outs.append(f"renice: failed to get priority for {pid} (process ID): No such process")
            continue
        if state.current_user != "root" and nice < 0:
            outs.append(f"renice: failed to set priority for {pid} (process ID): Permission denied")
            continue
        m = lx(state).setdefault("proc", {}).setdefault(str(pid), {})
        old = m.get("nice", 0)
        m["nice"] = nice
        # a lower-priority process yields CPU to others when the box is busy: model as a lower effective share
        m["cpu_base"] = max(1.0, float(m.get("cpu_base", pr.cpu)) * (0.55 if nice > old else 1.0))
        outs.append(f"{pid} (process ID) old priority {old}, new priority {nice}")
    return ok("\n".join(outs))
