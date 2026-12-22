"""The observability world behind the graded Grafana / Prometheus labs.

A graded lab keeps its truth in `state["mon"]`:
  * `files`    the text of prometheus.yml, rule files and alertmanager.yml exactly as the learner edits them;
  * `running`  what Prometheus / Alertmanager actually loaded at the last successful reload (an edit changes nothing
               until the learner reloads, and a config that fails validation is refused and the old one keeps running);
  * `world`    the reality the configs are checked against: which exporters listen on which host:port, with which
               scheme / path / TLS certificate / latency, and which series each one exposes;
  * `clock`    a virtual clock (UTC) that only moves when the learner waits, so `for:` durations, silences and mute
               timings are deterministic;
  * `grafana`  datasources, dashboards, variables, alert rules, contact points, notification policy, mute timings.

Everything the consoles show (targets, query results, alert states, who gets paged) is *derived* from those inputs by
`derive()`: scrape -> relabel -> series store -> recording rules -> alert rules -> Alertmanager routing / inhibition /
silences. Nothing is a flag the learner can clear. It is a model for training, not Prometheus itself; the lab
`limitations` and the module docstring of `monitoring_promql` list what is simplified.
"""

from __future__ import annotations

import calendar
import fnmatch
import hashlib
import json
import re
import time
from typing import Any

import yaml

from . import monitoring_promql as pq

EPOCH0 = calendar.timegm((2026, 10, 27, 10, 42, 0))  # Tuesday 10:42 UTC
METRIC_NAME = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")
LABEL_NAME = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_UNIT_SEC = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, "y": 31536000}


def dur(text: Any, default: float = 0.0) -> float:
    if text is None or text == "":
        return default
    if isinstance(text, (int, float)):
        return float(text)
    try:
        return pq.parse_duration(str(text))
    except pq.PromQLError:
        return default


def clock_str(ts: float) -> str:
    return time.strftime("%a %Y-%m-%d %H:%M:%S UTC", time.gmtime(ts))


def iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


# ── YAML + schema validation (Prometheus is strict about unknown fields) ────

PROM_TOP = {"global", "scrape_configs", "rule_files", "alerting", "remote_write", "remote_read", "storage", "tracing",
            "runtime", "scrape_config_files"}
SCRAPE_KEYS = {"job_name", "scrape_interval", "scrape_timeout", "metrics_path", "scheme", "honor_labels",
               "honor_timestamps", "params", "basic_auth", "authorization", "tls_config", "static_configs",
               "file_sd_configs", "relabel_configs", "metric_relabel_configs", "sample_limit", "label_limit",
               "target_limit", "follow_redirects", "enable_http2", "proxy_url", "body_size_limit",
               "label_name_length_limit", "label_value_length_limit", "label_name_value_length_limit"}
RELABEL_KEYS = {"source_labels", "separator", "regex", "modulus", "target_label", "replacement", "action"}
RELABEL_ACTIONS = {"replace", "keep", "drop", "hashmod", "labelmap", "labeldrop", "labelkeep", "lowercase",
                   "uppercase", "keepequal", "dropequal"}
RULE_KEYS = {"record", "alert", "expr", "for", "keep_firing_for", "labels", "annotations"}


def load_yaml(text: str, path: str) -> tuple[Any, str]:
    try:
        return yaml.safe_load(text or ""), ""
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = f"line {mark.line + 1}: " if mark else ""
        return None, f"parsing YAML file {path}: yaml: {line}{getattr(exc, 'problem', None) or 'invalid YAML'}"


def _unknown(keys, allowed, typ: str, path: str) -> str:
    bad = sorted(k for k in keys if k not in allowed)
    return f"parsing YAML file {path}: yaml: unmarshal errors: field {bad[0]} not found in type {typ}" if bad else ""


def check_relabel(rcs: Any, where: str) -> str:
    if rcs is None:
        return ""
    if not isinstance(rcs, list):
        return f"{where}: expected a list of relabel configs"
    for rc in rcs:
        if not isinstance(rc, dict):
            return f"{where}: relabel config must be a mapping"
        bad = sorted(k for k in rc if k not in RELABEL_KEYS)
        if bad:
            return f"{where}: field {bad[0]} not found in type relabel.plain"
        act = str(rc.get("action", "replace")).lower()
        if act not in RELABEL_ACTIONS:
            return f"{where}: unknown relabel action \"{rc.get('action')}\""
        if act in ("keep", "drop", "replace", "hashmod", "lowercase", "uppercase") and not rc.get("source_labels") and act != "replace":
            return f"{where}: {act} action requires at least one source_label"
        if act == "replace" and not rc.get("target_label"):
            return f"{where}: relabel configuration for replace action requires 'target_label' value"
        try:
            re.compile(str(rc.get("regex", "(.*)")))
        except re.error as exc:
            return f"{where}: error parsing regexp: {exc}"
    return ""


def parse_prom_config(text: str, world: dict, files: dict) -> tuple[dict | None, str]:
    path = "/etc/prometheus/prometheus.yml"
    cfg, err = load_yaml(text, path)
    if err:
        return None, err
    cfg = cfg or {}
    if not isinstance(cfg, dict):
        return None, f"parsing YAML file {path}: yaml: cannot unmarshal into config"
    err = _unknown(cfg.keys(), PROM_TOP, "config.plain", path)
    if err:
        return None, err
    cfg.setdefault("global", {})
    cfg.setdefault("scrape_configs", [])
    seen = set()
    for sc in cfg["scrape_configs"] or []:
        if not isinstance(sc, dict):
            return None, f"{path}: scrape config must be a mapping"
        err = _unknown(sc.keys(), SCRAPE_KEYS, "config.ScrapeConfig", path)
        if err:
            return None, err
        job = sc.get("job_name")
        if not job:
            return None, f"{path}: job_name is empty"
        if job in seen:
            return None, f"{path}: found multiple scrape configs with job name \"{job}\""
        seen.add(job)
        g = cfg["global"]
        interval = dur(sc.get("scrape_interval"), dur(g.get("scrape_interval"), 60))
        timeout = dur(sc.get("scrape_timeout"), min(dur(g.get("scrape_timeout"), 10), interval))
        if timeout > interval:
            return None, (f"{path}: scrape timeout greater than scrape interval for scrape config with job name \"{job}\"")
        if str(sc.get("scheme", "http")) not in ("http", "https"):
            return None, f"{path}: unknown scheme \"{sc.get('scheme')}\" for job \"{job}\""
        ca = (sc.get("tls_config") or {}).get("ca_file")
        if ca and ca not in world.get("cert_files", {}):
            return None, f"{path}: unable to load specified CA cert {ca}: open {ca}: no such file or directory"
        for key in ("relabel_configs", "metric_relabel_configs"):
            err = check_relabel(sc.get(key), f"{path}: job \"{job}\" {key}")
            if err:
                return None, err
        for stc in sc.get("static_configs") or []:
            if not isinstance(stc, dict) or any(k not in ("targets", "labels") for k in stc):
                return None, f"{path}: invalid static_configs for job \"{job}\""
        for fsd in sc.get("file_sd_configs") or []:
            if not isinstance(fsd, dict) or not fsd.get("files"):
                return None, f"{path}: file_sd_configs for job \"{job}\" needs a non-empty files list"
            err = _unknown(fsd.keys(), {"files", "refresh_interval"}, "file.SDConfig", path)
            if err:
                return None, err
        if sc.get("params") is not None and not (isinstance(sc["params"], dict) and all(isinstance(v, list) for v in sc["params"].values())):
            return None, f"{path}: yaml: unmarshal errors: params for job \"{job}\" must map each name to a list of values"
    for i, rw in enumerate(cfg.get("remote_write") or [], 1):
        if not isinstance(rw, dict) or not rw.get("url"):
            return None, f"{path}: remote_write[{i}]: url is required"
        err = _unknown(rw.keys(), {"url", "name", "basic_auth", "authorization", "bearer_token_file", "tls_config", "write_relabel_configs",
                                   "queue_config", "remote_timeout", "headers", "send_exemplars", "metadata_config"}, "config.RemoteWriteConfig", path)
        if err:
            return None, err
        err = check_relabel(rw.get("write_relabel_configs"), f"{path}: remote_write[{i}] write_relabel_configs")
        if err:
            return None, err
    return cfg, ""


