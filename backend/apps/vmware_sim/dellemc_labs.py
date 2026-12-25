"""Per-lab faults, tasks and graders for the PowerMax simulator.

Each lab is registered under its exact scenario slug. A lab is an ordered list of TASKS (live predicates over the
simulator state, false at the start and true after the lab's own fix) plus CONSTRAINTS (things the learner must not
break). The authoritative grader is "every task done and every constraint holds", so the checklist the learner
sees and the verdict can never disagree, and one lab's fix cannot satisfy another lab (tests enforce it).
All predicates fail CLOSED and say what is still wrong without giving the command away.
"""

from __future__ import annotations

from typing import Callable

from . import dellemc_model as m

Pred = Callable[[dict], tuple[bool, str]]
SEED_VOLUMES = {"0001", "0002", "0003", "0004"}
DB_WWN = "10:00:00:00:c9:aa:bb:02"
STALE_WWN = "10:00:00:00:c9:aa:bb:20"


def _yes(cond: bool, missing: str) -> tuple[bool, str]:
    return (True, "") if cond else (False, missing)


def _sees(state: dict, host: str, vid: str) -> bool:
    return any(x["volume"] == vid for x in m.host_view(state, host)["luns"])


def _discovered(state: dict, host: str, vid: str) -> bool:
    return any(x["volume"] == vid and x["discovered"] for x in m.host_view(state, host)["luns"])


def _logins(state: dict, host: str) -> int:
    h = m.host(state, host)
    return len({p for w in (h or {"initiators": []})["initiators"] for p in m.initiator_logins(state, w)})


def _used_pct(state: dict) -> float:
    return m.srp_stats(state)["used_pct"]


def _blockers(state: dict, host: str) -> str:
    b = m.host_view(state, host)["blockers"]
    return b[0] if b else "nothing blocks it now"


def _srdf(state: dict, name: str = "RDFG-10") -> dict:
    return m.find(state["srdf"], "name", name) or {"state": "?", "link": "?", "pairs": [], "mode": "?"}


def _owed(state: dict) -> float:
    return sum(p["invalids_gb"] for p in _srdf(state)["pairs"])


def _log_has(state: dict, op: str) -> bool:
    return any(e["op"] == op for e in state.get("srdf_log", []))


def _snaps(state: dict, name: str, sg: str = "SG_db_prod") -> list[dict]:
    return [s for s in state["snapshots"] if s["name"] == name and s["storage_group"] == sg]


def _intact(state: dict) -> tuple[bool, str]:
    """The production objects every lab must leave alone unless it is about them."""
    if not (m.sg(state, "SG_web_prod") and m.sg(state, "SG_db_prod")):
        return False, "a production storage group was deleted"
    if not all(m.find(state["masking_views"], "name", n) for n in ("MV_web01",)):
        return False, "MV_web01 was deleted"
    if not _sees(state, "web01", "0001"):
        return False, "web01 lost its LUNs"
    return True, ""


# ── setup helpers ───────────────────────────────────────────────────────────

def _drop_mv(state: dict, name: str) -> None:
    state["masking_views"] = [x for x in state["masking_views"] if x["name"] != name]


def _add_volume(state: dict, vid: str, size: float, alloc: float, sg: str | None = None) -> None:
    state["volumes"].append({"id": vid, "size_gb": size, "allocated_gb": alloc, "storage_group": sg, "status": "Ready", "emulation": "FBA"})
    if sg:
        m.sg(state, sg)["volumes"].append(vid)


def _add_sg(state: dict, name: str, slo: str = "Optimized") -> None:
    state["storage_groups"].append({"name": name, "array": m.ARRAY_ID, "volumes": [], "slo": slo, "compression": False, "host_io_limit": None, "parent": None})


def _forget_scans(state: dict, host: str) -> None:
    state["host_scans"][host] = []


def _snapshot(state: dict, name: str, sg: str, gen: int, alloc: float, created_h: int) -> None:
    state["snapshots"].append({"name": name, "storage_group": sg, "generation": gen, "created": m.now(), "created_h": created_h,
                               "allocated_gb": alloc, "links": [], "restored": False, "expires_h": None})


LABS: dict[str, dict] = {}


def lab(slug: str, setup: Callable[[dict], None], tasks: list[tuple[str, str, str, Pred]], constraints: list[Pred]) -> None:
    LABS[slug] = {"setup": setup, "tasks": tasks, "constraints": constraints}


