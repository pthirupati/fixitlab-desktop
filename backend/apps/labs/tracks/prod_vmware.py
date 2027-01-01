"""vSphere from govc, esxcli and vcsa tools: Fault Tolerance, Lifecycle Manager, host profiles, vVols, Tanzu, Aria Operations,
esxtop, VMFS, all-paths-down, permanent device loss and syslog."""
from .product_kit import NAME, plab, verdict


def _ft(w):
    v, n = w["vm"]["db-prod-01"], w["vmknic"]["vmk2"]
    good = v["ft"] == "Protected" and n["ft-logging"] and w["cluster"]["prod"]["ha"]
    return verdict(good, "db-prod-01: Fault Tolerance Protected; secondary on esxi-02", "db-prod-01: Fault Tolerance Not Protected (no FT logging network, HA off or FT off)")


plab("vmware", "vm-fault-tolerance-enable", "medium", "Licence Server VM Must Survive a Host Failure With No Restart",
     ticket="CHG-9101: db-prod-01 must fail over with no reboot. HA alone restarts it; Fault Tolerance is needed.", symptom="A host failure would restart the VM.",
     goal="db-prod-01 is protected by Fault Tolerance.",
     world={"vm": {"db-prod-01": {"ft": "Off", "cpus": 4, "snapshots": 1}}, "vmknic": {"vmk2": {"network": "FT-VLAN30", "ft-logging": False}}, "cluster": {"prod": {"ha": False}}},
     verbs=[("show", "govc cluster.info", "cluster"), ("set", "govc cluster.change", "cluster", {"-ha-enabled": "ha"}), ("show", "esxcli network ip interface get", "vmknic"), ("set", "esxcli network ip interface tag add", "vmknic", {"-i": NAME, "--ft-logging": "ft-logging"}),
            ("show", "govc vm.info", "vm"), ("set", "govc vm.change", "vm", {"-vm": NAME, "-c": "cpus"}), ("set", "govc snapshot.remove", "vm", {"-vm": NAME, "-count": "snapshots"}), ("do", "govc vm.ft.enable", lambda w, n, o: _ft_on(w, n), {"-vm": NAME}), ("run", "govc vm.ft.status", _ft)],
     tasks=[("vSphere HA is on for the cluster", ("cluster/prod/ha", True)), ("vmk2 carries FT logging", ("vmknic/vmk2/ft-logging", True)), ("The VM is Protected", lambda w: _ft(w)[0])],
     keep=("The VM keeps its four vCPUs", ("vm/db-prod-01/cpus", 4)),
     fix=["govc cluster.change -ha-enabled true", "esxcli network ip interface tag add -i vmk2 --ft-logging true", "govc snapshot.remove -vm db-prod-01 -count 0", "govc vm.ft.enable -vm db-prod-01", "govc vm.ft.status"],
     damage=[["govc vm.change -vm db-prod-01 -c 1"]],
     hints=["`govc vm.ft.enable` names what blocks it.", "FT needs HA, a logging network and no snapshots.", "Fix all three before enabling."], learn=["FT prerequisites", "FT logging"])


def _ft_on(w, name):
    v = w["vm"].get(name or "")
    if v is None:
        return False, "vm not found"
    for cond, why in ((w["cluster"]["prod"]["ha"], "vSphere HA is not enabled"), (w["vmknic"]["vmk2"]["ft-logging"], "no VMkernel adapter is tagged for FT logging"), (v["snapshots"] == 0, "the virtual machine has snapshots")):
        if not cond:
            return False, f"Fault Tolerance cannot be turned on: {why}"
    v["ft"] = "Protected"
    return True, "secondary VM created"


def _lcm(w):
    h, i = w["host"], w["image"]["prod-cluster"]
    good = all(x["build"] == i["build"] and x["maintenance"] is False for x in h.values()) and i["vendor-addon"] == "DELL-8.0U3" and i["build"] == "24022510"
    return verdict(good, "cluster image compliance: 2/2 hosts compliant", "cluster image compliance: non-compliant hosts")


