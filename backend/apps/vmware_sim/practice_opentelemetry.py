"""OpenTelemetry practice labs: independent faults planted in one Collector configuration and the SDK environment.

Each fault has a `brk` mutation (what is wrong at start) and a `ref` mutation (what a correct setup contains) over the
same healthy base, so any set of faults with different slots composes.
"""

from __future__ import annotations

import copy

import yaml

from . import otel_workload as W
from .otel_labs import BACKENDS, LABS, LIMITATIONS, R, SERVICES, req_stats, setup, svc_yaml
from .practice_ctr_combo import Fault, tasks_of, ticket_of, title_of
from .practice_opentelemetry_plan import PLAN

BASE = {
    "receivers": {"otlp": {"protocols": {"grpc": {"endpoint": "0.0.0.0:4317"}, "http": {"endpoint": "0.0.0.0:4318"}}}},
    "processors": {"memory_limiter": {"check_interval": "1s", "limit_mib": 400, "spike_limit_mib": 100}, "batch": {"timeout": "2s"}},
    "exporters": {"otlp/tempo": {"endpoint": "tempo:4317", "tls": {"insecure": True}}, "prometheus": {"endpoint": "0.0.0.0:8889"},
                  "otlphttp/loki": {"endpoint": "http://loki:3100/otlp"}, "debug": {}},
    "service": {"pipelines": {
        "traces": {"receivers": ["otlp"], "processors": ["memory_limiter", "batch"], "exporters": ["otlp/tempo"]},
        "metrics": {"receivers": ["otlp"], "processors": ["memory_limiter", "batch"], "exporters": ["prometheus"]},
        "logs": {"receivers": ["otlp"], "processors": ["memory_limiter", "batch"], "exporters": ["otlphttp/loki"]},
    }},
}
FAULTS: list[Fault] = []
MUT: dict[str, dict] = {}


def fault(key, title, topics, *, brk=None, ref=None, env_brk=None, env_ref=None, world=None, fix, **kw):
    MUT[key] = {"brk": brk, "ref": ref, "env_brk": env_brk or {}, "env_ref": env_ref or {}, "world": world or {}}
    FAULTS.append(Fault(key=key, title=title, topics=tuple(topics.split()), setup=None, fix=(fix,), **kw))


def _proc(cfg, name, body, pipelines):
    """Define a processor and put it just before batch in the given pipelines."""
    cfg["processors"][name] = body
    for p in pipelines:
        lst = cfg["service"]["pipelines"][p]["processors"]
        lst.insert(lst.index("batch") if "batch" in lst else len(lst), name)


def _up(state):
    res = R(state)
    if res.status != "running":
        return False, f"the Collector is {res.status}: {res.status_detail or 'see the Collector log'}"
    return True, ""


def _spans(state, backend="tempo"):
    return R(state).visible("traces", backend)


def _items(state, signal):
    return R(state).visible(signal, {"traces": "tempo", "metrics": "prometheus", "logs": "loki"}[signal])


def _arrives(signal, label):
    def pred(state):
        ok = _up(state)
        if not ok[0]:
            return ok
        return bool(_items(state, signal)), f"no {label} reach the backend"
    return pred


def _svc_signal(service, signals=("traces",)):
    def pred(state):
        ok = _up(state)
        if not ok[0]:
            return ok
        for sig in signals:
            if not any((i.get("res") or {}).get("service.name") == service for i in _items(state, sig)):
                return False, f"no {sig} from {service} arrive under that service name"
        return True, ""
    return pred


def _all_requests(kind=None, frac=0.95, complete=False):
    def pred(state):
        ok = _up(state)
        if not ok[0]:
            return ok
        _, rv = req_stats(state)
        sel = [r for r in rv if kind is None or r.error]
        n = sum(1 for r in sel if (r.complete if complete else r.kept))
        what = "complete traces" if complete else "traced"
        return bool(sel) and n >= frac * len(sel), f"only {n} of {len(sel)} {'failed ' if kind else ''}requests are {what} in Tempo"
    return pred


