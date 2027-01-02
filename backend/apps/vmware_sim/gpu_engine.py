"""Session engine for the graded GPU / AI-infrastructure labs.

One session = one modelled GPU server (`gpu_model` state) stored in the Django cache, like every other engine session. The
learner works through a typed command line (`cli`) and by editing the node's config files (`write_file`); there are no
one-click fix or fault-injection actions. Grading is `gpu_labs.LABS`: task predicates over the same state the commands read.
Nothing here talks to a real GPU; every number is modelled (see `gpu_model`).
"""

from __future__ import annotations

import copy
import re

from apps.labs.editor_core import console_request, descriptor
from apps.labs.provisioner.simulation import hw_faults, sim_store

from . import gpu_cluster
from . import gpu_model as M
from . import hw_follow
from .ai_platform import objects as aiplat
from . import gpu_ops as ops
from . import gpu_shell as sh
from .gpu_fleet.amd import node as amd_node

SESSION_TTL = 7200


def _resources(entry: dict) -> list[dict]:
    """The GPU server for the shared resource index: down when powered off, degraded when the driver is gone or a GPU
    is off the bus."""
    node = node_summary(entry["state"])
    faults = [f"GPU {g['idx']} off the bus" for g in node["gpus"] if g["off_bus"]]
    if not node["driver"]["kernel_module"]:
        faults.append("GPU driver not loaded")
    status = "down" if node.get("powered_off") else "degraded" if faults else "up"
    return [sim_store.resource("gpu", "server", node["hostname"], status,
                               attrs={"failed": ", ".join(faults)})]


sim_store.register("gpu", prefix="gpu_session", ttl=SESSION_TTL, resources=_resources)
# The BMC is a separate computer: its commands still answer while the server is off.
_OUT_OF_BAND = re.compile(r"^(sudo +)?ipmitool\b[^;&`$\n]*$")
EDIT_PREFIXES = ("/etc/", "/opt/", "/srv/", "/models/", "/root/", "/home/", "/usr/local/", "/data/")
MAX_FILE = 40000


def _load(sid) -> dict | None:
    return sim_store.load(sid, "gpu")


def _save(sid, entry: dict) -> None:
    sim_store.save(sid, "gpu", entry)


def drop_session(session_id) -> None:
    sim_store.delete(str(session_id), "gpu")


def _ensure(session_id, slug: str = "") -> dict:
    sid = str(session_id)
    entry = _load(sid)
    if entry is None:
        from .gpu_labs import LABS
        if not LABS.has_lab(slug):
            raise KeyError(f"unknown GPU lab {slug!r}")
        from . import gpu_world
        S = gpu_world.base_world(slug.lower())
        LABS.setup_lab(S, slug)
        gpu_world.clean_trace(S)
        from . import gpu_stack
        gpu_stack.follow_company(S)  # their cards are handed out before any fault raised later
        entry = {"session_id": sid, "scenario_slug": slug, "state": S}
        _save(sid, entry)
    _follow(sid, entry)
    return entry


def _follow(sid: str, entry: dict) -> None:
    """Take up the hardware faults and repairs recorded for this server by the environment."""
    if hw_follow.gpu_node(sid, entry["state"]):
        _save(sid, entry)


def _repairs(sid: str, S: dict, boots: int, evidence: int) -> None:
    """A reboot or a GPU reset typed on the node is the reset that a recorded hardware fault waits for."""
    if hw_faults.load(sid) is None:
        return
    host = S["host"]["name"]
    if S["boots"] > boots:
        hw_faults.reset_done(sid, host)
    for e in S["evidence"][evidence:]:
        if e["kind"] == "smi-reset":
            for index in filter(str.isdigit, e["target"].split(",")):
                hw_faults.reset_done(sid, host, int(index))


def unreachable(S: dict) -> str:
    """What anything that tries to reach a powered-off server gets, or "" while it is on."""
    if not S.get("powered_off"):
        return ""
    host = S["host"]["name"]
    return (f"ssh: connect to host {host} port 22: No route to host\n"
            f"({host} is powered off: power it on from its BMC, `ipmitool chassis power on`, or from the data center floor)")


