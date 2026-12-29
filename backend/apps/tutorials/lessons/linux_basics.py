"""Linux fundamentals: files, logs, permissions, users, shared directories and processes."""
from __future__ import annotations

from apps.labs.provisioner.simulation.linux_labs import add_group, add_user, mkdir, mkfile
from apps.labs.provisioner.simulation.lw_core import exists, lx
from apps.labs.provisioner.simulation.lw_fs import can
from apps.labs.provisioner.simulation.rhel_os import SimProcess

from .base import Lesson, quiz, read, run, task
from .track_kit import after
from .util import group_of, in_group, mode, text_of

# =========================================================================== 1: finding your way around
_RUNBOOK = "# Restart the web service\n1. Check the status first.\n2. Restart it.\n3. Check the status again.\n"


def _files_setup(env):
    s = env.state
    mkdir(s, "/srv/handover/runbooks", "755", "root")
    mkfile(s, "/srv/handover/README.txt", "Welcome. This folder is the handover from the previous administrator.\n"
           "Runbooks are in runbooks/. Phone numbers are in contacts.txt.\n")
    mkfile(s, "/srv/handover/contacts.txt", "database team: ext 4411\nnetwork team: ext 4422\n")
    mkfile(s, "/srv/handover/.oncall", "this week: dana\n")
    mkfile(s, "/srv/handover/runbooks/web-restart.md", _RUNBOOK)
    mkfile(s, "/srv/handover/runbooks/disk-full.md", "# Disk full\n1. Find the full filesystem with df -h.\n")


def _files_copied(env):
    if text_of(env, "/root/notes/web-restart.md") != _RUNBOOK:
        return False, "/root/notes/web-restart.md does not exist yet, or is not a copy of the runbook."
    return True, ""


def _files_listed(env):
    out = text_of(env, "/root/notes/runbooks.txt")
    if out is None:
        return False, "/root/notes/runbooks.txt does not exist yet."
    missing = [n for n in ("web-restart.md", "disk-full.md") if f"/srv/handover/runbooks/{n}" not in out]
    if missing:
        return False, f"The list does not contain the full path of {missing[0]}."
    return True, ""


FIND_YOUR_WAY = Lesson(
    slug="linux-find-your-way", tech="Linux", title="Find your way around a Linux server", level="beginner", minutes=15,
    summary="Move through directories, read files, copy them and search for them.",
    simple="A Linux machine is one tree of folders that starts at /. You are always standing in one folder, and every "
           "command acts from there unless you give it a full path.",
    analogy="It is like a building with one front door (/). Rooms contain rooms. `pwd` tells you which room you are in, "
            "`ls` turns on the light, `cd` walks to another room.",
    why="On a server there is no file explorer to click. Every incident starts with getting to the right directory and "
        "reading what is there.",
    words=(("path", "the address of a file, such as /srv/handover/README.txt"),
           ("absolute path", "starts with / and means the same place wherever you are"),
           ("relative path", "starts from the folder you are standing in"),
           ("hidden file", "a file whose name starts with a dot; plain ls does not show it")),
    diagram="flowchart TD\n  root[\"/\"] --> etc[\"/etc: settings\"]\n  root --> var[\"/var: logs and data that change\"]\n"
            "  root --> home[\"/root and /home: people\"]\n  root --> srv[\"/srv: what this server serves\"]\n  srv --> handover[\"/srv/handover\"]",
    parts=(("/etc", "configuration files", "services cannot find their settings"),
           ("/var/log", "log files", "you cannot see what happened"),
           ("/home and /root", "personal folders", "users have nowhere to keep their work"),
           ("/srv", "data served by this machine", "the application has nothing to hand out")),
    failures=(("No such file or directory", "pwd, then ls the parent folder", "use the absolute path, or correct the spelling (names are case sensitive)"),
              ("A file you expect is missing from ls", "ls -la", "it starts with a dot; -a shows it"),
              ("Permission denied", "ls -ld on the folder", "you need read permission on the folder, or a different user")),
    real_world="Joining a team, you are handed a server and a folder like this one. The first ten minutes are exactly "
               "these commands.",
    setup=_files_setup,
    steps=(
        read("intro", "Where you are",
             "The terminal on the right is a simulated RHEL server that only you use. You start as root in /root. "
             "Nothing you do here can break anything; Reset lesson rebuilds it."),
        run("look", "Look before you touch", "Ask where you are, then list the handover folder including hidden files.",
            ["pwd", "ls -la /srv/handover"], [r"pwd\b", r"ls\s+-\w*a\w*"],
            how="Lines that start with d are folders, lines that start with - are files. The dot file .oncall only appears because of -a."),
        run("read", "Walk in and read", "Change into the folder, then print the README.",
            ["cd /srv/handover", "cat README.txt"], [r"cd\s+\S*handover", r"cat\s+\S*README\.txt"],
            how="After cd, the relative name README.txt is enough. The README says where the runbooks are."),
        task("copy", "Take a copy of a runbook",
             "Create a folder /root/notes and copy the web restart runbook into it, keeping its name.",
             _files_copied,
             ["mkdir -p /root/notes", "cp /srv/handover/runbooks/web-restart.md /root/notes/"],
             ["mkdir makes a folder; cp takes a source and a destination.", "The runbook is in /srv/handover/runbooks/."]),
        task("find", "Make a list of the runbooks",
             "Write the full path of every .md file under /srv/handover into /root/notes/runbooks.txt.",
             _files_listed,
             ["find /srv/handover -name '*.md' > /root/notes/runbooks.txt"],
             ["find searches a folder tree: find WHERE -name PATTERN.", "Quote the pattern so the shell does not expand it, and use > to save the output."]),
        quiz("check", "Check your understanding",
             "You are in /var/log. Which path means /var/log/messages from anywhere on the system?",
             ["messages", "./messages", "/var/log/messages", "log/messages"], 2,
             "Only a path that starts with / is absolute. The others depend on the folder you are standing in."),
    ),
)

