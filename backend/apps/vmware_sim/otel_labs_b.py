"""OpenTelemetry labs 7-12: context propagation, tail sampling, resource identity, span metrics, memory protection."""

from __future__ import annotations

import copy
import textwrap

from . import otel_sim as S
from . import otel_workload as W
from .otel_labs import (BACKENDS, FIXES, LABS, LIMITATIONS, R, SERVICES, dedent, p_all, p_requests_traced, p_running,
                        p_traces_complete, req_stats, setup, svc_yaml, _first_fail)
from .otel_labs_a import RECEIVERS, p_memory_limiter_first, sub, world


def _std(pipeline_traces="[memory_limiter, batch]", extra_proc="", extra_exp="", extra_top="", logs=False, traces_exp="[otlp/tempo]",
         metrics_extra_recv="", extra_pipelines="") -> str:
    base = RECEIVERS + dedent(f"""\
        processors:
          memory_limiter:
            check_interval: 1s
            limit_mib: 400
            spike_limit_mib: 100
          batch: {{}}
        """)
    if extra_proc:
        base += extra_proc
    base += dedent("""\
        exporters:
          otlp/tempo:
            endpoint: tempo:4317
            tls:
              insecure: true
          prometheus:
            endpoint: 0.0.0.0:8889
        """)
    if logs:
        base += "  otlphttp/loki:\n    endpoint: http://loki:3100/otlp\n"
    if extra_exp:
        base += extra_exp
    if extra_top:
        base += extra_top
    base += "service:\n  pipelines:\n    traces:\n      receivers: [otlp]\n      processors: " + pipeline_traces + "\n      exporters: " + traces_exp + "\n"
    base += f"    metrics:\n      receivers: [otlp{metrics_extra_recv}]\n      processors: [memory_limiter, batch]\n      exporters: [prometheus]\n"
    if logs:
        base += "    logs:\n      receivers: [otlp]\n      processors: [memory_limiter, batch]\n      exporters: [otlphttp/loki]\n"
    base += extra_pipelines
    return base


# ============================================================================================ 7. context propagation

def _setup_prop(state):
    over = {"frontend": {"OTEL_PROPAGATORS": "tracecontext,baggage"}, "checkout": {"OTEL_PROPAGATORS": "b3"},
            "payment": {"OTEL_PROPAGATORS": "b3multi"}, "inventory": {"OTEL_PROPAGATORS": "tracecontext"}}
    setup(state, world(), _std(), svc_yaml(over))


def _fix_prop(files):
    s = files["services.yaml"]
    s = sub(s, 'OTEL_PROPAGATORS: "b3"', 'OTEL_PROPAGATORS: "tracecontext,baggage"')
    s = sub(s, 'OTEL_PROPAGATORS: "b3multi"', 'OTEL_PROPAGATORS: "tracecontext,baggage"')
    s = sub(s, '  inventory:\n    env:\n      OTEL_SERVICE_NAME: "inventory"\n      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4318"\n      OTEL_PROPAGATORS: "tracecontext"',
            '  inventory:\n    env:\n      OTEL_SERVICE_NAME: "inventory"\n      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4318"\n      OTEL_PROPAGATORS: "tracecontext,baggage"')
    return {**files, "services.yaml": s}


FIXES["otel-broken-trace-propagation"] = _fix_prop


def _one_root(state):
    res, rv = req_stats(state)
    ok = 0
    for r in rv:
        roots = [s for s in r.spans if s["parent_id"] is None]
        ok += len(roots) == 1
    return ok >= 0.95 * len(rv), f"only {ok} of {len(rv)} requests have exactly one root span; the others were split into several traces.{_first_fail(res)}"


def _tenant(state):
    res = R(state)
    pay = [s for s in res.visible("traces", "tempo") if s["key"] == "pay.server"]
    good = [s for s in pay if s["attrs"].get("tenant.id") == "acme"]
    return bool(pay) and len(good) >= 0.95 * len(res.truth), f"{len(good)} of {len(pay)} payment spans carry tenant.id=acme (baggage must be propagated across every hop)"


