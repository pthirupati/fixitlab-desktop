"""Glue between the CI/CD engine and the graded labs: actions, learner-facing view and predicate helpers.

Every action is something a person with repository admin rights does in GitHub, the registry console, the cloud console or
`kubectl`: commit a file, re-run a workflow, set a secret, edit branch protection, merge a pull request, roll a deployment
back. None of them clears a fault. The legacy one-click tools (`fix_job`, `set_image`, `approve_job`, `github_rerun_workflow`
that flips a run to success, ...) are refused in a graded lab, because they change the answer instead of the system.
"""

from __future__ import annotations

import copy
import hashlib
import re
from typing import Any, Callable

from . import cicd_actions as actions
from . import cicd_kube as kube
from . import cicd_repo as repo
from . import graded_labs

MAX_FILES = 150
MAX_BYTES = 120_000
PATH_RE = re.compile(r"^[A-Za-z0-9._@/+-]{1,200}$")
SECRET_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,99}$")

LEGACY_REFUSED = {
    "set_image", "add_needs", "set_needs", "approve_job", "approve", "reject_job", "reject", "fix_job", "update_job", "run_pipeline",
    "run", "set_workflow", "gitops_write_digest", "detect_drift", "argo_create_app", "flux_create_kustomization",
    "flux_create_helmrelease", "flux_helm_reconcile", "github_rerun_workflow", "github_create_issue", "github_close_issue",
    "github_create_pr", "github_merge_pr", "github_approve_pr", "upsert_secret", "delete_secret", "upsert_variable", "delete_variable",
    "upsert_environment", "clear_environment_deployment",
}


def pred(fn: Callable) -> Callable[[dict], tuple[bool, str]]:
    """Wrap `fn(P) -> (ok, why)` as a graded_labs predicate over the engine state."""
    def run(state: dict) -> tuple[bool, str]:
        return fn(P(state))
    run.__name__ = getattr(fn, "__name__", "pred")
    return run


class P:
    """Read-only helpers for task predicates. Everything derives from the state; nothing is a flag."""

    def __init__(self, state: dict):
        self.s = state
        self.repo = state["repo"]

    # repository
    def head(self, branch: str = "main") -> str:
        return self.repo["branches"].get(branch, "")

    def files(self, ref: str = "main") -> dict[str, str]:
        return repo.files_at(self.repo, ref)

    def file(self, path: str, ref: str = "main") -> str | None:
        return self.files(ref).get(path)

    def yaml(self, path: str, ref: str = "main"):
        text = self.file(path, ref)
        if text is None:
            return None
        obj, err = repo.parse(text)
        return None if err else obj

    def workflow(self, path: str = ".github/workflows/ci.yml", ref: str = "main") -> dict | None:
        wf, err = actions.parse_workflow(self.files(ref), path)
        return wf

    def log(self, branch: str = "main", n: int = 30) -> list[dict]:
        return repo.log(self.repo, branch, n)

    # runs
    def runs(self, path: str | None = None, branch: str | None = None, event: str | None = None) -> list[dict]:
        return [r for r in self.s["runs"] if (not path or r["path"] == path) and (not branch or r["branch"] == branch)
                and (not event or r["event"] == event)]

    def latest(self, path: str | None = None, branch: str = "main", event: str | None = "push") -> dict | None:
        rs = self.runs(path, branch, event)
        return rs[0] if rs else None

    def job(self, run: dict | None, job_id: str) -> dict | None:
        return next((j for j in (run or {}).get("jobs", []) if j["id"] == job_id), None)

    def run_ok(self, run: dict | None) -> bool:
        return bool(run) and run["status"] == "completed" and run["conclusion"] == "success"

    def current(self, run: dict | None, branch: str = "main") -> bool:
        """The run is for the branch's current head (a green run of an older commit proves nothing)."""
        return bool(run) and run["sha"] == self.head(branch)

    def log_text(self, run: dict | None) -> str:
        return actions.all_text(run) if run else ""

    # settings
    def secrets(self, name: str) -> list[dict]:
        return [x for x in self.s["settings"]["secrets"] if x["name"] == name]

    def secret(self, name: str, scope: str = "repository") -> dict | None:
        return next((x for x in self.s["settings"]["secrets"] if x["name"] == name and x["scope"] == scope), None)

    def protection(self, branch: str = "main") -> dict:
        return self.s["settings"]["branch_protection"].get(branch) or {}

    # cluster
    def obj(self, ns: str, kind: str, name: str) -> dict | None:
        return kube.find(self.s, ns, kind, name)

    def status(self, ns: str, kind: str, name: str) -> dict:
        o = self.obj(ns, kind, name)
        return kube.workload_status(self.s, o) if o else {"health": "Missing", "reason": f"{kind} {ns}/{name} does not exist"}

    def audit(self, action: str) -> list[dict]:
        return [a for a in self.s.get("audit", []) if a["action"] == action]


