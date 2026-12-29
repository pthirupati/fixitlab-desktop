"""Google Cloud: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "gcp-cloud-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-projects-iam-and-org-policies": Entry(
        explain="""Google Cloud resources form a tree: **organization**, **folders**, **projects**, then resources. A **project** is where APIs are enabled, quotas apply and billing is attached; it has a chosen ID that cannot change and a number assigned by Google.

#### IAM
An **allow policy** on a node binds **principals** (users, groups, service accounts, federated identities) to **roles**, which are sets of permissions. Policies are inherited downwards and add up; a lower level cannot remove an inherited grant. **Deny policies** can, and are evaluated first. Avoid the basic roles Owner, Editor and Viewer; use predefined or custom roles.

A **service account** is both an identity for workloads and a resource people can be allowed to **impersonate**. Attach it to the VM or service instead of downloading a key; keys are long-lived secrets. External systems such as CI or another cloud use **Workload Identity Federation** to exchange their own token for short-lived Google credentials.

#### Organization policies
An **organization policy** restricts how resources may be configured, whoever you are: for example no external IPs on VMs (`compute.vmExternalIpAccess`), no service account keys (`iam.disableServiceAccountKeyCreation`), or allowed resource locations. IAM answers who may act; organization policy answers what is permitted to exist.""",
        diagram="""organization example.com        org policy: no service account keys
  |-- folder prod               group sre: viewer
  |     |-- project shop-prod   group shop-ops: compute.instanceAdmin.v1
  |     |       VM -> attached service account -> storage.objectViewer on one bucket
  |-- folder nonprod
 CI (OIDC token) -> workload identity pool -> impersonate deploy service account""",
        example="""**A VM's script cannot read a bucket.** The identity making the call is the VM's service account, not the engineer who wrote the script.

Illustrative output (not captured from a live system):

```bash
$ gcloud compute instances describe report01 --zone=us-central1-a \\
    --format="value(serviceAccounts[0].email)"
reports@shop-prod.iam.gserviceaccount.com
$ gcloud storage ls gs://acme-shop-reports
ERROR: (gcloud.storage.ls) HTTPError 403: reports@shop-prod.iam.gserviceaccount.com does not have
storage.objects.list access to the Google Cloud Storage bucket.
```

