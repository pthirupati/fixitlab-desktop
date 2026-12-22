"""Workflow runs of the graded CI/CD labs: validation, triggers and filters, planning (matrix, reusable workflows), execution.

`cicd_actions` holds the expression language, the shell commands and the `uses:` actions; this module decides *which* runs a
push, pull request, tag or manual dispatch creates and what each job does: `on:` filters (branches, tags, paths), concurrency
groups, runner labels, environment protection, matrix legs with fail-fast, called (reusable) workflows, artifacts and
approvals. Nothing is stored as "green" or "red": a run's conclusion is derived from its jobs, a job's from its steps, a step's
from the exit code of what it ran.

Import rule: only `cicd_actions` imports this module (at its end and lazily); everything else uses `actions.trigger` etc.
"""

from __future__ import annotations

import copy
import itertools
import json
import re

from . import cicd_actions as A
from . import cicd_kube as kube
from . import cicd_repo as repo

PERM_KEYS = ("actions", "contents", "id-token", "packages", "pull-requests", "issues", "deployments", "checks", "statuses")
PERM_VALUES = ("read", "write", "none")
KNOWN_EVENTS = {
    "push", "pull_request", "pull_request_target", "workflow_dispatch", "workflow_call", "schedule", "release", "workflow_run",
    "repository_dispatch", "issues", "issue_comment", "create", "delete", "deployment", "deployment_status", "fork", "watch",
    "check_run", "check_suite", "page_build", "public", "status", "label", "milestone", "discussion", "discussion_comment",
    "merge_group", "registry_package", "branch_protection_rule", "pull_request_review", "pull_request_review_comment",
}
HOSTED = {"ubuntu-latest", "ubuntu-24.04", "ubuntu-22.04", "ubuntu-slim", "windows-latest", "windows-2022", "windows-2025",
          "macos-latest", "macos-15", "macos-14", "macos-13"}


def effective_permissions(state: dict, wf: dict, job: dict) -> dict[str, str]:
    block = job.get("permissions", wf.get("permissions"))
    if block is None:
        mode = state["settings"].get("workflow_permissions", "read")
        base = {k: "none" for k in PERM_KEYS}
        if mode == "write":
            base.update({k: "write" for k in PERM_KEYS if k != "id-token"})
        else:
            base.update({"contents": "read", "packages": "read"})
        return base
    if isinstance(block, str):
        return {k: ("write" if block == "write-all" else "read" if block == "read-all" else "none") for k in PERM_KEYS}
    out = {k: "none" for k in PERM_KEYS}
    for k, v in (block or {}).items():
        out[str(k)] = str(v)
    return out


# ── validation ──────────────────────────────────────────────────────────────────────────

def _line_of(text: str, pattern: str) -> int:
    m = re.search(pattern, text, re.M)
    return text[:m.start()].count("\n") + 1 if m else 1


def _invalid(path: str, text: str, pattern: str, msg: str, col: int = 5) -> str:
    n = _line_of(text, pattern)
    return f"Invalid workflow file: {path}#L{n}: The workflow is not valid. {path} (Line: {n}, Col: {col}): {msg}"


def parse_workflow(files: dict[str, str], path: str) -> tuple[dict | None, str]:
    text = files.get(path, "")
    wf, err = repo.parse(text)
    if err:
        return None, f"Invalid workflow file: {path}: YAML syntax error ({err})"
    if not isinstance(wf, dict) or not isinstance(wf.get("jobs"), dict) or not wf["jobs"]:
        return None, f"Invalid workflow file: {path}: a workflow must define at least one job under `jobs:`"
    if "on" not in wf:
        return None, f"Invalid workflow file: {path}: the `on:` key is required"
    for ev in triggers(wf):
        if ev not in KNOWN_EVENTS:
            return None, _invalid(path, text, rf"^\s*{re.escape(ev)}\s*:|\[.*{re.escape(ev)}", f"Unexpected value '{ev}'")
    perm = wf.get("permissions")
    for scope_name, block in [("workflow", perm)] + [(f"job {j}", (jb or {}).get("permissions")) for j, jb in wf["jobs"].items() if isinstance(jb, dict)]:
        if isinstance(block, dict):
            for k, v in block.items():
                if str(k) not in PERM_KEYS and str(k) not in ("attestations", "models", "pages", "repository-projects", "security-events", "discussions"):
                    return None, _invalid(path, text, rf"^\s*{re.escape(str(k))}\s*:", f"Unexpected value '{k}'")
                if str(v) not in PERM_VALUES:
                    return None, _invalid(path, text, rf"^\s*{re.escape(str(k))}\s*:", f"Unexpected value '{v}'")
    for jid, job in wf["jobs"].items():
        if not isinstance(job, dict):
            return None, f"Invalid workflow file: {path}: job '{jid}' must be a mapping"
        if "uses" in job and "steps" not in job:
            u = str(job["uses"])
            if not (u.startswith("./") or "@" in u):
                return None, _invalid(path, text, rf"^\s*uses:\s*{re.escape(u)}", f"Expected format {{org}}/{{repo}}[/path]@ref. Actual '{u}'", 7)
            continue
        if "steps" not in job:
            return None, f"Invalid workflow file: {path}: job '{jid}' has no `steps`"
        if "runs-on" not in job:
            return None, _invalid(path, text, rf"^\s*{re.escape(str(jid))}\s*:", "Required property is missing: runs-on")
        if not isinstance(job["steps"], list) or any(not isinstance(s, dict) or not ("run" in s or "uses" in s) for s in job["steps"]):
            return None, f"Invalid workflow file: {path}: every step of job '{jid}' needs `run` or `uses`"
        for s in job["steps"]:
            if "run" in s and "uses" in s:
                return None, _invalid(path, text, rf"^\s*(-\s*)?uses:\s*{re.escape(str(s['uses']))}", "A step cannot have both the `uses` and `run` keys", 9)
            u = s.get("uses")
            if u is not None:
                u = str(u)
                if not (u.startswith("./") or u.startswith("docker://") or "@" in u):
                    return None, _invalid(path, text, rf"^\s*(-\s*)?uses:\s*{re.escape(u)}", f"Expected format {{org}}/{{repo}}[/path]@ref. Actual '{u}'", 15)
        strat = job.get("strategy")
        if strat is not None and not isinstance(strat, dict):
            return None, _invalid(path, text, rf"^\s*strategy\s*:", "Unexpected value for strategy")
        if isinstance(strat, dict) and "matrix" in strat and not isinstance(strat["matrix"], (dict, str)):
            return None, _invalid(path, text, rf"^\s*matrix\s*:", "Matrix must be a mapping of lists", 7)
    return wf, ""


