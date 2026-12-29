"""AI infrastructure engineering (five tutorials)."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "ai-infra-gpu-fundamentals": Entry(
        explain="""Choosing an accelerator comes down to three limits: does the work fit in memory, how fast can memory be read, and how much arithmetic can be done. Frameworks hide the hardware until one of these limits is hit, and then the error message rarely says which one.

Precision changes all three. FP32 uses 4 bytes per value; FP16 and BF16 use 2. BF16 keeps the range of FP32 with less precision, so it usually trains without loss scaling; FP16 has a narrower range and usually needs it.""",
        diagram="""capacity  : weights + KV cache or gradients + buffers  <= GPU memory
bandwidth : bytes read per step / memory bandwidth      = lower bound on step time
compute   : operations per step / achieved FLOPS        = the other lower bound""",
        example="""Serving a 13 billion parameter model in BF16 needs about 26 GB for weights. A 24 GB GPU cannot hold it. The choices are an 8-bit version (about 13 GB plus overhead), two GPUs with tensor parallelism, or a larger card. Quantisation must be checked against your own quality tests; splitting adds interconnect traffic on every token.""",
        commands="""nvidia-smi --query-gpu=name,memory.total,memory.used --format=csv
python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_count())" """,
        machine="ai-infrastructure-architecture",
        run=("nvidia-smi -L", "systemctl status kubelet"),
        failures=(
            ("Out of memory while loading a model", "Parameters x bytes per value against free memory", "Lower precision, quantise, or split across GPUs"),
            ("Another process already holds memory", "nvidia-smi process list", "Stop it or schedule on a free GPU"),
            ("FP16 training diverges", "Loss and gradient norms", "Use BF16 where supported, or enable loss scaling"),
        ),
        real="Hardware requests are approved on a sizing sheet like this one: model size, precision, concurrency, then the number and type of GPUs.",
        quiz=(
            ("How many bytes per value do BF16 and FP16 use?", "2", ("1", "4", "8"), "Both are 16-bit formats."),
            ("Why does BF16 usually need no loss scaling?", "It has the same exponent range as FP32", ("It is 32-bit", "It skips the backward pass", "It runs on the CPU"), "It trades mantissa bits for range."),
            ("A 13 billion parameter BF16 model needs about how much for weights?", "26 GB", ("13 GB", "52 GB", "6 GB"), "Parameters times two bytes."),
        ),
    ),
    "ai-infra-cuda-rocm": Entry(
        explain="""CUDA is NVIDIA's platform; ROCm is AMD's, and its HIP interface mirrors CUDA closely enough that much code can be translated. Frameworks hide most of the difference: a ROCm build of PyTorch still uses the `torch.cuda` names. What does not transfer are the drivers, container runtime setup, monitoring tools and some custom kernels.

On Linux, AMD compute access goes through `/dev/kfd` and `/dev/dri/render*`, so users and containers need permission on those devices, normally through the `render` and `video` groups.""",
        diagram="""framework (PyTorch, JAX)
   |                         |
CUDA runtime + cuBLAS/NCCL   ROCm: HIP + rocBLAS/RCCL
NVIDIA driver                amdgpu kernel driver
NVIDIA GPU                   AMD Instinct GPU""",
        example="""`torch.cuda.is_available()` returns False on an AMD node although `rocm-smi` lists the GPUs. Two checks solve most cases: the installed wheel must be a ROCm build (`torch.version.hip` is set, not None), and the account must be able to open the device files (`id` shows `render` and `video`). A plain CUDA wheel installed by a later `pip install` is a frequent cause of the first.""",
        commands="""rocminfo | grep -E 'Name|Marketing'    # agents ROCm can see
amd-smi list                           # or rocm-smi on older releases
id                                     # render and video groups
docker run --rm --device=/dev/kfd --device=/dev/dri --group-add video rocm/pytorch:latest python -c "import torch; print(torch.cuda.is_available(), torch.version.hip)" """,
        machine="amd-rocm-node-architecture",
        run=("amd-smi list", "dkms status"),
        failures=(
            ("Permission denied opening /dev/kfd", "ls -l /dev/kfd and id", "Add the user to render and video, then log in again"),
            ("Framework sees no GPU on either vendor", "Which build of the framework is installed", "Install the CUDA or ROCm build that matches the hardware"),
            ("Custom CUDA kernel fails on ROCm", "Build log from HIP translation", "Port the unsupported calls or use the library equivalent"),
        ),
        real="Mixed fleets publish one base image per vendor and test them separately; one image that claims to serve both is hard to keep working.",
        quiz=(
            ("Which interface lets CUDA-like code run on AMD GPUs?", "HIP", ("CUDNN", "NVML", "Triton"), "HIP is ROCm's C++ interface."),
            ("Which device file is central to ROCm compute access?", "/dev/kfd", ("/dev/sda", "/dev/null", "/dev/nvidia0"), "Containers must be given it."),
            ("How do you tell a PyTorch build is for ROCm?", "torch.version.hip is set", ("torch.version.cuda is newest", "nvidia-smi works", "The wheel is larger"), "CUDA builds leave it as None."),
        ),
    ),
    "ai-infra-multi-gpu-clusters": Entry(
        explain="""Inside a node, GPUs talk over NVLink or PCIe. Between nodes they use InfiniBand or RoCE with RDMA, so data moves from one GPU's memory to another's without passing through the host CPU's copies. NCCL (or RCCL) implements the collectives, such as all-reduce, that distributed training repeats every step.

A collective is only as fast as its slowest participant. One degraded cable or one GPU that is throttling slows the whole job, which is why cluster debugging is largely a search for the odd one out.""",
        diagram="""node 1: GPUs ==NVLink== GPUs        node 2: GPUs ==NVLink== GPUs
          |  one NIC per GPU group             |
          +------- leaf switches --- spine switches -------+
                 (scheduler and storage use their own networks)""",
        example="""A 16-node job is 30 percent slower than last week. Run the collective benchmark on halves of the allocation: the slow half is halved again until one node pair remains. `perfquery` on that path shows growing symbol errors on one port. Replacing the cable restores the speed. No code changed, and nothing had failed outright.""",
        commands="""ibstat                       # port state should be Active and LinkUp, at the expected rate
perfquery                    # error counters for a port
# bandwidth between two hosts: start the first on the server, the second on the client
ib_write_bw
ib_write_bw <server-host>
# Slurm: what is free and a job asking for GPUs
sinfo -o "%N %G %t"
srun --nodes=2 --ntasks-per-node=8 --gres=gpu:8 --pty hostname
NCCL_DEBUG=INFO python train.py   # shows which network and interfaces NCCL picked""",
        failures=(
            ("Job hangs in the first collective", "NCCL_DEBUG=INFO; every rank started; firewall and interface choice", "Set NCCL_SOCKET_IFNAME to the right interface and open the path"),
            ("NCCL falls back to TCP sockets", "NCCL log lines naming the transport", "Fix the RDMA devices or container access to them"),
            ("One node drags the job", "Per-node step time, port error counters, GPU clocks", "Drain the node and repair link or cooling"),
        ),
        real="Schedulers keep checkpoints frequent and restarts automatic, because on a large job some component will fail during a long run.",
        quiz=(
            ("What does RDMA avoid?", "Copies through the host CPU and kernel on each transfer", ("The need for switches", "Checkpointing", "Power use"), "The network card reads and writes memory directly."),
            ("Which library performs GPU collectives on NVIDIA?", "NCCL", ("NVML", "cuDNN", "Triton"), "RCCL is the AMD counterpart."),
            ("How do you find one slow node among many?", "Split the set and benchmark the halves", ("Reboot everything", "Lower the batch size", "Disable NVLink"), "Bisection narrows it in a few steps."),
        ),
    ),
    "ai-infra-vllm-triton": Entry(
        explain="""An inference server turns a model into a network service. **vLLM** specialises in large language models: paged KV-cache management and continuous batching let many requests share a GPU. **Triton Inference Server** hosts models from several frameworks behind one HTTP and gRPC interface, with a model repository, dynamic batching and metrics. They can be combined: Triton can use a TensorRT-LLM or vLLM backend.

A production service also needs a load balancer, health checks that fail when the model cannot answer, limits on request size, and capacity that survives losing a replica.""",
        diagram="""clients -> load balancer -> replica 1 (server + GPU)
                        \\-> replica 2 (server + GPU)
          metrics from each replica -> Prometheus -> alerts""",
        example="""A Triton model repository holds one directory per model, a `config.pbtxt` describing inputs, outputs and batching, and numbered version directories. Publishing version 2 next to version 1 lets the server load the new one without overwriting the old, and rolling back is a configuration change rather than a file copy.""",
        commands="""tritonserver --model-repository=/models      # HTTP 8000, gRPC 8001, metrics 8002 by default
curl -s localhost:8000/v2/health/ready -o /dev/null -w '%{http_code}\\n'
vllm serve <model> --max-model-len 4096
curl -s localhost:8000/v1/models""",
        failures=(
            ("Model stays UNAVAILABLE in Triton", "Server log for that model; directory layout and config.pbtxt", "Correct the version directory, names, shapes or types"),
            ("Health check passes but requests fail", "What the check actually calls", "Check readiness of the model, not just the process"),
            ("Throughput far below a benchmark", "Batching settings and request concurrency", "Enable batching and load-test with realistic prompt lengths"),
        ),
        real="Releases send a small share of traffic to the new model first and compare latency, errors and answer quality before switching.",
        quiz=(
            ("What does vLLM manage in pages to fit more requests?", "The KV cache", ("The model weights on disk", "DNS records", "Container images"), "Paging reduces wasted memory per request."),
            ("Where does Triton look for models?", "A model repository directory", ("The system PATH", "A Git remote only", "/etc/models.conf"), "Each model has a config and versions."),
            ("A useful readiness check should", "Fail when the model cannot serve", ("Only check the port is open", "Always succeed", "Restart the server"), "Traffic should go only to replicas that can answer."),
        ),
    ),
    "ai-infra-datacenter-design": Entry(
        explain="""AI racks are limited by power and heat long before floor space. Almost all electrical power drawn becomes heat that must be removed. Air cooling works to a certain rack density; beyond it, rear-door heat exchangers or direct-to-chip liquid cooling are used.

Design from the server's measured or nameplate maximum, then add the network, storage and management equipment. Redundant feeds (A and B) must each be able to carry the load alone, or the redundancy is only on paper.""",
        diagram="""utility -> UPS -> PDU A -> server power supplies <- PDU B <- UPS <- utility
cold aisle -> servers -> hot aisle -> cooling units / liquid loop""",
        example="""Assume, for the arithmetic only, a server with a 10 kW maximum and a rack with two 17.3 kW power feeds in an A+B pair. Redundancy means one feed must carry everything, so the rack budget is 17.3 kW, not 34.6 kW: one such server, with room for switches, not three. Heat is 10,000 W x 3.412 = 34,120 BTU/h, and with a 20 degrees F temperature rise the airflow needed is about 3.16 x 10,000 / 20 = 1,580 CFM. Replace the assumed figures with the vendor's data for real equipment.""",
        commands="""# actual power draw reported by the management controller, where supported
ipmitool dcmi power reading
ipmitool sdr type Temperature
nvidia-smi --query-gpu=index,power.draw,power.limit,temperature.gpu --format=csv""",
        failures=(
            ("Breaker trips when a large job starts", "PDU load history against the per-feed limit", "Spread servers, raise feed capacity or set GPU power limits"),
            ("GPUs throttle only at the top of the rack", "Inlet temperatures by position", "Fit blanking panels, seal gaps and fix aisle containment"),
            ("One feed lost and servers shut down", "Whether each feed could carry the full load", "Rebalance so A+B redundancy is real"),
        ),
        real="Facility lead times for power and cooling are often longer than server delivery, so capacity planning starts with them.",
        quiz=(
            ("With A+B power feeds, the usable rack budget is", "What a single feed can carry", ("The sum of both", "Half of one feed", "Unlimited"), "Either feed must be able to take the whole load."),
            ("Where does nearly all server power end up?", "As heat to be removed", ("Stored in the GPU", "Sent back to the utility", "In the network"), "Cooling must match power."),
            ("Hot spots at the top of a rack usually point to", "Recirculating hot air", ("A software bug", "Too much disk", "DNS"), "Blanking panels and containment stop recirculation."),
        ),
    ),
}
