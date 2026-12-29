"""The BMC System Event Log behind `ipmitool sel`: built from what really happened to the machine."""
from __future__ import annotations

import calendar
import re
import time

from . import sim_store

_HW_LINE = re.compile(r"Xid|EDAC|Hardware Error|I/O error|Link is Down|thermal|MCE", re.I)


def record(state, sensor: str, event: str) -> None:
    log = state.__dict__.setdefault("sel", {"events": [], "cleared": 0.0})
    log["events"].append({"t": time.time(), "sensor": sensor, "event": event})
    del log["events"][:-200]


def _epoch(iso: str) -> float:
    try:
        return calendar.timegm(time.strptime(str(iso)[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return 0.0


def _stored(session_id: str, engine: str) -> dict:
    try:
        return (sim_store.load(str(session_id), engine) or {}).get("state") or {}
    except KeyError:  # that console was never imported in this process: the lab has none
        return {}


def events(state) -> list[dict]:
    log = state.__dict__.get("sel") or {"events": [], "cleared": 0.0}
    rows = list(log["events"])
    boot = float(getattr(state, "boot_time", 0) or 0)
    if boot and not any(r["sensor"] == "System Boot" and abs(r["t"] - boot) < 5 for r in rows):
        rows.append({"t": boot, "sensor": "System Boot", "event": "Initiated by power up"})
    for line in getattr(state, "dmesg_extra", []) or []:
        if _HW_LINE.search(line):
            rows.append({"t": boot, "sensor": "Critical Interrupt", "event": re.sub(r"^\[[\s\d.]+\]\s*", "", line)[:80]})
    sid = getattr(state, "session_id", "") or ""
    if sid:
        host = str(getattr(state, "hostname", "")).lower().split(".")[0]
        for server in _stored(sid, "datacenter").get("servers") or []:
            if str(server.get("hostname") or "").lower() == host:
                rows += [{"t": _epoch(e.get("time")), "sensor": "Chassis", "event": e.get("message", "")}
                         for e in (server.get("bmc") or {}).get("sel") or []]
        for machine in _stored(sid, "baremetal").get("machines") or []:
            if str(machine.get("hostname") or machine.get("name") or "").lower().split(".")[0] == host:
                rows += [{"t": _epoch(e.get("time")), "sensor": "Management Subsys", "event": e.get("message", "")}
                         for e in machine.get("events") or []]
    return sorted((r for r in rows if r["t"] >= log["cleared"]), key=lambda r: r["t"])


def command(state, args: list[str]) -> tuple[str, int]:
    """`ipmitool sel [list|elist|info|clear]`."""
    verb = args[0] if args else "info"
    if verb in ("list", "elist"):
        rows = events(state)
        if not rows:
            return "SEL has no entries", 0
        return "\n".join(
            f"{n:>4x} | {time.strftime('%m/%d/%Y', time.gmtime(r['t']))} | {time.strftime('%H:%M:%S', time.gmtime(r['t']))} | "
            f"{r['sensor']} | {r['event']} | Asserted" for n, r in enumerate(rows, 1)), 0
    if verb == "info":
        return f"SEL Information\nVersion          : 1.5 (v1.5, v2 compliant)\nEntries          : {len(events(state))}", 0
    if verb == "clear":
        state.__dict__["sel"] = {"events": [], "cleared": time.time()}
        record(state, "Event Logging Disabled", "Log area reset/cleared")
        return "Clearing SEL.  Please allow a few seconds to erase.", 0
    return f'fixitlab: "ipmitool sel {verb}" is not supported in this simulator (use list, elist, info or clear)', 1