# 1 ── masking view missing ─────────────────────────────────────────────────

def _s_mv(st):
    _drop_mv(st, "MV_db01")
    _forget_scans(st, "db01")


lab("powermax-masking-broken", _s_mv, [
    ("view", "A masking view binds SG_db_prod, db01 and a port group",
     "Create a masking view that binds storage group SG_db_prod, host db01 and port group PG_db",
     lambda s: _yes(any(x["storage_group"] == "SG_db_prod" and x["host"] == "db01" for x in s["masking_views"]), "no masking view binds SG_db_prod to db01")),
    ("paths", "db01 is given LUN 0003 over two live paths",
     "Check what db01 sees: it should have LUN 0003 with two live paths",
     lambda s: _yes(_sees(s, "db01", "0003") and m.host_view(s, "db01")["paths"] >= 2, f"db01 does not have LUN 0003 on two paths yet: {_blockers(s, 'db01')}")),
    ("rescan", "db01 has discovered the LUN after a rescan",
     "Rescan db01 so it discovers the LUN", lambda s: _yes(_discovered(s, "db01", "0003"), "db01 has not rescanned since the LUN was presented")),
], [lambda s: _yes(not _sees(s, "web01", "0003"), "web01 must not see the database LUN"), _intact])


# 2 ── initiator not logged in (zoning) ─────────────────────────────────────

def _s_zone(st):
    st["zones"] = [z for z in st["zones"] if z["initiator"] != DB_WWN]
    _forget_scans(st, "db01")


lab("dellemc-initiator-not-logged-in", _s_zone, [
    ("zones", "db01's initiator is logged in to both ports of PG_db",
     "Zone db01's initiator to the front-end ports of PG_db so it can log in",
     lambda s: _yes(set(m.find(s["port_groups"], "name", "PG_db")["ports"]) <= {p for w in m.host(s, "db01")["initiators"] for p in m.initiator_logins(s, w)},
                    f"db01 is not logged in to every port of PG_db yet: {_blockers(s, 'db01')}")),
    ("rescan", "db01 has discovered LUN 0003", "Rescan db01", lambda s: _yes(_discovered(s, "db01", "0003"), "db01 has not rescanned yet")),
], [_intact])


# 3 ── front-end ports offline ──────────────────────────────────────────────

def _s_ports(st):
    for pid in ("FA-1D:5", "FA-2D:5"):
        m.find(st["ports"], "id", pid)["status"] = "offline"
    _forget_scans(st, "db01")


lab("dellemc-port-offline", _s_ports, [
    ("ports", "Both front-end ports of PG_db are online",
     "Bring the offline front-end ports of PG_db back online",
     lambda s: _yes(all(m.port_online(s, p) for p in m.find(s["port_groups"], "name", "PG_db")["ports"]), "a port of PG_db is still offline")),
    ("rescan", "db01 has rediscovered LUN 0003 over two paths", "Rescan db01 and confirm its paths",
     lambda s: _yes(_discovered(s, "db01", "0003") and m.host_view(s, "db01")["paths"] >= 2, f"db01 has not rediscovered the LUN on two paths: {_blockers(s, 'db01')}")),
], [_intact, lambda s: _yes(m.find(s["port_groups"], "name", "PG_db") is not None and len(m.find(s["port_groups"], "name", "PG_db")["ports"]) >= 2, "PG_db must keep both ports")])


# 4 ── initiator typed wrong / owned by a stale host ────────────────────────

def _s_wrongwwn(st):
    m.host(st, "db01")["initiators"] = [STALE_WWN]
    st["hosts"].append({"name": "db01_old", "initiators": [DB_WWN], "host_type": "Linux"})
    _forget_scans(st, "db01")


lab("dellemc-initiator-wrong-host", _s_wrongwwn, [
    ("initiator", "db01 holds its real initiator and not the mistyped one",
     "Give db01 its real initiator 10:00:00:00:c9:aa:bb:02 and remove the mistyped one",
     lambda s: _yes(DB_WWN in m.host(s, "db01")["initiators"] and STALE_WWN not in m.host(s, "db01")["initiators"], "db01 does not hold exactly its real initiator yet")),
    ("stale", "No other host still owns that initiator",
     "Clean up the stale host that used to own the initiator",
     lambda s: _yes(not any(DB_WWN in h["initiators"] for h in s["hosts"] if h["name"] != "db01"), "another host still owns the db01 initiator")),
    ("rescan", "db01 has discovered LUN 0003", "Rescan db01", lambda s: _yes(_discovered(s, "db01", "0003"), f"db01 has not discovered the LUN: {_blockers(s, 'db01')}")),
], [_intact])


