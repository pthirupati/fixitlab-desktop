"""Google Cloud: BigQuery, Spanner, Cloud Build, Artifact Registry, Shared VPC, VPC Service Controls, Interconnect,
organisation policy and Dataflow."""
from .product_kit import NAME, plab, verdict


def _bq_check(w):
    t = w["table"]["sales.events"]
    good = t["partition-field"] == "event_date" and t["require-partition-filter"] and w["sink"]["daily-report"]["where"] == "event_date"
    return verdict(good, "dry run: this query will process 2.1 GB", "dry run: this query will process 4.8 TB; quota exceeded for query bytes per day")


plab("gcp", "gcp-bigquery-full-scan", "medium", "Daily Report Exhausts the BigQuery Quota",
     ticket="FIN-44: the daily sales report scans the whole events table and hits the custom query quota before noon.",
     symptom="quotaExceeded after a few report runs.", goal="The report reads only the day it needs.",
     world={"table": {"sales.events": {"rows": 9000000000, "partition-field": "-", "require-partition-filter": False}}, "sink": {"daily-report": {"where": "-", "schedule": "hourly"}}},
     verbs=[("show", "bq show", "table"), ("set", "bq delete-rows", "table", {"--remaining": "rows"}), ("set", "bq update", "table", {"--time_partitioning_field": ("partition-field", ["event_date", "ingest_id"]), "--require_partition_filter": "require-partition-filter"}),
            ("show", "bq show-scheduled-query", "sink"), ("set", "bq update-scheduled-query", "sink", {"--where_column": "where", "--schedule": "schedule"}),
            ("run", "bq query", _bq_check)],
     tasks=[("The table is partitioned by event date", ("table/sales.events/partition-field", "event_date")), ("A partition filter is required", ("table/sales.events/require-partition-filter", True)),
            ("The report filters on the partition and scans little", lambda w: _bq_check(w)[0])],
     keep=("No data is dropped", ("table/sales.events/rows", 9000000000)),
     fix=["bq update sales.events --time_partitioning_field event_date --require_partition_filter true", "bq update-scheduled-query daily-report --where_column event_date", "bq query"],
     damage=[["bq delete-rows sales.events --remaining 0"]],
     hints=["`bq query` shows how many bytes the report reads.", "Partitioning lets BigQuery skip days.", "Partition on event_date, require the filter, and use it in the report."], learn=["Partitioned tables", "Partition filters"])


def _sp_check(w):
    i, s = w["instance"]["ledger"], w["schema"]["payments"]
    good = i["processing-units"] >= 2000 and s["primary-key"] == "uuid_v4"
    return verdict(good, "CPU 45%, p99 commit 12 ms, no hot splits", "CPU 97% on one split; commits time out")


plab("gcp", "gcp-spanner-hotspot", "hard", "Payment Writes Stall on Spanner",
     ticket="INC-6102: ledger commits time out at peak. The payments table uses a sequential key and the instance runs at 1000 processing units.",
     symptom="One split takes all writes.", goal="Writes spread across splits and the instance has headroom.",
     world={"instance": {"ledger": {"processing-units": 1000, "region": "asia-south1"}}, "schema": {"payments": {"primary-key": "sequence", "rows": 120000000}}},
     verbs=[("show", "gcloud spanner instances describe", "instance"), ("set", "gcloud spanner instances update", "instance", {"--processing-units": "processing-units"}),
            ("show", "gcloud spanner databases ddl describe", "schema"), ("set", "gcloud spanner databases ddl update", "schema", {"--primary-key": ("primary-key", ["sequence", "uuid_v4", "timestamp"])}),
            ("run", "gcloud spanner operations monitor", _sp_check)],
     tasks=[("The key no longer increases monotonically", ("schema/payments/primary-key", "uuid_v4")), ("The instance has at least 2000 processing units", ("instance/ledger/processing-units", lambda v: v >= 2000)),
            ("Commits complete without a hot split", lambda w: _sp_check(w)[0])],
     keep=("The instance stays in its region and within budget (3000 units)", [("instance/ledger/region", "asia-south1"), ("instance/ledger/processing-units", lambda v: v <= 3000)]),
     fix=["gcloud spanner databases ddl update payments --primary-key uuid_v4", "gcloud spanner instances update ledger --processing-units 2000", "gcloud spanner operations monitor"],
     damage=[["gcloud spanner instances update ledger --processing-units 10000"]],
     hints=["`gcloud spanner operations monitor` shows where the load goes.", "Monotonic keys send every insert to the last split.", "A random UUID spreads inserts."], learn=["Spanner key design", "Processing units"])


