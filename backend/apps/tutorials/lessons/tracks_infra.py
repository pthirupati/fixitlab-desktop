"""Track lessons: Windows, VMware, OpenStack, bare metal, datacenter, NetApp, Dell EMC and Commvault.

All of these run on simulated products and hardware.
"""
from __future__ import annotations

from .track_kit import after, both, files, has_text, holds, lesson, named, see, task, where
from .util import all_tasks, no_setup

_DC = "DC=corp,DC=fixitlab,DC=local"

# =========================================================================== Windows
WIN_ADV = lesson(
    "windows-rdp-firewall", "Windows", "advanced", "RDP is blocked: find every layer",
    "Test the connection, then repair the service setting and the firewall rules without opening RDP to everyone.",
    "Remote Desktop needs the feature on, a firewall rule that allows it and no rule that blocks it. A block always wins.",
    "A guest list, a locked door and a do-not-admit note: all three must be right.",
    "Opening the port to the whole world to make it work is how servers get broken into.",
    ["RDP | remote desktop on TCP 3389", "inbound rule | what may connect in", "block precedence | a block rule beats an allow rule", "scope | which source addresses a rule covers"],
    "flowchart LR\n  admin[\"ADMIN-WS01\"] --> fw[\"firewall rules\"] --> svc[\"Remote Desktop\"] --> srv[\"WIN-SRV-APP01\"]\n  gpo[\"policy\"] --> fw",
    ["fDenyTSConnections | turns RDP off in the registry | the port never listens", "allow rule | admits the management subnet | connection times out",
     "block rule | overrides allows | the allow looks ignored"],
    ["Timeout on 3389 | Test-NetConnection | walk service, rules, scope", "Allow rule exists but fails | look for a block rule | remove the temporary block",
     "Works from anywhere | RemoteAddress Any | restrict to the management subnet"],
    "Temporary firewall rules need an owner and an end date.",
    (see("test", "Reproduce", "Test from the admin workstation.",
         ["Invoke-Command -ComputerName ADMIN-WS01 -ScriptBlock { Test-NetConnection -ComputerName WIN-SRV-APP01 -Port 3389 }",
          "Get-NetFirewallRule -DisplayGroup 'Remote Desktop'"], how="TcpTestSucceeded is False."),
     task("fix", "Repair and scope it", "Enable RDP, remove the block, enable the allow rule and limit it to 10.0.2.0/24.", all_tasks("windows"),
          [r"Set-ItemProperty -Path 'HKLM:\System\CurrentControlSet\Control\Terminal Server' -Name fDenyTSConnections -Value 0",
           "Remove-NetFirewallRule -DisplayName 'TEMP pentest - block RDP from management'",
           "Enable-NetFirewallRule -DisplayName 'Remote Desktop - User Mode (TCP-In)'",
           "Set-NetFirewallRule -DisplayName 'Remote Desktop - User Mode (TCP-In)' -RemoteAddress 10.0.2.0/24"],
          ["fDenyTSConnections must be 0.", "A block rule beats every allow.", "Scope with -RemoteAddress."]),
     see("retest", "Test again", "Prove it from the client.",
         ["Invoke-Command -ComputerName ADMIN-WS01 -ScriptBlock { Test-NetConnection -ComputerName WIN-SRV-APP01 -Port 3389 }"],
         how="TcpTestSucceeded is True.")),
    ("An allow and a block rule both match. Which applies?",
     ["Allow", "Block", "The newer one", "Neither"], 1, "Explicit block rules take precedence."),
    setup=no_setup, consoles=(("windows", "win-firewall-rdp-blocked"),))


WIN_PROD = lesson(
    "windows-gpo-precedence", "Windows", "production", "The wrong Group Policy wins",
    "Read inheritance, enforce the security baseline and fix link order for the server patch ring.",
    "Several policies can set the same thing. Where they are linked and in what order decides the winner.",
    "Stacked transparencies: what is on top is what you read.",
    "A baseline silently overridden in one unit leaves those servers unprotected while reports say compliant.",
    ["GPO | a set of settings", "link order | priority among links on one unit, 1 is highest", "enforced | cannot be overridden below", "OU | a folder of directory objects"],
    "flowchart TB\n  dom[\"domain links\"] --> ou[\"OU Servers links\"] --> host[\"FS01\"]\n  enf[\"Enforced baseline\"] --> host",
    ["inheritance | parent policy flows down | every unit configured by hand", "link order | settles conflicts | the old ring applies", "enforced | protects the baseline | a child unit weakens security"],
    ["Setting not applied | Get-GPInheritance | check order and enforcement", "Change not visible | gpupdate | refresh the computer",
     "Too much enforced | hard to reason about | enforce only the baseline"],
    "Policy changes go to a pilot unit first.",
    (see("read", "Read inheritance", "See what applies to the server unit.", [f"Get-GPInheritance -Target 'OU=Servers,{_DC}'"],
         how="Note link order and Enforced."),
     task("fix", "Fix precedence", "Enforce the baseline at the domain and make the Prod patch ring link order 1.", all_tasks("windows"),
          [f"Set-GPLink -Name 'Corp Security Baseline' -Target '{_DC}' -Enforced Yes",
           f"Set-GPLink -Name 'Patch Ring - Prod' -Target 'OU=Servers,{_DC}' -Order 1", "Invoke-GPUpdate -Computer FS01 -Force"],
          ["Set-GPLink -Enforced Yes on the baseline.", "Set-GPLink -Order 1 on the Prod ring, then update the server."]),
     see("again", "Confirm", "Read inheritance again.", [f"Get-GPInheritance -Target 'OU=Servers,{_DC}'"], how="Prod is first and the baseline is enforced.")),
    ("Link order 1 means what?",
     ["Lowest priority", "Highest priority among links on that unit", "Applied only once", "Disabled"], 1, "It is processed last, so it wins."),
    setup=no_setup, consoles=(("windows", "win-gpo-precedence-link-order"),))


