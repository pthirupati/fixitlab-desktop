"""OpenStack operator work: Octavia, Barbican, Swift, Ironic, Magnum, Designate, Manila, RabbitMQ, Galera, Kolla, OVN and Ceph."""
from .product_kit import NAME, plab, verdict


def _lb(w):
    p, m, h = w["pool"]["web-pool"], w["member"], w["monitor"]["web-hm"]
    good = p["algorithm"] == "ROUND_ROBIN" and h["url-path"] == "/healthz" and all(x["subnet"] == "web-subnet" and x["port"] == 8080 for x in m.values())
    return verdict(good, "members ONLINE; curl VIP: 200", "members ERROR; curl VIP: 503 Service Unavailable")


plab("openstack", "os-octavia-members-error", "medium", "Load Balancer Returns 503 and Members Are in ERROR",
     ticket="INC-8101: the web load balancer answers 503 after the app moved to port 8080 with a /healthz endpoint.", symptom="All pool members are ERROR.",
     goal="The members are healthy and the VIP serves requests.",
     world={"pool": {"web-pool": {"algorithm": "ROUND_ROBIN"}}, "monitor": {"web-hm": {"type": "HTTP", "url-path": "/", "delay": 5}},
            "member": {"web-01": {"address": "10.50.1.11", "port": 80, "subnet": "web-subnet"}, "web-02": {"address": "10.50.1.12", "port": 80, "subnet": "web-subnet"}}},
     verbs=[("list", "openstack loadbalancer member list", "member"), ("set", "openstack loadbalancer member set", "member", {"--protocol-port": "port"}),
            ("show", "openstack loadbalancer healthmonitor show", "monitor"), ("set", "openstack loadbalancer healthmonitor set", "monitor", {"--url-path": "url-path"}),
            ("del", "openstack loadbalancer member delete", "member"), ("run", "openstack loadbalancer status show", _lb)],
     tasks=[("Both members listen on 8080", lambda w: all(m["port"] == 8080 for m in w["member"].values())), ("The monitor checks /healthz", ("monitor/web-hm/url-path", "/healthz")), ("The VIP answers", lambda w: _lb(w)[0])],
     keep=("Both members stay in the pool", lambda w: len(w["member"]) == 2),
     fix=["openstack loadbalancer member set web-01 --protocol-port 8080", "openstack loadbalancer member set web-02 --protocol-port 8080", "openstack loadbalancer healthmonitor set web-hm --url-path /healthz", "openstack loadbalancer status show"],
     damage=[["openstack loadbalancer member delete web-02"]],
     hints=["`status show` and the member list.", "Port and health path both changed with the release.", "The app listens on 8080 and serves /healthz."], learn=["Octavia members", "Health monitors"])


def _secret(w):
    s, a = w["secret"]["tls-shop"], w["acl"]["tls-shop"]
    good = s["payload-type"] == "application/octet-stream" and s["expires"] == "2028-01-01" and "octavia" in a["users"] and w["listener"]["https"]["secret"] == "tls-shop"
    return verdict(good, "listener ACTIVE; openssl s_client shows CN=shop.fixitlab.local", "listener ERROR: could not fetch certificate (403 or expired)")