def _after_power(sid: str, S: dict, was_off: bool, floor: bool = True) -> None:
    """Tell the rest of the environment that the server went off or came back: the event feed, and (when the floor did
    not do it itself) the data center floor's BMC. ``S`` must already be saved."""
    is_off = bool(S.get("powered_off"))
    if is_off == was_off:
        return
    from apps.labs.provisioner.simulation import event_bus

    host = S["host"]["name"]
    event_bus.emit(sid, host, "down" if is_off else "up", source="terminal", kind="power", reason=f"{host} was powered off")
    if floor:
        from . import datacenter_engine

        entry = datacenter_engine._load(sid)  # noqa: SLF001
        if entry and hw_follow.floor(sid, entry["state"]):
            datacenter_engine._save(sid, entry)  # noqa: SLF001


@sim_store.locked
def set_power(session_id, on: bool) -> None:
    """The data center floor's BMC switched this server off or on."""
    sid = str(session_id)
    entry = _load(sid)
    if not entry:
        return
    S = entry["state"]
    was_off, boots = bool(S.get("powered_off")), S["boots"]
    if on and was_off:
        ops.do_power_on(S)
    elif not on and not was_off:
        ops.do_power_off(S)
    else:
        return
    _repairs(sid, S, boots, len(S["evidence"]))
    hw_follow.gpu_node(sid, S)
    _save(sid, entry)
    _after_power(sid, S, was_off, floor=False)


def amd_summary(S: dict, node: dict) -> dict:
    gpus = []
    for g in node["gpus"]:
        busy = [p for p in S["procs"] if g["idx"] in p["gpu"]]
        total = amd_node.sku(node)["mem_gb"] * 1024
        gpus.append({"idx": g["idx"], "name": amd_node.sku(node)["name"], "bus": g["bdf"], "temp": 104 if g.get("hot") else (68 if busy else 48),
                     "power": 640 if busy else 140, "power_limit": g["power_cap"], "mem_used": sum(p["mem"] for p in busy), "mem_total": total,
                     "util": min(100, sum(p["util"] for p in busy)), "clock": 0, "pstate": "", "persistence": False, "mig": "", "ecc_dbe": g.get("ue", 0),
                     "retired_pending": bool(g.get("pending")), "reasons": ["hotspot_throttle"] if g.get("hot") else [], "off_bus": not g["present"],
                     "pcie": "", "partition": g["partition"], "mem_partition": g["mem_partition"], "perf": g["perf"]})
    return {"vendor": "amd", "hostname": S["host"]["name"], "kernel": S["host"]["kernel"], "os": S["host"]["os"],
            "driver": {"kernel_module": f"amdgpu (ROCm {node['driver_release']})" if node["driver_loaded"] else None,
                       "library": f"ROCm {node['rocm_release']}" if node["rocm_in_path"] else "not installed", "cuda": "n/a"},
            "gpus": gpus, "boots": S["boots"],
            "procs": [{"pid": p["pid"], "user": p["user"], "name": p["name"], "gpu": p["gpu"], "mem": p["mem"], "container": p.get("container", "")}
                      for p in S["procs"] if p["gpu"]],
            "services": [{"name": n, "active": v["active"], "enabled": v["enabled"]} for n, v in sorted(S["services"].items())]}


def node_summary(S: dict) -> dict:
    summary = _node_summary(S)
    if S.get("powered_off"):  # nothing runs and nothing answers
        summary.update(powered_off=True, procs=[], services=[{**s, "active": "inactive"} for s in summary["services"]])
    return summary


