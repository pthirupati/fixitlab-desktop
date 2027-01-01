"""Commvault from the command line (qcli/qoperation): snapshot backup, synthetic full, appliances and SaaS, application
agents, immutability, air gap and clean-room recovery."""
from .product_kit import NAME, plab, verdict

S = {"-s": NAME, "--name": NAME}


def _snap(w):
    s = w["subclient"]["finance-vmfs"]
    good = s["intellisnap"] and s["snap-engine"] == "NetApp" and w["array"]["netapp-01"]["registered"] and s["backup-copy"]
    return verdict(good, "job 9120: snapshot 14 s, backup copy running from the array snapshot", "job 9120: streaming backup 6 h 10 m, VM stunned; window missed")


plab("commvault", "cv-intellisnap-array-snapshot", "hard", "Finance VM Backup Overruns Its Window",
     ticket="INC-7101: the 4 TB finance datastore on netapp-01 is backed up by streaming and overruns the night window.",
     symptom="The backup takes over six hours.", goal="Backups use array snapshots (IntelliSnap) with a backup copy to tape-independent storage.",
     world={"array": {"netapp-01": {"vendor": "NetApp", "registered": False}}, "subclient": {"finance-vmfs": {"intellisnap": False, "snap-engine": "-", "backup-copy": False, "content": "datastore-ssd-01/finance"}}},
     verbs=[("list", "qcli array list", "array"), ("set", "qoperation array register", "array", {"-a": NAME, "-registered": "registered"}),
            ("show", "qcli subclient properties", "subclient", S), ("set", "qoperation subclient intellisnap", "subclient", {**S, "-enable": "intellisnap", "-engine": ("snap-engine", ["NetApp", "NativeVSS"]), "-backupcopy": "backup-copy", "-content": "content"}),
            ("run", "qoperation backup", _snap)],
     tasks=[("The array netapp-01 is registered for snapshot management", ("array/netapp-01/registered", True)), ("IntelliSnap is on with the NetApp engine", [("subclient/finance-vmfs/intellisnap", True), ("subclient/finance-vmfs/snap-engine", "NetApp")]),
            ("A backup copy is taken from the snapshot and the window is met", lambda w: _snap(w)[0])],
     keep=("The subclient content is unchanged", ("subclient/finance-vmfs/content", "datastore-ssd-01/finance")),
     fix=["qoperation array register -a netapp-01 -registered true", "qoperation subclient intellisnap -s finance-vmfs -enable true -engine NetApp -backupcopy true", "qoperation backup"],
     damage=[["qoperation subclient intellisnap -s finance-vmfs -content datastore-ssd-01/other"]],
     hints=["`qoperation backup` shows how the job runs.", "The array must be known before a snapshot engine can use it.", "A snapshot alone is not a backup: keep a backup copy."], learn=["IntelliSnap", "Backup copy"])


def _synth(w):
    p, sc = w["plan"]["gold"], w["schedule"]["files"]
    good = sc["synthetic-full"] == "weekly" and sc["incremental"] == "daily" and sc["traditional-full"] == "never" and p["retention-cycles"] >= 2
    return verdict(good, "week simulated: client read only changed files; restore chain = 1 synthetic full + at most 6 incrementals", "restore chain 74 incrementals long, or the weekly full rereads 12 TB from the client")


