"""`curl` against the HTTP surfaces of the OpenTelemetry lab: Collector health_check and prometheus exporter, OTLP/HTTP receiver, and the
query APIs of the backends (Prometheus, Tempo, Loki). Everything is derived from the APPLIED configuration (otel_sim.run): what the
learner can read here is exactly what the graders see.

Models, honestly simplified: Prometheus queries run through the lab's PromQL evaluator over the series the Collector's prometheus
exporter exposes (counters become running totals with a constant slope, no history); Tempo and Loki return their JSON shapes for the
documented search endpoints only. Responses are produced by this model, not by those products.
"""

from __future__ import annotations

import json
import re
from urllib.parse import parse_qs, unquote, urlparse

from . import monitoring_promql as pq
from . import otel_sim as S

LOOP = S.LOOPBACK
HOSTS = {"otel-collector", "otel-collector.observability", "otel-collector.observability.svc", "otel-collector.observability.svc.cluster.local"}
BACKEND_PORTS = {"prometheus": 9090, "tempo": 3200, "loki": 3100}


def _fail(code: int, msg: str):
    return {"exit": code, "msg": msg}


def _hdrs(status: int, ctype: str, body: str, want_headers: bool) -> str:
    text = {200: "OK", 400: "Bad Request", 404: "Not Found", 405: "Method Not Allowed"}.get(status, "")
    return (f"HTTP/1.1 {status} {text}\nContent-Type: {ctype}\nContent-Length: {len(body)}\n\n" if want_headers else "") + body


def _prom_series(res: S.Result) -> list[dict]:
    """The metric families Prometheus holds, as PromQL store entries."""
    dur = max(res.t_end / 1000.0, 1.0)
    out = []
    last: dict = {}
    for it in sorted(res.visible("metrics", "prometheus"), key=lambda x: x["arrival"]):
        last[(it["name"], json.dumps(it["attrs"], sort_keys=True), it["res"].get("service.name"))] = it
    for (name, _, svc), it in last.items():
        labels = {re.sub(r"[^a-zA-Z0-9_]", "_", k): str(v) for k, v in it["attrs"].items()}
        labels["job"] = str(svc or "unknown")
        labels["instance"] = "otel-collector:8889"
        if it["kind"] == "histogram":
            cum = 0
            for i, c in enumerate(it["buckets"]):
                cum += c
                le = "+Inf" if i >= len(it["bounds"]) else (str(int(it["bounds"][i])) if float(it["bounds"][i]).is_integer() else str(it["bounds"][i]))
                out.append({"labels": {**labels, "__name__": name + "_bucket", "le": le}, "kind": "counter", "value": float(cum), "rate": cum / dur, "interval": 15.0})
            out.append({"labels": {**labels, "__name__": name + "_sum"}, "kind": "counter", "value": float(it["sum"]), "rate": it["sum"] / dur, "interval": 15.0})
            out.append({"labels": {**labels, "__name__": name + "_count"}, "kind": "counter", "value": float(it["count"]), "rate": it["count"] / dur, "interval": 15.0})
        else:
            v = float(it["value"])
            out.append({"labels": {**labels, "__name__": name}, "kind": "counter" if it.get("mono") else "gauge", "value": v, "rate": v / dur, "interval": 15.0})
    return out


def _exposition(res: S.Result) -> str:
    lines = []
    seen = set()
    for e in _prom_series(res):
        name = e["labels"]["__name__"]
        base = re.sub(r"_(bucket|sum|count)$", "", name)
        if base not in seen:
            seen.add(base)
            lines.append(f"# HELP {base} {base}")
            lines.append(f"# TYPE {base} {'histogram' if name != base else ('counter' if e['kind'] == 'counter' else 'gauge')}")
        lab = ",".join(f'{k}="{v}"' for k, v in sorted(e["labels"].items()) if k != "__name__")
        v = e["value"]
        lines.append(f"{name}{{{lab}}} {int(v) if float(v).is_integer() else round(v, 6)}")
    return "\n".join(lines)


def _promql(res: S.Result, query: str):
    store = _prom_series(res)

    def hit(m, lab):
        label, op, want = m
        val = lab.get(label, "")
        if op == "=":
            return val == want
        if op == "!=":
            return val != want
        ok = re.fullmatch(want, val) is not None
        return ok if op == "=~" else not ok

    def fetch(name, matchers):
        return [e for e in store if (name is None or e["labels"].get("__name__") == name) and all(hit(m, e["labels"]) for m in matchers)]
    return pq.run(query, pq.Context(fetch, res.t_end / 1000.0))