def _lcm_fix(w, name, opts):
    h = w["host"].get(name or "")
    if h is None:
        return False, "host not found"
    if not h["maintenance"]:
        return False, "remediation requires maintenance mode"
    if w["image"]["prod-cluster"]["vendor-addon"] != "DELL-8.0U3":
        return False, "pre-check failed: image lacks the hardware vendor add-on"
    h["build"] = w["image"]["prod-cluster"]["build"]
    return True, f"{name} remediated and rebooted"


plab("vmware", "vm-lifecycle-manager-image", "hard", "Cluster Is Out of Compliance With Its vLCM Image",
     ticket="CHG-9108: bring esxi-01 and esxi-02 to the approved vLCM image, one host at a time. The image must carry the Dell vendor add-on.",
     symptom="Both hosts are non-compliant.", goal="Both hosts run the approved image and are back in service.",
     world={"image": {"prod-cluster": {"build": "24022510", "vendor-addon": "-"}}, "host": {"esxi-01": {"build": "23794027", "maintenance": False}, "esxi-02": {"build": "23794027", "maintenance": False}}},
     verbs=[("show", "vlcm image get", "image"), ("set", "vlcm image set", "image", {"--cluster": NAME, "--addon": "vendor-addon", "--build": "build"}), ("list", "govc host.info", "host"),
            ("set", "govc host.maintenance", "host", {"-host": NAME, "-enter": "maintenance"}), ("do", "vlcm remediate", _lcm_fix, {"--host": NAME}), ("run", "vlcm compliance", _lcm)],
     tasks=[("The image includes the Dell add-on", ("image/prod-cluster/vendor-addon", "DELL-8.0U3")), ("Both hosts run the image build", lambda w: all(h["build"] == "24022510" for h in w["host"].values())), ("Both are out of maintenance and compliant", lambda w: _lcm(w)[0])],
     keep=("The approved ESXi build is not changed and one host stays in service", [("image/prod-cluster/build", "24022510"), lambda w: sum(h["maintenance"] for h in w["host"].values()) <= 1]),
     fix=["vlcm image set --cluster prod-cluster --addon DELL-8.0U3", "govc host.maintenance -host esxi-01 -enter true", "vlcm remediate --host esxi-01", "govc host.maintenance -host esxi-01 -enter false",
          "govc host.maintenance -host esxi-02 -enter true", "vlcm remediate --host esxi-02", "govc host.maintenance -host esxi-02 -enter false", "vlcm compliance"],
     damage=[["govc host.maintenance -host esxi-01 -enter true", "govc host.maintenance -host esxi-02 -enter true"]],
     hints=["Check compliance and the image.", "Remediation needs maintenance mode; do one host, bring it back, then the next.", "The image is missing the vendor add-on DELL-8.0U3."], learn=["vLCM images", "Rolling remediation"])


def _hp(w):
    h, p = w["host"], w["profile"]["prod-profile"]
    good = all(x["ntp"] == p["ntp"] and x["ssh"] == p["ssh"] for x in h.values()) and p["ntp"] == "ntp.fixitlab.local" and p["ssh"] == "disabled"
    return verdict(good, "host profile check: 2/2 compliant", "host profile check: drift (NTP or SSH differs)")


