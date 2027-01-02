# How the technologies are connected

One environment is one lab session. Each console saves its own state through `sim_store`; this page records what
crosses from one technology to another, and what does not. A link is listed only where code makes a change in one
change the behaviour of another. A page that only lists another module's data is marked as a view.

## One event bus, one dependency graph

`labs/provisioner/simulation/event_bus.py` is the one path a change takes out of the place where it happened.

| Source | How it reaches the bus |
|---|---|
| Any console | `sim_store` compares the resource rows on every save; a row that goes from healthy to degraded, down or gone is recorded, and dropped when it is healthy again |
| Terminal | `shutdown`, `poweroff`, `reboot`, and watched services of a company machine stopping or starting |
| Injected fault, drill, or anything that changes no resource | `event_bus.emit(env_id, name, "down"\|"degraded"\|"up", source=..., reason=..., kind=..., unit=...)` |

`itsm/company.py` lays those faults on the CMDB and propagates them along `depends_on` (a cluster degrades with a lost
node and is down when all are). `itsm/operations.py` derives alerts from that view and keeps one incident per cause:
priority from the business services lost, SLA clock, affected items, recovery order and runbook. A symptom gets no
incident of its own. When every affected item is healthy the incident is resolved, unless someone has taken it up.
A scored lab opens its incident when it starts, so a seeded fault is on record; it is not an event on the bus, so it
raises no company alert (hardware labs excepted, below). Failure drills need a company change (`docs/ITIL.md`); they
are kept in the user's company environment and also reach running environments that are not scored. Everything is
simulated.

## Hardware faults

A physical machine is the floor's server (`esxi-01`, `esxi-02`, `gpu-node-01`, and `gpu-h100-02` once the
environment's cluster has `gpu-worker-2`). The Kubernetes node, the ESXi host, the CMDB record and the monitoring
target on it are the same hardware, so a fault is kept once, in `simulation/hw_faults.py`, and each of them reads it.

| Where | What it shows |
|---|---|
| Data center floor | failed part, BMC sensors and event log; the part cannot be replaced until the machine is drained and a change is approved |
| vCenter, Kubernetes | host alarm and HA restart; `GpuHealthy` condition, event and fewer GPUs |
| Lab terminal, `ssh` to the node, BMC console | the same `nvidia-smi`, `amd-smi`, `dmesg`, `ipmitool`, `esxcli` output (`simulation/hw_shell.py`) |
| Monitoring | a firing `hardware` alert rule until the repair |
| ITSM | an incident on the machine's configuration item, both for a fault raised on the floor and for one a hardware lab (`xt-hw-*`) starts with; it can be resolved only after the repair |

A floor opened from a lab of another technology has every server in service, as vCenter shows it. The data center
labs' own seeded faults stay in their lab.

A GPU lab's server, `gpu-node-07`, is racked on the same floor and is a node of the company cluster
(`vmware_sim/gpu_cluster.py`). Faults raised on the floor reach the node and its shell; a fault the lab starts with shows
on the floor. The Kubernetes console and a terminal of the node list the same nodes, and cordon, drain, describe and pod
commands about it work from either side. The node's own model stays the record that the lab grades: the company's
workloads are not placed on it. `kubectl` and the mesh tools on a lab terminal of another
technology read the same cluster as that lab's Kubernetes console (mesh, OpenTelemetry and GKE labs read their own
lab's cluster).

The Git and Redis technologies and the platform commands added with them run in the lab terminal; they publish no
rows and take part through their host, like other terminal labs.

What a fault or a power action does:

| Event | What happens |
|---|---|
| A GPU is lost | The node allocates one GPU fewer. A pod holding that card stays on the node: its container exits (139) and is restarted with back-off (`CrashLoopBackOff`), or the pod is `Failed` with `restartPolicy: Never`. It is not evicted. After a node reboot the kubelet refuses a pod it cannot give the card to (`UnexpectedAdmissionError`) |
| Network adapter or link fault | The Kubernetes node on the server is `NotReady` until the part is replaced |
| Other failed parts | The node stays `Ready` with a `HardwareHealthy False` condition |
| Server off (BMC, shell, vCenter) | No view reaches it; power on is a new boot |
| ESXi host reboot or shutdown | In vCenter it needs maintenance mode (also `esxcli system shutdown`); the floor, vCenter and the host's shell show the same boot. VMs move with HA, or restart with their host |
| Reboot typed over `ssh` | Done to that machine on its platform, not to the lab's server |
| Reboot typed inside a cloud instance | The instance stays running; the cloud console counts the boot and logs `Guest OS reboot of <name>` (EC2 events and `cloudtrail lookup-events`, Azure activity log, GCP operations and `logging read`). Nothing a lab grades changes |