def _w3c_everywhere(state):
    cfg, _ = S.parse_services(state["applied"]["services.yaml"], state["world"])
    bad = [n for n in SERVICES if "tracecontext" not in (cfg[n]["env"].get("OTEL_PROPAGATORS", "tracecontext,baggage").lower())]
    return not bad, f"{', '.join(bad)} dropped the W3C tracecontext propagator: the company standard is traceparent everywhere"


LABS.register(
    "otel-broken-trace-propagation",
    title="Traces Break at Every Service Boundary",
    ticket=("Tempo shows each request as three or four unrelated one-service traces. The services were migrated team by team and "
            "each team kept its own propagation format. Company standard is W3C Trace Context (the `traceparent` header) plus W3C Baggage. "
            "Fix it so each user request is ONE trace and the tenant baggage set at the frontend reaches payment."),
    setup=_setup_prop,
    tasks=[
        ("whole", "Every user request is one complete trace (all spans under one trace id)", "Use `backend traces` and look at the spans-per-trace and services columns.", p_traces_complete(0.95)),
        ("one_root", "Each trace has exactly one root span", "A second root means a service started a new trace instead of continuing the incoming one.", _one_root),
        ("baggage", "payment spans carry tenant.id=acme", "Baggage is propagated by its own propagator; it must be enabled on both sides of every hop.", _tenant),
    ],
    constraints=[_w3c_everywhere],
    limitations=LIMITATIONS,
)


# ============================================================================================ 8. tail sampling policies

TAIL_POLICIES_BAD = textwrap.indent(dedent("""\
      tail_sampling:
        decision_wait: 10s
        num_traces: 200
        policies:
          - name: keep-errors
            type: status_code
            status_code:
              status_codes: [OK]
          - name: keep-slow
            type: latency
            latency:
              threshold_ms: 5000
          - name: baseline
            type: probabilistic
            probabilistic:
              sampling_percentage: 5
    """), "  ")


def _setup_tail(state):
    cfg = _std(pipeline_traces="[memory_limiter, tail_sampling, batch]", extra_proc=TAIL_POLICIES_BAD)
    setup(state, world(), cfg, svc_yaml())


def _fix_tail(files):
    c = sub(files["collector.yaml"], "status_codes: [OK]", "status_codes: [ERROR]")
    c = sub(c, "threshold_ms: 5000", "threshold_ms: 1000")
    return {**files, "collector.yaml": c}


FIXES["otel-sampling-misconfigured"] = _fix_tail


def _budget(frac):
    def pred(state):
        res, rv = req_stats(state)
        if res.status != "running":
            return False, f"the Collector is {res.status}"
        kept = sum(1 for r in rv if r.kept)
        return 0 < kept <= frac * len(rv), f"{kept} of {len(rv)} requests are stored; the cost budget is at most {int(frac * 100)}% (and not zero)"
    return pred


def _kept_whole(state):
    res, rv = req_stats(state)
    part = [r for r in rv if r.kept and not r.complete]
    return not part, f"{len(part)} stored traces are partial: sampling must keep or drop a trace as a whole"


LABS.register(
    "otel-sampling-misconfigured",
    title="Tail Sampling Throws Away the Traces You Need",
    ticket=("Cost control moved Tempo to tail sampling with a 5% baseline. On-call now cannot find a single failed checkout and "
            "slow checkouts (about 2 s) are missing too, while the volume is as low as promised. Fix the policies: keep every error trace "
            "and every trace slower than 1 s in full, keep the baseline, and stay within a budget of 40% of requests."),
    setup=_setup_tail,
    tasks=[
        ("errors", "Every error request is stored as a complete trace", "Policy status_codes are matched against the span status of the spans the sampler saw.", p_traces_complete(1.0, only="error")),
        ("slow", "Every slow request (about 2 s) is stored as a complete trace", "Compare the latency threshold with the durations in `backend traces`.", p_traces_complete(1.0, only="slow")),
        ("budget", "No more than 40% of requests are stored", "A sampling policy that keeps everything is not a fix.", _budget(0.40)),
        ("whole", "All of the above hold and every stored trace is complete", "Tail sampling decides per trace, never per span.",
         lambda st: p_all(p_traces_complete(1.0, only="error"), p_traces_complete(1.0, only="slow"), _budget(0.40), _kept_whole)(st)),
    ],
    constraints=[],
    limitations=LIMITATIONS,
)


