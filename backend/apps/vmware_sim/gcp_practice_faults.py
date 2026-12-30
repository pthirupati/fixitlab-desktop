"""Independent Google Cloud faults for the composed labs (see `practice_kit`). Each owns its resources."""

from __future__ import annotations

from . import gcp_labs as gl
from . import gcp_model as gm
from . import gcp_model2 as m2
from .practice_kit import Fault, all_of, catalogue, check

FAULTS: list[Fault] = []
ZONE = "us-central1-a"
OFFICE = "198.51.100.0/24"
OFFICE_IP, WORLD_IP = "198.51.100.9", "203.0.113.50"


def fault(key, topics, name, symptom, task, look, cause, control, target, fix, pred, keep=None):
    def wrap(setup):
        FAULTS.append(Fault(key, tuple(topics.split()), name, symptom, task, setup, pred, keep, look, cause, control, target, tuple(fix)))
        return setup
    return wrap


def row(s, key, name, field="name"):
    return next((x for x in s.get(key) or [] if x.get(field) == name), {})


def vm(s, name, ip, **kw):
    kw.setdefault("tags", [name])
    return gl._add_vm(s, name, internal_ip=f"10.128.0.{ip}", **kw)


def disk(s, name, size=100, attached=None, **extra):
    d = {"id": f"disk-{name}", "name": name, "zone": ZONE, "size_gb": size, "type": "pd-balanced", "state": "READY",
         "attached_to": attached, "boot": False, "mode": "rw", "device_name": name, **extra}
    s["disks"].append(d)
    if attached:
        row(s, "instances", attached).setdefault("extra_disks", []).append(name)
    return d


def kept(key, name, label):
    return lambda s: check(row(s, key, name), f"{label} {name} was deleted")


def rule(s, name, ports, *, sources, tags, priority=1000, action="ALLOW"):
    s["firewall_rules"].append(gl._rule(name, priority=priority, action=action, protocols=f"tcp:{ports}", sources=sources, tags=tags))


def reaches(s, inst, ip, port):
    return gm.firewall_verdict(s, row(s, "instances", inst), direction="INGRESS", remote_ip=ip, port=port)[0]


def start_vm(name):
    return ("instance_action", {"instance_name": name, "op": "start"})


# ═══ Compute Engine ══════════════════════════════════════════════════════════
@fault("vm_start", "compute-engine",
       "the report VM is stopped", "The daily report is missing: vm-reports is terminated.",
       "Start vm-reports.", "Compute Engine > VM instances, Status.", "vm-reports is TERMINATED.",
       "Start / Resume the instance.", "vm-reports is RUNNING.",
       [start_vm("vm-reports")], lambda s: check(row(s, "instances", "vm-reports").get("status") == "RUNNING", "vm-reports is not running"),
       kept("instances", "vm-reports", "instance"))
def _(s):
    vm(s, "vm-reports", 31, status="TERMINATED")


@fault("vm_size", "compute-engine monitoring",
       "the render VM is undersized", "Render jobs on vm-render take hours; it has 2 shared vCPUs.",
       "Change vm-render to e2-standard-4 and leave it running.", "VM instances > vm-render, Machine type.", "vm-render is an e2-micro.",
       "Stop the instance, edit the machine type, start it again.", "Machine type e2-standard-4 and status RUNNING.",
       [("instance_action", {"instance_name": "vm-render", "op": "stop"}), ("__settle__", {}),
        ("set_machine_type", {"instance_name": "vm-render", "machine_type": "e2-standard-4"}), start_vm("vm-render")],
       lambda s: all_of((row(s, "instances", "vm-render").get("machine_type") == "e2-standard-4", "vm-render is not e2-standard-4"),
                        (row(s, "instances", "vm-render").get("status") == "RUNNING", "vm-render is not running")),
       kept("instances", "vm-render", "instance"))
def _(s):
    vm(s, "vm-render", 32, machine_type="e2-micro")


