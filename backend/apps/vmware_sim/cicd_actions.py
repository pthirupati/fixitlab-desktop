"""A GitHub Actions workflow runner for the graded CI/CD labs.

It reads the workflow YAML of a specific commit and executes it against the lab's modelled world: the repository files at that
commit, repository and environment secrets, environment protection rules, the Actions cache, a container registry, a Kubernetes
model (`cicd_kube`) and an AWS account that trusts GitHub's OIDC provider. Outcomes are derived from what the YAML says, never
from a flag: an unset secret expands to an empty string (as in GitHub), a missing working directory fails the step, an
`actions/cache` key without a lockfile hash restores a stale node_modules, a `permissions:` block removes every permission it
does not name.

What it is not: a real runner. Only the actions and shell commands listed in `SUPPORTED_ACTIONS` and `COMMANDS` exist; anything
else fails with an explicit message ("not available in this lab") instead of pretending to work. Matrix builds, containers,
services, reusable workflows and composite actions are not modelled.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import re
from typing import Any

from . import container_pkgs
from . import cicd_cmds, cicd_shell
from . import cicd_kube as kube
from . import cicd_repo as repo

WORKFLOW_DIR = ".github/workflows/"
SUPPORTED_ACTIONS = ("actions/checkout", "actions/setup-node", "actions/cache", "docker/login-action", "docker/build-push-action",
                     "aws-actions/configure-aws-credentials", "azure/k8s-set-context")
NODE_VERSIONS = {"16", "18", "20", "22", "lts/*"}
BASE_TIME = 1_792_000_000  # 2026-10-14T18:13:20Z; the lab clock counts seconds from here


def iso(clock: int) -> str:
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(BASE_TIME + int(clock)))


def full_sha(short: str) -> str:
    return (short + hashlib.md5(short.encode()).hexdigest() + "0" * 40)[:40]


# ── expressions ────────────────────────────────────────────────────────────────────

_TOKEN = re.compile(r"\s*(?:(?P<str>'(?:[^']|'')*')|(?P<num>\d+(?:\.\d+)?)|(?P<op>==|!=|<=|>=|&&|\|\||[<>!(),])|(?P<id>[A-Za-z_][\w.\-*]*))")


class ExprError(Exception):
    pass


def _tokens(src: str) -> list[tuple[str, str]]:
    out, pos = [], 0
    while pos < len(src):
        if not src[pos:].strip():
            break
        m = _TOKEN.match(src, pos)
        if not m:
            raise ExprError(f"Unexpected symbol in expression: '{src[pos:pos + 12].strip()}'")
        pos = m.end()
        kind = m.lastgroup
        val = m.group(kind)
        out.append((kind, val[1:-1].replace("''", "'") if kind == "str" else val))
    return out


def _truthy(v: Any) -> bool:
    return not (v in ("", None, False, 0, "0", "false", "False"))


class _Parser:
    def __init__(self, toks, resolve, funcs):
        self.t, self.i, self.resolve, self.funcs = toks, 0, resolve, funcs

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else (None, None)

    def eat(self, val=None):
        tok = self.peek()
        if val is not None and tok[1] != val:
            raise ExprError(f"Expected '{val}' in expression")
        self.i += 1
        return tok

    def parse(self):
        v = self.or_()
        if self.i != len(self.t):
            raise ExprError("Unexpected token in expression")
        return v

    def or_(self):
        v = self.and_()
        while self.peek()[1] == "||":
            self.eat()
            r = self.and_()
            v = v if _truthy(v) else r
        return v

    def and_(self):
        v = self.cmp()
        while self.peek()[1] == "&&":
            self.eat()
            r = self.cmp()
            v = r if _truthy(v) else v
        return v

    def cmp(self):
        v = self.unary()
        while self.peek()[1] in ("==", "!=", "<", ">", "<=", ">="):
            op = self.eat()[1]
            r = self.unary()
            if op in ("==", "!="):
                eq = str(v).lower() == str(r).lower()
                v = eq if op == "==" else not eq
                continue
            try:
                a, b = float(v), float(r)
            except (TypeError, ValueError):
                a, b = str(v).lower(), str(r).lower()
            v = {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
        return v

    def unary(self):
        if self.peek()[1] == "!":
            self.eat()
            return not _truthy(self.unary())
        return self.atom()

    def atom(self):
        kind, val = self.peek()
        if kind is None:
            raise ExprError("Unexpected end of expression")
        self.eat()
        if val == "(":
            v = self.or_()
            self.eat(")")
            return v
        if kind == "str":
            return val
        if kind == "num":
            return float(val) if "." in val else int(val)
        if kind == "id":
            if self.peek()[1] == "(":
                self.eat("(")
                args = []
                while self.peek()[1] != ")":
                    args.append(self.or_())
                    if self.peek()[1] == ",":
                        self.eat()
                self.eat(")")
                fn = self.funcs.get(val)
                if fn is None:
                    raise ExprError(f"Unrecognized function: '{val}'")
                return fn(*args)
            if val in ("true", "false", "null"):
                return {"true": True, "false": False, "null": ""}[val]
            return self.resolve(val)
        raise ExprError(f"Unexpected token {val}")


def evaluate(src: str, resolve, funcs) -> Any:
    return _Parser(_tokens(src), resolve, funcs).parse()


_INTERP = re.compile(r"\$\{\{(.*?)\}\}", re.S)


# ── job context ─────────────────────────────────────────────────────────────────────

class Ctx:
    """Everything one job's steps can see or change."""

    def __init__(self, state, run, wf, job_id, job, files, sha, branch, event):
        self.state, self.run, self.wf, self.job_id, self.job = state, run, wf, job_id, job
        self.all_files, self.sha, self.branch, self.event = files, sha, branch, event
        self.checked_out = False
        self.node_modules: dict | None = None      # {"source": "cache"|"npm", "packages": [...], "lock_hash": str}
        self.node_version = ""
        self.docker_login: dict[str, str] = {}
        self.kube_ctx = False
        self.aws_role = ""
        self.step_state: dict[str, dict] = {}
        self.env: dict[str, str] = {}
        self.cache_saves: list[dict] = []
        self.written: dict[str, str] = {}
        self.cwd = ""
        self.lines: list[str] = []
        self.secrets: dict[str, str] = {}
        self.perms: dict[str, str] = {}
        self.needs_outputs: dict[str, dict] = {}
        self.xtrace = False
        self.errexit = True
        self.namespace = "default"
        self.built: dict[str, dict] = {}
        self.deleted: set[str] = set()
        self.dirs: set[str] = set()
        self.argv: list[str] = []
        self.pipefail = False
        self.local_tags: dict[str, str] = {}
        self.matrix: dict = {}
        self.inputs: dict = {}
        self.ref_type = "branch"
        self.checkout_token = ""
        self.job_ok = True
        self.call: dict | None = None
        self.runner_kind = ""

    # workspace files exist only after actions/checkout
    @property
    def files(self) -> dict[str, str]:
        return self.all_files if self.checked_out else {}

    def mask(self, text: str) -> str:
        for v in sorted({v for v in self.secrets.values() if v}, key=len, reverse=True):
            text = text.replace(v, "***")
        return text

    def emit(self, text: str = "") -> None:
        for ln in str(text).split("\n"):
            self.lines.append(self.mask(ln))


