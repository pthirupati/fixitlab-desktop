"""Independent Azure faults for the composed labs (see `practice_kit`). Each owns its resources."""

from __future__ import annotations

from . import azure_labs as al
from . import azure_ops as ops
from .practice_kit import Fault, all_of, catalogue, check

FAULTS: list[Fault] = []
RG = al.RG
OFFICE = "198.51.100.0/24"


def fault(key, topics, name, symptom, task, look, cause, control, target, fix, pred, keep=None, cli=()):
    def wrap(setup):
        FAULTS.append(Fault(key, tuple(topics.split()), name, symptom, task, setup, pred, keep, look, cause, control, target, tuple(fix), tuple(cli)))
        return setup
    return wrap


def net(state, vnet, space, nsg=""):
    al.add_vnet(state, vnet, f"10.{space}.0.0/16", [("snet-main", f"10.{space}.1.0/24", nsg)])


def vm(state, name, space, **kw):
    if not ops.vnet_of(state, f"vnet-{name}"):
        net(state, f"vnet-{name}", space)
    return al.add_vm(state, name, f"10.{space}.1.4", vnet=f"vnet-{name}", subnet="snet-main", **kw)


def kept_vm(name):
    return lambda s: check(ops.vm_of(s, name), f"{name} was deleted")


# ═══ virtual machines ════════════════════════════════════════════════════════
@fault("vm_start", "virtual-machines resource-groups",
       "the intranet VM is deallocated", "The intranet is down: vm-intranet was deallocated at the weekend and never started.",
       "Start vm-intranet.", "Virtual machines > vm-intranet, Status.", "vm-intranet is deallocated.",
       "Start the VM.", "vm-intranet is Running.",
       [("start_vm", {"vm_name": "vm-intranet"})], al.vm_running("vm-intranet"), kept_vm("vm-intranet"),
       cli=(f"az vm start -g {RG} -n vm-intranet",))
def _(st):
    vm(st, "vm-intranet", 21, state_power="deallocated")


@fault("vm_resize", "virtual-machines monitoring",
       "the build agent is undersized", "Builds on vm-buildagent time out: it is too small for the current workload.",
       "Resize vm-buildagent to Standard_D4s_v5.", "Virtual machines > vm-buildagent, Size.", "vm-buildagent runs on Standard_B1s.",
       "Change the size.", "Size Standard_D4s_v5 and the VM still running.",
       [("resize_vm", {"vm_name": "vm-buildagent", "size": "Standard_D4s_v5"})],
       lambda s: all_of(((ops.vm_of(s, "vm-buildagent") or {}).get("size") == "Standard_D4s_v5", "vm-buildagent is not Standard_D4s_v5"),
                        ((ops.vm_of(s, "vm-buildagent") or {}).get("power_state") == "running", "vm-buildagent is not running")),
       kept_vm("vm-buildagent"),
       cli=(f"az vm resize -g {RG} -n vm-buildagent --size Standard_D4s_v5",))
def _(st):
    vm(st, "vm-buildagent", 22, size="Standard_B1s")


@fault("vm_billing", "virtual-machines resource-groups",
       "a stopped VM is still billed", "Cost review: vm-loadgen was shut down from the OS but compute charges continue.",
       "Deallocate vm-loadgen.", "Virtual machines > vm-loadgen, Status.", "vm-loadgen is Stopped, not Deallocated, so compute is still allocated.",
       "Deallocate the VM.", "Power state deallocated; the VM and its disks still exist.",
       [("deallocate_vm", {"vm_name": "vm-loadgen"})],
       lambda s: check((ops.vm_of(s, "vm-loadgen") or {}).get("power_state") == "deallocated", "vm-loadgen is still allocated"),
       kept_vm("vm-loadgen"),
       cli=(f"az vm deallocate -g {RG} -n vm-loadgen",))
def _(st):
    vm(st, "vm-loadgen", 23, state_power="stopped")


# ═══ managed disks ═══════════════════════════════════════════════════════════
def disk_kept(name):
    return lambda s: check(ops.disk_of(s, name), f"disk {name} was deleted")


@fault("disk_grow", "managed-disks virtual-machines",
       "the ledger data disk is full", "Writes to vm-ledger fail because its data disk is out of space.",
       "Grow disk-ledger-data to at least 256 GiB.", "Disks > disk-ledger-data, Size + performance.", "disk-ledger-data is only 64 GiB.",
       "Resize the disk.", "256 GiB or more, still attached to vm-ledger.",
       [("resize_disk", {"disk_name": "disk-ledger-data", "size_gb": 256})],
       lambda s: check(int((ops.disk_of(s, "disk-ledger-data") or {}).get("size_gb") or 0) >= 256, "disk-ledger-data is still smaller than 256 GiB"),
       lambda s: check((ops.disk_of(s, "disk-ledger-data") or {}).get("attached_to") == "vm-ledger", "disk-ledger-data was detached"),
       cli=(f"az disk update -g {RG} -n disk-ledger-data --size-gb 256",))
