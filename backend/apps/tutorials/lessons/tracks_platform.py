"""Track lessons: Linux, RHEL, shell scripting, Docker and Kubernetes."""
from __future__ import annotations

from apps.labs.provisioner.simulation import lw_host, lw_misc, lw_net, lw_rhel, lw_sec
from apps.labs.provisioner.simulation.linux_labs import add_unit, mkdir, mkfile

from .track_kit import after, both, files, has_text, lesson, ran, see, task
from .util import all_tasks, service_is


def _running(name):
    return lambda env: (service_is(env, name, active="active", enabled="enabled"), f"{name} is not both running and enabled.")


def _timer_on(env):
    record = lw_host.timers_state(env.state).get("app-backup") or {}
    return bool(record.get("active") and record.get("enabled")), "app-backup.timer is not both running and enabled."


def _swappiness(env):
    return str(lw_rhel.sysctl_rt(env.state).get("vm.swappiness", "")) == "10", "The running kernel does not have vm.swappiness=10."


def _web_label(env):
    if lw_sec.policy_type(env.state, "/srv/site/index.html") != "httpd_sys_content_t":
        return False, "No recorded file context rule gives /srv/site the web content type."
    return ran(env, r"restorecon\b"), "The rule is recorded. Apply it to the files with restorecon."


def _connect_boolean(env):
    value = lw_sec.se(env.state)["bools"]["httpd_can_network_connect"]
    return value == {"runtime": "on", "persistent": "on"}, "httpd_can_network_connect is not on both now and persistently."


def _port_labelled(env):
    return 8088 in lw_sec.se(env.state)["ports"].get("http_port_t", []), "tcp/8088 is not labelled http_port_t."


def _port_open(env):
    wall = lw_net.fw(env.state)
    ok = all("8088/tcp" in wall[where]["public"]["ports"] for where in ("run", "perm"))
    return ok, "8088/tcp is not open both in the running and in the permanent configuration."


def _password_age(env):
    ok = "deploy" in env.state.users and str(lw_misc.acct(env.state, "deploy").get("max")) == "90"
    return ok, "The account deploy does not have a 90 day maximum password age."


# =========================================================================== Linux
def _handover_setup(env):
    s = env.state
    mkdir(s, "/opt/orders")
    mkdir(s, "/srv/app")
    mkfile(s, "/srv/app/orders.db", "order 1\norder 2\n")
    mkfile(s, "/opt/orders/orders.sh", "#!/bin/sh\necho serving\n", "755")
    add_unit(s, "orders", "[Unit]\nDescription=Orders service\n\n[Service]\nExecStart=/opt/orders/order.sh\nRestart=on-failure\n\n"
             "[Install]\nWantedBy=multi-user.target\n")


LINUX_PROD = lesson(
    "linux-production-handover", "Linux", "production", "Make a server ready to hand over",
    "Fix a service that would not survive a reboot, persist a kernel setting and take a backup you have checked.",
    "A server is ready when it starts its service by itself, keeps its settings after a restart and can be restored.",
    "Handing over a house: lights work, the keys are labelled and you know where the spare is.",
    "Most night-time pages come from things that worked until the first reboot.",
    ["enabled | starts at boot", "active | running now", "sysctl.d | kernel settings that survive reboot", "archive | files packed into one backup"],
    "flowchart LR\n  boot --> systemd --> svc[\"orders.service\"] --> data[\"/srv/app\"]\n  sysctl[\"/etc/sysctl.d\"] --> kernel\n  data --> tar[\"backup archive\"]",
    ["unit file | how systemd starts the service | manual starts after every reboot", "sysctl.d file | persistent setting | tuning lost at reboot",
     "backup | a way back | data loss is permanent", "verification | proof the backup is readable | a useless archive found too late"],
    ["203/EXEC | systemctl status and ls the ExecStart path | correct the path", "Setting gone after reboot | ls /etc/sysctl.d | write a file, not only sysctl -w",
     "Archive is empty | tar -tzf | check the directory you packed"],
    "A handover checklist is exactly these checks, with the output pasted beside each line.",
    (see("status", "Find the problem", "Check the service and the script.", ["systemctl cat orders", "ls -l /opt/orders"],
         how="Compare ExecStart with the file that exists."),
     task("fix", "Fix and enable", "Correct ExecStart, reload systemd, then start and enable orders.", _running("orders"),
          ["sed -i 's#order.sh#orders.sh#' /etc/systemd/system/orders.service", "systemctl daemon-reload", "systemctl enable --now orders"],
          ["The unit names a file that does not exist.", "daemon-reload after editing, then enable --now."]),
     task("persist", "Persist the setting", "Set vm.swappiness=10 now and across reboots.",
          both(has_text("/etc/sysctl.d/99-orders.conf", r"vm\.swappiness\s*=\s*10"), _swappiness),
          ["echo vm.swappiness=10 > /etc/sysctl.d/99-orders.conf", "sysctl -w vm.swappiness=10", "sysctl vm.swappiness"],
          ["A file in /etc/sysctl.d persists it; sysctl -w applies it now.", "Confirm with sysctl vm.swappiness."]),
     task("backup", "Back up and check", "Archive /srv/app to /root/app.tgz and save its listing to /root/app.list.",
          after(has_text("/root/app.list", r"orders\.db"), (r"tar\s+-?[a-z]*t[a-z]*f?\b.*app\.tgz", "tar -tzf on the archive you made")), ["tar -czf /root/app.tgz /srv/app", "tar -tzf /root/app.tgz > /root/app.list"],
          ["tar -czf makes it, tar -tzf lists it."])),
    ("A service is active but not enabled. What happens at the next reboot?",
     ["It starts", "It stays stopped", "It is deleted", "The server fails to boot"], 1, "Active is now; enabled is at boot."),
    setup=_handover_setup)