# =========================================================================== VMware
def _on_host(vm_name, host_suffix):
    def test(state):
        hosts = {h["id"]: h["name"] for h in state["hosts"]}
        return hosts.get(named(state["vms"], vm_name).get("host_id"), "").startswith(host_suffix)
    return test


VMW_ADV = lesson(
    "vmware-placement-and-snapshots", "VMware", "advanced", "Separate tiers across hosts and snapshot before change",
    "Check cluster protection, move one tier so a host failure cannot take both, and take a change snapshot.",
    "A cluster keeps running when a host dies, but only if the copies you depend on are not all on that host.",
    "Not keeping the spare key on the same ring as the key.",
    "HA restarts VMs after a failure; it does not stop two halves of a service failing together.",
    ["HA | restarts VMs on another host", "DRS | balances load", "vMotion | moves a running VM", "snapshot | point-in-time state, not a backup"],
    "flowchart LR\n  subgraph esxi-01\n    web[\"web-prod-01\"]\n  end\n  subgraph esxi-02\n    api[\"api-prod-01\"]\n  end\n  vc[\"vCenter\"] --> esxi-01\n  vc --> esxi-02",
    ["HA | recovery after host loss | VMs stay down", "placement | avoids a shared failure | one host outage stops the service", "snapshot | quick way back | a change cannot be undone"],
    ["Both tiers on one host | list placement | migrate one, add an anti-affinity rule", "Migration refused | host state and resources | choose a host in the cluster",
     "Datastore filling | old snapshots | delete after the change"],
    "Delete change snapshots within a day or two. `vc` is this lesson's stand-in for the vSphere Client buttons, not a VMware command line.",
    (see("look", "See placement", "List where each VM runs.", ["vc vm placement"], how="web and api share a host."),
     task("separate", "Separate the tiers", "Move api-prod-01 to esxi-02.fixitlab.local.",
          where("vsphere", _on_host("api-prod-01", "esxi-02"), "api-prod-01 is still with the web server."),
          ["vc vm migrate api-prod-01 esxi-02.fixitlab.local"], ["vc vm migrate VM HOST"]),
     task("snap", "Snapshot before the change", "Snapshot web-prod-01 as pre-change.",
          where("vsphere", lambda s: "pre-change" in str(named(s["vms"], "web-prod-01")) or "pre-change" in str(s.get("snapshots")), "No pre-change snapshot yet."),
          ["vc vm snapshot web-prod-01 pre-change"], ["vc vm snapshot VM NAME"]),
     see("verify", "Verify placement", "List again.", ["vc vm placement"], how="The two tiers are on different hosts.")),
    ("Is a snapshot a backup?",
     ["Yes", "No, it depends on the original disks", "Only for Linux", "Only if large"], 1, "Losing the datastore loses both."),
    setup=no_setup, consoles=(("vsphere", "vm-snapshot-chain-long"),))


VMW_PROD = lesson(
    "vmware-host-maintenance", "VMware", "production", "Empty a host and put it into maintenance",
    "Move every VM off esxi-01 while it keeps running, then enter maintenance mode.",
    "Before repairing a host you move its VMs elsewhere, live, so users notice nothing.",
    "Moving passengers to another carriage before the old one goes to the workshop.",
    "Rebooting a host with VMs on it is an outage you caused.",
    ["maintenance mode | the host takes no new VMs", "evacuation | moving its VMs away", "capacity | room left on the other hosts"],
    "flowchart LR\n  h1[\"esxi-01: drain\"] -->|vMotion| h2[\"esxi-02\"]\n  vc[\"vCenter\"] --> h1\n  vc --> h2",
    ["capacity check | the target must fit the load | overcommitted survivor", "vMotion | moves without downtime | VMs must be powered off",
     "maintenance mode | stops new placement | VMs land on the host being repaired"],
    ["Maintenance never completes | VMs still on the host | migrate or power off", "vMotion fails | network and CPU compatibility | fix before the window",
     "Other host overloaded | usage | postpone or add capacity"],
    "State the rollback: exit maintenance mode and move VMs back. `vc` is this lesson's stand-in for the vSphere Client buttons, not a VMware command line.",
    (see("look", "Plan", "See what runs where.", ["vc vm placement"], how="Two VMs are on esxi-01."),
     task("drain", "Evacuate esxi-01", "Move web-prod-01 and api-prod-01 to esxi-02.",
          where("vsphere", lambda s: _on_host("web-prod-01", "esxi-02")(s) and _on_host("api-prod-01", "esxi-02")(s), "VMs are still on esxi-01."),
          ["vc vm migrate web-prod-01 esxi-02.fixitlab.local", "vc vm migrate api-prod-01 esxi-02.fixitlab.local"], ["One migrate per VM."]),
     task("maint", "Enter maintenance", "Put esxi-01 into maintenance mode.",
          where("vsphere", lambda s: bool(named(s["hosts"], "esxi-01.fixitlab.local").get("maintenance")), "The host is not in maintenance."),
          ["vc host enter-maintenance esxi-01.fixitlab.local"], ["vc host enter-maintenance HOST"]),
     see("verify", "Verify", "Confirm the placement.", ["vc vm placement"], how="Nothing is left on esxi-01.")),
    ("Why check capacity before evacuating?",
     ["Licensing", "The remaining hosts must run everything", "To speed up reboot", "It is not needed"], 1, "Otherwise maintenance causes an outage."),
    setup=no_setup, consoles=(("vsphere", "vm-snapshot-chain-long"),))