def _walk(obj: Any, parts: list[str]) -> str:
    cur = obj
    for p in parts:
        if isinstance(cur, dict):
            cur = cur.get(p)
        elif isinstance(cur, list) and p.isdigit() and int(p) < len(cur):
            cur = cur[int(p)]
        else:
            return ""
        if cur is None:
            return ""
    if isinstance(cur, bool):
        return "true" if cur else "false"
    if isinstance(cur, (dict, list)):
        return json.dumps(cur)
    return str(cur)


def _context_value(ctx: Ctx, path: str) -> str:
    parts = path.split(".")
    head = parts[0]
    st, run = ctx.state, ctx.run
    if head == "github":
        key = parts[1] if len(parts) > 1 else ""
        tag = ctx.ref_type == "tag"
        if key == "event" and len(parts) > 2:
            return _walk(run.get("payload") or {}, parts[2:])
        return {"sha": full_sha(ctx.sha), "ref": ("refs/tags/" if tag else "refs/heads/") + ctx.branch, "ref_name": ctx.branch,
                "ref_type": ctx.ref_type, "event_name": ctx.event,
                "repository": st["repo"]["name"], "actor": run.get("actor", ""), "triggering_actor": run.get("actor", ""),
                "run_id": str(run["id"]), "run_number": str(run["number"]), "workspace": "/home/runner/work/app/app",
                "base_ref": (run.get("base") or st["repo"]["default_branch"]) if ctx.event.startswith("pull_request") else "",
                "head_ref": ctx.branch if ctx.event.startswith("pull_request") else "",
                "server_url": "https://github.com", "repository_owner": st["repo"]["name"].split("/")[0],
                "run_attempt": str(run.get("attempt", 1)), "workflow": str(run.get("workflow", "")), "job": ctx.job_id,
                "token": ctx.secrets.get("GITHUB_TOKEN", "ghs_labtoken0123456789abcdef")}.get(key, "")
    if head == "secrets":
        return ctx.secrets.get(parts[1], "") if len(parts) > 1 else ""
    if head == "vars":
        return _visible_vars(ctx).get(parts[1], "") if len(parts) > 1 else ""
    if head == "env":
        return ctx.env.get(parts[1], "") if len(parts) > 1 else ""
    if head == "matrix":
        return _walk(ctx.matrix, parts[1:])
    if head == "inputs":
        return _walk(ctx.inputs, parts[1:])
    if head == "runner":
        return {"os": "Linux", "arch": "X64", "temp": "/home/runner/work/_temp", "name": "GitHub Actions 1"}.get(parts[1] if len(parts) > 1 else "", "")
    if head == "steps" and len(parts) >= 3:
        s = ctx.step_state.get(parts[1], {})
        if parts[2] == "outputs":
            return str((s.get("outputs") or {}).get(parts[3] if len(parts) > 3 else "", ""))
        return str(s.get(parts[2], ""))
    if head == "needs" and len(parts) >= 3 and parts[2] == "outputs":
        return str((ctx.needs_outputs.get(parts[1]) or {}).get(parts[3] if len(parts) > 3 else "", ""))
    if head == "needs" and len(parts) == 3 and parts[2] == "result":
        return str((getattr(ctx, "needs_results", {}) or {}).get(parts[1], ""))
    if head == "job":
        return "success" if getattr(ctx, "job_ok", True) else "failure"
    return ""


def _visible_vars(ctx: Ctx) -> dict[str, str]:
    env = ctx.job.get("environment")
    env_name = env.get("name") if isinstance(env, dict) else env
    out = {}
    for v in ctx.state["settings"].get("variables", []):
        if v["scope"] == "repository" or (env_name and v["scope"] == f"environment:{env_name}"):
            out[v["name"]] = v["value"]
    return out


def interpolate(ctx: Ctx, text: Any, *, status: dict | None = None) -> str:
    if not isinstance(text, str):
        return "" if text is None else str(text)

    def repl(m):
        try:
            v = evaluate(m.group(1), lambda p: _context_value(ctx, p), _funcs(ctx, status or {}))
        except ExprError as exc:
            raise ExprError(str(exc))
        if isinstance(v, (dict, list)):
            return json.dumps(v)
        return "true" if v is True else "false" if v is False else str(v)

    return _INTERP.sub(repl, text)


def _funcs(ctx: Ctx, status: dict) -> dict:
    def hash_files(*pats):
        return repo.hash_files(ctx.files, *[str(p) for p in pats])
    return {
        "hashFiles": hash_files,
        "contains": lambda a, b: str(b).lower() in str(a).lower(),
        "startsWith": lambda a, b: str(a).lower().startswith(str(b).lower()),
        "endsWith": lambda a, b: str(a).lower().endswith(str(b).lower()),
        "format": lambda f, *a: re.sub(r"\{(\d+)\}", lambda m: str(a[int(m.group(1))]), str(f)),
        "success": lambda: status.get("ok", True),
        "failure": lambda: not status.get("ok", True),
        "always": lambda: True,
        "cancelled": lambda: False,
        "toJSON": lambda v: json.dumps(v),
        "fromJSON": lambda v: _from_json(v),
        "toJson": lambda v: json.dumps(v),
        "join": lambda v, sep=",": str(sep).join(str(x) for x in (_from_json(v) if isinstance(v, str) and v.startswith("[") else [v])),
    }


def _from_json(v: Any):
    try:
        return json.loads(v) if isinstance(v, str) else v
    except ValueError:
        raise ExprError("Error parsing fromJson")


def cond(ctx: Ctx, expr: Any, status: dict) -> bool:
    if expr is None:
        return status.get("ok", True)
    if isinstance(expr, bool):
        return expr
    src = str(expr).strip()
    m = re.fullmatch(r"\$\{\{(.*)\}\}", src, re.S)
    src = m.group(1) if m else src
    # a bare status-less expression still implies success() (GitHub adds it unless a status function is used)
    has_status_fn = any(f in src for f in ("always()", "failure()", "success()", "cancelled()"))
    val = _truthy(evaluate(src, lambda p: _context_value(ctx, p), _funcs(ctx, status)))
    return val if has_status_fn else (val and status.get("ok", True))


# ── shell ────────────────────────────────────────────────────────────────────────────
# Parsing and control flow live in cicd_shell; the commands that need the engine (npm, docker, kubectl, ...) are below and the
# data utilities (grep, sed, git, gh, ...) in cicd_cmds.