## Product and topic labs

The labs that work a product through its own commands (`labs/tracks/prod_*.py`, `vmware_sim/windows_product.py`) and the
topic labs that work on a project folder (`labs/tracks/dev_*.py`) join the
company from their declarations (`labs/tracks/product_company.py`), with no list of their own.

| Where | What it shows |
|---|---|
| CMDB | Hosts and assets the lab holds are configuration items; a host the company already has is that record, not a second one. One item per lab carries its fault and depends on the company hosts the lab names |
| Data center view | Physical hosts of a lab (bare metal, backup and storage nodes, compute nodes) are racked like any other |
| Monitoring and ITSM | When the lab starts, the item is degraded on the event bus: an alert, and the lab's incident names the item. When every task and the constraint are true the alert clears and the incident resolves (it waits for an open change to be closed, and is left to the learner once they have taken it up) |
| Change control | Each changing subcommand, and each write of a live file of a topic lab, has a class and needs an approved change (`docs/ITIL.md`) |

Limits: the items are the lab's declared objects, not machines of another console, so what a lab's command changes is
not carried into vCenter, the cloud, storage or backup consoles, and their actions do not change the lab's objects. A
lab's fault stays on its own item and degrades nothing else. Topic labs of the sandbox technologies (shell scripting,
Java, Wireshark) have their configuration item but, by the change policy, no alert, incident or change. Coding labs are
the learner's sandbox: they get the lab ticket every lab gets, and no incident or change.

## The shared mechanism

| Part | What it does | Where |
|---|---|---|
| Resource index | Engines that have an adapter turn their saved state into rows (server, VM, disk, database, workload, ...) with status: vSphere, AWS, Azure, GCP, OpenStack, Kubernetes, Docker, NetApp, Dell EMC, Commvault, data center, GPU hall, GPU server, bare metal, SOC, monitoring, netlab, CI/CD and mesh. AI/ML, data science, AWX, Terraform, Windows, PeopleSoft, SecOps, nmap, Wireshark, OpenTelemetry and VyOS publish rows for their applications, jobs and captures, which reach the event feed; only the Windows host is a machine in the company view. nmap lists only hosts a scan has found | `sim_store.py`, `sim_adapters.py` |
| Server registry | Host names, addresses and power of the lab's servers; the session's primary server is the terminal's | `server_identity.py` |
| Environment directory | Machines that went down, platform-to-guest machine events, directory users, DNS names, cloud firewall verdicts | `company_env.py` |
| Machine record | One name, address and state per company machine for consoles and terminals; `web01`, `db01` and `app01` are aliases, so graded labs keep their names | `company_machines.py` |
| Guest | Applies the machine events of the machine a terminal is on before the next line | `guest_platform.py` |
| Event feed | A row that appears, disappears or changes status is published to the environment | `sim_store._publish_changes` |

A fault that a lab starts with is not carried into other technologies: only changes made after a console was opened
are (a machine counts as down only once it *went* down, in monitoring, the company view and `ssh` alike). So one lab's
seeded fault cannot break another graded lab's solution. Figures read from hardware (the DCGM exporter) show that
hardware as it is, seeded faults included.

## End-to-end projects

The capstone projects (`tutorials/lessons/capstones.py`) are one environment each: every console of the project and the
terminal use one session id (`tutorials/lesson_consoles_projects.py`), so the links below apply between their stages.
`chg` publishes the incident desk's change gate for that session.

## Rules that apply to every console

