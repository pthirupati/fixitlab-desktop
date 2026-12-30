@@ ai-infra-multi-gpu-clusters
== walkthrough
### Reading a port before blaming NCCL
`ibstat` answers the first question: is the link up at the speed you paid for? A port can be `Active` yet run at a lower rate after a bad cable or a mismatched switch setting, and the job then runs without errors, only slowly. Compare the `Rate` line with the same line on a healthy node.

Illustrative output (not captured from a live system):

```bash
$ ibstat mlx5_0
CA 'mlx5_0'
        Number of ports: 1
        Port 1:
                State: Active
                Physical state: LinkUp
                Rate: 100
                Base lid: 17
                Link layer: InfiniBand
```

On a fabric built for 200 Gb/s this node is at half speed. `Link layer: Ethernet` on the same command means the port is carrying RoCE, so the checks move to switch congestion settings instead of the subnet manager.

@@ ai-infra-vllm-triton
== walkthrough
### Checking readiness and the queue together
A green health check only says the server process answers. The vLLM metrics say whether it is keeping up: requests running, requests waiting, and how full the KV cache is (a fraction from 0 to 1). Metric names have changed between releases, so read your own `/metrics` output before writing alerts.

Illustrative output (not captured from a live system):

```bash
$ curl -s localhost:8000/metrics | grep -E '^vllm:(num_requests|kv_cache_usage)'
vllm:num_requests_running{model_name="demo"} 48.0
vllm:num_requests_waiting{model_name="demo"} 31.0
vllm:kv_cache_usage_perc{model_name="demo"} 0.98
```

This replica is healthy and saturated: the cache is nearly full, so new requests queue. Adding traffic only lengthens time to first token. Shorten the maximum context, cap output tokens or add a replica.

@@ ai-infra-datacenter-design
== walkthrough
### Measuring draw before committing a rack budget
Nameplate figures size the circuit; measured readings show what the workload really takes. Read the management controller while a representative job runs, and note the maximum as well as the current value. Not every server implements the DCMI power command.

Illustrative output (not captured from a live system):

```bash
$ sudo ipmitool dcmi power reading
    Instantaneous power reading:                  7420 Watts
    Minimum during sampling period:               2110 Watts
    Maximum during sampling period:               9880 Watts
    Average power reading over sample period:     7015 Watts
```

A rack planned from the 7,015 W average would be about 2.9 kW per server short of the observed 9,880 W peak. Across four servers that is more than 11 kW, enough to trip a feed exactly when all jobs step together.

@@ gpu-dc-nvidia-drivers
== concepts
### The layers that have to match
An upgrade breaks a node when one layer moves and its neighbour does not. The kernel module is built against one kernel; the user-space libraries and Fabric Manager must be the same release as the module.

```mermaid
flowchart TD
  k["running kernel"] --> m["nvidia kernel module (built per kernel)"]
  m --> u["user-space libraries (libcuda, NVML)"]
  m --> f["Fabric Manager (NVSwitch systems only)"]
  u --> t["container toolkit and CUDA applications"]
  f --> t
```

Read the diagram from the top when diagnosing: a module that is missing after a kernel update makes every check below it fail.
== walkthrough
### Confirming which module is really loaded
The package manager reports what is installed; `/proc` reports what is running. They differ between an upgrade and the next reboot.

Illustrative output (not captured from a live system):

```bash
$ cat /proc/driver/nvidia/version
NVRM version: NVIDIA UNIX x86_64 Kernel Module  550.90.07  Fri May 31 09:35:42 UTC 2024
GCC version:  gcc version 12.3.0 (Ubuntu 12.3.0-1ubuntu1~22.04)
```

If `apt` shows a newer driver than this line, the old module is still in memory and NVML calls report a driver/library version mismatch until you reboot.

@@ gpu-dc-thermal-throttling
== concepts
### From symptom to cause
The clock-limit reason decides which branch you follow, so read it before touching a limit.

```mermaid
flowchart TD
  s["clocks below expected"] --> r{"which reason is Active?"}
  r -- "SW Power Cap" --> p["compare power draw with the configured limit"]
  r -- "SW or HW Thermal Slowdown" --> c["inlet, fans or coolant, then the card"]
  r -- "HW Power Brake Slowdown" --> b["power supplies and the BMC event log"]
  r -- "Idle" --> i["no load on the GPU: check the job"]
```
== walkthrough
### Reading the reason flags
Newer drivers call this block `Clocks Event Reasons`; older ones call it `Clocks Throttle Reasons`. Several flags can be active at once.

Illustrative output (not captured from a live system):

```bash
$ nvidia-smi -q -i 3 -d PERFORMANCE
    Performance State                 : P0
    Clocks Event Reasons
        Idle                          : Not Active
        SW Power Cap                  : Not Active
        HW Slowdown                   : Active
            HW Thermal Slowdown       : Active
            HW Power Brake Slowdown   : Not Active
        SW Thermal Slowdown           : Active
```

Power is not limiting this GPU; heat is. Raising the power limit would make it worse.

@@ gpu-nvidia-zero-hero-m02-nvidia-drivers-and-cuda-toolkit
== walkthrough
### What the broken and fixed states look like
`dkms status` lists one line for each module and kernel pair. The thing to look for is whether the kernel from `uname -r` appears.

Illustrative output (not captured from a live system):

```bash
$ uname -r; dkms status
5.15.0-119-generic
nvidia/550.90.07, 5.15.0-113-generic, x86_64: installed
```

The running kernel is `-119`, but the module exists only for `-113`. Install `linux-headers-5.15.0-119-generic`, then run `sudo dkms autoinstall` and `sudo modprobe nvidia`. A second line for `-119` should appear.

@@ gpu-nvidia-zero-hero-m06-mig-and-multi-tenant-gpus
== walkthrough
### Seeing the instances a tenant will get
After creating instances, list the devices. The MIG UUID, not the parent GPU's index, is what you hand to a container or put in `CUDA_VISIBLE_DEVICES`.

Illustrative output (not captured from a live system):

```bash
$ nvidia-smi -L
GPU 0: NVIDIA A100-SXM4-40GB (UUID: GPU-11111111-2222-3333-4444-555555555555)
  MIG 3g.20gb     Device  0: (UUID: MIG-aaaaaaaa-0000-0000-0000-000000000001)
  MIG 3g.20gb     Device  1: (UUID: MIG-aaaaaaaa-0000-0000-0000-000000000002)
```

