"""Who the learner is on their own cluster: the cluster's administrator, or an account of the company directory of one
of their running labs, whose role follows its groups (``company_roles``).

Signing in is the learner's own choice and lapses when that lab ends, so no lab changes the workspace by itself.
"""
from __future__ import annotations

from apps.labs.models import LabSession
from apps.labs.provisioner.simulation import company_env, sim_store

from . import company_roles

# Workspace actions that only read.
_READ_ACTIONS = ("get_manifest", "read_manifest", "http_request", "login")


def who(user, entry: dict) -> dict | None:
    """{user, role, groups, session_id} of the signed-in directory account, or None for the cluster administrator."""
    identity = entry.get("identity")
    if not identity:
        return None
    sid = identity["session_id"]
    if not LabSession.objects.filter(pk=sid, user=user, status__in=sim_store.ACTIVE_LAB_STATUSES).exists():
        entry.pop("identity")
        return None
    account = company_env.directory_user(sid, identity["user"])
    if not account:  # deleted from the directory: nothing is left to it
        return {**identity, "role": "viewer", "groups": [], "disabled": True}
    groups = [g for g, _ in account["groups"]]
    return {**identity, "role": company_roles.role_of("k8s", groups), "groups": groups,
            "disabled": not account["enabled"] or account["locked"]}


def sign(user, entry: dict, action: str, payload: dict) -> dict:
    if action == "sign_out":
        entry.pop("identity", None)
        return {"ok": True, "message": "Signed out: you are the cluster administrator again"}
    sid, name = str(payload.get("session_id") or ""), str(payload.get("user") or "").strip()
    try:
        running = LabSession.objects.filter(pk=sid, user=user, status__in=sim_store.ACTIVE_LAB_STATUSES).exists()
    except (ValueError, TypeError, LabSession.DoesNotExist):
        running = False
    except Exception:  # not a session id at all
        running = False
    account = company_env.directory_user(sid, name) if running else None
    if not account:
        return {"ok": False, "error": "No such account in the directory of a running lab of yours"}
    refused = company_env.login_refusal(sid, name)
    if refused:
        return {"ok": False, "error": f"Sign-in failed: {refused}"}
    entry["identity"] = {"session_id": sid, "user": account["name"]}
    return {"ok": True, "message": f"Signed in as {account['name']} ({who(user, entry)['role']})"}


def refusal(user, entry: dict, line: str | None, action: str = "kubectl") -> str:
    """Why the signed-in account may not do this, or ""."""
    identity = who(user, entry)
    if not identity or identity["role"] == "admin" and not identity["disabled"]:
        return ""
    if identity["disabled"]:
        return f"error: You must be logged in to the server (Unauthorized): the account {identity['user']} is disabled"
    if action == "kubectl":
        return company_roles.kubectl_refusal(identity["role"], identity["user"], line or "")
    if action in _READ_ACTIONS:
        return ""
    if identity["role"] == "operator" and not company_roles.privileged(action, {}) and not action.endswith("_cluster"):
        return ""
    return f"Forbidden: {identity['user']} has the {identity['role']} role from the directory"
