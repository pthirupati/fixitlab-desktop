"""AI infrastructure topic faults: ROCm, Packer, AWX, Terraform, VyOS, Kubernetes, vLLM, image and DC-ops tooling."""
from .gpu_fleet import load_fleet
from .gpu_topics_dsl import Knob, act, bios, conf, fault, grub, idrac, mod, svc, sysctl, tool

# ── ROCm / amdgpu (MI300X). The tools are the AMD provider's (gpu_fleet.amd); each fault changes the device record ──
AMD = "gpu-node-07 is an AMD Instinct MI300X host (8 accelerators, ROCm). "


def rocm(key, title, symptom, *knobs, **kw):
    fault(key, "rocm", title, AMD + symptom, *knobs, **kw)


def on_node(knob, change):
    """``change(node, value)`` keeps the AMD device record in step with the knob."""
    knob.effect = lambda S, value: change(load_fleet(S), value)
    return knob


def _amdgpu_loaded(S, value):
    load_fleet(S)["driver_loaded"] = value == "loaded"
    S["drv"]["modules"] = ["amdgpu"] if value == "loaded" else []


def with_effect(knob, effect):
    knob.effect = effect
    return knob


def from_tool(knob):
    """The provider renders this knob's state, so the knob has no canned answer of its own."""
    knob.show = []
    return knob


def cards(field, convert=lambda v: v):
    def change(node, value):
        for g in node["gpus"]:
            g[field] = convert(value)
    return change


def setting(set_cmd, pattern, legacy, legacy_pattern, bad, good, **kw):
    """A card setting changed with amd-smi (taught first) or with the older rocm-smi flag."""
    kn = from_tool(tool("", "", set_cmd, pattern, bad, good, **kw))
    kn.sets.append((legacy, legacy_pattern, None))
    return kn


GPUS = r"(?:(?:-g|--gpu) all )?"


rocm("gpu-rocm-kfd-permissions", "Users denied access to /dev/kfd", "rocminfo fails for the service user with 'Unable to open /dev/kfd': it is not in the render and video groups.",
     on_node(act("id vllm", "uid=999(vllm) gid=999(vllm) groups={v}", "999(vllm)", "999(vllm),44(video),109(render)",
                 ("usermod -aG render,video vllm", r"-a ?-?G (render,video|video,render) vllm", "999(vllm),44(video),109(render)", ["999(vllm)"])),
             lambda n, v: n.update(kfd_groups="render" in v)), look="rocminfo; id vllm")
rocm("gpu-amd-mi300-rocm-driver-mismatch", "ROCm userspace newer than the amdgpu driver",
     "After a ROCm 6.2 userspace upgrade, hipInfo fails: the amdgpu DKMS driver still comes from the ROCm 5.7 release, more than two releases behind.",
     on_node(act("dkms status amdgpu", "amdgpu-dkms (ROCm {v} release): installed", "5.7", "6.2",
                 ("apt-get install -y amdgpu-dkms", r"install (-y )?amdgpu-dkms( -y)?", "6.2 (reboot required)", ["5.7"]),
                 ("reboot", r"", "6.2", ["6.2 (reboot required)"])),
             lambda n, v: n.update(driver_release="5.7" if v.startswith("5.7") or "reboot" in v else "6.2")),
     look="dkms status amdgpu; amd-smi static --driver",
     extra=[("dkms", r"status amdgpu", "Before ROCm 6.4, AMD supports an amdgpu driver and ROCm user space within two releases of each other.")])
rocm("gpu-amd-smi-mi300x-missing", "amd-smi reports a missing MI300X", "amd-smi lists 7 of 8 GPUs. The missing card left the bus after a fault.",
     on_node(from_tool(act("", "", "7 (0000:c1:00.0 missing)", "8",
                           ("ipmitool chassis power cycle", r"chassis power cycle", "8", ["7 (0000:c1:00.0 missing)"]))),
             lambda n, v: n["gpus"][6].update(present=v == "8")), look="amd-smi list; dmesg", verify="amd-smi list")
