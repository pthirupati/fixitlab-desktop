"""What counts as editing configuration, and what a script would change (no database here).

Two things need an approved change in a scored lab besides the named actions of ``policy``: writing to a system
configuration file (with a command, an editor or a console), and running a script that changes the system. Reading
either is free, and so is anything done to scratch and personal directories.
"""
from __future__ import annotations

import posixpath
import re

_CONFIG_PATH = re.compile(
    r"^(/etc|/boot|/usr/lib/systemd|/lib/systemd|/usr/local/etc|/usr/local/nginx/conf|/var/named|/var/spool/cron)(/|$)"
    r"|^/opt/([^/]+/)*(etc|conf|config)(/|$)|^/var/lib/pgsql/.*\.conf$")
# Where writing changes nothing about how the system runs.
_SCRATCH = re.compile(r"^(/tmp|/var/tmp|/home|/root|/dev|/var/log|/mnt/scratch)(/|$)")

# Commands that change configuration through their own interface rather than by naming a file.
_CONFIG_COMMANDS = re.compile("|".join((
    r"sysctl (.* )?(-w|-p\S*|--write|--load\S*|--system)( |$)", r"sysctl (-\S+ )*[\w.]+=", r"setsebool ",
    r"semanage \S+ (.* )?(-a|-m|-d|--add|--modify|--delete)( |$)", r"crontab (.* )?(-e|-r)( |$)", r"crontab [^-]",
    r"systemctl (-\S+ )*(enable|disable|mask|unmask|edit|set-default|add-wants|add-requires|revert)( |$)",
    r"chkconfig \S+ (on|off)", r"authselect (select|enable-feature|disable-feature|apply-changes)",
    r"update-alternatives (.* )?--(set|install|remove)", r"grubby (.* )?--(args|remove-args|update-kernel|set-default)",
    r"grub2-(mkconfig .*-o|set-default)", r"(hostnamectl|timedatectl|localectl) set-", r"postconf (.* )?-e",
    r"(kubectl|oc|k) (edit|patch) (configmap|cm)\b", r"git config (.* )?--system",
)))
# Programs that write the paths they are given: the last one only, or any of them.
_LAST = {"cp", "install", "ln", "rsync", "scp"}
_ANY = {"mv", "rm", "rmdir", "mkdir", "touch", "truncate", "chmod", "chown", "chgrp", "chattr", "chcon", "restorecon",
        "patch", "shred"}
_REDIRECT = re.compile(r"^[^>'\"=-]*?(?:\d|&)?>>?\|?(.*)$")
_INTERPRETERS = {"bash", "sh", "zsh", "ksh", "source", ".", "python", "python3", "perl", "ruby"}
_CHANGING = re.compile(
    r"^(useradd|usermod|userdel|groupadd|groupmod|groupdel|systemctl (-\S+ )*(start|stop|restart|reload)|service |"
    r"kill |pkill |killall |mount |umount |swapon |swapoff |(dnf|yum|apt|apt-get) (-\S+ )*(install|remove|erase)|"
    r"rpm (-\S+ )*-[iUe]|pvcreate|vgcreate|lvcreate|mkfs\S*|parted |fdisk |ip link |setenforce )")
_PY_WRITE = re.compile(
    r"""open\(\s*['"](?P<path>/[^'"]*)['"]\s*,\s*['"][wax+]"""
    r"""|(?:os\.(?:remove|unlink|rmdir|rename|chmod|chown)|shutil\.\w+)\(\s*['"](?P<other>/[^'"]*)['"]""")
_PY_RUN = re.compile(r"""(?:os\.system|subprocess\.\w+)\(\s*['"]([^'"]+)['"]""")


def resolve(path: str, cwd: str = "/root") -> str:
    path = str(path or "")
    if path == "~" or path.startswith("~/"):
        path = "/root" + path[1:]
    return posixpath.normpath(posixpath.join(cwd or "/", path)) if path else ""


def is_config(path: str, cwd: str = "/root") -> bool:
    return bool(path) and bool(_CONFIG_PATH.search(resolve(path, cwd)))


def _lasting(path: str, cwd: str) -> bool:
    """A path outside the scratch and personal directories."""
    full = resolve(path, cwd)
    return bool(full) and not full.startswith("/proc/self") and not _SCRATCH.search(full)


def written(words: list[str]) -> list[str]:
    """The paths one simple command writes, as typed. ``words`` is the program followed by its arguments."""
    if not words:
        return []
    out, args, skip = [], [], False
    for i, word in enumerate(words[1:], 1):
        if skip:
            skip = False
            continue
        hit = _REDIRECT.match(word)
        if hit:
            if hit[1]:
                out.append(hit[1])
            elif i + 1 < len(words):
                out.append(words[i + 1])
                skip = True
        else:
            args.append(word)
    program = words[0]
    paths = [a for a in args if not a.startswith("-")]
    if program == "tee":
        out += paths
    elif program in ("sed", "perl") and any(re.match(r"^(-[a-zA-Z]*i|--in-place)", a) for a in args):
        out += paths[1:] if not any(a in ("-e", "-f") for a in args) else paths
    elif program in _LAST and len(paths) > 1:
        out.append(paths[-1])
    elif program == "dd":
        out += [a[3:] for a in args if a.startswith("of=")]
    elif program in _ANY:
        if program in ("chmod", "chown", "chgrp", "chcon"):
            paths = paths[1:]
        out += paths
    return out


def edits_config(command: str, words: list[str], cwd: str) -> bool:
    return bool(_CONFIG_COMMANDS.match(command)) or any(is_config(p, cwd) for p in written(words))


def script_of(words: list[str], cwd: str, read) -> tuple[str, str]:
    """(path, content) of the script a simple command runs, or ("", "")."""
    if not words or read is None:
        return "", ""
    program, target = words[0], ""
    if program.rsplit("/", 1)[-1] in _INTERPRETERS:
        for word in words[1:]:
            if word in ("-c", "-m", "-n"):  # -n only checks the syntax
                return "", ""
            if not word.startswith("-"):
                target = word
                break
    elif "/" in program:
        target = program
    if not target:
        return "", ""
    path = resolve(target, cwd)
    content = read(path)
    if not isinstance(content, str):
        return "", ""
    interpreted = target != program
    return (path, content) if interpreted or content.startswith("#!") or path.endswith((".sh", ".py")) else ("", "")


def python_writes(content: str) -> tuple[bool, list[str]]:
    """(writes a lasting file, the command lines it runs)."""
    wrote = any(_lasting(m["path"] or m["other"], "/") for m in _PY_WRITE.finditer(content))
    return wrote, _PY_RUN.findall(content)


def changes_something(command: str, words: list[str], cwd: str) -> bool:
    """A command inside a script that alters the system."""
    return bool(_CHANGING.match(command)) or any(_lasting(p, cwd) for p in written(words))
