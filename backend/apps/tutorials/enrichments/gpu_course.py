"""GPU: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "gpu-nvidia-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-gpu-architecture-overview": Entry(
        explain="""A CPU spends most of its silicon on making one thread fast: branch prediction, large caches, out-of-order execution. A GPU spends it on running the same operation across very many threads. NVIDIA groups those threads into Streaming Multiprocessors (SMs); each SM has its own cores, Tensor Cores for matrix multiply-accumulate, registers and a little shared memory. Above the SMs sit a shared L2 cache and the on-board memory (VRAM).

That layout explains almost every performance question. Data must travel from disk to host memory, across PCIe into VRAM, and from VRAM into the SMs. Each hop is slower than the one after it, so a GPU is often idle because it is waiting for data, not because the arithmetic is slow. Knowing which hop is the bottleneck tells you what to buy or change.""",
        diagram="""disk / object store
      |  storage and network bandwidth
host RAM  <->  CPU
      |  PCIe
GPU memory (VRAM)  <== NVLink ==>  VRAM of a neighbouring GPU
      |  memory bandwidth
L2 cache -> SM shared memory -> registers -> cores / Tensor Cores""",
        example="""**Will a model fit?** Weights take `parameters x bytes per parameter`. A 7 billion parameter model is about 14 GB in FP16 or BF16 (2 bytes) and about 28 GB in FP32 (4 bytes). Inference also needs room for the KV cache and working buffers, so a 16 GB card is very tight for that model in FP16 while a 24 GB card leaves headroom. Training needs far more, because gradients and optimizer state are kept as well.

**Is it compute-bound or memory-bound?** Generating one token at a time reads the whole model for each token and does little arithmetic per byte read, so it is usually limited by memory bandwidth. Large training batches do much more arithmetic per byte and are usually limited by compute.""",
        commands="""# which GPUs are present
nvidia-smi -L
# model, total memory and PCIe link of each GPU
nvidia-smi --query-gpu=index,name,memory.total,pcie.link.gen.current,pcie.link.width.current --format=csv
# how GPUs, CPUs and network cards are connected: NV# means NVLink, PIX/PXB a PCIe switch, SYS crosses the CPU sockets
nvidia-smi topo -m""",
        machine="nvidia-gpu-node-architecture",
        run=("nvidia-smi -L", "nvidia-smi topo -m"),
        failures=(
            ("Fewer GPUs listed than are installed", "lspci shows the device but nvidia-smi does not; dmesg for Xid or PCIe errors", "Check the driver loaded, then reseat or power-check the missing card"),
            ("Link runs at a lower PCIe width or generation than expected", "Query pcie.link.width.current while the GPU is under load (links drop speed at idle)", "Check slot, riser and BIOS settings"),
            ("Multi-GPU job is much slower than expected", "nvidia-smi topo -m shows SYS between the GPUs in use", "Pick GPUs joined by NVLink or the same PCIe switch, and pin processes to the nearest CPU"),
        ),
        real="Capacity reviews start with these two numbers: does the model plus its working memory fit, and is the job limited by memory bandwidth or compute. Buying for peak FLOPS when the workload is memory-bound is a common and expensive mistake.",
        quiz=(
            ("Roughly how much memory do the FP16 weights of a 7 billion parameter model need?", "About 14 GB", ("About 7 GB", "About 28 GB", "About 56 GB"), "FP16 uses 2 bytes per parameter."),
            ("Why is a PCIe link sometimes reported at a low speed on a healthy idle server?", "The link drops speed to save power and rises under load", ("The GPU is broken", "The driver is missing", "NVLink replaces PCIe when idle"), "Always read the link state while the GPU is busy."),
            ("In nvidia-smi topo -m, what does SYS between two GPUs mean?", "Traffic crosses PCIe and the link between CPU sockets", ("They share an NVLink", "They are the same physical GPU", "The system has disabled them"), "SYS is the longest path in the matrix."),
        ),
    ),
    _P + "02-nvidia-drivers-and-cuda-toolkit": Entry(
        explain="""Three separate layers are easy to confuse. The **driver** is a kernel module plus user-space libraries (`libcuda`), installed on the host. The **CUDA toolkit** is the compiler (`nvcc`), headers and libraries used to build programs. A **framework** such as PyTorch usually ships the CUDA runtime libraries it was built with, so it needs a compatible driver but not a toolkit on the host.

