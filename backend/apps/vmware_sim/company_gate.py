"""What the company imposes on every console's actions, applied where their routes are declared.

* Accounts. Signing in with a directory account (the lab's Active Directory) that is disabled or locked is refused,
  and so is anything such an account does after it is disabled or locked. What a directory account may do follows its
  groups (``company_roles``). Accounts the directory does not know are the console's own and are not affected.
* Hosting. Stand-alone applications run on a company machine; while it cannot be reached (``company_net``: power,
  network link, DNS, distributed firewall) they cannot be used, and what is done in them is put on the event feed.
"""
from __future__ import annotations

import functools
import json
import logging
import re

from django.http import JsonResponse

from apps.itsm import policy
from apps.labs.provisioner.simulation import company_env, sim_store
from apps.progress import attempts

from . import company_net, company_roles, fabric_k8s

logger = logging.getLogger(__name__)

LOGINS = "console_logins"
# console -> the company machine its service runs on.
HOSTED = {app: host for app, (host, _, _) in company_net.APPS.items() if app != "prompt"}
# Consoles that manage a daemon on a company machine: only that machine being down stops them (no name or HTTP service).
DAEMONS = {"docker": "app-prod-01"}
_READS = re.compile(r"^(login|logout|sign_?in|sign_?out|select|view|list|get|show|describe|refresh|search|filter|inspect)")

sim_store.register(LOGINS, prefix=LOGINS, ttl=4 * 3600)


def account_refusal(env_id, user: str, action: str, console: str = "", payload: dict | None = None) -> str:
    account = company_env.directory_user(env_id, user)
    if not account:
        return ""
    name, groups = account["name"], [g for g, _ in account["groups"]]
    if not account["enabled"] or account["locked"]:
        return f"Sign-in failed: the directory account {name} is {'locked' if account['locked'] else 'disabled'}"
    if action == "login":
        return ""
    read_only = any(company_roles.READ_ONLY_GROUP.search(g) for g in groups)
    if console not in company_roles.PLATFORMS:  # an application: only the read-only groups limit it
        return f"Permission denied: {name} is in a read-only directory group" if read_only and not _READS.match(action) else ""
    role = company_roles.role_of(console, groups)
    platform = company_roles.PLATFORMS[console][0]
    if console == "k8s" and action == "kubectl":
        return company_roles.kubectl_refusal(role, name, str((payload or {}).get("line") or ""))
    if role == "viewer" and not _READS.match(action):
        why = "is in a read-only directory group" if read_only else f"has no {platform} role in the directory (read-only)"
        return f"Permission denied: {name} {why}"
    if role == "operator" and company_roles.privileged(action, payload or {}):
        return f"Permission denied: {name} is a {platform} operator; this needs a {platform} administrator"
    return ""


def _signed_in(env_id, console: str) -> str:
    return (sim_store.load(str(env_id), LOGINS) or {}).get(console, "")


def _remember(env_id, console: str, user: str) -> None:
    logins = dict(sim_store.load(str(env_id), LOGINS) or {})
    logins[console] = user
    sim_store.save(str(env_id), LOGINS, logins)


def _refuse(message: str, status: int = 403):
    return JsonResponse({"ok": False, "error": message}, status=status)


def _sign_out(env_id, console: str, response):
    """``logout`` leaves the directory account in every console, including those with no sign-out of their own."""
    error = (getattr(response, "data", None) or {}).get("error") if response.status_code == 400 else ""
    if response.status_code not in (200, 400) or error == "Lab session not running":
        return response
    if _signed_in(env_id, console):
        _remember(env_id, console, "")
    return response if response.status_code == 200 else JsonResponse({"ok": True, "message": "Signed out"})


