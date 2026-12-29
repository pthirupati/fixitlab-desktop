"""The control-node shell of the AWX training model: ansible-playbook, ansible (ad hoc), ansible-inventory, ansible-vault,
ansible-galaxy and ansible-doc, plus the handful of shell commands needed to work with them (pwd, cd, ls, cat, echo > file, rm, git).

It is a parser and a driver, not a shell: no pipes, no scripts. Every command runs against the SAME state the AWX console shows:
the project checkouts, the AWX inventories, the credentials (key files appear under ~/.ssh/<credential name>) and the managed nodes.
`ansible-playbook` runs through `awx_runner.Run`, exactly like a job, but leaves no job in the history. Local edits live in a working
tree overlay on top of the last synced checkout until `git push` commits them to the project's repository.
"""

from __future__ import annotations

import fnmatch
import json
import posixpath
import re
import shlex
from typing import Any

import yaml

from . import awx_galaxy, awx_ops, awx_runner, awx_vault

HOME = "/home/runner"
PROJ_ROOT = "/runner/projects"
INV_ROOT = "/runner/inventory"
MAX_FILE = 20000
MAX_OVERLAY = 60
MAX_LINES = 2500
VERSION = "[core 2.16.3]"

LIMITS = [
    "The control-node shell is a training model: ansible-playbook, ansible, ansible-inventory, ansible-vault, ansible-galaxy and ansible-doc "
    "plus pwd, cd, ls, cat, echo > file, rm and git status/add/commit/push/pull. No pipes, scripts, editors or prompts (use "
    "--vault-password-file and --become-password-file instead of -K / --ask-vault-pass).",
    "Runs use the last synced project checkout plus your local working-tree changes; `git push` commits them to the project's repository "
    "and you still sync the project before a job template sees them.",
]

DOC = {
    "ping": "Try to connect to host, verify a usable python and return pong on success.",
    "debug": "Print statements during execution.", "set_fact": "Set host variable(s) and fact(s).", "assert": "Asserts given expressions are true.",
    "fail": "Fail with custom message.", "dnf": "Manages packages with the dnf package manager.", "apt": "Manages apt packages.",
    "service": "Manage services.", "copy": "Copy files to remote locations.", "template": "Template a file out to a target host.",
    "file": "Manage files and file properties.", "lineinfile": "Manage lines in text files.", "command": "Execute commands on targets.",
    "shell": "Execute shell commands on targets.", "stat": "Retrieve file or file system status.", "setup": "Gathers facts about remote hosts.",
    "user": "Manage user accounts.", "reboot": "Reboot a machine.", "wait_for": "Waits for a condition before continuing.",
    "blockinfile": "Insert/update/remove a text block surrounded by marker lines.", "replace": "Replace all instances of a particular string in a file using a back-referenced regular expression.",
    "group": "Add or remove groups.", "cron": "Manage cron.d and crontab entries.", "sysctl": "Manage entries in sysctl.conf.",
    "hostname": "Manage hostname.", "firewalld": "Manage arbitrary ports/services with firewalld.", "uri": "Interacts with webservices.",
    "slurp": "Slurps a file from remote nodes.", "find": "Return a list of files based on specific criteria.", "raw": "Executes a low-down and dirty command.",
    "pause": "Pause playbook execution.", "timezone": "Configure timezone setting.", "package_facts": "Package information as facts.",
    "service_facts": "Return service state information as fact data.", "async_status": "Obtain status of asynchronous task.",
    "getent": "A wrapper to the unix getent utility.", "meta": "Execute Ansible 'actions'.",
}

PB_SPEC = {
    "-i": ("inventory", 1, True), "--inventory": ("inventory", 1, True), "--inventory-file": ("inventory", 1, True),
    "-l": ("limit", 1, False), "--limit": ("limit", 1, False), "-t": ("tags", 1, True), "--tags": ("tags", 1, True),
    "--skip-tags": ("skip_tags", 1, True), "-C": ("check", 0, False), "--check": ("check", 0, False), "-D": ("diff", 0, False),
    "--diff": ("diff", 0, False), "-e": ("extra", 1, True), "--extra-vars": ("extra", 1, True), "--start-at-task": ("start_at", 1, False),
    "--step": ("step", 0, False), "--syntax-check": ("syntax", 0, False), "--list-tasks": ("list_tasks", 0, False),
    "--list-hosts": ("list_hosts", 0, False), "--list-tags": ("list_tags", 0, False), "-v": ("verbose", 0, False), "--verbose": ("verbose", 0, False),
    "-b": ("become", 0, False), "--become": ("become", 0, False), "--become-user": ("become_user", 1, False), "--become-method": ("become_method", 1, False),
    "-K": ("ask_become", 0, False), "--ask-become-pass": ("ask_become", 0, False), "--become-password-file": ("become_file", 1, False),
    "--become-pass-file": ("become_file", 1, False), "-k": ("ask_pass", 0, False), "--ask-pass": ("ask_pass", 0, False),
    "--connection-password-file": ("conn_file", 1, False), "-u": ("user", 1, False), "--user": ("user", 1, False),
    "--private-key": ("key", 1, False), "--key-file": ("key", 1, False), "--vault-id": ("vault_id", 1, True),
    "--vault-password-file": ("vault_file", 1, True), "--vault-pass-file": ("vault_file", 1, True), "-J": ("ask_vault", 0, False),
    "--ask-vault-pass": ("ask_vault", 0, False), "--ask-vault-password": ("ask_vault", 0, False), "-f": ("forks", 1, False), "--forks": ("forks", 1, False),
    "-T": ("timeout", 1, False), "--timeout": ("timeout", 1, False), "--force-handlers": ("force_handlers", 0, False),
    "--flush-cache": ("flush", 0, False), "--version": ("version", 0, False), "-h": ("help", 0, False), "--help": ("help", 0, False),
    "-c": ("connection", 1, False), "--connection": ("connection", 1, False), "--ssh-common-args": ("ssh_args", 1, False),
    "-M": ("module_path", 1, False), "--module-path": ("module_path", 1, False), "--ssh-extra-args": ("ssh_args", 1, False),
}
ADHOC_SPEC = {**{k: v for k, v in PB_SPEC.items() if k not in ("--start-at-task", "--step", "--syntax-check", "--list-tasks", "--list-tags", "--force-handlers",
                                                                 "-t", "--tags", "--skip-tags")},
              "-m": ("module", 1, False), "--module-name": ("module", 1, False), "-a": ("args", 1, False), "--args": ("args", 1, False),
              "-o": ("oneline", 0, False), "--one-line": ("oneline", 0, False), "-B": ("async_s", 1, False), "--background": ("async_s", 1, False),
              "-P": ("poll", 1, False), "--poll": ("poll", 1, False), "-t": ("tree", 1, False), "--tree": ("tree", 1, False)}
INV_SPEC = {"-i": ("inventory", 1, True), "--inventory": ("inventory", 1, True), "--list": ("list", 0, False), "--graph": ("graph", 0, False),
            "--host": ("host", 1, False), "-y": ("yaml", 0, False), "--yaml": ("yaml", 0, False), "--toml": ("toml", 0, False),
            "--vars": ("vars", 0, False), "--export": ("export", 0, False), "--output": ("output", 1, False), "-e": ("extra", 1, True),
            "--extra-vars": ("extra", 1, True), "-v": ("verbose", 0, False), "--limit": ("limit", 1, False), "-l": ("limit", 1, False),
            "--version": ("version", 0, False), "-h": ("help", 0, False), "--help": ("help", 0, False), "--vault-password-file": ("vault_file", 1, True)}
VAULT_SPEC = {"--vault-password-file": ("vault_file", 1, True), "--vault-pass-file": ("vault_file", 1, True), "--vault-id": ("vault_id", 1, True),
              "--new-vault-password-file": ("new_file", 1, False), "--new-vault-id": ("new_id", 1, False), "--encrypt-vault-id": ("enc_id", 1, False),
              "--name": ("name", 1, True), "-n": ("name", 1, True), "--output": ("output", 1, False), "--ask-vault-pass": ("ask_vault", 0, False),
              "--ask-vault-password": ("ask_vault", 0, False), "--version": ("version", 0, False), "-h": ("help", 0, False), "--help": ("help", 0, False),
              "--prompt": ("prompt", 0, False), "--stdin-name": ("stdin_name", 1, False), "-J": ("ask_vault", 0, False)}