# =========================================================================== OpenStack
OS_ADV = lesson(
    "openstack-tenant-network", "OpenStack", "advanced", "Build a routed tenant network and boot on it",
    "Create a network, subnet, router and security group, then launch a server attached to them.",
    "A tenant gets private networks of its own. A router with an external gateway connects them outward.",
    "Wiring a new office floor and connecting it to the street through one reception.",
    "Every new application environment in OpenStack starts with these objects.",
    ["network | a layer 2 segment", "subnet | its address range", "router | connects networks", "security group | the firewall on a port"],
    "flowchart LR\n  vm[\"app-01\"] --> net[\"app-net 192.168.50.0/24\"] --> r[\"app-router\"] --> pub[\"public\"]\n  sg[\"app-sg\"] --- vm",
    ["subnet | gives addresses | the server gets no IP", "router interface | a path out | no route off the network", "security group | allowed traffic | everything or nothing reaches it"],
    ["Server has no address | openstack subnet list | add a subnet", "No outside access | router gateway and interface | set both",
     "Quota exceeded | openstack quota show | free unused resources"],
    "Infrastructure code creates exactly these objects in this order.",
    (task("net", "Create the network", "Create app-net with subnet app-subnet 192.168.50.0/24.",
          both(holds("openstack", "networks", "app-net"), holds("openstack", "networks", "app-subnet")),
          ["openstack network create app-net", "openstack subnet create --network app-net --subnet-range 192.168.50.0/24 app-subnet"],
          ["network create, then subnet create --network --subnet-range."]),
     task("router", "Route it", "Create app-router, give it the public gateway and attach the subnet.", holds("openstack", "routers", "app-router"),
          ["openstack router create app-router", "openstack router set --external-gateway public app-router",
           "openstack router add subnet app-router app-subnet"], ["router create, router set --external-gateway, router add subnet."]),
     task("boot", "Launch the server", "Create app-sg and boot app-01 on the new network.", holds("openstack", "instances", "app-01"),
          ["openstack server delete tmp-bench-1", "openstack security group create app-sg",
           "openstack server create --flavor m1.small --image ubuntu-22.04 --network app-net --security-group app-sg --key-name lab-key app-01"],
          ["The project is at its core quota: tmp-bench-1 is a finished benchmark you can delete.", "security group create, then server create with --network and --security-group."]),
     see("show", "Verify", "Inspect the server.", ["openstack server show app-01"], how="ACTIVE with an address on app-net.")),
    ("What does the router's external gateway provide?",
     ["DNS only", "A path between tenant networks and the outside", "Storage", "Images"], 1, "Without it the network is isolated."),
    setup=no_setup, consoles=(("openstack", "os-quota-exceeded-launch-rejected"),), minutes=25)


OS_PROD = lesson(
    "openstack-drain-hypervisor", "OpenStack", "production", "Drain a compute node for repair",
    "Disable scheduling on compute-02, live-migrate its server and prove the host is empty.",
    "First stop new servers landing on the machine, then move the running ones off without stopping them.",
    "Closing a checkout lane: put up the sign, then serve out the queue elsewhere.",
    "Powering off a compute node with servers on it is a customer outage.",
    ["compute service | the agent that runs servers on a node", "disable | the scheduler skips the node", "live migration | move a running server", "hypervisor | the host running servers"],
    "flowchart LR\n  sched[\"scheduler\"] -.skips.- c2[\"compute-02\"]\n  c2 -->|live migrate| c1[\"compute-01\"]",
    ["disable reason | tells others why | someone re-enables it mid-repair", "live migration | keeps the server up | downtime", "verification | proves the node is empty | a forgotten server dies"],
    ["Migration refused | target same or disabled | choose another enabled host", "Server stuck migrating | openstack server show | check the event and retry",
     "New servers still land | service list | disable nova-compute on that node"],
    "Re-enable the service after the repair, or capacity quietly disappears.",
    (see("look", "Find what runs there", "Read hypervisors and the server.", ["openstack hypervisor list", "openstack server show web-02"],
         how="web-02 runs on compute-02."),
     task("disable", "Stop new placements", "Disable nova-compute on compute-02 with a reason.",
          where("openstack", lambda s: any(h["name"] == "compute-02" and h["status"] == "disabled" and h["disabled_reason"] for h in s["hosts"]),
                "compute-02 is still enabled or has no reason."),
          ["openstack compute service set --disable --disable-reason maintenance compute-02 nova-compute"], ["compute service set --disable --disable-reason R HOST nova-compute"]),
     task("move", "Migrate the server", "Live-migrate web-02 to compute-01.",
          where("openstack", lambda s: named(s["instances"], "web-02").get("host") == "compute-01", "web-02 is still on compute-02."),
          ["openstack server migrate --live-migration --host compute-01 web-02"], ["server migrate --live-migration --host HOST SERVER"]),
     see("verify", "Prove it is empty", "List hypervisors.", ["openstack hypervisor list", "openstack compute service list"],
         how="compute-02 has no servers and shows disabled.")),
    ("Why disable the service before migrating?",
     ["Migration requires payment", "So nothing new lands on the node while you empty it", "To free RAM", "To reboot it"], 1, "Order matters."),
    setup=no_setup, consoles=(("openstack", "os-quota-exceeded-launch-rejected"),))