def viewing(view, console: str):
    """A console's state route: a directory account disabled or locked since it signed in sees nothing."""

    @functools.wraps(view)
    def seen(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        if request.method != "GET" or response.status_code != 200:
            return response  # authentication and ownership are the view's, and it has answered
        env_id = kwargs.get("session_id")
        user = _signed_in(env_id, console)
        refusal = account_refusal(env_id, user, "view", console) if user else ""
        if refusal:
            return JsonResponse({"ok": False, "error": refusal, "code": "directory_account_refused"}, status=403)
        return response

    return seen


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
        if action in ("logout", "sign_out"):  # before the refusal: a disabled account must still be able to leave
            return _sign_out(env_id, console, view(request, *args, **kwargs))
        signing_in = action == "login"
        user = str(payload.get("user") or payload.get("username") or "") if signing_in else _signed_in(env_id, console)
        refusal = account_refusal(env_id, user, action, console, payload) if user else ""
        if refusal:
            return _refuse(refusal)
        kinds = policy.classify_action(console or "vmware", action, payload)
        if console == "windows" and action == "powershell":
            from apps.itsm.product_labs import cmdlet_classes

            kinds += [k for k in cmdlet_classes(str(payload.get("command") or "")) if k not in kinds]
        if kinds:
            from apps.itsm.change import require

            target = next((str(payload[k]) for k in ("vm_name", "name", "host", "hostname", "node", "ci") if payload.get(k)), "")
            held = require(env_id, kinds, target)
            if held:
                return _refuse(held, 400)
        host = HOSTED.get(console)
        if host:
            company_net.note_use(env_id, console)
        unreachable = company_net.reach(env_id, console) if host else ""
        if unreachable:
            return _refuse(f"{console} runs on {host}, which cannot be reached: {unreachable}", 503)
        daemon = DAEMONS.get(console)
        down = company_env.outage(env_id, daemon) if daemon else None
        if down:
            return _refuse(f"Cannot connect to the Docker daemon on {daemon}: {down['reason']}", 503)
        response = view(request, *args, **kwargs)
        if env_id and response.status_code == 200 and not _READS.match(action):
            attempts.record_action(env_id, console, action, payload)
        if signing_in and company_env.directory_user(env_id, user):
            # A console with no sign-in of its own still takes a directory account.
            if response.status_code == 400 and (getattr(response, "data", None) or {}).get("error") != "Lab session not running":
                response = JsonResponse({"ok": True, "message": f"Signed in as {user}"})
            if response.status_code == 200:
                _remember(env_id, console, user)
        elif signing_in and user and response.status_code == 200:
            _remember(env_id, console, user)
        if host and not signing_in and response.status_code == 200 and not _READS.match(action):
            from apps.labs.provisioner.simulation.server_identity import publish_event

            publish_event(str(env_id), "service.action", {"engine": console, "kind": "service", "name": host,
                                                          "status": action, "previous": ""})
        if console in fabric_k8s.SOURCES and not signing_in and response.status_code == 200 and not _READS.match(action):
            fabric_k8s.note_deploy(env_id, console)
            _mirror(env_id)
        if console == "k8s" and not signing_in and response.status_code == 200 and not _READS.match(action):
            _mirror(env_id)  # writes a change to a CI/CD or mesh Deployment back to the console that owns it
        return response

    return gated


def _mirror(env_id) -> bool:
    try:
        return fabric_k8s.mirror(env_id)
    except Exception:  # a console must not fail because another could not be brought up to date
        logger.warning("could not mirror deployments of %s to the cluster", env_id, exc_info=True)
        return False


def access_lists(view, console: str):
    """A console's state route: the directory's platform groups are listed in its access control before it answers."""

    @functools.wraps(view)
    def listed(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        if request.method == "GET" and response.status_code == 200:
            env_id = kwargs.get("session_id")
            changed = company_roles.project(env_id, console)
            if console == "k8s":
                changed = _mirror(env_id) or changed
            if changed:
                response = view(request, *args, **kwargs)
        return response

    return listed


def guard_all(patterns) -> None:
    """Gate every per-session action route in a urlpatterns list."""
    for pattern in patterns:
        route = str(pattern.pattern)
        if "sessions/<uuid:session_id>/" not in route:
            continue
        console = route.split("sessions/")[0].strip("/")
        if route.endswith("sessions/<uuid:session_id>/action/"):
            pattern.callback = guard(pattern.callback, console)
        elif route.endswith("sessions/<uuid:session_id>/"):
            listed = access_lists(pattern.callback, console) if console in company_roles.PLATFORMS else pattern.callback
            pattern.callback = viewing(listed, console)
