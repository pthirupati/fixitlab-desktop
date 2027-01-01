# Simulation references

What the simulators were compared with, what was taken from the comparison, and what is still missing. No third-party
code is copied into this repository: behaviour is reimplemented from documentation and observed semantics. Licences
are as GitHub reported them on 2026-12-29; check the project's own LICENSE before ever copying anything.

## Kubernetes

| Project | Licence | What it does | Compared with |
| --- | --- | --- | --- |
| [kube-scheduler-simulator](https://github.com/kubernetes-sigs/kube-scheduler-simulator) | Apache-2.0 | Runs the real scheduler and shows each plugin's filter and score decision | `k8s_ctl._schedule`, `k8s_ctl_ext.placement_*` |
| [KWOK](https://github.com/kubernetes-sigs/kwok) | Apache-2.0 | Thousands of fake nodes and pods with staged lifecycles | `k8s_ctl`, `k8s_world` |
| [kind](https://github.com/kubernetes-sigs/kind) | Apache-2.0 | Real clusters in containers | cluster shape only |
| [kubernetes-the-hard-way](https://github.com/kelseyhightower/kubernetes-the-hard-way) | Apache-2.0 | Bootstraps every component by hand | `k8s_kubeadm` |
| [NVIDIA k8s-test-infra (nvml-mock)](https://github.com/NVIDIA/k8s-test-infra), [HAMi lab](https://project-hami.io/tutorials/labs/nvml-mock) | Apache-2.0 | Mock NVML so the real device plugin sees fake GPUs; state can be changed at run time | `k8s_gpu`, `k8s_hami` |
| [HAMi](https://github.com/Project-HAMi/HAMi) | Apache-2.0 | GPU sharing by memory and cores | `k8s_hami` |
| [fake-gpu-operator](https://github.com/run-ai/fake-gpu-operator) | MIT | Simulated GPU operator on CPU nodes | `k8s_gpu` |
| [k8sgames](https://github.com/rohitg00/k8sgames) | Apache-2.0 | Browser game with a simulated API | feature list only |

### Gaps closed (`k8s_sched.py`, tests in `backend/tests/test_sim_gaps.py`)

- PriorityClass (built-in classes, `globalDefault`, admission error for a missing class, immutable value),
  `kubectl create priorityclass`, priority-ordered scheduling and preemption. Before: the kind did not exist and a pod
  naming a missing class was accepted.
- `schedulingGates` hold a pod in `SchedulingGated`. Before: gated pods were scheduled.
- A `NoExecute` taint added with `kubectl taint` evicts running pods, honouring `tolerationSeconds`. Before: the
  command reported success and nothing moved.
- A later `NoSchedule` taint no longer removes running DaemonSet pods.
- `hostPort` conflicts block scheduling.
- Preferred node affinity, `PreferNoSchedule` and `ScheduleAnyway` spread now influence placement.

Simplifications: preemption victims are removed at once (no grace period or `nominatedNodeName`) and only resource
shortages are preempted for; score weights are fixed rather than the real plugin normalisation.

### Gaps closed later (`k8s_crd.py`, `k8s_sched_view.py`, `k8s_kwok.py`, `k8s_openshift.py`, `k8s_ray.py`; tests in `backend/tests/test_k8s_extensions.py`)

- CustomResourceDefinitions with structural schema validation, defaults, strict field checking and printer columns;
  finalizers on custom resources and on their definition; RuntimeClass with Pod overhead; `minDomains`.
- A per-node filter and score view (`scheduler-explain <pod>`, and "Scheduling" on a pod in the console). The points
  are this model's weights, not the real plugins' normalised scores.
- KWOK fake nodes (`kwokctl scale node`, at most 200) and `nvml-mock-ctl fail|status|reset` over `ssh` on a GPU node.
- An OpenShift-style cluster profile (`oc` projects, Routes, SCC admission) and KubeRay `RayCluster`.

### Gaps left

- No custom controllers or operators of your own: a custom resource is stored and validated, nothing acts on it.
  CEL rules, conversion webhooks, list types and the scale subresource are refused.
- No component-by-component bootstrap (certificates, kubeconfigs, unit files) as in kubernetes-the-hard-way; the
  kubeadm path is what is simulated.
- OpenShift: no router (a Route's host is not reachable), builds, image streams or OperatorHub.
- Ray: no RayJob, RayService or autoscaling, and no Ray processes run.

## AWS

| Project | Licence | Note |
| --- | --- | --- |
| [Moto](https://github.com/getmoto/moto) | Apache-2.0 | Reference for EC2 refusals |
| [LocalStack](https://github.com/localstack/localstack) | non-standard; repository archived | not used |

Closed (`aws_guards.py`): termination protection was only enforced in graded labs; `DeleteVpc` succeeded with an
internet gateway attached or a NAT gateway present, and left the VPC's security groups and route tables behind.

Left: `DeleteUser` removes a user that still has keys and policies (the console does this; the API would answer
`DeleteConflict`). The other services were not compared call by call.

## Other simulators

Compared from each project's documented behaviour and the vendor behaviour it stands in for, against a reading of our
code. This was not a call-by-call or command-by-command conformance run, so "nothing closed" does not mean parity.
Tests for everything closed here are in `backend/tests/test_sim_gaps_other.py`.

| Simulator here | Reference project | Licence |
| --- | --- | --- |
| Terraform | [OpenTofu](https://github.com/opentofu/opentofu) (Terraform itself is source-available, BUSL) | MPL-2.0 |
| Docker | [Moby](https://github.com/moby/moby) | Apache-2.0 |
| vSphere | [govmomi vcsim](https://github.com/vmware/govmomi) | Apache-2.0 |
| Bare metal / BMC | [sushy-tools](https://github.com/openstack/sushy-tools), [Redfish Mockup Server](https://github.com/DMTF/Redfish-Mockup-Server), [Redfish Interface Emulator](https://github.com/DMTF/Redfish-Interface-Emulator) | Apache-2.0; non-standard; non-standard |
| Networking | [containerlab](https://github.com/srl-labs/containerlab), [vyos-1x](https://github.com/vyos/vyos-1x) | BSD-3-Clause; LGPL-2.1 |
| Monitoring | [Prometheus](https://github.com/prometheus/prometheus), [Alertmanager](https://github.com/prometheus/alertmanager) | Apache-2.0 |
| Azure | [Azurite](https://github.com/Azure/Azurite) (storage only) | MIT |
| GCP | [fake-gcs-server](https://github.com/fsouza/fake-gcs-server), [storage-testbench](https://github.com/googleapis/storage-testbench) (storage only) | BSD-2-Clause; Apache-2.0 |

No widely used open-source emulator of the Azure or GCP management plane (VMs, networks, IAM) was identified; those
refusals follow the providers' documented errors.

### Terraform

Closed: `check` blocks with `assert` (failed assertions warn and never block; before, the block was rejected as
unsupported); `yamlencode`, `yamldecode`, `csvdecode`, `setproduct`, `timecmp`, `base64sha256`, `strrev`, `basename`,
`dirname`.

Left: `terraform test`, scoped `data` blocks inside `check`, `state push` and `replace-provider`, provisioners, and
functions such as `fileset`, `filebase64`, `matchkeys` and `bcrypt`. OpenTofu-only features (state encryption,
provider `for_each`) are out of scope.

### Docker

Nothing closed. Restart policies, healthchecks, OOM kills, in-use refusals for images, volumes and networks, and
Compose are already modelled. Left: Swarm, and `docker cp` of directories.

### vSphere

Closed: CPU and memory hot add, enabled while the VM is off, after which a running VM can grow but not shrink (before:
every CPU or memory change needed power off).

Left: the SOAP/REST API that vcsim serves (no `govc` or PowerCLI), per-guest-OS hot-add limits, the reboot some guests
need, and the legacy `vmotion_precheck` always reporting network and storage as fine.

### Bare metal and BMC

Closed (datacenter hall BMC): Redfish `PATCH` of the boot override (`Once`, `Continuous`, `Disabled`), virtual CD
insert and eject, `LocationIndicatorActive`, `GracefulRestart`; a one-time boot device is used up by the next boot
unless set with `options=persistent`; `ipmitool chassis bootparam get 5` (also in the MAAS console). Before: the boot
device stuck for every later boot and Redfish could only read it.

Left: BIOS settings with apply-on-reset, secure boot, RAID volume creation, the Redfish task and event services, and
`curl` against BMCs in the MAAS console. The MAAS console's boot flag stays set after a boot because its graded labs
read it afterwards.

### Networking

Closed: `tc qdisc` netem delay, jitter and loss on Linux hosts in the network labs, visible in `ping` and cleared by a
reboot (the impairment `containerlab tools netem` applies). VyOS `commit-confirm`, `rollback` and `compare` already
existed.

Left: netem does not affect `traceroute`, TCP, `curl` or `iperf3`; no rate limiting or corruption; no packet capture;
containerlab topology files are not read.

### Monitoring

Nothing closed. Alert `for` states, silences, inhibition, routing and a broad PromQL function set are already there.
Left, as `monitoring_promql` documents: no staleness handling, no real subquery history, no `@` modifier, no native
histograms.

### Azure

Closed: `CanNotDelete` locks (`az lock create|list|delete`), inherited by the resources in a locked group; deleting a
resource group no longer removes a locked disk; storage account and container naming rules.

Left: `ReadOnly` locks, lock buttons in the portal, and the blob data plane Azurite serves (upload, leases, soft
delete).

### GCP

Closed: Compute Engine deletion protection; `gsutil rb` and Terraform without `force_destroy` refuse a bucket that
still has objects; `gsutil rm [-r]`; bucket naming rules. The Cloud Console button still empties and deletes, as the
real console does after its confirmation.

Left: object upload and download, versioning, preconditions and resumable uploads, and a deletion protection checkbox
in the console.
