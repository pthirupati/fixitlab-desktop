"""What a recorded command did: looked, changed something, or neither can be said. Used by the after-pass review."""
from __future__ import annotations

import re

from apps.itsm import policy
from apps.labs.expected_output import is_read_only

_NEUTRAL = {"cd", "pwd", "clear", "history", "man", "help", "exit", "logout", "which", "type", "env", "echo", "printf",
            "more", "less", "sleep", "watch", "tree", "alias", "export", "source", "true"}
_ALWAYS = {"rm", "mv", "cp", "chmod", "chown", "chgrp", "chattr", "setfacl", "tee", "truncate", "mkdir", "rmdir",
           "touch", "ln", "useradd", "usermod", "userdel", "groupadd", "groupmod", "passwd", "chage", "umount",
           "fdisk", "parted", "pvcreate", "vgcreate", "vgextend", "lvcreate", "lvextend", "lvreduce", "resize2fs",
           "xfs_growfs", "swapon", "swapoff", "setenforce", "setsebool", "chcon", "restorecon", "kill", "pkill",
           "killall", "reboot", "shutdown", "dd", "rsync", "scp", "wipefs", "mdadm", "vi", "vim", "nano", "sed"}
# program -> the words after it that change something
_VERBS = {
    "systemctl": r"^(start|stop|restart|reload|enable|disable|mask|unmask|daemon-reload|set-default|reset-failed|kill)$",
    "firewall-cmd": r"^--(add|remove|reload|set|change|new|delete)",
    "iptables": r"^-(A|I|D|F|P|X|R|N)$", "nft": r"^(add|delete|flush|insert|replace)$",
    "ip": r"^(add|del|delete|set|flush|replace|change)$", "nmcli": r"^(add|mod|modify|up|down|delete|reload)$",
    "crontab": r"^(-e|-r)$", "sysctl": r"^(-w|-p|--system)$|=", "mount": r"^[^-]|^-[aotB]",
    "dnf": r"^(install|remove|update|upgrade|downgrade|reinstall|module)$",
    "yum": r"^(install|remove|update|upgrade|downgrade|reinstall)$", "rpm": r"^-[ieUF]",
    "semanage": r"^-(a|m|d)$",
    "kubectl": r"^(apply|create|delete|edit|patch|scale|set|rollout|label|annotate|taint|cordon|uncordon|drain|replace)$",
    "docker": r"^(run|rm|stop|start|restart|build|pull|push|kill|compose|create|update|volume|network)$",
    "git": r"^(commit|push|reset|revert|checkout|merge|rebase|restore|apply)$",
}
_WRAPPERS = {"sudo", "nohup", "time", "env", "nice"}
_EDITORS = {"vi", "vim", "nano"}
_SPLIT = re.compile(r"&&|\|\||[;|\n]")
_REDIRECT = re.compile(r"(?<![0-9&=<>-])>>?\s*(?!/dev/null|&)(\S+)")
# tools whose first word says what is done, not what it is done to
_VERB_FIRST = {"systemctl", "ip", "nmcli", "kubectl", "docker", "dnf", "yum", "firewall-cmd", "git", "semanage"}


def _segments(line: str) -> list[list[str]]:
    out = []
    for part in _SPLIT.split(line.split("<<", 1)[0] if "<<" in line else line):
        words = [w.strip("'\"") for w in part.split()]
        while words and (words[0] in _WRAPPERS or re.match(r"^[A-Za-z_]\w*=", words[0])):
            words = words[1:]
        if words:
            out.append(words)
    return out


def _mutates(words: list[str], raw: str) -> bool:
    program, rest = words[0].rsplit("/", 1)[-1], words[1:]
    if program == "sed":
        return any(w.startswith("-i") or w == "--in-place" for w in rest)
    if program.startswith("mkfs") or program in _ALWAYS:
        return True
    pattern = _VERBS.get(program)
    return bool(pattern) and any(re.search(pattern, w) for w in rest)


def kind(line: str) -> str:
    """look | change | change_control | other."""
    segments = _segments(line)
    if not segments:
        return "other"
    if segments[0][0] == "chg":
        return "change_control"
    bare = re.sub(r"'[^']*'|\"[^\"]*\"", "Q", line)
    if _REDIRECT.search(bare) or any(_mutates(words, line) for words in segments) or policy.classify_command(line):
        return "change"
    if is_read_only(line) or all(words[0] in _NEUTRAL for words in segments):
        return "look"
    return "other"


def effects(line: str) -> list[tuple[str, frozenset]]:
    """(program, what it acts on) for each changing part of a line, to compare with the reference."""
    out = []
    for words in _segments(line):
        program = words[0].rsplit("/", 1)[-1]
        redirected = _REDIRECT.findall(" ".join(words))
        if redirected:
            out.append(("write", frozenset(redirected)))
        if not _mutates(words, line):
            continue
        args = [w for w in words[1:] if not w.startswith("-") and w not in (">", ">>")]
        if program in _VERB_FIRST and args:
            args = args[1:]
        if program == "sed" and args:
            args = args[1:]  # the expression
        if program in _EDITORS or program in ("sed", "tee"):
            program = "write"
        out.append((program, frozenset(a.removesuffix(".service") for a in args)))
    return out


def same_effect(a: tuple[str, frozenset], b: tuple[str, frozenset]) -> bool:
    paths = {x for x in a[1] if x.startswith("/")} & {x for x in b[1] if x.startswith("/")}
    if paths and "write" in (a[0], b[0]):
        return True
    return a[0] == b[0] and (bool(a[1] & b[1]) or not a[1] or not b[1])


# (pattern on one command, what it does, the command that puts it back)
RISKS = (
    (r"\bchmod\b.*\b0?777\b", "Makes files writable by everyone.", None),
    (r"\b(chmod|chown)\b.*\s-R\b|\b(chmod|chown)\s+-R\b", "Changes permissions or ownership on a whole tree.", None),
    (r"\bsetenforce\s+(0|permissive)\b", "Turns SELinux enforcement off.", r"\bsetenforce\s+(1|enforcing)\b"),
    (r"\bsystemctl\b.*\b(stop|disable|mask)\b.*\b(firewalld|iptables|nftables)\b", "Turns the host firewall off.",
     r"\bsystemctl\b.*\b(start|enable)\b.*\b(firewalld|iptables|nftables)\b"),
    (r"\biptables\s+(\S+\s+)*-F\b|\bnft\s+flush\b", "Removes every firewall rule that was loaded.", None),
    (r"\brm\s+(\S+\s+)*-\w*[rR]\w*\s+(\S+\s+)*/(?!tmp\b|var/tmp\b)\S*", "Removes files recursively.", None),
    (r"\bkill\s+-(9|KILL)\b|\bpkill\s+-(9|KILL)\b|\bkillall\s+-(9|KILL)\b",
     "Kills a process without letting it clean up.", None),
    (r"(?<![0-9&>])>\s*/var/log/|\btruncate\b.*/var/log/|\brm\b.*/var/log/", "Discards log lines you may need as evidence.", None),
)
