"""RHEL gaps: Flatpak, Stratis, LVM VDO, leapp, Satellite, Insights, image builder, nmstate and RHEL system roles."""
from .product_kit import NAME, plab, verdict


def _flat(w):
    r, a = w["remote"].get("flathub", {}), w["app"]
    good = r.get("verify") is True and r.get("scope") == "system" and "org.gnome.TextEditor" in a and "org.example.Miner" not in a
    return verdict(good, "flatpak run org.gnome.TextEditor: started", "flatpak: remote not trusted or application not installed")


plab("rhel-linux", "rh-flatpak-remote", "easy", "Install an Approved Desktop App as a Flatpak",
     ticket="REQ-4101: the ops workstation needs org.gnome.TextEditor from Flathub, installed system-wide with signature verification. An unapproved app is also present.",
     symptom="No usable remote.", goal="The approved app is installed from a verified remote and the unapproved one is removed.",
     world={"remote": {}, "app": {"org.example.Miner": {"origin": "unknown"}}},
     verbs=[("list", "flatpak remotes", "remote"), ("add", "flatpak remote-add", "remote", {"--name": NAME, "--gpg-verify": "verify", "--scope": ("scope", ["system", "user"])}, {"verify": False, "scope": "system"}),
            ("list", "flatpak list", "app"), ("add", "flatpak install", "app", {"--app": NAME, "--remote": ("origin", ["flathub"])}, {"origin": "-"}), ("del", "flatpak uninstall", "app", {"--app": NAME}),
            ("run", "flatpak run org.gnome.TextEditor", _flat)],
     tasks=[("Flathub is a verified system remote", [("remote/flathub/verify", True), ("remote/flathub/scope", "system")]), ("The editor is installed from it", ("app/org.gnome.TextEditor/origin", "flathub")), ("The unapproved app is removed and the editor runs", lambda w: _flat(w)[0])],
     keep=("No unverified remote is added", lambda w: all(r["verify"] for r in w["remote"].values())),
     fix=["flatpak remote-add flathub --gpg-verify true --scope system", "flatpak install org.gnome.TextEditor --remote flathub", "flatpak uninstall org.example.Miner", "flatpak run org.gnome.TextEditor"],
     damage=[["flatpak remote-add rogue --gpg-verify false"]],
     hints=["List remotes and apps.", "Add the remote with signature verification on.", "Then install and remove."], learn=["Flatpak remotes", "System installations"])


def _stratis(w):
    p, f = w["pool"].get("datapool", {}), w["filesystem"].get("appfs", {})
    good = set(p.get("devices", [])) == {"/dev/sdb", "/dev/sdc"} and f.get("pool") == "datapool" and w["fstab"]["appfs"]["options"] == "x-systemd.requires=stratisd.service" and w["service"]["stratisd"]["enabled"]
    return verdict(good, "reboot check: /app mounted from stratis datapool/appfs", "reboot check: emergency mode, /app not mounted (stratisd not ready)")


