"""Labs for the Data Domain, PowerStore, VxRail and iDRAC consoles (graded on their live state, fail-closed)."""

from __future__ import annotations

from . import dellemc_model as m
from . import dellemc_platforms as pf

yes = lambda c, why: (True, "") if c else (False, why)  # noqa: E731


def _dd(s):
    return s["dd"]


def _sees(s: dict, host: str, vol: str) -> bool:
    return vol in pf.ps_visibility(s, host)


# ── Data Domain: cleaning ───────────────────────────────────────────────────

def _s_ddclean(st):
    pf.ensure(st)
    st["dd"]["baseline_gb"] = 70000.0
    st["dd"]["reclaimable_gb"] = 10000.0


def _ddpct(s):
    return pf.dd_stats(s)["used_pct"]


# ── Data Domain: quota ──────────────────────────────────────────────────────

def _s_ddquota(st):
    pf.ensure(st)
    pf.m.find(st["dd"]["mtrees"], "name", "/data/col1/backup")["quota_gb"] = 95000.0


def _backup(s):
    return m.find(s["dd"]["mtrees"], "name", "/data/col1/backup")


def _wrote(s, mtree: str, gb: float) -> bool:
    return any(w["mtree"] == mtree and w["gb"] >= gb for w in s["dd"].get("write_log", []))


# ── PowerStore ──────────────────────────────────────────────────────────────

def _s_psvis(st):
    pf.ensure(st)


def _s_pspol(st):
    pf.ensure(st)
    m.find(st["ps"]["volumes"], "name", "vol_orders")["policy"] = None


def _snaps(s, vol):
    return [x for x in s["ps"]["snapshots"] if x["volume"] == vol and x["source"] == "Gold"]


# ── VxRail ──────────────────────────────────────────────────────────────────

def _s_vx(st):
    pf.ensure(st)
    n = m.find(st["vx"]["nodes"], "name", "vxrail-node-03")
    n["state"], n["disks_ok"] = "degraded", False


def _vx_repaired(s):
    vx = s["vx"]
    return all(n["state"] == "ok" and n["disks_ok"] for n in vx["nodes"]) and vx["resync_gb"] == 0


# ── iDRAC ───────────────────────────────────────────────────────────────────

def _s_idrac(st):
    pf.ensure(st)
    d = st["idrac"]
    d["load_pct"] = 90
    for name in ("Fan3", "Fan4"):
        f = m.find(d["fans"], "name", name)
        f.update(state="failed", rpm=0)
        d["sel"].insert(0, {"time": m.now(), "sev": "CRITICAL", "msg": f"{name} failed"})


def _s_ddfs(st):
    pf.ensure(st)
    st["dd"]["filesys"].update(status="disabled", boost_sessions=0)
    st["dd"]["baseline_gb"] = 20000.0


def _s_post(st):
    pf.ensure(st)
    d = st["idrac"]
    f = m.find(d["fans"], "name", "Fan2")
    f.update(state="failed", rpm=0)
    d["post"] = "complete with warnings"
    d["boot_epoch"] = 2
    d["sel"].insert(0, {"time": m.now(), "sev": "WARNING", "msg": "POST complete with warnings (boot 2): Fan2 not spinning"})


# ── PowerStore: restore and thin clone ─────────────────────────────────────

def _s_psrestore(st):
    pf.ensure(st)
    st["clock_h"] = 10
    vol = m.find(st["ps"]["volumes"], "name", "vol_orders")
    vol["corrupted_at_h"] = 8
    for hour in (-2, 4, 10):
        st["ps"]["snapshots"].insert(0, {"volume": "vol_orders", "name": f"gold-{hour}", "created_h": hour, "source": "Gold", "clean": hour < 8})
    st["ps"]["last_snap_h"]["vol_orders"] = 10


def _psvol(s, name):
    return m.find(s["ps"]["volumes"], "name", name)


def _ps_clean(s):
    v = _psvol(s, "vol_orders")
    return bool(v) and v.get("corrupted_at_h") is None and bool(v.get("restored_from"))


def _kept_damaged(s):
    return any(x["volume"] == "vol_orders" and x["source"] == "restore-backup" and not x.get("clean", True) for x in s["ps"]["snapshots"])


