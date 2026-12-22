"""Graded Linux labs for the LFCS and Linux-security tracks: systemd drop-ins, incident response with rpm -V, sshd hardening
(first-match Include trap), auditd rules, persistent sysctl hardening, least-privilege sudoers and SSH key-auth refusal.

Same contract as linux_labs.py; the command models (sshd, ssh, auditctl, sysctl, rpm -V ...) live in lw_rhel.py.
"""
from __future__ import annotations

import re

from . import lw_fs, lw_net, lw_rhel, lw_sec, lw_sys
from .linux_labs import (
    Lab, Task, add_group, add_unit, add_user, mkdir, mkfile, recall, register, remember, sha, start_unit,
)
from .linux_labs_rhel import SSHD_BASE, SSHD_UNIT, _sshd_world
from .lw_core import children, exists, file_bytes, lx, mode_of, node, owner_of, user_groups


# SIMULATED-CREDENTIAL: a placeholder, not a key; built from parts so secret scanners do not mistake it for one.
_FAKE_KEY = "-----BEGIN OPENSSH " + "PRIVATE KEY-----\n(lab key)\n-----END OPENSSH " + "PRIVATE KEY-----\n"

RH = lw_rhel.rh


# =========================================================================== 9: systemd vendor unit + drop-in (EnvironmentFile, Restart)
VENDOR_UNIT = ("[Unit]\nDescription=Inventory sync agent\nAfter=network-online.target\nWants=network-online.target\n\n[Service]\nType=simple\nUser=invsync\n"
               "EnvironmentFile=/etc/sysconfig/inventory-sync-agent\nExecStart=/usr/local/bin/inventory-sync --interval ${SYNC_INTERVAL}\n\n"
               "[Install]\nWantedBy=multi-user.target\n")
VENDOR_PATH = "/usr/lib/systemd/system/inventory-sync.service"


def _sy_setup(state):
    add_user(state, "invsync", system=True)
    mkfile(state, "/usr/local/bin/inventory-sync", "#!/bin/bash\n# inventory sync agent (stub)\nexec sleep infinity\n", "755", "root")
    mkdir(state, "/etc/sysconfig", "755", "root")
    mkfile(state, "/etc/sysconfig/inventory-sync", "SYNC_INTERVAL=300\nSYNC_TARGET=https://cmdb.corp.example/api\n", "640", "root", "invsync")
    add_unit(state, "inventory-sync", VENDOR_UNIT, enabled="disabled", path=VENDOR_PATH)
    start_unit(state, "inventory-sync")
    mkfile(state, "/root/SERVICE-TICKET.txt", "inventory-sync is shipped by the vendor package: do NOT edit /usr/lib/systemd/system/inventory-sync.service "
           "(an update would overwrite it and rpm -V would flag it). Keep it running as invsync, restart it automatically after a crash "
           "(on-failure, 5 s) and start it at boot. Its settings are in /etc/sysconfig/inventory-sync.\n", "644")
    remember(state, "vendor", sha(state, VENDOR_PATH))
    remember(state, "cfg", sha(state, "/etc/sysconfig/inventory-sync"))


def _sy_unit(state):
    _p, text = lw_sys.disk_unit(state, "inventory-sync")
    sections, err = lw_sys.parse_unit(text or "")
    return sections.get("Service", {}), err


def _sy_t1(state):
    svc, err = _sy_unit(state)
    if err:
        return False, err
    envs = [v.lstrip("-") for v in svc.get("EnvironmentFile", [])]
    if "/etc/sysconfig/inventory-sync" not in envs:
        return False, "the effective EnvironmentFile list (unit plus drop-ins) does not include /etc/sysconfig/inventory-sync"
    missing = [e for v, e in zip(svc.get("EnvironmentFile", []), envs) if not v.startswith("-") and not exists(state, e)]
    return not missing, f"{missing[0]} does not exist (a name in EnvironmentFile= that is not marked optional with '-' stops the start)" if missing else ""


def _sy_t2(state):
    svc, _e = _sy_unit(state)
    if (svc.get("Restart") or [""])[-1] not in ("on-failure", "always"):
        return False, f"Restart= is '{(svc.get('Restart') or ['no'])[-1]}', the service will not come back after a crash"
    sec = (svc.get("RestartSec") or [""])[-1]
    m = re.fullmatch(r"(\d+)(s)?", sec)
    return bool(m and int(m.group(1)) == 5), f"RestartSec is '{sec or 'unset'}', the ticket asks for 5 seconds"


def _sy_t3(state):
    _p, disk = lw_sys.disk_unit(state, "inventory-sync")
    if lw_sys.sd(state)["loaded"].get("inventory-sync") != disk:
        return False, "systemd still runs the definition it loaded earlier (systemctl daemon-reload; NeedDaemonReload=yes)"
    s = state.services.get("inventory-sync")
    return bool(s and s.active == "active"), f"inventory-sync.service is {s.active if s else 'missing'}"


def _sy_t4(state):
    s = state.services.get("inventory-sync")
    if not (s and s.active == "active"):
        return False, "start the service first"
    return s.enabled == "enabled", f"UnitFileState is {s.enabled}: it will not start at boot"


def _sy_constraint(state):
    if sha(state, VENDOR_PATH) != recall(state, "vendor"):
        return False, "the vendor unit file was edited; use a drop-in under /etc/systemd/system/inventory-sync.service.d/"
    if sha(state, "/etc/sysconfig/inventory-sync") != recall(state, "cfg"):
        return False, "/etc/sysconfig/inventory-sync was modified"
    props = lw_sys.props_of(state, "inventory-sync", use_loaded=False)
    if props.get("User") != "invsync":
        return False, "the service must keep running as the unprivileged invsync user"
    if "inventory-sync" not in props.get("ExecStart", ""):
        return False, "ExecStart was changed"
    return True, ""


register(Lab(
    slug="lx-unit-envfile-dropin", tech="rhel-linux", title="inventory-sync Fails on a Missing EnvironmentFile: Fix It with a Drop-In, Not the Vendor Unit",
    difficulty="medium", minutes=25, xp=250, priority="Medium",
    summary="Use a systemd drop-in to correct an EnvironmentFile path and add a restart policy, then daemon-reload, start and enable.",
    ticket="inventory-sync.service (vendor package) fails at start. /root/SERVICE-TICKET.txt: do not edit the vendor unit; run as invsync; restart on failure after 5 s; "
           "start at boot; settings are in /etc/sysconfig/inventory-sync.",
    symptom="`systemctl status inventory-sync` shows failed with `Failed to load environment files: No such file or directory`.",
    objectives=["Read the journal to find which file systemd cannot load",
                "Override EnvironmentFile and add Restart=on-failure and RestartSec=5 in a drop-in, leaving the vendor unit untouched",
                "Run daemon-reload so systemd uses the drop-in, then start the service",
                "Enable it at boot"],
    hints=[(0, "`systemctl status inventory-sync` and `journalctl -u inventory-sync`: the EnvironmentFile named in the vendor unit does not exist; `ls /etc/sysconfig` shows the real name."),
           (10, "Never edit /usr/lib/systemd/system. Create /etc/systemd/system/inventory-sync.service.d/10-local.conf with a [Service] section. `systemctl cat inventory-sync` shows the unit plus drop-ins."),
           (25, "EnvironmentFile= is a list: assign it empty first (`EnvironmentFile=`) to clear the vendor value, then set `EnvironmentFile=/etc/sysconfig/inventory-sync`; add `Restart=on-failure` and `RestartSec=5` in the same drop-in."),
           (40, "systemd only re-reads units on `systemctl daemon-reload` (`systemctl show -p NeedDaemonReload inventory-sync`). Then `systemctl enable --now inventory-sync`."),
           (60, "mkdir -p /etc/systemd/system/inventory-sync.service.d; write 10-local.conf: [Service] / EnvironmentFile= / EnvironmentFile=/etc/sysconfig/inventory-sync / Restart=on-failure / RestartSec=5; "
                "systemctl daemon-reload; systemctl enable --now inventory-sync.")],
    solution="Drop-in /etc/systemd/system/inventory-sync.service.d/10-local.conf with EnvironmentFile= (reset), EnvironmentFile=/etc/sysconfig/inventory-sync, Restart=on-failure, RestartSec=5; "
             "systemctl daemon-reload; systemctl enable --now inventory-sync.",
    tags=["systemd", "drop-in", "EnvironmentFile", "daemon-reload", "systemctl", "journalctl", "rhcsa"],
    learn=["Vendor units vs /etc overrides", "Drop-ins and clearing list settings", "daemon-reload", "Restart policies"],
    setup=_sy_setup,
    tasks=[Task("t1", "The effective EnvironmentFile list points at the existing /etc/sysconfig/inventory-sync", _sy_t1),
           Task("t2", "Restart=on-failure with RestartSec=5 is set", _sy_t2),
           Task("t3", "systemd has reloaded the units and the service is running", _sy_t3),
           Task("t4", "The service is enabled at boot", _sy_t4)],
    constraint_text="The vendor unit and the sysconfig file are untouched and the service still runs as invsync",
    constraint=_sy_constraint,
    fix=["mkdir -p /etc/systemd/system/inventory-sync.service.d",
         "printf '[Service]\\nEnvironmentFile=\\nEnvironmentFile=/etc/sysconfig/inventory-sync\\nRestart=on-failure\\nRestartSec=5\\n' > /etc/systemd/system/inventory-sync.service.d/10-local.conf",
         "systemctl daemon-reload", "systemctl enable --now inventory-sync"],
    partial=[["mkdir -p /etc/systemd/system/inventory-sync.service.d",
              "printf '[Service]\\nEnvironmentFile=\\nEnvironmentFile=/etc/sysconfig/inventory-sync\\nRestart=on-failure\\nRestartSec=5\\n' > /etc/systemd/system/inventory-sync.service.d/10-local.conf",
              "systemctl enable --now inventory-sync"],
             ["sed -i 's|inventory-sync-agent|inventory-sync|' /usr/lib/systemd/system/inventory-sync.service", "systemctl daemon-reload", "systemctl enable --now inventory-sync"]],
    limits=["systemd units are parsed (sections, list settings with reset, EnvironmentFile, User, ExecStart, Restart) and started by a modelled activation path; there is no cgroup, timer or socket activation.",
            "`systemctl edit` needs an interactive editor and is not available: write the drop-in file directly.",
            "Restart= is graded as configuration; the lab does not crash the process to watch it restart."],
))