plab("vmware", "vm-host-profile-drift", "medium", "Hosts Drift From the Baseline Profile",
     ticket="AUD-70: esxi-02 has a different NTP server and SSH left on; the profile itself was also extracted while SSH was enabled.", symptom="Compliance fails.",
     goal="The profile matches the standard and both hosts comply.",
     world={"profile": {"prod-profile": {"ntp": "ntp.fixitlab.local", "ssh": "enabled"}}, "host": {"esxi-01": {"ntp": "ntp.fixitlab.local", "ssh": "disabled"}, "esxi-02": {"ntp": "pool.ntp.org", "ssh": "enabled"}}},
     verbs=[("show", "govc host.profile.info", "profile"), ("set", "govc host.profile.edit", "profile", {"-profile": NAME, "-ssh": ("ssh", ["enabled", "disabled"]), "-ntp": "ntp"}),
            ("list", "govc host.service.ls", "host"), ("set", "govc host.profile.apply", "host", {"-host": NAME, "-ntp": "ntp", "-ssh": ("ssh", ["enabled", "disabled"])}), ("run", "govc host.profile.check", _hp)],
     tasks=[("The profile disables SSH", ("profile/prod-profile/ssh", "disabled")), ("esxi-02 uses the company NTP server with SSH off", [("host/esxi-02/ntp", "ntp.fixitlab.local"), ("host/esxi-02/ssh", "disabled")]), ("Both hosts comply", lambda w: _hp(w)[0])],
     keep=("esxi-01 is left compliant", [("host/esxi-01/ntp", "ntp.fixitlab.local"), ("host/esxi-01/ssh", "disabled")]),
     fix=["govc host.profile.edit -profile prod-profile -ssh disabled", "govc host.profile.apply -host esxi-02 -ntp ntp.fixitlab.local -ssh disabled", "govc host.profile.check"],
     damage=[["govc host.profile.apply -host esxi-01 -ssh enabled"]],
     hints=["Check compliance, then the profile.", "A profile extracted from a bad state enforces it.", "Fix the profile before applying it."], learn=["Host profiles", "Compliance"])


def _vvol(w):
    p, c = w["provider"]["netapp-vasa"], w["datastore"]["vvol-ds01"]
    good = p["status"] == "online" and p["certificate"] == "valid" and c["accessible"] and w["policy"]["gold-vvol"]["compliant"]
    return verdict(good, "vvol-ds01 accessible; VM home vVols created with policy gold-vvol", "vvol-ds01 inaccessible: VASA provider offline")


plab("vmware", "vm-vvols-vasa-offline", "medium", "vVol Datastore Is Inaccessible",
     ticket="INC-9122: new VMs cannot be placed on vvol-ds01; the NetApp VASA provider certificate expired.", symptom="The datastore is inaccessible.",
     goal="The provider is online again and the storage policy is compliant.",
     world={"provider": {"netapp-vasa": {"status": "offline", "certificate": "expired"}}, "datastore": {"vvol-ds01": {"type": "vVol", "accessible": False}}, "policy": {"gold-vvol": {"compliant": False, "replication": "enabled"}}},
     verbs=[("list", "govc vasa.provider.ls", "provider"), ("set", "govc vasa.provider.renew", "provider", {"-name": NAME, "-certificate": ("certificate", ["valid"])}),
            ("do", "govc vasa.provider.sync", lambda w, n, o: _vasa_sync(w), {"-name": NAME}), ("show", "govc datastore.info", "datastore"),
            ("set", "govc policy.apply", "policy", {"-policy": NAME, "-compliant": "compliant", "-replication": "replication"}), ("run", "govc datastore.check", _vvol)],
     tasks=[("The provider certificate is renewed", ("provider/netapp-vasa/certificate", "valid")), ("The provider is online and the datastore accessible", [("provider/netapp-vasa/status", "online"), ("datastore/vvol-ds01/accessible", True)]), ("The policy is compliant", lambda w: _vvol(w)[0])],
     keep=("The policy keeps replication", ("policy/gold-vvol/replication", "enabled")),
     fix=["govc vasa.provider.renew -name netapp-vasa -certificate valid", "govc vasa.provider.sync -name netapp-vasa", "govc policy.apply -policy gold-vvol -compliant true", "govc datastore.check"],
     damage=[["govc policy.apply -policy gold-vvol -replication disabled"]],
     hints=["List the VASA providers.", "vVols depend on the provider, not a VMFS volume.", "Renew, then rescan the provider."], learn=["vVols and VASA", "Storage policies"])


def _vasa_sync(w):
    p = w["provider"]["netapp-vasa"]
    if p["certificate"] != "valid":
        return False, "provider registration failed: certificate expired"
    p["status"] = "online"
    w["datastore"]["vvol-ds01"]["accessible"] = True
    return True, "provider online"