# =========================================================================== 2: reading logs
_LOG_PATH = "/var/log/webshop/app.log"
_LOG = "".join(f"2026-10-26T09:{m:02d}:{sec:02d}Z {level} {svc} {msg}\n" for m, sec, level, svc, msg in (
    (0, 4, "INFO", "web", "started on port 8080"), (0, 9, "INFO", "payment-api", "connected to bank gateway"),
    (1, 12, "INFO", "search", "index loaded"), (2, 40, "WARN", "payment-api", "bank gateway slow 2100ms"),
    (3, 2, "INFO", "web", "GET /checkout 200"), (3, 30, "ERROR", "payment-api", "timeout talking to bank gateway"),
    (4, 1, "INFO", "search", "query served"), (4, 19, "ERROR", "payment-api", "timeout talking to bank gateway"),
    (5, 55, "ERROR", "web", "500 on /checkout: upstream failed"), (6, 3, "INFO", "web", "GET / 200"),
    (7, 44, "ERROR", "payment-api", "timeout talking to bank gateway"), (8, 8, "WARN", "search", "index 80 percent of memory limit"),
    (9, 13, "ERROR", "web", "500 on /checkout: upstream failed"), (10, 0, "ERROR", "payment-api", "retry budget exhausted"),
    (11, 21, "INFO", "web", "GET /products 200"),
))
_ERRORS = [ln for ln in _LOG.splitlines() if " ERROR " in ln]


def _logs_setup(env):
    s = env.state
    mkdir(s, "/var/log/webshop", "755", "root")
    mkfile(s, _LOG_PATH, _LOG)


def _errors_saved(env):
    out = text_of(env, "/root/errors.txt")
    if out is None:
        return False, "/root/errors.txt does not exist yet."
    got = [ln for ln in out.splitlines() if ln.strip()]
    if got != _ERRORS:
        return False, f"/root/errors.txt has {len(got)} lines; it must hold exactly the {len(_ERRORS)} ERROR lines of the log."
    return True, ""


def _culprit_named(env):
    out = (text_of(env, "/root/culprit.txt") or "").strip()
    if out != "payment-api":
        return False, "/root/culprit.txt does not name the service with the most errors."
    return True, ""


