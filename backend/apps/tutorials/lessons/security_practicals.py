"""Interview-style practical assessments: do it on the machine, then say why it matters and how you would explain it."""
from __future__ import annotations

import json

from apps.labs.provisioner.simulation import lw_net
from apps.labs.provisioner.simulation.linux_labs import add_unit, mkdir, mkfile, start_unit

from .base import Lesson, quiz, read, run, task
from .util import mode, service_is, text_of


def _all(*checks):
    def check(env):
        for test, why in checks:
            if not test(env):
                return False, why
        return True, ""
    return check


def _explain(text: str):
    return read("explain", "How to explain it", text)


# =========================================================================== 1: privilege escalation review
_TOOL = "/usr/local/bin/backup-tool"
_SUDO = "/etc/sudoers.d/deploy"
_JOB = "/opt/jobs/rotate.sh"


def _host_setup(env):
    s = env.state
    mkdir(s, "/opt/jobs", "755", "root")
    mkfile(s, _TOOL, "#!/bin/bash\necho backup\n", "4755")
    mkdir(s, "/etc/sudoers.d", "750", "root")
    mkfile(s, _SUDO, "deploy ALL=(ALL) NOPASSWD: ALL\n", "440")
    mkfile(s, _JOB, "#!/bin/bash\necho rotate\n", "777")
    mkfile(s, "/etc/cron.d/rotate", f"0 2 * * * root {_JOB}\n", "644")


def _no_suid(env):
    return _TOOL in env.state.vfs and mode(env, _TOOL) == "755"


def _narrow_sudo(env):
    text = text_of(env, _SUDO) or ""
    return "/usr/bin/systemctl restart webapp" in text and "NOPASSWD: ALL" not in text and "deploy" in text


HOST_REVIEW = Lesson(
    slug="security-practical-privilege-review", tech="Security", title="Practical interview: find the ways to root",
    level="advanced", minutes=25,
    summary="Audit a server for three privilege escalation paths, close them and explain each one.",
    simple="Find where an ordinary user could become administrator, and close each way without breaking the job it did.",
    analogy="Checking a building for the three unlocked doors into the manager's office.",
    why="Interviewers ask this because it shows whether you understand why a setting is dangerous.",
    words=(("SUID", "the program runs as its owner, whoever starts it"), ("sudoers", "who may run what as whom"),
           ("cron", "runs commands on a schedule")),
    diagram="flowchart LR\n  user[\"ordinary user\"] --> suid[\"SUID script\"] --> root\n  user --> sudo[\"sudo ALL\"] --> root\n  user --> cron[\"writable root job\"] --> root",
    parts=(("SUID bit", "lends the owner's rights", "any user acts as root"), ("sudo rule", "delegates one job", "delegates everything"),
           ("root cron job", "runs as root", "whoever edits the script is root")),
    failures=(("Job stops after hardening", "run it as the intended user", "grant the exact command"),
              ("Finding reappears", "check what installs the file", "fix it at the source")),
    real_world="Also check capabilities, service units, PATH in root scripts and group memberships.",
    setup=_host_setup,
    steps=(
        run("find", "Find SUID programs", "List SUID files under /usr/local.", ["find /usr/local -perm -4000"],
            [r"find\s+.*-perm"], how="A script or an unfamiliar program with SUID is a finding."),
        run("review", "Read the sudo rules and scheduled jobs", "Look at who may do what and what root runs.",
            [f"cat {_SUDO}", "cat /etc/cron.d/rotate", f"ls -l {_JOB}"], [r"cat\s+\S*sudoers", r"cat\s+\S*cron", r"ls\s+-l"],
            how="A job run by root from a file anyone can write is root for anyone."),
        task("suid", "Fix 1", f"Remove the SUID bit from {_TOOL}; keep it executable.", _all((_no_suid, "It should be mode 755.")),
             [f"chmod 755 {_TOOL}"], ["chmod 755"]),
        task("sudo", "Fix 2", "deploy only needs: systemctl restart webapp. Grant exactly that.",
             _all((_narrow_sudo, "Grant /usr/bin/systemctl restart webapp and nothing wider.")),
             [f"echo 'deploy ALL=(root) NOPASSWD: /usr/bin/systemctl restart webapp' > {_SUDO}"], ["Full path of the command."]),
        task("cron", "Fix 3", "Only root may change the script root runs.",
             _all((lambda e: mode(e, _JOB) in ("700", "750", "755"), "Others can still write it, or it no longer runs.")),
             [f"chmod 750 {_JOB}"], ["Remove write for group and others."]),
        quiz("why", "Why does it matter?", "Why is a world-writable script in root's cron worse than a world-writable document?",
             ["It is larger", "Whatever is written into it is executed as root", "Cron deletes it", "It cannot be backed up"], 1,
             "Write access to code that root runs is root access."),
        _explain("Say each finding as: what, how it could be used, what you changed, how you proved nothing broke. For "
                 "example: 'The deploy account had passwordless sudo for everything. A stolen deploy key meant full control. "
                 "I limited it to the one restart it needs and checked the deployment still works.' Then say how you would "
                 "stop it returning: configuration management and a periodic audit."),
    ),
)


