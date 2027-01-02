"""Files, users and a small shell for the Linux hosts of the AI datacenter hall.

Everything lives in dictionaries on the hall device (``dev["osfs"]``): nothing is read from, written to or executed
on the computer running the app. The session's ``host`` string carries who is logged in and where, as
``<device>(<user>:<cwd>[:<user that exit returns to>])``; plain ``<device>`` means root in /root. Commands this module does not know go to
the hardware and service commands of ``datacenter_ai_shell``.
"""
from __future__ import annotations

import fnmatch
import re

from apps.vmware_sim import datacenter_ai_hall as hw
from apps.vmware_sim import gpu_shell

MAX_FILE = 16000
MAX_FILES = 60
MAX_DIRS = 60
MAX_USERS = 20
MAX_OUTPUT = 40000
EDITORS = ("vi", "vim", "view", "nano")
FAILED = ("bash:", "E:", "dpkg-query:", "Usage", "modprobe: FATAL", "Cannot", "RTNETLINK", "Error", "Unit ", "Job for", "Smartctl open")
_NAME = re.compile(r"[a-z_][a-z0-9_-]{0,31}")
_PART = re.compile(r"[\w.\-+@]{1,64}")
_GENERATED = ("/etc/passwd", "/etc/group", "/etc/shadow", "/etc/os-release", "/proc/meminfo")

HELP = ("Files and users: pwd, cd, ls [-la], cat, head, tail, grep, wc, sort, uniq, find, stat, mkdir [-p], rmdir,\n"
        "touch, rm [-r], cp [-r], mv, chmod, chown, echo, tee [-a], sed [-i] 's/old/new/[g]', vi|vim|nano <file>,\n"
        "useradd [-m -s -G], userdel [-r], usermod [-aG -s -L -U], passwd, chpasswd, groupadd, groupdel, gpasswd -a|-d,\n"
        "id, groups, getent passwd|group, su - <user>, sudo. Pipes, > >> ; && || work. Text is matched literally\n"
        "(^ and $ anchor). File contents are stored but do not drive the model, except /etc/hostname.")


class Refused(Exception):
    """A command that fails: the message is what the shell prints."""


# ── state ────────────────────────────────────────────────────────────────────

def _file(content: str, mode: str = "0644", owner: str = "root:root") -> dict:
    return {"c": content, "m": mode, "o": owner}


def fs_of(dev: dict) -> dict:
    """The host's disk and account database, seeded on first use."""
    if "osfs" not in dev:
        dirs = {d: {"m": "0755", "o": "root:root"} for d in
                ("/", "/etc", "/etc/ssh", "/etc/netplan", "/home", "/opt", "/srv", "/var", "/var/log", "/var/tmp", "/proc")}
        dirs["/root"] = {"m": "0700", "o": "root:root"}
        dirs["/tmp"] = dirs["/var/tmp"] = {"m": "1777", "o": "root:root"}
        address = dev.get("os_ip", "")
        dev["osfs"] = {
            "dirs": dirs,
            "files": {
                "/etc/hosts": _file(f"127.0.0.1 localhost\n{address} {dev['id']}\n"),
                "/etc/ssh/sshd_config": _file("Port 22\nPermitRootLogin yes\nPasswordAuthentication yes\n"),
                "/etc/netplan/01-netcfg.yaml": _file("network:\n  version: 2\n  ethernets:\n    eno1:\n"
                                                     f"      addresses: [{address}/24]\n"),
            },
            "users": {"root": {"uid": 0, "home": "/root", "shell": "/bin/bash", "password": True, "locked": False}},
            "groups": {"root": {"gid": 0, "members": []}, "sudo": {"gid": 27, "members": []}},
        }
    return dev["osfs"]


def _generated(dev: dict, path: str) -> str | None:
    fs = fs_of(dev)
    if path == "/etc/passwd":
        return "".join(f"{n}:x:{u['uid']}:{fs['groups'].get(n, {}).get('gid', u['uid'])}::{u['home']}:{u['shell']}\n"
                       for n, u in fs["users"].items())
    if path == "/etc/group":
        return "".join(f"{n}:x:{g['gid']}:{','.join(g['members'])}\n" for n, g in fs["groups"].items())
    if path == "/etc/shadow":
        return "".join(f"{n}:{'!' if u['locked'] or not u['password'] else '$6$set'}:20446:0:99999:7:::\n"
                       for n, u in fs["users"].items())
    if path == "/etc/os-release":
        return ('PRETTY_NAME="Ubuntu 22.04.4 LTS"\nNAME="Ubuntu"\nVERSION_ID="22.04"\n'
                'VERSION="22.04.4 LTS (Jammy Jellyfish)"\nID=ubuntu\n')
    if path == "/proc/meminfo":
        total = 64 * hw.good(dev, "dimm") * 1024 * 1024
        return (f"MemTotal:       {total:>12} kB\nMemFree:        {total - 43000000:>12} kB\n"
                f"MemAvailable:   {total - 30000000:>12} kB\n")
    if path == "/etc/hostname":
        return dev["hostname"] + "\n"
    return None


def put_package_file(dev: dict, path: str, content: str, mode: str, append: bool = False) -> None:
    """A file a package ships (or a package log), with the directories above it."""
    fs = fs_of(dev)
    above = ""
    for part in path.split("/")[1:-1]:
        above += "/" + part
        fs["dirs"].setdefault(above, {"m": "0755", "o": "root:root", "pkg": True})
    node = fs["files"].get(path)
    if node is None:
        fs["files"][path] = {**_file(content[-MAX_FILE:], "0" + mode[-3:]), "pkg": True}
    elif append:
        node["c"] = (node["c"] + content)[-MAX_FILE:]