def _command(ctx: Ctx, w: list[str], stdin: str, depth: int) -> tuple[int, str]:
    name, args = w[0], w[1:]
    fn = COMMANDS.get(name)
    if fn is not None:
        return fn(ctx, args, stdin)
    if name.startswith("./") or name.startswith("/") or name in ("bash", "sh"):
        script = args[0] if name in ("bash", "sh") and args else name
        path = repo.norm_path(ctx.cwd, script)
        text = cicd_cmds.fs_read(ctx, path)
        if text is None:
            ctx.emit(f"bash: {script}: No such file or directory")
            return 127, ""
        return _script(ctx, text, depth, args[1:] if name in ("bash", "sh") else args)
    if name in ctx.__dict__.get("package_bins", ()):
        ctx.emit(f"{name}: installed on this runner; running it is not modelled by the lab runner")
        return 1, ""
    ctx.emit(f"bash: line 1: {name}: command not found")
    return 127, ""


def _script(ctx: Ctx, text: str, depth: int, argv: list[str] | None = None) -> tuple[int, str]:
    saved = getattr(ctx, "argv", [])
    ctx.argv = list(argv or [])
    try:
        sh = cicd_shell.Shell(ctx, _command, depth + 1)
        rc, out = sh.run(text, capture=True)
    finally:
        ctx.argv = saved
    if out:
        ctx.emit(out.rstrip("\n"))
    return rc, ""


def _run_pipeline(ctx: Ctx, line: str, depth: int = 0, capture: bool = False) -> tuple[int, str]:
    sh = cicd_shell.Shell(ctx, _command, depth)
    return sh.run(line, capture=capture)


def _cmd_cd(ctx, a, stdin):
    target = repo.norm_path(ctx.cwd, a[0] if a else "")
    if not cicd_cmds.fs_isdir(ctx, target):
        ctx.emit(f"bash: cd: {a[0] if a else ''}: No such file or directory")
        return 1, ""
    ctx.cwd = target
    return 0, ""


def _cmd_base64(ctx, a, stdin):
    try:
        if "-d" in a or "--decode" in a:
            return 0, base64.b64decode(stdin.strip() or "").decode("utf-8", "replace")
        return 0, base64.b64encode(stdin.rstrip("\n").encode()).decode() + "\n"
    except Exception:  # noqa: BLE001
        ctx.emit("base64: invalid input")
        return 1, ""


def _cmd_set(ctx, a, stdin):
    i = 0
    while i < len(a):
        f = a[i]
        if f in ("-o", "+o") and i + 1 < len(a):
            if a[i + 1] == "pipefail":
                ctx.pipefail = f == "-o"
            i += 2
            continue
        if f.startswith("-") and len(f) > 1:
            ctx.xtrace = ctx.xtrace or "x" in f
            ctx.errexit = ctx.errexit or "e" in f
        elif f.startswith("+"):
            if "x" in f:
                ctx.xtrace = False
            if "e" in f:
                ctx.errexit = False
        i += 1
    return 0, ""


def _cmd_env(ctx, a, stdin):
    return 0, "".join(f"{k}={v}\n" for k, v in sorted(ctx.env.items()) if not k.startswith("__"))


def _cmd_printenv(ctx, a, stdin):
    if a:
        return (0, ctx.env.get(a[0], "") + "\n") if a[0] in ctx.env else (1, "")
    return _cmd_env(ctx, a, stdin)


def _cmd_false(ctx, a, stdin):
    return 1, ""


# npm ------------------------------------------------------------------------------------

def _pkg(ctx: Ctx):
    text = ctx.files.get(repo.norm_path(ctx.cwd, "package.json"))
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return {}


def _lock_packages(ctx: Ctx) -> tuple[list[str], str]:
    path = repo.norm_path(ctx.cwd, "package-lock.json")
    text = ctx.files.get(path)
    if text is None:
        return [], ""
    try:
        data = json.loads(text)
    except ValueError:
        return [], hashlib.sha256(text.encode()).hexdigest()
    pk = sorted(k.removeprefix("node_modules/") for k in (data.get("packages") or {}) if k)
    return pk, repo.hash_files(ctx.files, path)


def _cmd_npm(ctx, a, stdin):
    sub = a[0] if a else ""
    pkg = _pkg(ctx)
    if sub in ("ci", "install", "i"):
        if pkg is None:
            ctx.emit("npm ERR! code ENOENT\nnpm ERR! syscall open\nnpm ERR! path /home/runner/work/app/app/" + (ctx.cwd + "/" if ctx.cwd else "") +
                     "package.json\nnpm ERR! errno -2\nnpm ERR! enoent Could not read package.json: Error: ENOENT: no such file or directory")
            return 254, ""
        pk, lh = _lock_packages(ctx)
        if sub == "ci" and not lh:
            ctx.emit("npm ERR! The `npm ci` command can only install with an existing package-lock.json or\nnpm ERR! npm-shrinkwrap.json with lockfileVersion >= 1.")
            return 1, ""
        ctx.node_modules = {"source": "npm", "packages": pk, "lock_hash": lh}
        ctx.emit(f"added {max(len(pk), 1) * 7} packages, and audited {max(len(pk), 1) * 7 + 1} packages in 6s")
        return 0, ""
    if sub == "pkg" and a[1:2] == ["get"]:
        if pkg is None:
            ctx.emit("npm ERR! code ENOENT\nnpm ERR! enoent Could not read package.json")
            return 254, ""
        out = {k: pkg.get(k) for k in a[2:]} if len(a) > 3 else (json.dumps(pkg.get(a[2])) if len(a) == 3 and a[2] in pkg else "{}")
        return 0, (json.dumps(out, indent=2) if isinstance(out, dict) else out) + "\n"
    if sub in ("test", "t", "run", "run-script", "start"):
        extra = a[a.index("--") + 1:] if "--" in a else []
        script = a[1] if sub in ("run", "run-script") and len(a) > 1 else sub if sub in ("test", "t", "start") else ""
        script = "test" if script == "t" else script
        if pkg is None:
            ctx.emit("npm ERR! code ENOENT\nnpm ERR! enoent Could not read package.json: Error: ENOENT: no such file or directory, open '" +
                     "/home/runner/work/app/app/" + (ctx.cwd + "/" if ctx.cwd else "") + "package.json'")
            return 254, ""
        cmd = (pkg.get("scripts") or {}).get(script)
        if cmd is None:
            ctx.emit(f'npm ERR! Missing script: "{script}"')
            return 1, ""
        ctx.emit(f"> {pkg.get('name', 'app')}@{pkg.get('version', '1.0.0')} {script}\n> {cmd}")
        if ctx.node_modules is None:
            ctx.emit(f"sh: 1: {cmd.split()[0]}: not found\nnpm ERR! code 127")
            return 127, ""
        if script == "test":
            return _run_tests(ctx, pkg, extra)
        bad = _script_checks(ctx, script)
        if bad:
            ctx.emit(bad)
            ctx.emit(f"npm ERR! Lifecycle script `{script}` failed with error:\nnpm ERR! code 1")
            return 1, ""
        if script in ("build", "lint"):
            if script == "build" and not any(p.startswith(repo.norm_path(ctx.cwd, "src") + "/") for p in ctx.files):
                ctx.emit("Error: Could not resolve entry module (src/index.js)")
                return 1, ""
            ctx.emit(f"{script} completed" + (" — output written to dist/" if script == "build" else ""))
            if script == "build":
                ctx.written[repo.norm_path(ctx.cwd, "dist/index.js")] = "// built"
            return 0, ""
        return 0, ""
    ctx.emit(f"npm: unsupported subcommand '{sub}' in this lab")
    return 1, ""


