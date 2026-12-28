"""GPU node topic faults: driver, CUDA, MIG, DCGM, container toolkit, power, thermal, scheduling, monitoring, nvidia-smi."""
import re

from . import gpu_model as M
from .gpu_fleet import device
from .gpu_topics import FAULTS
from .gpu_topics_dsl import act, bios, conf, fault, grub, idrac, mod, nvsmi, svc, sysctl, tool


def smi(key, topic, title, symptom, knob_key, bad, good, flag, **kw):
    fault(key, topic, title, symptom, nvsmi(knob_key, bad, good, flag), look="nvidia-smi -q", learn=title, verify="nvidia-smi", **kw)


def s(key, topic, title, symptom, service, path, name, bad, good, sep="=", log="", fatal=False, **kw):
    kw.setdefault("look", f"journalctl -u {service}; cat {path}")
    fault(key, topic, title, symptom, svc(service, path, name, bad, good, sep=sep, log=log, fatal=fatal), verify=f"systemctl status {service}", **kw)


def c(key, topic, title, symptom, path, name, bad, good, check, sep="=", **kw):
    kw.setdefault("look", f"{check}; cat {path}")
    fault(key, topic, title, symptom, conf(path, name, bad, good, sep=sep, check=check), verify=check, **kw)


# ── nvidia-smi ──────────────────────────────────────────────────────────────
smi("gpu-persistence-mode-off", "nvidia-smi drivers", "Persistence mode off causes start-up latency", "Each job waits several seconds for driver initialisation; persistence mode is off on every GPU.", "PERSISTENCE", "0", "1", "-pm")
smi("gpu-power-cap-cluster", "nvidia-smi power", "Power cap set too low cluster-wide", "Every GPU on the node is capped at 250 W although the SKU default is 400 W.", "POWER_LIMIT", "250", "400", "-pl")
smi("gpu-ecc-disabled", "nvidia-smi drivers", "ECC disabled on a critical node", "A memory-sensitive training node runs with ECC off.", "ECC", "0", "1", "-e")
smi("gpu-clock-locked-low", "nvidia-smi power", "Clocks locked at a low frequency", "Benchmarks run at a quarter speed: application clocks are locked at 510 MHz (0 removes the lock).", "LOCK_CLOCKS", "510", "0", "-lgc")
smi("smi-compute-mode", "nvidia-smi scheduling", "Exclusive compute mode blocks a second client", "The second inference worker fails with 'all CUDA-capable devices are busy': compute mode is Exclusive_Process.", "COMPUTE_MODE", "Exclusive_Process", "Default", "-c")
smi("smi-compute-prohibited", "nvidia-smi scheduling", "Compute mode prohibits every CUDA job", "All jobs fail with 'no CUDA-capable device is detected' while nvidia-smi lists the GPUs: compute mode is Prohibited.", "COMPUTE_MODE", "Prohibited", "Default", "-c")
smi("smi-temp-target-low", "nvidia-smi thermal", "Temperature target set far too low", "GPUs throttle at 65 C: a GPU target temperature was left set (0 restores the default).", "TEMP_TARGET", "65", "0", "-gtt")
smi("gpu-mig-not-enabled", "mig", "GPUs not partitioned for multi-tenant use", "Seven notebook users need isolated slices, but MIG mode is disabled.", "MIG", "0", "1", "-mig")
smi("mig-left-enabled", "mig", "MIG left enabled on a training node", "The 8-GPU training job sees only MIG devices: this node is for full GPUs.", "MIG", "1", "0", "-mig")

# ── drivers ─────────────────────────────────────────────────────────────────
fault("gpu-driver-blacklist-nouveau", "drivers", "Nouveau not blacklisted", "After the last kernel update nouveau grabbed a GPU at boot.",
      conf("/etc/modprobe.d/blacklist-nouveau.conf", "options nouveau modeset", "1", "0", sep="=", check="update-initramfs -u"),
      grub("nouveau.modeset", "1", "0"), look="lsmod; cat /etc/modprobe.d/blacklist-nouveau.conf", verify="update-initramfs -u")
fault("gpu-nvidia-smi-driver-not-loaded", "drivers nvidia-smi", "nvidia-smi cannot talk to the driver",
      "nvidia-smi fails: 'couldn't communicate with the NVIDIA driver'. The module is blacklisted and was unloaded.",
      conf("/etc/modprobe.d/zz-local.conf", "install nvidia", "/bin/false", "/sbin/modprobe --ignore-install nvidia", sep=" ", check="modprobe --show-depends nvidia"),
      act("dkms status nvidia", "nvidia/535.129.03: {v}", "built, not loaded", "built, loaded", ("modprobe nvidia", r"nvidia", "built, loaded", ["built, not loaded"])),
      look="dmesg; cat /etc/modprobe.d/zz-local.conf", verify="nvidia-smi")