GALAXY_SPEC = {"-r": ("req", 1, False), "--role-file": ("req", 1, False), "-p": ("path", 1, False), "--roles-path": ("path", 1, False),
               "--force": ("force", 0, False), "-f": ("force", 0, False), "-v": ("verbose", 0, False), "--ignore-errors": ("ignore", 0, False),
               "-i": ("ignore", 0, False), "--version": ("version", 0, False), "-h": ("help", 0, False), "--help": ("help", 0, False),
               "--collections-path": ("cpath", 1, False), "-n": ("no_deps", 0, False), "--no-deps": ("no_deps", 0, False)}
DOC_SPEC = {"-l": ("list", 0, False), "--list": ("list", 0, False), "-s": ("snippet", 0, False), "--snippet": ("snippet", 0, False),
            "-F": ("fqcn", 0, False), "--list_files": ("fqcn", 0, False), "-j": ("json", 0, False), "--json": ("json", 0, False),
            "-t": ("type", 1, False), "--type": ("type", 1, False), "--version": ("version", 0, False), "-h": ("help", 0, False), "--help": ("help", 0, False),
            "-v": ("verbose", 0, False)}


class CliError(Exception):
    def __init__(self, lines: list[str], rc: int = 1) -> None:
        super().__init__(lines[0] if lines else "")
        self.lines, self.rc = lines, rc


def _red(t: str) -> str:
    return f"\x1b[31m{t}\x1b[0m"


def _warn(t: str) -> str:
    return f"\x1b[33m{t}\x1b[0m"


def parse_args(prog: str, argv: list[str], spec: dict) -> tuple[dict, list[str]]:
    """argparse-flavoured parsing: --long, --long=value, -x value, -xvalue, bundled short flags (-vvv, -bK). Raises CliError like argparse."""
    opts: dict = {"verbose": 0}
    pos: list[str] = []
    i = 0
    unknown: list[str] = []
    while i < len(argv):
        a = argv[i]
        i += 1
        if a == "--":
            pos += argv[i:]
            break
        if a.startswith("--"):
            name, eq, val = a.partition("=")
            if name not in spec:
                unknown.append(a)
                continue
            dest, nargs, multi = spec[name]
            if nargs:
                if not eq:
                    if i >= len(argv):
                        raise CliError([f"usage: {prog} [options]", f"{prog}: error: argument {name}: expected one argument"], 2)
                    val = argv[i]
                    i += 1
                _put(opts, dest, val, multi)
            else:
                opts[dest] = True
        elif a.startswith("-") and len(a) > 1:
            j = 1
            while j < len(a):
                flag = "-" + a[j]
                j += 1
                if flag not in spec:
                    unknown.append(flag)
                    continue
                dest, nargs, multi = spec[flag]
                if nargs:
                    val = a[j:] if j < len(a) else None
                    if val is None:
                        if i >= len(argv):
                            raise CliError([f"usage: {prog} [options]", f"{prog}: error: argument {flag}: expected one argument"], 2)
                        val = argv[i]
                        i += 1
                    _put(opts, dest, val, multi)
                    break
                if dest == "verbose":
                    opts["verbose"] = opts.get("verbose", 0) + 1
                else:
                    opts[dest] = True
        else:
            pos.append(a)
    if unknown:
        raise CliError([f"usage: {prog} [options]", f"{prog}: error: unrecognized arguments: {' '.join(unknown)}"], 2)
    return opts, pos


def _put(opts: dict, dest: str, val: str, multi: bool) -> None:
    if multi:
        opts.setdefault(dest, []).append(val)
    else:
        opts[dest] = val


def version_lines(prog: str) -> list[str]:
    return [f"{prog} {VERSION}", "  config file = None", "  configured module search path = ['/runner/.ansible/plugins/modules', '/usr/share/ansible/plugins/modules']",
            "  ansible python module location = /usr/lib/python3.11/site-packages/ansible",
            "  ansible collection location = /runner/.ansible/collections:/usr/share/ansible/collections",
            f"  executable location = /usr/bin/{prog}", "  python version = 3.11.7 (main) [GCC 13.2.1] (/usr/bin/python3)",
            "  jinja version = 3.1.3", "  libyaml = True"]