rocm("gpu-rccl-allreduce-hang-amd", "RCCL all-reduce hangs on MI300X", "Multi-GPU jobs hang in init: RCCL is told to use an interface that does not exist on this host.",
     conf("/etc/profile.d/rccl.sh", "export NCCL_SOCKET_IFNAME", "ib7", "eth0", sep="=", check="bash -lc env"), look="cat /etc/profile.d/rccl.sh; ip -br addr", verify="bash -lc env")
rocm("gpu-rocm-smi-xgmi-degraded", "rocm-smi shows degraded xGMI links",
     "amd-smi xgmi (and rocm-smi --showtopo) report one xGMI link down on GPU 1 and the kernel log has an xGMI error. No job is running: reset the GPUs to retrain the fabric.",
     on_node(from_tool(act("", "", "down", "up", ("amd-smi reset -G", r"reset (?:-G|--gpureset)(?: (?:-g|--gpu) (?:all|1))?", "up", ["down"]))),
             lambda n, v: n["gpus"][1].update(xgmi_down=v != "up")), look="amd-smi xgmi; dmesg", verify="amd-smi xgmi", verify_alt=("rocm-smi --showtopo",))
rocm("rocm-amdgpu-blacklisted", "amdgpu driver blacklisted", "rocm-smi reports 'ERROR: amdgpu not found in modules': an image hardening script blacklisted it.",
     conf("/etc/modprobe.d/hardening.conf", "install amdgpu", "/bin/false", "/sbin/modprobe --ignore-install amdgpu", sep=" ", check="update-initramfs -u"),
     with_effect(act("lsmod amdgpu", "amdgpu: {v}", "not loaded", "loaded", ("modprobe amdgpu", r"amdgpu", "loaded", ["not loaded"])), _amdgpu_loaded), look="lsmod amdgpu; cat /etc/modprobe.d/hardening.conf", verify="lsmod amdgpu")
rocm("rocm-perf-level-low", "Performance level forced low", "Throughput is a third of expected: every MI300X is pinned to the 'low' performance level.",
     on_node(setting("amd-smi set -l AUTO", r"set " + GPUS + r"(?:-l|--perf-level) (?P<v>\w+)", "rocm-smi --setperflevel auto", r"--setperflevel (?P<v>\w+)",
                     "low", "auto", ok="(?i)auto"), cards("perf", str.lower)), look="amd-smi metric --perf-level",
     verify="amd-smi metric --perf-level", verify_alt=("amd-smi metric -l", "rocm-smi --showperflevel"))
rocm("rocm-power-cap", "MI300X power cap too low", "The cards are capped at 400 W; the board default is 750 W.",
     on_node(setting("amd-smi set -o 750", r"set " + GPUS + r"(?:-o|--power-cap) (?:ppt0 )?(?P<v>\d+)", "rocm-smi --setpoweroverdrive 750", r"--setpoweroverdrive (?P<v>\d+)",
                     "400", "750", path="/etc/default/rocm-tuning", key="POWER_CAP_W", sep="="), cards("power_cap", lambda v: int(v) if v.isdigit() else 0)),
     look="amd-smi static --limit", verify="amd-smi static --limit", verify_alt=("amd-smi static -l", "rocm-smi --showmaxpower"))
rocm("rocm-visible-devices", "ROCm job sees one GPU", "Training uses a single MI300X: ROCR_VISIBLE_DEVICES is pinned in a profile script.",
     conf("/etc/profile.d/rocm-vis.sh", "export ROCR_VISIBLE_DEVICES", "0", "0,1,2,3,4,5,6,7", sep="=", check="bash -lc env"), look="bash -lc env", verify="bash -lc env")