Two 20 GB instances suit two medium services. If no `MIG` lines appear, mode is enabled but no instances have been created yet, and CUDA programs find nothing to run on.

@@ gpu-nvidia-zero-hero-m07-ai-training-workload-basics
== concepts
### Where one step spends its time
Every step repeats the same chain. Whichever box is slowest sets the speed of the whole run, which is why a faster GPU does nothing for a job that waits on its data loader.

```mermaid
flowchart LR
  d["load and tokenise batch"] --> f["forward pass and loss"]
  f --> b["backward pass (gradients)"]
  b --> x["exchange gradients (multi-GPU)"]
  x --> o["optimizer step"]
  o --> d
```
== walkthrough
### Telling a starved GPU from a busy one
Sample utilisation once a second while training. One low sample is normal; a repeating pattern of zeros is a supply problem.

Illustrative output (not captured from a live system):

```bash
$ nvidia-smi dmon -s um -i 0 -c 4
# gpu     sm    mem    enc    dec     fb   bar1
# Idx      %      %      %      %     MB     MB
    0     98     61      0      0  30212     14
    0      0      0      0      0  30212     14
    0      0      0      0      0  30212     14
    0     97     60      0      0  30212     14
```

Memory stays allocated while compute sits idle, so the model is resident and waiting. Add loader workers or pre-tokenise the data. Columns vary with driver version.

@@ gpu-nvidia-zero-hero-m08-inference-optimization
== concepts
### The life of one request
The two phases stress different hardware, so they are tuned separately.

```mermaid
flowchart LR
  q["waiting queue"] --> p["prefill: whole prompt, compute-bound"]
  p --> d["decode: one token per step, bandwidth-bound"]
  d --> d
  d --> r["finished: KV blocks freed"]
  c["prefix cache"] -.-> p
```

A long prompt entering prefill can delay the decode steps of everyone already in the batch, which users see as a stutter in streaming output.
== walkthrough
### Reading the metrics under load
Run your load test, then look at the queue and the cache together. The names below are from current vLLM releases; older ones differ.

Illustrative output (not captured from a live system):

```bash
$ curl -s http://localhost:8000/metrics | grep -E '^vllm:(num_requests_waiting|kv_cache_usage|num_preemptions)'
vllm:num_requests_waiting{model_name="demo"} 12.0
vllm:kv_cache_usage_perc{model_name="demo"} 0.99
vllm:num_preemptions_total{model_name="demo"} 340.0
```

A rising preemption count means the scheduler is evicting running requests for lack of KV blocks and redoing their work later. Lower the concurrency or context limit before buying more GPUs.

@@ k8s-prod-security
== walkthrough
### Proving the permission and previewing the policy
Test what an identity cannot do as well as what it can. A server-side dry run of the enforce label then lists the existing pods that would break, without changing anything.

Illustrative output (not captured from a live system):

```bash
$ kubectl auth can-i get secrets -n shop --as=system:serviceaccount:shop:ci-deployer
no
$ kubectl label --dry-run=server --overwrite ns shop pod-security.kubernetes.io/enforce=restricted
Warning: existing pods in namespace "shop" violate the new PodSecurity enforce level "restricted:latest"
Warning: web-7c9d8: allowPrivilegeEscalation != false, unrestricted capabilities, runAsNonRoot != true, seccompProfile
namespace/shop labeled (server dry run)
```

Enforcement rejects new pods only; running ones stay until recreated. The failure therefore surfaces at the next rollout or node drain unless you fix the listed fields first.

@@ docker-compose-multi-service-apps
== concepts
### How a request travels through the stack
Only published ports are reachable from the host. Services talk to each other on the project network by service name and container port, so the database needs no `ports:` entry at all.

```mermaid
flowchart LR
  b["browser on host"] -->|"published 8000"| w["web service"]
  w -->|"db:5432 on the project network"| d["db service"]
  d --> v["named volume pgdata"]
  h["healthcheck: pg_isready"] -.-> d
```
== walkthrough
### Worked example: a first start you can verify
Start the web-plus-database stack with the health check in place, then confirm the order and the state instead of assuming it.

Illustrative output (not captured from a live system):

```bash
$ docker compose up -d
[+] Running 4/4
 ✔ Network shop_default    Created
 ✔ Volume "shop_pgdata"    Created
 ✔ Container shop-db-1     Healthy
 ✔ Container shop-web-1    Started
$ docker compose ps
NAME         IMAGE         SERVICE   STATUS                    PORTS
shop-db-1    postgres:16   db        Up 20 seconds (healthy)   5432/tcp
shop-web-1   shop-web      web       Up 14 seconds             0.0.0.0:8000->8000/tcp
```

`db` shows `5432/tcp` with no host address: it is reachable from `web` and not from outside. One detail makes the health check trustworthy: during first-time setup the Postgres image runs a temporary server that listens only on a local socket, so `pg_isready -h 127.0.0.1` avoids reporting healthy too early.
== pitfalls
### Troubleshooting a stack that will not come up
| Symptom | Cause | Fix |
|---|---|---|
| `port is already allocated` | Another process or project holds the host port | Change the left side of the mapping or stop the other stack |
| `dependency failed to start: container ... is unhealthy` | The health check never passed | `docker compose logs db`; check the test command and allow a longer `start_period` |
| Warning that a variable "is not set. Defaulting to a blank string" | No value in the shell or `.env` | Add it, or write `${VAR:?message}` so Compose stops instead |
| Web cannot reach the database on `localhost` | `localhost` is the web container itself | Use the service name, `db:5432` |
| New `POSTGRES_PASSWORD` is rejected | The image applies it only when the data directory is empty | Change it with `ALTER USER`, or for disposable data run `down -v` |

`docker compose config` prints the file after merging overrides and substituting variables. Read it first when behaviour does not match the YAML you think is in use; it also reveals secrets in clear text, so do not paste it into tickets.

@@ baremetal-bios-uefi-fundamentals
== walkthrough
### Reading the firmware boot entries
`efibootmgr` shows what the firmware will try, in order. `BootCurrent` is the entry that started the running system, which tells you whether this boot came from disk or from the network.

Illustrative output (not captured from a live system):

```bash
$ sudo efibootmgr
BootCurrent: 0001
Timeout: 1 seconds
BootOrder: 0002,0001
Boot0001* ubuntu
Boot0002* UEFI: PXE IPv4 Network Adapter
```

