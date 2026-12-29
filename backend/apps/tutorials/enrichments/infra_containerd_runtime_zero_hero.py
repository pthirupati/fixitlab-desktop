"""Containerd: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "containerd-runtime-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-containerd-architecture": Entry(
        explain="""containerd is a daemon that manages the life of containers on one host: it pulls images, stores their content, prepares filesystems and supervises running processes. It deliberately does less than Docker. There is no image build and no friendly end-user CLI. Docker Engine uses containerd underneath, and most Kubernetes nodes use it directly.

It is built from **plugins** behind a gRPC API on `/run/containerd/containerd.sock`. The **content store** keeps blobs (manifests, configs, compressed layers) by digest. **Snapshotters** (overlayfs by default on Linux) turn layers into filesystem trees. A **metadata** database records images, containers and snapshots, grouped into **namespaces**. A **container** object is only a definition; a **task** is the running process made from it. The **CRI plugin** is built in and is what the kubelet talks to.

Starting a container, containerd launches a **shim** (`containerd-shim-runc-v2`), and the shim calls **runc**, which creates the namespaces and cgroups and exits. The shim stays as the parent, holds the I/O and reports the exit status. Because of this, restarting or upgrading containerd does not have to stop running containers.

Configuration is `/etc/containerd/config.toml`; data lives under `/var/lib/containerd` and runtime state under `/run/containerd`. containerd 1.x and 2.x use different config versions and plugin section names, so check `containerd --version` before copying a snippet. For high availability there is nothing to cluster: each node is independent and replaceable.""",
        diagram="""kubelet --CRI--> containerd  [CRI plugin | images | content | snapshotter | metadata]
Docker  --gRPC->      |
                      +--> containerd-shim-runc-v2 (one per pod or container)
                                |--> runc (creates, then exits)
                                +--> pause and application processes""",
        example="""**Scenario:** during a containerd patch upgrade a team worries the node's applications will stop. Check the process tree to see why they need not.

Illustrative output (not captured from a live system):

```bash
$ containerd --version
containerd github.com/containerd/containerd v1.7.x
$ ps -o pid,ppid,cmd -C containerd,containerd-shim-runc-v2
    PID    PPID CMD
    812       1 /usr/bin/containerd
   2301       1 /usr/bin/containerd-shim-runc-v2 -namespace k8s.io -id 4be9ec59 -address /run/containerd/containerd.sock
$ sudo systemctl restart containerd && sudo crictl ps -q | wc -l
12
```