# ── paths and permissions ────────────────────────────────────────────────────

def _norm(S: dict, path: str) -> str:
    if path == "~" or path.startswith("~/"):
        path = fs_of(S["dev"])["users"][S["user"]]["home"] + path[1:]
    if not path.startswith("/"):
        path = S["cwd"].rstrip("/") + "/" + path
    out: list[str] = []
    for part in path.split("/"):
        if part == "..":
            out = out[:-1]
        elif part not in ("", "."):
            out.append(part)
    return "/" + "/".join(out)


def _parent(path: str) -> str:
    return path.rsplit("/", 1)[0] or "/"


def _node(S: dict, path: str) -> tuple[dict | None, bool]:
    """(metadata, is a directory)."""
    fs = fs_of(S["dev"])
    if path in fs["dirs"]:
        return fs["dirs"][path], True
    if path in fs["files"]:
        return fs["files"][path], False
    if path in _GENERATED or path == "/etc/hostname":
        meta = {"/etc/shadow": ("0640", "root:shadow")}.get(path, ("0644", "root:root"))
        return _file(_generated(S["dev"], path), *meta), False
    return None, False


def _allowed(S: dict, path: str, bit: int) -> bool:
    """Unix permission check (4 read, 2 write, 1 enter) of the path itself; every directory above must be enterable."""
    user = S["user"]
    if user == "root":
        return True
    fs = fs_of(S["dev"])
    mine = {user} | {g for g, info in fs["groups"].items() if user in info["members"]}

    def can(meta: dict, want: int) -> bool:
        owner, group = meta["o"].split(":")
        shift = 6 if owner == user else 3 if group in mine else 0
        return bool((int(meta["m"], 8) >> shift) & want)

    above = _parent(path)
    while True:
        meta = fs["dirs"].get(above)
        if meta and not can(meta, 1):
            return False
        if above == "/":
            break
        above = _parent(above)
    meta, _ = _node(S, path)
    return meta is None or can(meta, bit)


def read(S: dict, name: str, cmd: str = "cat") -> str:
    path = _norm(S, name)
    meta, is_dir = _node(S, path)
    if meta is None:
        raise Refused(f"{cmd}: {name}: No such file or directory")
    if is_dir:
        raise Refused(f"{cmd}: {name}: Is a directory")
    if not _allowed(S, path, 4):
        raise Refused(f"{cmd}: {name}: Permission denied")
    return meta["c"]


def check_writable(S: dict, name: str) -> str:
    """The normalised path if this user may write a file there."""
    path = _norm(S, name)
    fs = fs_of(S["dev"])
    meta, is_dir = _node(S, path)
    if is_dir:
        raise Refused(f"bash: {name}: Is a directory")
    if path in _GENERATED or path.startswith("/proc/"):
        raise Refused(f"bash: {name}: this file is generated by the system: use the user, group or host commands")
    if path == "/etc/hostname":
        if S["user"] != "root":
            raise Refused(f"bash: {name}: Permission denied")
        return path
    if meta is None and _parent(path) not in fs["dirs"]:
        raise Refused(f"bash: {name}: No such file or directory")
    if not _allowed(S, path, 2) or (meta is None and not _allowed(S, _parent(path), 2)):
        raise Refused(f"bash: {name}: Permission denied")
    if meta is None and not _PART.fullmatch(path.rsplit("/", 1)[1]):
        raise Refused(f"bash: {name}: Invalid file name")
    return path


def write(S: dict, name: str, text: str, append: bool = False) -> None:
    path = check_writable(S, name)
    fs = fs_of(S["dev"])
    if path == "/etc/hostname":
        host = text.strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,39}", host):
            raise Refused(f"bash: {name}: not a valid hostname")
        S["dev"]["hostname"] = host
        return
    node = fs["files"].get(path)
    content = (node["c"] if append and node else "") + text
    own = sum(not f.get("pkg") for f in fs["files"].values())  # what packages ship does not use the learner's room
    if len(content) > MAX_FILE or (node is None and own >= MAX_FILES):
        raise Refused("bash: write error: No space left on device")
    if node is None:
        fs["files"][path] = _file(content, "0644", f"{S['user']}:{S['user']}")
    else:
        node["c"] = content


def _mkdir(S: dict, path: str, owner: str) -> None:
    fs = fs_of(S["dev"])
    if sum(not d.get("pkg") for d in fs["dirs"].values()) >= MAX_DIRS:
        raise Refused("mkdir: cannot create directory: No space left on device")
    fs["dirs"][path] = {"m": "0755", "o": f"{owner}:{owner}"}


def _children(S: dict, path: str) -> list[str]:
    fs = fs_of(S["dev"])
    everything = [*fs["dirs"], *fs["files"], *_GENERATED, "/etc/hostname"]
    return sorted({p for p in everything if p != path and _parent(p) == path})


def _under(S: dict, path: str) -> list[str]:
    fs = fs_of(S["dev"])
    pre = path.rstrip("/") + "/"
    return sorted(p for p in [*fs["dirs"], *fs["files"]] if p == path or p.startswith(pre))


