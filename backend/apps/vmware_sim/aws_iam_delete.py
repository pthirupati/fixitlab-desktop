"""IAM deletes and their preconditions.

The API (CLI, SDK) refuses to delete an identity or a policy while anything is still attached to it; the IAM console
removes the attachments itself. A caller of the API sends ``api``.
"""
from __future__ import annotations

from .aws_lab_ops import GRADED_REFUSAL

_HOLDERS = ("iamUsers", "iamGroups", "iamRoles")


def _no(error: str) -> dict:
    return {"ok": False, "error": error}


def _named(state: dict, key: str, name) -> dict | None:
    return next((r for r in state.get(key) or [] if r.get("name") == name), None)


def apply(state: dict, action: str, payload: dict) -> dict | None:
    """The result of an action handled here, or None to let the engine carry on."""
    name, api = payload.get("name"), payload.get("api")
    if action == "delete_login_profile":
        user = _named(state, "iamUsers", name)
        if not user or not user.get("consoleAccess"):
            return _no(f"NoSuchEntity: Login Profile for User {name} cannot be found.")
        user["consoleAccess"] = False
        return {"ok": True, "message": "DeleteLoginProfile succeeded"}
    if action == "delete_iam_user":
        user = _named(state, "iamUsers", name)
        held = user and any(user.get(k) for k in ("accessKeys", "policies", "inlinePolicies", "groups"))
        if api and user and not held and user.get("consoleAccess"):
            return _no("DeleteConflict: Cannot delete entity, must delete login profile first.")
        return None
    if action == "delete_iam_policy":
        holders = [row for key in _HOLDERS for row in state.get(key) or [] if name in (row.get("policies") or [])]
        if api and holders:
            return _no("DeleteConflict: Cannot delete a policy attached to entities.")
        for row in holders:
            row["policies"] = [p for p in row["policies"] if p != name]
        return None
    if action in ("delete_iam_role", "delete_iam_group"):
        if state.get("graded"):
            return _no(GRADED_REFUSAL)
        kind, key = ("role", "iamRoles") if action == "delete_iam_role" else ("group", "iamGroups")
        row = _named(state, key, name)
        if not row:
            return _no(f"NoSuchEntity: The {kind} with name {name} cannot be found.")
        if kind == "group" and (row.get("users") or any(name in (u.get("groups") or []) for u in state.get("iamUsers") or [])):
            return _no("DeleteConflict: Cannot delete entity, must remove users from group first.")
        if kind == "role" and any(i.get("iamRole") == name and i.get("state") != "terminated" for i in state.get("instances") or []):
            return _no("DeleteConflict: Cannot delete entity, must remove roles from instance profile first.")
        if row.get("policies"):
            return _no("DeleteConflict: Cannot delete entity, must detach all policies first.")
        if row.get("inlinePolicies"):
            return _no("DeleteConflict: Cannot delete entity, must delete policies first.")
        state[key] = [r for r in state[key] if r is not row]
        return {"ok": True, "message": f"Delete{kind.title()} succeeded"}
    return None
