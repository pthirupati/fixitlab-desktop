"""The platform's inference gateway on port 4000: API keys, per-key requests per minute, routes with a fallback."""

from __future__ import annotations

import json

from .. import gpu_model as M
from .. import gpu_net as net
from . import objects as O

PORT = 4000


def key_value(S: dict, name: str) -> str:
    return "aip-" + M.h(S["seed"], "key", name)[:24]


def _reply(status: int, message: str, kind: str) -> tuple[int, str]:
    return status, json.dumps({"error": {"message": message, "type": kind, "code": status}})


def _log(S: dict, key: str, route: str, status: int, backend: str = "") -> None:
    log = O.platform(S)["log"]
    log.append({"t": S["clock"], "key": key, "route": route, "status": status, "backend": backend})
    del log[:-200]


def backend_for(S: dict, route: str) -> str:
    r = O.platform(S)["routes"].get(route) or {}
    return next((b for b in (r.get("backend"), r.get("fallback")) if b and O.replicas(S, b)), "")


def request(S: dict, token: str, route: str) -> tuple[int, str]:
    state = O.platform(S)
    name = next((n for n in state["keys"] if token and token == key_value(S, n)), "")
    if not name or state["keys"][name]["revoked"]:
        _log(S, name or "-", route, 401)
        return _reply(401, "Invalid API key", "authentication_error")
    if route not in state["routes"]:
        _log(S, name, route, 404)
        return _reply(404, f"The model `{route}` does not exist", "invalid_request_error")
    recent = [e for e in state["log"] if e["key"] == name and e["status"] == 200 and S["clock"] - e["t"] < 60]
    used = len(recent) + sum(n for t, n in state["keys"][name].get("burst", []) if S["clock"] - t < 60)
    if used >= state["keys"][name]["rpm"]:
        _log(S, name, route, 429)
        return _reply(429, f"Rate limit reached for key {name}: {state['keys'][name]['rpm']} requests per minute", "rate_limit_error")
    backend = backend_for(S, route)
    if not backend:
        _log(S, name, route, 503)
        return _reply(503, f"No healthy backend for {route}", "service_unavailable")
    _log(S, name, route, 200, backend)
    return 200, json.dumps({"id": "chatcmpl-" + M.h("g", S["clock"], name)[:8], "object": "chat.completion", "model": route,
                            "served_by": backend,
                            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "(modelled answer)"}}]})


def http(S: dict, method: str, path: str, body: str) -> tuple[int, str]:
    path = path.split("?")[0]
    if path == "/health":
        return 200, "OK"
    headers = S.get("_req_headers") or []
    token = next((h.split(None, 2)[2] for h in headers if h.lower().startswith("authorization: bearer ") and len(h.split()) == 3), "")
    if path == "/v1/models" and method == "GET":
        return 200, json.dumps({"object": "list", "data": [{"id": n, "object": "model"} for n in O.platform(S)["routes"]]})
    if path != "/v1/chat/completions" or method != "POST":
        return _reply(404, "Not Found", "invalid_request_error")
    try:
        model = json.loads(body)["model"]
    except (ValueError, KeyError, TypeError):
        return _reply(400, "The request body must be JSON with a `model` field", "invalid_request_error")
    return request(S, token, str(model))


net.HTTP["aiplat-gateway"] = http