| Rule | What it does | Where |
|---|---|---|
| One machine | The older console-to-terminal bridges act only for the server the terminal runs on; any other machine gets its changes through the machine events. A console mirroring a machine never makes it the lab's server | `company_env.lab_machine` |
| Directory accounts | A disabled or locked Active Directory account cannot sign in to any console or keep working in it; a member of a read-only, auditors or viewers group can look but not change. Accounts the directory does not know are the console's own. An account disabled or locked after signing in is refused the console's state as well as its actions; `logout` leaves the account in every console, and the frontend sends it when the state is refused | `vmware_sim/company_gate.py` |
| Directory roles | Company directory groups give vCenter, AWS, Azure, GCP, OpenStack and Kubernetes roles (admin, operator, viewer; no role group means viewer). The roles show in each console's access list and are enforced on its actions. In the learner's own cluster workspace they apply after signing in as a directory account. Graded console states are left alone | `vmware_sim/company_roles.py`, `k8s_identity.py` |
| Company network | PeopleSoft, CI/CD, service mesh, OpenTelemetry, SecOps, nmap, Wireshark and prompt engineering are reached through their host: an outage, a DNS record pointing elsewhere or an explicit NSX deny rule refuses them, and Prometheus probes them (job `blackbox`) once used | `vmware_sim/company_net.py` |
| Hosting | PeopleSoft, CI/CD, service mesh and the SecOps labs run on a company machine (PeopleSoft on `db-prod-01`, the others on `app-prod-01`; OpenTelemetry, nmap and Wireshark on `monitor-prod-01`). While it is down they refuse actions; what is done in them is on the event feed | `company_gate.HOSTED` |
| Discovery | A machine made in a cloud or vSphere console becomes a Prometheus scrape target, and goes when deleted | `monitoring_engine._discover` |
| GPU figures | Each GPU server of the environment (GPU labs and the GPU hall) has a `dcgm-exporter` target; `DCGM_FI_DEV_GPU_TEMP`, `_POWER_USAGE`, `_GPU_UTIL`, `_FB_USED` and `_ECC_DBE_VOL_TOTAL` answer PromQL queries, instant and range (utilisation and memory only where that model has them) | `monitoring_engine._merge_hardware`, `_merge_dcgm` |
| Deployments | After the learner acts in CI/CD or the service mesh, their healthy Deployments are listed in the environment's Kubernetes console and follow their health. Scaling or re-imaging one there is written back to the console that deployed it. A graded cluster is never changed | `vmware_sim/fabric_k8s.py` |
| Docker host | The Docker console's daemon runs on `app-prod-01`: while that machine is down the console refuses actions and its containers are stopped; afterwards those with restart policy `always` or `unless-stopped` run again. A pull of a tag the environment's CI/CD registry does not hold fails | `company_gate.DAEMONS` |
| Ticket team actions | A disk or NIC added by a ticket is on the lab server's VM in vCenter and in the guest; a port is opened in the cloud rules or NSX firewall in front of the server; a file restore with no live terminal is kept and laid down at the next rescan or reboot | `itsm/engine.py`, `itsm/firewall.py` |
| Change control | Every console action route and terminal classifies what is asked (reboot, power off, delete, firewall, network, access, storage, deploy and so on) and applies the change policy, MAAS, Kubernetes, NetApp, Dell EMC and Commvault included. Which environments are governed and what is pre-approved is in `docs/ITIL.md` | `itsm/policy.py`, `vmware_sim/company_gate.py`, `itsm/change.py` |
| Cloud backup | Commvault (Protect, Cloud) keeps and restores cloud instances, disks, volumes, buckets and databases, with the guest's data for instances and data disks, under policies with a schedule and retention | `vmware_sim/cloud_protect.py` |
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
  feed, and a machine that goes down takes monitoring targets down.
- **G** - some actions pass the ITSM change gate (the "Change control" rule above lists them).