READING_LOGS = Lesson(
    slug="linux-reading-logs", tech="Linux", title="Read logs and find the failing service", level="beginner", minutes=15,
    summary="Use tail, grep, sort and uniq to turn a noisy log into an answer.",
    simple="A log is a diary a program writes, one line per event. The job is not to read all of it but to filter it "
           "down to the lines that answer your question.",
    analogy="Like looking for one kind of receipt in a shoebox: pull out only that kind, then group them by shop and count.",
    why="Customers report that checkout fails. The log already says which part is failing; these tools get it out in seconds.",
    words=(("filter", "keep only the lines that match"), ("pipe", "the | sign: send one command's output into the next"),
           ("severity", "how bad an event is: INFO, WARN, ERROR")),
    diagram="flowchart LR\n  app[\"webshop services\"] --> log[\"/var/log/webshop/app.log\"]\n  log --> grep[\"grep ERROR\"]\n"
            "  grep --> awk[\"awk: service column\"]\n  awk --> count[\"sort | uniq -c\"]\n  count --> answer[\"which service\"]",
    parts=(("tail", "shows the newest lines", "you read old history instead of what is happening now"),
           ("grep", "keeps matching lines", "you scroll through thousands of lines by eye"),
           ("sort and uniq -c", "group equal lines and count them", "you guess which error is most frequent")),
    failures=(("grep prints nothing", "check the spelling and case; try grep -i", "logs are case sensitive unless you ignore case"),
              ("uniq -c shows the same value twice", "uniq only joins lines that are next to each other", "sort before uniq"),
              ("The log is empty", "ls -l the file and check the service is running", "it may log somewhere else, for example the journal")),
    real_world="This pipeline, with a different column, finds the noisiest client IP, the most common status code or the "
               "host that produces the most alerts.",
    setup=_logs_setup,
    steps=(
        run("tail", "See the newest events", "Print the last five lines of the application log.",
            ["tail -n 5 /var/log/webshop/app.log"], [r"tail\s+.*app\.log"],
            how="Each line is: time, severity, service, message. The last lines are the most recent."),
        run("grep", "Keep only the errors", "Show the ERROR lines, then ask grep just to count them.",
            ["grep ERROR /var/log/webshop/app.log", "grep -c ERROR /var/log/webshop/app.log"],
            [r"grep\s+(?!-c)\S*\s*ERROR\s+\S*app\.log", r"grep\s+-c\s+\S*ERROR\S*\s+\S*app\.log"],
            how="-c prints the number of matching lines instead of the lines."),
        run("group", "Count errors per service",
            "Take the third column (the service) from the error lines, group equal names and sort by count.",
            ["grep ERROR /var/log/webshop/app.log | awk '{print $3}' | sort | uniq -c | sort -rn"],
            [r"grep\s+.*ERROR.*\|\s*awk\s+.*\$3.*\|\s*sort.*\|\s*uniq\s+-c"],
            how="The first number is how many errors that service logged. The top line is where to look first."),
        task("save", "Attach the evidence", "Save the ERROR lines, and only those, to /root/errors.txt.",
             _errors_saved, ["grep ERROR /var/log/webshop/app.log > /root/errors.txt"],
             ["You already have the command that prints them.", "> writes the output into a file."]),
        task("name", "Name the culprit", "Write the name of the service with the most errors into /root/culprit.txt.",
             after(_culprit_named, (r"(?:uniq|awk|sort|grep)\b.*app\.log", "a count of the errors per service")), ["echo payment-api > /root/culprit.txt"],
             ["Look at the counting step again.", "echo NAME > /root/culprit.txt"]),
        quiz("check", "Check your understanding",
             "Errors from web say \"upstream failed\" and errors from payment-api say \"timeout talking to bank gateway\". "
             "What is the best reading?",
             ["The web server is the root cause", "The web errors are probably a result of payment-api failing",
              "Both are unrelated", "The log is wrong"], 1,
             "web calls payment-api for checkout. When the dependency times out, the caller logs its own error: follow the chain to the first failure."),
    ),
)

# =========================================================================== 3: permissions
_DEPLOY = "/opt/deploy/deploy.sh"
_SECRET = "/opt/deploy/secrets.env"