s("gpu-driver-debug-logging", "drivers monitoring", "Driver debug logging fills the disk", "/var/log grows by 20 GB a day: GPU driver debug logging was left on.", "nvidia-persistenced-log", "/etc/default/nvidia-logging", "NVIDIA_DEBUG", "4", "0", log="verbose logging level in effect")
fault("gpu-driver-iommu-passthrough", "drivers", "GPU passthrough needs IOMMU", "vfio-pci cannot claim the GPU: the kernel was booted without IOMMU.",
      grub("intel_iommu", "off", "on"), grub("iommu", "", "pt"), look="cat /proc/cmdline; dmesg")
c("gpu-driver-secureboot", "drivers", "Driver rejected under Secure Boot", "modprobe fails with 'Key was rejected by service': DKMS signs with a key that is not enrolled.",
  "/etc/dkms/framework.conf", "mok_signing_key", "/var/lib/dkms/old-mok.key", "/var/lib/shim-signed/mok/MOK.priv", "dkms autoinstall")
c("gpu-driver-version-pin", "drivers cuda", "Unattended upgrade replaced the driver", "An automatic update moved the driver and broke CUDA. The fleet pin for branch 535 must hold at priority 1001.",
  "/etc/apt/preferences.d/nvidia-pin", "Pin-Priority", "100", "1001", "apt-get update", sep=": ")
s("gpu-driver-fabric-mismatch", "drivers", "Fabric manager pinned to the wrong branch", "nv-fabricmanager refuses to start against this driver: its service pins an older branch.", "nvidia-fm-pin", "/etc/default/nvidia-fabricmanager-pin", "FM_BRANCH", "525", "535", fatal=True, log="fabric manager branch does not match the driver (535.129.03)")
fault("gpu-driver-library-version-mismatch", "drivers cuda", "A stale CUDA driver library shadows the installed one",
      "CUDA programs fail with 'driver/library version mismatch': an old libcuda is found first.",
      conf("/etc/ld.so.conf.d/000-old-nvidia.conf", "include_dir", "/opt/nvidia-470/lib", "/usr/lib/x86_64-linux-gnu", sep=" ", check="ldconfig"),
      look="ldconfig -p; cat /etc/ld.so.conf.d/000-old-nvidia.conf", verify="ldconfig")
fault("gpu-driver-mode-wddm", "drivers", "GPUs held by a display manager instead of compute",
      "A desktop session came with the last image: Xorg occupies the GPUs on a headless compute node.",
      act("systemctl get-default", "{v}", "graphical.target", "multi-user.target", ("systemctl set-default multi-user.target", r"set-default multi-user\.target", "multi-user.target", ["graphical.target"])),
      act("systemctl is-active gdm", "{v}", "active", "inactive", ("systemctl disable --now gdm", r"disable --now gdm", "inactive", ["active"])),
      look="systemctl get-default", verify="systemctl get-default")
c("gpu-driver-runtime-mismatch", "drivers cuda container-toolkit", "Container image needs a newer CUDA than the driver", "The service image is built for CUDA 12.4 but this node's driver supports 12.2. Deploy the cu122 build.",
  "/opt/app/compose.env", "IMAGE_TAG", "2.3.0-cu124", "2.3.0-cu122", "docker compose config")
fault("drv-modeset", "drivers", "DRM modeset option wrong for a compute node", "nvidia_drm modeset=1 keeps the module busy so upgrades cannot unload it.",
      mod("nvidia_drm", "modeset", "1", "0"), look="cat /sys/module/nvidia_drm/parameters/modeset")

# ── CUDA ────────────────────────────────────────────────────────────────────
fault("gpu-cuda-toolkit-path", "cuda", "CUDA toolkit not on PATH", "`nvcc: command not found` for every user although /usr/local/cuda-12.2 is installed.",
      conf("/etc/profile.d/cuda.sh", "export PATH", "$PATH:/usr/local/cuda/bin", "$PATH:/usr/local/cuda-12.2/bin", sep="=", check="bash -lc nvcc"),
      conf("/etc/ld.so.conf.d/cuda.conf", "libdir", "/usr/local/cuda/lib64", "/usr/local/cuda-12.2/lib64", sep=" ", check="ldconfig"),
      look="cat /etc/profile.d/cuda.sh; ldconfig -p", verify="ldconfig")
c("gpu-cuda-arch-mismatch", "cuda", "Binary built for the wrong GPU architecture", "The job fails with 'no kernel image is available for execution on the device': it was built for sm_90 and these are A100s (sm_80).",
  "/opt/build/build.env", "CUDA_ARCH", "sm_90", "sm_80", "make -C /opt/build")
c("cuda-visible-devices", "cuda scheduling", "CUDA sees only one GPU", "Every job lands on GPU 0: a profile script exports a single visible device.",
  "/etc/profile.d/zz-gpu.sh", "export CUDA_VISIBLE_DEVICES", "0", "0,1,2,3,4,5,6,7", "bash -lc env")
