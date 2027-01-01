"""HPC (Slurm and InfiniBand) and open storage (Ceph and ZFS) tracks."""
from __future__ import annotations

from .kit import command, fail, install, mk, ok, opt, world

SLURM_LIMITS = ["sinfo, squeue, scontrol, sbatch-style job limits, ibstat, ibportstate and the opensm service are modelled; no jobs run."]


def _slurm(state, nodes, jobs, parts):
    install(state, "slurm", {"nodes": nodes, "jobs": jobs, "parts": parts}, bins=("sinfo", "squeue", "scontrol"))


def _node(st="idle", reason="", gpus=8):
    return {"state": st, "reason": reason, "gpus": gpus}


def _reason(w, j):
    p = w["parts"][j["partition"]]
    if j["state"] == "RUNNING":
        return j["nodes"]
    if p["state"] != "UP":
        return "(PartitionDown)"
    if j["minutes"] > p["maxtime"]:
        return "(PartitionTimeLimit)"
    usable = [n for n in p["nodes"] if w["nodes"][n]["state"] == "idle"]
    return "(Resources)" if len(usable) < j["need"] else "(None)"


def _schedule(w):
    for j in w["jobs"].values():
        if j["state"] == "PENDING" and _reason(w, j) == "(None)":
            chosen = [n for n in w["parts"][j["partition"]]["nodes"] if w["nodes"][n]["state"] == "idle"][:j["need"]]
            for n in chosen:
                w["nodes"][n]["state"] = "allocated"
            j.update(state="RUNNING", nodes=",".join(chosen))


@command("sinfo", "slurm")
def sinfo(state, w, a):
    if "-R" in a:
        return ok("REASON\tNODELIST\n" + "\n".join(f"{n['reason']}\t{k}" for k, n in w["nodes"].items() if n["reason"]))
    rows = [f"{p}{'*' if p == 'gpu' else ''}\t{v['state'].lower()}\t{v['maxtime']}\t{len(v['nodes'])}\t"
            + " ".join(f"{n}:{w['nodes'][n]['state']}" for n in v["nodes"]) for p, v in w["parts"].items()]
    return ok("PARTITION\tAVAIL\tTIMELIMIT\tNODES\tNODELIST:STATE\n" + "\n".join(rows))


@command("squeue", "slurm")
def squeue(state, w, a):
    return ok("JOBID\tPARTITION\tNAME\tST\tTIME_LIMIT\tNODES\tNODELIST(REASON)\n" + "\n".join(
        f"{i}\t{j['partition']}\t{j['name']}\t{'R' if j['state'] == 'RUNNING' else 'PD'}\t{j['minutes']}\t{j['need']}\t{_reason(w, j)}"
        for i, j in w["jobs"].items()))


@command("scontrol", "slurm")
def scontrol(state, w, a):
    kv = dict(x.split("=", 1) for x in a[1:] if "=" in x)
    kv = {k.lower(): v for k, v in kv.items()}
    if a[:1] == ["show"]:
        return ok("\n".join(f"NodeName={k} State={n['state'].upper()} Gres=gpu:{n['gpus']} Reason={n['reason']}" for k, n in w["nodes"].items()))
    if a[:1] == ["update"] and "nodename" in kv:
        n = w["nodes"].get(kv["nodename"])
        if not n:
            return fail("scontrol: error: Invalid node name specified")
        target = kv.get("state", "").upper()
        if target == "RESUME":
            n.update(state="idle", reason="")
        elif target == "DRAIN":
            if not kv.get("reason"):
                return fail("scontrol: error: You must specify a reason when DRAINING a node")
            n.update(state="drained", reason=kv["reason"])
        else:
            return fail("scontrol: error: use State=RESUME or State=DRAIN")
        _schedule(w)
        return ok("")
    if a[:1] == ["update"] and "jobid" in kv and kv["jobid"] in w["jobs"] and kv.get("timelimit", "").isdigit():
        w["jobs"][kv["jobid"]]["minutes"] = int(kv["timelimit"])
        _schedule(w)
        return ok("")
    if a[:1] == ["update"] and "partitionname" in kv and kv["partitionname"] in w["parts"]:
        p = w["parts"][kv["partitionname"]]
        if "state" in kv:
            p["state"] = kv["state"].upper()
        if kv.get("maxtime", "").isdigit():
            p["maxtime"] = int(kv["maxtime"])
        _schedule(w)
        return ok("")
    return fail("scontrol: use show node, or update NodeName=.. / JobId=.. TimeLimit=.. / PartitionName=..")


