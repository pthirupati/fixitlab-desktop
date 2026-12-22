"""Registry of vSphere console operations implemented outside `engine._apply_action`.

A handler is `fn(state, payload, ctx) -> dict | None` (`{"ok": True, "message": ...}` or `{"ok": False, "error": ...}`).
`dispatch` runs it against the session's state, records the standard event and recent task, and the engine saves the
session when the result is ok. A handler may return None to decline, which lets the legacy `engine` handler for the same action run. A handler never saves by itself, and raising for malformed input is fine: the engine's
`apply_action` wrapper turns it into a readable refusal and nothing is persisted.

Register with `@operation("action_name", task="vSphere task name")`. Handlers are real vSphere operations (they
validate and have consequences); the lab framework in `vmware_labs` only reads the resulting inventory.
"""

from __future__ import annotations

from typing import Callable

Handler = Callable[[dict, dict, "Ctx"], dict]
OPERATIONS: dict[str, list[tuple[Handler, str | None]]] = {}  # several families may chain on one action


class Ctx:
    """Helpers a handler uses: event/task logging and inventory lookups."""

    def __init__(self, state: dict):
        self.state = state

    def event(self, message: str, severity: str = "info", entity: str = "") -> None:
        from .engine import _event
        self.state.setdefault("events", []).append(_event(message, severity, entity))

    def task(self, name: str, target: str) -> None:
        from .engine import _task
        self.state.setdefault("recent_tasks", []).insert(0, _task(name, target))

    def host(self, payload: dict) -> dict | None:
        return next((h for h in self.state.get("hosts", [])
                     if h.get("id") == payload.get("host_id") or h.get("name") == payload.get("host_name")), None)

    def vm(self, payload: dict) -> dict | None:
        return next((v for v in self.state.get("vms", [])
                     if v.get("id") == payload.get("vm_id") or v.get("name") == payload.get("vm_name")), None)

    def datastore(self, payload: dict) -> dict | None:
        return next((d for d in self.state.get("datastores", [])
                     if d.get("id") == payload.get("datastore_id") or d.get("name") == payload.get("datastore")), None)


def operation(action: str, task: str | None = None):
    """Register a handler. Handlers for the same action are chained in registration order; a handler that does not
    apply to this session (for example a physics-only override on a legacy lab) returns None to defer to the next
    one, and finally to the engine's own handler."""
    def wrap(fn: Handler) -> Handler:
        OPERATIONS.setdefault(action, []).append((fn, task))
        return fn
    return wrap


# A guard sees EVERY action before it runs (registered or legacy) and may refuse it: `fn(state, action, payload, ctx)`
# returns `{"ok": False, "error": ...}` to refuse, or None to let the action proceed. Guards must be cheap and must
# return None for sessions that are not theirs (check a state flag first).
GUARDS: list[Callable[[dict, str, dict, "Ctx"], dict | None]] = []


def dispatch(entry: dict, action: str, payload: dict) -> dict | None:
    """Run a registered operation, or return None when the action is not one of ours."""
    state = entry["state"]
    ctx = Ctx(state)
    for guard in GUARDS:
        refusal = guard(state, action, payload, ctx)
        if refusal is not None:
            return refusal
    for fn, task_name in OPERATIONS.get(action, ()):
        result = fn(state, payload, ctx)
        if result is None:
            continue  # this handler declined (e.g. not a physics session): try the next, then the legacy engine handler
        if result.get("ok") and task_name:
            ctx.task(task_name, result.get("target") or "")
        return result
    return None
