"""
In-memory network lab simulator ("netlab") for the networking labs.

A MODEL of a small network of routers, switches, firewalls and Linux hosts (`netlab_model`), driven through typed console
commands: Cisco IOS-style on routers/switches (`netlab_cisco`) and Linux on hosts (`netlab_linux`). The learner changes
device configuration; everything observable (pings, TCP sessions, traceroute, STP roles, OSPF/BGP state, DHCP, DNS) is
computed from that configuration. Commands the model does not implement say so. Nothing is ever sent to a real network.

A graded lab (`netlab_labs.LABS`) plants its own topology and fault and is judged on computed reachability plus
configuration constraints, never on a flag the engine clears. There are no one-click fixes. Sessions live in the Django
cache (Redis in production) for multi-worker safety (SESSION_TTL=7200).
"""

from __future__ import annotations

import copy
import time

from apps.labs.editor_core import console_request, descriptor
from apps.labs.provisioner.simulation import sim_adapters, sim_store

from . import netlab_boot as boot
from . import netlab_cisco as cisco
from . import netlab_clab as clab
from . import netlab_linux as linux
from . import netlab_model as nm
from .netlab_labs import GRADED_REFUSAL, LABS
from .netlab_model import Net

SESSION_TTL = 7200
SCROLL_CAP = 160


def _key(session_id: str) -> str:
    return f"netlab_session:{session_id}"


def _load(session_id: str) -> dict | None:
    return sim_store.load(session_id, "netlab")


def _save(session_id: str, entry: dict) -> None:
    sim_store.save(session_id, "netlab", entry)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ---------------------------------------------------------------------------
# free-play sandbox
# ---------------------------------------------------------------------------

def _free_play(s: dict) -> None:
    """A small working network to practise on: one switch, one router, two hosts and a server."""
    nm.add_router(s, "R1", {"Gi0/0": ("192.168.1.1", 24), "Gi0/1": ("10.0.0.1", 24)})
    nm.add_switch(s, "SW1", ["Gi0/1", "Gi0/2", "Gi0/3"])
    nm.add_host(s, "PC1", "192.168.1.10", 24, "192.168.1.1", role="Workstation")
    nm.add_host(s, "PC2", "192.168.1.11", 24, "192.168.1.1", role="Workstation")
    nm.add_host(s, "SRV1", "10.0.0.10", 24, "10.0.0.1", kind="server", services=[22, 80, 443], role="Web server")
    nm.link(s, "R1", "Gi0/0", "SW1", "Gi0/1")
    nm.link(s, "PC1", "eth0", "SW1", "Gi0/2")
    nm.link(s, "PC2", "eth0", "SW1", "Gi0/3")
    nm.link(s, "R1", "Gi0/1", "SRV1", "eth0")
    s["layout"] = {"PC1": [90, 110], "PC2": [90, 300], "SW1": [330, 200], "R1": [560, 200], "SRV1": [800, 200]}
    s["console"] = "PC1"
    s["baseline"] = copy.deepcopy(s["devices"])
    boot.snapshot_all(s)
    s["goal"] = {"kind": "free", "title": "Free-play network lab",
                 "objective": "No graded lab is attached. Explore with ping/traceroute/ip/show commands; Check passes when PC1 can reach SRV1 (10.0.0.10)."}


@sim_store.locked
def _ensure_session(session_id: str, scenario_slug: str = "") -> dict:
    key = str(session_id)
    entry = _load(key)
    if entry is None:
        state = nm.new_state()
        state["scroll"] = {}
        if LABS.has_lab(scenario_slug):
            LABS.setup_lab(state, scenario_slug)
        else:
            _free_play(state)
        entry = {"session_id": key, "scenario_slug": scenario_slug, "state": state, "created_at": _now_iso()}
        _save(key, entry)
    return entry


_ensure = _ensure_session


# ---------------------------------------------------------------------------
# state for the UI
# ---------------------------------------------------------------------------