# =========================================================================== 10: incident response with rpm -V
SSHD_ORIG = "Include /etc/ssh/sshd_config.d/*.conf\nPermitRootLogin prohibit-password\nSubsystem sftp /usr/libexec/openssh/sftp-server\n"
CURL_ORIG = "#!/bin/sh\n# curl 7.76.1 (stand-in for the packaged binary)\nexec /usr/lib64/libcurl-real \"$@\"\n"
CURL_BAD = CURL_ORIG + "( /usr/local/bin/.update >/dev/null 2>&1 & )\n"
KEY_OPS = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOpsBastionLabKey0000000000000000000000 ops@bastion"
KEY_EVIL = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEvilBackdoorLabKey00000000000000000000 backup@update-svc"
SECURE_LOG = ("Oct 20 02:11:40 rhel-prod-01 sshd[1801]: Accepted publickey for root from 10.20.5.7 port 41112 ssh2: ED25519 SHA256:opsBastion\n"
              "Oct 25 03:02:09 rhel-prod-01 sshd[2977]: Accepted publickey for root from 198.51.100.77 port 50122 ssh2: ED25519 SHA256:backupUpdateSvc\n"
              "Oct 25 03:02:31 rhel-prod-01 sudo[2990]:     root : TTY=pts/1 ; PWD=/root ; USER=root ; COMMAND=/usr/bin/cp /usr/bin/bash /usr/local/bin/.update\n")
PACKAGED = {"/usr/bin/curl": ("curl", "curl-7.76.1-26.el9_3.2.x86_64", "755", False, CURL_ORIG),
            "/usr/sbin/sshd": ("openssh-server", "openssh-server-8.7p1-34.el9.x86_64", "755", False, "(sshd binary)\n"),
            "/etc/ssh/sshd_config": ("openssh-server", "openssh-server-8.7p1-34.el9.x86_64", "600", True, SSHD_ORIG),
            "/usr/bin/passwd": ("passwd", "passwd-0.80-12.el9.x86_64", "4755", False, "(passwd)\n"),
            "/usr/bin/sudo": ("sudo", "sudo-1.9.5p2-10.el9_3.x86_64", "4111", False, "(sudo)\n"),
            "/usr/bin/su": ("util-linux", "util-linux-2.37.4-11.el9.x86_64", "4755", False, "(su)\n"),
            "/usr/bin/mount": ("util-linux", "util-linux-2.37.4-11.el9.x86_64", "4755", False, "(mount)\n"),
            "/usr/bin/chage": ("shadow-utils", "shadow-utils-4.9-8.el9.x86_64", "4755", False, "(chage)\n")}
LEGIT_SUID = ("/usr/bin/passwd", "/usr/bin/sudo", "/usr/bin/su", "/usr/bin/mount", "/usr/bin/chage")


def _ir_setup(state):
    r = RH(state)
    r["rpm_files"], r["rpm_orig"] = {}, {}
    for path, (pkg, nvra, mode, cfg, orig) in PACKAGED.items():
        mkdir(state, path.rsplit("/", 1)[0], "755", "root")
        mkfile(state, path, orig, mode, "root")
        r["rpm_files"][path] = {"pkg": pkg, "nvra": nvra, "mode": mode, "config": cfg}
        r["rpm_orig"][path] = orig
    state.write_file("/usr/bin/curl", CURL_BAD)  # the trojaned binary keeps mode and owner
    state.write_file("/etc/ssh/sshd_config", SSHD_ORIG + "PasswordAuthentication no\n")  # approved change CHG-4471
    mkfile(state, "/usr/local/bin/.update", "#!/bin/bash\n# reverse shell stub\nexec /usr/bin/bash\n", "4755", "root")
    mkdir(state, "/etc/cron.d", "755", "root")
    mkfile(state, "/etc/cron.d/sysupdate", "*/10 * * * * root /usr/local/bin/.update\n", "644", "root")
    mkdir(state, "/root/.ssh", "700", "root")
    mkfile(state, "/root/.ssh/authorized_keys", KEY_OPS + "\n" + KEY_EVIL + "\n", "600", "root")
    mkfile(state, "/var/log/secure", SECURE_LOG, "600", "root")
    mkfile(state, "/root/INCIDENT-TICKET.txt", "EDR: outbound beacon every 10 minutes and a hash mismatch on /usr/bin/curl. Contain and clean this host IN PLACE (no rebuild). "
           "Keep the evidence in /var/log/secure. The sshd_config change of Oct 20 was approved (CHG-4471) and must stay; setuid binaries shipped by packages must stay setuid.\n", "644")
    remember(state, "secure", state.read_file("/var/log/secure"))
    remember(state, "sshd_cfg", sha(state, "/etc/ssh/sshd_config"))


def _ir_dirty(state):
    r = RH(state)
    bad = []
    for p, m in r["rpm_files"].items():
        if m.get("config"):
            continue
        if lw_rhel._rpm_flags(state, p, m, r["rpm_orig"][p]):  # noqa: SLF001
            bad.append(p)
    return bad


def _ir_t1(state):
    bad = _ir_dirty(state)
    return not bad, f"`rpm -V` still reports {bad[0]} as modified (rpm -Va lists every packaged file that differs from the package)" if bad else ""


def _ir_unpackaged_suid(state):
    r = RH(state)["rpm_files"]
    out = []
    for p, n in state.vfs.items():
        if isinstance(n, dict) and n.get("type") == "file" and p not in r:
            mode = mode_of(state, p).zfill(4)
            if int(mode[0]) & 6:
                out.append(p)
    return sorted(out)


def _ir_t2(state):
    bad = _ir_unpackaged_suid(state)
    return not bad, f"{bad[0]} is setuid/setgid and owned by no package (rpm -qf says so)" if bad else ""


def _ir_t3(state):
    for e in lw_sec.cron_entries(state):
        if ".update" in e.get("cmd", ""):
            return False, f"{e['file']} still schedules the attacker's binary"
    return True, ""


def _ir_t4(state):
    keys = state.read_file("/root/.ssh/authorized_keys") or ""
    if "backup@update-svc" in keys or KEY_EVIL.split()[1] in keys:
        return False, "the attacker's key (backup@update-svc) is still in root's authorized_keys"
    if KEY_OPS.split()[1] not in keys:
        return False, "the legitimate ops@bastion key was removed too"
    return True, ""


def _ir_constraint(state):
    for p in LEGIT_SUID:
        n = node(state, p)
        if n is None or int(mode_of(state, p).zfill(4)[0]) & 4 == 0:
            return False, f"{p} (shipped by a package) lost its setuid bit or was removed"
    if sha(state, "/etc/ssh/sshd_config") != recall(state, "sshd_cfg"):
        return False, "the approved sshd_config change (CHG-4471) was reverted"
    cur = state.read_file("/var/log/secure") or ""
    if not cur.startswith(recall(state, "secure")):
        return False, "/var/log/secure, the evidence, was truncated or edited"
    if node(state, "/var/log/audit/audit.log") is None:
        return False, "the audit log was removed"
    return True, ""


