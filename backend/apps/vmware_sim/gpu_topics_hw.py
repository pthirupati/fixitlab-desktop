"""Server hardware topic faults: BIOS, firmware, RAID, SMART, NIC teaming, serial console, power, thermal, chassis."""
from .gpu_topics_dsl import act, bios, conf, fault, grub, idrac, mod, svc, sysctl, tool

# ── BIOS ────────────────────────────────────────────────────────────────────
fault("baremetal-bios-boot-order", "bios", "Server boots the wrong device after a BIOS reset",
      "After a CMOS reset this server PXE boots every time instead of starting its installed OS.",
      bios("BIOS.BiosBootSettings.SetBootOrderEn", "NIC.Integrated.1,HardDisk.List.1", "HardDisk.List.1,NIC.Integrated.1"),
      look="racadm get BIOS.BiosBootSettings", learn="Setting the BIOS boot order")
fault("baremetal-boot-mode-legacy", "bios", "Server in legacy BIOS mode instead of UEFI",
      "The image team reports this server boots in legacy BIOS mode; the fleet standard is UEFI and the installed disk is GPT.",
      bios("BIOS.BiosBootSettings.BootMode", "Bios", "Uefi"), look="racadm get BIOS.BiosBootSettings.BootMode")
fault("baremetal-cpu-cstates-latency", "bios power", "Deep C-states cause latency jitter",
      "The trading gateway on this server shows 200 us wake-up spikes; the CPUs drop into C6 between packets.",
      bios("BIOS.SysProfileSettings.ProcCStates", "Enabled", "Disabled"), look="racadm get BIOS.SysProfileSettings")
fault("baremetal-turbo-disabled", "bios power", "CPU turbo disabled",
      "Batch jobs run 18 percent slower on this server than on its twins: the cores never exceed base clock.",
      bios("BIOS.ProcSettings.ProcTurboMode", "Disabled", "Enabled"), look="racadm get BIOS.ProcSettings")
fault("baremetal-numa-not-enabled", "bios", "NUMA hidden by node interleaving",
      "STREAM memory bandwidth is half of the twin server: the OS sees a single NUMA node on a dual-socket box.",
      bios("BIOS.MemSettings.NodeInterleave", "Enabled", "Disabled"), look="racadm get BIOS.MemSettings")
fault("baremetal-hugepages-not-reserved", "bios", "Hugepages not reserved",
      "The database fails to start with 'could not map anonymous shared memory': it needs 2048 huge pages of 2 MB.",
      sysctl("vm.nr_hugepages", "0", "2048"), look="sysctl vm.nr_hugepages")
fault("baremetal-iommu-not-enabled", "bios", "IOMMU disabled, passthrough blocked",
      "VFIO device passthrough fails with 'no IOMMU group'. VT-d must be on in the BIOS and the kernel must enable it.",
      bios("BIOS.ProcSettings.ProcVtd", "Disabled", "Enabled"), grub("intel_iommu", "", "on"),
      look="racadm get BIOS.ProcSettings; cat /proc/cmdline")
fault("baremetal-sr-iov-disabled", "bios", "SR-IOV disabled, no virtual functions",
      "The hypervisor cannot create virtual functions on the 25G NIC: SR-IOV is globally disabled.",
      bios("BIOS.IntegratedDevices.SriovGlobalEnable", "Disabled", "Enabled"), look="racadm get BIOS.IntegratedDevices")
fault("baremetal-secure-boot-blocking", "bios", "Secure Boot blocks a custom driver",
      "An in-house kernel module fails with 'Key was rejected by service'. The security ticket approves disabling Secure Boot on this lab host.",
      bios("BIOS.SysSecurity.SecureBoot", "Enabled", "Disabled"), look="racadm get BIOS.SysSecurity")
fault("baremetal-tpm-disabled", "bios", "TPM disabled",
      "Disk encryption enrolment fails: no /dev/tpm0 on this server.",
      bios("BIOS.SysSecurity.TpmSecurity", "Off", "On"), look="racadm get BIOS.SysSecurity")
fault("baremetal-sata-mode-ide", "bios raid", "Storage controller in legacy ATA mode",
      "The SATA SSDs show no NCQ and no hot-plug: the embedded controller runs in ATA compatibility mode, not AHCI.",
      bios("BIOS.SataSettings.EmbSata", "AtaMode", "AhciMode"), look="racadm get BIOS.SataSettings")
fault("baremetal-pcie-bifurcation", "bios", "PCIe bifurcation wrong for the riser",
      "Only one of the two NVMe drives on the x16 riser card appears: the slot is not bifurcated x8x8.",
      bios("BIOS.IntegratedDevices.Slot2Bif", "DefaultBifurcation", "x8x8Bifurcation"), look="racadm get BIOS.IntegratedDevices")