def _(st):
    v = vm(st, "vm-ledger", 24)
    al.add_disk(st, "disk-ledger-data", 64, attached_to="vm-ledger")
    v["data_disks"], v["data_disk_luns"] = ["disk-ledger-data"], {"disk-ledger-data": {"lun": 0, "caching": "None"}}


@fault("disk_attach", "managed-disks virtual-machines",
       "the archive disk is not mounted", "vm-archive was rebuilt and its archive disk was never attached again.",
       "Attach disk-archive to vm-archive.", "Disks > disk-archive, Managed by.", "disk-archive is Unattached.",
       "Attach the existing disk to the VM.", "disk-archive is attached to vm-archive; do not create a new disk.",
       [("attach_disk", {"vm_name": "vm-archive", "disk_name": "disk-archive"})],
       lambda s: check((ops.disk_of(s, "disk-archive") or {}).get("attached_to") == "vm-archive", "disk-archive is not attached to vm-archive"),
       disk_kept("disk-archive"))
def _(st):
    vm(st, "vm-archive", 25)
    al.add_disk(st, "disk-archive", 512)


@fault("disk_orphan", "managed-disks resource-groups",
       "a leftover disk is billed", "A 1 TiB disk from a finished migration is still billed every month.",
       "Delete disk-migration-temp and keep disk-legal-hold.", "Disks, filter Unattached; compare the tags.",
       "disk-migration-temp (tag purpose=migration) is unattached; disk-legal-hold is unattached but must be retained.",
       "Delete only the migration disk.", "disk-migration-temp gone, disk-legal-hold present.",
       [("delete_disk", {"disk_name": "disk-migration-temp"})],
       lambda s: check(not ops.disk_of(s, "disk-migration-temp"), "disk-migration-temp still exists"),
       disk_kept("disk-legal-hold"),
       cli=(f"az disk delete -g {RG} -n disk-migration-temp --yes",))
def _(st):
    al.add_disk(st, "disk-migration-temp", 1024, tags={"purpose": "migration"})
    al.add_disk(st, "disk-legal-hold", 128, tags={"purpose": "legal-hold"})


@fault("disk_snapshot", "backup managed-disks",
       "the CRM disk has no restore point", "The CRM upgrade is tonight and there is no snapshot of its data disk.",
       "Snapshot disk-crm-data as snap-crm-preupgrade.", "Snapshots (nothing exists for disk-crm-data).", "No snapshot of disk-crm-data exists.",
       "Create a snapshot.", "Snapshot name exactly snap-crm-preupgrade, source disk-crm-data.",
       [("snapshot_disk", {"disk_name": "disk-crm-data", "name": "snap-crm-preupgrade"})],
       lambda s: check(any(x.get("name") == "snap-crm-preupgrade" and x.get("source_disk") == "disk-crm-data" for x in s.get("snapshots") or []),
                       "there is no snapshot snap-crm-preupgrade of disk-crm-data"),
       disk_kept("disk-crm-data"),
       cli=(f"az snapshot create -g {RG} -n snap-crm-preupgrade --source disk-crm-data",))
def _(st):
    al.add_disk(st, "disk-crm-data", 128)


@fault("disk_restore", "backup managed-disks",
       "a deleted data disk must be restored", "The wiki data disk was deleted by mistake; only its snapshot is left.",
       "Create disk-wiki-restored from the snapshot snap-wiki-nightly.", "Snapshots > snap-wiki-nightly.",
       "The wiki disk no longer exists; snap-wiki-nightly holds its data.", "Create a disk from the snapshot.",
       "A disk named disk-wiki-restored sourced from snap-wiki-nightly; keep the snapshot.",
       [("create_disk", {"name": "disk-wiki-restored", "source_snapshot": "snap-wiki-nightly"})],
       lambda s: check((ops.disk_of(s, "disk-wiki-restored") or {}).get("source_snapshot") == "snap-wiki-nightly",
                       "disk-wiki-restored has not been created from snap-wiki-nightly"),
       lambda s: check(any(x.get("name") == "snap-wiki-nightly" for x in s.get("snapshots") or []), "the snapshot was removed"),
       cli=(f"az disk create -g {RG} -n disk-wiki-restored --source snap-wiki-nightly",))
def _(st):
    st["snapshots"].append({"id": "snap-wiki", "name": "snap-wiki-nightly", "source_disk": "disk-wiki", "size_gb": 64,
                            "resource_group": RG, "location": al.REGION, "created": "2026-09-30T01:00:00Z", "tags": {}})


# ═══ NSG ═════════════════════════════════════════════════════════════════════
def rules(s, nsg):
    return (ops.nsg_of(s, nsg) or {}).get("rules") or []


