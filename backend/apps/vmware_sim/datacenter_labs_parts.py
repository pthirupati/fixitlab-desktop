"""CPU, GPU and cable replacement labs. Graded on the serial numbers of the parts that are in the server, so swapping
nothing, refitting the failed part or changing a healthy one does not pass."""

from __future__ import annotations

from . import datacenter_labs as dl
from . import datacenter_parts as parts

WEB = "srv-r01-u12"
GPU_SRV = "srv-r03-u08"
DB = "srv-r02-u10"

SIMPLIFIED = ("Parts are modelled by identity, socket or connector type, run length and health. Electrical behaviour, "
              "signal quality, pin damage and vendor part-number matrices are not modelled.")


def _part(state: dict, srv_id: str, part_id: str) -> dict:
    return parts.find(dl.server(state, srv_id), part_id)[1] or {}


def _fitted(srv_id: str, part_id: str):
    def pred(state: dict) -> tuple[bool, str]:
        part = _part(state, srv_id, part_id)
        old = (state.get("lab_parts") or {}).get(part_id)
        ok = part.get("present") and part.get("status") in ("healthy", "seated") and part.get("serial") != old
        return bool(ok), f"{part_id} does not hold a healthy replacement part yet"
    return pred


def _looked(srv_id: str):
    def pred(state: dict) -> tuple[bool, str]:
        return srv_id in (state.get("parts_seen") or []), "read the server's part inventory (Parts tab) to find the failed part"
    return pred


def _untouched(srv_id: str, part_ids: tuple[str, ...]):
    """Healthy neighbours keep the serial numbers they started with."""
    def pred(state: dict) -> tuple[bool, str]:
        was = state.get("lab_parts") or {}
        for pid in part_ids:
            part = _part(state, srv_id, pid)
            if not part.get("present") or part.get("serial") != was.get(pid):
                return False, f"{pid} was healthy and has been swapped or removed: only the failed part is to be changed"
        return True, ""
    return pred


def _closed_and_up(srv_id: str):
    def pred(state: dict) -> tuple[bool, str]:
        srv = dl.server(state, srv_id)
        sm = srv.get("service_mode") or {}
        if sm.get("cover_open") or sm.get("rails_extended"):
            return False, "close the chassis cover and retract the rails"
        if srv.get("power_state") != "on" or (srv.get("bmc") or {}).get("power") != "on":
            return False, f"{srv.get('hostname')} is not powered on"
        if parts.thermal_problem(srv) or srv.get("needs_thermal"):
            return False, "the replaced processor has not been powered on with its compound and heatsink in place"
        return True, ""
    return pred


def _posted(srv_id: str):
    def pred(state: dict) -> tuple[bool, str]:
        ok, why = _closed_and_up(srv_id)(state)
        if not ok:
            return ok, why
        return (dl.server(state, srv_id).get("bios") or {}).get("post_state") == "os", "run POST and confirm the host reaches the OS"
    return pred


def _others(srv_id: str):
    return lambda state: dl.all_other_servers_up(state, {srv_id})


def _remember(state: dict, srv_id: str) -> None:
    srv = dl.server(state, srv_id)
    hw = parts.ensure_parts(srv)
    state["lab_parts"] = {p["id"]: p["serial"] for key in ("cpus", "gpus", "cables") for p in hw.get(key) or []}
    parts.spares(state)


def _fail(state: dict, srv_id: str, part_id: str, status: str, *sel: str) -> dict:
    srv = dl.server(state, srv_id)
    _remember(state, srv_id)
    parts.find(srv, part_id)[1]["status"] = status
    parts.sync(srv, parts.find(srv, part_id)[0])
    log = srv["bmc"].setdefault("sel", [])
    for message in reversed(sel):
        log.insert(0, {"time": "2026-10-26T08:00:00Z", "severity": "critical", "message": message})
    return srv


def _power_off(state: dict, srv: dict) -> None:
    from . import datacenter_engine as eng
    srv["power_state"] = "off"
    srv["bmc"]["power"] = "off"
    eng._recompute_facility(state)


def _cpu_setup(state: dict) -> None:
    srv = _fail(state, WEB, "CPU2", "failed", "CPU2 has an internal error (IERR)", "System halted after processor error")
    srv.setdefault("bios", {})["post_state"] = "halted"
    _power_off(state, srv)


