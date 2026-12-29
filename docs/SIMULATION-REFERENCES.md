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

### Gaps left

- No per-node filter/score breakdown (the main feature of kube-scheduler-simulator).
- No CustomResourceDefinitions or custom controllers. Applying one is refused with "no matches for kind".
- No user finalizers, so there is no stuck-`Terminating` scenario from them.
- No `minDomains`, RuntimeClass or Pod overhead.
- No component-by-component bootstrap (certificates, kubeconfigs, unit files) as in kubernetes-the-hard-way; the
  kubeadm path is what is simulated.
- No run-time GPU fault control equivalent to `nvml-mock-ctl`.
- No large-scale node simulation (KWOK).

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

References found for later passes. Their behaviour was **not** compared in this one, so no gap is claimed either way.

| Simulator here | Reference project | Licence |
| --- | --- | --- |
| Terraform | [OpenTofu](https://github.com/opentofu/opentofu) (Terraform itself is source-available, BUSL) | MPL-2.0 |
| Docker | [Moby](https://github.com/moby/moby) | Apache-2.0 |
| vSphere | [govmomi vcsim](https://github.com/vmware/govmomi) | Apache-2.0 |
| Bare metal / BMC | [sushy-tools](https://github.com/openstack/sushy-tools), [Redfish Mockup Server](https://github.com/DMTF/Redfish-Mockup-Server) | Apache-2.0; non-standard |
| Networking | [containerlab](https://github.com/srl-labs/containerlab) | BSD-3-Clause |
| Monitoring | [Prometheus](https://github.com/prometheus/prometheus) | Apache-2.0 |
| Azure storage | [Azurite](https://github.com/Azure/Azurite) | MIT |
| GCP storage | [fake-gcs-server](https://github.com/fsouza/fake-gcs-server) | BSD-2-Clause |
