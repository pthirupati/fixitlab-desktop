"""Faults: users and groups, permissions/ACLs, systemd, journald and logs, storage, cron and timers, processes."""
from __future__ import annotations

from apps.labs.provisioner.simulation import lw_misc
from apps.labs.provisioner.simulation.lw_host import swaps, timer_info, timers_state

from .linux_practice_core import *  # noqa: F401,F403
from .linux_practice_core import GIB, F, L, exists, fault, lx, lw_fs, lw_pkg, lw_sec, lw_sys, node

_PEOPLE = ["priya", "marco", "lena", "omar", "yuki", "dana", "ravi", "sofia", "noah", "ines", "kofi", "mei"]
_TEAMS = ["atlas", "borealis", "cobalt", "delta", "ember", "falcon", "granite", "harbor", "indigo", "juniper"]
_APPS = ["ledger", "courier", "relay", "beacon", "harvest", "prism", "quarry", "signal", "vector", "mosaic", "tally", "forge"]


def _user(state, name, **kw):
    if name not in state.users:
        L.add_user(state, name, **kw)


# =========================================================================== users and groups
@fault()
def u_create(n):
    who, team, uid = pick(_PEOPLE, n), "ops" + pick(_TEAMS, n)[:3], 2100 + n % 700

    def setup(state):
        L.add_group(state, team)

    def t1(state):
        u = state.users.get(who)
        return yes(u and u.uid == uid, f"user {who} does not exist with UID {uid}")

    def t2(state):
        u = state.users.get(who)
        return yes(u and in_group(state, who, team) and u.shell == "/bin/bash", f"{who} is not a member of {team} with shell /bin/bash")

    return F(name=f"onboard {who}", setup=setup, tasks=[(f"User {who} exists with UID {uid}", t1), (f"{who} belongs to {team} and logs in with /bin/bash", t2)],
             fix=[f"useradd -u {uid} -G {team} -s /bin/bash {who}"], symptom=f"New engineer {who} has no account (needs UID {uid}, supplementary group {team}, shell /bin/bash).",
             objective=f"Create the account {who} with UID {uid} in group {team}", look=f"`getent passwd {who}` and `getent group {team}`.",
             concept=f"useradd takes the UID with -u, supplementary groups with -G and the shell with -s.", shape="useradd -u UID -G group -s /bin/bash name", tags=["users"],
             guard=lambda s: yes(team in s.groups, f"group {team} was removed"))


@fault()
def u_lock(n):
    who = "ex" + pick(_PEOPLE, n + 3)

    def setup(state):
        _user(state, who)
        put(state, f"/home/{who}/handover.txt", "open tickets and notes\n", "600", who)

    def t1(state):
        u = state.users.get(who)
        return yes(u and (lw_misc.acct(state, who)["locked"] or u.locked), f"the password of {who} is still usable")

    def t2(state):
        u = state.users.get(who)
        return yes(u and u.shell in ("/sbin/nologin", "/usr/sbin/nologin", "/bin/false"), f"{who} still has a login shell")

    return F(name=f"offboard {who}", setup=setup, tasks=[(f"The password of {who} is locked", t1), (f"{who} has a non-login shell", t2)],
             fix=[f"passwd -l {who}", f"usermod -s /sbin/nologin {who}"], symptom=f"{who} left the company but can still log in; the account and home directory must be kept for audit.",
             objective=f"Disable logins for {who} without deleting the account", look=f"`getent passwd {who}` shows the shell; `passwd -S {who}` the password state.",
             concept=f"Offboarding locks the password and gives a nologin shell; userdel would destroy evidence.", shape="passwd -l name; usermod -s /sbin/nologin name",
             keep=f"The account and /home/{who} are kept", guard=lambda s: yes(who in s.users and exists(s, f"/home/{who}/handover.txt"), f"{who} or the home files were deleted"),
             damage=[f"userdel -r {who}"], tags=["users", "offboarding"])


@fault()
def u_aging(n):
    who = "svc-" + pick(_APPS, n)
    days, warn = pick([60, 90, 45, 30, 75], n), pick([10, 14, 21], n)

    def setup(state):
        _user(state, who, shell="/bin/bash")

    def t1(state):
        return yes(who in state.users and lw_misc.acct(state, who)["max"] == days, f"maximum password age of {who} is not {days} days")

    def t2(state):
        return yes(who in state.users and lw_misc.acct(state, who)["warn"] == warn, f"{who} is not warned {warn} days before expiry")

    return F(name=f"password policy for {who}", setup=setup, tasks=[(f"Password of {who} expires after {days} days", t1), (f"The expiry warning for {who} starts {warn} days ahead", t2)],
             fix=[f"chage -M {days} -W {warn} {who}"], symptom=f"The audit found that the password of {who} never expires; policy is {days} days with a {warn}-day warning.",
             objective=f"Apply a {days}-day password age with {warn} days warning to {who}", look=f"`chage -l {who}`.",
             concept="chage -M sets the maximum age, -W the warning period.", shape="chage -M days -W days name", tags=["users", "password-aging"])


@fault()
def u_group(n):
    who, have, need = pick(_PEOPLE, n + 5), "dev" + pick(_TEAMS, n)[:3], "release-" + pick(_TEAMS, n + 4)[:4]

    def setup(state):
        L.add_group(state, need)
        _user(state, who, groups=(have,))

    def t1(state):
        return yes(in_group(state, who, need), f"{who} is not a member of {need}")

    return F(name=f"group access for {who}", setup=setup, tasks=[(f"{who} is a member of {need} (keeping {have})", lambda s: yes(in_group(s, who, need) and in_group(s, who, have),
             f"{who} must be in both {have} and {need}"))],
             fix=[f"usermod -aG {need} {who}"], symptom=f"{who} cannot publish releases: the account needs group {need} in addition to its current groups.",
             objective=f"Add {who} to {need} without dropping existing groups", look=f"`id {who}`.",
             concept="usermod -G replaces the supplementary group list; -aG appends to it.", shape="usermod -aG group name",
             keep=f"{who} stays in {have}", guard=lambda s: yes(in_group(s, who, have), f"{who} lost membership of {have}"), damage=[f"usermod -G {need} {who}"], tags=["users", "groups"])


@fault()
def u_expire(n):
    who = "vendor" + str(1 + n % 40)
    date = pick(["2027-03-31", "2027-06-30", "2027-01-31", "2027-09-30", "2027-12-31"], n)

    def setup(state):
        _user(state, who)

    def t1(state):
        import datetime as dt
        want = (dt.date.fromisoformat(date) - dt.date(1970, 1, 1)).days
        return yes(who in state.users and lw_misc.acct(state, who)["expire"] == want, f"the account {who} does not expire on {date}")

    return F(name=f"contract end of {who}", setup=setup, tasks=[(f"Account {who} expires on {date}", t1)], fix=[f"chage -E {date} {who}"],
             symptom=f"Contractor account {who} has no end date; the contract ends {date}.", objective=f"Set the account expiry of {who} to {date}",
             look=f"`chage -l {who}` shows 'Account expires'.", concept="Account expiry (chage -E) is separate from password expiry.",
             shape="chage -E YYYY-MM-DD name", keep=f"{who} is not locked or deleted",
             guard=lambda s: yes(who in s.users and not lw_misc.acct(s, who)["locked"], f"{who} was locked or deleted before the contract end"),
             damage=[f"passwd -l {who}"], tags=["users"])


@fault()
def u_shell(n):
    who = pick(_PEOPLE, n + 7) + "-adm"

    def setup(state):
        _user(state, who, shell="/sbin/nologin")

    return F(name=f"login of {who}", setup=setup,
             tasks=[(f"{who} can open a shell again (/bin/bash)", lambda s: yes(who in s.users and s.users[who].shell == "/bin/bash", f"{who} still has a nologin shell"))],
             fix=[f"usermod -s /bin/bash {who}"], symptom=f"{who} authenticates but the session closes immediately with 'This account is currently not available'.",
             objective=f"Restore an interactive shell for {who}", look=f"`getent passwd {who}`, last field.",
             concept="The last passwd field is the login shell; nologin ends the session at once.", shape="usermod -s /bin/bash name", tags=["users"])


