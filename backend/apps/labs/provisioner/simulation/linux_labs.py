"""Graded Linux labs: real faults in the simulated RHEL host, graded on the host's state (never on a marker).

Each `Lab` builds a world (units, users, disks, crontabs, firewall, SELinux, logs ...) with `setup(state)` and exposes
state-derived `tasks`, each a predicate over that world, plus one collateral-damage `constraint`.  A lab passes only when
every task holds AND the constraint is still satisfied; an untouched world fails at least the first task.  Grading code
never looks for a sentinel string: it reads what the learner's commands changed (parsed unit files, the permission
engine, df/inode accounting, the sudoers grammar, crontab parsing, SELinux labels, firewalld zones, routes ...).

Registry/dispatch: `LABS` (slug -> Lab), `apply_lab` (scenario preset hook), `lab_task_results`, `validate_linux_lab`,
`validate_linux_task`.  The shell-script labs live in linux_script_labs.py and register into the same table.
"""
from __future__ import annotations

import hashlib
import importlib
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from . import lw_fs, lw_net, lw_pkg, lw_sec, lw_sys
from .lw_core import children, file_bytes, is_dir, lx, mode_of, node, owner_of, user_groups
from .rhel_os import PACKAGE_CATALOG, PackageSpec, SimService, SimUser

Check = Callable[[object], tuple]  # state -> (done: bool, detail: str)


@dataclass
class Task:
    id: str
    text: str
    check: Check


@dataclass
class Lab:
    slug: str
    tech: str                       # scenarios/<tech>/ directory
    title: str
    difficulty: str
    minutes: int
    xp: int
    priority: str
    summary: str
    ticket: str                     # the page / ticket the learner receives
    symptom: str                    # initial_state
    objectives: list
    hints: list                     # [(cost, text)] * 5, progressive
    solution: str
    tags: list
    learn: list
    setup: Callable
    tasks: list
    constraint_text: str
    constraint: Callable
    fix: list                       # documented solution as shell commands (used by tests and the authoring doc)
    limits: list
    partial: list = field(default_factory=list)   # command lists that must fix SOME tasks but not all (tests)
    script: Optional[object] = None  # shell-script labs: ScriptLabSpec (linux_script_labs.py)
    fix_fn: Optional[Callable] = None  # state -> commands, for labs whose fix depends on per-session data
    hostname: str = "rhel-prod-01"
    damage: list = field(default_factory=list)  # command lists that must trip the collateral constraint after the documented fix


LABS: dict[str, Lab] = {}


def register(lab: Lab) -> Lab:
    LABS[lab.slug] = lab
    return lab


def has_lab(slug: str) -> bool:
    return slug in LABS


# --------------------------------------------------------------------------- world-building helpers
def mkfile(state, path: str, content: str = "", mode: str = "644", owner: str = "root", group: Optional[str] = None,
           age: float = 0, size: Optional[int] = None, label: Optional[str] = None) -> None:
    state.write_file(path, content)
    n = state.vfs[path]
    n.update({"mode": mode, "owner": owner, "group": group or owner, "mtime_days": age})
    n["selinux_type"] = lw_sec.policy_type(state, path)
    if size:
        n["reported_bytes"] = size
    if label:
        n["selinux_type"] = label


def mkdir(state, path: str, mode: str = "755", owner: str = "root", group: Optional[str] = None) -> None:
    cur = ""
    for part in [p for p in path.split("/") if p]:
        cur += "/" + part
        if cur not in state.vfs:
            state._mkdir(cur)
            state.vfs[cur].update({"mode": "755", "owner": "root", "group": "root", "selinux_type": lw_sec.policy_type(state, cur)})
    state.vfs[path].update({"mode": mode, "owner": owner, "group": group or owner})


def add_group(state, name: str, gid: Optional[int] = None) -> int:
    gid = gid if gid is not None else (max([g[0] for g in state.groups.values() if g] + [1999]) + 1)
    state.groups[name] = [gid]
    return gid


def add_user(state, name: str, uid: Optional[int] = None, system: bool = False, groups: tuple = (), home: bool = True,
             shell: Optional[str] = None) -> None:
    uid = uid if uid is not None else lw_sec._next_uid(state, system)  # noqa: SLF001
    state.groups.setdefault(name, [uid])
    state.users[name] = SimUser(name, uid, uid, f"/home/{name}" if not system else f"/var/lib/{name}",
                                shell or ("/sbin/nologin" if system else "/bin/bash"), name)
    for g in groups:
        if g not in state.groups:
            add_group(state, g)
        if uid not in state.groups[g][1:]:
            state.groups[g].append(uid)
    if home and not system:
        mkdir(state, f"/home/{name}", "700", name, name)
    state.sync_passwd_files()


def add_unit(state, unit: str, text: str, *, active: str = "inactive", enabled: str = "disabled", desc: str = "",
             masked: bool = False, path: Optional[str] = None) -> None:
    sections, _err = lw_sys.parse_unit(text)
    description = desc or (sections.get("Unit", {}).get("Description") or [unit])[-1]
    mkfile(state, path or f"/etc/systemd/system/{unit}.service", text, "644")
    state.services[unit] = SimService(unit, active=active, enabled="masked" if masked else enabled, description=description,
                                      loaded="masked" if masked else "loaded",
                                      sub_state="running" if active == "active" else "dead", unit_file="")
    lw_sys.sd(state)["loaded"][unit] = text


def start_unit(state, unit: str) -> bool:
    ok_, _m = lw_sys.activate(state, None, unit)
    return ok_


def set_fs(state, mp: str, dev: str, size_kb: int, base_used_kb: int = 0, fstype: str = "xfs", inodes: int = 1_000_000,
           base_inodes: int = 2000, **extra) -> None:
    lw_fs.fs_table(state)[mp] = {"dev": dev, "fstype": fstype, "size_kb": size_kb, "base_used_kb": base_used_kb,
                                 "inodes": inodes, "base_inodes": base_inodes, **extra}