def _decide(s, nsg, ip, port):
    mine = sorted((r for r in rules(s, nsg) if r.get("direction") == "Inbound"
                   and ops.proto_match(r.get("protocol"), "TCP") and ops.port_match(r.get("destination_port"), port)
                   and ops.addr_match(s, r.get("source"), ip, "")), key=lambda r: int(r.get("priority", 0)))
    return bool(mine) and mine[0].get("access") == "Allow"


@fault("nsg_ssh", "nsg virtual-machines identity",
       "SSH is open to the internet", "Defender reports SSH on the admin subnet reachable from anywhere.",
       "Limit SSH on nsg-admin to the office range.", "Network security groups > nsg-admin, Inbound rules.",
       "The rule allow-ssh-any on nsg-admin allows 22 from any source.", "Edit allow-ssh-any.",
       f"Source of allow-ssh-any is {OFFICE}.",
       [("update_nsg_rule", {"nsg_name": "nsg-admin", "name": "allow-ssh-any", "source": OFFICE})],
       lambda s: all_of((not _decide(s, "nsg-admin", "203.0.113.50", 22), "SSH is still reachable from the internet"),
                        (_decide(s, "nsg-admin", "198.51.100.9", 22), "the office can no longer SSH")),
       lambda s: check(not _decide(s, "nsg-admin", "203.0.113.50", 3389), "nsg-admin now exposes RDP"),
       cli=(f"az network nsg rule update -g {RG} --nsg-name nsg-admin -n allow-ssh-any --source-address-prefixes {OFFICE}",))
def _(st):
    al.add_nsg(st, "nsg-admin", [al.rule("allow-ssh-any", 100, "Allow", "22")])


@fault("nsg_https", "nsg vnet load-balancer",
       "the portal refuses HTTPS", "Users get connection timeouts on the public portal.",
       "Allow inbound TCP 443 from the internet on nsg-portal.", "Network security groups > nsg-portal, Inbound rules.",
       "nsg-portal has no rule for 443, so DenyAllInBound drops it.", "Add an inbound rule.",
       "Allow TCP 443 from any source, priority free below 4096; do not open other ports.",
       [("add_nsg_rule", {"nsg_name": "nsg-portal", "name": "allow-https", "priority": 200, "destination_port": "443", "protocol": "TCP"})],
       lambda s: check(_decide(s, "nsg-portal", "203.0.113.50", 443), "443 is still blocked on nsg-portal"),
       lambda s: check(not _decide(s, "nsg-portal", "203.0.113.50", 22), "nsg-portal now exposes SSH"),
       cli=(f"az network nsg rule create -g {RG} --nsg-name nsg-portal -n allow-https --priority 200 --destination-port-ranges 443 --protocol Tcp --access Allow --direction Inbound",))
def _(st):
    al.add_nsg(st, "nsg-portal", [al.rule("allow-http", 100, "Allow", "80")])


@fault("nsg_priority", "nsg vnet monitoring",
       "a deny rule shadows the API allow rule", "The partner cannot call the API although an allow rule for it exists.",
       "Make the partner allow rule on nsg-api take effect without deleting the deny rule.",
       "Network security groups > nsg-api: compare priorities.", "deny-all-web (priority 150) is evaluated before allow-partner (priority 300).",
       "Change the priority of allow-partner.", "allow-partner priority lower than 150 (for example 110); deny-all-web stays.",
       [("update_nsg_rule", {"nsg_name": "nsg-api", "name": "allow-partner", "priority": 110})],
       lambda s: check(_decide(s, "nsg-api", "203.0.113.20", 443), "the partner address is still denied"),
       lambda s: check(not _decide(s, "nsg-api", "203.0.113.200", 443) and any(r["name"] == "deny-all-web" for r in rules(s, "nsg-api")),
                       "the deny rule was removed or weakened"))
def _(st):
    al.add_nsg(st, "nsg-api", [al.rule("deny-all-web", 150, "Deny", "443"), al.rule("allow-partner", 300, "Allow", "443", "203.0.113.20/32")])


@fault("nsg_assoc", "nsg vnet",
       "the database subnet is unfiltered", "Audit: the database subnet has no network security group.",
       "Associate nsg-data with subnet snet-main of vnet-data.", "Virtual networks > vnet-data > Subnets.",
       "nsg-data exists but is not associated with the database subnet.", "Associate the NSG with the subnet.",
       "snet-main of vnet-data uses nsg-data.",
       [("associate_nsg", {"nsg_name": "nsg-data", "vnet": "vnet-data", "subnet": "snet-main"})],
       lambda s: check((ops.subnet_of(s, "vnet-data", "snet-main") or {}).get("nsg") == "nsg-data", "the subnet has no nsg-data association"),
       lambda s: check(ops.nsg_of(s, "nsg-data"), "nsg-data was deleted"))