def parse_rule_file(text: str, path: str) -> tuple[list[dict] | None, str]:
    doc, err = load_yaml(text, path)
    if err:
        return None, err
    if not isinstance(doc, dict) or "groups" not in doc:
        return None, f"{path}: groupname: no groups found in the rule file" if isinstance(doc, dict) else f"{path}: invalid rule file"
    out, names = [], set()
    for grp in doc.get("groups") or []:
        gname = grp.get("name")
        if not gname:
            return None, f"{path}: Groupname must not be empty"
        if gname in names:
            return None, f"{path}: groupname: \"{gname}\" is repeated in the same file"
        names.add(gname)
        interval = dur(grp.get("interval"), 0) or None
        for idx, r in enumerate(grp.get("rules") or [], 1):
            where = f"{path}: group \"{gname}\", rule {idx}"
            bad = sorted(k for k in r if k not in RULE_KEYS)
            if bad:
                return None, f"{path}: yaml: unmarshal errors: field {bad[0]} not found in type rulefmt.RuleNode"
            if bool(r.get("record")) == bool(r.get("alert")):
                return None, f"{where}: one of 'record' or 'alert' must be set"
            if not r.get("expr"):
                return None, f"{where}: field 'expr' must be set in rule"
            name = r.get("record") or r.get("alert")
            if r.get("record"):
                if not METRIC_NAME.match(str(name)):
                    return None, f"{where}, \"{name}\": invalid recording rule name: {name}"
                if r.get("for") or r.get("annotations"):
                    return None, f"{where}, \"{name}\": invalid field 'for' / 'annotations' in recording rule"
            for lk in (r.get("labels") or {}):
                if not LABEL_NAME.match(str(lk)):
                    return None, f"{where}, \"{name}\": invalid label name: {lk}"
            try:
                pq.parse(str(r["expr"]))
            except pq.PromQLError as exc:
                return None, f"{where}, \"{name}\": could not parse expression: {str(exc).replace('parse error: ', '')}"
            for ak, av in (r.get("annotations") or {}).items():
                if str(av).count("{{") != str(av).count("}}"):
                    return None, f"{where}, \"{name}\": annotation \"{ak}\": template: unclosed action"
            if r.get("for") is not None and dur(r.get("for"), -1) < 0:
                return None, f"{where}, \"{name}\": invalid duration for 'for'"
            out.append({"file": path, "group": gname, "interval": interval, "kind": "record" if r.get("record") else "alert",
                        "name": str(name), "expr": str(r["expr"]).strip(), "for": r.get("for") or "0s",
                        "labels": {str(k): str(v) for k, v in (r.get("labels") or {}).items()},
                        "annotations": {str(k): str(v) for k, v in (r.get("annotations") or {}).items()}})
    return out, ""


def load_prom(mon: dict) -> tuple[dict | None, str]:
    """promtool-style validation of the on-disk files; returns the would-be running config or an error."""
    files, world = mon["files"], mon["world"]
    cfg, err = parse_prom_config(files.get("/etc/prometheus/prometheus.yml", ""), world, files)
    if err:
        return None, err
    rules: list[dict] = []
    for pattern in cfg.get("rule_files") or []:
        for path in sorted(files):
            if fnmatch.fnmatch(path, str(pattern)) and path != "/etc/prometheus/prometheus.yml":
                got, err = parse_rule_file(files[path], path)
                if err:
                    return None, f"error loading rules, previous rule set restored: {err}"
                rules.extend(got)
    return {"prom": cfg, "rules": rules}, ""


# ── Alertmanager config ─────────────────────────────────────────────────────

AM_TOP = {"global", "route", "receivers", "inhibit_rules", "templates", "mute_time_intervals", "time_intervals"}
_MATCHER = re.compile(r'^\s*([a-zA-Z_][a-zA-Z0-9_.\-]*)\s*(=~|!~|!=|=)\s*(.*?)\s*$')


def parse_matcher(text: str) -> tuple[str, str, str]:
    m = _MATCHER.match(text or "")
    if not m:
        raise ValueError(f"bad matcher format: {text}")
    val = m.group(3)
    if len(val) >= 2 and val[0] == val[-1] == '"':
        val = val[1:-1]
    if m.group(2) in ("=~", "!~"):
        try:
            re.compile(val)
        except re.error as exc:
            raise ValueError(f"bad matcher format: {text}: {exc}")
    return m.group(1), m.group(2), val


def route_matchers(route: dict) -> list[tuple[str, str, str]]:
    out = []
    for s in route.get("matchers") or []:
        out.append(parse_matcher(str(s)))
    for trip in route.get("object_matchers") or []:
        out.append((str(trip[0]), str(trip[1]), str(trip[2])))
    for k, v in (route.get("match") or {}).items():
        out.append((str(k), "=", str(v)))
    for k, v in (route.get("match_re") or {}).items():
        out.append((str(k), "=~", str(v)))
    return out


def _matcher_hit(m: tuple[str, str, str], labels: dict) -> bool:
    k, op, want = m
    got = str(labels.get(k, ""))
    if op == "=":
        return got == want
    if op == "!=":
        return got != want
    hit = re.fullmatch(want, got) is not None
    return hit if op == "=~" else not hit