def baseline_fs(state) -> None:
    set_fs(state, "/", "/dev/mapper/rhel-root", 17_760_256, 3_900_000, inodes=8_886_272, base_inodes=122_000)
    set_fs(state, "/boot", "/dev/sda1", 1_038_336, 275_000, inodes=524_288, base_inodes=330)
    lw_fs.fs_table(state)["/dev/shm"] = {"dev": "tmpfs", "fstype": "tmpfs", "size_kb": 8_131_080, "base_used_kb": 0,
                                         "inodes": 2_032_770, "base_inodes": 1}


def baseline_net(state) -> None:
    n = lw_net.net(state)
    n["addrs"] = {"lo": ["127.0.0.1/8"], "eth0": ["10.20.0.15/24"]}
    n["routes"] = [{"dst": "127.0.0.0/8", "via": None, "dev": "lo", "proto": "kernel", "scope": "host", "src": "127.0.0.1", "metric": 0},
                   {"dst": "10.20.0.0/24", "via": None, "dev": "eth0", "proto": "kernel", "scope": "link", "src": "10.20.0.15", "metric": 100},
                   {"dst": "default", "via": "10.20.0.1", "dev": "eth0", "proto": "static", "metric": 100}]
    state.network_ifs = {"lo": {"up": True, "addrs": ["127.0.0.1/8"]}, "eth0": {"up": True, "addrs": ["10.20.0.15/24"]}}


def baseline_host(state) -> None:
    """What a stock RHEL 9 server has before any lab breaks it: default services and the standard config files."""
    state.services.pop("docker", None)  # RHEL ships podman, not docker
    for name, desc in (("firewalld", "firewalld - dynamic firewall daemon"), ("NetworkManager", "Network Manager"), ("auditd", "Security Auditing Service"),
                       ("tuned", "Dynamic System Tuning Daemon")):
        svc = state.services.get(name)
        if svc is None:
            state.services[name] = SimService(name, active="active", enabled="enabled", description=desc, sub_state="running")
        else:
            svc.active, svc.enabled, svc.sub_state = "active", "enabled", "running"
    if "wheel" not in state.groups:
        add_group(state, "wheel", 10)
    for g, gid in (("adm", 4), ("users", 100)):
        if g not in state.groups:
            add_group(state, g, gid)
    for d, m in (("/etc/sudoers.d", "750"), ("/etc/cron.d", "755"), ("/etc/logrotate.d", "755"), ("/etc/security", "755"), ("/etc/profile.d", "755"),
                 ("/etc/tmpfiles.d", "755"), ("/etc/systemd/system", "755"), ("/etc/ssh", "755"), ("/var/log/journal", "755")):
        if d not in state.vfs:
            mkdir(state, d, m, "root", "root")
    state.vfs.pop("/var/log/journal", None)  # volatile journal by default (RHEL: persistent only after mkdir /var/log/journal)
    files = {
        "/etc/fstab": ("#\n# /etc/fstab\n# Created by anaconda\n#\n/dev/mapper/rhel-root   /                       xfs     defaults        0 0\n"
                       "UUID=3f6a2b9c-0c11-47aa-8d52-9a1be7a4c001 /boot                   xfs     defaults        0 0\n"
                       "/dev/mapper/rhel-swap   none                    swap    defaults        0 0\n", "644"),
        "/etc/sudoers": ("Defaults   !visiblepw\nDefaults    always_set_home\nDefaults    env_reset\nroot\tALL=(ALL) \tALL\n%wheel\tALL=(ALL)\tALL\n"
                         "#includedir /etc/sudoers.d\n", "440"),
        "/etc/crontab": ("SHELL=/bin/bash\nPATH=/sbin:/bin:/usr/sbin:/usr/bin\nMAILTO=root\n\n# For details see man 4 crontabs\n\n"
                         "# Example of job definition:\n# .---------------- minute (0 - 59)\n# |  .------------- hour (0 - 23)\n"
                         "# |  |  .---------- day of month (1 - 31)\n# |  |  |  .------- month (1 - 12) OR jan,feb,mar,apr ...\n"
                         "# |  |  |  |  .---- day of week (0 - 6) (Sunday=0 or 7) OR sun,mon,tue,wed,thu,fri,sat\n# |  |  |  |  |\n"
                         "# *  *  *  *  * user-name  command to be executed\n\n", "644"),
        "/etc/logrotate.conf": ("# see \"man logrotate\" for details\nweekly\nrotate 4\ncreate\ndateext\ninclude /etc/logrotate.d\n\n/var/log/wtmp {\n"
                                "    monthly\n    create 0664 root utmp\n    minsize 1M\n    rotate 1\n}\n", "644"),
        "/etc/nsswitch.conf": ("passwd:      files sss systemd\ngroup:       files sss systemd\nshadow:      files sss\nhosts:       files dns myhostname\n"
                               "services:    files sss\nnetgroup:    files sss\nautomount:   files sss\n", "644"),
        "/etc/security/limits.conf": ("# /etc/security/limits.conf\n#<domain>      <type>  <item>         <value>\n#\n#*               soft    core            0\n", "644"),
        "/etc/login.defs": ("MAIL_DIR\t/var/spool/mail\nPASS_MAX_DAYS\t99999\nPASS_MIN_DAYS\t0\nPASS_MIN_LEN\t5\nPASS_WARN_AGE\t7\nUID_MIN\t\t\t 1000\n"
                            "UID_MAX\t\t\t60000\nUMASK\t\t022\nUSERGROUPS_ENAB yes\nENCRYPT_METHOD SHA512\n", "644"),
        "/etc/sysctl.conf": ("# sysctl settings are defined through files in\n# /usr/lib/sysctl.d/, /run/sysctl.d/, and /etc/sysctl.d/.\n", "644"),
        "/etc/environment": ("", "644"),
    }
    for path, (content, mode) in files.items():
        if path not in state.vfs:
            mkfile(state, path, content, mode, "root")
    if "/etc/cron.d/0hourly" not in state.vfs:
        mkfile(state, "/etc/cron.d/0hourly", "SHELL=/bin/bash\nPATH=/sbin:/bin:/usr/sbin:/usr/bin\nMAILTO=root\n01 * * * * root run-parts /etc/cron.hourly\n", "644", "root")