# 5 ── new volume not in a storage group ────────────────────────────────────

def _s_newvol(st):
    pass


lab("dellemc-new-volume-not-in-sg", _s_newvol, [
    ("group", "Volume 0004 is in SG_db_prod", "Add the finance volume 0004 to storage group SG_db_prod",
     lambda s: _yes("0004" in m.sg(s, "SG_db_prod")["volumes"], "0004 is not in SG_db_prod")),
    ("rescan", "db01 has discovered LUN 0004", "Rescan db01 so it discovers the new LUN",
     lambda s: _yes(_discovered(s, "db01", "0004"), f"db01 has not discovered 0004: {_blockers(s, 'db01')}")),
], [lambda s: _yes(not _sees(s, "web01", "0004"), "web01 must not see the finance volume"),
    lambda s: _yes((m.volume(s, "0004") or {}).get("size_gb") == 250, "volume 0004 must stay 250 GB"), _intact])


# 6 ── SRP nearly full ──────────────────────────────────────────────────────

def _s_srpfull(st):
    m.array(st)["baseline_used_gb"] = 7400
    _add_volume(st, "0005", 150, 140)
    _add_volume(st, "0006", 200, 190)
    for g, a in ((0, 150), (1, 150), (2, 150), (3, 150)):
        _snapshot(st, "web_weekly", "SG_web_prod", g, a, -24 * (g + 1))


def _srp_constraints() -> list[Pred]:
    return [
        lambda s: _yes(all(m.volume(s, v) for v in ("0001", "0002", "0003", "0004")), "a production or reserved volume (0001-0004) was deleted"),
        lambda s: _yes(len(_snaps(s, "db_daily")) == 2, "the db_daily snapshots must be kept"),
        lambda s: _yes(any(x["generation"] == 0 for x in _snaps(s, "web_weekly", "SG_web_prod")), "the newest web_weekly snapshot must be kept"),
        lambda s: _yes(_sees(s, "db01", "0003") and _sees(s, "web01", "0001"), "a host lost its LUNs"),
    ]


lab("dellemc-srp-near-full", _s_srpfull, [
    ("reclaim", "SRP_1 is at most 80% used", "Free space in SRP_1 without touching production data",
     lambda s: _yes(_used_pct(s) <= 80, f"SRP_1 is still {_used_pct(s)}% used")),
    ("write", "A 50 GB write to SG_db_prod succeeds", "Prove the pool can take writes again",
     lambda s: _yes(any(w["storage_group"] == "SG_db_prod" and w["ok"] and w["gb"] >= 50 for w in s.get("write_tests", [])), "no successful 50 GB write to SG_db_prod has been run")),
], _srp_constraints())


# 7 ── subscription limit ───────────────────────────────────────────────────

def _s_sublimit(st):
    m.array(st)["baseline_subscribed_gb"] = 18400
    _add_volume(st, "0005", 600, 0)
    _add_volume(st, "0006", 400, 0)


lab("dellemc-subscription-limit", _s_sublimit, [
    ("group", "SG_finance exists with service level Gold", "Create the storage group SG_finance with service level Gold",
     lambda s: _yes((m.sg(s, "SG_finance") or {}).get("slo") == "Gold", "SG_finance does not exist with service level Gold")),
    ("volume", "SG_finance holds a volume of at least 1000 GB", "Create a 1000 GB volume in SG_finance",
     lambda s: _yes(any(v["size_gb"] >= 1000 for v in m.sg_volumes(s, "SG_finance")), "SG_finance has no 1000 GB volume yet")),
], [lambda s: _yes(m.array(s)["subscription_limit_pct"] <= 250, "the subscription limit may not exceed 250%"),
    lambda s: _yes(all(m.volume(s, v) for v in ("0001", "0002", "0003", "0004")), "a production or reserved volume (0001-0004) was deleted"),
    lambda s: _yes(_used_pct(s) <= 90, "SRP_1 must not be left more than 90% used")])


# 8 ── restore from snapshot after corruption ───────────────────────────────

