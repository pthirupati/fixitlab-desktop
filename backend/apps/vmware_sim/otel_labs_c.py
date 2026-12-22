"""OpenTelemetry labs 13-19: SDK head sampling, SDK-to-Collector transport, semantic conventions, metric temporality,
histogram buckets, series cardinality and batching delay.

Same contract as otel_labs_a/b: a world, two editable files, a checklist graded on what ARRIVES at the backends.
"""

from __future__ import annotations

from . import otel_collector as oc
from . import otel_sim as S
from .otel_labs import FIXES, LABS, LIMITATIONS, R, SERVICES, p_all, req_stats, setup, svc_yaml, _first_fail
from .otel_labs_a import p_memory_limiter_first, sub, world
from .otel_labs_b import _std
from .otel_workload import true_order_duration_s


def _env_all(**kv) -> dict:
    return {n: dict(kv) for n in SERVICES}


def _frac_kept(state):
    res, rv = req_stats(state)
    return res, rv, sum(1 for r in rv if r.kept) / max(1, len(rv))


# ============================================================================================ 13. head sampling not parent-based

def _setup_sampler(state):
    over = {"frontend": {"OTEL_TRACES_SAMPLER": "parentbased_traceidratio", "OTEL_TRACES_SAMPLER_ARG": "0.5"},
            "checkout": {"OTEL_TRACES_SAMPLER": "traceidratio", "OTEL_TRACES_SAMPLER_ARG": "0.5"},
            "payment": {"OTEL_TRACES_SAMPLER": "traceidratio", "OTEL_TRACES_SAMPLER_ARG": "0.2"},
            "inventory": {"OTEL_TRACES_SAMPLER": "traceidratio", "OTEL_TRACES_SAMPLER_ARG": "0.1"}}
    setup(state, world(), _std(), svc_yaml(over))


def _fix_sampler(files):
    s = files["services.yaml"]
    s = sub(s, 'OTEL_TRACES_SAMPLER: "traceidratio"\n      OTEL_TRACES_SAMPLER_ARG: "0.5"', 'OTEL_TRACES_SAMPLER: "parentbased_traceidratio"\n      OTEL_TRACES_SAMPLER_ARG: "0.5"')
    s = sub(s, 'OTEL_TRACES_SAMPLER: "traceidratio"\n      OTEL_TRACES_SAMPLER_ARG: "0.2"', 'OTEL_TRACES_SAMPLER: "parentbased_traceidratio"\n      OTEL_TRACES_SAMPLER_ARG: "0.5"')
    s = sub(s, 'OTEL_TRACES_SAMPLER: "traceidratio"\n      OTEL_TRACES_SAMPLER_ARG: "0.1"', 'OTEL_TRACES_SAMPLER: "parentbased_traceidratio"\n      OTEL_TRACES_SAMPLER_ARG: "0.5"')
    return {**files, "services.yaml": s}


FIXES["otel-sdk-sampler-not-parentbased"] = _fix_sampler


def _kept_complete(state):
    res, rv, f = _frac_kept(state)
    if res.status != "running":
        return False, f"the Collector is {res.status}"
    part = [r for r in rv if r.kept and not r.complete]
    kept = sum(1 for r in rv if r.kept)
    return (not part) and kept > 0, f"{len(part)} of {kept} requests stored in Tempo are partial traces (some services sampled the request, others did not)"


def _volume_half(state):
    res, rv, f = _frac_kept(state)
    return 0.3 <= f <= 0.7, f"Tempo stores {int(f * 100)}% of requests; the agreed head-sampling rate is 50% (accepted: 30-70%)"


def _sampler_final(state):
    res, rv, f = _frac_kept(state)
    full = [r for r in rv if r.kept and r.complete]
    if not (0.3 <= f <= 0.7) or len(full) < 0.3 * len(rv) or any(r.kept and not r.complete for r in rv):
        return False, "every stored request must be a complete trace and about half of the requests must be stored"
    return True, ""