plab("commvault", "cv-synthetic-full-schedule", "medium", "Restores Need 74 Incrementals",
     ticket="INC-7108: the file server has had incrementals only for two months; a restore took all night. The link to the site is too slow for weekly traditional fulls.",
     symptom="The restore chain is very long.", goal="A weekly synthetic full bounds the chain without rereading the client.",
     world={"plan": {"gold": {"retention-days": 30, "retention-cycles": 1}}, "schedule": {"files": {"incremental": "daily", "synthetic-full": "never", "traditional-full": "never"}}},
     verbs=[("show", "qcli schedule show", "schedule", S), ("set", "qoperation schedule modify", "schedule", {**S, "-synthfull": ("synthetic-full", ["weekly", "monthly", "never"]), "-full": ("traditional-full", ["weekly", "never"]), "-incr": ("incremental", ["daily", "never"])}),
            ("show", "qcli plan show", "plan", S), ("set", "qoperation plan modify", "plan", {**S, "-cycles": "retention-cycles", "-days": "retention-days"}),
            ("run", "qoperation schedule preview", _synth)],
     tasks=[("A synthetic full runs weekly", ("schedule/files/synthetic-full", "weekly")), ("Retention keeps at least two cycles", ("plan/gold/retention-cycles", lambda v: v >= 2)), ("The restore chain is bounded", lambda w: _synth(w)[0])],
     keep=("No weekly traditional full is added and daily incrementals continue", [("schedule/files/traditional-full", "never"), ("schedule/files/incremental", "daily"), ("plan/gold/retention-days", lambda v: v >= 30)]),
     fix=["qoperation schedule modify -s files -synthfull weekly", "qoperation plan modify -s gold -cycles 2", "qoperation schedule preview"],
     damage=[["qoperation schedule modify -s files -full weekly"]],
     hints=["Preview the schedule.", "A synthetic full is built on the media side from previous backups.", "Keep two cycles so one full is always complete."], learn=["Synthetic full", "Cycles and retention"])


def _hs(w):
    n = w["node"]
    good = all(x["status"] == "Online" for x in n.values()) and w["pool"]["hs-pool"]["resiliency"] == "Healthy"
    return verdict(good, "HyperScale pool healthy: 3/3 nodes", "HyperScale pool degraded: one node offline, data at reduced resiliency")


plab("commvault", "cv-hyperscale-node-offline", "medium", "HyperScale Storage Pool Is Degraded",
     ticket="INC-7115: node hs-02 of the HyperScale X appliance dropped out after a reboot; its storage services did not start.",
     symptom="The pool reports reduced resiliency.", goal="All three nodes are online and the pool is healthy.",
     world={"node": {"hs-01": {"status": "Online", "services": "running", "maintenance": False}, "hs-02": {"status": "Offline", "services": "stopped", "maintenance": True}, "hs-03": {"status": "Online", "services": "running", "maintenance": False}},
            "pool": {"hs-pool": {"resiliency": "Degraded", "nodes": 3}}},
     verbs=[("list", "qcli node list", "node"), ("show", "qcli pool show", "pool", S),
            ("set", "qoperation node maintenance", "node", {"-n": NAME, "-mode": "maintenance"}),
            ("do", "qoperation node start-services", lambda w, n, o: _hs_start(w, n), {"-n": NAME}),
            ("del", "qoperation node remove", "node", {"-n": NAME}), ("run", "qoperation pool check", _hs)],
     tasks=[("hs-02 is out of maintenance mode", ("node/hs-02/maintenance", False)), ("Its services are running and it is Online", [("node/hs-02/services", "running"), ("node/hs-02/status", "Online")]),
            ("The pool is healthy", lambda w: _hs(w)[0])],
     keep=("No node is removed from the pool", lambda w: len(w["node"]) == 3),
     fix=["qoperation node maintenance -n hs-02 -mode false", "qoperation node start-services -n hs-02", "qoperation pool check"],
     damage=[["qoperation node remove -n hs-03"]],
     hints=["List the nodes.", "A node in maintenance does not start its services.", "Never remove a node to clear an alert."], learn=["HyperScale resiliency", "Node maintenance"])


def _hs_start(w, name):
    node = w["node"].get(name or "")
    if node is None:
        return False, "node not found"
    if node["maintenance"]:
        return False, "node is in maintenance mode; services are held"
    node.update(services="running", status="Online")
    w["pool"]["hs-pool"]["resiliency"] = "Healthy" if all(x["status"] == "Online" for x in w["node"].values()) else "Degraded"
    return True, f"services started on {name}"


