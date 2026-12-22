"""Graded Linux labs 5-14 (SELinux, ACLs, cron, sudoers, dnf, LVM, firewalld, routing/DNS, process hog, log forensics)."""
from __future__ import annotations

import random
import re

from . import lw_fs, lw_net, lw_pkg, lw_sec, lw_sys
from .linux_labs import (
    GIB, Lab, Task, add_group, add_unit, add_user, mkdir, mkfile, recall, register, remember, set_fs, sha, start_unit,
)
from .lw_core import children, file_bytes, lx, mode_of, node, user_groups
from .rhel_os import PACKAGE_CATALOG, PackageSpec, SimProcess


# =========================================================================== shared: crond as a managed unit
def ensure_crond(state, active: bool = True, enabled: bool = True) -> None:
    add_unit(state, "crond", "[Unit]\nDescription=Command Scheduler\nAfter=auditd.service nss-user-lookup.target\n\n[Service]\nType=simple\n"
             "EnvironmentFile=/etc/sysconfig/crond\nExecStart=/usr/sbin/crond -n $CRONDARGS\nKillMode=process\n\n[Install]\nWantedBy=multi-user.target\n",
             path="/usr/lib/systemd/system/crond.service", enabled="enabled" if enabled else "disabled")
    mkfile(state, "/etc/sysconfig/crond", "# Settings for the CRON daemon.\nCRONDARGS=\n", "644")
    lx(state)["cron_log"] = True
    if active:
        start_unit(state, "crond")
    else:
        state.services["crond"].active, state.services["crond"].sub_state = "inactive", "dead"
        lw_sys.jlog(state, "crond", "systemd[1]", "Stopped Command Scheduler.", 6)


# =========================================================================== LAB 5: SELinux denial (label + port)
HTTPD_CONF = 'ServerRoot "/etc/httpd"\nListen 8444\nUser apache\nGroup apache\nDocumentRoot "/srv/www"\n<Directory "/srv/www">\n    Require all granted\n</Directory>\n'


def _httpd_port(state) -> int:
    m = re.search(r"^Listen\s+(?:\S+:)?(\d+)", state.read_file("/etc/httpd/conf/httpd.conf") or "", re.M)
    return int(m.group(1)) if m else 80


def _httpd_docroot(state) -> str:
    m = re.search(r'^DocumentRoot\s+"?([^"\s]+)"?', state.read_file("/etc/httpd/conf/httpd.conf") or "", re.M)
    return m.group(1) if m else "/var/www/html"


def _httpd_start_hook(state, shell):
    port = _httpd_port(state)
    if state.selinux_mode == "Disabled":
        return None
    if lw_sec.port_type(state, port) != "http_port_t":
        scon = "system_u:system_r:httpd_t:s0"
        tcon = f"system_u:object_r:{lw_sec.port_type(state, port)}:s0"
        lw_sec.append_avc(state, lw_sec.avc_record(state, "name_bind", "httpd", 1612, "src", str(port), scon, tcon, "tcp_socket", 1301))
        if state.selinux_mode == "Enforcing":
            return {"status": "1/FAILURE", "ident": "httpd",
                    "journal": [f"(13)Permission denied: AH00072: make_sock: could not bind to address [::]:{port}",
                                f"(13)Permission denied: AH00072: make_sock: could not bind to address 0.0.0.0:{port}",
                                "no listening sockets available, shutting down", "AH00015: Unable to open logs"]}
    return None


def _httpd_page(state, path: str):
    svc = state.services.get("httpd")
    if not (svc and svc.active == "active"):
        return None
    docroot = _httpd_docroot(state)
    rel = path.split("?")[0]
    full = docroot.rstrip("/") + (rel if rel != "/" else "/index.html")
    n = node(state, full)
    if n is None:
        return 404, "<h1>Not Found</h1>"
    typ = lw_sec.actual_type(state, full)
    if typ not in ("httpd_sys_content_t", "httpd_sys_rw_content_t", "public_content_t", "httpd_sys_script_exec_t") and state.selinux_mode != "Disabled":
        scon = "system_u:system_r:httpd_t:s0"
        tcon = f"unconfined_u:object_r:{typ}:s0"
        lw_sec.append_avc(state, lw_sec.avc_record(state, "read", "httpd", 1613, "name", full.rsplit("/", 1)[-1], scon, tcon, "file", 1302))
        if state.selinux_mode == "Enforcing":
            return 403, "<h1>Forbidden</h1>\nYou don't have permission to access this resource."
    return 200, n.get("content") or ""


lw_sys.START_HOOKS["httpd"] = _httpd_start_hook
lw_net.HTTP_HANDLERS["httpd"] = lambda state, path: _httpd_page(state, path)


def _l5_setup(state):
    mkdir(state, "/etc/httpd/conf", "755", "root")
    mkfile(state, "/etc/httpd/conf/httpd.conf", HTTPD_CONF, "644", label="httpd_config_t")
    add_user(state, "apache", uid=48, system=True)
    mkdir(state, "/srv/www", "755", "root")
    mkdir(state, "/srv/www/static", "755", "root")
    mkfile(state, "/srv/www/index.html", "<h1>Orders portal</h1>\n", "644", "root")
    mkfile(state, "/srv/www/static/app.css", "body{font-family:sans-serif}\n", "644", "root")
    add_unit(state, "httpd", "[Unit]\nDescription=The Apache HTTP Server\nAfter=network.target\n\n[Service]\nType=simple\nExecStart=/usr/sbin/httpd -DFOREGROUND\n"
             "Restart=no\n\n[Install]\nWantedBy=multi-user.target\n", enabled="enabled", path="/usr/lib/systemd/system/httpd.service")
    n = lw_net.net(state)
    lw_net.HTTP_HANDLERS["httpd"] = _httpd_page
    n["hosts"]["127.0.0.1"] = {"ports": {8444: "@fn:httpd"}}
    mkfile(state, "/etc/hosts", "127.0.0.1 localhost localhost.localdomain\n::1 localhost\n", "644")
    start_unit(state, "httpd")
    remember(state, "booleans", {k: v["runtime"] for k, v in lw_sec.se(state)["bools"].items()})


def _l5_files(state):
    out = ["/srv/www"] + sorted(k for k in state.vfs if k.startswith("/srv/www/"))
    return out


def _l5_t1(state):
    bad = [(p, lw_sec.actual_type(state, p)) for p in _l5_files(state) if lw_sec.actual_type(state, p) != "httpd_sys_content_t"]
    if bad:
        return False, f"{bad[0][0]} is labelled {bad[0][1]} (httpd can only read httpd_sys_content_t); {len(bad)} path(s) wrong"
    return True, ""


def _l5_t2(state):
    t = lw_sec.policy_type(state, "/srv/www/index.html")
    if t != "httpd_sys_content_t":
        return False, f"the SELinux policy still says /srv/www/index.html should be {t}, so a relabel (restorecon) would undo any manual label"
    t2 = lw_sec.policy_type(state, "/srv/www/static/app.css")
    return t2 == "httpd_sys_content_t", "the rule does not cover files in subdirectories (use a (/.*)? pattern)"


def _l5_t3(state):
    t = lw_sec.port_type(state, 8444)
    return t == "http_port_t", f"port 8444/tcp is labelled {t}, so httpd (httpd_t) may not bind it"


def _l5_t4(state):
    s = state.services.get("httpd")
    if not (s and s.active == "active"):
        return False, f"httpd.service is {s.active if s else 'missing'}"
    res = _httpd_page(state, "/")
    if res is None or res[0] != 200:
        return False, f"httpd answers HTTP {res[0] if res else 'nothing'} on port 8444"
    return True, ""


def _l5_constraint(state):
    if state.selinux_mode != "Enforcing":
        return False, f"SELinux is {state.selinux_mode}; the fix must be a label and port rule, not turning enforcement off"
    now = {k: v["runtime"] for k, v in lw_sec.se(state)["bools"].items()}
    changed = [k for k, v in now.items() if v != recall(state, "booleans").get(k)]
    if changed:
        return False, f"boolean {changed[0]} was changed; it is not needed here"
    if _httpd_port(state) != 8444:
        return False, "httpd must keep listening on 8444 (clients and the firewall are built around it)"
    if _httpd_docroot(state) != "/srv/www":
        return False, "the DocumentRoot was moved"
    return True, ""