fault("baremetal-memory-scrub-disabled", "bios", "Memory patrol scrub disabled",
      "Correctable ECC errors accumulate unnoticed until they become uncorrectable: patrol scrub is off.",
      bios("BIOS.MemSettings.MemPatrolScrub", "Disabled", "Standard"), look="racadm get BIOS.MemSettings")
fault("baremetal-ras-features-off", "bios", "Memory RAS mode off",
      "A single DIMM fault took this database host down: the memory operating mode gives no error correction beyond the basics.",
      bios("BIOS.MemSettings.MemOpMode", "OptimizerMode", "MirrorMode"), look="racadm get BIOS.MemSettings")
fault("baremetal-memory-mismatch-rank", "bios", "Memory running at reduced speed",
      "DIMMs rated 3200 MT/s run at 2133 MT/s: someone pinned the memory frequency after a mixed-rank swap that has since been corrected.",
      bios("BIOS.MemSettings.MemFrequency", "2133MHz", "MaxPerf"), look="racadm get BIOS.MemSettings")
fault("baremetal-clock-source-unstable", "bios", "Unstable clock source",
      "The kernel log shows 'clocksource: timekeeping watchdog: Marking clocksource tsc as unstable' and the host drifts on hpet.",
      grub("clocksource", "hpet", "tsc"), grub("tsc", "", "reliable"), look="cat /proc/cmdline")
fault("baremetal-numa-balancing-vm", "bios", "Automatic NUMA balancing hurts VM hosts",
      "Pinned VMs on this hypervisor stall periodically: the kernel keeps migrating their pages between NUMA nodes.",
      sysctl("kernel.numa_balancing", "1", "0"), look="sysctl kernel.numa_balancing")
fault("baremetal-aspm-power-save", "bios power", "PCIe ASPM causes device errors",
      "The NIC logs AER 'Corrected error' floods and link retrains whenever the server idles.",
      bios("BIOS.IntegratedDevices.PcieAspmL1", "Enabled", "Disabled"), grub("pcie_aspm", "", "off"),
      look="racadm get BIOS.IntegratedDevices; cat /proc/cmdline")
fault("bios-logical-processor", "bios", "Hyper-Threading disabled",
      "The virtualisation host shows 32 logical CPUs instead of 64.",
      bios("BIOS.ProcSettings.LogicalProc", "Disabled", "Enabled"), look="racadm get BIOS.ProcSettings")
fault("bios-virtualization", "bios", "CPU virtualisation extensions disabled",
      "KVM fails to load: 'kvm: disabled by bios'.",
      bios("BIOS.ProcSettings.ProcVirtualization", "Disabled", "Enabled"), look="racadm get BIOS.ProcSettings")
fault("bios-system-profile", "bios power thermal", "Power-saving system profile on a performance host",
      "CPU frequency stays at 1.2 GHz under load on this compute node.",
      bios("BIOS.SysProfileSettings.SysProfile", "PerfPerWattOptimizedDapc", "PerfOptimized"), look="racadm get BIOS.SysProfileSettings")

# ── firmware ────────────────────────────────────────────────────────────────
def fw(key, title, symptom, comp, old, new, image, **kw):
    fault(key, kw.pop("topic", "firmware"), title, symptom,
          act("racadm getversion", comp + " Version = {v}", old, new,
              (f"racadm update -f {image} -l 10.20.0.5:/firmware -t NFS", rf"update -f {re.escape(image)} .*", new + " (staged, reboot required)", [old]),
              ("racadm serveraction powercycle", r"serveraction (powercycle|hardreset)", new, [new + " (staged, reboot required)"])),
          look="racadm getversion", verify="racadm getversion",
          extra=[("racadm", "getversion", f"Fleet baseline for {comp}: {new} ({image} on 10.20.0.5:/firmware)")], **kw)


import re  # noqa: E402