LABS.register(
    "otel-sdk-sampler-not-parentbased",
    title="Half-Sampled Traces: Every Service Rolls Its Own Dice",
    ticket=("To halve the trace volume, each team set its own OTEL_TRACES_SAMPLER. Now Tempo is full of traces that stop after one or two services: "
            "frontend keeps 50%, but checkout, payment and inventory each decide on their own with different ratios. "
            "Agree on one rule: the frontend decides for the whole request (50%) and every other service follows that decision."),
    setup=_setup_sampler,
    tasks=[
        ("complete", "Every request stored in Tempo is a complete trace", "`backend traces` shows traces with fewer spans than a full request (7) or missing services.", _kept_complete),
        ("rate", "Tempo stores about half of the requests (30-70%)", "Keep the 50% ratio at the entry point; sampling nothing or everything is not the fix.", _volume_half),
        ("whole", "Complete traces only, at the agreed rate", "OTEL_TRACES_SAMPLER values starting with parentbased_ honour the caller's sampled flag.", _sampler_final),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS + ["Head sampling is modelled per span with a deterministic hash of the trace id: the same trace id and ratio give the same decision in every service."],
)


# ============================================================================================ 14. SDK to Collector transport

def _setup_transport(state):
    over = {"frontend": {"OTEL_EXPORTER_OTLP_PROTOCOL": "grpc", "OTEL_EXPORTER_OTLP_ENDPOINT": "http://otel-collector:4318"},
            "checkout": {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://otel-collector:4317"},
            "payment": {"OTEL_EXPORTER_OTLP_ENDPOINT": "https://otel-collector:4318"},
            "inventory": {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://otel-collector:4319"}}
    setup(state, world(), _std(logs=True), svc_yaml(over), extra_env_text="Service otel-collector (namespace observability) exposes exactly 4317 (OTLP gRPC) and 4318 (OTLP HTTP), both plaintext.")


def _fix_transport(files):
    return {**files, "services.yaml": svc_yaml()}


FIXES["otel-sdk-protocol-endpoint-mismatch"] = _fix_transport


def _exports(names, label):
    def pred(state):
        res = R(state)
        bad = [(n, res.reach[(n, "traces")][1]) for n in names if not res.reach[(n, "traces")][0]]
        return not bad, (f"{bad[0][0]} cannot export: {bad[0][1]}" if bad else "")
    return pred


def _transport_final(state):
    res, rv = req_stats(state)
    ok = sum(1 for r in rv if r.complete)
    sig = {s: {i["res"].get("service.name") for i in res.visible(s)} for s in ("metrics", "logs")}
    miss = [f"{s} from {n}" for s in sig for n in SERVICES if n not in sig[s]]
    if ok < 0.95 * len(rv):
        return False, f"only {ok} of {len(rv)} requests are complete traces in Tempo.{_first_fail(res)}"
    return (not miss), ("missing in the backends: " + ", ".join(miss[:3]) if miss else "")


def _receivers_plain_and_open(state):
    res = R(state)
    for (k, cid), c in res.col.comps.items():
        if k == "receiver" and c.typ == "otlp":
            for proto in ("grpc", "http"):
                ep = oc.listen_endpoint(c.cfg, proto)
                if ep and ep[0] in S.LOOPBACK:
                    return False, f"the OTLP {proto} receiver was bound to {ep[0]}: not reachable from other pods"
                if (((c.cfg.get("protocols") or {}).get(proto)) or {}).get("tls"):
                    return False, "TLS was switched on at the receiver: fix the clients, the receivers keep their plaintext design"
    return True, ""


LABS.register(
    "otel-sdk-protocol-endpoint-mismatch",
    title="Four Services, Four Different Ways to Miss the Collector",
    ticket=("After the platform rollout no service exports telemetry and every SDK log is full of connection errors. The four Deployments each got a "
            "hand-edited OTLP setting: protocol and port do not belong together, one URL has the wrong scheme and one points to a port the Service does not expose. "
            "Make all four export to the Collector (traces, metrics and logs)."),
    setup=_setup_transport,
    tasks=[
        ("frontend_checkout", "frontend and checkout export to the Collector", "`kubectl logs deploy/frontend` prints the SDK error; gRPC is OTLP on 4317, HTTP/protobuf is OTLP on 4318.", _exports(("frontend", "checkout"), "")),
        ("payment_inventory", "payment and inventory export to the Collector", "An https:// endpoint needs a TLS receiver; the Service only exposes two ports (see environment.txt).", _exports(("payment", "inventory"), "")),
        ("all", "Complete traces, metrics and logs from all four services arrive", "After the rolling restart check `backend summary` and `backend logs`.", lambda st: p_all(_exports(SERVICES, ""), _transport_final)(st)),
    ],
    constraints=[_receivers_plain_and_open],
    limitations=LIMITATIONS,
)


# ============================================================================================ 15. semantic-convention migration

def _setup_semconv(state):
    over = {"checkout": {"OTEL_SEMCONV_STABILITY_OPT_IN": "http-dup"}, "payment": {"OTEL_SEMCONV_STABILITY_OPT_IN": "http"}}
    setup(state, world(), _std(), svc_yaml(over))


def _fix_semconv(files):
    s = files["services.yaml"]
    s = s.replace('OTEL_SEMCONV_STABILITY_OPT_IN: "http-dup"', 'OTEL_SEMCONV_STABILITY_OPT_IN: "http/dup"')
    s = s.replace('OTEL_SEMCONV_STABILITY_OPT_IN: "http"', 'OTEL_SEMCONV_STABILITY_OPT_IN: "http/dup"')
    for n in ("frontend", "inventory"):
        s = sub(s, f'  {n}:\n    env:\n      OTEL_SERVICE_NAME: "{n}"\n', f'  {n}:\n    env:\n      OTEL_SERVICE_NAME: "{n}"\n      OTEL_SEMCONV_STABILITY_OPT_IN: "http/dup"\n')
    return {**files, "services.yaml": s}


FIXES["otel-semconv-http-migration"] = _fix_semconv
NEW_HIST, OLD_HIST = "http_server_request_duration_seconds", "http_server_duration_milliseconds"


def _series_for(res, name):
    return {k[1] for k in S.metric_points(res, name, "prometheus")}


def _have_metric(name, label):
    def pred(state):
        res = R(state)
        miss = [n for n in SERVICES if n not in _series_for(res, name)]
        return not miss, f"{name} ({label}) is missing for {', '.join(miss)}"
    return pred


def _both_attrs(state):
    res = R(state)
    sp = [s for s in res.visible("traces", "tempo") if s["kind"] == 2]
    bad = sorted({s["svc"] for s in sp if not ("http.request.method" in s["attrs"] and "http.method" in s["attrs"])})
    return bool(sp) and not bad, f"server spans of {', '.join(bad) or 'all services'} do not carry both the stable (http.request.method) and the legacy (http.method) attributes"


LABS.register(
    "otel-semconv-http-migration",
    title="The New Latency Dashboard Is Empty, the Old Alerts Must Not Break",
    ticket=("The platform team moved the SLO dashboard to the stable HTTP metric http_server_request_duration_seconds, but it is empty for most services. "
            "The old alerts still use http_server_duration_milliseconds and must keep working until the migration ends next quarter. "
            "Make every service emit BOTH the stable and the legacy HTTP telemetry."),
    setup=_setup_semconv,
    tasks=[
        ("new", "http_server_request_duration_seconds exists for all four services", "The SDK switch is OTEL_SEMCONV_STABILITY_OPT_IN; look at each service's value in services.yaml.", _have_metric(NEW_HIST, "stable")),
        ("old", "http_server_duration_milliseconds still exists for all four services", "An opt-in of plain `http` stops the legacy telemetry; the migration value emits both.", _have_metric(OLD_HIST, "legacy")),
        ("all", "Both metric families and both attribute sets exist for every service", "Spans use the same switch: check `backend trace <id>` for http.method and http.request.method.",
         lambda st: p_all(_have_metric(NEW_HIST, "stable"), _have_metric(OLD_HIST, "legacy"), _both_attrs)(st)),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS,
)


# ============================================================================================ 16. delta temporality vs the Prometheus exporter

def _setup_delta(state):
    setup(state, world(), _std(), svc_yaml(_env_all(OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE="delta")),
          extra_env_text="Prometheus scrapes otel-collector:8889 (the Collector's prometheus exporter). The other backend of the platform wants delta; Prometheus needs cumulative.")


def _fix_delta(files):
    s = files["services.yaml"].replace('OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE: "delta"', 'OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE: "cumulative"')
    return {**files, "services.yaml": s}


FIXES["otel-metrics-delta-temporality"] = _fix_delta


def _metrics_arrive(state):
    res = R(state)
    seen = {i["res"].get("service.name") for i in res.visible("metrics", "prometheus")}
    miss = [n for n in SERVICES if n not in seen]
    return not miss, f"metrics from {', '.join(miss)} never reach Prometheus.{_first_fail(res)}"


def _orders_exact(state):
    res = R(state)
    want = sum(1 for r in res.truth if not r["error"])
    pts = S.metric_points(res, "app_orders_placed_total", "prometheus")
    got = sum(p["value"] for p in pts.values())
    return got == want and want > 0, f"app_orders_placed_total is {got:.0f} in Prometheus, the shop placed {want} orders"


def _hist_counts_exact(state):
    res = R(state)
    want = sum(1 for r in res.truth + res.health for sp in r["spans"] if sp["service"] == "frontend" and sp["kind"] == 2)
    pts = S.metric_points(res, "http_server_duration_milliseconds", "prometheus")
    got = sum(p["count"] for k, p in pts.items() if k[1] == "frontend")
    return got == want, f"http_server_duration_milliseconds counts {got} frontend requests; the frontend served {want}"


LABS.register(
    "otel-metrics-delta-temporality",
    title="Metrics Vanish Between the SDK and Prometheus",
    ticket=("Since the SDKs were switched to delta temporality for the new analytics backend, Prometheus has no application metrics at all. "
            "The Collector log says data points were dropped. Prometheus must show the true totals again (orders placed, frontend request counts). "
            "Fix it where it is cheapest to fix it correctly."),
    setup=_setup_delta,
    tasks=[
        ("arrive", "Metrics from all four services are stored in Prometheus", "`kubectl logs deploy/otel-collector` names what the prometheus exporter refuses; compare the SDK preference with what it supports.", _metrics_arrive),
        ("orders", "app_orders_placed_total equals the number of orders placed", "A counter must be a running total; a delta point is only the increase in one export interval.", _orders_exact),
        ("counts", "http_server_duration_milliseconds counts equal the requests the frontend served", "Compare the histogram count with the number of requests (spans) in `backend summary`.",
         lambda st: p_all(_metrics_arrive, _orders_exact, _hist_counts_exact)(st)),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS + ["The prometheus exporter model drops delta data points (as the real one does); the deltatocumulative processor accumulates them per series."],
)


# ============================================================================================ 17. histogram bucket boundaries (SDK views)

BAD_VIEW = """\
    views:
      - selector:
          instrument_name: "checkout.order.duration"
        stream:
          aggregation:
            explicit_bucket_histogram:
              boundaries: [10, 50, 100, 500, 1000]
"""


def _setup_hist(state):
    base = svc_yaml(None)
    base = sub(base, '  checkout:\n    env:\n      OTEL_SERVICE_NAME: "checkout"\n      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4318"\n',
               '  checkout:\n    env:\n      OTEL_SERVICE_NAME: "checkout"\n      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4318"\n' + BAD_VIEW)
    setup(state, world(custom_histogram=True), _std(), base,
          extra_env_text="checkout.order.duration is a custom histogram in SECONDS (unit s). Prometheus metric: checkout_order_duration_seconds.")


def _fix_hist(files):
    return {**files, "services.yaml": sub(files["services.yaml"], "boundaries: [10, 50, 100, 500, 1000]",
                                          "boundaries: [0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 1.5, 2.5, 5]")}


FIXES["otel-histogram-bucket-views"] = _fix_hist


def _order_hist(res):
    pts = S.metric_points(res, "checkout_order_duration_seconds", "prometheus")
    return next(iter(pts.values()), None)


def _true_q(res, q):
    vals = sorted(true_order_duration_s(res.world, r["i"]) for r in res.truth)
    return vals[min(len(vals) - 1, int(q * len(vals)))]


def _q_ok(q, tol):
    def pred(state):
        res = R(state)
        h = _order_hist(res)
        if not h:
            return False, f"checkout_order_duration_seconds is not in Prometheus.{_first_fail(res)}"
        got = S.hist_quantile(q, h["bounds"], h["buckets"])
        true = _true_q(res, q)
        return abs(got - true) <= tol * true, f"histogram_quantile({q}) gives {got:.3f} s but the real p{int(q * 100)} is about {true:.3f} s (buckets: {h['bounds']})"
    return pred


def _hist_keeps_labels(state):
    res = R(state)
    h = _order_hist(res)
    return bool(h) and h["attrs"].get("payment.method") == "card" and h["count"] == len(res.truth), "the histogram must keep the payment.method label and count every order"


LABS.register(
    "otel-histogram-bucket-views",
    title="The p95 Order Latency Reads 1000 Seconds",
    ticket=("The checkout.order.duration histogram (seconds) shows a nonsense p95 in Prometheus. Someone added a metric view with explicit bucket boundaries "
            "copied from a milliseconds-based service. Orders really take tens of milliseconds, with a few slow ones above a second. "
            "Make histogram_quantile() accurate for p50 and p95 and keep the payment.method label."),
    setup=_setup_hist,
    tasks=[
        ("p50", "histogram_quantile(0.5) is within 35% of the real median", "Compare the bucket boundaries with the unit of the instrument (seconds).", _q_ok(0.5, 0.35)),
        ("p95", "histogram_quantile(0.95) is within 35% of the real p95", "The slow orders (about 1.1 s) need buckets around one second.", _q_ok(0.95, 0.35)),
        ("labels", "All orders are counted, the payment.method label is kept and both quantiles are accurate", "Edit the view of checkout in services.yaml.",
         lambda st: p_all(_q_ok(0.5, 0.35), _q_ok(0.95, 0.35), _hist_keeps_labels)(st)),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS,
)


# ============================================================================================ 18. series cardinality

def _setup_card(state):
    setup(state, world(metric_high_card=True), _std(), svc_yaml(),
          extra_env_text="Prometheus budget for this metric: at most 24 series in total. The frontend adds the attribute user.id to http.server.duration.")


def _fix_card(files):
    s = files["services.yaml"]
    view = ("    views:\n      - selector:\n          instrument_name: \"http.server.duration\"\n        stream:\n          attribute_keys:\n"
            "            included: [http.route, http.method, http.status_code]\n")
    s = sub(s, '  frontend:\n    env:\n      OTEL_SERVICE_NAME: "frontend"\n      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4318"\n',
            '  frontend:\n    env:\n      OTEL_SERVICE_NAME: "frontend"\n      OTEL_EXPORTER_OTLP_ENDPOINT: "http://otel-collector:4318"\n' + view)
    return {**files, "services.yaml": s}


FIXES["otel-metric-cardinality-user-id"] = _fix_card


def _n_series(res):
    return len(S.metric_points(res, OLD_HIST, "prometheus"))


def _series_budget(state):
    res = R(state)
    n = _n_series(res)
    return 0 < n <= 24, f"{OLD_HIST} has {n} series in Prometheus; the budget is 24"


def _route_status_kept(state):
    res = R(state)
    pts = S.metric_points(res, OLD_HIST, "prometheus")
    fe = [p for k, p in pts.items() if k[1] == "frontend"]
    ok = bool(fe) and all("http.route" in p["attrs"] and "http.status_code" in p["attrs"] for p in fe) and not any("user.id" in p["attrs"] for p in fe)
    return ok, "frontend series must keep http.route and http.status_code and lose user.id"


def _card_totals(state):
    res = R(state)
    want = sum(1 for r in res.truth + res.health for sp in r["spans"] if sp["service"] == "frontend" and sp["kind"] == 2)
    got = sum(p["count"] for k, p in S.metric_points(res, OLD_HIST, "prometheus").items() if k[1] == "frontend")
    return got == want, (f"the frontend histogram counts add up to {got}, but it served {want} requests: removing a label after the SDK "
                         "leaves several points for one series and the last one wins; aggregate before export")


LABS.register(
    "otel-metric-cardinality-user-id",
    title="Prometheus Is Drowning in One Series per User",
    ticket=("Prometheus memory climbs after a release: http_server_duration_milliseconds has one series per user because the frontend started adding user.id as a metric attribute. "
            "Get the metric back to the agreed 24 series, keep http.route and http.status_code (the SLO dashboards use them) "
            "and do not lose any request from the counts."),
    setup=_setup_card,
    tasks=[
        ("budget", "http_server_duration_milliseconds has at most 24 series", "`backend metrics http_server_duration` prints one row per series; count the user.id values.", _series_budget),
        ("labels", "The frontend series keep http.route and http.status_code and have no user.id", "Metric attributes are chosen where the measurement is recorded.", _route_status_kept),
        ("totals", "The frontend counts still add up to the requests served", "Dropping the label further down the pipeline does not merge the series.",
         lambda st: p_all(_series_budget, _route_status_kept, _card_totals)(st)),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS + ["The Collector model does not aggregate metric points that become identical after an attribute is deleted; a metric view in the SDK does."],
)


# ============================================================================================ 19. batching delay (SDK and Collector)

def _cfg_slow_batch():
    c = _std()
    c = sub(c, "  batch: {}\n", "  batch:\n    timeout: 90s\n    send_batch_size: 100000\n")
    return c


def _setup_lag(state):
    setup(state, world(), _cfg_slow_batch(), svc_yaml({"payment": {"OTEL_BSP_SCHEDULE_DELAY": "60000"}}),
          extra_env_text="Service level objective: a span is searchable in Tempo within 15 seconds of its end.")


def _fix_lag(files):
    c = sub(files["collector.yaml"], "timeout: 90s\n    send_batch_size: 100000", "timeout: 2s\n    send_batch_size: 8192")
    s = sub(files["services.yaml"], '      OTEL_BSP_SCHEDULE_DELAY: "60000"\n', "")
    return {"collector.yaml": c, "services.yaml": s}


FIXES["otel-batching-delay-slow-traces"] = _fix_lag


def _lag(res, services=None, exclude=None):
    lags = sorted(i["arrival"] - i["end"] for i in res.visible("traces", "tempo")
                  if (not services or i["svc"] in services) and (not exclude or i["svc"] not in exclude))
    return lags


def _p95(v):
    return v[int(0.95 * (len(v) - 1))] if v else float("inf")


def _lag_pred(include=None, exclude=None, label=""):
    def pred(state):
        res = R(state)
        if res.status != "running":
            return False, f"the Collector is {res.status}"
        v = _lag(res, include, exclude)
        if not v:
            return False, f"no {label} spans have reached Tempo within the observation window"
        p = _p95(v)
        return p <= 15000, f"{label} spans appear in Tempo {p / 1000:.0f} s after they end (the objective is 15 s)"
    return pred


def _batching_kept(state):
    res = R(state)
    for pl in res.col.pipelines.values():
        if pl.signal == "traces":
            b = [res.col.comp("processor", p) for p in pl.processors if res.col.comp("processor", p).typ == "batch"]
            if not b:
                return False, "the traces pipeline no longer batches (batching reduces export calls: keep it, with a sensible timeout)"
    return True, ""


LABS.register(
    "otel-batching-delay-slow-traces",
    title="Traces Show Up in Tempo a Minute and a Half Late",
    ticket=("During incidents the on-call engineer sees traces only after a minute or more, and spans of payment are sometimes not there at all. "
            "Two batching settings pile up: one in the Collector and one in a single service. Bring every service under 15 seconds from span end to Tempo "
            "without turning batching off."),
    setup=_setup_lag,
    tasks=[
        ("collector", "frontend, checkout and inventory spans appear within 15 s", "The batch processor flushes after `timeout` or `send_batch_size` items, whichever comes first.", _lag_pred(exclude=("payment",), label="frontend/checkout/inventory")),
        ("payment", "payment spans appear within 15 s", "payment's SDK has its own batch span processor schedule: OTEL_BSP_SCHEDULE_DELAY.", _lag_pred(include=("payment",), label="payment")),
        ("all", "Every service is under 15 s and batching is still on", "A batch timeout of a few seconds is normal; zero batching is not the answer.",
         lambda st: p_all(_lag_pred(label="all"), _batching_kept)(st)),
    ],
    constraints=[p_memory_limiter_first],
    limitations=LIMITATIONS,
)