def _dev_clone(s):
    v = _psvol(s, "vol_orders_dev")
    return bool(v) and v.get("clone_of") == "vol_orders"


# ── Data Domain: MTree replication ──────────────────────────────────────────

def _repl(s):
    return m.find(s["dd"].get("replication", []), "source", "/data/col1/backup")


LABS = {
    "dellemc-ps-restore-corrupted-volume": {"setup": _s_psrestore, "tasks": [
        ("restore", "vol_orders holds the data from before the bad batch job", "Restore vol_orders from the newest snapshot taken before simulated hour 8",
         lambda s: yes(_ps_clean(s), "vol_orders still holds the damaged data")),
        ("evidence", "A copy of the damaged state is kept for the investigation", "Keep the backup snapshot that the restore dialog offers",
         lambda s: yes(_kept_damaged(s), "there is no snapshot of the damaged state taken by a restore")),
    ], "constraints": [lambda s: yes(sum(1 for x in s["ps"]["snapshots"] if x["volume"] == "vol_orders" and x["source"] == "Gold") >= 3, "the Gold snapshots must be kept"),
                       lambda s: yes(_sees(s, "ps-app01", "vol_orders"), "ps-app01 must keep vol_orders")]},
    "dellemc-ps-dev-thin-clone": {"setup": _s_psvis, "tasks": [
        ("clone", "A thin clone of vol_orders named vol_orders_dev exists", "Create a thin clone of vol_orders called vol_orders_dev",
         lambda s: yes(_dev_clone(s), "there is no thin clone of vol_orders called vol_orders_dev")),
        ("visible", "ps-app02 sees vol_orders_dev", "Register ps-app02's iSCSI name iqn.1994-05.com.redhat:psapp02 and map the clone to it",
         lambda s: yes(_dev_clone(s) and _sees(s, "ps-app02", "vol_orders_dev"), "ps-app02 does not see vol_orders_dev yet")),
    ], "constraints": [lambda s: yes("ps-app02" not in _psvol(s, "vol_orders")["mapped"], "ps-app02 must never be given the production volume"),
                       lambda s: yes(_sees(s, "ps-app01", "vol_orders"), "ps-app01 must keep vol_orders"),
                       lambda s: yes(not _psvol(s, "vol_orders_dev") or "ps-app01" not in _psvol(s, "vol_orders_dev")["mapped"], "the copy must not be given to the production host ps-app01")]},
    "dellemc-dd-replication-missing": {"setup": lambda st: pf.ensure(st), "tasks": [
        ("context", "The backup MTree has a replication context to dd9400-dr", "Add MTree replication from /data/col1/backup to mtree://dd9400-dr/data/col1/backup",
         lambda s: yes(bool(_repl(s)), "/data/col1/backup has no replication context")),
        ("initialize", "The first copy has been started", "Initialize the replication context",
         lambda s: yes(bool(_repl(s)) and _repl(s)["status"] != "uninitialized", "the context has not been initialized, so nothing is copied")),
        ("synced", "Nothing is left to send to dd9400-dr", "Let simulated time pass until the copy finishes",
         lambda s: yes(bool(_repl(s)) and _repl(s)["status"] == "normal" and _repl(s)["remaining_gb"] == 0,
                       f"{_repl(s)['remaining_gb']:g} GB is still to be copied" if _repl(s) else "no replication context exists")),
    ], "constraints": [lambda s: yes(m.find(_dd(s)["mtrees"], "name", "/data/col1/archive")["lock"]["mode"] == "compliance", "the archive compliance lock must stay"),
                       lambda s: yes(len(_dd(s)["mtrees"]) == 2, "no MTree may be deleted or recreated")]},
    "dellemc-idrac-post-fan-cycle": {"setup": _s_post, "tasks": [
        ("fan", "Fan2 is replaced and every fan is healthy", "Replace the failed fan in the iDRAC fan table",
         lambda s: yes(not pf.idrac_status(s)["bad_fans"], "Fan2 is still failed")),
        ("cycle", "The server has been power-cycled since the repair", "Power-cycle the server so it boots with the new fan",
         lambda s: yes(not pf.idrac_status(s)["bad_fans"] and s["idrac"]["boot_epoch"] >= 3, "the server has not booted since the repair")),
        ("post", "POST completes cleanly", "Confirm the POST result on the iDRAC overview",
         lambda s: yes(s["idrac"]["power"] == "On" and s["idrac"]["post"] == "complete" and s["idrac"]["boot_epoch"] >= 3,
                       f"POST is '{s['idrac']['post']}'")),
    ], "constraints": [lambda s: yes(all(f["state"] == "ok" for f in s["idrac"]["fans"]) and s["idrac"]["power"] == "On", "the server must end up on with healthy fans"),
                       lambda s: yes(len(s["idrac"]["sel"]) >= 2, "do not clear the event log: the audit trail must stay")]},
    "dellemc-dd-filesys-disabled": {"setup": _s_ddfs, "tasks": [
        ("enable", "The Data Domain filesystem is enabled", "Enable the filesystem from the Data Domain page",
         lambda s: yes(_dd(s)["filesys"]["status"] == "enabled", "the filesystem is still disabled")),
        ("write", "A 200 GB backup write succeeds", "Run a 200 GB write to the backup MTree",
         lambda s: yes(_dd(s)["filesys"]["status"] == "enabled" and _wrote(s, "/data/col1/backup", 200), "no 200 GB write to /data/col1/backup has succeeded")),
    ], "constraints": [lambda s: yes(m.find(_dd(s)["mtrees"], "name", "/data/col1/archive")["lock"]["mode"] == "compliance", "the archive compliance lock must stay"),
                       lambda s: yes(len(_dd(s)["mtrees"]) == 2, "no MTree may be deleted or recreated")]},
    "dellemc-dd-capacity-cleaning": {"setup": _s_ddclean, "tasks": [
        ("capacity", "The Data Domain filesystem is at most 80% used", "Expire data you no longer need and run cleaning until the filesystem is under 80%",
         lambda s: yes(_ddpct(s) <= 80, f"the filesystem is {_ddpct(s)}% used with {pf.dd_stats(s)['reclaimable_gb']:g} GB waiting for cleaning")),
        ("clean", "No deleted data is left waiting for cleaning", "Run cleaning so deleted data is actually returned",
         lambda s: yes(_dd(s)["reclaimable_gb"] == 0, f"{_dd(s)['reclaimable_gb']:g} GB is deleted but not yet cleaned")),
        ("write", "A 500 GB backup write succeeds", "Prove the system takes backups again with a 500 GB write",
         lambda s: yes(_wrote(s, "/data/col1/backup", 500), "no 500 GB write to /data/col1/backup has succeeded")),
    ], "constraints": [lambda s: yes(any(f["path"] == "ledger-2026.tar" for f in _dd(s)["files"]), "the locked archive file must not be touched"),
                       lambda s: yes(m.find(_dd(s)["mtrees"], "name", "/data/col1/archive")["logical_gb"] == 40000.0, "the compliance archive must keep its data")]},
    "dellemc-dd-quota-exceeded": {"setup": _s_ddquota, "tasks": [
        ("quota", "The backup MTree quota allows the nightly 10 TB job", "Raise the /data/col1/backup quota so a 10 TB job fits",
         lambda s: yes((_backup(s)["quota_gb"] is None) or _backup(s)["quota_gb"] >= _backup(s)["logical_gb"] + 10000, f"quota is {_backup(s)['quota_gb']:g} GB with {_backup(s)['logical_gb']:g} GB stored")),
        ("write", "The 10 TB backup write succeeds", "Run the 10 TB backup write",
         lambda s: yes(_wrote(s, "/data/col1/backup", 10000), "no 10 TB write to /data/col1/backup has succeeded")),
    ], "constraints": [lambda s: yes(m.find(_dd(s)["mtrees"], "name", "/data/col1/archive")["lock"]["mode"] == "compliance", "the archive compliance lock must stay"),
                       lambda s: yes(pf.dd_stats(s)["used_pct"] <= 90, "the filesystem must not be left over 90% used")]},
    "dellemc-ps-volume-not-visible": {"setup": _s_psvis, "tasks": [
        ("initiator", "ps-app02 has an initiator registered", "Register ps-app02's iSCSI name iqn.1994-05.com.redhat:psapp02",
         lambda s: yes(bool(m.find(s["ps"]["hosts"], "name", "ps-app02")["initiators"]), "ps-app02 has no initiator, so it cannot log in")),
        ("map", "vol_reports is visible to ps-app02", "Map vol_reports to ps-app02",
         lambda s: yes(_sees(s, "ps-app02", "vol_reports"), "ps-app02 does not see vol_reports yet")),
    ], "constraints": [lambda s: yes("ps-app01" not in m.find(s["ps"]["volumes"], "name", "vol_reports")["mapped"], "vol_reports must not be shared with ps-app01"),
                       lambda s: yes(_sees(s, "ps-app01", "vol_orders"), "ps-app01 must keep vol_orders")]},
    "dellemc-ps-protection-policy": {"setup": _s_pspol, "tasks": [
        ("policy", "vol_orders and vol_reports are both protected by Gold", "Attach the Gold protection policy to both volumes",
         lambda s: yes(all(m.find(s["ps"]["volumes"], "name", v)["policy"] == "Gold" for v in ("vol_orders", "vol_reports")), "a volume is not protected by Gold")),
        ("snapshots", "Gold has produced at least two snapshots of each volume", "Let time pass and confirm the policy creates snapshots",
         lambda s: yes(all(len(_snaps(s, v)) >= 2 for v in ("vol_orders", "vol_reports")), "fewer than two Gold snapshots exist for a volume")),
    ], "constraints": [lambda s: yes(m.find(s["ps"]["policies"], "name", "Gold") == {"name": "Gold", "interval_h": 6, "keep": 8}, "the Gold policy must not be changed")]},
    "dellemc-vx-upgrade-precheck-fails": {"setup": _s_vx, "tasks": [
        ("repair", "Every node is healthy and vSAN has finished rebuilding", "Replace the failed disk and let vSAN finish rebuilding",
         lambda s: yes(_vx_repaired(s), f"the cluster is not healthy: {(pf.vx_precheck(s) or ['unknown'])[0]}")),
        ("precheck", "The LCM precheck has passed", "Run the LCM precheck and confirm it passes",
         lambda s: yes(any(e["event"] == "precheck" and e["result"] == "passed" for e in s["vx"]["lcm"]["log"]), "no passing LCM precheck has been run")),
        ("upgrade", "All four nodes are at 8.0.310", "Start the rolling upgrade and let it finish",
         lambda s: yes(all(n["version"] == s["vx"]["bundle"] for n in s["vx"]["nodes"]) and s["vx"]["lcm"]["status"] == "Idle", f"upgrade status is {s['vx']['lcm']['status']}")),
    ], "constraints": []},
    "dellemc-idrac-fan-failure-thermal": {"setup": _s_idrac, "tasks": [
        ("fans", "Every fan is healthy and the CPU is below its throttle point", "Replace the failed fans",
         lambda s: yes(not pf.idrac_status(s)["bad_fans"] and not pf.idrac_status(s)["throttling"], f"failed fans: {', '.join(pf.idrac_status(s)['bad_fans']) or 'none'}; CPU {pf.idrac_status(s)['cpu_temp_c']} C")),
        ("sel", "The system event log has been cleared after the repair", "Clear the system event log once the fans are replaced",
         lambda s: yes(not pf.idrac_status(s)["bad_fans"] and any("cleared" in e["msg"] for e in s["idrac"]["sel"])
                       and not any(e["sev"] in ("CRITICAL", "WARNING") for e in s["idrac"]["sel"]), "the event log still holds the fault entries")),
    ], "constraints": [lambda s: yes(s["idrac"]["power"] == "On", "the server must stay powered on")]},
}