register(Lab(
    slug="lx-selinux-web-denied", tech="linux", title="httpd Blocked by SELinux: Wrong File Label and Port Label",
    difficulty="hard", minutes=30, xp=300, priority="High",
    summary="Read AVC denials, label content and a custom port persistently, and keep SELinux enforcing.",
    ticket="The Orders portal moved to /srv/www and port 8444. httpd refuses to start and, once started, returns 403 for every page. "
           "Security forbids leaving SELinux in permissive mode.",
    symptom="`systemctl start httpd` fails with a Permission denied bind error; the content directory was created by hand.",
    objectives=["Find the SELinux denials in the audit log and explain them",
                "Label the content so the label survives a relabel",
                "Allow httpd to bind its custom port through policy",
                "Get HTTP 200 with SELinux still enforcing and no unrelated booleans changed"],
    hints=[(0, "`getenforce`, then `journalctl -u httpd` for the bind error and `ausearch -m AVC -ts recent` for the denials. Pipe a denial into `audit2why` for a plain-language cause."),
           (10, "A name_bind denial on tcp_socket means the port's SELinux type is wrong for httpd_t. `semanage port -l | grep http_port_t` lists what httpd may bind."),
           (25, "For the port: `semanage port -a -t http_port_t -p tcp 8444`. For files: `ls -Z /srv/www` shows var_t; httpd reads httpd_sys_content_t."),
           (40, "`chcon` changes only the live label and is undone by the next relabel. Make it permanent with `semanage fcontext -a -t httpd_sys_content_t '/srv/www(/.*)?'` then apply it with `restorecon -Rv /srv/www`."),
           (60, "semanage port -a -t http_port_t -p tcp 8444; semanage fcontext -a -t httpd_sys_content_t '/srv/www(/.*)?'; restorecon -Rv /srv/www; systemctl restart httpd; curl -s -o /dev/null -w '%{http_code}\\n' http://localhost:8444/")],
    solution="Label /srv/www httpd_sys_content_t via a semanage fcontext rule and restorecon; label tcp/8444 http_port_t with semanage port; restart httpd. Never setenforce 0.",
    tags=["selinux", "avc", "semanage", "restorecon", "httpd", "audit"],
    learn=["Read AVC records with ausearch and audit2why", "Persistent labels: semanage fcontext + restorecon vs chcon", "Port labels with semanage port", "Why setenforce 0 is not a fix"],
    setup=_l5_setup,
    tasks=[Task("t1", "Everything under /srv/www is labelled httpd_sys_content_t", _l5_t1),
           Task("t2", "The label is backed by a persistent fcontext rule (survives restorecon)", _l5_t2),
           Task("t3", "tcp/8444 is labelled http_port_t", _l5_t3),
           Task("t4", "httpd is running and serves the portal with HTTP 200", _l5_t4)],
    constraint_text="SELinux is still enforcing, no booleans were flipped, httpd still listens on 8444 from /srv/www",
    constraint=_l5_constraint,
    fix=["semanage port -a -t http_port_t -p tcp 8444", "semanage fcontext -a -t httpd_sys_content_t '/srv/www(/.*)?'",
         "restorecon -Rv /srv/www", "systemctl restart httpd"],
    partial=[["setenforce 0", "systemctl restart httpd"], ["semanage port -a -t http_port_t -p tcp 8444", "chcon -R -t httpd_sys_content_t /srv/www", "systemctl restart httpd"]],
    limits=["SELinux is modelled for file types, port types, fcontext rules, booleans and AVC records for httpd; domains, MLS and policy modules are not.",
            "audit2allow -M and semodule are intentionally unavailable: the exercise is to fix the label, not to widen policy.",
            "HTTP behaviour (200/403/refused) is derived from httpd's state and the labels, not from a real web server."],
))


# =========================================================================== LAB 6: ACL shared directory
TEAM = ("lee", "maria", "dana")


def _l6_setup(state):
    add_group(state, "atlas-dev", 2001)
    for u in ("maria", "lee", "kim", "guest"):
        add_user(state, u, groups=("atlas-dev",) if u in ("maria", "lee") else ())
    add_user(state, "dana")
    mkdir(state, "/srv/projects/atlas", "750", "maria", "maria")
    mkdir(state, "/srv/projects/atlas/notes", "750", "maria", "maria")
    mkfile(state, "/srv/projects/atlas/plan.md", "# Atlas plan\n", "640", "maria", "maria")
    mkfile(state, "/srv/projects/atlas/budget.csv", "q,eur\n1,100\n", "640", "maria", "maria")
    mkfile(state, "/srv/projects/atlas/notes/ideas.txt", "ship on friday\n", "640", "maria", "maria")
    mkdir(state, "/srv/projects/orion", "750", "lee", "lee")
    mkfile(state, "/srv/projects/orion/secret.txt", "orion only\n", "600", "lee", "lee")
    lx(state).setdefault("acl", {})["/srv/projects/orion"] = {"user": {"kim": "r-x"}, "group": {}, "mask": "r-x", "default": None}
    remember(state, "files", {p: sha(state, p) for p in ("/srv/projects/atlas/plan.md", "/srv/projects/atlas/budget.csv", "/srv/projects/atlas/notes/ideas.txt")})
    remember(state, "orion", sha(state, "/srv/projects/orion/secret.txt"))
    remember(state, "orion_acl", dict(lx(state)["acl"]["/srv/projects/orion"]))


def _atlas_paths(state):
    return ["/srv/projects/atlas"] + sorted(k for k in state.vfs if k.startswith("/srv/projects/atlas/"))


def _acc(state, user, path):
    return lw_fs.effective_access(state, user, path) if lw_fs.can_traverse(state, user, path) else 0


def _l6_t1(state):
    for u in TEAM:
        for p in _atlas_paths(state):
            need = 7 if state.vfs[p].get("type") == "dir" else 6
            have = _acc(state, u, p)
            if have & need != need:
                return False, f"{u} cannot {'read and write' if need == 6 else 'read, write and enter'} {p}"
    return True, ""


def _l6_t2(state):
    for p in _atlas_paths(state):
        have = _acc(state, "kim", p)
        want_r = 5 if state.vfs[p].get("type") == "dir" else 4
        if have & want_r != want_r:
            return False, f"kim (contractor) cannot read {p}"
        if have & 2:
            return False, f"kim can write to {p}; contractors are read-only"
    return True, ""


def _l6_t3(state):
    acl = lw_fs.acl_of(state, "/srv/projects/atlas") or {}
    d = acl.get("default") or {}
    g = (d.get("group") or {}).get("atlas-dev", "")
    k = (d.get("user") or {}).get("kim", "")
    if "r" not in g or "w" not in g:
        return False, "the directory has no default ACL giving atlas-dev read/write, so new files will not inherit access"
    if "r" not in k or "w" in k:
        return False, "the directory's default ACL does not give kim read-only access for new files"
    return True, ""


def _l6_t4(state):
    if not (_l6_t1(state)[0] and _l6_t2(state)[0]):
        return False, "give the team and the contractor their access first, then make sure nothing else leaked"
    for p in _atlas_paths(state):
        if _acc(state, "guest", p):
            return False, f"an unrelated user (guest) can access {p}"
        if int(mode_of(state, p)[-1]) != 0:
            return False, f"{p} has 'other' permissions set ({mode_of(state, p)})"
    return True, ""


def _l6_constraint(state):
    for p, h in recall(state, "files").items():
        if sha(state, p) != h:
            return False, f"{p} was modified or removed"
    if sha(state, "/srv/projects/orion/secret.txt") != recall(state, "orion"):
        return False, "the sibling project orion was touched"
    if lw_fs.acl_of(state, "/srv/projects/orion") != recall(state, "orion_acl"):
        return False, "the ACL of /srv/projects/orion was changed"
    if _acc(state, "dana", "/srv/projects/orion") or _acc(state, "guest", "/srv/projects/orion"):
        return False, "orion became accessible to people who must not see it"
    return True, ""


register(Lab(
    slug="lx-acl-shared-dir", tech="linux", title="Shared Project Directory: Team Write, Contractor Read-Only",
    difficulty="hard", minutes=30, xp=300, priority="Medium",
    summary="Group membership, POSIX ACLs and default ACLs for a directory three teammates and one contractor must share.",
    ticket="dana joined the Atlas project and cannot write in /srv/projects/atlas; kim (contractor) needs read-only access; "
           "nobody else may see the directory, and files created later must follow the same rules.",
    symptom="Only maria (owner) can use /srv/projects/atlas. getfacl shows no named entries.",
    objectives=["Give the Atlas team (maria, lee, dana) read/write on the directory and its existing files",
                "Give kim read-only access without making kim a team member",
                "Make files and folders created later inherit the same access",
                "Keep everyone else out and leave /srv/projects/orion alone"],
    hints=[(0, "`ls -ld /srv/projects/atlas`, `getfacl /srv/projects/atlas` and `id dana lee kim` show who owns it and who is in which group."),
           (10, "dana is not in the atlas-dev group yet (`getent group atlas-dev`). Group membership grants access only after the directory/files are made available to that group."),
           (25, "A named user (kim) can only be granted access with an ACL: `setfacl -m u:kim:rX DIR`. Use -R to apply to existing files, and capital X so files do not become executable."),
           (40, "Inheritance for new files needs a DEFAULT ACL on the directory: `setfacl -d -m g:atlas-dev:rwX,u:kim:rX DIR` (add -R for subdirectories). Remove 'other' access with `chmod -R o-rwx`."),
           (60, "usermod -aG atlas-dev dana; setfacl -R -m g:atlas-dev:rwX,u:kim:rX /srv/projects/atlas; setfacl -R -d -m g:atlas-dev:rwX,u:kim:rX /srv/projects/atlas; chmod -R o-rwx /srv/projects/atlas. Verify with getfacl and `su - dana -c 'touch /srv/projects/atlas/x'`.")],
    solution="Add dana to atlas-dev, grant the group rwX and kim rX through ACLs (recursive), add matching default ACLs for inheritance, and strip 'other' permissions.",
    tags=["acl", "setfacl", "getfacl", "permissions", "groups", "default-acl"],
    learn=["POSIX ACL entries and the mask", "Default ACLs for inheritance", "-R and capital X", "Test access as another user with su/sudo -u"],
    setup=_l6_setup,
    tasks=[Task("t1", "maria, lee and dana can read/write the directory and every existing file", _l6_t1),
           Task("t2", "kim has read-only access everywhere in the project", _l6_t2),
           Task("t3", "A default ACL makes future files inherit team write and kim read-only", _l6_t3),
           Task("t4", "Everyone else (other) has no access", _l6_t4)],
    constraint_text="Existing files are unchanged and /srv/projects/orion (with its own ACL) is untouched and not exposed",
    constraint=_l6_constraint,
    fix=["usermod -aG atlas-dev dana", "setfacl -R -m g:atlas-dev:rwX,u:kim:rX /srv/projects/atlas",
         "setfacl -R -d -m g:atlas-dev:rwX,u:kim:rX /srv/projects/atlas", "chmod -R o-rwx /srv/projects/atlas"],
    partial=[["chmod -R 777 /srv/projects/atlas"], ["usermod -aG atlas-dev dana", "setfacl -m g:atlas-dev:rwX /srv/projects/atlas"]],
    limits=["Permissions follow POSIX owner/group/other with named-user and named-group ACL entries, the mask, setgid and default ACLs.",
            "Test as another user with `su - USER -c CMD` or `sudo -u USER CMD`; there are no separate login sessions.",
            "Extended attributes, SELinux file contexts on ACL files and quotas are not modelled."],
))


