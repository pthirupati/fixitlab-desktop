"""Forward Deployed Engineering (scenarios/fde): the two labs that happen on a customer's Linux host.

Same contract as linux_labs.py: graded on the host's state, never on a marker.
"""
from __future__ import annotations

from . import lw_fs, lw_net, lw_sys
from .linux_labs import (GIB, Lab, Task, _logrotate_covers, add_unit, add_user, children, file_bytes, lx, mkdir, mkfile,
                         mode_of, node, owner_of, recall, register, remember, set_fs, sha, start_unit)


def _loaded_service(state, unit: str) -> dict:
    """The [Service] section systemd is running with (what was loaded, which may differ from the files on disk)."""
    sections, err = lw_sys.parse_unit(lw_sys.sd(state)["loaded"].get(unit, ""))
    return {} if err else sections.get("Service", {})


def _reloaded(state, unit: str) -> bool:
    _path, disk = lw_sys.disk_unit(state, unit)
    return (disk or "") == lw_sys.sd(state)["loaded"].get(unit, "")


def _running(state, unit: str) -> bool:
    svc = state.services.get(unit)
    return bool(svc and svc.active == "active")


def _last(section: dict, key: str, default: str = "") -> str:
    return (section.get(key) or [default])[-1]


def _environment(section: dict) -> dict:
    env = {}
    for line in section.get("Environment", []):
        for item in line.split():
            key, sep, value = item.strip('"').partition("=")
            if sep:
                env[key] = value
    return env


# =========================================================================== Cascade Clinics: install the extractor
UNIT = "/etc/systemd/system/extractor.service"
ENV_FILE = "/etc/extractor/extractor.env"
DATA_DIR = "/var/lib/extractor"
TOKEN = "API_TOKEN=cc-7f3a91d2e5b84c06"


def _ex_setup(state):
    mkdir(state, "/opt/extractor/bin", "755", "root")
    mkdir(state, "/etc/extractor", "755", "root")
    mkdir(state, DATA_DIR, "755", "root")
    mkfile(state, "/opt/extractor/bin/extractor", "#!/bin/bash\n# document extraction service (offline build)\nexec sleep infinity\n", "755", "root")
    mkfile(state, ENV_FILE, f"LISTEN_PORT=8443\nDATA_DIR={DATA_DIR}\n{TOKEN}\n", "644", "root")
    mkfile(state, "/etc/extractor/INSTALL.md",
           "Cascade Clinics installation standard\n"
           "- The service runs as its own system account 'extractor' (no login shell). Never as root.\n"
           f"- Settings and the API token are in {ENV_FILE}. Only root may read that file.\n"
           f"- The service account owns {DATA_DIR}; nobody else may write there.\n"
           "- It starts at boot and listens on 8443/tcp. Open that port and nothing else, permanently.\n", "644", "root")
    add_unit(state, "firewalld", "[Unit]\nDescription=firewalld - dynamic firewall daemon\n\n[Service]\nType=simple\nExecStart=/usr/sbin/firewalld --nofork\n\n"
             "[Install]\nWantedBy=multi-user.target\n", active="active", enabled="enabled", path="/usr/lib/systemd/system/firewalld.service")
    add_unit(state, "extractor", "[Unit]\nDescription=Cascade document extractor\nAfter=network.target\n\n[Service]\nType=simple\nUser=root\n"
             "EnvironmentFile=/etc/extractor/extractor.conf\nExecStart=/opt/extractor/bin/extractor\nRestart=on-failure\n\n"
             "[Install]\nWantedBy=multi-user.target\n", enabled="disabled")
    start_unit(state, "extractor")
    fw = lw_net.fw(state)
    remember(state, "fw_services", sorted(f"{z}:{s}" for z, v in fw["perm"].items() for s in v["services"]))
    remember(state, "fw_zone", fw["default_zone"])