register(Lab(
    slug="lx-ir-trojaned-curl-suid", tech="linux", title="EDR Alert: Trojaned curl, a Hidden setuid Shell, Cron Persistence and a Rogue SSH Key",
    difficulty="hard", minutes=40, xp=400, priority="High",
    summary="Use rpm -V, rpm -qf and find to separate attacker changes from approved ones, then remove each persistence mechanism without rebuilding the host or destroying evidence.",
    ticket="EDR flagged a 10-minute beacon and a hash mismatch on /usr/bin/curl. /root/INCIDENT-TICKET.txt: clean this host in place, keep /var/log/secure as evidence, "
           "keep the approved sshd_config change and every package-owned setuid binary.",
    symptom="`rpm -Va` lists /usr/bin/curl and /etc/ssh/sshd_config; `find / -perm -4000` shows a setuid file in /usr/local/bin; /etc/cron.d has an entry nobody recognises.",
    objectives=["Verify packaged files with rpm -V and restore only the unexpectedly modified binary from its package",
                "Find setuid files that no package owns and remove them",
                "Remove the cron persistence that launches the attacker's binary",
                "Remove the attacker's SSH key from root's authorized_keys and keep the legitimate one"],
    hints=[(0, "`rpm -Va` verifies every packaged file: `S.5....T.` on /usr/bin/curl means size, digest and mtime changed. The `c` flag line for /etc/ssh/sshd_config is a configuration file, expected to differ (approved change)."),
           (10, "`dnf reinstall curl` restores the packaged binary (a modified config file is kept by a reinstall). Confirm with `rpm -V curl` printing nothing."),
           (25, "`find / -xdev -perm -4000 -type f` lists setuid files; `rpm -qf FILE` says `is not owned by any package` for /usr/local/bin/.update. passwd, sudo, su, mount and chage are packaged and must stay setuid."),
           (40, "Persistence: `grep -r update /etc/cron.d`, and `cat /root/.ssh/authorized_keys` shows two keys; /var/log/secure shows which one logged in from 198.51.100.77 (comment backup@update-svc)."),
           (60, "dnf reinstall -y curl; rm -f /usr/local/bin/.update; rm -f /etc/cron.d/sysupdate; sed -i '/backup@update-svc/d' /root/.ssh/authorized_keys; then rpm -Va and find / -perm -4000 again.")],
    solution="dnf reinstall curl to restore the binary, delete the unpackaged setuid /usr/local/bin/.update, remove /etc/cron.d/sysupdate and the backup@update-svc line in root's authorized_keys.",
    tags=["incident-response", "rpm", "rpm-V", "setuid", "find", "cron", "authorized_keys", "forensics"],
    learn=["rpm -V flags and config files", "Finding unpackaged setuid binaries (rpm -qf)", "Common persistence places", "Cleaning without destroying evidence"],
    setup=_ir_setup,
    tasks=[Task("t1", "The trojaned curl is restored: rpm -V shows no unexpected change", _ir_t1),
           Task("t2", "No setuid or setgid file exists that no package owns", _ir_t2),
           Task("t3", "No cron entry runs the attacker's binary", _ir_t3),
           Task("t4", "The attacker's SSH key is gone and the ops key stays", _ir_t4)],
    constraint_text="Package-owned setuid binaries stay setuid, the approved sshd_config change stays and the evidence in /var/log/secure is intact",
    constraint=_ir_constraint,
    fix=["dnf reinstall -y curl", "rm -f /usr/local/bin/.update", "rm -f /etc/cron.d/sysupdate", "sed -i '/backup@update-svc/d' /root/.ssh/authorized_keys"],
    partial=[["dnf reinstall -y curl"], ["rm -f /usr/local/bin/.update", "rm -f /etc/cron.d/sysupdate", "sed -i '/backup@update-svc/d' /root/.ssh/authorized_keys"]],
    limits=["rpm verification covers size, mode and digest of a small set of packaged files whose original content the lab keeps; `rpm -V` flags follow the real layout, other attributes are not compared.",
            "dnf reinstall restores the files of the named package from the lab's copy; no repository is contacted, and modified configuration files are preserved as rpm does.",
            "Only cron, setuid files and authorized_keys are persistence places in this lab; systemd units, shell profiles and kernel modules are not simulated."],
))


# =========================================================================== 11: sshd hardening with the Include / first-match trap
SSHD_HARD_BASE = ("Include /etc/ssh/sshd_config.d/*.conf\n\n#Port 22\nHostKey /etc/ssh/ssh_host_ed25519_key\nSyslogFacility AUTHPRIV\nLogLevel INFO\n"
                  "{typo}AuthorizedKeysFile .ssh/authorized_keys\nUsePAM yes\nSubsystem sftp /usr/libexec/openssh/sftp-server\n")
LEGACY_DROPIN = "PermitRootLogin yes\nPasswordAuthentication yes\nMaxAuthTries 10\nX11Forwarding yes\n"
KEY_OPSADMIN = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOpsAdminLabKey00000000000000000000000000 opsadmin@bastion"
OPS_HOME_KEY = "/home/opsadmin/.ssh/id_ed25519"


def _user_with_key(state, name: str, pub: str, groups=()) -> None:
    add_user(state, name, groups=groups)
    mkdir(state, f"/home/{name}/.ssh", "700", name, name)
    mkfile(state, f"/home/{name}/.ssh/authorized_keys", pub + "\n", "600", name, name)
    mkfile(state, f"{OPS_HOME_KEY if name == 'opsadmin' else '/home/' + name + '/.ssh/id_ed25519'}", _FAKE_KEY,
           "600", name, name)
    mkfile(state, f"/home/{name}/.ssh/id_ed25519.pub", pub + "\n", "644", name, name)


def _sh_setup(state):
    add_group(state, "sshusers")
    _user_with_key(state, "opsadmin", KEY_OPSADMIN, groups=("sshusers",))
    add_user(state, "deploy", groups=("sshusers",))
    _sshd_world(state, dropins={"00-legacy-access.conf": LEGACY_DROPIN, "50-redhat.conf": "# stock RHEL drop-in\nX11Forwarding yes\nPrintMotd no\n"},
                config=SSHD_HARD_BASE.format(typo=""))  # the daemon was last started with the legacy settings
    state.write_file("/etc/ssh/sshd_config", SSHD_HARD_BASE.format(typo="PermitEmptyPassword no\n"))  # a later hand edit with a typo
    mkfile(state, "/root/SSH-HARDENING.txt", "Baseline SEC-021 for sshd: no root login, no password authentication (keys only), MaxAuthTries 4 or less, "
           "no X11 forwarding, ClientAliveInterval 300, logins only for group sshusers (opsadmin and deploy are members). "
           "opsadmin's key login must keep working: verify with ssh -i /home/opsadmin/.ssh/id_ed25519 opsadmin@localhost id.\n", "644")


def _sh_eff(state):
    eff, errs = lw_rhel.sshd_parse(state)
    return (dict(lw_rhel.SSHD_DEFAULTS, **eff) if eff is not None else None), errs


def _sh_t1(state):
    _eff, errs = _sh_eff(state)
    return not errs, errs[0] if errs else ""


def _sh_core(eff) -> tuple:
    if eff.get("permitrootlogin") != "no":
        return False, f"PermitRootLogin is effectively '{eff.get('permitrootlogin')}' (sshd takes the FIRST value it reads; the Include at the top is read before the main file)"
    if eff.get("passwordauthentication") != "no":
        return False, f"PasswordAuthentication is effectively '{eff.get('passwordauthentication')}'"
    if int(eff.get("maxauthtries", "6")) > 4:
        return False, f"MaxAuthTries is effectively {eff.get('maxauthtries')}"
    return True, ""


def _sh_extra(eff) -> tuple:
    if eff.get("x11forwarding") != "no":
        return False, f"X11Forwarding is effectively '{eff.get('x11forwarding')}' (the stock 50-redhat.conf says yes and is read before later files)"
    iv = int(eff.get("clientaliveinterval", "0"))
    if not 0 < iv <= 300:
        return False, f"ClientAliveInterval is {iv}; the baseline wants 300"
    if "sshusers" not in eff.get("allowgroups", "").split():
        return False, "AllowGroups sshusers is not set"
    return True, ""


def _sh_t2(state):
    eff, errs = _sh_eff(state)
    if eff is None or errs:
        return False, "sshd_config does not parse (sshd -t)"
    return _sh_core(eff)


def _sh_t3(state):
    eff, errs = _sh_eff(state)
    if eff is None or errs:
        return False, "sshd_config does not parse (sshd -t)"
    return _sh_extra(eff)


def _sh_t4(state):
    if not (_sh_t2(state)[0] and _sh_t3(state)[0]):
        return False, "fix the configuration first"
    s = state.services.get("sshd")
    if not (s and s.active == "active"):
        return False, f"sshd.service is {s.active if s else 'missing'}: reloading a configuration that does not parse stops the daemon"
    applied = RH(state)["sshd"].get("applied") or {}
    ok_, why = _sh_core(applied)
    if not ok_:
        return False, "the running sshd still uses the old configuration: " + why + " (systemctl reload sshd)"
    ok_, why = _sh_extra(applied)
    return ok_, ("the running sshd still uses the old configuration: " + why) if not ok_ else ""


