"""Shared helpers for the second generation of graded Ansible / AWX labs (awx_labs_play2, awx_labs_ctl2).

`world()` builds the usual lab world (Production inventory, infra-playbooks project, ops-ssh machine credential, one job template).
`replay()` runs the learner's committed playbook, with the template's current settings, on the UNTOUCHED fleet (the grader-private
`state["pristine"]` snapshot). It is how a lab judges a fix that cannot be seen in the live nodes because an earlier broken run already
changed them: the verdict is still a pure function of engine state (the playbook text, the inventory, the template, the fleet snapshot).
"""

from __future__ import annotations

import copy
from typing import Any

from . import awx_ops, awx_runner, awx_world as w
from .awx_labs_ctl import LIM_COMMON, _infra_repo, _project_of
from .awx_labs_play import _head, _latest_done, _no_ignore

__all__ = ["no_hiding", "LIM_COMMON", "world", "files_of", "replay", "latest_apply", "conf", "web_nodes", "plain_node", "_no_ignore", "_head", "_latest_done",
           "_project_of", "stray_check", "text_of", "plays_of", "tasks_of", "task_index", "jt1"]

WEB = ("web01", "web02", "web03")


def world(state: dict, *, files: dict, nodes: dict, specs: list[tuple], groups: dict, jt: dict, goal: dict, inv_vars: dict | None = None,
          creds: list | None = None, extra_jts: list | None = None, tmpl_creds: bool = True) -> None:
    inv = w.inventory(1, "Production", groups, inv_vars)
    hosts = [w.host(f"h{i + 1}", n, "Production", g, v) for i, (n, g, v) in enumerate(specs)]
    base = [w.credential(1, "ops-ssh", "Machine", username="ansible", fingerprint=w.KEY_OPS),
            w.credential(2, "gitlab-deploy-token", "Source Control", username="deploy-bot", fingerprint=w.TOKEN_DEPLOY)] + list(creds or [])
    jt = dict(jt)
    name, playbook = jt.pop("name"), jt.pop("playbook")
    templates = [w.template(1, name, 1, playbook, "Production", 1, credential_id=1, **jt)] + list(extra_jts or [])
    w.reset(state, nodes=nodes, inventories=[inv], hosts=hosts, credentials=base,
            projects=[w.project(1, "infra-playbooks", w.INFRA_URL, "", 2)], templates=templates,
            remote={w.INFRA_URL: _infra_repo(files)}, sync=[1], goal=goal)


def files_of(s: dict, pid: int = 1) -> dict:
    return _project_of(s, pid).get("files") or {}


def text_of(s: dict, path: str) -> str:
    return files_of(s).get(path, "")


def plays_of(s: dict, path: str) -> list[dict]:
    return w.yaml_plays(text_of(s, path))


def tasks_of(s: dict, path: str) -> list[dict]:
    """The top-level tasks of the first play, unflattened (blocks stay blocks)."""
    plays = plays_of(s, path)
    return [t for t in (plays[0].get("tasks") or []) if isinstance(t, dict)] if plays else []


def task_index(tasks: list[dict], pred) -> int | None:
    for i, t in enumerate(tasks):
        if pred(t):
            return i
    return None


def jt1(s: dict) -> dict:
    return awx_ops.template_by(s, 1) or {}


def conf(s: dict, node: str, path: str) -> str:
    return w.conf(s, node, path)


def latest_apply(s: dict, tid: int = 1, *, need_ok: bool = True) -> tuple[dict | None, str]:
    """The latest finished apply (not check) job, required to be successful and to have used the project's current head."""
    done = [j for j in w.done_jobs(s, tid) if not j.get("check_mode")]
    if not done:
        return None, "launch the job template once your fix is committed and synced"
    j = max(done, key=lambda x: x["id"])
    if need_ok and j.get("finish_status") != "successful":
        return None, f"the latest run failed: {(j.get('failure_reason') or 'see the job output').splitlines()[0]}"
    if j.get("project_revision") != _head(s):
        return None, "the latest run used an older checkout — sync the project, then run again"
    return j, ""


def web_nodes(names=WEB, *, base_ip: int = 11, db: bool = True, **kw) -> dict:
    out = {n: w.node(n, f"10.30.4.{base_ip + i}", **kw) for i, n in enumerate(names)}
    if db:
        out["db01"] = w.node("db01", "10.30.5.21")
    return out


def plain_node(name: str, ip: str, **kw) -> dict:
    return w.node(name, ip, **kw)


def replay(s: dict, tid: int = 1) -> dict:
    """Run the template's playbook (as committed and synced) on the pristine fleet and return the runner result. `nodes` is the end state."""
    jt = awx_ops.template_by(s, tid) or {}
    proj = awx_ops.project_by(s, jt.get("project_id")) or {}
    inv = awx_ops.inventory_by(s, jt.get("inventory_id")) or {}
    creds = [c for c in (awx_ops.credential_by(s, i) for i in jt.get("vault_credential_ids") or []) if c]
    try:
        extra = awx_ops.parse_vars_text(jt.get("extra_vars"))
    except ValueError:
        extra = {}
    tags = [t.strip() for t in str(jt.get("job_tags") or "").split(",") if t.strip()]
    skip = [t.strip() for t in str(jt.get("skip_tags") or "").split(",") if t.strip()]
    run = awx_runner.Run(playbook=jt.get("playbook", ""), files=proj.get("files") or {}, inv=awx_ops.build_inventory(s, inv) if inv else {"hosts": {}, "groups": {}, "vars": {}},
                         nodes=copy.deepcopy(s.get("pristine") or {}), machine=awx_ops.machine_view(awx_ops.credential_by(s, jt.get("credential_id"))),
                         vault_secrets=awx_runner.vault_secrets_from(creds), template_become=bool(jt.get("become_enabled")), limit=jt.get("limit") or "",
                         tags=tags, skip_tags=skip, extra_vars=extra, collections=set(proj.get("collections") or []))
    res = run.execute()
    res["pristine_nodes"] = s.get("pristine") or {}
    return res


def stray_check(res: dict, paths: list[str], hosts: list[str]) -> tuple[bool, str]:
    nodes = res.get("nodes") or {}
    for h in hosts:
        for p in paths:
            if p in ((nodes.get(h) or {}).get("files") or {}):
                return False, f"{h} ended up with {p}"
    return True, ""


def count_changed(res: dict, host: str) -> Any:
    return (res.get("recap") or {}).get(host, {}).get("changed")


def no_hiding(s: dict, playbook: str) -> tuple[bool, str]:
    """For labs where failed_when is the right tool: still refuse ignore_errors / ignore_unreachable and a failed_when that can never fail."""
    text = (files_of(s)).get(playbook, "")
    for key in ("ignore_errors", "ignore_unreachable"):
        if w.has_key_anywhere(text, key):
            return False, f"the playbook now uses {key}, which hides failures instead of fixing them"
    for t in w.yaml_tasks(text):
        if "failed_when" in t and t["failed_when"] in (False, "false", "no", "False"):
            return False, "failed_when: false means nothing can ever fail; say what a failure really is"
    return True, ""