def _s_restore(st):
    st["snapshots"] = [x for x in st["snapshots"] if x["storage_group"] != "SG_db_prod"]
    for g, h in ((0, 2), (1, -22), (2, -46), (3, -70)):
        _snapshot(st, "db_daily", "SG_db_prod", g, 10, h)
    st["clock_h"] = 3
    st.setdefault("corrupted", {})["SG_db_prod"] = 0
    for v in m.sg_volumes(st, "SG_db_prod"):
        v["data_state"] = "corrupted"


lab("dellemc-snapshot-restore-corruption", _s_restore, [
    ("restore", "The database volume holds clean data again", "Restore SG_db_prod from a snapshot taken BEFORE the corruption",
     lambda s: _yes("SG_db_prod" not in s.get("corrupted", {}) and not any(v.get("data_state") == "corrupted" for v in m.sg_volumes(s, "SG_db_prod")),
                    "the database volume still holds corrupted data")),
    ("session", "The restore session is terminated", "Terminate the restore session once the data is verified",
     lambda s: _yes(not any(x["restored"] for x in s["snapshots"]) and "SG_db_prod" not in s.get("corrupted", {}), "a restore session is still active or the data was never restored")),
], [lambda s: _yes(len(_snaps(s, "db_daily")) == 4, "no db_daily snapshot may be deleted"), _intact])


# 9 ── dev clone with SnapVX link ───────────────────────────────────────────

lab("dellemc-snapvx-dev-clone", lambda st: None, [
    ("snapshot", "A snapshot named dev_refresh exists for SG_db_prod", "Take a snapshot of SG_db_prod named dev_refresh",
     lambda s: _yes(bool(_snaps(s, "dev_refresh")), "there is no dev_refresh snapshot of SG_db_prod")),
    ("target", "SG_db_dev exists with one 500 GB volume", "Create the target storage group SG_db_dev with a 500 GB volume",
     lambda s: _yes(bool(m.sg(s, "SG_db_dev")) and sorted(v["size_gb"] for v in m.sg_volumes(s, "SG_db_dev")) == [500], "SG_db_dev does not hold exactly one 500 GB volume")),
    ("link", "dev_refresh is linked to SG_db_dev", "Link the snapshot to SG_db_dev",
     lambda s: _yes(any(l["target_sg"] == "SG_db_dev" for sn in _snaps(s, "dev_refresh") for l in sn["links"]), "dev_refresh is not linked to SG_db_dev")),
], [lambda s: _yes(not any(x["storage_group"] == "SG_db_dev" and x["host"] == "db01" for x in s["masking_views"]), "the dev copy must not be presented to the production host db01"),
    lambda s: _yes((m.volume(s, "0003") or {}).get("size_gb") == 500 and _sees(s, "db01", "0003"), "production volume 0003 must be untouched"), _intact])


# 10 ── snapshot clean-up with linked targets ───────────────────────────────

def _s_snapclean(st):
    m.array(st)["baseline_used_gb"] = 6400
    _add_volume(st, "0007", 500, 400)
    _add_sg(st, "SG_old_clone")
    m.sg(st, "SG_old_clone")["volumes"].append("0007")
    m.volume(st, "0007")["storage_group"] = "SG_old_clone"
    for g in range(6):
        _snapshot(st, "nightly", "SG_db_prod", g, 220, -24 * (g + 1))
    st["snapshots"][-1]["links"] = [{"target_sg": "SG_old_clone", "mode": "NoCopy", "linked_h": -100}]


lab("dellemc-snapshot-cleanup-linked", _s_snapclean, [
    ("unlink", "No snapshot of SG_db_prod is linked any more", "Unlink the old clone from its snapshot",
     lambda s: _yes(not any(sn["links"] for sn in s["snapshots"] if sn["storage_group"] == "SG_db_prod"), "a snapshot is still linked to SG_old_clone")),
    ("terminate", "The newest two nightly snapshots are kept and SRP_1 is at most 80% used", "Terminate old nightly generations until the pool is back under 80%",
     lambda s: _yes({0, 1} <= {x["generation"] for x in _snaps(s, "nightly")} and _used_pct(s) <= 80, f"SRP_1 is {_used_pct(s)}% used or a newest nightly snapshot is gone")),
], [lambda s: _yes(len(_snaps(s, "db_daily")) == 2, "the db_daily snapshots must be kept"), _intact])


# 11-13 ── SRDF ────────────────────────────────────────────────────────────