# 1
fault("tempoport", "traces are sent to the wrong Tempo port", "operate-pipelines troubleshoot-exporters",
      brk=lambda c: c["exporters"]["otlp/tempo"].__setitem__("endpoint", "tempo:4318"),
      check=_arrives("traces", "traces"), slots=("tempo",),
      task="Traces reach Tempo through the otlp/tempo exporter",
      hint="Tempo's OTLP gRPC port is 4317 (see environment.txt).",
      symptom="Tempo shows no traces at all, although the Collector pod is up.",
      look="`kubectl logs` of the Collector (export errors) and environment.txt", cause="The gRPC exporter points at Tempo's HTTP port.",
      fix="In collector.yaml set exporters.otlp/tempo.endpoint to tempo:4317.",
      objective="Read an exporter error and correct the backend address", learn="OTLP gRPC and HTTP ports")

# 2
fault("tempotls", "the Tempo exporter insists on TLS", "troubleshoot-exporters security-tls",
      brk=lambda c: c["exporters"]["otlp/tempo"].__setitem__("tls", {"insecure": False}),
      check=_arrives("traces", "traces"), slots=("tempo",),
      task="Traces reach Tempo (which serves plaintext inside the cluster)",
      hint="environment.txt says Tempo is plaintext: set tls.insecure to true.",
      symptom="No traces arrive in Tempo; the Collector log mentions a TLS handshake.",
      look="the Collector log and the backend list in environment.txt", cause="The exporter attempts TLS against a plaintext backend.",
      fix="In collector.yaml set exporters.otlp/tempo.tls.insecure to true.",
      objective="Match exporter TLS settings to the backend", learn="tls.insecure")

# 3
fault("lokiport", "log export targets the wrong Loki port", "operate-pipelines troubleshoot-exporters",
      brk=lambda c: c["exporters"]["otlphttp/loki"].__setitem__("endpoint", "http://loki:3200/otlp"),
      check=_arrives("logs", "logs"), slots=("loki",),
      task="Logs reach Loki",
      hint="Loki ingests OTLP on port 3100.",
      symptom="No application logs have appeared in Loki.",
      look="the Collector log (connection refused)", cause="The Loki exporter uses port 3200.",
      fix="In collector.yaml set exporters.otlphttp/loki.endpoint to http://loki:3100/otlp.",
      objective="Repair a log exporter", learn="The otlphttp exporter")

# 4
fault("logswire", "the logs pipeline only writes to the console", "build-pipelines operate-pipelines",
      brk=lambda c: c["service"]["pipelines"]["logs"].__setitem__("exporters", ["debug"]),
      check=_arrives("logs", "logs"), slots=("loki", "logspipe"),
      task="The logs pipeline delivers to Loki",
      hint="The otlphttp/loki exporter is defined but no pipeline uses it.",
      symptom="The Collector receives logs (they show in its output) but Loki stays empty.",
      look="service.pipelines.logs in collector.yaml", cause="The logs pipeline exports only to `debug`.",
      fix="In collector.yaml set service.pipelines.logs.exporters to [otlphttp/loki].",
      objective="Wire a pipeline to its backend", learn="Defined components do nothing until a pipeline uses them")

# 5
fault("metricswire", "the metrics pipeline never exposes metrics", "build-pipelines operate-pipelines",
      brk=lambda c: c["service"]["pipelines"]["metrics"].__setitem__("exporters", ["debug"]),
      check=_arrives("metrics", "metrics"), slots=("prom",),
      task="Metrics are exposed to Prometheus",
      hint="Use the prometheus exporter in the metrics pipeline.",
      symptom="Prometheus has no application metrics.",
      look="service.pipelines.metrics in collector.yaml", cause="The metrics pipeline exports only to `debug`.",
      fix="In collector.yaml set service.pipelines.metrics.exporters to [prometheus].",
      objective="Expose metrics for scraping", learn="The prometheus exporter")

# 6
fault("promport", "Prometheus scrapes a port nothing serves", "troubleshoot-exporters operate-pipelines",
      brk=lambda c: c["exporters"]["prometheus"].__setitem__("endpoint", "0.0.0.0:9999"),
      check=_arrives("metrics", "metrics"), slots=("prom",),
      task="Prometheus can scrape the Collector's metrics",
      hint="environment.txt names the scraped address: otel-collector:8889.",
      symptom="The Prometheus target for the Collector is down.",
      look="exporters.prometheus and environment.txt", cause="The exporter listens on 9999 while Prometheus scrapes 8889.",
      fix="In collector.yaml set exporters.prometheus.endpoint to 0.0.0.0:8889.",
      objective="Align the scrape port", learn="Pull-based metric export")

