"""Graded OpenTelemetry labs: an OTel Collector pipeline + SDK settings fed with deterministic telemetry.

A lab = a world (otel_workload.py), two editable files (`collector.yaml`, `services.yaml`) containing the faults, and a checklist
graded on what ARRIVES at the backends after the CURRENT applied configuration has processed the synthetic stream (see
otel_sim.py): trace completeness, attribute presence, counts, series counts, quantile accuracy. Never on strings in the YAML
(except where a collateral constraint is about a security setting, e.g. TLS verification, which is a field of the model).

State shape (JSON): files (what the learner edits), applied (what is deployed; initial = files), world, history.
"""

from __future__ import annotations

import textwrap
from typing import Callable

from . import graded_labs
from . import otel_sim as S
from . import otel_workload as W

LABS = graded_labs.LabSet("otel", families=("otel_labs_a", "otel_labs_b", "otel_labs_c", "otel_labs_d",
                                          "practice_opentelemetry"))
FIXES: dict[str, Callable[[dict], dict]] = {}     # slug -> files -> fixed files (used by tests and the authoring check)
SERVICES = ("frontend", "checkout", "payment", "inventory")

LIMITATIONS = [
    "This is a MODEL of an OpenTelemetry pipeline, not the real Collector or SDKs: configuration is validated against the "
    "component grammar of the contrib distribution (around v0.120) that the model knows, and the telemetry is a deterministic "
    "synthetic stream of 60 shop requests; error messages follow the Collector's style but are not byte-identical.",
    "Only the components and options the model knows are reproduced (see `otelcol components`); other valid contrib components are "
    "accepted and do nothing. OTTL supports a subset (comparisons, IsMatch/HasPrefix/HasSuffix/Len/Concat/ToLowerCase; set, "
    "delete_key, delete_matching_keys, keep_keys, replace_pattern, truncate_all).",
    "Timing is scripted: SDK batch delays, batch/tail-sampling waits and the memory spike are deterministic numbers, not measured; "
    "retry queues, exporter back-pressure and real memory use are not modelled.",
    "Tempo, Prometheus and Loki are models: the viewers and the curl-able APIs (search, query, query_range) return their documented JSON shapes for those "
    "endpoints only; Jaeger and Zipkin UIs are not modelled and the trace viewer is this console's own.",
    "The SDK side is the OTEL_* environment of `services.yaml` (a simplified manifest): per-signal endpoint overrides, auto-instrumentation "
    "specifics and declarative file configuration are only modelled where a lab needs them (propagators, samplers, protocol/endpoint, "
    "semantic-convention opt-in, temporality, metric views).",
]

BACKENDS = {
    "tempo": {"signals": ["traces"], "grpc": 4317, "http": 4318, "tls": "none"},
    "prometheus": {"signals": ["metrics"], "http": 9090, "tls": "none", "scrape": "otel-collector:8889"},
    "loki": {"signals": ["logs"], "http": 3100, "tls": "none"},
}


def svc_yaml(over: dict | None = None, views: dict | None = None, header: str = "", names: tuple = SERVICES) -> str:
    """services.yaml text: per-service environment (what the Deployments set), optionally with metric views."""
    env = {n: {"OTEL_SERVICE_NAME": n, "OTEL_EXPORTER_OTLP_ENDPOINT": "http://otel-collector:4318"} for n in names}
    for n, d in (over or {}).items():
        for k, v in d.items():
            if v is None:
                env[n].pop(k, None)
            else:
                env[n][k] = v
    lines = ["# Per-service environment, as set in each Deployment of namespace 'shop' (values are strings).", "services:"]
    if header:
        lines.insert(1, header)
    for n in names:
        lines.append(f"  {n}:")
        lines.append("    env:")
        for k, v in env[n].items():
            lines.append(f'      {k}: "{v}"')
        if views and n in views:
            lines.append("    views:")
            for vw in views[n]:
                lines.append(textwrap.indent(vw.rstrip("\n"), "      "))
    return "\n".join(lines) + "\n"


def dedent(s: str) -> str:
    return textwrap.dedent(s).lstrip("\n")