plab("openstack", "os-barbican-tls-secret", "medium", "HTTPS Listener Cannot Read Its Certificate",
     ticket="INC-8108: after certificate renewal the HTTPS listener is in ERROR. The new secret was stored with the old expiry and Octavia was not granted access.",
     symptom="Octavia reports 403 fetching the secret.", goal="The listener uses a valid secret that only the load-balancer service may read.",
     world={"secret": {"tls-shop": {"payload-type": "application/octet-stream", "expires": "2026-12-31"}}, "acl": {"tls-shop": {"users": ["admin"], "project-access": False}}, "listener": {"https": {"secret": "tls-shop-old"}}},
     verbs=[("show", "openstack secret get", "secret"), ("set", "openstack secret update", "secret", {"--expiration": "expires"}),
            ("show", "openstack acl get", "acl"), ("set", "openstack acl user add", "acl", {"--user": "users", "--project-access": "project-access"}),
            ("show", "openstack loadbalancer listener show", "listener"), ("set", "openstack loadbalancer listener set", "listener", {"--default-tls-container-ref": ("secret", ["tls-shop", "tls-shop-old"])}),
            ("run", "openstack loadbalancer status show", _secret)],
     tasks=[("The secret carries the renewed expiry 2028-01-01", ("secret/tls-shop/expires", "2028-01-01")), ("Octavia's user may read it", ("acl/tls-shop/users", lambda v: {"admin", "octavia"} <= set(v))), ("The listener uses it and is ACTIVE", lambda w: _secret(w)[0])],
     keep=("The secret is not opened to the whole project", ("acl/tls-shop/project-access", False)),
     fix=["openstack secret update tls-shop --expiration 2028-01-01", "openstack acl user add tls-shop --user admin,octavia", "openstack loadbalancer listener set https --default-tls-container-ref tls-shop", "openstack loadbalancer status show"],
     damage=[["openstack acl user add tls-shop --project-access true"]],
     hints=["Look at the secret, its ACL and the listener.", "Barbican secrets are private until granted.", "The ACL list replaces the old one."], learn=["Barbican secrets and ACLs", "Octavia TLS"])


def _swift(w):
    c, a = w["container"]["backups"], w["account"]["AUTH_backup"]
    good = a["quota-gb"] >= 2000 and c["read-acl"] == "backup-project:restore" and c["versions"] and w["ring"]["object"]["rebalanced"]
    return verdict(good, "upload 1.2 TB: ok; restore user can read; replicas 3/3", "upload: 413 Request Entity Too Large, restore 403, or replicas 2/3")


plab("openstack", "os-swift-quota-ring", "medium", "Swift Uploads Fail and Replicas Are Short",
     ticket="INC-8115: nightly dumps get 413, the restore account gets 403, and a new disk was added but the object ring was not rebalanced.",
     symptom="413 on upload; 2 of 3 replicas.", goal="Uploads succeed, restores can read, old versions are kept and the ring is balanced.",
     world={"account": {"AUTH_backup": {"quota-gb": 500}}, "container": {"backups": {"read-acl": "-", "versions": False}}, "ring": {"object": {"replicas": 3, "rebalanced": False}}},
     verbs=[("show", "openstack object store account show", "account"), ("set", "openstack object store account set", "account", {"--quota-gb": "quota-gb"}),
            ("show", "openstack container show", "container"), ("set", "openstack container set", "container", {"--read-acl": "read-acl", "--versioning": "versions"}),
            ("show", "swift-ring-builder object.builder show", "ring"), ("set", "swift-ring-builder object.builder rebalance", "ring", {"--done": "rebalanced"}),
            ("run", "swift upload-test", _swift)],
     tasks=[("The account quota is at least 2 TB", ("account/AUTH_backup/quota-gb", lambda v: v >= 2000)), ("Only the restore user may read, and versioning is on", [("container/backups/read-acl", "backup-project:restore"), ("container/backups/versions", True)]),
            ("The ring is rebalanced and the upload has three replicas", lambda w: _swift(w)[0])],
     keep=("The container is not public and three replicas remain", [("container/backups/read-acl", lambda v: ".r:*" not in v), ("ring/object/replicas", 3)]),
     fix=["openstack object store account set AUTH_backup --quota-gb 2048", "openstack container set backups --read-acl backup-project:restore --versioning true", "swift-ring-builder object.builder rebalance object --done true", "swift upload-test"],
     damage=[["openstack container set backups --read-acl '.r:*'"]],
     limits=("`--done true` is how this lab takes the action; the real `swift-ring-builder` command has no such option.",),
     hints=["Check the account, container and ring.", "An ACL names project:user.", "A ring change takes effect after rebalance."], learn=["Swift ACLs and quotas", "Rings"])


