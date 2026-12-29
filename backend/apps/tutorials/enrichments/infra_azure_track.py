"""Azure track lessons: depth beyond the walkthrough."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-azure-vm-deallocate": Entry(
        explain="""The lab releases two machines. In a real subscription the work is finding them, being sure nobody needs them, and stopping the problem from returning.

#### States and money
`Running` and `Stopped` (shut down from inside the guest, or with `az vm stop`) both keep the hardware reserved and billed. `Stopped (deallocated)` releases it. Deallocation still leaves charges for managed disks, snapshots, static public IPs and backup. It also loses the temporary disk, may change a dynamic address, and does not guarantee capacity when you start again.

Note that the real `az vm list` shows power state only with `-d`, and real `az vm` commands take `--resource-group` with `--name`; the simulator is more forgiving.

#### Deciding what is idle
Low CPU alone proves little: a standby node, a licence server or a month-end batch host looks idle. Check several weeks of CPU, network and disk, read owner tags and ask. Make the change reversible: deallocate first, delete later.

#### Preventing recurrence
Auto-shutdown schedules on test VMs, a start/stop automation, tags that require an owner and expiry, and budget alerts. For steady production machines the saving comes from reservations or savings plans and right-sizing, not from stopping them.""",
        diagram="""running ----- guest shutdown / az vm stop ----> stopped (still billed)
   |                                                 |
   +------------- az vm deallocate ------------------+--> deallocated
                                                          billed: disks, static IP, snapshots
                                   az vm start  <---------+   (needs capacity)""",
        example="""**A weekly sweep.** List machines that are stopped but still allocated, confirm the owner, then release.

Illustrative output (not captured from a live system):

```bash
$ az vm list -d --query "[?powerState=='VM stopped'].{name:name,rg:resourceGroup,owner:tags.owner}" -o table
Name        Rg                Owner
----------  ----------------  ---------
vm-batch01  rg-fixitlab-prod  data-team
$ az vm deallocate -g rg-fixitlab-prod -n vm-batch01
$ az vm get-instance-view -g rg-fixitlab-prod -n vm-batch01 \\
    --query "instanceView.statuses[1].displayStatus" -o tsv
VM deallocated
```

**Saving estimate.** A machine that only works 10 hours on 22 weekdays runs about 220 of 730 hours a month. Deallocating it the rest of the time removes roughly 70 percent of its compute charge; the disk charge is unchanged.""",
        commands="""az vm list -d -o table                                   # PowerState: 'VM stopped' is still billed