# =========================================================================== Bare metal
BM_BEG = lesson(
    "baremetal-hardware-inventory", "Bare metal", "beginner", "Find out what a physical server is",
    "Read serial numbers, CPU, disks and network ports from the system and its management controller.",
    "Before you install anything on a physical machine you find out what is in it.",
    "Checking the label and the contents of a delivery before signing.",
    "The wrong serial number in a ticket means someone pulls a disk from the wrong server.",
    ["BMC | management controller", "FRU | replaceable unit with serial number", "DMI | firmware tables describing the machine", "NIC | network card"],
    "flowchart TB\n  os[\"operating system\"] --> dmi[\"DMI tables\"]\n  bmc[\"BMC\"] --> fru[\"FRU data\"]\n  os --> hw[\"CPU, disks, NICs\"]",
    ["DMI | model and serial from the OS | no identity", "FRU | the same from the BMC | cannot identify a powered-off server", "inventory record | what support needs | wrong parts ordered"],
    ["Serials disagree | compare FRU and DMI | fix the asset record", "Missing disk | lsblk and BMC sensors | reseat or replace",
     "No link | ethtool | check cable and switch port"],
    "Asset databases are filled by running these across the fleet. The hardware here is modelled.",
    (task("identity", "Record the identity", "Save the system information to /root/system.txt.", after(has_text("/root/system.txt", r"(?i)serial"), (r"dmidecode\b", "dmidecode")),
          ["dmidecode -t system > /root/system.txt", "cat /root/system.txt"], ["dmidecode -t system > FILE"]),
     see("bmc", "Cross-check the BMC", "Read the FRU data.", ["ipmitool fru"], how="Serial numbers should agree."),
     see("parts", "CPU, disks, network", "List the parts.", ["lscpu", "lsblk", "ethtool eth0"], how="Note cores, disk sizes and link speed."),
     task("nic", "Record the link", "Save the eth0 link details to /root/nic.txt.", after(has_text("/root/nic.txt", r"(?i)speed"), (r"ethtool\s+eth0", "ethtool eth0")),
          ["ethtool eth0 > /root/nic.txt", "cat /root/nic.txt"], ["ethtool INTERFACE > FILE"])),
    ("Why read the FRU from the BMC as well?",
     ["It is faster", "It works even when the operating system is down", "It is more colourful", "It changes the serial"], 1,
     "The BMC is independent of the host."),
    sim_type="baremetal")


BM_ADV = lesson(
    "baremetal-remote-recovery", "Bare metal", "advanced", "Recover a server without visiting it",
    "Save the sensor readings, set a one-time network boot and power-cycle through the BMC.",
    "The management controller can tell you what went wrong, choose what boots next and switch the power.",
    "A remote control that also keeps a diary.",
    "Recovery without hands on site turns a day into minutes.",
    ["SEL | the system event log in the BMC", "PXE | boot from the network", "power cycle | off, then on", "boot device | what the firmware starts next"],
    "flowchart LR\n  you --> bmc[\"BMC\"] --> sel[\"event log\"]\n  bmc --> boot[\"next boot: PXE\"] --> pxe[\"install server\"]\n  bmc --> power",
    ["event log | the hardware's account | guesswork", "boot override | starts the rescue image | boots the broken disk again", "power control | restarts a hung host | a site visit"],
    ["Host hung | ipmitool power status and sel | power cycle after reading the log", "PXE not starting | check boot device and network | set bootdev again",
     "Log full | sel list | save it, then clear"],
    "Save the readings and the event log before clearing or cycling: they are your evidence. Simulated BMC.",
    (task("evidence", "Save the evidence", "Write the sensor readings to /root/sensors.txt.", after(has_text("/root/sensors.txt", r"(?i)temp"), (r"ipmitool\s+sensor", "ipmitool sensor")),
          ["ipmitool sensor > /root/sensors.txt", "cat /root/sensors.txt"], ["ipmitool sensor > FILE"]),
     see("state", "Check the power state", "Ask the BMC.", ["ipmitool power status"], how="Do not cycle a machine that is overheating. On real hardware read the event log (ipmitool sel list) too."),
     see("boot", "Choose the next boot", "Request a network boot.", ["ipmitool chassis bootdev pxe"], how="Applies to the next start."),
     see("cycle", "Power cycle", "Restart through the BMC and confirm.", ["ipmitool chassis power cycle", "ipmitool power status"],
         how="Chassis power is on again.")),
    ("What should happen before a power cycle?",
     ["Clear the log", "Save the readings and check the sensors", "Unplug the BMC", "Nothing"], 1, "Evidence first."),
    sim_type="baremetal")


BM_PROD = lesson(
    "baremetal-maas-lifecycle", "Bare metal", "production", "Commission and deploy machines with MAAS",
    "Check machine states, commission a new node, deploy a ready one and leave the failed one quarantined.",
    "A provisioning service discovers hardware, tests it, then installs an operating system, all without a keyboard.",
    "A factory line: inspect, test, then ship.",
    "Deploying untested hardware moves a hardware fault into production.",
    ["commissioning | inventory and tests of a new machine", "Ready | tested and free", "Deployed | has an operating system", "quarantine | keep a failed machine out"],
    "stateDiagram-v2\n  New --> Commissioning\n  Commissioning --> Ready\n  Commissioning --> Failed\n  Ready --> Deployed",
    ["region and rack controller | boots and images | nothing can be provisioned", "commissioning tests | catch bad hardware | faults found by users", "state machine | one truth | two people deploy one node"],
    ["Stuck commissioning | BMC credentials and PXE network | fix, then retry", "Failed commissioning | read the machine details | repair before reuse",
     "Deploy fails | node not Ready | commission first"],
    "Automation drives the same API; the states here are modelled.",
    (see("list", "Read the fleet", "List machines and states.", ["maas admin machines read"], how="One is New, one Ready, one Failed."),
     see("commission", "Commission the new one", "Start commissioning gpu-node-04.", ["maas admin machine commission gpu-node-04"],
         how="Tests run before it becomes Ready."),
     see("deploy", "Deploy the ready one", "Deploy gpu-node-01.", ["maas admin machine deploy gpu-node-01"], how="Only Ready machines are deployed."),
     task("failed", "Document the failed one", "Save gpu-node-03's record to /root/failed.txt.", after(has_text("/root/failed.txt", r"(?i)fail"), (r"maas\s+admin\s+machine\s+read\s+gpu-node-03", "maas admin machine read gpu-node-03")),
          ["maas admin machine read gpu-node-03 > /root/failed.txt", "cat /root/failed.txt"], ["maas admin machine read NAME > FILE"])),
    ("A machine failed commissioning. What now?",
     ["Deploy it anyway", "Keep it out, find the fault, then commission again", "Delete the logs", "Rename it"], 1, "The test exists to stop it."),
    sim_type="baremetal")