def _ironic(w):
    n = w["node"]["bm-07"]
    good = n["provision-state"] == "available" and n["maintenance"] is False and n["bmc-address"] == "10.60.0.57" and n["resource-class"] == "baremetal-gpu"
    return verdict(good, "openstack server create --flavor bm.gpu: ACTIVE on bm-07", "No valid host was found for flavor bm.gpu")


def _ironic_manage(w, name, opts):
    n = w["node"].get(name or "")
    if n is None:
        return False, "node not found"
    if n["bmc-address"] != "10.60.0.57":
        return False, f"cannot reach BMC at {n['bmc-address']} (IPMI timeout)"
    if n["maintenance"]:
        return False, "node is in maintenance"
    n["provision-state"] = "available"
    return True, "node cleaned and made available"


plab("openstack", "os-ironic-node-not-schedulable", "hard", "Bare Metal Flavor Finds No Valid Host",
     ticket="INC-8122: bm-07 was replaced (new BMC 10.60.0.57) and left in maintenance; GPU bare metal requests fail.", symptom="No valid host was found.",
     goal="bm-07 is manageable, correctly classed and available to Nova.",
     world={"node": {"bm-07": {"provision-state": "manageable", "maintenance": True, "bmc-address": "10.60.0.50", "resource-class": "baremetal"}}},
     verbs=[("show", "openstack baremetal node show", "node"), ("set", "openstack baremetal node set", "node", {"--driver-info": "bmc-address", "--resource-class": "resource-class"}),
            ("set", "openstack baremetal node maintenance unset", "node", {"--maintenance": "maintenance"}), ("do", "openstack baremetal node provide", _ironic_manage),
            ("del", "openstack baremetal node delete", "node"), ("run", "openstack server create", _ironic)],
     tasks=[("The BMC address is the new one", ("node/bm-07/bmc-address", "10.60.0.57")), ("Maintenance is cleared and the class is baremetal-gpu", [("node/bm-07/maintenance", False), ("node/bm-07/resource-class", "baremetal-gpu")]),
            ("The node is available and the server is built", lambda w: _ironic(w)[0])],
     keep=("The node is not deleted from Ironic", lambda w: "bm-07" in w["node"]),
     fix=["openstack baremetal node set bm-07 --driver-info 10.60.0.57 --resource-class baremetal-gpu", "openstack baremetal node maintenance unset bm-07 --maintenance false", "openstack baremetal node provide bm-07", "openstack server create"],
     damage=[["openstack baremetal node delete bm-07"]],
     hints=["Show the node.", "Provisioning needs a reachable BMC and no maintenance flag.", "The flavor asks for the resource class baremetal-gpu."], learn=["Ironic provision states", "Resource classes"])


def _magnum(w):
    c, t = w["cluster"]["team-k8s"], w["template"]["k8s-130"]
    good = c["status"] == "CREATE_COMPLETE" and c["node-count"] == 3 and t["network-driver"] == "calico" and t["keypair"] == "ops-key"
    return verdict(good, "kubectl get nodes: 1 control plane, 3 workers Ready", "CREATE_FAILED: keypair not found / workers NotReady (no CNI)")


def _magnum_create(w, name, opts):
    t = w["template"]["k8s-130"]
    c = w["cluster"]["team-k8s"]
    c["status"] = "CREATE_COMPLETE" if t["keypair"] == "ops-key" and t["network-driver"] == "calico" else "CREATE_FAILED"
    return True, f"cluster team-k8s: {c['status']}"