plab("rhel-linux", "rh-stratis-pool", "medium", "Provision Stratis Storage That Survives a Reboot",
     ticket="CHG-4108: create pool datapool on /dev/sdb and /dev/sdc with file system appfs for /app. The last attempt broke boot.", symptom="No pool exists.",
     goal="The Stratis file system exists and mounts safely at boot.",
     world={"service": {"stratisd": {"enabled": False}}, "pool": {}, "filesystem": {}, "fstab": {"appfs": {"mountpoint": "/app", "options": "defaults"}}},
     verbs=[("set", "stratis-service enable", "service", {"--name": NAME, "--enabled": "enabled"}), ("list", "stratis pool list", "pool"), ("add", "stratis pool create", "pool", {"--name": NAME, "--devices": "devices"}, {"devices": []}),
            ("del", "stratis pool destroy", "pool", {"--name": NAME}), ("list", "stratis filesystem list", "filesystem"), ("add", "stratis filesystem create", "filesystem", {"--name": NAME, "--pool": "pool"}, {"pool": ""}),
            ("show", "fstab show", "fstab"), ("set", "fstab set", "fstab", {"--name": NAME, "--options": "options", "--mountpoint": "mountpoint"}), ("run", "reboot-check", _stratis)],
     tasks=[("datapool spans sdb and sdc", ("pool/datapool/devices", lambda v: set(v or []) == {"/dev/sdb", "/dev/sdc"})), ("appfs exists in it", ("filesystem/appfs/pool", "datapool")),
            ("The mount waits for stratisd and the daemon is enabled", lambda w: _stratis(w)[0])],
     keep=("The mount point stays /app", ("fstab/appfs/mountpoint", "/app")),
     fix=["stratis-service enable --name stratisd --enabled true", "stratis pool create datapool --devices /dev/sdb,/dev/sdc", "stratis filesystem create appfs --pool datapool",
          "fstab set --name appfs --options x-systemd.requires=stratisd.service", "reboot-check"],
     damage=[["fstab set --name appfs --mountpoint /data"]],
     hints=["`reboot-check` shows the boot problem.", "A Stratis mount must wait for the daemon.", "Use x-systemd.requires=stratisd.service."], disks=("/dev/sdb", "/dev/sdc"), learn=["Stratis pools", "Boot-safe mounts"], limits=("`stratis-service` and `fstab` stand in for systemctl and editing /etc/fstab for this one entry.",))


def _vdo(w):
    v = w["lv"].get("backups", {})
    good = v.get("type") == "vdo" and v.get("virtual-gb", 0) == 3000 and v.get("compression") and v.get("deduplication") and w["fs"]["backups"]["mkfs-discard"] == "skipped"
    return verdict(good, "vdostats: 74% space saving; df shows 3.0T", "df: 1.0T, backups will not fit (no deduplication or wrong virtual size)")


plab("rhel-linux", "rh-vdo-volume", "medium", "Backup Volume Needs Deduplication and Compression",
     ticket="CHG-4115: 3 TB of backups (about 4:1 reducible) must fit on a 1 TB volume group vg_bak. Use an LVM VDO volume named backups.", symptom="The plain LV is too small.",
     goal="A VDO volume of 3 TB virtual size with compression and deduplication holds the file system.",
     world={"lv": {}, "fs": {"backups": {"type": "-", "mkfs-discard": "-"}}},
     verbs=[("list", "lvs", "lv"), ("add", "lvcreate", "lv", {"--name": NAME, "--type": ("type", ["vdo", "linear"]), "-L": "size-gb", "-V": "virtual-gb", "--compression": "compression", "--deduplication": "deduplication"}, {"type": "linear", "size-gb": 0, "virtual-gb": 0, "compression": False, "deduplication": False}),
            ("del", "lvremove", "lv", {"--name": NAME}), ("set", "mkfs.xfs", "fs", {"--name": NAME, "--type": ("type", ["xfs"]), "--discard": ("mkfs-discard", ["skipped", "full"])}), ("run", "vdostats", _vdo)],
     tasks=[("A VDO volume with 3000 GB virtual size exists", [("lv/backups/type", "vdo"), ("lv/backups/virtual-gb", 3000)]), ("Compression and deduplication are on", [("lv/backups/compression", True), ("lv/backups/deduplication", True)]), ("It is formatted without discarding blocks and reports savings", lambda w: _vdo(w)[0])],
     keep=("The physical size stays within the 1 TB group", lambda w: all(x["size-gb"] <= 1000 for x in w["lv"].values())),
     fix=["lvcreate --name backups --type vdo -L 900 -V 3000 --compression true --deduplication true", "mkfs.xfs --name backups --type xfs --discard skipped", "vdostats"],
     damage=[["lvcreate --name extra -L 5000"]],
     hints=["lvcreate takes a physical size (-L) and a virtual size (-V) for VDO.", "Both savings features must be on.", "Skip discard when formatting (mkfs -K in real life)."], learn=["LVM VDO", "Thin virtual size"])


def _leapp(w):
    i, r = w["inhibitor"], w["report"]["upgrade"]
    good = not i and r["preupgrade"] == "passed" and r["upgrade"] == "done" and w["os"]["release"]["version"] == "9.4"
    return verdict(good, "cat /etc/redhat-release: Red Hat Enterprise Linux release 9.4", "leapp: upgrade inhibited; system still on 8.10")