@fault("vm_spot", "compute-engine load-balancing",
       "a batch VM pays standard price", "The nightly batch VM tolerates interruption but still runs as a standard VM.",
       "Make vm-nightly a Spot VM (no automatic restart, terminate on maintenance).", "VM instances > vm-nightly, Availability policies.",
       "vm-nightly uses the STANDARD provisioning model.", "Stop the instance, then change its scheduling.",
       "Provisioning model SPOT, automatic restart off, host maintenance TERMINATE.",
       [("set_scheduling", {"instance_name": "vm-nightly", "provisioning_model": "SPOT", "automatic_restart": False, "on_host_maintenance": "TERMINATE"})],
       lambda s: check((row(s, "instances", "vm-nightly").get("scheduling") or {}).get("provisioning_model") == "SPOT", "vm-nightly is not a Spot VM"),
       kept("instances", "vm-nightly", "instance"))
def _(s):
    vm(s, "vm-nightly", 33, status="TERMINATED")


@fault("vm_sa", "compute-engine iam",
       "a VM runs as the default service account", "Audit: vm-etl uses the broad Compute Engine default service account.",
       "Run vm-etl as the service account etl-runner.", "VM instances > vm-etl, API and identity management.",
       "vm-etl uses the default compute service account.", "Stop the instance and change its service account.",
       "Service account etl-runner@fixitlab-prod-247319.iam.gserviceaccount.com.",
       [("set_service_account", {"instance_name": "vm-etl", "service_account": "etl-runner@fixitlab-prod-247319.iam.gserviceaccount.com"})],
       lambda s: check(row(s, "instances", "vm-etl").get("service_account") == "etl-runner@fixitlab-prod-247319.iam.gserviceaccount.com",
                       "vm-etl still uses another service account"),
       kept("instances", "vm-etl", "instance"))
def _(s):
    s["service_accounts"].append({"email": "etl-runner@fixitlab-prod-247319.iam.gserviceaccount.com", "display": "ETL runner"})
    vm(s, "vm-etl", 34, status="TERMINATED")


# ═══ persistent disks and snapshots ══════════════════════════════════════════
@fault("disk_attach", "persistent-disks compute-engine",
       "the media disk is not attached", "vm-media was rebuilt and its media disk is still detached.",
       "Attach disk-media to vm-media.", "Compute Engine > Disks > disk-media, In use by.", "disk-media is not attached to any instance.",
       "Edit the VM and attach the existing disk.", "disk-media attached to vm-media; no new disk.",
       [("attach_disk", {"instance_name": "vm-media", "disk_name": "disk-media"})],
       lambda s: check(row(s, "disks", "disk-media").get("attached_to") == "vm-media", "disk-media is not attached to vm-media"),
       kept("disks", "disk-media", "disk"))
def _(s):
    vm(s, "vm-media", 35)
    disk(s, "disk-media", 500)


@fault("disk_resize", "persistent-disks monitoring",
       "the queue disk is full", "Writes on vm-queue fail: its data disk is full.",
       "Grow disk-queue to at least 200 GB.", "Compute Engine > Disks > disk-queue.", "disk-queue is only 50 GB.",
       "Edit the disk size (persistent disks can only grow).", "200 GB or more, still attached to vm-queue.",
       [("resize_disk", {"disk_name": "disk-queue", "size_gb": 200})],
       lambda s: check(int(row(s, "disks", "disk-queue").get("size_gb") or 0) >= 200, "disk-queue is still smaller than 200 GB"),
       lambda s: check(row(s, "disks", "disk-queue").get("attached_to") == "vm-queue", "disk-queue was detached"))
def _(s):
    vm(s, "vm-queue", 36)
    disk(s, "disk-queue", 50, attached="vm-queue")


@fault("disk_snapshot", "snapshots persistent-disks",
       "the orders disk has no snapshot", "A migration runs tonight and disk-orders has no restore point.",
       "Snapshot disk-orders as snap-orders-premigration.", "Compute Engine > Snapshots.", "There is no snapshot of disk-orders.",
       "Create snapshot.", "Snapshot name snap-orders-premigration, source disk disk-orders.",
       [("create_snapshot", {"disk_name": "disk-orders", "name": "snap-orders-premigration"})],
       lambda s: check(row(s, "snapshots", "snap-orders-premigration").get("source_disk") == "disk-orders", "snap-orders-premigration of disk-orders does not exist"),
       kept("disks", "disk-orders", "disk"))
def _(s):
    disk(s, "disk-orders", 100)