@fault("logindefs")
def u_defaults(n):
    days, umask = pick([90, 60, 120, 180], n), pick(["027", "077"], n)

    def setup(state):
        pass

    def t1(state):
        return yes(conf_value(state, "/etc/login.defs", "PASS_MAX_DAYS") == str(days), f"new accounts still get PASS_MAX_DAYS={conf_value(state, '/etc/login.defs', 'PASS_MAX_DAYS')}")

    def t2(state):
        return yes(conf_value(state, "/etc/login.defs", "UMASK") == umask, f"UMASK in login.defs is not {umask}")

    return F(name="account defaults", setup=setup, tasks=[(f"New accounts default to a {days}-day maximum password age", t1), (f"login.defs UMASK is {umask}", t2)],
             fix=[f"sed -i 's/^PASS_MAX_DAYS.*/PASS_MAX_DAYS {days}/' /etc/login.defs", f"sed -i 's/^UMASK.*/UMASK {umask}/' /etc/login.defs"],
             symptom=f"The account baseline requires PASS_MAX_DAYS {days} and UMASK {umask} for accounts created from now on.",
             objective="Change the defaults used for new accounts", look="`grep -E 'PASS_MAX|UMASK' /etc/login.defs`.",
             concept="/etc/login.defs supplies the defaults useradd applies to new accounts.", shape="sed -i 's/^KEY.*/KEY value/' /etc/login.defs",
             keep="UID_MIN in login.defs is unchanged", guard=lambda s: yes(conf_value(s, "/etc/login.defs", "UID_MIN") == "1000", "UID_MIN was changed"),
             damage=["sed -i 's/^UID_MIN.*/UID_MIN 500/' /etc/login.defs"], tags=["users", "login.defs"])


# =========================================================================== permissions and ACLs
@fault()
def p_setgid(n):
    team = pick(_TEAMS, n)
    d = f"/srv/projects/{team}"

    def setup(state):
        L.add_group(state, team)
        L.mkdir(state, "/srv/projects", "755")
        L.mkdir(state, d, "755", "root", "root")
        put(state, d + "/plan.md", "roadmap\n", "644")

    def t1(state):
        return yes(owner(state, d)[1] == team and mode(state, d) & 0o070 == 0o070, f"group {team} cannot write in {d}")

    def t2(state):
        return yes(mode(state, d) & 0o2000 and owner(state, d)[1] == team, f"new files in {d} would not inherit group {team} (setgid)")

    def t3(state):
        return yes(mode(state, d) & 0o007 == 0, f"{d} is still accessible to everyone else")

    return F(name=f"team directory {team}", setup=setup, tasks=[(f"{d} is writable by group {team}", t1), (f"Files created in {d} inherit group {team}", t2), (f"Other users have no access to {d}", t3)],
             fix=[f"chgrp {team} {d}", f"chmod 2770 {d}"], symptom=f"Team {team} cannot collaborate in {d}: members cannot create files, and outsiders can read it.",
             objective=f"Turn {d} into a private setgid directory for group {team}", look=f"`ls -ld {d}` and `getent group {team}`.",
             concept="A shared directory needs the team as group owner, group rwx, the setgid bit and no access for others.", shape="chgrp group dir; chmod 2770 dir",
             keep=f"{d}/plan.md still exists", guard=lambda s: yes(exists(s, d + "/plan.md") and mode(s, d) & 0o002 == 0, f"{d} became world-writable or lost files"),
             damage=[f"chmod 2777 {d}"], tags=["permissions", "setgid"])


@fault()
def p_acl(n):
    who, app = "auditor" + str(1 + n % 30), pick(_APPS, n)
    d, f = f"/var/lib/{app}-reports", f"/var/lib/{app}-reports/q3.csv"

    def setup(state):
        _user(state, who)
        L.mkdir(state, d, "750", "root", "root")
        put(state, f, "account,total\n17,400\n", "640")
        remember_sha(state, f)

    def t1(state):
        return yes(lw_fs.can(state, who, f, "r"), f"{who} cannot read {f}")

    def t2(state):
        return yes(lw_fs.can(state, who, f, "r") and owner(state, f) == ("root", "root") and mode(state, f) & 0o007 == 0, "access must come from an ACL: owner, group and 'other' stay as they are")

    return F(name=f"read access to {app} reports", setup=setup, tasks=[(f"{who} can read {f}", t1), ("Access is granted by ACL, not by opening the file to others or changing its owner", t2)],
             fix=[f"setfacl -m u:{who}:rx {d}", f"setfacl -m u:{who}:r {f}"], symptom=f"Auditor {who} must read {f} but gets 'Permission denied'; no one else may gain access.",
             objective=f"Grant {who} read access with ACLs only", look=f"`ls -ld {d}`, `getfacl {f}`.",
             concept="The user needs execute on the directory as well as read on the file; setfacl grants one named user.", shape="setfacl -m u:name:perms path",
             keep=f"{f} keeps its content and is not readable by others", guard=lambda s: yes(same(s, f) and mode(s, f) & 0o007 == 0 and mode(s, d) & 0o007 == 0, f"{f} was changed or opened to everyone"),
             damage=[f"chmod 644 {f}"], tags=["acl", "permissions"])


@fault()
def p_dacl(n):
    team, who = "qa" + pick(_TEAMS, n)[:3], "ci" + pick(_APPS, n)[:4]
    d = f"/opt/drop-{pick(_APPS, n + 2)}"

    def setup(state):
        L.add_group(state, team)
        _user(state, who, system=True)
        L.mkdir(state, d, "750", "root", team)

    def t1(state):
        acl = lx(state).get("acl", {}).get(d) or {}
        e = str(acl.get("default", ""))
        return yes(who in e and acl.get("default"), f"{d} has no default ACL entry for {who}; new files would not be readable by it")

    def t2(state):
        return yes(lw_fs.can(state, who, d, "r") and lw_fs.can(state, who, d, "x"), f"{who} cannot list {d} today")

    return F(name=f"inherited access on {d}", setup=setup, tasks=[(f"New files in {d} automatically grant {who} access (default ACL)", t1), (f"{who} can list {d} now", t2)],
             fix=[f"setfacl -m u:{who}:rx {d}", f"setfacl -d -m u:{who}:rx {d}"], symptom=f"Files that group {team} drops into {d} must be readable by the service account {who}, now and in future.",
             objective=f"Give {who} current and inherited access on {d}", look=f"`getfacl {d}`.",
             concept="An access ACL applies to the directory now; a default ACL (-d) is copied onto new entries.", shape="setfacl -m ... dir; setfacl -d -m ... dir",
             keep=f"{d} stays closed to others", guard=lambda s: yes(mode(s, d) & 0o007 == 0, f"{d} was opened to everyone"), damage=[f"chmod 755 {d}"], tags=["acl"])


@fault()
def p_secret(n):
    app = pick(_APPS, n + 1)
    f, who = f"/etc/{app}/db.secret", app[:6] + "d"

    def setup(state):
        _user(state, who, system=True)
        put(state, f, f"password=S3cret-{n}\n", "666")
        remember_sha(state, f)

    def t1(state):
        return yes(mode(state, f) & 0o007 == 0 and exists(state, f), f"{f} is still accessible to every user")

    def t2(state):
        return yes(lw_fs.can(state, who, f, "r") and not lw_fs.can(state, who, f, "w"), f"the service account {who} must be able to read but not change {f}")

    return F(name=f"protect {app} secret", setup=setup, tasks=[(f"{f} is not accessible to other users", t1), (f"{who} can read it but not modify it", t2)],
             fix=[f"chgrp {who} {f}", f"chmod 640 {f}"], symptom=f"A scan reports {f} world-writable. The service runs as {who} and only needs to read it.",
             objective=f"Restrict {f} to root and read-only for {who}", look=f"`ls -l {f}` and `id {who}`.",
             concept="Owner root with read/write, the service's group with read, nothing for others.", shape="chgrp group file; chmod 640 file",
             keep=f"the secret in {f} is unchanged", guard=lambda s: yes(same(s, f), f"{f} was edited or removed"), damage=[f"rm -f {f}"], tags=["permissions", "secrets"])