def _perm_setup(env):
    s = env.state
    mkdir(s, "/opt/deploy", "755", "root")
    mkfile(s, _DEPLOY, "#!/bin/bash\n# copies the release into place\n", "644")
    mkfile(s, _SECRET, "DB_PASSWORD=changeme\n", "644")
    add_user(s, "intern")


def _deploy_executable(env):
    m = mode(env, _DEPLOY)
    return m == "750", f"{_DEPLOY} has mode {m}; it needs rwx for the owner, r-x for the group, nothing for others."


def _secret_closed(env):
    if text_of(env, _SECRET) is None:
        return False, f"{_SECRET} must still exist."
    m = mode(env, _SECRET)
    if m != "600" or can(env.state, "intern", _SECRET, "r"):
        return False, f"{_SECRET} has mode {m}; only the owner should be able to read and write it."
    return True, ""


PERMISSIONS = Lesson(
    slug="linux-permissions", tech="Linux", title="File permissions: who may read, write and run", level="beginner", minutes=20,
    summary="Read the rwx bits, make a script runnable and stop a password file being readable by everyone.",
    simple="Every file has an owner, a group and three sets of switches: what the owner may do, what the group may do, "
           "and what everybody else may do. The switches are read, write and execute.",
    analogy="An office with three key types: your own desk key, the team room key and the lobby pass. Each opens different things.",
    why="Wrong permissions cause two opposite problems: things that will not run, and secrets that anyone can read.",
    words=(("mode", "the permission bits written as three digits, such as 750"), ("r = 4, w = 2, x = 1", "add them up to get one digit"),
           ("owner", "the user the file belongs to"), ("others", "everyone who is neither the owner nor in the group")),
    diagram="flowchart LR\n  who{\"Who is asking?\"} -->|owner| u[\"first digit\"]\n  who -->|member of the group| g[\"second digit\"]\n"
            "  who -->|anyone else| o[\"third digit\"]\n  u --> bits[\"r=4 w=2 x=1\"]\n  g --> bits\n  o --> bits",
    parts=(("r", "read a file, or list a directory", "Permission denied when opening"),
           ("w", "change a file, or create and delete inside a directory", "edits and new files fail"),
           ("x", "run a file, or enter a directory", "scripts will not start and cd fails")),
    failures=(("./script.sh: Permission denied", "ls -l the script", "add execute permission with chmod"),
              ("Another user can read a secret", "su - USER -c 'cat FILE'", "remove the bits for others: chmod 600"),
              ("chmod 777 \"fixed\" it", "ls -l shows rwxrwxrwx", "never leave 777; grant only the user or group that needs it")),
    real_world="Deploy keys, .env files and scheduled scripts all depend on these bits. SSH even refuses a private key that others can read.",
    setup=_perm_setup,
    steps=(
        run("list", "Read the bits", "List the deploy folder in long form.", ["ls -l /opt/deploy"], [r"ls\s+-\w*l"],
            how="-rw-r--r-- reads as: a file; owner may read and write; group may read; others may read. No x anywhere."),
        run("denied", "See it fail", "Try to run the deploy script. It is supposed to fail.",
            ["/opt/deploy/deploy.sh"], [r"(?:/opt/deploy/|\./)deploy\.sh"], ok_codes=(126,),
            how="Exit status 126 means the file was found but may not be executed, even for root."),
        run("leak", "Prove the leak", "intern is an ordinary account. Read the password file as that user.",
            ["su - intern -c 'cat /opt/deploy/secrets.env'"], [r"su\s+(?:-\s+)?intern\s+-c\s+.*secrets\.env"],
            how="It prints the password. Everyone on this machine can read it."),
        task("exec", "Make the script runnable", "Give deploy.sh mode 750: full rights for the owner, read and run for the group, nothing for others.",
             _deploy_executable, ["chmod 750 /opt/deploy/deploy.sh"], ["7 = 4+2+1, 5 = 4+1.", "chmod MODE FILE"]),
        task("secret", "Close the leak", "Change secrets.env so that only its owner can read and write it.",
             _secret_closed, ["chmod 600 /opt/deploy/secrets.env"], ["6 = read + write.", "Group and others both get 0."]),
        quiz("check", "Check your understanding", "What does mode 640 allow?",
             ["Owner read/write, group read, others nothing", "Owner read, group write, others execute",
              "Everyone read", "Owner everything, group nothing"], 0,
             "6 is read+write for the owner, 4 is read for the group, 0 is nothing for others."),
    ),
)