The "CUDA Version" printed by `nvidia-smi` is the newest CUDA the installed driver supports. It does not mean any toolkit is installed. `nvcc --version` reports the toolkit, if there is one. A kernel upgrade without a rebuilt module (DKMS handles that on many distributions) leaves the driver unable to load.""",
        diagram="""application (PyTorch, your CUDA program)
  CUDA runtime and libraries      <- from the toolkit or bundled with the framework
  libcuda (driver user space)     <- installed with the driver
  nvidia kernel modules           <- must match the running kernel and libcuda
  GPU firmware and hardware""",
        example="""A server works until a security update installs a new kernel and reboots. `nvidia-smi` now says it cannot communicate with the NVIDIA driver. Nothing is wrong with the GPU: `dkms status` shows the module was not built for the new kernel, usually because the matching kernel headers were not installed. Install the headers, let DKMS rebuild, load the module and confirm with `nvidia-smi`. To stop it happening again, hold the driver and kernel packages and upgrade them together in a tested window.""",
        commands="""cat /proc/driver/nvidia/version   # version of the loaded kernel module
dkms status                       # module built for which kernels
uname -r                          # running kernel
modinfo nvidia | head             # module found for this kernel
nvcc --version                    # toolkit version, if a toolkit is installed""",
        machine="nvidia-driver-qualification",
        run=("nvidia-smi", "dkms status"),
        failures=(
            ("NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver", "lsmod for nvidia; dkms status against uname -r", "Install matching kernel headers and rebuild the module; check Secure Boot has not blocked an unsigned module"),
            ("Failed to initialize NVML: Driver/library version mismatch", "Compare /proc/driver/nvidia/version with the installed package version", "Reboot, or unload and reload the modules, after a driver upgrade"),
            ("CUDA initialisation fails in one application only", "Check the CUDA version the application was built with against the driver's supported version", "Upgrade the driver or use a build for an older CUDA"),
        ),
        real="Fleets keep a tested matrix of kernel, driver, firmware and framework versions. Changes move as a set through a canary group, with the previous set ready for rollback.",
        quiz=(
            ("What does the CUDA Version in the nvidia-smi header tell you?", "The newest CUDA version this driver supports", ("The installed toolkit version", "The version PyTorch was built with", "The firmware version"), "Use nvcc --version for an installed toolkit."),
            ("nvidia-smi stops working right after a kernel update. What is the usual cause?", "The kernel module was not built for the new kernel", ("The GPU wore out", "CUDA expired", "PCIe was renumbered"), "dkms status against uname -r shows it."),
            ("Does a PyTorch wheel with bundled CUDA libraries need a CUDA toolkit on the host?", "No, it needs a compatible driver", ("Yes, always", "Only for inference", "Only on Kubernetes"), "The runtime libraries come with the wheel; libcuda comes with the driver."),
        ),
    ),
    _P + "03-nvidia-smi-and-monitoring": Entry(
        explain="""`nvidia-smi` reads the driver's management library (NVML). Its "GPU-Util" figure is the share of time in which at least one kernel was running; it is not how much of the chip was used. A tiny kernel running constantly shows 100 percent. Judge real efficiency with throughput of the workload, power draw relative to the limit, and DCGM's profiling metrics.

For a fleet you do not log in and run commands. DCGM collects health and performance data, dcgm-exporter publishes it for Prometheus, and alerts fire on the things that need a person: ECC errors, Xid events, thermal or power throttling, and a GPU that disappears.

Choose the reading that answers the question. Memory used shows what is allocated, not what is needed, because frameworks keep a cache. Power and clocks show whether the card is being held back. `nvidia-smi` is a point sample taken by hand, so a short stall between samples is invisible; keep a time series when you are chasing an intermittent problem. Persistence mode (today through the persistence daemon) keeps the driver initialised between jobs, which avoids slow first queries on an idle server.""",
        diagram="""GPU -> NVML / DCGM -> dcgm-exporter (HTTP metrics) -> Prometheus -> alert rules -> on call
                                                            \\-> Grafana dashboards""",
        example="""A training job shows 100 percent utilisation but runs at half the expected speed. Power draw sits well below the limit and the SM clock is low. `nvidia-smi -q -d PERFORMANCE` lists an active thermal slowdown. The job was never short of work; the card was protecting itself. The fix is in the airflow, not the code.""",
        commands="""# one line per GPU every 5 seconds, easy to log and compare
nvidia-smi --query-gpu=timestamp,index,utilization.gpu,memory.used,temperature.gpu,power.draw,clocks.sm --format=csv -l 5
# rolling per-GPU view of power, temperature, utilisation and clocks
nvidia-smi dmon
# why clocks are reduced, if they are
nvidia-smi -q -d PERFORMANCE
# processes holding GPU memory
nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv""",
        machine="nvidia-gpu-node-architecture",
        run=("nvidia-smi --query-gpu=index,name,memory.total --format=csv",),
        failures=(
            ("Memory in use but no process listed", "fuser -v /dev/nvidia* for processes, including ones in containers", "Stop the owning process; reset the GPU only if it is idle and nothing owns it"),
            ("100 percent utilisation with poor throughput", "Power draw against limit, clock speed, throttle reasons", "Fix cooling or power, or profile the data loader and kernel sizes"),
            ("Exporter target is up but GPU metrics are empty", "Exporter logs; whether the container can see the GPUs", "Run the exporter with GPU access and a driver it supports"),
        ),
        real="Dashboards show utilisation, memory, temperature and power per GPU and per job. Alerts are kept few: a missing GPU, uncorrectable ECC errors, critical Xid codes and sustained throttling. The exporter is installed by the GPU Operator or Ansible, rules live in Git, and on Kubernetes the pod labels on each metric let a team see its own jobs. Capacity planning reads the same history months later.",
        quiz=(
            ("What does GPU-Util in nvidia-smi measure?", "The share of time at least one kernel was executing", ("The percentage of cores busy", "Memory bandwidth used", "Power used"), "A small kernel can report 100 percent."),
            ("Which tool gives continuous fleet metrics for Prometheus?", "dcgm-exporter", ("nvcc", "lspci", "dkms"), "It publishes DCGM fields over HTTP."),
            ("High utilisation, low clocks, low power. What do you check next?", "Throttle reasons", ("Disk space", "The CUDA compiler", "DNS"), "nvidia-smi -q -d PERFORMANCE lists active reasons."),
        ),
    ),
    _P + "04-container-gpu-passthrough": Entry(
        explain="""A container shares the host kernel, so it cannot carry its own GPU kernel driver. The host has the driver; the NVIDIA Container Toolkit hooks into the runtime and adds the device files (`/dev/nvidia*`) and the matching driver libraries into the container when it starts. The image brings the CUDA runtime and your program.

Modern setups describe devices with the Container Device Interface (CDI): a generated file lists what to mount for each GPU, and the runtime applies it. Either way, the image must not ship its own copy of the driver libraries.

On Kubernetes the runtime is usually containerd, configured with `nvidia-ctk runtime configure --runtime=containerd`, and the device plugin decides which GPU a container receives. Two settings in the image matter: `NVIDIA_VISIBLE_DEVICES` selects devices and `NVIDIA_DRIVER_CAPABILITIES` selects which libraries are injected, so video encoding can be missing while compute works. Device access is a privilege: do not run GPU containers as privileged just to make a GPU appear, because that exposes every device on the host.""",
        diagram="""image: your app + CUDA runtime
runtime (containerd / Docker) + NVIDIA Container Toolkit
   adds /dev/nvidia*, libcuda and nvidia-smi from the host
host: NVIDIA driver -> GPU""",
        example="""`docker run --rm --gpus all ubuntu nvidia-smi` is the smallest end-to-end test: a plain Ubuntu image has no NVIDIA software, so if `nvidia-smi` runs, the toolkit injected it correctly. If Docker answers `could not select device driver "" with capabilities: [[gpu]]`, the toolkit is not installed or the runtime was not configured and restarted.""",
        commands="""sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
docker run --rm --gpus all ubuntu nvidia-smi
# one particular GPU only
docker run --rm --gpus '"device=0"' ubuntu nvidia-smi -L
# generate and inspect a CDI specification
sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml
nvidia-ctk cdi list""",
        machine="ai-infra-gpu-containers",
        run=("nvidia-ctk runtime configure --runtime=containerd", "systemctl restart containerd", "systemctl status containerd"),
        failures=(
            ("could not select device driver with capabilities gpu", "Is the toolkit installed and Docker's config updated?", "Run nvidia-ctk runtime configure and restart Docker"),
            ("nvidia-smi not found inside the container", "Was the container started with --gpus or a CDI device?", "Request the GPU; do not copy driver files into the image"),
            ("Works on one host, fails on another", "Compare host driver version with the image's CUDA version", "Upgrade the older driver or use a matching image"),
        ),
        real="Images stay portable because they contain no driver. The platform team owns the host driver and toolkit; application teams choose a CUDA base image that the fleet's driver supports. CI builds and scans those images, an internal registry serves them, and Ansible or the GPU Operator keeps the toolkit version identical on every node. The plain nvidia-smi container is a useful post-provisioning test before a node joins the cluster.",
        quiz=(
            ("Where does the GPU kernel driver live when containers use a GPU?", "On the host", ("Inside every image", "In the registry", "In a sidecar"), "Containers share the host kernel."),
            ("Which component injects GPU devices and libraries at container start?", "NVIDIA Container Toolkit", ("kube-proxy", "nvcc", "BuildKit"), "It configures the runtime or generates CDI specs."),
            ("Why test with a plain Ubuntu image?", "It has no NVIDIA software, so anything present was injected", ("It is faster to compute", "It includes CUDA", "It bypasses the driver"), "It isolates the toolkit's part of the path."),
        ),
    ),
    _P + "05-kubernetes-gpu-scheduling": Entry(
        explain="""Kubernetes knows nothing about GPUs by itself. A device plugin on each GPU node tells the kubelet how many devices it has, and the node then advertises an extended resource, `nvidia.com/gpu`. The scheduler only counts: it places a pod where enough of that resource is free, and the kubelet asks the plugin which device to hand over.

GPUs are requested in `limits`, as whole numbers, and are not shared between pods unless you configure time-slicing, MPS or MIG. The GPU Operator installs and manages the driver, container toolkit, device plugin, feature discovery labels and monitoring as one unit.

The plain scheduler has no view of GPU models or links. Use the labels from GPU feature discovery, such as `nvidia.com/gpu.product`, with node selectors or affinity to pick hardware. A job with many pods also needs all-or-nothing admission (Kueue or a batch scheduler), or two large jobs can each hold half of what they need. Within a node, the kubelet's Topology Manager can align CPUs and devices on one NUMA node.""",
        diagram="""GPU node: driver -> container toolkit -> device plugin -> kubelet
                                                          | node status: nvidia.com/gpu: 8
scheduler: pod asks limits nvidia.com/gpu: 1 -> picks a node with a free one -> kubelet starts it""",
        example="""A pod stays `Pending` with the event `Insufficient nvidia.com/gpu` although monitoring shows idle GPUs. Idle is not the same as unallocated: another pod has reserved them. `kubectl describe node` shows "Allocated resources", which is what the scheduler counts. Either free an allocation, add capacity, or decide the workload can use a MIG slice or time-sliced GPU.""",
        commands="""kubectl get nodes -o custom-columns='NODE:.metadata.name,GPU:.status.allocatable.nvidia\\.com/gpu'
kubectl describe node <node>          # Allocatable and Allocated resources
kubectl describe pod <pod>            # Events explain why it is Pending
kubectl run smi --rm -it --restart=Never --image=ubuntu --overrides='{"spec":{"containers":[{"name":"smi","image":"ubuntu","command":["nvidia-smi"],"resources":{"limits":{"nvidia.com/gpu":"1"}}}]}}'""",
        machine="nvidia-node-maintenance-window",
        run=("kubectl get nodes", "kubectl describe node gpu-node-07"),
        failures=(
            ("Node shows no nvidia.com/gpu at all", "Device plugin pod status and logs on that node; nvidia-smi on the host", "Fix the driver or runtime first, then restart the plugin"),
            ("Pod Pending: Insufficient nvidia.com/gpu", "Allocated resources on the GPU nodes", "Free or add GPUs; check quotas and idle notebooks holding devices"),
            ("Pod Pending: untolerated taint", "Node taints against the pod's tolerations", "Add the toleration to GPU workloads only"),
        ),
        real="GPU nodes are usually tainted so ordinary pods do not land there, labelled by GPU model so jobs can pick one, and capped per namespace with a ResourceQuota on nvidia.com/gpu. Terraform or Cluster API creates the node pool, Argo CD installs the operator, the identity provider controls who may submit to each namespace, and Prometheus compares allocated GPUs with busy ones so idle notebooks can be followed up.",
        quiz=(
            ("How does a pod request one GPU?", "limits: nvidia.com/gpu: 1", ("requests: cpu: gpu", "nodeSelector: gpu=1", "An annotation on the namespace"), "It is an extended resource set in limits."),
            ("GPUs look idle but a pod is Pending for lack of them. Why?", "They are allocated to other pods even though unused", ("Idle GPUs are powered off", "The scheduler reads utilisation", "Kubernetes allows one GPU pod per cluster"), "Scheduling counts allocations, not usage."),
            ("What makes a node advertise GPUs?", "The device plugin", ("kube-proxy", "The ingress controller", "CoreDNS"), "It registers the devices with the kubelet."),
        ),
    ),
    _P + "06-mig-and-multi-tenant-gpus": Entry(
        explain="""There are three ways to share a GPU, with very different isolation. **MIG** (Multi-Instance GPU), on supported data-centre parts, splits the hardware into instances with their own SMs, cache slices and memory, so one tenant cannot use another's share. **Time-slicing** lets several processes take turns with no memory limit between them. **MPS** runs kernels from several processes concurrently with weaker isolation than MIG.

A MIG profile name such as `1g.10gb` states the compute slice and the memory. The profiles available, and how many fit, depend on the GPU model.

MIG has two levels: a **GPU instance** reserves memory and compute slices, and one or more **compute instances** inside it run work. Each MIG device has its own UUID, which is what you put in `CUDA_VISIBLE_DEVICES`. A process sees only its instance, and MIG instances cannot use NVLink peer-to-peer between each other, so they suit many small independent jobs, not one distributed job. Layouts created by hand do not necessarily survive a reboot, so manage them with the GPU Operator's MIG manager or a startup service.""",
        diagram="""one physical GPU in MIG mode
| instance A        | instance B        | instance C ...    |
| SMs + L2 + memory | SMs + L2 + memory | SMs + L2 + memory |   each appears as its own device""",
        example="""Seven developers each need a few gigabytes for small inference tests. Handing each a full GPU wastes most of it. Time-slicing would let one out-of-memory mistake take down the others. MIG gives each a fixed, isolated slice. The cost is flexibility: a job that later needs the whole GPU requires the instances to be destroyed and MIG reconfigured while nothing is running on it.""",
        commands="""sudo nvidia-smi -i 0 -mig 1        # enable MIG mode (the GPU must be idle; a reset may be needed)
nvidia-smi mig -lgip               # profiles this GPU offers, with how many of each fit
sudo nvidia-smi mig -i 0 -cgi <profile>,<profile> -C   # create GPU instances and their compute instances
nvidia-smi -L                      # each MIG device has its own UUID
sudo nvidia-smi mig -i 0 -dci && sudo nvidia-smi mig -i 0 -dgi   # destroy them again""",
        failures=(
            ("Enabling MIG stays pending", "Processes using the GPU, including monitoring agents", "Stop them, then reset the GPU or reboot"),
            ("Cannot create another instance although memory seems free", "nvidia-smi mig -lgipp for valid placements", "Instances must fit fixed placements; recreate them in a different order or sizes"),
            ("Pods cannot find MIG devices", "Device plugin MIG strategy and the resource names on the node", "Match the pod's resource name to what the node advertises"),
        ),
        real="Platforms keep a few standard layouts, for example some nodes whole for training and some split for development, and change layouts only on drained nodes. The desired layout is a node label or a config file in Git, so a change is reviewed and repeatable. Quotas and chargeback are written per profile, DCGM reports per instance so a tenant sees only its own slice, and hard security boundaries between untrusted customers still call for separate GPUs or virtual machines.",
        quiz=(
            ("Which sharing method isolates memory in hardware?", "MIG", ("Time-slicing", "Running two processes", "nice values"), "Each MIG instance has its own memory and cache slices."),
            ("What is the main risk of time-slicing for separate tenants?", "No memory isolation between them", ("It disables CUDA", "It needs NVLink", "It halves the clock"), "One process can exhaust the memory of all."),
            ("Before changing MIG layout on a node you should", "Drain the workloads using that GPU", ("Increase the power limit", "Delete the driver", "Disable ECC"), "Reconfiguration needs an idle GPU."),
        ),
    ),
    _P + "07-ai-training-workload-basics": Entry(
        explain="""A training step loads a batch, runs a forward pass, computes the loss, runs a backward pass for gradients, and updates the weights with an optimizer. Memory holds weights, activations kept for the backward pass, gradients and optimizer state. Adam keeps two extra values per parameter.

When one GPU is not enough there are several ways to split. Data parallelism copies the model to every GPU and averages gradients. Sharded approaches (ZeRO, FSDP) spread parameters and optimizer state across GPUs. Tensor parallelism splits individual layers; pipeline parallelism splits the stack of layers. All of them add communication, so interconnect speed starts to matter.""",
        example="""A run is out of memory at batch size 64 on one GPU. Options in order of cost: use mixed precision (BF16 where supported); use gradient accumulation (four micro-batches of 16 before one optimizer step gives a similar effective batch with less memory); enable activation checkpointing, which recomputes some activations to save memory at the price of speed; then shard across GPUs.

Before a long run, save and **restore** a checkpoint once. A checkpoint that was never loaded is not yet a recovery plan.""",
        commands="""# feed check: a GPU that keeps dropping to 0 percent is waiting for data
nvidia-smi dmon -s um
# run one process per GPU on a single node
torchrun --standalone --nproc_per_node=8 train.py""",
        failures=(
            ("CUDA out of memory part way through an epoch", "Longest sequences or largest images in the data; other processes on the GPU", "Cap input size, lower batch size or add accumulation"),
            ("Utilisation saws between 100 and 0 percent", "Data loader time per batch", "More loader workers, faster storage, caching or pre-tokenised data"),
            ("Loss becomes NaN", "Learning rate, precision, bad samples", "Lower the rate, use BF16 or loss scaling, find the failing batch"),
            ("Distributed job hangs at start", "All ranks started? NCCL_DEBUG=INFO output; reachable rendezvous address", "Fix the network interface selection or firewall"),
        ),
        real="Teams size a job from a short test run: memory per GPU, seconds per step, then total steps gives a time and cost estimate before the cluster is booked.",
        quiz=(
            ("Gradient accumulation mainly helps with", "Running a large effective batch in less memory", ("Faster disks", "Removing the optimizer", "Avoiding checkpoints"), "Gradients add up over micro-batches before one update."),
            ("What does data parallelism copy to every GPU?", "The model", ("The dataset file system", "Only the optimizer", "Nothing"), "Each GPU processes different data and gradients are averaged."),
            ("Activation checkpointing trades", "Extra compute for less memory", ("Accuracy for speed", "Disk for network", "Memory for precision"), "Activations are recomputed in the backward pass."),
        ),
    ),
    _P + "08-inference-optimization": Entry(
        explain="""Text generation has two phases. **Prefill** processes the whole prompt at once and is compute-heavy. **Decode** produces one token at a time and is usually limited by memory bandwidth. The **KV cache** stores attention keys and values for tokens already seen; it grows with sequence length and the number of concurrent requests.

The main levers are continuous batching (new requests join the running batch as others finish), paged KV-cache management, quantisation (fewer bits per weight), and speculative decoding. Each trades something, so measure time to first token, time per output token and total throughput together.

**Prefix caching** reuses the computation for a shared opening, such as a long system prompt, so place fixed text first. **Tensor parallelism** splits one model across GPUs when it does not fit on one, at the cost of communication at every layer; where it does fit, separate replicas are simpler and fail independently. Always benchmark with your own prompt and answer lengths, because a test with short prompts says little about a retrieval application sending thousands of tokens.""",
        example="""**KV cache size** is about `2 x layers x key/value heads x head size x tokens x bytes`. For 32 layers, 8 key/value heads of size 128, BF16 (2 bytes) and 4096 tokens: 2 x 32 x 8 x 128 x 4096 x 2 = 536,870,912 bytes, about 0.5 GiB for one long request. Fifty such requests need about 25 GiB on top of the weights. That is why limiting context length often frees more capacity than a bigger GPU.""",
        commands="""# an OpenAI-compatible server with an explicit memory fraction and context limit
vllm serve <model> --gpu-memory-utilization 0.9 --max-model-len 4096
# vLLM publishes request and cache metrics here
curl -s http://localhost:8000/metrics | grep -i vllm | head""",
        failures=(
            ("Server fails to start: not enough memory", "Model size plus the requested context length", "Lower the context limit, quantise, or use tensor parallelism"),
            ("Latency climbs as traffic rises", "Waiting requests and cache usage metrics", "Add replicas, cap tokens per request, or reduce context"),
            ("Quality drops after quantisation", "Evaluate on your own test set before and after", "Use a milder format or keep sensitive layers at higher precision"),
        ),
        real="Inference teams quote a service level such as time to first token at a given request rate, then tune batch and context limits until the cheapest fleet meets it. A gateway enforces authentication and token limits, CI reruns quality evaluations for any quantised model, GitOps rolls the new settings out as a canary, and Prometheus watches queue length and latency percentiles so autoscaling starts before users notice.",
        quiz=(
            ("Which phase is usually limited by memory bandwidth?", "Decode", ("Prefill", "Model download", "Tokenisation"), "Each new token needs the weights read again."),
            ("What grows the KV cache?", "Longer sequences and more concurrent requests", ("A faster CPU", "More disk", "A lower temperature setting"), "It stores keys and values per token per request."),
            ("Continuous batching means", "New requests join as others finish", ("Waiting until the batch is full", "One request at a time", "Restarting the server per batch"), "The GPU is not left waiting for the slowest request."),
        ),
    ),
    _P + "09-troubleshooting-gpu-nodes": Entry(
        explain="""Work from the bottom up: power and PCIe, then driver, then runtime, then the application. A problem low in the stack shows up as confusing errors higher up. The kernel log is the first evidence: NVIDIA driver faults are written as **Xid** messages with a code and the PCI address.

Commonly seen codes include 13 and 31 (usually application faults such as bad memory access), 48 (uncorrectable ECC error), 63 and 64 (row remapping recorded or failed), 74 (NVLink error), 79 (GPU has fallen off the bus), and 94 and 95 (contained and uncontained ECC errors). NVIDIA's Xid documentation gives the recommended action for each; do not guess from the number alone.

Change one thing and keep a healthy node of the same model beside you for comparison: driver version, firmware, topology, clocks and kernel messages that differ are your leads. `dcgmi diag` at a higher level stresses the hardware and needs the GPU to be free, so run it after draining. On NVSwitch systems, also read the Fabric Manager journal, since a fabric fault can look like an application hang.""",
        diagram="""GPU missing or job failing
  1. lspci sees the card?        no -> seating, power, riser, BMC log
  2. driver loaded?              no -> dkms, kernel, Secure Boot
  3. nvidia-smi healthy?         no -> dmesg Xid, reset, hardware case
  4. container sees it?          no -> toolkit / device plugin
  5. only the application fails  -> versions, memory, code""",
        example="""One GPU of eight disappears and jobs fail. `dmesg` shows Xid 79 for one PCI address. `nvidia-bug-report.sh` is captured **before** rebooting, the node is drained, and after a reboot the card returns but fails again two days later. The pattern follows the physical slot, so the vendor case includes the bundle, the Xid history and the fact that swapping the card moved, or did not move, the fault.""",
        commands="""lspci | grep -i nvidia
sudo dmesg -T | grep -i -E 'xid|nvrm'
nvidia-smi -q -d ECC,ROW_REMAPPER
sudo dcgmi diag -r 3
sudo nvidia-bug-report.sh""",
        machine="nvidia-hardware-inventory",
        run=("lspci", "nvidia-smi nvlink -s"),
        failures=(
            ("Xid 79, GPU has fallen off the bus", "BMC event log, power and thermals around the timestamp", "Drain, collect the bug report, reboot; open a hardware case if it repeats"),
            ("Uncorrectable ECC errors", "nvidia-smi -q -d ECC,ROW_REMAPPER", "Stop using the GPU, reset to apply remapping; replace if remapping fails"),
            ("Jobs fail only on one node", "Compare driver, firmware and topology with a healthy node", "Cordon it and fix the difference"),
        ),
        real="A good node runbook says exactly what to capture before rebooting, because a reboot often erases the state the vendor needs. Alertmanager opens the ticket from DCGM's Xid and ECC metrics, automation cordons the node, the BMC log and serial number come from the hardware inventory, and after repair the same pipeline that provisioned the node validates it before the scheduler may use it again.",
        quiz=(
            ("What should you do before rebooting a node with a failed GPU?", "Capture the bug report and kernel log", ("Update every package", "Delete the job history", "Disable ECC"), "Evidence is lost on reboot."),
            ("Xid 79 means", "The GPU has fallen off the bus", ("The fan is slow", "A Python error", "Low disk space"), "The driver can no longer reach the device over PCIe."),
            ("A card is missing from lspci. Where is the problem?", "Hardware or PCIe, below the driver", ("The CUDA version", "The container image", "The model weights"), "lspci does not depend on the NVIDIA driver."),
        ),
    ),
    _P + "10-enterprise-gpu-operations": Entry(
        explain="""Running GPUs at scale is mostly lifecycle work: accept new hardware with a burn-in, keep a known-good set of firmware, driver and software, monitor health, take faulty nodes out quickly, repair, re-test and return them. The goal is not zero failures; with thousands of parts some are always failing. The goal is that failures are detected fast and cost little.

Useful measures are available GPU-hours, time from fault to drain, time to repair, job failure rate caused by infrastructure, and the share of allocated GPUs that do useful work.

Burn-in means hours of diagnostics and real jobs, with temperatures, power, link state and error counters recorded as that machine's baseline. Keep spare capacity or spare parts according to how long a vendor replacement takes. Define which conditions drain a node automatically and which only open a ticket, because over-eager automation can drain a whole cluster when one monitoring rule is wrong; cap how many nodes may be out before a person decides.""",
        diagram="""receive -> burn-in -> in service -> (alert) -> drain -> diagnose -> repair / RMA -> burn-in -> in service""",
        example="""A driver upgrade across 200 nodes: test on two canaries with the real training job and diagnostics; upgrade one rack and watch error rates for a day; continue in waves sized so the remaining capacity still meets demand. Each node is cordoned, drained, upgraded, verified with `dcgmi diag` and a short job, then uncordoned. The old versions stay available until the last wave has run cleanly.""",
        commands="""kubectl cordon <node>
kubectl drain <node> --ignore-daemonsets --delete-emptydir-data
# upgrade, reboot if needed, then verify
nvidia-smi && sudo dcgmi diag -r 3
kubectl uncordon <node>""",
        machine="nvidia-node-maintenance-window",
        run=("dcgmi diag -r 1", "kubectl get nodes"),
        failures=(
            ("An upgrade breaks jobs fleet-wide", "Whether canaries ran the real workload", "Roll back to the previous version set; add that job to the canary test"),
            ("The same node fails repeatedly", "History of faults by serial number and slot", "Keep it out and replace the part instead of rebooting again"),
            ("Capacity drops unnoticed", "Count of cordoned nodes over time", "Alert on nodes left cordoned and give each a ticket with an owner"),
        ),
        real="Change tickets, spare parts, vendor cases and on-call runbooks matter as much as CUDA knowledge once a GPU platform is in production. MAAS or a PXE pipeline builds nodes, Ansible or the GPU Operator applies the approved version set from Git, Prometheus and DCGM watch health, the asset database ties each serial to its history, and the change system records every wave.",
        quiz=(
            ("Why upgrade GPU drivers in waves?", "To limit the damage if the new version misbehaves", ("Drivers cannot be copied", "To use more power", "Kubernetes requires one node per day"), "A canary and waves keep capacity and a way back."),
            ("What should happen to a repaired node before it returns?", "Diagnostics and a test job", ("Nothing", "Delete its labels", "Disable monitoring"), "Return only what has passed again."),
            ("Which is a useful fleet measure?", "Time from fault to drain", ("Number of fans", "Shell history length", "Repository stars"), "It shows how quickly failures stop affecting jobs."),
        ),
    ),
}
