"""FlexGroup, ONTAP S3 and SVM-DR for the simulated cluster.

SIMULATED, ONTAP-shaped behaviour from general knowledge of ONTAP 9.x (not compared with a live system). These
features are tied to the cluster's real objects (SVMs, aggregates, SVM peers); nothing here is a free-floating
table. What is modelled, and what is not:

- FlexGroup: a volume spread over one or more aggregates (even share each, drawn from that aggregate's free
  space), with resize/offline/online/delete rules. Not modelled: constituent placement/rebalance, mounting or
  exporting a FlexGroup, snapshots of it.
- S3: a bucket needs the S3 protocol enabled on a running SVM; capacity cannot exceed free aggregate space;
  versioning toggle; a simulator control stands in for uploads. Not modelled: users/keys, policies, TLS, tiering.
- SVM-DR: needs a snapmirror-capable SVM peer between source and destination; lifecycle uninitialized ->
  snapmirrored -> broken-off (failover) -> resync. Not modelled: identity preserve/discard, per-volume exclusions,
  LIF replication, lag growth over simulated time.
"""

from __future__ import annotations

import re
import time
from typing import Any

_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_BUCKET = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _err(msg: str) -> dict:
    return {"ok": False, "error": msg}


def seed_v2() -> dict[str, Any]:
    return {"flexgroups": [], "s3_buckets": [], "svm_dr": []}


def ensure_v2(state: dict) -> None:
    for k, v in seed_v2().items():
        if k not in state or state.get(k) is None:
            state[k] = v
    # earlier builds seeded fake rows that pointed at objects the cluster never had; drop them
    state["flexgroups"] = [f for f in state["flexgroups"] if f.get("aggregates")]
    state["s3_buckets"] = [b for b in state["s3_buckets"] if b.get("aggregate")]
    state["svm_dr"] = [r for r in state["svm_dr"] if r.get("source_svm") in {s["name"] for s in state.get("svms", [])}]
    for k in ("snaplock_volumes", "flexcaches", "arp_events", "mav_approvals"):
        state.pop(k, None)


def _svm(state: dict, name: str) -> dict | None:
    return next((s for s in state.get("svms", []) if s["name"] == name), None)


def _aggr(state: dict, name: str) -> dict | None:
    return next((a for a in state.get("aggregates", []) if a["name"] == name), None)


def _free(aggr: dict) -> float:
    return max(0.0, float(aggr.get("size_gb", 0)) - float(aggr.get("used_gb", 0)))


def _name_taken(state: dict, name: str) -> bool:
    return any(v["name"] == name for v in state.get("volumes", [])) or any(f["name"] == name for f in state.get("flexgroups", []))


def _running(state: dict, name: str) -> str | None:
    svm = _svm(state, name)
    if not svm:
        return f"SVM {name} does not exist"
    if svm.get("state") != "running":
        return f"SVM {name} is {svm.get('state')}"
    return None


def _fg(state: dict, name: str) -> dict | None:
    return next((f for f in state["flexgroups"] if f["name"] == name), None)


def _shares(total: float, aggrs: list[str]) -> dict[str, float]:
    return {a: total / len(aggrs) for a in aggrs}


