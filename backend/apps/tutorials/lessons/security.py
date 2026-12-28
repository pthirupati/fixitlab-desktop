"""Host security: secret files, unused services and a leaver's access."""
from __future__ import annotations

from apps.labs.provisioner.simulation import lw_net
from apps.labs.provisioner.simulation.linux_labs import add_group, add_unit, add_user, mkdir, mkfile, start_unit
from apps.labs.provisioner.simulation.lw_core import node

from .base import Lesson, quiz, run, task
from .util import group_of, mode, service_is

_ENV, _SCRIPT = "/srv/app/api.env", "/srv/app/deploy.sh"


# =========================================================================== 1: file permissions
def _secret_setup(env):
    s = env.state
    add_user(s, "appsvc", system=True)
    mkdir(s, "/srv/app", "755", "root")
    mkfile(s, _ENV, "DB_USER=appsvc\nDB_PASSWORD=example-only\n", "644")
    mkfile(s, _SCRIPT, "#!/bin/bash\necho deploying\n", "777")


def _secret_closed(env):
    if mode(env, _ENV) != "640" or group_of(env, _ENV) != "appsvc":
        return False, f"{_ENV} should be mode 640 with group appsvc."
    return True, ""


def _script_closed(env):
    return mode(env, _SCRIPT) == "755", f"{_SCRIPT} should be mode 755: nobody but root may change it."


PERMISSIONS = Lesson(
    slug="security-secret-files", tech="Security", title="Who can read the password, who can change the script?", level="beginner", minutes=15,
    summary="Find an exposed credentials file and a world-writable script and close both.",
    simple="Every file says what its owner, its group and everyone else may do with it.",
    analogy="A diary anyone can read, and a recipe anyone can rewrite.",
    why="A readable password or a writable root script gives any local account more power than it should have.",
    words=(("mode", "read 4, write 2, execute 1 for owner, group, others"), ("least privilege", "only the access that is needed"),
           ("world-writable", "anyone may change it")),
    diagram="flowchart LR\n  any[\"any local user\"] -.reads.-> env[\"api.env 644\"]\n  any -.rewrites.-> sh[\"deploy.sh 777\"]\n  root -->|runs| sh",
    parts=(("owner", "full control", "nobody can maintain it"), ("group", "shared read for the service", "the service cannot read its settings"),
           ("others", "everyone else", "secrets leak or scripts are tampered with")),
    failures=(("Service cannot read after hardening", "ls -l", "give its group read access"),
              ("Script changed unexpectedly", "stat the file", "remove write for others and check history"),
              ("Secret already exposed", "audit who had access", "rotate it, do not only chmod")),
    real_world="Audit findings of this kind are closed with the new ls -l output and a rotated secret.",
    setup=_secret_setup,
    steps=(
        run("look", "Inspect", "List the application folder with permissions.", ["ls -l /srv/app"], [r"ls\s+-\w*l"],
            how="api.env is readable by everyone and deploy.sh is writable by everyone."),
        task("secret", "Close the credentials file", "Only root may write it and only root and the appsvc group may read it.", _secret_closed,
             [f"chgrp appsvc {_ENV}", f"chmod 640 {_ENV}"], ["chgrp changes the group.", "640 is rw for owner, r for group."]),
        task("script", "Protect the script", "Make deploy.sh changeable by root only, still executable by all.", _script_closed,
             [f"chmod 755 {_SCRIPT}"], ["755 is rwx for owner, r-x for the others."]),
        run("again", "Verify", "List the folder again for the record.", ["ls -l /srv/app"], [r"ls\s+-\w*l"], how="Attach this to the ticket."),
        quiz("quiz", "Check your understanding", "After closing an exposed password file, what else is needed?",
             ["Nothing", "Rotate the password", "Reboot", "Rename the file"], 1, "It may already have been copied."),
    ),
)


