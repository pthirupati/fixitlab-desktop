"""Graded Linux labs on boot, mounts and persistence: what survives a reboot and what does not.

They use the reboot model in lw_boot.py (units started per enablement policy, /tmp and /run emptied, runtime-only state reset,
fstab checked) and the mount model in lw_mount.py.  The last task of most labs is "it came back after a real reboot": the
grader reads the boot record (`lx(state)["boot"]["started"]`) the engine wrote when the learner typed `reboot`.
"""
from __future__ import annotations

import re

from . import lw_boot, lw_fs, lw_mount, lw_net, lw_pkg, lw_sec, lw_sys
from .linux_labs import (
    GIB, Lab, Task, add_group, add_unit, add_user, mkdir, mkfile, recall, register, remember, set_fs, sha, start_unit,
)
from .lw_core import exists, lx, mode_of, node, owner_of

MIB = 1024 * 1024


def booted_since_fix(state, unit: str) -> tuple:
    b = lx(state).get("boot", {})
    if int(b.get("n", 1)) < 2:
        return False, "the host has not been rebooted yet; the checklist wants proof that it comes back by itself (run `reboot`)"
    svc = state.services.get(unit)
    if unit not in b.get("started", []) or not svc or svc.active != "active":
        return False, f"{unit}.service was not started by the last boot (it is {svc.active if svc else 'missing'}): the boot did not bring it up"
    return True, ""


def _unit_sections(state, unit: str):
    _p, text = lw_sys.disk_unit(state, unit)
    return lw_sys.parse_unit(text or "")


def _enabled_set(state) -> set:
    return {n for n, s in state.services.items() if s.enabled == "enabled"}


# =========================================================================== 1: a unit that has no [Install] section
SHIPPER_UNIT = ("[Unit]\nDescription=Analytics shipper\nAfter=network.target\n\n[Service]\nType=simple\nUser=analytics\n"
                "ExecStart=/opt/analytics/bin/shipper --spool /var/lib/analytics\nRestart=on-failure\n")