def _script_checks(ctx: Ctx, script: str) -> str:
    """Planted faults of non-test npm scripts (lint, build, integration): `state["script_checks"][script]` is a list of rules.
    `{"file", "forbid"|"expect", "why"}` inspects a workspace file, `{"env"}` needs an environment variable, `{"missing_ok"}` is ignored."""
    for chk in (ctx.state.get("script_checks") or {}).get(script, []):
        if chk.get("env"):
            if not ctx.env.get(chk["env"]):
                return chk.get("why") or f"Error: {chk['env']} is not set"
            continue
        text = cicd_cmds.fs_read(ctx, chk["file"]) if chk.get("file") else None
        if chk.get("forbid") and text is not None and re.search(chk["forbid"], text):
            return chk.get("why") or f"{chk['file']}: lint error"
        if chk.get("expect") and (text is None or not re.search(chk["expect"], text)):
            return chk.get("why") or f"{chk['file']}: expected pattern not found"
    return ""


def _run_tests(ctx: Ctx, pkg: dict, extra: list[str] | None = None) -> tuple[int, str]:
    suite = (ctx.state.get("suites") or {}).get(ctx.cwd, [])
    cfg_text = ctx.files.get(repo.norm_path(ctx.cwd, "jest.config.json"))
    ignore: list[str] = []
    if cfg_text:
        try:
            ignore = list((json.loads(cfg_text).get("testPathIgnorePatterns")) or [])
        except ValueError:
            ctx.emit("Error: Could not parse jest.config.json")
            return 1, ""
    ignore = ["/node_modules/"] + ignore
    run_n = ctx.run["number"] + (ctx.run.get("attempt", 1) - 1)
    extra = list(extra or [])
    shard = None
    patterns: list[str] = []
    for x in extra:
        m = re.fullmatch(r"--shard[= ](\d+)/(\d+)", x)
        if m:
            shard = (int(m.group(1)), int(m.group(2)))
            if not (1 <= shard[0] <= shard[1]):
                ctx.emit(f"Error: --shard must be in the format \"--shard=x/y\" where x <= y")
                return 1, ""
        elif not x.startswith("-"):
            patterns.append(x)
    failed = passed = 0
    runnable = []
    for t in suite:
        tf = repo.norm_path(ctx.cwd, t["file"])
        if tf not in ctx.files or any(re.search(p, "/" + tf) for p in ignore):
            continue
        if patterns and not any(p in tf for p in patterns):
            continue
        runnable.append(t)
    runnable.sort(key=lambda t: t["file"])
    if shard:
        runnable = [t for k, t in enumerate(runnable) if k % shard[1] == shard[0] - 1]
        ctx.emit(f"Running shard {shard[0]} of {shard[1]}")
    if not runnable:
        ctx.emit("No tests found, exiting with code 1" if (patterns or shard is None) else "No tests found in this shard")
        return (1 if (patterns or shard is None) else 0), ""
    for t in runnable:
        tf = repo.norm_path(ctx.cwd, t["file"])
        ok, why = True, ""
        ctx.run.setdefault("meta", {}).setdefault("tests_run", []).append(t["file"])
        src = ctx.files.get(repo.norm_path(ctx.cwd, t["covers"])) if t.get("covers") else None
        if t.get("expect") and (src is None or not re.search(t["expect"], src)):
            ok, why = False, t.get("why") or "assertion failed"
        if ok and t.get("forbid") and src is not None and re.search(t["forbid"], src):
            ok, why = False, t.get("why") or "assertion failed"
        if ok and t.get("requires_pkg") and t["requires_pkg"] not in ctx.node_modules["packages"]:
            ok, why = False, f"Cannot find module '{t['requires_pkg']}' from '{t['file']}'"
        if ok and t.get("min_node") and int(str(ctx.node_version or "20").split(".")[0].replace("lts/*", "22") or 20) < int(t["min_node"]):
            ok, why = False, t.get("node_why") or f"TypeError: this test needs Node {t['min_node']} or newer (running v{ctx.node_version or '20'})"
        if ok and t.get("flaky"):
            fixed = t.get("stable_when") and re.search(t["stable_when"], ctx.files.get(tf, ""))
            if not fixed and (run_n + t.get("flaky_phase", 0)) % t.get("flaky_every", 3) == 0:
                ok, why = False, t.get("flaky_why") or "Exceeded timeout of 5000 ms for a test"
        label = ("PASS" if ok else "FAIL") + " " + t["file"]
        ctx.emit(label)
        if ok:
            passed += 1
        else:
            failed += 1
            ctx.emit(f"  ● {t['name']}\n    {why}")
    ctx.emit(f"Tests:       {failed} failed, {passed} passed, {failed + passed} total")
    return (1 if failed else 0), ""


def resolve_ref(ctx: Ctx, ref: str) -> str:
    """Commit sha for a branch, tag or (abbreviated) sha; '' when unknown."""
    r = ctx.state["repo"]
    tags = {**r.get("tags", {}), **getattr(ctx, "local_tags", {})}
    ref = ref.removeprefix("refs/heads/").removeprefix("refs/tags/").removeprefix("origin/")
    if ref in tags:
        return tags[ref]
    if ref in r["branches"]:
        return r["branches"][ref]
    matches = [x for x in r["commits"] if x.startswith(ref)] if len(ref) >= 4 else []
    return matches[0] if len(matches) == 1 else ""


def git_push(ctx: Ctx, args: list[str]) -> tuple[int, str]:
    """`git push` from a job: only tags are modelled. With the default GITHUB_TOKEN it creates the tag but starts no workflow."""
    r = ctx.state["repo"]
    if ctx.perms.get("contents") != "write":
        ctx.emit(f"remote: Permission to {r['name']}.git denied to github-actions[bot].\n"
                 f"fatal: unable to access 'https://github.com/{r['name']}/': The requested URL returned error: 403")
        return 128, ""
    pos = [x for x in args if not x.startswith("-")]
    local = getattr(ctx, "local_tags", {})
    names = list(local) if ("--tags" in args or "--follow-tags" in args) else [x for x in pos[1:] if x in local or x.startswith("refs/tags/")]
    names = [x.removeprefix("refs/tags/") for x in names]
    if not names:
        ctx.emit("Everything up-to-date")
        return 0, ""
    gh_token = ctx.secrets.get("GITHUB_TOKEN", "")
    fresh = []
    for n in names:
        sha = local.get(n) or r.get("tags", {}).get(n)
        if not sha:
            ctx.emit(f"error: src refspec {n} does not match any")
            return 1, ""
        if n in r.setdefault("tags", {}):
            ctx.emit(f" ! [rejected]        {n} -> {n} (already exists)")
            return 1, ""
        r["tags"][n] = sha
        fresh.append((n, sha))
        ctx.emit(f" * [new tag]         {n} -> {n}")
    # events created with the job's GITHUB_TOKEN never start workflows; a personal access token or GitHub App token does
    if ctx.checkout_token and ctx.checkout_token != gh_token:
        for n, sha in fresh:
            trigger(ctx.state, "push", n, sha, actor=ctx.run.get("actor", "ci"), ref_type="tag", changed=[])
        ctx.run.setdefault("meta", {})["tag_pushed_with"] = "pat"
    else:
        ctx.run.setdefault("meta", {})["tag_pushed_with"] = "github_token"
    ctx.run.setdefault("meta", {}).setdefault("tags_pushed", []).extend(n for n, _ in fresh)
    return 0, ""


