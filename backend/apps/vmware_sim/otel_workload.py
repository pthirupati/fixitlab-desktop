"""Deterministic synthetic telemetry for the OpenTelemetry labs (no randomness, same on every run).

A "world" (plain dict, see DEFAULT_WORLD) describes a small shop: frontend -> checkout -> payment / inventory (and optionally
checkout -> notifier over a queue). `requests(world)` yields the TRUTH of what the applications do: which spans exist, their
timing, status and attributes. What actually REACHES the backend depends on the SDK settings, the network and the Collector
pipeline (otel_sim.py); the truth is what the lab grades them against.
"""

from __future__ import annotations

import copy
import hashlib
from typing import Any

DEFAULT_WORLD: dict[str, Any] = {
    "n_requests": 60, "interval_ms": 500, "health_checks": 20, "health_interval_ms": 1500,
    "services": {
        "frontend": {"lang": "nodejs", "proc": "node", "route": "/checkout"},
        "checkout": {"lang": "python", "proc": "python3", "route": "/api/checkout"},
        "payment": {"lang": "java", "proc": "java", "route": "/charge"},
        "inventory": {"lang": "go", "proc": "inventory", "route": "/stock"},
    },
    "error_every": 10, "error_offset": 7, "slow_every": 12, "slow_offset": 5, "slow_ms": 1800,
    "async_delay_ms": 0, "async_error_every": 0,
    "baggage": {"tenant.id": "acme"}, "baggage_consumer": "payment",
    "metric_high_card": False, "custom_histogram": False,
    "backends": {}, "scrape_targets": {}, "collector_env": {}, "collector_limit_mib": 512, "files_present": [],
    "spike": None, "readiness_probe": False, "observe_after_ms": 120000,
}

DEFAULT_BOUNDS = [0, 5, 10, 25, 50, 75, 100, 250, 500, 750, 1000, 2500, 5000, 7500, 10000]   # OTel spec default, no unit awareness


def make_world(**over) -> dict:
    w = copy.deepcopy(DEFAULT_WORLD)
    for k, v in over.items():
        if k == "services" and isinstance(v, dict):
            w["services"] = v
        else:
            w[k] = v
    return w


def h(*parts) -> str:
    return hashlib.blake2b("|".join(map(str, parts)).encode(), digest_size=16).hexdigest()


def hfrac(*parts) -> float:
    return int(hashlib.blake2b("|".join(map(str, parts)).encode(), digest_size=8).hexdigest(), 16) / 2 ** 64


def is_error(w: dict, i: int) -> bool:
    return bool(w["error_every"]) and i % w["error_every"] == w["error_offset"] % w["error_every"]


def is_slow(w: dict, i: int) -> bool:
    return bool(w["slow_every"]) and i % w["slow_every"] == w["slow_offset"] % w["slow_every"]


def is_async_error(w: dict, i: int) -> bool:
    return bool(w.get("async_error_every")) and i % w["async_error_every"] == 3


def requests(w: dict) -> list[dict]:
    """Truth for every user request: spans in start order with parent links and per-hop caller info."""
    out = []
    svc = w["services"]
    has_notifier = "notifier" in svc
    for i in range(w["n_requests"]):
        s = i * w["interval_ms"]
        err, slow = is_error(w, i), is_slow(w, i)
        pay = w["slow_ms"] if slow else 40
        inv = 25
        chk = 30 + pay + inv + 18
        fro = 20 + chk + 16
        tid = h("trace", i)
        spans = []

        def sp(key, service, kind, name, start, dur, status=0, route=None, parent=None, caller=None, **extra):
            spans.append({"key": key, "service": service, "kind": kind, "name": name, "start": s + start, "dur": dur,
                          "status": status, "route": route, "parent": parent, "caller": caller, "req": i, "trace": tid,
                          "http_status": 500 if status == 2 else 200, **extra})

        sp("fe.server", "frontend", 2, "GET /checkout", 0, fro, 2 if err else 0, "/checkout",
           user=f"user{i}@example.com", user_id=f"u-{i:04d}")
        sp("fe.client", "frontend", 3, "POST", 5, fro - 10, 2 if err else 0, None, parent="fe.server", peer="checkout", url="http://checkout:8080/api/checkout")
        sp("ck.server", "checkout", 2, "POST /api/checkout", 8, chk, 2 if err else 0, "/api/checkout", parent="fe.client", caller="frontend")
        sp("ck.client_pay", "checkout", 3, "POST", 12, pay + 4, 2 if err else 0, None, parent="ck.server", peer="payment", url="http://payment:8080/charge")
        sp("pay.server", "payment", 2, "POST /charge", 14, pay, 2 if err else 0, "/charge", parent="ck.client_pay", caller="checkout")
        sp("ck.client_inv", "checkout", 3, "GET", 12 + pay + 6, inv + 4, 0, None, parent="ck.server", peer="inventory", url="http://inventory:8080/stock")
        sp("inv.server", "inventory", 2, "GET /stock", 12 + pay + 8, inv, 0, "/stock", parent="ck.client_inv", caller="checkout")
        if has_notifier:
            aerr = is_async_error(w, i)
            sp("ck.producer", "checkout", 4, "orders publish", 12 + pay + inv + 12, 4, 0, None, parent="ck.server")
            sp("nt.consumer", "notifier", 5, "orders process", 12 + pay + inv + 16 + w["async_delay_ms"], 30, 2 if aerr else 0, None,
               parent="ck.producer", caller="checkout", async_hop=True)
        out.append({"i": i, "trace": tid, "start": s, "error": err, "slow": slow, "spans": spans,
                    "n_spans": len(spans), "duration_ms": fro})
    return out


def health_checks(w: dict) -> list[dict]:
    out = []
    for j in range(w.get("health_checks", 0)):
        t = j * w.get("health_interval_ms", 1500) + 100
        out.append({"i": -1 - j, "trace": h("health", j), "start": t, "spans": [
            {"key": "fe.health", "service": "frontend", "kind": 2, "name": "GET /healthz", "start": t, "dur": 2, "status": 0,
             "route": "/healthz", "parent": None, "caller": None, "req": -1 - j, "trace": h("health", j), "http_status": 200,
             "health": True}], "n_spans": 1})
    return out


def duration_s(req: dict) -> float:
    return req["duration_ms"] / 1000.0


def true_order_duration_s(w: dict, i: int) -> float:
    """Custom `checkout.order.duration` measurement (seconds): fast, tens of milliseconds, a few slow ones."""
    base = 0.035 + 0.004 * (i % 7)
    return base + (1.1 if is_slow(w, i) else 0.0)
