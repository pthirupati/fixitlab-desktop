"""Dell storage and data protection from the command line: PowerScale, Unity, PowerFlex, Data Domain (DD Boost),
NetWorker, Avamar, VPLEX, RecoverPoint and ECS."""
from .product_kit import NAME, plab, verdict


def _isi(w):
    q, z = w["quota"]["/ifs/research"], w["pool"]["h400"]
    good = q["hard-gb"] >= 40000 and q["advisory-gb"] < q["hard-gb"] and w["export"]["research"]["clients"] == ["10.20.30.0/24"]
    return verdict(good, "write test from api-prod-01: ok (protection +2d:1n)", "write test: Disk quota exceeded, or mount refused by the export")


plab("dellemc", "dell-powerscale-quota-export", "medium", "Research Share on PowerScale Refuses Writes",
     ticket="INC-7201: jobs writing to /ifs/research on PowerScale (Isilon) fail. The pool has room; the project was granted 40 TB.",
     symptom="Disk quota exceeded.", goal="The share takes 40 TB and is exported only to the server subnet.",
     world={"quota": {"/ifs/research": {"hard-gb": 20000, "advisory-gb": 18000, "used-gb": 20000}}, "pool": {"h400": {"free-tb": 300, "protection": "+2d:1n"}},
            "export": {"research": {"path": "/ifs/research", "clients": ["10.20.99.0/24"]}}},
     verbs=[("list", "isi quota quotas list", "quota"), ("set", "isi quota quotas modify", "quota", {"--path": NAME, "--hard-gb": "hard-gb", "--advisory-gb": "advisory-gb"}),
            ("list", "isi storagepool nodepools list", "pool"), ("set", "isi storagepool nodepools modify", "pool", {"--name": NAME, "--protection-policy": "protection"}),
            ("list", "isi nfs exports list", "export"), ("set", "isi nfs exports modify", "export", {"--id": NAME, "--clients": "clients"}),
            ("run", "isi-write-test", _isi)],
     tasks=[("The quota gives the project 40 TB", ("quota//ifs/research/hard-gb", lambda v: v >= 40000)), ("The export admits the server subnet only", ("export/research/clients", ["10.20.30.0/24"])),
            ("The write test succeeds", lambda w: _isi(w)[0])],
     keep=("Data protection of the pool is not lowered", ("pool/h400/protection", "+2d:1n")),
     fix=["isi quota quotas modify --path /ifs/research --hard-gb 40960 --advisory-gb 36864", "isi nfs exports modify --id research --clients 10.20.30.0/24", "isi-write-test"],
     damage=[["isi storagepool nodepools modify --name h400 --protection-policy +1n"]],
     hints=["Check quota, pool and export separately.", "The pool is not full: look at the quota.", "The servers are in 10.20.30.0/24."], learn=["SmartQuotas", "NFS export rules"])


def _unity(w):
    l, h = w["lun"]["sql-data"], w["host"]["db-prod-01"]
    good = "sql-data" in h["lun-access"] and h["initiator"] == "iqn.1994-05.com.redhat:db-prod-01" and l["default-owner"] == l["current-owner"]
    return verdict(good, "db-prod-01: multipath -ll shows sql-data, 4 paths active", "db-prod-01: LUN not visible, or all I/O crosses the peer processor")


