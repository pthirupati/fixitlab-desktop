"""Power-supply field-work labs on the AI floor. Graded on the DCIM twin's PSU, ticket and power state."""

from __future__ import annotations

from . import datacenter_labs as dl

WEB2, GPU1 = "srv-r01-u14", "srv-r03-u08"
_LIM = ["A model of a server's power path, not real hardware: PSU wattage, inrush and firmware negotiation are not modelled."]


def _ok(cond, bad: str):
    return (True, "") if cond else (False, bad)


def _psu(state: dict, sid: str, pid: str) -> dict:
    return next((p for p in (dl.server(state, sid).get("hardware") or {}).get("psus") or [] if p.get("id") == pid), {})


def _sel(srv: dict, message: str) -> None:
    srv["bmc"].setdefault("sel", []).insert(0, {"time": "2026-10-26T08:00:00Z", "severity": "warning", "message": message})


def _newest(state: dict, prefix: str) -> int:
    """Index of the newest event starting with `prefix` (events are newest first); -1 when there is none."""
    return next((i for i, e in enumerate(state.get("events") or []) if str(e.get("message", "")).startswith(prefix)), -1)


def _closed(state: dict, sid: str):
    sm = dl.server(state, sid).get("service_mode") or {}
    return _ok(not sm.get("cover_open") and not sm.get("rails_extended"), "the chassis is still open or on extended rails")


def _powered(state: dict, sid: str):
    srv = dl.server(state, sid)
    return _ok(srv.get("power_state") == "on" and (srv.get("bmc") or {}).get("power") == "on",
               f"{srv.get('hostname', sid)} is still powered off")


def _others(sid: str):
    return lambda state: dl.all_other_servers_up(state, {sid})


def _psu_fixed(sid: str, pid: str):
    def pred(state: dict):
        return _ok(_psu(state, sid, pid).get("status") == "healthy" and dl.server(state, sid)["components"].get("power") == "healthy",
                   f"{pid} is still failed")
    return pred


# ── 1. redundancy lost on a running server ──────────────────────────────────

def _redundancy_setup(state: dict) -> None:
    srv = dl.server(state, WEB2)
    _psu(state, WEB2, "PSU2")["status"] = "failed"
    srv["components"]["power"] = "failed"
    _sel(srv, "Power Supply 2 failure detected: redundancy lost")


def _never_down(state: dict):
    marks = (f"BMC off issued for {WEB2}", f"BMC reset issued for {WEB2}", f"BMC cycle issued for {WEB2}",
             f"Power cycled {WEB2}", f"Service mode disconnect_power on {WEB2}")
    if any(str(e.get("message", "")).startswith(marks) for e in state.get("events") or []):
        return False, "web-prod-02 was powered down or cycled; a redundant supply is swapped with the server running"
    return _powered(state, WEB2)


def _redundancy_proof(state: dict):
    if not _psu_fixed(WEB2, "PSU2")(state)[0]:
        return False, "replace PSU2 first"
    swap = _newest(state, f"Service mode hotswap_psu on {WEB2}")
    diag = next((i for i, e in enumerate(state.get("events") or [])
                 if str(e.get("message", "")).startswith("Diagnostics ") and str(e.get("message", "")).endswith(WEB2)), -1)
    return _ok(0 <= diag < swap, "run a BMC diagnostic after the swap to document that the server is healthy")


dl.register(
    "academy-ai-infra-009-backup-chassis",
    title="Chassis: Restore Power Redundancy on web-prod-02 Without an Outage",
    ticket=("web-prod-02 (R01-U14) is serving traffic on one power supply: PSU2 failed. Hot-swap PSU2 without powering the "
            "server down, run a BMC diagnostic as proof for the change record, and open a vendor case (component power) so the "
            "failed unit can be returned."),
    setup=_redundancy_setup,
    tasks=[
        ("swap", "PSU2 is replaced and both supplies are healthy", "Service view: hot-swap PSU2.", _psu_fixed(WEB2, "PSU2")),
        ("proof", "A BMC diagnostic was run after the swap", "BMC tab (root / calvin): run diagnostics.", _redundancy_proof),
        ("case", "A vendor case is open for the failed unit", "Open a vendor ticket (power).",
         lambda s: _ok(_ticket(s), "no vendor case for the power component of web-prod-02 exists")),
    ],
    constraints=[_never_down, _others(WEB2)],
    limitations=_LIM,
)


# ── 2. RMA: ticket before part ──────────────────────────────────────────────