@fault()
def p_sticky(n):
    d = f"/srv/exchange-{pick(_TEAMS, n + 1)}"

    def setup(state):
        L.mkdir(state, d, "777")
        put(state, d + "/note.txt", "shared\n", "644")

    return F(name=f"sticky drop box {d}", setup=setup,
             tasks=[(f"Users can still create files in {d}", lambda s: yes(mode(s, d) & 0o1000 and mode(s, d) & 0o007 == 0o007, f"{d} needs mode 1777")),
                    (f"Users cannot delete each other's files in {d}", lambda s: yes(mode(s, d) & 0o1000, f"{d} has no sticky bit"))],
             fix=[f"chmod 1777 {d}"], symptom=f"Anyone can delete other people's files in the shared directory {d}.",
             objective=f"Protect files in {d} while keeping it shared", look=f"`ls -ld {d}`.", concept="The sticky bit lets only a file's owner (or root) remove it.",
             shape="chmod 1777 dir", keep=f"{d} remains shared and keeps its files", guard=lambda s: yes(exists(s, d + "/note.txt") and mode(s, d) & 0o007 == 0o007, f"{d} was closed or emptied"),
             damage=[f"chmod 1770 {d}"], tags=["permissions", "sticky"])


@fault()
def p_chown(n):
    app = pick(_APPS, n + 3)
    d, who = f"/var/www-{app}", app[:5] + "web"

    def setup(state):
        _user(state, who, system=True)
        L.mkdir(state, d, "755")
        L.mkdir(state, d + "/uploads", "755", "root")
        put(state, d + "/uploads/logo.svg", "<svg/>\n", "644")
        put(state, d + "/index.html", "<h1>ok</h1>\n", "644")

    def t1(state):
        return yes(all(owner(state, p) == (who, who) for p in (d + "/uploads", d + "/uploads/logo.svg")), f"{d}/uploads and its files are not owned by {who}:{who}")

    return F(name=f"upload ownership for {app}", setup=setup, tasks=[(f"{d}/uploads and everything in it belongs to {who}:{who}", t1),
             (f"{who} can create files in {d}/uploads", lambda s: yes(lw_fs.can(s, who, d + "/uploads", "w"), f"{who} cannot write there"))],
             fix=[f"chown -R {who}:{who} {d}/uploads"], symptom=f"Uploads fail with EACCES: after a restore as root, {d}/uploads is no longer owned by the web account {who}.",
             objective=f"Restore ownership of the upload tree to {who}", look=f"`ls -lR {d}`.", concept="Ownership must be fixed recursively, but only on the writable tree.",
             shape="chown -R user:group dir", keep=f"{d}/index.html stays owned by root", guard=lambda s: yes(owner(s, d + "/index.html")[0] == "root", "the static content was handed to the web account"),
             damage=[f"chown -R {who}:{who} {d}"], tags=["ownership"])


@fault()
def p_suid(n):
    f = f"/usr/local/bin/{pick(_APPS, n + 4)}-helper"

    def setup(state):
        put(state, f, "#!/bin/bash\necho helper\n", "4755")
        remember_sha(state, f)

    return F(name=f"remove stray SUID from {f.rsplit('/', 1)[1]}", setup=setup,
             tasks=[(f"{f} no longer runs with the SUID bit", lambda s: yes(exists(s, f) and not mode(s, f) & 0o4000, f"{f} is still SUID root")),
                    (f"{f} is still executable by everyone", lambda s: yes(exists(s, f) and mode(s, f) & 0o111 == 0o111 and not mode(s, f) & 0o4000, "it must be mode 0755"))],
             fix=[f"chmod 0755 {f}"], symptom=f"The security scan flags the script {f} as SUID root.", objective=f"Drop the SUID bit from {f} without disabling it",
             look=f"`ls -l {f}` (an 's' in the owner triad).", concept="SUID runs a program with its owner's identity; a helper script must not have it.",
             shape="chmod 0755 file", keep=f"{f} is not deleted or edited", guard=lambda s: yes(same(s, f), f"{f} was removed or edited"), damage=[f"rm -f {f}"], tags=["suid", "security"])


@fault()
def p_exec(n):
    f = f"/usr/local/sbin/{pick(_APPS, n + 5)}-rotate.sh"

    def setup(state):
        put(state, f, "#!/bin/bash\necho rotated\n", "600")
        remember_sha(state, f)

    return F(name=f"run permission on {f.rsplit('/', 1)[1]}", setup=setup,
             tasks=[(f"root can execute {f}", lambda s: yes(exists(s, f) and mode(s, f) & 0o100, "the owner has no execute bit")),
                    (f"{f} is mode 0750", lambda s: yes(exists(s, f) and mode(s, f) == 0o750, "the required mode is 0750"))],
             fix=[f"chmod 750 {f}"], symptom=f"Running {f} fails with 'Permission denied'; the standard for admin scripts is mode 0750.",
             objective=f"Make {f} executable with mode 0750", look=f"`ls -l {f}`.", concept="A script needs the execute bit; 0750 keeps it away from others.",
             shape="chmod 750 file", keep=f"{f} keeps its content", guard=lambda s: yes(same(s, f) and mode(s, f) & 0o002 == 0, f"{f} was edited or made world-writable"),
             damage=[f"chmod 777 {f}"], tags=["permissions"])


@fault()
def p_umask(n):
    mask = pick(["027", "077", "007"], n)
    f = f"/etc/profile.d/{pick(_TEAMS, n + 2)}-umask.sh"

    def setup(state):
        put(state, f, "# shared login settings\numask 000\n", "644")

    def t1(state):
        vals = [ln.split()[1] for ln in read(state, f).splitlines() if ln.strip().startswith("umask ") and len(ln.split()) > 1]
        return yes(vals and vals[-1].zfill(3)[-3:] == mask, f"{f} still sets umask {vals[-1] if vals else '(none)'}")

    return F(name=f"login umask {mask}", setup=setup, tasks=[(f"{f} sets umask {mask} for login shells", t1)],
             fix=[f"sed -i 's/^umask .*/umask {mask}/' {f}"], symptom=f"Files created by users are world-writable: {f} sets the wrong umask (required: {mask}).",
             objective=f"Set the login umask to {mask}", look=f"`cat {f}`.", concept="The umask removes permission bits from new files; 000 removes none.",
             shape="sed -i 's/^umask .*/umask VALUE/' file", tags=["umask"])


# =========================================================================== systemd
def _app_unit(state, app, **kw):
    appbin(state, f"/opt/{app}/bin/{app}")
    L.mkdir(state, f"/opt/{app}", "755")
    unit(state, app, f"/opt/{app}/bin/{app}", **kw)


def _fresh(state, app):
    disk = lw_sys.props_of(state, app, use_loaded=False)
    loaded = lw_sys.props_of(state, app, use_loaded=True)
    return disk == loaded


@fault()
def s_exec(n):
    app = pick(_APPS, n) + "d"

    def setup(state):
        appbin(state, f"/opt/{app}/bin/{app}")
        unit(state, app, f"/opt/{app}/{app}", active=True)
        remember_sha(state, f"/opt/{app}/bin/{app}")

    def t1(state):
        p = lw_sys.props_of(state, app, use_loaded=False).get("ExecStart", "")
        return yes(p.split()[:1] == [f"/opt/{app}/bin/{app}"], f"{app}.service starts {p or 'nothing'}")

    return F(name=f"{app} start path", setup=setup, tasks=[(f"{app}.service's ExecStart points at the installed binary", t1),
             (f"{app}.service is running with the corrected unit", lambda s: yes(is_active(s, app) and _fresh(s, app) and t1(s)[0], f"{app}.service is not running the corrected definition"))],
             fix=[f"sed -i 's|ExecStart=/opt/{app}/{app}|ExecStart=/opt/{app}/bin/{app}|' /etc/systemd/system/{app}.service", "systemctl daemon-reload", f"systemctl restart {app}"],
             symptom=f"{app}.service fails with status 203/EXEC since the package layout changed (binary is under /opt/{app}/bin).",
             objective=f"Repair and start {app}.service", look=f"`systemctl status {app}` and `journalctl -u {app}`.",
             concept="203/EXEC means the path in ExecStart could not be executed; after editing a unit run daemon-reload.", shape="edit ExecStart; systemctl daemon-reload; systemctl restart unit",
             keep=f"the {app} binary is unchanged", guard=lambda s: yes(same(s, f"/opt/{app}/bin/{app}"), f"the {app} binary was modified"),
             damage=[f"rm -f /opt/{app}/bin/{app}"], tags=["systemd"])