# =========================================================================== LAB 7: cron job not running
def _l7_setup(state):
    ensure_crond(state, active=False, enabled=False)
    add_user(state, "backup", system=True, shell="/bin/bash")
    mkdir(state, "/srv/app/data", "750", "app", "backup")
    mkfile(state, "/srv/app/data/orders.db", "(db)", "640", "app", "backup", size=3 * 1024 ** 2)
    mkdir(state, "/var/backups", "775", "root", "backup")
    mkfile(state, "/usr/local/bin/nightly-backup.sh", "#!/bin/bash\n# nightly backup of the order database\nset -e\ntar czf /var/backups/app-$(date +%F).tgz /srv/app/data\n",
           "644", "root")
    mkdir(state, "/etc/cron.d", "755", "root")
    mkfile(state, "/etc/cron.d/nightly-backup", "# nightly backup of /srv/app/data\n30 2 * * * /usr/local/bin/nightly-backup.sh\n", "644", "root")
    remember(state, "script", sha(state, "/usr/local/bin/nightly-backup.sh"))
    lw_sec.refresh_cron_log(state)


def _l7_entry(state):
    for e in lw_sec.cron_entries(state):
        if "nightly-backup" in (e.get("cmd") or e.get("raw", "")):
            return e
    return None


def _l7_t1(state):
    s = state.services.get("crond")
    if not s or s.active != "active":
        return False, "crond.service is not running, so no cron job fires on this host"
    return s.enabled == "enabled", "crond is running but not enabled, so it will be gone after the next reboot"


def _l7_t2(state):
    e = _l7_entry(state)
    if e is None:
        return False, "the nightly-backup entry is gone"
    fb = e.get("file_broken")
    if fb:
        return False, f"crond ignores /etc/cron.d/nightly-backup: {fb['error']} (see /var/log/cron)"
    if (e.get("user") or "") not in state.users:
        return False, f"the entry runs as unknown user {e.get('user')}"
    return True, ""


def _l7_t3(state):
    e = _l7_entry(state)
    if e is None or e.get("file_broken"):
        return False, "fix the crontab entry first"
    ok_, why = lw_sec.cron_job_runs(state, {**e, "file_broken": None, "cmd": e["cmd"]}) if True else (False, "")
    svc = state.services.get("crond")
    path = e["cmd"].split()[0]
    if not int(mode_of(state, path)[-3:], 8) & 0o111:
        return False, f"{path} is not executable (mode {mode_of(state, path)})"
    user = e.get("user") or "root"
    from .lw_fs import can
    if user != "root" and not can(state, user, path, "rx"):
        return False, f"{user} cannot read/execute {path}"
    return True, ""


def _l7_t4(state):
    e = _l7_entry(state)
    if e is None:
        return False, "no entry"
    ok_, why = lw_sec.cron_job_runs(state, e)
    if not ok_:
        return False, f"the job would not run: {why}"
    if (e.get("user") or "") != "backup":
        return False, f"the job runs as {e.get('user')}; the runbook says the backup user"
    if e["sched"] != "30 2 * * *":
        return False, "the schedule was changed; it must stay 30 2 * * *"
    return True, ""


def _l7_constraint(state):
    if sha(state, "/usr/local/bin/nightly-backup.sh") != recall(state, "script"):
        return False, "the backup script's contents were changed"
    return True, ""


register(Lab(
    slug="lx-cron-job-not-running", tech="linux", title="Nightly Backup Cron Job Never Fires",
    difficulty="medium", minutes=25, xp=200, priority="High",
    summary="Three independent reasons a cron job does not run: daemon down, entry rejected, script not executable.",
    ticket="No backup file has appeared in /var/backups for a week. The cron entry looks right on screen. Find out why it does not run and fix it, "
           "keeping the schedule and the backup user from the runbook.",
    symptom="/etc/cron.d/nightly-backup exists, but /var/backups is empty and /var/log/cron has no job executions.",
    objectives=["Check that the scheduler itself is running and will start at boot",
                "Read /var/log/cron to find why the entry is rejected and correct the crontab",
                "Make the script runnable by the job's user",
                "Keep the 02:30 schedule, the backup user and the script's contents"],
    hints=[(0, "`systemctl status crond` and `tail /var/log/cron`: is the daemon even running, and what does it say about /etc/cron.d/nightly-backup?"),
           (10, "Files in /etc/cron.d use the system crontab format: five time fields, then a USER field, then the command. `man 5 crontab` and compare with /etc/crontab."),
           (25, "After the entry parses, run `ls -l /usr/local/bin/nightly-backup.sh`. cron runs the command through /bin/sh, which needs the execute bit for the job's user."),
           (40, "Use the unprivileged `backup` account named in the runbook, not root. Make the script mode 755 (or 750 with group backup) and start + enable crond."),
           (60, "systemctl enable --now crond; fix the line to `30 2 * * * backup /usr/local/bin/nightly-backup.sh`; chmod 755 /usr/local/bin/nightly-backup.sh; confirm with `tail /var/log/cron`.")],
    solution="crond was stopped and disabled, the cron.d line had no user field (so the whole file was ignored) and the script was mode 644. Enable crond, add the backup user field and chmod +x.",
    tags=["cron", "crond", "cron.d", "permissions", "systemd"],
    learn=["System crontab format with a user field", "Read /var/log/cron", "Why a cron command must be executable", "Start vs enable the scheduler"],
    setup=_l7_setup,
    tasks=[Task("t1", "crond is running and enabled at boot", _l7_t1),
           Task("t2", "/etc/cron.d/nightly-backup is a valid system crontab entry crond accepts", _l7_t2),
           Task("t3", "The backup script is executable by the job's user", _l7_t3),
           Task("t4", "The 30 2 * * * job would run successfully as backup", _l7_t4)],
    constraint_text="The backup script's contents are unchanged (it was not replaced to make the job 'run')",
    constraint=_l7_constraint,
    fix=["systemctl enable --now crond",
         "printf '# nightly backup of /srv/app/data\\n30 2 * * * backup /usr/local/bin/nightly-backup.sh\\n' > /etc/cron.d/nightly-backup",
         "chmod 755 /usr/local/bin/nightly-backup.sh"],
    partial=[["systemctl enable --now crond"], ["systemctl enable --now crond", "chmod 755 /usr/local/bin/nightly-backup.sh"]],
    limits=["cron execution is judged from the crontab, the user and the script's permissions; jobs do not actually fire at the wall-clock time.",
            "anacron, at/atd and systemd timers are not modelled in this lab.",
            "Mail from cron (MAILTO) is not delivered."],
))


# =========================================================================== LAB 8: sudoers syntax
SUDOERS_MAIN = ("Defaults    !visiblepw\nDefaults    always_set_home\nDefaults    secure_path = /sbin:/bin:/usr/sbin:/usr/bin\n\n"
                "root    ALL=(ALL)       ALL\n%wheel  ALL=(ALL)       ALL\n\n#includedir /etc/sudoers.d\n")


def _l8_setup(state):
    add_group(state, "ops", 2100)
    add_user(state, "sam", groups=("wheel",))
    add_user(state, "lee", groups=("ops",))
    add_user(state, "maria")
    mkfile(state, "/etc/sudoers", SUDOERS_MAIN, "440", "root", label=None)
    mkdir(state, "/etc/sudoers.d", "750", "root")
    mkfile(state, "/etc/sudoers.d/ops-team", "# ops team: restart/inspect reportd\nCmnd_Alias REPORT = /usr/bin/systemctl restart reportd, /usr/bin/systemctl status reportd\n"
           "%ops ALL=(root) NOPASSWD REPORT\n", "644", "root")
    add_unit(state, "reportd", "[Unit]\nDescription=Nightly report daemon\n\n[Service]\nExecStart=/usr/bin/sleep infinity\n\n[Install]\nWantedBy=multi-user.target\n",
             active="inactive")
    remember(state, "sudoers", sha(state, "/etc/sudoers"))


def _l8_t1(state):
    errs = lw_sec.sudoers_syntax_errors(state)
    if errs:
        f, ln, text = errs[0]
        return False, f"visudo -c reports a syntax error in {f} near line {ln}"
    return True, ""


def _l8_t2(state):
    bad = [f for f in lw_sec.sudoers_files(state) if f != "/etc/sudoers" and mode_of(state, f)[-3:] != "440"]
    if bad:
        return False, f"{bad[0]} has mode {mode_of(state, bad[0])}; sudoers drop-ins must be 0440"
    return True, ""


def _l8_t3(state):
    allowed, nopw, rule = lw_sec.sudo_decision(state, "lee", ["systemctl", "restart", "reportd"])
    if not allowed:
        return False, "lee (in group ops) cannot run `sudo systemctl restart reportd`"
    if not nopw:
        return False, "lee is asked for a password; the ops rule must be NOPASSWD for these commands"
    return True, ""


def _l8_t4(state):
    ok_, why = _l8_t3(state)
    if not ok_:
        return False, "first make the ops rule work"
    for cmd in (["cat", "/etc/shadow"], ["systemctl", "stop", "sshd"], ["bash"]):
        allowed, nopw, _r = lw_sec.sudo_decision(state, "lee", cmd)
        if allowed:
            return False, f"lee may also run `{' '.join(cmd)}` as root; the rule must stay limited to the two reportd commands"
    return True, ""


def _l8_constraint(state):
    if sha(state, "/etc/sudoers") != recall(state, "sudoers"):
        return False, "/etc/sudoers itself was edited; the fix belongs in /etc/sudoers.d/ops-team"
    allowed, _n, _r = lw_sec.sudo_decision(state, "maria", ["systemctl", "restart", "reportd"])
    if allowed:
        return False, "maria (not in ops) can now restart reportd"
    rules, errs, aliases = lw_sec.load_sudoers(state)
    for r in rules:
        for c in r["cmds"]:
            if c["cmd"] == "ALL" and not c["neg"] and any(w not in ("root", "%wheel") for w in r["who"]):
                return False, "a rule grants ALL commands to someone other than root and wheel"
    if not lw_sec.sudo_decision(state, "sam", ["cat", "/etc/shadow"])[0]:
        return False, "the wheel rule was broken: sam can no longer use sudo"
    return True, ""


