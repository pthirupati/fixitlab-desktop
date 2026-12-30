"""Azure CLI lessons, each on a subscription written for that lesson."""
from __future__ import annotations

from ..lesson_consoles_depth import world
from .track_kit import after, lesson, named, see, task, where

_CONSOLE = "storage-azure"
_SUB = "/subscriptions/3fa85f64-5717-4562-b3fc-2c963f66afa6"


def _is(test, why):
    return where(_CONSOLE, test, why)


def _vm(name, rg, size="Standard_B2s", power="running", ip="10.10.1.4", public=None):
    return {"id": f"vm-{name}", "name": name, "resource_group": rg, "location": "eastus", "size": size,
            "os": "Ubuntu 22.04 LTS", "power_state": power, "provisioning_state": "Succeeded", "private_ip": ip,
            "public_ip": public, "vnet": "vnet-main", "subnet": "snet-app", "nsg": "", "os_disk": f"{name}_OsDisk",
            "data_disks": [], "_transition": None}


def _disk(name, rg, size=30, owner=None, os_disk=False):
    return {"id": f"disk-{name}", "name": name, "resource_group": rg, "size_gb": size, "sku": "Premium_LRS",
            "state": "Attached" if owner else "Unattached", "attached_to": owner, "os_disk": os_disk}


def _pip(name, rg, ip, owner=None):
    return {"id": f"pip-{name}", "name": name, "resource_group": rg, "ip": ip, "sku": "Standard",
            "allocation": "Static", "attached_to": owner}


def _subscription(state: dict, group: str, vms=(), disks=(), pips=(), **more) -> None:
    """Replace the engine's sample subscription with this lesson's resources. Each VM brings its OS disk."""
    state["resource_groups"] = [{"name": group, "location": "eastus", "resources": 0}]
    state["vms"] = list(vms)
    state["disks"] = [_disk(v["os_disk"], v["resource_group"], 30, v["name"], True) for v in vms] + list(disks)
    state["public_ips"] = list(pips)
    for key in ("nsgs", "storage_accounts", "key_vaults", "role_assignments", "load_balancers", "locks", "snapshots", "events"):
        state[key] = []
    state["vnets"] = [{"name": "vnet-main", "resource_group": group, "location": "eastus", "address_space": "10.10.0.0/16",
                       "subnets": [{"name": "snet-app", "address_prefix": "10.10.1.0/24", "nsg": ""}]}]
    state["broken"] = {}
    state["goal"] = {}
    state.update(more)


def _az(slug, level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world, steps, question,
        minutes=20):
    return lesson(slug, "Azure", level, title, summary, simple, analogy, why, words, diagram, parts, failures, real_world,
                  steps, question, minutes=minutes, consoles=((_CONSOLE, f"storage-{slug}"),))


# -- beginner -------------------------------------------------------------------

@world("storage-azure-group-account-container")
def _w_inventory(state):
    _subscription(state, "rg-shop", [_vm("vm-shop01", "rg-shop")], [_disk("disk-old-export", "rg-shop", 64)])


def _account(state):
    return named(state["storage_accounts"], "sttrainmaya01")