# =========================================================================== 4: users and groups


def _users_setup(env):
    s = env.state
    add_user(s, "sam")


def _group_and_user(env):
    s = env.state
    if "devops" not in s.groups:
        return False, "There is no devops group yet."
    if "dana" not in s.users:
        return False, "There is no dana account yet."
    if not in_group(env, "dana", "devops"):
        return False, "dana is not a member of devops."
    return True, ""


def _sam_locked(env):
    u = env.state.users.get("sam")
    if u is None:
        return False, "Do not delete sam yet: the files still need an owner."
    if not u.locked:
        return False, "sam's password is not locked."
    if not u.shell.endswith("nologin"):
        return False, f"sam still has the login shell {u.shell}."
    return True, ""


USERS_GROUPS = Lesson(
    slug="linux-users-groups", tech="Linux", title="Users and groups: joiners and leavers", level="beginner", minutes=15,
    summary="Create an account, give it team access with a group, and disable the account of someone who left.",
    simple="Every person and every service runs as a user. A group is a named list of users, so you can give access to "
           "the list instead of to each person.",
    analogy="A badge (user) and the teams printed on it (groups). Doors are opened for teams, not for individual names.",
    why="Access reviews, onboarding and offboarding are all done with these few commands.",
    words=(("uid", "the number the system really uses for a user"), ("primary group", "the group new files get by default"),
           ("supplementary group", "extra memberships that grant more access"), ("nologin", "a shell that refuses interactive login")),
    diagram="flowchart LR\n  dana[\"user dana\"] --> devops[\"group devops\"]\n  devops --> files[\"team files\"]\n  devops --> sudo[\"team sudo rules\"]\n"
            "  sam[\"user sam (left)\"] -.locked.-> none[\"no login\"]",
    parts=(("/etc/passwd", "the list of accounts", "nobody can be looked up"),
           ("/etc/group", "the list of groups and members", "team permissions stop working"),
           ("/etc/shadow", "password hashes and locking", "passwords cannot be checked")),
    failures=(("A user was added to a group but still has no access", "id USER", "the user must log in again to pick up new groups"),
              ("usermod -G removed other memberships", "id USER", "always use -aG (append); -G alone replaces the whole list"),
              ("A leaver can still log in", "check the shell and lock state", "lock the password and set the shell to nologin; also remove SSH keys")),
    real_world="Every ticket that says \"please give the new engineer the same access as the team\" is this lesson.",
    setup=_users_setup,
    steps=(
        run("who", "See an account", "Look at the existing account sam.", ["id sam"], [r"id\s+sam"],
            how="uid and gid are numbers with names in brackets; groups lists every membership."),
        task("join", "Onboard dana", "Create the group devops and the user dana, then add dana to devops without removing any other group.",
             _group_and_user, ["groupadd devops", "useradd dana", "usermod -aG devops dana"],
             ["Three commands: groupadd, useradd, usermod.", "-aG means append to supplementary groups."]),
        run("verify", "Verify, do not assume", "Check what dana can now be matched against.", ["id dana"], [r"id\s+dana"],
            how="devops must appear after groups=."),
        task("leave", "Offboard sam", "sam has left. Lock the password and set the login shell to /sbin/nologin. Keep the account.",
             _sam_locked, ["usermod -L -s /sbin/nologin sam"], ["usermod -L locks the password.", "usermod -s SHELL changes the shell."]),
        quiz("check", "Check your understanding", "Why is `usermod -G docker dana` dangerous for an existing user?",
             ["It deletes dana's home folder", "It replaces all supplementary groups with just docker",
              "It locks the account", "It changes the uid"], 1,
             "Without -a the list is replaced, so dana silently loses every other membership."),
    ),
)

# =========================================================================== 5: shared directory
_SHARE = "/srv/atlas"
_PLAN = "/srv/atlas/plan.md"


