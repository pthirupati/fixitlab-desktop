"""The Lab Browser: an HTTP request from the learner's "workstation" into a simulated cluster.

It is routed through the same model as `curl` inside the cluster: a LoadBalancer address, a NodePort, an Ingress
host or a registered `kubectl port-forward`. No socket is opened; the answer comes from the cluster state.
"""
from __future__ import annotations

import base64
import re
from urllib.parse import urljoin, urlparse

from . import k8s_ctl as C
from . import k8s_model as M
from . import k8s_net as N

MAX_BODY = 512 * 1024
MAX_ASSETS = 20
_TYPES = {".html": "text/html", ".htm": "text/html", ".css": "text/css", ".js": "application/javascript",
          ".json": "application/json", ".svg": "image/svg+xml", ".txt": "text/plain"}


def _answer(res: dict, route: str, path: str) -> dict:
    body = res.get("body") or ""
    head = body.lstrip()[:200].lower()
    ctype = res.get("content_type") or ""
    if not ctype:
        suffix = path[path.rfind("."):] if "." in path.rsplit("/", 1)[-1] else ""
        ctype = "text/html" if head.startswith(("<!doctype html", "<html")) or "<h1" in head else _TYPES.get(suffix, "text/plain")
    return {"ok": bool(res.get("ok")), "status": res.get("status"), "content_type": ctype, "body": body[:MAX_BODY],
            "error": res.get("error", ""), "trace": res.get("trace") or [], "route": route}


def _fail(message: str, route: str = "") -> dict:
    return _answer({"ok": False, "error": message}, route, "/")


def _controller_up(state: dict) -> bool:
    svc = next((s for s in M.listing(state, "Service", "ingress-nginx")), None)
    return bool(svc and any(e["ready"] for e in C.service_endpoints(state, svc)))


def _ready_pods(state: dict, kind: str, ns: str, name: str) -> list[dict]:
    if kind == "Pod":
        pod = M.get(state, "Pod", ns, name)
        return [pod] if pod is not None and (pod.get("status") or {}).get("phase") == "Running" else []
    owner = M.get(state, kind, ns, name)
    if owner is None:
        return []
    selector = owner["spec"].get("selector") or {}
    if kind == "Deployment":
        selector = selector.get("matchLabels") or {}
    if not selector:
        return []
    return [p for p in M.listing(state, "Pod", ns) if M.sel_match(selector, M.labels_of(p)) and C.pod_ready(p)]


def _forwarded(state: dict, forward: dict, path: str, method: str) -> dict:
    ns, kind, name, port = forward["namespace"], forward["kind"], forward["name"], int(forward["port"])
    pods = _ready_pods(state, kind, ns, name)
    if not pods:
        return {"ok": False, "error": f"error: lost connection to pod: no running pod behind {kind.lower()}/{name}"}
    if kind == "Service":
        svc = M.get(state, "Service", ns, name)
        sp = next((p for p in svc["spec"].get("ports") or [] if int(p.get("port", 0)) == port), None)
        if sp is None:
            return {"ok": False, "error": f"error: Service {name} does not have a service port {port}"}
        endpoint = next((e for e in C.service_endpoints(state, svc) if e["ready"] and e.get("pod")), None)
        if endpoint is None:
            return {"ok": False, "error": f"error: service {name} has no ready endpoints"}
        port = next((p["port"] for p in endpoint["ports"] if p.get("servicePort") == sp.get("port")), port)
        return N.pod_response(state, endpoint["pod"], port, path, method)
    return N.pod_response(state, pods[0], port, path, method)


def _fetch(state: dict, url: str, method: str, body: str = "", log: bool = False) -> dict:
    state["_request"] = {"query": urlparse(url).query, "body": body, "method": method, "log": log}
    try:
        return _resolve(state, url, method)
    finally:
        state.pop("_request", None)