plab("openstack", "os-magnum-cluster-create", "medium", "Magnum Cluster Ends in CREATE_FAILED",
     ticket="INC-8128: a team's Kubernetes cluster fails to build: the template names a deleted keypair and an unsupported network driver.", symptom="CREATE_FAILED.",
     goal="The cluster builds with three workers.",
     world={"template": {"k8s-130": {"network-driver": "flannel-legacy", "keypair": "old-key"}}, "cluster": {"team-k8s": {"status": "CREATE_FAILED", "node-count": 3, "template": "k8s-130"}}},
     verbs=[("show", "openstack coe cluster template show", "template"), ("set", "openstack coe cluster template update", "template", {"--network-driver": ("network-driver", ["calico", "flannel-legacy"]), "--keypair": ("keypair", ["ops-key", "old-key"])}),
            ("show", "openstack coe cluster show", "cluster"), ("do", "openstack coe cluster create", _magnum_create, {"--cluster-template": "t"}), ("set", "openstack coe cluster resize", "cluster", {"--node-count": "node-count"}),
            ("run", "openstack coe cluster health", _magnum)],
     tasks=[("The template names the current keypair", ("template/k8s-130/keypair", "ops-key")), ("It uses the calico driver", ("template/k8s-130/network-driver", "calico")), ("The cluster is rebuilt and healthy", lambda w: _magnum(w)[0])],
     keep=("The cluster keeps three workers", ("cluster/team-k8s/node-count", 3)),
     fix=["openstack coe cluster template update k8s-130 --keypair ops-key --network-driver calico", "openstack coe cluster create team-k8s --cluster-template k8s-130", "openstack coe cluster health"],
     damage=[["openstack coe cluster resize team-k8s --node-count 1"]],
     hints=["Show the cluster and its template.", "The keypair old-key was deleted; ops-key replaces it.", "Fix the template, then create again."], learn=["Magnum templates", "Cluster health"])


def _dns(w):
    z, r = w["zone"]["fixitlab.local."], w["recordset"]["shop.fixitlab.local."]
    good = z["status"] == "ACTIVE" and r["records"] == "172.24.4.150" and r["ttl"] <= 300
    return verdict(good, "dig shop.fixitlab.local @ns1: 172.24.4.150", "dig: stale address or SERVFAIL")


plab("openstack", "os-designate-stale-record", "easy", "DNS Still Points to the Old Floating IP",
     ticket="INC-8134: shop moved to floating IP 172.24.4.150; names still resolve to the old one and the zone shows ERROR after a bad transfer.",
     symptom="Users reach the retired server.", goal="The zone is active and shop resolves to the new address with a short TTL.",
     world={"zone": {"fixitlab.local.": {"status": "ERROR", "email": "ops@fixitlab.local"}}, "recordset": {"shop.fixitlab.local.": {"type": "A", "records": "172.24.4.99", "ttl": 86400}}},
     verbs=[("show", "openstack zone show", "zone"), ("set", "openstack zone set", "zone", {"--status": ("status", ["ACTIVE"])}), ("del", "openstack zone delete", "zone"),
            ("show", "openstack recordset show", "recordset"), ("set", "openstack recordset set", "recordset", {"--record": "records", "--ttl": "ttl"}), ("run", "dig-shop", _dns)],
     tasks=[("The zone is ACTIVE", ("zone/fixitlab.local./status", "ACTIVE")), ("shop points to 172.24.4.150 with a TTL of 300 or less", [("recordset/shop.fixitlab.local./records", "172.24.4.150"), ("recordset/shop.fixitlab.local./ttl", lambda v: v <= 300)]), ("The name resolves correctly", lambda w: _dns(w)[0])],
     keep=("The zone is kept", lambda w: "fixitlab.local." in w["zone"]),
     fix=["openstack zone set fixitlab.local. --status ACTIVE", "openstack recordset set shop.fixitlab.local. --record 172.24.4.150 --ttl 300", "dig-shop"],
     damage=[["openstack zone delete fixitlab.local."]],
     hints=["Show the zone and the record.", "Fix the zone before expecting answers.", "Names end with a dot."], learn=["Designate zones and recordsets", "TTL"])


def _manila(w):
    s, a = w["share"]["team-data"], w["access"]["team-data"]
    good = s["size-gb"] >= 200 and a["access-to"] == "10.50.1.0/24" and a["level"] == "rw"
    return verdict(good, "web-01: mount ok; write ok", "web-01: mount.nfs: access denied, or No space left on device")


