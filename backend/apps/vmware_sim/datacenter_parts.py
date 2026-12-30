"""CPUs, GPUs and cables as real parts on the data center floor: each one has a serial number, can fail, can only be
replaced by a part that fits, and a wrong or half-finished job shows at the next power on.

Inventory lives in ``srv["hardware"]`` (``cpus``, ``gpus``, ``cables``), the spare shelf in ``state["spares"]`` and what
was taken out in ``state["part_returns"]``. The class flags in ``srv["components"]`` are derived from the parts.
"""

from __future__ import annotations

import hashlib

from apps.vmware_sim import datacenter_units as units

# CPU model -> (socket, cores, threads, TDP in watts)
CPU_PARTS = {
    "Xeon Gold 6338": ("LGA4189", 32, 64, 205),
    "Xeon Gold 6430": ("LGA4677", 32, 64, 270),
    "Xeon Gold 6548Y+": ("LGA4677", 32, 64, 250),
    "EPYC 7543": ("SP3", 32, 64, 225),
    "EPYC 9654": ("SP5", 96, 192, 360),
}

# The cable runs of a rack server: port -> (cable type, connector, length of the run in metres).
PORT_RUNS = {"eth0": ("DAC", "SFP28", 2), "eth1": ("Fiber-LC", "LC", 7), "fc0": ("Fiber-LC", "LC", 12)}
MAX_LENGTH = {"DAC": 3, "Fiber-LC": 2000, "Fiber-SC": 2000}

SPARE_SHELF = (
    {"id": "SP-CPU-01", "kind": "cpu", "model": "Xeon Gold 6430"},
    {"id": "SP-CPU-02", "kind": "cpu", "model": "EPYC 7543"},
    {"id": "SP-CPU-03", "kind": "cpu", "model": "Xeon Gold 6338"},
    {"id": "SP-GPU-01", "kind": "gpu", "model": "NVIDIA A40"},
    {"id": "SP-GPU-02", "kind": "gpu", "model": "NVIDIA H100 80GB"},
    {"id": "SP-CBL-01", "kind": "cable", "type": "DAC", "connector": "SFP28", "length_m": 1},
    {"id": "SP-CBL-02", "kind": "cable", "type": "DAC", "connector": "SFP28", "length_m": 3},
    {"id": "SP-CBL-03", "kind": "cable", "type": "Fiber-SC", "connector": "SC", "length_m": 10},
    {"id": "SP-CBL-04", "kind": "cable", "type": "Fiber-LC", "connector": "LC", "length_m": 3},
    {"id": "SP-CBL-05", "kind": "cable", "type": "Fiber-LC", "connector": "LC", "length_m": 10},
)

ACTIONS = ("part_inventory", "part_remove", "part_fit")


def serial(*seed) -> str:
    return "SN" + hashlib.blake2b("|".join(str(s) for s in seed).encode(), digest_size=5).hexdigest().upper()


def cpu_name(model: str) -> str:
    return str(model or "").replace("Intel ", "").replace("AMD ", "")


def spares(state: dict) -> list[dict]:
    if "spares" not in state:
        state["spares"] = [dict(p, serial=serial("spare", p["id"])) for p in SPARE_SHELF]
    return state["spares"]


def socket_of(srv: dict) -> str:
    sockets = (srv.get("motherboard") or {}).get("cpu_sockets") or []
    return (sockets[0] or {}).get("type", "") if sockets else ""


def ensure_parts(srv: dict) -> dict:
    """Give every CPU, GPU and cable of a server its identity. Idempotent, and older sessions get it on first use."""
    hw = units.ensure_units(srv)
    for i, cpu in enumerate(hw.get("cpus") or []):
        cpu.setdefault("id", f"CPU{i + 1}")
        cpu.setdefault("serial", serial(srv["id"], cpu["id"]))
        cpu.setdefault("status", "healthy")
        cpu.setdefault("present", True)
    for gpu in hw.get("gpus") or []:
        gpu.setdefault("serial", serial(srv["id"], gpu["id"]))
        gpu.setdefault("present", True)
    for cable in hw.get("cables") or []:
        ctype, connector, run = PORT_RUNS.get(cable.get("port"), ("Fiber-LC", "LC", 7))
        cable.setdefault("serial", serial(srv["id"], cable["id"]))
        cable.setdefault("connector", connector)
        cable.setdefault("length_m", 3 if ctype == "DAC" else run + 3)
        cable.setdefault("run_m", run)
        cable.setdefault("present", True)
    return hw


def attribute(srv: dict) -> None:
    """A class fault planted without naming a part belongs to the first one. Done before work starts, never in between."""
    hw = ensure_parts(srv)
    for comp, key in (("cpu", "cpus"), ("gpu", "gpus")):
        parts = hw.get(key) or []
        if parts and (srv.get("components") or {}).get(comp) == "failed" and all(p["status"] == "healthy" for p in parts):
            parts[0]["status"] = "failed"