def _tempo_search(res: S.Result, qs: dict) -> dict:
    spans = res.visible("traces", "tempo")
    by: dict = {}
    for s in spans:
        by.setdefault(s["trace_id"], []).append(s)
    want = {}
    for part in (qs.get("tags") or [""])[0].replace("&", " ").split():
        if "=" in part:
            k, v = part.split("=", 1)
            want[k] = v
    out = []
    for tid, sp in by.items():
        ok = True
        for k, v in want.items():
            if k == "service.name":
                ok &= any(s["res"].get("service.name") == v for s in sp)
            elif k == "status":
                ok &= (v == "error") == any(s["status_code"] == 2 for s in sp)
            else:
                ok &= any(str(s["attrs"].get(k)) == v or str(s["res"].get(k)) == v for s in sp)
        if not ok:
            continue
        root = next((s for s in sp if s["parent_id"] is None), sp[0])
        out.append({"traceID": tid, "rootServiceName": root["res"].get("service.name"), "rootTraceName": root["name"],
                    "startTimeUnixNano": str(1_790_000_000_000_000_000 + min(s["start"] for s in sp) * 1_000_000),
                    "durationMs": max(s["end"] for s in sp) - min(s["start"] for s in sp)})
    lim = int((qs.get("limit") or ["20"])[0] or 20)
    out.sort(key=lambda r: r["startTimeUnixNano"])
    return {"traces": out[:lim], "metrics": {"inspectedTraces": len(by)}}


def _tempo_trace(res: S.Result, tid: str):
    sp = [s for s in res.visible("traces", "tempo") if s["trace_id"].startswith(tid.lower())]
    if not sp:
        return None
    batches: dict = {}
    for s in sorted(sp, key=lambda x: x["start"]):
        key = json.dumps(s["res"], sort_keys=True)
        b = batches.setdefault(key, {"resource": {"attributes": [{"key": k, "value": {"stringValue": str(v)}} for k, v in s["res"].items()]}, "scopeSpans": [{"spans": []}]})
        b["scopeSpans"][0]["spans"].append({"traceId": s["trace_id"], "spanId": s["span_id"], "parentSpanId": s["parent_id"] or "", "name": s["name"], "kind": s["kind"],
                                             "durationMs": s["end"] - s["start"], "status": {"code": ["STATUS_CODE_UNSET", "STATUS_CODE_OK", "STATUS_CODE_ERROR"][s["status_code"]], "message": s.get("status_msg", "")},
                                             "attributes": [{"key": k, "value": {"stringValue": str(v)}} for k, v in s["attrs"].items()]})
    return {"batches": list(batches.values())}


def _loki_query(res: S.Result, query: str):
    m = re.match(r"^\s*\{(.*?)\}\s*(.*)$", query.strip(), re.S)
    if not m:
        return None, 'parse error at line 1, col 1: syntax error: unexpected IDENTIFIER, expecting {'
    sel = re.findall(r'([a-zA-Z_][a-zA-Z0-9_]*)\s*(=~|!~|!=|=)\s*"([^"]*)"', m.group(1))
    if not sel:
        return None, "queries require at least one regexp or equality matcher that does not have an empty-compatible value"
    filters = re.findall(r'(\|=|!=|\|~|!~)\s*"([^"]*)"', m.group(2))
    items = res.visible("logs", "loki")
    streams: dict = {}
    for it in sorted(items, key=lambda x: x["time"]):
        labels = {"service_name": str(it["res"].get("service.name")), "severity_text": it["severity"], "level": it["severity"].lower()}
        if it["res"].get("deployment.environment"):
            labels["deployment_environment"] = str(it["res"]["deployment.environment"])

        def ok(lab):
            for k, op, v in sel:
                val = lab.get(k, "")
                if (op == "=" and val != v) or (op == "!=" and val == v) or (op == "=~" and not re.fullmatch(v, val)) or (op == "!~" and re.fullmatch(v, val)):
                    return False
            return True
        if not ok(labels):
            continue
        body = it["body"]
        keep = True
        for op, v in filters:
            hit = (v in body) if op in ("|=", "!=") else (re.search(v, body) is not None)
            keep &= hit if op in ("|=", "|~") else not hit
        if keep:
            streams.setdefault(json.dumps(labels, sort_keys=True), []).append([str(1_790_000_000_000_000_000 + it["time"] * 1_000_000), body])
    return [{"stream": json.loads(k), "values": v} for k, v in streams.items()], None


