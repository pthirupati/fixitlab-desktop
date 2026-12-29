"""A small ansible-playbook executor for the AWX training model.

It parses the learner's real YAML (PyYAML, with line marks and the `!vault` tag), resolves host patterns and variable
precedence the way ansible-core documents them, renders Jinja2 in a sandbox, evaluates `when:` / `changed_when:` /
`failed_when:`, runs a fixed set of modules against a MODEL of each managed node (packages, services, files, users), and
queues and runs handlers. Whether a run is green, what it changed and whether a second run changes nothing are all
consequences of the playbook text, the inventory and the node state — never of a flag.

It is a training model, not ansible-core: about thirty modules, local roles plus a small Galaxy fixture, no real async, `free`
runs as `linear`. `serial`, `max_fail_percentage`, `any_errors_fatal`, `delegate_to`, block/rescue/always and handlers (`listen`,
`flush_handlers`, `force_handlers`) are modelled. See `LIMITS` for the list the labs repeat to the learner.
"""

from __future__ import annotations

import copy
import difflib
import fnmatch
import hashlib
import json
import posixpath
import re
import shlex
from typing import Any

import yaml
from jinja2 import StrictUndefined, TemplateError, TemplateSyntaxError, Undefined, meta
from jinja2.exceptions import UndefinedError
import jinja2.sandbox as _jsandbox
from jinja2 import nodes as _jnodes
from jinja2.sandbox import ImmutableSandboxedEnvironment

from . import awx_jinja, awx_modules, awx_vault
from .awx_vault import VaultError, VaultStr

LIMITS = [
    "A training model of ansible-playbook, not ansible-core: about thirty modules, local roles and a small Galaxy fixture, async runs "
    "to completion immediately, strategy free behaves like linear, and managed nodes are modelled (packages, services, files, users), "
    "not real machines.",
    "Variable precedence follows the documented order for the sources that exist here (inventory, project group_vars/host_vars, facts, "
    "play vars, vars_files, role vars, task vars, registered vars, extra vars).",
]

MAX_ITEMS = 200
INHERIT = ("become", "become_user", "become_method", "ignore_errors", "ignore_unreachable", "delegate_to", "no_log", "run_once",
           "any_errors_fatal", "check_mode", "diff", "environment", "connection", "remote_user", "timeout")
EE_COLLECTIONS = {"ansible.builtin", "ansible.legacy", "ansible.posix"}   # what the default AWX execution environment ships

PLAY_KEYS = {"name", "hosts", "gather_facts", "become", "become_user", "become_method", "vars", "vars_files", "tasks", "pre_tasks",
             "post_tasks", "roles", "handlers", "tags", "serial", "strategy", "connection", "remote_user", "environment",
             "any_errors_fatal", "max_fail_percentage", "force_handlers", "ignore_errors", "check_mode", "diff", "collections",
             "module_defaults", "port", "no_log", "order", "run_once", "gather_subset", "gather_timeout", "ignore_unreachable",
             "vars_prompt", "throttle", "timeout", "debugger", "fact_path"}
TASK_KEYS = {"__path__", "name", "action", "local_action", "args", "when", "register", "loop", "loop_control", "notify", "tags", "vars", "become",
             "become_user", "become_method", "ignore_errors", "ignore_unreachable", "changed_when", "failed_when", "no_log",
             "check_mode", "diff", "delegate_to", "delegate_facts", "run_once", "until", "retries", "delay", "environment", "listen",
             "block", "rescue", "always", "any_errors_fatal", "connection", "remote_user", "throttle", "timeout", "module_defaults",
             "collections", "debugger", "port", "async", "poll"}

PACKAGE_UNITS = {"haproxy": ["haproxy"], "webapp": ["webapp"], "nginx": ["nginx"], "httpd": ["httpd"], "chrony": ["chronyd"], "postgresql-server": ["postgresql"],
                 "redis": ["redis"], "firewalld": ["firewalld"], "mariadb-server": ["mariadb"], "rsyslog": ["rsyslog"]}
SERVICE_CONF = {"haproxy": "/etc/haproxy/haproxy.cfg", "webapp": "/etc/webapp/app.conf", "nginx": "/etc/nginx/nginx.conf", "httpd": "/etc/httpd/conf/httpd.conf", "chronyd": "/etc/chrony.conf",
                "sshd": "/etc/ssh/sshd_config", "redis": "/etc/redis/redis.conf", "postgresql": "/var/lib/pgsql/data/postgresql.conf"}
DEFAULT_CONF = {"/etc/haproxy/haproxy.cfg": "# stock haproxy.cfg\nglobal\n    maxconn 1024\n", "/etc/webapp/app.conf": "# stock webapp.conf\nversion=0.0.0\n", "/etc/nginx/nginx.conf": "# stock nginx.conf\nserver { listen 80; }\n",
                "/etc/httpd/conf/httpd.conf": "# stock httpd.conf\nListen 80\n",
                "/etc/chrony.conf": "# stock chrony.conf\npool 2.rocky.pool.ntp.org iburst\n",
                "/etc/redis/redis.conf": "# stock redis.conf\nport 6379\n",
                "/var/lib/pgsql/data/postgresql.conf": "# stock postgresql.conf\nport = 5432\n"}

MODULE_ALIASES = {"yum": "dnf", "package": "dnf", "apt": "apt", "systemd_service": "service", "systemd": "service",
                  "shell": "shell", "ansible.legacy.command": "command"}
MODULE_SPECS: dict[str, dict] = {
    "ping": {"args": {"data"}, "required": set()},
    "debug": {"args": {"msg", "var", "verbosity"}, "required": set()},
    "set_fact": {"args": {"cacheable", "*"}, "required": set()},
    "assert": {"args": {"that", "fail_msg", "success_msg", "msg", "quiet"}, "required": {"that"}},
    "fail": {"args": {"msg"}, "required": set()},
    "dnf": {"args": {"name", "state", "update_cache", "enablerepo", "disablerepo", "disable_gpg_check", "autoremove", "lock_timeout"},
            "required": set(), "choices": {"state": ["absent", "installed", "latest", "present", "removed"]}},
    "apt": {"args": {"name", "state", "update_cache", "cache_valid_time", "deb", "force"}, "required": set(),
            "choices": {"state": ["absent", "build-dep", "latest", "present", "fixed"]}},
    "service": {"args": {"name", "state", "enabled", "daemon_reload", "pattern", "sleep", "arguments", "runlevel", "daemon_reexec", "scope", "masked", "no_block", "force"},
                "required": {"name"}, "choices": {"state": ["reloaded", "restarted", "started", "stopped"]}},
    "copy": {"args": {"src", "content", "dest", "mode", "owner", "group", "backup", "force", "validate", "remote_src", "directory_mode"},
             "required": {"dest"}},
    "template": {"args": {"src", "dest", "mode", "owner", "group", "backup", "force", "validate", "trim_blocks", "newline_sequence"},
                 "required": {"src", "dest"}},
    "file": {"args": {"path", "dest", "name", "state", "mode", "owner", "group", "recurse", "src", "force"}, "required": set(),
             "choices": {"state": ["absent", "directory", "file", "hard", "link", "touch"]}},
    "lineinfile": {"args": {"path", "dest", "line", "regexp", "state", "create", "insertafter", "insertbefore", "backup", "mode", "owner",
                            "group", "backrefs", "firstmatch", "validate"}, "required": set(),
                   "choices": {"state": ["absent", "present"]}},
    "command": {"args": {"cmd", "argv", "chdir", "creates", "removes", "stdin", "_raw_params", "warn", "strip_empty_ends"}, "required": set()},
    "shell": {"args": {"cmd", "chdir", "creates", "removes", "stdin", "executable", "_raw_params", "warn"}, "required": set()},
    "stat": {"args": {"path", "follow", "get_checksum", "get_mime"}, "required": {"path"}},
    "setup": {"args": {"gather_subset", "filter", "gather_timeout", "fact_path"}, "required": set()},
    "user": {"args": {"name", "state", "shell", "groups", "append", "uid", "home", "comment", "create_home", "password", "system", "group"},
             "required": {"name"}, "choices": {"state": ["absent", "present"]}},
    "reboot": {"args": {"msg", "reboot_timeout", "pre_reboot_delay", "post_reboot_delay", "test_command", "connect_timeout"}, "required": set()},
    "wait_for": {"args": {"host", "port", "path", "timeout", "delay", "state", "search_regex", "connect_timeout"}, "required": set()},
    "meta": {"args": {"_raw_params"}, "required": set()},
}
NEEDS_ROOT = {"dnf", "apt", "service", "user", "reboot"}
KNOWN_FQCN = {f"ansible.builtin.{m}" for m in set(MODULE_SPECS) | {"yum", "package", "systemd", "systemd_service"}}
_FLOW = {"include_tasks", "import_tasks", "include_role", "import_role", "include_vars", "add_host", "group_by"}
ALL_NAMES = set(MODULE_SPECS) | {"yum", "package", "systemd", "systemd_service"} | _FLOW | KNOWN_FQCN | {f"ansible.builtin.{m}" for m in _FLOW}
FREEFORM = {"command", "shell", "meta"}


class PlayError(Exception):
    """A whole-run failure (`ERROR! ...`): nothing executes, or the play is aborted."""

    def __init__(self, msg: str, line: int | None = None, file: str = "") -> None:
        super().__init__(msg)
        self.msg, self.line, self.file = msg, line, file


class TaskFail(Exception):
    def __init__(self, msg: str, **extra: Any) -> None:
        super().__init__(msg)
        self.msg, self.extra = msg, extra


# ── YAML ────────────────────────────────────────────────────────────────────

class LDict(dict):
    line = 0
    col = 0


class _Loader(yaml.SafeLoader):
    pass


def _construct_map(loader, node):
    data = LDict()
    data.line, data.col = node.start_mark.line + 1, node.start_mark.column + 1
    yield data
    data.update(loader.construct_mapping(node))


_Loader.add_constructor("tag:yaml.org,2002:map", _construct_map)
_Loader.add_constructor("!vault", lambda l, n: VaultStr(l.construct_scalar(n)))
_Loader.add_constructor("!unsafe", lambda l, n: l.construct_scalar(n))


MAX_ALIASES = 12


def parse_yaml(text: str, path: str = "") -> Any:
    try:
        # Aliases expand when the document is built (a "billion laughs" document is a few hundred bytes): count them first.
        aliases = sum(1 for ev in yaml.parse(text, Loader=_Loader) if isinstance(ev, yaml.AliasEvent))
        if aliases > MAX_ALIASES:
            raise PlayError(f"Syntax Error while loading YAML.\n  too many aliases ({aliases}) for the training model", None, path)
        return yaml.load(text, Loader=_Loader)  # noqa: S506 - SafeLoader subclass
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark or exc.context_mark
        line = (mark.line + 1) if mark else None
        col = (mark.column + 1) if mark else None
        lines = (text or "").splitlines()
        offending = lines[mark.line] if mark and mark.line < len(lines) else ""
        msg = (f"Syntax Error while loading YAML.\n  {exc.problem or exc.context}\n\n"
               f"The error appears to be in '/runner/project/{path}': line {line}, column {col}, but may\n"
               f"be elsewhere in the file depending on the exact syntax problem.\n\nThe offending line appears to be:\n\n"
               f"{offending}\n{' ' * max(0, (col or 1) - 1)}^ here")
        raise PlayError(msg, line, path) from exc
    except yaml.YAMLError as exc:
        raise PlayError(f"Syntax Error while loading YAML.\n  {exc}", None, path) from exc


# ── host patterns and inventory ──────────────────────────────────────────────

def group_members(inv: dict) -> dict[str, set[str]]:
    hosts = {n: h for n, h in inv["hosts"].items() if h.get("enabled", True) and not h.get("implicit")}
    direct: dict[str, set[str]] = {g: set() for g in inv["groups"]}
    for name, h in hosts.items():
        for g in h.get("groups") or []:
            direct.setdefault(g, set()).add(name)
    memo: dict[str, set[str]] = {}

    def expand(g: str, seen: tuple = ()) -> set[str]:
        if g in memo:
            return memo[g]
        out = set(direct.get(g, set()))
        for child in (inv["groups"].get(g) or {}).get("children") or []:
            if child not in seen:
                out |= expand(child, seen + (g,))
        memo[g] = out
        return out
    members = {g: expand(g) for g in set(direct) | set(inv["groups"])}
    members["all"] = set(hosts)
    members["ungrouped"] = {n for n, h in hosts.items() if not (h.get("groups") or [])}
    return members


def match_pattern(pattern: str, inv: dict, members: dict[str, set[str]] | None = None) -> tuple[list[str], list[str]]:
    """Hosts matched by an ansible host pattern, in inventory order, plus the pattern atoms that matched nothing."""
    members = members if members is not None else group_members(inv)
    order = [n for n in inv["hosts"] if inv["hosts"][n].get("enabled", True)]
    result: set[str] | None = None
    missing: list[str] = []
    atoms = [a.strip() for a in re.split(r"[:,]", pattern or "") if a.strip()]
    for atom in atoms:
        op = ""
        if atom[0] in "&!":
            op, atom = atom[0], atom[1:]
        if atom.startswith("~"):
            try:
                rx = re.compile(atom[1:])
            except re.error:
                rx = None
            found = {n for n in order if rx and rx.match(n)}
        elif atom in ("all", "*"):
            found = {n for n in order if not inv["hosts"][n].get("implicit")}
        elif atom in members:
            found = set(members[atom])
        elif any(ch in atom for ch in "*?["):
            found = {n for n in order if fnmatch.fnmatchcase(n, atom) and not inv["hosts"][n].get("implicit")}
            for g, ms in members.items():
                if fnmatch.fnmatchcase(g, atom):
                    found |= ms
        elif atom in inv["hosts"] and inv["hosts"][atom].get("enabled", True):
            found = {atom}
        else:
            found = set()
        if not found and not op:
            missing.append(atom)
        if op == "&":
            result = (result if result is not None else set(order)) & found
        elif op == "!":
            result = (result if result is not None else set(order)) - found
        else:
            result = (result or set()) | found
    return [n for n in order if n in (result or set())], missing