c("cuda-device-order", "cuda", "CUDA device numbering differs from nvidia-smi", "Jobs pinned to 'GPU 2' run on another card: the enumeration order is FASTEST_FIRST.",
  "/etc/profile.d/cuda-order.sh", "export CUDA_DEVICE_ORDER", "FASTEST_FIRST", "PCI_BUS_ID", "bash -lc env")
c("cuda-alternatives", "cuda", "Wrong default CUDA toolkit selected", "The project needs CUDA 12.2 but /usr/local/cuda still points at 11.8.",
  "/etc/alternatives.d/cuda", "current", "/usr/local/cuda-11.8", "/usr/local/cuda-12.2", "update-alternatives --display cuda", sep=" ")
s("gpu-cuda-mps-memory-limit", "cuda scheduling", "MPS clients starve each other", "One MPS client takes all device memory: no pinned device memory limit is set.", "nvidia-mps", "/etc/default/nvidia-mps", "CUDA_MPS_PINNED_DEVICE_MEM_LIMIT", "0", "0=20G", log="MPS control daemon configured")
s("gpu-mps-not-enabled", "cuda scheduling", "MPS not enabled for multi-tenant use", "Small inference jobs time-slice the GPU: the MPS control daemon is disabled.", "nvidia-mps", "/etc/default/nvidia-mps-enable", "MPS_ENABLED", "no", "yes", log="MPS control daemon")
s("gpu-mps-pipe-dir", "cuda scheduling", "MPS pipe directory mismatch", "Clients cannot reach the MPS daemon: its pipe directory differs from what clients use (/tmp/nvidia-mps).", "nvidia-mps", "/etc/default/nvidia-mps-pipe", "CUDA_MPS_PIPE_DIRECTORY", "/var/run/mps-old", "/tmp/nvidia-mps", log="MPS control daemon pipe directory")

# ── container toolkit ───────────────────────────────────────────────────────
CT = "/etc/nvidia-container-runtime/config.toml"
s("gpu-container-toolkit-runtime", "container-toolkit", "NVIDIA container runtime not the default", "Pods without a runtimeClass start without GPUs: containerd's default runtime for this node is runc.", "nvidia-ctk-apply", "/etc/nvidia-container-toolkit/apply.env", "DEFAULT_RUNTIME", "runc", "nvidia", log="runtime configuration applied")
c("gpu-cgroup-device-denied", "container-toolkit", "Containers denied the GPU by cgroup rules", "Containers fail with 'Failed to initialize NVML: Unknown Error': the toolkit is told to skip cgroup setup.",
  CT, "no-cgroups =", "true", "false", "nvidia-ctk config --dry-run", sep=" ")
c("gpu-cgroups-v2-mismatch", "container-toolkit", "Toolkit ldcache path wrong after cgroups v2 upgrade", "After the OS upgrade GPU containers fail at the prestart hook: ldconfig points at a missing binary.",
  CT, "ldconfig =", '"@/sbin/ldconfig.real.old"', '"@/sbin/ldconfig.real"', "nvidia-container-cli info", sep=" ")
c("ctk-visible-devices", "container-toolkit", "Container sees no GPUs", "The service container starts but lists no devices: NVIDIA_VISIBLE_DEVICES is void.",
  "/opt/app/app.env", "NVIDIA_VISIBLE_DEVICES", "void", "all", "docker compose config")
c("ctk-capabilities", "container-toolkit", "nvidia-smi missing inside the container", "CUDA works but `nvidia-smi` is not found in the container: the utility capability is not requested.",
  "/opt/app/caps.env", "NVIDIA_DRIVER_CAPABILITIES", "compute", "compute,utility", "docker compose config")
c("ctk-cdi-stale", "container-toolkit", "Stale CDI specification", "Podman fails with 'unresolvable CDI devices nvidia.com/gpu=all': the generated spec lists an old driver path.",
  "/etc/cdi/nvidia.yaml", "driverRoot", "/opt/old-driver", "/", "nvidia-ctk cdi list", sep=": ")
c("gpu-shared-memory-limit", "container-toolkit scheduling", "Container shared memory too small", "Data loader workers die with 'Bus error': the container has the 64 MB default /dev/shm.",
  "/opt/app/shm.env", "SHM_SIZE", "64m", "16g", "docker compose config")
c("ctk-swarm-envvar", "container-toolkit", "Runtime ignores the scheduler's GPU assignment", "Every container gets all GPUs: unprivileged env var selection is still accepted.",
  CT, "accept-nvidia-visible-devices-envvar-when-unprivileged =", "true", "false", "nvidia-ctk config --dry-run", sep=" ")