def _cb_check(w):
    t, sa = w["trigger"]["shop-main"], w["service-account"]["build-sa"]
    good = t["branch"] == "^main$" and "roles/artifactregistry.writer" in sa["roles"] and t["service-account"] == "build-sa"
    return verdict(good, "build 7f3a: SUCCESS, image pushed", "build 7f3a: FAILURE denied: Permission artifactregistry.repositories.uploadArtifacts")


plab("gcp", "gcp-cloud-build-push-denied", "medium", "Cloud Build Cannot Push the Image",
     ticket="INC-6110: builds of shop fail at the push step since the default service account was removed. The trigger also builds every branch.",
     symptom="denied on push.", goal="main builds and pushes with a least-privilege build account.",
     world={"trigger": {"shop-main": {"branch": ".*", "service-account": "default"}}, "service-account": {"build-sa": {"roles": ["roles/logging.logWriter"]}}},
     verbs=[("show", "gcloud builds triggers describe", "trigger"), ("set", "gcloud builds triggers update", "trigger", {"--branch-pattern": "branch", "--service-account": ("service-account", ["default", "build-sa"])}),
            ("show", "gcloud iam service-accounts describe", "service-account"), ("set", "gcloud projects add-iam-policy-binding", "service-account", {"--member": NAME, "--role": "roles"}),
            ("run", "gcloud builds submit", _cb_check)],
     tasks=[("The trigger runs as build-sa", ("trigger/shop-main/service-account", "build-sa")), ("build-sa can write to Artifact Registry", ("service-account/build-sa/roles", lambda v: "roles/artifactregistry.writer" in v)),
            ("Only main is built and it pushes", lambda w: _cb_check(w)[0])],
     keep=("build-sa gets no owner or editor role", ("service-account/build-sa/roles", lambda v: not {"roles/owner", "roles/editor"} & set(v))),
     fix=["gcloud builds triggers update shop-main --service-account build-sa --branch-pattern '^main$'", "gcloud projects add-iam-policy-binding --member build-sa --role roles/logging.logWriter,roles/artifactregistry.writer", "gcloud builds submit"],
     damage=[["gcloud projects add-iam-policy-binding --member build-sa --role roles/editor,roles/artifactregistry.writer"]],
     hints=["`gcloud builds submit` shows the failing permission.", "Check which account the trigger uses and what it may do.", "The role list given replaces the old one; keep log writing."], learn=["Build service accounts", "Branch filters"])


def _ar_check(w):
    r, sa = w["repository"]["shop-images"], w["node-account"]["gke-nodes"]
    good = r["location"] == "asia-south1" and "roles/artifactregistry.reader" in sa["roles"] and r["immutable-tags"] and r["cleanup-keep"] >= 10
    return verdict(good, "kubectl get pods: Running; pull 200", "ImagePullBackOff 403, or tags can be overwritten")