plab("dellemc", "dell-unity-lun-access", "medium", "Database Server Lost Its Unity LUN",
     ticket="INC-7208: db-prod-01 was reinstalled; its data LUN on Unity does not appear, and the LUN was left on the peer storage processor after maintenance.",
     symptom="The LUN is missing on the host.", goal="The host sees the LUN and it is served by its owning processor.",
     world={"host": {"db-prod-01": {"initiator": "iqn.1994-05.com.redhat:db-old", "lun-access": []}, "web-prod-01": {"initiator": "iqn.1994-05.com.redhat:web-prod-01", "lun-access": ["web-data"]}},
            "lun": {"sql-data": {"size-gb": 2048, "default-owner": "spa", "current-owner": "spb"}, "web-data": {"size-gb": 500, "default-owner": "spb", "current-owner": "spb"}}},
     verbs=[("list", "uemcli host list", "host"), ("set", "uemcli host set", "host", {"-name": NAME, "-iqn": "initiator", "-lunAccess": "lun-access"}),
            ("list", "uemcli lun list", "lun"), ("set", "uemcli lun trespass", "lun", {"-name": NAME, "-sp": ("current-owner", ["spa", "spb"])}),
            ("run", "uemcli host rescan", _unity)],
     tasks=[("The host record holds the reinstalled server's initiator", ("host/db-prod-01/initiator", "iqn.1994-05.com.redhat:db-prod-01")), ("The LUN is granted to db-prod-01", ("host/db-prod-01/lun-access", ["sql-data"])),
            ("The LUN runs on its default processor and the host sees it", lambda w: _unity(w)[0])],
     keep=("The web server's access is unchanged", ("host/web-prod-01/lun-access", ["web-data"])),
     fix=["uemcli host set -name db-prod-01 -iqn iqn.1994-05.com.redhat:db-prod-01 -lunAccess sql-data", "uemcli lun trespass -name sql-data -sp spa", "uemcli host rescan"],
     damage=[["uemcli host set -name web-prod-01 -lunAccess sql-data"]],
     hints=["List hosts and LUNs.", "A reinstall changes the initiator name.", "The new IQN is iqn.1994-05.com.redhat:db-prod-01."], learn=["Host access on Unity", "LUN ownership"])


def _flex(w):
    s, pool = w["sds"], w["pool"]["flex-pool"]
    good = all(x["state"] == "Connected" for x in s.values()) and pool["rebuild-limit-mbps"] >= 200 and pool["degraded-gb"] == 0
    return verdict(good, "PowerFlex: fully protected, 0 GB degraded", f"PowerFlex: {pool['degraded-gb']} GB degraded capacity")


def _flex_rescan(w, name, opts):
    sds = w["sds"].get(name or "")
    if sds is None:
        return False, "SDS not found"
    if sds["ip"] != "192.168.20.13":
        return False, "SDS unreachable on its configured data IP"
    sds["state"] = "Connected"
    pool = w["pool"]["flex-pool"]
    if pool["rebuild-limit-mbps"] >= 200:
        pool["degraded-gb"] = 0
    return True, "SDS connected; rebuild running"


plab("dellemc", "dell-powerflex-sds-rebuild", "hard", "PowerFlex Runs Degraded After a Network Change",
     ticket="INC-7215: one SDS dropped after its data network was re-addressed to 192.168.20.13, and rebuild was throttled to almost nothing.",
     symptom="Degraded capacity is not shrinking.", goal="All SDSs are connected and the data is fully protected again.",
     world={"sds": {"sds-1": {"ip": "192.168.20.11", "state": "Connected"}, "sds-2": {"ip": "192.168.20.12", "state": "Connected"}, "sds-3": {"ip": "192.168.10.13", "state": "Disconnected"}},
            "pool": {"flex-pool": {"rebuild-limit-mbps": 10, "degraded-gb": 840, "spare-pct": 34}}},
     verbs=[("list", "scli --query_all_sds", "sds"), ("set", "scli --modify_sds_ip", "sds", {"--sds_name": NAME, "--new_sds_ip": "ip"}),
            ("show", "scli --query_storage_pool", "pool", {"--storage_pool_name": NAME}), ("set", "scli --set_rebuild_policy", "pool", {"--storage_pool_name": NAME, "--limit_mbps": "rebuild-limit-mbps", "--spare_percentage": "spare-pct"}),
            ("do", "scli --reconnect_sds", _flex_rescan, {"--sds_name": NAME}), ("del", "scli --remove_sds", "sds", {"--sds_name": NAME}),
            ("run", "scli --query_protection", _flex)],
     tasks=[("sds-3 has its new data IP", ("sds/sds-3/ip", "192.168.20.13")), ("Rebuild may use at least 200 MB/s", ("pool/flex-pool/rebuild-limit-mbps", lambda v: v >= 200)),
            ("sds-3 reconnects and nothing is degraded", lambda w: _flex(w)[0])],
     keep=("No SDS is removed and spare capacity is kept", lambda w: len(w["sds"]) == 3 and w["pool"]["flex-pool"]["spare-pct"] >= 34),
     fix=["scli --modify_sds_ip --sds_name sds-3 --new_sds_ip 192.168.20.13", "scli --set_rebuild_policy --storage_pool_name flex-pool --limit_mbps 400", "scli --reconnect_sds --sds_name sds-3", "scli --query_protection"],
     damage=[["scli --set_rebuild_policy --storage_pool_name flex-pool --spare_percentage 5"]],
     hints=["Query the SDSs and the pool.", "Compare sds-3's address with its peers.", "The rebuild limit decides how long you stay exposed."], learn=["SDS connectivity", "Rebuild throttling"])