plab("openstack", "os-manila-share-access", "easy", "Shared File System Refuses the New Subnet",
     ticket="INC-8140: after the web tier moved to 10.50.1.0/24 the Manila share is denied, and it is also full at 100 GB.", symptom="access denied on mount.",
     goal="The web subnet mounts the share read-write with room to grow.",
     world={"share": {"team-data": {"size-gb": 100, "used-gb": 100, "proto": "NFS"}}, "access": {"team-data": {"access-to": "10.50.9.0/24", "level": "ro"}}},
     verbs=[("show", "openstack share show", "share"), ("set", "openstack share resize", "share", {"--new-size": "size-gb"}), ("show", "openstack share access list", "access"),
            ("set", "openstack share access create", "access", {"--access-to": "access-to", "--access-level": ("level", ["rw", "ro"])}), ("run", "mount-test", _manila)],
     tasks=[("The share is at least 200 GB", ("share/team-data/size-gb", lambda v: v >= 200)), ("The web subnet has access", ("access/team-data/access-to", "10.50.1.0/24")), ("The mount is read-write and works", lambda w: _manila(w)[0])],
     keep=("Access is not opened to everyone", ("access/team-data/access-to", lambda v: v != "0.0.0.0/0")),
     fix=["openstack share resize team-data --new-size 200", "openstack share access create team-data --access-to 10.50.1.0/24 --access-level rw", "mount-test"],
     damage=[["openstack share access create team-data --access-to 0.0.0.0/0"]],
     hints=["Check size and access rules.", "Rules are per client subnet.", "The web tier is 10.50.1.0/24."], learn=["Manila access rules", "Share resize"])


def _mq(w):
    n, q = w["node"], w["queue"]["compute.compute-01"]
    good = all(x["running"] for x in n.values()) and n["rabbit@ctl-02"]["alarm"] == "none" and q["consumers"] >= 1
    return verdict(good, "openstack compute service list: compute-01 up", "compute service down; RPC timeouts in nova-conductor.log")


def _mq_start(w, name, opts):
    n = w["node"].get(name or "")
    if n is None:
        return False, "node not found"
    if n["disk-free-gb"] < 5:
        return False, "disk alarm: publishers blocked; free space before starting"
    n.update(running=True, alarm="none")
    w["queue"]["compute.compute-01"]["consumers"] = 1
    return True, f"{name} joined the cluster"


plab("openstack", "os-rabbitmq-disk-alarm", "hard", "Nova RPC Times Out Because RabbitMQ Is Blocked",
     ticket="INC-8146: instance builds hang. One of three RabbitMQ nodes stopped after its disk filled with old logs.", symptom="MessagingTimeout in the nova logs.",
     goal="All broker nodes run without alarms and compute-01 consumes its queue.",
     world={"node": {"rabbit@ctl-01": {"running": True, "alarm": "none", "disk-free-gb": 40}, "rabbit@ctl-02": {"running": False, "alarm": "disk", "disk-free-gb": 1}, "rabbit@ctl-03": {"running": True, "alarm": "none", "disk-free-gb": 38}},
            "queue": {"compute.compute-01": {"messages": 120, "consumers": 0}}},
     verbs=[("list", "rabbitmqctl cluster_status", "node"), ("list", "rabbitmqctl list_queues", "queue"), ("set", "rabbitmqctl rotate_logs", "node", {"-n": NAME, "--free-gb": "disk-free-gb"}),
            ("do", "rabbitmqctl start_app", _mq_start, {"-n": NAME}), ("set", "rabbitmqctl purge_queue", "queue", {"-q": NAME, "--messages": "messages"}), ("run", "nova-check", _mq)],
     tasks=[("ctl-02 has free disk again", ("node/rabbit@ctl-02/disk-free-gb", lambda v: v >= 5)), ("The node is running with no alarm", [("node/rabbit@ctl-02/running", True), ("node/rabbit@ctl-02/alarm", "none")]), ("compute-01 answers", lambda w: _mq(w)[0])],
     keep=("Queued messages are not purged", ("queue/compute.compute-01/messages", 120)),
     fix=["rabbitmqctl rotate_logs -n rabbit@ctl-02 --free-gb 30", "rabbitmqctl start_app -n rabbit@ctl-02", "nova-check"],
     damage=[["rabbitmqctl purge_queue -q compute.compute-01 --messages 0"]],
     hints=["Check the cluster status.", "The disk alarm blocks publishers cluster-wide.", "Free space, then start the application on that node."], learn=["RabbitMQ alarms", "Clustered RPC"])