def audit(state: dict, action: str, **detail) -> None:
    log = state.setdefault("audit", [])
    log.append({"n": len(log) + 1, "action": action, **detail})
    del log[:-200]


# ── pull requests / protection ────────────────────────────────────────────────────────

def pr_status(state: dict, pr: dict) -> dict:
    """Mergeability of a pull request under the base branch's protection, and why not."""
    prot = state["settings"]["branch_protection"].get(pr["base"]) or {}
    head_sha = state["repo"]["branches"].get(pr["head"], "")
    checks = actions.check_runs_for(state, head_sha, "pull_request")
    by_name: dict[str, str] = {}
    for c in checks:
        by_name[c["name"]] = c["conclusion"] or c["status"]
    blockers = []
    for name in prot.get("required_checks") or []:
        st = by_name.get(name)
        if st is None:
            blockers.append(f'Required status check "{name}" is expected: waiting for status to be reported')
        elif st != "success":
            blockers.append(f'Required status check "{name}" is {"failing" if st == "failure" else st}')
    need = int(prot.get("required_reviews") or 0)
    approvals = [r for r in pr.get("reviews", []) if r["state"] == "approved" and r["sha"] == head_sha]
    if need and len(approvals) < need:
        stale = any(r["state"] == "dismissed" for r in pr.get("reviews", []))
        blockers.append(f"{need} approving review{'s' if need > 1 else ''} required by reviewers with write access"
                        + (" (earlier approvals were dismissed when new commits were pushed)" if stale else ""))
    if any(r["state"] == "changes_requested" for r in pr.get("reviews", []) if r["sha"] == head_sha):
        blockers.append("Changes were requested on this pull request")
    return {"mergeable": not blockers and pr["state"] == "open", "blockers": blockers, "checks": checks}


def _author_actor(payload: dict) -> str:
    return "lab-user"


def _merge_changes(state: dict, pr: dict) -> tuple[dict | None, str]:
    r = state["repo"]
    base_files, head_files = repo.files_at(r, pr["base_sha"]), repo.files_at(r, pr["head"])
    main_files = repo.files_at(r, pr["base"])
    changes: dict[str, str | None] = {}
    for path in sorted(set(base_files) | set(head_files)):
        if base_files.get(path) != head_files.get(path):
            if main_files.get(path) != base_files.get(path) and main_files.get(path) != head_files.get(path):
                return None, f"This branch has conflicts that must be resolved: {path}"
            changes[path] = head_files.get(path)
    return changes, ""


# ── actions ────────────────────────────────────────────────────────────────────────────────

def _result(msg: str, **extra) -> dict:
    return {"ok": True, "message": msg, **extra}


def _err(msg: str) -> dict:
    return {"ok": False, "error": msg}


def _commit_and_run(state: dict, branch: str, changes: dict, message: str) -> dict:
    sha = repo.commit(state["repo"], branch, changes, message, "lab-user")
    state["clock"] += 41
    runs = actions.trigger(state, "push", branch, sha, actor="lab-user")
    for pr in state["prs"]:
        if pr["state"] == "open" and pr["head"] == branch:
            runs += actions.trigger(state, "pull_request", branch, sha, actor="lab-user")
            prot = state["settings"]["branch_protection"].get(pr["base"]) or {}
            if prot.get("dismiss_stale_reviews"):
                for rv in pr["reviews"]:
                    if rv["state"] == "approved" and rv["sha"] != sha:
                        rv["state"] = "dismissed"
    tick(state)
    summary = ", ".join(f"{r['workflow']} #{r['number']}: {r['conclusion'] or r['status']}" for r in runs)
    return _result(f"Committed {sha} to {branch}." + (f" {summary}." if summary else ""), sha=sha, runs=[r["id"] for r in runs])


def tick(state: dict) -> None:
    """Let the controllers (Argo CD, Flux) converge after any change. Time is compressed in the lab."""
    if state.get("argo", {}).get("apps") or state.get("flux"):
        from . import cicd_gitops
        cicd_gitops.tick(state)


# ── change control ────────────────────────────────────────────────────────────────

_ROLLBACKS = {"revert_commit", "argo_rollback", "rollout_undo", "helm_rollback"}
_DELETES = {"delete_object", "delete_tag"}


def change_kind(state: dict, action: str, payload: dict) -> str:
    """Which change-controlled activity this action is ("" when it does not touch production)."""
    r = state["repo"]
    main = r["default_branch"]
    if action in _ROLLBACKS:
        return "rollback" if action != "revert_commit" or str(payload.get("branch") or main) == main else ""
    if action in _DELETES:
        return "delete"
    if action in ("save_file", "delete_file"):
        return "deploy" if str(payload.get("branch") or main) == main else ""
    if action == "merge_pr":
        pr = next((p for p in state["prs"] if str(p["number"]) == str(payload.get("number"))), None)
        return "deploy" if pr and pr["base"] == main else ""
    return "deploy" if action in ("approve_deployment", "argo_sync", "edit_live", "run_workflow") else ""