def _rma_setup(state: dict) -> None:
    srv = dl.server(state, WEB2)
    _psu(state, WEB2, "PSU1")["status"] = "failed"
    srv["components"]["power"] = "failed"
    srv["power_state"] = srv["bmc"]["power"] = "off"
    _sel(srv, "Power Supply 1 failure detected: system powered down")
    state["tickets"] = []


def _ticket(state: dict) -> dict:
    return next((t for t in state.get("tickets") or [] if t.get("asset_id") == WEB2 and t.get("component") == "power"), {})


def _rma_open(state: dict):
    return _ok(_ticket(state), "no vendor case for the power component of web-prod-02 exists")


def _rma_authorised(state: dict):
    return _ok(_ticket(state).get("status") == "parts_shipped", "the vendor has not authorised and shipped the part")


def _rma_replaced(state: dict):
    if not _rma_authorised(state)[0]:
        return False, "get the part authorised first"
    if not _psu_fixed(WEB2, "PSU1")(state)[0]:
        return False, "PSU1 is still failed"
    shipped = _newest(state, f"Ticket {_ticket(state).get('id')}: FRU authorized")
    fitted = max(_newest(state, f"Replaced PSU PSU1 in {WEB2}"), _newest(state, f"Replaced power in {WEB2}"),
                 _newest(state, f"Service mode hotswap_psu on {WEB2}"))
    return _ok(0 <= fitted < shipped, "PSU1 was fitted before the vendor shipped a part: no part may be used without an RMA")


dl.register(
    "ai-infra-dcops-badge-dock-rma",
    title="DCOps: RMA a Failed Power Supply on web-prod-02",
    ticket=("web-prod-02 (R01-U14) is down with a failed PSU1. Policy: open the vendor case first, wait for the part to be "
            "authorised and shipped, then fit it and power the server on."),
    setup=_rma_setup,
    tasks=[
        ("case", "A vendor case for the power fault is open", "Select web-prod-02 and open a vendor ticket (power).", _rma_open),
        ("part", "The replacement part is authorised and shipped", "Advance the ticket.", _rma_authorised),
        ("fit", "PSU1 is replaced with the RMA part", "Hot-swap PSU1.", _rma_replaced),
        ("power", "web-prod-02 is powered on", "BMC: power on.", lambda s: _powered(s, WEB2) if _rma_replaced(s)[0]
         else (False, "fit the authorised part first")),
    ],
    constraints=[_others(WEB2)],
    limitations=_LIM,
)


# ── 3. a tray swap left the node half-assembled ─────────────────────────────

def _tray_setup(state: dict) -> None:
    srv = dl.server(state, GPU1)
    _psu(state, GPU1, "PSU2")["status"] = "failed"
    srv["components"]["power"] = "failed"
    srv["power_state"] = srv["bmc"]["power"] = "off"
    srv["service_mode"] = {"rails_extended": True, "cover_open": True, "power_cables_disconnected": True}
    srv.setdefault("motherboard", {})["cover_open"] = True
    _sel(srv, "Power Supply 2 failure detected")
    _sel(srv, "Chassis intrusion: cover removed for GPU tray swap")


def _tray_cables(state: dict):
    sm = dl.server(state, GPU1).get("service_mode") or {}
    return _ok(not sm.get("power_cables_disconnected"), "the power cables are still disconnected")


dl.register(
    "ai-infra-sxm-tray-donor-swap",
    title="DCOps: Finish a GPU Tray Donor Swap on gpu-node-01",
    ticket=("A technician moved a donor GPU tray into gpu-node-01 (R03-U08) and was called away: PSU2 is failed, the cables are "
            "out, the cover is off and the rails are extended. Replace PSU2, reconnect power, close the chassis, retract the "
            "rails and power the node on."),
    setup=_tray_setup,
    tasks=[
        ("psu", "PSU2 is replaced", "Service view: hot-swap PSU2.", _psu_fixed(GPU1, "PSU2")),
        ("cables", "Power cables are reconnected", "Service mode: reconnect power.", _tray_cables),
        ("close", "Cover closed and rails retracted", "Service mode: close cover, retract rails.", lambda s: _closed(s, GPU1)),
        ("power", "gpu-node-01 is powered on", "BMC: power on.",
         lambda s: _powered(s, GPU1) if _closed(s, GPU1)[0] and _tray_cables(s)[0] else (False, "reassemble the node first")),
    ],
    constraints=[_others(GPU1)],
    limitations=_LIM,
)