def _(st):
    net(st, "vnet-data", 26)
    al.add_nsg(st, "nsg-data", [al.rule("allow-sql-vnet", 100, "Allow", "1433", "VirtualNetwork")])


# ═══ virtual networks ════════════════════════════════════════════════════════
@fault("peering", "vnet load-balancer",
       "hub and spoke cannot talk", "Workloads in the spoke cannot reach the hub although a peering was started.",
       "Complete the peering between vnet-hub and vnet-spoke.", "Virtual networks > vnet-hub and vnet-spoke > Peerings.",
       "Only vnet-hub peers to vnet-spoke; the state stays Initiated.", "Create the peering from vnet-spoke back to vnet-hub.",
       "Both peerings Connected.",
       [("create_peering", {"vnet": "vnet-spoke", "remote_vnet": "vnet-hub", "name": "spoke-to-hub"})],
       lambda s: check(any(q.get("remote_vnet") == "vnet-hub" and q.get("state") == "Connected"
                           for q in (ops.vnet_of(s, "vnet-spoke") or {}).get("peerings") or []), "the peering is not Connected"),
       lambda s: check((ops.vnet_of(s, "vnet-hub") or {}).get("peerings"), "the hub peering was removed"))
def _(st):
    net(st, "vnet-hub", 27)
    net(st, "vnet-spoke", 28)
    ops.vnet_of(st, "vnet-hub")["peerings"] = [{"name": "hub-to-spoke", "remote_vnet": "vnet-spoke", "state": "Initiated",
                                                "allow_vnet_access": True, "allow_forwarded_traffic": False}]


def routes(s, table):
    return (ops.route_table_of(s, table) or {}).get("routes") or []


@fault("route_blackhole", "vnet virtual-machines",
       "a route black-holes outbound traffic", "Hosts in the app subnet lost all internet access after a change.",
       "Remove the route that drops internet traffic in rt-app.", "Route tables > rt-app, Routes.",
       "The route drop-internet sends 0.0.0.0/0 to next hop None.", "Delete that route.", "rt-app has no 0.0.0.0/0 route to None; keep the on-premises route.",
       [("delete_route", {"route_table": "rt-app", "name": "drop-internet"})],
       lambda s: check(not any(r.get("prefix") == "0.0.0.0/0" and r.get("next_hop_type") == "None" for r in routes(s, "rt-app")),
                       "internet traffic is still black-holed"),
       lambda s: check(any(r.get("name") == "to-onprem" for r in routes(s, "rt-app")), "the on-premises route was removed"))
def _(st):
    st["route_tables"].append({"name": "rt-app", "resource_group": RG, "routes": [
        {"name": "drop-internet", "prefix": "0.0.0.0/0", "next_hop_type": "None", "next_hop_ip": ""},
        {"name": "to-onprem", "prefix": "192.168.0.0/16", "next_hop_type": "VirtualNetworkGateway", "next_hop_ip": ""}]})


@fault("route_nva", "vnet nsg",
       "egress bypasses the firewall appliance", "Policy requires egress from the workload subnet to pass the firewall at 10.50.0.4.",
       "Send 0.0.0.0/0 in rt-workload through the appliance 10.50.0.4.", "Route tables > rt-workload, Routes.",
       "rt-workload has no default route, so traffic goes straight to the internet.", "Add a route with next hop type VirtualAppliance.",
       "Address prefix 0.0.0.0/0, next hop VirtualAppliance 10.50.0.4.",
       [("add_route", {"route_table": "rt-workload", "name": "via-firewall", "prefix": "0.0.0.0/0", "next_hop_type": "VirtualAppliance", "next_hop_ip": "10.50.0.4"})],
       lambda s: check(any(r.get("prefix") == "0.0.0.0/0" and r.get("next_hop_type") == "VirtualAppliance" and r.get("next_hop_ip") == "10.50.0.4"
                           for r in routes(s, "rt-workload")), "there is no default route via 10.50.0.4"))
def _(st):
    st["route_tables"].append({"name": "rt-workload", "resource_group": RG, "routes": []})


@fault("service_endpoint", "vnet storage-accounts",
       "the storage service endpoint is missing", "The ETL subnet must reach storage over the Azure backbone before the firewall can be locked down.",
       "Enable the Microsoft.Storage service endpoint on snet-main of vnet-etl.", "Virtual networks > vnet-etl > Subnets.",
       "The subnet has no service endpoints.", "Update the subnet's service endpoints.", "Service endpoints include Microsoft.Storage.",
       [("update_subnet", {"vnet": "vnet-etl", "subnet": "snet-main", "service_endpoints": ["Microsoft.Storage"]})],
       lambda s: check("Microsoft.Storage" in ((ops.subnet_of(s, "vnet-etl", "snet-main") or {}).get("service_endpoints") or []),
                       "Microsoft.Storage is not enabled on the subnet"))
def _(st):
    net(st, "vnet-etl", 29)


