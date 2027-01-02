"""Interactive-terminal behaviour of the simulated Linux shell: tab completion, history expansion, job control, foreground waits.

The stream holder (shell.py) calls these for a typed line; nothing here changes what a command does.  They reproduce what a
bash user expects at a prompt:

* Tab completion: commands (after `sudo`, `|`, `;`, `&&`), paths, `systemctl` verbs and unit names, `cd` directories only,
  user and group names for `chown`/`usermod`/`passwd`..., `dnf`/`ip`/`setenforce`/`firewall-cmd` words, `$VARS`.  First Tab
  completes the common prefix, a second Tab lists the candidates (bash's default).
* History: `history`, `history N`, `history -c`, `!!`, `!n`, `!-n`, `!string`, `!$`, `!*`, `^old^new`, expanded and echoed
  before the command runs.
* Job control: `cmd &`, `jobs`, `fg`, `bg`, `wait`, `disown`, `kill %n`, Ctrl-Z, Ctrl-C on a foreground wait; `sleep N`,
  `tail -f`, `journalctl -f`, `watch` and `top` hold the terminal until they finish or Ctrl-C is pressed.
"""
from __future__ import annotations

import re
import shlex
import time
from dataclasses import dataclass, field
from typing import Optional

# --------------------------------------------------------------------------- command names
_NAMES_CACHE: list[str] = []
BUILTINS = ["cd", "pwd", "echo", "export", "alias", "unalias", "history", "jobs", "fg", "bg", "wait", "disown", "exit", "logout", "type",
            "umask", "ulimit", "read", "set", "unset", "source", "exec", "test", "true", "false", "printf", "pushd", "popd", "dirs", "help",
            "command", "kill", "let", "local", "shift", "trap", "eval", "times", "hash", "getopts", "return", "break", "continue", "declare"]


def command_names(shell) -> list[str]:
    if not _NAMES_CACHE:
        import os
        src = open(os.path.join(os.path.dirname(__file__), "rhel_shell.py"), encoding="utf-8").read()
        names = set(re.findall(r'^\s+"([A-Za-z][\w.+\-]*)": self\._cmd_', src, re.M))
        try:
            from . import linux_world
            names |= set(linux_world.HANDLERS)
        except Exception:  # noqa: BLE001
            pass
        names |= set(BUILTINS)
        _NAMES_CACHE.extend(sorted(names))
    out = set(_NAMES_CACHE)
    try:
        out |= set(getattr(shell.state, "installed_binaries", {}) or {})
    except Exception:  # noqa: BLE001
        pass
    return sorted(out)


SYSTEMCTL_VERBS = ["cat", "daemon-reload", "disable", "edit", "enable", "get-default", "is-active", "is-enabled", "is-failed", "isolate",
                   "kill", "list-dependencies", "list-timers", "list-unit-files", "list-units", "mask", "reboot", "reload",
                   "reload-or-restart", "reset-failed", "restart", "set-default", "set-property", "show", "start", "status", "stop",
                   "try-restart", "unmask", "poweroff"]
UNIT_VERBS = {"cat", "disable", "edit", "enable", "is-active", "is-enabled", "is-failed", "kill", "list-dependencies", "mask", "reload",
              "reload-or-restart", "reset-failed", "restart", "set-property", "show", "start", "status", "stop", "try-restart", "unmask"}
