"""Customer-facing consequences of what happens on the floor.

The DCIM twin knows servers, power, cooling and links; a real NOC thinks in services and customers. This derives, from the
live engine state, which service each server carries, whether that service is up, degraded or down, and how much of its
monthly downtime budget the outage has consumed. It is read-only: nothing here changes the world or any lab grade.

A MODEL, not telemetry: the service catalogue is fixed, status is inferred from component health, and time is accelerated
(one real second is one simulated minute) so an outage visibly spends an SLA budget within a lab session.
"""

from __future__ import annotations

import time

SIM_MINUTES_PER_SECOND = 1.0  # 1 real second = 1 simulated minute
MAX_TICK_SECONDS = 20.0       # a closed tab must not book hours of downtime on the next read
MONTH_MINUTES = 30 * 24 * 60

# id, name, customer, SLA %, servers (by hostname), mode: "any" = one healthy server keeps it up, "all" = every server needed
SERVICES = [
    ("storefront", "Storefront web tier", "Acme Retail", 99.95, ("web-prod-01", "web-prod-02"), "any"),
    ("orders-db", "Orders database", "Acme Retail", 99.99, ("db-prod-01",), "all"),
    ("internal-api", "Internal API", "Acme Retail", 99.9, ("app-prod-01",), "all"),
    ("ml-training", "ML training cluster", "Northwind AI", 99.5, ("gpu-node-01",), "all"),
    ("shared-storage", "Shared storage", "Platform team", 99.9, ("storage-01",), "all"),
    ("edge-cache", "Edge cache", "Contoso Media", 99.9, ("edge-cache-01",), "all"),
]

_DOWN_PARTS = ("motherboard", "cpu")
_DEGRADED_PARTS = {"nic": "network card failed", "disk": "disk failed", "fan": "fan failed", "dimm": "memory module failed",
                   "raid": "RAID controller failed", "hba": "HBA failed", "pcie": "PCIe device failed", "gpu": "GPU failed",
                   "power": "power supply failed"}
_THROTTLE_C, _SHUTDOWN_C = 85.0, 95.0


def server_health(srv: dict) -> tuple[str, list[str]]:
    """('up'|'degraded'|'down', reasons) for one server record."""
    if srv.get("power_state") != "on":
        return "down", ["powered off"]
    comps = srv.get("components") or {}
    for part in _DOWN_PARTS:
        if comps.get(part) == "failed":
            return "down", [f"{part} failed"]
    sensors = (srv.get("bmc") or {}).get("sensors") or {}
    hot = max(float(sensors.get("cpu1_c") or 0), float(sensors.get("cpu2_c") or 0))
    if hot >= _SHUTDOWN_C:
        return "down", [f"CPU at {hot:.0f} °C, thermal shutdown"]
    cables = ((srv.get("hardware") or {}).get("cables")) or []
    if any(c.get("port") == "eth0" and c.get("status") in ("unseated", "loose", "damaged") for c in cables):
        return "down", ["no network link (eth0 cable not seated)"]
    reasons = [text for part, text in _DEGRADED_PARTS.items() if comps.get(part) == "failed"]
    if hot >= _THROTTLE_C:
        reasons.append(f"CPU at {hot:.0f} °C, throttling")
    raid = srv.get("raid") or {}
    pds = {d.get("id"): d for d in raid.get("physical_disks") or []}
    for vd in raid.get("virtual_disks") or []:
        # "degraded" alone is also how the drill seed describes a volume still waiting for its spare; it only costs
        # service when a member disk is actually gone or a rebuild is running.
        member_gone = any((pds.get(m) or {}).get("status") in ("failed", "offline", "missing") for m in vd.get("members") or [])
        if vd.get("status") == "rebuilding" or (vd.get("status") == "degraded" and member_gone):
            reasons.append(f"RAID {vd.get('id', 'volume')} {vd['status']}")
        elif vd.get("status") in ("offline", "failed"):
            return "down", [f"RAID {vd.get('id', 'volume')} offline"]
    if "network card failed" in reasons and "nic" in _DEGRADED_PARTS:
        return "down", ["network card failed"]
    return ("degraded", reasons) if reasons else ("up", [])


def evaluate(state: dict) -> list[dict]:
    by_host = {s.get("hostname"): s for s in state.get("servers", [])}
    out = []
    for sid, name, customer, sla, hosts, mode in SERVICES:
        members = []
        for h in hosts:
            srv = by_host.get(h)
            if srv is None:
                if any(a.get("hostname") == h for a in state.get("retired_assets") or []):
                    members.append({"host": h, "status": "down", "why": ["removed from the rack"]})
                continue
            status, why = server_health(srv)
            members.append({"host": h, "status": status, "why": why})
        if not members:
            continue
        ups = [m for m in members if m["status"] == "up"]
        downs = [m for m in members if m["status"] == "down"]
        if mode == "any":
            status = "down" if len(downs) == len(members) else ("up" if len(ups) == len(members) else "degraded")
        else:
            status = "down" if downs else ("degraded" if any(m["status"] == "degraded" for m in members) else "up")
        reasons = [f"{m['host']}: {w}" for m in members for w in m["why"]]
        out.append({"id": sid, "name": name, "customer": customer, "sla_pct": sla, "status": status, "reasons": reasons,
                    "hosts": list(hosts)})
    return out


def tick(state: dict, now: float | None = None) -> None:
    """Book the elapsed (capped, accelerated) time against each service's current status."""
    now = float(now if now is not None else time.time())
    acct = state.setdefault("impact", {"last_ts": now, "sim_minutes": 0.0, "svc": {}})
    dt = max(0.0, min(now - float(acct.get("last_ts") or now), MAX_TICK_SECONDS))
    acct["last_ts"] = now
    sim = dt * SIM_MINUTES_PER_SECOND
    acct["sim_minutes"] = float(acct.get("sim_minutes") or 0.0) + sim
    for svc in evaluate(state):
        row = acct["svc"].setdefault(svc["id"], {"down": 0.0, "degraded": 0.0})
        if svc["status"] == "down":
            row["down"] += sim
        elif svc["status"] == "degraded":
            row["degraded"] += sim


def view(state: dict) -> dict:
    acct = state.get("impact") or {}
    services = evaluate(state)
    for svc in services:
        row = (acct.get("svc") or {}).get(svc["id"], {"down": 0.0, "degraded": 0.0})
        budget = MONTH_MINUTES * (1 - svc["sla_pct"] / 100.0)
        svc["down_minutes"] = round(row["down"], 1)
        svc["degraded_minutes"] = round(row["degraded"], 1)
        svc["budget_minutes"] = round(budget, 1)
        svc["budget_used_pct"] = round(100.0 * row["down"] / budget, 1) if budget else 0.0
        svc["sla_breached"] = row["down"] > budget
    healthy = sum(1 for s in services if s["status"] == "up")
    return {"services": services, "healthy": healthy, "total": len(services),
            "sim_minutes": round(float(acct.get("sim_minutes") or 0.0), 1),
            "note": "Modelled services; time is accelerated (1 s = 1 simulated minute); budget is a 30-day downtime allowance."}
