"""NVIDIA GPU track: production depth beyond the lesson walkthroughs."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-nvidia-hardware-inventory": Entry(
        explain="""An inventory in production is not a one-off count. It is the reference every acceptance test, repair and capacity plan compares against, so it has to identify parts, not just number them.

#### Three views that must agree
- **PCIe** (`lspci`) shows what enumerated on the bus. It works without any NVIDIA driver.
- **The driver** (`nvidia-smi`) shows what it could initialise, with serial numbers, UUIDs, VBIOS and PCI addresses.
- **The BMC** (IPMI or Redfish) shows chassis parts, sensors and the hardware event log even when the OS is down.

Disagreement between views locates a fault. Missing from `lspci` points to power, seating, riser or the part itself. Present in `lspci` but not in `nvidia-smi` points to driver, firmware or a device that failed to initialise; the kernel log says which.

#### Identity
GPU **indexes** can change after a reboot or a replacement. Record the **UUID**, serial number and PCI bus address, and map the bus address to a physical slot once per server model so a technician pulls the right module.

#### Fabric
On HGX boards with NVSwitch, Fabric Manager must be running before GPU-to-GPU traffic over the switches works, so an inventory should record its version and state beside the driver's. Record NVLink link state per GPU, and PCIe link width and generation measured under load, since idle links drop speed to save power. Firmware levels belong in the same record, because vendors ask for them and mixed levels across a fleet cause differences nobody can otherwise explain.""",
        diagram="""             same node, three observers
  lspci  ------------ PCIe enumeration ------------+
  nvidia-smi -------- driver: UUID, serial, VBIOS -+--> compare --> inventory record
  BMC (Redfish) ----- slots, sensors, event log ---+              (slot <-> bus id <-> serial)""",
        example="""**After a board replacement.** A server returns from repair. Its GPUs still number 0 to 7, but that says nothing about which parts are inside. Export identity fields and compare them with the record taken before the work.

Illustrative output (not captured from a live system):

```bash
$ nvidia-smi --query-gpu=index,serial,pci.bus_id,vbios_version --format=csv
index, serial, pci.bus_id, vbios_version
0, 1650523000101, 00000000:19:00.0, 96.00.99.00.01
1, 1650523000207, 00000000:3B:00.0, 96.00.99.00.01
2, 1650523000913, 00000000:4C:00.0, 96.00.89.00.01
```

GPU 2 has a new serial, as expected for the replaced part, and an older VBIOS than its neighbours. Do not return the node yet: update it to the fleet baseline by the vendor's procedure, run `dcgmi diag -r 3`, check every NVLink is active, then update the inventory with the new serial and close the ticket with both records attached.""",
        commands="""lspci -d 10de: -nn                       # every NVIDIA PCI function (vendor id 10de)
nvidia-smi --query-gpu=index,name,uuid,serial,pci.bus_id,vbios_version --format=csv   # identity record
nvidia-smi -q | grep -i -E 'inforom|board part number'   # further identifiers support may ask for
nvidia-smi nvlink -s                     # state and speed of each link
systemctl status nvidia-fabricmanager    # required on NVSwitch systems
sudo lspci -vv -s 3b:00.0 | grep -E 'LnkCap|LnkSta'      # capable against negotiated PCIe link
ipmitool fru print                       # chassis and board part and serial numbers""",
        failures=(
            ("GPU index 3 in the ticket does not match the card pulled", "Compare bus address and serial with the slot map", "Identify parts by serial and bus address, never by index alone"),
            ("All GPUs present but CUDA fails to initialise on an NVSwitch server", "systemctl status nvidia-fabricmanager and its journal", "Start a Fabric Manager that matches the driver version"),
            ("LnkSta shows a narrower width than LnkCap under load", "Repeat under load and compare with an identical healthy server", "Drain the node and check seating, riser and retimer firmware"),
            ("Inventory system disagrees with the machine", "Diff the nightly collection against the asset record", "Collect automatically and require the record update to close a repair"),
        ),
        real="Collection is automated: an Ansible playbook or an agent runs after provisioning and nightly, writing the fields to the asset database. MAAS or the build pipeline refuses to release a node whose GPU count or firmware differs from the model's definition. DCGM and dcgm-exporter label metrics with UUIDs, so an alert can be joined to a serial number and slot, and the data centre technician receives an exact location. Procurement reconciles serials against purchase orders, and warranty claims are filed from the same record.",
        quiz=(
            ("A GPU shows in lspci but not in nvidia-smi. Where is the fault likely?", "At driver or device initialisation, above PCIe enumeration", ("The card is not physically installed", "The model file is corrupt", "The scheduler quota is full"), "The bus sees it, so read the kernel log for why the driver did not."),
            ("Which identifier should a repair ticket use?", "Serial number and PCI bus address", ("GPU index only", "Hostname only", "Current temperature"), "Indexes can change between boots and replacements."),
            ("Why measure PCIe link speed under load?", "Idle links lower their speed to save power", ("lspci needs a job to run", "NVLink disables PCIe at idle", "The driver is unloaded when idle"), "An idle reading can look like a fault."),
        ),
    ),
    "track-nvidia-driver-qualification": Entry(
        explain="""Qualification answers one question with evidence: can this exact combination run our workloads as well as the current one? The combination is kernel, driver, Fabric Manager, firmware, container toolkit and the CUDA version inside the application images.

#### Define pass before you test
Write the acceptance criteria first: every GPU visible and every NVLink active; DCGM diagnostics pass; collective bandwidth (nccl-tests) within an agreed margin of the node type's baseline; a real training or inference job produces the expected throughput and results; a multi-hour soak shows no Xid errors. "It boots and nvidia-smi works" is not qualification.

#### Branches
NVIDIA ships driver branches with different support lifetimes, including long-term support and shorter-lived production branches. Check the support matrix for your GPUs and choose deliberately, so you are not forced into an unplanned move when a branch ends.

#### Rollout
Canary node, then a small ring of real users, then the rest in batches sized to the capacity you can spare. Each ring has a soak period and a stop condition. Mixed versions exist during rollout, so a multi-node job should not span both: label nodes with the driver version and schedule accordingly.

#### Hold and rollback
`apt-mark hold` (or dnf versionlock) protects against unattended change, but holds also block security fixes, so review them on a schedule. Keep the previous packages in an internal repository mirror and rehearse the downgrade, including the reboot.""",
        diagram="""criteria written -> canary: diag + nccl-tests + real job + soak
                         | pass                    | fail -> keep current, file findings
                         v
                 ring 1 (few nodes) -> watch Xid, job failures
                         v
                 ring 2 ... fleet      (previous packages kept for rollback)""",
        example="""**A candidate that passes diagnostics and still fails.** The new driver passes `dcgmi diag -r 3`, but all-reduce bandwidth on eight GPUs falls from the recorded baseline. Diagnostics test health, not every performance path.

Illustrative output (not captured from a live system):

```bash
$ cat baseline.txt
driver=535.129.03 fabricmanager=535.129.03 allreduce_8gpu=ok
$ nvidia-smi --query-gpu=driver_version --format=csv,noheader | sort -u
550.90.07
$ grep -i 'avg bus bandwidth' nccl_candidate.log
# Avg bus bandwidth    : 118.4
```

The command line for the benchmark, message sizes and NCCL version must match the baseline run, or the comparison means nothing. With the same command, a large drop fails the gate. Keep the fleet on the old version, attach both logs, check the release notes and the NCCL version, and retest after a change. Recording the failure saves the next person from repeating it.""",
        commands="""nvidia-smi --query-gpu=driver_version,vbios_version --format=csv   # versions on every GPU
sudo dcgmi diag -r 3                          # longer hardware and software diagnostic than level 1
./build/all_reduce_perf -b 8 -e 8G -f 2 -g 8  # nccl-tests: compare Avg bus bandwidth with baseline
sudo dmesg -T | grep -i xid                   # must stay empty through the soak
apt-cache policy nvidia-driver-535-server     # installed and candidate versions
apt-mark showhold                             # holds that must be released for the change
kubectl label node <node> driver-version=550 --overwrite   # keep multi-node jobs on one version""",
        failures=(
            ("Benchmark differs between runs on the same driver", "Compare command line, NCCL version and other load on the node", "Fix the test conditions before judging any candidate"),
            ("A held package blocks a required security patch", "apt-mark showhold and the advisory's package list", "Schedule a qualification of the patched set and move the hold"),
            ("Rollback cannot find the previous driver package", "apt-cache policy and the internal mirror contents", "Mirror and retain the last qualified package set"),
            ("A multi-node job fails only during the rollout", "Driver version label of every node in the job", "Restrict each job to nodes with one driver version until rollout ends"),
        ),
        real="The version matrix lives in Git; a pull request proposes the change and CI runs the image build against it. Ansible or the GPU Operator applies it to the canary, Prometheus and DCGM provide the soak evidence, and the change board sees the results before the rings start. Kubernetes cordon and drain, or Slurm drain states, take nodes out without killing jobs. Security tracks NVIDIA's bulletins, which is what usually forces the timetable, so a team that can qualify in days rather than weeks patches sooner.",
        quiz=(
            ("Why write pass criteria before testing?", "So results are judged against a standard rather than hopes", ("So the driver installs faster", "So diagnostics can be skipped", "So holds are not needed"), "Criteria set afterwards tend to fit whatever happened."),
            ("Diagnostics pass but bandwidth fell. What is the decision?", "Fail the candidate and investigate", ("Ship it because diagnostics passed", "Delete the baseline", "Upgrade the whole fleet to compare"), "Performance is part of qualification."),
            ("What is the cost of a package hold?", "It also blocks fixes until someone reviews it", ("It slows the GPU", "It disables CUDA", "It removes the package at reboot"), "Holds need an owner and a review date."),
        ),
    ),
}