def _share_setup(env):
    s = env.state
    add_group(s, "atlas-dev")
    add_user(s, "dana", groups=("atlas-dev",))
    add_user(s, "kim", groups=("atlas-dev",))


def _share_made(env):
    if not exists(env.state, _SHARE):
        return False, f"{_SHARE} does not exist yet."
    if group_of(env, _SHARE) != "atlas-dev":
        return False, f"{_SHARE} belongs to group {group_of(env, _SHARE)}, not atlas-dev."
    m = mode(env, _SHARE)
    return m == "2770", f"{_SHARE} has mode {m}; it needs the setgid bit, full group rights and nothing for others (2770)."


def _plan_shared(env):
    if text_of(env, _PLAN) is None:
        return False, f"{_PLAN} does not exist."
    if not can(env.state, "kim", _PLAN, "w"):
        return False, "kim still cannot write to plan.md."
    return True, ""


SHARED_DIR = Lesson(
    slug="linux-shared-directory", tech="Linux", title="A team folder where new files stay shared", level="intermediate", minutes=20,
    summary="Use group ownership and the setgid bit, then see why the group still cannot edit and fix it.",
    simple="Normally a new file belongs to the group of whoever made it. A folder with the setgid bit instead gives new "
           "files the folder's group, so the whole team stays on them.",
    analogy="A project cabinet where every paper filed in it is automatically stamped with the project name.",
    why="Without it, shared folders slowly fill with files only their creator can use, and someone ends up running chmod 777.",
    words=(("setgid directory", "new entries inherit the directory's group"), ("umask", "the permissions removed from every new file"),
           ("2770", "setgid (2), owner rwx, group rwx, others none")),
    diagram="flowchart LR\n  dana --> dir[\"/srv/atlas<br/>group atlas-dev, mode 2770\"]\n  kim --> dir\n  dir --> f[\"new files get group atlas-dev\"]\n"
            "  other[\"anyone else\"] -.denied.-> dir",
    parts=(("group ownership", "names the team that has access", "access has to be granted person by person"),
           ("setgid bit", "keeps new files in that group", "each file gets its creator's private group"),
           ("group write bit on files", "lets teammates edit", "teammates can read but not change")),
    failures=(("Teammate cannot see the folder", "id USER and ls -ld", "add the user to the group; they must log in again"),
              ("New files have the wrong group", "ls -ld shows no s in the group bits", "chmod g+s on the folder"),
              ("Group can read but not edit new files", "ls -l shows rw-r--r--", "umask 022 removed group write; use umask 002 for the team or a default ACL")),
    real_world="Shared release folders, data drops between services and team scratch space are all built this way.",
    setup=_share_setup,
    steps=(
        task("make", "Build the folder", "Create /srv/atlas, give it to the group atlas-dev, and set mode 2770.",
             _share_made, ["mkdir -p /srv/atlas", "chgrp atlas-dev /srv/atlas", "chmod 2770 /srv/atlas"],
             ["mkdir, chgrp, chmod.", "The leading 2 is the setgid bit."]),
        run("create", "Create a file as dana", "Act as dana and create the plan, then look at it.",
            ["su - dana -c 'touch /srv/atlas/plan.md'", "ls -l /srv/atlas"],
            [r"su\s+(?:-\s+)?dana\s+-c\s+.*touch\s+/srv/atlas/plan\.md", r"ls\s+-\w*l"],
            how="The group column says atlas-dev although dana's own group is dana: that is setgid at work. But the group bits are r--."),
        task("write", "Let the team edit it", "kim cannot change plan.md yet. As its owner dana, add group write permission.",
             _plan_shared, ["su - dana -c 'chmod g+w /srv/atlas/plan.md'"],
             ["chmod accepts symbolic modes: g+w adds write for the group.", "Run it as dana with su - dana -c '...'."]),
        quiz("check", "Check your understanding", "What does the setgid bit on a directory do?",
             ["Runs files in it as root", "Makes new files inherit the directory's group", "Stops deletion by others", "Hides the directory"], 1,
             "Preventing others from deleting your files is the sticky bit; setgid is about group inheritance."),
    ),
)

# =========================================================================== 6: processes
_RUNAWAY, _SERVER = 2211, 1840