WORDS = {
    "dnf": ["autoremove", "check-update", "clean", "config-manager", "downgrade", "history", "info", "install", "list", "makecache", "provides",
            "reinstall", "remove", "repolist", "repoquery", "search", "update", "upgrade", "module", "group"],
    "yum": ["install", "remove", "update", "list", "info", "search", "repolist", "clean", "history"],
    "ip": ["addr", "address", "link", "route", "neigh", "rule", "-s", "-br", "-4", "-6"],
    "setenforce": ["Enforcing", "Permissive", "0", "1"],
    "firewall-cmd": ["--add-port=", "--add-service=", "--add-rich-rule=", "--add-source=", "--get-active-zones", "--get-default-zone", "--list-all",
                     "--list-ports", "--list-services", "--permanent", "--reload", "--remove-port=", "--remove-service=", "--runtime-to-permanent",
                     "--set-default-zone=", "--state", "--zone="],
    "nmcli": ["connection", "device", "general", "networking", "radio", "monitor"],
    "semanage": ["boolean", "fcontext", "port", "login", "user", "permissive"],
    "git": ["add", "bisect", "blame", "branch", "checkout", "cherry-pick", "clone", "commit", "diff", "fetch", "init", "log", "merge", "pull", "push",
            "rebase", "reflog", "remote", "reset", "restore", "revert", "show", "stash", "status", "switch", "tag"],
    "podman": ["build", "exec", "images", "inspect", "logs", "ps", "pull", "rm", "run", "start", "stop"],
    "journalctl": ["-b", "-f", "-k", "-n", "-p", "-u", "--since", "--until", "--no-pager", "--list-boots", "-xe"],
    "rpm": ["-q", "-qa", "-qf", "-qi", "-ql", "-V", "-Va", "-i", "-U", "-e", "--import"],
    "systemctl": [],
    "timedatectl": ["status", "set-timezone", "set-ntp", "list-timezones", "set-time"],
    "hostnamectl": ["status", "set-hostname", "hostname"],
    "lvextend": ["-L", "-l", "-r", "--resizefs"],
    "tar": ["-czf", "-xzf", "-tzf", "-cvf", "-xvf", "-C"],
    "chmod": ["u+x", "g+w", "o-r", "a+r", "755", "644", "600", "-R"],
    "ls": ["-l", "-la", "-lah", "-lt", "-ltr", "-Z", "-R", "-d"],
}
SUBCOMMANDS = {"dnf", "yum", "ip", "nmcli", "semanage", "git", "podman", "timedatectl", "hostnamectl", "setenforce"}
USER_ARG_CMDS = {"usermod", "userdel", "passwd", "chage", "id", "groups", "su", "finger", "faillock", "loginctl"}
GROUP_ARG_CMDS = {"groupmod", "groupdel", "gpasswd", "chgrp"}
_K8S_KINDS = ["all", "clusterrole", "clusterrolebinding", "configmaps", "cronjobs", "daemonsets", "deployments", "endpoints", "events", "hpa",
              "ingress", "jobs", "namespaces", "networkpolicies", "nodes", "persistentvolumeclaims", "persistentvolumes", "pods", "replicasets",
              "role", "rolebinding", "secrets", "serviceaccounts", "services", "statefulsets", "storageclass"]
_DOCKER_VERBS = ["build", "commit", "cp", "create", "exec", "history", "images", "inspect", "kill", "login", "logs", "network", "port", "ps",
                 "pull", "push", "restart", "rm", "rmi", "run", "start", "stats", "stop", "system", "tag", "top", "volume"]
# Programs with nested subcommands: a dict is the next level, a list is the last one.
TREES: dict = {
    "kubectl": {**{v: [] for v in ["apply", "attach", "cluster-info", "cordon", "cp", "diff", "drain", "exec", "explain", "expose", "logs",
                                   "port-forward", "replace", "run", "uncordon", "version"]},
                **{v: _K8S_KINDS for v in ["annotate", "autoscale", "create", "delete", "describe", "edit", "get", "label", "patch", "scale", "taint",
                                           "wait"]},
                "api-resources": [], "auth": ["can-i", "whoami"], "top": ["nodes", "pods"],
                "config": ["current-context", "get-contexts", "set-context", "use-context", "view"],
                "rollout": ["history", "pause", "restart", "resume", "status", "undo"], "set": ["env", "image", "resources", "serviceaccount"]},
    "docker": {**{v: [] for v in _DOCKER_VERBS}, "compose": ["build", "config", "down", "exec", "logs", "ps", "pull", "restart", "up"],
               "network": ["connect", "create", "disconnect", "inspect", "ls", "rm"], "volume": ["create", "inspect", "ls", "prune", "rm"],
               "system": ["df", "events", "info", "prune"]},
    "terraform": {**{v: [] for v in ["apply", "console", "destroy", "fmt", "force-unlock", "graph", "import", "init", "output", "plan",
                                     "providers", "refresh", "show", "taint", "untaint", "validate", "version"]},
                  "state": ["list", "mv", "pull", "push", "rm", "show"], "workspace": ["delete", "list", "new", "select", "show"]},
    "aws": {"ec2": ["authorize-security-group-ingress", "create-security-group", "create-tags", "describe-instances", "describe-security-groups",
                    "describe-subnets", "describe-volumes", "describe-vpcs", "reboot-instances", "revoke-security-group-ingress", "run-instances",
                    "start-instances", "stop-instances", "terminate-instances"],
            "s3": ["cp", "ls", "mb", "mv", "presign", "rb", "rm", "sync"],
            "s3api": ["create-bucket", "get-bucket-policy", "list-buckets", "put-bucket-policy", "put-public-access-block"],
            "iam": ["attach-role-policy", "create-role", "create-user", "get-role", "list-roles", "list-users", "list-attached-role-policies"],
            "sts": ["assume-role", "get-caller-identity"], "rds": ["describe-db-instances", "modify-db-instance"],
            "lambda": ["get-function", "invoke", "list-functions", "update-function-configuration"], "eks": ["describe-cluster", "list-clusters"],
            "logs": ["describe-log-groups", "filter-log-events", "tail"], "cloudwatch": ["describe-alarms", "get-metric-statistics"],
            "autoscaling": ["describe-auto-scaling-groups", "set-desired-capacity", "update-auto-scaling-group"],
            "elbv2": ["describe-load-balancers", "describe-target-groups", "describe-target-health"],
            "route53": ["change-resource-record-sets", "list-hosted-zones", "list-resource-record-sets"]},
}
TREE_FLAGS = {
    "kubectl": ["--all-namespaces", "--namespace=", "--output=", "--selector=", "--show-labels", "-A", "-f", "-n", "-o", "-w"],
    "docker": ["--all", "--detach", "--name", "--publish", "--rm", "--volume", "-a", "-d", "-f", "-it", "-p", "-v"],
    "terraform": ["-auto-approve", "-out=", "-target=", "-var=", "-var-file="],
    "aws": ["--instance-ids", "--output", "--profile", "--query", "--region"],
}
DIR_ONLY = {"cd", "pushd", "rmdir"}
CMD_ARG = {"man", "which", "type", "whatis", "command", "sudo", "watch", "time", "nohup", "nice", "exec", "env", "xargs", "help", "apropos"}