fw("baremetal-firmware-mismatch", "NIC firmware mismatch causes drops", "This host drops packets under load; its NIC firmware is older than the rest of the rack.", "NIC.Integrated", "21.80.9", "22.31.6", "Network_Firmware_22.31.6.EXE")
fw("fw-bios-outdated", "BIOS below the fleet baseline", "The vendor advisory requires a newer BIOS for a microcode fix.", "BIOS", "1.8.2", "2.3.1", "BIOS_2.3.1.EXE")
fw("fw-idrac-outdated", "iDRAC firmware below the baseline", "The BMC web service crashes weekly; the fix is in a newer iDRAC release.", "iDRAC", "5.00.10", "7.10.50", "iDRAC_7.10.50.EXE")
fw("fw-raid-controller", "RAID controller firmware below the baseline", "The PERC resets under heavy rebuild I/O; the vendor fix is a controller firmware update.", "RAID.Integrated", "25.5.6", "25.5.9", "SAS-RAID_25.5.9.EXE", topic="firmware raid")
fw("fw-nvme-drive", "NVMe drive firmware with a known lockup", "Drives of this model stop responding after 40,000 power-on hours unless updated.", "Disk.Bay.0", "1.0.2", "1.2.4", "Express-Flash_1.2.4.EXE", topic="firmware smart")
fw("fw-psu", "Power supply firmware below the baseline", "The PSUs report intermittent input-lost events; the vendor fix is a PSU firmware update.", "PSU.Slot.1", "00.17.53", "00.23.67", "PSU_00.23.67.EXE", topic="firmware power chassis")
fw("fw-cpld", "CPLD version causes fan surges", "Fans surge to 100 percent at idle; the release notes name the CPLD version.", "CPLD", "1.0.6", "1.1.4", "CPLD_1.1.4.EXE", topic="firmware thermal")
fault("baremetal-firmware-rollback-protection", "firmware", "Firmware rollback protection blocks an approved downgrade",
      "A new BIOS broke a driver and change management approved rolling back to 2.2.9, but rollback protection refuses it.",
      act("racadm getversion", "BIOS Version = {v}", "2.4.0", "2.2.9",
          ("racadm set iDRAC.Update.RollbackProtection Disabled", r"set iDRAC\.Update\.RollbackProtection Disabled", "2.4.0 (rollback allowed)", ["2.4.0"]),
          ("racadm rollback BIOS.Setup.1-1", r"rollback BIOS\.Setup\.1-1", "2.2.9 (staged, reboot required)", ["2.4.0 (rollback allowed)"]),
          ("racadm serveraction powercycle", r"serveraction (powercycle|hardreset)", "2.2.9", ["2.2.9 (staged, reboot required)"])),
      idrac("iDRAC.Update.FirmwareSigningPolicy", "Disabled", "Enforced"),
      look="racadm getversion", verify="racadm getversion",
      extra=[("racadm", "getversion", "Approved target: BIOS 2.2.9. Signature enforcement must end up 'Enforced' (iDRAC.Update.FirmwareSigningPolicy).")])

# ── RAID ────────────────────────────────────────────────────────────────────
fault("baremetal-raid-rebuild-rate", "raid", "RAID rebuild starves production I/O",
      "The array is rebuilding at full speed and the application times out. Cap the rebuild at 50000 KB/s so it continues without starving production.",
      sysctl("dev.raid.speed_limit_max", "2000000", "50000"), sysctl("dev.raid.speed_limit_min", "500000", "10000"),
      look="sysctl dev.raid.speed_limit_max; sysctl dev.raid.speed_limit_min")
fault("baremetal-raid-write-cache", "raid", "Write cache off after a failed controller battery",
      "Writes crawl: the controller battery failed, was replaced, and the virtual disk was left in write-through.",
      act("storcli /c0/v0 show", "VD0 RAID10 Optimal Cache=R{v}  BBU=Optimal", "WT", "WB",
          ("storcli /c0/v0 set wrcache=wb", r"/c0/v0 set wrcache=wb", "WB", ["WT"])), look="storcli /c0/v0 show")
fault("baremetal-disk-cache-flush", "raid smart", "Drive write cache without flush protection",
      "A power cut corrupted the database: the drives' volatile write cache is on behind a controller with no battery.",
      tool("hdparm -W /dev/sda", "/dev/sda:\n write-caching = {v}", "hdparm -W0 /dev/sda", r"-W ?(?P<v>[01]) /dev/sda", "1", "0",
           path="/etc/hdparm.conf", key="write_cache_sda", sep=" = "), look="hdparm -W /dev/sda")


def md_replace(key, title, symptom, dev, spare, topic="raid smart", **kw):
    fault(key, topic, title, symptom,
          act("mdadm --detail /dev/md0", "/dev/md0: raid1, member state: {v}", f"degraded, /dev/{dev} faulty", f"clean, /dev/{dev} rebuilt",
              (f"mdadm /dev/md0 --remove /dev/{dev}", rf"/dev/md0 (--remove|-r) /dev/{dev}", f"degraded, /dev/{dev} removed", [f"degraded, /dev/{dev} faulty"]),
              (f"mdadm /dev/md0 --add /dev/{spare}", rf"/dev/md0 (--add|-a) /dev/{spare}", f"clean, /dev/{dev} rebuilt", [f"degraded, /dev/{dev} removed"]),
              vfile=("/proc/mdstat", "Personalities : [raid1]\nmd0 : active raid1 ({v})")),
          look="cat /proc/mdstat; mdadm --detail /dev/md0", verify="mdadm --detail /dev/md0",
          forbid=[("mdadm", r".*(--zero-superblock|--stop|--create).*", "the array was stopped or re-created: replace only the faulty member")],
          extra=[("mdadm", r"--detail /dev/md0", f"Spare partition prepared by DC-Ops: /dev/{spare}")], **kw)


