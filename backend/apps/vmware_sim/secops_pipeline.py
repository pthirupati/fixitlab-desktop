"""A deterministic model of a GitHub-Actions-style CI pipeline, used by the DevSecOps supply-chain labs.

Real YAML grammar (PyYAML safe_load, with the YAML-1.1 `on:` -> True quirk handled), an actionlint-style structural check, `if:`
expressions, `${{ }}` substitution with untrusted-context detection, job ordering by `needs`, token permissions, secrets
availability per event, and a small bash model (`bash -e` semantics, `&&`, `||`, `;`, `set +e`, `|| true`, `exit N`,
`>> $GITHUB_OUTPUT`). Steps run stubbed tools and actions (see `secops_scanners`) over an in-memory file system and a
synthetic world (advisories, image catalog, action registry). Nothing is executed for real and nothing touches a network.
"""

from __future__ import annotations

import ast
import operator
import re
import shlex
from dataclasses import dataclass, field
from types import SimpleNamespace

import yaml

from . import container_pkgs

TOP_KEYS = {"name", "run-name", "on", "permissions", "env", "defaults", "concurrency", "jobs"}
JOB_KEYS = {"name", "needs", "if", "runs-on", "permissions", "env", "steps", "environment", "outputs", "timeout-minutes",
            "continue-on-error", "strategy", "defaults", "concurrency", "services", "container"}
STEP_KEYS = {"name", "id", "if", "uses", "with", "run", "env", "shell", "continue-on-error", "working-directory", "timeout-minutes"}
PERM_SCOPES = {"actions", "attestations", "checks", "contents", "deployments", "id-token", "issues", "discussions", "packages", "pages",
               "pull-requests", "repository-projects", "security-events", "statuses"}
UNTRUSTED = re.compile(
    r"github\.(head_ref|event\.(issue|pull_request|comment|review|review_comment|head_commit|commits|pages)[\w.\[\]*]*\.(title|body|"
    r"head\.ref|head\.label|message|name|email|ref|default_branch))")
EXPR = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")


class WorkflowError(Exception):
    pass


def load_workflow(text: str) -> dict:
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        raise WorkflowError(f"YAML syntax error{f' at line {mark.line + 1}, column {mark.column + 1}' if mark else ''}: "
                            f"{getattr(exc, 'problem', None) or exc}")
    if not isinstance(doc, dict):
        raise WorkflowError("the workflow must be a YAML mapping with `on:` and `jobs:`")
    if True in doc and "on" not in doc:
        doc["on"] = doc.pop(True)
    for key in doc:
        if key not in TOP_KEYS:
            raise WorkflowError(f"unexpected key \"{key}\" in the workflow (allowed: {', '.join(sorted(TOP_KEYS))})")
    if "on" not in doc:
        raise WorkflowError("the workflow has no `on:` trigger")
    jobs = doc.get("jobs")
    if not isinstance(jobs, dict) or not jobs:
        raise WorkflowError("`jobs:` must be a mapping with at least one job")
    _check_permissions(doc.get("permissions"), "workflow")
    for jid, job in jobs.items():
        if not isinstance(job, dict):
            raise WorkflowError(f"job \"{jid}\" must be a mapping")
        for key in job:
            if key not in JOB_KEYS:
                raise WorkflowError(f"unexpected key \"{key}\" in job \"{jid}\"")
        if "runs-on" not in job:
            raise WorkflowError(f"job \"{jid}\" has no `runs-on`")
        if not isinstance(job.get("steps"), list) or not job["steps"]:
            raise WorkflowError(f"job \"{jid}\" needs a non-empty `steps` list")
        _check_permissions(job.get("permissions"), f"job {jid}")
        for need in ([job["needs"]] if isinstance(job.get("needs"), str) else job.get("needs") or []):
            if need not in jobs:
                raise WorkflowError(f"job \"{jid}\" needs \"{need}\", which is not defined")
        for i, st in enumerate(job["steps"], 1):
            if not isinstance(st, dict):
                raise WorkflowError(f"step {i} of job \"{jid}\" must be a mapping")
            for key in st:
                if key not in STEP_KEYS:
                    raise WorkflowError(f"unexpected key \"{key}\" in step {i} of job \"{jid}\"")
            if ("uses" in st) == ("run" in st):
                raise WorkflowError(f"step {i} of job \"{jid}\" must have exactly one of `uses` or `run`")
    return doc