def begin(state, slug: str, hostname: str = "rhel-prod-01") -> None:
    """Common start: mark the session as a graded lab, reset the lenient base state that would leak into it."""
    d = lx(state)
    d.clear()
    d.update({"active": True, "slug": slug, "bulk": {}, "open": [], "deleted_open": [], "proc": {}, "journal": []})
    state.hostname = hostname
    state.env["HOSTNAME"] = hostname
    state.services.pop("nginx", None)
    state.processes = [p for p in state.processes if p.pid in (1, 412)]
    state.cwd = "/root"
    state.selinux_mode = "Enforcing"
    state.current_user = "root"
    state.pid_counter = 900
    baseline_fs(state)
    baseline_net(state)
    for d, m in (("/tmp", "1777"), ("/var/tmp", "1777"), ("/var", "755"), ("/etc", "755"), ("/usr", "755"), ("/usr/local", "755"),
                 ("/usr/local/bin", "755"), ("/srv", "755"), ("/opt", "755"), ("/home", "755"), ("/root", "700"), ("/mnt", "755"),
                 ("/var/lib", "755"), ("/var/spool", "755"), ("/var/log", "755"), ("/etc/sysconfig", "755")):
        mkdir(state, d, m, "root", "root")
    baseline_host(state)
    mkdir(state, "/var/log/audit", "700", "root", "root")
    mkfile(state, "/var/log/audit/audit.log", "type=SERVICE_START msg=audit(1792000000.101:101): pid=1 uid=0 auid=4294967295 "
           "ses=4294967295 subj=system_u:system_r:init_t:s0 msg='unit=sshd comm=\"systemd\" exe=\"/usr/lib/systemd/systemd\" res=success'\n",
           "600", "root", "root", age=1, size=None)
    state.write_file("/etc/hostname", hostname + "\n")


def sha(state, path: str) -> str:
    n = node(state, path)
    if n is None:
        return "-"
    return hashlib.sha1(((n.get("content") or "") + str(n.get("reported_bytes", ""))).encode()).hexdigest()[:12]


def remember(state, key: str, value) -> None:
    lx(state).setdefault("baseline", {})[key] = value


def recall(state, key: str):
    return lx(state).get("baseline", {}).get(key)


def unit_exec_ok(state, unit: str, use_loaded: bool) -> tuple:
    props = lw_sys.props_of(state, unit, use_loaded=use_loaded)
    line = props.get("ExecStart", "").lstrip("-@:+!")
    path = line.split()[0] if line.split() else ""
    ok_, why = lw_sys.exec_ok(state, path)
    return ok_, path, why


# --------------------------------------------------------------------------- results / grading
def lab_task_results(state, slug: str) -> Optional[list]:
    lab = LABS.get(slug)
    if lab is None:
        return None
    if lab.script is not None:
        from .linux_script_labs import script_task_results
        return script_task_results(state, lab)
    out = []
    for t in lab.tasks:
        try:
            done, detail = t.check(state)
        except Exception as exc:  # noqa: BLE001 - a grader bug must read as "not done", never as a pass
            done, detail = False, f"check could not run: {type(exc).__name__}"
        out.append({"id": t.id, "text": t.text, "done": bool(done), "detail": "" if done else str(detail)})
    try:
        c_ok, c_detail = lab.constraint(state)
    except Exception as exc:  # noqa: BLE001
        c_ok, c_detail = False, f"constraint could not be evaluated: {type(exc).__name__}"
    out.append({"id": "constraint", "text": lab.constraint_text, "done": bool(c_ok), "detail": "" if c_ok else str(c_detail)})
    return out


def validate_linux_lab(state, slug: str) -> tuple:
    res = lab_task_results(state, slug)
    if res is None:
        return False, "NO_VALIDATION_SCRIPT"
    for r in res:
        if not r["done"]:
            if r["id"] == "constraint":
                return False, f"Collateral damage: {r['detail']}"
            return False, f"{r['text']}: {r['detail'] or 'not done yet'}"
    return True, "Lab validation passed"


def validate_linux_task(state, slug: str, task_id: str) -> Optional[tuple]:
    res = lab_task_results(state, slug)
    if res is None:
        return None
    for r in res:
        if r["id"] == task_id:
            return (r["done"], r["detail"] or ("Task verified" if r["done"] else "Not done yet"))
    return (False, f"unknown task {task_id}")


def apply_lab(slug: str, state) -> bool:
    lab = LABS.get(slug)
    if lab is None:
        return False
    begin(state, slug, lab.hostname)
    lab.setup(state)
    state.scenario_slug = slug
    from . import lw_boot
    lw_boot.snapshot_persistent(state)
    lx(state)["live"] = True  # from here on, journal entries are the learner's own actions
    return True