def _ex_t1(state):
    if not _running(state, "extractor"):
        return False, "extractor is not running"
    user = _last(_loaded_service(state, "extractor"), "User", "root")
    if user != "extractor":
        return False, f"the running service uses User={user}"
    account = state.users.get("extractor")
    if account is None or account.uid >= 1000 or not account.shell.endswith(("nologin", "false")):
        return False, "'extractor' must be a system account without a login shell"
    if not _reloaded(state, "extractor"):
        return False, "the unit changed on disk but systemd has not reloaded it"
    return True, ""


def _ex_t2(state):
    if node(state, ENV_FILE) is None:
        return False, f"{ENV_FILE} does not exist"
    if owner_of(state, ENV_FILE)[0] != "root" or mode_of(state, ENV_FILE)[-3:] not in ("600", "400"):
        return False, f"{ENV_FILE} is {owner_of(state, ENV_FILE)[0]} {mode_of(state, ENV_FILE)}; others can read the token"
    if _last(_loaded_service(state, "extractor"), "EnvironmentFile") != ENV_FILE:
        return False, "the service does not load its settings from that file"
    return True, ""


def _ex_t3(state):
    owner = owner_of(state, DATA_DIR)[0]
    if owner != "extractor":
        return False, f"{DATA_DIR} is owned by {owner}"
    mode = int(mode_of(state, DATA_DIR)[-3:], 8)
    if mode & 0o022:
        return False, f"{DATA_DIR} is writable by group or others"
    if not mode & 0o200:
        return False, f"the owner cannot write to {DATA_DIR}"
    return True, ""


def _ex_t4(state):
    svc = state.services.get("extractor")
    return bool(svc and svc.enabled == "enabled"), "extractor will not start after a reboot"


def _ex_t5(state):
    fw = lw_net.fw(state)
    zone = fw["default_zone"]
    if "8443/tcp" not in fw["run"][zone]["ports"]:
        return False, "8443/tcp is not open in the running firewall"
    if "8443/tcp" not in fw["perm"][zone]["ports"]:
        return False, "8443/tcp is open now but will be gone after a reload"
    return True, ""


def _ex_constraint(state):
    if not _running(state, "firewalld"):
        return False, "firewalld was stopped"
    fw = lw_net.fw(state)
    if fw["default_zone"] != recall(state, "fw_zone"):
        return False, "the default firewall zone was changed"
    for label in ("run", "perm"):
        extra = sorted({p for v in fw[label].values() for p in v["ports"]} - {"8443/tcp"})
        if extra:
            return False, "more than the agreed port was opened: " + ", ".join(extra)
    added = sorted(set(f"{z}:{s}" for z, v in fw["perm"].items() for s in v["services"]) - set(recall(state, "fw_services")))
    if added:
        return False, "extra firewall services were opened: " + ", ".join(added)
    if TOKEN not in (state.read_file(ENV_FILE) or ""):
        return False, "the API token was removed or changed"
    return True, ""


