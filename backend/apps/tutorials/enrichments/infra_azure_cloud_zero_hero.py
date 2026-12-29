"""Azure cloud: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "azure-cloud-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-subscriptions-rbac-and-policies": Entry(
        explain="""Azure arranges everything in four levels: **management groups**, **subscriptions**, **resource groups** and **resources**. A subscription is the unit of billing and of many quotas. A resource group is a lifecycle container: resources that are created and deleted together. Every management request goes to **Azure Resource Manager**, which checks identity, access and policy before passing it to a resource provider.

Identity lives in **Microsoft Entra ID** (formerly Azure AD). An Entra role such as Global Administrator manages the directory; an **Azure RBAC** role manages Azure resources. They are separate systems.

#### Three controls that answer different questions
- **RBAC**: who may act. A role assignment binds a principal to a role at a scope and is inherited downwards. Grants add up. `Owner` can grant access, `Contributor` cannot, `Reader` only views.
- **Azure Policy**: what may exist. Effects include `audit`, `deny`, `modify` and `deployIfNotExists`. It applies even to an Owner.
- **Resource locks**: `CanNotDelete` or `ReadOnly` guard against accidents on the management plane.

Management and data are different planes. Contributor on a storage account does not by itself grant Entra-based reading of blobs; that needs a role such as `Storage Blob Data Reader`.

Prefer assigning roles to groups, use **managed identities** for workloads so there is no secret to leak, and make privileged roles just-in-time with Privileged Identity Management.""",
        diagram="""Entra tenant
  management group  root
     |-- platform          policy: deny public IPs   (inherited by everything below)
     |-- landing zones
            |-- subscription app-prod        group app-ops: Reader
                   |-- resource group rg-web  group web-team: Contributor, lock
                          |-- VM, disk, NSG
 request -> Resource Manager: authenticate -> RBAC -> Policy -> lock -> provider""",
        example="""**A deployment fails for someone who is Owner.** RBAC allowed the request, then a policy refused it.

Illustrative output (not captured from a live system):

```bash
$ az storage account create -g rg-web -n stacmeweb4821 -l westus --sku Standard_LRS
(RequestDisallowedByPolicy) Resource 'stacmeweb4821' was disallowed by policy.
Code: RequestDisallowedByPolicy
$ az policy assignment list --scope /subscriptions/$SUB --query "[].displayName" -o tsv
Allowed locations
Require a tag on resources
```

The organisation allows only European regions. Deploy to `westeurope`, or request a time-limited **exemption** with a reason; do not delete the assignment.

