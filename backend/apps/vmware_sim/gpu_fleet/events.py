"""One GPU fault on the data center floor, seen everywhere: the server's BMC event log, the Kubernetes node on that
server, and the metrics an exporter would publish.

The floor's part inventory is the source of truth; nothing here keeps state of its own, so replacing the card clears the
fault in every view. ``metrics`` is the read side for monitoring consoles.
"""

from __future__ import annotations

from apps.labs.provisioner.simulation import company_env, sim_store
from apps.labs.provisioner.simulation.sim_graph import short_name

from . import fabric

XID_LOST = 79  # "GPU has fallen off the bus"


def failed_in(server: dict) -> list[int]:
    """Indices of the GPUs of one floor server that are failed or not fitted."""
    cards = (server.get("hardware") or {}).get("gpus") or []
    lost = [i for i, g in enumerate(cards) if g.get("status") == "failed" or g.get("present") is False]
    if not lost and (server.get("components") or {}).get("gpu") == "failed":
        lost = [0]  # a class-level fault that names no card
    return lost


def _floor(session_id: str) -> list[dict]:
    try:
        state = (sim_store.load(str(session_id), "datacenter") or {}).get("state") or {}
    except KeyError:  # the floor engine was never loaded in this process
        return []
    return state.get("servers") or []


def failed_gpus(session_id: str, hostname: str) -> list[int]:
    wanted = str(hostname or "").lower().split(".")[0]
    server = next((s for s in _floor(session_id) if str(s.get("hostname") or "").lower() == wanted), None)
    return failed_in(server) if server else []


def sync_sel(state: dict) -> None:
    """The BMC logs a card that drops out and logs it again when it is back."""
    for server in state.get("servers") or []:
        if server.get("role") != "gpu_node":
            continue
        lost = failed_in(server)
        seen = server.get("gpu_sel") or []
        if lost == seen:
            continue
        sel = server.setdefault("bmc", {}).setdefault("sel", [])
        for i in sorted(set(seen) - set(lost)):  # newest entries first: recoveries go under new failures
            sel.insert(0, {"time": "2026-10-26T08:00:00Z", "severity": "info", "message": f"GPU{i}: device present and healthy"})
        for i in sorted(set(lost) - set(seen)):
            sel.insert(0, {"time": "2026-10-26T08:00:00Z", "severity": "critical",
                           "message": f"GPU{i}: device not responding on PCIe (Xid {XID_LOST})"})
        server["gpu_sel"] = lost


def metrics(session_id: str) -> list[dict]:
    """Samples in the shape of dcgm-exporter (one per floor GPU) and kube-state-metrics (GPU capacity per node).

    Each sample is ``{"name", "labels", "value"}``."""
    samples: list[dict] = []
    for server in _floor(session_id):
        cards = (server.get("hardware") or {}).get("gpus") or []
        if server.get("role") != "gpu_node" or not cards:
            continue
        lost = failed_in(server)
        for i, card in enumerate(cards):
            samples.append({"name": "DCGM_FI_DEV_XID_ERRORS", "value": XID_LOST if i in lost else 0,
                            "labels": {"gpu": str(i), "Hostname": server.get("hostname"), "modelName": card.get("model")}})
        samples.append({"name": "DCGM_FI_DEV_COUNT", "value": len(fabric.domain(len(cards), lost)["members"]),
                        "labels": {"Hostname": server.get("hostname")}})
    try:
        cluster = (sim_store.load(str(session_id), "kubernetes") or {}).get("state") or {}
    except KeyError:
        return samples
    from apps.vmware_sim import k8s_model as M
    for node in M.listing(cluster, "Node") if cluster.get("graded") else []:
        for field, metric in (("capacity", "kube_node_status_capacity"), ("allocatable", "kube_node_status_allocatable")):
            for resource, count in ((node.get("status") or {}).get(field) or {}).items():
                if resource.endswith("/gpu"):
                    label = resource.replace(".", "_").replace("/", "_")
                    samples.append({"name": metric, "value": int(count),
                                    "labels": {"node": M.name_of(node), "resource": label, "unit": "integer"}})
    return samples


def floor_host_of(node_name: str) -> str | None:
    return company_env.PLACEMENT.get(short_name(node_name))
