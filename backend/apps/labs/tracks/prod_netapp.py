"""NetApp ONTAP clustershell: SnapVault, FlexClone, FlexGroup, MetroCluster, FPolicy, NFSv4 and S3."""
from .product_kit import NAME, plab, verdict

V = {"-volume": NAME, "-vserver": "vserver"}


def _vault(w):
    r, p = w["relationship"]["svm-dr:vol_db_vault"], w["policy"]["vault-policy"]
    good = r["state"] == "Snapmirrored" and r["policy"] == "vault-policy" and p["keep-daily"] >= 30 and r["schedule"] == "daily"
    return verdict(good, "vault destination holds 30 daily copies; restore of 3-week-old file: ok", "restore of a 3-week-old file: no such Snapshot copy on the destination")


plab("netapp", "na-snapvault-retention", "medium", "No Month-Old Copy of the Database Volume",
     ticket="AUD-61: finance asked for a file from three weeks ago; vol_db_data only keeps a week. A vault relationship to svm-dr was created but never initialised.",
     symptom="The destination has no long-term copies.", goal="A SnapVault relationship keeps 30 daily copies.",
     world={"relationship": {"svm-dr:vol_db_vault": {"source": "svm-prod:vol_db_data", "state": "Uninitialized", "policy": "MirrorAllSnapshots", "schedule": "-"}},
            "policy": {"vault-policy": {"type": "vault", "keep-daily": 7}}},
     verbs=[("show", "snapmirror show", "relationship", {"-destination-path": NAME}), ("set", "snapmirror modify", "relationship", {"-destination-path": NAME, "-policy": ("policy", ["MirrorAllSnapshots", "vault-policy"]), "-schedule": ("schedule", ["daily", "hourly"])}),
            ("set", "snapmirror initialize", "relationship", {"-destination-path": NAME, "-state": ("state", ["Snapmirrored"])}), ("del", "snapmirror delete", "relationship", {"-destination-path": NAME}),
            ("list", "snapmirror policy show", "policy"), ("set", "snapmirror policy modify-rule", "policy", {"-policy": NAME, "-keep": "keep-daily"}),
            ("run", "snapmirror restore-test", _vault)],
     tasks=[("The relationship uses the vault policy on a daily schedule", [("relationship/svm-dr:vol_db_vault/policy", "vault-policy"), ("relationship/svm-dr:vol_db_vault/schedule", "daily")]),
            ("The policy keeps at least 30 daily copies", ("policy/vault-policy/keep-daily", lambda v: v >= 30)), ("The relationship is initialised and an old file restores", lambda w: _vault(w)[0])],
     keep=("The relationship still protects the database volume", ("relationship/svm-dr:vol_db_vault/source", "svm-prod:vol_db_data")),
     fix=["snapmirror policy modify-rule -policy vault-policy -keep 30", "snapmirror modify -destination-path svm-dr:vol_db_vault -policy vault-policy -schedule daily",
          "snapmirror initialize -destination-path svm-dr:vol_db_vault -state Snapmirrored", "snapmirror restore-test"],
     damage=[["snapmirror delete -destination-path svm-dr:vol_db_vault"]],
     hints=["`snapmirror show` gives state and policy.", "Mirror policies keep what the source keeps; vault policies keep their own count.", "Initialise after setting the policy."], learn=["SnapVault policies", "Long-term retention"])


def _clone(w):
    c = w["volume"].get("vol_db_test", {})
    good = c.get("parent") == "vol_db_data" and c.get("junction") == "/db_test" and c.get("space-guarantee") == "none"
    return verdict(good, "test host mounts /db_test; 2 TB visible, 3 GB used", "test host: mount failed, or a full copy filled the aggregate")


plab("netapp", "na-flexclone-test-copy", "easy", "Developers Need a Copy of the 2 TB Database Volume Today",
     ticket="CHG-3310: the test team needs yesterday's production data. The aggregate has only 200 GB free, so a full copy will not fit.",
     symptom="A volume copy fails for lack of space.", goal="A writable thin clone of vol_db_data is mounted at /db_test.",
     world={"volume": {"vol_db_data": {"size-gb": 2048, "parent": "-", "junction": "/db", "space-guarantee": "volume"}}, "snapshot": {"daily.2027-01-01": {"volume": "vol_db_data"}}},
     verbs=[("list", "volume show", "volume"), ("list", "volume snapshot show", "snapshot"),
            ("add", "volume clone create", "volume", {"-flexclone": NAME, "-parent-volume": "parent", "-space-guarantee": ("space-guarantee", ["none", "volume"])}, {"size-gb": 2048, "parent": "-", "junction": "-", "space-guarantee": "volume"}),
            ("set", "volume mount", "volume", {"-volume": NAME, "-junction-path": "junction"}), ("del", "volume delete", "volume", {"-volume": NAME}), ("run", "mount-test", _clone)],
     tasks=[("A clone vol_db_test of vol_db_data exists", ("volume/vol_db_test/parent", "vol_db_data")), ("The clone is thin (no space guarantee)", ("volume/vol_db_test/space-guarantee", "none")),
            ("It is mounted at /db_test and the test host reads it", lambda w: _clone(w)[0])],
     keep=("The production volume is untouched", [("volume/vol_db_data/junction", "/db"), ("volume/vol_db_data/size-gb", 2048)]),
     fix=["volume clone create -flexclone vol_db_test -parent-volume vol_db_data -space-guarantee none", "volume mount -volume vol_db_test -junction-path /db_test", "mount-test"],
     damage=[["volume delete -volume vol_db_data"]],
     hints=["Check the aggregate: a copy will not fit.", "A clone shares blocks with its parent.", "Create the clone, then give it a junction path."], learn=["FlexClone", "Junction paths"])