def _proc_setup(env):
    s = env.state
    add_user(s, "webshop", system=True)
    s.processes.append(SimProcess(_SERVER, "webshop", 1.4, 6.0, "/opt/webshop/bin/webshop-server"))
    s.processes.append(SimProcess(_RUNAWAY, "webshop", 97.0, 3.5, "/opt/webshop/bin/report-gen --all"))
    lx(s).setdefault("proc", {})[str(_RUNAWAY)] = {"ignore": ["TERM"], "stat": "R"}


def _runaway_gone(env):
    pids = {p.pid for p in env.state.processes}
    if _SERVER not in pids:
        return False, "The web shop server was stopped. That is the collateral damage to avoid; use Reset lesson."
    if _RUNAWAY in pids:
        return False, f"Process {_RUNAWAY} is still running."
    return True, ""


PROCESSES = Lesson(
    slug="linux-processes", tech="Linux", title="Find and stop a runaway process", level="beginner", minutes=15,
    summary="Find what is eating the CPU, try a polite stop, then force it, without touching the service next to it.",
    simple="A process is a running program. Each has a number, the PID. You stop one by sending it a signal.",
    analogy="SIGTERM is asking someone to finish up and leave. SIGKILL is security carrying them out: it always works but "
            "they cannot tidy their desk.",
    why="A slow server is very often one process. Killing the wrong one turns a slow site into a dead one.",
    words=(("PID", "process ID, the number you act on"), ("SIGTERM (15)", "please exit; the program may clean up or ignore it"),
           ("SIGKILL (9)", "the kernel ends it; cannot be ignored, no cleanup")),
    diagram="flowchart LR\n  you -->|kill PID| term[\"SIGTERM\"]\n  term --> p{\"process handles it?\"}\n  p -->|yes| clean[\"cleans up and exits\"]\n"
            "  p -->|ignores it| still[\"still running\"]\n  still -->|kill -9| dead[\"kernel removes it\"]",
    parts=(("ps", "lists processes", "you cannot tell what is using the machine"),
           ("kill", "sends a signal", "the only option left is a reboot"),
           ("the owner column", "says which service the process belongs to", "you may stop something critical")),
    failures=(("kill returns no error but the process remains", "ps -p PID", "it ignores or is slow to handle SIGTERM; wait, then kill -9"),
              ("The process comes back", "systemctl status of the owning service", "a service manager restarts it; stop the service instead"),
              ("Operation not permitted", "check which user you are", "you can only signal your own processes unless you are root")),
    real_world="Report jobs, stuck imports and leaking workers are the usual suspects. Always note the command line before killing it, for the developers.",
    setup=_proc_setup,
    steps=(
        run("top", "Who is using the CPU?", "List all processes, highest CPU first.", ["ps aux --sort=-%cpu"], [r"ps\s+aux"],
            how="Columns: user, PID, %CPU, %MEM, ..., command. report-gen is at the top; webshop-server is the service you must keep."),
        run("term", "Ask nicely first", "Send the default signal to the runaway, then check whether it is still there.",
            [f"kill {_RUNAWAY}", f"ps -p {_RUNAWAY}"], [rf"kill\s+(?:-15\s+|-TERM\s+|-s\s+TERM\s+)?{_RUNAWAY}\b", rf"ps\s+(?:-p\s*)?{_RUNAWAY}|ps\s+-p\s+{_RUNAWAY}"],
            how="kill prints nothing even though the process ignored the signal. Only looking again tells you."),
        task("force", "Force it", "Get rid of the report job. Leave the web shop server running.", _runaway_gone,
             [f"kill -9 {_RUNAWAY}"], ["Signal 9 cannot be ignored.", "Double-check the PID before you press enter."]),
        quiz("check", "Check your understanding", "Why try SIGTERM before SIGKILL?",
             ["SIGKILL only works for root", "SIGTERM lets the program save state and close files", "SIGTERM is faster", "SIGKILL reboots the machine"], 1,
             "SIGKILL gives the program no chance to flush data, remove lock files or finish a transaction."),
    ),
)

LESSONS = (FIND_YOUR_WAY, READING_LOGS, PERMISSIONS, USERS_GROUPS, SHARED_DIR, PROCESSES)