def _check_route(route: dict, receivers: set, intervals: set, root: bool, where: str = "route") -> str:
    if root:
        if not route.get("receiver"):
            return "root route must specify a default receiver"
        if route.get("matchers") or route.get("match") or route.get("match_re") or route.get("object_matchers"):
            return "root route must not have any matchers"
    try:
        route_matchers(route)
    except ValueError as exc:
        return f"{where}: {exc}"
    rcv = route.get("receiver")
    if rcv and rcv not in receivers:
        return f"undefined receiver \"{rcv}\" used in route"
    for name in (route.get("mute_time_intervals") or []) + (route.get("active_time_intervals") or []):
        if name not in intervals:
            return f"undefined time interval \"{name}\" used in route"
    for sub in route.get("routes") or []:
        err = _check_route(sub, receivers, intervals, False, where + ".routes")
        if err:
            return err
    return ""


def parse_am_config(text: str) -> tuple[dict | None, str]:
    path = "/etc/alertmanager/alertmanager.yml"
    cfg, err = load_yaml(text, path)
    if err:
        return None, err.replace("parsing YAML file", "yaml: unmarshal")
    if not isinstance(cfg, dict):
        return None, "no route provided in config"
    bad = [k for k in cfg if k not in AM_TOP]
    if bad:
        return None, f"yaml: unmarshal errors: field {bad[0]} not found in type config.plain"
    if not cfg.get("route"):
        return None, "no routes provided"
    names, rcvs = set(), cfg.get("receivers") or []
    for r in rcvs:
        if r.get("name") in names:
            return None, f"notification config name \"{r.get('name')}\" is not unique"
        names.add(r.get("name"))
    intervals = {i.get("name") for i in (cfg.get("mute_time_intervals") or []) + (cfg.get("time_intervals") or [])}
    err = validate_intervals((cfg.get("mute_time_intervals") or []) + (cfg.get("time_intervals") or []))
    if err:
        return None, err
    err = _check_route(cfg["route"], names, intervals, True)
    if err:
        return None, err
    for ir in cfg.get("inhibit_rules") or []:
        try:
            for key in ("source_matchers", "target_matchers"):
                for s in ir.get(key) or []:
                    parse_matcher(str(s))
        except ValueError as exc:
            return None, str(exc)
        if not (ir.get("source_matchers") or ir.get("source_match") or ir.get("source_match_re")):
            return None, "inhibit rule must have at least one source matcher"
        if not (ir.get("target_matchers") or ir.get("target_match") or ir.get("target_match_re")):
            return None, "inhibit rule must have at least one target matcher"
    return cfg, ""


def _simple_matchers(ir: dict, side: str) -> list[tuple[str, str, str]]:
    out = [parse_matcher(str(s)) for s in ir.get(f"{side}_matchers") or []]
    out += [(k, "=", str(v)) for k, v in (ir.get(f"{side}_match") or {}).items()]
    out += [(k, "=~", str(v)) for k, v in (ir.get(f"{side}_match_re") or {}).items()]
    return out


_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_HHMM = re.compile(r"^(\d{1,2}):(\d{2})$")


def validate_intervals(defs: Any) -> str:
    """Alertmanager / Grafana time-interval validation: weekday names, HH:MM times with start before end."""
    for d in defs or []:
        if not isinstance(d, dict) or not d.get("name"):
            return "a time interval needs a name"
        for ti in d.get("time_intervals") or []:
            for rng in ti.get("weekdays") or []:
                a, _, b = str(rng).lower().partition(":")
                for x in (a, b):
                    if x and x not in _DAYS:
                        return f"unable to parse weekday \"{x}\" in time interval {d['name']}: use full lower-case names such as saturday:sunday"
            for t in ti.get("times") or []:
                try:
                    (sh, sm), (eh, em) = (tuple(int(g) for g in _HHMM.match(str(t[k])).groups()) for k in ("start_time", "end_time"))
                except (AttributeError, KeyError, TypeError):
                    return f"time interval {d['name']}: times need start_time and end_time as HH:MM"
                if sh * 60 + sm >= eh * 60 + em:
                    return f"time interval {d['name']}: start time {t['start_time']} must be before end time {t['end_time']}"
    return ""


def interval_active(name: str, defs: list[dict], ts: float) -> bool:
    import time as _t
    tm = _t.gmtime(ts)
    wd = tm.tm_wday  # Monday = 0
    mins = tm.tm_hour * 60 + tm.tm_min
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    for d in defs:
        if d.get("name") != name:
            continue
        for ti in d.get("time_intervals") or []:
            ok_day = True
            if ti.get("weekdays"):
                ok_day = False
                for rng in ti["weekdays"]:
                    a, _, b = str(rng).lower().partition(":")
                    lo, hi = days.index(a), days.index(b or a)
                    if (lo <= wd <= hi) if lo <= hi else (wd >= lo or wd <= hi):
                        ok_day = True
            ok_time = True
            if ti.get("times"):
                ok_time = False
                for t in ti["times"]:
                    s_h, s_m = (int(x) for x in str(t["start_time"]).split(":"))
                    e_h, e_m = (int(x) for x in str(t["end_time"]).split(":"))
                    if s_h * 60 + s_m <= mins < e_h * 60 + e_m:
                        ok_time = True
            if ok_day and ok_time:
                return True
    return False


def route_alert(route: dict, labels: dict, intervals: list[dict], ts: float, receivers: set | None = None) -> list[dict]:
    """Alertmanager / Grafana notification-policy routing: first matching child wins unless `continue`; with no
    matching child the parent's receiver is used. Returns [{receiver, path, muted_by, group_by, ...}] for every route reached."""
    out: list[dict] = []

    def walk(node: dict, path: list[str], inherited: str, gby: list | None, rep: str | None = None, wait: str | None = None) -> bool:
        rcv = node.get("receiver") or inherited
        gb = node.get("group_by", gby)
        rep, wait = node.get("repeat_interval", rep), node.get("group_wait", wait)
        matched_child = False
        for i, sub in enumerate(node.get("routes") or []):
            try:
                ms = route_matchers(sub)
            except ValueError:
                continue
            if all(_matcher_hit(m, labels) for m in ms):
                matched_child = True
                walk(sub, path + [str(i)], rcv, gb, rep, wait)
                if not sub.get("continue"):
                    break
        if not matched_child:
            muted = [n for n in (node.get("mute_time_intervals") or []) if interval_active(n, intervals, ts)]
            active = node.get("active_time_intervals")
            if active and not any(interval_active(n, intervals, ts) for n in active):
                muted.append("outside active_time_intervals")
            out.append({"receiver": rcv, "path": ".".join(path) or "root", "muted_by": muted,
                        "missing_receiver": bool(receivers is not None and rcv not in receivers),
                        "group_by": list(gb) if isinstance(gb, list) else [],
                        "repeat_interval": rep, "group_wait": wait})
        return matched_child

    walk(route, [], route.get("receiver") or "", None)
    return out


