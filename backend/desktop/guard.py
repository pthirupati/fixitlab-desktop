"""Who may talk to the local engine.

The engine listens on loopback and runs learners' code, so "it is only local" is
not protection: any web page open in a browser can post to 127.0.0.1, and so can
any other program or user on the machine. Two checks close that:

1. Requests a browser labels as coming from somewhere else are refused.
2. When the desktop shell starts the engine it passes a random per-launch token,
   and only requests carrying it may use the API, media and websockets.
"""
import hmac
import os

from django.conf import settings
from django.http import JsonResponse

TOKEN_HEADER = "x-fixitlab-token"
PROTECTED = ("/api/", "/media/", "/ws/")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def refusal(method: str, path: str, host: str, origin: str, fetch_site: str, token: str) -> str:
    """Why this request must be refused, or "" to let it through."""
    protected = path.startswith(PROTECTED)
    if protected or method not in SAFE_METHODS:
        foreign = fetch_site == "cross-site" or (origin and origin.split("://", 1)[-1] != host)
        if foreign and origin not in getattr(settings, "DESKTOP_DEV_ORIGINS", ()):
            return "Cross-site requests are not allowed."
    expected = os.environ.get("FIXITLAB_LAUNCH_TOKEN", "")
    if expected and protected and not hmac.compare_digest(token.encode(), expected.encode()):
        return "This engine only answers the FixItLab app."
    return ""


class LocalGuardMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if getattr(settings, "DESKTOP_MODE", False):
            why = refusal(request.method, request.path, request.META.get("HTTP_HOST", ""),
                          request.META.get("HTTP_ORIGIN", ""), request.META.get("HTTP_SEC_FETCH_SITE", ""),
                          request.META.get("HTTP_X_FIXITLAB_TOKEN", ""))
            if why:
                return JsonResponse({"error": why}, status=403)
        return self.get_response(request)


class LocalGuardWebsocket:
    """The same checks for websocket connections, which bypass Django middleware."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if getattr(settings, "DESKTOP_MODE", False):
            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
            if refusal("GET", "/ws/", headers.get("host", ""), headers.get("origin", ""),
                       headers.get("sec-fetch-site", ""), headers.get(TOKEN_HEADER, "")):
                await send({"type": "websocket.close", "code": 4403})
                return
        await self.app(scope, receive, send)