rocm("rocm-path-missing", "ROCm tools and libraries not found", "`rocminfo: command not found` and librocm libraries fail to load after the ROCm upgrade moved /opt/rocm.",
     on_node(conf("/etc/profile.d/rocm.sh", "export PATH", "$PATH:/opt/rocm-5.7.1/bin", "$PATH:/opt/rocm-6.2.0/bin", sep="=", check="bash -lc env"),
             lambda n, v: n.update(rocm_in_path="rocm-6.2.0" in v)),
     conf("/etc/ld.so.conf.d/rocm.conf", "libdir", "/opt/rocm-5.7.1/lib", "/opt/rocm-6.2.0/lib", sep=" ", check="ldconfig"), look="ls /etc/profile.d; ldconfig -p", verify="ldconfig")
rocm("rocm-compute-partition", "Compute partition mode wrong for training", "A training job sees 64 small devices: the accelerators are in CPX partition mode; training needs SPX.",
     on_node(setting("amd-smi set -C SPX", r"set " + GPUS + r"(?:-C|--compute-partition) (?P<v>\w+)", "rocm-smi --setcomputepartition SPX", r"--setcomputepartition (?P<v>\w+)",
                     "CPX", "SPX", ok="(?i)SPX"), cards("partition", lambda v: v.upper() if v.upper() in ("SPX", "DPX", "QPX", "CPX") else "CPX")),
     look="amd-smi partition --current", verify="amd-smi partition --current", verify_alt=("amd-smi partition -c", "rocm-smi --showcomputepartition"))
rocm("rocm-hsa-override", "Stale HSA override crashes kernels", "Every kernel aborts with 'invalid code object': a leftover workaround overrides the ISA of a GPU that ROCm supports natively.",
     on_node(Knob("10.3.0", "", path="/etc/environment.d/rocm.conf", key="HSA_OVERRIDE_GFX_VERSION", sep="=", apply="cmd:rocminfo", absent=True),
             lambda n, v: n.update(hsa_override=v)), look="rocminfo; cat /etc/environment.d/rocm.conf", verify="rocminfo")
rocm("rocm-container-device", "Container cannot use ROCm", "The vLLM ROCm container reports no GPU: /dev/kfd is not passed through.",
     conf("/opt/rocm-app/compose.env", "DEVICES", "/dev/dri", "/dev/kfd,/dev/dri", sep="=", check="docker compose config"), look="docker compose config", verify="docker compose config")

# ── Packer image pipeline ───────────────────────────────────────────────────
PK = "/opt/packer/gpu-jammy.pkr.hcl"


def packer(key, title, symptom, name, bad, good, path="/opt/packer/gpu.auto.pkrvars.hcl", **kw):
    fault(key, "packer", title, symptom, conf(path, name, bad, good, sep=" = ", check="packer validate /opt/packer"),
          look=f"packer validate /opt/packer; cat {path}", verify="packer validate /opt/packer", **kw)