def _tz(w):
    ns, c = w["namespace"]["payments"], w["tkc"]["pay-cluster"]
    good = "vsan-default" in ns["storage-policies"] and ns["memory-limit-gb"] >= 64 and c["phase"] == "Running" and c["workers"] == 3
    return verdict(good, "kubectl get tkc: pay-cluster Running, 3 workers Ready", "pay-cluster: Pending/Failed (no storage class or quota exceeded)")


def _tz_apply(w, name, opts):
    ns, c = w["namespace"]["payments"], w["tkc"]["pay-cluster"]
    c["phase"] = "Running" if "vsan-default" in ns["storage-policies"] and ns["memory-limit-gb"] >= c["workers"] * 16 else "Failed"
    return True, f"pay-cluster: {c['phase']}"


plab("vmware", "vm-tanzu-namespace-limits", "hard", "Tanzu Workload Cluster Never Becomes Ready",
     ticket="INC-9130: pay-cluster (three 16 GB workers) stays Pending in the payments vSphere Namespace.", symptom="No storage class and too little memory.",
     goal="The workload cluster runs with three workers.",
     world={"namespace": {"payments": {"storage-policies": [], "memory-limit-gb": 32, "editors": "payments-devs"}}, "tkc": {"pay-cluster": {"phase": "Pending", "workers": 3}}},
     verbs=[("show", "govc namespace.info", "namespace"), ("set", "govc namespace.update", "namespace", {"-name": NAME, "-storage": "storage-policies", "-memory-limit-gb": "memory-limit-gb", "-editors": "editors"}),
            ("show", "kubectl get tkc", "tkc"), ("do", "kubectl apply tkc", _tz_apply, {"-f": "file"}), ("set", "kubectl scale tkc", "tkc", {"--name": NAME, "--replicas": "workers"}), ("run", "kubectl describe tkc", _tz)],
     tasks=[("The namespace offers the vSAN storage policy", ("namespace/payments/storage-policies", lambda v: "vsan-default" in v)), ("Its memory limit fits the cluster (64 GB or more)", ("namespace/payments/memory-limit-gb", lambda v: v >= 64)), ("pay-cluster is Running", lambda w: _tz(w)[0])],
     keep=("The team keeps three workers and its permissions", [("tkc/pay-cluster/workers", 3), ("namespace/payments/editors", "payments-devs")]),
     fix=["govc namespace.update -name payments -storage vsan-default -memory-limit-gb 64", "kubectl apply tkc -f pay-cluster.yaml", "kubectl describe tkc"],
     damage=[["kubectl scale tkc --name pay-cluster --replicas 1"]],
     hints=["Describe the cluster and the namespace.", "A vSphere Namespace limits storage classes and resources.", "Apply the cluster again after fixing the namespace."], learn=["vSphere Namespaces", "TKC"])


def _aria(w):
    a, al = w["adapter"]["vcenter-adapter"], w["alert"]["datastore-capacity"]
    good = a["collecting"] and al["enabled"] and al["threshold-pct"] == 85 and al["notify"] == "storage-oncall"
    return verdict(good, "Aria Operations: metrics 30 s old; alert fired for datastore-ssd-01 at 88%", "Aria Operations: no data for 3 days or the capacity alert never notifies")


plab("vmware", "vm-aria-operations-blind", "easy", "Aria Operations Missed a Full Datastore",
     ticket="INC-9138: datastore-ssd-01 filled without an alert: the vCenter adapter stopped after a password change and the alert is disabled.", symptom="No recent metrics.",
     goal="Metrics flow and the capacity alert at 85% reaches storage on-call.",
     world={"adapter": {"vcenter-adapter": {"collecting": False, "credential": "stale"}}, "alert": {"datastore-capacity": {"enabled": False, "threshold-pct": 98, "notify": "-"}}},
     verbs=[("show", "aria adapter show", "adapter"), ("set", "aria adapter set", "adapter", {"--name": NAME, "--credential": ("credential", ["current", "stale"])}),
            ("do", "aria adapter start", lambda w, n, o: _aria_start(w), {"--name": NAME}), ("show", "aria alert show", "alert"),
            ("set", "aria alert set", "alert", {"--name": NAME, "--enabled": "enabled", "--threshold-pct": "threshold-pct", "--notify": "notify"}), ("run", "aria health", _aria)],
     tasks=[("The adapter collects with the current credential", [("adapter/vcenter-adapter/credential", "current"), ("adapter/vcenter-adapter/collecting", True)]),
            ("The alert is enabled at 85%", [("alert/datastore-capacity/enabled", True), ("alert/datastore-capacity/threshold-pct", 85)]), ("It notifies storage on-call", lambda w: _aria(w)[0])],
     keep=("The threshold is not set so low that it only makes noise", ("alert/datastore-capacity/threshold-pct", lambda v: v >= 80)),
     fix=["aria adapter set --name vcenter-adapter --credential current", "aria adapter start --name vcenter-adapter", "aria alert set --name datastore-capacity --enabled true --threshold-pct 85 --notify storage-oncall", "aria health"],
     damage=[["aria alert set --name datastore-capacity --threshold-pct 10"]],
     hints=["Check the adapter and the alert.", "A stale password stops collection.", "Storage on-call is `storage-oncall`."], learn=["Adapters", "Alert definitions"])