# ============================================================================================ 9. decision_wait / num_traces

TAIL_ASYNC = textwrap.indent(dedent("""\
      tail_sampling:
        decision_wait: 5s
        num_traces: 12
        policies:
          - name: keep-errors
            type: status_code
            status_code:
              status_codes: [ERROR]
    """), "  ")


def _world_async():
    svcs = copy.deepcopy(W.DEFAULT_WORLD["services"])
    svcs["notifier"] = {"lang": "python", "proc": "python3", "route": ""}
    return world(services=svcs, async_delay_ms=8000, async_error_every=7)


def _setup_async(state):
    names = SERVICES + ("notifier",)
    over = {n: {"OTEL_BSP_SCHEDULE_DELAY": "1000"} for n in names}
    cfg = _std(pipeline_traces="[memory_limiter, tail_sampling, batch]", extra_proc=TAIL_ASYNC)
    setup(state, _world_async(), cfg, svc_yaml(over, names=names), extra_env_text=(
        "Note: checkout publishes to the orders queue; the notifier consumes it about 8 seconds after the request and is the part "
        "that fails when an e-mail cannot be sent."))


def _fix_async(files):
    c = sub(files["collector.yaml"], "decision_wait: 5s", "decision_wait: 12s")
    c = sub(c, "num_traces: 12", "num_traces: 200")
    return {**files, "collector.yaml": c}


FIXES["otel-tailsampling-decision-wait-short"] = _fix_async


def _async_errors_kept(state):
    res, rv = req_stats(state)
    want = [r for r in rv if r.i % 7 == 3]
    ok = [r for r in want if r.complete]
    return len(ok) == len(want) and bool(want), f"{len(ok)} of {len(want)} requests whose notification failed are stored as complete traces (the failing span arrives about 8 s after the others)"


def _no_eviction(state):
    res = R(state)
    ev = res.tail.get("evicted", 0) if res.status == "running" else -1
    return ev == 0, f"{ev} traces were evicted from the sampler's buffer before a decision (num_traces is too small for decision_wait x arrival rate)"


LABS.register(
    "otel-tailsampling-decision-wait-short",
    title="Tail Sampling Decides Before the Failing Span Arrives",
    ticket=("After an order is placed, checkout publishes to a queue and the notifier fails 1 in 7 e-mails about 8 seconds later. "
            "The tail sampler is supposed to keep every trace with an error, yet these failures are never stored. Make the "
            "sampler see the whole trace before it decides, without exploding the buffer, and stay within 40% of requests."),
    setup=_setup_async,
    tasks=[
        ("late_errors", "Requests whose notification failed are stored as complete traces", "The error span arrives long after the first spans of its trace.", _async_errors_kept),
        ("no_eviction", "No trace is evicted from the sampler's buffer before a decision", "Buffer need is roughly traces per second x decision_wait; `kubectl logs deploy/otel-collector` prints the counters.", _no_eviction),
        ("budget", "Late failures are kept, nothing is evicted and no more than 40% of requests are stored", "Keep the policies selective.",
         lambda st: p_all(_async_errors_kept, _no_eviction, _budget(0.40))(st)),
    ],
    constraints=[_kept_whole],
    limitations=LIMITATIONS + ["The tail sampler model keeps a decision cache: spans arriving after the decision follow it (sampled or not); trace buffer eviction is oldest-first."],
)


# ============================================================================================ 10. service.name

RES_PROC = textwrap.indent(dedent("""\
      resource/env:
        attributes:
          - key: deployment.environment
            action: upsert
            value: prod
    """), "  ")


