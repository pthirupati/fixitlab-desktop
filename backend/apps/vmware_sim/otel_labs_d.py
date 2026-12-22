"""OpenTelemetry labs 20-27: log/trace correlation, backend path and tenant, consistent sampling across signals, resource attribute
policy, the health_check extension, RED metrics hygiene, the Prometheus receiver and OTTL masking.
"""

from __future__ import annotations

import copy
import re
import textwrap

from . import otel_collector as oc
from . import otel_sim as S
from .otel_labs import BACKENDS, FIXES, LABS, LIMITATIONS, R, SERVICES, dedent, p_all, req_stats, setup, svc_yaml, _first_fail
from .otel_labs_a import p_memory_limiter_first, sub, world
from .otel_labs_b import _calls, _std


def _indent(text: str) -> str:
    return textwrap.indent(dedent(text), "  ")


# ============================================================================================ 20. log <-> trace correlation

SAMPLER20 = _indent("""\
    probabilistic_sampler:
      sampling_percentage: 20
    """)
TAIL20 = _indent("""\
    tail_sampling:
      decision_wait: 10s
      num_traces: 500
      policies:
        - name: keep-errors
          type: status_code
          status_code:
            status_codes: [ERROR]
        - name: baseline
          type: probabilistic
          probabilistic:
            sampling_percentage: 15
    """)


def _setup_corr(state):
    cfg = _std(pipeline_traces="[memory_limiter, probabilistic_sampler, batch]", extra_proc=SAMPLER20, logs=True)
    setup(state, world(), cfg, svc_yaml(), extra_env_text="checkout is a Python service: its logging instrumentation adds trace ids only when log correlation is enabled.")


def _fix_corr(files):
    c = files["collector.yaml"]
    c = sub(c, SAMPLER20, TAIL20)
    c = sub(c, "[memory_limiter, probabilistic_sampler, batch]", "[memory_limiter, tail_sampling, batch]")
    s = sub(files["services.yaml"], '  checkout:\n    env:\n      OTEL_SERVICE_NAME: "checkout"\n',
            '  checkout:\n    env:\n      OTEL_SERVICE_NAME: "checkout"\n      OTEL_PYTHON_LOG_CORRELATION: "true"\n')
    return {"collector.yaml": c, "services.yaml": s}


FIXES["otel-log-trace-correlation"] = _fix_corr


def _logs_carry_ids(state):
    res = R(state)
    logs = res.visible("logs", "loki")
    if not logs:
        return False, f"no logs reached Loki.{_first_fail(res)}"
    bad = sorted({l["svc"] for l in logs if not l.get("trace_id")})
    return not bad, f"log records of {', '.join(bad)} have no trace_id, so they cannot be joined to a trace"


def _error_logs_resolve(state):
    res, rv = req_stats(state)
    logs = [l for l in res.visible("logs", "loki") if l["severity"] == "ERROR"]
    want = sum(1 for r in res.truth if r["error"])
    if not logs:
        return False, f"no ERROR logs reached Loki.{_first_fail(res)}"
    unresolved = [l for l in logs if not (rv[l["req"]].complete and l["trace_id"] in {t[:32] for t in rv[l["req"]].trace_ids})]
    return (not unresolved) and len(logs) >= want, (f"{len(unresolved)} of {len(logs)} ERROR log lines point to a trace that is not stored in Tempo "
                                                   "(or has no trace id): the trace you click through to must exist")


def _corr_budget(state):
    res, rv = req_stats(state)
    kept = sum(1 for r in rv if r.kept)
    return 0 < kept <= 0.4 * len(rv), f"Tempo stores {kept} of {len(rv)} requests; the budget is 40%"