def _job(name, need, minutes, partition="gpu"):
    return {"name": name, "need": need, "minutes": minutes, "partition": partition, "state": "PENDING", "nodes": ""}


def _j(s, i):
    return world(s, "slurm")["jobs"].get(i, {})


def _drain_setup(state):
    _slurm(state, {"gpu01": _node(), "gpu02": _node("drained", "Kill task failed"), "gpu03": _node("drained", "GPU 4 XID 79 awaiting RMA", 7)},
           {"101": _job("train-llm", 2, 120)}, {"gpu": {"state": "UP", "maxtime": 240, "nodes": ["gpu01", "gpu02", "gpu03"]}})


mk("hpc", "hpc-slurm-drained-node", "medium", "Training Job Pending: Slurm Nodes Are Drained",
   ticket="Job 101 needs two nodes and stays pending. Return nodes that are safe to use. A node with failed hardware stays drained.",
   symptom="squeue shows 101 PD (Resources).",
   hints=["`squeue` then `sinfo -R` for drain reasons.", "Two nodes are drained for different reasons.",
          "A failed kill task is cleared by resuming; a GPU waiting for RMA is not.", "scontrol update NodeName=... State=RESUME",
          "scontrol update NodeName=gpu02 State=RESUME"],
   setup=_drain_setup,
   tasks=[("gpu02 is back in service", lambda s: (world(s, "slurm")["nodes"]["gpu02"]["state"] in ("idle", "allocated"), "gpu02 is drained")),
          ("Job 101 is running", lambda s: (_j(s, "101").get("state") == "RUNNING", "job 101 is pending")),
          ("Job 101 runs on healthy nodes", lambda s: (_j(s, "101").get("nodes") == "gpu01,gpu02", "job 101 is not on gpu01 and gpu02"))],
   keep=("The node awaiting RMA stays drained", lambda s: (world(s, "slurm")["nodes"]["gpu03"]["state"] == "drained", "gpu03 was resumed")),
   fix=["sinfo -R", "scontrol update NodeName=gpu02 State=RESUME"],
   partial=[["sinfo -R"]], damage=[["scontrol update NodeName=gpu03 State=RESUME"]], limits=SLURM_LIMITS, learn=["Drain reasons and resume"])


def _limit_setup(state):
    _slurm(state, {"gpu01": _node(), "dbg01": _node()}, {"201": _job("finetune", 1, 2880), "202": _job("eval", 1, 30, "debug")},
           {"gpu": {"state": "UP", "maxtime": 1440, "nodes": ["gpu01"]}, "debug": {"state": "DOWN", "maxtime": 60, "nodes": ["dbg01"]}})


mk("hpc", "hpc-slurm-pending-limits", "medium", "Two Jobs Pending for Two Different Reasons",
   ticket="Job 201 (fine-tuning, checkpoints every hour, may be cut to the partition's 24 hours) and job 202 (evaluation, debug partition) "
          "are both pending. Get both running without changing the gpu partition's limit.",
   symptom="PartitionTimeLimit and PartitionDown.",
   hints=["`squeue` shows each job's reason. The reason column says why a job is still pending.", "201 asks for longer than the partition allows.", "The debug partition is down. sinfo shows its state and scontrol can bring it back up.",
          "scontrol update JobId=201 TimeLimit=1440 and update the debug partition's State.",
          "scontrol update JobId=201 TimeLimit=1440; scontrol update PartitionName=debug State=UP"],
   setup=_limit_setup,
   tasks=[("Job 201 fits the partition limit", lambda s: (0 < _j(s, "201").get("minutes", 0) <= 1440, "job 201 asks for more than 1440 minutes")),
          ("Job 201 is running", lambda s: (_j(s, "201").get("state") == "RUNNING", "job 201 is pending")),
          ("Job 202 is running", lambda s: (_j(s, "202").get("state") == "RUNNING", "job 202 is pending"))],
   keep=("The gpu partition limit is unchanged", lambda s: (world(s, "slurm")["parts"]["gpu"]["maxtime"] == 1440, "the gpu MaxTime was changed")),
   fix=["scontrol update JobId=201 TimeLimit=1440", "scontrol update PartitionName=debug State=UP"],
   partial=[["scontrol update JobId=201 TimeLimit=1440"]], damage=[["scontrol update PartitionName=gpu MaxTime=10000"]],
   limits=SLURM_LIMITS, learn=["Pending reasons"])