def triggers(wf: dict) -> dict[str, dict]:
    on = wf.get("on")
    if isinstance(on, str):
        return {on: {}}
    if isinstance(on, list):
        return {str(e): {} for e in on}
    return {str(k): (v if isinstance(v, dict) else {}) for k, v in (on or {}).items()}


def workflow_paths(files: dict[str, str]) -> list[str]:
    return sorted(p for p in files if p.startswith(A.WORKFLOW_DIR) and p.endswith((".yml", ".yaml")))


# ── event filters (branches, tags, paths) ───────────────────────────────────────────────

def gh_glob(pattern: str) -> re.Pattern:
    """GitHub filter pattern -> regex: `*` stays in a path segment, `**` crosses `/`, `?` is zero or one of the preceding
    character, `+` is one or more of the preceding character, `[...]` is a character class."""
    atoms: list[str] = []
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if c == "*" and pattern[i:i + 2] == "**":
            atoms.append(".*")
            i += 2
            continue
        if c == "*":
            atoms.append("[^/]*")
        elif c in "?+" and atoms:
            atoms[-1] = atoms[-1] + c
        elif c == "[":
            j = pattern.find("]", i + 1)
            if j > 0:
                atoms.append(pattern[i:j + 1])
                i = j + 1
                continue
            atoms.append(re.escape(c))
        elif c == "\\" and i + 1 < len(pattern):
            atoms.append(re.escape(pattern[i + 1]))
            i += 2
            continue
        else:
            atoms.append(re.escape(c))
        i += 1
    try:
        return re.compile("".join(atoms))
    except re.error:
        return re.compile(re.escape(pattern))


def _listed(value) -> list[str]:
    if value is None:
        return []
    return [str(value)] if isinstance(value, str) else [str(x) for x in value]


def _filter_match(patterns, text: str) -> bool:
    """Ordered patterns where `!pattern` un-matches what an earlier pattern matched."""
    matched = False
    for p in _listed(patterns):
        if p.startswith("!"):
            if gh_glob(p[1:]).fullmatch(text):
                matched = False
        elif gh_glob(p).fullmatch(text):
            matched = True
    return matched


def event_matches(cfg: dict, event: str, ref: str, ref_type: str, changed: list[str] | None, base: str | None = None) -> tuple[bool, str]:
    """Does a workflow whose `on.<event>` is `cfg` start for this push/PR? Returns (matches, why not)."""
    if event == "push":
        has_b, has_t = "branches" in cfg or "branches-ignore" in cfg, "tags" in cfg or "tags-ignore" in cfg
        if ref_type == "tag":
            if has_b and not has_t:
                return False, "the workflow only runs for branch pushes"
            if "tags" in cfg and not _filter_match(cfg["tags"], ref):
                return False, f"tag {ref} does not match `tags`"
            if "tags-ignore" in cfg and _filter_match(cfg["tags-ignore"], ref):
                return False, f"tag {ref} matches `tags-ignore`"
            return True, ""
        if has_t and not has_b:
            return False, "the workflow only runs for tag pushes"
        target = ref
    elif event in ("pull_request", "pull_request_target"):
        target = base or ref
    else:
        return True, ""
    if "branches" in cfg and not _filter_match(cfg["branches"], target):
        return False, f"branch {target} does not match `branches`"
    if "branches-ignore" in cfg and _filter_match(cfg["branches-ignore"], target):
        return False, f"branch {target} matches `branches-ignore`"
    if changed is not None and not (event == "push" and ref_type == "tag"):
        if "paths" in cfg:
            hit = any(_filter_match(cfg["paths"], f) for f in changed)
            if not hit:
                return False, "no changed file matches `paths`"
        elif "paths-ignore" in cfg and changed and all(_filter_match(cfg["paths-ignore"], f) for f in changed):
            return False, "every changed file matches `paths-ignore`"
    return True, ""


def workflow_runs_on(files: dict[str, str], path: str, event: str, ref: str, changed: list[str], *, ref_type: str = "branch", base: str | None = None) -> bool:
    """Pure helper for graders: would this workflow file start for such an event?"""
    wf, _err = parse_workflow(files, path)
    if wf is None:
        return False
    trg = triggers(wf)
    return event in trg and event_matches(trg[event], event, ref, ref_type, changed, base)[0]


# ── runs ────────────────────────────────────────────────────────────────────────────────

def _commit_changed(state: dict, sha: str) -> list[str]:
    c = state["repo"]["commits"].get(sha)
    return list(c["changed"]) if c else []


def _event_payload(state: dict, event: str, ref: str, sha: str, ref_type: str, actor: str, inputs: dict | None, base: str | None) -> dict:
    c = state["repo"]["commits"].get(sha, {})
    payload: dict = {"repository": {"name": state["repo"]["name"].split("/")[-1], "full_name": state["repo"]["name"], "default_branch": state["repo"]["default_branch"]},
                     "sender": {"login": actor}}
    if event == "push":
        payload.update(ref=("refs/tags/" if ref_type == "tag" else "refs/heads/") + ref, head_commit={"id": sha, "message": c.get("message", ""), "author": {"name": c.get("author", "")}})
    elif event in ("pull_request", "pull_request_target"):
        pr = next((p for p in state.get("prs", []) if p["head"] == ref and p["state"] == "open"), None)
        payload["pull_request"] = {"number": pr["number"] if pr else 0, "title": pr["title"] if pr else "", "head": {"ref": ref, "sha": sha, "repo": {"fork": False}},
                                   "base": {"ref": base or state["repo"]["default_branch"]}}
        payload["number"] = pr["number"] if pr else 0
    elif event == "workflow_dispatch":
        payload["inputs"] = dict(inputs or {})
    return payload