def _glob(S: dict, args: list[str]) -> list[str]:
    out = []
    for a in args:
        if ("*" in a or "?" in a) and not a.startswith("-"):
            pattern = _norm(S, a)
            hits = [p for p in _children(S, _parent(pattern)) if fnmatch.fnmatchcase(p, pattern)]
            out += hits or [a]
        else:
            out.append(a)
    return out


# ── commands ─────────────────────────────────────────────────────────────────
# Each takes (S, args, stdin) and returns text.

def _split(args: list[str], valued: str = "") -> tuple[set, dict, list[str]]:
    return gpu_shell.flags_and_args(args, valued)


def _lines(text: str) -> str:
    return text if not text or text.endswith("\n") else text + "\n"


def _inputs(S: dict, cmd: str, files: list[str], stdin: str) -> str:
    return "".join(_lines(read(S, f, cmd)) for f in files) if files else stdin


def _match(pattern: str, line: str) -> bool:
    """Literal matching with ^ and $ anchors: typed patterns are never compiled as regular expressions."""
    start, end = pattern.startswith("^"), pattern.endswith("$") and len(pattern) > 1
    body = pattern[1 if start else 0:len(pattern) - 1 if end else len(pattern)]
    if start and end:
        return line == body
    return line.startswith(body) if start else line.endswith(body) if end else body in line


def c_pwd(S, args, stdin):
    return S["cwd"]


def c_cd(S, args, stdin):
    target = args[0] if args else "~"
    path = _norm(S, target)
    meta, is_dir = _node(S, path)
    if not meta or not is_dir:
        raise Refused(f"bash: cd: {target}: {'Not a directory' if meta else 'No such file or directory'}")
    if not _allowed(S, path, 1):
        raise Refused(f"bash: cd: {target}: Permission denied")
    if not all(_PART.fullmatch(p) for p in path.split("/") if p):
        raise Refused(f"bash: cd: {target}: Invalid directory name")
    S["cwd"] = path
    return ""


def c_ls(S, args, stdin):
    flags, _, names = _split(args)
    out = []
    for name in _glob(S, names) or ["."]:
        path = _norm(S, name)
        meta, is_dir = _node(S, path)
        if meta is None:
            raise Refused(f"ls: cannot access '{name}': No such file or directory")
        if is_dir and "d" not in flags:
            if not _allowed(S, path, 4):
                raise Refused(f"ls: cannot open directory '{name}': Permission denied")
            entries = [(p.rsplit("/", 1)[1], p) for p in _children(S, path)]
            if "a" not in flags:
                entries = [e for e in entries if not e[0].startswith(".")]
            if len(names) > 1:
                out.append(f"{name}:")
        else:
            entries = [(name, path)]
        for label, full in entries:
            info, folder = _node(S, full)
            if "l" not in flags:
                out.append(label)
                continue
            owner, group = info["o"].split(":")
            size = 4096 if folder else len(info["c"])
            out.append(f"{gpu_shell.mode_str(info['m'], folder)} 1 {owner:<8} {group:<8} {size:>6} Dec 24 09:14 {label}")
    return "\n".join(out)


def c_cat(S, args, stdin):
    files = [a for a in _glob(S, args) if not a.startswith("-")]
    return "".join(read(S, f) for f in files) if files else stdin


def _head_tail(which):
    def run(S, args, stdin):
        count, files, i = 10, [], 0
        while i < len(args):
            a = args[i]
            number = args[i + 1] if a == "-n" and i + 1 < len(args) else a[2:] if a.startswith("-n") else a[1:]
            if a.startswith("-") and number.isdecimal():
                count = int(number)
                i += 2 if a == "-n" else 1
                continue
            files.append(a)
            i += 1
        rows = _inputs(S, which, files, stdin).splitlines()
        return "\n".join(rows[:count] if which == "head" else rows[-count:] if count else [])
    return run


def c_grep(S, args, stdin):
    flags, _, rest = _split(args)
    if not rest:
        raise Refused("Usage: grep [-ivcnr] <pattern> [file...]")
    pattern, files = rest[0], _glob(S, rest[1:])
    if "r" in flags:
        files = [p for f in files for p in _under(S, _norm(S, f)) if p in fs_of(S["dev"])["files"]]
    fold = str.lower if "i" in flags else str
    sources = [(f, read(S, f, "grep")) for f in files] if files else [("", stdin)]
    out, count = [], 0
    for name, text in sources:
        for number, line in enumerate(text.splitlines(), 1):
            if _match(fold(pattern), fold(line)) != ("v" in flags):
                count += 1
                prefix = (f"{name}:" if len(sources) > 1 else "") + (f"{number}:" if "n" in flags else "")
                out.append(prefix + line)
    if "c" in flags:
        return str(count)
    if not count:
        raise Refused("")
    return "\n".join(out)


def c_wc(S, args, stdin):
    flags, _, files = _split(args)
    text = _inputs(S, "wc", files, stdin)
    if "l" in flags:
        return str(len(text.splitlines()))
    return f"{len(text.splitlines())} {len(text.split())} {len(text)}"


def c_sort(S, args, stdin):
    flags, _, files = _split(args)
    rows = sorted(_inputs(S, "sort", files, stdin).splitlines(), reverse="r" in flags)
    return "\n".join(dict.fromkeys(rows) if "u" in flags else rows)


def c_uniq(S, args, stdin):
    rows = _inputs(S, "uniq", _split(args)[2], stdin).splitlines()
    return "\n".join(r for i, r in enumerate(rows) if i == 0 or r != rows[i - 1])