def _fg(w):
    v = w["volume"]["media"]
    good = v["style"] == "flexgroup" and v["constituents"] >= 8 and v["max-files"] >= 500000000 and v["junction"] == "/media"
    return verdict(good, "ingest: 40k files/s across both nodes; inodes 12%", "ingest: No space left on device (inodes exhausted) and one node at 100% CPU")


plab("netapp", "na-flexgroup-inodes", "medium", "Media Volume Runs Out of Inodes",
     ticket="INC-7310: the ingest of small files fails with 'no space left' although terabytes are free. A single FlexVol on one node takes every write.",
     symptom="Inodes are exhausted on /media.", goal="The namespace scales across nodes as a FlexGroup with room for the files.",
     world={"volume": {"media": {"style": "flexvol", "constituents": 1, "max-files": 100000000, "junction": "/media"}}},
     verbs=[("show", "volume show", "volume", {"-volume": NAME}), ("set", "volume conversion start", "volume", {"-volume": NAME, "-to": ("style", ["flexgroup"])}),
            ("set", "volume expand", "volume", {"-volume": NAME, "-aggr-list-multiplier": "constituents"}), ("set", "volume modify", "volume", {"-volume": NAME, "-files": "max-files", "-junction-path": "junction"}),
            ("run", "ingest-test", _fg)],
     tasks=[("The volume is a FlexGroup", ("volume/media/style", "flexgroup")), ("It has at least 8 constituents", ("volume/media/constituents", lambda v: v >= 8)), ("It holds 500 million files and ingest succeeds", lambda w: _fg(w)[0])],
     keep=("Clients keep the same path", ("volume/media/junction", "/media")),
     fix=["volume conversion start -volume media -to flexgroup", "volume expand -volume media -aggr-list-multiplier 8", "volume modify -volume media -files 600000000", "ingest-test"],
     damage=[["volume modify -volume media -junction-path /media2"]],
     hints=["Check the file count limit and style.", "A FlexGroup spreads constituents over aggregates and nodes.", "Convert, add constituents, then raise max files."], learn=["FlexGroup", "Inode limits"])


def _mc(w):
    c, a = w["cluster"]["cluster-A"], w["aggregate"]
    good = c["mode"] == "normal" and all(x["plex"] == "both-in-sync" for x in a.values())
    return verdict(good, "metrocluster check: OK; both sites serving, mirrors in sync", "metrocluster check: switched over or mirrors not resynchronised")


def _heal(w, name, opts):
    if not w["cluster"]["cluster-B"]["power"]:
        return False, "site B is powered off"
    for a in w["aggregate"].values():
        a["plex"] = "both-in-sync"
    return True, "heal aggregates and root aggregates completed"


def _switchback(w, name, opts):
    if any(a["plex"] != "both-in-sync" for a in w["aggregate"].values()):
        return False, "switchback vetoed: aggregates are not healed"
    w["cluster"]["cluster-A"]["mode"] = w["cluster"]["cluster-B"]["mode"] = "normal"
    return True, "switchback completed"