def _check_permissions(p, where: str) -> None:
    if p is None or p in ("read-all", "write-all"):
        return
    if p == {}:
        return
    if not isinstance(p, dict):
        raise WorkflowError(f"invalid permissions in {where}: use read-all, write-all, or a mapping of scope: read|write|none")
    for scope, level in p.items():
        if scope not in PERM_SCOPES or level not in ("read", "write", "none"):
            raise WorkflowError(f"invalid permissions in {where}: `{scope}: {level}` (scopes: {', '.join(sorted(PERM_SCOPES))}; levels: read, write, none)")


def effective_permissions(wf: dict, job: dict, fork_pr: bool) -> dict:
    p = job.get("permissions", wf.get("permissions"))
    if p is None:
        p = "write-all"  # the lab organisation still has the legacy permissive default token
    if p == "write-all":
        perms = {s: "write" for s in PERM_SCOPES}
    elif p == "read-all":
        perms = {s: "read" for s in PERM_SCOPES}
    else:
        perms = {s: "none" for s in PERM_SCOPES}
        perms.update(p)
    if fork_pr:
        perms = {s: ("none" if l == "none" else "read") for s, l in perms.items()}
        perms["id-token"] = "none"
    return perms


def triggers(wf: dict) -> dict:
    on = wf.get("on")
    if isinstance(on, str):
        return {on: {}}
    if isinstance(on, list):
        return {k: {} for k in on}
    if isinstance(on, dict):
        return {k: (v or {}) for k, v in on.items()}
    return {}


def triggered(wf: dict, event: dict) -> bool:
    t = triggers(wf).get(event["name"])
    if t is None:
        return False
    if event["name"] == "push":
        branches = t.get("branches") if isinstance(t, dict) else None
        if branches and event.get("branch") not in branches:
            return False
    return True


# ── expressions ──────────────────────────────────────────────────────────────

class Ns:
    def __init__(self, data):
        self._d = data

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        v = self._d.get(name, "") if isinstance(self._d, dict) else ""
        return Ns(v) if isinstance(v, dict) else v


def _lookup(path: str, ctx: dict):
    cur = ctx
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return ""
    return cur


def expand(text: str, ctx: dict, record=None) -> str:
    def sub(m):
        expr = m.group(1)
        if record is not None:
            record(expr)
        if re.fullmatch(r"[\w.\-]+", expr):
            v = _lookup(expr, ctx)
            return "" if isinstance(v, dict) else str(v)
        return str(eval_expr(expr, ctx))
    return EXPR.sub(sub, str(text))


def eval_expr(expr: str, ctx: dict, status: str = "success"):
    src = expr
    # No ".format": on a string it can read the attributes (and so the module globals) behind the objects passed in.
    if not re.fullmatch(r"[\w\s.'\"()=!&|<>,\-/:*${}\[\]]*", src) or "__" in src or re.search(r"\.\s*format", src):
        return False
    src = src.replace("&&", " and ").replace("||", " or ")
    src = re.sub(r"!(?!=)", " not ", src)
    src = re.sub(r"\btrue\b", "True", src)
    src = re.sub(r"\bfalse\b", "False", src)
    src = re.sub(r"\bnull\b", "None", src)
    env = {k: (Ns(v) if isinstance(v, dict) else v) for k, v in ctx.items()}
    env.update({
        "always": lambda: True, "success": lambda: status == "success", "failure": lambda: status == "failure",
        "cancelled": lambda: False,
        "startsWith": lambda s, p: str(s).lower().startswith(str(p).lower()),
        "endsWith": lambda s, p: str(s).lower().endswith(str(p).lower()),
        "contains": lambda s, p: str(p).lower() in str(s).lower(), "format": lambda f, *a: f})
    if len(src) > MAX_EXPR:
        return False
    try:
        return _evaluate(ast.parse(src.strip(), mode="eval").body, env)
    except Exception:  # noqa: BLE001 - a bad expression is simply false
        return False