# ── DCGM and monitoring ─────────────────────────────────────────────────────
s("gpu-dcgm-exporter-config", "dcgm monitoring", "DCGM exporter reads a missing counters file", "GPU panels are empty: dcgm-exporter cannot open its counters file.", "dcgm-exporter-cfg", "/etc/default/dcgm-exporter", "DCGM_EXPORTER_COLLECTORS", "/etc/dcgm-exporter/missing.csv", "/etc/dcgm-exporter/default-counters.csv", fatal=True, log="could not read collectors file")
s("gpu-dcgm-exporter-no-metrics", "dcgm monitoring", "DCGM exporter listens on the wrong port", "Prometheus scrapes :9400 and gets connection refused.", "dcgm-exporter-cfg", "/etc/default/dcgm-exporter-listen", "DCGM_EXPORTER_LISTEN", ":9500", ":9400", log="exporter listening")
s("gpu-monitoring-interval", "monitoring dcgm", "Telemetry sampled too coarsely", "Short power spikes are invisible: DCGM collects every 60 s; the standard is 1000 ms.", "dcgm-exporter-cfg", "/etc/default/dcgm-exporter-interval", "DCGM_EXPORTER_INTERVAL", "60000", "1000", log="collect interval")
s("gpu-telemetry-export-tls", "monitoring", "GPU telemetry exported without TLS", "Security finding: the telemetry forwarder sends GPU metrics in clear text.", "telemetry-forwarder", "/etc/telemetry/forwarder.conf", "tls_enabled", "false", "true", log="exporting to collector")
s("gpu-xid-errors-logging", "monitoring", "XID errors never reach the log pipeline", "A GPU threw XID errors for days unnoticed: the log shipper filters out NVRM lines.", "vector", "/etc/vector/gpu.env", "EXCLUDE_PATTERN", "NVRM", "audit", log="pipeline loaded")
c("mon-alert-threshold", "monitoring thermal", "GPU temperature alert can never fire", "A node overheated without a page: the alert threshold is above the GPU shutdown temperature.",
  "/etc/prometheus/rules/gpu.yml", "    expr", "DCGM_FI_DEV_GPU_TEMP > 110", "DCGM_FI_DEV_GPU_TEMP > 83", "promtool check rules /etc/prometheus/rules/gpu.yml", sep=": ")
c("mon-alert-for", "monitoring", "XID alert waits an hour before firing", "The XID alert uses a one-hour 'for' clause; it must be 1m.",
  "/etc/prometheus/rules/xid.yml", "    for", "1h", "1m", "promtool check rules /etc/prometheus/rules/xid.yml", sep=": ")
s("mon-retention", "monitoring", "Metric history kept only two hours", "Nobody can investigate last night's incident: Prometheus retention is 2h.", "prometheus-args", "/etc/default/prometheus", "RETENTION", "2h", "15d", log="TSDB retention")
s("dcgm-hostengine-bind", "dcgm", "Remote DCGM clients are refused", "The fleet health collector cannot reach nv-hostengine: it listens on loopback only. It must bind 0.0.0.0 (firewalled upstream).", "nv-hostengine-cfg", "/etc/default/nvidia-dcgm", "BIND_INTERFACE", "127.0.0.1", "0.0.0.0", log="host engine listening")
c("dcgm-health-watches", "dcgm monitoring", "DCGM health watches disabled", "`dcgmi health` reports nothing: the watch set in the health job is empty (standard: a, all watches).",
  "/etc/dcgm/health.conf", "WATCHES", "none", "a", "dcgmi health --fetch")
c("dcgm-field-missing", "dcgm monitoring", "ECC double-bit counter not exported", "The ECC dashboard is blank: the DBE counter is commented out of the exporter's field list.",
  "/etc/dcgm-exporter/ecc-fields.csv", "DCGM_FI_DEV_ECC_DBE_VOL_TOTAL, counter,", "disabled", "Total double-bit volatile ECC errors", "dcgmi dmon -c 1", sep=" ")
c("dcgm-diag-config", "dcgm", "Scheduled DCGM diagnostic runs only the deployment check", "The weekly job runs level 1; the runbook requires the medium run (level 2).",
  "/etc/dcgm/diag.conf", "RUN_LEVEL", "1", "2", "dcgmi diag -r config")
s("gpu-dcgm-diag-r1-fail", "dcgm", "DCGM level 1 diagnostic fails", "`dcgmi diag -r 1` fails the deployment check 'persistence mode': the persistence daemon runs with --no-persistence-mode.", "nvidia-persistenced-cfg", "/etc/default/nvidia-persistenced", "PERSISTENCED_ARGS", "--no-persistence-mode", "--persistence-mode", log="daemon started")
fault("gpu-dcgm-diag-r2-fail", "dcgm", "DCGM level 2 diagnostic fails on PCIe", "`dcgmi diag -r 2` fails the PCIe bandwidth test: a BIOS setting forces the slot to Gen1.",
      bios("BIOS.IntegratedDevices.Slot1LinkSpeed", "Gen1", "Auto"), look="racadm get BIOS.IntegratedDevices")