def _s_suspended(st):
    g = _srdf(st)
    g["state"] = "Suspended"
    g["pairs"][0]["invalids_gb"] = 180


def _no_split_failover(s):
    return _yes(not (_log_has(s, "failover") or _log_has(s, "split")), "the group must not be failed over or split for this fix")


lab("dellemc-srdf-suspended-resume", _s_suspended, [
    ("resume", "The SRDF group is resumed", "Resume the suspended SRDF group",
     lambda s: _yes(_log_has(s, "resume"), f"RDFG-10 is {_srdf(s)['state']}")),
    ("sync", "RDFG-10 is Consistent with nothing left to copy", "Let the copy finish",
     lambda s: _yes(_srdf(s)["state"] == "Consistent" and _owed(s) == 0, f"RDFG-10 is {_srdf(s)['state']} with {_owed(s):g} GB still to copy")),
], [_no_split_failover, _intact])


def _s_linkdown(st):
    g = _srdf(st)
    g["link"] = "offline"
    g["state"] = "Partitioned"
    g["pairs"][0]["invalids_gb"] = 120


lab("dellemc-srdf-link-down", _s_linkdown, [
    ("link", "The RDF link is online", "Repair the RDF link",
     lambda s: _yes(_srdf(s)["link"] == "online", "the RDF link is still offline")),
    ("resume", "The group is resumed", "Resume replication once the link is back",
     lambda s: _yes(_log_has(s, "resume"), f"RDFG-10 is {_srdf(s)['state']}")),
    ("sync", "RDFG-10 is Consistent with nothing left to copy", "Let the copy finish",
     lambda s: _yes(_srdf(s)["state"] == "Consistent" and _owed(s) == 0, f"RDFG-10 is {_srdf(s)['state']} with {_owed(s):g} GB still to copy")),
], [_no_split_failover, _intact])


lab("dellemc-srdf-dr-failover-drill", lambda st: None, [
    ("failover", "RDFG-10 was failed over with R2 write enabled", "Fail RDFG-10 over to the DR site",
     lambda s: _yes(any(e["op"] == "failover" and e["r2_writable"] for e in s.get("srdf_log", [])), "RDFG-10 has not been failed over")),
    ("dr", "dr01 sees a writable copy of the database LUN while failed over", "Confirm at the DR site that dr01 sees the database LUN as writable",
     lambda s: _yes(any(e["op"] == "failover" and e["r2_writable"] for e in s.get("srdf_log", [])) and _srdf(s)["state"] != "?"
                    and bool(m.remote_host_view(s, "dr01")["luns"]), "dr01 does not see the database copy")),
    ("failback", "RDFG-10 was failed back", "Fail back to production",
     lambda s: _yes(_log_has(s, "failback"), "RDFG-10 has not been failed back")),
    ("sync", "RDFG-10 is Consistent again", "Let the copy finish",
     lambda s: _yes(_log_has(s, "failback") and _srdf(s)["state"] == "Consistent" and _owed(s) == 0, f"RDFG-10 is {_srdf(s)['state']}")),
], [lambda s: _yes(_srdf(s)["link"] == "online", "the RDF link must be online at the end"), _intact])


# 14 ── noisy neighbour: host I/O limit ─────────────────────────────────────

def _s_noisy(st):
    _add_sg(st, "SG_batch", "Bronze")
    _add_volume(st, "0008", 300, 100, "SG_batch")
    st["workloads"]["SG_batch"] = 55000


lab("dellemc-host-io-limit-noisy-neighbor", _s_noisy, [
    ("limit", "SG_batch has a host I/O limit that still lets it run", "Cap the batch storage group without stopping it",
     lambda s: _yes(bool((m.sg(s, "SG_batch") or {}).get("host_io_limit")) and 5000 <= m.sg(s, "SG_batch")["host_io_limit"] <= 40000,
                    "SG_batch has no sensible host I/O limit (between 5000 and 40000 IOPS)")),
    ("latency", "SG_db_prod meets its service-level response time", "Check the database latency against its service level",
     lambda s: _yes(m.performance(s)["storage_groups"]["SG_db_prod"]["meets_slo"], f"SG_db_prod latency is {m.performance(s)['storage_groups']['SG_db_prod']['latency_ms']} ms")),
], [lambda s: _yes(not (m.sg(s, "SG_db_prod") or {}).get("host_io_limit") and not (m.sg(s, "SG_web_prod") or {}).get("host_io_limit"), "do not throttle the production groups"),
    lambda s: _yes(m.sg(s, "SG_batch") is not None, "the batch storage group must keep running"), _intact])