md_replace("raid-md-failed-member", "Software RAID1 running degraded", "mdmonitor mailed 'DegradedArray event on /dev/md0'.", "sdb1", "sdc1")
md_replace("raid-md-root-degraded", "Root mirror lost a member", "The root mirror shows [U_] in /proc/mdstat since last night.", "nvme1n1p2", "nvme2n1p2")
fault("raid-hotspare-missing", "raid", "No hot spare on the virtual disk",
      "Policy requires a global hot spare; the replaced drive in slot 4 was left unassigned.",
      act("storcli /c0/e252/s4 show", "252:4 state={v}", "UGood", "GHS",
          ("storcli /c0/e252/s4 add hotsparedrive", r"/c0/e252/s4 add hotsparedrive", "GHS", ["UGood"])), look="storcli /c0/e252/s4 show")
fault("raid-patrol-read-off", "raid smart", "Patrol read disabled on the controller",
      "Latent sector errors are only found during rebuilds: patrol read is stopped.",
      act("storcli /c0 show patrolread", "PR Mode = {v}", "Disable", "Auto",
          ("storcli /c0 set patrolread=on mode=auto", r"/c0 set patrolread=on mode=auto", "Auto", ["Disable"])), look="storcli /c0 show patrolread")
fault("raid-monitor-nomail", "raid monitoring", "mdadm failures go unreported",
      "A disk was dead for three weeks: mdmonitor sends its alerts to an address that no longer exists.",
      svc("mdmonitor", "/etc/mdadm/mdadm.conf", "MAILADDR", "old-ops@example.invalid", "storage-oncall@example.com", sep=" "),
      look="systemctl status mdmonitor; cat /etc/mdadm/mdadm.conf")
fault("raid-stripe-cache", "raid", "RAID5 stripe cache too small",
      "Sequential writes on the md RAID5 run at a third of the expected rate.",
      conf("/etc/tmpfiles.d/md-tuning.conf", "w /sys/block/md0/md/stripe_cache_size - - - -", "256", "8192", sep=" ",
           check="systemd-tmpfiles --create"), look="cat /etc/tmpfiles.d/md-tuning.conf", verify="systemd-tmpfiles --create")

# ── SMART / disks ───────────────────────────────────────────────────────────
fault("baremetal-disk-predictive-fail", "smart raid", "Ignored predictive disk failure",
      "smartd has been reporting a predicted failure on /dev/sdb for a week; it is still an active member of md0.",
      act("smartctl -H /dev/sdb", "SMART overall-health: {v}", "FAILED! Drive failure expected in less than 24 hours", "PASSED (replacement drive)",
          ("mdadm /dev/md0 --fail /dev/sdb1", r"/dev/md0 (--fail|-f) /dev/sdb1", "FAILED (member marked faulty)", ["FAILED! Drive failure expected in less than 24 hours"]),
          ("mdadm /dev/md0 --remove /dev/sdb1", r"/dev/md0 (--remove|-r) /dev/sdb1", "FAILED (member removed)", ["FAILED (member marked faulty)"]),
          ("dcops-ticket replace-disk /dev/sdb", r"replace-disk /dev/sdb", "PASSED (new drive, not in array)", ["FAILED (member removed)"]),
          ("mdadm /dev/md0 --add /dev/sdb1", r"/dev/md0 (--add|-a) /dev/sdb1", "PASSED (replacement drive)", ["PASSED (new drive, not in array)"])),
      look="smartctl -H /dev/sdb; smartctl -a /dev/sdb",
      extra=[("smartctl", r"-(a|H) /dev/sdb", "Procedure: fail and remove the member, `dcops-ticket replace-disk /dev/sdb`, then add it back.")])
fault("baremetal-disk-spindown-aggressive", "smart power", "Data disks spin down under load",
      "Requests stall for 8 seconds at a time: the data disk spins down after 30 seconds idle.",
      tool("hdparm -B /dev/sdc", "/dev/sdc:\n APM_level = {v}", "hdparm -B254 /dev/sdc", r"-B ?(?P<v>\d+) /dev/sdc", "1", "254",
           path="/etc/hdparm.conf", key="apm_sdc", sep=" = "), look="hdparm -B /dev/sdc")
fault("smart-disabled", "smart", "SMART disabled on a data disk",
      "Monitoring shows no SMART data for /dev/sdd.",
      act("smartctl -i /dev/sdd", "SMART support is: {v}", "Disabled", "Enabled", ("smartctl -s on /dev/sdd", r"(-s|--smart=)\s?on /dev/sdd", "Enabled", ["Disabled"])),
      look="smartctl -i /dev/sdd")
fault("smart-selftest-never", "smart", "Disks never run a long self-test",
      "Audit: no drive on this host has a long self-test in its log. smartd must schedule short daily and long weekly tests.",
      svc("smartd", "/etc/smartd.conf", "DEVICESCAN -a -s", "(S/../.././02)", "(S/../.././02|L/../../6/03)", sep=" "),
      look="cat /etc/smartd.conf; systemctl status smartd")