class Shell:
    def __init__(self, state: dict) -> None:
        self.s = state
        self.c = state.setdefault("cli", {})
        self.c.setdefault("cwd", "/runner/project")
        self.c.setdefault("overlay", {})
        self.c.setdefault("home", {})
        self.c.setdefault("collections", [])
        self.c.setdefault("staged", [])

    # ---- the virtual file system --------------------------------------------------------------
    def projects(self) -> list[dict]:
        return list(self.s.get("projects") or [])

    def default_project(self) -> dict | None:
        for jt in self.s.get("job_templates") or []:
            p = awx_ops.project_by(self.s, jt.get("project_id"))
            if p:
                return p
        ps = self.projects()
        return ps[0] if ps else None

    def abspath(self, path: str) -> str:
        path = path.strip()
        if path == "~" or path.startswith("~/"):
            path = HOME + path[1:]
        if not path.startswith("/"):
            path = posixpath.join(self.c["cwd"], path)
        path = posixpath.normpath(path)
        dp = self.default_project()
        if dp and (path == "/runner/project" or path.startswith("/runner/project/")):
            path = PROJ_ROOT + "/" + dp["name"] + path[len("/runner/project"):]
        return path

    def locate(self, ap: str) -> tuple[str, Any, str]:
        """(kind, project, relative path) with kind in project|home|ssh|inventory|dir|none."""
        if ap == PROJ_ROOT or ap == "/runner" or ap == "/" or ap == "/home" or ap == HOME or ap == INV_ROOT or ap == HOME + "/.ssh":
            return "dir", None, ap
        if ap.startswith(PROJ_ROOT + "/"):
            rest = ap[len(PROJ_ROOT) + 1:]
            name, _, rel = rest.partition("/")
            proj = next((p for p in self.projects() if p["name"] == name), None)
            return ("project", proj, rel) if proj else ("none", None, ap)
        if ap.startswith(HOME + "/.ssh/"):
            return "ssh", None, ap[len(HOME + "/.ssh/"):]
        if ap.startswith(HOME + "/"):
            return "home", None, ap[len(HOME) + 1:]
        if ap.startswith(INV_ROOT + "/"):
            return "inventory", None, ap[len(INV_ROOT) + 1:]
        return "none", None, ap

    def clone(self, proj: dict) -> dict[str, str]:
        """The synced checkout plus what was pushed since: a push never takes a change out of your own clone."""
        return {**(proj.get("files") or {}), **pushed_files(self.s, proj["id"])}

    def tree(self, proj: dict) -> dict[str, str]:
        files = self.clone(proj)
        for key, text in self.c["overlay"].items():
            pid, _, rel = key.partition(":")
            if str(pid) == str(proj["id"]):
                if text is None:
                    files.pop(rel, None)
                else:
                    files[rel] = text
        return files

    def read(self, ap: str) -> str | None:
        kind, proj, rel = self.locate(ap)
        if kind == "project":
            return self.tree(proj).get(rel)
        if kind == "home":
            return self.c["home"].get(rel)
        if kind == "inventory":
            inv = awx_ops.inventory_by(self.s, rel)
            return self.render_inventory_ini(inv) if inv else None
        if kind == "ssh":
            cred = next((c for c in self.s.get("credentials") or [] if c.get("name") == rel and c.get("kind") == "Machine"), None)
            return f"-----BEGIN OPENSSH PRIVATE" f" KEY-----\n(key material of credential {rel} is held by AWX and is never shown)\n-----END OPENSSH PRIVATE KEY-----\n" if cred else None
        return None

    def write(self, ap: str, text: str | None) -> None:
        kind, proj, rel = self.locate(ap)
        if text is not None and len(text) > MAX_FILE:
            raise CliError(["bash: file too large for the training shell"])
        if kind == "project":
            if len(self.c["overlay"]) >= MAX_OVERLAY and f"{proj['id']}:{rel}" not in self.c["overlay"]:
                raise CliError(["bash: too many modified files in the working tree"])
            if not rel or rel.endswith("/"):
                raise CliError([f"bash: {ap}: Is a directory"])
            key = f"{proj['id']}:{rel}"
            if text is not None and self.clone(proj).get(rel) == text:
                self.c["overlay"].pop(key, None)
            else:
                self.c["overlay"][key] = text
        elif kind == "home":
            if text is None:
                self.c["home"].pop(rel, None)
            elif len(self.c["home"]) >= 30:
                raise CliError(["bash: home directory is full"])
            else:
                self.c["home"][rel] = text
        else:
            raise CliError([f"bash: {ap}: Permission denied"])

    def listdir(self, ap: str) -> list[str] | None:
        kind, proj, rel = self.locate(ap)
        if kind == "dir":
            if ap == PROJ_ROOT:
                return sorted(p["name"] + "/" for p in self.projects())
            if ap == INV_ROOT:
                return sorted(i["name"] for i in self.s.get("inventories") or [])
            if ap == "/runner":
                return ["inventory/", "project/", "projects/"]
            if ap == HOME + "/.ssh":
                return sorted(c["name"] for c in self.s.get("credentials") or [] if c.get("kind") == "Machine")
            if ap == HOME:
                return sorted([".ssh/"] + [n for n in self.c["home"] if "/" not in n])
            return []
        if kind == "project":
            files = self.tree(proj)
            prefix = rel.rstrip("/") + "/" if rel else ""
            names = set()
            for path in files:
                if path.startswith(prefix):
                    head, slash, _ = path[len(prefix):].partition("/")
                    names.add(head + ("/" if slash else ""))
            if rel and not names and rel not in files:
                return None
            return sorted(names)
        if kind == "home":
            return sorted(n for n in self.c["home"] if n.startswith(rel.rstrip("/") + "/")) if rel else None
        return None

    def render_inventory_ini(self, inv: dict) -> str:
        built = awx_ops.build_inventory(self.s, inv)
        out = []
        ungrouped = [h for h, v in built["hosts"].items() if not v["groups"]]
        if ungrouped:
            out += [self._host_line(h, built["hosts"][h]) for h in ungrouped]
            out.append("")
        for g, spec in sorted(built["groups"].items()):
            out.append(f"[{g}]")
            out += [self._host_line(h, v) for h, v in built["hosts"].items() if g in v["groups"]]
            out.append("")
            if spec["children"]:
                out += [f"[{g}:children]"] + list(spec["children"]) + [""]
            if spec["vars"]:
                out += [f"[{g}:vars]"] + [f"{k}={v}" for k, v in spec["vars"].items()] + [""]
        return "\n".join(out).rstrip("\n") + "\n"

    @staticmethod
    def _host_line(name: str, spec: dict) -> str:
        return " ".join([name] + [f"{k}={v}" for k, v in (spec.get("vars") or {}).items()])

    # ---- entry point ----------------------------------------------------------------------------------
    def run(self, line: str) -> dict:
        line = (line or "").strip()
        if not line:
            return self.out([], 0)
        if len(line) > 2000:
            return self.out(["bash: command too long"], 1)
        try:
            redirect = None
            m = re.match(r"^(echo|printf)\s+(.*?)\s*(>>?)\s*(\S+)\s*$", line)
            if m and not re.search(r"""['"][^'"]*>[^'"]*['"]\s*$""", line):
                line, redirect = f"{m.group(1)} {m.group(2)}", (m.group(3), m.group(4))
            try:
                argv = shlex.split(line)
            except ValueError as exc:
                return self.out([f"bash: {exc}"], 2)
            if any(t in ("|", "&&", ";", "||") for t in argv):
                return self.out(["bash: pipes and command lists are not available in the training shell; run one command at a time"], 2)
            cmd, args = argv[0], argv[1:]
            handler = getattr(self, "cmd_" + cmd.replace("-", "_"), None)
            if handler is None:
                return self.out([f"bash: {cmd}: command not found"], 127)
            res = handler(args)
            lines, rc = res
            if redirect:
                if cmd not in ("echo", "printf"):
                    raise CliError(["bash: redirection is only available for echo"])
                target = self.abspath(redirect[1])
                prev = (self.read(target) or "") if redirect[0] == ">>" else ""
                self.write(target, prev + "\n".join(lines) + "\n")
                lines = []
            return self.out(lines, rc)
        except CliError as exc:
            return self.out(exc.lines, exc.rc)

    def out(self, lines: list[str], rc: int) -> dict:
        if len(lines) > MAX_LINES:
            lines = lines[:MAX_LINES] + [f"... output truncated at {MAX_LINES} lines"]
        return {"ok": True, "lines": lines, "rc": rc, "cwd": self.c["cwd"], "prompt": self.prompt()}

    def prompt(self) -> str:
        cwd = self.c["cwd"]
        dp = self.default_project()
        if dp and cwd.startswith(f"{PROJ_ROOT}/{dp['name']}"):
            cwd = "~/project" + cwd[len(f"{PROJ_ROOT}/{dp['name']}"):]
        elif cwd == HOME or cwd.startswith(HOME + "/"):
            cwd = "~" + cwd[len(HOME):]
        return f"runner@awx-control:{cwd}$"

    # ---- plain shell commands ------------------------------------------------------------------------
    def cmd_help(self, args):
        return ["Control node shell (training model). Commands:",
                "  ansible-playbook  ansible  ansible-inventory  ansible-vault  ansible-galaxy  ansible-doc",
                "  pwd  cd  ls  cat  echo TEXT > FILE  rm  git status|add|commit|push|pull  clear  help",
                "Paths: /runner/project is the default project's working tree, /runner/inventory/<name> shows an AWX inventory, ~/.ssh/<name> are your Machine credentials.",
                "Try:  ls   |   ansible-inventory --graph   |   ansible all -m ping   |   ansible-playbook site.yml --check"], 0

    def cmd_clear(self, args):
        return ["\x1b[2J"], 0

    def cmd_pwd(self, args):
        return [self.c["cwd"]], 0

    def cmd_whoami(self, args):
        return ["runner"], 0

    def cmd_hostname(self, args):
        return ["awx-control"], 0

    def cmd_cd(self, args):
        target = self.abspath(args[0] if args else "~")
        if self.listdir(target) is None or self.locate(target)[0] in ("none",):
            raise CliError([f"bash: cd: {args[0] if args else target}: No such file or directory"])
        self.c["cwd"] = target
        return [], 0

    def cmd_ls(self, args):
        paths = [a for a in args if not a.startswith("-")] or ["."]
        out: list[str] = []
        rc = 0
        for p in paths:
            ap = self.abspath(p)
            names = self.listdir(ap)
            if names is None:
                kind, _proj, _rel = self.locate(ap)
                if kind in ("project", "home", "inventory", "ssh") and self.read(ap) is not None:
                    out.append(p)
                    continue
                out.append(f"ls: cannot access '{p}': No such file or directory")
                rc = 2
                continue
            if len(paths) > 1:
                out.append(f"{p}:")
            out.append("  ".join(names))
        return out, rc

    def cmd_cat(self, args):
        out: list[str] = []
        rc = 0
        for p in [a for a in args if not a.startswith("-")]:
            text = self.read(self.abspath(p))
            if text is None:
                out.append(f"cat: {p}: No such file or directory")
                rc = 1
            else:
                out += text.rstrip("\n").split("\n") if text else []
        return out, rc

    def cmd_echo(self, args):
        return [" ".join(a for a in args if a != "-n")], 0

    def cmd_printf(self, args):
        return [(args[0] if args else "").replace("\\n", "\n")], 0

    def cmd_sed(self, args):
        """`sed [-i] 's/basic regex/replacement/[g]' file...`, the form used to edit a playbook or variables file."""
        flags = [a for a in args if a.startswith("-")]
        pos = [a for a in args if not a.startswith("-")]
        script = pos[0] if pos else ""
        parts = re.split(r"(?<!\\)" + re.escape(script[1]), script[2:]) if len(script) > 3 and script[0] == "s" else []
        if len(parts) != 3 or parts[2] not in ("", "g") or len(pos) < 2 or any(f != "-i" for f in flags):
            raise CliError(["sed: only `sed [-i] 's/old/new/[g]' FILE` is available in the training shell"], 1)
        old, new, every = parts
        delimiter = "\\" + script[1]
        # basic regular expressions: ( ) { } + ? | are ordinary characters unless escaped
        pattern = re.sub(r"\\.|[(){}+?|]", lambda m: m.group(0)[1] if m.group(0)[1:] and m.group(0)[1] in "(){}+?|"
                         else m.group(0) if len(m.group(0)) == 2 else "\\" + m.group(0), old.replace(delimiter, script[1]))
        repl = re.sub(r"(?<!\\)&", r"\\g<0>", new.replace(delimiter, script[1]))
        out = []
        for name in pos[1:]:
            target = self.abspath(name)
            text = self.read(target)
            if text is None:
                raise CliError([f"sed: can't read {name}: No such file or directory"], 2)
            try:
                lines = [re.sub(pattern, repl, line, count=0 if every else 1) for line in text.splitlines()]
            except re.error as exc:
                raise CliError([f"sed: -e expression #1: {exc}"], 1) from exc
            if "-i" in flags:
                self.write(target, "".join(f"{line}\n" for line in lines))
            else:
                out += lines
        return out, 0

    def cmd_rm(self, args):
        out, rc = [], 0
        for p in [a for a in args if not a.startswith("-")]:
            ap = self.abspath(p)
            if self.read(ap) is None:
                if "-f" not in args:
                    out.append(f"rm: cannot remove '{p}': No such file or directory")
                    rc = 1
                continue
            kind, proj, rel = self.locate(ap)
            if kind == "project":
                key = f"{proj['id']}:{rel}"
                if rel in (proj.get("files") or {}):
                    self.c["overlay"][key] = None
                else:
                    self.c["overlay"].pop(key, None)
            else:
                self.write(ap, None)
        return out, rc

    def cmd_git(self, args):
        sub = args[0] if args else ""
        kind, proj, _rel = self.locate(self.c["cwd"])
        proj = proj or self.default_project()
        if proj is None:
            raise CliError(["fatal: not a git repository (or any of the parent directories): .git"], 128)
        mine = {k.partition(":")[2]: v for k, v in self.c["overlay"].items() if k.partition(":")[0] == str(proj["id"])}
        branch = (proj.get("scm_branch") or "main")
        if sub == "status":
            out = [f"On branch {branch}"]
            if proj.get("out_of_date"):
                out.append("Your branch is behind its remote (sync the project in the AWX console).")
            staged = [p for p in mine if p in self.c["staged"]]
            unstaged = [p for p in mine if p not in self.c["staged"]]
            if staged:
                out += ["Changes to be committed:"] + [f"\t{'deleted' if mine[p] is None else 'modified'}:   {p}" for p in staged]
            if unstaged:
                out += ["Changes not staged for commit:"] + [f"\t{'deleted' if mine[p] is None else 'modified'}:   {p}" for p in unstaged]
            if not mine:
                out.append("nothing to commit, working tree clean")
            return out, 0
        if sub == "add":
            for p in mine:
                if p not in self.c["staged"]:
                    self.c["staged"].append(p)
            return [], 0
        if sub == "commit":
            if "-m" not in args:
                raise CliError(["Aborting commit due to empty commit message."], 1)
            if not any(p in self.c["staged"] for p in mine):
                return ["nothing added to commit but untracked files present" if mine else "nothing to commit, working tree clean"], 1
            self.c["committed"] = [p for p in self.c["staged"] if p in mine]
            self.c["staged"] = []
            msg = args[args.index("-m") + 1] if args.index("-m") + 1 < len(args) else ""
            return [f"[{branch} {abs(hash(msg)) % 0xfffffff:07x}] {msg}", f" {len(self.c['committed'])} file(s) changed"], 0
        if sub == "push":
            done = self.c.get("committed") or []
            if not done:
                return ["Everything up-to-date"], 0
            out = []
            for p in list(done):
                text = mine.get(p)
                if text is None:
                    out.append(f"error: deleting {p} through the training shell is not supported; remove it in the repository")
                    continue
                res = awx_ops.apply(self.s, "project_commit_file", {"project_id": proj["id"], "path": p, "content": text})
                if res and res.get("ok"):
                    out.append(f" * {p}: {res['message']}")
                    self.c["overlay"].pop(f"{proj['id']}:{p}", None)
                else:
                    raise CliError([f"! [rejected] {branch} -> {branch} ({(res or {}).get('error')})"], 1)
            self.c["committed"] = []
            return ["To " + (proj.get("scm_url") or "origin")] + out, 0
        if sub == "pull":
            for key in [k for k in self.c["overlay"] if k.partition(":")[0] == str(proj["id"])]:
                pass
            return ["Already up to date." if not proj.get("out_of_date") else "Sync the project in the AWX console to fetch the new revision."], 0
        if sub == "log":
            return [f"commit {proj.get('revision') or '0000000'} (HEAD -> {branch})"], 0
        raise CliError([f"git: '{sub}' is not available in the training shell (status, add, commit, push, pull, log)"], 1)

    # ---- inventories, credentials and the machine the run uses --------------------------------------
    def load_inventory(self, specs: list[str] | None) -> tuple[dict, str]:
        """(inventory structure for Run, label). `-i` accepts an AWX inventory name, a file in the working tree, or `h1,h2,`."""
        merged: dict = {"hosts": {}, "groups": {}, "vars": {}}
        labels = []
        for spec in (specs or [None]):
            if spec is None:
                inv = (self.s.get("inventories") or [None])[0]
                if inv is None:
                    continue
                part = awx_ops.build_inventory(self.s, inv)
                labels.append(inv["name"])
            elif spec.endswith(",") or ("," in spec and "/" not in spec and not self.read(self.abspath(spec))):
                part = {"hosts": {h.strip(): {"vars": {}, "groups": [], "enabled": True} for h in spec.split(",") if h.strip()}, "groups": {}, "vars": {}}
                labels.append(spec)
            else:
                inv = awx_ops.inventory_by(self.s, spec) or awx_ops.inventory_by(self.s, posixpath.basename(spec)) if spec.startswith(INV_ROOT) or "/" not in spec else None
                if inv is not None and self.read(self.abspath(spec)) is None:
                    part = awx_ops.build_inventory(self.s, inv)
                    labels.append(inv["name"])
                else:
                    text = self.read(self.abspath(spec))
                    if text is None:
                        raise CliError([f"ERROR! Unable to parse {spec} as an inventory source: no such file, and no AWX inventory is named '{spec}'"], 1)
                    parsed = awx_galaxy.parse_inventory_file(text)
                    if parsed["errors"]:
                        raise CliError([_warn(f"[WARNING]:  * Failed to parse {spec} with ini plugin: {parsed['errors'][0]}"),
                                        _warn("[WARNING]: Unable to parse the inventory source, nothing to run")], 1)
                    part = {"hosts": parsed["hosts"], "groups": parsed["groups"], "vars": {}}
                    labels.append(spec)
            for h, v in part["hosts"].items():
                cur = merged["hosts"].setdefault(h, {"vars": {}, "groups": [], "enabled": True})
                cur["vars"].update(v.get("vars") or {})
                cur["groups"] = sorted(set(cur["groups"]) | set(v.get("groups") or []))
                cur["enabled"] = v.get("enabled", True)
            for g, v in part["groups"].items():
                cur = merged["groups"].setdefault(g, {"vars": {}, "children": []})
                cur["vars"].update(v.get("vars") or {})
                cur["children"] = sorted(set(cur["children"]) | set(v.get("children") or []))
            merged["vars"].update(part.get("vars") or {})
        return merged, ",".join(labels)

    def secret_from_file(self, path: str) -> str:
        text = self.read(self.abspath(path))
        if text is None:
            raise CliError([f"ERROR! The vault password file {path} was not found"], 1)
        return text.strip().split("\n")[0]

    def vault_secrets(self, o: dict) -> list[dict]:
        out = []
        for vid in o.get("vault_id") or []:
            label, at, src = vid.partition("@")
            if not at:
                label, src = "default", vid
            if src == "prompt":
                raise CliError(["ERROR! Unable to ask for a vault password: this shell has no TTY. Put the password in a file and use --vault-id label@~/file"], 1)
            out.append({"vault_id": label, "password": self.secret_from_file(src)})
        for f in o.get("vault_file") or []:
            out.append({"vault_id": "default", "password": self.secret_from_file(f)})
        if o.get("ask_vault"):
            raise CliError(["ERROR! Unable to ask for a vault password: this shell has no TTY. Use --vault-password-file ~/file instead."], 1)
        return out

    def machine(self, o: dict, extra: dict) -> dict:
        creds = [c for c in self.s.get("credentials") or [] if c.get("kind") == "Machine"]
        cred = creds[0] if creds else None
        if o.get("key"):
            key = posixpath.basename(str(o["key"]).rstrip("/"))
            cred = next((c for c in creds if c["name"] == key), None)
            if cred is None:
                raise CliError([f"ERROR! Unable to load the private key {o['key']}: no such file (your keys are ~/.ssh/<credential name>: {', '.join(c['name'] for c in creds) or 'none'})"], 1)
        m = awx_ops.machine_view(cred) if cred else {}
        m = dict(m)
        if o.get("user"):
            m["username"] = o["user"]
        elif cred is None:
            m["username"] = "runner"
        if o.get("ask_pass"):
            raise CliError(["ERROR! Unable to ask for the SSH password: this shell has no TTY. Use --connection-password-file ~/file."], 1)
        if o.get("ask_become"):
            raise CliError(["ERROR! Unable to ask for the become password: this shell has no TTY. Use --become-password-file ~/file or -e ansible_become_password=..."], 1)
        if o.get("become_file"):
            m["become_password_fp"] = awx_ops.pwfp(self.secret_from_file(o["become_file"]))
        if o.get("conn_file"):
            m["password_fp"] = awx_ops.pwfp(self.secret_from_file(o["conn_file"]))
        for k in ("ansible_become_password", "ansible_become_pass"):
            if k in extra:
                m["become_password_fp"] = awx_ops.pwfp(str(extra.pop(k)))
        for k in ("ansible_password", "ansible_ssh_pass"):
            if k in extra:
                m["password_fp"] = awx_ops.pwfp(str(extra.pop(k)))
        return m

    def extra_vars(self, specs: list[str] | None) -> dict:
        out: dict = {}
        for spec in specs or []:
            spec = spec.strip()
            if spec.startswith("@"):
                text = self.read(self.abspath(spec[1:]))
                if text is None:
                    raise CliError([f"ERROR! Unable to load the extra vars file: {spec[1:]} could not be found"], 1)
                try:
                    data = yaml.safe_load(text)
                except yaml.YAMLError as exc:
                    raise CliError([f"ERROR! Unable to parse {spec[1:]} as YAML: {getattr(exc, 'problem', exc)}"], 1)
                if not isinstance(data, dict):
                    raise CliError([f"ERROR! Extra vars file {spec[1:]} must contain a mapping, got {type(data).__name__}"], 1)
                out.update(data)
            elif spec.startswith("{"):
                try:
                    data = json.loads(spec)
                except ValueError as exc:
                    raise CliError([f"ERROR! Invalid JSON in --extra-vars: {exc}"], 1)
                out.update(data)
            else:
                try:
                    toks = shlex.split(spec)
                except ValueError as exc:
                    raise CliError([f"ERROR! Could not parse extra vars: {exc}"], 1)
                for t in toks:
                    if "=" not in t:
                        raise CliError([f"ERROR! failed at splitting key=value in --extra-vars: '{t}' (use key=value, a JSON object, or @file)"], 1)
                    k, _, v = t.partition("=")
                    out[k] = awx_ops.parse_vars_text(f"v: {v}").get("v", v) if re.match(r"^(true|false|\d+)$", v, re.I) else v
        return out

    def project_files(self) -> tuple[dict, dict | None]:
        kind, proj, _rel = self.locate(self.c["cwd"])
        proj = proj or self.default_project()
        if proj is None:
            return {}, None
        return self.tree(proj), proj

    def settle(self) -> None:
        awx_ops.settle(self.s)

    # ---- ansible-playbook ----------------------------------------------------------------------------
    def _make_run(self, o: dict, playbook: str, files: dict, inv: dict, machine: dict, extra: dict, mode: str) -> awx_runner.Run:
        if o.get("become"):
            pass
        if o.get("become_user"):
            extra.setdefault("ansible_become_user", o["become_user"])
        tags = [t.strip() for spec in o.get("tags") or [] for t in spec.split(",") if t.strip()]
        skip = [t.strip() for spec in o.get("skip_tags") or [] for t in spec.split(",") if t.strip()]
        proj = self.project_files()[1] or {}
        colls = set(proj.get("collections") or []) | set(self.c.get("collections") or [])
        return awx_runner.Run(playbook=playbook, files=files, inv=inv, nodes=self.s.get("nodes") or {}, machine=machine,
                              vault_secrets=self.vault_secrets(o), template_become=bool(o.get("become")), limit=o.get("limit") or "", tags=tags,
                              skip_tags=skip, extra_vars=extra, check=bool(o.get("check")), diff=bool(o.get("diff")), verbosity=int(o.get("verbose", 0)),
                              revision=proj.get("revision") or "", start_at_task=o.get("start_at") or "", mode=mode, collections=colls,
                              force_handlers=bool(o.get("force_handlers")))

    def cmd_ansible_playbook(self, args):
        o, pos = parse_args("ansible-playbook", args, PB_SPEC)
        if o.get("version"):
            return version_lines("ansible-playbook"), 0
        if o.get("help"):
            return ["usage: ansible-playbook [-h] [--version] [-v] [-k] [--private-key PRIVATE_KEY_FILE] [-u REMOTE_USER] [-b] [-i INVENTORY] [--list-hosts]",
                    "                        [-l SUBSET] [-e EXTRA_VARS] [-t TAGS] [--skip-tags SKIP_TAGS] [--syntax-check] [--list-tasks] [--list-tags]",
                    "                        [--start-at-task START_AT_TASK] [-C] [-D] [--force-handlers] [--vault-id VAULT_IDS] [--vault-password-file V]",
                    "                        playbook [playbook ...]", "", "Runs Ansible playbooks, executing the defined tasks on the targeted hosts."], 0
        if not pos:
            raise CliError(["usage: ansible-playbook [-h] [--version] [-v] ... playbook [playbook ...]",
                            "ansible-playbook: error: the following arguments are required: playbook"], 2)
        files, proj = self.project_files()
        if proj is None:
            raise CliError(["ERROR! no project is available in this lab session"], 1)
        names = []
        for p in pos:
            ap = self.abspath(p)
            kind, pr, rel = self.locate(ap)
            if kind == "project" and pr is not None and rel in self.tree(pr):
                names.append(rel)
                if pr is not proj:
                    files, proj = self.tree(pr), pr
            elif p in files:
                names.append(p)
            else:
                raise CliError([f"ERROR! the playbook: {p} could not be found"], 1)
        inv, label = self.load_inventory(o.get("inventory"))
        extra = self.extra_vars(o.get("extra"))
        machine = self.machine(o, extra)
        if len(names) > 1:
            files = {**files, "__multi__.yml": "\n".join(f"- import_playbook: {n}" for n in names) + "\n"}
            entry = "__multi__.yml"
        else:
            entry = names[0]
        mode = "syntax" if o.get("syntax") else "list_tasks" if o.get("list_tasks") else "list_hosts" if o.get("list_hosts") else "list_tags" if o.get("list_tags") else "run"
        lines: list[str] = []
        if o.get("step"):
            lines.append(_warn("[WARNING]: --step asks for confirmation before each task; this shell has no TTY, so every task is confirmed automatically."))
        self.settle()
        run = self._make_run(o, entry, files, inv, machine, extra, mode)
        res = run.execute()
        if mode == "run" and not o.get("check") and res["nodes"] is not None:
            self.s["nodes"] = res["nodes"]
        if mode == "run":
            runs = self.s.setdefault("cli_runs", [])
            runs.append({"playbook": names[0], "limit": o.get("limit") or "", "check": bool(o.get("check")), "diff": bool(o.get("diff")),
                         "rc": res["rc"], "changed": res["changed"], "hosts": list(res["hosts"]), "tags": ",".join(o.get("tags") or [])})
            del runs[:-40]
        text = [re.sub(r"^\n$", "", x) for x in res["lines"]]
        if mode != "run" and mode != "syntax":
            text = [l for l in text if not l.startswith("PLAY RECAP")]
        return lines + text, res["rc"]

    # ---- ansible (ad hoc) ----------------------------------------------------------------------------
    def cmd_ansible(self, args):
        o, pos = parse_args("ansible", args, ADHOC_SPEC)
        if o.get("version"):
            return version_lines("ansible"), 0
        if o.get("help") or not pos:
            if o.get("help"):
                return ["usage: ansible [-h] [--version] [-v] [-b] [-i INVENTORY] [-m MODULE_NAME] [-a MODULE_ARGS] [-e EXTRA_VARS] [-l SUBSET] [-u REMOTE_USER]",
                        "               [--list-hosts] [-C] [-D] [-o] pattern", "", "Define and run a single task 'playbook' against a set of hosts"], 0
            raise CliError(["usage: ansible [-h] [--version] [-v] ... pattern", "ansible: error: the following arguments are required: pattern"], 2)
        pattern = pos[0]
        files, proj = self.project_files()
        inv, label = self.load_inventory(o.get("inventory"))
        extra = self.extra_vars(o.get("extra"))
        machine = self.machine(o, extra)
        o["limit"] = o.get("limit")
        if o.get("list_hosts"):
            members = awx_runner.group_members(inv)
            hosts, missing = awx_runner.match_pattern(pattern, inv, members)
            lim = None
            if o.get("limit"):
                lim, _m = awx_runner.match_pattern(o["limit"], inv, members)
                hosts = [h for h in hosts if h in lim]
            out = [_warn(f"[WARNING]: Could not match supplied host pattern, ignoring: {m}") for m in missing]
            return out + [f"  hosts ({len(hosts)}):"] + [f"    {h}" for h in hosts], 0
        module = (o.get("module") or "command").removeprefix("ansible.builtin.")
        margs = o.get("args")
        if module in ("command", "shell", "raw") and not margs:
            raise CliError([f"ERROR! No argument passed to {module} module"], 1)
        task: dict = {}
        if module in ("command", "shell", "raw", "meta"):
            task[module] = margs
        elif margs:
            m = {}
            try:
                for tok in shlex.split(margs):
                    if "=" not in tok:
                        raise CliError([f"ERROR! this task '{module}' has extra params, which is only allowed in the following modules: command, shell, script, raw"], 1)
                    k, _, v = tok.partition("=")
                    m[k] = v
            except ValueError as exc:
                raise CliError([f"ERROR! Could not parse the module arguments: {exc}"], 1)
            task[module] = m
        else:
            task[module] = {}
        if o.get("async_s"):
            task["async"], task["poll"] = int(o["async_s"]), int(o.get("poll") or 15)
        play = {"hosts": pattern, "gather_facts": False, "tasks": [task]}
        if o.get("become"):
            play["become"] = True
        pb = json.dumps([play])
        run_files = {**files, "__adhoc__.yml": pb}
        self.settle()
        run = self._make_run(o, "__adhoc__.yml", run_files, inv, machine, extra, "run")
        res = run.execute()
        if res.get("error") and not run.recap and "Specified inventory" not in res["error"]:
            return [_red("ERROR! " + res["error"])], res["rc"]
        if not o.get("check") and res["nodes"] is not None:
            self.s["nodes"] = res["nodes"]
        lines = [_warn(f"[WARNING]: {w}") for w in res["warnings"]]
        if not run.recap:
            if "Specified inventory" in (res.get("error") or ""):
                return lines + [_red("ERROR! " + res["error"])], 1
            return lines + [_warn("[WARNING]: No hosts matched, nothing to do")], 0
        rc = 0
        for host in run.recap:
            r = run.host_results.get(host) or {}
            lines += self._adhoc_format(host, r, module, bool(o.get("oneline")))
            if r.get("unreachable"):
                rc = max(rc, 4)
            elif r.get("failed"):
                rc = max(rc, 2)
        return lines, rc

    @staticmethod
    def _adhoc_format(host: str, r: dict, module: str, one: bool) -> list[str]:
        if r.get("unreachable"):
            body = {"changed": False, "msg": r.get("msg"), "unreachable": True}
            tag, color = "UNREACHABLE! =>", _red
        elif r.get("failed"):
            tag, color = "FAILED", _red
            body = {k: v for k, v in r.items() if k not in ("failed", "diff")}
            body = {"changed": False, **body}
        elif r.get("skipped"):
            tag, color = "SKIPPED", lambda t: f"\x1b[36m{t}\x1b[0m"
            body = {"changed": False, "skip_reason": r.get("msg", "Conditional result was False")}
        else:
            tag = "CHANGED" if r.get("changed") else "SUCCESS"
            color = _warn if r.get("changed") else (lambda t: f"\x1b[32m{t}\x1b[0m")
            body = {k: v for k, v in r.items() if k not in ("failed", "diff", "item")}
        if module == "ping" and not r.get("failed") and not r.get("unreachable"):
            body = {"ansible_facts": {"discovered_interpreter_python": "/usr/bin/python3.9"}, **body}
        if module in ("command", "shell", "raw") and not r.get("unreachable"):
            out = (r.get("stdout") or "") + (("\n" + r["stderr"]) if r.get("stderr") else "")
            rc = r.get("rc", 0)
            if r.get("failed") and not r.get("stderr") and not r.get("stdout"):
                out = r.get("msg", "")
            head = f"{host} | {tag if tag != 'FAILED' else 'FAILED'} | rc={rc} "
            if one:
                return [color(head + "| (stdout) " + out.replace("\n", "\\n"))]
            return [color(head + ">>")] + (out.split("\n") if out else [])
        text = json.dumps(body, indent=None if one else 4, sort_keys=True, default=str)
        if tag == "FAILED":
            tag = "FAILED! =>"
        elif not tag.endswith("=>"):
            tag += " =>"
        if one:
            return [color(f"{host} | {tag} {text}")]
        return [color(f"{host} | {tag} {text}")]

    # ---- ansible-inventory ---------------------------------------------------------------------------
    def cmd_ansible_inventory(self, args):
        o, pos = parse_args("ansible-inventory", args, INV_SPEC)
        if o.get("version"):
            return version_lines("ansible-inventory"), 0
        if o.get("help"):
            return ["usage: ansible-inventory [-h] [--version] [-v] [-i INVENTORY] [--vault-password-file V] [--list] [--host HOST] [--graph]",
                    "                         [-y] [--toml] [--vars] [--export] [--output OUTPUT_FILE] [host|group]"], 0
        if not (o.get("list") or o.get("graph") or o.get("host")):
            raise CliError(["usage: ansible-inventory [-h] ... [host|group]",
                            "ansible-inventory: error: No action selected, at least one of --host, --graph or --list needs to be specified."], 2)
        inv, _label = self.load_inventory(o.get("inventory"))
        run = awx_runner.Run(playbook="x", files={}, inv=inv, nodes={}, machine={}, vault_secrets=[])
        members = run.members

        def hostvars(h: str) -> dict:
            return {k: v for k, v in run.inventory_vars(h).items()}
        if o.get("host"):
            h = o["host"]
            if h not in inv["hosts"]:
                raise CliError([f"ERROR! Could not find host {h} in the inventory"], 1)
            return json.dumps(hostvars(h), indent=4, sort_keys=True, default=str).split("\n"), 0
        if o.get("graph"):
            root = pos[0] if pos else "all"
            show_vars = bool(o.get("vars"))
            lines: list[str] = []
            top = sorted(g for g in inv["groups"] if not any(g in (s.get("children") or []) for s in inv["groups"].values()))
            ungrouped = sorted(n for n, h in inv["hosts"].items() if not (h.get("groups") or []) and h.get("enabled", True))

            def walk(g: str, depth: int) -> None:
                lines.append(f"{'  ' + '|  ' * (depth - 1) + '|--' if depth else ''}@{g}:")
                spec = inv["groups"].get(g, {"children": [], "vars": {}})
                for child in sorted(spec.get("children") or []):
                    walk(child, depth + 1)
                direct = sorted(n for n, h in inv["hosts"].items() if g in (h.get("groups") or []) and h.get("enabled", True))
                for n in direct:
                    lines.append("  " + "|  " * depth + f"|--{n}")
                if show_vars:
                    for k, v in (spec.get("vars") or {}).items():
                        lines.append("  " + "|  " * depth + f"|--{{{k} = {v}}}")
            if root == "all":
                lines.append("@all:")
                for g in sorted(top + ["ungrouped"]):
                    if g == "ungrouped":
                        lines.append("  |--@ungrouped:")
                        lines += [f"  |  |--{n}" for n in ungrouped]
                    else:
                        walk(g, 1)
            else:
                if root not in inv["groups"] and root != "ungrouped":
                    raise CliError([f"ERROR! Could not find group {root} in the inventory"], 1)
                walk(root, 0)
            return lines, 0
        out: dict = {"_meta": {"hostvars": {h: hostvars(h) for h in sorted(inv["hosts"]) if inv["hosts"][h].get("enabled", True)}}}
        top = sorted(g for g in inv["groups"] if not any(g in (s.get("children") or []) for s in inv["groups"].values()))
        ungrouped = sorted(n for n, h in inv["hosts"].items() if not (h.get("groups") or []))
        out["all"] = {"children": top + ["ungrouped"]}
        for g, spec in sorted(inv["groups"].items()):
            entry: dict = {}
            if spec.get("vars"):
                entry["vars"] = spec["vars"]
            direct = sorted(n for n, h in inv["hosts"].items() if g in (h.get("groups") or []))
            if direct:
                entry["hosts"] = direct
            if spec.get("children"):
                entry["children"] = sorted(spec["children"])
            out[g] = entry
        out["ungrouped"] = {"hosts": ungrouped} if ungrouped else {}
        if o.get("toml"):
            raise CliError(["ERROR! toml output needs the toml library, which the training model does not include; use --yaml or --list"], 1)
        if o.get("yaml"):
            allg = {"children": {g: self._yaml_group(g, out[g], out["_meta"]["hostvars"]) for g in out["all"]["children"] if g in out and out[g]}}
            return yaml.safe_dump({"all": allg}, default_flow_style=False, sort_keys=True).rstrip("\n").split("\n"), 0
        return json.dumps(out, indent=4, sort_keys=True, default=str).split("\n"), 0

    def _yaml_group(self, g: str, spec: dict, hostvars: dict) -> dict:
        res: dict = {}
        if spec.get("hosts"):
            res["hosts"] = {h: {} for h in spec["hosts"]}
        if spec.get("vars"):
            res["vars"] = spec["vars"]
        if spec.get("children"):
            res["children"] = {c: {} for c in spec["children"]}
        return res

    # ---- ansible-vault -----------------------------------------------------------------------------
    def cmd_ansible_vault(self, args):
        if not args or args[0] in ("-h", "--help"):
            return ["usage: ansible-vault [-h] [--version] [-v] {create,decrypt,edit,view,encrypt,encrypt_string,rekey} ...",
                    "encryption/decryption utility for Ansible data files"], 0
        sub, rest = args[0], args[1:]
        if sub == "--version":
            return version_lines("ansible-vault"), 0
        if sub not in ("create", "decrypt", "edit", "view", "encrypt", "encrypt_string", "rekey"):
            raise CliError(["usage: ansible-vault [-h] ...", f"ansible-vault: error: argument action: invalid choice: '{sub}' (choose from 'create', 'decrypt', 'edit', 'view', 'encrypt', 'encrypt_string', 'rekey')"], 2)
        o, pos = parse_args(f"ansible-vault {sub}", rest, VAULT_SPEC)
        if sub in ("create", "edit"):
            raise CliError([f"ERROR! ansible-vault {sub} opens an editor, which this shell does not have. Write the file with echo > file, then run ansible-vault encrypt file."], 1)
        secrets = self.vault_secrets(o)
        if not secrets and sub != "rekey":
            raise CliError(["ERROR! A vault password or secret must be specified to " + ("encrypt data" if sub.startswith("encrypt") else "decrypt data") +
                            ": use --vault-password-file ~/file or --vault-id label@~/file"], 1)
        if sub == "encrypt_string":
            if not pos:
                raise CliError(["ERROR! The 'encrypt_string' action needs the string(s) to encrypt as arguments (no stdin in this shell)"], 1)
            sec = secrets[0]
            enc_id = o.get("enc_id") or sec["vault_id"]
            names = o.get("name") or []
            out: list[str] = []
            for i, text in enumerate(pos):
                blob = awx_vault.encrypt(text, sec["password"], enc_id)
                indent = " " * 10
                body = "\n".join(indent + ln for ln in blob.split("\n"))
                out += ([f"{names[i]}: !vault |"] if i < len(names) else ["!vault |"]) + [body]
            return out + ["Encryption successful"], 0
        if not pos:
            raise CliError([f"ERROR! The '{sub}' action needs a file argument"], 1)
        out = []
        for p in pos:
            ap = self.abspath(p)
            text = self.read(ap)
            if text is None:
                raise CliError([f"ERROR! The file {p} was not found"], 1)
            encrypted = awx_vault.header_id(text) is not None
            if sub == "encrypt":
                if encrypted:
                    raise CliError([f"ERROR! input is already encrypted ({p})"], 1)
                sec = secrets[0]
                self.write(ap, awx_vault.encrypt(text.rstrip("\n"), sec["password"], o.get("enc_id") or sec["vault_id"]) + "\n")
            elif sub in ("decrypt", "view"):
                if not encrypted:
                    raise CliError([f"ERROR! input is not vault encrypted data for {p}"], 1)
                try:
                    plain = awx_vault.decrypt(text, secrets)
                except awx_vault.VaultError as exc:
                    raise CliError([f"ERROR! {exc}"], 1)
                if sub == "view":
                    out += plain.split("\n")
                else:
                    self.write(ap, plain + "\n")
            elif sub == "rekey":
                if not encrypted:
                    raise CliError([f"ERROR! input is not vault encrypted data for {p}"], 1)
                if not o.get("new_file"):
                    raise CliError(["ERROR! rekey needs --new-vault-password-file (no prompts in this shell)"], 1)
                try:
                    plain = awx_vault.decrypt(text, secrets)
                except awx_vault.VaultError as exc:
                    raise CliError([f"ERROR! {exc}"], 1)
                self.write(ap, awx_vault.encrypt(plain, self.secret_from_file(o["new_file"]), o.get("new_id") or "default") + "\n")
        if sub == "encrypt":
            out.append("Encryption successful")
        elif sub == "decrypt":
            out.append("Decryption successful")
        elif sub == "rekey":
            out.append("Rekey successful")
        return out, 0

    # ---- ansible-galaxy ----------------------------------------------------------------------------
    def cmd_ansible_galaxy(self, args):
        if not args or args[0] in ("-h", "--help"):
            return ["usage: ansible-galaxy [-h] [--version] [-v] TYPE ...", "Perform various Role and Collection related operations.",
                    "  role        Perform the action on an Ansible Galaxy role.", "  collection  Perform the action on an Ansible Galaxy collection."], 0
        if args[0] == "--version":
            return version_lines("ansible-galaxy"), 0
        kind = args[0]
        if kind in ("install", "list", "init"):
            kind, rest = "role", args
        else:
            rest = args[1:]
        if kind not in ("role", "collection") or not rest:
            raise CliError(["usage: ansible-galaxy [-h] [--version] [-v] TYPE ...", "ansible-galaxy: error: the following arguments are required: TYPE"], 2)
        action, rest = rest[0], rest[1:]
        o, pos = parse_args(f"ansible-galaxy {kind} {action}", rest, GALAXY_SPEC)
        files, proj = self.project_files()
        if kind == "role":
            if action == "list":
                roles = sorted({p.split("/")[1] for p in files if p.startswith("roles/") and p.count("/") >= 2})
                if not roles:
                    return [_warn("[WARNING]: - the configured path /runner/project/roles does not exist.")], 0
                ver = {r.split(",")[0]: r.split(",")[1] for r in (proj or {}).get("roles_installed") or []}
                return ["# /runner/project/roles"] + [f"- {r}, {ver.get(r, '(unknown version)')}" for r in roles], 0
            if action == "init":
                if not pos:
                    raise CliError(["ERROR! Missing required role name"], 1)
                name = pos[0]
                for rel, text in {"tasks/main.yml": "---\n# tasks file for " + name + "\n", "defaults/main.yml": "---\n# defaults file for " + name + "\n",
                                  "handlers/main.yml": "---\n# handlers file for " + name + "\n", "meta/main.yml": "---\ngalaxy_info:\n  author: your name\n"}.items():
                    kind_, pr, _r = self.locate(self.c["cwd"])
                    base = self.c["cwd"] if kind_ == "project" else f"{PROJ_ROOT}/{(proj or {}).get('name', '')}"
                    self.write(posixpath.join(base, "roles", name, rel), text)
                return [f"- Role {name} was created successfully"], 0
            if action != "install":
                raise CliError([f"ERROR! ansible-galaxy role: unknown action '{action}' (install, list, init)"], 1)
            if o.get("req"):
                text = self.read(self.abspath(o["req"]))
                if text is None:
                    raise CliError([f"ERROR! The requirements file '{o['req']}' does not exist."], 1)
                reqs = {"roles/requirements.yml": text}
            elif pos:
                reqs = {"roles/requirements.yml": "\n".join(f"- name: {p.partition(',')[0]}" + (f"\n  version: {p.partition(',')[2]}" if "," in p else "") for p in pos) + "\n"}
            else:
                raise CliError(["ERROR! You must specify a role name or a requirements file with -r"], 1)
            res = awx_galaxy.install_requirements(reqs)
            out = []
            for r in res["roles"]:
                n, v = r.split(",")
                out += [f"Starting galaxy role install process", f"- downloading role '{n.split('.')[-1]}', owned by {n.split('.')[0]}", f"- extracting {n} to /runner/project/roles/{n}",
                        f"- {n} ({v}) was installed successfully"]
            base = f"{PROJ_ROOT}/{(proj or {}).get('name', '')}"
            for rel, text in res["files"].items():
                self.write(posixpath.join(base, rel), text)
            if res["errors"]:
                bad = [_warn(e) for e in res["errors"]]
                if not o.get("ignore"):
                    return out + bad + [_red("ERROR! - you can use --ignore-errors to skip failed roles and finish processing the list.")], 1
                return out + bad, 0
            return out, 0
        # collections
        if action == "list":
            have = sorted(set(awx_runner.EE_COLLECTIONS - {"ansible.legacy"}) | set((proj or {}).get("collections") or []) | set(self.c["collections"]))
            return ["# /usr/share/ansible/collections/ansible_collections", "Collection        Version", "----------------- -------"] + \
                   [f"{c:<17} {awx_galaxy.COLLECTIONS.get(c, ['2.16.3'])[-1] if c != 'ansible.builtin' else '2.16.3'}" for c in have], 0
        if action != "install":
            raise CliError([f"ERROR! ansible-galaxy collection: unknown action '{action}' (install, list)"], 1)
        text = None
        if o.get("req"):
            text = self.read(self.abspath(o["req"]))
            if text is None:
                raise CliError([f"ERROR! The requirements file '{o['req']}' does not exist."], 1)
        elif pos:
            text = "collections:\n" + "".join(f"  - name: {p.partition(':')[0]}\n" + (f"    version: {p.partition(':')[2]}\n" if ":" in p else "") for p in pos)
        else:
            raise CliError(["ERROR! You must specify a collection name or a requirements file."], 1)
        res = awx_galaxy.install_requirements({"collections/requirements.yml": text})
        if res["errors"]:
            raise CliError(["Starting galaxy collection install process", "Process install dependency map"] + [_red(e) for e in res["errors"]], 1)
        for c in res["collections"]:
            if c not in self.c["collections"]:
                self.c["collections"].append(c)
        return ["Starting galaxy collection install process", "Process install dependency map", "Starting collection install process"] + \
               [f"Installing '{c}:{awx_galaxy.COLLECTIONS[c][-1]}' to '/runner/.ansible/collections/ansible_collections/{c.replace('.', '/')}'" for c in res["collections"]], 0

    # ---- ansible-doc -----------------------------------------------------------------------------
    def cmd_ansible_doc(self, args):
        o, pos = parse_args("ansible-doc", args, DOC_SPEC)
        if o.get("version"):
            return version_lines("ansible-doc"), 0
        if o.get("help"):
            return ["usage: ansible-doc [-h] [--version] [-v] [-t TYPE] [-j] [-l | -F | -s] [plugin ...]", "plugin documentation tool"], 0
        specs = awx_runner.MODULE_SPECS
        if o.get("list"):
            names = sorted(m for m in specs if m not in ("meta",))
            return [f"ansible.builtin.{m:<24} {DOC.get(m, '')}" for m in names], 0
        if not pos:
            raise CliError(["usage: ansible-doc [-h] ...", "ansible-doc: error: Missing plugin name (use -l to list modules)"], 2)
        out: list[str] = []
        for name in pos:
            short = name.split(".")[-1]
            short = awx_runner.MODULE_ALIASES.get(short, short)
            if short not in specs and short not in awx_runner._FLOW:
                out.append(_warn(f"[WARNING]: module {name} not found in: /runner/.ansible/plugins/modules:/usr/share/ansible/plugins/modules:/usr/lib/python3.11/site-packages/ansible/modules"))
                continue
            spec = specs.get(short, {"args": set(), "required": set()})
            args_ = sorted(a for a in spec["args"] if not a.startswith("_") and a != "*")
            req = spec.get("required") or set()
            if o.get("snippet"):
                out.append(f"- name: {DOC.get(short, short)}")
                out.append(f"  ansible.builtin.{short}:")
                out += [f"      {a}:{'  # (required)' if a in req else ''}" for a in args_] or ["      # no options"]
                continue
            if o.get("json"):
                out.append(json.dumps({f"ansible.builtin.{short}": {"doc": {"short_description": DOC.get(short, ""), "options": {a: {"required": a in req} for a in args_}}}}, indent=4))
                continue
            out += [f"> ANSIBLE.BUILTIN.{short.upper()}    (/usr/lib/python3.11/site-packages/ansible/modules/{short}.py)", "",
                    f"  {DOC.get(short, 'No description in the training model.')}", "", "OPTIONS (= is mandatory):", ""]
            for a in args_:
                out.append(f"{'=' if a in req else '-'} {a}")
                choices = (spec.get("choices") or {}).get(a)
                if choices:
                    out.append(f"        choices: {choices}")
            out += ["", "AUTHOR: Ansible Core Team", "", "(training model: option descriptions are not included)"]
        return out, 0