# =========================================================================== Datacenter
_RACKS = "rack,servers,watts_each,limit_w\nr01,12,700,11000\nr02,18,700,11000\nr03,8,1400,11000\n"
_FEEDS = "rack,feed_a_w,feed_b_w,feed_rating_w\nr01,4200,4100,11000\nr02,6300,6100,11000\nr03,5600,5500,11000\n"

DC_INT = lesson(
    "datacenter-rack-power-budget", "Datacenter", "intermediate", "Budget the power in a rack",
    "Add up server draw per rack and find the rack that is over its limit.",
    "A rack can only take so much power. Add up what its servers draw before adding another.",
    "Too many kettles on one extension lead.",
    "Going over the limit trips a breaker and takes the whole rack down.",
    ["PDU | the rack's power strip", "budget | power you are allowed to use", "draw | what a server actually uses", "headroom | what is left"],
    "flowchart TB\n  utility --> ups[\"UPS\"] --> pdu[\"rack PDU\"] --> s1[\"servers\"]\n  s1 --> heat --> cooling",
    ["PDU rating | the ceiling | breaker trips", "measured draw | the truth | planning from labels only", "cooling | removes the same watts as heat | thermal throttling"],
    ["Breaker trips | PDU reading | move load or add a feed", "Over budget on paper | recompute with measured draw | rebalance", "Hot spots | airflow | blanking panels, spread load"],
    "Capacity requests are approved against this table, not against free rack units.",
    (see("read", "Read the plan", "Look at the racks.", ["cat /srv/dc/racks.csv"], how="Servers, watts each and the limit."),
     task("calc", "Compute the load", "Write rack and watts per rack to /root/load.txt.", after(has_text("/root/load.txt", r"^r01 8400$", r"^r02 12600$", r"^r03 11200$"), (r"(?:awk|cat)\b.*racks\.csv", "a command that reads racks.csv")),
          ["awk -F, 'NR>1 {print $1, $2*$3}' /srv/dc/racks.csv > /root/load.txt", "cat /root/load.txt"], ["Multiply servers by watts with awk."]),
     task("over", "Find the problem racks", "Write the racks above their limit to /root/over.txt.", after(has_text("/root/over.txt", r"^r02$", r"^r03$"), (r"(?:awk|cat)\b.*racks\.csv", "a command that reads racks.csv")),
          ["awk -F, 'NR>1 && $2*$3>$4 {print $1}' /srv/dc/racks.csv > /root/over.txt", "cat /root/over.txt"], ["Compare the product with column 4."]),
     see("count", "Count them", "How many racks need work?", ["wc -l /root/over.txt"], how="Two racks.")),
    ("Why not fill a rack until every unit is used?",
     ["Looks bad", "Power and cooling usually run out before space", "Cables", "Licensing"], 1, "Watts are the limit."),
    setup=files({"/srv/dc/racks.csv": _RACKS}))


DC_ADV = lesson(
    "datacenter-thermal-disk-triage", "Datacenter", "advanced", "Triage a hardware alert",
    "Read sensors and disk health, then write a verdict before touching anything.",
    "When a server raises an alert you read what its sensors and disks report and decide what, if anything, to replace.",
    "A doctor takes temperature and history before prescribing.",
    "Replacing the wrong part wastes a visit and leaves the fault in place.",
    ["sensor | a temperature, fan or voltage reading", "SMART | a disk's self-report", "SEL | hardware event log", "RMA | return a part to the vendor"],
    "flowchart LR\n  alert --> bmc[\"BMC sensors and SEL\"] --> verdict\n  alert --> smart[\"smartctl\"] --> verdict --> ticket",
    ["sensors | environment | heat damage unnoticed", "SMART data | predicts disk failure | data loss", "written verdict | guides the technician | wrong part swapped"],
    ["High inlet temperature | ipmitool sensor | check airflow and cooling", "Reallocated sectors rising | smartctl -a | plan replacement",
     "Alert but all normal | read the SEL timestamps | it may be old"],
    "Attach the raw readings to the ticket. Readings here are simulated.",
    (task("sensors", "Save the readings", "Write the sensors to /root/sensors.txt.", after(has_text("/root/sensors.txt", r"(?i)temp"), (r"ipmitool\s+sensor", "ipmitool sensor")),
          ["ipmitool sensor > /root/sensors.txt"], ["Redirect the command to a file."]),
     task("disk", "Check the disk", "Save the SMART report for /dev/sda to /root/sda.txt.", after(has_text("/root/sda.txt", r"(?i)smart"), (r"smartctl\b", "smartctl")),
          ["smartctl -a /dev/sda > /root/sda.txt", "cat /root/sda.txt"], ["smartctl -a DEVICE"]),
     see("read", "Read before deciding", "Look at both files again.", ["cat /root/sensors.txt", "cat /root/sda.txt"],
         how="A replacement needs a reading or an event that justifies it. Here every sensor reads ok."),
     task("verdict", "Write the verdict", "Write verdict=no-replacement or verdict=replace to /root/verdict.txt.",
          after(has_text("/root/verdict.txt", r"verdict=no-replacement"), (r"ipmitool\s+sensor", "ipmitool sensor"),
                (r"smartctl\b", "smartctl")), ["echo verdict=no-replacement > /root/verdict.txt"],
          ["Every sensor is ok and the disk reports no failure."])),
    ("What justifies a disk replacement?",
     ["It is old", "Evidence such as failing SMART data or errors in the log", "A hunch", "A full filesystem"], 1, "Act on evidence."),
    sim_type="baremetal")


