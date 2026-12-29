"""The short bare-metal, Kubernetes production and VyOS tutorials."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "baremetal-ipmi-maas-zero-to-hero": Entry(
        explain="""A bare-metal server has no hypervisor to create or reset it, so automation needs two other handles: the **BMC**, a small independent computer that controls power, console and boot device, and the **network boot** path that installs an operating system. MAAS combines them into a lifecycle so physical machines can be handed out like cloud instances.""",
        diagram="""MAAS region (API, database) - rack controller (DHCP, TFTP, images)
                                   | provisioning VLAN            | management VLAN
                              server NIC (PXE)                server BMC (power)""",
        example="""Adding ten servers: set each BMC address and account, record the NIC MAC addresses, let them network boot once so MAAS discovers them, commission to collect CPU, memory and disk inventory, run hardware tests, then deploy. A server that fails commissioning is fixed before anyone depends on it.""",
        commands="""maas login admin http://<maas-host>:5240/MAAS/api/2.0/ <api-key>
maas admin machines read | grep -E '"hostname"|"status_name"'
maas admin machine commission <system_id>
maas admin machine deploy <system_id>""",
        machine="baremetal-pxe-provisioning",
        run=("cat nodes.csv",),
        failures=(
            ("Machine never appears", "Boot order, VLAN and whether DHCP requests reach the rack controller", "Enable network boot on the right NIC and fix the VLAN or relay"),
            ("Power control fails", "BMC reachability and credentials", "Correct the power parameters and allow the protocol on the management network"),
            ("Commissioning fails", "The script output in MAAS for that machine", "Repair the reported hardware, then commission again"),
        ),
        real="Keep the management network separate and restricted: whoever reaches a BMC controls the machine.",
        quiz=(
            ("What can a BMC do when the operating system is dead?", "Power cycle the server and show its console", ("Repair the filesystem", "Upgrade applications", "Balance traffic"), "It runs independently of the host."),
            ("What does commissioning collect?", "Hardware inventory and test results", ("User passwords", "Application logs", "DNS zones"), "It happens before deployment."),
            ("Why isolate the BMC network?", "BMC access is full control of the hardware", ("It is faster", "PXE requires it", "To save addresses"), "Treat it like physical access."),
        ),
    ),
    "pxe-boot-ipxe-zero-to-hero": Entry(
        explain="""PXE firmware asks DHCP for an address and a boot file, fetches the file (classically over TFTP) and runs it. **iPXE** is a more capable boot program that can fetch over HTTP and follow scripts. The usual design chains them: firmware loads iPXE, iPXE asks DHCP again, and this time is sent a script URL. UEFI HTTP boot skips TFTP when the firmware supports it.

DHCP option 93 says what kind of client is asking, so BIOS and UEFI machines can be given different files.""",
        diagram="""server            DHCP / TFTP / HTTP
  |-- DISCOVER (option 93) ->|
  |<- address + boot file ---|
  |-- TFTP: ipxe.efi ------->|
  |-- DISCOVER (iPXE) ------>|
  |<- script URL ------------|
  |-- HTTP: kernel, initrd ->|""",
        example="""A dnsmasq configuration that breaks the loop of iPXE loading itself:

```ini
enable-tftp
tftp-root=/srv/tftp
dhcp-match=set:efi-x86_64,option:client-arch,7
dhcp-userclass=set:ipxe,iPXE
dhcp-boot=tag:efi-x86_64,tag:!ipxe,ipxe.efi
dhcp-boot=tag:ipxe,http://10.0.0.5/boot.ipxe
```

The first match hands iPXE to plain UEFI firmware; the second gives iPXE its script.""",
        commands="""sudo journalctl -u dnsmasq -f                 # watch DHCP and TFTP requests arrive