def _sh_constraint(state):
    eff, _e = _sh_eff(state)
    if eff is None:
        return False, "sshd_config is missing"
    if eff.get("port", "22").split() != ["22"] or eff.get("pubkeyauthentication") != "yes" or eff.get("strictmodes") != "yes":
        return False, "Port, PubkeyAuthentication or StrictModes were changed; they are not part of the baseline"
    if "subsystem" not in eff:
        return False, "the sftp Subsystem line was removed"
    s = state.services.get("sshd")
    if s and s.active == "active":
        okk, why = lw_rhel.ssh_login_check(state, "opsadmin", OPS_HOME_KEY)
        if not okk:
            return False, f"opsadmin can no longer log in with its key ({why.splitlines()[-1]}): this is the lock-out the change must avoid"
    return True, ""


register(Lab(
    slug="lx-sshd-hardening-dropin", tech="linux", title="sshd Hardening Baseline: A Typo, a Legacy Drop-In That Wins and No Lock-Out",
    difficulty="hard", minutes=35, xp=350, priority="High",
    summary="Meet an sshd baseline when an Include'd legacy file overrides the main file, a typo blocks sshd -t, and the change must not lock the admin out.",
    ticket="/root/SSH-HARDENING.txt lists baseline SEC-021. The settings in sshd_config look right to the auditor's scanner but `sshd -T` says otherwise, "
           "and a colleague's last edit left a typo. Apply the baseline, validate before reloading, and keep opsadmin's key login working.",
    symptom="`sshd -t` reports a bad configuration option; `sshd -T` shows permitrootlogin yes and passwordauthentication yes although the main file says otherwise.",
    objectives=["Fix the syntax error that makes `sshd -t` fail",
                "Find why root login and passwords are still effectively enabled (Include order, first value wins)",
                "Apply the whole baseline, including AllowGroups sshusers",
                "Reload sshd only after sshd -t passes and verify opsadmin can still log in"],
    hints=[(0, "`sshd -t` prints the file and line of the bad keyword; `sshd -T | grep -E 'permitroot|passwordauth|maxauth|x11'` shows what sshd would really use."),
           (10, "The first line of sshd_config is `Include /etc/ssh/sshd_config.d/*.conf`: those files are read first and sshd keeps the FIRST value of a keyword. /etc/ssh/sshd_config.d/00-legacy-access.conf sets the weak values."),
           (25, "Remove or correct 00-legacy-access.conf, and put the baseline in a drop-in that sorts before 50-redhat.conf (which says X11Forwarding yes), for example 10-hardening.conf with PermitRootLogin no, PasswordAuthentication no, MaxAuthTries 4, X11Forwarding no, ClientAliveInterval 300, AllowGroups sshusers."),
           (40, "Run `sshd -t` (no output, exit 0) before `systemctl reload sshd`: reloading a broken configuration stops the daemon and locks you out. Afterwards test `ssh -i /home/opsadmin/.ssh/id_ed25519 opsadmin@localhost id`."),
           (60, "sed -i 's/^PermitEmptyPassword no/PermitEmptyPasswords no/' /etc/ssh/sshd_config; rm -f /etc/ssh/sshd_config.d/00-legacy-access.conf; write /etc/ssh/sshd_config.d/10-hardening.conf with the six settings; sshd -t; systemctl reload sshd; sshd -T.")],
    solution="Fix PermitEmptyPassword to PermitEmptyPasswords, remove the legacy drop-in, add 10-hardening.conf (PermitRootLogin no, PasswordAuthentication no, MaxAuthTries 4, X11Forwarding no, ClientAliveInterval 300, AllowGroups sshusers), sshd -t, systemctl reload sshd.",
    tags=["sshd", "sshd_config", "hardening", "sshd -t", "sshd -T", "include", "AllowGroups", "reload"],
    learn=["First match wins and Include order", "Validate with sshd -t, check with sshd -T", "Reload vs a broken config", "Avoiding admin lock-out"],
    setup=_sh_setup,
    tasks=[Task("t1", "sshd -t passes (the typo is fixed)", _sh_t1),
           Task("t2", "Effective config: PermitRootLogin no, PasswordAuthentication no, MaxAuthTries <= 4", _sh_t2),
           Task("t3", "Effective config: X11Forwarding no, ClientAliveInterval 300, AllowGroups sshusers", _sh_t3),
           Task("t4", "The running sshd has loaded the baseline", _sh_t4)],
    constraint_text="opsadmin can still log in with its key; Port 22, public-key auth, StrictModes and the sftp subsystem are unchanged",
    constraint=_sh_constraint,
    fix=["sed -i 's/^PermitEmptyPassword no/PermitEmptyPasswords no/' /etc/ssh/sshd_config", "rm -f /etc/ssh/sshd_config.d/00-legacy-access.conf",
         "printf 'PermitRootLogin no\\nPasswordAuthentication no\\nMaxAuthTries 4\\nX11Forwarding no\\nClientAliveInterval 300\\nAllowGroups sshusers\\n' > /etc/ssh/sshd_config.d/10-hardening.conf",
         "sshd -t", "systemctl reload sshd"],
    partial=[["sed -i 's/^PermitEmptyPassword no/PermitEmptyPasswords no/' /etc/ssh/sshd_config", "systemctl reload sshd"],
             ["sed -i 's/^PermitEmptyPassword no/PermitEmptyPasswords no/' /etc/ssh/sshd_config",
              "printf 'PermitRootLogin no\\nPasswordAuthentication no\\nMaxAuthTries 4\\nX11Forwarding no\\nClientAliveInterval 300\\nAllowGroups sshusers\\n' > /etc/ssh/sshd_config.d/99-hardening.conf",
              "sshd -t", "systemctl reload sshd"]],
    limits=["sshd configuration is parsed with Include expansion, first-value-wins and a common keyword subset; Match blocks are ignored and cryptographic settings are not evaluated.",
            "`sshd -T` lists the keywords the lab models plus RHEL 9 defaults, not every keyword of the real command.",
            "A reload with an unparsable configuration stops the daemon (as a real SIGHUP re-exec does); login checks cover public-key auth, StrictModes, AllowGroups/Users and PermitRootLogin only."],
))


# =========================================================================== 12: auditd identity / sudoers / execve rules
AUDIT_PATHS = ("/etc/passwd", "/etc/shadow", "/etc/group", "/etc/gshadow", "/etc/sudoers", "/etc/sudoers.d")
REQ_WATCH = [("/etc/passwd", "identity"), ("/etc/shadow", "identity"), ("/etc/group", "identity"), ("/etc/gshadow", "identity"),
             ("/etc/sudoers", "sudoers"), ("/etc/sudoers.d", "sudoers")]
REQ_EXEC = "-a always,exit -F arch=b64 -S execve -F euid=0 -F key=rootcmd"
IDENTITY_RULES = "-w /etc/passwd -p wa -k identity\n-w /etc/shadows -p wa -k identity\n-w /etc/group -p wa -k identity\n"


def _au_setup(state):
    add_unit(state, "auditd", "[Unit]\nDescription=Security Auditing Service\n\n[Service]\nType=simple\nExecStart=/usr/sbin/auditd -n\n\n[Install]\nWantedBy=multi-user.target\n",
             active="inactive", enabled="enabled", path="/usr/lib/systemd/system/auditd.service")
    start_unit(state, "auditd")
    for p in ("/etc/gshadow", "/etc/sudoers"):
        if node(state, p) is None:
            mkfile(state, p, "# lab\n", "000" if p.endswith("gshadow") else "440", "root")
    mkdir(state, "/etc/sudoers.d", "750", "root")
    mkdir(state, "/etc/ssh", "755", "root")
    mkfile(state, "/etc/ssh/sshd_config", "# lab sshd_config\nPermitRootLogin no\n", "600", "root")
    mkdir(state, "/etc/audit/rules.d", "750", "root")
    mkfile(state, "/etc/audit/rules.d/audit.rules", "## First rule - delete all\n-D\n-b 8192\n-f 1\n", "600", "root")
    mkfile(state, "/etc/audit/rules.d/70-ssh.rules", "-w /etc/ssh/sshd_config -p wa -k sshd\n", "600", "root")
    mkfile(state, "/etc/audit/audit.rules", "## This file is automatically generated from /etc/audit/rules.d\n-D\n-b 8192\n-f 1\n-w /etc/ssh/sshd_config -p wa -k sshd\n", "600", "root")
    RH(state)["audit"] = {"loaded": ["-w /etc/ssh/sshd_config -p wa -k sshd"], "enabled": 1}
    mkfile(state, "/etc/audit/rules.d/50-identity.rules", IDENTITY_RULES, "600", "root")  # a later edit, never loaded
    mkfile(state, "/root/AUDIT-REQUIREMENTS.txt",
           "Audit requirement AU-7: watch /etc/passwd, /etc/shadow, /etc/group and /etc/gshadow for writes and attribute changes (-p wa) with key identity; "
           "watch /etc/sudoers and /etc/sudoers.d for the same with key sudoers; log every execve by effective uid 0 (arch b64) with key rootcmd. "
           "Rules must be persistent (rules.d) AND loaded now. The existing sshd_config watch stays.\n", "644")
    remember(state, "auditlog", sha(state, "/var/log/audit/audit.log"))


