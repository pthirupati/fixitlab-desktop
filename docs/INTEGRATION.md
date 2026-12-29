# How the technologies are connected

One environment is one lab session. Each console saves its own state through `sim_store`; this page records what
crosses from one technology to another, and what does not. A link is listed only where code makes a change in one
change the behaviour of another. A page that only lists another module's data is marked as a view.

## The shared mechanism

| Part | What it does | Where |
|---|---|---|
| Resource index | Every registered engine turns its saved state into rows (server, VM, disk, database, ...) with status | `sim_store.py`, `sim_adapters.py` |
| Server registry | Host names, addresses and power of the lab's servers; the session's primary server is the terminal's | `server_identity.py` |
| Environment directory | Machines that went down, platform-to-guest machine events, directory users, DNS names, cloud firewall verdicts | `company_env.py` |
| Guest | Applies the machine events of the machine a terminal is on before the next line | `guest_platform.py` |
| Event feed | A row that appears, disappears or changes status is published to the environment | `sim_store._publish_changes` |

A fault that a lab starts with is not carried into other technologies: only changes made after a console was opened
are. So one lab's seeded fault cannot break another graded lab's solution.

## Technology matrix

Columns: identity and inventory (**Id**), network and DNS (**Net**), users and roles (**Users**), storage and backup
(**Data**), monitoring (**Mon**), security findings (**Sec**), events and tickets (**Ev**), failure propagation
(**Fail**). Entries name what is connected; `-` means nothing crosses.

Notes used below:

- **T** - the lab runs in the Linux terminal. Its server gets platform power and size changes, AD accounts
  (`id`, `getent`, `ssh` refusal), names made in a DNS console or Windows DNS, cloud firewall rules on `ssh`, and
  outages (`ping`, `ssh`).
- **R** - the engine's machines are rows in the resource index, so they show in the company view and on the event
  feed, and a machine reported down takes monitoring targets down.
- **G** - risky actions pass the ITSM change gate (`apps/itsm/gate.py` or `change.py`).

| Folder (`simulation_type`) | Id | Net | Users | Data | Mon | Sec | Ev | Fail |
|---|---|---|---|---|---|---|---|---|
| linux, rhel-linux, shell-script (rhel, generic) | primary server | T | T | T; disks from vSphere, AWS, OpenStack, Azure, GCP | floor and platform state | - | T | T |
| database, mysql, postgresql, sqlite (database, python) | primary server | T | T (database logins are separate) | database backups stay in the lab | - | - | - | T |
| python, java, javascript, nodejs, react, html, ai-ml, data-science, fde (python, java, node...) | primary server where it runs in the terminal | T | T | - | - | - | - | T |
| java, javascript, html parts of type secops; security, cybersecurity, devsecops-supplychain, soc (144 of 174), devops and gitops (secops) | - | - | - | - | - | stays in the lab | - | - |
| prompt-engineering, opentelemetry, service-mesh (generic) | - | - | - | - | - | - | - | - |
| ansible (secops, ansible-awx) | AWX inventory in the registry | - | - | - | - | - | G (awx) | AWX: down machines are unreachable |
| aws | R, registry | security groups gate `ssh`; DNS names resolve | IAM stays in AWS | EBS, S3 and RDS protection in the company view | R | - | G, R | power, reboot, size, terminate reach the guest and clusters |
| azure | R, registry | NSG rules gate `ssh`; DNS names resolve | Entra users stay in Azure | disks reach the guest; disk protection view | R | - | G, R | as AWS |
| gcp | R, registry | deny rules gate `ssh`; DNS names resolve | IAM stays in GCP | disks reach the guest; disk, bucket, SQL protection view | R | - | G, R | as AWS |
| openstack | R, registry | security groups gate `ssh` | Keystone stays | volumes reach the guest; no protection view | R | - | G, R | as AWS |
| vmware | R, registry | DNS names resolve | vCenter users stay | datastores backed by NetApp and Dell arrays; Commvault protects VMs (`cv-vmware-*` labs); disks and NICs reach the guest | R | - | G, R | power, reset, snapshot revert, size, delete reach the guest; Kubernetes in cross-technology labs |
| datacenter | R, registry, serials | - | - | - | floor servers are scrape targets | - | G, R | server down reaches the terminal, Kubernetes, AWX, Commvault |
| baremetal, ai-infra (baremetal) | R, registry | - | - | - | R | - | R | power reaches the guest |
| gpu, amd, ai-infra (gpu) | R | - | - | - | DCGM targets from the GPU hall | - | R | a GPU hall fault shows in monitoring |
| kubernetes | R, nodes in the registry | - | cluster RBAC stays | - | R | - | R | node follows its floor server or an outage; VM power in cross-technology labs |
| docker | R | - | - | - | - | - | R | - |
| netapp, dellemc | R, registry | - | - | LUNs and volumes back vSphere datastores and bare metal | R | - | R | array faults reach datastores and hosts |
| commvault | R (clients) | - | console users stay | VMs (`cv-vmware-*`) | R | - | R | a backup of a machine that is down fails and says why |
| windows | host in the registry | DNS zones resolve in terminals | AD users and groups honoured in terminals | disks from vSphere (cross-technology labs) | - | - | - | - |
| prometheus, grafana (monitoring) | reads R | - | - | - | it is the monitor | - | alerts stay | targets follow down machines |
| soc (soc type) | assets | - | - | - | - | findings in the company view | R | quarantine shows as maintenance |
| networking (netlab, vyos), nmap, wireshark | netlab devices in R | own topology | - | - | - | nmap and wireshark findings stay in the lab | - | - |
| terraform | servers in the registry | - | - | runs against the AWS engine | - | - | G | - |
| peoplesoft | - | - | - | - | - | - | - | - |

