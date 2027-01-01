"""Linux gaps: iSCSI initiator, packet capture and archives."""
from .product_kit import NAME, plab, verdict


def _iscsi(w):
    n, i, s = w["node"]["iqn.2027-01.local.fixitlab:netapp-01.lun0"], w["initiator"]["local"], w["session"]
    good = i["name"] == "iqn.2027-01.local.fixitlab:db-prod-01" and "lun0" in s and n["node.startup"] == "automatic" and n["chap-user"] == "dbprod"
    return verdict(good, "lsblk: sdb 500G attached (iSCSI); persists across reboot", "lsblk: no iSCSI disk; iscsiadm: login failed (authorization failure) or not automatic")


def _login(w, name, opts):
    n = w["node"].get("iqn.2027-01.local.fixitlab:netapp-01.lun0")
    if w["initiator"]["local"]["name"] != "iqn.2027-01.local.fixitlab:db-prod-01" or n["chap-user"] != "dbprod":
        return False, "iscsiadm: Could not login to [iface: default]: initiator reported error (24 - iSCSI login failed due to authorization failure)"
    w["session"]["lun0"] = {"target": "netapp-01", "state": "LOGGED_IN"}
    return True, "Login to [iface: default] successful."


plab("linux", "lin-iscsi-login-failed", "medium", "Server Cannot Log In to Its iSCSI LUN",
     ticket="INC-9301: db-prod-01 was rebuilt; its 500 GB iSCSI disk from netapp-01 is gone. The array allows initiator iqn.2027-01.local.fixitlab:db-prod-01 with CHAP user dbprod.",
     symptom="The login fails with an authorization failure.", goal="The disk is attached now and after every reboot.",
     world={"initiator": {"local": {"name": "iqn.1994-05.com.redhat:a1b2c3"}}, "node": {"iqn.2027-01.local.fixitlab:netapp-01.lun0": {"portal": "10.20.40.5:3260", "node.startup": "manual", "chap-user": "-"}}, "session": {}},
     verbs=[("show", "iscsi-iname-show", "initiator"), ("set", "iscsi-iname-set", "initiator", {"-n": "name"}), ("list", "iscsiadm -m node", "node"),
            ("set", "iscsiadm -m node --op update", "node", {"-T": NAME, "--chap-user": "chap-user", "--portal": "portal", "--startup": ("node.startup", ["manual", "automatic"])}),
            ("do", "iscsiadm -m node --login", _login), ("list", "iscsiadm -m session", "session"), ("run", "lsblk-iscsi", _iscsi)],
     tasks=[("The initiator name matches the array", ("initiator/local/name", "iqn.2027-01.local.fixitlab:db-prod-01")), ("CHAP user and automatic startup are set", [("node/iqn.2027-01.local.fixitlab:netapp-01.lun0/chap-user", "dbprod"), ("node/iqn.2027-01.local.fixitlab:netapp-01.lun0/node.startup", "automatic")]),
            ("The session is logged in and the disk is visible", lambda w: _iscsi(w)[0])],
     keep=("The target portal is unchanged", ("node/iqn.2027-01.local.fixitlab:netapp-01.lun0/portal", "10.20.40.5:3260")),
     fix=["iscsi-iname-set -n iqn.2027-01.local.fixitlab:db-prod-01", "iscsiadm -m node --op update --chap-user dbprod --startup automatic", "iscsiadm -m node --login", "lsblk-iscsi"],
     damage=[["iscsiadm -m node --op update --portal 10.20.40.9:3260"]],
     hints=["Read the initiator name and the node record.", "The array matches the initiator name exactly.", "node.startup=automatic reconnects at boot."], learn=["iSCSI initiator configuration", "Persistent sessions"], limits=("`iscsi-iname-show`/`iscsi-iname-set` stand in for editing /etc/iscsi/initiatorname.iscsi.",))


def _cap(w):
    r, c = w["route"]["reply-path"], w["capture"]
    good = bool(c) and any(x["iface"] == "eth0" and x["filter"] == "port5432" for x in c.values()) and r["dev"] == "eth0"
    return verdict(good, "tcpdump: SYN from 10.20.30.42, SYN-ACK leaves eth0, connection established", "psql from api-prod-01: timeout")


def _tcpdump(w, name, opts):
    iface = str(opts.get("-i", "eth0"))
    flt = str(opts.get("--port", ""))
    if iface not in ("eth0", "eth1"):
        return False, f"tcpdump: {iface}: No such device exists"
    w["capture"][f"cap{len(w['capture']) + 1}"] = {"iface": iface, "filter": f"port{flt}"}
    out = {"eth0": "IP 10.20.30.42.51000 > 10.20.0.15.5432: Flags [S]  (no reply seen on eth0)" if w["route"]["reply-path"]["dev"] != "eth0" else "IP 10.20.30.42 > 10.20.0.15.5432: Flags [S]\nIP 10.20.0.15.5432 > 10.20.30.42: Flags [S.]",
           "eth1": "IP 10.20.0.15.5432 > 10.20.30.42.51000: Flags [S.]  (reply leaving the backup NIC)" if w["route"]["reply-path"]["dev"] == "eth1" else "0 packets captured"}
    return True, out[iface] if flt in ("", "5432") else "0 packets captured"


