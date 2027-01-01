"""
In-memory Grafana + Prometheus monitoring simulator for training labs.

Replicates a realistic observability stack so a learner can open an in-app
Grafana-like UI (dashboards, panels, template variables, alert rules, contact
points, datasources) and a Prometheus/PromQL UI (targets, query box returning
mock series, recording/alerting rules, Alertmanager routing).

This engine renders the *UI* and lets the learner inspect/diagnose the fault.
Scenario completion is graded independently through the standard fail-closed
file-marker recipe (check.sh `grep -q FIXED-OK <file>` + scenario_presets.py),
so the simulator never auto-passes a lab. The `apply_action` hook lets the UI
re-derive panel/target/alert health from the *real* repaired config when a
scenario's fix has been applied, but health here is cosmetic — it does not feed
the validation engine.

No external Grafana/Prometheus process is required; everything is mock state in
the Django cache (Redis in production) for multi-worker safety.
"""

from __future__ import annotations

import copy
import json
import logging
import math
import random
import re
import time
from typing import Any

from apps.labs.provisioner.simulation import company_env, sim_adapters, sim_graph, sim_store

from . import monitoring_graded
from . import company_net
from .monitoring_labs import LABS
from .monitoring_v2_facades import apply_v2_action, ensure_v2

logger = logging.getLogger(__name__)

SESSION_TTL = 7200  # 2-hour TTL matching VMware/K8s/Docker sessions

# Sessions stored in Django cache. Two personas share one engine + state:
#   - "grafana"     → Grafana-first UI (dashboards/panels/alerts)
#   - "prometheus"  → Prometheus-first UI (targets/PromQL/rules)
# The state object carries BOTH so a Grafana lab can still show its datasource's
# Prometheus targets, and a Prometheus lab can still render a dashboard preview.


def _session_key(session_id: str) -> str:
    return f"monitoring_session:{session_id}"


def _load_session(session_id: str) -> dict | None:
    return sim_store.load(session_id, "monitoring")


def _save_session(session_id: str, entry: dict) -> None:
    sim_store.save(session_id, "monitoring", entry)


def _now() -> float:
    return time.time()


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ---------------------------------------------------------------------------
# Mock time-series generation + a small PromQL evaluator
# ---------------------------------------------------------------------------

# Base series families the simulated Prometheus "scrapes". Each is a function of
# (label-set, t) so the same query is stable within a session but still wiggles.
_INSTANCES = ["node-1:9100", "node-2:9100", "node-3:9100"]
_JOBS = {
    "node": _INSTANCES,
    "prometheus": ["localhost:9090"],
    "blackbox": ["https://api.example.com", "https://www.example.com"],
    "api-server": ["api-1:8080", "api-2:8080"],
}