def _aria_start(w):
    a = w["adapter"]["vcenter-adapter"]
    if a["credential"] != "current":
        return False, "authentication failed for administrator@vsphere.local"
    a["collecting"] = True
    return True, "collection started"


def _top(w):
    v = w["vm"]
    ready = sum(x["vcpus"] for x in v.values() if x["host"] == "esxi-01")
    good = ready <= 16 and v["db-prod-01"]["latency-sensitivity"] == "normal"
    return verdict(good, "esxtop: db-prod-01 %RDY 2.1, %CSTP 0.3", "esxtop: db-prod-01 %RDY 24.8, %CSTP 11.2 (CPU over-committed on esxi-01)")


plab("vmware", "vm-esxtop-cpu-ready", "medium", "Database VM Is Slow While Host CPU Looks Idle",
     ticket="INC-9145: db-prod-01 is slow. esxi-01 (16 logical CPUs) runs VMs with 40 vCPUs, including an oversized batch VM.", symptom="High CPU ready time.",
     goal="Ready time falls without powering off any VM.",
     world={"vm": {"db-prod-01": {"host": "esxi-01", "vcpus": 8, "latency-sensitivity": "normal"}, "batch-01": {"host": "esxi-01", "vcpus": 24, "latency-sensitivity": "normal"}, "web-prod-01": {"host": "esxi-01", "vcpus": 8, "latency-sensitivity": "normal"}}},
     verbs=[("list", "esxtop -b", "vm"), ("set", "govc vm.change", "vm", {"-vm": NAME, "-c": "vcpus"}), ("set", "govc vm.migrate", "vm", {"-vm": NAME, "-host": ("host", ["esxi-01", "esxi-02"])}),
            ("set", "govc vm.latency", "vm", {"-vm": NAME, "-level": ("latency-sensitivity", ["normal", "high"])}), ("run", "esxtop-cpu", _top)],
     tasks=[("batch-01 is right-sized or moved", lambda w: w["vm"]["batch-01"]["host"] != "esxi-01" or w["vm"]["batch-01"]["vcpus"] <= 8), ("esxi-01 has no more vCPUs than logical CPUs", lambda w: sum(x["vcpus"] for x in w["vm"].values() if x["host"] == "esxi-01") <= 16), ("db-prod-01's ready time is normal", lambda w: _top(w)[0])],
     keep=("The database and web VMs keep their size", [("vm/db-prod-01/vcpus", 8), ("vm/web-prod-01/vcpus", 8), ("vm/batch-01/vcpus", lambda v: v >= 4)]),
     fix=["govc vm.migrate -vm batch-01 -host esxi-02", "esxtop-cpu"],
     partial=[["govc vm.change -vm batch-01 -c 16"]],
     damage=[["govc vm.change -vm db-prod-01 -c 2"]],
     hints=["`esxtop-cpu` and `esxtop -b`.", "%RDY is time waiting for a physical CPU; co-stop grows with wide VMs.", "batch-01 is the wide one."], learn=["CPU ready and co-stop", "Right-sizing"])