def c_find(S, args, stdin):
    start = args[0] if args and not args[0].startswith("-") else "."
    opts = dict(zip(args, args[1:]))
    path = _norm(S, start)
    if _node(S, path)[0] is None:
        raise Refused(f"find: '{start}': No such file or directory")
    out = []
    for p in _under(S, path) or [path]:
        folder = p in fs_of(S["dev"])["dirs"]
        if opts.get("-type") in ("f", "d") and (opts["-type"] == "d") != folder:
            continue
        if "-name" in opts and not fnmatch.fnmatchcase(p.rsplit("/", 1)[-1], opts["-name"]):
            continue
        if _allowed(S, p, 4):
            out.append(p)
    return "\n".join(out)


def c_stat(S, args, stdin):
    out = []
    for name in _split(args)[2]:
        meta, folder = _node(S, _norm(S, name))
        if meta is None:
            raise Refused(f"stat: cannot statx '{name}': No such file or directory")
        owner, group = meta["o"].split(":")
        out.append(f"  File: {name}\n  Size: {4096 if folder else len(meta['c'])}\n"
                   f"Access: ({meta['m']}/{gpu_shell.mode_str(meta['m'], folder)})  Uid: {owner}   Gid: {group}")
    return "\n".join(out)


def c_mkdir(S, args, stdin):
    flags, _, names = _split(args)
    if not names:
        raise Refused("Usage: mkdir [-p] <directory>")
    for name in names:
        path = _norm(S, name)
        missing = []
        probe = path
        while _node(S, probe)[0] is None:
            missing.append(probe)
            probe = _parent(probe)
        if not missing:
            if "p" in flags and _node(S, path)[1]:
                continue
            raise Refused(f"mkdir: cannot create directory '{name}': File exists")
        if (len(missing) > 1 and "p" not in flags) or not _node(S, probe)[1]:
            raise Refused(f"mkdir: cannot create directory '{name}': No such file or directory")
        if not _allowed(S, probe, 2) or probe == "/proc":
            raise Refused(f"mkdir: cannot create directory '{name}': Permission denied")
        if not all(_PART.fullmatch(d.rsplit("/", 1)[1]) for d in missing):
            raise Refused(f"mkdir: cannot create directory '{name}': Invalid name")
        for directory in reversed(missing):
            _mkdir(S, directory, S["user"])
    return ""


def c_touch(S, args, stdin):
    for name in _split(args)[2]:
        if _node(S, _norm(S, name))[0] is None:
            write(S, name, "")
    return ""


def _removable(S: dict, path: str) -> bool:
    parent = _parent(path)
    if not _allowed(S, parent, 2):
        return False
    directory = fs_of(S["dev"])["dirs"].get(parent)
    if S["user"] == "root" or not directory or not int(directory["m"], 8) & 0o1000:
        return True
    return (_node(S, path)[0] or {}).get("o", "").startswith(f"{S['user']}:")  # sticky: only your own


def _delete(S: dict, path: str) -> None:
    fs = fs_of(S["dev"])
    for p in _under(S, path):
        fs["files"].pop(p, None)
        fs["dirs"].pop(p, None)


def c_rm(S, args, stdin):
    flags, _, names = _split(args)
    for name in _glob(S, names):
        path = _norm(S, name)
        meta, folder = _node(S, path)
        if meta is None:
            if "f" in flags:
                continue
            raise Refused(f"rm: cannot remove '{name}': No such file or directory")
        if folder and not flags & {"r", "R"}:
            raise Refused(f"rm: cannot remove '{name}': Is a directory")
        if path in ("/", "/etc", "/home", "/root", "/var", "/tmp", "/proc") or path in _GENERATED or path == "/etc/hostname":
            raise Refused(f"rm: refusing to remove '{name}': the host needs it")
        if not _removable(S, path):
            raise Refused(f"rm: cannot remove '{name}': Permission denied")
        _delete(S, path)
    return ""


def c_rmdir(S, args, stdin):
    for name in _split(args)[2]:
        path = _norm(S, name)
        meta, folder = _node(S, path)
        if meta is None or not folder:
            raise Refused(f"rmdir: failed to remove '{name}': No such directory")
        if _children(S, path) or path == "/":
            raise Refused(f"rmdir: failed to remove '{name}': Directory not empty")
        if not _removable(S, path):
            raise Refused(f"rmdir: failed to remove '{name}': Permission denied")
        del fs_of(S["dev"])["dirs"][path]
    return ""