def notification_groups(alerts: list[dict]) -> list[dict]:
    """The notifications Alertmanager would send: one per (receiver, route, group key). `group_by: ['...']` disables
    grouping (every alert alone); an empty group_by puts every alert of the route in one group."""
    groups: dict[tuple, dict] = {}
    for a in alerts:
        if a.get("state") != "firing":
            continue
        for r in (a.get("delivery") or {}).get("routes") or []:
            if r.get("muted_by"):
                continue
            gb = r.get("group_by") or []
            if gb == ["..."]:
                key = ("alert", a["key"])
            else:
                key = tuple(sorted((k, a["labels"].get(k, "")) for k in gb))
            g = groups.setdefault((r["receiver"], r["path"], key), {"receiver": r["receiver"], "route": r["path"], "key": dict(key) if gb != ["..."] else {},
                                                                    "alerts": [], "repeat_interval": r.get("repeat_interval")})
            g["alerts"].append(a["rule"])
    return list(groups.values())


# ── relabel ────────────────────────────────────────────────────────────────

def _expand(repl: str, m: re.Match) -> str:
    return m.expand(re.sub(r"\$(\d+|\{\w+\})", lambda g: "\\g<" + g.group(1).strip("{}") + ">", repl))


def relabel(labels: dict, configs: list[dict]) -> dict | None:
    labels = dict(labels)
    for rc in configs or []:
        act = str(rc.get("action", "replace")).lower()
        val = str(rc.get("separator", ";")).join(str(labels.get(s, "")) for s in rc.get("source_labels") or [])
        rx = re.compile("^(?:" + str(rc.get("regex", "(.*)")) + ")$")
        if act == "keep":
            if not rx.match(val):
                return None
        elif act == "drop":
            if rx.match(val):
                return None
        elif act == "replace":
            m = rx.match(val)
            if m:
                target = _expand(str(rc["target_label"]), m)
                new = _expand(str(rc.get("replacement", "$1")), m)
                if new == "":
                    labels.pop(target, None)
                else:
                    labels[target] = new
        elif act == "labeldrop":
            labels = {k: v for k, v in labels.items() if not rx.match(k)}
        elif act == "labelkeep":
            labels = {k: v for k, v in labels.items() if rx.match(k)}
        elif act == "labelmap":
            for k, v in list(labels.items()):
                m = rx.match(k)
                if m:
                    labels[_expand(str(rc.get("replacement", "$1")), m)] = v
        elif act in ("lowercase", "uppercase"):
            tgt = rc.get("target_label")
            if tgt:
                labels[tgt] = val.lower() if act == "lowercase" else val.upper()
    return labels


# ── exporters and the series they expose ────────────────────────────────────

def gen_series(L: dict, query: dict | None = None) -> list[dict]:
    kind, p = L.get("kind"), L.get("params") or {}
    query = query or {}
    out: list[dict] = []

    def counter(name, rate, **lab):
        out.append({"labels": {"__name__": name, **lab}, "kind": "counter", "rate": float(rate), "value": round(rate * 259200 + 17, 3)})

    def gauge(name, val, slope=0.0, **lab):
        out.append({"labels": {"__name__": name, **lab}, "kind": "gauge", "value": float(val), "slope": float(slope)})

    if kind == "node":
        busy = float(p.get("cpu_busy", 0.12))
        for cpu in ("0", "1"):
            for mode, rate in (("idle", 1 - busy), ("user", busy * 0.7), ("system", busy * 0.2), ("iowait", busy * 0.1)):
                counter("node_cpu_seconds_total", rate, cpu=cpu, mode=mode)
        gauge("node_memory_MemTotal_bytes", 8.0e9)
        gauge("node_memory_MemAvailable_bytes", 8.0e9 * float(p.get("mem_free", 0.55)))
        for mp in ("/", "/var"):
            gauge("node_filesystem_size_bytes", 5.0e10, mountpoint=mp, fstype="ext4", device="/dev/sda1")
            gauge("node_filesystem_avail_bytes", 5.0e10 * float(p.get("disk_free", 0.62)),
                  slope=float(p.get("disk_slope", 0.0)) if mp == (p.get("slope_mount") or "/var") else 0.0,
                  mountpoint=mp, fstype="ext4", device="/dev/sda1")
        gauge("node_load1", float(p.get("load1", 0.4)))
        gauge("node_load5", float(p.get("load1", 0.4)) * 0.9)
        gauge("node_load15", float(p.get("load1", 0.4)) * 0.8)
        gauge("node_boot_time_seconds", EPOCH0 - 12 * 86400)
        for dev, rx, tx in (("eth0", 1.2e6, 6.0e5), ("lo", 2.0e5, 2.0e5)):
            counter("node_network_receive_bytes_total", rx, device=dev)
            counter("node_network_transmit_bytes_total", tx, device=dev)
        gauge("node_team_info", 1, team=str(p.get("team", "infra")))
    elif kind == "app":
        rps = float(p.get("rps", 40.0))
        err = float(p.get("err_ratio", 0.004))
        counter("http_requests_total", rps * (1 - err - 0.01), method="GET", handler="/api/orders", code="200")
        counter("http_requests_total", rps * 0.01, method="GET", handler="/api/orders", code="404")
        counter("http_requests_total", rps * err, method="GET", handler="/api/orders", code="500")
        frac = p.get("lat_cdf") or [0.02, 0.06, 0.18, 0.38, 0.6, 0.86, 0.95, 0.985, 0.996, 0.999, 1.0]
        for le, f in zip(("0.005", "0.01", "0.025", "0.05", "0.1", "0.25", "0.5", "1", "2.5", "5", "+Inf"), frac):
            counter("http_request_duration_seconds_bucket", rps * f, handler="/api/orders", le=le)
        counter("http_request_duration_seconds_count", rps, handler="/api/orders")
        counter("http_request_duration_seconds_sum", rps * 0.14, handler="/api/orders")
        gauge("process_resident_memory_bytes", 2.4e8)
        gauge("process_start_time_seconds", EPOCH0 - 2 * 86400)
        counter("process_cpu_seconds_total", 0.15)
        gauge("go_goroutines", 64)
        if "slo" in p:
            gauge("slo_availability_ratio", float(p["slo"]))
        for i in range(int(p.get("user_series", 0))):
            counter("http_requests_by_user_total", 0.05, user_id=f"u{i:05d}")
    elif kind == "blackbox":
        module = (query.get("module") or [""])[0]
        target = (query.get("target") or [""])[0]
        info = (L.get("probe_targets") or {}).get(target) or {}
        if module.startswith("http"):
            code = int(info.get("http_status", 0))
            ok = 200 <= code < 300
            gauge("probe_success", 1 if ok else 0)
            gauge("probe_http_status_code", code)
            gauge("probe_duration_seconds", float(info.get("duration", 0.2)) if code else 0.0)
            if target.startswith("https://") and info.get("ssl_days") is not None:
                gauge("probe_ssl_earliest_cert_expiry", EPOCH0 + float(info["ssl_days"]) * 86400)
        else:  # tcp_connect / icmp
            gauge("probe_success", 1 if info.get("tcp", info.get("icmp", False)) else 0)
            gauge("probe_duration_seconds", float(info.get("duration", 0.01)))
    elif kind == "pushgateway":
        for g in p.get("groups") or []:
            lab = {"job": g["job"], **{k: v for k, v in (g.get("labels") or {}).items()}}
            gauge(g["metric"], EPOCH0 - float(g.get("ago_s", 0)) if g.get("is_timestamp") else float(g.get("value", 0)), **lab)
            gauge("push_time_seconds", EPOCH0 - float(g.get("ago_s", 0)), **lab)
    elif kind == "federate":
        matchers = []
        for sel in query.get("match[]") or []:
            try:
                node = pq.parse(sel)
            except pq.PromQLError:
                continue
            if node[0] == "sel":
                matchers.append(node)
        for spec in p.get("series") or []:
            lab = {"__name__": spec["name"], **spec.get("labels", {})}
            if any((n[1] is None or n[1] == lab["__name__"]) and all(_matcher_hit(m, lab) for m in n[2]) for n in matchers):
                if spec.get("kind") == "counter":
                    out.append({"labels": lab, "kind": "counter", "rate": float(spec.get("rate", 0)), "value": 1.0})
                else:
                    out.append({"labels": lab, "kind": "gauge", "value": float(spec.get("value", 0)), "slope": 0.0})
    elif kind == "prom":
        gauge("prometheus_tsdb_head_series", 0)  # patched with the real series count in scrape()
        gauge("prometheus_build_info", 1, version="2.52.0")
        gauge("process_start_time_seconds", EPOCH0 - 3 * 86400)
    elif kind == "alertmanager":
        gauge("alertmanager_build_info", 1, version="0.27.0")
    return out