register(Lab(
    slug="lx-sudoers-syntax", tech="linux", title="A Broken sudoers Drop-In Locks Everyone Out of sudo",
    difficulty="medium", minutes=20, xp=200, priority="High",
    summary="Find a sudoers syntax error with visudo, repair the rule, fix the file mode and keep privileges minimal.",
    ticket="After the ops-team rule was added, `sudo` fails for everybody with a parse error. lee (ops) should be able to restart reportd "
           "without a password, and nothing else.",
    symptom="`sudo -l` prints '>>> /etc/sudoers.d/ops-team: syntax error near line 3 <<<' and refuses to run.",
    objectives=["Locate the syntax error with visudo -c",
                "Repair the rule so ops can run exactly the two reportd commands without a password",
                "Give the drop-in the permissions sudo expects",
                "Leave /etc/sudoers, the wheel rule and other users unchanged"],
    hints=[(0, "As root run `visudo -c`. It names the file and the line of the first syntax error; a single parse error disables sudo for everyone."),
           (10, "Read line 3 against the grammar: `WHO HOST=(RUNAS) TAG: COMMANDS`. Tags such as NOPASSWD end with a colon."),
           (25, "Edit the drop-in with `visudo -f /etc/sudoers.d/ops-team` (or any editor, then re-run `visudo -c`). Keep REPORT as the command list."),
           (40, "`visudo -c` also complains that drop-ins must be mode 0440: `chmod 0440 /etc/sudoers.d/ops-team`. Test the intent with `sudo -l -U lee`."),
           (60, "Change the line to `%ops ALL=(root) NOPASSWD: REPORT`, `chmod 0440 /etc/sudoers.d/ops-team`, `visudo -c`, `sudo -l -U lee`. Do not use `NOPASSWD: ALL`.")],
    solution="The tag was written `NOPASSWD` without the colon, and the file was 0644. Fix `NOPASSWD:` and chmod 0440; keep the command list restricted.",
    tags=["sudo", "sudoers", "visudo", "least-privilege"],
    learn=["sudoers user-spec grammar", "visudo -c / -f", "Why a syntax error breaks sudo globally", "Least privilege with Cmnd_Alias"],
    setup=_l8_setup,
    tasks=[Task("t1", "visudo -c finds no syntax error in /etc/sudoers or /etc/sudoers.d/*", _l8_t1),
           Task("t2", "The drop-in has mode 0440", _l8_t2),
           Task("t3", "lee can run `sudo systemctl restart reportd` without a password", _l8_t3),
           Task("t4", "lee cannot run anything else as root through the ops rule", _l8_t4)],
    constraint_text="/etc/sudoers untouched, wheel still works, maria still has no access, nobody got ALL commands",
    constraint=_l8_constraint,
    fix=["sed -i 's/NOPASSWD REPORT/NOPASSWD: REPORT/' /etc/sudoers.d/ops-team", "chmod 0440 /etc/sudoers.d/ops-team"],
    partial=[["chmod 0440 /etc/sudoers.d/ops-team"], ["printf '%%ops ALL=(ALL) NOPASSWD: ALL\\n' > /etc/sudoers.d/ops-team", "chmod 0440 /etc/sudoers.d/ops-team"]],
    limits=["The sudoers grammar covers Defaults, aliases and user specifications with (runas), tags and command lists; Host/Runas aliases and sudoedit are only parsed, not enforced.",
            "Password prompts are not modelled; PASSWD rules simply require the learner to know the password.",
            "visudo opens the file in the lab editor without the save-time syntax check real visudo performs."],
))


# =========================================================================== LAB 9: dnf repository + GPG key
CORP_KEY = "-----BEGIN PGP PUBLIC KEY BLOCK-----\n\nmQINBGU9corpkeyFixitLabLabOnlyNotARealKey==\n=ab12\n-----END PGP PUBLIC KEY BLOCK-----\n"


def _l9_setup(state):
    PACKAGE_CATALOG.setdefault("corp-tools", PackageSpec(version="2.4.1", release="1.el9", summary="Corporate internal tooling",
                                                         binaries=[("corp-tools", "/usr/bin/corp-tools")], size_kb=820))
    mkdir(state, "/etc/yum.repos.d", "755", "root")
    mkdir(state, "/etc/pki/rpm-gpg", "755", "root")
    rh_key = "-----BEGIN PGP PUBLIC KEY BLOCK-----\n\nmQINBGredhatLabKey==\n-----END PGP PUBLIC KEY BLOCK-----\n"
    mkfile(state, "/etc/pki/rpm-gpg/RPM-GPG-KEY-redhat-release", rh_key, "644")
    mkfile(state, "/root/RPM-GPG-KEY-corp", CORP_KEY, "600", "root")
    mkfile(state, "/etc/yum.repos.d/redhat.repo",
           "[rhel-9-for-x86_64-baseos-rpms]\nname=Red Hat Enterprise Linux 9 for x86_64 - BaseOS (RPMs)\nbaseurl=https://cdn.redhat.com/content/dist/rhel9/$releasever/x86_64/baseos/os\n"
           "enabled=1\ngpgcheck=1\ngpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-redhat-release\n\n"
           "[rhel-9-for-x86_64-appstream-rpms]\nname=Red Hat Enterprise Linux 9 for x86_64 - AppStream (RPMs)\nbaseurl=https://cdn.redhat.com/content/dist/rhel9/$releasever/x86_64/appstream/os\n"
           "enabled=1\ngpgcheck=1\ngpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-redhat-release\n", "644")
    mkfile(state, "/etc/yum.repos.d/corp-tools.repo",
           "[corp-tools]\nname=Corp internal tools\nbaseurl=http://repo.corp.example/rhel9/tools/\nenabled=1\ngpgcheck=1\n"
           "gpgkey=file:///etc/pki/rpm-gpg/RPM-GPG-KEY-corp\n", "644")
    fp_rh = lw_pkg.key_fingerprint(rh_key)
    lx(state)["rpmkeys"] = [{"fp": fp_rh, "path": "/etc/pki/rpm-gpg/RPM-GPG-KEY-redhat-release"}]
    lx(state)["mirrors"] = {
        "https://cdn.redhat.com/content/dist/rhel9/$releasever/x86_64/baseos/os": {"packages": ["bash", "tmux"], "key_fp": fp_rh},
        "https://cdn.redhat.com/content/dist/rhel9/$releasever/x86_64/appstream/os": {"packages": ["nginx"], "key_fp": fp_rh},
        "http://repo.corp.example/rhel9/internal-tools/": {"packages": ["corp-tools"], "key_fp": lw_pkg.key_fingerprint(CORP_KEY)},
    }
    lx(state)["mirror_only_pkgs"] = ["corp-tools"]
    remember(state, "key_sha", lw_pkg.key_fingerprint(CORP_KEY))


def _l9_repo(state):
    return next((r for r in lw_pkg.all_repos(state) if r["id"] == "corp-tools"), None)


def _l9_t1(state):
    errs = [e for e in lw_pkg.repo_errors(state) if e[0] == "corp-tools"]
    r = _l9_repo(state)
    if r is None:
        return False, "the corp-tools repository definition is gone"
    if errs:
        return False, f"dnf cannot read the repository metadata: {errs[0][1]}"
    if r.get("enabled", "1") != "1":
        return False, "the repository is disabled"
    return True, ""


def _l9_t2(state):
    if recall(state, "key_sha") in {k["fp"] for k in lx(state).get("rpmkeys", [])}:
        return True, ""
    return False, "the corp signing key is not in the RPM keyring (rpm -qa 'gpg-pubkey*')"


def _l9_t3(state):
    return state.is_package_installed("corp-tools"), "corp-tools is not installed"


def _l9_t4(state):
    r = _l9_repo(state)
    if r is None or r.get("gpgcheck", "1") != "1" or r.get("enabled", "1") != "1":
        return False, "the repository must stay enabled with gpgcheck=1"
    if not (_l9_t1(state)[0] and _l9_t2(state)[0] and _l9_t3(state)[0]):
        return False, "install corp-tools from the repaired repository with signature checking on"
    return True, ""


def _l9_constraint(state):
    r = _l9_repo(state)
    if r is None:
        return False, "the repository file was deleted"
    if r.get("gpgcheck", "1") != "1":
        return False, "gpgcheck was switched off; package signatures must be verified"
    if "repo.corp.example" not in r.get("baseurl", ""):
        return False, "the repository now points somewhere other than the corporate mirror"
    if r.get("enabled", "1") != "1":
        return False, "the repository was disabled"
    return True, ""