def change_refusal(state: dict, action: str, payload: dict) -> str | None:
    """The change gate of the lab session this state belongs to (scenarios that do not opt in are never refused)."""
    kind = change_kind(state, action, payload)
    if not kind:
        return None
    from apps.itsm.change import blocked
    return blocked(state.get("session_id"), kind)


def handle_action(state: dict, action: str, payload: dict) -> dict | None:
    r = state["repo"]
    if action == "cli":
        from . import cicd_terminal
        return cicd_terminal.run_command(state, str(payload.get("command") or ""))
    refusal = change_refusal(state, action, payload)
    if refusal:
        return _err(refusal)
    if action in ("write_file", "checkout_branch"):
        from . import cicd_terminal
        branch = str(payload.get("branch") or r["default_branch"])
        if branch not in r["branches"]:
            return _err(f"Branch {branch} does not exist")
        if action == "checkout_branch":
            cicd_terminal.state_of(state)["branch"] = branch
            return _result(f"Switched to {branch}")
        content = payload.get("content")
        if content is not None and not isinstance(content, str):
            return _err("File content is missing")
        err = cicd_terminal.write(state, branch, str(payload.get("path") or ""), content)
        return _err(err) if err else _result("Saved to the working copy (not committed yet)")
    if action == "save_file":
        branch, path, content = str(payload.get("branch") or "main"), str(payload.get("path") or ""), payload.get("content")
        if not PATH_RE.match(path) or ".." in path.split("/") or path.startswith("/"):
            return _err("That file path is not allowed")
        if not isinstance(content, str) or len(content) > MAX_BYTES:
            return _err("File content is missing or too large")
        if branch not in r["branches"]:
            return _err(f"Branch {branch} does not exist")
        cur = repo.files_at(r, branch)
        if path not in cur and len(cur) >= MAX_FILES:
            return _err("Too many files in the repository")
        if cur.get(path) == content:
            return _err("Nothing to commit: the file is unchanged")
        msg = str(payload.get("message") or "").strip()[:200] or f"Update {path}"
        from . import cicd_terminal
        cicd_terminal.forget(state, branch, path)
        return _commit_and_run(state, branch, {path: content}, msg)
    if action == "delete_file":
        branch, path = str(payload.get("branch") or "main"), str(payload.get("path") or "")
        if path not in repo.files_at(r, branch):
            return _err("File not found")
        from . import cicd_terminal
        cicd_terminal.forget(state, branch, path)
        return _commit_and_run(state, branch, {path: None}, str(payload.get("message") or f"Delete {path}")[:200])
    if action == "create_branch":
        name, src = str(payload.get("name") or "").strip(), str(payload.get("from") or r["default_branch"])
        if not re.match(r"^[A-Za-z0-9._/-]{1,80}$", name) or name in r["branches"] or src not in r["branches"]:
            return _err("Invalid branch name, or the branch already exists")
        r["branches"][name] = r["branches"][src]
        return _result(f"Created branch {name} from {src}")
    if action == "revert_commit":
        branch, sha = str(payload.get("branch") or "main"), str(payload.get("sha") or "")
        ok, res = repo.revert(r, branch, sha)
        if not ok:
            return _err(res)
        runs = actions.trigger(state, "push", branch, res, actor="lab-user")
        tick(state)
        audit(state, "revert_commit", sha=sha, branch=branch)
        return _result(f"Reverted {sha} as {res}. " + ", ".join(f"{x['workflow']}: {x['conclusion'] or x['status']}" for x in runs))
    if action == "run_workflow":
        branch, path = str(payload.get("branch") or "main"), str(payload.get("path") or "")
        files = repo.files_at(r, branch)
        wf, err = actions.parse_workflow(files, path)
        if wf is None:
            return _err(err or "Workflow not found")
        if "workflow_dispatch" not in actions.triggers(wf):
            return _err("Workflow does not have 'workflow_dispatch' trigger")
        spec = (actions.triggers(wf).get("workflow_dispatch") or {}).get("inputs") or {}
        given = payload.get("inputs") if isinstance(payload.get("inputs"), dict) else {}
        for k in given:
            if k not in spec:
                return _err(f"Unexpected inputs provided: [\"{k}\"]")
        inputs: dict = {}
        for k, sp in spec.items():
            sp = sp or {}
            val = given.get(k)
            if val in (None, ""):
                if "default" in sp:
                    val = sp["default"]
                elif sp.get("required"):
                    return _err(f"Required input '{k}' not provided")
                else:
                    val = ""
            if sp.get("type") == "choice" and val not in (sp.get("options") or []):
                return _err(f"Provided value '{val}' for input '{k}' not in the list of allowed values")
            if sp.get("type") == "boolean":
                val = str(val).lower() in ("true", "1", "yes")
            inputs[k] = val
        runs = actions.trigger(state, "workflow_dispatch", branch, r["branches"][branch], only=path, inputs=inputs, actor="lab-user")
        tick(state)
        return _result("Workflow run started: " + ", ".join(f"#{x['number']} {x['conclusion'] or x['status']}" for x in runs))
    if action == "cancel_run":
        run = next((x for x in state["runs"] if x["id"] == int(payload.get("run_id") or 0)), None)
        if run is None:
            return _err("workflow run not found")
        if run["status"] == "completed":
            return _err("Cannot cancel a workflow run that is completed")
        actions.cancel_run(state, run, "lab-user")
        audit(state, "cancel_run", run_id=run["id"])
        return _result(f"Cancelled run #{run['number']}")
    if action in ("create_tag", "delete_tag"):
        name = str(payload.get("name") or "").strip()
        if not re.match(r"^[A-Za-z0-9._/-]{1,80}$", name) or name.startswith(("/", "-")) or ".." in name:
            return _err(f"'{name}' is not a valid tag name")
        tags = r.setdefault("tags", {})
        if action == "delete_tag":
            if name not in tags:
                return _err(f"tag '{name}' not found")
            del tags[name]
            audit(state, "delete_tag", name=name)
            return _result(f"Deleted tag {name}")
        sha = str(payload.get("sha") or r["branches"].get(str(payload.get("branch") or r["default_branch"]), ""))
        if sha not in r["commits"]:
            return _err("Unknown commit")
        if name in tags:
            return _err(f"tag '{name}' already exists")
        tags[name] = sha
        audit(state, "create_tag", name=name, sha=sha)
        runs = actions.trigger(state, "push", name, sha, actor="lab-user", ref_type="tag", changed=[])
        tick(state)
        return _result(f"Created tag {name} at {sha}. " + ", ".join(f"{x['workflow']}: {x['conclusion'] or x['status']}" for x in runs))
    if action == "set_environment":
        name = str(payload.get("name") or "").strip()
        if not re.match(r"^[A-Za-z0-9._-]{1,40}$", name):
            return _err("Environment names may contain letters, digits, '.', '_' and '-'")
        cur = state["settings"]["environments"].setdefault(name, {"reviewers": [], "url": ""})
        reviewers = payload.get("reviewers")
        if reviewers is not None:
            if not isinstance(reviewers, list) or any(not isinstance(x, str) for x in reviewers):
                return _err("reviewers must be a list of user names")
            cur["reviewers"] = [x.strip() for x in reviewers if x.strip()][:6]
        if payload.get("branches") is not None:
            if not isinstance(payload["branches"], list):
                return _err("branches must be a list of branch or tag name patterns")
            cur["branches"] = [str(x).strip() for x in payload["branches"] if str(x).strip()][:10]
        if payload.get("url") is not None:
            cur["url"] = str(payload["url"])[:200]
        if payload.get("prevent_self_review") is not None:
            cur["prevent_self_review"] = bool(payload["prevent_self_review"])
        audit(state, "set_environment", name=name, **{k: cur.get(k) for k in ("reviewers", "branches", "prevent_self_review")})
        return _result(f"Environment {name} saved")
    if action == "delete_object":
        ns, kind, name = str(payload.get("namespace") or "default"), str(payload.get("kind") or ""), str(payload.get("name") or "")
        key = f"{'-' if kind in kube.CLUSTER_SCOPED else ns}/{kind}/{name}"
        if key not in state["cluster"]["objects"]:
            return _err(f'Error from server (NotFound): {kind.lower()}s "{name}" not found')
        if kind in ("Namespace",):
            return _err("Namespaces cannot be deleted from this console")
        del state["cluster"]["objects"][key]
        audit(state, "delete_object", namespace=ns, kind=kind, name=name)
        tick(state)
        return _result(f"{kind.lower()} \"{name}\" deleted")
    if action == "helm_rollback":
        from . import cicd_helm
        ns, name = str(payload.get("namespace") or "default"), str(payload.get("name") or "")
        rev = payload.get("revision")
        rc, lines = cicd_helm.rollback(state, ns, name, int(rev) if str(rev).isdigit() else None)
        if rc == 0:
            audit(state, "helm_rollback", namespace=ns, name=name, revision=rev)
            tick(state)
        return _result(" ".join(lines)) if rc == 0 else _err(" ".join(lines))
    if action in ("kustomize_build", "helm_template"):
        from . import cicd_helm
        branch, path = str(payload.get("branch") or r["default_branch"]), str(payload.get("path") or ".")
        files = repo.files_at(r, branch)
        if action == "kustomize_build":
            objs, err = kube.build(files, path)
            if err:
                return _err(err)
        else:
            chart, err = cicd_helm.load_chart(files, path)
            if chart is None:
                return _err(err)
            vfiles = [str(x) for x in (payload.get("values") or []) if isinstance(x, str)]
            objs, err, _vals = cicd_helm.render(chart, str(payload.get("release") or chart["meta"]["name"]), str(payload.get("namespace") or "default"), vfiles)
            if err:
                return _err(err)
        return _result(f"Rendered {len(objs)} object(s)", output="".join("---\n" + repo.dump(o) for o in objs))
    if action == "rerun":
        ok, msg, run = actions.rerun(state, int(payload.get("run_id") or 0), "lab-user")
        tick(state)
        return _result(msg, run_id=run["id"]) if ok else _err(msg)
    if action == "approve_deployment":
        ok, msg = actions.approve(state, int(payload.get("run_id") or 0), str(payload.get("environment") or ""), "lab-user")
        if ok:
            audit(state, "approve_deployment", environment=payload.get("environment"), run_id=payload.get("run_id"))
            tick(state)
        return _result(msg) if ok else _err(msg)
    if action == "delete_run_logs":
        run = next((x for x in state["runs"] if x["id"] == int(payload.get("run_id") or 0)), None)
        if run is None:
            return _err("workflow run not found")
        if run["status"] != "completed":
            return _err("You can only delete the logs of a completed run")
        for j in run["jobs"]:
            for s in j["steps"]:
                s["lines"] = []
        run["logs_deleted"] = True
        audit(state, "delete_run_logs", run_id=run["id"])
        return _result(f"Deleted the logs of run #{run['number']} (attempt {run['attempt']})")
    if action == "set_secret":
        name, value, scope = str(payload.get("name") or ""), payload.get("value"), str(payload.get("scope") or "repository")
        if not SECRET_RE.match(name) or name.startswith("GITHUB_"):
            return _err("Secret names may contain A-Z, 0-9 and _, must not start with a digit and must not start with GITHUB_")
        if not isinstance(value, str) or not value or len(value) > 8192:
            return _err("A secret needs a non-empty value")
        if scope != "repository" and not (scope.startswith("environment:") and scope.split(":", 1)[1] in state["settings"]["environments"]):
            return _err("Unknown scope: use repository or an existing environment")
        from . import cicd_labs
        cicd_labs.add_secret(state, name, value, scope)
        audit(state, "set_secret", name=name, scope=scope)
        return _result(f"Secret {name} saved ({scope})")
    if action == "delete_secret":
        name, scope = str(payload.get("name") or ""), str(payload.get("scope") or "repository")
        before = len(state["settings"]["secrets"])
        state["settings"]["secrets"] = [x for x in state["settings"]["secrets"] if not (x["name"] == name and x["scope"] == scope)]
        if len(state["settings"]["secrets"]) == before:
            return _err("Secret not found")
        audit(state, "delete_secret", name=name, scope=scope)
        return _result(f"Secret {name} deleted")
    if action == "set_variable":
        name, value, scope = str(payload.get("name") or ""), str(payload.get("value") or ""), str(payload.get("scope") or "repository")
        if not SECRET_RE.match(name):
            return _err("Variable names may contain A-Z, 0-9 and _")
        vs = [v for v in state["settings"]["variables"] if not (v["name"] == name and v["scope"] == scope)]
        vs.append({"name": name, "value": value[:2000], "scope": scope})
        state["settings"]["variables"] = vs
        return _result(f"Variable {name} saved")
    if action == "set_workflow_permissions":
        mode = str(payload.get("mode") or "")
        if mode not in ("read", "write"):
            return _err("mode must be read or write")
        state["settings"]["workflow_permissions"] = mode
        audit(state, "set_workflow_permissions", mode=mode)
        return _result(f"Default GITHUB_TOKEN permissions set to {mode}")
    if action == "set_branch_protection":
        branch = str(payload.get("branch") or "main")
        if branch not in r["branches"]:
            return _err("Branch not found")
        checks = payload.get("required_checks")
        if not isinstance(checks, list) or any(not isinstance(c, str) for c in checks):
            return _err("required_checks must be a list of check names")
        state["settings"]["branch_protection"][branch] = {
            "required_checks": [c.strip() for c in checks if c.strip()][:20],
            "required_reviews": max(0, min(6, int(payload.get("required_reviews") or 0))),
            "dismiss_stale_reviews": bool(payload.get("dismiss_stale_reviews")),
            "enforce_admins": bool(payload.get("enforce_admins", True)),
        }
        audit(state, "set_branch_protection", branch=branch, **state["settings"]["branch_protection"][branch])
        return _result(f"Branch protection for {branch} updated")
    if action == "request_review":
        pr = next((p for p in state["prs"] if p["number"] == int(payload.get("number") or 0)), None)
        user = str(payload.get("user") or "")
        if pr is None or pr["state"] != "open":
            return _err("Pull request not found or not open")
        if user not in (state.get("reviewers") or {}):
            return _err(f"{user or 'That user'} is not a collaborator with write access")
        head_sha = r["branches"].get(pr["head"], "")
        if (state["reviewers"][user] == "approve"):
            pr["reviews"].append({"user": user, "state": "approved", "sha": head_sha})
            return _result(f"{user} reviewed the latest commit and approved it")
        pr["reviews"].append({"user": user, "state": "changes_requested", "sha": head_sha})
        return _result(f"{user} requested changes")
    if action == "merge_pr":
        pr = next((p for p in state["prs"] if p["number"] == int(payload.get("number") or 0)), None)
        if pr is None or pr["state"] != "open":
            return _err("Pull request not found or already merged")
        if payload.get("bypass") or payload.get("admin"):
            return _err("Merging with admin override is disabled in this lab: satisfy the branch protection rules instead.")
        st = pr_status(state, pr)
        if not st["mergeable"]:
            return _err("Merging is blocked: " + "; ".join(st["blockers"]))
        changes, why = _merge_changes(state, pr)
        if changes is None:
            return _err(why)
        sha = repo.commit(r, pr["base"], changes, f"Merge pull request #{pr['number']} from {pr['head']}", "lab-user")
        pr["state"] = "merged"
        pr["merged_sha"] = sha
        audit(state, "merge_pr", number=pr["number"])
        runs = actions.trigger(state, "push", pr["base"], sha, actor="lab-user")
        tick(state)
        return _result(f"Merged pull request #{pr['number']} as {sha}. " + ", ".join(f"{x['workflow']}: {x['conclusion'] or x['status']}" for x in runs))
    if action == "delete_cache":
        cid = int(payload.get("id") or 0)
        before = len(state["caches"])
        state["caches"] = [c for c in state["caches"] if c["id"] != cid]
        if len(state["caches"]) == before:
            return _err("Cache entry not found")
        audit(state, "delete_cache", id=cid)
        return _result("Cache entry deleted")
    if action == "issue_token":
        host, user = str(payload.get("host") or ""), str(payload.get("user") or "")
        toks = state["registry_auth"]["tokens"]
        if not any(t["host"] == host and t["user"] == user for t in toks):
            return _err("Unknown registry or user")
        from . import cicd_labs
        value = "rt_" + hashlib.blake2b(f"{host}{user}{len(toks)}{state['clock']}".encode(), digest_size=12).hexdigest()
        tok = cicd_labs.add_token(state, host, user, value, name=str(payload.get("name") or "rotated")[:40])
        state["reveal"] = {"id": tok["id"], "name": tok["name"], "value": value}
        audit(state, "issue_token", id=tok["id"])
        return _result(f"Created token {tok['name']}. Copy it now: it is shown once.")
    if action == "revoke_token":
        tok = next((t for t in state["registry_auth"]["tokens"] if t["id"] == str(payload.get("id") or "")), None)
        if tok is None:
            return _err("Token not found")
        tok["active"] = False
        audit(state, "revoke_token", id=tok["id"])
        return _result(f"Revoked token {tok['name']}")
    if action == "set_role_trust":
        role = str(payload.get("role") or "")
        subs = payload.get("trust_sub")
        spec = (state.get("cloud") or {}).get("roles", {}).get(role)
        if spec is None or not isinstance(subs, list) or not subs or any(not isinstance(x, str) or not x.strip() for x in subs):
            return _err("Unknown role, or trust_sub must be a non-empty list of subject patterns")
        spec["trust_sub"] = [x.strip() for x in subs]
        audit(state, "set_role_trust", role=role, trust_sub=spec["trust_sub"])
        return _result(f"Trust policy of {role} updated")
    if action == "rollout_undo":
        ns, name = str(payload.get("namespace") or "default"), str(payload.get("name") or "")
        ok, msg = kube.rollout_undo(state, ns, name)
        if ok:
            audit(state, "rollout_undo", namespace=ns, name=name)
            tick(state)
        return _result(msg) if ok else _err(msg)
    if action == "edit_live":
        ns, kind, name, text = (str(payload.get("namespace") or "default"), str(payload.get("kind") or ""), str(payload.get("name") or ""),
                                payload.get("yaml"))
        cur = kube.find(state, ns, kind, name)
        if cur is None:
            return _err(f"{kind} {ns}/{name} not found")
        if kind == "Secret":
            return _err("Secrets cannot be edited from this console")
        obj, err = repo.parse(str(text or ""))
        if err or not isinstance(obj, dict):
            return _err(f"error: the edited YAML is not valid ({err or 'not a mapping'})")
        if (obj.get("kind"), (obj.get("metadata") or {}).get("name")) != (kind, name):
            return _err("error: the kind and name of a live object cannot be changed")
        obj.setdefault("metadata", {})["namespace"] = ns if kind not in kube.CLUSTER_SCOPED else None
        if kind in kube.CLUSTER_SCOPED:
            obj["metadata"].pop("namespace", None)
        ok, msg = kube.apply_object(state, obj, ns)
        if not ok:
            return _err(f"error: {msg}")
        audit(state, "edit_live", namespace=ns, kind=kind, name=name)
        tick(state)
        return _result(f"{kind.lower()}/{name} edited")
    if action in LEGACY_REFUSED:
        return _err(graded_labs.GRADED_REFUSAL)
    from . import cicd_gitops
    return cicd_gitops.handle_action(state, action, payload)