# =========================================================================== RHEL
RHEL_BEG = lesson(
    "rhel-packages-and-services", "RHEL", "beginner", "Install and run a service on RHEL",
    "Identify the release, install httpd with dnf and have systemd run it at boot.",
    "Red Hat Enterprise Linux installs software as signed packages from repositories, and systemd runs the services.",
    "An app store that only sells tested apps, plus a caretaker who keeps them running.",
    "Nearly every RHEL task starts with: which release, which package, is the service running.",
    ["dnf | installs packages and their dependencies", "rpm | the package format and local database", "repository | a source of packages",
     "systemd | starts and supervises services", "subscription | entitlement to Red Hat content"],
    "flowchart LR\n  repo[\"BaseOS and AppStream\"] --> dnf --> rpm[\"rpm database\"]\n  rpm --> files[\"files and unit\"] --> systemd --> svc[\"httpd\"]",
    ["repositories | provide signed software | nothing can be installed", "rpm database | records what is installed | cannot audit or patch",
     "systemd | runs the service | it dies and stays dead"],
    ["No match for package | dnf repolist | enable the repository or check the subscription", "Service fails to start | systemctl status and journalctl -u | fix what the log says",
     "Gone after reboot | systemctl is-enabled | enable it"],
    "Build scripts run exactly these commands; the simulated machine models RHEL 9.3.",
    (see("release", "Which system?", "Read the release and kernel.", ["cat /etc/redhat-release", "uname -r"],
         how="The el9 tag in the kernel version matches the major release."),
     see("repos", "Where does software come from?", "List the repositories.", ["dnf repolist"], how="BaseOS is the core system, AppStream the applications."),
     task("install", "Install and start", "Install httpd and make it run now and at boot.", _running("httpd"),
          ["dnf install -y httpd", "systemctl enable --now httpd"], ["dnf install -y NAME", "systemctl enable --now NAME"]),
     see("verify", "Verify", "Confirm the package and that it listens.", ["rpm -q httpd", "ss -tlnp"], how="Port 80 should be listening.")),
    ("What does systemctl enable do that start does not?",
     ["Runs it faster", "Starts it at every boot", "Installs it", "Opens the firewall"], 1, "Enable is about boot; start is about now."))