# =========================================================================== 2: exposed service
_DB_CONF = "/etc/webapp/db.secret"


def _surface_setup(env):
    s = env.state
    mkdir(s, "/etc/webapp", "755", "root")
    mkfile(s, _DB_CONF, "DB_PASS" "WORD=simulated-only\n", "644")
    mkfile(s, "/usr/local/bin/legacy-debug", "#!/bin/bash\nexec sleep infinity\n", "755")
    add_unit(s, "legacy-debug", "[Unit]\nDescription=Legacy debug listener on 9999\n\n[Service]\nExecStart=/usr/local/bin/legacy-debug\n\n"
                                "[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    start_unit(s, "legacy-debug")
    f = lw_net.fw(s)
    for side in ("run", "perm"):
        f[side]["public"]["ports"].append("9999/tcp")


def _port_closed(env):
    f = lw_net.fw(env.state)
    return all("9999/tcp" not in json.dumps(f[side], default=str) for side in ("run", "perm"))


SURFACE_REVIEW = Lesson(
    slug="security-practical-attack-surface", tech="Security", title="Practical interview: shrink what is exposed",
    level="intermediate", minutes=20,
    summary="Stop a forgotten listener, close its port, protect a secret and explain the order you did it in.",
    simple="Turn off what nobody uses and lock away the password.",
    analogy="Closing the side door nobody uses and putting the safe key somewhere other than the hook by it.",
    why="Most intrusions start with something nobody remembered was there.",
    words=(("attack surface", "everything an attacker can reach"), ("least privilege", "only the access the job needs")),
    diagram="flowchart LR\n  net[\"network\"] --> fw[\"firewall\"] --> svc[\"legacy listener\"]\n  local[\"any local user\"] --> secret[\"readable secret\"]",
    parts=(("service", "listens", "an unused one is unpatched and unwatched"), ("firewall", "limits who connects", "open to all"),
           ("file mode", "limits who reads", "any account learns the password")),
    failures=(("Port still answers", "firewall-cmd --list-all and the permanent rules", "remove both"),
              ("Service returns after reboot", "systemctl is-enabled", "disable it")),
    real_world="Confirm with the owner before turning something off, and rotate a secret that was readable.",
    setup=_surface_setup,
    steps=(
        run("look", "What is open?", "List the firewall's rules and the unit behind the port.",
            ["firewall-cmd --list-all", "systemctl status legacy-debug"], [r"firewall-cmd\s+--list-all", r"systemctl\s+status\s+legacy-debug"],
            how="Port 9999 is open for a debug service."),
        task("service", "Stop it for good", "Stop legacy-debug and keep it from starting at boot.",
             _all((lambda e: service_is(e, "legacy-debug", enabled="disabled"), "It still starts at boot."),
                  (lambda e: not service_is(e, "legacy-debug", active="active"), "It is still running.")),
             ["systemctl disable --now legacy-debug"], ["disable --now"]),
        task("port", "Close the port", "Remove 9999/tcp now and permanently.", _all((_port_closed, "9999/tcp is still allowed.")),
             ["firewall-cmd --permanent --remove-port=9999/tcp", "firewall-cmd --reload"], ["Permanent, then reload."]),
        task("secret", "Protect the secret", f"Only root may read {_DB_CONF}.",
             _all((lambda e: mode(e, _DB_CONF) in ("600", "400"), "Others can still read it.")), [f"chmod 600 {_DB_CONF}"], ["chmod 600"]),
        quiz("why", "Why does it matter?", "The secret was readable by every account for months. What is still needed after chmod?",
             ["Nothing", "Change the password, because it may already have been read", "Reboot", "Rename the file"], 1,
             "Permissions stop future reads; only rotation ends the value of a past one."),
        _explain("Lead with risk, then evidence, then action: 'An unused debug listener was reachable from the network and "
                 "enabled at boot. I checked nothing depended on it, disabled it, closed the port, and because the database "
                 "password had been world readable I protected the file and asked for it to be rotated.'"),
    ),
)


# =========================================================================== 3: log triage
_SRC = "203.0.113.77"


def _log_setup(env):
    lines = [f"Dec 28 01:{m:02d}:00 lab01 sshd[900]: Failed password for admin from {_SRC} port 50{m:02d} ssh2\n" for m in range(20)]
    lines += ["Dec 28 01:30:00 lab01 sshd[901]: Failed password for maria from 10.20.40.17 port 40000 ssh2\n",
              "Dec 28 01:30:09 lab01 sshd[901]: Accepted password for maria from 10.20.40.17 port 40000 ssh2\n",
              f"Dec 28 01:41:12 lab01 sshd[902]: Accepted password for admin from {_SRC} port 5099 ssh2\n"]
    mkfile(env.state, "/var/log/secure", "".join(lines), "600")
    lw_net.fw(env.state)


def _blocked(env):
    f = lw_net.fw(env.state)
    return (all(_SRC in json.dumps(f[side], default=str) for side in ("run", "perm"))
            and all("10.20.40.17" not in json.dumps(f[side], default=str) for side in ("run", "perm")))


LOG_TRIAGE = Lesson(
    slug="security-practical-log-triage", tech="Security", title="Practical interview: triage a brute force",
    level="production", minutes=25,
    summary="Tell an attack from a typing mistake, decide whether it succeeded, contain it and brief someone.",
    simple="Twenty failures and then a success is not the same as one failure and then a success.",
    analogy="Someone trying every key on the ring, against a resident who picked the wrong one once.",
    why="A SOC interview tests whether you check for success, not only for noise.",
    words=(("brute force", "guessing until it works"), ("false positive", "an alert about harmless behaviour"),
           ("indicator", "something that identifies the activity")),
    diagram="flowchart LR\n  log --> count[\"count by source\"] --> success{\"any success?\"} --> contain --> brief",
    parts=(("authentication log", "who tried", "no facts"), ("firewall", "cuts the source", "it continues"),
           ("report", "lets others act", "the account stays trusted")),
    failures=(("Blocking the wrong address", "compare the counts and times", "block only the attacking source"),
              ("Treating a success as blocked", "search for Accepted", "treat the account as compromised")),
    real_world="Also check what the session did, other hosts for the same source and whether MFA would have stopped it.",
    setup=_log_setup,
    steps=(
        run("count", "Count the failures", "Which source is failing?", ["grep -c 'Failed password' /var/log/secure",
                                                                      f"grep -c {_SRC} /var/log/secure"],
            [r"grep\s+-c\s+.*Failed", r"grep\s+-c\s+.*203"], how="Nearly all failures come from one address."),
        run("success", "Did it work?", "Look for accepted sign-ins.", ["grep Accepted /var/log/secure"], [r"grep\s+.*Accepted"],
            how="The same address signed in as admin: this is an intrusion, not noise."),
        task("verdict", "Verdict", "Write /root/TRIAGE.txt: verdict=true-positive, source= and account=.",
             _all((lambda e: all(w in (text_of(e, "/root/TRIAGE.txt") or "") for w in ("verdict=true-positive", f"source={_SRC}", "account=admin")),
                   "TRIAGE.txt needs the verdict, the attacking source and the account it got into.")),
             ["echo verdict=true-positive > /root/TRIAGE.txt", f"echo source={_SRC} >> /root/TRIAGE.txt",
              "echo account=admin >> /root/TRIAGE.txt"], ["Failures then success from one source."]),
        task("contain", "Contain", "Drop the attacking source only, now and permanently.",
             _all((_blocked, "Drop only the attacking address, both now and permanently.")),
             [f"firewall-cmd --permanent --add-rich-rule='rule family=\"ipv4\" source address=\"{_SRC}\" drop'",
              "firewall-cmd --reload"], ["A rich rule for that source."]),
        quiz("why", "Why does it matter?", "Why is blocking the address not enough here?",
             ["Firewalls are slow", "The attacker knows a working password and may use another address",
              "Logs are wrong", "SSH ignores firewalls"], 1, "Reset the credential, end sessions and check what was done."),
        _explain("Brief in four sentences: what happened, how sure you are and why, what you have done, what you need. "
                 "'An external address guessed the admin password after twenty attempts at 01:41. The log shows the accepted "
                 "sign-in, so this is confirmed. I have blocked the address. I need the password reset and the session's "
                 "commands reviewed.'"),
    ),
)

LESSONS = (SURFACE_REVIEW, HOST_REVIEW, LOG_TRIAGE)