register(Lab(
    slug="fde-extractor-service-clinic", tech="fde", title="Install Cascade's extractor service to their standard",
    difficulty="hard", minutes=40, xp=320, priority="High",
    summary="Bring a failed vendor install up as an unprivileged service with a protected token, owned data, boot start and one open port.",
    ticket="The extractor was copied onto Cascade's offline server and does not start. Their security team will reject anything that "
           "runs as root or leaves the API token readable. Their installation standard is in /etc/extractor/INSTALL.md.",
    symptom="systemctl status extractor shows a failed unit; the clinic's application cannot reach port 8443.",
    objectives=["Find why the service does not start from systemd's own messages",
                "Run it as its own system account with the settings file it actually has",
                "Protect the token, give the account its data directory, enable the unit and open only the agreed port"],
    hints=[(0, "`systemctl status extractor` and `journalctl -u extractor` show the first failure. Read /etc/extractor/INSTALL.md before changing anything."),
           (10, "The unit /etc/systemd/system/extractor.service names an EnvironmentFile that does not exist. Compare it with `ls -l /etc/extractor`."),
           (25, "Create the account with `useradd -r -s /sbin/nologin extractor`, set User=extractor in the unit, then `systemctl daemon-reload`."),
           (40, "The token file is world readable: systemd reads EnvironmentFile as root, so `chmod 600` is enough. `chown` the data directory to the service account."),
           (60, "Fix EnvironmentFile and User, daemon-reload, chmod 600 /etc/extractor/extractor.env, chown extractor:extractor /var/lib/extractor, `systemctl enable --now extractor`, then `firewall-cmd --permanent --add-port=8443/tcp` and `firewall-cmd --reload`.")],
    solution="The unit pointed at a settings file that does not exist and ran as root. Create the system account, correct the unit, "
             "tighten the token file, hand over the data directory, enable the service and open 8443/tcp permanently.",
    tags=["fde", "systemd", "permissions", "service-accounts", "firewalld", "on-premises"],
    learn=["Read unit failures", "Least privilege for services", "Protect secrets in environment files", "Persistent firewall rules"],
    setup=_ex_setup,
    tasks=[Task("t1", "extractor is running as its own system account", _ex_t1),
           Task("t2", "The service loads its settings from a file only root can read", _ex_t2),
           Task("t3", "The service account owns the data directory and others cannot write to it", _ex_t3),
           Task("t4", "extractor starts at boot", _ex_t4),
           Task("t5", "8443/tcp is open now and after a firewall reload", _ex_t5)],
    constraint_text="The firewall is running with nothing else opened, and the API token is unchanged",
    constraint=_ex_constraint,
    fix=["useradd -r -s /sbin/nologin extractor",
         f"sed -i 's|^EnvironmentFile=.*|EnvironmentFile={ENV_FILE}|' {UNIT}",
         f"sed -i 's/^User=root/User=extractor/' {UNIT}",
         f"chmod 600 {ENV_FILE}",
         f"chown extractor:extractor {DATA_DIR}",
         "systemctl daemon-reload",
         "systemctl enable --now extractor",
         "firewall-cmd --permanent --add-port=8443/tcp",
         "firewall-cmd --reload"],
    partial=[[f"sed -i 's|^EnvironmentFile=.*|EnvironmentFile={ENV_FILE}|' {UNIT}", "systemctl daemon-reload", "systemctl enable --now extractor"],
             [f"chmod 600 {ENV_FILE}", "firewall-cmd --permanent --add-port=8443/tcp", "firewall-cmd --reload"]],
    damage=[["firewall-cmd --permanent --add-port=22222/tcp", "firewall-cmd --reload"]],
    limits=["The service is a stand-in program; what is graded is the host configuration around it.",
            "The host is one server without network access; no package installation is involved."],
))


# =========================================================================== Tidewater: the pilot broke overnight
ASSISTANT_LOG = "/var/log/assistant/assistant.log"
APPROVED = "http://10.20.0.40:8000"
MAIN_UNIT = "/etc/systemd/system/assistant.service"
DROPINS = "/etc/systemd/system/assistant.service.d"
DECISIONS = "/var/log/assistant-audit/decisions.log"