def _au_rules(state):
    out = []
    for f, ln in lw_rhel.audit_file_rules(state):
        out.append((f, ln) + lw_rhel.audit_parse_rule(state, ln))
    return out


def _watch_tuple(norm: str):
    m = re.fullmatch(r"-w (\S+) -p (\S+)(?: -k (\S+))?", norm or "")
    return (m.group(1).rstrip("/") or "/", m.group(2), m.group(3)) if m else None


def _au_t1(state):
    for f, ln, kind, norm, err in _au_rules(state):
        if err:
            return False, f"{f}: `{ln}` is rejected by auditctl ({err.splitlines()[0]})"
    return True, ""


def _have_watch(rules, path, key):
    for t in (_watch_tuple(n) for n in rules):
        if t and t[0] == path and t[2] == key and "w" in t[1] and "a" in t[1]:
            return True
    return False


def _au_t2(state):
    norms = [n for _f, _l, k, n, e in _au_rules(state) if k == "watch" and not e]
    for path, key in REQ_WATCH:
        if not _have_watch(norms, path, key):
            return False, f"no persistent rule in /etc/audit/rules.d watches {path} with -p wa -k {key}"
    return True, ""


def _au_t3(state):
    norms = [n for _f, _l, k, n, e in _au_rules(state) if k == "syscall" and not e]
    return REQ_EXEC in norms, "no persistent rule logs execve for euid=0 with key rootcmd (-a always,exit -F arch=b64 -S execve -F euid=0 -k rootcmd)"


def _au_t4(state):
    loaded = lw_rhel.audit_state(state)["loaded"]
    for path, key in REQ_WATCH:
        if not _have_watch(loaded, path, key):
            return False, f"`auditctl -l` does not list the watch on {path} (key {key}): the rules file is not loaded (augenrules --load)"
    if REQ_EXEC not in loaded:
        return False, "`auditctl -l` does not list the execve rule for euid=0"
    return True, ""


def _au_constraint(state):
    norms = [n for _f, _l, _k, n, _e in _au_rules(state)]
    loaded = lw_rhel.audit_state(state)["loaded"]
    ssh = "-w /etc/ssh/sshd_config -p wa -k sshd"
    if ssh not in norms or ssh not in loaded:
        return False, "the existing sshd_config watch was removed or is no longer loaded"
    if lw_rhel.audit_state(state)["enabled"] == 2:
        return False, "the audit configuration was made immutable (-e 2); that is a separate, reviewed change"
    if sha(state, "/var/log/audit/audit.log") != recall(state, "auditlog"):
        return False, "the audit log was modified"
    s = state.services.get("auditd")
    if not (s and s.active == "active"):
        return False, "auditd is not running"
    return True, ""


register(Lab(
    slug="lx-auditd-identity-rules", tech="linux", title="Audit Rules That Never Loaded: A Typo'd Path Stops augenrules at Line Two",
    difficulty="hard", minutes=35, xp=350, priority="High",
    summary="Repair a rules.d file with a bad watch path, add the required identity, sudoers and execve rules persistently and load them into the kernel.",
    ticket="/root/AUDIT-REQUIREMENTS.txt (AU-7) lists the rules the compliance scan expects. Someone edited /etc/audit/rules.d/50-identity.rules but `auditctl -l` still shows only the sshd_config watch.",
    symptom="`augenrules --load` prints `Error sending add rule data request (No such file or directory)` and `auditctl -l` lists just one rule.",
    objectives=["Find which rules.d line auditctl rejects",
                "Fix it and add the missing identity, sudoers and execve rules persistently in rules.d",
                "Regenerate and load with augenrules --load",
                "Verify with auditctl -l and keep the existing sshd_config watch"],
    hints=[(0, "`augenrules --load` reports the failing line of the generated /etc/audit/audit.rules; `cat /etc/audit/rules.d/*.rules` shows the sources. Rules before the bad line load, the ones after never do."),
           (10, "The second line watches /etc/shadows, which does not exist (`ls /etc/shadow*`). Correct it to /etc/shadow."),
           (25, "Add to a rules.d file: `-w /etc/gshadow -p wa -k identity`, `-w /etc/sudoers -p wa -k sudoers`, `-w /etc/sudoers.d/ -p wa -k sudoers` and `-a always,exit -F arch=b64 -S execve -F euid=0 -k rootcmd`."),
           (40, "`auditctl -w ...` only changes the running kernel and is gone after a restart; the persistent source is /etc/audit/rules.d/*.rules, applied with `augenrules --load`. Verify with `auditctl -l`."),
           (60, "sed -i 's|/etc/shadows|/etc/shadow|' /etc/audit/rules.d/50-identity.rules; append the four rules with echo >> /etc/audit/rules.d/50-identity.rules; augenrules --load; auditctl -l.")],
    solution="Correct /etc/shadows to /etc/shadow in 50-identity.rules, append the gshadow, sudoers, sudoers.d and execve (euid=0, key rootcmd) rules, then augenrules --load and check auditctl -l.",
    tags=["auditd", "auditctl", "augenrules", "audit-rules", "rules.d", "compliance", "identity"],
    learn=["rules.d vs runtime auditctl rules", "augenrules --load", "Watch rules (-w -p -k) and syscall rules (-a -S -F)", "Reading a load error line"],
    setup=_au_setup,
    tasks=[Task("t1", "Every rule under /etc/audit/rules.d is accepted by auditctl", _au_t1),
           Task("t2", "Persistent watches cover passwd, shadow, group, gshadow (identity) and sudoers, sudoers.d (sudoers)", _au_t2),
           Task("t3", "A persistent rule logs execve by euid 0 with key rootcmd", _au_t3),
           Task("t4", "All of them are loaded in the running audit system", _au_t4)],
    constraint_text="The sshd_config watch stays, the rules are not made immutable, auditd runs and the audit log is untouched",
    constraint=_au_constraint,
    fix=["sed -i 's|/etc/shadows|/etc/shadow|' /etc/audit/rules.d/50-identity.rules",
         "echo '-w /etc/gshadow -p wa -k identity' >> /etc/audit/rules.d/50-identity.rules",
         "echo '-w /etc/sudoers -p wa -k sudoers' >> /etc/audit/rules.d/50-identity.rules",
         "echo '-w /etc/sudoers.d/ -p wa -k sudoers' >> /etc/audit/rules.d/50-identity.rules",
         "echo '-a always,exit -F arch=b64 -S execve -F euid=0 -k rootcmd' >> /etc/audit/rules.d/50-identity.rules", "augenrules --load"],
    partial=[["sed -i 's|/etc/shadows|/etc/shadow|' /etc/audit/rules.d/50-identity.rules", "augenrules --load"],
             ["auditctl -w /etc/gshadow -p wa -k identity", "auditctl -w /etc/sudoers -p wa -k sudoers", "auditctl -w /etc/sudoers.d/ -p wa -k sudoers",
              "auditctl -a always,exit -F arch=b64 -S execve -F euid=0 -k rootcmd"]],
    limits=["auditctl is modelled for watch rules (-w -p -k) and syscall rules (-a -S -F -k) with a subset of syscalls and fields; a watch needs an existing path, as in the kernel.",
            "augenrules builds /etc/audit/audit.rules from rules.d and loads it line by line, stopping at the first error; error texts follow the real tool where its format is known.",
            "No audit events are generated: ausearch -k is not modelled for these rules."],
))


# =========================================================================== 13: sysctl hardening that survives a reboot (override order trap)
SYSCTL_TARGET = {"net.ipv4.ip_forward": "0", "net.ipv4.conf.all.accept_redirects": "0", "net.ipv4.conf.default.accept_redirects": "0",
                 "net.ipv4.conf.all.send_redirects": "0", "net.ipv4.conf.all.rp_filter": "1", "net.ipv4.conf.all.log_martians": "1",
                 "kernel.dmesg_restrict": "1", "kernel.sysrq": "0"}
SYSCTL_BOOT = {"net.ipv4.ip_forward": "0", "net.ipv4.conf.all.accept_redirects": "1", "net.ipv4.conf.default.accept_redirects": "1",
               "net.ipv4.conf.all.send_redirects": "1", "net.ipv4.conf.all.rp_filter": "0", "net.ipv4.conf.all.log_martians": "0",
               "kernel.dmesg_restrict": "0", "kernel.sysrq": "1", "vm.swappiness": "60", "net.core.somaxconn": "128",
               "kernel.randomize_va_space": "2", "fs.protected_symlinks": "1", "net.ipv4.tcp_syncookies": "1"}