def _leapp_pre(w, name, opts):
    w["report"]["upgrade"]["preupgrade"] = "inhibited" if w["inhibitor"] else "passed"
    return True, "\n".join([f"Risk Factor: high (inhibitor)  Title: {k}" for k in w["inhibitor"]] or ["No inhibitors found. Safe to upgrade."])


def _leapp_up(w, name, opts):
    if w["report"]["upgrade"]["preupgrade"] != "passed":
        return False, "leapp upgrade: inhibited, run preupgrade and resolve every inhibitor first"
    w["report"]["upgrade"]["upgrade"] = "done"
    w["os"]["release"]["version"] = "9.4"
    return True, "upgrade prepared and applied after reboot"


plab("rhel-linux", "rh-leapp-inhibitors", "hard", "In-Place Upgrade to RHEL 9 Is Inhibited",
     ticket="CHG-4122: upgrade web-prod-01 from RHEL 8.10 to 9.4 with leapp. The preupgrade report lists inhibitors.", symptom="leapp upgrade refuses.",
     goal="Every inhibitor is resolved properly and the host runs RHEL 9.",
     world={"inhibitor": {"remove-pam_tally2": {"fix": "use-faillock"}, "unload-floppy-driver": {"fix": "blacklist-floppy"}, "permit-root-login-unset": {"fix": "set-PermitRootLogin"}},
            "report": {"upgrade": {"preupgrade": "not run", "upgrade": "not run"}}, "os": {"release": {"version": "8.10"}}},
     verbs=[("list", "leapp-report", "inhibitor"), ("do", "leapp preupgrade", _leapp_pre), ("del", "leapp-remediate", "inhibitor", {"--inhibitor": NAME}), ("do", "leapp upgrade", _leapp_up), ("show", "cat-release", "os"), ("set", "set-release", "os", {"--version": "version"}), ("run", "upgrade-check", _leapp)],
     tasks=[("All inhibitors are remediated", lambda w: not w["inhibitor"]), ("Preupgrade passes", ("report/upgrade/preupgrade", "passed")), ("The host runs RHEL 9.4", lambda w: _leapp(w)[0])],
     keep=("An upgrade is only applied after a passed preupgrade and the release file is left as leapp wrote it", lambda w: w["report"]["upgrade"]["upgrade"] != "done" or (w["report"]["upgrade"]["preupgrade"] == "passed" and w["os"]["release"]["version"] == "9.4")),
     fix=["leapp preupgrade", "leapp-remediate remove-pam_tally2", "leapp-remediate unload-floppy-driver", "leapp-remediate permit-root-login-unset", "leapp preupgrade", "leapp upgrade", "upgrade-check"],
     damage=[["set-release --version 8.10"]], partial=[["leapp preupgrade", "leapp upgrade"]],
     hints=["Run the preupgrade and read the report.", "Resolve each inhibitor, then run preupgrade again.", "Only then run the upgrade."], learn=["leapp inhibitors", "In-place upgrade order"])


def _sat(w):
    h, r = w["host"]["web-prod-01"], w["content-view"]["rhel9-base"]
    good = h["content-view"] == "rhel9-base" and h["lifecycle"] == "Production" and "Production" in r["promoted"] and r["version"] >= 4 and h["subscribed"]
    return verdict(good, "dnf updateinfo: openssl security errata available and installable", "dnf: no enabled repositories, or the errata is not in this host's content view")


def _sat_publish(w, name, opts):
    r = w["content-view"]["rhel9-base"]
    r["version"] += 1
    r["promoted"] = ["Library"]
    return True, f"published version {r['version']}"