def environment_text(world: dict, extra: str = "") -> str:
    lines = ["ENVIRONMENT (read-only reference)", "", "Namespace shop: frontend -> checkout -> payment, inventory"
             + (" (+ notifier via the orders queue)" if "notifier" in world["services"] else ""),
             "Collector: Deployment otel-collector in namespace observability, Service otel-collector (4317 gRPC, 4318 HTTP)",
             f"Collector container memory limit: {world['collector_limit_mib']} MiB",
             "", "Backends:"]
    for name, b in world["backends"].items():
        ports = ", ".join(f"{k} {b[k]}" for k in ("grpc", "http") if b.get(k))
        t = {"none": "plaintext", "server": f"TLS, certificate issued by the private CA {b.get('ca', '')}"}[b["tls"]]
        a = "; requires 'authorization: Bearer <ingest key>'" if b.get("auth") else ""
        lines.append(f"  {name}: ingests {', '.join(b['signals'])}; {ports}; {t}{a}")
    if world["collector_env"]:
        lines += ["", "Environment variables of the Collector container (names only):"]
        lines += [f"  {k}" for k in world["collector_env"]]
    if world["files_present"]:
        lines += ["", "Files mounted in the Collector container:"] + [f"  {p}" for p in world["files_present"]]
    if world["scrape_targets"]:
        lines += ["", "Scrapeable endpoints: " + ", ".join(world["scrape_targets"])]
    if extra:
        lines += ["", extra]
    lines += ["", "How you work: edit a file, save it, then `kubectl apply -f <file>`. A Collector configuration that does not validate "
              "puts the pod into CrashLoopBackOff and NO telemetry flows until it is fixed. Use `otelcol validate --config collector.yaml` "
              "before you apply."]
    return "\n".join(lines) + "\n"


def setup(state: dict, world: dict, collector: str, services: str, extra_env_text: str = "") -> None:
    state["world"] = world
    state["files"] = {"collector.yaml": collector, "services.yaml": services}
    state["applied"] = {"collector.yaml": collector, "services.yaml": services}
    state["readonly"] = {"environment.txt": environment_text(world, extra_env_text)}
    state["history"] = []


def run_state(state: dict) -> S.Result:
    return S.run(state["world"], state["applied"]["collector.yaml"], state["applied"]["services.yaml"])


# ----------------------------------------------------------------------------------------------- predicates

R = run_state


def p_running(state):
    res = R(state)
    return res.status == "running", f"the Collector is {res.status}: {res.status_detail or 'see the Collector log'}"


def _first_fail(res: S.Result) -> str:
    if res.export_failures:
        e = res.export_failures[0]
        return f' First export failure ({e[0]}, {e[1]}): {e[2]}'
    bad = [(k, v[1]) for k, v in res.reach.items() if not v[0]]
    if bad:
        return f" SDK export failure ({bad[0][0][0]}): {bad[0][1]}"
    return ""


def req_stats(state, backend="tempo"):
    res = R(state)
    rv = S.request_view(res, backend)
    return res, rv


def p_requests_traced(frac: float = 0.95, backend: str = "tempo", services: tuple | None = None, label: str = "requests"):
    def pred(state):
        res, rv = req_stats(state, backend)
        if res.status != "running":
            return False, f"the Collector is {res.status}: {res.status_detail}"
        n = sum(1 for r in rv if r.kept and (not services or any(s["svc"] in services for s in r.spans)))
        ok = n >= frac * len(rv)
        return ok, f"only {n} of {len(rv)} {label} have a span in {backend}.{_first_fail(res)}"
    return pred


def p_traces_complete(frac: float = 0.95, only: str | None = None, backend: str = "tempo"):
    """Every (matching) request is ONE trace holding all of its spans."""
    def pred(state):
        res, rv = req_stats(state, backend)
        sel = [r for r in rv if only is None or (only == "error" and r.error) or (only == "slow" and r.slow)]
        n = sum(1 for r in sel if r.complete)
        ok = bool(sel) and n >= frac * len(sel)
        kind = "request" if only is None else f"{only} request"
        return ok, f"only {n} of {len(sel)} {kind}s are complete traces in {backend} (a trace needs all of its spans under one trace id).{_first_fail(res)}"
    return pred


def p_all(*preds):
    def pred(state):
        for p in preds:
            ok, why = p(state)
            if not ok:
                return False, why
        return True, ""
    return pred


def exporters_of(state, typ: str | None = None) -> list:
    col = R(state).col
    return [c for (k, _), c in col.comps.items() if k == "exporter" and (typ is None or c.typ == typ)]


def kept_fraction(state, backend="tempo") -> float:
    res, rv = req_stats(state, backend)
    return sum(1 for r in rv if r.kept) / max(1, len(rv))