def _dd(w):
    u, m = w["storage-unit"]["nw-boost"], w["mtree"]["filesys"]
    good = u["user"] == "ddboost" and u["client-access"] == ["nsr-server.fixitlab.local"] and w["boost"]["ddboost"]["status"] == "enabled" and m["used-pct"] < 90
    return verdict(good, "backup via DD Boost: completed, dedup 18.4x", "backup failed: DD Boost connection refused or file system full")


plab("dellemc", "dell-datadomain-ddboost", "medium", "Backups to Data Domain Fail Over DD Boost",
     ticket="INC-7222: NetWorker cannot write to Data Domain: DD Boost is off, the storage unit has the wrong owner and the file system is 94% full with cleaning never run.",
     symptom="Backup jobs fail immediately.", goal="DD Boost works for the backup server and space is reclaimed by cleaning.",
     world={"boost": {"ddboost": {"status": "disabled"}}, "storage-unit": {"nw-boost": {"user": "sysadmin", "client-access": [], "files": 18000}}, "mtree": {"filesys": {"used-pct": 94, "cleanable-pct": 30}}},
     verbs=[("show", "dd ddboost status", "boost"), ("set", "dd ddboost enable", "boost", {"--state": ("status", ["enabled", "disabled"])}),
            ("show", "dd ddboost storage-unit show", "storage-unit"), ("set", "dd ddboost storage-unit modify", "storage-unit", {"--unit": NAME, "--user": "user", "--clients": "client-access"}),
            ("del", "dd ddboost storage-unit delete", "storage-unit", {"--unit": NAME}), ("show", "dd filesys show space", "mtree"),
            ("do", "dd filesys clean start", lambda w, n, o: _dd_clean(w)), ("run", "dd-backup-test", _dd)],
     tasks=[("DD Boost is enabled", ("boost/ddboost/status", "enabled")), ("The storage unit belongs to the ddboost user and admits the backup server", [("storage-unit/nw-boost/user", "ddboost"), ("storage-unit/nw-boost/client-access", ["nsr-server.fixitlab.local"])]),
            ("Cleaning has freed space and a backup completes", lambda w: _dd(w)[0])],
     keep=("No backup data is deleted", ("storage-unit/nw-boost/files", 18000)),
     fix=["dd ddboost enable --state enabled", "dd ddboost storage-unit modify --unit nw-boost --user ddboost --clients nsr-server.fixitlab.local", "dd filesys clean start", "dd-backup-test"],
     damage=[["dd ddboost storage-unit delete --unit nw-boost"]],
     hints=["Check the service, the storage unit and the space.", "Expired data is only released by cleaning.", "The backup server is nsr-server.fixitlab.local."], learn=["DD Boost storage units", "File system cleaning"])


def _dd_clean(w):
    m = w["mtree"]["filesys"]
    m["used-pct"] -= m["cleanable-pct"]
    m["cleanable-pct"] = 0
    return True, f"cleaning finished; {m['used-pct']}% used"


def _nsr(w):
    c, p = w["client"]["db-prod-01"], w["pool"]["dd-pool"]
    good = c["scheduled"] and c["saveset"] == "All" and c["group"] == "Gold" and p["devices-mounted"]
    return verdict(good, "savegrp Gold: db-prod-01 succeeded", "savegrp: db-prod-01 not backed up (not scheduled, partial save set, or no mounted device)")