| Folder (`simulation_type`) | Id | Net | Users | Data | Mon | Sec | Ev | Fail |
|---|---|---|---|---|---|---|---|---|
| linux, rhel-linux, shell-script (rhel, generic) | primary server | T | T | T; disks from vSphere, AWS, OpenStack, Azure, GCP | floor and platform state | - | T | T |
| database, mysql, postgresql, sqlite (database, python) | primary server | T | T (database logins are separate) | database backups stay in the lab | - | - | - | T |
| python, java, javascript, nodejs, react, html, ai-ml, data-science, fde (python, java, node...) | primary server where it runs in the terminal | T | T | - | - | - | - | T |
| java, javascript, html parts of type secops; security, cybersecurity, devsecops-supplychain, soc (144 of 174), devops and gitops (secops), ansible (secops, 150 labs) | host | DNS, firewall | directory | - | host | stays in the lab | actions | unusable while its host is down |
| prompt-engineering (generic) | model gateway host | DNS, firewall | - | - | probe | - | use | refused while the gateway is unreachable |
| opentelemetry, service-mesh (generic) | host | DNS, firewall | directory | - | host | - | actions | unusable while its host is down |
| ansible (ansible-awx) | AWX inventory in the registry | - | - | - | - | - | G (awx) | AWX: down machines are unreachable |
| ansible (rhel), other rhel labs of technology folders | as linux | T | T | T | floor and platform state | - | T | T |
| devops, gitops (devops: CI/CD) | host | DNS, firewall | directory | - | host; deploys listed in Kubernetes | stays in the lab | G, actions, R | unusable while its host is down |
| ai-ml (ai-agent), data-science (data-dashboard) | host | DNS, firewall | directory | - | host | - | actions | unusable while `app-prod-01` is down |
| aws | R, registry | security groups gate `ssh`; DNS names resolve | directory; IAM users stay in AWS | EBS, S3 and RDS protection in the company view | R | - | G, R | power, reboot, size, terminate reach the guest and clusters |
| azure | R, registry | NSG rules gate `ssh`; DNS names resolve | directory; Entra users stay in Azure | disks reach the guest; disk protection view and Commvault | R | - | G, R | as AWS |
| gcp | R, registry | deny rules gate `ssh`; DNS names resolve | directory; IAM users stay in GCP | disks reach the guest; disk, bucket, SQL protection view and Commvault | R | - | G, R | as AWS |
| openstack | R, registry | security groups gate `ssh` | directory; Keystone users stay | volumes reach the guest; Commvault | R | - | G, R | as AWS |
| vmware | R, registry | DNS names resolve | directory | datastores backed by NetApp arrays (`na-*`, `ontap-*` labs) or Dell arrays (`dellemc-vmware-*` labs), standalone otherwise, except that in an unscored environment with both consoles `ds-01` and `ds-02` name the company array and are linked by that; Commvault discovers, backs up and restores the VMs; disks and NICs reach the guest | R | - | G, R | power, reset, snapshot revert, size, delete reach the guest; Kubernetes in cross-technology labs |
| datacenter | R, registry, serials | - | - | - | floor servers are scrape targets; GPU hall through DCGM | - | G, R | server down reaches the terminal, Kubernetes, AWX, Commvault |
| baremetal, ai-infra (baremetal) | R, registry | - | - | - | R | - | R | power reaches the guest |
| gpu, amd, ai-infra (gpu), baremetal (gpu) | R | - | - | - | `dcgm-exporter` target and `DCGM_FI_*` figures | - | R | a GPU off the bus stops reporting; a hall server that goes down takes its targets down |
| kubernetes | R, nodes in the registry; CI/CD and mesh deployments | - | directory sign-in; cluster RBAC stays | - | R | - | R | node follows its floor server or an outage; VM power in cross-technology labs |
| docker | R; daemon on `app-prod-01` | - | - | - | - | - | R | console refused while its host is down |
| netapp, dellemc | R, registry | - | - | LUNs and volumes back vSphere datastores and bare metal | R | - | R | array faults reach datastores and hosts |
| commvault | R (clients) | - | directory | vCenter VMs, cloud instances, disks, buckets and databases | R | - | R | a backup of a machine that is down fails and says why |
| windows | host in the registry | DNS zones resolve in terminals | AD users and groups honoured in terminals | disks from vSphere (cross-technology labs) | - | - | - | - |
| prometheus, grafana (monitoring) | reads R | - | - | - | it is the monitor | - | alerts stay | targets follow down machines |
| soc (soc type) | assets | - | - | - | - | findings in the company view | R | quarantine shows as maintenance |
| networking (netlab) | devices in R, always `up` (a view only) | own topology; DNS, firewall to its host | directory | - | host | - | actions | unusable while `monitor-prod-01` is down |
| networking (vyos) | host | own topology; DNS, firewall to its host | directory | - | host | - | actions | unusable while `monitor-prod-01` is down |
| nmap, wireshark | host | DNS, firewall; own captures and targets, and the company machines as they are now (unscored) | directory | - | host | findings stay in the lab | actions | unusable while their host is down |
| terraform | servers in the registry | - | - | runs against the AWS engine | - | - | G | - |
| peoplesoft | host | DNS, firewall | directory | - | host | - | actions | unusable while `db-prod-01` is down |

## Platform by action

What the guest does after an action made in a platform console. "Works" rows are covered by
`backend/tests/test_platform_guest.py`, `test_interconnect.py`, `test_interconnect_round2.py`, `_round3.py` or `_round4.py`
(not every cell has a test of its own). A new boot is the
same code as the in-guest `reboot`: uptime, `/proc/uptime`, `who -b`, `last reboot`, the journal, services that are
not enabled stopped.