MAX_EXPR = 2000
_COMPARE = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
            ast.Gt: operator.gt, ast.GtE: operator.ge, ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}


def _evaluate(node, env):
    """Just what a workflow expression needs. No arithmetic: ``9**9**9`` or a huge string repeat would
    stall the one engine process."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return env[node.id]
    if isinstance(node, ast.Attribute):
        value = _evaluate(node.value, env)
        if not isinstance(value, Ns) or node.attr.startswith("_"):
            raise ValueError("not a context value")
        return getattr(value, node.attr)
    if isinstance(node, ast.Subscript):
        return _evaluate(node.value, env)[_evaluate(node.slice, env)]
    if isinstance(node, ast.BoolOp):
        value = None
        for part in node.values:  # as Python's and/or: the deciding operand is the result
            value = _evaluate(part, env)
            if bool(value) == isinstance(node.op, ast.Or):
                break
        return value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return not _evaluate(node.operand, env)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
        return -node.operand.value
    if isinstance(node, ast.Compare):
        left = _evaluate(node.left, env)
        for op, part in zip(node.ops, node.comparators):
            right = _evaluate(part, env)
            if not _COMPARE[type(op)](left, right):
                return False
            left = right
        return True
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_evaluate(part, env) for part in node.elts]
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
        return env[node.func.id](*[_evaluate(arg, env) for arg in node.args])
    raise ValueError("not supported in a workflow expression")


# ── execution ────────────────────────────────────────────────────────────────

@dataclass
class StepRec:
    name: str
    status: str  # success | failure | skipped
    log: list = field(default_factory=list)


@dataclass
class Run:
    triggered: bool = True
    error: str = ""
    jobs: dict = field(default_factory=dict)
    log: list = field(default_factory=list)
    published: list = field(default_factory=list)  # images pushed: {"ref","digest"}
    attestations: list = field(default_factory=list)
    artifacts: list = field(default_factory=list)
    secrets_to_untrusted: list = field(default_factory=list)
    injections: list = field(default_factory=list)
    exposed_secret_steps: list = field(default_factory=list)  # (job, step name, secret names)
    files: dict = field(default_factory=dict)
    deployed: list = field(default_factory=list)
    notes: list = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return any(j["status"] == "failure" for j in self.jobs.values())

    def job_ran(self, jid: str) -> bool:
        return self.jobs.get(jid, {}).get("status") in ("success", "failure")

    def text(self) -> str:
        return "\n".join(self.log)


class Ctx:
    """Execution context handed to tools and actions."""
    def __init__(self, run: Run, fs: dict, event: dict, world: dict):
        self.run, self.fs, self.event, self.world = run, fs, event, world
        self.outputs: dict[str, dict] = {}
        self.step_log: list[str] = []
        self.job: str = ""
        self.perms: dict = {}
        self.secrets_available = True
        self.checkout: dict = {}
        self.env: dict = {}
        self.environment: str = ""


TOOLS: dict = {}
ACTIONS: dict = {}


def tool(name: str):
    def deco(fn):
        TOOLS[name] = fn
        return fn
    return deco


def action(name: str):
    def deco(fn):
        ACTIONS[name] = fn
        return fn
    return deco


GENERIC_OK = {"make", "npm", "pytest", "python", "python3", "pip3", "mkdir", "ls", "cat", "cp", "mv", "chmod", "git", "curl", "sh", "bash", "./deploy.sh", "./build.sh",
              "tar", "gzip", "sleep", "touch", "date", "uname", "which", "grep", "sed", "awk", "head", "tail", "wc", "sort", "tee", "cut", "tr"}


def _words(line: str) -> list[str]:
    lex = shlex.shlex(line, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    return list(lex)


def run_script(ctx: Ctx, script: str, env: dict, step_shell: str = "bash") -> int:
    errexit = True
    last_rc = 0
    logical, buf = [], ""
    for raw in str(script).splitlines():
        if raw.rstrip().endswith("\\"):
            buf += raw.rstrip()[:-1] + " "
            continue
        logical.append(buf + raw)
        buf = ""
    if buf:
        logical.append(buf)
    for line in logical:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            words = _words(line)
        except ValueError as exc:
            ctx.step_log.append(f"bash: syntax error: {exc}")
            return 2
        if "|" in words or "(" in words or ")" in words:
            ctx.step_log.append("bash: pipes and subshells are not modelled by this lab's shell; run one command per line")
            return 2
        # split into [cmd, op, cmd, ...]
        cmds: list = [[]]
        for w in words:
            if w in ("&&", "||", ";"):
                cmds.append(w)
                cmds.append([])
            else:
                cmds[-1].append(w)
        rc = 0
        skip_until = None
        i = 0
        while i < len(cmds):
            part = cmds[i]
            if isinstance(part, str):
                i += 1
                continue
            op = cmds[i - 1] if i else ";"
            run_it = (op == ";") or (op == "&&" and rc == 0) or (op == "||" and rc != 0)
            if run_it and part:
                rc = _simple(ctx, part, env)
                if part[0] == "set":
                    for a in part[1:]:
                        if a in ("+e", "+eu", "+euo"):
                            errexit = False
                        if a in ("-e", "-eu", "-euo"):
                            errexit = True
                    rc = 0
                if part[0] == "exit":
                    return rc
            i += 1
        last_rc = rc
        if rc != 0 and errexit:
            return rc
    return last_rc if errexit else 0


def _syntax_error(fs: dict) -> str:
    for path in sorted(fs):
        if not path.endswith(".py"):
            continue
        try:
            compile(fs[path], path, "exec")
        except (SyntaxError, ValueError) as exc:
            return f"ERROR collecting {path}: {type(exc).__name__}: {exc.msg if isinstance(exc, SyntaxError) else exc} (line {getattr(exc, 'lineno', '?')})"
    return ""


def _simple(ctx: Ctx, argv: list[str], env: dict) -> int:
    redirect = None
    if ">>" in argv or ">" in argv:
        k = argv.index(">>" if ">>" in argv else ">")
        redirect = (argv[k], argv[k + 1] if k + 1 < len(argv) else "")
        argv = argv[:k]
    argv = [re.sub(r"\$\{?(\w+)\}?", lambda m: str(env.get(m.group(1), "")), a) for a in argv]
    if not argv:
        return 0
    sudo = argv[0] == "sudo" and len(argv) > 1
    if sudo:
        argv = [a for i, a in enumerate(argv) if i and not (i == 1 and a.startswith("-"))] or ["true"]
    name = argv[0]
    out, rc = "", 0
    if name in ("apt", "apt-get", "dpkg"):  # the hosted Ubuntu runner: root only through sudo, gone with the job
        layer = ctx.__dict__.setdefault("packages", {"lists": True})
        rc, out, _new, _gone = container_pkgs.run(layer, name, argv[1:], root=sudo)
    elif name == "echo":
        out = " ".join(a for a in argv[1:] if not a.startswith("-n"))
    elif name == "true" or name == ":":
        rc = 0
    elif name == "false":
        rc = 1
    elif name == "exit":
        rc = int(argv[1]) if len(argv) > 1 and argv[1].lstrip("-").isdigit() else 0
    elif name in ("set", "export", "cd", "unset"):
        if name == "export":
            for a in argv[1:]:
                if "=" in a:
                    k, _, v = a.partition("=")
                    env[k] = v
        rc = 0
    elif name in TOOLS:
        rc, out = TOOLS[name](ctx, argv, env)
    elif name in ("pytest", "python", "python3") and "pytest" in " ".join(argv):
        # The tests are not run here, but code that cannot be imported fails collection, as it does under real pytest.
        broken = _syntax_error(ctx.fs)
        rc, out = (2, broken) if broken else (0, "")
    elif name in GENERIC_OK:
        out = ""
        rc = 0
    else:
        rc, out = 127, f"bash: {name}: command not found"
    if redirect and redirect[1].endswith("GITHUB_OUTPUT") and out:
        k, _, v = out.partition("=")
        ctx.outputs.setdefault(ctx.job + "/_last", {})[k] = v
    elif out:
        ctx.step_log.extend(str(out).splitlines())
    return rc


def _job_order(jobs: dict) -> list[str]:
    done, order = set(), []
    while len(order) < len(jobs):
        progressed = False
        for jid, job in jobs.items():
            needs = [job["needs"]] if isinstance(job.get("needs"), str) else list(job.get("needs") or [])
            if jid not in done and all(n in done for n in needs):
                done.add(jid)
                order.append(jid)
                progressed = True
        if not progressed:
            raise WorkflowError("jobs form a dependency cycle through `needs`")
    return order


def run_workflow(wf_text: str, fs: dict, event: dict, world: dict) -> Run:
    run = Run(files=fs)
    try:
        wf = load_workflow(wf_text)
    except WorkflowError as exc:
        run.error = str(exc)
        run.log.append(f"Invalid workflow file: {exc}")
        run.jobs = {}
        return run
    if not triggered(wf, event):
        run.triggered = False
        run.log.append(f"The workflow is not triggered by `{event['name']}` on {event.get('branch', 'this ref')}.")
        return run
    fork_pr = bool(event.get("fork")) and event["name"] == "pull_request"
    secrets_ok = not fork_pr
    github = {"event_name": event["name"], "sha": "9f3c2ab41d5e7a60b18c3d94e2f7a1b05c6d8e39", "ref": f"refs/heads/{event.get('branch', 'main')}",
              "ref_name": event.get("branch", "main"), "actor": event.get("actor", "dev"), "repository": "acme/shop",
              "head_ref": event.get("head_ref", ""), "event": event.get("payload", {})}
    ctx = Ctx(run, fs, event, world)
    ctx.secrets_available = secrets_ok
    world["workflow_identity"] = (f"https://github.com/{event.get('repo', 'acme/shop')}/.github/workflows/{world.get('workflow_file', 'ci.yml')}"
                                  f"@refs/heads/{event.get('branch', 'main')}")
    results: dict[str, str] = {}
    job_outputs: dict[str, dict] = {}
    try:
        order = _job_order(wf["jobs"])
    except WorkflowError as exc:
        run.error = str(exc)
        return run
    for jid in order:
        job = wf["jobs"][jid]
        needs = [job["needs"]] if isinstance(job.get("needs"), str) else list(job.get("needs") or [])
        rec = {"status": "success", "steps": []}
        run.jobs[jid] = rec
        base = {"github": github, "env": {}, "secrets": {}, "steps": {}, "needs": {n: {"result": results.get(n, "skipped"), "outputs": job_outputs.get(n, {})} for n in needs},
                "inputs": event.get("inputs", {}), "runner": {"os": "Linux"}}
        upstream_bad = [n for n in needs if results.get(n) != "success"]
        cond = job.get("if")
        status_for_if = "failure" if upstream_bad else "success"
        if (upstream_bad and not (cond and "always()" in str(cond) or cond and "failure()" in str(cond))) or \
                (cond is not None and not eval_expr(str(cond).replace("${{", "").replace("}}", ""), base, status_for_if)):
            rec["status"] = "skipped"
            rec["why"] = ("a job it needs did not succeed: " + ", ".join(upstream_bad)) if upstream_bad else f"`if: {cond}` is false"
            results[jid] = "skipped"
            run.log.append(f"[{jid}] skipped ({rec['why']})")
            continue
        ctx.job = jid
        env_decl = job.get("environment")
        ctx.environment = str(env_decl.get("name", "") if isinstance(env_decl, dict) else (env_decl or ""))
        ctx.perms = effective_permissions(wf, job, fork_pr)
        ctx.checkout = {}
        job_env = {**(wf.get("env") or {}), **(job.get("env") or {})}
        failed = False
        run.log.append(f"[{jid}] started on {job.get('runs-on')}")
        for idx, st in enumerate(job["steps"], 1):
            name = st.get("name") or st.get("uses") or (str(st.get("run")).strip().splitlines() or ["run"])[0][:60]
            base["env"] = {**{k: str(v) for k, v in job_env.items()}, **{k: str(v) for k, v in (st.get("env") or {}).items()}}
            base["secrets"] = {}
            cond = st.get("if")
            if failed and not (cond and ("always()" in str(cond) or "failure()" in str(cond))):
                rec["steps"].append(StepRec(name, "skipped"))
                continue
            if cond is not None and not eval_expr(str(cond).replace("${{", "").replace("}}", ""), base, "failure" if failed else "success"):
                rec["steps"].append(StepRec(name, "skipped", [f"skipped: if: {cond}"]))
                continue
            ctx.step_log = []
            ctx.env = {}
            env_expanded = {}
            secret_refs: list[str] = []
            for k, v in {**{k: v for k, v in job_env.items()}, **(st.get("env") or {})}.items():
                for m in re.finditer(r"secrets\.(\w+)", str(v)):
                    secret_refs.append(m.group(1))
                env_expanded[k] = expand(str(v), {**base, "steps": _steps_view(ctx, jid), "secrets": {n: ("***" if secrets_ok else "") for n in re.findall(r"secrets\.(\w+)", str(v))}})
            for w in (st.get("with") or {}).values():
                secret_refs += re.findall(r"secrets\.(\w+)", str(w))
            if secret_refs and secrets_ok:
                run.exposed_secret_steps.append((jid, name, sorted(set(secret_refs)), "uses" in st))
            untrusted_hits: list[str] = []
            if "run" in st:
                body = expand(st["run"], {**base, "steps": _steps_view(ctx, jid), "secrets": {}}, record=lambda e: untrusted_hits.extend(UNTRUSTED.findall(e) and [e] or []))
                if untrusted_hits:
                    run.injections.append({"job": jid, "step": name, "expr": untrusted_hits[0], "secrets_in_scope": bool(secret_refs) and secrets_ok})
                    ctx.step_log.append(f"warning: untrusted input `{untrusted_hits[0]}` is interpolated into the shell script before it runs")
                if ctx.checkout.get("untrusted") and event["name"] == "pull_request_target":
                    run.secrets_to_untrusted.append({"job": jid, "step": name, "what": "code from the pull request head runs with the base repository's secrets and a write token"})
                rc = run_script(ctx, body, {**env_expanded})
            else:
                uses = str(st["uses"])
                key = uses.split("@")[0]
                fn = ACTIONS.get(key)
                if fn is None:
                    rc = 1
                    ctx.step_log.append(f"Error: Unable to resolve action `{uses}`, repository or version not found")
                elif "@" not in uses:
                    rc = 1
                    ctx.step_log.append(f"Error: `{uses}` has no version: write owner/repo@ref")
                else:
                    withs = {k: expand(str(v), {**base, "steps": _steps_view(ctx, jid)}) for k, v in (st.get("with") or {}).items()}
                    rc = fn(ctx, uses, withs, st)
            sid = st.get("id")
            if sid:
                base["steps"][sid] = {"outputs": ctx.outputs.get(f"{jid}/{sid}", {})}
            last = ctx.outputs.pop(jid + "/_last", None)
            if sid and last:
                ctx.outputs.setdefault(f"{jid}/{sid}", {}).update(last)
            cont = bool(st.get("continue-on-error"))
            ok = rc == 0
            srec = StepRec(name, "success" if ok else "failure", list(ctx.step_log))
            rec["steps"].append(srec)
            run.log.append(f"[{jid}] step {idx} {name}: {'ok' if ok else 'FAILED (exit ' + str(rc) + ')' + (' - continue-on-error' if cont else '')}")
            run.log.extend("      " + ln for ln in srec.log[:12])
            if not ok and not cont:
                failed = True
        rec["status"] = "failure" if failed else "success"
        results[jid] = rec["status"]
        if not failed:
            job_outputs[jid] = {k: expand(str(v), {**base, "steps": _steps_view(ctx, jid)}) for k, v in (job.get("outputs") or {}).items()}
        run.log.append(f"[{jid}] {rec['status']}")
    return run


def _steps_view(ctx: Ctx, jid: str) -> dict:
    return {k.split("/", 1)[1]: {"outputs": v} for k, v in ctx.outputs.items() if k.startswith(jid + "/") and not k.endswith("/_last")}


def ns(**kw):
    return SimpleNamespace(**kw)
