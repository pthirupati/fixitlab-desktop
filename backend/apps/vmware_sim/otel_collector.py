"""OpenTelemetry Collector configuration: strict loading and validation (the `otelcol validate` model).

This models the real configuration grammar of the Collector (receivers / processors / exporters / connectors /
extensions / service) as shipped in the contrib distribution around v0.120: unknown top-level keys, unknown component
types, unknown keys inside a modelled component, references to components that are not configured, pipelines without
receivers or exporters, signal types a component does not support, connectors that are not used as exporter AND receiver,
and per-component value checks (batch, memory_limiter, filter, transform, tail_sampling, ...).

Error messages follow the style of the Collector's but are not byte-identical (they are produced by this model, not by the
real binary). Validation is staged like the real one: decode errors first, then component configuration, then pipeline
graph; the first stage with errors is reported.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from . import otel_ottl as ottl
from .cfglab import YamlError, load_yaml, parse_duration

SIGNALS = ("traces", "metrics", "logs")
T, M, L = "traces", "metrics", "logs"

# type -> signals supported (as receiver / processor / exporter)
RECEIVERS = {"otlp": {T, M, L}, "prometheus": {M}, "hostmetrics": {M}, "filelog": {L}, "jaeger": {T}, "zipkin": {T},
             "kafka": {T, M, L}, "syslog": {L}, "fluentforward": {L}}
PROCESSORS = {"batch": {T, M, L}, "memory_limiter": {T, M, L}, "filter": {T, M, L}, "attributes": {T, M, L},
              "resource": {T, M, L}, "resourcedetection": {T, M, L}, "transform": {T, M, L},
              "probabilistic_sampler": {T, L}, "tail_sampling": {T}, "k8sattributes": {T, M, L}, "span": {T},
              "groupbytrace": {T}, "cumulativetodelta": {M}, "deltatocumulative": {M}, "redaction": {T, L},
              "metricstransform": {M}, "groupbyattrs": {T, M, L}}
EXPORTERS = {"otlp": {T, M, L}, "otlphttp": {T, M, L}, "debug": {T, M, L}, "prometheus": {M},
             "prometheusremotewrite": {M}, "file": {T, M, L}, "loadbalancing": {T, L}, "kafka": {T, M, L},
             "zipkin": {T}, "nop": {T, M, L}}
CONNECTORS = {"spanmetrics": ({T}, {M}), "servicegraph": ({T}, {M}), "count": ({T, M, L}, {M}), "forward": ({T, M, L}, {T, M, L}),
              "routing": ({T, M, L}, {T, M, L})}
EXTENSIONS = {"health_check", "pprof", "zpages", "basicauth", "bearertokenauth", "oauth2client", "file_storage"}
MODELLED = {"otlp", "prometheus", "batch", "memory_limiter", "filter", "attributes", "resource", "resourcedetection", "transform",
            "probabilistic_sampler", "tail_sampling", "cumulativetodelta", "deltatocumulative", "otlphttp", "debug",
            "spanmetrics", "forward", "health_check", "bearertokenauth", "pprof", "zpages"}
MODELLED |= {"prometheusremotewrite"}

TLS_KEYS = {"insecure", "insecure_skip_verify", "ca_file", "ca_pem", "cert_file", "cert_pem", "key_file", "key_pem",
            "server_name_override", "min_version", "max_version", "reload_interval", "include_system_ca_certs_pool"}
EXPORTER_COMMON = {"timeout", "retry_on_failure", "sending_queue", "compression", "headers", "auth", "tls", "endpoint",
                   "read_buffer_size", "write_buffer_size", "keepalive", "balancer_name", "wait_for_ready", "metadata_keys"}
ALLOWED_KEYS: dict[str, set[str]] = {
    "otlp:receiver": {"protocols"},
    "prometheus:receiver": {"config", "trim_metric_suffixes", "use_start_time_metric", "report_extra_scrape_metrics"},
    "batch": {"timeout", "send_batch_size", "send_batch_max_size", "metadata_keys", "metadata_cardinality_limit"},
    "memory_limiter": {"check_interval", "limit_mib", "spike_limit_mib", "limit_percentage", "spike_limit_percentage"},
    "filter": {"error_mode", "traces", "metrics", "logs"},
    "attributes": {"actions", "include", "exclude"},
    "resource": {"attributes"},
    "resourcedetection": {"detectors", "override", "timeout", "attributes", "system", "env", "docker", "ec2", "gcp", "azure",
                          "k8snode", "eks", "aks", "gke"},
    "transform": {"error_mode", "trace_statements", "metric_statements", "log_statements", "flatten_data"},
    "probabilistic_sampler": {"sampling_percentage", "hash_seed", "mode", "fail_closed", "sampling_precision", "attribute_source",
                              "from_attribute", "sampling_priority"},
    "tail_sampling": {"decision_wait", "num_traces", "expected_new_traces_per_sec", "policies", "decision_cache"},
    "cumulativetodelta": {"include", "exclude", "max_staleness", "initial_value"},
    "deltatocumulative": {"max_stale", "max_streams"},
    "otlp:exporter": EXPORTER_COMMON,
    "otlphttp:exporter": EXPORTER_COMMON | {"traces_endpoint", "metrics_endpoint", "logs_endpoint", "encoding", "max_idle_conns",
                                           "max_conns_per_host", "idle_conn_timeout", "disable_keep_alives"},
    "debug": {"verbosity", "sampling_initial", "sampling_thereafter", "use_internal_logger"},
    "prometheus:exporter": {"endpoint", "namespace", "const_labels", "send_timestamps", "metric_expiration",
                            "resource_to_telemetry_conversion", "enable_open_metrics", "add_metric_suffixes", "tls"},
    "prometheusremotewrite": EXPORTER_COMMON | {"namespace", "external_labels", "resource_to_telemetry_conversion", "target_info",
                                                "add_metric_suffixes", "remote_write_queue", "max_batch_size_bytes"},
    "spanmetrics": {"histogram", "dimensions", "exclude_dimensions", "dimensions_cache_size", "aggregation_temporality",
                    "metrics_flush_interval", "namespace", "events", "resource_metrics_key_attributes", "metrics_expiration",
                    "exemplars"},
    "forward": set(),
    "health_check": {"endpoint", "path", "response_body", "check_collector_pipeline", "tls", "http", "grpc", "compression_algorithms"},
    "bearertokenauth": {"token", "filename", "scheme", "header"},
    "pprof": {"endpoint", "block_profile_fraction", "mutex_profile_fraction", "save_to_file"},
    "zpages": {"endpoint"},
}
SERVICE_KEYS = {"extensions", "pipelines", "telemetry"}
TOP_KEYS = {"receivers", "processors", "exporters", "connectors", "extensions", "service"}
ENV_RE = re.compile(r"\$\{(?:env:)?([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")


@dataclass
class Comp:
    kind: str           # receiver | processor | exporter | connector | extension
    cid: str            # type or type/name
    typ: str
    cfg: dict
    parsed: Any = None  # parsed OTTL / policies


@dataclass
class Pipeline:
    pid: str
    signal: str
    receivers: list[str]
    processors: list[str]
    exporters: list[str]


@dataclass
class Collector:
    comps: dict[tuple[str, str], Comp] = field(default_factory=dict)
    pipelines: dict[str, Pipeline] = field(default_factory=dict)
    extensions: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    stage: str = ""
    warnings: list[str] = field(default_factory=list)
    raw: dict = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors

    def comp(self, kind: str, cid: str) -> Comp | None:
        return self.comps.get((kind, cid))


def _typ(cid: str) -> str:
    return cid.split("/", 1)[0]


def _expand(obj: Any, env: dict, warnings: list[str]) -> Any:
    if isinstance(obj, dict):
        return {k: _expand(v, env, warnings) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_expand(v, env, warnings) for v in obj]
    if isinstance(obj, str):
        def rep(m):
            name, default = m.group(1), m.group(2)
            if name in env:
                return str(env[name])
            warnings.append(f'Configuration references unset environment variable "{name}"')
            return default if default is not None else ""
        return ENV_RE.sub(rep, obj.replace("$$", "\x00")).replace("\x00", "$")
    return obj


def _invalid_keys(cfg: Any, allowed: set[str], where: str) -> str | None:
    if cfg is None:
        return None
    if not isinstance(cfg, dict):
        return f"error decoding '{where}': expected a map, got '{type(cfg).__name__}'"
    bad = sorted(k for k in cfg if k not in allowed)
    if bad:
        return f"error decoding '{where}': '' has invalid keys: {', '.join(str(b) for b in bad)}"
    return None


def _dur(cfg: dict, key: str, where: str, errs: list[str], positive: bool = False):
    if key in cfg:
        try:
            v = parse_duration(cfg[key], key)
        except ValueError as exc:
            errs.append(f"error decoding '{where}': '{key}': {exc}")
            return None
        if positive and v <= 0:
            errs.append(f"{where}: {key} must be greater than zero")
        return v
    return None


def _check_tls(cfg: Any, where: str, errs: list[str]) -> None:
    if cfg is None:
        return
    msg = _invalid_keys(cfg, TLS_KEYS, where)
    if msg:
        errs.append(msg)


def _check_component(kind: str, cid: str, typ: str, cfg: Any, errs: list[str], env: dict) -> Any:
    where = {"receiver": "receivers", "processor": "processors", "exporter": "exporters", "connector": "connectors",
             "extension": "extensions"}[kind] + "::" + cid
    cfg = {} if cfg is None else cfg
    key = typ if typ in ALLOWED_KEYS else f"{typ}:{kind}"
    if key in ALLOWED_KEYS:
        msg = _invalid_keys(cfg, ALLOWED_KEYS[key], where)
        if msg:
            errs.append(msg)
            return None
    elif typ in MODELLED or f"{typ}:{kind}" in ALLOWED_KEYS:
        pass
    parsed = None
    if typ == "otlp" and kind == "receiver":
        protos = cfg.get("protocols")
        if not isinstance(protos, dict) or not protos:
            errs.append(f"{where}: must specify at least one protocol when using the OTLP receiver")
            return None
        for p, pc in protos.items():
            if p not in ("grpc", "http"):
                errs.append(f"error decoding '{where}': 'protocols' has invalid keys: {p}")
                continue
            pc = {} if pc is None else pc
            msg = _invalid_keys(pc, {"endpoint", "tls", "transport", "max_recv_msg_size_mib", "max_concurrent_streams",
                                     "read_buffer_size", "write_buffer_size", "keepalive", "auth", "include_metadata", "cors",
                                     "traces_url_path", "metrics_url_path", "logs_url_path", "max_request_body_size"},
                                f"{where}::protocols::{p}")
            if msg:
                errs.append(msg)
            _check_tls(pc.get("tls"), f"{where}::protocols::{p}::tls", errs)
            ep = pc.get("endpoint")
            if ep is not None and not re.fullmatch(r"[^:\s]*:\d+", str(ep)):
                errs.append(f'{where}: invalid endpoint "{ep}" for protocol {p}: missing port in address')
    elif typ == "prometheus" and kind == "receiver":
        sc = ((cfg.get("config") or {}).get("scrape_configs"))
        if not isinstance(sc, list) or not sc:
            errs.append(f"{where}: no Prometheus configuration (config.scrape_configs) was provided")
            return None
        for j in sc:
            if not isinstance(j, dict) or not j.get("job_name"):
                errs.append(f"{where}: scrape_configs entry is missing job_name")
    elif typ == "batch":
        _dur(cfg, "timeout", where, errs)
        n, mx = cfg.get("send_batch_size", 8192), cfg.get("send_batch_max_size", 0)
        if not isinstance(n, int) or not isinstance(mx, int) or n < 0 or mx < 0:
            errs.append(f"{where}: send_batch_size and send_batch_max_size must be non-negative integers")
        elif mx and mx < n:
            errs.append(f"{where}: send_batch_max_size must be greater or equal to send_batch_size")
    elif typ == "memory_limiter":
        ci = _dur(cfg, "check_interval", where, errs)
        if "check_interval" not in cfg or ci == 0:
            errs.append(f"{where}: checkinterval must be greater than zero")
        lm, lp = cfg.get("limit_mib", 0), cfg.get("limit_percentage", 0)
        if not (lm or lp):
            errs.append(f"{where}: either limit_mib or limit_percentage must be greater than zero")
        elif lm and cfg.get("spike_limit_mib", 0) and cfg["spike_limit_mib"] >= lm:
            errs.append(f"{where}: spike_limit_mib must be smaller than limit_mib")
        elif lp and cfg.get("spike_limit_percentage", 0) > lp:
            errs.append(f"{where}: spike_limit_percentage must be smaller than limit_percentage")
    elif typ == "filter":
        em = cfg.get("error_mode", "propagate")
        if em not in ("ignore", "silent", "propagate"):
            errs.append(f"error decoding '{where}': unknown error mode {em}")
        conds: dict[str, list] = {}
        for sig, sub in (("traces", {"span", "spanevent"}), ("metrics", {"metric", "datapoint"}), ("logs", {"log_record"})):
            blk = cfg.get(sig)
            if blk is None:
                continue
            msg = _invalid_keys(blk, sub, f"{where}::{sig}")
            if msg:
                errs.append(msg)
                continue
            for ctxname, lst in (blk or {}).items():
                if not isinstance(lst, list):
                    errs.append(f"error decoding '{where}::{sig}::{ctxname}': expected a list of OTTL conditions")
                    continue
                for c in lst:
                    try:
                        conds.setdefault(sig, []).append((ctxname, ottl.parse_condition(str(c))))
                    except ottl.OttlError as exc:
                        errs.append(f"{where}: {exc}")
        parsed = conds
    elif typ == "transform":
        stm: dict[str, list] = {}
        for sig, k in (("traces", "trace_statements"), ("metrics", "metric_statements"), ("logs", "log_statements")):
            for blk in cfg.get(k) or []:
                if isinstance(blk, str):
                    blk = {"statements": [blk]}
                if not isinstance(blk, dict):
                    errs.append(f"error decoding '{where}::{k}': expected a map")
                    continue
                msg = _invalid_keys(blk, {"context", "statements", "conditions", "error_mode"}, f"{where}::{k}")
                if msg:
                    errs.append(msg)
                    continue
                ctxname = blk.get("context", "span" if sig == "traces" else "datapoint" if sig == "metrics" else "log")
                valid = {"traces": {"resource", "scope", "span", "spanevent"}, "metrics": {"resource", "scope", "metric", "datapoint"},
                         "logs": {"resource", "scope", "log"}}[sig]
                if ctxname not in valid:
                    errs.append(f'{where}: unknown context "{ctxname}" for {sig}')
                    continue
                for s in blk.get("statements") or []:
                    try:
                        stm.setdefault(sig, []).append((ctxname, ottl.parse_statement(str(s))))
                    except ottl.OttlError as exc:
                        errs.append(f"{where}: {exc}")
        parsed = stm
    elif typ in ("attributes", "resource"):
        acts = cfg.get("actions") if typ == "attributes" else cfg.get("attributes")
        if not isinstance(acts, list) or not acts:
            errs.append(f"{where}: {'actions' if typ == 'attributes' else 'attributes'} must be specified and not empty")
        else:
            for a in acts:
                if not isinstance(a, dict):
                    errs.append(f"{where}: each action must be a map")
                    continue
                msg = _invalid_keys(a, {"key", "action", "value", "from_attribute", "from_context", "pattern", "converted_type"},
                                    f"{where}::actions")
                if msg:
                    errs.append(msg)
                    continue
                if not a.get("key") and a.get("action") != "extract":
                    errs.append(f"{where}: missing required field \"key\"")
                act = a.get("action")
                if act not in ("insert", "update", "upsert", "delete", "hash", "extract", "convert"):
                    errs.append(f'{where}: error creating AttrProc due to invalid action "{act}" at the index {acts.index(a)}')
                elif act in ("insert", "update", "upsert") and "value" not in a and "from_attribute" not in a and "from_context" not in a:
                    errs.append(f'{where}: error creating AttrProc. Either field "value", "from_attribute" or "from_context" '
                                f'setting must be specified for {a.get("key")}')
        if typ == "attributes":
            for side in ("include", "exclude"):
                blk = cfg.get(side)
                if blk is not None:
                    msg = _invalid_keys(blk, {"match_type", "services", "span_names", "span_kinds", "attributes", "libraries",
                                              "resources", "log_bodies", "log_severity_texts", "metric_names"}, f"{where}::{side}")
                    if msg:
                        errs.append(msg)
                    elif blk.get("match_type") not in ("strict", "regexp"):
                        errs.append(f"{where}: match_type must be strict or regexp in {side}")
    elif typ == "probabilistic_sampler":
        p = cfg.get("sampling_percentage", 0)
        if not isinstance(p, (int, float)) or p < 0 or p > 100:
            errs.append(f"{where}: sampling rate is invalid: {p}%")
    elif typ == "tail_sampling":
        _dur(cfg, "decision_wait", where, errs)
        pol = cfg.get("policies")
        if not isinstance(pol, list) or not pol:
            errs.append(f"{where}: at least one policy must be configured")
        else:
            names = set()
            parsed = []
            for i, p in enumerate(pol):
                err = _check_policy(p, f"{where}::policies[{i}]")
                if err:
                    errs.append(err)
                    continue
                if p["name"] in names:
                    errs.append(f"{where}: duplicate policy name {p['name']}")
                names.add(p["name"])
                parsed.append(p)
        n = cfg.get("num_traces", 50000)
        if not isinstance(n, int) or n < 1:
            errs.append(f"{where}: num_traces must be a positive integer")
    elif typ in ("otlp", "otlphttp") and kind == "exporter":
        if not cfg.get("endpoint") and not cfg.get("traces_endpoint") and not cfg.get("metrics_endpoint") and not cfg.get("logs_endpoint"):
            errs.append(f"{where}: requires a non-empty \"endpoint\"")
        _check_tls(cfg.get("tls"), f"{where}::tls", errs)
        ep = cfg.get("endpoint")
        if typ == "otlp" and ep and "://" in str(ep) and str(ep).split("://")[0] not in ("http", "https", "dns", "unix"):
            errs.append(f'{where}: unsupported scheme in endpoint "{ep}"')
    elif typ == "prometheusremotewrite":
        if not cfg.get("endpoint"):
            errs.append(f"{where}: requires a non-empty \"endpoint\"")
        _check_tls(cfg.get("tls"), f"{where}::tls", errs)
    elif typ == "debug":
        v = cfg.get("verbosity", "basic")
        if v not in ("basic", "normal", "detailed"):
            errs.append(f"{where}: verbosity level {v!r} is not supported (use basic, normal or detailed)")
    elif typ == "prometheus" and kind == "exporter":
        ep = cfg.get("endpoint")
        if not ep:
            errs.append(f"{where}: \"endpoint\" must be non-empty")
    elif typ == "spanmetrics":
        for d in cfg.get("dimensions") or []:
            if not isinstance(d, dict) or not d.get("name"):
                errs.append(f"{where}: dimension without a name")
        hist = cfg.get("histogram") or {}
        bks = ((hist.get("explicit") or {}).get("buckets")) if isinstance(hist, dict) else None
        if bks is not None:
            try:
                vals = [parse_duration(b, "bucket") for b in bks]
                if vals != sorted(vals):
                    errs.append(f"{where}: histogram buckets must be sorted")
            except ValueError as exc:
                errs.append(f"{where}: {exc}")
    elif typ == "health_check":
        pass
    elif typ == "deltatocumulative" and "max_stale" in cfg:
        _dur(cfg, "max_stale", where, errs)
    return parsed


def _check_policy(p: Any, where: str) -> str | None:
    if not isinstance(p, dict) or not p.get("name") or not p.get("type"):
        return f"{where}: policy requires a name and a type"
    t = p["type"]
    known = {"always_sample", "latency", "numeric_attribute", "probabilistic", "status_code", "string_attribute", "rate_limiting",
             "span_count", "trace_state", "boolean_attribute", "ottl_condition", "and", "composite"}
    if t not in known:
        return f'{where}: unknown policy type "{t}"'
    if t in ("composite",):
        return f'{where}: policy type "composite" is not modelled by this lab (use and / the simple policy types)'
    sub = p.get(t)
    if t == "latency":
        if not isinstance(sub, dict) or "threshold_ms" not in sub:
            return f"{where}: latency policy requires latency.threshold_ms"
        if not isinstance(sub["threshold_ms"], (int, float)) or sub["threshold_ms"] < 0:
            return f"{where}: threshold_ms must be a non-negative number"
    elif t == "status_code":
        sc = (sub or {}).get("status_codes") if isinstance(sub, dict) else None
        if not isinstance(sc, list) or not sc or any(str(x).upper() not in ("OK", "ERROR", "UNSET") for x in sc):
            return f"{where}: status_code policy requires status_codes drawn from OK, ERROR, UNSET"
    elif t == "probabilistic":
        sp = (sub or {}).get("sampling_percentage") if isinstance(sub, dict) else None
        if not isinstance(sp, (int, float)) or sp < 0 or sp > 100:
            return f"{where}: probabilistic.sampling_percentage must be between 0 and 100"
    elif t == "string_attribute":
        if not isinstance(sub, dict) or not sub.get("key") or not sub.get("values"):
            return f"{where}: string_attribute policy requires key and values"
    elif t == "span_count":
        if not isinstance(sub, dict) or "min_spans" not in sub:
            return f"{where}: span_count policy requires min_spans"
    elif t == "and":
        subs = ((sub or {}).get("and_sub_policy") if isinstance(sub, dict) else None) or []
        if not subs:
            return f"{where}: and policy requires and_sub_policy"
        for i, s in enumerate(subs):
            e = _check_policy(s, f"{where}::and_sub_policy[{i}]")
            if e:
                return e
    return None


def load(text: str, env: dict | None = None) -> Collector:
    """Parse and validate a Collector configuration. Never raises; problems are in `.errors` with the failing `.stage`."""
    col = Collector()
    env = env or {}
    try:
        raw = load_yaml(text)
    except YamlError as exc:
        col.errors, col.stage = [f"cannot unmarshal the configuration: {exc}"], "decode"
        return col
    if not isinstance(raw, dict) or not raw:
        col.errors, col.stage = ["cannot unmarshal the configuration: the config file is empty or not a map"], "decode"
        return col
    raw = _expand(raw, env, col.warnings)
    col.raw = raw
    errs: list[str] = []
    bad = sorted(k for k in raw if k not in TOP_KEYS)
    if bad:
        errs.append(f"'' has invalid keys: {', '.join(bad)}")
    sect = {"receivers": ("receiver", RECEIVERS), "processors": ("processor", PROCESSORS), "exporters": ("exporter", EXPORTERS),
            "connectors": ("connector", CONNECTORS), "extensions": ("extension", {e: None for e in EXTENSIONS})}
    for name, (kind, valid) in sect.items():
        blk = raw.get(name)
        if blk is None:
            continue
        if not isinstance(blk, dict):
            errs.append(f"error decoding '{name}': expected a map, got '{type(blk).__name__}'")
            continue
        for cid, cfg in blk.items():
            typ = _typ(str(cid))
            if typ not in valid:
                errs.append(f"error decoding '{name}': unknown type: \"{typ}\" for id: \"{cid}\" "
                            f"(valid values: [{' '.join(sorted(valid))}])")
                continue
            col.comps[(kind, str(cid))] = Comp(kind, str(cid), typ, cfg if isinstance(cfg, dict) else {})
    svc = raw.get("service")
    if svc is None:
        errs.append("service: must have at least one pipeline")
    elif not isinstance(svc, dict):
        errs.append("error decoding 'service': expected a map")
    else:
        msg = _invalid_keys(svc, SERVICE_KEYS, "service")
        if msg:
            errs.append(msg)
    if errs:
        col.errors, col.stage = errs, "decode"
        return col
    # component-level checks
    cerrs: list[str] = []
    for (kind, cid), comp in col.comps.items():
        comp.parsed = _check_component(kind, cid, comp.typ, raw[{"receiver": "receivers", "processor": "processors", "exporter": "exporters",
                                                                 "connector": "connectors", "extension": "extensions"}[kind]][cid], cerrs, env)
    if cerrs:
        col.errors, col.stage = cerrs, "component"
        return col
    # pipeline graph
    perrs: list[str] = []
    pls = (svc or {}).get("pipelines")
    if not isinstance(pls, dict) or not pls:
        perrs.append("service: must have at least one pipeline")
        pls = {}
    col.extensions = list((svc or {}).get("extensions") or [])
    for ext in col.extensions:
        if ("extension", str(ext)) not in col.comps:
            perrs.append(f'service::extensions: references extension "{ext}" which is not configured')
    for pid, pc in pls.items():
        sig = str(pid).split("/", 1)[0]
        if sig not in SIGNALS:
            perrs.append(f'service::pipelines::{pid}: unknown datatype "{sig}"')
            continue
        if not isinstance(pc, dict):
            perrs.append(f"service::pipelines::{pid}: expected a map")
            continue
        msg = _invalid_keys(pc, {"receivers", "processors", "exporters"}, f"service::pipelines::{pid}")
        if msg:
            perrs.append(msg)
            continue
        rcv, prc, exp = (list(map(str, pc.get(k) or [])) for k in ("receivers", "processors", "exporters"))
        if not rcv:
            perrs.append(f"service::pipelines::{pid}: must have at least one receiver")
        if not exp:
            perrs.append(f"service::pipelines::{pid}: must have at least one exporter")
        for kind, ids in (("receiver", rcv), ("processor", prc), ("exporter", exp)):
            for x in dict.fromkeys(ids):
                if ids.count(x) > 1:
                    perrs.append(f'service::pipelines::{pid}: references {kind} "{x}" multiple times')
                if (kind, x) not in col.comps and not (kind in ("receiver", "exporter") and ("connector", x) in col.comps):
                    perrs.append(f'service::pipelines::{pid}: references {kind} "{x}" which is not configured')
        col.pipelines[str(pid)] = Pipeline(str(pid), sig, rcv, prc, exp)
    # signal support
    for pid, pl in col.pipelines.items():
        for kind, ids, table in (("receiver", pl.receivers, RECEIVERS), ("processor", pl.processors, PROCESSORS),
                                 ("exporter", pl.exporters, EXPORTERS)):
            for x in ids:
                comp = col.comps.get((kind, x)) or col.comps.get(("connector", x))
                if comp is None:
                    continue
                if comp.kind == "connector":
                    ins, outs = CONNECTORS[comp.typ]
                    ok = pl.signal in (outs if kind == "receiver" else ins)
                else:
                    ok = pl.signal in table[comp.typ]
                if not ok:
                    perrs.append(f'failed to build pipelines: failed to create "{x}" {kind} for data type "{pl.signal}": '
                                 f"telemetry type is not supported")
    # connectors must be both exporter and receiver
    for (kind, cid), comp in col.comps.items():
        if kind != "connector":
            continue
        as_exp = [p for p in col.pipelines.values() if cid in p.exporters]
        as_rcv = [p for p in col.pipelines.values() if cid in p.receivers]
        ins, outs = CONNECTORS[comp.typ]
        if as_exp and not any(p.signal in outs for p in as_rcv):
            perrs.append(f'connector "{cid}" used as exporter in {as_exp[0].pid} pipeline but not used in any supported receiver pipeline')
        if as_rcv and not any(p.signal in ins for p in as_exp):
            perrs.append(f'connector "{cid}" used as receiver in {as_rcv[0].pid} pipeline but not used in any supported exporter pipeline')
    if perrs:
        col.errors, col.stage = list(dict.fromkeys(perrs)), "pipeline"
        return col
    # unused components are accepted (they simply do nothing) but reported
    used = set()
    for pl in col.pipelines.values():
        used.update(("receiver", x) for x in pl.receivers)
        used.update(("processor", x) for x in pl.processors)
        used.update(("exporter", x) for x in pl.exporters)
        used.update(("connector", x) for x in pl.receivers + pl.exporters)
    for (kind, cid) in col.comps:
        if kind in ("extension", "connector"):
            continue
        if (kind, cid) not in used:
            col.warnings.append(f"{kind} \"{cid}\" is configured but not used by any pipeline (it does nothing)")
    return col


def listen_endpoint(cfg: dict, proto: str) -> tuple[str, int] | None:
    """(host, port) an OTLP receiver protocol listens on, applying the contrib defaults (localhost since v0.104)."""
    pc = ((cfg.get("protocols") or {}).get(proto))
    if pc is None and proto not in (cfg.get("protocols") or {}):
        return None
    pc = pc or {}
    default = {"grpc": "localhost:4317", "http": "localhost:4318"}[proto]
    ep = str(pc.get("endpoint") or default)
    host, _, port = ep.rpartition(":")
    return host or "localhost", int(port)
