"""OpenTelemetry labs 1-6: configuration errors, wiring, filtering, receivers, exporter authentication and TLS."""

from __future__ import annotations

import copy
import re

from . import otel_sim as S
from . import otel_workload as W
from .otel_labs import (BACKENDS, exporters_of, FIXES, LABS, LIMITATIONS, R, SERVICES, dedent, p_all, p_requests_traced, p_running,
                        p_traces_complete, req_stats, setup, svc_yaml, kept_fraction, _first_fail)

RECEIVERS = """\
receivers:
  otlp:
    protocols:
      grpc:
        endpoint: 0.0.0.0:4317
      http:
        endpoint: 0.0.0.0:4318
"""


def world(**kw) -> dict:
    kw.setdefault("backends", copy.deepcopy(BACKENDS))
    return W.make_world(**kw)


def sub(text: str, old: str, new: str, count: int = 1) -> str:
    if old not in text:
        raise KeyError(f"fix anchor not found: {old!r}")
    return text.replace(old, new, count)


def _services_seen(res, signal, backend):
    return {i["res"].get("service.name") for i in res.visible(signal, backend)}


def p_services_in(signal: str, backend: str, names: tuple = SERVICES, label: str = ""):
    def pred(state):
        res = R(state)
        seen = _services_seen(res, signal, backend)
        miss = [n for n in names if n not in seen]
        return not miss, f"{label or signal} from {', '.join(miss) or 'no service'} never reached {backend} (seen: {', '.join(sorted(map(str, seen))) or 'nothing'}).{_first_fail(res)}"
    return pred


def p_memory_limiter_first(state):
    col = R(state).col
    if not col.ok:
        return False, "the Collector configuration is invalid"
    for pl in col.pipelines.values():
        first = col.comp("processor", pl.processors[0]) if pl.processors else None
        if not first or first.typ != "memory_limiter":
            return False, f"pipeline {pl.pid}: memory_limiter must be the first processor (it protects everything after it)"
    return True, ""


# ============================================================================================ 1. invalid configuration

CFG_INVALID = dedent("""\
    receivers:
      otlp:
        protocols:
          grpc:
            endpoint: 0.0.0.0:4317
          http:
            endpoint: 0.0.0.0:4318
    processors:
      memory_limiter:
        limit_mib: 400
        spike_limit_mib: 100
      batch:
        timeout: 5
    exporters:
      logging:
        verbosity: basic
      otlp/tempo:
        endpoint: tempo:4317
        tls:
          insecure: true
      prometheus:
        endpoint: 0.0.0.0:8889
      otlphttp/loki:
        endpoint: http://loki:3100/otlp
    service:
      pipelines:
        traces:
          receivers: [otlp]
          processors: [memory_limiter, attributes/redact, batch]
          exporters: [otlp/tempo, logging]
        metrics:
          receivers: [otlp]
          processors: [memory_limiter, batch]
          exporters: [prometheus]
        logs:
          receivers: [otlp]
          processors: [memory_limiter, batch]
          exporters: [otlp/loki]
    """)


def _setup_invalid(state):
    setup(state, world(), CFG_INVALID, svc_yaml())


def _fix_invalid(files):
    c = files["collector.yaml"]
    c = sub(c, "  logging:\n    verbosity: basic", "  debug:\n    verbosity: basic")
    c = sub(c, "exporters: [otlp/tempo, logging]", "exporters: [otlp/tempo, debug]")
    c = sub(c, "  memory_limiter:\n    limit_mib", "  memory_limiter:\n    check_interval: 1s\n    limit_mib")
    c = sub(c, "timeout: 5\n", "timeout: 5s\n")
    c = sub(c, "memory_limiter, attributes/redact, batch", "memory_limiter, batch")
    c = sub(c, "exporters: [otlp/loki]", "exporters: [otlphttp/loki]")
    return {**files, "collector.yaml": c}


FIXES["otel-collector-config-yaml-invalid"] = _fix_invalid