def _node_summary(S: dict) -> dict:
    if S.get("fleet"):
        return amd_summary(S, S["fleet"])
    gpus = []
    for g in S["gpus"]:
        v = M.view(S, g)
        s = M.sku_of(g)
        gpus.append({"idx": g["idx"], "name": s["name"], "bus": g["bus"], "temp": v["temp"], "power": v["draw"], "power_limit": g["pl"],
                     "mem_used": v["mem_used"], "mem_total": s["mem"], "util": v["util"], "clock": v["clock"], "pstate": v["pstate"],
                     "persistence": g["pm"], "mig": g["mig_mode"], "ecc_dbe": g["ecc_c"]["vol_dbe"], "retired_pending": g["retired"]["pending"],
                     "reasons": v["reasons"], "off_bus": g["off_bus"], "pcie": f"Gen{v['pcie_gen']} x{g['pcie']['w_cur']}"})
    d = S["drv"]
    return {"hostname": S["host"]["name"], "kernel": S["host"]["kernel"], "os": S["host"]["os"],
            "driver": {"kernel_module": d["kmod"], "library": d["lib"], "cuda": M.cuda_for_driver(d["kmod"])},
            "gpus": gpus, "boots": S["boots"],
            "procs": [{"pid": p["pid"], "user": p["user"], "name": p["name"], "gpu": p["gpu"], "mem": p["mem"], "container": p.get("container", "")}
                      for p in S["procs"] if p.get("cmp", True) and p["gpu"]],
            "services": [{"name": n, "active": v["active"], "enabled": v["enabled"]} for n, v in sorted(S["services"].items())]}


_NOISE = ("/etc/hostname", "/etc/os-release")


def _rank(path: str) -> int:
    """Lab-facing files first (scripts, manifests, env and profile files), then system config, unit files, model files."""
    if path.startswith(("/opt/", "/srv/", "/data/", "/etc/app/", "/etc/batch/", "/etc/vllm", "/etc/profile.d", "/models/triton", "/etc/prometheus", "/etc/dcgm-exporter", "/etc/prometheus-adapter")):
        return 0
    if path.startswith("/etc/systemd/"):
        return 2
    if path.startswith("/models/"):
        return 3
    return 1


def editable_files(S: dict) -> dict:
    out = {}
    for path in sorted(S["fs"], key=lambda p: (_rank(p), p)):
        if path.startswith(EDIT_PREFIXES) and path not in _NOISE and not path.endswith(".safetensors") and len(out) < 150:
            n = S["fs"][path]
            out[path] = {"content": n["c"], "mode": n["m"], "owner": n["o"]}
    return out


@sim_store.locked
def get_state(session_id, scenario_slug: str = "") -> dict:
    entry = _ensure(session_id, scenario_slug)
    S = entry["state"]
    from .gpu_labs import LABS
    slug = S.get("lab_slug", scenario_slug)
    lab = LABS.lab_block(S, slug)
    _save(str(session_id), entry)
    return {"session_id": str(session_id), "scenario_slug": slug, "graded": True, "modelled": True, "lab": lab,
            "goal": S.get("goal"), "limitations": LABS.labs[slug.lower()]["limitations"], "node": node_summary(S), "files": editable_files(S),
            **({"platform": aiplat.summary(S)} if S.get("aiplat") else {})}


def _editor(S: dict, request: dict) -> dict:
    """``vi``/``nano`` on the node: the file for the editor to show."""
    name = request["name"]
    if not request["path"]:
        return {"ok": True, "exit": 1, "output": f"{name}: missing filename", "message": ""}
    path = sh.norm(S, request["path"])
    if sh.is_dir(S, path) and path not in S["fs"]:
        return {"ok": True, "exit": 1, "output": f'"{request["path"]}" is a directory', "message": ""}
    content = sh.read_file(S, path)
    return {"ok": True, "exit": 0, "output": "", "message": "",
            "editor": descriptor(path, content or "", tool=request["tool"], readonly=request["readonly"],
                                 new=content is None, line=request["line"])}