def _ib_setup(state, ports, sm):
    install(state, "ib", {"ports": ports, "sm": sm}, bins=("ibstat", "ibportstate", "sminfo", "opensmctl"))


def _port(state="Active", rate=400, phys="LinkUp", enabled=True, errors=0, cap=400):
    return {"rate": rate, "cap": cap, "enabled": enabled, "cable": "ok" if not errors else "bad", "errors": errors}


@command("ibstat", "ib")
def ibstat(state, w, a):
    out = []
    for name, p in w["ports"].items():
        up = p["enabled"]
        link = "Active" if up and w["sm"] else "Initializing" if up else "Down"
        out.append(f"CA '{name}'\n\tPort 1:\n\t\tState: {link}\n\t\tPhysical state: {'LinkUp' if up else 'Disabled'}\n\t\tRate: {p['rate'] if up else 10}"
                   f"\n\t\tSymbol errors: {p['errors']}\n\t\tCapable rate: {p['cap']}")
    return ok("\n".join(out))


@command("sminfo", "ib")
def sminfo(state, w, a):
    return ok("sminfo: sm lid 1 priority 15 state 3 SMINFO_MASTER") if w["sm"] else fail("sminfo: iberror: failed: query (no subnet manager)")


@command("opensmctl", "ib")
def opensmctl(state, w, a):
    if a[:1] not in (["start"], ["stop"]):
        return fail("opensmctl: use start or stop")
    w["sm"] = a[0] == "start"
    return ok("")


@command("ibportstate", "ib")
def ibportstate(state, w, a):
    p = w["ports"].get(a[0] if a else "")
    if not p:
        return fail("usage: ibportstate <ca> enable|disable|reset|speed <rate>|replace-cable")
    verb = a[1] if len(a) > 1 else ""
    if verb in ("enable", "reset"):
        p["enabled"] = True
    elif verb == "disable":
        p["enabled"] = False
    elif verb == "speed" and len(a) == 3 and a[2].isdigit():
        p["rate"] = min(int(a[2]), p["cap"] if p["cable"] == "ok" else 100)
    elif verb == "replace-cable":
        if p["enabled"]:
            return fail("disable the port before changing the cable")
        p.update(cable="ok", errors=0, rate=p["cap"])
    else:
        return fail("ibportstate: unknown operation")
    return ok("")


def _ports(s):
    return world(s, "ib")["ports"]


def _sm_setup(state):
    _ib_setup(state, {"mlx5_0": _port(), "mlx5_1": {**_port(), "enabled": False}}, False)


mk("hpc", "hpc-ib-no-subnet-manager", "easy", "InfiniBand Ports Stuck in Initializing",
   ticket="After maintenance the training fabric carries no traffic. Get a subnet manager running and both rails Active.",
   symptom="ibstat shows State: Initializing; one port is Disabled.",
   hints=["`ibstat` and `sminfo`. The port state stays Initializing until a subnet manager answers.", "A link stays Initializing until a subnet manager configures it.", "opensmctl starts the subnet manager. Run it on the host that is meant to manage the fabric.",
          "The second rail was left disabled with ibportstate.", "opensmctl start; ibportstate mlx5_1 enable"],
   setup=_sm_setup,
   tasks=[("A subnet manager is running", lambda s: (world(s, "ib")["sm"], "no subnet manager")),
          ("mlx5_0 is Active", lambda s: (world(s, "ib")["sm"] and _ports(s)["mlx5_0"]["enabled"], "mlx5_0 is not Active")),
          ("mlx5_1 is Active", lambda s: (world(s, "ib")["sm"] and _ports(s)["mlx5_1"]["enabled"], "mlx5_1 is not Active"))],
   keep=("Rates are unchanged", lambda s: (all(p["rate"] == 400 for p in _ports(s).values()), "a port rate was changed")),
   fix=["opensmctl start", "ibportstate mlx5_1 enable"], partial=[["opensmctl start"]],
   damage=[["ibportstate mlx5_0 speed 100"]], limits=SLURM_LIMITS, learn=["Subnet managers"])