def _setup_name(state):
    over = {"payment": {"OTEL_SERVICE_NAME": None, "OTEL_RESOURCE_ATTRIBUTES": "deployment.environment=prod"},
            "inventory": {"OTEL_SERVICE_NAME": "inventory-service"}}
    cfg = _std(pipeline_traces="[memory_limiter, resource/env, batch]", extra_proc=RES_PROC, logs=True)
    cfg = sub(cfg, "      processors: [memory_limiter, batch]\n      exporters: [prometheus]", "      processors: [memory_limiter, resource/env, batch]\n      exporters: [prometheus]")
    cfg = sub(cfg, "      processors: [memory_limiter, batch]\n      exporters: [otlphttp/loki]", "      processors: [memory_limiter, resource/env, batch]\n      exporters: [otlphttp/loki]")
    setup(state, world(), cfg, svc_yaml(over))


def _fix_name(files):
    s = files["services.yaml"]
    s = sub(s, '      OTEL_RESOURCE_ATTRIBUTES: "deployment.environment=prod"', '      OTEL_RESOURCE_ATTRIBUTES: "deployment.environment=prod"\n      OTEL_SERVICE_NAME: "payment"')
    s = sub(s, 'OTEL_SERVICE_NAME: "inventory-service"', 'OTEL_SERVICE_NAME: "inventory"')
    return {**files, "services.yaml": s}


FIXES["otel-resource-detection-missing-servicename"] = _fix_name


def _no_unknown(state):
    res = R(state)
    sp = res.visible("traces", "tempo")
    bad = [s for s in sp if str(s["res"].get("service.name", "")).startswith("unknown_service")]
    return bool(sp) and not bad, f"{len(bad)} spans arrive as {bad[0]['res']['service.name'] if bad else 'unknown_service'}: they cannot be attributed to a team"


def _catalogue(state):
    res = R(state)
    seen = {s["res"].get("service.name") for s in res.visible("traces", "tempo")}
    return seen == set(SERVICES), f"services in Tempo: {', '.join(sorted(map(str, seen)))}; the catalogue names are {', '.join(SERVICES)}"


def _signals_named(state):
    res = R(state)
    out = []
    for sig, be in (("metrics", "prometheus"), ("logs", "loki")):
        seen = {i["res"].get("service.name") for i in res.visible(sig, be)}
        if not set(SERVICES) <= seen or any(not str(n) in SERVICES for n in seen):
            out.append(f"{sig}: {', '.join(sorted(map(str, seen)))}")
    return not out, "metrics and logs must use the same service names as traces (" + "; ".join(out) + ")"


def _env_prod(state):
    res = R(state)
    sp = res.visible("traces", "tempo")
    return bool(sp) and all(s["res"].get("deployment.environment") == "prod" for s in sp), "every span must keep deployment.environment=prod"


LABS.register(
    "otel-resource-detection-missing-servicename",
    title="Spans Arrive as unknown_service and With the Wrong Name",
    ticket=("The service map is full of `unknown_service:java` and `inventory-service`, so alerts cannot be routed. The service "
            "catalogue names are frontend, checkout, payment and inventory. Fix the identity of each service at its source, for traces, "
            "metrics and logs, and keep deployment.environment=prod on everything."),
    setup=_setup_name,
    tasks=[
        ("no_unknown", "No span arrives as unknown_service", "The SDK falls back to unknown_service when neither OTEL_SERVICE_NAME nor service.name in OTEL_RESOURCE_ATTRIBUTES is set.", _no_unknown),
        ("catalogue", "The services in Tempo are exactly frontend, checkout, payment and inventory", "Compare `backend traces` service names with the catalogue.", _catalogue),
        ("all_signals", "Metrics and logs use the same names", "Resource attributes ride on every signal of an SDK.", _signals_named),
    ],
    constraints=[_env_prod],
    limitations=LIMITATIONS,
)


# ============================================================================================ 11. spanmetrics connector

SAMPLER_PROC = textwrap.indent(dedent("""\
      probabilistic_sampler:
        sampling_percentage: 25
    """), "  ")
SPANMETRICS = dedent("""\
    connectors:
      spanmetrics:
        dimensions:
          - name: http.route
    """)