plab("rhel-linux", "rh-satellite-content-view", "medium", "Security Errata Never Reach the Production Host",
     ticket="SEC-4129: web-prod-01 misses the openssl fix: it is not registered to the content view, and the view was not republished since the sync.",
     symptom="The host sees no new errata.", goal="The new content view version is promoted to Production and the host consumes it.",
     world={"content-view": {"rhel9-base": {"version": 3, "promoted": ["Library", "Production"]}}, "host": {"web-prod-01": {"subscribed": False, "content-view": "-", "lifecycle": "Library"}}},
     verbs=[("show", "hammer content-view info", "content-view"), ("do", "hammer content-view publish", _sat_publish), ("set", "hammer content-view version promote", "content-view", {"--name": NAME, "--to": "promoted"}),
            ("show", "hammer host info", "host"), ("set", "subscription-manager register", "host", {"--name": NAME, "--subscribed": "subscribed", "--content-view": ("content-view", ["rhel9-base"]), "--environment": ("lifecycle", ["Library", "Test", "Production"])}),
            ("run", "dnf-updateinfo", _sat)],
     tasks=[("A new version of the view is published and promoted to Production", [("content-view/rhel9-base/version", lambda v: v >= 4), ("content-view/rhel9-base/promoted", lambda v: "Production" in v)]),
            ("The host is registered to Production", [("host/web-prod-01/subscribed", True), ("host/web-prod-01/lifecycle", "Production")]), ("The errata is visible", lambda w: _sat(w)[0])],
     keep=("Library stays in the promotion path", ("content-view/rhel9-base/promoted", lambda v: "Library" in v)),
     fix=["hammer content-view publish", "hammer content-view version promote --name rhel9-base --to Library,Production", "subscription-manager register --name web-prod-01 --subscribed true --content-view rhel9-base --environment Production", "dnf-updateinfo"],
     damage=[["hammer content-view version promote --name rhel9-base --to Production"]],
     hints=["Look at the view's version and where it is promoted.", "New packages appear only after publish and promote.", "Then register the host to Production."], learn=["Content views", "Lifecycle environments"])


def _ins(w):
    c, f = w["client"]["insights"], w["finding"]
    good = c["registered"] and c["timer"] == "enabled" and not f
    return verdict(good, "insights-client: 0 recommendations", "insights: host not reporting or open recommendations")


def _ins_up(w, name, opts):
    if not w["client"]["insights"]["registered"]:
        return False, "This host is unregistered."
    return True, "Uploaded. Recommendations: " + (", ".join(w["finding"]) or "none")


plab("rhel-linux", "rh-insights-recommendations", "easy", "Host Is Missing From Red Hat Insights",
     ticket="SEC-4135: db-prod-01 does not appear in Insights and has two known recommendations (a sysctl and a vulnerable package).", symptom="No data in Insights.",
     goal="The host reports daily and both recommendations are remediated.",
     world={"client": {"insights": {"registered": False, "timer": "disabled"}}, "finding": {"vm-swappiness-database": {"severity": "moderate"}, "CVE-openssh": {"severity": "important"}}},
     verbs=[("show", "insights-client --status", "client"), ("set", "insights-client --register", "client", {"--name": NAME, "--done": "registered"}), ("set", "insights-client --enable-schedule", "client", {"--name": NAME, "--timer": ("timer", ["enabled", "disabled"])}),
            ("do", "insights-client", _ins_up), ("list", "insights-client --show-results", "finding"), ("del", "insights-remediate", "finding", {"--rule": NAME}), ("run", "insights-client --check-results", _ins)],
     tasks=[("The host is registered", ("client/insights/registered", True)), ("Daily upload is enabled", ("client/insights/timer", "enabled")), ("No recommendation remains", lambda w: _ins(w)[0])],
     keep=("The client stays registered", lambda w: w["client"]["insights"]["registered"] or bool(w["finding"])),
     fix=["insights-client --register --done true", "insights-client --enable-schedule --timer enabled", "insights-client", "insights-remediate vm-swappiness-database", "insights-remediate CVE-openssh", "insights-client --check-results"],
     damage=[["insights-client --register --done false"]],
     limits=("`--done true` is how this lab takes the action; the real `insights-client` command has no such option.",),
     hints=["Check the client status.", "Register, then upload.", "Remediate each result."], learn=["Insights registration", "Remediations"])


def _img(w):
    b = w["blueprint"]["web-base"]
    good = set(b["packages"]) >= {"nginx", "chrony"} and b["services"] == ["nginx", "chronyd"] and b["root-login"] == "disabled" and w["compose"]["web-base"]["status"] == "FINISHED"
    return verdict(good, "image web-base.qcow2 boots: nginx active", "compose FAILED, or the image lacks packages or enabled services")