INVENTORY = _az(
    "azure-group-account-container", "beginner", "Look around a subscription and make your own corner",
    "List what exists, then create a resource group, a storage account and a container in it.",
    "Everything in Azure lives in a resource group. You first see what is there, then make a group of your own for new things.",
    "A shared office: read the labels on the cupboards before putting up a new shelf.",
    "Resources created in the wrong group are hard to find, bill to the wrong team and get deleted with someone else's work.",
    ["resource group | a folder for related resources", "storage account | the home of blobs, files and queues",
     "container | a folder of blobs inside a storage account", "region | where the hardware is"],
    "flowchart TB\n  sub[\"subscription\"] --> shop[\"rg-shop: existing\"]\n  sub --> mine[\"rg-training: yours\"] --> st[\"storage account\"] --> c[\"container reports\"]",
    ["az group list | shows the folders | working in the wrong one", "account name | globally unique, lower case and digits | create refused",
     "container | groups blobs and their access | everything dumped in one place"],
    ["AccountNameInvalid | capitals or dashes in the name | use 3 to 24 lower case letters and digits",
     "Group not found | a typing slip in -g | list the groups first", "Unexpected cost | resources nobody remembers | one group per purpose"],
    "Teams name groups after the application and environment, so the bill and the cleanup both make sense.",
    (see("look", "See what exists", "List the resource groups, virtual machines and disks.",
         ["az group list", "az vm list", "az disk list"], how="Note which group each thing is in."),
     task("group", "Create your group", "Create the resource group rg-training in westeurope.",
          _is(lambda s: named(s["resource_groups"], "rg-training").get("location") == "westeurope",
              "There is no rg-training group in westeurope yet."),
          ["az group create --name rg-training --location westeurope"], ["az group create takes --name and --location."]),
     task("account", "Create a storage account", "Create sttrainmaya01 in rg-training with the Standard_LRS sku.",
          _is(lambda s: _account(s).get("resource_group") == "rg-training", "sttrainmaya01 is not in rg-training yet."),
          ["az storage account create --name sttrainmaya01 --resource-group rg-training --location westeurope --sku Standard_LRS"],
          ["az storage account create takes --name, --resource-group and --sku."]),
     task("container", "Add a container", "Create the container reports in your account and list it.",
          after(_is(lambda s: named(_account(s).get("blob_containers"), "reports").get("public_access") == "None",
                    "There is no private container called reports in sttrainmaya01 yet."),
                (r"az storage container list", "az storage container list")),
          ["az storage container create --name reports --account-name sttrainmaya01",
           "az storage container list --account-name sttrainmaya01"], ["az storage container create needs --account-name."])),
    ("What happens to the resources when their resource group is deleted?",
     ["They move to another group", "They are deleted with it", "Nothing", "They are only stopped"], 1,
     "A group is a unit of lifetime."))


@world("storage-azure-resize-and-start")
def _w_size(state):
    _subscription(state, "rg-reports", [
        _vm("vm-api01", "rg-reports", ip="10.10.1.5"),
        _vm("vm-report01", "rg-reports", size="Standard_B1s", power="stopped", ip="10.10.1.6"),
    ])


def _report(state):
    return named(state["vms"], "vm-report01")


SIZING = _az(
    "azure-resize-and-start", "beginner", "Give a server more memory and start it",
    "Read a virtual machine's size and power state, resize it, then start it.",
    "A VM's size says how much processor and memory it has. You can change it, then power the machine on.",
    "Swapping a small engine for a bigger one while the car is parked.",
    "A machine that is too small runs out of memory, and one that is off serves nobody.",
    ["size | the vCPU and memory package", "power state | running, stopped or in between", "B series | burstable low cost sizes",
     "resize | move the VM to another size"],
    "flowchart LR\n  off[\"vm-report01: stopped, 1 GiB\"] --> size[\"resize to 8 GiB\"] --> on[\"start\"]",
    ["az vm list | one line per machine | guessing which is off", "az vm show | one machine in detail | missing the size",
     "resize | changes the hardware | a restart you did not plan"],
    ["Size not available | a size the region does not offer | pick another", "Still slow | the wrong resource was short | read metrics first",
     "Unexpected restart | resizing a running VM reboots it | plan the window"],
    "Resizing a stopped machine avoids surprising anyone with a reboot.",
    (see("list", "Read the fleet", "List the machines, then show the reporting one.",
         ["az vm list", "az vm show --resource-group rg-reports --name vm-report01"], how="It is stopped and has the smallest size."),
     task("resize", "Resize it", "Give vm-report01 the size Standard_B2ms while it is stopped.",
          _is(lambda s: _report(s).get("size") == "Standard_B2ms", "vm-report01 is still the old size."),
          ["az vm resize --resource-group rg-reports --name vm-report01 --size Standard_B2ms"],
          ["az vm resize takes --name and --size."]),
     task("start", "Start it", "Start vm-report01.",
          _is(lambda s: _report(s).get("power_state") in ("starting", "running"), "vm-report01 is not starting."),
          ["az vm start --resource-group rg-reports --name vm-report01"], ["az vm start takes --name."]),
     see("confirm", "Confirm", "List the machines again.", ["az vm list"], how="Starting becomes running after a few seconds.")),
    ("What does resizing a running VM usually cost you?",
     ["Its disks", "A restart", "Its name", "Nothing at all"], 1, "The machine reboots onto the new size."))


# -- intermediate ---------------------------------------------------------------

@world("storage-azure-data-disk-swap")
def _w_disks(state):
    db = _vm("vm-db01", "rg-data", size="Standard_D2s_v5")
    db["data_disks"] = ["disk-db-old"]
    _subscription(state, "rg-data", [db], [_disk("disk-db-old", "rg-data", 64, "vm-db01")])