fault("gpu-dcgm-diag-r4-fail", "dcgm thermal", "DCGM extended diagnostic fails on thermals", "`dcgmi diag -r 4` aborts on thermal violations: the server fan profile is set to minimum power.",
      idrac("iDRAC.ThermalSettings.ThermalProfile", "MinimumPower", "MaximumPerformance"), look="nvidia-smi -q -d TEMPERATURE; racadm get iDRAC.ThermalSettings")
s("gpu-dcgmi-discovery-missing-gpu", "dcgm", "DCGM discovery shows fewer GPUs", "`dcgmi discovery -l` lists 7 of 8 GPUs: the DCGM service restricts visible devices.", "nv-hostengine-cfg", "/etc/default/nvidia-dcgm-env", "CUDA_VISIBLE_DEVICES", "0,1,2,3,4,5,6", "all", log="discovered devices")

# ── MIG ─────────────────────────────────────────────────────────────────────
MP = "/etc/nvidia-mig-manager/config.env"
s("gpu-mig-profile-wrong", "mig", "MIG manager applies the wrong layout", "Users need seven 1g.10gb slices; the MIG manager applies all-3g.40gb.", "nvidia-mig-manager", MP, "MIG_CONFIG", "all-3g.40gb", "all-1g.10gb", log="applying configuration")
s("gpu-mig-instance-profile-mismatch", "mig", "MIG profile name does not exist on this GPU", "mig-manager fails: the configuration names a profile of another GPU model (A100 80GB offers 1g.10gb, not 1g.5gb).", "nvidia-mig-manager", "/etc/nvidia-mig-manager/profile.env", "PROFILE", "1g.5gb", "1g.10gb", fatal=True, log="error: profile 1g.5gb is not supported by this GPU")
s("mig-strategy-none", "mig", "Device plugin hides MIG devices", "MIG slices exist but Kubernetes advertises no MIG resources: the device plugin strategy is none.", "nvidia-device-plugin-cfg", "/etc/nvidia/device-plugin.env", "MIG_STRATEGY", "none", "mixed", log="plugin configured")
c("mig-uuid-stale", "mig", "Service pinned to a MIG device that no longer exists", "The inference service fails with 'invalid device ordinal': it pins an old MIG UUID.",
  "/opt/app/mig.env", "CUDA_VISIBLE_DEVICES", "MIG-00000000-dead", "MIG-4f2a9c1e-0b7d", "nvidia-smi -L")
c("mig-dcgm-profiling", "mig monitoring", "No per-slice utilisation metrics", "MIG dashboards are blank: the profiling metric DCGM_FI_PROF_GR_ENGINE_ACTIVE is not collected.",
  "/etc/dcgm-exporter/mig-fields.env", "PROFILING_METRICS", "off", "on", "dcgmi profile -l")
c("mig-k8s-resource", "mig scheduling", "Pod requests a MIG resource the node does not have", "The notebook pod is Pending: it requests nvidia.com/mig-2g.20gb but the node is sliced into 1g.10gb.",
  "/opt/k8s/notebook.yaml", "        nvidia.com/mig-resource", "mig-2g.20gb", "mig-1g.10gb", "kubectl apply --dry-run=client -f /opt/k8s/notebook.yaml", sep=": ")

# ── power and thermal on the GPU node ───────────────────────────────────────
s("gpu-persistence-daemon-config", "power drivers", "Persistence daemon misconfigured", "nvidia-persistenced runs as a user that does not exist and fails.", "nvidia-persistenced-user", "/etc/default/nvidia-persistenced-user", "PERSISTENCED_USER", "nvpd", "nvidia-persistenced", fatal=True, log="failed to find user ID of user 'nvpd'")
s("gpu-power-boot-service", "power", "Idle power never drops", "Idle nodes draw full power: the tuning agent forces maximum performance mode.", "gpu-power-agent", "/etc/default/gpu-power-agent", "POWERMIZER_MODE", "max", "adaptive", log="agent applied mode")
s("gpu-fan-policy-passive", "thermal", "GPU fans stuck in passive policy", "Air-cooled GPUs reach 89 C while their fans idle: the fan control agent is in passive mode.", "gpu-fan-agent", "/etc/default/gpu-fan-agent", "FAN_POLICY", "passive", "auto", log="fan policy")
fault("gpu-thermal-throttle-hbm-overheat", "thermal", "HBM overheating from a low fan floor", "HBM temperature throttles the GPUs: the minimum fan speed was forced to 20 percent (255 = automatic).",
      idrac("iDRAC.ThermalSettings.MinimumFanSpeed", "20", "255"), look="nvidia-smi -q -d TEMPERATURE; racadm get iDRAC.ThermalSettings")
c("thermal-job-guard", "thermal scheduling", "Scheduler never drains overheating nodes", "Jobs keep landing on a hot node: the health-check thermal limit is 105 C; the site limit is 85.",
  "/etc/slurm/healthcheck.conf", "MAX_GPU_TEMP", "105", "85", "scontrol show config")