plab("gcp", "gcp-artifact-registry-pull", "easy", "GKE Cannot Pull From Artifact Registry",
     ticket="INC-6118: pods are in ImagePullBackOff after the move from Container Registry. Release tags must also become immutable.",
     symptom="403 on pull.", goal="Nodes pull the images, tags cannot move, old versions are cleaned up safely.",
     world={"repository": {"shop-images": {"location": "asia-south1", "immutable-tags": False, "cleanup-keep": 0}}, "node-account": {"gke-nodes": {"roles": []}}},
     verbs=[("show", "gcloud artifacts repositories describe", "repository"), ("set", "gcloud artifacts repositories update", "repository", {"--immutable-tags": "immutable-tags", "--keep-count": "cleanup-keep"}),
            ("show", "gcloud iam service-accounts describe", "node-account"), ("set", "gcloud artifacts repositories add-iam-policy-binding", "node-account", {"--member": NAME, "--role": "roles"}),
            ("run", "kubectl get pods", _ar_check)],
     tasks=[("The node account can read the repository", ("node-account/gke-nodes/roles", lambda v: "roles/artifactregistry.reader" in v)), ("Release tags are immutable", ("repository/shop-images/immutable-tags", True)),
            ("At least the last ten versions are kept and pods run", lambda w: _ar_check(w)[0])],
     keep=("Nodes get no write access", ("node-account/gke-nodes/roles", lambda v: not any(r.endswith(("writer", "admin")) for r in v))),
     fix=["gcloud artifacts repositories add-iam-policy-binding --member gke-nodes --role roles/artifactregistry.reader", "gcloud artifacts repositories update shop-images --immutable-tags true --keep-count 10", "kubectl get pods"],
     damage=[["gcloud artifacts repositories add-iam-policy-binding --member gke-nodes --role roles/artifactregistry.reader,roles/artifactregistry.admin"]],
     hints=["`kubectl get pods` shows the pull error.", "Nodes pull with their own service account.", "Grant reader; set immutability and a keep count."], learn=["Repository IAM", "Tag immutability and cleanup"])


def _svpc_check(w):
    s, sub = w["service-project"]["shop-app"], w["subnet"]["app-subnet"]
    good = s["attached-to"] == "net-host" and "shop-app-sa" in sub["users"] and w["firewall"]["allow-lb-health"]["source-ranges"] == ["130.211.0.0/22", "35.191.0.0/16"]
    return verdict(good, "instance create: RUNNING in net-host/app-subnet; health checks HEALTHY", "Required 'compute.subnetworks.use' permission, or backends UNHEALTHY")


plab("gcp", "gcp-shared-vpc-subnet-use", "hard", "Service Project Cannot Use the Shared VPC Subnet",
     ticket="INC-6125: shop-app cannot create instances in the shared subnet of host project net-host, and load-balancer health checks are blocked.",
     symptom="Missing compute.subnetworks.use; backends unhealthy.", goal="shop-app builds in the shared subnet and passes health checks.",
     world={"service-project": {"shop-app": {"attached-to": "-"}}, "subnet": {"app-subnet": {"users": ["data-sa"], "cidr": "10.40.1.0/24"}}, "firewall": {"allow-lb-health": {"source-ranges": ["10.0.0.0/8"], "port": 8080}}},
     verbs=[("list", "gcloud compute shared-vpc list-associated-resources", "service-project"), ("set", "gcloud compute shared-vpc associated-projects add", "service-project", {"--host-project": ("attached-to", ["net-host"])}),
            ("show", "gcloud compute networks subnets get-iam-policy", "subnet"), ("set", "gcloud compute networks subnets add-iam-policy-binding", "subnet", {"--members": "users"}),
            ("show", "gcloud compute firewall-rules describe", "firewall"), ("set", "gcloud compute firewall-rules update", "firewall", {"--source-ranges": "source-ranges"}),
            ("run", "gcloud compute instances create", _svpc_check)],
     tasks=[("shop-app is attached to the host project", ("service-project/shop-app/attached-to", "net-host")), ("Its service account may use the subnet", ("subnet/app-subnet/users", lambda v: {"shop-app-sa", "data-sa"} <= set(v))),
            ("Health checks come only from Google's probe ranges", ("firewall/allow-lb-health/source-ranges", ["130.211.0.0/22", "35.191.0.0/16"])), ("The instance runs and is healthy", lambda w: _svpc_check(w)[0])],
     keep=("The rule is not opened to the internet", ("firewall/allow-lb-health/source-ranges", lambda v: "0.0.0.0/0" not in v)),
     fix=["gcloud compute shared-vpc associated-projects add shop-app --host-project net-host", "gcloud compute networks subnets add-iam-policy-binding app-subnet --members data-sa,shop-app-sa",
          "gcloud compute firewall-rules update allow-lb-health --source-ranges 130.211.0.0/22,35.191.0.0/16", "gcloud compute instances create"],
     damage=[["gcloud compute firewall-rules update allow-lb-health --source-ranges 0.0.0.0/0"]],
     hints=["Two projects are involved: attachment, then subnet permission.", "Subnet users are granted per subnet.", "Health checks come from 130.211.0.0/22 and 35.191.0.0/16."], learn=["Shared VPC", "Health check ranges"])


