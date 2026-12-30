"""AMD GPU track: production depth beyond the lesson walkthroughs."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-amd-hardware-inventory": Entry(
        explain="""An inventory has to identify each accelerator well enough to repair it and to tell the scheduler what it can offer.

#### Layers of truth
`lspci` shows what enumerated on PCIe (AMD's vendor ID is 1002) with no ROCm software at all. The **amdgpu** kernel driver creates `/dev/kfd`, the compute interface, and `/dev/dri/renderD*` nodes. **rocminfo** lists the agents the ROCm runtime can use, and **amd-smi** reports identity, firmware, links and health. A card visible to `lspci` but not to `amd-smi` points at the driver; a card absent from `lspci` points at hardware.

#### What to record
Per GPU: BDF address, UUID, serial or asset information, VBIOS and firmware versions, memory size, xGMI link state, and partition mode. Indexes are a convenience and may not survive hardware changes.

#### Partitioning changes the count
MI300-class parts can present one physical accelerator as several logical devices through compute partition modes (SPX is the whole GPU; others split it), with memory partition modes alongside. A scheduler sees logical devices, so "64 GPUs" on an eight-card server may be correct. Record the physical count and the mode separately, or capacity reports will be wrong.

#### Fabric and NUMA
In an 8-GPU server the accelerators connect to each other over Infinity Fabric (xGMI) and to the CPUs over PCIe. Each card sits near one CPU socket. Note which, together with the nearest network adapter, because job placement depends on it.""",
        diagram="""physical: 8 OAM cards  --xGMI--  each other
              | PCIe (BDF)
host: amdgpu driver -> /dev/kfd + /dev/dri/renderD*
              |
logical devices = cards x partitions   -> scheduler sees amd.com/gpu""",
        example="""**A capacity report shows eight times too many GPUs.** One node reports 64 devices. Nobody added hardware: it was left in a partitioned mode after an inference experiment. Jobs expecting a whole accelerator now get an eighth of one and run out of memory.

Illustrative output (not captured from a live system):

```bash
$ lspci -d 1002: | wc -l
8
$ cat /sys/bus/pci/devices/0000:0c:00.0/numa_node
0
$ ls /dev/dri | grep -c renderD
64
```

The PCI count here reflects the physical cards while the render nodes reflect logical devices; how partitions enumerate depends on the platform and driver, so confirm with `amd-smi partition`. Drain the node, return it to the fleet's standard mode by the documented procedure with no workloads running, and check that the device plugin advertises the expected number. Add the partition mode to the nightly inventory so the next drift is reported the same day.""",
        commands="""lspci -d 1002: -nn                       # AMD PCI functions with vendor and device ids
ls -l /dev/kfd /dev/dri/renderD*         # compute and render nodes, and their group owner
rocminfo | grep -E 'Marketing Name|Uuid' # agents the ROCm runtime can use (CPUs are listed too)
amd-smi static                           # identity, board, VBIOS, limits per GPU
amd-smi firmware                         # firmware versions per GPU
amd-smi partition                        # current compute and memory partition modes
amd-smi topology                         # link type and hops between GPU pairs""",
        failures=(
            ("Card in lspci but not listed by amd-smi", "lsmod for amdgpu and dmesg for initialisation errors", "Repair the driver load for that device before suspecting the card"),
            ("Node advertises far more GPUs than it holds", "amd-smi partition on the node", "Restore the standard partition mode while the node is drained"),
            ("A user gets permission denied on /dev/kfd", "ls -l on the device and id for the user's groups", "Add the user to the render and video groups and log in again"),
            ("Mixed firmware versions across identical nodes", "Diff amd-smi firmware output between nodes", "Bring nodes to the vendor-recommended bundle in a maintenance window"),
        ),
        real="The provisioning pipeline (MAAS or a PXE build followed by Ansible) installs the supported ROCm release and then runs an inventory that must match the server model's definition before the node joins the cluster. On Kubernetes the AMD device plugin or GPU Operator advertises `amd.com/gpu` and labels nodes by product; Slurm lists them as GRES. The AMD device metrics exporter feeds Prometheus, and metrics are joined to serial numbers so technicians and warranty claims get an exact part.",
        quiz=(
            ("Why can an 8-card server report many more GPUs?", "Partition modes present one card as several logical devices", ("xGMI links are counted as GPUs", "rocminfo counts each fan", "PCIe duplicates every device"), "Record physical count and partition mode separately."),
            ("What is /dev/kfd?", "The kernel compute interface used by ROCm", ("The firmware update tool", "A log file of GPU faults", "The network fabric device"), "Without it ROCm programs cannot use the GPUs."),
            ("Which check works with no ROCm software installed?", "lspci", ("rocminfo", "amd-smi list", "amd-smi xgmi"), "PCI enumeration is done by the kernel."),
        ),
    ),
    "track-amd-read-the-vital-signs": Entry(
        explain="""Reading a card once tells you little. Operations needs to know what is normal for this model in this rack, and what each reading implies when it moves.

#### Reading the numbers together
- **Temperature.** amd-smi reports sensors such as edge, hotspot (junction) and memory, depending on the part. The hotspot drives throttling and runs hotter than the edge.
- **Power.** Socket power near the cap under load is expected. Low power with work queued means the GPU is waiting or being held back.
- **Clocks.** Falling clocks with high temperature or power at the cap indicate throttling.
- **Utilisation and memory.** High memory use with no activity usually means a loaded but idle server.
- **ECC.** Correctable counts that climb steadily are an early warning; uncorrectable errors need action.

#### Power caps as a control
A cap limits draw to protect a rack or breaker budget. It costs some performance, often less than proportionally, so measure with your own workload. A cap set by hand is a runtime setting: verify it after a reboot or GPU reset and manage it through configuration, or nodes drift apart and one slow node holds back synchronous jobs. Setting values needs root and must stay within the minimum and maximum the card reports.

#### Before any change
Check which processes are using the card. A reset or partition change under a running job kills it, and on a shared node it may not be yours.""",
        diagram="""sensors -> amdgpu -> amd-smi ------------> operator
                        |
                        +-> device metrics exporter -> Prometheus -> alerts
control:  operator/Ansible -> amd-smi set (power cap) -> amdgpu -> GPU""",
        example="""**The rack trips a power warning.** Facilities asks for 1.2 kW less from a server during a cooling repair. Eight cards at a 750 W cap can draw about 6 kW; a 550 W cap on the six busiest changes the worst case by 6 x 200 W = 1.2 kW.

Illustrative output (not captured from a live system):

```bash
$ python3 -c 'print(6*(750-550), "W")'
1200 W
```

Read each card's supported range first with `amd-smi static --limit`, record the current caps, set the new one per card, and confirm with `amd-smi metric -p` under load. The set syntax depends on the release: since ROCm 7.2 it names the power cap type first, `sudo amd-smi set --power-cap ppt0 550 --gpu 1`, while older releases take only the watts, `--power-cap 550`. Tell the job owners: throughput will fall somewhat and their estimated finish time changes. Set an end time on the change. When the repair is done, run `amd-smi reset --power-cap` on the same cards and verify, so no card stays capped and quietly slows later jobs.""",
        commands="""amd-smi monitor                          # compact rolling view of power, temperature, clocks and use
amd-smi metric -t -p -c -u -m            # temperature, power, clocks, usage and memory
amd-smi metric -e                        # ECC totals: correctable and uncorrectable
amd-smi static --limit                   # default and supported power limits, temperature limits
amd-smi process                          # which processes hold each GPU
sudo dmesg -T | grep -i amdgpu           # driver messages with timestamps
rocm-smi                                 # older tool, still present on many installations""",
        failures=(
            ("Power cap change is refused", "Compare the value with the range in amd-smi static --limit and confirm root", "Choose a value within the supported range and run with sudo"),
            ("Node slower than identical peers with no errors", "Compare power cap and clocks across nodes", "Reset stray power caps and enforce the setting from configuration"),
            ("Readings stop appearing on dashboards", "Exporter service state and its log on that node", "Restart or redeploy the exporter and alert on missing series"),
            ("Hotspot far above the edge and neighbours", "Compare the same sensor on all cards under similar load", "Drain the card and inspect cooling for that position"),
        ),
        real="Ansible applies power policy and records it, so a cap is a reviewed line in Git rather than a command someone remembers. The exporter publishes the same readings to Prometheus; alert rules use the limits the card reports and compare a card with its peers. Facilities supplies rack power and inlet temperature, and the two sets are read together during incidents. On Kubernetes or Slurm the node is cordoned or drained before intrusive work, and the maintenance ticket carries before and after readings.",
        quiz=(
            ("Which temperature usually drives throttling?", "The hotspot (junction) sensor", ("The room temperature", "The disk sensor", "The average of all hosts"), "It is the hottest point on the die."),
            ("Why manage power caps through configuration?", "Hand-set values drift and may not persist", ("The tool works only from Ansible", "Caps damage hardware otherwise", "The driver forbids manual changes"), "Consistent nodes matter for synchronous jobs."),
            ("What should be checked before resetting a card?", "Which processes are using it", ("The model's accuracy", "The DNS records", "The size of the dataset"), "A reset kills their work."),
        ),
    ),
    "track-amd-ecc-bad-pages": Entry(
        explain="""High-bandwidth memory is protected by ECC. A **correctable** error is fixed transparently and counted. An **uncorrectable** error means data could not be recovered: the affected work is wrong or dead, and continuing to use that memory invites a repeat.

#### From error to retirement
The driver records the faulty address as a bad page. It is first **pending**: marked but still mapped until the GPU is reset. After the reset (or a driver reload) the page is **reserved** (retired) and never allocated again. The list is persistent on supported hardware, so it survives reboots. A page that cannot be reserved is reported as such and needs vendor advice.

#### Error containment and RAS
Data-centre parts have reliability features that try to limit an error to the process that touched the bad data. The kernel log, `amd-smi` and the files under `/sys/class/drm/card*/device/ras/` expose what happened, per hardware block, where supported.

#### Deciding between return and replace
One event followed by clean diagnostics over a soak period is a reasonable return to service. A count that rises repeatedly, errors in several blocks, or a threshold the vendor defines means replacement. Keep a history by serial number; a single snapshot cannot show a trend.

#### Scheduling consequences
Jobs that ran on the card around the error may hold corrupted results. Restart training from a checkpoint taken before the event, and tell owners of inference or batch output which time window is suspect.""",
        diagram="""uncorrectable error
  -> log + counters -> page PENDING -> drain GPU -> reset -> page RESERVED
                                                              |
                          soak + diagnostics <----------------+
                          clean -> return    | recurring -> RMA by serial""",
        example="""**Return or replace?** Card serial X had one uncorrectable error on 3 November, was reset and returned. It reports another on 29 December. The first event alone was acceptable; the pattern is not.

Illustrative output (not captured from a live system):

```bash
$ grep -h 'serial=SN0042' /var/log/gpu-health/*.log
2026-11-03 serial=SN0042 uncorrectable=1 pending=2 action=reset
2026-12-29 serial=SN0042 uncorrectable=1 pending=1 action=drain
```

Keep the card out of scheduling even though the reset will retire the new page. Capture `amd-smi metric -e`, `amd-smi bad-pages`, the kernel log, firmware versions and both dates, and open the vendor case with them. Meanwhile run the node with seven accelerators only if the job sizes allow it; an 8-GPU job cannot use a 7-GPU node, so moving the whole node to smaller workloads may be better than leaving it idle.""",
        commands="""amd-smi metric -e                                   # ECC totals per GPU
amd-smi bad-pages                                   # addresses with status pending or reserved
sudo dmesg -T | grep -i -E 'ecc|uncorrectable|ras'  # when it happened and in which block
ls /sys/class/drm/card*/device/ras/                 # RAS counters exposed by the driver, where supported
amd-smi process                                     # confirm the GPU is idle before reset
sudo amd-smi reset --gpureset --gpu 3               # applies retirement; kills anything still using it
amd-smi static --asic --board                       # identifiers for the support case""",
        failures=(
            ("Pages remain pending after the reset", "Confirm the reset succeeded and read the kernel log", "Reboot the node and escalate if the pages still are not reserved"),
            ("GPU reset fails or the device disappears", "dmesg for reset errors and lspci for the device", "Drain the whole node, power cycle through the BMC and open a case"),
            ("Errors noticed only when users report bad results", "Check whether ECC counters are scraped and alerted on", "Alert on any increase in uncorrectable errors"),
            ("No history when the vendor asks for it", "Search logs for the card's serial number", "Store ECC and bad-page readings per serial on a schedule"),
        ),
        real="An exporter publishes ECC counters to Prometheus; a rule on any uncorrectable increase cordons the node or removes the GPU from scheduling and opens a ticket automatically. The inventory system maps GPU index to serial and slot. A runbook, versioned with the Ansible repository, orders the steps: capture, drain, reset, diagnose, soak, return. Data centre staff handle the swap, and after replacement the new serial and firmware are recorded and brought to the fleet baseline. Teams running long training jobs rely on frequent checkpoints precisely for this case.",
        quiz=(
            ("What makes a pending bad page stop being used?", "A GPU reset or driver reload", ("Waiting an hour", "Clearing the dashboard", "Restarting the container"), "Retirement is applied when the device reinitialises."),
            ("A card logs its second uncorrectable error in two months. Best action?", "Keep it out and start a vendor replacement", ("Return it after each reset indefinitely", "Disable ECC", "Lower the fan speed"), "Recurrence indicates failing memory."),
            ("Why tell job owners about the time window?", "Results computed around the error may be corrupt", ("They must update their passwords", "Licences expire during a reset", "The model must be renamed"), "Uncorrectable means data was not recovered."),
        ),
    ),
    "track-amd-kernel-update-broke-driver": Entry(
        explain="""The amdgpu driver is a kernel module. A ROCm installation commonly uses the **amdgpu-dkms** package, whose source is compiled for each installed kernel. After a kernel update, three things can happen.

1. DKMS builds the module for the new kernel and all is well.
2. The build never ran or failed (missing headers, or source that does not compile against a newer kernel).
3. The kernel's own in-tree amdgpu module loads instead. The GPUs may appear, but with a driver version you never tested with your ROCm release.

The third case is the sneaky one: check which file and version of the module is loaded, not only whether one is.

#### Support matrix
AMD publishes which distribution releases and kernels each ROCm version supports. A kernel outside it may not build at all, and no amount of header installation helps. The options are to boot the previous kernel or move to a ROCm release that supports the new one.

#### Recovery order
Restore service first: boot the previous kernel from the boot loader if it is still installed. Then investigate on one node: headers, `dkms status`, the build log under `/var/lib/dkms/amdgpu/`, Secure Boot signature errors.

#### Prevention
Hold kernel meta-packages as well as amdgpu-dkms and rocm, or the running kernel can still move underneath the pinned driver. Exclude them from unattended upgrades and patch them through the same canary process as a driver change. Holding delays security fixes, so schedule the qualification rather than leaving holds indefinitely.""",
        diagram="""new kernel installed
   | headers present? no --> no build --> reboot: no tested module
   | yes
   | DKMS compiles?   no --> read make.log --> previous kernel or newer ROCm
   | yes
   | signed (Secure Boot)? no --> load rejected
   v
loaded module = the DKMS build (verify with modinfo)""",
        example="""**The GPUs are back, but it is the wrong driver.** After patching, `amd-smi list` shows all cards, yet a training job fails with runtime errors. The DKMS build had failed and the in-tree module loaded.

Illustrative output (not captured from a live system):

```bash
$ uname -r
6.8.0-55-generic
$ dkms status
amdgpu/6.8.5-2041575.22.04, 6.8.0-51-generic, x86_64: installed
$ modinfo -F filename amdgpu
/lib/modules/6.8.0-55-generic/kernel/drivers/gpu/drm/amd/amdgpu/amdgpu.ko.zst
```

`dkms status` lists only the old kernel, and the module path is under `kernel/drivers/`, not the DKMS install directory (typically `updates/dkms`). Install headers for the running kernel, run `dkms autoinstall`, then unload and reload amdgpu or reboot, and check the path again. If the build fails, read the DKMS `make.log`; if the kernel is unsupported, boot the previous one. Finish with a short collective benchmark before returning the node.""",
        commands="""uname -r; ls /lib/modules                         # running kernel and the ones installed
dkms status                                       # which kernels have an amdgpu build
modinfo -F filename amdgpu; modinfo -F version amdgpu   # which module would load: DKMS or in-tree
ls /var/lib/dkms/amdgpu/*/build/make.log          # build log when compilation failed
sudo dmesg -T | grep -i -E 'amdgpu|signature|key was rejected'   # load errors and Secure Boot
apt-mark showhold                                 # are kernel meta-packages held too
grep -r . /etc/apt/apt.conf.d/*unattended* | grep -i blacklist   # unattended-upgrades exclusions""",
        failures=(
            ("dkms autoinstall fails with compile errors", "Read the amdgpu make.log for the first error", "Boot the previous kernel and move to a ROCm release that supports the new one"),
            ("modprobe amdgpu: Key was rejected by service", "mokutil --sb-state and dmesg", "Enrol the DKMS signing key or follow the site's signed module process"),
            ("GPUs visible but ROCm programs fail after patching", "Check the loaded module's path and version", "Build and load the DKMS module instead of the in-tree one"),
            ("The problem returns at the next patch window", "See whether the kernel meta-package is still upgradable", "Hold the kernel packages and qualify kernel and ROCm together"),
        ),
        real="Patch orchestration (Ansible, Landscape, Satellite) treats GPU hosts as their own group with a canary, health checks and serial batches, after a Kubernetes drain or Slurm drain. A post-boot unit or pipeline step refuses to uncordon unless the GPU count and module version match the baseline, which turns a silent failure into a blocked rollout. Prometheus alerts on a node reporting fewer GPUs than its definition. Security gets a committed date for the held kernel rather than an open-ended exception.",
        quiz=(
            ("amd-smi works after patching but dkms status lists only the old kernel. What happened?", "The kernel's in-tree amdgpu module was loaded", ("DKMS builds are not needed any more", "The GPUs run without any driver", "amd-smi is reading cached data"), "Verify the module path and version."),
            ("The new kernel is not in the ROCm support matrix. Best immediate step?", "Boot the previous kernel", ("Reinstall the headers repeatedly", "Disable ECC", "Replace the GPUs"), "Restore service, then plan a supported combination."),
            ("Why hold the kernel meta-package too?", "Otherwise the kernel can change under the pinned driver", ("It makes DKMS faster", "It encrypts the module", "It is required for xGMI"), "Both halves of the pair must stay put."),
        ),
    ),
}