plab("netapp", "na-metrocluster-switchback", "hard", "MetroCluster Still Switched Over After the Site Returned",
     ticket="INC-7320: site B lost power last night and switched over to site A. Power is back; the cluster still runs switched over.",
     symptom="Site B serves nothing.", goal="The mirrors are healed and both sites serve their own data again.",
     world={"cluster": {"cluster-A": {"mode": "switchover", "power": True}, "cluster-B": {"mode": "waiting-for-switchback", "power": True}}, "aggregate": {"aggr_data_a": {"plex": "one-plex"}, "aggr_data_b": {"plex": "one-plex"}}},
     verbs=[("list", "metrocluster show", "cluster"), ("list", "storage aggregate show", "aggregate"), ("do", "metrocluster heal", _heal, {"-phase": "phase"}),
            ("do", "metrocluster switchback", _switchback), ("set", "metrocluster switchover", "cluster", {"-cluster": NAME, "-mode": ("mode", ["switchover"]), "-power": "power"}), ("run", "metrocluster check", _mc)],
     tasks=[("The aggregates are healed and in sync", lambda w: all(a["plex"] == "both-in-sync" for a in w["aggregate"].values())), ("The cluster is switched back", ("cluster/cluster-A/mode", "normal")), ("The check passes", lambda w: _mc(w)[0])],
     keep=("Both sites stay powered and no new switchover is forced", [("cluster/cluster-A/mode", lambda v: v in ("normal", "switchover")), ("cluster/cluster-A/power", True), ("cluster/cluster-B/power", True)]),
     fix=["metrocluster heal -phase aggregates", "metrocluster switchback", "metrocluster check"],
     damage=[["metrocluster switchover -cluster cluster-B -power false"]],
     hints=["`metrocluster show` and the aggregates.", "Heal before switchback.", "Switchback is refused until both plexes are in sync."], learn=["Switchover, heal, switchback", "SyncMirror plexes"])


def _fp(w):
    p, e = w["policy"]["block-ransomware"], w["event"]["cifs-events"]
    good = p["enabled"] and p["mandatory"] and "locky" in p["blocked-extensions"] and {"create", "rename"} <= set(e["operations"])
    return verdict(good, "write report.locky: Access denied; write report.docx: ok", "write report.locky: succeeded")


plab("netapp", "na-fpolicy-block-extensions", "medium", "Ransomware Extensions Can Be Written to the Share",
     ticket="SEC-501: a test wrote .locky and .encrypted files to the finance share. Native FPolicy must block them.", symptom="Suspicious extensions are accepted.",
     goal="Writes and renames to ransomware extensions are denied; normal files still work.",
     world={"event": {"cifs-events": {"protocol": "cifs", "operations": ["open"]}}, "policy": {"block-ransomware": {"engine": "native", "blocked-extensions": [], "mandatory": False, "enabled": False}}},
     verbs=[("show", "vserver fpolicy policy event show", "event"), ("set", "vserver fpolicy policy event modify", "event", {"-event-name": NAME, "-file-operations": "operations"}),
            ("show", "vserver fpolicy policy show", "policy"), ("set", "vserver fpolicy policy scope modify", "policy", {"-policy-name": NAME, "-file-extensions-to-include": "blocked-extensions"}),
            ("set", "vserver fpolicy policy modify", "policy", {"-policy-name": NAME, "-is-mandatory": "mandatory"}), ("set", "vserver fpolicy enable", "policy", {"-policy-name": NAME, "-enabled": "enabled"}),
            ("run", "write-test", _fp)],
     tasks=[("Create and rename operations are monitored", ("event/cifs-events/operations", lambda v: {"create", "rename"} <= set(v))), ("The scope lists locky and encrypted", ("policy/block-ransomware/blocked-extensions", lambda v: {"locky", "encrypted"} <= set(v))),
            ("The policy is mandatory, enabled and blocks the write", lambda w: _fp(w)[0])],
     keep=("Office documents are not blocked", ("policy/block-ransomware/blocked-extensions", lambda v: not {"docx", "xlsx", "pdf"} & set(v))),
     fix=["vserver fpolicy policy event modify -event-name cifs-events -file-operations open,create,rename", "vserver fpolicy policy scope modify -policy-name block-ransomware -file-extensions-to-include locky,encrypted",
          "vserver fpolicy policy modify -policy-name block-ransomware -is-mandatory true", "vserver fpolicy enable -policy-name block-ransomware -enabled true", "write-test"],
     damage=[["vserver fpolicy policy scope modify -policy-name block-ransomware -file-extensions-to-include locky,encrypted,docx"]],
     hints=["Try `write-test`.", "Event, scope, mandatory flag and enablement are all needed.", "Never block ordinary document types."], learn=["Native FPolicy", "Events and scope"])


def _nfs4(w):
    s, v, e = w["nfs"]["svm-prod"], w["volume"]["vol_web_data"], w["rule"]["web-rule"]
    good = s["v4.1"] and s["v4-id-domain"] == "fixitlab.local" and v["security-style"] == "unix" and e["protocol"] == ["nfs4"] and e["superuser"] == "none"
    return verdict(good, "web-prod-01: mount -o vers=4.1 ok; files owned by deploy:web", "web-prod-01: mount vers=4.1 denied, or files owned by nobody:nobody")


