"""AI infrastructure track: production depth beyond the lesson walkthroughs."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-ai-infrastructure-architecture": Entry(
        explain="""The layer picture becomes useful when you add what runs across the layers and what fails together.

#### Planes
The **management plane** reaches servers through BMCs and provisioning, independent of the operating system. The **control plane** is the scheduler and its state (Kubernetes API server and etcd, or the Slurm controller). The **data plane** carries training and inference traffic and is often split into a GPU fabric (InfiniBand or RoCE), a storage network and a service network. Separating them keeps a busy training job from cutting off your ability to manage the machine.

#### Training and inference differ
Training is a long batch job: it wants many GPUs at once, high east-west bandwidth, large checkpoints and tolerance of restart. Inference is a service: it wants steady latency, redundancy across failure domains, autoscaling and fast model loading. Sharing one pool raises utilisation but needs priority rules so training cannot starve the service.

#### Failure domains
A GPU, a node, a top-of-rack switch, a rack power feed, a storage system and a control plane each fail differently. Ask of every layer: what stops when this stops, and who notices? Synchronous training stops when any one member fails, so checkpointing is part of the architecture, not an application detail.

#### Interfaces are the contracts
Driver to container runtime, runtime to scheduler (device plugin), scheduler to job (resource requests), job to storage (dataset and checkpoint paths). Most cross-team incidents happen at one of these, when one side changes and the other was not told.""",
        diagram="""           identity, Git, CI/CD, registry, monitoring  (shared services)
  control:   Kubernetes / Slurm
  compute:   [GPU node][GPU node][GPU node] ...   (driver, runtime, device plugin)
  networks:  GPU fabric | storage network | service network
  manage:    BMC network -> provisioning (PXE, Redfish)
  storage:   datasets, checkpoints, model weights""",
        example="""**Design question: one pool or two?** A company has 8 nodes of 8 GPUs, a customer-facing model needing 16 GPUs at peak and research jobs that will take anything.

Two fixed pools (2 inference nodes, 6 training) are simple but waste capacity off-peak, and losing one inference node halves the service. A better layout places inference replicas on 3 nodes so one failure leaves enough, gives inference a higher priority class, and lets preemptible research fill the rest.

Illustrative output (not captured from a live system):

```bash
$ kubectl get priorityclass inference training-preemptible
NAME                   VALUE     GLOBAL-DEFAULT   AGE
inference              1000000   false            40d
training-preemptible   1000      false            40d
```

The design is only valid if preempted training resumes from a checkpoint, so test that before relying on it. Then work through the failures on paper: a node, a rack switch, the storage system, the control plane. Running pods usually keep serving while the API server is down, but nothing new can be scheduled, which matters if a replica dies meanwhile.""",
        commands="""kubectl get nodes -L nvidia.com/gpu.product          # GPU type per node (label added by GPU feature discovery)