# =========================================================================== LAB 1: unit with a wrong ExecStart
def _l1_setup(state):
    mkdir(state, "/opt/reportd/bin", "755", "root")
    mkdir(state, "/opt/reportd/etc", "755", "root")
    mkfile(state, "/opt/reportd/bin/reportd", "#!/bin/bash\n# nightly report generator (stub)\nexec sleep infinity\n", "755", "root")
    mkfile(state, "/opt/reportd/etc/reportd.conf", "output_dir=/var/reports\nschedule=02:00\n", "644", "root")
    add_user(state, "reportd", system=True)
    add_unit(state, "reportd", "[Unit]\nDescription=Nightly report daemon\nAfter=network.target\n\n[Service]\nType=simple\nUser=reportd\n"
             "ExecStart=/opt/reportd/reportd --config /opt/reportd/etc/reportd.conf\nRestart=on-failure\n\n[Install]\nWantedBy=multi-user.target\n",
             enabled="disabled")
    add_unit(state, "reportd-cleanup", "[Unit]\nDescription=reportd spool cleanup\n\n[Service]\nType=simple\nExecStart=/usr/bin/sleep infinity\n\n"
             "[Install]\nWantedBy=multi-user.target\n", active="inactive", enabled="enabled")
    start_unit(state, "reportd-cleanup")
    start_unit(state, "reportd")
    remember(state, "bin_sha", sha(state, "/opt/reportd/bin/reportd"))
    remember(state, "cleanup_sha", sha(state, "/etc/systemd/system/reportd-cleanup.service"))


def _l1_t1(state):
    ok_, path, why = unit_exec_ok(state, "reportd", use_loaded=False)
    if path != "/opt/reportd/bin/reportd":
        return False, f"the unit file on disk starts {path or 'nothing'}" + (f" ({why})" if why else "")
    return ok_, why


def _l1_t2(state):
    ok_, path, why = unit_exec_ok(state, "reportd", use_loaded=True)
    if not ok_:
        return False, f"systemd is still running with the definition it loaded earlier ({path}: {why})"
    return True, ""


def _l1_t3(state):
    s = state.services.get("reportd")
    return (s is not None and s.active == "active"), f"reportd.service is {s.active if s else 'missing'}"


def _l1_t4(state):
    s = state.services.get("reportd")
    if not (s and s.active == "active"):
        return False, "start the service first"
    return s.enabled == "enabled", f"UnitFileState is {s.enabled}"


def _l1_constraint(state):
    if sha(state, "/opt/reportd/bin/reportd") != recall(state, "bin_sha") or mode_of(state, "/opt/reportd/bin/reportd")[-3:] != "755":
        return False, "the reportd binary was modified or lost its executable bit"
    props = lw_sys.props_of(state, "reportd", use_loaded=False)
    if props.get("User") != "reportd":
        return False, "reportd must keep running as the unprivileged reportd user"
    if sha(state, "/etc/systemd/system/reportd-cleanup.service") != recall(state, "cleanup_sha"):
        return False, "reportd-cleanup.service was edited; it was not part of the fault"
    c = state.services.get("reportd-cleanup")
    if not c or c.active != "active":
        return False, "reportd-cleanup.service is no longer running"
    return True, ""


register(Lab(
    slug="lx-unit-bad-execstart", tech="linux", title="reportd Fails After the Install Path Changed",
    difficulty="easy", minutes=15, xp=150, priority="Medium",
    summary="A systemd service dies at exec; find why from the journal, repair the unit and make systemd pick it up.",
    ticket="The nightly report daemon (reportd.service) has been failing since the vendor package was relocated last week. "
           "Reports for finance are missing. Get it running again and make sure it survives a reboot.",
    symptom="reportd.service is in the failed state with a non-obvious exit status; the application itself was not changed.",
    objectives=["Read the exit status and journal to find which step of the start failed",
                "Correct the unit so it starts the real binary without changing the binary or its user",
                "Make systemd use the corrected definition and start the service",
                "Enable the service so it starts at boot"],
    hints=[(0, "Start with `systemctl status reportd` and read the Process: line. A status of 203/EXEC means systemd could not exec the binary at all, before any of the application's own code ran."),
           (10, "`journalctl -u reportd -n 20 --no-pager` shows the exact path systemd tried. Compare it with what `ls -l` and `find /opt/reportd -type f` say is really installed."),
           (25, "Edit the ExecStart= line of /etc/systemd/system/reportd.service (vi, or `sed -i 's|old|new|' file`). Keep the arguments after the path exactly as they were."),
           (40, "systemd keeps running units from the definition it loaded earlier. After editing a unit file you must tell systemd to re-read units, then (re)start the service; `systemctl status` prints a warning when the file changed on disk."),
           (60, "`systemctl daemon-reload`, then `systemctl restart reportd`, then `systemctl enable reportd`. Verify with `systemctl is-active reportd` and `systemctl is-enabled reportd`.")],
    solution="ExecStart pointed at /opt/reportd/reportd, but the package installs /opt/reportd/bin/reportd. Fix the path, run systemctl daemon-reload, start and enable the unit.",
    tags=["systemd", "units", "journalctl", "exec-errors"],
    learn=["Read systemd exit statuses (203/EXEC, 217/USER)", "Use journalctl -u to find the failing step", "Edit a unit and apply it with daemon-reload",
           "Tell start from enable"],
    setup=_l1_setup,
    tasks=[Task("t1", "reportd.service's ExecStart= on disk points at the installed binary", _l1_t1),
           Task("t2", "systemd has loaded the corrected definition (no stale unit)", _l1_t2),
           Task("t3", "reportd.service is active (running)", _l1_t3),
           Task("t4", "reportd.service is enabled at boot", _l1_t4)],
    constraint_text="The binary, the reportd user and the sibling reportd-cleanup.service are untouched",
    constraint=_l1_constraint,
    fix=["sed -i 's|ExecStart=/opt/reportd/reportd|ExecStart=/opt/reportd/bin/reportd|' /etc/systemd/system/reportd.service",
         "systemctl daemon-reload", "systemctl restart reportd", "systemctl enable reportd"],
    partial=[["sed -i 's|ExecStart=/opt/reportd/reportd|ExecStart=/opt/reportd/bin/reportd|' /etc/systemd/system/reportd.service"],
             ["sed -i 's|ExecStart=/opt/reportd/reportd|ExecStart=/opt/reportd/bin/reportd|' /etc/systemd/system/reportd.service",
              "systemctl restart reportd"]],
    limits=["Units run as modelled processes; there is no cgroup accounting, ExecStartPre= or socket activation.",
            "Only Requires=/Wants=/BindsTo= dependencies, User=/Group=, WorkingDirectory=, EnvironmentFile= and ExecStart= are evaluated at start.",
            "systemctl edit opens the lab's editor on a drop-in (override.conf) and reloads systemd when you leave it."],
))