def probe(addr: str, scheme: str, path: str, tls: dict, mon: dict, timeout: float, query: dict | None = None) -> tuple[bool, str, dict | None, float]:
    """(ok, error, listener, seconds) for one scrape attempt of host:port."""
    world = mon["world"]
    L = world["listeners"].get(addr)
    host = addr.rsplit(":", 1)[0]
    if "://" in addr:  # a full URL left in __address__ (blackbox targets that were never relabeled)
        host = addr.split("://", 1)[0]
    url = f"{scheme}://{addr}{path}"
    if host not in world["hosts"]:
        return False, f"Get \"{url}\": dial tcp: lookup {host} on 127.0.0.11:53: no such host", None, 0.0
    if L is None:
        return False, f"Get \"{url}\": dial tcp {world['hosts'][host]}:{addr.rsplit(':', 1)[-1]}: connect: connection refused", None, 0.0
    if scheme == "https" and L.get("scheme") != "https":
        return False, f"Get \"{url}\": http: server gave HTTP response to HTTPS client", L, 0.01
    if scheme == "http" and L.get("scheme") == "https":
        return False, "server returned HTTP status 400 Bad Request", L, 0.01
    if scheme == "https":
        cn = (L.get("tls") or {}).get("cn", host)
        verify_name = tls.get("server_name") or host
        if not tls.get("insecure_skip_verify"):
            ca_id = world.get("cert_files", {}).get(tls.get("ca_file") or "", "")
            if ca_id != (L.get("tls") or {}).get("ca"):
                return False, f"Get \"{url}\": tls: failed to verify certificate: x509: certificate signed by unknown authority", L, 0.05
            if verify_name != cn:
                return False, f"Get \"{url}\": tls: failed to verify certificate: x509: certificate is valid for {cn}, not {verify_name}", L, 0.05
    if L.get("path", "/metrics") != path:
        return False, "server returned HTTP status 404 Not Found", L, 0.01
    query = query or {}
    if L.get("kind") == "blackbox":
        if not (query.get("target") or [""])[0]:
            return False, "server returned HTTP status 400 Bad Request", L, 0.01
        modules = (L.get("params") or {}).get("modules") or ["http_2xx", "http_post_2xx", "tcp_connect", "icmp"]
        if (query.get("module") or [""])[0] not in modules:
            return False, "server returned HTTP status 400 Bad Request", L, 0.01
    if L.get("kind") == "federate" and not [m for m in query.get("match[]") or [] if m]:
        return False, "server returned HTTP status 400 Bad Request", L, 0.01
    if L.get("response_s", 0.05) > timeout:
        return False, f"Get \"{url}\": context deadline exceeded", L, timeout
    return True, "", L, float(L.get("response_s", 0.05))


def file_sd_groups(mon: dict, sc: dict, diag: list | None) -> list[dict]:
    """Target groups read from the job's file_sd files (JSON or YAML). A file that cannot be read or parsed is skipped,
    as Prometheus does, and the problem is recorded for the Service Discovery view."""
    out = []
    for fsd in sc.get("file_sd_configs") or []:
        patterns = [str(x) for x in fsd.get("files") or []]
        for pattern in patterns:
            hit = [f for f in sorted(mon["files"]) if fnmatch.fnmatch(f, pattern)]
            if not hit and diag is not None:
                diag.append({"job": sc["job_name"], "file": pattern, "error": f"no files match the pattern {pattern}: no targets discovered"})
            for path in hit:
                text = mon["files"][path]
                try:
                    doc = json.loads(text) if path.endswith(".json") else yaml.safe_load(text)
                except (ValueError, yaml.YAMLError) as exc:
                    if diag is not None:
                        diag.append({"job": sc["job_name"], "file": path, "error": f"Error reading file {path}: {str(exc).splitlines()[0][:120]}"})
                    continue
                if doc is None:
                    doc = []
                if not isinstance(doc, list) or not all(isinstance(g, dict) and isinstance(g.get("targets", []), list) for g in doc):
                    if diag is not None:
                        diag.append({"job": sc["job_name"], "file": path, "error": f"Error reading file {path}: expected a list of target groups with targets and labels"})
                    continue
                for g in doc:
                    out.append({"targets": g.get("targets") or [], "labels": g.get("labels") or {}, "__meta_filepath": path})
    return out


