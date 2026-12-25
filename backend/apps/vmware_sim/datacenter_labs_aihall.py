"""Graded labs inside the walkable AI datacenter. Each plants one fault in the hall model (or starts the
learner's own business from scratch) and grades the hall state: the repair, the paperwork around it and that
nothing else was knocked over. The floor console of the same session is not part of these labs."""
from __future__ import annotations

from apps.vmware_sim import datacenter_ai_colo as colo_mod
from apps.vmware_sim import datacenter_ai_hall as hw
from apps.vmware_sim import datacenter_labs as dl

LIMITS = ["A training model of an AI datacenter with invented hardware and simplified shells, BMC and vendor process; "
          "timings are seconds, not days, and nothing here talks to real equipment."]


def _hall(state: dict) -> dict:
    return state["ai_hall_model"]


def _dev(state: dict, did: str) -> dict:
    return hw.find_device(_hall(state), did)


def _plant(*faults: str):
    def setup(state: dict) -> None:
        state["ai_hall_model"] = hw.new_hall(faults)
        state["ai_hall_model"]["lab_faults"] = list(faults)
    return setup


def _fitted(did: str, pid: str):
    def check(state):
        p = hw.find_part(_dev(state, did), pid)
        return p["present"] and p["health"] == "ok", f"{p['slot']} of {did} is still failed or empty"
    return check


def _serving(did: str):
    def check(state):
        dev = _dev(state, did)
        return hw.os_up(_hall(state), dev) and not dev["drained"], f"{did} is not up and back in service"
    return check


def _change(did: str, *states: str):
    def check(state):
        return _dev(state, did).get("change") in states, f"the change record for {did} is not {' or '.join(states)}"
    return check


def _recorded(did: str):
    def check(state):
        rows = [c for c in _hall(state)["cmdb"] if c["device"] == did]
        return bool(rows) and all(c["recorded"] for c in rows), f"the CMDB does not show the new serial for {did}"
    return check


def _case_closed(did: str, vendor: str):
    def check(state):
        return any(t["device"] == did and t["vendor"] == vendor and t["status"] == "closed" for t in _hall(state)["tickets"]), \
            f"there is no closed {vendor} case for {did}"
    return check


def _logged(did: str, text: str):
    def check(state):
        return any(text in e["message"] for e in _dev(state, did)["sel"]), f"{did} shows no record of: {text}"
    return check


def _nothing_else(*except_ids: str):
    def check(state):
        hall = _hall(state)
        for dev in hall["devices"]:
            if dev["id"] not in except_ids and not hw.os_up(hall, dev):
                return False, f"{dev['id']} was taken down: only the faulted equipment may be touched"
        return True, ""
    return check


dl.register("dc-aihall-gpu-rma", title="GPU off the bus: the full RMA",
            ticket="dgx-01 reports Xid 79 on GPU3. Replace it the way a data-centre technician would: change record, "
                   "vendor case, safe swap, verification, CMDB and closure.",
            setup=_plant("gpu-dgx"),
            tasks=[("change", "Open a change record for dgx-01", "Device panel: Open change", _change("dgx-01", "open", "closed")),
                   ("gpu", "GPU3 is replaced and healthy", "Case, drain, power off, cords out, lid, ESD, swap", _fitted("dgx-01", "gpu3")),
                   ("serve", "dgx-01 is back up and in service", "Power on and resume the node", _serving("dgx-01")),
                   ("cmdb", "The new serial is in the CMDB", "Device panel: Record in CMDB", _recorded("dgx-01")),
                   ("case", "The NVIDIA case is closed", "Verify, return the old part, close", _case_closed("dgx-01", "NVIDIA")),
                   ("closed", "The change record is closed", "Device panel: Close change", _change("dgx-01", "closed"))],
            constraints=[_nothing_else("dgx-01")], limitations=LIMITS)

dl.register("dc-aihall-psu-hot-swap", title="Redundancy lost: hot-swap a power supply",
            ticket="xe-01 lost PSU2. Swap it without taking the server down, and leave the paperwork straight.",
            setup=_plant("psu-xe"),
            tasks=[("psu", "PSU2 is replaced with the right model", "Unplug its cord, remove, fit the matching spare", _fitted("xe-01", "psu2")),
                   ("feed", "PSU2 is delivering power again", "Plug its cord back in",
                    lambda s: (hw.psu_live(_hall(s), _dev(s, "xe-01"), hw.find_part(_dev(s, "xe-01"), "psu2")), "PSU2 has no live input")),
                   ("cmdb", "The new serial is in the CMDB", "Device panel: Record in CMDB", _recorded("xe-01"))],
            constraints=[_nothing_else(), lambda s: (not any("Chassis power" in e["message"] for e in _dev(s, "xe-01")["sel"]),
                                                     "xe-01 was power-cycled: this is a hot swap")], limitations=LIMITS)