def _galera(w):
    n = w["node"]
    good = all(x["wsrep_local_state"] == "Synced" and x["wsrep_cluster_size"] == 3 for x in n.values())
    return verdict(good, "keystone token issue: ok; cluster size 3, all Synced", "keystone: 500; WSREP has not yet prepared node for application use")


def _bootstrap(w, name, opts):
    n = w["node"].get(name or "")
    if n is None:
        return False, "node not found"
    if any(x["seqno"] > n["seqno"] for x in w["node"].values()):
        return False, "refused: this node is not the most advanced; bootstrapping it would lose transactions"
    n.update(wsrep_local_state="Synced", wsrep_cluster_size=1)
    return True, f"bootstrapped primary component on {name}"


def _join(w, name, opts):
    n = w["node"].get(name or "")
    boot = [x for x in w["node"].values() if x["wsrep_local_state"] == "Synced"]
    if n is None or not boot:
        return False, "no primary component to join"
    n["wsrep_local_state"] = "Synced"
    size = sum(x["wsrep_local_state"] == "Synced" for x in w["node"].values())
    for x in w["node"].values():
        if x["wsrep_local_state"] == "Synced":
            x["wsrep_cluster_size"] = size
    return True, f"{name} joined; cluster size {size}"


plab("openstack", "os-galera-bootstrap", "hard", "Control Plane Database Will Not Start After a Power Cut",
     ticket="INC-8152: all three Galera nodes lost power. None will form a cluster; every API returns 500.", symptom="No primary component.",
     goal="The cluster is bootstrapped from the most advanced node with no lost transactions.",
     world={"node": {"ctl-01": {"seqno": 88120, "wsrep_local_state": "Initialized", "wsrep_cluster_size": 0}, "ctl-02": {"seqno": 88431, "wsrep_local_state": "Initialized", "wsrep_cluster_size": 0}, "ctl-03": {"seqno": 88431, "wsrep_local_state": "Initialized", "wsrep_cluster_size": 0}}},
     verbs=[("list", "galera status", "node"), ("set", "galera set-seqno", "node", {"--node": NAME, "--seqno": "seqno"}), ("do", "galera_new_cluster", _bootstrap, {"--node": NAME}), ("do", "galera join", _join, {"--node": NAME}), ("run", "keystone-check", _galera)],
     tasks=[("The cluster is bootstrapped from a node with the highest seqno", lambda w: any(w["node"][n]["wsrep_local_state"] == "Synced" for n in ("ctl-02", "ctl-03"))),
            ("All three nodes are Synced", lambda w: all(x["wsrep_local_state"] == "Synced" for x in w["node"].values())), ("Keystone answers", lambda w: _galera(w)[0])],
     keep=("No node's sequence number is altered", [("node/ctl-02/seqno", 88431), ("node/ctl-03/seqno", 88431)]),
     fix=["galera_new_cluster --node ctl-02", "galera join --node ctl-03", "galera join --node ctl-01", "keystone-check"],
     damage=[["galera set-seqno --node ctl-02 --seqno 0"]], partial=[["galera_new_cluster --node ctl-01"], ["galera_new_cluster --node ctl-02"]],
     hints=["Compare the seqno of each node.", "Bootstrap one node only, the most advanced.", "The others join it."], learn=["Galera recovery", "seqno"])


def _kolla(w):
    g = w["globals"]["globals.yml"]
    good = g["enable_octavia"] and g["kolla_internal_vip_address"] == "10.50.0.250" and w["run"]["reconfigure"]["result"] == "ok"
    return verdict(good, "octavia containers healthy on all controllers", "openstack loadbalancer list: public endpoint for load-balancer service not found")


