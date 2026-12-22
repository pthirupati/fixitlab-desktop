"""Fixture builders and predicate helpers shared by the graded AWX labs."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

from . import awx_runner
from .awx_ops import fp, pwfp, jobs_of, finished, project_by, template_by, credential_by, inventory_by, now_iso

PLATFORM_URL = "https://git.fixitlab.local/platform/webapp-playbooks.git"
INFRA_URL = "https://git.fixitlab.local/platform/infra-playbooks.git"

# Key fingerprints. The private halves exist nowhere; a credential "holds" a key when its fingerprint is authorised on a node.
KEY_OPS = fp("ops-ansible-2026")
KEY_OLD = fp("ops-ansible-2023-revoked")
KEY_DEPLOY = fp("svc-deploy-2026")
TOKEN_DEPLOY = fp("gitlab-deploy-bot-token")
TOKEN_OLD = fp("gitlab-deploy-bot-token-revoked")
# Vault passwords and sudo passwords are fixtures for a training model; they are never shown or returned by the API.
VAULT_PROD = "fx-" + "vault-" + "prod-7"
VAULT_LEGACY = "fx-" + "vault-" + "legacy-1"
SUDO_DEPLOY = "fx-" + "sudo-" + "deploy-3"
SUDO_OTHER = "fx-" + "sudo-" + "other-9"


def node(name: str, ip: str, *, repo: dict | None = None, packages: dict | None = None, services: dict | None = None,
         files: dict | None = None, users: dict | None = None, facts: dict | None = None, reachable: bool = True,
         ssh_users: dict | None = None) -> dict:
    return {
        "name": name, "fqdn": f"{name}.fixitlab.local", "ip": ip, "reachable": reachable,
        "facts": {"os_family": "RedHat", "distribution": "Rocky", "major": 9, "hostname": name, "mem_mb": 7821, **(facts or {})},
        "ssh_users": ssh_users if ssh_users is not None else {
            "ansible": {"authorized_fps": [KEY_OPS], "sudo": "nopasswd"},
            "deploy": {"authorized_fps": [KEY_DEPLOY], "sudo": "password", "sudo_password_fp": pwfp(SUDO_DEPLOY)},
        },
        "repo": {"nginx": "1.24.0", "chrony": "4.5", "webapp": "2.4.1", "firewalld": "1.3.4", **(repo or {})},
        "packages": dict(packages or {}), "services": copy.deepcopy(services or {}), "files": copy.deepcopy(files or {}),
        "users": copy.deepcopy(users or {}), "dirs": [], "reboots": 0,
    }


def service(state: str = "stopped", enabled: bool = False, conf_hash: str | None = None) -> dict:
    return {"state": state, "enabled": enabled, "running_hash": conf_hash, "restarts": 0}


def sha(text: str) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()[:12]


def with_running(conf_path: str, content: str, *, enabled: bool = True) -> tuple[dict, dict]:
    """(files, service) for a unit that is running exactly the config on disk."""
    svc = service("running", enabled, sha(content))
    svc["running_conf"] = content
    return {conf_path: {"content": content, "mode": "0644", "owner": "root"}}, svc


def repo(files: dict[str, str], *, private: bool = False, keys: list[str] | None = None, rev: str = "a1b2c3d",
         default: str = "main", extra_branches: dict | None = None) -> dict:
    branches = {default: {"rev": rev, "files": dict(files)}}
    branches.update(extra_branches or {})
    return {"private": private, "deploy_keys": keys or [], "default_branch": default, "branches": branches}


def credential(cid: int, name: str, kind: str, *, username: str = "", fingerprint: str = "", vault_id: str = "", secrets: dict | None = None) -> dict:
    return {"id": cid, "name": name, "kind": kind, "username": username, "fingerprint": fingerprint, "vault_id": vault_id,
            "secrets": dict(secrets or {})}


def host(hid: str, name: str, inventory: str, groups: list[str] | None = None, vars_: dict | None = None, source: str = "Static") -> dict:
    return {"id": hid, "name": name, "inventory": inventory, "enabled": True, "status": "ok", "source": source, "ip": "",
            "groups": list(groups or []), "vars": dict(vars_ or {})}


def inventory(iid: int, name: str, groups: dict[str, dict] | None = None, variables: dict | None = None) -> dict:
    return {"id": iid, "name": name, "hosts": 0, "sources": 0, "variables": dict(variables or {}),
            "groups": {g: {"vars": dict((s or {}).get("vars") or {}), "children": list((s or {}).get("children") or [])} for g, s in (groups or {}).items()}}


def project(pid: int, name: str, url: str, branch: str = "", cred: int | None = None, *, synced_from: dict | None = None,
            update_on_launch: bool = False) -> dict:
    p = {"id": pid, "name": name, "scm_type": "git", "scm_url": url, "scm_branch": branch, "scm_credential_id": cred,
         "scm_update_on_launch": update_on_launch, "status": "pending", "revision": None, "files": {}, "playbooks": [], "requirements": "",
         "last_error": ""}
    return p


def template(tid: int, name: str, project_id: int | None, playbook: str, inventory_name: str, inventory_id: int | None, *,
             credential_id: int | None = None, become: bool = False, **extra: Any) -> dict:
    jt = {"id": tid, "name": name, "project_id": project_id, "playbook": playbook, "inventory": inventory_name, "inventory_id": inventory_id,
          "credential_id": credential_id, "vault_credential_ids": [], "become_enabled": become, "status": "never", "job_type": "run",
          "verbosity": 0, "extra_vars": "", "limit": "", "job_tags": "", "skip_tags": "", "diff_mode": False, "survey_enabled": False,
          "survey_spec": {}}
    jt.update(extra)
    return jt


def reset(state: dict, *, nodes: dict, inventories: list, hosts: list, credentials: list, projects: list, templates: list,
          remote: dict, goal: dict, sync: list[int] | None = None) -> None:
    """Replace the legacy seed with a graded world. `sync` lists project ids that start already synced to their remote head."""
    state.update({
        "nodes": nodes, "inventories": inventories, "hosts": hosts, "credentials": credentials, "projects": projects,
        "job_templates": templates, "scm_remote": remote, "jobs": [], "schedules": [], "playbooks": {}, "broken": {}, "goal": goal,
        "installed_roles": {}, "installed_collections": {}, "converged": {}, "events": [],
        "workflows": [], "workflow_jobs": [], "notification_templates": [], "notifications_sent": [], "rbac": {"users": [], "teams": [], "assignments": []},
        "clock": "2026-10-26T09:00:00Z",
        "activity": [{"id": "a0", "time": now_iso(), "user": "admin", "action": "Opened the controller", "object": "AWX"}],
    })
    for inv in inventories:
        inv["hosts"] = len([h for h in hosts if h["inventory"] == inv["name"]])
    state["baseline"] = {n: list(_snap(v)) for n, v in nodes.items()}
    state["pristine"] = copy.deepcopy(nodes)       # grader-private: lets a lab replay a playbook on the untouched fleet
    from . import awx_ops
    for pid in sync or []:
        proj = project_by(state, pid)
        awx_ops.sync_project(state, proj)


# ── predicate helpers ──────────────────────────────────────────────────────────────────────────

def nd(state: dict, name: str) -> dict:
    return (state.get("nodes") or {}).get(name) or {}


def conf(state: dict, name: str, path: str) -> str:
    return ((nd(state, name).get("files") or {}).get(path) or {}).get("content", "")


def svc(state: dict, name: str, unit: str) -> dict:
    return (nd(state, name).get("services") or {}).get(unit) or {}


def svc_current(state: dict, name: str, unit: str, path: str) -> bool:
    s = svc(state, name, unit)
    return s.get("state") == "running" and s.get("running_hash") == sha(conf(state, name, path)) and bool(conf(state, name, path))


def done_jobs(state: dict, template_id: Any = None) -> list[dict]:
    return [j for j in jobs_of(state, template_id) if finished(j)]


def ok_jobs(state: dict, template_id: Any = None, *, check: bool | None = None) -> list[dict]:
    out = [j for j in done_jobs(state, template_id) if j.get("finish_status") == "successful"]
    if check is not None:
        out = [j for j in out if bool(j.get("check_mode")) == check]
    return out


def jt_named(state: dict, name: str) -> dict:
    return next((t for t in state.get("job_templates") or [] if t.get("name") == name), {})


def jt_for_playbook(state: dict, playbook: str) -> dict:
    return next((t for t in state.get("job_templates") or [] if t.get("playbook") == playbook), {})


def job_text(job: dict) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", "\n".join(job.get("stdout_plan") or []))


def yaml_tasks(text: str) -> list[dict]:
    """Every task dict (blocks flattened) from a playbook's YAML, parsed — never string-searched."""
    try:
        data = awx_runner.parse_yaml(text, "pb")
    except awx_runner.PlayError:
        return []
    out: list[dict] = []

    def walk(items: Any) -> None:
        for t in items if isinstance(items, list) else []:
            if not isinstance(t, dict):
                continue
            if "block" in t or "rescue" in t or "always" in t:
                for k in ("block", "rescue", "always"):
                    walk(t.get(k))
            else:
                out.append(t)
    for play in data if isinstance(data, list) else []:
        if isinstance(play, dict):
            for k in ("pre_tasks", "tasks", "post_tasks", "handlers"):
                walk(play.get(k))
    return out