@fault()
def s_user(n):
    app = pick(_APPS, n + 2) + "-worker"
    who, typo = app.split("-")[0] + "svc", app.split("-")[0] + "-svc"

    def setup(state):
        _user(state, who, system=True)
        _app_unit(state, app, user=typo)

    return F(name=f"{app} service account", setup=setup,
             tasks=[(f"{app}.service runs as the existing account {who}", lambda s: yes(lw_sys.props_of(s, app, use_loaded=False).get("User") == who, f"User= is {lw_sys.props_of(s, app, use_loaded=False).get('User')}")),
                    (f"{app}.service is active", lambda s: yes(is_active(s, app), f"{app}.service is not running"))],
             fix=[f"sed -i 's/^User=.*/User={who}/' /etc/systemd/system/{app}.service", "systemctl daemon-reload", f"systemctl restart {app}"],
             symptom=f"{app}.service exits with 217/USER: it names an account that does not exist (the provisioned one is {who}).",
             objective=f"Run {app} as {who}", look=f"`systemctl status {app}`, `getent passwd {who}`.", concept="217/USER means User= cannot be resolved; fix the unit, do not fall back to root.",
             shape="edit User=; daemon-reload; restart", keep=f"{app} does not run as root", guard=lambda s: yes(lw_sys.props_of(s, app, use_loaded=False).get("User") not in (None, "root"), f"{app} was switched to root"),
             damage=[f"sed -i 's/^User=.*/User=root/' /etc/systemd/system/{app}.service"], tags=["systemd"])


@fault()
def s_masked(n):
    app = pick(_APPS, n + 4) + "-agent"

    def setup(state):
        appbin(state, f"/opt/{app}/bin/{app}")
        put(state, f"/usr/lib/systemd/system/{app}.service", "", "644")
        L.add_unit(state, app, f"[Unit]\nDescription={app}\n\n[Service]\nType=simple\nExecStart=/opt/{app}/bin/{app}\n\n[Install]\nWantedBy=multi-user.target\n",
                   masked=True, path=f"/usr/lib/systemd/system/{app}.service")

    return F(name=f"unmask {app}", setup=setup, tasks=[(f"{app}.service is unmasked and running", lambda s: yes(is_active(s, app) and s.services[app].enabled != "masked", f"{app}.service is masked or stopped")),
             (f"{app}.service is enabled at boot", lambda s: yes(is_enabled(s, app), f"{app}.service is not enabled"))],
             fix=[f"systemctl unmask {app}", f"systemctl enable --now {app}"], symptom=f"`systemctl start {app}` answers 'Unit {app}.service is masked'.",
             objective=f"Unmask, start and enable {app}", look=f"`systemctl status {app}` shows the load state.", concept="A masked unit is linked to /dev/null and can neither be started nor enabled until unmasked.",
             shape="systemctl unmask unit; systemctl enable --now unit", tags=["systemd"])


@fault()
def s_enable(n):
    app = pick(_APPS, n + 6) + "-api"

    def setup(state):
        _app_unit(state, app, enabled=False, active=True)
        remember_sha(state, f"/etc/systemd/system/{app}.service")

    return F(name=f"boot start of {app}", setup=setup,
             tasks=[(f"{app}.service is enabled so it starts at boot", lambda s: yes(is_enabled(s, app), f"{app}.service is running but disabled"))],
             fix=[f"systemctl enable {app}"], symptom=f"{app}.service runs now but was missing after the last reboot.", objective=f"Make {app} start at boot",
             look=f"`systemctl is-enabled {app}`.", concept="start affects the running system, enable affects the next boot.", shape="systemctl enable unit",
             keep=f"{app} stays running with its unit unchanged", guard=lambda s: yes(is_active(s, app) and same(s, f"/etc/systemd/system/{app}.service"), f"{app} was stopped or its unit edited"),
             damage=[f"systemctl stop {app}"], tags=["systemd"])


@fault()
def s_restart(n):
    app = pick(_APPS, n + 7) + "-sync"
    policy, sec = pick(["on-failure", "always"], n), pick(["5", "10", "15", "30"], n)

    def setup(state):
        _app_unit(state, app)

    def val(s, k):
        return lw_sys.props_of(s, app, use_loaded=True).get(k)

    drop = f"/etc/systemd/system/{app}.service"
    return F(name=f"self-healing {app}", setup=setup,
             tasks=[(f"systemd restarts {app} with Restart={policy}", lambda s: yes(val(s, "Restart") == policy, f"the loaded Restart= is {val(s, 'Restart') or 'no'}")),
                    (f"A restart waits {sec} seconds (RestartSec)", lambda s: yes(str(val(s, "RestartSec") or "").rstrip("s") == sec, f"the loaded RestartSec= is {val(s, 'RestartSec')}"))],
             fix=[f"sed -i 's/^\\[Service\\]/[Service]\\nRestart={policy}\\nRestartSec={sec}/' {drop}", "systemctl daemon-reload"],
             symptom=f"{app}.service stays down after a crash; the standard is Restart={policy} with RestartSec={sec}.", objective=f"Configure automatic restart of {app}",
             look=f"`systemctl cat {app}`.", concept="Restart= and RestartSec= belong in [Service]; systemd only sees them after daemon-reload.", shape="add both lines under [Service]; systemctl daemon-reload",
             keep=f"{app} stays running", guard=lambda s: yes(is_active(s, app), f"{app} is not running"), damage=[f"systemctl stop {app}"], tags=["systemd"])


@fault()
def s_envfile(n):
    app = pick(_APPS, n + 8) + "-gw"
    env, port = f"/etc/sysconfig/{app}", 8100 + n % 80

    def setup(state):
        appbin(state, f"/opt/{app}/bin/{app}")
        put(state, f"/usr/share/{app}/env.sample", "LISTEN_PORT=CHANGE_ME\nLOG_LEVEL=info\n", "644")
        unit(state, app, f"/opt/{app}/bin/{app}", extra=f"EnvironmentFile={env}\n")

    return F(name=f"{app} environment file", setup=setup,
             tasks=[(f"{env} sets LISTEN_PORT={port}", lambda s: yes(conf_value(s, env, "LISTEN_PORT") == str(port), f"{env} is missing or has the wrong port")),
                    (f"{app}.service is active", lambda s: yes(is_active(s, app) and conf_value(s, env, "LISTEN_PORT") == str(port), f"{app}.service is not running with that configuration"))],
             fix=[f"printf 'LISTEN_PORT={port}\\nLOG_LEVEL=info\\n' > {env}", f"systemctl restart {app}"],
             symptom=f"{app}.service fails because its EnvironmentFile {env} is missing; a template is in /usr/share/{app}/env.sample and the port must be {port}.",
             objective=f"Create the environment file and start {app}", look=f"`journalctl -u {app}`, `systemctl cat {app}`.",
             concept="A missing EnvironmentFile (without a leading dash) stops the start; create it rather than deleting the line.", shape="write the file, then systemctl restart unit",
             keep=f"the unit still reads {env}", guard=lambda s: yes(env in read(s, f"/etc/systemd/system/{app}.service"), "the EnvironmentFile line was removed"),
             damage=[f"sed -i '/EnvironmentFile/d' /etc/systemd/system/{app}.service"], tags=["systemd"])


@fault()
def s_dep(n):
    app, dep = pick(_APPS, n + 9) + "-web", pick(_APPS, n + 3) + "-cache"

    def setup(state):
        _app_unit(state, dep)
        _app_unit(state, app)

    def val(s, k):
        return " ".join(lw_sys.props_of(s, app, use_loaded=True).get(k, "").split())

    return F(name=f"ordering of {app} and {dep}", setup=setup,
             tasks=[(f"{app}.service requires {dep}.service", lambda s: yes(f"{dep}.service" in val(s, "Requires").split(), "no Requires= on the loaded unit")),
                    (f"{app}.service is started after {dep}.service", lambda s: yes(f"{dep}.service" in val(s, "After").split(), "no After= on the loaded unit"))],
             fix=[f"sed -i 's/^\\[Unit\\]/[Unit]\\nRequires={dep}.service\\nAfter={dep}.service/' /etc/systemd/system/{app}.service", "systemctl daemon-reload"],
             symptom=f"After reboots {app} sometimes starts before {dep} and serves errors.", objective=f"Declare the dependency of {app} on {dep}",
             look=f"`systemctl cat {app}`.", concept="Requires= pulls the unit in; After= orders it. Both are needed.", shape="add Requires= and After= under [Unit]; daemon-reload",
             keep=f"both services stay running", guard=lambda s: yes(is_active(s, app) and is_active(s, dep), "one of the two services stopped"), damage=[f"systemctl stop {dep}"], tags=["systemd"])


