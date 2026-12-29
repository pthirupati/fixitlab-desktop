"""AI infrastructure: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "ai-infrastructure-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-gpu-fundamentals:-nvidia-and-amd": Entry(
        explain="""A model is mostly large matrix multiplications. A GPU runs them across thousands of arithmetic units in parallel and feeds them from very fast on-package memory, so the two numbers that decide what it can do are **memory capacity** (does the model fit) and **memory bandwidth and compute** (how fast it runs).

#### Two vendors, one shape
NVIDIA calls its parallel processors Streaming Multiprocessors and AMD calls them Compute Units. NVIDIA's matrix engines are Tensor Cores; AMD's are Matrix Cores. Data-centre parts use high-bandwidth memory (HBM): an H100 SXM carries 80 GB and an MI300X carries 192 GB. NVIDIA joins GPUs with NVLink and NVSwitch; AMD uses Infinity Fabric (xGMI). Across servers both rely on the network, InfiniBand or RoCE.

#### The software is where they differ
NVIDIA's stack is the kernel driver, CUDA, cuDNN and NCCL. AMD's is the amdgpu kernel driver, ROCm, the HIP programming layer and RCCL. PyTorch publishes separate builds for each, and ROCm builds still expose the `torch.cuda` namespace, so much Python code runs unchanged while custom CUDA kernels need porting.

#### Choosing
Decide from the workload: does it fit on one device, which precision is acceptable, is it limited by bandwidth or arithmetic, does your serving stack support the part, and can your team operate it. A larger memory pool can remove the need to shard a model at all, which saves more than a higher peak FLOPS figure. Mixing vendors in one fleet is possible but means two driver matrices, two exporters and two sets of images, and one job should not span both.""",
        diagram="""            application (PyTorch, vLLM)
          /                              \\
  NVIDIA: CUDA + NCCL              AMD: ROCm (HIP) + RCCL
  nvidia kernel modules            amdgpu kernel driver
  SMs + Tensor Cores + HBM         CUs + Matrix Cores + HBM
          |  NVLink / NVSwitch             |  Infinity Fabric (xGMI)
          +-------- PCIe to host CPUs -----+------- NIC -> InfiniBand / RoCE""",
        example="""**Sizing a 70 billion parameter model for serving.** In BF16 each parameter takes 2 bytes, so the weights alone are about 140 GB. That exceeds one 80 GB card: you need at least two, and in practice more, because the KV cache and working buffers need room. On a 192 GB card the weights fit on one device with about 50 GB left for cache. With 8-bit weights (about 70 GB) an 80 GB card would hold them but leave almost nothing for requests.

The decision is therefore not "which chip is faster" but "do we want tensor parallelism across several GPUs, or one large-memory GPU with fewer concurrent requests per server". Benchmark both with your own prompts and output lengths.

Start every evaluation by recording what is really installed. Illustrative output (not captured from a live system):

```bash
$ nvidia-smi --query-gpu=index,name,memory.total --format=csv
index, name, memory.total [MiB]
0, NVIDIA H100 80GB HBM3, 81559 MiB
1, NVIDIA H100 80GB HBM3, 81559 MiB
```

The reported MiB figure is below the marketing capacity, and ECC and firmware reservations account for part of the difference. Plan against what the tool reports.""",
        commands="""lspci | grep -i -E 'nvidia|advanced micro devices'   # what the PCIe bus sees, with no driver needed