# docker ----------------------------------------------------------------------------------

def _registry_host(ref: str) -> str:
    return ref.split("/")[0] if "/" in ref and ("." in ref.split("/")[0] or ":" in ref.split("/")[0]) else "docker.io"


def _token_valid(ctx: Ctx, host: str, user: str, password: str) -> bool:
    for t in (ctx.state.get("registry_auth") or {}).get("tokens", []):
        if t["host"] == host and t["active"] and t["value"] == password and t["user"] == user:
            ctx.run.setdefault("meta", {}).setdefault("login_tokens", []).append(t["id"])
            return True
    return False


def _cmd_docker(ctx, a, stdin):
    sub = a[0] if a else ""
    if sub == "login":
        host = next((x for x in a[1:] if not x.startswith("-")), "docker.io")
        user = a[a.index("-u") + 1] if "-u" in a else a[a.index("--username") + 1] if "--username" in a else ""
        pw = a[a.index("-p") + 1] if "-p" in a else stdin.strip()
        if not user or not pw:
            ctx.emit("Error: Cannot perform an interactive login from a non TTY device")
            return 1, ""
        if not _token_valid(ctx, host, user, pw):
            ctx.emit(f"Error response from daemon: Get \"https://{host}/v2/\": unauthorized: incorrect username or password")
            return 1, ""
        ctx.docker_login[host] = user
        ctx.emit("Login Succeeded")
        return 0, ""
    if sub == "build":
        tags = [a[i + 1] for i, x in enumerate(a) if x in ("-t", "--tag") and i + 1 < len(a)]
        context = next((x for x in reversed(a[1:]) if not x.startswith("-") and x not in tags), ".")
        ok, msg = _build_image(ctx, tags, context, dockerfile=a[a.index("-f") + 1] if "-f" in a else "")
        ctx.emit(msg)
        return (0 if ok else 1), ""
    if sub == "push":
        ref = a[1] if len(a) > 1 else ""
        return _push(ctx, ref)
    ctx.emit(f"docker: unsupported subcommand '{sub}' in this lab")
    return 1, ""


def _dockerignore(files: dict[str, str], cdir: str) -> list[str]:
    text = files.get(repo.norm_path(cdir, ".dockerignore"))
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]


def _ignored(patterns: list[str], rel: str) -> bool:
    from .cicd_runs import gh_glob
    hit = False
    for p in patterns:
        neg = p.startswith("!")
        pat = p[1:] if neg else p
        pat = pat.strip("/")
        rx = gh_glob(pat)
        if rx.fullmatch(rel) or rx.fullmatch(rel.split("/")[0]) or any(rx.fullmatch("/".join(rel.split("/")[:k])) for k in range(1, len(rel.split("/")) + 1)):
            hit = not neg
    return hit


def _build_image(ctx: Ctx, tags: list[str], context: str, dockerfile: str = "") -> tuple[bool, str]:
    cdir = repo.norm_path(ctx.cwd, context)
    dfile = repo.norm_path(ctx.cwd, dockerfile) if dockerfile else repo.norm_path(cdir, "Dockerfile")
    if dfile not in ctx.files:
        return False, f"ERROR: failed to solve: failed to read dockerfile: open {dockerfile or 'Dockerfile'}: no such file or directory"
    text = ctx.files[dfile]
    ignore = _dockerignore(ctx.files, cdir)
    prefix = cdir + "/" if cdir else ""
    in_ctx = {p[len(prefix):]: t for p, t in ctx.files.items() if p.startswith(prefix) and not _ignored(ignore, p[len(prefix):])}
    stages = 0
    for ln in text.splitlines():
        ln = ln.strip()
        m = re.match(r"^FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+\S+)?$", ln, re.I)
        if m:
            stages += 1
            base = m.group(1)
            if "$" not in base and base != "scratch":
                name, tag = kube.split_image(base)
                entry = (ctx.state.get("registry") or {}).get("images", {}).get(name)
                if entry is not None and tag not in entry["tags"]:
                    return False, f"ERROR: failed to solve: {base}: failed to resolve source metadata for docker.io/library/{base}: docker.io/library/{base}: not found"
            continue
        m = re.match(r"^(COPY|ADD)\s+(.*)$", ln, re.I)
        if m:
            parts = m.group(2).split()
            if any(x.startswith("--from=") for x in parts):
                continue
            parts = [x for x in parts if not x.startswith("--")]
            if len(parts) < 2:
                return False, f"ERROR: failed to solve: dockerfile parse error: {m.group(1)} requires at least two arguments"
            for src in parts[:-1]:
                if src.startswith(("http://", "https://")):
                    continue
                srel = src.strip("/").removeprefix("./")
                if srel in ("", "."):
                    continue
                from .cicd_runs import gh_glob
                rx = gh_glob(srel)
                if not any(rx.fullmatch(k) or k.startswith(srel.rstrip("/") + "/") for k in in_ctx):
                    why = " (it is excluded by .dockerignore)" if any(rx.fullmatch(p[len(prefix):]) or p.startswith(prefix + srel.rstrip("/") + "/") for p in ctx.files if p.startswith(prefix)) else ""
                    return False, f"ERROR: failed to solve: failed to compute cache key: failed to calculate checksum of ref {ctx.sha[:6]}::{ctx.sha[:6]}: \"/{srel}\": not found{why}"
    port = None
    m = re.search(r"^EXPOSE\s+(\d+)", text, re.M)
    if m:
        port = int(m.group(1))
    serves: set[str] = set()
    for p, t in in_ctx.items():
        if p.endswith((".js", ".py", ".ts")):
            serves |= set(re.findall(r"""\.(?:get|post)\(\s*['"](/[^'"]*)['"]""", t))
    digest = "sha256:" + hashlib.sha256((ctx.sha + dfile + "".join(sorted(serves))).encode()).hexdigest()[:16]
    for t in tags:
        ctx.built[t] = {"digest": digest, "serves": sorted(serves), "port": port, "built_from": ctx.sha,
                        "max_schema": _schema_of(ctx, prefix)}
    return True, f"Successfully built {digest[7:19]}\n" + "\n".join(f"Successfully tagged {t}" for t in tags)


