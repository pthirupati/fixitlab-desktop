"""Bare metal provisioning gaps: Ironic, Kickstart and cloud-init."""
from .product_kit import NAME, plab, verdict


def _ironic(w):
    n, p = w["node"]["compute-07"], w["port"]["compute-07"]
    good = n["provision-state"] == "active" and p["address"] == "3c:ec:ef:12:07:aa" and n["boot-interface"] == "ipxe" and n["deploy-interface"] == "direct"
    return verdict(good, "compute-07: active; ssh cloud-user ok", "compute-07: deploy failed (timeout waiting for the agent: no DHCP for this MAC)")


def _ironic_deploy(w, name, opts):
    n, p = w["node"]["compute-07"], w["port"]["compute-07"]
    good = p["address"] == "3c:ec:ef:12:07:aa" and n["boot-interface"] == "ipxe" and n["deploy-interface"] == "direct"
    n["provision-state"] = "active" if good else "deploy failed"
    return True, f"compute-07: {n['provision-state']}"


plab("baremetal", "bm-ironic-deploy-timeout", "hard", "Ironic Deployment Times Out Waiting for the Agent",
     ticket="INC-9801: compute-07 got a new NIC (MAC 3c:ec:ef:12:07:aa). Its Ironic port still holds the old MAC and the boot interface is plain pxe on a UEFI-only board that needs ipxe.",
     symptom="deploy failed: timeout.", goal="compute-07 deploys.",
     world={"node": {"compute-07": {"provision-state": "deploy failed", "boot-interface": "pxe", "deploy-interface": "direct"}}, "port": {"compute-07": {"address": "3c:ec:ef:12:07:01"}}},
     verbs=[("show", "openstack baremetal node show", "node"), ("set", "openstack baremetal node set", "node", {"--node": NAME, "--boot-interface": ("boot-interface", ["pxe", "ipxe", "redfish-virtual-media"]), "--deploy-interface": ("deploy-interface", ["direct", "ramdisk"])}),
            ("show", "openstack baremetal port show", "port"), ("set", "openstack baremetal port set", "port", {"--node": NAME, "--address": "address"}), ("do", "openstack baremetal node deploy", _ironic_deploy), ("run", "ssh-compute-07", _ironic)],
     tasks=[("The port carries the new MAC", ("port/compute-07/address", "3c:ec:ef:12:07:aa")), ("The node boots with ipxe", ("node/compute-07/boot-interface", "ipxe")), ("The node is active", lambda w: _ironic(w)[0])],
     keep=("The deploy interface stays direct", ("node/compute-07/deploy-interface", "direct")),
     fix=["openstack baremetal port set compute-07 --address 3c:ec:ef:12:07:aa", "openstack baremetal node set compute-07 --boot-interface ipxe", "openstack baremetal node deploy compute-07", "ssh-compute-07"],
     damage=[["openstack baremetal node set compute-07 --deploy-interface ramdisk"]],
     hints=["Show the node and its port.", "DHCP answers only known MAC addresses.", "Fix MAC and boot interface, then deploy."], learn=["Ironic ports", "Boot interfaces"])


def _ks(w):
    k = w["kickstart"]["ks.cfg"]
    good = k["url"] == "http://10.20.30.44/rhel9/BaseOS" and k["ignoredisk"] == "sda" and k["clearpart"] == "sda" and k["rootpw"] == "locked" and k["reboot"] is True
    return verdict(good, "unattended install finished; data disk sdb intact; host rebooted", "installer stops for input, or the data disk is wiped")