@fault("disk_restore", "snapshots persistent-disks",
       "a lost disk must be restored from its snapshot", "The wiki disk was deleted; snap-wiki-daily still exists.",
       "Create disk-wiki-restored from snap-wiki-daily.", "Compute Engine > Snapshots > snap-wiki-daily.",
       "The wiki disk is gone and only its snapshot remains.", "Create a disk from the snapshot.",
       "Disk disk-wiki-restored restored from snap-wiki-daily; keep the snapshot.",
       [("create_disk_from_snapshot", {"snapshot": "snap-wiki-daily", "name": "disk-wiki-restored"})],
       lambda s: check(row(s, "disks", "disk-wiki-restored").get("restored_from") == "snap-wiki-daily", "disk-wiki-restored has not been restored"),
       kept("snapshots", "snap-wiki-daily", "snapshot"))
def _(s):
    s["snapshots"].append({"name": "snap-wiki-daily", "source_disk": "disk-wiki", "size_gb": 40, "status": "READY",
                           "created": "2026-09-30T02:00:00Z", "seq": 0})


# ═══ VPC and firewall ════════════════════════════════════════════════════════
@fault("fw_web", "firewall-rules vpc load-balancing",
       "the shop refuses HTTPS", "Customers time out on port 443 of vm-shop.",
       "Allow TCP 443 from the internet to instances tagged vm-shop.", "VPC network > Firewall.", "No ingress rule allows 443 to vm-shop.",
       "Create a firewall rule.", "Ingress ALLOW tcp:443, source 0.0.0.0/0, target tag vm-shop, network vpc-prod.",
       [("create_firewall_rule", {"name": "allow-shop-https", "network": "vpc-prod", "protocols": "tcp:443", "source_ranges": ["0.0.0.0/0"], "target_tags": ["vm-shop"]})],
       lambda s: check(reaches(s, "vm-shop", WORLD_IP, 443), "443 is still blocked for vm-shop"),
       lambda s: check(not reaches(s, "vm-shop", WORLD_IP, 22), "SSH to vm-shop is now open to the internet"))
def _(s):
    vm(s, "vm-shop", 37)
    rule(s, "allow-shop-http", 80, sources=["0.0.0.0/0"], tags=["vm-shop"])


@fault("fw_ssh", "firewall-rules iam vpc",
       "SSH to the admin host is open to everyone", "Security scan: port 22 of vm-admin is reachable from any address.",
       "Restrict SSH to vm-admin to the office range.", "VPC network > Firewall > allow-admin-ssh.", "allow-admin-ssh has source 0.0.0.0/0.",
       "Edit the source ranges of the rule.", f"Source range {OFFICE} only.",
       [("update_firewall_rule", {"name": "allow-admin-ssh", "source_ranges": [OFFICE]})],
       lambda s: all_of((not reaches(s, "vm-admin", WORLD_IP, 22), "SSH is still reachable from the internet"),
                        (reaches(s, "vm-admin", OFFICE_IP, 22), "the office can no longer SSH")),
       kept("instances", "vm-admin", "instance"))
def _(s):
    vm(s, "vm-admin", 38)
    rule(s, "allow-admin-ssh", 22, sources=["0.0.0.0/0"], tags=["vm-admin"])


@fault("fw_priority", "firewall-rules monitoring",
       "a deny rule shadows the partner allow rule", "The partner is refused although an allow rule exists for its address.",
       "Make allow-partner take effect without removing the deny rule.", "VPC network > Firewall: compare priorities of the vm-feed rules.",
       "deny-feed (priority 500) is evaluated before allow-partner (priority 900).", "Change the priority of allow-partner.",
       "allow-partner priority below 500; deny-feed stays enabled.",
       [("update_firewall_rule", {"name": "allow-partner", "priority": 400})],
       lambda s: check(reaches(s, "vm-feed", "203.0.113.20", 443), "the partner is still denied"),
       lambda s: check(not reaches(s, "vm-feed", "203.0.113.200", 443), "other addresses can now reach the feed"))
def _(s):
    vm(s, "vm-feed", 39)
    rule(s, "deny-feed", 443, sources=["0.0.0.0/0"], tags=["vm-feed"], priority=500, action="DENY")
    rule(s, "allow-partner", 443, sources=["203.0.113.20/32"], tags=["vm-feed"], priority=900)