def _vmfs(w):
    d, l = w["datastore"]["datastore-ssd-02"], w["lun"]["naa.600a098038"]
    good = d["mounted"] and d["capacity-gb"] == l["size-gb"] and d["uuid"] == "original"
    return verdict(good, "datastore-ssd-02 mounted, 4096 GB, VMs registered", "datastore missing (snapshot volume not mounted) or not grown to the LUN")


def _vmfs_mount(w, name, opts):
    d = w["datastore"]["datastore-ssd-02"]
    if name != "datastore-ssd-02":
        return False, "volume not found"
    d["mounted"] = True
    return True, "volume mounted keeping its signature"


def _vmfs_resig(w, name, opts):
    d = w["datastore"]["datastore-ssd-02"]
    d.update(mounted=True, uuid="resignatured")
    return True, "volume resignatured and mounted as snap-1a2b-datastore-ssd-02"


plab("vmware", "vm-vmfs-snapshot-volume", "hard", "Datastore Vanished After the LUN Was Re-presented",
     ticket="INC-9152: after the array team re-presented the LUN with a new ID, datastore-ssd-02 is gone. VMs must not need re-registering. The LUN was also grown to 4 TB.",
     symptom="ESXi sees an unresolved VMFS snapshot volume.", goal="The datastore mounts with its original signature and uses the whole LUN.",
     world={"datastore": {"datastore-ssd-02": {"mounted": False, "uuid": "original", "capacity-gb": 2048}}, "lun": {"naa.600a098038": {"size-gb": 4096}}},
     verbs=[("list", "esxcli storage vmfs snapshot list", "datastore"), ("list", "esxcli storage core device list", "lun"), ("do", "esxcli storage vmfs snapshot mount", _vmfs_mount, {"-l": NAME}),
            ("do", "esxcli storage vmfs snapshot resignature", _vmfs_resig, {"-l": NAME}), ("set", "vmkfstools --growfs", "datastore", {"-d": NAME, "--size-gb": "capacity-gb"}), ("run", "govc datastore.check", _vmfs)],
     tasks=[("The datastore is mounted", ("datastore/datastore-ssd-02/mounted", True)), ("It keeps its original signature", ("datastore/datastore-ssd-02/uuid", "original")), ("VMFS is grown to the LUN size", lambda w: _vmfs(w)[0])],
     keep=("The signature is not rewritten", ("datastore/datastore-ssd-02/uuid", "original")),
     fix=["esxcli storage vmfs snapshot mount -l datastore-ssd-02", "vmkfstools --growfs -d datastore-ssd-02 --size-gb 4096", "govc datastore.check"],
     damage=[["esxcli storage vmfs snapshot resignature -l datastore-ssd-02"]],
     hints=["List unresolved snapshot volumes.", "Mount keeps the UUID; resignature writes a new one and VMs lose their paths.", "Then grow VMFS to the new LUN size."], learn=["Snapshot VMFS volumes", "Growing VMFS"])


def _apd(w):
    d, n = w["device"]["naa.600a098077"], w["path"]
    good = d["state"] == "on" and all(x["state"] == "active" for x in n.values()) and d["psp"] == "VMW_PSP_RR" and w["setting"]["VMCP"]["apd-response"] == "restartConservative"
    return verdict(good, "2/2 paths active, round robin; HA will restart VMs on APD", "datastore in All Paths Down or HA takes no action on storage loss")