def _metrics_from_all(state):
    res = R(state)
    seen = {i["res"].get("service.name") for i in res.visible("metrics", "prometheus")}
    miss = [n for n in SERVICES if n not in seen]
    return not miss, f"metrics from {', '.join(miss)} never reached Prometheus.{_first_fail(res)}"


def _error_logs(state):
    res = R(state)
    errs = [l for l in res.visible("logs", "loki") if l["severity"] == "ERROR" and l["svc"] == "payment"]
    want = sum(1 for r in res.truth if r["error"])
    return len(errs) >= want and want > 0, f"Loki has {len(errs)} of the {want} payment error log lines.{_first_fail(res)}"


LABS.register(
    "otel-collector-config-yaml-invalid",
    title="The Collector Will Not Start: Invalid Configuration",
    ticket=("A change to the shared Collector configuration was merged. The otel-collector pod is in CrashLoopBackOff, so none of the "
            "four services (frontend, checkout, payment, inventory) is shipping traces, metrics or logs. Fix collector.yaml so that "
            "it validates and all three pipelines deliver again. Do not delete a pipeline to make the errors go away."),
    setup=_setup_invalid,
    tasks=[
        ("validates", "The Collector configuration validates and the pod stays Running",
         "Run `otelcol validate --config collector.yaml`, fix what it reports (it reports one stage at a time), save and `kubectl apply -f collector.yaml`.",
         p_running),
        ("traces", "Traces from all four services arrive in Tempo",
         "After the Collector runs, query Tempo with `backend traces` and check the service names.",
         p_all(p_requests_traced(0.95), p_services_in("traces", "tempo"))),
        ("metrics", "Metrics from all four services reach Prometheus",
         "Query `backend metrics`; the metrics pipeline has to be valid and exposed on the scraped port.", _metrics_from_all),
        ("logs", "Payment error log lines arrive in Loki",
         "Query `backend logs --severity ERROR`; the logs pipeline must reference an exporter that is actually configured.", _error_logs),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS,
)


# ============================================================================================ 2. PII leak

CFG_PII = dedent("""\
    receivers:
      otlp:
        protocols:
          grpc:
            endpoint: 0.0.0.0:4317
          http:
            endpoint: 0.0.0.0:4318
    processors:
      memory_limiter:
        check_interval: 1s
        limit_mib: 400
        spike_limit_mib: 100
      batch: {}
      attributes/pii:
        actions:
          - key: user.email
            action: delete
    exporters:
      otlp/tempo:
        endpoint: tempo:4317
        tls:
          insecure: true
      prometheus:
        endpoint: 0.0.0.0:8889
      otlphttp/loki:
        endpoint: http://loki:3100/otlp
    service:
      pipelines:
        traces:
          receivers: [otlp]
          processors: [memory_limiter, batch]
          exporters: [otlp/tempo]
        metrics:
          receivers: [otlp]
          processors: [memory_limiter, batch]
          exporters: [prometheus]
        logs:
          receivers: [otlp]
          processors: [memory_limiter, batch]
          exporters: [otlphttp/loki]
    """)


def _setup_pii(state):
    setup(state, world(), CFG_PII, svc_yaml())


def _fix_pii(files):
    c = files["collector.yaml"]
    c = sub(c, "      processors: [memory_limiter, batch]\n      exporters: [otlp/tempo]", "      processors: [memory_limiter, attributes/pii, batch]\n      exporters: [otlp/tempo]")
    c = sub(c, "      processors: [memory_limiter, batch]\n      exporters: [otlphttp/loki]", "      processors: [memory_limiter, attributes/pii, batch]\n      exporters: [otlphttp/loki]")
    return {**files, "collector.yaml": c}


FIXES["otel-attributes-processor-leaks-pii"] = _fix_pii
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", re.I)


def _no_email(signal, backend):
    def pred(state):
        res = R(state)
        items = res.visible(signal, backend)
        if not items:
            return False, f"no {signal} reached {backend} at all, so nothing can be said to be clean.{_first_fail(res)}"
        leaks = [i for i in items if any(isinstance(v, str) and EMAIL.search(v) for v in (i.get("attrs") or {}).values())]
        return not leaks, f"{len(leaks)} of {len(items)} {signal} stored in {backend} still carry a customer e-mail address in an attribute."
    return pred


def _debug_attrs_kept(state):
    res = R(state)
    fe = [s for s in res.visible("traces", "tempo") if s["key"] == "fe.server"]
    if not fe:
        return False, "no frontend server spans reached Tempo"
    ok = all(s["attrs"].get("user.id") and s["attrs"].get("http.route") for s in fe)
    return ok and len(fe) >= 0.95 * len(res.truth), "frontend spans lost debugging attributes (user.id, http.route) or whole requests went missing: delete only the personal data."


LABS.register(
    "otel-attributes-processor-leaks-pii",
    title="Customer E-mail Addresses Are Stored in Traces and Logs",
    ticket=("Security found customer e-mail addresses in Tempo spans and Loki logs (attribute user.email). Somebody wrote a redaction "
            "processor, but it is not doing its job. Make sure no raw e-mail address is stored in any backend, without losing the "
            "attributes the on-call team needs for debugging (user.id, http.route, status)."),
    setup=_setup_pii,
    tasks=[
        ("traces_clean", "No span stored in Tempo carries an e-mail address", "Query `backend traces --attr user.email`; remember which pipelines carry traces.", _no_email("traces", "tempo")),
        ("logs_clean", "No log record stored in Loki carries an e-mail address", "Logs are a different pipeline from traces.", _no_email("logs", "loki")),
        ("debug_kept", "Frontend spans keep user.id and http.route and no request is lost",
         "Redact only the personal data; check a trace with `backend trace <id>` afterwards.",
         lambda st: p_all(_no_email("traces", "tempo"), _no_email("logs", "loki"), _debug_attrs_kept)(st)),
    ],
    constraints=[lambda st: (lambda r: (len({i['res'].get('service.name') for i in r.visible('metrics', 'prometheus')}) == 4,
                                          "the metrics pipeline stopped delivering"))(R(st))],
    limitations=LIMITATIONS,
)


# ============================================================================================ 3. filter processor

CFG_FILTER = dedent("""\
    receivers:
      otlp:
        protocols:
          grpc:
            endpoint: 0.0.0.0:4317
          http:
            endpoint: 0.0.0.0:4318
    processors:
      memory_limiter:
        check_interval: 1s
        limit_mib: 400
        spike_limit_mib: 100
      filter/drop-health:
        error_mode: ignore
        traces:
          span:
            - 'name != "GET /healthz"'
      batch: {}
    exporters:
      otlp/tempo:
        endpoint: tempo:4317
        tls:
          insecure: true
      prometheus:
        endpoint: 0.0.0.0:8889
    service:
      pipelines:
        traces:
          receivers: [otlp]
          processors: [memory_limiter, filter/drop-health, batch]
          exporters: [otlp/tempo]
        metrics:
          receivers: [otlp]
          processors: [memory_limiter, batch]
          exporters: [prometheus]
    """)


def _setup_filter(state):
    setup(state, world(), CFG_FILTER, svc_yaml())


FIXES["otel-filter-processor-drops-everything"] = lambda f: {**f, "collector.yaml": sub(f["collector.yaml"], 'name != "GET /healthz"', 'name == "GET /healthz"')}


def _health_gone(state):
    res = R(state)
    if res.status != "running":
        return False, f"the Collector is {res.status}"
    sp = res.visible("traces", "tempo")
    h = [s for s in sp if s["attrs"].get("http.route") == "/healthz"]
    return not h and bool(sp), (f"{len(h)} health-check spans (GET /healthz) are still stored in Tempo" if sp else "Tempo is empty, so health checks are 'gone' for the wrong reason")


LABS.register(
    "otel-filter-processor-drops-everything",
    title="Tempo Is Empty After the Health-Check Filter Went Live",
    ticket=("To cut cost, a filter processor was added to drop the Kubernetes health-check spans (GET /healthz). Since then Tempo shows "
            "almost nothing. Fix the filter so that real requests flow again, health checks stay out, and error and slow requests "
            "arrive as complete traces."),
    setup=_setup_filter,
    tasks=[
        ("flowing", "Real user requests reach Tempo again", "A filter processor DROPS the telemetry its conditions match; read the condition aloud.", p_requests_traced(0.95)),
        ("health_dropped", "Health-check spans (/healthz) are no longer stored", "Keep the filter, correct what it matches.", _health_gone),
        ("errors_whole", "Every error request is a complete trace", "Check `backend traces --status error`.", p_traces_complete(1.0, only="error")),
        ("all_whole", "Every request is a complete trace", "Nothing but health checks may be dropped.", p_traces_complete(0.99)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 4. receiver ports / bind

CFG_RECV = dedent("""\
    receivers:
      otlp:
        protocols:
          grpc:
            endpoint: localhost:4317
          http:
            endpoint: 0.0.0.0:4319
    processors:
      memory_limiter:
        check_interval: 1s
        limit_mib: 400
        spike_limit_mib: 100
      batch: {}
    exporters:
      otlp/tempo:
        endpoint: tempo:4317
        tls:
          insecure: true
      prometheus:
        endpoint: 0.0.0.0:8889
    service:
      pipelines:
        traces:
          receivers: [otlp]
          processors: [memory_limiter, batch]
          exporters: [otlp/tempo]
        metrics:
          receivers: [otlp]
          processors: [memory_limiter, batch]
          exporters: [prometheus]
    """)


def _svc_recv():
    return svc_yaml({
        "checkout": {"OTEL_EXPORTER_OTLP_PROTOCOL": "grpc", "OTEL_EXPORTER_OTLP_ENDPOINT": "http://otel-collector:4317"},
        "payment": {"OTEL_EXPORTER_OTLP_PROTOCOL": "grpc", "OTEL_EXPORTER_OTLP_ENDPOINT": "http://otel-collector:4318"},
        "inventory": {"OTEL_EXPORTER_OTLP_PROTOCOL": "grpc", "OTEL_EXPORTER_OTLP_ENDPOINT": "http://otel-collector:4317"},
    })


def _setup_recv(state):
    setup(state, world(), CFG_RECV, _svc_recv())


def _fix_recv(files):
    c = sub(files["collector.yaml"], "endpoint: localhost:4317", "endpoint: 0.0.0.0:4317")
    c = sub(c, "endpoint: 0.0.0.0:4319", "endpoint: 0.0.0.0:4318")
    s = files["services.yaml"]
    # payment: grpc client must point at the gRPC port
    s = re.sub(r'(  payment:\n    env:\n(?:      .*\n)*?      OTEL_EXPORTER_OTLP_ENDPOINT: )"http://otel-collector:4318"', r'\1"http://otel-collector:4317"', s)
    return {"collector.yaml": c, "services.yaml": s}


FIXES["otel-otlp-receiver-wrong-port"] = _fix_recv


def _names_kept(state):
    cfg, _ = S.parse_services(state["applied"]["services.yaml"], state["world"])
    missing = [n for n in SERVICES if (cfg.get(n) or {}).get("env", {}).get("OTEL_SERVICE_NAME") != n]
    return not missing, f"{', '.join(missing)} lost its OTEL_SERVICE_NAME: services must keep their catalogue names"


def _reach(names):
    def pred(state):
        res = R(state)
        bad = [(n, res.reach[(n, "traces")][1]) for n in names if not res.reach[(n, "traces")][0]]
        return not bad, (f"{bad[0][0]} cannot export: {bad[0][1]}" if bad else "")
    return pred


LABS.register(
    "otel-otlp-receiver-wrong-port",
    title="Services Cannot Reach the Collector: Receiver Port and Bind Address",
    ticket=("After a Collector upgrade three of the four services log `failed to export` and Tempo only has part of the picture. The "
            "Service otel-collector exposes 4317 (gRPC) and 4318 (HTTP). Find every reason a service cannot deliver "
            "(receiver bind address, receiver port, SDK protocol vs port) and fix it at the right layer."),
    setup=_setup_recv,
    tasks=[
        ("grpc_ok", "checkout and inventory (OTLP/gRPC to 4317) export successfully", "kubectl logs deploy/checkout shows the SDK's view; the receiver's own bind address is in collector.yaml.", _reach(("checkout", "inventory"))),
        ("http_ok", "frontend (OTLP/HTTP to 4318) exports successfully", "Compare the HTTP receiver's port with the Service ports.", _reach(("frontend",))),
        ("payment_ok", "payment exports successfully", "A gRPC client must talk to the gRPC receiver port; that is a setting in services.yaml.", _reach(("payment",))),
        ("whole", "Tempo holds complete traces for at least 95% of the requests", "All four services must deliver for a trace to be whole.", p_traces_complete(0.95)),
    ],
    constraints=[_names_kept],
    limitations=LIMITATIONS,
)


# ============================================================================================ 5. exporter authentication

CFG_AUTH = dedent("""\
    receivers:
      otlp:
        protocols:
          grpc:
            endpoint: 0.0.0.0:4317
          http:
            endpoint: 0.0.0.0:4318
    processors:
      memory_limiter:
        check_interval: 1s
        limit_mib: 400
        spike_limit_mib: 100
      batch: {}
    exporters:
      otlp/tempo:
        endpoint: tempo:4317
        tls:
          insecure: true
        headers:
          authorization: "Bearer ${env:INGEST_TOKEN}"
      prometheus:
        endpoint: 0.0.0.0:8889
      otlphttp/loki:
        endpoint: loki:3100/otlp
    service:
      pipelines:
        traces:
          receivers: [otlp]
          processors: [memory_limiter, batch]
          exporters: [otlp/tempo]
        metrics:
          receivers: [otlp]
          processors: [memory_limiter, batch]
          exporters: [prometheus]
        logs:
          receivers: [otlp]
          processors: [memory_limiter, batch]
          exporters: [otlphttp/loki]
    """)


def _setup_auth(state):
    b = copy.deepcopy(BACKENDS)
    b["tempo"]["auth"] = "lab-ingest-0001"
    setup(state, world(backends=b, collector_env={"INGEST_KEY": "lab-ingest-0001"}), CFG_AUTH, svc_yaml())


def _fix_auth(files):
    c = sub(files["collector.yaml"], "${env:INGEST_TOKEN}", "${env:INGEST_KEY}")
    c = sub(c, "endpoint: loki:3100/otlp", "endpoint: http://loki:3100/otlp")
    return {**files, "collector.yaml": c}


FIXES["otel-exporter-auth-failure"] = _fix_auth


def _logs_arrive(state):
    res = R(state)
    n = len(res.visible("logs", "loki"))
    return n > 0, f"no log record reached Loki.{_first_fail(res)}"


def _metrics_arrive(state):
    return len(R(state).visible("metrics", "prometheus")) > 0, "no metrics reach Prometheus"


def _no_skip_verify(state):
    bad = [c.cid for c in exporters_of(state) if (c.cfg.get("tls") or {}).get("insecure_skip_verify")]
    return not bad, f"exporter {', '.join(bad)} disables certificate verification"


LABS.register(
    "otel-exporter-auth-failure",
    title="Backends Reject the Collector: 401 on Traces, Logs Never Arrive",
    ticket=("Tempo returns `Unauthenticated` for everything the Collector sends and Loki receives nothing. Tempo needs "
            "`authorization: Bearer <ingest key>`; the key is in the Collector's environment (names are listed in environment.txt, values are "
            "secrets and must never be written into the YAML). Fix both exporters."),
    setup=_setup_auth,
    tasks=[
        ("tempo_auth", "Traces are accepted by Tempo", "The Collector logs `Configuration references unset environment variable`; compare the name with environment.txt.", p_requests_traced(0.95)),
        ("loki_ok", "Logs arrive in Loki", "The otlphttp exporter wants a full URL including the scheme.", _logs_arrive),
        ("all_signals", "Traces, logs and metrics all arrive",
         "Do not disturb the metrics pipeline while you fix the other two.",
         lambda st: p_all(p_requests_traced(0.95), _logs_arrive, _metrics_arrive)(st)),
    ],
    constraints=[_no_skip_verify],
    limitations=LIMITATIONS,
)


# ============================================================================================ 6. TLS to the backend

CFG_TLS = dedent("""\
    receivers:
      otlp:
        protocols:
          grpc:
            endpoint: 0.0.0.0:4317
          http:
            endpoint: 0.0.0.0:4318
    processors:
      memory_limiter:
        check_interval: 1s
        limit_mib: 400
        spike_limit_mib: 100
      batch: {}
    exporters:
      otlp/tempo:
        endpoint: tempo:4317
        tls:
          insecure: true
      prometheus:
        endpoint: 0.0.0.0:8889
    service:
      pipelines:
        traces:
          receivers: [otlp]
          processors: [memory_limiter, batch]
          exporters: [otlp/tempo]
        metrics:
          receivers: [otlp]
          processors: [memory_limiter, batch]
          exporters: [prometheus]
    """)


def _setup_tls(state):
    b = copy.deepcopy(BACKENDS)
    b["tempo"].update({"tls": "server", "ca": "/etc/otel/ca/tempo-ca.pem"})
    setup(state, world(backends=b, files_present=["/etc/otel/ca/tempo-ca.pem", "/etc/otel/ca/legacy-ca.pem"]), CFG_TLS, svc_yaml())


def _fix_tls(files):
    c = sub(files["collector.yaml"], "    tls:\n      insecure: true", "    tls:\n      ca_file: /etc/otel/ca/tempo-ca.pem")
    return {**files, "collector.yaml": c}


FIXES["otel-exporter-tls-cert-invalid"] = _fix_tls


def _tls_verified(state):
    col = R(state).col
    for (k, _), c in col.comps.items():
        if k == "exporter" and c.typ == "otlp":
            t = c.cfg.get("tls") or {}
            if t.get("insecure_skip_verify") or t.get("insecure"):
                return False, f"exporter {c.cid} sends without verifying the backend certificate (insecure / insecure_skip_verify): trust the private CA instead"
    return True, ""


LABS.register(
    "otel-exporter-tls-cert-invalid",
    title="Tempo Moved to TLS With a Private CA: Exports Fail Certificate Checks",
    ticket=("Platform enabled TLS on Tempo (certificate issued by our private CA, mounted in the Collector pod, see environment.txt). The "
            "Collector now fails to export and traces stopped. Restore the flow WITHOUT turning off certificate verification: "
            "InfoSec rejects insecure_skip_verify."),
    setup=_setup_tls,
    tasks=[
        ("starts", "The Collector configuration is valid and the Collector stays Running", "Every file you reference must exist in the pod (see environment.txt).", p_running),
        ("traces_flow", "Traces arrive in Tempo over TLS", "Plaintext to a TLS port and an unknown CA are different errors; read the Collector log.", p_requests_traced(0.95)),
        ("all_signals", "Traces arrive over verified TLS and metrics still reach Prometheus", "The metrics pipeline must keep working.",
         lambda st: p_all(p_requests_traced(0.95), _metrics_arrive)(st)),
    ],
    constraints=[_tls_verified],
    limitations=LIMITATIONS,
)
