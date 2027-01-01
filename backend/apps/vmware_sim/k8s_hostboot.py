"""A cluster node whose machine started again (rebooted, or powered back on, in another console of this environment)
comes up like one: its uptime starts over and its containers are started again, with one more restart each.
A GPU that failed on the data center floor is also gone from the GPU node that runs on that server."""
from __future__ import annotations

import time

from apps.labs.provisioner.simulation import company_env, hw_faults
from apps.labs.provisioner.simulation.sim_graph import short_name

# Shown for a node that has not rebooted in this environment.
_LONG_UP = 41 * 86400 + 3 * 3600 + 2 * 60


def _boots(events: list[dict], node: str) -> float:
    """When the machine under ``node`` last started, or 0."""
    host = company_env.PLACEMENT.get(short_name(node))
    return max((e["at"] for e in events if e["op"] == "boot" and (
        short_name(e["name"]) == short_name(node) or (e["engine"] == "datacenter" and short_name(e["name"]) == host))),
        default=0)


def follow(session_id: str, state: dict) -> bool:
    """Apply the boots and floor GPU failures since the last look. True when the cluster changed."""
    events = company_env.machine_events(session_id, after=state.get("host_seq", 0))  # also loads the floor engine
    gpus = follow_floor_gpus(session_id, state)
    if "host_seq" not in state:  # what happened before the cluster was first looked at is already its state
        state["host_seq"] = events[-1]["seq"] if events else 0
        return True
    if not events:
        return gpus
    state["host_seq"] = events[-1]["seq"]
    if state.get("graded"):
        from . import k8s_model as M

        for node in M.listing(state, "Node"):
            at = _boots(events, M.name_of(node))
            if not at:
                continue
            node.setdefault("_host", {"units": {}})["booted_at"] = at
            for pod in M.listing(state, "Pod", None):
                if (pod.get("spec") or {}).get("nodeName") == M.name_of(node):
                    for status in (pod.get("status") or {}).get("containerStatuses") or []:
                        status["restartCount"] = status.get("restartCount", 0) + 1
                        status["lastState"] = {"terminated": {"reason": "Unknown", "exitCode": 255}}
    else:
        for node in state.get("nodes") or []:
            at = _boots(events, node["name"])
            if not at:
                continue
            node["booted_at"] = at
            for pod in state.get("pods") or []:
                if pod.get("node") == node["name"]:
                    for container in pod.get("containers") or []:
                        container["restartCount"] = container.get("restartCount", 0) + 1
    return True


def follow_floor_gpus(session_id: str, state: dict) -> bool:
    """While a GPU of the floor server is failed, the node on that server has that GPU less and the pods holding it fail.
    Replacing the part brings the card back. Servers with a recorded hardware fault are left to ``hw_follow``, which
    applies it per GPU and over time. True when the cluster changed."""
    if not state.get("graded"):
        return False
    from apps.vmware_sim.gpu_fleet import events

    from . import k8s_api, k8s_ctl, k8s_world
    from . import k8s_model as M

    changed = False
    for node in M.listing(state, "Node"):
        gpu = (node.get("_host") or {}).get("gpu")
        host = events.floor_host_of(M.name_of(node))
        if not gpu or not host or hw_faults.active(session_id, host):
            continue
        cards = gpu["record"]["gpus"]
        lost = {i for i in events.failed_gpus(session_id, host) if i < len(cards)}
        key, off = ("off_bus", True) if gpu["vendor"] == "nvidia" else ("present", False)
        for i, card in enumerate(cards):
            if (i in lost) == ("floor_failed" in card):
                continue
            changed = True
            if i in lost:
                card["floor_failed"] = card.get(key, not off)  # what a lab fault had set is put back afterwards
                card[key] = off
                _fail_pods_holding(state, M.name_of(node), i)
            else:
                card[key] = card.pop("floor_failed")
    if changed:
        k8s_api.tick(state)
        k8s_ctl.reconcile(state)
        k8s_world.project(state)
    return changed


def _fail_pods_holding(state: dict, node_name: str, device: int) -> None:
    from . import k8s_model as M

    for pod in M.listing(state, "Pod", None):
        if (pod.get("spec") or {}).get("nodeName") != node_name or device not in (pod["metadata"].get("_devices") or []):
            continue
        if (pod.get("status") or {}).get("phase") in ("Succeeded", "Failed"):
            continue
        pod["_evicted"] = True  # a finished pod: the kubelet does not evaluate it again
        pod["status"] = {
            "phase": "Failed", "reason": "UnexpectedAdmissionError",
            "message": "Allocate failed: the GPU given to this pod failed on the data center floor (simulated Xid 79)",
            "conditions": [{"type": "Ready", "status": "False"}],
            "containerStatuses": [{"name": c["name"], "image": c["image"], "ready": False, "restartCount": 0, "started": False,
                                   "state": {"terminated": {"reason": "Error", "exitCode": 255}}, "lastState": {}}
                                  for c in pod["spec"].get("containers") or []],
        }


def uptime_line(node: dict) -> str:
    """What ``uptime`` prints on the node."""
    booted = (node.get("_host") or {}).get("booted_at")
    seconds = max(0, int(time.time() - booted)) if booted else _LONG_UP
    days, rest = divmod(seconds, 86400)
    hours, minutes = divmod(rest // 60, 60)
    spent = f"{days} day{'s' if days != 1 else ''}, " if days else ""
    spent += f"{hours}:{minutes:02d}" if hours else f"{minutes} min"
    return (f" {time.strftime('%H:%M:%S', time.gmtime())} up {spent},  0 users,  "
            "load average: 0.31, 0.28, 0.25")