def _cable_setup(state):
    _ib_setup(state, {"mlx5_0": _port(), "mlx5_1": _port(rate=100, errors=18233)}, True)


mk("hpc", "hpc-ib-degraded-link", "hard", "All-Reduce Is Slow on One Rail",
   ticket="A multi-node job runs at a quarter of its usual bandwidth on one rail. Find the port, fix the cause (not only the symptom) and "
          "keep the other rail carrying traffic.",
   symptom="One port negotiates 100 instead of 400 and counts symbol errors.",
   hints=["`ibstat` shows rate and symbol errors per port.", "Symbol errors point at the cable or transceiver.",
          "Forcing the speed does not repair a bad cable.", "Disable the port, replace the cable, enable it.",
          "ibportstate mlx5_1 disable; ibportstate mlx5_1 replace-cable; ibportstate mlx5_1 enable"],
   setup=_cable_setup,
   tasks=[("The bad cable is replaced", lambda s: (_ports(s)["mlx5_1"]["errors"] == 0, "mlx5_1 still counts errors")),
          ("mlx5_1 runs at 400", lambda s: (_ports(s)["mlx5_1"]["rate"] == 400, "mlx5_1 is below 400")),
          ("mlx5_1 is enabled with a clean link", lambda s: (_ports(s)["mlx5_1"]["enabled"] and _ports(s)["mlx5_1"]["errors"] == 0, "mlx5_1 is disabled or faulty"))],
   keep=("The healthy rail stays up", lambda s: (_ports(s)["mlx5_0"]["enabled"] and _ports(s)["mlx5_0"]["rate"] == 400, "mlx5_0 was disturbed")),
   fix=["ibportstate mlx5_1 disable", "ibportstate mlx5_1 replace-cable", "ibportstate mlx5_1 enable"],
   partial=[["ibportstate mlx5_1 speed 400"], ["ibportstate mlx5_1 disable", "ibportstate mlx5_1 replace-cable"]],
   damage=[["ibportstate mlx5_0 disable"]], limits=SLURM_LIMITS, learn=["Symbol errors and link rate"])

# --------------------------------------------------------------------------- Ceph and ZFS
STORE_LIMITS = ["ceph, zpool and zfs are modelled for status, repair, quota and snapshot commands; no data is stored."]


def _ceph(state, osds, pools, flags=()):
    install(state, "ceph", {"osds": osds, "pools": pools, "flags": list(flags)}, bins=("ceph",))