def _copy(cmd: str):
    def run(S, args, stdin):
        flags, _, names = _split(args)
        if len(names) != 2:
            raise Refused(f"Usage: {cmd} <source> <destination>")
        source, target = _norm(S, names[0]), _norm(S, names[1])
        meta, folder = _node(S, source)
        if meta is None:
            raise Refused(f"{cmd}: cannot stat '{names[0]}': No such file or directory")
        if folder and cmd == "cp" and not flags & {"r", "R", "a"}:
            raise Refused(f"cp: -r not specified; omitting directory '{names[0]}'")
        if _node(S, target)[1]:
            target = target.rstrip("/") + "/" + source.rsplit("/", 1)[1]
        if target == source or target.startswith(source.rstrip("/") + "/"):
            raise Refused(f"{cmd}: cannot copy '{names[0]}' into itself")
        if cmd == "mv" and (source in _GENERATED or source in ("/", "/etc", "/etc/hostname", "/home", "/root", "/tmp", "/var")
                            or not _removable(S, source)):
            raise Refused(f"mv: cannot move '{names[0]}': Permission denied")
        if folder:
            if _node(S, target)[0] is not None:
                raise Refused(f"{cmd}: '{names[1]}' already exists")
            if _parent(target) not in fs_of(S["dev"])["dirs"] or not _allowed(S, _parent(target), 2):
                raise Refused(f"{cmd}: cannot create '{names[1]}': Permission denied")
            for path in _under(S, source):
                new = target + path[len(source):]
                if path in fs_of(S["dev"])["dirs"]:
                    if not _allowed(S, path, 4):
                        raise Refused(f"{cmd}: cannot open '{path}': Permission denied")
                    _mkdir(S, new, S["user"])
                else:
                    write(S, new, read(S, path, cmd))
        else:
            write(S, target, read(S, names[0], cmd))
        if cmd == "mv":
            _delete(S, source)
        return ""
    return run


def _own_node(S: dict, cmd: str, name: str) -> list[str]:
    path = _norm(S, name)
    if _node(S, path)[0] is None:
        raise Refused(f"{cmd}: cannot access '{name}': No such file or directory")
    if path in _GENERATED or path == "/etc/hostname":
        raise Refused(f"{cmd}: changing '{name}': Operation not permitted")
    return _under(S, path)


def c_chmod(S, args, stdin):
    recursive = "-R" in args
    rest = [a for a in args if a != "-R"]
    if len(rest) < 2:
        raise Refused("Usage: chmod [-R] <mode> <path>")
    fs = fs_of(S["dev"])
    for name in _glob(S, rest[1:]):
        paths = _own_node(S, "chmod", name)
        for path in paths if recursive else [_norm(S, name)]:
            meta, folder = _node(S, path)
            if S["user"] not in ("root", meta["o"].split(":")[0]):
                raise Refused(f"chmod: changing permissions of '{name}': Operation not permitted")
            mode = gpu_shell._apply_mode(meta["m"], rest[0], folder)
            if mode is None:
                raise Refused(f"chmod: invalid mode: '{rest[0]}'")
            fs["dirs" if folder else "files"][path] = {**meta, "m": mode}
    return ""


def c_chown(S, args, stdin):
    recursive = "-R" in args
    rest = [a for a in args if a != "-R"]
    if len(rest) < 2:
        raise Refused("Usage: chown [-R] <user>[:<group>] <path>")
    if S["user"] != "root":
        raise Refused("chown: changing ownership: Operation not permitted")
    fs = fs_of(S["dev"])
    user, sep, group = rest[0].partition(":")
    if user and user not in fs["users"] or group and group not in fs["groups"]:
        raise Refused(f"chown: invalid user: '{rest[0]}'")
    for name in _glob(S, rest[1:]):
        paths = _own_node(S, "chown", name)
        for path in paths if recursive else [_norm(S, name)]:
            meta, folder = _node(S, path)
            old_user, old_group = meta["o"].split(":")
            new_group = group or (user if sep else old_group)
            fs["dirs" if folder else "files"][path] = {**meta, "o": f"{user or old_user}:{new_group}"}
    return ""


def c_echo(S, args, stdin):
    return " ".join(args[1:]) if args[:1] == ["-n"] else " ".join(args) + "\n"


def c_tee(S, args, stdin):
    flags, _, names = _split(args)
    for name in names:
        write(S, name, stdin, "a" in flags or "--append" in flags)
    return stdin


def c_sed(S, args, stdin):
    in_place = "-i" in args
    rest = [a for a in args if a != "-i"]
    script = rest[0] if rest else ""
    match = re.fullmatch(r"s(.)((?:(?!\1).)+)\1((?:(?!\1).)*)\1(g?)", script)
    if not match:
        raise Refused("Usage: sed [-i] 's/old/new/[g]' [file]  (text is matched literally; ^ and $ anchor)")
    _, old, new, every = match.groups()
    start, end = old.startswith("^"), old.endswith("$") and len(old) > 1
    body = old[1 if start else 0:len(old) - 1 if end else len(old)]

    def change(line: str) -> str:
        if start and end:
            return new if line == body else line
        if start:
            return new + line[len(body):] if line.startswith(body) else line
        if end:
            return line[:len(line) - len(body)] + new if line.endswith(body) else line
        return line.replace(body, new) if every else line.replace(body, new, 1)

    def apply(text: str) -> str:
        out = "\n".join(change(x) for x in text.splitlines())
        out = out + "\n" if text.endswith("\n") else out
        if len(out) > MAX_FILE:
            raise Refused("sed: output is too large")
        return out

    files = rest[1:]
    if in_place:
        for name in files:
            write(S, name, apply(read(S, name, "sed")))
        return ""
    return apply(_inputs(S, "sed", files, stdin))


# ── accounts ─────────────────────────────────────────────────────────────────

def _user(S: dict, cmd: str, name: str) -> dict:
    user = fs_of(S["dev"])["users"].get(name)
    if not user:
        raise Refused(f"{cmd}: user '{name}' does not exist")
    return user


def _next_id(taken: set[int]) -> int:
    number = 1000
    while number in taken:
        number += 1
    return number