def _pi_setup(state):
    set_fs(state, "/var", "/dev/mapper/rhel-var", 20 * 1024 * 1024, 380_000, inodes=1_310_720, base_inodes=9_000)
    add_user(state, "assistant", system=True)
    mkdir(state, "/opt/assistant/bin", "755", "root")
    mkdir(state, "/etc/assistant", "755", "root")
    mkdir(state, "/var/log/assistant", "755", "assistant", "assistant")
    mkdir(state, "/var/log/assistant-audit", "750", "assistant", "assistant")
    mkdir(state, "/etc/logrotate.d", "755", "root")
    mkfile(state, "/opt/assistant/bin/assistant", "#!/bin/bash\n# pilot assistant API\nexec sleep infinity\n", "755", "root")
    mkfile(state, "/etc/assistant/deployment.md",
           "Tidewater pilot, approved configuration\n"
           f"- Model endpoint: {APPROVED}\n"
           "- Log level in production: INFO. Debug logs contain customer text.\n"
           "- Memory limit drop-in (limits.conf) was agreed with operations; keep it.\n"
           f"- {DECISIONS} is the decision record: retained, never rotated away or edited.\n", "644", "root")
    mkfile(state, ASSISTANT_LOG, "DEBUG prompt=... customer asked about outage at meter 4411\n", "640", "assistant", "assistant",
           size=int(17.6 * GIB))
    mkfile(state, DECISIONS, "2026-12-27T21:14:02Z decision=handover reason=no_evidence\n", "640", "assistant", "assistant")
    lx(state).setdefault("proc_profile", {})["assistant"] = {"cpu": 1.5, "mem": 3.0, "opens": [ASSISTANT_LOG]}
    mkdir(state, DROPINS, "755", "root")
    mkfile(state, f"{DROPINS}/limits.conf", "[Service]\nMemoryMax=2G\n", "644", "root")
    mkfile(state, f"{DROPINS}/debug.conf",
           "# temporary: troubleshooting before the steering meeting, remove afterwards\n[Service]\nEnvironment=LOG_LEVEL=DEBUG\n"
           "Environment=MODEL_ENDPOINT=http://10.20.0.99:8000\n", "644", "root")
    add_unit(state, "assistant", "[Unit]\nDescription=Tidewater pilot assistant\n\n[Service]\nType=simple\nUser=assistant\n"
             f"Environment=LOG_LEVEL=INFO\nEnvironment=MODEL_ENDPOINT={APPROVED}\nExecStart=/opt/assistant/bin/assistant\nRestart=always\n\n"
             "[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    # systemd has the drop-ins loaded: that is the configuration the running process was started with
    lw_sys.sd(state)["loaded"]["assistant"] = lw_sys.disk_unit(state, "assistant")[1]
    start_unit(state, "assistant")
    remember(state, "pid", list(lw_sys.sd(state)["pids"]["assistant"]))
    remember(state, "unit_sha", sha(state, MAIN_UNIT))
    remember(state, "limits_sha", sha(state, f"{DROPINS}/limits.conf"))
    remember(state, "decisions_sha", sha(state, DECISIONS))


def _pi_t1(state):
    env = _environment(_loaded_service(state, "assistant"))
    if env.get("MODEL_ENDPOINT") != APPROVED:
        return False, f"systemd's configuration still points at {env.get('MODEL_ENDPOINT')}"
    if env.get("LOG_LEVEL") != "INFO":
        return False, f"systemd's configuration has LOG_LEVEL={env.get('LOG_LEVEL')}"
    if not _reloaded(state, "assistant"):
        return False, "the files on disk differ from what systemd has loaded"
    return True, ""


def _pi_t2(state):
    if not _running(state, "assistant"):
        return False, "assistant is not running"
    if list(lw_sys.sd(state)["pids"].get("assistant", [])) == recall(state, "pid"):
        return False, "the running process is the one started with the old settings"
    ok_, why = _pi_t1(state)
    return ok_, "" if ok_ else "it was restarted, but not with the approved configuration: " + why


def _pi_t3(state):
    size, used, _avail, _it, _iu = lw_fs.fs_usage(state, "/var")
    pct = used * 100 / size
    return pct < 85, f"/var is {pct:.0f}% full"


def _pi_t4(state):
    ok_, why = _logrotate_covers(state, ASSISTANT_LOG)
    return ok_, why.replace("/var/log/app/api.log", ASSISTANT_LOG)


def _pi_constraint(state):
    if sha(state, MAIN_UNIT) != recall(state, "unit_sha"):
        return False, "assistant.service itself was edited; the approved unit must stay as delivered"
    if sha(state, f"{DROPINS}/limits.conf") != recall(state, "limits_sha"):
        return False, "the agreed memory limit drop-in was removed or changed"
    n = node(state, DECISIONS)
    if n is None or sha(state, DECISIONS) != recall(state, "decisions_sha"):
        return False, "the decision record was altered"
    for name in children(state, "/etc/logrotate.d"):
        if "/var/log/assistant-audit" in (state.read_file(f"/etc/logrotate.d/{name}") or ""):
            return False, "the decision record must not be put under rotation"
    if node(state, ASSISTANT_LOG) is not None and file_bytes(node(state, ASSISTANT_LOG)) > 20 * GIB:
        return False, "the log grew further"
    return True, ""


register(Lab(
    slug="fde-pilot-incident-tidewater", tech="fde", title="Tidewater's assistant gives old answers and the disk is filling",
    difficulty="hard", minutes=35, xp=320, priority="High",
    summary="Trace a leftover debugging override, restart onto the approved configuration and stop the log from filling the disk.",
    ticket="Since yesterday's troubleshooting session the pilot answers from last month's model and /var is nearly full. The unit "
           "file looks correct. The approved settings are in /etc/assistant/deployment.md. Restore them before the morning shift.",
    symptom="assistant is active, but it talks to the old model endpoint and writes debug logs; df shows /var about 90% full.",
    objectives=["Find the configuration systemd really uses, not only the unit file",
                "Remove the leftover override and restart so the process picks up the approved settings",
                "Free the space and put rotation on the application log without touching the decision record"],
    hints=[(0, "`systemctl cat assistant` prints the unit together with every drop-in. Compare the result with /etc/assistant/deployment.md."),
           (10, "Files under /etc/systemd/system/assistant.service.d/ override the unit, last assignment wins. Only one of the two drop-ins is a leftover."),
           (25, "After changing files: `systemctl daemon-reload`, then `systemctl restart assistant`. A reload alone does not change a running process."),
           (40, "`du -sh /var/log/*` finds the log. Write /etc/logrotate.d/assistant for /var/log/assistant/assistant.log with a size or daily trigger, rotate, compress and copytruncate."),
           (60, "rm the debug.conf drop-in, daemon-reload, restart assistant, create the logrotate rule, then `logrotate -f /etc/logrotate.d/assistant` and check `df -h /var`.")],
    solution="A debug drop-in left from troubleshooting overrode the endpoint and log level, and debug logging filled /var. Remove the "
             "drop-in, reload and restart, then rotate the application log.",
    tags=["fde", "systemd", "drop-ins", "logrotate", "incident"],
    learn=["systemctl cat and drop-in precedence", "Reload versus restart", "Rotate a live log", "Leave agreed settings and records alone"],
    setup=_pi_setup,
    tasks=[Task("t1", "systemd's configuration uses the approved endpoint and INFO logging", _pi_t1),
           Task("t2", "assistant has been restarted onto that configuration", _pi_t2),
           Task("t3", "/var is below 85% used", _pi_t3),
           Task("t4", "A valid logrotate policy covers the application log (rotate, compress, schedule)", _pi_t4)],
    constraint_text="The delivered unit, the memory limit and the decision record are unchanged",
    constraint=_pi_constraint,
    fix=[f"rm {DROPINS}/debug.conf",
         "systemctl daemon-reload",
         "systemctl restart assistant",
         "printf '/var/log/assistant/assistant.log {\\n    daily\\n    rotate 7\\n    compress\\n    missingok\\n    notifempty\\n    copytruncate\\n}\\n' > /etc/logrotate.d/assistant",
         "logrotate -f /etc/logrotate.d/assistant"],
    partial=[[f"rm {DROPINS}/debug.conf"], [f"rm {DROPINS}/debug.conf", "systemctl daemon-reload", "systemctl restart assistant"],
             ["truncate -s 0 /var/log/assistant/assistant.log"]],
    damage=[[f"rm {DROPINS}/limits.conf"]],
    limits=["Disk usage is computed from file sizes in the lab filesystem model.",
            "The assistant is a stand-in process; what is graded is its service configuration and logs."],
))