def _vpcsc_check(w):
    p, a = w["perimeter"]["data-perimeter"], w["access-level"]["corp-vpn"]
    good = "proj-analytics" in p["resources"] and "storage.googleapis.com" in p["restricted-services"] and p["access-level"] == "corp-vpn" and a["ip-ranges"] == ["203.0.113.0/24"]
    return verdict(good, "gsutil cp from the office: ok; from an unknown network: 403 violates VPC Service Controls", "403 Request is prohibited by organization's policy (vpcServiceControls), or data can be copied from anywhere")


plab("gcp", "gcp-vpc-service-controls", "hard", "Analytics Locked Out by a Service Perimeter",
     ticket="SEC-301: the new perimeter blocks the analysts in the office (203.0.113.0/24), and the analytics project was never put inside it.",
     symptom="403 violates VPC Service Controls.", goal="Analysts on the corporate network work; data cannot leave the perimeter.",
     world={"perimeter": {"data-perimeter": {"resources": ["proj-lake"], "restricted-services": ["storage.googleapis.com", "bigquery.googleapis.com"], "access-level": "-"}}, "access-level": {"corp-vpn": {"ip-ranges": ["198.51.100.0/24"]}}},
     verbs=[("show", "gcloud access-context-manager perimeters describe", "perimeter"), ("set", "gcloud access-context-manager perimeters update", "perimeter", {"--resources": "resources", "--restricted-services": "restricted-services", "--access-levels": ("access-level", ["corp-vpn"])}),
            ("show", "gcloud access-context-manager levels describe", "access-level"), ("set", "gcloud access-context-manager levels update", "access-level", {"--ip-ranges": "ip-ranges"}),
            ("run", "gsutil cp", _vpcsc_check)],
     tasks=[("proj-analytics is inside the perimeter with proj-lake", ("perimeter/data-perimeter/resources", lambda v: {"proj-lake", "proj-analytics"} <= set(v))),
            ("The access level names the office range", ("access-level/corp-vpn/ip-ranges", ["203.0.113.0/24"])), ("The perimeter admits that level and the copy works", lambda w: _vpcsc_check(w)[0])],
     keep=("Storage and BigQuery stay restricted", ("perimeter/data-perimeter/restricted-services", lambda v: {"storage.googleapis.com", "bigquery.googleapis.com"} <= set(v))),
     fix=["gcloud access-context-manager perimeters update data-perimeter --resources proj-lake,proj-analytics --access-levels corp-vpn", "gcloud access-context-manager levels update corp-vpn --ip-ranges 203.0.113.0/24", "gsutil cp"],
     damage=[["gcloud access-context-manager perimeters update data-perimeter --restricted-services bigquery.googleapis.com"]],
     hints=["Describe the perimeter and the access level.", "Both the resources and the allowed source matter.", "Do not remove restricted services."], learn=["Service perimeters", "Access levels"])