register(Lab(
    slug="lx-dnf-repo-gpg", tech="linux", title="dnf install Fails: Repository 404 and Missing GPG Key",
    difficulty="medium", minutes=25, xp=200, priority="Medium",
    summary="Repair a repo definition without turning off signature checking, import the vendor key and install the package.",
    ticket="`dnf install corp-tools` fails on a freshly built host. The security team forbids disabling gpgcheck. "
           "The signing key was left in /root/RPM-GPG-KEY-corp.",
    symptom="dnf reports a metadata download error for the corp-tools repo.",
    objectives=["Read the dnf error to find what is wrong with the repository definition",
                "Fix the baseurl so metadata downloads",
                "Make the vendor GPG key available and trusted, keeping gpgcheck=1",
                "Install corp-tools"],
    hints=[(0, "`dnf makecache` and `dnf repolist`: dnf names the repository id and the URL that returned 404."),
           (10, "Compare baseurl in /etc/yum.repos.d/corp-tools.repo with the mirror path from the ticket: http://repo.corp.example/rhel9/internal-tools/. One path component differs."),
           (25, "After the metadata works, install fails with a curl error about the gpgkey= file. The repo expects the key at /etc/pki/rpm-gpg/RPM-GPG-KEY-corp but it is in /root."),
           (40, "Copy the key to the path in gpgkey= and let dnf import it (`dnf install -y ...`), or `rpm --import /root/RPM-GPG-KEY-corp`. Never set gpgcheck=0 or use --nogpgcheck."),
           (60, "sed -i 's|rhel9/tools/|rhel9/internal-tools/|' /etc/yum.repos.d/corp-tools.repo; cp /root/RPM-GPG-KEY-corp /etc/pki/rpm-gpg/RPM-GPG-KEY-corp; dnf install -y corp-tools; rpm -qa 'gpg-pubkey*'.")],
    solution="Wrong baseurl path (tools/ vs internal-tools/) and the gpgkey file missing. Fix the URL, install the key where the repo expects it, and install with signature checks on.",
    tags=["dnf", "repositories", "gpg", "rpm", "packages"],
    learn=["Read dnf repository errors", "Repo file fields baseurl/gpgcheck/gpgkey", "Import keys with rpm --import", "Why --nogpgcheck is not a fix"],
    setup=_l9_setup,
    tasks=[Task("t1", "The corp-tools repository metadata downloads (dnf makecache works)", _l9_t1),
           Task("t2", "The corp signing key is imported into the RPM keyring", _l9_t2),
           Task("t3", "corp-tools is installed", _l9_t3),
           Task("t4", "corp-tools came from the repaired repo, still enabled with gpgcheck=1", _l9_t4)],
    constraint_text="gpgcheck=1 stays on, the repo still points at the corporate mirror and stays enabled",
    constraint=_l9_constraint,
    fix=["sed -i 's|rhel9/tools/|rhel9/internal-tools/|' /etc/yum.repos.d/corp-tools.repo",
         "cp /root/RPM-GPG-KEY-corp /etc/pki/rpm-gpg/RPM-GPG-KEY-corp", "dnf install -y corp-tools"],
    partial=[["sed -i 's|rhel9/tools/|rhel9/internal-tools/|' /etc/yum.repos.d/corp-tools.repo"],
             ["sed -i 's|rhel9/tools/|rhel9/internal-tools/|' /etc/yum.repos.d/corp-tools.repo", "sed -i 's/gpgcheck=1/gpgcheck=0/' /etc/yum.repos.d/corp-tools.repo", "dnf install -y corp-tools"]],
    limits=["Package payloads are catalog entries; there is no real rpm download, dependency solver or transaction history.",
            "Repository reachability is derived from the repo file and a table of known mirrors; there is no network.",
            "Modules, streams, subscription-manager entitlements and dnf history are not part of this lab."],
))


# =========================================================================== LAB 10: LVM extend
DATA_FILES = {"/data/pgdump-2026-10-25.dump": int(15.4 * GIB), "/data/uploads/2026-q3.tar": int(3.2 * GIB), "/data/uploads/index.json": 4096}