def _seeded(label: str, base: float, spread: float, t: float, period: float = 300.0) -> float:
    """Deterministic-ish sample for a label at time t."""
    phase = (abs(hash(label)) % 1000) / 1000.0 * math.tau
    wobble = math.sin(t / period + phase) * spread
    jitter = (((int(t) // 15 + abs(hash(label))) % 17) - 8) / 8.0 * (spread * 0.3)
    return round(base + wobble + jitter, 4)


# metric -> the GPU field behind it
_DCGM_METRICS = {"DCGM_FI_DEV_GPU_TEMP": "temp", "DCGM_FI_DEV_POWER_USAGE": "power", "DCGM_FI_DEV_GPU_UTIL": "util",
                 "DCGM_FI_DEV_FB_USED": "fb_used", "DCGM_FI_DEV_ECC_DBE_VOL_TOTAL": "ecc_dbe"}


_EXPORTER_PREFIXES = ("node_", "process_", "go_", "prometheus_", "http_", "promhttp_", "probe_", "scrape_", "grafana_", "kube_",
                      "container_", "pg_", "mysql_", "redis_", "nginx_", "haproxy_", "jvm_", "alertmanager_", "loki_", "tempo_")

_DATASOURCE_HOSTS = {"prometheus", "loki", "tempo", "graphite", "influxdb", "elasticsearch", "mysql", "postgres", "localhost",
                     "127.0.0.1", "monitoring.amazonaws.com", "management.azure.com"}


def _host_port(url: str) -> tuple[str, str]:
    bare = re.sub(r"^[a-z0-9+]+://", "", str(url or "").strip(), flags=re.I).split("/", 1)[0].rsplit("@", 1)[-1]
    host, _, port = bare.partition(":")
    return host.lower(), port


def _known_hosts(state: dict) -> set[str]:
    hosts = set(_DATASOURCE_HOSTS)
    hosts.update(_host_port(d.get("url"))[0] for d in state["grafana"].get("datasources", []) if d.get("status") == "ok")
    hosts.update(_host_port(t.get("instance") or (t.get("labels") or {}).get("instance") or t.get("scrape_url"))[0]
                 for t in state["prometheus"].get("targets", []) if t.get("health") == "up")
    hosts.update(_host_port(i)[0] for instances in _JOBS.values() for i in instances)
    return hosts - {""}


def _promql_error(expr: str) -> str:
    from . import monitoring_promql

    try:
        monitoring_promql.parse(expr)
    except monitoring_promql.PromQLError as exc:
        return str(exc)
    return ""


def _series_for_metric(metric: str, broken: dict, t: float) -> list[dict]:
    """Return a list of {metric:{...labels}, value:[t, "v"]} for a base metric."""
    out: list[dict] = []
    no_data_metrics = set(broken.get("no_data_metrics") or [])
    high_card = broken.get("high_cardinality_metric")

    def emit(labels: dict, value: float) -> None:
        out.append({"metric": {"__name__": metric, **labels}, "value": [t, str(value)]})

    if metric in no_data_metrics:
        return []  # scenario: this metric returns no data

    if metric in _DCGM_METRICS:
        for exporter in broken.get("dcgm") or []:
            for g in exporter["gpus"] if exporter["up"] else []:
                if _DCGM_METRICS[metric] in g:
                    emit({"instance": exporter["instance"], "job": "dcgm-exporter", "Hostname": exporter["host"],
                          "gpu": str(g["gpu"]), "modelName": g["model"]}, g[_DCGM_METRICS[metric]])
    elif metric == "up":
        dependency = broken.get("dependency_down") or []
        down = set(broken.get("targets_down") or []) | {d["instance"] for d in dependency}
        for d in dependency:
            if d["instance"] not in _JOBS.get(d["job"], ()):
                emit({"job": d["job"], "instance": d["instance"]}, 0)
        for job, instances in _JOBS.items():
            for inst in instances:
                val = 0 if inst in down else 1
                emit({"job": job, "instance": inst}, val)
        for exporter in broken.get("dcgm") or []:
            emit({"job": "dcgm-exporter", "instance": exporter["instance"]}, 1 if exporter["up"] else 0)
        # Targets the learner added: the scrape result, so an unreachable one is up == 0.
        for extra in broken.get("added_targets") or []:
            emit({"job": extra["job"], "instance": extra["instance"]}, 1 if extra["up"] else 0)
        # Cross-tech: workloads published by the Linux/k8s side for this session
        # (record_workload on the bridge) surface as real `up` series. Fail-closed
        # — only workloads actually recorded appear, and a stopped one is up == 0.
        for wl in broken.get("workload_targets") or []:
            emit({"job": wl.get("job") or "workload",
                  "instance": wl.get("instance") or wl.get("name")},
                 1 if wl.get("up") else 0)
    elif metric == "node_cpu_seconds_total":
        for inst in _INSTANCES:
            for mode in ("idle", "user", "system", "iowait"):
                emit({"instance": inst, "job": "node", "mode": mode},
                     _seeded(f"{inst}{mode}", 1000 + 200, 50, t) + t / 10)
    elif metric == "node_memory_MemAvailable_bytes":
        for inst in _INSTANCES:
            emit({"instance": inst, "job": "node"},
                 _seeded(inst + "mem", 4.2e9, 4e8, t))
    elif metric == "node_memory_MemTotal_bytes":
        for inst in _INSTANCES:
            emit({"instance": inst, "job": "node"}, 8.0e9)
    elif metric == "node_filesystem_avail_bytes":
        for inst in _INSTANCES:
            for mp in ("/", "/var"):
                base = 5e9 if mp == "/" else 2e9
                emit({"instance": inst, "job": "node", "mountpoint": mp, "fstype": "ext4"},
                     _seeded(inst + mp, base, 3e8, t))
    elif metric == "node_filesystem_size_bytes":
        for inst in _INSTANCES:
            for mp in ("/", "/var"):
                emit({"instance": inst, "job": "node", "mountpoint": mp, "fstype": "ext4"},
                     50e9 if mp == "/" else 20e9)
    elif metric in ("http_requests_total", "http_request_duration_seconds_count"):
        codes = ["200", "200", "200", "500", "404"]
        for inst in _JOBS["api-server"]:
            for code in set(codes):
                emit({"instance": inst, "job": "api-server", "code": code,
                      "handler": "/api/v1/orders"},
                     _seeded(f"{inst}{code}", 5000 if code == "200" else 120, 80, t) + t / 4)
        if high_card == metric:
            # Scenario: an unbounded label (user_id) explodes the series count.
            for i in range(40):
                emit({"instance": "api-1:8080", "job": "api-server", "code": "200",
                      "user_id": f"u{10000 + i}"}, _seeded(f"u{i}", 3, 2, t))
    elif metric == "http_request_duration_seconds_bucket":
        # Cumulative histogram buckets so histogram_quantile() has real data.
        # Bucket counts are monotonic in `le`; the +Inf bucket is the total.
        buckets = ["0.005", "0.01", "0.025", "0.05", "0.1", "0.25", "0.5", "1", "2.5", "5", "+Inf"]
        # A distribution centered around ~120ms: fractions of total per le bound.
        frac = {"0.005": 0.02, "0.01": 0.06, "0.025": 0.18, "0.05": 0.38, "0.1": 0.60,
                "0.25": 0.86, "0.5": 0.95, "1": 0.985, "2.5": 0.996, "5": 0.999, "+Inf": 1.0}
        for inst in _JOBS["api-server"]:
            total = _seeded(f"{inst}hist", 5000, 200, t) + t / 4
            for le in buckets:
                emit({"instance": inst, "job": "api-server", "handler": "/api/v1/orders",
                      "le": le}, round(total * frac[le], 4))
    elif metric == "probe_success":
        down = set(broken.get("targets_down") or [])
        for inst in _JOBS["blackbox"]:
            emit({"instance": inst, "job": "blackbox"}, 0 if inst in down else 1)
    elif metric == "probe_duration_seconds":
        for inst in _JOBS["blackbox"]:
            emit({"instance": inst, "job": "blackbox"}, _seeded(inst + "probe", 0.35, 0.1, t))
    elif metric == "prometheus_tsdb_head_series":
        base = 1.2e6 if high_card else 2.4e5
        emit({"instance": "localhost:9090", "job": "prometheus"}, base + t)
    elif metric == "scrape_duration_seconds":
        for job, instances in _JOBS.items():
            for inst in instances:
                emit({"job": job, "instance": inst}, _seeded(inst + "scrape", 0.08, 0.03, t))
    elif metric.startswith(_EXPORTER_PREFIXES):
        # A metric an exporter of this stack could expose but that is not modelled one by one: a single series.
        emit({"instance": "node-1:9100", "job": "node"}, _seeded(metric, 42, 8, t))
    # Any other name is not in the TSDB: an empty vector, as Prometheus answers.
    return out


_RANGE_RE = re.compile(r"\[(\d+)([smhd])\]")
_FUNC_RE = re.compile(r"^(\w+)\((.*)\)$", re.DOTALL)
_AGG_RE = re.compile(r"^(sum|avg|min|max|count|stddev|stdvar|topk|bottomk|quantile)\s*(?:by\s*\(([^)]*)\))?\s*\((.*)\)$", re.DOTALL)
_SELECTOR_RE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{([^}]*)\})?")

# Realistic per-second increment rate for monotonic counters. `rate()`/`irate()`
# on a counter must yield the *slope* (small per-second number), NOT the huge
# accumulated total. Prometheus computes (v[now]-v[now-Δ])/Δ; with a single
# simulated sample we look up the metric's known growth-per-second here so the
# canonical dashboard exprs (CPU-busy %, request rate, error ratio) evaluate to
# realistic values instead of garbage. Values are per-series *base* rates; the
# actual rate for a given label-set is derived deterministically around it.
_COUNTER_RATES = {
    # node_cpu_seconds_total: seconds-of-CPU accrued per wall-second. On an idle
    # box the 'idle' mode advances ~1.0 s/s per core; busy modes are small.
    "node_cpu_seconds_total": {"idle": 0.82, "user": 0.11, "system": 0.05, "iowait": 0.02,
                               "_default": 0.5},
    # http_requests_total: requests/sec by code. 200s dominate; 500/404 are rare.
    "http_requests_total": {"200": 240.0, "404": 3.5, "500": 1.2, "_default": 10.0},
    "http_request_duration_seconds_count": {"200": 240.0, "404": 3.5, "500": 1.2, "_default": 10.0},
    "http_request_duration_seconds_sum": {"_default": 120.0},
    "node_network_receive_bytes_total": {"_default": 1.4e6},
    "node_network_transmit_bytes_total": {"_default": 9.2e5},
    "node_disk_read_bytes_total": {"_default": 5.1e5},
    "node_disk_written_bytes_total": {"_default": 7.3e5},
}


def _counter_rate_for(metric: str, labels: dict, t: float) -> float:
    """Deterministic-ish per-second rate for a counter series (used by rate/
    irate/increase). Falls back to a small generic slope for unknown counters."""
    table = _COUNTER_RATES.get(metric)
    if table is None:
        # Unknown counter → tiny positive slope with mild wobble so panels draw.
        return round(abs(_seeded(metric + str(sorted(labels.items())), 1.5, 0.4, t)), 4)
    # Key the rate off the most discriminating label present (mode/code), else default.
    key = labels.get("mode") or labels.get("code") or "_default"
    base = table.get(key, table.get("_default", 1.0))
    wob = _seeded(f"{metric}{key}{labels.get('instance', '')}", 0.0, base * 0.08, t)
    return round(max(base + wob, 0.0), 4)


def _parse_selector_labels(label_str: str) -> dict:
    labels: dict[str, str] = {}
    for part in re.findall(r'(\w+)\s*=~?\s*"([^"]*)"', label_str or ""):
        labels[part[0]] = part[1]
    return labels


def _matches(series_labels: dict, want: dict) -> bool:
    for k, v in want.items():
        if k == "__name__":
            continue
        if series_labels.get(k) != v:
            return False
    return True


def _strip_outer_parens(q: str) -> str:
    q = q.strip()
    while q.startswith("(") and q.endswith(")"):
        depth = 0
        balanced = True
        for i, ch in enumerate(q):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i != len(q) - 1:
                    balanced = False
                    break
        if balanced:
            q = q[1:-1].strip()
        else:
            break
    return q


def _split_top_binop(q: str):
    """Find the last top-level binary operator (lowest precedence first:
    +,- then *,/ then comparisons). Returns (left, op, right) or None.
    Quotes and brackets are respected so labels/ranges aren't split."""
    # Operator groups from lowest to highest binding so we split lowest first.
    for ops in (("==", "!=", ">=", "<=", ">", "<"), ("+", "-"), ("*", "/", "%")):
        depth = 0
        in_str = False
        i = len(q) - 1
        while i >= 0:
            ch = q[i]
            if ch == '"':
                in_str = not in_str
            elif not in_str:
                if ch in ")}]":
                    depth += 1
                elif ch in "({[":
                    depth -= 1
                elif depth == 0:
                    for op in ops:
                        if q[i:i + len(op)] == op and i + len(op) <= len(q):
                            # Avoid matching '-' inside a metric/label or a unary minus at start.
                            left = q[:i].strip()
                            right = q[i + len(op):].strip()
                            if left and right and not left.endswith(tuple("=!<>+*/%-")):
                                return left, op, right
            i -= 1
    return None


def _as_scalar(s: str):
    try:
        return float(s)
    except (ValueError, TypeError):
        return None


def eval_promql(query: str, broken: dict, t: float | None = None) -> dict:
    """A pragmatic PromQL evaluator: instant vectors, label filters, a few
    functions (rate/irate/increase pass-through, histogram-free), the common
    aggregations (sum/avg/min/max/count, optional `by`), scalar arithmetic
    (expr +-*/ scalar) and comparison filters (expr > N → keep matching samples).
    Returns Prometheus-style result JSON. This is intentionally a teaching
    approximation, not a real engine."""
    t = t if t is not None else _now()
    q = _strip_outer_parens((query or "").strip())
    if not q:
        return {"status": "error", "error": "empty query", "data": {"resultType": "vector", "result": []}}

    # Binary operations: scalar arithmetic and comparison filters. Handled before
    # functions/aggregations so dashboard exprs like
    #   100 - (avg by(instance)(rate(...)) * 100)
    #   sum(rate(http_requests_total{code="500"}[5m])) / sum(rate(...[5m])) > 0.05
    # evaluate instead of erroring.
    binop = _split_top_binop(q)
    if binop:
        left, op, right = binop
        lscalar = _as_scalar(left)
        rscalar = _as_scalar(right)
        comparators = {">": (lambda a, b: a > b), "<": (lambda a, b: a < b),
                       ">=": (lambda a, b: a >= b), "<=": (lambda a, b: a <= b),
                       "==": (lambda a, b: a == b), "!=": (lambda a, b: a != b)}
        arith = {"+": (lambda a, b: a + b), "-": (lambda a, b: a - b),
                 "*": (lambda a, b: a * b), "/": (lambda a, b: a / b if b else 0.0),
                 "%": (lambda a, b: a % b if b else 0.0)}

        # vector OP scalar (most common) — apply elementwise.
        if rscalar is not None and lscalar is None:
            res = eval_promql(left, broken, t)
            rows = res.get("data", {}).get("result", [])
            out = []
            for r in rows:
                v = float(r["value"][1])
                if op in comparators:
                    if comparators[op](v, rscalar):
                        out.append(r)  # comparison keeps matching samples
                else:
                    out.append({"metric": r["metric"], "value": [t, str(round(arith[op](v, rscalar), 4))]})
            return {"status": "success", "data": {"resultType": "vector", "result": out}}

        # scalar OP vector — e.g. 100 - (...).
        if lscalar is not None and rscalar is None:
            res = eval_promql(right, broken, t)
            rows = res.get("data", {}).get("result", [])
            out = []
            for r in rows:
                v = float(r["value"][1])
                if op in arith:
                    out.append({"metric": r["metric"], "value": [t, str(round(arith[op](lscalar, v), 4))]})
                elif comparators[op](lscalar, v):
                    out.append(r)
            return {"status": "success", "data": {"resultType": "vector", "result": out}}

        # vector OP vector — align by identical label sets, ignoring __name__
        # (so node_filesystem_avail_bytes{...} / node_filesystem_size_bytes{...}
        # matches on instance/mountpoint/fstype).
        def _match_key(labels: dict) -> tuple:
            return tuple(sorted((k, v) for k, v in labels.items() if k != "__name__"))
        lres = eval_promql(left, broken, t).get("data", {}).get("result", [])
        rres = eval_promql(right, broken, t).get("data", {}).get("result", [])
        rindex = {_match_key(r["metric"]): float(r["value"][1]) for r in rres}
        out = []
        for lr in lres:
            key = _match_key(lr["metric"])
            rv = rindex.get(key)
            if rv is None and len(rres) == 1:
                rv = float(rres[0]["value"][1])  # broadcast single right-hand scalar-vector
            if rv is None:
                continue
            lv = float(lr["value"][1])
            if op in arith:
                out.append({"metric": lr["metric"], "value": [t, str(round(arith[op](lv, rv), 4))]})
            elif comparators[op](lv, rv):
                out.append(lr)
        return {"status": "success", "data": {"resultType": "vector", "result": out}}

    # Strip an outer function call we treat as identity over the inner selector
    # (rate, irate, increase, sum_over_time, avg_over_time, rate of counters…).
    m = _AGG_RE.match(q)
    if m:
        agg, by_labels, inner = m.group(1), m.group(2), m.group(3)
        # topk/bottomk/quantile take a leading scalar arg: topk(3, vector).
        k_arg: float | None = None
        if agg in ("topk", "bottomk", "quantile") and "," in inner:
            head, rest = inner.split(",", 1)
            maybe_k = _as_scalar(head.strip())
            if maybe_k is not None:
                k_arg = maybe_k
                inner = rest.strip()
        inner_res = eval_promql(inner, broken, t)
        rows = inner_res.get("data", {}).get("result", [])
        by = [b.strip() for b in (by_labels or "").split(",") if b.strip()]

        # topk/bottomk return the top/bottom N whole *series* (labels preserved),
        # not an aggregated scalar — handle before the grouping reducers.
        if agg in ("topk", "bottomk"):
            n = int(k_arg) if k_arg is not None else len(rows)
            ranked = sorted(rows, key=lambda r: float(r["value"][1]),
                            reverse=(agg == "topk"))
            return {"status": "success",
                    "data": {"resultType": "vector", "result": ranked[:max(n, 0)]}}

        groups: dict[tuple, list[float]] = {}
        group_labels: dict[tuple, dict] = {}
        for r in rows:
            labels = r["metric"]
            key = tuple(labels.get(b, "") for b in by) if by else ("__all__",)
            groups.setdefault(key, []).append(float(r["value"][1]))
            if key not in group_labels:
                group_labels[key] = {b: labels.get(b, "") for b in by}
        result = []
        for key, vals in groups.items():
            if agg == "sum":
                v = sum(vals)
            elif agg == "avg":
                v = sum(vals) / len(vals)
            elif agg == "min":
                v = min(vals)
            elif agg == "max":
                v = max(vals)
            elif agg == "count":
                v = len(vals)
            elif agg in ("stddev", "stdvar"):
                mean = sum(vals) / len(vals)
                var = sum((x - mean) ** 2 for x in vals) / len(vals)
                v = var if agg == "stdvar" else math.sqrt(var)
            elif agg == "quantile":
                sv = sorted(vals)
                phi = min(max(k_arg if k_arg is not None else 0.5, 0.0), 1.0)
                idx = phi * (len(sv) - 1)
                lo = int(math.floor(idx))
                hi = min(lo + 1, len(sv) - 1)
                v = sv[lo] + (sv[hi] - sv[lo]) * (idx - lo)
            else:
                v = len(vals)
            result.append({"metric": group_labels[key], "value": [t, str(round(v, 4))]})
        return {"status": "success", "data": {"resultType": "vector", "result": result}}

    fm = _FUNC_RE.match(q)
    if fm and fm.group(1) in (
        "rate", "irate", "increase", "sum_over_time", "avg_over_time",
        "max_over_time", "min_over_time", "delta", "deriv", "histogram_quantile",
        "abs", "ceil", "floor", "round",
    ):
        func = fm.group(1)
        inner = fm.group(2)
        # histogram_quantile(phi, <bucket vector>) — interpolate over le buckets.
        if func == "histogram_quantile" and "," in inner:
            phi_str, inner = inner.split(",", 1)
            phi = _as_scalar(phi_str.strip())
            phi = 0.95 if phi is None else min(max(phi, 0.0), 1.0)
            inner = _RANGE_RE.sub("", inner.strip())
            bres = eval_promql(inner, broken, t)
            brows = bres.get("data", {}).get("result", [])
            # Group buckets by their non-le labels, then interpolate the quantile.
            def _bkey(labels: dict) -> tuple:
                return tuple(sorted((k, v) for k, v in labels.items()
                                    if k not in ("le", "__name__")))
            grouped: dict[tuple, list[tuple]] = {}
            glabels: dict[tuple, dict] = {}
            for r in brows:
                le_raw = r["metric"].get("le")
                if le_raw is None:
                    continue
                le = float("inf") if le_raw in ("+Inf", "Inf") else float(le_raw)
                key = _bkey(r["metric"])
                grouped.setdefault(key, []).append((le, float(r["value"][1])))
                glabels.setdefault(key, {k: v for k, v in r["metric"].items()
                                        if k not in ("le", "__name__")})
            out = []
            for key, pairs in grouped.items():
                pairs.sort(key=lambda p: p[0])
                total = pairs[-1][1] if pairs else 0.0
                if total <= 0:
                    out.append({"metric": glabels[key], "value": [t, "NaN"]})
                    continue
                rank = phi * total
                prev_le, prev_count = 0.0, 0.0
                q = pairs[-1][0]
                for le, count in pairs:
                    if count >= rank:
                        if math.isinf(le):
                            q = prev_le
                        elif count > prev_count:
                            q = prev_le + (le - prev_le) * ((rank - prev_count) / (count - prev_count))
                        else:
                            q = le
                        break
                    prev_le, prev_count = le, count
                out.append({"metric": glabels[key], "value": [t, str(round(q, 4))]})
            return {"status": "success", "data": {"resultType": "vector", "result": out}}
        # Capture the range window (e.g. [5m]) before stripping — increase() over
        # a window is rate*window, so we need the duration in seconds.
        window_s = 0.0
        rm = _RANGE_RE.search(inner)
        if rm:
            mult = {"s": 1, "m": 60, "h": 3600, "d": 86400}.get(rm.group(2), 60)
            window_s = float(rm.group(1)) * mult
        inner = _RANGE_RE.sub("", inner).strip()
        res = eval_promql(inner, broken, t)
        rows = res.get("data", {}).get("result", [])
        # rate/irate/increase/delta/deriv of a *counter*: replace the accumulated
        # total with the counter's true per-second slope. increase() = slope*window.
        if func in ("rate", "irate", "deriv", "delta", "increase"):
            for r in rows:
                name = r["metric"].get("__name__", "")
                if name.endswith("_bucket"):
                    # Histogram bucket counters: preserve the monotonic le-ordering
                    # (needed for histogram_quantile) by scaling the raw cumulative
                    # count into a per-second bucket rate rather than a flat slope.
                    slope = float(r["value"][1]) / (window_s or 300.0)
                else:
                    slope = _counter_rate_for(name, r["metric"], t)
                    if func == "increase":
                        slope *= (window_s or 300.0)
                r["value"][1] = str(round(slope, 4))
        # *_over_time keep the underlying gauge value as-is (identity is fine for
        # a single sample). abs/ceil/floor/round apply the arithmetic transform.
        elif func in ("abs", "ceil", "floor", "round"):
            transform = {"abs": abs, "ceil": math.ceil, "floor": math.floor,
                         "round": round}[func]
            for r in rows:
                r["value"][1] = str(transform(float(r["value"][1])))
        return {"status": "success", "data": {"resultType": "vector", "result": rows}}

    # Plain selector: metric{labels}
    sm = _SELECTOR_RE.match(q)
    if not sm:
        return {"status": "error", "error": f"could not parse query: {q}",
                "data": {"resultType": "vector", "result": []}}
    metric = sm.group(1)
    want = _parse_selector_labels(sm.group(2) or "")
    series = _series_for_metric(metric, broken, t)
    result = [s for s in series if _matches(s["metric"], want)]
    return {"status": "success", "data": {"resultType": "vector", "result": result}}


MAX_RANGE_POINTS = 500


def eval_promql_range(query: str, broken: dict, start=None, end=None, step=None) -> dict:
    """``query`` evaluated at every step from ``start`` to ``end`` (Unix seconds; the last hour in 24 points when not
    given), as a matrix. Each point is the same evaluator at that time."""
    def number(value, default: float) -> float:
        try:
            found = float(value)
        except (TypeError, ValueError):
            return _duration_seconds(value, default) if value else default
        return found if math.isfinite(found) else default

    end = number(end, _now())
    start = min(number(start, end - 3600.0), end)
    step = max(number(step, (end - start) / 24.0), 1.0, (end - start) / MAX_RANGE_POINTS)
    series: dict[str, dict] = {}
    for i in range(int((end - start) // step) + 1):
        t = start + i * step
        instant = eval_promql(query, broken, t)
        if instant.get("status") != "success":
            return instant
        for row in instant["data"]["result"]:
            key = json.dumps(row["metric"], sort_keys=True)
            series.setdefault(key, {"metric": row["metric"], "values": []})["values"].append([t, row["value"][1]])
    return {"status": "success", "data": {"resultType": "matrix", "result": list(series.values())}}


def prometheus_http_api(url_or_path: str, broken: dict | None = None) -> tuple[int, dict]:
    """Prometheus HTTP API surface for curl teaching labs (audit Y3 residual).

    Routes ``/api/v1/query`` and ``/api/v1/query_range`` through :func:`eval_promql`
    so CLI and UI cannot diverge. Returns ``(http_status, body)``.
    """
    from urllib.parse import parse_qs, urlparse

    broken = broken or {}
    raw = (url_or_path or "").strip()
    if not raw:
        return 400, {"status": "error", "error": "empty URL", "data": None}

    if "://" in raw:
        parsed = urlparse(raw)
        path = parsed.path or "/"
        qs = parse_qs(parsed.query)
    elif "?" in raw:
        path, q = raw.split("?", 1)
        qs = parse_qs(q)
    else:
        path, qs = raw, {}

    norm = path.rstrip("/") or "/"
    expr = (qs.get("query") or [""])[0]

    if norm.endswith("/api/v1/query"):
        return 200, eval_promql(expr, broken)

    if norm.endswith("/api/v1/query_range"):
        first = lambda key: (qs.get(key) or [None])[0]  # noqa: E731
        return 200, eval_promql_range(expr, broken, first("start"), first("end"), first("step"))

    if norm.endswith("/-/healthy") or norm.endswith("/-/ready"):
        return 200, {"status": "success"}

    return 404, {
        "status": "error",
        "error": f"Prometheus HTTP API: unknown path {path}",
        "data": None,
    }


# ---------------------------------------------------------------------------
# Alert rule evaluation.
#
# Before this existed, a rule's `state` was whatever the preset or the UI toggle
# last wrote, so authoring a rule with a real expression never changed anything:
# the authoring → evaluation → firing loop was open. Now the rule's own `expr`
# is run through eval_promql and the state is *derived*:
#
#   expr yields no samples          → inactive
#   expr yields samples, for= unmet → pending  (active_since tracks the clock)
#   expr yields samples, for= met   → firing
#
# An active Alertmanager silence whose matchers select the alert keeps the rule
# firing (real Alertmanager silences suppress *notifications*, not evaluation)
# but marks it suppressed so the UI can grey it out.
#
# IMPORTANT (grading): this is deliberately kept out of validate_monitoring_lab.
# Presets force `graf["alert_rules"]` states for the flap/routing scenarios, and
# grading keys off broken["alert_misrouted"] / contact-point config — never off
# a computed rule state. Deriving state must not become a free pass.
# ---------------------------------------------------------------------------

_DURATION_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(ms|s|m|h|d|w)?\s*$")
_DURATION_MULT = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0, "w": 604800.0}


def _duration_seconds(text: Any, default: float = 0.0) -> float:
    """Parse a Prometheus duration ("5m", "0s", "1h30m" → best effort) to seconds."""
    if isinstance(text, (int, float)):
        return float(text)
    raw = str(text or "").strip()
    if not raw:
        return default
    m = _DURATION_RE.match(raw)
    if m:
        return float(m.group(1)) * _DURATION_MULT.get(m.group(2) or "s", 1.0)
    # Compound form like "1h30m": sum the parts rather than giving up.
    total = 0.0
    matched = False
    for value, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(ms|s|m|h|d|w)", raw):
        total += float(value) * _DURATION_MULT[unit]
        matched = True
    return total if matched else default


def _silence_suppresses(silences: list[dict], rule: dict) -> bool:
    """True when an *active* silence's matchers select this rule's alert.

    Only `alertname` and the rule's own labels are matchable here — the sim has
    no per-sample notification pipeline. An expired silence never suppresses.
    """
    labels = {"alertname": rule.get("name", ""), **(rule.get("labels") or {})}
    for sil in silences or []:
        # v2 silences carry an explicit state; the legacy silence_alert action
        # writes none, and an absent state means "just created" → active.
        if (sil.get("state") or "active") != "active":
            continue
        matchers = sil.get("matchers") or []
        if not matchers:
            continue
        if all(str(labels.get(m.get("name"), "")) == str(m.get("value")) for m in matchers):
            return True
    return False


def evaluate_alert_rule(rule: dict, broken: dict, silences: list[dict] | None = None,
                        t: float | None = None) -> dict:
    """Derive one rule's state from its expr. Mutates and returns the rule."""
    t = t if t is not None else _now()
    if rule.get("enabled") is False:
        rule["state"] = "inactive"
        rule["active_since"] = None
        rule["firing_samples"] = 0
        rule["suppressed"] = False
        return rule

    res = eval_promql(rule.get("expr") or "", broken, t)
    if res.get("status") != "success":
        # A rule whose expression doesn't parse is unhealthy, not quietly quiet —
        # surface it the way Prometheus does instead of pretending it's inactive.
        rule["health"] = "err"
        rule["last_error"] = res.get("error") or "evaluation failed"
        rule["state"] = "inactive"
        rule["active_since"] = None
        rule["firing_samples"] = 0
        rule["suppressed"] = False
        return rule

    rows = res.get("data", {}).get("result", [])
    rule["health"] = "ok"
    rule.pop("last_error", None)
    rule["firing_samples"] = len(rows)

    if not rows:
        rule["state"] = "inactive"
        rule["active_since"] = None
        rule["suppressed"] = False
        return rule

    active_since = rule.get("active_since")
    if not isinstance(active_since, (int, float)):
        active_since = t
        rule["active_since"] = active_since
    hold = _duration_seconds(rule.get("for"), default=0.0)
    rule["state"] = "firing" if (t - active_since) >= hold else "pending"
    rule["suppressed"] = _silence_suppresses(silences or [], rule)
    return rule


def refresh_alert_rules(state: dict, t: float | None = None) -> list[dict]:
    """Re-evaluate every Prometheus alerting rule against current series."""
    t = t if t is not None else _now()
    prom = state.setdefault("prometheus", {})
    broken = state.get("broken") or {}
    silences = (prom.get("alertmanager") or {}).get("silences") or []
    rules = prom.setdefault("alerting_rules", [])
    for rule in rules:
        evaluate_alert_rule(rule, broken, silences, t)
    return rules


# ---------------------------------------------------------------------------
# Base inventory (Grafana + Prometheus)
# ---------------------------------------------------------------------------

def _panel(pid: int, title: str, ptype: str, expr: str, unit: str = "short", **kw) -> dict:
    return {"id": pid, "title": title, "type": ptype, "datasource": "Prometheus",
            "expr": expr, "unit": unit, "gridPos": kw.get("gridPos", {"w": 12, "h": 8}),
            "thresholds": kw.get("thresholds", [])}


def _base_inventory() -> dict:
    return {
        "grafana": {
            "version": "10.4.2",
            "org": "FixitLab",
            "datasources": [
                {"uid": "prom-default", "name": "Prometheus", "type": "prometheus",
                 "url": "http://prometheus:9090", "access": "proxy", "is_default": True,
                 "status": "ok", "message": "Data source is working"},
                {"uid": "loki-default", "name": "Loki", "type": "loki",
                 "url": "http://loki:3100", "access": "proxy", "is_default": False,
                 "status": "ok", "message": "Data source is working"},
            ],
            "folders": [
                {"uid": "fldr-infra", "title": "Infrastructure"},
                {"uid": "fldr-apps", "title": "Applications"},
            ],
            "dashboards": [
                {
                    "uid": "node-overview", "title": "Node Exporter / Overview",
                    "folder": "Infrastructure", "tags": ["node", "infra"],
                    "templating": [
                        {"name": "instance", "type": "query", "label": "Instance",
                         "query": "label_values(node_cpu_seconds_total, instance)",
                         "current": "node-1:9100",
                         "options": _INSTANCES, "multi": False},
                        {"name": "job", "type": "query", "label": "Job",
                         "query": "label_values(up, job)", "current": "node",
                         "options": list(_JOBS.keys()), "multi": False},
                    ],
                    "panels": [
                        _panel(1, "CPU Busy", "timeseries",
                               '100 - (avg by(instance)(rate(node_cpu_seconds_total{mode="idle",instance="$instance"}[5m])) * 100)',
                               unit="percent"),
                        _panel(2, "Memory Available", "timeseries",
                               'node_memory_MemAvailable_bytes{instance="$instance"}', unit="bytes"),
                        _panel(3, "Root FS Available", "stat",
                               'node_filesystem_avail_bytes{instance="$instance",mountpoint="/"}', unit="bytes"),
                        _panel(4, "Targets Up", "stat", 'sum(up{job="$job"})', unit="short"),
                    ],
                },
                {
                    "uid": "api-slo", "title": "API / SLO",
                    "folder": "Applications", "tags": ["api", "slo"],
                    "templating": [
                        {"name": "handler", "type": "custom", "label": "Handler",
                         "query": "/api/v1/orders", "current": "/api/v1/orders",
                         "options": ["/api/v1/orders"], "multi": False},
                    ],
                    "panels": [
                        _panel(1, "Request Rate", "timeseries",
                               'sum by(code)(rate(http_requests_total[5m]))', unit="reqps"),
                        _panel(2, "Error Ratio", "gauge",
                               'sum(rate(http_requests_total{code="500"}[5m])) / sum(rate(http_requests_total[5m]))',
                               unit="percentunit",
                               thresholds=[{"value": 0.01, "color": "yellow"},
                                           {"value": 0.05, "color": "red"}]),
                        _panel(3, "p95 Latency", "timeseries",
                               'histogram_quantile(0.95, sum by(le)(rate(http_request_duration_seconds_bucket[5m])))',
                               unit="s"),
                    ],
                },
            ],
            "alert_rules": [
                {"uid": "rule-target-down", "title": "TargetDown",
                 "folder": "Infrastructure", "group": "availability",
                 "condition": 'up == 0', "for": "5m", "severity": "critical",
                 "state": "Normal", "contact_point": "ops-pager",
                 "datasource": "Prometheus", "no_data_state": "NoData"},
                {"uid": "rule-high-error", "title": "HighErrorRate",
                 "folder": "Applications", "group": "slo",
                 "condition": 'sum(rate(http_requests_total{code="500"}[5m])) / sum(rate(http_requests_total[5m])) > 0.05',
                 "for": "10m", "severity": "warning", "state": "Normal",
                 "contact_point": "slack-alerts", "datasource": "Prometheus",
                 "no_data_state": "NoData"},
            ],
            "contact_points": [
                {"name": "ops-pager", "type": "pagerduty", "configured": True,
                 "address": "routing-key-***"},
                {"name": "slack-alerts", "type": "slack", "configured": True,
                 "address": "https://hooks.slack.com/services/***"},
                {"name": "grafana-default-email", "type": "email", "configured": True,
                 "address": "oncall@example.com"},
            ],
            "notification_policies": {
                "root": {"receiver": "grafana-default-email", "group_by": ["alertname"],
                         "routes": [
                             {"match": {"severity": "critical"}, "receiver": "ops-pager"},
                             {"match": {"severity": "warning"}, "receiver": "slack-alerts"},
                         ]},
            },
        },
        "prometheus": {
            "version": "2.51.0",
            "scrape_interval": "15s",
            "evaluation_interval": "15s",
            "targets": [
                {"job": "node", "instance": i, "health": "up", "scrape_url": f"http://{i}/metrics",
                 "last_scrape": _now_iso(), "scrape_duration_ms": 42, "labels": {"job": "node"}}
                for i in _INSTANCES
            ] + [
                {"job": "prometheus", "instance": "localhost:9090", "health": "up",
                 "scrape_url": "http://localhost:9090/metrics", "last_scrape": _now_iso(),
                 "scrape_duration_ms": 8, "labels": {"job": "prometheus"}},
                {"job": "blackbox", "instance": "https://api.example.com", "health": "up",
                 "scrape_url": "http://blackbox:9115/probe?target=https://api.example.com",
                 "last_scrape": _now_iso(), "scrape_duration_ms": 310, "labels": {"job": "blackbox"}},
                {"job": "api-server", "instance": "api-1:8080", "health": "up",
                 "scrape_url": "http://api-1:8080/metrics", "last_scrape": _now_iso(),
                 "scrape_duration_ms": 21, "labels": {"job": "api-server"}},
                {"job": "api-server", "instance": "api-2:8080", "health": "up",
                 "scrape_url": "http://api-2:8080/metrics", "last_scrape": _now_iso(),
                 "scrape_duration_ms": 23, "labels": {"job": "api-server"}},
            ],
            "recording_rules": [
                {"group": "node.rules", "name": "instance:node_cpu:rate5m",
                 "expr": 'sum by(instance)(rate(node_cpu_seconds_total{mode!="idle"}[5m]))',
                 "health": "ok", "interval": "15s"},
                {"group": "api.rules", "name": "job:http_requests:rate5m",
                 "expr": 'sum by(job)(rate(http_requests_total[5m]))',
                 "health": "ok", "interval": "15s"},
            ],
            "alerting_rules": [
                {"group": "availability", "name": "TargetDown", "expr": "up == 0",
                 "for": "5m", "labels": {"severity": "critical"},
                 "annotations": {"summary": "{{ $labels.instance }} is down"},
                 "state": "inactive", "health": "ok"},
                {"group": "slo", "name": "HighErrorRate",
                 "expr": 'sum(rate(http_requests_total{code="500"}[5m])) / sum(rate(http_requests_total[5m])) > 0.05',
                 "for": "10m", "labels": {"severity": "warning"},
                 "annotations": {"summary": "Error budget burning"},
                 "state": "inactive", "health": "ok"},
            ],
            "alertmanager": {
                "url": "http://alertmanager:9093",
                "route": {"receiver": "team-pager", "group_by": ["alertname", "cluster"],
                          "group_wait": "30s", "group_interval": "5m", "repeat_interval": "4h",
                          "routes": [
                              {"match": {"severity": "critical"}, "receiver": "team-pager"},
                              {"match": {"severity": "warning"}, "receiver": "team-slack"},
                          ]},
                "receivers": [
                    {"name": "team-pager", "type": "pagerduty", "configured": True},
                    {"name": "team-slack", "type": "slack", "configured": True},
                ],
                "silences": [],
                "inhibit_rules": [],
            },
            "remote_write": [],
            "federation": {"enabled": False, "match": []},
            "tsdb": {"head_series": 240000, "wal_corruptions": 0, "retention": "15d"},
        },
        # Scenario-driven broken state (consumed by the mock series generator and
        # surfaced as banners/badges in the UI). Cosmetic — completion is graded
        # by check.sh, NOT by clearing these flags.
        "broken": {
            "summary": "",
            "targets_down": [],
            "no_data_metrics": [],
            "high_cardinality_metric": None,
            "panels_no_data": [],
            "alert_misrouted": False,
        },
        "fix_applied": False,
    }


# ---------------------------------------------------------------------------
# Scenario presets (cosmetic broken state for the UI). Keyed by token in slug.
# ---------------------------------------------------------------------------

def _apply_preset(state: dict, slug: str) -> None:
    s = (slug or "").lower()
    broken = state["broken"]
    graf = state["grafana"]
    prom = state["prometheus"]

    # Datasource misconfig — Grafana datasource fails the health check.
    if "datasource" in s or "no-data" in s or "nodata" in s:
        broken["summary"] = "Prometheus datasource health check failing; panels show 'No data'."
        ds = next((d for d in graf["datasources"] if d["type"] == "prometheus"), None)
        if ds and ("datasource" in s):
            ds["status"] = "error"
            ds["message"] = "Error reading Prometheus: dial tcp: lookup prometheus-wrong on 10.0.0.10:53: no such host"
        broken["no_data_metrics"] = ["node_cpu_seconds_total", "node_memory_MemAvailable_bytes",
                                     "http_requests_total", "up"]
        broken["panels_no_data"] = [1, 2, 3, 4]

    # Target/exporter down.
    if "target-down" in s or "exporter-down" in s or "node-exporter" in s or "scrape-fail" in s:
        broken["summary"] = "A scrape target is DOWN (up == 0); dependent panels and alerts affected."
        broken["targets_down"] = ["node-2:9100"]
        for tgt in prom["targets"]:
            if tgt["instance"] == "node-2:9100":
                tgt["health"] = "down"
                tgt["last_error"] = "connection refused"

    if "blackbox" in s or "probe" in s:
        broken["summary"] = broken["summary"] or "Blackbox probe failing (probe_success == 0)."
        broken["targets_down"] = list(set(broken["targets_down"]) | {"https://api.example.com"})
        for tgt in prom["targets"]:
            if tgt["instance"] == "https://api.example.com":
                tgt["health"] = "down"
                tgt["last_error"] = "probe failed: 500"

    # High cardinality / TSDB pressure.
    if "cardinality" in s or "high-card" in s or "label-explosion" in s:
        broken["summary"] = "High cardinality: an unbounded label is exploding the series count."
        broken["high_cardinality_metric"] = "http_requests_total"
        prom["tsdb"]["head_series"] = 1_200_000

    # Alert flapping / misrouted / wrong contact point.
    if "flap" in s or "alert" in s or "contact-point" in s or "routing" in s or "silence" in s:
        broken["summary"] = broken["summary"] or "Alert misconfigured — wrong contact point / route / for-duration."
        broken["alert_misrouted"] = True
        if "contact-point" in s:
            cp = next((c for c in graf["contact_points"] if c["name"] == "slack-alerts"), None)
            if cp:
                cp["configured"] = False
                cp["address"] = ""
        for r in graf["alert_rules"]:
            if "flap" in s and r["uid"] == "rule-high-error":
                r["for"] = "0s"  # no for-duration → flapping
                r["state"] = "Alerting"

    # Recording rule broken.
    if "recording-rule" in s or "recording" in s:
        broken["summary"] = broken["summary"] or "Recording rule failing to evaluate."
        for rr in prom["recording_rules"]:
            if rr["name"] == "instance:node_cpu:rate5m":
                rr["health"] = "err"
                rr["last_error"] = "parse error: unexpected character"

    # Remote-write / federation.
    if "remote-write" in s or "remote_write" in s:
        broken["summary"] = broken["summary"] or "remote_write endpoint unreachable; samples backing up."
        prom["remote_write"] = [{"url": "https://mimir:8080/api/v1/push", "health": "down",
                                 "last_error": "context deadline exceeded", "queue_pending": 84210}]
    if "federation" in s or "federate" in s:
        broken["summary"] = broken["summary"] or "Federation scrape misconfigured (match[] empty)."
        prom["federation"] = {"enabled": True, "match": []}

    # Default catch-all so a slug we didn't special-case still presents a fault.
    if not broken["summary"]:
        broken["summary"] = "Investigate the monitoring stack: inspect datasources, targets, panels, and alert rules to find the misconfiguration."


@sim_store.locked
def _ensure_session(session_id: str, scenario_slug: str = "") -> dict:
    key = str(session_id)
    entry = _load_session(key)
    if entry is None:
        state = _base_inventory()
        if LABS.has_lab(scenario_slug):
            # A graded lab plants its own world; the legacy presets and cosmetic fixtures play no part.
            LABS.setup_lab(state, scenario_slug)
        else:
            _merge_lab_hosts(state, session_id)
            _apply_preset(state, scenario_slug)
        entry = {"session_id": key, "scenario_slug": scenario_slug, "state": state,
                 "created_at": _now_iso()}
        _save_session(key, entry)
    return entry


def _merge_bridge_workloads(state: dict, session_id: str) -> list[dict]:
    """Cross-tech: fold workloads the Linux/k8s side published for this session
    (record_workload on the shared bridge) into the monitoring world.

    Each workload becomes (a) a Prometheus scrape target — up or DOWN per its
    `up` flag — and (b) is stashed on state["broken"]["workload_targets"] so the
    PromQL `up` series reflects it (see _series_for_metric). Fail-closed: with no
    workloads recorded this is a no-op and no target/`up` series is fabricated.
    Returns the workload list read from the bridge."""
    if not session_id:
        state.get("broken", {})["workload_targets"] = []
        return []
    try:
        from apps.labs.provisioner.simulation.vmware_bridge import workloads as bridge_workloads

        wls = bridge_workloads(str(session_id))
    except Exception:
        wls = []
    # Publish for the `up` series generator (always overwrite so a removed
    # workload disappears from `up`).
    state.setdefault("broken", {})["workload_targets"] = wls
    if not wls:
        return []
    prom = state.setdefault("prometheus", {})
    targets = prom.setdefault("targets", [])
    existing = {t.get("instance") or t.get("labels", {}).get("instance") for t in targets}
    for wl in wls:
        inst = wl.get("instance") or wl.get("name")
        if inst in existing:
            # Refresh health so a workload that went up/down is reflected.
            for t in targets:
                if (t.get("instance") or t.get("labels", {}).get("instance")) == inst:
                    t["health"] = "up" if wl.get("up") else "down"
                    t["last_error"] = "" if wl.get("up") else "connection refused"
            continue
        targets.append({
            "job": wl.get("job") or "workload",
            "instance": inst,
            "labels": {"job": wl.get("job") or "workload", "instance": inst},
            "health": "up" if wl.get("up") else "down",
            "scrape_url": f"http://{inst}/metrics",
            "last_scrape": _now_iso(),
            "scrape_duration_ms": 18,
            "last_error": "" if wl.get("up") else "connection refused",
            "source": "workload-bridge",
        })
        existing.add(inst)
    return wls


def _merge_lab_hosts(state: dict, session_id: str) -> None:
    """Inject lab session hosts + VMware-created VMs as Prometheus scrape targets."""
    try:
        from apps.labs.models import LabSession

        session = LabSession.objects.filter(pk=session_id).only("lab_hosts", "scenario_id").first()
        if not session:
            return
        prom = state.setdefault("prometheus", {})
        targets = prom.setdefault("targets", [])
        existing = {t.get("labels", {}).get("instance") for t in targets}

        def add_target(name: str, ip: str, job: str = "node", health: str = "up") -> None:
            instance = f"{ip}:9100" if ip else f"{name}:9100"
            if instance in existing:
                return
            targets.append({
                "job": job,
                "instance": instance,
                "labels": {"job": job, "instance": instance, "host": name},
                "health": health,
                "lastScrape": _now_iso(),
                "lastError": "" if health == "up" else "connection refused",
            })
            existing.add(instance)

        if session.lab_hosts:
            for host in session.lab_hosts:
                name = host.get("name") or host.get("role") or "host"
                ip = host.get("ip") or host.get("address") or ""
                health = "up" if host.get("status", "up") != "down" else "down"
                add_target(name, ip, health=health)

        # Cross-tech: VMware sim VMs created in the same session become scrape targets.
        try:
            from apps.vmware_sim.engine import _load_session as vmware_load

            vm_entry = vmware_load(str(session_id))
            if vm_entry and vm_entry.get("state"):
                for vm in vm_entry["state"].get("vms", []):
                    if vm.get("power") != "poweredOn":
                        continue
                    name = vm.get("name") or vm.get("id") or "vm"
                    ip = vm.get("ip") or vm.get("guest_ip") or ""
                    add_target(name, ip, job="vmware-guest")
        except Exception:
            pass

        graf = state.setdefault("grafana", {})
        for ds in graf.get("datasources", []):
            if ds.get("type") == "prometheus":
                ds.setdefault("jsonData", {})["crossTechHosts"] = len(targets)
    except Exception:
        pass


def _discover(state: dict, session_id: str) -> bool:
    """Service discovery: a machine made in a cloud or vSphere console becomes a node scrape target, and goes when
    the machine is deleted. Returns True when something changed."""
    prometheus = state.get("prometheus")
    events = company_env.machine_events(session_id, after=state.get("discovery_seq", 0))
    if not prometheus or not events:
        return False
    state["discovery_seq"] = events[-1]["seq"]
    targets = prometheus.setdefault("targets", [])
    for event in events:
        instance = f"{event.get('ip') or event['name']}:9100"
        if event["op"] == "new" and event["engine"] != "datacenter":
            if not any(t.get("instance") == instance for t in targets):
                labels = {"instance": instance, "job": "node", "host": event["name"]}
                targets.append({"job": "node", "instance": instance, "health": "up", "labels": labels,
                                "lastError": "", "discovered": event["engine"]})
        elif event.get("removed"):
            targets[:] = [t for t in targets if not (t.get("discovered") == event["engine"]
                                                     and (t.get("labels") or {}).get("host") == event["name"])]
    return True


def _switched_off_on_the_floor(session_id: str, rows: list) -> list[str]:
    """Floor servers that are off because their BMC was told to, as the server's own event log records. State saved by
    an earlier release has that log but no outage record."""
    if not any(r["engine"] == "datacenter" and r["status"] == "down" for r in rows):
        return []
    floor = (sim_store.load(str(session_id), "datacenter") or {}).get("state") or {}
    return [s["hostname"] for s in floor.get("servers") or []
            if s.get("hostname") and s.get("power_state") == "off"
            and any(str(e.get("message", "")).startswith("Power off issued") for e in (s.get("bmc") or {}).get("sel") or [])]


def _follow_dependencies(state: dict, session_id: str) -> bool:
    """Scrape targets on a machine that *went* down in this environment go DOWN, and come back when it does.

    A machine a console was seeded with as powered off is not carried over (``company_env`` outages). Cluster nodes are
    followed when the server they run on went down, or when they were seen Ready here and then stopped being. Only
    targets this function took down are ever brought up again, so a fault the lab planted stays. Returns True when
    something changed."""
    rows = [r for r in sim_store.resources(session_id) if r["engine"] != "monitoring"]
    effective = sim_graph.propagate(rows)
    seen_up = set(state.get("nodes_seen_up") or [])
    down: dict[str, str] = {}

    def mark(why: str, *refs) -> None:
        for ref in refs:
            ref = str(ref or "")
            if ref:
                down[sim_graph.short_name(ref)] = why

    for entry in company_env.outages(session_id):
        what = "removed" if entry.get("removed") else "off the network" if entry.get("link") else "down"
        causes = sorted({c for r in rows if sim_graph.short_name(r["name"]) == sim_graph.short_name(entry["name"])
                         for c in effective[r["id"]]["impacted_by"]})
        why = f"context deadline exceeded: {entry['engine']} reports {entry['name']} {what}"
        mark(why + (f" (caused by {', '.join(causes)})" if causes else ""), entry["name"], entry.get("ip"))
    for name in _switched_off_on_the_floor(session_id, rows):
        mark(f"context deadline exceeded: datacenter reports {name} down", name)
    for row in rows:
        if row["kind"] != "k8s_node":
            continue
        hit = company_env.node_outage(session_id, row["name"])
        if row["status"] != "down":
            seen_up.add(row["id"])
        if hit or (row["status"] == "down" and row["id"] in seen_up):
            why = hit["reason"] if hit else f"{row['engine']} reports {row['name']} down"
            mark(f"context deadline exceeded: {why}", row["name"], row["attrs"].get("ip"))
    changed, followed = _discover(state, session_id), []
    if sorted(seen_up) != (state.get("nodes_seen_up") or []):
        state["nodes_seen_up"] = sorted(seen_up)
        changed = True
    for target in (state.get("prometheus") or {}).get("targets") or []:
        labels = target.get("labels") or {}
        instance = str(target.get("instance") or labels.get("instance") or "")
        address = instance.split(":")[0]
        why = next((down[ref] for ref in (sim_graph.short_name(labels.get("host") or ""), sim_graph.short_name(address))
                    if ref and ref in down), "")
        if why and (target.get("health") != "down" or target.get("followed")):
            if target.get("lastError") != why:
                target.update(health="down", followed=True, lastError=why, last_error=why)
                changed = True
            followed.append({"job": target.get("job") or labels.get("job") or "node", "instance": instance})
        elif not why and target.pop("followed", False):
            target.update(health="up", lastError="", last_error="")
            changed = True
    broken = state.setdefault("broken", {})
    if followed != (broken.get("dependency_down") or []):
        broken["dependency_down"] = followed
        changed = True
    return changed


_HARDWARE = ("datacenter", "dcgpu", "gpu")
DCGM_PORT = 9400


def _hardware(session_id: str):
    """(engine name, entry) of every hardware engine that has state in this environment."""
    for engine_name in _HARDWARE:
        try:
            data = sim_store.load(session_id, engine_name)
        except KeyError:  # that engine was never imported in this process: there is no state of it
            continue
        if data is not None:
            yield engine_name, data


def _merge_hardware(state: dict, session_id: str) -> None:
    """Scrape targets for the physical servers of this lab's data center, down when they went down here, and the DCGM
    exporter of every GPU server."""
    from .gpu_engine import _resources as gpu_resources

    adapters = {"datacenter": sim_adapters.datacenter, "dcgpu": sim_adapters.dcgpu, "gpu": gpu_resources}
    rows = [r for name, data in _hardware(session_id) for r in adapters[name](data) if r["kind"] == "server"]
    targets = state.setdefault("prometheus", {}).setdefault("targets", [])
    existing = {(t.get("labels") or {}).get("instance") for t in targets}

    def add(job: str, instance: str, host: str) -> None:
        if instance in existing:
            return
        existing.add(instance)
        up = company_env.outage(session_id, host) is None
        targets.append({
            "job": job, "instance": instance, "health": "up" if up else "down",
            "labels": {"job": job, "instance": instance, "host": host},
            "lastScrape": _now_iso(), "lastError": "" if up else "context deadline exceeded",
        })

    for row in rows:
        add("node", f"{row['name']}:9100", row["name"])
    for host in _gpu_hosts(session_id):
        add("dcgm-exporter", f"{host}:{DCGM_PORT}", host)


def _gpu_hosts(session_id: str) -> dict[str, list[dict]]:
    """{GPU server: its GPUs as DCGM reads them}. A GPU that is off the bus is not reported, as with the real exporter."""
    out: dict[str, list[dict]] = {}
    for engine_name, entry in _hardware(session_id):
        try:
            if engine_name == "gpu":
                from .gpu_engine import node_summary

                node = node_summary(entry["state"])
                out[node["hostname"]] = [] if not node["driver"]["kernel_module"] else [
                    {"gpu": g["idx"], "model": g["name"], "temp": g["temp"], "power": g["power"], "util": g["util"],
                     "fb_used": g["mem_used"], "ecc_dbe": g.get("ecc_dbe") or 0}
                    for g in node["gpus"] if not g.get("off_bus")]
            elif engine_name == "dcgpu":
                out.update(_hall_gpus(entry["state"]))
        except Exception:  # a hall that cannot be read exports nothing; monitoring itself keeps working
            logger.warning("monitoring: no DCGM figures from %s for %s", engine_name, session_id, exc_info=True)
    return out


def _hall_gpus(S: dict) -> dict[str, list[dict]]:
    if S.get("kind") == "site":
        from . import dcgpu_site as D

        return {a["id"]: [{"gpu": g["idx"], "model": g["part"], "temp": D.gpu_temp(S, a, g), "power": D.gpu_power(S, a, g)}
                          for g in a["gpus"] if D.up(a) and g["fault"] != "lost"]
                for a in S["assets"].values() if a["type"] in ("server", "compute_tray")}
    from . import dcgpu_model as M

    out = {}
    for nid, node in S["nodes"].items():
        out[nid] = [{"gpu": g["idx"], "model": str(g.get("part") or ""), "temp": M.gpu_temp_c(S, nid, g["idx"]),
                     "power": M.gpu_draw_w(S, nid, g), "ecc_dbe": g.get("dbe") or 0}
                    for g in node["gpus"] if node["power"] == "on" and g.get("fault") != "lost"]
    return out


def _merge_dcgm(broken: dict, session_id: str) -> None:
    """What the DCGM exporters of this environment answer now, for the PromQL series."""
    hosts = _gpu_hosts(session_id) if session_id else {}
    if not hosts:
        broken.pop("dcgm", None)
        return
    broken["dcgm"] = [{"instance": f"{host}:{DCGM_PORT}", "host": host,
                       "up": company_env.outage(session_id, host) is None, "gpus": gpus}
                      for host, gpus in hosts.items()]


@sim_store.locked
def get_state(session_id: str, scenario_slug: str = "") -> dict:
    entry = _ensure_session(session_id, scenario_slug)
    if entry["state"].get("graded"):
        if monitoring_graded.refresh(entry):
            _save_session(str(session_id), entry)
        return monitoring_graded.view(entry)
    keys_before = set(entry["state"].keys())
    targets_before = len((entry["state"].get("prometheus") or {}).get("targets") or [])
    ensure_v2(entry["state"])
    followed = _follow_dependencies(entry["state"], str(session_id))
    targets_after = len((entry["state"].get("prometheus") or {}).get("targets") or [])
    # Alert states are derived from each rule's own expr, not stored. Evaluate on
    # the *persisted* state (not the deepcopy below) so `active_since` accumulates
    # across reads and a `for:` hold actually elapses into firing.
    rules_before = json.dumps([[r.get("state"), r.get("active_since")]
                               for r in (entry["state"].get("prometheus") or {}).get("alerting_rules") or []],
                              sort_keys=True)
    _merge_dcgm(entry["state"].setdefault("broken", {}), str(session_id))  # so a rule on a GPU figure can fire
    refresh_alert_rules(entry["state"])
    rules_after = json.dumps([[r.get("state"), r.get("active_since")]
                              for r in (entry["state"].get("prometheus") or {}).get("alerting_rules") or []],
                             sort_keys=True)
    if (followed or set(entry["state"].keys()) != keys_before or targets_after != targets_before
            or rules_after != rules_before):
        _save_session(str(session_id), entry)
    state = copy.deepcopy(entry["state"])
    _merge_lab_hosts(state, session_id)
    _merge_bridge_workloads(state, session_id)
    _merge_hardware(state, session_id)
    _follow_dependencies(state, str(session_id))  # the targets merged just now, too
    try:
        from apps.labs.provisioner.simulation.server_identity import sync_monitoring_targets
        sync_monitoring_targets(session_id, (state.get("prometheus") or {}).get("targets") or [])
    except Exception:
        pass
    company_net.merge_probes(state, str(session_id))  # after the sync: a probe is not a machine
    from . import hw_follow
    state["prometheus"].setdefault("alerting_rules", []).extend(hw_follow.alert_rules(str(session_id)))
    graf = state["grafana"]
    prom = state["prometheus"]
    broken = state["broken"]
    summary = {
        "datasources_total": len(graf["datasources"]),
        "datasources_failing": sum(1 for d in graf["datasources"] if d.get("status") == "error"),
        "dashboards_total": len(graf["dashboards"]),
        "alert_rules_total": len(graf["alert_rules"]),
        "alerts_firing": sum(1 for r in graf["alert_rules"] if r.get("state") == "Alerting"),
        "targets_total": len(prom["targets"]),
        "targets_down": sum(1 for t in prom["targets"] if t.get("health") == "down"),
        "recording_rules_total": len(prom["recording_rules"]),
        "alerting_rules_total": len(prom["alerting_rules"]),
        # Derived from each rule's expr by refresh_alert_rules — these move when
        # the learner authors a rule that actually matches, not when a preset says so.
        "alerting_rules_firing": sum(1 for r in prom["alerting_rules"] if r.get("state") == "firing"),
        "alerting_rules_pending": sum(1 for r in prom["alerting_rules"] if r.get("state") == "pending"),
        "head_series": prom["tsdb"]["head_series"],
        "high_cardinality": bool(broken.get("high_cardinality_metric")),
        "fix_applied": state.get("fix_applied", False),
        "fault_summary": broken.get("summary", ""),
        "silences_active": sum(1 for s in (prom.get("alertmanager") or {}).get("silences") or [] if s.get("state") == "active"),
    }
    return {
        "session_id": str(session_id),
        "scenario_slug": entry.get("scenario_slug") or scenario_slug,
        "grafana": graf,
        "prometheus": prom,
        "broken": broken,
        "exporters": state.get("exporters", {}),
        "prom_runtime": state.get("prom_runtime", {}),
        "prom_flags": state.get("prom_flags", []),
        "service_discovery": state.get("service_discovery", []),
        "grafana_browse": state.get("grafana_browse", {}),
        "grafana_admin": state.get("grafana_admin", {}),
        "summary": summary,
    }


@sim_store.locked
def drop_session(session_id: str) -> None:
    sim_store.delete(session_id, "monitoring")


@sim_store.locked
def apply_action(session_id: str, action: str, payload: dict | None = None) -> dict:
    """Interactive UI actions. The headline action is `query` (PromQL). Other
    actions let the learner toggle inspection state. None of these grade the
    lab — completion is gated by check.sh — but they make the simulator feel real."""
    payload = payload or {}
    entry = _load_session(str(session_id))
    if not entry:
        return {"ok": False, "error": "Monitoring session not found"}
    state = entry["state"]
    broken = state["broken"]

    if state.get("graded"):
        res = monitoring_graded.apply(entry, action, payload)
        if res.pop("changed", False):
            _save_session(str(session_id), entry)
        return res

    if action == "query":
        expr = payload.get("expr", "") or payload.get("query", "")
        # Fold in cross-tech workloads published on the bridge so `up{...}` for
        # this session reflects the real running workload (fail-closed: none
        # recorded → no extra `up` series).
        _merge_bridge_workloads(state, session_id)
        _merge_dcgm(broken, str(session_id))
        res = eval_promql(expr, broken)
        return {"ok": True, "query": expr, "result": res}

    if action == "query_range":
        expr = payload.get("expr", "") or payload.get("query", "")
        _merge_bridge_workloads(state, session_id)
        _merge_dcgm(broken, str(session_id))
        res = eval_promql_range(expr, broken, payload.get("start"), payload.get("end"), payload.get("step"))
        return {"ok": True, "query": expr, "result": res}

    if action in ("prometheus_http", "prom_http", "http_api"):
        # curl-shaped Prometheus HTTP API (Y3). Same evaluator as `query`.
        _merge_bridge_workloads(state, session_id)
        _merge_dcgm(broken, str(session_id))
        url = payload.get("url") or payload.get("path") or ""
        status, body = prometheus_http_api(url, broken)
        return {"ok": status < 400, "status": status, "body": body}

    if action == "test_datasource":
        uid = payload.get("uid")
        ds = next((d for d in state["grafana"]["datasources"] if d["uid"] == uid), None)
        if not ds:
            return {"ok": False, "error": "datasource not found"}
        if ds.get("status", "ok") != "ok":
            return {"ok": False, "status": ds["status"], "message": ds.get("message", ""), "error": ds.get("message", "")}
        return {"ok": True, "status": "ok", "message": ds.get("message", "")}

    if action == "add_datasource":
        name = (payload.get("name") or "").strip()
        ds_type = (payload.get("type") or "prometheus").strip().lower()
        url = (payload.get("url") or "").strip()
        if not name:
            return {"ok": False, "error": "name is required"}
        graf = state["grafana"]
        if any(d.get("name", "").lower() == name.lower() for d in graf.get("datasources", [])):
            return {"ok": False, "error": f"Data source '{name}' already exists"}
        uid = (payload.get("uid") or name.lower().replace(" ", "-"))[:32]
        default_urls = {
            "prometheus": "http://prometheus:9090",
            "loki": "http://loki:3100",
            "tempo": "http://tempo:3200",
            "graphite": "http://graphite:8080",
            "influxdb": "http://influxdb:8086",
            "elasticsearch": "http://elasticsearch:9200",
            "mysql": "mysql://grafana:secret@mysql:3306/metrics",
            "postgresql": "postgres://grafana:secret@postgres:5432/metrics",
            "cloudwatch": "https://monitoring.amazonaws.com",
            "azure monitor": "https://management.azure.com",
        }
        target = url or default_urls.get(ds_type, "http://localhost:9090")
        host = _host_port(target)[0]
        reachable = host in _known_hosts(state)
        ds = {
            "uid": uid,
            "name": name,
            "type": ds_type,
            "url": target,
            "access": payload.get("access") or "proxy",
            "is_default": bool(payload.get("is_default", False)),
            "status": "ok" if reachable else "error",
            "message": "Data source is working" if reachable else f'Post "{target}": dial tcp: lookup {host}: no such host',
        }
        if ds["is_default"]:
            for d in graf["datasources"]:
                d["is_default"] = False
        graf.setdefault("datasources", []).append(ds)
        _save_session(str(session_id), entry)
        added = f"Added data source {name}" if reachable else f"Data source {name} saved, but the health check failed: {ds['message']}"
        return {"ok": True, "message": added, "datasource": ds}

    if action == "silence_alert":
        # Add an Alertmanager silence. Like the real thing this suppresses
        # *notification* for matching rules (rule["suppressed"]) — it does not
        # stop evaluation, so a silenced rule stays firing while it matches.
        am = state["prometheus"]["alertmanager"]
        silence = {
            "id": f"sil-{int(_now())}", "matchers": payload.get("matchers", []),
            "comment": payload.get("comment", "silenced from sim"),
            "created_by": "lab_grafana", "state": "active", "ends_at": _now_iso(),
        }
        am.setdefault("silences", []).append(silence)
        refresh_alert_rules(state)
        _save_session(str(session_id), entry)
        return {"ok": True, "message": "Silence created", "silence": silence}

    if action == "update_panel":
        dash_uid = payload.get("dashboard_uid")
        panel_id = int(payload.get("panel_id") or 0)
        new_expr = (payload.get("expr") or "").strip()
        new_title = (payload.get("title") or "").strip()
        new_type = (payload.get("type") or "").strip()
        if not dash_uid or not panel_id:
            return {"ok": False, "error": "dashboard_uid and panel_id required"}
        for dash in state["grafana"]["dashboards"]:
            if dash.get("uid") == dash_uid:
                for panel in dash.get("panels") or []:
                    if panel.get("id") == panel_id:
                        if new_expr:
                            panel["expr"] = new_expr
                        if new_title:
                            panel["title"] = new_title
                        if new_type in ("timeseries", "stat", "gauge", "table"):
                            panel["type"] = new_type
                        if payload.get("unit"):
                            panel["unit"] = str(payload["unit"])[:20]
                        if isinstance(payload.get("overrides"), list):
                            panel["overrides"] = [
                                {"property": o["property"], "value": str(o.get("value") or "")[:80]}
                                for o in payload["overrides"][:10]
                                if isinstance(o, dict) and o.get("property") in ("color", "unit", "decimals", "displayName")]
                        if isinstance(payload.get("links"), list):
                            panel["links"] = [
                                {"title": str(li.get("title") or li["url"])[:80], "url": str(li["url"])[:300]}
                                for li in payload["links"][:10] if isinstance(li, dict) and li.get("url")]
                        no_data = broken.get("panels_no_data") or []
                        if panel_id in no_data and new_expr:
                            broken["panels_no_data"] = [p for p in no_data if p != panel_id]
                        _save_session(str(session_id), entry)
                        return {"ok": True, "message": "Panel updated", "panel": panel}
        return {"ok": False, "error": "panel not found"}

    if action == "update_preferences":
        allowed = ("home_dashboard", "timezone", "theme", "week_start")
        prefs = state["grafana"].setdefault("preferences", {})
        prefs.update({k: str(v)[:60] for k, v in (payload.get("preferences") or {}).items() if k in allowed})
        _save_session(str(session_id), entry)
        return {"ok": True, "message": "Preferences saved", "preferences": prefs}

    if action == "add_panel":
        dash_uid = payload.get("dashboard_uid")
        title = (payload.get("title") or "New panel").strip()
        expr = (payload.get("expr") or "up").strip()
        ptype = (payload.get("type") or "timeseries").strip()
        unit = (payload.get("unit") or "short").strip()
        if not dash_uid:
            return {"ok": False, "error": "dashboard_uid required"}
        for dash in state["grafana"]["dashboards"]:
            if dash.get("uid") == dash_uid:
                panels = dash.setdefault("panels", [])
                next_id = max((p.get("id", 0) for p in panels), default=0) + 1
                panel = _panel(next_id, title, ptype, expr, unit)
                panels.append(panel)
                _save_session(str(session_id), entry)
                return {"ok": True, "message": "Panel added", "panel": panel}
        return {"ok": False, "error": "dashboard not found"}

    if action == "remove_panel":
        dash_uid = payload.get("dashboard_uid")
        panel_id = int(payload.get("panel_id") or 0)
        if not dash_uid or not panel_id:
            return {"ok": False, "error": "dashboard_uid and panel_id required"}
        for dash in state["grafana"]["dashboards"]:
            if dash.get("uid") == dash_uid:
                before = len(dash.get("panels") or [])
                dash["panels"] = [p for p in (dash.get("panels") or []) if p.get("id") != panel_id]
                if len(dash["panels"]) == before:
                    return {"ok": False, "error": "panel not found"}
                broken["panels_no_data"] = [p for p in (broken.get("panels_no_data") or []) if p != panel_id]
                _save_session(str(session_id), entry)
                return {"ok": True, "message": "Panel removed", "panel_id": panel_id}
        return {"ok": False, "error": "dashboard not found"}

    if action == "reorder_panels":
        dash_uid = payload.get("dashboard_uid")
        order = payload.get("order") or []
        if not dash_uid or not isinstance(order, list):
            return {"ok": False, "error": "dashboard_uid and order[] required"}
        for dash in state["grafana"]["dashboards"]:
            if dash.get("uid") == dash_uid:
                panels = dash.get("panels") or []
                by_id = {p["id"]: p for p in panels}
                if set(order) != set(by_id.keys()):
                    return {"ok": False, "error": "order must list every panel id exactly once"}
                dash["panels"] = [by_id[pid] for pid in order]
                _save_session(str(session_id), entry)
                return {"ok": True, "message": "Panels reordered", "order": order}
        return {"ok": False, "error": "dashboard not found"}

    if action == "add_dashboard":
        title = (payload.get("title") or "New dashboard").strip()
        folder = (payload.get("folder") or "General").strip()
        dashboards = state["grafana"].setdefault("dashboards", [])
        uids = [d.get("uid") for d in dashboards if d.get("uid")]
        next_uid = f"custom-{len(dashboards) + 1}"
        while next_uid in uids:
            next_uid = f"custom-{len(uids) + 2}"
        dash = {
            "uid": next_uid,
            "title": title,
            "folder": folder,
            "tags": ["lab"],
            "panels": [_panel(1, "Overview", "stat", "up", "short")],
            "templating": [],
        }
        dashboards.append(dash)
        _save_session(str(session_id), entry)
        return {"ok": True, "message": "Dashboard created", "dashboard": dash}

    if action == "add_scrape_target":
        job = (payload.get("job") or "custom").strip()
        url = (payload.get("url") or payload.get("scrape_url") or "").strip()
        if not url:
            return {"ok": False, "error": "scrape_url is required"}
        targets = state["prometheus"].setdefault("targets", [])
        if any(t.get("scrape_url") == url for t in targets):
            return {"ok": False, "error": f"Target {url} already exists"}
        host, port = _host_port(url)
        instance = f"{host}:{port}" if port else host
        up = host in _known_hosts(state)
        target = {
            "job": job,
            "instance": instance,
            "labels": {"job": job, "instance": instance},
            "scrape_url": url,
            "health": "up" if up else "down",
            "scrape_duration_ms": 12 if up else 0,
            "last_error": "" if up else f'Get "{url}": dial tcp: lookup {host}: no such host',
            "added": True,
        }
        targets.append(target)
        broken.setdefault("added_targets", []).append({"job": job, "instance": instance, "up": up})
        _save_session(str(session_id), entry)
        return {"ok": True, "message": f"Added scrape target {url}", "target": target}

    if action == "delete_scrape_target":
        url = (payload.get("url") or payload.get("scrape_url") or "").strip()
        instance = (payload.get("instance") or "").strip()
        targets = state["prometheus"].setdefault("targets", [])
        before = len(targets)
        removed = []
        kept = []
        for t in targets:
            hit = (
                (url and t.get("scrape_url") == url)
                or (instance and (t.get("instance") or t.get("labels", {}).get("instance")) == instance)
            )
            if hit:
                removed.append(t)
            else:
                kept.append(t)
        state["prometheus"]["targets"] = kept
        gone = {t.get("instance") for t in removed}
        broken["added_targets"] = [a for a in broken.get("added_targets") or [] if a["instance"] not in gone]
        if len(kept) == before:
            return {"ok": False, "error": "target not found"}
        # Keep broken.targets_down in sync so graders don't see a ghost DOWN.
        broken = state.setdefault("broken", {})
        down = list(broken.get("targets_down") or [])
        drop = set()
        for t in removed:
            drop.add(t.get("instance") or "")
            drop.add(t.get("scrape_url") or "")
            drop.add((t.get("labels") or {}).get("instance") or "")
        if instance:
            drop.add(instance)
        if url:
            drop.add(url)
        broken["targets_down"] = [d for d in down if d and d not in drop]
        _save_session(str(session_id), entry)
        return {"ok": True, "message": "Scrape target removed"}

    if action == "reload_config":
        # Cosmetic stand-in for `/-/reload`: clear reloadable config faults and
        # refresh target timestamps while keeping scenario validation fail-closed.
        broken["no_data_metrics"] = []
        for t in state["prometheus"].setdefault("targets", []):
            t["last_scrape"] = _now_iso()
            t["scrape_duration_ms"] = max(8, int(t.get("scrape_duration_ms") or 15))
            if t.get("health") != "down" and not (t.get("added") and t.get("last_error")):
                t["health"] = "up"
                t["last_error"] = ""
        _save_session(str(session_id), entry)
        return {"ok": True, "message": "Prometheus configuration reloaded"}

    if action == "toggle_alert_rule":
        # State is derived from the expr now, so this can no longer mean "flip
        # firing/inactive" — that was the fake loop. It enables/disables the rule
        # (like `promtool`-style rule-group muting); a disabled rule evaluates to
        # inactive regardless of what its expression matches.
        name = (payload.get("name") or payload.get("alert") or "").strip()
        rules = state["prometheus"].setdefault("alerting_rules", [])
        silences = (state["prometheus"].get("alertmanager") or {}).get("silences") or []
        for r in rules:
            if r.get("name") == name:
                r["enabled"] = not r.get("enabled", True)
                r["active_since"] = None  # re-enabling restarts the `for` hold
                evaluate_alert_rule(r, state["broken"], silences)
                _save_session(str(session_id), entry)
                verb = "enabled" if r["enabled"] else "disabled"
                return {"ok": True, "message": f"Alert rule {name} {verb}", "rule": r}
        return {"ok": False, "error": "alert rule not found"}

    if action == "add_alert_rule":
        group = (payload.get("group") or "lab").strip()
        name = (payload.get("name") or payload.get("alert") or "").strip()
        expr = (payload.get("expr") or "up == 0").strip()
        if not name:
            return {"ok": False, "error": "alert name is required"}
        if _promql_error(expr):
            return {"ok": False, "error": f"could not parse expression: {_promql_error(expr)}"}
        rules = state["prometheus"].setdefault("alerting_rules", [])
        if any(r.get("name") == name for r in rules):
            return {"ok": False, "error": f"Alert rule '{name}' already exists"}
        rule = {
            "group": group,
            "name": name,
            "expr": expr,
            "for": payload.get("for") or "5m",
            "labels": payload.get("labels") or {},
            "annotations": payload.get("annotations") or {"summary": name},
            "enabled": True,
            "health": "ok",
        }
        # Evaluate on creation: the payload's `state` is deliberately ignored so a
        # learner can't declare a rule "firing" — the expression has to earn it.
        silences = (state["prometheus"].get("alertmanager") or {}).get("silences") or []
        evaluate_alert_rule(rule, state["broken"], silences)
        rules.append(rule)
        _save_session(str(session_id), entry)
        return {"ok": True, "message": f"Added alert rule {name}", "rule": rule}

    if action == "add_recording_rule":
        group = (payload.get("group") or "lab").strip()
        name = (payload.get("name") or "").strip()
        expr = (payload.get("expr") or "").strip()
        if not name or not expr:
            return {"ok": False, "error": "name and expr are required"}
        if _promql_error(expr):
            return {"ok": False, "error": f"could not parse expression: {_promql_error(expr)}"}
        rules = state["prometheus"].setdefault("recording_rules", [])
        if any(r.get("name") == name for r in rules):
            return {"ok": False, "error": f"Recording rule '{name}' already exists"}
        rule = {"group": group, "name": name, "expr": expr, "health": "ok"}
        rules.append(rule)
        _save_session(str(session_id), entry)
        return {"ok": True, "message": f"Added recording rule {name}", "rule": rule}

    if action == "mark_fix_applied":
        # It used to turn every datasource and target healthy on request. Nothing was repaired, so it is refused.
        return {"ok": False, "error": "Marking a fix as applied is not supported: it repairs nothing. "
                                      "Change the data source, scrape target or rule that is broken."}

    ensure_v2(state)
    v2 = apply_v2_action(state, action, payload)
    if v2 is not None:
        if v2.get("ok"):
            _save_session(str(session_id), entry)
        return v2

    return {"ok": False, "error": f"unknown action: {action}"}


# ---------------------------------------------------------------------------
# Server-side grader — fail-CLOSED.
#
# The audit found the monitoring simulator was routed in simulation_provisioner
# but had NO validator: "Check" fell through to the generic path, which can
# fail-open on a fresh observability world. This grades against the *engine
# state* the learner repaired through the simulator UI (datasource health,
# scrape targets up, panels no longer "No data", alert rules quiet, series
# cardinality back to normal). A freshly-seeded scenario always carries an
# unresolved fault, so validation returns (False, reason) until the specific
# repair action (add_datasource / reload_config / delete_scrape_target /
# update_panel, etc.) clears it — never before.
# ---------------------------------------------------------------------------

def lab_task_results(session_id: str, scenario_slug: str = "") -> list[dict] | None:
    entry = _load_session(str(session_id))
    if not entry or not entry.get("state", {}).get("graded"):
        return None
    return LABS.task_results(entry["state"], scenario_slug or entry.get("scenario_slug") or "")


def validate_monitoring_task(session_id: str, scenario_slug: str, task_id: str) -> tuple[bool, str]:
    results = lab_task_results(session_id, scenario_slug)
    if results is None:
        return False, "No monitoring lab session"
    hit = next((t for t in results if t["id"] == task_id), None)
    if hit is None:
        return False, f"Unknown task {task_id}"
    return (True, "Task complete") if hit["done"] else (False, hit["detail"] or f"Not done yet: {hit['text']}")


def validate_monitoring_lab(session_id: str, scenario_slug: str = "") -> tuple[bool, str]:
    entry = _load_session(str(session_id))
    if not entry:
        # No engine state at all → cannot confirm the learner fixed anything.
        return False, "No monitoring session"
    if entry.get("state", {}).get("graded"):
        verdict = LABS.validate(entry["state"], scenario_slug or entry.get("scenario_slug") or "")
        return verdict if verdict is not None else (False, "NO_VALIDATION_SCRIPT")
    state = entry.get("state") or {}
    graf = state.get("grafana") or {}
    prom = state.get("prometheus") or {}
    broken = state.get("broken") or {}
    slug = (scenario_slug or entry.get("scenario_slug") or "").lower()

    # 1) Datasource health — a datasource-misconfig scenario fails until the
    #    Prometheus datasource is reachable again (or a replacement was added).
    ds_scenario = any(k in slug for k in ("datasource", "no-data", "nodata"))
    prom_ds = [d for d in graf.get("datasources", []) if d.get("type") == "prometheus"]
    prom_ds_ok = any(d.get("status") == "ok" for d in prom_ds)
    if ds_scenario:
        if not prom_ds_ok:
            return False, "Prometheus datasource health check still failing — add/fix the datasource"
        if broken.get("no_data_metrics"):
            return False, "Panels still return 'No data' — reload Prometheus / fix the datasource"

    # 2) Scrape targets / exporters must be up for a target-down scenario.
    down_targets = [t for t in prom.get("targets", []) if t.get("health") == "down"]
    target_scenario = any(
        k in slug for k in ("target-down", "exporter-down", "node-exporter", "scrape-fail",
                             "blackbox", "probe")
    )
    if target_scenario and down_targets:
        names = ", ".join(sorted(t.get("instance") or t.get("labels", {}).get("instance", "?")
                                 for t in down_targets))
        return False, f"Scrape target(s) still DOWN: {names}"

    # 3) High-cardinality / TSDB pressure must be relieved.
    if any(k in slug for k in ("cardinality", "high-card", "label-explosion")):
        if broken.get("high_cardinality_metric"):
            return False, "High cardinality still present — drop the unbounded label"
        if int(prom.get("tsdb", {}).get("head_series", 0)) > 800_000:
            return False, "TSDB head series still elevated — reduce cardinality"

    # 4) Alert misrouting / broken contact point must be resolved.
    if any(k in slug for k in ("alert", "flap", "contact-point", "routing", "silence")):
        if broken.get("alert_misrouted"):
            return False, "Alert routing still misconfigured — fix the contact point / route"
        cps = graf.get("contact_points", [])
        if any(not c.get("configured") for c in cps):
            unconf = next(c for c in cps if not c.get("configured"))
            return False, f"Contact point '{unconf.get('name')}' is not configured"

    # 5) Recording rule must evaluate cleanly.
    if "recording" in slug:
        bad_rr = [r for r in prom.get("recording_rules", []) if r.get("health") not in ("ok", None)]
        if bad_rr:
            return False, f"Recording rule {bad_rr[0].get('name')} still failing to evaluate"

    # 6) remote_write / federation reachability.
    if "remote-write" in slug or "remote_write" in slug:
        bad_rw = [w for w in prom.get("remote_write", []) if w.get("health") == "down"]
        if bad_rw:
            return False, "remote_write endpoint still unreachable"
    if "federation" in slug or "federate" in slug:
        fed = prom.get("federation") or {}
        if fed.get("enabled") and not fed.get("match"):
            return False, "Federation scrape still misconfigured (match[] empty)"

    # 7) Fail-closed backstop: for a scenario we didn't specifically key on, the
    #    generic broken summary must have been cleared or
    #    the primary health signals must be clean. This prevents a fresh, never-
    #    touched session (which always carries a fault summary + broken state)
    #    from auto-passing.
    keyed = ds_scenario or target_scenario or any(
        k in slug for k in ("cardinality", "high-card", "label-explosion", "alert", "flap",
                             "contact-point", "routing", "silence", "recording",
                             "remote-write", "remote_write", "federation", "federate")
    )
    if not keyed:
        has_signal_fault = (
            bool(down_targets)
            or bool(broken.get("no_data_metrics"))
            or bool(broken.get("high_cardinality_metric"))
            or bool(broken.get("panels_no_data"))
            or bool(broken.get("alert_misrouted"))
            or not prom_ds_ok
        )
        if has_signal_fault:
            return False, broken.get("summary") or "Monitoring stack still has an unresolved fault"
        if broken.get("summary"):
            # A described fault with nothing to repair it by: fail rather than take the learner's word.
            return False, "This older lab has no repair this console can check, so it cannot be completed here"

    return True, "Monitoring stack healthy — validation passed"


sim_store.register("monitoring", prefix="monitoring_session", ttl=SESSION_TTL, drop=drop_session,
                   resources=sim_adapters.monitoring)
