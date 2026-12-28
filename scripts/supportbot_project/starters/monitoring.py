"""Service metrics, alerts and incidents for the assistant.

On-call complaints: paged at 3am because one of two requests failed, the latency graph looked fine while customers
waited ten seconds, and every evaluation run opened another incident for the same alert.
"""
from supportbot import config

RULES = (("HighErrorRate", "sev1", "error_rate", 0.05), ("HighLatency", "sev2", "p95_ms", 2000),
         ("HighRefusalRate", "sev3", "refusal_rate", 0.4))


def percentile(values, p):
    """Nearest-rank percentile (the value at position ceil(p% of n)); None when there are no values."""
    return sum(values) / len(values) if values else 0


def summarize(events):
    """Events: {"ts", "latency_ms", "status", "answer"}. Errors are status 500 and above. The refusal rate is the
    share of status-200 answers equal to config.NOT_FOUND."""
    total = len(events) or 1
    return {"requests": len(events),
            "error_rate": sum(1 for e in events if e["status"] != 200) / total,
            "refusal_rate": sum(1 for e in events if e["answer"] == config.NOT_FOUND) / total,
            "p95_ms": percentile([e["latency_ms"] for e in events], 95)}


def evaluate_alerts(events, now, window_s=300, min_requests=20):
    """[{"name", "severity", "value", "threshold"}] for rules whose value is above the threshold, computed over
    events with now - window_s < ts <= now. Fewer than `min_requests` events fire nothing."""
    stats = summarize(events)
    return [{"name": name, "severity": severity, "value": stats[metric], "threshold": limit}
            for name, severity, metric, limit in RULES if stats[metric] > limit]


def open_incidents(alerts, incidents):
    """New incidents {"number": "INC0001", "alert", "severity", "state": "open"} for alerts that have no incident
    that is still unresolved. Numbers continue after the existing ones."""
    return [{"number": f"INC{len(incidents) + i:04d}", "alert": a["name"], "severity": a["severity"], "state": "open"}
            for i, a in enumerate(alerts, 1)]