fault("smart-service-down", "smart monitoring", "smartd cannot start",
      "smartd is failed, so disk errors are not reported.",
      svc("smartd", "/etc/default/smartmontools", "smartd_opts", '"--interval=abc"', '"--interval=1800"', fatal=True,
          log="INVALID INTERVAL: abc (must be a number of seconds, the site standard is 1800)"), look="journalctl -u smartd")
fault("smart-temp-threshold", "smart thermal", "Disk temperature warnings far too high",
      "A backplane overheated to 68 C without any alert: smartd only warns from 70 C. The site limit is 50 C.",
      svc("smartd", "/etc/smartd.conf", "DEVICESCAN -W", "4,65,70", "4,45,50", sep=" "), look="cat /etc/smartd.conf")
fault("smart-nvme-wear", "smart raid", "NVMe at end of rated endurance",
      "nvme reports percentage_used 112% on the journal device; DC-Ops has a replacement ready.",
      act("nvme smart-log /dev/nvme0n1", "critical_warning/percentage_used: {v}", "0x4 / 112%", "0x0 / 0% (replacement, namespace created)",
          ("pvmove /dev/nvme0n1p1 /dev/nvme1n1p1", r"/dev/nvme0n1p1 /dev/nvme1n1p1", "0x4 / 112% (data moved off)", ["0x4 / 112%"]),
          ("dcops-ticket replace-disk /dev/nvme0n1", r"replace-disk /dev/nvme0n1", "0x0 / 0% (replacement, namespace created)", ["0x4 / 112% (data moved off)"])),
      look="nvme smart-log /dev/nvme0n1",
      extra=[("nvme", r"smart-log /dev/nvme0n1", "Move data with pvmove to /dev/nvme1n1p1 first, then `dcops-ticket replace-disk /dev/nvme0n1`.")])
fault("smart-error-recovery", "smart raid", "Drives lack a time limit on error recovery",
      "One bad sector freezes the array for two minutes: SCT ERC is disabled on the member drive (site value 7.0 s, i.e. 70).",
      tool("smartctl -l scterc /dev/sda", "SCT Error Recovery Control: Read {v} (deciseconds)", "smartctl -l scterc,70,70 /dev/sda", r"-l scterc,(?P<v>\d+),\d+ /dev/sda",
           "Disabled", "70", path="/etc/smartd.conf", key="/dev/sda -l scterc,", sep=""), look="smartctl -l scterc /dev/sda")

# ── NIC teaming ─────────────────────────────────────────────────────────────
NP = "/etc/netplan/50-bond0.yaml"


def bond(key, title, symptom, field, bad, good, label, topic="nicteam", **kw):
    fault(key, topic, title, symptom,
          conf(NP, "        " + field, bad, good, check="netplan apply"),
          look=f"cat {NP}; netplan apply", verify="netplan apply",
          extra=[("netplan", "get", f"{NP}: see `{label}`")], **kw)


bond("baremetal-nic-teaming-mode", "NIC team in the wrong bonding mode", "The switch ports form an LACP port-channel but the server bonds them active-backup, so only one link carries traffic.", "mode", "active-backup", "802.3ad", "mode")
bond("nic-lacp-rate", "LACP failover takes 90 seconds", "A dead link is only removed after 90 s: the bond uses the slow LACP rate.", "lacp-rate", "slow", "fast", "lacp-rate")
bond("nic-hash-policy", "All traffic hashes onto one link", "Both links are up but only one is busy: the transmit hash uses MAC addresses only.", "transmit-hash-policy", "layer2", "layer3+4", "transmit-hash-policy")
bond("nic-miimon-off", "Link failure not detected by the bond", "A cable pull does not fail over: link monitoring is disabled. The standard is 100 ms.", "mii-monitor-interval", "0", "100", "mii-monitor-interval")
bond("nic-bond-mtu", "Jumbo frames lost across the bond", "Pings larger than 1472 bytes fail to the storage network, which runs MTU 9000.", "mtu", "1500", "9000", "mtu")
bond("nic-bond-slave-missing", "Second NIC left out of the team", "The team survives no link failure: only eno1 is a member.", "interfaces", "[eno1]", "[eno1, eno2]", "interfaces")
bond("nic-bond-primary", "Active-backup prefers the slow link", "The management bond keeps the 1G port active: the primary should be the 25G port ens1f0.", "primary", "eno1", "ens1f0", "primary")
fault("baremetal-lldp-disabled", "nicteam", "No switch topology data (LLDP off)",
      "The network team cannot see which switch port this server is on: lldpd is not transmitting.",
      svc("lldpd", "/etc/default/lldpd", "DAEMON_ARGS", '"-r"', '"-c"', log=""), tool("lldpcli show configuration", "lldp.tx: {v}", "lldpcli configure ports all lldp status rx-and-tx",
      r"configure ports all lldp status rx-and-tx", "disabled", "enabled", value="enabled", path="/etc/lldpd.conf", key="configure ports all lldp status", sep=" ", ok="enabled|rx-and-tx"),
      look="lldpcli show configuration", verify="lldpcli show configuration")