def _kolla_run(w, name, opts):
    g = w["globals"]["globals.yml"]
    ok_ = w["run"]["prechecks"]["result"] == "ok"
    w["run"]["reconfigure"]["result"] = "ok" if ok_ and g["enable_octavia"] else "failed"
    return ok_, "PLAY RECAP: failed=0" if ok_ else "run prechecks successfully first"


def _kolla_pre(w, name, opts):
    good = w["globals"]["globals.yml"]["kolla_internal_vip_address"] == "10.50.0.250"
    w["run"]["prechecks"]["result"] = "ok" if good else "failed"
    return good, "prechecks passed" if good else "fatal: VIP 10.50.0.25 is already in use by another host"


plab("openstack", "os-kolla-enable-service", "medium", "Enabling Octavia With Kolla Fails Its Prechecks",
     ticket="CHG-8160: add the load-balancer service. Someone mistyped the internal VIP (it must be 10.50.0.250).", symptom="The service is not deployed.",
     goal="Prechecks pass and Octavia is deployed with kolla-ansible.",
     world={"globals": {"globals.yml": {"enable_octavia": False, "kolla_internal_vip_address": "10.50.0.25", "openstack_release": "2026.2"}}, "run": {"prechecks": {"result": "not run"}, "reconfigure": {"result": "not run"}}},
     verbs=[("show", "kolla-ansible globals show", "globals"), ("set", "kolla-ansible globals set", "globals", {"--enable-octavia": "enable_octavia", "--internal-vip": "kolla_internal_vip_address", "--release": "openstack_release"}),
            ("do", "kolla-ansible prechecks", _kolla_pre), ("do", "kolla-ansible reconfigure", _kolla_run), ("run", "openstack loadbalancer list", _kolla)],
     tasks=[("Octavia is enabled and the VIP is correct", [("globals/globals.yml/enable_octavia", True), ("globals/globals.yml/kolla_internal_vip_address", "10.50.0.250")]),
            ("Prechecks pass", ("run/prechecks/result", "ok")), ("The service is reconfigured and answers", lambda w: _kolla(w)[0])],
     keep=("The release is not changed", ("globals/globals.yml/openstack_release", "2026.2")),
     fix=["kolla-ansible globals set --enable-octavia true --internal-vip 10.50.0.250", "kolla-ansible prechecks", "kolla-ansible reconfigure", "openstack loadbalancer list"],
     damage=[["kolla-ansible globals set --release 2027.1"]],
     hints=["Read globals and run prechecks.", "The error names the VIP.", "Reconfigure only after prechecks pass."], learn=["Kolla Ansible", "Prechecks"])


def _ovn(w):
    p, c = w["port"]["web-01-port"], w["chassis"]["compute-02"]
    good = p["requested-chassis"] == "compute-02" and p["up"] and c["ovn-controller"] == "active" and "10.50.1.11" in p["addresses"]
    return verdict(good, "ping web-01 from web-02: 0% packet loss", "ping web-01: 100% packet loss; port is down")


def _ovn_start(w, name, opts):
    c = w["chassis"].get(name or "")
    if c is None:
        return False, "unknown chassis"
    c["ovn-controller"] = "active"
    p = w["port"]["web-01-port"]
    p["up"] = p["requested-chassis"] == name
    return True, "ovn-controller started"