TITLES = {
    "dellemc-ps-restore-corrupted-volume": "A Batch Job Damaged the Orders Database Volume",
    "dellemc-ps-dev-thin-clone": "Developers Need a Writable Copy of vol_orders",
    "dellemc-dd-replication-missing": "The Backups Have No Second Copy",
    "dellemc-idrac-post-fan-cycle": "esxi-01 Rebooted but iDRAC Still Reports POST Warnings",
    "dellemc-dd-filesys-disabled": "Every Backup to the Data Domain Fails After Maintenance",
    "dellemc-dd-capacity-cleaning": "The Data Domain Is at 93% and Backups Are About to Fail",
    "dellemc-dd-quota-exceeded": "Nightly Backups Fail With 'Quota Exceeded'",
    "dellemc-ps-volume-not-visible": "ps-app02 Cannot See Its New PowerStore Volume",
    "dellemc-ps-protection-policy": "Two PowerStore Volumes Have No Snapshots",
    "dellemc-vx-upgrade-precheck-fails": "The VxRail Upgrade Will Not Start",
    "dellemc-idrac-fan-failure-thermal": "esxi-01 Is Throttling and iDRAC Shows Critical",
}
SYMPTOMS = {
    "dellemc-ps-restore-corrupted-volume": "A batch job started at simulated hour 8 and overwrote order records. The application team reports wrong totals on vol_orders; the volume itself is online and mapped to ps-app01.",
    "dellemc-ps-dev-thin-clone": "Developers ask for a copy of the production orders data on ps-app02 to reproduce a defect. They must not touch the production volume, and ps-app02 has no storage today.",
    "dellemc-dd-replication-missing": "A DR audit found that /data/col1/backup exists only on the production Data Domain. The DR system dd9400-dr is reachable but holds none of the backups.",
    "dellemc-idrac-post-fan-cycle": "After last night's reboot esxi-01 reports POST 'complete with warnings'. The iDRAC event log says Fan2 is not spinning.",
    "dellemc-dd-filesys-disabled": "Since a maintenance window the backup application gets 'filesystem unavailable' on every write, although the array is healthy and has free capacity.",
    "dellemc-dd-capacity-cleaning": "The Data Domain filesystem reports 93% used. Backup admins deleted old data last week but the space never came back, and the nightly job is close to failing.",
    "dellemc-dd-quota-exceeded": "The nightly 10 TB backup to /data/col1/backup fails with 'quota exceeded' although the system still has plenty of free space.",
    "dellemc-ps-volume-not-visible": "The application team mapped vol_reports to ps-app02, but the host reports no new disk.",
    "dellemc-ps-protection-policy": "The audit tool reports vol_orders and vol_reports have no snapshots in the last 24 hours. The Gold policy exists.",
    "dellemc-vx-upgrade-precheck-fails": "Starting the LCM upgrade to 8.0.310 is refused. vxrail-node-03 shows a warning and a capacity disk alert.",
    "dellemc-idrac-fan-failure-thermal": "esxi-01's CPU temperature is far above normal and the host is throttling. The iDRAC health is Critical and its event log has fan entries.",
}
OBJECTIVES = {
    "dellemc-ps-restore-corrupted-volume": "vol_orders holds its pre-damage data, the damaged state is still available to investigators and ps-app01 keeps the volume.",
    "dellemc-ps-dev-thin-clone": "ps-app02 works on its own thin clone of vol_orders while the production volume stays with ps-app01 alone.",
    "dellemc-dd-replication-missing": "dd9400-dr holds a complete replica of the backup MTree with the archive untouched.",
    "dellemc-idrac-post-fan-cycle": "esxi-01 runs with all fans healthy and has booted since the repair with a clean POST, event log intact.",
    "dellemc-dd-filesys-disabled": "The filesystem is enabled and a 200 GB backup write succeeds with the archive untouched.",
    "dellemc-dd-capacity-cleaning": "The filesystem is at most 80% used with the locked archive untouched and a 500 GB backup succeeding.",
    "dellemc-dd-quota-exceeded": "The 10 TB nightly backup succeeds with the archive lock intact.",
    "dellemc-ps-volume-not-visible": "ps-app02 sees vol_reports and ps-app01 still sees only its own volume.",
    "dellemc-ps-protection-policy": "Both volumes are protected by Gold and the policy has produced snapshots.",
    "dellemc-vx-upgrade-precheck-fails": "All four VxRail nodes are at 8.0.310.",
    "dellemc-idrac-fan-failure-thermal": "esxi-01 runs below its throttle temperature with healthy fans and a clean event log.",
}