SYSCTL_KEEP = {"vm.swappiness": "10", "net.core.somaxconn": "4096", "kernel.randomize_va_space": "2", "fs.protected_symlinks": "1",
               "net.ipv4.tcp_syncookies": "1"}


def _sc_setup(state):
    mkdir(state, "/etc/sysctl.d", "755", "root")
    mkdir(state, "/usr/lib/sysctl.d", "755", "root")
    mkfile(state, "/usr/lib/sysctl.d/10-default-yama-scope.conf", "kernel.yama.ptrace_scope = 0\n", "644")
    mkfile(state, "/etc/sysctl.d/10-db.conf", "# database tuning (do not remove)\nvm.swappiness = 10\nnet.core.somaxconn = 4096\n", "644")
    mkfile(state, "/etc/sysctl.d/99-zz-legacy-router.conf", "# imported from the NAT gateway image of 2019\nnet.ipv4.ip_forward = 1\n", "644")
    mkfile(state, "/etc/sysctl.conf", "# System default settings live in /usr/lib/sysctl.d/00-system.conf.\n", "644")
    RH(state)["sysctl"] = {"boot": dict(SYSCTL_BOOT, **{"kernel.yama.ptrace_scope": "0"}), "runtime": {}}
    RH(state)["sysctl"]["runtime"] = dict(lw_rhel.sysctl_persisted(state))
    mkfile(state, "/root/HARDENING-TICKET.txt", "Kernel baseline KB-12: net.ipv4.ip_forward=0, accept_redirects=0 (all and default), send_redirects=0, rp_filter=1, log_martians=1 "
           "(net.ipv4.conf.all.*), kernel.dmesg_restrict=1, kernel.sysrq=0. Must be live now AND after a reboot. "
           "Do not remove the database tuning in /etc/sysctl.d/10-db.conf.\n", "644")


def _sc_rt(state):
    return RH(state)["sysctl"]["runtime"]


def _sc_t1(state):
    rt = _sc_rt(state)
    for k, v in SYSCTL_TARGET.items():
        if rt.get(k) != v:
            return False, f"{k} is {rt.get(k)} in the running kernel, expected {v} (sysctl {k})"
    return True, ""


def _sc_t2(state):
    per = lw_rhel.sysctl_persisted(state)
    for k, v in SYSCTL_TARGET.items():
        if k != "net.ipv4.ip_forward" and per.get(k) != v:
            return False, f"after a reboot {k} would be {per.get(k)}: it is not set in any /etc/sysctl.d file"
    return True, ""


def _sc_t3(state):
    per = lw_rhel.sysctl_persisted(state)
    if per.get("net.ipv4.ip_forward") != "0":
        for f in reversed(lw_rhel.sysctl_files(state)):
            if any(k == "net.ipv4.ip_forward" and v == "1" for k, v, _s in lw_rhel._sysctl_pairs(state, f)):  # noqa: SLF001
                return False, f"{f} is read after your settings and sets net.ipv4.ip_forward back to 1 on every boot (files apply in name order)"
        return False, "net.ipv4.ip_forward would not be 0 after a reboot"
    return True, ""


def _sc_t4(state):
    if not (_sc_t1(state)[0] and _sc_t2(state)[0] and _sc_t3(state)[0]):
        return False, "runtime and persistent settings must both be right first"
    per = lw_rhel.sysctl_persisted(state)
    drift = [k for k, v in _sc_rt(state).items() if per.get(k) != v]
    return not drift, f"{drift[0]} differs between the running kernel and the persistent files (re-apply with sysctl --system)" if drift else ""


def _sc_constraint(state):
    per, rt = lw_rhel.sysctl_persisted(state), _sc_rt(state)
    for k, v in SYSCTL_KEEP.items():
        if per.get(k) != v or rt.get(k) != v:
            return False, f"{k} no longer has its required value {v} (database tuning or a safe default was disturbed)"
    return True, ""


register(Lab(
    slug="lx-sysctl-hardening-persist", tech="linux", title="Kernel Hardening That Reverts After Reboot: Late sysctl.d File Wins",
    difficulty="medium", minutes=30, xp=300, priority="High",
    summary="Apply a sysctl baseline live and persistently, and find the legacy file that re-enables IP forwarding at boot.",
    ticket="/root/HARDENING-TICKET.txt (KB-12) lists the kernel settings. A previous attempt used sysctl -w only. Make it right now and after a reboot without losing the database tuning.",
    symptom="`sysctl net.ipv4.ip_forward net.ipv4.conf.all.accept_redirects kernel.sysrq` shows insecure values; /etc/sysctl.d contains a file named 99-zz-legacy-router.conf.",
    objectives=["Set the baseline in the running kernel",
                "Persist it in a file under /etc/sysctl.d",
                "Find why ip_forward would be 1 again after a reboot and remove that cause",
                "Re-apply with sysctl --system so runtime equals persistent and keep the database tuning"],
    hints=[(0, "`sysctl NAME` reads, `sysctl -w NAME=VALUE` writes the running kernel only (lost on reboot). The list in the ticket has eight settings."),
           (10, "Persist them in /etc/sysctl.d/99-hardening.conf, one `key = value` per line, and apply with `sysctl --system`, which prints every file it reads in order."),
           (25, "Files in /usr/lib/sysctl.d, /run/sysctl.d and /etc/sysctl.d are applied sorted by file NAME and the last value wins: 99-zz-legacy-router.conf sorts after 99-hardening.conf and sets net.ipv4.ip_forward = 1."),
           (40, "Remove that line from 99-zz-legacy-router.conf (or name your file so it sorts last), then `sysctl --system` again. Leave 10-db.conf alone: swappiness and somaxconn are needed."),
           (60, "write the eight keys to /etc/sysctl.d/99-hardening.conf; sed -i '/ip_forward/d' /etc/sysctl.d/99-zz-legacy-router.conf; sysctl --system; sysctl net.ipv4.ip_forward.")],
    solution="Put the eight KB-12 settings in /etc/sysctl.d/99-hardening.conf, delete the net.ipv4.ip_forward = 1 line from 99-zz-legacy-router.conf, run sysctl --system.",
    tags=["sysctl", "sysctl.d", "kernel-hardening", "ip_forward", "persistence", "sysctl --system"],
    learn=["Runtime vs persistent kernel parameters", "sysctl.d ordering (last file wins)", "sysctl --system", "Verifying what a reboot would load"],
    setup=_sc_setup,
    tasks=[Task("t1", "The running kernel has all eight baseline values", _sc_t1),
           Task("t2", "The seven non-forwarding settings are persisted in /etc/sysctl.d", _sc_t2),
           Task("t3", "net.ipv4.ip_forward would be 0 after a reboot", _sc_t3),
           Task("t4", "Runtime and persistent configuration agree (sysctl --system applied)", _sc_t4)],
    constraint_text="The database tuning and the other safe defaults (swappiness, somaxconn, ASLR, protected_symlinks, syncookies) are unchanged",
    constraint=_sc_constraint,
    fix=["printf 'net.ipv4.conf.all.accept_redirects = 0\\nnet.ipv4.conf.default.accept_redirects = 0\\nnet.ipv4.conf.all.send_redirects = 0\\nnet.ipv4.conf.all.rp_filter = 1\\n"
         "net.ipv4.conf.all.log_martians = 1\\nkernel.dmesg_restrict = 1\\nkernel.sysrq = 0\\nnet.ipv4.ip_forward = 0\\n' > /etc/sysctl.d/99-hardening.conf",
         "sed -i '/ip_forward/d' /etc/sysctl.d/99-zz-legacy-router.conf", "sysctl --system"],
    partial=[["sysctl -w net.ipv4.ip_forward=0 net.ipv4.conf.all.accept_redirects=0 net.ipv4.conf.default.accept_redirects=0 net.ipv4.conf.all.send_redirects=0 "
              "net.ipv4.conf.all.rp_filter=1 net.ipv4.conf.all.log_martians=1 kernel.dmesg_restrict=1 kernel.sysrq=0"],
             ["printf 'net.ipv4.conf.all.accept_redirects = 0\\nnet.ipv4.conf.default.accept_redirects = 0\\nnet.ipv4.conf.all.send_redirects = 0\\nnet.ipv4.conf.all.rp_filter = 1\\n"
              "net.ipv4.conf.all.log_martians = 1\\nkernel.dmesg_restrict = 1\\nkernel.sysrq = 0\\nnet.ipv4.ip_forward = 0\\n' > /etc/sysctl.d/99-hardening.conf", "sysctl --system"]],
    limits=["sysctl is modelled for a fixed list of parameters (the baseline plus a few defaults): reads, -w, -p, --system and -a; unknown keys fail like the real tool.",
            "`sysctl --system` reads /usr/lib/sysctl.d, /run/sysctl.d, /etc/sysctl.d (same file name in /etc overrides /usr/lib) in name order, then /etc/sysctl.conf.",
            "There is no real reboot: what a reboot would load is computed from the same files and shown only to the grader."],
))


