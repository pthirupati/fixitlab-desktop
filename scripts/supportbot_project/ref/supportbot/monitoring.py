"""Service metrics, alerts and incidents for the assistant."""
import math

from supportbot import config

RULES = (("HighErrorRate", "sev1", "error_rate", 0.05), ("HighLatency", "sev2", "p95_ms", 2000),
         ("HighRefusalRate", "sev3", "refusal_rate", 0.4))


def percentile(values, p):
    """Nearest-rank percentile; None when there are no values."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(1, math.ceil(p * len(ordered) / 100)) - 1]


def summarize(events):
    """Events: {'ts', 'latency_ms', 'status', 'answer'}."""
    total = len(events)
    answered = [e for e in events if e["status"] == 200]
    return {"requests": total,
            "error_rate": sum(1 for e in events if e["status"] >= 500) / total if total else 0.0,
            "refusal_rate": sum(1 for e in answered if e["answer"] == config.NOT_FOUND) / len(answered) if answered else 0.0,
            "p95_ms": percentile([e["latency_ms"] for e in events], 95)}


def evaluate_alerts(events, now, window_s=300, min_requests=20):
    """Alerts over the last `window_s` seconds; too little traffic fires nothing."""
    recent = [e for e in events if now - window_s < e["ts"] <= now]
    if len(recent) < min_requests:
        return []
    stats = summarize(recent)
    return [{"name": name, "severity": severity, "value": stats[metric], "threshold": limit}
            for name, severity, metric, limit in RULES if stats[metric] > limit]


def open_incidents(alerts, incidents):
    """New incidents for alerts that do not already have an open one."""
    busy = {i["alert"] for i in incidents if i.get("state") != "resolved"}
    new = []
    for alert in alerts:
        if alert["name"] not in busy:
            busy.add(alert["name"])
            number = f"INC{len(incidents) + len(new) + 1:04d}"
            new.append({"number": number, "alert": alert["name"], "severity": alert["severity"], "state": "open"})
    return new