plab("dellemc", "dell-networker-client-not-saved", "easy", "NetWorker Skips the Database Server",
     ticket="INC-7230: db-prod-01 has had no NetWorker backup for a week; the group runs and reports success without it.", symptom="The client is missing from the savegroup report.",
     goal="The client is backed up completely with the Gold group.",
     world={"client": {"db-prod-01": {"scheduled": False, "saveset": "/etc", "group": "Test"}, "web-prod-01": {"scheduled": True, "saveset": "All", "group": "Gold"}}, "pool": {"dd-pool": {"devices-mounted": False}}},
     verbs=[("list", "nsradmin print clients", "client"), ("set", "nsradmin update client", "client", {"-c": NAME, "--scheduled-backup": "scheduled", "--saveset": "saveset", "--group": ("group", ["Gold", "Silver", "Test"])}),
            ("list", "nsrmm list pools", "pool"), ("set", "nsrmm mount", "pool", {"-p": NAME, "--mounted": "devices-mounted"}), ("run", "nsrworkflow start Gold", _nsr)],
     tasks=[("The client is scheduled in the Gold group", [("client/db-prod-01/scheduled", True), ("client/db-prod-01/group", "Gold")]), ("It saves everything (save set All)", ("client/db-prod-01/saveset", "All")),
            ("The device is mounted and the workflow includes it", lambda w: _nsr(w)[0])],
     keep=("The web server's backup is unchanged", [("client/web-prod-01/group", "Gold"), ("client/web-prod-01/saveset", "All")]),
     fix=["nsradmin update client -c db-prod-01 --scheduled-backup true --saveset All --group Gold", "nsrmm mount -p dd-pool --mounted true", "nsrworkflow start Gold"],
     damage=[["nsradmin update client -c web-prod-01 --group Test"]],
     hints=["Print the client resources.", "Scheduled backup, save set and group each matter.", "A workflow needs a mounted device."], learn=["NetWorker client resources", "Groups and devices"])


def _avamar(w):
    n, c = w["node"]["utility"], w["client"]["api-prod-01"]
    good = n["capacity-pct"] < 80 and c["enabled"] and c["retention-days"] == 60 and n["checkpoint"] == "valid"
    return verdict(good, "backup of api-prod-01 completed", "activity: failed, capacity above the read-only threshold or client disabled")


plab("dellemc", "dell-avamar-capacity-readonly", "hard", "Avamar Grid Went Read-Only",
     ticket="INC-7238: Avamar refuses new backups at 96% capacity. Policy: 60 days retention for api-prod-01 (it was set to 10 years by mistake). Garbage collection must run after a valid checkpoint.",
     symptom="Backups fail with a capacity error.", goal="Retention is corrected, space is reclaimed safely and backups run.",
     world={"node": {"utility": {"capacity-pct": 96, "checkpoint": "stale", "gc": "disabled"}}, "client": {"api-prod-01": {"enabled": False, "retention-days": 3650}, "db-prod-01": {"enabled": True, "retention-days": 90}}},
     verbs=[("show", "avmaint nodelist", "node"), ("list", "mccli client show", "client"), ("set", "mccli client edit", "client", {"--name": NAME, "--retention-days": "retention-days", "--enabled": "enabled"}),
            ("do", "mccli checkpoint create", lambda w, n, o: _av_cp(w)), ("do", "avmaint garbagecollect", lambda w, n, o: _av_gc(w)), ("run", "mccli client backup", _avamar)],
     tasks=[("api-prod-01 keeps 60 days", ("client/api-prod-01/retention-days", 60)), ("Garbage collection ran after a fresh checkpoint and capacity is under 80%", ("node/utility/capacity-pct", lambda v: v < 80)),
            ("The client is enabled and backs up", lambda w: _avamar(w)[0])],
     keep=("The database server keeps 90 days", [("client/db-prod-01/retention-days", 90), ("client/db-prod-01/enabled", True)]),
     fix=["mccli client edit --name api-prod-01 --retention-days 60", "mccli checkpoint create", "avmaint garbagecollect", "mccli client edit --name api-prod-01 --enabled true", "mccli client backup"],
     damage=[["mccli client edit --name db-prod-01 --retention-days 7"]],
     hints=["Look at capacity, checkpoint and client retention.", "Expired backups free nothing until garbage collection.", "Garbage collection requires a valid checkpoint."], learn=["Avamar capacity management", "Checkpoints and garbage collection"])


def _av_cp(w):
    w["node"]["utility"]["checkpoint"] = "valid"
    return True, "checkpoint created and validated"


