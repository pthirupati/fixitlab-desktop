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

## End-to-end projects

The capstone projects (`tutorials/lessons/capstones.py`) are one environment each: every console of the project and the
terminal use one session id (`tutorials/lesson_consoles_projects.py`), so the links below apply between their stages.
`chg` publishes the incident desk's change gate for that session.

## Rules that apply to every console

| Rule | What it does | Where |
|---|---|---|
| One machine | The older console-to-terminal bridges act only for the server the terminal runs on; any other machine gets its changes through the machine events. A console mirroring a machine never makes it the lab's server | `company_env.lab_machine` |
| Directory accounts | A disabled or locked Active Directory account cannot sign in to any console or keep working in it; a member of a read-only, auditors or viewers group can look but not change. Accounts the directory does not know are the console's own | `vmware_sim/company_gate.py` |
| Hosting | PeopleSoft, CI/CD, service mesh and the SecOps labs run on a company machine (PeopleSoft on `db-prod-01`, the others on `app-prod-01`; OpenTelemetry, nmap and Wireshark on `monitor-prod-01`). While it is down they refuse actions; what is done in them is on the event feed | `company_gate.HOSTED` |
| Discovery | A machine made in a cloud or vSphere console becomes a Prometheus scrape target, and goes when deleted | `monitoring_engine._discover` |
| Cloud backup | Commvault (Protect, Cloud) backs up and restores cloud instances, disks, volumes, buckets and databases: the object's definition, not disk contents | `vmware_sim/cloud_protect.py` |
| Company names | The catalogue's host names resolve in every terminal | `company_env.dns_lookup` |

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
| java, javascript, html parts of type secops; security, cybersecurity, devsecops-supplychain, soc (144 of 174), devops and gitops (secops) | host | - | directory | - | host | stays in the lab | actions | unusable while its host is down |
| prompt-engineering (generic) | - | - | - | - | - | - | - | - |
| opentelemetry, service-mesh (generic) | host | - | directory | - | host | - | actions | unusable while its host is down |
| ansible (secops, ansible-awx) | AWX inventory in the registry | - | - | - | - | - | G (awx) | AWX: down machines are unreachable |
| aws | R, registry | security groups gate `ssh`; DNS names resolve | directory; IAM users stay in AWS | EBS, S3 and RDS protection in the company view | R | - | G, R | power, reboot, size, terminate reach the guest and clusters |
| azure | R, registry | NSG rules gate `ssh`; DNS names resolve | directory; Entra users stay in Azure | disks reach the guest; disk protection view and Commvault | R | - | G, R | as AWS |
| gcp | R, registry | deny rules gate `ssh`; DNS names resolve | directory; IAM users stay in GCP | disks reach the guest; disk, bucket, SQL protection view and Commvault | R | - | G, R | as AWS |
| openstack | R, registry | security groups gate `ssh` | directory; Keystone users stay | volumes reach the guest; Commvault | R | - | G, R | as AWS |
| vmware | R, registry | DNS names resolve | directory | datastores backed by NetApp and Dell arrays; Commvault protects VMs (`cv-vmware-*` labs); disks and NICs reach the guest | R | - | G, R | power, reset, snapshot revert, size, delete reach the guest; Kubernetes in cross-technology labs |
| datacenter | R, registry, serials | - | - | - | floor servers are scrape targets | - | G, R | server down reaches the terminal, Kubernetes, AWX, Commvault |
| baremetal, ai-infra (baremetal) | R, registry | - | - | - | R | - | R | power reaches the guest |
| gpu, amd, ai-infra (gpu) | R | - | - | - | DCGM targets from the GPU hall | - | R | a GPU hall fault shows in monitoring |
| kubernetes | R, nodes in the registry | - | directory sign-in; cluster RBAC stays | - | R | - | R | node follows its floor server or an outage; VM power in cross-technology labs |
| docker | R | - | - | - | - | - | R | - |
| netapp, dellemc | R, registry | - | - | LUNs and volumes back vSphere datastores and bare metal | R | - | R | array faults reach datastores and hosts |
| commvault | R (clients) | - | directory | VMs (`cv-vmware-*`) | R | - | R | a backup of a machine that is down fails and says why |
| windows | host in the registry | DNS zones resolve in terminals | AD users and groups honoured in terminals | disks from vSphere (cross-technology labs) | - | - | - | - |
| prometheus, grafana (monitoring) | reads R | - | - | - | it is the monitor | - | alerts stay | targets follow down machines |
| soc (soc type) | assets | - | - | - | - | findings in the company view | R | quarantine shows as maintenance |
| networking (netlab, vyos) | netlab devices in R | own topology | directory | - | - | - | - | - |
| nmap, wireshark | host | own captures and targets | directory | - | host | findings stay in the lab | actions | unusable while their host is down |
| terraform | servers in the registry | - | - | runs against the AWS engine | - | - | G | - |
| peoplesoft | host | - | directory | - | host | - | actions | unusable while `db-prod-01` is down |

## Platform by action

What the guest does after an action made in a platform console. "Works" rows are covered by
`backend/tests/test_platform_guest.py` or `test_interconnect.py` unless the note says otherwise. A new boot is the
same code as the in-guest `reboot`: uptime, `/proc/uptime`, `who -b`, `last reboot`, the journal, services that are
not enabled stopped.

| Action | vSphere | AWS | Azure | GCP | OpenStack | Data centre BMC | MAAS |
|---|---|---|---|---|---|---|---|
| Reboot, reset, power cycle | works | works | works | works | works | works | works (power off and on) |
| Stop then start | works | works | works | works | works | works | works |
| SSH session dropped | works | works | same code, not tested | same | same | same | same |
| CPU and RAM resize | works | works | works | works | works | not possible: not modelled | not possible |
| Disk attach | works (after a rescan) | works | works | works | works | not possible | not possible |
| Disk detach | works | works | works | works | works | - | - |
| NIC or address change | lab VM NIC only | not connected | address change only, not tested | same | same | - | - |
| Snapshot revert | works, kept across app restarts | not connected | not connected | not connected | not connected | - | - |
| Rename | no guest effect, as on a real platform | | | | | | |
| Delete or terminate | works | works | works | works | works | - | - |

After a platform reboot, runtime `sysctl` settings, `tmpfs` mounts and runtime firewall rules are gone, processes
have new ids and `dmesg` starts again (tested on vSphere; the code is the same for every platform). The kernel
changes only if a patched one was waiting.

## What is still not connected

- **One server record** is partial. Consoles still seed their own machine names, so two consoles share a machine
  only when the names match; the catalogue gives names and addresses but does not rename what the labs teach.
- **Roles.** Only disabled, locked and read-only are honoured. IAM, Entra, Keystone, vCenter and Kubernetes roles
  are not derived from directory groups, and the learner's own cluster workspace is not gated.
- **Kubernetes nodes** follow the machine they are placed on (down and up) but have no guest: no uptime of their own,
  and containers are not restarted by a host reboot.
- **NIC and address changes** reach a guest only for the lab's vSphere VM, or when a console changes a machine's
  address.
- **Windows.** The Windows console host is not a VM of any platform.
- **Cloud backup** keeps definitions, not data, and is not on a schedule or storage policy.
- **Snapshots.** A vSphere snapshot holds the guest as it was at the first command after it was taken.
- **Prompt engineering** and the programming tracks connect only through the server their code runs on.
- **Stand-alone applications** depend on their host machine and report actions as events; they do not yet depend on
  the company network or firewall.