plab("vmware", "vm-all-paths-down", "hard", "Datastore Went All-Paths-Down",
     ticket="INC-9160: both iSCSI paths to a datastore are dead after a switch change set MTU 1500 on the storage VLAN, and HA did nothing for the hung VMs.",
     symptom="APD events in vmkernel.log.", goal="Paths recover with multipathing, and HA is set to restart VMs on APD.",
     world={"device": {"naa.600a098077": {"state": "dead", "psp": "VMW_PSP_FIXED"}}, "path": {"vmhba64:C0:T0:L3": {"state": "dead", "vmk": "vmk1"}, "vmhba64:C1:T0:L3": {"state": "dead", "vmk": "vmk3"}},
            "vmknic": {"vmk1": {"mtu": 9000}, "vmk3": {"mtu": 9000}}, "switch": {"storage-vlan": {"mtu": 1500}}, "setting": {"VMCP": {"apd-response": "disabled", "pdl-response": "restart"}}},
     verbs=[("list", "esxcli storage core path list", "path"), ("list", "esxcli storage core device list", "device"), ("set", "esxcli storage nmp device set", "device", {"-d": NAME, "--psp": ("psp", ["VMW_PSP_FIXED", "VMW_PSP_RR"])}),
            ("set", "esxcli network ip interface set", "vmknic", {"-i": NAME, "-m": "mtu"}), ("set", "switch storage-vlan mtu", "switch", {"--vlan": NAME, "--mtu": "mtu"}),
            ("do", "esxcli storage core adapter rescan", lambda w, n, o: _rescan(w)), ("set", "govc cluster.vmcp", "setting", {"-name": NAME, "-apd-response": ("apd-response", ["disabled", "warning", "restartConservative", "restartAggressive"]), "-pdl-response": ("pdl-response", ["disabled", "warning", "restart"])}),
            ("run", "govc datastore.check", _apd)],
     tasks=[("The storage network passes jumbo frames and the paths are active", [("switch/storage-vlan/mtu", 9000), lambda w: all(p["state"] == "active" for p in w["path"].values())]),
            ("The device uses round robin", ("device/naa.600a098077/psp", "VMW_PSP_RR")), ("HA restarts VMs conservatively on APD", lambda w: _apd(w)[0])],
     keep=("Jumbo frames stay on the VMkernel adapters and PDL response stays", [("vmknic/vmk1/mtu", 9000), ("vmknic/vmk3/mtu", 9000), ("setting/VMCP/pdl-response", "restart")]),
     fix=["switch storage-vlan mtu --vlan storage-vlan --mtu 9000", "esxcli storage core adapter rescan", "esxcli storage nmp device set -d naa.600a098077 --psp VMW_PSP_RR", "govc cluster.vmcp -name VMCP -apd-response restartConservative", "govc datastore.check"],
     damage=[["esxcli network ip interface set -i vmk1 -m 1500"]],
     hints=["Compare the MTU end to end.", "APD is temporary: fix the path and rescan.", "VM Component Protection decides HA's reaction."], learn=["APD", "VMCP"])


def _rescan(w):
    good = w["switch"]["storage-vlan"]["mtu"] >= 9000
    for p in w["path"].values():
        p["state"] = "active" if good else "dead"
    w["device"]["naa.600a098077"]["state"] = "on" if good else "dead"
    return good, "rescan complete" if good else "rescan: paths still dead (ping -d -s 8972 fails)"


def _pdl(w):
    d, ds = w["device"], w["datastore"]["ds-archive"]
    good = "naa.dead01" not in d and ds["mounted"] and ds["backing"] == "naa.new02" and w["vm"]["archive-01"]["power"] == "on"
    return verdict(good, "ds-archive mounted on the replacement device; archive-01 running", "device in Permanent Device Loss; stale entry or VM not restarted")


