"""Users/groups, sudoers, cron and SELinux/audit commands for the Linux-lab world (strict grammar)."""
from __future__ import annotations

import re
import shlex
from typing import Optional

from . import company_env
from .lw_core import (
    CmdOut, UsageErr, ap, basename, children, dirname, exists, fail, group_gid, is_dir, is_file, lx, mode_of, node, ok,
    owner_of, parse_opts, user_groups,
)
from .lw_fs import _label_of, can, new_object, remove_node

# --------------------------------------------------------------------------- users and groups
def _next_uid(state, system: bool) -> int:
    used = {u.uid for u in state.users.values()} | {g[0] for g in state.groups.values() if g}
    if system:
        uid = 999
        while uid in used:
            uid -= 1
        return uid
    uid = max(1000, state.uid_counter)
    while uid in used:
        uid += 1
    state.uid_counter = uid + 1
    return uid


def cmd_id(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("id", args, "ugGnrZ", ["user", "group", "groups", "name", "real", "context"])
    except UsageErr as e:
        return fail(e.msg, 1)
    target = operands[0] if operands else state.current_user
    uid, gid, gnames = user_groups(state, target)
    if uid is None:
        account = company_env.directory_user(getattr(state, "session_id", None), target)
        if account:
            return ok(company_env.id_output(account, args))
        return fail(f"id: ‘{target}’: no such user", 1)
    gids = [group_gid(state, g) for g in gnames]
    if o.get("u") or o.get("user"):
        return ok(target if (o.get("n") or o.get("name")) else str(uid))
    if o.get("g") or o.get("group"):
        return ok(gnames[0] if (o.get("n") or o.get("name")) else str(gid))
    if o.get("G") or o.get("groups"):
        return ok(" ".join(gnames) if (o.get("n") or o.get("name")) else " ".join(str(x) for x in gids))
    grp = ",".join(f"{gi}({gn})" for gi, gn in zip(gids, gnames))
    ctx = " context=unconfined_u:unconfined_r:unconfined_t:s0-s0:c0.c1023" if target == "root" else ""
    return ok(f"uid={uid}({target}) gid={gid}({gnames[0]}) groups={grp}{ctx}")


def cmd_groups(shell, args: list[str]) -> CmdOut:
    state = shell.state
    target = args[0] if args else state.current_user
    uid, gid, gnames = user_groups(state, target)
    if uid is None:
        return fail(f"groups: ‘{target}’: no such user", 1)
    return ok((f"{target} : " if args else "") + " ".join(gnames))


def cmd_groupadd(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("groupadd", args, "g:rfKo", ["gid=", "system", "force", "non-unique"])
    except UsageErr as e:
        return fail(e.msg.replace("Try 'groupadd --help' for more information.", "").strip(), 2)
    if len(operands) != 1:
        return fail("Usage: groupadd [options] GROUP\n\nOptions:\n  -f, --force                   exit successfully if the group already exists,\n"
                    "                                and cancel -g if the GID is already used\n  -g, --gid GID                 use GID for the new group\n"
                    "  -r, --system                  create a system account", 2)
    name = operands[0]
    if not re.fullmatch(r"[a-z_][a-z0-9_-]*\$?", name):
        return fail(f"groupadd: '{name}' is not a valid group name", 3)
    if state.current_user != "root":
        return fail("groupadd: Permission denied.\ngroupadd: cannot lock /etc/group; try again later.", 10)
    if name in state.groups:
        return CmdOut("" if o.get("f") else f"groupadd: group '{name}' already exists", 0 if o.get("f") else 9)
    gid = int(o["g"]) if o.get("g") else int(o["gid"]) if o.get("gid") else _next_uid(state, bool(o.get("r") or o.get("system")))
    state.groups[name] = [gid]
    state.sync_passwd_files()
    return ok("")


def cmd_useradd(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("useradd", args, "c:d:g:G:mMNrs:u:ke:f:p:U", ["comment=", "home-dir=", "gid=", "groups=",
                                                                              "create-home", "no-create-home", "no-user-group",
                                                                              "system", "shell=", "uid=", "user-group"])
    except UsageErr as e:
        return fail(e.msg.replace("Try 'useradd --help' for more information.", "").strip(), 2)
    if len(operands) != 1:
        return fail("Usage: useradd [options] LOGIN\n       useradd -D\n       useradd -D [options]", 2)
    name = operands[0]
    if state.current_user != "root":
        return fail("useradd: Permission denied.\nuseradd: cannot lock /etc/passwd; try again later.", 1)
    if not re.fullmatch(r"[a-z_][a-z0-9_-]*\$?", name) or len(name) > 32:
        return fail(f"useradd: invalid user name '{name}'", 3)
    if name in state.users:
        return fail(f"useradd: user '{name}' already exists", 9)
    system = bool(o.get("r") or o.get("system"))
    uid = int(o.get("u") or o.get("uid") or _next_uid(state, system))
    if any(u.uid == uid for u in state.users.values()) and not o.get("o"):
        return fail(f"useradd: UID {uid} is not unique", 4)
    shell_ = o.get("s") or o.get("shell") or ("/sbin/nologin" if system else "/bin/bash")
    gspec = o.get("g") or o.get("gid")
    if gspec:
        if gspec.isdigit():
            gname = next((g for g, v in state.groups.items() if v and v[0] == int(gspec)), None)
        else:
            gname = gspec if gspec in state.groups else None
        if gname is None:
            return fail(f"useradd: group '{gspec}' does not exist", 6)
        gid = state.groups[gname][0]
    elif o.get("N") or o.get("no-user-group"):
        gid = state.groups.get("users", [100])[0]
    else:
        gid = uid if uid not in {g[0] for g in state.groups.values() if g} else _next_uid(state, system)
        state.groups[name] = [gid]
    sup = (o.get("G") or o.get("groups") or "").split(",") if (o.get("G") or o.get("groups")) else []
    for g in sup:
        if g not in state.groups:
            return fail(f"useradd: group '{g}' does not exist", 6)
    from .rhel_os import SimUser
    home = o.get("d") or o.get("home-dir") or f"/home/{name}"
    state.users[name] = SimUser(name, uid, gid, home, shell_, o.get("c") or o.get("comment") or "")
    for g in sup:
        state.groups[g].append(uid)
    create_home = (not system and not (o.get("M"))) or bool(o.get("m") or o.get("create-home"))
    if o.get("M"):
        create_home = False
    if create_home:
        state._mkdir(home)
        state.vfs[home].update({"owner": name, "group": name, "mode": "700"})
    state.sync_passwd_files()
    if not system:
        import datetime as _dt
        from . import lw_misc
        defs = state.read_file("/etc/login.defs") or ""
        a = lw_misc.acct(state, name)
        a["changed"] = lw_misc._today()  # noqa: SLF001
        for key, field in (("PASS_MAX_DAYS", "max"), ("PASS_MIN_DAYS", "min"), ("PASS_WARN_AGE", "warn")):
            m = re.search(rf"^{key}\s+(-?\d+)", defs, re.M)
            if m:
                a[field] = int(m.group(1))
        ev = o.get("e")
        if ev and re.fullmatch(r"\d{4}-\d\d-\d\d", ev):
            a["expire"] = (_dt.date.fromisoformat(ev) - _dt.date(1970, 1, 1)).days
        if o.get("f") and str(o.get("f")).lstrip("-").isdigit():
            a["inactive"] = int(o["f"])
    return ok("")


def cmd_usermod(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("usermod", args, "aG:LUs:d:g:c:u:l:me:f:", ["append", "groups=", "lock", "unlock", "shell=", "home=",
                                                                       "gid=", "comment=", "uid=", "login=", "expiredate=", "inactive="])
    except UsageErr as e:
        return fail(e.msg.replace("Try 'usermod --help' for more information.", "").strip(), 2)
    if len(operands) != 1:
        return fail("Usage: usermod [options] LOGIN", 2)
    name = operands[0]
    if state.current_user != "root":
        return fail("usermod: Permission denied.\nusermod: cannot lock /etc/passwd; try again later.", 1)
    u = state.users.get(name)
    if u is None:
        return fail(f"usermod: user '{name}' does not exist", 6)
    gval = None
    for k, v in o["_all"]:
        if k in ("G", "groups"):
            gval = v
    if gval is not None:
        names = [g for g in gval.split(",") if g]
        for g in names:
            if g not in state.groups:
                return fail(f"usermod: group '{g}' does not exist", 6)
        if not (o.get("a") or o.get("append")):
            for g, v in state.groups.items():
                if g != name and u.uid in v[1:]:
                    v.remove(u.uid)
        for g in names:
            if u.uid not in state.groups[g][1:]:
                state.groups[g].append(u.uid)
    if o.get("s") or o.get("shell"):
        u.shell = o.get("s") or o.get("shell")
    if o.get("d") or o.get("home"):
        u.home = o.get("d") or o.get("home")
    if o.get("L") or o.get("lock"):
        u.locked = True
    if o.get("U") or o.get("unlock"):
        u.locked = False
    if o.get("c") or o.get("comment"):
        u.gecos = o.get("c") or o.get("comment")
    if o.get("e") is not None or o.get("expiredate") is not None or o.get("f") is not None or o.get("inactive") is not None:
        import datetime as _dt
        from . import lw_misc
        a = lw_misc.acct(state, name)
        ev = o.get("e") if o.get("e") is not None else o.get("expiredate")
        if ev is not None:
            if ev in ("", "-1"):
                a["expire"] = None
            elif re.fullmatch(r"\d{4}-\d\d-\d\d", ev):
                a["expire"] = (_dt.date.fromisoformat(ev) - _dt.date(1970, 1, 1)).days
            else:
                return fail(f"usermod: invalid date '{ev}'", 3)
        fv = o.get("f") if o.get("f") is not None else o.get("inactive")
        if fv is not None:
            if not re.fullmatch(r"-?\d+", str(fv)):
                return fail(f"usermod: invalid numeric argument '{fv}'", 3)
            a["inactive"] = int(fv)
    state.sync_passwd_files()
    return ok("")


def cmd_userdel(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("userdel", args, "rf", ["remove", "force"])
    except UsageErr as e:
        return fail(e.msg, 2)
    if len(operands) != 1:
        return fail("Usage: userdel [options] LOGIN", 2)
    name = operands[0]
    u = state.users.get(name)
    if u is None:
        return fail(f"userdel: user '{name}' does not exist", 6)
    if name == "root":
        return fail("userdel: user root is currently used by process 1", 8)
    del state.users[name]
    for g, v in list(state.groups.items()):
        if u.uid in v[1:]:
            v.remove(u.uid)
    if name in state.groups and state.groups[name] == [u.gid]:
        del state.groups[name]
    if o.get("r") or o.get("remove"):
        remove_node(state, u.home)
    state.sync_passwd_files()
    return ok("")


def cmd_getent(shell, args: list[str]):
    state = shell.state
    if not args:
        return fail("Usage: getent [OPTION...] database [key ...]", 1)
    db, keys = args[0], args[1:]
    if db == "passwd":
        rows = [u for u in state.users.values() if not keys or u.username in keys or str(u.uid) in keys]
        domain = [a for a in (company_env.directory_user(getattr(state, "session_id", None), k) for k in keys
                              if not any(k in (u.username, str(u.uid)) for u in rows)) if a]
        if keys and not rows and not domain:
            return CmdOut("", 2)
        lines = [f"{u.username}:x:{u.uid}:{u.gid}:{u.gecos}:{u.home}:{u.shell}" for u in sorted(rows, key=lambda x: x.uid)]
        return ok("\n".join(lines + [company_env.passwd_line(a) for a in domain]))
    if db == "group":
        rows = []
        for g, v in sorted(state.groups.items(), key=lambda kv: kv[1][0] if kv[1] else 0):
            if keys and g not in keys and str(v[0]) not in keys:
                continue
            members = ",".join(next((u.username for u in state.users.values() if u.uid == x), str(x)) for x in v[1:])
            rows.append(f"{g}:x:{v[0]}:{members}")
        if keys and not rows:
            return CmdOut("", 2)
        return ok("\n".join(rows))
    return None


# --------------------------------------------------------------------------- su / sudo / visudo
def _user_shell_ok(state, name: str) -> bool:
    u = state.users.get(name)
    return bool(u and not str(u.shell).endswith(("nologin", "/false")))


def cmd_su(shell, args: list[str]) -> CmdOut:
    state = shell.state
    login = False
    cmd = None
    target = "root"
    rest = list(args)
    i = 0
    names = []
    while i < len(rest):
        a = rest[i]
        if a in ("-", "-l", "--login"):
            login = True
        elif a in ("-c", "--command") and i + 1 < len(rest):
            cmd = rest[i + 1]
            i += 1
        elif a.startswith("-") and len(a) > 1 and a not in ("-s",):
            return fail(f"su: invalid option -- '{a.lstrip('-')[:1]}'\nTry 'su --help' for more information.", 1)
        else:
            names.append(a)
        i += 1
    if names:
        target = names[0]
    if target not in state.users:
        return fail(f"su: user {target} does not exist", 1)
    if state.current_user != "root" and not _user_shell_ok(state, target):
        return fail("This account is currently not available.", 1)
    if cmd is not None:
        prev = state.current_user
        state.current_user = target
        try:
            return _as_user(shell, target, cmd)
        finally:
            state.current_user = prev
    if not _user_shell_ok(state, target):
        return fail("This account is currently not available.", 1)
    from .shell_term import switch_user
    switch_user(state, target, login)
    return ok("")


def _as_user(shell, user: str, cmdline: str) -> CmdOut:
    state = shell.state
    prev = state.current_user
    state.current_user = user
    try:
        out = shell.run(cmdline)
        return CmdOut(out or "", getattr(state, "last_exit_code", 0))
    finally:
        state.current_user = prev


# ---- sudoers
SUDO_DEFAULT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


def sudoers_files(state) -> list[str]:
    files = ["/etc/sudoers"]
    for nm in children(state, "/etc/sudoers.d"):
        if not nm.endswith("~") and "." not in nm:
            files.append(f"/etc/sudoers.d/{nm}")
    return files


def parse_sudoers_file(state, path: str):
    """(rules, defaults, errors[(line, text)]) for one file.  Implements the user-spec grammar from sudoers(5)."""
    text = state.read_file(path)
    rules, defaults, errs, aliases = [], [], [], {"Cmnd_Alias": {}, "User_Alias": {}, "Host_Alias": {}, "Runas_Alias": {}}
    if text is None:
        return rules, defaults, errs, aliases
    logical = []
    buf, start = "", 0
    for i, raw in enumerate(text.split("\n"), 1):
        if raw.rstrip().endswith("\\"):
            buf += raw.rstrip()[:-1] + " "
            start = start or i
            continue
        logical.append((start or i, buf + raw))
        buf, start = "", 0
    for ln, raw in logical:
        line = raw.strip()
        if not line or line.startswith("#") and not line.startswith(("#include", "#includedir")):
            continue
        if line.startswith(("#include", "@include")):
            continue
        if line.startswith("Defaults"):
            if not re.fullmatch(r"Defaults([:@!>][^ ]+)?\s+.+", line):
                errs.append((ln, line))
                continue
            defaults.append(line)
            continue
        m = re.fullmatch(r"(User_Alias|Runas_Alias|Host_Alias|Cmnd_Alias)\s+([A-Z][A-Z0-9_]*)\s*=\s*(.+)", line)
        if m:
            aliases[m.group(1)][m.group(2)] = [x.strip() for x in m.group(3).split(",")]
            continue
        if line.startswith(("User_Alias", "Runas_Alias", "Host_Alias", "Cmnd_Alias")):
            errs.append((ln, line))
            continue
        m = re.fullmatch(r"(\S+(?:\s*,\s*\S+)*)\s+(\S+(?:\s*,\s*\S+)*)\s*=\s*(.+)", line)
        if not m:
            errs.append((ln, line))
            continue
        who, host, rest = m.groups()
        runas = "root"
        rm = re.match(r"\(([^)]*)\)\s*(.*)", rest)
        if rm:
            runas, rest = rm.group(1).strip() or "root", rm.group(2)
        specs = []
        bad = False
        for part in re.split(r",(?![^()]*\))", rest):
            part = part.strip()
            tags = []
            while True:
                tm = re.match(r"(NOPASSWD|PASSWD|NOEXEC|EXEC|SETENV|NOSETENV|LOG_INPUT|LOG_OUTPUT|MAIL|NOMAIL):\s*(.*)", part)
                if not tm:
                    break
                tags.append(tm.group(1))
                part = tm.group(2)
            if re.match(r"(NOPASSWD|PASSWD|NOEXEC|EXEC|SETENV)\b(?!:)\s+\S", part) or not part:
                bad = True
                break
            neg = part.startswith("!")
            cmd = part.lstrip("!").strip()
            if not (cmd == "ALL" or cmd.startswith("/") or re.fullmatch(r"[A-Z][A-Z0-9_]*", cmd) or cmd.startswith("sudoedit")):
                bad = True
                break
            specs.append({"cmd": cmd, "neg": neg, "tags": tags})
        if bad:
            errs.append((ln, line))
            continue
        rules.append({"who": [w.strip() for w in who.split(",")], "host": host, "runas": runas, "cmds": specs, "line": ln,
                      "file": path})
    return rules, defaults, errs, aliases


def load_sudoers(state):
    rules, errs, aliases = [], [], {"Cmnd_Alias": {}, "User_Alias": {}, "Host_Alias": {}, "Runas_Alias": {}}
    for f in sudoers_files(state):
        r, d, e, a = parse_sudoers_file(state, f)
        rules.extend(r)
        errs.extend((f, ln, t) for ln, t in e)
        for k, v in a.items():
            aliases[k].update(v)
    return rules, errs, aliases


def _who_matches(state, who: list[str], user: str, aliases) -> bool:
    uid, gid, gnames = user_groups(state, user)
    for w in who:
        neg = w.startswith("!")
        w2 = w.lstrip("!")
        if w2 == "ALL" or w2 == user or (w2.startswith("%") and w2[1:] in gnames):
            return not neg
        if w2 in aliases["User_Alias"]:
            if _who_matches(state, aliases["User_Alias"][w2], user, aliases):
                return not neg
    return False


def _cmd_matches(state, spec_cmd: str, argv: list[str], aliases) -> bool:
    if spec_cmd == "ALL":
        return True
    if spec_cmd in aliases["Cmnd_Alias"]:
        return any(_cmd_matches(state, c.strip().lstrip("!"), argv, aliases) for c in aliases["Cmnd_Alias"][spec_cmd])
    parts = spec_cmd.split()
    exe = parts[0]
    given = argv[0]
    if not given.startswith("/"):
        for d in SUDO_DEFAULT_PATH.split(":"):
            cand = f"{d}/{given}"
            if cand == exe or (exe.endswith("/") and cand.startswith(exe)):
                given = cand
                break
        else:
            return False
    if exe.endswith("/"):
        return given.startswith(exe)
    if "*" in exe:
        return bool(re.fullmatch(exe.replace("*", ".*"), given))
    if given != exe:
        return False
    if len(parts) == 1:
        return True
    want = parts[1:]
    if want == ["\"\""]:
        return len(argv) == 1
    if "*" in want:
        pre = want[:want.index("*")]
        return argv[1:1 + len(pre)] == pre
    return argv[1:] == want


def sudo_decision(state, user: str, argv: list[str], run_as: str = "root"):
    """(allowed, nopasswd, rule) following the LAST matching rule, as sudo does."""
    if user == "root":
        return True, True, None
    rules, errs, aliases = load_sudoers(state)
    verdict = (False, False, None)
    for r in rules:
        if not _who_matches(state, r["who"], user, aliases):
            continue
        ras = [x.strip() for x in r["runas"].split(":")[0].split(",")]
        if not any(x in ("ALL", run_as) for x in ras):
            continue
        for c in r["cmds"]:
            if _cmd_matches(state, c["cmd"], argv, aliases):
                nopw = "NOPASSWD" in c["tags"]
                verdict = (not c["neg"], nopw, r)
    return verdict


def sudoers_syntax_errors(state) -> list[tuple[str, int, str]]:
    return load_sudoers(state)[1]


def _sudo_syntax_banner(state) -> Optional[CmdOut]:
    errs = sudoers_syntax_errors(state)
    if not errs:
        return None
    f, ln, _t = errs[0]
    return fail(f"sudo: >>> {f}: syntax error near line {ln} <<<\nsudo: parse error in {f} near line {ln}\n"
                f"sudo: no valid sudoers sources found, quitting\nsudo: unable to initialize policy plugin", 1)


def cmd_sudo(shell, args: list[str]) -> CmdOut:
    state = shell.state
    user = state.current_user
    run_as = "root"
    listing = False
    list_user = None
    nonint = False
    shell_flag = None
    i = 0
    rest = list(args)
    while i < len(rest) and rest[i].startswith("-"):
        a = rest[i]
        if a == "-u" and i + 1 < len(rest):
            run_as = rest[i + 1]
            i += 2
            continue
        if a in ("-l", "--list"):
            listing = True
        elif a == "-U" and i + 1 < len(rest):
            list_user = rest[i + 1]
            i += 2
            continue
        elif a in ("-n", "--non-interactive"):
            nonint = True
        elif a in ("-i", "-s", "--login", "--shell"):
            shell_flag = a
        elif a in ("-E", "-H", "-S", "-v", "-k", "-K", "--preserve-env"):
            pass
        elif a == "--":
            i += 1
            break
        else:
            return fail(f"sudo: invalid option -- '{a.lstrip('-')[:1]}'\nusage: sudo -h | -K | -k | -V\nusage: sudo -v [-knS] [-g group] [-h host] [-p prompt] [-u user]\n"
                        f"usage: sudo -l [-knS] [-g group] [-h host] [-p prompt] [-U user] [-u user] [command]\n"
                        f"usage: sudo [-bEHknPS] [-r role] [-t type] [-C num] [-D directory] [-g group] [-h host] [-p prompt] [-R directory] [-T timeout] [-u user] [VAR=value] [-i|-s] [<command>]", 1)
        i += 1
    cmdv = rest[i:]
    banner = _sudo_syntax_banner(state)
    if banner is not None:
        return banner
    if run_as not in state.users:
        return fail(f"sudo: unknown user {run_as}\nsudo: error initializing audit plugin sudoers_audit", 1)
    if listing:
        who = list_user or user
        if who not in state.users:
            return fail(f"sudo: unknown user {who}", 1)
        if list_user and user != "root":
            return fail(f"sudo: Sorry, user {user} is not allowed to execute '/usr/bin/sudo -l -U {who}' as root on {state.hostname}.", 1)
        rules, _e, aliases = load_sudoers(state)
        mine = [r for r in rules if _who_matches(state, r["who"], who, aliases)]
        if not mine:
            return fail(f"User {who} is not allowed to run sudo on {state.hostname}.", 1)
        lines = [f"Matching Defaults entries for {who} on {state.hostname}:",
                 "    !visiblepw, always_set_home, match_group_by_gid, always_query_group_plugin, env_reset, env_keep=\"COLORS DISPLAY HOSTNAME HISTSIZE KDEDIR LS_COLORS\",",
                 "    secure_path=/sbin\\:/bin\\:/usr/sbin\\:/usr/bin", "",
                 f"User {who} may run the following commands on {state.hostname}:"]
        for r in mine:
            for c in r["cmds"]:
                tags = " ".join(t + ":" for t in c["tags"]) + (" " if c["tags"] else "")
                lines.append(f"    ({r['runas']}) {tags}{'!' if c['neg'] else ''}{c['cmd']}")
        return ok("\n".join(lines))
    if not cmdv and shell_flag:
        login = shell_flag in ("-i", "--login")
        allowed, _nopw, _rule = sudo_decision(state, user, ["/bin/bash"], run_as)
        if not allowed:
            return fail(f"Sorry, user {user} is not allowed to execute '/bin/bash' as {run_as} on {state.hostname}.", 1)
        from .shell_term import switch_user
        switch_user(state, run_as, login)
        return ok("")
    if not cmdv:
        return fail("usage: sudo -h | -K | -k | -V\nusage: sudo -v [-knS] [-g group] [-h host] [-p prompt] [-u user]", 1)
    allowed, nopw, rule = sudo_decision(state, user, cmdv, run_as)
    if not allowed:
        return fail(f"{user} is not in the sudoers file.  This incident will be reported." if not any(
            _who_matches(state, r["who"], user, load_sudoers(state)[2]) for r in load_sudoers(state)[0]) else
            f"Sorry, user {user} is not allowed to execute '{' '.join(cmdv)}' as {run_as} on {state.hostname}.", 1)
    if user != "root" and not nopw and nonint:
        return fail("sudo: a password is required", 1)
    from .shell_term import run_as as run_as_user
    out = run_as_user(shell, run_as, " ".join(shlex.quote(c) for c in cmdv))
    return CmdOut(out or "", getattr(state, "last_exit_code", 0))


def cmd_visudo(shell, args: list[str]) -> CmdOut:
    state = shell.state
    check = "-c" in args or "--check" in args or any(a.startswith("-") and "c" in a[1:] and not a.startswith("--") for a in args)
    fpath = None
    for i, a in enumerate(args):
        if a in ("-f", "--file") and i + 1 < len(args):
            fpath = args[i + 1]
        elif re.fullmatch(r"-[a-z]*f", a) and i + 1 < len(args):
            fpath = args[i + 1]
    for a in args:
        if a.startswith("-") and not a.startswith("--"):
            for c in a[1:]:
                if c not in "cfsqhVx":
                    return fail(f"visudo: invalid option -- '{c}'\nusage: visudo [-chqsV] [[-f] sudoers ]", 1)
    if state.current_user != "root":
        return fail("visudo: /etc/sudoers: Permission denied", 1)
    if not check:
        path = fpath or "/etc/sudoers"
        from .editor_mode import EditorSession
        state.editor = EditorSession(ap(state, path), state.read_file(path) or "", "vi")
        return CmdOut("__EDITOR__", 0)
    files = [ap(state, fpath)] if fpath else sudoers_files(state)
    out, bad = [], False
    for f in files:
        if state.read_file(f) is None:
            return fail(f"visudo: unable to open {f}: No such file or directory" if fpath else f"visudo: /etc/sudoers: No such file or directory", 1)
        r, d, e, a = parse_sudoers_file(state, f)
        if e:
            bad = True
            out.append(f">>> {f}: syntax error near line {e[0][0]} <<<")
            out.append(f"parse error in {f} near line {e[0][0]}")
        else:
            out.append(f"{f}: parsed OK")
        if f != "/etc/sudoers" and mode_of(state, f)[-3:] != "440":
            bad = True
            out.append(f"{f}: bad permissions, should be mode 0440")
    if bad and not fpath:
        pass
    return CmdOut("\n".join(out), 1 if bad else 0)


# --------------------------------------------------------------------------- cron
CRON_USER_SPOOL = "/var/spool/cron"
FIELD_RANGES = [(0, 59, "minute"), (0, 23, "hour"), (1, 31, "day-of-month"), (1, 12, "month"), (0, 7, "day-of-week")]


def _valid_field(tok: str, lo: int, hi: int) -> bool:
    if tok == "*":
        return True
    for part in tok.split(","):
        m = re.fullmatch(r"(\*|\d+(?:-\d+)?)(?:/(\d+))?", part)
        if not m:
            if re.fullmatch(r"[A-Za-z]{3}(-[A-Za-z]{3})?", part):
                continue
            return False
        base = m.group(1)
        if base != "*":
            for n in base.split("-"):
                if not (lo <= int(n) <= hi):
                    return False
    return True


def parse_cron_line(line: str, system: bool) -> Optional[dict]:
    """None for blank/comment/env lines; dict with `error` for a bad line."""
    s = line.strip()
    if not s or s.startswith("#"):
        return None
    if re.match(r"^[A-Za-z_][A-Za-z0-9_]*\s*=", s):
        return None
    if s.startswith("@"):
        parts = s.split(None, 2 if system else 1)
        if parts[0] not in ("@reboot", "@hourly", "@daily", "@weekly", "@monthly", "@yearly", "@annually", "@midnight"):
            return {"error": "bad command", "raw": s}
        need = 3 if system else 2
        if len(parts) < need:
            return {"error": "bad command", "raw": s}
        return {"user": parts[1] if system else None, "sched": parts[0], "cmd": parts[-1], "raw": s}
    parts = s.split(None, 6 if system else 5)
    need = 7 if system else 6
    for i, (lo, hi, nm) in enumerate(FIELD_RANGES):
        if i < len(parts) and not _valid_field(parts[i], lo, hi):
            return {"error": f"bad {nm}", "raw": s}
    if len(parts) < need:
        if len(parts) >= 6 and system:
            return {"error": "bad username", "raw": s}
        return {"error": "bad minute" if len(parts) < 5 else "bad command", "raw": s}
    return {"user": parts[5] if system else None, "sched": " ".join(parts[:5]), "cmd": parts[-1], "raw": s}


def cron_entries(state) -> list[dict]:
    """All crontab entries from /etc/crontab, /etc/cron.d/*, per-user spool; each with file/line/error info."""
    out = []
    sources = [("/etc/crontab", True)]
    for nm in children(state, "/etc/cron.d"):
        sources.append((f"/etc/cron.d/{nm}", True))
    for nm in children(state, CRON_USER_SPOOL):
        sources.append((f"{CRON_USER_SPOOL}/{nm}", False))
    for path, system in sources:
        text = state.read_file(path)
        if text is None:
            continue
        broken = None
        entries = []
        for ln, raw in enumerate(text.split("\n"), 1):
            e = parse_cron_line(raw, system)
            if e is None:
                continue
            e.update({"file": path, "line": ln, "system": system})
            e.setdefault("cmd", "")
            e.setdefault("sched", "")
            if not system:
                e["user"] = basename(path)
            if e.get("error"):
                broken = broken or e
            entries.append(e)
        if text and not text.endswith("\n") and entries:
            broken = broken or {"error": "missing newline at end of file", "line": text.count("\n") + 1}
            broken["eof"] = True
        for e in entries:
            e["file_broken"] = broken
            out.append(e)
    return out


def cron_job_runs(state, e: dict) -> tuple[bool, str]:
    """Would crond actually execute this entry successfully?"""
    if e.get("file_broken"):
        return False, "file ignored: " + e["file_broken"]["error"]
    svc = state.services.get("crond")
    if not svc or svc.active != "active":
        return False, "crond is not running"
    user = e.get("user") or "root"
    if user not in state.users:
        return False, f"unknown user {user}"
    from . import lw_misc
    pam = lw_misc.aging(state, user)["reason"]
    if pam:
        return False, "pam: " + pam
    if re.search(r"(?<!\\)%", e.get("cmd", "")):
        # cron turns an unescaped % into a newline: everything after it becomes the command's stdin
        head = re.split(r"(?<!\\)%", e["cmd"], 1)[0]
        if head.count("$(") > head.count(")") or head.count("`") % 2:
            return False, "sh: -c: line 1: unexpected EOF while looking for matching `)'"
        return False, "sh: -c: line 2: syntax error: unexpected end of file"
    cmd = e["cmd"].split()[0] if e["cmd"].split() else ""
    if cmd.startswith("/"):
        n = node(state, cmd)
        if n is None:
            return False, f"{cmd}: No such file or directory"
        if not int(mode_of(state, cmd)[-3:], 8) & 0o111:
            return False, f"{cmd}: Permission denied"
        if user != "root" and not can(state, user, cmd, "rx"):
            return False, f"{cmd}: Permission denied"
    return True, ""


def refresh_cron_log(state) -> None:
    """Rewrite /var/log/cron from the current crontabs (what crond would have logged since its last (re)start)."""
    if "/var/log/cron" not in state.vfs and not lx(state).get("cron_log"):
        return
    host = state.hostname
    lines = []
    svc = state.services.get("crond")
    lines.append(f"Oct 26 08:00:02 {host} crond[611]: (CRON) STARTUP (1.5.7)")
    lines.append(f"Oct 26 08:00:02 {host} crond[611]: (CRON) INFO (RANDOM_DELAY will be scaled with factor 31% if used.)")
    lines.append(f"Oct 26 08:00:02 {host} crond[611]: (CRON) INFO (running with inotify support)")
    seen_files = set()
    for e in cron_entries(state):
        fb = e.get("file_broken")
        if fb and e["file"] not in seen_files:
            seen_files.add(e["file"])
            if fb.get("eof"):
                lines.append(f"Oct 26 08:00:02 {host} crond[611]: ({e['file']}) ERROR (Missing newline before EOF, this crontab file will be ignored)")
            else:
                lines.append(f"Oct 26 08:00:02 {host} crond[611]: ({e['file']}) ERROR (Syntax error, this crontab file will be ignored)")
            continue
        if fb:
            continue
        ok_run, why = cron_job_runs(state, e)
        if svc and svc.active == "active":
            if ok_run:
                lines.append(f"Oct 26 14:00:01 {host} CROND[2210]: ({e.get('user') or 'root'}) CMD ({e['cmd']})")
            elif why.startswith("sh:"):
                lines.append(f"Oct 26 14:00:01 {host} CROND[2210]: ({e.get('user') or 'root'}) CMD ({e['cmd'].split(chr(37), 1)[0]})")
                lines.append(f"Oct 26 14:00:01 {host} CROND[2209]: ({e.get('user') or 'root'}) CMDOUT (/bin/{why})")
                lines.append(f"Oct 26 14:00:01 {host} CROND[2209]: ({e.get('user') or 'root'}) MAIL (mailed 63 bytes of output but got status 0x0001#012)")
            elif "Permission denied" in why or "No such file" in why:
                lines.append(f"Oct 26 14:00:01 {host} CROND[2210]: ({e.get('user') or 'root'}) CMD ({e['cmd']})")
                lines.append(f"Oct 26 14:00:01 {host} CROND[2209]: ({e.get('user') or 'root'}) CMDOUT (/bin/sh: {why})")
                lines.append(f"Oct 26 14:00:01 {host} CROND[2209]: ({e.get('user') or 'root'}) MAIL (mailed 63 bytes of output but got status 0x0001#012)")
            elif why.startswith("pam:"):
                lines.append(f"Oct 26 14:00:01 {host} crond[611]: ({e.get('user') or 'root'}) FAILED to authorize user with PAM ({why[5:].rstrip('.').replace('; please contact your system administrator', '')})")
            elif why.startswith("unknown user"):
                lines.append(f"Oct 26 08:00:02 {host} crond[611]: ({e['file']}) ERROR (getpwnam() failed for {e.get('user')}: no such user)"
                             if False else f"Oct 26 14:00:01 {host} crond[611]: ({e.get('user')}) ORPHAN (no passwd entry)")
    if svc and svc.active != "active":
        lines = lines[:1] + [f"Oct 26 13:41:07 {host} crond[611]: (CRON) INFO (Shutting down)"]
    state.write_file("/var/log/cron", "\n".join(lines) + "\n")
    state.vfs["/var/log/cron"].update({"mode": "600", "owner": "root", "group": "root"})
    for u in ("root",):
        pass


def cmd_crontab(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("crontab", args, "u:lreiV", ["help"])
    except UsageErr as e:
        return fail(e.msg.replace("Try 'crontab --help' for more information.", "").strip() +
                    "\nusage:\tcrontab [-u user] file\n\tcrontab [-u user] [ -e | -l | -r ]\n\t\t(default operation is replace, per 1003.2)\n\t-e\t(edit user's crontab)\n\t-l\t(list user's crontab)\n\t-r\t(delete user's crontab)\n\t-i\t(prompt before deleting user's crontab)", 1)
    user = o.get("u") or state.current_user
    if user not in state.users:
        return fail(f"crontab: user `{user}' unknown", 1)
    if user != state.current_user and state.current_user != "root":
        return fail(f"must be privileged to use -u", 1)
    spool = f"{CRON_USER_SPOOL}/{user}"
    if o.get("l"):
        c = state.read_file(spool)
        return ok(c.rstrip("\n")) if c is not None else fail(f"no crontab for {user}", 1)
    if o.get("r"):
        if state.read_file(spool) is None:
            return fail(f"no crontab for {user}", 1)
        remove_node(state, spool)
        return ok("")
    if o.get("e"):
        from .editor_mode import EditorSession
        state.editor = EditorSession(spool, state.read_file(spool) or "", "vi")
        return CmdOut("__EDITOR__", 0)
    if len(operands) == 1 or (not operands and getattr(shell, "_stdin", None) is not None):
        text = state.read_file(operands[0]) if operands and operands[0] != "-" else (getattr(shell, "_stdin", None) or "")
        if text is None:
            return fail(f"crontab: {operands[0]}: No such file or directory", 1)
        errs = []
        for ln, raw in enumerate(text.split("\n"), 1):
            e = parse_cron_line(raw, False)
            if e and e.get("error"):
                errs.append(f"\"{operands[0] if operands else 'stdin'}\":{ln}: {e['error']}")
        if errs:
            return fail("\n".join(errs) + "\ncrontab: errors in crontab file, can't install.\nDo you want to retry the same edit? (y/n)", 1)
        state.write_file(spool, text if text.endswith("\n") else text + "\n")
        state.vfs[spool].update({"mode": "600", "owner": user, "group": user})
        return ok("")
    return fail("usage:\tcrontab [-u user] file\n\tcrontab [-u user] [ -e | -l | -r ]", 1)


# --------------------------------------------------------------------------- SELinux / audit
BUILTIN_FCONTEXT = [
    (r"/var/www(/.*)?", "httpd_sys_content_t"), (r"/srv(/.*)?", "var_t"), (r"/etc(/.*)?", "etc_t"),
    (r"/var/log(/.*)?", "var_log_t"), (r"/var/log/audit(/.*)?", "auditd_log_t"), (r"/home/[^/]+(/.*)?", "user_home_t"),
    (r"/tmp(/.*)?", "tmp_t"), (r"/usr/(s)?bin(/.*)?", "bin_t"), (r"/opt(/.*)?", "usr_t"), (r"/var/spool(/.*)?", "var_spool_t"),
    (r"/usr/local/(s)?bin(/.*)?", "bin_t"), (r"/var/lib(/.*)?", "var_lib_t"), (r"/data(/.*)?", "default_t"),
    (r"/etc/sudoers(\.d(/.*)?)?", "etc_t"), (r"/home/[^/]+/\.ssh(/.*)?", "ssh_home_t"), (r"/root/\.ssh(/.*)?", "ssh_home_t"),
]
PORT_TYPES = {"http_port_t": [80, 81, 443, 488, 8008, 8009, 8443, 9000], "ssh_port_t": [22], "postgresql_port_t": [5432, 9898],
              "mysqld_port_t": [1186, 3306, 63132], "smtp_port_t": [25, 465, 587], "dns_port_t": [53, 853],
              "squid_port_t": [3128, 3401, 4827], "unreserved_port_t": [], "http_cache_port_t": [8080, 8118, 8123, 10001],
              "jboss_management_port_t": [4712, 4447, 7600, 9123, 9990, 9999], "redis_port_t": [6379, 16379, 26379]}
FCONTEXT_TYPES = {"httpd_sys_content_t", "httpd_sys_rw_content_t", "httpd_log_t", "var_t", "default_t", "var_log_t", "etc_t",
                  "user_home_t", "tmp_t", "bin_t", "usr_t", "var_lib_t", "var_spool_t", "httpd_sys_script_exec_t",
                  "httpd_config_t", "samba_share_t", "public_content_t", "public_content_rw_t", "container_file_t",
                  "unlabeled_t", "admin_home_t", "ssh_home_t", "mysqld_db_t", "postgresql_db_t", "cron_spool_t", "auditd_log_t"}
BOOLEANS = {"httpd_can_network_connect": "off", "httpd_can_network_connect_db": "off", "httpd_unified": "off", "httpd_enable_homedirs": "off",
            "httpd_can_sendmail": "off", "httpd_read_user_content": "off", "allow_httpd_anon_write": "off",
            "httpd_execmem": "off", "httpd_use_nfs": "off", "httpd_use_cifs": "off", "samba_enable_home_dirs": "off",
            "ssh_sysadm_login": "off", "container_manage_cgroup": "off"}


def se(state) -> dict:
    d = lx(state).setdefault("se", {})
    d.setdefault("fcontext", [])
    d.setdefault("ports", {})
    d.setdefault("bools", {k: {"runtime": v, "persistent": v} for k, v in BOOLEANS.items()})
    return d


def policy_type(state, path: str) -> str:
    best, best_len = None, -1
    for rule in se(state)["fcontext"]:
        try:
            if re.fullmatch(rule["expr"], path) and len(rule["expr"]) > best_len:
                best, best_len = rule["type"], len(rule["expr"])
        except re.error:
            continue
    if best:
        return best
    best, best_len = "default_t", -1
    for expr, typ in BUILTIN_FCONTEXT:
        if re.fullmatch(expr, path) and len(expr) > best_len:
            best, best_len = typ, len(expr)
    return best


def actual_type(state, path: str) -> str:
    n = node(state, path)
    if n and n.get("selinux_type"):
        return n["selinux_type"]
    return policy_type(state, path)


def label_ports(state) -> dict[int, str]:
    out: dict[int, str] = {}
    for t, ports in PORT_TYPES.items():
        for p in ports:
            out[p] = t
    for t, ports in se(state)["ports"].items():
        for p in ports:
            out[p] = t
    return out


def port_type(state, port: int) -> str:
    return label_ports(state).get(port, "unreserved_port_t")


def append_avc(state, line: str) -> None:
    path = "/var/log/audit/audit.log"
    cur = state.read_file(path) or ""
    if line in cur:
        return
    state.write_file(path, cur + line + "\n")
    state.vfs[path].update({"mode": "600", "owner": "root", "group": "root"})


def avc_record(state, perm: str, comm: str, pid: int, kind: str, name: str, scon: str, tcon: str, tclass: str,
               serial: int = 1245) -> str:
    perm_mode = 0 if state.selinux_mode == "Enforcing" else 1
    base = f"type=AVC msg=audit(1792000971.{100 + serial % 800}:{serial}): avc:  denied  {{ {perm} }} for  pid={pid} comm=\"{comm}\" "
    base += f"{kind}=\"{name}\" " if kind in ("name", "path") else f"{kind}={name} "
    base += f"scontext={scon} tcontext={tcon} tclass={tclass} permissive={perm_mode}"
    return base


def _ctx(user_u: str, typ: str) -> str:
    return f"{user_u}:object_r:{typ}:s0"


def _target_paths(state, p: str, recursive: bool) -> list[str]:
    out = [p]
    if recursive and is_dir(state, p):
        pre = p.rstrip("/") + "/"
        out.extend(sorted(k for k in state.vfs if k.startswith(pre)))
    return out


def cmd_restorecon(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("restorecon", args, "RrvnFi", ["recursive", "verbose", "force"])
    except UsageErr as e:
        return fail(e.msg.replace("Try 'restorecon --help' for more information.", "").strip() +
                    "\nusage:  restorecon [-iIDFmnprRv0] [-e excludedir] pathname...", 1)
    if not operands:
        return fail("usage:  restorecon [-iIDFmnprRv0] [-e excludedir] pathname...", 1)
    if state.selinux_mode == "Disabled":
        return fail("restorecon: SELinux is disabled", 1)
    out, errs = [], []
    for t in operands:
        p = ap(state, t)
        if not exists(state, p):
            errs.append(f"restorecon: lstat({t}) failed: No such file or directory")
            continue
        for q in _target_paths(state, p, bool(o.get("R") or o.get("r") or o.get("recursive"))):
            n = state.vfs.get(q)
            if not isinstance(n, dict):
                n = {"type": "dir", "entries": {}}
                state.vfs[q] = n
            cur, want = actual_type(state, q), policy_type(state, q)
            if cur != want:
                if not o.get("n"):
                    n["selinux_type"] = want
                if o.get("v") or o.get("verbose") or o.get("n"):
                    out.append(f"{'Would relabel' if o.get('n') else 'Relabeled'} {q} from unconfined_u:object_r:{cur}:s0 to "
                               f"unconfined_u:object_r:{want}:s0")
    return CmdOut("\n".join(out + errs), 1 if errs else 0)


def cmd_chcon(shell, args: list[str]) -> CmdOut:
    state = shell.state
    try:
        o, operands = parse_opts("chcon", args, "t:u:r:l:Rvh", ["type=", "user=", "role=", "range=", "recursive", "reference=",
                                                              "verbose"])
    except UsageErr as e:
        return fail(e.msg, 1)
    typ = o.get("t") or o.get("type")
    ref = o.get("reference")
    if ref:
        rp = ap(state, ref)
        if not exists(state, rp):
            return fail(f"chcon: failed to get security context of '{ref}': No such file or directory", 1)
        typ = actual_type(state, rp)
        files = operands
    elif typ:
        files = operands
    else:
        if len(operands) < 2:
            return fail("chcon: missing operand after ‘" + (operands[0] if operands else "") + "’\nTry 'chcon --help' for more information." if operands
                        else "chcon: missing operand\nTry 'chcon --help' for more information.", 1)
        ctx, files = operands[0], operands[1:]
        parts = ctx.split(":")
        if len(parts) < 3:
            return fail(f"chcon: invalid context: ‘{ctx}’: Invalid argument", 1)
        typ = parts[2]
    if not files:
        return fail("chcon: missing operand after ‘%s’\nTry 'chcon --help' for more information." % (typ or ""), 1)
    errs = []
    for f in files:
        p = ap(state, f)
        if not exists(state, p):
            errs.append(f"chcon: cannot access '{f}': No such file or directory")
            continue
        for q in _target_paths(state, p, bool(o.get("R") or o.get("recursive"))):
            n = state.vfs.get(q)
            if not isinstance(n, dict):
                n = {"type": "dir", "entries": {}}
                state.vfs[q] = n
            n["selinux_type"] = typ
    return CmdOut("\n".join(errs), 1 if errs else 0)


def cmd_semanage(shell, args: list[str]) -> CmdOut:
    state = shell.state
    if state.current_user != "root":
        return fail("ValueError: You must be root to run semanage.", 1)
    if not args:
        return fail("usage: semanage [-h] {import,export,login,user,port,ibpkey,ibendport,interface,module,node,fcontext,boolean,permissive,dontaudit} ...", 2)
    obj, rest = args[0], args[1:]
    s = se(state)
    if obj == "fcontext":
        try:
            o, operands = parse_opts("semanage fcontext", rest, "adlmCt:f:e:s:r:", ["add", "delete", "list", "modify", "locallist",
                                                                                   "type=", "ftype=", "equal=", "noheading", "noreload"])
        except UsageErr as e:
            return fail("usage: semanage fcontext [-h] [-n] [-N] [-S STORE] [ --add ( -t TYPE -f FTYPE -r RANGE -s SEUSER | -e EQUAL ) FILE_SPEC ) | --delete ( -t TYPE -f FTYPE | -e EQUAL ) FILE_SPEC ) | --deleteall  | --extract  | --list [-C] | --modify ( -t TYPE -f FTYPE -r RANGE -s SEUSER | -e EQUAL ) FILE_SPEC ) ]\n"
                        "semanage fcontext: error: " + e.msg.split("\n")[0].replace("semanage fcontext: ", ""), 2)
        if o.get("l") or o.get("list"):
            if o.get("C") or o.get("locallist"):
                rows = s["fcontext"]
            else:
                rows = [{"expr": e, "type": t} for e, t in BUILTIN_FCONTEXT] + s["fcontext"]
            head = "SELinux fcontext                                   type               Context\n"
            return ok(head + "\n".join(f"{r['expr']:<50} all files          system_u:object_r:{r['type']}:s0" for r in rows))
        typ = o.get("t") or o.get("type")
        if not operands:
            return fail("ValueError: Requires 2 or more arguments" if not (o.get("a") or o.get("add")) else
                        "semanage fcontext: error: the following arguments are required: file_spec", 2)
        expr = operands[0]
        if o.get("a") or o.get("add") or o.get("m") or o.get("modify"):
            if not typ:
                return fail("ValueError: SELinux Type is required for adding an SELinux file context\nsemanage fcontext: error: -t TYPE is required"
                            if False else "ValueError: Requires setype", 1)
            if typ not in FCONTEXT_TYPES and not typ.endswith("_t"):
                return fail(f"ValueError: Type {typ} is invalid, must be a file or device type", 1)
            if typ.endswith("_t") and typ not in FCONTEXT_TYPES:
                return fail(f"ValueError: Type {typ} is invalid, must be a file or device type", 1)
            try:
                re.compile(expr)
            except re.error:
                return fail(f"ValueError: Invalid regular expression {expr}", 1)
            existing = next((r for r in s["fcontext"] if r["expr"] == expr), None)
            if existing and (o.get("a") or o.get("add")):
                return fail(f"ValueError: File context for {expr} already defined, use modify", 1)
            if existing:
                existing["type"] = typ
            else:
                s["fcontext"].append({"expr": expr, "type": typ})
            return ok("")
        if o.get("d") or o.get("delete"):
            before = len(s["fcontext"])
            s["fcontext"] = [r for r in s["fcontext"] if r["expr"] != expr]
            if len(s["fcontext"]) == before:
                return fail(f"ValueError: File context for {expr} is not defined", 1)
            return ok("")
        return fail("usage: semanage fcontext [-h] ...", 2)
    if obj == "port":
        try:
            o, operands = parse_opts("semanage port", rest, "adlmCt:p:", ["add", "delete", "list", "modify", "locallist", "type=",
                                                                          "proto=", "noheading"])
        except UsageErr as e:
            return fail("usage: semanage port [-h] [-n] [-N] [-S STORE] ( --add -t TYPE -p PROTOCOL port_range | --delete -p PROTOCOL port_range | --list [-C] | --modify -t TYPE -p PROTOCOL port_range )\n"
                        "semanage port: error: " + e.msg.split("\n")[0].replace("semanage port: ", ""), 2)
        if o.get("l") or o.get("list"):
            lines = ["SELinux Port Type              Proto    Port Number", ""]
            for t, ports in PORT_TYPES.items():
                extra = s["ports"].get(t, [])
                allp = ports + [x for x in extra if x not in ports]
                if allp:
                    lines.append(f"{t:<30} tcp      {', '.join(str(x) for x in allp)}")
            for t, ports in s["ports"].items():
                if t not in PORT_TYPES:
                    lines.append(f"{t:<30} tcp      {', '.join(str(x) for x in ports)}")
            if o.get("C") or o.get("locallist"):
                lines = ["SELinux Port Type              Proto    Port Number", ""] + [
                    f"{t:<30} tcp      {', '.join(str(x) for x in ports)}" for t, ports in s["ports"].items() if ports]
            return ok("\n".join(lines))
        typ = o.get("t") or o.get("type")
        proto = o.get("p") or o.get("proto")
        if not operands:
            return fail("semanage port: error: the following arguments are required: port_range", 2)
        if (o.get("a") or o.get("add") or o.get("m") or o.get("modify") or o.get("d") or o.get("delete")) and not proto:
            return fail("ValueError: Requires protocol", 1)
        if proto and proto not in ("tcp", "udp"):
            return fail(f"ValueError: Protocol {proto} is not valid", 1)
        if not re.fullmatch(r"\d+(-\d+)?", operands[0]):
            return fail(f"ValueError: Invalid port {operands[0]}", 1)
        port = int(operands[0].split("-")[0])
        if o.get("a") or o.get("add"):
            if not typ:
                return fail("ValueError: Requires setype", 1)
            if typ not in PORT_TYPES:
                return fail(f"ValueError: Type {typ} is invalid, must be a port type", 1)
            if port in label_ports(state) and port_type(state, port) != "unreserved_port_t":
                return fail(f"ValueError: Port {proto}/{port} already defined", 1)
            s["ports"].setdefault(typ, []).append(port)
            return ok("")
        if o.get("m") or o.get("modify"):
            if typ not in PORT_TYPES:
                return fail(f"ValueError: Type {typ} is invalid, must be a port type", 1)
            for lst in s["ports"].values():
                if port in lst:
                    lst.remove(port)
            if port in label_ports(state) and port not in sum(s["ports"].values(), []) and port in sum(PORT_TYPES.values(), []):
                return fail(f"ValueError: Port {proto}/{port} is defined in policy, cannot be modified", 1)
            s["ports"].setdefault(typ, []).append(port)
            return ok("")
        if o.get("d") or o.get("delete"):
            for lst in s["ports"].values():
                if port in lst:
                    lst.remove(port)
                    return ok("")
            if port in sum(PORT_TYPES.values(), []):
                return fail(f"ValueError: Port {proto}/{port} is defined in policy, cannot be deleted", 1)
            return fail(f"ValueError: Port {proto}/{port} is not defined", 1)
        return fail("usage: semanage port [-h] ...", 2)
    if obj == "boolean":
        return cmd_getsebool(shell, ["-a"]) if "-l" in rest or "--list" in rest else fail(
            "semanage boolean: only --list is modelled; use setsebool -P NAME on|off", 1)
    return fail(f"semanage {obj}: this object is not modelled by the lab terminal (modelled: fcontext, port, boolean)", 1)


def cmd_getsebool(shell, args: list[str]) -> CmdOut:
    s = se(shell.state)
    names = [a for a in args if not a.startswith("-")]
    if "-a" in args or not names:
        if not names and "-a" not in args:
            return fail("Usage:  getsebool -a or getsebool boolean...", 1)
        names = sorted(s["bools"])
    out = []
    for n in names:
        if n not in s["bools"]:
            return fail(f"Error getting active value for {n}\n: Invalid boolean", 255)
        out.append(f"{n} --> {s['bools'][n]['runtime']}")
    return ok("\n".join(out))


def cmd_setsebool(shell, args: list[str]) -> CmdOut:
    state = shell.state
    s = se(state)
    persistent = "-P" in args
    rest = [a for a in args if a != "-P"]
    if len(rest) != 2:
        return fail("Usage:  setsebool [ -NP ] boolean value | bool1=val1 bool2=val2...", 1)
    name, val = rest
    val = {"1": "on", "0": "off", "true": "on", "false": "off", "on": "on", "off": "off"}.get(val.lower())
    if name not in s["bools"]:
        return fail(f"Could not change active booleans: Invalid boolean", 255)
    if val is None:
        return fail("Boolean values must be: on/off, 1/0, true/false", 1)
    s["bools"][name]["runtime"] = val
    if persistent:
        s["bools"][name]["persistent"] = val
    return ok("")


def cmd_matchpathcon(shell, args: list[str]) -> CmdOut:
    state = shell.state
    outs = []
    for a in [x for x in args if not x.startswith("-")]:
        outs.append(f"{ap(state, a)}\tsystem_u:object_r:{policy_type(state, ap(state, a))}:s0")
    return ok("\n".join(outs)) if outs else fail("usage:  matchpathcon [-V] [-N] [-n] [-f file_contexts_file] [-p prefix] [-P policy_root_path] filepath...", 1)


def cmd_ausearch(shell, args: list[str]) -> CmdOut:
    state = shell.state
    mtypes: list[str] = []
    ts = None
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-m", "--message") and i + 1 < len(args):
            mtypes = [x.upper() for x in args[i + 1].split(",")]
            i += 2
            continue
        if a in ("-ts", "--start") and i + 1 < len(args):
            ts = args[i + 1]
            i += 2
            continue
        if a in ("-c", "--comm", "-x", "--exe", "-i", "--interpret", "-sv", "--success", "-te", "--end", "-p", "--pid", "-ua",
                 "-ui", "-k", "--key", "-f", "--file", "-su", "-tm"):
            if a in ("-i", "--interpret"):
                i += 1
            else:
                i += 2 if i + 1 < len(args) else 1
            continue
        return fail(f"Argument error: {a}" if a.startswith("-") else f"Argument error: {a}\nUsage: ausearch [options]", 1)
    if state.current_user != "root":
        return fail("You must be root to run ausearch" if False else "Error opening config file (Permission denied)\nNOTE - using built-in logs: /var/log/audit/audit.log\nError opening /var/log/audit/audit.log (Permission denied)", 1)
    text = state.read_file("/var/log/audit/audit.log")
    if text is None:
        return fail("<no matches>", 1)
    recs = [ln for ln in text.splitlines() if ln.startswith("type=")]
    if mtypes:
        want = set(mtypes)
        if "AVC" in want or "USER_AVC" in want:
            recs = [r for r in recs if r.startswith(("type=AVC", "type=USER_AVC"))]
        else:
            recs = [r for r in recs if r.split()[0].split("=")[1] in want]
    if not recs:
        return fail("<no matches>", 1)
    out = []
    for r in recs:
        out.append("----\ntime->Mon Oct 26 14:02:51 2026\n" + r)
    return ok("\n".join(out))


def cmd_audit2why(shell, args: list[str]) -> CmdOut:
    state = shell.state
    data = getattr(shell, "_stdin", None)
    if data is None:
        if "-a" in args:
            data = state.read_file("/var/log/audit/audit.log") or ""
        else:
            return fail("audit2why: reads AVC records from stdin or use -a", 1)
    outs = []
    for line in data.splitlines():
        if "avc:  denied" not in line and "avc: denied" not in line:
            continue
        m_t = re.search(r"tclass=(\S+)", line)
        m_p = re.search(r"\{ ([^}]+) \}", line)
        m_tc = re.search(r"tcontext=\S+:object_r:([^:]+):", line)
        tclass = m_t.group(1) if m_t else "file"
        tcon = m_tc.group(1) if m_tc else ""
        outs.append(line + "\n")
        if tclass == "tcp_socket" and "name_bind" in (m_p.group(1) if m_p else ""):
            outs.append("\tWas caused by:\n\t\tMissing type enforcement (TE) allow rule.\n\n"
                        "\t\tYou can use audit2allow to generate a loadable module to allow this access.\n")
        elif tclass == "tcp_socket" and "name_connect" in (m_p.group(1) if m_p else "") and "httpd_t" in line:
            boolean, desc = {"postgresql_port_t": ("httpd_can_network_connect_db", "Allow HTTPD scripts and modules to connect to databases over the network."),
                             "mysqld_port_t": ("httpd_can_network_connect_db", "Allow HTTPD scripts and modules to connect to databases over the network."),
                             "smtp_port_t": ("httpd_can_sendmail", "Allow http daemon to send mail.")}.get(
                tcon, ("httpd_can_network_connect", "Allow HTTPD scripts and modules to connect to the network using TCP."))
            outs.append(f"\tWas caused by:\n\tThe boolean {boolean} was set incorrectly. \n\tDescription:\n\t{desc}\n\n"
                        f"\tAllow access by executing:\n\t# setsebool -P {boolean} 1\n")
        elif "httpd_can_network_connect" in line:
            outs.append("\tWas caused by:\n\tThe boolean httpd_can_network_connect was set incorrectly. \n\tDescription:\n"
                        "\tAllow HTTPD scripts and modules to connect to the network using TCP.\n\n"
                        "\tAllow access by executing:\n\t# setsebool -P httpd_can_network_connect 1\n")
        else:
            outs.append("\tWas caused by:\n\t\tMissing type enforcement (TE) allow rule.\n\n"
                        "\t\tYou can use audit2allow to generate a loadable module to allow this access.\n")
        del tcon
    if not outs:
        return CmdOut("", 0)
    return ok("\n".join(outs).rstrip("\n"))


def cmd_audit2allow(shell, args: list[str]) -> CmdOut:
    return fail("audit2allow: generating and loading local policy modules (audit2allow -M / semodule -i) is not modelled in this lab; "
                "fix the label (semanage fcontext + restorecon), the port label (semanage port) or a boolean (setsebool -P) instead", 1)


def cmd_semodule(shell, args: list[str]) -> CmdOut:
    return fail("semodule: loading policy modules is not modelled in this lab terminal", 1)