def _d(state, name):
    return named(state["disks"], name)


DISKS = _az(
    "azure-data-disk-swap", "intermediate", "Replace a data disk that is too small",
    "Create a larger managed disk, attach it to a database server and detach the old one.",
    "Managed disks live apart from the machine, so you can plug a new one in and unplug the old one.",
    "Adding a bigger drive to a computer before taking the small one out.",
    "A full data disk stops a database; the replacement has to be in place before the old one leaves.",
    ["managed disk | a virtual drive Azure looks after", "attach | connect a disk to a VM", "detach | disconnect, keeping the data",
     "LUN | the slot a data disk sits in"],
    "flowchart LR\n  vm[\"vm-db01\"] --- old[\"disk-db-old 64 GiB\"]\n  vm --- new[\"disk-db-data 256 GiB\"]",
    ["disk create | a new empty drive | the wrong size or tier", "attach | the guest sees a new device | forgetting to format and mount",
     "detach | frees the old drive | removing it before copying data"],
    ["Already attached | a disk has one owner | detach it first", "Not visible in the guest | not formatted or mounted | prepare it inside Linux",
     "Still billed | a detached disk costs money | delete it after verification"],
    "Keep the old disk for an agreed period before deleting it: it is the way back.",
    (see("look", "See the disks", "List the disks and who holds them.", ["az disk list"], how="disk-db-old is 64 GiB."),
     task("create", "Create the bigger disk", "Create disk-db-data with 256 GiB.",
          _is(lambda s: str(_d(s, "disk-db-data").get("size_gb")) == "256", "There is no 256 GiB disk called disk-db-data yet."),
          ["az disk create --resource-group rg-data --name disk-db-data --size-gb 256 --sku Premium_LRS"],
          ["az disk create takes --name and --size-gb."]),
     task("attach", "Attach it", "Attach disk-db-data to vm-db01.",
          _is(lambda s: _d(s, "disk-db-data").get("attached_to") == "vm-db01", "disk-db-data is not attached to vm-db01."),
          ["az vm disk attach --resource-group rg-data --vm-name vm-db01 --name disk-db-data"],
          ["az vm disk attach takes --vm-name and --name."]),
     task("detach", "Detach the old disk", "Detach disk-db-old, then list the disks to check.",
          after(_is(lambda s: _d(s, "disk-db-old").get("state") == "Unattached" and _d(s, "disk-db-data").get("attached_to") == "vm-db01",
                    "The old disk should be detached and the new one attached."), (r"az disk list", "az disk list")),
          ["az vm disk detach --resource-group rg-data --vm-name vm-db01 --name disk-db-old", "az disk list"],
          ["az vm disk detach takes --vm-name and --name."])),
    ("What happens to the data on a disk you detach?",
     ["It is erased", "It stays on the disk", "It moves to the OS disk", "It is emailed to you"], 1,
     "Detaching only removes the connection."))


def _rule(name, priority, access, port, source):
    return {"name": name, "priority": priority, "direction": "Inbound", "access": access, "protocol": "Tcp",
            "source": source, "destination_port": port}


@world("storage-azure-rule-priority")
def _w_priority(state):
    _subscription(state, "rg-api", [_vm("vm-api01", "rg-api")])
    state["vms"][0]["nsg"] = "nsg-api"
    state["nsgs"] = [{"id": "nsg-api-1", "name": "nsg-api", "resource_group": "rg-api", "location": "eastus",
                      "attached_to": ["snet-app"], "rules": [
                          _rule("AllowOfficeAdmin", 100, "Allow", "22", "198.51.100.0/24"),
                          _rule("TempBlockDuringTest", 200, "Deny", "443", "*"),
                          _rule("AllowHTTPS", 300, "Allow", "443", "*")]}]


def _rules(state):
    return named(state["nsgs"], "nsg-api").get("rules") or []