@fault()
def s_limit(n):
    app = pick(_APPS, n + 10) + "-ingest"
    lim = pick(["16384", "32768", "65536", "8192"], n)

    def setup(state):
        _app_unit(state, app, extra="LimitNOFILE=1024\n")

    return F(name=f"file limit of {app}", setup=setup,
             tasks=[(f"{app}.service is loaded with LimitNOFILE={lim}", lambda s: yes(lw_sys.props_of(s, app, use_loaded=True).get("LimitNOFILE") == lim, "the running definition has a different limit")),
                    (f"{app}.service was restarted with that limit and is active", lambda s: yes(is_active(s, app) and lw_sys.props_of(s, app, use_loaded=True).get("LimitNOFILE") == lim, "not active with the new limit"))],
             fix=[f"sed -i 's/^LimitNOFILE=.*/LimitNOFILE={lim}/' /etc/systemd/system/{app}.service", "systemctl daemon-reload", f"systemctl restart {app}"],
             symptom=f"{app} logs 'Too many open files'; services need {lim} descriptors and limits.conf does not apply to units.",
             objective=f"Raise the descriptor limit of {app} to {lim}", look=f"`systemctl cat {app}`.", concept="systemd units take limits from LimitNOFILE=, not from /etc/security/limits.conf.",
             shape="edit LimitNOFILE=; daemon-reload; restart", tags=["systemd", "limits"])


@fault("limitsconf")
def l_limits(n):
    who, lim = pick(_APPS, n + 1) + "run", pick(["65536", "32768", "16384"], n)
    f = f"/etc/security/limits.d/90-{who}.conf"

    def setup(state):
        _user(state, who)
        L.mkdir(state, "/etc/security/limits.d", "755")
        put(state, f, f"{who} soft nofile 1024\n{who} hard nofile 4096\n", "644")

    def val(s, typ):
        out = None
        for p in ["/etc/security/limits.conf"] + sorted(x for x in s.vfs if x.startswith("/etc/security/limits.d/") and x.endswith(".conf")):
            for ln in read(s, p).splitlines():
                t = ln.split("#")[0].split()
                if len(t) == 4 and t[0] == who and t[2] == "nofile" and t[1] in (typ, "-"):
                    out = t[3]
        return out

    return F(name=f"open-file limit for {who}", setup=setup,
             tasks=[(f"{who} has a soft nofile limit of {lim}", lambda s: yes(val(s, "soft") == lim, f"the soft limit is {val(s, 'soft')}")),
                    (f"{who} has a hard nofile limit of {lim}", lambda s: yes(val(s, "hard") == lim, f"the hard limit is {val(s, 'hard')}"))],
             fix=[f"sed -i 's/nofile .*/nofile {lim}/' {f}"], symptom=f"Login sessions of {who} stop at 1024 open files; both limits must be {lim}.",
             objective=f"Set the PAM limits of {who} to {lim}", look=f"`cat {f}`.", concept="pam_limits reads limits.conf and then limits.d; later files win.",
             shape="edit the soft and hard lines", tags=["limits"])


@fault("target")
def s_target(n):
    want = "multi-user.target"

    def setup(state):
        lw_sys.sd(state)["default"] = "graphical.target"

    return F(name="default boot target", setup=setup,
             tasks=[(f"The default target is {want}", lambda s: yes(lw_sys.sd(s).get("default", want) == want, f"the default target is {lw_sys.sd(s).get('default')}"))],
             fix=["systemctl set-default multi-user"], symptom="The server boots into graphical.target, which this build does not allow.",
             objective=f"Set the default target to {want}", look="`systemctl get-default`.", concept="The default target is what systemd reaches at boot.",
             shape="systemctl set-default multi-user", tags=["systemd", "targets"])


# =========================================================================== timers and cron
def _job(state, path):
    appbin(state, path, "echo job")
    remember_sha(state, path)


def _cron_ok(state, script, sched):
    for e in lw_sec.cron_entries(state):
        if script in e.get("cmd", "") and " ".join(e.get("sched", "").split()) == sched:
            return lw_sec.cron_job_runs(state, e)
    return False, f"no cron entry runs {script} at '{sched}'"


@fault()
def c_entry(n):
    app = pick(_APPS, n)
    script = f"/usr/local/bin/{app}-backup.sh"
    hh, mm = 1 + n % 5, pick([0, 15, 30, 45], n)
    sched = f"{mm} {hh} * * *"

    def setup(state):
        _job(state, script)

    return F(name=f"schedule {app} backup", setup=setup, tasks=[(f"{script} runs every day at {hh:02d}:{mm:02d}", lambda s: _cron_ok(s, script, sched))],
             fix=[f"echo '{sched} root {script}' > /etc/cron.d/{app}-backup"], symptom=f"Nothing schedules {script}; it must run daily at {hh:02d}:{mm:02d}.",
             objective=f"Add a daily cron job for {script}", look="`ls /etc/cron.d`, `crontab -l`.", concept="/etc/cron.d lines have five time fields, then the user, then the command.",
             shape="echo 'M H * * * user command' > /etc/cron.d/name", keep=f"{script} is unchanged", guard=lambda s: yes(same(s, script), f"{script} was modified"),
             damage=[f"rm -f {script}"], tags=["cron"])


@fault()
def c_sched(n):
    app = pick(_APPS, n + 2)
    script, f = f"/usr/local/bin/{app}-report.sh", f"/etc/cron.d/{app}-report"
    mins = pick([5, 10, 15, 20], n)

    def setup(state):
        _job(state, script)
        put(state, f, f"*/{mins * 61} * * * * root {script}\n", "644")

    return F(name=f"report schedule of {app}", setup=setup, tasks=[(f"{script} runs every {mins} minutes", lambda s: _cron_ok(s, script, f"*/{mins} * * * *"))],
             fix=[f"echo '*/{mins} * * * * root {script}' > {f}"], symptom=f"The report from {script} never arrives: {f} has an impossible minute field; it should run every {mins} minutes.",
             objective=f"Repair the schedule in {f}", look=f"`cat {f}` and check the minute field.", concept="Minute values are 0-59; */N means every N minutes.",
             shape="rewrite the line with a valid minute field", keep=f"{script} is unchanged", guard=lambda s: yes(same(s, script), f"{script} was modified"), damage=[f"rm -f {script}"], tags=["cron"])


@fault("crond")
def c_down(n):
    script = f"/usr/local/bin/{pick(_APPS, n + 5)}-purge.sh"
    f = "/etc/cron.d/" + script.rsplit("/", 1)[1][:-3]

    def setup(state):
        _job(state, script)
        put(state, f, f"0 3 * * * root {script}\n", "644")
        put(state, "/usr/sbin/crond", "bin", "755")
        L.add_unit(state, "crond", "[Unit]\nDescription=Command Scheduler\n\n[Service]\nType=simple\nExecStart=/usr/sbin/crond -n\n\n[Install]\nWantedBy=multi-user.target\n")
        state.processes = [p for p in state.processes if "crond" not in str(getattr(p, "command", ""))]

    return F(name="start the cron daemon", setup=setup,
             tasks=[("crond is running", lambda s: yes(is_active(s, "crond"), "crond.service is stopped")),
                    ("crond starts at boot", lambda s: yes(is_enabled(s, "crond"), "crond.service is disabled"))],
             fix=["systemctl enable --now crond"], symptom=f"No scheduled job has run for days (for example {f}).", objective="Start and enable the cron daemon",
             look="`systemctl status crond`.", concept="Correct crontabs do nothing while crond is stopped.", shape="systemctl enable --now crond",
             keep=f"{f} stays in place", guard=lambda s: yes(script in read(s, f), f"{f} was changed"), damage=[f"rm -f {f}"], tags=["cron"])