def _join(S: dict, cmd: str, name: str, groups: str) -> None:
    fs = fs_of(S["dev"])
    wanted = [g for g in groups.split(",") if g]
    unknown = next((g for g in wanted if g not in fs["groups"]), None)
    if unknown:
        raise Refused(f"{cmd}: group '{unknown}' does not exist")
    for group in wanted:
        if name not in fs["groups"][group]["members"]:
            fs["groups"][group]["members"].append(name)


def c_useradd(S, args, stdin):
    flags, values, names = _split(args, "sGudg")
    name = names[-1] if names else ""
    if not _NAME.fullmatch(name):
        raise Refused(f"useradd: invalid user name '{name}'")
    fs = fs_of(S["dev"])
    if name in fs["users"]:
        raise Refused(f"useradd: user '{name}' already exists")
    if len(fs["users"]) >= MAX_USERS:
        raise Refused("useradd: this training host has no room for more accounts")
    home = _norm(S, values.get("d", f"/home/{name}"))
    wanted = values.get("G", "")
    missing = next((g for g in wanted.split(",") if g and g not in fs["groups"]), None)
    if missing:
        raise Refused(f"useradd: group '{missing}' does not exist")
    uid = int(values["u"]) if values.get("u", "").isdecimal() else _next_id({u["uid"] for u in fs["users"].values()})
    if any(u["uid"] == uid for u in fs["users"].values()):
        raise Refused(f"useradd: UID {uid} is not unique")
    fs["users"][name] = {"uid": uid, "home": home, "shell": values.get("s", "/bin/sh"), "password": False, "locked": False}
    fs["groups"].setdefault(name, {"gid": uid, "members": []})
    _join(S, "useradd", name, wanted)
    if "m" in flags and home not in fs["dirs"] and _parent(home) in fs["dirs"]:
        _mkdir(S, home, name)
        fs["dirs"][home]["m"] = "0750"
    hw.log(S["dev"], "info", f"Account {name} created")
    return ""


def c_adduser(S, args, stdin):
    names = [a for a in args if not a.startswith("-")]
    if len(names) == 2:  # adduser <user> <group>
        _user(S, "adduser", names[0])
        _join(S, "adduser", names[0], names[1])
        return f"Adding user `{names[0]}' to group `{names[1]}' ...\nDone."
    if len(names) != 1:
        raise Refused("Usage: adduser <name> [group]")
    c_useradd(S, ["-m", "-s", "/bin/bash", names[0]], "")
    return f"Adding user `{names[0]}' ...\nDone. Set a password with: passwd {names[0]}"


def c_userdel(S, args, stdin):
    flags, _, names = _split(args)
    name = names[-1] if names else ""
    user = _user(S, "userdel", name)
    if name in ("root", S["user"], S["back"]):
        raise Refused(f"userdel: user {name} is currently used by process 1")
    fs = fs_of(S["dev"])
    del fs["users"][name]
    fs["groups"].pop(name, None)
    for group in fs["groups"].values():
        group["members"] = [m for m in group["members"] if m != name]
    if "r" in flags and user["home"].startswith("/home/"):
        _delete(S, user["home"])
    hw.log(S["dev"], "info", f"Account {name} removed")
    return ""


def c_usermod(S, args, stdin):
    flags, values, names = _split(args, "sG")
    name = names[-1] if names else ""
    user = _user(S, "usermod", name)
    if "G" in values:
        if "a" not in flags:
            for group, info in fs_of(S["dev"])["groups"].items():
                if group != name:
                    info["members"] = [m for m in info["members"] if m != name]
        _join(S, "usermod", name, values["G"])
    if "s" in values:
        user["shell"] = values["s"]
    if flags & {"L", "U"}:
        user["locked"] = "L" in flags
    return ""


def c_passwd(S, args, stdin):
    flags, _, names = _split(args)
    name = names[-1] if names else S["user"]
    user = _user(S, "passwd", name)
    if S["user"] != "root" and name != S["user"]:
        raise Refused(f"passwd: You may not view or modify password information for {name}.")
    if flags & {"l", "u"}:
        if S["user"] != "root":
            raise Refused("passwd: Permission denied")
        user["locked"] = "l" in flags
        return "passwd: password expiry information changed."
    user["password"] = True  # this trainer asks for no secret and stores none
    return "passwd: password updated successfully (the trainer does not ask for or keep a password)"


def c_chpasswd(S, args, stdin):
    for line in stdin.splitlines():
        name, sep, secret = line.partition(":")
        if not sep or not secret:
            raise Refused("chpasswd: line 1: missing new password")
        _user(S, "chpasswd", name)["password"] = True
    return ""


def c_groupadd(S, args, stdin):
    name = args[-1] if args else ""
    fs = fs_of(S["dev"])
    if not _NAME.fullmatch(name):
        raise Refused(f"groupadd: '{name}' is not a valid group name")
    if name in fs["groups"] or len(fs["groups"]) >= 2 * MAX_USERS:
        raise Refused(f"groupadd: group '{name}' already exists")
    fs["groups"][name] = {"gid": _next_id({g["gid"] for g in fs["groups"].values()}), "members": []}
    return ""


def c_groupdel(S, args, stdin):
    name = args[-1] if args else ""
    fs = fs_of(S["dev"])
    if name not in fs["groups"]:
        raise Refused(f"groupdel: group '{name}' does not exist")
    if name in fs["users"] or name == "sudo":
        raise Refused(f"groupdel: cannot remove the primary group of user '{name}'")
    del fs["groups"][name]
    return ""