PRIORITY = _az(
    "azure-rule-priority", "intermediate", "Find the rule that wins",
    "Read NSG rules in priority order, remove a leftover deny and open a health probe port narrowly.",
    "A network security group checks rules from the lowest number up and stops at the first match.",
    "A doorman reading a list from the top and obeying the first line that fits.",
    "An allow rule does nothing when a deny with a lower number already answered.",
    ["NSG | the firewall rules of a subnet or network card", "priority | lower numbers are checked first",
     "source prefix | who the rule applies to", "destination port | the service being reached"],
    "flowchart LR\n  p[\"packet to 443\"] --> a[\"200 Deny\"] -.-> b[\"300 Allow, never reached\"]",
    ["priority | decides the winner | a correct rule that never applies", "source | limits who | open to the whole internet",
     "temporary rules | should be removed | an outage weeks later"],
    ["Allow rule has no effect | a lower numbered deny | read the whole list", "Probe fails | its port is not allowed | allow it from the probe network",
     "Priority in use | two rules need different numbers | leave gaps"],
    "Teams number rules in steps of ten or a hundred so there is room to insert one.",
    (see("read", "Read the rules", "List the rules of nsg-api.",
         ["az network nsg rule list --resource-group rg-api --nsg-name nsg-api"], how="Compare the two rules for port 443."),
     task("remove", "Remove the leftover", "Delete the rule that stops HTTPS.",
          _is(lambda s: [r["name"] for r in _rules(s) if r["name"] in ("TempBlockDuringTest", "AllowHTTPS")] == ["AllowHTTPS"],
              "HTTPS is still blocked, or the allow rule is gone."),
          ["az network nsg rule delete --resource-group rg-api --nsg-name nsg-api --name TempBlockDuringTest"],
          ["az network nsg rule delete takes --nsg-name and --name."]),
     task("probe", "Allow the health probe", "Add AllowHealth: priority 310, TCP 8080, from 10.20.0.0/24 only.",
          _is(lambda s: any(r.get("source") == "10.20.0.0/24" and r.get("destination_port") == "8080"
                            and r.get("access") == "Allow" for r in _rules(s)),
              "No rule allows TCP 8080 from 10.20.0.0/24."),
          ["az network nsg rule create --resource-group rg-api --nsg-name nsg-api --name AllowHealth --priority 310 "
           "--direction Inbound --access Allow --protocol Tcp --source-address-prefixes 10.20.0.0/24 --destination-port-ranges 8080"],
          ["Use --source-address-prefixes and --destination-port-ranges."]),
     see("verify", "Read them again", "List the rules once more.",
         ["az network nsg rule list --resource-group rg-api --nsg-name nsg-api"], how="443 is now answered by AllowHTTPS.")),
    ("Rule A denies at priority 200 and rule B allows the same traffic at 300. What happens?",
     ["Allowed", "Denied", "Both apply at random", "It depends on the VM"], 1, "The first match, at 200, decides."))


# -- advanced -------------------------------------------------------------------

def _grant(rid, who, role, scope):
    return {"id": rid, "principal": who, "role": role, "scope": scope}


@world("storage-azure-least-privilege")
def _w_rbac(state):
    _subscription(state, "rg-app", [_vm("vm-app01", "rg-app")])
    state["role_assignments"] = [
        _grant("ra-admin", "admin@fixitlab.onmicrosoft.com", "Owner", _SUB),
        _grant("ra-contractor", "contractor@example.com", "Owner", _SUB),
        _grant("ra-pipeline", "deploy-pipeline", "Contributor", _SUB),
    ]


def _roles(state, who):
    return sorted((r["role"], r["scope"]) for r in state["role_assignments"] if r["principal"] == who)