def _schema_of(ctx: Ctx, prefix: str) -> int | None:
    t = ctx.files.get(prefix + "db/SCHEMA_VERSION") or ctx.files.get(prefix + "SCHEMA_VERSION")
    return int(t.strip()) if t and t.strip().isdigit() else None


def _push(ctx: Ctx, ref: str) -> tuple[int, str]:
    if ref not in ctx.built:
        ctx.emit(f"An image does not exist locally with the tag: {ref}")
        return 1, ""
    host = _registry_host(ref)
    if host not in ctx.docker_login:
        ctx.emit(f"denied: requested access to the resource is denied (not logged in to {host})")
        return 1, ""
    name, tag = kube.split_image(ref)
    reg = ctx.state["registry"]["images"].setdefault(name, {"tags": {}})
    prof = dict(ctx.built[ref])
    reg["tags"][tag] = prof
    ctx.run.setdefault("meta", {}).setdefault("pushed", []).append(ref)
    ctx.emit(f"The push refers to repository [{name}]\n{tag}: digest: {prof['digest']} size: 1573")
    return 0, ""


# kubectl ---------------------------------------------------------------------------------

def _ns_arg(ctx: Ctx, a: list[str]) -> str:
    for flag in ("-n", "--namespace"):
        if flag in a:
            return a[a.index(flag) + 1]
    return ctx.namespace


def _cmd_kubectl(ctx, a, stdin):
    from . import cicd_kubectl
    return cicd_kubectl.kubectl(ctx, a, stdin)


def _cmd_helm(ctx, a, stdin):
    from . import cicd_kubectl
    return cicd_kubectl.helm_cmd(ctx, a, stdin)


def _cmd_dbmate(ctx, a, stdin):
    if a[:1] != ["up"]:
        ctx.emit("dbmate: only `dbmate up` is available in this lab")
        return 1, ""
    mig = sorted(p for p in ctx.files if re.search(r"(^|/)db/migrations/\d+_[^/]+\.sql$", p))
    cur = int(ctx.state["db"].get("schema", 0))
    if len(mig) <= cur:
        ctx.emit("no pending migrations")
        return 0, ""
    for p in mig[cur:]:
        ctx.emit(f"Applying: {p.rsplit('/', 1)[-1]}")
        ctx.emit(ctx.files[p].strip().splitlines()[0] if ctx.files[p].strip() else "")
    ctx.state["db"]["schema"] = len(mig)
    ctx.emit(f"Applied {len(mig) - cur} migration(s); schema version is now {len(mig)}")
    return 0, ""


def _serve(ctx: Ctx, template: dict | None, path: str, ns: str, dep_name: str) -> tuple[int, str]:
    """(status code, body) of one backend serving `path`."""
    if not template:
        return 503, "no healthy upstream"
    served: set[str] = set()
    images = []
    for c in template.get("containers", []):
        prof, _ = kube.image_profile(ctx.state, c.get("image", ""))
        served |= set((prof or {}).get("serves") or [])
        images.append(c.get("image", ""))
    errs = kube.service_errors(ctx.state, ns, dep_name)
    if path not in served:
        return 404, "404 page not found"
    if errs and path != "/health":
        return 500, '{"error":"internal server error"}'
    return 200, json.dumps({"status": "ok", "image": images[0] if images else ""})


def _cmd_curl(ctx, a, stdin):
    flags: set[str] = set()
    out_file, fmt, url = "", "", ""
    i = 0
    while i < len(a):
        x = a[i]
        if x in ("-o", "--output") and i + 1 < len(a):
            out_file = a[i + 1]
            i += 1
        elif x in ("-w", "--write-out") and i + 1 < len(a):
            fmt = a[i + 1]
            i += 1
        elif x in ("-X", "-H", "-d", "--data", "-m", "--max-time", "--retry", "--connect-timeout", "-u", "--user", "-A", "--header", "--request") and i + 1 < len(a):
            i += 1
        elif x.startswith("http"):
            url = x
        elif x.startswith("--"):
            flags.add(x[2:])
        elif x.startswith("-") and len(x) > 1:
            flags |= set(x[1:])
        i += 1
    fail, silent, show_err = bool({"f", "fail"} & flags), bool({"s", "silent"} & flags), bool({"S", "show-error"} & flags)
    m = re.match(r"https?://([^/:?]+)(?::\d+)?(/[^?#]*)?", url)
    host, path = (m.group(1), m.group(2) or "/") if m else ("", "/")
    target = (ctx.state.get("ingress") or {}).get(host)
    internal = host in (ctx.state.get("internal_hosts") or []) and getattr(ctx, "runner_kind", "") != "self-hosted"
    if internal:
        target = None
    if not m or not target:
        if not silent or show_err:
            ctx.emit(f"curl: (6) Could not resolve host: {host or url}")
        return 6, ""
    ns, name = target
    seq = int(ctx.state.get("req_seq", 0))
    ctx.state["req_seq"] = seq + 1
    if kube.find(ctx.state, ns, "Service", name) is not None:
        eps = [e for e in kube.endpoints(ctx.state, ns, name) if e["ready"] > 0]
        total = sum(e["ready"] for e in eps)
        if not total:
            code, body = 503, "no healthy upstream"
        else:
            slot = seq % total
            for e in eps:
                if slot < e["ready"]:
                    code, body = _serve(ctx, e["template"], path, ns, e["name"])
                    break
                slot -= e["ready"]
    else:
        obj = kube.find(ctx.state, ns, "Deployment", name)
        st = kube.workload_status(ctx.state, obj) if obj else {}
        code, body = _serve(ctx, st.get("serving_template"), path, ns, name)
    text = "" if (fail and code >= 400) else body + ("\n" if body else "")
    if out_file:
        if out_file != "/dev/null":
            cicd_cmds.fs_write(ctx, out_file, text)
        text = ""
    if fmt:
        text += fmt.replace("%{http_code}", str(code)).replace("\\n", "\n")
    if fail and code >= 400:
        if not silent or show_err:
            ctx.emit(f"curl: (22) The requested URL returned error: {code}")
        return 22, text
    return 0, text