The server started from disk (`0001`) although the network is first in the order, so the PXE attempt ran and was told, or forced, to fall through. Operating system installers often reorder these entries; MAAS expects network boot to stay first.

@@ baremetal-pxe-ipxe-boot
== walkthrough
### Following one boot in the server log
With `log-dhcp` enabled, dnsmasq records each relay-race step. The last line printed names the stage that worked.

Illustrative output (not captured from a live system):

```bash
$ sudo journalctl -u dnsmasq -o cat -n 4
dnsmasq-dhcp: DHCPDISCOVER(eth1) 52:54:00:12:34:56
dnsmasq-dhcp: DHCPOFFER(eth1) 192.168.100.120 52:54:00:12:34:56
dnsmasq-dhcp: DHCPACK(eth1) 192.168.100.120 52:54:00:12:34:56
dnsmasq-tftp: sent /var/lib/tftpboot/ipxe.efi to 192.168.100.120
```

The loader was delivered. If nothing follows, look on the client screen: iPXE failing to fetch its script is an HTTP problem, and dnsmasq will not record it.

@@ baremetal-maas-architecture
== walkthrough
### Listing state and power together
One compact listing finds the machines that need attention. `status_name` says which stage owns the problem, and `power_state` shows whether MAAS can talk to the BMC at all.

Illustrative output (not captured from a live system):

```bash
$ maas admin machines read | jq -r '.[] | [.hostname, .status_name, .power_state] | @tsv'
gpu-01	Deployed	on
gpu-02	Failed commissioning	off
gpu-03	Ready	error
```

`gpu-02` needs its script results read. `gpu-03` is worse than it looks: it is `Ready`, but a deployment will fail because MAAS cannot control its power. Fix the BMC address or credentials first.

@@ baremetal-ipmi-bmc-management
== concepts
### Two paths into one server
The BMC has its own processor, network address and accounts, so losing the host operating system does not take the management path with it.

```mermaid
flowchart LR
  a["admin or MAAS"] -->|"management VLAN: IPMI or Redfish"| b["BMC"]
  u["users"] -->|"production network"| o["host operating system"]
  b -->|"power, console, boot device"| h["server hardware"]
  o --> h
```

A shared NIC puts both paths on one cable, which saves a switch port and couples their failures.
== walkthrough
### What the first two checks return
Read power state and the recent event log before power cycling, because the log often names the failing part.

Illustrative output (not captured from a live system):

```bash
$ ipmitool -I lanplus -H 192.0.2.50 -U ops -E chassis power status
Chassis Power is on
$ ipmitool -I lanplus -H 192.0.2.50 -U ops -E sel list last 2
  1a | 12/29/2026 | 03:11:02 | Memory #0x08 | Correctable ECC | Asserted
  1b | 12/29/2026 | 03:14:40 | Memory #0x08 | Uncorrectable ECC | Asserted
```

The host hung because of memory. Reinstalling would waste the maintenance window; replace the module first.

@@ baremetal-production-operations
== walkthrough
### Turning a log entry into a repair ticket
Collect the sensor history before the machine leaves the pool, and attach it to the ticket, so that whoever replaces the part does not have to reproduce the fault.

Illustrative output (not captured from a live system):

```bash
$ sudo ipmitool sel elist last 3
  2f | 12/28/2026 | 22:01:13 | Power Supply PSU2 | Failure detected | Asserted
  30 | 12/28/2026 | 22:01:14 | Power Unit PSU Redundancy | Redundancy Lost | Asserted
  31 | 12/28/2026 | 22:40:02 | Fan FAN3 | Lower Critical going low | Asserted
```

The server still runs, on one supply. It needs a ticket today but no drain: the urgency comes from the lost redundancy, not from a failed workload. Sensor names differ between vendors, so match alerts on your own hardware's strings.

@@ baremetal-ipmi-maas-zero-to-hero
== walkthrough
### Reading the MAAS view of a new batch
After commissioning, filter the machine list to the two fields that decide your next action. A machine must reach `Ready` before you can deploy it.

Illustrative output (not captured from a live system):

```bash
$ maas admin machines read | jq -r '.[] | "\(.hostname) \(.status_name)"'
metal-01 Ready
metal-02 Commissioning
metal-03 Failed testing
```

Deploy `metal-01` now. Give `metal-02` time and watch its console. For `metal-03`, open the failed test's output, which usually points at a disk or memory module, and repair it instead of overriding the result.

@@ pxe-boot-ipxe-zero-to-hero
== walkthrough
### Confirming the script server before rebooting anything
Each reboot of a physical server costs minutes, so test the HTTP stage from another machine first. A `200` and a plausible length mean iPXE has something to fetch.

Illustrative output (not captured from a live system):

```bash
$ curl -sI http://10.0.0.5/boot.ipxe
HTTP/1.1 200 OK
Content-Type: application/octet-stream
Content-Length: 214
```

A `404` here would appear on the server console as a failed chain after a successful DHCP and TFTP stage. Also check that the file starts with the line `#!ipxe`; without it iPXE does not treat the download as a script.

@@ vyos-routing-zero-to-hero
== concepts
### The order in which a packet is treated
Three parts of the configuration act on a forwarded packet: destination NAT first rewrites where it is going, the routing table then picks the exit, the forward filter decides whether it may pass, and source NAT rewrites the sender last, on the way out. This order explains a common mistake: a filter rule written against the router's public address never matches traffic that source NAT has not yet translated, so match the private source address.
== walkthrough
### Checking the route the router will use
Read the table after `commit`. `S>*` marks a static route that is both selected and installed; `C>*` marks a directly connected network.

Illustrative output (not captured from a live system):

```bash
$ show ip route
S>* 0.0.0.0/0 [1/0] via 192.0.2.1, eth0, weight 1, 00:02:11
C>* 10.10.0.0/24 is directly connected, eth1, 00:05:40
C>* 192.0.2.0/24 is directly connected, eth0, 00:05:40
```

If the default route is configured but missing here, the next hop is not reachable through any connected network, usually because of a wrong interface address or mask.

@@ track-networking-name-resolution
== concepts
### How it works: what happens before the first packet
The program asks the system resolver, which usually reads `/etc/hosts` first and then the servers in `/etc/resolv.conf`, in the order set by `/etc/nsswitch.conf`. `dig` skips the hosts file and asks a DNS server directly, so `dig` and `ping` can disagree. When they do, look for a stale hosts entry with `getent hosts <name>`, which follows the same path applications use. A timeout means no server answered; `NXDOMAIN` means one did.

