"""GPU datacenter operations and the two GPU guides."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "gpu-dc-nvidia-drivers": Entry(
        explain="""On a fleet the driver is a managed artefact: one approved version per hardware generation, installed the same way everywhere, recorded per node. Choose a production or long-term-support branch for servers, check the release notes for your GPU and kernel, and keep the fabric manager (on NVSwitch systems) at the same version as the driver.

Persistence: without a client holding the GPU open, the driver may de-initialise it, which slows the next start and drops settings such as power limits. The `nvidia-persistenced` daemon is the supported way to prevent that.""",
        example="""After an upgrade, jobs on an NVSwitch server fail at start while `nvidia-smi` looks normal. The fabric manager package was not upgraded with the driver, so it refuses to start. `systemctl status nvidia-fabricmanager` shows the version mismatch; installing the matching package and restarting the service fixes it.""",
        commands="""cat /proc/driver/nvidia/version
systemctl status nvidia-persistenced nvidia-fabricmanager
apt-mark showhold                       # Debian and Ubuntu: packages pinned on purpose
nvidia-smi --query-gpu=index,driver_version,persistence_mode --format=csv""",
        machine="nvidia-driver-qualification",
        run=("nvidia-smi", "dcgmi diag -r 1"),
        failures=(
            ("CUDA jobs fail on NVSwitch hosts after an upgrade", "Fabric manager status and version", "Install the fabric manager matching the driver"),
            ("Power limit resets after idle or reboot", "Persistence daemon and whether the limit is applied at boot", "Run the daemon and apply settings from a boot service"),
            ("Module will not load with Secure Boot", "mokutil --sb-state and dmesg", "Use signed packages or enrol the signing key"),
        ),
        real="The node inventory records driver, firmware and fabric manager versions so that drift shows up as a report, not as a failed job.",
        quiz=(
            ("Which component must match the driver version on NVSwitch systems?", "Fabric manager", ("Docker", "Python", "The BMC firmware"), "A mismatch stops GPU workloads."),
            ("What keeps the driver initialised when no job is running?", "nvidia-persistenced", ("cron", "dkms", "nvcc"), "It holds the device state."),
            ("Why hold driver packages?", "So routine patching does not change the tested version", ("To save disk", "To hide them", "To speed up boot"), "Upgrades happen deliberately."),
        ),
    ),
    "gpu-dc-thermal-throttling": Entry(
        explain="""A GPU lowers its clocks to stay within temperature and power limits. A **power cap** slowdown under full load can be normal; a **thermal** slowdown means heat is not leaving the card. The card reports which, so read the reason before acting.

The path for heat is die, heatsink or cold plate, then air or coolant, then the room. Check it from the outside in: inlet temperature, fans or coolant flow, dust and blockages, then the card itself.""",
        example="""Two servers run the same job; one is 20 percent slower. Its GPUs report thermal slowdown and the BMC shows one failed fan. The other fans run at full speed but cannot make up the airflow. Replacing the fan restores clocks. Lowering the power limit first would have hidden the fault and kept the lost performance.""",
        commands="""nvidia-smi -q -d TEMPERATURE,PERFORMANCE