az vm auto-shutdown -g rg-test -n vm-test02 --time 1900  # daily shutdown with deallocation, time in UTC
az disk list --query "[?diskState=='Unattached'].[name,diskSizeGb,sku.name]" -o table
az network public-ip list --query "[?ipConfiguration==null].[name,publicIPAllocationMethod]" -o table
az monitor metrics list --resource $VM_ID --metric "Percentage CPU" --interval PT1H --offset 14d
az vm resize -g rg-test -n vm-test02 --size Standard_B2s   # right-size instead, restarts the VM""",
        machine="azure-vm-deallocate",
        run=("az vm list",),
        failures=(
            ("Deallocated VM fails to start with AllocationFailed", "Size and zone in the error message", "Start it with another size or in another zone when capacity is short"),
            ("Application unreachable after restart because the IP changed", "Public IP allocation method", "Use a static public IP or a DNS name for anything others connect to"),
            ("Auto-shutdown stopped a machine during an overnight job", "Activity Log for the shutdown operation and schedule", "Move the schedule or exclude the machine and record the owner's working hours"),
            ("Bill is still high after deallocating the VMs", "Cost analysis grouped by resource type", "Remove unneeded disks, snapshots and public IPs left behind"),
        ),
        real="""Cost reviews use Cost Management exports and Azure Advisor to list idle and oversized machines, and tickets go to tagged owners. Azure Policy requires `owner` and `environment` tags so there is someone to ask. Automation runs start and stop schedules for non-production, and monitoring is told about it so a planned shutdown does not page. Backups, patch windows and cluster membership are checked before a machine is switched off. Terraform state should match reality: deleting by hand causes drift, so permanent removal is a code change.""",
        quiz=(
            ("Which still bills for compute?", "A VM shut down from inside the guest", ("A deallocated VM", "A deleted VM", "An unattached disk"), "The hardware stays reserved."),
            ("What can change when a deallocated VM starts again?", "A dynamic public IP", ("Its data disk contents", "Its subscription", "Its OS licence type"), "Static addresses are kept."),
            ("Why deallocate before deleting an apparently idle server?", "It is reversible if someone needs it", ("Deletion costs more per hour", "Deleted VMs keep billing", "Azure requires a week"), "Observe first, remove later."),
        ),
    ),
    "track-azure-network-and-nsg": Entry(
        explain="""The lab attaches an NSG with one HTTPS rule. To run it in production you need to know what the default rules still allow.

#### What one allow rule leaves open
Inbound, the defaults admit anything from the whole virtual network (including peered and connected on-premises ranges) and from the Azure load balancer. So "only HTTPS" is true for the internet, not for your neighbours. To segment tiers, add an explicit deny from `VirtualNetwork` at a priority number below 65000 but above your allows. Outbound, internet access is allowed unless you deny it.

#### Direction of checks
For inbound traffic the subnet NSG is evaluated first, then any NIC NSG; both must allow. Source port is almost always `*`; the port you care about is the destination. NSGs are stateful, so no return rule is needed.

#### Growing past addresses
**Application security groups** let a rule say "from web servers to database servers" by grouping network interfaces. **Service tags** replace published address lists. An NSG filters by address and port only; URL filtering needs Azure Firewall and HTTP inspection needs a Web Application Firewall. For SSH and RDP use Azure Bastion or just-in-time access instead of opening the port.""",
        diagram="""vnet-web 10.50.0.0/16
  subnet web 10.50.1.0/24  [nsg-frontend]
      100  allow TCP 443  from Internet
     4000  deny  any      from VirtualNetwork      (closes the east-west default)
  subnet db  10.50.2.0/24  [nsg-db]
      100  allow TCP 1433 from 10.50.1.0/24
     4000  deny  any      from VirtualNetwork""",
        example="""**Proving what is reachable.** With the VM running, ask Network Watcher about two flows: one that should work and one that should not.

Illustrative output (not captured from a live system):

```bash
$ az network watcher test-ip-flow -g rg-web --vm web01 --direction Inbound --protocol TCP \\
    --local 10.50.1.4:443 --remote 203.0.113.10:50000 --query '[access,ruleName]' -o tsv
Allow    securityRules/allow-https
$ az network watcher test-ip-flow -g rg-web --vm web01 --direction Inbound --protocol TCP \\
    --local 10.50.1.4:22 --remote 10.60.0.5:50000 --query '[access,ruleName]' -o tsv
Allow    defaultSecurityRules/AllowVnetInBound
```

SSH from a peered network is open through the default rule. Add the deny at priority 4000 and test again, after allowing any management path you actually use.""",
        commands="""az network nsg rule create -g rg-web --nsg-name nsg-frontend -n deny-vnet --priority 4000 --direction Inbound --access Deny --protocol '*' --source-address-prefixes VirtualNetwork --destination-port-ranges '*'
az network nsg rule list -g rg-web --nsg-name nsg-frontend --include-default -o table
az network asg create -g rg-web -n asg-web                    # group NICs by role
az network nic list-effective-nsg -g rg-web -n web01-nic      # needs a running VM
az network watcher test-ip-flow -g rg-web --vm web01 --direction Inbound --protocol TCP --local 10.50.1.4:443 --remote 203.0.113.10:50000""",
        machine="azure-network-and-nsg",
        failures=(
            ("HTTPS still times out although the rule exists", "Effective rules, a NIC NSG and whether the service listens", "Allow the port in the NIC group too and confirm the service is listening"),
            ("SecurityRuleConflict when creating a rule", "Priorities already used in the same direction", "Choose an unused priority number for the new rule"),
            ("Load balancer backends go unhealthy after adding a deny rule", "Whether the deny covers the AzureLoadBalancer source", "Add an allow for the AzureLoadBalancer tag above the broad deny"),
            ("Other tiers can still connect to the web subnet", "Default rule AllowVnetInBound in the list", "Add an explicit deny from VirtualNetwork below the intended allows"),
        ),
        real="""NSG rules live in Bicep or Terraform with a description and ticket number each, and Azure Policy denies `Any` sources on management ports. VNet flow logs with Traffic Analytics show real flows before a deny is added, which avoids breaking monitoring, backup or domain controller traffic. Azure Firewall in the hub handles egress filtering, Application Gateway with WAF handles HTTP, and NSGs handle segmentation between subnets. Changes made by hand in the portal are caught as drift at the next plan and are either codified or reverted.""",
        quiz=(
            ("With one allow rule for 443, can a VM in a peered VNet reach port 22?", "Yes, through the default VNet allow rule", ("No, only 443 is allowed", "Only from the internet", "Only with a public IP"), "Add an explicit deny to block it."),
            ("For inbound traffic, which NSG is checked first?", "The subnet NSG", ("The NIC NSG", "Both are merged by name", "The one created last"), "Then the NIC group."),
            ("What do application security groups replace?", "Hand-maintained IP address lists", ("Route tables", "Certificates", "Availability sets"), "Rules refer to roles of network interfaces."),
        ),
    ),
    "track-azure-storage-and-locks": Entry(
        explain="""The lab creates a hardened account and a `CanNotDelete` lock. It is worth knowing exactly what each protects, because both leave gaps.

#### Network exposure is separate from anonymous access
`--allow-blob-public-access false` stops anonymous reading, and `--https-only true` refuses plain HTTP. The account list still shows a default network action of `Allow`: anyone on the internet holding a valid key, SAS or token can connect. Restrict with a firewall (`--default-action Deny` plus rules) or a private endpoint, and set a minimum TLS version. Disabling shared key access forces Entra authentication.

#### What a lock does not stop
Locks act on the **management plane**. `CanNotDelete` prevents deleting the account or group, but not deleting blobs or containers through the data APIs, and not overwriting data. Protect data with blob and container **soft delete**, **versioning**, **immutability policies** or backup. A `ReadOnly` lock can break things unexpectedly, such as listing account keys, which is a write-style operation.

#### Who can remove the lock
Creating or deleting locks needs `Microsoft.Authorization/locks/*`, held by Owner and User Access Administrator. Keep those roles few and just-in-time, and alert when a lock is removed.""",
        diagram="""management plane (Resource Manager)        data plane (*.blob.core.windows.net)
  delete account  <-- CanNotDelete lock      delete blob   <-- soft delete / versions
  change settings <-- RBAC + Azure Policy    read blob     <-- RBAC data role / SAS / key
                                             network       <-- firewall / private endpoint""",
        example="""**The lock held, and data was still lost.** A cleanup script with a valid key deleted a container. The lock never saw the request. With container soft delete on, it can be restored.

Illustrative output (not captured from a live system):

```bash
$ az storage container list --account-name stacmedata4821 --include-deleted --auth-mode login \\
    --query "[?deleted].[name,version]" -o tsv
invoices    01DC1A2B3C4D5E6F
$ az storage container restore --account-name stacmedata4821 -n invoices \\
    --deleted-version 01DC1A2B3C4D5E6F --auth-mode login
```

Then close the gap: enable versioning and soft delete for 30 days, move the script to a managed identity with a narrow data role, disable shared keys, and add an immutability policy if the records must be kept unchanged by law.""",
        commands="""az storage account update -g rg-data -n stacmedata4821 --min-tls-version TLS1_2 --default-action Deny
az storage account blob-service-properties update -g rg-data -n stacmedata4821 --enable-delete-retention true --delete-retention-days 30 --enable-versioning true --enable-container-delete-retention true --container-delete-retention-days 30
az storage account network-rule add -g rg-data --account-name stacmedata4821 --ip-address 203.0.113.0/24
az lock list -o table
az monitor activity-log list -g rg-data --offset 30d --query "[?contains(operationName.value,'locks/delete')].[eventTimestamp,caller]" -o table""",
        machine="azure-storage-and-locks",
        run=("az role assignment list",),
        failures=(
            ("StorageAccountAlreadyTaken when creating the account", "az storage account check-name", "Pick another globally unique name of lowercase letters and digits"),
            ("This request is not authorized to perform this operation after setting default action Deny", "Client address or subnet against the network rules", "Add a network rule or private endpoint for the legitimate client"),
            ("ScopeLocked when a pipeline replaces a resource", "Locks on the resource group and resource", "Release the lock through an approved change step and reapply it afterwards"),
            ("Blobs deleted although the group is locked", "Soft deleted blobs and versions", "Restore them from soft delete or versions and keep those features enabled"),
        ),
        real="""Azure Policy denies storage accounts with anonymous access, old TLS or open networks, so the lab's settings are the floor everywhere. Terraform creates account, private endpoint, DNS record and lock together. Defender for Storage flags unusual downloads, diagnostic logs record who deleted what, and an Activity Log alert watches lock removal and key listing. Backup or object replication to another subscription covers the case where an attacker holds Owner. Change tickets include how to restore, and someone tests it.""",
        quiz=(
            ("Does a CanNotDelete lock stop blob deletion?", "No, it protects the management plane", ("Yes, all deletions", "Only for Owners", "Only with HTTPS"), "Use soft delete and versioning for data."),
            ("Public blob access is off. Can the account still be reached from the internet?", "Yes, with valid credentials unless the network is restricted", ("No, it is fully private", "Only on port 80", "Only from Azure VMs"), "Set a firewall or private endpoint."),
            ("Who can remove a resource lock by default?", "Owner and User Access Administrator", ("Any Reader", "Contributor", "Nobody"), "Contributor lacks authorization permissions."),
        ),
    ),
    "track-azure-snapshot-before-change": Entry(
        explain="""The lab snapshots an OS disk and locks the group. A snapshot is only a way back if you know it is consistent and you have rehearsed the restore.

#### What a disk snapshot captures
It is a read-only point-in-time copy of **one disk**. It does not include memory, the VM size, network settings or other disks. Taken while the OS is running it is **crash consistent**: like pulling the power. File systems usually recover; a busy database may not be in the state you want. Stop the application or deallocate the VM first for a clean copy. When data spans several disks, snapshot them together with a VM restore point or Azure Backup.

**Incremental** snapshots store only the changes since the previous one and cost less; full snapshots copy the used data each time.

#### Rolling back
You do not restore into the existing disk. Create a new managed disk from the snapshot, deallocate the VM, swap the OS disk to the new one and start it. Keep the changed disk until the service is verified, since it holds anything written since the snapshot. Data written after the snapshot is lost by a rollback, so decide beforehand how long rollback remains acceptable.

Snapshots are not backups: no schedule, retention policy or isolation unless you add them.""",
        diagram="""vm-web01 --OS disk--> snapshot snap-pre-change        (before the change)
change applied -> broken
snapshot -> new disk vm-web01_OsDisk_rb -> az vm update --os-disk -> start
old disk kept for investigation, deleted after sign-off""",
        example="""**Swapping back after a failed upgrade.** The upgrade left the server unbootable.

Illustrative output (not captured from a live system):

```bash
$ az disk create -g rg-fixitlab-prod -n vm-web01_OsDisk_rb --source snap-pre-change --query provisioningState -o tsv
Succeeded
$ az vm deallocate -g rg-fixitlab-prod -n vm-web01
$ az vm update -g rg-fixitlab-prod -n vm-web01 \\
    --os-disk $(az disk show -g rg-fixitlab-prod -n vm-web01_OsDisk_rb --query id -o tsv) \\
    --query storageProfile.osDisk.name -o tsv
vm-web01_OsDisk_rb
$ az vm start -g rg-fixitlab-prod -n vm-web01
```

Choose the same storage SKU and, for zonal VMs, the same zone for the new disk. Note also that a `CanNotDelete` lock on the whole group will later block removing the temporary disks, so lift it deliberately at cleanup.""",
        commands="""az snapshot create -g rg-fixitlab-prod -n snap-pre-change --source vm-web01_OsDisk --incremental true
az vm show -g rg-fixitlab-prod -n vm-web01 --query storageProfile.dataDisks[].name   # other disks to include
az snapshot show -g rg-fixitlab-prod -n snap-pre-change --query '[provisioningState,incremental,diskSizeGb,timeCreated]'
az disk create -g rg-fixitlab-prod -n restore-test --source snap-pre-change   # rehearse without touching the VM
az vm boot-diagnostics get-boot-log -g rg-fixitlab-prod -n vm-web01
az snapshot list --query "[?timeCreated<'2026-12-01'].[name,resourceGroup]" -o table   # stale snapshots""",
        machine="azure-snapshot-before-change",
        run=("az vm list", "az disk list"),
        failures=(
            ("Restored server has a corrupt or half-written database", "Whether the application was stopped when the snapshot was taken", "Quiesce or stop the application before snapshots, or use database backups"),
            ("Cannot swap in the disk created from the snapshot", "Zone, generation and encryption settings of the new disk", "Create the disk with matching zone and settings and deallocate before swapping"),
            ("Application data missing after rollback", "Which disks the snapshot covered", "Take a restore point covering every disk the application writes to"),
            ("Snapshot costs keep rising months later", "Snapshot list sorted by creation date", "Give snapshots an expiry tag and delete them after change sign-off"),
        ),
        real="""A change request names the snapshot, the rollback steps, the decision time after which rollback is abandoned and the owner who calls it. Pipelines take the snapshot automatically before patching or an upgrade, then run health checks. Azure Backup provides scheduled, retained and soft-deleted recovery points separate from these change snapshots. Monitoring confirms the service rather than just the VM. Ansible or the image pipeline means many servers are rebuilt instead of rolled back, leaving snapshots mainly for stateful machines that cannot be rebuilt.""",
        quiz=(
            ("A snapshot of a running server is normally what kind of consistent?", "Crash consistent", ("Application consistent", "Transaction consistent across disks", "Not readable"), "It resembles a power loss."),
            ("How do you roll an OS disk back?", "Create a disk from the snapshot and swap it in", ("Write the snapshot into the live disk", "Restart the VM", "Delete the NIC"), "Snapshots are read-only sources."),
            ("What is lost by rolling back?", "Changes written after the snapshot", ("The VM's subscription", "The snapshot itself", "The virtual network"), "Keep the changed disk until verified."),
        ),
    ),
}