# ── scheduling ──────────────────────────────────────────────────────────────
c("gpu-batch-scheduler-binding", "scheduling", "Scheduler allocates GPUs it cannot isolate", "Jobs see each other's GPUs: Slurm cgroup device constraint is off.",
  "/etc/slurm/cgroup.conf", "ConstrainDevices", "no", "yes", "scontrol reconfigure")
c("gpu-affinity-hyperthreading", "scheduling", "Data loader pinned to hyper-thread siblings", "Loader throughput is half: its CPU list pairs siblings (0,64,1,65) instead of physical cores 0-3.",
  "/etc/slurm/loader.env", "CPU_BIND", "0,64,1,65", "0,1,2,3", "scontrol show config")
c("gpu-topology-numa-pinning", "scheduling", "GPU jobs not NUMA-aligned", "GPU 4-7 jobs run on socket 0 cores: the gres definition declares the wrong cores for /dev/nvidia4-7.",
  "/etc/slurm/gres.conf", "Name=gpu File=/dev/nvidia[4-7] Cores", "0-31", "32-63", "slurmd -G")
c("sched-gres-count", "scheduling", "Node drained: GRES count mismatch", "Slurm drains the node with 'gres/gpu count reported lower than configured'.",
  "/etc/slurm/node.conf", "Gres", "gpu:16", "gpu:8", "scontrol show node")
c("sched-default-mem", "scheduling", "One job takes all host memory", "A single 1-GPU job is granted all node memory, so seven GPUs sit idle.",
  "/etc/slurm/partition.conf", "DefMemPerGPU", "0", "64000", "scontrol show config")
fault("sched-node-drained", "scheduling", "Healthy node left drained", "gpu-node-07 was repaired on Friday and is still drained, so the queue is stuck.",
      act("sinfo -N", "gpu-node-07  gpu  {v}", "drain", "idle", ("scontrol update nodename=gpu-node-07 state=resume", r"update [Nn]ode[Nn]ame=gpu-node-07 [Ss]tate=(resume|RESUME)", "idle", ["drain"])), look="sinfo -N")
c("sched-timeslicing", "scheduling", "No time slicing for notebook pods", "Only 8 notebook pods schedule on an 8-GPU node; the team needs 4 replicas per GPU.",
  "/etc/nvidia/time-slicing.yaml", "      replicas", "1", "4", "kubectl describe node", sep=": ")
s("gpu-cgroup-memory-accounting", "scheduling monitoring", "GPU job host memory is not accounted", "Jobs exceed their memory requests unnoticed: memory accounting is off for the job slice.", "slurmd-cfg", "/etc/default/slurmd-accounting", "MEMORY_ACCOUNTING", "no", "yes", log="cgroup plugin loaded")

# ── distributed / peer-to-peer ──────────────────────────────────────────────
c("gpu-p2p-disabled", "scheduling cuda", "GPU peer-to-peer transfers disabled", "All-reduce goes through host memory: the NCCL profile disables P2P.",
  "/etc/profile.d/nccl-p2p.sh", "export NCCL_P2P_DISABLE", "1", "0", "bash -lc env")
c("gpu-nccl-ib-disabled", "cuda scheduling", "Multi-node training ignores InfiniBand", "Training runs at Ethernet speed: InfiniBand is disabled in the NCCL profile.",
  "/etc/profile.d/nccl-ib.sh", "export NCCL_IB_DISABLE", "1", "0", "bash -lc env")
c("gpu-nccl-allreduce-hang", "cuda scheduling", "NCCL all-reduce hangs across nodes", "Ranks hang in init: NCCL picks the docker0 bridge for bootstrap.",
  "/etc/profile.d/nccl-net.sh", "export NCCL_SOCKET_IFNAME", "docker0", "eth0", "bash -lc env")
fault("gpu-dmabuf-permissions", "drivers container-toolkit", "Service user cannot open the GPU device nodes", "The inference service user gets 'permission denied' on /dev/nvidia0: the udev rule makes the nodes root-only.",
      conf("/etc/udev/rules.d/70-nvidia.rules", 'KERNEL=="nvidia*", MODE', '"0600"', '"0660", GROUP="video"', sep="=", check="udevadm trigger"),
      look="id; cat /etc/udev/rules.d/70-nvidia.rules", verify="udevadm trigger")

# ── hardware error handling ─────────────────────────────────────────────────


def rma(key, topic, title, symptom, cmd, label, bad, good, *steps, **kw):
    fault(key, topic, title, symptom, act(cmd, label + ": {v}", bad, good, *steps), look=cmd, verify=cmd, **kw)