def scrape(mon: dict, diag: list | None = None) -> tuple[list[dict], list[dict], list[dict]]:
    """-> (targets, dropped, series store entries) from the RUNNING Prometheus config."""
    cfg = mon["running"]["prom"]
    g = cfg.get("global") or {}
    targets, dropped, store = [], [], []
    for sc in cfg.get("scrape_configs") or []:
        job = sc["job_name"]
        interval = dur(sc.get("scrape_interval"), dur(g.get("scrape_interval"), 60))
        timeout = dur(sc.get("scrape_timeout"), min(dur(g.get("scrape_timeout"), 10), interval))
        scheme = str(sc.get("scheme", "http"))
        path = str(sc.get("metrics_path", "/metrics"))
        for stc in (sc.get("static_configs") or []) + file_sd_groups(mon, sc, diag):
            for addr in stc.get("targets") or []:
                lab0 = {"__address__": str(addr), "job": job, "__scheme__": scheme, "__metrics_path__": path,
                        **({"__meta_filepath": stc["__meta_filepath"]} if stc.get("__meta_filepath") else {}),
                        "__scrape_interval__": str(sc.get("scrape_interval", g.get("scrape_interval", "1m"))),
                        "__scrape_timeout__": str(sc.get("scrape_timeout", g.get("scrape_timeout", "10s"))),
                        **{str(k): str(v) for k, v in (stc.get("labels") or {}).items()}}
                rl = relabel(lab0, sc.get("relabel_configs") or [])
                if rl is None:
                    dropped.append({"job": job, "address": str(addr), "labels": {k: v for k, v in lab0.items() if not k.startswith("__")},
                                    "discovered": dict(lab0)})
                    continue
                a2 = rl.get("__address__", str(addr))
                rl.setdefault("instance", a2)
                public = {k: v for k, v in rl.items() if not k.startswith("__")}
                url = f"{rl.get('__scheme__', scheme)}://{a2}{rl.get('__metrics_path__', path)}"
                query = {str(k): [str(x) for x in v] for k, v in (sc.get("params") or {}).items()}
                for k, v in rl.items():
                    if k.startswith("__param_"):
                        query[k[len("__param_"):]] = [str(v)]
                ok, err, L, secs = probe(a2, rl.get("__scheme__", scheme), rl.get("__metrics_path__", path),
                                         sc.get("tls_config") or {}, mon, timeout, query)
                samples: list[dict] = []
                if ok and L is not None:
                    for s in gen_series(L, query):
                        labels = dict(s["labels"])
                        for k, v in public.items():
                            if k in labels and not sc.get("honor_labels"):
                                labels[f"exported_{k}"] = labels[k]
                            if k not in labels or not sc.get("honor_labels"):
                                labels[k] = v
                        samples.append({**s, "labels": labels, "interval": interval})
                    mrc = sc.get("metric_relabel_configs") or []
                    if mrc:
                        kept = []
                        for s in samples:
                            nl = relabel(s["labels"], mrc)
                            if nl is not None:
                                kept.append({**s, "labels": nl})
                        samples = kept
                    # Prometheus keeps only the first sample of a duplicate label set within one scrape.
                    seen_sets: set = set()
                    uniq = []
                    for s in samples:
                        k = frozenset(s["labels"].items())
                        if k not in seen_sets:
                            seen_sets.add(k)
                            uniq.append(s)
                    samples = uniq
                    lim = int(sc.get("sample_limit") or 0)
                    if lim and len(samples) > lim:
                        ok, err, samples = False, f"sample limit exceeded: {len(samples)} samples scraped, limit {lim}", []
                store.append({"labels": {"__name__": "up", **public}, "kind": "gauge", "value": 1.0 if ok else 0.0, "interval": interval})
                if ok:
                    store.append({"labels": {"__name__": "scrape_samples_scraped", **public}, "kind": "gauge", "value": float(len(samples)), "interval": interval})
                    store.extend(samples)
                targets.append({"job": job, "instance": public.get("instance", a2), "scrape_url": url, "health": "up" if ok else "down",
                                "last_error": err, "scrape_duration_ms": int(secs * 1000), "labels": public,
                                "interval_s": interval, "timeout_s": timeout, "samples": len(samples), "discovered": dict(lab0)})
    scraped = [e for e in store if e["labels"]["__name__"] not in ("up", "scrape_samples_scraped")]
    head = float(len(scraped))
    for e in store:
        if e["labels"]["__name__"] == "prometheus_tsdb_head_series":
            e["value"] = head
    return targets, dropped, store


def make_fetch(store: list[dict]):
    def fetch(name, matchers):
        out = []
        for e in store:
            lab = e["labels"]
            if name is not None and lab.get("__name__") != name:
                continue
            if all(_matcher_hit(m, lab) for m in matchers):
                out.append(e)
        return out
    return fetch


def run_query(mon: dict, store: list[dict], expr: str) -> dict:
    return pq.run(expr, pq.Context(make_fetch(store), mon["clock"]))


def render(text: str, labels: dict, value: float) -> str:
    text = re.sub(r"\{\{\s*\$labels\.(\w+)\s*\}\}", lambda m: str(labels.get(m.group(1), "")), text)
    return re.sub(r"\{\{\s*\$value(?:\s*\|\s*\w+(?:\s+\S+)?)?\s*\}\}", lambda m: f"{value:g}", text)


# ── the full derivation ─────────────────────────────────────────────────────

def _rule_key(rule: dict, labels: dict) -> str:
    h = hashlib.blake2b(json.dumps([rule["name"], rule["expr"], rule["for"], rule["labels"]], sort_keys=True).encode(), digest_size=4).hexdigest()
    return f"{rule['name']}:{h}:{json.dumps(sorted(labels.items()))}"