def c_gpasswd(S, args, stdin):
    if len(args) != 3 or args[0] not in ("-a", "-d"):
        raise Refused("Usage: gpasswd -a|-d <user> <group>")
    flag, name, group = args
    _user(S, "gpasswd", name)
    fs = fs_of(S["dev"])
    if group not in fs["groups"]:
        raise Refused(f"gpasswd: group '{group}' does not exist")
    members = fs["groups"][group]["members"]
    if flag == "-a":
        _join(S, "gpasswd", name, group)
        return f"Adding user {name} to group {group}"
    if name not in members:
        raise Refused(f"gpasswd: user '{name}' is not a member of '{group}'")
    members.remove(name)
    return f"Removing user {name} from group {group}"


def _groups_of(S: dict, name: str) -> list[str]:
    fs = fs_of(S["dev"])
    return [name] + [g for g, info in fs["groups"].items() if name in info["members"] and g != name]


def c_id(S, args, stdin):
    name = args[-1] if args and not args[-1].startswith("-") else S["user"]
    user = _user(S, "id", name)
    groups = fs_of(S["dev"])["groups"]
    listed = ",".join(f"{groups.get(g, {}).get('gid', user['uid'])}({g})" for g in _groups_of(S, name))
    gid = groups.get(name, {}).get("gid", user["uid"])
    return f"uid={user['uid']}({name}) gid={gid}({name}) groups={listed}"


def c_groups(S, args, stdin):
    name = args[-1] if args else S["user"]
    _user(S, "groups", name)
    return " ".join(_groups_of(S, name))


def c_getent(S, args, stdin):
    if not args or args[0] not in ("passwd", "group"):
        raise Refused("Usage: getent passwd|group [name]")
    rows = _generated(S["dev"], f"/etc/{args[0]}").splitlines()
    if len(args) > 1:
        rows = [r for r in rows if r.split(":")[0] == args[1]]
        if not rows:
            raise Refused("")
    return "\n".join(rows)


def c_whoami(S, args, stdin):
    return S["user"]


def can_login(dev: dict, name: str) -> bool:
    """Whether a password login works for this account."""
    user = fs_of(dev)["users"].get(name)
    return bool(user and user["password"] and not user["locked"] and not user["shell"].endswith(("nologin", "false")))


def home_of(dev: dict, name: str) -> str:
    fs = fs_of(dev)
    home = fs["users"][name]["home"]
    return home if home in fs["dirs"] else "/"


def c_su(S, args, stdin):
    names = [a for a in args if not a.startswith("-")]
    name = names[0] if names else "root"
    user = _user(S, "su", name)
    if S["user"] != "root" and not S.get("sudo") and not can_login(S["dev"], name):
        raise Refused("su: Authentication failure")
    if user["shell"].endswith(("nologin", "false")):
        raise Refused("This account is currently not available.")
    if name != S["user"] and not S["back"]:
        S["back"] = S["user"]
    S.update(user=name, cwd=home_of(S["dev"], name))
    return ""


COMMANDS = {
    "pwd": c_pwd, "cd": c_cd, "ls": c_ls, "cat": c_cat, "head": _head_tail("head"), "tail": _head_tail("tail"),
    "grep": c_grep, "wc": c_wc, "sort": c_sort, "uniq": c_uniq, "find": c_find, "stat": c_stat, "mkdir": c_mkdir,
    "touch": c_touch, "rm": c_rm, "rmdir": c_rmdir, "cp": _copy("cp"), "mv": _copy("mv"), "chmod": c_chmod,
    "chown": c_chown, "echo": c_echo, "tee": c_tee, "sed": c_sed, "useradd": c_useradd, "adduser": c_adduser,
    "userdel": c_userdel, "usermod": c_usermod, "passwd": c_passwd, "chpasswd": c_chpasswd, "groupadd": c_groupadd,
    "groupdel": c_groupdel, "gpasswd": c_gpasswd, "id": c_id, "groups": c_groups, "getent": c_getent,
    "whoami": c_whoami, "su": c_su,
}


def _needs_root(argv: list[str]) -> bool:
    cmd, args = argv[0], argv[1:]
    if cmd in ("reboot", "poweroff", "shutdown", "modprobe", "useradd", "adduser", "userdel", "usermod", "groupadd",
               "groupdel", "gpasswd", "chpasswd", "ipmitool", "diagbundle", "sosreport", "nvidia-bug-report.sh",
               "dmidecode", "smartctl", "dmesg"):
        return True
    if cmd == "systemctl":
        return args[:1] in (["start"], ["stop"], ["restart"])
    if cmd == "ip":
        return any(a in ("set", "add", "del") for a in args)
    if cmd == "hostnamectl":
        return args[:1] == ["set-hostname"]
    return cmd == "nvidia-smi" and any(a in ("-pm", "-pl", "--persistence-mode", "--power-limit") for a in args)


# ── the shell ────────────────────────────────────────────────────────────────

def session(dev: dict, mode: str) -> dict:
    """Who is logged in and where, from the part of the host string in brackets."""
    user, _, rest = mode.rstrip(")").partition(":")
    cwd, _, back = rest.partition(":")
    users = fs_of(dev)["users"]
    user = user if user in users else "root"
    cwd = cwd if cwd in fs_of(dev)["dirs"] else home_of(dev, user)
    return {"dev": dev, "user": user, "cwd": cwd, "back": back if back in users else ""}