@@ track-networking-mtu-large-packets
== concepts
### How it works: why the failure is silent
A router that cannot forward a packet marked "do not fragment" should send back an ICMP "fragmentation needed" message carrying the smaller size, and the sender then shrinks its packets. This is path MTU discovery. It breaks when a firewall drops that ICMP message or the device sends none: the sender keeps retransmitting full-size packets into the same hole. The 28 bytes between 1472 and 1500 are the 20-byte IPv4 header and the 8-byte ICMP header.

@@ vyos-installation-fundamentals
== walkthrough
### Checking which image you are running
Before an upgrade, and again after it, confirm both the default and the running image. They differ when a new image was added but the router has not rebooted.

Illustrative output (not captured from a live system):

```bash
$ show system image
Name                       Default boot    Running
-------------------------  --------------  ---------
1.4.1                      Yes
1.4.0                                      Yes
```

The next reboot starts 1.4.1 while 1.4.0 is still forwarding traffic. Schedule that reboot, and keep 1.4.0 installed so you can select it again if routing or VPN behaviour changes.

@@ vyos-routing-firewall
== walkthrough
### Asking which route a destination takes
Query one address rather than reading the whole table. The answer shows the prefix that won and the protocol that supplied it.

Illustrative output (not captured from a live system):

```bash
$ show ip route 198.51.100.10
Routing entry for 0.0.0.0/0
  Known via "static", distance 1, metric 0, best
  * 203.0.113.1, via eth0, weight 1
```

The destination matched only the default route. If you expected a tunnel or an internal path, a more specific route is missing, and no firewall or NAT change will correct that. Fix routing first, then check translation and filtering.

@@ vyos-bgp-ospf
== walkthrough
### Confirming the adjacency before looking at BGP
BGP sessions that run over internal links depend on the OSPF routes underneath, so check OSPF first. `Full` is the goal; on a broadcast segment, two routers that are neither designated nor backup correctly stay at `2-Way`.

Illustrative output (not captured from a live system):

```bash
$ show ip ospf neighbor
Neighbor ID     Pri State           Dead Time Address         Interface
10.10.255.2       1 Full/DR         38.114s   10.10.1.2       eth1:10.10.1.1
10.10.255.3       1 ExStart/DR      35.902s   10.10.2.2       eth2:10.10.2.1
```

The second neighbour is stuck exchanging database descriptions. Compare the MTU on both ends of `eth2`: hello packets are small and pass, while the larger database packets do not. Column layout varies by version.

@@ vyos-isp-scenarios
== walkthrough
### Reading both provider sessions before a failover test
A failover test is meaningless if the backup was already down. Check that each session shows a prefix count rather than a state name.

Illustrative output (not captured from a live system):

```bash
$ show ip bgp summary
Neighbor        V         AS MsgRcvd MsgSent  Up/Down State/PfxRcd
192.0.2.1       4      65000   18422   18390 02w1d03h            1
198.51.100.1    4      65002       0      12    never       Active
```

The second provider has never established, so there is no redundancy today. `Active` means the router is still trying to open the session: check TCP 179 reachability and the neighbour's AS number before touching the primary.

@@ track-aws-iam-first-user
== concepts
### How it works: what "read-only" really grants
Every request is denied unless an attached policy allows it, and an explicit deny overrides any allow. `ReadOnlyAccess` is broader than the name suggests: besides listing settings, it lets the holder read stored data such as objects in S3 buckets and items in DynamoDB tables. An auditor who only needs configuration is better served by the AWS managed policy `SecurityAudit` or `ViewOnlyAccess`. This lab asks for `ReadOnlyAccess`; in a real account, ask what must be seen before choosing. Creating a user also gives no password or access key, so she cannot sign in until you add one.

@@ track-aws-start-stop-and-tag
== concepts
### How it works: what stopping keeps and what it loses
Stopping releases the physical host, so starting may place the instance elsewhere. EBS volumes and the private address stay. Data on instance store disks is lost, and an automatically assigned public IPv4 address is released, so anything pointing at the old address breaks on Monday unless the server has an Elastic IP or a DNS record that is updated. Stopping does not make the machine free: its EBS volumes and any Elastic IP are still billed. A server in an Auto Scaling group may be replaced when you stop it, so check for that first.

@@ track-aws-security-group-web
== concepts
### How it works: stateful rules and surviving connections
Security group rules only allow; there is no deny rule, and several groups on one instance add up. Because groups remember connections, removing a rule does not necessarily end sessions that are already open: a tracked SSH session stays up after you revoke its rule, until it closes or times out. After narrowing SSH, open a second, new session to prove the office range works, and do not treat a surviving old session as evidence. To cut existing traffic immediately, use a network ACL, which is stateless and applies to the whole subnet, so it also needs a rule for return traffic. A timeout can also come from that ACL or a missing route.

@@ track-aws-add-a-data-disk
== concepts
### How it works: attached is not the same as usable
Attaching presents a raw block device. On current instance types `/dev/sdf` usually appears inside Linux as an NVMe name such as `/dev/nvme1n1`, so identify it with `lsblk` before formatting: `mkfs` on the wrong device destroys data. Mount by filesystem UUID in `/etc/fstab`, with `nofail`, so that a missing disk does not stop the server booting. A snapshot of a running database volume is crash-consistent, like pulling the plug; flush or pause the database first when you need a clean copy. Growing the existing volume is another option, followed by growing the partition and filesystem, but a volume cannot be shrunk.

@@ track-aws-rotate-access-key
== concepts
### How it works: finding out whether the old key is still used
An access key works from anywhere that holds it, and IAM does not know where copies were stored. Before deactivating, run `aws iam get-access-key-last-used --access-key-id <id>`: it reports the date, service and region of the most recent use. A date after you moved the pipeline means something else still holds the old key, perhaps a second job or a developer's laptop. Deactivate and wait through a full release cycle, including monthly jobs, before deleting. The secret of the new key is shown only at creation; if it is lost, delete that key and create another.

@@ track-aws-private-subnet-egress
== concepts
### How it works: the path of one download
The worker sends a packet to a public address. Its subnet's route table matches `0.0.0.0/0` to the NAT gateway, which replaces the private source address with its Elastic IP and forwards the packet using the public subnet's own route to the internet gateway. Replies come back to the Elastic IP and are translated back. Two separate route tables are therefore involved, and either can break the path. The most specific route still wins, so traffic within the VPC stays local. A gateway endpoint for S3 adds a more specific route that bypasses NAT and avoids its per-gigabyte charge.