DC_PROD = lesson(
    "datacenter-feed-loss-check", "Datacenter", "production", "Can the racks survive losing a power feed?",
    "Check that one feed alone could carry each rack and write the change decision.",
    "Two feeds give redundancy only if either one can carry the whole load by itself.",
    "Two bridges are a backup only if one can take all the traffic.",
    "Racks that look healthy at 50 percent on each feed can trip the survivor during maintenance.",
    ["A and B feed | two independent supplies", "continuous load limit | commonly 80 percent of the breaker rating", "failover | the survivor takes everything", "change freeze | no work while at risk"],
    "flowchart LR\n  a[\"feed A\"] --> psu1[\"PSU 1\"] --> server\n  b[\"feed B\"] --> psu2[\"PSU 2\"] --> server",
    ["dual PSU | stays up on one feed | a feed loss is an outage", "load limit | keeps the breaker safe | cascade trip", "pre-check | stops a risky change | maintenance causes the outage"],
    ["Survivor over limit | add the two feeds | move load before the work", "One PSU not drawing | BMC sensors | reseat or replace",
     "Both PSUs on one feed | cabling audit | recable"],
    "Electrical work is approved only after this check passes; follow local electrical rules and the site's ratings.",
    (see("read", "Read the feeds", "Look at current draw per feed.", ["cat /srv/dc/feeds.csv"], how="Each rating is per feed."),
     task("total", "Simulate a feed loss", "Write each rack and its combined watts to /root/single.txt.",
          after(has_text("/root/single.txt", r"^r01 8300$", r"^r02 12400$", r"^r03 11100$"), (r"(?:awk|cat)\b.*feeds\.csv", "a command that reads feeds.csv")),
          ["awk -F, 'NR>1 {print $1, $2+$3}' /srv/dc/feeds.csv > /root/single.txt", "cat /root/single.txt"], ["Add columns 2 and 3."]),
     task("risk", "Find racks at risk", "Write racks whose total exceeds 80 percent of one feed to /root/risk.txt.",
          after(has_text("/root/risk.txt", r"^r02$", r"^r03$"), (r"(?:awk|cat)\b.*feeds\.csv", "a command that reads feeds.csv")),
          ["awk -F, 'NR>1 && $2+$3 > $4*0.8 {print $1}' /srv/dc/feeds.csv > /root/risk.txt", "cat /root/risk.txt"], ["80 percent of 11000 is 8800."]),
     task("decide", "Decide", "Write decision=postpone or decision=proceed to /root/change.txt.", after(both(has_text("/root/risk.txt", r"^r02$", r"^r03$"), has_text("/root/change.txt", r"decision=postpone")),
                (r"awk\b.*feeds\.csv", "the one-feed calculation on feeds.csv")),
          ["echo decision=postpone > /root/change.txt"], ["Two racks would overload the surviving feed."])),
    ("Each feed is at 55 percent. Is the rack redundant?",
     ["Yes", "No, one feed would have to carry 110 percent", "Only at night", "Only with fans off"], 1, "Add the two."),
    setup=files({"/srv/dc/feeds.csv": _FEEDS}))


# =========================================================================== NetApp
def _volume_uses(name, policy):
    return lambda state: policy in str(named(state["volumes"], name))


NETAPP_ADV = lesson(
    "netapp-provision-nfs-volume", "NetApp", "advanced", "Provision an NFS volume with a tight export policy",
    "Pick an aggregate with room, create the volume, limit who can mount it and take a first snapshot.",
    "A volume is carved from a pool of disks. An export policy decides which clients may mount it.",
    "Renting a storage unit and deciding who gets a key.",
    "A volume exported to everyone on a full pool is two incidents waiting.",
    ["aggregate | a pool of disks", "export policy | the NFS access list", "rule | one client match and its rights", "snapshot | point-in-time copy"],
    "flowchart LR\n  aggr[\"aggr2\"] --> vol[\"vol_analytics\"]\n  pol[\"policy analytics\"] --> vol\n  client[\"10.0.5.0/24\"] --> pol",
    ["aggregate | capacity | writes fail", "export policy | access control | anyone can mount or nobody can", "snapshot | quick restore | deleted files are gone"],
    ["Create fails for space | aggr show | use an aggregate with room", "access denied on mount | export-policy rule show | match the client subnet",
     "Volume full | volume show | autosize or grow"],
    "Provisioning requests name the clients, the size and the owner.",
    (see("look", "Choose the pool", "Check space.", ["aggr show", "vserver show"], how="aggr1 is nearly full; use aggr2."),
     task("volume", "Create the volume", "Create vol_analytics, 100GB, on aggr2 in svm-prod.", holds("netapp", "volumes", "vol_analytics"),
          ["volume create -vserver svm-prod -volume vol_analytics -aggregate aggr2 -size 100GB"], ["volume create -vserver -volume -aggregate -size"]),
     task("policy", "Restrict access", "Create policy analytics for 10.0.5.0/24 and apply it.",
          where("netapp", _volume_uses("vol_analytics", "analytics"), "vol_analytics does not use the analytics policy."),
          ["vserver export-policy create -vserver svm-prod -policyname analytics",
           "vserver export-policy rule create -vserver svm-prod -policyname analytics -clientmatch 10.0.5.0/24 -rorule sys -rwrule sys",
           "volume modify -vserver svm-prod -volume vol_analytics -policy analytics"],
          ["Create the policy, add a rule, then volume modify -policy."]),
     task("snap", "First snapshot", "Create snapshot initial.", where("netapp", lambda s: "initial" in str(s.get("snapshots")) + str(s.get("volumes")), "No initial snapshot."),
          ["snapshot create -vserver svm-prod -volume vol_analytics -snapshot initial"], ["snapshot create -volume -snapshot"])),
    ("Who may mount a volume?",
     ["Anyone", "Clients matched by a rule in its export policy", "Only the admin", "Only Windows"], 1, "The rules decide."),
    setup=no_setup, consoles=(("netapp", "na-snapshot-space-reclaim"),), minutes=25)