**Designing access.** A developer team needs to run its app but not change the network. Give the team's Entra group Contributor on the app resource group only, Reader on the network group, and eligible (not permanent) Owner for one lead through PIM.""",
        commands="""az account show --query '[name,id,tenantId]' -o tsv      # which subscription you are about to change
az role assignment list --assignee user@example.com --all -o table   # every scope the principal holds
az role definition list --name Contributor --query '[0].permissions[0].notActions'   # what it cannot do
az policy assignment list --scope /subscriptions/$SUB -o table
az policy state list --resource-group rg-web --filter "complianceState eq 'NonCompliant'"
az lock list -o table                                    # locks that will refuse deletes
az provider register --namespace Microsoft.ContainerService   # once per subscription when a provider is missing""",
        failures=(
            ("AuthorizationFailed: does not have authorization to perform action over scope", "Active subscription and role assignments for the principal at that scope", "Assign a suitable role at the narrowest scope and sign in again to refresh the token"),
            ("RequestDisallowedByPolicy", "The policy assignment named in the error details", "Change the deployment to comply or request a time-limited policy exemption"),
            ("ScopeLocked: the scope cannot be deleted or written", "az lock list on the resource and its parents", "Remove the lock deliberately under change control and restore it afterwards"),
            ("MissingSubscriptionRegistration for a resource provider", "az provider show for that namespace", "Register the resource provider in the subscription"),
        ),
        real="""A cloud platform team owns the management group tree and policies as code (Bicep or Terraform), reviewed in pull requests. HR feeds Entra ID, groups drive role assignments, and leavers lose access in one step; privileged roles need PIM activation with approval. Pipelines authenticate with workload identity federation, so no client secret sits in GitHub or Azure DevOps. The Activity Log of each subscription streams to Log Analytics and Microsoft Sentinel, with alerts on role assignment and policy changes. Defender for Cloud scores posture. At scale the trouble is hundreds of direct user assignments nobody can explain, and deny policies rolled out without an audit phase that break running pipelines.""",
        quiz=(
            ("Who can be blocked by a deny policy?", "Anyone, including a subscription Owner", ("Only Readers", "Only service principals", "Only users without MFA"), "Policy evaluates the request, not the person."),
            ("What can Owner do that Contributor cannot?", "Grant roles to others", ("Create virtual machines", "Delete resource groups", "Read the activity log"), "Contributor excludes authorization changes."),
            ("Why might a Contributor still be unable to read blobs with Entra sign-in?", "Blob data needs a data-plane role", ("Blobs ignore RBAC", "Contributor is read only", "Locks block reads"), "Assign Storage Blob Data Reader."),
        ),
    ),
    _P + "02-virtual-networks-and-nsgs": Entry(
        explain="""A **virtual network** (VNet) is a private address space in one region, divided into subnets that can span availability zones. Azure reserves five addresses per subnet. Traffic inside a VNet is routed automatically; **user-defined routes** override the system routes, for example to force traffic through a firewall.

#### Network security groups
An NSG is a stateful list of rules attached to a subnet, a network interface or both. Each rule has a priority from 100 to 4096; the lowest number that matches wins and processing stops. Default rules at 65000 and above allow traffic within the virtual network and from the Azure load balancer, allow outbound internet, and deny other inbound traffic. Inbound traffic must pass the subnet NSG then the NIC NSG; outbound goes the other way. **Service tags** (`Internet`, `AzureLoadBalancer`, `Storage`) and **application security groups** avoid hand-kept address lists.

#### Connecting things
**Peering** joins VNets over the Microsoft backbone but is not transitive: spokes reach each other only through a hub appliance with routes. **Private endpoints** give a platform service an address in your subnet, and need a private DNS zone so its name resolves to that address. For outbound internet, attach a **NAT gateway** or use a firewall; do not rely on implicit default outbound access, which Microsoft is retiring for new networks.""",
        diagram="""on-premises --VPN / ExpressRoute--> hub VNet: gateway, Azure Firewall, DNS
                                        |  peering            |  peering
                                 spoke A (app)           spoke B (data)
                                 subnet web  [NSG]       subnet pe  private endpoint -> Azure SQL
                                 subnet app  [NSG]       private DNS zone -> 10.2.1.4
 inbound check: subnet NSG -> NIC NSG       outbound: NIC NSG -> subnet NSG""",
        example="""**The app cannot reach the API although port 8080 is allowed on the subnet NSG.** A second NSG sits on the network interface, left over from an old build. Ask Azure for the effective result instead of reading rules one group at a time.

Illustrative output (not captured from a live system):

```bash
$ az network watcher test-ip-flow -g rg-app --vm api01 --direction Inbound \\
    --protocol TCP --local 10.1.2.4:8080 --remote 10.1.1.4:51000
{
  "access": "Deny",
  "ruleName": "defaultSecurityRules/DenyAllInBound"
}
```

The deciding rule names the default deny, so no allow rule matched in one of the groups. `az network nic list-effective-nsg` shows both lists. The fix is to allow 8080 from the web subnet in the NIC group, or remove that group and govern the subnet only, which is easier to reason about. Then use `show-next-hop` to confirm routing is not the second problem.""",
        commands="""az network vnet subnet list -g rg-app --vnet-name vnet-app -o table   # prefixes, attached NSG and route table
az network nsg rule list -g rg-app --nsg-name nsg-app --include-default -o table   # priority order
az network nic list-effective-nsg -g rg-app -n api01-nic      # combined rules (VM must be running)
az network nic show-effective-route-table -g rg-app -n api01-nic -o table   # next hop per prefix
az network watcher show-next-hop -g rg-app --vm api01 --source-ip 10.1.2.4 --dest-ip 10.2.1.4
az network vnet peering list -g rg-app --vnet-name vnet-app -o table   # peeringState should be Connected""",
        failures=(
            ("Traffic allowed on the subnet NSG is still blocked", "test-ip-flow and the effective NSG on the network interface", "Allow the traffic in both NSGs or remove the redundant one on the interface"),
            ("Peering shows Initiated and no traffic flows", "Peering state from both virtual networks", "Create the matching peering from the other virtual network"),
            ("Private endpoint exists but the name resolves to a public address", "nslookup from a VM in the VNet and the private DNS zone links", "Link the correct private DNS zone to the VNet and add the endpoint record"),
            ("Spoke A cannot reach spoke B through the hub", "Effective routes on a spoke interface", "Add user-defined routes through the hub firewall and allow forwarded traffic on the peerings"),
        ),
        real="""The network team owns address plans, the hub, firewall rules and DNS; application teams receive a spoke with a fixed range and add NSG rules through pull requests. Terraform or Bicep creates it all, Azure Policy denies public IPs and subnets without an NSG, and VNet flow logs with Traffic Analytics show what actually talks. Administrators connect through Azure Bastion or just-in-time VM access, not an open port 22 or 3389. On-premises DNS forwards Azure private zones to a resolver in the hub, which is where hybrid name resolution most often breaks. Overlapping ranges with an acquired company or the office are expensive to fix later.""",
        quiz=(
            ("Two inbound rules match: priority 200 Deny and priority 300 Allow. Result?", "Denied", ("Allowed", "Allowed only from the VNet", "The NSG is invalid"), "The lower number is processed first."),
            ("Is VNet peering transitive?", "No", ("Yes, always", "Only within one subscription", "Only for TCP"), "Use a hub appliance and routes."),
            ("What does a private endpoint need so that clients use it by name?", "Private DNS resolving the service name to its address", ("A public IP", "A NAT gateway", "A second NSG"), "Otherwise clients resolve the public address."),
        ),
    ),
    _P + "03-vms-disks-and-availability-sets": Entry(
        explain="""An Azure **virtual machine** is several resources: the VM (size and configuration), one or more **managed disks**, a **network interface**, and optionally a public IP. Deleting the VM does not necessarily delete the others.

#### Disks
The **OS disk** and **data disks** are durable managed disks (Standard HDD, Standard SSD, Premium SSD, Premium SSD v2, Ultra). Each has IOPS and throughput limits, and the VM size has its own cap; whichever is lower wins. Many sizes also have a **temporary disk** on the host: fast, and lost on deallocation or redeployment. **Incremental snapshots** store only changes.

#### Surviving failure
- An **availability set** spreads VMs across up to three **fault domains** (separate racks and power) and several **update domains** (rebooted one group at a time during platform maintenance) inside one datacentre.
- **Availability zones** are physically separate locations in a region and protect against a datacentre failure.
- A **Virtual Machine Scale Set** manages many identical VMs, with autoscaling.

A set or zone does nothing for a single VM's uptime: you need two or more and a load balancer. Availability set membership is chosen at creation.

Stopping inside the guest leaves the VM allocated and billed; **deallocate** releases compute. Disks keep billing either way.""",
        diagram="""availability set web-as                        zones (alternative)
  fault domain 0: web01  (update domain 0)       zone 1: web01
  fault domain 1: web02  (update domain 1)       zone 2: web02
        \\________ Standard Load Balancer ________/
 web01 = size Standard_D4s_v5 + OS disk + data disk (LUN 0) + NIC + temporary disk""",
        example="""**A database VM is slow although the data disk is Premium.** The disk can do more than the VM size allows. Compare both limits with the measured rate: if the VM's uncached IOPS cap is reached, a bigger disk changes nothing; choose a larger size or one with a higher storage cap.

**The VM will not boot after an `/etc/fstab` edit.** SSH is unavailable, but you still have the platform tools.

Illustrative output (not captured from a live system):

```bash
$ az vm get-instance-view -g rg-db -n db01 --query "instanceView.statuses[].displayStatus" -o tsv
Provisioning succeeded
VM running
$ az vm boot-diagnostics get-boot-log -g rg-db -n db01 | tail -3
[ TIME ] Timed out waiting for device /dev/sdc1.
[DEPEND] Dependency failed for /data.
You are in emergency mode.
```

Azure reports the VM running, yet the guest stopped. Use the serial console to correct the line, mounting by UUID with `nofail`, since device letters such as `/dev/sdc` can change between boots. Snapshot the OS disk before any repair.""",
        commands="""az vm list -d -o table                        # -d adds PowerState and addresses
az vm list-skus -l westeurope --size Standard_D4s --all -o table   # zones and restrictions for a size
az vm list-usage -l westeurope -o table        # vCPU quota per family
az vm boot-diagnostics get-boot-log -g rg-db -n db01
az vm run-command invoke -g rg-db -n db01 --command-id RunShellScript --scripts "lsblk -f; df -h"
az disk show -g rg-db -n db01-data --query '[diskSizeGb,sku.name,diskIopsReadWrite,diskMBpsReadWrite]'
az snapshot create -g rg-db -n db01-os-pre --source db01_OsDisk --incremental true""",
        failures=(
            ("AllocationFailed or ZonalAllocationFailed when starting a VM", "The size and zone named in the error", "Choose another size or zone, or redeploy the VM so it can be placed elsewhere"),
            ("Operation could not be completed as it results in exceeding approved quota", "az vm list-usage for the family and region", "Request a vCPU quota increase for that family before deploying"),
            ("Files vanished from the temporary disk after maintenance", "Which mount or drive the files were written to", "Store anything that must persist on a managed data disk"),
            ("Linux VM stops in emergency mode after adding a disk", "Boot diagnostics log and the fstab entry", "Mount by UUID with nofail after repairing fstab from the serial console"),
        ),
        real="""VMs come from a hardened image in an Azure Compute Gallery, built by Packer or Image Builder, deployed with Terraform or Bicep and configured by Ansible or DSC. Azure Update Manager patches in maintenance windows that respect update domains or zones. Azure Backup protects the disks with a policy, and Azure Monitor Agent sends guest metrics and logs to Log Analytics. Linux logins can use Entra ID; Windows servers join a domain. Cost reviews find deallocation schedules missing for test machines, orphaned disks and public IPs left after deletions. Before a risky change, the runbook takes a snapshot and states how to swap the OS disk back.""",
        quiz=(
            ("What does an availability set protect against?", "Rack failures and planned host updates within a datacentre", ("Loss of a whole region", "A bad application release", "Deletion of the resource group"), "Use zones or another region for larger failures."),
            ("Which state stops compute charges?", "Stopped (deallocated)", ("Stopped inside the guest", "Restarting", "Running with no load"), "Disks are still billed."),
            ("A Premium disk underperforms. What else limits it?", "The VM size's disk IOPS and throughput cap", ("The NSG", "The resource group region name", "The update domain count"), "The lower of the two limits applies."),
        ),
    ),
    _P + "04-storage-accounts-and-blob-lifecycle": Entry(
        explain="""A **storage account** is a globally named namespace offering Blob, Files, Queue and Table services. Blobs live in **containers**. The account sets redundancy, network access and many security defaults.

#### Redundancy
**LRS** keeps three copies in one datacentre, **ZRS** spreads them over zones, **GRS** and **GZRS** add asynchronous copies in a paired region, and the `RA-` variants allow reading the secondary. None of these protects against deletion or bad writes: the change is replicated.

#### Access
Three ways in: **account keys** (full control of the account), **shared access signatures** (scoped, expiring tokens) and **Entra ID with RBAC data roles**. Prefer Entra and managed identities, use a user delegation SAS when a link is needed, and disable shared key access where applications allow. Turn off anonymous blob access, require TLS, and restrict networks with a private endpoint or firewall.

#### Tiers and lifecycle
**Hot**, **Cool**, **Cold** and **Archive** trade storage price against access price and latency. Cool, Cold and Archive have minimum retention periods (30, 90 and 180 days) with early deletion charges. Archive is offline: rehydration takes hours. A **lifecycle management policy** tiers or deletes blobs by age or last access, and runs periodically, so changes are not immediate. **Soft delete**, **versioning** and **immutability policies** protect data.""",
        diagram="""app (managed identity) --TLS, private endpoint--> storage account
                                                     |-- container logs
                                                     |     blob (Hot) -30d-> Cool -90d-> Archive -400d-> delete
                                                     |-- soft delete + versions (recover)
 LRS: 3 copies, one datacentre   ZRS: across zones   GRS: + paired region (async)""",
        example="""**A lifecycle rule for application logs.** 200 GB arrive each day, are queried for two weeks, and must be kept for a year. Move to Cool at 30 days, Archive at 90, delete at 365. Do not move at 1 day: early queries would pay cool-tier access charges.

Illustrative output (not captured from a live system):

```bash
$ az storage blob list --account-name stacmelogs -c logs --auth-mode login -o table
(AuthorizationPermissionMismatch) This request is not authorized to perform this operation using this permission.
$ az role assignment create --assignee user@example.com --role "Storage Blob Data Reader" \\
    --scope $(az storage account show -n stacmelogs --query id -o tsv)
```

The user was Owner of the subscription, yet `--auth-mode login` checks data-plane roles. Assignments can take several minutes to apply. Blobs already in Archive must be rehydrated with `az storage blob set-tier` to Hot or Cool before anyone can read them.""",
        commands="""az storage account show -n stacmelogs --query '[sku.name,allowBlobPublicAccess,minimumTlsVersion,allowSharedKeyAccess,networkRuleSet.defaultAction]'
az storage account management-policy show --account-name stacmelogs -g rg-data   # lifecycle rules
az storage account blob-service-properties show -n stacmelogs -g rg-data   # soft delete and versioning
az storage blob list --account-name stacmelogs -c logs --include d --auth-mode login -o table   # soft-deleted blobs
az storage blob undelete --account-name stacmelogs -c logs -n app.log --auth-mode login
az storage blob show --account-name stacmelogs -c logs -n app.log --auth-mode login --query properties.blobTier""",
        failures=(
            ("AuthorizationPermissionMismatch when listing blobs with Entra sign-in", "Role assignments for data roles on the account or container", "Assign a Storage Blob Data role at the narrowest scope and wait for it to apply"),
            ("BlobArchived: this operation is not permitted on an archived blob", "The blob's access tier property", "Rehydrate the blob to Hot or Cool and read it after rehydration completes"),
            ("403 from an application after enabling the storage firewall", "Network rules and the path the client takes", "Add a private endpoint or a network rule for the application's subnet"),
            ("A container was deleted by mistake", "Container soft delete setting and the deleted container list", "Restore the container from soft delete within its retention period"),
        ),
        real="""Accounts are created from a Terraform or Bicep module with public access off, shared keys disabled where possible, soft delete and versioning on, and a lifecycle rule. Azure Policy denies accounts that break these rules. Diagnostic settings send blob read and write logs to Log Analytics, Defender for Storage flags suspicious access and malware, and keys that must exist are rotated and held in Key Vault. Analytics services, backups, VM diagnostics and Functions all depend on storage accounts, so a firewall change can break something far from its author. Cost reviews look at snapshot and version growth and at small objects in cool tiers.""",
        quiz=(
            ("Which redundancy survives the loss of a datacentre while staying in one region?", "ZRS", ("LRS", "Archive tier", "Soft delete"), "ZRS spreads copies across zones."),
            ("Why does GRS not protect against accidental deletion?", "The deletion is replicated to the secondary", ("GRS stores no copies", "Deletes bypass Azure", "The secondary is archived"), "Use soft delete, versioning or backup."),
            ("What is required to read an archived blob?", "Rehydrate it to an online tier first", ("Only an account key", "A public container", "A larger VM"), "Archive is offline storage."),
        ),
    ),
    _P + "05-azure-sql-and-backup-policies": Entry(
        explain="""**Azure SQL Database** is a managed SQL Server engine where you get a database, not a server OS. The "logical server" is a management and login boundary. **SQL Managed Instance** is closer to a full instance, and SQL Server on a VM is for when you need everything.

#### Capacity and availability
The **vCore** model selects cores and memory; the older **DTU** model bundles them. Tiers differ in architecture: **General Purpose** separates compute from remote storage, **Business Critical** keeps local SSD replicas for low latency and fast failover, and **Hyperscale** scales storage and read replicas independently. **Zone redundancy** places replicas across zones; **failover groups** replicate to another region and give listener names that follow the primary.

#### Backups
The service takes full, differential and log backups automatically. **Point-in-time restore** covers a short retention window, 7 days by default and configurable up to 35. **Long-term retention** keeps weekly, monthly or yearly copies for years. A restore always creates a new database. Deleting the logical server is far more destructive than deleting a database, so lock it.

#### Connecting
Access is controlled by firewall rules or private endpoints, then by authentication: Entra ID with a managed identity is preferred to SQL passwords. Cloud connections drop during failover and scaling, so applications need retry logic.""",
        diagram="""app (managed identity) -> private endpoint -> logical server -> database (primary)
                                                                 |  zone-redundant replicas
 failover group listener  ---------------------------------------+==async==> secondary region
 automated full + diff + log backups -> point-in-time restore -> NEW database
                                     -> long-term retention (weeks / months / years)""",
        example="""**Someone ran `DELETE` without a `WHERE` at 10:15.** Restore to 10:14 under a new name, then copy the lost rows back with a cross-database script or rename the databases during a short outage. Restoring over the live database is not an option.

Illustrative output (not captured from a live system):

```bash
$ az sql db restore -g rg-data -s sql-acme -n orders --dest-name orders-1014 \\
    --time "2026-12-29T10:14:00Z" --query '[name,status]' -o tsv
orders-1014    Online
$ az sql db str-policy show -g rg-data -s sql-acme -n orders --query retentionDays
7
```

Seven days is too short if a mistake is found at month end. Set short-term retention to 35 days and add a long-term policy such as 12 monthly and 7 yearly backups if audit requires it. Time the restore and record it: that number, not the backup schedule, is your real recovery time.""",
        commands="""az sql db show -g rg-data -s sql-acme -n orders --query '[status,sku.name,sku.capacity,zoneRedundant,earliestRestoreDate]'
az sql db str-policy set -g rg-data -s sql-acme -n orders --retention-days 35
az sql db ltr-policy set -g rg-data -s sql-acme -n orders --weekly-retention P4W --monthly-retention P12M
az sql server firewall-rule list -g rg-data -s sql-acme -o table   # any 0.0.0.0 rule opens access to Azure services
az sql db list-deleted -g rg-data -s sql-acme -o table       # restorable deleted databases
az sql failover-group show -g rg-data -s sql-acme -n fg-orders --query replicationRole""",
        failures=(
            ("Error 40615: Client with IP address is not allowed to access the server", "Server firewall rules and the client's real egress address", "Allow the client's network with a private endpoint or a narrow firewall rule"),
            ("Error 40613: Database is not currently available", "Resource health and whether a scale or failover is in progress", "Retry with backoff, because the condition is usually transient"),
            ("Error 10928: resource limit for the database has been reached", "Workers, sessions and CPU percentage metrics", "Tune the slow queries and then scale up the service objective"),
            ("Login failed for user with managed identity", "Whether the identity was created as a user inside the database", "Create a contained database user for the identity and grant it a role"),
        ),
        real="""Databases are provisioned by Terraform or Bicep with Entra-only authentication, private endpoints, auditing to Log Analytics and Defender for SQL. Schema changes ship through CI with migration tools and are reviewed. Alerts watch CPU, data space, deadlocks and failed connections; Query Store identifies regressions after a release. Backup retention is set with legal and business owners, and restore drills are scheduled because a policy nobody has tested proves nothing. Failover groups are exercised so connection strings use the listener name. Cost control means right-sizing vCores, elastic pools for many small databases and serverless for intermittent ones.""",
        quiz=(
            ("What does a point-in-time restore produce?", "A new database", ("The original database rewound", "A read-only snapshot file", "A new subscription"), "Copy data back or repoint the application."),
            ("Which feature keeps backups for years?", "Long-term retention", ("Zone redundancy", "Failover groups", "Query Store"), "Short-term retention is at most 35 days."),
            ("Why should applications retry connections?", "Failovers and scaling briefly drop connections", ("Passwords rotate every second", "SQL Database has no TCP", "Firewalls close at night"), "Transient faults are normal in managed services."),
        ),
    ),
    _P + "06-load-balancer-and-application-gateway": Entry(
        explain="""**Azure Load Balancer** works at layer 4: it distributes TCP and UDP flows by a hash of addresses and ports and does not look inside them. It can be public or internal. The Standard SKU is closed by default, so an NSG must allow the traffic (the Basic SKU has been retired).

**Application Gateway** works at layer 7: it terminates HTTP and TLS, routes by host name and path, rewrites headers, can re-encrypt to the backend and can run a **Web Application Firewall**. It needs its own dedicated subnet. **Front Door** is the global edge equivalent, and **Traffic Manager** steers by DNS.

#### The pieces
Both have a frontend address, rules, a backend pool and a **health probe**. Only backends passing the probe receive new traffic. Load balancer probes come from the platform address `168.63.129.16` (service tag `AzureLoadBalancer`), so an NSG or host firewall that blocks it makes every backend look dead. Application Gateway probes come from the gateway subnet and also judge the HTTP status and host name.

#### Design points
Deploy across zones. Choose Load Balancer for non-HTTP protocols or raw throughput, Application Gateway when you need URL routing, TLS offload or WAF. Outbound connections from backends use SNAT ports, which can run out; a NAT gateway is the usual fix.""",
        diagram="""clients
  |  https
Application Gateway (dedicated subnet, WAF, TLS)  -- /api/*  --> pool api (VMSS)
  |                                                -- /*      --> pool web
  |  probe GET /health with host header
Standard Load Balancer (internal, TCP 1433 etc.) --> pool db
  probe source 168.63.129.16  -> must be allowed by NSG""",
        example="""**Application Gateway returns 502 after moving to HTTPS backends.** Ask the gateway why it rejects them rather than guessing.

Illustrative output (not captured from a live system):

```bash
$ az network application-gateway show-backend-health -g rg-web -n agw \\
    --query "backendAddressPools[].backendHttpSettingsCollection[].servers[].[address,health,healthProbeLog]" -o tsv
10.1.2.4    Unhealthy    ... The Common Name of the backend certificate does not match ...
10.1.2.5    Unhealthy    ... The Common Name of the backend certificate does not match ...
```

The gateway connects by IP and sends no matching host name, while the certificate is for `app.example.com`. Set the host name in the backend settings (or pick it from the backend) so SNI and the probe match the certificate. If the certificate comes from a private CA, upload its root to the backend settings. Both backends failing identically points at configuration, not at the servers.""",
        commands="""az network lb probe list -g rg-web --lb-name lb-web -o table        # port, protocol, interval
az network lb address-pool list -g rg-web --lb-name lb-web -o table # members
az network application-gateway show-backend-health -g rg-web -n agw
az network application-gateway show -g rg-web -n agw --query '[operationalState,sku.name,zones]'
az monitor metrics list --resource $LB_ID --metric DipAvailability   # health probe status per backend
curl -vk --resolve app.example.com:443:10.1.2.4 https://app.example.com/health   # from inside, mimic the probe""",
        failures=(
            ("Load balancer shows all backends unhealthy", "NSG and host firewall rules for the probe source and port", "Allow the AzureLoadBalancer service tag to reach the probe port"),
            ("502 Bad Gateway from Application Gateway", "show-backend-health message for each server", "Correct the backend host name, certificate or probe path that the message names"),
            ("Application Gateway deployment fails on an NSG rule check", "NSG on the gateway subnet for inbound management ports", "Allow GatewayManager inbound on ports 65200 to 65535 on the gateway subnet"),
            ("Intermittent outbound connection failures from backends", "SNAT connection count metric", "Attach a NAT gateway to the subnet and reuse connections in the application"),
        ),
        real="""A typical estate has Front Door or Application Gateway with WAF at the edge and internal load balancers between tiers, all declared in Terraform or Bicep. Certificates live in Key Vault and the gateway reads them with a managed identity, so renewal does not need a deployment. WAF starts in detection mode, its logs are reviewed for false positives, then it moves to prevention. Access, WAF and probe logs go to Log Analytics with alerts on unhealthy host count and 5xx rate. Releases drain connections and roll through scale set instances. On AKS, an ingress controller or Application Gateway for Containers plays the layer 7 role.""",
        quiz=(
            ("Which service can route /api and /images to different pools?", "Application Gateway", ("Standard Load Balancer", "NAT gateway", "Network security group"), "Path routing needs layer 7."),
            ("What happens if an NSG blocks the AzureLoadBalancer tag?", "Probes fail and backends are marked down", ("Traffic is balanced randomly", "The frontend IP changes", "TLS is offloaded"), "Probes come from a platform address."),
            ("Why does Application Gateway need a host name setting with HTTPS backends?", "The certificate and probe must match the requested name", ("To allocate a public IP", "To choose a VM size", "To enable UDP"), "A mismatch marks backends unhealthy."),
        ),
    ),
    _P + "07-monitor-alerts-and-log-analytics": Entry(
        explain="""**Azure Monitor** is the umbrella for two kinds of data. **Metrics** are numeric time series collected automatically from resources, good for fast alerts. **Logs** are records in a **Log Analytics workspace**, queried with **KQL**.

#### How data arrives
- Platform metrics: automatic.
- **Activity Log**: subscription management events such as who deleted what.
- **Resource logs**: nothing is collected until a **diagnostic setting** sends them to a workspace, storage or Event Hubs.
- Guest OS data: the **Azure Monitor Agent** with a **data collection rule** (DCR). The older Log Analytics agent is retired.
- Applications: **Application Insights**, commonly through OpenTelemetry.

#### From data to a person
An **alert rule** has a scope, a signal, a condition and an evaluation frequency, and fires an **action group** (email, SMS, webhook, ITSM, automation). **Alert processing rules** suppress notifications during maintenance. Metric alerts are quick; log search alerts are flexible but depend on ingestion delay of a few minutes.

#### Design
Use few workspaces, control access with resource-context RBAC, and choose retention and table plans per data type, since ingestion volume drives cost. Detect silence too: a dead agent sends no errors, so alert on missing heartbeats.""",
        diagram="""resource --metrics--------------------------------> metric alert --+
resource --diagnostic setting--> Log Analytics --KQL--> log alert --+--> action group
VM --Azure Monitor Agent + DCR--^        ^                         |      email / pager / runbook
app --OpenTelemetry--> Application Insights                        v
subscription --Activity Log--> workspace          alert processing rule (maintenance)""",
        example="""**A VM died overnight and no alert fired.** The only rule watched CPU above 90 percent; a stopped machine reports no CPU. Add a log alert on heartbeats.

```kusto
Heartbeat
| summarize last = max(TimeGenerated) by Computer
| where last < ago(10m)
```

Illustrative output (not captured from a live system):

```bash
$ az monitor log-analytics query -w $WORKSPACE_ID --analytics-query \\
    "Heartbeat | summarize last=max(TimeGenerated) by Computer | where last < ago(10m)" -o table
Computer    Last                  TableName
----------  --------------------  -------------
db01        2026-12-29T02:14:07Z  PrimaryResult
```

Evaluate every 5 minutes over a window long enough to include the last heartbeat (for example 1 hour), and fire when the query returns rows, split by computer so each machine is its own alert. Pair it with an Activity Log alert on VM deallocation, which says who did it.""",
        commands="""az monitor diagnostic-settings list --resource $ID -o table      # empty means no resource logs are kept
az monitor metrics list-definitions --resource $ID -o table      # exact metric names
az monitor activity-log list -g rg-prod --offset 24h --query "[].[eventTimestamp,caller,operationName.value,status.value]" -o table
az monitor data-collection rule association list --resource $VM_ID -o table   # which DCRs apply to this VM
az monitor action-group list -o table
az monitor metrics alert list -g rg-prod -o table                # enabled rules and severities""",
        failures=(
            ("A resource's logs are not in the workspace", "Diagnostic settings on that resource", "Create a diagnostic setting that sends the needed categories to the workspace"),
            ("No Heartbeat or performance data from a VM", "Agent extension state and data collection rule association", "Install Azure Monitor Agent with a managed identity and associate a collection rule"),
            ("Alert fired but nobody received it", "Action group receivers and any alert processing rule that suppresses", "Fix the action group and test it from the portal test function"),
            ("Workspace cost jumps in one week", "Usage table grouped by DataType", "Filter noisy events in the collection rule and lower the plan or retention of that table"),
        ),
        real="""Azure Policy with `deployIfNotExists` attaches diagnostic settings and agents to every new resource, so coverage does not depend on memory. Alert rules and action groups are Bicep or Terraform in the same repository as the service. Pages go to PagerDuty or ServiceNow with severity mapping; warnings go to chat. Microsoft Sentinel sits on the security workspace and correlates sign-in logs from Entra ID with resource activity. Teams often export to Grafana and keep Prometheus for AKS through Azure Monitor managed service for Prometheus. The recurring problems are alert noise, expensive debug logs and a workspace nobody can query because everything was dumped into it.""",
        quiz=(
            ("Where do resource logs go before a diagnostic setting is created?", "They are not collected", ("Into the Activity Log", "Into every workspace", "Into the VM disk"), "Diagnostic settings route them."),
            ("Which language queries Log Analytics?", "KQL", ("T-SQL only", "PromQL only", "XPath"), "Kusto Query Language."),
            ("How do you detect a VM that silently stopped reporting?", "Alert when its last heartbeat is too old", ("Alert on high CPU", "Count successful logins", "Watch disk tier"), "Absence of data is the signal."),
        ),
    ),
    _P + "08-functions-and-event-grid": Entry(
        explain="""**Azure Functions** runs code in response to a **trigger** (HTTP, timer, queue, blob, Service Bus, Event Grid). **Bindings** connect inputs and outputs without hand-written client code. A **function app** is the unit of deployment, configuration and scale.

#### Hosting plans
**Consumption** and **Flex Consumption** scale to zero and bill per use; **Premium** keeps warm instances and supports virtual network integration; a **Dedicated** App Service plan uses capacity you already pay for. On the classic Consumption plan a run is limited to 5 minutes by default and 10 at most, and HTTP responses must be returned within about 230 seconds on any plan. Long work belongs in a queue or Durable Functions.

#### Event Grid
Event Grid routes **events** (something happened) from a topic to subscriptions with filters. Delivery is **at least once** and order is not guaranteed. Failed deliveries are retried with backoff, by default for up to 24 hours or 30 attempts; a **dead-letter** destination keeps what could not be delivered. A webhook endpoint must first pass a validation handshake, which the Functions Event Grid trigger handles. Use **Service Bus** for commands that need ordering or transactions, and **Event Hubs** for high volume streams.

Handlers must be idempotent. Every function app also depends on a storage account (`AzureWebJobsStorage`); break access to it and triggers stop.""",
        diagram="""blob created -> Event Grid system topic -> subscription (filter: suffix .csv)
                                              |  retry with backoff, then dead-letter blob
                                              v
                                   Function (Event Grid trigger)
                                     | managed identity
                                     v
                       Service Bus queue -> Function (worker) -> Azure SQL
                       host state: AzureWebJobsStorage""",
        example="""**Invoices are sometimes imported twice.** The handler took 90 seconds; Event Grid treats a slow endpoint as failed and redelivers. Two changes: acknowledge fast by writing the event to a Service Bus queue, and make the worker idempotent by inserting the event's blob URL and ETag into a table with a unique constraint before processing.

Illustrative output (not captured from a live system):

```bash
$ az eventgrid event-subscription show --name csv-import --source-resource-id $STORAGE_ID \\
    --query '[provisioningState,retryPolicy.maxDeliveryAttempts,filter.subjectEndsWith,deadLetterDestination]' -o json
[
  "Succeeded",
  30,
  ".csv",
  null
]
```

`deadLetterDestination` is null, so events that exhaust retries are gone. Add a dead-letter container and an alert on the dead-lettered events metric before the next outage, not after.""",
        commands="""az functionapp show -g rg-fn -n fn-import --query '[state,kind]'
az functionapp config appsettings list -g rg-fn -n fn-import -o table   # storage connection and runtime version
az webapp log tail -g rg-fn -n fn-import                          # live host log (not on every Linux plan)
az eventgrid event-subscription list --source-resource-id $STORAGE_ID -o table
az monitor metrics list --resource $SUB_ID --metric DeliveryAttemptFailCount DeadLetteredCount
func azure functionapp publish fn-import                          # deploy with Functions Core Tools""",
        failures=(
            ("Event subscription creation fails validation of the webhook endpoint", "Endpoint logs for the validation request", "Return the validation code or use the built-in Event Grid trigger"),
            ("Function app shows no functions or host is unhealthy", "AzureWebJobsStorage setting and storage account network rules", "Restore the app's access to its storage account"),
            ("Function execution is cut off after several minutes", "Timeout in host.json and the hosting plan limit", "Split the work into queued steps or move to a plan that allows longer runs"),
            ("Events arrive more than once", "Delivery attempt metrics and handler duration", "Acknowledge quickly and make processing idempotent with a unique key"),
        ),
        real="""Function apps are created by Terraform or Bicep with managed identity and deployed by pipeline, using slots to swap a verified version into production. Secrets are Key Vault references in app settings. Application Insights traces each invocation across queue and database, with alerts on failure rate, duration and dead-letter counts. Network-restricted workloads use Premium or Flex Consumption with VNet integration and private endpoints for storage and SQL. At scale the problems are unbounded fan-out overwhelming a database, a poison message retried until it fills a poison queue nobody reads, and forgotten runtime version retirements.""",
        quiz=(
            ("What delivery guarantee does Event Grid give?", "At least once", ("Exactly once", "At most once", "Exactly once and ordered"), "Design handlers for duplicates."),
            ("What should a handler do when processing takes minutes?", "Queue the work and return quickly", ("Raise the NSG priority", "Ignore retries", "Disable dead-lettering"), "Slow responses cause redelivery."),
            ("Where do undeliverable events go if dead-lettering is not configured?", "They are dropped", ("Back to the publisher", "Into the Activity Log", "Into the function app disk"), "Configure a dead-letter destination."),
        ),
    ),
    _P + "09-aks-cluster-operations": Entry(
        explain="""**Azure Kubernetes Service** hosts the Kubernetes control plane; you manage **node pools** (scale sets of VMs) and what runs on them. A **system node pool** runs cluster components; **user node pools** run workloads and can differ in size, OS or price (Spot).

#### Identity and access
Users authenticate with Microsoft Entra ID, and authorisation is Kubernetes RBAC or Azure RBAC for Kubernetes. The cluster and kubelet have managed identities, for example to pull from Azure Container Registry. Pods use **workload identity**: a service account federated to a managed identity, replacing the deprecated pod identity.

#### Networking
**Azure CNI Overlay** gives pods addresses from a private range separate from the VNet, saving VNet space; other CNI modes use VNet addresses directly. A **private cluster** keeps the API server off the internet.

#### Keeping it current
Only recent Kubernetes versions are supported. An upgrade adds **surge** nodes, cordons and drains old ones and repeats. **PodDisruptionBudgets** protect availability but can block a drain completely. Node OS images are updated separately from the Kubernetes version. Use auto-upgrade channels with planned maintenance windows, and spread nodes and replicas across zones.""",
        diagram="""kubectl --Entra ID--> AKS API server (managed)
                          |
    system pool (CoreDNS, agents)      user pool apps (zones 1,2,3)    spot pool batch
                          |                   pods -> service account -> managed identity -> Key Vault
    Load balancer / ingress --> Services --> pods          kubelet identity --> ACR pull""",
        example="""**An upgrade stops halfway.** One node will not drain.

Illustrative output (not captured from a live system):

```bash
$ kubectl get pdb -A
NAMESPACE   NAME    MIN AVAILABLE   MAX UNAVAILABLE   ALLOWED DISRUPTIONS   AGE
shop        cart    1               N/A               0                     90d
$ kubectl get deploy -n shop cart
NAME   READY   UP-TO-DATE   AVAILABLE   AGE
cart   1/1     1            1           90d
```

One replica with `minAvailable: 1` can never be evicted. Scale `cart` to two or more replicas spread across nodes, then rerun the upgrade on the pool. Deleting the budget would work but removes the protection for the next maintenance.

**Capacity check:** surge needs spare vCPU quota and subnet addresses. With 10 nodes of 4 vCPUs and a surge of 33 percent, the upgrade needs 4 extra nodes, 16 more vCPUs, available before you start.""",
        commands="""az aks get-credentials -g rg-aks -n aks-prod
az aks get-upgrades -g rg-aks -n aks-prod -o table          # versions you can move to
az aks nodepool list -g rg-aks --cluster-name aks-prod --query "[].[name,mode,count,orchestratorVersion,provisioningState]" -o table
kubectl get nodes -o wide                                   # NotReady or cordoned nodes
kubectl get events -A --field-selector type=Warning --sort-by=.lastTimestamp
kubectl describe pod POD -n shop                            # ImagePullBackOff and scheduling reasons
az aks check-acr -g rg-aks -n aks-prod --acr acmeacr.azurecr.io   # can nodes pull images
az aks command invoke -g rg-aks -n aks-prod --command "kubectl get pods -A"   # private cluster without VPN""",
        failures=(
            ("Cannot evict pod as it would violate the pod's disruption budget", "kubectl get pdb for zero allowed disruptions", "Add replicas so at least one disruption is allowed, then retry the upgrade"),
            ("ImagePullBackOff with 401 from the registry", "az aks check-acr and the kubelet identity role", "Attach the registry to the cluster so the kubelet identity has pull rights"),
            ("Upgrade fails with a quota error for surge nodes", "vCPU usage for the VM family in the region", "Raise the quota or lower the pool's max surge before upgrading"),
            ("kubectl returns forbidden for an Entra user", "Azure role assignments and Kubernetes role bindings for the group", "Grant the user's group the needed cluster role binding or Azure Kubernetes role"),
        ),
        real="""Terraform or Bicep creates clusters; Flux or Argo CD deploys workloads; CI builds images into ACR where Defender for Containers scans them. Secrets come from Key Vault through the CSI driver and workload identity. Managed Prometheus, Grafana and Container insights watch nodes and pods, and Azure Policy (Gatekeeper) blocks privileged containers and unapproved registries. Upgrades move from dev to staging to production in maintenance windows, after checking deprecated APIs. Stopping or scaling down non-production pools saves real money. Incidents usually come from an exhausted subnet, a budget that blocks drains or a certificate that expired in an ingress nobody owned.""",
        quiz=(
            ("Why do surge nodes matter during an upgrade?", "They give pods somewhere to move while old nodes drain", ("They run the control plane", "They replace the registry", "They hold etcd backups"), "Surge needs quota and addresses."),
            ("What is the current way for pods to get Azure permissions?", "Workload identity", ("Pod identity", "Node admin password", "Account keys in the image"), "It federates a service account to a managed identity."),
            ("A PDB allows zero disruptions. What happens on drain?", "The eviction is refused", ("The pod is deleted anyway", "The node is rebooted", "The PDB is removed"), "The drain waits or fails."),
        ),
    ),
    _P + "10-landing-zones-and-governance": Entry(
        explain="""A **landing zone** is a prepared place for workloads: subscriptions that already have identity, network, policy, logging and cost controls in place. The design comes from Microsoft's Cloud Adoption Framework.

#### Structure
A management group hierarchy separates **platform** subscriptions (identity, management, connectivity) from **landing zone** subscriptions (for example `corp` for private workloads and `online` for internet-facing ones), plus sandbox and decommissioned groups. Policy and RBAC assigned high up are inherited. Subscriptions, not resource groups, are the unit handed to a workload team, which isolates quotas, cost and blast radius.

#### Guardrails instead of gates
**Policy initiatives** group related rules: allowed regions, required tags, no public IPs in corp, diagnostic settings deployed automatically. Roll a new rule out as `audit`, review non-compliant resources, then switch to `deny`. Exemptions have an owner and expiry.

#### Vending
**Subscription vending** turns a request form into code: create the subscription, place it in the right management group, assign a budget, peer its VNet to the hub and grant the team's groups access. Everything is in Git, so drift is visible and the platform can be rebuilt. Keep the hierarchy shallow and organised by policy needs, not by the company org chart, which changes more often.""",
        diagram="""tenant root group
  acme
   |-- platform:  identity (DCs, DNS) | management (Log Analytics) | connectivity (hub, firewall)
   |-- landing-zones:  corp [no public IP]  |  online [WAF required]
   |         app-a-prod   app-a-dev   app-b-prod
   |-- sandbox [no peering]      |-- decommissioned
 vending: request -> pull request -> subscription + budget + spoke VNet + role groups""",
        example="""**Rolling out "no public IP on network interfaces" to corp.** Assigning it as deny on day one would break pipelines. Assign it with effect `audit` and count violations.

Illustrative output (not captured from a live system):

```bash
$ az policy state summarize --management-group corp \\
    --query "policyAssignments[?contains(policyAssignmentId,'deny-nic-pip')].results.nonCompliantResources" -o tsv
14
```

Fourteen resources: eleven are old test VMs to remove, three need access that should go through Application Gateway or Bastion. Migrate them, grant one exemption expiring in 30 days, then change the effect to `deny`. Set it as a parameter in code so the change from audit to deny is a reviewed one-line pull request with an easy revert.""",
        commands="""az account management-group list -o table
az account management-group show -n corp --expand --recurse          # subscriptions under it
az policy set-definition list --query "[?policyType=='Custom'].displayName" -o tsv   # custom initiatives
az policy state summarize --management-group corp                    # non-compliance counts
az policy exemption list --scope /providers/Microsoft.Management/managementGroups/corp -o table
az consumption budget list -o table                                  # budgets on the current subscription
az deployment mg what-if -m acme -l westeurope -f platform.bicep     # preview changes before applying""",
        failures=(
            ("A new deny policy breaks running pipelines", "Activity Log entries with RequestDisallowedByPolicy", "Return to audit, remediate the resources and then enforce"),
            ("deployIfNotExists policy shows resources still non-compliant", "Remediation tasks and the assignment identity's roles", "Grant the assignment identity its roles and run a remediation task"),
            ("A new subscription has none of the guardrails", "Which management group it was created under", "Move it under the correct management group and set the default for new subscriptions"),
            ("Spoke cannot be peered because address ranges overlap", "Address plan against the hub and other spokes", "Allocate spoke ranges from a central plan before the subscription is handed over"),
        ),
        real="""The platform team runs landing zones as a product: Azure Verified Modules in Bicep or Terraform, a pipeline with `what-if` or plan review, and a versioned changelog for application teams. Entra ID groups per subscription come from the identity process, activity and diagnostic logs land in the management workspace and Sentinel, and the connectivity subscription holds ExpressRoute, firewall and DNS shared by everyone. Cost management alerts each owner against budget. Governance fails in two ways: so strict that teams build shadow environments, or so loose that every subscription is different. Quarterly reviews of exemptions and compliance keep it between the two.""",
        quiz=(
            ("How should a new restrictive policy be introduced?", "Audit first, fix what it finds, then deny", ("Deny immediately in production", "Apply only to the root user", "Email teams and never enforce"), "Audit shows impact without breaking anything."),
            ("What is usually handed to a workload team?", "A subscription with guardrails in place", ("A single NSG", "A tenant of their own", "Global Administrator"), "It isolates cost, quota and blast radius."),
            ("Why assign policy at a management group?", "Subscriptions below inherit it, including new ones", ("It is faster to delete", "It avoids RBAC", "It encrypts disks"), "Inheritance keeps coverage consistent."),
        ),
    ),
}