@sim_store.locked
def apply_action(session_id, action: str, payload: dict | None = None) -> dict:
    payload = payload or {}
    entry = _load(str(session_id))
    if not entry:
        return {"ok": False, "error": "GPU lab session not found"}
    _follow(str(session_id), entry)
    S = entry["state"]
    if action == "cli":
        line = str(payload.get("line") or "")[:800]
        if line.strip() and unreachable(S) and not _OUT_OF_BAND.match(line.strip()):
            return {"ok": True, "exit": 255, "output": unreachable(S), "message": ""}
        request = console_request(line)
        if request:
            return _editor(S, request)
        # The evidence list is capped, so mark the last entry rather than rely on its length.
        boots, seen, was_off = S["boots"], len(S["evidence"]), bool(S.get("powered_off"))
        mark = S["evidence"][-1] if S["evidence"] else None
        res = None
        if not payload.get("from_cluster"):
            res = gpu_cluster.for_cluster(str(session_id), entry.get("scenario_slug") or "", S, line,
                                          lambda text: sh.run_line(S, text))
            if res is not None and res["out"] and not S["history"][-1:] == [line]:
                S["history"].append(line)
        if res is None:
            res = sh.run_line(S, line)
        if mark is not None:
            seen = next((i + 1 for i in range(len(S["evidence"]) - 1, -1, -1) if S["evidence"][i] is mark), 0)
        _repairs(str(session_id), S, boots, seen)
        hw_follow.gpu_node(str(session_id), S)
        _save(str(session_id), entry)
        _after_power(str(session_id), S, was_off)
        return {"ok": True, "exit": res["exit"], "output": res["out"], "message": ""}
    if action in ("editor_save", "write_file") and unreachable(S):
        return {"ok": False, "error": unreachable(S)}
    if action == "editor_save":
        # What vi/nano wrote: the node's console is root, so any existing folder is writable.
        path = sh.norm(S, str(payload.get("path") or ""))
        content = str(payload.get("content") or "")
        if len(content) > MAX_FILE:
            return {"ok": False, "error": "E514: write error: the file is too large for this lab"}
        if sh.write_file(S, path, content):
            return {"ok": False, "error": f"E212: Can't open file for writing: {path}"}
        M.note(S, "write", path)
        _save(str(session_id), entry)
        return {"ok": True, "message": f"Saved {path}"}
    if action == "write_file":
        path = sh.norm(S, str(payload.get("path") or ""))
        content = str(payload.get("content") or "")
        if not path.startswith(EDIT_PREFIXES) or path.endswith("/"):
            return {"ok": False, "error": "This file is outside the folders the lab lets you edit (/etc, /opt, /srv, /models, /data, /root, /home, /usr/local)."}
        if len(content) > MAX_FILE:
            return {"ok": False, "error": "File is too large for this lab environment"}
        node = S["fs"].get(path)
        if node is None:
            M.put_file(S, path, "")
            node = S["fs"][path]
        node["c"] = content if content.endswith("\n") or not content else content + "\n"
        M.note(S, "write", path)
        _save(str(session_id), entry)
        return {"ok": True, "message": f"Saved {path}"}
    from .graded_labs import GRADED_REFUSAL
    return {"ok": False, "error": GRADED_REFUSAL}


def validate_gpu_lab(session_id, scenario_slug: str = "") -> tuple[bool, str]:
    from .gpu_labs import LABS
    try:
        entry = _load(str(session_id)) or _ensure(session_id, scenario_slug)
        _follow(str(session_id), entry)
    except KeyError:
        return False, "NO_VALIDATION_SCRIPT"
    if entry["state"].get("powered_off"):
        return False, f"{entry['state']['host']['name']} is powered off"
    res = LABS.validate(entry["state"], entry["state"].get("lab_slug", scenario_slug))
    return res if res is not None else (False, "NO_VALIDATION_SCRIPT")


def lab_task_results(session_id, scenario_slug: str = "") -> list[dict] | None:
    from .gpu_labs import LABS
    if not LABS.has_lab(scenario_slug):
        return None
    entry = _ensure(session_id, scenario_slug)
    return LABS.task_results(entry["state"], scenario_slug)


def validate_gpu_task(session_id, scenario_slug: str, task_id: str) -> tuple[bool, str] | None:
    results = lab_task_results(session_id, scenario_slug)
    if results is None:
        return None
    for t in results:
        if t["id"] == task_id:
            return (True, "Task complete") if t["done"] else (False, t["detail"] or "Not done yet")
    return False, f"Unknown task {task_id}"


_ = (copy, ops)