def group_depths(inv: dict) -> dict[str, int]:
    parents: dict[str, list[str]] = {}
    for g, spec in inv["groups"].items():
        for c in spec.get("children") or []:
            parents.setdefault(c, []).append(g)

    def depth(g: str, seen: tuple = ()) -> int:
        ps = [p for p in parents.get(g, []) if p not in seen]
        return 1 + max((depth(p, seen + (g,)) for p in ps), default=0)
    return {g: depth(g) for g in inv["groups"]}


def host_groups(inv: dict, name: str, members: dict[str, set[str]]) -> list[str]:
    return sorted(g for g, ms in members.items() if name in ms and g not in ("all", "ungrouped"))


# ── templating ───────────────────────────────────────────────────────────────

def _f_bool(v):
    if isinstance(v, str):
        return v.strip().lower() in ("1", "yes", "true", "on", "y", "t")
    return bool(v)


def _f_mandatory(v, msg=None):
    if isinstance(v, StrictUndefined.__mro__[0]) and hasattr(v, "_undefined_name"):
        raise UndefinedError(msg or f"Mandatory variable '{v._undefined_name}' not defined.")
    return v


def _f_ternary(v, a, b=None):
    return a if v else b


def _f_regex_replace(v, pattern, repl="", **_):
    return re.sub(pattern, re.sub(r"\\(\d)", r"\\\1", repl), str(v))


def _f_regex_search(v, pattern, **_):
    m = re.search(pattern, str(v))
    return m.group(0) if m else None


def _version_key(v: str):
    return [int(p) if p.isdigit() else p for p in re.split(r"[.\-]", str(v))]


def _t_version(a, b, op="=="):
    ka, kb = _version_key(a), _version_key(b)
    try:
        return {"==": ka == kb, "=": ka == kb, "!=": ka != kb, "<": ka < kb, "<=": ka <= kb, ">": ka > kb, ">=": ka >= kb,
                "lt": ka < kb, "le": ka <= kb, "gt": ka > kb, "ge": ka >= kb, "eq": ka == kb, "ne": ka != kb}[op]
    except TypeError:
        return False


class _GuardedEnv(ImmutableSandboxedEnvironment):
    """The Jinja sandbox plus limits on operators that can allocate without bound (learner-authored templates run on the server)."""
    intercepted_binops = frozenset(["*", "**"])

    def call_binop(self, context, operator, left, right):
        if operator == "*":
            seq, n = (left, right) if isinstance(right, int) else (right, left)
            if isinstance(seq, (str, list, tuple)) and isinstance(n, int) and len(seq) * max(n, 0) > 100_000:
                raise OverflowError("result too large for the training model")
        if operator == "**" and isinstance(right, int) and (right > 64 or right < -64):
            raise OverflowError("exponent too large for the training model")
        return super().call_binop(context, operator, left, right)


def _make_env() -> ImmutableSandboxedEnvironment:
    env = _GuardedEnv(undefined=StrictUndefined, trim_blocks=True, keep_trailing_newline=True)
    env.filters.update({"bool": _f_bool, "mandatory": _f_mandatory, "ternary": _f_ternary, "regex_replace": _f_regex_replace,
                        "regex_search": _f_regex_search, "to_json": json.dumps, "to_nice_json": lambda v: json.dumps(v, indent=4, sort_keys=True),
                        "basename": posixpath.basename, "dirname": posixpath.dirname, "quote": shlex.quote,
                        "from_json": json.loads, "to_yaml": lambda v: yaml.safe_dump(v, default_flow_style=False),
                        "b64encode": lambda v: __import__("base64").b64encode(str(v).encode()).decode(),
                        "split": lambda v, sep=None: str(v).split(sep)})
    env.tests.update({"version": _t_version, "version_compare": _t_version, "match": lambda v, p: bool(re.match(p, str(v))),
                      "search": lambda v, p: bool(re.search(p, str(v))), "success": lambda r: not r.get("failed"),
                      "succeeded": lambda r: not r.get("failed"), "failed": lambda r: bool(r.get("failed")),
                      "failure": lambda r: bool(r.get("failed")), "changed": lambda r: bool(r.get("changed")),
                      "skipped": lambda r: bool(r.get("skipped")), "skip": lambda r: bool(r.get("skipped"))})
    return env


ENV = _make_env()
awx_jinja.install(ENV)
_jsandbox.MAX_RANGE = 1000     # range() is capped lower than jinja's default: templates run on the server


def guard_template(src: str) -> None:
    """Refuse constructs that can burn CPU without bound: macros/call blocks (exponential recursion) and deeply nested loops."""
    try:
        tree = ENV.parse(src)
    except TemplateSyntaxError:
        return
    if any(True for _ in tree.find_all((_jnodes.Macro, _jnodes.CallBlock))):
        raise TemplateError("macros are not available in the training model")

    def depth(node, d=0) -> int:
        best = d
        for child in node.iter_child_nodes():
            best = max(best, depth(child, d + (1 if isinstance(child, _jnodes.For) else 0)))
        return best
    if depth(tree) > 2:
        raise TemplateError("loops nested more than two deep are not available in the training model")
_SINGLE = re.compile(r"\A\{\{(.*)\}\}\Z", re.S)      # a lone expression keeps its native type; surrounding whitespace makes it a string


class Templar:
    def __init__(self, vault_secrets: list[dict]) -> None:
        self.secrets = vault_secrets

    def _decrypt_refs(self, src: str, vars_: dict) -> dict:
        try:
            names = meta.find_undeclared_variables(ENV.parse(src))
        except TemplateSyntaxError:
            return vars_
        out = vars_
        for n in names:
            v = vars_.get(n)
            if isinstance(v, VaultStr):
                if out is vars_:
                    out = dict(vars_)
                out[n] = awx_vault.decrypt(str(v), self.secrets)
        return out

    def render(self, value: Any, vars_: dict) -> Any:
        if isinstance(value, VaultStr):
            return awx_vault.decrypt(str(value), self.secrets)
        if isinstance(value, str):
            if "{{" not in value and "{%" not in value:
                return value
            guard_template(value)
            ctx = self._decrypt_refs(value, vars_)
            m = _SINGLE.match(value)
            if m and "{{" not in m.group(1) and "{%" not in value:
                res = ENV.compile_expression(m.group(1).strip(), undefined_to_none=False)(**ctx)
                if isinstance(res, Undefined):
                    raise UndefinedError(res._undefined_message)
                return res
            return ENV.from_string(value).render(**ctx)
        if isinstance(value, list):
            return [self.render(v, vars_) for v in value]
        if isinstance(value, dict):
            return {k: self.render(v, vars_) for k, v in value.items()}
        return value

    def cond(self, expr: Any, vars_: dict) -> bool:
        if isinstance(expr, bool):
            return expr
        text = str(expr).strip()
        try:
            ctx = self._decrypt_refs("{{ " + text + " }}", vars_)
            res = ENV.compile_expression(text, undefined_to_none=False)(**ctx)
            if isinstance(res, Undefined):
                raise UndefinedError(res._undefined_message)
            if isinstance(res, str):
                low = res.strip().lower()
                return low not in ("false", "no") if low in ("true", "false", "yes", "no") else bool(res)
            return bool(res)
        except UndefinedError as exc:
            raise TaskFail(f"The conditional check '{text}' failed. The error was: error while evaluating conditional ({text}): {exc.message}")
        except (TemplateError, TypeError, ValueError, KeyError, AttributeError) as exc:
            raise TaskFail(f"The conditional check '{text}' failed. The error was: template error while templating string: {getattr(exc, 'message', exc)}")


# ── the executor ─────────────────────────────────────────────────────────────

_C = {"green": "\x1b[32m", "red": "\x1b[31m", "amber": "\x1b[33m", "cyan": "\x1b[36m", "grey": "\x1b[90m"}


def _col(color: str, text: str) -> str:
    return f"{_C[color]}{text}\x1b[0m"


def _norm_mod(name: str) -> str:
    base = name.split(".")[-1] if name.startswith(("ansible.builtin.", "ansible.legacy.")) else name
    return MODULE_ALIASES.get(base, base)


def _sha(text: str) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()[:12]


def _as_list(v) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