def run_command(state: dict, line: str) -> dict:
    return Shell(state).run(line)


def write_working_file(state: dict, p: dict) -> dict:
    """The editor's Save: the same working tree the terminal reads, edits and pushes."""
    shell = Shell(state)
    proj = awx_ops.project_by(state, p.get("project_id"))
    path = str(p.get("path") or "").strip().lstrip("/")
    content = p.get("content")
    if proj is None:
        return {"ok": False, "error": "Project not found"}
    if not path or ".." in path.split("/") or not isinstance(content, str):
        return {"ok": False, "error": "path and content are required"}
    try:
        shell.write(f"{PROJ_ROOT}/{proj['name']}/{path}", content)
    except CliError as exc:
        return {"ok": False, "error": " ".join(exc.lines)}
    return {"ok": True, "message": "Saved to the working copy (not committed yet)"}


def working_files(state: dict, project_id: Any) -> dict[str, str | None]:
    """Uncommitted edits of one project: path to content (None when deleted)."""
    out = {}
    for key, text in ((state.get("cli") or {}).get("overlay") or {}).items():
        pid, _, rel = key.partition(":")
        if pid == str(project_id):
            out[rel] = text
    return out


def pushed_files(state: dict, project_id: Any) -> dict[str, str]:
    """Files committed to the project's repository that its checkout does not have yet (cleared by a sync)."""
    return dict(((state.get("cli") or {}).get("pushed") or {}).get(str(project_id)) or {})


def deploys(line: str) -> bool:
    """True when a terminal line would change managed hosts (a playbook run that is not a dry or listing run)."""
    try:
        argv = shlex.split(line)
    except ValueError:
        return False
    if argv[:1] != ["ansible-playbook"]:
        return False
    return not any(a in ("--check", "-C", "--syntax-check", "--list-tasks", "--list-hosts", "--list-tags", "--version", "-h", "--help")
                   for a in argv[1:])