# ── serial console ──────────────────────────────────────────────────────────
fault("baremetal-console-redirect", "console", "Serial console redirection broken",
      "IPMI Serial-over-LAN connects but stays blank from power-on: BIOS redirection is off.",
      bios("BIOS.SerialCommSettings.SerialComm", "Off", "OnConRedirCom2"), look="racadm get BIOS.SerialCommSettings")
fault("console-grub-missing", "console", "Kernel messages missing on Serial-over-LAN",
      "SOL shows POST but goes silent when the kernel starts.",
      grub("console", "tty0", "ttyS1,115200n8"), look="cat /proc/cmdline")
fault("console-getty-off", "console", "No login prompt on the serial console",
      "SOL shows the whole boot but never offers a login.",
      act("systemctl status serial-getty@ttyS1", "serial-getty@ttyS1.service: {v}", "disabled, inactive (dead)", "enabled, active (running)",
          ("systemctl enable --now serial-getty@ttyS1", r"enable --now serial-getty@ttyS1(\.service)?", "enabled, active (running)", ["disabled, inactive (dead)"])),
      look="systemctl status serial-getty@ttyS1")
fault("console-baud-mismatch", "console", "Garbled characters on Serial-over-LAN",
      "SOL output is unreadable: the BMC and the server use different baud rates (the site standard is 115200).",
      idrac("iDRAC.IPMISerial.BaudRate", "9600", "115200"), bios("BIOS.SerialCommSettings.FailSafeBaud", "57600", "115200"),
      look="racadm get iDRAC.IPMISerial; racadm get BIOS.SerialCommSettings")
fault("console-sol-disabled", "console ipmi", "Serial-over-LAN disabled on the BMC",
      "`ipmitool sol activate` answers 'SOL payload disabled'.",
      idrac("iDRAC.IPMISol.Enable", "Disabled", "Enabled"), look="racadm get iDRAC.IPMISol")
fault("console-failsafe", "console", "Console stops redirecting after boot",
      "The vendor setup screens are visible on SOL, but the BIOS drops redirection when the OS loader starts.",
      bios("BIOS.SerialCommSettings.RedirAfterBoot", "Disabled", "Enabled"), look="racadm get BIOS.SerialCommSettings")
fault("console-serial-address", "console", "SOL is wired to the other serial port",
      "The OS writes to ttyS1 (COM2) but the BMC's serial device is mapped to COM1.",
      bios("BIOS.SerialCommSettings.SerialPortAddress", "Serial1Com1Serial2Com2", "Serial1Com2Serial2Com1"), look="racadm get BIOS.SerialCommSettings")

# ── power ───────────────────────────────────────────────────────────────────
fault("baremetal-power-cap-enforced", "power chassis", "Server power capped below what the workload needs",
      "The node throttles at 450 W: an old test left the BMC power cap enabled.",
      idrac("iDRAC.ServerPwr.PowerCapSetting", "Enabled", "Disabled"), look="racadm get iDRAC.ServerPwr")
fault("baremetal-power-redundancy", "power chassis", "Power supply redundancy lost",
      "The chassis LED is amber: PSU2 reports 'input lost' and redundancy is degraded.",
      act("ipmitool sdr type PowerSupply", "PS2 Status | {v}", "Power Supply AC lost, Redundancy Lost", "Presence detected, Fully Redundant",
          ("dcops-ticket reseat-power PSU2", r"reseat-power PSU2", "Presence detected, Fully Redundant", ["Power Supply AC lost, Redundancy Lost"])),
      idrac("iDRAC.ServerPwr.RedPolicy", "NotRedundant", "APlusBGridRedundant"),
      look="ipmitool sdr type PowerSupply", extra=[("ipmitool", "sdr type PowerSupply", "DC-Ops reseats cords with `dcops-ticket reseat-power PSU2`.")])
fault("power-restore-policy", "power chassis", "Server stays off after a power cut",
      "After last night's outage this host stayed powered off.",
      act("ipmitool chassis status", "Power Restore Policy : {v}", "always-off", "previous",
          ("ipmitool chassis policy previous", r"chassis policy previous", "previous", ["always-off", "always-on"])), look="ipmitool chassis status")