@@ track-aws-recover-from-versioning
== concepts
### How it works: where versioning stops protecting you
A delete without a version id only adds a marker; a delete with one removes that layer for good. Objects written before versioning was enabled have the version id `null`, as the Q3 summary does here. Versioning is not a backup against everything: a lifecycle rule can expire noncurrent versions after some days, after which there is nothing to restore, and an identity allowed `s3:DeleteObjectVersion` can erase history. Check lifecycle rules before promising recovery. Old versions are billed as stored data, which is why such rules exist. S3 Object Lock or replication to another account covers stronger requirements.

@@ track-aws-leaked-access-key
== concepts
### How it works: what deactivating does not undo
Disabling the key stops new calls signed with it, and nothing else. Users, keys, roles and servers the attacker created keep working. Temporary credentials obtained earlier run until they expire, so do not assume they died with the key: attach a deny conditioned on `aws:TokenIssueTime` being earlier than now to the affected identity, or remove its permissions. CloudTrail event history covers the last 90 days of management events and is viewed per region, so repeat the search in every enabled region, where attackers often hide instances. It does not show object reads in S3 unless data event logging was already on.

@@ track-terraform-first-apply
== concepts
### How it works: what each command leaves behind
`init` downloads the provider into `.terraform/` and records the chosen version in `.terraform.lock.hcl`, which belongs in version control. `validate` checks names and types against the provider's schema without contacting the account, so it cannot catch a queue name that is already taken. `apply` records what it created in the state file, and that record is how the next plan knows these objects are yours. State can contain sensitive values, so it does not belong in Git; teams keep it in a shared backend with locking.

@@ track-terraform-variables-outputs
== concepts
### How it works: which value wins
A variable can be set in several places, and later sources override earlier ones: the `default`, then the `TF_VAR_name` environment variable, then `terraform.tfvars`, then `terraform.tfvars.json`, then `*.auto.tfvars` files in name order, and finally `-var` and `-var-file` on the command line. A forgotten `zz.auto.tfvars` can therefore silently beat the file you are editing. Marking a variable `sensitive = true` hides it in plan output, but the value is still written to state, so protect the state file like the secret itself.

@@ track-terraform-review-drift
== concepts
### How it works: three things being compared
A plan weighs your code, the state file and the real objects. It first reads the objects, notes what changed since the last apply, then proposes whatever makes reality match the code. `terraform plan -refresh-only` shows only the first half, and applying it updates state without touching infrastructure; the code still disagrees, so a normal plan will propose the revert again. Where another system legitimately owns one attribute, `lifecycle { ignore_changes = [...] }` leaves it alone. Use that narrowly, because it also hides future hand edits to that attribute.

@@ track-terraform-count-to-for-each
== concepts
### How it works: why positions are fragile
With `count`, the address is the list position. Removing `email` from the front of the list would shift `billing` to index 0, and Terraform would see changed names at existing addresses and replace queues you never meant to touch. With `for_each`, the key is part of the address, so removing one item affects only that item. A `moved` block changes the address in state and makes no API call to the queue, which is why the plan shows zero to add and zero to destroy. Keys must be known at plan time.

@@ track-terraform-replace-one-instance
== concepts
### How it works: what replacement takes with it
The default order is destroy, then create. The new instance gets a new id and, unless you pin them, new addresses, and data on disks deleted with the instance is gone. Snapshot anything you need first. `create_before_destroy` builds the new object before removing the old one, but fails where two cannot share a unique name. A saved plan file records exact actions and can contain sensitive values, so treat it as a secret and do not commit it. If state changes after planning, Terraform rejects the file as stale and you plan again.

@@ track-terraform-rebuild-lost-state
== concepts
### How it works: what an import does and does not prove
An import block links one address in your code to one existing object id. It copies the object's current attributes into state; it does not write code for you, and a setting you never declared may not appear as a difference at all. The id format depends on the resource type, so take it from the Import section of that resource's provider page: some use a name, others a URL or an ARN. Import blocks need Terraform 1.5 or later, and `plan -generate-config-out=generated.tf` can draft configuration for targets that have none.

@@ track-terraform-recover-partial-apply
== concepts
### How it works: why nothing rolls back
Terraform creates resources one at a time along the dependency graph and saves each success to state. On an error it stops starting dependent work and keeps what already exists; there is no transaction to undo. Two related cases look similar. If writing to a remote backend fails, Terraform saves `errored.tfstate` locally: push it with `terraform state push errored.tfstate` before applying again, or you fork the state. If a killed run leaves a lock, use `terraform force-unlock` only after confirming that no other apply is running.

@@ pfsense-firewall-zero-hero-m01-installation-and-interfaces
== concepts
### How it works: from web form to packet filter
The web interface does not edit firewall commands directly. It writes `config.xml`, and pfSense generates the settings for the FreeBSD services from it, including the `pf` rule set, so hand edits in the shell are overwritten. On a new install two safeguards shape what you see: WAN blocks private and bogon source networks, and an anti-lockout rule keeps the web interface reachable from LAN. A WAN that itself sits on a private network, as in a lab, needs the private-network block turned off before rules on it behave as expected.
== walkthrough
### Confirming the web interface is listening
When the page will not load, separate "the service is down" from "the packet never arrives". Run this from the shell.

Illustrative output (not captured from a live system):

```bash
$ sockstat -4l -p 443
USER     COMMAND    PID   FD  PROTO  LOCAL ADDRESS         FOREIGN ADDRESS
root     nginx      41211 5   tcp4   *:443                 *:*
```

`nginx` is listening on all addresses, so the fault is on the path: the wrong port, the wrong subnet or a block rule. No output would mean restarting the web configurator, console option 11.

@@ pfsense-firewall-zero-hero-m02-firewall-rules-and-nat
== concepts
### How it works: NAT before rules on the way in
For a packet arriving on WAN, the port forward rewrites the destination first and the filter rules are checked afterwards. The pass rule must therefore name the internal server, not the WAN address. Rules are then tried in three groups: floating, interface group, and the interface's own tab. A floating rule without **Quick** behaves differently: a later match can override it. On the way out, outbound NAT happens before outbound floating rules, so those can no longer match the original private source.
== walkthrough
### Reading rule counters
`pfctl -vsr` prints each loaded rule with its counters, which shows whether traffic ever reached it.

Illustrative output (not captured from a live system):