RHEL_INT = lesson(
    "rhel-selinux-web-content", "RHEL", "intermediate", "Serve content with SELinux enforcing",
    "Give a custom web directory the right SELinux context and allow one behaviour with a boolean.",
    "SELinux checks a label on every file and process. A web server may only read content labelled for web servers.",
    "A building pass: owning the key is not enough if the badge is the wrong colour.",
    "Turning SELinux off to make an error go away removes a main layer of protection. Fix the label instead.",
    ["context | the SELinux label of a file or process", "type | the part of the label policy uses", "fcontext | the recorded rule for a path",
     "restorecon | apply the recorded labels", "boolean | an on/off switch in policy"],
    "flowchart LR\n  httpd[\"httpd_t process\"] -->|policy| ok[\"httpd_sys_content_t files\"]\n  httpd -.denied.- other[\"default_t files\"]\n  rule[\"semanage fcontext\"] --> restorecon --> ok",
    ["enforcing mode | blocks what policy forbids | a compromised service reads anything", "fcontext rule | survives relabelling | chcon changes are lost",
     "boolean | permits a common need | custom policy written for nothing"],
    ["403 with correct file modes | ls -Z | set the context and restorecon", "Web app cannot reach a database | getsebool | set the right boolean",
     "Fix disappears later | chcon was used | record it with semanage fcontext"],
    "Audit findings ask for enforcing mode; labels and booleans are how you comply and still ship.",
    (see("look", "Check mode and labels", "Look before changing.", ["getenforce", "ls -Z /srv/site"], how="The content does not carry a web type."),
     task("label", "Label the content", "Record httpd_sys_content_t for /srv/site and apply it.",
          _web_label,
          ["semanage fcontext -a -t httpd_sys_content_t '/srv/site(/.*)?'", "restorecon -Rv /srv/site", "ls -Z /srv/site"],
          ["semanage fcontext -a -t TYPE 'PATH(/.*)?' then restorecon -Rv.", "Read the labels back with ls -Z /srv/site."]),
     task("boolean", "Allow outbound connections", "Let httpd open network connections, persistently.",
          _connect_boolean,
          ["setsebool -P httpd_can_network_connect on", "getsebool httpd_can_network_connect"],
          ["setsebool -P NAME on, then read it with getsebool."]),
     see("status", "Confirm enforcing", "Make sure protection stayed on.", ["sestatus"], how="Current mode must still be enforcing.")),
    ("Why prefer semanage fcontext over chcon?",
     ["It is shorter", "The rule is recorded, so relabelling keeps it", "chcon does not exist", "It disables SELinux"], 1,
     "chcon changes the file; semanage changes the policy's record."),
    setup=files({"/srv/site/index.html": "<h1>intranet</h1>\n"}))


RHEL_ADV = lesson(
    "rhel-custom-port-firewall", "RHEL", "advanced", "Publish a service on a non-standard port",
    "Open a port in firewalld and label it for SELinux, permanently and in the running system.",
    "Two doors stand in the way of a new port: the firewall from outside and SELinux from inside.",
    "Unlocking the street door and also registering the new shop with the landlord.",
    "A service that works on port 80 and fails on 8088 is almost always one of these two layers.",
    ["zone | a set of firewall rules for an interface", "permanent | saved configuration", "runtime | what is enforced now",
     "port type | the SELinux label of a network port"],
    "flowchart LR\n  client --> fw[\"firewalld zone public\"] --> port[\"tcp/8088 http_port_t\"] --> httpd\n  permanent[\"--permanent config\"] -->|--reload| fw",
    ["firewalld | filters incoming traffic | the port is unreachable or wide open", "permanent config | survives reboot | the port closes after patching",
     "port label | lets httpd bind | the service fails to start"],
    ["Connection refused | ss -tlnp | the service is not listening", "Timeout from outside | firewall-cmd --list-all | add the port and reload",
     "Permission denied on bind | semanage port -l | label the port"],
    "Change requests list both the firewall rule and the SELinux label so the next build reproduces them.",
    (see("before", "Current rules", "List the zone.", ["firewall-cmd --list-all", "semanage port -l"], how="8088 is in neither list."),
     task("label", "Label the port", "Add tcp/8088 to http_port_t.", _port_labelled,
          ["semanage port -a -t http_port_t -p tcp 8088", "semanage port -l"],
          ["semanage port -a -t TYPE -p tcp PORT, then read the list back."]),
     task("open", "Open the firewall", "Allow 8088/tcp permanently and reload, so that it is also in force now.",
          _port_open,
          ["firewall-cmd --permanent --add-port=8088/tcp", "firewall-cmd --reload", "firewall-cmd --list-all"],
          ["--permanent writes the config; --reload makes it live."]),
     see("verify", "Confirm", "Read the running rules once more.", ["firewall-cmd --list-ports"], how="The port is listed.")),
    ("You added a rule with --permanent only. Is the port open now?",
     ["Yes", "No, not until a reload", "Only for root", "Only on IPv6"], 1, "Permanent and runtime configurations are separate."))