# 7
fault("localbind", "the OTLP receivers listen on localhost only", "learn-receivers troubleshoot-exporters",
      brk=lambda c: c["receivers"]["otlp"]["protocols"].update(grpc={"endpoint": "localhost:4317"}, http={"endpoint": "localhost:4318"}),
      check=_arrives("traces", "traces"), slots=("receiver",),
      task="Applications can reach the Collector's OTLP receivers",
      hint="Listen on 0.0.0.0 so other pods can connect.",
      symptom="Every service logs 'connection refused' when exporting telemetry.",
      look="receivers.otlp.protocols", cause="The receivers are bound to localhost.",
      fix="In collector.yaml set the OTLP grpc and http endpoints to 0.0.0.0:4317 and 0.0.0.0:4318.",
      objective="Bind receivers so that clients can connect", learn="Receiver endpoints")

# 8
fault("badunit", "a duration without a unit crashes the Collector", "learn-receivers build-pipelines",
      brk=lambda c: c["processors"]["batch"].__setitem__("timeout", 2),
      check=_up, slots=("valid",),
      task="The Collector configuration validates and the pod stays Running",
      hint="Run otelcol validate --config collector.yaml: durations need a unit.",
      symptom="The Collector is in CrashLoopBackOff after the last change, so no telemetry flows.",
      look="`otelcol validate --config collector.yaml`", cause="batch.timeout is a bare number.",
      fix="In collector.yaml set processors.batch.timeout to 2s.",
      objective="Validate a configuration before applying it", learn="otelcol validate")

# 9
fault("ghostproc", "a pipeline names a processor that is not defined", "build-pipelines learn-receivers",
      brk=lambda c: c["service"]["pipelines"]["traces"]["processors"].insert(1, "attributes/cleanup"),
      check=_up, slots=("valid",),
      task="Every component used by a pipeline is defined and the Collector runs",
      hint="Remove the reference to the missing processor, or define it.",
      symptom="The Collector will not start since someone edited the traces pipeline.",
      look="`otelcol validate --config collector.yaml`", cause="The traces pipeline references attributes/cleanup, which does not exist.",
      fix="In collector.yaml remove attributes/cleanup from service.pipelines.traces.processors.",
      objective="Fix a component reference", learn="Pipelines refer to defined component ids")


# 10
def _c_mlfirst(state):
    ok = _up(state)
    if not ok[0]:
        return ok
    col = R(state).col
    for pl in col.pipelines.values():
        first = col.comp("processor", pl.processors[0]) if pl.processors else None
        if not first or first.typ != "memory_limiter":
            return False, f"pipeline {pl.pid}: memory_limiter must be the first processor"
    return True, ""


fault("mlorder", "the memory limiter is not first", "operate-pipelines security-tls",
      brk=lambda c: [p["processors"].reverse() for p in c["service"]["pipelines"].values()],
      check=_c_mlfirst, slots=("order",),
      task="memory_limiter is the first processor of every pipeline",
      hint="Put memory_limiter at the start of each processors list.",
      symptom="Review finding: the Collector can run out of memory because back-pressure is applied too late.",
      look="the processors order in each pipeline", cause="memory_limiter comes after batching.",
      fix="In collector.yaml list memory_limiter first in all three pipelines.",
      objective="Order processors correctly", learn="Why memory_limiter goes first")

# 11
fault("mltight", "the memory limiter refuses everything", "troubleshoot-exporters operate-pipelines",
      brk=lambda c: c["processors"]["memory_limiter"].update(limit_mib=60, spike_limit_mib=20),
      check=_arrives("traces", "traces"), slots=("ml",),
      task="The Collector accepts data again while keeping a memory limiter",
      hint="The limit must leave headroom above the baseline: 400 MiB with a 100 MiB spike suits a 512 MiB container.",
      symptom="The Collector is up but logs that data is refused due to high memory usage.",
      look="processors.memory_limiter and the container limit in environment.txt", cause="limit_mib is below what the Collector uses when idle.",
      fix="In collector.yaml set memory_limiter limit_mib to 400 and spike_limit_mib to 100.",
      objective="Size the memory limiter", learn="limit_mib and spike_limit_mib")


