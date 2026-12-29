"""OpenStack track: depth beyond the four interactive lessons."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-openstack-quota": Entry(
        explain="""A quota is a per-project ceiling enforced by each service's API before anything is scheduled. **Nova** limits instances, vCPUs and RAM; **Cinder** limits volumes, snapshots and gigabytes; **Neutron** limits networks, ports, routers, floating IPs and security groups. So a launch can be refused by any of three services, and the error names the resource.

#### What counts

A server counts against quota while it exists, not only while it runs: a stopped or shelved instance can still consume it (how shelved servers count depends on how the cloud is configured). Volumes and floating IPs left behind after deleting a server keep counting in their own services. A pending resize can briefly need quota for the new size.

#### Quota is not capacity

A quota refusal (HTTP 403) means your project has reached its allowance even if hosts are empty. `No valid host was found` means the scheduler could not place the server: capacity, flavor properties, availability zone or image constraints.

#### Running a cloud

Quotas protect shared capacity from one runaway script. Operators usually oversubscribe: the sum of all quotas exceeds the hardware, so they watch real allocation as well. Newer releases can store limits centrally in Keystone (unified limits). Raising a quota is a capacity decision, not just a command.""",
        diagram="""openstack server create --> Nova API: instances/cores/RAM within quota? --no--> 403
                                  | yes
                            Neutron: ports? floating IPs?   Cinder: volumes/GB?
                                  | yes
                            scheduler/placement: a host that fits? --no--> "No valid host"
                                  | yes
                            compute node boots it -> ACTIVE""",
        example="""A pipeline fails with a quota error for cores although only four servers are running. The project has a 20 core quota. Listing shows two stopped test servers of 4 vCPUs each, which still hold their allocation.

Illustrative output (not captured from a live system):

```bash
$ openstack limits show --absolute | grep -i cores
| maxTotalCores            |    20 |
| totalCoresUsed           |    20 |
$ openstack server list --status SHUTOFF -c Name -c Flavor
| test-old-1 | m1.large |
| test-old-2 | m1.large |
```

Stopping them again changes nothing. Confirm with their owner, snapshot if the disks matter, then delete and check for volumes and floating IPs they leave behind. If the demand is real, raise the request with the usage numbers so the operator can judge capacity: `openstack quota set --cores 32 shop-prod` is an administrator action.""",
        commands="""openstack limits show --absolute              # used and maximum for this project
