"""Controller-side behaviour of graded AWX labs: SCM projects, inventories, credentials, job templates, launches and surveys.

Everything here works on the engine state dict. `awx_engine.apply_action` calls `apply()` first for a graded session; an
action this module does not know falls through to the legacy handlers (users, teams, schedules ...).

What is modelled, and honestly simplified, is listed in `LIMITS`. Nothing in this module clears a "fault flag": a project
syncs only when its URL, branch and credential resolve against the SCM fixture, a job template launches only with the
fields AWX requires, and a job's result is whatever `awx_runner` computes from the playbook text, the inventory and the node
state.
"""

from __future__ import annotations

import copy
import hashlib
import re
import time
from typing import Any

import yaml

from . import awx_galaxy, awx_runner
from .awx_runner import LDict, PlayError, parse_yaml

LIMITS = [
    "Source control is a fixture: a few Git remotes with branches, files and accepted deploy tokens. Editing a project file commits it "
    "to the project's branch on that remote (stand-in for a git push from your workstation); the job still runs the last SYNCED checkout.",
    "Managed nodes are modelled (packages, services, files, users, sudo rules), not real machines, and a launch settles earlier jobs first.",
    "Launch pre-checks cover the fields AWX requires (inventory, project, playbook); a missing machine credential shows up as an "
    "unreachable host. Survey answers are applied over job-template extra variables and launch extra variables.",
    "Passwords and tokens are accepted only in the credential form and never returned by the API.",
]

TERMINAL = ("successful", "failed", "canceled", "error")
KNOWN_HOSTS = ("git.fixitlab.local", "github.fixitlab.local")
CRED_KINDS = ("Machine", "Vault", "Source Control")
PROMPT_FIELDS = {"limit": "ask_limit_on_launch", "job_tags": "ask_tags_on_launch", "skip_tags": "ask_skip_tags_on_launch",
                 "extra_vars": "ask_variables_on_launch", "diff_mode": "ask_diff_mode_on_launch", "job_type": "ask_job_type_on_launch",
                 "verbosity": "ask_verbosity_on_launch", "inventory": "ask_inventory_on_launch", "credential": "ask_credential_on_launch"}


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def fp(seed: str) -> str:
    return "SHA256:" + hashlib.sha256(("key:" + seed).encode()).hexdigest()[:24]


def pwfp(value: str) -> str:
    return hashlib.sha256(("pw:" + value).encode()).hexdigest()[:12]


def _next_id(items: list[dict], key: str = "id") -> int:
    return max((int(i.get(key, 0)) for i in items if str(i.get(key, 0)).isdigit()), default=0) + 1


def _err(msg: str, **fields: Any) -> dict:
    out = {"ok": False, "error": msg}
    if fields:
        out["fields"] = fields
    return out


def _activity(state: dict, action: str, obj: str) -> None:
    activity = state.setdefault("activity", [])
    activity.insert(0, {"id": f"a{len(activity) + 1}-{int(time.time() * 1000) % 100000}", "time": now_iso(),
                        "user": (state.get("session") or {}).get("user") or "admin", "action": action, "object": obj})


def _event(state: dict, message: str, severity: str = "info") -> None:
    state.setdefault("events", []).insert(0, {"time": now_iso(), "message": message, "severity": severity})


# ── lookups ───────────────────────────────────────────────────────────────────────────

def project_by(state: dict, pid: Any) -> dict | None:
    return next((p for p in state.get("projects") or [] if str(p.get("id")) == str(pid)), None)


def inventory_by(state: dict, ref: Any) -> dict | None:
    return next((i for i in state.get("inventories") or [] if str(i.get("id")) == str(ref) or i.get("name") == ref), None)


def credential_by(state: dict, cid: Any) -> dict | None:
    if cid in (None, "", 0):
        return None
    return next((c for c in state.get("credentials") or [] if str(c.get("id")) == str(cid)), None)


def template_by(state: dict, tid: Any) -> dict | None:
    return next((t for t in state.get("job_templates") or [] if str(t.get("id")) == str(tid)), None)


def host_by(state: dict, hid: Any) -> dict | None:
    return next((h for h in state.get("hosts") or [] if str(h.get("id")) == str(hid)), None)


def jobs_of(state: dict, template_id: Any = None) -> list[dict]:
    return [j for j in state.get("jobs") or [] if j.get("graded_job") and (template_id is None or str(j.get("template_id")) == str(template_id))]


def finished(job: dict) -> bool:
    return job.get("status") in TERMINAL


def parse_vars_text(text: Any) -> dict:
    """AWX's variables box: JSON or YAML that must be a mapping."""
    if isinstance(text, dict):
        return dict(text)
    if text is None or str(text).strip() in ("", "---"):
        return {}
    try:
        data = yaml.safe_load(str(text))
    except yaml.YAMLError as exc:
        raise ValueError(f"Cannot parse as JSON (error: Expecting value: line 1 column 1 (char 0)) or YAML (error: {getattr(exc, 'problem', exc)}).")
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError("Variables must be a JSON or YAML mapping (key: value).")
    return data


# ── public views ───────────────────────────────────────────────────────────────────────