@fault("fw_tag", "firewall-rules compute-engine",
       "a new web VM is missing its network tag", "vm-blog does not answer on port 80 although the firewall rule exists.",
       "Give vm-blog the network tag blog-web.", "VM instances > vm-blog, Network tags; rule allow-blog-http.",
       "allow-blog-http targets the tag blog-web and vm-blog does not have it.", "Edit the VM's network tags.", "vm-blog carries the tag blog-web.",
       [("set_network_tags", {"instance_name": "vm-blog", "tags": ["vm-blog", "blog-web"]})],
       lambda s: check(reaches(s, "vm-blog", WORLD_IP, 80), "vm-blog is still unreachable on port 80"),
       lambda s: check(row(s, "firewall_rules", "allow-blog-http").get("target_tags") == ["blog-web"], "the firewall rule was changed instead of the VM"))
def _(s):
    vm(s, "vm-blog", 40)
    rule(s, "allow-blog-http", 80, sources=["0.0.0.0/0"], tags=["blog-web"])


@fault("subnet_new", "vpc",
       "the data team has no subnet", "A data-processing rollout needs its own subnet, which does not exist.",
       "Create subnet subnet-data (10.130.0.0/24, us-central1) in vpc-prod.", "VPC network > vpc-prod > Subnets.", "subnet-data is missing.",
       "Add subnet.", "Name subnet-data, region us-central1, range 10.130.0.0/24.",
       [("create_subnet", {"network": "vpc-prod", "name": "subnet-data", "region": "us-central1", "range": "10.130.0.0/24"})],
       lambda s: check(any(x.get("name") == "subnet-data" and x.get("range") == "10.130.0.0/24"
                           for x in row(s, "networks", "vpc-prod").get("subnets") or []), "subnet-data 10.130.0.0/24 does not exist"))
def _(s):
    pass


@fault("google_access", "vpc cloud-storage",
       "private VMs cannot reach Google APIs", "VMs without external IPs cannot read Cloud Storage from the private subnet.",
       "Turn on Private Google Access for subnet-private.", "VPC network > vpc-prod > subnet-private.", "Private Google Access is off on subnet-private.",
       "Edit the subnet.", "Private Google Access: On.",
       [("update_subnet", {"network": "vpc-prod", "subnet": "subnet-private", "private_google_access": True})],
       lambda s: check(any(x.get("name") == "subnet-private" and x.get("private_google_access") for x in row(s, "networks", "vpc-prod").get("subnets") or []),
                       "Private Google Access is still off"))
def _(s):
    row(s, "networks", "vpc-prod")["subnets"].append({"name": "subnet-private", "region": "us-central1", "range": "10.131.0.0/24",
                                                      "private_google_access": False})


@fault("cloud_nat", "vpc load-balancing",
       "private VMs have no outbound internet", "Package updates fail on private VMs: there is no Cloud NAT in vpc-prod.",
       "Create a Cloud Router router-egress with a NAT gateway nat-egress on vpc-prod.", "Network services > Cloud NAT.",
       "No router or NAT gateway exists.", "Create the router, then the NAT gateway on it.",
       "Router router-egress (us-central1, vpc-prod) with NAT nat-egress.",
       [("create_router", {"name": "router-egress", "network": "vpc-prod", "region": "us-central1"}),
        ("create_nat", {"router": "router-egress", "name": "nat-egress"})],
       lambda s: check(any(n.get("name") == "nat-egress" for n in row(s, "routers", "router-egress").get("nats") or []),
                       "there is no NAT gateway nat-egress on router-egress"))
def _(s):
    pass


@fault("bad_route", "vpc compute-engine",
       "a stray route black-holes payments traffic", "Calls to the payment provider fail since a custom route was added.",
       "Delete the custom route route-payments-old and keep route-onprem.", "VPC network > Routes.",
       "route-payments-old sends 203.0.113.0/24 to a decommissioned appliance.", "Delete the route.", "route-payments-old is gone; route-onprem stays.",
       [("delete_route", {"name": "route-payments-old"})],
       lambda s: check(not row(s, "routes", "route-payments-old"), "route-payments-old still exists"),
       kept("routes", "route-onprem", "route"))
def _(s):
    s.setdefault("routes", []).extend([
        {"name": "route-payments-old", "network": "vpc-prod", "dest": "203.0.113.0/24", "next_hop": "old-nva", "priority": 100, "tags": []},
        {"name": "route-onprem", "network": "vpc-prod", "dest": "192.168.0.0/16", "next_hop": "vpn-tunnel-1", "priority": 1000, "tags": []}])


# ═══ IAM ═════════════════════════════════════════════════════════════════════
def bound(s, member, role):
    return any(b.get("member") == member and b.get("role") == role for b in s.get("iam_bindings") or [])