dl.register(
    "dc-cpu-socket-replace",
    title="web-prod-01 Halted With a Processor Internal Error",
    ticket="web-prod-01 (R01-U12) halted and its SEL reports an internal error on one processor. Replace the failed CPU with a part that fits, then prove the host boots.",
    setup=_cpu_setup,
    tasks=[
        ("find", "Identify the failed processor and the socket type of this board",
         "Read the BMC event log, then open the Parts tab of web-prod-01: it lists each CPU, its socket and serial, and the spare shelf.", _looked(WEB)),
        ("swap", "Replace CPU2 with a processor that fits",
         "Service tab: extend the rails and open the cover. Motherboard tab: remove the CPU2 heatsink. Parts tab: remove CPU2, then fit the spare with the right socket and the same model as CPU1.", _fitted(WEB, "CPU2")),
        ("boot", "Cool it, close the chassis, power on and pass POST",
         "Motherboard tab: apply thermal compound to CPU2 and install its heatsink. Close the cover, retract the rails, power on from the BMC and run POST in the BIOS tab.", _posted(WEB)),
    ],
    constraints=[_untouched(WEB, ("CPU1",)), _others(WEB)],
    limitations=[SIMPLIFIED],
)


def _gpu_setup(state: dict) -> None:
    _fail(state, GPU_SRV, "GPU2", "failed", "GPU2 fallen off the bus (Xid 79)")


def _gpu_boot(state: dict) -> tuple[bool, str]:
    ok, why = _fitted(GPU_SRV, "GPU2")(state)
    return _closed_and_up(GPU_SRV)(state) if ok else (ok, why)


dl.register(
    "dc-gpu-card-replace",
    title="gpu-node-01 Lost One of Its Four GPUs",
    ticket="gpu-node-01 (R03-U08) reports GPU2 fallen off the bus and a reboot did not bring it back. Replace that card with a matching one. The other three stay where they are.",
    setup=_gpu_setup,
    tasks=[
        ("find", "Identify the failed card and its model",
         "Open the Parts tab of gpu-node-01 and compare the four cards with the spares on the shelf.", _looked(GPU_SRV)),
        ("swap", "Replace GPU2 with a matching card",
         "A GPU needs the server powered off and the cover open. Parts tab: remove GPU2, then fit the spare of the same model.", _fitted(GPU_SRV, "GPU2")),
        ("up", "Close the chassis and bring the server back",
         "Service tab: close the cover and retract the rails. BMC tab: power on.", _gpu_boot),
    ],
    constraints=[_untouched(GPU_SRV, ("GPU0", "GPU1", "GPU3")), _others(GPU_SRV)],
    limitations=[SIMPLIFIED, "The card is modelled as a single replaceable unit; NVLink bridges and baseboard service are not modelled."],
)


def _cable_setup(state: dict) -> None:
    _fail(state, DB, "NIC1-rear", "damaged", "eth1 link down: no light received")


def _cable_link(state: dict) -> tuple[bool, str]:
    srv = dl.server(state, DB)
    return srv.get("components", {}).get("nic") == "healthy", "db-prod-01 still has a port without link"


def _db_never_off(state: dict) -> tuple[bool, str]:
    from .datacenter_labs_hw import _powered_down
    srv = dl.server(state, DB)
    ok = srv.get("power_state") == "on" and not _powered_down(state, DB)
    return ok, "db-prod-01 was powered down or cycled: a cable is replaced with the server running"


dl.register(
    "dc-cable-run-replace",
    title="db-prod-01: eth1 Has No Link After Work Behind the Rack",
    ticket="db-prod-01 (R02-U10) lost link on eth1 after someone worked behind the rack. Find the damaged cable and run a replacement that fits the port and reaches, without taking the database down.",
    setup=_cable_setup,
    tasks=[
        ("find", "Identify the damaged cable, its connector and the length of its run",
         "Open the Parts tab of db-prod-01: each cable shows its port, connector, length and the distance it has to cover.", _looked(DB)),
        ("swap", "Run a replacement that matches the port and reaches",
         "Parts tab: remove NIC1-rear, then fit the spare with the same media and connector, at least as long as the run.", _fitted(DB, "NIC1-rear")),
        ("link", "Confirm every port of db-prod-01 has link again",
         "The network component of db-prod-01 reads healthy once every cable is seated.", _cable_link),
    ],
    constraints=[_untouched(DB, ("NIC0-front", "FC0")), _db_never_off, _others(DB)],
    limitations=[SIMPLIFIED],
)