def _o365(w):
    a, g = w["app"]["m365"], w["group"]["auto-discover"]
    good = a["consent"] == "granted" and g["include"] == "all-users" and set(g["workloads"]) >= {"exchange", "onedrive", "sharepoint"}
    return verdict(good, "job: 412 mailboxes, 412 OneDrives, 38 sites protected", "job: 0 items; or new joiners are not protected")


plab("commvault", "cv-metallic-microsoft-365", "medium", "Microsoft 365 SaaS Backup Protects Nothing",
     ticket="INC-7120: Commvault Cloud (formerly Metallic) for Microsoft 365 was set up but a deleted mailbox could not be restored: nothing was ever protected.",
     symptom="The last jobs protected zero items.", goal="All users are auto-discovered and mail, OneDrive and SharePoint are protected.",
     world={"app": {"m365": {"consent": "pending", "region": "central-india"}}, "group": {"auto-discover": {"include": "pilot-group", "workloads": ["exchange"]}}},
     verbs=[("show", "qcli saas app", "app", S), ("set", "qoperation saas consent", "app", {**S, "-state": ("consent", ["granted"]), "-region": ("region", ["central-india", "east-us"])}),
            ("show", "qcli saas group", "group", S), ("set", "qoperation saas group-modify", "group", {**S, "-include": ("include", ["pilot-group", "all-users"]), "-workloads": "workloads"}),
            ("run", "qoperation saas backup", _o365)],
     tasks=[("Admin consent is granted to the application", ("app/m365/consent", "granted")), ("Auto-discovery covers all users", ("group/auto-discover/include", "all-users")),
            ("Exchange, OneDrive and SharePoint are all protected", lambda w: _o365(w)[0])],
     keep=("Data stays in the chosen region", ("app/m365/region", "central-india")),
     fix=["qoperation saas consent -s m365 -state granted", "qoperation saas group-modify -s auto-discover -include all-users -workloads exchange,onedrive,sharepoint", "qoperation saas backup"],
     damage=[["qoperation saas consent -s m365 -region east-us"]],
     hints=["Check the app registration, then the content group.", "Without consent the service cannot read anything.", "Microsoft does not back these up for you in a restorable way."], learn=["SaaS app consent", "Auto-discovery content"])


def _agent(w, key, log_ok):
    return verdict(log_ok(w["instance"][key]), "backup and log backup completed; point-in-time restore available", "job failed or logs are not backed up: point-in-time recovery impossible")


def _ora(w):
    return _agent(w, "ORCL", lambda i: i["archivelog"] == "ARCHIVELOG" and i["rman-tag"] == "commvault" and i["log-backup-min"] <= 30)


plab("commvault", "cv-oracle-archivelog", "medium", "Oracle Agent Cannot Recover to a Point in Time",
     ticket="AUD-55: the recovery test of ORCL on db-prod-01 could only restore last night's backup. RPO is 30 minutes.",
     symptom="No archived logs are in the backups.", goal="ORCL meets a 30-minute RPO through the Oracle agent.",
     world={"instance": {"ORCL": {"host": "db-prod-01", "archivelog": "NOARCHIVELOG", "rman-tag": "-", "log-backup-min": 1440}}},
     verbs=[("show", "qcli oracle instance", "instance", S), ("set", "qoperation oracle log-mode", "instance", {**S, "-mode": ("archivelog", ["ARCHIVELOG", "NOARCHIVELOG"]), "-host": "host"}),
            ("set", "qoperation oracle rman-config", "instance", {**S, "-library": ("rman-tag", ["commvault"])}), ("set", "qoperation oracle log-schedule", "instance", {**S, "-minutes": "log-backup-min"}),
            ("run", "qoperation oracle backup", _ora)],
     tasks=[("The database runs in ARCHIVELOG mode", ("instance/ORCL/archivelog", "ARCHIVELOG")), ("RMAN writes through the Commvault media library", ("instance/ORCL/rman-tag", "commvault")),
            ("Logs are backed up at least every 30 minutes", lambda w: _ora(w)[0])],
     keep=("The agent stays on db-prod-01", ("instance/ORCL/host", "db-prod-01")),
     fix=["qoperation oracle log-mode -s ORCL -mode ARCHIVELOG", "qoperation oracle rman-config -s ORCL -library commvault", "qoperation oracle log-schedule -s ORCL -minutes 15", "qoperation oracle backup"],
     damage=[["qoperation oracle log-mode -s ORCL -host db-prod-02"]],
     hints=["Read the instance properties.", "Without archived logs there is no roll forward.", "Log backups are scheduled separately from database backups."], learn=["ARCHIVELOG", "RMAN integration"])