CONTRACTOR, ANALYST = "user:contractor@fixitlab.io", "user:analyst@fixitlab.io"


@fault("iam_excess", "iam",
       "a contractor is project Owner", "Access review: the contractor has the Owner role.",
       "Leave contractor@fixitlab.io with roles/viewer only.", "IAM & Admin > IAM.", "contractor@fixitlab.io holds roles/owner.",
       "Remove the Owner binding and grant Viewer.", "roles/viewer and neither roles/owner nor roles/editor.",
       [("remove_iam_binding", {"member": CONTRACTOR, "role": "roles/owner"}), ("add_iam_binding", {"member": CONTRACTOR, "role": "roles/viewer"})],
       lambda s: all_of((not bound(s, CONTRACTOR, "roles/owner") and not bound(s, CONTRACTOR, "roles/editor"), "the contractor still has a write role"),
                        (bound(s, CONTRACTOR, "roles/viewer"), "the contractor has no viewer role")),
       lambda s: check(bound(s, "user:admin@fixitlab.io", "roles/owner"), "the administrator lost Owner"))
def _(s):
    s["iam_bindings"].append({"member": CONTRACTOR, "role": "roles/owner"})


@fault("iam_grant", "iam gke",
       "the on-call engineer cannot manage VMs", "oncall@fixitlab.io gets 403 when restarting an instance.",
       "Grant oncall@fixitlab.io roles/compute.instanceAdmin.v1 and no broader role.", "IAM & Admin > IAM.",
       "oncall@fixitlab.io has no Compute role.", "Grant access.", "roles/compute.instanceAdmin.v1 only.",
       [("add_iam_binding", {"member": "user:oncall@fixitlab.io", "role": "roles/compute.instanceAdmin.v1"})],
       lambda s: check(bound(s, "user:oncall@fixitlab.io", "roles/compute.instanceAdmin.v1"), "the Instance Admin role is not granted"),
       lambda s: check(not bound(s, "user:oncall@fixitlab.io", "roles/owner") and not bound(s, "user:oncall@fixitlab.io", "roles/editor"),
                       "oncall was given a basic Owner/Editor role"))
def _(s):
    pass


# ═══ Cloud Storage ═══════════════════════════════════════════════════════════
def bucket(s, name, **extra):
    s["buckets"].append({"name": name, "location": "US", "storage_class": "STANDARD", "objects": [{"name": "data.bin", "size": 10}],
                         "uniform_access": True, "public_access_prevention": "inherited", "iam": [], "acl_public_objects": [], **extra})


@fault("bucket_public", "cloud-storage iam",
       "a bucket is public", "Invoices in fixitlab-invoices can be downloaded anonymously.",
       "Remove the allUsers grant from fixitlab-invoices and enforce public access prevention.",
       "Cloud Storage > fixitlab-invoices > Permissions.", "allUsers holds Storage Object Viewer and public access prevention is inherited.",
       "Remove the principal, then enforce public access prevention.", "No allUsers binding; public access prevention enforced.",
       [("remove_bucket_iam", {"bucket": "fixitlab-invoices", "member": "allUsers", "role": "roles/storage.objectViewer"}),
        ("set_bucket_public_access_prevention", {"bucket": "fixitlab-invoices", "value": "enforced"})],
       lambda s: all_of((not any(b["member"] == "allUsers" for b in row(s, "buckets", "fixitlab-invoices").get("iam") or []), "allUsers still has access"),
                        (row(s, "buckets", "fixitlab-invoices").get("public_access_prevention") == "enforced", "public access prevention is not enforced")),
       kept("buckets", "fixitlab-invoices", "bucket"))
def _(s):
    bucket(s, "fixitlab-invoices", iam=[{"member": "allUsers", "role": "roles/storage.objectViewer"}])


@fault("bucket_acl", "cloud-storage",
       "object ACLs are still in use", "Policy requires uniform bucket-level access on fixitlab-uploads.",
       "Enable uniform bucket-level access on fixitlab-uploads.", "Cloud Storage > fixitlab-uploads > Permissions, Access control.",
       "fixitlab-uploads uses fine-grained access control.", "Switch to uniform access.", "Uniform bucket-level access enabled.",
       [("set_bucket_uniform_access", {"bucket": "fixitlab-uploads", "enabled": True})],
       lambda s: check(row(s, "buckets", "fixitlab-uploads").get("uniform_access"), "uniform access is still disabled"))