def curl(state: dict, res: S.Result, a: list[str]) -> tuple[bool, str]:
    """`curl [-s] [-i] [-X M] [-H ..] [-d ..] [-G --data-urlencode k=v] URL` against the lab's HTTP surfaces."""
    url, headers, i = None, {}, 0
    want_headers, method, data, urlenc = False, "GET", None, []
    while i < len(a):
        x = a[i]
        if x in ("-H", "--header") and i + 1 < len(a):
            k, _, v = a[i + 1].partition(":")
            headers[k.strip().lower()] = v.strip()
            i += 1
        elif x in ("-X", "--request") and i + 1 < len(a):
            method = a[i + 1].upper()
            i += 1
        elif x in ("-d", "--data", "--data-raw", "--data-binary") and i + 1 < len(a):
            data = a[i + 1]
            method = "POST" if method == "GET" else method
            i += 1
        elif x == "--data-urlencode" and i + 1 < len(a):
            urlenc.append(a[i + 1])
            i += 1
        elif x in ("-o", "-w", "--max-time", "-m", "-u", "-A") and i + 1 < len(a):
            i += 1
        elif x.startswith("-") and not x.startswith("--") and len(x) > 1:
            if "i" in x[1:] or "I" in x[1:]:
                want_headers = True
        elif x == "--include" or x == "--head":
            want_headers = True
        elif not x.startswith("-") and url is None:
            url = x
        i += 1
    if not url:
        return False, "curl: try 'curl --help' for more information"
    if not re.match(r"^https?://", url):
        url = "http://" + url
    p = urlparse(url)
    host, port, path = (p.hostname or ""), p.port or (443 if p.scheme == "https" else 80), p.path or "/"
    qs = parse_qs(p.query)
    for u in urlenc:
        k, _, v = u.partition("=")
        qs.setdefault(k, []).append(v)
    short = host.split(".")[0]
    if host in LOOP:
        return False, f"curl: (7) Failed to connect to {host} port {port} after 0 ms: Connection refused (nothing in this shell listens there)"
    if host not in HOSTS and short not in BACKEND_PORTS:
        return False, f"curl: (6) Could not resolve host: {host}"
    world = res.world
    # ---- collector endpoints
    if host in HOSTS:
        if res.status == "crashloop" or (res.status == "notready" and port != 13133):
            return False, f"curl: (7) Failed to connect to {host} port {port} after 0 ms: Connection refused (the Collector pod is not Ready: no endpoints)"
        col = res.col
        if port == 13133:
            hc = next((c for (k, _), c in col.comps.items() if k == "extension" and c.typ == "health_check"), None)
            if hc is None or hc.cid not in col.extensions:
                return False, f"curl: (7) Failed to connect to {host} port 13133 after 0 ms: Connection refused (the health_check extension is not enabled)"
            ep = str((hc.cfg or {}).get("endpoint") or "localhost:13133")
            bind, _, bport = ep.rpartition(":")
            if bind in LOOP or bport != "13133":
                return False, f"curl: (7) Failed to connect to {host} port 13133 after 0 ms: Connection refused (health_check listens on {ep}, loopback only)"
            return True, _hdrs(200, "application/json", '{"status":"Server available","upSince":"2026-10-26T10:00:00Z","uptime":"5m12s"}', want_headers)
        if port == 8889:
            pe = next((c for (k, _), c in col.comps.items() if k == "exporter" and c.typ == "prometheus"), None)
            if pe is None:
                return False, "curl: (7) Failed to connect to otel-collector port 8889 after 0 ms: Connection refused (no prometheus exporter is configured)"
            ep = str(pe.cfg.get("endpoint") or "")
            bind, _, bport = ep.rpartition(":")
            if bport != "8889" or bind in LOOP:
                return False, f"curl: (7) Failed to connect to otel-collector port 8889 after 0 ms: Connection refused (the prometheus exporter listens on {ep})"
            if path != "/metrics":
                return True, _hdrs(404, "text/plain", "404 page not found", want_headers)
            return True, _hdrs(200, "text/plain; version=0.0.4", _exposition(res), want_headers)
        if port in (4318, 4317):
            listen = []
            for (k, cid), c in col.comps.items():
                if k == "receiver" and c.typ == "otlp" and any(cid in pl.receivers for pl in col.pipelines.values()):
                    for proto in ("grpc", "http"):
                        e = oc_listen(c.cfg, proto)
                        if e:
                            listen.append((proto, e[0], e[1]))
            m = [x for x in listen if x[2] == port]
            if not m:
                return False, f"curl: (7) Failed to connect to {host} port {port} after 0 ms: Connection refused (the Collector does not listen on {port})"
            if m[0][1] in LOOP:
                return False, f"curl: (7) Failed to connect to {host} port {port} after 0 ms: Connection refused (bound to {m[0][1]})"
            if m[0][0] == "grpc":
                return False, "curl: (52) Empty reply from server (that is the OTLP gRPC port: speak gRPC, not HTTP/1.1)"
            if not re.fullmatch(r"/v1/(traces|metrics|logs)", path):
                return True, _hdrs(404, "text/plain", "404 page not found", want_headers)
            if method != "POST":
                return True, _hdrs(405, "text/plain", "405 method not allowed, supported: [POST]", want_headers)
            return True, _hdrs(200, "application/json", '{"partialSuccess":{}}', want_headers)
        return False, f"curl: (7) Failed to connect to {host} port {port} after 0 ms: Connection refused (Service otel-collector exposes 4317, 4318 and, when configured, 8889 and 13133)"
    # ---- backends
    if port != BACKEND_PORTS[short]:
        return False, f"curl: (7) Failed to connect to {host} port {port} after 0 ms: Connection refused ({short} listens on {BACKEND_PORTS[short]})"
    if short == "prometheus":
        if path == "/api/v1/query" or path == "/api/v1/query_range":
            q = (qs.get("query") or [""])[0]
            if not q:
                return True, _hdrs(400, "application/json", '{"status":"error","errorType":"bad_data","error":"invalid parameter \\"query\\": 1:1: parse error: no expression found in input"}', want_headers)
            try:
                return True, _hdrs(200, "application/json", json.dumps({"status": "success", "data": _promql(res, q)}, separators=(",", ":")), want_headers)
            except pq.PromQLError as exc:
                return True, _hdrs(400, "application/json", json.dumps({"status": "error", "errorType": "bad_data", "error": str(exc)}), want_headers)
        if path == "/api/v1/label/__name__/values":
            names = sorted({e["labels"]["__name__"] for e in _prom_series(res)})
            return True, _hdrs(200, "application/json", json.dumps({"status": "success", "data": names}, separators=(",", ":")), want_headers)
        if path == "/api/v1/targets":
            return True, _hdrs(200, "application/json", json.dumps({"status": "success", "data": {"activeTargets": [{"scrapeUrl": "http://otel-collector:8889/metrics", "health": "up" if _prom_series(res) else "down"}]}}), want_headers)
        return True, _hdrs(404, "text/plain", "404 page not found", want_headers)
    if short == "tempo":
        if path == "/ready":
            return True, _hdrs(200, "text/plain", "ready", want_headers)
        if path in ("/api/search",):
            return True, _hdrs(200, "application/json", json.dumps(_tempo_search(res, qs), separators=(",", ":")), want_headers)
        m = re.fullmatch(r"/api/(?:v2/)?traces/([0-9a-fA-F]+)", path)
        if m:
            t = _tempo_trace(res, m.group(1))
            if t is None:
                return True, _hdrs(404, "text/plain", "trace not found", want_headers)
            return True, _hdrs(200, "application/json", json.dumps(t, separators=(",", ":")), want_headers)
        return True, _hdrs(404, "text/plain", "404 page not found", want_headers)
    if short == "loki":
        if path == "/ready":
            return True, _hdrs(200, "text/plain", "ready", want_headers)
        if path == "/loki/api/v1/labels":
            return True, _hdrs(200, "application/json", '{"status":"success","data":["deployment_environment","level","service_name","severity_text"]}', want_headers)
        if path in ("/loki/api/v1/query_range", "/loki/api/v1/query"):
            streams, err = _loki_query(res, (qs.get("query") or [""])[0])
            if err:
                return True, _hdrs(400, "text/plain", err, want_headers)
            return True, _hdrs(200, "application/json", json.dumps({"status": "success", "data": {"resultType": "streams", "result": streams}}, separators=(",", ":")), want_headers)
        return True, _hdrs(404, "text/plain", "404 page not found", want_headers)
    return False, "curl: (6) Could not resolve host"


def oc_listen(cfg: dict, proto: str):
    from . import otel_collector as oc
    return oc.listen_endpoint(cfg, proto)