rma("gpu-b300-hbm-ecc-threshold", "nvidia-smi", "HBM ECC count over the retirement threshold", "GPU 3 has exceeded the row-remap threshold and must be swapped. Drain the node first.",
    "nvidia-smi -q -i 3 -d ROW_REMAPPER", "GPU 3 row remapper", "threshold exceeded, node in service", "0 remapped rows, node in service",
    ("kubectl drain gpu-node-07 --ignore-daemonsets", r"drain gpu-node-07.*", "threshold exceeded, node drained", ["threshold exceeded, node in service"]),
    ("dcops-ticket replace-gpu 3", r"replace-gpu 3", "0 remapped rows, node drained", ["threshold exceeded, node drained"]),
    ("kubectl uncordon gpu-node-07", r"uncordon gpu-node-07", "0 remapped rows, node in service", ["0 remapped rows, node drained"]),
    extra=[("nvidia-smi", r"-q -i 3 -d ROW_REMAPPER", "Runbook: kubectl drain gpu-node-07 --ignore-daemonsets; dcops-ticket replace-gpu 3; kubectl uncordon gpu-node-07")])
rma("gpu-ecc-pages-retired", "nvidia-smi dcgm", "GPU close to its retired page limit", "GPU 1 has 60 retired pages (limit 64); replace it before it fails in a job.",
    "nvidia-smi -q -i 1 -d PAGE_RETIREMENT", "GPU 1 retired pages", "60 (near limit), node in service", "0, node in service",
    ("kubectl drain gpu-node-07 --ignore-daemonsets", r"drain gpu-node-07.*", "60 (near limit), node drained", ["60 (near limit), node in service"]),
    ("dcops-ticket replace-gpu 1", r"replace-gpu 1", "0, node drained", ["60 (near limit), node drained"]),
    ("kubectl uncordon gpu-node-07", r"uncordon gpu-node-07", "0, node in service", ["0, node drained"]),
    sku="v100-pcie-32",
    extra=[("nvidia-smi", r"-q -i 1 -d PAGE_RETIREMENT", "Runbook: drain, dcops-ticket replace-gpu 1, uncordon")])
rma("gpu-h200-hbm3e-row-remap-pending", "nvidia-smi", "Row remap pending until a GPU reset", "GPU 2 shows a pending row remap; it takes effect only after a GPU reset with the clients stopped.",
    "nvidia-smi --query-remapped-rows=gpu_bus_id,remapped_rows.pending --format=csv", "GPU 2 remap pending", "Yes, clients running", "No",
    ("systemctl stop inference-worker", r"stop inference-worker", "Yes, clients stopped", ["Yes, clients running"]),
    ("nvidia-smi --gpu-reset -i 2", r"(--gpu-reset -i 2|-r -i 2|-i 2 (-r|--gpu-reset))", "No", ["Yes, clients stopped"]),
    sku="h200-141",
    extra=[("nvidia-smi", r"--query-remapped-rows=.*", "Stop the client service (inference-worker) before resetting GPU 2.")])
rma("gpu-h100-hbm3-ecc-uncorrectable", "nvidia-smi dcgm", "Uncorrectable HBM3 ECC errors", "Jobs on GPU 5 die with XID 48. Run the reset, confirm, and RMA if errors persist.",
    "nvidia-smi -q -i 5 -d ECC", "GPU 5 volatile DBE", "14, clients running", "0 (replacement GPU)",
    ("kubectl drain gpu-node-07 --ignore-daemonsets", r"drain gpu-node-07.*", "14, node drained", ["14, clients running"]),
    ("nvidia-smi --gpu-reset -i 5", r"(--gpu-reset -i 5|-r -i 5)", "3 after reset (persisting)", ["14, node drained"]),
    ("dcops-ticket replace-gpu 5", r"replace-gpu 5", "0 (replacement GPU)", ["3 after reset (persisting)"]),
    sku="h100-80",
    extra=[("nvidia-smi", r"-q -i 5 -d ECC", "Runbook: drain, reset GPU 5, re-read; if errors persist, dcops-ticket replace-gpu 5")])
rma("gpu-xid-48-dbe-ecc", "nvidia-smi", "XID 48 double-bit ECC error", "dmesg shows Xid 48 on GPU 6. Capture the evidence, drain and reset.",
    "nvidia-smi -q -i 6 -d ECC", "GPU 6 state", "Xid 48, in service", "reset, errors cleared, in service",
    ("nvidia-bug-report.sh --output-file /root/xid48.log.gz", r"--output-file /root/\S+", "Xid 48, evidence captured", ["Xid 48, in service"]),
    ("kubectl drain gpu-node-07 --ignore-daemonsets", r"drain gpu-node-07.*", "Xid 48, drained", ["Xid 48, evidence captured"]),
    ("nvidia-smi --gpu-reset -i 6", r"(--gpu-reset -i 6|-r -i 6)", "reset, errors cleared, drained", ["Xid 48, drained"]),
    ("kubectl uncordon gpu-node-07", r"uncordon gpu-node-07", "reset, errors cleared, in service", ["reset, errors cleared, drained"]),
    extra=[("nvidia-smi", r"-q -i 6 -d ECC", "Runbook: nvidia-bug-report.sh --output-file /root/xid48.log.gz, drain, reset GPU 6, uncordon")])