# ── view ─────────────────────────────────────────────────────────────────────────────────

def _run_view(run: dict, state: dict | None = None) -> dict:
    out = {k: run[k] for k in ("id", "number", "attempt", "workflow", "path", "sha", "branch", "event", "actor", "status", "conclusion",
                               "invalid", "logs_deleted", "created", "message")}
    out["ref_type"] = run.get("ref_type", "branch")
    out["concurrency"] = run.get("concurrency", "")
    out["cancelled_by"] = run.get("cancelled_by", "")
    out["inputs"] = run.get("inputs") or {}
    out["jobs"] = [{"id": j["id"], "name": j["name"], "status": j["status"], "conclusion": j["conclusion"], "needs": j["needs"],
                    "environment": j["environment"], "waiting_for": j.get("waiting_for"), "permissions": j.get("permissions", {}),
                    "matrix": j.get("matrix") or {}, "note": j.get("note", ""), "runner": j.get("runner", ""), "runs_on": j.get("runs_on", []),
                    "steps": [{"name": s["name"], "conclusion": s["conclusion"], "lines": s["lines"]} for s in j["steps"]]}
                   for j in run["jobs"]]
    if state is not None:
        out["artifacts"] = [{"id": a["id"], "name": a["name"], "size": a["size"], "files": sorted(a["files"]), "expired": bool(a.get("expired"))}
                            for a in state.get("artifacts", []) if a["run_id"] == run["id"]]
    return out