RBAC = _az(
    "azure-least-privilege", "advanced", "Cut broad access down to what is needed",
    "Review role assignments and replace subscription-wide grants with group-scoped ones.",
    "Who can do what, and where, is written as role assignments. Narrow scope and a weak role limit the damage a mistake can do.",
    "A visitor gets a badge for one room, not the master key.",
    "A leaked pipeline or contractor account with rights on the whole subscription can remove everything.",
    ["principal | the user, group or application", "role | a set of allowed actions", "scope | where the role applies",
     "least privilege | only what the job needs"],
    "flowchart TB\n  sub[\"subscription\"] --> rg[\"rg-app\"]\n  c[\"contractor: Reader\"] --> rg\n  p[\"pipeline: Contributor\"] --> rg",
    ["Owner | changes anything and grants access | one account owns everything", "Contributor | changes but cannot grant access | still wide at subscription scope",
     "Reader | looks only | none, the safe default"],
    ["AuthorizationFailed after the change | the job needs more | add the specific role at the narrow scope",
     "Access lingers | tokens are cached | wait or sign in again", "Nobody can grant access | last Owner removed | keep a named break glass owner"],
    "Access reviews remove what was granted for a project that has ended.",
    (see("review", "Review the grants", "List every role assignment.", ["az role assignment list"],
         how="The Id column is what you delete by."),
     task("contractor", "Demote the contractor",
          "Remove the contractor's Owner grant and give contractor@example.com Reader on rg-app only.",
          _is(lambda s: _roles(s, "contractor@example.com") == [("Reader", f"{_SUB}/resourceGroups/rg-app")],
              "The contractor should have exactly one grant: Reader on rg-app."),
          ["az role assignment delete --ids ra-contractor",
           f"az role assignment create --assignee contractor@example.com --role Reader --scope {_SUB}/resourceGroups/rg-app"],
          ["Delete by --ids, then create with --assignee, --role and --scope."]),
     task("pipeline", "Narrow the pipeline", "Give deploy-pipeline Contributor on rg-app instead of the subscription, then list the grants.",
          after(_is(lambda s: _roles(s, "deploy-pipeline") == [("Contributor", f"{_SUB}/resourceGroups/rg-app")]
                    and _roles(s, "admin@fixitlab.onmicrosoft.com") == [("Owner", _SUB)],
                    "The pipeline should be Contributor on rg-app only, with the administrator unchanged."),
                (r"az role assignment list", "az role assignment list")),
          [f"az role assignment create --assignee deploy-pipeline --role Contributor --scope {_SUB}/resourceGroups/rg-app",
           "az role assignment delete --ids ra-pipeline", "az role assignment list"],
          ["Add the narrow grant before removing the wide one."])),
    ("Why add the narrow grant before deleting the wide one?",
     ["It is faster", "The pipeline never loses access in between", "Azure requires it", "It costs less"], 1,
     "There is no gap in which deployments fail."))


@world("storage-azure-vault-rotation")
def _w_vault(state):
    _subscription(state, "rg-shop", [_vm("vm-shop01", "rg-shop")])
    state["key_vaults"] = [{"id": "kv-shop-1", "name": "kv-shop", "resource_group": "rg-shop", "location": "eastus",
                            "sku": "standard",
                            "secrets": [{"name": "payment-api-key", "enabled": True, "content_type": "text"},
                                        {"name": "db-password", "enabled": True, "content_type": "password"}],
                            "certificates": [{"name": "shop-tls", "enabled": True, "expires": "2027-01-15"}]}]


def _kv(state, kind, name):
    return named(named(state["key_vaults"], "kv-shop").get(kind), name)


VAULT = _az(
    "azure-vault-rotation", "advanced", "Rotate what is about to expire",
    "Find a certificate near its expiry, import the renewal and rotate an API key in Key Vault.",
    "A key vault holds passwords and certificates so applications never carry them in their code.",
    "A locked key cabinet with a date tag on every key.",
    "An expired certificate takes a site down on a date everyone could have seen coming.",
    ["secret | a stored password or key", "certificate | proves a server's identity and expires",
     "version | each new value keeps the old one behind it", "rotation | replacing a credential on purpose"],
    "flowchart LR\n  app[\"shop app\"] --> kv[\"kv-shop\"] --> s[\"payment-api-key\"]\n  kv --> c[\"shop-tls\"]",
    ["expiry date | the deadline | an outage at midnight", "new version | apps that read the latest pick it up | a pinned old version",
     "naming | the app finds it by name | a new name nobody reads"],
    ["App still uses the old key | value cached | restart or refresh it", "Forbidden | no data role on the vault | grant the narrow one",
     "Renewal forgotten | no alert | alert well before expiry"],
    "Good teams alert thirty days ahead and test the renewed certificate before the old one lapses.",
    (see("look", "Check the dates", "List the certificates and secrets of kv-shop.",
         ["az keyvault certificate list --vault-name kv-shop", "az keyvault secret list --vault-name kv-shop"],
         how="Look at the Expires column."),
     task("cert", "Import the renewal", "Import shop-tls.pfx as a new version of shop-tls.",
          _is(lambda s: _kv(s, "certificates", "shop-tls").get("expires", "") > "2027-06", "shop-tls still expires in January."),
          ["az keyvault certificate import --vault-name kv-shop --name shop-tls --file shop-tls.pfx"],
          ["Keep the same certificate name so the application finds it."]),
     task("key", "Rotate the API key", "Set a new value for payment-api-key.",
          _is(lambda s: bool(_kv(s, "secrets", "payment-api-key").get("updated")), "payment-api-key has no new value."),
          ["az keyvault secret set --vault-name kv-shop --name payment-api-key --value pk-rotated-2027"],
          ["az keyvault secret set takes --vault-name, --name and --value."]),
     see("confirm", "Confirm the dates", "List the certificates again.",
         ["az keyvault certificate list --vault-name kv-shop"], how="The expiry has moved forward.")),
    ("Why keep the same name when renewing a certificate?",
     ["Names are free", "The application that reads it keeps working", "Azure forbids new names", "It avoids encryption"], 1,
     "Consumers look the certificate up by name."))


