# Infrastructure tutorial gaps

Written by `tools/measure_tutorial_gaps.py` from the generated website data. Template text (the same block in 5 or more tutorials) is ignored. A tutorial is **thin** when it has fewer than 6 of the 8 kinds of material, or under 350 words of its own. The checks show presence, not quality.

Tutorials in scope: 318. Thin: 317.

## By technology

| Technology | Tutorials | Thin | Levels covered | Concept and why | Architecture | Diagram | Worked example | Commands with output | Troubleshooting | Real-world use | Quiz |
|---|---|---|---|---|---|---|---|---|---|---|---|
| GPU | 21 | 21 | beginner, intermediate, advanced, expert, enterprise | 13/21 | 2/21 | 0/21 | 10/21 | 0/21 | 4/21 | 3/21 | 21/21 |
| AI Infrastructure | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 10/10 | 0/10 | 0/10 | 10/10 | 0/10 | 1/10 | 1/10 | 10/10 |
| AI Engineering | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 0/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |
| AI & Agents | 3 | 3 | beginner | 3/3 | 0/3 | 3/3 | 0/3 | 0/3 | 0/3 | 0/3 | 3/3 |
| Kubernetes | 29 | 29 | beginner, intermediate, advanced, expert, enterprise | 20/29 | 1/29 | 0/29 | 20/29 | 0/29 | 0/29 | 1/29 | 29/29 |
| Docker | 14 | 13 | beginner, intermediate, advanced, expert, enterprise | 14/14 | 1/14 | 4/14 | 10/14 | 4/14 | 0/14 | 1/14 | 14/14 |
| Containerd | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 4/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |
| Podman | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 5/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |
| Linux | 25 | 25 | beginner, intermediate, advanced, expert, enterprise | 15/25 | 0/25 | 0/25 | 20/25 | 0/25 | 0/25 | 0/25 | 25/25 |
| RHEL Linux | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 2/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |
| Bash | 14 | 14 | beginner, intermediate, advanced, expert, enterprise | 3/14 | 0/14 | 0/14 | 10/14 | 4/14 | 1/14 | 0/14 | 14/14 |
| Windows | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 2/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |
| VMware | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 3/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |
| Bare Metal | 27 | 27 | beginner, intermediate, advanced, expert, enterprise | 14/27 | 1/27 | 0/27 | 20/27 | 0/27 | 2/27 | 1/27 | 27/27 |
| MAAS | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 8/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |
| Networking | 25 | 25 | beginner, intermediate, advanced, expert, enterprise | 10/25 | 0/25 | 0/25 | 20/25 | 4/25 | 2/25 | 0/25 | 25/25 |
| Cisco | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 1/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |
| VyOS | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 2/10 | 0/10 | 0/10 | 10/10 | 0/10 | 1/10 | 0/10 | 10/10 |
| Nmap | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 2/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |
| Wireshark | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 0/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |
| AWS | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 4/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |
| Azure | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 1/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |
| GCP | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 1/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |
| Terraform | 10 | 10 | beginner, intermediate, advanced, expert, enterprise | 5/10 | 0/10 | 0/10 | 10/10 | 0/10 | 0/10 | 0/10 | 10/10 |

## By tutorial

`y` present, `-` missing. Own words excludes template text and code.