def _patch_setup(env):
    s = env.state
    mkfile(s, "/usr/sbin/httpd", "httpd\n", "755")
    add_unit(s, "httpd", "[Unit]\nDescription=The Apache HTTP Server\n\n[Service]\nExecStart=/usr/sbin/httpd -DFOREGROUND\n\n"
             "[Install]\nWantedBy=multi-user.target\n", active="active", enabled="enabled")


RHEL_PROD = lesson(
    "rhel-security-patch-window", "RHEL", "production", "Run a security patch window",
    "Record the state, apply security errata only, verify the services and leave evidence.",
    "Patching in production is a before picture, a narrow change, and an after picture.",
    "A surgeon's checklist: count the instruments before and after.",
    "Unplanned full upgrades change behaviour; skipped patches leave known holes open.",
    ["erratum | a published fix or advisory", "--security | only updates that fix security issues", "dnf history | the record of transactions",
     "password ageing | when an account password expires"],
    "flowchart LR\n  pre[\"record state\"] --> upd[\"dnf update --security\"] --> ver[\"verify services\"] --> rec[\"history as evidence\"]\n  ver -- fail --> undo[\"dnf history undo\"]",
    ["pre-check | the baseline | you cannot say what changed", "security-only update | limits the change | surprise behaviour changes",
     "verification | proves service survived | users discover the outage", "history | evidence and way back | no audit trail"],
    ["Service down after patching | systemctl status and journalctl -u | fix or undo the transaction",
     "Old kernel still running | uname -r | reboot in the window", "Update pulled too much | dnf history info | undo, then narrow the command"],
    "The change ticket carries the before file, the transaction ID and the after check.",
    (task("before", "Take the before picture", "Save the kernel and httpd state to /root/before.txt.",
          after(has_text("/root/before.txt", r"el9", r"\bactive\b"), (r"uname\s+-r", "uname -r"), (r"systemctl\s+is-active\s+httpd", "systemctl is-active httpd")), ["uname -r > /root/before.txt", "systemctl is-active httpd >> /root/before.txt"],
          ["uname -r and systemctl is-active, appended to one file."]),
     see("patch", "Apply security fixes", "Update security errata only.", ["dnf update -y --security"], how="Read the list of packages changed."),
     task("history", "Keep the evidence", "Save the transaction history to /root/history.txt.",
          after(has_text("/root/history.txt", r"(?i)update"), (r"dnf\s+(?:update|upgrade)\b.*--security", "the security update"), (r"dnf\s+history", "dnf history")),
          ["dnf history > /root/history.txt", "cat /root/history.txt"], ["dnf history > FILE"]),
     task("after", "Verify the service", "Save httpd's state to /root/after.txt.",
          after(has_text("/root/after.txt", r"^active$"), (r"dnf\s+(?:update|upgrade)\b.*--security", "the security update"),
                (r"systemctl\s+is-active\s+httpd", "systemctl is-active httpd")),
          ["systemctl is-active httpd > /root/after.txt", "uname -r"], ["The same check as before."]),
     task("account", "Close an audit item", "Set a 90 day maximum password age for the account deploy and confirm it.",
          _password_age, ["useradd deploy", "chage -M 90 deploy", "chage -l deploy"],
          ["useradd, then chage -M DAYS USER, then chage -l."])),
    ("Why save state before patching?",
     ["To make the ticket longer", "So you can tell what the patch changed", "dnf requires it", "To speed up the reboot"], 1,
     "Without a baseline every symptom looks new."),
    setup=_patch_setup)


# =========================================================================== Shell scripting
_APPLOG = "".join(f"2026-12-01 {lvl} {svc} msg\n" for lvl, svc in (
    ("INFO", "api"), ("ERROR", "db"), ("ERROR", "api"), ("INFO", "db"), ("ERROR", "db"), ("WARN", "api"), ("ERROR", "db")))
_REPORT = ('#!/usr/bin/env bash\\nset -euo pipefail\\nlog=$1\\nif [ ! -f "$log" ]; then\\n  echo "cannot read $log" >&2\\n  exit 3\\nfi'
           '\\ngrep " ERROR " "$log" | cut -d" " -f3 | sort | uniq -c | sort -nr\\n')