# =========================================================================== 2: attack surface
def _surface_setup(env):
    s = env.state
    mkfile(s, "/usr/sbin/in.telnetd", "#!/bin/bash\nexec sleep infinity\n", "755")
    add_unit(s, "telnetd", "[Unit]\nDescription=Legacy telnet server\n\n[Service]\nType=simple\nExecStart=/usr/sbin/in.telnetd\n\n"
                           "[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    start_unit(s, "telnetd")
    f = lw_net.fw(s)
    for side in ("run", "perm"):
        f[side]["public"]["ports"].append("23/tcp")


def _telnet_off(env):
    if not service_is(env, "telnetd", active="inactive", enabled="disabled"):
        return False, "telnetd must be stopped and disabled."
    return True, ""


def _port_closed(env):
    f = lw_net.fw(env.state)
    for side in ("run", "perm"):
        if "23/tcp" in f[side]["public"]["ports"]:
            return False, "23/tcp is still open " + ("now." if side == "run" else "in the permanent rules.")
    return "ssh" in f["run"]["public"]["services"], "SSH must stay open: it is how you administer this host."


SURFACE = Lesson(
    slug="security-attack-surface", tech="Security", title="Turn off what nobody should be using", level="intermediate", minutes=15,
    summary="Stop a clear-text remote login service and close its port without losing SSH.",
    simple="Every listening service is a door. Doors that are not needed should not exist.",
    analogy="Locking and bricking up an old side entrance.",
    why="Telnet sends passwords in clear text. Removing it is a standard hardening item.",
    words=(("attack surface", "everything reachable by an attacker"), ("disable", "do not start at boot"), ("permanent rule", "survives a reload")),
    diagram="flowchart LR\n  net[\"network\"] -->|23 telnet| t[\"telnetd\"]\n  net -->|22 SSH| s[\"sshd\"]\n  fw[\"firewalld\"] --> net",
    parts=(("service", "listens for logins", "nothing to attack or use"), ("boot setting", "brings it back", "it returns after reboot"),
           ("firewall rule", "allows the traffic in", "a second layer is missing")),
    failures=(("Back after reboot", "systemctl is-enabled", "disable it as well as stopping it"),
              ("Port open after reload", "--permanent --list-ports", "remove the permanent rule"),
              ("Locked out", "check SSH before closing things", "keep the ssh service allowed")),
    real_world="Confirm with the owner that nothing still depends on the old service before removal.",
    setup=_surface_setup,
    steps=(
        run("look", "What is running and open?", "Check the telnet service and the firewall.",
            ["systemctl status telnetd", "firewall-cmd --list-all"], [r"systemctl\s+status\s+telnetd", r"firewall-cmd\s+--list-all"],
            how="The service is active and enabled, and 23/tcp is allowed."),
        task("service", "Stop it for good", "Stop telnetd and keep it from starting at boot.", _telnet_off,
             ["systemctl disable --now telnetd"], ["disable --now does both."]),
        task("port", "Close the port", "Remove 23/tcp from the permanent and the running rules.", _port_closed,
             ["firewall-cmd --permanent --remove-port=23/tcp", "firewall-cmd --reload"],
             ["--permanent --remove-port=PORT/PROTOCOL", "Then reload."]),
        quiz("quiz", "Check your understanding", "Why close the port if the service is already stopped?",
             ["It is not needed", "Defence in depth: a restarted service would not be reachable", "To save CPU", "SSH requires it"], 1,
             "Two layers fail less often than one."),
    ),
)


# =========================================================================== 3: leaver
def _leaver_setup(env):
    s = env.state
    add_group(s, "developers")
    add_user(s, "jdoe", groups=("developers",))
    mkdir(s, "/etc/sudoers.d", "750", "root")
    mkfile(s, "/etc/sudoers.d/jdoe", "jdoe ALL=(ALL) NOPASSWD: ALL\n", "440")


def _locked(env):
    user = env.state.users.get("jdoe")
    if user is None:
        return False, "Keep the account: the files it owns need an owner during the review."
    return user.locked and user.shell.endswith("nologin"), "jdoe must be locked and have the nologin shell."


def _sudo_removed(env):
    return node(env.state, "/etc/sudoers.d/jdoe") is None, "The sudo rule for jdoe is still there."


LEAVER = Lesson(
    slug="security-leaver-access", tech="Security", title="Remove a leaver's access", level="advanced", minutes=15,
    summary="Lock an account, take away its shell and remove its sudo rule, without destroying evidence.",
    simple="When someone leaves, their ways in are closed one by one. The account itself is kept until the review is done.",
    analogy="Collecting the badge and keys while the desk stays untouched.",
    why="Old accounts with administrator rights are a common way into a system.",
    words=(("lock", "disable password login"), ("nologin", "a shell that refuses sessions"), ("sudoers", "who may run as root")),
    diagram="flowchart LR\n  jdoe --> pw[\"password login\"]\n  jdoe --> sh[\"shell\"]\n  jdoe --> sudo[\"sudo rule\"]",
    parts=(("password", "one way in", "nothing"), ("shell", "allows a session", "keys could still open a session"),
           ("sudo rule", "root rights", "the account stays powerful")),
    failures=(("Key login still works", "check authorized_keys and the shell", "set nologin and remove keys"),
              ("Deleted the account too early", "find files with no owner", "lock first, delete after review"),
              ("Cron jobs still run", "crontab -l -u USER", "disable them")),
    real_world="Record each removal with the time, for the access review.",
    setup=_leaver_setup,
    steps=(
        run("look", "What can this account do?", "Show the account and its sudo rule.", ["id jdoe", "cat /etc/sudoers.d/jdoe"],
            [r"id\s+jdoe", r"cat\s+\S*sudoers\.d/jdoe"], how="It may become root without a password."),
        task("lock", "Close the login", "Lock jdoe and set the nologin shell. Do not delete the account.", _locked,
             ["usermod -L -s /sbin/nologin jdoe"], ["usermod -L locks, -s sets the shell."]),
        task("sudo", "Remove the sudo rule", "Take away the rule.", _sudo_removed, ["rm -f /etc/sudoers.d/jdoe"], ["The rule is one file."]),
        run("verify", "Verify", "Show the account entry.", ["getent passwd jdoe"], [r"getent\s+passwd\s+jdoe"], how="The last field is the shell."),
        quiz("quiz", "Check your understanding", "Why lock before deleting?", ["It is faster", "To keep ownership and evidence until review",
             "Deletion is impossible", "Locking removes files"], 1, "Deletion cannot be undone."),
    ),
)

LESSONS = (PERMISSIONS, SURFACE, LEAVER)