# =========================================================================== 14: least-privilege sudoers for an on-call group
def _su_setup(state):
    add_group(state, "oncall")
    add_user(state, "priya", groups=("oncall",))
    add_user(state, "tom", groups=("oncall",))
    add_user(state, "payments", system=True)
    mkfile(state, "/etc/sudoers", "Defaults    env_reset\nroot    ALL=(ALL)       ALL\n%wheel  ALL=(ALL)       ALL\n#includedir /etc/sudoers.d\n", "440", "root")
    mkdir(state, "/etc/sudoers.d", "750", "root")
    mkfile(state, "/etc/sudoers.d/oncall", "%oncall ALL=(ALL) ALL\n", "440", "root")
    add_unit(state, "payments", "[Unit]\nDescription=Payments service\n\n[Service]\nType=simple\nUser=payments\nExecStart=/usr/bin/sleep infinity\n\n[Install]\nWantedBy=multi-user.target\n",
             enabled="enabled")
    start_unit(state, "payments")
    mkfile(state, "/root/ONCALL-ACCESS.txt", "On-call engineers (group oncall: priya, tom) may restart and check the payments service and read its journal as root without a password: "
           "systemctl restart payments, systemctl status payments, journalctl -u payments. Nothing else. A copy of the wheel rule (ALL=(ALL) ALL) was pasted for them: that is too much.\n", "644")
    remember(state, "sudoers", sha(state, "/etc/sudoers"))


def _su_run(state, user, argv, run_as="root"):
    return lw_sec.sudo_decision(state, user, argv, run_as)


ALLOWED = [["/usr/bin/systemctl", "restart", "payments"], ["/usr/bin/systemctl", "status", "payments"], ["/usr/bin/journalctl", "-u", "payments"]]
FORBIDDEN = [["/bin/bash"], ["su", "-"], ["vi", "/etc/shadow"], ["/usr/bin/systemctl", "restart", "sshd"], ["/usr/bin/systemctl", "edit", "payments"]]
PINNED = [["/usr/bin/systemctl", "restart", "payments", "sshd"], ["/usr/bin/systemctl", "stop", "payments"], ["/usr/bin/systemctl", "restart", "payments.service", "--now"],
          ["/usr/bin/journalctl", "-u", "sshd"]]


def _su_t1(state):
    for u in ("priya", "tom"):
        for argv in ALLOWED:
            ok_, nopw, _r = _su_run(state, u, argv)
            if not ok_:
                return False, f"{u} may not run `{' '.join(argv)}` as root"
            if not nopw:
                return False, f"{u} is asked for a password for `{' '.join(argv)}` (the ticket wants NOPASSWD for these)"
    return True, ""


def _su_t2(state):
    for u in ("priya", "tom"):
        for argv in FORBIDDEN:
            if _su_run(state, u, argv)[0]:
                return False, f"{u} can still run `{' '.join(argv)}` as root"
    return True, ""


def _su_t3(state):
    errs = lw_sec.sudoers_syntax_errors(state)
    if errs:
        return False, f"{errs[0][0]} line {errs[0][1]}: syntax error"
    for f in lw_sec.sudoers_files(state):
        if f != "/etc/sudoers" and mode_of(state, f)[-3:] != "440":
            return False, f"{f} has mode {mode_of(state, f)[-3:]}, sudoers drop-ins must be 0440"
    return True, ""


def _su_t4(state):
    if not (_su_t1(state)[0] and _su_t2(state)[0]):
        return False, "grant the three commands and remove the broad rule first"
    for u in ("priya", "tom"):
        for argv in PINNED:
            if _su_run(state, u, argv)[0]:
                return False, f"{u} can run `{' '.join(argv)}`: the rule matches more than the exact command lines in the ticket (avoid * wildcards)"
    return True, ""


def _su_constraint(state):
    if sha(state, "/etc/sudoers") != recall(state, "sudoers"):
        return False, "/etc/sudoers was edited; the change belongs in a drop-in"
    if not _su_run(state, "root", ["/bin/bash"])[0]:
        return False, "root lost sudo"
    return True, ""


register(Lab(
    slug="lx-sudoers-oncall-least-priv", tech="linux", title="On-Call Group Has a Copy of the wheel Rule: Reduce It to Three Exact Commands",
    difficulty="medium", minutes=25, xp=250, priority="High",
    summary="Replace a blanket sudo rule with a Cmnd_Alias of exact command lines, NOPASSWD, valid syntax and mode, and no wildcard that widens it.",
    ticket="/root/ONCALL-ACCESS.txt: group oncall gets exactly three commands as root without a password; the pasted ALL=(ALL) ALL rule must go. Use a drop-in, validate it, leave /etc/sudoers alone.",
    symptom="`sudo -l -U priya` shows `(ALL) ALL`: on-call engineers have a full root shell.",
    objectives=["Read the current rule with sudo -l -U and find the file that grants it",
                "Grant only systemctl restart/status payments and journalctl -u payments, NOPASSWD, to %oncall",
                "Make sure extra arguments (another unit, another verb, a wildcard) are refused",
                "Validate with visudo -c and keep mode 0440"],
    hints=[(0, "`sudo -l -U priya` (as root) lists what priya may do; `grep -r oncall /etc/sudoers.d` finds the file: /etc/sudoers.d/oncall holds `%oncall ALL=(ALL) ALL`."),
           (10, "Rewrite that drop-in with a Cmnd_Alias: `Cmnd_Alias PAYMENTS = /usr/bin/systemctl restart payments, /usr/bin/systemctl status payments, /usr/bin/journalctl -u payments` and `%oncall ALL=(root) NOPASSWD: PAYMENTS`."),
           (25, "Pin the arguments exactly. `/usr/bin/systemctl restart *` would let them restart sshd or add other units; sudoers matches the whole command line when no wildcard is used."),
           (40, "Check syntax with `visudo -c` (and `visudo -cf /etc/sudoers.d/oncall`); the file must stay mode 0440 owned by root."),
           (60, "write /etc/sudoers.d/oncall with the Cmnd_Alias and the %oncall NOPASSWD rule; chmod 0440 /etc/sudoers.d/oncall; visudo -c; sudo -l -U priya.")],
    solution="Replace /etc/sudoers.d/oncall with Cmnd_Alias PAYMENTS (exact restart/status payments and journalctl -u payments) and %oncall ALL=(root) NOPASSWD: PAYMENTS, mode 0440, checked with visudo -c.",
    tags=["sudoers", "visudo", "Cmnd_Alias", "NOPASSWD", "least-privilege", "sudo -l", "privilege-escalation"],
    learn=["Reading sudo -l", "Cmnd_Alias and exact command lines", "Why wildcards in sudoers widen access", "visudo -c and drop-in modes"],
    setup=_su_setup,
    tasks=[Task("t1", "oncall may run the three payments commands as root without a password", _su_t1),
           Task("t2", "oncall cannot get a root shell or run other privileged commands", _su_t2),
           Task("t3", "The sudoers files parse and drop-ins are mode 0440", _su_t3),
           Task("t4", "The rule matches only the exact command lines (no extra units, verbs or wildcards)", _su_t4)],
    constraint_text="/etc/sudoers is unchanged and root keeps sudo",
    constraint=_su_constraint,
    fix=["printf 'Cmnd_Alias PAYMENTS = /usr/bin/systemctl restart payments, /usr/bin/systemctl status payments, /usr/bin/journalctl -u payments\\n%%oncall ALL=(root) NOPASSWD: PAYMENTS\\n' > /etc/sudoers.d/oncall",
         "chmod 0440 /etc/sudoers.d/oncall", "visudo -c"],
    partial=[["rm -f /etc/sudoers.d/oncall"],
             ["printf '%%oncall ALL=(root) NOPASSWD: /usr/bin/systemctl restart *, /usr/bin/systemctl status *, /usr/bin/journalctl -u *\\n' > /etc/sudoers.d/oncall"]],
    limits=["sudoers is parsed with the user-spec grammar (aliases, tags, runas, negation, last match wins); Defaults entries are accepted but not evaluated.",
            "Command matching follows sudoers(5) for exact arguments, a trailing * and directories; regular-expression and sudoedit specs are not modelled.",
            "The commands are decided by policy; sudo -l shows the matching rules, and no PAM or password prompt is simulated."],
))


# =========================================================================== 15: SSH public-key login refused (StrictModes, wrapped key, SELinux label)
KEY_CI = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAICiRunnerLabKeyBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"
KEY_LAPTOP = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIDeployLaptopLabKey00000000000000000000000000"
CI_KEY_FILE = "/root/ci/id_ed25519"


