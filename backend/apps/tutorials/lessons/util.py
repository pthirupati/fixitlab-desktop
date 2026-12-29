"""State predicates shared by lesson modules."""
from __future__ import annotations

from apps.labs.provisioner.simulation.lw_core import mode_of, node, owner_of, user_groups


def text_of(env, path: str) -> str | None:
    """Content of a regular file on the lesson machine, or None when there is no such file."""
    n = node(env.state, path)
    if not n or n.get("type") != "file":
        return None
    return n.get("content") or ""


def mode(env, path: str) -> str:
    return mode_of(env.state, path)


def group_of(env, path: str) -> str:
    return owner_of(env.state, path)[1]


def in_group(env, user: str, group: str) -> bool:
    return group in user_groups(env.state, user)[2]


def service_is(env, name: str, active: str | None = None, enabled: str | None = None) -> bool:
    svc = env.state.services.get(name)
    if svc is None:
        return False
    return (active is None or svc.active == active) and (enabled is None or svc.enabled == enabled)


def engine_task(console: str, *task_ids: str):
    """A task check that is the engine lab's own state check(s) for this lesson's console."""
    def check(env):
        for task_id in task_ids:
            done, detail = env.consoles[console].done(task_id)
            if not done:
                return False, detail
        return True, ""
    return check


def all_tasks(console: str):
    """A task check that passes when every check of the console's lab passes."""
    def check(env):
        tasks = env.consoles[console].tasks() or []
        for t in tasks:
            if not t["done"]:
                return False, t.get("detail") or t.get("text", "Not done yet.")
        return bool(tasks), "Not done yet."
    return check


def no_setup(env) -> None:
    """For lessons whose whole world is built by their console."""
