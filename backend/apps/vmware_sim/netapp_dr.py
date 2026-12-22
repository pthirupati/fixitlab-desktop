"""Disaster-recovery model for the NetApp simulator: a second (remote) cluster, cluster peering and
cross-cluster SnapMirror.

SIMULATED, ONTAP-shaped behaviour from general knowledge of ONTAP 9.x (not compared with a live system):
- A cluster peer needs an intercluster LIF on EVERY node that is up, the remote cluster's address among the
  peer addresses, and a matching passphrase. Real ONTAP also negotiates encryption, checks MTU/firewall and
  needs reachable intercluster ports in both directions; none of that is modelled.
- Storage-VM peering across clusters needs an available cluster peer. SnapMirror to the remote cluster also
  needs a DP destination volume at least as large as the source's used data on the remote side.
- The remote cluster is a small fixed model (one SVM, one DP volume, one NFS client). When the learner turns
  its reachability off (simulator control) transfers fail and lag grows.
- A DP (SnapMirror destination) volume cannot be mounted read-write; breaking the relationship converts it
  to read-write, which is the DR failover step.
"""

from __future__ import annotations

import ipaddress
import time
from typing import Any

REMOTE_NAME = "fixitlab-dr"
REMOTE_IC_ADDRESS = "10.9.0.10"
# SIMULATED-CREDENTIAL: lab peering passphrase. It is printed in the lab text and protects nothing real.
REMOTE_PASSPHRASE = "Lab-Peer-Secret-9"


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _err(message: str) -> dict:
    return {"ok": False, "error": message}


def _num(v: Any) -> float:
    return float(v or 0)


def _tidy(x: float) -> int | float:
    return int(x) if abs(x - round(x)) < 1e-9 else round(x, 2)


def ensure_dr(state: dict) -> None:
    state.setdefault("remote", {
        "name": REMOTE_NAME, "reachable": True,
        "svms": [{"name": "svm-remote", "state": "running", "protocols": ["nfs"]}],
        "volumes": [{"name": "vol_remote_dp", "svm": "svm-remote", "aggregate": "raggr1", "size_gb": 400, "used_gb": 0,
                     "state": "online", "type": "dp"}],
        "intercluster_lifs": [{"name": "ic-remote-1", "address": REMOTE_IC_ADDRESS, "status": "up"}],
        "exports": [{"volume": "vol_remote_dp", "clients": ["10.9.0.0/24"]}],
        "hosts": [{"name": "app-dr", "ip": "10.9.0.15"}],
    })
    state.setdefault("cluster_peers", [])
    state.setdefault("intercluster_lifs", [])


def remote_volume(state: dict, name: str) -> dict | None:
    return next((v for v in state.get("remote", {}).get("volumes", []) if v["name"] == name), None)


def is_remote_svm(state: dict, svm: str) -> bool:
    return any(s["name"] == svm for s in state.get("remote", {}).get("svms", []))


def find_any_volume(state: dict, name: str, svm: str = "") -> dict | None:
    """A local volume of that name, else a remote one (relationship endpoints can be either)."""
    local = next((v for v in state.get("volumes", []) if v["name"] == name and (not svm or v["svm"] == svm)), None)
    if local:
        return local
    return next((v for v in state.get("remote", {}).get("volumes", []) if v["name"] == name and (not svm or v["svm"] == svm)), None)


def peer_available(state: dict) -> bool:
    return bool(state.get("remote", {}).get("reachable")) and any(
        p["remote"] == REMOTE_NAME and p.get("state") == "available" for p in state.get("cluster_peers", []))


def remote_blocker(state: dict) -> str | None:
    """Why a transfer to/from the remote cluster cannot run right now, or None."""
    if not any(p["remote"] == REMOTE_NAME for p in state.get("cluster_peers", [])):
        return f"no cluster peer relationship with {REMOTE_NAME}"
    if not state.get("remote", {}).get("reachable"):
        return f"peer cluster {REMOTE_NAME} is unreachable"
    return None