def _setup_spanmetrics(state):
    cfg = _std(pipeline_traces="[memory_limiter, probabilistic_sampler, batch]", extra_proc=SAMPLER_PROC, extra_top="")
    cfg = sub(cfg, "exporters:\n  otlp/tempo", SPANMETRICS + "exporters:\n  otlp/tempo")
    setup(state, world(), cfg, svc_yaml())


def _fix_spanmetrics(files):
    c = files["collector.yaml"]
    c = sub(c, "      receivers: [otlp]\n      processors: [memory_limiter, batch]\n      exporters: [prometheus]",
            "      receivers: [otlp, spanmetrics]\n      processors: [memory_limiter, batch]\n      exporters: [prometheus]")
    c += "    traces/red:\n      receivers: [otlp]\n      processors: [memory_limiter, batch]\n      exporters: [spanmetrics]\n"
    return {**files, "collector.yaml": c}


FIXES["otel-spanmetrics-connector-not-wired"] = _fix_spanmetrics
CALLS = "traces_span_metrics_calls_total"


def _calls(res, svc, error=False):
    pts = S.metric_points(res, CALLS, "prometheus")
    tot = 0
    for (attrs, name), it in pts.items():
        if name != svc or it["attrs"].get("span.kind") != "SPAN_KIND_SERVER":
            continue
        if error and it["attrs"].get("status.code") != "STATUS_CODE_ERROR":
            continue
        tot += it["value"]
    return tot


def _red_exist(state):
    res = R(state)
    miss = [s for s in SERVICES if _calls(res, s) == 0]
    return not miss, f"no {CALLS} series for {', '.join(miss)} in Prometheus (is the spanmetrics connector used as an exporter AND as a receiver?)"


def _true_server(res, svc):
    return sum(1 for r in res.truth + res.health for sp in r["spans"] if sp["service"] == svc and sp["kind"] == 2)


def _red_exact(state):
    res = R(state)
    bad = [(s, _calls(res, s), _true_server(res, s)) for s in SERVICES if _calls(res, s) != _true_server(res, s)]
    return not bad, (f"{bad[0][0]}: {bad[0][1]:.0f} calls counted but the service handled {bad[0][2]}; RED metrics derived from SAMPLED spans undercount" if bad else "")


def _red_errors(state):
    res = R(state)
    want = sum(1 for r in res.truth if r["error"])
    got = _calls(res, "payment", error=True)
    return got == want and want > 0, f"payment error calls: {got:.0f}, the application failed {want} requests"


def _tempo_sampled(state):
    res, rv = req_stats(state)
    f = sum(1 for r in rv if r.kept) / max(1, len(rv))
    return 0 < f <= 0.5, f"Tempo stores {int(f * 100)}% of requests: the cost-saving sampler must stay on the stored traces (and traces must still arrive)"


LABS.register(
    "otel-spanmetrics-connector-not-wired",
    title="RED Metrics From Spans Are Missing, Then Wrong",
    ticket=("The SLO dashboard queries traces_span_metrics_calls_total, but Prometheus has no such series although a spanmetrics "
            "connector is in the config. Wire it so the dashboard works. Careful: Tempo only stores 25% of traces to save money "
            "(keep that), but the SLO numbers must count 100% of the traffic."),
    setup=_setup_spanmetrics,
    tasks=[
        ("exists", "traces_span_metrics_calls_total exists for all four services", "A connector is an exporter in one pipeline and a receiver in another; `otelcol validate` tells you when one side is missing.", _red_exist),
        ("exact", "The call counts equal what each service really handled", "Spans that were sampled out before the connector cannot be counted.", _red_exact),
        ("errors", "Payment's error calls equal the real number of failed requests", "Filter by status.code=STATUS_CODE_ERROR.", _red_errors),
    ],
    constraints=[_tempo_sampled],
    limitations=LIMITATIONS,
)


# ============================================================================================ 12. memory limiter