# ═══ resource groups and identity ════════════════════════════════════════════
@fault("rg_new", "resource-groups",
       "the new project has no resource group", "The data platform team cannot deploy: their resource group does not exist.",
       "Create the resource group rg-dataplatform-dev in westeurope.", "Resource groups.", "rg-dataplatform-dev is missing.",
       "Create a resource group.", "Name rg-dataplatform-dev, location westeurope.",
       [("create_resource_group", {"name": "rg-dataplatform-dev", "location": "westeurope"})],
       lambda s: check(any(r.get("name") == "rg-dataplatform-dev" and r.get("location") == "westeurope" for r in s.get("resource_groups") or []),
                       "rg-dataplatform-dev does not exist in westeurope"),
       lambda s: check(any(r.get("name") == RG for r in s.get("resource_groups") or []), f"{RG} was deleted"),
       cli=("az group create -n rg-dataplatform-dev -l westeurope",))
def _(st):
    pass


def holds(s, principal, role):
    return [r for r in s.get("role_assignments") or [] if r.get("principal") == principal and r.get("role") == role]


AUDITOR, ANALYST = "auditor@fixitlab.onmicrosoft.com", "analyst@fixitlab.onmicrosoft.com"


@fault("role_excess", "identity resource-groups",
       "an auditor holds Owner", "Access review: the external auditor has Owner on the production resource group.",
       "Leave the auditor with Reader only on rg-fixitlab-prod.", "Resource group > Access control (IAM).",
       f"{AUDITOR} has the Owner role.", "Remove the Owner assignment and add Reader.",
       f"{AUDITOR} has Reader on the resource group and no Owner or Contributor.",
       [("remove_role_assignment", {"id": "ra-auditor"}),
        ("assign_role", {"principal": AUDITOR, "role": "Reader", "scope": ops.rid_rg(RG)})],
       lambda s: all_of((not holds(s, AUDITOR, "Owner") and not holds(s, AUDITOR, "Contributor"), "the auditor still has write access"),
                        (holds(s, AUDITOR, "Reader"), "the auditor has no Reader role")),
       lambda s: check(holds(s, al.ADMIN, "Owner"), "the administrator lost Owner"))
def _(st):
    st["role_assignments"].append({"id": "ra-auditor", "principal": AUDITOR, "role": "Owner", "scope": ops.rid_rg(RG)})


@fault("role_blob", "identity storage-accounts",
       "the analyst cannot read blobs", "The analyst gets 403 reading the reports account although they can see it in the portal.",
       "Grant the analyst Storage Blob Data Reader on stfixitreports only.", "Storage account stfixitreports > Access control (IAM).",
       f"{ANALYST} has Reader (management plane) but no data-plane role.", "Add a role assignment scoped to the storage account.",
       "Role Storage Blob Data Reader, scope the stfixitreports account (not the subscription).",
       [("assign_role", {"principal": ANALYST, "role": "Storage Blob Data Reader",
                         "scope": ops.rid(RG, "Microsoft.Storage", "storageAccounts", "stfixitreports")})],
       lambda s: check(ops.rbac_check(s, ANALYST, "Microsoft.Storage/storageAccounts/blobServices/containers/blobs/read",
                                      ops.rid(RG, "Microsoft.Storage", "storageAccounts", "stfixitreports"), data=True)[0],
                       "the analyst still cannot read blobs"),
       lambda s: check(all(r["scope"].endswith("stfixitreports") or r["scope"] == ops.rid_rg(RG)
                           for r in s.get("role_assignments") or [] if r.get("principal") == ANALYST),
                       "the analyst was given a role wider than needed"))
def _(st):
    al.add_storage(st, "stfixitreports")
    st["role_assignments"].append({"id": "ra-analyst-reader", "principal": ANALYST, "role": "Reader", "scope": ops.rid_rg(RG)})


DEPLOYER = "sp-release-pipeline"


@fault("kv_policy", "identity",
       "the pipeline cannot read its secret", "The release pipeline fails with Forbidden when it reads from kv-release.",
       "Allow sp-release-pipeline to get and list secrets in kv-release, nothing more.", "Key vaults > kv-release > Access policies.",
       "kv-release uses vault access policies and none exists for sp-release-pipeline.", "Set an access policy.",
       "Secret permissions get and list only.",
       [("kv_set_policy", {"vault": "kv-release", "principal": DEPLOYER, "secret_permissions": "get,list"})],
       lambda s: check(ops.kv_access(s, "kv-release", DEPLOYER, "getSecret")["ok"], "the pipeline still cannot get the secret"),
       lambda s: check(all(set(p.get("secret_permissions") or []) <= {"get", "list"}
                           for p in (ops.kv_of(s, "kv-release") or {}).get("access_policies") or [] if p["principal"] == DEPLOYER),
                       "the pipeline has more secret permissions than get and list"),
       cli=(f"az keyvault set-policy -n kv-release --spn {DEPLOYER} --secret-permissions get list",))