def _cmd_make(ctx, a, stdin):
    vars_: dict[str, str] = {}
    targets: list[str] = []
    mdir = ""
    i = 0
    while i < len(a):
        x = a[i]
        if x in ("-C", "--directory") and i + 1 < len(a):
            mdir = a[i + 1]
            i += 1
        elif re.fullmatch(r"[A-Za-z_]\w*=.*", x):
            k, _, v = x.partition("=")
            vars_[k] = v
        elif not x.startswith("-"):
            targets.append(x)
        i += 1
    base = repo.norm_path(ctx.cwd, mdir) if mdir else ctx.cwd
    text = None
    for n in ("Makefile", "makefile", "GNUmakefile"):
        text = cicd_cmds.fs_read(ctx, repo.norm_path(base, n))
        if text is not None:
            break
    if text is None:
        ctx.emit("make: *** No targets specified and no makefile found.  Stop.")
        return 2, ""
    rules: dict[str, tuple[list[str], list[tuple[int, str]]]] = {}
    first = ""
    cur = None
    for ln_no, raw in enumerate(text.split("\n"), 1):
        if raw.startswith("\t") and cur is not None:
            rules[cur][1].append((ln_no, raw[1:]))
            continue
        m = re.match(r"^([A-Za-z_]\w*)\s*[:?]?=\s*(.*)$", raw)
        if m and ":" not in raw.split("=")[0].rstrip(":?"):
            vars_.setdefault(m.group(1), m.group(2).strip())
            continue
        m = re.match(r"^([A-Za-z0-9_.\-/%]+)\s*:\s*([^=]*)$", raw)
        if m and not raw.startswith("."):
            cur = m.group(1)
            rules[cur] = (m.group(2).split(), [])
            first = first or cur
        elif raw.strip() and not raw.startswith("#"):
            cur = None
    done: set[str] = set()

    def expand(line: str) -> str:
        line = re.sub(r"\$\(([A-Za-z_]\w*)\)|\$\{([A-Za-z_]\w*)\}", lambda mm: vars_.get(mm.group(1) or mm.group(2), ctx.env.get(mm.group(1) or mm.group(2), "")), line)
        return line.replace("$$", "$")

    def build(t: str) -> int:
        if t in done:
            return 0
        if t not in rules:
            ctx.emit(f"make: *** No rule to make target '{t}'.  Stop.")
            return 2
        deps, recipe = rules[t]
        for d in deps:
            if build(d):
                return 2
        done.add(t)
        saved = ctx.cwd
        ctx.cwd = base
        try:
            for ln_no, line in recipe:
                silent = line.startswith("@")
                ignore = line.lstrip("@").startswith("-")
                cmd = expand(line.lstrip("@-"))
                if not silent:
                    ctx.emit(cmd)
                rc, _o = _run_pipeline(ctx, cmd)
                if rc and not ignore:
                    ctx.emit(f"make: *** [Makefile:{ln_no}: {t}] Error {rc}")
                    return 2
        finally:
            ctx.cwd = saved
        return 0

    for t in targets or [first]:
        if build(t):
            return 2, ""
    return 0, ""


# aws -------------------------------------------------------------------------------------

def _cmd_aws(ctx, a, stdin):
    if not ctx.aws_role:
        ctx.emit("Unable to locate credentials. You can configure credentials by running \"aws configure\".")
        return 253, ""
    if a[:2] == ["sts", "get-caller-identity"]:
        return 0, json.dumps({"UserId": "AROAEXAMPLE:GitHubActions", "Account": "123456789012", "Arn": ctx.aws_role.replace(":role/", ":assumed-role/") + "/GitHubActions"}, indent=2) + "\n"
    if a[:1] == ["s3"]:
        ctx.emit("upload: dist/index.js to s3://fixitlab-prod-site/index.js")
        return 0, ""
    ctx.emit(f"aws: unsupported command '{' '.join(a[:2])}' in this lab")
    return 1, ""


def _packages(ctx: Ctx, prog: str, args: list[str], root: bool) -> tuple[int, str]:
    """apt-get, apt, dpkg and pip on the job's runner: what they install is gone with the job."""
    layer = ctx.__dict__.setdefault("packages", {"lists": True})
    rc, text, new, gone = container_pkgs.run(layer, prog, args, root=root)
    bins = ctx.__dict__.setdefault("package_bins", [])
    bins[:] = [b for b in [*bins, *new] if b not in gone]
    return rc, text + "\n"


def _cmd_sudo(ctx, a, stdin):
    words = list(a)
    while words and words[0].startswith("-"):
        words.pop(0)
    if not words:
        return 1, "usage: sudo command\n"
    if words[0] in container_pkgs.PROGRAMS:  # a hosted runner's account has passwordless sudo
        return _packages(ctx, words[0], words[1:], True)
    return _command(ctx, words, stdin, 0)


COMMANDS = {
    **cicd_cmds.COMMANDS,
    **{name: (lambda c, a, s, _n=name: _packages(c, _n, a, False)) for name in ("apt", "apt-get", "dpkg", "pip", "pip3")},
    "sudo": _cmd_sudo,
    "cd": _cmd_cd, "base64": _cmd_base64, "set": _cmd_set, "env": _cmd_env, "printenv": _cmd_printenv, "true": cicd_cmds.cmd_noop,
    ":": cicd_cmds.cmd_noop, "false": _cmd_false, "sleep": cicd_cmds.cmd_noop,
    "npm": _cmd_npm, "dbmate": _cmd_dbmate, "docker": _cmd_docker, "kubectl": _cmd_kubectl, "helm": _cmd_helm, "make": _cmd_make, "curl": _cmd_curl, "aws": _cmd_aws,
    "pwd": lambda ctx, a, s: (0, "/home/runner/work/app/app" + ("/" + ctx.cwd if ctx.cwd else "") + "\n"),
}


# ── actions (uses:) ──────────────────────────────────────────────────────────────────

def _with(ctx: Ctx, step: dict) -> dict:
    return {k: interpolate(ctx, v) for k, v in (step.get("with") or {}).items()}


def _act_checkout(ctx, step, w):
    if ctx.perms.get("contents", "none") == "none":
        ctx.emit(f"remote: Repository not found.\nfatal: repository 'https://github.com/{ctx.state['repo']['name']}/' not found\n"
                 "(the job's GITHUB_TOKEN has no `contents` permission)")
        return 128
    ref = str(w.get("ref", "") or "")
    sha = ctx.sha
    if ref:
        target = resolve_ref(ctx, ref)
        if not target:
            ctx.emit(f"##[error]fatal: couldn't find remote ref {ref}")
            return 1
        sha = target
        ctx.all_files = repo.files_at(ctx.state["repo"], sha)
    ctx.checked_out = True
    ctx.checkout_token = str(w.get("token", "") or ctx.secrets.get("GITHUB_TOKEN", ""))
    ctx.emit(f"Syncing repository: {ctx.state['repo']['name']}\nChecking out {sha[:7]} on {ref or ctx.branch}")
    return 0


def _act_setup_node(ctx, step, w):
    ver = str(w.get("node-version", "")).strip()
    if w.get("node-version-file"):
        ver = "20"
    if ver and ver.split(".")[0] not in NODE_VERSIONS and ver not in NODE_VERSIONS:
        ctx.emit(f"Error: Unable to find Node version '{ver}' for platform linux and architecture x64.")
        return 1
    ctx.node_version = ver or "20"
    if w.get("cache"):
        dep = str(w.get("cache-dependency-path", "")).strip()
        found = [p for p in (repo.glob_files(ctx.files, dep) if dep else [x for x in ("package-lock.json", "npm-shrinkwrap.json", "yarn.lock") if x in ctx.files])]
        if not found:
            ctx.emit("Error: Some specified paths were not resolved, unable to cache dependencies." if dep else
                     "Error: Dependencies lock file is not found in /home/runner/work/app/app. Supported file patterns: package-lock.json,npm-shrinkwrap.json,yarn.lock")
            return 1
        ctx.emit("Cache restored from key: node-cache-Linux-x64-npm-" + repo.hash_files(ctx.files, *found)[:12])
    ctx.emit(f"Node.js v{ctx.node_version}.0 is active")
    return 0