# 15 ── wrong service level ─────────────────────────────────────────────────

lab("dellemc-slo-misassigned", lambda st: m.sg(st, "SG_db_prod").update(slo="Bronze"), [
    ("slo", "SG_db_prod meets a 1 ms response-time requirement", "Give the database a service level that meets its 1 ms requirement",
     lambda s: _yes(m.performance(s)["storage_groups"]["SG_db_prod"]["latency_ms"] <= 1.2, f"SG_db_prod is on {m.sg(s, 'SG_db_prod')['slo']} with {m.performance(s)['storage_groups']['SG_db_prod']['latency_ms']} ms")),
    ("proof", "A 20 GB write to SG_db_prod succeeds at the new service level", "Prove the change with a 20 GB write to the database storage group",
     lambda s: _yes(any(w["storage_group"] == "SG_db_prod" and w["ok"] and w["gb"] >= 20 for w in s.get("write_tests", [])), "no successful 20 GB write to SG_db_prod has been run")),
], [lambda s: _yes(m.sg(s, "SG_web_prod")["slo"] == "Diamond", "SG_web_prod must stay Diamond"), _intact])


# 16 ── expand an SRDF-protected volume ─────────────────────────────────────

def _s_expand(st):
    g = _srdf(st)
    g["state"] = "Suspended"
    g["pairs"][0]["invalids_gb"] = 40


lab("dellemc-expand-srdf-volume", _s_expand, [
    ("sync", "RDFG-10 is Consistent with nothing left to copy", "Get the group healthy so the volume can be expanded",
     lambda s: _yes(_srdf(s)["state"] == "Consistent" and _owed(s) == 0, f"RDFG-10 is {_srdf(s)['state']}")),
    ("expand", "Volume 0003 and its remote copy are 800 GB", "Expand volume 0003 to 800 GB",
     lambda s: _yes((m.volume(s, "0003") or {}).get("size_gb") == 800 and any(r["id"] == "0A03" and r["size_gb"] == 800 for r in s["remote"]["volumes"]),
                    "0003 and its remote copy are not both 800 GB")),
], [_no_split_failover, _intact])


# 17 ── least privilege ─────────────────────────────────────────────────────

def _s_rbac(st):
    st["users"] += [{"name": "contractor_jo", "role": "Admin", "locked": False}, {"name": "legacy_svc", "role": "Admin", "locked": False}]


lab("dellemc-rbac-least-privilege", _s_rbac, [
    ("jo", "contractor_jo is read-only", "Reduce contractor_jo to the Monitor role",
     lambda s: _yes((m.find(s["users"], "name", "contractor_jo") or {}).get("role") == "Monitor", "contractor_jo still has more than read access")),
    ("svc", "legacy_svc is locked or gone", "Lock the unused service account legacy_svc",
     lambda s: _yes((m.find(s["users"], "name", "legacy_svc") or {"locked": True})["locked"], "legacy_svc can still sign in")),
], [lambda s: _yes(any(u["role"] == "Admin" and not u["locked"] for u in s["users"]), "at least one active Admin must remain"),
    lambda s: _yes(s["session"].get("user") == "admin" and s["session"].get("role") == "Admin", "end the lab signed in as admin")])


# 18 ── compression ─────────────────────────────────────────────────────────

def _s_compress(st):
    m.array(st)["baseline_used_gb"] = 7700
    for vid, alloc in (("0001", 90), ("0002", 190), ("0003", 480)):
        m.volume(st, vid)["allocated_gb"] = alloc


lab("dellemc-compression-capacity", _s_compress, [
    ("compress", "Compression is on for both production storage groups", "Turn on compression for the production storage groups",
     lambda s: _yes(m.sg(s, "SG_web_prod")["compression"] and m.sg(s, "SG_db_prod")["compression"], "compression is not on for both SG_web_prod and SG_db_prod")),
    ("capacity", "SRP_1 is at most 80% used", "Confirm the pool is below 80%",
     lambda s: _yes(_used_pct(s) <= 80, f"SRP_1 is still {_used_pct(s)}% used")),
], [lambda s: _yes(all(m.volume(s, v) for v in ("0001", "0002", "0003", "0004")), "no volume may be deleted"),
    lambda s: _yes(len(_snaps(s, "db_daily")) == 2, "no snapshot may be deleted"), _intact])


