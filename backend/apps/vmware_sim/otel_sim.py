"""Deterministic OpenTelemetry data path: SDK -> Collector pipelines -> backends.

`run(world, collector_yaml, services_yaml)` executes the synthetic workload of otel_workload.py through
  1. the SDK settings of every service (OTEL_* environment of `services.yaml`: service name, propagators, sampler,
     exporter endpoint/protocol, semantic-convention opt-in, metric temporality, views),
  2. the network (DNS name, port, scheme/TLS, bind address, readiness) to the Collector's OTLP receivers,
  3. the Collector configuration (see otel_collector.py) executed processor by processor,
  4. the exporters towards the backends (TLS, bearer authentication, port, scheme),
and returns what ARRIVED in each backend. Labs grade on that (counts, attributes, trace completeness), never on the text
of the YAML. All of it is a MODEL of the real components: see LIMITATIONS in otel_labs.py.
"""

from __future__ import annotations

import copy
import functools
import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

from . import otel_collector as oc
from . import otel_ottl as ottl
from . import otel_workload as wl
from .cfglab import YamlError, load_yaml, parse_duration

COLLECTOR_HOSTS = {"otel-collector", "otel-collector.observability", "otel-collector.observability.svc",
                   "otel-collector.observability.svc.cluster.local"}
LOOPBACK = {"localhost", "127.0.0.1", "::1", "[::1]"}
TRACE_FORMATS = {"tracecontext", "b3", "b3multi", "jaeger"}
KNOWN_PROPAGATORS = TRACE_FORMATS | {"baggage", "xray", "ottrace", "none"}
STABLE_HTTP_BOUNDS = [0, 0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 1, 2.5, 5, 7.5, 10]
OOM_RESTART_MS = 8000
BASELINE_MEM_MIB = 150


# ------------------------------------------------------------------------------------------------ services.yaml

VIEW_KEYS = {"selector", "stream"}


def parse_services(text: str, world: dict) -> tuple[dict, list[str]]:
    """services.yaml -> {service: env/views}; validated like a Deployment apply (strings only, known services)."""
    errs: list[str] = []
    try:
        raw = load_yaml(text)
    except YamlError as exc:
        return {}, [str(exc)]
    if not isinstance(raw, dict) or "services" not in raw or set(raw) - {"services"}:
        return {}, ["services.yaml: the file must have a single top-level key 'services'"]
    out: dict[str, dict] = {}
    for name, body in (raw["services"] or {}).items():
        if name not in world["services"]:
            errs.append(f'services.{name}: no such deployment in namespace "shop" (known: {", ".join(sorted(world["services"]))})')
            continue
        body = body or {}
        bad = sorted(set(body) - {"env", "views"})
        if bad:
            errs.append(f"services.{name}: unknown field(s): {', '.join(bad)}")
            continue
        env = body.get("env") or {}
        if not isinstance(env, dict):
            errs.append(f"services.{name}.env: must be a map of NAME: value")
            continue
        for k, v in env.items():
            if not isinstance(v, str):
                errs.append(f"services.{name}.env.{k}: cannot unmarshal {type(v).__name__} into Go struct field EnvVar.value of type string "
                            f"(quote the value)")
        for v in body.get("views") or []:
            if not isinstance(v, dict) or set(v) - VIEW_KEYS or "selector" not in v:
                errs.append(f"services.{name}.views: each view needs a selector and optionally a stream")
        out[name] = {"env": {str(k): str(v) for k, v in env.items()}, "views": body.get("views") or []}
    for name in world["services"]:
        out.setdefault(name, {"env": {}, "views": []})
    return out, errs


@dataclass
class Sdk:
    name: str
    lang: str
    res: dict
    propagators: list
    sampler: str            # always_on | always_off | traceidratio
    parentbased: bool
    ratio: float
    proto: str
    scheme: str
    host: str
    port: int
    exporters: dict         # signal -> bool
    semconv: str            # legacy | http | dup
    bsp_delay: int
    metric_interval: int
    temporality: str
    log_correlation: bool
    views: list
    diag: list = field(default_factory=list)


def sdk_for(name: str, world: dict, cfg: dict) -> Sdk:
    spec = world["services"][name]
    env = dict(cfg.get("env") or {})
    diag: list[str] = []
    res = {"telemetry.sdk.language": spec["lang"], "telemetry.sdk.name": "opentelemetry"}
    ra = {}
    for part in filter(None, env.get("OTEL_RESOURCE_ATTRIBUTES", "").split(",")):
        k, _, v = part.partition("=")
        ra[k.strip()] = v.strip()
    res.update(ra)
    sn = env.get("OTEL_SERVICE_NAME") or ra.get("service.name")
    res["service.name"] = sn or f"unknown_service:{spec.get('proc', spec['lang'])}"
    props = [p.strip().lower() for p in env.get("OTEL_PROPAGATORS", "tracecontext,baggage").split(",") if p.strip()]
    for p in props:
        if p not in KNOWN_PROPAGATORS:
            diag.append(f'WARN  unknown propagator "{p}" in OTEL_PROPAGATORS, ignored')
    props = [p for p in props if p in KNOWN_PROPAGATORS and p != "none"]
    sampler_s = env.get("OTEL_TRACES_SAMPLER", "parentbased_always_on").strip().lower()
    arg = env.get("OTEL_TRACES_SAMPLER_ARG", "")
    pb = sampler_s.startswith("parentbased_")
    base = sampler_s[len("parentbased_"):] if pb else sampler_s
    if base not in ("always_on", "always_off", "traceidratio"):
        diag.append(f'WARN  unknown sampler "{sampler_s}", using parentbased_always_on')
        base, pb = "always_on", True
    ratio = 1.0
    if base == "traceidratio":
        try:
            ratio = float(arg)
            if not 0 <= ratio <= 1:
                raise ValueError
        except ValueError:
            diag.append("WARN  OTEL_TRACES_SAMPLER_ARG is not a number in [0,1], using 1.0")
            ratio = 1.0
    proto = env.get("OTEL_EXPORTER_OTLP_PROTOCOL", "http/protobuf").strip().lower()
    if proto not in ("grpc", "http/protobuf"):
        diag.append(f'WARN  unsupported OTEL_EXPORTER_OTLP_PROTOCOL "{proto}", falling back to http/protobuf')
        proto = "http/protobuf"
    ep = env.get("OTEL_EXPORTER_OTLP_ENDPOINT") or ("http://localhost:4317" if proto == "grpc" else "http://localhost:4318")
    m = re.match(r"^(?:(https?)://)?(\[[^\]]+\]|[^:/\s]+)(?::(\d+))?(/.*)?$", ep.strip())
    if m:
        scheme = m.group(1) or "http"
        host, port = m.group(2), int(m.group(3) or (443 if scheme == "https" else 80))
    else:
        scheme, host, port = "http", "", 0
        diag.append(f'WARN  cannot parse OTEL_EXPORTER_OTLP_ENDPOINT "{ep}"')
    sem = env.get("OTEL_SEMCONV_STABILITY_OPT_IN", "").strip().lower()
    semconv = "dup" if "http/dup" in sem else "http" if sem.split(",")[0:1] == ["http"] or "http" in [x.strip() for x in sem.split(",")] else "legacy"
    exporters = {}
    for sig in ("traces", "metrics", "logs"):
        v = env.get(f"OTEL_{sig.upper()}_EXPORTER")
        default = spec.get("signals", {}).get(sig, True)
        exporters[sig] = (v.strip().lower() != "none") if v else default
    try:
        bsp = int(env.get("OTEL_BSP_SCHEDULE_DELAY", "5000"))
        mi = int(env.get("OTEL_METRIC_EXPORT_INTERVAL", "10000"))
    except ValueError:
        bsp, mi = 5000, 10000
        diag.append("WARN  invalid numeric OTEL_BSP_SCHEDULE_DELAY / OTEL_METRIC_EXPORT_INTERVAL, using defaults")
    temp = env.get("OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE", "cumulative").strip().lower()
    if temp not in ("cumulative", "delta", "lowmemory"):
        diag.append(f'WARN  unknown temporality preference "{temp}", using cumulative')
        temp = "cumulative"
    lc = env.get("OTEL_PYTHON_LOG_CORRELATION", "").strip().lower() == "true" or spec["lang"] in ("java", "nodejs", "go")
    return Sdk(name, spec["lang"], res, props, base, pb, ratio, proto, scheme, host, port, exporters, semconv, max(bsp, 1),
               max(mi, 1000), temp, lc, cfg.get("views") or [], diag)