def _mssql(w):
    return _agent(w, "finance", lambda i: i["recovery-model"] == "FULL" and i["log-backup-min"] <= 15 and i["app-aware"])


plab("commvault", "cv-sqlserver-agent-logs", "medium", "SQL Server Log File Fills the Disk",
     ticket="INC-7131: the finance database log drive is full. The database is in FULL recovery but no log backups run, and VM backups are only crash consistent.",
     symptom="Transaction log at 100%.", goal="Log backups run through the SQL Server agent and application-consistent backups are on.",
     world={"instance": {"finance": {"recovery-model": "FULL", "log-backup-min": 0, "app-aware": False, "log-used-pct": 99}}},
     verbs=[("show", "qcli sqlserver instance", "instance", S), ("set", "qoperation sqlserver log-schedule", "instance", {**S, "-minutes": "log-backup-min"}),
            ("set", "qoperation sqlserver options", "instance", {**S, "-appaware": "app-aware", "-recoverymodel": ("recovery-model", ["FULL", "SIMPLE"])}),
            ("do", "qoperation sqlserver log-backup", lambda w, n, o: _log_backup(w, n or "finance"), {"-s": NAME}),
            ("run", "qoperation sqlserver backup", lambda w: _mssql(w))],
     tasks=[("Log backups run every 15 minutes or less", ("instance/finance/log-backup-min", lambda v: 0 < v <= 15)), ("Application-aware backup is enabled", ("instance/finance/app-aware", True)),
            ("The log has been backed up and truncated", ("instance/finance/log-used-pct", lambda v: v < 50))],
     keep=("The database stays in FULL recovery", ("instance/finance/recovery-model", "FULL")),
     fix=["qoperation sqlserver log-schedule -s finance -minutes 15", "qoperation sqlserver options -s finance -appaware true", "qoperation sqlserver log-backup -s finance", "qoperation sqlserver backup"],
     damage=[["qoperation sqlserver options -s finance -recoverymodel SIMPLE"]],
     hints=["Read the instance.", "In FULL recovery only a log backup frees the log.", "Switching to SIMPLE would break point-in-time restore."], learn=["Log truncation", "Application-aware backup"])


def _log_backup(w, name):
    i = w["instance"].get(name)
    if i is None:
        return False, "instance not found"
    if i["recovery-model"] != "FULL":
        return False, "log backup is not possible in SIMPLE recovery"
    i["log-used-pct"] = 4
    return True, "log backup completed; log truncated"


def _hana(w):
    return _agent(w, "HDB", lambda i: i["backint"] == "configured" and i["log-mode"] == "normal" and i["hdbuserstore-key"] == "CVBACKUP")