# 12
def _c_errors(state):
    ok = _up(state)
    if not ok[0]:
        return ok
    _, rv = req_stats(state)
    sel = [r for r in rv if r.error]
    n = sum(1 for r in sel if any(x["status_code"] == 2 for x in r.spans))
    return bool(sel) and n >= 0.95 * len(sel), f"only {n} of {len(sel)} failed requests have an error span in Tempo"


fault("droperrors", "a filter throws away failed spans", "build-pipelines integration-sampling",
      brk=lambda c: _proc(c, "filter/noise", {"error_mode": "ignore", "traces": {"span": ["status.code == 2"]}}, ["traces"]),
      check=_c_errors, slots=("errors",),
      task="Spans of failed requests reach Tempo",
      hint="Look at what filter/noise matches.",
      symptom="Users report failed checkouts, but Tempo never shows an error span.",
      look="the filter processors in the traces pipeline", cause="filter/noise drops every span with error status.",
      fix="In collector.yaml remove filter/noise from the traces pipeline.",
      objective="Check what a filter discards", learn="filter processor conditions")


# 13
def _c_health(state):
    ok = _all_requests()(state)
    if not ok[0]:
        return ok
    if not _svc_signal("frontend")(state)[0]:
        return False, "no frontend spans reach Tempo, so it cannot be told whether health checks are filtered"
    return not any(s["key"] == "fe.health" for s in _spans(state)), "health check spans (/healthz) still reach Tempo"


fault("healthnoise", "health checks flood the traces", "integration-sampling build-pipelines automation-connectors",
      ref=lambda c: _proc(c, "filter/health", {"error_mode": "ignore", "traces": {"span": ['attributes["http.route"] == "/healthz"']}}, ["traces"]),
      check=_c_health, slots=("health",),
      task="Spans for /healthz are dropped while real requests are still traced",
      hint='Add a filter processor with the condition attributes["http.route"] == "/healthz" to the traces pipeline.',
      symptom="Most traces in Tempo are /healthz probes.",
      look="`backend traces`", cause="Nothing filters health check spans.",
      fix='In collector.yaml add filter/health with traces.span: [\'attributes["http.route"] == "/healthz"\'] to the traces pipeline.',
      objective="Drop noise before it is stored", learn="The filter processor")


# 14
def _c_pii(state):
    ok = _arrives("traces", "traces")(state)
    if not ok[0]:
        return ok
    front = [s for s in _spans(state) if s["svc"] == "frontend"]
    if not front:
        return False, "no frontend spans reach Tempo, so the redaction cannot be confirmed"
    return not any("user.email" in s["attrs"] for s in _spans(state)), "spans in Tempo still carry user.email"


fault("piitrace", "customer e-mail addresses are stored in traces", "security-tls build-pipelines observability-attributes",
      ref=lambda c: _proc(c, "attributes/pii", {"actions": [{"key": "user.email", "action": "delete"}]}, ["traces"]),
      check=_c_pii, slots=("piit",),
      task="user.email is removed from every span before export",
      hint="Add an attributes processor with a delete action for user.email to the traces pipeline.",
      symptom="Privacy review: customer e-mail addresses are visible on spans in Tempo.",
      look="`backend traces` span attributes", cause="The attribute is exported unchanged.",
      fix="In collector.yaml add attributes/pii (action delete, key user.email) to the traces pipeline.",
      objective="Remove personal data in the pipeline", learn="The attributes processor")


# 15
def _c_pii_logs(state):
    ok = _arrives("logs", "logs")(state)
    if not ok[0]:
        return ok
    if not any(l["svc"] == "frontend" for l in _items(state, "logs")):
        return False, "no frontend log records reach Loki, so the redaction cannot be confirmed"
    return not any("user.email" in l["attrs"] for l in _items(state, "logs")), "log records in Loki still carry user.email"