# -- production -----------------------------------------------------------------

@world("storage-azure-retire-server")
def _w_retire(state):
    _subscription(state, "rg-apps", [_vm("vm-legacy01", "rg-apps", public="20.50.1.7"), _vm("vm-portal01", "rg-apps", ip="10.10.1.9")],
                  pips=[_pip("pip-legacy01", "rg-apps", "20.50.1.7", "vm-legacy01")])
    state["locks"] = [{"name": "keep-legacy", "level": "CanNotDelete", "resource_group": "rg-apps", "resource": "vm-legacy01"}]


def _snap_of(state, disk):
    return any(s.get("source_disk") == disk for s in state.get("snapshots") or [])


RETIRE = _az(
    "azure-retire-server", "production", "Retire a server without leaving anything behind",
    "Copy the disk, deal with a delete lock on purpose, remove the server and clean up its leftovers.",
    "Deleting a VM does not delete everything that came with it. Its disk and public address stay and keep costing money.",
    "Moving out: take a copy of the papers, unlock the door properly, then empty every cupboard.",
    "Leftover disks hold old data and leftover addresses keep a bill and an exposed name alive.",
    ["decommission | remove a system for good", "delete lock | refuses deletion until removed", "orphan | a resource whose owner is gone",
     "snapshot | a point in time copy of a disk"],
    "flowchart LR\n  snap[\"snapshot\"] --> unlock[\"remove lock\"] --> del[\"delete VM\"] --> clean[\"delete disk and address\"]",
    ["lock | a deliberate speed bump | removed without asking why", "snapshot | the way back | none when someone needs a file",
     "cleanup | disk and address | a bill for a server that is gone"],
    ["ScopeLocked | a lock covers it | confirm with the owner, then remove that lock", "Disk will not delete | still attached | delete the VM first",
     "Wrong server removed | similar names | read the name back before every delete"],
    "The change ticket names the server, the snapshot and who approved removing the lock.",
    (see("inventory", "Know what belongs to it", "List the machines, disks, addresses and locks.",
         ["az vm list", "az disk list", "az network public-ip list", "az lock list --resource-group rg-apps"],
         how="vm-legacy01 is retiring; vm-portal01 is not."),
     task("snap", "Copy the disk", "Snapshot vm-legacy01_OsDisk as snap-legacy-final.",
          _is(lambda s: _snap_of(s, "vm-legacy01_OsDisk"), "There is no snapshot of vm-legacy01_OsDisk."),
          ["az snapshot create --resource-group rg-apps --name snap-legacy-final --source vm-legacy01_OsDisk"],
          ["az snapshot create takes --name and --source."]),
     see("refused", "Meet the lock", "Try to delete the server and read the refusal.",
         ["az vm delete --resource-group rg-apps --name vm-legacy01 --yes"], how="The message names the lock.", ok_codes=(1,)),
     task("delete", "Unlock and delete", "Remove that lock and delete vm-legacy01.",
          _is(lambda s: not named(s["vms"], "vm-legacy01") and bool(named(s["vms"], "vm-portal01")) and _snap_of(s, "vm-legacy01_OsDisk"),
              "vm-legacy01 should be gone, vm-portal01 kept and the snapshot present."),
          ["az lock delete --name keep-legacy --resource-group rg-apps",
           "az vm delete --resource-group rg-apps --name vm-legacy01 --yes"], ["az lock delete, then az vm delete."]),
     task("clean", "Remove the leftovers", "Delete the old OS disk and the public address.",
          _is(lambda s: not named(s["disks"], "vm-legacy01_OsDisk") and not named(s["public_ips"], "pip-legacy01")
              and not named(s["vms"], "vm-legacy01") and _snap_of(s, "vm-legacy01_OsDisk"),
              "The disk or the address of the old server is still there."),
          ["az disk delete --resource-group rg-apps --name vm-legacy01_OsDisk --yes",
           "az network public-ip delete --resource-group rg-apps --name pip-legacy01"],
          ["Disk and public address are deleted separately."])),
    ("What is left after deleting an Azure VM in this way?",
     ["Nothing", "Its disks and public address can remain", "Only its name", "A stopped VM"], 1,
     "They are separate resources with their own lifetime."), minutes=25)