def _(s):
    bucket(s, "fixitlab-uploads", uniform_access=False)


@fault("bucket_grant", "cloud-storage iam gke",
       "the analyst cannot read the exports", "analyst@fixitlab.io gets 403 on fixitlab-exports.",
       "Grant analyst@fixitlab.io Storage Object Viewer on the bucket fixitlab-exports only.", "Cloud Storage > fixitlab-exports > Permissions.",
       "The bucket policy has no binding for the analyst.", "Grant access on the bucket, not on the project.",
       "Bucket binding roles/storage.objectViewer for user:analyst@fixitlab.io.",
       [("add_bucket_iam", {"bucket": "fixitlab-exports", "member": ANALYST, "role": "roles/storage.objectViewer"})],
       lambda s: check({"member": ANALYST, "role": "roles/storage.objectViewer"} in (row(s, "buckets", "fixitlab-exports").get("iam") or []),
                       "the analyst has no viewer role on the bucket"),
       lambda s: check(not any(b.get("member") == ANALYST for b in s.get("iam_bindings") or []), "the role was granted on the whole project"))
def _(s):
    bucket(s, "fixitlab-exports")


@fault("bucket_new", "cloud-storage snapshots",
       "the archive bucket was never created", "The archive job fails: bucket fixitlab-archive-eu does not exist.",
       "Create fixitlab-archive-eu in EU with storage class COLDLINE.", "Cloud Storage > Buckets.", "No bucket of that name exists.",
       "Create bucket.", "Name fixitlab-archive-eu, location EU, class COLDLINE.",
       [("create_bucket", {"name": "fixitlab-archive-eu", "location": "EU", "storage_class": "COLDLINE"})],
       lambda s: check(row(s, "buckets", "fixitlab-archive-eu").get("location") == "EU"
                       and row(s, "buckets", "fixitlab-archive-eu").get("storage_class") == "COLDLINE", "there is no EU COLDLINE bucket fixitlab-archive-eu"))
def _(s):
    pass


# ═══ load balancing and monitoring ═══════════════════════════════════════════
@fault("health_check", "load-balancing",
       "a health check probes the wrong port", "All backends of the API are unhealthy although they serve on 8080.",
       "Point the health check hc-api at port 8080, path /healthz.", "Compute Engine > Health checks > hc-api.", "hc-api probes port 80 path /.",
       "Edit the health check.", "Port 8080 and request path /healthz.",
       [("update_health_check", {"name": "hc-api", "port": 8080, "path": "/healthz"})],
       lambda s: check(row(s, "health_checks", "hc-api").get("port") == 8080 and row(s, "health_checks", "hc-api").get("path") == "/healthz",
                       "hc-api does not probe 8080 /healthz"))
def _(s):
    s["health_checks"].append({"name": "hc-api", "protocol": "HTTP", "port": 80, "path": "/", "interval_s": 5})


@fault("forwarding", "load-balancing",
       "HTTPS has no frontend", "The load balancer has no HTTPS frontend, so port 443 is refused.",
       "Create the forwarding rule fr-web-https on port 443 to target-pool-web.", "Network services > Load balancing > Frontends.",
       "No forwarding rule listens on 443.", "Add a frontend (forwarding rule).", "Name fr-web-https, port 443, target target-pool-web.",
       [("create_forwarding_rule", {"name": "fr-web-https", "port": 443, "target": "target-pool-web"})],
       lambda s: check(row(s, "forwarding_rules", "fr-web-https").get("port") == 443
                       and row(s, "forwarding_rules", "fr-web-https").get("target") == "target-pool-web", "fr-web-https on 443 does not exist"))
def _(s):
    pass


@fault("alert_off", "monitoring",
       "an alert policy is disabled", "vm CPU saturation went unnoticed: the policy is switched off.",
       "Enable the alert policy cpu-saturation.", "Monitoring > Alerting > Policies.", "cpu-saturation is disabled.",
       "Enable the policy.", "Enabled.",
       [("update_alert_policy", {"name": "cpu-saturation", "enabled": True})],
       lambda s: check(row(s, "alert_policies", "cpu-saturation").get("enabled") is True, "cpu-saturation is still disabled"))