SHELL_ADV = lesson(
    "shell-robust-report-script", "Shell scripting", "advanced", "Write a script that fails loudly",
    "Build a log report with strict mode, argument checks and meaningful exit codes.",
    "A good script stops at the first problem and says why, instead of carrying on with nothing.",
    "A recipe that says stop if the milk is off, not carry on and serve it.",
    "Scripts run unattended. A silent failure in one is found days later.",
    ["set -e | stop on a failing command", "set -u | stop on an unset variable", "pipefail | a pipeline fails if any part fails",
     "exit status | 0 for success, anything else for failure"],
    "flowchart LR\n  args --> check{\"input readable?\"}\n  check -- no --> err[\"stderr, exit 3\"]\n  check -- yes --> grep --> cut --> count[\"sort and uniq -c\"] --> out[\"report\"]",
    ["strict mode | surfaces errors | wrong results look right", "argument check | clear usage message | acts on the wrong file",
     "exit code | lets callers react | pipelines report success on failure"],
    ["Script succeeds but output is empty | set -o pipefail | add strict mode", "unbound variable | an argument is missing | give it or add a default",
     "Permission denied | ls -l | chmod +x"],
    "CI jobs and cron only see the exit status, so it is the script's real interface.",
    (see("data", "Read the log", "Look at the input.", ["cat /var/log/app.log"], how="Fields: date, level, service, message."),
     task("write", "Write the script", "Create /root/report.sh that counts ERROR lines per service.",
          has_text("/root/report.sh", r"set -euo pipefail", r"exit 3"), [f"printf '{_REPORT}' > /root/report.sh", "cat /root/report.sh"],
          ["Start with set -euo pipefail.", "Exit 3 when the log cannot be read."]),
     task("run", "Run it", "Check the syntax, then save the report to /root/report.txt.", after(has_text("/root/report.txt", r"3 db", r"1 api"), (r"(?:bash\s+|sh\s+)?/root/report\.sh\s+\S*app\.log", "your script on /var/log/app.log")),
          ["bash -n /root/report.sh", "bash /root/report.sh /var/log/app.log > /root/report.txt", "cat /root/report.txt"],
          ["bash -n checks syntax without running."]),
     task("fail", "Test the failure path", "Run it on a missing file and save the exit status to /root/status.txt.",
          after(both(has_text("/root/report.sh", r"exit 3"), has_text("/root/status.txt", r"^3$")),
                (r"echo\s+\$\?", "your script on a missing file, then echo $?")), ["bash /root/report.sh /nope; echo $? > /root/status.txt", "cat /root/status.txt"],
          ["$? holds the last exit status."])),
    ("What does set -o pipefail change?",
     ["Pipes run faster", "A pipeline fails when any command in it fails", "Pipes are disabled", "Errors are hidden"], 1,
     "Without it only the last command's status counts."),
    setup=files({"/var/log/app.log": _APPLOG}))


_BACKUP = "#!/bin/sh\\nset -eu\\nmkdir -p /var/backups\\ntar -czf /var/backups/app.tgz /srv/app\\nlogger -t backup done\\n"
_SERVICE = "[Unit]\\nDescription=App backup\\n\\n[Service]\\nType=oneshot\\nExecStart=/usr/local/bin/backup.sh\\n"
_TIMER = "[Unit]\\nDescription=Nightly app backup\\n\\n[Timer]\\nOnCalendar=daily\\nPersistent=true\\n\\n[Install]\\nWantedBy=timers.target\\n"