def derive(mon: dict, commit: bool = True, first_seen_ago: float = 0.0) -> dict:
    """Recompute everything observable from `mon`. With `commit`, alert `since` bookkeeping is written back."""
    now = mon["clock"]
    sd_errors: list[dict] = []
    targets, dropped, store = scrape(mon, sd_errors)
    rules = mon["running"]["rules"]
    recorded, rule_status = [], {}
    fetch_store = list(store)
    for r in rules:
        if r["kind"] != "record":
            continue
        try:
            res = run_query(mon, fetch_store, r["expr"])
            n = 0
            for row in res["result"] if res["resultType"] == "vector" else []:
                val = float(row["value"][1]) if row["value"][1] not in ("NaN",) else float("nan")
                lab = {**{k: v for k, v in row["metric"].items() if k != "__name__"}, **r["labels"], "__name__": r["name"]}
                e = {"labels": lab, "kind": "gauge", "value": val, "interval": r["interval"] or 60}
                recorded.append(e)
                n += 1
            rule_status[(r["file"], r["name"])] = {"health": "ok", "samples": n, "error": ""}
            fetch_store = fetch_store + recorded[-n:] if n else fetch_store
        except pq.PromQLError as exc:
            rule_status[(r["file"], r["name"])] = {"health": "err", "samples": 0, "error": str(exc)}
    full = fetch_store
    alerts: list[dict] = []
    seen = set()
    since_map = mon.setdefault("alerts_since", {}) if commit else dict(mon.get("alerts_since", {}))
    for r in rules:
        if r["kind"] != "alert":
            continue
        try:
            res = run_query(mon, full, r["expr"])
        except pq.PromQLError as exc:
            rule_status[(r["file"], r["name"])] = {"health": "err", "samples": 0, "error": str(exc)}
            continue
        rows = res["result"] if res["resultType"] == "vector" else []
        rule_status[(r["file"], r["name"])] = {"health": "ok", "samples": len(rows), "error": ""}
        for row in rows:
            val = float(row["value"][1]) if row["value"][1] != "NaN" else float("nan")
            labels = {**{k: v for k, v in row["metric"].items() if k != "__name__"}, **r["labels"], "alertname": r["name"]}
            key = _rule_key(r, labels)
            seen.add(key)
            if key not in since_map:
                since_map[key] = now - first_seen_ago
            hold = dur(r["for"], 0)
            state = "firing" if now - since_map[key] >= hold else "pending"
            alerts.append({"key": key, "rule": r["name"], "group": r["group"], "state": state, "labels": labels,
                           "annotations": {k: render(v, labels, val) for k, v in r["annotations"].items()},
                           "value": val, "active_since": since_map[key], "for_s": hold})
    for k in [k for k in since_map if k not in seen]:
        since_map.pop(k)
    deliver(mon, alerts)
    # Prometheus synthesises ALERTS / ALERTS_FOR_STATE series for every pending or firing alert (visible to queries, not to rules).
    full = list(full)
    for a in alerts:
        lab = {**a["labels"], "alertstate": a["state"]}
        full.append({"labels": {"__name__": "ALERTS", **lab}, "kind": "gauge", "value": 1.0, "interval": 60})
        full.append({"labels": {"__name__": "ALERTS_FOR_STATE", **a["labels"]}, "kind": "gauge", "value": float(a["active_since"]), "interval": 60})
    return {"targets": targets, "dropped": dropped, "store": store, "full": full, "alerts": alerts, "rule_status": rule_status,
            "sd_errors": sd_errors, "remote_write": remote_write_status(mon, full), "notification_groups": notification_groups(alerts),
            "head_series": len([e for e in store if e["labels"]["__name__"] not in ("up", "scrape_samples_scraped")])}


def remote_write_status(mon: dict, store: list[dict]) -> list[dict]:
    """What each remote_write block of the RUNNING config does: does the endpoint accept it, and which series are shipped."""
    cfg, world = mon["running"]["prom"], mon["world"]
    eps, secrets = world.get("remote_endpoints", {}), world.get("secret_files", {})
    out = []
    for rw in cfg.get("remote_write") or []:
        url = str(rw.get("url"))
        ep, err = eps.get(url), ""
        m = re.match(r"^(https?)://([^/:]+)(?::(\d+))?(/.*)?$", url)
        if not m:
            err = f"Post \"{url}\": unsupported protocol scheme"
        elif m.group(2) not in world["hosts"]:
            err = f"Post \"{url}\": dial tcp: lookup {m.group(2)} on 127.0.0.11:53: no such host"
        elif ep is None:
            other = [u for u in eps if u.split("://", 1)[1] == url.split("://", 1)[1]]
            if other:
                err = f"Post \"{url}\": http: server gave HTTP response to HTTPS client" if url.startswith("https") else "server returned HTTP status 400 Bad Request"
            elif any(u.startswith(url.split("://", 1)[0] + "://" + m.group(2)) for u in eps):
                err = "server returned HTTP status 404 Not Found"
            else:
                err = f"Post \"{url}\": dial tcp {world['hosts'][m.group(2)]}:{m.group(3) or '80'}: connect: connection refused"
        else:
            ba = rw.get("basic_auth") or {}
            auth = rw.get("authorization") or {}
            cred_file = ba.get("password_file") or rw.get("bearer_token_file") or auth.get("credentials_file")
            if ep.get("auth") == "basic":
                if not ba or str(ba.get("username", "")) != ep.get("user") or not cred_file:
                    err = "server returned HTTP status 401 Unauthorized"
                elif cred_file not in secrets:
                    err = f"unable to read password_file {cred_file}: open {cred_file}: no such file or directory"
                elif secrets[cred_file] != ep.get("secret"):
                    err = "server returned HTTP status 403 Forbidden"
            elif ep.get("auth") == "bearer":
                if not cred_file:
                    err = "server returned HTTP status 401 Unauthorized"
                elif cred_file not in secrets:
                    err = f"unable to read credentials file {cred_file}: no such file or directory"
                elif secrets[cred_file] != ep.get("secret"):
                    err = "server returned HTTP status 403 Forbidden"
        shipped = []
        for e in store:
            if relabel(dict(e["labels"]), rw.get("write_relabel_configs") or []) is not None:
                shipped.append(e["labels"].get("__name__", ""))
        out.append({"url": url, "name": rw.get("name") or url, "ok": not err, "error": err, "series_shipped": len(shipped),
                    "metric_names": sorted(set(shipped))})
    return out


def am_reachable(mon: dict) -> bool:
    cfg = mon["running"]["prom"]
    want = set(mon["world"].get("alertmanagers", []))
    for blk in (cfg.get("alerting") or {}).get("alertmanagers") or []:
        for stc in blk.get("static_configs") or []:
            if want & set(stc.get("targets") or []):
                return True
    return False