# =========================================================================== Dell EMC
def _sg_volumes(name):
    return lambda state: named(state["storage_groups"], name).get("volumes") or []


DELL_BEG = lesson(
    "dellemc-storage-groups", "Dell EMC", "beginner", "Carve storage on a PowerMax",
    "Read the array, create a storage group and put a new volume in it.",
    "A volume is a virtual disk. A storage group is the set of volumes a server gets together.",
    "Drawers (volumes) grouped into one cabinet that you hand to a team.",
    "Every host presentation on PowerMax starts from a storage group.",
    ["volume | a virtual disk", "storage group | volumes managed together", "service level | the performance target", "masking view | what presents a group to a host"],
    "flowchart LR\n  vol[\"volumes\"] --> sg[\"storage group\"] --> mv[\"masking view\"]\n  host[\"host group\"] --> mv\n  pg[\"port group\"] --> mv",
    ["storage group | unit of management | volumes handled one by one", "service level | performance goal | no priority", "masking view | access | the host sees nothing"],
    ["Host sees no disk | pmax show masking_views | create the view, then rescan", "Name refused | letters, digits, underscore | rename",
     "Out of capacity | subscription limit | free space or grow"],
    "In the product this is Unisphere; here each command stands in for the same action on a simulated array.",
    (see("look", "Read the array", "List groups and volumes.", ["pmax show storage_groups", "pmax show volumes"], how="Each volume lists its group."),
     task("sg", "Create a group", "Create SG_dev with service level Gold.", holds("powermax-admin", "storage_groups", "SG_dev"),
          ["pmax create_storage_group name=SG_dev slo=Gold"], ["pmax create_storage_group name= slo="]),
     task("vol", "Add a volume", "Create a 100 GB volume in SG_dev.", where("powermax-admin", lambda s: len(_sg_volumes("SG_dev")(s)) == 1, "SG_dev does not have one volume."),
          ["pmax create_volume size_gb=100 storage_group=SG_dev"], ["pmax create_volume size_gb= storage_group="]),
     see("verify", "Verify", "List again.", ["pmax show storage_groups"], how="SG_dev holds one volume.")),
    ("What presents a storage group to a server?",
     ["A snapshot", "A masking view", "A port alone", "A service level"], 1, "It joins group, hosts and ports."),
    setup=no_setup, consoles=(("powermax-admin", "powermax-masking-broken"),))


DELL_PROD = lesson(
    "dellemc-snapvx-test-copy", "Dell EMC", "production", "Give a test team a copy of production data",
    "Snapshot the database group, link it to a separate target group and unlink it when done.",
    "A SnapVX snapshot freezes a moment. Linking it presents that moment as other volumes without touching the source.",
    "A photocopy of a ledger: scribble on the copy, the original stays clean.",
    "Testing on production volumes destroys data; copies must be separate and temporary.",
    ["SnapVX | PowerMax local snapshots", "link | present a snapshot on target volumes", "target group | receives the copy", "unlink | end the presentation"],
    "flowchart LR\n  src[\"SG_db_prod\"] --> snap[\"snapshot pre_upgrade\"] -->|link| tgt[\"SG_db_test\"] --> test[\"test host\"]",
    ["snapshot | a restore point | no way back", "matching target | same count and sizes | link refused", "unlink | frees the target | stale copies pile up"],
    ["Link refused | target sizes differ | create matching volumes", "Target already linked | pmax show snapshots | unlink first", "Array filling | old snapshots | expire them"],
    "Mask production data before a test team sees it, and agree when the copy is removed. `pmax` is this lesson's stand-in for Unisphere actions, not a Dell command line.",
    (task("snap", "Snapshot production", "Create snapshot pre_upgrade of SG_db_prod.", holds("powermax-admin", "snapshots", "pre_upgrade"),
          ["pmax create_snapshot storage_group=SG_db_prod name=pre_upgrade"], ["pmax create_snapshot storage_group= name="]),
     task("target", "Build a matching target", "Create SG_db_test with one 500 GB volume.",
          where("powermax-admin", lambda s: len(_sg_volumes("SG_db_test")(s)) == 1, "SG_db_test needs one volume."),
          ["pmax create_storage_group name=SG_db_test", "pmax create_volume size_gb=500 storage_group=SG_db_test"], ["Sizes must match the source."]),
     task("link", "Link the copy", "Link the snapshot to SG_db_test.",
          where("powermax-admin", lambda s: any(l["target_sg"] == "SG_db_test" for snap in s["snapshots"] for l in snap["links"]), "Nothing is linked."),
          ["pmax link_snapshot storage_group=SG_db_prod name=pre_upgrade generation=0 target_sg=SG_db_test", "pmax show snapshots"],
          ["pmax link_snapshot storage_group= name= generation=0 target_sg="]),
     task("unlink", "Clean up", "Unlink once testing is done, keeping the snapshot.",
          where("powermax-admin", lambda s: any(x["name"] == "pre_upgrade" and not x["links"] for x in s["snapshots"])
                and len(_sg_volumes("SG_db_test")(s)) == 1, "The copy is still linked."),
          ["pmax unlink_snapshot storage_group=SG_db_prod name=pre_upgrade generation=0 target_sg=SG_db_test"], ["The same arguments with unlink_snapshot."])),
    ("Why link to separate volumes instead of restoring?",
     ["Restore overwrites the source", "Linking is slower", "Restore needs a new array", "No difference"], 0, "A restore rewrites production."),
    setup=no_setup, consoles=(("powermax-admin", "powermax-masking-broken"),), minutes=25)