@world("storage-azure-cost-cleanup")
def _w_cost(state):
    _subscription(
        state, "rg-mixed",
        [_vm("vm-prod01", "rg-mixed"), _vm("vm-test01", "rg-mixed", size="Standard_D8s_v5", ip="10.10.1.20"),
         _vm("vm-test02", "rg-mixed", size="Standard_D4s_v5", ip="10.10.1.21")],
        [_disk("disk-migration-2025", "rg-mixed", 512)],
        [_pip("pip-unused", "rg-mixed", "20.60.2.9")])


COST = _az(
    "azure-cost-cleanup", "production", "Cut waste without cutting production",
    "Switch off test machines, delete an address nobody uses and archive a large forgotten disk.",
    "A cloud bill grows from things left running or left behind. You find them, keep what matters and remove the rest.",
    "Turning off lights in empty rooms, not in the operating theatre.",
    "Careless cleanup takes production down; no cleanup burns the budget every month.",
    ["deallocate | stop a VM and release its compute charge", "unattached disk | billed although nothing uses it",
     "snapshot | a cheaper copy of a disk", "tag | a label that says who owns a resource"],
    "flowchart TB\n  prod[\"vm-prod01: keep\"]\n  test[\"test VMs: deallocate\"]\n  disk[\"old disk: snapshot then delete\"]\n  ip[\"unused address: delete\"]",
    ["inventory | what exists and who uses it | deleting on a guess", "deallocate | reversible saving | the guest OS was only shut down",
     "snapshot before delete | reversible cleanup | data gone for good"],
    ["Still billed for compute | stopped but not deallocated | use az vm deallocate", "Someone needed it | no owner recorded | snapshot first and announce",
     "Bill unchanged | the big item was missed | sort by size and type"],
    "Schedules that deallocate test machines at night save money without anyone remembering.",
    (see("inventory", "Find the waste", "List machines, disks and addresses.",
         ["az vm list", "az disk list", "az network public-ip list"], how="Look for test names, Unattached and an empty owner."),
     task("test", "Deallocate the test machines", "Deallocate vm-test01 and vm-test02, leaving production running.",
          _is(lambda s: all(named(s["vms"], n).get("power_state") in ("stopping", "stopped") for n in ("vm-test01", "vm-test02"))
              and named(s["vms"], "vm-prod01").get("power_state") == "running",
              "Both test machines should be off and vm-prod01 running."),
          ["az vm deallocate --resource-group rg-mixed --name vm-test01",
           "az vm deallocate --resource-group rg-mixed --name vm-test02"], ["az vm deallocate takes --name."]),
     task("disk", "Archive the forgotten disk", "Snapshot disk-migration-2025, then delete the disk.",
          _is(lambda s: _snap_of(s, "disk-migration-2025") and not named(s["disks"], "disk-migration-2025"),
              "The disk should be gone with a snapshot of it kept."),
          ["az snapshot create --resource-group rg-mixed --name snap-migration-2025 --source disk-migration-2025",
           "az disk delete --resource-group rg-mixed --name disk-migration-2025 --yes"], ["Snapshot first, then az disk delete."]),
     task("ip", "Release the unused address", "Delete pip-unused and list the addresses to check.",
          after(_is(lambda s: not named(s["public_ips"], "pip-unused"), "pip-unused still exists."),
                (r"az network public-ip list", "az network public-ip list")),
          ["az network public-ip delete --resource-group rg-mixed --name pip-unused",
           "az network public-ip list"], ["az network public-ip delete takes --name."])),
    ("Which command releases the compute charge of an idle VM?",
     ["az vm restart", "az vm deallocate", "shutdown inside the guest", "az vm show"], 1,
     "A shutdown from inside the guest leaves the hardware allocated."), minutes=25)


ANSWER_ONLY: tuple = ()
LESSONS = (INVENTORY, SIZING, DISKS, PRIORITY, RBAC, VAULT, RETIRE, COST)