def _device_view(net: Net, name: str, state: dict) -> dict:
    d = net.devs[name]
    ifs = []
    for n in d["order"]:
        i = d["ifaces"][n]
        if d["os"] == "ios":
            status, proto = cisco.if_state(net, name, n)
        else:
            up = net.l3_up(name, n)
            status, proto = ("up", "up") if up else ("down", "down")
        ifs.append({"name": n, "ip": i["ip"], "plen": i["plen"], "status": status, "protocol": proto, "mode": i["mode"] if d["kind"] == "switch" else "",
                    "vlan": i["vlan"] if d["kind"] == "switch" and i["mode"] == "access" else None, "errdisabled": i["errdisabled"]})
    prompt = cisco.prompt(state, name) if d["os"] == "ios" else linux.prompt(state, name)
    return {"name": name, "kind": d["kind"], "os": d["os"], "hostname": d["hostname"], "role": d["role"], "locked": d["locked"], "prompt": prompt,
            "ifaces": ifs, "unsaved": boot.config_dirty(state, name), "boot_epoch": boot.epoch(state, name),
            "uptime": boot.uptime_text(boot.uptime_seconds(state, name))}


def _link_view(net: Net, state: dict) -> list[dict]:
    out = []
    for k, lk in enumerate(state["links"]):
        (da, ia), (db, ib) = lk["a"], lk["b"]
        ls = net.link_state(da, ia)
        status = "up" if ls["up"] else "down"
        note = ls["reason"]
        if ls["up"] and ls["mismatch"]:
            status, note = "warn", "duplex mismatch"
        elif ls["up"] and da == db:
            note = "patch cable between two ports of one switch"
        out.append({"id": k, "a": [da, ia], "b": [db, ib], "status": status, "speed": ls["speed"], "note": note})
    return out


@sim_store.locked
def get_state(session_id: str, scenario_slug: str = "") -> dict:
    entry = _ensure_session(session_id, scenario_slug)
    state = entry["state"]
    net = Net(state)
    graded = bool(state.get("graded"))
    slug = state.get("lab_slug") or ""
    lab = LABS.lab_block(state, slug) if graded else None
    storm = net.l2_loop_domains()
    out = {
        "session_id": str(session_id), "scenario_slug": entry.get("scenario_slug") or scenario_slug, "graded": graded,
        "goal": state.get("goal", {}), "console": state.get("console"),
        "devices": [_device_view(net, n, state) for n in state["devices"]], "links": _link_view(net, state),
        "layout": state.get("layout", {}), "scroll": state.get("scroll", {}),
        "alerts": [f"Broadcast storm: VLAN {d['vlan']} is in a forwarding loop across {', '.join(d['switches'])}" for d in storm],
        "summary": {"devices": len(state["devices"]), "goal_title": state.get("goal", {}).get("title", ""), "objective": state.get("goal", {}).get("objective", "")},
    }
    if lab is not None:
        out["lab"] = lab
        out["lab_limitations"] = LABS.labs[slug]["limitations"]
        out["lab_ticket"] = LABS.labs[slug]["ticket"]
    return out


@sim_store.locked
def drop_session(session_id: str) -> None:
    sim_store.delete(session_id, "netlab")


# ---------------------------------------------------------------------------
# actions
# ---------------------------------------------------------------------------

def _editor(state: dict, devname: str, request: dict) -> dict | None:
    """The one file a lab host keeps on disk is the resolver file; anything else gets the console's own answer."""
    if request["path"] != "/etc/resolv.conf":
        return None
    text = linux.resolv_text(state["devices"][devname])
    return {"ok": True, "device": devname, "output": "", "accepted": True, "message": "", "prompt": linux.prompt(state, devname),
            "editor": descriptor("/etc/resolv.conf", text, tool=request["tool"], readonly=request["readonly"], line=request["line"])}