def _(st):
    al.add_keyvault(st, "kv-release", rbac=False, secrets=["signing-key"])


@fault("kv_secret", "identity backup",
       "an application secret is missing", "The mailer logs SecretNotFound for smtp-password in kv-mailer.",
       "Create the secret smtp-password in kv-mailer.", "Key vaults > kv-mailer > Secrets.", "kv-mailer has no secret smtp-password.",
       "Create the secret.", "An enabled secret named smtp-password.",
       [("set_secret", {"vault": "kv-mailer", "name": "smtp-password", "value": "rotate-me"})],
       lambda s: check(any(x.get("name") == "smtp-password" and x.get("enabled", True) for x in (ops.kv_of(s, "kv-mailer") or {}).get("secrets") or []),
                       "smtp-password does not exist in kv-mailer"),
       cli=("az keyvault secret set --vault-name kv-mailer -n smtp-password --value rotate-me",))
def _(st):
    al.add_keyvault(st, "kv-mailer", rbac=True, secrets=[])


# ═══ storage ═════════════════════════════════════════════════════════════════
def sa(s, name):
    return ops.sa_of(s, name) or {}


@fault("sa_public_blob", "storage-accounts identity",
       "anonymous blob access is allowed", "Audit: stfixitscans allows containers to be made public.",
       "Disable anonymous blob access on stfixitscans.", "Storage account stfixitscans > Configuration.",
       "Allow Blob anonymous access is enabled.", "Update the account.", "allow-blob-public-access false.",
       [("update_storage", {"account": "stfixitscans", "allow_blob_public_access": False})],
       lambda s: check(sa(s, "stfixitscans").get("allow_blob_public_access") is False, "anonymous blob access is still allowed"),
       lambda s: check(sa(s, "stfixitscans").get("public_network_access") == "Enabled", "public network access was switched off, which breaks the scanners"),
       cli=(f"az storage account update -g {RG} -n stfixitscans --allow-blob-public-access false",))
def _(st):
    al.add_storage(st, "stfixitscans")["allow_blob_public_access"] = True


@fault("sa_firewall", "storage-accounts backup",
       "the backup account accepts any network", "The backup storage account is reachable from every network.",
       "Set stfixitbackup to deny by default and allow only the office range 198.51.100.0/24.",
       "Storage account stfixitbackup > Networking.", "The default network action of stfixitbackup is Allow.",
       "Change the firewall default action and add an IP rule.", "Default action Deny with IP rule 198.51.100.0/24.",
       [("storage_network_rule", {"account": "stfixitbackup", "ip": OFFICE}),
        ("update_storage", {"account": "stfixitbackup", "network_default_action": "Deny"})],
       lambda s: all_of((sa(s, "stfixitbackup").get("network_default_action") == "Deny", "the default action is still Allow"),
                        (OFFICE in (sa(s, "stfixitbackup").get("ip_rules") or []), "the office range is not allowed")),
       lambda s: check("0.0.0.0/0" not in (sa(s, "stfixitbackup").get("ip_rules") or []), "every address was allowed again"))
def _(st):
    al.add_storage(st, "stfixitbackup")


@fault("sa_sharedkey", "storage-accounts identity",
       "account keys are still accepted", "Security policy requires Microsoft Entra authentication only on stfixitvault.",
       "Disable shared key access on stfixitvault.", "Storage account stfixitvault > Configuration.",
       "Allow storage account key access is enabled.", "Update the account.", "allow-shared-key-access false.",
       [("update_storage", {"account": "stfixitvault", "allow_shared_key_access": False})],
       lambda s: check(sa(s, "stfixitvault").get("allow_shared_key_access") is False, "shared keys are still accepted"))
def _(st):
    al.add_storage(st, "stfixitvault")


@fault("sa_container", "storage-accounts backup",
       "the export container is missing", "The export job fails with ContainerNotFound.",
       "Create the private container exports in stfixitjobs.", "Storage account stfixitjobs > Containers.", "The container exports does not exist.",
       "Create a container.", "Container exports with public access None.",
       [("create_blob_container", {"account": "stfixitjobs", "name": "exports"})],
       lambda s: check(any(c.get("name") == "exports" and str(c.get("public_access")) == "None" for c in sa(s, "stfixitjobs").get("blob_containers") or []),
                       "there is no private container exports"),
       cli=("az storage container create --account-name stfixitjobs -n exports",))
def _(st):
    al.add_storage(st, "stfixitjobs", containers=["incoming"])