plab("vmware", "vm-permanent-device-loss", "hard", "A LUN Was Unmapped and the Host Reports Permanent Loss",
     ticket="INC-9168: a LUN was decommissioned by mistake. The array restored its content to a new LUN (naa.new02). The host still holds the dead device.",
     symptom="PDL sense codes; VM archive-01 is invalid.", goal="The dead device is removed, the datastore mounts from the new LUN and the VM runs.",
     world={"device": {"naa.dead01": {"state": "permanently-lost", "attached": True}, "naa.new02": {"state": "on", "attached": True}}, "datastore": {"ds-archive": {"mounted": False, "backing": "naa.dead01"}}, "vm": {"archive-01": {"power": "off", "registered": True}}},
     verbs=[("list", "esxcli storage core device list", "device"), ("set", "esxcli storage core device detach", "device", {"-d": NAME, "--attached": "attached"}),
            ("del", "esxcli storage core device remove", "device", {"-d": NAME}), ("show", "govc datastore.info", "datastore"),
            ("do", "esxcli storage vmfs mount-replacement", lambda w, n, o: _pdl_mount(w), {"-d": NAME}), ("set", "govc vm.power", "vm", {"-vm": NAME, "-state": ("power", ["on", "off"])}),
            ("del", "govc vm.unregister", "vm", {"-vm": NAME}), ("run", "govc datastore.check", _pdl)],
     tasks=[("The dead device is gone", lambda w: "naa.dead01" not in w["device"]), ("The datastore is mounted from the new device", [("datastore/ds-archive/mounted", True), ("datastore/ds-archive/backing", "naa.new02")]), ("archive-01 is running", lambda w: _pdl(w)[0])],
     keep=("The VM stays registered", lambda w: w["vm"].get("archive-01", {}).get("registered") is True),
     fix=["esxcli storage core device detach -d naa.dead01 --attached false", "esxcli storage core device remove -d naa.dead01", "esxcli storage vmfs mount-replacement -d naa.new02", "govc vm.power -vm archive-01 -state on", "govc datastore.check"],
     damage=[["govc vm.unregister -vm archive-01"]],
     hints=["PDL is permanent: waiting does not help.", "Detach and remove the stale device.", "Mount the volume from naa.new02, then power the VM on."], learn=["PDL versus APD", "Device removal"])


def _pdl_mount(w):
    if "naa.dead01" in w["device"]:
        return False, "cannot mount: stale device still registered"
    w["datastore"]["ds-archive"].update(mounted=True, backing="naa.new02")
    return True, "datastore mounted"


def _slog(w):
    h, f = w["syslog"]["esxi-01"], w["ruleset"]["syslog"]
    good = h["loghost"] == "udp://monitor-prod-01.fixitlab.local:514" and h["logdir"] == "/vmfs/volumes/datastore-nfs-01/logs" and f["enabled"]
    return verdict(good, "monitor-prod-01 receives esxi-01 messages; logs persist across reboot", "no messages at the log server; logs on ramdisk are lost at reboot")


plab("vmware", "vm-syslog-not-forwarded", "easy", "ESXi Logs Are Lost at Reboot",
     ticket="AUD-72: after a crash there were no logs: esxi-01 logs to ramdisk, forwards nowhere and its firewall blocks syslog.", symptom="Logs vanish at reboot.",
     goal="Logs persist on shared storage and reach the log server.",
     world={"syslog": {"esxi-01": {"loghost": "-", "logdir": "/scratch/log"}}, "ruleset": {"syslog": {"enabled": False}}},
     verbs=[("show", "esxcli system syslog config get", "syslog"), ("set", "esxcli system syslog config set", "syslog", {"--host": NAME, "--loghost": "loghost", "--logdir": "logdir"}),
            ("show", "esxcli network firewall ruleset list", "ruleset"), ("set", "esxcli network firewall ruleset set", "ruleset", {"-r": NAME, "-e": "enabled"}), ("run", "esxcli system syslog mark", _slog)],
     tasks=[("Logs go to persistent storage", ("syslog/esxi-01/logdir", "/vmfs/volumes/datastore-nfs-01/logs")), ("They are forwarded to monitor-prod-01 over UDP 514", ("syslog/esxi-01/loghost", "udp://monitor-prod-01.fixitlab.local:514")), ("The firewall allows it and the test mark arrives", lambda w: _slog(w)[0])],
     keep=("Logs are not pointed back at ramdisk", ("syslog/esxi-01/logdir", lambda v: not v.startswith("/tmp"))),
     fix=["esxcli system syslog config set --host esxi-01 --logdir /vmfs/volumes/datastore-nfs-01/logs --loghost udp://monitor-prod-01.fixitlab.local:514", "esxcli network firewall ruleset set -r syslog -e true", "esxcli system syslog mark"],
     damage=[["esxcli system syslog config set --host esxi-01 --logdir /tmp/log"]],
     hints=["Read the syslog configuration.", "Forwarding needs the target and the firewall ruleset.", "Use datastore-nfs-01 for persistence."], learn=["ESXi syslog", "ESXi firewall rulesets"])