SHELL_PROD = lesson(
    "shell-scheduled-backup", "Shell scripting", "production", "Ship a scheduled backup script",
    "Turn a script into a systemd service and timer, run it once, and prove it logged and produced a file.",
    "A production script is scheduled by the system, writes to the log and can be checked by someone else.",
    "Not an alarm in your head but one on the wall that anyone can read.",
    "A backup that nobody scheduled, or that nobody can see failing, is not a backup.",
    ["oneshot service | runs to completion and exits", "timer | starts a service on a schedule", "Persistent=true | run a missed job after downtime",
     "logger | write a line to the system journal"],
    "flowchart LR\n  timer[\"app-backup.timer\"] --> svc[\"app-backup.service\"] --> sh[\"backup.sh\"] --> file[\"/var/backups/app.tgz\"]\n  sh --> journal",
    ["script | does the work | manual copies", "service unit | gives it a status and logs | failures vanish", "timer | runs it on time | forgotten backups"],
    ["Timer never fires | systemctl list-timers | enable and start the timer", "Service fails | systemctl status | run the script by hand and read the error",
     "Nothing in the journal | journalctl -t backup | check logger runs after the archive"],
    "Monitoring alerts when the last successful run is older than expected.",
    (task("script", "Write the script", "Create /usr/local/bin/backup.sh, make it executable and run it once.",
          after(both(has_text("/usr/local/bin/backup.sh", r"tar\b"), has_text("/root/backup.log", r"done")),
                (r"(?:bash\s+)?/usr/local/bin/backup\.sh", "the backup script"), (r"journalctl\b", "journalctl -t backup")),
          [f"printf '{_BACKUP}' > /usr/local/bin/backup.sh", "chmod +x /usr/local/bin/backup.sh", "/usr/local/bin/backup.sh",
           "journalctl -t backup > /root/backup.log"], ["printf the lines, chmod +x, run it, save journalctl -t backup."]),
     task("units", "Add the units", "Create app-backup.service and app-backup.timer, then reload systemd.",
          both(has_text("/etc/systemd/system/app-backup.service", r"ExecStart=/usr/local/bin/backup\.sh"),
               has_text("/etc/systemd/system/app-backup.timer", r"OnCalendar=daily")),
          [f"printf '{_SERVICE}' > /etc/systemd/system/app-backup.service", f"printf '{_TIMER}' > /etc/systemd/system/app-backup.timer",
           "systemctl daemon-reload"], ["A .service says what to run; a .timer says when."]),
     task("enable", "Schedule it", "Enable and start the timer, then check that it is listed.",
          _timer_on,
          ["systemctl enable --now app-backup.timer", "systemctl list-timers"], ["Enable the timer, not the service."]),
     see("prove", "Run it through systemd", "Start the service once and read its status.",
         ["systemctl start app-backup.service", "systemctl status app-backup.service"], how="Check that it shows no failure, then look for its line in the journal.",
         ok_codes=(0, 3))),
    ("Which unit do you enable to run the job every night?",
     ["The .service", "The .timer", "Both must be masked", "Neither"], 1, "The timer triggers the service."),
    setup=files({"/srv/app/data.txt": "important\n"}))


# =========================================================================== Docker
DOCKER_ADV = lesson(
    "docker-least-privilege", "Docker", "advanced", "Take away a container's extra privileges",
    "Replace a --privileged container with one that has only the capability it needs.",
    "Linux splits root's power into capabilities. A container should get only the ones its job requires.",
    "Giving a plumber the key to the bathroom, not the whole building.",
    "A privileged container that is compromised can take over the host.",
    ["capability | one slice of root power", "--privileged | nearly all host access", "cap-drop / cap-add | remove and grant capabilities",
     "no-new-privileges | processes cannot gain more rights"],
    "flowchart TB\n  app[\"netmon\"] --> caps[\"NET_ADMIN only\"] --> kernel[\"host kernel\"]\n  bad[\"--privileged\"] -.all capabilities and devices.- kernel",
    ["capability set | limits the blast radius | a container escape owns the host", "no-new-privileges | blocks setuid escalation | a small bug becomes root",
     "restart policy | keeps the agent up | monitoring silently stops"],
    ["Operation not permitted | docker logs | add the one capability named", "Published port gone | docker ps | recreate with the same -p",
     "Container exits at once | docker inspect the exit code | read the logs before adding rights"],
    "Admission rules in clusters refuse privileged containers for exactly this reason.",
    (see("inspect", "See what it holds", "Inspect the running agent.", ["docker ps", "docker inspect netmon"],
         how="Look for Privileged and CapAdd."),
     task("fix", "Recreate with least privilege", "Drop all, add only NET_ADMIN, forbid new privileges, keep port 9115 and the restart policy.",
          all_tasks("dockerhost"),
          ["docker rm -f netmon",
           "docker run -d --name netmon --cap-drop ALL --cap-add NET_ADMIN --security-opt no-new-privileges --restart unless-stopped -p 9115:9115 acme/netmon:1.0"],
          ["Traffic control needs NET_ADMIN.", "Keep -p 9115:9115 and --restart unless-stopped."]),
     see("verify", "Verify", "Check it stayed up.", ["docker ps", "docker logs netmon"], how="No 'Operation not permitted'.")),
    ("Why not simply keep --privileged since it works?",
     ["It is slower", "A compromise of the container would give host-level control", "It uses more disk", "Docker removes it"], 1,
     "Grant what is needed and nothing else."),
    consoles=(("dockerhost", "dock-capabilities-privileged"),))