# ═══ load balancer and apps ══════════════════════════════════════════════════
@fault("lb_rule", "load-balancer",
       "the load balancer does not forward HTTPS", "lb-shop answers on port 80 but HTTPS connections are refused.",
       "Add a load balancing rule on lb-shop from port 443 to backend port 8443.", "Load balancers > lb-shop > Load balancing rules.",
       "lb-shop only has a rule for port 80.", "Create a load balancing rule.",
       "Frontend port 443, backend port 8443, protocol Tcp.",
       [("create_load_balancer_rule", {"lb": "lb-shop", "rule_name": "https", "frontend_port": 443, "backend_port": 8443, "protocol": "Tcp"})],
       lambda s: check(any(r.get("frontend_port") == 443 and r.get("backend_port") == 8443
                           for lb in s.get("load_balancers") or [] if lb.get("name") == "lb-shop" for r in lb.get("rules") or []),
                       "there is no rule 443 to 8443 on lb-shop"),
       lambda s: check(any(r.get("frontend_port") == 80 for lb in s.get("load_balancers") or [] if lb.get("name") == "lb-shop" for r in lb.get("rules") or []),
                       "the HTTP rule was removed"),
       cli=(f"az network lb rule create -g {RG} --lb-name lb-shop -n https --frontend-port 443 --backend-port 8443 --protocol Tcp",))
def _(st):
    st["load_balancers"].append({"id": "lb-shop", "name": "lb-shop", "resource_group": RG, "location": al.REGION, "sku": "Standard",
                                 "type": "Public", "backend_pool": [], "probes": [],
                                 "rules": [{"name": "http", "frontend_port": 80, "backend_port": 8080, "protocol": "Tcp"}]})


def webapp(st, name, **extra):
    st["web_apps"].append({"id": f"app-{name}", "name": name, "kind": "web", "resource_group": RG, "location": al.REGION, "plan": "asp-prod",
                           "runtime": "NODE|20-lts", "state": "Running", "url": f"https://{name}.azurewebsites.net", "https_only": True,
                           "always_on": True, "container_port": 80, "slots": [{"name": "production", "traffic_pct": 100}],
                           "app_settings": [], **extra})


def app(s, name):
    return ops.app_of(s, name) or {}


@fault("app_https", "load-balancer monitoring",
       "a web app serves plain HTTP", "The booking app accepts unencrypted requests.",
       "Turn on HTTPS only for app-booking.", "App Services > app-booking > Configuration.", "HTTPS Only is off on app-booking.",
       "Update the web app.", "HTTPS only true; the app stays running.",
       [("update_web_app", {"name": "app-booking", "https_only": True})],
       lambda s: check(app(s, "app-booking").get("https_only") is True, "app-booking still accepts HTTP"),
       lambda s: check(app(s, "app-booking").get("state") == "Running", "app-booking is not running"),
       cli=(f"az webapp update -g {RG} -n app-booking --https-only true",))
def _(st):
    webapp(st, "app-booking", https_only=False)


@fault("app_setting", "load-balancer resource-groups",
       "the catalogue app uses the wrong API address", "app-catalogue shows stale prices: it still calls the retired pricing host.",
       "Set PRICING_URL of app-catalogue to https://pricing-v2.fixitlab.internal and keep LOG_LEVEL.",
       "App Services > app-catalogue > Environment variables.", "PRICING_URL points at pricing-v1.",
       "Update the app settings.", "PRICING_URL=https://pricing-v2.fixitlab.internal; LOG_LEVEL unchanged.",
       [("set_app_settings", {"app": "app-catalogue", "settings": {"PRICING_URL": "https://pricing-v2.fixitlab.internal"}})],
       lambda s: check(ops.setting(app(s, "app-catalogue"), "PRICING_URL") == "https://pricing-v2.fixitlab.internal", "PRICING_URL is still wrong"),
       lambda s: check(ops.setting(app(s, "app-catalogue"), "LOG_LEVEL") == "info", "LOG_LEVEL was lost"),
       cli=(f"az webapp config appsettings set -g {RG} -n app-catalogue --settings PRICING_URL=https://pricing-v2.fixitlab.internal",))
def _(st):
    webapp(st, "app-catalogue", app_settings=[{"name": "PRICING_URL", "value": "https://pricing-v1.fixitlab.internal"},
                                             {"name": "LOG_LEVEL", "value": "info"}])


@fault("app_stopped", "virtual-machines load-balancer",
       "the status page is stopped", "status.fixitlab returns 403: the web app is stopped.",
       "Get app-status running again.", "App Services > app-status, Status.", "app-status is in the Stopped state.",
       "Start or restart the app.", "State Running.",
       [("restart_app", {"name": "app-status"})],
       lambda s: check(app(s, "app-status").get("state") == "Running", "app-status is not running"),
       cli=(f"az webapp restart -g {RG} -n app-status",))
def _(st):
    webapp(st, "app-status", state="Stopped")