packer("ai-infra-packer-gpu-image-factory", "GPU image factory publishes the wrong driver branch", "The H100 image factory bakes driver branch 470, which does not support Hopper. It needs 550.", "nvidia_driver_branch", '"470"', '"550"')
packer("ai-infra-packer-cloudinit-gpu-sanity-maas", "First-boot GPU sanity check never runs", "Deployed images skip the cloud-init GPU sanity gate: the build disables it.", "enable_gpu_sanity", "false", "true")
packer("ai-infra-imagedev-packer-rhel-gpu", "RHEL GPU image built from the wrong base", "The pipeline builds the RHEL 9.4 GPU image from a RHEL 8.8 ISO.", "iso_url", '"/srv/iso/rhel-8.8-x86_64-dvd.iso"', '"/srv/iso/rhel-9.4-x86_64-dvd.iso"')
packer("packer-iso-checksum", "Build fails on ISO checksum", "packer build aborts: the checksum still belongs to the previous point release.", "iso_checksum", '"sha256:8762f7e74e4d"', '"sha256:45f873de9f8c"')
packer("packer-disk-size", "Image build runs out of disk", "The provisioner fails with 'No space left on device' installing CUDA: the build disk is 8 GB.", "disk_size", '"8G"', '"60G"')
packer("packer-ssh-timeout", "Packer gives up before the installer finishes", "Builds fail 'Timeout waiting for SSH' after 5 minutes; the unattended install takes 25.", "ssh_timeout", '"5m"', '"45m"')
packer("packer-boot-wait", "Boot command typed before GRUB is ready", "The autoinstall parameters are lost on UEFI builders: boot_wait is 1s.", "boot_wait", '"1s"', '"10s"')
packer("packer-efi", "Image does not boot on UEFI servers", "MAAS deploys fail at first boot: the image is built with BIOS firmware only.", "efi_boot", "false", "true")
packer("packer-fieldiag-secret", "Build bakes the fleet SSH key into the image", "Audit: the published image contains the builder's authorized_keys because cleanup is off.", "cleanup_ssh_keys", "false", "true")
packer("packer-output-format", "MAAS rejects the image artifact", "`maas boot-resources create` refuses the artifact: the template emits qcow2 where the pipeline uploads raw.", "format", '"qcow2"', '"raw"')
packer("packer-headless", "Build fails on the headless builder", "QEMU aborts with 'could not initialize GTK' on the CI builder.", "headless", "false", "true")

# ── AWX ─────────────────────────────────────────────────────────────────────


def awx(key, title, symptom, field, bad, good, obj="job_template", name="Deploy GPU Fleet", **kw):
    fault(key, "awx", title, symptom,
          tool(f"awx {obj}s get {name.replace(' ', '-')}", field + ": {v}", f"awx {obj}s modify {name.replace(' ', '-')} --{field} {good}",
               rf"{obj}s modify {name.replace(' ', '-')} --{field} (?P<v>\S+)", bad, good),
          look=f"awx {obj}s get {name.replace(' ', '-')}", **kw)


awx("ai-infra-awx-maas-deploy-h100", "Fleet deploy job template targets the wrong image", "The AWX job template deploys H100 nodes with the CPU image.", "extra_vars_image", "ubuntu-jammy-cpu", "ubuntu-jammy-h100")
awx("ai-infra-awx-maas-fleet-deploy", "Fleet deploy uses a static inventory", "The job template still runs against the hand-made inventory, so new MAAS machines are skipped.", "inventory", "static-hosts", "maas-dynamic")
awx("ai-infra-awx-nvidia-driver-rollout", "Driver rollout hits the whole fleet at once", "The NVIDIA driver playbook runs on every node in parallel; the runbook requires batches of 2 (job slicing off, forks=2).", "forks", "50", "2", name="Roll NVIDIA Driver")
awx("academy-awx-credential", "Job template missing the machine credential", "Every AWX launch fails with 'Permission denied (publickey)': the template uses the wrong credential.", "credential", "scm-token", "fleet-ssh", name="GPU Sanity")

# ── other AI-infrastructure tooling ─────────────────────────────────────────
fault("ai-infra-terraform-maas-inventory", "maas", "Terraform inventory exports the wrong MAAS tag",
      "The generated AWX inventory is empty: Terraform filters MAAS machines on a tag that no machine carries (they are tagged gpu-h100).",
      conf("/opt/terraform/inventory/terraform.tfvars", "maas_tag", '"gpu-a100"', '"gpu-h100"', sep=" = ", check="terraform plan"), look="terraform plan", verify="terraform plan")


def vyos(key, title, symptom, node, bad, good, **kw):
    fault(key, "vyos", title, symptom,
          act(f"vyos show {node}", node + " {v}", bad, good,
              (f"vyos set {node} {good}", rf"set {node} {good}".replace(".", r"\."), good + " (uncommitted)", [bad]),
              ("vyos commit", r"commit", good + " (committed, unsaved)", [good + " (uncommitted)"]),
              ("vyos save", r"save", good, [good + " (committed, unsaved)"])),
          look=f"vyos show {node}", extra=[("vyos", "show .*", "Change with `vyos set ...`, then `vyos commit` and `vyos save`.")], **kw)