def _av_gc(w):
    n = w["node"]["utility"]
    if n["checkpoint"] != "valid":
        return False, "garbage collection refused: no valid checkpoint"
    if w["client"]["api-prod-01"]["retention-days"] > 60:
        return True, "0 GB reclaimed: nothing has expired"
    n["capacity-pct"] = 68
    return True, "reclaimed 41 TB"


def _vplex(w):
    v, l = w["virtual-volume"]["dd-prod-01"], w["leg"]
    good = all(x["state"] == "ok" for x in l.values()) and v["winner"] == "cluster-1" and v["health"] == "ok"
    return verdict(good, "distributed volume healthy; both legs in sync", "distributed volume degraded: one leg detached or rules missing")


def _vplex_resume(w, name, opts):
    leg = w["leg"].get(name or "")
    if leg is None:
        return False, "leg not found"
    if not w["wan"]["wan-link"]["up"]:
        return False, "cannot rebuild: inter-cluster WAN link is down"
    leg["state"] = "ok"
    w["virtual-volume"]["dd-prod-01"]["health"] = "ok" if all(x["state"] == "ok" for x in w["leg"].values()) else "degraded"
    return True, "leg reattached; rebuild complete"


plab("dellemc", "dell-vplex-detached-leg", "hard", "VPLEX Distributed Volume Runs on One Leg",
     ticket="INC-7245: after a WAN outage the VMware datastore volume on VPLEX Metro has its cluster-2 leg detached. Site preference must be cluster-1.",
     symptom="Health is degraded at one site.", goal="The link is restored, the leg rebuilt and the winner rule correct.",
     world={"wan": {"wan-link": {"up": False}}, "leg": {"leg-cluster-1": {"state": "ok"}, "leg-cluster-2": {"state": "detached"}}, "virtual-volume": {"dd-prod-01": {"winner": "cluster-2", "health": "degraded"}}},
     verbs=[("show", "vplexcli ll wan", "wan"), ("set", "vplexcli wan-com enable", "wan", {"--link": NAME, "--up": "up"}), ("list", "vplexcli ll legs", "leg"),
            ("set", "vplexcli device detach-mirror", "leg", {"--leg": NAME, "--state": ("state", ["detached"])}),
            ("show", "vplexcli ll virtual-volumes", "virtual-volume", {"--volume": NAME}), ("set", "vplexcli set detach-rule", "virtual-volume", {"--volume": NAME, "--winner": ("winner", ["cluster-1", "cluster-2"])}),
            ("do", "vplexcli device attach-mirror", _vplex_resume, {"--leg": NAME}), ("run", "vplexcli health-check", _vplex)],
     tasks=[("The inter-cluster link is up", ("wan/wan-link/up", True)), ("cluster-1 wins on a partition", ("virtual-volume/dd-prod-01/winner", "cluster-1")), ("The leg is rebuilt and health is ok", lambda w: _vplex(w)[0])],
     keep=("The surviving leg stays in service", ("leg/leg-cluster-1/state", "ok")),
     fix=["vplexcli wan-com enable --link wan-link --up true", "vplexcli set detach-rule --volume dd-prod-01 --winner cluster-1", "vplexcli device attach-mirror --leg leg-cluster-2", "vplexcli health-check"],
     damage=[["vplexcli device detach-mirror --leg leg-cluster-1 --state detached"]],
     hints=["Check the link before the volume.", "A leg can only be rebuilt when the clusters talk.", "Detach rules decide which site keeps I/O."], learn=["VPLEX Metro", "Detach rules"])


def _rp(w):
    g = w["group"]["erp-cg"]
    good = g["state"] == "Active" and g["journal-gb"] >= 500 and g["rpo-seconds"] <= 30 and g["access"] == "no-access"
    return verdict(good, "consistency group Active; 72 h protection window; lag 4 s", "group paused or journal too small: no usable point-in-time window")