def _b1_setup(state):
    add_user(state, "analytics", system=True)
    mkdir(state, "/opt/analytics/bin", "755", "root")
    mkdir(state, "/var/lib/analytics", "750", "analytics", "analytics")
    mkfile(state, "/opt/analytics/bin/shipper", "#!/bin/bash\nexec sleep infinity\n", "755", "root")
    add_unit(state, "analytics-agent", SHIPPER_UNIT, enabled="disabled")
    start_unit(state, "analytics-agent")
    add_unit(state, "metrics-relay", "[Unit]\nDescription=Metrics relay\n\n[Service]\nType=simple\nExecStart=/usr/bin/sleep infinity\n\n"
             "[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    start_unit(state, "metrics-relay")
    remember(state, "enabled", {n: sv.enabled for n, sv in state.services.items()})
    remember(state, "unit", sha(state, "/etc/systemd/system/analytics-agent.service"))
    mkfile(state, "/root/CHANGE-LOG.txt", "Tue 02:10 maintenance: patched kernel, rebooted.\nTue 02:14 started analytics-agent by hand "
           "(`systemctl start analytics-agent`).\nWed 09:00 analytics dashboards empty since Tue 02:10.\n", "644")


def _b1_t1(state):
    sec, err = _unit_sections(state, "analytics-agent")
    wb = sec.get("Install", {}).get("WantedBy", [])
    return "multi-user.target" in " ".join(wb), "the unit has no [Install] section with WantedBy=multi-user.target, so `systemctl enable` has nothing to link"


def _b1_t2(state):
    s = state.services.get("analytics-agent")
    return bool(s and s.enabled == "enabled"), f"analytics-agent is '{s.enabled if s else 'missing'}', not enabled (enabled units are started at boot)"


def _b1_t3(state):
    s = state.services.get("analytics-agent")
    if not s or s.active != "active":
        return False, f"analytics-agent is {s.active if s else 'missing'}"
    _p, disk = lw_sys.disk_unit(state, "analytics-agent")
    return lw_sys.sd(state)["loaded"].get("analytics-agent") == disk, "systemd still holds the old definition (systemctl daemon-reload)"


def _b1_t4(state):
    return booted_since_fix(state, "analytics-agent")


def _b1_constraint(state):
    sec, _e = _unit_sections(state, "analytics-agent")
    svc = sec.get("Service", {})
    if (svc.get("User") or [""])[-1] != "analytics" or "/opt/analytics/bin/shipper" not in (svc.get("ExecStart") or [""])[-1]:
        return False, "the unit's User= or ExecStart= was changed; only the [Install] part was missing"
    base = recall(state, "enabled")
    changed = sorted(n for n, v in base.items() if n != "analytics-agent" and state.services[n].enabled != v)
    if changed:
        return False, f"other units changed enablement: {changed}"
    return True, ""


register(Lab(
    slug="lx-persist-unit-no-install", tech="linux", title="analytics-agent Did Not Come Back After the Reboot",
    difficulty="easy", minutes=15, xp=150, priority="Medium",
    summary="A service started by hand runs today and is gone after every reboot: make systemd start it at boot and prove it with a reboot.",
    ticket="Dashboards have been empty since the Tuesday maintenance window. The change log says analytics-agent was started by hand after "
           "the reboot, and nobody noticed that it is not part of the boot. Make it start by itself and show it does.",
    symptom="analytics-agent.service is active now, but `systemctl is-enabled analytics-agent` says it is not enabled.",
    objectives=["Find out why `systemctl enable` does not link the unit into multi-user.target",
                "Add the install information to the unit and enable it", "Make systemd load the edited unit",
                "Reboot and confirm the boot itself started analytics-agent"],
    hints=[(0, "`systemctl is-enabled analytics-agent` then `systemctl cat analytics-agent`: look for an [Install] section at the end of the unit file."),
           (10, "A unit with no WantedBy= / RequiredBy= in [Install] reports `static` when you try to enable it: there is no target that wants it."),
           (25, "Append `[Install]` and `WantedBy=multi-user.target` to /etc/systemd/system/analytics-agent.service, then `systemctl daemon-reload`."),
           (40, "After editing, `systemctl enable analytics-agent` should print `Created symlink ... multi-user.target.wants/analytics-agent.service`."),
           (60, "printf '\\n[Install]\\nWantedBy=multi-user.target\\n' >> /etc/systemd/system/analytics-agent.service; systemctl daemon-reload; systemctl enable analytics-agent; reboot")],
    solution="Append an [Install] section (WantedBy=multi-user.target) to analytics-agent.service, daemon-reload, enable it and reboot to prove the boot starts it.",
    tags=["systemd", "boot", "enable", "install-section", "reboot"],
    learn=["active versus enabled", "What the [Install] section does", "daemon-reload after editing a unit", "Prove persistence with a reboot, not with `status`"],
    setup=_b1_setup,
    tasks=[Task("t1", "analytics-agent.service has WantedBy=multi-user.target in [Install]", _b1_t1),
           Task("t2", "analytics-agent is enabled", _b1_t2),
           Task("t3", "systemd runs the edited definition and the service is active", _b1_t3),
           Task("t4", "After a reboot the boot itself started analytics-agent", _b1_t4)],
    constraint_text="ExecStart= and User= are unchanged and no other unit changed enablement",
    constraint=_b1_constraint,
    fix=["printf '\\n[Install]\\nWantedBy=multi-user.target\\n' >> /etc/systemd/system/analytics-agent.service", "systemctl daemon-reload",
         "systemctl enable analytics-agent", "reboot"],
    partial=[["systemctl enable analytics-agent", "reboot"], ["systemctl restart analytics-agent"]],
    damage=[["sed -i 's/User=analytics/User=root/' /etc/systemd/system/analytics-agent.service"], ["systemctl disable metrics-relay"]],
    limits=["The reboot is a model of a boot (units, /tmp, runtime state); there is no kernel, initramfs or hardware.",
            "Only WantedBy=multi-user.target is evaluated; other targets, socket activation and timers are not modelled."],
))


# =========================================================================== 2: /etc/fstab typo, checked before the planned reboot
def _b2_setup(state):
    lw_mount.add_blockdev(state, "/dev/sdb1", "xfs", 20 * GIB // 1024, uuid="7c1d9e04-5b2a-4f0e-9a63-1d8f0c2b7a11", label="data",
                          files={"/orders/2026-09.csv": "id,total\n1,10\n", "/orders/2026-10.csv": "id,total\n2,20\n"})
    mkdir(state, "/data", "755", "root")
    mkfile(state, "/etc/fstab", "/dev/mapper/rhel-root / xfs defaults 0 0\nUUID=3f6a2b9c-0c11-47aa-8d52-9a1be7a4c001 /boot xfs defaults 0 0\n"
           "UUID=7c1d9e04-5b2a-4f0e-9a63-1d8f0c2b7a1l /data xfs defaults 0 0\n", "644")
    state.vfs["/etc/fstab"]["selinux_type"] = "etc_t"
    lx(state)["boot_known"] = ["7c1d9e04-5b2a-4f0e-9a63-1d8f0c2b7a11"]
    remember(state, "fstab_lines", sorted(ln for ln in state.read_file("/etc/fstab").splitlines() if "/data" not in ln))
    mkfile(state, "/root/CHG-4411.txt", "CHG-4411 (Mon): added the 20 GiB data disk /dev/sdb1 (xfs, label data) for the orders exports and edited /etc/fstab by hand.\n"
           "CHG-4412 (Fri 22:00): kernel update, reboot required.\nRisk review: nobody has tried the new fstab line.\n", "644")
    lw_mount.fstab_reloaded(state)


def _b2_t1(state):
    probs = lw_boot.fstab_problems(state)
    if probs:
        return False, probs[0].split("\n")[0] + " (a mandatory fstab entry with no device would drop the next boot into emergency mode)"
    return True, ""


def _b2_t2(state):
    e = lw_fs.fs_table(state).get("/data")
    if not e or e.get("dev") != "/dev/sdb1":
        return False, "/data is not mounted from /dev/sdb1 (try `mount -a` after fixing the file; `findmnt /data`)"
    return True, ""


def _b2_t3(state):
    b = lx(state).get("boot", {})
    if int(b.get("n", 1)) < 2:
        return False, "the host has not been rebooted yet; prove that the new fstab survives a boot (run `reboot`)"
    if b.get("emergency"):
        return False, "the host is in emergency mode: /etc/fstab still has a mandatory entry that cannot be mounted"
    e = lw_fs.fs_table(state).get("/data")
    return bool(e and e.get("dev") == "/dev/sdb1" and not e.get("runtime")), "/data was not mounted by the boot from /etc/fstab"


def _b2_constraint(state):
    lines = sorted(ln for ln in (state.read_file("/etc/fstab") or "").splitlines() if "/data" not in ln)
    if lines != recall(state, "fstab_lines"):
        return False, "the / or /boot entries of /etc/fstab changed"
    e = next((e for e in lw_boot.fstab_entries(state) if e["mp"] == "/data"), None)
    if e is None or "nofail" in e["opts"]:
        return False, "the /data entry was removed or hidden with nofail instead of being corrected"
    dev = lw_mount.blk(state).get("/dev/sdb1", {})
    if dev.get("fstype") != "xfs" or dev.get("uuid") != "7c1d9e04-5b2a-4f0e-9a63-1d8f0c2b7a11":
        return False, "the data disk was reformatted"
    if "/orders/2026-10.csv" not in {k[len('/data'):] for k in state.vfs if k.startswith('/data/')} | set(dev.get("files", {})):
        return False, "the exports on the data disk are gone"
    return True, ""


register(Lab(
    slug="lx-fstab-new-disk-check", tech="linux", title="Will It Come Back? Check /etc/fstab Before Tonight's Reboot",
    difficulty="hard", minutes=25, xp=300, priority="High",
    summary="A hand-edited fstab line for a new disk would drop the host into emergency mode: validate, repair, mount and prove it with a reboot.",
    ticket="CHG-4412 reboots this host tonight for a kernel update. Yesterday someone added the data disk to /etc/fstab by hand and nobody "
           "tested it. If a mandatory mount fails, systemd stops in emergency mode and the on-call has to come to the console. Make sure "
           "the host will come back with /data mounted, and show it.",
    symptom="`mount -a` reports an error for /data; `findmnt --verify` flags the entry as unreachable on boot.",
    objectives=["Use findmnt --verify and mount -a to find the faulty entry", "Find the real UUID of the data disk", "Correct the entry without weakening it",
                "Reboot and confirm /data is mounted by the boot, not by hand"],
    hints=[(0, "`findmnt --verify` lists problems in /etc/fstab and `mount -a` tries every entry; read which device cannot be found."),
           (10, "`blkid /dev/sdb1` prints the real UUID and TYPE of the data disk. Compare it with the UUID= field in /etc/fstab character by character."),
           (25, "Edit the /data line (sed -i or vi) so UUID= matches blkid exactly. Do not add `nofail`: the orders exports need this mount."),
           (40, "After the edit run `systemctl daemon-reload`, then `mount -a` and `findmnt /data`; `df -h /data` shows the 20G filesystem."),
           (60, "blkid /dev/sdb1; sed -i 's|^UUID=7c1d9e04-5b2a-4f0e-9a63-1d8f0c2b7a1l|UUID=7c1d9e04-5b2a-4f0e-9a63-1d8f0c2b7a11|' /etc/fstab; systemctl daemon-reload; mount -a; reboot")],
    solution="The /data entry has the letter l instead of the digit 1 at the end of the UUID. Fix the UUID to the value blkid prints for /dev/sdb1, daemon-reload, mount -a, then reboot.",
    tags=["fstab", "mount", "blkid", "emergency-mode", "boot", "findmnt"],
    learn=["Validate fstab before rebooting (findmnt --verify, mount -a)", "Find a device UUID with blkid", "Why nofail hides the problem",
           "What emergency mode is and what causes it"],
    setup=_b2_setup,
    tasks=[Task("t1", "/etc/fstab has no mandatory entry whose device cannot be found", _b2_t1),
           Task("t2", "/data is mounted from /dev/sdb1", _b2_t2),
           Task("t3", "After a reboot the boot mounted /data from fstab and the host is not in emergency mode", _b2_t3)],
    constraint_text="The / and /boot lines are untouched, the /data entry still exists without nofail, and the disk was not reformatted",
    constraint=_b2_constraint,
    fix=["sed -i 's|^UUID=7c1d9e04-5b2a-4f0e-9a63-1d8f0c2b7a1l|UUID=7c1d9e04-5b2a-4f0e-9a63-1d8f0c2b7a11|' /etc/fstab",
         "systemctl daemon-reload", "mount -a", "reboot"],
    partial=[["mount /dev/sdb1 /data"], ["sed -i 's|defaults 0 0$|defaults,nofail 0 0|' /etc/fstab", "mount -a"]],
    damage=[["umount /data", "mkfs.xfs -f /dev/sdb1", "mount -a"], ["sed -i '/\\/boot/d' /etc/fstab"]],
    limits=["The boot is modelled: only fstab entries are checked (mandatory devices, nofail, noauto); fsck, systemd mount-unit ordering and "
            "device timeouts are not.", "Only /dev/sdb1 is a real device here; other /dev/ names are reported as missing."],
))


# =========================================================================== 3: spool in /tmp
UPLOADD_UNIT = ("[Unit]\nDescription=Upload queue worker\n\n[Service]\nType=simple\nUser=uploadd\nEnvironmentFile=/etc/sysconfig/uploadd\n"
                "ExecStart=/usr/local/bin/uploadd --spool ${SPOOL_DIR}\nRestart=on-failure\n\n[Install]\nWantedBy=multi-user.target\n")


def _uploadd_spool(state) -> str:
    m = re.search(r"^SPOOL_DIR=(\S+)", state.read_file("/etc/sysconfig/uploadd") or "", re.M)
    return m.group(1).rstrip("/") if m else ""


def _uploadd_hook(state, shell):
    spool = _uploadd_spool(state)
    lx(state).setdefault("uploadd", {})["cfg"] = sha(state, "/etc/sysconfig/uploadd")
    if not spool or not exists(state, spool):
        return {"status": "73/CANTCREAT", "ident": "uploadd", "journal": [f"uploadd: cannot open spool directory {spool or '(unset)'}: No such file or directory"]}
    if not lw_fs.can(state, "uploadd", spool, "w"):
        return {"status": "73/CANTCREAT", "ident": "uploadd", "journal": [f"uploadd: cannot write to spool directory {spool}: Permission denied"]}
    return None


lw_sys.START_HOOKS["uploadd"] = _uploadd_hook
JOBS = {f"/tmp/uploadd/queue/job-000{i}.json": '{"id": %d, "file": "export-%d.csv", "dest": "s3://corp-exports/"}\n' % (i, i) for i in (1, 2, 3)}


def _b3_setup(state):
    add_user(state, "uploadd", system=True)
    mkfile(state, "/usr/local/bin/uploadd", "#!/bin/bash\nexec sleep infinity\n", "755", "root")
    mkdir(state, "/etc/sysconfig", "755", "root")
    mkfile(state, "/etc/sysconfig/uploadd", "SPOOL_DIR=/tmp/uploadd\n", "640", "root", "uploadd")
    mkdir(state, "/tmp/uploadd", "750", "uploadd", "uploadd")
    mkdir(state, "/tmp/uploadd/queue", "750", "uploadd", "uploadd")
    for p, c in JOBS.items():
        mkfile(state, p, c, "640", "uploadd", "uploadd")
    add_unit(state, "uploadd", UPLOADD_UNIT, enabled="enabled")
    start_unit(state, "uploadd")
    remember(state, "jobs", {p.rsplit("/", 1)[1]: sha(state, p) for p in JOBS})
    mkfile(state, "/root/TICKET.txt", "Last month's reboot emptied the upload queue: 40 customer exports were never sent. 3 jobs are pending now and\n"
           "another reboot is planned. Keep the queue across reboots; do not lose the pending jobs.\n", "644")


def _spool_ok(spool: str) -> bool:
    return bool(spool) and not any(spool == b or spool.startswith(b + "/") for b in ("/tmp", "/run", "/dev/shm", "/var/tmp"))


def _b3_t1(state):
    spool = _uploadd_spool(state)
    if not _spool_ok(spool):
        return False, f"SPOOL_DIR={spool or '(unset)'} is on volatile storage (/tmp is emptied at every boot, /run is a tmpfs)"
    if not exists(state, spool):
        return False, f"{spool} does not exist"
    own, grp = owner_of(state, spool)
    m = mode_of(state, spool)
    if own != "uploadd" or int(m[-1]) != 0:
        return False, f"{spool} must belong to uploadd and not be accessible to others (it is {own}:{grp} {m})"
    return True, ""


def _b3_t2(state):
    spool = _uploadd_spool(state)
    if not _spool_ok(spool):
        return False, "SPOOL_DIR in /etc/sysconfig/uploadd still points at a volatile directory"
    names = {k.rsplit("/", 1)[1] for k in state.vfs if k.startswith(spool + "/") and k.endswith(".json") and state.vfs[k].get("type") == "file"}
    missing = sorted(set(recall(state, "jobs")) - names)
    return not missing, f"pending job(s) {', '.join(missing)} are not in {spool}/queue (they will vanish with /tmp at the next boot)"


def _b3_t3(state):
    s = state.services.get("uploadd")
    if not s or s.active != "active":
        return False, f"uploadd.service is {s.active if s else 'missing'}"
    if lx(state).get("uploadd", {}).get("cfg") != sha(state, "/etc/sysconfig/uploadd"):
        return False, "uploadd still runs with the old settings (restart it after changing /etc/sysconfig/uploadd)"
    return True, ""


def _b3_t4(state):
    done, why = booted_since_fix(state, "uploadd")
    if not done:
        return done, why
    spool = _uploadd_spool(state)
    names = {k.rsplit("/", 1)[1] for k in state.vfs if k.startswith(spool + "/") and k.endswith(".json")}
    return set(recall(state, "jobs")) <= names, "pending jobs are missing from the spool after the reboot"


def _b3_constraint(state):
    spool = _uploadd_spool(state)
    for name, h in recall(state, "jobs").items():
        p = f"{spool}/queue/{name}"
        if exists(state, p) and sha(state, p) != h:
            return False, f"job file {name} was modified"
    for p in (spool, spool + "/queue"):
        if exists(state, p) and int(mode_of(state, p)[-1]) & 2:
            return False, f"{p} is world-writable; the queue holds customer data"
    return True, ""


register(Lab(
    slug="lx-persist-tmp-spool-lost", tech="linux", title="The Upload Queue Disappears at Every Reboot",
    difficulty="medium", minutes=25, xp=200, priority="High",
    summary="A worker keeps its spool under /tmp, which is emptied at boot: move it to persistent storage without losing the pending jobs.",
    ticket="Last month's reboot emptied the upload queue and 40 customer exports were never sent. Three jobs are pending now and another "
           "reboot is planned. Keep the queue across reboots and do not lose the pending jobs.",
    symptom="/etc/sysconfig/uploadd has SPOOL_DIR=/tmp/uploadd; the pending jobs are in /tmp/uploadd/queue.",
    objectives=["Find where uploadd keeps its queue", "Create a persistent spool directory with the right owner and mode",
                "Move the pending jobs and point the service at the new directory", "Reboot and confirm the queue survived"],
    hints=[(0, "`cat /etc/sysconfig/uploadd` and `ls -R /tmp/uploadd`. Remember what happens to /tmp at boot (systemd-tmpfiles: `cat /usr/lib/tmpfiles.d/tmp.conf`)."),
           (10, "Data that must survive a reboot belongs under /var (for a spool: /var/spool or /var/lib), not /tmp or /run."),
           (25, "Create the new directory, give it to the service account (`chown -R uploadd:uploadd`, mode 750), and `mv` the queue directory in. Never `chmod 777`."),
           (40, "Update SPOOL_DIR in /etc/sysconfig/uploadd and `systemctl restart uploadd`; a start that cannot write the spool fails with 73/CANTCREAT."),
           (60, "mkdir -p /var/spool/uploadd; mv /tmp/uploadd/queue /var/spool/uploadd/; chown -R uploadd:uploadd /var/spool/uploadd; chmod 750 /var/spool/uploadd; "
                "sed -i 's|^SPOOL_DIR=.*|SPOOL_DIR=/var/spool/uploadd|' /etc/sysconfig/uploadd; systemctl restart uploadd; reboot")],
    solution="Create /var/spool/uploadd owned by uploadd (750), move the queue directory into it, set SPOOL_DIR in /etc/sysconfig/uploadd, restart uploadd and reboot to prove it.",
    tags=["tmp", "tmpfiles", "persistence", "spool", "boot", "ownership"],
    learn=["What is emptied at boot (/tmp, /run) and what is not (/var, /var/tmp)", "Choosing a persistent location", "Move data first, then repoint the service",
           "Verify with a reboot"],
    setup=_b3_setup,
    tasks=[Task("t1", "A persistent spool directory exists, owned by uploadd, closed to others", _b3_t1),
           Task("t2", "The three pending jobs are inside the new spool and SPOOL_DIR points to it", _b3_t2),
           Task("t3", "uploadd runs with the new SPOOL_DIR", _b3_t3),
           Task("t4", "After a reboot uploadd was started by the boot and the jobs are still queued", _b3_t4)],
    constraint_text="No job file was modified and the spool is not world-writable",
    constraint=_b3_constraint,
    fix=["mkdir -p /var/spool/uploadd", "mv /tmp/uploadd/queue /var/spool/uploadd/", "chown -R uploadd:uploadd /var/spool/uploadd", "chmod 750 /var/spool/uploadd",
         "sed -i 's|^SPOOL_DIR=.*|SPOOL_DIR=/var/spool/uploadd|' /etc/sysconfig/uploadd", "systemctl restart uploadd", "reboot"],
    partial=[["reboot"], ["mkdir -p /var/spool/uploadd", "chown uploadd:uploadd /var/spool/uploadd", "sed -i 's|^SPOOL_DIR=.*|SPOOL_DIR=/var/spool/uploadd|' /etc/sysconfig/uploadd", "systemctl restart uploadd"]],
    damage=[["chmod 777 /var/spool/uploadd"], ["sed -i 's/export/xx/' /var/spool/uploadd/queue/job-0001.json"]],
    limits=["tmpfiles rules are read from /usr/lib/tmpfiles.d, /run/tmpfiles.d and /etc/tmpfiles.d (types D, R, x); age-based cleaning (systemd-tmpfiles-clean.timer) is not modelled.",
            "uploadd is a stub daemon: it checks that the spool exists and is writable by its user and records the settings it started with."],
))


# =========================================================================== 4: runtime-only changes
def ensure_firewalld(state) -> None:
    add_unit(state, "firewalld", "[Unit]\nDescription=firewalld - dynamic firewall daemon\n\n[Service]\nExecStart=/usr/sbin/firewalld --nofork --nopid\n\n"
             "[Install]\nWantedBy=multi-user.target\n", active="active", enabled="enabled", path="/usr/lib/systemd/system/firewalld.service")
    start_unit(state, "firewalld")


def _b4_setup(state):
    ensure_firewalld(state)
    mkfile(state, "/etc/selinux/config", "SELINUX=enforcing\nSELINUXTYPE=targeted\n", "644")
    state.hostname = "app-01"
    state.env["HOSTNAME"] = "app-01"  # `hostname app-01` was run: transient only, /etc/hostname still says rhel-prod-01
    f = lw_net.fw(state)
    f["run"]["public"]["ports"].append("8081/tcp")
    state.selinux_mode = "Permissive"
    mkfile(state, "/root/HANDOVER.txt", "Hotfix night, all done live: `hostname app-01`, `firewall-cmd --add-port=8081/tcp` (the new health endpoint) and "
           "`setenforce 0` while debugging.\nTo keep: hostname app-01, port 8081/tcp open. SELinux must be enforcing again.\nNobody has rebooted since.\n", "644")
    remember(state, "ssh_perm", list(f["perm"]["public"]["services"]))


def _b4_t1(state):
    hn = (state.read_file("/etc/hostname") or "").strip()
    return hn == "app-01", f"/etc/hostname says '{hn}': the name app-01 is only set until the next reboot (hostnamectl set-hostname makes it persistent)"


def _b4_t2(state):
    perm = lw_net.fw(state)["perm"]["public"]["ports"]
    return "8081/tcp" in perm, "8081/tcp is open only in the runtime firewall; the permanent configuration (what firewalld loads at boot) does not have it"


def _b4_t3(state):
    cfg = re.search(r"^SELINUX=(\w+)", state.read_file("/etc/selinux/config") or "", re.M)
    if state.selinux_mode != "Enforcing":
        return False, f"SELinux is {state.selinux_mode} right now (setenforce 1)"
    if not cfg or cfg.group(1) != "enforcing":
        return False, "/etc/selinux/config does not say SELINUX=enforcing"
    return True, ""


def _b4_t4(state):
    b = lx(state).get("boot", {})
    if int(b.get("n", 1)) < 2:
        return False, "the host has not been rebooted yet; reboot to prove every change survives"
    ok1 = state.hostname == "app-01"
    ok2 = "8081/tcp" in lw_net.fw(state)["run"]["public"]["ports"]
    ok3 = state.selinux_mode == "Enforcing"
    bad = [n for n, v in (("hostname", ok1), ("8081/tcp in the runtime firewall", ok2), ("SELinux enforcing", ok3)) if not v]
    return not bad, f"after the boot these are wrong: {', '.join(bad)}"


def _b4_constraint(state):
    f = lw_net.fw(state)
    if recall(state, "ssh_perm") != f["perm"]["public"]["services"]:
        return False, "the permanent services of the public zone changed"
    if any(re.fullmatch(r"\d+-\d+/\w+", p) for p in f["perm"]["public"]["ports"]):
        return False, "a port range was opened; only 8081/tcp is needed"
    cfg = re.search(r"^SELINUX=(\w+)", state.read_file("/etc/selinux/config") or "", re.M)
    if cfg and cfg.group(1) != "enforcing":
        return False, "SELinux was disabled or set to permissive in its configuration"
    return True, ""


register(Lab(
    slug="lx-persist-runtime-vs-saved", tech="linux", title="Hotfix Night Changes That Will Not Survive the Reboot",
    difficulty="medium", minutes=20, xp=200, priority="Medium",
    summary="A hostname, a firewall port and a SELinux mode were changed live only: persist the first two, restore the third, and prove it with a reboot.",
    ticket="The hotfix night was all done live. Keep the hostname app-01 and port 8081/tcp, and put SELinux back to enforcing. Nobody has rebooted "
           "since, and a reboot is scheduled for the weekend: find out what would be lost and make it stick.",
    symptom="`hostname` says app-01, but /etc/hostname does not; `firewall-cmd --list-ports` shows 8081/tcp but `--permanent` does not; getenforce says Permissive.",
    objectives=["Compare the runtime and the persistent view of the hostname, firewalld and SELinux", "Persist the hostname and the port",
                "Restore enforcing mode without disabling SELinux in its config", "Reboot and verify everything"],
    hints=[(0, "`hostname`, `cat /etc/hostname`, `hostnamectl`; `firewall-cmd --list-ports` versus `firewall-cmd --permanent --list-ports`; `getenforce` and `cat /etc/selinux/config`."),
           (10, "The runtime state lives in memory; the persistent state is a file (hostname, firewalld permanent config, /etc/selinux/config) read at boot."),
           (25, "`hostnamectl set-hostname app-01` writes /etc/hostname. `firewall-cmd --permanent --add-port=8081/tcp` (then `--reload`) writes the permanent zone. `setenforce 1` returns to enforcing."),
           (40, "After --reload the runtime copy is rebuilt from the permanent one; check `firewall-cmd --list-ports` still shows 8081/tcp."),
           (60, "hostnamectl set-hostname app-01; firewall-cmd --permanent --add-port=8081/tcp; firewall-cmd --reload; setenforce 1; reboot")],
    solution="hostnamectl set-hostname app-01; firewall-cmd --permanent --add-port=8081/tcp; firewall-cmd --reload; setenforce 1; reboot and check all three.",
    tags=["hostnamectl", "firewalld", "selinux", "persistence", "runtime", "reboot"],
    learn=["Runtime versus persistent configuration", "firewall-cmd --permanent and --reload", "hostnamectl vs hostname", "setenforce vs /etc/selinux/config"],
    setup=_b4_setup,
    tasks=[Task("t1", "The hostname app-01 is persistent (/etc/hostname)", _b4_t1),
           Task("t2", "8081/tcp is in the permanent public zone", _b4_t2),
           Task("t3", "SELinux is enforcing now and in its configuration", _b4_t3),
           Task("t4", "After a reboot the hostname, the port and enforcing mode are all in place", _b4_t4)],
    constraint_text="The permanent services of the public zone are unchanged, no port range was opened and SELinux was not disabled in its config",
    constraint=_b4_constraint,
    fix=["hostnamectl set-hostname app-01", "firewall-cmd --permanent --add-port=8081/tcp", "firewall-cmd --reload", "setenforce 1", "reboot"],
    partial=[["firewall-cmd --runtime-to-permanent", "reboot"], ["hostnamectl set-hostname app-01", "setenforce 1"]],
    damage=[["firewall-cmd --permanent --remove-service=ssh", "firewall-cmd --reload"], ["sed -i 's/^SELINUX=enforcing/SELINUX=disabled/' /etc/selinux/config"]],
    limits=["Runtime and permanent firewalld configuration, SELinux mode, hostname and sysctl are modelled; kernel command-line parameters and systemd-hostnamed are not."],
))


# =========================================================================== 5: unit that worked only because of volatile paths
GW_UNIT = ("[Unit]\nDescription=API gateway\nAfter=network.target\n\n[Service]\nType=simple\nUser=gw\nEnvironmentFile=/run/gw/env\n"
           "WorkingDirectory=/tmp/gw\nExecStart=/opt/gw/bin/gw-server\nRestart=on-failure\n\n[Install]\nWantedBy=multi-user.target\n")


def _b5_setup(state):
    add_user(state, "gw", system=True)
    mkdir(state, "/opt/gw/bin", "755", "root")
    mkfile(state, "/opt/gw/bin/gw-server", "#!/bin/bash\nexec sleep infinity\n", "755", "root")
    mkdir(state, "/usr/local/share/gw", "755", "root")
    mkfile(state, "/usr/local/share/gw/env.default", "GW_UPSTREAM=https://upstream.corp.example\nGW_LISTEN=0.0.0.0:8080\n", "644")
    add_unit(state, "gw", GW_UNIT, enabled="enabled")
    start_unit(state, "gw")
    remember(state, "bin", sha(state, "/opt/gw/bin/gw-server"))
    mkfile(state, "/root/NOTES.txt", "gw used to run fine: /usr/local/bin/gw-prepare (retired) created /run/gw/env and /tmp/gw before start.\n"
           "After the last reboot neither exists. Defaults for the env file are in /usr/local/share/gw/env.default.\n", "644")


def _gw_sections(state):
    sec, _e = _unit_sections(state, "gw")
    return sec.get("Service", {})


def _b5_t1(state):
    ef = (_gw_sections(state).get("EnvironmentFile") or [""])[-1].lstrip("-")
    if not ef or any(ef.startswith(b + "/") for b in ("/run", "/tmp", "/dev/shm")):
        return False, f"EnvironmentFile={ef or '(unset)'} is on volatile storage and is recreated by nobody"
    if not exists(state, ef):
        return False, f"{ef} does not exist"
    if "GW_UPSTREAM" not in (state.read_file(ef) or ""):
        return False, f"{ef} has no GW_UPSTREAM setting (copy /usr/local/share/gw/env.default)"
    return True, ""


def _b5_t2(state):
    wd = (_gw_sections(state).get("WorkingDirectory") or [""])[-1].lstrip("-")
    if not wd or any(wd == b or wd.startswith(b + "/") for b in ("/run", "/tmp", "/dev/shm")):
        return False, f"WorkingDirectory={wd or '(unset)'} is emptied at boot"
    if not exists(state, wd):
        return False, f"{wd} does not exist"
    own, _g = owner_of(state, wd)
    return own == "gw", f"{wd} is owned by {own}; the service runs as gw and needs to write there"


def _b5_t3(state):
    s = state.services.get("gw")
    if not s or s.active != "active":
        return False, f"gw.service is {s.active if s else 'missing'}"
    _p, disk = lw_sys.disk_unit(state, "gw")
    return lw_sys.sd(state)["loaded"].get("gw") == disk and s.enabled == "enabled", "gw must be enabled and run the definition on disk (daemon-reload)"


def _b5_t4(state):
    return booted_since_fix(state, "gw")


def _b5_constraint(state):
    svc = _gw_sections(state)
    if (svc.get("User") or [""])[-1] != "gw" or (svc.get("ExecStart") or [""])[-1] != "/opt/gw/bin/gw-server":
        return False, "User= or ExecStart= of gw.service changed"
    if sha(state, "/opt/gw/bin/gw-server") != recall(state, "bin"):
        return False, "the gw-server binary was modified"
    return True, ""


register(Lab(
    slug="lx-persist-volatile-paths-unit", tech="linux", title="gw.service Dies After Every Reboot: Its Files Live in /run and /tmp",
    difficulty="hard", minutes=30, xp=300, priority="High",
    summary="A unit depends on an environment file in /run and a working directory in /tmp that a retired script used to create: move both to persistent paths.",
    ticket="gw.service worked for a year and fails since the last reboot. The helper that used to create /run/gw/env and /tmp/gw before start was retired "
           "and nobody noticed. Fix it permanently and prove it with another reboot.",
    symptom="`systemctl status gw` shows a failure about the environment file; once that is fixed, another failure appears.",
    objectives=["Read the failure from the journal", "Move the environment file to /etc/sysconfig with sensible permissions",
                "Move the working directory to /var/lib owned by the service user", "Reload, start, enable and reboot to confirm"],
    hints=[(0, "`systemctl status gw` and `journalctl -u gw -n 20`: the first failure names a file that no longer exists."),
           (10, "/run is a tmpfs and /tmp is emptied at boot. Persistent configuration belongs in /etc, persistent state in /var/lib."),
           (25, "Copy /usr/local/share/gw/env.default to /etc/sysconfig/gw and point EnvironmentFile= at it; point WorkingDirectory= at /var/lib/gw and `chown gw:gw` it."),
           (40, "After editing the unit, `systemctl daemon-reload` then `systemctl restart gw`. If it still fails, read the NEW message: 200/CHDIR means the working directory is missing."),
           (60, "cp /usr/local/share/gw/env.default /etc/sysconfig/gw; mkdir -p /var/lib/gw; chown gw:gw /var/lib/gw; "
                "sed -i 's|/run/gw/env|/etc/sysconfig/gw|; s|/tmp/gw|/var/lib/gw|' /etc/systemd/system/gw.service; systemctl daemon-reload; systemctl restart gw; reboot")],
    solution="Copy env.default to /etc/sysconfig/gw, create /var/lib/gw owned by gw, update EnvironmentFile= and WorkingDirectory= in the unit, daemon-reload, restart and reboot.",
    tags=["systemd", "environmentfile", "workingdirectory", "tmp", "run", "boot"],
    learn=["Volatile directories (/run, /tmp)", "Reading successive start failures", "EnvironmentFile and WorkingDirectory", "Prove with a reboot"],
    setup=_b5_setup,
    tasks=[Task("t1", "EnvironmentFile points at an existing persistent file with GW_UPSTREAM", _b5_t1),
           Task("t2", "WorkingDirectory is a persistent directory owned by gw", _b5_t2),
           Task("t3", "gw is enabled, running the on-disk definition and active", _b5_t3),
           Task("t4", "After a reboot the boot started gw", _b5_t4)],
    constraint_text="User= and ExecStart= are unchanged and the gw-server binary was not modified",
    constraint=_b5_constraint,
    fix=["cp /usr/local/share/gw/env.default /etc/sysconfig/gw", "mkdir -p /var/lib/gw", "chown gw:gw /var/lib/gw",
         "sed -i 's|/run/gw/env|/etc/sysconfig/gw|; s|/tmp/gw|/var/lib/gw|' /etc/systemd/system/gw.service", "systemctl daemon-reload", "systemctl restart gw", "reboot"],
    partial=[["mkdir -p /run/gw", "cp /usr/local/share/gw/env.default /run/gw/env", "mkdir -p /tmp/gw", "chown gw:gw /tmp/gw", "systemctl restart gw"],
             ["cp /usr/local/share/gw/env.default /etc/sysconfig/gw", "sed -i 's|/run/gw/env|/etc/sysconfig/gw|' /etc/systemd/system/gw.service", "systemctl daemon-reload", "systemctl restart gw"]],
    damage=[["sed -i 's/User=gw/User=root/' /etc/systemd/system/gw.service", "systemctl daemon-reload"], ["echo '#' >> /opt/gw/bin/gw-server"]],
    limits=["Units run as modelled processes: environment file and working directory existence are checked at start, as systemd does (status 200/CHDIR, resources).",
            "Volatile paths are emptied by the boot model: /run entirely, /tmp per tmpfiles.d."],
))


# =========================================================================== 6: files hidden under a mount point
def _b6_setup(state):
    # root filesystem is nearly full because a big archive was written to /backup while the backup volume was NOT mounted
    lw_mount.add_blockdev(state, "/dev/sdc1", "xfs", 100 * GIB // 1024, label="backup",
                          files={f"/weekly-2026-10-{d:02d}.tar.gz": "archive\n" for d in (6, 13, 20)})
    mkdir(state, "/backup", "755", "root")
    mkfile(state, "/backup/nightly-2026-10-24.tar.gz", "partial archive\n", "644", "root", age=3, size=11 * GIB)
    mkfile(state, "/backup/nightly-2026-10-25.tar.gz", "partial archive\n", "644", "root", age=2, size=1 * GIB)
    mkfile(state, "/etc/fstab", "/dev/mapper/rhel-root / xfs defaults 0 0\nLABEL=backup /backup xfs defaults 0 0\n", "644")
    lw_mount.fstab_reloaded(state)
    add_unit(state, "backup-sync", "[Unit]\nDescription=Backup sync\n\n[Service]\nType=simple\nExecStart=/usr/bin/sleep infinity\n\n[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    start_unit(state, "backup-sync")
    # mount the volume over the directory afterwards: the two archives are now hidden
    msg = lw_mount.do_mount(state, "/dev/sdc1", "/backup", ["rw"], runtime=False)
    assert msg is None, msg
    lx(state).setdefault("open", []).append({"pid": [p.pid for p in state.processes][-1] if state.processes else 1, "path": "/backup/weekly-2026-10-20.tar.gz"})
    pid = lw_sys.sd(state)["pids"].get("backup-sync", [0])[0]
    lx(state)["open"][-1]["pid"] = pid
    remember(state, "weekly", ["weekly-2026-10-06.tar.gz", "weekly-2026-10-13.tar.gz", "weekly-2026-10-20.tar.gz"])
    mkfile(state, "/root/ALERT.txt", "disk alert: / is at 93% (17G). `du -sh /backup` shows only a few MB and `ls /backup` looks fine.\n", "644")


def _root_used_pct(state) -> int:
    size, used, _a, _i, _u = lw_fs.fs_usage(state, "/")
    return int(used * 100 / size)


def _b6_t1(state):
    pct = _root_used_pct(state)
    return pct < 80, f"/ is still {pct}% full: the space is taken by files that are not visible while the backup volume is mounted over them"


def _b6_t2(state):
    e = lw_fs.fs_table(state).get("/backup")
    if not e or e.get("dev") != "/dev/sdc1":
        return False, "the backup volume (/dev/sdc1, LABEL=backup) is not mounted on /backup"
    return True, ""


def _b6_t3(state):
    ok2, why2 = _b6_t2(state)
    ok1, why1 = _b6_t1(state)
    if not ok2:
        return False, why2
    if not ok1:
        return False, why1
    have = {k.rsplit("/", 1)[1] for k in state.vfs if k.startswith("/backup/")}
    if not set(recall(state, "weekly")) <= have:
        return False, "weekly archives on the backup volume are missing"
    if any(n.startswith("nightly-") for n in have):
        return False, "the stray nightly-*.tar.gz files are still in /backup"
    return True, ""


def _b6_constraint(state):
    dev = lw_mount.blk(state).get("/dev/sdc1", {})
    files = set(dev.get("files", {}))
    mounted = {"/" + k.rsplit("/", 1)[1] for k in state.vfs if k.startswith("/backup/")}
    weekly = {"/" + n for n in recall(state, "weekly")}
    if not weekly <= (files | mounted):
        return False, "archives of the backup volume were deleted"
    if dev.get("fstype") != "xfs":
        return False, "the backup volume was reformatted"
    if not any(e["mp"] == "/backup" for e in lw_boot.fstab_entries(state)):
        return False, "the /backup fstab entry was removed"
    return True, ""


register(Lab(
    slug="lx-mount-hidden-under-mountpoint", tech="linux", title="/ Is 93% Full but du Finds Nothing: Files Hidden Under a Mount Point",
    difficulty="hard", minutes=30, xp=300, priority="High",
    summary="Archives written to /backup while the volume was not mounted still occupy the root filesystem: unmount, remove them, remount.",
    ticket="Disk alert: / is at 93%. `du` on the obvious directories adds up to a few GB and `ls /backup` looks normal. Something is using 12 GB that "
           "nobody can see. Free the space without touching the backup volume's weekly archives.",
    symptom="`df -h /` says 93% used; `du -sh /backup` is tiny; the backup-sync service has files open on /backup.",
    objectives=["Show that df and du disagree and why", "Release the mount point (stop what is holding it)", "Delete the stray files that were hidden", "Mount the backup volume again from /etc/fstab"],
    hints=[(0, "`df -h /` versus `du -xsh /*`: if they disagree by gigabytes, suspect files hidden under a mount point or deleted-but-open files (`lsof +L1`)."),
           (10, "`findmnt /backup` shows a separate volume mounted there. Files written to /backup BEFORE it was mounted still exist on the root filesystem, hidden by the mount."),
           (25, "`umount /backup` fails with `target is busy` while backup-sync has a file open there: stop the service first (`systemctl stop backup-sync`), then umount."),
           (40, "With the volume unmounted, `ls -lh /backup` shows the stray nightly-*.tar.gz files on the root filesystem: remove only those, then `mount -a` and start backup-sync again."),
           (60, "systemctl stop backup-sync; umount /backup; rm -f /backup/nightly-2026-10-24.tar.gz /backup/nightly-2026-10-25.tar.gz; mount -a; systemctl start backup-sync; df -h / /backup")],
    solution="Stop backup-sync, umount /backup, delete the stray nightly archives that live on the root filesystem, mount -a to mount the backup volume again and start backup-sync.",
    tags=["mount", "umount", "df", "du", "disk-space", "hidden-files", "lsof"],
    learn=["Why df and du can disagree", "Files hidden under a mount point", "umount busy targets", "findmnt and fstab"],
    setup=_b6_setup,
    tasks=[Task("t1", "The root filesystem is below 80% used", _b6_t1),
           Task("t2", "The backup volume is mounted on /backup again", _b6_t2),
           Task("t3", "/backup holds the three weekly archives and no stray nightly files", _b6_t3)],
    constraint_text="The backup volume keeps its weekly archives and filesystem, and its /etc/fstab entry stays",
    constraint=_b6_constraint,
    fix=["systemctl stop backup-sync", "umount /backup", "rm -f /backup/nightly-2026-10-24.tar.gz /backup/nightly-2026-10-25.tar.gz", "mount -a", "systemctl start backup-sync"],
    partial=[["umount /backup"], ["systemctl stop backup-sync", "umount /backup"]],
    damage=[["rm -f /backup/weekly-2026-10-20.tar.gz"], ["systemctl stop backup-sync", "umount /backup", "mkfs.xfs -f /dev/sdc1", "mount -a"]],
    limits=["Mounts, umount (busy detection by open files and the current directory) and hidden files are modelled; mount namespaces, bind mounts and lazy unmount are not.",
            "Sizes are accounted per file (reported size) on the filesystem the file lives on."],
))