# =========================================================================== Commvault
CV_INT = lesson(
    "commvault-onboard-client", "Commvault", "intermediate", "Bring a new server under backup",
    "Add the client, define what to protect and tie it to a storage policy.",
    "Backup software needs to know the server, which data to copy and where and how long to keep it.",
    "Registering a new flat with the post office: address, what to collect, where to take it.",
    "A server that was built but never added has no backups at all, and nobody notices until a restore.",
    ["client | a protected server", "subclient | the set of data and its policy", "storage policy | where backups go and how long", "media agent | moves data to storage"],
    "flowchart LR\n  client[\"app02\"] --> sub[\"subclient appdata\"] --> pol[\"storage policy\"] --> ma[\"media agent\"] --> lib[\"library\"]",
    ["client | the thing protected | nothing is backed up", "subclient | selects data | the wrong files", "policy | retention and target | jobs have nowhere to go"],
    ["Job fails: client offline | check the client's services | restore communication", "Nothing backed up | subclient content | add the paths",
     "Missed schedule | schedule list | assign one"],
    "New-server checklists end with a successful first backup, not just a registration. `cv` is this lesson's stand-in for Command Center actions, not a Commvault command line.",
    (see("look", "Existing clients", "List what is protected.", ["cv show clients", "cv show storage_policies"], how="app02 is not there."),
     task("add", "Add the client", "Add app02, a Linux server.", holds("commvault-admin", "clients", "app02"),
          ["cv add_client name=app02 os=Linux"], ["cv add_client name= os="]),
     task("sub", "Define the data", "Create subclient appdata on app02 with the Gold policy.", holds("commvault-admin", "subclients", "appdata"),
          ["cv create_subclient client=app02 name=appdata policy=Gold-Retention-30d"], ["cv create_subclient client= name= policy="]),
     see("verify", "Verify", "Read the subclients.", ["cv show subclients"], how="appdata belongs to app02 and has a policy.")),
    ("What decides how long a backup is kept?",
     ["The client", "The storage policy", "The media size", "The file name"], 1, "Retention belongs to the policy."),
    setup=no_setup, consoles=(("commvault-admin", "cv-backup-client-offline"),))


CV_ADV = lesson(
    "commvault-retention-and-copies", "Commvault", "advanced", "Set retention, schedule and a second copy",
    "Enable a policy, set how long it keeps data, schedule it and run the auxiliary copy off site.",
    "Keep backups long enough, make them run by themselves and keep one copy somewhere else.",
    "Keeping documents at the office and a duplicate at the bank.",
    "A single copy in the same room is lost with the room.",
    ["retention | how long restore points are kept", "schedule | when jobs run", "auxiliary copy | a second copy elsewhere", "RPO | how much data you can afford to lose"],
    "flowchart LR\n  client --> primary[\"primary copy on disk\"] -->|aux copy| cloud[\"cloud copy\"]\n  sched[\"schedule\"] --> primary",
    ["enabled policy | accepts jobs | backups never run", "schedule | regular restore points | stale backups", "aux copy | survives a site loss | one copy only"],
    ["Policy disabled | cv show storage_policies | enable it", "Aux copy behind | run it and check the job | fix bandwidth or target",
     "Retention too short | compare with the requirement | raise it before data ages out"],
    "Retention comes from legal and business requirements, written down. `cv` is this lesson's stand-in for Command Center actions, not a Commvault command line.",
    (task("policy", "Enable and set retention", "Enable Silver-Retention-7d and keep 14 days.",
          where("commvault-admin", lambda s: (lambda p: bool(p.get("enabled")) and p.get("retention_days") == 14)(named(s["storage_policies"], "Silver-Retention-7d")),
                "The Silver policy is not enabled with 14 days."),
          ["cv enable_policy name=Silver-Retention-7d", "cv set_retention name=Silver-Retention-7d retention_days=14"],
          ["cv enable_policy, then cv set_retention retention_days=14."]),
     task("schedule", "Schedule it", "Create schedule web-nightly for web01 on that policy.", holds("commvault-admin", "schedules", "web-nightly"),
          ["cv create_schedule name=web-nightly client=web01 policy=Silver-Retention-7d"], ["cv create_schedule name= client= policy="]),
     see("copy", "Run the second copy", "Copy Gold backups to the cloud target.", ["cv run_aux_copy name=Gold-to-Cloud", "cv jobs"],
         how="The copy appears as a job."),
     see("verify", "Verify", "Read policies and schedules.", ["cv show storage_policies", "cv show schedules"], how="14 days and web-nightly.")),
    ("Why keep an auxiliary copy?",
     ["Faster backups", "To survive losing the primary site or storage", "To save money on disks", "To shorten retention"], 1,
     "A second location protects against losing the first."),
    setup=no_setup, consoles=(("commvault-admin", "cv-backup-client-offline"),))


LESSONS = (WIN_ADV, WIN_PROD, VMW_ADV, VMW_PROD, OS_ADV, OS_PROD, BM_BEG, BM_ADV, BM_PROD, DC_INT, DC_ADV, DC_PROD, NETAPP_ADV,
           DELL_BEG, DELL_PROD, CV_INT, CV_ADV)