def _split_tokens(buf: str) -> tuple[list[str], bool]:
    """Words of the line and whether it ends in whitespace (cursor starts a new word)."""
    try:
        toks = shlex.split(buf, posix=True)
    except ValueError:
        toks = buf.split()
    return toks, buf.endswith((" ", "\t")) and not buf.endswith("\\ ")


def _dir_children(shell, directory: str) -> list[tuple[str, bool]]:
    st = shell.state
    p = st.resolve_path(directory) if directory else st.cwd
    prefix = "/" if p == "/" else p.rstrip("/") + "/"
    seen: dict[str, bool] = {}
    for k, n in st.vfs.items():
        if k != p and k.startswith(prefix):
            rest = k[len(prefix):]
            name = rest.split("/", 1)[0]
            if not name:
                continue
            is_dir = "/" in rest or (isinstance(n, dict) and n.get("type") == "dir")
            seen[name] = seen.get(name, False) or is_dir
    try:
        from .lw_core import bulk
        for b in bulk(st):
            if b != p and b.startswith(prefix):
                seen[b[len(prefix):].split("/", 1)[0]] = True
    except Exception:  # noqa: BLE001
        pass
    if st.is_dir(p) and p == "/":
        for d in ("bin", "boot", "dev", "etc", "home", "opt", "proc", "root", "run", "srv", "sys", "tmp", "usr", "var", "mnt", "lib", "media"):
            seen.setdefault(d, True)
    return sorted(seen.items())


def _path_candidates(shell, word: str, dirs_only: bool = False, exec_only: bool = False) -> list[str]:
    home = f"/home/{shell.state.current_user}" if shell.state.current_user != "root" else "/root"
    w = word
    tilde = False
    if w == "~" or w.startswith("~/"):
        w = home + w[1:]
        tilde = True
    directory, _, base = w.rpartition("/")
    if "/" in w and directory == "":
        directory = "/"
    cands = []
    for name, is_dir in _dir_children(shell, directory or ""):
        if not name.startswith(base):
            continue
        if name.startswith(".") and not base.startswith("."):
            continue
        if dirs_only and not is_dir:
            continue
        full = (directory.rstrip("/") + "/" if directory else "") + name
        if tilde and full.startswith(home):
            full = "~" + full[len(home):]
        cands.append(full + ("/" if is_dir else ""))
    return cands


def _units(shell) -> list[str]:
    names = {f"{n}.service" for n in shell.state.services}
    for k in shell.state.vfs:
        m = re.fullmatch(r"/(?:etc|usr/lib)/systemd/system/([^/]+\.(?:service|timer|socket|target))", k)
        if m:
            names.add(m.group(1))
    return sorted(names)