# =========================================================================== LAB 2: user + masked dependency
def _l2_setup(state):
    mkdir(state, "/opt/batchd/bin", "755", "root")
    mkfile(state, "/opt/batchd/bin/batchd", "#!/bin/bash\nexec sleep infinity\n", "755", "root")
    add_unit(state, "redis-batch", "[Unit]\nDescription=Redis queue for batchd\n\n[Service]\nType=simple\nExecStart=/usr/bin/redis-server /etc/redis-batch.conf\n\n"
             "[Install]\nWantedBy=multi-user.target\n", masked=True)
    mkfile(state, "/etc/redis-batch.conf", "port 6390\nbind 127.0.0.1\n", "644")
    add_unit(state, "batchd", "[Unit]\nDescription=Batch job runner\nRequires=redis-batch.service\nAfter=redis-batch.service\n\n[Service]\nType=simple\n"
             "User=svc-batch\nExecStart=/opt/batchd/bin/batchd\nRestart=on-failure\n\n[Install]\nWantedBy=multi-user.target\n")
    start_unit(state, "batchd")
    remember(state, "bin_sha", sha(state, "/opt/batchd/bin/batchd"))
    remember(state, "unit_sha", sha(state, "/etc/systemd/system/batchd.service"))


def _l2_t1(state):
    s = state.services.get("redis-batch")
    return (s is not None and s.loaded != "masked"), "redis-batch.service is still masked (it points at /dev/null)"


def _l2_t2(state):
    u = state.users.get("svc-batch")
    if not u:
        return False, "no user svc-batch exists, but the unit runs as User=svc-batch"
    if u.uid >= 1000 or not str(u.shell).endswith("nologin"):
        return False, f"svc-batch exists (uid {u.uid}, shell {u.shell}) but should be a system account with a nologin shell"
    return True, ""


def _l2_t3(state):
    s = state.services.get("batchd")
    return (s is not None and s.active == "active"), f"batchd.service is {s.active if s else 'missing'}"


def _l2_t4(state):
    b, r = state.services.get("batchd"), state.services.get("redis-batch")
    if not (b and b.active == "active" and r and r.active == "active"):
        return False, "batchd and its required redis-batch must both be running first"
    return b.enabled == "enabled", f"batchd.service UnitFileState is {b.enabled}"


def _l2_constraint(state):
    props = lw_sys.props_of(state, "batchd", use_loaded=False)
    if props.get("User") != "svc-batch":
        return False, "batchd must run as svc-batch, not as root or another account"
    if "redis-batch" not in props.get("Requires", ""):
        return False, "the Requires=redis-batch.service dependency was removed instead of repaired"
    if sha(state, "/opt/batchd/bin/batchd") != recall(state, "bin_sha"):
        return False, "the batchd binary was changed"
    u = state.users.get("svc-batch")
    if u and (u.uid == 0 or any(u.uid in v[1:] for g, v in state.groups.items() if g in ("wheel", "root"))):
        return False, "svc-batch must not be privileged"
    return True, ""


register(Lab(
    slug="lx-unit-user-and-dependency", tech="linux", title="batchd Will Not Start: Masked Dependency and Missing User",
    difficulty="medium", minutes=20, xp=200, priority="High",
    summary="Two stacked faults behind one service: a masked required unit, then a service account that does not exist.",
    ticket="batchd.service (the nightly batch runner) fails to start on the rebuilt host. The runbook says it needs its Redis queue "
           "unit and a dedicated service account. Bring it up without weakening the unit.",
    symptom="`systemctl start batchd` reports a dependency problem; after fixing that, a different failure appears.",
    objectives=["Find out why the required queue unit cannot be started",
                "Create the service account the unit runs as, as a proper system account",
                "Start batchd and keep the unit's dependency and user intact",
                "Enable batchd at boot"],
    hints=[(0, "Run `systemctl start batchd` and read the error text; then `systemctl cat batchd` to see which unit it Requires= and which User= it runs as."),
           (10, "`systemctl status redis-batch` shows how it is loaded. A masked unit is linked to /dev/null and refuses every start, including as a dependency."),
           (25, "`systemctl unmask redis-batch` undoes a mask. Then try starting batchd again: the next failure is a different one, so read its exit status (217/USER) in `systemctl status batchd`."),
           (40, "217/USER means systemd could not resolve User=. Check with `getent passwd svc-batch` and create the account the way service accounts are made: `useradd -r -s /sbin/nologin ...`."),
           (60, "`systemctl unmask redis-batch`, `useradd -r -s /sbin/nologin svc-batch`, `systemctl start batchd`, `systemctl enable batchd`. Do not edit batchd.service to User=root or drop the Requires=.")],
    solution="redis-batch.service was masked and the svc-batch account did not exist. Unmask the dependency, create svc-batch as a nologin system account, start and enable batchd.",
    tags=["systemd", "dependencies", "mask", "service-accounts", "useradd"],
    learn=["Requires= pulls dependencies in and fails the job when one cannot start", "mask vs disable", "System accounts vs login users", "Read status=217/USER"],
    setup=_l2_setup,
    tasks=[Task("t1", "redis-batch.service is no longer masked", _l2_t1),
           Task("t2", "svc-batch exists as a nologin system account", _l2_t2),
           Task("t3", "batchd.service is active (running)", _l2_t3),
           Task("t4", "batchd and its dependency are running and batchd is enabled at boot", _l2_t4)],
    constraint_text="batchd still Requires its queue, still runs as svc-batch, and svc-batch is unprivileged",
    constraint=_l2_constraint,
    fix=["systemctl unmask redis-batch", "useradd -r -s /sbin/nologin svc-batch", "systemctl start batchd", "systemctl enable batchd"],
    partial=[["systemctl unmask redis-batch"], ["systemctl unmask redis-batch", "useradd -r -s /sbin/nologin svc-batch"]],
    limits=["The Redis process is a modelled process with no data or network behaviour.",
            "Mask is modelled as a unit state, not as a /dev/null symlink on disk."],
))