def deliver(mon: dict, alerts: list[dict]) -> None:
    """Fill each alert's `delivery`: where it goes, and why it may not reach anyone."""
    am = mon["running_am"]
    sils = mon.get("silences", [])
    now = mon["clock"]
    intervals = (am.get("mute_time_intervals") or []) + (am.get("time_intervals") or [])
    receivers = {r.get("name") for r in am.get("receivers") or []}
    reachable = am_reachable(mon)
    firing = [a for a in alerts if a["state"] == "firing"]
    for a in alerts:
        if a["state"] != "firing":
            a["delivery"] = {"state": "pending", "detail": "still within the rule's for: duration, nothing is sent yet", "receivers": []}
            continue
        if not reachable:
            a["delivery"] = {"state": "not_sent", "detail": "Prometheus has no reachable Alertmanager configured", "receivers": []}
            continue
        hit = [s for s in sils if _silence_active(s, now) and _silence_matches(s, a["labels"])]
        if hit:
            a["delivery"] = {"state": "silenced", "detail": f"silenced by {hit[0]['id']} ({hit[0].get('comment', '')})", "receivers": [],
                             "silence_id": hit[0]["id"]}
            continue
        inhibitor = None
        for ir in am.get("inhibit_rules") or []:
            tm, sm = _simple_matchers(ir, "target"), _simple_matchers(ir, "source")
            if not all(_matcher_hit(m, a["labels"]) for m in tm):
                continue
            for src in firing:
                if src is a or not all(_matcher_hit(m, src["labels"]) for m in sm):
                    continue
                if all(src["labels"].get(e, "") == a["labels"].get(e, "") for e in ir.get("equal") or []):
                    inhibitor = src
                    break
            if inhibitor:
                break
        if inhibitor:
            a["delivery"] = {"state": "inhibited", "detail": f"inhibited by firing alert {inhibitor['labels'].get('alertname')}", "receivers": []}
            continue
        routed = route_alert(am["route"], a["labels"], intervals, now, receivers)
        sent = [r["receiver"] for r in routed if not r["muted_by"]]
        if not sent:
            a["delivery"] = {"state": "muted", "detail": f"muted by time interval {routed[0]['muted_by'][0]}" if routed else "no route", "receivers": []}
        else:
            a["delivery"] = {"state": "notifying", "detail": "notifying " + ", ".join(sent), "receivers": sent, "routes": routed}


def _silence_active(s: dict, now: float) -> bool:
    return s.get("state", "active") == "active" and s["starts_at"] <= now < s["ends_at"]


def _silence_matches(s: dict, labels: dict) -> bool:
    for m in s.get("matchers") or []:
        op = ("=~" if m.get("isRegex") else "=") if m.get("isEqual", True) else ("!~" if m.get("isRegex") else "!=")
        if not _matcher_hit((m["name"], op, str(m["value"])), labels):
            return False
    return bool(s.get("matchers"))


# ── actions on the world ────────────────────────────────────────────────────

ALLOWED_FILES_MAX = 65536


def act(mon: dict, action: str, p: dict) -> dict | None:
    """Prometheus/Alertmanager/clock actions. Returns a result dict, or None when the action is not ours."""
    if action == "mon_file_save":
        path, text = str(p.get("path", "")), p.get("text")
        if path not in mon["files"] or not isinstance(text, str) or len(text) > ALLOWED_FILES_MAX:
            return {"ok": False, "error": "unknown file, or the text is missing or too large"}
        if path in mon.get("readonly", []):
            return {"ok": False, "error": f"{path} is read-only"}
        mon["files"][path] = text
        return {"ok": True, "message": f"Saved {path}. It is not active until the service is reloaded."}
    if action in ("mon_promtool_check", "mon_prom_reload"):
        loaded, err = load_prom(mon)
        if action == "mon_promtool_check":
            return {"ok": True, "valid": not err, "message": err or "SUCCESS: configuration and rule files are valid"}
        if err:
            mon["reload"]["prometheus"] = {"ok": False, "error": err, "at": mon["clock"]}
            return {"ok": True, "applied": False, "message": f"reload failed, the previous configuration keeps running: {err}"}
        mon["running"] = {**mon["running"], **loaded}
        mon["reload"]["prometheus"] = {"ok": True, "error": "", "at": mon["clock"]}
        return {"ok": True, "applied": True, "message": "Prometheus configuration reloaded"}
    if action in ("mon_amtool_check", "mon_am_reload"):
        cfg, err = parse_am_config(mon["files"].get("/etc/alertmanager/alertmanager.yml", ""))
        if action == "mon_amtool_check":
            return {"ok": True, "valid": not err, "message": err or "Checking alertmanager.yml  SUCCESS"}
        if err:
            mon["reload"]["alertmanager"] = {"ok": False, "error": err, "at": mon["clock"]}
            return {"ok": True, "applied": False, "message": f"reload failed, the previous configuration keeps running: {err}"}
        mon["running_am"] = cfg
        mon["reload"]["alertmanager"] = {"ok": True, "error": "", "at": mon["clock"]}
        return {"ok": True, "applied": True, "message": "Alertmanager configuration reloaded"}
    if action == "mon_advance":
        try:
            minutes = int(p.get("minutes", 5))
        except (TypeError, ValueError):
            return {"ok": False, "error": "minutes must be a whole number"}
        if not 1 <= minutes <= 240:
            return {"ok": False, "error": "wait between 1 and 240 minutes"}
        mon["clock"] += minutes * 60
        return {"ok": True, "message": f"Waited {minutes} min. It is now {clock_str(mon['clock'])}."}
    if action == "mon_am_route_test":
        labels = {str(k): str(v) for k, v in (p.get("labels") or {}).items()}
        am = mon["running_am"]
        recv = {r.get("name") for r in am.get("receivers") or []}
        routed = route_alert(am["route"], labels, (am.get("mute_time_intervals") or []) + (am.get("time_intervals") or []), mon["clock"], recv)
        return {"ok": True, "receivers": [r["receiver"] for r in routed], "routes": routed,
                "message": "Matched receiver(s): " + ", ".join(r["receiver"] for r in routed)}
    if action in ("mon_am_create_silence", "create_silence"):
        matchers = p.get("matchers")
        if not matchers and p.get("alertname"):
            matchers = [{"name": "alertname", "value": str(p["alertname"]), "isRegex": False}]
        if not matchers:
            return {"ok": False, "error": "a silence needs at least one matcher"}
        hours = float(p.get("hours") or 2)
        sid = f"sil-{len(mon['silences']) + 1:03d}"
        mon["silences"].append({"id": sid, "matchers": [{"name": str(m["name"]), "value": str(m["value"]), "isRegex": bool(m.get("isRegex"))} for m in matchers],
                                "starts_at": mon["clock"], "ends_at": mon["clock"] + hours * 3600, "created_by": "labuser",
                                "comment": str(p.get("comment") or "lab silence"), "state": "active"})
        return {"ok": True, "message": f"Created silence {sid}"}
    if action in ("mon_am_expire_silence", "expire_silence"):
        sid = str(p.get("id") or p.get("silence_id") or "")
        sil = next((s for s in mon["silences"] if s["id"] == sid), None)
        if not sil:
            return {"ok": False, "error": "Silence not found"}
        sil["state"] = "expired"
        sil["ends_at"] = mon["clock"]
        return {"ok": True, "message": f"Expired {sid}"}
    return None