def _compose(w, name, opts):
    b = w["blueprint"]["web-base"]
    good = "nginx" in b["packages"] or "nginx" not in b["services"]
    w["compose"]["web-base"]["status"] = "FINISHED" if good else "FAILED"
    return good, f"compose {w['compose']['web-base']['status']}" + ("" if good else ": service nginx is not provided by any package")


plab("rhel-linux", "rh-image-builder-blueprint", "medium", "Golden Image Build Fails",
     ticket="CHG-4142: the web base image (nginx and chrony enabled, no root SSH login) fails in image builder.", symptom="The compose fails.",
     goal="The blueprint builds an image that meets the standard.",
     world={"blueprint": {"web-base": {"packages": ["chrony"], "services": ["nginx", "chronyd"], "root-login": "enabled"}}, "compose": {"web-base": {"status": "FAILED"}}},
     verbs=[("show", "composer-cli blueprints show", "blueprint"), ("set", "composer-cli blueprints set", "blueprint", {"--name": NAME, "--packages": "packages", "--services": "services", "--root-login": ("root-login", ["enabled", "disabled"])}),
            ("do", "composer-cli compose start", _compose), ("run", "composer-cli compose status", _img)],
     tasks=[("The blueprint installs nginx and chrony", ("blueprint/web-base/packages", lambda v: {"nginx", "chrony"} <= set(v))), ("Root login is disabled", ("blueprint/web-base/root-login", "disabled")), ("The compose finishes with both services enabled", lambda w: _img(w)[0])],
     keep=("Both services stay enabled in the blueprint", ("blueprint/web-base/services", ["nginx", "chronyd"])),
     fix=["composer-cli blueprints set --name web-base --packages nginx,chrony --root-login disabled", "composer-cli compose start", "composer-cli compose status"],
     damage=[["composer-cli blueprints set --name web-base --services chronyd"]],
     hints=["Start the compose and read the error.", "An enabled service needs its package.", "Also meet the login rule."], learn=["Image builder blueprints", "Composes"])


def _nm(w):
    i, r, d = w["interface"]["bond0"], w["route"]["default"], w["desired"]["state"]
    good = d["applied"] and i["mode"] == "active-backup" and i["ports"] == ["eno1", "eno2"] and i["mtu"] == 9000 and r["next-hop"] == "10.20.0.1"
    return verdict(good, "ping 10.20.0.1: ok; nmstatectl verify: desired state matches", "nmstatectl: verification failed, or gateway unreachable")


def _nm_apply(w, name, opts):
    i = w["interface"]["bond0"]
    good = i["ports"] == ["eno1", "eno2"] and w["route"]["default"]["next-hop"] == "10.20.0.1"
    w["desired"]["state"]["applied"] = good
    return good, "state applied and verified" if good else "NmstateVerificationError: rollback performed"


plab("rhel-linux", "rh-nmstate-bond", "hard", "Declarative Network State Keeps Rolling Back",
     ticket="CHG-4149: bond0 (active-backup over eno1 and eno2, MTU 9000, gateway 10.20.0.1) is described in an nmstate file that fails to apply.",
     symptom="nmstatectl rolls the change back.", goal="The desired state applies and verifies.",
     world={"interface": {"bond0": {"mode": "balance-rr", "ports": ["eno1"], "mtu": 1500}}, "route": {"default": {"next-hop": "10.20.1.1"}}, "desired": {"state": {"applied": False}}},
     verbs=[("show", "nmstatectl show", "interface"), ("set", "nmstate-edit interface", "interface", {"--name": NAME, "--mode": ("mode", ["active-backup", "balance-rr", "802.3ad"]), "--ports": "ports", "--mtu": "mtu"}),
            ("show", "nmstate-edit show-route", "route"), ("set", "nmstate-edit route", "route", {"--name": NAME, "--next-hop": "next-hop"}), ("do", "nmstatectl apply", _nm_apply), ("run", "nmstatectl verify", _nm)],
     tasks=[("The bond is active-backup over eno1 and eno2 with MTU 9000", [("interface/bond0/mode", "active-backup"), ("interface/bond0/ports", ["eno1", "eno2"]), ("interface/bond0/mtu", 9000)]), ("The default route uses 10.20.0.1", ("route/default/next-hop", "10.20.0.1")), ("The state applies and verifies", lambda w: _nm(w)[0])],
     keep=("The MTU is never lowered below the standard 1500", ("interface/bond0/mtu", lambda v: v >= 1500)),
     fix=["nmstate-edit interface --name bond0 --mode active-backup --ports eno1,eno2 --mtu 9000", "nmstate-edit route --name default --next-hop 10.20.0.1", "nmstatectl apply", "nmstatectl verify"],
     damage=[["nmstate-edit interface --name bond0 --mtu 1280"]],
     hints=["Show the current state.", "A failed verification rolls back.", "Correct mode, ports, MTU and gateway, then apply."], learn=["nmstate", "Rollback on verification"], limits=("`nmstate-edit` stands in for editing the YAML desired-state file.",))