vyos("ai-infra-vyos-bgp-underlay", "BGP underlay neighbour has the wrong AS", "The spine session stays Idle: the neighbour's remote-as is wrong (spine is AS 65001).", "protocols bgp neighbor 10.0.0.1 remote-as", "65010", "65001")
vyos("ai-infra-vyos-commit-rollback", "Bad underlay MTU change must be reverted", "Someone committed MTU 1500 on the fabric uplink and jumbo traffic drops; restore 9000 and save.", "interfaces ethernet eth1 mtu", "1500", "9000")
vyos("ai-infra-vyos-firewall-pxe-vlan", "Firewall blocks the PXE helper VLAN", "PXE requests from VLAN 40 are dropped by the router's rule 10.", "firewall name PXE-IN rule 10 action", "drop", "accept")
vyos("ai-infra-vyos-pxe-helper-dhcp", "DHCP relay points at the wrong PXE helper", "The relay on the router forwards to 10.20.0.4; the helper is 10.20.0.5.", "service dhcp-relay server", "10.20.0.4", "10.20.0.5")
vyos("ai-infra-vyos-vrrp-pxe-ha", "VRRP pair is split", "Both PXE helpers claim the virtual IP: this router's VRRP group ID does not match its peer (vrid 20).", "high-availability vrrp group PXE vrid", "21", "20")

fault("ai-infra-k8s-device-plugin", "k8s", "NVIDIA device plugin CrashLoops", "The device plugin pod restarts with 'could not load NVML library': it runs without the nvidia runtime class.",
      conf("/opt/k8s/device-plugin.yaml", "      runtimeClassName", "runc", "nvidia", sep=": ", check="kubectl apply -f /opt/k8s/device-plugin.yaml"),
      look="kubectl apply -f /opt/k8s/device-plugin.yaml", verify="kubectl apply -f /opt/k8s/device-plugin.yaml")
fault("ai-infra-k8s-gpu-operator", "k8s", "GPU Operator installs a second driver over the MAAS image", "The operator's driver pod fails because the deployed image already ships the driver.",
      conf("/opt/k8s/gpu-operator-values.yaml", "  driverEnabled", "true", "false", sep=": ", check="helm upgrade gpu-operator nvidia/gpu-operator -f /opt/k8s/gpu-operator-values.yaml"),
      look="cat /opt/k8s/gpu-operator-values.yaml")
fault("ai-infra-vllm-h100-serve", "vllm", "vLLM serves on one GPU only", "Llama does not fit: tensor parallel size is 1 although 8 H100s are present.",
      svc("vllm-llama", "/etc/vllm/llama.env", "TENSOR_PARALLEL_SIZE", "1", "8", log="engine configuration"), look="cat /etc/vllm/llama.env")
fault("ai-infra-libguestfs-image-inspect", "packer", "Packer artifact still carries the builder's machine-id", "Deployed clones share one machine-id and DHCP hands them the same lease.",
      act("guestfish -a /srv/images/gpu.raw cat /etc/machine-id", "machine-id: {v}", "4f1c2ab9 (builder)", "(empty)",
          ("virt-sysprep -a /srv/images/gpu.raw --operations machine-id", r"-a /srv/images/gpu\.raw --operations machine-id", "(empty)", ["4f1c2ab9 (builder)"])),
      look="guestfish -a /srv/images/gpu.raw cat /etc/machine-id", extra=[("virt-sysprep", r".*--list", "machine-id  Remove the local machine ID")])