nvidia-smi --query-gpu=index,temperature.gpu,clocks.sm,power.draw --format=csv -l 5
ipmitool sdr type Fan
sudo nvidia-smi -pl <watts>     # temporary mitigation, within the range shown by nvidia-smi -q -d POWER""",
        failures=(
            ("Thermal slowdown on every GPU in a server", "Inlet temperature and server fans", "Fix room or rack airflow"),
            ("One GPU hotter than its neighbours", "Its position, heatsink and power draw", "Check seating and airflow obstructions; open a case if unchanged"),
            ("Clocks low but temperature normal", "Throttle reasons for power or an external brake signal", "Check the power limit, power supplies and BMC log"),
        ),
        real="Alert on sustained throttling rather than a single hot sample, and record the reason with the alert.",
        quiz=(
            ("Which tells a power limit apart from overheating?", "The reported throttle reason", ("The fan colour", "The hostname", "The CUDA version"), "nvidia-smi -q -d PERFORMANCE names it."),
            ("Lowering the power limit on an overheating GPU is", "A temporary mitigation, not the repair", ("The full fix", "Harmful to data", "Required by CUDA"), "The cooling fault is still there."),
            ("Every GPU in one rack runs hot. Look first at", "Rack airflow and inlet temperature", ("Each GPU die", "Python packages", "DNS"), "A shared symptom points to a shared cause."),
        ),
    ),
    "gpu-dc-monitoring": Entry(
        explain="""Monitoring answers three questions: is every GPU present and healthy, is it doing useful work, and will something break soon. DCGM supplies the data; dcgm-exporter publishes metrics such as `DCGM_FI_DEV_GPU_TEMP`, `DCGM_FI_DEV_POWER_USAGE`, `DCGM_FI_DEV_FB_USED` and `DCGM_FI_DEV_XID_ERRORS`; Prometheus scrapes them and evaluates rules.

Alert on what needs action. A GPU at full temperature target under load is normal; a GPU that vanished from the metrics is not, and only an explicit rule notices an absence.""",
        diagram="""node: dcgm-exporter :9400  <- scrape -  Prometheus -> Alertmanager -> on call
                                             -> Grafana""",
        example="""A rule that fires when a node reports fewer GPUs than it should:

```yaml
- alert: GpuMissing
  expr: count by (Hostname) (DCGM_FI_DEV_GPU_TEMP) < 8
  for: 10m
  labels: {severity: page}
  annotations:
    summary: "{{ $labels.Hostname }} reports fewer than 8 GPUs"
```

The expected count (8 here) depends on the node type, so fleets with mixed sizes use one rule per type. A host that stops reporting altogether needs its own `up == 0` rule.""",
        commands="""dcgmi discovery -l
dcgmi health -s a && dcgmi health -c
curl -s localhost:9400/metrics | grep DCGM_FI_DEV_GPU_TEMP""",
        machine="nvidia-gpu-node-architecture",
        run=("nvidia-smi --query-gpu=index,temperature.gpu,power.draw --format=csv",),
        failures=(
            ("Dashboards show gaps", "Prometheus target page and scrape errors", "Fix the exporter or the scrape timeout"),
            ("Metrics have no job or pod name", "Exporter Kubernetes mapping settings", "Enable pod mapping and give the exporter access to the kubelet resources socket"),
            ("Alerts are ignored", "How often each fires with no action", "Delete or demote rules nobody acts on"),
        ),
        real="An on-call engineer should be able to go from the alert to the node, the GPU, the job using it and the runbook in a few clicks.",
        quiz=(
            ("Which component publishes GPU metrics for Prometheus?", "dcgm-exporter", ("kubectl", "nvcc", "Alertmanager"), "Prometheus scrapes it."),
            ("Why is a missing GPU easy to overlook?", "Absent data triggers no threshold rule", ("It is always reported twice", "Prometheus invents values", "It cannot happen"), "Count what should be there."),
            ("A good paging alert is one that", "Needs a person to act", ("Fires on any temperature change", "Has no runbook", "Repeats every second"), "Noise hides real faults."),
        ),
    ),
    "gpu-dc-incident-response": Entry(
        explain="""Incident work has an order: contain, collect, diagnose, repair, verify, record. Containing comes first (cordon the node so new jobs stay away), collecting comes before anything that clears state.

Classify by blast radius. One GPU is a ticket; a rack or fabric fault affecting many jobs is an incident with a lead and regular updates.""",
        diagram="""alert -> cordon -> collect logs -> classify (app | driver | hardware | fabric)
      -> reset / reboot / replace -> diagnostics + test job -> uncordon -> write-up""",
        example="""A distributed job hangs: all GPUs at high utilisation, no progress. That often means ranks are waiting inside a collective for one that died. Look for the first error in time order across all ranks, not the loudest one: usually a single node logged an Xid or a killed process seconds before every other rank began to wait.""",
        commands="""kubectl cordon <node>
sudo dmesg -T | grep -i xid
sudo nvidia-bug-report.sh
sudo nvidia-smi --gpu-reset -i <index>    # only with nothing using the GPU
sudo dcgmi diag -r 3
kubectl uncordon <node>""",
        machine="nvidia-node-maintenance-window",
        run=("kubectl cordon gpu-node-07", "kubectl get nodes", "dmesg", "kubectl uncordon gpu-node-07"),
        failures=(
            ("GPU reset refused: device in use", "fuser -v /dev/nvidia*", "Stop the holders, including monitoring and persistence services, then reset"),
            ("All ranks time out in a collective", "Earliest error across nodes", "Remove the node that failed first and resume from the last checkpoint"),
            ("Fault returns after every reboot", "History by GPU serial number", "Replace the hardware"),
        ),
        real="The write-up states what users lost, how long detection took, and one change that would have caught or prevented it sooner.",
        quiz=(
            ("What is the first step when a node's GPU fails under load?", "Stop new work landing on it", ("Reinstall the OS", "Delete the job", "Write the post-mortem"), "Contain before diagnosing."),
            ("In a hung distributed job, which log line matters most?", "The earliest error across all nodes", ("The last timeout", "The longest line", "The one from rank 0 only"), "Later errors are usually consequences."),
            ("When can a GPU be reset?", "When nothing is using it", ("At any time", "Only during training", "Only without a driver"), "Holders must be stopped first."),
        ),
    ),
    "gpu-nvidia-zero-to-hero": Entry(
        explain="""Bringing up a GPU server follows the layers: the hardware must appear on PCIe, the kernel module must load, the management tools must report every card, the container runtime must be able to pass cards through, and only then does a framework matter. Testing each layer before moving up means a failure has only one possible home.""",
        diagram="""lspci -> lsmod -> nvidia-smi -> container test -> framework test -> burn-in""",
        example="""Acceptance of a new node: `lspci` shows the expected number of devices; `lsmod` shows the nvidia modules; `nvidia-smi` lists every GPU with the same driver; `nvidia-smi topo -m` matches the server's design; `dcgmi diag -r 3` passes; a short framework job uses all GPUs. Record the results with the serial numbers so a later fault can be compared with day one.""",
        commands="""lspci | grep -i nvidia | wc -l
lsmod | grep nvidia
nvidia-smi -L | wc -l
sudo dcgmi diag -r 3
python -c "import torch; print(torch.cuda.device_count())" """,
        machine="nvidia-hardware-inventory",
        run=("lspci", "nvidia-smi -L"),
        failures=(
            ("Count differs between lspci and nvidia-smi", "dmesg for initialisation errors on the missing address", "Check power and seating, then firmware settings"),
            ("Framework sees fewer GPUs than nvidia-smi", "CUDA_VISIBLE_DEVICES and container device options", "Remove the restriction or request the devices"),
            ("Diagnostics fail on a new node", "The failing test and GPU in the output", "Do not put it into service; raise it with the supplier"),
        ),
        real="Acceptance testing is cheap on delivery day and expensive to reconstruct after months in production.",
        quiz=(
            ("Which command works even before the NVIDIA driver is installed?", "lspci", ("nvidia-smi", "dcgmi", "nvcc"), "It reads the PCI bus."),
            ("Why test layer by layer?", "A failure can then be in only one place", ("It is required by CUDA", "It saves power", "It avoids logging in"), "Each test assumes the one below passed."),
            ("Which variable limits the GPUs a process can see?", "CUDA_VISIBLE_DEVICES", ("PATH", "HOME", "LANG"), "It filters devices per process."),
        ),
    ),
    "nvidia-amd-gpu-troubleshooting": Entry(
        explain="""Both vendors fail in the same places (PCIe, driver, permissions, runtime, application) with different tools. NVIDIA: `nvidia-smi`, `dcgmi`, Xid lines in the kernel log. AMD: `amd-smi` or `rocm-smi`, `rocminfo`, and `amdgpu` messages in the kernel log. Use the vendor's own tool for the card in front of you.""",
        diagram="""question              NVIDIA                     AMD
is it on the bus?     lspci                      lspci
driver loaded?        lsmod | grep nvidia        lsmod | grep amdgpu
health and load       nvidia-smi, dcgmi          amd-smi / rocm-smi
kernel messages       dmesg: NVRM, Xid           dmesg: amdgpu""",
        example="""A container on an AMD host fails with a permission error while the host works. The container was given `/dev/kfd` but not `/dev/dri`, or its process is not in the group that owns them. Pass both devices and add the group; do not switch the container to privileged just to make the error disappear.""",
        commands="""lsmod | grep -E 'nvidia|amdgpu'
sudo dmesg -T | grep -i -E 'xid|nvrm|amdgpu'
nvidia-smi                 # NVIDIA hosts
amd-smi list               # AMD hosts""",
        machine="amd-hardware-inventory",
        run=("amd-smi list", "amd-smi static"),
        failures=(
            ("No devices after a kernel update", "dkms status for the vendor's module", "Rebuild against matching headers"),
            ("Works as root, fails as a user", "Device file ownership and group membership", "Add the group instead of running as root"),
            ("Errors only under sustained load", "Temperature, power and error counters during the run", "Fix cooling or power, or replace the card"),
        ),
        real="Support teams keep one triage sheet with both columns, so an engineer does not run NVIDIA commands on an AMD host during an incident.",
        quiz=(
            ("Which tool is AMD's counterpart to nvidia-smi?", "amd-smi", ("dcgmi", "nvcc", "ibstat"), "rocm-smi is the older tool."),
            ("A tool works as root only. The likely cause is", "Device file permissions", ("A bad fan", "DNS", "Disk space"), "Group membership controls access."),
            ("Which kernel messages identify NVIDIA driver faults?", "Xid lines", ("OOM lines only", "EXT4 lines", "SCSI lines"), "The code classifies the fault."),
        ),
    ),
}