def _resolve(state: dict, url: str, method: str) -> dict:
    u = urlparse(url)
    host, path = (u.hostname or "").lower(), u.path or "/"
    scheme = u.scheme
    try:
        port = u.port or (443 if scheme == "https" else 80)
    except ValueError:
        return _fail(f"Invalid port in {url}")
    if scheme not in ("http", "https") or not host:
        return _fail("Enter an http:// or https:// address")
    if host in ("localhost", "127.0.0.1"):
        forward = (state.get("port_forwards") or {}).get(str(port))
        if not forward:
            return _fail(f"Connection refused: nothing is forwarded on localhost:{port}. Run kubectl port-forward first.")
        route = f"port-forward {forward['kind'].lower()}/{forward['name']} {port}:{forward['port']}"
        return _answer(_forwarded(state, forward, path, method), route, path)
    for svc in M.listing(state, "Service"):
        ips = [i.get("ip") for i in ((svc.get("status") or {}).get("loadBalancer") or {}).get("ingress") or []]
        if host not in ips:
            continue
        if M.ns_of(svc) == "ingress-nginx":
            return _ingress(state, url, host, port, path, method)
        route = f"LoadBalancer service {M.ns_of(svc)}/{M.name_of(svc)}"
        return _answer(N.service_route(state, None, "", svc, port, path, host, method), route, path)
    for node in M.listing(state, "Node"):
        if host not in [a.get("address") for a in (node.get("status") or {}).get("addresses") or []]:
            continue
        for svc in M.listing(state, "Service"):
            for p in svc["spec"].get("ports") or []:
                if p.get("nodePort") == port and svc["spec"].get("type") in ("NodePort", "LoadBalancer"):
                    route = f"NodePort {port} of service {M.ns_of(svc)}/{M.name_of(svc)}"
                    return _answer(N.service_route(state, None, "", svc, int(p["port"]), path, host, method), route, path)
        return _fail(f"Connection refused: no NodePort service listens on {M.name_of(node)}:{port}")
    if N.ingress_route(state, host, path)[0] is not None and port in (80, 443):
        return _ingress(state, url, host, port, path, method)
    if host.endswith(".svc") or host.endswith(".svc.cluster.local") or any(
            s["spec"].get("clusterIP") == host or M.name_of(s) == host for s in M.listing(state, "Service")):
        return _fail(f"{host} only resolves inside the cluster. Use a LoadBalancer, NodePort, Ingress or port-forward.")
    return _fail(f"DNS_PROBE_FINISHED_NXDOMAIN: {host} does not resolve. No Ingress rule or LoadBalancer has that name.")


def _ingress(state: dict, url: str, host: str, port: int, path: str, method: str) -> dict:
    if port not in (80, 443) or not _controller_up(state):
        return _fail(f"Connection refused: no ingress controller answers on {host}:{port}")
    scheme = urlparse(url).scheme
    res = N.ingress_request(state, None, "", host, port, path, {"host": host}, scheme, False, method)
    if res.get("status") == 308:
        return _resolve(state, "https://" + url.split("://", 1)[1], method)
    return _answer(res, "Ingress", path)


def request(state: dict, url: str, method: str = "GET", body: str = "") -> dict:
    """The page at `url`, with the stylesheets and scripts it links to from the same site inlined."""
    method = method if method in ("GET", "HEAD", "POST") else "GET"
    url = (url or "").strip()[:2000]
    if "://" not in url:
        url = "http://" + url
    page = _fetch(state, url, method, body[:65536] if method == "POST" else "", log=True)
    page["url"] = url
    if page["ok"] and page["content_type"] == "text/html":
        page["body"] = _inline_assets(state, url, page["body"])[:MAX_BODY * 2]
    return page


def _inline_assets(state: dict, url: str, html: str) -> str:
    budget = [MAX_ASSETS]
    origin = urlparse(url).netloc

    def get(ref: str) -> str | None:
        target = urljoin(url, ref)
        if urlparse(target).netloc != origin or budget[0] <= 0:
            return None
        budget[0] -= 1
        res = _fetch(state, target, "GET")
        return res["body"] if res["ok"] and res["status"] == 200 else None

    def style(match):
        tag = match.group(0)
        href = re.search(r'href\s*=\s*["\']([^"\']+)["\']', tag, re.I)
        if not href or not re.search(r'rel\s*=\s*["\']?stylesheet', tag, re.I):
            return tag
        text = get(href.group(1))
        return tag if text is None else "<style>" + text.replace("</style", "<\\/style") + "</style>"

    def script(match):
        text = get(match.group(1))
        return match.group(0) if text is None else "<script>" + text.replace("</script", "<\\/script") + "</script>"

    def image(match):
        text = get(match.group(2)) if match.group(2).split("?")[0].endswith(".svg") else None
        if text is None:
            return match.group(0)
        return f'{match.group(1)}data:image/svg+xml;base64,{base64.b64encode(text.encode()).decode()}{match.group(3)}'

    html = re.sub(r"<link\b[^>]*>", style, html, flags=re.I)
    html = re.sub(r'<script\b[^>]*\bsrc\s*=\s*["\']([^"\']+)["\'][^>]*>\s*</script>', script, html, flags=re.I)
    return re.sub(r'(<img\b[^>]*\bsrc\s*=\s*["\'])([^"\']+)(["\'])', image, html, flags=re.I)