# ═══ monitoring ══════════════════════════════════════════════════════════════
def alert(st, name, group, *, enabled=True, threshold=80.0, scopes=(), receivers=None, groups=None):
    mon = st["monitor"]
    mon["action_groups"].append({"name": group, "resource_group": RG, "receivers": list(receivers if receivers is not None else
                                 [{"name": "ops", "type": "email", "address": "ops@fixitlab.example", "enabled": True}])})
    mon["alert_rules"].append({"name": name, "resource_group": RG, "enabled": enabled, "metric": "Percentage CPU", "operator": "GreaterThan",
                               "threshold": threshold, "scopes": list(scopes), "action_groups": list(groups if groups is not None else [group]),
                               "severity": 2})


def rule_of(s, name):
    return next((r for r in (s.get("monitor") or {}).get("alert_rules") or [] if r.get("name") == name), {})


@fault("alert_disabled", "monitoring backup",
       "a critical alert is disabled", "A runaway job went unnoticed because its alert rule is switched off.",
       "Enable the alert rule alert-batch-cpu.", "Monitor > Alerts > Alert rules.", "alert-batch-cpu is disabled.",
       "Enable the rule.", "Enabled, with the same threshold and action group.",
       [("update_alert_rule", {"name": "alert-batch-cpu", "enabled": True})],
       lambda s: check(rule_of(s, "alert-batch-cpu").get("enabled") is True, "alert-batch-cpu is still disabled"),
       lambda s: check(float(rule_of(s, "alert-batch-cpu").get("threshold") or 0) == 80.0, "the threshold of alert-batch-cpu changed"))
def _(st):
    alert(st, "alert-batch-cpu", "ag-batch", enabled=False)


@fault("alert_threshold", "monitoring virtual-machines",
       "a CPU alert threshold is impossible", "The API CPU alert has never fired: its threshold cannot be crossed.",
       "Set the threshold of alert-api-cpu to 85.", "Monitor > Alerts > Alert rules > alert-api-cpu.", "The threshold is 150 percent CPU.",
       "Edit the condition of the rule.", "Threshold 85, rule enabled.",
       [("update_alert_rule", {"name": "alert-api-cpu", "threshold": 85})],
       lambda s: check(float(rule_of(s, "alert-api-cpu").get("threshold") or 0) == 85.0 and rule_of(s, "alert-api-cpu").get("enabled"),
                       "alert-api-cpu does not use a threshold of 85"))
def _(st):
    alert(st, "alert-api-cpu", "ag-api", threshold=150.0)


@fault("alert_receiver", "monitoring identity",
       "an action group notifies nobody", "Database alerts fire but no one receives an email.",
       "Add the receiver dba@fixitlab.example to the action group ag-database.", "Monitor > Action groups > ag-database.",
       "ag-database has no receivers.", "Add an email receiver.", "An email receiver with address dba@fixitlab.example.",
       [("update_action_group", {"name": "ag-database", "add_receiver": {"name": "dba", "type": "email", "address": "dba@fixitlab.example"}})],
       lambda s: check(any(r.get("address") == "dba@fixitlab.example" and r.get("enabled", True)
                           for g in s["monitor"]["action_groups"] if g["name"] == "ag-database" for r in g["receivers"]),
                       "ag-database still does not email the DBA address"))
def _(st):
    alert(st, "alert-db-cpu", "ag-database", receivers=[])


@fault("alert_action", "monitoring nsg",
       "an alert has no action group", "The queue worker alert fires silently: it is linked to no action group.",
       "Link the action group ag-worker to alert-worker-cpu.", "Monitor > Alerts > Alert rules > alert-worker-cpu.",
       "alert-worker-cpu has no action group.", "Add the action group to the rule.", "alert-worker-cpu uses ag-worker.",
       [("update_alert_rule", {"name": "alert-worker-cpu", "add_action_groups": ["ag-worker"]})],
       lambda s: check("ag-worker" in (rule_of(s, "alert-worker-cpu").get("action_groups") or []), "alert-worker-cpu still has no action group"))
def _(st):
    alert(st, "alert-worker-cpu", "ag-worker", groups=[])


BY_KEY = catalogue(FAULTS)

# lab series (the word in the slug) -> the faults that teach it; a lab of the series gets two of them
TOPICS = {
    "nsg": ("nsg_ssh", "nsg_https", "nsg_priority", "nsg_assoc"),
    "identity": ("role_excess", "role_blob", "kv_policy", "sa_sharedkey"),
    "storage-accounts": ("sa_public_blob", "sa_firewall", "sa_sharedkey", "sa_container", "role_blob"),
    "vnet": ("peering", "route_blackhole", "route_nva", "service_endpoint"),
    "monitoring": ("alert_disabled", "alert_threshold", "alert_receiver", "alert_action"),
    "managed-disks": ("disk_grow", "disk_attach", "disk_orphan", "disk_snapshot", "disk_restore"),
    "virtual-machines": ("vm_start", "vm_resize", "vm_billing"),
    "backup": ("disk_snapshot", "disk_restore"),
    "load-balancer": ("lb_rule",),
}