@fault("cronallow")
def c_deny(n):
    who = pick(_PEOPLE, n + 2) + "-batch"

    def setup(state):
        _user(state, who)
        put(state, "/etc/cron.deny", f"nobody\n{who}\n", "644")

    def t(s):
        deny = read(s, "/etc/cron.deny").split()
        allow = s.read_file("/etc/cron.allow")
        return yes(who not in deny and (allow is None or who in allow.split()), f"{who} is still refused by cron.allow/cron.deny")

    return F(name=f"cron access for {who}", setup=setup, tasks=[(f"{who} is allowed to use crontab", t)], fix=[f"sed -i '/^{who}$/d' /etc/cron.deny"],
             symptom=f"`crontab -e` as {who} says 'You are not allowed to use this program'.", objective=f"Allow {who} to use cron",
             look="`cat /etc/cron.deny /etc/cron.allow`.", concept="If cron.allow exists only listed users may schedule; otherwise everyone not in cron.deny.",
             shape="remove the name from cron.deny", keep="other entries in cron.deny stay", guard=lambda s: yes("nobody" in read(s, "/etc/cron.deny").split(), "cron.deny was emptied"),
             damage=["truncate -s 0 /etc/cron.deny"], tags=["cron"])


@fault()
def c_timer(n):
    app = pick(_APPS, n + 7)
    name = f"{app}-cleanup"
    hh = 1 + n % 5

    def setup(state):
        appbin(state, f"/usr/local/bin/{name}.sh", "echo clean")
        L.add_unit(state, name, f"[Unit]\nDescription={name}\n\n[Service]\nType=oneshot\nExecStart=/usr/local/bin/{name}.sh\n")
        put(state, f"/etc/systemd/system/{name}.timer", f"[Unit]\nDescription={name} timer\n\n[Timer]\nOnCalendar=*-*-* {hh}:99\n\n[Install]\nWantedBy=timers.target\n", "644")

    def t1(s):
        info = timer_info(s, name)
        if not info.get("exists") or info["bad"]:
            return False, "OnCalendar is not a valid expression"
        import datetime as dt
        good = any(pred(dt.datetime(2026, 11, 2, hh, 0, 0)) for _v, _n, pred in info["cal"])
        bad = any(pred(dt.datetime(2026, 11, 2, (hh + 1) % 24, 0, 0)) for _v, _n, pred in info["cal"])
        return yes(good and not bad, f"it must fire daily at {hh:02d}:00 only")

    def t2(s):
        rec = timers_state(s).get(name, {})
        return yes(rec.get("enabled") and rec.get("active") and t1(s)[0], f"{name}.timer is not both enabled and active")

    return F(name=f"{name} timer", setup=setup, tasks=[(f"{name}.timer fires daily at {hh:02d}:00", t1), (f"{name}.timer is enabled and active", t2)],
             fix=[f"sed -i 's/^OnCalendar=.*/OnCalendar=*-*-* {hh:02d}:00/' /etc/systemd/system/{name}.timer", "systemctl daemon-reload", f"systemctl enable --now {name}.timer"],
             symptom=f"{name}.timer never fires; it should start {name}.service every day at {hh:02d}:00.", objective=f"Fix, enable and start {name}.timer",
             look=f"`systemctl list-timers --all`, `cat /etc/systemd/system/{name}.timer`.", concept="A timer with an unparsable OnCalendar is refused; enable and start the .timer, not the service.",
             shape="edit OnCalendar; daemon-reload; systemctl enable --now name.timer", keep=f"{name}.service is unchanged",
             guard=lambda s: yes("oneshot" in read(s, f"/etc/systemd/system/{name}.service"), "the service unit was changed"), damage=[f"sed -i 's/oneshot/simple/' /etc/systemd/system/{name}.service"], tags=["timers"])


# =========================================================================== logging
@fault("journald")
def j_persist(n):
    size = pick(["200M", "500M", "1G", "300M"], n)
    d = "/etc/systemd/journald.conf.d"

    def setup(state):
        put(state, "/etc/systemd/journald.conf", "[Journal]\n#Storage=auto\n#SystemMaxUse=\n", "644")
        L.mkdir(state, d, "755")
        L.add_unit(state, "systemd-journald", "[Unit]\nDescription=Journal Service\n\n[Service]\nType=simple\nExecStart=/usr/lib/systemd/systemd-journald\n")
        put(state, "/usr/lib/systemd/systemd-journald", "bin", "755")
        state.services["systemd-journald"].active = "active"

    def cfg(s, k):
        return dropin_value(s, "/etc/systemd/journald.conf", d, k)

    return F(name="persistent journal", setup=setup,
             tasks=[("journald stores logs persistently", lambda s: yes(cfg(s, "Storage") == "persistent", f"Storage={cfg(s, 'Storage') or 'auto (volatile here)'}")),
                    (f"The journal is capped at {size}", lambda s: yes(cfg(s, "SystemMaxUse") == size, f"SystemMaxUse={cfg(s, 'SystemMaxUse') or 'unset'}"))],
             fix=[f"printf '[Journal]\\nStorage=persistent\\nSystemMaxUse={size}\\n' > {d}/10-persist.conf", "systemctl restart systemd-journald"],
             symptom=f"Logs from before the last reboot are gone. They must be kept on disk, using at most {size}.", objective=f"Make the journal persistent with a {size} cap",
             look="`cat /etc/systemd/journald.conf`; there is no /var/log/journal.", concept="Storage=persistent and SystemMaxUse= in journald.conf or a drop-in; then restart journald.",
             shape="write a drop-in under journald.conf.d; systemctl restart systemd-journald", tags=["journald"])


@fault()
def j_logrotate(n):
    app = pick(_APPS, n + 4)
    log, conf = f"/var/log/{app}/{app}.log", f"/etc/logrotate.d/{app}"
    keep = pick([4, 7, 8, 14], n)
    freq = pick(["daily", "weekly"], n)

    def setup(state):
        L.mkdir(state, f"/var/log/{app}", "755")
        put(state, log, "started\n", "640")
        put(state, conf, f"{log} {{\n    monthly\n    rotate 0\n}}\n", "644")

    def body(s):
        t = read(s, conf)
        return {ln.strip() for ln in t.split("{")[-1].split("}")[0].splitlines() if ln.strip()} if log in t and "}" in t else set()

    return F(name=f"log rotation for {app}", setup=setup,
             tasks=[(f"{app}.log is rotated {freq} keeping {keep} old files", lambda s: yes(freq in body(s) and f"rotate {keep}" in body(s), f"{conf} does not say {freq} / rotate {keep}")),
                    ("Old rotations are compressed", lambda s: yes("compress" in body(s), "compression is not enabled"))],
             fix=[f"printf '{log} {{\\n    {freq}\\n    rotate {keep}\\n    compress\\n    missingok\\n}}\\n' > {conf}"],
             symptom=f"{log} is not kept: the policy is {freq} rotation, {keep} generations, compressed (config in {conf}).", objective=f"Correct the logrotate policy of {app}",
             look=f"`cat {conf}`; `logrotate -d {conf}`.", concept="Directives inside the braces control frequency, generations (rotate) and compression.",
             shape="rewrite the stanza with the frequency, rotate N and compress", keep=f"{log} is not truncated", guard=lambda s: yes(read(s, log).startswith("started"), f"{log} was emptied"),
             damage=[f"truncate -s 0 {log}"], tags=["logrotate"])


@fault()
def j_bigdebug(n):
    app = pick(_APPS, n + 6)
    big, conf = f"/var/log/{app}/debug.log", f"/etc/{app}/logging.conf"

    def setup(state):
        L.mkdir(state, f"/var/log/{app}", "755")
        put(state, big, "DEBUG x\n", "640", size=int(1.6 * GIB))
        put(state, conf, "level=DEBUG\nfile=" + big + "\n", "644")

    def size(s):
        nd = node(s, big)
        return 0 if nd is None else int(nd.get("reported_bytes") or len(nd.get("content") or ""))

    return F(name=f"runaway {app} debug log", setup=setup,
             tasks=[(f"{big} no longer uses disk space", lambda s: yes(exists(s, big) and size(s) < 1024 * 1024, f"{big} is still huge or was deleted (empty it in place)")),
                    (f"{app} logs at INFO from now on", lambda s: yes(conf_value(s, conf, "level") == "INFO", f"{conf} still says level={conf_value(s, conf, 'level')}"))],
             fix=[f"truncate -s 0 {big}", f"sed -i 's/^level=.*/level=INFO/' {conf}"], symptom=f"{big} has grown past a gigabyte because {conf} left DEBUG logging on.",
             objective=f"Reclaim the space and stop the growth of {app}'s log", look=f"`du -sh /var/log/{app}`, `cat {conf}`.",
             concept="Truncating keeps the file the process has open; also fix the cause in the configuration.", shape="truncate -s 0 file; edit level=",
             tags=["logs", "disk"])