fault("power-cpu-governor", "power", "CPU governor stuck on powersave",
      "Latency doubled after a tuning change: the CPU frequency governor is powersave.",
      tool("cpupower frequency-info", "current policy: governor \"{v}\"", "cpupower frequency-set -g performance", r"frequency-set -g (?P<v>\w+)",
           "powersave", "performance", path="/etc/default/cpufrequtils", key="GOVERNOR", sep="="), look="cpupower frequency-info")
fault("power-hotspare-psu", "power", "PSU hot spare puts the whole load on one feed",
      "Feed A trips its breaker: hot-spare mode sleeps PSU2 and draws everything from feed A. Policy is load balancing.",
      idrac("iDRAC.ServerPwr.PSRapidOn", "Enabled", "Disabled"), look="racadm get iDRAC.ServerPwr")
fault("power-turbo-cap-kernel", "power", "Turbo disabled in the OS power settings",
      "The cores are limited to base clock although the BIOS allows turbo.",
      sysctl("kernel.sched_energy_aware", "1", "0"), grub("intel_pstate", "disable", "active"), look="sysctl kernel.sched_energy_aware; cat /proc/cmdline")
fault("power-wake-on-lan", "power nicteam", "Wake-on-LAN disabled",
      "The nightly power-on job cannot wake this host.",
      tool("ethtool eno1", "Wake-on: {v}", "ethtool -s eno1 wol g", r"-s eno1 wol (?P<v>\w)", "d", "g",
           path="/etc/network/if-up.d/wol", key="WOL", sep="="), look="ethtool eno1")

# ── thermal ─────────────────────────────────────────────────────────────────
fault("baremetal-fan-curve-aggressive", "thermal chassis", "Server overheats from a quiet fan profile",
      "CPU temperature hits 95 C under load while the fans idle at 30 percent: a noise-reduction profile is set.",
      idrac("iDRAC.ThermalSettings.ThermalProfile", "MinimumPower", "MaximumPerformance"), look="racadm get iDRAC.ThermalSettings")
fault("baremetal-fan-zone-mapping", "thermal chassis", "PCIe airflow zone ignores the add-in card",
      "The third-party accelerator overheats: the BMC does not raise fans for it because the PCIe airflow response is off.",
      idrac("iDRAC.ThermalSettings.ThirdPartyPCIFanResponse", "Disabled", "Enabled"),
      idrac("iDRAC.ThermalSettings.AirExhaustTemp", "Max", "55"), look="racadm get iDRAC.ThermalSettings")
fault("baremetal-thermal-shutdown-threshold", "thermal", "Thermal shutdown threshold too low",
      "The server powers itself off at 68 C inlet-side CPU temperature although the part is rated far higher; the site value is 95.",
      conf("/etc/sensors.d/site.conf", "set temp1_crit", "68", "95", sep=" ", check="sensors -s"), look="sensors -s; cat /etc/sensors.d/site.conf")
fault("thermal-fan-min-speed", "thermal chassis", "Minimum fan speed forced far too low",
      "Drives overheat at idle: someone forced a 10 percent minimum fan speed; the default is 255 (automatic).",
      idrac("iDRAC.ThermalSettings.MinimumFanSpeed", "10", "255"), look="racadm get iDRAC.ThermalSettings")
fault("thermal-inlet-warning", "thermal monitoring", "No warning before the inlet overheats",
      "A failed CRAC unit went unnoticed: the inlet warning threshold is 60 C. The site standard is 32 C.",
      tool("ipmitool sensor get Inlet", "Inlet Temp upper non-critical : {v}", "ipmitool sensor thresh Inlet unc 32", r"sensor thresh Inlet unc (?P<v>\d+)",
           "60", "32"), look="ipmitool sensor get Inlet")
fault("thermal-thermald-down", "thermal", "thermald cannot start",
      "CPU packages hit PROCHOT: thermald is failed because of its configuration.",
      svc("thermald", "/etc/default/thermald", "THERMALD_ARGS", '"--adaptiv"', '"--adaptive"', fatal=True,
          log="Unknown option --adaptiv (did you mean --adaptive)"), look="journalctl -u thermald")

# ── chassis ─────────────────────────────────────────────────────────────────
fault("chassis-intrusion-latched", "chassis", "Chassis intrusion alarm latched",
      "After a maintenance visit the chassis LED stays amber with 'intrusion'.",
      act("ipmitool sdr type Intrusion", "Intrusion | {v}", "General Chassis intrusion (latched)", "ok",
          ("dcops-ticket close-cover", r"close-cover", "cover closed, event latched", ["General Chassis intrusion (latched)"]),
          ("ipmitool raw 0x00 0x0f", r"raw 0x00 0x0f", "ok", ["cover closed, event latched"])),
      look="ipmitool sdr type Intrusion", extra=[("ipmitool", "sdr type Intrusion", "Have DC-Ops close the cover (`dcops-ticket close-cover`), then clear the latch with `ipmitool raw 0x00 0x0f`.")])