def public_state(state: dict) -> dict:
    """What the browser may see: no node internals, no SCM fixture, no secrets."""
    s = state
    s.pop("nodes", None)
    s.pop("cli", None)
    s.pop("cli_runs", None)
    s.pop("pristine", None)
    s.pop("scm_remote", None)
    s.pop("baseline", None)
    for c in s.get("credentials") or []:
        secrets = c.pop("secrets", {}) or {}
        c["secrets_set"] = sorted(k for k, v in secrets.items() if v)
        if "fingerprint" in c and c.get("kind") == "Source Control":
            c["fingerprint"] = c["fingerprint"][:19] + "…"
    for j in s.get("jobs") or []:
        j.pop("pending_nodes", None)
        j.pop("stdout_text", None)
    return s


def decorate_projects(state: dict) -> None:
    """Adds `remote_rev` (SCM head of the configured branch) so the console can show an out-of-date project."""
    for p in state.get("projects") or []:
        probe = scm_probe(state, p)
        p["remote_rev"] = probe.get("rev") if probe.get("ok") else None
        p["out_of_date"] = bool(probe.get("ok") and p.get("revision") and probe.get("rev") != p.get("revision"))


# ── SCM ──────────────────────────────────────────────────────────────────────────────────

def _norm_url(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    return u[:-4] if u.endswith(".git") else u


def _url_host(url: str) -> str:
    m = re.match(r"^(?:https?://|ssh://)?(?:[^@/]+@)?([^/:]+)", url or "")
    return m.group(1) if m else ""


def find_repo(state: dict, url: str) -> dict | None:
    want = _norm_url(url)
    for u, repo in (state.get("scm_remote") or {}).items():
        if _norm_url(u) == want:
            return repo
    return None


def scm_probe(state: dict, project: dict) -> dict:
    url = (project.get("scm_url") or "").strip()
    branch = (project.get("scm_branch") or "").strip()
    if not url:
        return {"ok": False, "error": "fatal: No remote repository was specified."}
    shown = url if url.endswith("/") or url.endswith(".git") else url
    host = _url_host(url)
    ssh = url.startswith(("git@", "ssh://"))
    if host not in KNOWN_HOSTS:
        return {"ok": False, "error": f"fatal: unable to access '{shown}/': Could not resolve host: {host or url}"}
    repo = find_repo(state, url)
    if repo is None:
        if ssh:
            return {"ok": False, "error": "ERROR: Repository not found.\nfatal: Could not read from remote repository."}
        return {"ok": False, "error": f"fatal: repository '{shown}/' not found"}
    if repo.get("private"):
        cred = credential_by(state, project.get("scm_credential_id"))
        if cred is None:
            if ssh:
                return {"ok": False, "error": "git@git.fixitlab.local: Permission denied (publickey).\nfatal: Could not read from remote repository."}
            return {"ok": False, "error": f"fatal: could not read Username for 'https://{host}': No such device or address"}
        if cred.get("kind") != "Source Control" or cred.get("fingerprint") not in (repo.get("deploy_keys") or []):
            if ssh:
                return {"ok": False, "error": "git@git.fixitlab.local: Permission denied (publickey).\nfatal: Could not read from remote repository."}
            return {"ok": False, "error": f"remote: HTTP Basic: Access denied\nfatal: Authentication failed for '{shown}/'"}
    branches = repo.get("branches") or {}
    name = branch or repo.get("default_branch") or "main"
    if name not in branches:
        return {"ok": False, "error": f"fatal: Remote branch {name} not found in upstream origin"}
    return {"ok": True, "repo": repo, "branch": name, "rev": branches[name]["rev"], "files": branches[name]["files"]}


def discover_playbooks(files: dict[str, str]) -> list[str]:
    out = []
    for path, text in sorted(files.items()):
        if "/" in path or not path.endswith((".yml", ".yaml")):
            continue
        try:
            data = parse_yaml(text, path)
        except PlayError:
            continue
        if isinstance(data, list) and any(isinstance(d, dict) and ("hosts" in d or "import_playbook" in d) for d in data):
            out.append(path)
    return out


def sync_project(state: dict, project: dict) -> dict:
    probe = scm_probe(state, project)
    lines = ["\x1b[36mPLAY [Update source tree if necessary] *************************************\x1b[0m", "",
             "\x1b[36mTASK [update project using git] *****************************************\x1b[0m"]
    if not probe["ok"]:
        project["status"] = "failed"
        project["last_error"] = probe["error"]
        lines.append("\x1b[31mfatal: [localhost]: FAILED! => " + str({"changed": False, "msg": probe["error"].splitlines()[0], "rc": 128}) + "\x1b[0m")
        project["sync_log"] = lines
        return {"ok": False, "error": f"Project sync failed: {probe['error'].splitlines()[0]}", "detail": probe["error"]}
    gal = awx_galaxy.install_requirements(probe["files"])
    if gal["errors"]:
        project["status"] = "failed"
        project["last_error"] = "\n".join(gal["errors"])
        lines.append(f"\x1b[33mchanged: [localhost]\x1b[0m  (branch {probe['branch']} at {probe['rev']})")
        lines += ["", "\x1b[36mTASK [fetch galaxy roles and collections] *******************************\x1b[0m"]
        lines += [f"\x1b[31m{e}\x1b[0m" for e in gal["errors"]]
        project["sync_log"] = lines
        return {"ok": False, "error": "Project sync failed: " + gal["errors"][0].splitlines()[0], "detail": project["last_error"]}
    project["files"] = {**copy.deepcopy(probe["files"]), **gal["files"]}
    ((state.get("cli") or {}).get("pushed") or {}).pop(str(project.get("id")), None)
    project["roles_installed"] = gal["roles"]
    project["collections"] = gal["collections"]
    project["playbooks"] = discover_playbooks(project["files"])
    project["revision"] = probe["rev"]
    project["status"] = "successful"
    project["last_error"] = ""
    project["last_sync"] = now_iso()
    project["requirements"] = project["files"].get("roles/requirements.yml", project.get("requirements", ""))
    lines.append(f"\x1b[33mchanged: [localhost]\x1b[0m  (branch {probe['branch']} at {probe['rev']})")
    if gal["roles"] or gal["collections"]:
        lines += ["", "\x1b[36mTASK [fetch galaxy roles and collections] *******************************\x1b[0m"]
        lines += [f"\x1b[33mchanged: - extracting role {r.split(',')[0]} ({r.split(',')[1]})\x1b[0m" for r in gal["roles"]]
        lines += [f"\x1b[33mchanged: - installed collection {c}\x1b[0m" for c in gal["collections"]]
    project["sync_log"] = lines
    return {"ok": True, "message": f"Project {project['name']} synced at {probe['rev']}", "revision": probe["rev"]}


# ── jobs ──────────────────────────────────────────────────────────────────────────────────

def settle(state: dict) -> None:
    """Finish every job still on its timeline so the next run sees its effects (jobs queue in AWX)."""
    for j in state.get("jobs") or []:
        if j.get("graded_job") and not finished(j):
            j["started_ts"] = 0
            j["status"] = j.get("finish_status") or "successful"
            j["stdout"] = ["\x1b[36mRunning ansible-playbook on execution node...\x1b[0m"] + list(j.get("stdout_plan") or [])
    advance(state)


def advance(state: dict) -> None:
    for j in state.get("jobs") or []:
        if j.get("graded_job") and finished(j) and "pending_nodes" in j:
            nodes = j.pop("pending_nodes")
            if j.get("status") != "canceled" and nodes is not None:
                state["nodes"] = nodes


def build_inventory(state: dict, inv: dict) -> dict:
    hosts = {h["name"]: {"vars": dict(h.get("vars") or {}), "groups": list(h.get("groups") or []), "enabled": h.get("enabled", True)}
             for h in state.get("hosts") or [] if h.get("inventory") == inv.get("name")}
    groups = {g: {"vars": dict((spec or {}).get("vars") or {}), "children": list((spec or {}).get("children") or [])}
              for g, spec in (inv.get("groups") or {}).items()}
    return {"hosts": hosts, "groups": groups, "vars": dict(inv.get("variables") or {})}


def machine_view(cred: dict | None) -> dict:
    if not cred:
        return {}
    sec = cred.get("secrets") or {}
    return {"username": cred.get("username") or "", "ssh_fp": cred.get("fingerprint") or "",
            "password_fp": pwfp(sec["password"]) if sec.get("password") else "",
            "become_password_fp": pwfp(sec["become_password"]) if sec.get("become_password") else ""}


def validate_survey(spec: dict, answers: dict) -> tuple[dict, list[str]]:
    out: dict = {}
    errs: list[str] = []
    for q in (spec or {}).get("spec") or []:
        var = q.get("variable")
        given = answers.get(var)
        if given in (None, ""):
            given = q.get("default")
        if given in (None, ""):
            if q.get("required"):
                errs.append(f"'{var}' value missing")
            continue
        typ = q.get("type", "text")
        if typ in ("integer", "float"):
            try:
                val: Any = int(given) if typ == "integer" else float(given)
            except (TypeError, ValueError):
                errs.append(f"Value {given} for '{var}' expected to be an {typ}.")
                continue
            if q.get("min") not in (None, "") and val < float(q["min"]):
                errs.append(f"'{var}' value {val} is too small (must be at least {q['min']}).")
                continue
            if q.get("max") not in (None, "") and val > float(q["max"]):
                errs.append(f"'{var}' value {val} is too large (must be no more than {q['max']}).")
                continue
        elif typ in ("multiplechoice",):
            choices = q.get("choices") or []
            choices = choices.splitlines() if isinstance(choices, str) else choices
            if str(given) not in [str(c) for c in choices]:
                errs.append(f"Value {given} for '{var}' expected to be one of {choices}.")
                continue
            val = given
        else:
            val = str(given)
            if q.get("min") not in (None, "") and len(val) < int(q["min"]):
                errs.append(f"'{var}' value {val} is too short (length is {len(val)} and must be at least {q['min']}).")
                continue
            if q.get("max") not in (None, "") and len(val) > int(q["max"]):
                errs.append(f"'{var}' value {val} is too long (length is {len(val)} and must be no more than {q['max']}).")
                continue
        out[var] = val
    return out, errs


def prelaunch_errors(state: dict, jt: dict, inv: dict | None, project: dict | None) -> dict:
    fields: dict = {}
    if inv is None:
        fields["inventory"] = "Job Template must provide 'inventory' or allow prompting for it."
    if project is None:
        fields["project"] = "Job Template must have a project assigned."
    elif not jt.get("playbook") or jt["playbook"] not in (project.get("playbooks") or []):
        fields["playbook"] = "Playbook not found for project."
    return fields


def launch(state: dict, payload: dict, relaunch: dict | None = None) -> dict:
    jt = template_by(state, payload.get("template_id"))
    if jt is None:
        return _err("Job template not found")
    spec = dict(relaunch["launch_spec"]) if relaunch else {k: payload.get(k) for k in
                                                         ("limit", "job_tags", "skip_tags", "extra_vars", "diff_mode", "job_type",
                                                          "verbosity", "inventory", "credential", "survey")}
    if payload.get("check_mode") is not None and "job_type" not in payload:
        spec["job_type"] = "check" if payload.get("check_mode") else "run"
    ignored = []
    for key, flag in PROMPT_FIELDS.items():
        if spec.get(key) not in (None, "") and not jt.get(flag):
            ignored.append(key)
            spec[key] = None
    inv = inventory_by(state, spec.get("inventory") or jt.get("inventory_id") or jt.get("inventory"))
    project = project_by(state, jt.get("project_id"))
    if project is not None and project.get("scm_update_on_launch"):
        upd = sync_project(state, project)
        if not upd["ok"]:
            return _err("Previous Task Failed: the project update that runs on launch failed. " + upd["error"], project="update on launch failed")
        _event(state, f"Project {project['name']} updated on launch ({project.get('revision')})", "info")
    if inv is not None and inv.get("source_list"):
        from . import awx_ext
        bad = awx_ext.sync_sources_on_launch(state, inv)
        if bad:
            return _err("Previous Task Failed: the inventory update that runs on launch failed. " + bad, inventory="update on launch failed")
    fields = prelaunch_errors(state, jt, inv, project)
    if fields:
        return _err("; ".join(f"{k}: {v}" for k, v in fields.items()), **fields)
    try:
        extra = parse_vars_text(jt.get("extra_vars"))
        extra.update(parse_vars_text(spec.get("extra_vars")))
    except ValueError as exc:
        return _err(str(exc), extra_vars=str(exc))
    answers = spec.get("survey") or {}
    survey_vars: dict = {}
    if jt.get("survey_enabled"):
        survey_vars, errs = validate_survey(jt.get("survey_spec") or {}, answers)
        if errs:
            return _err("; ".join(errs), variables_needed_to_start=errs)
        extra.update(survey_vars)
    job_type = spec.get("job_type") or jt.get("job_type") or "run"
    check = job_type == "check"
    diff = bool(spec.get("diff_mode") if spec.get("diff_mode") is not None else jt.get("diff_mode"))
    verbosity = int(spec.get("verbosity") if spec.get("verbosity") not in (None, "") else (jt.get("verbosity") or 0))
    limit = spec.get("limit") if spec.get("limit") is not None else jt.get("limit") or ""
    tags = [t.strip() for t in str(spec.get("job_tags") if spec.get("job_tags") is not None else jt.get("job_tags") or "").split(",") if t.strip()]
    skip = [t.strip() for t in str(spec.get("skip_tags") if spec.get("skip_tags") is not None else jt.get("skip_tags") or "").split(",") if t.strip()]
    machine_cred = credential_by(state, spec.get("credential") or jt.get("credential_id"))
    vault_creds = [c for c in (credential_by(state, i) for i in jt.get("vault_credential_ids") or []) if c]
    if len(state.get("jobs") or []) >= 80:
        return _err("The job history for this lab session is full (80 jobs); restart the lab to continue.")
    settle(state)
    from .awx_vault import VaultStr  # noqa: F401  (import keeps the cipher module loaded for the YAML tag)
    run = awx_runner.Run(playbook=jt["playbook"], files=project.get("files") or {}, inv=build_inventory(state, inv),
                         nodes=state.get("nodes") or {}, machine=machine_view(machine_cred),
                         vault_secrets=awx_runner.vault_secrets_from(vault_creds), template_become=bool(jt.get("become_enabled")),
                         limit=limit, tags=tags, skip_tags=skip, extra_vars=extra, check=check, diff=diff, verbosity=verbosity,
                         revision=project.get("revision") or "", collections=set(project.get("collections") or []))
    res = run.execute()
    jid = max([int(j.get("id", 0)) for j in state.get("jobs") or []] + [500]) + 1
    masked_extra = {k: ("$encrypted$" if any(q.get("variable") == k and q.get("type") == "password" for q in (jt.get("survey_spec") or {}).get("spec") or [])
                        else v) for k, v in extra.items()}
    failed = not res["ok"]
    plan = [f"\x1b[36mIdentity: job {jid} for template '{jt['name']}' (project revision {project.get('revision') or 'none'})\x1b[0m"]
    plan += [f"\x1b[33m[WARNING]: {w}\x1b[0m" for w in res["warnings"] if w not in "\n".join(res["lines"])]
    plan += res["lines"]
    job = {
        "id": jid, "graded_job": True, "name": jt["name"], "template_id": jt["id"], "playbook": jt["playbook"],
        "inventory": inv["name"], "project_id": project["id"], "project_revision": project.get("revision"), "status": "pending",
        "started": now_iso(), "started_ts": time.time(), "finish_status": "failed" if failed else "successful",
        "failure_reason": res["error"] if failed else "", "check_mode": check, "diff_mode": diff, "limit": limit,
        "job_tags": ",".join(tags), "skip_tags": ",".join(skip), "extra_vars": masked_extra, "verbosity": verbosity,
        "changed_count": res["changed"], "idempotent": res["idempotent"], "recap": res["recap"], "hosts": res["hosts"],
        "task_log": res["tasks"][:400], "handlers_run": res["handlers"], "rc": res["rc"], "ignored_fields": ignored,
        "launch_spec": spec, "machine_credential": machine_cred.get("name") if machine_cred else None,
        "updated_on_launch": bool(project.get("scm_update_on_launch")),
        "stdout_plan": plan, "stdout": [plan[0]],
        "pending_nodes": res["nodes"] if res["nodes"] is not None else None,
    }
    if res["nodes"] is None:
        job.pop("pending_nodes")
    state.setdefault("jobs", []).insert(0, job)
    from . import awx_ext
    awx_ext.dispatch(state, jt, job)
    jt["status"] = "failed" if failed else "successful"
    jt["last_job_id"] = jid
    kind = "CHECK MODE " if check else ""
    msg = f"Job {jt['name']} {kind}launched (#{jid})" + (f" — {res['error']}" if failed and res["error"] else "")
    if ignored:
        msg += f" (ignored prompts not enabled on the template: {', '.join(ignored)})"
    _event(state, msg, "error" if failed else "success")
    _activity(state, f"Launched job template {jt['name']}", f"Job #{jid}")
    return {"ok": True, "message": msg, "job_id": jid, "will_fail": failed, "failure_reason": job["failure_reason"], "check_mode": check,
            "changed_count": job["changed_count"], "idempotent": job["idempotent"], "ignored_fields": ignored}


# ── actions ──────────────────────────────────────────────────────────────────────────────────

def _int(v: Any, default: int = 0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _recount(state: dict) -> None:
    for inv in state.get("inventories") or []:
        inv["hosts"] = len([h for h in state.get("hosts") or [] if h.get("inventory") == inv["name"]])


def _action_project_update(state: dict, p: dict) -> dict:
    proj = project_by(state, p.get("project_id"))
    if proj is None:
        return _err("Project not found")
    for key in ("name", "scm_url", "scm_branch"):
        if key in p and p[key] is not None:
            proj[key] = str(p[key]).strip()
    if "scm_credential_id" in p:
        cid = p["scm_credential_id"]
        if cid in (None, "", 0, "0"):
            proj["scm_credential_id"] = None
        else:
            cred = credential_by(state, cid)
            if cred is None or cred.get("kind") != "Source Control":
                return _err("Credential must be a Source Control credential.", scm_credential_id="Credential must be a Source Control credential.")
            proj["scm_credential_id"] = cred["id"]
    if "scm_update_on_launch" in p:
        proj["scm_update_on_launch"] = bool(p["scm_update_on_launch"])
    proj["status"] = "pending"
    _event(state, f"Project {proj['name']} saved — sync it to fetch the new source", "info")
    _activity(state, "Updated project", proj["name"])
    return {"ok": True, "message": "Project saved (not synced yet)"}


def _action_project_commit(state: dict, p: dict) -> dict:
    proj = project_by(state, p.get("project_id"))
    if proj is None:
        return _err("Project not found")
    path = str(p.get("path") or "").strip().lstrip("/")
    content = p.get("content")
    if not path or ".." in path.split("/") or not isinstance(content, str):
        return _err("path and content are required")
    if len(content) > 20000:
        return _err("File too large for the training repository")
    probe = scm_probe(state, proj)
    if not probe["ok"]:
        return _err("Cannot push: the project's SCM settings do not resolve to a repository. " + probe["error"].splitlines()[0])
    repo, branch = probe["repo"], probe["branch"]
    files = repo["branches"][branch]["files"]
    # The editor and the terminal share one working tree: what is pushed is no longer a local edit.
    overlay = (state.get("cli") or {}).get("overlay") or {}
    if overlay.get(f"{proj['id']}:{path}") == content:
        overlay.pop(f"{proj['id']}:{path}")
    if files.get(path) == content:
        return {"ok": True, "message": "Nothing to commit — file unchanged", "revision": repo["branches"][branch]["rev"]}
    files[path] = content
    state.setdefault("cli", {}).setdefault("pushed", {}).setdefault(str(proj["id"]), {})[path] = content
    rev = hashlib.sha1(f"{branch}:{path}:{content}:{time.time()}".encode()).hexdigest()[:7]
    repo["branches"][branch]["rev"] = rev
    _event(state, f"Committed {path} to {branch} ({rev}) — sync the project to pick it up", "info")
    _activity(state, "Committed project file", f"{proj['name']}:{path}")
    return {"ok": True, "message": f"Committed {path} to {branch} at {rev}. The project is out of date until you sync it.", "revision": rev}


def _action_inventory_vars(state: dict, p: dict) -> dict:
    inv = inventory_by(state, p.get("inventory_id") or p.get("inventory"))
    if inv is None:
        return _err("Inventory not found")
    try:
        inv["variables"] = parse_vars_text(p.get("variables"))
    except ValueError as exc:
        return _err(str(exc), variables=str(exc))
    _activity(state, "Updated inventory variables", inv["name"])
    return {"ok": True, "message": "Inventory variables saved"}


def _group_args(state: dict, p: dict):
    inv = inventory_by(state, p.get("inventory_id") or p.get("inventory"))
    if inv is None:
        return None, None, _err("Inventory not found")
    name = str(p.get("name") or "").strip()
    if not name or not re.match(r"^[A-Za-z0-9_.\-]+$", name):
        return None, None, _err("Group names may contain letters, digits, '.', '-' and '_'.", name="invalid")
    return inv, name, None


def _action_group_save(state: dict, p: dict) -> dict:
    inv, name, err = _group_args(state, p)
    if err:
        return err
    groups = inv.setdefault("groups", {})
    g = groups.setdefault(name, {"vars": {}, "children": []})
    try:
        if "variables" in p:
            g["vars"] = parse_vars_text(p["variables"])
    except ValueError as exc:
        return _err(str(exc), variables=str(exc))
    if "children" in p:
        kids = [str(c) for c in (p["children"] or [])]
        if name in kids:
            return _err("A group cannot be its own child.")
        g["children"] = [k for k in kids if k in groups]
    _activity(state, "Saved group", f"{inv['name']}/{name}")
    return {"ok": True, "message": f"Group {name} saved"}


def _action_group_delete(state: dict, p: dict) -> dict:
    inv, name, err = _group_args(state, p)
    if err:
        return err
    if name not in (inv.get("groups") or {}):
        return _err(f"No group {name}")
    del inv["groups"][name]
    for g in inv["groups"].values():
        g["children"] = [c for c in g.get("children") or [] if c != name]
    for h in state.get("hosts") or []:
        if h.get("inventory") == inv["name"]:
            h["groups"] = [x for x in h.get("groups") or [] if x != name]
    _activity(state, "Deleted group", f"{inv['name']}/{name}")
    return {"ok": True, "message": f"Group {name} deleted (hosts were kept)"}


def _action_host_save(state: dict, p: dict) -> dict:
    h = host_by(state, p.get("host_id"))
    if h is None:
        return _err("Host not found")
    inv = inventory_by(state, h.get("inventory"))
    if "name" in p and p["name"]:
        new = str(p["name"]).strip()
        if any(o is not h and o.get("inventory") == h.get("inventory") and o["name"] == new for o in state.get("hosts") or []):
            return _err("Host with this Name and Inventory already exists.", name="duplicate")
        h["name"] = new
    try:
        if "variables" in p:
            h["vars"] = parse_vars_text(p["variables"])
    except ValueError as exc:
        return _err(str(exc), variables=str(exc))
    if "enabled" in p:
        h["enabled"] = bool(p["enabled"])
    if "groups" in p:
        gs = [str(g) for g in (p["groups"] or [])]
        unknown = [g for g in gs if g not in ((inv or {}).get("groups") or {})]
        if unknown:
            return _err(f"Group {unknown[0]} does not exist in inventory {h.get('inventory')}", groups="unknown group")
        h["groups"] = gs
    if "description" in p:
        h["description"] = str(p["description"])
    _activity(state, "Saved host", h["name"])
    return {"ok": True, "message": f"Host {h['name']} saved"}


def _action_host_create(state: dict, p: dict) -> dict:
    inv = inventory_by(state, p.get("inventory"))
    name = str(p.get("name") or "").strip()
    if inv is None:
        return _err("Inventory not found")
    if not name:
        return _err("Host name is required", name="required")
    if any(h.get("inventory") == inv["name"] and h["name"] == name for h in state.get("hosts") or []):
        return _err("Host with this Name and Inventory already exists.", name="duplicate")
    try:
        hv = parse_vars_text(p.get("variables"))
    except ValueError as exc:
        return _err(str(exc), variables=str(exc))
    state.setdefault("hosts", []).append({"id": f"h{_next_id(state.get('hosts') or [], 'seq')}-{int(time.time() * 1000) % 100000}", "name": name,
                                          "inventory": inv["name"], "enabled": True, "status": "ok", "source": "Static", "ip": "",
                                          "groups": [g for g in (p.get("groups") or []) if g in (inv.get("groups") or {})], "vars": hv})
    _recount(state)
    _activity(state, "Created host", name)
    return {"ok": True, "message": f"Host {name} created"}


def _action_host_delete(state: dict, p: dict) -> dict:
    h = host_by(state, p.get("host_id"))
    if h is None:
        return _err("Host not found")
    state["hosts"] = [x for x in state["hosts"] if x is not h]
    _recount(state)
    _activity(state, "Deleted host", h["name"])
    return {"ok": True, "message": f"Host {h['name']} deleted"}


def _action_credential_save(state: dict, p: dict) -> dict:
    cred = credential_by(state, p.get("credential_id")) if p.get("credential_id") else None
    kind = str(p.get("kind") or (cred or {}).get("kind") or "Machine")
    if kind not in CRED_KINDS:
        return _err(f"Credential type must be one of: {', '.join(CRED_KINDS)}", kind="invalid")
    name = str(p.get("name") or (cred or {}).get("name") or "").strip()
    if not name:
        return _err("Name is required", name="required")
    if any(c is not cred and c.get("name") == name for c in state.get("credentials") or []):
        return _err("Credential with this Name already exists.", name="duplicate")
    if cred is None:
        cred = {"id": _next_id(state.get("credentials") or []), "name": name, "kind": kind, "username": "", "fingerprint": "", "vault_id": "",
                "secrets": {}}
        state.setdefault("credentials", []).append(cred)
    cred["name"], cred["kind"] = name, kind
    for key in ("username", "vault_id"):
        if key in p and p[key] is not None:
            cred[key] = str(p[key]).strip()
    sec = cred.setdefault("secrets", {})
    for key in ("password", "become_password", "vault_password"):
        if p.get(key):
            sec[key] = str(p[key])
    _activity(state, "Saved credential", name)
    return {"ok": True, "message": f"Credential {name} saved", "credential_id": cred["id"]}


TEMPLATE_STR = ("name", "playbook", "limit", "job_tags", "skip_tags", "job_type", "description")
TEMPLATE_BOOL = ("become_enabled", "diff_mode", "survey_enabled", *PROMPT_FIELDS.values())


def _action_template_save(state: dict, p: dict) -> dict:
    jt = template_by(state, p.get("template_id")) if p.get("template_id") else None
    creating = jt is None
    new = dict(jt or {"id": _next_id(state.get("job_templates") or []), "status": "never", "job_type": "run", "verbosity": 0, "extra_vars": "",
                      "vault_credential_ids": [], "become_enabled": False, "limit": "", "job_tags": "", "skip_tags": "",
                      "survey_enabled": False, "survey_spec": {}, "diff_mode": False})
    for key in TEMPLATE_STR:
        if key in p and p[key] is not None:
            new[key] = str(p[key]).strip()
    for key in TEMPLATE_BOOL:
        if key in p:
            new[key] = bool(p[key])
    if "verbosity" in p:
        new["verbosity"] = max(0, min(5, _int(p["verbosity"])))
    if "extra_vars" in p:
        try:
            parse_vars_text(p["extra_vars"])
        except ValueError as exc:
            return _err(str(exc), extra_vars=str(exc))
        new["extra_vars"] = str(p["extra_vars"] or "")
    if not new.get("name"):
        return _err("Name is required", name="required")
    if any(t is not jt and t.get("name") == new["name"] for t in state.get("job_templates") or []):
        return _err("Job template with this Name already exists.", name="duplicate")
    if new.get("job_type") not in ("run", "check"):
        return _err("Job type must be run or check", job_type="invalid")
    if "project_id" in p:
        proj = project_by(state, p["project_id"]) if p["project_id"] not in (None, "", 0) else None
        if p["project_id"] not in (None, "", 0) and proj is None:
            return _err("Project not found", project="invalid")
        new["project_id"] = proj["id"] if proj else None
    if "inventory" in p or "inventory_id" in p:
        ref = p.get("inventory_id", p.get("inventory"))
        inv = inventory_by(state, ref) if ref not in (None, "", 0) else None
        if ref not in (None, "", 0) and inv is None:
            return _err("Inventory not found", inventory="invalid")
        new["inventory_id"] = inv["id"] if inv else None
        new["inventory"] = inv["name"] if inv else ""
    if "credential_id" in p:
        cred = credential_by(state, p["credential_id"])
        if p["credential_id"] not in (None, "", 0) and (cred is None or cred.get("kind") != "Machine"):
            return _err("Credential must be a Machine credential.", credential="invalid")
        new["credential_id"] = cred["id"] if cred else None
    if "vault_credential_ids" in p:
        ids = []
        for cid in p["vault_credential_ids"] or []:
            c = credential_by(state, cid)
            if c is None or c.get("kind") != "Vault":
                return _err("Vault credentials must be of the Vault type.", vault_credential="invalid")
            ids.append(c["id"])
        new["vault_credential_ids"] = ids
    if "survey_spec" in p:
        spec = p["survey_spec"] or {}
        questions = spec.get("spec", []) if isinstance(spec, dict) else None
        if not isinstance(questions, list):
            return _err("Survey spec must have a 'spec' list.", survey_spec="invalid")
        seen = set()
        for q in questions:
            var = str((q or {}).get("variable") or "").strip()
            if not var or var in seen or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", var):
                return _err(f"Survey question variable '{var}' is missing, duplicated or not a valid name.", survey_spec="invalid")
            seen.add(var)
            if (q.get("type") or "text") not in ("text", "textarea", "password", "integer", "float", "multiplechoice", "multiselect"):
                return _err(f"Survey question '{var}' has an unknown type.", survey_spec="invalid")
        new["survey_spec"] = {"name": str(spec.get("name") or ""), "description": str(spec.get("description") or ""),
                              "spec": [dict(q) for q in questions]}
    if creating:
        state.setdefault("job_templates", []).append(new)
    else:
        jt.clear()
        jt.update(new)
    _event(state, f"Job template {new['name']} {'created' if creating else 'saved'}", "success")
    _activity(state, "Created job template" if creating else "Saved job template", new["name"])
    return {"ok": True, "message": f"Job template {new['name']} {'created' if creating else 'saved'}", "template_id": new["id"]}


def _refuse(msg: str) -> dict:
    return _err(msg)


def apply(state: dict, action: str, p: dict) -> dict | None:
    """Handle a graded-session action; None means "not mine" and the legacy handlers run."""
    if action == "sync_project":
        proj = project_by(state, p.get("project_id"))
        if proj is None:
            return _err("Project not found")
        res = sync_project(state, proj)
        _event(state, res.get("message") or res.get("error", ""), "success" if res["ok"] else "error")
        _activity(state, "Synced project", proj["name"])
        return res
    if action == "launch_template":
        return launch(state, p)
    if action == "relaunch_job":
        src = next((j for j in state.get("jobs") or [] if str(j.get("id")) == str(p.get("job_id")) and j.get("graded_job")), None)
        if src is None:
            return _err("Job not found")
        return launch(state, {"template_id": src["template_id"]}, relaunch=src)
    if action == "cancel_job":
        running = [j for j in state.get("jobs") or [] if str(j.get("id")) == str(p.get("job_id")) and j.get("graded_job") and not finished(j)]
        if not running:
            return _err("That job is not running, so there is nothing to cancel")
        for j in running:
            j["status"] = "canceled"
            j.pop("pending_nodes", None)
            _event(state, f"Job {j['name']} canceled", "warning")
        return {"ok": True, "message": "Job canceled"}
    table = {"project_update": _action_project_update, "project_commit_file": _action_project_commit,
             "inventory_variables": _action_inventory_vars, "group_save": _action_group_save, "group_delete": _action_group_delete,
             "host_save": _action_host_save, "host_create": _action_host_create, "host_delete": _action_host_delete,
             "credential_save": _action_credential_save, "template_save": _action_template_save}
    if action in table:
        return table[action](state, p)
    if action == "create_host":
        return _action_host_create(state, p)
    if action == "toggle_host":
        h = host_by(state, p.get("host_id"))
        if h is None:
            return _err("Host not found")
        h["enabled"] = not h.get("enabled", True)
        return {"ok": True, "message": f"Host {h['name']} {'enabled' if h['enabled'] else 'disabled'}"}
    if action in ("create_credential",):
        return _action_credential_save(state, {"name": p.get("name"), "kind": {"machine": "Machine", "vault": "Vault", "scm": "Source Control",
                                                                                 "source control": "Source Control"}.get(str(p.get("kind")).lower(), p.get("kind"))})
    if action == "create_template":
        return _action_template_save(state, {"name": p.get("name"), "playbook": p.get("playbook") or ""})
    if action == "create_project":
        return _err("Add projects from the Projects page form (name, SCM URL, branch, credential).") if not p.get("scm_url") else _create_project(state, p)
    if action == "create_inventory":
        name = str(p.get("name") or "").strip()
        if not name or any(i["name"] == name for i in state.get("inventories") or []):
            return _err("Inventory name is required and must be unique.")
        state.setdefault("inventories", []).append({"id": _next_id(state.get("inventories") or []), "name": name, "hosts": 0, "sources": 0,
                                                    "variables": {}, "groups": {}})
        return {"ok": True, "message": f"Inventory {name} created"}
    if action in ("attach_credential", "install_awx", "edit_playbook", "edit_requirements", "audit_requirements"):
        return _refuse("This lab is graded on real controller state. One-click fixes are disabled: edit the project in source control, "
                       "the job template or the credentials yourself.")
    from . import awx_ext
    return awx_ext.apply(state, action, p)


def _create_project(state: dict, p: dict) -> dict:
    name = str(p.get("name") or "").strip()
    if not name or any(x["name"] == name for x in state.get("projects") or []):
        return _err("Project name is required and must be unique.")
    pid = _next_id(state.get("projects") or [])
    proj = {"id": pid, "name": name, "scm_type": "git", "scm_url": str(p.get("scm_url") or "").strip(), "scm_branch": str(p.get("scm_branch") or "").strip(),
            "scm_credential_id": p.get("scm_credential_id") or None, "scm_update_on_launch": False, "status": "pending", "revision": None,
            "files": {}, "playbooks": [], "requirements": ""}
    state.setdefault("projects", []).append(proj)
    return {"ok": True, "message": f"Project {name} created — sync it", "project_id": pid}