def _pods(state: dict, o: dict) -> list[dict]:
    return kube.pods_of(state, o)


def cluster_view(state: dict) -> dict:
    objs = []
    for key, o in sorted(state["cluster"]["objects"].items()):
        ns, kind, name = key.split("/")
        item: dict[str, Any] = {"key": key, "namespace": ns, "kind": kind, "name": name}
        if kind in ("Deployment", "Job"):
            st = kube.workload_status(state, o)
            item.update(health=st["health"], reason=st.get("reason", ""), ready=st.get("ready", 0), desired=st.get("desired", 0),
                        revision=o.get("_revision", 1), pods=_pods(state, o) if kind == "Deployment" else [],
                        can_undo=bool(o.get("_history")) and kind == "Deployment",
                        errors=kube.service_errors(state, ns, name) if kind == "Deployment" else [])
        if kind == "Service":
            item["selector"] = (o.get("spec") or {}).get("selector") or {}
            item["endpoints"] = [{"name": e["name"], "ready": e["ready"]} for e in kube.endpoints(state, ns, name)]
            item["published"] = sorted(h for h, tgt in (state.get("ingress") or {}).items() if list(tgt) == [ns, name])
        if kind in ("ExternalSecret", "ApplicationSet", "HelmRelease", "SecretStore") and o.get("status"):
            item["status"] = o["status"]
        if kind == "Secret":
            item["yaml"] = f"# the values of Secret {ns}/{name} are not shown\nkind: Secret\nmetadata:\n  name: {name}\n  namespace: {ns}\n"
            item["editable"] = False
        else:
            item["yaml"] = repo.dump(kube.comparable(o))
            item["editable"] = True
        objs.append(item)
    return {"namespaces": sorted(state["cluster"]["namespaces"]), "objects": objs, "events": list(reversed(state.get("lab_events", [])))[:15]}