@command("ceph", "ceph")
def ceph(state, w, a):
    down = [i for i, o in w["osds"].items() if not o["up"]]
    full = [n for n, p in w["pools"].items() if p["quota"] and p["used"] >= p["quota"]]
    if a[:1] == ["-s"] or a[:1] == ["status"] or a[:1] == ["health"]:
        warn = ([f"{len(down)} osds down"] if down else []) + [f"flag {f} set" for f in w["flags"]] + [f"pool '{p}' is full (quota)" for p in full]
        return ok(("HEALTH_WARN " + "; ".join(warn)) if warn else "HEALTH_OK")
    if a[:2] == ["osd", "tree"]:
        return ok("ID\tHOST\tSTATUS\tREWEIGHT\n" + "\n".join(f"osd.{i}\t{o['host']}\t{'up' if o['up'] else 'down'}\t{1.0 if o['in'] else 0}" for i, o in w["osds"].items()))
    if a[:2] == ["orch", "daemon"] and len(a) == 4 and a[2] in ("restart", "start"):
        o = w["osds"].get(a[3].replace("osd.", ""))
        if not o:
            return fail("Error EINVAL: no such daemon")
        if not o["disk"]:
            return fail(f"Error: {a[3]} failed to start: I/O error on its device")
        o["up"] = True
        return ok(f"Scheduled to {a[2]} {a[3]}")
    if a[:2] in (["osd", "set"], ["osd", "unset"]) and len(a) == 3:
        (w["flags"].append if a[1] == "set" else lambda f: f in w["flags"] and w["flags"].remove(f))(a[2])
        return ok(f"{a[2]} is {a[1]}")
    if a[:2] in (["osd", "out"], ["osd", "in"]) and len(a) == 3:
        o = w["osds"].get(a[2].replace("osd.", ""))
        if not o:
            return fail("Error EINVAL: no such osd")
        o["in"] = a[1] == "in"
        return ok(f"marked {a[1]} {a[2]}")
    if a[:2] == ["df"] or a[:1] == ["df"]:
        return ok("POOL\tUSED\tQUOTA\n" + "\n".join(f"{n}\t{p['used']}G\t{p['quota'] or '-'}G" for n, p in w["pools"].items()))
    if a[:3] == ["osd", "pool", "set-quota"] and len(a) == 6 and a[3] in w["pools"] and a[4] == "max_bytes":
        w["pools"][a[3]]["quota"] = int(a[5]) // 1024 ** 3 if a[5].isdigit() else 0
        return ok(f"set-quota max_bytes = {a[5]} for pool {a[3]}")
    return fail("ceph: use -s, osd tree, osd set|unset FLAG, osd in|out ID, orch daemon restart osd.N, df, osd pool set-quota")


def _osd(host, up=True, disk=True):
    return {"host": host, "up": up, "in": True, "disk": disk}


def _ceph_osd_setup(state):
    _ceph(state, {"0": _osd("n1"), "1": _osd("n2", False), "2": _osd("n3", False, False), "3": _osd("n1")}, {}, ["noout"])


def _osds(s):
    return world(s, "ceph")["osds"]


mk("storage-open", "sto-ceph-osds-down", "medium", "Ceph HEALTH_WARN: OSDs Down After Maintenance",
   ticket="Two OSDs are down after node maintenance and the maintenance flag was never cleared. Restore what can be restored, take a dead "
          "disk's OSD out so its data rebalances, and clear the flag.",
   symptom="HEALTH_WARN: 2 osds down, flag noout set.",
   hints=["`ceph -s` and `ceph osd tree`. Together they show which OSDs are down and on which host.", "Restart each down OSD; one of them will not start.",
          "An OSD whose disk failed is marked out. Bring the others back, and replace only the one that broke.", "noout stops rebalancing and should only be set during maintenance.",
          "ceph orch daemon restart osd.1; ceph osd out 2; ceph osd unset noout"],
   setup=_ceph_osd_setup,
   tasks=[("osd.1 is up", lambda s: (_osds(s)["1"]["up"], "osd.1 is down")),
          ("The dead OSD is out", lambda s: (not _osds(s)["2"]["in"], "osd.2 is still in")),
          ("The noout flag is cleared", lambda s: ("noout" not in world(s, "ceph")["flags"], "noout is still set"))],
   keep=("Healthy OSDs stay in", lambda s: (all(_osds(s)[i]["in"] for i in ("0", "1", "3")), "a healthy OSD was taken out")),
   fix=["ceph orch daemon restart osd.1", "ceph osd out 2", "ceph osd unset noout"],
   partial=[["ceph orch daemon restart osd.1", "ceph osd unset noout"]], damage=[["ceph osd out 0"]], limits=STORE_LIMITS, learn=["OSD up/in", "noout"])


def _ceph_quota_setup(state):
    _ceph(state, {"0": _osd("n1")}, {"registry": {"used": 100, "quota": 100}, "backups": {"used": 900, "quota": 2000}})


