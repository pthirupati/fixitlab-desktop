"""Linux operations: systemd services, a failed unit, disk space, LVM, sudo and cron."""
from __future__ import annotations

from apps.labs.provisioner.simulation import lw_pkg, lw_sec, lw_sys
from apps.labs.provisioner.simulation.linux_labs import add_group, add_unit, add_user, mkdir, mkfile, set_fs, start_unit, unit_exec_ok
from apps.labs.provisioner.simulation.lw_core import file_bytes, lx, node, owner_of
from apps.labs.provisioner.simulation.lw_fs import fs_usage

from .base import Lesson, quiz, run, task
from .util import mode, service_is, text_of

GIB = 1024 ** 3

# =========================================================================== 7: systemd basics
_AGENT_UNIT = ("[Unit]\nDescription=Metrics agent\nAfter=network.target\n\n[Service]\nType=simple\nExecStart=/opt/metrics/bin/agent\n"
               "Restart=on-failure\n\n[Install]\nWantedBy=multi-user.target\n")


def _agent_setup(env):
    s = env.state
    mkfile(s, "/opt/metrics/bin/agent", "#!/bin/bash\nexec sleep infinity\n", "755")
    add_unit(s, "metrics-agent", _AGENT_UNIT)


def _agent_on(env):
    if not service_is(env, "metrics-agent", active="active"):
        return False, "metrics-agent is not running."
    if not service_is(env, "metrics-agent", enabled="enabled"):
        return False, "metrics-agent is running but is not enabled: it will not come back after a reboot."
    return True, ""


SYSTEMD_BASICS = Lesson(
    slug="linux-systemd-services", tech="Linux", title="Services with systemd: running now and after reboot", level="beginner", minutes=15,
    summary="Check a service, start it, make it start at boot and read what it logged.",
    simple="A service is a program that should keep running in the background. systemd is the manager that starts it, "
           "stops it, restarts it and remembers whether it should start at boot.",
    analogy="\"Start\" is switching the light on. \"Enable\" is wiring it to the timer so it also comes on tomorrow.",
    why="\"It worked until the server rebooted\" nearly always means a service was started but never enabled.",
    words=(("unit file", "the text file that describes a service"), ("active", "running right now"),
           ("enabled", "will be started at boot"), ("journal", "the log systemd keeps for every unit")),
    diagram="flowchart LR\n  boot[\"server boots\"] --> target[\"multi-user.target\"]\n  target -->|enabled units| sd[\"systemd\"]\n"
            "  you -->|systemctl start| sd\n  sd --> svc[\"metrics-agent process\"]\n  svc --> j[\"journal\"]",
    parts=(("unit file", "says what to run and as whom", "systemd does not know the service exists"),
           ("enable", "links the unit into the boot target", "the service stays off after a reboot"),
           ("journal", "collects output and systemd's own messages", "a failure leaves no explanation")),
    failures=(("Stopped after a reboot", "systemctl is-enabled NAME", "systemctl enable --now NAME"),
              ("Unit not found", "systemctl cat NAME; check the file name ends in .service", "create or fix the unit file, then daemon-reload"),
              ("Starts and dies again", "journalctl -u NAME", "fix what the log reports; do not just restart it")),
    real_world="Every agent you install (monitoring, backup, security) is a unit like this, and \"enabled and active\" is the acceptance check.",
    setup=_agent_setup,
    steps=(
        run("status", "Read the status", "The monitoring team says this host sends no metrics. Ask systemd about the agent.",
            ["systemctl status metrics-agent"], [r"systemctl\s+status\s+metrics-agent"], ok_codes=(0, 3),
            how="\"inactive (dead)\" means not running; \"disabled\" in the Loaded line means it will not start at boot. Exit status 3 means not active."),
        task("on", "Start it, and keep it", "Start metrics-agent and make sure it also starts at boot.", _agent_on,
             ["systemctl enable --now metrics-agent"], ["start and enable are different things.", "enable --now does both."]),
        run("journal", "Read what it said", "Show the journal entries for this unit.",
            ["journalctl -u metrics-agent --no-pager"], [r"journalctl\s+.*metrics-agent"],
            how="Lines from systemd[1] record starts, stops and failures."),
        quiz("check", "Check your understanding", "A service is active but disabled. What happens after a reboot?",
             ["It starts as before", "It stays stopped", "systemd enables it automatically", "The boot fails"], 1,
             "active describes now; enabled describes boot."),
    ),
)