Grant `roles/storage.objectViewer` to that account on that bucket only. Granting it on the project would expose every bucket, and giving the account Editor would expose far more. If the grant exists and it still fails, check the VM's **access scopes**, which on older setups limit what the attached account may do regardless of IAM.""",
        commands="""gcloud config get-value project                    # where commands will act
gcloud projects get-iam-policy shop-prod --flatten="bindings[].members" --filter="bindings.members:reports@" --format="value(bindings.role)"
gcloud projects get-ancestors shop-prod            # folders and org that pass policies down
gcloud org-policies describe compute.vmExternalIpAccess --project=shop-prod --effective
gcloud policy-troubleshoot iam //cloudresourcemanager.googleapis.com/projects/shop-prod --principal-email=user@example.com --permission=compute.instances.start
gcloud iam service-accounts keys list --iam-account=reports@shop-prod.iam.gserviceaccount.com --managed-by=user   # keys to remove""",
        failures=(
            ("Permission denied on resource, or caller does not have permission", "Policy Troubleshooter for the principal and the exact permission", "Grant a predefined role containing that permission on the narrowest resource"),
            ("SERVICE_DISABLED: the API has not been used in project before or it is disabled", "gcloud services list --enabled for the project", "Enable the named API in the project and retry after a few minutes"),
            ("Constraint constraints/compute.vmExternalIpAccess violated", "Effective organization policy on the project", "Create the VM without an external address and use IAP or Cloud NAT"),
            ("A removed role still works for a user", "Policies on folders and the organization, and group memberships", "Remove the inherited binding or the group membership that also grants it"),
        ),
        real="""A platform team creates folders, projects and org policies with Terraform (often the project factory module) from a reviewed pull request, with billing account and labels set at creation. Users come from Google Workspace or Cloud Identity, frequently synced from Entra ID or Okta, and access is given to groups. CI uses Workload Identity Federation, so there are no key files in the repository. Admin Activity audit logs are on by default and are sunk, with chosen Data Access logs, to a central logging project and the SIEM. IAM Recommender trims unused permissions. The classic incident is a leaked service account key with Editor, used to mine cryptocurrency.""",
        quiz=(
            ("Can a project policy remove a role granted at the folder?", "No, allow policies are additive", ("Yes, the closest level wins", "Yes, if the user is Owner", "Only for service accounts"), "Use a deny policy or change the parent."),
            ("What is safer than a downloaded service account key?", "An attached service account or federation", ("A shared key in a wiki", "An owner account", "A key stored in the image"), "Both give short-lived credentials."),
            ("What does an organization policy control?", "Which configurations are allowed", ("Which user has which role", "The bill's currency", "DNS resolution"), "It restricts resources regardless of who acts."),
        ),
    ),
    _P + "02-vpc-subnets-and-firewall-rules": Entry(
        explain="""A Google Cloud **VPC network** is **global**: one network spans regions, and each **subnet** is **regional**, covering all zones in its region. Use **custom mode** so you choose the ranges; auto mode creates a subnet in every region. A subnet range can be expanded later but not shrunk.

#### Firewall
Rules belong to the network and are enforced at each VM, not at a subnet boundary. They are stateful. Each has a direction, a priority from 0 to 65535 (lower wins), an action, sources or destinations, and **targets** chosen by network tag or service account. Two implied rules sit at the lowest priority: deny all ingress and allow all egress. Service account targets are safer than tags, because anyone who can edit an instance can add a tag. **Firewall policies** can also apply rules at organization and folder level.

#### Reaching things without public addresses
- **Cloud NAT** gives private VMs outbound internet access.
- **Private Google Access** is a subnet setting that lets them reach Google APIs.
- **IAP TCP forwarding** gives SSH and RDP from the source range `35.235.240.0/20`.

Connect networks with **VPC peering** (not transitive), or use **Shared VPC**, where a host project owns the network and service projects attach their workloads.""",
        diagram="""VPC prod (global)
  subnet web  us-central1 10.10.1.0/24      subnet db  us-central1 10.10.2.0/24
     VM sa=web  <- allow tcp:8080 from load balancer ranges
     VM sa=web  --> allow tcp:5432 --> VM sa=db
  SSH: you -> IAP (35.235.240.0/20) -> tcp:22          private VM -> Cloud NAT -> internet""",
        example="""**Health checks fail after hardening.** Someone removed the broad allow rule. Google's load balancer health checkers come from `35.191.0.0/16` and `130.211.0.0/22`, and the implied deny now stops them.

Illustrative output (not captured from a live system):

```bash
$ gcloud compute firewall-rules list --filter="network:prod AND direction=INGRESS" \\
    --format="table(name,priority,sourceRanges.list(),targetServiceAccounts.list())"
NAME           PRIORITY  SOURCE_RANGES       TARGET_SERVICE_ACCOUNTS
allow-iap-ssh  1000      ['35.235.240.0/20']
allow-db       1000      ['10.10.1.0/24']    db@acme.iam.gserviceaccount.com
$ gcloud compute firewall-rules create allow-hc --network=prod --allow=tcp:8080 \\
    --source-ranges=35.191.0.0/16,130.211.0.0/22 --target-service-accounts=web@acme.iam.gserviceaccount.com
```

The new rule admits only health checks and proxies, on one port, to web servers. Connectivity Tests can confirm the path before anyone waits for the next probe.""",
        commands="""gcloud compute networks subnets list --network=prod   # region, range, purpose
gcloud compute firewall-rules list --filter="network:prod" --sort-by=priority
gcloud compute instances network-interfaces get-effective-firewalls web01 --zone=us-central1-a   # includes hierarchical policies
gcloud compute routes list --filter="network:prod"    # default internet route and custom routes
gcloud network-management connectivity-tests create t1 --source-instance=projects/acme/zones/us-central1-a/instances/web01 --destination-ip-address=10.10.2.5 --destination-port=5432 --protocol=TCP
gcloud compute firewall-rules update allow-db --enable-logging   # see which rule matches""",
        machine="gcp-private-google-access",
        run=("gcloud compute instances list",),
        failures=(
            ("SSH to a VM times out after removing its external IP", "Ingress rule for the IAP range and the user's tunnel role", "Allow tcp:22 from 35.235.240.0/20 and grant IAP-secured Tunnel User"),
            ("Load balancer backends stay unhealthy", "Firewall rules for the health check source ranges", "Allow the health check ranges to the backend port on the backend targets"),
            ("Private VM cannot download packages", "Whether a Cloud NAT covers its subnet and region", "Create a Cloud Router and Cloud NAT for that subnet"),
            ("A deny rule seems to be ignored", "Priorities of all matching rules and hierarchical policies", "Give the deny a lower priority number than the allow it must override"),
        ),
        real="""A network team owns a Shared VPC host project; application teams get subnets with IAM permission to use them and request rules through Terraform pull requests. Organization policy blocks external IPs, IAP with Entra or Google identities replaces bastions, and Cloud NAT handles egress with logging. Hybrid links are HA VPN or Interconnect with Cloud Router exchanging routes by BGP, so overlapping ranges with on-premises are caught in the address plan. VPC Flow Logs and Firewall Rules Logging feed troubleshooting and the SIEM. Typical incidents are a `0.0.0.0/0` rule added during debugging, and a NAT port exhaustion under a chatty batch job.""",
        quiz=(
            ("What is the scope of a VPC network and a subnet in Google Cloud?", "Network global, subnet regional", ("Network regional, subnet zonal", "Both zonal", "Network zonal, subnet global"), "One VPC spans regions."),
            ("With no rules added, what happens to inbound connections?", "They are denied", ("They are allowed", "Only SSH is allowed", "Only ICMP is allowed"), "The implied ingress rule denies."),
            ("Why target firewall rules by service account instead of tag?", "Changing a tag needs far less privilege than assigning an identity", ("Tags do not work with TCP", "Service accounts are faster", "Tags are deleted nightly"), "It is harder to bypass."),
        ),
    ),
    _P + "03-compute-engine-and-instance-groups": Entry(
        explain="""**Compute Engine** VMs are made of a machine type, a boot disk from an image, network interfaces and a service account. **Persistent Disk** and **Hyperdisk** volumes are network storage that outlives the VM; **Local SSD** is physically attached and temporary.

#### Managed instance groups
A **managed instance group** (MIG) keeps identical VMs built from an **instance template**, which is immutable: to change anything you create a new template. A MIG gives four things:
1. **Autoscaling** on CPU, load balancer use, a monitoring metric or a schedule.
2. **Autohealing**: an application health check recreates unresponsive VMs, after an initial delay that must cover start-up.
3. **Rolling updates** controlled by `maxSurge` and `maxUnavailable`, with canary by running two templates.
4. **Regional** placement across zones (a zonal group lives in one).

VMs in a MIG are disposable. Anything local is lost on recreation unless the group is configured as stateful, so keep state in a database, bucket or separate disk.

**Spot VMs** are cheap and can be preempted with about 30 seconds' notice. Use **OS Login** to tie SSH access to IAM rather than keys in metadata.""",
        diagram="""instance template v2 (image, type, service account, startup script)
          |
regional MIG  --- zone a: web-x1   zone b: web-y2   zone c: web-z3
   ^   ^                 ^
   |   +-- autohealing: HTTP check /healthz -> recreate
   +------ autoscaler: target CPU 60%, min 3, max 12
 load balancer backend service --> MIG""",
        example="""**A rolling update that protects capacity.** Six VMs serve traffic at about 60 percent CPU. Losing two would push the rest near 90 percent, so set `maxUnavailable=0` and `maxSurge=3` (for a regional group, fixed surge values are at least the number of zones). New VMs must pass the health check before old ones are deleted.

Illustrative output (not captured from a live system):

```bash
$ gcloud compute instance-groups managed list-instances web-mig --region=us-central1 \\
    --format="table(instance.basename(),instanceStatus,currentAction,version.instanceTemplate.basename())"
INSTANCE  INSTANCE_STATUS  CURRENT_ACTION  INSTANCE_TEMPLATE
web-a1    RUNNING          NONE            web-v1
web-b7    RUNNING          VERIFYING       web-v2
```

`VERIFYING` that never ends means the new template does not pass the check. Read the serial port output of `web-b7`; the old VMs are still serving, so roll back by starting an update to `web-v1`.""",
        commands="""gcloud compute instances describe web01 --zone=us-central1-a --format="value(status,machineType.basename(),scheduling.provisioningModel)"
gcloud compute instances get-serial-port-output web01 --zone=us-central1-a   # boot and startup script messages
gcloud compute instance-groups managed describe web-mig --region=us-central1   # autohealing, update policy, status
gcloud compute instance-groups managed list-errors web-mig --region=us-central1   # why VMs could not be created
gcloud compute instance-groups managed rolling-action start-update web-mig --region=us-central1 --version=template=web-v2 --max-surge=3 --max-unavailable=0
sudo journalctl -u google-startup-scripts.service   # inside the VM""",
        machine="gcp-disks-and-snapshots",
        run=("gcloud compute instances list",),
        failures=(
            ("ZONE_RESOURCE_POOL_EXHAUSTED when creating a VM", "Operation error for the zone and machine type", "Use another zone or machine type, or spread a regional group across zones"),
            ("Autohealing recreates VMs in an endless loop", "Health check path and initial delay against real start time", "Set the initial delay longer than the application needs to start"),
            ("Startup script did not install the service", "Serial port output or the startup script journal", "Correct the script and roll out a new instance template"),
            ("Quota 'CPUS' exceeded in region", "Quota page or gcloud compute regions describe", "Request a quota increase for that region before raising the group maximum"),
        ),
        real="""Images are built by Packer or an image pipeline with Ansible, published to an image family, and referenced by Terraform, which creates a new template and triggers the MIG rollout. CI watches error rate during the rollout and reverts the template on failure. The Ops Agent sends memory, disk and logs to Cloud Monitoring and Logging; VM Manager handles patching for long-lived machines. Scheduled snapshots cover stateful disks. Committed use discounts cover the steady base, Spot covers batch. At scale, teams get caught by drift from hand-edited VMs that autohealing later erases, and by quota limits discovered during a traffic peak.""",
        quiz=(
            ("How do you change the machine type of a MIG?", "Create a new instance template and roll it out", ("Edit the existing template", "SSH to each VM", "Resize the health check"), "Templates are immutable."),
            ("What does autohealing use to decide a VM is bad?", "An application health check", ("The billing report", "The disk label", "The number of SSH logins"), "It recreates VMs that fail the check."),
            ("Which keeps full capacity during a rolling update?", "maxUnavailable 0 with a surge", ("maxSurge 0", "Deleting all VMs first", "Turning off health checks"), "New VMs are added before old ones leave."),
        ),
    ),
    _P + "04-cloud-storage-and-iam-conditions": Entry(
        explain="""**Cloud Storage** keeps objects in globally named **buckets**, located in a region, dual-region or multi-region. Objects are immutable: an upload replaces the whole object and gives it a new **generation**.

#### Classes and lifecycle
**Standard**, **Nearline**, **Coldline** and **Archive** trade storage price against retrieval price, with minimum storage durations of 30, 90 and 365 days for the last three. All are readable immediately. **Lifecycle rules** change class or delete by age or version count; **Autoclass** does it from access patterns.

#### Access
Use **uniform bucket-level access** so only IAM applies and legacy object ACLs are off. **Public access prevention** blocks anonymous grants. An **IAM condition** adds a CEL expression to a binding, for example access only until a date, or only to objects whose name starts with a prefix. Conditions on buckets require uniform access. A caveat: listing is a permission on the bucket, so a condition on object names does not filter a list; use managed folders or a separate bucket when tenants must not see each other's names.

#### Protection
**Versioning** keeps replaced generations, **soft delete** retains deleted objects for a period (7 days by default), and a **retention policy** forbids early deletion; locking it cannot be undone. Data is encrypted at rest by default, optionally with your own Cloud KMS key.""",
        diagram="""principal -> IAM on org / folder / project / bucket  (+ condition: CEL)
          -> public access prevention
          -> bucket acme-data (uniform access, versioning, soft delete, KMS key)
                 exports/2026/...   Standard -30d-> Nearline -90d-> Coldline -365d-> delete""",
        example="""**A contractor needs to read only `exports/` until the end of March.** A project-wide viewer role would expose everything forever. Bind `storage.objectViewer` on the bucket with a condition.

Illustrative output (not captured from a live system):

```bash
$ gcloud storage buckets add-iam-policy-binding gs://acme-data \\
    --member=user:contractor@example.com --role=roles/storage.objectViewer \\
    --condition='title=exports-q1,expression=request.time < timestamp("2027-04-01T00:00:00Z") && resource.name.startsWith("projects/_/buckets/acme-data/objects/exports/")'
$ gcloud storage cat gs://acme-data/exports/orders.csv | head -1
order_id,amount
$ gcloud storage cat gs://acme-data/hr/salaries.csv
ERROR: ... HTTPError 403: contractor@example.com does not have storage.objects.get access ...
```

The contractor must use exact object paths, since `ls` needs list permission on the bucket, which this conditional binding does not give. If listing is required, a dedicated bucket is the clean answer.""",
        commands="""gcloud storage buckets describe gs://acme-data --format="yaml(location,default_storage_class,uniform_bucket_level_access,public_access_prevention,versioning_enabled,soft_delete_policy,lifecycle_config)"
gcloud storage buckets get-iam-policy gs://acme-data      # look for allUsers, allAuthenticatedUsers and conditions
gcloud storage ls -a gs://acme-data/exports/              # all generations
gcloud storage cp gs://acme-data/exports/orders.csv#1766000000000000 ./orders.csv   # an older generation
gcloud storage ls --soft-deleted gs://acme-data/**        # deleted objects still recoverable
gcloud storage buckets update gs://acme-data --lifecycle-file=lifecycle.json""",
        failures=(
            ("403: does not have storage.objects.get access", "Effective bindings on the bucket and whether a condition expression matches", "Grant the object role to the exact principal or correct the condition's prefix"),
            ("Cannot add a condition because uniform bucket-level access is disabled", "Bucket access setting", "Enable uniform bucket-level access after replacing needed object ACLs with IAM"),
            ("An object was overwritten by a bad job", "List all generations of the object", "Copy the earlier generation back over the live name"),
            ("Cannot delete objects because of the retention policy", "Retention period on the bucket and the object's age", "Wait until the retention period expires, since a locked policy cannot be reduced"),
        ),
        real="""Buckets come from a Terraform module that sets uniform access, public access prevention, versioning, lifecycle and labels, with org policies enforcing the first two. Public websites sit behind a load balancer with Cloud CDN. Data Access audit logs are enabled for sensitive buckets and exported to the SIEM, and Sensitive Data Protection scans for personal data. BigQuery, Dataflow, backups and CI artifacts all read from Cloud Storage, so service accounts are the real consumers: each gets one role on one bucket. Signed URLs hand a single object to an outside party for a short time. Cost surprises come from retrieval and early deletion fees on cold classes and from unbounded old versions.""",
        quiz=(
            ("What must be enabled to use IAM conditions on a bucket?", "Uniform bucket-level access", ("Versioning", "Autoclass", "Public access"), "Conditions are not supported with object ACLs."),
            ("Are Coldline objects readable immediately?", "Yes, but retrieval and early deletion cost more", ("No, they need hours to restore", "Only by the project owner", "Only after moving to another bucket"), "All classes offer immediate access."),
            ("Why might a prefix condition not stop listing other names?", "Listing is evaluated on the bucket, not per object", ("CEL ignores prefixes", "Lists bypass IAM", "Names are always public"), "Use separate buckets or managed folders."),
        ),
    ),
    _P + "05-cloud-sql-ha-and-pitr": Entry(
        explain="""**Cloud SQL** is managed MySQL, PostgreSQL and SQL Server. Google runs the host, storage, patching and backups; you own schema, queries, flags, users and sizing.

#### High availability
A **regional** (HA) instance has a primary in one zone and a standby in another, with every write replicated synchronously to disks in both before it is acknowledged. The standby serves no traffic. On failure it takes over and keeps the **same IP address**; existing connections drop and clients reconnect. **Read replicas** are asynchronous, serve reads, can be in other regions and can be promoted for disaster recovery.

#### Backups and point-in-time recovery
Automated daily **backups** plus continuous transaction logs (binary logs for MySQL, write-ahead logs for PostgreSQL) allow **PITR** to any moment within the log retention. PITR creates a **new instance** by cloning; the source is untouched. HA does not help against a bad statement, because the standby receives it too.

#### Connecting
Prefer **private IP**. The **Cloud SQL Auth Proxy** or language connectors authorise with IAM and encrypt without managing certificates; IAM database authentication removes passwords for some engines. Turn on deletion protection, and pick a maintenance window.""",
        diagram="""app -> Cloud SQL Auth Proxy (IAM, TLS) -> instance IP -> primary (zone a)
                                                           | synchronous disk replication
                                                        standby (zone b): takes over, same IP
 primary ==async==> read replica (reads / cross-region DR)
 daily backup + transaction logs -> clone at timestamp -> NEW instance""",
        example="""**A release corrupted the `orders` table at 09:30 UTC.** Clone the instance to 09:29, verify, then copy the good rows back so that legitimate writes after 09:30 are not lost.

Illustrative output (not captured from a live system):

```bash
$ gcloud sql instances clone sql-prod sql-recover --point-in-time '2026-12-29T09:29:00Z'
$ gcloud sql instances list --format="table(name,databaseVersion,settings.availabilityType,state)"
NAME         DATABASE_VERSION  AVAILABILITY_TYPE  STATE
sql-prod     POSTGRES_15       REGIONAL           RUNNABLE
sql-recover  POSTGRES_15       REGIONAL           RUNNABLE
```

The clone has its own connection name and IP, so nothing uses it by accident. Export the affected table from the clone and load it into a staging schema in production, then repair with a reviewed SQL script. Delete the clone afterwards; it bills like any instance.""",
        commands="""gcloud sql instances describe sql-prod --format="yaml(state,settings.availabilityType,settings.backupConfiguration,settings.deletionProtectionEnabled,settings.maintenanceWindow)"
gcloud sql backups list --instance=sql-prod            # status and time of each backup
gcloud sql operations list --instance=sql-prod --limit=10   # failovers, restarts, maintenance
gcloud sql instances patch sql-prod --availability-type=REGIONAL   # enables HA; expect a restart
gcloud sql instances failover sql-prod                  # rehearse in a window
cloud-sql-proxy --private-ip acme:us-central1:sql-prod   # local listener for a client""",
        machine="gcp-guardrails",
        run=("gcloud sql instances list",),
        failures=(
            ("Point-in-time clone is rejected for the requested timestamp", "Backup configuration and the oldest and newest recoverable times", "Choose a time inside the log retention window and enable PITR for the future"),
            ("Application times out connecting to a private IP instance", "VPC peering for private services access and client network", "Run the client in a network connected to the instance's VPC"),
            ("FATAL: remaining connection slots are reserved", "Connection count against max_connections and pool settings", "Use a connection pooler and limit pool size per application instance"),
            ("Instance stops accepting writes because storage is full", "Storage usage metric and whether automatic increase is enabled", "Enable automatic storage increase and remove the cause of log or table growth"),
        ),
        real="""Terraform creates instances with regional availability, PITR, deletion protection, private IP and CMEK where required; organization policy forbids public IPs. Secrets live in Secret Manager. Query Insights shows slow statements, and Cloud Monitoring alerts on CPU, memory, disk, replica lag and failed backups. Schema migrations run from CI with a backup taken first. Restore drills are scheduled quarterly with measured time, because recovery of a large instance can take far longer than teams assume. Cross-region replicas cover regional disaster and need a documented promotion runbook, including how applications learn the new address.""",
        quiz=(
            ("Does HA protect against an accidental DELETE?", "No, the standby receives the same change", ("Yes, the standby lags one hour", "Yes, automatically", "Only on MySQL"), "Use point-in-time recovery."),
            ("What does a point-in-time recovery create?", "A new instance", ("A rewound primary", "A read replica only", "A new project"), "Recovery is done by cloning."),
            ("What happens to the IP address on HA failover?", "It stays the same", ("A new public IP is issued", "It becomes a DNS name only", "Clients must be redeployed"), "Clients only need to reconnect."),
        ),
    ),
    _P + "06-load-balancing-and-cloud-cdn": Entry(
        explain="""Google Cloud load balancers are software-defined services, chosen by protocol, by external or internal clients and by global or regional scope. **Application** load balancers handle HTTP(S); **Network** load balancers handle TCP and UDP, either proxying or passing packets through.

#### The chain of a global external Application Load Balancer
A **forwarding rule** holds the anycast IP and port, a **target proxy** terminates TLS with certificates, a **URL map** routes by host and path, a **backend service** defines protocol, timeout, balancing mode and health check, and **backends** are instance groups or **network endpoint groups** (containers, serverless services). A backend bucket serves Cloud Storage. Users connect to the nearest Google edge and travel Google's network to a healthy region.

#### Cloud CDN
CDN caches responses at the edge. Cache modes include `CACHE_ALL_STATIC`, `USE_ORIGIN_HEADERS` and `FORCE_CACHE_ALL`; the last must never cover personalised content. The **cache key** (URL, query string, selected headers) decides hit rate. Version file names rather than relying on invalidation.

**Cloud Armor** attaches WAF and rate limiting policies. The default backend service timeout is 30 seconds, which surprises long requests and WebSockets.""",
        diagram="""user -> anycast IP (forwarding rule) -> HTTPS proxy (certificate) -> URL map
                  edge: Cloud Armor, Cloud CDN cache            |-- /static/* -> backend bucket
                                                                |-- /api/*    -> backend service
                              health check ---> NEG / MIG in us-central1 and europe-west1""",
        example="""**502 errors on report downloads only.** Request logs name the reason. Reports take about 45 seconds to generate and the backend service timeout is still 30.

Illustrative output (not captured from a live system):

```bash
$ gcloud logging read 'resource.type="http_load_balancer" AND httpRequest.status=502' \\
    --limit=2 --format="value(httpRequest.requestUrl,jsonPayload.statusDetails)"
https://app.example.com/api/report  backend_timeout
https://app.example.com/api/report  backend_timeout
$ gcloud compute backend-services update api-bs --global --timeout=90s
```

Raising the timeout stops the errors, but 45-second synchronous requests are fragile; the better design creates the report asynchronously and returns a link. If `statusDetails` had said `failed_to_connect_to_backend`, the place to look would be firewall rules for the health check and proxy ranges, or a process not listening on the port.""",
        commands="""gcloud compute backend-services get-health api-bs --global        # HEALTHY or UNHEALTHY per endpoint
gcloud compute url-maps describe web-map                           # host and path rules
gcloud compute ssl-certificates list                               # managed certificate status
curl -sI https://app.example.com/static/app.9f2c.js                # Age header shows a cache hit
gcloud compute url-maps invalidate-cdn-cache web-map --path "/index.html"
gcloud logging read 'resource.type="http_load_balancer" AND jsonPayload.cacheDecision:*' --limit=5""",
        failures=(
            ("502 with statusDetails backend_timeout", "Response time of the request against the backend service timeout", "Raise the backend service timeout or make the slow work asynchronous"),
            ("502 with statusDetails failed_to_connect_to_backend", "Firewall rules and the port the application listens on", "Allow the Google health check and proxy ranges to the serving port"),
            ("Managed certificate stays in PROVISIONING or FAILED_NOT_VISIBLE", "Public DNS answer for every domain on the certificate", "Point the domain's records at the load balancer address and wait"),
            ("Users see another user's page from the cache", "Cache mode and response headers of dynamic URLs", "Mark private responses no-store and stop forcing caching on dynamic paths"),
        ),
        real="""Terraform defines the whole chain, with certificates managed by Google, a Cloud Armor policy started in preview mode, and access logs sampled to Cloud Logging. DNS is in Cloud DNS or the corporate provider. On GKE, the Gateway API or Ingress creates these objects from manifests, so application teams own routes while the platform owns policy. CI invalidates only HTML, because assets carry content hashes. Alerts watch 5xx ratio, latency percentiles and cache hit ratio, and these feed the service's SLO. A certificate or DNS change is rehearsed, since an error there is total rather than partial.""",
        quiz=(
            ("Which component routes /api to a different backend?", "URL map", ("Forwarding rule", "Health check", "SSL certificate"), "It matches host and path."),
            ("Which cache mode is dangerous for logged-in pages?", "FORCE_CACHE_ALL", ("USE_ORIGIN_HEADERS", "CACHE_ALL_STATIC", "No CDN"), "It caches regardless of origin headers."),
            ("What is the default backend service timeout?", "30 seconds", ("5 seconds", "10 minutes", "No limit"), "Long requests need it raised."),
        ),
    ),
    _P + "07-cloud-monitoring-and-slos": Entry(
        explain="""**Cloud Monitoring** collects metrics from services, the **Ops Agent** on VMs (memory, disk, application logs) and custom or Prometheus metrics. **Cloud Logging** holds logs, routed by **sinks**. Queries use PromQL or the console builder; alerting policies send to notification channels. **Uptime checks** probe from outside.

#### SLOs
An **SLI** is a measured ratio of good events to all events, such as requests answered without error in under 300 ms. An **SLO** is the target over a window, such as 99.9 percent over 30 days. The remainder is the **error budget**: 0.1 percent of 30 days is about 43 minutes of full outage, or one bad request in a thousand.

#### Alerting on burn rate
**Burn rate** is how fast the budget is being spent; 1 means it lasts exactly the window. A fast alert (for example rate 14.4 over one hour, 2 percent of a 30-day budget) pages; a slow one (rate 1 to 3 over days) opens a ticket. Pairing a long window with a short one stops alerts that linger after recovery. This pages on user pain instead of on CPU spikes.

Choose SLOs from what users need, not from what the system achieves today, and agree what happens when the budget is gone.""",
        diagram="""load balancer logs/metrics -> SLI = good / total -> SLO 99.9% / 30d -> error budget
                                                        |
                          burn rate fast (1h & 5m) -> page on call
                          burn rate slow (3d & 6h) -> ticket
 VM: Ops Agent -> Monitoring + Logging -> dashboards, alert policies -> channels""",
        example="""**Is the incident worth paging for?** The API serves 2,000,000 requests a day, SLO 99.9 percent over 30 days. The budget is 0.1 percent of 60,000,000, or 60,000 failed requests. A bad release causes 2 percent errors.

Burn rate = 0.02 / 0.001 = 20. At that rate the whole month's budget is gone in 30 / 20 = 1.5 days. Page now and roll back. A steady 0.15 percent error rate is burn rate 1.5: a ticket, not a 3 a.m. call.

Illustrative output (not captured from a live system):

```bash
$ gcloud logging read 'resource.type="http_load_balancer" AND httpRequest.status>=500' \\
    --freshness=1h --limit=3 --format="value(timestamp,httpRequest.status)"
2026-12-29T10:14:22Z  502
2026-12-29T10:14:21Z  502
2026-12-29T10:14:19Z  503
```

Logs explain which requests failed; the metric-based SLI says how much budget they cost.""",
        commands="""gcloud monitoring policies list --format="table(displayName,enabled)"
gcloud monitoring uptime list-configs
gcloud beta monitoring channels list                         # where alerts are delivered
gcloud logging sinks list                                    # where logs are exported
gcloud logging metrics list                                  # log-based metrics
sudo systemctl status "google-cloud-ops-agent*"              # on a VM: agent running
sudo journalctl -u google-cloud-ops-agent-opentelemetry-collector --since -15m""",
        failures=(
            ("No memory or disk metrics for a VM", "Ops Agent status and the service account's metric writer role", "Install the Ops Agent and grant the VM's account the monitoring and logging writer roles"),
            ("Alerts fire constantly for brief spikes", "Alert window and duration against the raw metric", "Replace threshold alerts with multi-window burn rate alerts on the SLO"),
            ("SLO shows 100 percent during an outage", "Whether failed requests reach the service that is measured", "Measure the SLI at the load balancer or with external probes"),
            ("Logs for a project are missing in the central bucket", "Sink filter and the sink writer identity's permission", "Grant the sink's writer identity access to the destination and fix the filter"),
        ),
        real="""SRE teams define SLOs with product owners and keep them in Terraform with the alert policies. Pages go to PagerDuty with a runbook link; the error budget is reviewed weekly and, when exhausted, slows feature releases in favour of reliability work. Deployment pipelines check burn rate during a canary and roll back automatically. Organisations with Kubernetes use Managed Service for Prometheus and Grafana; security logs are sunk to BigQuery or a SIEM. Costs are dominated by log volume, so exclusion filters drop health check noise. Postmortems record how much budget an incident consumed, which turns reliability into a number management understands.""",
        quiz=(
            ("About how much full downtime does 99.9 percent over 30 days allow?", "43 minutes", ("4 minutes", "7 hours", "3 days"), "0.1 percent of 43,200 minutes."),
            ("Errors at 1 percent against a 99.9 percent SLO give what burn rate?", "10", ("1", "0.1", "100"), "1 percent divided by the 0.1 percent allowance."),
            ("Why page on burn rate instead of CPU?", "It reflects harm to users and urgency", ("CPU cannot be measured", "It needs no metrics", "It never fires"), "High CPU may hurt nobody."),
        ),
    ),
    _P + "08-cloud-functions-and-pub-sub": Entry(
        explain="""**Cloud Run functions** (formerly Cloud Functions) run a function in response to HTTP or an event; the second generation is built on Cloud Run, and events arrive through **Eventarc**. **Pub/Sub** is the messaging service that decouples producers from consumers.

#### Pub/Sub model
Publishers send to a **topic**; each **subscription** gets its own copy of every message. Subscribers **pull**, or Pub/Sub **pushes** to an HTTPS endpoint. A message must be **acknowledged** before its deadline (10 seconds by default, at most 600) or it is redelivered. Delivery is at least once by default; ordering needs ordering keys, and exactly-once is available only for pull subscriptions with conditions.

A **dead-letter topic** receives messages after a set number of attempts, and **retry policy** backoff stops hot loops. The Pub/Sub service agent needs permission to publish to the dead-letter topic and to acknowledge on the source subscription. Unacknowledged messages are retained for a limited period, 7 days by default.

#### Functions design
Instances scale with load, so cap **max instances** to protect databases, make handlers idempotent, and give each function its own service account. Retries for event functions are a setting: without it, a failed event is lost.""",
        diagram="""producer -> topic orders
                |-- subscription billing  (push, OIDC) -> function bill    -> Cloud SQL
                |-- subscription shipping (pull)       -> worker
                        |  after N delivery attempts
                        v
                  topic orders-dead -> subscription -> inspect, fix, republish""",
        example="""**The oldest unacked message age keeps climbing.** One malformed message makes the handler raise, and it is redelivered forever while others queue behind a small instance limit.

Illustrative output (not captured from a live system):

```bash
$ gcloud pubsub subscriptions describe billing \\
    --format="value(ackDeadlineSeconds,deadLetterPolicy.deadLetterTopic,retryPolicy.minimumBackoff)"
10
$ gcloud functions logs read bill --gen2 --region=us-central1 --limit=2
... KeyError: 'customer_id'
... KeyError: 'customer_id'
```

Empty fields mean no dead-letter topic and immediate retries. Add one with 5 attempts and exponential backoff, grant the service agent its two roles, and raise the ack deadline above the slowest normal processing time. Then fix the handler to reject invalid input explicitly and replay the dead-lettered message.""",
        commands="""gcloud pubsub topics list-subscriptions orders
gcloud pubsub subscriptions describe billing            # ack deadline, push endpoint, dead letter, retry policy
gcloud pubsub subscriptions pull orders-dead-sub --limit=5   # inspect without --auto-ack
gcloud pubsub topics publish orders --message='{"order_id":"t-1","customer_id":"c-1"}'
gcloud functions describe bill --gen2 --region=us-central1 --format="yaml(serviceConfig,eventTrigger)"
gcloud functions logs read bill --gen2 --region=us-central1 --limit=50
gcloud functions deploy bill --gen2 --region=us-central1 --runtime=python312 --trigger-topic=orders --entry-point=handle --source=. --max-instances=20 --retry""",
        failures=(
            ("The same message is processed repeatedly", "Handler duration against the acknowledgement deadline", "Extend the ack deadline and acknowledge only after successful idempotent processing"),
            ("One bad message is retried for days", "Subscription dead letter and retry policy", "Add a dead-letter topic with backoff and grant the Pub/Sub service agent its roles"),
            ("Push deliveries fail with 401 or 403", "Push authentication service account and the invoker role on the service", "Grant the push identity permission to invoke the target service"),
            ("Messages published before the subscription existed are missing", "Subscription creation time", "Create subscriptions before publishing, since new ones do not receive earlier messages by default"),
        ),
        real="""Topics, subscriptions, functions and their service accounts are Terraform; CI deploys code. Schemas on topics stop producers from breaking consumers. Monitoring alerts on oldest unacked message age, backlog size, dead-letter count, function error rate and instance count near the maximum. Pub/Sub also carries Cloud Storage notifications, log sinks to a SIEM and billing budget alerts, so it appears in many pipelines. Tracing follows a request across publisher and consumers. The frequent production problems are a missing idempotency key, unlimited scaling against a small database and a dead-letter topic with no subscription, where messages are effectively discarded.""",
        quiz=(
            ("Two subscriptions on one topic receive what?", "Each gets every message", ("They split messages between them", "Only the first gets messages", "Messages alternate by size"), "Subscribers within one subscription share; subscriptions do not."),
            ("Why is a message redelivered?", "It was not acknowledged before the deadline", ("The topic was renamed", "The publisher is offline", "It was too small"), "At-least-once delivery retries."),
            ("What protects a database from a sudden burst of events?", "A maximum instance limit", ("A larger topic", "A shorter ack deadline", "Removing retries"), "Excess messages wait in the subscription."),
        ),
    ),
    _P + "09-gke-cluster-administration": Entry(
        explain="""**Google Kubernetes Engine** runs the control plane; you choose a mode. In **Autopilot**, Google manages nodes and you pay for pod resource requests under enforced security defaults. In **Standard**, you manage **node pools**.

#### Availability and versions
A **zonal** cluster has one control plane zone; a **regional** cluster replicates it across zones and spreads nodes. **Release channels** (Rapid, Regular, Stable, Extended) decide how quickly versions arrive, and upgrades are automatic within **maintenance windows**, which **exclusions** can postpone for a limited time. Nodes upgrade by **surge** or **blue-green**, and PodDisruptionBudgets are respected for a limited time only.

#### Security and networking
**VPC-native** clusters give pods addresses from subnet secondary ranges, so size those early. Private nodes have no external addresses; authorised networks restrict the API endpoint. IAM grants access to the cluster and Kubernetes RBAC controls objects inside it. **Workload Identity Federation for GKE** lets a Kubernetes service account act with Google permissions, so pods need neither keys nor the node's service account. Give nodes a minimal service account.

Scaling works at two levels: the horizontal pod autoscaler adds pods, and the cluster autoscaler adds nodes when pods cannot be scheduled, both driven by requests.""",
        diagram="""kubectl --gke-gcloud-auth-plugin--> control plane (regional, 3 zones)
                                        |
      node pool general (zone a, b, c)      node pool gpu / spot
        pods: IPs from secondary range
        KSA -> Workload Identity -> IAM permission -> bucket / Cloud SQL
 Gateway or Ingress -> Cloud Load Balancing -> pods (NEG)""",
        example="""**Pods are Pending although the autoscaler is enabled.**

Illustrative output (not captured from a live system):

```bash
$ kubectl describe pod worker-55d -n jobs | tail -3
  Warning  FailedScheduling   0/6 nodes are available: 6 Insufficient cpu.
  Normal   NotTriggerScaleUp  pod didn't trigger scale-up: 1 max node group size reached
$ gcloud container node-pools describe general --cluster=prod --region=us-central1 \\
    --format="value(autoscaling.enabled,autoscaling.maxNodeCount)"
True    2
```

In a regional cluster `maxNodeCount` is per zone, so the pool tops out at 6 nodes in three zones, which matches. Raise the maximum, or lower CPU requests if real usage is far below them. Had the message said the pod was larger than any node could hold, no amount of scaling would help: it needs a pool with a bigger machine type.""",
        commands="""gcloud container clusters get-credentials prod --region=us-central1
gcloud container clusters describe prod --region=us-central1 --format="value(currentMasterVersion,releaseChannel.channel,status)"
gcloud container get-server-config --region=us-central1     # versions available per channel
gcloud container operations list --region=us-central1 --limit=10   # upgrades and repairs in progress
kubectl get nodes -o wide
kubectl get events -A --field-selector type=Warning --sort-by=.lastTimestamp
kubectl get pdb -A
kubectl top pods -A --sort-by=cpu                           # compare with requests""",
        failures=(
            ("kubectl reports gke-gcloud-auth-plugin not found", "Installed gcloud components on the client", "Install the gke-gcloud-auth-plugin component and fetch credentials again"),
            ("Pod gets 403 calling a Google API", "Kubernetes service account annotation and the IAM binding", "Bind the permission to the workload identity of that service account"),
            ("Pods stay Pending with max node group size reached", "Node pool autoscaling limits per zone", "Raise the node pool maximum or reduce oversized resource requests"),
            ("New nodes cannot be added because pod addresses are exhausted", "Usage of the pod secondary range", "Add an additional pod range or create pools with fewer pods per node"),
        ),
        real="""Terraform creates clusters with a release channel, maintenance windows, private nodes and Workload Identity; Argo CD, Flux or Config Sync applies manifests from Git. Artifact Registry stores scanned images and Binary Authorization can require signed ones. Managed Prometheus and Cloud Logging watch workloads, with SLO alerts on the services, not only the nodes. Upgrade readiness means reviewing deprecation insights and testing on a cluster in a faster channel first. Cost work is mostly right-sizing requests, since both Autopilot billing and node counts follow them. Incidents tend to come from missing requests, single-replica services and IP ranges chosen too small.""",
        quiz=(
            ("What does Workload Identity Federation for GKE avoid?", "Service account keys in pods", ("Resource requests", "Node pools", "Network policies"), "Pods get short-lived credentials."),
            ("What triggers the cluster autoscaler to add a node?", "Pods that cannot be scheduled for lack of requested resources", ("High network traffic alone", "A new image tag", "Any pod restart"), "It works from requests, not usage."),
            ("Which cluster type keeps the control plane available if a zone fails?", "Regional", ("Zonal", "Any single-node pool", "A cluster without a channel"), "Its control plane is replicated."),
        ),
    ),
    _P + "10-finops-and-reliability-engineering": Entry(
        explain="""FinOps and reliability engineering are one discipline seen from two sides: both ask what a level of service is worth and then measure it.

#### Cost
Costs roll up to a **billing account** by project and SKU. **Labels** attribute them to teams; the **billing export to BigQuery** gives queryable line items. **Budgets** send alerts; they do not stop spending by themselves. Savings come from removing idle resources (Recommender finds idle VMs and disks), right-sizing, scheduling non-production, Spot VMs for interruptible work, **sustained use discounts** that apply automatically to some VMs, and **committed use discounts** for a stable base. **Quotas** cap accidents.

#### Reliability
Set **SLOs** and use the **error budget** to choose between features and hardening. Design away single points of failure (zones, then regions where the objective demands it), deploy progressively with automatic rollback, shed load and set timeouts, rehearse restores and failovers, and write **blameless postmortems**. Track **toil**, repetitive manual work, and automate it.

Each extra nine costs much more than the previous one. Choose it deliberately, per service, and state what you accept when you choose less.""",
        diagram="""usage -> billing export (BigQuery) -> cost by label/team -> unit cost -> actions
users -> SLI -> SLO -> error budget  --budget left--> ship features
                                     --budget gone--> fix reliability, slow releases""",
        example="""**Should the reporting service go multi-region?** Its SLO is 99.5 percent, about 3.6 hours a month. Zonal failures are already covered by a regional MIG and HA database. A second region roughly doubles database and compute cost for events that are rare and tolerable here. Decide no, document it, and keep tested cross-region backups instead.

**Where did the money go?**

Illustrative output (not captured from a live system):

```bash
$ bq query --use_legacy_sql=false --format=pretty \\
  'SELECT service.description AS service, ROUND(SUM(cost),0) AS cost
   FROM `acme-billing.export.gcp_billing_export_v1_ABC123`
   WHERE invoice.month = "202612" GROUP BY service ORDER BY cost DESC LIMIT 3'
+----------------+--------+
|    service     |  cost  |
+----------------+--------+
| Compute Engine | 9120.0 |
| Cloud Logging  | 2740.0 |
| Cloud SQL      | 1980.0 |
+----------------+--------+
```

Logging second is a surprise: a service logs full request bodies at debug level. Fix the log level and add an exclusion filter; this also reduces exposure of personal data. Note that `cost` excludes credits, which are in a separate field.""",
        commands="""gcloud billing projects describe acme-shop                  # which billing account pays
gcloud billing budgets list --billing-account=XXXXXX-XXXXXX-XXXXXX
gcloud recommender recommendations list --recommender=google.compute.instance.IdleResourceRecommender --location=us-central1-a
gcloud compute disks list --filter="-users:*"                # unattached disks
gcloud compute addresses list --filter="status=RESERVED"     # static addresses not in use
gcloud compute commitments list""",
        failures=(
            ("Budget alert sent but spending continued", "Budget configuration for any automated action", "Attach a Pub/Sub notification with automation or rely on quotas, since budgets only alert"),
            ("Most cost cannot be attributed to a team", "Billing export grouped by labels and project", "Require labels and separate projects per team through infrastructure code"),
            ("Commitment discount is wasted", "Commitment utilisation reports", "Commit only to the stable baseline measured after right-sizing"),
            ("The same outage happens again", "Postmortem action items and their status", "Track postmortem actions with owners and due dates until closed"),
        ),
        real="""A monthly review puts finance, platform and service owners over one dashboard built from the billing export: cost per team, cost per order, idle spend and commitment coverage beside SLO attainment. Terraform applies labels, CI estimates cost on changes, and policies restrict expensive machine types in sandboxes. Reliability practice shows in the same pipeline: canary, rollback, game days, and on-call rotations with a sustainable page load. Cost cutting that removes redundancy goes through change review, because it changes the SLO the business was promised. Anomaly alerts catch a runaway job or a leaked credential days before the invoice does.""",
        quiz=(
            ("What does a Google Cloud budget do by default?", "Sends alerts at thresholds", ("Shuts down projects", "Deletes idle VMs", "Caps each API call"), "Stopping spend needs automation or quotas."),
            ("What should happen when the error budget is exhausted?", "Prioritise reliability over new releases", ("Raise the SLO", "Delete monitoring", "Ship faster"), "The budget is the agreed trade-off."),
            ("Which workload suits Spot VMs?", "Restartable batch processing", ("The primary database", "A single login server", "The only NAT instance"), "Spot VMs can be preempted at short notice."),
        ),
    ),
}