DOCKER_PROD = lesson(
    "docker-volume-migration", "Docker", "production", "Move a database volume without losing data",
    "Stop the writer, archive the volume, restore it into a new one and keep the old one until verified.",
    "Container data lives in volumes. Moving it safely means: stop, copy, check, switch, keep the original.",
    "Moving house: you do not burn the old place until everything is unpacked.",
    "A volume deleted in a hurry is gone; there is no recycle bin.",
    ["volume | storage that outlives containers", "helper container | a throw-away container used to read a volume",
     "bind mount | a host directory inside a container", "rollback | the old volume you kept"],
    "flowchart LR\n  db[\"db\"] --> old[\"pgdata\"]\n  old --> tar[\"/srv/backups/pgdata.tgz\"] --> new[\"pgdata-v2\"]\n  new --> db2[\"db recreated\"]",
    ["stop the writer | a consistent copy | a corrupt backup", "archive | portable copy with ownership | permissions break the database",
     "keeping pgdata | instant rollback | no way back"],
    ["Database will not start | docker logs db | check ownership is uid 999", "Empty database | wrong volume name | inspect the mounts",
     "Archive too small | list it with tar | check the source mount path"],
    "Practise the restore, not only the backup; this is the step that fails in real incidents.",
    (see("inspect", "Know what you move", "Inspect the volume.", ["docker volume inspect pgdata", "docker inspect db"],
         how="Note the mount path, port and password variable."),
     task("copy", "Stop, archive and restore", "Archive pgdata and unpack it into pgdata-v2.",
          lambda env: (all(t["done"] for t in env.consoles["dockerhost"].tasks() if t["id"] in ("archive", "restored")),
                       "The archive or the new volume is not complete."),
          ["docker stop db", "docker run --rm -v pgdata:/data:ro -v /srv/backups:/backup alpine tar -czf /backup/pgdata.tgz -C /data .",
           "docker run --rm -v pgdata-v2:/data -v /srv/backups:/backup alpine tar xzf /backup/pgdata.tgz -C /data"],
          ["Stop db first.", "Use an alpine helper with both mounts."]),
     task("switch", "Switch the database", "Recreate db on pgdata-v2 with the same port and password.", all_tasks("dockerhost"),
          ["docker rm -f db",
           "docker run -d --name db --restart unless-stopped -p 5432:5432 -e POSTGRES_PASSWORD=lab-only-pw -v pgdata-v2:/var/lib/postgresql/data postgres:16"],
          ["Same options as before, new volume.", "Leave the old volume in place."]),
     see("proof", "Prove the data is there", "List the files the database sees.", ["docker exec db ls /var/lib/postgresql/data"],
         how="PG_VERSION, base and pg_wal must be present.")),
    ("Why keep the old volume after the switch?",
     ["Docker requires it", "It is the rollback until the new one is verified", "To save space", "For logs"], 1,
     "Delete it only after verification and a fresh backup."),
    consoles=(("dockerhost", "dock-volume-backup-restore"),), minutes=25)


# =========================================================================== Kubernetes
_ROLE = ('{"rules": [{"apiGroups": ["apps"], "resources": ["deployments"], "verbs": ["get", "list", "patch", "update"]}, '
         '{"apiGroups": ["apps"], "resources": ["replicasets"], "verbs": ["get", "list"]}, '
         '{"apiGroups": [""], "resources": ["pods"], "verbs": ["get", "list"]}]}')