```bash
$ pfctl -vsr | grep -A1 '192.168.1.10'
pass in quick on vtnet0 inet proto tcp from any to 192.168.1.10 port = https flags S/SA keep state label "USER_RULE: NAT web"
  [ Evaluations: 214       Packets: 0         Bytes: 0           States: 0     ]
```

Evaluated but never matched: traffic is not arriving on port 443, or the translation did not apply. Capture on WAN to see which.

@@ pfsense-firewall-zero-hero-m03-vpn-ipsec-and-openvpn
== concepts
### How it works: two daemons, one firewall
IPsec is negotiated by strongSwan, and the kernel then encrypts whatever matches the Phase 2 networks: in the tunnel mode used here, selection is by source and destination address, not by a routing table entry. OpenVPN instead creates a virtual interface, and traffic enters it by routing. This difference explains why a missing route breaks OpenVPN, while a mismatched Phase 2 subnet breaks IPsec even though Phase 1 looks healthy.

```mermaid
flowchart LR
  h["LAN host 192.168.1.0/24"] --> f["pfSense: match Phase 2 selectors"]
  f -->|"ESP"| r["remote gateway 198.51.100.20"]
  r --> n["remote LAN 192.168.20.0/24"]
```
== walkthrough
### Testing from inside the protected subnet
A ping from the firewall normally takes its WAN address as source, which no Phase 2 covers, so it fails on a working tunnel. Set the source to the LAN address.

Illustrative output (not captured from a live system):

```bash
$ ping -S 192.168.1.1 -c 2 192.168.20.1
PING 192.168.20.1 (192.168.20.1) from 192.168.1.1: 56 data bytes
64 bytes from 192.168.20.1: icmp_seq=0 ttl=64 time=18.412 ms
64 bytes from 192.168.20.1: icmp_seq=1 ttl=64 time=18.205 ms
```

Replies prove selectors, encryption and the remote rule. They do not prove that LAN hosts use this firewall as their gateway.

@@ pfsense-firewall-zero-hero-m04-routing-and-vlans
== concepts
### How it works: tags, the routing table and policy routing
The switch adds an 802.1Q tag on the trunk; pfSense hands each tag to its own virtual interface, which behaves like a separate port with its own rules. Traffic between VLANs is routed through the firewall and filtered on the interface where it enters. A rule with a gateway set in its advanced options overrides the routing table for matching packets. That is useful for choosing a WAN, and a surprise when it also captures traffic meant for another VLAN.
== walkthrough
### Checking connected routes for each VLAN
Every configured VLAN should own a connected route. If one is absent, the interface is down or has no address.

Illustrative output (not captured from a live system):

```bash
$ netstat -rn4
Destination        Gateway            Flags     Netif
default            203.0.113.1        UGS       vtnet0
192.168.1.0/24     link#2             U         vtnet1
192.168.30.0/24    link#9             U         vtnet1.30
```

The guest network leaves through `vtnet1.30`, the tagged child of the LAN port. A route on `vtnet1` for that subnet would mean the address was put on the untagged parent.

@@ pfsense-firewall-zero-hero-m05-high-availability-carp
== concepts
### How it works: three separate synchronisations
CARP, pfsync and XMLRPC solve different problems and fail independently. The master sends CARP advertisements (IP protocol 112, multicast) on every segment with a VIP; when the backup stops hearing them it takes the address. pfsync copies connection states over the SYNC link. XMLRPC pushes configuration from primary to secondary through the web interface port. A node with a fault can also raise its demotion value so that it hands over mastership even though it still runs.
== walkthrough
### Checking why a healthy-looking primary stays BACKUP
Read the demotion counter. Zero is normal.

Illustrative output (not captured from a live system):

```bash
$ sysctl net.inet.carp.demotion
net.inet.carp.demotion: 240
```

A value above zero means this node has demoted itself, commonly because an interface carrying a VIP is down or unplugged. Fix that link rather than lowering the skew. Also confirm that interface assignments match on both nodes: state synchronisation depends on it, and a failover with mismatched assignments drops existing sessions.

@@ pfsense-firewall-zero-hero-m06-traffic-shaping
== concepts
### How it works: limiters delay, queues reorder
A limiter is a dummynet pipe: a rule sends a packet into it and it leaves no faster than the configured rate. Shaping can only control what the firewall sends, so inbound traffic is controlled indirectly, by dropping or delaying it until TCP senders slow down. With a mask, one limiter creates a separate queue per address, so the figure is per host, not shared by the network.

```mermaid
flowchart LR
  g["guest host"] --> r["GUEST pass rule"]
  r -->|"upload"| u["pipe GuestUp, queue per source"]
  u --> w["WAN"]
  w -->|"download"| d["pipe GuestDown, queue per destination"]
  d --> g
```
== walkthrough
### Confirming the pipes exist in the kernel
Read them while a guest runs a download.

Illustrative output (not captured from a live system):

```bash
$ dnctl pipe show
00001:  10.000 Mbit/s    0 ms burst 0
00002:  10.000 Mbit/s    0 ms burst 0
```

The full output adds scheduler and per-queue lines. Pipes with no traffic counters during a transfer mean the matching rule has no In/Out pipe.

@@ pfsense-firewall-zero-hero-m07-monitoring-and-logs
== concepts
### How it works: where each kind of evidence comes from
`pf` sends matches of logging rules to the `pflog0` interface; a daemon turns them into the firewall log, which is rotated, so old entries vanish on a busy box. Graphs are round-robin databases that average older samples, so a short spike flattens over time. States show only what is open now.

```mermaid
flowchart LR
  p["pf"] --> i["pflog0"] --> l["filter log"] --> s["remote syslog"]
  d["dpinger"] --> g["gateway status and graphs"]
  p --> t["state table"]
```
== walkthrough
### Comparing the state count with its ceiling
The current count means little without the limit.

Illustrative output (not captured from a live system):

```bash
$ pfctl -sm
states        hard limit    97000
src-nodes     hard limit    97000
frags         hard limit     5000
table-entries hard limit   400000
```

Set this against `current entries` from `pfctl -si`. At 412 of 97,000 there is ample room; a figure near the ceiling explains new connections failing while established ones continue.

@@ pfsense-firewall-zero-hero-m08-package-ecosystem
== concepts
### How it works: where a package sits
A pfSense package bundles FreeBSD software with pages that write its settings into `config.xml`, which is why most package settings travel with a backup while downloaded rules and logs do not. An inspection engine listening on an interface sees copies of packets in its passive mode: it can raise an alert, but the connection still passes. Blocking or inline modes act on traffic and can therefore also break it.