kubectl get pods -A -o wide --field-selector spec.nodeName=<node>   # blast radius of one node
kubectl get priorityclass                            # who can preempt whom
kubectl get pdb -A                                   # disruption budgets protecting services
ip -br link; ibstat                                  # service interfaces and InfiniBand ports
df -h /mnt/datasets /mnt/checkpoints                 # shared storage mounts and free space
ipmitool lan print 1                                 # management network settings of this BMC""",
        failures=(
            ("Training traffic makes nodes unreachable for management", "Check whether management shares the busy interface", "Put management and BMC traffic on their own network"),
            ("Inference degrades whenever research jobs start", "Priority classes and GPU allocation at the time", "Give the service higher priority and reserved capacity"),
            ("One rack failure takes down every replica", "List the racks of the nodes hosting replicas", "Spread replicas across failure domains with topology constraints"),
            ("A platform upgrade breaks application jobs", "Identify which interface between layers changed", "Publish supported versions per layer and test upgrades with a real job"),
        ),
        real="The architecture is kept as code: Terraform for cloud parts, MAAS and Ansible for physical nodes, Helm charts applied by Argo CD for the GPU Operator, queueing and monitoring. The corporate identity provider controls cluster access, CI pushes images to an internal registry, and Prometheus with DCGM covers every node. Each layer has a named owning team, and the diagram is reviewed when something is added, because the undocumented dependency (a licence server, a DNS zone, one NFS export) is usually the one that stops everything.",
        quiz=(
            ("Why keep the management network separate from the GPU fabric?", "You can still reach servers when the data plane is saturated or broken", ("BMCs cannot use Ethernet", "It doubles training speed", "Kubernetes forbids sharing"), "Out-of-band access is for when things are wrong."),
            ("What makes preempting training jobs acceptable?", "They resume from checkpoints", ("They run on one GPU", "They use no storage", "They have no owners"), "Otherwise preemption loses the work."),
            ("How does inference differ from training architecturally?", "It needs steady latency and redundancy rather than one large synchronous job", ("It needs no monitoring", "It never uses GPUs", "It cannot run on Kubernetes"), "The two workloads shape placement differently."),
        ),
    ),
    "track-ai-infra-capacity-inventory": Entry(
        explain="""Physical capacity, schedulable capacity and useful capacity are three different numbers, and planning errors come from mixing them.

- **Physical:** GPUs installed, from purchase records and hardware inventory.
- **Schedulable:** what the scheduler may hand out, after removing cordoned or drained nodes, faulty devices and reservations for system use. On Kubernetes this is the node's `allocatable` for the GPU resource.
- **Useful:** allocated GPUs actually doing work at an acceptable rate.

A gap between physical and schedulable is a repair or configuration queue. A gap between schedulable and useful is idle allocation or bottlenecked jobs.

#### Partitioning changes units
With MIG the schedulable unit may be a slice. Under the mixed strategy the node advertises resources such as `nvidia.com/mig-1g.10gb`; under the single strategy slices appear as `nvidia.com/gpu`. Time-slicing multiplies the advertised count without adding any memory or compute. A report that adds these as if they were whole GPUs is fiction.

#### Shape matters
Eight free GPUs spread over eight nodes cannot run an 8-GPU job that needs one node. Report free capacity by shape: whole free nodes, nodes with 4 free, and so on. Memory size per GPU decides which models fit, so group by GPU model too.

Collect from the source systems on a schedule and reconcile: purchase record, hardware query and scheduler view should agree, and each difference should have a ticket.""",
        diagram="""purchased 64 -> installed & detected 63 -> schedulable 56 -> allocated 50 -> busy 34
      |                 |                        |                  |
   not racked       failed GPU             node cordoned      idle notebooks""",
        example="""**"We have 16 free GPUs, why is my job pending?"** Count by node, not in total.

Illustrative output (not captured from a live system):

```bash
$ kubectl get nodes -o custom-columns='NODE:.metadata.name,ALLOC:.status.allocatable.nvidia\\.com/gpu,CORDON:.spec.unschedulable'
NODE          ALLOC   CORDON
gpu-node-01   8       <none>
gpu-node-02   8       true
gpu-node-03   7       <none>
```

`allocatable` does not subtract GPUs already requested by pods; read "Allocated resources" in `kubectl describe node` for that. Node 02 still reports 8 allocatable but is cordoned, so nothing new lands there. Node 03 reports 7: one device is unhealthy. So the eight GPUs on node 02 are part of the "free" total yet unusable, and no 8-GPU single-node job fits on node 03. Publish free capacity as usable GPUs per node, with the reason beside every node that is short.""",
        commands="""kubectl get nodes -o custom-columns='NODE:.metadata.name,ALLOC:.status.allocatable.nvidia\\.com/gpu,CORDON:.spec.unschedulable'
kubectl describe node <node> | grep -A10 'Allocated resources'     # requested against allocatable
nvidia-smi --query-gpu=index,name,memory.total,mig.mode.current --format=csv   # MIG changes the unit
nvidia-smi -L                                                     # lists MIG devices under each GPU
sinfo -N -o "%N %T %G %E"                                         # Slurm: state, GPUs and drain reason
kubectl get resourcequota -A                                      # capacity already promised to teams""",
        failures=(
            ("Report shows free GPUs but large jobs cannot start", "Count free GPUs per node rather than in total", "Report capacity by job shape and pack small jobs together"),
            ("Totals jump after enabling time-slicing", "Compare advertised resources with physical GPUs", "Report physical devices separately from sharing replicas"),
            ("Scheduler shows fewer GPUs than installed", "Device plugin logs and dmesg for unhealthy devices", "Repair the unhealthy GPU and confirm allocatable recovers"),
            ("Cordoned nodes linger for weeks", "List unschedulable nodes with their age and reason", "Require a ticket and owner for every cordon and alert on old ones"),
        ),
        real="A scheduled job joins three sources: the asset database, a hardware query run by Ansible or exported by DCGM, and kube-state-metrics or Slurm accounting. The result feeds a Grafana dashboard and the quarterly capacity review with finance. Quotas in Git are compared with schedulable capacity so teams are not promised more than exists. When a number disagrees, the answer is usually a node half-way through repair, which is why the maintenance workflow must update the record as it goes.",
        quiz=(
            ("What does time-slicing add to a node?", "More advertised slots but no more memory or compute", ("Extra physical GPUs", "Isolated memory per slot", "More PCIe lanes"), "It is sharing, not capacity."),
            ("A node is cordoned and reports 8 allocatable GPUs. Can a new pod use them?", "No, it is not schedulable", ("Yes, allocatable means free", "Only if it asks for one", "Yes, after a minute"), "Cordon stops new placements."),
            ("Why report free GPUs per node?", "Jobs need shapes that a fleet total can hide", ("Totals cannot be computed", "Kubernetes has no nodes", "It reduces power draw"), "Fragmentation blocks large jobs."),
        ),
    ),
    "track-ai-infra-slow-collectives": Entry(
        explain="""A collective such as all-reduce is complete only when every participant has finished, so the slowest link or rank sets the speed. Diagnosing it means narrowing where the slowness lives.

#### Work outwards
1. **One node, all GPUs.** Run nccl-tests. A low figure means NVLink, PCIe, topology or settings inside the server.
2. **Pairs of GPUs.** Restrict with `CUDA_VISIBLE_DEVICES` to find one bad link or card.
3. **Two nodes.** Now the NIC, fabric, drivers and switch configuration are involved. Check each NIC with the RDMA perftest tools before blaming NCCL.
4. **Full job.** Compare the pattern with placement across switches.

#### What NCCL tells you
With `NCCL_DEBUG=INFO` it logs the interfaces found and the transport chosen for each connection, for example P2P, shared memory, NET/IB or NET/Socket. Plain sockets where you expected InfiniBand or RoCE usually means missing RDMA libraries or devices inside the container, a wrong interface variable, or a down port.

#### Container and host settings
Containers need the RDMA devices, enough locked memory, and adequate shared memory (`--shm-size` or a memory-backed volume at `/dev/shm`). On the host, ACS on PCIe switches can force peer traffic through the root complex and affect GPUDirect RDMA.

#### Settings hygiene
NCCL chooses well by default. Every exported NCCL variable should have a written reason and an owner; debugging flags copied between job scripts are a common cause of slow fleets.""",
        diagram="""          step time high
                |
   one node slow? --yes--> pairs test -> bad link/card | env variable | PCIe topology
                |no
   two nodes slow? --yes--> ib_write_bw per NIC -> fabric errors, QoS, wrong interface
                |no
   only at scale --------> placement across switches, one straggler rank""",
        example="""**Only multi-node jobs are slow.** Single-node all-reduce matches the baseline. Between two nodes it is a small fraction of what it was.

Illustrative output (not captured from a live system):

```bash
$ grep -m3 'NET/' job.log
node01:4121 [0] NCCL INFO NET/IB : No device found.
node01:4121 [0] NCCL INFO NET/Socket : Using [0]eth0:10.0.0.11<0>
node01:4121 [0] NCCL INFO Using network Socket
```

NCCL fell back to TCP on the service network. The fabric itself may be healthy: from the host, `ibstat` shows the ports Active. Inside the pod there are no `/dev/infiniband` devices, because the new job template dropped the RDMA resource request. Restore it, rerun the same two-node test and confirm the log now selects NET/IB and the bandwidth matches the baseline. Then add a CI or admission check so multi-node GPU jobs cannot be submitted without the RDMA resource.""",
        commands="""NCCL_DEBUG=INFO NCCL_DEBUG_SUBSYS=INIT,NET ./build/all_reduce_perf -g 8   # which transports are chosen
CUDA_VISIBLE_DEVICES=0,1 ./build/all_reduce_perf -g 2    # isolate a pair of GPUs
nvidia-smi nvlink -s                                     # every link active
ibstat; rdma link show                                   # port state and rate
ib_write_bw --report_gbits                               # on one host; add the peer's name on the other
df -h /dev/shm; ulimit -l                                # shared memory and locked memory limit in the container
env | grep -E '^NCCL|^UCX'                               # leftover tuning variables""",
        failures=(
            ("NCCL log shows NET/Socket on an RDMA cluster", "Check /dev/infiniband and port state inside the container", "Expose the RDMA devices and libraries to the job"),
            ("Bus error and crash in a data loader or NCCL", "df -h /dev/shm inside the container", "Mount a larger memory-backed /dev/shm"),
            ("One GPU pair far slower than the others", "Pairwise tests and nvidia-smi nvlink -s", "Drain the node and repair or replace the failing link or card"),
            ("Bandwidth varies with which nodes are chosen", "Map each run's nodes to switches and read port error counters", "Fix the faulty port or cable and schedule under matching switches"),
        ),
        real="Every node type gets a recorded single-node and two-node baseline at acceptance; a periodic job reruns it on idle nodes and alerts on regression. The network team owns switch configuration (for RoCE, consistent congestion and flow control) and watches port errors, the platform team owns the network and GPU operators that expose devices to pods, and application teams receive job templates with no NCCL overrides. Fleet cost makes it worth it: a half-speed fabric doubles the price of every distributed run while every dashboard still shows busy GPUs.",
        quiz=(
            ("NCCL reports NET/Socket where InfiniBand was expected. What does it mean?", "It fell back to TCP and is not using RDMA", ("InfiniBand is running at full speed", "Only one GPU is in use", "NVLink has replaced the NIC"), "Look for missing devices or libraries."),
            ("Why test one node before two?", "It separates problems inside the server from the network", ("nccl-tests cannot span nodes", "One node is always slower", "The scheduler requires it"), "Narrow the fault domain first."),
            ("Why can a slow fabric go unnoticed?", "GPUs still report high utilisation while waiting", ("NCCL hides all logs", "Bandwidth cannot be measured", "Jobs fail immediately"), "Only step time or benchmarks reveal it."),
        ),
    ),
    "track-ai-infra-fleet-report": Entry(
        explain="""A fleet review is useful only if its numbers are defined precisely and lead to decisions.

#### Define each measure
- **Availability:** healthy, schedulable GPU-hours divided by installed GPU-hours.
- **Allocation:** allocated GPU-hours divided by available GPU-hours.
- **Utilisation:** how busy allocated GPUs were. Say which signal: the basic GPU-Util figure (a kernel was running) or a DCGM profiling metric such as SM activity, which is stricter.
- **Job failure rate by cause:** infrastructure, application, cancelled, preempted.
- **Time to detect, drain and repair** for faulty nodes.
- **Queue wait** by job size.

Weight averages by GPU-hours. A plain average of node percentages treats a node that was available for one hour the same as one available all week.

#### Comparing nodes fairly
A node with many failures may simply have run the problematic user's jobs. Check whether the failures follow the node or the workload: the same job succeeding elsewhere points to the node. Small counts are noisy, so look at rates and several weeks before replacing hardware, but cordon at once when the evidence is a hardware error.

#### Make it act
Each outlier gets an owner, an action and a date. Start the next review with last week's actions. A metric that never changes a decision should be dropped. Idle allocation is a conversation with a team, supported by data, not an automatic kill unless that policy was agreed and announced.""",
        diagram="""DCGM exporter ----\\
scheduler accounting -> weekly dataset -> report: availability, allocation, use,
tickets / BMC log --/                             failures, waits
                                                     |
                                     actions (owner, date) -> next review checks them""",
        example="""**Two ways to average, two answers.** Node A was available 168 GPU-hours and used 160. Node B was in repair most of the week: 8 GPU-hours available, none used.

Illustrative output (not captured from a live system):

```bash
$ python3 -c 'print(round((160/168+0/8)/2*100), round(160/(168+8)*100))'
48 91
```

The unweighted mean says the fleet is half idle; the weighted figure says available capacity was well used and the real problem is that node B was unavailable. The action differs completely: chase the repair, not the users. Report both availability and use of available capacity so that neither hides the other. Then state the source and time window under the table, so next week's numbers are computed the same way, and attach the failed-job list for any node you propose to cordon.""",
        commands="""sacct -a -X -S 2026-12-21 -E 2026-12-28 --format=JobID,User,AllocTRES%40,Elapsed,State   # Slurm jobs for the week
sreport cluster utilization start=2026-12-21 end=2026-12-28 --tres=gres/gpu   # GPU time allocated, idle and down
sinfo -R                                                 # nodes down or drained, with reasons
kubectl get nodes | grep SchedulingDisabled              # cordoned nodes
curl -sG prometheus:9090/api/v1/query --data-urlencode 'query=avg by (Hostname) (avg_over_time(DCGM_FI_DEV_GPU_UTIL[7d]))'
sort -t, -k4 -nr weekly.csv | head -3                    # worst nodes by failures""",
        failures=(
            ("Utilisation looks high but teams get little done", "Compare GPU-Util with SM activity and job throughput", "Report a stricter activity metric and review the slow jobs"),
            ("Fleet average swings from week to week", "Check whether percentages are averaged without weighting", "Weight by GPU-hours and keep definitions fixed"),
            ("A healthy node is replaced because of failures", "Compare the failing jobs on other nodes", "Attribute failures by cause before acting on hardware"),
            ("The same findings appear every week", "Look for actions without owner or date", "Assign each action and open the review with their status"),
        ),
        real="The dataset is produced by a scheduled pipeline from Prometheus, Slurm or Kubernetes accounting and the ticket system, then published to the same place each week. Platform, data centre and the biggest user teams attend. Findings turn into changes elsewhere: an Ansible fix for a configuration drift, a hardware case for a node, a Kueue quota change, a reminder to a team holding idle notebooks. Finance uses the monthly roll-up for chargeback, so definitions are written down and changes to them announced.",
        quiz=(
            ("Why weight utilisation by GPU-hours?", "Nodes available for little time should not count as much as busy ones", ("It always gives a higher number", "DCGM cannot average", "Schedulers require it"), "Unweighted means distort the picture."),
            ("A node shows many failed jobs. What supports blaming the node?", "The same jobs succeed on other nodes", ("The node has a low hostname number", "Its utilisation is high", "One user submitted the jobs"), "Separate the workload from the hardware."),
            ("What makes a review produce results?", "Actions with owners and dates that are checked next time", ("More charts", "A longer meeting", "Fewer definitions"), "Data without ownership changes nothing."),
        ),
    ),
}
