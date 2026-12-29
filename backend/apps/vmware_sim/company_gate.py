"""What the company imposes on every console's actions, applied where their routes are declared.

* Accounts. Signing in with a directory account (the lab's Active Directory) that is disabled or locked is refused,
  and so is anything such an account does after it is disabled or locked. A member of a read-only group may look but
  not change. Accounts the directory does not know are the console's own and are not affected.
* Hosting. Stand-alone applications run on a company machine; while that machine is down they cannot be used, and
  what is done in them is put on the environment's event feed.
"""
from __future__ import annotations

import functools
import json
import re

from django.http import JsonResponse

from apps.labs.provisioner.simulation import company_env, sim_store

LOGINS = "console_logins"
# console -> the company machine its service runs on.
HOSTED = {
    "peoplesoft": "db-prod-01", "mesh": "app-prod-01", "otel": "monitor-prod-01", "cicd": "app-prod-01",
    "secops": "app-prod-01", "nmap": "monitor-prod-01", "wireshark": "monitor-prod-01",
}
_READ_ONLY_GROUP = re.compile(r"read.?only|auditors?|viewers?", re.I)
_READS = re.compile(r"^(login|logout|sign_?in|sign_?out|select|view|list|get|show|describe|refresh|search|filter|inspect)")

sim_store.register(LOGINS, prefix=LOGINS, ttl=4 * 3600)


def account_refusal(env_id, user: str, action: str) -> str:
    account = company_env.directory_user(env_id, user)
    if not account:
        return ""
    if not account["enabled"] or account["locked"]:
        return f"Sign-in failed: the directory account {account['name']} is {'locked' if account['locked'] else 'disabled'}"
    if not _READS.match(action) and any(_READ_ONLY_GROUP.search(g) for g, _ in account["groups"]):
        return f"Permission denied: {account['name']} is in a read-only directory group"
    return ""


def _signed_in(env_id, console: str) -> str:
    return (sim_store.load(str(env_id), LOGINS) or {}).get(console, "")


def _remember(env_id, console: str, user: str) -> None:
    logins = dict(sim_store.load(str(env_id), LOGINS) or {})
    logins[console] = user
    sim_store.save(str(env_id), LOGINS, logins)


def _refuse(message: str, status: int = 403):
    return JsonResponse({"ok": False, "error": message}, status=status)


def guard(view, console: str):
    """``view`` is a console's action route. ``console`` is its name in the URL ("" for vSphere)."""

    @functools.wraps(view)
    def gated(request, *args, **kwargs):
        env_id = kwargs.get("session_id")
        try:
            body = json.loads(request.body or b"{}")
            action = str(body.get("action") or "")
            payload = body.get("payload") if isinstance(body.get("payload"), dict) else {}
        except (ValueError, AttributeError, UnicodeDecodeError):
            return view(request, *args, **kwargs)
        signing_in = action == "login"
        user = str(payload.get("user") or payload.get("username") or "") if signing_in else _signed_in(env_id, console)
        refusal = account_refusal(env_id, user, action) if user else ""
        if refusal:
            return _refuse(refusal)
        host = HOSTED.get(console)
        down = company_env.outage(env_id, host) if host else None
        if down:
            return _refuse(f"{console} runs on {host}, which cannot be reached: {down['reason']}", 503)
        response = view(request, *args, **kwargs)
        if signing_in and company_env.directory_user(env_id, user):
            # A console with no sign-in of its own still takes a directory account.
            if response.status_code == 400:
                response = JsonResponse({"ok": True, "message": f"Signed in as {user}"})
            if response.status_code == 200:
                _remember(env_id, console, user)
        elif signing_in and user and response.status_code == 200:
            _remember(env_id, console, user)
        if host and not signing_in and response.status_code == 200 and not _READS.match(action):
            from apps.labs.provisioner.simulation.server_identity import publish_event

            publish_event(str(env_id), "service.action", {"engine": console, "kind": "service", "name": host,
                                                          "status": action, "previous": ""})
        return response

    return gated


def guard_all(patterns) -> None:
    """Gate every per-session action route in a urlpatterns list."""
    for pattern in patterns:
        route = str(pattern.pattern)
        if route.endswith("sessions/<uuid:session_id>/action/"):
            console = route.split("sessions/")[0].strip("/")
            pattern.callback = guard(pattern.callback, console)