## Platform by action

What the guest does after an action made in a platform console. "Works" rows are covered by
`backend/tests/test_platform_guest.py` or `test_interconnect.py` unless the note says otherwise. A new boot is the
same code as the in-guest `reboot`: uptime, `/proc/uptime`, `who -b`, `last reboot`, the journal, services that are
not enabled stopped.

| Action | vSphere | AWS | Azure | GCP | OpenStack | Data centre BMC | MAAS |
|---|---|---|---|---|---|---|---|
| Reboot, reset, power cycle | works | works | works | works | works | works | works (power off and on) |
| Stop then start | works | works | works | works | works | works | works |
| SSH session dropped | works | same code, not tested | same | same | same | same | same |
| CPU and RAM resize | works | works (`nproc`) | works | same code, not tested | works | not possible: hardware change is not modelled | not possible |
| Disk attach | works (after a rescan) | existing bridge | works | works | existing bridge, not tested | not possible | not possible |
| Disk detach | works, not tested | existing bridge | works | works | existing bridge, not tested | - | - |
| NIC or address change | lab VM NIC (existing bridge) | not connected | address events, not tested | same | same | - | - |
| Snapshot revert | works (guest state of this session) | not connected | not connected | not connected | not connected | - | - |
| Rename | no guest effect, as on a real platform | | | | | | |
| Delete or terminate | works | works | same code, not tested | works | works | - | - |

## What is still not connected

- **Guest fidelity.** A vSphere snapshot keeps the guest as it was at the first command after the snapshot was
  taken, and only until the app restarts. Kernel command lines, dmesg and process ids after a platform reboot are whatever the
  in-guest reboot produces; they have no test of their own.
- **Wrong machine.** The older resize, disk and power bridges (AWS, OpenStack, Azure, GCP, data centre) are not tied
  to one machine: a change to another cloud server can still show on the lab's terminal.
- **Windows.** The Windows console host is not a VM of any platform, so no platform action reboots it.
- **Containers and Kubernetes nodes.** A node has no guest of its own to show a new uptime; containers are not
  restarted by a host reboot.
- **Users and roles** are honoured only by the terminal. vCenter, AWX, Commvault, Kubernetes and the clouds keep
  their own users.
- **Catalogue.** Consoles are not seeded from the company catalogue: each starts with its own machine names, so two
  consoles share a machine only when the names match. There is not yet one server record.
- **Backup.** Commvault cannot back up cloud instances, buckets or databases. The company view shows whether each
  has a snapshot, versioning or automated backups. OpenStack volumes are not covered.
- **Monitoring** does not discover new cloud instances as scrape targets.
- **Stand-alone technologies.** PeopleSoft, the SecOps-style labs, mesh, OpenTelemetry, prompt engineering, nmap,
  Wireshark and CI/CD keep their own state. The programming tracks connect only through the server their code runs on.