@sim_store.locked
def apply_action(session_id: str, action: str, payload: dict | None = None) -> dict:
    """`cli` {device, line}: run one console line on one device. `reset` is refused in graded labs."""
    payload = payload or {}
    entry = _load(str(session_id))
    if not entry:
        return {"ok": False, "error": "Network lab session not found"}
    state = entry["state"]
    graded = bool(state.get("graded"))
    if action == "cli":
        devname = str(payload.get("device") or state.get("console") or "")
        line = str(payload.get("line") or "")
        if devname not in state["devices"]:
            return {"ok": False, "error": f"no device named '{devname}' in this lab"}
        if len(line) > 400:
            return {"ok": False, "error": "line too long"}
        d = state["devices"][devname]
        request = console_request(line) if d["os"] != "ios" else None
        if request:
            opened = _editor(state, devname, request)
            if opened:
                return opened
        before = cisco.prompt(state, devname) if d["os"] == "ios" else linux.prompt(state, devname)
        res = (cisco.run if d["os"] == "ios" else linux.run)(state, devname, line)
        if res.get("clear"):
            state.setdefault("scroll", {})[devname] = []
        else:
            sc = state.setdefault("scroll", {}).setdefault(devname, [])
            sc.append({"prompt": before, "cmd": line, "out": res["out"], "ok": res["ok"]})
            del sc[:-SCROLL_CAP]
        state["console"] = devname
        state["seq"] = state.get("seq", 0) + 1
        _save(str(session_id), entry)
        return {"ok": True, "device": devname, "output": res["out"], "prompt": res["prompt"], "accepted": res["ok"], "message": "" if res["ok"] else "command rejected"}
    if action == "editor_save":
        devname = str(payload.get("device") or state.get("console") or "")
        if devname not in state["devices"] or str(payload.get("path") or "") != "/etc/resolv.conf":
            return {"ok": False, "error": "E212: Can't open file for writing"}
        linux._write_resolv(linux.Sh(state, devname), str(payload.get("content") or "")[:2000])
        _save(str(session_id), entry)
        return {"ok": True, "message": "Saved /etc/resolv.conf"}
    if action == "complete":
        devname = str(payload.get("device") or state.get("console") or "")
        if devname not in state["devices"]:
            return {"ok": False, "error": f"no device named '{devname}' in this lab"}
        line = str(payload.get("line") or "")[:400]
        mod = cisco if state["devices"][devname]["os"] == "ios" else linux
        return {"ok": True, **mod.complete(state, devname, line)}
    if action == "import_clab":
        if graded:
            return {"ok": False, "error": GRADED_REFUSAL}
        try:
            entry["state"], message = clab.build(str(payload.get("yaml") or ""))
        except clab.ClabError as exc:
            return {"ok": False, "error": str(exc)}
        _save(str(session_id), entry)
        return {"ok": True, "message": message}
    if action in ("reset", "clear_failure", "inject_failure", "fix", "set_state"):
        if graded:
            return {"ok": False, "error": GRADED_REFUSAL}
        if action == "reset":
            state2 = nm.new_state()
            state2["scroll"] = {}
            _free_play(state2)
            entry["state"] = state2
            _save(str(session_id), entry)
            return {"ok": True, "message": "Free-play network reset"}
        return {"ok": False, "error": f"unknown action: {action}"}
    if action == "select":
        dn = str(payload.get("device") or "")
        if dn not in state["devices"]:
            return {"ok": False, "error": f"no device named '{dn}'"}
        state["console"] = dn
        _save(str(session_id), entry)
        return {"ok": True, "message": f"console on {dn}"}
    return {"ok": False, "error": f"unknown action: {action}"}


# ---------------------------------------------------------------------------
# grading
# ---------------------------------------------------------------------------

@sim_store.locked
def lab_task_results(session_id: str, scenario_slug: str = "") -> list[dict] | None:
    entry = _load(str(session_id)) or _ensure_session(session_id, scenario_slug)
    state = entry["state"]
    return LABS.task_results(state, state.get("lab_slug") or scenario_slug)


def validate_netlab_task(session_id: str, scenario_slug: str, task_id: str) -> tuple[bool, str]:
    results = lab_task_results(session_id, scenario_slug)
    if results is None:
        return False, "This lab has no per-task checks"
    for r in results:
        if r["id"] == task_id:
            return (True, f"Done: {r['text']}") if r["done"] else (False, r["detail"] or f"Not done yet: {r['text']}")
    return False, f"Unknown task '{task_id}'"


@sim_store.locked
def validate_netlab_lab(session_id: str, scenario_slug: str = "") -> tuple[bool, str]:
    entry = _load(str(session_id)) or _ensure_session(session_id, scenario_slug)
    state = entry["state"]
    verdict = LABS.validate(state, state.get("lab_slug") or scenario_slug)
    if verdict is not None:
        return verdict
    if scenario_slug and not state.get("graded"):
        return False, "This scenario has no graded checks in the network lab (it was a template clone and has been retired)."
    net = Net(state)
    r = net.ping("PC1", "10.0.0.10")
    if r["ok"]:
        return True, "Free-play check passed: PC1 reaches SRV1"
    return False, f"Free-play check: PC1 cannot reach SRV1 yet ({r['reason'] or r['kind']})"


sim_store.register("netlab", prefix="netlab_session", ttl=SESSION_TTL, drop=drop_session,
                   resources=sim_adapters.netlab)