fault("piilogs", "customer e-mail addresses are stored in logs", "security-tls observability-attributes",
      ref=lambda c: _proc(c, "attributes/logpii", {"actions": [{"key": "user.email", "action": "delete"}]}, ["logs"]),
      check=_c_pii_logs, slots=("piil",),
      task="user.email is removed from every log record before export",
      hint="Add an attributes processor deleting user.email to the logs pipeline.",
      symptom="Log records in Loki contain customer e-mail addresses.",
      look="`backend logs`", cause="Nothing removes the attribute from logs.",
      fix="In collector.yaml add attributes/logpii (action delete, key user.email) to the logs pipeline.",
      objective="Apply redaction to every signal that carries the data", learn="Processors are per pipeline")


# 16
def _c_env(state):
    ok = _arrives("traces", "traces")(state)
    if not ok[0]:
        return ok
    bad = [s for s in _spans(state) if s["res"].get("deployment.environment") != "prod"]
    return not bad, "spans arrive without the resource attribute deployment.environment=prod"


fault("envattr", "traces cannot be told apart by environment", "observability-attributes automation-connectors",
      ref=lambda c: _proc(c, "resource/env", {"attributes": [{"key": "deployment.environment", "value": "prod", "action": "upsert"}]}, ["traces"]),
      check=_c_env, slots=("envattr",),
      task="Every span carries the resource attribute deployment.environment=prod",
      hint="Add a resource processor that upserts deployment.environment to the traces pipeline.",
      symptom="Dashboards filter traces on deployment.environment=prod and find nothing.",
      look="`backend traces` resource attributes", cause="No component sets the attribute.",
      fix="In collector.yaml add resource/env (upsert deployment.environment=prod) to the traces pipeline.",
      objective="Enrich telemetry with resource attributes", learn="The resource processor")


# 17
def _c_prob(state):
    return _all_requests()(state)


fault("lowsample", "almost every trace is sampled away", "integration-sampling",
      brk=lambda c: _proc(c, "probabilistic_sampler", {"sampling_percentage": 10}, ["traces"]),
      check=_c_prob, slots=("sampler",),
      task="At least 95% of requests are traced in Tempo",
      hint="A leftover probabilistic_sampler limits traces to 10%.",
      symptom="Only about one request in ten has a trace.",
      look="the traces pipeline", cause="probabilistic_sampler keeps 10%.",
      fix="In collector.yaml remove probabilistic_sampler from the traces pipeline.",
      objective="Find where traces are being dropped", learn="Head sampling in the Collector")

# 18
fault("propagation", "checkout breaks the trace context", "learn-receivers integration-sampling observability-attributes",
      env_brk={"checkout": {"OTEL_PROPAGATORS": "b3"}}, check=_all_requests(complete=True), slots=("prop",),
      task="Each request is one complete trace across the services",
      hint="All services must use the same propagation format, tracecontext.",
      symptom="One request shows up in Tempo as several unconnected traces.",
      look="OTEL_PROPAGATORS in services.yaml", cause="checkout propagates B3 while the others use W3C tracecontext.",
      fix="In services.yaml remove OTEL_PROPAGATORS from checkout.",
      objective="Keep context propagation consistent", learn="OTEL_PROPAGATORS")


def _sdk_fault(key, title, topics, service, env, check, slots, task, hint, symptom, look, cause, fix, objective, learn):
    fault(key, title, topics, env_brk={service: env}, check=check, slots=slots, task=task, hint=hint, symptom=symptom, look=look,
          cause=cause, fix=fix, objective=objective, learn=learn)


# 19
_sdk_fault("payname", "payment reports no service name", "observability-attributes learn-receivers", "payment", {"OTEL_SERVICE_NAME": None},
           _svc_signal("payment"), ("pay-name",), "payment telemetry arrives as service.name=payment", "Set OTEL_SERVICE_NAME for payment.",
           "Tempo lists a service called unknown_service:java and none called payment.", "services.yaml, the payment environment",
           "OTEL_SERVICE_NAME is missing.", "In services.yaml add OTEL_SERVICE_NAME: \"payment\".", "Name every service", "OTEL_SERVICE_NAME")