# ------------------------------------------------------------------------------------------------ results

@dataclass
class Result:
    world: dict
    col: oc.Collector
    status: str = "running"             # running | crashloop | notready
    status_detail: str = ""
    collector_log: list = field(default_factory=list)
    sdk: dict = field(default_factory=dict)
    sdk_diag: dict = field(default_factory=dict)
    reach: dict = field(default_factory=dict)         # (service, signal) -> (ok, reason)
    stores: dict = field(default_factory=dict)        # backend -> signal -> [items]
    truth: list = field(default_factory=list)
    health: list = field(default_factory=list)
    debug_lines: int = 0
    oom: bool = False
    lost_to_restart: int = 0
    refused_by_limiter: bool = False
    export_failures: list = field(default_factory=list)   # (exporter id, signal, reason, items)
    t_end: int = 0
    tail: dict = field(default_factory=dict)

    def visible(self, signal: str, backend: str | None = None) -> list[dict]:
        out = []
        for name, st in self.stores.items():
            if backend and name != backend:
                continue
            out.extend(i for i in st.get(signal, []) if i["arrival"] <= self.world["observe_after_ms"])
        return out


def _mem_limiter_state(col: oc.Collector, world: dict) -> dict:
    """How the memory_limiter placement/limits protect the Collector from the spike."""
    limit = world["collector_limit_mib"]
    out = {"present": False, "first": True, "limit": None, "soft": None, "refuse_all": False, "protects": False}
    for pl in col.pipelines.values():
        ids = [p for p in pl.processors if (col.comp("processor", p) and col.comp("processor", p).typ == "memory_limiter")]
        if not ids:
            continue
        out["present"] = True
        if col.comp("processor", pl.processors[0]).typ != "memory_limiter":
            out["first"] = False
        cfg = col.comp("processor", ids[0]).cfg
        lim = cfg.get("limit_mib") or (cfg.get("limit_percentage", 0) / 100.0 * limit)
        spike = cfg.get("spike_limit_mib")
        if spike is None:
            spike = (cfg.get("spike_limit_percentage") / 100.0 * limit) if cfg.get("spike_limit_percentage") else lim * 0.2
        out["limit"], out["soft"] = lim, lim - spike
    if out["present"]:
        out["refuse_all"] = out["soft"] <= BASELINE_MEM_MIB
        out["protects"] = out["first"] and out["limit"] <= 0.8 * limit and not out["refuse_all"] and all(
            col.comp("processor", pl.processors[0]) and col.comp("processor", pl.processors[0]).typ == "memory_limiter"
            for pl in col.pipelines.values() if pl.signal in ("traces", "metrics", "logs"))
    return out


def _check_startup(col: oc.Collector, world: dict) -> str | None:
    """Errors the real Collector only hits when it BUILDS its components (after the config validated)."""
    ext_ids = set(col.extensions)
    for (kind, cid), comp in col.comps.items():
        if kind != "exporter" or comp.typ not in ("otlp", "otlphttp", "prometheusremotewrite"):
            continue
        tls = comp.cfg.get("tls") or {}
        for key in ("ca_file", "cert_file", "key_file"):
            p = tls.get(key)
            if p and p not in world["files_present"]:
                return (f'failed to build pipelines: failed to create "{cid}" exporter, in pipeline: failed to load TLS config: '
                        f'failed to load CA CertPool: failed to load CA {p}: open {p}: no such file or directory'
                        if key == "ca_file" else
                        f'failed to build pipelines: failed to create "{cid}" exporter: failed to load TLS config: open {p}: no such file or directory')
        auth = (comp.cfg.get("auth") or {}).get("authenticator")
        if auth and auth not in ext_ids:
            return (f'failed to build pipelines: failed to create "{cid}" exporter: failed to resolve authenticator "{auth}": '
                    f"authenticator not found")
    return None