def _(s):
    s["alert_policies"].append({"name": "cpu-saturation", "metric": "compute.googleapis.com/instance/cpu/utilization", "threshold": 0.8,
                                "duration_s": 300, "enabled": False, "channels": [], "comparison": "COMPARISON_GT"})


@fault("alert_channel", "monitoring",
       "an alert has nobody to notify", "The latency alert fired but no one was told: it has no notification channel.",
       "Create the email channel sre@fixitlab.io and attach it to latency-high.", "Monitoring > Alerting > latency-high.",
       "latency-high has no notification channel.", "Create a notification channel, then edit the policy.",
       "Channel named sre-mail for sre@fixitlab.io, listed on latency-high.",
       [("create_notification_channel", {"name": "sre-mail", "email": "sre@fixitlab.io"}),
        ("update_alert_policy", {"name": "latency-high", "channels": ["sre-mail"]})],
       lambda s: check(any(row(s, "notification_channels", c).get("address") == "sre@fixitlab.io"
                           for c in row(s, "alert_policies", "latency-high").get("channels") or []), "latency-high does not notify sre@fixitlab.io"))
def _(s):
    s["alert_policies"].append({"name": "latency-high", "metric": "loadbalancing.googleapis.com/https/total_latencies", "threshold": 0.9,
                                "duration_s": 300, "enabled": True, "channels": [], "comparison": "COMPARISON_GT"})


@fault("log_sink", "monitoring cloud-storage",
       "audit logs are not exported", "Auditors need error logs archived in Cloud Storage, and no sink exists.",
       "Create the log sink errors-archive to the bucket fixitlab-logs-archive for severity>=ERROR.", "Logging > Log router.",
       "No sink exports errors.", "Create sink.",
       "Name errors-archive, destination storage.googleapis.com/fixitlab-logs-archive, filter severity>=ERROR.",
       [("log_sink_update", {"create": True, "name": "errors-archive", "destination": "storage.googleapis.com/fixitlab-logs-archive", "filter": "severity>=ERROR"})],
       lambda s: check(row(s, "log_sinks", "errors-archive").get("destination") == "storage.googleapis.com/fixitlab-logs-archive"
                       and row(s, "log_sinks", "errors-archive").get("filter", "").replace(" ", "") == "severity>=ERROR",
                       "there is no errors-archive sink with that destination and filter"))
def _(s):
    bucket(s, "fixitlab-logs-archive")


# ═══ GKE and data services ═══════════════════════════════════════════════════
@fault("gke_scale", "gke",
       "the GKE pool cannot absorb the load", "Pods are Pending: the node pool is capped at its current size.",
       "Let gke-prod default-pool autoscale between 3 and 8 nodes.", "Kubernetes Engine > gke-prod > Nodes.", "Autoscaling is off and the maximum is 3.",
       "Edit the node pool.", "Autoscaling on, minimum 3, maximum 8.",
       [("gke_update_pool", {"name": "gke-prod", "pool": "default-pool", "autoscale": True, "min": 3, "max": 8})],
       lambda s: check((row(s, "gke_clusters", "gke-prod")["node_pools"][0].get("autoscaling") or {}).get("max") == 8
                       and row(s, "gke_clusters", "gke-prod")["node_pools"][0]["autoscaling"].get("min") == 3
                       and row(s, "gke_clusters", "gke-prod")["node_pools"][0]["autoscaling"].get("enabled"), "autoscaling 3 to 8 is not configured"))
def _(s):
    pool = row(s, "gke_clusters", "gke-prod")["node_pools"][0]
    pool["autoscaling"] = {"enabled": False, "min": 1, "max": 3}


def gke(s):
    return row(s, "gke_clusters", "gke-prod")


def _pool0(s):
    return gke(s)["node_pools"][0]


@fault("gke_machine", "gke",
       "the GKE nodes are too small", "Pods with large memory requests never schedule on the gke-prod default-pool machines.",
       "Change the machine type of gke-prod default-pool to e2-standard-4.", "Kubernetes Engine > gke-prod > Nodes.",
       "default-pool runs a small machine type.", "Edit the node pool's machine type.", "default-pool on e2-standard-4.",
       [("gke_update_pool", {"name": "gke-prod", "pool": "default-pool", "machine_type": "e2-standard-4"})],
       lambda s: check(_pool0(s).get("machine_type") == "e2-standard-4", "default-pool is not on e2-standard-4"))