plab("netapp", "na-nfsv4-nobody", "medium", "NFSv4 Mount Shows Every File as nobody",
     ticket="INC-7330: web-prod-01 moved to NFSv4.1 and files appear as nobody:nobody; the security standard also bans NFSv3 for this volume and root access from clients.",
     symptom="Ownership is lost over NFSv4.", goal="NFSv4.1 works with correct ownership and the export allows only NFSv4 without client root.",
     world={"nfs": {"svm-prod": {"v3": True, "v4.1": False, "v4-id-domain": "defaultv4iddomain.com"}}, "volume": {"vol_web_data": {"security-style": "unix"}}, "rule": {"web-rule": {"clientmatch": "10.20.30.0/24", "protocol": ["nfs3"], "superuser": "sys"}}},
     verbs=[("show", "vserver nfs show", "nfs"), ("set", "vserver nfs modify", "nfs", {"-vserver": NAME, "-v4.1": "v4.1", "-v4-id-domain": "v4-id-domain"}),
            ("show", "vserver export-policy rule show", "rule"), ("set", "vserver export-policy rule modify", "rule", {"-rule": NAME, "-protocol": "protocol", "-superuser": ("superuser", ["none", "sys", "any"]), "-clientmatch": "clientmatch"}),
            ("run", "mount-test", _nfs4)],
     tasks=[("NFSv4.1 is enabled with the company ID domain", [("nfs/svm-prod/v4.1", True), ("nfs/svm-prod/v4-id-domain", "fixitlab.local")]), ("The export allows NFSv4 only and no client root", [("rule/web-rule/protocol", ["nfs4"]), ("rule/web-rule/superuser", "none")]),
            ("The mount works with correct ownership", lambda w: _nfs4(w)[0])],
     keep=("The export stays limited to the server subnet", ("rule/web-rule/clientmatch", "10.20.30.0/24")),
     fix=["vserver nfs modify -vserver svm-prod -v4.1 true -v4-id-domain fixitlab.local", "vserver export-policy rule modify -rule web-rule -protocol nfs4 -superuser none", "mount-test"],
     damage=[["vserver export-policy rule modify -rule web-rule -clientmatch 0.0.0.0/0"]],
     hints=["Check the NFS server options and the export rule.", "NFSv4 maps names with an ID domain that must match the clients.", "Clients use the domain fixitlab.local."], learn=["NFSv4 ID domain", "Export rules"])


def _s3(w):
    s, b, u = w["server"]["svm-prod"], w["bucket"]["app-reports"], w["user"]["report-svc"]
    good = s["enabled"] and s["https"] and b["allow"] == ["report-svc:GetObject", "report-svc:PutObject"] and u["has-key"]
    return verdict(good, "aws s3 cp report.pdf s3://app-reports/ --endpoint https://s3.fixitlab.local: upload ok", "upload: Could not connect, or AccessDenied")


plab("netapp", "na-ontap-s3-bucket", "medium", "Application Cannot Use the ONTAP S3 Bucket",
     ticket="INC-7340: the reporting app was told to use S3 on ONTAP; the server is not enabled, the user has no key and the bucket grants nothing.",
     symptom="Connections to the S3 endpoint fail.", goal="report-svc reads and writes app-reports over HTTPS with least privilege.",
     world={"server": {"svm-prod": {"enabled": False, "https": False}}, "bucket": {"app-reports": {"size-gb": 500, "allow": []}}, "user": {"report-svc": {"has-key": False}}},
     verbs=[("show", "vserver object-store-server show", "server"), ("set", "vserver object-store-server modify", "server", {"-vserver": NAME, "-is-http-enabled": "enabled", "-is-https-enabled": "https"}),
            ("show", "vserver object-store-server user show", "user"), ("set", "vserver object-store-server user regenerate-keys", "user", {"-user": NAME, "-has-key": "has-key"}),
            ("show", "vserver object-store-server bucket show", "bucket"), ("set", "vserver object-store-server bucket policy add-statement", "bucket", {"-bucket": NAME, "-allow": "allow"}),
            ("run", "s3-test", _s3)],
     tasks=[("The object server is on with HTTPS", [("server/svm-prod/enabled", True), ("server/svm-prod/https", True)]), ("report-svc has keys", ("user/report-svc/has-key", True)),
            ("The bucket allows that user to get and put only, and the upload works", lambda w: _s3(w)[0])],
     keep=("No wildcard grant is added", ("bucket/app-reports/allow", lambda v: not any("*" in x for x in v))),
     fix=["vserver object-store-server modify -vserver svm-prod -is-http-enabled true -is-https-enabled true", "vserver object-store-server user regenerate-keys -user report-svc -has-key true",
          "vserver object-store-server bucket policy add-statement -bucket app-reports -allow report-svc:GetObject,report-svc:PutObject", "s3-test"],
     damage=[["vserver object-store-server bucket policy add-statement -bucket app-reports -allow '*:*'"]],
     hints=["Check server, user and bucket in turn.", "HTTPS is required by the client.", "The statement names user:action pairs."], learn=["ONTAP S3", "Bucket policies"])