def _tree_candidates(cmd: str, words: list[str], cur: str) -> list[str]:
    """Candidates for `cur` after `words` (what follows the program name)."""
    node = TREES[cmd]
    if cur.startswith("-"):
        return [f for f in TREE_FLAGS[cmd] if f.startswith(cur)]
    for word in words:
        if isinstance(node, dict) and word in node:
            node = node[word]
        elif not word.startswith("-") and not isinstance(node, dict):
            return []              # past the last level: names and files
    return [w for w in node if w.startswith(cur)]


def complete(shell, buf: str) -> tuple[list[str], str]:
    """(candidates as full replacement words, the partial word being completed).  Candidates end with '/' for directories."""
    own = getattr(shell, "complete_line", None)
    if own is not None:
        return own(buf)
    toks, new_word = _split_tokens(buf)
    if new_word:
        toks.append("")
    if not toks:
        return [], ""
    cur = toks[-1]
    # a command position follows ; && || | and `sudo`
    seg = re.split(r"(?:;|&&|\|\||\|)", buf)[-1]
    stoks, snew = _split_tokens(seg)
    if snew:
        stoks.append("")
    while stoks and stoks[0] == "sudo" and len(stoks) > 1:
        stoks = stoks[1:] if not stoks[1].startswith("-") else stoks[1:]
    idx = len(stoks) - 1
    cmd = stoks[0] if stoks else ""
    if idx == 0:
        if cur.startswith(("/", "./", "../", "~")):
            return _path_candidates(shell, cur, exec_only=True), cur
        return [c for c in command_names(shell) if c.startswith(cur)], cur
    if cur.startswith("$") and not cur.startswith("$("):
        return [f"${k}" for k in sorted(shell.state.env) if f"${k}".startswith(cur)], cur
    if cmd in CMD_ARG and idx == 1 and not cur.startswith("-"):
        return [c for c in command_names(shell) if c.startswith(cur)], cur
    if cmd in TREES:
        hits = _tree_candidates(cmd, stoks[1:-1], cur)
        if hits:
            return hits, cur
    if cmd == "systemctl":
        pos = [t for t in stoks[1:-1] if not t.startswith("-")]
        if cur.startswith("-"):
            return [o for o in ("--now", "--no-pager", "--failed", "--all", "--user", "--system", "--full", "-l", "-a", "-t", "--type=", "--state=") if o.startswith(cur)], cur
        if not pos:
            return [v for v in SYSTEMCTL_VERBS if v.startswith(cur)], cur
        if pos[0] in UNIT_VERBS:
            return [u for u in _units(shell) if u.startswith(cur)], cur
        return [], cur
    if cmd == "journalctl" and len(stoks) >= 3 and stoks[-2] in ("-u", "--unit"):
        return [u for u in _units(shell) if u.startswith(cur)], cur
    if cmd in USER_ARG_CMDS and not cur.startswith("-"):
        return sorted(u for u in shell.state.users if u.startswith(cur)), cur
    if cmd in ("chown",) and idx == 1 and not cur.startswith("-"):
        user, _, grp = cur.partition(":")
        if ":" in cur:
            return [f"{user}:{g}" for g in sorted(shell.state.groups) if g.startswith(grp)], cur
        return sorted(u for u in shell.state.users if u.startswith(cur)), cur
    if cmd in GROUP_ARG_CMDS and not cur.startswith("-"):
        return sorted(g for g in shell.state.groups if g.startswith(cur)), cur
    if cmd in ("service",) and idx == 1:
        return [n for n in sorted(shell.state.services) if n.startswith(cur)], cur
    if cmd in WORDS and WORDS[cmd]:
        if cmd in SUBCOMMANDS and idx == 1 and not cur.startswith(("/", ".", "~")):
            return [w for w in WORDS[cmd] if w.startswith(cur)], cur
        if cur.startswith("-"):
            hits = [w for w in WORDS[cmd] if w.startswith(cur)]
            if hits:
                return hits, cur
    if cmd in ("ssh", "scp", "ping", "curl", "wget") and not cur.startswith(("/", ".", "~")):
        hosts = sorted({h for h in re.findall(r"\s([A-Za-z][\w.-]+)\s*$", (shell.state.read_file("/etc/hosts") or ""), re.M)})
        cand = [h for h in hosts if h.startswith(cur)]
        if cand:
            return cand, cur
    return _path_candidates(shell, cur, dirs_only=cmd in DIR_ONLY), cur