plab("openstack", "os-ovn-port-down", "hard", "Migrated Instance Has No Network With OVN",
     ticket="INC-8166: web-01 was migrated to compute-02 and has no connectivity: ovn-controller is stopped there and the port is still bound to compute-01.",
     symptom="The logical port is down.", goal="The port is bound on compute-02 and traffic flows.",
     world={"port": {"web-01-port": {"requested-chassis": "compute-01", "up": False, "addresses": "fa:16:3e:aa:01:11 10.50.1.11"}}, "chassis": {"compute-01": {"ovn-controller": "active"}, "compute-02": {"ovn-controller": "inactive"}}},
     verbs=[("show", "ovn-nbctl show-port", "port"), ("set", "ovn-nbctl lsp-set-options", "port", {"--requested-chassis": ("requested-chassis", ["compute-01", "compute-02"]), "--addresses": "addresses"}),
            ("list", "ovn-sbctl list-chassis", "chassis"), ("do", "kolla-toolbox start-ovn-controller", _ovn_start, {"--host": NAME}), ("run", "ping-web-01", _ovn)],
     tasks=[("The port is requested on compute-02", ("port/web-01-port/requested-chassis", "compute-02")), ("ovn-controller runs on compute-02", ("chassis/compute-02/ovn-controller", "active")), ("The port is up and web-01 answers", lambda w: _ovn(w)[0])],
     keep=("The port keeps its addresses", ("port/web-01-port/addresses", "fa:16:3e:aa:01:11 10.50.1.11")),
     fix=["ovn-nbctl lsp-set-options web-01-port --requested-chassis compute-02", "kolla-toolbox start-ovn-controller --host compute-02", "ping-web-01"],
     damage=[["ovn-nbctl lsp-set-options web-01-port --addresses unknown"]],
     hints=["Look at the port and the chassis.", "A chassis without ovn-controller cannot bind ports.", "Set the chassis before starting the controller."], learn=["OVN port binding", "Chassis"])


def _ceph(w):
    c, k, p = w["cinder-backend"]["rbd-1"], w["ceph-auth"]["client.cinder"], w["pool"]["volumes"]
    good = c["rbd_pool"] == "volumes" and c["rbd_user"] == "cinder" and any("profile rbd pool=volumes" in x for x in k["caps"]) and p["application"] == "rbd" and not p["full"]
    return verdict(good, "openstack volume create: available", "openstack volume create: error (cinder-volume: permission denied or pool not found)")


plab("openstack", "os-ceph-cinder-backend", "medium", "Volumes Go to Error With the Ceph Backend",
     ticket="INC-8172: new volumes end in error since the Ceph pool was rebuilt.", symptom="cinder-volume logs permission denied on the pool.",
     goal="Cinder creates volumes in the volumes pool with a least-privilege key.",
     world={"cinder-backend": {"rbd-1": {"rbd_pool": "volume", "rbd_user": "cinder"}}, "ceph-auth": {"client.cinder": {"caps": ["mon 'profile rbd'"]}}, "pool": {"volumes": {"application": "-", "full": False, "size": 3}}},
     verbs=[("show", "openstack volume backend show", "cinder-backend"), ("set", "openstack volume backend set", "cinder-backend", {"--rbd-pool": "rbd_pool", "--rbd-user": "rbd_user"}),
            ("show", "ceph auth get", "ceph-auth"), ("set", "ceph auth caps", "ceph-auth", {"--caps": "caps"}), ("show", "ceph osd pool get", "pool"),
            ("set", "ceph osd pool application enable", "pool", {"--app": ("application", ["rbd", "cephfs", "rgw"]), "--size": "size"}), ("run", "openstack volume create", _ceph)],
     tasks=[("Cinder points at the volumes pool", ("cinder-backend/rbd-1/rbd_pool", "volumes")), ("The cinder key may use that pool", ("ceph-auth/client.cinder/caps", lambda v: any("profile rbd pool=volumes" in x for x in v))),
            ("The pool is enabled for RBD and a volume is created", lambda w: _ceph(w)[0])],
     keep=("The key gets no admin rights and the pool keeps three copies", [("ceph-auth/client.cinder/caps", lambda v: not any("allow *" in x for x in v)), ("pool/volumes/size", 3)]),
     fix=["openstack volume backend set rbd-1 --rbd-pool volumes", "ceph auth caps client.cinder --caps 'mon profile rbd' 'osd profile rbd pool=volumes'", "ceph osd pool application enable volumes --app rbd", "openstack volume create"],
     damage=[["ceph auth caps client.cinder --caps 'osd allow *' 'osd profile rbd pool=volumes'"]],
     hints=["Check the backend, the key and the pool.", "The key needs an osd capability scoped to the pool.", "New pools must have an application enabled."], learn=["Ceph RBD for Cinder", "cephx capabilities"])