sudo tcpdump -ni <interface> port 67 or port 68 or port 69
curl -I http://<boot-server>/boot.ipxe""",
        machine="baremetal-pxe-provisioning",
        run=("cat nodes.csv",),
        failures=(
            ("PXE-E53 or no boot filename received", "Is a DHCP answer with a boot file reaching the client?", "Fix DHCP options or the relay on that VLAN"),
            ("iPXE loads again and again", "Whether DHCP distinguishes iPXE from firmware", "Match the iPXE user class and send a script instead"),
            ("TFTP timeout", "Firewall on UDP 69 and file permissions", "Open the path and make the file readable"),
            ("UEFI refuses the file", "Secure Boot state and the file's architecture", "Use a signed loader or the correct architecture"),
        ),
        real="One DHCP server per provisioning VLAN. A second, forgotten one answers at random and produces faults that look intermittent.",
        quiz=(
            ("What tells the server whether a client is BIOS or UEFI?", "DHCP option 93", ("The hostname", "TTL", "The TFTP block size"), "It reports the client architecture."),
            ("Why chain to iPXE?", "It can use HTTP and run boot scripts", ("It replaces DHCP", "It is required for Ethernet", "It encrypts disks"), "Plain PXE is limited to a simple file fetch."),
            ("Which port does TFTP use to start a transfer?", "UDP 69", ("TCP 22", "TCP 443", "UDP 53"), "Data then flows on another port pair."),
        ),
    ),
    "baremetal-bios-uefi-fundamentals": Entry(
        explain="""Firmware initialises the hardware and chooses what to boot. UEFI replaces legacy BIOS with a boot manager that reads loaders from a FAT partition (the EFI system partition), supports large disks with GPT, and can verify signatures (Secure Boot).

For automated fleets, consistency matters more than any single setting: every server of a model should have the same boot mode, boot order, virtualisation, power and PCIe settings.""",
        diagram="""power on -> firmware self test -> boot manager (NVRAM entries) -> EFI loader -> kernel""",
        example="""A batch of GPU servers deploys except two, which install and then fail to boot. They were shipped in legacy mode while the image and MAAS expected UEFI. Comparing an exported BIOS profile against a good server finds it in minutes; clicking through menus on each machine does not.""",
        commands="""[ -d /sys/firmware/efi ] && echo UEFI || echo legacy BIOS
sudo efibootmgr -v
mokutil --sb-state
sudo dmidecode -t bios""",
        failures=(
            ("Installed system does not boot", "Boot mode of installer against boot mode now", "Set UEFI consistently and reinstall"),
            ("GPUs or NICs missing or short of address space", "Above 4G decoding and related PCIe settings", "Enable them as the server vendor documents"),
            ("Unsigned driver refused", "mokutil --sb-state", "Sign the module, enrol the key, or follow your policy on Secure Boot"),
        ),
        real="Vendor tools (and Redfish) can export and apply BIOS settings, so the golden profile lives in version control rather than in someone's memory.",
        quiz=(
            ("Where does UEFI read boot loaders from?", "The EFI system partition", ("The swap partition", "The MBR only", "The BMC"), "It is a FAT filesystem."),
            ("How can Linux tell it booted in UEFI mode?", "/sys/firmware/efi exists", ("uname shows UEFI", "/etc/uefi exists", "The disk is SSD"), "The kernel exposes it only then."),
            ("Why export a BIOS profile?", "To keep servers identical and find differences", ("To speed up POST", "To encrypt disks", "To change the MAC"), "Drift causes odd failures."),
        ),
    ),
    "baremetal-pxe-ipxe-boot": Entry(
        explain="""A deployment pipeline needs more than a successful network boot: the right image must go to the right machine, and a machine that should boot from disk must not be reinstalled. The boot server therefore decides per machine, usually by MAC address, and defaults to local disk.""",
        diagram="""boot request -> look up MAC -> marked for install? -> yes: installer + config
                                                   -> no : exit to local disk""",
        example="""An iPXE script that installs only listed machines:

```text
#!ipxe
chain --autofree http://10.0.0.5/hosts/${net0/mac:hexhyp}.ipxe || exit
```

A file named after the MAC address holds that machine's install commands; with no file, iPXE exits and the firmware moves on to the disk. Delete the file when the install finishes.""",
        commands="""ip -br link                                   # MAC addresses
curl -sf http://<boot-server>/hosts/<mac>.ipxe
sudo tcpdump -ni <interface> -vv port 67 or port 68""",
        failures=(
            ("A production server reinstalled itself", "Boot order and what the boot server returns for its MAC", "Default to local boot; arm installation explicitly and disarm after"),
            ("Works on one VLAN only", "DHCP relay configuration on the other", "Add the relay towards the DHCP server"),
            ("Kernel downloads, installer has no network", "Which interface the installer picked", "Pass the boot interface to the installer"),
        ),
        real="The inventory system, not a person, writes and removes the per-machine boot files.",
        quiz=(
            ("What should an unknown machine get by default?", "Boot from local disk", ("A reinstall", "A shell with root", "Nothing forever"), "Installation erases data; make it opt-in."),
            ("How is a machine usually identified during network boot?", "Its MAC address", ("Its hostname", "Its user", "Its filesystem"), "It exists before any OS does."),
            ("A second VLAN gets no boot offer. Check", "The DHCP relay", ("The disk", "CUDA", "Cron"), "Broadcasts do not cross routers."),
        ),
    ),
    "baremetal-maas-architecture": Entry(
        explain="""MAAS splits into a **region controller** (API, web interface, PostgreSQL database) and one or more **rack controllers** close to the servers (DHCP, TFTP, image serving, power control). A machine moves through states: New, Commissioning, Ready, Allocated, Deploying, Deployed, and back through Releasing. Failed steps and Broken are states too, and they are where the work is.""",
        diagram="""New -> Commissioning -> Ready -> Allocated -> Deploying -> Deployed
                                  ^------------- Releasing <------------'""",
        example="""Deploying with first-boot configuration: pass a cloud-init document at deploy time so the server joins configuration management without anyone logging in.

```yaml
#cloud-config
packages: [chrony]
runcmd:
  - systemctl enable --now chrony
```""",
        commands="""maas admin machines allocate tags=gpu
maas admin machine deploy <system_id> user_data="$(base64 -w0 user-data.yaml)"
maas admin machine release <system_id>
sudo cloud-init status --long      # on the deployed server""",
        failures=(
            ("Stuck in Deploying", "Machine console and event log in MAAS", "Fix network or disk problems shown, then redeploy"),
            ("Deployed but cloud-init did nothing", "cloud-init status and /var/log/cloud-init-output.log", "Fix the YAML; the first line must be #cloud-config"),
            ("Images missing", "Image sync on region and rack", "Import the release and wait for racks to sync"),
        ),
        real="Terraform's MAAS provider turns allocation and deployment into reviewed code, the same way teams handle cloud instances.",
        quiz=(
            ("Which MAAS part serves DHCP and TFTP near the servers?", "Rack controller", ("Region database", "Web browser", "BMC"), "The region holds the API and data."),
            ("Which state means commissioned and available?", "Ready", ("New", "Broken", "Releasing"), "It can now be allocated."),
            ("What runs first-boot configuration?", "cloud-init", ("cron", "grub", "systemd-resolved"), "MAAS passes user data to it."),
        ),
    ),
    "baremetal-ipmi-bmc-management": Entry(
        explain="""The BMC is reached over the network with **IPMI** (older, widely supported) or **Redfish** (HTTPS and JSON, the current standard). Both can read sensors and event logs, control power and set the next boot device. IPMI has known protocol weaknesses, so keep it on an isolated network and prefer Redfish where possible.""",
        example="""Reinstall a hung server without visiting it: check the event log for a hardware cause, set the next boot to PXE for one boot only, power cycle, and watch the serial console. Setting the boot device persistently by mistake means every later reboot tries to reinstall.""",
        commands="""export IPMI_PASSWORD='...'                    # -E reads it, so it stays out of the process list
ipmitool -I lanplus -H <bmc> -U <user> -E chassis power status
ipmitool -I lanplus -H <bmc> -U <user> -E sel list
ipmitool -I lanplus -H <bmc> -U <user> -E chassis bootdev pxe options=efiboot
ipmitool -I lanplus -H <bmc> -U <user> -E chassis power cycle
ipmitool -I lanplus -H <bmc> -U <user> -E sol activate
curl -u <user> https://<bmc>/redfish/v1/Systems""",
        failures=(
            ("Unable to establish IPMI session", "Reachability, account privilege, IPMI over LAN enabled", "Enable it, or fix the credential or network rule"),
            ("Serial console is blank", "BIOS console redirection and the kernel console= setting", "Point both at the same serial port"),
            ("BMC itself unresponsive", "Other BMC interfaces", "Reset the BMC (ipmitool mc reset cold); the host keeps running"),
        ),
        real="Change default BMC passwords at delivery, use one account per automation system, and keep BMC firmware patched.",
        quiz=(
            ("Which standard uses HTTPS and JSON?", "Redfish", ("IPMI", "TFTP", "SNMPv1"), "It succeeds IPMI."),
            ("Why set the PXE boot override for one boot only?", "So the next reboot returns to disk", ("It is faster", "IPMI forbids otherwise", "To keep the SEL empty"), "A persistent override reinstalls repeatedly."),
            ("What does the SEL record?", "Hardware events", ("Shell commands", "HTTP requests", "Kernel builds"), "System Event Log."),
        ),
    ),
    "baremetal-production-operations": Entry(
        explain="""At scale, hardware operations is a queue of small failures: disks, memory, fans, power supplies, cables. The system that works has an inventory that is true, detection that is automatic, a repair state that removes a machine from scheduling, and a test before it returns.""",
        diagram="""detect -> drain -> mark broken -> ticket -> repair -> test -> return to pool""",
        example="""A server logs corrected memory errors at a rising rate. Nothing has failed yet. Drain it in the maintenance window, replace the named DIMM from the event log, run the memory test, and return it. Waiting for the uncorrectable error would have taken a customer workload with it.""",
        commands="""ipmitool sel elist
sudo smartctl -H -A /dev/sda
sudo journalctl -k -p err
maas admin machine mark-broken <system_id> comment="DIMM replacement"
maas admin machine mark-fixed <system_id>""",
        failures=(
            ("Inventory does not match the rack", "Serial numbers against the database", "Update inventory from automated discovery at every commissioning"),
            ("Repaired machines fail again soon", "Whether a test ran before return", "Make a passing test a condition of return"),
            ("Firmware differs across identical servers", "Versions collected per node", "Update in waves to one approved baseline"),
        ),
        real="Hold spares for the parts that fail often and know the vendor's response time for the ones you do not.",
        quiz=(
            ("Rising corrected memory errors mean", "Plan to replace the module soon", ("Nothing at all", "Reinstall the OS", "Disable ECC"), "They often precede uncorrectable ones."),
            ("Before returning a repaired server", "Run hardware tests", ("Delete its record", "Turn off monitoring", "Change its VLAN"), "Prove the repair."),
            ("Which shows a disk's health attributes?", "smartctl", ("lscpu", "ip", "dig"), "It reads SMART data."),
        ),
    ),
    "k8s-prod-architecture": Entry(
        explain="""Production design is about what happens when something is lost. Run three or five control plane nodes so etcd keeps a majority, put them in different failure domains, and reach the API through a load balanced address. Separate node pools keep GPU, general and system workloads from competing. Back up etcd and practise restoring it.""",
        diagram="""kubectl -> API load balancer -> API server x3 -> etcd x3 (majority = 2)
                                   |
            worker pools: system | general | GPU (tainted)""",
        example="""Upgrades go one minor version at a time: control plane first, then workers. The kubelet may be older than the API server (up to three minor versions in current releases) but never newer. For each worker: drain, upgrade, check `Ready`, uncordon. Pod disruption budgets make the drain wait while an application is short of replicas.""",
        commands="""kubectl get nodes -o wide
kubectl get --raw='/readyz?verbose'
sudo ETCDCTL_API=3 etcdctl --endpoints=https://127.0.0.1:2379 \\
  --cacert=/etc/kubernetes/pki/etcd/ca.crt --cert=/etc/kubernetes/pki/etcd/server.crt \\
  --key=/etc/kubernetes/pki/etcd/server.key snapshot save /var/backups/etcd.db
sudo kubeadm upgrade plan""",
        machine="kubernetes-pods-self-healing",
        run=("kubectl get nodes", "kubectl get deployments", "kubectl get pods -o wide"),
        failures=(
            ("API unavailable or read-only", "etcd member health and disk latency", "Restore quorum; restore from snapshot only if quorum is permanently lost"),
            ("Drain never finishes", "PodDisruptionBudgets and single-replica apps", "Add replicas or agree the disruption with the owner"),
            ("Certificates expired", "kubeadm certs check-expiration", "Renew them and restart control plane components"),
        ),
        real="Teams rehearse two things before they need them: losing a control plane node and restoring etcd.",
        quiz=(
            ("How many failures does a three member etcd cluster survive?", "One", ("Zero", "Two", "Three"), "Two members are still a majority."),
            ("Which is upgraded first?", "Control plane", ("Workers", "Applications", "Ingress rules"), "Kubelets must not be newer than the API server."),
            ("What makes a drain respect application availability?", "PodDisruptionBudget", ("ConfigMap", "ResourceQuota", "Ingress"), "It limits voluntary disruption."),
        ),
    ),
    "k8s-prod-networking-storage": Entry(
        explain="""Every pod gets an address, and the CNI plugin makes pods reachable across nodes. A Service gives a stable name and address to a changing set of pods; Ingress or Gateway brings HTTP traffic in. NetworkPolicy restricts traffic, but only if the CNI enforces it.

Storage comes through CSI drivers. A PersistentVolumeClaim asks a StorageClass for a volume; `WaitForFirstConsumer` delays creation until the pod is scheduled, so the volume lands in the right zone.""",
        diagram="""client -> ingress -> Service -> pods (EndpointSlices)
pod -> PVC -> StorageClass -> CSI driver -> volume""",
        example="""Default deny for a namespace, with DNS still allowed (forgetting DNS is the usual mistake):

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: {name: default-deny, namespace: shop}
spec:
  podSelector: {}
  policyTypes: [Ingress, Egress]
  egress:
    - to:
        - namespaceSelector:
            matchLabels: {kubernetes.io/metadata.name: kube-system}
      ports:
        - {protocol: UDP, port: 53}
        - {protocol: TCP, port: 53}
```

Then add one policy per flow the application really needs.""",
        commands="""kubectl get svc,endpointslices -n <ns>
kubectl get networkpolicy -n <ns>
kubectl get storageclass,pvc -A
kubectl describe pvc <name> -n <ns>""",
        machine="kubernetes-services",
        run=("kubectl get pods -o wide", "kubectl get svc"),
        failures=(
            ("Service has no endpoints", "Selector against pod labels, and readiness", "Fix the labels or the failing readiness probe"),
            ("Names stop resolving after adding a policy", "Egress rules for port 53", "Allow DNS to the cluster DNS pods"),
            ("PVC stays Pending", "Events on the claim; StorageClass name and provisioner", "Fix the class or driver; WaitForFirstConsumer waits for a pod on purpose"),
        ),
        real="AI jobs often need a large shared memory segment: mount an emptyDir with medium Memory at /dev/shm and count it in the pod's memory limit.",
        quiz=(
            ("A Service has no endpoints. Check first", "Selector labels and readiness", ("The ingress class", "etcd size", "Node time zone"), "Only ready, matching pods are listed."),
            ("NetworkPolicy takes effect when", "The CNI plugin enforces it", ("Always", "Only with Ingress", "After a reboot"), "Some plugins ignore policies."),
            ("Why WaitForFirstConsumer?", "To create the volume where the pod will run", ("To save money on CPU", "To encrypt it", "To skip the CSI driver"), "Zonal volumes cannot follow a pod across zones."),
        ),
    ),
    "k8s-prod-security": Entry(
        explain="""Start from who can do what (RBAC), what a pod may do on its node (Pod Security Standards), what can talk to what (NetworkPolicy), where secrets live, and what is allowed to run at all (admission and image provenance).

A Secret is only base64 encoded in the object. Protect it with RBAC, enable encryption at rest for etcd, or keep the source of truth in an external secret manager.""",
        diagram="""request -> authentication -> authorisation (RBAC) -> admission -> etcd""",
        example="""Give a deployment pipeline exactly what it needs:

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata: {name: deployer, namespace: shop}
rules:
  - apiGroups: ["apps"]
    resources: ["deployments"]
    verbs: ["get", "list", "patch", "update"]
```

Bind it to the pipeline's service account, then test with `kubectl auth can-i`. Enforce the restricted pod standard by labelling the namespace `pod-security.kubernetes.io/enforce=restricted`.""",
        commands="""kubectl auth can-i --list --as=system:serviceaccount:shop:ci-deployer -n shop
kubectl label namespace shop pod-security.kubernetes.io/warn=restricted   # see violations before enforcing
kubectl get clusterrolebindings -o wide | grep cluster-admin""",
        failures=(
            ("forbidden: User cannot list resource", "The verb, resource, API group and namespace in the message", "Add exactly that to the Role; do not bind cluster-admin"),
            ("Pod rejected by Pod Security", "The violation list in the error", "Set runAsNonRoot, drop capabilities, disable privilege escalation, set a seccomp profile"),
            ("Secret leaked in Git", "History, not just the latest commit", "Rotate the secret first, then clean up"),
        ),
        real="Audit logs answer who changed what. Send them off the cluster so a compromised cluster cannot erase them.",
        quiz=(
            ("How is a Secret stored in the API object?", "Base64 encoded, which is not encryption", ("Hashed", "Encrypted with the user's key", "As a file on each node only"), "Enable encryption at rest."),
            ("Which enforces the restricted standard on a namespace?", "A pod-security admission label", ("A ResourceQuota", "An Ingress", "A PriorityClass"), "pod-security.kubernetes.io/enforce=restricted."),
            ("How do you check what a service account may do?", "kubectl auth can-i --as", ("kubectl top", "kubectl logs", "kubectl cp"), "It asks the authoriser."),
        ),
    ),
    "k8s-prod-gpu-scheduling": Entry(
        explain="""GPU nodes are expensive, so scheduling policy is mostly about keeping the wrong pods off them and sharing them fairly. Taints keep ordinary pods away, labels select a GPU model, quotas cap each team, and priority classes decide who waits. Jobs that need many GPUs at once need all-or-nothing (gang) scheduling from an add-on such as Kueue or Volcano, or two half-started jobs can block each other.""",
        diagram="""job queue -> quota check -> all pods fit? -> start together
                                    no -> wait without holding GPUs""",
        example="""A pod for a GPU pool:

```yaml
apiVersion: v1
kind: Pod
metadata: {name: train-probe}
spec:
  restartPolicy: Never
  tolerations:
    - {key: nvidia.com/gpu, operator: Exists, effect: NoSchedule}
  nodeSelector: {nvidia.com/gpu.present: "true"}
  containers:
    - name: probe
      image: ubuntu
      command: ["nvidia-smi", "-L"]
      resources:
        limits: {nvidia.com/gpu: 1}
```""",
        commands="""kubectl taint nodes <node> nvidia.com/gpu=present:NoSchedule
kubectl create quota gpu-quota --hard=requests.nvidia.com/gpu=8 -n <team>
kubectl describe node <node> | grep -A8 'Allocated resources'
kubectl get pods -A --field-selector=status.phase=Pending""",
        machine="nvidia-node-maintenance-window",
        run=("kubectl describe node gpu-node-07",),
        failures=(
            ("Two jobs each hold half the GPUs and neither starts", "Pending pods of both jobs", "Use gang scheduling or a queue that admits whole jobs"),
            ("CPU pods fill GPU nodes", "Taints on the GPU nodes", "Taint them and tolerate only from GPU workloads"),
            ("Quota error on creation", "kubectl describe quota", "Reduce the request or raise the team's quota"),
        ),
        real="Chargeback or showback per namespace changes behaviour faster than any reminder about idle notebooks.",
        quiz=(
            ("What keeps ordinary pods off GPU nodes?", "A taint", ("A label", "An annotation", "A Service"), "Labels attract only when selected; taints repel."),
            ("Why gang scheduling for distributed jobs?", "All pods must run together or none should hold GPUs", ("It is faster to pull images", "It enables MIG", "It replaces the device plugin"), "Partial starts can deadlock."),
            ("Which object caps GPUs per namespace?", "ResourceQuota", ("LimitRange for Services", "PodDisruptionBudget", "Role"), "requests.nvidia.com/gpu."),
        ),
    ),
    "vyos-routing-zero-to-hero": Entry(
        explain="""VyOS is a router and firewall configured as a tree: you edit a candidate configuration, `commit` applies it and `save` keeps it across reboots. That separation is the safety net: an uncommitted change does nothing and an unsaved one disappears on reboot. `commit-confirm` rolls back by itself if you lock yourself out.

Syntax changed between releases (1.3, 1.4 and later), so check the documentation for the version you run.""",
        diagram="""internet -- eth0 [ VyOS ] eth1 -- cluster network 10.10.0.0/24""",
        example="""A first edge router, with a timed safety net:

```text
configure
set system host-name edge1
set interfaces ethernet eth0 address '192.0.2.2/24'
set interfaces ethernet eth1 address '10.10.0.1/24'
set protocols static route 0.0.0.0/0 next-hop 192.0.2.1
commit-confirm 5
confirm
save
```""",
        commands="""show interfaces
show ip route
show configuration commands
show system commit""",
        failures=(
            ("Change disappears after reboot", "Was save run after commit?", "Commit and save"),
            ("Lost SSH after a commit", "Console access", "Use commit-confirm so it reverts automatically"),
            ("No route to the internet", "show ip route and the next hop's reachability", "Correct the default route or interface address"),
        ),
        real="Keep the output of show configuration commands in version control; it is both the backup and the change history.",
        quiz=(
            ("What does commit do without save?", "Applies the change until reboot", ("Nothing", "Saves to disk only", "Deletes the old config"), "save writes the boot configuration."),
            ("What protects against locking yourself out?", "commit-confirm", ("set twice", "reboot", "show"), "It rolls back if not confirmed."),
            ("Which shows the routing table?", "show ip route", ("show nat", "show log", "show users"), "It lists routes and their source."),
        ),
    ),
    "vyos-installation-fundamentals": Entry(
        explain="""The live image boots from ISO and runs without touching the disk; `install image` writes it to disk. VyOS keeps several installed images side by side, so an upgrade can be undone by booting the previous one. The shell has two modes: operational (`show`, `ping`) with a `$` prompt, and configuration (`set`, `delete`) with a `#` prompt.""",
        diagram="""boot ISO -> install image -> reboot -> configure -> commit -> save""",
        example="""Initial management access: give the management interface an address, enable SSH, set a resolver and time source, commit and save, then log in over SSH and leave the console for emergencies.

```text
configure
set interfaces ethernet eth0 address dhcp
set service ssh port '22'
set system name-server '192.0.2.53'
commit
save
```""",
        commands="""install image
add system image <url-or-path>     # upgrade alongside the current image
show system image
show interfaces""",
        failures=(
            ("Configuration lost after first reboot", "Still running from the live ISO?", "Run install image and boot from disk"),
            ("set reports an unknown path", "VyOS version against the documentation used", "Use ? and tab completion for this release"),
            ("No address on the interface", "show interfaces and cabling or VLAN", "Fix the VM network or switch port"),
        ),
        real="Keep the previous image until the new one has carried production traffic.",
        quiz=(
            ("Which mode accepts set commands?", "Configuration mode", ("Operational mode", "Boot menu", "Rescue only"), "Enter it with configure."),
            ("How do you undo a bad upgrade?", "Boot the previous image", ("Reinstall from scratch", "Delete the NIC", "Run commit"), "Images are kept side by side."),
            ("Running from the live ISO, saved settings", "Do not survive a reboot", ("Go to the cloud", "Are permanent", "Move to the BMC"), "Install to disk first."),
        ),
    ),
    "vyos-routing-firewall": Entry(
        explain="""Routing decides where a packet goes (the most specific matching route wins); the firewall decides whether it may; NAT rewrites addresses. **Source NAT** lets private hosts reach outside networks through one address. A zone firewall groups interfaces and states policy between groups, defaulting to drop.

Order matters when debugging: find the route, then the NAT translation, then the firewall rule that matched.""",
        diagram="""10.10.0.0/24 (eth1) -> routing -> source NAT -> eth0 -> outside""",
        example="""Masquerade the cluster network behind the outside address (1.4 syntax):

```text
set nat source rule 100 outbound-interface name 'eth0'
set nat source rule 100 source address '10.10.0.0/24'
set nat source rule 100 translation address 'masquerade'
commit
```

A host that can ping the router but nothing beyond it usually lacks this rule: its packets leave with a private source address and replies never come back.""",
        commands="""show ip route 198.51.100.10
show nat source rules
show nat source translations
show firewall""",
        failures=(
            ("Hosts reach the router but not beyond", "show nat source translations while pinging", "Add or correct the source NAT rule"),
            ("Return traffic is dropped", "Firewall state rules", "Allow established and related traffic"),
            ("Policy route has no effect", "Which interface the policy is applied to", "Apply it inbound on the interface where the traffic arrives"),
        ),
        real="Restrict management access to the router itself separately from the traffic passing through it.",
        quiz=(
            ("Which route wins?", "The most specific matching prefix", ("The oldest", "The default route", "The first typed"), "Longest prefix match."),
            ("What does source NAT change?", "The source address of outgoing packets", ("The destination MAC only", "The TTL to zero", "DNS records"), "Replies return to the router, which reverses it."),
            ("Allowing established and related traffic permits", "Replies to connections already allowed", ("Any new inbound connection", "Only ICMP", "Nothing"), "Stateful filtering."),
        ),
    ),
    "vyos-bgp-ospf": Entry(
        explain="""**OSPF** is a link-state protocol used inside one network: routers in an area share a map and compute shortest paths. **BGP** exchanges routes between autonomous systems and chooses by policy. Use OSPF for internal reachability and BGP where you decide what to accept from and announce to another party.

Without filters a BGP speaker can announce routes it should not. Set explicit import and export policy from the start.""",
        diagram="""ISP (AS 65000) --eBGP-- edge (AS 65001) --OSPF-- core -- racks""",
        example="""Announce only your own prefix (1.4 syntax, documentation addresses):

```text
set policy prefix-list OURS rule 10 action 'permit'
set policy prefix-list OURS rule 10 prefix '203.0.113.0/24'
set policy route-map EXPORT rule 10 action 'permit'
set policy route-map EXPORT rule 10 match ip address prefix-list 'OURS'
set protocols bgp system-as '65001'
set protocols bgp neighbor 192.0.2.1 remote-as '65000'
set protocols bgp neighbor 192.0.2.1 address-family ipv4-unicast route-map export 'EXPORT'
set protocols bgp address-family ipv4-unicast network 203.0.113.0/24
commit
```""",
        commands="""show ip ospf neighbor            # neighbours should be Full
show ip bgp summary              # a number of prefixes, not Idle or Active
show ip bgp neighbors 192.0.2.1 advertised-routes
show ip route bgp""",
        failures=(
            ("OSPF neighbour never reaches Full", "Area, subnet mask, timers and MTU on both ends", "Make them match"),
            ("BGP session stays Active", "TCP 179 reachability, neighbour address and AS numbers", "Fix the path or configuration on the side that differs"),
            ("Session up but nothing advertised", "Export policy and whether the prefix is in the routing table", "Correct the prefix list, or install the route being announced"),
        ),
        real="Changes to export policy are reviewed by a second person, because a leak affects other people's networks.",
        quiz=(
            ("Which protocol is normally used between autonomous systems?", "BGP", ("OSPF", "ARP", "DHCP"), "It is policy driven."),
            ("BGP state Active means", "The session is not established and it is trying to connect", ("All is well", "Routes are flowing", "The router is master"), "Check reachability and settings."),
            ("Why an export filter?", "To announce only what you own", ("To speed up OSPF", "To encrypt BGP", "To disable ARP"), "Unfiltered announcements can leak routes."),
        ),
    ),
    "vyos-isp-scenarios": Entry(
        explain="""Two providers give resilience only if failover actually happens and nothing shared sits between them: separate circuits, ideally separate routers and paths. With BGP, both sessions stay up and policy chooses the preferred path: local preference for outbound, AS path prepending to discourage inbound on the backup. Site-to-site tunnels (IPsec) carry private traffic over those links.""",
        diagram="""          ISP A -- edge1 --\\
internet                      core -- site network
          ISP B -- edge2 --/""",
        example="""A failover test is part of the design: with continuous pings running in both directions, shut the primary session, time the recovery, restore it and check traffic returns as intended. An untested backup link is often discovered broken on the day it is needed.

For a tunnel that is up but carries large transfers badly, suspect MTU: encapsulation shrinks the usable packet size, so clamp TCP MSS on the tunnel.""",
        commands="""show ip bgp summary
show vpn ipsec sa
show interfaces
ping <remote> size 1372 do-not-fragment""",
        failures=(
            ("Failover does not happen", "Whether the failed link drops the BGP session or routes", "Use BGP or health checked routes, and BFD for faster detection"),
            ("Tunnel up, large transfers hang", "Ping with do-not-fragment at decreasing sizes", "Lower the tunnel MTU and clamp MSS"),
            ("Traffic returns by the other provider", "Advertisements and prepending", "Adjust what each provider receives; inbound can only be influenced"),
        ),
        real="Record a runbook per provider: circuit ID, support contact, expected routes and how to take the link out deliberately.",
        quiz=(
            ("Which influences your outbound path choice in BGP?", "Local preference", ("AS path prepending to others", "TTL", "DNS TTL"), "Higher local preference wins inside your AS."),
            ("Large transfers hang over a tunnel. Suspect", "MTU", ("DNS", "Disk", "Time zone"), "Encapsulation adds overhead."),
            ("A backup link is trustworthy when", "It has been failed over to in a test", ("It is paid for", "It shows link light", "It was configured once"), "Test the whole path."),
        ),
    ),
}