LABS.register(
    "otel-log-trace-correlation",
    title="The Error Log Links to a Trace That Does Not Exist",
    ticket=("On-call clicks the trace_id of an ERROR log line in Loki and Tempo says 'not found'. Two things are wrong: the Python service logs without a trace id, "
            "and the Collector keeps a random 20% of traces, so most failed requests are not stored. Every ERROR log must lead to its complete trace; "
            "Tempo stays within 40% of requests."),
    setup=_setup_corr,
    tasks=[
        ("ids", "Log records of all four services carry a trace_id", "`backend logs --service checkout` shows the TRACE column empty for one service.", _logs_carry_ids),
        ("resolve", "Every ERROR log line resolves to a complete trace in Tempo", "A random sampler cannot promise to keep the failed requests: decide per trace, after seeing it.", _error_logs_resolve),
        ("all", "Ids on every log line, all ERROR traces stored, at most 40% of requests", "Keep a baseline of ordinary traces too, but stay within budget.",
         lambda st: p_all(_logs_carry_ids, _error_logs_resolve, _corr_budget)(st)),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS,
)


# ============================================================================================ 21. Loki OTLP path and tenant

LOKI_BACKENDS = {**copy.deepcopy(BACKENDS), "loki": {"signals": ["logs"], "http": 3100, "tls": "none", "path": "/otlp", "tenant": "shop"}}


def _setup_loki(state):
    cfg = sub(_std(logs=True), "endpoint: http://loki:3100/otlp\n", "endpoint: http://loki:3100\n")
    setup(state, world(backends=copy.deepcopy(LOKI_BACKENDS)), cfg, svc_yaml(),
          extra_env_text="Loki is multi-tenant: every write needs the header X-Scope-OrgID with the tenant of the shop team (shop). Loki ingests OTLP at /otlp/v1/logs.")


def _fix_loki(files):
    c = sub(files["collector.yaml"], "endpoint: http://loki:3100\n", "endpoint: http://loki:3100/otlp\n    headers:\n      X-Scope-OrgID: shop\n")
    return {**files, "collector.yaml": c}


FIXES["otel-loki-otlp-path-tenant"] = _fix_loki


def _loki_failures(res):
    return [e[2] for e in res.export_failures if e[0] == "otlphttp/loki"]


def _no_404(state):
    res = R(state)
    if res.status != "running":
        return False, f"the Collector is {res.status}: {res.status_detail}"
    bad = [m for m in _loki_failures(res) if "404" in m]
    return not bad, (bad[0] if bad else "")


def _no_tenant_error(state):
    res = R(state)
    if res.status != "running":
        return False, f"the Collector is {res.status}"
    bad = [m for m in _loki_failures(res) if "404" not in m]
    first = _no_404(state)
    if not first[0]:
        return False, "fix the URL first: " + first[1]
    return not bad, (bad[0] if bad else "")


def _loki_all(state):
    res = R(state)
    logs = res.visible("logs", "loki")
    seen = {l["svc"] for l in logs}
    errs = [l for l in logs if l["severity"] == "ERROR" and l["svc"] == "payment"]
    want = sum(1 for r in res.truth if r["error"])
    ok = set(SERVICES) <= seen and len(errs) >= want > 0
    return ok, f"Loki holds logs of {len(seen)} of 4 services and {len(errs)} of {want} payment errors.{_first_fail(res)}"


LABS.register(
    "otel-loki-otlp-path-tenant",
    title="Loki Rejects Every Log Batch: 404, then 401",
    ticket=("Logs stopped reaching Loki after the migration to Loki's native OTLP endpoint. The Collector log shows the exporter failing; "
            "it will show a second, different error as soon as the first one is fixed. Make all four services' logs arrive for the shop tenant."),
    setup=_setup_loki,
    tasks=[
        ("url", "Loki no longer answers 404 to the exporter", "The otlphttp exporter appends /v1/logs to its endpoint; environment.txt says where Loki serves OTLP.", _no_404),
        ("tenant", "Loki accepts the write (tenant header)", "A multi-tenant Loki reads the tenant from the X-Scope-OrgID header; `headers:` is an exporter setting.", _no_tenant_error),
        ("logs", "Logs of all four services and every payment ERROR line are stored", "Check `backend logs --severity ERROR` and `backend summary`.", lambda st: p_all(_no_404, _no_tenant_error, _loki_all)(st)),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS + ["The Loki backend is a model: it checks the request path, the X-Scope-OrgID header and the signal type, nothing else."],
)


# ============================================================================================ 22. consistent probability sampling

def _setup_prob(state):
    procs = _indent("""\
        probabilistic_sampler/traces:
          sampling_percentage: 0.25
        probabilistic_sampler/logs:
          sampling_percentage: 25
          hash_seed: 5
        """)
    cfg = _std(pipeline_traces="[memory_limiter, probabilistic_sampler/traces, batch]", extra_proc=procs, logs=True)
    cfg = sub(cfg, "      processors: [memory_limiter, batch]\n      exporters: [otlphttp/loki]",
              "      processors: [memory_limiter, probabilistic_sampler/logs, batch]\n      exporters: [otlphttp/loki]")
    setup(state, world(), cfg, svc_yaml({"checkout": {"OTEL_PYTHON_LOG_CORRELATION": "true"}}),
          extra_env_text="Target: keep 25% of requests, and for a stored trace keep ALL of its logs (and for a dropped trace none).")


def _fix_prob(files):
    c = sub(files["collector.yaml"], "sampling_percentage: 0.25\n", "sampling_percentage: 25\n    hash_seed: 5\n")
    return {**files, "collector.yaml": c}


FIXES["otel-sampling-consistent-across-signals"] = _fix_prob


def _prob_rate(state):
    res, rv = req_stats(state)
    kept = sum(1 for r in rv if r.kept)
    f = kept / max(1, len(rv))
    return 0.15 <= f <= 0.40, f"Tempo stores {kept} of {len(rv)} requests ({int(f * 100)}%); the target is 25% (accepted 15-40%)"


def _prob_consistent(state):
    res, rv = req_stats(state)
    logreqs = {l["req"] for l in res.visible("logs", "loki")}
    keptreqs = {r.i for r in rv if r.kept}
    only_logs = logreqs - keptreqs
    only_traces = keptreqs - logreqs
    if not keptreqs:
        return False, "no trace is stored, so there is nothing to correlate"
    return (not only_logs and not only_traces), (f"{len(only_logs)} requests have logs but no trace and {len(only_traces)} have a trace but no logs: "
                                                  "both signals must make the same keep/drop decision for a request")


LABS.register(
    "otel-sampling-consistent-across-signals",
    title="Sampled Traces Have No Logs and Sampled Logs Have No Trace",
    ticket=("Cost control added probabilistic samplers to the traces and the logs pipelines to keep 25%. Tempo is nearly empty and Loki holds the logs of "
            "other requests than the traces Tempo has. The samplers must keep 25% of requests and take the SAME decision for the traces and the logs of a request."),
    setup=_setup_prob,
    tasks=[
        ("rate", "Tempo stores about 25% of requests (15-40%)", "sampling_percentage is a percentage: 25 means a quarter, not 0.25.", _prob_rate),
        ("consistent", "Requests with a stored trace have their logs in Loki and no other request has", "Two samplers agree when they use the same percentage and the same hash_seed.", _prob_consistent),
        ("all", "25% of requests, traces and logs consistent", "Compare both processors of the sampler in collector.yaml.", lambda st: p_all(_prob_rate, _prob_consistent)(st)),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS,
)


# ============================================================================================ 23. resource attribute policy

RES23 = _indent("""\
    resource/env:
      attributes:
        - key: deployment.environment
          value: prod
          action: insert
        - key: service.name
          value: shop
          action: upsert
    """)


def _setup_resattr(state):
    cfg = _std(pipeline_traces="[memory_limiter, resource/env, batch]", extra_proc=RES23, logs=True)
    cfg = sub(cfg, "      processors: [memory_limiter, batch]\n      exporters: [otlphttp/loki]",
              "      processors: [memory_limiter, resource/env, batch]\n      exporters: [otlphttp/loki]")
    over = {"payment": {"OTEL_RESOURCE_ATTRIBUTES": "deployment.environment=staging"}}
    setup(state, world(), cfg, svc_yaml(over),
          extra_env_text="Policy: the cluster is production. deployment.environment must be prod on every signal; service.name is whatever the service reports.")


def _fix_resattr(files):
    c = files["collector.yaml"]
    c = sub(c, "        action: insert\n      - key: service.name\n        value: shop\n        action: upsert\n", "        action: upsert\n")
    c = sub(c, "      processors: [memory_limiter, batch]\n      exporters: [prometheus]", "      processors: [memory_limiter, resource/env, batch]\n      exporters: [prometheus]")
    return {**files, "collector.yaml": c}


FIXES["otel-resource-attribute-policy"] = _fix_resattr


def _names_intact(state):
    res = R(state)
    bad = []
    for sig, be in (("traces", "tempo"), ("metrics", "prometheus"), ("logs", "loki")):
        seen = {i["res"].get("service.name") for i in res.visible(sig, be)}
        if seen != set(SERVICES):
            bad.append(f"{sig}: {', '.join(sorted(map(str, seen))) or 'nothing'}")
    return not bad, "service names must stay frontend, checkout, payment and inventory on every signal (" + "; ".join(bad) + ")"


def _env_prod_signals(signals):
    def pred(state):
        res = R(state)
        for sig, be in signals:
            items = res.visible(sig, be)
            if not items:
                return False, f"no {sig} reached {be}.{_first_fail(res)}"
            bad = [i for i in items if i["res"].get("deployment.environment") != "prod"]
            if bad:
                svc = sorted({str(i["res"].get("service.name")) for i in bad})
                return False, f"{len(bad)} {sig} items in {be} do not say deployment.environment=prod (services: {', '.join(svc)})"
        return True, ""
    return pred


LABS.register(
    "otel-resource-attribute-policy",
    title="One Service Says Staging, Metrics Say Nothing and Everything Is Named 'shop'",
    ticket=("A resource processor was added to stamp deployment.environment=prod on all telemetry. Since then the service map has a single service called shop, "
            "payment still shows up as staging, and the cost dashboards (built from metrics) have no environment at all. Restore the real service names "
            "and make every signal of every service say prod."),
    setup=_setup_resattr,
    tasks=[
        ("names", "Service names are intact on traces, metrics and logs", "`backend traces` and `backend logs --service payment`: look at the service column and at what each action of resource/env does.", _names_intact),
        ("traces_logs", "Traces and logs of every service say deployment.environment=prod", "`insert` only sets an attribute that is absent; payment's SDK already set one.", _env_prod_signals((("traces", "tempo"), ("logs", "loki")))),
        ("all", "Names intact and all three signals say prod", "A processor acts only on the pipelines that list it: check metrics.",
         lambda st: p_all(_names_intact, _env_prod_signals((("traces", "tempo"), ("logs", "loki"), ("metrics", "prometheus"))))(st)),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS,
)


# ============================================================================================ 24. health_check extension and readiness

def _setup_health(state):
    cfg = _std(extra_top="extensions:\n  health_check:\n    endpoint: localhost:13133\n")
    setup(state, world(readiness_probe=True), cfg, svc_yaml(),
          extra_env_text="The Deployment has a readinessProbe: GET :13133/ on the pod IP. A pod that is not Ready is removed from the Service endpoints.")


def _fix_health(files):
    c = sub(files["collector.yaml"], "endpoint: localhost:13133", "endpoint: 0.0.0.0:13133")
    c = sub(c, "service:\n  pipelines:", "service:\n  extensions: [health_check]\n  pipelines:")
    return {**files, "collector.yaml": c}


FIXES["otel-health-check-extension-readiness"] = _fix_health


def _hc_enabled(state):
    res = R(state)
    if res.status == "crashloop":
        return False, f"the Collector is {res.status}: {res.status_detail}"
    return not (res.status == "notready" and "not enabled" in res.status_detail), res.status_detail


def _hc_ready(state):
    ok, why = _hc_enabled(state)
    if not ok:
        return False, why
    res = R(state)
    return res.status == "running", res.status_detail or f"the Collector is {res.status}"


def _health_final(state):
    ok, why = _hc_ready(state)
    if not ok:
        return False, why
    res, rv = req_stats(state)
    done = sum(1 for r in rv if r.complete)
    return done >= 0.95 * len(rv), f"the pod is Ready but only {done} of {len(rv)} requests are complete traces.{_first_fail(res)}"


LABS.register(
    "otel-health-check-extension-readiness",
    title="The Collector Pod Is 0/1 Ready and Every SDK Gets Connection Refused",
    ticket=("After adding a readinessProbe to the Collector Deployment the pod never becomes Ready, the Service has no endpoints and no service can export. "
            "A health_check extension is in the configuration. Make the pod Ready so the probe passes, and telemetry flows again."),
    setup=_setup_health,
    tasks=[
        ("enabled", "The health_check extension is enabled in the service", "`kubectl describe pod otel-collector` and `kubectl logs deploy/otel-collector` say what the probe sees; defining an extension is not enough.", _hc_enabled),
        ("ready", "The readiness probe passes on the pod IP", "The probe uses the pod IP: a listener bound to localhost is invisible to the kubelet.", _hc_ready),
        ("flows", "The pod is Ready and complete traces arrive", "After the pod is Ready, query `backend traces`.", _health_final),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS,
)


# ============================================================================================ 25. health checks inflate RED metrics

def _setup_red(state):
    base = _std(pipeline_traces="[memory_limiter, filter/health, probabilistic_sampler, batch]",
                extra_proc=_indent("""\
                    filter/health:
                      error_mode: ignore
                      traces:
                        span:
                          - 'name == "GET /healthz"'
                    probabilistic_sampler:
                      sampling_percentage: 25
                    """),
                extra_top=dedent("""\
                    connectors:
                      spanmetrics:
                        dimensions:
                          - name: http.route
                    """),
                metrics_extra_recv=", spanmetrics",
                extra_pipelines="    traces/red:\n      receivers: [otlp]\n      processors: [memory_limiter, batch]\n      exporters: [spanmetrics]\n")
    setup(state, world(), base, svc_yaml(),
          extra_env_text="Kubernetes probes GET /healthz on the frontend every 1.5 s. SLO call counts must reflect user traffic only; they must also count 100% of it (Tempo samples 25%).")


def _fix_red(files):
    c = sub(files["collector.yaml"], "      processors: [memory_limiter, batch]\n      exporters: [spanmetrics]",
            "      processors: [memory_limiter, filter/health, batch]\n      exporters: [spanmetrics]")
    return {**files, "collector.yaml": c}


FIXES["otel-health-checks-inflate-red-metrics"] = _fix_red


def _red_no_health(state):
    res = R(state)
    pts = S.metric_points(res, "traces_span_metrics_calls_total", "prometheus")
    if not pts:
        return False, f"no span metrics reached Prometheus.{_first_fail(res)}"
    bad = [k for k in pts if '"/healthz"' in k[0]]
    return not bad, f"span metrics still count health-check calls (series with http.route=/healthz: {len(bad)})"


def _red_user_traffic(state):
    res = R(state)
    want = {s: sum(1 for r in res.truth for sp in r["spans"] if sp["service"] == s and sp["kind"] == 2) for s in SERVICES}
    bad = [(s, _calls(res, s), want[s]) for s in SERVICES if _calls(res, s) != want[s]]
    return not bad, (f"{bad[0][0]}: {bad[0][1]:.0f} calls counted, the service handled {bad[0][2]} user requests" if bad else "")


def _tempo_clean(state):
    res, rv = req_stats(state)
    sp = res.visible("traces", "tempo")
    h = [s for s in sp if s["attrs"].get("http.route") == "/healthz"]
    kept = sum(1 for r in rv if r.kept) / max(1, len(rv))
    return bool(sp) and not h and 0 < kept <= 0.5, "Tempo must hold no health-check spans and stay sampled (at most half of the requests, not none)"


LABS.register(
    "otel-health-checks-inflate-red-metrics",
    title="The SLO Counts 80 Frontend Requests but Users Made 60",
    ticket=("The availability SLO is computed from traces_span_metrics_calls_total and the frontend's numbers are 33% too high: Kubernetes health probes "
            "(GET /healthz) are counted as traffic. A filter already keeps them out of Tempo, but the span metrics come from another pipeline. "
            "The numbers must equal real user requests for every service, unsampled."),
    setup=_setup_red,
    tasks=[
        ("no_health", "No span-metrics series counts GET /healthz", "A processor only affects the pipeline it is listed in; compare the processors of the two traces pipelines.", _red_no_health),
        ("exact", "Every service's call count equals the user requests it handled", "Count only user traffic: 60 requests, not sampled.", _red_user_traffic),
        ("all", "Counts exact, Tempo free of health checks and still sampled", "Do not move the sampler in front of the spanmetrics connector.", lambda st: p_all(_red_no_health, _red_user_traffic, _tempo_clean)(st)),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS,
)


# ============================================================================================ 26. Prometheus receiver scrape

BILLING = [{"name": "billing_invoices_total", "mono": True, "value": 4821}, {"name": "billing_queue_depth", "mono": False, "value": 12}]


def _setup_scrape(state):
    recv = dedent("""\
        receivers:
          otlp:
            protocols:
              grpc:
                endpoint: 0.0.0.0:4317
              http:
                endpoint: 0.0.0.0:4318
          prometheus/billing:
            config:
              scrape_configs:
                - job_name: billing
                  scrape_interval: 15s
                  static_configs:
                    - targets: ['billing:9120']
        """)
    cfg = _std()
    cfg = cfg.split("processors:", 1)
    cfg = recv + "processors:" + cfg[1]
    setup(state, world(scrape_targets={"billing:9102": BILLING}), cfg, svc_yaml())


def _fix_scrape(files):
    c = sub(files["collector.yaml"], "billing:9120", "billing:9102")
    c = sub(c, "      receivers: [otlp]\n      processors: [memory_limiter, batch]\n      exporters: [prometheus]", "      receivers: [otlp, prometheus/billing]\n      processors: [memory_limiter, batch]\n      exporters: [prometheus]")
    return {**files, "collector.yaml": c}


FIXES["otel-prometheus-receiver-scrape-billing"] = _fix_scrape


def _scrape_targets_exist(state):
    res = R(state)
    for (k, cid), c in res.col.comps.items():
        if k == "receiver" and c.typ == "prometheus":
            for job in ((c.cfg.get("config") or {}).get("scrape_configs") or []):
                for sc in job.get("static_configs") or []:
                    for t in sc.get("targets") or []:
                        if t not in res.world["scrape_targets"]:
                            return False, f"job {job.get('job_name')}: target {t} does not answer (connection refused); the exporter listens on a different port (see environment.txt)"
    return True, ""


def _billing_arrives(state):
    res = R(state)
    pts = S.metric_points(res, "billing_invoices_total", "prometheus")
    if not pts:
        return False, f"billing_invoices_total is not in Prometheus: is the prometheus receiver used by the metrics pipeline?{_first_fail(res)}"
    return True, ""


def _scrape_final(state):
    res = R(state)
    inv = S.metric_points(res, "billing_invoices_total", "prometheus")
    q = S.metric_points(res, "billing_queue_depth", "prometheus")
    app = {i["res"].get("service.name") for i in res.visible("metrics", "prometheus")} & set(SERVICES)
    ok = (bool(inv) and bool(q) and all(p["attrs"].get("instance") == "billing:9102" and p["attrs"].get("job") == "billing" for p in list(inv.values()) + list(q.values()))
          and sum(p["value"] for p in inv.values()) == 4821 and app == set(SERVICES))
    return ok, "billing_invoices_total (4821) and billing_queue_depth must arrive with job=billing and instance=billing:9102 next to the application metrics of all four services"


LABS.register(
    "otel-prometheus-receiver-scrape-billing",
    title="The Legacy Billing Exporter Is Not Collected",
    ticket=("billing is a legacy service that only exposes Prometheus metrics (billing_invoices_total, billing_queue_depth). The platform wants them collected by the "
            "OpenTelemetry Collector instead of a separate Prometheus job. A prometheus receiver was added but nothing from billing is in Prometheus."),
    setup=_setup_scrape,
    tasks=[
        ("target", "Every scrape target of the prometheus receiver answers", "environment.txt lists the endpoints that can be scraped; compare with the targets in the receiver.", _scrape_targets_exist),
        ("wired", "billing_invoices_total reaches Prometheus", "A receiver that no pipeline lists is only a warning in `otelcol validate`.", lambda st: p_all(_scrape_targets_exist, _billing_arrives)(st)),
        ("all", "Both billing metrics arrive with their job and instance, application metrics still flow", "Keep otlp in the metrics pipeline.", lambda st: p_all(_scrape_targets_exist, _billing_arrives, _scrape_final)(st)),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS + ["Scraped series are authored by the lab (constant values); relabelling and staleness are not modelled."],
)


# ============================================================================================ 27. OTTL masking

MASK27 = _indent("""\
    transform/mask:
      error_mode: ignore
      trace_statements:
        - context: resource
          statements:
            - replace_pattern(attributes["user.email"], "^[^@]+", "***")
    """)


def _setup_mask(state):
    cfg = _std(pipeline_traces="[memory_limiter, transform/mask, batch]", extra_proc=MASK27, logs=True)
    setup(state, world(), cfg, svc_yaml(), extra_env_text="Analytics needs the e-mail DOMAIN of customers but must never see the local part. Expected value: ***@example.com")


def _fix_mask(files):
    c = sub(files["collector.yaml"], "      - context: resource\n", "      - context: span\n")
    stmt = '          - replace_pattern(attributes["user.email"], "^[^@]+", "***")\n'
    c = sub(c, stmt, stmt + "    log_statements:\n      - context: log\n        statements:\n" + stmt)
    c = sub(c, "      processors: [memory_limiter, batch]\n      exporters: [otlphttp/loki]", "      processors: [memory_limiter, transform/mask, batch]\n      exporters: [otlphttp/loki]")
    return {**files, "collector.yaml": c}


FIXES["otel-ottl-mask-email-domain"] = _fix_mask
RAW = re.compile(r"^[^*@\s][^@\s]*@")


def _masked(signal, backend):
    def pred(state):
        res = R(state)
        items = [i for i in res.visible(signal, backend) if "user.email" in (i.get("attrs") or {})]
        if not items:
            return False, f"no {signal} with a user.email attribute reached {backend}.{_first_fail(res)}"
        raw = [i for i in items if RAW.match(str(i["attrs"]["user.email"]))]
        wrong = [i for i in items if i["attrs"]["user.email"] != "***@example.com"]
        if raw:
            return False, f"{len(raw)} of {len(items)} {signal} in {backend} still carry the local part of an e-mail address"
        return not wrong, f"{len(wrong)} {signal} have a user.email that is not ***@example.com (the domain must be kept)"
    return pred


def _mask_intact(state):
    res, rv = req_stats(state)
    fe = [s for s in res.visible("traces", "tempo") if s["key"] == "fe.server"]
    ok = bool(fe) and all(s["attrs"].get("user.id") and s["attrs"].get("http.route") for s in fe) and len(fe) >= 0.95 * len(res.truth)
    return ok, "frontend spans must keep user.id and http.route and every request must still be stored"


LABS.register(
    "otel-ottl-mask-email-domain",
    title="The OTTL Mask Statement Runs and Changes Nothing",
    ticket=("Security asked for customer e-mails to be masked but their domain kept (***@example.com). A transform processor with an OTTL replace_pattern statement was "
            "deployed, yet Tempo and Loki still show the full address. Make the masking work for spans and for logs without losing user.id or http.route."),
    setup=_setup_mask,
    tasks=[
        ("spans", "Spans in Tempo carry ***@example.com", "The attribute is on the span: the OTTL context decides which telemetry a path refers to (resource, scope, span, log).", _masked("traces", "tempo")),
        ("logs", "Log records in Loki carry ***@example.com", "Logs need their own log_statements block and a pipeline that lists the processor.", _masked("logs", "loki")),
        ("all", "Spans and logs masked, user.id and http.route kept", "Mask only user.email.", lambda st: p_all(_masked("traces", "tempo"), _masked("logs", "loki"), _mask_intact)(st)),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS,
)