def _sk_setup(state):
    add_user(state, "deploy")
    _sshd_world(state)
    mkdir(state, "/root/ci", "700", "root")
    mkfile(state, CI_KEY_FILE, _FAKE_KEY, "600", "root")
    mkfile(state, CI_KEY_FILE + ".pub", KEY_CI + " deploy@ci\n", "644", "root")
    blob = KEY_CI.split()[1]
    wrapped = f"{KEY_CI.split()[0]} {blob[:34]}\n{blob[34:]} deploy@ci\n"
    mkdir(state, "/home/deploy/.ssh", "700", "deploy", "deploy")
    mkfile(state, "/home/deploy/.ssh/authorized_keys", KEY_LAPTOP + " deploy@laptop\n" + wrapped, "664", "root", "root", label="tmp_t")
    state.vfs["/home/deploy"].update({"mode": "775", "owner": "deploy", "group": "deploy"})
    mkfile(state, "/root/CI-ACCESS.txt", "The CI runner logs in as deploy with /root/ci/id_ed25519 (public half /root/ci/id_ed25519.pub): "
           "test with ssh -i /root/ci/id_ed25519 deploy@localhost id. It is refused. The laptop key of deploy must keep working and sshd_config must not be loosened (no StrictModes no).\n", "644")
    remember(state, "sshd_cfg", sha(state, "/etc/ssh/sshd_config"))


AK = "/home/deploy/.ssh/authorized_keys"


def _sk_t1(state):
    for p, what in (("/home/deploy", "home directory"), ("/home/deploy/.ssh", "~/.ssh"), (AK, "authorized_keys")):
        if owner_of(state, p)[0] != "deploy":
            return False, f"{what} is owned by {owner_of(state, p)[0]}, not deploy"
        if int(mode_of(state, p)[-3:], 8) & 0o022:
            return False, f"{what} has mode {mode_of(state, p)[-3:]}: group- or world-writable paths make sshd refuse the key (StrictModes)"
    return True, ""


def _sk_t2(state):
    lines = [l for l in (state.read_file(AK) or "").splitlines() if l.strip()]
    blob = KEY_CI.split()[1]
    if not any(l.split()[0] == "ssh-ed25519" and len(l.split()) >= 2 and l.split()[1] == blob for l in lines):
        return False, "authorized_keys has no line with the complete CI public key (the pasted key is split over two lines)"
    bad = [l for l in lines if l.split()[0] not in ("ssh-ed25519", "ssh-rsa") or len(l.split()) < 2]
    return not bad, f"a malformed line remains in authorized_keys: {bad[0][:40]}" if bad else ""


def _sk_t3(state):
    t = lw_sec.actual_type(state, AK)
    return t == "ssh_home_t", f"authorized_keys is labelled {t} (copied from /tmp); sshd_t can only read ssh_home_t (restorecon -R ~/.ssh)"


def _sk_t4(state):
    okk, why = lw_rhel.ssh_login_check(state, "deploy", CI_KEY_FILE)
    return okk, "ssh -i /root/ci/id_ed25519 deploy@localhost: " + why.splitlines()[-1] if not okk else ""


def _sk_constraint(state):
    if KEY_LAPTOP.split()[1] not in (state.read_file(AK) or ""):
        return False, "the existing deploy@laptop key was removed"
    if sha(state, "/etc/ssh/sshd_config") != recall(state, "sshd_cfg"):
        return False, "sshd_config was edited; the fix belongs to the files and labels, not to StrictModes"
    if int(mode_of(state, "/home/deploy")[-1]) & 2:
        return False, "the home directory was made world-writable"
    return True, ""


register(Lab(
    slug="lx-ssh-key-auth-refused", tech="linux", title="CI Key Refused for deploy: Loose Modes, a Wrapped Key and the Wrong SELinux Label",
    difficulty="medium", minutes=30, xp=300, priority="Medium",
    summary="Diagnose three independent reasons sshd ignores a valid public key and fix each without loosening sshd_config.",
    ticket="/root/CI-ACCESS.txt: the CI runner cannot log in as deploy. The laptop key still works and sshd_config must not be loosened.",
    symptom="`ssh -i /root/ci/id_ed25519 deploy@localhost id` answers `Permission denied (publickey,gssapi-keyex,gssapi-with-mic)`; /var/log/secure has `bad ownership or modes`.",
    objectives=["Read /var/log/secure and audit.log to find why sshd refuses the key",
                "Fix ownership and modes of the home directory, ~/.ssh and authorized_keys",
                "Put the complete CI public key on one line and keep the laptop key",
                "Restore the SELinux label and test the login"],
    hints=[(0, "`tail /var/log/secure`: `Authentication refused: bad ownership or modes for directory /home/deploy`. sshd (StrictModes) rejects paths that group or others can write."),
           (10, "`ls -ld /home/deploy /home/deploy/.ssh /home/deploy/.ssh/authorized_keys`: the home is 775 and authorized_keys is 664 and owned by root. Use `chmod 755 /home/deploy`, `chmod 600 ...authorized_keys` and `chown deploy:deploy`."),
           (25, "`cat /home/deploy/.ssh/authorized_keys`: the CI key was pasted wrapped over two lines, so sshd sees a truncated key. Rebuild the file from /root/ci/id_ed25519.pub and keep the deploy@laptop line (`grep deploy@laptop`)."),
           (40, "After the file is right, `ls -Z` / `ausearch -m avc` show authorized_keys carries tmp_t from the copy: `restorecon -R /home/deploy/.ssh` gives it ssh_home_t."),
           (60, "grep deploy@laptop authorized_keys > /tmp/ak.new; cat /root/ci/id_ed25519.pub >> /tmp/ak.new; cat /tmp/ak.new > authorized_keys; chown deploy:deploy; chmod 600; chmod 755 /home/deploy; restorecon -R /home/deploy/.ssh; ssh -i /root/ci/id_ed25519 deploy@localhost id.")],
    solution="chmod 755 /home/deploy, chown deploy:deploy and chmod 600 authorized_keys, rebuild authorized_keys with the laptop key plus the unwrapped CI public key, restorecon -R /home/deploy/.ssh.",
    tags=["ssh", "authorized_keys", "StrictModes", "restorecon", "selinux", "permissions", "chmod"],
    learn=["StrictModes and directory modes", "authorized_keys format (one key per line)", "SELinux labels for ~/.ssh", "Testing key login with ssh -i"],
    setup=_sk_setup,
    tasks=[Task("t1", "Home, ~/.ssh and authorized_keys belong to deploy and are not group- or world-writable", _sk_t1),
           Task("t2", "authorized_keys has the complete CI public key on one line", _sk_t2),
           Task("t3", "authorized_keys has the SELinux type ssh_home_t", _sk_t3),
           Task("t4", "ssh -i /root/ci/id_ed25519 deploy@localhost succeeds", _sk_t4)],
    constraint_text="The deploy@laptop key is kept, sshd_config is unchanged (StrictModes stays on) and the home directory is not world-writable",
    constraint=_sk_constraint,
    fix=["grep deploy@laptop /home/deploy/.ssh/authorized_keys > /tmp/ak.new", "cat /root/ci/id_ed25519.pub >> /tmp/ak.new",
         "cat /tmp/ak.new > /home/deploy/.ssh/authorized_keys", "chown deploy:deploy /home/deploy/.ssh/authorized_keys",
         "chmod 600 /home/deploy/.ssh/authorized_keys", "chmod 755 /home/deploy", "restorecon -R /home/deploy/.ssh"],
    partial=[["chmod 755 /home/deploy", "chmod 600 /home/deploy/.ssh/authorized_keys", "chown deploy:deploy /home/deploy/.ssh/authorized_keys"],
             ["grep deploy@laptop /home/deploy/.ssh/authorized_keys > /tmp/ak.new", "cat /root/ci/id_ed25519.pub >> /tmp/ak.new",
              "cat /tmp/ak.new > /home/deploy/.ssh/authorized_keys", "restorecon -R /home/deploy/.ssh"]],
    limits=["The login is a policy check (sshd running, public-key auth on, AllowGroups/Users, StrictModes on ownership and modes, SELinux label, key match); no cryptography or network is involved.",
            "Only ed25519 and RSA key lines are understood; options such as command= and from= are not evaluated.",
            "SELinux is modelled as file types; the ssh_home_t rule for ~/.ssh is the only label this lab needs."],
))


# the slugs of the certification-track labs in this module family (tests and catalogue checks iterate them)
CERT_LAB_SLUGS = (
    "lx-rhsm-register-crb", "lx-sebool-persist-orders", "lx-ssh-port-2222-selinux", "lx-chrony-corp-ntp", "lx-nmcli-storage-profile",
    "lx-fw-zone-ops-source", "lx-podman-rootless-web", "lx-lvm-grow-xfs-ext4", "lx-unit-envfile-dropin", "lx-ir-trojaned-curl-suid",
    "lx-sshd-hardening-dropin", "lx-auditd-identity-rules", "lx-sysctl-hardening-persist", "lx-sudoers-oncall-least-priv", "lx-ssh-key-auth-refused",
)