CFG_MEM = RECEIVERS + dedent("""\
    processors:
      batch: {}
      memory_limiter:
        check_interval: 1s
        limit_mib: 1024
        spike_limit_mib: 256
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
          processors: [batch, memory_limiter]
          exporters: [otlp/tempo]
        metrics:
          receivers: [otlp]
          processors: [batch, memory_limiter]
          exporters: [prometheus]
        logs:
          receivers: [otlp]
          processors: [batch, memory_limiter]
          exporters: [otlphttp/loki]
    """)


def _setup_mem(state):
    w = world(spike={"at_ms": 12000, "dur_ms": 4000, "mem_mib": 600})
    setup(state, w, CFG_MEM, svc_yaml(), extra_env_text="Load profile: a burst from a batch job at t=12 s adds about 600 MiB of in-flight data for 4 s.")


def _fix_mem(files):
    c = files["collector.yaml"]
    c = c.replace("processors: [batch, memory_limiter]", "processors: [memory_limiter, batch]")
    c = sub(c, "limit_mib: 1024", "limit_mib: 400")
    c = sub(c, "spike_limit_mib: 256", "spike_limit_mib: 100")
    return {**files, "collector.yaml": c}


FIXES["otel-collector-memorylimiter-refusing"] = _fix_mem


def _headroom(state):
    res = R(state)
    if not res.col.ok:
        return False, "the Collector configuration is invalid"
    st = S._mem_limiter_state(res.col, res.world)
    if not st["present"]:
        return False, "there is no memory_limiter processor"
    lim, soft, cont = st["limit"], st["soft"], res.world["collector_limit_mib"]
    if lim > 0.8 * cont:
        return False, f"limit_mib {lim:.0f} is more than 80% of the {cont} MiB container limit: the kernel OOM-kills the pod before the limiter acts"
    if soft <= S.BASELINE_MEM_MIB:
        return False, f"soft limit {soft:.0f} MiB (limit - spike) is below the ~{S.BASELINE_MEM_MIB} MiB the Collector uses idle: it would refuse all data"
    return True, ""


def _no_oom(state):
    res = R(state)
    return res.status == "running" and not res.oom, "the Collector container was OOMKilled during the burst and dropped data while restarting"


def _nothing_lost(state):
    res = R(state)
    if res.status != "running":
        return False, "the Collector is not running"
    rv = S.request_view(res, "tempo")
    comp = sum(1 for r in rv if r.complete)
    logs_ok = len(res.visible("logs", "loki")) > 0
    return comp >= 0.99 * len(rv) and logs_ok, f"{comp} of {len(rv)} requests are complete traces; {res.lost_to_restart} items were lost while the pod restarted{', all data was refused by an over-tight limiter' if res.refused_by_limiter else ''}"


def _batch_kept(state):
    col = R(state).col
    for pl in col.pipelines.values():
        if not any((col.comp('processor', p).typ == 'batch') for p in pl.processors):
            return False, f"pipeline {pl.pid} lost its batch processor"
    return True, ""


LABS.register(
    "otel-collector-memorylimiter-refusing",
    title="The Collector Is OOMKilled During a Traffic Burst",
    ticket=("Every night a batch job floods the Collector; the pod is OOMKilled (limit 512 MiB), restarts for about eight seconds and "
            "telemetry from that window is gone. A memory_limiter exists but did not protect it. Make the Collector refuse data politely "
            "instead of dying, and lose nothing."),
    setup=_setup_mem,
    tasks=[
        ("first", "memory_limiter is the first processor of every pipeline", "Processors run in the listed order; what sits in front of the limiter is not protected by it.", p_memory_limiter_first),
        ("limits", "The limits leave the limiter room to act (below 80% of the container limit, soft limit above idle use)", "Docs: set limit_mib to about 80% of the memory available to the Collector.", _headroom),
        ("survives", "The Collector survives the burst without an OOM kill", "Compare the peak (idle + burst) with the container limit and the limiter's soft limit.", _no_oom),
        ("no_loss", "No telemetry is lost: complete traces for 99% of requests and logs present", "Refused data is retried by the SDK; a killed pod loses what it holds.", _nothing_lost),
    ],
    constraints=[_batch_kept],
    limitations=LIMITATIONS + ["Memory use is a scripted number (150 MiB idle plus the burst), not measured."],
)