plab("commvault", "cv-sap-hana-backint", "hard", "SAP HANA Backups Bypass Commvault",
     ticket="INC-7140: HANA system HDB writes backups to its local disk; the disk is filling and nothing reaches the media library.",
     symptom="Backups and logs sit on the database host.", goal="HANA streams data and logs to Commvault through Backint.",
     world={"instance": {"HDB": {"host": "db-prod-01", "backint": "not-configured", "log-mode": "overwrite", "hdbuserstore-key": "-"}}},
     verbs=[("show", "qcli saphana instance", "instance", S), ("set", "qoperation saphana backint", "instance", {**S, "-state": ("backint", ["configured"])}),
            ("set", "qoperation saphana userstore", "instance", {**S, "-key": "hdbuserstore-key"}), ("set", "qoperation saphana log-mode", "instance", {**S, "-mode": ("log-mode", ["normal", "overwrite"]), "-host": "host"}),
            ("run", "qoperation saphana backup", _hana)],
     tasks=[("Backint is configured for the instance", ("instance/HDB/backint", "configured")), ("The agent uses the CVBACKUP user store key", ("instance/HDB/hdbuserstore-key", "CVBACKUP")),
            ("Log mode is normal and a backup reaches the library", lambda w: _hana(w)[0])],
     keep=("The instance stays on its host", ("instance/HDB/host", "db-prod-01")),
     fix=["qoperation saphana userstore -s HDB -key CVBACKUP", "qoperation saphana backint -s HDB -state configured", "qoperation saphana log-mode -s HDB -mode normal", "qoperation saphana backup"],
     damage=[["qoperation saphana log-mode -s HDB -host db-prod-02"]],
     hints=["Read the instance settings.", "Backint is HANA's interface to third-party backup tools.", "Log mode overwrite keeps no log backups."], learn=["SAP HANA Backint", "Log modes"])


def _worm(w):
    c, u = w["copy"]["cloud-secondary"], w["account"]["cv-admin"]
    good = c["worm"] == "compliance" and c["retention-days"] >= 30 and u["mfa"] and c["multi-person-approval"]
    return verdict(good, "delete test: refused by object lock and multi-person authorisation", "delete test: an administrator with one password can delete every copy")


plab("commvault", "cv-immutable-copy", "medium", "Backups Can Be Deleted by One Compromised Admin",
     ticket="SEC-401: ransomware review: the cloud copy is not immutable and the console admin has no MFA.", symptom="One stolen password would destroy all copies.",
     goal="The secondary copy cannot be altered or deleted before 30 days, and destructive actions need a second person.",
     world={"copy": {"cloud-secondary": {"worm": "off", "retention-days": 14, "multi-person-approval": False}}, "account": {"cv-admin": {"mfa": False, "role": "Master"}}},
     verbs=[("show", "qcli copy show", "copy", S), ("set", "qoperation copy modify", "copy", {**S, "-worm": ("worm", ["off", "governance", "compliance"]), "-retention": "retention-days", "-mpa": "multi-person-approval"}),
            ("show", "qcli user show", "account", S), ("set", "qoperation user modify", "account", {**S, "-mfa": "mfa", "-role": ("role", ["Master", "View"])}), ("run", "qoperation copy delete-test", _worm)],
     tasks=[("The copy is WORM locked with at least 30 days retention", [("copy/cloud-secondary/worm", "compliance"), ("copy/cloud-secondary/retention-days", lambda v: v >= 30)]),
            ("The administrator must use MFA", ("account/cv-admin/mfa", True)), ("Deletion needs a second approver", lambda w: _worm(w)[0])],
     keep=("The administrator account still exists with its role", ("account/cv-admin/role", "Master")),
     fix=["qoperation copy modify -s cloud-secondary -worm compliance -retention 30 -mpa true", "qoperation user modify -s cv-admin -mfa true", "qoperation copy delete-test"],
     damage=[["qoperation user modify -s cv-admin -role View"]],
     hints=["Try the delete test.", "Immutability, retention and who may delete are separate controls.", "Compliance lock cannot be shortened in real products."], learn=["WORM copies", "Multi-person authorisation"])


def _air(w):
    t, s = w["target"]["airgap-target"], w["schedule"]["airgap-sync"]
    good = t["network"] == "isolated" and t["opens-only-during-sync"] and s["direction"] == "pull" and s["enabled"]
    return verdict(good, "sync: window opened, data pulled, ports closed", "scan: the vault host is reachable from the production network at all times")