def _common_prefix(items: list[str]) -> str:
    if not items:
        return ""
    a, b = min(items), max(items)
    i = 0
    while i < len(a) and i < len(b) and a[i] == b[i]:
        i += 1
    return a[:i]


def _escape(word: str) -> str:
    return re.sub(r"([ \t'\"\\&;()<>|*?\[\]$`!#])", r"\\\1", word)


def tab_complete(shell, buf: str, second: bool, columns: int = 80) -> dict:
    """Result: {"buffer": new buffer, "list": text to print before redrawing or None, "bell": bool}."""
    try:
        cands, partial = complete(shell, buf)
    except Exception:  # noqa: BLE001 - completion must never break the terminal
        return {"buffer": buf, "list": None, "bell": True}
    cands = sorted(set(cands))
    if not cands:
        return {"buffer": buf, "list": None, "bell": True}
    raw = re.search(r"(\S*)$", buf).group(1)
    escape = getattr(shell, "escape_word", _escape)
    head = buf[: len(buf) - len(raw)]
    if len(cands) == 1:
        c = cands[0]
        suffix = "" if c.endswith("/") or c.endswith("=") else " "
        return {"buffer": head + escape(c) + suffix, "list": None, "bell": False}
    prefix = _common_prefix(cands)
    if len(prefix) > len(partial):
        return {"buffer": head + escape(prefix), "list": None, "bell": False}
    if not second:
        return {"buffer": buf, "list": None, "bell": True}
    width = max(len(c) for c in cands) + 2
    cols = max(1, columns // width)
    rows = []
    per = -(-len(cands) // cols)
    for r in range(per):
        rows.append("".join(cands[r + k * per].ljust(width) for k in range(cols) if r + k * per < len(cands)).rstrip())
    return {"buffer": buf, "list": "\n".join(rows), "bell": False}


# --------------------------------------------------------------------------- history
def _history_file(shell) -> str:
    state = shell.state
    account = getattr(state, "users", {}).get(getattr(state, "current_user", ""))
    return (account.home if account else "/root").rstrip("/") + "/.bash_history"


def _file_history(shell) -> list[str]:
    read = getattr(shell.state, "read_file", None)
    text = read(_history_file(shell)) if read else None
    return [ln for ln in (text or "").splitlines() if ln.strip()][-1000:]


def hist(shell) -> list[str]:
    """The session's history, started from ~/.bash_history as bash does."""
    store = shell.state.__dict__
    if "history" not in store:
        store["history"] = _file_history(shell)
    return store["history"]


def save_history(shell) -> None:
    lines = hist(shell)[-1000:]
    if lines:
        shell.state.write_file(_history_file(shell), "\n".join(lines) + "\n")


def record_history(shell, line: str) -> None:
    h = hist(shell)
    if line.strip() and not line.startswith(" "):
        if not h or h[-1] != line:
            h.append(line)
        if len(h) > 1000:
            del h[:100]


def expand_history(shell, line: str) -> tuple[str, bool, Optional[str]]:
    """Returns (new line, whether it changed, error message).  Single-quoted text is never expanded."""
    h = hist(shell)
    if "!" not in line and not line.startswith("^"):
        return line, False, None
    if line.startswith("^") and line.count("^") >= 2:
        _, old, new, *_ = line.split("^", 3) + [""]
        if not h:
            return line, False, "bash: !!: event not found"
        prev = h[-1]
        if old not in prev:
            return line, False, f"bash: :s^{old}^{new}: substitution failed"
        return prev.replace(old, new, 1), True, None
    out = []
    i = 0
    changed = False
    inq = False
    while i < len(line):
        ch = line[i]
        if ch == "'":
            inq = not inq
        if ch == "!" and not inq and i + 1 < len(line) and line[i + 1] not in " \t=)":
            rest = line[i + 1:]
            m = re.match(r"!|-?\d+|\$|\*|\?[^?\s]+\??|[A-Za-z_./][^\s;&|]*", rest)
            if not m:
                out.append(ch)
                i += 1
                continue
            tok = m.group(0)
            repl = None
            if tok == "!":
                repl = h[-1] if h else None
            elif tok.lstrip("-").isdigit():
                n = int(tok)
                if tok.startswith("-"):
                    repl = h[n] if -n <= len(h) and n < 0 else None
                else:
                    repl = h[n - 1] if 1 <= n <= len(h) else None
            elif tok == "$":
                last = shlex.split(h[-1]) if h else []
                repl = last[-1] if last else None
            elif tok == "*":
                last = shlex.split(h[-1]) if h else []
                repl = " ".join(last[1:]) if last else None
            elif tok.startswith("?"):
                needle = tok.strip("?")
                repl = next((c for c in reversed(h) if needle in c), None)
            else:
                repl = next((c for c in reversed(h) if c.startswith(tok)), None)
            if repl is None:
                return line, False, f"bash: !{tok}: event not found"
            out.append(repl)
            i += 1 + len(tok)
            changed = True
            continue
        out.append(ch)
        i += 1
    return "".join(out), changed, None


def cmd_history(shell, p: list[str]) -> str:
    h = hist(shell)
    args = p[1:]
    if args and args[0] == "-c":
        h.clear()
        return ""
    if args and args[0] == "-d" and len(args) > 1 and args[1].isdigit():
        n = int(args[1])
        if 1 <= n <= len(h):
            del h[n - 1]
            return ""
        return f"bash: history: {n}: history position out of range"
    if args and args[0] in ("-w", "-a"):
        save_history(shell)
        return ""
    if args and args[0] in ("-r", "-n"):
        h.extend(ln for ln in _file_history(shell) if ln not in h)
        return ""
    if args and not args[0].isdigit():
        return f"bash: history: {args[0]}: numeric argument required"
    start = max(0, len(h) - int(args[0])) if args else 0
    return "\n".join(f"{i + 1:>5}  {c}" for i, c in enumerate(h) if i >= start)


# --------------------------------------------------------------------------- su sessions
def push_session(state, login: bool) -> None:
    """Remember who and where we were, so `exit` returns there."""
    state.__dict__.setdefault("su_stack", []).append([state.current_user, state.cwd, login])


def pop_session(state) -> Optional[str]:
    """Return to the shell `su` was run from: the word bash prints, or None when there is none."""
    stack = state.__dict__.get("su_stack")
    if not stack:
        return None
    user, cwd, login = stack.pop()
    state.set_prompt_user(user)
    state.cwd = cwd
    return "logout" if login else "exit"


def switch_user(state, target: str, login: bool) -> bool:
    if target not in state.users:
        return False
    push_session(state, login)
    cwd = state.cwd
    state.set_prompt_user(target)
    if not login:
        state.cwd = cwd
    return True


def run_as(shell, user: str, line: str) -> str:
    """One `sudo` command as `user`. A `su` started inside it stays open, and `exit` returns to the caller."""
    state = shell.state
    previous, depth = state.current_user, len(state.__dict__.get("su_stack", []))
    state.current_user = user
    try:
        return shell.run(line)
    finally:
        stack = state.__dict__.get("su_stack", [])
        if len(stack) > depth:
            stack[depth][0] = previous
        else:
            state.current_user = previous


# --------------------------------------------------------------------------- jobs
@dataclass
class FgWait:
    """The terminal is held by a foreground command until `duration` seconds pass (None = until Ctrl-C)."""
    cmd: str
    duration: Optional[float] = None
    job_id: Optional[int] = None
    started: float = field(default_factory=lambda: time.time())  # the clock of the moment, not of import


def jobs(shell) -> list[dict]:
    return shell.state.__dict__.setdefault("jobs", [])


def _notices(shell) -> list[str]:
    return shell.state.__dict__.setdefault("job_notices", [])


def _sleep_seconds(cmd: str) -> Optional[float]:
    m = re.fullmatch(r"\s*sleep\s+((?:\d+(?:\.\d+)?[smhd]?\s*)+)", cmd)
    if not m:
        return None
    total = 0.0
    for tok in m.group(1).split():
        mm = re.fullmatch(r"(\d+(?:\.\d+)?)([smhd]?)", tok)
        total += float(mm.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[mm.group(2)]
    return total


def _is_long(cmd: str) -> bool:
    base = cmd.split()[0].rsplit("/", 1)[-1] if cmd.split() else ""
    if base == "sleep":
        return True
    if base in ("tail", "journalctl") and re.search(r"\s-\w*[fF]\b|--follow", cmd):
        return True
    if base in ("watch", "top", "htop", "yes", "tcpdump", "vmstat", "iostat", "nc", "ncat"):
        return True
    if base == "ping" and " -c" not in cmd:
        return True
    return "http.server" in cmd


def _tick(shell) -> None:
    """Finish sleep jobs whose time is up; queue the `Done` notices."""
    now = time.time()
    for j in list(jobs(shell)):
        if j["status"] == "Running" and j.get("duration") is not None and now - j["started"] >= j["duration"]:
            j["status"] = "Done"
            _kill_proc(shell, j["pid"])
            _notices(shell).append(_job_line(j, 0))


def _kill_proc(shell, pid: int) -> None:
    shell.state.processes = [p for p in shell.state.processes if p.pid != pid]


def _marker(shell, j: dict) -> str:
    live = [x for x in jobs(shell) if x["status"] in ("Running", "Stopped")]
    if not live or j not in live:
        return " "
    cur = live[-1]
    prev = live[-2] if len(live) > 1 else None
    return "+" if j is cur else "-" if j is prev else " "


def _job_line(j: dict, marker_state, with_pid: bool = False, shell=None) -> str:
    mk = _marker(shell, j) if shell is not None else "+"
    status = {"Running": "Running", "Stopped": "Stopped", "Done": "Done", "Terminated": "Terminated"}[j["status"]]
    amp = " &" if j["status"] == "Running" else ""
    pid = f"{j['pid']} " if with_pid else ""
    return f"[{j['id']}]{mk}  {pid}{status:<24}{j['cmd']}{amp}"


def _next_id(shell) -> int:
    live = [j["id"] for j in jobs(shell) if j["status"] in ("Running", "Stopped")]
    return (max(live) + 1) if live else 1


def start_background(shell, cmd: str) -> str:
    from .rhel_os import SimProcess
    _tick(shell)
    cmd = cmd.strip()
    st = shell.state
    st.pid_counter = max(getattr(st, "pid_counter", 900), 900) + 3
    pid = st.pid_counter
    jid = _next_id(shell)
    if _is_long(cmd):
        dur = _sleep_seconds(cmd)
        st.processes.append(SimProcess(pid, st.current_user, 0.0, 0.1, cmd))
        jobs(shell).append({"id": jid, "pid": pid, "cmd": cmd, "status": "Running", "started": time.time(), "duration": dur})
        return f"[{jid}] {pid}"
    out = shell.run(cmd)
    j = {"id": jid, "pid": pid, "cmd": cmd, "status": "Done", "started": time.time(), "duration": 0}
    _notices(shell).append(_job_line(j, 0, shell=None))
    return f"[{jid}] {pid}" + (f"\n{out}" if out else "")


def pop_notices(shell) -> str:
    _tick(shell)
    n = _notices(shell)
    if not n:
        return ""
    text = "\n".join(n)
    n.clear()
    # forget finished jobs once reported
    shell.state.__dict__["jobs"] = [j for j in jobs(shell) if j["status"] in ("Running", "Stopped")]
    return text


def _find_job(shell, spec: Optional[str]) -> Optional[dict]:
    live = [j for j in jobs(shell) if j["status"] in ("Running", "Stopped")]
    if not live:
        return None
    if not spec or spec in ("%", "%%", "%+"):
        return live[-1]
    if spec == "%-":
        return live[-2] if len(live) > 1 else None
    m = re.fullmatch(r"%?(\d+)", spec)
    if m:
        return next((j for j in live if j["id"] == int(m.group(1))), None)
    if spec.startswith("%"):
        s = spec[1:].lstrip("?")
        return next((j for j in reversed(live) if j["cmd"].startswith(s) or s in j["cmd"]), None)
    return None


def cmd_jobs(shell, p: list[str]) -> str:
    _tick(shell)
    flags = "".join(a for a in p[1:] if a.startswith("-"))
    lines = []
    for j in jobs(shell):
        if j["status"] in ("Running", "Stopped"):
            if "p" in flags:
                lines.append(str(j["pid"]))
            else:
                lines.append(_job_line(j, 0, with_pid="l" in flags, shell=shell))
    return "\n".join(lines)


def cmd_fg(shell, p: list[str]) -> str:
    _tick(shell)
    j = _find_job(shell, p[1] if len(p) > 1 else None)
    if j is None:
        shell.state.last_exit_code = 1
        return f"bash: fg: {p[1] if len(p) > 1 else 'current'}: no such job"
    j["status"] = "Running"
    elapsed = time.time() - j["started"]
    remaining = None if j.get("duration") is None else max(0.0, j["duration"] - elapsed)
    shell.state.__dict__["pending_fg"] = FgWait(j["cmd"], remaining, j["id"])
    return j["cmd"]


def cmd_bg(shell, p: list[str]) -> str:
    _tick(shell)
    j = _find_job(shell, p[1] if len(p) > 1 else None)
    if j is None:
        shell.state.last_exit_code = 1
        return f"bash: bg: {p[1] if len(p) > 1 else 'current'}: no such job"
    if j["status"] == "Running":
        return f"bash: bg: job {j['id']} already in background"
    j["status"] = "Running"
    j["started"] = time.time() - (j.get("done_so_far") or 0)
    return f"[{j['id']}]{_marker(shell, j)} {j['cmd']} &"


def cmd_wait(shell, p: list[str]) -> str:
    _tick(shell)
    running = [j for j in jobs(shell) if j["status"] == "Running"]
    if not running:
        return ""
    ends = [max(0.0, j["duration"] - (time.time() - j["started"])) for j in running if j.get("duration") is not None]
    shell.state.__dict__["pending_fg"] = FgWait("wait", max(ends) if len(ends) == len(running) else None, None)
    return ""


def cmd_disown(shell, p: list[str]) -> str:
    j = _find_job(shell, p[1] if len(p) > 1 and not p[1].startswith("-") else None)
    if j is None:
        return "bash: disown: current: no such job"
    shell.state.__dict__["jobs"] = [x for x in jobs(shell) if x is not j]
    return ""


def kill_job(shell, p: list[str]) -> Optional[str]:
    """`kill %1`, `kill -9 %sleep`: returns output when the line addresses jobs, else None."""
    specs = [a for a in p[1:] if a.startswith("%")]
    if not specs:
        return None
    sig = next((a for a in p[1:] if a.startswith("-")), "-TERM")
    out = []
    for s in specs:
        j = _find_job(shell, s)
        if j is None:
            out.append(f"bash: kill: {s}: no such job")
            continue
        if sig.upper() in ("-STOP", "-TSTP", "-19", "-20"):
            j["status"] = "Stopped"
            j["done_so_far"] = time.time() - j["started"]
            _notices(shell).append(_job_line(j, 0, shell=shell))
        elif sig.upper() in ("-CONT", "-18"):
            j["status"] = "Running"
        else:
            j["status"] = "Terminated"
            _kill_proc(shell, j["pid"])
            _notices(shell).append(_job_line(j, 0, shell=None))
    return "\n".join(out)


def stop_foreground(shell, fg: FgWait) -> str:
    """Ctrl-Z on a foreground wait: becomes a stopped job."""
    from .rhel_os import SimProcess
    jid = fg.job_id
    j = next((x for x in jobs(shell) if x["id"] == jid), None) if jid else None
    st = shell.state
    if j is None:
        st.pid_counter = max(getattr(st, "pid_counter", 900), 900) + 3
        j = {"id": _next_id(shell), "pid": st.pid_counter, "cmd": fg.cmd, "status": "Stopped", "started": fg.started,
             "duration": fg.duration and (fg.duration + (time.time() - fg.started))}
        st.processes.append(SimProcess(j["pid"], st.current_user, 0.0, 0.1, fg.cmd))
        jobs(shell).append(j)
    j["status"] = "Stopped"
    j["done_so_far"] = time.time() - j["started"]
    return _job_line(j, 0, shell=shell)


def interrupt_foreground(shell, fg: FgWait) -> None:
    j = next((x for x in jobs(shell) if x["id"] == fg.job_id), None) if fg.job_id else None
    if j is not None:
        j["status"] = "Terminated"
        _kill_proc(shell, j["pid"])
        shell.state.__dict__["jobs"] = [x for x in jobs(shell) if x is not j]


def foreground_spec(shell, line: str) -> Optional[FgWait]:
    """A typed line that keeps the terminal busy: `sleep N`, `tail -f`, `journalctl -f`, `watch`, `top`."""
    cmd = line.strip()
    if not cmd or re.search(r"(?<![&|])&\s*$", cmd) or re.search(r"[;|&]|&&|\|\|", cmd):
        return None
    if cmd.startswith("sudo "):
        cmd = cmd[5:]
    dur = _sleep_seconds(cmd)
    if dur is not None:
        return FgWait(cmd, dur)
    base = cmd.split()[0].rsplit("/", 1)[-1]
    if base in ("tail", "journalctl") and re.search(r"\s-\w*[fF]\b|--follow", cmd):
        return FgWait(cmd, None)
    if base in ("watch", "top", "htop"):
        if base in ("top",) and re.search(r"\s-\w*b", cmd):
            return None
        return FgWait(cmd, None)
    return None


def take_pending_fg(shell) -> Optional[FgWait]:
    return shell.state.__dict__.pop("pending_fg", None)