def _(s):
    _pool0(s)["machine_type"] = "e2-small"


@fault("gke_nodes", "gke",
       "the GKE pool was scaled down to one node", "gke-prod has a single node, so one node upgrade takes every service down.",
       "Run 3 nodes in gke-prod default-pool.", "Kubernetes Engine > gke-prod > Nodes.", "The node count is 1.",
       "Resize the node pool with `gcloud container clusters resize gke-prod --node-pool default-pool --num-nodes 3`.", "default-pool has 3 nodes.",
       [("gke_update_pool", {"name": "gke-prod", "pool": "default-pool", "node_count": 3})],
       lambda s: check(_pool0(s).get("node_count") == 3, "default-pool does not have 3 nodes"))
def _(s):
    _pool0(s)["node_count"] = 1


@fault("gke_authorized", "gke",
       "the GKE control plane is open to the internet", "Audit: the gke-prod API server accepts connections from 0.0.0.0/0.",
       "Restrict the master authorized networks of gke-prod to 203.0.113.0/24.", "Kubernetes Engine > gke-prod > Networking.",
       "Authorized networks contain 0.0.0.0/0.", "Edit control plane authorized networks.", "Only 203.0.113.0/24 is authorized.",
       [("gke_master_networks", {"name": "gke-prod", "enabled": True, "cidrs": ["203.0.113.0/24"]})],
       lambda s: check(gke(s).get("master_authorized_networks") == {"enabled": True, "cidrs": ["203.0.113.0/24"]},
                       "the control plane is not limited to 203.0.113.0/24"))
def _(s):
    gke(s)["master_authorized_networks"] = {"enabled": True, "cidrs": ["0.0.0.0/0"]}


@fault("sql_networks", "iam vpc",
       "the database accepts any address", "Audit: Cloud SQL sql-prod has 0.0.0.0/0 as an authorized network.",
       "Authorize only the office range on sql-prod.", "SQL > sql-prod > Connections > Networking.", "0.0.0.0/0 is authorized.",
       "Edit authorized networks.", f"Only {OFFICE} is authorized.",
       [("sql_set_networks", {"name": "sql-prod", "networks": [OFFICE]})],
       lambda s: check([a.get("value") for a in row(s, "cloud_sql_instances", "sql-prod").get("authorized_networks") or []] == [OFFICE],
                       "the authorized networks are not exactly the office range"))
def _(s):
    row(s, "cloud_sql_instances", "sql-prod")["authorized_networks"] = [{"name": "any", "value": "0.0.0.0/0"}]


@fault("sql_backup", "snapshots monitoring",
       "the database has no automated backups", "sql-prod cannot be restored to a point in time.",
       "Enable automated backups and point-in-time recovery on sql-prod.", "SQL > sql-prod > Backups.", "Automated backups and PITR are off.",
       "Edit the backup settings.", "Automated backups on and point-in-time recovery on.",
       [("sql_update", {"name": "sql-prod", "backup_enabled": True, "pitr": True})],
       lambda s: check((row(s, "cloud_sql_instances", "sql-prod").get("backups") or {}).get("enabled")
                       and row(s, "cloud_sql_instances", "sql-prod")["backups"].get("pitr"), "backups with PITR are not enabled"))
def _(s):
    db = row(s, "cloud_sql_instances", "sql-prod")
    db["backups"] = {"enabled": False, "start": "03:00", "pitr": False, "retained": 7}


BY_KEY = catalogue(FAULTS)

# lab series (the word in the slug) -> the faults that teach it; a lab of the series gets two of them
TOPICS = {
    "firewall-rules": ("fw_web", "fw_ssh", "fw_priority", "fw_tag"),
    "snapshots": ("disk_snapshot", "disk_restore"),
    "load-balancing": ("health_check", "forwarding"),
    "monitoring": ("alert_off", "alert_channel", "log_sink"),
    "persistent-disks": ("disk_attach", "disk_resize", "disk_snapshot", "disk_restore"),
    "cloud-storage": ("bucket_public", "bucket_acl", "bucket_grant", "bucket_new"),
    "compute-engine": ("vm_start", "vm_size", "vm_spot", "vm_sa"),
    "vpc": ("subnet_new", "google_access", "cloud_nat", "bad_route"),
    "gke": ("gke_scale", "gke_machine", "gke_nodes", "gke_authorized"),
}