The shim's parent is PID 1, not containerd, so the twelve containers are still running after the restart. What is interrupted is management: the kubelet cannot start or inspect anything for those seconds. A change to the configuration still deserves a canary node, because a bad `config.toml` stops containerd from coming back and the node turns NotReady.""",
        commands="""containerd --version                      # 1.x and 2.x configs differ
systemctl status containerd               # is the daemon running and enabled
sudo ctr plugins ls                       # every plugin should be ok; look for error or skip
sudo containerd config dump               # the merged configuration actually in effect
sudo ctr namespaces ls                    # k8s.io for Kubernetes, moby for Docker
journalctl -u containerd --since -30min   # plugin load errors appear at startup""",
        failures=(
            ("unknown service runtime.v1.RuntimeService", "Look for disabled_plugins containing cri in config.toml", "Remove cri from disabled_plugins and restart containerd"),
            ("failed to load plugin in the journal and the unit exits", "journalctl for the plugin name and path in the message", "Fix the reported path or setting and validate with containerd config dump"),
            ("Node turns NotReady after a config change", "systemctl status containerd and the TOML syntax", "Restore the previous config.toml and restart containerd"),
            ("A plugin shows skip in ctr plugins ls", "The reason in the journal, often an unsupported filesystem", "Use a supported backing filesystem or ignore it if that plugin is unused"),
        ),
        real="""Node images are built with a pinned containerd and runc by Packer or the cloud provider, and configuration is applied by Ansible or cloud-init, never edited by hand on one node. Upgrades roll through node pools with `kubectl drain`. Prometheus watches node readiness and the runtime operation errors the kubelet exports, and containerd can expose its own metrics when a metrics address is configured. CI never talks to containerd on production nodes; it pushes to a registry, and the kubelet asks containerd to pull.""",
        quiz=(
            ("Why do containers keep running when containerd restarts?", "Each has a shim process that does not depend on the daemon being up", ("runc stays resident and supervises them", "The kubelet takes over as parent", "The kernel pauses them until it returns"), "The shim holds the process and its I/O."),
            ("In containerd, what is the difference between a container and a task?", "A container is the definition; a task is the running process", ("A task is an image and a container is a volume", "They are synonyms", "A container runs on Linux and a task on Windows"), "ctr shows them separately."),
            ("Which component actually creates the namespaces and cgroups?", "runc", ("The snapshotter", "The content store", "crictl"), "It is the OCI runtime."),
        ),
    ),
    _P + "02-ctr-cli-and-namespaces": Entry(
        explain="""containerd **namespaces** are not Linux namespaces. They are a labelling scheme inside containerd that keeps different clients' objects apart. Kubernetes uses `k8s.io`, Docker uses `moby`, and `ctr` uses `default` unless told otherwise. Images, containers, tasks and snapshots listed in one namespace are invisible from another, although identical content blobs can be shared on disk.

This explains the most common confusion: you pull an image with `ctr`, and Kubernetes still pulls it again, or `ctr containers ls` shows nothing on a busy node. Add `-n k8s.io`.

`ctr` is a debugging tool shipped with containerd. Its interface is not promised to be stable or friendly. It needs fully qualified image names (`docker.io/library/alpine:3.20`), does not read the CRI registry settings unless given `--hosts-dir`, and knows nothing about pods. Use `crictl` for the Kubernetes view and `nerdctl` if you want a Docker-like experience on containerd.

Its real strengths are low-level: exporting and importing image tarballs for air-gapped nodes, checking whether an image's content is complete, and running a throw-away container to separate runtime problems from Kubernetes problems. Access to the containerd socket is equivalent to root, so restrict it. Never delete objects in `k8s.io` by hand on a live node; the kubelet's view will stop matching.""",
        diagram="""containerd
  namespace default : images and containers made by plain ctr
  namespace k8s.io  : everything the kubelet created
  namespace moby    : everything Docker created
  content blobs     : shared by digest underneath""",
        example="""**Scenario:** an air-gapped node cannot reach the registry, so an image is carried in as a tar file. The import "works" but the pod stays in `ImagePullBackOff`.

Illustrative output (not captured from a live system):

```bash
$ sudo ctr images import shop-api.tar
$ sudo ctr -n k8s.io images ls -q | grep shop
$ sudo ctr -n k8s.io images import shop-api.tar
$ sudo ctr -n k8s.io images ls -q | grep shop
registry.example.com/shop/api:2.4
```

The first import went into `default`, where the kubelet never looks. Importing into `k8s.io` fixes it. Two more conditions matter: the name in the tar must be exactly the reference in the pod spec, and the pod's `imagePullPolicy` must not be `Always`, or the kubelet still tries the registry. Check with `crictl images`, which shows what Kubernetes sees.""",
        commands="""sudo ctr namespaces ls
sudo ctr -n k8s.io images ls -q              # images Kubernetes can use
sudo ctr -n k8s.io containers ls             # definitions
sudo ctr -n k8s.io tasks ls                  # running processes and their PIDs
sudo ctr images pull docker.io/library/alpine:3.20
sudo ctr run --rm -t docker.io/library/alpine:3.20 probe sh   # runtime test without Kubernetes
sudo ctr -n k8s.io images export out.tar registry.example.com/shop/api:2.4""",
        failures=(
            ("ctr containers ls is empty on a node with running pods", "Which namespace the command used", "Pass -n k8s.io"),
            ("failed to resolve reference when using a short name", "Whether the reference includes a registry host", "Use the fully qualified name such as docker.io/library/nginx:1.27"),
            ("ctr pull fails on a private registry that pods can pull from", "Whether ctr was given the registry host configuration", "Pass --hosts-dir /etc/containerd/certs.d and credentials with --user"),
            ("Imported image is still pulled by the kubelet", "The exact name in crictl images and the pull policy", "Tag it with the name in the pod spec and use IfNotPresent"),
        ),
        real="""Operators treat `ctr` as a break-glass tool and `crictl` as the daily one, and runbooks say which to use. Air-gapped estates usually do better with an internal registry mirror than with tar files, which are hard to track; when tars are used, the pipeline records their digests and Ansible distributes and imports them. Audit who can reach the socket, since any process with it can start a privileged container and bypass Kubernetes admission control.""",
        quiz=(
            ("Which containerd namespace holds Kubernetes images?", "k8s.io", ("default", "moby", "kube-system"), "kube-system is a Kubernetes namespace, not a containerd one."),
            ("What is true of containerd namespaces?", "They separate clients' objects inside containerd", ("They are the same as Linux PID namespaces", "They are Kubernetes namespaces", "They encrypt images"), "They are bookkeeping."),
            ("Which tool shows pods as the kubelet sees them?", "crictl", ("ctr", "runc", "containerd-shim"), "ctr knows nothing about pods."),
        ),
    ),
    _P + "03-cri-with-kubernetes": Entry(
        explain="""The **Container Runtime Interface** (CRI) is the gRPC API between the kubelet and a runtime. It has a runtime service (pod sandboxes, containers, exec, logs) and an image service (pull, list, remove). containerd implements it with a built-in plugin; CRI-O is another implementation. Docker Engine does not implement it, which is why the dockershim adapter existed until it was removed in Kubernetes 1.24.

Creating a pod runs in order. The kubelet calls `RunPodSandbox`; containerd sets up the pod's network namespace, calls the **CNI** plugin to give it an address, and starts a tiny **pause** container that holds the namespace open. The kubelet then pulls each image, calls `CreateContainer` and `StartContainer`. Containers in the pod join the sandbox, so they share an IP.

Two settings must agree. The kubelet must point at the containerd socket (`containerRuntimeEndpoint`), and both must use the same **cgroup driver**. On systemd distributions that is `systemd`, which in containerd means `SystemdCgroup = true` in the runc options. A mismatch gives unstable pods under load.

The **sandbox image** is configured in containerd, not only in Kubernetes. If it points at a registry the node cannot reach, no pod can start, whatever the application image. Keep it in your mirror and set it to the version your Kubernetes release expects. If CNI is missing, the node reports NotReady even though containerd is healthy.""",
        diagram="""API server -> kubelet --RunPodSandbox--> containerd -> CNI plugin (IP for the pod)
                                              |-> pause container (holds network ns)
                  --PullImage----------------> registry
                  --Create/StartContainer----> shim -> runc (app joins the sandbox)""",
        example="""**Scenario:** a freshly built node is NotReady and pods stay in `ContainerCreating`. containerd is active, so read what the runtime reports about itself.

Illustrative output (not captured from a live system):

```bash
$ sudo crictl info | grep -A4 NetworkReady
        "type": "NetworkReady",
        "status": false,
        "reason": "NetworkPluginNotReady",
        "message": "Network plugin returns error: cni plugin not initialized"
$ ls /etc/cni/net.d
$
```

The directory is empty: the CNI agent has not written its configuration on this node. Look at that DaemonSet's pod on the node (often it cannot pull its image, or a taint keeps it away) and fix that, not containerd. Once the file appears, the runtime condition turns true and the node becomes Ready.""",
        commands="""sudo crictl info                  # RuntimeReady and NetworkReady conditions, effective config
cat /etc/crictl.yaml              # runtime-endpoint: unix:///run/containerd/containerd.sock
sudo containerd config dump | grep -nE 'SystemdCgroup|sandbox'   # driver and pause image
grep -E 'cgroupDriver|containerRuntimeEndpoint' /var/lib/kubelet/config.yaml   # kubeadm nodes
ls /etc/cni/net.d /opt/cni/bin    # CNI configuration and binaries
journalctl -u kubelet --since -10min | grep -i -E 'sandbox|cri'""",
        failures=(
            ("container runtime network not ready: cni plugin not initialized", "ls /etc/cni/net.d and the CNI DaemonSet on the node", "Deploy or repair the CNI plugin so it writes its configuration"),
            ("Failed to create pod sandbox: failed to pull the pause image", "The sandbox image in containerd config and registry reachability", "Point the sandbox image at a reachable mirror and restart containerd"),
            ("Kubelet and runtime cgroup drivers differ, with unstable pods", "SystemdCgroup in containerd against cgroupDriver in the kubelet", "Set both to systemd and restart containerd and the kubelet"),
            ("connection refused on the CRI endpoint", "The socket path in the kubelet config and containerd status", "Start containerd and point the kubelet at the correct socket"),
        ),
        real="""Cluster builds (kubeadm via Ansible, or managed node pools via Terraform) set the socket, cgroup driver and sandbox image together, so they cannot drift. Before a Kubernetes upgrade the team checks which containerd versions the release supports and whether the pause image tag changed, and mirrors it first. Alerts fire on NotReady nodes and on kubelet runtime operation errors. Developers never see any of this: their pods simply stay in ContainerCreating, so the events from `kubectl describe` are the shared starting point.""",
        quiz=(
            ("What is the pause container for?", "Holding the pod's shared namespaces open", ("Pausing the application during upgrades", "Caching images", "Collecting logs"), "Application containers join it."),
            ("Who calls the CNI plugin when a pod is created?", "The container runtime", ("The scheduler", "kube-proxy", "The API server"), "containerd does it while creating the sandbox."),
            ("What must match between kubelet and containerd on a systemd host?", "The cgroup driver", ("The log level", "The data directory", "The metrics port"), "Use systemd for both."),
        ),
    ),
    _P + "04-image-pull-and-unpack": Entry(
        explain="""A pull has two distinct phases, and knowing which one failed saves hours. **Resolve and fetch**: containerd turns the name into a host, asks the registry for the manifest (following authentication redirects), picks the entry in a multi-platform index that matches the node's OS and architecture, and downloads the config and each compressed layer into the **content store**, verifying every digest. **Unpack**: the snapshotter extracts each layer in order into its own snapshot, so a container can later be started from the chain.

Content that already exists is not downloaded again. The two phases stress different resources: fetching uses network, unpacking uses CPU (decompression) and disk I/O, and on large images unpacking is often the slower one.

By default the compressed blobs are kept alongside the unpacked snapshots, so an image costs more disk than its download size. The CRI plugin limits how many layers download concurrently, and the kubelet by default pulls images one at a time per node unless serialised pulls are turned off.

The kubelet removes unused images when the image filesystem passes its high threshold (85 percent by default) until it falls to the low one (80). Deploy by digest so that a node never runs something different from its neighbour under the same tag, and give nodes credentials through `imagePullSecrets` or a kubelet credential provider rather than a password in a file.""",
        diagram="""name -> resolve (hosts.toml, auth) -> index -> manifest for linux/amd64
     -> fetch config + layers --> content store (sha256, compressed)
     -> unpack layer 1 -> layer 2 -> layer 3 --> snapshots (ready to mount)""",
        example="""**Scenario:** a rollout of a 6 GB model-serving image takes many minutes per node although the registry link is fast. Time the phases separately on one node.

Illustrative output (not captured from a live system):

```bash
$ sudo ctr -n k8s.io images check | grep shop/model
registry.example.com/shop/model:3  application/vnd.oci.image.manifest.v1+json  sha256:5d0e...  complete (9/9)  5.8 GiB/5.8 GiB  true
$ sudo ctr -n k8s.io snapshots usage | tail -2
sha256:a41c...  12.6 GiB  48210
sha256:b902...  4.1 KiB   2
```

All blobs are complete, and one snapshot holds 12.6 GiB after unpacking: one enormous layer that must be decompressed by a single stream. More download concurrency cannot help. Splitting the model files into several layers, keeping them out of the image and mounting them, or pre-pulling onto nodes with a DaemonSet are the options that change the result.""",
        commands="""sudo crictl pull registry.example.com/shop/api:2.4    # pull as the kubelet would
sudo crictl images --digests                          # what is on this node
sudo crictl imagefsinfo                               # image filesystem usage
sudo ctr -n k8s.io images check                       # incomplete means missing blobs
sudo ctr -n k8s.io content ls | head                  # blobs by digest and size
sudo crictl rmi --prune                               # remove images no container uses""",
        failures=(
            ("no match for platform in manifest: not found", "The platforms listed in the image index against the node architecture", "Publish an image for the node's architecture or schedule the pod to matching nodes"),
            ("unexpected status code 401 Unauthorized", "The pod's imagePullSecrets and the token's scope", "Provide valid pull credentials for that repository"),
            ("no space left on device while unpacking", "df on /var/lib/containerd and crictl imagefsinfo", "Free unused images or give the image filesystem more space"),
            ("Pull hangs or times out on large layers", "Network path, proxy settings of the containerd service and mirror health", "Configure the proxy or a nearby mirror for containerd"),
        ),
        real="""Large estates keep a registry or pull-through cache near each cluster, so a rollout to hundreds of nodes does not hit one origin. CI publishes multi-platform images with digests, admission policy checks signatures, and Prometheus watches image filesystem usage and pull duration from the kubelet. When the registry is down, running pods continue but rescheduled pods may not start, so registry availability belongs on the critical list.""",
        quiz=(
            ("What happens in the unpack phase?", "Layers are extracted into snapshots", ("The manifest is signed", "Blobs are uploaded back to the registry", "The container is started"), "It is separate from downloading."),
            ("Why can a node use more disk for an image than its download size?", "Compressed blobs and unpacked snapshots are both stored", ("Every layer is stored per pod", "The registry adds padding", "Logs are counted in the image"), "Unpacked data is usually larger still."),
            ("What triggers kubelet image garbage collection?", "Image filesystem usage crossing the high threshold", ("A pod being deleted", "A new tag in the registry", "A containerd restart"), "It removes unused images down to the low threshold."),
        ),
    ),
    _P + "05-snapshots-and-overlays": Entry(
        explain="""A **snapshotter** turns image layers into filesystems. Each unpacked layer is a committed, read-only snapshot with a parent; starting a container prepares one more **active** snapshot on top, which receives writes. Removing the container removes that active snapshot and everything written to it.

On Linux the default is **overlayfs**. It mounts a list of read-only `lowerdir` directories, one writable `upperdir` and a `workdir` as a single tree. Reading falls through to the first layer that has the file. Writing to a lower file first copies the whole file up, so changing one byte of a large file costs the whole file. Deleting creates a **whiteout** that hides the lower entry. Heavy write workloads, databases especially, belong on volumes, which bypass the overlay.

The backing filesystem matters. overlayfs needs `d_type` support; XFS must be formatted with `ftype=1`. Both **space and inodes** can run out: many tiny files exhaust inodes while `df -h` still looks fine. Other snapshotters exist (native, btrfs, zfs, devmapper, and remote lazy-pulling ones such as stargz), each with its own prerequisites.

Do not edit or delete directories under `/var/lib/containerd` yourself. containerd's metadata and garbage collector own them. Put that path on a dedicated, fast disk so that image growth or a log-writing container cannot fill the root filesystem and take the node down.""",
        diagram="""container view (merged)
   upperdir  (active snapshot: writes, whiteouts)   <- removed with the container
   lowerdir  layer 3  (committed)
   lowerdir  layer 2  (committed)  shared by every container using the image
   lowerdir  layer 1  (committed)""",
        example="""**Scenario:** a node reports DiskPressure and pods are evicted, but image cleanup recovers little. Look for a writable layer that grew.

Illustrative output (not captured from a live system):

```bash
$ sudo crictl stats
CONTAINER       NAME        CPU %     MEM       DISK      INODES
9f2c4b7a1d3e1   report      0.80      210MB     38.6GB    1204
4be9ec59473d4   api         2.10      180MB     12.3MB    41
$ sudo crictl exec 9f2c4b7a1d3e1 du -sh /tmp
37G     /tmp
```

One container writes reports into `/tmp`, which lands in its overlay upper directory. Deleting the pod frees it, but the fix is an `emptyDir` with a `sizeLimit` for scratch data and an `ephemeral-storage` limit on the container, so the next runaway evicts only that pod instead of filling the node.""",
        commands="""sudo ctr -n k8s.io snapshots ls | head        # KIND Committed or Active and parents
sudo ctr -n k8s.io snapshots usage            # size and inodes per snapshot
findmnt -t overlay                            # live overlay mounts with lowerdir and upperdir
sudo crictl stats                             # writable layer usage per container
df -h /var/lib/containerd; df -i /var/lib/containerd   # space and inodes
xfs_info /var/lib/containerd | grep ftype     # must be ftype=1 on XFS""",
        failures=(
            ("no space left on device although df -h shows free space", "df -i for inode exhaustion", "Remove the files or images consuming inodes and size the filesystem accordingly"),
            ("overlayfs snapshotter fails to load or mount", "Backing filesystem type and ftype on XFS", "Put the data directory on a filesystem that supports overlay"),
            ("Node under DiskPressure with few images", "crictl stats for large writable layers", "Move scratch writes to sized volumes and set ephemeral storage limits"),
            ("Database in a container has poor write performance", "Whether its data directory is on the overlay", "Store the data on a volume instead of the writable layer"),
        ),
        real="""Node provisioning (Terraform for the disk, cloud-init or Ansible for the mount) gives containerd its own volume, commonly XFS or ext4. Node exporter alerts on both space and inodes, and kubelet eviction thresholds act before the disk is full. Application teams are asked to declare ephemeral storage and to log to stdout rather than to files inside the container.""",
        quiz=(
            ("What happens when a container modifies a file from an image layer?", "The file is copied up into the writable layer first", ("The image layer is rewritten", "The change is kept in memory", "The write is refused"), "Lower layers stay read-only."),
            ("Which layer is destroyed with the container?", "The active writable snapshot", ("The base image layer", "All committed snapshots", "The content store"), "Committed layers are shared."),
            ("Free space is available but writes fail with no space left. What else to check?", "Inodes", ("CPU quota", "DNS", "The cgroup driver"), "Many small files exhaust them."),
        ),
    ),
    _P + "06-crictl-debugging-pods": Entry(
        explain="""`crictl` speaks the CRI, the same API the kubelet uses, so it shows a node as Kubernetes sees it: pod sandboxes, containers, images and their states. Use it when `kubectl` cannot help, for instance when the API server is unreachable, the kubelet is unhealthy, or a pod fails before it produces anything useful in the cluster.

It has two levels of object. `crictl pods` lists **sandboxes**; `crictl ps -a` lists **containers**, including exited ones. A typical path is: find the pod, list its containers, inspect the failed one for exit code and reason, read its logs, then check the kubelet and containerd journals. `crictl logs` reads the files the kubelet keeps under `/var/log/pods`.

Where the failure sits guides you. No sandbox at all points to CNI, the sandbox image or the runtime. A sandbox with no container points to image pull or configuration (a missing Secret, a bad mount). A container that exits repeatedly is the application or its limits.

crictl is for inspection and cleanup, not for running workloads: the kubelet owns what it created and will recreate or remove objects behind your back. Stopping a container with crictl just triggers a restart. Set `/etc/crictl.yaml` so it does not probe for endpoints. Access requires root, so record who uses it on production nodes.""",
        diagram="""symptom              crictl view                      look at
ContainerCreating -> crictl pods: NotReady/none    -> CNI, sandbox image, runtime
ImagePullBackOff  -> sandbox, no container         -> crictl pull, registry auth
CrashLoopBackOff  -> crictl ps -a: Exited, attempts-> crictl logs, inspect exit code""",
        example="""**Scenario:** the API server is down after a control-plane change. On that node, the static pods are what matter and `kubectl` cannot show them.

Illustrative output (not captured from a live system):

```bash
$ sudo crictl ps -a --name kube-apiserver
CONTAINER       IMAGE           CREATED          STATE    NAME             ATTEMPT   POD ID
7d2b0ca585ca1   9a8b7c6d5e4f3   40 seconds ago   Exited   kube-apiserver   6         c6e1886e7f2d1
$ sudo crictl logs --tail 2 7d2b0ca585ca1
E... "command failed" err="unknown flag: --audit-log-pathh"
```

Attempt 6 and Exited mean it crashes at start, and the log names the mistake: a typo in a flag. Edit the manifest in `/etc/kubernetes/manifests`; the kubelet notices and recreates the pod. Nothing needs to be started with crictl.""",
        commands="""sudo crictl pods --namespace kube-system        # sandboxes and their state
sudo crictl ps -a                               # containers including exited, with ATTEMPT count
sudo crictl inspect <container-id>              # exitCode, reason, mounts, env
sudo crictl inspectp <pod-id>                   # sandbox network details
sudo crictl logs --tail 50 <container-id>
sudo crictl exec -it <container-id> sh          # if the image has a shell
sudo crictl statsp                              # resource use per pod sandbox""",
        failures=(
            ("crictl warns about default endpoints or times out connecting", "/etc/crictl.yaml and the socket path", "Set runtime-endpoint and image-endpoint to the containerd socket"),
            ("A container stopped with crictl comes straight back", "Whether the kubelet manages it", "Change the workload in Kubernetes or its static pod manifest instead"),
            ("No containers shown for a failing pod", "crictl pods for the sandbox and the kubelet journal", "Fix the sandbox creation error before looking for application logs"),
            ("Logs are empty for an exited container", "crictl inspect for the exit reason such as OOMKilled or a bad command", "Correct the limit or command shown in the status"),
        ),
        real="""Node access is exceptional: most incidents are solved from `kubectl`, events and central logs. When someone must log in, the runbook gives the crictl sequence, and `kubectl debug node/...` offers an audited alternative to SSH. Logs and journals are shipped off the node, because a replaced node takes them with it, and many teams prefer replacing a suspicious node over repairing it, after collecting the evidence.""",
        quiz=(
            ("The API server is down. What can still show its container's logs?", "crictl logs on the control plane node", ("kubectl logs", "kubectl describe", "The scheduler"), "crictl talks to the runtime directly."),
            ("A pod has a sandbox but no container. What is likely?", "The image or configuration needed to create the container failed", ("The application crashed", "The node has no kernel", "The Service selector is wrong"), "Creation failed before start."),
            ("Why not manage workloads with crictl?", "The kubelet reconciles them and undoes manual changes", ("crictl is read only", "It works only with Docker", "It cannot stop containers"), "Change the source of truth."),
        ),
    ),
    _P + "07-registry-configuration": Entry(
        explain="""Nodes need to know where to pull from, whom to trust and how to authenticate. containerd's current mechanism is a **hosts directory**: set `config_path` in the CRI registry section to `/etc/containerd/certs.d`, then create one subdirectory per registry name, each with a `hosts.toml`. The section name differs: under `plugins."io.containerd.grpc.v1.cri".registry` in 1.x and `plugins."io.containerd.cri.v1.images".registry` in 2.x. The older inline `registry.mirrors` settings are deprecated.

`hosts.toml` lists hosts to try in order before falling back to `server`. Each host has `capabilities` (`pull`, `resolve`, `push`) and may give a `ca` file, a client certificate or `skip_verify`. A mirror for Docker Hub goes in `certs.d/docker.io/`. If a mirror serves a project under a path, `override_path` controls how the URL is built.

Changes to files under `certs.d` are read on the next pull; changing `config.toml` needs a restart.

Trust: prefer adding your internal CA to skipping verification. Anyone who can intercept an unverified connection can give your nodes any image they like. Credentials for pods belong in `imagePullSecrets` or a kubelet credential provider (cloud registries issue short-lived tokens that way).

A mirror is a dependency. Keeping the origin as fallback gives availability but, in a restricted network, may be impossible or undesirable, so make the mirror itself highly available.""",
        diagram="""pull docker.io/library/nginx
  certs.d/docker.io/hosts.toml
     1) https://mirror.example.com   (pull, resolve; CA file)   -- ok --> done
     2) server = https://registry-1.docker.io   (fallback)""",
        example="""**Scenario:** add an internal mirror with a private CA and confirm that pulls use it.

```toml
# /etc/containerd/certs.d/docker.io/hosts.toml
server = "https://registry-1.docker.io"

[host."https://mirror.example.com"]
  capabilities = ["pull", "resolve"]
  ca = "/etc/containerd/certs.d/docker.io/ca.crt"
```

Illustrative output (not captured from a live system):

```bash
$ sudo ctr images pull --hosts-dir /etc/containerd/certs.d docker.io/library/busybox:1.36
$ sudo crictl pull docker.io/library/nginx:1.27
Image is up to date for sha256:4f1a2b3c4d5e...
```

Then look at the mirror's access log for those requests: a successful pull alone proves nothing, because the fallback would have served it. If `ctr` with `--hosts-dir` works but `crictl` still bypasses the mirror, the CRI `config_path` is not set or containerd was not restarted after setting it.""",
        commands="""sudo containerd config dump | grep -n config_path       # must point at certs.d
cat /etc/containerd/certs.d/docker.io/hosts.toml
curl -v --cacert ca.crt https://mirror.example.com/v2/   # 200 or 401 proves TLS and reachability
sudo crictl pull registry.example.com/shop/api:2.4
journalctl -u containerd --since -5min | grep -i -E 'trying next host|x509|401'
systemctl show containerd -p Environment              # HTTP_PROXY and NO_PROXY in effect""",
        failures=(
            ("x509: certificate signed by unknown authority", "The ca entry in hosts.toml and the served chain", "Reference the internal CA file for that host"),
            ("http: server gave HTTP response to HTTPS client", "The scheme in hosts.toml against what the registry serves", "Serve the registry over TLS, or declare an http host only for an isolated test"),
            ("Pulls still go to the public registry", "config_path in the effective config and mirror access logs", "Set config_path, restart containerd and name the directory after the registry"),
            ("Pulls fail behind a corporate proxy", "Environment of the containerd unit", "Set HTTPS_PROXY and NO_PROXY in a systemd drop-in and restart"),
        ),
        real="""Registry settings are part of the node baseline, delivered by Ansible, cloud-init or a managed node pool setting, and tested by a canary pull after every change. Harbor, Artifactory or a cloud registry acts as proxy cache and scanning point, so security can block images centrally. Certificate expiry is monitored, since an expired registry or CA certificate stops every new pod. The proxy and DNS teams are part of the path.""",
        quiz=(
            ("What names the subdirectory under certs.d?", "The registry host in the image reference", ("The mirror's IP address", "The Kubernetes namespace", "The image tag"), "docker.io images use certs.d/docker.io."),
            ("Why is a successful pull not proof the mirror is used?", "containerd can fall back to the origin server", ("Pulls are always cached in memory", "The mirror cannot log", "crictl never contacts registries"), "Check the mirror's logs."),
            ("What is the risk of skip_verify = true?", "Images can be substituted by anyone intercepting the connection", ("Pulls become slower", "Layers cannot be cached", "Tags stop resolving"), "Trust the correct CA instead."),
        ),
    ),
    _P + "08-security-and-seccomp": Entry(
        explain="""A container is a process on a shared kernel, so the kernel's controls are the boundary. **Capabilities** limit root's powers. **seccomp** filters which system calls may be made. **AppArmor** or **SELinux** restrict what files and operations are allowed. **User namespaces** can map container root to an unprivileged host ID. containerd and runc apply these according to the OCI spec that the CRI plugin builds from the pod's securityContext.

The surprise: under Kubernetes a container runs **unconfined by seccomp unless asked**. Set `securityContext.seccompProfile.type: RuntimeDefault` on pods, or enable the kubelet's `seccompDefault` option (stable since 1.27) to apply it node-wide. `Localhost` profiles are JSON files placed under `/var/lib/kubelet/seccomp/` on every node that may run the pod. `privileged: true` removes all of these protections.

For workloads you do not trust, namespaces are not enough; a **RuntimeClass** can select a sandboxed runtime such as gVisor or Kata Containers, which containerd runs through a different shim.

Then there is the host itself: patch runc and containerd promptly (escapes have been found in runc), protect the containerd socket (it is root), and keep nodes minimal. Image signature verification usually happens at admission in the cluster. Tightening is iterative: audit first, then enforce, or working applications will break in ways that look random.""",
        diagram="""pod securityContext -> kubelet -> containerd CRI -> OCI spec -> runc applies
                                                        capabilities | seccomp | AppArmor/SELinux
untrusted pod -> RuntimeClass -> shim for gVisor or Kata (extra isolation)""",
        example="""**Scenario:** check whether running containers are filtered by seccomp, then prove the fix.

Illustrative output (not captured from a live system):

```bash
$ sudo crictl exec 4be9ec59473d4 grep Seccomp /proc/1/status
Seccomp:        0
Seccomp_filters:        0
$ kubectl patch deployment api -p '{"spec":{"template":{"spec":{"securityContext":{"seccompProfile":{"type":"RuntimeDefault"}}}}}}'
deployment.apps/api patched
$ sudo crictl exec 7d2b0ca585ca1 grep Seccomp: /proc/1/status
Seccomp:        2
```

`0` means no filtering; `2` means a filter is active. The new pod has a different container ID. If the application now fails with `Operation not permitted`, identify the system call (an audit-mode profile with `SCMP_ACT_LOG` records them) and add exactly that to a Localhost profile rather than returning to Unconfined.""",
        commands="""sudo crictl inspect <id> | grep -iA3 -E 'seccomp|apparmor|privileged'
sudo crictl exec <id> grep -E 'Seccomp|CapEff|NoNewPrivs' /proc/1/status
kubectl get pods -A -o jsonpath='{range .items[*]}{.metadata.name} {.spec.containers[*].securityContext.privileged}{"\\n"}{end}'
runc --version                                   # track against security advisories
ls -l /run/containerd/containerd.sock            # root only
kubectl get runtimeclass""",
        failures=(
            ("CreateContainerError: cannot load seccomp profile", "The file under /var/lib/kubelet/seccomp on that node", "Distribute the profile to every node before referencing it"),
            ("Operation not permitted after enabling RuntimeDefault", "Which system call is blocked using an audit profile", "Allow that call in a custom Localhost profile"),
            ("Pod rejected for violating the Restricted policy", "The admission message naming the fields", "Set runAsNonRoot, drop capabilities and a seccomp profile in the spec"),
            ("RuntimeClass pod stuck with no runtime for handler", "containerd runtimes configuration on the node", "Install and register the handler on nodes and schedule the pod there"),
        ),
        real="""Security baselines are enforced at admission (Pod Security Admission, Kyverno or Gatekeeper) rather than by hoping each manifest is right. Profiles are distributed by a DaemonSet or the Security Profiles Operator. Runtime detection tools such as Falco watch for unexpected behaviour and feed the SIEM. runc advisories trigger an expedited node image rebuild and rolling replacement, which is only painless if the pipeline for node images already exists.""",
        quiz=(
            ("What seccomp confinement does a Kubernetes container get when nothing is configured?", "None, unless the kubelet enables seccompDefault", ("The RuntimeDefault profile always", "A profile denying all calls", "The image's own profile"), "Set it explicitly."),
            ("Where must a Localhost seccomp profile exist?", "On each node, under the kubelet's seccomp directory", ("Inside the image", "In a ConfigMap only", "In the registry"), "The runtime reads it from the node."),
            ("When is a sandboxed runtime worth its overhead?", "When running code that is not trusted", ("For every static website", "When images are large", "When the registry is private"), "It adds a second boundary."),
        ),
    ),
    _P + "09-performance-tuning": Entry(
        explain="""Performance work on a container runtime is about container **start-up time**, image handling and resource isolation, not query plans or indexes (the key concepts listed earlier on this page about databases do not apply to containerd).

Start-up time breaks into scheduling, sandbox and network setup, image pull, unpack, and the application's own initialisation. Measure before changing anything; the pull usually dominates for cold nodes and the application for warm ones.

For images: keep them small, share base layers, avoid one huge layer, cache near the cluster, pre-pull critical images, and consider parallel image pulls by the kubelet (`serializeImagePulls: false`) with containerd's concurrent download limit. Lazy-pulling snapshotters can start containers before the whole image arrives, at the price of runtime dependency on the registry.

For disk: give `/var/lib/containerd` a fast dedicated disk. Unpacking and many concurrent starts are I/O bound.

For CPU and memory: requests and limits become cgroup settings. CPU limits throttle and show as latency; memory limits kill. Use the systemd cgroup driver and reserve resources for the kubelet, containerd and the OS (`systemReserved`, `kubeReserved`) so that workloads cannot starve the runtime itself, which would make the whole node flap. Very high pod density multiplies shim processes, probes and log writes, so exec probes on short intervals become a surprising cost.""",
        diagram="""start latency = schedule + sandbox/CNI + pull + unpack + app init
node allocatable = capacity - systemReserved - kubeReserved - eviction threshold
                                  (keeps kubelet and containerd responsive)""",
        example="""**Scenario:** autoscaling is too slow; new pods on new nodes take 95 seconds. Read the timeline instead of guessing.

Illustrative output (not captured from a live system):

```bash
$ kubectl describe pod api-6d9f7c5b8d-2xkqp | grep -E 'Scheduled|Pulling|Pulled|Started'
  Normal  Scheduled  95s   default-scheduler  Successfully assigned shop/api to node7
  Normal  Pulling    88s   kubelet            Pulling image "registry.example.com/shop/api@sha256:9b2c..."
  Normal  Pulled     21s   kubelet            Successfully pulled image in 1m7s
  Normal  Started    19s   kubelet            Started container api
```

Sixty-seven of the seconds are the pull. CPU tuning would be wasted effort. The team moved build tools out of the image, cutting it from 2.1 GB to 260 MB, and added a pull-through cache in the region; they re-measured the same events afterwards and kept the numbers with the change.""",
        commands="""kubectl describe pod POD                  # timestamps between Pulling and Started
sudo crictl images                        # sizes of what nodes hold
sudo crictl statsp                        # per pod CPU and memory
cat /sys/fs/cgroup/kubepods.slice/cpu.stat   # nr_throttled on cgroup v2 nodes
iostat -x 5                               # saturation of the containerd disk
kubectl get --raw /api/v1/nodes/NODE/proxy/metrics | grep kubelet_runtime_operations_duration""",
        failures=(
            ("Pods take minutes to start on new nodes only", "Pull duration in pod events", "Shrink images and cache or pre-pull them near the nodes"),
            ("Latency spikes with low average CPU", "Throttling counters in the pod cgroup", "Raise or remove the CPU limit after confirming the request is right"),
            ("Node flaps NotReady under load with PLEG messages", "Disk latency and reserved resources for system daemons", "Reserve CPU and memory for system services and use a faster disk"),
            ("Many simultaneous pulls saturate the node disk", "iostat during a rollout", "Cap parallel pulls and stagger the rollout"),
        ),
        real="""Platform teams track pod start latency as a service objective, with Grafana panels from kubelet metrics, and change one variable at a time on a canary pool. Node shapes and disks are Terraform variables, kubelet and containerd settings come from the node bootstrap, and CI reports image size on each pull request so growth is noticed when it happens, not during an outage.""",
        quiz=(
            ("Cold pods are slow to start and events show a long pull. What helps most?", "Smaller images and a nearby cache", ("A higher CPU limit", "More replicas of containerd", "A larger etcd"), "Fix the dominant phase."),
            ("Why reserve resources for system daemons?", "So workloads cannot starve the kubelet and runtime", ("So images pull from memory", "So pods get more CPU", "So logs are not written"), "A starved runtime makes the node unhealthy."),
            ("What does a CPU limit do to a busy container?", "Throttles it", ("Kills it", "Moves it to another node", "Removes its image"), "It shows as latency."),
        ),
    ),
    _P + "10-enterprise-container-hosts": Entry(
        explain="""Running containerd across a fleet is a lifecycle problem. Each node needs a supported operating system, a pinned containerd and runc, consistent configuration, registry access, monitoring and a way to be replaced. Treat nodes as **immutable**: build an image, roll it out by adding new nodes, draining old ones and deleting them. Patching in place leaves every host slightly different.

Versions move together. A Kubernetes release is tested with particular containerd lines; containerd 2.x changed the configuration version and removed some long-deprecated features, so an upgrade from 1.x needs the config converted and tested. Support windows and the cgroup v2 transition should drive the plan, not surprise it.

Hardening: a minimal or container-optimised OS, no interactive logins by default, a root-only containerd socket with nothing mounting it, separate disks for runtime data, time synchronised, kernel and runc patched quickly, and audit logging. Availability comes from having more nodes and spreading replicas, with PodDisruptionBudgets so maintenance does not remove them all at once. There is no containerd cluster to keep alive.

Finally decide what you operate yourself. Managed node pools take care of the OS and runtime versions but limit customisation; self-managed nodes give control and make every advisory your job. Write down which choice was made and who owns each part.""",
        diagram="""image pipeline: base OS + containerd + runc + config -> test cluster -> versioned image
rollout: add new node -> cordon + drain old -> delete old   (repeat in small batches)
watch: node Ready, runtime errors, disk, version skew""",
        example="""**Scenario:** a runc security fix must reach 120 nodes without an outage. First find the spread of versions, then replace in batches.

Illustrative output (not captured from a live system):

```bash
$ kubectl get nodes -o custom-columns='V:.status.nodeInfo.containerRuntimeVersion' --no-headers | sort | uniq -c
    104 containerd://1.7.x-a
     16 containerd://1.7.x-b
$ kubectl drain node07 --ignore-daemonsets --delete-emptydir-data
node/node07 cordoned
node/node07 drained
```

The runtime version column does not show runc, so the image label or package inventory is checked as well. With 120 nodes and spare capacity for 10, batches of 10 mean twelve rounds. A drain blocked by a PodDisruptionBudget is correct behaviour: find the unhealthy replicas instead of forcing the eviction.""",
        commands="""kubectl get nodes -o wide                 # OS, kernel and runtime versions per node
containerd --version; runc --version      # on a node
sudo containerd config migrate            # print the config in the newer format (containerd 2.x)
sudo containerd config dump               # effective settings to compare between nodes
kubectl drain NODE --ignore-daemonsets --delete-emptydir-data
kubectl uncordon NODE                     # return it if the change is abandoned""",
        failures=(
            ("containerd fails to start after upgrading to 2.x", "The journal for unsupported config keys", "Migrate the configuration and test it on a canary node first"),
            ("Drain never completes", "PodDisruptionBudgets and unhealthy replicas", "Restore healthy replicas or add capacity before draining"),
            ("Nodes behave differently after months in service", "Compare config dump and package versions between nodes", "Replace nodes from one versioned image instead of editing them"),
            ("Pods stuck after a node was deleted without draining", "Pod status and volume attachments", "Drain before deletion and let controllers recreate pods elsewhere"),
        ),
        real="""A typical chain is Packer or an image builder for the node image, Terraform for node pools, Ansible only for what cannot be baked, GitOps for cluster add-ons, and Prometheus and Grafana for fleet health. The CMDB or cluster inventory records versions, vulnerability scanners report the node OS, and the change board approves the rollout plan with its rollback: keep the previous image and scale its pool back up.""",
        quiz=(
            ("What is the advantage of replacing nodes instead of patching them in place?", "Every node matches one tested image and rollback is simple", ("It needs no spare capacity", "Pods never restart", "It avoids using a registry"), "Drift is eliminated."),
            ("What protects availability while draining nodes?", "Enough replicas and PodDisruptionBudgets", ("A second containerd daemon", "Larger images", "Host networking"), "Budgets limit concurrent disruption."),
            ("What should be done before moving a fleet from containerd 1.x to 2.x?", "Convert and test the configuration on canary nodes", ("Delete all images", "Switch to the cgroupfs driver", "Disable the CRI plugin"), "Config keys and features changed."),
        ),
    ),
}