fault("ai-infra-gpu-nvidia-gpu-tools-psb", "packer", "PSB / PPCIe pre-publish gate not satisfied", "Publishing is blocked: the confidential-compute PPCIe mode is still on for GPU 0 of the build host.",
      act("nvidia_gpu_tools --devices gpus --query-ppcie-mode", "PPCIe mode: {v}", "on", "off",
          ("nvidia_gpu_tools --devices gpus --set-ppcie-mode=off --reset-after-ppcie-mode-switch", r"--devices gpus --set-ppcie-mode=off --reset-after-ppcie-mode-switch", "off", ["on"])),
      look="nvidia_gpu_tools --devices gpus --query-ppcie-mode")
fault("ai-infra-dcops-racadm-tsr", "bmc", "Collect the iDRAC TSR before the vendor case", "The vendor case needs a SupportAssist (TSR) collection exported to the share.",
      act("racadm supportassist jobstatus", "TSR collection: {v}", "not collected", "exported to //10.20.0.5/tsr",
          ("racadm supportassist collect -t SysInfo,TTYLog", r"supportassist collect -t SysInfo,TTYLog", "collected, not exported", ["not collected"]),
          ("racadm supportassist exportlastcollection -l //10.20.0.5/tsr", r"supportassist exportlastcollection -l //10\.20\.0\.5/tsr", "exported to //10.20.0.5/tsr", ["collected, not exported"])),
      look="racadm supportassist jobstatus")
fault("ai-infra-fieldiag-psbcheck-bundle", "bmc", "RMA cannot close without the diagnostics bundle", "Before the RMA ticket closes, run fieldiag and PSBCheck and attach the bundle.",
      act("rma-ticket status", "bundle: {v}", "empty", "attached",
          ("fieldiag --level1", r"--level1", "fieldiag done", ["empty"]),
          ("psbcheck --all", r"--all", "fieldiag and psbcheck done", ["fieldiag done"]),
          ("rma-ticket attach /var/log/rma-bundle.tgz", r"attach /var/log/rma-bundle\.tgz", "attached", ["fieldiag and psbcheck done"])),
      look="rma-ticket status")
fault("ai-infra-gpu-host-bringup-runbook", "bringup", "New GPU host left half way through bring-up", "PXE and deploy are done; persistence, DCGM and the post-deploy diagnostic are still outstanding.",
      act("runbook status", "bring-up: {v}", "deployed", "signed off",
          ("nvidia-smi -pm 1", r"-pm 1", "persistence on", ["deployed"]),
          ("dcgmi diag -r 2", r"diag -r 2", "diagnostic passed", ["persistence on"]),
          ("runbook sign-off", r"sign-off", "signed off", ["diagnostic passed"])),
      look="runbook status", extra=[("runbook", r"status", "Order: nvidia-smi -pm 1, dcgmi diag -r 2, runbook sign-off")])
fault("ai-infra-psinfra-gm1-escalation-handoff", "bringup", "Escalation handoff lacks evidence", "PSINFRA hands a failing node to DC-Ops; the handoff needs the bug report and the SEL attached.",
      act("handoff status", "handoff: {v}", "no evidence", "submitted",
          ("nvidia-bug-report.sh --output-file /root/handoff.log.gz", r"--output-file /root/handoff\.log\.gz", "bug report captured", ["no evidence"]),
          ("ipmitool sel save /root/sel.txt", r"sel save /root/sel\.txt", "bug report and SEL captured", ["bug report captured"]),
          ("handoff submit dcops", r"submit dcops", "submitted", ["bug report and SEL captured"])),
      look="handoff status", extra=[("handoff", r"status", "Needed: /root/handoff.log.gz (nvidia-bug-report.sh), /root/sel.txt (ipmitool sel save), then handoff submit dcops")])
fault("ai-infra-e2e-image-to-inference", "vllm", "Image deployed but inference not serving", "The pipeline stopped after deploy: the vLLM service points at the model path of the old image.",
      svc("vllm-llama", "/etc/vllm/llama.env", "MODEL_PATH", "/models/old/llama-70b", "/models/llama-3.1-70b", fatal=True, log="ValueError: /models/old/llama-70b does not exist"),
      look="journalctl -u vllm-llama; cat /etc/vllm/llama.env")