# 19 ── decommission a storage group in a masking view ──────────────────────

def _s_decom(st):
    _add_sg(st, "SG_legacy", "Silver")
    _add_volume(st, "00B1", 100, 40, "SG_legacy")
    _add_volume(st, "00B2", 100, 30, "SG_legacy")
    st["hosts"].append({"name": "legacy01", "initiators": ["10:00:00:00:c9:aa:bb:55"], "host_type": "Linux"})
    st["masking_views"].append({"name": "MV_legacy", "storage_group": "SG_legacy", "host": "legacy01", "port_group": "PG_web"})
    _snapshot(st, "legacy_daily", "SG_legacy", 0, 8, -10)


lab("dellemc-decommission-storage-group", _s_decom, [
    ("view", "MV_legacy is gone", "Remove the legacy masking view",
     lambda s: _yes(not m.find(s["masking_views"], "name", "MV_legacy"), "MV_legacy still exists")),
    ("snap", "The legacy snapshots are terminated", "Terminate the legacy snapshots",
     lambda s: _yes(not any(x["storage_group"] == "SG_legacy" for x in s["snapshots"]), "SG_legacy still has snapshots")),
    ("group", "SG_legacy is deleted", "Delete the legacy storage group",
     lambda s: _yes(not m.sg(s, "SG_legacy"), "SG_legacy still exists")),
    ("volumes", "Volumes 00B1 and 00B2 are deleted", "Delete the legacy volumes to return their space",
     lambda s: _yes(not m.volume(s, "00B1") and not m.volume(s, "00B2"), "a legacy volume still exists")),
], [lambda s: _yes(all(m.volume(s, v) for v in ("0001", "0002", "0003", "0004")), "a production or reserved volume was deleted"),
    lambda s: _yes(_sees(s, "db01", "0003"), "db01 lost its LUN"), _intact])


# 20 ── single path ─────────────────────────────────────────────────────────

def _s_singlepath(st):
    m.find(st["port_groups"], "name", "PG_db")["ports"] = ["FA-1D:5"]
    st["zones"] = [z for z in st["zones"] if z["name"] != "z_db01_2D5"]


lab("dellemc-single-path-redundancy", _s_singlepath, [
    ("ports", "PG_db has ports on two different directors", "Add a second front-end port on another director to PG_db",
     lambda s: _yes(len({p.split(":")[0] for p in m.find(s["port_groups"], "name", "PG_db")["ports"]}) >= 2, "PG_db has ports on only one director")),
    ("zone", "db01 is logged in on two paths", "Zone db01 to the new port",
     lambda s: _yes(m.host_view(s, "db01")["paths"] >= 2, f"db01 has {m.host_view(s, 'db01')['paths']} live path(s)")),
], [lambda s: _yes(_sees(s, "db01", "0003"), "db01 must keep seeing its LUN"), _intact])


# ── registry API ────────────────────────────────────────────────────────────

def setup_lab(state: dict, slug: str) -> bool:
    entry = LABS.get((slug or "").lower())
    if not entry:
        return False
    entry["setup"](state)
    return True


def _evaluate(entry: dict, state: dict) -> tuple[bool, str]:
    for _tid, _out, _do, pred in entry["tasks"]:
        ok, why = pred(state)
        if not ok:
            return False, why
    for cons in entry["constraints"]:
        ok, why = cons(state)
        if not ok:
            return False, why
    return True, "Dell EMC lab objectives met"


def validate_lab(state: dict, slug: str) -> tuple[bool, str] | None:
    entry = LABS.get((slug or "").lower())
    if not entry:
        return None
    try:
        return _evaluate(entry, state)
    except Exception as exc:  # fail closed on a malformed state
        return False, f"could not evaluate this lab ({exc.__class__.__name__})"


from . import dellemc_xt_labs as _xt  # noqa: E402  (cross-technology labs register after the registry exists)

for _slug, _entry in _xt.LABS.items():
    LABS[_slug] = _entry

from . import dellemc_platform_labs as _pl  # noqa: E402

for _slug, _entry in _pl.LABS.items():
    LABS[_slug] = _entry

from . import practice_composites as _pc  # noqa: E402

_pc.dellemc()