dl.register("dc-aihall-bad-cable", title="Link down with both ends seated",
            ticket="dgx-02 port ib2 is down although the cable is plugged in at both ends.",
            setup=_plant("cable-bad"),
            tasks=[("diag", "Read the fabric state on dgx-02 before touching it (collect the support bundle)",
                    "ssh dgx-02, ibstat, then diagbundle", lambda s: (_dev(s, "dgx-02")["diag"], "no support bundle from dgx-02")),
                   ("swap", "A new cable is run for ib2", "Unplug, replace the cable from stock",
                    lambda s: (not hw.find_cable(_dev(s, "dgx-02"), "ib2")["bad"], "ib2 still has the faulty cable")),
                   ("link", "ib2 has link", "Plug it in and check ibstat",
                    lambda s: (hw.link_up(_hall(s), _dev(s, "dgx-02"), "ib2"), "ib2 has no link"))],
            constraints=[_nothing_else()], limitations=LIMITS)

dl.register("dc-aihall-heatsink", title="Thermal trip on a compute node",
            ticket="r760-02 logs a CPU0 thermal trip: its heatsink has failed. Replace it safely under a change record.",
            setup=_plant("heatsink-r760"),
            tasks=[("change", "Open a change record for r760-02", "Device panel: Open change", _change("r760-02", "open", "closed")),
                   ("loto", "Lock the server out while it is open", "After pulling the cords: Apply lockout tag",
                    _logged("r760-02", "Lockout tag applied")),
                   ("sink", "A good heatsink is fitted on CPU0", "Case with Dell, ESD strap, lid open", _fitted("r760-02", "heatsink0")),
                   ("serve", "r760-02 is back in service", "Remove the tag, close up, power on, resume", _serving("r760-02")),
                   ("closed", "CMDB recorded and change closed", "Record in CMDB, then Close change", _change("r760-02", "closed"))],
            constraints=[_nothing_else("r760-02")], limitations=LIMITS)

dl.register("dc-aihall-restore", title="A volume is gone: restore it",
            ticket="An automation account deleted the datasets volume on nas-01. Restore it from backup and protect it.",
            setup=_plant("vol-lost"),
            tasks=[("back", "The datasets volume exists again", "bak-01: show jobs, job restore <name>",
                    lambda s: (any(v["name"] == "datasets" for v in _dev(s, "nas-01")["volumes"]), "datasets is still missing")),
                   ("snap", "Take a snapshot of datasets", "nas-01: snapshot create datasets",
                    lambda s: (any(n.startswith("datasets@") for n in _dev(s, "nas-01")["snapshots"]), "no snapshot of datasets")),
                   ("job", "Run the nightly job so the restore point is current", "bak-01: job run datasets-nightly",
                    lambda s: (any(h["job"] == "datasets-nightly" and h["op"] == "run" and h["result"] == "success"
                                   for h in _dev(s, "bak-01").get("history", [])), "datasets-nightly has not run successfully"))],
            constraints=[_nothing_else()], limitations=LIMITS)

dl.register("dc-aihall-router-failover", title="Primary router lost its carrier",
            ticket="rtr-01's carrier circuit is down and rtr-02 has taken over. Restore the primary and confirm it is master again.",
            setup=_plant("wan-rtr01"),
            tasks=[("diag", "Collect evidence from rtr-01", "ssh rtr-01, show vrrp, show tech",
                    lambda s: (_dev(s, "rtr-01")["diag"], "no tech-support archive from rtr-01")),
                   ("wan", "rtr-01 wan0 has link", "Re-seat the carrier fibre",
                    lambda s: (hw.link_up(_hall(s), _dev(s, "rtr-01"), "wan0"), "rtr-01 wan0 is still down")),
                   ("master", "rtr-01 is the gateway again", "show vrrp",
                    lambda s: (hw.active_router(_hall(s)) == "rtr-01" and hw.wan_up(_hall(s)), "rtr-01 is not master with a working route"))],
            constraints=[_nothing_else()], limitations=LIMITS)


def _colo(state: dict) -> dict:
    return colo_mod.ensure(_hall(state))


def _goal(gid: str):
    def check(state):
        return gid in _colo(state)["goals"], f"not yet: {colo_mod.GOALS[gid][0].lower()}"
    return check


dl.register("dc-aihall-first-customer", title="Your own hall: win the first customer",
            ticket="You have an empty bay, a supplier and some coins. Buy, rack, cable and power enough to serve your first customer.",
            setup=_plant(),
            tasks=[("rack", "Stand up a rack in an empty bay", "Build tab: order a rack, receive it, place it", _goal("rack")),
                   ("online", "Bring a server online end to end", "Switch with fibre, server burnt in, power and patch cables", _goal("online")),
                   ("customer", "Sign a customer you can serve", "Build tab: Customers", _goal("contract"))],
            constraints=[_nothing_else()], limitations=LIMITS)