def host_string(dev: dict, S: dict) -> str:
    if S["user"] == "root" and S["cwd"] == "/root" and not S["back"]:
        return dev["id"]
    back = f":{S['back']}" if S["back"] else ""
    return f"{dev['id']}({S['user']}:{S['cwd']}{back})"


def _redirects(words: list[str]) -> tuple[list[str], str, bool, bool]:
    """(argv, output file, append, discard errors)."""
    argv, target, append, quiet, i = [], "", False, False, 0
    while i < len(words):
        word = words[i]
        following = words[i + 1] if i + 1 < len(words) else ""
        if word == "2" and following in (">", ">>") and i + 2 < len(words):
            quiet = quiet or words[i + 2] == "/dev/null"
            i += 3
        elif word == "2" and following == ">&":
            i += 3
        elif word in (">", ">>") and following:
            target, append = following, word == ">>"
            i += 2
        else:
            argv.append(word)
            i += 1
    return argv, target, append, quiet


def _one(hall: dict, S: dict, argv: list[str], stdin: str, hardware) -> tuple[str, str, int, str | None]:
    """(stdout, stderr, status, host the session left for or None while still on this one)."""
    dev = S["dev"]
    as_user = None
    if argv[0] == "sudo":
        rest, target = argv[1:], "root"
        if rest[:1] == ["-u"] and len(rest) > 1:
            target, rest = rest[1], rest[2:]
        if rest[:1] in (["-i"], ["-s"]):
            rest = ["su", "-", target]
        if not rest:
            return "", "usage: sudo command", 1, None
        if S["user"] != "root" and S["user"] not in fs_of(dev)["groups"]["sudo"]["members"]:
            return "", f"{S['user']} is not in the sudoers file.  This incident will be reported.", 1, None
        if target not in fs_of(dev)["users"]:
            return "", f"sudo: unknown user {target}", 1, None
        argv = rest
        if argv[0] == "su":
            S["sudo"] = True  # no password asked, and exit still returns to the account that ran sudo
        else:
            as_user, S["user"] = S["user"], target
    try:
        cmd = argv[0]
        if S["user"] != "root" and _needs_root(argv):
            raise Refused(f"bash: {cmd}: Permission denied (are you root? try sudo)")
        if cmd in ("exit", "logout") and S["back"]:
            S.update(user=S["back"], cwd=home_of(dev, S["back"]), back="")
            return "logout", "", 0, None
        if cmd in EDITORS:
            names = [a for a in argv[1:] if not a.startswith(("-", "+"))]
            if len(names) != 1:
                raise Refused(f"Usage: {cmd} <file>")
            path = _norm(S, names[0])
            content = read(S, names[0], cmd) if _node(S, path)[0] is not None else ""
            try:
                check_writable(S, names[0])
                readonly = False
            except Refused as exc:
                if _node(S, path)[0] is None:
                    raise exc
                readonly = True
            hall["editor"] = {"host": host_string(dev, S), "path": path, "content": content, "readonly": readonly,
                              "tool": "nano" if cmd == "nano" else "view" if cmd == "view" else "vim"}
            return f"{cmd}: opened {path}{' (read-only)' if readonly else ''}", "", 0, None
        if cmd in COMMANDS:
            return COMMANDS[cmd](S, argv[1:], stdin), "", 0, None
        dev["_user"] = S["user"]
        try:
            out, new_host = hardware(argv)
        finally:
            dev.pop("_user", None)
        failed = out.startswith(FAILED)
        if cmd == "help":
            out = f"{out}\n{HELP}"
        if new_host != dev["id"]:
            return out, "", 0, new_host
        return ("", out, 1, None) if failed else (out, "", 0, None)
    except Refused as exc:
        return "", str(exc), 1, None
    finally:
        S.pop("sudo", None)
        if as_user is not None:
            S["user"] = as_user


def run(hall: dict, dev: dict, mode: str, line: str, hardware) -> tuple[str, str]:
    """Run a typed line on a Linux host; ``hardware(argv)`` answers the commands that are not about files or users."""
    S = session(dev, mode)
    try:
        commands = gpu_shell.split_commands(gpu_shell.tokenize(line))
    except ValueError as exc:
        return f"bash: {exc}", host_string(dev, S)
    shown: list[str] = []
    status = 0
    for joiner, stages in commands:
        if (joiner == "&&" and status) or (joiner == "||" and not status):
            continue
        data = ""
        for index, words in enumerate(stages):
            argv, target, append, quiet = _redirects(words)
            if not argv:
                data = ""
                continue
            out, error, status, left = _one(hall, S, argv, data, hardware)
            if error and not quiet:
                shown.append(error)
            if left is not None:
                shown.append(out)
                return "\n".join(t.rstrip("\n") for t in shown if t)[:MAX_OUTPUT], left
            if target:
                if target != "/dev/null":
                    try:
                        write(S, target, _lines(out), append)
                    except Refused as exc:
                        shown.append(str(exc))
                        status = 1
                out = ""
            data = _lines(out) if index < len(stages) - 1 else out
        if data:
            shown.append(data)
    return "\n".join(t.rstrip("\n") for t in shown if t)[:MAX_OUTPUT], host_string(dev, S)


def save(dev: dict, mode: str, path: str, content: str) -> str:
    """The editor's save button. Returns "" or why the file was not written."""
    if not path.startswith("/"):
        return "The editor saves absolute paths only"
    if content and not content.endswith("\n"):
        content += "\n"
    try:
        write(session(dev, mode), path, content)
    except Refused as exc:
        return str(exc)
    return ""