class Run:
    def __init__(self, *, playbook: str, files: dict[str, str], inv: dict, nodes: dict, machine: dict | None, vault_secrets: list[dict],
                 template_become: bool = False, limit: str = "", tags: list[str] | None = None, skip_tags: list[str] | None = None,
                 extra_vars: dict | None = None, check: bool = False, diff: bool = False, verbosity: int = 0,
                 revision: str = "", start_at_task: str = "", mode: str = "run", collections: set | None = None,
                 force_handlers: bool = False) -> None:
        self.playbook, self.files, self.inv = playbook, files, copy.deepcopy(inv)
        inv = self.inv
        self.nodes = copy.deepcopy(nodes)
        self.machine = machine or {}
        self.templar = Templar(vault_secrets)
        self.tbecome, self.limit = template_become, limit or ""
        self.tags, self.skip = set(tags or []), set(skip_tags or [])
        self.extra, self.check, self.diff, self.verbosity = extra_vars or {}, check, diff, verbosity
        self.members = group_members(inv)
        self.depths = group_depths(inv)
        self.out: list[str] = []
        self.recap: dict[str, dict] = {}
        self.tasks: list[dict] = []
        self.handlers_run: list[dict] = []
        self.fatal = ""
        self.errors: list[str] = []
        self.rc = 0
        self.runtime: dict[str, dict] = {}      # per-host registered vars and set_fact
        self.gathered: dict[str, dict] = {}
        self.touched: list[str] = []
        self.warnings: list[str] = []
        self.revision = revision
        self.start_at, self.mode = start_at_task or "", mode
        self.force_handlers = force_handlers
        self.host_results: dict[str, dict] = {}
        self._started = not self.start_at
        self.collections = set(collections or ()) | EE_COLLECTIONS
        self.implicit: set[str] = set()
        self.abort = False
        self._rescuing = 0
        self.failed_hosts: set[str] = set()
        self._inh: list[dict] = []
        self.rdefaults: dict = {}
        self.role_params: dict = {}
        self.last_fail: dict[str, dict] = {}
        self.async_jobs: dict[str, dict] = {}
        self.labels: dict[str, str] = {}
        self.controller: dict | None = None

    # -- vars ----------------------------------------------------------------
    def _file_vars(self, path: str) -> dict:
        for ext in ("", ".yml", ".yaml"):
            text = self.files.get(path + ext)
            if text is not None:
                if text.startswith("$ANSIBLE_VAULT"):  # a whole file encrypted with `ansible-vault encrypt`
                    try:
                        text = awx_vault.decrypt(text, self.templar.secrets)
                    except VaultError as exc:
                        raise PlayError(str(exc), None, path) from exc
                data = parse_yaml(text, path + ext)
                if data is None:
                    return {}
                if not isinstance(data, dict):
                    raise PlayError(f"Expected a dictionary YAML from /runner/project/{path + ext}. Got {type(data).__name__}", None, path)
                return dict(data)
        return {}

    def inventory_vars(self, name: str) -> dict:
        h = self.inv["hosts"][name]
        v: dict = {}
        v.update(self.inv.get("vars") or {})
        groups = host_groups(self.inv, name, self.members)
        ordered = sorted(groups, key=lambda g: (self.depths.get(g, 1), g))
        v.update((self.inv["groups"].get("all") or {}).get("vars") or {})
        for g in ordered:
            v.update((self.inv["groups"].get(g) or {}).get("vars") or {})
        v.update(self._file_vars("group_vars/all"))
        for g in ordered:
            v.update(self._file_vars(f"group_vars/{g}"))
        v.update(h.get("vars") or {})
        v.update(self._file_vars(f"host_vars/{name}"))
        return v

    def base_vars(self, name: str) -> dict:
        v = self.inventory_vars(name)
        v.update(self.gathered.get(name, {}))
        v.setdefault("ansible_facts", {})
        v.setdefault("inventory_hostname", name)
        v["inventory_hostname"] = name
        v["inventory_hostname_short"] = name.split(".")[0]
        v["group_names"] = host_groups(self.inv, name, self.members)
        v["groups"] = {g: sorted(ms) for g, ms in self.members.items()}
        v["playbook_dir"] = "/runner/project"
        v["ansible_check_mode"] = self.check
        v["ansible_version"] = {"full": "2.16.3", "major": 2, "minor": 16}
        v["hostvars"] = {n: {**self.inventory_vars(n), "inventory_hostname": n, **self.gathered.get(n, {})} for n in self.inv["hosts"]}
        return v

    def eff_vars(self, name: str, play_vars: dict, scope_vars: dict) -> dict:
        v = dict(self.rdefaults)                 # role defaults: the lowest precedence of all
        v.update(self.base_vars(name))
        v.update(play_vars)
        v.update(scope_vars)
        v.update(self.runtime.get(name, {}))
        v.update(self.role_params)
        v.update(self.extra)
        return v

    # -- connection ------------------------------------------------------------
    def find_node(self, address: str) -> dict | None:
        if address in self.nodes:
            return self.nodes[address]
        for n in self.nodes.values():
            if address in (n.get("ip"), n.get("fqdn")):
                return n
        return None

    def _controller(self) -> dict:
        """The execution environment itself: `localhost`, `connection: local`, `delegate_to: localhost`. Never exported as a managed node."""
        if self.controller is None:
            self.controller = {"name": "localhost", "fqdn": "localhost", "ip": "127.0.0.1", "reachable": True, "controller": True,
                               "facts": {"os_family": "RedHat", "distribution": "Fedora", "major": 39, "hostname": "awx-ee", "mem_mb": 15921},
                               "ssh_users": {}, "repo": {}, "packages": {}, "services": {}, "files": {}, "users": {}, "dirs": [], "reboots": 0}
        return self.controller

    def connect(self, name: str, vars_: dict) -> tuple[dict, str, bool]:
        address = str(vars_.get("ansible_host") or name)
        if str(vars_.get("ansible_connection", "")) == "local" or name in self.implicit or address in ("localhost", "127.0.0.1"):
            return self._controller(), "runner", True
        node = self.find_node(address)
        user = str(vars_.get("ansible_user") or self.machine.get("username") or "awx")
        if node is None:
            raise TaskFail(f"Failed to connect to the host via ssh: ssh: Could not resolve hostname {address}: Name or service not known",
                           unreachable=True)
        if not node.get("reachable", True):
            raise TaskFail(f"Failed to connect to the host via ssh: ssh: connect to host {address} port 22: Connection timed out", unreachable=True)
        acct = (node.get("ssh_users") or {}).get(user)
        fp = self.machine.get("ssh_fp")
        ok = bool(acct) and ((fp and fp in (acct.get("authorized_fps") or [])) or
                             (acct.get("password_auth") and self.machine.get("password_fp") and
                              self.machine.get("password_fp") == acct.get("password_fp")))
        if not ok:
            methods = "publickey,gssapi-keyex,gssapi-with-mic" if not (acct or {}).get("password_auth") else "publickey,password"
            raise TaskFail(f"Failed to connect to the host via ssh: {user}@{address}: Permission denied ({methods}).", unreachable=True)
        return node, user, True

    def privilege(self, node: dict, user: str, become: bool, become_user: str, vars_: dict) -> tuple[str, bool]:
        """(effective user, is_root). Raises TaskFail for sudo problems."""
        if not become:
            return user, user == "root"
        target = become_user or "root"
        if user == "root" or node.get("controller"):
            return target, target == "root"
        acct = (node.get("ssh_users") or {}).get(user) or {}
        mode = acct.get("sudo", "none")
        if mode == "nopasswd":
            return target, target == "root"
        pw_fp = self.machine.get("become_password_fp")
        if not pw_fp:
            raise TaskFail("Missing sudo password")
        if mode == "password" and pw_fp == acct.get("sudo_password_fp"):
            return target, target == "root"
        raise TaskFail("Incorrect sudo password")

    # -- output ----------------------------------------------------------------
    def line(self, text: str = "") -> None:
        self.out.append(text)

    def banner(self, kind: str, name: str) -> None:
        self.line()
        self.line(_col("cyan", f"{kind} [{name}] " + "*" * max(4, 72 - len(kind) - len(name))))

    def rec(self, host: str, key: str) -> None:
        r = self.recap.setdefault(host, {"ok": 0, "changed": 0, "unreachable": 0, "failed": 0, "skipped": 0, "rescued": 0, "ignored": 0})
        r[key] += 1
        if key == "changed":
            r["ok"] += 1  # like ansible: ok= counts changed tasks too

    # -- top level ---------------------------------------------------------------
    def execute(self) -> dict:
        token = awx_jinja.CUR_RUN.set(self)
        try:
            self._execute()
        finally:
            awx_jinja.CUR_RUN.reset(token)
        return self.result()

    def _execute(self) -> None:
        try:
            text = self.files.get(self.playbook)
            if text is None:
                raise PlayError(f"the playbook: {self.playbook} could not be found")
            plays = self._load_plays(self.playbook, text)
            hosts_all, missing = match_pattern("all", self.inv, self.members)
            limit_hosts: set[str] | None = None
            if self.limit.strip():
                lh, miss = match_pattern(self.limit, self.inv, self.members)
                if not lh:
                    raise PlayError("Specified inventory, host pattern and/or --limit leaves us with no hosts to target.")
                for m in miss:
                    self.warnings.append(f"Could not match supplied host pattern, ignoring: {m}")
                limit_hosts = set(lh)
            self._validate_static(plays)
            if self.start_at and not self._has_task(plays, self.start_at):
                raise PlayError(f'No matching task "{self.start_at}" found. Note: --start-at-task can only follow static includes.')
            if self.mode != "run":
                self._preview(plays, limit_hosts)
                return
            for play in plays:
                self._play(play, limit_hosts)
        except PlayError as exc:
            self.fatal = exc.msg
            self.line()
            self.line(_col("red", "ERROR! " + exc.msg))
            self.rc = 1
        except Exception as exc:  # the model must never take the console down with a learner's malformed input
            self.fatal = f"the training model could not run this playbook ({exc.__class__.__name__}: {exc})"
            self.line()
            self.line(_col("red", "ERROR! " + self.fatal))
            self.rc = 1
        self._finish()

    # -- static checks, --syntax-check, --list-* -------------------------------------------------
    def _static_tasks(self, plays: list):
        """(play ref, role name or '', task, path) for every task the play will load, handlers excluded; blocks are flattened."""
        for ref in plays:
            path, play = ref
            seqs = [("", _as_list(play.get("pre_tasks")), path)]
            for role in _as_list(play.get("roles")):
                rname = str(role.get("role") or role.get("name")) if isinstance(role, dict) else str(role)
                seqs.append((rname, self._load_list(f"roles/{rname}/tasks/main"), f"roles/{rname}/tasks/main.yml"))
            seqs += [("", _as_list(play.get("tasks")), path), ("", _as_list(play.get("post_tasks")), path)]
            for rname, seq, p in seqs:
                yield from self._walk_static(ref, rname, seq, p, set())

    def _walk_static(self, ref, rname, seq, path, tags, depth=0):
        for task in seq:
            if not isinstance(task, dict):
                raise PlayError(f"A task must be a dictionary, got {type(task).__name__}\n\nThe error appears to be in '/runner/project/{path}'.", None, path)
            ttags = {str(t) for t in _as_list(task.get("tags"))} | tags
            if "block" in task:
                for key in ("block", "rescue", "always"):
                    yield from self._walk_static(ref, rname, _as_list(task.get(key)), path, ttags, depth)
                continue
            yield ref, rname, task, path, ttags
            action = self._action_of(task, path)
            if action[0] == "import_tasks" and depth < 6:
                target = action[1] if isinstance(action[1], str) else str((action[1] or {}).get("file") or (action[1] or {}).get("_raw_params") or "")
                if "{{" not in target and target in self.files:
                    yield from self._walk_static(ref, rname, self._load_list(target[:-4] if target.endswith(".yml") else target), target, ttags, depth + 1)

    def _validate_static(self, plays: list) -> None:
        for _ref, _r, task, path, _t in self._static_tasks(plays):
            self._action_of(task, path)
        for path, play in plays:
            for h in _as_list(play.get("handlers")):
                if isinstance(h, dict) and "block" not in h:
                    self._action_of(h, path)

    def _has_task(self, plays: list, name: str) -> bool:
        return any(fnmatch.fnmatchcase(str(t.get("name") or ""), name) or str(t.get("name") or "") == name for _a, _b, t, _c, _d in self._static_tasks(plays))

    def _preview(self, plays: list, limit_hosts) -> None:
        mode = self.mode
        self.line()
        self.line(f"playbook: {self.playbook}")
        if mode == "syntax":
            return
        by_play: dict[int, list] = {}
        for ref, rname, task, path, tags in self._static_tasks(plays):
            by_play.setdefault(id(ref), []).append((rname, task, tags))
        for n, ref in enumerate(plays, 1):
            path, play = ref
            pattern = ":".join(str(p) for p in _as_list(play.get("hosts")))
            try:
                pattern = str(self.templar.render(pattern, {**self.extra}))
            except (UndefinedError, VaultError):
                pass
            ptags = [str(t) for t in _as_list(play.get("tags"))]
            self.line()
            self.line(f"  play #{n} ({pattern}): {play.get('name') or pattern}\tTAGS: [{', '.join(ptags)}]")
            entries = by_play.get(id(ref), [])
            if mode == "list_hosts":
                hosts, _m = match_pattern(pattern, self.inv, self.members)
                if limit_hosts is not None:
                    hosts = [h for h in hosts if h in limit_hosts]
                self.line(f"    pattern: {[a for a in re.split(r'[:,]', pattern) if a]}")
                self.line(f"    hosts ({len(hosts)}):")
                for h in hosts:
                    self.line(f"      {h}")
            elif mode == "list_tasks":
                self.line("    tasks:")
                for rname, task, tags in entries:
                    tg = sorted(tags | {str(t) for t in ptags})
                    if not self._tag_selected(set(tg)):
                        continue
                    name = str(task.get("name") or next((k for k in task if k not in TASK_KEYS), "task"))
                    self.line(f"      {(rname + ' : ') if rname else ''}{name}\tTAGS: [{', '.join(tg)}]")
            elif mode == "list_tags":
                alltags = sorted({t for _r, _t, tags in entries for t in tags} | set(ptags))
                self.line(f"      TASK TAGS: [{', '.join(alltags)}]")

    def _load_plays(self, path: str, text: str) -> list:
        data = parse_yaml(text, path)
        if data is None:
            raise PlayError("Empty playbook, nothing to do")
        if not isinstance(data, list):
            raise PlayError(f"A playbook must be a list of plays, got a {type(data).__name__} instead\n\n"
                            f"The error appears to be in '/runner/project/{path}': line 1, column 1.")
        plays: list = []
        for entry in data:
            if not isinstance(entry, dict):
                raise PlayError(f"playbook entries must be either import_playbook or a play (a dict), got {type(entry).__name__}")
            if "import_playbook" in entry:
                target = str(entry["import_playbook"])
                if target not in self.files:
                    raise PlayError(f"Unable to retrieve file contents\nCould not find or access '{target}'")
                plays.extend(self._load_plays(target, self.files[target]))
                continue
            for k in entry:
                if k not in PLAY_KEYS:
                    raise PlayError(f"'{k}' is not a valid attribute for a Play\n\nThe error appears to be in '/runner/project/{path}': "
                                    f"line {getattr(entry, 'line', 1)}, column {getattr(entry, 'col', 1)}.", getattr(entry, "line", None), path)
            if "hosts" not in entry:
                raise PlayError("the field 'hosts' is required but was not set\n\nThe error appears to be in "
                                f"'/runner/project/{path}': line {getattr(entry, 'line', 1)}, column {getattr(entry, 'col', 1)}.",
                                getattr(entry, "line", None), path)
            plays.append((path, entry))
        return plays

    def _batches(self, serial: Any, hosts: list[str]) -> list[list[str]]:
        if serial in (None, "", 0, "0"):
            return [list(hosts)]
        specs = _as_list(serial)
        out: list[list[str]] = []
        i = k = 0
        total = len(hosts)
        while i < total:
            spec = specs[min(k, len(specs) - 1)]
            try:
                spec = self.templar.render(spec, {**self.extra})
                text = str(spec).strip()
                size = max(1, int(total * float(text[:-1]) / 100)) if text.endswith("%") else int(text)
            except (ValueError, TypeError, UndefinedError, VaultError):
                raise PlayError(f"The serial value '{spec}' is not valid: it must be a number, a percentage such as 30%, or a list of those.")
            if size < 1:
                raise PlayError("serial must be at least 1")
            out.append(hosts[i:i + size])
            i += size
            k += 1
        return out

    def _play(self, play_ref, limit_hosts) -> None:
        path, play = play_ref
        pname = str(play.get("name") or ",".join(map(str, _as_list(play.get("hosts")))))
        pattern = play.get("hosts")
        pattern = ":".join(str(p) for p in _as_list(pattern))
        try:
            pattern = str(self.templar.render(pattern, {**self.extra}))
        except (UndefinedError, VaultError):
            pass
        self.banner("PLAY", pname)
        hosts, missing = match_pattern(pattern, self.inv, self.members)
        atoms = [a for a in re.split(r"[:,]", pattern) if a.strip()]
        if not hosts and atoms and all(a in ("localhost", "127.0.0.1") for a in atoms) and not any(a in self.inv["hosts"] for a in atoms):
            self.inv["hosts"]["localhost"] = {"vars": {"ansible_connection": "local"}, "groups": [], "enabled": True, "implicit": True}
            self.implicit.add("localhost")
            self.warnings.append("provided hosts list is empty, only localhost is available")
            self.line(_col("amber", "[WARNING]: provided hosts list is empty, only localhost is available. Note that the implicit localhost does not match 'all'"))
            hosts, missing = ["localhost"], []
        for m in missing:
            self.warnings.append(f"Could not match supplied host pattern, ignoring: {m}")
            self.line(_col("amber", f"[WARNING]: Could not match supplied host pattern, ignoring: {m}"))
        if limit_hosts is not None:
            hosts = [h for h in hosts if h in limit_hosts]
        hosts = [h for h in hosts if h not in self.failed_hosts]
        if not hosts:
            self.line(_col("cyan", "skipping: no hosts matched"))
            return
        for h in hosts:
            self.recap.setdefault(h, {"ok": 0, "changed": 0, "unreachable": 0, "failed": 0, "skipped": 0, "rescued": 0, "ignored": 0})
        play_vars = play.get("vars") or {}
        ctx = {"play": play, "path": path, "pvars": play_vars, "handlers": [], "notified": {h: [] for h in hosts}, "pname": pname,
               "become": play.get("become"), "become_user": play.get("become_user"), "dead": set(), "gone": set(), "unreach": set(),
               "batch": list(hosts)}
        self.rdefaults, self.role_params = {}, {}
        for vf in _as_list(play.get("vars_files")):
            data = self._file_vars(str(vf))
            play_vars = {**play_vars, **data}
        ctx["pvars"] = play_vars
        role_tasks, role_handlers, role_vars = self._expand_roles(play, ctx)
        ctx["pvars"] = {**ctx["pvars"], **role_vars}
        ctx["handlers"] = self._flatten_handlers(role_handlers + _as_list(play.get("handlers")), path)
        gather = str(play.get("gather_facts", True)).lower() not in ("false", "no", "0")
        batches = self._batches(play.get("serial"), hosts)
        for batch in batches:
            if self.abort:
                break
            ctx["batch"], ctx["gone"], ctx["dead"], ctx["unreach"] = list(batch), set(), set(), set()
            alive = list(batch)
            if len(batches) > 1:
                self.line()
                self.line(_col("grey", f"(serial batch: {', '.join(batch)})"))
            if gather:
                self._gather(alive, ctx)
            self._run_tasks(_as_list(play.get("pre_tasks")), alive, ctx, {}, path)
            self._flush(alive, ctx)
            self._run_tasks(role_tasks + _as_list(play.get("tasks")), alive, ctx, {}, path)
            self._flush(alive, ctx)
            self._run_tasks(_as_list(play.get("post_tasks")), alive, ctx, {}, path)
            self._flush(alive, ctx)
            if _truthy(play.get("force_handlers")) or self.force_handlers:
                self._flush([h for h in batch if h not in ctx["unreach"]], ctx)
            if ctx["gone"] and len(ctx["gone"]) >= len(batch) and not self.abort:
                self.line()
                self.line(_col("red", "NO MORE HOSTS LEFT " + "*" * 55))
                if len(batches) > 1:
                    self.abort = True
            else:
                self._policy([], ctx)
        self.abort = False

    def _policy(self, alive: list[str], ctx: dict) -> None:
        """max_fail_percentage: when too large a share of the batch has failed, the rest of the play (and later batches) is aborted."""
        mfp = ctx["play"].get("max_fail_percentage")
        if mfp is None or not ctx["gone"] or self._rescuing:
            return
        try:
            limit = float(str(self.templar.render(mfp, self.extra)).rstrip("%"))
        except (ValueError, TypeError, UndefinedError, VaultError):
            raise PlayError("max_fail_percentage must be a number")
        if len(ctx["gone"]) * 100.0 / max(1, len(ctx["batch"])) > limit:
            alive.clear()
            self.abort = True

    # -- roles / includes ----------------------------------------------------------
    def _role_dir(self, name: str) -> str:
        base = f"roles/{name}"
        if not any(p.startswith(base + "/") for p in self.files):
            raise PlayError(f"the role '{name}' was not found in /runner/project/roles:/runner/project\n\nThe error appears to be in "
                            f"'/runner/project/{self.playbook}': line 1, column 3.", None, self.playbook)
        return base

    @staticmethod
    def _annotate(task: Any, path: str) -> Any:
        """Remember which file a role's task came from, so templates and files are found in the role and errors name the right file."""
        if not isinstance(task, dict):
            return task
        out = LDict(task)
        out.line, out.col = getattr(task, "line", 0), getattr(task, "col", 0)
        out["__path__"] = path
        return out

    def _expand_roles(self, play: dict, ctx: dict):
        tasks: list = []
        handlers: list = []
        rvars: dict = {}
        for role in _as_list(play.get("roles")):
            name = str(role.get("role") or role.get("name")) if isinstance(role, dict) else str(role)
            base = self._role_dir(name)
            self.rdefaults.update(self._file_vars(f"{base}/defaults/main"))
            rvars.update(self._file_vars(f"{base}/vars/main"))
            if isinstance(role, dict):
                self.role_params.update({k: v for k, v in role.items() if k not in ("role", "name", "tags", "when", "become", "become_user")})
            when = [role["when"]] if isinstance(role, dict) and "when" in role else []
            rtags = [str(t) for t in _as_list(role.get("tags"))] if isinstance(role, dict) else []
            rpath = f"{base}/tasks/main.yml"
            seq = [self._annotate(t, rpath) for t in self._load_list(f"{base}/tasks/main")]
            if when or rtags:
                seq = [{"block": seq, **({"when": when} if when else {}), **({"tags": rtags} if rtags else {})}]
            tasks += seq
            handlers += self._load_list(f"{base}/handlers/main")
        return tasks, handlers, rvars

    def _load_list(self, path: str) -> list:
        for ext in ("", ".yml", ".yaml"):
            if path + ext in self.files:
                data = parse_yaml(self.files[path + ext], path + ext)
                if data is None:
                    return []
                if not isinstance(data, list):
                    raise PlayError(f"A tasks file must be a list, got {type(data).__name__}: {path + ext}", None, path + ext)
                return data
        return []

    def _flatten_handlers(self, handlers: list, path: str) -> list:
        out = []
        for h in handlers:
            if isinstance(h, dict):
                out.append(h)
        return out

    # -- facts -----------------------------------------------------------------------
    def facts_for(self, name: str, node: dict, vars_: dict) -> dict:
        f = node.get("facts") or {}
        major = str(f.get("major", "9"))
        debian = f.get("os_family") == "Debian"
        facts = {"ansible_hostname": f.get("hostname", node.get("name", name).split(".")[0]), "ansible_fqdn": node.get("fqdn", name),
                 "ansible_nodename": node.get("fqdn", name), "ansible_domain": node.get("fqdn", name).partition(".")[2],
                 "ansible_distribution": f.get("distribution", "Rocky"), "ansible_os_family": f.get("os_family", "RedHat"),
                 "ansible_distribution_major_version": major, "ansible_distribution_version": str(f.get("version", f"{major}.3")),
                 "ansible_memtotal_mb": f.get("mem_mb", 3921), "ansible_processor_vcpus": f.get("vcpus", 2),
                 "ansible_processor_count": 1, "ansible_architecture": "x86_64", "ansible_kernel": f.get("kernel", "5.14.0-362.el9.x86_64"),
                 "ansible_system": "Linux", "ansible_pkg_mgr": "apt" if debian else "dnf", "ansible_python_version": "3.9.18",
                 "ansible_default_ipv4": {"address": node.get("ip", ""), "interface": "eth0"},
                 "ansible_all_ipv4_addresses": [node.get("ip", "")], "ansible_service_mgr": "systemd",
                 "ansible_date_time": {"date": "2026-10-26", "time": "09:00:00", "year": "2026", "month": "10", "day": "26",
                                       "iso8601": "2026-10-26T09:00:00Z", "epoch": "1792998000", "tz": "UTC"},
                 "ansible_mounts": [{"mount": "/", "device": "/dev/mapper/rl-root", "fstype": "xfs",
                                     "size_total": int(f.get("disk_total_gb", 50)) * 1024 ** 3,
                                     "size_available": int(float(f.get("disk_free_gb", 38)) * 1024 ** 3)}],
                 "ansible_user_id": vars_.get("ansible_user") or self.machine.get("username") or "awx",
                 "ansible_selinux": {"status": "enabled", "mode": f.get("selinux", "enforcing")}}
        local: dict = {}
        for path, entry in sorted((node.get("files") or {}).items()):
            if path.startswith("/etc/ansible/facts.d/") and path.endswith(".fact"):
                key = posixpath.basename(path)[:-5]
                text = (entry or {}).get("content", "")
                try:
                    local[key] = json.loads(text)
                except ValueError:
                    import configparser
                    cp = configparser.ConfigParser()
                    try:
                        cp.read_string(text)
                        local[key] = {sec: dict(cp.items(sec)) for sec in cp.sections()}
                    except configparser.Error:
                        local[key] = "error loading facts as JSON or ini - please check content: " + path
        facts["ansible_local"] = local
        facts["ansible_facts"] = {k[len("ansible_"):]: v for k, v in facts.items() if k.startswith("ansible_")}
        return facts

    def _gather(self, hosts: list[str], ctx: dict) -> None:
        self.banner("TASK", "Gathering Facts")
        for h in list(hosts):
            vars_ = self.eff_vars(h, ctx["pvars"], {})
            try:
                node, user, _ = self.connect(h, vars_)
                self.privilege(node, user, bool(ctx["become"] if ctx["become"] is not None else self.tbecome), ctx["become_user"] or "", vars_)
            except TaskFail as exc:
                self._report_fail(h, exc, ctx, gather=True)
                hosts.remove(h)
                self._gone(h, ctx, unreachable=bool(exc.extra.get("unreachable")))
                continue
            self.gathered[h] = self.facts_for(h, node, vars_)
            self.line(_col("green", f"ok: [{h}]"))
            self.rec(h, "ok")
            self.touched.append(h) if h not in self.touched else None

    def _gone(self, host: str, ctx: dict, *, unreachable: bool = False) -> None:
        ctx["gone"].add(host)
        self.failed_hosts.add(host)
        if unreachable:
            ctx["unreach"].add(host)
        else:
            ctx["dead"].add(host)

    # -- task engine -------------------------------------------------------------------
    def _run_tasks(self, seq: list, alive: list[str], ctx: dict, scope_vars: dict, path: str, inherited_tags: set | None = None) -> None:
        inherited_tags = inherited_tags or set()
        for task in seq:
            if not alive:
                return
            if not isinstance(task, dict):
                raise PlayError(f"A task must be a dictionary, got {type(task).__name__}\n\nThe error appears to be in "
                                f"'/runner/project/{path}'.", None, path)
            tpath = task.get("__path__") or path
            if "block" in task:
                self._block(task, alive, ctx, scope_vars, tpath, inherited_tags)
                self._policy(alive, ctx)
                continue
            action = self._action_of(task, tpath)
            ttags = {str(t) for t in _as_list(task.get("tags"))} | inherited_tags
            if not self._started:
                if action[0] in ("import_tasks", "import_role"):
                    pass            # static: --start-at-task can look inside
                elif action[0] in _FLOW:
                    continue
                elif fnmatch.fnmatchcase(self._task_name(task, action), self.start_at):
                    self._started = True
                else:
                    continue
            if not self._tag_selected(ttags):
                continue
            if action[0] in ("include_tasks", "import_tasks"):
                self._include(task, action, alive, ctx, scope_vars, tpath, ttags)
                self._policy(alive, ctx)
                continue
            if action[0] in ("include_role", "import_role"):
                self._include_role(task, action, alive, ctx, scope_vars, tpath, ttags)
                self._policy(alive, ctx)
                continue
            if action[0] in ("include_vars", "add_host", "group_by"):
                self._flow_module(task, action, alive, ctx, scope_vars, tpath)
                continue
            if action[0] == "meta":
                raw = str(action[1] if not isinstance(action[1], dict) else action[1].get("_raw_params", "")).strip()
                self.banner("META", raw)
                if raw == "flush_handlers":
                    self._flush(alive, ctx)
                elif raw == "end_play":
                    alive.clear()
                elif raw == "end_host":
                    alive.clear()
                elif raw in ("clear_facts",):
                    self.gathered.clear()
                elif raw not in ("noop", "refresh_inventory", "reset_connection", "clear_host_errors", "end_batch"):
                    raise PlayError(f"invalid meta task: '{raw}'", None, tpath)
                continue
            self._run_task(task, action, alive, ctx, scope_vars, tpath)
            self._policy(alive, ctx)

    def _tag_selected(self, ttags: set) -> bool:
        if "never" in ttags and not (self.tags & ttags):
            return False
        if self.skip & ttags:
            return False
        if "always" in ttags:
            return True
        if not self.tags or "all" in self.tags:
            return True
        if "tagged" in self.tags and ttags:
            return True
        if "untagged" in self.tags and not ttags:
            return True
        return bool(self.tags & ttags)

    def _action_of(self, task: dict, path: str) -> tuple[str, Any]:
        cands = [k for k in task if k not in TASK_KEYS and not str(k).startswith("with_")]
        line = getattr(task, "line", None)
        loc = f"\n\nThe error appears to be in '/runner/project/{path}': line {line or '?'}, column {getattr(task, 'col', '?')}."
        if "action" in task and not cands:
            a = task["action"]
            if isinstance(a, dict):
                return str(a.get("module")), {k: v for k, v in a.items() if k != "module"}
            if isinstance(a, str):
                parts = a.split(None, 1)
                return parts[0], parts[1] if len(parts) > 1 else ""
        if len(cands) > 1:
            raise PlayError(f"conflicting action statements: {', '.join(map(str, cands))}{loc}", line, path)
        if not cands:
            raise PlayError(f"couldn't resolve module/action '{task.get('name', '')}'. This often indicates a misspelling, missing collection, "
                            f"or incorrect module path.{loc}", line, path)
        name = str(cands[0])
        short = self._resolve_module(name)
        if short is None:
            raise PlayError(f"couldn't resolve module/action '{name}'. This often indicates a misspelling, missing collection, or incorrect "
                            f"module path.{loc}", line, path)
        return short, task[name]

    def _resolve_module(self, name: str) -> str | None:
        """Module key for an action name, or None when Ansible would not find it (typo, or collection not installed)."""
        if name.count(".") >= 2:
            coll, _, mod = name.rpartition(".")
            if coll not in self.collections:
                return None
            if coll in ("ansible.builtin", "ansible.legacy"):
                pass
            elif mod not in awx_modules.COLLECTION_MODULES.get(coll, ()):
                return None
            short = mod
        elif name.count(".") == 1:
            return None
        else:
            short = name
        if short in _FLOW:
            return short
        short = MODULE_ALIASES.get(short, short)
        if short in awx_modules.COMMUNITY_GENERAL and name.count(".") == 0 and "community.general" not in self.collections:
            return None
        if short in MODULE_SPECS or short in awx_modules.EXT_NAMES or short in awx_modules.REAL_UNSIMULATED:
            return short
        return None

    def _block(self, task: dict, alive: list[str], ctx: dict, scope_vars: dict, path: str, inherited: set) -> None:
        tags = {str(t) for t in _as_list(task.get("tags"))} | inherited
        bvars = {**scope_vars, **(task.get("vars") or {})}
        saved_become, saved_user = ctx["become"], ctx["become_user"]
        if "become" in task:
            ctx["become"] = task["become"]
        if "become_user" in task:
            ctx["become_user"] = task["become_user"]
        self._inh.append({"frame": {k: task[k] for k in INHERIT if k in task}, "when": _as_list(task.get("when"))})
        has_rescue = bool(task.get("rescue"))
        entered = list(alive)
        before_dead = set(ctx["dead"])
        try:
            self._rescuing += 1 if has_rescue else 0
            try:
                self._run_tasks(_as_list(task.get("block")), alive, ctx, bvars, path, tags)
            finally:
                self._rescuing -= 1 if has_rescue else 0
            failed_now = [h for h in entered if h in ctx["dead"] and h not in before_dead]
            if failed_now and has_rescue:
                for h in failed_now:
                    ctx["dead"].discard(h)
                    ctx["gone"].discard(h)
                    self.failed_hosts.discard(h)
                    if h not in alive:
                        alive.append(h)
                    self.rec(h, "rescued")
                    # rescue clears the failure counted for the host
                    self.recap[h]["failed"] = max(0, self.recap[h]["failed"] - 1)
                    fail = self.last_fail.get(h, {})
                    self.runtime.setdefault(h, {}).update({
                        "ansible_failed_task": {"name": fail.get("task", ""), "action": fail.get("module", ""), "path": f"/runner/project/{path}"},
                        "ansible_failed_result": {"msg": fail.get("msg", ""), "failed": True, "changed": False}})
                self._run_tasks(_as_list(task.get("rescue")), [h for h in alive if h in failed_now], ctx, bvars, path, tags)
                for h in failed_now:           # a host whose rescue also failed has left `alive`
                    if h not in alive and h not in ctx["dead"]:
                        pass
            if task.get("always"):
                still_failed = [h for h in entered if h in ctx["dead"] and h not in alive]
                ah = list(alive) + still_failed
                self._run_tasks(_as_list(task.get("always")), ah, ctx, bvars, path, tags)
                for h in list(alive):
                    if h not in ah:
                        alive.remove(h)
        finally:
            self._inh.pop()
            ctx["become"], ctx["become_user"] = saved_become, saved_user

    def _include(self, task: dict, action, alive, ctx, scope_vars, path, ttags) -> None:
        target = action[1] if isinstance(action[1], str) else str((action[1] or {}).get("file") or (action[1] or {}).get("_raw_params") or "")
        try:
            target = str(self.templar.render(target, self.eff_vars(alive[0], ctx["pvars"], scope_vars)))
        except (UndefinedError, VaultError) as exc:
            raise PlayError(f"The task includes an option with an undefined variable. The error was: {getattr(exc, 'message', exc)}")
        self._inc_depth = getattr(self, "_inc_depth", 0) + 1
        if self._inc_depth > 8:
            raise PlayError("include_tasks nested too deeply (possible recursion)", None, path)
        items = self._load_list(target[:-4] if target.endswith(".yml") else target)
        if not items and target not in self.files and target + ".yml" not in self.files:
            raise PlayError(f"Could not find or access '{target}'\nSearched in:\n\t/runner/project/{target}", None, path)
        self._inh.append({"frame": {k: task[k] for k in INHERIT if k in task}, "when": _as_list(task.get("when"))})
        try:
            self._run_tasks(items, alive, ctx, {**scope_vars, **(task.get("vars") or {})}, target, ttags)
        finally:
            self._inc_depth -= 1
            self._inh.pop()

    def _include_role(self, task: dict, action, alive, ctx, scope_vars, path, ttags) -> None:
        a = action[1] if isinstance(action[1], dict) else {"name": action[1]}
        name = str(self.templar.render(a.get("name") or a.get("role") or "", self.eff_vars(alive[0], ctx["pvars"], scope_vars)))
        base = self._role_dir(name)
        tasks_from = str(a.get("tasks_from", "main"))
        self.rdefaults.update(self._file_vars(f"{base}/defaults/main"))
        rvars = self._file_vars(f"{base}/vars/main")
        items = self._load_list(f"{base}/tasks/{tasks_from[:-4] if tasks_from.endswith('.yml') else tasks_from}")
        if not items and not any(p.startswith(f"{base}/tasks/{tasks_from}") for p in self.files):
            raise PlayError(f"Could not find specified file in role: tasks/{tasks_from}.yml", None, path)
        saved = dict(ctx["pvars"])
        ctx["pvars"] = {**ctx["pvars"], **rvars}
        self._inh.append({"frame": {k: task[k] for k in INHERIT if k in task}, "when": _as_list(task.get("when"))})
        extra = dict(a.get("vars") or {})
        try:
            self._run_tasks(items, alive, ctx, {**scope_vars, **(task.get("vars") or {}), **extra}, f"{base}/tasks/{tasks_from}.yml", ttags)
        finally:
            self._inh.pop()
            ctx["pvars"] = saved
        extra_handlers = self._load_list(f"{base}/handlers/main")
        known = {str(h.get("name")) for h in ctx["handlers"]}
        ctx["handlers"] += [h for h in extra_handlers if isinstance(h, dict) and str(h.get("name")) not in known]

    def _flow_module(self, task: dict, action, alive, ctx, scope_vars, path) -> None:
        """include_vars, add_host and group_by run once per host but have no node effect."""
        mod = action[0]
        self.banner("TASK", self._task_name(task, action))
        raw = action[1]
        for h in list(alive):
            vars_ = self.eff_vars(h, ctx["pvars"], {**scope_vars, **(task.get("vars") or {})})
            try:
                if any(not self.templar.cond(e, vars_) for e in _as_list(task.get("when"))):
                    self.line(_col("cyan", f"skipping: [{h}]"))
                    self.rec(h, "skipped")
                    continue
                args = {"file": raw} if isinstance(raw, str) and mod == "include_vars" else (
                    {"key": raw} if isinstance(raw, str) and mod == "group_by" else self.templar.render(raw if isinstance(raw, dict) else {}, vars_))
                if isinstance(args.get("file"), str):
                    args["file"] = self.templar.render(args["file"], vars_)
                res = getattr(awx_modules, f"flow_{mod}")(self, h, args, vars_)
            except (TaskFail, UndefinedError, VaultError, TemplateError) as exc:
                msg = getattr(exc, "message", None) or getattr(exc, "msg", None) or str(exc)
                self._report_fail(h, TaskFail(str(msg)), ctx, task=task, tname=self._task_name(task, action), path=path)
                alive.remove(h)
                self._gone(h, ctx)
                continue
            self.line(_col("amber" if res.get("changed") else "green", f"{'changed' if res.get('changed') else 'ok'}: [{h}]"))
            self.rec(h, "changed" if res.get("changed") else "ok")

    def _task_name(self, task: dict, action) -> str:
        return str(task.get("name") or action[0])

    def _effective(self, task: dict) -> dict:
        """The task with what its enclosing blocks / includes hand down: when (accumulated), become, ignore_errors, delegate_to, ..."""
        if not self._inh:
            return task
        eff = LDict(task)
        eff.line, eff.col = getattr(task, "line", 0), getattr(task, "col", 0)
        merged: dict = {}
        for fr in self._inh:
            merged.update(fr["frame"])
        for k, v in merged.items():
            if k not in task:
                eff[k] = v
        whens = [w for fr in self._inh for w in fr["when"]] + _as_list(task.get("when"))
        if whens:
            eff["when"] = whens
        return eff

    def _run_task(self, task: dict, action, alive: list[str], ctx: dict, scope_vars: dict, path: str) -> None:
        task = self._effective(task)
        tname = self._task_name(task, action)
        self.banner("TASK", tname)
        line = getattr(task, "line", None)
        if self.verbosity >= 2:
            self.line(f"task path: /runner/project/{path}:{line}")
        mod = action[0]
        play = ctx["play"]
        results: dict[str, dict] = {}
        run_once = _truthy(task.get("run_once"))
        before_gone = set(ctx["gone"])
        for h in (list(alive)[:1] if run_once else list(alive)):
            tvars = {**scope_vars, **(task.get("vars") or {})}
            try:
                try:
                    res = self._host_task(h, task, mod, action[1], ctx, tvars, path, tname)
                except (TaskFail, PlayError):
                    raise
                except TemplateError as exc:
                    raise TaskFail(f"template error while templating string: {getattr(exc, 'message', exc)}")
                except (TypeError, ValueError, ZeroDivisionError, OverflowError, KeyError, IndexError, AttributeError, RecursionError) as exc:
                    raise TaskFail(f"template error while templating string: {exc.__class__.__name__}: {exc}")
            except TaskFail as exc:
                unreachable = bool(exc.extra.get("unreachable"))
                exc.extra.setdefault("module", mod)
                self.host_results[h] = {"failed": True, "changed": False, "msg": exc.msg, "unreachable": bool(exc.extra.get("unreachable"))}
                ignored = (unreachable and _truthy(task.get("ignore_unreachable"))) or \
                    (not unreachable and (_truthy(task.get("ignore_errors")) or _truthy(play.get("ignore_errors"))))
                self._report_fail(h, exc, ctx, task=task, tname=tname, path=path, ignored=ignored)
                if not ignored:
                    alive.remove(h)
                    self._gone(h, ctx, unreachable=unreachable)
                continue
            results[h] = res
            if res.get("ignored_failure"):
                pass
            elif res.get("skipped"):
                self.rec(h, "skipped")
            else:
                self.rec(h, "changed" if res.get("changed") else "ok")
            self.tasks.append({"play": ctx["pname"], "task": tname, "host": h, "module": mod,
                               "status": "skipped" if res.get("skipped") else ("changed" if res.get("changed") else "ok")})
            if h not in self.touched:
                self.touched.append(h)
        if run_once and task.get("register") and results:
            first = next(iter(results.values()))
            for h in alive:
                self.runtime.setdefault(h, {})[str(task["register"])] = first
        # notify after the whole task has run on every host (linear strategy)
        notify_hosts = list(alive) if run_once and any(r.get("changed") for r in results.values()) else \
            [h for h, r in results.items() if r.get("changed") and not r.get("skipped")]
        for h in notify_hosts:
            for n in _as_list(task.get("notify")):
                n = str(n)
                names = {str(x.get("name")) for x in ctx["handlers"]} | {str(l) for x in ctx["handlers"] for l in _as_list(x.get("listen"))}
                if n not in names:
                    raise PlayError(f"The requested handler '{n}' was not found in either the main handlers list nor in the listening handlers list")
                if n not in ctx["notified"].setdefault(h, []):
                    ctx["notified"][h].append(n)
        newly = ctx["gone"] - before_gone
        if newly and not self._rescuing and (_truthy(play.get("any_errors_fatal")) or _truthy(task.get("any_errors_fatal"))):
            self.failed_hosts |= set(alive)
            alive.clear()
            self.abort = True

    def _record_failed(self, host: str) -> None:
        pass

    def _loop_items(self, task: dict, vars_: dict):
        kind, raw = None, task.get("loop")
        if raw is None:
            for k in task:
                if str(k).startswith("with_"):
                    kind, raw = str(k)[5:], task[k]
                    break
        if raw is None and kind is None:
            return None
        try:
            val = self.templar.render(raw, vars_)
        except (UndefinedError, VaultError) as exc:
            raise TaskFail(f"The task includes an option with an undefined variable. The error was: {getattr(exc, 'message', exc)}")
        if kind is None:
            if not isinstance(val, list):
                raise TaskFail(f"Invalid data passed to 'loop', it requires a list, got this instead: {_short(val)}. Hint: If you passed a list/dict "
                               "of just one element, try adding wantlist=True to your lookup invocation or use q/query instead of lookup.")
            items = val
        elif kind == "items":
            items = awx_jinja._flatten(val if isinstance(val, list) else [val], levels=1, skip_nulls=False)
        elif kind == "list":
            items = val if isinstance(val, list) else [val]
        elif kind == "flattened":
            items = awx_jinja._flatten(val)
        elif kind == "dict":
            if not isinstance(val, dict):
                raise TaskFail(f"with_dict expects a dict, got {type(val).__name__}")
            items = [{"key": k, "value": v} for k, v in val.items()]
        elif kind in ("nested", "cartesian"):
            items = awx_jinja._product(*(val if isinstance(val, list) else [val]))
        elif kind == "sequence":
            items = awx_jinja._lookup(None, "sequence", ([val] if isinstance(val, str) else [dict(val)]), {})
        elif kind == "subelements":
            items = awx_jinja._subelements(val[0], val[1], skip_missing=False) if isinstance(val, list) and len(val) >= 2 else []
        elif kind == "together":
            items = awx_jinja._zip(*(val if isinstance(val, list) else [val]))
        elif kind == "indexed_items":
            items = [[i, x] for i, x in enumerate(val if isinstance(val, list) else [val])]
        else:
            raise TaskFail(f"with_{kind} is not available in the training model; use loop")
        if len(items) > MAX_ITEMS:
            raise TaskFail("loop too large for the training model")
        return items

    def _host_task(self, host: str, task: dict, mod: str, rawargs: Any, ctx: dict, tvars: dict, path: str, tname: str) -> dict:
        play = ctx["play"]
        vars_ = self.eff_vars(host, ctx["pvars"], tvars)
        loop_items = self._loop_items(task, vars_)
        looping = loop_items is not None
        if not looping:
            for expr in _as_list(task.get("when")):
                if not self.templar.cond(expr, vars_):
                    self._print_skip(host, tname, "Conditional result was False")
                    return {"changed": False, "skipped": True, "skip_reason": "Conditional result was False"}
        dhost = None
        if task.get("delegate_to") is not None:
            dhost = str(self.templar.render(task["delegate_to"], vars_)).strip()
            if dhost in ("", host):
                dhost = None
        try:
            if dhost:
                dvars = dict(self.eff_vars(dhost, ctx["pvars"], {})) if dhost in self.inv["hosts"] else {"ansible_host": dhost}
                if dhost in ("localhost", "127.0.0.1"):
                    dvars["ansible_connection"] = "local"
                self.labels[host] = f"{host} -> {dhost}"
                node, user, _ = self.connect(dhost, dvars)
            else:
                node, user, _ = self.connect(host, vars_)
            return self._host_task_on(host, node, user, task, mod, rawargs, ctx, vars_, path, tname, loop_items, looping)
        finally:
            self.labels.pop(host, None)

    def _host_task_on(self, host, node, user, task, mod, rawargs, ctx, vars_, path, tname, loop_items, looping) -> dict:
        play = ctx["play"]
        become = task.get("become", ctx["become"] if ctx["become"] is not None else None)
        if become is None:
            become = vars_.get("ansible_become", self.tbecome)
        become = _truthy(self.templar.render(become, vars_))
        become_user = str(task.get("become_user") or ctx["become_user"] or vars_.get("ansible_become_user") or "")
        euser, is_root = self.privilege(node, user, become, become_user, vars_)
        no_log = _truthy(self.templar.render(task.get("no_log"), vars_)) if "no_log" in task else _truthy(play.get("no_log"))
        lc = task.get("loop_control") or {}
        loop_var = lc.get("loop_var", "item")
        items = loop_items if looping else [None]
        sub: list[dict] = []
        for idx, item in enumerate(items):
            v = dict(vars_)
            disp = item
            if looping:
                v[loop_var] = item
                if lc.get("index_var"):
                    v[str(lc["index_var"])] = idx
                if lc.get("extended"):
                    v["ansible_loop"] = {"index": idx + 1, "index0": idx, "first": idx == 0, "last": idx == len(items) - 1, "length": len(items)}
                if lc.get("label") is not None:
                    disp = self.templar.render(lc["label"], v)
            sub.append(self._once(host, node, user, euser, is_root, task, mod, rawargs, v, no_log, ctx, path, tname, item, looping, disp))
        if looping:
            res = {"changed": any(r.get("changed") for r in sub), "failed": any(r.get("failed") for r in sub),
                   "results": sub, "skipped": bool(sub) and all(r.get("skipped") for r in sub),
                   "msg": "All items completed" if not any(r.get("failed") for r in sub) else "One or more items failed"}
            if not items:
                res = {"changed": False, "skipped": True, "results": [], "skipped_reason": "No items in the list"}
                self.line(_col("cyan", f"skipping: [{self.labels.get(host, host)}] => " + _jdump({"changed": False, "skipped_reason": "No items in the list"})))
        else:
            res = sub[0]
        if task.get("register"):
            self.runtime.setdefault(host, {})[str(task["register"])] = res
        self.host_results[host] = res
        if res.get("failed"):
            if _truthy(task.get("ignore_errors")) or _truthy(play.get("ignore_errors")):
                self.rec(host, "ignored")
                self.line(_col("amber", "...ignoring"))
                return {"changed": False, "ignored_failure": True, "msg": res.get("msg")}
            raise TaskFail(str(res.get("msg") or "Task failed"), failed_printed=True)
        return res

    def _print_skip(self, host: str, tname: str, why: str, item=None) -> None:
        suffix = f" => (item={_short(item)})" if item is not None else ""
        self.line(_col("cyan", f"skipping: [{self.labels.get(host, host)}]{suffix}"))

    def _once(self, host, node, user, euser, is_root, task, mod, rawargs, vars_, no_log, ctx, path, tname, item,
              looping: bool = False, disp: Any = None) -> dict:
        tp = self.templar
        # per-item when
        if looping:
            for expr in _as_list(task.get("when")):
                if not tp.cond(expr, vars_):
                    self._print_skip(host, tname, "Conditional result was False", disp)
                    return {"changed": False, "skipped": True, "skip_reason": "Conditional result was False", "item": item}
        try:
            args = self._args(mod, rawargs, task, vars_)
        except (UndefinedError, VaultError) as exc:
            msg = getattr(exc, "message", None) or str(exc)
            if isinstance(exc, VaultError):
                raise TaskFail(str(exc))
            raise TaskFail(f"The task includes an option with an undefined variable. The error was: {msg}. {msg}")
        except TemplateSyntaxError as exc:
            raise TaskFail(f"template error while templating string: {exc.message}")
        check = self.check if "check_mode" not in task else _truthy(tp.render(task.get("check_mode"), vars_))
        diff = self.diff if "diff" not in task else _truthy(tp.render(task.get("diff"), vars_))
        x = _X(self, host, node, user, euser, is_root, vars_, check, diff, no_log, path)
        envd: dict = {}
        for src in (ctx["play"].get("environment"), task.get("environment")):
            for part in _as_list(src):
                if isinstance(part, dict):
                    envd.update({str(k): str(tp.render(v, vars_)) for k, v in part.items()})
        x.env = envd
        retries = int(task.get("retries", 3)) if "until" in task else 0
        attempts = 0
        while True:
            attempts += 1
            x.cmd_seconds = 0
            try:
                res = x.run(mod, args)
            except TaskFail as exc:
                res = {"failed": True, "changed": False, "msg": exc.msg, **exc.extra}
            except (UndefinedError, VaultError) as exc:
                m = getattr(exc, "message", None) or str(exc)
                res = {"failed": True, "changed": False, "msg": m if isinstance(exc, VaultError) else f"AnsibleUndefinedVariable: {m}"}
            if "until" not in task:
                break
            probe = {**vars_, str(task.get("register") or "_"): res}
            if all(tp.cond(c, probe) for c in _as_list(task["until"])) or attempts > min(retries, 10):
                if not all(tp.cond(c, probe) for c in _as_list(task["until"])):
                    res = {**res, "failed": True, "msg": "Task failed: Retries exhausted"}
                break
        if "async" in task and not res.get("failed") and not res.get("skipped"):
            try:
                limit = int(tp.render(task.get("async"), vars_))
                poll = int(tp.render(task.get("poll", 15), vars_))
            except (TypeError, ValueError):
                raise TaskFail("async and poll must be integers")
            jid = f"j{len(self.async_jobs) + 1}{abs(hash(host)) % 1000}.{1000 + len(self.async_jobs)}"
            if x.cmd_seconds > limit and limit > 0:
                res = {"failed": True, "changed": False, "finished": 1, "ansible_job_id": jid, "msg": f"async task did not complete within the requested time - {limit}s"}
            else:
                self.async_jobs[jid] = {**res, "finished": 1, "ansible_job_id": jid}
                if poll == 0:
                    res = {"changed": res.get("changed", False), "started": 1, "finished": 0, "ansible_job_id": jid,
                           "results_file": f"/root/.ansible_async/{jid}"}
                else:
                    res = {**res, "ansible_job_id": jid, "finished": 1}
        if isinstance(res.get("ansible_facts"), dict) and mod != "set_fact":
            rt = self.runtime.setdefault(host, {})
            rt.update(res["ansible_facts"])
            merged = dict(rt.get("ansible_facts") or (self.gathered.get(host) or {}).get("ansible_facts") or {})
            for k, v in res["ansible_facts"].items():
                merged[k[len("ansible_"):] if k.startswith("ansible_") else k] = v
            rt["ansible_facts"] = merged
        if "changed_when" in task and not res.get("skipped"):
            probe = {**vars_, "result": res, **({str(task["register"]): res} if task.get("register") else {})}
            res = {**res, "changed": all(tp.cond(c, probe) for c in _as_list(task["changed_when"]))}
        if "failed_when" in task and not res.get("skipped"):
            probe = {**vars_, **({str(task["register"]): res} if task.get("register") else {}), "result": res}
            bad = all(tp.cond(c, probe) for c in _as_list(task["failed_when"]))
            res = {**res, "failed": bad}
            if bad and not res.get("msg"):
                res["msg"] = "Failed as requested from task"
        if looping:
            res = {**res, "item": item}
        self._print_result(host, res, no_log, disp if looping else None, mod, looping=looping)
        if self.diff and res.get("diff") and not no_log:
            for d in res["diff"]:
                self.line(d.get("text", ""))
        return res

    def _args(self, mod: str, raw: Any, task: dict, vars_: dict) -> dict:
        tp = self.templar
        if isinstance(raw, str) and mod in FREEFORM:
            args = {"_raw_params": tp.render(raw, vars_)}
        elif isinstance(raw, str):
            args = {}
            rendered = tp.render(raw, vars_)
            for tok in shlex.split(str(rendered)):
                if "=" not in tok:
                    raise TaskFail(f"this task '{mod}' has extra params, which is only allowed in the following modules: command, shell, script, include, include_vars, include_tasks, include_role, import_tasks, import_role, add_host, group_by, set_fact, raw, meta")
                k, v = tok.split("=", 1)
                args[k] = v
        elif raw is None:
            args = {}
        elif isinstance(raw, dict):
            args = {k: tp.render(v, vars_) for k, v in raw.items()}
        else:
            raise TaskFail(f"Unsupported argument form for module {mod}")
        if isinstance(task.get("args"), dict):
            args.update({k: tp.render(v, vars_) for k, v in task["args"].items()})
        if mod == "debug":
            if "var" in args and isinstance(raw, dict) and isinstance(raw.get("var"), str):
                args["var"] = raw["var"]
        return {k: v for k, v in args.items() if not (isinstance(v, str) and v == awx_jinja.OMIT)}

    def _print_result(self, host: str, res: dict, no_log: bool, item, mod: str, looping: bool = False) -> None:
        host = self.labels.get(host, host)
        if res.get("skipped"):
            self.line(_col("cyan", f"skipping: [{host}]" + (f" => (item={_short(item)})" if looping else "")))
            return
        suffix = f" => (item={_short(item)})" if looping else ""
        shown = res
        if no_log:
            shown = {"censored": "the output has been hidden due to the fact that 'no_log: true' was specified for this result",
                     "changed": bool(res.get("changed"))}
        if res.get("failed"):
            body = _jdump({"changed": False, **{k: v for k, v in shown.items() if k not in ("failed", "diff")}})
            self.line(_col("red", f"fatal: [{host}]{suffix}: FAILED! => {body}"))
            return
        word = "changed" if res.get("changed") else "ok"
        color = "amber" if res.get("changed") else "green"
        if mod in ("debug",) or self.verbosity >= 1 or no_log:
            body = _jdump({k: v for k, v in shown.items() if k not in ("diff", "item")}) if not no_log else _jdump(shown)
            self.line(_col(color, f"{word}: [{host}]{suffix} => {body}"))
        else:
            self.line(_col(color, f"{word}: [{host}]{suffix}"))

    def _report_fail(self, host: str, exc: TaskFail, ctx: dict, task: dict | None = None, tname: str = "", path: str = "", gather: bool = False,
                     ignored: bool = False) -> None:
        msg = exc.msg
        unreachable = bool(exc.extra.get("unreachable"))
        label = self.labels.get(host, host)
        if unreachable:
            self.rec(host, "ignored" if ignored else "unreachable")
            self.line(_col("red", f"fatal: [{label}]: UNREACHABLE! => " + _jdump({"changed": False, "msg": msg, "unreachable": True})))
        else:
            self.rec(host, "ignored" if ignored else "failed")
            if exc.extra.get("_printed"):
                pass
            elif not exc.extra.get("failed_printed"):
                self.line(_col("red", f"fatal: [{label}]: FAILED! => " + _jdump({"changed": False, "msg": msg})))
        if ignored:
            self.line(_col("amber", "...ignoring"))
        else:
            self.errors.append(msg)
        self.last_fail[host] = {"task": tname or "Gathering Facts", "msg": msg, "module": exc.extra.get("module", "")}
        self.tasks.append({"play": ctx.get("pname", ""), "task": tname or "Gathering Facts", "host": host, "module": "", "status":
                           "unreachable" if unreachable else "failed", "msg": msg})
        if host not in self.touched:
            self.touched.append(host)

    # -- handlers -------------------------------------------------------------------------
    def _flush(self, alive: list[str], ctx: dict) -> None:
        ran: set[str] = set()
        for h in ctx["handlers"]:
            if "block" in h:
                continue
            hname = str(h.get("name"))
            listens = {str(l) for l in _as_list(h.get("listen"))}
            targets = [x for x in alive if ({hname} | listens) & set(ctx["notified"].get(x, []))]
            if not targets:
                continue
            self.banner("RUNNING HANDLER", hname)
            action = self._action_of(h, ctx["path"])
            for x in list(targets):
                try:
                    res = self._host_handler(x, h, action, ctx)
                except TaskFail as exc:
                    self._report_fail(x, exc, ctx, task=h, tname=hname)
                    if x in alive:
                        alive.remove(x)
                    self._gone(x, ctx, unreachable=bool(exc.extra.get("unreachable")))
                    continue
                self.rec(x, "skipped" if res.get("skipped") else ("changed" if res.get("changed") else "ok"))
                if not res.get("skipped"):
                    self.handlers_run.append({"host": x, "handler": hname, "changed": bool(res.get("changed"))})
                ran.add(x)
        for x in ran:
            ctx["notified"][x] = []

    def _host_handler(self, host: str, h: dict, action, ctx: dict) -> dict:
        play = ctx["play"]
        vars_ = self.eff_vars(host, ctx["pvars"], {})
        node, user, _ = self.connect(host, vars_)
        for expr in _as_list(h.get("when")):
            if not self.templar.cond(expr, vars_):
                self._print_skip(host, str(h.get("name")), "Conditional result was False")
                return {"changed": False, "skipped": True}
        become = h.get("become", ctx["become"] if ctx["become"] is not None else vars_.get("ansible_become", self.tbecome))
        euser, is_root = self.privilege(node, user, _truthy(become), str(h.get("become_user") or ctx["become_user"] or ""), vars_)
        res = self._once(host, node, user, euser, is_root, h, action[0], action[1], vars_, _truthy(h.get("no_log")), ctx, ctx["path"],
                         str(h.get("name")), None)
        if res.get("failed"):
            raise TaskFail(str(res.get("msg") or "Handler failed"), failed_printed=True)
        return res

    # -- result ---------------------------------------------------------------------------
    def _finish(self) -> None:
        if self.mode != "run":
            return
        if self.fatal and not self.recap:
            return          # a parse / load error: ansible-playbook prints the ERROR! block and no recap
        self.line()
        self.line(_col("cyan", "PLAY RECAP " + "*" * 61))
        for host, r in self.recap.items():
            self.line(f"{host:<28}: {_col('green', 'ok=%-4d' % r['ok'])} {_col('amber', 'changed=%-4d' % r['changed'])} "
                      f"{_col('red' if r['unreachable'] else 'green', 'unreachable=%-4d' % r['unreachable'])} "
                      f"{_col('red' if r['failed'] else 'green', 'failed=%-4d' % r['failed'])} skipped=%-4d rescued=%-4d ignored=%-4d" %
                      (r["skipped"], r["rescued"], r["ignored"]))
        if not self.fatal:
            if any(r["failed"] for r in self.recap.values()):
                self.rc = 2
            elif any(r["unreachable"] for r in self.recap.values()):
                self.rc = 4
            else:
                self.rc = 0

    def result(self) -> dict:
        failed = self.rc != 0
        changed = sum(r["changed"] for r in self.recap.values())
        return {"ok": not failed, "rc": self.rc, "lines": self.out, "recap": self.recap, "tasks": self.tasks, "handlers": self.handlers_run,
                "nodes": None if self.check else self.nodes, "error": self.fatal or (self.errors[0] if self.errors else ""),
                "changed": changed, "hosts": list(self.recap), "touched": self.touched, "warnings": self.warnings,
                "idempotent": (not failed) and bool(self.recap) and changed == 0}