openstack quota show                          # limits per resource
openstack server list --long                  # status and flavor of each server
openstack flavor show m1.large                # vCPU, RAM and disk each one costs
openstack volume list                         # orphaned volumes still counting
openstack floating ip list                    # unused addresses still allocated
openstack quota set --cores 32 --ram 65536 PROJECT   # administrators only""",
        machine="openstack-quota",
        run=("openstack server list",),
        failures=(
            ("Quota exceeded for cores or ram with HTTP 403", "limits show --absolute and server list including stopped servers", "Delete servers that are confirmed finished or request a quota increase"),
            ("No valid host was found", "openstack server show fault field and compute service list", "Ask the operator to resolve capacity or use a flavor and zone that fit"),
            ("Floating IP allocation fails with quota exceeded", "floating ip list for addresses not attached to a port", "Release unused floating IPs"),
            ("Volume creation fails for gigabytes although volumes were deleted recently", "volume list and volume snapshot list for leftovers", "Delete obsolete snapshots and volumes stuck in error"),
        ),
        real="""Platform teams set quotas per project from a request with an owner and expected size, publish usage dashboards and alert project owners near the limit. Cleanup is automated: CI environments carry an expiry tag and a scheduled job deletes expired servers, volumes and addresses. Terraform is a common consumer, and a quota error halfway through an apply leaves a partial stack, so pipelines check limits first. Chargeback or showback reports make idle resources visible to the team paying, which frees more capacity than any limit.""",
        quiz=(
            ("Does a stopped (SHUTOFF) server still count against core quota?", "Yes, it still holds its allocation", ("No, only ACTIVE servers count", "Only after 30 days", "Only if it has a floating IP"), "Delete the server to free it."),
            ("What distinguishes a quota error from No valid host?", "Quota is the project's limit; No valid host is placement", ("Quota is a network fault; No valid host is DNS", "Both mean the same thing", "Quota applies only to volumes"), "They have different owners and fixes."),
            ("Which service limits floating IPs?", "Neutron", ("Nova", "Glance", "Keystone"), "It owns networking resources."),
        ),
    ),
    "track-openstack-security-groups": Entry(
        explain="""A security group is a set of allow rules applied to a server's **ports**, enforced on the compute node (by OVN or Open vSwitch flows, or iptables), so traffic is filtered before it reaches the guest. There are no deny rules: anything not allowed is dropped. Groups are **stateful**, so replies to an allowed connection return without a matching rule.

#### Details that matter

- A port can have several groups; rules add up.
- New groups normally start with rules that allow all egress and no ingress.
- A rule's source can be a CIDR or **another security group**, which lets "database accepts 5432 from members of the app group" keep working as servers are added and removed.
- ICMP and TCP are separate; a working ping says nothing about port 22.

#### Troubleshooting order

Is the server ACTIVE and booted (console log)? Which groups are on the port? Do the rules match your **source address as the cloud sees it**, after any NAT? Is there a floating IP and router? Is the service listening, and does the guest firewall allow it? A timeout suggests filtering or routing; "connection refused" means you got through and nothing is listening; a key error means the network is done.""",
        diagram="""client 203.0.113.25 -> floating IP 172.24.4.100 -> router (NAT) -> port of web-01
                                                                   |
                                       security groups on the port: web (+ others)
                                       ingress allowed? yes -> guest firewall -> sshd
                                                        no  -> dropped silently (timeout)""",
        example="""SSH still times out after adding a rule. The rule list is right, but the server has only the `default` group: the rule was added to `web`, which is not attached to it. Rules in an unattached group do nothing.

Illustrative output (not captured from a live system):

```bash
$ openstack server show web-01 -c security_groups
| security_groups | name='default' |
$ openstack server add security group web-01 web
$ openstack server show web-01 -c security_groups
| security_groups | name='default' |
|                 | name='web'     |
$ nc -vz 172.24.4.100 22
Connection to 172.24.4.100 port 22 [tcp/ssh] succeeded!
```

The change takes effect on the live port without a reboot. If it still failed, the next suspects would be the source range (your address may be a NAT address outside `203.0.113.0/24`) and the guest's own firewall, visible only from the console.""",
        commands="""openstack security group list                        # groups in this project
openstack security group rule list web --long         # direction, ethertype, remote CIDR or group
openstack port list --server web-01                   # the ports the rules apply to
openstack server add security group web-01 web        # attach a group to a running server
openstack security group rule create --protocol tcp --dst-port 5432 --remote-group app db   # from app members
openstack console log show web-01                     # did the guest boot and get its address
openstack floating ip list                            # public address and fixed address mapping""",
        machine="openstack-security-groups",
        run=("openstack security group rule list web",),
        failures=(
            ("Rule exists but traffic is still dropped", "server show for the attached groups and port list", "Attach the group containing the rule to the server"),
            ("Connection refused on the allowed port", "From the console check the service is listening and on which address", "Start the service or make it listen on the server's interface"),
            ("Permission denied (publickey)", "Check the image's default user and the key pair injected at boot", "Connect with the right user and private key or rebuild with the key"),
            ("Server cannot reach package repositories", "List egress rules and check the router's external gateway", "Restore the egress rule or gateway that provides outbound access"),
        ),
        real="""Groups are defined in Terraform or Heat next to the application, reviewed like code and named by role (lb, app, db), with references between groups instead of copied address lists. SSH is allowed only from a bastion or VPN range. A periodic audit flags rules open to 0.0.0.0/0 on management ports and groups attached to nothing. Network teams still run perimeter firewalls, so a path may need changes in both places. Ansible then manages the guest firewall, and monitoring probes the service from outside, proving what is actually reachable.""",
        quiz=(
            ("A group allows inbound SSH. Is an outbound rule needed for the replies?", "No, security groups are stateful", ("Yes, for every reply packet", "Only for ICMP", "Only with a floating IP"), "Return traffic of an allowed connection passes."),
            ("What does using a security group as the remote source do?", "Allows traffic from any port that belongs to that group", ("Copies that group's rules into this one", "Blocks that group's members", "Attaches the group to the server"), "Membership replaces address lists."),
            ("Connection refused after adding the rule means what?", "The packets arrive but nothing is listening", ("The security group is still dropping them", "The floating IP is missing", "The key pair is wrong"), "Drops cause timeouts, not refusals."),
        ),
    ),
    "track-openstack-tenant-network": Entry(
        explain="""A tenant network is virtual: servers on different compute nodes share one layer 2 segment carried in an overlay such as VXLAN or Geneve, identified per network, so two projects can both use 192.168.50.0/24 without seeing each other.

#### The objects and what each provides

- **Network**: the segment.
- **Subnet**: the CIDR, gateway, DHCP allocation and DNS servers.
- **Port**: a server's attachment, holding its MAC, fixed IP and security groups.
- **Router**: joins subnets; with an external gateway it performs source NAT outbound.
- **Floating IP**: a public address mapped to a port for inbound access.

A booting cloud image also calls the metadata service (169.254.169.254) for its SSH key and user data, so networking faults often show up as "my key does not work".

#### Design

Plan non-overlapping ranges if the networks may later be connected by VPN or peering. Overlay headers reduce the usable MTU (for example 1450 with VXLAN over a 1500 underlay); Neutron advertises it, but hand-configured interfaces and nested tunnels can break large packets while pings succeed. Separate tiers with security groups first, and add networks when isolation requirements justify the extra routing.""",
        diagram="""internet -- public (external) network
                  |  gateway (SNAT out, floating IP in)
             app-router
                  |  interface = subnet gateway 192.168.50.1
             app-net / app-subnet 192.168.50.0/24  (overlay across compute nodes)
                  |-- port: app-01  [security group app-sg]
                  +-- metadata 169.254.169.254 -> SSH key, user data""",
        example="""A new environment boots but cannot be reached or reach anything. The server has an address on `app-net`, so the subnet and DHCP work. The router has no external gateway set, so there is no path out, and a floating IP cannot be associated for a subnet with no route to the external network.

Illustrative output (not captured from a live system):

```bash
$ openstack router show app-router -c external_gateway_info
| external_gateway_info | None |
$ openstack router set --external-gateway public app-router
$ openstack floating ip create public
$ openstack server add floating ip app-01 172.24.4.130
$ openstack server list --name app-01 -c Networks
| app-net=192.168.50.11, 172.24.4.130 |
```

Then add ingress rules for only the ports needed. The order of creation is network, subnet, router, gateway, interface, security group, server, floating IP; deletion runs in reverse, and Neutron refuses to delete a network while ports remain.""",
        commands="""openstack network list                                  # includes the external network
openstack subnet show app-subnet                        # CIDR, gateway, DHCP, DNS servers
openstack subnet set --dns-nameserver 192.0.2.53 app-subnet   # resolution for new leases
openstack router show app-router                        # external gateway set?
openstack port list --router app-router                 # interface on each subnet
openstack port list --network app-net                   # fixed IPs and what owns each port
openstack console log show app-01                       # cloud-init: address and metadata fetch""",
        failures=(
            ("External network is not reachable from subnet when adding a floating IP", "router show for the gateway and port list for the subnet interface", "Set the router's external gateway and attach the subnet"),
            ("Server boots but the SSH key was not installed", "Console log for failed requests to 169.254.169.254", "Repair the metadata path or boot with a config drive"),
            ("Addresses work but names do not resolve", "subnet show for dns_nameservers and resolv.conf in the guest", "Set a DNS server on the subnet and renew the lease"),
            ("Ping works but large transfers or SSH sessions hang", "Test with a large do-not-fragment ping to find the usable MTU", "Set the guest interface to the network's advertised MTU"),
        ),
        real="""Projects do not build these by hand: a Terraform module creates network, subnet, router, groups and floating IPs together, with address ranges allocated from a central plan so that later interconnection with the data centre does not collide. Floating IPs are scarce and tracked. Operators watch Neutron agents or the OVN controllers on every node, since a failed one isolates the servers behind it. Load balancers (Octavia) front multiple servers, DNS records point at the floating address, and monitoring checks from outside the cloud.""",
        quiz=(
            ("What provides outbound access for servers without floating IPs?", "Source NAT on the router's external gateway", ("The subnet's DHCP server", "The security group", "The metadata service"), "The router translates to its external address."),
            ("How can two projects use the same private range?", "Each network is an isolated overlay segment", ("Neutron renumbers one of them", "Only one can be active at a time", "Security groups translate the addresses"), "Segment IDs keep them apart."),
            ("What does a cloud image fetch from 169.254.169.254?", "Instance metadata such as the SSH public key", ("Its floating IP lease", "The router's routing table", "The Glance image"), "cloud-init reads it at first boot."),
        ),
    ),
    "track-openstack-drain-hypervisor": Entry(
        explain="""Draining a compute node has three parts: stop new servers arriving, move the existing ones, and prove the node is empty.

#### Disabling

`compute service set --disable` tells the scheduler to skip the node. Running servers are unaffected. A reason tells the next operator why.

#### Moving servers

- **Live migration** keeps the server running while memory (and, without shared storage, disks as block migration) is copied.
- **Cold migration** shuts it down, moves it and needs confirmation.
- **Evacuate** is different: it rebuilds servers from a node that is already **down**. Never evacuate from a host that might still be running them, or two copies can write to the same storage; fence it first.

Live migration needs compatible CPUs (a common CPU model across the aggregate), network connectivity between nodes, room on the destination, and no resources pinned to the source such as some PCI passthrough devices. A server that writes memory very fast may not converge; it can be forced to complete or aborted.

#### Afterwards

Move servers in small batches so the migration network is not saturated, verify each, and remember to re-enable the service. A forgotten disabled node is silent lost capacity.""",
        diagram="""1 disable nova-compute on compute-02 ----> scheduler skips it
2 live-migrate:  compute-02 --memory/disk--> compute-01     server keeps its IP and volumes
3 verify: server list --host compute-02 = empty (all projects)
4 repair -> reboot -> check agents up -> enable
dead host instead?  fence it -> server evacuate (rebuild elsewhere)""",
        example="""`compute-02` has a failing memory module and three servers. Check the other nodes have room, disable it, then migrate one at a time. The third stays `MIGRATING` for twenty minutes: a busy database is dirtying memory as fast as it is copied.

Illustrative output (not captured from a live system):

```bash
$ openstack server list --all-projects --host compute-02 -c Name -c Status
| web-02 | ACTIVE    |
| db-03  | MIGRATING |
$ openstack server migration list --server db-03
$ openstack server migration force complete db-03 42
```

`42` is the migration ID from the list. Force complete may pause the server briefly, or switch to post-copy if the cloud enables it, so agree it with the owner. The alternative is `openstack server migration abort`, then a cold migration in a window. Power off the node only after the list for that host is empty.""",
        commands="""openstack compute service list --service nova-compute        # state and status per node
openstack server list --all-projects --host compute-02       # everything that must move
openstack compute service set --disable --disable-reason "DIMM replacement" compute-02 nova-compute
openstack server migrate --live-migration --host compute-01 web-02
openstack server migration list --server web-02              # progress and ID
openstack server show web-02 -c status -c OS-EXT-SRV-ATTR:host   # admin view of where it is
openstack compute service set --enable compute-02 nova-compute   # after the repair""",
        machine="openstack-drain-hypervisor",
        run=("openstack hypervisor list", "openstack server show web-02"),
        failures=(
            ("Live migration fails with No valid host was found", "Check destination capacity, disabled nodes, aggregates and CPU compatibility", "Free or add a compatible destination and retry"),
            ("Server returns to the source and the migration shows error", "nova-compute logs on both nodes for the migration ID", "Fix the connectivity, storage or CPU model problem the destination log reports"),
            ("Migration never converges", "migration list shows remaining memory not falling", "Force completion with the owner's agreement or abort and cold migrate"),
            ("Compute node is down with servers still recorded on it", "Confirm through out-of-band management that it is powered off", "Fence the host, then evacuate its servers"),
        ),
        real="""Maintenance is scheduled and tenants are told that live migration is normally transparent but not guaranteed. Automation loops over the servers with a concurrency limit, checks health after each and stops on the first error. Monitoring of the node is silenced only for the window, while service probes on the moved servers stay active. The hardware team works from the server's serial number and management controller logs, and Ansible (often Kolla-Ansible) redeploys or verifies agents before the node is enabled again. Instance HA tools such as Masakari handle unplanned failures where operators have deployed them.""",
        quiz=(
            ("Why disable the compute service before migrating?", "So the scheduler places nothing new on the node", ("So running servers power off cleanly", "So live migration becomes a cold migration", "So quotas are released"), "Disabling affects scheduling only."),
            ("When is evacuate the right operation?", "The source host is down and fenced", ("The source host is healthy but busy", "A server needs a bigger flavor", "A planned patch of a running node"), "Evacuate rebuilds elsewhere and assumes the source is dead."),
            ("How do you prove the node is empty?", "List servers for that host across all projects", ("Check that the service shows disabled", "Ping the node's management address", "Look at your own project's server list"), "Other projects' servers are invisible without all-projects."),
        ),
    ),
}