def _backend_accepts(world: dict, exp: oc.Comp, signal: str, col: oc.Collector) -> tuple[bool, str, str | None]:
    """Network + TLS + auth from an otlp/otlphttp/prometheusremotewrite exporter to a backend. -> (ok, reason, backend name)."""
    cfg = exp.cfg
    typ = exp.typ
    ep = (cfg.get(f"{signal}_endpoint") if typ == "otlphttp" else None) or cfg.get("endpoint") or ""
    ep = str(ep)
    m = re.match(r"^(?:([a-z0-9+.-]+)://)?(\[[^\]]+\]|[^:/\s]+)(?::(\d+))?(/.*)?$", ep)
    if not m:
        return False, f'invalid endpoint "{ep}"', None
    scheme, host, port = m.group(1), m.group(2), m.group(3)
    path = m.group(4) or ""
    tls = cfg.get("tls") or {}
    backend = world["backends"].get(host)
    if typ == "otlphttp":
        if not scheme:
            return False, f'Post "{ep}/v1/{signal}": unsupported protocol scheme "{host}"', None
        port_n = int(port or (443 if scheme == "https" else 80))
        if host in LOOPBACK:
            return False, f"Post \"{scheme}://{host}:{port_n}/v1/{signal}\": dial tcp 127.0.0.1:{port_n}: connect: connection refused", None
        if backend is None:
            return False, f'Post "{ep}": dial tcp: lookup {host} on 10.96.0.10:53: no such host', None
        if port_n != backend.get("http"):
            return False, f"Post \"{ep}\": dial tcp {host}:{port_n}: connect: connection refused", host
        plain = scheme == "http"
        want_path = backend.get("path")
        if want_path is not None:
            # the exporter appends /v1/<signal> to a base endpoint; an explicit <signal>_endpoint is used as written
            explicit = bool(cfg.get(f"{signal}_endpoint"))
            posted = (path.rstrip("/") if explicit else path.rstrip("/") + f"/v1/{signal}")
            if posted != f"{want_path}/v1/{signal}":
                return False, (f'HTTP status 404 Not Found: POST {scheme}://{host}:{port_n}{posted or "/"} (404 page not found; '
                               f'{host} serves OTLP at {want_path}/v1/{signal})'), host
    elif typ == "prometheusremotewrite":
        if not scheme:
            return False, f'Post "{ep}": unsupported protocol scheme "{host}"', None
        port_n = int(port or (443 if scheme == "https" else 80))
        if backend is None or host in LOOPBACK:
            return False, f'Post "{ep}": dial tcp: lookup {host}: no such host', None
        if port_n != backend.get("http"):
            return False, f'Post "{ep}": dial tcp {host}:{port_n}: connect: connection refused', host
        plain = scheme == "http"
    else:   # grpc
        port_n = int(port or 443)
        if host in LOOPBACK:
            return False, f"rpc error: code = Unavailable desc = connection error: desc = \"transport: Error while dialing: dial tcp 127.0.0.1:{port_n}: connect: connection refused\"", None
        if backend is None:
            return False, f'rpc error: code = Unavailable desc = name resolver error: produced zero addresses ("{host}": no such host)', None
        if port_n != backend.get("grpc"):
            return False, f"rpc error: code = Unavailable desc = connection error: desc = \"transport: Error while dialing: dial tcp {host}:{port_n}: connect: connection refused\"", host
        plain = scheme == "http" or bool(tls.get("insecure"))
    if signal not in backend.get("signals", []):
        return False, f"backend {host} does not ingest {signal} (rpc error: code = Unimplemented)", host
    if backend.get("tls") == "none" and not plain:
        return False, ("rpc error: code = Unavailable desc = connection error: desc = \"error reading server preface: http2: frame too large\" "
                       "(the backend speaks plaintext: tls: first record does not look like a TLS handshake)"
                       if typ == "otlp" else "Post: tls: first record does not look like a TLS handshake (backend is plaintext)"), host
    if backend.get("tls") == "server":
        if plain:
            return False, "connection closed before server preface (the backend requires TLS, the exporter is sending plaintext)", host
        if not tls.get("insecure_skip_verify") and tls.get("ca_file") != backend.get("ca"):
            return False, ("tls: failed to verify certificate: x509: certificate signed by unknown authority "
                           "(the backend certificate is issued by the private CA; trust it with tls.ca_file)"), host
    tenant = backend.get("tenant")
    if tenant:
        hdr_l = {str(k).lower(): str(v) for k, v in (cfg.get("headers") or {}).items()}
        got_t = hdr_l.get("x-scope-orgid")
        if got_t is None:
            return False, "HTTP status 401 Unauthorized: no org id (the backend is multi-tenant: send the X-Scope-OrgID header)", host
        if got_t != tenant:
            return False, f'HTTP status 403 Forbidden: org id "{got_t}" is not allowed to write here', host
    key = backend.get("auth")
    if key:
        hdr = {str(k).lower(): str(v) for k, v in (cfg.get("headers") or {}).items()}
        got = hdr.get("authorization")
        auth = (cfg.get("auth") or {}).get("authenticator")
        if auth:
            ext = col.comp("extension", auth)
            if ext and ext.typ == "bearertokenauth":
                got = f"{ext.cfg.get('scheme', 'Bearer')} {ext.cfg.get('token', '')}"
        if got != f"Bearer {key}":
            return False, ("rpc error: code = Unauthenticated desc = invalid or missing credentials" if typ == "otlp" else
                           "HTTP status 401 Unauthorized: invalid or missing credentials"), host
    return True, "", host


# ------------------------------------------------------------------------------------------------ SDK telemetry

def _method(name: str) -> str:
    return name.split(" ", 1)[0] if name.split(" ", 1)[0].isupper() else "POST"


def _span_attrs(sp: dict, sdk: Sdk, bag: dict | None, req_error: bool) -> dict:
    a: dict[str, Any] = {}
    kind = sp["kind"]
    if kind in (2, 3):
        method = _method(sp["name"])
        code = sp["http_status"]
        if kind == 2:
            path = sp["route"]
            if sdk.semconv in ("legacy", "dup"):
                a.update({"http.method": method, "http.target": path, "http.status_code": code, "http.scheme": "http"})
            if sdk.semconv in ("http", "dup"):
                a.update({"http.request.method": method, "url.path": path, "http.response.status_code": code, "url.scheme": "http"})
            a["http.route"] = sp["route"]
        else:
            if sdk.semconv in ("legacy", "dup"):
                a.update({"http.method": method, "http.url": sp.get("url", ""), "http.status_code": code, "net.peer.name": sp.get("peer", "")})
            if sdk.semconv in ("http", "dup"):
                a.update({"http.request.method": method, "url.full": sp.get("url", ""), "http.response.status_code": code,
                          "server.address": sp.get("peer", "")})
    elif kind in (4, 5):
        a.update({"messaging.system": "kafka", "messaging.destination.name": "orders"})
    if sp["key"] == "fe.server":
        a["user.email"] = sp.get("user")
        a["user.id"] = sp.get("user_id")
    if sp["key"] == "pay.server" and bag and "tenant.id" in bag:
        a["tenant.id"] = bag["tenant.id"]
    return a


