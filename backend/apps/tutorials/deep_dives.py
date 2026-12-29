"""Extra reading for the thinnest of the most used tutorials.

Appended to a tutorial's first section by the seeder, so section numbers (and saved
read progress) do not move. Concepts and symptoms only: no commands, which are
authored and checked alongside the lab machines.
"""


def _dive(intro, head, rows, tip, questions):
    lines = ["### Go deeper", "", intro, "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    lines += ["", f"> [!TIP] {tip}", "", "**Check yourself**", ""]
    lines += [f"{n}. {q}" for n, q in enumerate(questions, 1)]
    return "\n".join(lines)


DEEP_DIVES = {
    "k8s-prod-architecture": _dive(
        "Think of a cluster as one database (etcd) surrounded by loops. Each controller reads what you asked for, compares it with what exists, and takes one step to close the gap. Nothing is a one-off command, which is why a deleted pod comes back and why a manual fix on a node gets undone.",
        ["Component", "Job", "If it stops"],
        [["API server", "the only door to cluster state", "nothing can be read or changed; running pods keep running"],
         ["etcd", "stores every object; needs a majority of members", "the API turns read-only or fails once quorum is lost"],
         ["Scheduler", "assigns pending pods to nodes", "new pods stay Pending"],
         ["Controller manager", "creates and repairs objects", "replicas are not replaced"],
         ["Kubelet", "runs the pods on one node", "the node goes NotReady and its pods are eventually evicted"]],
        "Run an odd number of etcd members. Three survive one failure and five survive two; four survive only one, the same as three.",
        ["The API server is down. Do existing containers stop?", "Why can a pod stay Pending on a cluster with idle CPU?", "What would you upgrade first, the control plane or the workers, and why?"]),
    "k8s-prod-networking-storage": _dive(
        "Two promises drive the design. Every pod gets its own IP and can reach every other pod without address translation, and a Service gives a changing set of pods one stable name. Storage follows the same split: a claim says what you need, and a storage class decides how it is made.",
        ["Object", "Answers", "Common mistake"],
        [["Service", "how do I reach these pods?", "selector does not match the pod labels, so there are no endpoints"],
         ["Ingress", "which host and path go where?", "created without an ingress controller to act on it"],
         ["NetworkPolicy", "who may talk to these pods?", "assuming it works when the network plugin does not enforce it"],
         ["PersistentVolumeClaim", "how much storage, what access?", "asking for shared write access from block storage that offers one node"],
         ["StorageClass", "which driver and what reclaim rule?", "leaving Delete on data you meant to keep"]],
        "When a Service does not answer, look at its endpoints first. An empty list points at labels or readiness, not at the network.",
        ["What does an empty endpoints list tell you?", "Why does an allow-nothing egress policy often break name lookups?", "When would you choose Retain over Delete?"]),
    "k8s-prod-security": _dive(
        "Security is layered around one question asked at each step: who is asking, may they do it, and is what they ask for safe? Authentication, then authorisation, then admission answer it in that order.",
        ["Layer", "Controls", "Weak spot to look for"],
        [["RBAC", "verbs on resources", "wildcard rules and cluster-wide bindings for one application"],
         ["Admission", "what objects may look like", "a policy left in warn or audit mode"],
         ["Pod security", "privileges of containers", "privileged pods, host paths, running as root"],
         ["Secrets", "sensitive values", "base64 is encoding, not encryption; enable encryption at rest"],
         ["Images", "what code runs", "mutable tags and unscanned, unsigned images"]],
        "Permission to create pods in a namespace is close to permission to read that namespace's secrets, because a pod can mount them.",
        ["What is the difference between a Role and a ClusterRole binding?", "Why pin an image by digest?", "Which request stage would reject a privileged pod?"]),
    "k8s-prod-gpu-scheduling": _dive(
        "A GPU is an extended resource. The device plugin tells the kubelet how many a node has, and the scheduler counts whole units: it cannot give half of one unless you partition or share the device on purpose.",
        ["Sharing method", "Isolation", "Good for"],
        [["Whole GPU", "complete", "training and large models"],
         ["MIG partition", "memory and compute separated in hardware", "several steady inference services"],
         ["Time-slicing", "none for memory", "development and light, bursty work"],
         ["MPS", "partial", "cooperating processes of one team"]],
        "GPU requests and limits must match. Taint GPU nodes so ordinary pods do not fill them up and leave the accelerators idle.",
        ["Why does a pod asking for one GPU stay Pending on a node with eight?", "Which sharing method protects one tenant's memory from another?", "What does the device plugin report?"]),
    "ai-infra-gpu-fundamentals": _dive(
        "Performance is decided by whether the GPU is waiting for arithmetic or for memory. Training large layers is usually limited by compute; generating text one token at a time is usually limited by how fast weights can be read from memory.",
        ["Resource", "Limits", "Symptom when short"],
        [["Memory capacity", "model and batch size", "out of memory errors"],
         ["Memory bandwidth", "token generation speed", "low power draw while busy"],
         ["Compute", "training step time", "high utilisation and high power"],
         ["Interconnect", "multi-GPU scaling", "adding GPUs barely helps"],
         ["Input pipeline", "keeping the GPU fed", "utilisation rises and falls in waves"]],
        "A rough size for model weights is parameters times bytes per parameter: 2 for 16-bit, 1 for 8-bit. Activations, caches and optimiser state come on top.",
        ["How much memory do 7 billion 16-bit weights need?", "Why can utilisation read 100 percent while the GPU does little useful work?", "Which limit does a slow data loader hit?"]),
    "ai-infra-cuda-rocm": _dive(
        "The stack has a strict order: kernel driver, then the user-space toolkit, then the libraries your framework was built against. A newer driver can usually run older toolkits; the reverse fails.",
        ["Layer", "NVIDIA", "AMD"],
        [["Kernel driver", "nvidia kernel module", "amdgpu"],
         ["Compute platform", "CUDA", "ROCm"],
         ["Collective communication", "NCCL", "RCCL"],
         ["Fleet monitoring", "DCGM", "AMD SMI and the metrics exporter"],
         ["Containers", "NVIDIA Container Toolkit", "device files passed into the container"]],
        "A container brings its own toolkit libraries but always uses the host's kernel driver, so check the host first.",
        ["A framework reports no GPU although the management tool sees it. Which layers would you compare?", "What must the host provide for a GPU container?", "What breaks after a kernel upgrade if the driver module was not rebuilt?"]),
    "ai-infra-multi-gpu-clusters": _dive(
        "Every training step ends with the workers agreeing on new weights. That exchange runs at the speed of the slowest link, so topology matters as much as GPU count.",
        ["Path", "Connects", "Watch for"],
        [["NVLink and NVSwitch", "GPUs inside a node or rack", "Fabric Manager not running on switched systems"],
         ["PCIe", "GPUs, NICs and CPU", "links negotiated at reduced width or speed"],
         ["InfiniBand", "nodes, lossless by design", "no subnet manager, or flapping ports"],
         ["RoCE", "nodes over Ethernet", "congestion and flow control misconfigured"]],
        "A hang in collective communication is often one slow or failed rank. Find the rank that stopped before tuning the library.",
        ["Why does one bad cable slow the whole job?", "What is the difference between data and model parallelism?", "Why place a NIC near its GPU?"]),
    "ai-infra-vllm-triton": _dive(
        "Serving is a trade between how long one user waits and how many users share the hardware. The key-value cache holds what the model has already read, and its memory is what caps concurrency.",
        ["Metric", "Means", "Usually improved by"],
        [["Time to first token", "how long before an answer starts", "shorter queues and prompts, prefix caching"],
         ["Time per output token", "speed of the stream", "smaller batches, quantisation, faster memory"],
         ["Throughput", "tokens per second for everyone", "continuous batching"],
         ["Memory headroom", "requests that fit at once", "paged caches, shorter context limits"]],
        "Set service targets on percentiles, not averages. A good average can hide a few users who wait a very long time.",
        ["Why does a longer context reduce concurrency?", "What does continuous batching change compared with fixed batches?", "Which metric would you watch for a chat product?"]),
    "ai-infra-datacenter-design": _dive(
        "Accelerator racks are limited by power and heat long before they run out of space. Start from kilowatts per rack and work backwards to how many servers fit.",
        ["Constraint", "Question to ask", "If ignored"],
        [["Power", "what does a full rack draw at peak, on each feed?", "breakers trip or power is capped"],
         ["Cooling", "can this room remove that heat as air, or is liquid needed?", "thermal throttling"],
         ["Fabric", "how many links per node and what oversubscription?", "GPUs wait for the network"],
         ["Weight and space", "can the floor and rack take it?", "late redesign"],
         ["Spares", "what fails most and how fast is it replaced?", "long outages"]],
        "Redundant feeds only help if either one can carry the whole load on its own.",
        ["Why is average power a poor basis for breaker sizing?", "What changes when you move from air to liquid cooling?", "What does a 2:1 oversubscribed fabric mean?"]),
    "gpu-dc-nvidia-drivers": _dive(
        "Treat the driver as part of a tested set: kernel, driver, firmware, Fabric Manager and container toolkit. Move the set together, one group of nodes at a time.",
        ["Change", "Risk", "Safety net"],
        [["Kernel upgrade", "module not rebuilt, GPUs disappear", "verify on one node, keep the old kernel bootable"],
         ["Driver upgrade", "running jobs fail", "drain the node first"],
         ["Fabric Manager mismatch", "it refuses to start and jobs cannot use NVLink", "keep its version equal to the driver"],
         ["Firmware update", "node needs a power cycle", "staged rollout and a rollback plan"]],
        "Drain, change, validate, then return the node. A node that was never validated will fail under someone's job.",
        ["Why must Fabric Manager match the driver?", "What does draining protect?", "What would your validation check before returning a node?"]),
    "gpu-dc-thermal-throttling": _dive(
        "A throttled GPU does not fail; it quietly lowers its clocks. In a synchronous job the hottest GPU sets the pace for all of them.",
        ["Reading", "Suggests", "Look at"],
        [["One GPU hot", "local problem", "seating, heatsink or cold plate, that slot's airflow"],
         ["All GPUs in a node hot", "node cooling", "fans, filters, coolant flow"],
         ["Whole rack hot", "room problem", "inlet temperature, blanking panels, containment"],
         ["Power capped, temperature normal", "power limit", "configured limit and supply health"]],
        "Record the clock-limit reason along with temperature. It separates a thermal problem from a power problem at once.",
        ["Why does one slow GPU slow a distributed job?", "What would a rising inlet temperature tell you?", "When is a power limit a reasonable mitigation?"]),
    "gpu-dc-monitoring": _dive(
        "Watch three things: is the GPU healthy, is it being used, and are users getting what they were promised. Alert on the first and third; report on the second.",
        ["Signal", "Why it matters", "Alert when"],
        [["Driver error events", "hardware or software faults", "a new serious event appears"],
         ["Uncorrected memory errors", "data may be wrong", "the count increases"],
         ["Temperature and throttle reason", "lost performance", "sustained, not a single spike"],
         ["Utilisation and power", "idle or stuck jobs", "allocated but idle for a long time"],
         ["Job or request latency", "what users feel", "the service target is at risk"]],
        "Every alert needs an owner and a first action. An alert nobody acts on trains people to ignore the rest.",
        ["Why is utilisation alone a weak health signal?", "Which alert would you page for at night?", "What label would let you find the node and GPU quickly?"]),
    "gpu-dc-incident-response": _dive(
        "Restore service first, keep the evidence, then find the cause. Draining a suspect node does both: users move away and its state stays for you to read.",
        ["Observation", "Likely area", "First move"],
        [["GPU fell off the bus", "PCIe, power or hardware", "drain, collect logs, power cycle"],
         ["Uncorrected memory error", "GPU memory", "drain, reset, follow the vendor's return rules"],
         ["Application memory fault event", "often the application", "check the job before blaming hardware"],
         ["Collective hang", "one rank, link or node", "find the last rank to report"],
         ["Many nodes at once", "shared cause", "look at the last change, fabric and power"]],
        "Collect the vendor bug report before rebooting. A reboot can erase what support will ask for.",
        ["Why drain before investigating?", "What makes a shared cause more likely?", "What belongs in the post-incident review?"]),
    "gpu-nvidia-zero-to-hero": _dive(
        "A GPU server is a chain: firmware finds the card on PCIe, the kernel loads a driver, user-space libraries talk to it and your framework uses them. Troubleshooting is walking the chain until a link is missing.",
        ["If this is missing", "Then look at"],
        [["Card not listed on PCIe", "seating, power cables, firmware settings"],
         ["Listed but no driver", "module load errors, Secure Boot, kernel headers"],
         ["Driver but framework sees none", "toolkit and framework version match, container setup"],
         ["Seen but slow", "temperature, power limit, link width, data loading"]],
        "Always work from the bottom of the chain upwards. Reinstalling a framework cannot fix a card the system never detected.",
        ["Which link would Secure Boot break?", "Why check PCIe width on a slow node?", "What changes on an AMD system?"]),
    "nvidia-amd-gpu-troubleshooting": _dive(
        "The method is the same for both vendors even though the tool names differ: identify, reproduce, narrow down, change one thing, confirm.",
        ["Step", "Ask", "Evidence"],
        [["Identify", "which GPU in which node?", "serial number and bus address, not only the index"],
         ["Reproduce", "does it follow the job or the hardware?", "the same job on another node"],
         ["Narrow", "driver, firmware, link or thermal?", "kernel log and management tool"],
         ["Confirm", "is it really fixed?", "a stress run plus a period under real load"]],
        "GPU index numbers can change after a reboot. Record the bus address when you report a fault.",
        ["How do you tell an application bug from a failing GPU?", "Why change one thing at a time?", "What would you attach to a vendor case?"]),
    "baremetal-bios-uefi-fundamentals": _dive(
        "Firmware settings are invisible to the operating system until something goes wrong. Keep one approved profile per server model and compare machines against it.",
        ["Setting", "Affects", "Wrong value shows as"],
        [["Boot mode", "UEFI or legacy", "installed system will not boot"],
         ["Boot order", "disk or network first", "reinstall loops or no provisioning"],
         ["Virtualisation and IOMMU", "VMs and device passthrough", "hypervisor or passthrough fails"],
         ["Above 4G decoding", "large device memory", "some accelerators are not initialised"],
         ["Power profile", "performance and latency", "slower than identical servers"]],
        "When one server of a batch behaves differently, compare firmware versions and settings before the operating system.",
        ["What happens if the boot mode changes after installation?", "Why standardise firmware versions?", "Which setting matters for device passthrough?"]),
    "baremetal-pxe-ipxe-boot": _dive(
        "Network boot is a relay race: the firmware asks DHCP for an address and a file, fetches a small boot program, which fetches a kernel and initial filesystem. Find the last runner that received the baton.",
        ["You see", "Stage that failed", "Check"],
        [["No address offered", "DHCP", "VLAN, relay, address pool, cabling"],
         ["Address but no file", "boot server or filename", "next-server and filename for this architecture"],
         ["Download stalls", "file transfer", "firewall, MTU, server path"],
         ["Boot program loops", "chainloading", "serve a different script once iPXE is running"],
         ["Kernel starts then stops", "initial filesystem or parameters", "kernel command line and drivers"]],
        "UEFI and legacy firmware need different boot files. Offering the wrong one looks like a silent failure.",
        ["Why is a DHCP relay needed across subnets?", "What causes an iPXE loop?", "Which log would show the request arriving?"]),
    "baremetal-maas-architecture": _dive(
        "The region controller holds the data and the API; rack controllers sit next to the machines and serve DHCP and images. A machine's state tells you which stage owns the problem.",
        ["State", "Meaning", "If stuck"],
        [["New", "discovered, not yet tested", "check power settings"],
         ["Commissioning", "inventory and tests run", "network boot or a failing test"],
         ["Ready", "free to allocate", "no action"],
         ["Deploying", "image being installed", "image sync, storage layout, first-boot scripts"],
         ["Broken", "marked unusable", "repair, then mark fixed"]],
        "Two DHCP servers on one segment cause intermittent failures that are hard to read. Make sure only one answers.",
        ["Which component serves DHCP to the machines?", "What does commissioning learn?", "Why does power control matter so much here?"]),
    "baremetal-ipmi-bmc-management": _dive(
        "The management controller is a small computer of its own, powered whenever the server has mains. That makes it your way in when the operating system is dead, and an attractive target.",
        ["Practice", "Reason"],
        [["Separate management network", "the controller must not face users"],
         ["Change default credentials", "they are widely known"],
         ["Prefer Redfish over older IPMI", "modern, encrypted and scriptable"],
         ["Keep firmware current", "controllers have had serious flaws"],
         ["Forward the event log", "it records hardware faults the operating system misses"]],
        "Read the hardware event log early. A failed fan or memory module is often written there before anything else notices.",
        ["Why does the controller work while the server is off?", "What can you do with remote console and virtual media?", "Who should reach the management network?"]),
    "baremetal-production-operations": _dive(
        "At fleet scale hardware failure is routine. The goal is a loop that detects, isolates, repairs and returns a server without heroics.",
        ["Stage", "Done when"],
        [["Detect", "an alert names the server and part"],
         ["Isolate", "workloads are moved and the node cannot take more"],
         ["Repair", "the part is replaced and the change recorded"],
         ["Validate", "inventory, firmware and a burn-in pass"],
         ["Return", "the node is back in the pool and monitored"]],
        "If a machine returns to the pool without validation, the next failure report will come from a user.",
        ["What should an asset record hold?", "Why automate isolation before repair?", "When is replacing the whole server cheaper than diagnosing it?"]),
}


def with_deep_dive(slug, sections):
    """The sections with this tutorial's extra reading appended to the first body."""
    extra = DEEP_DIVES.get(slug)
    if not extra or not sections:
        return sections
    heading, body, *rest = sections[0]
    return [(heading, f"{body}\n\n{extra}" if body else extra, *rest), *sections[1:]]