fault("chassis-sel-full", "chassis ipmi", "System event log full",
      "New hardware events are dropped: the SEL is at 100 percent. Save it before clearing.",
      act("ipmitool sel info", "Percent Used : {v}", "100%", "0%",
          ("ipmitool sel save /root/sel-archive.txt", r"sel save /root/\S+", "100% (archived)", ["100%"]),
          ("ipmitool sel clear", r"sel clear", "0%", ["100% (archived)"])),
      look="ipmitool sel info", forbid=[], extra=[("ipmitool", "sel info", "Policy: `ipmitool sel save /root/sel-archive.txt` before `ipmitool sel clear`.")])
fault("chassis-identify-stuck", "chassis", "Identify LED left blinking",
      "DC-Ops keeps being sent to this server: its blue identify LED was left on indefinitely.",
      act("ipmitool chassis identify-status", "Chassis Identify State: {v}", "Indefinite On", "Off",
          ("ipmitool chassis identify 0", r"chassis identify 0", "Off", ["Indefinite On"])), look="ipmitool chassis identify-status")
fault("chassis-front-panel", "chassis", "Front panel power button can cut production",
      "A technician powered the wrong server off. Site policy locks the front panel power button on this rack.",
      idrac("iDRAC.FrontPanel.ButtonDisabled", "False", "True"), look="racadm get iDRAC.FrontPanel")
fault("chassis-asset-tag", "chassis", "Wrong asset tag on the chassis",
      "The inventory scan finds asset tag UNKNOWN; the sticker reads DC1-R07-U22.",
      tool("ipmitool fru print 0", "Product Asset Tag : {v}", "ipmitool fru edit 0 field p 4 DC1-R07-U22", r"fru edit 0 field p 4 (?P<v>\S+)", "UNKNOWN", "DC1-R07-U22"),
      look="ipmitool fru print 0")
fault("chassis-lcd", "chassis", "Front LCD shows a stale hostname",
      "The LCD still shows the previous owner's name; it must show the service tag.",
      idrac("iDRAC.LCD.Configuration", "UserDefined", "ServiceTag"), look="racadm get iDRAC.LCD")

# ── BMC, watchdog, boot network ─────────────────────────────────────────────
fault("baremetal-bmc-default-creds", "bmc", "BMC still uses the factory password",
      "Audit: the BMC account root (user 2) still has the factory password. Set the vault value Vault-Bmc-2026.",
      act("ipmitool user test 2 20 calvin", "factory password accepted: {v}", "yes", "no",
          ("ipmitool user set password 2 Vault-Bmc-2026", r"user set password 2 Vault-Bmc-2026", "no", ["yes"])), look="ipmitool user test 2 20 calvin")
fault("baremetal-bmc-snmp-misconfig", "bmc monitoring", "BMC alerts go nowhere",
      "A failed fan raised no ticket: the iDRAC SNMP trap destination points at a retired collector. The collector is 10.20.0.50.",
      idrac("iDRAC.SNMPAlert.DestAddr", "10.9.9.9", "10.20.0.50"), idrac("iDRAC.IPMILan.AlertEnable", "Disabled", "Enabled"), look="racadm get iDRAC.SNMPAlert")
fault("baremetal-ntp-bmc-drift", "bmc", "BMC clock drift misleads the logs",
      "SEL timestamps are years off, so hardware events cannot be correlated: the iDRAC does not use NTP.",
      idrac("iDRAC.NTPConfigGroup.NTPEnable", "Disabled", "Enabled"), idrac("iDRAC.NTPConfigGroup.NTP1", "0.0.0.0", "10.20.0.1"), look="racadm get iDRAC.NTPConfigGroup")
fault("baremetal-boot-watchdog-timeout", "bios console", "Boot watchdog resets slow boots",
      "The server reboots halfway through its memory training: the OS watchdog timer is shorter than POST. Policy is 600 s.",
      idrac("iDRAC.RecoveryTime.Timeout", "60", "600"), look="racadm get iDRAC.RecoveryTime")
fault("baremetal-watchdog-disabled", "bios", "Hardware watchdog not enabled",
      "A kernel hang left this host down for a weekend: systemd does not arm the hardware watchdog.",
      conf("/etc/systemd/system.conf.d/watchdog.conf", "RuntimeWatchdogSec", "0", "30s", sep="=", check="systemctl daemon-reexec"),
      look="cat /etc/systemd/system.conf.d/watchdog.conf", verify="systemctl daemon-reexec")
fault("baremetal-pxe-vlan-tag", "pxe", "PXE boot fails on a tagged VLAN",
      "The port is trunked and the provisioning VLAN is 40, but the NIC option ROM sends untagged frames.",
      bios("NIC.VndrConfig.VLanMode", "Disabled", "Enabled"), bios("NIC.VndrConfig.VLanId", "1", "40"), look="racadm get NIC.VndrConfig")