plab("baremetal", "bm-kickstart-data-disk", "medium", "Kickstart Install Would Wipe the Data Disk",
     ticket="CHG-9808: reinstall a database server unattended. The kickstart points at a dead mirror, clears every disk and sets a root password.", symptom="The installer cannot fetch packages.",
     goal="The install is unattended, touches only sda, locks root and reboots.",
     world={"kickstart": {"ks.cfg": {"url": "http://10.20.30.9/rhel9/BaseOS", "ignoredisk": "-", "clearpart": "all", "rootpw": "plaintext", "reboot": False}}, "disk": {"sdb": {"data": "database"}}},
     verbs=[("show", "ksedit show", "kickstart"), ("set", "ksedit set", "kickstart", {"--file": NAME, "--url": "url", "--only-use": "ignoredisk", "--clearpart": "clearpart", "--rootpw": ("rootpw", ["plaintext", "locked", "hashed"]), "--reboot": "reboot"}),
            ("list", "lsblk-plan", "disk"), ("run", "ksvalidator", _ks)],
     tasks=[("Packages come from the mirror on 10.20.30.44", ("kickstart/ks.cfg/url", "http://10.20.30.44/rhel9/BaseOS")), ("Only sda is used and cleared", [("kickstart/ks.cfg/ignoredisk", "sda"), ("kickstart/ks.cfg/clearpart", "sda")]), ("Root is locked and the host reboots when done", lambda w: _ks(w)[0])],
     keep=("The data disk is never a clearpart target", ("kickstart/ks.cfg/clearpart", lambda v: v != "sdb")),
     fix=["ksedit set ks.cfg --url http://10.20.30.44/rhel9/BaseOS --only-use sda --clearpart sda", "ksedit set ks.cfg --rootpw locked --reboot true", "ksvalidator"],
     damage=[["ksedit set ks.cfg --clearpart sdb"]],
     hints=["Validate the file.", "`ignoredisk --only-use` and `clearpart --drives` limit what is touched.", "Lock root and add reboot."], learn=["Kickstart directives", "Protecting data disks"], limits=("`ksedit` stands in for editing ks.cfg.",))


def _ci(w):
    u, d = w["userdata"]["user-data"], w["datasource"]["seed"]
    good = u["header"] == "#cloud-config" and u["hostname"] == "gpu-node-09" and u["ssh-key"] == "ops@fixitlab" and u["packages"] == ["chrony"] and d["instance-id"] != "iid-0001"
    return verdict(good, "cloud-init status: done; ssh ops@gpu-node-09 ok", "cloud-init status: done (but nothing applied) or no SSH access")


plab("baremetal", "bm-cloud-init-not-applied", "medium", "Provisioned Node Ignores Its cloud-init Data",
     ticket="INC-9815: gpu-node-09 deployed without hostname, key or packages: user-data lacks its header and the instance-id was reused, so cloud-init treats it as already done.", symptom="cloud-init did nothing.",
     goal="The user data is valid and runs on this instance.",
     world={"userdata": {"user-data": {"header": "-", "hostname": "gpu-node-09", "ssh-key": "-", "packages": []}}, "datasource": {"seed": {"instance-id": "iid-0001"}}},
     verbs=[("show", "ci-userdata show", "userdata"), ("set", "ci-userdata set", "userdata", {"--file": NAME, "--header": "header", "--hostname": "hostname", "--ssh-authorized-key": "ssh-key", "--packages": "packages"}),
            ("show", "ci-metadata show", "datasource"), ("set", "ci-metadata set", "datasource", {"--file": NAME, "--instance-id": "instance-id"}), ("run", "cloud-init status", _ci)],
     tasks=[("The file starts with the cloud-config header", ("userdata/user-data/header", "#cloud-config")), ("It sets the key and installs chrony", [("userdata/user-data/ssh-key", "ops@fixitlab"), ("userdata/user-data/packages", ["chrony"])]), ("A new instance-id makes cloud-init run", lambda w: _ci(w)[0])],
     keep=("The hostname is unchanged", ("userdata/user-data/hostname", "gpu-node-09")),
     fix=["ci-userdata set user-data --header '#cloud-config' --ssh-authorized-key ops@fixitlab --packages chrony", "ci-metadata set seed --instance-id iid-0009", "cloud-init status"],
     damage=[["ci-userdata set user-data --hostname localhost"]],
     hints=["Read user-data and metadata.", "cloud-config needs its first line.", "Per-instance modules run once per instance-id."], learn=["cloud-config", "Instance identity"], limits=("`ci-userdata`/`ci-metadata` stand in for editing the NoCloud seed files.",))