| Course | Tutorial | Level | Own words | Concept and why | Architecture | Diagram | Worked example | Commands with output | Troubleshooting | Real-world use | Quiz | State |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ai-infrastructure-engineering | `ai-infra-gpu-fundamentals` | beginner | 481 | y | y | - | - | - | y | - | y | thin |
| ai-infrastructure-engineering | `ai-infra-cuda-rocm` | intermediate | 384 | y | - | - | - | - | y | - | y | thin |
| ai-infrastructure-engineering | `ai-infra-multi-gpu-clusters` | advanced | 395 | y | y | - | - | - | - | - | y | thin |
| ai-infrastructure-engineering | `ai-infra-vllm-triton` | expert | 373 | y | - | - | - | - | - | y | y | thin |
| ai-infrastructure-engineering | `ai-infra-datacenter-design` | enterprise | 430 | y | - | - | - | - | - | - | y | thin |
| gpu-datacenter-operations | `gpu-dc-nvidia-drivers` | beginner | 506 | y | - | - | - | - | - | - | y | thin |
| gpu-datacenter-operations | `gpu-dc-thermal-throttling` | intermediate | 511 | y | - | - | - | - | - | y | y | thin |
| gpu-datacenter-operations | `gpu-dc-monitoring` | advanced | 523 | y | - | - | - | - | - | - | y | thin |
| gpu-datacenter-operations | `gpu-dc-incident-response` | expert | 536 | y | - | - | - | - | - | y | y | thin |
| gpu-nvidia-zero-hero | `gpu-nvidia-zero-hero-m01-gpu-architecture-overview` | beginner | 30 | - | - | - | y | - | - | - | y | thin |
| gpu-nvidia-zero-hero | `gpu-nvidia-zero-hero-m02-nvidia-drivers-and-cuda-toolkit` | beginner | 32 | - | - | - | y | - | - | - | y | thin |
| gpu-nvidia-zero-hero | `gpu-nvidia-zero-hero-m03-nvidia-smi-and-monitoring` | intermediate | 30 | - | - | - | y | - | - | - | y | thin |
| gpu-nvidia-zero-hero | `gpu-nvidia-zero-hero-m04-container-gpu-passthrough` | intermediate | 30 | - | - | - | y | - | - | - | y | thin |
| gpu-nvidia-zero-hero | `gpu-nvidia-zero-hero-m05-kubernetes-gpu-scheduling` | advanced | 30 | - | - | - | y | - | - | - | y | thin |
| gpu-nvidia-zero-hero | `gpu-nvidia-zero-hero-m06-mig-and-multi-tenant-gpus` | advanced | 31 | - | - | - | y | - | - | - | y | thin |
| gpu-nvidia-zero-hero | `gpu-nvidia-zero-hero-m07-ai-training-workload-basics` | expert | 263 | y | - | - | y | - | - | - | y | thin |
| gpu-nvidia-zero-hero | `gpu-nvidia-zero-hero-m08-inference-optimization` | expert | 29 | - | - | - | y | - | - | - | y | thin |
| gpu-nvidia-zero-hero | `gpu-nvidia-zero-hero-m09-troubleshooting-gpu-nodes` | enterprise | 30 | - | - | - | y | - | - | - | y | thin |
| gpu-nvidia-zero-hero | `gpu-nvidia-zero-hero-m10-enterprise-gpu-operations` | enterprise | 77 | y | - | - | y | - | - | - | y | thin |
| guides-gpu | `gpu-nvidia-zero-to-hero` | beginner | 499 | y | - | - | - | - | y | - | y | thin |
| guides-gpu | `nvidia-amd-gpu-troubleshooting` | beginner | 245 | y | - | - | - | - | y | - | y | thin |
| ai-infrastructure-zero-hero | `ai-infrastructure-zero-hero-m01-gpu-fundamentals:-nvidia-and-amd` | beginner | 147 | y | - | - | y | - | - | - | y | thin |
| ai-infrastructure-zero-hero | `ai-infrastructure-zero-hero-m02-cuda-rocm-and-driver-lifecycle` | beginner | 141 | y | - | - | y | - | - | - | y | thin |
| ai-infrastructure-zero-hero | `ai-infrastructure-zero-hero-m03-gpu-memory-pcie-and-numa` | intermediate | 85 | y | - | - | y | - | - | - | y | thin |
| ai-infrastructure-zero-hero | `ai-infrastructure-zero-hero-m04-gpu-monitoring-and-thermal-ops` | intermediate | 75 | y | - | - | y | - | - | - | y | thin |
| ai-infrastructure-zero-hero | `ai-infrastructure-zero-hero-m05-vllm-triton-and-nim-inference` | advanced | 202 | y | - | - | y | - | - | - | y | thin |
| ai-infrastructure-zero-hero | `ai-infrastructure-zero-hero-m06-kserve-and-kubeflow-on-kubernetes` | advanced | 131 | y | - | - | y | - | - | - | y | thin |
| ai-infrastructure-zero-hero | `ai-infrastructure-zero-hero-m07-ray-and-distributed-training` | expert | 130 | y | - | - | y | - | - | - | y | thin |
| ai-infrastructure-zero-hero | `ai-infrastructure-zero-hero-m08-multi-gpu-clusters-and-scheduling` | expert | 103 | y | - | - | y | - | - | - | y | thin |
| ai-infrastructure-zero-hero | `ai-infrastructure-zero-hero-m09-ai-datacenter-and-capacity-planning` | enterprise | 347 | y | - | - | y | - | - | - | y | thin |
| ai-infrastructure-zero-hero | `ai-infrastructure-zero-hero-m10-gpu-incident-response-and-rca` | enterprise | 114 | y | - | - | y | - | y | y | y | thin |
| ai-engineering-zero-hero | `ai-engineering-zero-hero-m01-ml-and-deep-learning-foundations` | beginner | 0 | - | - | - | y | - | - | - | y | thin |
| ai-engineering-zero-hero | `ai-engineering-zero-hero-m02-mlops-pipelines-and-registries` | beginner | 43 | - | - | - | y | - | - | - | y | thin |
| ai-engineering-zero-hero | `ai-engineering-zero-hero-m03-llmops-and-prompt-lifecycle` | intermediate | 0 | - | - | - | y | - | - | - | y | thin |
| ai-engineering-zero-hero | `ai-engineering-zero-hero-m04-generative-ai-system-design` | intermediate | 0 | - | - | - | y | - | - | - | y | thin |
| ai-engineering-zero-hero | `ai-engineering-zero-hero-m05-ai-agents-and-tool-use` | advanced | 149 | - | - | - | y | - | - | - | y | thin |
| ai-engineering-zero-hero | `ai-engineering-zero-hero-m06-rag-architecture-and-evals` | advanced | 148 | - | - | - | y | - | - | - | y | thin |
| ai-engineering-zero-hero | `ai-engineering-zero-hero-m07-vector-databases-and-embeddings` | expert | 0 | - | - | - | y | - | - | - | y | thin |
| ai-engineering-zero-hero | `ai-engineering-zero-hero-m08-inference-optimization` | expert | 0 | - | - | - | y | - | - | - | y | thin |
| ai-engineering-zero-hero | `ai-engineering-zero-hero-m09-responsible-ai-and-guardrails` | enterprise | 0 | - | - | - | y | - | - | - | y | thin |
| ai-engineering-zero-hero | `ai-engineering-zero-hero-m10-enterprise-ai-platform-ops` | enterprise | 0 | - | - | - | y | - | - | - | y | thin |
| guides-ai-agents | `how-llm-agents-work-loop-tools-memory` | beginner | 925 | y | - | y | - | - | - | - | y | thin |
| guides-ai-agents | `mcp-connecting-tools-to-models` | beginner | 944 | y | - | y | - | - | - | - | y | thin |
| guides-ai-agents | `building-workflows-with-node-graph-automation` | beginner | 767 | y | - | y | - | - | - | - | y | thin |
| guides-kubernetes | `kubernetes-core-concepts` | beginner | 291 | y | - | - | - | - | - | - | y | thin |
| guides-kubernetes | `kubernetes-pods-and-deployments` | beginner | 827 | y | - | - | - | - | - | - | y | thin |
| guides-kubernetes | `kubernetes-services-and-ingress` | beginner | 1120 | y | - | - | - | - | - | - | y | thin |
| guides-kubernetes | `kubernetes-configmaps-secrets-and-probes` | beginner | 1145 | y | - | - | - | - | - | - | y | thin |
| guides-kubernetes | `kubernetes-troubleshooting-crashloopbackoff-and-pending` | beginner | 1319 | y | - | - | - | - | - | - | y | thin |
| kubernetes-deep-zero-hero | `kubernetes-deep-zero-hero-m01-cluster-architecture-and-kubectl` | beginner | 29 | - | - | - | y | - | - | - | y | thin |
| kubernetes-deep-zero-hero | `kubernetes-deep-zero-hero-m02-pods-deployments-and-services` | beginner | 210 | y | - | - | y | - | - | - | y | thin |
| kubernetes-deep-zero-hero | `kubernetes-deep-zero-hero-m03-configmaps-secrets-and-storage` | intermediate | 336 | y | - | - | y | - | - | - | y | thin |
| kubernetes-deep-zero-hero | `kubernetes-deep-zero-hero-m04-ingress-tls-and-networking` | intermediate | 347 | y | - | - | y | - | - | - | y | thin |
| kubernetes-deep-zero-hero | `kubernetes-deep-zero-hero-m05-rbac-psa-and-network-policies` | advanced | 354 | y | - | - | y | - | - | - | y | thin |
| kubernetes-deep-zero-hero | `kubernetes-deep-zero-hero-m06-helm-operators-and-crds` | advanced | 37 | - | - | - | y | - | - | - | y | thin |
| kubernetes-deep-zero-hero | `kubernetes-deep-zero-hero-m07-cluster-upgrades-and-ha` | expert | 29 | - | - | - | y | - | - | - | y | thin |
| kubernetes-deep-zero-hero | `kubernetes-deep-zero-hero-m08-multi-cluster-and-gitops` | expert | 28 | - | - | - | y | - | - | - | y | thin |
| kubernetes-deep-zero-hero | `kubernetes-deep-zero-hero-m09-gpu-scheduling-and-ai-workloads` | enterprise | 262 | y | - | - | y | - | - | - | y | thin |
| kubernetes-deep-zero-hero | `kubernetes-deep-zero-hero-m10-production-troubleshooting-and-dr` | enterprise | 29 | - | - | - | y | - | - | - | y | thin |
| kubernetes-platform-zero-hero | `kubernetes-platform-zero-hero-m01-pods-deployments-and-services` | beginner | 220 | y | - | - | y | - | - | - | y | thin |
| kubernetes-platform-zero-hero | `kubernetes-platform-zero-hero-m02-configmaps-secrets-and-volumes` | beginner | 338 | y | - | - | y | - | - | - | y | thin |
| kubernetes-platform-zero-hero | `kubernetes-platform-zero-hero-m03-ingress-tls-and-external-dns` | intermediate | 352 | y | - | - | y | - | - | - | y | thin |
| kubernetes-platform-zero-hero | `kubernetes-platform-zero-hero-m04-rbac-psp-psa-and-network-policies` | intermediate | 356 | y | - | - | y | - | - | - | y | thin |
| kubernetes-platform-zero-hero | `kubernetes-platform-zero-hero-m05-helm-charts-and-releases` | advanced | 22 | - | - | - | y | - | - | - | y | thin |
| kubernetes-platform-zero-hero | `kubernetes-platform-zero-hero-m06-observability:-metrics-logs-traces` | advanced | 39 | - | - | - | y | - | - | - | y | thin |
| kubernetes-platform-zero-hero | `kubernetes-platform-zero-hero-m07-cluster-autoscaling-and-quotas` | expert | 31 | - | - | - | y | - | - | - | y | thin |
| kubernetes-platform-zero-hero | `kubernetes-platform-zero-hero-m08-gitops-with-argo-cd---flux` | expert | 42 | - | - | - | y | - | - | - | y | thin |
| kubernetes-platform-zero-hero | `kubernetes-platform-zero-hero-m09-service-mesh-fundamentals` | enterprise | 324 | y | - | - | y | - | - | - | y | thin |
| kubernetes-platform-zero-hero | `kubernetes-platform-zero-hero-m10-multi-cluster-and-disaster-recovery` | enterprise | 331 | y | - | - | y | - | - | - | y | thin |
| kubernetes-production-zero-to-hero | `k8s-prod-architecture` | beginner | 597 | y | y | - | - | - | - | - | y | thin |
| kubernetes-production-zero-to-hero | `k8s-prod-networking-storage` | intermediate | 559 | y | - | - | - | - | - | - | y | thin |
| kubernetes-production-zero-to-hero | `k8s-prod-security` | advanced | 495 | y | - | - | - | - | - | - | y | thin |
| kubernetes-production-zero-to-hero | `k8s-prod-gpu-scheduling` | expert | 494 | y | - | - | - | - | - | y | y | thin |
| docker-containers-zero-hero | `docker-containers-zero-hero-m01-images-layers-and-registries` | beginner | 204 | y | - | - | y | - | - | - | y | thin |
| docker-containers-zero-hero | `docker-containers-zero-hero-m02-running-containers-and-port-mapping` | beginner | 166 | y | - | - | y | - | - | - | y | thin |
| docker-containers-zero-hero | `docker-containers-zero-hero-m03-volumes-and-bind-mounts` | intermediate | 330 | y | - | - | y | - | - | - | y | thin |
| docker-containers-zero-hero | `docker-containers-zero-hero-m04-dockerfile-best-practices` | intermediate | 307 | y | - | - | y | - | - | - | y | thin |
| docker-containers-zero-hero | `docker-containers-zero-hero-m05-compose-multi-service-stacks` | advanced | 337 | y | - | - | y | - | - | - | y | thin |
| docker-containers-zero-hero | `docker-containers-zero-hero-m06-networking-and-service-discovery` | advanced | 342 | y | - | - | y | - | - | - | y | thin |
| docker-containers-zero-hero | `docker-containers-zero-hero-m07-resource-limits-and-health-checks` | expert | 166 | y | - | - | y | - | - | - | y | thin |
| docker-containers-zero-hero | `docker-containers-zero-hero-m08-security-scanning-and-rootless-mode` | expert | 166 | y | - | - | y | - | - | - | y | thin |
| docker-containers-zero-hero | `docker-containers-zero-hero-m09-ci-cd-image-pipelines` | enterprise | 200 | y | - | - | y | - | - | - | y | thin |
| docker-containers-zero-hero | `docker-containers-zero-hero-m10-production-orchestration-handoff-to-kube` | enterprise | 166 | y | - | - | y | - | - | - | y | thin |
| guides-docker | `docker-getting-started` | beginner | 287 | y | - | y | - | y | - | - | y | thin |
| guides-docker | `docker-images-and-dockerfiles` | beginner | 1108 | y | - | y | - | y | - | - | y | thin |
| guides-docker | `docker-containers-volumes-networks` | beginner | 971 | y | - | y | - | y | - | - | y | thin |
| guides-docker | `docker-compose-multi-service-apps` | beginner | 1268 | y | y | y | - | y | - | y | y | ok |
| containerd-runtime-zero-hero | `containerd-runtime-zero-hero-m01-containerd-architecture` | beginner | 53 | - | - | - | y | - | - | - | y | thin |
| containerd-runtime-zero-hero | `containerd-runtime-zero-hero-m02-ctr-cli-and-namespaces` | beginner | 130 | - | - | - | y | - | - | - | y | thin |
| containerd-runtime-zero-hero | `containerd-runtime-zero-hero-m03-cri-with-kubernetes` | intermediate | 38 | - | - | - | y | - | - | - | y | thin |
| containerd-runtime-zero-hero | `containerd-runtime-zero-hero-m04-image-pull-and-unpack` | intermediate | 201 | y | - | - | y | - | - | - | y | thin |
| containerd-runtime-zero-hero | `containerd-runtime-zero-hero-m05-snapshots-and-overlays` | advanced | 53 | - | - | - | y | - | - | - | y | thin |
| containerd-runtime-zero-hero | `containerd-runtime-zero-hero-m06-crictl-debugging-pods` | advanced | 184 | y | - | - | y | - | - | - | y | thin |
| containerd-runtime-zero-hero | `containerd-runtime-zero-hero-m07-registry-configuration` | expert | 199 | y | - | - | y | - | - | - | y | thin |
| containerd-runtime-zero-hero | `containerd-runtime-zero-hero-m08-security-and-seccomp` | expert | 53 | - | - | - | y | - | - | - | y | thin |
| containerd-runtime-zero-hero | `containerd-runtime-zero-hero-m09-performance-tuning` | enterprise | 326 | y | - | - | y | - | - | - | y | thin |
| containerd-runtime-zero-hero | `containerd-runtime-zero-hero-m10-enterprise-container-hosts` | enterprise | 53 | - | - | - | y | - | - | - | y | thin |
| podman-containers-zero-hero | `podman-containers-zero-hero-m01-oci-images-and-registries` | beginner | 235 | y | - | - | y | - | - | - | y | thin |
| podman-containers-zero-hero | `podman-containers-zero-hero-m02-podman-rootless-containers` | beginner | 212 | y | - | - | y | - | - | - | y | thin |
| podman-containers-zero-hero | `podman-containers-zero-hero-m03-pods-systemd-units-and-quadlet` | intermediate | 267 | y | - | - | y | - | - | - | y | thin |
| podman-containers-zero-hero | `podman-containers-zero-hero-m04-containerd-architecture` | intermediate | 29 | - | - | - | y | - | - | - | y | thin |
| podman-containers-zero-hero | `podman-containers-zero-hero-m05-cri-and-kubernetes-runtime` | advanced | 31 | - | - | - | y | - | - | - | y | thin |
| podman-containers-zero-hero | `podman-containers-zero-hero-m06-networking-and-volumes` | advanced | 262 | y | - | - | y | - | - | - | y | thin |
| podman-containers-zero-hero | `podman-containers-zero-hero-m07-security-profiles-and-seccomp` | expert | 31 | - | - | - | y | - | - | - | y | thin |
| podman-containers-zero-hero | `podman-containers-zero-hero-m08-image-signing-and-sbom` | expert | 235 | y | - | - | y | - | - | - | y | thin |
| podman-containers-zero-hero | `podman-containers-zero-hero-m09-migration-from-docker` | enterprise | 30 | - | - | - | y | - | - | - | y | thin |
| podman-containers-zero-hero | `podman-containers-zero-hero-m10-enterprise-container-hosts` | enterprise | 30 | - | - | - | y | - | - | - | y | thin |
| guides-linux | `linux-command-line-basics` | beginner | 330 | y | - | - | - | - | - | - | y | thin |
| guides-linux | `linux-file-permissions-ownership-deep-dive` | beginner | 1011 | y | - | - | - | - | - | - | y | thin |
| guides-linux | `linux-processes-systemd-services` | beginner | 1258 | y | - | - | - | - | - | - | y | thin |
| guides-linux | `linux-users-groups-sudo` | beginner | 1039 | y | - | - | - | - | - | - | y | thin |
| guides-linux | `linux-disks-lvm-filesystems` | beginner | 1373 | y | - | - | - | - | - | - | y | thin |
| linux-rhcsa-rhce-zero-hero | `linux-rhcsa-rhce-zero-hero-m01-filesystem-users-and-permissions` | beginner | 155 | - | - | - | y | - | - | - | y | thin |
| linux-rhcsa-rhce-zero-hero | `linux-rhcsa-rhce-zero-hero-m02-systemd-journals-and-boot` | beginner | 124 | y | - | - | y | - | - | - | y | thin |
| linux-rhcsa-rhce-zero-hero | `linux-rhcsa-rhce-zero-hero-m03-storage-lvm-and-raid` | intermediate | 352 | y | - | - | y | - | - | - | y | thin |
| linux-rhcsa-rhce-zero-hero | `linux-rhcsa-rhce-zero-hero-m04-networking-and-firewalld` | intermediate | 280 | y | - | - | y | - | - | - | y | thin |
| linux-rhcsa-rhce-zero-hero | `linux-rhcsa-rhce-zero-hero-m05-selinux-and-apparmor` | advanced | 186 | y | - | - | y | - | - | - | y | thin |
| linux-rhcsa-rhce-zero-hero | `linux-rhcsa-rhce-zero-hero-m06-containers-and-podman-basics` | advanced | 269 | y | - | - | y | - | - | - | y | thin |
| linux-rhcsa-rhce-zero-hero | `linux-rhcsa-rhce-zero-hero-m07-ansible-ad-hoc-and-playbooks` | expert | 30 | - | - | - | y | - | - | - | y | thin |
| linux-rhcsa-rhce-zero-hero | `linux-rhcsa-rhce-zero-hero-m08-performance-tuning-and-cgroups` | expert | 147 | - | - | - | y | - | - | - | y | thin |
| linux-rhcsa-rhce-zero-hero | `linux-rhcsa-rhce-zero-hero-m09-kernel-kdump-and-upgrades` | enterprise | 38 | - | - | - | y | - | - | - | y | thin |
| linux-rhcsa-rhce-zero-hero | `linux-rhcsa-rhce-zero-hero-m10-production-incidents-and-leapp` | enterprise | 30 | - | - | - | y | - | - | - | y | thin |
| linux-sysadmin-zero-hero | `linux-sysadmin-zero-hero-m01-shell-navigation-and-file-hierarchy` | beginner | 51 | - | - | - | y | - | - | - | y | thin |
| linux-sysadmin-zero-hero | `linux-sysadmin-zero-hero-m02-users-groups-and-permissions` | beginner | 155 | - | - | - | y | - | - | - | y | thin |
| linux-sysadmin-zero-hero | `linux-sysadmin-zero-hero-m03-package-managers-and-services` | intermediate | 282 | y | - | - | y | - | - | - | y | thin |
| linux-sysadmin-zero-hero | `linux-sysadmin-zero-hero-m04-processes-signals-and-systemd` | intermediate | 96 | y | - | - | y | - | - | - | y | thin |
| linux-sysadmin-zero-hero | `linux-sysadmin-zero-hero-m05-storage-partitions-and-lvm` | advanced | 352 | y | - | - | y | - | - | - | y | thin |
| linux-sysadmin-zero-hero | `linux-sysadmin-zero-hero-m06-networking-dns-and-firewalls` | advanced | 290 | y | - | - | y | - | - | - | y | thin |
| linux-sysadmin-zero-hero | `linux-sysadmin-zero-hero-m07-logs-journald-and-troubleshooting` | expert | 38 | - | - | - | y | - | - | - | y | thin |
| linux-sysadmin-zero-hero | `linux-sysadmin-zero-hero-m08-shell-scripting-fundamentals` | expert | 29 | - | - | - | y | - | - | - | y | thin |
| linux-sysadmin-zero-hero | `linux-sysadmin-zero-hero-m09-security-hardening-and-selinux-basics` | enterprise | 190 | y | - | - | y | - | - | - | y | thin |
| linux-sysadmin-zero-hero | `linux-sysadmin-zero-hero-m10-production-runbooks-and-on-call-drills` | enterprise | 31 | - | - | - | y | - | - | - | y | thin |
| rhel-linux-zero-hero | `rhel-linux-zero-hero-m01-rhel-subscription-and-repositories` | beginner | 0 | - | - | - | y | - | - | - | y | thin |
| rhel-linux-zero-hero | `rhel-linux-zero-hero-m02-package-management-with-dnf` | beginner | 0 | - | - | - | y | - | - | - | y | thin |
| rhel-linux-zero-hero | `rhel-linux-zero-hero-m03-systemd-targets-and-services` | intermediate | 252 | y | - | - | y | - | - | - | y | thin |
| rhel-linux-zero-hero | `rhel-linux-zero-hero-m04-firewalld-and-selinux` | intermediate | 0 | - | - | - | y | - | - | - | y | thin |
| rhel-linux-zero-hero | `rhel-linux-zero-hero-m05-storage-and-lvm-on-rhel` | advanced | 228 | y | - | - | y | - | - | - | y | thin |
| rhel-linux-zero-hero | `rhel-linux-zero-hero-m06-sssd-and-identity-integration` | advanced | 0 | - | - | - | y | - | - | - | y | thin |
| rhel-linux-zero-hero | `rhel-linux-zero-hero-m07-kernel-tuning-and-kdump` | expert | 0 | - | - | - | y | - | - | - | y | thin |
| rhel-linux-zero-hero | `rhel-linux-zero-hero-m08-auditd-and-compliance` | expert | 0 | - | - | - | y | - | - | - | y | thin |
| rhel-linux-zero-hero | `rhel-linux-zero-hero-m09-patching-and-lifecycle` | enterprise | 0 | - | - | - | y | - | - | - | y | thin |
| rhel-linux-zero-hero | `rhel-linux-zero-hero-m10-enterprise-rhel-operations` | enterprise | 51 | - | - | - | y | - | - | - | y | thin |
| bash-shell-zero-hero | `bash-shell-zero-hero-m01-shell-syntax-quoting-and-expansion` | beginner | 41 | - | - | - | y | - | - | - | y | thin |
| bash-shell-zero-hero | `bash-shell-zero-hero-m02-variables-arrays-and-parameter-expansion` | beginner | 41 | - | - | - | y | - | - | - | y | thin |
| bash-shell-zero-hero | `bash-shell-zero-hero-m03-conditionals-tests-and-exit-codes` | intermediate | 41 | - | - | - | y | - | - | - | y | thin |
| bash-shell-zero-hero | `bash-shell-zero-hero-m04-loops-functions-and-sourcing` | intermediate | 39 | - | - | - | y | - | - | - | y | thin |
| bash-shell-zero-hero | `bash-shell-zero-hero-m05-text-processing-with-awk-sed-grep` | advanced | 39 | - | - | - | y | - | - | - | y | thin |
| bash-shell-zero-hero | `bash-shell-zero-hero-m06-process-control-and-job-control` | advanced | 32 | - | - | - | y | - | - | - | y | thin |
| bash-shell-zero-hero | `bash-shell-zero-hero-m07-signal-traps-and-error-handling` | expert | 32 | - | - | - | y | - | - | - | y | thin |
| bash-shell-zero-hero | `bash-shell-zero-hero-m08-debugging-with-set--x-and-shellcheck` | expert | 33 | - | - | - | y | - | - | - | y | thin |
| bash-shell-zero-hero | `bash-shell-zero-hero-m09-production-scripting-patterns` | enterprise | 30 | - | - | - | y | - | - | - | y | thin |
| bash-shell-zero-hero | `bash-shell-zero-hero-m10-enterprise-automation-and-ci-hooks` | enterprise | 32 | - | - | - | y | - | - | - | y | thin |
| guides-bash | `bash-scripting-introduction` | beginner | 266 | - | - | - | - | y | y | - | y | thin |
| guides-bash | `bash-shell-scripting-fundamentals` | beginner | 685 | y | - | - | - | y | - | - | y | thin |
| guides-bash | `bash-variables-conditionals-loops` | beginner | 727 | y | - | - | - | y | - | - | y | thin |
| guides-bash | `bash-robust-production-scripts` | beginner | 900 | y | - | - | - | y | - | - | y | thin |
| windows-server-zero-hero | `windows-server-zero-hero-m01-server-manager-and-roles` | beginner | 30 | - | - | - | y | - | - | - | y | thin |
| windows-server-zero-hero | `windows-server-zero-hero-m02-active-directory-and-group-policy` | beginner | 150 | - | - | - | y | - | - | - | y | thin |
| windows-server-zero-hero | `windows-server-zero-hero-m03-dns-and-dhcp-on-windows` | intermediate | 273 | y | - | - | y | - | - | - | y | thin |
| windows-server-zero-hero | `windows-server-zero-hero-m04-iis-and-reverse-proxy` | intermediate | 30 | - | - | - | y | - | - | - | y | thin |
| windows-server-zero-hero | `windows-server-zero-hero-m05-powershell-remoting-and-dsc-intro` | advanced | 31 | - | - | - | y | - | - | - | y | thin |
| windows-server-zero-hero | `windows-server-zero-hero-m06-failover-clustering` | advanced | 28 | - | - | - | y | - | - | - | y | thin |
| windows-server-zero-hero | `windows-server-zero-hero-m07-wsus-and-patch-management` | expert | 30 | - | - | - | y | - | - | - | y | thin |
| windows-server-zero-hero | `windows-server-zero-hero-m08-event-logs-and-performance-counters` | expert | 365 | y | - | - | y | - | - | - | y | thin |
| windows-server-zero-hero | `windows-server-zero-hero-m09-hyper-v-and-nested-virtualization` | enterprise | 30 | - | - | - | y | - | - | - | y | thin |
| windows-server-zero-hero | `windows-server-zero-hero-m10-hybrid-identity-with-azure-ad` | enterprise | 31 | - | - | - | y | - | - | - | y | thin |
| vmware-vsphere-zero-hero | `vmware-vsphere-zero-hero-m01-vcenter-inventory-and-datacenters` | beginner | 30 | - | - | - | y | - | - | - | y | thin |
| vmware-vsphere-zero-hero | `vmware-vsphere-zero-hero-m02-esxi-hosts-and-clusters` | beginner | 30 | - | - | - | y | - | - | - | y | thin |
| vmware-vsphere-zero-hero | `vmware-vsphere-zero-hero-m03-vm-provisioning-and-templates` | intermediate | 30 | - | - | - | y | - | - | - | y | thin |
| vmware-vsphere-zero-hero | `vmware-vsphere-zero-hero-m04-storage:-vmfs-nfs-and-vsan-intro` | intermediate | 264 | y | - | - | y | - | - | - | y | thin |
| vmware-vsphere-zero-hero | `vmware-vsphere-zero-hero-m05-networking:-vswitches-and-port-groups` | advanced | 159 | - | - | - | y | - | - | - | y | thin |
| vmware-vsphere-zero-hero | `vmware-vsphere-zero-hero-m06-vmotion-and-drs` | advanced | 29 | - | - | - | y | - | - | - | y | thin |
| vmware-vsphere-zero-hero | `vmware-vsphere-zero-hero-m07-ha-admission-control-and-ft-intro` | expert | 42 | - | - | - | y | - | - | - | y | thin |
| vmware-vsphere-zero-hero | `vmware-vsphere-zero-hero-m08-snapshots-and-backup-integration` | expert | 327 | y | - | - | y | - | - | - | y | thin |
| vmware-vsphere-zero-hero | `vmware-vsphere-zero-hero-m09-monitoring-with-vrealize---aria` | enterprise | 39 | - | - | - | y | - | - | - | y | thin |
| vmware-vsphere-zero-hero | `vmware-vsphere-zero-hero-m10-troubleshooting-cpu-ready-and-storage-la` | enterprise | 254 | y | - | - | y | - | - | - | y | thin |
| bare-metal-datacenter-zero-hero | `bare-metal-datacenter-zero-hero-m01-bios-uefi-and-firmware` | beginner | 43 | - | - | - | y | - | - | - | y | thin |
| bare-metal-datacenter-zero-hero | `bare-metal-datacenter-zero-hero-m02-pxe-ipxe-tftp-and-dhcp` | beginner | 86 | y | - | - | y | - | - | - | y | thin |
| bare-metal-datacenter-zero-hero | `bare-metal-datacenter-zero-hero-m03-kickstart-cloud-init-and-imaging` | intermediate | 39 | - | - | - | y | - | - | - | y | thin |
| bare-metal-datacenter-zero-hero | `bare-metal-datacenter-zero-hero-m04-ipmi-redfish-and-bmc-ops` | intermediate | 201 | y | - | - | y | - | - | - | y | thin |
| bare-metal-datacenter-zero-hero | `bare-metal-datacenter-zero-hero-m05-dell-idrac-hp-ilo-lenovo-xclarity` | advanced | 43 | - | - | - | y | - | - | - | y | thin |
| bare-metal-datacenter-zero-hero | `bare-metal-datacenter-zero-hero-m06-rack-design-and-datacenter-networking` | advanced | 149 | - | - | - | y | - | - | - | y | thin |
| bare-metal-datacenter-zero-hero | `bare-metal-datacenter-zero-hero-m07-maas-architecture-and-provisioning` | expert | 52 | - | - | - | y | - | - | - | y | thin |
| bare-metal-datacenter-zero-hero | `bare-metal-datacenter-zero-hero-m08-metal3-and-bare-metal-kubernetes` | expert | 30 | - | - | - | y | - | - | - | y | thin |
| bare-metal-datacenter-zero-hero | `bare-metal-datacenter-zero-hero-m09-hardware-and-storage-failures` | enterprise | 254 | y | - | - | y | - | - | - | y | thin |
| bare-metal-datacenter-zero-hero | `bare-metal-datacenter-zero-hero-m10-real-datacenter-operations` | enterprise | 29 | - | - | - | y | - | - | - | y | thin |
| bare-metal-maas-engineering | `baremetal-bios-uefi-fundamentals` | beginner | 394 | y | - | - | - | - | - | - | y | thin |
| bare-metal-maas-engineering | `baremetal-pxe-ipxe-boot` | intermediate | 401 | y | - | - | - | - | y | - | y | thin |
| bare-metal-maas-engineering | `baremetal-maas-architecture` | advanced | 349 | y | y | - | - | - | - | - | y | thin |
| bare-metal-maas-engineering | `baremetal-ipmi-bmc-management` | expert | 362 | y | - | - | - | - | - | - | y | thin |
| bare-metal-maas-engineering | `baremetal-production-operations` | enterprise | 352 | y | - | - | - | - | - | y | y | thin |
| baremetal-maas-zero-hero | `baremetal-maas-zero-hero-m01-pxe-boot-and-dhcp-tftp-chain` | beginner | 89 | y | - | - | y | - | - | - | y | thin |
| baremetal-maas-zero-hero | `baremetal-maas-zero-hero-m02-maas-regions-racks-and-fabrics` | beginner | 44 | - | - | - | y | - | - | - | y | thin |
| baremetal-maas-zero-hero | `baremetal-maas-zero-hero-m03-commissioning-and-hardware-testing` | intermediate | 33 | - | - | - | y | - | - | - | y | thin |
| baremetal-maas-zero-hero | `baremetal-maas-zero-hero-m04-ipmi-bmc-power-management` | intermediate | 193 | y | - | - | y | - | - | - | y | thin |
| baremetal-maas-zero-hero | `baremetal-maas-zero-hero-m05-vlans-subnets-and-static-routes` | advanced | 44 | - | - | - | y | - | - | - | y | thin |
| baremetal-maas-zero-hero | `baremetal-maas-zero-hero-m06-image-customization-and-cloud-init` | advanced | 243 | y | - | - | y | - | - | - | y | thin |
| baremetal-maas-zero-hero | `baremetal-maas-zero-hero-m07-gpu-nodes-and-thermal-management` | expert | 34 | - | - | - | y | - | - | - | y | thin |
| baremetal-maas-zero-hero | `baremetal-maas-zero-hero-m08-juju---ansible-handoff-after-deploy` | expert | 45 | - | - | - | y | - | - | - | y | thin |
| baremetal-maas-zero-hero | `baremetal-maas-zero-hero-m09-storage-fabrics-and-raid-controllers` | enterprise | 259 | y | - | - | y | - | - | - | y | thin |
| baremetal-maas-zero-hero | `baremetal-maas-zero-hero-m10-production-bare-metal-fleet-ops` | enterprise | 33 | - | - | - | y | - | - | - | y | thin |
| guides-bare-metal | `baremetal-ipmi-maas-zero-to-hero` | beginner | 339 | y | - | - | - | - | - | - | y | thin |
| guides-bare-metal | `pxe-boot-ipxe-zero-to-hero` | beginner | 275 | y | - | - | - | - | y | - | y | thin |
| maas-provisioning-zero-hero | `maas-provisioning-zero-hero-m01-maas-architecture-and-components` | beginner | 205 | y | - | - | y | - | - | - | y | thin |
| maas-provisioning-zero-hero | `maas-provisioning-zero-hero-m02-installation-and-networking` | beginner | 142 | - | - | - | y | - | - | - | y | thin |
| maas-provisioning-zero-hero | `maas-provisioning-zero-hero-m03-pxe-integration-and-fabrics` | intermediate | 175 | y | - | - | y | - | - | - | y | thin |
| maas-provisioning-zero-hero | `maas-provisioning-zero-hero-m04-commissioning-and-testing` | intermediate | 176 | y | - | - | y | - | - | - | y | thin |
| maas-provisioning-zero-hero | `maas-provisioning-zero-hero-m05-deployment-and-curtin` | advanced | 259 | y | - | - | y | - | - | - | y | thin |
| maas-provisioning-zero-hero | `maas-provisioning-zero-hero-m06-maas-api-and-automation` | advanced | 205 | y | - | - | y | - | - | - | y | thin |
| maas-provisioning-zero-hero | `maas-provisioning-zero-hero-m07-vlans-subnets-and-dns` | expert | 152 | - | - | - | y | - | - | - | y | thin |
| maas-provisioning-zero-hero | `maas-provisioning-zero-hero-m08-gpu-and-custom-images` | expert | 237 | y | - | - | y | - | - | - | y | thin |
| maas-provisioning-zero-hero | `maas-provisioning-zero-hero-m09-troubleshooting-pxe-failures` | enterprise | 203 | y | - | - | y | - | - | - | y | thin |
| maas-provisioning-zero-hero | `maas-provisioning-zero-hero-m10-enterprise-fleet-deployments` | enterprise | 259 | y | - | - | y | - | - | - | y | thin |
| guides-networking | `vyos-routing-zero-to-hero` | beginner | 265 | y | - | - | - | - | - | - | y | thin |
| networking-vyos-zero-hero | `networking-vyos-zero-hero-m01-osi-model-and-packet-flow` | beginner | 32 | - | - | - | y | - | - | - | y | thin |
| networking-vyos-zero-hero | `networking-vyos-zero-hero-m02-ip-addressing-and-subnetting` | beginner | 31 | - | - | - | y | - | - | - | y | thin |
| networking-vyos-zero-hero | `networking-vyos-zero-hero-m03-routing-static-routes-and-ospf-basics` | intermediate | 43 | - | - | - | y | - | - | - | y | thin |
| networking-vyos-zero-hero | `networking-vyos-zero-hero-m04-nat-pat-and-firewall-zones` | intermediate | 41 | - | - | - | y | - | - | - | y | thin |
| networking-vyos-zero-hero | `networking-vyos-zero-hero-m05-vyos-cli-and-configuration-management` | advanced | 32 | - | - | - | y | - | - | - | y | thin |
| networking-vyos-zero-hero | `networking-vyos-zero-hero-m06-vpn-site-to-site-with-ipsec` | advanced | 31 | - | - | - | y | - | - | - | y | thin |
| networking-vyos-zero-hero | `networking-vyos-zero-hero-m07-bgp-fundamentals-for-multi-homing` | expert | 31 | - | - | - | y | - | - | - | y | thin |
| networking-vyos-zero-hero | `networking-vyos-zero-hero-m08-qos-shaping-and-bufferbloat` | expert | 39 | - | - | - | y | - | - | - | y | thin |
| networking-vyos-zero-hero | `networking-vyos-zero-hero-m09-network-troubleshooting-toolkit` | enterprise | 273 | y | - | - | y | - | - | - | y | thin |
| networking-vyos-zero-hero | `networking-vyos-zero-hero-m10-enterprise-wan-design-patterns` | enterprise | 31 | - | - | - | y | - | - | - | y | thin |
| tcpip-networking-zero-hero | `tcpip-networking-zero-hero-m01-osi-and-tcp-ip-models` | beginner | 38 | - | - | - | y | - | - | - | y | thin |
| tcpip-networking-zero-hero | `tcpip-networking-zero-hero-m02-ip-addressing-and-subnetting` | beginner | 30 | - | - | - | y | - | - | - | y | thin |
| tcpip-networking-zero-hero | `tcpip-networking-zero-hero-m03-routing-and-switching` | intermediate | 29 | - | - | - | y | - | - | - | y | thin |
| tcpip-networking-zero-hero | `tcpip-networking-zero-hero-m04-dns-and-dhcp` | intermediate | 272 | y | - | - | y | - | - | - | y | thin |
| tcpip-networking-zero-hero | `tcpip-networking-zero-hero-m05-load-balancers-and-proxies` | advanced | 30 | - | - | - | y | - | - | - | y | thin |
| tcpip-networking-zero-hero | `tcpip-networking-zero-hero-m06-firewalls-and-acls` | advanced | 316 | y | - | - | y | - | - | - | y | thin |
| tcpip-networking-zero-hero | `tcpip-networking-zero-hero-m07-wireless-fundamentals` | expert | 28 | - | - | - | y | - | - | - | y | thin |
| tcpip-networking-zero-hero | `tcpip-networking-zero-hero-m08-network-troubleshooting` | expert | 270 | y | - | - | y | - | - | - | y | thin |
| tcpip-networking-zero-hero | `tcpip-networking-zero-hero-m09-performance-and-qos` | enterprise | 361 | y | - | - | y | - | - | - | y | thin |
| tcpip-networking-zero-hero | `tcpip-networking-zero-hero-m10-enterprise-wan-design` | enterprise | 29 | - | - | - | y | - | - | - | y | thin |
| vyos-enterprise-networking | `vyos-installation-fundamentals` | beginner | 385 | y | - | - | - | y | - | - | y | thin |
| vyos-enterprise-networking | `vyos-routing-firewall` | intermediate | 346 | y | - | - | - | y | y | - | y | thin |
| vyos-enterprise-networking | `vyos-bgp-ospf` | advanced | 372 | y | - | - | - | y | y | - | y | thin |
| vyos-enterprise-networking | `vyos-isp-scenarios` | expert | 385 | y | - | - | - | y | - | - | y | thin |
| cisco-networking-zero-hero | `cisco-networking-zero-hero-m01-ios-cli-and-device-roles` | beginner | 31 | - | - | - | y | - | - | - | y | thin |
| cisco-networking-zero-hero | `cisco-networking-zero-hero-m02-switching-and-vlans` | beginner | 29 | - | - | - | y | - | - | - | y | thin |
| cisco-networking-zero-hero | `cisco-networking-zero-hero-m03-routing-protocols-overview` | intermediate | 29 | - | - | - | y | - | - | - | y | thin |
| cisco-networking-zero-hero | `cisco-networking-zero-hero-m04-ospf-and-eigrp` | intermediate | 29 | - | - | - | y | - | - | - | y | thin |
| cisco-networking-zero-hero | `cisco-networking-zero-hero-m05-bgp-for-enterprise-wan` | advanced | 30 | - | - | - | y | - | - | - | y | thin |
| cisco-networking-zero-hero | `cisco-networking-zero-hero-m06-acls-and-security-zones` | advanced | 318 | y | - | - | y | - | - | - | y | thin |
| cisco-networking-zero-hero | `cisco-networking-zero-hero-m07-nat-and-load-balancing` | expert | 30 | - | - | - | y | - | - | - | y | thin |
| cisco-networking-zero-hero | `cisco-networking-zero-hero-m08-qos-and-voip` | expert | 29 | - | - | - | y | - | - | - | y | thin |
| cisco-networking-zero-hero | `cisco-networking-zero-hero-m09-automation-with-netmiko` | enterprise | 29 | - | - | - | y | - | - | - | y | thin |
| cisco-networking-zero-hero | `cisco-networking-zero-hero-m10-enterprise-campus-design` | enterprise | 29 | - | - | - | y | - | - | - | y | thin |
| vyos-networking-zero-hero | `vyos-networking-zero-hero-m01-installation-and-initial-config` | beginner | 37 | - | - | - | y | - | - | - | y | thin |
| vyos-networking-zero-hero | `vyos-networking-zero-hero-m02-interfaces-zones-and-firewall` | beginner | 39 | - | - | - | y | - | - | - | y | thin |
| vyos-networking-zero-hero | `vyos-networking-zero-hero-m03-static-and-dynamic-routing` | intermediate | 76 | y | - | - | y | - | - | - | y | thin |
| vyos-networking-zero-hero | `vyos-networking-zero-hero-m04-ospf-and-bgp-fundamentals` | intermediate | 43 | - | - | - | y | - | - | - | y | thin |
| vyos-networking-zero-hero | `vyos-networking-zero-hero-m05-nat-pat-and-load-balancing` | advanced | 41 | - | - | - | y | - | - | - | y | thin |
| vyos-networking-zero-hero | `vyos-networking-zero-hero-m06-ipsec-and-wireguard-vpn` | advanced | 179 | y | - | - | y | - | - | - | y | thin |
| vyos-networking-zero-hero | `vyos-networking-zero-hero-m07-qos-and-traffic-shaping` | expert | 31 | - | - | - | y | - | - | - | y | thin |
| vyos-networking-zero-hero | `vyos-networking-zero-hero-m08-high-availability-and-vrrp` | expert | 31 | - | - | - | y | - | - | - | y | thin |
| vyos-networking-zero-hero | `vyos-networking-zero-hero-m09-isp-and-wan-design` | enterprise | 31 | - | - | - | y | - | - | - | y | thin |
| vyos-networking-zero-hero | `vyos-networking-zero-hero-m10-enterprise-troubleshooting` | enterprise | 59 | - | - | - | y | - | y | - | y | thin |
| nmap-zero-hero | `nmap-zero-hero-m01-host-discovery-and-port-scanning` | beginner | 32 | - | - | - | y | - | - | - | y | thin |
| nmap-zero-hero | `nmap-zero-hero-m02-service-and-version-detection` | beginner | 146 | - | - | - | y | - | - | - | y | thin |
| nmap-zero-hero | `nmap-zero-hero-m03-os-fingerprinting` | intermediate | 29 | - | - | - | y | - | - | - | y | thin |
| nmap-zero-hero | `nmap-zero-hero-m04-nse-scripts-and-automation` | intermediate | 186 | y | - | - | y | - | - | - | y | thin |
| nmap-zero-hero | `nmap-zero-hero-m05-firewall-and-ids-evasion-basics` | advanced | 32 | - | - | - | y | - | - | - | y | thin |
| nmap-zero-hero | `nmap-zero-hero-m06-scan-timing-and-performance` | advanced | 363 | y | - | - | y | - | - | - | y | thin |
| nmap-zero-hero | `nmap-zero-hero-m07-output-formats-and-reporting` | expert | 31 | - | - | - | y | - | - | - | y | thin |
| nmap-zero-hero | `nmap-zero-hero-m08-network-inventory-workflows` | expert | 144 | - | - | - | y | - | - | - | y | thin |
| nmap-zero-hero | `nmap-zero-hero-m09-security-assessment-patterns` | enterprise | 30 | - | - | - | y | - | - | - | y | thin |
| nmap-zero-hero | `nmap-zero-hero-m10-enterprise-scanning-governance` | enterprise | 30 | - | - | - | y | - | - | - | y | thin |
| wireshark-zero-hero | `wireshark-zero-hero-m01-capture-filters-and-interfaces` | beginner | 31 | - | - | - | y | - | - | - | y | thin |
| wireshark-zero-hero | `wireshark-zero-hero-m02-display-filters-and-coloring` | beginner | 31 | - | - | - | y | - | - | - | y | thin |
| wireshark-zero-hero | `wireshark-zero-hero-m03-tcp-udp-session-analysis` | intermediate | 37 | - | - | - | y | - | - | - | y | thin |
| wireshark-zero-hero | `wireshark-zero-hero-m04-dns-http-and-tls-inspection` | intermediate | 157 | - | - | - | y | - | - | - | y | thin |
| wireshark-zero-hero | `wireshark-zero-hero-m05-voip-and-application-protocols` | advanced | 31 | - | - | - | y | - | - | - | y | thin |
| wireshark-zero-hero | `wireshark-zero-hero-m06-latency-and-retransmission-analysis` | advanced | 31 | - | - | - | y | - | - | - | y | thin |
| wireshark-zero-hero | `wireshark-zero-hero-m07-malware-and-anomaly-hunting` | expert | 31 | - | - | - | y | - | - | - | y | thin |
| wireshark-zero-hero | `wireshark-zero-hero-m08-capture-file-management` | expert | 30 | - | - | - | y | - | - | - | y | thin |
| wireshark-zero-hero | `wireshark-zero-hero-m09-troubleshooting-production-incidents` | enterprise | 30 | - | - | - | y | - | - | - | y | thin |
| wireshark-zero-hero | `wireshark-zero-hero-m10-enterprise-packet-capture-design` | enterprise | 31 | - | - | - | y | - | - | - | y | thin |
| aws-cloud-zero-hero | `aws-cloud-zero-hero-m01-iam-accounts-and-organizations` | beginner | 204 | y | - | - | y | - | - | - | y | thin |
| aws-cloud-zero-hero | `aws-cloud-zero-hero-m02-vpc-design-and-security-groups` | beginner | 301 | y | - | - | y | - | - | - | y | thin |
| aws-cloud-zero-hero | `aws-cloud-zero-hero-m03-ec2-amis-and-launch-templates` | intermediate | 9 | - | - | - | y | - | - | - | y | thin |
| aws-cloud-zero-hero | `aws-cloud-zero-hero-m04-s3-iam-policies-and-encryption` | intermediate | 48 | - | - | - | y | - | - | - | y | thin |
| aws-cloud-zero-hero | `aws-cloud-zero-hero-m05-rds-backups-and-multi-az` | advanced | 305 | y | - | - | y | - | - | - | y | thin |
| aws-cloud-zero-hero | `aws-cloud-zero-hero-m06-elb-auto-scaling-and-health-checks` | advanced | 10 | - | - | - | y | - | - | - | y | thin |
| aws-cloud-zero-hero | `aws-cloud-zero-hero-m07-cloudwatch-metrics-and-alarms` | expert | 0 | - | - | - | y | - | - | - | y | thin |
| aws-cloud-zero-hero | `aws-cloud-zero-hero-m08-lambda-and-event-driven-patterns` | expert | 0 | - | - | - | y | - | - | - | y | thin |
| aws-cloud-zero-hero | `aws-cloud-zero-hero-m09-eks-and-container-workloads` | enterprise | 228 | y | - | - | y | - | - | - | y | thin |
| aws-cloud-zero-hero | `aws-cloud-zero-hero-m10-well-architected-review-and-cost-ops` | enterprise | 0 | - | - | - | y | - | - | - | y | thin |
| azure-cloud-zero-hero | `azure-cloud-zero-hero-m01-subscriptions-rbac-and-policies` | beginner | 8 | - | - | - | y | - | - | - | y | thin |
| azure-cloud-zero-hero | `azure-cloud-zero-hero-m02-virtual-networks-and-nsgs` | beginner | 114 | - | - | - | y | - | - | - | y | thin |
| azure-cloud-zero-hero | `azure-cloud-zero-hero-m03-vms-disks-and-availability-sets` | intermediate | 9 | - | - | - | y | - | - | - | y | thin |
| azure-cloud-zero-hero | `azure-cloud-zero-hero-m04-storage-accounts-and-blob-lifecycle` | intermediate | 116 | - | - | - | y | - | - | - | y | thin |
| azure-cloud-zero-hero | `azure-cloud-zero-hero-m05-azure-sql-and-backup-policies` | advanced | 301 | y | - | - | y | - | - | - | y | thin |
| azure-cloud-zero-hero | `azure-cloud-zero-hero-m06-load-balancer-and-application-gateway` | advanced | 0 | - | - | - | y | - | - | - | y | thin |
| azure-cloud-zero-hero | `azure-cloud-zero-hero-m07-monitor-alerts-and-log-analytics` | expert | 9 | - | - | - | y | - | - | - | y | thin |
| azure-cloud-zero-hero | `azure-cloud-zero-hero-m08-functions-and-event-grid` | expert | 0 | - | - | - | y | - | - | - | y | thin |
| azure-cloud-zero-hero | `azure-cloud-zero-hero-m09-aks-cluster-operations` | enterprise | 0 | - | - | - | y | - | - | - | y | thin |
| azure-cloud-zero-hero | `azure-cloud-zero-hero-m10-landing-zones-and-governance` | enterprise | 0 | - | - | - | y | - | - | - | y | thin |
| gcp-cloud-zero-hero | `gcp-cloud-zero-hero-m01-projects-iam-and-org-policies` | beginner | 9 | - | - | - | y | - | - | - | y | thin |
| gcp-cloud-zero-hero | `gcp-cloud-zero-hero-m02-vpc-subnets-and-firewall-rules` | beginner | 9 | - | - | - | y | - | - | - | y | thin |
| gcp-cloud-zero-hero | `gcp-cloud-zero-hero-m03-compute-engine-and-instance-groups` | intermediate | 118 | - | - | - | y | - | - | - | y | thin |
| gcp-cloud-zero-hero | `gcp-cloud-zero-hero-m04-cloud-storage-and-iam-conditions` | intermediate | 224 | y | - | - | y | - | - | - | y | thin |
| gcp-cloud-zero-hero | `gcp-cloud-zero-hero-m05-cloud-sql-ha-and-pitr` | advanced | 0 | - | - | - | y | - | - | - | y | thin |
| gcp-cloud-zero-hero | `gcp-cloud-zero-hero-m06-load-balancing-and-cloud-cdn` | advanced | 0 | - | - | - | y | - | - | - | y | thin |
| gcp-cloud-zero-hero | `gcp-cloud-zero-hero-m07-cloud-monitoring-and-slos` | expert | 0 | - | - | - | y | - | - | - | y | thin |
| gcp-cloud-zero-hero | `gcp-cloud-zero-hero-m08-cloud-functions-and-pub-sub` | expert | 8 | - | - | - | y | - | - | - | y | thin |
| gcp-cloud-zero-hero | `gcp-cloud-zero-hero-m09-gke-cluster-administration` | enterprise | 0 | - | - | - | y | - | - | - | y | thin |
| gcp-cloud-zero-hero | `gcp-cloud-zero-hero-m10-finops-and-reliability-engineering` | enterprise | 0 | - | - | - | y | - | - | - | y | thin |
| terraform-iac-zero-hero | `terraform-iac-zero-hero-m01-hcl-syntax-and-state-basics` | beginner | 245 | y | - | - | y | - | - | - | y | thin |
| terraform-iac-zero-hero | `terraform-iac-zero-hero-m02-providers-resources-and-data-sources` | beginner | 41 | - | - | - | y | - | - | - | y | thin |
| terraform-iac-zero-hero | `terraform-iac-zero-hero-m03-variables-outputs-and-locals` | intermediate | 39 | - | - | - | y | - | - | - | y | thin |
| terraform-iac-zero-hero | `terraform-iac-zero-hero-m04-modules-and-composition` | intermediate | 184 | y | - | - | y | - | - | - | y | thin |
| terraform-iac-zero-hero | `terraform-iac-zero-hero-m05-remote-state-and-locking` | advanced | 235 | y | - | - | y | - | - | - | y | thin |
| terraform-iac-zero-hero | `terraform-iac-zero-hero-m06-workspaces-and-environments` | advanced | 30 | - | - | - | y | - | - | - | y | thin |
| terraform-iac-zero-hero | `terraform-iac-zero-hero-m07-plan-apply-workflows-in-ci` | expert | 320 | y | - | - | y | - | - | - | y | thin |
| terraform-iac-zero-hero | `terraform-iac-zero-hero-m08-drift-detection-and-import` | expert | 31 | - | - | - | y | - | - | - | y | thin |
| terraform-iac-zero-hero | `terraform-iac-zero-hero-m09-policy-as-code-with-sentinel-opa` | enterprise | 41 | - | - | - | y | - | - | - | y | thin |
| terraform-iac-zero-hero | `terraform-iac-zero-hero-m10-enterprise-module-registry-patterns` | enterprise | 317 | y | - | - | y | - | - | - | y | thin |