def trigger(state: dict, event: str, ref: str, sha: str, actor: str = "lab-user", *, only: str | None = None, inputs: dict | None = None,
            ref_type: str = "branch", changed: list[str] | None = None, base: str | None = None) -> list[dict]:
    """Start every workflow whose `on:` matches the event. Returns the new runs (newest first in state['runs'])."""
    files = repo.files_at(state["repo"], sha)
    if changed is None and event == "push":
        changed = _commit_changed(state, sha)
    if event in ("pull_request", "pull_request_target") and base is None:
        pr = next((p for p in state.get("prs", []) if p["head"] == ref and p["state"] == "open"), None)
        if not pr:
            base = state["repo"]["default_branch"]
        if pr:
            base = pr["base"]
            if changed is None:
                before, after = repo.files_at(state["repo"], pr["base_sha"]), files
                changed = sorted(f for f in set(before) | set(after) if before.get(f) != after.get(f))
    out = []
    for path in workflow_paths(files):
        if only and path != only:
            continue
        wf, err = parse_workflow(files, path)
        if wf is None:
            if event == "push" and not only:
                out.append(_record_invalid(state, path, sha, ref, event, actor, err, ref_type))
            continue
        trg = triggers(wf)
        if event not in trg:
            continue
        if event != "workflow_dispatch" and not event_matches(trg[event], event, ref, ref_type, changed, base)[0]:
            continue
        run = _new_run(state, path, wf, sha, ref, event, actor, ref_type=ref_type, inputs=inputs, base=base)
        _concurrency_gate(state, run, wf)
        if run["status"] != "pending":
            execute(state, run)
        out.append(run)
    return out


def _new_run(state: dict, path: str, wf: dict, sha: str, ref: str, event: str, actor: str, *, attempt: int = 1, number: int | None = None,
             ref_type: str = "branch", inputs: dict | None = None, base: str | None = None, payload: dict | None = None) -> dict:
    state["run_seq"] = int(state.get("run_seq", 100)) + 1
    state["clock"] = int(state.get("clock", 0)) + 37
    n = number or sum(1 for r in state["runs"] if r["path"] == path) + 1 + int(state.get("run_base", {}).get(path, 0))
    run = {"id": state["run_seq"], "number": n, "attempt": attempt, "workflow": str(wf.get("name") or path.rsplit("/", 1)[-1]), "path": path,
           "sha": sha, "branch": ref, "ref_type": ref_type, "event": event, "actor": actor, "status": "queued", "conclusion": None, "jobs": [],
           "invalid": "", "logs_deleted": False, "approvals": [], "created": A.iso(state["clock"]),
           "message": state["repo"]["commits"][sha]["message"], "inputs": dict(inputs or {}), "base": base,
           "payload": payload or _event_payload(state, event, ref, sha, ref_type, actor, inputs, base)}
    state["runs"].insert(0, run)
    return run


def _record_invalid(state: dict, path: str, sha: str, ref: str, event: str, actor: str, err: str, ref_type: str = "branch") -> dict:
    run = _new_run(state, path, {"name": path.rsplit("/", 1)[-1]}, sha, ref, event, actor, ref_type=ref_type)
    run.update(status="completed", conclusion="startup_failure", invalid=err)
    return run


# ── concurrency ─────────────────────────────────────────────────────────────────────────

def _workflow_ctx(state: dict, run: dict, wf: dict, files: dict) -> A.Ctx:
    ctx = A.Ctx(state, run, wf, "", {}, files, run["sha"], run["branch"], run["event"])
    ctx.ref_type = run.get("ref_type", "branch")
    ctx.inputs = dict(run.get("inputs") or {})
    ctx.env = {}
    return ctx


def _concurrency_of(state: dict, run: dict, wf: dict) -> tuple[str, bool]:
    conc = wf.get("concurrency")
    if conc is None:
        return "", False
    files = repo.files_at(state["repo"], run["sha"])
    ctx = _workflow_ctx(state, run, wf, files)
    try:
        if isinstance(conc, str):
            return A.interpolate(ctx, conc), False
        cancel = conc.get("cancel-in-progress", False)
        cancel = A.cond(ctx, cancel, {"ok": True}) if isinstance(cancel, str) else bool(cancel)
        return A.interpolate(ctx, conc.get("group", "")), cancel
    except A.ExprError:
        return "", False


def _occupies(run: dict) -> bool:
    return run["status"] in ("waiting", "queued", "in_progress") and bool(run.get("concurrency"))


def _cancel(run: dict, why: str) -> None:
    for j in run["jobs"]:
        if j["status"] != "completed":
            j.update(status="completed", conclusion="cancelled", waiting_for=None)
    run.update(status="completed", conclusion="cancelled", cancelled_by=why)


def cancel_run(state: dict, run: dict, who: str) -> None:
    """The Cancel workflow button: stops a run that is waiting, queued or pending."""
    _cancel(run, who)
    _start_pending(state)


def _concurrency_gate(state: dict, run: dict, wf: dict) -> None:
    group, cancel = _concurrency_of(state, run, wf)
    if not group:
        return
    run["concurrency"] = group
    run["cancel_in_progress"] = cancel
    rivals = [r for r in state["runs"] if r is not run and r.get("concurrency") == group and r["status"] in ("waiting", "queued", "pending")]
    if cancel:
        for r in rivals:
            _cancel(r, f"run #{run['number']}")
        return
    # without cancel-in-progress: one run may be active and one pending; a newer pending run replaces the older pending one
    for r in rivals:
        if r["status"] == "pending":
            _cancel(r, f"run #{run['number']}")
    if any(r["status"] in ("waiting", "queued") for r in rivals):
        run["status"] = "pending"