def apply_v2_action(state: dict, action: str, p: dict) -> dict | None:
    ensure_v2(state)

    # ── FlexGroup ───────────────────────────────────────────────────────────
    if action == "create_flexgroup":
        name = (p.get("name") or "").strip()
        aggrs = p.get("aggregates") or []
        if isinstance(aggrs, str):
            aggrs = [a.strip() for a in aggrs.split(",") if a.strip()]
        try:
            size = float(p.get("size_gb"))
        except (TypeError, ValueError):
            return _err("A size in GB is required")
        if not _NAME.match(name):
            return _err("FlexGroup name must start with a letter and use only letters, digits and underscores")
        if _name_taken(state, name):
            return _err(f"A volume named {name} already exists")
        bad = _running(state, p.get("svm") or "")
        if bad:
            return _err(bad)
        if size <= 0:
            return _err("Size must be greater than 0 GB")
        if not aggrs or len(set(aggrs)) != len(aggrs):
            return _err("Select at least one aggregate (each only once)")
        for a in aggrs:
            ag = _aggr(state, a)
            if not ag:
                return _err(f"Aggregate {a} does not exist")
            if ag.get("state", "online") != "online":
                return _err(f"Aggregate {a} is {ag.get('state')}")
        share = size / len(aggrs)
        for a in aggrs:
            if share > _free(_aggr(state, a)):
                return _err(f"Aggregate {a} has only {round(_free(_aggr(state, a)))} GB free but needs {round(share)} GB for its share of {name}")
        for a in aggrs:
            _aggr(state, a)["used_gb"] = float(_aggr(state, a).get("used_gb", 0)) + share
        per = max(1, int(p.get("constituents_per_aggregate") or 4))
        state["flexgroups"].append({"name": name, "svm": p["svm"], "aggregates": list(aggrs), "size_gb": size, "used_gb": 0,
                                    "constituents": per * len(aggrs), "state": "online", "created": _now()})
        return {"ok": True, "message": f"FlexGroup {name} created: {per * len(aggrs)} constituents over {', '.join(aggrs)}"}

    if action in ("resize_flexgroup", "offline_flexgroup", "online_flexgroup", "delete_flexgroup"):
        fg = _fg(state, p.get("name") or "")
        if not fg:
            return _err(f"FlexGroup {p.get('name')} not found")
        if action == "offline_flexgroup":
            fg["state"] = "offline"
            return {"ok": True, "message": f"FlexGroup {fg['name']} is offline"}
        if action == "online_flexgroup":
            fg["state"] = "online"
            return {"ok": True, "message": f"FlexGroup {fg['name']} is online"}
        if action == "delete_flexgroup":
            if fg["state"] != "offline":
                return _err("A FlexGroup must be offline before it can be deleted")
            for a, sh in _shares(fg["size_gb"], fg["aggregates"]).items():
                ag = _aggr(state, a)
                if ag:
                    ag["used_gb"] = max(0.0, float(ag.get("used_gb", 0)) - sh)
            state["flexgroups"].remove(fg)
            return {"ok": True, "message": f"FlexGroup {fg['name']} deleted and its space returned"}
        try:
            new = float(p.get("size_gb"))
        except (TypeError, ValueError):
            return _err("A new size in GB is required")
        if new <= 0 or new == fg["size_gb"]:
            return _err("New size must be positive and different from the current size")
        if new < fg["used_gb"]:
            return _err(f"Cannot shrink {fg['name']} below its {fg['used_gb']} GB of data")
        delta = (new - fg["size_gb"]) / len(fg["aggregates"])
        if delta > 0:
            for a in fg["aggregates"]:
                if delta > _free(_aggr(state, a)):
                    return _err(f"Aggregate {a} has only {round(_free(_aggr(state, a)))} GB free; cannot grow {fg['name']} by {round(delta * len(fg['aggregates']))} GB")
        for a in fg["aggregates"]:
            _aggr(state, a)["used_gb"] = max(0.0, float(_aggr(state, a).get("used_gb", 0)) + delta)
        fg["size_gb"] = new
        return {"ok": True, "message": f"FlexGroup {fg['name']} resized to {new:g} GB"}

    # ── S3 ──────────────────────────────────────────────────────────────────
    if action == "create_s3_bucket":
        name, svm_name = (p.get("name") or "").strip(), p.get("svm") or ""
        bad = _running(state, svm_name)
        if bad:
            return _err(bad)
        if "s3" not in (_svm(state, svm_name).get("protocols") or []):
            return _err(f"The S3 server is not enabled on {svm_name} — allow the S3 protocol on the storage VM first")
        if not _BUCKET.match(name) or ".." in name:
            return _err("Bucket name must be 3-63 characters: lowercase letters, digits, dots and hyphens")
        if any(b["name"] == name and b["svm"] == svm_name for b in state["s3_buckets"]):
            return _err(f"Bucket {name} already exists on {svm_name}")
        ag = _aggr(state, p.get("aggregate") or "")
        if not ag:
            return _err(f"Aggregate {p.get('aggregate')} does not exist")
        try:
            cap = float(p.get("capacity_gb"))
        except (TypeError, ValueError):
            return _err("A capacity in GB is required")
        if cap <= 0:
            return _err("Capacity must be greater than 0 GB")
        if cap > _free(ag):
            return _err(f"Aggregate {ag['name']} has only {round(_free(ag))} GB free; a {round(cap)} GB bucket does not fit")
        state["s3_buckets"].append({"name": name, "svm": svm_name, "aggregate": ag["name"], "capacity_gb": cap, "used_gb": 0,
                                    "objects": 0, "versioning": bool(p.get("versioning"))})
        return {"ok": True, "message": f"Bucket {name} created on {svm_name}"}

    if action in ("delete_s3_bucket", "set_s3_versioning", "s3_put_objects"):
        b = next((x for x in state["s3_buckets"] if x["name"] == p.get("name") and (not p.get("svm") or x["svm"] == p["svm"])), None)
        if not b:
            return _err(f"Bucket {p.get('name')} not found")
        if action == "delete_s3_bucket":
            if b["objects"]:
                return _err(f"Bucket {b['name']} still holds {b['objects']} objects — empty it first")
            state["s3_buckets"].remove(b)
            return {"ok": True, "message": f"Bucket {b['name']} deleted"}
        if action == "set_s3_versioning":
            b["versioning"] = bool(p.get("enabled"))
            return {"ok": True, "message": f"Versioning {'enabled' if b['versioning'] else 'suspended'} on {b['name']}"}
        bad = _running(state, b["svm"])
        if bad:
            return _err(f"Upload failed: {bad}")
        try:
            gb, n = float(p.get("gb") or 0), int(p.get("objects") or 0)
        except (TypeError, ValueError):
            return _err("gb and objects must be numbers")
        if gb < 0 or n < 0 or (gb == 0 and n == 0):
            return _err("Enter the objects and/or GB to upload")
        if b["used_gb"] + gb > b["capacity_gb"]:
            return _err(f"Upload failed: bucket {b['name']} is full ({b['used_gb']:g} of {b['capacity_gb']:g} GB used)")
        b["used_gb"] = round(b["used_gb"] + gb, 3)
        b["objects"] += n
        return {"ok": True, "message": f"Uploaded {n} objects ({gb:g} GB) to {b['name']}"}

    # ── SVM-DR ──────────────────────────────────────────────────────────────
    if action == "create_svm_dr":
        src, dst = p.get("source_svm") or "", p.get("dest_svm") or ""
        if src == dst:
            return _err("Source and destination must be different storage VMs")
        for n in (src, dst):
            bad = _running(state, n)
            if bad:
                return _err(bad)
        if not any({x["svm"], x["peer"]} == {src, dst} and "snapmirror" in x.get("applications", []) for x in state.get("svm_peers", [])):
            return _err(f"{src} and {dst} are not peered for snapmirror — create the SVM peer first")
        if any(r["dest_svm"] == dst for r in state["svm_dr"]):
            return _err(f"{dst} is already the destination of an SVM-DR relationship")
        rid = f"svmdr{len(state['svm_dr']) + 1}"
        state["svm_dr"].append({"id": rid, "source_svm": src, "dest_svm": dst, "state": "uninitialized", "lag_sec": None, "last_transfer": "-"})
        return {"ok": True, "message": f"SVM-DR relationship {src} -> {dst} created — initialize it", "id": rid}

    if action in ("svm_dr_initialize", "svm_dr_update", "svm_dr_failover", "svm_dr_resync", "delete_svm_dr"):
        rid = p.get("id") or ""
        rel = next((r for r in state["svm_dr"] if r["id"] == rid), None)
        if not rel:
            return _err("SVM-DR relationship not found")
        if action == "delete_svm_dr":
            if rel["state"] == "snapmirrored":
                return _err("Break the relationship (fail over) before deleting a healthy one")
            state["svm_dr"].remove(rel)
            return {"ok": True, "message": "SVM-DR relationship deleted"}
        if action == "svm_dr_initialize":
            if rel["state"] != "uninitialized":
                return _err(f"Relationship is {rel['state']}, not uninitialized")
            bad = _running(state, rel["source_svm"])
            if bad:
                return _err(f"Initialize failed: {bad}")
            rel.update(state="snapmirrored", lag_sec=0, last_transfer=_now())
            return {"ok": True, "message": f"{rel['dest_svm']} holds a baseline copy of {rel['source_svm']}"}
        if action == "svm_dr_update":
            if rel["state"] != "snapmirrored":
                return _err(f"Only a snapmirrored relationship can be updated (this one is {rel['state']})")
            bad = _running(state, rel["source_svm"])
            if bad:
                return _err(f"Update failed: {bad}")
            rel.update(lag_sec=0, last_transfer=_now())
            return {"ok": True, "message": "Update transferred"}
        if action == "svm_dr_failover":
            if rel["state"] == "uninitialized":
                return _err("Nothing to fail over: the relationship was never initialized")
            if rel["state"] == "broken-off":
                return _err("Already failed over")
            rel["state"] = "broken-off"
            _svm(state, rel["dest_svm"])["dr_active"] = True
            return {"ok": True, "message": f"{rel['dest_svm']} is now the active copy (read-write)"}
        if rel["state"] != "broken-off":
            return _err("Only a failed-over relationship can be resynchronized")
        rel.update(state="snapmirrored", lag_sec=0, last_transfer=_now())
        _svm(state, rel["dest_svm"]).pop("dr_active", None)
        return {"ok": True, "message": f"{rel['dest_svm']} is resynchronized from {rel['source_svm']}"}

    return None
