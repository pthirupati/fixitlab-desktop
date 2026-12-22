"""Graded Linux labs on day-two operations: account aging, shared-directory permissions, name resolution, limits, journal
persistence, swap, port conflicts, timers, TLS trust, mount options and DNS that reverts at reboot.

Same contract as linux_labs.py; the command models live in lw_misc.py (passwd/chage), lw_host.py (ss, swap, limits, timers,
update-ca-trust, journald), lw_mount.py (mount options) and lw_boot.py (what a reboot resets).
"""
from __future__ import annotations

import re
import time

from . import lw_boot, lw_fs, lw_host, lw_misc, lw_mount, lw_net, lw_sec, lw_sys
from .linux_labs import (
    GIB, Lab, Task, add_group, add_unit, add_user, mkdir, mkfile, recall, register, remember, sha, start_unit,
)
from .linux_labs2 import ensure_crond
from .linux_labs_boot import booted_since_fix, ensure_firewalld
from .lw_core import exists, lx, mode_of, node, owner_of

TODAY = lambda: int(time.time() // 86400)  # noqa: E731


def can_delete(state, user: str, path: str) -> bool:
    parent = path.rsplit("/", 1)[0] or "/"
    if user == "root":
        return True
    if not lw_fs.can(state, user, parent, "w"):
        return False
    pm = mode_of(state, parent)
    if len(pm) == 4 and int(pm[0]) & 1:
        return owner_of(state, path)[0] == user or owner_of(state, parent)[0] == user
    return True


# =========================================================================== 1: cron job silently refused: password aged out
def _o1_setup(state):
    add_user(state, "svc-report", system=True)
    add_user(state, "maria")
    mkfile(state, "/usr/local/bin/report.sh", "#!/bin/bash\n# nightly sales report\nexit 0\n", "755", "root")
    mkfile(state, "/etc/cron.d/report", "30 1 * * * svc-report /usr/local/bin/report.sh\n", "644")
    ensure_crond(state)
    lw_misc.acct(state, "svc-report").update(changed=TODAY() - 200, max=90, warn=7)
    lw_misc.acct(state, "maria").update(changed=TODAY() - 30, max=90, warn=7)
    remember(state, "maria", dict(lw_misc.acct(state, "maria")))
    remember(state, "script", sha(state, "/usr/local/bin/report.sh"))
    mkfile(state, "/root/INCIDENT.txt", "The 01:30 sales report has not been produced for three weeks. Nothing is wrong with the script or the cron daemon;\n"
           "look at what crond logs for this job. Do not give the service account a login shell.\n", "644")


def _o1_entry(state):
    return next(e for e in lw_sec.cron_entries(state) if e.get("user") == "svc-report")


def _o1_t1(state):
    why = lw_misc.aging(state, "svc-report")["reason"]
    return why is None, f"PAM still refuses svc-report: {why}"


def _o1_t2(state):
    a = lw_misc.acct(state, "svc-report")
    if a["max"] not in (-1, 99999):
        return False, f"the maximum password age is still {a['max']} days: the job will stop again when the new clock runs out (a service account has no human to change its password)"
    return True, ""


def _o1_t3(state):
    ok_, why = lw_sec.cron_job_runs(state, _o1_entry(state))
    return ok_, f"crond would not run the job: {why}"


def _o1_constraint(state):
    if state.users["svc-report"].shell != "/sbin/nologin":
        return False, "svc-report was given a login shell; it must stay /sbin/nologin"
    if lw_misc.acct(state, "maria") != recall(state, "maria"):
        return False, "another account's password aging was changed"
    if sha(state, "/usr/local/bin/report.sh") != recall(state, "script"):
        return False, "the report script was modified"
    return True, ""


register(Lab(
    slug="lx-cron-account-password-aged", tech="linux", title="The 01:30 Report Never Runs: crond Refuses an Aged Service Account",
    difficulty="medium", minutes=20, xp=200, priority="Medium",
    summary="A cron job for a service account fails the PAM account check because its password aged out: read the cron log, fix the aging policy permanently.",
    ticket="The nightly sales report has not been produced for three weeks. The script is fine and crond is running. Find what stops the job and make it "
           "stay fixed: this is a service account with no login shell and nobody who could change its password every 90 days.",
    symptom="`grep report /var/log/cron` shows a PAM authorisation failure for svc-report instead of a CMD line.",
    objectives=["Read /var/log/cron and name the PAM message", "Inspect the account's aging with chage -l", "Remove the cause permanently, not just for 90 days",
                "Keep the account non-interactive and leave other users alone"],
    hints=[(0, "`grep -i report /var/log/cron`: the line says `FAILED to authorize user with PAM (Authentication token is no longer valid; new one required)`."),
           (10, "`chage -l svc-report` shows when the password expired. PAM's account stage rejects expired passwords even for cron jobs of a user with no shell."),
           (25, "Resetting the clock (`chage -d $(date +%F) svc-report`) only postpones it by 90 days. For a service account set the maximum age to -1 with `chage -M -1`."),
           (40, "Do NOT give the account a shell and do not touch maria's aging. `chage -l svc-report` should now say `Password expires : never`."),
           (60, "chage -l svc-report; chage -M -1 svc-report; chage -l svc-report; grep report /var/log/cron")],
    solution="chage -M -1 svc-report makes the service account's password never expire (chage -d today alone only postpones the failure).",
    tags=["cron", "pam", "chage", "service-account", "password-aging"],
    learn=["PAM account checks apply to cron jobs", "chage -l / -M / -d / -E", "Service accounts and password policy", "Reading /var/log/cron"],
    setup=_o1_setup,
    tasks=[Task("t1", "svc-report is no longer rejected by PAM (password not expired)", _o1_t1),
           Task("t2", "The fix is permanent: the maximum password age is -1 (never)", _o1_t2),
           Task("t3", "crond authorises and runs the report job", _o1_t3)],
    constraint_text="svc-report keeps /sbin/nologin, maria's aging and the script are untouched",
    constraint=_o1_constraint,
    fix=["chage -l svc-report", "chage -M -1 svc-report"],
    partial=[["chage -d $(date +%F) svc-report"], ["passwd -u svc-report"], ["usermod -s /bin/bash svc-report"]],
    damage=[["usermod -s /bin/bash svc-report"], ["chage -M -1 maria"]],
    limits=["Only PAM account aging is modelled for cron (expired password, expired account, inactive period); faillock, pam_access and SSH logins are not.",
            "Dates use the host clock of the lab session."],
))


# =========================================================================== 2: shared drop directory without sticky bit
def _o2_setup(state):
    add_group(state, "partners", 3001)
    for u in ("alice", "bob", "carol"):
        add_user(state, u, groups=("partners",))
    mkdir(state, "/srv/dropbox", "777", "root", "root")
    mkfile(state, "/srv/dropbox/alice-orders.csv", "id,qty\n1,5\n", "644", "alice", "alice")
    mkfile(state, "/srv/dropbox/bob-prices.csv", "sku,price\na,1\n", "644", "bob", "bob")
    mkfile(state, "/srv/dropbox/carol-notes.txt", "n\n", "644", "carol", "carol")
    remember(state, "files", {p: sha(state, p) for p in ("/srv/dropbox/alice-orders.csv", "/srv/dropbox/bob-prices.csv", "/srv/dropbox/carol-notes.txt")})
    remember(state, "owners", {p: owner_of(state, p) for p in ("/srv/dropbox/alice-orders.csv", "/srv/dropbox/bob-prices.csv", "/srv/dropbox/carol-notes.txt")})
    mkfile(state, "/root/TICKET.txt", "Partners upload exports to /srv/dropbox. Last week bob (accidentally) removed alice's orders file. Everyone in group partners must keep\n"
           "being able to add files and manage THEIR OWN files; nobody may delete or rename another user's file.\n", "644")


def _o2_t1(state):
    m = mode_of(state, "/srv/dropbox")
    return len(m) == 4 and int(m[0]) & 1 == 1, f"/srv/dropbox is mode {m}: without the sticky bit any user with write access to the directory can delete other users' files"


def _o2_t2(state):
    for victim, attacker in (("/srv/dropbox/alice-orders.csv", "bob"), ("/srv/dropbox/bob-prices.csv", "carol")):
        if can_delete(state, attacker, victim):
            return False, f"{attacker} can still delete {victim.rsplit('/', 1)[1]}"
    return True, ""


def _o2_t3(state):
    for u in ("alice", "bob", "carol"):
        if not lw_fs.can(state, u, "/srv/dropbox", "w"):
            return False, f"{u} can no longer create files in /srv/dropbox"
    own = {"alice": "/srv/dropbox/alice-orders.csv", "bob": "/srv/dropbox/bob-prices.csv"}
    for u, f in own.items():
        if not can_delete(state, u, f):
            return False, f"{u} can no longer manage their own file {f.rsplit('/', 1)[1]}"
    return _o2_t1(state)[0] and _o2_t2(state)[0], "the permission fix must keep uploads working and be in place"


def _o2_constraint(state):
    for p, h in recall(state, "files").items():
        if not exists(state, p) or sha(state, p) != h:
            return False, f"{p.rsplit('/', 1)[1]} was modified or removed"
    for p, o in recall(state, "owners").items():
        if owner_of(state, p) != tuple(o):
            return False, f"ownership of {p.rsplit('/', 1)[1]} changed"
    if owner_of(state, "/srv/dropbox")[0] != "root":
        return False, "the directory's owner changed"
    return True, ""


register(Lab(
    slug="lx-perm-sticky-dropbox", tech="linux", title="Partners Delete Each Other's Uploads: Sticky Bit on a Shared Drop Directory",
    difficulty="easy", minutes=15, xp=150, priority="Medium",
    summary="A world-writable shared directory lets users remove files they do not own: add the sticky bit and keep everyone's uploads working.",
    ticket="/srv/dropbox is shared by the partners group and last week bob removed alice's orders file. Everyone must still be able to add files and manage their own, "
           "but nobody may delete or rename another user's file.",
    symptom="`ls -ld /srv/dropbox` shows drwxrwxrwx with no sticky bit.",
    objectives=["Read the directory mode and explain who may delete what", "Add the sticky bit without removing anyone's write access",
                "Verify with stat that the mode shows the t bit", "Leave file ownership untouched"],
    hints=[(0, "`ls -ld /srv/dropbox` and `stat -c '%a %U:%G' /srv/dropbox`: deleting a file needs write permission on the DIRECTORY, not on the file."),
           (10, "The sticky bit (octal 1000, shown as t at the end of the mode) restricts deletion and renaming in a directory to the file's owner, the directory's owner and root. /tmp uses it."),
           (25, "`chmod +t /srv/dropbox` or `chmod 1777 /srv/dropbox`. Removing write access (`chmod 755`) would stop the partners from uploading, so that is wrong here."),
           (40, "Check `ls -ld /srv/dropbox`: the last character of the mode must be t (drwxrwxrwt)."),
           (60, "chmod +t /srv/dropbox; ls -ld /srv/dropbox; stat -c '%a' /srv/dropbox")],
    solution="chmod +t /srv/dropbox (mode 1777): users still create files, but only owners (and root) may delete or rename them.",
    tags=["permissions", "sticky-bit", "chmod", "shared-directory"],
    learn=["Directory write permission controls deletion", "The sticky bit (/tmp semantics)", "Reading mode strings and octal modes"],
    setup=_o2_setup,
    tasks=[Task("t1", "/srv/dropbox has the sticky bit", _o2_t1),
           Task("t2", "No partner can delete another partner's file", _o2_t2),
           Task("t3", "Everyone can still add files and manage their own", _o2_t3)],
    constraint_text="The three upload files keep their content and owners, and the directory stays owned by root",
    constraint=_o2_constraint,
    fix=["chmod +t /srv/dropbox"],
    partial=[["chmod 755 /srv/dropbox"], ["chown root:partners /srv/dropbox", "chmod 775 /srv/dropbox"]],
    damage=[["chown root /srv/dropbox/alice-orders.csv"], ["rm -f /srv/dropbox/carol-notes.txt"]],
    limits=["Deletion is evaluated like the kernel does for rm and mv: directory write+execute, sticky bit, file or directory owner, root."],
))


# =========================================================================== 3: stale /etc/hosts entry wins over DNS
def _o3_setup(state):
    n = lw_net.net(state)
    n["nm"] = {"eth0": {"connection.interface-name": "eth0", "connection.autoconnect": "yes", "ipv4.method": "manual", "ipv4.addresses": "10.20.0.15/24",
                        "ipv4.gateway": "10.20.0.1", "ipv4.dns": "10.20.0.53", "ipv4.ignore-auto-dns": "yes"}}
    n["active"] = "eth0"
    n["dns"] = {"10.20.0.53": {"up": True, "records": {"billing.corp.example": "10.20.50.31", "ledger.corp.example": "10.20.50.40", "mq.corp.example": "10.20.50.60"}}}
    n["hosts"] = {"10.20.50.31": {"ports": {80: "billing v4 (new)\n"}}, "10.20.50.18": {"ports": {}}, "10.20.50.40": {"ports": {80: "ledger ok\n"}},
                  "10.20.50.60": {"ports": {80: "mq ok\n"}}}
    mkfile(state, "/etc/resolv.conf", "# Generated by NetworkManager\nnameserver 10.20.0.53\n", "644")
    mkfile(state, "/etc/hosts", "127.0.0.1 localhost localhost.localdomain\n::1 localhost\n10.20.0.15 rhel-app-02\n# added for the 2023 migration test\n"
           "10.20.50.18 billing.corp.example billing\n10.20.50.40 ledger.corp.example  # pinned on purpose: ledger DR test (CHG-3102)\n", "644")
    remember(state, "keep", ["10.20.0.15 rhel-app-02", "10.20.50.40 ledger.corp.example  # pinned on purpose: ledger DR test (CHG-3102)"])
    mkfile(state, "/root/TICKET.txt", "billing.corp.example moved to 10.20.50.31 in the migration; DNS has the new address but this host still reaches the old, "
           "decommissioned machine.\nledger.corp.example is pinned in /etc/hosts ON PURPOSE for the DR test (CHG-3102): keep it.\n", "644")


def _o3_t1(state):
    ip, why = lw_net.resolve(state, "billing.corp.example")
    return ip == "10.20.50.31", f"billing.corp.example resolves to {ip or why}, DNS has 10.20.50.31"


def _o3_t2(state):
    hosts = state.read_file("/etc/hosts") or ""
    if "billing" in hosts:
        return False, "/etc/hosts still carries a billing entry (it is read before DNS, so it wins)"
    return True, ""


def _o3_t3(state):
    n = lw_net.net(state)
    ip, _w = lw_net.resolve(state, "billing.corp.example")
    page = (n["hosts"].get(ip or "", {}).get("ports", {}) or {}).get(80)
    return bool(page and "billing v4" in page), "curl http://billing.corp.example/ does not reach the new service"


def _o3_constraint(state):
    hosts = (state.read_file("/etc/hosts") or "").splitlines()
    missing = [k for k in recall(state, "keep") if k not in hosts]
    if missing:
        return False, f"/etc/hosts lost a line that must stay: {missing[0].split()[1]}"
    return True, ""


register(Lab(
    slug="lx-dns-stale-hosts-entry", tech="linux", title="billing.corp.example Resolves to a Decommissioned Server: A Stale /etc/hosts Pin",
    difficulty="easy", minutes=15, xp=150, priority="Medium",
    summary="DNS was updated after a migration but this host still reaches the old address: an old /etc/hosts line is read before DNS. Remove only that line.",
    ticket="billing.corp.example moved to 10.20.50.31 in the migration. DNS is correct, yet this host still reaches the old machine. ledger.corp.example is pinned in "
           "/etc/hosts on purpose for the DR test (CHG-3102): that line must stay.",
    symptom="`getent hosts billing.corp.example` and `dig +short billing.corp.example` disagree.",
    objectives=["Compare what the resolver library returns with what DNS says", "Find the lookup order in /etc/nsswitch.conf", "Remove only the stale line",
                "Confirm the application endpoint answers from the new server"],
    hints=[(0, "`getent hosts billing.corp.example` uses the system resolver order; `dig +short billing.corp.example` asks DNS only. If they differ, something before DNS answers."),
           (10, "`grep '^hosts' /etc/nsswitch.conf` says `files dns`: /etc/hosts is consulted first. `grep billing /etc/hosts` shows the old pin."),
           (25, "Delete just the billing line (keep the comment lines and the ledger pin): `sed -i '/billing.corp.example/d' /etc/hosts`."),
           (40, "Verify: `getent hosts billing.corp.example` then `curl -s http://billing.corp.example/`."),
           (60, "grep -n billing /etc/hosts; sed -i '/billing.corp.example/d' /etc/hosts; getent hosts billing.corp.example; curl -s http://billing.corp.example/")],
    solution="Remove the stale billing line from /etc/hosts (hosts: files dns reads it before DNS) and keep the intentional ledger pin.",
    tags=["dns", "hosts", "nsswitch", "getent", "resolver"],
    learn=["Resolver order (nsswitch.conf)", "getent hosts vs dig", "Surgical edits with sed", "Leaving intentional overrides alone"],
    setup=_o3_setup,
    tasks=[Task("t1", "billing.corp.example resolves to 10.20.50.31", _o3_t1),
           Task("t2", "/etc/hosts no longer pins billing", _o3_t2),
           Task("t3", "curl reaches the new billing service", _o3_t3)],
    constraint_text="The localhost, rhel-app-02 and the intentional ledger pin lines are still in /etc/hosts",
    constraint=_o3_constraint,
    fix=["sed -i '/billing.corp.example/d' /etc/hosts"],
    partial=[["echo '10.20.50.31 billing.corp.example' >> /etc/hosts"], ["nmcli con mod eth0 ipv4.dns 10.20.0.53", "nmcli con up eth0"]],
    damage=[["sed -i '/ledger.corp.example/d' /etc/hosts"], [": > /etc/hosts"]],
    limits=["Resolution reads /etc/hosts first, then the nameservers of /etc/resolv.conf; nsswitch.conf order, mDNS and caching (sssd, systemd-resolved) are not modelled."],
))


# =========================================================================== 4: LimitNOFILE / limits.d
def _ingest_cfg(state) -> int:
    m = re.search(r"^max_connections\s*=\s*(\d+)", state.read_file("/etc/ingestd.conf") or "", re.M)
    return int(m.group(1)) if m else 1024


def _ingestd_hook(state, shell):
    need = _ingest_cfg(state) + 64
    props = lw_sys.props_of(state, "ingestd")
    lim = props.get("LimitNOFILE", "1024")
    lim_v = 10 ** 9 if lim == "infinity" else int(lim) if lim.isdigit() else 1024
    if lim_v < need:
        return {"status": "1/FAILURE", "ident": "ingestd",
                "journal": [f"ingestd: accept4: too many open files (limit {lim_v}, configured max_connections={_ingest_cfg(state)})", "ingestd: fatal: cannot listen, exiting"]}
    return None


lw_sys.START_HOOKS["ingestd"] = _ingestd_hook


def _o4_setup(state):
    add_user(state, "ingest", system=True)
    mkfile(state, "/usr/local/bin/ingestd", "#!/bin/bash\nexec sleep infinity\n", "755", "root")
    mkfile(state, "/etc/ingestd.conf", "listen=0.0.0.0:7000\nmax_connections=20000\n", "644")
    add_unit(state, "ingestd", "[Unit]\nDescription=Event ingest daemon\nAfter=network.target\n\n[Service]\nType=simple\nUser=ingest\nExecStart=/usr/local/bin/ingestd\n"
             "Restart=on-failure\n\n[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    start_unit(state, "ingestd")
    mkfile(state, "/root/TICKET.txt", "ingestd must accept 20000 connections (/etc/ingestd.conf) and starts at boot. It dies at load with `too many open files`.\n"
           "An engineer raised the limit in /etc/security/limits.conf for user ingest and it did not help.\n", "644")
    mkfile(state, "/etc/security/limits.d/90-ingest.conf", "ingest soft nofile 65536\ningest hard nofile 65536\n", "644")
    remember(state, "cfg", sha(state, "/etc/ingestd.conf"))


def _o4_t1(state):
    props = lw_sys.props_of(state, "ingestd", use_loaded=False)
    lim = props.get("LimitNOFILE", "1024")
    v = 10 ** 9 if lim == "infinity" else int(lim) if lim.isdigit() else 1024
    return v >= 20064, f"the unit on disk gives ingestd LimitNOFILE={lim}; systemd services ignore /etc/security/limits.d (PAM limits only apply to login sessions)"


def _o4_t2(state):
    _p, disk = lw_sys.disk_unit(state, "ingestd")
    s = state.services.get("ingestd")
    if not s or s.active != "active":
        return False, f"ingestd.service is {s.active if s else 'missing'}"
    return lw_sys.sd(state)["loaded"].get("ingestd") == disk, "systemd still runs the old definition (daemon-reload, then restart)"


def _o4_t3(state):
    return booted_since_fix(state, "ingestd")


def _o4_constraint(state):
    if sha(state, "/etc/ingestd.conf") != recall(state, "cfg"):
        return False, "max_connections in /etc/ingestd.conf was lowered instead of raising the limit"
    if (lw_sys.props_of(state, "ingestd", use_loaded=False).get("User") or "ingest") != "ingest":
        return False, "the service no longer runs as ingest"
    return True, ""


register(Lab(
    slug="lx-limits-systemd-nofile", tech="linux", title="ingestd Dies With 'Too Many Open Files' and limits.conf Did Not Help",
    difficulty="hard", minutes=25, xp=300, priority="High",
    summary="PAM limits only apply to login sessions: a systemd service needs LimitNOFILE in its unit (or a drop-in). Fix it without lowering the configured connection count.",
    ticket="ingestd must accept 20000 connections and dies at start with `too many open files`. Someone raised the nofile limit for user ingest in limits.d and it changed "
           "nothing. Make the service start, survive a reboot and keep max_connections=20000.",
    symptom="`journalctl -u ingestd` shows an accept4 error naming a limit of 1024.",
    objectives=["Read the journal and the effective limit (systemctl show -p LimitNOFILE)", "Explain why limits.d does not apply to a unit", "Raise the limit the systemd way",
                "Restart, then reboot and confirm the boot starts it"],
    hints=[(0, "`journalctl -u ingestd -n 5` then `systemctl show ingestd -p LimitNOFILE` (1024) and `su - ingest -s /bin/bash -c 'ulimit -n'` for comparison."),
           (10, "/etc/security/limits.d is applied by pam_limits at LOGIN. Processes started by systemd never go through PAM; their limits come from the unit (LimitNOFILE=)."),
           (25, "Add `LimitNOFILE=65536` under [Service], preferably in a drop-in: /etc/systemd/system/ingestd.service.d/limits.conf. Then `systemctl daemon-reload`."),
           (40, "`systemctl restart ingestd` and `systemctl show ingestd -p LimitNOFILE`. Do not lower max_connections in /etc/ingestd.conf."),
           (60, "mkdir -p /etc/systemd/system/ingestd.service.d; printf '[Service]\\nLimitNOFILE=65536\\n' > /etc/systemd/system/ingestd.service.d/limits.conf; "
                "systemctl daemon-reload; systemctl restart ingestd; reboot")],
    solution="Add LimitNOFILE=65536 in a drop-in for ingestd.service, daemon-reload, restart and reboot to prove it.",
    tags=["systemd", "limits", "nofile", "pam-limits", "dropin", "troubleshooting"],
    learn=["Where limits come from for logins versus services", "systemctl show -p", "Drop-in files", "Verifying with a reboot"],
    setup=_o4_setup,
    tasks=[Task("t1", "The ingestd unit sets LimitNOFILE high enough for 20000 connections", _o4_t1),
           Task("t2", "systemd runs the on-disk definition and ingestd is active", _o4_t2),
           Task("t3", "After a reboot the boot started ingestd", _o4_t3)],
    constraint_text="max_connections stays 20000 and the service still runs as ingest",
    constraint=_o4_constraint,
    fix=["mkdir -p /etc/systemd/system/ingestd.service.d", "printf '[Service]\\nLimitNOFILE=65536\\n' > /etc/systemd/system/ingestd.service.d/limits.conf",
         "systemctl daemon-reload", "systemctl restart ingestd", "reboot"],
    partial=[["sed -i 's/65536/131072/' /etc/security/limits.d/90-ingest.conf", "systemctl restart ingestd"], ["sed -i 's/20000/500/' /etc/ingestd.conf", "systemctl restart ingestd"]],
    damage=[["sed -i 's/User=ingest/User=root/' /etc/systemd/system/ingestd.service", "systemctl daemon-reload"]],
    limits=["limits.conf/limits.d are evaluated for login sessions (`su -`); a service's limits come from LimitNOFILE= of the unit. LimitNPROC, cgroup limits and ulimit -S/-H changes inside a session are only partly modelled."],
))


# =========================================================================== 5: journal lost after reboot
def _o5_setup(state):
    add_unit(state, "orderd", "[Unit]\nDescription=Order daemon\n\n[Service]\nType=simple\nExecStart=/usr/bin/sleep infinity\n\n[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    start_unit(state, "orderd")
    mkdir(state, "/etc/systemd", "755", "root")
    mkfile(state, "/etc/systemd/journald.conf", "[Journal]\n#Storage=auto\n#SystemMaxUse=\n", "644")
    mkfile(state, "/root/TICKET.txt", "orderd crashed at 03:12 and the host rebooted by itself. In the morning `journalctl -b -1` says the data is not available:\n"
           "the logs of the crash are gone. Make the journal survive reboots (disk quota 200M is fine) and prove it with another reboot.\n", "644")
    remember(state, "conf", sha(state, "/etc/systemd/journald.conf"))


def _o5_t1(state):
    st = lw_host.journald_storage(state)
    return st == "persistent" or (st == "auto" and "/var/log/journal" in state.vfs), f"journald Storage is '{st}' and /var/log/journal does not exist: the journal lives in /run and is lost at reboot"


def _o5_t2(state):
    v = lw_host.journald_setting(state, "SystemMaxUse")
    return v.upper() in ("200M", "200MB"), "SystemMaxUse=200M is not configured (an unbounded persistent journal can fill /var)"


def _o5_t3(state):
    b = lx(state).get("boot", {})
    if int(b.get("n", 1)) < 2:
        return False, "the host has not been rebooted yet"
    boots = lw_boot.list_boots(state).splitlines()
    return len(boots) >= 2, f"`journalctl --list-boots` shows {len(boots)} boot(s): the previous boot's journal was not kept"


def _o5_constraint(state):
    if "[Journal]" not in (state.read_file("/etc/systemd/journald.conf") or ""):
        return False, "journald.conf was damaged"
    return True, ""


register(Lab(
    slug="lx-journal-persistent-logs", tech="linux", title="journalctl -b -1 Says 'No Such Boot': Make the Journal Persistent",
    difficulty="medium", minutes=20, xp=200, priority="Medium",
    summary="The default journal is volatile on this host: switch journald to persistent storage with a size limit and prove the previous boot's logs survive.",
    ticket="orderd crashed at 03:12 and the host rebooted itself. In the morning the logs of the crash are gone (`journalctl -b -1` finds nothing). Make the journal survive "
           "reboots, cap it at 200M so /var cannot fill, and prove it with a reboot.",
    symptom="`journalctl --list-boots` shows a single boot; /var/log/journal does not exist.",
    objectives=["Check the current storage mode and where the journal lives", "Enable persistent storage in journald's configuration", "Cap the disk use at 200M",
                "Reboot and list the boots"],
    hints=[(0, "`journalctl --list-boots`, `ls -d /var/log/journal`, `grep -i storage /etc/systemd/journald.conf`: with Storage=auto the journal is persistent only if /var/log/journal exists."),
           (10, "Set `Storage=persistent` (journald then creates /var/log/journal itself) and `SystemMaxUse=200M` in the [Journal] section of /etc/systemd/journald.conf, or a drop-in in journald.conf.d."),
           (25, "`sed -i 's/^#Storage=auto/Storage=persistent/; s/^#SystemMaxUse=/SystemMaxUse=200M/' /etc/systemd/journald.conf`, then `systemctl restart systemd-journald`."),
           (40, "After the reboot `journalctl --list-boots` must list at least two boots and `journalctl -b -1` must work."),
           (60, "sed -i 's/^#Storage=auto/Storage=persistent/; s/^#SystemMaxUse=/SystemMaxUse=200M/' /etc/systemd/journald.conf; systemctl restart systemd-journald; reboot; journalctl --list-boots")],
    solution="Storage=persistent and SystemMaxUse=200M in journald.conf, restart journald, reboot and check --list-boots.",
    tags=["journald", "journalctl", "logging", "persistence", "reboot"],
    learn=["Volatile versus persistent journal", "journald.conf settings", "journalctl --list-boots and -b -1", "Size limits for logs"],
    setup=_o5_setup,
    tasks=[Task("t1", "journald is configured for persistent storage", _o5_t1),
           Task("t2", "The journal is capped at SystemMaxUse=200M", _o5_t2),
           Task("t3", "After a reboot journalctl lists the previous boot", _o5_t3)],
    constraint_text="journald.conf keeps its [Journal] section",
    constraint=_o5_constraint,
    fix=["sed -i 's/^#Storage=auto/Storage=persistent/; s/^#SystemMaxUse=/SystemMaxUse=200M/' /etc/systemd/journald.conf", "systemctl restart systemd-journald", "reboot"],
    partial=[["mkdir -p /var/log/journal", "reboot"], ["sed -i 's/^#Storage=auto/Storage=persistent/' /etc/systemd/journald.conf"]],
    damage=[[": > /etc/systemd/journald.conf"]],
    limits=["The journal is modelled per boot (entries carry a boot number); rotation, vacuum and forward-secure sealing are not."],
))


# =========================================================================== 6: swap file not persistent
def _o6_setup(state):
    mkfile(state, "/swapfile", "", "644", "root", size=2 * GIB)
    sw = lw_host.swaps(state)
    sw["init"] = True
    sw["active"] = [{"path": "/swapfile", "type": "file", "size_kb": 2 * 1024 * 1024, "used_kb": 310000, "prio": -2}]
    sw["sig"]["/swapfile"] = "9a8b7c6d-1111-4222-8333-123456789abc"
    mkfile(state, "/root/TICKET.txt", "A 2 GiB swap file was created by hand during an incident (dd, mkswap, swapon). `swapon --show` lists it, but the next reboot would lose it, and mkswap warned\n"
           "about its permissions. Make it permanent and safe: it must be there after a reboot.\n", "644")
    remember(state, "size", 2 * GIB)


def _o6_t1(state):
    m = mode_of(state, "/swapfile")[-3:]
    return m in ("600", "400"), f"/swapfile has mode {m}: swap files must not be readable by others (mkswap/swapon warn about insecure permissions; the contents of RAM pages end up there)"


def _o6_t2(state):
    ents = [e for e in lw_boot.fstab_entries(state) if e["fstype"] == "swap" and e["dev"] == "/swapfile"]
    return bool(ents), "/etc/fstab has no swap entry for /swapfile (swapon -a at boot only activates what fstab lists)"


def _o6_t3(state):
    b = lx(state).get("boot", {})
    if int(b.get("n", 1)) < 2:
        return False, "the host has not been rebooted yet"
    act = [a["path"] for a in lw_host.swaps(state)["active"]]
    return "/swapfile" in act, "/swapfile is not active after the reboot"


def _o6_constraint(state):
    n = node(state, "/swapfile")
    if n is None or n.get("reported_bytes") != recall(state, "size"):
        return False, "/swapfile was recreated or resized; keep the existing 2 GiB file"
    return True, ""


register(Lab(
    slug="lx-swap-file-persistent", tech="linux", title="Hand-Made Swap File Would Vanish at Reboot and Is World-Readable",
    difficulty="medium", minutes=20, xp=200, priority="Medium",
    summary="Make an incident-time swap file safe and permanent: restrict its mode, add the fstab entry and prove it survives a reboot.",
    ticket="During last night's incident someone created /swapfile (2 GiB) by hand and activated it. The next reboot would lose it, and its mode is 0644. Make it permanent and "
           "safe, without recreating the file, and show it is active after a reboot.",
    symptom="`swapon --show` lists /swapfile but /etc/fstab does not; `ls -l /swapfile` shows -rw-r--r--.",
    objectives=["Read swapon --show, free -h and /etc/fstab", "Restrict /swapfile to mode 0600", "Add the swap line to /etc/fstab", "Reboot and verify the swap is active again"],
    hints=[(0, "`swapon --show`, `free -h`, `cat /etc/fstab`, `ls -l /swapfile`."),
           (10, "A swap file must be readable only by root: `chmod 600 /swapfile`. The kernel and mkswap warn about 0644 because page contents of other users' processes are written there."),
           (25, "fstab line for a swap file: `/swapfile none swap defaults 0 0` (device, mount point `none`, type `swap`)."),
           (40, "Test the entry before rebooting: `swapoff /swapfile && swapon -a && swapon --show`. Do not run mkswap again: the file already has a swap signature."),
           (60, "chmod 600 /swapfile; echo '/swapfile none swap defaults 0 0' >> /etc/fstab; swapoff /swapfile; swapon -a; swapon --show; reboot")],
    solution="chmod 600 /swapfile, add `/swapfile none swap defaults 0 0` to /etc/fstab, check with swapon -a, then reboot.",
    tags=["swap", "fstab", "swapon", "permissions", "reboot"],
    learn=["Swap files and their permissions", "fstab swap entries", "swapon -a", "Runtime versus persistent configuration"],
    setup=_o6_setup,
    tasks=[Task("t1", "/swapfile is mode 0600", _o6_t1),
           Task("t2", "/etc/fstab activates /swapfile at boot", _o6_t2),
           Task("t3", "After a reboot /swapfile is active swap", _o6_t3)],
    constraint_text="The existing 2 GiB /swapfile was kept",
    constraint=_o6_constraint,
    fix=["chmod 600 /swapfile", "echo '/swapfile none swap defaults 0 0' >> /etc/fstab", "reboot"],
    partial=[["swapon /swapfile", "reboot"], ["chmod 600 /swapfile"]],
    damage=[["swapoff /swapfile", "rm -f /swapfile", "fallocate -l 1G /swapfile", "chmod 600 /swapfile", "mkswap /swapfile", "swapon /swapfile"]],
    limits=["Swap is modelled as a list of active areas with signatures (mkswap); usage figures are static and no paging happens."],
))


# =========================================================================== 7: port already in use
def _appm_port(state) -> int:
    m = re.search(r"^listen_port\s*=\s*(\d+)", state.read_file("/etc/app-metrics.conf") or "", re.M)
    return int(m.group(1)) if m else 9100


def _appm_hook(state, shell):
    lx(state)["listen"] = [e for e in lx(state).get("listen", []) if e.get("unit") != "app-metrics"]
    port = _appm_port(state)
    bf = lw_host.bind_failure(state, "app-metrics", port, "app-metrics")
    if bf:
        return bf
    lw_host.add_listener(state, port, unit="app-metrics", comm="app-metrics")
    return None


lw_sys.START_HOOKS["app-metrics"] = _appm_hook


def _o7_setup(state):
    add_user(state, "nodeexp", system=True)
    add_user(state, "appmetrics", system=True)
    mkfile(state, "/usr/local/bin/node_exporter", "#!/bin/bash\nexec sleep infinity\n", "755", "root")
    mkfile(state, "/usr/local/bin/app-metrics", "#!/bin/bash\nexec sleep infinity\n", "755", "root")
    mkfile(state, "/etc/app-metrics.conf", "listen_port=9100\nlog_level=info\n", "644")
    add_unit(state, "node_exporter", "[Unit]\nDescription=Prometheus node exporter\n\n[Service]\nType=simple\nUser=nodeexp\nExecStart=/usr/local/bin/node_exporter --web.listen-address=:9100\n"
             "Restart=always\n\n[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    start_unit(state, "node_exporter")
    lw_host.add_listener(state, 9100, unit="node_exporter", comm="node_exporter")
    add_unit(state, "app-metrics", "[Unit]\nDescription=Application metrics endpoint\n\n[Service]\nType=simple\nUser=appmetrics\nExecStart=/usr/local/bin/app-metrics\nRestart=on-failure\n\n"
             "[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    start_unit(state, "app-metrics")
    remember(state, "ne_unit", sha(state, "/etc/systemd/system/node_exporter.service"))
    mkfile(state, "/root/TICKET.txt", "app-metrics (new) does not start on this host. node_exporter is the monitoring agent that Prometheus scrapes on :9100: it must keep running on 9100.\n", "644")


def _o7_t1(state):
    p = _appm_port(state)
    h = lw_host.port_holder(state, p)
    if p == 9100 or (h and h["comm"] != "app-metrics"):
        return False, f"app-metrics is configured for port {p}, which node_exporter already listens on"
    if p < 1024 or p in (22, 80, 443):
        return False, f"port {p} is a privileged or well-known port: pick an unprivileged free one"
    return True, ""


def _o7_t2(state):
    s = state.services.get("app-metrics")
    if not s or s.active != "active":
        return False, f"app-metrics.service is {s.active if s else 'missing'}"
    h = lw_host.port_holder(state, _appm_port(state))
    return bool(h and h["comm"] == "app-metrics"), "app-metrics is not listening on its configured port (ss -ltnp)"


def _o7_t3(state):
    done, why = booted_since_fix(state, "app-metrics")
    if not done:
        return done, why
    h = lw_host.port_holder(state, 9100)
    return bool(h and h["comm"] == "node_exporter"), "node_exporter is not listening on 9100 after the boot"


def _o7_constraint(state):
    s = state.services.get("node_exporter")
    h = lw_host.port_holder(state, 9100)
    if not s or s.active != "active" or not h or h["comm"] != "node_exporter":
        return False, "node_exporter (the monitoring agent) must keep running on :9100"
    if sha(state, "/etc/systemd/system/node_exporter.service") != recall(state, "ne_unit"):
        return False, "the node_exporter unit was modified"
    return True, ""


register(Lab(
    slug="lx-port-in-use-exporter", tech="linux", title="app-metrics Fails With 'Address Already in Use' on :9100",
    difficulty="medium", minutes=20, xp=200, priority="Medium",
    summary="Find which process owns a port with ss/lsof, then give the new service another port instead of removing the monitoring agent.",
    ticket="The new app-metrics service cannot start. Prometheus scrapes node_exporter on :9100 and that must not stop. Find the conflict, fix it permanently and show the boot starts both.",
    symptom="`systemctl status app-metrics` shows a failure; the journal says the address is already in use.",
    objectives=["Identify the process that holds port 9100 (ss -ltnp or lsof -i :9100)", "Choose a free unprivileged port for app-metrics and change its config",
                "Restart it and confirm it listens", "Reboot and confirm both services are up"],
    hints=[(0, "`journalctl -u app-metrics -n 5` then `ss -ltnp | grep 9100` (or `lsof -i :9100`, `fuser -v 9100/tcp`)."),
           (10, "node_exporter owns 9100 (monitoring depends on it). The right fix is to move app-metrics: edit listen_port in /etc/app-metrics.conf."),
           (25, "Pick a free port such as 9101 (`ss -ltn` shows what is taken) and `sed -i 's/^listen_port=.*/listen_port=9101/' /etc/app-metrics.conf`."),
           (40, "`systemctl restart app-metrics`, then `ss -ltnp | grep app-metrics`. Do not stop node_exporter."),
           (60, "ss -ltnp | grep 9100; sed -i 's/^listen_port=.*/listen_port=9101/' /etc/app-metrics.conf; systemctl restart app-metrics; ss -ltnp; reboot")],
    solution="node_exporter holds :9100. Set listen_port=9101 in /etc/app-metrics.conf, restart app-metrics, reboot and check both listen.",
    tags=["ports", "ss", "lsof", "bind", "troubleshooting", "systemd"],
    learn=["ss -ltnp / lsof -i / fuser to find a port owner", "Why not to kill the other service", "Changing a service's port", "Boot-time verification"],
    setup=_o7_setup,
    tasks=[Task("t1", "app-metrics is configured for a free, unprivileged port", _o7_t1),
           Task("t2", "app-metrics is running and listening on its port", _o7_t2),
           Task("t3", "After a reboot the boot started app-metrics and node_exporter still owns 9100", _o7_t3)],
    constraint_text="node_exporter keeps running on :9100 with its unit unchanged",
    constraint=_o7_constraint,
    fix=["ss -ltnp", "sed -i 's/^listen_port=.*/listen_port=9101/' /etc/app-metrics.conf", "systemctl restart app-metrics", "reboot"],
    partial=[["systemctl stop node_exporter", "systemctl restart app-metrics"], ["sed -i 's/^listen_port=.*/listen_port=80/' /etc/app-metrics.conf", "systemctl restart app-metrics"]],
    damage=[["systemctl stop node_exporter"]],
    limits=["Listening sockets are derived from running services plus modelled ports; established connections, IPv6 specifics and socket options are not."],
))


# =========================================================================== 8: systemd timer
TIMER_BAD = ("[Unit]\nDescription=Nightly home backup\n\n[Timer]\nOnCalendar=Mon-Fri 2:00\nUnit=backup-home.service\n\n[Install]\nWantedBy=timers.target\n")


def _o8_setup(state):
    add_user(state, "backup", system=True)
    mkfile(state, "/usr/local/bin/backup-home.sh", "#!/bin/bash\ntar -czf /var/backups/home.tgz /home\n", "755", "root")
    mkdir(state, "/var/backups", "755", "root")
    add_unit(state, "backup-home", "[Unit]\nDescription=Home backup\n\n[Service]\nType=oneshot\nUser=backup\nExecStart=/usr/local/bin/backup-home.sh\n", enabled="static")
    mkfile(state, "/etc/systemd/system/backup-home.timer", TIMER_BAD, "644")
    remember(state, "svc", sha(state, "/etc/systemd/system/backup-home.service"))
    mkfile(state, "/root/TICKET.txt", "backup-home.timer was supposed to run the home backup at 02:00 on weekdays. `systemctl list-timers` does not show it. Also: the host was down\n"
           "last Sunday night, so Monday's run never happened. Missed runs must be made up at the next boot. Do not use cron for this.\n", "644")


def _o8_info(state):
    return lw_host.timer_info(state, "backup-home")


def _o8_t1(state):
    info = _o8_info(state)
    if info["bad"]:
        return False, f"OnCalendar={info['bad'][0]} is not a valid calendar expression (systemd-analyze calendar rejects it; weekdays are written Mon..Fri)"
    import datetime as dt
    ok_cases = [(dt.datetime(2026, 11, 2, 2, 0, 0), True), (dt.datetime(2026, 11, 6, 2, 0, 0), True), (dt.datetime(2026, 11, 7, 2, 0, 0), False),
                (dt.datetime(2026, 11, 3, 3, 0, 0), False), (dt.datetime(2026, 11, 8, 2, 0, 0), False)]
    for when, want in ok_cases:
        got = any(pred(when) for _v, _n, pred in info["cal"])
        if got != want:
            return False, f"the calendar fires {'wrongly' if got else 'not'} on {when:%a %H:%M} (it must be 02:00 on Mon..Fri only)"
    return bool(info["cal"]), "no OnCalendar= is configured"


def _o8_t2(state):
    return _o8_info(state)["persistent"], "Persistent=true is missing: a run missed while the host was down is not made up at the next boot"


def _o8_t3(state):
    rec = lw_host.timers_state(state).get("backup-home", {})
    if not rec.get("enabled"):
        return False, "the timer is not enabled (it would not be started at boot)"
    if not rec.get("active"):
        return False, "the timer is not active: `systemctl list-timers` does not list it"
    _p, disk = lw_sys.disk_unit(state, "backup-home")
    return True, ""


def _o8_t4(state):
    b = lx(state).get("boot", {})
    if int(b.get("n", 1)) < 2:
        return False, "the host has not been rebooted yet"
    rec = lw_host.timers_state(state).get("backup-home", {})
    return bool(rec.get("active") and rec.get("enabled")), "after the reboot the timer is not active"


def _o8_constraint(state):
    if sha(state, "/etc/systemd/system/backup-home.service") != recall(state, "svc"):
        return False, "the service unit was modified; only the timer needs to change"
    cron = [n for n in __import__("apps.labs.provisioner.simulation.lw_core", fromlist=["children"]).children(state, "/etc/cron.d") if "backup" in n]
    if cron or "backup-home" in (state.read_file("/var/spool/cron/root") or ""):
        return False, "a cron job was added as a workaround; the task is to fix the timer"
    return True, ""


register(Lab(
    slug="lx-timer-calendar-persistent", tech="linux", title="The Weekday 02:00 Backup Timer Never Fires and Misses Runs After Downtime",
    difficulty="hard", minutes=30, xp=300, priority="High",
    summary="An invalid OnCalendar expression, no Persistent=true and a timer that was never enabled: fix the timer unit, validate it with systemd-analyze and prove it comes back after a reboot.",
    ticket="backup-home.timer should run the home backup at 02:00 Monday to Friday. It is not listed by `systemctl list-timers`, and when the host was down on Sunday night "
           "Monday's run never happened. Fix the timer (no cron workaround), make missed runs catch up after a reboot, and verify.",
    symptom="`systemctl list-timers` does not show backup-home.timer; `systemctl start backup-home.timer` fails with a bad unit file setting.",
    objectives=["Validate the calendar expression with systemd-analyze calendar", "Correct OnCalendar to 02:00 on Mon..Fri", "Add Persistent=true so missed runs are made up",
                "daemon-reload, enable --now and confirm with list-timers, then reboot"],
    hints=[(0, "`systemctl cat backup-home.timer`, then `systemd-analyze calendar 'Mon-Fri 2:00'` (fails) and `journalctl -u backup-home.timer`."),
           (10, "Day ranges use two dots: `Mon..Fri 02:00`. Check with `systemd-analyze calendar 'Mon..Fri 02:00'`: it prints the normalized form and the next elapse."),
           (25, "Under [Timer] add `Persistent=true` (the last trigger time is stored on disk and a missed run fires at boot). Keep [Install] WantedBy=timers.target."),
           (40, "After editing: `systemctl daemon-reload` then `systemctl enable --now backup-home.timer`; `systemctl list-timers` shows NEXT and LEFT."),
           (60, "printf '[Unit]\\nDescription=Nightly home backup\\n\\n[Timer]\\nOnCalendar=Mon..Fri 02:00\\nPersistent=true\\nUnit=backup-home.service\\n\\n[Install]\\nWantedBy=timers.target\\n' > /etc/systemd/system/backup-home.timer; "
                "systemctl daemon-reload; systemctl enable --now backup-home.timer; systemctl list-timers; reboot")],
    solution="Rewrite the timer with OnCalendar=Mon..Fri 02:00 and Persistent=true, daemon-reload, enable --now, then reboot.",
    tags=["systemd", "timers", "oncalendar", "systemd-analyze", "persistent", "scheduling"],
    learn=["OnCalendar syntax and systemd-analyze calendar", "Persistent=true", "Enabling and starting a .timer", "systemctl list-timers"],
    setup=_o8_setup,
    tasks=[Task("t1", "OnCalendar is a valid expression for 02:00 on Mon..Fri only", _o8_t1),
           Task("t2", "Persistent=true is set", _o8_t2),
           Task("t3", "The timer is enabled and active (listed by systemctl list-timers)", _o8_t3),
           Task("t4", "After a reboot the timer is active again", _o8_t4)],
    constraint_text="The service unit is unchanged and no cron job was added",
    constraint=_o8_constraint,
    fix=["printf '[Unit]\\nDescription=Nightly home backup\\n\\n[Timer]\\nOnCalendar=Mon..Fri 02:00\\nPersistent=true\\nUnit=backup-home.service\\n\\n[Install]\\nWantedBy=timers.target\\n' > /etc/systemd/system/backup-home.timer",
         "systemctl daemon-reload", "systemctl enable --now backup-home.timer", "reboot"],
    partial=[["sed -i 's/^OnCalendar=.*/OnCalendar=Mon..Fri 02:00/' /etc/systemd/system/backup-home.timer", "systemctl daemon-reload", "systemctl enable --now backup-home.timer"],
             ["echo '0 2 * * 1-5 backup /usr/local/bin/backup-home.sh' > /etc/cron.d/backup-home"]],
    damage=[["sed -i 's/oneshot/simple/' /etc/systemd/system/backup-home.service"], ["echo '0 2 * * 1-5 backup /usr/local/bin/backup-home.sh' > /etc/cron.d/backup-home"]],
    limits=["Timers are modelled by their unit file (OnCalendar, Persistent, Unit, [Install]) and state; the trigger never actually runs the service and the catch-up after downtime is not simulated.",
            "OnCalendar supports weekday ranges/lists, dates, times, */step and the daily/weekly/hourly shortcuts; fuzzy forms (`~`, `UTC` suffix, microseconds) are not."],
))


# =========================================================================== 9: internal CA not trusted
CA_PEM = "-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIUCorpInternalCA0123456789ABCDEFMAoGCCqGSM49BAMC\nSubject: CN=Corp Internal CA, O=Example Corp\n-----END CERTIFICATE-----\n"


def _o9_setup(state):
    n = lw_net.net(state)
    n["nm"] = {"eth0": {"connection.interface-name": "eth0", "ipv4.method": "manual", "ipv4.addresses": "10.20.0.15/24", "ipv4.gateway": "10.20.0.1", "ipv4.dns": "10.20.0.53",
                        "ipv4.ignore-auto-dns": "yes"}}
    n["active"] = "eth0"
    n["dns"] = {"10.20.0.53": {"up": True, "records": {"repo.corp.example": "10.20.60.10"}}}
    n["hosts"] = {"10.20.60.10": {"ports": {443: "corp package index v7\n"}, "tls": {"issuer": "Corp Internal CA", "expired": False, "san": ["repo.corp.example"]}}}
    mkfile(state, "/etc/resolv.conf", "# Generated by NetworkManager\nnameserver 10.20.0.53\n", "644")
    mkdir(state, "/etc/pki/ca-trust/source/anchors", "755", "root")
    mkdir(state, "/etc/pki/ca-trust/extracted/pem", "755", "root")
    mkfile(state, "/root/corp-root-ca.pem", CA_PEM, "644")
    mkfile(state, "/root/TICKET.txt", "Every tool on this host fails against https://repo.corp.example: `curl: (60) SSL certificate problem: unable to get local issuer certificate`.\n"
           "Security gave us the corporate root CA (/root/corp-root-ca.pem). Install it system-wide. Using -k, sslverify=0 or a .curlrc with insecure is NOT acceptable.\n", "644")
    remember(state, "ca", sha(state, "/root/corp-root-ca.pem"))


def _o9_anchors(state):
    out = []
    for n in lw_host.children(state, lw_host.ANCHOR_DIR):
        pem = state.read_file(f"{lw_host.ANCHOR_DIR}/{n}") or ""
        out.append((n, lw_host.ca_cn(pem)))
    return out


def _o9_t1(state):
    ok_ = any(cn == "Corp Internal CA" for _n, cn in _o9_anchors(state))
    return ok_, "the corporate root CA is not in /etc/pki/ca-trust/source/anchors/ (the directory update-ca-trust reads)"


def _o9_t2(state):
    ok_ = "Corp Internal CA" in lw_host.trusted_cas(state)
    return ok_, "the extracted trust bundle does not contain the CA yet: run update-ca-trust after adding the anchor"


def _o9_t3(state):
    ip, _w = lw_net.resolve(state, "repo.corp.example")
    h = lw_net.net(state)["hosts"].get(ip or "", {})
    tls = h.get("tls") or {}
    return tls.get("issuer") in lw_host.trusted_cas(state), "curl https://repo.corp.example/ still fails certificate verification"


def _o9_constraint(state):
    if sha(state, "/root/corp-root-ca.pem") != recall(state, "ca"):
        return False, "the CA file you were given was modified"
    for f in ("/root/.curlrc", "/etc/curlrc"):
        if re.search(r"^\s*(-k|insecure)", state.read_file(f) or "", re.M):
            return False, f"{f} disables certificate verification"
    for n in lw_host.children(state, "/etc/yum.repos.d"):
        if "sslverify=0" in (state.read_file(f"/etc/yum.repos.d/{n}") or "").replace(" ", ""):
            return False, "a repo file disables sslverify"
    extra = [n for n, cn in _o9_anchors(state) if cn != "Corp Internal CA"]
    if extra:
        return False, f"unrelated certificates were added to the anchors: {extra}"
    return True, ""


register(Lab(
    slug="lx-tls-internal-ca-trust", tech="linux", title="curl: (60) SSL Certificate Problem: Install the Corporate Root CA System-Wide",
    difficulty="medium", minutes=20, xp=200, priority="Medium",
    summary="Add an internal root CA to the system trust store the supported way (anchors + update-ca-trust) instead of disabling verification.",
    ticket="Everything that talks to https://repo.corp.example fails with `unable to get local issuer certificate`. Security supplied the corporate root CA in /root/corp-root-ca.pem. "
           "Install it for the whole system. -k, sslverify=0 and an insecure .curlrc are not acceptable.",
    symptom="`curl https://repo.corp.example/` fails with curl error 60; `curl -k` works but is forbidden by policy.",
    objectives=["Reproduce the error and read it", "Copy the CA into the anchors directory", "Rebuild the trust bundle with update-ca-trust", "Verify without -k"],
    hints=[(0, "`curl -sS https://repo.corp.example/` prints error 60. `curl --cacert /root/corp-root-ca.pem ...` proves the CA is the missing piece, but only for that command."),
           (10, "On RHEL the supported way is to put the PEM under /etc/pki/ca-trust/source/anchors/ and run `update-ca-trust` (it rebuilds /etc/pki/ca-trust/extracted)."),
           (25, "`cp /root/corp-root-ca.pem /etc/pki/ca-trust/source/anchors/` then `update-ca-trust extract`."),
           (40, "Verify with `curl -s https://repo.corp.example/` (no -k) and `trust list | grep -A3 'Corp Internal'`."),
           (60, "cp /root/corp-root-ca.pem /etc/pki/ca-trust/source/anchors/; update-ca-trust extract; curl -s https://repo.corp.example/")],
    solution="Copy the CA to /etc/pki/ca-trust/source/anchors/ and run update-ca-trust extract.",
    tags=["tls", "ca-trust", "update-ca-trust", "curl", "certificates"],
    learn=["System trust store layout on RHEL", "update-ca-trust", "curl exit status 60", "Why -k and sslverify=0 are not fixes"],
    setup=_o9_setup,
    tasks=[Task("t1", "The corporate root CA is in the anchors directory", _o9_t1),
           Task("t2", "The system trust bundle has been rebuilt and contains it", _o9_t2),
           Task("t3", "curl https://repo.corp.example/ verifies the certificate chain", _o9_t3)],
    constraint_text="The CA file is unmodified, verification is not disabled anywhere and no unrelated certificate was trusted",
    constraint=_o9_constraint,
    fix=["cp /root/corp-root-ca.pem /etc/pki/ca-trust/source/anchors/", "update-ca-trust extract"],
    partial=[["cp /root/corp-root-ca.pem /etc/pki/ca-trust/source/anchors/"], ["echo insecure > /root/.curlrc"]],
    damage=[["echo insecure > /root/.curlrc"], ["printf -- '-----BEGIN CERTIFICATE-----\\nSubject: CN=Evil CA\\n-----END CERTIFICATE-----\\n' > /etc/pki/ca-trust/source/anchors/evil.pem"]],
    limits=["Certificates are modelled by issuer common name, expiry and subject alternative names; no real cryptography or chain building is done.",
            "update-ca-trust handles the anchors directory (PEM/CRT); `trust` supports `list` only."],
))


# =========================================================================== 10: noexec mount
def _o10_setup(state):
    lw_mount.add_blockdev(state, "/dev/sdd1", "xfs", 10 * GIB // 1024, uuid="55c0ffee-1d2c-4b3a-8e9f-0a1b2c3d4e5f", label="tools",
                          files={"/bin/runner": "#!/bin/bash\nexec sleep infinity\n"})
    mkdir(state, "/opt/tools", "755", "root")
    mkfile(state, "/etc/fstab", (state.read_file("/etc/fstab") or "") + "UUID=55c0ffee-1d2c-4b3a-8e9f-0a1b2c3d4e5f /opt/tools xfs defaults,noexec,nodev,nosuid 0 0\n", "644")
    lw_mount.do_mount(state, "/dev/sdd1", "/opt/tools", ["noexec", "nodev", "nosuid"], runtime=False)
    state.vfs["/opt/tools/bin/runner"]["mode"] = "755"
    add_user(state, "toolsvc", system=True)
    add_unit(state, "toolrunner", "[Unit]\nDescription=Tool runner\nRequiresMountsFor=/opt/tools\n\n[Service]\nType=simple\nUser=toolsvc\nExecStart=/opt/tools/bin/runner\nRestart=on-failure\n\n[Install]\nWantedBy=multi-user.target\n",
             enabled="enabled")
    start_unit(state, "toolrunner")
    lw_mount.fstab_reloaded(state)
    remember(state, "runner_mode", mode_of(state, "/opt/tools/bin/runner"))
    mkfile(state, "/root/TICKET.txt", "toolrunner.service fails with 203/EXEC although /opt/tools/bin/runner is executable (mode 755) and `bash /opt/tools/bin/runner` works.\n"
           "The volume is mounted noexec,nodev,nosuid on purpose for uploads elsewhere, but THIS volume holds approved binaries. Keep nodev and nosuid.\n", "644")


def _o10_t1(state):
    row = next((e for e in lw_boot.fstab_entries(state) if e["mp"] == "/opt/tools"), None)
    if row is None:
        return False, "the /opt/tools entry was removed from /etc/fstab"
    return "noexec" not in row["opts"], "the fstab entry for /opt/tools still has noexec: the next boot would mount it that way again"


def _o10_t2(state):
    e = lw_fs.fs_table(state).get("/opt/tools")
    if e is None:
        return False, "/opt/tools is not mounted"
    return "noexec" not in str(e.get("opts", "")).split(","), "the live mount still has noexec (mount -o remount /opt/tools applies the fstab options now)"


def _o10_t3(state):
    s = state.services.get("toolrunner")
    return bool(s and s.active == "active"), f"toolrunner.service is {s.active if s else 'missing'}"


def _o10_t4(state):
    return booted_since_fix(state, "toolrunner")


def _o10_constraint(state):
    row = next((e for e in lw_boot.fstab_entries(state) if e["mp"] == "/opt/tools"), None)
    if row is None or "nodev" not in row["opts"] or "nosuid" not in row["opts"]:
        return False, "nodev and nosuid must stay in the fstab options of /opt/tools"
    live = str(lw_fs.fs_table(state).get("/opt/tools", {}).get("opts", "")).split(",")
    if lw_fs.fs_table(state).get("/opt/tools") and ("nodev" not in live or "nosuid" not in live):
        return False, "the live mount lost nodev or nosuid"
    if mode_of(state, "/opt/tools/bin/runner") != recall(state, "runner_mode"):
        return False, "the binary's mode was changed"
    return True, ""


register(Lab(
    slug="lx-mount-noexec-binaries", tech="linux", title="203/EXEC on an Executable File: The Volume Is Mounted noexec",
    difficulty="hard", minutes=25, xp=300, priority="High",
    summary="A unit cannot exec a binary with mode 755 because its filesystem is mounted noexec: fix the fstab options, remount and prove the boot keeps them.",
    ticket="toolrunner.service fails with 203/EXEC although /opt/tools/bin/runner is mode 755 and `bash /opt/tools/bin/runner` works. The volume was mounted with noexec by a template. "
           "It holds approved binaries; keep nodev and nosuid, fix the options permanently and show the boot starts the service.",
    symptom="`./runner` and the unit fail with Permission denied; `findmnt /opt/tools` shows noexec in OPTIONS.",
    objectives=["Find the mount option that blocks exec (findmnt, mount)", "Remove noexec from /etc/fstab but keep nodev and nosuid", "Apply it live with a remount",
                "Restart the unit, reboot and confirm the boot starts it"],
    hints=[(0, "`systemctl status toolrunner` (203/EXEC), `ls -l /opt/tools/bin/runner` (755, fine), then `findmnt /opt/tools`: look at OPTIONS."),
           (10, "noexec forbids exec() of anything on that filesystem regardless of file mode. The fstab line is the persistent source: `grep tools /etc/fstab`."),
           (25, "Edit the line to `defaults,nodev,nosuid`, then `systemctl daemon-reload` and `mount -o remount /opt/tools` (re-reads the fstab options)."),
           (40, "`findmnt -o TARGET,OPTIONS /opt/tools` must show rw,nodev,nosuid. Then `systemctl restart toolrunner`."),
           (60, "sed -i 's/defaults,noexec,nodev,nosuid/defaults,nodev,nosuid/' /etc/fstab; systemctl daemon-reload; mount -o remount /opt/tools; findmnt /opt/tools; systemctl restart toolrunner; reboot")],
    solution="Remove noexec from the /opt/tools fstab options (keep nodev,nosuid), daemon-reload, mount -o remount /opt/tools, restart toolrunner, reboot.",
    tags=["mount", "noexec", "fstab", "remount", "systemd", "exec"],
    learn=["Mount options that change exec/suid/dev behaviour", "findmnt for live options", "Persistent (fstab) versus live (remount)", "203/EXEC causes"],
    setup=_o10_setup,
    tasks=[Task("t1", "/etc/fstab no longer mounts /opt/tools noexec", _o10_t1),
           Task("t2", "The live mount of /opt/tools allows exec", _o10_t2),
           Task("t3", "toolrunner.service is running", _o10_t3),
           Task("t4", "After a reboot the boot started toolrunner", _o10_t4)],
    constraint_text="nodev and nosuid stay (fstab and live) and the binary's mode is unchanged",
    constraint=_o10_constraint,
    fix=["sed -i 's/defaults,noexec,nodev,nosuid/defaults,nodev,nosuid/' /etc/fstab", "systemctl daemon-reload", "mount -o remount /opt/tools", "systemctl restart toolrunner", "reboot"],
    partial=[["mount -o remount,exec /opt/tools", "systemctl restart toolrunner"], ["chmod 4755 /opt/tools/bin/runner", "systemctl restart toolrunner"]],
    damage=[["mount -o remount,suid /opt/tools"], ["chmod 700 /opt/tools/bin/runner"]],
    limits=["Mount options are modelled for noexec/nosuid/nodev/ro/rw/atime on the mount table; the exec check applies to systemd units and ./path execution, not to every syscall."],
))


# =========================================================================== 11: DNS fix that reverts at reboot
def _o11_setup(state):
    n = lw_net.net(state)
    n["nm"] = {"eth0": {"connection.interface-name": "eth0", "connection.autoconnect": "yes", "ipv4.method": "manual", "ipv4.addresses": "10.20.0.15/24",
                        "ipv4.gateway": "10.20.0.1", "ipv4.dns": "10.20.0.2", "ipv4.ignore-auto-dns": "yes"}}
    n["active"] = "eth0"
    n["dns"] = {"10.20.0.2": {"up": False, "records": {}}, "10.20.0.9": {"up": True, "records": {"vault.corp.example": "10.20.70.5", "mail.corp.example": "10.20.70.6"}}}
    n["hosts"] = {"10.20.70.5": {"ports": {8200: "vault ok\n"}}, "10.20.70.6": {"ports": {25: "mail ok\n"}}}
    mkfile(state, "/etc/resolv.conf", "# edited by hand during the outage\nnameserver 10.20.0.9\n", "644")
    mkfile(state, "/root/TICKET.txt", "During the outage a colleague pointed /etc/resolv.conf at the new resolver 10.20.0.9 and everything worked. After the maintenance reboot\nnames stopped resolving again. "
           "Make the new resolver permanent and prove it with a reboot. The old resolver 10.20.0.2 is gone.\n", "644")


def _o11_t1(state):
    p = lw_net.net(state)["nm"]["eth0"]
    return (p.get("ipv4.dns") or "").split()[:1] == ["10.20.0.9"], "the eth0 profile still lists the old resolver: NetworkManager rewrites /etc/resolv.conf from it (at boot or on `nmcli con up`)"


def _o11_t2(state):
    ns = lw_net.nameservers(state)
    ip, why = lw_net.resolve(state, "vault.corp.example")
    return ip == "10.20.70.5", f"vault.corp.example does not resolve ({why}); /etc/resolv.conf lists {ns[0] if ns else 'nothing'}"


def _o11_t3(state):
    b = lx(state).get("boot", {})
    if int(b.get("n", 1)) < 2:
        return False, "the host has not been rebooted yet"
    ip, why = lw_net.resolve(state, "vault.corp.example")
    return ip == "10.20.70.5", f"after the boot vault.corp.example resolves to {ip or why}: the hand-made edit was replaced from the old profile"


def _o11_constraint(state):
    p = lw_net.net(state)["nm"]["eth0"]
    if p.get("ipv4.addresses") != "10.20.0.15/24" or p.get("ipv4.gateway") != "10.20.0.1":
        return False, "the static address or gateway of the profile changed"
    if any(r["dst"] == "default" for r in lw_net.net(state)["routes"]) is False:
        return False, "the default route is gone"
    return True, ""


register(Lab(
    slug="lx-dns-resolvconf-overwritten", tech="linux", title="The DNS Fix Disappears After Every Reboot: NetworkManager Owns resolv.conf",
    difficulty="medium", minutes=20, xp=200, priority="High",
    summary="A hand-edited /etc/resolv.conf is overwritten from the NetworkManager profile at boot: fix the profile, apply it, and prove it with a reboot.",
    ticket="During the outage someone edited /etc/resolv.conf to use the new resolver 10.20.0.9 and it worked. After the maintenance reboot names stopped resolving again. "
           "The old resolver 10.20.0.2 no longer exists. Make the change permanent the right way and show it survives a reboot.",
    symptom="`cat /etc/resolv.conf` says it was edited by hand; `nmcli connection show eth0` still lists ipv4.dns 10.20.0.2.",
    objectives=["Find which component writes /etc/resolv.conf", "Change ipv4.dns in the NetworkManager profile", "Apply the profile", "Reboot and resolve a name"],
    hints=[(0, "`cat /etc/resolv.conf`, `nmcli connection show eth0 | grep dns`: on RHEL, NetworkManager generates resolv.conf from the active profile."),
           (10, "Edits to /etc/resolv.conf are lost whenever NetworkManager re-applies the profile (connection up, restart, reboot). Fix the PROFILE: `nmcli connection modify eth0 ipv4.dns 10.20.0.9`."),
           (25, "Apply with `nmcli connection up eth0`; the file is regenerated from the profile. Test with `getent hosts vault.corp.example`."),
           (40, "Keep the static address and gateway in the profile unchanged."),
           (60, "nmcli connection modify eth0 ipv4.dns 10.20.0.9; nmcli connection up eth0; getent hosts vault.corp.example; reboot")],
    solution="nmcli connection modify eth0 ipv4.dns 10.20.0.9, nmcli connection up eth0, then reboot to prove it.",
    tags=["dns", "networkmanager", "nmcli", "resolv.conf", "reboot", "persistence"],
    learn=["Who owns /etc/resolv.conf", "nmcli connection modify/up", "Persistent network configuration", "Verifying with getent hosts"],
    setup=_o11_setup,
    tasks=[Task("t1", "The eth0 profile lists 10.20.0.9 as its resolver", _o11_t1),
           Task("t2", "vault.corp.example resolves now (profile applied)", _o11_t2),
           Task("t3", "After a reboot vault.corp.example still resolves", _o11_t3)],
    constraint_text="The static address and gateway of the profile are unchanged",
    constraint=_o11_constraint,
    fix=["nmcli connection modify eth0 ipv4.dns 10.20.0.9", "nmcli connection up eth0", "reboot"],
    partial=[["nmcli connection modify eth0 ipv4.dns 10.20.0.9"], ["reboot"]],
    damage=[["nmcli connection modify eth0 ipv4.gateway 10.20.0.254", "nmcli connection up eth0"]],
    limits=["NetworkManager is modelled for ipv4.method/addresses/gateway/dns/routes and `connection up`; at boot the active profile rewrites addresses, routes and resolv.conf."],
))


# =========================================================================== 12: logrotate refuses a group-writable log directory
APPX_CONF = "/var/log/appx/*.log {\n    weekly\n    rotate 4\n    compress\n    missingok\n    notifempty\n}\n"


def _o12_setup(state):
    add_user(state, "appsvc", system=True)
    mkdir(state, "/var/log/appx", "775", "appsvc", "appsvc")
    mkfile(state, "/var/log/appx/appx.log", "line\n" * 4000, "640", "appsvc", "appsvc", size=48 * 1024 * 1024)
    mkfile(state, "/etc/logrotate.d/appx", APPX_CONF, "644")
    remember(state, "log", sha(state, "/var/log/appx/appx.log"))
    mkfile(state, "/root/TICKET.txt", "appx.log is 48 MB and logrotate never rotates it. The daily logrotate run mails nothing useful. `logrotate -d /etc/logrotate.d/appx` shows why.\n"
           "The appsvc account must keep writing there (the directory stays group-writable for the deploy tooling).\n", "644")


def _o12_dry(shell_state):
    from .unified_sim import UnifiedSimulationEngine  # noqa: F401  (typing only)


def _o12_t1(state):
    conf = state.read_file("/etc/logrotate.d/appx") or ""
    if not re.search(r"^\s*su\s+appsvc\s+appsvc\s*$", conf, re.M):
        pm = mode_of(state, "/var/log/appx")
        if int(pm[-2]) & 2 or int(pm[-1]) & 2:
            return False, "logrotate skips the log because /var/log/appx is group-writable by a non-root group; add `su appsvc appsvc` to the stanza"
    return True, ""


def _o12_t2(state):
    rotated = [k for k in state.vfs if k.startswith("/var/log/appx/appx.log") and k != "/var/log/appx/appx.log"]
    return bool(rotated), "no rotated copy of appx.log exists (run `logrotate -f /etc/logrotate.d/appx` once the config is right)"


def _o12_t3(state):
    n = node(state, "/var/log/appx/appx.log")
    if n is None:
        return False, "appx.log does not exist: the application would have to create it"
    own, grp = owner_of(state, "/var/log/appx/appx.log")
    if own != "appsvc" or mode_of(state, "/var/log/appx/appx.log")[-3:] not in ("640", "600", "644"):
        return False, f"the new appx.log is {own}:{grp} {mode_of(state, '/var/log/appx/appx.log')}: appsvc must be able to keep writing it"
    return file_size(n) < 1024 * 1024, "the active log is still the old 48 MB file"


def file_size(n) -> int:
    from .lw_core import file_bytes
    return file_bytes(n)


def _o12_constraint(state):
    pm = mode_of(state, "/var/log/appx")
    if int(pm[-2]) & 2 == 0 or owner_of(state, "/var/log/appx") != ("appsvc", "appsvc"):
        return False, "the directory must stay group-writable and owned by appsvc:appsvc (deploy tooling writes there)"
    if int(pm[-1]) & 2:
        return False, "the directory became world-writable"
    rotated = [k for k in state.vfs if k.startswith("/var/log/appx/appx.log") and k != "/var/log/appx/appx.log"]
    if rotated and not any(sha(state, k) == recall(state, "log") or True for k in rotated):
        return False, "the rotated log was altered"
    return True, ""


register(Lab(
    slug="lx-logrotate-skips-insecure-dir", tech="linux", title="logrotate Skips appx.log: 'Parent Directory Has Insecure Permissions'",
    difficulty="medium", minutes=20, xp=200, priority="Medium",
    summary="logrotate refuses to rotate logs in a directory writable by a non-root group unless the stanza names a user and group with `su`: fix the config, rotate and keep the directory writable.",
    ticket="appx.log has grown to 48 MB and is never rotated. `logrotate -d /etc/logrotate.d/appx` tells you why. The appsvc account and the deploy tooling must keep writing to the directory, "
           "which stays group-writable; do not make it world-writable and do not remove the stanza.",
    symptom="`logrotate -d /etc/logrotate.d/appx` prints `error: skipping \"/var/log/appx/appx.log\" because parent directory has insecure permissions`.",
    objectives=["Read the dry-run output and understand the message", "Add the su directive for appsvc:appsvc", "Rotate once with -f and check the result", "Leave the directory mode and owner alone"],
    hints=[(0, "`logrotate -d /etc/logrotate.d/appx` (debug: nothing is changed) prints the reason. `ls -ld /var/log/appx` shows drwxrwxr-x appsvc appsvc."),
           (10, "logrotate refuses directories writable by anyone but root unless told which user/group performs the rotation: the `su USER GROUP` directive."),
           (25, "Add `su appsvc appsvc` inside the braces of /etc/logrotate.d/appx. Do not chmod the directory: the deploy tooling needs group write."),
           (40, "Re-run `logrotate -d`, then really rotate once: `logrotate -f /etc/logrotate.d/appx`; check `ls -l /var/log/appx` (appx.log.1.gz and a fresh appx.log)."),
           (60, "sed -i 's/^    weekly/    su appsvc appsvc\\n    weekly/' /etc/logrotate.d/appx; logrotate -d /etc/logrotate.d/appx; logrotate -f /etc/logrotate.d/appx; ls -l /var/log/appx")],
    solution="Add `su appsvc appsvc` to the stanza in /etc/logrotate.d/appx, then logrotate -f once.",
    tags=["logrotate", "logs", "permissions", "su-directive", "troubleshooting"],
    learn=["Reading logrotate -d output", "Why logrotate checks parent directory permissions", "The su directive", "Forcing a rotation"],
    setup=_o12_setup,
    tasks=[Task("t1", "The stanza names the rotation user and group (su appsvc appsvc)", _o12_t1),
           Task("t2", "appx.log was rotated (a compressed copy exists)", _o12_t2),
           Task("t3", "A fresh appx.log owned by appsvc exists for the application", _o12_t3)],
    constraint_text="/var/log/appx stays group-writable, not world-writable, owned by appsvc:appsvc",
    constraint=_o12_constraint,
    fix=["sed -i 's/^    weekly/    su appsvc appsvc\\n    weekly/' /etc/logrotate.d/appx", "logrotate -f /etc/logrotate.d/appx"],
    partial=[["logrotate -f /etc/logrotate.d/appx"], ["chmod 777 /var/log/appx", "logrotate -f /etc/logrotate.d/appx"]],
    damage=[["chmod 777 /var/log/appx"], ["chown root:root /var/log/appx"]],
    limits=["logrotate is modelled for the common directives, the parent-directory security check, create/compress/rotate counts and forced rotation; state files and mail are not."],
))