def _start_pending(state: dict) -> None:
    for run in sorted((r for r in state["runs"] if r["status"] == "pending"), key=lambda r: r["id"]):
        group = run.get("concurrency")
        if any(r is not run and r.get("concurrency") == group and r["status"] in ("waiting", "queued") for r in state["runs"]):
            continue
        run["status"] = "queued"
        execute(state, run)


# ── execution ───────────────────────────────────────────────────────────────────────────

def execute(state: dict, run: dict) -> None:
    """Run (or resume after an approval) every job that can run, then record which tokens its logs exposed."""
    _execute(state, run)
    A_scan = getattr(A, "_scan_exposure")
    A_scan(state, run)
    if run["status"] in ("completed",):
        _start_pending(state)


def _needs(job: dict) -> list[str]:
    n = job.get("needs") or []
    return [n] if isinstance(n, str) else [str(x) for x in n]


def _env_name(job: dict) -> str:
    e = job.get("environment")
    return str(e.get("name") if isinstance(e, dict) else e or "")


def _topo(jobs: dict) -> tuple[list[str], str]:
    order, seen, temp = [], set(), set()

    def visit(j: str) -> str:
        if j in seen:
            return ""
        if j in temp:
            return f"The workflow is not valid. Job '{j}' is part of a dependency cycle"
        temp.add(j)
        for n in _needs(jobs[j]):
            if n not in jobs:
                return f"The workflow is not valid. Job '{j}' depends on unknown job '{n}'"
            err = visit(n)
            if err:
                return err
        temp.discard(j)
        seen.add(j)
        order.append(j)
        return ""

    for j in jobs:
        err = visit(j)
        if err:
            return [], err
    return order, ""