def _act_cache(ctx, step, w):
    key, rkeys = w.get("key", ""), [k.strip() for k in str(w.get("restore-keys", "")).splitlines() if k.strip()]
    paths = [p.strip() for p in str(w.get("path", "")).splitlines() if p.strip()]
    if not key or not paths:
        ctx.emit("Error: Input required and not supplied: " + ("key" if not key else "path"))
        return 1
    caches = ctx.state.setdefault("caches", [])
    hit = next((c for c in caches if c["key"] == key), None)
    matched, exact = hit, bool(hit)
    if not hit:
        for rk in rkeys:
            cands = [c for c in caches if c["key"].startswith(rk)]
            if cands:
                matched = max(cands, key=lambda c: c["created"])
                break
    sid = step.get("id")
    if sid:
        ctx.step_state.setdefault(sid, {}).setdefault("outputs", {})["cache-hit"] = "true" if exact else "false"
    if matched:
        ctx.emit(f"Cache restored from key: {matched['key']}" + ("" if exact else " (restore-keys match; cache-hit is false)"))
        if any("node_modules" in p for p in paths) and matched.get("packages") is not None:
            ctx.node_modules = {"source": "cache", "packages": list(matched["packages"]), "lock_hash": matched.get("lock_hash", "")}
    else:
        ctx.emit(f"Cache not found for input keys: {key}")
    if not exact:
        ctx.cache_saves.append({"key": key, "paths": paths})
    return 0


def _act_docker_login(ctx, step, w):
    host, user, pw = w.get("registry", "docker.io"), w.get("username", ""), w.get("password", "")
    if not user or not pw:
        ctx.emit("Error: Username and password required")
        return 1
    if not _token_valid(ctx, host, user, pw):
        ctx.emit(f"Error: Error response from daemon: Get \"https://{host}/v2/\": unauthorized: incorrect username or password")
        return 1
    ctx.docker_login[host] = user
    ctx.emit(f"Login Succeeded! ({host})")
    return 0


def _act_build_push(ctx, step, w):
    tags = [t.strip() for t in str(w.get("tags", "")).splitlines() if t.strip()]
    if not tags:
        ctx.emit("ERROR: no tags specified")
        return 1
    ok, msg = _build_image(ctx, tags, w.get("context", "."), w.get("file", ""))
    ctx.emit(msg)
    if not ok:
        return 1
    if str(w.get("push", "false")).lower() == "true":
        for t in tags:
            if _push(ctx, t)[0] != 0:
                return 1
    return 0


def _act_aws_creds(ctx, step, w):
    role = w.get("role-to-assume", "")
    if not role:
        ctx.emit("Error: Credentials could not be loaded, please check your action inputs: Could not load credentials from any providers")
        return 1
    if ctx.perms.get("id-token") != "write":
        ctx.emit("Error: Could not assume role with OIDC: Could not get ID token: Unable to get ACTIONS_ID_TOKEN_REQUEST_URL env variable\n"
                 "(add `permissions: id-token: write` to the job)")
        return 1
    roles = (ctx.state.get("cloud") or {}).get("roles", {})
    spec = roles.get(role)
    if spec is None:
        ctx.emit(f"Error: Could not assume role with OIDC: Role {role} does not exist")
        return 1
    env = ctx.job.get("environment")
    env_name = env.get("name") if isinstance(env, dict) else env
    sub = (f"repo:{ctx.state['repo']['name']}:environment:{env_name}" if env_name else
           f"repo:{ctx.state['repo']['name']}:pull_request" if ctx.event == "pull_request" else
           f"repo:{ctx.state['repo']['name']}:ref:refs/heads/{ctx.branch}")
    if not any(re.fullmatch(re.escape(p).replace(r"\*", ".*"), sub) for p in spec.get("trust_sub", [])):
        ctx.emit(f"Error: Could not assume role with OIDC: Not authorized to perform sts:AssumeRoleWithWebIdentity\n"
                 f"(the token's subject is '{sub}'; the role trusts {spec.get('trust_sub') or 'nothing'})")
        return 1
    ctx.aws_role = role
    ctx.emit(f"Assumed role {role} as {sub}")
    return 0


def _act_k8s_context(ctx, step, w):
    if not w.get("kubeconfig"):
        ctx.emit("Error: Input required and not supplied: kubeconfig")
        return 1
    if "server:" not in w["kubeconfig"]:
        ctx.emit("Error: error loading kubeconfig: invalid configuration: no configuration has been provided")
        return 1
    ctx.kube_ctx = True
    ctx.namespace = w.get("namespace") or "default"
    ctx.emit("Kubernetes context set")
    return 0


ACTIONS = {"actions/checkout": _act_checkout, "actions/setup-node": _act_setup_node, "actions/cache": _act_cache,
           "docker/login-action": _act_docker_login, "docker/build-push-action": _act_build_push,
           "aws-actions/configure-aws-credentials": _act_aws_creds, "azure/k8s-set-context": _act_k8s_context}


def _scan_exposure(state: dict, run: dict) -> None:
    """Record which registry tokens appear (verbatim or base64) anywhere in this run's logs."""
    text = actions_text(run)
    exposed = []
    for t in (state.get("registry_auth") or {}).get("tokens", []):
        if t["value"] and (t["value"] in text or base64.b64encode(t["value"].encode()).decode() in text):
            exposed.append(t["id"])
    run.setdefault("meta", {})["exposed"] = exposed


def actions_text(run: dict) -> str:
    return "\n".join(ln for j in run["jobs"] for s in j["steps"] for ln in s["lines"])


def _uses(ctx: Ctx, step: dict) -> int:
    ref = str(step["uses"])
    name = ref.split("@")[0]
    base = next((a for a in SUPPORTED_ACTIONS if name == a or name.startswith(a + "/")), None)
    ctx.emit(f"##[group]Run {ref}")
    if base is None:
        ctx.emit(f"Error: the action '{name}' is not available in this lab (supported: {', '.join(SUPPORTED_ACTIONS)})")
        return 1
    return ACTIONS[base](ctx, step, _with(ctx, step))


def _run_block(ctx: Ctx, script: str) -> int:
    ctx.errexit, ctx.xtrace = True, False
    first = script.strip().split("\n")[0]
    ctx.emit(f"##[group]Run {first}")
    rc, _out = _run_pipeline(ctx, script)
    if rc != 0:
        ctx.emit(f"##[error]Process completed with exit code {rc}.")
    return rc


# Run planning, triggers and execution live in cicd_runs (it imports this module, so it is imported last).
from .cicd_runs import (  # noqa: E402,F401
    HOSTED, PERM_KEYS, all_text, approve, cancel_run, check_runs_for, effective_permissions, execute, parse_workflow, rerun, trigger, triggers,
    workflow_paths, workflow_runs_on,
)

from . import cicd_uses as _cicd_uses  # noqa: E402

_cicd_uses.register()