def _ic_check(w):
    a, r = w["attachment"]["dc1-vlan-100"], w["router"]["cr-dc1"]
    good = a["admin-enabled"] and r["peer-asn"] == 65010 and "10.40.0.0/16" in r["advertised-ranges"]
    return verdict(good, "BGP Established; db-prod-01 10.20.30.43 reachable; on-prem learns 10.40.0.0/16", "BGP Active/Idle, or on-prem has no route to 10.40.0.0/16")


plab("gcp", "gcp-interconnect-bgp", "hard", "Interconnect Is Up but BGP Will Not Establish",
     ticket="INC-6131: after DC1 replaced its edge router (ASN 65010) the Interconnect attachment carries no routes.",
     symptom="On-premises cannot reach the cloud subnets.", goal="BGP is established and the cloud range is advertised to DC1.",
     world={"attachment": {"dc1-vlan-100": {"admin-enabled": False, "state": "ACTIVE", "vlan": 100}}, "router": {"cr-dc1": {"asn": 16550, "peer-asn": 65001, "advertised-ranges": []}}},
     verbs=[("show", "gcloud compute interconnects attachments describe", "attachment"), ("set", "gcloud compute interconnects attachments dedicated update", "attachment", {"--admin-enabled": "admin-enabled"}),
            ("show", "gcloud compute routers describe", "router"), ("set", "gcloud compute routers update-bgp-peer", "router", {"--peer-asn": "peer-asn"}),
            ("set", "gcloud compute routers update", "router", {"--set-advertisement-ranges": "advertised-ranges", "--asn": "asn"}),
            ("run", "gcloud compute routers get-status", _ic_check)],
     tasks=[("The attachment is administratively enabled", ("attachment/dc1-vlan-100/admin-enabled", True)), ("The peer ASN matches DC1's new router", ("router/cr-dc1/peer-asn", 65010)),
            ("The cloud range is advertised and the session is up", lambda w: _ic_check(w)[0])],
     keep=("The VLAN and Google ASN are unchanged", [("attachment/dc1-vlan-100/vlan", 100), ("router/cr-dc1/asn", 16550)]),
     fix=["gcloud compute interconnects attachments dedicated update dc1-vlan-100 --admin-enabled true", "gcloud compute routers update-bgp-peer cr-dc1 --peer-asn 65010",
          "gcloud compute routers update cr-dc1 --set-advertisement-ranges 10.40.0.0/16", "gcloud compute routers get-status"],
     damage=[["gcloud compute routers update cr-dc1 --asn 64512"]],
     hints=["`get-status` shows the session state.", "Check the attachment, the peer ASN and what is advertised.", "DC1 expects 10.40.0.0/16."], learn=["VLAN attachments", "BGP on Cloud Router"])


def _org_check(w):
    k, ip = w["org-policy"]["iam.disableServiceAccountKeyCreation"], w["org-policy"]["compute.vmExternalIpAccess"]
    good = k["enforced"] and ip["allowed"] == ["bastion-01"] and ip["enforced"]
    return verdict(good, "bastion-01 created with an external IP; other VMs and new keys are refused", "constraint check fails: keys can still be created, or the bastion is refused")


plab("gcp", "gcp-org-policy-constraints", "medium", "Organisation Guardrails Block the Bastion and Allow Keys",
     ticket="SEC-310: the bastion (bastion-01) must have the only external IP, and nobody should create service account keys.",
     symptom="Bastion creation is refused; a leaked key was created last week.", goal="The two organisation policies match the security standard.",
     world={"org-policy": {"compute.vmExternalIpAccess": {"enforced": True, "allowed": []}, "iam.disableServiceAccountKeyCreation": {"enforced": False, "allowed": []}}},
     verbs=[("list", "gcloud org-policies list", "org-policy"), ("set", "gcloud org-policies set-policy", "org-policy", {"--constraint": NAME, "--enforce": "enforced", "--allow-values": "allowed"}),
            ("run", "gcloud org-policies analyze", _org_check)],
     tasks=[("Key creation is disabled", ("org-policy/iam.disableServiceAccountKeyCreation/enforced", True)), ("Only bastion-01 may have an external IP", ("org-policy/compute.vmExternalIpAccess/allowed", ["bastion-01"])),
            ("The analysis passes", lambda w: _org_check(w)[0])],
     keep=("The external IP constraint stays enforced", ("org-policy/compute.vmExternalIpAccess/enforced", True)),
     fix=["gcloud org-policies set-policy --constraint iam.disableServiceAccountKeyCreation --enforce true", "gcloud org-policies set-policy --constraint compute.vmExternalIpAccess --allow-values bastion-01", "gcloud org-policies analyze"],
     damage=[["gcloud org-policies set-policy --constraint compute.vmExternalIpAccess --enforce false"]],
     hints=["List the policies.", "A list constraint takes allowed values; a boolean one is enforced or not.", "Keep both enforced."], learn=["Organisation policy constraints", "Exceptions"])