K8S_ADV = lesson(
    "kubernetes-rbac-least-privilege", "Kubernetes", "advanced", "Give a pipeline just enough access",
    "Find why a CI service account is refused and repair its Role and RoleBinding without granting more.",
    "Kubernetes allows nothing until a rule says so. A Role lists what may be done; a binding says who may do it.",
    "A job description and the letter that hands it to a named person.",
    "Giving a pipeline cluster-admin to stop an error turns one leaked token into a lost cluster.",
    ["service account | identity for software", "Role | permissions inside one namespace", "RoleBinding | grants a Role to subjects",
     "verb | an action such as get or patch"],
    "flowchart LR\n  ci[\"ServiceAccount shop:ci-deployer\"] --> rb[\"RoleBinding\"] --> role[\"Role deployer\"] --> res[\"deployments in shop\"]\n  api[\"API server\"] --> rb",
    ["subject | names who gets access | the binding grants nobody", "Role rules | name the actions | Forbidden, or far too much",
     "auth can-i | tests without acting | guessing in production"],
    ["Forbidden | kubectl auth can-i --list --as=... | add the missing verb and apiGroup", "Binding exists but no effect | subject namespace | correct the subject",
     "Too much access | look for cluster-admin bindings | remove them"],
    "Reviews ask for the can-i listing as evidence of least privilege.",
    (see("test", "See what it may do", "List the account's permissions.",
         ["kubectl auth can-i --list --as=system:serviceaccount:shop:ci-deployer -n shop"], how="Compare with what a deploy needs."),
     task("repair", "Repair binding and role", "Point the binding at the right account and allow exactly the deploy actions.",
          all_tasks("kube"),
          ["kubectl patch rolebinding ci-deployer -n shop --type=merge -p '{\"subjects\":[{\"kind\":\"ServiceAccount\",\"name\":\"ci-deployer\",\"namespace\":\"shop\"}]}'",
           f"kubectl patch role deployer -n shop --type=merge -p '{_ROLE}'"],
          ["Check the subject's namespace in the RoleBinding.", "Deployments need get, list, patch, update in the apps group."]),
     see("retest", "Test again", "Ask the API server.",
         ["kubectl auth can-i patch deployments --as=system:serviceaccount:shop:ci-deployer -n shop"], how="yes")),
    ("What is the difference between Role and ClusterRole?",
     ["Speed", "A Role is limited to one namespace", "ClusterRole is read only", "None"], 1, "Scope is the difference."),
    consoles=(("kube", "k8s-rbac-ci-deployer"),))


K8S_PROD = lesson(
    "kubernetes-node-disk-pressure", "Kubernetes", "production", "A node runs out of disk and evicts pods",
    "Read node conditions, free space safely and clean up the evicted pods.",
    "When a node's disk fills, the kubelet protects itself by evicting pods and refusing new ones.",
    "A full car park: the attendant turns cars away until spaces are freed.",
    "Evictions look like application crashes. The cause is one level down, on the node.",
    ["node condition | a health flag such as DiskPressure", "eviction | the kubelet removing a pod", "image garbage | unused images on the node",
     "taint | keeps pods off a node"],
    "flowchart TB\n  disk[\"worker-2 disk full\"] --> kubelet --> cond[\"DiskPressure\"] --> evict[\"pods Evicted\"]\n  cond --> taint[\"NoSchedule taint\"]",
    ["kubelet thresholds | protect the node | the whole node stops", "cleanup | removes safe data | deleting live data",
     "evicted pod records | history | noise that hides real failures"],
    ["Pods Evicted | kubectl describe node | free disk on that node", "Pressure returns | largest directories and logs | set log rotation and limits",
     "Deployment below replicas | kubectl get pods | confirm scheduling resumed"],
    "Delete only what you can name: unused images, archived logs, old journal. Never live container data.",
    (see("look", "Read the node", "Describe worker-2 and list pods.", ["kubectl describe node worker-2", "kubectl get pods -n shop"],
         how="Find the DiskPressure condition and the Evicted pods."),
     task("repair", "Free space and clean up", "Prune unused images, remove the archived logs, trim the journal and delete failed pods.",
          all_tasks("kube"),
          ["ssh worker-2 crictl rmi --prune", "ssh worker-2 rm -rf /var/log/pods-archive", "ssh worker-2 journalctl --vacuum-size=2G",
           "kubectl delete pod --field-selector=status.phase=Failed -n shop"],
          ["Work on the node with ssh worker-2 COMMAND.", "crictl rmi --prune removes only unused images."]),
     see("confirm", "Confirm recovery", "Check node and pods.", ["kubectl get nodes", "kubectl get pods -n shop"],
         how="The node is Ready and no pod is Evicted.")),
    ("A node reports DiskPressure. What does the scheduler do?",
     ["Sends more pods", "Avoids placing new pods there", "Reboots it", "Deletes the node"], 1,
     "The pressure condition adds a taint."),
    consoles=(("kube", "k8s-node-disk-pressure-evicted"),), minutes=25)


LESSONS = (LINUX_PROD, RHEL_BEG, RHEL_INT, RHEL_ADV, RHEL_PROD, SHELL_ADV, SHELL_PROD, DOCKER_ADV, DOCKER_PROD, K8S_ADV, K8S_PROD)