```mermaid
flowchart LR
  pkg["Package Manager"] --> bin["service binary"]
  cfg["config.xml"] --> bin
  nic["interface traffic"] --> bin
  bin --> alerts["alerts and logs"]
```
== walkthrough
### Measuring what the engine costs
Check memory after rules have loaded, not right after installation.

Illustrative output (not captured from a live system):

```bash
$ ps -axm -o rss,comm | head -4
    RSS COMMAND
1483220 suricata
  62112 php-fpm
  18440 nginx
```

RSS is in kilobytes, so the engine holds about 1.4 GB on one interface. Budget for that again on each added interface, and leave room for rule reloads.

@@ pfsense-firewall-zero-hero-m09-backup-and-restore
== concepts
### How it works: what the XML does and does not hold
Restore replaces the configuration, and the system rebuilds its services from it, then reinstalls listed packages, which needs a working internet connection. Logs, graphs (unless you include their data) and files you added by hand in the shell are not part of it. A newer release upgrades an older configuration format on restore; do not expect the reverse to work.

```mermaid
flowchart LR
  change["saved change"] --> cfg["/conf/config.xml"]
  cfg --> hist["/conf/backup history"]
  cfg --> off["encrypted copy off the box"]
  off --> new["restore on replacement hardware"]
```
== walkthrough
### Listing the device names a restore will expect
Check these before the old hardware dies, so the replacement can be planned.

Illustrative output (not captured from a live system):

```bash
$ grep '<if>' /conf/config.xml
			<if>vtnet0</if>
			<if>vtnet1</if>
```

Other sections can add matching lines. A new box with `igb` ports will not find `vtnet0` or `vtnet1`, so expect the reassignment prompt and have the port map at hand.

@@ pfsense-firewall-zero-hero-m10-enterprise-edge-design
== concepts
### How it works: layers that fail over separately
Redundancy exists at three levels here and each needs its own trigger. CARP moves the gateway address when a firewall dies. A gateway group moves new outbound connections when `dpinger` judges a provider down. Switches need their own redundant path, or the "HA pair" shares one point of failure. Connections already established through the failed provider do not migrate, because the public source address changes, so applications must reconnect.
== walkthrough
### Proving which gateway a rule uses
The loaded rule shows the policy route explicitly.

Illustrative output (not captured from a live system):

```bash
$ pfctl -sr | grep route-to
pass in quick on vtnet1 route-to (vtnet0 203.0.113.1) inet from 192.168.1.0/24 to any flags S/SA keep state label "USER_RULE: LAN out"
```

LAN traffic is currently forced out of the first WAN. After unplugging ISP A, run it again: the interface and next hop should be those of WAN B. If nothing changes, the gateway was never marked down.

@@ mikrotik-router-zero-hero-m01-routeros-basics-and-winbox
== concepts
### How it works: one configuration, several front ends
WinBox, WebFig, SSH and the console are views onto the same live configuration database. A command takes effect as soon as you press Enter; there is no commit step and no separate save, so a mistake is live immediately and survives a reboot. Safe Mode is the guard: changes made during the session are reverted if it drops before you leave Safe Mode. `/export` is readable text for review, while `/system backup` is a binary image meant for restoring the same device. An export hides sensitive values unless you ask for them, so it alone may not rebuild a router.

@@ mikrotik-router-zero-hero-m02-interfaces-and-bridging
== concepts
### How it works: what the bridge does with a frame
On ingress an untagged frame receives the port's PVID. With VLAN filtering on, the bridge VLAN table then decides which ports may send that VLAN, and whether the tag stays or is removed on the way out. Frames handled by the switch chip never reach the CPU, so IP firewall rules do not see traffic between two ports of the same VLAN. Only traffic addressed to the router, through the bridge interface and its VLAN interfaces, is routed and filtered.
== walkthrough
### Reading the VLAN table
The print shows what is configured and, in the current columns, what is in effect now.

Illustrative output (not captured from a live system):

```bash
[admin@edge1] > /interface bridge vlan print
Columns: BRIDGE, VLAN-IDS, CURRENT-TAGGED, CURRENT-UNTAGGED
#  BRIDGE   VLAN-IDS  CURRENT-TAGGED  CURRENT-UNTAGGED
0  bridge1  10        bridge1,ether5  ether2
1  bridge1  20        bridge1,ether5
```

VLAN 20 has no current untagged member: `ether3` is unplugged or missing from the entry. Check the link before editing the table.

@@ mikrotik-router-zero-hero-m03-firewall-and-mangle
== concepts
### How it works: the order of the packet path
A routed packet passes connection tracking, mangle prerouting and destination NAT before the routing decision. It then goes to `input` if it is for the router or `forward` if not, and source NAT happens at the end, in postrouting. A packet that matches no filter rule is accepted, so protection comes from the closing drop rule. A routing mark must be set before the routing decision, which means prerouting; setting it in `forward` is too late.
== walkthrough
### Finding which rule is doing the work
Counters show where packets stop.

Illustrative output (not captured from a live system):

```bash
[admin@edge1] > /ip firewall filter print stats
Columns: CHAIN, ACTION, BYTES, PACKETS
#  CHAIN  ACTION     BYTES  PACKETS
0  input  accept  84 213 904    61 022
1  input  drop        18 220       214
2  input  accept   2 004 112    12 870
3  input  drop       901 448    15 330
```

The last drop is rejecting traffic steadily, which is normal on an internet-facing port. To test one rule, reset counters, repeat the connection and print again.

@@ mikrotik-router-zero-hero-m04-routing-and-ospf
== concepts
### How it works: from hello to installed route
Routers on a link exchange hellos and must agree on area and timers before becoming neighbours. They then synchronise a database of link states, and each runs a shortest-path calculation over the same map. The result competes with other sources in the routing table: the longest prefix is considered first, and distance only breaks ties between routes to the same prefix. So a static `/32` beats an OSPF `/24` whatever their distances.
== walkthrough
### Verifying neighbour and route from R1
Check the adjacency first, then what it produced.

Illustrative output (not captured from a live system):

```bash
[admin@R1] > /routing ospf neighbor print
 0  D instance=default area=backbone address=10.0.12.2 router-id=10.255.0.2 state="Full" adjacency=12m4s
[admin@R1] > /ip route print where ospf
Flags: D - DYNAMIC; A - ACTIVE; o - OSPF
#     DST-ADDRESS    GATEWAY          DISTANCE
  DAo 10.255.0.2/32  10.0.12.2%ether1       110
```