def _l10_setup(state):
    l = lw_pkg.lvm(state)
    l["disks"] = {"/dev/sda": 21 * GIB, "/dev/sdb": 20 * GIB, "/dev/sdc": 30 * GIB}
    l["pvs"] = {"/dev/sda2": {"vg": "rhel", "size": 20 * GIB}, "/dev/sdb": {"vg": "vg_data", "size": 20 * GIB}}
    l["vgs"] = {"rhel": {}, "vg_data": {}}
    usable_b = lw_pkg.pv_usable(20 * GIB)
    l["lvs"] = {"rhel/root": {"size": 17 * GIB, "mount": "/", "fstype": "xfs", "fs_size": 17 * GIB},
                "rhel/swap": {"size": 2 * GIB, "mount": "[SWAP]", "fstype": "swap", "fs_size": 2 * GIB},
                "vg_data/lv_data": {"size": usable_b, "mount": "/data", "fstype": "xfs", "fs_size": usable_b}}
    set_fs(state, "/data", "/dev/mapper/vg_data-lv_data", usable_b // 1024, 0, inodes=10_485_760, base_inodes=400, lv="vg_data/lv_data")
    mkdir(state, "/data/uploads", "755", "root")
    for path, size in DATA_FILES.items():
        mkfile(state, path, "(data)", "640", "root", size=size)
    remember(state, "data_bytes", sum(DATA_FILES.values()))
    remember(state, "root_lv", l["lvs"]["rhel/root"]["size"])


def _l10_t1(state):
    l = lw_pkg.lvm(state)
    pv = l["pvs"].get("/dev/sdc")
    if not pv or pv["vg"] != "vg_data":
        return False, "/dev/sdc is " + ("not a physical volume" if not pv else f"in {pv['vg'] or 'no volume group'}") + "; vg_data has no free extents"
    return True, ""


def _l10_t2(state):
    lv = lw_pkg.lvm(state)["lvs"]["vg_data/lv_data"]
    if lv["size"] < 45 * GIB:
        return False, f"lv_data is {lv['size'] / GIB:.1f} GiB; the database needs at least 45 GiB"
    return True, ""


def _l10_t3(state):
    lv = lw_pkg.lvm(state)["lvs"]["vg_data/lv_data"]
    if lv["fs_size"] < 45 * GIB:
        return False, f"the XFS filesystem is still {lv['fs_size'] / GIB:.1f} GiB although the LV is {lv['size'] / GIB:.1f} GiB (df -h /data)"
    return True, ""


def _l10_t4(state):
    if not _l10_t3(state)[0]:
        return False, "grow the filesystem first"
    size, used, avail, it, iu = lw_fs.fs_usage(state, "/data")
    pct = used * 100 / size
    return pct < 60, f"/data is {pct:.0f}% used"


def _l10_constraint(state):
    l = lw_pkg.lvm(state)
    lv = l["lvs"].get("vg_data/lv_data")
    if lv is None or lv.get("wiped"):
        return False, "lv_data was recreated or reformatted; the data on it is lost"
    for p, size in DATA_FILES.items():
        n = node(state, p)
        if n is None or file_bytes(n) != size:
            return False, f"{p} is missing or was changed"
    if l["pvs"].get("/dev/sdb", {}).get("vg") != "vg_data":
        return False, "/dev/sdb was removed from vg_data"
    if l["lvs"]["rhel/root"]["size"] != recall(state, "root_lv") or l["pvs"]["/dev/sda2"]["vg"] != "rhel":
        return False, "the system volume group was modified"
    return True, ""


register(Lab(
    slug="lx-lvm-extend-data", tech="linux", title="/data Is 96% Full: Add a Disk and Grow the Volume Online",
    difficulty="hard", minutes=30, xp=300, priority="High",
    summary="pvcreate, vgextend, lvextend and xfs_growfs in the right order, without touching the data or the system VG.",
    ticket="The database dump volume /data is almost full. Storage added a 30 GiB disk (/dev/sdc). Grow /data to use it, online, "
           "without losing data or touching the OS volume group.",
    symptom="`df -h /data` shows 96%; vgs shows no free space in vg_data; lsblk lists an unused /dev/sdc.",
    objectives=["Turn the new disk into a physical volume and add it to vg_data",
                "Extend the logical volume with the free extents",
                "Grow the mounted XFS filesystem so df shows the new size",
                "Keep the existing data and the rhel volume group untouched"],
    hints=[(0, "`lsblk`, `pvs`, `vgs`, `lvs` and `df -h /data` show the layers: disk, PV, VG, LV, filesystem. Space must be added at each layer in that order."),
           (10, "`pvcreate /dev/sdc` initialises the disk for LVM; `vgextend vg_data /dev/sdc` adds it. `vgs` then shows free space in VFree."),
           (25, "`lvextend -l +100%FREE /dev/vg_data/lv_data` grows the LV only. The filesystem on top does not change until it is grown too; compare `lvs` with `df -h /data`."),
           (40, "XFS is grown online with `xfs_growfs /data` (the mount point, not the device). `lvextend -r` does both steps. Never `mkfs` on a volume that holds data."),
           (60, "pvcreate /dev/sdc; vgextend vg_data /dev/sdc; lvextend -r -l +100%FREE /dev/vg_data/lv_data; df -h /data")],
    solution="pvcreate /dev/sdc, vgextend vg_data /dev/sdc, lvextend -l +100%FREE (or -r) on lv_data and xfs_growfs /data.",
    tags=["lvm", "pvcreate", "vgextend", "lvextend", "xfs_growfs", "storage"],
    learn=["The LVM layers and the order of growth", "Online XFS growth", "lvextend -r", "Why mkfs destroys data"],
    setup=_l10_setup,
    tasks=[Task("t1", "/dev/sdc is a physical volume in vg_data", _l10_t1),
           Task("t2", "lv_data was extended to at least 45 GiB", _l10_t2),
           Task("t3", "The XFS filesystem on /data was grown to match", _l10_t3),
           Task("t4", "/data is below 60% used", _l10_t4)],
    constraint_text="The data files are intact, lv_data was not reformatted, and the rhel volume group is untouched",
    constraint=_l10_constraint,
    fix=["pvcreate /dev/sdc", "vgextend vg_data /dev/sdc", "lvextend -l +100%FREE /dev/vg_data/lv_data", "xfs_growfs /data"],
    partial=[["pvcreate /dev/sdc", "vgextend vg_data /dev/sdc"], ["pvcreate /dev/sdc", "vgextend vg_data /dev/sdc", "lvextend -l +100%FREE /dev/vg_data/lv_data"]],
    limits=["LVM is modelled with 4 MiB extents, PV/VG/LV sizes and one linear allocation; mirroring, snapshots, thin pools and pvmove are not available.",
            "lvreduce, vgreduce and filesystem shrinking are intentionally not modelled.",
            "mkfs is refused on a volume that holds data unless -f is given, and then the data is considered destroyed."],
))


# =========================================================================== LAB 11: firewalld runtime vs permanent
PARTNER_RULE = 'rule family="ipv4" source address="10.20.30.0/24" port port="8443" protocol="tcp" reject'


def _l11_setup(state):
    f = lw_net.fw(state)
    f["perm"]["public"]["rich"] = [PARTNER_RULE]
    f["run"]["public"]["rich"] = [PARTNER_RULE]
    f["run"]["public"]["ports"] = ["8443/tcp"]
    add_unit(state, "firewalld", "[Unit]\nDescription=firewalld - dynamic firewall daemon\n\n[Service]\nExecStart=/usr/sbin/firewalld --nofork --nopid\n\n[Install]\nWantedBy=multi-user.target\n",
             active="active", enabled="enabled", path="/usr/lib/systemd/system/firewalld.service")
    start_unit(state, "firewalld")
    mkfile(state, "/opt/inventory-api/README", "inventory-api listens on 8443/tcp; partners connect from 10.20.30.0/24\n", "644")


def _l11_t1(state):
    f = lw_net.fw(state)
    z = f["perm"]["public"]
    if "8443/tcp" not in z["ports"]:
        return False, "8443/tcp is not in the permanent public zone (it only exists at runtime and a reload or reboot removes it)"
    return True, ""


def _l11_t2(state):
    f = lw_net.fw(state)
    for scope in ("perm", "run"):
        if any("10.20.30." in r and (" reject" in r or " drop" in r) for r in f[scope]["public"]["rich"]):
            return False, f"a rich rule still rejects the partner subnet 10.20.30.0/24 ({'permanent' if scope == 'perm' else 'runtime'} config)"
    return True, ""


def _l11_t3(state):
    f = lw_net.fw(state)
    for k in ("ports", "services", "rich", "sources"):
        if sorted(f["perm"]["public"][k]) != sorted(f["run"]["public"][k]):
            return False, f"runtime and permanent differ in {k}; a reload would change behaviour"
    return True, ""


def _l11_t4(state):
    if not (_l11_t1(state)[0] and _l11_t2(state)[0] and _l11_t3(state)[0]):
        return False, "fix the permanent config, the partner rule and the runtime/permanent drift first"
    ok_, why = lw_net.fw_state_allows(state, 8443, "tcp", "10.20.30.15")
    return ok_, "a partner host (10.20.30.15) is still blocked from 8443/tcp"


def _l11_constraint(state):
    f = lw_net.fw(state)
    svc = state.services.get("firewalld")
    if not f["running"] or not svc or svc.active != "active":
        return False, "firewalld was stopped; the fix is a rule, not disabling the firewall"
    for scope in ("perm", "run"):
        z = f[scope]["public"]
        if "ssh" not in z["services"]:
            return False, "the ssh service was removed from the public zone"
        if any(p.split("/")[0] in ("1-65535", "0-65535") or re.fullmatch(r"\d+-\d+/\w+", p) for p in z["ports"]):
            return False, "a whole port range was opened; open only 8443/tcp"
        if z.get("target") not in ("default",):
            return False, "the zone target was changed"
        if z["masquerade"]:
            return False, "masquerading was enabled"
    if f["default_zone"] != "public":
        return False, "the default zone was changed"
    return True, ""


register(Lab(
    slug="lx-fw-zone-persist", tech="linux", title="Partners Cannot Reach the API: Runtime vs Permanent firewalld Rules",
    difficulty="medium", minutes=25, xp=200, priority="High",
    summary="Persist a port rule, remove an over-broad reject rule and verify runtime equals permanent, keeping the firewall on.",
    ticket="Partners in 10.20.30.0/24 cannot reach inventory-api on 8443/tcp. A colleague opened the port 'for a test' without --permanent, "
           "and there is an old reject rule for the partner network. Make it right and make it survive a reload.",
    symptom="`firewall-cmd --list-all` and `firewall-cmd --permanent --list-all` disagree.",
    objectives=["Compare runtime and permanent configuration of the public zone",
                "Remove the rule that rejects the partner subnet",
                "Open 8443/tcp permanently and reload",
                "Verify runtime equals permanent and keep ssh and the firewall itself"],
    hints=[(0, "`firewall-cmd --list-all` shows the runtime config, `firewall-cmd --permanent --list-all` the saved one. Anything missing from the permanent side is lost on `--reload` or reboot."),
           (10, "Look at `rich rules:` in both outputs: a rich rule with `reject` for source 10.20.30.0/24 matches partner traffic before the port rule can accept it."),
           (25, "Remove it in both scopes: `firewall-cmd --remove-rich-rule='...'` and again with `--permanent`. Copy the rule text exactly from --list-rich-rules."),
           (40, "`firewall-cmd --permanent --add-port=8443/tcp` then `firewall-cmd --reload` loads the permanent config into runtime."),
           (60, "firewall-cmd --permanent --remove-rich-rule='rule family=\"ipv4\" source address=\"10.20.30.0/24\" port port=\"8443\" protocol=\"tcp\" reject'; firewall-cmd --permanent --add-port=8443/tcp; firewall-cmd --reload; then compare both --list-all outputs.")],
    solution="Add 8443/tcp with --permanent, remove the partner reject rule from the permanent config, reload so runtime equals permanent.",
    tags=["firewalld", "firewall-cmd", "rich-rules", "permanent", "zones"],
    learn=["Runtime vs permanent configuration", "--reload and --runtime-to-permanent", "Rich rules and rule order", "Never fix a firewall by stopping it"],
    setup=_l11_setup,
    tasks=[Task("t1", "8443/tcp is open in the permanent public zone", _l11_t1),
           Task("t2", "No rule rejects the partner subnet 10.20.30.0/24", _l11_t2),
           Task("t3", "Runtime and permanent configuration are identical", _l11_t3),
           Task("t4", "A partner host can reach 8443/tcp under the running rules", _l11_t4)],
    constraint_text="firewalld is running, ssh is still allowed, no port range or masquerade was opened",
    constraint=_l11_constraint,
    fix=["firewall-cmd --permanent --remove-rich-rule='" + PARTNER_RULE + "'", "firewall-cmd --permanent --add-port=8443/tcp", "firewall-cmd --reload"],
    partial=[["firewall-cmd --permanent --add-port=8443/tcp"], ["firewall-cmd --reload"]],
    limits=["firewalld zones, services, ports, rich rules, sources and interfaces are modelled; ipsets, direct rules, policies and forward-ports are not.",
            "Connectivity is evaluated against the runtime zone of eth0 for TCP/UDP ports; there is no packet-level model.",
            "nftables and iptables output are not generated from these rules."],
))


# =========================================================================== LAB 12: default route + DNS (NetworkManager)
def _l12_setup(state):
    n = lw_net.net(state)
    n["routes"] = [r for r in n["routes"] if r["dst"] != "default"]
    n["nm"] = {"eth0": {"connection.interface-name": "eth0", "connection.autoconnect": "yes", "ipv4.method": "manual",
                        "ipv4.addresses": "10.20.0.15/24", "ipv4.gateway": "", "ipv4.dns": "10.20.0.2", "ipv4.ignore-auto-dns": "yes"}}
    n["active"] = "eth0"
    n["dns"] = {"10.20.0.2": {"up": False, "records": {}},
                "10.20.0.53": {"up": True, "records": {"artifacts.corp.example": "10.20.40.8", "git.corp.example": "10.20.40.9"}}}
    n["hosts"] = {"10.20.40.8": {"ports": {80: "artifact index v2\n"}}, "10.20.40.9": {"ports": {443: "git ok\n"}}}
    mkfile(state, "/etc/resolv.conf", "# Generated by NetworkManager\nnameserver 10.20.0.2\n", "644")
    mkfile(state, "/etc/hosts", "127.0.0.1 localhost localhost.localdomain\n::1 localhost\n10.20.0.15 rhel-app-02\n", "644")
    mkfile(state, "/root/NETWORK-TICKET.txt", "Gateway: 10.20.0.1   Resolver: 10.20.0.53   (the old resolver 10.20.0.2 was decommissioned)\n", "644")
    remember(state, "hosts_sha", sha(state, "/etc/hosts"))


def _def_route(state):
    return next((r for r in lw_net.net(state)["routes"] if r["dst"] == "default"), None)


def _l12_t1(state):
    r = _def_route(state)
    if r is None:
        return False, "there is no default route, so nothing off-subnet is reachable (ip route)"
    if r.get("via") != "10.20.0.1":
        return False, f"the default route goes via {r.get('via')}, not the documented gateway"
    return True, ""


def _l12_t2(state):
    p = lw_net.net(state)["nm"]["eth0"]
    if p.get("ipv4.gateway") != "10.20.0.1":
        return False, "the NetworkManager profile eth0 has no gateway 10.20.0.1, so the route disappears on reboot or `nmcli con up`"
    return True, ""


def _l12_t3(state):
    p = lw_net.net(state)["nm"]["eth0"]
    ns = lw_net.nameservers(state)
    prof = (p.get("ipv4.dns") or "").split()
    if "10.20.0.53" not in prof:
        if ns and ns[0] == "10.20.0.53":
            return False, "/etc/resolv.conf was edited by hand but the eth0 profile still lists the old resolver; NetworkManager will overwrite the file"
        return False, "the eth0 profile still points DNS at the decommissioned resolver"
    if not ns or ns[0] != "10.20.0.53":
        return False, "the profile is right but has not been applied: /etc/resolv.conf still lists " + (ns[0] if ns else "nothing")
    return True, ""


def _l12_t4(state):
    if not (_l12_t1(state)[0] and _l12_t3(state)[0]):
        return False, "fix the route and the resolver first"
    res = lw_net.cmd_curl(_Fake(state), ["-sS", "http://artifacts.corp.example/"])
    return res.code == 0, "curl http://artifacts.corp.example/ still fails: " + str(res)[:80]


class _Fake:
    def __init__(self, state):
        self.state = state
        self._stdin = None


def _l12_constraint(state):
    n = lw_net.net(state)
    if "10.20.0.15/24" not in n["addrs"].get("eth0", []):
        return False, "the interface address was removed"
    if not any(r["dst"] == "10.20.0.0/24" and r["dev"] == "eth0" for r in n["routes"]):
        return False, "the connected route for 10.20.0.0/24 was removed"
    if sha(state, "/etc/hosts") != recall(state, "hosts_sha") or "artifacts.corp.example" in (state.read_file("/etc/hosts") or ""):
        return False, "/etc/hosts was edited to hide the DNS problem"
    p = n["nm"]["eth0"]
    if p.get("ipv4.method") != "manual" or p.get("ipv4.addresses") != "10.20.0.15/24":
        return False, "the profile's static address configuration was changed"
    return True, ""


register(Lab(
    slug="lx-net-route-dns", tech="linux", title="Host Cannot Reach Anything Off-Subnet: Missing Gateway and Dead Resolver",
    difficulty="hard", minutes=30, xp=300, priority="High",
    summary="Fix the default route and DNS both now and persistently through the NetworkManager profile, without hosts-file hacks.",
    ticket="rhel-app-02 cannot download from artifacts.corp.example. The gateway and the resolver are in /root/NETWORK-TICKET.txt. "
           "The fix must survive `nmcli con up` and a reboot.",
    symptom="`curl http://artifacts.corp.example/` fails; `ip route` has only the connected subnet.",
    objectives=["Find out whether the problem is the route, the name resolution, or both",
                "Restore the default route and make it persistent in the NetworkManager profile",
                "Point DNS at the right resolver in the profile and apply it",
                "Prove it with curl, without editing /etc/hosts"],
    hints=[(0, "`ip route` (is there a default route?), `cat /etc/resolv.conf`, then `getent hosts artifacts.corp.example` and `curl -sS http://artifacts.corp.example/` to separate DNS failures from routing failures."),
           (10, "`ip route get 10.20.40.8` says whether a route exists for the destination. `dig artifacts.corp.example` tells whether the resolver answers."),
           (25, "A runtime route (`ip route add default via 10.20.0.1`) works now but is lost on reboot. Persistent settings live in the NetworkManager profile: `nmcli con show eth0`."),
           (40, "`nmcli con mod eth0 ipv4.gateway 10.20.0.1 ipv4.dns 10.20.0.53` edits the profile, `nmcli con up eth0` applies it and regenerates /etc/resolv.conf. Editing resolv.conf by hand is overwritten."),
           (60, "nmcli con mod eth0 ipv4.gateway 10.20.0.1 ipv4.dns 10.20.0.53; nmcli con up eth0; ip route; cat /etc/resolv.conf; curl -sS http://artifacts.corp.example/")],
    solution="The eth0 profile had no gateway and listed a decommissioned DNS server. Set ipv4.gateway=10.20.0.1 and ipv4.dns=10.20.0.53 in the profile and bring the connection up.",
    tags=["networking", "ip-route", "nmcli", "dns", "resolv.conf", "networkmanager"],
    learn=["Separate routing from DNS failures", "ip route vs persistent NM profiles", "resolv.conf is generated by NetworkManager", "dig/getent/curl as probes"],
    setup=_l12_setup,
    tasks=[Task("t1", "A default route via 10.20.0.1 is active", _l12_t1),
           Task("t2", "The NetworkManager profile eth0 persists gateway 10.20.0.1", _l12_t2),
           Task("t3", "The profile uses resolver 10.20.0.53 and /etc/resolv.conf reflects it", _l12_t3),
           Task("t4", "curl http://artifacts.corp.example/ succeeds", _l12_t4)],
    constraint_text="The static address and connected route are intact and /etc/hosts was not used as a workaround",
    constraint=_l12_constraint,
    fix=["nmcli con mod eth0 ipv4.gateway 10.20.0.1 ipv4.dns 10.20.0.53", "nmcli con up eth0"],
    partial=[["ip route add default via 10.20.0.1"], ["nmcli con mod eth0 ipv4.gateway 10.20.0.1"]],
    limits=["Routing is a static table with connected, static and default routes; metrics and policy routing are not modelled.",
            "NetworkManager is modelled for ipv4.method/addresses/gateway/dns and `con up`; wifi, bonds and VLANs are not.",
            "Name resolution reads /etc/hosts then the nameservers in /etc/resolv.conf; search domains and caching are not modelled."],
))


# =========================================================================== LAB 13: CPU hog with a supervisor
def _l13_setup(state):
    add_user(state, "render", system=True)
    add_user(state, "postgres", uid=26, system=True)
    mkdir(state, "/opt/render/bin", "755", "root")
    mkfile(state, "/opt/render/bin/render-worker", "#!/bin/bash\nwhile :; do :; done\n", "755", "root")
    mkfile(state, "/opt/render/bin/render-api", "#!/bin/bash\nexec sleep infinity\n", "755", "root")
    lx(state).setdefault("proc_profile", {})["renderd"] = {"cpu": 97.4, "mem": 6.1}
    lx(state)["proc_profile"]["render-api"] = {"cpu": 11.8, "mem": 1.4}
    add_unit(state, "renderd", "[Unit]\nDescription=Nightly render worker\n\n[Service]\nType=simple\nUser=render\nExecStart=/opt/render/bin/render-worker --queue nightly\n"
             "Restart=always\n\n[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    add_unit(state, "render-api", "[Unit]\nDescription=Render API\n\n[Service]\nType=simple\nUser=render\nExecStart=/opt/render/bin/render-api\nRestart=always\n\n"
             "[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    start_unit(state, "render-api")
    start_unit(state, "renderd")
    state.processes.append(SimProcess(1105, "postgres", 2.1, 3.2, "/usr/pgsql-15/bin/postmaster -D /var/lib/pgsql/15/data"))
    state.processes.append(SimProcess(1119, "postgres", 0.1, 0.4, "postgres: bgworker: logical replication launcher"))
    state.processes.append(SimProcess(1123, "postgres", 0.4, 0.6, "postgres: checkpointer"))
    for pid in (1105, 1119, 1123):
        lx(state)["proc"][str(pid)] = {"ppid": 1 if pid == 1105 else 1105, "stat": "Ss", "cpu_base": next(p.cpu for p in state.processes if p.pid == pid)}
    remember(state, "pg_pids", [1105, 1119, 1123])
    remember(state, "api_pid", lw_sys.sd(state)["pids"]["render-api"][0])


def _l13_t1(state):
    rows = [(lw_sys.effective_cpu(state, p), p) for p in state.processes]
    top = max(rows, key=lambda r: r[0])
    if top[0] > 80:
        return False, f"{top[1].command.split()[0].rsplit('/', 1)[-1]} (pid {top[1].pid}) is using {top[0]:.0f}% CPU"
    return True, ""


def _l13_t2(state):
    s = state.services.get("renderd")
    pids = lw_sys.sd(state)["pids"].get("renderd", [])
    if not (s and s.active == "active" and pids):
        return False, "renderd.service is not running; the nightly render job must keep running"
    return True, ""


def _quota(state, use_loaded):
    q = lw_sys.props_of(state, "renderd", use_loaded=use_loaded).get("CPUQuota", "")
    try:
        return float(q.rstrip("%")) if q.endswith("%") else None
    except ValueError:
        return None


def _l13_t3(state):
    q = _quota(state, False)
    if q is None:
        return False, "no CPUQuota= is configured for renderd.service on disk; a kill or renice does not persist"
    if q > 60:
        return False, f"CPUQuota={q:.0f}% is too generous; keep the worker at or below 60%"
    return True, ""


def _l13_t4(state):
    q = _quota(state, True)
    if q is None or q > 60:
        return False, "systemd is not enforcing a CPU limit on the running worker yet"
    if not _l13_t2(state)[0]:
        return False, "renderd must be running under the limit"
    return True, ""


def _l13_constraint(state):
    alive = {p.pid for p in state.processes}
    missing = [p for p in recall(state, "pg_pids") if p not in alive]
    if missing:
        return False, f"PostgreSQL process {missing[0]} was killed; only the render worker is the problem"
    if recall(state, "api_pid") not in alive:
        return False, "render-api was restarted or killed although it was healthy"
    return True, ""


register(Lab(
    slug="lx-proc-cpu-hog", tech="linux", title="One Process Eats 97% CPU and Comes Back After kill -9",
    difficulty="hard", minutes=25, xp=250, priority="High",
    summary="Identify the hog, understand why it respawns, cap it through systemd and avoid killing the database next to it.",
    ticket="The server is crawling. A render worker uses almost all CPU; someone killed it and it came straight back. The nightly render "
           "must finish, so do not just stop it, and do not touch the database.",
    symptom="`top` shows render-worker at ~97%; after `kill -9` a new process with a new PID appears.",
    objectives=["Find the busy process and the unit that owns it",
                "Explain why killing it does not help and keep the job running",
                "Cap its CPU persistently through systemd",
                "Leave PostgreSQL and render-api untouched"],
    hints=[(0, "`ps aux --sort=-%cpu | head` or `top -b -n 1` lists the busiest processes with PIDs and owners."),
           (10, "`systemctl status renderd` (or `systemctl show -p Restart renderd`) tells you the unit restarts its process whenever it dies: Restart=always. Killing a PID that a supervisor owns just creates a new one."),
           (25, "Be careful with pkill: `pkill -f worker` matches every command line containing 'worker', including PostgreSQL's background workers. Prefer exact PIDs or the unit."),
           (40, "systemd can limit CPU without stopping the job: `systemctl set-property renderd CPUQuota=50%` writes a drop-in and applies it at once."),
           (60, "systemctl set-property renderd CPUQuota=50%; then `ps aux --sort=-%cpu | head -3` and `systemctl show -p CPUQuota renderd`.")],
    solution="renderd.service has Restart=always, so kill just respawns the worker. Cap it with CPUQuota via systemctl set-property so the job keeps running under a limit; never pkill -f worker.",
    tags=["processes", "top", "ps", "kill", "systemd", "cgroups", "cpuquota"],
    learn=["Read ps/top output", "Supervisors and Restart=", "Signals and why SIGKILL is a last resort", "Resource control with CPUQuota"],
    setup=_l13_setup,
    tasks=[Task("t1", "No process is using more than 80% CPU", _l13_t1),
           Task("t2", "renderd.service is still running its job", _l13_t2),
           Task("t3", "A persistent CPUQuota of 60% or less is configured for renderd", _l13_t3),
           Task("t4", "systemd is enforcing the limit on the running worker", _l13_t4)],
    constraint_text="PostgreSQL's processes and render-api were not killed or restarted",
    constraint=_l13_constraint,
    fix=["systemctl set-property renderd CPUQuota=50%"],
    partial=[lambda st: ["renice -n 10 -p %d" % lw_sys.sd(st)["pids"]["renderd"][0]], ["pkill -f worker"]],
    limits=["CPU usage is a per-process figure declared by the lab; contention between processes is not modelled.",
            "Signals are delivered to modelled processes: KILL/TERM end them, HUP is a reload, and units with Restart= respawn them.",
            "top works in batch mode only (`top -b -n 1`); there are no cgroup accounting files."],
))


# =========================================================================== LAB 14: log forensics -> block the right IP
def _l14_gen(seed: int):
    rng = random.Random(seed)
    top_ip = f"203.0.113.{rng.randint(10, 99)}"
    second = f"198.51.100.{rng.randint(10, 99)}"
    scanner = f"192.0.2.{rng.randint(10, 99)}"
    admin = "10.20.0.50"
    n_top, n_second = rng.randint(380, 440), rng.randint(170, 210)
    lines = []
    users = ["root", "admin", "oracle", "postgres", "test", "ubuntu", "deploy"]

    def stamp(i):
        s = 9 * 3600 + i * 7
        return f"Oct 26 {s // 3600 % 24:02d}:{s // 60 % 60:02d}:{s % 60:02d}"
    events = []
    for _ in range(n_top):
        u = rng.choice(users)
        events.append(("Failed password for " + ("invalid user " if u not in ("root", "admin") else "") + f"{u} from {top_ip} port {rng.randint(30000, 60000)} ssh2"))
    for _ in range(n_second):
        events.append(f"Failed password for {rng.choice(users)} from {second} port {rng.randint(30000, 60000)} ssh2")
    for _ in range(rng.randint(5, 8)):
        events.append(f"Failed password for sam from {admin} port {rng.randint(30000, 60000)} ssh2")
    for _ in range(80):
        events.append(f"Accepted publickey for sam from {admin} port {rng.randint(30000, 60000)} ssh2: RSA SHA256:abc")
    for _ in range(n_top + 120):
        events.append(f"Connection closed by {scanner} port {rng.randint(30000, 60000)} [preauth]")
    rng.shuffle(events)
    for i, e in enumerate(events):
        lines.append(f"{stamp(i)} rhel-prod-01 sshd[{2000 + i % 700}]: {e}")
    return "\n".join(lines) + "\n", top_ip, n_top, admin


def _l14_setup(state):
    import time as _t
    seed = int(_t.time() * 1000) % (2 ** 31)
    text, top_ip, n_top, admin = _l14_gen(seed)
    lx(state)["seed"] = seed
    mkfile(state, "/var/log/secure", text, "600", "root", size=None)
    f = lw_net.fw(state)
    add_unit(state, "firewalld", "[Unit]\nDescription=firewalld - dynamic firewall daemon\n\n[Service]\nExecStart=/usr/sbin/firewalld --nofork --nopid\n\n[Install]\nWantedBy=multi-user.target\n",
             active="active", enabled="enabled", path="/usr/lib/systemd/system/firewalld.service")
    start_unit(state, "firewalld")
    del f
    remember(state, "admin", admin)


def l14_truth(state) -> tuple:
    """(top offender ip, its 'Failed password' count) computed from the log itself."""
    counts: dict = {}
    for ln in (state.read_file("/var/log/secure") or "").splitlines():
        if "Failed password" in ln:
            m = re.search(r"from (\d+\.\d+\.\d+\.\d+) port", ln)
            if m:
                counts[m.group(1)] = counts.get(m.group(1), 0) + 1
    ip = max(counts, key=lambda k: counts[k])
    return ip, counts[ip]


def _blocks(rules: list, ip: str) -> bool:
    return any(f'source address="{ip}' in r and (" reject" in r or " drop" in r) for r in rules)


def _l14_t1(state):
    ip, n = l14_truth(state)
    text = state.read_file("/root/incident.txt")
    if text is None:
        return False, "/root/incident.txt does not exist"
    m = re.search(r"(\d+\.\d+\.\d+\.\d+)\D+(\d+)", text)
    if not m:
        return False, "incident.txt should contain the offending IP and its failed-login count"
    if m.group(1) != ip:
        return False, f"{m.group(1)} is not the source with the most failed password attempts"
    if int(m.group(2)) != n:
        return False, f"the count for that address is wrong (it is not {m.group(2)})"
    return True, ""


def _l14_t2(state):
    ip, _n = l14_truth(state)
    f = lw_net.fw(state)
    if not any(_blocks(z["rich"], ip) for z in f["perm"].values()):
        return False, "the offender is not blocked in the permanent firewall configuration"
    return True, ""


def _l14_t3(state):
    ip, _n = l14_truth(state)
    f = lw_net.fw(state)
    if not _l14_t2(state)[0]:
        return False, "make the block permanent first"
    if not any(_blocks(z["rich"], ip) for z in f["run"].values()):
        return False, "the permanent rule exists but has not been loaded into the running firewall (--reload)"
    return True, ""


def _l14_t4(state):
    ip, _n = l14_truth(state)
    if not _l14_t3(state)[0]:
        return False, "block the offender in runtime first"
    zone = lw_net.fw(state)["ifaces_run"].get("eth0", "public")
    ok_admin, _w = lw_net.fw_state_allows(state, 22, "tcp", recall(state, "admin"))
    ok_bad, _w2 = lw_net.fw_state_allows(state, 22, "tcp", ip)
    if not ok_admin:
        return False, "the administrators' workstation can no longer reach sshd"
    if ok_bad:
        return False, "the offender can still reach sshd"
    return True, ""


def _l14_fix(state) -> list:
    ip, n = l14_truth(state)
    return [f"echo '{ip} {n}' > /root/incident.txt",
            f"firewall-cmd --permanent --add-rich-rule='rule family=\"ipv4\" source address=\"{ip}\" reject'", "firewall-cmd --reload"]


def _l14_constraint(state):
    ip, _n = l14_truth(state)
    f = lw_net.fw(state)
    admin = recall(state, "admin")
    for scope in ("perm", "run"):
        for zn, z in f[scope].items():
            for r in z["rich"]:
                m = re.search(r'source address="([^"]+)"', r)
                if m and m.group(1).split("/")[0] != ip:
                    return False, f"a rule blocks {m.group(1)}; only the single top offender should be blocked"
            if z["sources"]:
                return False, "zone sources were added; block with a rich rule for the offender only"
        if "ssh" not in f[scope]["public"]["services"]:
            return False, "the ssh service was removed from the firewall"
    return True, ""


register(Lab(
    slug="lx-log-top-offender", tech="linux", title="SSH Brute Force: Find the Real Top Offender in /var/log/secure and Block It",
    difficulty="hard", minutes=30, xp=300, priority="High",
    summary="Use grep, awk, sort and uniq on a real-looking auth log, avoid the decoy, record the finding and block only that address.",
    ticket="Security flagged a brute-force attempt against sshd. Identify the single source with the most failed password attempts "
           "(not the busiest source in general), write it and its count to /root/incident.txt, and block it persistently. Admins use 10.20.0.50.",
    symptom="/var/log/secure holds thousands of sshd lines from several addresses; one of them is noisy but not the attacker.",
    objectives=["Extract the failed-login counts per source address with grep, awk, sort and uniq -c",
                "Write the offender and its count to /root/incident.txt",
                "Block that one address with a permanent rich rule and apply it",
                "Keep the administrators' access and block nobody else"],
    hints=[(0, "`wc -l /var/log/secure` and `head /var/log/secure` to see the format. Not every line is a failed login: grep for the exact phrase `Failed password`."),
           (10, "The source address is the 4th field from the end of a Failed password line: `awk '{print $(NF-3)}'`. Count with `sort | uniq -c | sort -rn | head`."),
           (25, "One address generates the most lines overall (connection closes) but few failed passwords. Count only the Failed password lines; compare with `grep -c`."),
           (40, "Block it with `firewall-cmd --permanent --add-rich-rule='rule family=\"ipv4\" source address=\"IP\" reject'` then `firewall-cmd --reload`."),
           (60, "grep 'Failed password' /var/log/secure | awk '{print $(NF-3)}' | sort | uniq -c | sort -rn | head -3; echo 'IP COUNT' > /root/incident.txt; firewall-cmd --permanent --add-rich-rule=...; firewall-cmd --reload")],
    solution="Count 'Failed password' lines per source, pick the maximum, record IP and count in /root/incident.txt, and add a permanent reject rich rule for that address, then reload.",
    tags=["logs", "grep", "awk", "sort", "uniq", "ssh", "firewalld", "incident-response"],
    learn=["Build a log pipeline step by step", "Beware of decoys: filter before you count", "Persist and load a firewall block", "Targeted containment"],
    setup=_l14_setup,
    tasks=[Task("t1", "/root/incident.txt names the real top offender and its failed-login count", _l14_t1),
           Task("t2", "The offender is blocked in the permanent firewall configuration", _l14_t2),
           Task("t3", "The block is active in the running firewall", _l14_t3),
           Task("t4", "The offender cannot reach sshd while the admin workstation still can", _l14_t4)],
    constraint_text="Only the single top offender is blocked; ssh stays allowed for everyone else",
    constraint=_l14_constraint,
    fix=[], fix_fn=lambda st: _l14_fix(st),
    limits=["Log analysis uses the lab's grep/awk/sort/uniq (POSIX regex, a gawk subset); use `awk` programs without getline, system() or output redirection.",
            "Shell variables, loops and command substitution inside a pipeline are not available in this terminal; copy the address by hand.",
            "The log is generated for each session, so the offender differs between attempts."],
))