# 20
_sdk_fault("invendpoint", "inventory exports to a closed port", "troubleshoot-exporters learn-receivers", "inventory",
           {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://otel-collector:4319"}, _svc_signal("inventory"), ("inv-net",),
           "Telemetry from inventory reaches the Collector", "The Service exposes 4317 (gRPC) and 4318 (HTTP).",
           "Nothing from `inventory` appears in Tempo.", "the inventory SDK log and its endpoint", "The endpoint uses port 4319.",
           "In services.yaml set inventory OTEL_EXPORTER_OTLP_ENDPOINT to http://otel-collector:4318.", "Point an SDK at the Collector", "OTEL_EXPORTER_OTLP_ENDPOINT")
# 21
_sdk_fault("feproto", "frontend speaks gRPC to the HTTP port", "troubleshoot-exporters", "frontend", {"OTEL_EXPORTER_OTLP_PROTOCOL": "grpc"},
           _svc_signal("frontend"), ("fe-net",), "Telemetry from frontend reaches the Collector",
           "Protocol and port must agree: gRPC uses 4317, http/protobuf uses 4318.", "`frontend` exports fail with a protocol error.",
           "the frontend environment in services.yaml", "OTLP/gRPC is sent to the HTTP port 4318.",
           "In services.yaml remove OTEL_EXPORTER_OTLP_PROTOCOL from frontend (or use port 4317).", "Match protocol and port", "OTLP transports")
# 22
_sdk_fault("cohost", "checkout exports to localhost", "operate-pipelines troubleshoot-exporters", "checkout",
           {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4318"}, _svc_signal("checkout"), ("ck-net",),
           "Telemetry from checkout reaches the Collector", "The Collector runs in its own pod: use the Service name otel-collector.",
           "`checkout` sends nothing; its SDK logs 'connection refused' on 127.0.0.1.", "the checkout endpoint in services.yaml",
           "The endpoint is localhost, where nothing listens.", "In services.yaml set checkout OTEL_EXPORTER_OTLP_ENDPOINT to http://otel-collector:4318.",
           "Use the Collector Service address", "In-cluster endpoints")
# 23
_sdk_fault("invmetrics", "inventory metrics are switched off", "automation-connectors learn-receivers", "inventory", {"OTEL_METRICS_EXPORTER": "none"},
           _svc_signal("inventory", ("metrics",)), ("inv-metrics",), "inventory exports metrics that reach Prometheus",
           "Check the OTEL_METRICS_EXPORTER setting.", "Every service except `inventory` has request metrics.",
           "the inventory environment", "OTEL_METRICS_EXPORTER is set to none.", "In services.yaml remove OTEL_METRICS_EXPORTER from inventory.",
           "Enable the metrics signal", "Per-signal exporters")
# 24
_sdk_fault("paylogs", "payment logs are switched off", "automation-connectors operate-pipelines", "payment", {"OTEL_LOGS_EXPORTER": "none"},
           _svc_signal("payment", ("logs",)), ("pay-logs",), "payment log records reach Loki",
           "Check the OTEL_LOGS_EXPORTER setting of payment.", "Loki has no lines from `payment`, so declined cards cannot be investigated.",
           "the payment environment", "OTEL_LOGS_EXPORTER is set to none.", "In services.yaml remove OTEL_LOGS_EXPORTER from payment.",
           "Enable the logs signal", "Per-signal exporters")


# 25
def _c_sampler(state):
    ok = _up(state)
    if not ok[0]:
        return ok
    _, rv = req_stats(state)
    n = sum(1 for r in rv if any(s["svc"] == "payment" for s in r.spans))
    return n >= 0.95 * len(rv), f"payment has spans for only {n} of {len(rv)} requests"


fault("headsample", "payment samples on its own", "integration-sampling",
      env_brk={"payment": {"OTEL_TRACES_SAMPLER": "traceidratio", "OTEL_TRACES_SAMPLER_ARG": "0.2"}},
      check=_c_sampler, slots=("pay-sampler",),
      task="payment records spans whenever its caller does",
      hint="Use a parent based sampler, or remove the override.",
      symptom="Traces often stop before `payment`.",
      look="OTEL_TRACES_SAMPLER in services.yaml", cause="payment uses traceidratio 0.2 and ignores the caller's decision.",
      fix="In services.yaml remove OTEL_TRACES_SAMPLER and OTEL_TRACES_SAMPLER_ARG from payment.",
      objective="Use consistent sampling decisions", learn="parentbased samplers")


# 26
def _c_corr(state):
    ok = _up(state)
    if not ok[0]:
        return ok
    logs = [l for l in _items(state, "logs") if l["svc"] == "checkout"]
    return bool(logs) and all(l["trace_id"] for l in logs), "checkout log records in Loki carry no trace id"


fault("correlation", "checkout logs cannot be joined to traces", "observability-attributes automation-connectors",
      env_ref={"checkout": {"OTEL_PYTHON_LOG_CORRELATION": "true"}}, check=_c_corr, slots=("corr",),
      task="checkout log records carry the trace id",
      hint="Python services add trace ids to logs only when log correlation is enabled.",
      symptom="From a failed checkout trace there is no way to find the matching log lines.",
      look="`backend logs` for checkout: the trace_id column", cause="OTEL_PYTHON_LOG_CORRELATION is not set.",
      fix="In services.yaml add OTEL_PYTHON_LOG_CORRELATION: \"true\" to checkout.",
      objective="Correlate logs with traces", learn="Log correlation")


# 27
def _ref_health(c):
    c["extensions"] = {"health_check": {"endpoint": "0.0.0.0:13133"}}
    c["service"]["extensions"] = ["health_check"]


def _brk_health(c):
    c["extensions"] = {"health_check": {"endpoint": "0.0.0.0:13133"}}


fault("readiness", "the Collector never becomes ready", "learn-receivers security-tls",
      brk=_brk_health, ref=_ref_health, world={"readiness_probe": True}, check=_up, slots=("valid", "ext"),
      task="The Collector passes its readiness probe on port 13133",
      hint="An extension only runs when it is listed under service.extensions.",
      symptom="The Collector pod stays unready: its probe on :13133 is refused, so no telemetry is delivered.",
      look="`kubectl describe` of the Collector pod; the extensions section", cause="health_check is defined but not enabled in service.extensions.",
      fix="In collector.yaml add `extensions: [health_check]` under service.",
      objective="Enable a Collector extension", learn="service.extensions")

BY_KEY = {f.key: f for f in FAULTS}


def chosen(slug):
    return [BY_KEY[k] for k in PLAN[slug]]


def build_files(keys, which):
    """which = 'brk' (what the lab starts with) or 'ref' (a correct setup) -> (collector.yaml, services.yaml)."""
    cfg = copy.deepcopy(BASE)
    env: dict = {}
    for k in keys:
        m = MUT[k]
        if m[which]:
            m[which](cfg)
        for svc, over in m[f"env_{which}"].items():
            env.setdefault(svc, {}).update(over)
    return yaml.safe_dump(cfg, sort_keys=False), svc_yaml(env)


def reference_steps(slug):
    collector, services = build_files(PLAN[slug], "ref")
    return [("edit", "collector.yaml", collector), ("edit", "services.yaml", services),
            ("apply", "collector.yaml"), ("apply", "services.yaml")]


APPLY = ["kubectl apply -f collector.yaml", "kubectl apply -f services.yaml"]


def _register(slug):
    faults = chosen(slug)

    def lab_setup(state):
        over: dict = {}
        for f in faults:
            over.update(MUT[f.key]["world"])
        collector, services = build_files(PLAN[slug], "brk")
        setup(state, W.make_world(backends=copy.deepcopy(BACKENDS), **over), collector, services)

    LABS.register(slug, title=title_of("OpenTelemetry", faults), ticket=ticket_of(faults, "The shop's telemetry is wrong."),
                  setup=lab_setup, tasks=tasks_of(faults), constraints=[_nothing_removed], limitations=LIMITATIONS)


def _nothing_removed(state):
    col = R(state).col
    if col.ok and {p.signal for p in col.pipelines.values()} != {"traces", "metrics", "logs"}:
        return False, "a pipeline was removed: traces, metrics and logs must all stay configured"
    return True, ""


for _slug in PLAN:
    _register(_slug)


# academy series -> the faults that teach the topic in its name
TOPICS = {
    'sampling': ('lowsample', 'headsample', 'droperrors', 'healthnoise'),
    'metrics': ('metricswire', 'promport', 'invmetrics'),
    'instrumentation': ('payname', 'invmetrics', 'paylogs', 'propagation', 'feproto'),
    'logs': ('logswire', 'lokiport', 'piilogs', 'paylogs', 'correlation'),
    'context-propagation': ('propagation', 'correlation'),
}