A short adjacency time that keeps resetting points to a flapping link or lost hellos, even though each individual check says `Full`.

@@ mikrotik-router-zero-hero-m05-bgp-for-isps
== concepts
### How it works: what gets through in each direction
Each session has an input side and an output side. Accepted routes pass the input filter, compete for best path (local preference, then AS path length among the main tie-breakers), and only the winner is installed. What you announce comes from `output.network` and redistribution, passed through the output filter. Policy therefore has two jobs: choose your own outbound path, and control what others learn from you. You can only influence, not dictate, how the rest of the internet reaches you.
== walkthrough
### Checking what the upstream is being told
The session flag says nothing about content, so list the advertisements.

Illustrative output (not captured from a live system):

```bash
[admin@edge1] > /routing bgp advertisements print
 0 peer=toUp-1 dst=198.51.100.0/24 origin=0
```

Exactly one prefix, your own, is correct here. Extra lines mean you are about to offer someone else's routes to your provider: add an output filter before doing anything else. An empty list means the address list entry has no matching active route.

@@ mikrotik-router-zero-hero-m06-wireless-and-capsman
== concepts
### How it works: control plane and client traffic
The manager pushes configuration to each CAP and keeps a control session with it. With the setup shown here, client frames are bridged locally by the CAP onto its own uplink and do not pass through the manager. So the VLAN and DHCP path must be correct at every access point, and the manager's CPU does not limit throughput. Recent RouterOS releases add a datapath option to tunnel traffic to the manager instead, on supported drivers, at the cost of manager CPU.
== walkthrough
### Confirming that the CAPs joined
List them on the manager after enabling both sides.

Illustrative output (not captured from a live system):

```bash
[admin@manager] > /interface wifi capsman remote-cap print
Columns: ADDRESS, IDENTITY, STATE, BOARD-NAME, VERSION
# ADDRESS        IDENTITY  STATE  BOARD-NAME  VERSION
0 192.168.99.11  lobby     Ok     cAPax       7.20
1 192.168.99.12  floor2    Ok     cAPax       7.20
```

Two rows for two access points. A missing CAP is a discovery or package problem, not a wireless one, so check IP reachability before adjusting channels.

@@ mikrotik-router-zero-hero-m07-vpn-and-tunneling
== concepts
### How it works: keys select the peer
WireGuard has no login and no connection state you manage. For an outgoing packet, the routing table sends it to `wg1`, then the allowed address lists decide which peer's key encrypts it. For an incoming packet, the sender is accepted only if its inner source address is in that peer's list. Overlapping lists on two peers therefore misdirect traffic. A handshake happens only when there is data or a keepalive to send, so an idle tunnel without keepalive can look dead.
== walkthrough
### Reading handshake and counters
Both directions must increase.

Illustrative output (not captured from a live system):

```bash
[admin@siteA] > /interface wireguard peers print detail
 0   interface=wg1 endpoint-address=203.0.113.20 endpoint-port=13231
     allowed-address=10.99.0.2/32,192.168.20.0/24 persistent-keepalive=25s
     rx=0 tx=18.5KiB
```

Data leaves (`tx`) but nothing returns and no `last-handshake` appears: site B is not receiving, or rejects the key. Check B's input rule and the public key configured there.

@@ mikrotik-router-zero-hero-m08-scripts-and-automation
== concepts
### How it works: who runs a script and with what rights
A script is stored text; the scheduler, Netwatch or an administrator triggers it, and it runs with a set of policies that limits what it may do. Errors stop the script at the failing command, so later steps, including the upload of a backup, are silently skipped unless you catch them and log. Files are written to the router's own storage, which fills up on small devices if names include dates.

```mermaid
flowchart LR
  s["scheduler at 01:00"] --> c["script with policies"]
  c --> f["backup and export files"]
  c --> l["log entry"]
  f --> o["copy to another server"]
```
== walkthrough
### Confirming the run in the log
Check the result of the run, not just that the schedule exists.

Illustrative output (not captured from a live system):

```bash
[admin@edge1] > /log print where message~"backup done"
 01:00:02 script,info backup done for edge1
```

No line after 01:00 means the script stopped before its last command or never started. `/system scheduler print detail` shows the run count and next start, and a wrong router clock is a frequent reason for a surprise there.

@@ mikrotik-router-zero-hero-m09-monitoring-and-netwatch
== concepts
### How it works: state changes, not every probe
Netwatch probes on an interval and remembers whether the target is up or down. Scripts run on the transition, so a link that stays down produces one event, and a monitoring server that missed it learns nothing more. Pair it with central logging and SNMP polling, which record history. A single ICMP target can be down for its own reasons, so avoid tying a failover to one host on one lost probe.

```mermaid
flowchart LR
  p["probe every interval"] --> q{"result changed?"}
  q -- "no" --> p
  q -- "yes" --> a["run up or down script"] --> l["log to remote syslog"]
```
== walkthrough
### Reading the event history
The log answers when it failed and for how long.

Illustrative output (not captured from a live system):

```bash
[admin@edge1] > /log print where message~"upstream"
 02:14:10 script,error upstream DOWN
 02:14:40 script,info upstream UP
 02:19:20 script,error upstream DOWN
```

Repeated short outages suggest a flapping link or a lossy path. Compare the times with interface link-down counters before calling the provider.

@@ mikrotik-router-zero-hero-m10-enterprise-wisp-design
== concepts
### How it works: what happens when a subscriber connects
The customer device opens a PPPoE session on the tower's access VLAN. The tower router authenticates it, from local secrets or RADIUS, assigns an address and creates a queue with the plan's rate. Routing then carries that address towards the core, where NAT may apply; `100.64.0.0/10` is the shared range set aside for carrier NAT. PPPoE adds 8 bytes of overhead, so usable MTU drops to 1492 unless the path supports larger frames.
== walkthrough
### Checking the queue a session received
Verify the limit on a live customer, especially after editing a profile, since existing sessions keep their old queue until they reconnect.

Illustrative output (not captured from a live system):

```bash
[admin@tower1] > /queue simple print
Flags: D - dynamic
 0  D name="<pppoe-cust1001>" target=<pppoe-cust1001> max-limit=5M/20M
```

`5M/20M` is upload then download from the subscriber's side. No dynamic entry for an active session means the profile lacks `rate-limit`.