def gen_spans(world: dict, sdks: dict, reqs: list[dict]) -> tuple[list[dict], dict]:
    """-> (exportable span items, ctx info per (req,key) for logs). Applies propagation and head sampling."""
    out, ctxs = [], {}
    for req in reqs:
        ctx: dict[str, dict] = {}
        bag: dict[str, dict] = {}
        for sp in req["spans"]:
            sdk = sdks[sp["service"]]
            parent_ctx = None
            if sp["parent"] is not None:
                pc = ctx.get(sp["parent"])
                if sp["caller"] in (None, sp["service"]):
                    parent_ctx = pc
                else:
                    caller = sdks[sp["caller"]]
                    common = (set(caller.propagators) & TRACE_FORMATS) & (set(sdk.propagators) & TRACE_FORMATS)
                    parent_ctx = pc if (pc and common) else None
                    b = bag.get(sp["caller"])
                    if b and "baggage" in caller.propagators and "baggage" in sdk.propagators:
                        bag[sp["service"]] = dict(b)
            elif sp["service"] == "frontend":
                bag["frontend"] = dict(world.get("baggage") or {})
            trace_id = parent_ctx["trace"] if parent_ctx else (sp["trace"] if sp["parent"] is None else wl.h("fragment", req["i"], sp["service"]))
            if parent_ctx and sdk.parentbased:
                sampled = parent_ctx["sampled"]
            elif sdk.sampler == "always_on":
                sampled = True
            elif sdk.sampler == "always_off":
                sampled = False
            else:
                sampled = wl.hfrac("ratio", trace_id) < sdk.ratio
            span_id = wl.h("span", req["i"], sp["key"])[:16]
            ctx[sp["key"]] = {"trace": trace_id, "sampled": sampled, "span_id": span_id}
            ctxs[(req["i"], sp["key"])] = ctx[sp["key"]]
            if not sampled or not sdk.exporters["traces"]:
                continue
            end = sp["start"] + sp["dur"]
            attrs = {k: v for k, v in _span_attrs(sp, sdk, bag.get(sp["service"]), bool(req.get("error"))).items() if v is not None}
            out.append({"signal": "traces", "trace_id": trace_id[:32], "span_id": span_id,
                        "parent_id": (ctx[sp["parent"]]["span_id"] if parent_ctx else None), "name": sp["name"], "kind": sp["kind"],
                        "start": sp["start"], "end": end, "status_code": sp["status"],
                        "status_msg": ("card declined" if sp["status"] == 2 and sp["key"] == "pay.server" else
                                       "notification failed" if sp["status"] == 2 and sp["key"] == "nt.consumer" else
                                       "upstream error" if sp["status"] == 2 else ""),
                        "attrs": attrs, "res": dict(sdk.res), "svc": sp["service"], "req": req["i"], "key": sp["key"],
                        "arrival": ((end // sdk.bsp_delay) + 1) * sdk.bsp_delay})
    return out, ctxs


def _bucket(bounds: list, v: float) -> int:
    for i, b in enumerate(bounds):
        if v <= b:
            return i
    return len(bounds)


def _view_for(sdk: Sdk, name: str) -> dict:
    for v in sdk.views:
        sel = (v.get("selector") or {}).get("instrument_name")
        if sel in (name, "*"):
            return v.get("stream") or {}
    return {}


def gen_metrics(world: dict, sdks: dict, reqs: list[dict], health: list[dict]) -> list[dict]:
    items: list[dict] = []
    t_last = max([sp["start"] + sp["dur"] for r in reqs + health for sp in r["spans"]] + [1000])
    for svc, sdk in sdks.items():
        if not sdk.exporters["metrics"]:
            continue
        series: dict[tuple, dict] = {}

        def add(name, unit, kind, attrs, t, value, bounds=None):
            view = _view_for(sdk, name)
            inc = ((view.get("attribute_keys") or {}).get("included"))
            if inc is not None:
                attrs = {k: v for k, v in attrs.items() if k in inc}
            if kind == "histogram":
                vb = (((view.get("aggregation") or {}).get("explicit_bucket_histogram") or {}).get("boundaries"))
                if vb:
                    bounds = vb
            key = (name, json.dumps(attrs, sort_keys=True))
            s = series.setdefault(key, {"name": name, "unit": unit, "kind": kind, "attrs": attrs, "bounds": bounds, "m": []})
            s["m"].append((t, value))

        for r in reqs + health:
            for sp in r["spans"]:
                if sp["service"] != svc or sp["kind"] != 2:
                    continue
                end = sp["start"] + sp["dur"]
                code = sp["http_status"]
                if sdk.semconv in ("legacy", "dup"):
                    at = {"http.route": sp["route"], "http.method": _method(sp["name"]), "http.status_code": code}
                    if world["metric_high_card"] and svc == "frontend" and "user_id" in sp:
                        at["user.id"] = sp["user_id"]
                    add("http.server.duration", "ms", "histogram", at, end, sp["dur"], list(wl.DEFAULT_BOUNDS))
                if sdk.semconv in ("http", "dup"):
                    at = {"http.route": sp["route"], "http.request.method": _method(sp["name"]), "http.response.status_code": code}
                    if world["metric_high_card"] and svc == "frontend" and "user_id" in sp:
                        at["user.id"] = sp["user_id"]
                    add("http.server.request.duration", "s", "histogram", at, end, sp["dur"] / 1000.0, list(STABLE_HTTP_BOUNDS))
                if svc == "checkout" and sp["key"] == "ck.server" and sp["status"] != 2:
                    add("app.orders.placed", "{order}", "sum", {"payment.method": "card"}, end, 1)
                if svc == "checkout" and sp["key"] == "ck.server" and world["custom_histogram"] and r["i"] >= 0:
                    add("checkout.order.duration", "s", "histogram", {"payment.method": "card"}, end,
                        wl.true_order_duration_s(world, r["i"]), list(wl.DEFAULT_BOUNDS))
        delta_pref = sdk.temporality in ("delta", "lowmemory")
        K = int(math.ceil(t_last / sdk.metric_interval))
        for s in series.values():
            ms = sorted(s["m"])
            for k in range(1, K + 1):
                lo, hi = (k - 1) * sdk.metric_interval, k * sdk.metric_interval
                window = [v for (t, v) in ms if lo <= t < hi] if delta_pref else [v for (t, v) in ms if t < hi]
                if not window:
                    continue
                it = {"signal": "metrics", "name": s["name"], "unit": s["unit"], "kind": s["kind"], "mono": True,
                      "temporality": "delta" if delta_pref else "cumulative", "attrs": dict(s["attrs"]), "res": dict(sdk.res),
                      "time": hi, "arrival": hi, "svc": svc}
                if s["kind"] == "histogram":
                    b = s["bounds"]
                    counts = [0] * (len(b) + 1)
                    for v in window:
                        counts[_bucket(b, v)] += 1
                    it.update({"count": len(window), "sum": sum(window), "bounds": list(b), "buckets": counts})
                else:
                    it["value"] = sum(window)
                items.append(it)
    return items


def gen_logs(world: dict, sdks: dict, reqs: list[dict], ctxs: dict) -> list[dict]:
    out = []
    for r in reqs:
        for sp in r["spans"]:
            if sp["kind"] not in (2, 5):
                continue
            sdk = sdks[sp["service"]]
            if not sdk.exporters["logs"]:
                continue
            end = sp["start"] + sp["dur"]
            c = ctxs.get((r["i"], sp["key"])) or {}
            base = {"signal": "logs", "res": dict(sdk.res), "svc": sp["service"], "req": r["i"], "time": end + 1,
                    "arrival": end + 1000, "trace_id": (c.get("trace") or "")[:32] if sdk.log_correlation else "",
                    "span_id": c.get("span_id", "") if sdk.log_correlation else ""}
            attrs = {"http.route": sp["route"] or ""}
            if sp["key"] == "fe.server" and sp.get("user"):
                attrs["user.email"] = sp["user"]
            out.append({**base, "severity": "INFO", "body": f"handled {sp['name']}", "attrs": attrs})
            if sp["status"] == 2:
                msg = {"pay.server": f"card declined for order {r['i']}", "ck.server": f"payment failed for order {r['i']}",
                       "nt.consumer": f"notification failed for order {r['i']}"}.get(sp["key"])
                if msg:
                    out.append({**base, "severity": "ERROR", "body": msg, "attrs": {"order.id": str(r["i"])}})
    return out


# ------------------------------------------------------------------------------------------------ network to the collector

def reach_collector(sdk: Sdk, col: oc.Collector, status: str, service_ports=(4317, 4318)) -> tuple[bool, str]:
    tgt = f"{sdk.scheme}://{sdk.host}:{sdk.port}"
    if status != "running":
        return False, f"failed to export: connection refused: {tgt} (no ready otel-collector endpoints)"
    if sdk.host in LOOPBACK:
        return False, f"failed to export: dial tcp 127.0.0.1:{sdk.port}: connect: connection refused (nothing in this pod listens there)"
    if sdk.host not in COLLECTOR_HOSTS:
        return False, f"failed to export: dial tcp: lookup {sdk.host}: no such host"
    if sdk.port not in service_ports:
        return False, (f"failed to export: dial tcp {sdk.host}:{sdk.port}: connect: connection refused "
                       f"(Service otel-collector only exposes {', '.join(map(str, service_ports))})")
    listen = []
    for (kind, cid), comp in col.comps.items():
        if kind == "receiver" and comp.typ == "otlp" and any(cid in p.receivers for p in col.pipelines.values()):
            for proto in ("grpc", "http"):
                ep = oc.listen_endpoint(comp.cfg, proto)
                if ep:
                    tls = (((comp.cfg.get("protocols") or {}).get(proto)) or {}).get("tls")
                    listen.append((proto, ep[0], ep[1], bool(tls)))
    match = [x for x in listen if x[2] == sdk.port]
    if not match:
        return False, f"failed to export: dial tcp {sdk.host}:{sdk.port}: connect: connection refused (the Collector does not listen on this port)"
    proto, bind, _, tls = match[0]
    if bind in LOOPBACK:
        return False, (f"failed to export: dial tcp {sdk.host}:{sdk.port}: connect: connection refused "
                       f"(the OTLP {proto} receiver is bound to {bind}, reachable only inside the Collector pod)")
    want = "grpc" if sdk.proto == "grpc" else "http"
    if proto != want:
        return False, (f"failed to export: protocol mismatch: {sdk.proto} client talking to the OTLP/{proto} receiver port {sdk.port} "
                       f"({'rpc error: code = Unavailable desc = ... http2: frame too large' if want == 'grpc' else '404 page not found / unexpected response'})")
    if tls and sdk.scheme == "http":
        return False, f"failed to export: connection closed by peer (the receiver on {sdk.port} requires TLS, the SDK sends plaintext)"
    if not tls and sdk.scheme == "https":
        return False, "failed to export: tls: first record does not look like a TLS handshake (the receiver is plaintext)"
    return True, ""


# ------------------------------------------------------------------------------------------------ collector processors

def _match_filter(blk: dict | None, item: dict) -> bool:
    if not blk:
        return True
    ok = True
    if blk.get("services"):
        names = blk["services"]
        sn = (item.get("res") or {}).get("service.name", "")
        ok &= (any(re.fullmatch(n, sn) for n in names) if blk["match_type"] == "regexp" else sn in names)
    if blk.get("span_names"):
        ok &= (any(re.fullmatch(n, item.get("name", "")) for n in blk["span_names"]) if blk["match_type"] == "regexp"
               else item.get("name") in blk["span_names"])
    for a in blk.get("attributes") or []:
        v = (item.get("attrs") or {}).get(a.get("key"))
        ok &= v is not None and (a.get("value") is None or str(v) == str(a["value"]) or
                                 (blk["match_type"] == "regexp" and re.fullmatch(str(a["value"]), str(v)) is not None))
    return ok


def _apply_actions(actions: list, bag: dict) -> None:
    import hashlib
    for a in actions:
        k, act = a.get("key"), a.get("action")
        val = a.get("value") if "value" in a else bag.get(a.get("from_attribute"))
        if act == "insert" and k not in bag and val is not None:
            bag[k] = val
        elif act == "update" and k in bag and val is not None:
            bag[k] = val
        elif act == "upsert" and val is not None:
            bag[k] = val
        elif act == "delete":
            bag.pop(k, None)
        elif act == "hash" and k in bag:
            bag[k] = hashlib.sha256(str(bag[k]).encode()).hexdigest()
        elif act == "extract" and k in bag and a.get("pattern"):
            m = re.match(a["pattern"].replace("(?P<", "(?P<"), str(bag[k]))
            if m:
                bag.update({n: v for n, v in m.groupdict().items() if v is not None})
        elif act == "convert" and k in bag:
            t = a.get("converted_type")
            try:
                bag[k] = int(float(bag[k])) if t == "int" else float(bag[k]) if t == "double" else str(bag[k])
            except (TypeError, ValueError):
                pass


def _prom_key(it: dict) -> tuple:
    return (it["name"], json.dumps(it["attrs"], sort_keys=True), it["res"].get("service.name"))


def _delta_to_cum(items: list[dict]) -> list[dict]:
    out, acc = [], {}
    for it in sorted(items, key=lambda x: x["arrival"]):
        if it.get("temporality") != "delta":
            out.append(it)
            continue
        it = copy.deepcopy(it)
        k = _prom_key(it)
        if it["kind"] == "histogram":
            prev = acc.get(k) or {"count": 0, "sum": 0.0, "buckets": [0] * len(it["buckets"])}
            it["count"] += prev["count"]
            it["sum"] += prev["sum"]
            it["buckets"] = [a + b for a, b in zip(it["buckets"], prev["buckets"])]
            acc[k] = {"count": it["count"], "sum": it["sum"], "buckets": it["buckets"]}
        else:
            it["value"] += (acc.get(k) or 0)
            acc[k] = it["value"]
        it["temporality"] = "cumulative"
        out.append(it)
    return out


def _cum_to_delta(items: list[dict]) -> list[dict]:
    out, prev = [], {}
    for it in sorted(items, key=lambda x: x["arrival"]):
        if it.get("temporality") != "cumulative":
            out.append(it)
            continue
        it = copy.deepcopy(it)
        k = _prom_key(it)
        p = prev.get(k)
        if it["kind"] == "histogram":
            cur = {"count": it["count"], "sum": it["sum"], "buckets": list(it["buckets"])}
            if p:
                it["count"] -= p["count"]
                it["sum"] -= p["sum"]
                it["buckets"] = [a - b for a, b in zip(it["buckets"], p["buckets"])]
            prev[k] = cur
        else:
            cur = it["value"]
            if p is not None:
                it["value"] -= p
            prev[k] = cur
        it["temporality"] = "delta"
        out.append(it)
    return out


def _batch_lag(items: list[dict], cfg: dict) -> None:
    timeout = parse_duration(cfg.get("timeout", "200ms")) * 1000
    size = cfg.get("send_batch_size", 8192) or 8192
    if timeout == 0:
        return
    items.sort(key=lambda x: x["arrival"])
    i = 0
    while i < len(items):
        t0 = items[i]["arrival"]
        j = i
        flush = t0 + timeout
        while j < len(items) and items[j]["arrival"] <= flush and (j - i) < size:
            j += 1
        if (j - i) >= size:
            flush = items[j - 1]["arrival"]
        for k in range(i, j):
            items[k]["arrival"] = max(items[k]["arrival"], flush)
        i = max(j, i + 1)


def _tail_sample(items: list[dict], cfg: dict, pols: list[dict]) -> tuple[list[dict], dict]:
    wait = parse_duration(cfg.get("decision_wait", "30s")) * 1000
    num_traces = cfg.get("num_traces", 50000)
    by_trace: dict[str, list[dict]] = {}
    for it in items:
        by_trace.setdefault(it["trace_id"], []).append(it)
    first = {t: min(s["arrival"] for s in sp) for t, sp in by_trace.items()}
    order = sorted(by_trace, key=lambda t: (first[t], t))
    kept: list[dict] = []
    stats = {"evicted": 0, "late_dropped": 0, "sampled": 0, "not_sampled": 0}
    active: list[tuple[float, str]] = []
    evicted: set[str] = set()
    for t in order:
        now = first[t]
        active = [(d, x) for (d, x) in active if d > now and x not in evicted]
        if len(active) >= num_traces:
            victim = min(active)[1]
            evicted.add(victim)
            stats["evicted"] += 1
            active = [(d, x) for (d, x) in active if x != victim]
        active.append((now + wait, t))
    for t in order:
        spans = by_trace[t]
        if t in evicted:
            continue
        dt = first[t] + wait
        seen = [s for s in spans if s["arrival"] <= dt]
        late = [s for s in spans if s["arrival"] > dt]
        sampled = any(_policy(p, seen, t) for p in pols)
        stats["sampled" if sampled else "not_sampled"] += 1
        if sampled:
            for s in seen:
                s["arrival"] = max(s["arrival"], dt)
            kept.extend(seen + late)
        else:
            stats["late_dropped"] += len(late)
    return kept, stats


def _policy(p: dict, spans: list[dict], trace_id: str) -> bool:
    t = p["type"]
    sub = p.get(t) or {}
    if t == "always_sample":
        return True
    if t == "latency":
        dur = max(s["end"] for s in spans) - min(s["start"] for s in spans)
        up = sub.get("upper_threshold_ms")
        return dur >= sub["threshold_ms"] and (up is None or dur <= up)
    if t == "status_code":
        want = {str(x).upper() for x in sub["status_codes"]}
        names = {0: "UNSET", 1: "OK", 2: "ERROR"}
        return any(names[s["status_code"]] in want for s in spans)
    if t == "probabilistic":
        return wl.hfrac("tail", trace_id, sub.get("hash_salt", "")) * 100 < sub["sampling_percentage"]
    if t == "string_attribute":
        vals = [str(v) for v in sub["values"]]
        hit = any(str(s["attrs"].get(sub["key"])) in vals or str((s["res"] or {}).get(sub["key"])) in vals for s in spans)
        return (not hit) if sub.get("invert_match") else hit
    if t == "span_count":
        n = len(spans)
        return n >= sub["min_spans"] and (not sub.get("max_spans") or n <= sub["max_spans"])
    if t == "and":
        return all(_policy(s, spans, trace_id) for s in sub.get("and_sub_policy", []))
    return False


def _spanmetrics(items: list[dict], cfg: dict) -> list[dict]:
    dims = [d["name"] for d in cfg.get("dimensions") or []]
    defaults = {d["name"]: d.get("default") for d in cfg.get("dimensions") or []}
    unit = ((cfg.get("histogram") or {}).get("unit") or "ms")
    ns = (cfg.get("namespace") or "traces.span.metrics")
    calls: dict[tuple, dict] = {}
    for s in items:
        attrs = {"span.name": s["name"], "span.kind": {0: "SPAN_KIND_UNSPECIFIED", 1: "SPAN_KIND_INTERNAL", 2: "SPAN_KIND_SERVER", 3: "SPAN_KIND_CLIENT",
                                                        4: "SPAN_KIND_PRODUCER", 5: "SPAN_KIND_CONSUMER"}[s["kind"]],
                 "status.code": {0: "STATUS_CODE_UNSET", 1: "STATUS_CODE_OK", 2: "STATUS_CODE_ERROR"}[s["status_code"]]}
        for d in dims:
            v = s["attrs"].get(d, defaults.get(d))
            if v is not None:
                attrs[d] = v
        key = (s["res"].get("service.name"), json.dumps(attrs, sort_keys=True))
        e = calls.setdefault(key, {"res": s["res"], "attrs": attrs, "n": 0, "dur": [], "t": 0})
        e["n"] += 1
        e["dur"].append((s["end"] - s["start"]) / (1000.0 if unit == "s" else 1.0))
        e["t"] = max(e["t"], s["arrival"])
    out = []
    bounds_ms = [2, 4, 6, 8, 10, 50, 100, 200, 400, 800, 1000, 1400, 2000, 5000, 10000, 15000]
    for e in calls.values():
        out.append({"signal": "metrics", "name": f"{ns}.calls", "unit": "{span}", "kind": "sum", "mono": True, "temporality": "cumulative",
                    "attrs": e["attrs"], "res": e["res"], "time": e["t"], "arrival": e["t"], "value": e["n"], "svc": "spanmetrics"})
        b = [x / 1000.0 for x in bounds_ms] if unit == "s" else bounds_ms
        counts = [0] * (len(b) + 1)
        for v in e["dur"]:
            counts[_bucket(b, v)] += 1
        out.append({"signal": "metrics", "name": f"{ns}.duration", "unit": unit, "kind": "histogram", "mono": True,
                    "temporality": "cumulative", "attrs": e["attrs"], "res": e["res"], "time": e["t"], "arrival": e["t"],
                    "count": len(e["dur"]), "sum": sum(e["dur"]), "bounds": b, "buckets": counts, "svc": "spanmetrics"})
    return out


def prom_name(name: str, unit: str, kind: str, mono: bool, suffixes: bool = True) -> str:
    n = re.sub(r"[^a-zA-Z0-9_]", "_", name)
    if suffixes:
        u = {"s": "seconds", "ms": "milliseconds", "By": "bytes"}.get(unit)
        if u and not n.endswith(u):
            n += "_" + u
        if kind == "sum" and mono and not n.endswith("_total"):
            n += "_total"
    return n


def _run_processors(col: oc.Collector, pl: oc.Pipeline, items: list[dict], log: list, stats: dict) -> list[dict]:
    items = copy.deepcopy(items)
    sig = pl.signal
    for pid in pl.processors:
        comp = col.comp("processor", pid)
        typ, cfg = comp.typ, comp.cfg
        before = len(items)
        if typ == "batch":
            _batch_lag(items, cfg)
        elif typ == "filter":
            conds = (comp.parsed or {}).get(sig) or []
            keep = []
            for it in items:
                if any(ottl.eval_condition(ast, {**it, "attrs": it.get("attrs", {})}) for (_, ast) in conds):
                    continue
                keep.append(it)
            items = keep
        elif typ == "attributes":
            for it in items:
                if _match_filter(cfg.get("include"), it) and not (cfg.get("exclude") and _match_filter(cfg["exclude"], it)):
                    _apply_actions(cfg.get("actions") or [], it.setdefault("attrs", {}))
        elif typ == "resource":
            for it in items:
                _apply_actions(cfg.get("attributes") or [], it.setdefault("res", {}))
        elif typ == "resourcedetection":
            dets = cfg.get("detectors") or ["env"]
            for it in items:
                if "system" in dets:
                    it["res"].setdefault("host.name", "node-1")
                if "env" in dets:
                    for part in filter(None, str(stats["collector_env"].get("OTEL_RESOURCE_ATTRIBUTES", "")).split(",")):
                        k, _, v = part.partition("=")
                        if cfg.get("override", True) or k.strip() not in it["res"]:
                            it["res"][k.strip()] = v.strip()
        elif typ == "transform":
            for (ctxname, st) in (comp.parsed or {}).get(sig) or []:
                for it in items:
                    if ctxname == "resource":
                        shim = {"attrs": it["res"], "res": it["res"], "name": it.get("name")}
                        ottl.apply_statement(st, shim)
                        it["res"] = shim["attrs"]
                    else:
                        ottl.apply_statement(st, it)
        elif typ == "probabilistic_sampler":
            pct = cfg.get("sampling_percentage", 0)
            items = [it for it in items if wl.hfrac("prob", it.get("trace_id", it.get("req")), cfg.get("hash_seed", 0)) * 100 < pct]
        elif typ == "tail_sampling":
            items, ts = _tail_sample(items, cfg, comp.parsed or [])
            stats["tail"] = ts
        elif typ == "deltatocumulative":
            items = _delta_to_cum(items)
        elif typ == "cumulativetodelta":
            items = _cum_to_delta(items)
        if len(items) != before:
            stats.setdefault("dropped", {}).setdefault(pid, 0)
            stats["dropped"][pid] += before - len(items)
    return items


def _debug_lines(cfg: dict, items: list[dict]) -> int:
    if not items:
        return 0
    batches = len({it["arrival"] for it in items})
    v = cfg.get("verbosity", "basic")
    n = batches if v == "basic" else batches + len(items) if v == "normal" else \
        batches + sum(3 + len(it.get("attrs", {})) + len(it.get("res", {})) for it in items)
    si, st = cfg.get("sampling_initial"), cfg.get("sampling_thereafter")
    if si or st:
        window_s = 30
        si = si if si is not None else 2
        st = st if st is not None else 500
        n = min(n, si * window_s + max(0, n - si * window_s) // max(st, 1))
    return n


@functools.lru_cache(maxsize=256)
def _run_cached(world_json: str, collector_yaml: str, services_yaml: str) -> Result:
    return _run(json.loads(world_json), collector_yaml, services_yaml)


def run(world: dict, collector_yaml: str, services_yaml: str) -> Result:
    return _run_cached(json.dumps(world, sort_keys=True), collector_yaml, services_yaml)


def _run(world: dict, collector_yaml: str, services_yaml: str) -> Result:
    col = oc.load(collector_yaml, world["collector_env"])
    res = Result(world=world, col=col)
    cfgs, serr = parse_services(services_yaml, world)
    if serr:
        cfgs = {n: {"env": {}, "views": []} for n in world["services"]}
    sdks = {n: sdk_for(n, world, cfgs[n]) for n in world["services"]}
    res.sdk = sdks
    res.sdk_diag = {n: list(s.diag) for n, s in sdks.items()}
    truth = wl.requests(world)
    health = wl.health_checks(world)
    res.truth, res.health = truth, health
    res.t_end = max(sp["start"] + sp["dur"] for r in truth + health for sp in r["spans"])
    log = res.collector_log
    stamp = "2026-10-26T10:00:00Z"
    if not col.ok:
        res.status, res.status_detail = "crashloop", col.errors[0]
        log.append(f"{stamp}\terror\tservice@v0.120.0/command.go\tCollector configuration is invalid ({col.stage} stage)")
        log.extend(f"{stamp}\terror\totelcol\t{e}" for e in col.errors)
        log.append(f"{stamp}\tinfo\tkubelet\tBack-off restarting failed container otel-collector (CrashLoopBackOff)")
    else:
        startup = _check_startup(col, world)
        if startup:
            res.status, res.status_detail = "crashloop", startup
            log.append(f"{stamp}\terror\totelcol\t{startup}")
            log.append(f"{stamp}\tinfo\tkubelet\tBack-off restarting failed container otel-collector (CrashLoopBackOff)")
        elif world["readiness_probe"]:
            hc = next((c for (k, i), c in col.comps.items() if k == "extension" and c.typ == "health_check"), None)
            ep = str(((hc.cfg if hc else {}) or {}).get("endpoint") or "localhost:13133")
            host, _, port = ep.rpartition(":")
            listed = hc is not None and hc.cid in col.extensions
            if not listed:
                res.status, res.status_detail = "notready", "readiness probe GET :13133/ failed: connection refused (the health_check extension is not enabled in service.extensions)"
            elif host in LOOPBACK or port != "13133":
                res.status, res.status_detail = "notready", f"readiness probe GET :13133/ failed: connection refused (health_check listens on {ep}, not on the pod IP)"
            if res.status == "notready":
                log.append(f"{stamp}\twarn\tkubelet\tReadiness probe failed: {res.status_detail}")
        for w in col.warnings:
            log.append(f"{stamp}\twarn\totelcol\t{w}")
    # ---- SDK -> collector reachability
    for n, s in sdks.items():
        ok, why = reach_collector(s, col, res.status, tuple(world.get('service_ports', (4317, 4318)))) if col.ok else (False, "failed to export: connection refused (otel-collector is not running)")
        for sig in ("traces", "metrics", "logs"):
            res.reach[(n, sig)] = (ok, why)
        if not ok:
            res.sdk_diag[n].append(f"ERROR {why}")
    if res.status != "running":
        return res
    # ---- telemetry
    spans, ctxs = gen_spans(world, sdks, truth + health)
    metrics = gen_metrics(world, sdks, truth, health)
    logs = gen_logs(world, sdks, truth, ctxs)
    inputs = {"traces": [i for i in spans if res.reach[(i["svc"], "traces")][0]],
              "metrics": [i for i in metrics if res.reach[(i["svc"], "metrics")][0]],
              "logs": [i for i in logs if res.reach[(i["svc"], "logs")][0]]}
    # ---- memory spike / limiter
    ml = _mem_limiter_state(col, world)
    sp_ = world.get("spike")
    if ml["refuse_all"]:
        res.refused_by_limiter = True
        log.append(f"{stamp}\twarn\tmemorylimiter\tData refused due to high memory usage (limit {ml['limit']:.0f} MiB leaves no headroom above the "
                   f"{BASELINE_MEM_MIB} MiB baseline)")
        inputs = {k: [] for k in inputs}
    elif sp_:
        a, d = sp_["at_ms"], sp_["dur_ms"]
        peak = BASELINE_MEM_MIB + sp_["mem_mib"]
        if ml["protects"]:
            log.append(f"{stamp}\twarn\tmemorylimiter\tMemory usage is above soft limit. Refusing data. (peak {peak} MiB)")
            for k in inputs:
                for it in inputs[k]:
                    if a <= it["arrival"] < a + d:
                        it["arrival"] = a + d
        elif peak > world["collector_limit_mib"]:
            res.oom = True
            for k in inputs:
                kept = [it for it in inputs[k] if not (a <= it["arrival"] < a + OOM_RESTART_MS)]
                res.lost_to_restart += len(inputs[k]) - len(kept)
                inputs[k] = kept
            log.append(f"{stamp}\terror\tkubelet\tContainer otel-collector was OOMKilled (peak {peak} MiB > limit {world['collector_limit_mib']} MiB); "
                       f"restarting, receivers down for ~{OOM_RESTART_MS // 1000}s")
    # ---- pipelines
    fed: dict[str, list] = {}
    stats: dict = {"collector_env": world["collector_env"]}
    order = sorted(col.pipelines.values(), key=lambda p: ({"traces": 0, "metrics": 1, "logs": 2}[p.signal],
                                                            any(col.comp("connector", r) for r in p.receivers)))
    for pl in order:
        src = []
        for r in pl.receivers:
            comp = col.comp("receiver", r)
            if comp and comp.typ == "otlp":
                src.extend(inputs[pl.signal])
            elif comp and comp.typ == "prometheus" and pl.signal == "metrics":
                src.extend(_scrape(world, comp, log))
            elif col.comp("connector", r):
                src.extend(fed.get(f"{pl.pid}", []))
        src = _dedupe_otlp(src, pl, col)
        out = _run_processors(col, pl, src, log, stats)
        for x in pl.exporters:
            conn = col.comp("connector", x)
            if conn:
                if conn.typ == "spanmetrics":
                    mets = _spanmetrics(out, conn.cfg)
                    for p2 in col.pipelines.values():
                        if x in p2.receivers and p2.signal == "metrics":
                            fed.setdefault(p2.pid, []).extend(copy.deepcopy(mets))
                elif conn.typ == "forward":
                    for p2 in col.pipelines.values():
                        if x in p2.receivers and p2.signal == pl.signal:
                            fed.setdefault(p2.pid, []).extend(copy.deepcopy(out))
                continue
            _export(world, col, res, x, pl.signal, copy.deepcopy(out), log)
    if "tail" in stats:
        t = stats["tail"]
        res.tail = t
        log.append(f"{stamp}\tinfo\ttail_sampling\tdecisions: {t['sampled']} sampled, {t['not_sampled']} not sampled, "
                   f"{t['evicted']} traces evicted before a decision (num_traces too small), {t['late_dropped']} late spans dropped")
    for pid, n in (stats.get("dropped") or {}).items():
        log.append(f"{stamp}\tinfo\tprocessor/{pid}\tdropped {n} item(s)")
    return res


def _dedupe_otlp(src: list[dict], pl: oc.Pipeline, col: oc.Collector) -> list[dict]:
    """Two otlp receivers in one pipeline would otherwise double the data: the same SDK item arrives once."""
    seen, out = set(), []
    for it in src:
        k = (it["signal"], it.get("span_id") or it.get("name"), it.get("arrival"), json.dumps(it.get("attrs", {}), sort_keys=True), it.get("svc"),
             it.get("time"), it.get("req"), it.get("body"))
        if k in seen:
            continue
        seen.add(k)
        out.append(it)
    return out


def _scrape(world: dict, comp: oc.Comp, log: list) -> list[dict]:
    out = []
    for job in ((comp.cfg.get("config") or {}).get("scrape_configs") or []):
        for sc in job.get("static_configs") or []:
            for tgt in sc.get("targets") or []:
                app = world["scrape_targets"].get(tgt)
                if app is None:
                    log.append(f"2026-10-26T10:00:00Z\twarn\tprometheus_receiver\tScrape failed: job={job['job_name']} target={tgt}: "
                               f"Get \"http://{tgt}/metrics\": dial tcp: connect: connection refused")
                    continue
                for m in app:
                    out.append({"signal": "metrics", "name": m["name"], "unit": m.get("unit", ""), "kind": "sum" if m.get("mono") else "gauge",
                                "mono": bool(m.get("mono")), "temporality": "cumulative", "attrs": {"job": job["job_name"], "instance": tgt},
                                "res": {"service.name": job["job_name"]}, "time": 30000, "arrival": 30000, "value": m["value"], "svc": "scrape"})
    return out


def _export(world: dict, col: oc.Collector, res: Result, eid: str, sig: str, items: list[dict], log: list) -> None:
    comp = col.comp("exporter", eid)
    stamp = "2026-10-26T10:00:00Z"
    if not items:
        return
    if comp.typ == "debug":
        res.debug_lines += _debug_lines(comp.cfg, items)
        return
    if comp.typ == "prometheus":
        ep = str(comp.cfg.get("endpoint") or "")
        host, _, port = ep.rpartition(":")
        be = world["backends"].get("prometheus")
        target = (be or {}).get("scrape") or "otel-collector:8889"
        if host in LOOPBACK or f"otel-collector:{port}" != target or be is None:
            why = (f"scrape of {target} failed: connection refused (exporter listens on {ep})")
            log.append(f"{stamp}\twarn\tprometheus\t{why}")
            res.export_failures.append((eid, sig, why, len(items)))
            return
        deltas = [it for it in items if it.get("temporality") == "delta"]
        if deltas:
            why = (f"the prometheus exporter does not support delta temporality: dropped {len(deltas)} data point(s) "
                   f"(use cumulative at the SDK or add the deltatocumulative processor)")
            log.append(f"{stamp}\twarn\tprometheusexporter\t{why}")
            res.export_failures.append((eid, sig, why, len(deltas)))
            items = [it for it in items if it.get("temporality") != "delta"]
        sfx = comp.cfg.get("add_metric_suffixes", True)
        for it in items:
            it["name"] = prom_name(it["name"], it.get("unit", ""), it["kind"], it.get("mono", False), sfx)
        res.stores.setdefault("prometheus", {}).setdefault("metrics", []).extend(items)
        return
    if comp.typ in ("otlp", "otlphttp", "prometheusremotewrite"):
        ok, why, be = _backend_accepts(world, comp, sig, col)
        if not ok:
            log.append(f'{stamp}\twarn\texporterhelper\tExporting failed. Dropping data. {{"exporter":"{eid}","data_type":"{sig}",'
                       f'"error":"{why}","dropped_items":{len(items)}}}')
            res.export_failures.append((eid, sig, why, len(items)))
            return
        res.stores.setdefault(be, {}).setdefault(sig, []).extend(items)


# ------------------------------------------------------------------------------------------------ analysis

@dataclass
class Req:
    i: int
    error: bool
    slow: bool
    expected: int
    spans: list
    trace_ids: set
    complete: bool
    kept: bool


def trace_spans(res: Result, backend: str | None = None) -> list[dict]:
    return res.visible("traces", backend)


def request_view(res: Result, backend: str | None = None) -> list[Req]:
    by_req: dict[int, list] = {}
    for s in trace_spans(res, backend):
        by_req.setdefault(s["req"], []).append(s)
    out = []
    for r in res.truth:
        sp = by_req.get(r["i"], [])
        tids = {s["trace_id"] for s in sp}
        complete = len(sp) == r["n_spans"] and len(tids) == 1
        out.append(Req(r["i"], r["error"], r["slow"], r["n_spans"], sp, tids, complete, bool(sp)))
    return out


def lag_p95_ms(res: Result, signal: str = "traces") -> float:
    lags = sorted(i["arrival"] - i.get("end", i.get("time", 0)) for i in res.visible(signal))
    return lags[int(0.95 * (len(lags) - 1))] if lags else float("inf")


def metric_points(res: Result, name: str, backend: str | None = None) -> dict[tuple, dict]:
    """Latest visible point per series (what a dashboard sees)."""
    last: dict[tuple, dict] = {}
    for it in sorted(res.visible("metrics", backend), key=lambda x: x["arrival"]):
        if it["name"] == name:
            last[(json.dumps(it["attrs"], sort_keys=True), it["res"].get("service.name"))] = it
    return last


def hist_quantile(q: float, bounds: list, buckets: list) -> float:
    """Prometheus histogram_quantile on explicit-bucket counts (linear interpolation, +Inf bucket returns the last bound)."""
    total = sum(buckets)
    if total == 0:
        return float("nan")
    rank = q * total
    cum = 0
    for i, c in enumerate(buckets):
        prev = cum
        cum += c
        if cum >= rank and c > 0:
            if i >= len(bounds):
                return bounds[-1]
            lo = bounds[i - 1] if i > 0 else (0 if bounds[0] > 0 else bounds[0])
            return lo + (bounds[i] - lo) * ((rank - prev) / c)
    return bounds[-1]