def _workflow_info(state: dict) -> dict:
    """Per workflow file of the default branch: name, triggers and the inputs a manual run takes."""
    r = state["repo"]
    files = repo.files_at(r, r["default_branch"])
    out = {}
    for path in actions.workflow_paths(files):
        wf, err = actions.parse_workflow(files, path)
        if wf is None:
            out[path] = {"name": path.rsplit("/", 1)[-1], "error": err, "events": [], "inputs": {}}
            continue
        trg = actions.triggers(wf)
        inputs = (trg.get("workflow_dispatch") or {}).get("inputs") or {}
        out[path] = {"name": str(wf.get("name") or path.rsplit("/", 1)[-1]), "events": sorted(trg), "dispatch": "workflow_dispatch" in trg,
                     "inputs": {k: {"description": (v or {}).get("description", ""), "required": bool((v or {}).get("required")), "default": (v or {}).get("default", ""),
                                    "type": (v or {}).get("type", "string"), "options": (v or {}).get("options") or []} for k, v in inputs.items()}}
    return out


def _helm_view(state: dict) -> list[dict]:
    from . import cicd_helm
    return cicd_helm.view(state)


def delivery_view(state: dict) -> list[dict]:
    """Source -> build -> artifact -> deploy -> monitor for every Deployment, joined from the live state."""
    r = state["repo"]
    images = state["registry"]["images"]
    out = []
    for key, o in sorted(state["cluster"]["objects"].items()):
        ns, kind, name = key.split("/")
        if kind != "Deployment" or ns in ("kube-system", "argocd", "flux-system"):
            continue
        containers = (((o.get("spec") or {}).get("template") or {}).get("spec") or {}).get("containers") or [{}]
        image = str(containers[0].get("image") or "")
        base, _, tag = image.partition("@")[0].rpartition(":")
        if not base or "/" in tag:
            base, tag = image, "latest"
        entry = (images.get(base) or {}).get("tags", {}).get(tag)
        built_from = str((entry or {}).get("built_from") or "")
        sha = next((s for s in r["commits"] if built_from and (s.startswith(built_from[:7]) or built_from.startswith(s))), "")
        commit = r["commits"].get(sha)
        run = next((x for x in state["runs"] if sha and x["sha"] == sha), None)
        health = kube.workload_status(state, o)
        out.append({
            "namespace": ns, "name": name,
            "source": {"sha": sha, "message": commit["message"], "author": commit["author"]} if commit else None,
            "build": {"run_id": run["id"], "number": run["number"], "workflow": run["workflow"],
                      "result": run["conclusion"] or run["status"]} if run else None,
            "artifact": {"image": image, "in_registry": entry is not None, "digest": str((entry or {}).get("digest") or "")[:19]},
            "deploy": {"revision": o.get("_revision", 1), "ready": health.get("ready", 0), "desired": health.get("desired", 0)},
            "monitor": {"health": health["health"], "reason": health.get("reason", ""), "errors": kube.service_errors(state, ns, name)[:5]},
        })
    return out