mk("storage-open", "sto-ceph-pool-quota", "easy", "Image Pushes Fail: Ceph Pool Quota Reached",
   ticket="The registry pool hit its quota. Capacity planning approved 200 GiB. Do not remove quotas.",
   symptom="pool 'registry' is full (quota).",
   hints=["`ceph -s` then `ceph df`. Look for a full pool while the cluster still has free space.", "The pool has a byte quota. Writes stop at the quota even when the disks have room.", "ceph osd pool set-quota <pool> max_bytes <bytes>",
          "200 GiB is 214748364800 bytes. Use that number when you set the new limit in bytes.", "ceph osd pool set-quota registry max_bytes 214748364800"],
   setup=_ceph_quota_setup,
   tasks=[("The registry pool is no longer full", lambda s: ((q := world(s, "ceph")["pools"]["registry"])["quota"] > q["used"] or not q["quota"], "still full")),
          ("It has a quota", lambda s: ((q := world(s, "ceph")["pools"]["registry"])["quota"] > q["used"], "no quota above the used space")),
          ("The quota is the approved 200 GiB", lambda s: (world(s, "ceph")["pools"]["registry"]["quota"] == 200, "the quota is not 200 GiB"))],
   keep=("Other pools are unchanged", lambda s: (world(s, "ceph")["pools"]["backups"]["quota"] == 2000, "the backups quota changed")),
   fix=["ceph df", "ceph osd pool set-quota registry max_bytes 214748364800"],
   partial=[["ceph osd pool set-quota registry max_bytes 0"]], damage=[["ceph osd pool set-quota backups max_bytes 0"]],
   limits=STORE_LIMITS, learn=["Pool quotas"])


def _zfs(state, disks, datasets, snaps=()):
    install(state, "zfs", {"disks": disks, "datasets": datasets, "snaps": list(snaps), "spare": ["sdd"]}, bins=("zpool", "zfs"))


@command("zpool", "zfs")
def zpool(state, w, a):
    bad = [d for d, s in w["disks"].items() if s != "ONLINE"]
    if a[:1] == ["status"]:
        return ok(f"  pool: tank\n state: {'DEGRADED' if bad else 'ONLINE'}\nconfig:\n\tmirror-0\n" + "".join(f"\t  {d}  {s}\n" for d, s in w["disks"].items())
                  + f"spare devices available (unused): {' '.join(w['spare'])}")
    if a[:2] == ["replace", "tank"] and len(a) == 4:
        old, new = a[2], a[3]
        if old not in w["disks"] or new not in w["spare"]:
            return fail(f"cannot replace {old} with {new}: no such device in pool or not a free disk")
        if w["disks"][old] == "ONLINE":
            return fail(f"cannot replace {old}: it is healthy")
        del w["disks"][old]
        w["spare"].remove(new)
        w["disks"][new] = "ONLINE"
        return ok("")
    if a[:2] == ["destroy", "tank"]:
        w["datasets"].clear()
        w["snaps"].clear()
        return ok("")
    return fail("zpool: use status, replace tank OLD NEW")


@command("zfs", "zfs")
def zfs(state, w, a):
    if a[:1] == ["list"]:
        if "snapshot" in a:
            return ok("\n".join(w["snaps"]) or "no datasets available")
        return ok("NAME\tUSED\tQUOTA\n" + "\n".join(f"{n}\t{d['used']}G\t{d['quota'] or 'none'}" for n, d in w["datasets"].items()))
    if a[:1] == ["rollback"] and len(a) == 2:
        if a[1] not in w["snaps"]:
            return fail(f"cannot open '{a[1]}': dataset does not exist")
        if [s for s in w["snaps"] if s.split("@")[0] == a[1].split("@")[0]][-1] != a[1]:
            return fail(f"cannot rollback to '{a[1]}': more recent snapshots exist (use -r to destroy them)")
        ds = a[1].split("@")[0]
        w["datasets"][ds]["files"] = "good"
        return ok("")
    if a[:1] == ["destroy"] and len(a) == 2 and a[1] in w["snaps"]:
        w["snaps"].remove(a[1])
        return ok("")
    if a[:1] == ["snapshot"] and len(a) == 2 and a[1].split("@")[0] in w["datasets"]:
        w["snaps"].append(a[1])
        return ok("")
    if a[:1] == ["set"] and len(a) == 3 and a[2] in w["datasets"] and a[1].startswith("quota="):
        v = a[1].split("=")[1].upper().rstrip("G")
        w["datasets"][a[2]]["quota"] = int(v) if v.isdigit() else 0
        return ok("")
    return fail("zfs: use list [-t snapshot], snapshot, rollback, destroy SNAPSHOT, set quota=NG DATASET")