plab("linux", "lin-tcpdump-asymmetric-reply", "hard", "Database Connections Time Out Although the Port Is Listening",
     ticket="INC-9308: api-prod-01 cannot connect to port 5432 on this database host since a second NIC (backup network, eth1) was added.", symptom="Connection timeouts.",
     goal="Use a packet capture to find where replies go, then send them out of the right interface.",
     world={"route": {"reply-path": {"to": "10.20.30.0/24", "dev": "eth1"}}, "capture": {}},
     verbs=[("do", "tcpdump", _tcpdump, {"-i": "i", "--port": "p"}), ("show", "ip route show reply-path", "route"), ("set", "ip route replace reply-path", "route", {"--dev": ("dev", ["eth0", "eth1"]), "--to": "to"}), ("run", "psql-from-api", _cap)],
     tasks=[("You captured the traffic on the service interface", lambda w: any(c["iface"] == "eth0" and c["filter"] == "port5432" for c in w["capture"].values())),
            ("Replies to the API subnet leave by eth0", ("route/reply-path/dev", "eth0")), ("The connection is established", lambda w: _cap(w)[0])],
     keep=("The route still covers the API subnet only", ("route/reply-path/to", "10.20.30.0/24")),
     fix=["tcpdump -i eth0 --port 5432", "tcpdump -i eth1 --port 5432", "ip route replace reply-path --dev eth0", "psql-from-api"],
     damage=[["ip route replace reply-path --to 0.0.0.0/0"]],
     hints=["Capture on eth0: do the replies appear?", "Capture on eth1 as well.", "Replace the route that sends the API subnet out of the backup NIC."], learn=["tcpdump filters", "Asymmetric routing"], limits=("`ip route show|replace reply-path` stands in for the one route at fault.",))


def _tar(w):
    a = w["archive"].get("/backup/etc-app.tar.gz", {})
    good = a.get("gzip") and a.get("source") == "/etc/app" and "cache" in a.get("exclude", []) and a.get("verified") and w["restore"]["/tmp/restore-check"]["files"] == 2
    return verdict(good, "restore test: app.conf and secrets.env extracted, permissions kept", "backup check failed: wrong source, cache included, not compressed or never restored")


def _tar_run(w, name, opts):
    flags = {k.lstrip("-") for k in opts}
    archive = str(opts.get("-f", ""))
    if "-c" in opts or "--create" in opts:
        src = str(opts.get("-C", ""))
        excl = opts.get("--exclude", [])
        excl = excl if isinstance(excl, list) else [excl]
        if not archive or not src:
            return False, "tar: Cowardly refusing to create an empty archive (use -f ARCHIVE -C DIRECTORY)"
        w["archive"][archive] = {"source": src, "gzip": "-z" in opts, "exclude": excl, "verified": False}
        return True, ""
    a = w["archive"].get(archive)
    if a is None:
        return False, f"tar: {archive}: Cannot open: No such file or directory"
    if "-t" in opts:
        names = ["app.conf", "secrets.env"] + ([] if "cache" in a["exclude"] else ["cache/", "cache/blob"])
        return True, "\n".join(names)
    if "-x" in opts:
        dest = str(opts.get("-C", ""))
        if dest not in w["restore"]:
            return False, "tar: refusing to extract outside the restore directory /tmp/restore-check"
        w["restore"][dest]["files"] = 2 if "cache" in a["exclude"] else 4
        a["verified"] = True
        return True, ""
    return False, f"tar: You must specify one of the -c, -t, -x options ({' '.join(flags)})"


plab("linux", "lin-tar-backup-verify", "easy", "The Nightly Archive Is Not a Usable Backup",
     ticket="INC-9315: /backup/etc-app.tar.gz must hold /etc/app, compressed, without the cache directory, and be proven by a restore into /tmp/restore-check.",
     symptom="The old archive holds the wrong directory and was never tested.", goal="A correct compressed archive exists and a restore has been tested.",
     world={"archive": {"/backup/etc-app.tar.gz": {"source": "/etc/apt", "gzip": False, "exclude": [], "verified": False}}, "restore": {"/tmp/restore-check": {"files": 0}}},
     verbs=[("do", "tar", _tar_run, {"-c": "c", "-t": "t", "-x": "x", "-z": "z", "-f": "f", "-C": "C", "--exclude": "e"}), ("run", "backup-check", _tar)],
     tasks=[("The archive holds /etc/app, gzip compressed", [("archive//backup/etc-app.tar.gz/source", "/etc/app"), ("archive//backup/etc-app.tar.gz/gzip", True)]),
            ("The cache directory is left out", ("archive//backup/etc-app.tar.gz/exclude", lambda v: "cache" in (v or []))), ("It has been restored and checked", lambda w: _tar(w)[0])],
     keep=("No stray extra archives are left on the backup volume", lambda w: set(w["archive"]) == {"/backup/etc-app.tar.gz"}),
     fix=["tar -c -z -f /backup/etc-app.tar.gz -C /etc/app --exclude cache", "tar -t -f /backup/etc-app.tar.gz", "tar -x -f /backup/etc-app.tar.gz -C /tmp/restore-check", "backup-check"],
     damage=[["tar -c -f /backup/extra.tar -C /etc/app"]],
     hints=["`backup-check` says what is wrong; `tar -t` lists an archive.", "Create with -c, -z for gzip, -C for the source directory, --exclude for the cache.", "A backup is proven by restoring it somewhere harmless."],
     learn=["tar create, list, extract", "Restore testing"], limits=("Options are given one at a time (`-c -z -f`), not bundled.",))