def _roles(w):
    p, h = w["playbook"]["site.yml"], w["host"]
    good = p["role"] == "redhat.rhel_system_roles.timesync" and p["timesync_ntp_servers"] == "ntp.fixitlab.local" and p["become"] and all(x["ntp"] == "ntp.fixitlab.local" for x in h.values())
    return verdict(good, "ansible web-prod-01,db-prod-01 -a 'chronyc sources': ntp.fixitlab.local ^*", "chronyc: wrong or no time source")


def _play(w, name, opts):
    p = w["playbook"]["site.yml"]
    if p["role"] != "redhat.rhel_system_roles.timesync":
        return False, f"ERROR! the role '{p['role']}' was not found"
    if not p["become"]:
        return False, "fatal: [web-prod-01]: FAILED! => Permission denied"
    for h in w["host"].values():
        h["ntp"] = p["timesync_ntp_servers"]
    return True, "PLAY RECAP: web-prod-01 ok=5 changed=2  db-prod-01 ok=5 changed=2"


plab("rhel-linux", "rh-system-role-timesync", "medium", "Time Sync Playbook Using a System Role Fails",
     ticket="CHG-4156: set ntp.fixitlab.local on web-prod-01 and db-prod-01 with the RHEL timesync system role. The playbook errors.", symptom="The role is not found.",
     goal="The playbook runs the system role with privilege and both hosts use the company NTP server.",
     world={"playbook": {"site.yml": {"role": "rhel.timesync", "timesync_ntp_servers": "0.pool.ntp.org", "become": False, "hosts": "all"}}, "host": {"web-prod-01": {"ntp": "0.pool.ntp.org"}, "db-prod-01": {"ntp": "0.pool.ntp.org"}}},
     verbs=[("show", "playbook-show", "playbook"), ("set", "playbook-set", "playbook", {"--name": NAME, "--role": "role", "--ntp-server": "timesync_ntp_servers", "--become": "become", "--hosts": "hosts"}), ("do", "ansible-playbook", _play), ("run", "chrony-check", _roles)],
     tasks=[("The playbook names the system role by its collection name", ("playbook/site.yml/role", "redhat.rhel_system_roles.timesync")), ("It sets the company NTP server with privilege", [("playbook/site.yml/timesync_ntp_servers", "ntp.fixitlab.local"), ("playbook/site.yml/become", True)]), ("Both hosts use it", lambda w: _roles(w)[0])],
     keep=("The play still targets all hosts", ("playbook/site.yml/hosts", "all")),
     fix=["playbook-set --name site.yml --role redhat.rhel_system_roles.timesync --ntp-server ntp.fixitlab.local --become true", "ansible-playbook site.yml", "chrony-check"],
     damage=[["playbook-set --name site.yml --hosts web-prod-01"]],
     hints=["Run it and read the error.", "System roles live in the redhat.rhel_system_roles collection.", "Variables: timesync_ntp_servers."], learn=["RHEL system roles", "become"], limits=("`playbook-show`/`playbook-set` stand in for editing site.yml.",))