def dr_alerts(state: dict) -> list[dict]:
    out = []
    remote = state.get("remote", {})
    if state.get("cluster_peers") and not remote.get("reachable"):
        out.append({"severity": "error", "message": f"Cluster peer {remote.get('name')} is unavailable"})
    return out


def apply_dr_action(state: dict, action: str, p: dict) -> dict | None:
    ensure_dr(state)
    remote = state["remote"]

    if action in ("create_intercluster_lif", "delete_intercluster_lif"):
        lifs = state["intercluster_lifs"]
        if action == "delete_intercluster_lif":
            lif = next((l for l in lifs if l["name"] == p.get("name")), None)
            if not lif:
                return _err(f"Intercluster LIF {p.get('name')} not found")
            if state["cluster_peers"]:
                return _err("Intercluster LIFs are in use by a cluster peer relationship")
            lifs.remove(lif)
            return {"ok": True, "message": f"Intercluster LIF {lif['name']} deleted"}
        nd = next((n for n in state["nodes"] if n["name"] == p.get("node")), None)
        port = next((x for x in state["ports"] if x["node"] == p.get("node") and x["name"] == p.get("port")), None)
        name = (p.get("name") or f"ic-{p.get('node', '')}").strip()
        if not nd or not port:
            return _err(f"Port {p.get('node')}:{p.get('port')} does not exist")
        if any(l["name"] == name for l in lifs):
            return _err(f"Intercluster LIF {name} already exists")
        if any(l["node"] == nd["name"] for l in lifs):
            return _err(f"Node {nd['name']} already has an intercluster LIF")
        try:
            ipaddress.ip_address(p.get("address") or "")
        except ValueError:
            return _err(f"Invalid IP address {p.get('address')!r}")
        lifs.append({"name": name, "node": nd["name"], "port": port["name"], "address": p["address"], "status": "up"})
        return {"ok": True, "message": f"Intercluster LIF {name} created on {nd['name']}:{port['name']}"}

    if action == "create_cluster_peer":
        if p.get("remote") != REMOTE_NAME:
            return _err(f"Cluster {p.get('remote')!r} is not reachable from here")
        if any(x["remote"] == REMOTE_NAME for x in state["cluster_peers"]):
            return _err(f"A peer relationship with {REMOTE_NAME} already exists")
        up_nodes = [n["name"] for n in state["nodes"] if n.get("state") == "up"]
        missing = [n for n in up_nodes if not any(l["node"] == n and l["status"] == "up" for l in state["intercluster_lifs"])]
        if missing:
            return _err(f"Node {missing[0]} has no intercluster LIF — create one on every node before peering")
        addrs = p.get("addresses") or []
        if isinstance(addrs, str):
            addrs = [a.strip() for a in addrs.split(",") if a.strip()]
        if REMOTE_IC_ADDRESS not in addrs:
            return _err(f"Peer address(es) {addrs or '(none)'} do not reach an intercluster LIF of {REMOTE_NAME}")
        if not remote.get("reachable"):
            return _err(f"Cluster {REMOTE_NAME} is unreachable")
        if p.get("passphrase") != REMOTE_PASSPHRASE:
            return _err(f"Authentication failed: the passphrase does not match the one configured on {REMOTE_NAME}")
        state["cluster_peers"].append({"remote": REMOTE_NAME, "addresses": addrs, "state": "available", "created": _now()})
        return {"ok": True, "message": f"Cluster peer relationship with {REMOTE_NAME} is available"}

    if action == "delete_cluster_peer":
        peer = next((x for x in state["cluster_peers"] if x["remote"] == p.get("remote")), None)
        if not peer:
            return _err("No such cluster peer")
        if any(m.get("remote") for m in state["snapmirrors"]) or any(x.get("peer_cluster") for x in state["svm_peers"]):
            return _err("SnapMirror relationships or storage-VM peers depend on this cluster peer — delete them first")
        state["cluster_peers"].remove(peer)
        return {"ok": True, "message": f"Cluster peer {peer['remote']} deleted"}

    if action == "remote_set_reachable":
        remote["reachable"] = bool(p.get("reachable"))
        return {"ok": True, "message": f"Remote cluster {remote['name']} is now {'reachable' if remote['reachable'] else 'unreachable'}"}

    if action == "create_remote_snapmirror":
        source, destination = p.get("source") or "", p.get("destination") or ""
        src_svm, _, src_vol = source.partition(":")
        dst_svm, _, dst_vol = destination.partition(":")
        if not is_remote_svm(state, dst_svm):
            return _err(f"Destination {destination} is not on the remote cluster")
        blocker = remote_blocker(state)
        if blocker:
            return _err(f"Cannot create the relationship: {blocker}")
        if not any({x["svm"], x["peer"]} == {src_svm, dst_svm} and "snapmirror" in x["applications"] and x.get("peer_cluster")
                   for x in state["svm_peers"]):
            return _err(f"Storage VMs {src_svm} and {dst_svm} are not peered across clusters for snapmirror")
        s = next((v for v in state["volumes"] if v["name"] == src_vol and v["svm"] == src_svm), None)
        d = remote_volume(state, dst_vol)
        if not s:
            return _err(f"Source volume {source} does not exist")
        if not d:
            return _err(f"Destination volume {destination} does not exist on {REMOTE_NAME}")
        if any(m["destination"] == destination for m in state["snapmirrors"]):
            return _err(f"A relationship to {destination} already exists")
        sm_id = f"sm{len(state['snapmirrors']) + 1}"
        state["snapmirrors"].append({"id": sm_id, "source": source, "destination": destination, "state": "uninitialized", "lag": "-",
                                     "policy": "MirrorAllSnapshots", "schedule": "hourly", "remote": True})
        return {"ok": True, "message": "Cross-cluster SnapMirror relationship created — initialize it", "id": sm_id}

    if action == "mount_remote":
        host = next((h for h in remote["hosts"] if h["name"] == (p.get("host") or "app-dr")), None)
        vol = remote_volume(state, p.get("volume") or "")
        mode = p.get("mode") or "rw"
        host_name = (host or {}).get("name") or p.get("host") or "app-dr"
        record = {"host": host_name, "volume": p.get("volume") or "", "mode": mode, "cluster": "remote", "time": _now()}

        def fail(msg: str) -> dict:
            record.update(ok=False, message=msg)
            state.setdefault("mount_tests", []).insert(0, record)
            state["mount_tests"] = state["mount_tests"][:20]
            return {"ok": False, "error": msg}

        if not host:
            return _err(f"Unknown client host {p.get('host')}")
        if not vol:
            return fail(f"mount: volume {p.get('volume')} does not exist on {REMOTE_NAME}")
        svm = next((s for s in remote["svms"] if s["name"] == vol["svm"]), {})
        if not remote.get("reachable"):
            return fail(f"mount: {REMOTE_NAME} is unreachable")
        if svm.get("state") != "running":
            return fail(f"mount: no response from {svm.get('name')} — the SVM is {svm.get('state')}")
        if vol.get("state") != "online":
            return fail(f"mount: volume {vol['name']} is offline")
        if vol.get("type") == "dp":
            return fail(f"mount: volume {vol['name']} is a SnapMirror destination (DP) and is not writable — break the relationship to fail over")
        if "nfs" not in svm.get("protocols", []):
            return fail(f"mount: NFS is not enabled on {svm['name']}")
        ip = ipaddress.ip_address(host["ip"])
        allowed = any(ip in ipaddress.ip_network(c, strict=False) for e in remote["exports"] if e["volume"] == vol["name"] for c in e["clients"])
        if not allowed:
            return fail(f"mount: access denied by server — no export rule for {vol['name']} matches {host['ip']}")
        record.update(ok=True, message=f"{host_name} mounted {vol['name']} on {REMOTE_NAME} ({'read-write' if mode == 'rw' else 'read-only'})")
        state.setdefault("mount_tests", []).insert(0, record)
        state["mount_tests"] = state["mount_tests"][:20]
        return {"ok": True, "message": record["message"]}

    return None