def _visible_secrets(state: dict, env: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for s in state["settings"]["secrets"]:
        if s["scope"] == "repository" or (env and s["scope"] == f"environment:{env}"):
            out[s["name"]] = s["value"]
    return out


def _plan(state: dict, run: dict, wf: dict, files: dict) -> tuple[dict, str]:
    """Flatten called workflows into the job graph. Inner jobs are named `caller / inner`."""
    jobs: dict[str, dict] = {}
    callers: dict[str, list[str]] = {}
    for jid, job in wf["jobs"].items():
        if "uses" in job and "steps" not in job:
            inner, err = _expand_call(state, run, wf, files, jid, job)
            if err:
                return {}, err
            jobs.update(inner)
            callers[jid] = list(inner)
        else:
            jobs[jid] = job
    if callers:
        for jid, job in jobs.items():
            needs = []
            for n in _needs(job):
                needs += callers.get(n, [n])
            jobs[jid] = {**job, "needs": needs}
    return jobs, ""


def _expand_call(state: dict, run: dict, wf: dict, files: dict, jid: str, job: dict) -> tuple[dict, str]:
    path = run["path"]
    text = files.get(path, "")
    target = str(job["uses"])
    if not target.startswith("./"):
        return {}, f"Invalid workflow file: {path}: the workflow {target} is a remote reusable workflow, which is not available in this lab"
    tpath = target[2:]
    called, err = parse_workflow(files, tpath)
    if called is None:
        n = _line_of(text, rf"^\s*uses:\s*{re.escape(target)}")
        why = "workflow was not found" if tpath not in files else err
        return {}, f"Invalid workflow file: {path}#L{n}: error parsing called workflow \"{path}\" -> \"{target}\": {why}"
    wc = (triggers(called).get("workflow_call"))
    if wc is None:
        n = _line_of(text, rf"^\s*uses:\s*{re.escape(target)}")
        return {}, f"Invalid workflow file: {path}#L{n}: error parsing called workflow \"{path}\" -> \"{target}\": workflow is not reusable as it is missing a `on.workflow_call` trigger"
    ctx = _workflow_ctx(state, run, wf, files)
    ctx.secrets = _visible_secrets(state, _env_name(job))
    ctx.secrets.setdefault("GITHUB_TOKEN", "ghs_labtoken0123456789abcdef")
    n = _line_of(text, rf"^\s*{re.escape(jid)}\s*:")
    given = {k: A.interpolate(ctx, v) for k, v in (job.get("with") or {}).items()}
    declared = wc.get("inputs") or {}
    for k in given:
        if k not in declared:
            return {}, f"Invalid workflow file: {path}#L{n}: The workflow is not valid. {path} (Line: {n}, Col: 11): Invalid input, {k} is not defined in the referenced workflow."
    inputs: dict = {}
    for k, spec in declared.items():
        spec = spec or {}
        if k in given:
            val = given[k]
        elif "default" in spec:
            val = A.interpolate(ctx, spec["default"]) if isinstance(spec["default"], str) else spec["default"]
        elif spec.get("required"):
            return {}, f"Invalid workflow file: {path}#L{n}: The workflow is not valid. {path} (Line: {n}, Col: 11): Input {k} is required, but not provided while calling."
        else:
            val = ""
        inputs[k] = val
    sec_decl = wc.get("secrets") or {}
    passed: dict[str, str] = {}
    sec = job.get("secrets")
    if sec == "inherit":
        passed = {k: v for k, v in ctx.secrets.items() if k != "GITHUB_TOKEN"}
    else:
        for k, v in (sec or {}).items():
            if k not in sec_decl:
                return {}, f"Invalid workflow file: {path}#L{n}: The workflow is not valid. {path} (Line: {n}, Col: 11): Invalid secret, {k} is not defined in the referenced workflow."
            passed[k] = A.interpolate(ctx, v)
    if sec != "inherit":
        for k, spec in sec_decl.items():
            if (spec or {}).get("required") and k not in passed:
                return {}, f"Invalid workflow file: {path}#L{n}: The workflow is not valid. {path} (Line: {n}, Col: 11): Secret {k} is required, but not provided while calling."
    inner: dict[str, dict] = {}
    cap = job.get("permissions")
    for iid, ij in called["jobs"].items():
        if "steps" not in ij:
            return {}, f"Invalid workflow file: {path}#L{n}: nested reusable workflows are not supported by this lab ({tpath}: job {iid})"
        pre = f"{jid} / {iid}"
        ij = copy.deepcopy(ij)
        ij["needs"] = [f"{jid} / {x}" for x in _needs(ij)] + _needs(job)
        ij["_call"] = {"caller": jid, "inputs": inputs, "secrets": passed, "perm": cap if cap is not None else wf.get("permissions"),
                       "env": called.get("env") or {}, "wf": called, "path": tpath, "prefix": f"{jid} / "}
        if ij.get("name"):
            ij["name"] = ij["name"]
        inner[pre] = ij
    return inner, ""


def _matrix_legs(ctx: A.Ctx, job: dict) -> tuple[list[dict], str]:
    strat = job.get("strategy")
    if not isinstance(strat, dict) or "matrix" not in strat:
        return [{}], ""
    m = strat["matrix"]
    if isinstance(m, str):
        try:
            val = A.interpolate(ctx, m)
            m = json.loads(val)
        except (A.ExprError, ValueError):
            return [], "Error when evaluating 'strategy' for job. The matrix must be a mapping or a JSON object"
    if not isinstance(m, dict):
        return [], "The matrix must be a mapping"
    include = m.get("include") or []
    exclude = m.get("exclude") or []
    dims = {k: (v if isinstance(v, list) else [v]) for k, v in m.items() if k not in ("include", "exclude")}
    combos = [dict(zip(dims, vals)) for vals in itertools.product(*dims.values())] if dims else []
    combos = [c for c in combos if not any(all(str(c.get(k)) == str(v) for k, v in ex.items()) for ex in exclude)]
    extra: list[dict] = []
    for inc in include:
        merged = False
        for c in combos:
            if all(str(c.get(k)) == str(v) for k, v in inc.items() if k in dims):
                for k, v in inc.items():
                    if k not in dims:
                        c.setdefault(k, v)
                merged = True
        if not merged:
            extra.append(dict(inc))
    legs = combos + extra
    if not legs:
        return [], "Matrix vector does not contain any values"
    if len(legs) > 256:
        return [], "Matrix vector exceeds the limit of 256 jobs"
    return legs, ""


def _leg_id(jid: str, job: dict, leg: dict, ctx: A.Ctx) -> tuple[str, str]:
    """(record id, display name) of one matrix leg; GitHub names it `<name or id> (<values>)`."""
    base = str(job.get("name") or jid)
    if not leg:
        try:
            name = A.interpolate(ctx, base) if "${{" in base else base
        except A.ExprError:
            name = base
        return jid, name
    if job.get("name") and "${{" in str(job["name"]):
        try:
            name = A.interpolate(ctx, job["name"])
        except A.ExprError:
            name = base
        return name, name
    vals = ", ".join(("true" if v is True else "false" if v is False else str(v)) if not isinstance(v, (dict, list)) else json.dumps(v) for v in leg.values())
    name = f"{base} ({vals})"
    return name, name


def _runner(state: dict, labels: list[str]) -> tuple[str, str]:
    """('hosted'|'self-hosted', name) or ('', why not)."""
    low = [x.lower() for x in labels]
    if "self-hosted" in low:
        for r in state["settings"].get("runners", []):
            if r.get("status") == "online" and all(l in [x.lower() for x in r["labels"]] for l in low):
                return "self-hosted", r["name"]
        offline = [r["name"] for r in state["settings"].get("runners", []) if all(l in [x.lower() for x in r["labels"]] for l in low)]
        return "", (f"all runners matching these labels are offline ({', '.join(offline)})" if offline else "no runner matches all of the requested labels")
    if len(labels) == 1 and labels[0] in HOSTED:
        return "hosted", labels[0]
    return "", f"{labels[0] if labels else '(none)'} is not a GitHub-hosted runner label"


def _runs_on(ctx: A.Ctx, job: dict) -> list[str]:
    v = job.get("runs-on")
    if isinstance(v, dict):
        v = v.get("labels") or v.get("group")
    items = v if isinstance(v, list) else [v]
    out = []
    for x in items:
        out.append(A.interpolate(ctx, x).strip())
    return [x for x in out if x]


def _default_env(ctx: A.Ctx) -> dict[str, str]:
    st, run = ctx.state, ctx.run
    ref_full = ("refs/tags/" if ctx.ref_type == "tag" else "refs/heads/") + ctx.branch
    env = {"CI": "true", "GITHUB_ACTIONS": "true", "GITHUB_SHA": A.full_sha(ctx.sha), "GITHUB_REF": ref_full, "GITHUB_REF_NAME": ctx.branch,
           "GITHUB_REF_TYPE": ctx.ref_type, "GITHUB_REPOSITORY": st["repo"]["name"], "GITHUB_REPOSITORY_OWNER": st["repo"]["name"].split("/")[0],
           "GITHUB_EVENT_NAME": ctx.event, "GITHUB_ACTOR": run.get("actor", ""), "GITHUB_RUN_ID": str(run["id"]), "GITHUB_RUN_NUMBER": str(run["number"]),
           "GITHUB_RUN_ATTEMPT": str(run.get("attempt", 1)), "GITHUB_WORKFLOW": str(run["workflow"]), "GITHUB_JOB": ctx.job_id,
           "GITHUB_WORKSPACE": "/home/runner/work/app/app", "GITHUB_SERVER_URL": "https://github.com", "RUNNER_OS": "Linux", "RUNNER_ARCH": "X64",
           "RUNNER_TEMP": "/home/runner/work/_temp", "HOME": "/home/runner", "GITHUB_OUTPUT": "/home/runner/work/_temp/_runner_file_commands/set_output",
           "GITHUB_ENV": "/home/runner/work/_temp/_runner_file_commands/set_env", "GITHUB_STEP_SUMMARY": "/home/runner/work/_temp/_runner_file_commands/step_summary",
           "GITHUB_PATH": "/home/runner/work/_temp/_runner_file_commands/add_path"}
    if ctx.event.startswith("pull_request"):
        env["GITHUB_BASE_REF"] = run.get("base") or st["repo"]["default_branch"]
        env["GITHUB_HEAD_REF"] = ctx.branch
    return env


def _execute(state: dict, run: dict) -> None:
    """Idempotent for completed jobs: resumes a run after an approval."""
    files = repo.files_at(state["repo"], run["sha"])
    wf, err = parse_workflow(files, run["path"])
    if wf is None:
        run.update(status="completed", conclusion="startup_failure", invalid=err)
        return
    jobs, err = _plan(state, run, wf, files)
    if err:
        run.update(status="completed", conclusion="startup_failure", invalid=err)
        return
    order, err = _topo(jobs)
    if err:
        run.update(status="completed", conclusion="startup_failure", invalid=err)
        return
    by_id = {j["id"]: j for j in run["jobs"]}
    results: dict[str, str | None] = {}
    outputs: dict[str, dict] = {}
    grouped: dict[str, list[dict]] = {}
    for rec in run["jobs"]:
        grouped.setdefault(rec.get("job", rec["id"]), []).append(rec)
    for jid_, recs_ in grouped.items():
        if all(r["status"] == "completed" for r in recs_) and len(recs_) == recs_[0].get("planned", len(recs_)):
            results[jid_] = _aggregate([r["conclusion"] for r in recs_])
            outputs[jid_] = recs_[-1].get("outputs", {})
    pending_any = False
    for jid in order:
        job = jobs[jid]
        call = job.get("_call")
        needs = _needs(job)
        if results.get(jid) is not None:
            continue
        if any(n not in results or results[n] is None for n in needs):
            pending_any = True
            continue
        base_ctx = A.Ctx(state, run, wf, jid, job, files, run["sha"], run["branch"], run["event"])
        _prep_ctx(base_ctx, run, wf, job, call)
        base_ctx.needs_outputs = _needs_outputs(outputs, needs, call)
        base_ctx.needs_results = {(n[len(call["prefix"]):] if call and n.startswith(call["prefix"]) else n): results[n] for n in needs}
        status = {"ok": all(results[n] == "success" for n in needs)}
        legs, lerr = _matrix_legs(base_ctx, job)
        if lerr:
            rec = _rec(run, by_id, jid, jid, str(job.get("name") or jid), needs, job, {})
            rec.update(status="completed", conclusion="failure", steps=[{"name": "Evaluate strategy", "conclusion": "failure", "lines": [f"Error: {lerr}"]}], planned=1)
            results[jid] = "failure"
            continue
        fail_fast = (job.get("strategy") or {}).get("fail-fast", True) if isinstance(job.get("strategy"), dict) else True
        fail_fast = False if str(fail_fast).lower() == "false" else bool(fail_fast)
        leg_concl: list[str | None] = []
        failed_leg = False
        for leg in legs:
            ctx = A.Ctx(state, run, wf, jid, job, files, run["sha"], run["branch"], run["event"])
            _prep_ctx(ctx, run, wf, job, call)
            ctx.needs_outputs = base_ctx.needs_outputs
            ctx.needs_results = base_ctx.needs_results
            ctx.matrix = leg
            rid, display = _leg_id(jid, job, leg, ctx)
            rec = _rec(run, by_id, rid, jid, display, needs, job, leg)
            rec["planned"] = len(legs)
            for r in run["jobs"]:
                if r.get("job") == jid:
                    r["planned"] = len(legs)
            if rec["status"] == "completed":
                leg_concl.append(rec["conclusion"])
                failed_leg = failed_leg or rec["conclusion"] == "failure"
                continue
            if failed_leg and fail_fast:
                rec.update(status="completed", conclusion="cancelled", steps=[])
                rec["note"] = "Cancelled because another job in the matrix failed (fail-fast)"
                leg_concl.append("cancelled")
                continue
            try:
                run_it = A.cond(ctx, job.get("if"), status) if job.get("if") is not None else status["ok"]
            except A.ExprError as exc:
                rec.update(status="completed", conclusion="failure", steps=[{"name": "Evaluate job condition", "conclusion": "failure", "lines": [f"Error: {exc}"]}])
                leg_concl.append("failure")
                failed_leg = True
                continue
            if not run_it:
                rec.update(status="completed", conclusion="skipped")
                leg_concl.append("skipped")
                continue
            labels = _runs_on_safe(ctx, job)
            runner, rname = _runner(state, labels) if labels else ("", "runs-on is empty")
            rec["runs_on"] = labels
            if not runner:
                rec.update(status="queued", waiting_for=None, note=f"Waiting for a runner to pick up this job... Requested labels: {', '.join(labels) or '(none)'}. {rname}.")
                pending_any = True
                leg_concl.append(None)
                continue
            rec["runner"], rec["runner_kind"] = rname, runner
            envn = rec["environment"]
            if envn:
                envcfg = state["settings"]["environments"].get(envn)
                if envcfg is None:
                    state["settings"]["environments"][envn] = envcfg = {"reviewers": [], "url": ""}
                pol = envcfg.get("branches") or []
                if pol and not _filter_match(pol, run["branch"]) :
                    rec.update(status="completed", conclusion="failure", steps=[{"name": "Set up job", "conclusion": "failure", "lines": [
                        f"##[error]{'Tag' if run.get('ref_type') == 'tag' else 'Branch'} \"{run['branch']}\" is not allowed to deploy to {envn} due to environment protection rules.",
                        f"The deployment was rejected or didn't satisfy other protection rules (allowed: {', '.join(pol)})."]}])
                    leg_concl.append("failure")
                    failed_leg = True
                    continue
                if envcfg.get("reviewers") and envn not in run["approvals"]:
                    rec.update(status="waiting", waiting_for=envn)
                    pending_any = True
                    leg_concl.append(None)
                    continue
            _exec_job(ctx, rec)
            coe = job.get("continue-on-error")
            if coe is not None:
                try:
                    coe = A.cond(ctx, coe, {"ok": True}) if isinstance(coe, str) else bool(coe)
                except A.ExprError:
                    coe = False
            if rec["conclusion"] == "failure" and coe:
                rec["conclusion"] = "success"
                rec["note"] = "The job failed but continue-on-error is set, so the workflow continues"
            elif rec["conclusion"] == "failure":
                failed_leg = True
            leg_concl.append(rec["conclusion"])
            outputs[jid] = rec["outputs"]
        if any(c is None for c in leg_concl):
            continue
        results[jid] = _aggregate(leg_concl)
    recs = run["jobs"]
    if any(r["status"] == "waiting" for r in recs):
        run["status"], run["conclusion"] = "waiting", None
    elif any(r["status"] == "queued" for r in recs):
        run["status"], run["conclusion"] = "queued", None
    elif pending_any and not any(c == "failure" for c in results.values()):
        run["status"], run["conclusion"] = "queued", None
    else:
        concl = [r["conclusion"] for r in recs]
        run["status"] = "completed"
        run["conclusion"] = "failure" if "failure" in concl or any(v == "failure" for v in results.values()) else ("cancelled" if concl and all(c == "cancelled" for c in concl) else "success")


def _aggregate(concls: list[str | None]) -> str:
    if "failure" in concls:
        return "failure"
    if concls and all(c == "skipped" for c in concls):
        return "skipped"
    if "cancelled" in concls:
        return "cancelled"
    return "success"


def _runs_on_safe(ctx: A.Ctx, job: dict) -> list[str]:
    try:
        return _runs_on(ctx, job)
    except A.ExprError:
        return []


def _needs_outputs(outputs: dict, needs: list[str], call: dict | None) -> dict:
    res = {}
    for n in needs:
        key = n[len(call["prefix"]):] if call and n.startswith(call["prefix"]) else n
        res[key] = outputs.get(n, {})
    return res


def _prep_ctx(ctx: A.Ctx, run: dict, wf: dict, job: dict, call: dict | None) -> None:
    ctx.ref_type = run.get("ref_type", "branch")
    ctx.inputs = dict(run.get("inputs") or {})
    if call:
        ctx.inputs = dict(call["inputs"])
        ctx.wf = call["wf"]
        ctx.call = call


_RANK = {"none": 0, "read": 1, "write": 2}


def _call_permissions(state: dict, ctx: A.Ctx, job: dict, call: dict) -> dict[str, str]:
    """A called workflow can lower the permissions its caller grants, never raise them."""
    cap = effective_permissions(state, {"permissions": call["perm"]} if call["perm"] is not None else {}, {})
    own = effective_permissions(state, call["wf"], job)
    return {k: (own.get(k, "none") if _RANK.get(own.get(k, "none"), 0) <= _RANK.get(cap.get(k, "none"), 0) else cap.get(k, "none")) for k in PERM_KEYS}


def _rec(run: dict, by_id: dict, rid: str, jid: str, name: str, needs: list[str], job: dict, leg: dict) -> dict:
    rec = by_id.get(rid)
    if rec is None:
        rec = {"id": rid, "job": jid, "name": name, "status": "queued", "conclusion": None, "steps": [], "needs": needs,
               "environment": _env_name(job), "outputs": {}, "waiting_for": None, "permissions": {}, "matrix": dict(leg), "note": ""}
        run["jobs"].append(rec)
        by_id[rid] = rec
    return rec


def _exec_job(ctx: A.Ctx, rec: dict) -> None:
    state, job, wf = ctx.state, ctx.job, ctx.wf
    ctx.runner_kind = rec.get("runner_kind", "")
    call = getattr(ctx, "call", None)
    ctx.secrets = _visible_secrets(state, rec["environment"])
    if call:
        ctx.secrets = dict(call["secrets"])
    ctx.perms = _call_permissions(state, ctx, job, call) if call else effective_permissions(state, wf, job)
    rec["permissions"] = ctx.perms
    ctx.env = _default_env(ctx)
    for src in (wf.get("env"), job.get("env")):
        for k, v in (src or {}).items():
            ctx.env[str(k)] = A.interpolate(ctx, v)
    defaults = ((job.get("defaults") or {}).get("run") or (wf.get("defaults") or {}).get("run") or {})
    default_dir = defaults.get("working-directory", "")
    default_shell = defaults.get("shell", "")
    steps_out: list[dict] = []
    ok = True
    ctx.secrets.setdefault("GITHUB_TOKEN", "ghs_labtoken0123456789abcdef")
    ctx.emit("Current runner version: '2.321.0'")
    ctx.emit(f"Runner name: '{rec['runner']}' (self-hosted)" if rec.get("runner_kind") == "self-hosted" else "Runner image: ubuntu-24.04")
    ctx.emit("GITHUB_TOKEN Permissions: " + (", ".join(f"{k}: {v}" for k, v in ctx.perms.items() if v != "none") or "none"))
    steps_out.append({"name": "Set up job", "conclusion": "success", "lines": list(ctx.lines)})
    rec["steps"] = steps_out
    image = (job.get("container") or {}).get("image") if isinstance(job.get("container"), dict) else job.get("container")
    if image:
        prof, perr = kube.image_profile(state, A.interpolate(ctx, image))
        steps_out.append({"name": "Initialize containers", "conclusion": "success" if prof else "failure",
                          "lines": [f"docker pull {image}"] + ([] if prof else [f"Error response from daemon: {perr}"])})
        if not prof:
            rec.update(status="completed", conclusion="failure")
            return
    for step in job["steps"]:
        name = A.interpolate(ctx, step.get("name") or step.get("uses") or str(step.get("run", "")).strip().split("\n")[0])[:100]
        ctx.lines = []
        sid = step.get("id") or ""
        if sid:
            ctx.step_state.setdefault(sid, {"outputs": {}})
        ctx.env["__STEP_ID__"] = sid
        ctx.job_ok = ok
        status = {"ok": ok}
        try:
            if not A.cond(ctx, step.get("if"), status):
                steps_out.append({"name": name, "conclusion": "skipped", "lines": []})
                continue
            for k, v in (step.get("env") or {}).items():
                ctx.env[str(k)] = A.interpolate(ctx, v)
            wd = A.interpolate(ctx, step.get("working-directory") or default_dir) if "run" in step else ""
            ctx.cwd = repo.norm_path("", wd) if wd else ""
            ctx.pipefail = str(step.get("shell") or default_shell).startswith("bash")
            if ctx.cwd and not repo.exists_dir(ctx.files, ctx.cwd):
                ctx.emit(f"##[error]An error occurred trying to start process '/usr/bin/bash' with working directory "
                         f"'/home/runner/work/app/app/{ctx.cwd}'. No such file or directory")
                rc = 1
            elif "uses" in step:
                rc = A._uses(ctx, step)
            else:
                rc = A._run_block(ctx, A.interpolate(ctx, step["run"]))
        except A.ExprError as exc:
            ctx.emit(f"##[error]Unrecognized expression: {exc}")
            rc = 1
        coe = step.get("continue-on-error")
        if isinstance(coe, str):
            try:
                coe = A.cond(ctx, coe, {"ok": True})
            except A.ExprError:
                coe = False
        concl = "success" if rc == 0 else ("success" if coe else "failure")
        if sid:
            ctx.step_state[sid]["outcome"] = "success" if rc == 0 else "failure"
            ctx.step_state[sid]["conclusion"] = concl
        steps_out.append({"name": name, "conclusion": concl, "lines": list(ctx.lines)})
        if concl == "failure":
            ok = False
    if ok:
        post = []
        for save in ctx.cache_saves:
            lock = repo.hash_files(ctx.all_files, "**/package-lock.json")
            entry = {"id": len(state["caches"]) + 1 + int(state.get("cache_seq", 0)), "key": save["key"], "paths": save["paths"],
                     "created": state["clock"], "lock_hash": ctx.node_modules["lock_hash"] if ctx.node_modules else lock,
                     "packages": list(ctx.node_modules["packages"]) if ctx.node_modules else None, "branch": ctx.branch}
            state["cache_seq"] = int(state.get("cache_seq", 0)) + 1
            if not any(c["key"] == save["key"] for c in state["caches"]):
                state["caches"].append(entry)
                post.append(f"Cache saved with key: {save['key']}")
        if post:
            steps_out.append({"name": "Post Run actions/cache", "conclusion": "success", "lines": post})
    rec["outputs"] = {k: v for s in ctx.step_state.values() for k, v in (s.get("outputs") or {}).items() if k != "cache-hit"}
    for k, expr in (job.get("outputs") or {}).items():
        try:
            rec["outputs"][k] = A.interpolate(ctx, expr)
        except A.ExprError:
            rec["outputs"][k] = ""
    rec.update(status="completed", conclusion="success" if ok else "failure")


# ── approvals / re-runs ─────────────────────────────────────────────────────────────────

def approve(state: dict, run_id: int, env: str, who: str) -> tuple[bool, str]:
    run = next((r for r in state["runs"] if r["id"] == run_id), None)
    if run is None:
        return False, "workflow run not found"
    jobs = [j for j in run["jobs"] if j["status"] == "waiting" and j.get("waiting_for") == env]
    if not jobs:
        return False, f"no job is waiting for review of environment '{env}'"
    envcfg = state["settings"]["environments"].get(env, {})
    if run["actor"] == who and len(envcfg.get("reviewers") or []) > 0 and envcfg.get("prevent_self_review"):
        return False, "Required reviewers cannot approve their own deployments (prevent self-review is enabled)"
    run["approvals"].append(env)
    for j in jobs:
        j.update(status="queued", waiting_for=None)
    execute(state, run)
    return True, f"Approved deployment to {env}"


def rerun(state: dict, run_id: int, actor: str) -> tuple[bool, str, dict | None]:
    old = next((r for r in state["runs"] if r["id"] == run_id), None)
    if old is None:
        return False, "workflow run not found", None
    files = repo.files_at(state["repo"], old["sha"])
    wf, _ = parse_workflow(files, old["path"])
    if wf is None:
        return False, old["invalid"] or "workflow file is invalid", None
    run = _new_run(state, old["path"], wf, old["sha"], old["branch"], old["event"], actor, attempt=old.get("attempt", 1) + 1, number=old["number"],
                   ref_type=old.get("ref_type", "branch"), inputs=old.get("inputs"), base=old.get("base"), payload=old.get("payload"))
    _concurrency_gate(state, run, wf)
    if run["status"] != "pending":
        execute(state, run)
    return True, f"Re-ran run #{old['number']} (attempt {run['attempt']})", run


def check_runs_for(state: dict, sha: str, event: str) -> list[dict]:
    """Checks a commit reports: one per job of the newest run per workflow for this sha and event. Name is the job name."""
    seen, out = set(), []
    for r in state["runs"]:
        if r["sha"] != sha or r["event"] != event or r["path"] in seen:
            continue
        seen.add(r["path"])
        if r["invalid"]:
            continue
        for j in r["jobs"]:
            out.append({"name": j["name"], "status": j["status"], "conclusion": j["conclusion"], "run_id": r["id"]})
    return out


def all_text(run: dict) -> str:
    return "\n".join(ln for j in run["jobs"] for s in j["steps"] for ln in s["lines"])