def find(srv: dict, part_id: str) -> tuple[str, dict | None]:
    hw = ensure_parts(srv)
    want = str(part_id).strip().upper()
    for kind, key in (("cpu", "cpus"), ("gpu", "gpus"), ("cable", "cables")):
        for part in hw.get(key) or []:
            if str(part.get("id", "")).upper() == want:
                return kind, part
    return "", None


def sync(srv: dict, kind: str) -> None:
    """Derive the health of the class that was worked on from its parts; other classes are left alone."""
    hw = srv["hardware"]
    if kind in ("cpu", "gpu"):
        comp, key = kind, kind + "s"
        bad = any(not p.get("present", True) or p.get("status") != "healthy" for p in hw.get(key) or [])
        srv["components"][comp] = "failed" if bad else "healthy"
    else:
        cables_ok = all(c.get("status") == "seated" for c in hw.get("cables") or [])
        nics_ok = all(n.get("status") != "failed" for n in hw.get("nics") or [])
        srv["components"]["nic"] = "healthy" if cables_ok and nics_ok else "failed"
    if kind != "cpu":
        return
    mb = srv.get("motherboard") or {}
    for socket, cpu in zip(mb.get("cpu_sockets") or [], hw.get("cpus") or []):
        socket["populated"] = cpu.get("present", True)
        socket["status"] = "empty" if not cpu.get("present", True) else cpu.get("status", "healthy")


def inventory(srv: dict) -> list[dict]:
    hw = ensure_parts(srv)
    rows = []
    for kind, key in (("cpu", "cpus"), ("gpu", "gpus"), ("cable", "cables")):
        for part in hw.get(key) or []:
            row = {"id": part["id"], "kind": kind, "present": part.get("present", True),
                   "serial": part.get("serial"), "status": part.get("status")}
            if kind == "cable":
                row.update(type=part.get("type"), connector=part["connector"], length_m=part["length_m"],
                           run_m=part["run_m"], port=part.get("port"))
            else:
                row["model"] = part.get("model")
                if kind == "cpu":
                    row["socket"] = socket_of(srv)
            if not row["present"]:
                row.update(serial=None, status="empty")
            rows.append(row)
    return rows


def _err(message: str) -> dict:
    return {"ok": False, "error": message}


def _service_ready(srv: dict, what: str) -> str:
    if srv.get("power_state") != "off":
        return f"{what} is not hot-swappable: power {srv.get('hostname', srv['id'])} off first"
    sm = srv.get("service_mode") or {}
    if not (sm.get("cover_open") or (srv.get("motherboard") or {}).get("cover_open")):
        return "open the chassis cover first (Service tab)"
    return ""


def remove(state: dict, srv: dict, part_id: str) -> dict:
    kind, part = find(srv, part_id)
    if part is None:
        return _err(f"No part {part_id} in {srv['id']}")
    if not part.get("present", True):
        return _err(f"{part['id']} is already empty")
    if kind != "cable":
        why = _service_ready(srv, "A CPU" if kind == "cpu" else "A GPU")
        if why:
            return _err(why)
    if kind == "cpu" and part["id"] not in (srv.get("service_mode") or {}).get("heatsink_removed", []):
        return _err(f"remove the heatsink from {part['id']} first")
    state.setdefault("part_returns", []).append({"from": srv["id"], "slot": part["id"], "kind": kind,
                                                 "serial": part.get("serial"), "status": part.get("status")})
    part["present"] = False
    if kind == "cable":
        part["status"] = "unseated"
    else:
        part["status"] = "failed"  # an empty socket or slot is not a healthy one
    sync(srv, kind)
    return {"ok": True, "message": f"{part['id']} removed (serial {part.get('serial')})"}


def fit_problem(srv: dict, kind: str, part: dict, spare: dict) -> str:
    """Why this spare cannot go where ``part`` was, or ""."""
    if spare["kind"] != kind:
        return f"{spare['id']} is a {spare['kind']}, not a {kind}"
    if kind == "cpu":
        socket = CPU_PARTS.get(spare["model"], ("",))[0]
        if socket != socket_of(srv):
            return f"{spare['model']} is a {socket} processor: this board has {socket_of(srv)} sockets"
        fitted = [c for c in srv["hardware"]["cpus"] if c.get("present", True) and c["id"] != part["id"]]
        if fitted and cpu_name(fitted[0]["model"]) != spare["model"]:
            return f"both sockets need the same processor model ({fitted[0]['id']} is {cpu_name(fitted[0]['model'])})"
    elif kind == "gpu":
        if spare["model"] != part.get("model"):
            return f"this slot takes {part.get('model')}: {spare['model']} does not match the other cards or the baseboard"
    else:
        ctype, connector, run = PORT_RUNS.get(part.get("port"), ("Fiber-LC", "LC", 7))
        if spare["connector"] != connector or spare["type"] != ctype:
            return f"port {part.get('port')} takes {ctype} with {connector} ends: {spare['id']} is {spare['type']} ({spare['connector']})"
        if spare["length_m"] < part["run_m"]:
            return f"{spare['length_m']} m does not reach: the run to {part.get('port')} is {part['run_m']} m"
        if spare["length_m"] > MAX_LENGTH.get(ctype, spare["length_m"]):
            return f"{ctype} is only rated to {MAX_LENGTH[ctype]} m"
    return ""