def _truthy(v) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("1", "yes", "true", "on")
    return bool(v)


def _short(v) -> str:
    s = json.dumps(v) if not isinstance(v, str) else v
    return s if len(s) < 60 else s[:57] + "..."


def _jdump(d: dict) -> str:
    return json.dumps(d, sort_keys=True, default=str, ensure_ascii=False)


# ── modules ──────────────────────────────────────────────────────────────────────────────

class _X:
    """One module invocation on one node."""

    def __init__(self, run: Run, host: str, node: dict, user: str, euser: str, root: bool, vars_: dict, check: bool, diff: bool,
                 no_log: bool, path: str) -> None:
        self.run_, self.host, self.node, self.user, self.euser, self.root = run, host, node, user, euser, root
        self.vars, self.check, self.diff, self.no_log, self.path = vars_, check, diff, no_log, path
        self.env: dict = {}
        self.cmd_seconds = 0

    # validation like AnsibleModule
    def _validate(self, mod: str, args: dict) -> dict:
        spec = MODULE_SPECS.get(mod)
        if spec is None:
            return args
        allowed = spec["args"]
        if "*" not in allowed:
            bad = sorted(k for k in args if k not in allowed)
            if bad:
                raise TaskFail(f"Unsupported parameters for (ansible.legacy.{mod}) module: {', '.join(bad)}. "
                               f"Supported parameters include: {', '.join(sorted(a for a in allowed if not a.startswith('_')))}")
        miss = sorted(k for k in spec.get("required", set()) if k not in args and not (k == "path" and "dest" in args))
        if mod == "file" and not any(k in args for k in ("path", "dest", "name")):
            miss = ["path"]
        if mod == "lineinfile" and not any(k in args for k in ("path", "dest")):
            miss = ["path"]
        if miss:
            raise TaskFail(f"missing required arguments: {', '.join(miss)}")
        for k, choices in (spec.get("choices") or {}).items():
            if k in args and args[k] not in choices:
                raise TaskFail(f"value of {k} must be one of: {', '.join(choices)}, got: {args[k]}")
        return args

    def writable(self, path: str) -> bool:
        return self.root or path.startswith((f"/home/{self.euser}/", "/tmp/", "/var/tmp/", "/runner/"))

    def need_root(self, what: str) -> None:
        if not self.root:
            raise TaskFail(what)

    def run(self, mod: str, args: dict) -> dict:
        fn = getattr(self, f"m_{mod}", None)
        if fn is None:
            if mod in awx_modules.REAL_UNSIMULATED:
                raise TaskFail(f"the module '{mod}' is a real Ansible module that this training model does not simulate "
                               "(see the lab limitations); the playbook is not wrong, the model just cannot run it", module=mod)
            raise TaskFail(f"module {mod} is not available in the training model")
        args = self._validate(mod, args)
        return fn(args)

    # --- trivial modules
    def m_ping(self, a):
        return {"changed": False, "ping": a.get("data", "pong")}

    def m_debug(self, a):
        if "var" in a and "msg" not in a:
            name = str(a["var"])
            try:
                raw = ENV.compile_expression(name, undefined_to_none=False)(**self.run_.templar._decrypt_refs("{{ " + name + " }}", self.vars))
            except UndefinedError:
                raw = "VARIABLE IS NOT DEFINED!"
            return {"changed": False, name: raw}
        return {"changed": False, "msg": a.get("msg", "Hello world!")}

    def m_set_fact(self, a):
        self.run_.runtime.setdefault(self.host, {}).update({k: v for k, v in a.items() if k != "cacheable"})
        return {"changed": False, "ansible_facts": dict(a)}

    def m_assert(self, a):
        conds = _as_list(a.get("that"))
        for c in conds:
            if not self.run_.templar.cond(c, self.vars):
                return {"failed": True, "changed": False, "assertion": str(c), "evaluated_to": False,
                        "msg": a.get("fail_msg") or a.get("msg") or "Assertion failed"}
        return {"changed": False, "msg": a.get("success_msg", "All assertions passed")}

    def m_fail(self, a):
        return {"failed": True, "changed": False, "msg": a.get("msg", "Failed as requested from task")}

    def m_setup(self, a):
        return {"changed": False, "ansible_facts": (self.run_.gathered.get(self.host) or {}).get("ansible_facts", {})}

    def m_meta(self, a):
        return {"changed": False}

    def m_wait_for(self, a):
        return {"changed": False, "elapsed": 0}

    # --- packages
    def m_dnf(self, a):
        fam = (self.node.get("facts") or {}).get("os_family", "RedHat")
        names = a.get("name", "")
        names = [n.strip() for n in (names.split(",") if isinstance(names, str) else [str(x) for x in names]) if str(n).strip()]
        state = {"installed": "present", "removed": "absent"}.get(a.get("state", "present"), a.get("state", "present"))
        if not names and not a.get("update_cache"):
            raise TaskFail("one of the following is required: name, list, with_items") if False else TaskFail("missing required arguments: name")
        self.need_root("This command has to be run under the root user.")
        pk = self.node.setdefault("packages", {})
        repo = self.node.get("repo") or {}
        changed = False
        results = []
        for n in names:
            if state in ("present", "latest"):
                if n not in repo and n not in pk:
                    return {"failed": True, "changed": False, "msg": f"No package {n} available.", "rc": 1, "results": results}
                if n not in pk or (state == "latest" and repo.get(n) and pk[n] != repo[n]):
                    changed = True
                    results.append(f"Installed: {n}")
                    if not self.check:
                        pk[n] = repo.get(n, pk.get(n, "1.0"))
                        for unit in PACKAGE_UNITS.get(n, []):
                            self.node.setdefault("services", {}).setdefault(unit, {"state": "stopped", "enabled": False, "running_hash": None, "restarts": 0})
                            conf = SERVICE_CONF.get(unit)
                            if conf and conf not in self.node.setdefault("files", {}):
                                self.node["files"][conf] = {"content": DEFAULT_CONF.get(conf, ""), "mode": "0644", "owner": "root"}
            else:
                if n in pk:
                    changed = True
                    results.append(f"Removed: {n}")
                    if not self.check:
                        del pk[n]
                        for unit in PACKAGE_UNITS.get(n, []):
                            self.node.get("services", {}).pop(unit, None)
        msg = "; ".join(results) if changed else "Nothing to do"
        return {"changed": changed, "msg": msg, "rc": 0, "results": results}

    def m_apt(self, a):
        fam = (self.node.get("facts") or {}).get("os_family", "RedHat")
        if fam != "Debian":
            return {"failed": True, "changed": False, "msg": "Could not import python modules: apt, apt_pkg. Please install python3-apt package."}
        return self.m_dnf(a)

    # --- services
    def m_service(self, a):
        name = str(a.get("name")).replace(".service", "")
        svcs = self.node.setdefault("services", {})
        if name not in svcs:
            raise TaskFail(f"Could not find the requested service {name}: host")
        self.need_root(f"Failed to {'start' if a.get('state') != 'stopped' else 'stop'} {name}.service: Interactive authentication required.\n"
                       f"See system logs and 'systemctl status {name}.service' for details.")
        s = svcs[name]
        state, changed = a.get("state"), False
        conf_path = SERVICE_CONF.get(name)
        cur = _sha((self.node.get("files", {}).get(conf_path) or {}).get("content", "")) if conf_path else ""
        if a.get("enabled") is not None:
            want = _truthy(a["enabled"])
            if bool(s.get("enabled")) != want:
                changed = True
                if not self.check:
                    s["enabled"] = want
        if state == "started" and s["state"] != "running":
            changed = True
            if not self.check:
                s["state"], s["running_hash"] = "running", cur
                s["running_conf"] = (self.node.get("files", {}).get(conf_path) or {}).get("content") if conf_path else None
        elif state == "stopped" and s["state"] == "running":
            changed = True
            if not self.check:
                s["state"] = "stopped"
        elif state in ("restarted", "reloaded"):
            changed = True
            if not self.check:
                s["state"], s["running_hash"] = "running", cur
                s["running_conf"] = (self.node.get("files", {}).get(conf_path) or {}).get("content") if conf_path else None
                s["restarts"] = int(s.get("restarts", 0)) + (1 if state == "restarted" else 0)
                s["reloads"] = int(s.get("reloads", 0)) + (1 if state == "reloaded" else 0)
        return {"changed": changed, "name": name, "state": s["state"] if not self.check else (state or s["state"]), "enabled": s.get("enabled")}

    # --- files
    def _read(self, path: str) -> dict | None:
        return (self.node.get("files") or {}).get(path)

    def _write(self, path: str, content: str, mode, owner) -> None:
        f = self.node.setdefault("files", {}).setdefault(path, {"content": "", "mode": "0644", "owner": "root"})
        f["content"] = content
        if mode is not None:
            f["mode"] = str(mode).zfill(4) if str(mode).isdigit() else str(mode)
        if owner is not None:
            f["owner"] = str(owner)

    def _diff(self, path: str, before: str, after: str) -> list[dict]:
        if not self.diff:
            return []
        txt = "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True), f"before: {path}", f"after: {path}"))
        return [{"before_header": path, "text": txt.rstrip("\n")}]

    def _put(self, path: str, content: str, a: dict) -> dict:
        cur = self._read(path)
        if not self.writable(path):
            raise TaskFail(f"Destination {posixpath.dirname(path) or '/'} not writable" if cur is None else f"Destination {path} not writable")
        parent = posixpath.dirname(path)
        if parent not in ("", "/") and not self._dir_exists(parent):
            raise TaskFail(f"Destination directory {parent} does not exist")
        mode = a.get("mode")
        owner = a.get("owner")
        changed = cur is None or cur["content"] != content or (mode is not None and str(mode).zfill(4) != cur.get("mode")) \
            or (owner is not None and str(owner) != cur.get("owner"))
        diff = self._diff(path, (cur or {}).get("content", ""), content) if changed else []
        if changed and not self.check:
            self._write(path, content, mode if mode is not None else (cur or {}).get("mode", "0644"), owner)
        return {"changed": changed, "dest": path, "diff": diff}

    def _dir_exists(self, d: str) -> bool:
        d = d.rstrip("/") or "/"
        if d in ("/", "/etc", "/tmp", "/var", "/var/tmp", "/home", "/opt", "/usr", "/root", "/srv", "/etc/ssh", "/etc/security",
                 "/etc/security/limits.d", "/etc/sysctl.d", "/var/lib", "/var/log", "/etc/cron.d", "/etc/sudoers.d", "/etc/ansible/facts.d") or d.startswith("/home/"):
            return True
        if d in (self.node.get("dirs") or []):
            return True
        for unit in (self.node.get("services") or {}):
            conf = SERVICE_CONF.get(unit)
            if conf and (posixpath.dirname(conf) == d or posixpath.dirname(conf).startswith(d + "/")):
                return True
        return any(p.startswith(d + "/") for p in (self.node.get("files") or {}))

    def _find_src(self, kind: str, src: str):
        """A role's task finds files/templates in the role first, then the project's top-level directory, then next to the playbook."""
        role = re.match(r"^roles/([^/]+)/", self.path or "")
        for cand in ([f"roles/{role.group(1)}/{kind}/{src}"] if role else []) + [f"{kind}/{src}", src]:
            if cand in self.run_.files:
                return self.run_.files[cand]
        return None

    def m_copy(self, a):
        dest = str(a["dest"])
        if "content" in a:
            content = str(a["content"])
        elif "src" in a and _truthy(a.get("remote_src")):
            src = str(a["src"])
            cur = self._read(src)
            if cur is None:
                raise TaskFail(f"Source {src} not found")
            content = cur["content"]
        elif "src" in a:
            src = str(a["src"])
            text = self._find_src("files", src)
            if text is None:
                raise TaskFail(f"Could not find or access '{src}' on the Ansible Controller.")
            content = text
        else:
            raise TaskFail("src (or content) is required when dest is a file") if False else TaskFail("src (or content) is required")
        if dest.endswith("/") and "src" in a:
            dest = dest + posixpath.basename(str(a["src"]))
        return self._put(dest, content, a)

    def m_template(self, a):
        src = str(a["src"])
        text = self._find_src("templates", src)
        if text is None:
            raise TaskFail(f"Could not find or access '{src}'\nSearched in:\n\t/runner/project/templates/{src}\n\t/runner/project/{src}")
        try:
            guard_template(text)
            ctx = self.run_.templar._decrypt_refs(text, self.vars)
            body = ENV.from_string(text).render(**ctx)
        except UndefinedError as exc:
            raise TaskFail(f"AnsibleUndefinedVariable: {exc.message}")
        except TemplateSyntaxError as exc:
            raise TaskFail(f"TemplateSyntaxError: {exc.message}")
        return self._put(str(a["dest"]), body, a)

    def m_file(self, a):
        path = str(a.get("path") or a.get("dest") or a.get("name"))
        state = a.get("state", "file")
        cur = self._read(path)
        if not self.writable(path):
            raise TaskFail(f"Permission denied: '{path}'")
        files = self.node.setdefault("files", {})
        dirs = self.node.setdefault("dirs", [])
        if state == "absent":
            exists = cur is not None or path in dirs
            if exists and not self.check:
                files.pop(path, None)
                if path in dirs:
                    dirs.remove(path)
            return {"changed": exists, "path": path, "state": "absent"}
        if state == "directory":
            changed = path not in dirs
            if changed and not self.check:
                dirs.append(path)
            return {"changed": changed, "path": path, "state": "directory"}
        if state == "touch":
            # like ansible: touch updates the timestamp, so it ALWAYS reports changed
            if not self.check and cur is None:
                self._write(path, "", a.get("mode"), a.get("owner"))
            return {"changed": True, "path": path}
        if cur is None:
            raise TaskFail(f"file ({path}) is absent, cannot continue", path=path)
        changed = False
        if a.get("mode") is not None and str(a["mode"]).zfill(4) != cur.get("mode"):
            changed = True
        if a.get("owner") is not None and str(a["owner"]) != cur.get("owner"):
            changed = True
        if changed and not self.check:
            self._write(path, cur["content"], a.get("mode", cur.get("mode")), a.get("owner", cur.get("owner")))
        return {"changed": changed, "path": path}

    def m_lineinfile(self, a):
        path = str(a.get("path") or a.get("dest"))
        cur = self._read(path)
        state = a.get("state", "present")
        if cur is None and not _truthy(a.get("create")):
            if state == "absent":
                return {"changed": False, "msg": "file not present"}
            raise TaskFail(f"Destination {path} does not exist !", rc=257)
        if not self.writable(path):
            raise TaskFail(f"Permission denied: '{path}'")
        lines = (cur or {"content": ""})["content"].splitlines()
        before = "\n".join(lines) + ("\n" if lines else "")
        rx = re.compile(str(a["regexp"])) if a.get("regexp") else None
        line = a.get("line")
        if state == "present":
            if line is None:
                raise TaskFail("one of the following is required: line") if False else TaskFail("state is present but all of the following are missing: line")
            line = str(line)
            idx = [i for i, l in enumerate(lines) if (rx.search(l) if rx else l == line)]
            if rx and idx:
                i = idx[0] if _truthy(a.get("firstmatch")) else idx[-1]
                if lines[i] != line:
                    lines[i] = line
            elif not rx and idx:
                pass
            else:
                lines.append(line)
        else:
            lines = [l for l in lines if not (rx.search(l) if rx else l == str(line))]
        after = "\n".join(lines) + ("\n" if lines else "")
        changed = cur is None or after != before
        diff = self._diff(path, before, after) if changed else []
        if changed and not self.check:
            self._write(path, after, a.get("mode"), a.get("owner"))
        return {"changed": changed, "msg": "line added" if changed and state == "present" else ("line removed" if changed else ""), "diff": diff}

    def m_stat(self, a):
        path = str(a["path"])
        f = self._read(path)
        d = path in (self.node.get("dirs") or [])
        st = {"exists": bool(f) or d, "isdir": d}
        if f:
            st.update(mode=f.get("mode"), pw_name=f.get("owner"), size=len(f["content"]), checksum=_sha(f["content"]), isreg=True)
        return {"changed": False, "stat": st}

    def m_user(self, a):
        self.need_root("useradd: Permission denied.")
        name, state = str(a["name"]), a.get("state", "present")
        users = self.node.setdefault("users", {})
        if state == "absent":
            ex = name in users
            if ex and not self.check:
                del users[name]
            return {"changed": ex, "name": name, "state": "absent"}
        want = {"shell": a.get("shell", "/bin/bash"), "groups": sorted(_as_list(a.get("groups")))}
        cur = users.get(name)
        changed = cur is None or any(cur.get(k) != v for k, v in want.items() if k in a or cur is None)
        if changed and not self.check:
            users[name] = {**(cur or {}), **want}
        return {"changed": changed, "name": name}

    def m_reboot(self, a):
        self.need_root("Failed to reboot: Interactive authentication required.")
        if not self.check:
            self.node["reboots"] = int(self.node.get("reboots", 0)) + 1
            for s in (self.node.get("services") or {}).values():
                if s.get("enabled"):
                    s["state"], s["running_hash"] = "running", s.get("running_hash")
        return {"changed": True, "rebooted": True, "elapsed": 31}

    # --- command / shell
    def m_command(self, a):
        return self._cmd(a, shell=False)

    def m_shell(self, a):
        return self._cmd(a, shell=True)

    def _cmd(self, a: dict, shell: bool) -> dict:
        cmd = a.get("cmd") or a.get("_raw_params")
        if a.get("argv"):
            cmd = " ".join(shlex.quote(str(x)) for x in _as_list(a["argv"]))
        if not cmd:
            raise TaskFail("no command given", rc=256)
        creates, removes = a.get("creates"), a.get("removes")
        if creates and (self._read(str(creates)) is not None or str(creates) in (self.node.get("dirs") or [])):
            return {"changed": False, "stdout": f"skipped, since {creates} exists", "rc": 0, "cmd": cmd, "stdout_lines": [], "stderr": "", "msg": "Did not run command since '%s' exists" % creates}
        if removes and self._read(str(removes)) is None:
            return {"changed": False, "stdout": f"skipped, since {removes} does not exist", "rc": 0, "cmd": cmd, "stdout_lines": [], "stderr": ""}
        if self.check:
            return {"changed": False, "skipped": True, "msg": "Command would have run if not in check mode"}
        if shell and self.env:
            cmd = re.sub(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?", lambda m: self.env.get(m.group(1), awx_jinja.EE_ENV.get(m.group(1), "")), str(cmd))
        parts = [p for p in re.split(r"\s*&&\s*|\s*;\s*", str(cmd)) if p.strip()] if shell else [str(cmd)]
        out, rc, err = "", 0, ""
        for part in parts:
            o, rc, err = self._exec(part, shell)
            out += o
            if rc != 0:
                break
        res = {"changed": True, "cmd": cmd, "rc": rc, "stdout": out.rstrip("\n"), "stdout_lines": out.rstrip("\n").splitlines() if out else [],
               "stderr": err, "stderr_lines": err.splitlines()}
        if rc != 0:
            res.update(failed=True, msg="non-zero return code")
        return res

    def _exec(self, part: str, shell: bool) -> tuple[str, int, str]:
        redir = None
        append = False
        if shell:
            m = re.search(r"\s*(>>|>)\s*(\S+)\s*$", part)
            if m:
                redir, append = m.group(2), m.group(1) == ">>"
                part = part[:m.start()]
        try:
            argv = shlex.split(part)
        except ValueError as exc:
            return "", 2, f"/bin/sh: {exc}"
        if not argv:
            return "", 0, ""
        c, rest = argv[0], argv[1:]
        if posixpath.dirname(c) in ("/bin", "/usr/bin", "/sbin", "/usr/sbin", "/usr/local/bin"):
            c = posixpath.basename(c)
        files = self.node.setdefault("files", {})
        out = ""
        if c == "echo":
            out = " ".join(rest) + "\n"
        elif c in ("whoami", "id") and (c == "whoami" or rest == ["-un"]):
            out = self.euser + "\n"
        elif c == "id":
            uid = 0 if self.euser == "root" else 1000
            out = f"uid={uid}({self.euser}) gid={uid}({self.euser}) groups={uid}({self.euser})\n"
        elif c == "sleep" and rest:
            try:
                self.cmd_seconds += int(float(rest[0]))
            except ValueError:
                return "", 1, f"sleep: invalid time interval '{rest[0]}'"
        elif c == "uname":
            out = ((self.node.get("facts") or {}).get("kernel", "5.14.0-362.el9.x86_64") + "\n") if rest[:1] == ["-r"] else "Linux\n"
        elif c == "uptime":
            out = " 09:00:00 up 12 days,  3:14,  1 user,  load average: 0.08, 0.03, 0.01\n"
        elif c == "ls":
            tgt = next((r for r in rest if not r.startswith("-")), ".")
            names = sorted({posixpath.basename(pth) for pth in files if posixpath.dirname(pth) == tgt.rstrip("/")})
            if not names and tgt not in (self.node.get("dirs") or []) and not self._dir_exists(tgt):
                return "", 2, f"ls: cannot access '{tgt}': No such file or directory"
            out = "".join(n + "\n" for n in names)
        elif c == "mkdir" and rest:
            tgt = [r for r in rest if not r.startswith("-")][-1]
            if not self.writable(tgt):
                return "", 1, f"mkdir: cannot create directory '{tgt}': Permission denied"
            if tgt not in self.node.setdefault("dirs", []):
                self.node["dirs"].append(tgt)
        elif c == "rm" and rest:
            tgt = [r for r in rest if not r.startswith("-")]
            for t in tgt:
                if not self.writable(t):
                    return "", 1, f"rm: cannot remove '{t}': Permission denied"
                if files.pop(t, None) is None and "-f" not in rest and t not in (self.node.get("dirs") or []):
                    return "", 1, f"rm: cannot remove '{t}': No such file or directory"
        elif c in ("test", "[") and rest:
            args = [r for r in rest if r != "]"]
            flag, tgt = (args + ["", ""])[:2]
            exists = tgt in files or tgt in (self.node.get("dirs") or [])
            ok = {"-f": tgt in files, "-d": tgt in (self.node.get("dirs") or []), "-e": exists, "-s": bool((files.get(tgt) or {}).get("content")),
                  "-x": exists, "-r": exists, "-w": exists}.get(flag)
            if ok is None:
                return "", 2, f"test: unsupported expression {' '.join(args)}"
            return "", (0 if ok else 1), ""
        elif c == "rpm" and rest[:1] == ["-q"] and len(rest) > 1:
            v = (self.node.get("packages") or {}).get(rest[1])
            if v is None:
                return f"package {rest[1]} is not installed\n", 1, ""
            out = f"{rest[1]}-{v}-1.el9.x86_64\n"
        elif c == "df":
            out = "Filesystem     Size  Used Avail Use% Mounted on\n/dev/mapper/rl-root   50G   12G   38G  24% /\n"
        elif c == "hostname":
            out = self.node.get("fqdn", self.host).split(".")[0] + "\n"
        elif c == "date":
            out = "Mon Oct 26 09:00:00 UTC 2026\n"
        elif c == "true":
            out = ""
        elif c == "false":
            return "", 1, ""
        elif c == "cat" and rest:
            f = files.get(rest[0])
            if f is None:
                return "", 1, f"cat: {rest[0]}: No such file or directory"
            out = f["content"]
        elif c == "touch" and rest:
            if not self.writable(rest[0]):
                return "", 1, f"touch: cannot touch '{rest[0]}': Permission denied"
            files.setdefault(rest[0], {"content": "", "mode": "0644", "owner": self.euser})
        elif c == "grep":
            args = [r for r in rest if not r.startswith("-")]
            if len(args) < 2:
                return "", 2, "grep: missing operand"
            f = files.get(args[1])
            if f is None:
                return "", 2, f"grep: {args[1]}: No such file or directory"
            hits = [l for l in f["content"].splitlines() if re.search(args[0], l)]
            return ("" if "-q" in rest else "\n".join(hits) + ("\n" if hits else "")), (0 if hits else 1), ""
        elif c == "useradd" and rest:
            if not self.root:
                return "", 1, "useradd: Permission denied."
            name = rest[-1]
            users = self.node.setdefault("users", {})
            if name in users:
                return "", 9, f"useradd: user '{name}' already exists"
            users[name] = {"shell": "/bin/bash", "groups": []}
        elif c == "nginx" and rest[:1] == ["-t"]:
            f = files.get("/etc/nginx/nginx.conf")
            if f is None:
                return "", 127, "/bin/sh: nginx: command not found"
            bad = [l for l in f["content"].splitlines() if l.strip() and not l.strip().startswith("#") and not re.search(r"[;{}]\s*$", l.strip())]
            if bad:
                return "", 1, f"nginx: [emerg] invalid parameter in /etc/nginx/nginx.conf:{f['content'].splitlines().index(bad[0]) + 1}"
            return "", 0, "nginx: configuration file /etc/nginx/nginx.conf test is successful"
        elif c == "systemctl" and rest:
            verb, unit = rest[0], (rest[1].replace(".service", "") if len(rest) > 1 else "")
            s = (self.node.get("services") or {}).get(unit)
            if verb == "is-active":
                return ("active\n" if s and s["state"] == "running" else "inactive\n"), (0 if s and s["state"] == "running" else 3), ""
            if s is None:
                return "", 5, f"Unit {unit}.service could not be found."
            if not self.root:
                return "", 1, "Failed to connect to bus: Interactive authentication required."
            conf = SERVICE_CONF.get(unit)
            h = _sha((files.get(conf) or {}).get("content", "")) if conf else ""
            if verb in ("restart", "reload", "start"):
                s["state"], s["running_hash"] = "running", h
                s["running_conf"] = (files.get(conf) or {}).get("content") if conf else None
                if verb == "restart":
                    s["restarts"] = int(s.get("restarts", 0)) + 1
            elif verb == "stop":
                s["state"] = "stopped"
            elif verb == "enable":
                s["enabled"] = True
        else:
            return "", 127, f"/bin/sh: {c}: command not found"
        if redir:
            if not self.writable(redir):
                return "", 1, f"/bin/sh: {redir}: Permission denied"
            cur = files.get(redir) or {"content": "", "mode": "0644", "owner": self.euser}
            cur["content"] = (cur["content"] + out) if append else out
            files[redir] = cur
            out = ""
        return out, 0, ""


awx_modules.install(_X, MODULE_SPECS)


def vault_secrets_from(creds: list[dict]) -> list[dict]:
    return [{"vault_id": c.get("vault_id") or "default", "password": (c.get("secrets") or {}).get("vault_password", "")} for c in creds]