# =========================================================================== LAB 3: /var full (log, deleted-open file)
GIB = 1024 ** 3


def _l3_setup(state):
    set_fs(state, "/var", "/dev/mapper/rhel-var", 20 * 1024 * 1024, 380_000, inodes=1_310_720, base_inodes=9_000)
    mkdir(state, "/var/log/app", "755", "apisvc", "apisvc")
    add_user(state, "apisvc", system=True)
    mkfile(state, "/var/log/app/api.log", "2026-10-26T13:59:58Z INFO request served\n", "640", "apisvc", "apisvc", size=int(8.7 * GIB))
    mkfile(state, "/var/log/app/debug.log", "2026-10-25T01:00:00Z DEBUG cache warm\n", "640", "apisvc", "apisvc", age=3, size=int(3.2 * GIB))
    mkdir(state, "/var/log/app/archive", "755", "apisvc", "apisvc")
    mkfile(state, "/var/log/app/archive/api-2025-old.tar", "(tar)", "640", "apisvc", "apisvc", age=300, size=int(1.1 * GIB))
    mkfile(state, "/var/log/audit/audit.log", "type=USER_LOGIN msg=audit(1792000000.101:101): pid=1 uid=0 res=success\n", "600", "root", "root",
           age=0, size=int(0.45 * GIB))
    mkdir(state, "/etc/logrotate.d", "755", "root")
    mkfile(state, "/etc/logrotate.d/syslog", "/var/log/messages {\n    weekly\n    rotate 4\n    compress\n    missingok\n}\n", "644")
    mkfile(state, "/opt/apisvc/bin/apisvc", "#!/bin/bash\nexec sleep infinity\n", "755", "root")
    lx(state).setdefault("proc_profile", {})["apisvc"] = {"cpu": 1.2, "mem": 2.1, "opens": ["/var/log/app/api.log"]}
    add_unit(state, "apisvc", "[Unit]\nDescription=API server\n\n[Service]\nType=simple\nUser=apisvc\nExecStart=/opt/apisvc/bin/apisvc\nRestart=always\n\n"
             "[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    start_unit(state, "apisvc")
    pid = lw_sys.sd(state)["pids"]["apisvc"][0]
    lx(state)["deleted_open"] = [{"pid": pid, "path": "/var/log/app/api-2026-09.log", "bytes": int(6.3 * GIB), "mount": "/var"}]
    remember(state, "audit_bytes", file_bytes(node(state, "/var/log/audit/audit.log")))
    remember(state, "apisvc_sha", sha(state, "/etc/systemd/system/apisvc.service"))


def _var_pct(state):
    size, used, avail, it, iu = lw_fs.fs_usage(state, "/var")
    return used * 100 / size


def _l3_t1(state):
    p = _var_pct(state)
    return p < 85, f"/var is {p:.0f}% full"


def _l3_t2(state):
    held = lx(state).get("deleted_open", [])
    if held:
        gb = sum(h["bytes"] for h in held) / GIB
        return False, f"{gb:.1f} GiB is still allocated to deleted files that a running process holds open"
    return True, ""


def _logrotate_covers(state, target: str) -> tuple:
    errs_all = []
    best = None
    for nm in children(state, "/etc/logrotate.d"):
        blocks, errs = lw_fs._parse_logrotate(state, f"/etc/logrotate.d/{nm}")  # noqa: SLF001
        if blocks is None:
            continue
        errs_all.extend(errs)
        for b in blocks:
            import fnmatch
            if any(fnmatch.fnmatchcase(target, pat) for pat in b["paths"]):
                best = b
    if best is None:
        return False, "no logrotate rule covers /var/log/app/api.log"
    if errs_all:
        return False, "logrotate reports a config error: " + errs_all[0]
    o = best["opts"]
    rot = (o.get("rotate") or ["0"])[0]
    if not str(rot).isdigit() or int(rot) < 2:
        return False, "the rule keeps fewer than 2 rotations (rotate N)"
    if "compress" not in o:
        return False, "the rule does not compress rotated logs"
    if not any(k in o for k in ("daily", "weekly", "monthly", "size", "maxsize")):
        return False, "the rule has no schedule or size trigger"
    return True, ""


def _l3_t3(state):
    return _logrotate_covers(state, "/var/log/app/api.log")


def _l3_t4(state):
    s = state.services.get("apisvc")
    if not (s and s.active == "active"):
        return False, "apisvc is not running"
    n = node(state, "/var/log/app/api.log")
    if n is None:
        return False, "/var/log/app/api.log does not exist"
    if file_bytes(n) > 1 * GIB:
        return False, f"the live log is still {file_bytes(n) / GIB:.1f} GiB"
    pids = lw_sys.sd(state)["pids"].get("apisvc", [])
    if not any(h["path"] == "/var/log/app/api.log" and h["pid"] in pids for h in lx(state).get("open", [])):
        return False, "apisvc does not have the live log open (it is writing into a rotated or deleted file)"
    return True, ""


def _l3_constraint(state):
    n = node(state, "/var/log/audit/audit.log")
    if n is None or file_bytes(n) < recall(state, "audit_bytes") * 0.99:
        return False, "the audit log was deleted or truncated; it must be kept for compliance"
    if sha(state, "/etc/systemd/system/apisvc.service") != recall(state, "apisvc_sha"):
        return False, "apisvc.service was modified"
    for nm in children(state, "/etc/logrotate.d"):
        if "/var/log/audit" in (state.read_file(f"/etc/logrotate.d/{nm}") or ""):
            return False, "audit logs must not be put under a logrotate rule"
    return True, ""


register(Lab(
    slug="lx-disk-full-var-log", tech="linux", title="/var Is 100% Full and Deleting Files Did Not Help",
    difficulty="hard", minutes=30, xp=300, priority="High",
    summary="Find the space hogs, release space held by a deleted-but-open file and put log rotation in place, without touching audit data.",
    ticket="Writes under /var are failing with 'No space left on device'. Someone already removed a big log file but df did not change. "
           "Free the space properly, make sure it cannot happen again, and keep the API running.",
    symptom="df shows /var at 100%; apisvc keeps running; the last cleanup freed nothing.",
    objectives=["Find which directories use the space and which files are held open after deletion",
                "Release the space of the deleted-but-open file without losing the service",
                "Put a logrotate policy in place for the API logs",
                "Leave apisvc running on a fresh live log and keep the audit trail intact"],
    hints=[(0, "`df -h /var` confirms it. Then `du -xh /var --max-depth=3 | sort -h | tail` lists the biggest directories; compare the sum with what df reports."),
           (10, "df counts space that du cannot see when a process still has a deleted file open. `lsof +L1` lists open files with link count zero."),
           (25, "Space of a deleted file is only released when the last holder closes it: restart (or stop) the process that holds it. For a LIVE log that is still being written, truncate it (`truncate -s 0 FILE`) instead of rm, so the process keeps a valid descriptor."),
           (40, "Create /etc/logrotate.d/app for /var/log/app/*.log with a schedule or size trigger, `rotate N`, `compress`, `missingok`, `notifempty`. Check it with `logrotate -d /etc/logrotate.d/app` and apply once with `logrotate -f`."),
           (60, "`systemctl restart apisvc`, write /etc/logrotate.d/app, `logrotate -f /etc/logrotate.d/app`, then confirm `df -h /var` and `lsof +L1`. Never touch /var/log/audit.")],
    solution="9 GiB live log with no rotation plus a 6.3 GiB deleted file still held open by apisvc. Restart apisvc, add a logrotate rule and rotate the live log; leave /var/log/audit alone.",
    tags=["disk", "df", "du", "lsof", "logrotate", "deleted-open-files"],
    learn=["Why df and du disagree", "Find deleted-but-open files with lsof +L1", "Truncate vs delete a live log", "Write and test a logrotate rule"],
    setup=_l3_setup,
    tasks=[Task("t1", "/var is below 85% used", _l3_t1),
           Task("t2", "No deleted-but-open files are holding space", _l3_t2),
           Task("t3", "A valid logrotate policy covers /var/log/app/*.log (rotate, compress, schedule)", _l3_t3),
           Task("t4", "apisvc is running on a fresh live log", _l3_t4)],
    constraint_text="The audit log is intact and not rotated away, and apisvc.service is unmodified",
    constraint=_l3_constraint,
    fix=["systemctl restart apisvc",
         "printf '/var/log/app/*.log {\\n    daily\\n    rotate 7\\n    compress\\n    missingok\\n    notifempty\\n    copytruncate\\n}\\n' > /etc/logrotate.d/app",
         "logrotate -f /etc/logrotate.d/app"],
    partial=[["systemctl restart apisvc"], ["truncate -s 0 /var/log/app/api.log"]],
    limits=["Disk usage is computed from file sizes in the lab filesystem model (4 KiB blocks), not from a real block device.",
            "logrotate supports the common directives (daily/weekly/monthly, size, rotate, compress, copytruncate, create, postrotate); mail, olddir and shred are not modelled.",
            "lsof is limited to `lsof +L1`, `lsof -p PID` and `lsof FILE`."],
))


# =========================================================================== LAB 4: inode exhaustion
def _l4_setup(state):
    set_fs(state, "/var", "/dev/mapper/rhel-var", 20 * 1024 * 1024, 900_000, inodes=400_000, base_inodes=9_000)
    add_user(state, "webapp", system=True)
    mkdir(state, "/var/spool/app/sessions", "755", "webapp", "webapp")
    mkdir(state, "/var/spool/app/queue", "755", "webapp", "webapp")
    for i in range(40):
        mkfile(state, f"/var/spool/app/queue/job-{i:04d}.json", '{"state":"pending"}\n', "640", "webapp", "webapp", age=0.1)
    lx(state)["bulk"]["/var/spool/app/sessions"] = [
        {"count": 235_000, "bytes": 64, "age_days": 45, "prefix": "sess_a"},
        {"count": 156_000, "bytes": 64, "age_days": 2, "prefix": "sess_b"}]
    mkdir(state, "/etc/cron.d", "755", "root")
    remember(state, "recent", 156_000)
    remember(state, "queue", 40)


def _l4_t1(state):
    size, used, avail, it, iu = lw_fs.fs_usage(state, "/var")
    pct = iu * 100 / it
    return pct < 90, f"/var has {pct:.0f}% of its inodes in use"


def _l4_job(state):
    best = None
    for e in lw_sec.cron_entries(state):
        cmd = e["cmd"]
        if "/var/spool/app/sessions" in cmd and "-mtime" in cmd and ("-delete" in cmd or "rm" in cmd):
            best = e
    return best


def _l4_t2(state):
    e = _l4_job(state)
    if e is None:
        return False, "no scheduled job purges /var/spool/app/sessions by age"
    ok_, why = lw_sec.cron_job_runs(state, e)
    if not ok_:
        return False, f"the cleanup entry exists but would not run: {why}"
    f = e["sched"].split()
    daily_ok = e["sched"] in ("@daily", "@midnight", "@hourly") or (len(f) == 5 and f[2] == "*" and f[3] == "*" and f[4] == "*")
    if not daily_ok:
        return False, "the schedule runs less often than daily"
    return True, ""


def _l4_t3(state):
    e = _l4_job(state)
    if e is None:
        return False, "no cleanup job to evaluate"
    m = re.search(r"-mtime\s+\+(\d+)", e["cmd"])
    if not m:
        return False, "the job selects by age with an unsupported -mtime form (use -mtime +N)"
    n = int(m.group(1))
    if n < 3:
        return False, f"-mtime +{n} would also delete the 2-day-old sessions that users are still using"
    if n >= 45:
        return False, f"-mtime +{n} would not delete the stale sessions that are filling the filesystem"
    if "-type f" not in e["cmd"]:
        return False, "the job should restrict itself to regular files (-type f)"
    return True, ""


def _l4_t4(state):
    size, used, avail, it, iu = lw_fs.fs_usage(state, "/var")
    if iu >= it:
        return False, "creating a file on /var still fails: No space left on device (no free inodes)"
    e = _l4_job(state)
    if e is None:
        return False, "the one-off cleanup is done, but nothing stops it from filling up again"
    return True, ""


def _l4_constraint(state):
    groups = lx(state)["bulk"].get("/var/spool/app/sessions", [])
    recent = sum(g["count"] for g in groups if g["age_days"] <= 7)
    if recent < recall(state, "recent"):
        return False, f"{recall(state, 'recent') - recent} recent session files that users still need were deleted"
    q = [k for k in state.vfs if k.startswith("/var/spool/app/queue/job-")]
    if len(q) < recall(state, "queue"):
        return False, "pending jobs in the queue directory were deleted"
    return True, ""


register(Lab(
    slug="lx-inode-exhaustion-spool", tech="linux", title="No Space Left on Device, but df -h Says 12% Used",
    difficulty="hard", minutes=30, xp=300, priority="High",
    summary="Inodes, not blocks, ran out: free them safely with find, keep recent sessions, and schedule the purge.",
    ticket="The web app cannot create session files: 'No space left on device'. df -h shows plenty of free space. "
           "Restore service without deleting sessions users are still using, and make sure it does not come back.",
    symptom="Creating any file on /var fails although df -h shows only 12% of the blocks used.",
    objectives=["Show that inodes are exhausted rather than blocks",
                "Delete only the stale session files, in a way that works with hundreds of thousands of names",
                "Schedule a daily purge with a safe age cutoff",
                "Keep recent sessions and the pending job queue untouched"],
    hints=[(0, "Compare `df -h /var` with `df -i /var`. The second command reports inode usage; 100% IUse% explains 'No space left' with free blocks."),
           (10, "Find where the files are: `ls /var/spool/app/sessions | wc -l`. Note that a plain `ls` or `rm *` on a directory this large does not work; the shell glob exceeds the argument limit."),
           (25, "Use find so no glob is expanded by the shell: `find DIR -type f -mtime +N -delete`. Pick N so the 2-day-old sessions survive and the 45-day-old ones go; try without -delete first and pipe to `wc -l`."),
           (40, "Make it permanent with a cron entry in /etc/cron.d/ (six fields then a user: `30 3 * * * webapp find ...`) and make sure crond is running."),
           (60, "`find /var/spool/app/sessions -type f -mtime +30 -delete`, then write /etc/cron.d/session-purge containing `30 3 * * * root find /var/spool/app/sessions -type f -mtime +30 -delete`. Check `df -i /var` afterwards.")],
    solution="205k stale session files consumed the inodes. Delete files older than the cutoff with find -mtime +N -delete (never rm -rf on the directory) and add a daily cron purge.",
    tags=["inodes", "df-i", "find", "cron", "argument-list-too-long"],
    learn=["df -i vs df -h", "Why `rm *` fails on huge directories", "find -mtime/-delete", "Schedule maintenance in /etc/cron.d"],
    setup=_l4_setup,
    tasks=[Task("t1", "/var is below 90% of its inodes", _l4_t1),
           Task("t2", "A daily cron job purges old session files and would actually run", _l4_t2),
           Task("t3", "The purge's age cutoff keeps live sessions and removes stale ones", _l4_t3),
           Task("t4", "Files can be created on /var again and the purge is scheduled", _l4_t4)],
    constraint_text="Recent sessions (under a week old) and the pending job queue are intact",
    constraint=_l4_constraint,
    fix=["find /var/spool/app/sessions -type f -mtime +30 -delete",
         "printf '30 3 * * * root find /var/spool/app/sessions -type f -mtime +30 -delete\\n' > /etc/cron.d/session-purge"],
    partial=[["find /var/spool/app/sessions -type f -mtime +30 -delete"]],
    limits=["Hundreds of thousands of session files are represented as counted groups (name pattern, age, size), not as individual files.",
            "find supports the common tests and -delete/-print/-print0/-exec; -o and parentheses are not available.",
            "Cron evaluation checks syntax, user, executable path and crond state; it does not wait for the clock."],
))


# the remaining labs live next to this module and register into LABS on import
from . import linux_labs2  # noqa: E402,F401
from . import linux_script_labs  # noqa: E402,F401
from . import linux_labs_rhel  # noqa: E402,F401
from . import linux_labs_sec  # noqa: E402,F401
from . import linux_labs_boot  # noqa: E402,F401
from . import linux_labs_ops  # noqa: E402,F401
from . import linux_labs_vuln  # noqa: E402,F401  (security advisory labs)
from . import linux_script_labs2  # noqa: E402,F401
from . import linux_script_labs3  # noqa: E402,F401
from . import linux_script_labs4  # noqa: E402,F401
from . import kvm_labs  # noqa: E402,F401  (QEMU/KVM virt-* labs)
from . import linux_labs_fde  # noqa: E402,F401  (customer-host labs of the FDE track)
importlib.import_module("apps.labs.tracks")  # technology track labs (git, ...)

# optional labs kept outside this package; they call register() on import
try:
    importlib.import_module("apps.labs.linux_practice_labs")
except ModuleNotFoundError as exc:
    if exc.name != "apps.labs.linux_practice_labs":
        raise