# =========================================================================== 8: a failed unit
_REPORTD = ("[Unit]\nDescription=Nightly report daemon\nAfter=network.target\n\n[Service]\nType=simple\nUser=reportd\n"
            "ExecStart=/opt/reportd/reportd\nRestart=on-failure\n\n[Install]\nWantedBy=multi-user.target\n")


def _reportd_setup(env):
    s = env.state
    mkdir(s, "/opt/reportd/bin", "755", "root")
    mkfile(s, "/opt/reportd/bin/reportd", "#!/bin/bash\nexec sleep infinity\n", "755")
    add_user(s, "reportd", system=True)
    add_unit(s, "reportd", _REPORTD)
    start_unit(s, "reportd")


def _reportd_fixed(env):
    ok, path, why = unit_exec_ok(env.state, "reportd", use_loaded=False)
    if not ok or path != "/opt/reportd/bin/reportd":
        return False, f"The unit file still starts {path or 'nothing'}" + (f" ({why})." if why else ".")
    if not service_is(env, "reportd", active="active"):
        return False, "The unit file is right but reportd is not running. systemd still holds the old definition until daemon-reload."
    if lw_sys.sd(env.state)["loaded"].get("reportd") != text_of(env, "/etc/systemd/system/reportd.service"):
        return False, "Run systemctl daemon-reload so that systemd reads the changed file."
    if not service_is(env, "reportd", enabled="enabled"):
        return False, "reportd runs now but is not enabled for the next boot."
    return True, ""


FAILED_UNIT = Lesson(
    slug="linux-failed-service", tech="Linux", title="Troubleshoot a service that will not start", level="intermediate", minutes=20,
    summary="Go from symptom to cause: status, journal, the unit file, the fix, daemon-reload and proof.",
    simple="When a service fails, systemd records why. Read that before changing anything, fix the one thing it points "
           "at, and then prove the service is up.",
    analogy="A car that will not start: read the dashboard code before replacing parts.",
    why="This is the most common on-call page on a Linux server.",
    words=(("ExecStart", "the command the unit runs"), ("status=203/EXEC", "systemd could not execute that command"),
           ("daemon-reload", "tell systemd to read unit files again")),
    diagram="flowchart TD\n  s[\"symptom: no nightly report\"] --> st[\"systemctl status\"]\n  st --> j[\"journalctl -u\"]\n  j --> cause{\"203/EXEC\"}\n"
            "  cause --> path[\"compare ExecStart with the file on disk\"]\n  path --> fix[\"edit unit, daemon-reload, restart\"]\n  fix --> proof[\"status is active\"]",
    parts=(("status", "current state and last exit code", "you do not know whether it failed or was never started"),
           ("journal", "the reason", "you are guessing"),
           ("daemon-reload", "loads the edited unit", "systemd keeps running the old definition")),
    failures=(("203/EXEC", "ls -l the path in ExecStart", "correct the path or add execute permission"),
              ("217/USER", "id the User= from the unit", "create the service account"),
              ("Edit has no effect", "systemctl status warns the file changed on disk", "systemctl daemon-reload, then restart")),
    real_world="Upgrades move binaries. A unit file that still points at the old location fails exactly like this.",
    setup=_reportd_setup,
    steps=(
        run("status", "Confirm the symptom", "The nightly report did not arrive. Check the service.",
            ["systemctl status reportd"], [r"systemctl\s+status\s+reportd"], ok_codes=(0, 3),
            how="Look for the Active line and the Process line with its status code."),
        run("journal", "Get the reason", "Read the journal for reportd.", ["journalctl -u reportd --no-pager"], [r"journalctl\s+.*reportd"],
            how="203/EXEC means the file in ExecStart could not be executed."),
        run("compare", "Compare unit and disk", "Print the unit file, then list where the program really is.",
            ["cat /etc/systemd/system/reportd.service", "ls -l /opt/reportd/bin"], [r"(?:cat|systemctl\s+cat)\s+\S*reportd", r"ls\s+.*reportd/bin"],
            how="The unit starts /opt/reportd/reportd; the program is in /opt/reportd/bin/."),
        task("fix", "Fix it properly", "Correct ExecStart, make systemd reload the file, start the service and enable it.", _reportd_fixed,
             ["sed -i 's|ExecStart=/opt/reportd/reportd|ExecStart=/opt/reportd/bin/reportd|' /etc/systemd/system/reportd.service",
              "systemctl daemon-reload", "systemctl restart reportd", "systemctl enable reportd"],
             ["sed -i 's|old|new|' FILE edits in place.", "Four things: edit, daemon-reload, restart, enable."]),
        quiz("check", "Check your understanding", "You edited a unit file and restarted, but nothing changed. Most likely reason?",
             ["The server needs a reboot", "systemd was not told to reload the unit files", "sed does not edit files", "The journal is full"], 1,
             "systemd works from its loaded copy until daemon-reload."),
    ),
)