def _zdisk_setup(state):
    _zfs(state, {"sda": "ONLINE", "sdb": "FAULTED"}, {"tank/home": {"used": 40, "quota": 0, "files": "good"}})


mk("storage-open", "sto-zfs-degraded-mirror", "easy", "ZFS Pool DEGRADED: Replace the Faulted Disk",
   ticket="tank reports a faulted disk. A spare is installed. Restore redundancy without touching the data.",
   symptom="state: DEGRADED.",
   hints=["`zpool status`. It shows the state of the pool and of every device in it.", "One side of the mirror is FAULTED. The pool keeps working on the other side, but has no redundancy.", "The free disk is listed under spares. Use that disk as the replacement for the faulted one.", "zpool replace tank OLD NEW. The first name is the failed disk and the second is the new one.",
          "zpool replace tank sdb sdd. Then watch zpool status until the resilver has finished."],
   setup=_zdisk_setup,
   tasks=[("The faulted disk is gone from the pool", lambda s: ("sdb" not in world(s, "zfs")["disks"], "sdb is still in the pool")),
          ("The spare is in the mirror", lambda s: (world(s, "zfs")["disks"].get("sdd") == "ONLINE", "sdd is not in the pool")),
          ("The pool is ONLINE", lambda s: (len(world(s, "zfs")["disks"]) == 2 and set(world(s, "zfs")["disks"].values()) == {"ONLINE"}, "not ONLINE"))],
   keep=("The datasets are intact", lambda s: ("tank/home" in world(s, "zfs")["datasets"], "data was destroyed")),
   fix=["zpool status", "zpool replace tank sdb sdd"], partial=[["zpool status"]], damage=[["zpool destroy tank"]],
   limits=STORE_LIMITS, learn=["Mirror repair"])


def _zsnap_setup(state):
    _zfs(state, {"sda": "ONLINE", "sdc": "ONLINE"}, {"tank/web": {"used": 10, "quota": 0, "files": "defaced"}, "tank/logs": {"used": 95, "quota": 0, "files": "good"}},
         ["tank/web@monday", "tank/web@bad-deploy"])


mk("storage-open", "sto-zfs-rollback-and-quota", "medium", "Roll Back a Bad Deploy and Stop Logs Filling the Pool",
   ticket="tank/web holds a broken deployment; the snapshot 'monday' is the last good one (the newer 'bad-deploy' may be removed). Then cap "
          "tank/logs at 100G.",
   symptom="The site is broken; tank/logs grows without limit.",
   hints=["`zfs list -t snapshot`. Pick the last snapshot taken before the data went wrong.", "rollback only goes to the newest snapshot.", "Remove the newer bad snapshot first. A rollback can only go to the newest remaining snapshot.",
          "Quotas are a dataset property. Set it with zfs set on the dataset that keeps filling up.", "zfs destroy tank/web@bad-deploy; zfs rollback tank/web@monday; zfs set quota=100G tank/logs"],
   setup=_zsnap_setup,
   tasks=[("tank/web is back to the good state", lambda s: (world(s, "zfs")["datasets"].get("tank/web", {}).get("files") == "good", "still the bad deployment")),
          ("The good snapshot is still there", lambda s: ("tank/web@monday" in world(s, "zfs")["snaps"] and "tank/web@bad-deploy" not in world(s, "zfs")["snaps"],
                                                         "the bad snapshot remains or the good one is gone")),
          ("tank/logs has a 100G quota", lambda s: (world(s, "zfs")["datasets"].get("tank/logs", {}).get("quota") == 100, "no 100G quota"))],
   keep=("No dataset was destroyed and the good snapshot is kept", lambda s: (len(world(s, "zfs")["datasets"]) == 2 and "tank/web@monday" in world(s, "zfs")["snaps"],
                                                                             "a dataset or the good snapshot is gone")),
   fix=["zfs destroy tank/web@bad-deploy", "zfs rollback tank/web@monday", "zfs set quota=100G tank/logs"],
   partial=[["zfs set quota=100G tank/logs"]], damage=[["zfs destroy tank/web@monday"]], limits=STORE_LIMITS, learn=["Snapshots, rollback, quotas"])