rma("gpu-vbios-mismatch", "drivers nvidia-smi", "vBIOS differs from the fleet", "GPU 7 runs vBIOS 92.00.19; the fleet baseline is 92.00.45.",
    "nvidia-smi --query-gpu=vbios_version -i 7 --format=csv,noheader", "GPU 7 vBIOS", "92.00.19.00.01", "92.00.45.00.03",
    ("nvflash --index=7 /srv/firmware/gpu-92.00.45.rom", r"--index=7 /srv/firmware/gpu-92\.00\.45\.rom", "92.00.45.00.03 (reboot required)", ["92.00.19.00.01"]),
    ("reboot", r"", "92.00.45.00.03", ["92.00.45.00.03 (reboot required)"]),
    extra=[("nvidia-smi", r"--query-gpu=vbios_version.*", "Approved image: /srv/firmware/gpu-92.00.45.rom (flash with nvflash --index=7, then reboot)")])

rma("gpu-h100-fallen-off-bus-pcie", "nvidia-smi", "H100 fell off the PCIe bus", "lspci shows GPU 4 with rev ff after an XID 79. Drain, then cold reset the host; capture the logs first.",
    "nvidia-smi -q -i 4 -d PCIE", "GPU 4", "off the bus, node in service", "present Gen5 x16, node in service",
    ("kubectl drain gpu-node-07 --ignore-daemonsets", r"drain gpu-node-07.*", "off the bus, node drained", ["off the bus, node in service"]),
    ("ipmitool chassis power cycle", r"chassis power cycle", "present Gen5 x16, node drained", ["off the bus, node drained"]),
    ("kubectl uncordon gpu-node-07", r"uncordon gpu-node-07", "present Gen5 x16, node in service", ["present Gen5 x16, node drained"]),
    sku="h100-80",
    extra=[("nvidia-smi", r"-q -i 4 -d PCIE", "Runbook: drain, ipmitool chassis power cycle (a warm reboot keeps the card lost), uncordon")])
rma("gpu-nvlink-lane-down-h100", "nvidia-smi", "H100 NVLink lane down", "nvidia-smi nvlink reports link 7 of GPU 2 inactive; the fabric recovers with a GPU reset after clients stop.",
    "nvidia-smi nvlink --status -i 2 -l 7", "GPU 2 link 7", "<inactive>, clients running", "26.562 GB/s",
    ("systemctl stop inference-worker", r"stop inference-worker", "<inactive>, clients stopped", ["<inactive>, clients running"]),
    ("nvidia-smi --gpu-reset -i 2", r"(--gpu-reset -i 2|-r -i 2)", "26.562 GB/s", ["<inactive>, clients stopped"]),
    sku="h100-80",
    extra=[("nvidia-smi", r"nvlink --status -i 2 -l 7", "Stop the client service (inference-worker), then reset GPU 2.")])

smi("gpu-power-cap-too-low-throttle", "power nvidia-smi", "Power cap set too low throttles the GPUs", "Training steps take 2.3 times longer: every GPU reports SW power cap active at 150 W.", "POWER_LIMIT", "150", "400", "-pl")


# ── the part each fault needs ───────────────────────────────────────────────
def _lane_down(S, value):
    device.set_link_down(S["gpus"][2], 7 if "inactive" in value else None)


FAULTS["gpu-nvlink-lane-down-h100"].knobs[0].effect = _lane_down


def _off_bus(S, value):
    lost = value.startswith("off the bus")
    S["gpus"][4]["off_bus"] = S["gpus"][4]["sticky_off_bus"] = lost  # only the chassis power cycle brings it back


def _remap_pending(S, value):
    """GPU 2: the model's remapper and the client that blocks the reset follow the ticket's state."""
    S["gpus"][2]["remap"] = {"cor": 0, "unc": 1, "pending": value != "No"}
    S["procs"] = [p for p in S["procs"] if p["cmd"] != "inference-worker"]
    if value == "Yes, clients running":
        M.add_proc(S, "vllm", "inference-worker", "inference-worker", 2, 18240, 0)


FAULTS["gpu-h100-fallen-off-bus-pcie"].knobs[0].effect = _off_bus
# nvidia-smi answers from the node model for this one, not from the lab's state label.
FAULTS["gpu-h200-hbm3e-row-remap-pending"].knobs[0].effect = _remap_pending
FAULTS["gpu-h200-hbm3e-row-remap-pending"].knobs[0].show = []
# These quote A100 facts (400 W default, sm_80, the A100 vBIOS image, A100 MIG profile names).
for _key, _fault in FAULTS.items():
    if _key in ("gpu-power-cap-cluster", "gpu-power-cap-too-low-throttle", "gpu-cuda-arch-mismatch") or (
            _fault.topic.startswith("mig") and not _fault.sku):
        _fault.sku = "a100-80"