@fault("rsyslog")
def j_rsyslog(n):
    app = pick(_APPS, n + 8)
    fac = f"local{n % 8}"
    f, dest = f"/etc/rsyslog.d/{app}.conf", f"/var/log/{app}-events.log"

    def setup(state):
        L.mkdir(state, "/etc/rsyslog.d", "755")
        put(state, f, f"# route {app} events\n#{fac}.* {dest}\n", "644")
        L.add_unit(state, "rsyslog", "[Unit]\nDescription=System Logging\n\n[Service]\nType=simple\nExecStart=/usr/sbin/rsyslogd -n\n\n[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
        put(state, "/usr/sbin/rsyslogd", "bin", "755")

    def rule(s):
        return any(ln.split() == [f"{fac}.*", dest] for ln in read(s, f).splitlines() if not ln.startswith("#"))

    return F(name=f"route {fac} messages", setup=setup,
             tasks=[(f"rsyslog writes {fac} messages to {dest}", lambda s: yes(rule(s), f"{f} has no active rule for {fac}.*")),
                    ("rsyslog is running with the rule", lambda s: yes(is_active(s, "rsyslog") and rule(s), "rsyslog is not running with the new rule"))],
             fix=[f"echo '{fac}.* {dest}' > {f}", "systemctl restart rsyslog"], symptom=f"{app} logs to facility {fac} but {dest} stays empty.",
             objective=f"Send {fac} messages to {dest} and run rsyslog", look=f"`cat {f}`, `systemctl status rsyslog`.", concept="A commented rule does nothing; rsyslog reads rules at start.",
             shape="write 'facility.* /path' and restart rsyslog", tags=["rsyslog"])


# =========================================================================== processes
@fault()
def pr_hog(n):
    bad = pick(["cryptd-x", "kworkerd-u", "xmr-helper", "stressor", "spinloop", "miner-svc"], n)

    def setup(state):
        from apps.labs.provisioner.simulation.rhel_os import SimProcess
        state.processes.append(SimProcess(2400 + n % 500, "nobody", 96.0, 1.2, f"/tmp/.cache/{bad}"))
        state.processes.append(SimProcess(1800 + n % 300, "root", 11.0, 4.0, "/usr/bin/backup-agent --daemon"))

    def running(s, what):
        return any(what in str(p.command) for p in s.processes)

    return F(name=f"stop the {bad} process", setup=setup,
             tasks=[(f"The unauthorised process {bad} is gone", lambda s: yes(not running(s, bad), f"{bad} is still consuming CPU"))],
             fix=[f"pkill -f {bad}"], symptom=f"Load is very high: an unauthorised binary from /tmp burns a CPU (name it from `ps`).", objective="Find and terminate the runaway process",
             look="`ps aux --sort=-%cpu | head`.", concept="Identify by CPU use and path; kill only that process.", shape="pkill -f name", keep="backup-agent keeps running",
             guard=lambda s: yes(running(s, "backup-agent"), "backup-agent was killed too"), damage=["pkill -f backup-agent"], tags=["processes"])


# =========================================================================== storage
def _lvm_world(state, lvs):
    """lvs = {name: (gib, mount)} in volume group vg_data on /dev/sdb, with a spare /dev/sdc."""
    l = lw_pkg.lvm(state)
    l["disks"].update({"/dev/sda": 21 * GIB, "/dev/sdb": 40 * GIB, "/dev/sdc": 30 * GIB})
    l["pvs"].update({"/dev/sda2": {"vg": "rhel", "size": 20 * GIB}, "/dev/sdb": {"vg": "vg_data", "size": 40 * GIB}})
    l["vgs"].update({"rhel": {}, "vg_data": {}})
    l["lvs"].update({"rhel/root": {"size": 17 * GIB, "mount": "/", "fstype": "xfs", "fs_size": 17 * GIB}})
    for name, (gib, mp) in lvs.items():
        l["lvs"][f"vg_data/{name}"] = {"size": gib * GIB, "mount": mp, "fstype": "xfs", "fs_size": gib * GIB}
        L.mkdir(state, mp, "755")
        L.set_fs(state, mp, f"/dev/mapper/vg_data-{name}", gib * GIB // 1024, int(gib * GIB * 0.93) // 1024, inodes=5_000_000, base_inodes=400, lv=f"vg_data/{name}")


@fault("lvm")
def d_lvextend(n):
    name = pick(["lv_orders", "lv_media", "lv_build", "lv_cache", "lv_reports"], n)
    mp = "/srv/" + name[3:]
    add, start = pick([5, 8, 10, 12], n), pick([6, 8, 10], n)

    def setup(state):
        _lvm_world(state, {name: (start, mp)})

    def lv(s):
        return lw_pkg.lvm(s)["lvs"].get(f"vg_data/{name}", {})

    want = (start + add) * GIB
    return F(name=f"grow {mp}", setup=setup,
             tasks=[(f"The logical volume {name} is at least {start + add} GiB", lambda s: yes(lv(s).get("size", 0) >= want, f"{name} is {lv(s).get('size', 0) / GIB:.0f} GiB")),
                    (f"The filesystem on {mp} has been grown to match", lambda s: yes(lv(s).get("fs_size", 0) >= want, "the filesystem is still the old size"))],
             fix=[f"lvextend -L +{add}G /dev/vg_data/{name}", f"xfs_growfs {mp}"], symptom=f"{mp} is 93% full; grow it from {start} GiB to {start + add} GiB online.",
             objective=f"Extend {name} and its XFS filesystem", look=f"`df -h {mp}`, `lvs`, `vgs`.", concept="Growing the LV does not grow the filesystem; xfs_growfs takes the mount point.",
             shape="lvextend -L +nG /dev/vg/lv; xfs_growfs /mount", keep="the root volume is untouched", guard=lambda s: yes(lw_pkg.lvm(s)["lvs"].get("rhel/root", {}).get("size") == 17 * GIB, "the root volume was resized"),
             damage=["lvextend -L +1G /dev/rhel/root"], tags=["lvm"])


@fault("lvmnew", "lvm", "fstab")
def d_newlv(n):
    name = pick(["lv_audit", "lv_scratch", "lv_pgdata", "lv_export", "lv_metrics"], n)
    mp, size = "/mnt/" + name[3:], pick([4, 6, 8, 10], n)
    dev = f"/dev/vg_data/{name}"

    def setup(state):
        _lvm_world(state, {})

    def lv(s):
        return lw_pkg.lvm(s)["lvs"].get(f"vg_data/{name}")

    def t_lv(s):
        return yes(lv(s) and abs(lv(s)["size"] - size * GIB) < GIB // 2 and lv(s).get("fstype") == "xfs", f"there is no {size} GiB XFS volume vg_data/{name}")

    def t_mnt(s):
        e = lw_fs.fs_table(s).get(mp)
        return yes(e and name in str(e.get("dev")), f"{mp} is not mounted from {name}")

    def t_fstab(s):
        for ln in read(s, "/etc/fstab").splitlines():
            t = ln.split()
            if len(t) >= 4 and not ln.startswith("#") and t[1] == mp and name in t[0] and t[2] == "xfs":
                return True, ""
        return False, f"/etc/fstab has no entry for {mp}"

    return F(name=f"new volume {mp}", setup=setup,
             tasks=[(f"A {size} GiB XFS logical volume {name} exists in vg_data", t_lv), (f"It is mounted on {mp}", t_mnt), (f"/etc/fstab mounts {mp} at boot", t_fstab)],
             fix=[f"lvcreate -L {size}G -n {name} vg_data", f"mkfs.xfs {dev}", f"mkdir -p {mp}", f"mount {dev} {mp}", f"echo '{dev} {mp} xfs defaults 0 0' >> /etc/fstab"],
             symptom=f"A new {size} GiB XFS volume called {name} is needed on {mp}, permanent, carved from volume group vg_data.",
             objective=f"Create, format and persistently mount {name}", look="`vgs`, `lsblk`, `cat /etc/fstab`.", concept="lvcreate, mkfs, mount, then an fstab line so it returns after a reboot.",
             shape="lvcreate -L nG -n name vg; mkfs.xfs dev; mount dev dir; append to fstab", keep="existing fstab entries stay",
             guard=lambda s: yes("/dev/mapper/rhel-root" in read(s, "/etc/fstab"), "the root entry in fstab was lost"), damage=["sed -i '/rhel-root/d' /etc/fstab"], tags=["lvm", "fstab"])


@fault("vgext", "lvm")
def d_vgextend(n):
    mp, name = "/var/lib/" + pick(["pgsql", "mysql", "mongo", "images"], n), "lv_db"
    need = pick([50, 55, 60], n)

    def setup(state):
        _lvm_world(state, {name: (40 - 1, mp)})

    def lv(s):
        return lw_pkg.lvm(s)["lvs"].get(f"vg_data/{name}", {})

    return F(name=f"add a disk for {mp}", setup=setup,
             tasks=[("/dev/sdc belongs to volume group vg_data", lambda s: yes(lw_pkg.lvm(s)["pvs"].get("/dev/sdc", {}).get("vg") == "vg_data", "vg_data has no free space and /dev/sdc is unused")),
                    (f"{name} is at least {need} GiB with its filesystem grown", lambda s: yes(lv(s).get("size", 0) >= need * GIB and lv(s).get("fs_size", 0) >= need * GIB, f"{mp} is still smaller than {need} GiB"))],
             fix=["pvcreate /dev/sdc", "vgextend vg_data /dev/sdc", f"lvextend -L {need}G /dev/vg_data/{name}", f"xfs_growfs {mp}"],
             symptom=f"{mp} must reach {need} GiB but volume group vg_data is full; a new disk /dev/sdc was attached.", objective=f"Add /dev/sdc to vg_data and grow {mp}",
             look="`pvs`, `vgs`, `lsblk`.", concept="pvcreate, vgextend, lvextend, then grow the filesystem.", shape="pvcreate disk; vgextend vg disk; lvextend -L nG lv; xfs_growfs mount", tags=["lvm"])


@fault("swap")
def d_swap(n):
    f, mb = pick(["/swapfile", "/var/swapfile", "/opt/swap.img"], n), pick([512, 1024, 2048], n)

    def setup(state):
        pass

    def t_on(s):
        return yes(any(a.get("path") == f for a in swaps(s)["active"]), f"{f} is not an active swap area")

    def t_fstab(s):
        return yes(any(ln.split()[:3] == [f, "none", "swap"] or ln.split()[:3] == [f, "swap", "swap"] for ln in read(s, "/etc/fstab").splitlines()), f"no fstab swap entry for {f}")

    return F(name=f"swap file {f}", setup=setup,
             tasks=[(f"{f} is active swap", t_on), (f"{f} is readable only by root (0600)", lambda s: yes(exists(s, f) and mode(s, f) == 0o600, "the swap file is missing or not mode 0600")), ("It is re-activated at boot (/etc/fstab)", t_fstab)],
             fix=[f"fallocate -l {mb}M {f}", f"chmod 600 {f}", f"mkswap {f}", f"swapon {f}", f"echo '{f} none swap defaults 0 0' >> /etc/fstab"],
             symptom=f"The host was OOM-killed; add a {mb} MiB swap file at {f}, secured and permanent.", objective=f"Add persistent swap at {f}", look="`free -h`, `swapon --show`.",
             concept="Allocate, restrict to 0600, mkswap, swapon, then add to fstab.", shape="fallocate -l nM file; chmod 600; mkswap; swapon; fstab line", tags=["swap"])


@fault("fstab")
def d_fstab(n):
    mp = pick(["/data", "/backup", "/archive", "/scratch"], n)
    uuid = f"{n % 9}a1b2c3d-4e5f-4a6b-8c7d-0e1f2a3b4c{n % 90 + 10}"
    how = n % 2

    def setup(state):
        from apps.labs.provisioner.simulation import lw_mount
        lw_mount.add_blockdev(state, "/dev/sdd1", "xfs", 10 * GIB // 1024, uuid=uuid, label="vol", files={"/index.txt": "kept\n"})
        L.mkdir(state, mp, "755")
        good = f"UUID={uuid} {mp} xfs defaults 0 0"
        badline = f"UUID={uuid[:-4]}ffff {mp} xfs defaults 0 0" if how == 0 else f"UUID={uuid} {mp} ext4 defaults 0 0"
        cur = read(state, "/etc/fstab")
        put(state, "/etc/fstab", cur + badline + "\n", "644")
        L.remember(state, "fstab_good", good)
        lw_mount.fstab_reloaded(state)

    def t_file(s):
        from apps.labs.provisioner.simulation import lw_boot
        p = [x for x in lw_boot.fstab_problems(s) if mp in x]
        lines = [ln.split() for ln in read(s, "/etc/fstab").splitlines() if not ln.startswith("#") and mp in ln.split()]
        ok_ = lines and not p and lines[-1][2] == "xfs" and (uuid in lines[-1][0] or lines[-1][0] == "/dev/sdd1")
        return yes(ok_, p[0].split("\n")[0] if p else f"the fstab entry for {mp} is wrong or missing")

    def t_mnt(s):
        e = lw_fs.fs_table(s).get(mp)
        return yes(e and e.get("dev") == "/dev/sdd1", f"{mp} is not mounted")

    old = f"UUID={uuid[:-4]}ffff" if how == 0 else f"{mp} ext4"
    new = f"UUID={uuid}" if how == 0 else f"{mp} xfs"
    return F(name=f"fstab entry for {mp}", setup=setup, tasks=[(f"/etc/fstab describes the {mp} disk correctly", t_file), (f"{mp} is mounted from the data disk", t_mnt)],
             fix=[f"sed -i 's|{old}|{new}|' /etc/fstab", f"mount {mp}"], symptom=f"{mp} is not mounted and `mount -a` fails: its fstab line has a wrong {'UUID' if how == 0 else 'filesystem type'}.",
             objective=f"Repair the fstab entry and mount {mp}", look="`mount -a`, `blkid /dev/sdd1`, `cat /etc/fstab`.", concept="Compare the fstab line with blkid; a bad mandatory entry also breaks the next boot.",
             shape="edit the line, then mount the mount point", keep="the line is not simply deleted and root stays", guard=lambda s: yes("/dev/mapper/rhel-root" in read(s, "/etc/fstab"), "the root entry in fstab was lost"),
             damage=["sed -i '/rhel-root/d' /etc/fstab"], tags=["fstab"])


@fault()
def d_inode(n):
    app = pick(_APPS, n + 3)
    d = f"/var/cache/{app}/sessions"

    def setup(state):
        L.mkdir(state, d, "755")
        lx(state)["bulk"][d] = [{"prefix": "sess_old", "count": 240000, "bytes": 64, "age_days": 40},
                                {"prefix": "sess_live", "count": 120, "bytes": 64, "age_days": 1}]

    def count(s, old):
        return sum(g.get("count", 0) for g in lx(s)["bulk"].get(d, []) if (g.get("age_days", 0) > 7) == old)

    return F(name=f"stale {app} session files", setup=setup,
             tasks=[(f"Session files older than a week are gone from {d}", lambda s: yes(count(s, True) == 0, f"{count(s, True)} stale files remain"))],
             fix=[f"find {d} -type f -mtime +7 -delete"], symptom=f"{d} holds hundreds of thousands of stale session files that exhaust inodes; files of the last week are in use.",
             objective=f"Delete only the stale files in {d}", look=f"`df -i`, `ls {d} | wc -l`.", concept="find -mtime +N -delete removes by age without expanding a huge glob.",
             shape="find dir -type f -mtime +N -delete", keep="files from the last week survive", guard=lambda s: yes(count(s, False) >= 120, "live session files were deleted"),
             damage=[f"find {d} -type f -delete"], tags=["inodes", "find"])