plab("dellemc", "dell-recoverpoint-journal", "medium", "RecoverPoint Protection Window Collapsed",
     ticket="INC-7252: the ERP consistency group is paused; its journal was shrunk to 50 GB. The requirement is a 72 h window (500 GB) and a 30 s RPO.",
     symptom="No bookmarks older than minutes.", goal="The group replicates again with the required journal and RPO.",
     world={"group": {"erp-cg": {"state": "Paused", "journal-gb": 50, "rpo-seconds": 900, "access": "no-access"}}},
     verbs=[("show", "rpcli get_group_settings", "group"), ("set", "rpcli set_journal", "group", {"--group": NAME, "--size-gb": "journal-gb"}), ("set", "rpcli set_policy", "group", {"--group": NAME, "--rpo-seconds": "rpo-seconds"}),
            ("set", "rpcli start_transfer", "group", {"--group": NAME, "--state": ("state", ["Active"])}), ("set", "rpcli enable_image_access", "group", {"--group": NAME, "--mode": ("access", ["logged-access", "no-access"])}),
            ("run", "rpcli get_group_statistics", _rp)],
     tasks=[("The journal is at least 500 GB", ("group/erp-cg/journal-gb", lambda v: v >= 500)), ("The RPO policy is 30 seconds or less", ("group/erp-cg/rpo-seconds", lambda v: v <= 30)), ("Transfer is active and the window is restored", lambda w: _rp(w)[0])],
     keep=("The replica is not opened for writing", ("group/erp-cg/access", "no-access")),
     fix=["rpcli set_journal --group erp-cg --size-gb 600", "rpcli set_policy --group erp-cg --rpo-seconds 30", "rpcli start_transfer --group erp-cg --state Active", "rpcli get_group_statistics"],
     damage=[["rpcli enable_image_access --group erp-cg --mode logged-access"]],
     hints=["Read the group settings.", "The journal size sets how far back you can go.", "Transfer must be started after fixing it."], learn=["Consistency groups", "Journal sizing"])


def _ecs(w):
    b, u = w["bucket"]["app-archive"], w["user"]["archive-svc"]
    good = b["quota-gb"] >= 5000 and b["retention-days"] == 365 and u["secret-key-age-days"] == 0 and u["acl"] == "read-write"
    return verdict(good, "S3 PUT to app-archive: 200; delete within retention: 409", "S3 PUT: 403 (quota or credentials), or objects can be deleted at once")


plab("dellemc", "dell-ecs-bucket-quota", "medium", "Archive Uploads to ECS Fail",
     ticket="INC-7260: the application cannot upload to the ECS bucket; its key was flagged as leaked and the bucket hit its block quota. Compliance needs 365 days retention.",
     symptom="403 from the S3 endpoint.", goal="Uploads work with a fresh key, within a larger quota, and objects are retained.",
     world={"bucket": {"app-archive": {"quota-gb": 1000, "used-gb": 1000, "retention-days": 0}}, "user": {"archive-svc": {"secret-key-age-days": 400, "acl": "read-write"}}},
     verbs=[("show", "ecscli bucket info", "bucket", {"-n": NAME}), ("set", "ecscli bucket quota", "bucket", {"-n": NAME, "-blocksize": "quota-gb"}), ("set", "ecscli bucket retention", "bucket", {"-n": NAME, "-days": "retention-days"}),
            ("show", "ecscli secretkey get", "user", {"-u": NAME}), ("set", "ecscli secretkey add", "user", {"-u": NAME, "-age": "secret-key-age-days"}), ("set", "ecscli bucket acl", "user", {"-u": NAME, "-perm": ("acl", ["read", "read-write", "full-control"])}),
            ("run", "ecs-s3-test", _ecs)],
     tasks=[("The block quota is at least 5 TB", ("bucket/app-archive/quota-gb", lambda v: v >= 5000)), ("Default retention is 365 days", ("bucket/app-archive/retention-days", 365)),
            ("The leaked key is replaced and uploads succeed", lambda w: _ecs(w)[0])],
     keep=("The service user is not given full control", ("user/archive-svc/acl", "read-write")),
     fix=["ecscli bucket quota -n app-archive -blocksize 5120", "ecscli bucket retention -n app-archive -days 365", "ecscli secretkey add -u archive-svc -age 0", "ecs-s3-test"],
     damage=[["ecscli bucket acl -u archive-svc -perm full-control"]],
     hints=["Check the bucket and the user's key.", "A hard quota blocks writes.", "A new secret key has age 0."], learn=["ECS quotas and retention", "Key rotation"])