| Action | vSphere | AWS | Azure | GCP | OpenStack | Data centre BMC | MAAS |
|---|---|---|---|---|---|---|---|
| Reboot, reset, power cycle | works | works | works | works | works | works | works (power off and on) |
| Stop then start | works | works | works | works | works | works | works |
| SSH session dropped | works | works | works | works | works | works | works |
| CPU and RAM resize | works | works | works | works | works | not possible: not modelled | not possible |
| Disk attach | works (after a rescan) | works | works | works | works | not possible | not possible |
| Disk detach | works | works | works | works | works | - | - |
| NIC add or remove, address change | works for the lab VM NIC | interface attach and detach | NIC attach, detach, private address | interface add and remove | interface attach and detach | cable unplug only | - |
| Snapshot revert | works, kept across app restarts | replace root volume | swap OS disk | restore boot disk | rebuild from image | not possible: physical servers | - |
| Rename | no guest effect, as on a real platform | | | | | | |
| Delete or terminate | works | works | works | works | works | - | - |

After a platform reboot, runtime `sysctl` settings, `tmpfs` mounts and runtime firewall rules are gone, processes
have new ids and `dmesg` starts again (tested on vSphere; the code is the same for every platform). The kernel
changes only if a patched one was waiting.

## What is still not connected

- **Engines with their own models.** AI/ML, data science, netlab, VyOS and the GPU server console run on company
  machines (refused while the host is down, probed by monitoring) but keep their own data; nothing else changes it.
- **Service mesh, OpenTelemetry and CI/CD** keep cluster models of their own. Scale and image changes made in the
  Kubernetes console to their Deployments reach them; deleting one there does not (it is applied again, as a GitOps
  controller would). OpenTelemetry's services are not listed in the cluster. Outside scored labs CI/CD's Deployments
  also run as containers on the Docker console.
- **Docker** restarts containers after a platform start of its host or a `reboot` typed on it, for restart policy
  `always` or `unless-stopped`. `docker` typed in the lab terminal is not affected.
- **Application rows.** The rows of the application consoles do not raise company alerts or incidents: their names are
  not configuration items.
- **Bare metal (MAAS)** uses no array.
- **Names.** Consoles still seed machines of their own besides the company catalogue; only the catalogue names and
  their aliases are one record.
- **Roles** are a command level (read, operate, administer), not IAM policy documents or Kubernetes RBAC objects. The
  cluster console inside a graded lab only gates directory sign-ins.
- **SOC quarantine.** Quarantining an asset shows as maintenance; it does not cut the machine off.
- **The GPU lab node** takes only the company's two AI workloads (namespace `company-ai`), at a priority below the
  node's own work: they take cards that work leaves free, wait when there is none, and are not part of what the lab
  grades. They hold their card between batches, so `nvidia-smi` shows no process for them. Edits made to mirrored
  objects in the Kubernetes console, other than the commands forwarded to the node, are replaced by the node's record at
  the next refresh.
- **Cloud instances** are not on the data center floor.
- **Cloud Shell** reads `az`, `gcloud` and `gsutil` with the same engine as the lab terminal, but is not a shell: no
  pipes or redirects. `kubectl` in the Google Cloud Shell is the GCP engine's, not the terminal's cluster.
- **Product labs** (`labs/tracks/prod_*.py`, the Windows product labs) keep their own objects. None of them reads or
  changes a console engine's machines.
- **Lesson machines, CI/CD and GitOps labs, and the `oc`, `cilium` and cluster add-on labs** each plant a small cluster
  of their own: a pipeline target or a separate platform, not the company cluster.
- **Kubernetes nodes** follow the machine they are placed on, with their own uptime and container restarts, but have
  no full guest.
- **Physical data centre servers** have no snapshot revert, and their only NIC fault is an unplugged cable.
- **Windows.** The Windows console host is not a VM of any platform.
- **PromQL** has no staleness, stored history, or native histograms: a range query evaluates the model at each step.
- **Cloud backup** copies the guest's data as it is at the terminal's first command after the backup.
- **Snapshots.** A vSphere snapshot holds the guest as it was at the first command after it was taken.
- **New NIC and restore actions** are in the consoles only; the platform CLIs have no command for them.
- **Programming tracks** connect only through the server their code runs on.