# =========================================================================== 9: disk space
_APILOG = "/var/log/app/api.log"


def _disk_setup(env):
    s = env.state
    set_fs(s, "/var", "/dev/mapper/rhel-var", 20 * 1024 * 1024, 380_000, inodes=1_310_720, base_inodes=9_000)
    add_user(s, "apisvc", system=True)
    mkdir(s, "/var/log/app", "755", "apisvc", "apisvc")
    mkfile(s, _APILOG, "2026-10-26T13:59:58Z INFO request served\n", "640", "apisvc", "apisvc", size=int(8.7 * GIB))
    mkfile(s, "/var/log/app/debug.log", "2026-10-25T01:00:00Z DEBUG cache warm\n", "640", "apisvc", "apisvc", size=int(4.4 * GIB))
    mkfile(s, "/opt/apisvc/bin/apisvc", "#!/bin/bash\nexec sleep infinity\n", "755")
    lx(s).setdefault("proc_profile", {})["apisvc"] = {"cpu": 1.2, "mem": 2.1, "opens": [_APILOG]}
    add_unit(s, "apisvc", "[Unit]\nDescription=API server\n\n[Service]\nType=simple\nUser=apisvc\nExecStart=/opt/apisvc/bin/apisvc\n"
             "Restart=always\n\n[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    start_unit(s, "apisvc")
    pid = lw_sys.sd(s)["pids"]["apisvc"][0]
    lx(s)["deleted_open"] = [{"pid": pid, "path": "/var/log/app/api-old.log", "bytes": int(6.3 * GIB), "mount": "/var"}]


def _deleted_released(env):
    if lx(env.state).get("deleted_open"):
        return False, "A deleted file is still held open, so its space is not free."
    if not service_is(env, "apisvc", active="active"):
        return False, "The space is free but apisvc is not running. The API must stay up."
    return True, ""


def _log_emptied(env):
    n = node(env.state, _APILOG)
    if not n:
        return False, "api.log is gone. Empty it instead of deleting it, so the service keeps writing to the same file."
    if file_bytes(n) > 1024 * 1024:
        return False, "api.log is still large."
    if owner_of(env.state, _APILOG)[0] != "apisvc":
        return False, "api.log no longer belongs to apisvc."
    size, used, *_ = fs_usage(env.state, "/var")
    pct = used * 100 / size
    return pct < 50, f"/var is still {pct:.0f}% used: a deleted file may still be held open."


DISK_SPACE = Lesson(
    slug="linux-disk-full", tech="Linux", title="Disk full: find the space, including space you cannot see", level="intermediate", minutes=20,
    summary="Use df, du and lsof to free a full filesystem without stopping the application for good.",
    simple="A filesystem has a fixed size. df says how full it is; du says which folders are big. When the two disagree, "
           "a program is still holding a file that was already deleted.",
    analogy="You threw a box away, but someone is still holding it, so the shelf space is not free until they let go.",
    why="A full /var stops databases, logins and logging at the same time.",
    words=(("df", "space used per filesystem"), ("du", "space used per file or folder"),
           ("deleted but open", "removed from the folder, still on disk while a process has it open"), ("truncate", "empty a file but keep it")),
    diagram="flowchart TD\n  app[\"apisvc\"] -->|writes| log[\"api.log\"]\n  app -.holds open.-> gone[\"api-old.log (deleted)\"]\n"
            "  log --> fs[\"/var filesystem\"]\n  gone --> fs\n  du[\"du sees\"] -.-> log\n  df[\"df counts\"] -.-> fs",
    parts=(("df", "the truth about free blocks", "you do not know which filesystem is full"),
           ("du", "finds big files that have names", "you delete at random"),
           ("lsof +L1", "lists open files with no name left", "space stays used and nobody can see why")),
    failures=(("df is full but du totals much less", "lsof +L1", "restart or signal the process holding the file"),
              ("Deleted the log, nothing changed", "the process still has it open", "truncate instead of rm next time"),
              ("No space left on device but df shows room", "df -i", "the filesystem is out of inodes: too many small files")),
    real_world="Add log rotation afterwards, otherwise the same page arrives again in a few weeks.",
    setup=_disk_setup,
    steps=(
        run("df", "Confirm which filesystem", "Check /var.", ["df -h /var"], [r"df\s+(?:-\w+\s+)*/var"],
            how="Use% is the number to watch; Avail is what is left."),
        run("du", "Find the big files", "Show the size of everything under /var/log.", ["du -ah /var/log"], [r"du\s+-\w*\s+\S*/var"],
            how="The total here is far below what df reports as used. Something is missing."),
        run("lsof", "Find the invisible space", "List open files that have been deleted (link count below 1).",
            ["lsof +L1"], [r"lsof\s+\+L1"], ok_codes=(0, 1),
            how="(deleted) with a large SIZE/OFF: the space belongs to a file nobody can see, and the PID says who holds it."),
        task("release", "Release the deleted file", "Make the process let go of it, and leave the API running.", _deleted_released,
             ["systemctl restart apisvc"], ["Closing the process closes its files.", "systemctl restart SERVICE."]),
        task("empty", "Empty the growing log", "Bring /var below 50% by emptying api.log without deleting it.", _log_emptied,
             ["truncate -s 0 /var/log/app/api.log"], ["truncate -s SIZE FILE.", "rm would repeat the problem you just solved."]),
        quiz("check", "Check your understanding", "Why did du report less than df?",
             ["du is inaccurate", "du only counts files that still have a name", "df counts inodes only", "du skips logs"], 1,
             "du walks directory entries. A deleted-but-open file has none, yet its blocks are still allocated."),
    ),
)

# =========================================================================== 10: LVM
_START_LV = lw_pkg.pv_usable(20 * GIB)


def _lvm_setup(env):
    s = env.state
    lvm = lw_pkg.lvm(s)
    lvm["disks"] = {"/dev/sda": 21 * GIB, "/dev/sdb": 20 * GIB, "/dev/sdc": 30 * GIB}
    lvm["pvs"] = {"/dev/sda2": {"vg": "rhel", "size": 20 * GIB}, "/dev/sdb": {"vg": "vg_data", "size": 20 * GIB}}
    lvm["vgs"] = {"rhel": {}, "vg_data": {}}
    lvm["lvs"] = {"rhel/root": {"size": 17 * GIB, "mount": "/", "fstype": "xfs", "fs_size": 17 * GIB},
                  "rhel/swap": {"size": 2 * GIB, "mount": "[SWAP]", "fstype": "swap", "fs_size": 2 * GIB},
                  "vg_data/lv_data": {"size": _START_LV, "mount": "/data", "fstype": "xfs", "fs_size": _START_LV}}
    set_fs(s, "/data", "/dev/mapper/vg_data-lv_data", _START_LV // 1024, 0, inodes=10_485_760, base_inodes=400, lv="vg_data/lv_data")
    mkdir(s, "/data", "755", "root")
    mkfile(s, "/data/pgdump.dump", "(data)", "640", size=int(18.6 * GIB))


def _disk_added(env):
    pv = lw_pkg.lvm(env.state)["pvs"].get("/dev/sdc")
    if not pv:
        return False, "/dev/sdc is not a physical volume yet."
    return pv["vg"] == "vg_data", "/dev/sdc is not part of vg_data yet."


def _data_grown(env):
    lv = lw_pkg.lvm(env.state)["lvs"]["vg_data/lv_data"]
    if lv["size"] <= _START_LV:
        return False, "lv_data has not been extended."
    if lv["fs_size"] < lv["size"]:
        return False, "The logical volume grew but the filesystem did not: /data still shows the old size."
    return True, ""


LVM_EXTEND = Lesson(
    slug="linux-lvm-extend", tech="Linux", title="Grow a filesystem online with LVM", level="advanced", minutes=20,
    summary="Add a new disk to a volume group, extend the logical volume and grow XFS while it stays mounted.",
    simple="LVM puts a layer between disks and filesystems. Disks go into a pool; you cut volumes out of the pool and "
           "can make them bigger later.",
    analogy="Water tanks joined into one supply. Adding a tank raises the pool; you then give one tap a bigger share.",
    why="Databases fill up. With LVM you can add space without downtime.",
    words=(("PV", "physical volume: a disk prepared for LVM"), ("VG", "volume group: the pool"), ("LV", "logical volume: what holds a filesystem"),
           ("xfs_growfs", "stretches an XFS filesystem to the size of its volume")),
    diagram="flowchart LR\n  sdb[\"/dev/sdb\"] --> vg[\"VG vg_data\"]\n  sdc[\"/dev/sdc (new)\"] -->|pvcreate, vgextend| vg\n"
            "  vg -->|lvextend| lv[\"LV lv_data\"]\n  lv -->|xfs_growfs| fs[\"XFS on /data\"]",
    parts=(("pvcreate", "labels the disk", "the group will not accept it"), ("vgextend", "adds it to the pool", "no free space to hand out"),
           ("lvextend", "enlarges the volume", "the filesystem has nowhere to grow"), ("xfs_growfs", "enlarges the filesystem", "df shows no change")),
    failures=(("Insufficient free space", "vgs, column VFree", "add a physical volume to the group first"),
              ("df unchanged after lvextend", "lsblk shows a bigger LV", "grow the filesystem: xfs_growfs or resize2fs"),
              ("Wrong disk initialised", "lsblk before pvcreate", "there is no undo: always confirm the disk is unused")),
    real_world="Always take a snapshot or check the backup first, and confirm the new device name with the storage team.",
    setup=_lvm_setup,
    steps=(
        run("look", "Survey before you touch", "Check the filesystem, the disks and the volume group.",
            ["df -h /data", "lsblk", "vgs"], [r"df\s+(?:-\w+\s+)*/data", r"lsblk\b", r"vgs\b"],
            how="/data is nearly full, /dev/sdc has nothing on it, and VFree of vg_data is 0."),
        task("add", "Put the new disk in the pool", "Prepare /dev/sdc for LVM and add it to vg_data.", _disk_added,
             ["pvcreate /dev/sdc", "vgextend vg_data /dev/sdc"], ["Two commands: pvcreate then vgextend.", "vgextend takes the group name, then the device."]),
        task("grow", "Grow the volume and the filesystem", "Give all free space to lv_data, then grow the XFS filesystem on /data.", _data_grown,
             ["lvextend -l +100%FREE /dev/vg_data/lv_data", "xfs_growfs /data"],
             ["lvextend -l +100%FREE takes everything left.", "XFS grows by mount point: xfs_growfs /data."]),
        run("prove", "Prove it", "Show the new size.", ["df -h /data"], [r"df\s+(?:-\w+\s+)*/data"],
            how="Size is now about 50G and the use percentage has dropped."),
        quiz("check", "Check your understanding", "After lvextend, df still shows the old size. Why?",
             ["LVM needs a reboot", "The filesystem inside the volume has not been grown", "df caches results", "The VG is full"], 1,
             "The volume and the filesystem are separate layers, each resized separately."),
    ),
)

# =========================================================================== 11: sudo
_RULE_FILE = "/etc/sudoers.d/ops-webapp"
_RULE = "%ops ALL=(root) NOPASSWD: /usr/bin/systemctl restart webapp"


def _sudo_setup(env):
    s = env.state
    add_group(s, "ops")
    add_user(s, "dana", groups=("ops",))
    mkfile(s, "/opt/webapp/bin/webapp", "#!/bin/bash\nexec sleep infinity\n", "755")
    add_unit(s, "webapp", "[Unit]\nDescription=Web application\n\n[Service]\nType=simple\nExecStart=/opt/webapp/bin/webapp\n\n"
             "[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    start_unit(s, "webapp")


def _least_privilege(env):
    s = env.state
    if text_of(env, _RULE_FILE) is None:
        return False, f"{_RULE_FILE} does not exist yet."
    if lw_sec.sudoers_syntax_errors(s):
        return False, "There is a syntax error in the sudoers files: sudo would refuse to work for everyone."
    if mode(env, _RULE_FILE) != "440":
        return False, f"{_RULE_FILE} must have mode 440."
    if not lw_sec.sudo_decision(s, "dana", ["/usr/bin/systemctl", "restart", "webapp"])[0]:
        return False, "dana still may not restart webapp."
    for argv in (["/usr/bin/systemctl", "stop", "webapp"], ["/usr/bin/cat", "/etc/shadow"]):
        if lw_sec.sudo_decision(s, "dana", argv)[0]:
            return False, f"Too much access: dana could also run {' '.join(argv)}."
    return True, ""


SUDO = Lesson(
    slug="linux-sudo", tech="Linux", title="sudo with least privilege", level="intermediate", minutes=20,
    summary="Let one team restart one service as root, and nothing else.",
    simple="sudo lets a normal user run a command as another user, usually root. The rules say who may run which command.",
    analogy="Giving the night guard the key to one fuse box, not the master key to the building.",
    why="Handing out full root makes every mistake possible and every action hard to trace.",
    words=(("sudoers", "the rules file; extra rules go in /etc/sudoers.d/"), ("%ops", "the % means a group"),
           ("NOPASSWD", "no password prompt for this command"), ("visudo -c", "checks the syntax")),
    diagram="flowchart LR\n  dana -->|member of| ops[\"group ops\"]\n  ops --> rule[\"/etc/sudoers.d/ops-webapp\"]\n"
            "  rule -->|allows| c[\"systemctl restart webapp as root\"]\n  rule -.denies everything else.-> other[\"other commands\"]",
    parts=(("who", "user or group the rule applies to", "nobody gets the right"), ("run as", "which user the command runs as", "more power than needed"),
           ("command", "the exact program and arguments", "ALL turns the rule into full root")),
    failures=(("sudo: parse error, everyone locked out", "visudo -c", "fix the file; edit with visudo so errors are caught"),
              ("Rule is ignored", "file name in sudoers.d contains a dot or ends with ~", "rename it"),
              ("User is still refused", "sudo -l -U USER", "the command in the rule must match the full path and arguments")),
    real_world="Audits ask who can become root and why. Narrow, named rules answer that.",
    setup=_sudo_setup,
    steps=(
        run("before", "What may dana do today?", "List dana's sudo rights.", ["sudo -l -U dana"], [r"(?:sudo\s+)?-l\s+-U\s+dana|sudo\s+-l\s+-U\s+dana"], ok_codes=(0, 1),
            how="\"not allowed to run sudo\" is the starting point."),
        task("rule", "Write the narrow rule",
             f"Create {_RULE_FILE} so that members of ops may run exactly `systemctl restart webapp` as root without a password. "
             "Give the file mode 440.", _least_privilege,
             [f"echo '{_RULE}' > {_RULE_FILE}", f"chmod 440 {_RULE_FILE}"],
             ["The shape is: %group ALL=(root) NOPASSWD: /full/path arguments", "systemctl lives at /usr/bin/systemctl."]),
        run("validate", "Validate and try it", "Check the syntax, then use the right as dana.",
            ["visudo -c", "su - dana -c 'sudo systemctl restart webapp'"], [r"visudo\s+-c", r"su\s+(?:-\s+)?dana\s+-c\s+.*restart\s+webapp"],
            how="parsed OK for each file, and the restart prints nothing."),
        quiz("check", "Check your understanding", "Which rule is safest for restarting one service?",
             ["%ops ALL=(ALL) ALL", "%ops ALL=(root) /usr/bin/systemctl", "%ops ALL=(root) /usr/bin/systemctl restart webapp",
              "%ops ALL=(root) /usr/bin/bash"], 2,
             "Without arguments, systemctl could stop or mask anything; a shell is full root."),
    ),
)

# =========================================================================== 12: cron
_SCRIPT = "/opt/backup/nightly.sh"
_CRON_FILE = "/etc/cron.d/nightly-backup"


def _cron_setup(env):
    s = env.state
    mkfile(s, "/usr/sbin/crond", "#!/bin/bash\nexec sleep infinity\n", "755")
    add_unit(s, "crond", "[Unit]\nDescription=Command Scheduler\n\n[Service]\nType=simple\nExecStart=/usr/sbin/crond\n\n"
             "[Install]\nWantedBy=multi-user.target\n")
    mkfile(s, _SCRIPT, "#!/bin/bash\n# copies the database dump to the backup share\n", "644")


def _crond_on(env):
    return service_is(env, "crond", active="active", enabled="enabled"), "crond is not both running and enabled."


def _script_runnable(env):
    return mode(env, _SCRIPT) == "755", f"{_SCRIPT} needs mode 755."


def _job_scheduled(env):
    text = text_of(env, _CRON_FILE)
    if text is None:
        return False, f"{_CRON_FILE} does not exist yet."
    entries = [e for e in (lw_sec.parse_cron_line(line, True) for line in text.split("\n")) if e]
    bad = next((e for e in entries if e.get("error")), None)
    if bad:
        return False, f"cron would reject a line: {bad['error']}."
    good = any(e["sched"] == "30 2 * * *" and e["user"] == "root" and e["cmd"].startswith(_SCRIPT) for e in entries)
    return good, "No entry runs the script as root at 02:30 every day."


CRON = Lesson(
    slug="linux-cron", tech="Linux", title="Schedule a job with cron", level="intermediate", minutes=15,
    summary="Make sure the scheduler runs, make the script executable and write a correct cron.d entry.",
    simple="cron is an alarm clock for commands. Each line says at which times to run which command.",
    analogy="A repeating calendar entry that does the task itself.",
    why="Backups, clean-ups and certificate renewals silently stop when one of three things is wrong: the daemon, the "
        "permission or the line.",
    words=(("crond", "the daemon that runs scheduled jobs"), ("five fields", "minute, hour, day of month, month, day of week"),
           ("/etc/cron.d", "system entries; they have a user field after the time")),
    diagram="flowchart LR\n  file[\"/etc/cron.d/nightly-backup\"] --> crond\n  crond -->|02:30 as root| script[\"/opt/backup/nightly.sh\"]",
    parts=(("crond", "wakes every minute and checks", "nothing runs at all"), ("cron.d entry", "time, user, command", "the job is unknown"),
           ("execute bit", "allows the script to start", "the job fails each night")),
    failures=(("Job never runs", "systemctl status crond", "enable --now crond"), ("Runs by hand, not from cron", "cron has a short PATH", "use full paths"),
              ("Line is skipped", "count the fields; cron.d needs a user", "fix the line; check the cron log")),
    real_world="Also send the output to a log and alert on a missing backup, not only on a failed one.",
    setup=_cron_setup,
    steps=(
        run("status", "Is the scheduler even running?", "No backup has appeared for a week.", ["systemctl status crond"],
            [r"systemctl\s+status\s+crond"], ok_codes=(0, 3), how="inactive (dead) explains everything that follows."),
        task("daemon", "Start the scheduler", "Start crond now and at every boot.", _crond_on, ["systemctl enable --now crond"],
             ["enable --now does both."]),
        task("exec", "Make the script executable", f"Give {_SCRIPT} mode 755.", _script_runnable, [f"chmod 755 {_SCRIPT}"], ["chmod MODE FILE"]),
        task("entry", "Write the schedule", f"In {_CRON_FILE}, run the script as root every day at 02:30.", _job_scheduled,
             [f"echo '30 2 * * * root {_SCRIPT}' > {_CRON_FILE}"],
             ["minute hour day month weekday user command", "Quote the line so the shell does not expand the stars."]),
        quiz("check", "Check your understanding", "What does `*/15 * * * *` mean?",
             ["At 15:00 every day", "Every 15 minutes", "On the 15th of the month", "Every 15 hours"], 1,
             "*/15 in the minute field means every value divisible by 15."),
    ),
)

LESSONS = (SYSTEMD_BASICS, FAILED_UNIT, DISK_SPACE, LVM_EXTEND, SUDO, CRON)