def fit(state: dict, srv: dict, part_id: str, spare_id: str) -> dict:
    kind, part = find(srv, part_id)
    if part is None:
        return _err(f"No part {part_id} in {srv['id']}")
    spare = next((s for s in spares(state) if s["id"].upper() == str(spare_id).strip().upper()), None)
    if spare is None:
        return _err(f"No spare {spare_id} on the shelf")
    if part.get("present", True):
        return _err(f"{part['id']} is still fitted: remove it first")
    if kind != "cable":
        why = _service_ready(srv, "A CPU" if kind == "cpu" else "A GPU")
        if why:
            return _err(why)
    why = fit_problem(srv, kind, part, spare)
    if why:
        return _err(why)
    part.update(present=True, serial=spare["serial"], status="seated" if kind == "cable" else "healthy")
    if kind == "cable":
        part.update(type=spare["type"], connector=spare["connector"], length_m=spare["length_m"])
    elif kind == "cpu":
        # A new processor has no thermal compound and no heatsink on it yet.
        socket = next((c for c in (srv.get("motherboard") or {}).get("cpu_sockets") or [] if c.get("id") == part["id"]), None)
        if socket is not None:
            socket.update(paste_applied=False, heatsink=None, die=spare["model"])
        srv.setdefault("needs_thermal", [])
        if part["id"] not in srv["needs_thermal"]:
            srv["needs_thermal"].append(part["id"])
    state["spares"] = [s for s in spares(state) if s is not spare]
    sync(srv, kind)
    return {"ok": True, "message": f"{spare['id']} fitted in {part['id']} (serial {spare['serial']})"}


def apply(state: dict, srv: dict, action: str, payload: dict) -> dict:
    attribute(srv)
    if action == "part_inventory":
        seen = state.setdefault("parts_seen", [])
        if srv["id"] not in seen:
            seen.append(srv["id"])
        return {"ok": True, "message": f"Inventory of {srv['id']}", "parts": inventory(srv), "spares": spares(state)}
    if action == "part_remove":
        result = remove(state, srv, payload.get("part_id") or "")
    else:
        result = fit(state, srv, payload.get("part_id") or "", payload.get("spare_id") or "")
    if result.get("ok"):
        result.update(parts=inventory(srv), spares=spares(state))
    return result


def thermal_problem(srv: dict) -> list[str]:
    """CPUs that were replaced and would overheat: no thermal compound or no heatsink."""
    sockets = {c.get("id"): c for c in (srv.get("motherboard") or {}).get("cpu_sockets") or []}
    loose = set((srv.get("service_mode") or {}).get("heatsink_removed") or [])
    return [sid for sid in srv.get("needs_thermal") or []
            if not sockets.get(sid, {}).get("paste_applied") or sid in loose or not sockets.get(sid, {}).get("heatsink")]


def on_power_on(srv: dict) -> str:
    """What happens in the first seconds after power: "" when the machine stays up, else why it is off again."""
    missing = [c["id"] for c in (srv.get("hardware") or {}).get("cpus") or [] if c.get("present") is False]
    reason = ""
    if missing:
        reason = f"{', '.join(missing)} socket is empty: the system does not start"
    else:
        hot = thermal_problem(srv)
        if hot:
            reason = f"{', '.join(hot)} thermal trip: check thermal compound and heatsink"
        else:
            srv.pop("needs_thermal", None)
    if reason:
        srv["power_state"] = "off"
        bmc = srv.setdefault("bmc", {})
        bmc["power"] = "off"
        bmc.setdefault("sel", []).insert(0, {"time": "2026-10-26T08:00:00Z", "severity": "critical", "message": reason})
    return reason


def post_lines(srv: dict) -> list[str]:
    """POST's processor line, naming a socket that failed."""
    cpus = (srv.get("hardware") or {}).get("cpus") or []
    bad = [c["id"] for c in cpus if c.get("status") == "failed" or c.get("present") is False]
    if bad:
        good = len(cpus) - len(bad)
        return [f"POST ERROR: {', '.join(bad)} failed initialization (IERR), {good} of {len(cpus)} processors available"]
    return ["POST: CPU OK"]