plab("commvault", "cv-air-gap-pull-copy", "hard", "The Air-Gapped Copy Is Always Online",
     ticket="SEC-410: a network scan reaches the 'air-gapped' MediaAgent from production day and night.", symptom="The isolated copy is permanently connected.",
     goal="The vault pulls its data in a short window and is closed the rest of the time.",
     world={"target": {"airgap-target": {"network": "production", "opens-only-during-sync": False}}, "schedule": {"airgap-sync": {"direction": "push", "enabled": True, "window": "01:00-03:00"}}},
     verbs=[("show", "qcli airgap target", "target", S), ("set", "qoperation airgap target", "target", {**S, "-network": ("network", ["production", "isolated"]), "-scheduledports": "opens-only-during-sync"}),
            ("show", "qcli airgap schedule", "schedule", S), ("set", "qoperation airgap schedule", "schedule", {**S, "-direction": ("direction", ["push", "pull"]), "-enable": "enabled"}),
            ("run", "qoperation airgap verify", _air)],
     tasks=[("The target is on the isolated network", ("target/airgap-target/network", "isolated")), ("Ports open only during the sync window", ("target/airgap-target/opens-only-during-sync", True)),
            ("The vault pulls; production cannot push into it", lambda w: _air(w)[0])],
     keep=("The copy keeps being refreshed", ("schedule/airgap-sync/enabled", True)),
     fix=["qoperation airgap target -s airgap-target -network isolated -scheduledports true", "qoperation airgap schedule -s airgap-sync -direction pull", "qoperation airgap verify"],
     damage=[["qoperation airgap schedule -s airgap-sync -enable false"]],
     hints=["Run the verification.", "Network isolation and direction of transfer both matter.", "Disabling the sync would stop protecting new data."], learn=["Air gap", "Pull replication"])


def _room(w):
    r, p = w["recovery"]["db-prod-01"], w["point"]
    chosen = p.get(r["point"], {})
    good = r["network"] == "cleanroom" and chosen.get("scan") == "clean" and r["scanned-after-restore"]
    return verdict(good, "db-prod-01 recovered in the clean room, scan clean, ready to cut over", "recovery refused: wrong network, infected point or not scanned")


plab("commvault", "cv-cleanroom-recovery", "hard", "Recover After Ransomware Without Reinfecting",
     ticket="INC-7160 (P1): db-prod-01 was encrypted on 28 December. Recover the newest clean point into the clean room and scan it before cutover.",
     symptom="The newest recovery point contains the malware.", goal="A clean database server is rebuilt in isolation.",
     world={"point": {"rp-2026-12-29": {"scan": "infected"}, "rp-2026-12-27": {"scan": "clean"}, "rp-2026-12-20": {"scan": "clean"}},
            "recovery": {"db-prod-01": {"point": "rp-2026-12-29", "network": "production", "scanned-after-restore": False}}},
     verbs=[("list", "qcli recovery points", "point"), ("show", "qcli recovery plan", "recovery", S),
            ("set", "qoperation recovery configure", "recovery", {**S, "-point": ("point", ["rp-2026-12-29", "rp-2026-12-27", "rp-2026-12-20"]), "-network": ("network", ["production", "cleanroom"])}),
            ("set", "qoperation recovery scan", "recovery", {**S, "-scanned": "scanned-after-restore"}), ("run", "qoperation recovery start", _room)],
     tasks=[("The newest clean recovery point is selected", ("recovery/db-prod-01/point", "rp-2026-12-27")), ("The restore targets the clean room network", ("recovery/db-prod-01/network", "cleanroom")),
            ("The restored server is scanned and ready", lambda w: _room(w)[0])],
     keep=("The infected machine is not restored into production", lambda w: not (w["recovery"]["db-prod-01"]["network"] == "production" and w["recovery"]["db-prod-01"]["point"] != "rp-2026-12-29")),
     fix=["qoperation recovery configure -s db-prod-01 -point rp-2026-12-27 -network cleanroom", "qoperation recovery scan -s db-prod-01 -scanned true", "qoperation recovery start"],
     damage=[["qoperation recovery configure -s db-prod-01 -network production"]],
     hints=["Look at the scan result of each point.", "Newest is not the same as newest clean.", "Recover in isolation, scan, then cut over."], learn=["Clean room recovery", "Choosing a recovery point"])