def yaml_plays(text: str) -> list[dict]:
    try:
        data = awx_runner.parse_yaml(text, "pb")
    except awx_runner.PlayError:
        return []
    return [p for p in data if isinstance(p, dict)] if isinstance(data, list) else []


def yaml_parses(text: str) -> bool:
    try:
        return awx_runner.parse_yaml(text, "pb") is not None
    except awx_runner.PlayError:
        return False


def has_key_anywhere(text: str, key: str) -> bool:
    return any(key in t and t[key] not in (False, None, "no", "false") for t in yaml_tasks(text)) or \
        any(key in p and p[key] not in (False, None) for p in yaml_plays(text))


def _snap(node_: dict) -> tuple:
    return (dict(node_.get("packages") or {}), {k: v.get("content") for k, v in (node_.get("files") or {}).items()},
            {k: v.get("state") for k, v in (node_.get("services") or {}).items()}, dict(node_.get("users") or {}), node_.get("reboots", 0),
            dict(node_.get("cron") or {}), dict(node_.get("groups") or {}), dict(node_.get("firewalld") or {}), dict(node_.get("sysctl") or {}),
            (node_.get("facts") or {}).get("hostname"))


def untouched(state: dict, names: list[str]) -> tuple[bool, str]:
    """True while the named nodes still hold exactly their seeded packages, files, services, users and boot count."""
    base = state.get("baseline") or {}
    for n in names:
        if n in base and json.loads(json.dumps(_snap(nd(state, n)))) != base[n]:
            return False, f"{n} was changed — only the hosts in scope may be touched"
    return True, ""