nvidia-smi -L                      # NVIDIA: one line per GPU with its UUID
nvidia-smi topo -m                 # NVIDIA: NV# entries are NVLink paths
rocminfo | grep -i 'gfx'           # AMD: the GPU architecture name each agent reports
amd-smi list                       # AMD: GPUs with PCI address and UUID
amd-smi topology                   # AMD: link type between each pair of GPUs
python3 -c 'import torch; print(torch.__version__, torch.cuda.is_available())'   # the framework build and whether it sees a GPU""",
        machine="nvidia-gpu-node-architecture",
        run=("nvidia-smi -L", "nvidia-smi topo -m"),
        failures=(
            ("torch.cuda.is_available() is False on a node that has GPUs", "Check the installed wheel: a CPU-only or wrong-vendor build reports a matching version suffix", "Install the framework build that matches the vendor and driver on the node"),
            ("CUDA out of memory while loading the weights", "Multiply parameter count by bytes per parameter and compare with memory.total", "Use a smaller precision, shard across GPUs, or choose a part with more memory"),
            ("A custom CUDA extension fails to build on AMD nodes", "Build log shows CUDA-only headers or inline assembly", "Port the kernel with HIPIFY or use an operator the framework already provides"),
            ("Fewer GPUs listed than purchased", "Compare lspci with the management tool and read dmesg", "Treat a device missing from lspci as a hardware fault and open a case"),
        ),
        real="Procurement starts from a benchmark of the company's own model, not a datasheet. The chosen part then fixes many neighbouring decisions: the facilities team provides power and cooling, the provisioning system (MAAS or a cloud Terraform module) builds the node, Ansible or the GPU Operator installs the driver stack, Kubernetes advertises `nvidia.com/gpu` or `amd.com/gpu`, and DCGM or the AMD device metrics exporter feeds Prometheus. Container images are tagged by vendor and CUDA or ROCm version, and CI builds both if both exist. At scale the recurring problems are version drift between nodes and jobs scheduled onto a GPU model they were never tested on, which node labels and admission rules prevent.",
        quiz=(
            ("A model has 70 billion parameters in BF16. About how much memory do the weights need?", "About 140 GB", ("About 70 GB", "About 280 GB", "About 35 GB"), "BF16 uses 2 bytes per parameter."),
            ("Which pairing is correct?", "ROCm and RCCL belong to the AMD stack", ("NCCL and HIP belong to the AMD stack", "CUDA and xGMI belong to the AMD stack", "Tensor Cores are AMD's matrix units"), "RCCL is AMD's collective library; NCCL, CUDA and Tensor Cores are NVIDIA's."),
            ("When does a larger memory capacity matter more than peak FLOPS?", "When the model and its cache would otherwise have to be split across GPUs", ("When the batch is one token and the model is tiny", "When the job spends its time downloading data", "When the GPUs are idle most of the day"), "Avoiding a split removes communication and frees devices."),
        ),
    ),
    _P + "02-cuda-rocm-and-driver-lifecycle": Entry(
        explain="""A GPU program crosses several separately versioned layers. The **kernel driver** talks to the hardware and must be built for the running Linux kernel. Above it, user-space libraries expose the API. The **runtime and math libraries** (CUDA, cuDNN, NCCL, or ROCm, MIOpen, RCCL) usually ship inside the application's container. The **framework** was compiled against one specific runtime.

#### Compatibility rules
An NVIDIA driver runs applications built with the CUDA version it advertises and older ones. Since CUDA 11, minor version compatibility lets many applications built with a newer minor release of the same major run on an older driver, with limits for features that need the newer driver. A forward compatibility package exists for some data-centre GPUs. ROCm is tighter: AMD publishes a support matrix of kernel, distribution, driver and ROCm versions, and you should stay inside it.

#### The lifecycle
1. Record the current tested set: kernel, driver, firmware, fabric manager, runtime.
2. Pick a candidate and test it on a canary node with diagnostics and a real workload.
3. Roll out in rings, draining each node first.
4. Pin the packages so routine patching cannot move one piece alone.
5. Keep the previous packages available for rollback.

Kernel updates are the usual way this breaks. DKMS rebuilds the module for a new kernel only if the matching headers are installed and the source still compiles. Secure Boot additionally requires the module to be signed with an enrolled key. Fabric Manager on NVSwitch systems must match the driver version exactly. Treat driver, fabric manager and kernel as one release unit with one version record.""",
        diagram="""framework (PyTorch build: +cu12x or +rocm6.x)
   | bundled in the image: CUDA / ROCm libraries, NCCL / RCCL
   v
---- container boundary --------------------------------------------
   | host: user-space driver libraries
   v
kernel module (nvidia / amdgpu)  <- rebuilt by DKMS per kernel
   v
GPU firmware (VBIOS, InfoROM, board firmware)""",
        example="""**Patch night on eight nodes.** Security wants a new kernel. You do not apply it to the fleet. You drain one node, install the kernel and its headers, reboot, and check three things in order: the module is built for the running kernel, the management tool sees every GPU, and a short distributed job reaches the usual bandwidth. Only then do you schedule the rest, two nodes at a time, so capacity never drops below what queued jobs need.

Illustrative output (not captured from a live system):

```bash
$ uname -r
5.15.0-130-generic
$ dkms status
nvidia/535.183.01, 5.15.0-130-generic, x86_64: installed
$ apt-mark showhold
nvidia-driver-535-server
nvidia-fabricmanager-535
```

If `dkms status` listed only the previous kernel, the node would come back with no usable GPUs. The repair is to install `linux-headers-$(uname -r)`, run `dkms autoinstall` and load the module, or to boot the previous kernel while you investigate. Record the outcome in the change ticket either way.""",
        commands="""uname -r                                   # running kernel
dkms status                                # which kernels have a built module
cat /proc/driver/nvidia/version            # loaded NVIDIA module version
modinfo amdgpu | head -5                   # AMD module found for this kernel
mokutil --sb-state                         # is Secure Boot enforcing module signatures
apt-mark showhold                          # pinned packages (dnf: dnf versionlock list, with the plugin)
journalctl -u nvidia-fabricmanager -b      # NVSwitch systems: did Fabric Manager start this boot""",
        machine="nvidia-driver-qualification",
        run=("nvidia-smi", "dkms status"),
        failures=(
            ("Failed to initialize NVML: Driver/library version mismatch", "Compare the loaded module version with the installed package version", "Reboot or reload the modules so the running driver matches the new libraries"),
            ("No GPUs after a kernel update", "dkms status against uname -r", "Install headers for the running kernel and let DKMS build the module"),
            ("modprobe fails with: Key was rejected by service", "mokutil --sb-state shows SecureBoot enabled", "Enrol the signing key with mokutil, or use distribution-signed driver modules"),
            ("Fabric Manager fails to start after a driver upgrade", "Compare its package version with the driver version", "Install the Fabric Manager package that matches the driver exactly"),
        ),
        real="The platform team owns a version matrix in Git. Terraform or MAAS creates the node from a golden image, Ansible (or the GPU Operator on Kubernetes) installs exactly the listed driver, and CI rebuilds application images on a base tagged with the matching CUDA or ROCm release. Unattended upgrades are excluded for kernel and GPU packages. Prometheus alerts when a node reports a driver version that differs from the matrix, which catches a hand-patched or half-upgraded machine before a user's job does. Vendor support cases ask for these versions first, so the record pays for itself during every hardware escalation.",
        quiz=(
            ("A driver advertises CUDA 12.2. Which application is it certain to support?", "One built with CUDA 11.8", ("One built with CUDA 13.0", "Any application that ships its own driver", "Only one built with exactly 12.2"), "Drivers are backward compatible with applications built on older CUDA releases."),
            ("Why pin the kernel together with the GPU driver?", "The module is built per kernel and a new kernel may have no build", ("Pinned kernels run matrix maths faster", "CUDA refuses to load on patched systems", "Package managers cannot update kernels"), "The pair is tested and moved together."),
            ("What should happen before a new driver reaches the whole fleet?", "A canary node passes diagnostics and a real workload", ("Every node is upgraded in one window", "Users are asked to rebuild their models", "Monitoring is turned off to avoid noise"), "A canary limits the damage and keeps a way back."),
        ),
    ),
    _P + "03-gpu-memory-pcie-and-numa": Entry(
        explain="""Data reaches a GPU along a path with very different speeds. It is read from storage into host RAM, copied across **PCIe** into GPU memory, and then read from HBM into the compute units. HBM delivers terabytes per second; a PCIe Gen4 x16 slot delivers about 32 GB/s in each direction and Gen5 about 64 GB/s. Anything that crosses PCIe repeatedly will dominate runtime.

#### NUMA
A two-socket server has two memory controllers. Each PCIe device hangs off one socket. A process running on socket 0 that feeds a GPU attached to socket 1 sends every byte across the inter-socket link, which is slower and shared. **NUMA locality** means keeping the process, its memory and its GPU (and ideally its network card) on the same node.

#### Pinned memory and peer transfers
Copies from page-locked ("pinned") host memory use DMA directly; pageable memory needs an extra staging copy. PyTorch's `pin_memory=True` with `non_blocking=True` uses this. GPU-to-GPU traffic goes over NVLink or xGMI when present, otherwise over PCIe, possibly through the CPU. GPUDirect RDMA lets a NIC read GPU memory without bouncing through host RAM.

#### Inside GPU memory
Weights, activations, KV cache and the framework's allocator all share it. An out-of-memory error can occur with free space in total but no large enough contiguous block, or because a caching allocator holds memory it is not currently using. `nvidia-smi` therefore shows reserved memory, not only what live tensors use.""",
        diagram="""   NUMA node 0                                 NUMA node 1
  CPU0 -- RAM0  <==== inter-socket link ====>  CPU1 -- RAM1
   |                                            |
  PCIe switch                                  PCIe switch
   |-- GPU0, GPU1                               |-- GPU2, GPU3
   |-- NIC0                                     |-- NIC1
        GPU0 <== NVLink / xGMI (if fitted) ==> GPU2""",
        example="""**A data loader that is half as fast as it should be.** Four training processes feed four GPUs. Two of them run on the wrong socket, so their batches cross the inter-socket link. First find where each GPU lives, then bind each process to it.

Illustrative output (not captured from a live system):

```bash
$ cat /sys/bus/pci/devices/0000:81:00.0/numa_node
1
$ lscpu | grep -i 'numa node'
NUMA node(s):        2
NUMA node0 CPU(s):   0-31
NUMA node1 CPU(s):   32-63
```

The GPU at 81:00.0 belongs to node 1, so launch its worker with `numactl --cpunodebind=1 --membind=1`. On Kubernetes the equivalent is the kubelet's Topology Manager with the static CPU Manager policy, which aligns exclusive CPUs and devices for Guaranteed pods.

Then verify with a measurement, not a belief: record loader time per batch and GPU utilisation before and after. If nothing changes, locality was not the bottleneck; look at storage throughput and preprocessing next.""",
        commands="""nvidia-smi topo -m                                   # CPU Affinity and NUMA Affinity columns, and link types
lspci -tv                                            # which devices share a PCIe switch or root port
cat /sys/bus/pci/devices/0000:81:00.0/numa_node      # NUMA node of one device (-1 means not reported)
numactl --hardware                                   # memory per node and inter-node distances
numactl --cpunodebind=1 --membind=1 python3 worker.py   # run a process next to its GPU
nvidia-smi --query-gpu=pcie.link.gen.current,pcie.link.width.current --format=csv   # read while under load
numastat -p <pid>                                    # where a running process's memory actually is""",
        failures=(
            ("Throughput differs between identical GPUs on one host", "nvidia-smi topo -m for NUMA affinity against each process's CPU set", "Bind each worker's CPUs and memory to the GPU's NUMA node"),
            ("PCIe link reports x8 or a lower generation under load", "Query the current link width and generation while a job runs", "Check slot, riser, BIOS settings and seating, then retest"),
            ("torch.cuda.OutOfMemoryError with memory apparently free", "Compare reserved and allocated memory in torch.cuda.memory_summary()", "Reduce fragmentation with steadier tensor sizes or the allocator's expandable segments setting"),
            ("Multi-GPU job slow although GPUs look busy", "Topology matrix shows SYS between the chosen GPUs", "Select GPUs that share NVLink or one PCIe switch"),
        ),
        real="Acceptance testing measures host-to-device and device-to-device bandwidth on every new server (nccl-tests and vendor bandwidth tools) and stores the result per hardware model. BIOS settings that affect PCIe and NUMA are applied by the provisioning pipeline through Redfish or the vendor's tooling, so two nodes of one type behave the same. The scheduler side matters too: Slurm can bind tasks to the GPU's cores, and Kubernetes needs Topology Manager configured on the kubelet. Network engineers care because each NIC also sits on a NUMA node, and pairing a rank with the far NIC costs collective bandwidth across the whole job.",
        quiz=(
            ("Roughly what does PCIe Gen4 x16 carry in one direction?", "About 32 GB/s", ("About 3 GB/s", "About 320 GB/s", "About 3 TB/s"), "Far below HBM, which is why repeated host copies hurt."),
            ("What does pinned host memory improve?", "Host-to-GPU copies can use DMA without an extra staging copy", ("The GPU gains more HBM", "NVLink replaces PCIe", "The model needs fewer parameters"), "Page-locked memory cannot be swapped while the device reads it."),
            ("A GPU is on NUMA node 1 and its worker runs on node 0. What is the cost?", "Data crosses the inter-socket link on the way to the GPU", ("The driver refuses to start the job", "The GPU clocks down to save power", "Half of the HBM becomes unusable"), "It works, but slower and competing with other traffic."),
        ),
    ),
    _P + "04-gpu-monitoring-and-thermal-ops": Entry(
        explain="""Monitoring a GPU fleet answers three questions: is every GPU present and healthy, is it being throttled, and is it doing useful work. The data comes from the vendor's management library (NVML, or AMD SMI), is collected by an exporter on each node, scraped by Prometheus and turned into alerts.

#### The signals
- **Temperature** for the GPU and, where reported, HBM.
- **Power draw** against the power limit.
- **Clocks** and the **throttle (clock event) reasons**, which say why clocks are low: software power cap, hardware slowdown, thermal slowdown.
- **Memory used**, **ECC error counts**, retired or remapped memory rows.
- **Xid events** (NVIDIA) or amdgpu kernel messages.
- **Utilisation**, with care: the basic figure only says a kernel was running. DCGM profiling metrics such as SM activity say more.

#### Thermal behaviour
A GPU protects itself by lowering clocks, and if that is not enough it shuts down. Performance drops before anything fails, and a synchronous multi-GPU job runs at the speed of its slowest member, so one hot card slows all of them. Causes are usually physical: failed or slow fans, missing blanking panels, recirculated exhaust, a high inlet temperature, dust, or a liquid loop with low flow. The baseboard management controller (BMC) sees fans and inlet sensors the operating system does not, so collect both.

#### Alerting design
Alert on conditions that need a person: a GPU missing, uncorrectable errors, critical Xids, sustained thermal slowdown. Keep temperature and utilisation trends on dashboards. Derive limits from the part's own reported slowdown temperature rather than one number for every model.""",
        diagram="""GPU sensors -> NVML / DCGM -> dcgm-exporter :9400 --+
BMC sensors (inlet, fans) -> Redfish / IPMI exporter -+-> Prometheus -> Alertmanager -> on call
node_exporter (kernel, NIC) -------------------------+        |
                                                              +-> Grafana dashboards""",
        example="""**One slow node.** A training job's step time rose by 30 percent overnight. Metrics show seven GPUs near their power limit and GPU 3 well below it with low SM clocks. That pattern is throttling, not a data problem.

Illustrative output (not captured from a live system):

```bash
$ nvidia-smi --query-gpu=index,temperature.gpu,power.draw,clocks.sm --format=csv
index, temperature.gpu, power.draw [W], clocks.current.sm [MHz]
2, 61, 652.10 W, 1755 MHz
3, 87, 391.45 W, 1095 MHz
```

`nvidia-smi -q -d PERFORMANCE` confirms an active thermal slowdown on GPU 3. The BMC event log shows one fan in the zone over that card reporting low speed. The action is to cordon and drain the node, replace the fan, run diagnostics and only then return it. Raising the alert threshold or restarting the job would leave the cause in place. Afterwards add a rule on sustained thermal slowdown so the next case pages before users notice.""",
        commands="""nvidia-smi dmon -s pucvt                      # power, utilisation, clocks, violations and temperature, rolling
nvidia-smi -q -d TEMPERATURE                  # current value and the slowdown and shutdown limits for this part
nvidia-smi -q -d PERFORMANCE                  # which clock event (throttle) reasons are active
dcgmi health -g 0 -c                          # health check of a DCGM group (enable watches first with -s a)
curl -s localhost:9400/metrics | grep DCGM_FI_DEV_GPU_TEMP   # what Prometheus will scrape
ipmitool sdr type fan                         # fan readings from the BMC
amd-smi metric -t -p                          # AMD: temperatures and power""",
        machine="nvidia-gpu-node-architecture",
        run=("nvidia-smi --query-gpu=index,name,memory.total --format=csv",),
        failures=(
            ("One GPU runs far hotter than its neighbours", "Compare temperature and fan readings by slot in the BMC and the GPU tool", "Drain the node and repair airflow or cooling for that slot"),
            ("Alerts fire constantly and are ignored", "Count alerts per week and how many led to an action", "Page only on actionable conditions and move the rest to dashboards"),
            ("GPU metrics vanish from Prometheus but the node is up", "Check the exporter target, its logs and the driver on the host", "Restore the exporter and add an alert for absent GPU series"),
            ("Power draw capped well below the specification", "nvidia-smi -q -d POWER for the enforced limit", "Restore the approved power limit or fix the policy that lowered it"),
        ),
        real="Facilities and platform teams share this data: inlet temperature and rack power come from the data centre's systems, GPU readings from DCGM. The exporter is deployed by the GPU Operator on Kubernetes or by Ansible elsewhere, and alert rules live in Git and ship through CI. A firing hardware alert usually opens a ticket with the node's serial number, triggers an automatic cordon for the clearly fatal cases, and attaches recent metrics for the vendor. At fleet scale the useful view is comparative: the same GPU model in the same job should read alike, so outliers by rack or slot reveal cooling faults early.",
        quiz=(
            ("Why can one throttled GPU slow an eight-GPU training job?", "The others wait for it at every synchronisation step", ("The driver copies its temperature to all cards", "NVLink switches off when one card is hot", "Prometheus pauses the job while scraping"), "Collectives proceed at the pace of the slowest rank."),
            ("What tells you why clocks are low?", "The active clock event or throttle reasons", ("The CUDA version in the header", "The number of pods on the node", "The size of the model files"), "They distinguish power caps from thermal slowdown."),
            ("Which belongs in a page to on-call?", "A GPU that has disappeared from the node", ("Utilisation dipped for one minute", "Temperature rose two degrees", "A dashboard was viewed"), "Pages are for conditions that need action now."),
        ),
    ),
    _P + "05-vllm-triton-and-nim-inference": Entry(
        explain="""An inference server turns a model file into an API that many users share. It loads weights once, groups concurrent requests onto the GPU, manages memory and reports metrics. Three common options solve this at different levels.

- **vLLM** is an open-source LLM engine with an OpenAI-compatible HTTP API. Its key ideas are continuous batching and **PagedAttention**, which allocates the KV cache in blocks so memory is not reserved for tokens never produced.
- **Triton Inference Server** is NVIDIA's general server for many frameworks and model types. Models live in a repository directory, each with a `config.pbtxt` and numbered version folders. It offers dynamic batching and model ensembles over HTTP and gRPC.
- **NIM** packages a model, an optimised engine and an API into one container from NVIDIA's registry. You trade some control for a supported, pre-tuned unit; it needs an NGC API key and the appropriate licence.

#### What decides performance
Generation has a compute-heavy **prefill** of the prompt and a bandwidth-bound **decode** of one token at a time. Users feel time to first token and time per output token; the business pays for total tokens per second per GPU. Larger batches raise throughput and eventually raise latency. Maximum context length decides how much cache each request may need.

#### Production concerns
Model load takes minutes, so readiness probes must allow for it. Weights should come from an internal cache or volume, not the public internet at every start. Put authentication, rate limits and request size limits in a gateway in front: the engine is not your security boundary. Scale on queued requests and cache usage, which move before GPU utilisation does.""",
        diagram="""client -> API gateway (auth, quotas) -> Service / load balancer
                                            |
                      +---------------------+---------------------+
                      v                                           v
              inference replica 1                         inference replica 2
              queue -> batcher -> GPU + KV cache          (same)
                      |  weights from model cache volume
                      +-> /metrics -> Prometheus -> autoscaler""",
        example="""**Choosing for a support chatbot.** One LLM, long shared system prompt, bursts at the start of the working day. vLLM fits: continuous batching handles bursts and prefix caching reuses the system prompt. A team serving an image classifier, an embedding model and a ranker would lean towards Triton. A team without engine expertise that needs vendor support would price NIM.

Set the context limit to what the product needs, not the model's maximum, then check the server under load. Illustrative output (not captured from a live system):

```bash
$ curl -s http://llm:8000/v1/models | head -c 80
{"object":"list","data":[{"id":"support-7b","object":"model","created":1767000000
$ curl -s http://llm:8000/metrics | grep num_requests
vllm:num_requests_running{model_name="support-7b"} 32.0
vllm:num_requests_waiting{model_name="support-7b"} 17.0
```

Seventeen requests are waiting: the replica is saturated even if GPU utilisation reads the same 100 percent it showed at light load. Add a replica or reduce tokens per request, and re-run the same load test to confirm time to first token recovered.""",
        commands="""vllm serve <model> --max-model-len 8192 --gpu-memory-utilization 0.9   # OpenAI-compatible server on port 8000
vllm serve <model> --tensor-parallel-size 2            # split one model across 2 GPUs
curl -s localhost:8000/v1/chat/completions -H 'Content-Type: application/json' -d '{"model":"<model>","messages":[{"role":"user","content":"ping"}]}'   # smoke test
curl -s localhost:8000/metrics | grep '^vllm:'         # queue depth, KV cache use, latency histograms
tritonserver --model-repository=/models                # Triton: 8000 HTTP, 8001 gRPC, 8002 metrics
docker login nvcr.io                                   # NIM images: user $oauthtoken, password is the NGC API key""",
        failures=(
            ("ValueError: No available memory for the cache blocks", "Model size and max model length against GPU memory", "Raise the memory fraction, shorten the context or use a smaller precision"),
            ("Pod restarts repeatedly while loading the model", "Events show the liveness probe failing before load finishes", "Add a startup probe long enough to cover model loading"),
            ("Time to first token climbs while throughput is flat", "Waiting request and cache usage metrics", "Add replicas and cap concurrent requests or output length"),
            ("Triton rejects a model at startup", "Server log for the model name and the config.pbtxt path", "Correct the repository layout and the declared tensor names and shapes"),
        ),
        real="Model artefacts move through a registry, CI runs an evaluation and a load test, and GitOps (Argo CD or Flux) rolls the new version as a canary on Kubernetes, often behind KServe. Terraform owns the GPU node pool and the object bucket holding weights. An API gateway integrates with the company identity provider, issues per-team keys and meters tokens for chargeback. Prometheus watches queue depth, latency percentiles and errors; DCGM watches the cards underneath. The familiar production surprises are cold starts during scale-out, a longer prompt template silently halving capacity, and a model update that changes output format and breaks a downstream parser.",
        quiz=(
            ("What problem does PagedAttention address?", "Wasted KV cache memory from reserving it in large contiguous pieces", ("Slow downloads of model weights", "Missing authentication on the API", "Loss becoming NaN during training"), "Block allocation lets more requests share the memory."),
            ("Which metric shows saturation earliest for an LLM server?", "Number of waiting requests", ("Disk free space", "GPU-Util from nvidia-smi", "Number of model versions"), "Utilisation reads high even with spare batching room."),
            ("When is Triton a natural fit?", "Serving several model types and frameworks from one server", ("Editing training data by hand", "Scheduling pods across nodes", "Storing embeddings for search"), "It is a general inference server."),
        ),
    ),
    _P + "06-kserve-and-kubeflow-on-kubernetes": Entry(
        explain="""Kubernetes can run a model server as an ordinary Deployment, but every team would then rebuild model download, health checks, autoscaling and canary rollout. **KServe** makes serving a single resource: you declare an `InferenceService` with a model format and a storage location, and controllers create the pods, the service and the routing. **Kubeflow** is the wider toolkit for the lifecycle before serving: notebooks, **Pipelines** (workflows of containerised steps), distributed training operators, and Katib for hyperparameter tuning. The parts can be installed separately.

#### What happens when you apply an InferenceService
1. The controller picks a ServingRuntime that supports the model format (for example vLLM, Triton or scikit-learn).
2. An init container downloads the model from the storage URI (object storage, a PVC, an OCI image).
3. The runtime container starts and serves it.
4. Traffic reaches it through the cluster's ingress or gateway.

#### Deployment modes
The Knative-based mode can scale to zero and split traffic by revision, at the cost of extra components and cold starts, which are long for large models. The mode without Knative (called RawDeployment in many releases, Standard in newer ones) creates plain Deployments, Services and autoscalers. For always-on GPU models it is usually simpler.

#### Security and multi-tenancy
Give each team a namespace with a ResourceQuota on `nvidia.com/gpu`, a service account that can read only its own bucket, and NetworkPolicies. Notebooks are interactive pods that can hold GPUs for days, so set idle culling.""",
        diagram="""Git / pipeline -> InferenceService (YAML)
                        |
                 KServe controller -- ServingRuntime (vLLM, Triton, ...)
                        |
          pod: [storage-initializer] -> [model server: GPU]
                        |  pulls from s3://models/...
   client -> gateway / ingress -> Service -> pod""",
        example="""**A canary for a new fraud model.** Version 1 serves. You change `storageUri` to version 2 and set `canaryTrafficPercent: 10`, which in the Knative mode sends a tenth of requests to the new revision. You compare error rate, latency and the model's decision rate, then remove the field to promote, or set it to 0 to send everything back.

A stuck deployment is read from the resource outwards. Illustrative output (not captured from a live system):

```bash
$ kubectl get inferenceservice -n fraud
NAME    URL                             READY
fraud   http://fraud.fraud.example.com  False
$ kubectl get pods -n fraud
NAME                                      READY   STATUS                  RESTARTS
fraud-predictor-6c9d7f9b8d-2xk4p          0/1     Init:CrashLoopBackOff   4
```

`Init:` means the model never arrived: the storage initializer is failing. Its logs will show access denied or a wrong path. The serving container has not even started, so changing GPU limits or the runtime would achieve nothing. Fix the service account's bucket permission and watch READY turn True.""",
        commands="""kubectl get inferenceservice -A                        # READY column and URL per model
kubectl describe inferenceservice <name> -n <ns>       # conditions say which part is not ready
kubectl get servingruntimes -n <ns>; kubectl get clusterservingruntimes   # which formats can be served
kubectl logs <pod> -n <ns> -c storage-initializer      # model download errors
kubectl logs <pod> -n <ns> -c kserve-container         # model server errors
kubectl describe resourcequota -n <ns>                 # GPU quota used against hard limit
kubectl get workflows -n <ns>                          # pipeline runs, when Pipelines uses Argo Workflows""",
        failures=(
            ("Pod stuck in Init:CrashLoopBackOff", "Logs of the storage-initializer container", "Correct the storage URI or grant the service account read access"),
            ("InferenceService reports no runtime supports the model format", "List ServingRuntimes and their supportedModelFormats", "Set a matching model format or add a runtime that serves it"),
            ("Pod Pending with Insufficient nvidia.com/gpu", "Quota and allocated resources on the GPU nodes", "Free idle notebooks or add GPU capacity before retrying"),
            ("First request after quiet periods times out", "Check whether the service scaled to zero", "Keep a minimum of one replica for models with long load times"),
        ),
        real="A typical flow: a pipeline trains and evaluates, registers the model, then opens a pull request that changes the InferenceService in Git, and Argo CD applies it. Terraform builds the cluster, node pools, bucket and workload identity; the GPU Operator supplies drivers; the company identity provider protects the dashboard and gateway; Prometheus scrapes model servers. The operational load is mostly upgrades: KServe, Kubeflow, the service mesh or Knative and Kubernetes each have compatibility ranges, so upgrade them in a staging cluster with a real model deployed. Install only the components a team will use and own.",
        quiz=(
            ("A pod shows Init:CrashLoopBackOff. Which part is failing?", "The model download before the server starts", ("The ingress controller", "The GPU scheduler", "The client application"), "Init containers run before the serving container."),
            ("What is the main drawback of scale-to-zero for a large model?", "A long cold start while the model loads", ("The model loses accuracy", "Quota stops working", "Traffic can no longer be split"), "The first caller waits for pod start and weight loading."),
            ("What does a ServingRuntime define?", "How to run a server for particular model formats", ("The training dataset", "The GPU driver version", "The users allowed to log in"), "The InferenceService is matched to a runtime."),
        ),
    ),
    _P + "07-ray-and-distributed-training": Entry(
        explain="""One GPU is not enough when the model does not fit or training takes too long. Distributed training splits the work and then has to exchange results.

#### The strategies
- **Data parallel (DDP):** every GPU holds the whole model and works on different data; gradients are averaged each step.
- **Sharded (FSDP, ZeRO):** parameters and optimizer state are divided, which lets larger models fit.
- **Tensor and pipeline parallel:** individual layers, or groups of layers, live on different GPUs.

All of them communicate through NCCL (RCCL on AMD), so the interconnect limits scaling.

#### Where Ray fits
Ray is a framework for distributing Python. A **head node** holds cluster metadata and the dashboard; **worker nodes** run tasks and stateful actors, scheduled by resources such as `num_gpus`. Libraries on top cover training (Ray Train), data loading, tuning and serving. Ray Train starts one worker per GPU and sets up the PyTorch process group; PyTorch still does the maths and NCCL still moves the data. On Kubernetes the **KubeRay** operator manages `RayCluster`, `RayJob` and `RayService` resources.

#### Failure and recovery
In synchronous training one lost worker stops the job. Recovery means restarting from a checkpoint on shared or object storage, never on a node's local disk. Checkpoint interval is a trade between lost work and time spent writing. The Ray dashboard and job API can run arbitrary code, so keep them on a private network behind authentication.""",
        diagram="""           submit job
               v
        Ray head (GCS, dashboard :8265)
         /            |             \\
  worker node A   worker node B   worker node C
  rank 0..3       rank 4..7       rank 8..11      (one worker per GPU)
      \\______________ NCCL all-reduce ______________/
                      |
          checkpoints -> shared / object storage""",
        example="""**Will adding nodes help?** A job takes 40 hours on 8 GPUs. On 16 GPUs it took 24 hours, a speed-up of 1.67 and a parallel efficiency of 83 percent. On 32 it took 18 hours: 2.2 times, 56 percent. The third step buys 6 hours for 16 more GPUs, so most teams would stop at 16 and give the rest to another job, unless the deadline is worth it.

Check that the cluster really offers what the job requests. Illustrative output (not captured from a live system):

```bash
$ ray status
Node status
Healthy:
 2 node_8gpu
Resources
Usage:
 0.0/16.0 GPU
```

A job asking for `ScalingConfig(num_workers=32, use_gpu=True)` would wait for resources that do not exist. With 16 GPUs ask for 16 workers. Then kill one worker on a test run and confirm the job resumes from the last checkpoint: recovery that has never been exercised usually fails.""",
        commands="""ray start --head                                  # first node; prints how workers join (default port 6379)
ray start --address=<head-ip>:6379                # join a worker
ray status                                        # nodes and CPU/GPU resources used and pending
ray job submit --address http://<head-ip>:8265 -- python train.py   # run a job on the cluster
ray job logs <job-id>                             # output of that job
torchrun --nnodes=2 --nproc_per_node=8 --rdzv_backend=c10d --rdzv_endpoint=node0:29500 train.py   # plain PyTorch, run on both nodes
NCCL_DEBUG=INFO python train.py                   # shows the network interface and transport chosen""",
        failures=(
            ("Job stays pending: resources cannot be satisfied", "ray status for requested against available GPUs", "Reduce the worker count or add GPU nodes to the cluster"),
            ("Training hangs at the first step", "NCCL_DEBUG=INFO output for the chosen interface and unreachable peers", "Open the ports between nodes and select the correct network interface"),
            ("A node dies and all progress is lost", "Look for the last checkpoint and where it was written", "Write checkpoints to shared storage and resume from them automatically"),
            ("Adding GPUs barely reduces run time", "Profile time in communication and data loading per step", "Fix the data pipeline or use fewer GPUs with a larger batch"),
        ),
        real="Research teams submit RayJobs or torchrun jobs through a shared queue; Kueue or a similar admission layer makes sure all workers of a job start together so half-started jobs do not hold GPUs. Terraform provides node groups and a shared filesystem, KubeRay is installed by Helm through GitOps, and Prometheus scrapes Ray and DCGM metrics so a stalled job is visible as busy allocation with idle hardware. Finance sees this as cost: checkpoints that allow preemption let the team use cheaper interruptible capacity, and efficiency numbers decide how large a job is allowed to be.",
        quiz=(
            ("What does Ray Train leave to PyTorch and NCCL?", "The tensor maths and the collective communication", ("Cluster membership", "Job submission", "Starting the workers"), "Ray orchestrates; the collectives move gradients."),
            ("Why put checkpoints on shared or object storage?", "A replacement worker on another node can read them", ("Local disks cannot store tensors", "NCCL requires object storage", "It makes the loss fall faster"), "Node failure must not take the checkpoint with it."),
            ("Time drops from 40 to 24 hours when GPUs double. What is the efficiency?", "About 83 percent", ("About 60 percent", "About 100 percent", "About 167 percent"), "The speed-up is 1.67 against an ideal of 2."),
        ),
    ),
    _P + "08-multi-gpu-clusters-and-scheduling": Entry(
        explain="""A scheduler decides which job gets which GPUs and when. With expensive, scarce devices and jobs that need many at once, the default "place each pod where it fits" is not enough.

#### What a GPU scheduler must handle
- **Gang scheduling:** a 32-GPU job must start all its workers together. Starting 24 of them holds 24 idle GPUs and can deadlock two such jobs against each other.
- **Topology:** eight GPUs on one node behave differently from two on each of four nodes. Across nodes, jobs should stay under the same network switches where possible.
- **Fairness and priority:** quotas per team, borrowing of idle quota, and preemption of low priority work that checkpoints.
- **Fragmentation:** many one-GPU jobs spread thinly leave no whole node free for large jobs.

#### The tools
**Slurm** is the usual HPC scheduler: partitions, queues, `--gres=gpu:N`, fair-share and accounting. On **Kubernetes**, the default scheduler only counts `nvidia.com/gpu`; Kueue adds queueing and all-or-nothing admission, and Volcano provides a batch scheduler with gang support. Node labels and taints keep the right work on the right hardware.

#### Cluster networks
Training fabrics are separate from the service network: InfiniBand or RoCE with one NIC per GPU or per pair, wired so matching ranks share a switch (rail-optimised design). RoCE needs congestion control and, typically, priority flow control configured consistently end to end.""",
        diagram="""users -> queues (team quota, priority)
             |
        scheduler: gang + topology + fair share
             |
   +---------+----------+----------------+
 node01     node02     node03          node04
 8 GPUs     8 GPUs     8 GPUs          4 used, 4 free
   \\__________ rail switches (InfiniBand / RoCE) __________/
   separate: management network, storage network""",
        example="""**Why is a 16-GPU job stuck when 20 GPUs are free?** The free devices are 4 each on five nodes, and the job asks for 2 nodes with 8 GPUs. Counting free GPUs hides fragmentation. Options: let the scheduler pack small jobs onto fewer nodes, reserve some nodes for large jobs, or allow backfill so short jobs run in the gap while the large one's reservation approaches.

Illustrative output (not captured from a live system):

```bash
$ squeue -o "%.8i %.10j %.3t %.6D %r"
   JOBID       NAME  ST  NODES REASON
    1042   pretrain  PD      2 Resources
    1051     eval-a   R      1 None
$ sinfo -N -o "%N %T %G"
NODELIST STATE GRES
gpu01 mixed gpu:8
gpu02 mixed gpu:8
```

`PD` with reason `Resources` means waiting for hardware, not an error. `mixed` shows the nodes are partly allocated. Had the reason been a QOS or association limit, adding hardware would change nothing: the quota would be the constraint.""",
        commands="""sinfo -N -o "%N %T %G"                       # Slurm: node state and GPUs
squeue -o "%.8i %.10j %.3t %.6D %r"          # why jobs are pending
sbatch --nodes=2 --gres=gpu:8 --ntasks-per-node=8 train.sbatch   # request 16 GPUs on 2 nodes
scontrol show node gpu01                     # configured and allocated resources, drain reason
scontrol update nodename=gpu01 state=drain reason="xid 79"   # stop new work landing there
kubectl get clusterqueues,localqueues -A     # Kueue: queues and pending workloads
kubectl get workloads -A                     # Kueue: which jobs are admitted""",
        failures=(
            ("Two large jobs each run some workers and neither progresses", "Pods partly Running and partly Pending for both jobs", "Enable gang or all-or-nothing admission so a job starts completely or not at all"),
            ("Large jobs wait for days while small jobs keep starting", "Free GPUs per node over time and queue wait by job size", "Add reservations or backfill rules and pack small jobs together"),
            ("One team holds nearly all GPUs", "Allocation per account or namespace against agreed share", "Apply quotas with fair-share and priority-based preemption"),
            ("Multi-node job far slower than single node", "nccl-tests between the nodes and which NICs NCCL selected", "Fix fabric configuration and place the job under the same switches"),
        ),
        real="Quotas come from a capacity agreement between teams and are stored in Git as Slurm accounting settings or Kueue resources. Identity comes from the company directory or identity provider, so an account's queue follows its team. Ansible configures Slurm nodes, Terraform and GitOps manage Kubernetes queues, network engineers own the fabric and its switch configuration, and Prometheus plus accounting data report queue wait and utilisation per team. The hard discussions are organisational: preemption is only acceptable if jobs checkpoint, so the platform team publishes that requirement and tests it.",
        quiz=(
            ("What does gang scheduling guarantee?", "All workers of a job start together or none do", ("The job always runs on one node", "GPUs are shared between users", "Jobs never wait in a queue"), "Partial starts waste GPUs and can deadlock."),
            ("20 GPUs are free but a 2-node, 8-GPU-per-node job waits. Why?", "The free GPUs are scattered and no two nodes have 8 free", ("The scheduler counts only CPU cores", "Slurm cannot run multi-node jobs", "Free GPUs need a reboot first"), "This is fragmentation."),
            ("What must be true before low priority jobs can be preempted safely?", "They checkpoint and can resume", ("They run on CPU", "They use a single GPU", "They have no quota"), "Otherwise preemption destroys work."),
        ),
    ),
    _P + "09-ai-datacenter-and-capacity-planning": Entry(
        explain="""Capacity planning turns a demand for work into hardware, power, cooling, network, storage and money. Start from the workload, not from a server catalogue.

#### From demand to GPUs
For **inference**: measure the tokens per second one GPU sustains at your latency target, divide the peak demand by it, and add headroom and redundancy. For **training**: estimate GPU-hours from a short benchmark, then divide by the time available and a realistic utilisation.

#### From GPUs to the room
An 8-GPU server of the H100 class can draw around 10 kW, more than many whole racks were designed for. So the limit is often **power and cooling per rack**, not floor space. Electrical power becomes heat: 1 kW is about 3,412 BTU per hour. Dense racks move to rear-door heat exchangers or direct liquid cooling. Power is delivered on two feeds, and each feed must carry the full load alone if redundancy is the goal.

#### Supporting parts
Plan the training fabric (ports, optics, cables), a storage tier fast enough to feed data and absorb checkpoints, management network and BMCs, spare parts, and lead times that are often months for GPUs, transformers and switches.

#### About "state"
The key concept list for this module mentions Terraform state. State records what already exists; it does not tell you what you need. Capacity planning uses measured demand, the hardware inventory and facility limits, and only then hands the result to provisioning tools.""",
        diagram="""demand (tokens/s, GPU-hours)
   -> per-GPU throughput (benchmark)
   -> GPUs + headroom + spares
   -> servers (8 GPUs each)
   -> racks  <- limited by kW per rack and cooling
   -> network ports, storage bandwidth, facility power
   -> budget and lead time""",
        example="""**Inference for 3,000 output tokens per second at peak.** A benchmark at the latency target gives 450 tokens per second per GPU. That is 6.7, so 7 GPUs. Plan to run at no more than 70 percent of measured capacity: 7 / 0.7 = 10 GPUs. Then survive the loss of one 8-GPU server: two servers (16 GPUs) keep only 8 after a failure, which is short of 10. Three servers keep 16.

For power, assume 10 kW per server and a 17 kW rack limit: one server per rack. Three servers therefore need three rack positions, which also spreads the failure risk.

Illustrative output (not captured from a live system):

```bash
$ python3 -c 'import math; g=math.ceil(3000/450/0.7); print(g, math.ceil(g/8)+1)'
10 3
```

State the assumptions beside the answer: prompt and output lengths, the measured 450, the 70 percent ceiling and the one-server failure rule. When the product doubles its prompt length, rerun the benchmark instead of scaling the old number.""",
        commands="""nvidia-smi --query-gpu=power.draw,power.limit --format=csv      # measured draw against the GPU limit
ipmitool dcmi power reading                                     # whole-server power from the BMC, if supported
ipmitool sdr type temperature                                   # inlet and component temperatures
curl -s localhost:8000/metrics | grep generation_tokens         # token counters for demand trends (vLLM)
kubectl describe node <node> | grep -A8 'Allocated resources'   # requested GPUs against what exists
sinfo -o "%P %D %G %T"                                          # Slurm: nodes and GPUs by partition and state""",
        machine="nvidia-gpu-node-architecture",
        run=("nvidia-smi --query-gpu=index,name,memory.total --format=csv",),
        failures=(
            ("Servers arrive but cannot all be powered", "Rack power budget against measured server draw under load", "Plan racks from kilowatts and confirm with facilities before ordering"),
            ("GPUs idle while waiting for data", "Storage and network throughput during training steps", "Size storage and fabric with the GPUs rather than afterwards"),
            ("Capacity lost whenever one server is in repair", "Compare demand with capacity minus one server", "Add failure headroom or agree a documented degraded mode"),
            ("Forecast wrong within a quarter", "Actual token and GPU-hour trends against the plan", "Review the model monthly with measured data and reorder lead times"),
        ),
        real="Planning is a joint review: product owners bring demand forecasts, platform engineers benchmarks, facilities the power and cooling envelope, network and storage teams their port and throughput limits, and finance the buy-or-rent comparison. Cloud bursts are written as Terraform; on-premises nodes go through MAAS or similar and Ansible. Prometheus history supplies the utilisation trend that justifies the next purchase. The common errors are buying GPUs before the facility can host them, ignoring lead times for network optics, and planning on peak datasheet throughput instead of measured throughput at the latency target.",
        quiz=(
            ("What most often limits how many GPU servers fit in a rack?", "Power and cooling per rack", ("The number of rack units alone", "The length of the hostname", "The Kubernetes version"), "An 8-GPU server can draw around 10 kW."),
            ("Two servers of 8 GPUs serve a need for 10. What happens if one fails?", "Capacity falls below demand", ("Nothing, 16 is above 10", "The other server doubles its speed", "The GPUs move to the healthy server"), "Plan for the loss of a failure domain."),
            ("Which input should drive the GPU count for inference?", "Measured throughput per GPU at the latency target", ("The datasheet peak FLOPS", "The size of the Terraform state file", "The number of engineers"), "Only your own benchmark reflects your prompts and limits."),
        ),
    ),
    _P + "10-gpu-incident-response-and-rca": Entry(
        explain="""An incident is handled in two stages with different goals. **Response** restores service: confirm scope, stop the damage, move work away, tell people. **Root cause analysis (RCA)** happens afterwards and explains why it happened and what will prevent a repeat.

#### The first minutes
1. Scope: one GPU, one node, one rack or everything? Scope points at the layer.
2. Recent change: driver, firmware, kernel, image, model, network or facility work.
3. Preserve evidence before rebooting: kernel log, `nvidia-bug-report.sh` (or the AMD equivalents, dmesg and amd-smi output), BMC event log, job logs.
4. Contain: cordon or drain so the scheduler stops sending work there.
5. Restore: restart jobs from checkpoints on healthy hardware.

#### Reading the clues
NVIDIA Xid codes in the kernel log narrow the class: 13 and 31 are commonly application memory faults, 48 an uncorrectable ECC error, 63 and 64 row remapping events, 74 NVLink, 79 the GPU has fallen off the bus, 94 and 95 contained and uncontained memory errors. Check NVIDIA's Xid documentation for the recommended action.

#### A useful RCA
It is blameless and factual: a timeline with timestamps, impact in users and GPU-hours, the trigger, the underlying cause, why detection took as long as it did, and actions with owners and dates. "Rebooted and it went away" is mitigation, not a root cause; record it as unexplained and say what evidence you will collect next time.""",
        diagram="""alert -> scope -> capture evidence -> cordon/drain -> restore jobs -> communicate
                                                          |
                                                          v
                      timeline -> cause -> actions (owner, date) -> verify""",
        example="""**A training job fails at 03:10.** One node reports a fault, the other three are healthy. No change was made that day.

Illustrative output (not captured from a live system):

```bash
$ sudo dmesg -T | grep -i xid
[Tue Dec 29 03:10:04 2026] NVRM: Xid (PCI:0000:3b:00): 79, pid=8812, GPU has fallen off the bus.
```

Xid 79 names one PCI address. Capture the bug report, note that the device no longer appears in `nvidia-smi`, drain the node and restart the job from the 02:45 checkpoint on a spare: 25 minutes of work is lost. The BMC log shows a power warning on that slot at 03:09. The RCA then states the trigger (power fault on one slot), the gap (no alert on BMC power events), and actions: replace the part under warranty, forward BMC events into alerting, and add the slot history to the node record. After repair, run `dcgmi diag -r 3` before uncordoning.""",
        commands="""sudo dmesg -T | grep -i -E 'xid|nvrm|amdgpu'       # driver faults with time and PCI address
sudo nvidia-bug-report.sh                          # evidence bundle, before any reboot
ipmitool sel elist                                 # BMC events: power, thermal, PCIe errors
journalctl -k --since "2026-12-29 03:00" --until "2026-12-29 03:20"   # kernel log around the event
kubectl cordon <node>                              # no new pods
kubectl drain <node> --ignore-daemonsets --delete-emptydir-data   # move work off
sudo dcgmi diag -r 3                               # validate before returning to service""",
        machine="nvidia-hardware-inventory",
        run=("lspci", "nvidia-smi nvlink -s"),
        failures=(
            ("The fault cannot be explained after a reboot", "Check whether logs and a bug report were captured first", "Make evidence capture a required runbook step before rebooting"),
            ("A repaired node fails again within days", "Fault history by serial number and slot", "Keep it cordoned and replace the component that follows the fault"),
            ("Jobs keep landing on the broken node", "Node schedulable status and recent placements", "Cordon or drain it automatically when a fatal condition fires"),
            ("The same incident recurs across the team", "Look for RCA actions with no owner or not done", "Give every action an owner and date and review them until closed"),
        ),
        real="Alertmanager pages on-call and opens an incident record; automation cordons the node for fatal Xids and attaches the bug report. The vendor case needs serial numbers from the inventory system and firmware versions from the version matrix. Communication matters as much as diagnosis: users want to know which jobs were affected, from which checkpoint they can resume and when capacity returns. Follow-up actions turn into changes in other tools: a new Prometheus rule, an Ansible hardening step, a Terraform spare node, or a CI test. Reviewing incidents quarterly shows patterns by hardware batch or rack that no single ticket reveals.",
        quiz=(
            ("What should be done before rebooting a failed GPU node?", "Capture the kernel log and vendor bug report", ("Delete old job logs", "Upgrade the driver", "Disable alerts for the fleet"), "A reboot can erase the state needed to explain the fault."),
            ("Which statement is a root cause rather than a mitigation?", "A failing power feed to one slot dropped the GPU off the bus", ("The node was rebooted", "The job was restarted", "On-call was paged"), "A cause explains why; the others are responses."),
            ("Why is the review blameless?", "People report facts fully when they are not punished for them", ("Nobody can make mistakes with GPUs", "Vendors require it for warranty", "It removes the need for actions"), "The aim is to fix the system."),
        ),
    ),
}