def view(state: dict) -> dict:
    r = state["repo"]
    branches = {}
    for b, head in r["branches"].items():
        branches[b] = {"head": head, "files": repo.files_at(r, b), "log": repo.log(r, b, 12)}
    st = state["settings"]
    prs = []
    for pr in state["prs"]:
        ps = pr_status(state, pr)
        prs.append({**{k: pr[k] for k in ("number", "title", "author", "head", "base", "state")}, "reviews": pr["reviews"],
                    "mergeable": ps["mergeable"], "blockers": ps["blockers"], "checks": ps["checks"],
                    "reviewers": sorted((state.get("reviewers") or {}).keys())})
    out = {
        "repo": {"name": r["name"], "default_branch": r["default_branch"], "branches": branches, "tags": dict(r.get("tags", {})),
                 "workflows": _workflow_info(state)},
        "releases": list(state.get("releases", [])),
        "runs": [_run_view(x, state) for x in state["runs"][:30]],
        "settings": {
            "runners": st.get("runners", []),
            "secrets": [{"name": x["name"], "scope": x["scope"], "updated": x["updated"]} for x in st["secrets"]],
            "variables": st["variables"], "environments": st["environments"], "workflow_permissions": st["workflow_permissions"],
            "branch_protection": st["branch_protection"],
        },
        "caches": [{"id": c["id"], "key": c["key"], "paths": c["paths"], "created": actions.iso(c["created"]), "branch": c.get("branch", "")}
                   for c in state["caches"]],
        "registry": {name: [{"tag": t, "digest": p["digest"][:19], "built_from": p.get("built_from", "")} for t, p in sorted(e["tags"].items())]
                     for name, e in state["registry"]["images"].items() if name.startswith(("registry.", "ghcr"))},
        "tokens": [{k: t[k] for k in ("id", "host", "user", "name", "active", "created")} for t in state["registry_auth"]["tokens"]],
        "reveal": state.get("reveal"),
        "cloud": {"roles": {arn: {"trust_sub": spec.get("trust_sub", [])} for arn, spec in (state.get("cloud") or {}).get("roles", {}).items()}},
        "cluster": cluster_view(state), "helm": _helm_view(state), "prs": prs, "db": state.get("db") or {},
        "ui": state.get("ui") or {"tabs": ["code", "actions"], "default": "code"},
        "delivery": delivery_view(state),
    }
    from . import cicd_terminal
    out["cli"] = cicd_terminal.view(state)
    if state.get("argo", {}).get("apps") or state.get("flux"):
        from . import cicd_gitops
        out["argo"] = cicd_gitops.argo_view(state)
        out["flux"] = cicd_gitops.flux_view(state)
    return out