def _df_check(w):
    j, s = w["job"]["clicks-stream"], w["subscription"]["clicks-sub"]
    good = j["max-workers"] >= 8 and j["autoscaling"] and j["dead-letter"] and j["state"] == "Running"
    return verdict(good, "system lag 12 s; backlog draining", f"system lag 2 h 40 m; backlog {s['backlog']} messages; one element retried forever")


def _df_update(w, name, opts):
    j = w["job"]["clicks-stream"]
    for opt, field in (("--max-workers", "max-workers"), ("--enable-streaming-engine-autoscaling", "autoscaling"), ("--dead-letter-topic", "dead-letter")):
        if opt in opts:
            value = opts[opt]
            if field == "max-workers":
                if not str(value).isdigit():
                    return False, "--max-workers must be a number"
                j[field] = int(value)
            else:
                j[field] = str(value).lower() not in ("false", "no", "0")
    return True, "job update accepted (in place, state preserved)"


plab("gcp", "gcp-dataflow-backlog", "medium", "Streaming Pipeline Falls Hours Behind",
     ticket="INC-6140: the clickstream Dataflow job lags by hours; it is capped at 2 workers and a malformed record is retried forever.",
     symptom="System lag keeps rising.", goal="The job scales, parks bad records and keeps its state.",
     world={"job": {"clicks-stream": {"state": "Running", "max-workers": 2, "autoscaling": False, "dead-letter": False}}, "subscription": {"clicks-sub": {"backlog": 4200000}}},
     verbs=[("show", "gcloud dataflow jobs describe", "job"), ("show", "gcloud pubsub subscriptions describe", "subscription"),
            ("do", "gcloud dataflow jobs update", _df_update, {"--max-workers": "n", "--enable-streaming-engine-autoscaling": "b", "--dead-letter-topic": "t"}),
            ("set", "gcloud dataflow jobs cancel", "job", {"--state": ("state", ["Cancelled"])}),
            ("run", "gcloud dataflow metrics list", _df_check)],
     tasks=[("Autoscaling is on with room for at least 8 workers", [("job/clicks-stream/autoscaling", True), ("job/clicks-stream/max-workers", lambda v: v >= 8)]),
            ("Bad records go to a dead-letter topic", ("job/clicks-stream/dead-letter", True)), ("The lag falls", lambda w: _df_check(w)[0])],
     keep=("The job is updated in place and the backlog is not purged", [("job/clicks-stream/state", "Running"), ("subscription/clicks-sub/backlog", 4200000)]),
     fix=["gcloud dataflow jobs update clicks-stream --max-workers 10 --enable-streaming-engine-autoscaling true", "gcloud dataflow jobs update clicks-stream --dead-letter-topic clicks-dlq", "gcloud dataflow metrics list"],
     damage=[["gcloud dataflow jobs cancel clicks-stream --state Cancelled"]],
     hints=["Read the job and the subscription.", "Two limits: capacity, and a record that never succeeds.", "Update the running job; cancelling loses state."], learn=["Dataflow autoscaling", "Dead-letter handling"])
