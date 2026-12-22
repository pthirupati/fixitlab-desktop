"""Read-only views of the observability world for the Prometheus pages (Configuration, Rules, Alerts, TSDB status, Service
Discovery, Runtime). Everything here is DERIVED from the same world the grader reads; there is no sample data."""

from __future__ import annotations

import yaml

from . import monitoring_world as W


def config_yaml(mon: dict) -> str:
    cfg = dict(mon["running"]["prom"])
    ordered = {k: cfg[k] for k in ("global", "alerting", "rule_files", "scrape_configs", "remote_write", "remote_read") if k in cfg and cfg[k] not in (None, [], {})}
    for k, v in cfg.items():
        ordered.setdefault(k, v)
    return yaml.safe_dump(ordered, sort_keys=False, default_flow_style=False, width=110)


def tsdb(d: dict) -> dict:
    series = [e for e in d["store"] if e["labels"]["__name__"] not in ("up", "scrape_samples_scraped")]
    by_name: dict[str, int] = {}
    values: dict[str, set] = {}
    pairs: set = set()
    for e in series:
        name = e["labels"]["__name__"]
        by_name[name] = by_name.get(name, 0) + 1
        for k, v in e["labels"].items():
            values.setdefault(k, set()).add(v)
            pairs.add((k, v))
    top_names = sorted(by_name.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
    top_labels = sorted(((k, len(v)) for k, v in values.items()), key=lambda kv: (-kv[1], kv[0]))[:10]
    return {"head_series": len(series), "label_pairs": len(pairs), "series_by_metric": top_names, "label_value_counts": top_labels}


def rule_groups(mon: dict, d: dict) -> list[dict]:
    status = d["rule_status"]
    groups: dict[tuple, dict] = {}
    for r in mon["running"]["rules"]:
        g = groups.setdefault((r["file"], r["group"]), {"file": r["file"], "name": r["group"], "interval": f"{int(r['interval'] or W.dur(mon['running']['prom'].get('global', {}).get('evaluation_interval'), 60))}s", "rules": []})
        st = status.get((r["file"], r["name"]), {"health": "ok", "samples": 0, "error": ""})
        rows = [a for a in d["alerts"] if a["rule"] == r["name"]] if r["kind"] == "alert" else []
        state = "inactive"
        if any(a["state"] == "firing" for a in rows):
            state = "firing"
        elif rows:
            state = "pending"
        g["rules"].append({
            "name": r["name"], "kind": r["kind"], "expr": r["expr"], "for": r["for"], "labels": r["labels"], "annotations": r["annotations"],
            "health": st["health"], "error": st["error"], "samples": st["samples"], "state": state,
            "alerts": [{"labels": a["labels"], "annotations": a["annotations"], "state": a["state"], "value": a["value"],
                        "active_since": W.iso(a["active_since"]), "delivery": a["delivery"]} for a in rows]})
    return list(groups.values())


def service_discovery(d: dict) -> list[dict]:
    jobs: dict[str, dict] = {}
    for t in d["targets"]:
        j = jobs.setdefault(t["job"], {"job": t["job"], "targets": [], "dropped": 0})
        j["targets"].append({"discovered": t.get("discovered", {}), "target_labels": t["labels"], "state": "active", "health": t["health"]})
    for x in d["dropped"]:
        j = jobs.setdefault(x["job"], {"job": x["job"], "targets": [], "dropped": 0})
        j["dropped"] += 1
        j["targets"].append({"discovered": x.get("discovered", {}), "target_labels": {}, "state": "dropped", "health": "dropped"})
    for e in d["sd_errors"]:
        j = jobs.setdefault(e["job"], {"job": e["job"], "targets": [], "dropped": 0})
        j.setdefault("errors", []).append(e["error"])
    return list(jobs.values())


def runtime(mon: dict, d: dict) -> dict:
    rel = mon["reload"]["prometheus"]
    return {"version": "2.52.0", "start_time": W.iso(W.EPOCH0 - 3 * 86400), "last_reload_ok": bool(rel.get("ok")),
            "last_reload_error": rel.get("error", ""), "last_reload_at": W.iso(rel["at"]) if rel.get("at") else W.iso(W.EPOCH0 - 3 * 86400),
            "storage_retention": "15d", "head_series": tsdb(d)["head_series"]}
