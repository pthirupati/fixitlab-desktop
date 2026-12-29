@@ containerd-runtime-zero-hero-m01-containerd-architecture
summary: Follow a container from the gRPC call through containerd, the shim and runc, and learn where each piece keeps its state.
minutes: 30
== overview
containerd is a daemon that manages the whole life of containers on one host: it downloads images, stores their layers, prepares a root filesystem, and asks a low-level runtime to start the process. It is the runtime under most Kubernetes distributions and under Docker Engine.

It exists so that these jobs sit in a small, stable service with an API, and the tools above it (kubelet, Docker, nerdctl) do not each reimplement them. It deliberately does not build images, does not manage a multi-host cluster, and has no friendly end-user command line. `ctr`, the client shipped with it, is a debugging tool.

Knowing the architecture matters the first time a node misbehaves: whether a restart of containerd kills running containers, why a process has a parent called `containerd-shim-runc-v2`, or why an image that "was pulled" is invisible to Kubernetes all follow from how the parts are split. If you only want to run a few containers on a laptop, use Docker or Podman and leave containerd underneath.
== how
containerd is one process made of plugins. Each plugin provides one capability and registers itself at start-up: a content store, snapshotters, a metadata database, runtime management, and the CRI plugin that the kubelet talks to. Clients connect over gRPC on a Unix socket, `/run/containerd/containerd.sock`.

State is split in two directories. `root` (default `/var/lib/containerd`) holds what must survive a reboot: blobs, unpacked snapshots and the `meta.db` database. `state` (default `/run/containerd`) holds runtime data such as sockets and task bundles, and is expected to vanish on reboot.

Starting a container goes in order: the image content is already in the content store, a snapshotter prepares a writable layer, containerd writes an OCI runtime spec, then it starts a shim. The shim runs `runc`, which creates the namespaces and cgroups and exits. The shim stays as the parent of the container process, holds its stdio and reports the exit code.

| Component | Job | Lives as long as |
|---|---|---|
| containerd | API, images, snapshots, metadata | the service |
| containerd-shim-runc-v2 | parent of the container, stdio, exit status | the container or pod |
| runc | create and start the OCI container | a few milliseconds |
| snapshotter | prepare the root filesystem | part of containerd or a proxy plugin |

> [!GOTCHA] In containerd a "container" is only metadata (image, spec, snapshot key). The running process is a separate object called a "task". A container with no task is not an error; nothing has been started for it yet.
== diagram flow | From API call to running process
Client :: kubelet, nerdctl or ctr sends a gRPC request on the socket
containerd :: resolves the image and records container metadata
Snapshotter :: prepares the writable root filesystem
Shim :: one process per container or pod, survives containerd restarts
runc :: creates namespaces and cgroups, starts the process, exits
== walkthrough
The examples ask a running daemon what it is made of, then show the process tree that proves the shim, not containerd, is the parent of your workload. Run them on a test host with containerd installed.
== example Check versions and loaded plugins
The plugin list is the quickest map of what this daemon can do. A plugin in `skip` state did not load because the host lacks what it needs.
```bash
$ sudo ctr version
Client:
  Version:  v2.1.4
  ...
Server:
  Version:  v2.1.4
  ...
$ sudo ctr plugins ls | egrep 'TYPE|snapshotter|cri'
TYPE                                  ID           PLATFORMS      STATUS
io.containerd.snapshotter.v1          overlayfs    linux/amd64    ok
io.containerd.snapshotter.v1          zfs          linux/amd64    skip
io.containerd.cri.v1                  images       -              ok
io.containerd.cri.v1                  runtime      linux/amd64    ok
io.containerd.grpc.v1                 cri          -              ok
```
== example See the shim as the parent process
Start one container in a throwaway namespace and look at the tree.
```bash
$ sudo ctr images pull docker.io/library/nginx:1.27-alpine
...
$ sudo ctr run -d docker.io/library/nginx:1.27-alpine web1
$ sudo ctr tasks ls
TASK    PID     STATUS
web1    4312    RUNNING
$ ps -o pid,ppid,cmd --ppid 1 | grep shim
4290       1 /usr/bin/containerd-shim-runc-v2 -namespace default -id web1 -address /run/containerd/containerd.sock
$ ps -o pid,ppid,cmd -p 4312
  PID  PPID CMD
 4312  4290 nginx: master process nginx -g daemon off;
```
== example Restart the daemon and keep the workload
The task keeps its PID because the shim holds it, not containerd.
```bash
$ sudo systemctl restart containerd
$ sudo ctr tasks ls
TASK    PID     STATUS
web1    4312    RUNNING
```
== fail ctr: failed to dial "/run/containerd/containerd.sock": context deadline exceeded
cause: The daemon is not running, is still starting, or listens on a different socket, so the client has nothing to connect to.
fix: Check the service and its log with `journalctl -u containerd`. A syntax error in `/etc/containerd/config.toml` stops it at start-up; fix the line it names and restart. If the socket path was changed, pass it with `ctr --address`.
check: systemctl is-active containerd
```output
failed
```
== fail Container exists but no process is running
cause: A container object was created (for example with `ctr containers create`) or its task exited and was deleted. containerd keeps the metadata until you remove it.
fix: Start a task for it with `ctr tasks start`, or remove it with `ctr containers rm` if it is left over.
check: sudo ctr containers ls && sudo ctr tasks ls
```output
CONTAINER    IMAGE                                   RUNTIME
web2         docker.io/library/nginx:1.27-alpine     io.containerd.runc.v2
TASK    PID    STATUS
```
== fail ctr: failed to create shim task: OCI runtime create failed
cause: runc refused to start the container. The end of the message names the reason, commonly a command that does not exist in the image or a mount source that is missing on the host.
fix: Read the text after `runc create failed:`. Correct the command or path, delete the half-created container with `ctr containers rm`, and run again.
check: sudo journalctl -u containerd --since -5min | grep -i 'runc create failed'
```output
... runc create failed: unable to start container process: exec: "nginxx": executable file not found in $PATH ...
```
== practice
On a test VM, run a long-lived container with `ctr run -d`, note its PID, then stop the containerd service completely. Confirm with `ps` that the process and its shim are still alive and that `ctr` can no longer connect. Start the service again and verify that `ctr tasks ls` reports the same PID. Finish by killing the task (`ctr tasks kill -s SIGKILL web1`), deleting it, and removing the container, and check that the shim process is gone.
== real
Platform teams mostly meet containerd as a line in node provisioning: a pinned version, a templated `config.toml`, and alerts on the service. The split between daemon and shim is what allows patching containerd on a live node without draining it, although many teams still drain for upgrades that change the config format or the runc version. At scale the usual problems are a full `/var/lib/containerd` disk and configuration drift between node pools, so disk usage and a config checksum are worth monitoring.
== takeaways
- containerd manages images, snapshots and container lifecycle behind a gRPC socket; runc only creates the process.
- The shim is the parent of the workload, which is why restarting containerd does not stop containers.
- `root` under `/var/lib/containerd` persists, `state` under `/run/containerd` does not.
- "Container" means metadata and "task" means the running process.

> [!TIP] When something is slow or stuck, `sudo ctr plugins ls` first. A snapshotter or CRI plugin in `error` state explains many symptoms that look unrelated.
== quiz
? containerd is restarted during a package upgrade. What happens to containers that are already running?
+ They keep running because each shim, not the daemon, is the parent of the processes
- They are stopped and started again by containerd once the new daemon has loaded meta.db
- They keep running only if the kubelet is connected and can hold their stdio open
- They are paused by the kernel cgroup freezer until the socket accepts connections
= The shim stays alive and holds stdio and exit status; the new daemon reconnects to it.
? Which component is still running an hour after a container was started successfully?
+ containerd-shim-runc-v2, which waits on the container process
- runc, which supervises the container and restarts it on failure
- The snapshotter process that was spawned to mount that one container
- A second containerd process forked to own the container's namespaces
= runc exits after creating and starting the container; the shim remains.
? A host was rebooted. Which of these is expected to be gone?
+ Task bundles and sockets under /run/containerd
- Image blobs under /var/lib/containerd
- The metadata database that lists containers
- Unpacked snapshots of previously pulled images
= /run holds volatile state; /var/lib/containerd persists across reboots.
? `ctr containers ls` shows web2 but `ctr tasks ls` does not. What does this mean?
+ The metadata exists but no process has been started or it was deleted
- The shim has lost contact and the process is running unsupervised on the host
- The image was removed, so containerd hides the process from the task list
- The container runs in another namespace from the one that holds its metadata
= Containers and tasks are separate objects, both scoped to the same namespace.
? containerd exits immediately after an edit to config.toml. Where do you look first?
+ journalctl -u containerd, which prints the parse or plugin error
- ctr plugins ls, which lists the plugin that rejected the new setting
- crictl info, which reports the configuration the daemon last tried to load
- The shim logs under /run, which record why the daemon stopped
= With the daemon down, clients cannot answer; the service log holds the start-up error.

@@ containerd-runtime-zero-hero-m02-ctr-cli-and-namespaces
summary: Use ctr to inspect images, containers and tasks, and stop being fooled by the namespace that hides them.
minutes: 30
== overview
`ctr` is the client that ships with containerd. It maps almost one to one onto the daemon's API, which makes it useful for finding out what containerd really holds, without the kubelet or Docker interpreting it for you.

Namespaces are containerd's way of letting several clients share one daemon without seeing each other's objects. Kubernetes works in `k8s.io`, Docker in `moby`, and `ctr` defaults to `default`. They are a naming boundary in the metadata database and have nothing to do with Linux kernel namespaces.

This is the source of the most common containerd confusion: an operator pulls an image with `ctr`, the pod still tries to download it, because the image went into `default` while the kubelet reads `k8s.io`.

Do not use `ctr` to run production workloads. It has no restart policy, no port publishing and no stability promise for scripts. For day-to-day container work use nerdctl; for Kubernetes pods use `crictl`.
== how
Every gRPC request carries a namespace. The metadata store keys images, containers, snapshots, leases and content references by it, so two namespaces can each have an image with the same name pointing at different digests. Content blobs themselves are stored once by digest; a namespace only gains a reference to them. Deleting an image in one namespace therefore does not necessarily free disk space.

`ctr` picks the namespace from `-n` or from the `CONTAINERD_NAMESPACE` environment variable. The flag goes before the subcommand: `ctr -n k8s.io images ls`.

Unlike Docker, `ctr` wants fully qualified references. `nginx` is not expanded to `docker.io/library/nginx:latest`. It also does not read the registry mirror settings of the CRI plugin; pass `--hosts-dir` when you need them.

| Object | List command | Typical namespaces |
|---|---|---|
| image | ctr -n NS images ls | default, k8s.io, moby |
| container | ctr -n NS containers ls | metadata only |
| task | ctr -n NS tasks ls | running processes |
| snapshot | ctr -n NS snapshots ls | filesystem layers |

> [!GOTCHA] `ctr -n k8s.io containers rm` or `tasks kill` on a Kubernetes node acts behind the kubelet's back. The kubelet notices and recreates the container, and you have only destroyed the evidence you wanted to study. Read in `k8s.io`; change through `kubectl` or `crictl`.
== diagram map | One daemon, separate views | containerd
default :: where ctr looks when you give no -n flag
k8s.io :: images and containers created through the CRI plugin
moby :: containers started by Docker Engine
Content store :: blobs shared by digest across namespaces
== walkthrough
First find which namespaces exist and what each holds. Then move an image from a tar file into the namespace Kubernetes reads, and run a command inside a task for debugging.
== example Find where the objects are
```bash
$ sudo ctr namespaces ls
NAME    LABELS
default
k8s.io
moby
$ sudo ctr images ls -q
$ sudo ctr -n k8s.io images ls -q | head -3
registry.k8s.io/coredns/coredns:v1.12.0
registry.k8s.io/pause:3.10
registry.k8s.io/kube-proxy:v1.32.2
```
== example Load an image for Kubernetes without a registry
Export on a machine that has the image, import on the node into `k8s.io`.
```bash
$ sudo ctr images export app.tar registry.example.com/app:1.4.0
$ sudo ctr -n k8s.io images import app.tar
registry.example.com/app:1.4.0    saved
...
$ sudo crictl images | grep app
registry.example.com/app    1.4.0    9c1b6f3a2e1d4    48.2MB
```
== example Execute inside a task and stop it cleanly
`--exec-id` names the extra process. A task must be killed before it can be deleted.
```bash
$ sudo ctr run -d docker.io/library/alpine:3.20 box1 sleep 3600
$ sudo ctr tasks exec --exec-id dbg1 box1 cat /etc/alpine-release
3.20.3
$ sudo ctr tasks kill -s SIGKILL box1
$ sudo ctr tasks delete box1
$ sudo ctr containers rm box1
$ sudo ctr containers ls -q
```
== fail ctr: failed to resolve reference "nginx": object required
cause: `ctr` does not apply a default registry or tag, so a short name cannot be parsed into a reference.
fix: Use the full form, `docker.io/library/nginx:1.27-alpine`.
check: sudo ctr images pull docker.io/library/nginx:1.27-alpine
== fail Pod reports ImagePullBackOff although the image was imported on the node
cause: The import went into the `default` namespace, which the CRI plugin never reads. An `imagePullPolicy` of `Always` would also force a registry lookup.
fix: Import again with `-n k8s.io` and set the pull policy to `IfNotPresent` or `Never` for an image that exists only locally.
check: sudo ctr -n k8s.io images ls -q | grep registry.example.com/app
```output
```
== fail cannot delete a non stopped container: {running ...}
cause: The task is still running; containerd will not delete the process object underneath it.
fix: Send `ctr tasks kill -s SIGKILL ID`, then `ctr tasks delete ID`, then remove the container.
check: sudo ctr tasks ls
```output
TASK    PID     STATUS
box1    5120    RUNNING
```
== practice
Create a namespace called `lab` with `ctr namespaces create lab`, pull `docker.io/library/alpine:3.20` into it, and prove that `ctr images ls -q` in `default` does not show it. Export it from `lab`, import it into `default`, and list both. Finally remove the images and the `lab` namespace. Success is `ctr namespaces ls` no longer listing `lab`; if removal is refused, something is still left in it.
== real
Engineers reach for `ctr` in two situations: air-gapped or broken-registry nodes where an image must be side-loaded from a tar file, and incidents where the kubelet's view disagrees with what is on disk. Teams that write runbooks around `ctr` pin them to a containerd version, because its flags and output are not treated as a stable interface. A habit that prevents mistakes is to type the `-n` flag every time, or to export `CONTAINERD_NAMESPACE` only in a shell dedicated to one investigation.
== takeaways
- containerd namespaces separate clients' objects in metadata; they are not kernel namespaces.
- Kubernetes objects live in `k8s.io`, Docker's in `moby`, and `ctr` defaults to `default`.
- `ctr` needs full image references and does not inherit CRI registry settings.
- Stop and delete the task before deleting the container.

> [!TIP] Side-loading for a cluster: import on every node that may schedule the pod, and verify with `crictl images`, which shows exactly what the kubelet can see.
== quiz
? You run `ctr images ls` on a busy Kubernetes node and get an empty list. Why?
+ The command looked in the default namespace; pod images are in k8s.io
- Images are removed from the list as soon as containers have been created from them
- The kubelet stores its images outside containerd in its own directory
- ctr only lists images that were pulled by ctr in the current shell session
= The CRI plugin uses the k8s.io namespace, selected with -n k8s.io.
? Two namespaces hold the same image. You remove it from one. What happens to disk usage?
+ Little or nothing, because the other namespace still references the blobs
- It drops by the full image size since each namespace keeps a private copy
- It drops by half because blobs are split evenly between referencing namespaces
- The removal is refused until the image is deleted from both namespaces
= Content is stored once by digest and collected only when unreferenced.
? Which command imports a tar file so that a pod can use it?
+ ctr -n k8s.io images import app.tar
- ctr images import app.tar --namespace-target=cri
- ctr -n moby images import app.tar
- ctr -n default images import app.tar
= The -n flag precedes the subcommand and must name k8s.io.
? A colleague kills a task in k8s.io with ctr to "fix" a stuck pod. What is the likely result?
+ The kubelet sees the container exit and starts a new one, losing the state to debug
- The pod is deleted from the API server because its runtime object disappeared
- containerd blocks the signal since tasks in k8s.io are protected from ctr
- The node is marked NotReady until the task is recreated by hand with ctr
= The kubelet reconciles toward the pod spec regardless of who killed the process.
? `ctr images pull nginx` fails while `docker pull nginx` works. What is the reason?
+ ctr does not expand short names into a registry, repository and tag
- ctr cannot authenticate to Docker Hub without a configured API token
- The nginx image uses a manifest format that only Docker understands
- ctr pulls through the CRI plugin, which blocks images from Docker Hub
= Docker adds docker.io/library and latest; ctr takes the reference literally.

@@ containerd-runtime-zero-hero-m03-cri-with-kubernetes
summary: Trace how the kubelet drives containerd through CRI and configure the cgroup driver, sandbox image and endpoint correctly.
minutes: 35
== overview
The Container Runtime Interface (CRI) is the gRPC API the kubelet uses to run pods. It lets Kubernetes support any runtime that implements it, instead of carrying runtime-specific code. containerd implements CRI in a built-in plugin, so the kubelet talks to the same socket that other clients use. The Docker shim that once sat between the two was removed in Kubernetes 1.24.

This is where node problems surface. A node stuck in `NotReady`, pods stuck in `ContainerCreating`, or kubelet and runtime fighting over cgroups are all CRI-boundary failures, and each comes from a handful of settings in `config.toml` or the kubelet configuration.

You only need this knowledge on nodes you operate. In a managed service where the provider owns the node image, change these settings through the provider's node configuration options, if offered, because hand edits are lost when nodes are replaced.
== how
CRI has two services: RuntimeService (sandboxes, containers, exec, logs) and ImageService (pull, list, remove). To start a pod the kubelet calls `RunPodSandbox`, which creates the pause container and calls CNI for the pod's network; then for each container it pulls the image, calls `CreateContainer` and `StartContainer`. Containers join the sandbox's network and IPC namespaces.

containerd 2.x uses configuration `version = 3`, with CRI settings split between `io.containerd.cri.v1.runtime` and `io.containerd.cri.v1.images`. containerd 1.x uses `version = 2` and `io.containerd.grpc.v1.cri`. `containerd config migrate` prints a converted file.

The kubelet and runc must manage cgroups the same way. On systemd hosts that means `SystemdCgroup = true` for the runc runtime, matching the kubelet's `cgroupDriver: systemd`. Recent Kubernetes and containerd versions can negotiate the driver over CRI, but setting both explicitly keeps mixed fleets predictable.

| Setting | containerd 2.x table | Purpose |
|---|---|---|
| SystemdCgroup | cri.v1.runtime ... runtimes.runc.options | cgroup driver |
| sandbox | cri.v1.images pinned_images | pause image |
| bin_dirs, conf_dir | cri.v1.runtime cni | CNI plugins and config |
| config_path | cri.v1.images registry | mirrors |

> [!GOTCHA] The `config.toml` shipped by some distribution or Docker repository packages contains `disabled_plugins = ["cri"]`. kubeadm then finds a running containerd that does not speak CRI at all.
== diagram flow | Starting a pod over CRI
kubelet :: receives the pod assignment from the API server
RunPodSandbox :: containerd creates the pause container
CNI plugins :: give the sandbox its interface and IP
PullImage :: images are fetched into the k8s.io namespace
Create and Start :: app containers join the sandbox namespaces
== walkthrough
Generate a complete default configuration, set the values Kubernetes cares about, and confirm over CRI that the daemon is using them.
== example Generate the default configuration and find the key settings
```bash
$ sudo mkdir -p /etc/containerd
$ containerd config default | sudo tee /etc/containerd/config.toml >/dev/null
$ grep -nE "^version|SystemdCgroup|sandbox =" /etc/containerd/config.toml
1:version = 3
...:      sandbox = 'registry.k8s.io/pause:3.10'
...:            SystemdCgroup = false
```
== example The settings a kubeadm node needs
Only the parts you change are required; unspecified keys keep their defaults. This is for containerd 2.x.
```toml
version = 3

[plugins.'io.containerd.cri.v1.images'.pinned_images]
  sandbox = 'registry.k8s.io/pause:3.10'

[plugins.'io.containerd.cri.v1.runtime'.containerd.runtimes.runc]
  runtime_type = 'io.containerd.runc.v2'

[plugins.'io.containerd.cri.v1.runtime'.containerd.runtimes.runc.options]
  SystemdCgroup = true
```
== example Point crictl at containerd and verify the live config
`crictl` uses the same API as the kubelet, so what it reports is what the kubelet gets.
```bash
$ printf 'runtime-endpoint: unix:///run/containerd/containerd.sock\n' | sudo tee /etc/crictl.yaml
runtime-endpoint: unix:///run/containerd/containerd.sock
$ sudo systemctl restart containerd
$ sudo crictl info | grep -E '"SystemdCgroup"|"lastCNILoadStatus"'
            "SystemdCgroup": true
  "lastCNILoadStatus": "OK",
```
== fail validate service connection: CRI v1 runtime API is not implemented for endpoint
cause: The CRI plugin is disabled in `config.toml` (a `disabled_plugins` entry containing `cri`), or the runtime is too old to offer the v1 API.
fix: Remove `cri` from `disabled_plugins` or regenerate the file with `containerd config default`, then restart containerd.
check: grep -n disabled_plugins /etc/containerd/config.toml
```output
8:disabled_plugins = ["cri"]
```
== fail Node NotReady with "container runtime network not ready: NetworkReady=false ... cni plugin not initialized"
cause: No valid CNI configuration exists in `/etc/cni/net.d`, usually because the cluster network add-on was never installed or its pod cannot start on this node.
fix: Install or repair the network add-on. Do not hand-write a CNI file next to the one the add-on manages.
check: ls /etc/cni/net.d/
```output
```
== fail Failed to create pod sandbox: failed to pull image "registry.k8s.io/pause:3.10"
cause: The node cannot reach the registry that serves the sandbox image, often on disconnected networks where application images are mirrored but pause was forgotten.
fix: Mirror the pause image and set `sandbox` to the mirrored name, or configure a registry mirror for `registry.k8s.io`.
check: sudo crictl pull registry.k8s.io/pause:3.10
```output
... failed to pull and unpack image "registry.k8s.io/pause:3.10": failed to resolve reference ... dial tcp: lookup registry.k8s.io: no such host
```
== practice
On a disposable single-node kubeadm cluster, deliberately set `SystemdCgroup = false` while the kubelet uses the systemd driver, restart containerd, and create a pod. Record what appears in `kubectl describe pod` and `journalctl -u kubelet`. Restore the value, restart, and confirm with `crictl info` and a pod reaching `Running`. Keep a copy of the working `config.toml` before you begin.
== real
Node images are built with the whole `config.toml` templated, not edited in place, and the same pipeline pins the pause image to the one `kubeadm config images list` reports for the target Kubernetes version. Upgrading from containerd 1.x to 2.x is the point where hand-maintained files break: run `containerd config migrate`, review the result, and roll one node pool first. Removed features in 2.x, such as schema 1 images, are best found before the upgrade by checking the deprecation warnings the 1.x daemon reports.
== takeaways
- The kubelet speaks CRI to containerd's built-in plugin; pods are a sandbox plus containers that join it.
- containerd 2.x and 1.x use different config versions and plugin table names.
- The runc cgroup driver and the kubelet cgroup driver must agree.
- A missing CNI config shows up as a NotReady node, not as a containerd crash.

> [!TIP] After any change, read the effective configuration with `containerd config dump`. A setting written under the wrong table name is easy to miss in the file and obvious in the dump.
== quiz
? A kubeadm init reports that the CRI v1 runtime API is not implemented, yet containerd is active. What is most likely?
+ The packaged config.toml lists cri under disabled_plugins
- The kubelet is connecting to containerd through the removed Docker shim socket
- The sandbox image has not been pulled into the default namespace yet
- runc is missing, so containerd cannot register any of its gRPC services
= A disabled CRI plugin leaves the daemon running but without the CRI services.
? What does RunPodSandbox do before any application container starts?
+ Creates the pause container and has CNI set up the pod network
- Pulls every image in the pod spec and unpacks them in parallel
- Creates a separate kernel network namespace for each container in the pod
- Writes the pod manifest into meta.db so the kubelet can be restarted
= The sandbox holds the shared namespaces that later containers join.
? You put SystemdCgroup = true in the file for containerd 2.x but crictl info still shows false. What should you check?
+ That the key sits under the cri.v1.runtime runc options table and containerd was restarted
- That the kubelet was restarted first, since it pushes the value into containerd
- That the setting is repeated under cri.v1.images, which overrides runtime values
- That /etc/crictl.yaml enables systemd cgroups for the client connection
= A key under the old 1.x table name is not applied to the 2.x plugin.
? A node in an isolated network starts no pods although application images are mirrored. What was likely missed?
+ The sandbox (pause) image is still referenced from the public registry
- CRI requires internet access to validate each image signature at start
- The kubelet downloads CNI plugins from GitHub on every pod creation
- containerd refuses mirrors for any pod that has more than one container
= Every pod needs the sandbox image before its own images.
? Which symptom points to CNI and not to the image pipeline?
+ Node condition says NetworkReady=false with cni plugin not initialized
- Pod events show ErrImagePull with an HTTP 401 response from the registry
- crictl pull returns a manifest not found error for the requested tag
- Container exits with code 137 shortly after its memory usage grows
= CNI readiness is part of node status and independent of image pulls.

@@ containerd-runtime-zero-hero-m04-image-pull-and-unpack
summary: Understand what a pull downloads and unpacks, verify digests in the content store, and diagnose slow or failed pulls.
minutes: 35
== overview
"Pulling an image" is two jobs. containerd first fetches content (an index, a manifest, a config and compressed layer blobs) and stores each item under its digest. Then it unpacks the layers, in order, into snapshots that can be mounted as a root filesystem.

Separating the two explains behaviour that otherwise looks strange. A pull can finish downloading and still take minutes, because decompression is single-threaded per gzip layer and writes many small files. An image can be present but not unpacked for the snapshotter you use. A wrong architecture can be pulled without complaint and fail only when it runs.

You rarely need to work at this level when pulls are healthy. It matters when a node's disk fills, a rollout stalls on image download, a registry returns unexpected errors, or you have to prove which exact bytes a node is running. For that last need, tags are not enough; digests are.
== how
A reference such as `repo:tag` is resolved by asking the registry for the manifest. The answer may be an image index listing one manifest per platform; containerd selects the matching one. The manifest names a config blob and layer blobs by `sha256` digest and size. containerd fetches the blobs it does not already have, verifies each digest, and commits them to `content/blobs/sha256` under its root.

Unpacking applies each layer on top of the previous snapshot. The resulting snapshot is identified by a chain ID computed from the uncompressed layer digests, so two images that share base layers share snapshots.

The image record itself is only a name pointing at the top digest. Garbage collection keeps everything reachable from that record and removes the rest after the record is deleted.

| Item | Addressed by | Stored in |
|---|---|---|
| index, manifest, config | digest of the JSON | content store |
| layer blob | digest of compressed bytes | content store |
| unpacked layer | chain ID | snapshotter |
| image name | reference string | meta.db |

> [!GOTCHA] The CRI option `discard_unpacked_layers` (or the config your distribution ships) may delete layer blobs after unpacking. Pods still run, but `ctr images export` or a push from that node fails because the compressed content is gone.
== diagram flow | What happens during a pull
Resolve :: tag is turned into a digest by asking the registry
Select platform :: the manifest for this OS and architecture is chosen
Fetch blobs :: missing config and layers are downloaded and verified
Unpack :: each layer becomes a snapshot on top of its parent
Name it :: an image record points at the top-level digest
== walkthrough
Pull an image and watch both phases, then walk from the image record down to the blobs by hand, and see how a digest reference differs from a tag.
== example Pull and inspect the resulting record
```bash
$ sudo ctr images pull docker.io/library/alpine:3.20
docker.io/library/alpine:3.20: resolved
index-sha256:aaaa1111...:    done
manifest-sha256:bbbb2222...: done
layer-sha256:cccc3333...:    done
config-sha256:dddd4444...:   done
...
unpacking linux/amd64 sha256:aaaa1111...
done
$ sudo ctr images ls | awk 'NR<3{print $1, $3}'
REF DIGEST
docker.io/library/alpine:3.20 sha256:aaaa1111...
```
== example Follow the digests through the content store
`ctr content get` prints any blob. Each JSON document names the next digests.
```bash
$ sudo ctr content get sha256:aaaa1111... | head -12
{
  "manifests": [
    {
      "digest": "sha256:bbbb2222...",
      "platform": { "architecture": "amd64", "os": "linux" },
      ...
$ sudo ctr content get sha256:bbbb2222... | grep -c '"digest"'
2
```
== example Pull for another platform and by digest
`ctr` takes `--platform`; a digest reference can never silently change what you get.
```bash
$ sudo ctr images pull --platform linux/arm64 docker.io/library/alpine:3.20
...
unpacking linux/arm64 sha256:aaaa1111...
done
$ sudo ctr images pull docker.io/library/alpine@sha256:aaaa1111...
...
done
```
== fail exec /app: exec format error
cause: The image or binary was built for a different CPU architecture than the node, for example an amd64-only image on an arm64 node.
fix: Publish a multi-platform image, or pull and schedule for the right platform. Check the architecture inside the config blob.
check: sudo crictl inspecti registry.example.com/app:1.4.0 | grep architecture
```output
      "architecture": "amd64",
```
== fail failed to resolve reference "registry.example.com/app:1.4.1": registry.example.com/app:1.4.1: not found
cause: The registry has no manifest under that tag: a typo, a push that never happened, or a tag removed by a retention rule.
fix: List the repository's tags in the registry and correct the reference, or push the missing build. Retrying will not help.
check: sudo crictl pull registry.example.com/app:1.4.1
== fail failed to extract layer ... no space left on device
cause: The filesystem holding `/var/lib/containerd` is full, either in bytes or inodes, during unpacking.
fix: Remove unused images with `crictl rmi --prune`, then grow the volume or move `root` to a larger disk. Check inodes as well as bytes.
check: df -h /var/lib/containerd; df -i /var/lib/containerd
```output
Filesystem      Size  Used Avail Use% Mounted on
/dev/vda1        40G   40G   20K 100% /
Filesystem       Inodes  IUsed   IFree IUse% Mounted on
/dev/vda1       2621440 410233 2211207   16% /
```
== practice
Pull `docker.io/library/python:3.12-slim` in a scratch namespace. Starting from the digest in `ctr images ls`, use `ctr content get` to write down the platform manifest digest, the config digest and every layer digest with its size. Add the sizes and compare them with the size `ctr images ls` reports. Then remove the image and use `ctr content ls` to see which blobs remain until garbage collection has run.
== real
Production clusters deploy by digest or by immutable tags so that a restarted pod cannot pick up different content. Slow pulls are attacked in order of effect: smaller images, shared base layers across services, a registry mirror inside the network, pre-pulling on new nodes, and only then lazy-loading snapshotters. Disk pressure on nodes is handled by the kubelet's image garbage collection thresholds, which is preferable to cron jobs that delete images underneath it.
== takeaways
- A pull is fetch then unpack, and either half can be the slow or failing one.
- Content is addressed by digest; an image name is just a pointer to the top digest.
- Shared layers are stored once and unpacked once.
- "not found", 401 and "no space left" have different owners; read the last part of the error.

> [!TIP] To compare two nodes running "the same" tag, compare the `repoDigests` from `crictl inspecti`, not the tag.
== quiz
? A pull shows every layer "done" quickly but the pod stays in ContainerCreating for minutes. What is the likely cost?
+ Decompressing and writing the layers into snapshots on a slow disk
- Waiting for the registry to sign an acknowledgement that the pull completed
- Downloading the same layers a second time into the default namespace
- Recomputing the tag of the image before the kubelet is allowed to use it
= Unpacking is a separate, disk and CPU bound phase after download.
? Why can two images that share a base consume less disk than their reported sizes add up to?
+ Identical blobs and unpacked snapshots are stored once and referenced by both
- containerd merges the two images into one combined manifest at pull time
- The second image stores only compressed data and reads the first on demand
- Reported sizes include the registry's metadata that is never written locally
= Content and snapshots are keyed by digests, so shared layers are reused.
? A node runs exec format error for a freshly pulled image. Which check settles it?
+ Compare the architecture in the image config with the node's architecture
- Recompute the sha256 of each layer blob to find a truncated download
- Look for a missing CNI configuration that prevents the entrypoint starting
- Verify that the cgroup driver matches between the kubelet and runc
= The kernel refuses binaries built for another architecture.
? ctr images export fails on a node although pods run from the image. What explains it?
+ The compressed layer blobs were discarded after unpacking
- Export requires every container using the image to be stopped first
- Images pulled through CRI are stored encrypted and cannot be read back
- Running containers hold an exclusive lock on the content store files
= With discard_unpacked_layers, snapshots remain but the blobs do not.
? What guarantees that a redeploy next month runs the same bytes as today?
+ Referencing the image by digest
- Setting imagePullPolicy to Always
- Using a tag that includes the date
- Keeping the image cached on one node
= Only a digest is derived from content; tags can be moved.

@@ containerd-runtime-zero-hero-m05-snapshots-and-overlays
summary: See how snapshotters turn layers into mounts, read the overlayfs options of a live container, and find what is eating disk.
minutes: 35
== overview
A snapshotter is the containerd component that turns a stack of image layers into a mountable root filesystem, plus a private writable layer for each container. The default on Linux, `overlayfs`, uses the kernel's overlay filesystem so that a hundred containers from one image share the same read-only files.

This is why containers start quickly and why writing inside them behaves oddly: the first write to a large image file copies the whole file up, deletions are recorded as markers, and everything written disappears with the container.

Understand snapshots when a node's disk grows and `du` on volumes does not explain it, when an application writes heavily into its own filesystem, or when you must recover a file from a stopped container. Do not use the writable layer as storage: databases and logs belong on volumes. And avoid editing anything under the snapshot directories by hand; the kernel does not define what happens when a mounted layer changes underneath it.
== how
A snapshot has a key, an optional parent and a kind. `Prepare` creates an active (writable) snapshot on top of a committed parent; `Commit` freezes it. Unpacking an image is a chain of prepare, apply, commit. Starting a container prepares one more active snapshot on top and never commits it.

For overlayfs, containerd returns a mount specification with `lowerdir` (the parents, nearest first), `upperdir` (this container's writes) and `workdir` (kernel scratch space on the same filesystem as upperdir). Each snapshot has a numbered directory under `root/io.containerd.snapshotter.v1.overlayfs/snapshots/`, with `fs` holding the files.

A deleted lower file appears in the upper directory as a whiteout, a character device with number 0/0.

| Snapshotter | Mechanism | Typical use |
|---|---|---|
| overlayfs | union of directories | default on ext4 and xfs |
| native | full copy per layer | fallback, slow and large |
| btrfs, zfs, devmapper | filesystem or block snapshots | matching backing storage |
| stargz and other remote | fetch on demand | faster cold start |

> [!GOTCHA] overlayfs on xfs requires the filesystem to be formatted with `ftype=1`. On `ftype=0` the snapshotter does not load, which can appear after adding a data disk that someone formatted with old options.
== diagram layers | A container's filesystem
Merged view :: what the process sees at /
Upper directory :: this container's writes and whiteouts
Image layer 2 :: application files, read-only and shared
Image layer 1 :: base distribution, read-only and shared
Backing filesystem :: ext4 or xfs under /var/lib/containerd
== walkthrough
Look at the snapshot tree, print the real mount for one container, then write and delete files and find the result in the upper directory.
== example Show parents and active snapshots
```bash
$ sudo ctr run -d docker.io/library/nginx:1.27-alpine snapdemo
$ sudo ctr snapshots ls | grep -E 'KEY|snapdemo'
KEY        PARENT                     KIND
snapdemo   sha256:7f3a9c21...         Active
$ sudo ctr snapshots usage snapdemo
KEY        SIZE      INODES
snapdemo   32.0 KiB  8
```
== example Read the overlay mount of a running task
```bash
$ PID=$(sudo ctr tasks ls | awk '$1=="snapdemo"{print $2}')
$ sudo grep ' / / ' /proc/$PID/mountinfo | tr ',' '\n' | head -5
... / / rw,relatime - overlay overlay rw
lowerdir=/var/lib/containerd/io.containerd.snapshotter.v1.overlayfs/snapshots/12/fs:...
upperdir=/var/lib/containerd/io.containerd.snapshotter.v1.overlayfs/snapshots/15/fs
workdir=/var/lib/containerd/io.containerd.snapshotter.v1.overlayfs/snapshots/15/work
...
```
== example Watch copy-up and whiteouts appear
```bash
$ sudo ctr tasks exec --exec-id w1 snapdemo sh -c 'echo test > /tmp/new; rm /etc/nginx/nginx.conf'
$ U=/var/lib/containerd/io.containerd.snapshotter.v1.overlayfs/snapshots/15/fs
$ sudo ls -l $U/etc/nginx/ $U/tmp/
.../etc/nginx/:
c--------- 2 root root 0, 0 ... nginx.conf

.../tmp/:
-rw-r--r-- 1 root root 5 ... new
```
== fail Node has DiskPressure but volumes are small
cause: A container writes into its own filesystem (temporary files, logs to a file, caches), so the data accumulates in an upper directory.
fix: Find the large active snapshot, map it to its pod, and move the writes to a volume or set an `ephemeral-storage` limit so the pod is evicted before the node suffers.
check: sudo crictl stats
```output
CONTAINER       NAME     CPU %    MEM        DISK       INODES
3f2a1c9b8d7e6   report   0.30     84.1MB     18.2GB     1204
```
== fail snapshot sha256:... does not exist: not found
cause: The metadata database and the snapshot directories disagree, often after files under the containerd root were deleted manually or a disk was restored partially.
fix: Remove the affected image and pull it again. If many are affected, drain the node, stop kubelet and containerd, and rebuild the containerd root from empty.
check: sudo journalctl -u containerd | grep -m1 'does not exist'
== fail overlayfs snapshotter shows skip or error after moving the data directory
cause: The new location is on a filesystem overlayfs cannot use as an upper layer, such as xfs with ftype=0 or an NFS mount.
fix: Put the containerd root on a local ext4 filesystem or xfs with ftype=1.
check: xfs_info /data | grep ftype
```output
naming   =version 2              bsize=4096   ascii-ci=0, ftype=0
```
== practice
Run a container and create a 200 MB file inside it with `dd`. Confirm the growth with `ctr snapshots usage`, find the file in the upper directory on the host, then delete the container and its snapshot and verify with `df` that the space returns. Next, modify one byte of a large file that came from the image and note how large the copy in the upper directory is.
== real
Most capacity incidents here come from a single chatty container. Teams give `/var/lib/containerd` its own volume so that image and writable-layer growth cannot fill the operating system disk, set ephemeral-storage requests and limits, and mark root filesystems read-only for services that have no reason to write. Changing snapshotter on an existing node means images must be pulled again, so it is done by replacing nodes, not by editing a live one.
== takeaways
- Read-only layers are shared snapshots; each container adds one active snapshot.
- overlayfs copies a whole file up on first write and records deletions as whiteouts.
- Writable-layer data is deleted with the container.
- Disk use under the containerd root is images plus upper directories.

> [!TIP] `sudo ctr -n k8s.io snapshots usage` sorted by size finds the guilty container faster than walking numbered directories with `du`.
== quiz
? A container appends one line to a 2 GB file that came from its image. What happens on disk?
+ The whole file is copied into the upper directory, then modified there
- Only the changed block is stored in the upper directory as a delta
- The line is written into the lower layer shared with other containers
- The write fails because files from image layers are always read-only
= overlayfs performs file-level copy-up before the first modification.
? What is a character device 0/0 in an upper directory?
+ A whiteout that hides a file present in a lower layer
- A socket opened by the shim to collect the container's standard output
- A placeholder that reserves space for a file still being copied up
- A device node the image needs to access the host's block storage
= Deletion cannot alter the lower layer, so it is recorded as a marker.
? Ten pods run the same 800 MB image on one node. Roughly how much image data is unpacked?
+ One copy of the layers, plus each pod's own writes
- Ten copies, one for every pod's private root filesystem
- One copy per namespace on the node, multiplied by the pod count
- Two copies, one compressed and one that each pod modifies directly
= Committed snapshots are shared; only active snapshots are private.
? Why is deleting a snapshot directory by hand to free space a bad idea?
+ Metadata still references it, so later mounts and pulls fail with not found
- The kernel immediately panics when any file under a lower directory is removed
- containerd silently downloads the layer again from the registry, using more space
- The directory is a hard link to the registry cache and removes images remotely
= Remove images and containers through the API so metadata stays consistent.
? overlayfs fails to load after moving the containerd root to a new xfs disk. What should you inspect?
+ Whether the filesystem was formatted with ftype=1
- Whether the disk has a larger block size than the old one
- Whether SELinux is permissive on the containerd socket
- Whether the new directory is listed in the kubelet config
= overlayfs needs directory entry types, which xfs provides only with ftype=1.

@@ containerd-runtime-zero-hero-m06-crictl-debugging-pods
summary: Debug failing pods from the node with crictl when the API server view is missing, stale or not enough.
minutes: 35
== overview
`crictl` is a command line client for any CRI runtime, maintained with Kubernetes. It shows pod sandboxes, containers, images and logs exactly as the kubelet sees them, directly on the node.

It is the tool for the moments when `kubectl` cannot help: the API server is down, a control plane component itself will not start, the node has lost contact, or a pod is stuck before any container exists and events have expired. On a kubeadm control plane, `crictl logs` is often the only way to read why the API server container keeps exiting.

It is not a replacement for `kubectl`. It acts on one node, bypasses API permissions (it needs root on the host) and has no notion of Deployments. Containers or sandboxes you create with it by hand are removed by the kubelet, so treat it as a diagnostic tool that reads, execs and occasionally cleans up.
== how
`crictl` sends CRI calls to the endpoint in `/etc/crictl.yaml` or in `--runtime-endpoint`. Everything it returns belongs to the `k8s.io` namespace.

There are two object levels. A sandbox (`crictl pods`) represents the pod: its network namespace, IP and cgroup parent. Containers (`crictl ps`) live inside a sandbox. By default `ps` shows only running containers, so a crash-looping one needs `-a`.

Logs are not held by containerd in memory. The CRI plugin writes each container's stdout and stderr to a file under `/var/log/pods/`, one line per entry with a timestamp and stream name, and the kubelet rotates these files. `crictl logs` reads that file, so logs of an exited container stay available until the kubelet removes the container.

| Question | Command |
|---|---|
| Which pods exist here? | crictl pods |
| Which containers ran, including exited? | crictl ps -a |
| Why did it stop? | crictl inspect ID |
| What did it print? | crictl logs ID |
| Which images and how large is the store? | crictl images, crictl imagefsinfo |

> [!GOTCHA] `crictl rm` and `crictl stopp` do not fix a pod. The kubelet rebuilds it from the same spec, and removing an exited container also discards the logs of the crash you were investigating.
== diagram flow | Node-side triage order
crictl pods :: is there a sandbox and is it Ready
crictl ps -a :: did a container exist, and how often did it restart
crictl logs :: what the last attempt printed
crictl inspect :: exit code, reason, mounts and command
journalctl :: kubelet and containerd messages when nothing was created
== walkthrough
The scenario is a control plane node where `kubectl` returns connection refused. Work from the pod level down to the exit reason.
== example Find the failing container
```bash
$ sudo crictl pods --name kube-apiserver
POD ID          CREATED         STATE    NAME                  NAMESPACE     ATTEMPT
1a2b3c4d5e6f7   2 hours ago     Ready    kube-apiserver-cp1    kube-system   0
$ sudo crictl ps -a --name kube-apiserver
CONTAINER       IMAGE           CREATED          STATE    NAME             ATTEMPT   POD ID
9f8e7d6c5b4a3   c2e17b8d0f4a1   40 seconds ago   Exited   kube-apiserver   14        1a2b3c4d5e6f7
```
== example Read its output and exit reason
`inspect` accepts Go templates, which saves reading the full JSON.
```bash
$ sudo crictl logs --tail=3 9f8e7d6c5b4a3
...
E... "command failed" err="open /etc/kubernetes/pki/apiserver.crt: no such file or directory"
$ sudo crictl inspect -o go-template --template '{{.status.exitCode}} {{.status.reason}}' 9f8e7d6c5b4a3
1 Error
```
== example Check the sandbox network and exec into a running container
```bash
$ sudo crictl inspectp -o go-template --template '{{.status.network.ip}}' 1a2b3c4d5e6f7
192.168.56.10
$ sudo crictl ps --name etcd -q
4c3b2a1f0e9d8
$ sudo crictl exec 4c3b2a1f0e9d8 etcd --version
etcd Version: 3.5.21
...
```
== fail crictl prints a warning about default endpoints or fails to connect to the runtime
cause: No endpoint is configured, so crictl guesses or tries a socket that belongs to another runtime.
fix: Set `runtime-endpoint: unix:///run/containerd/containerd.sock` in `/etc/crictl.yaml`, or run `crictl config runtime-endpoint` with that value.
check: cat /etc/crictl.yaml
```output
cat: /etc/crictl.yaml: No such file or directory
```
== fail Pod stuck in ContainerCreating and crictl ps -a shows nothing for it
cause: The failure happens before containers: sandbox creation or CNI setup failed, or an image or volume is not ready.
fix: Look at `crictl pods` for a NotReady sandbox, then read the kubelet and containerd journals for `RunPodSandbox` errors and fix the CNI or image problem named there.
check: sudo journalctl -u containerd --since -10min | grep -m1 RunPodSandbox
```output
... "RunPodSandbox ... failed, error" error="failed to setup network for sandbox ...: plugin type=\"calico\" failed (add): ... connection refused"
```
== fail Container exits with code 137 and reason OOMKilled
cause: The process exceeded its cgroup memory limit and the kernel killed it. 137 alone only says SIGKILL; the reason field distinguishes a memory kill.
fix: Raise the memory limit or reduce the application's memory use. If the reason is not OOMKilled, look for a failed liveness probe in the kubelet log.
check: sudo crictl inspect -o go-template --template '{{.status.exitCode}} {{.status.reason}}' 7d6c5b4a39f8e
```output
137 OOMKilled
```
== practice
On a disposable kubeadm node, edit the static API server manifest to reference a certificate file that does not exist. Without using `kubectl`, find the sandbox, the latest exited container, its log line and exit code, and count the attempts. Restore the manifest and verify with `crictl ps` that the container stays `Running` and with `kubectl get nodes` that the API answers again.
== real
On-call runbooks for control plane outages start with `crictl ps -a` for the static pods, because nothing that depends on the API works yet. For worker nodes, engineers usually use `kubectl debug node/NAME` to get a shell and then run `crictl` from the host filesystem, avoiding permanent SSH access. Access to the runtime socket is equivalent to root on the node and to reading every pod's mounted secrets, so it is granted and audited accordingly.
== takeaways
- `crictl pods` is the sandbox level, `crictl ps -a` the container level.
- Logs come from files under /var/log/pods and last as long as the kubelet keeps the container.
- No container at all means look at sandbox, CNI and image errors in the journals.
- Read the reason together with the exit code before blaming memory.

> [!TIP] `crictl ps -a --pod 1a2b3c4d5e6f7` lists every attempt in one pod, including init containers, which are a frequent hidden cause.
== quiz
? The API server is down and you need to know why. What is the most direct step on the control plane node?
+ crictl ps -a to find the exited API server container, then crictl logs
- kubectl describe pod for the API server using the node's kubeconfig
- crictl pull of the API server image to make the kubelet recreate it
- ctr tasks ls in the default namespace to find the control plane process
= kubectl needs the API; crictl reads the runtime directly.
? A pod has a Ready sandbox but crictl ps shows no container. Which is the best next command?
+ crictl ps -a for that pod, to include exited containers
- crictl rmp to remove the sandbox so the kubelet can rebuild it
- crictl images to confirm the runtime still has its storage mounted
- crictl stats to see whether the container is using too much CPU
= Plain ps hides exited containers.
? Exit code 137 with reason Error rather than OOMKilled suggests what?
+ Something else sent SIGKILL, such as the kubelet after a failed probe
- The image was built for another architecture and could not be executed
- The process ran out of its ephemeral storage and closed its log file
- The entrypoint returned a custom status that Kubernetes renames to 137
= 137 is SIGKILL; only the reason says whether the OOM killer was responsible.
? Why should you avoid crictl rm on a crash-looping container during investigation?
+ Its logs and exit details are removed with it
- The kubelet will not be able to start the pod again on this node
- containerd deletes the image as well when the last container is removed
- It leaves the pod IP allocated permanently in the CNI database
= The exited container is the evidence.
? Where does crictl logs get its data?
+ The CRI log files the runtime writes under /var/log/pods
- The systemd journal of the containerd service
- A ring buffer kept in memory by each shim process
- The API server's stored copy of the container output
= The runtime writes files per container and the kubelet rotates them.

@@ containerd-runtime-zero-hero-m07-registry-configuration
summary: Configure mirrors, private CAs and credentials with hosts.toml and prove which endpoint a pull really used.
minutes: 35
== overview
By default containerd goes to whatever registry is written in the image name. Registry configuration lets you change where the bytes come from without changing the name: use a mirror inside your network, trust a private certificate authority, or serve images on a disconnected site.

The problem it solves is real in every larger estate: public registry rate limits, slow cross-region pulls, outages of a third party that stop your scale-ups, and security rules that forbid nodes from reaching the internet.

Keeping the name unchanged matters. Manifests, charts and admission policies stay the same in every environment while only node configuration differs.

Do not use `skip_verify` as a fix for certificate errors outside a throwaway lab, since it lets anyone on the path serve you images. And if only one application uses a private registry, an image pull secret is simpler than node-level credentials shared by every pod.
== how
Set `config_path` to a directory, commonly `/etc/containerd/certs.d`. In containerd 2.x the table is `plugins.'io.containerd.cri.v1.images'.registry`; in 1.x it is `plugins."io.containerd.grpc.v1.cri".registry`. Inside it, one folder per registry host name (`docker.io`, `registry.example.com:5000`) holds a `hosts.toml`. A `_default` folder applies when no name matches.

Each `[host."URL"]` entry is tried in the order written, with `capabilities` saying what it may be used for: `pull`, `resolve` (turning a tag into a digest) and `push`. If all listed hosts fail, containerd falls back to `server`. Changes under the directory are picked up without restarting; changing `config_path` itself needs a restart.

| Key | Meaning |
|---|---|
| server | upstream used after all hosts fail |
| capabilities | pull, resolve, push allowed on this host |
| ca | CA file for the host's certificate |
| override_path | URL path is the API root; do not add /v2 |
| skip_verify | disable TLS verification (lab only) |

> [!GOTCHA] Fallback is silent. A broken mirror still produces successful pulls from the upstream, so you can run for months believing the mirror is in use. Verify from the mirror's access log or block the upstream in a test.
== diagram flow | Resolving an image with a mirror
Image name :: docker.io/library/nginx:1.27-alpine stays unchanged
Look up folder :: certs.d/docker.io/hosts.toml is read
Mirror host :: tried first for resolve and pull
Upstream server :: used only if the mirror fails
Content store :: verified by digest wherever it came from
== walkthrough
Point Docker Hub pulls at an internal mirror signed by a private CA, then test with `ctr`, which needs the directory passed explicitly.
== example Enable the host directory and define a mirror
Set `config_path` in `config.toml` (shown here as a comment), then create `/etc/containerd/certs.d/docker.io/hosts.toml`.
```toml
# /etc/containerd/certs.d/docker.io/hosts.toml
# (config.toml sets: registry.config_path = '/etc/containerd/certs.d')
server = "https://registry-1.docker.io"

[host."https://mirror.example.com"]
  capabilities = ["pull", "resolve"]
  ca = "/etc/containerd/certs.d/docker.io/ca.crt"
```
== example Restart once and check the effective path
```bash
$ sudo systemctl restart containerd
$ sudo containerd config dump | grep -n 'config_path'
...:      config_path = '/etc/containerd/certs.d'
```
== example Pull through the mirror with ctr and watch the requests
`--debug` prints the hosts contacted.
```bash
$ sudo ctr --debug images pull --hosts-dir /etc/containerd/certs.d docker.io/library/alpine:3.20 2>&1 | grep -m2 'host='
DEBU[0000] resolving    host=mirror.example.com
DEBU[0000] do request   host=mirror.example.com request.method=HEAD url="https://mirror.example.com/v2/library/alpine/manifests/3.20?ns=docker.io"
```
== fail x509: certificate signed by unknown authority
cause: The registry or mirror presents a certificate from a private CA that the node does not trust, or an intercepting proxy re-signs the connection.
fix: Put the CA file next to `hosts.toml` and reference it with `ca`, or add it to the system trust store and restart containerd. Do not disable verification.
check: openssl s_client -connect mirror.example.com:443 -servername mirror.example.com </dev/null 2>/dev/null | openssl x509 -noout -issuer
```output
issuer=CN = Example Internal CA
```
== fail pull access denied, repository does not exist or may require authorization
cause: No credentials, wrong credentials, or a repository path that the account cannot see. Registries often answer the same way for missing and forbidden.
fix: For Kubernetes, create a `docker-registry` secret and reference it in `imagePullSecrets` of the pod or service account. With `ctr`, pass `--user`.
check: kubectl get pod web -o jsonpath='{.spec.imagePullSecrets}'
```output
```
== fail Mirror is configured but pulls still go to the public registry
cause: The folder name does not equal the registry host in the image name, `config_path` points elsewhere, or the mirror failed and containerd fell back.
fix: Name the folder exactly after the host (`docker.io`, not `registry-1.docker.io`), confirm `config_path`, and test the mirror URL directly.
check: ls /etc/containerd/certs.d/
```output
registry-1.docker.io
```
== practice
Run a local registry on a lab host with TLS from your own CA, push an image to it, and configure it as the mirror for `registry.example.internal`, a name that does not resolve. Pull that name with `ctr --hosts-dir` and with `crictl pull`. Success is both pulls working while the upstream name stays unresolvable, and the registry's log showing the requests.
== real
Enterprises usually run a pull-through cache or a full mirror per region and distribute `hosts.toml` with configuration management. Node credentials, if used, are supplied through the kubelet's image credential provider plugins for cloud registries so that no long-lived password sits on disk. What goes wrong at scale is the mirror itself becoming a single point of failure: give it capacity for a whole-cluster scale-up and decide consciously whether fallback to the public source is allowed.
== takeaways
- The image name picks the folder under `config_path`; `hosts.toml` picks the endpoints.
- Hosts are tried in order and `server` is the silent fallback.
- File changes under the hosts directory apply without a restart.
- `ctr` uses these files only when given `--hosts-dir`.

> [!TIP] To guarantee no traffic reaches the public registry, set `server` to the mirror itself, so there is nowhere else to fall back to.
== quiz
? Pulls succeed but the mirror's access log is empty. What is the most likely explanation?
+ containerd did not match or could not use the mirror and fell back to the upstream
- Mirrors are contacted only for pushes unless a restart follows every pull
- Images pulled by digest always bypass any host listed in hosts.toml
- The mirror's requests are logged only after the image has been unpacked
= Fallback to server is silent, so success does not prove the mirror was used.
? Which folder configures pulls of docker.io/library/nginx?
+ certs.d/docker.io/
- certs.d/library/
- certs.d/nginx/
- certs.d/registry.docker.com/
= The folder is named after the registry host in the image reference.
? What does the resolve capability allow a host to do?
+ Turn a tag into a digest
- Look up the registry's IP address
- Upload new layers to the registry
- Retry a failed blob download
= Resolution by tag is separated from pulling by digest, so you can trust them differently.
? You edit a hosts.toml on a live node. What is needed for it to take effect?
+ Nothing further; it is read for new pulls
- A restart of containerd followed by a restart of the kubelet
- Running containerd config migrate to load the new file
- Deleting the cached images from the k8s.io namespace
= Changes under config_path do not require a daemon restart.
? A team wants private images for one application only. What is the better choice?
+ An image pull secret referenced by that application's service account
- A node-wide credential that every workload on the node can use
- Setting skip_verify on the registry so no authentication is requested
- Importing the images by hand with ctr on every node before each rollout
= Scoped secrets limit who can pull and need no node changes.

@@ containerd-runtime-zero-hero-m08-security-and-seccomp
summary: Apply and verify seccomp and related restrictions on containerd workloads, and find which control blocked a call.
minutes: 35
== overview
A container shares the host kernel, so its boundary is the set of restrictions placed on the process: capabilities, seccomp, AppArmor or SELinux, namespaces and cgroups. containerd translates what Kubernetes or the client asks for into the OCI runtime spec, and runc applies it.

seccomp is a kernel filter on system calls. The runtime's default profile blocks calls that ordinary applications do not need but that have appeared in kernel exploits. The important surprise is that Kubernetes does not apply it unless asked: without a `seccompProfile` in the pod and without the kubelet's `seccompDefault`, a pod runs `Unconfined`.

These controls reduce what a compromised process can do. They do not make hostile multi-tenant code safe on a shared kernel; for that, use separate nodes or a sandboxed runtime such as gVisor or Kata Containers. Never "solve" a permission error with `privileged: true`, which removes nearly all of the above at once.
== how
At container creation the CRI plugin builds the spec from the pod's security context. `RuntimeDefault` produces containerd's built-in seccomp filter; `Localhost` loads a JSON file from the kubelet's seccomp directory, `/var/lib/kubelet/seccomp/`, on that node; `Unconfined` sets none. The default filter varies with the container's capabilities: adding `CAP_SYS_ADMIN`, for example, also permits related calls.

A profile has a `defaultAction` and a list of rules. The usual actions are `SCMP_ACT_ALLOW`, `SCMP_ACT_ERRNO` (the call fails with an error) and `SCMP_ACT_LOG` (allowed but recorded in the kernel log), which is how you discover what an application calls before enforcing.

The filter is installed by runc just before the program starts, is inherited by all children and cannot be removed.

| Control | Limits | Error usually seen |
|---|---|---|
| capabilities | privileged operations | Operation not permitted |
| seccomp | system calls and arguments | Operation not permitted |
| AppArmor / SELinux | files and actions by policy | Permission denied, audit record |
| user namespaces | what root in the container is on the host | ownership or mount errors |

> [!GOTCHA] A `privileged` container ignores the seccomp profile you set. Checking the manifest for `RuntimeDefault` is not enough; check the privileged flag too.
== diagram layers | What stands between a process and the kernel
seccomp filter :: which system calls may be made at all
Capabilities :: which privileged operations root may perform
MAC policy :: AppArmor or SELinux rules on objects
Namespaces :: what the process can see
cgroups :: how much CPU, memory and how many processes
== walkthrough
Inspect a process to see whether a filter is active, enforce the default profile on a pod, then use a node-local profile that denies one call.
== example Ask the kernel whether seccomp is active
`Seccomp: 2` means filter mode, `0` means none.
```bash
$ sudo ctr run --rm docker.io/library/alpine:3.20 s1 grep -E 'Seccomp:|NoNewPrivs|CapEff' /proc/self/status
CapEff:	00000000a80425fb
NoNewPrivs:	1
Seccomp:	0
$ sudo ctr run --rm --seccomp docker.io/library/alpine:3.20 s2 grep 'Seccomp:' /proc/self/status
Seccomp:	2
```
== example Require the runtime default in a pod
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: hardened
spec:
  securityContext:
    runAsNonRoot: true
    runAsUser: 10001
    seccompProfile:
      type: RuntimeDefault
  containers:
    - name: app
      image: docker.io/library/alpine:3.20
      command: ["sleep", "3600"]
      securityContext:
        allowPrivilegeEscalation: false
        capabilities:
          drop: ["ALL"]
```
== example Deny one system call with a local profile
Save as `/var/lib/kubelet/seccomp/no-chmod.json` on the node and reference it with `type: Localhost` and `localhostProfile: no-chmod.json`.
```json
{
  "defaultAction": "SCMP_ACT_ALLOW",
  "syscalls": [
    { "names": ["chmod", "fchmod", "fchmodat", "fchmodat2"], "action": "SCMP_ACT_ERRNO" }
  ]
}
```
```output
$ kubectl exec nochmod -- chmod 700 /tmp
chmod: /tmp: Operation not permitted
```
== fail Failed to create containerd container: cannot load seccomp profile
cause: The `Localhost` profile file does not exist on the node where the pod landed, or the path is not relative to the kubelet seccomp directory.
fix: Distribute the file to every eligible node before using it, with a DaemonSet or node provisioning, and use a relative `localhostProfile`.
check: ls /var/lib/kubelet/seccomp/
```output
ls: cannot access '/var/lib/kubelet/seccomp/': No such file or directory
```
== fail Application gets "Operation not permitted" only under RuntimeDefault
cause: It makes a system call the default profile denies, for example `unshare` or `mount` by a tool that builds containers or sandboxes.
fix: Identify the call with a logging profile or `strace`, then write a Localhost profile that allows exactly that call. Do not switch to privileged.
check: kubectl exec builder -- strace -f -e trace=unshare unshare -U true
```output
unshare(CLONE_NEWUSER)                  = -1 EPERM (Operation not permitted)
...
```
== fail container has runAsNonRoot and image will run as root
cause: The image declares no user or user 0, and `runAsNonRoot` forbids that.
fix: Set `runAsUser` to a non-zero UID the application works with, or rebuild the image with a numeric `USER`.
check: sudo crictl inspecti docker.io/library/alpine:3.20 | grep '"User"'
```output
```
== practice
Deploy the hardened pod and confirm `Seccomp: 2` with `kubectl exec`. Then create a Localhost profile with `defaultAction` set to `SCMP_ACT_LOG`, run your application under it, and collect the syscall numbers from the kernel log. Success is a list of calls you can translate with `ausyscall` and a pod that runs without the log profile needing to deny anything.
== real
Teams turn on `seccompDefault` in the kubelet configuration or enforce it with Pod Security Admission's restricted level, so that safety does not depend on every author remembering a field. Rollout is namespace by namespace with warnings first. Custom profiles are expensive to keep current, because a library upgrade can introduce a new call, so most organisations use RuntimeDefault widely and reserve custom profiles for a few sensitive services.
== takeaways
- Without an explicit setting or seccompDefault, Kubernetes pods run without seccomp.
- Localhost profiles are files that must exist on every node that may run the pod.
- `Seccomp:` in /proc/PID/status shows what the kernel really applied.
- Privileged mode discards the protections you were configuring.

> [!TIP] Introduce a new profile with `SCMP_ACT_LOG` as the default action in a test environment, gather the calls, and only then change the default to deny.
== quiz
? A pod manifest has no securityContext and the kubelet has default settings. What seccomp mode applies?
+ Unconfined, no filter is installed
- RuntimeDefault, containerd's built-in filter
- The host systemd service filter of containerd
- A restrictive filter that denies all mounts
= Kubernetes requires a profile in the spec or kubelet seccompDefault.
? A Localhost profile works on one node and pods fail to create on another. Why?
+ The profile file is missing on the second node
- Profiles are bound to the first node that loads them
- The second node has more CPUs than the profile allows
- containerd caches profiles only for pods of one namespace
= The runtime reads the file from the local kubelet directory.
? How do you confirm that a filter is really applied to a running process?
+ Read the Seccomp line in /proc/PID/status
- Look for the profile name in the image manifest
- Check that the pod reached the Running phase
- List the loaded AppArmor profiles on the host
= Mode 2 means a BPF filter is active.
? A tool fails only when RuntimeDefault is enabled. What is the best fix?
+ Allow the specific call it needs in a reviewed Localhost profile
- Run the container privileged so no filtering applies to it
- Add every capability and keep the default profile in place
- Move the pod to the default namespace on a different node
= Grant the narrowest addition; privileged removes nearly all isolation.
? What does SCMP_ACT_LOG do when a call matches?
+ Permits the call and records it in the kernel audit log
- Blocks the call and writes the reason to the container log
- Kills the process and saves a core dump for analysis
- Delays the call until an administrator approves it
= Logging mode is used to discover behaviour before enforcing.

@@ containerd-runtime-zero-hero-m09-performance-tuning
summary: Measure where pod start-up time goes and tune pulls, unpacking, disk and garbage collection on evidence.
minutes: 35
== overview
containerd rarely uses much CPU or memory itself. What users feel is pod start latency and node stability, and those are dominated by image download, layer unpacking, disk I/O and the work of creating sandboxes.

Tuning therefore begins with measurement: split start-up into scheduling, pull and unpack, sandbox and network, and application readiness. Changing concurrency settings when the real delay is a slow CNI plugin or an application that needs forty seconds to warm up achieves nothing.

Do not tune a healthy fleet for its own sake. Each non-default setting is something to carry through upgrades, and aggressive parallelism can starve the workloads already running on a node. Tune when you have a target, such as "a new node runs its first pod within ninety seconds", and a number showing you miss it.
== how
A pull downloads several layers in parallel, three by default (`max_concurrent_downloads`). Where the setting lives in containerd 2.x depends on which path pulls: the transfer service reads `plugins.'io.containerd.transfer.v1.local'`, while the CRI image plugin's local pull reads `plugins.'io.containerd.cri.v1.images'`. Check `containerd config dump` and your version's documentation before editing. Unpacking applies layers in order, so one huge layer cannot be parallelised.

The kubelet has its own limit: `serializeImagePulls` and `maxParallelImagePulls` decide how many pods' images are pulled at once.

Garbage collection is scheduled by `plugins.'io.containerd.gc.v1.scheduler'`, balancing pause time against how soon deleted content is reclaimed. Metrics in Prometheus format are served when `[metrics] address` is set.

| Symptom | Likely bottleneck | Lever |
|---|---|---|
| long download | network, registry distance | mirror, smaller images |
| long unpack | disk, gzip of big layers | faster disk, split layers |
| many pods start slowly | serialized pulls, IOPS | kubelet pull parallelism |
| first pod on new node slow | cold cache | pre-pulled node image |

> [!GOTCHA] Raising download concurrency on a network-attached boot disk can make pulls slower: layers compete for the same IOPS, and etcd or application latency on that node suffers with them.
== diagram flow | Where start-up time goes
Schedule :: the pod is bound to a node
Download :: layers travel from registry or mirror
Unpack :: layers are decompressed and written
Sandbox :: pause container and CNI setup
Ready :: application initialises and passes probes
== walkthrough
Time a pull, expose containerd's metrics, and then change one setting and measure again with the same image and an empty cache.
== example Time a cold pull
Remove the image first so the number is comparable.
```bash
$ sudo ctr -n k8s.io images rm docker.io/library/python:3.12
docker.io/library/python:3.12
$ sudo sh -c 'time crictl pull docker.io/library/python:3.12'
Image is up to date for sha256:5e6f...

real	0m38.412s
...
$ kubectl get events --field-selector reason=Pulled -o custom-columns=MSG:.message | tail -1
Successfully pulled image "docker.io/library/python:3.12" in 39.02s (39.02s including waiting). Image size: 412345678 bytes.
```
== example Expose and read containerd metrics
Add to `config.toml`, restart, then scrape.
```toml
[metrics]
  address = "127.0.0.1:1338"
```
```output
$ curl -s http://127.0.0.1:1338/v1/metrics | grep -m3 'grpc_server_handled_total{.*PullImage'
grpc_server_handled_total{grpc_code="OK",grpc_method="PullImage",grpc_service="runtime.v1.ImageService",grpc_type="unary"} 12
...
```
== example Watch disk pressure while pulling
```bash
$ iostat -xz 5 2 | grep -E 'Device|vda'
Device  r/s   rkB/s  w/s     wkB/s     ...  %util
vda     2.00  64.00  1820.0  118400.0  ...  99.20
```
== fail Pods wait minutes in ContainerCreating behind one large image
cause: The kubelet serialises pulls by default, so a multi-gigabyte image blocks small ones queued after it.
fix: Set `serializeImagePulls: false` with a sensible `maxParallelImagePulls` in the kubelet configuration, and shrink or pre-pull the large image.
check: kubectl get events --field-selector reason=Pulled | tail -2
```output
... Successfully pulled image "registry.example.com/agent:2.1" in 2.1s (6m4.3s including waiting). ...
```
== fail A pull is cancelled with "context canceled" after a period with no progress
cause: The CRI plugin aborts a pull that receives no data for `image_pull_progress_timeout`, which happens with stalled proxies or a very slow registry.
fix: Fix the path to the registry first. If slow progress is legitimate, raise the timeout in the CRI images configuration.
check: sudo journalctl -u containerd --since -30min | grep -m1 'cancel pulling'
== fail Image filesystem stays nearly full although images were deleted
cause: Content and snapshots are reclaimed by garbage collection, and still-referenced layers, leases from interrupted pulls or existing containers keep data alive.
fix: Remove exited containers and unused images, then check again. Adjust the kubelet's image GC thresholds if nodes reach the limit between collections.
check: sudo crictl imagefsinfo
```output
{
  "status": {
    "imageFilesystems": [
      { "usedBytes": { "value": "36507222016" }, "inodesUsed": { "value": "402118" }, ...
```
== practice
Pick one image of at least 500 MB. Record three cold pull times with default settings, change only one thing (a local mirror, or download concurrency), and record three more. While pulling, capture `iostat`. Write one paragraph stating which resource was saturated. Success is a conclusion backed by numbers, including "the change did not help" if that is what you measured.
== real
The largest wins in real clusters come from image hygiene: multi-stage builds, one shared base across services, and splitting a single giant layer into several. Node images with common layers baked in cut scale-up time without any runtime change. Lazy-loading snapshotters help very large images but add a moving part whose failure shows up at runtime, when a file is first read, so teams adopt them only for workloads that justify it.
== takeaways
- Separate download, unpack, sandbox and application time before tuning.
- Kubelet pull parallelism and containerd layer concurrency are different limits.
- Disk IOPS is often the real ceiling on unpacking.
- "including waiting" in the Pulled event exposes queueing.

> [!TIP] Keep a benchmark script that removes one reference image and times its pull, and run it on every new node image. Regressions in disk or network show up before users report them.
== quiz
? A Pulled event reads "in 3s (5m including waiting)". What does it tell you?
+ The pull itself was fast; it queued behind other pulls
- The registry throttled the download to a crawl for five minutes
- Unpacking the layers took five minutes on a slow disk
- The container needed five minutes to pass its readiness probe
= The first number is the pull, the second includes time in the queue.
? Why can a single 4 GB layer limit pull speed even with high concurrency?
+ One layer is downloaded and unpacked as a unit that cannot be split
- containerd refuses parallel downloads for layers above one gigabyte
- The kubelet divides bandwidth equally among all idle connections
- Large layers must be verified twice before the next one can start
= Parallelism works across layers, not within a compressed layer.
? iostat shows the disk at 99 percent utilisation during pulls. What follows?
+ Faster storage or less data will help more than more parallel downloads
- The registry is the bottleneck and should be moved to another region
- The node needs more CPUs to run additional shim processes
- Garbage collection should be disabled so writes are not interrupted
= A saturated disk cannot absorb more concurrent writers.
? New nodes are slow only for their first pods. Which change targets that directly?
+ Baking the common images into the node image
- Raising the GC pause threshold of the scheduler
- Enabling the metrics endpoint on each node
- Lowering the image pull progress timeout
= The delay is a cold cache; pre-populating it removes the pull.
? What should you do before changing any containerd performance setting?
+ Measure which phase of start-up is slow
- Double every concurrency value to find the limit
- Move the containerd root to a memory filesystem
- Delete all images so the node starts from clean
= Without a measurement you cannot tell whether a change helped.

@@ containerd-runtime-zero-hero-m10-enterprise-container-hosts
summary: Run containerd across a fleet with pinned versions, templated configuration, safe node upgrades and drift checks.
minutes: 40
== overview
Operating containerd at scale is less about the daemon and more about keeping hundreds of hosts identical and replaceable. A fleet needs a known version of containerd, runc and CNI plugins, one rendered configuration per node role, a way to upgrade without interrupting services, and monitoring that notices a sick runtime before workloads do.

The preferred model is immutable: build a node image with everything pinned, roll it out by replacing nodes, and never edit a live one. In-place package upgrades with configuration management are the fallback where hardware is not disposable, such as bare metal with local data.

This level of process is unnecessary for a handful of lab machines, and it is mostly not yours to run on managed Kubernetes, where the provider releases node images. There your job is to follow their release notes, test the next image and roll pools on a schedule.
== how
Three layers of state exist on a node. Installed software (containerd, runc, CNI binaries) should come from one pinned source. Configuration (`config.toml`, which may `imports` additional files, `certs.d`, the systemd unit and any drop-ins for proxies) should be rendered from version control. Runtime data under `/var/lib/containerd` is disposable if images can be pulled again.

A node upgrade in Kubernetes is: cordon, drain respecting PodDisruptionBudgets, replace or upgrade, verify, uncordon. Roll a small canary pool first and watch it for longer than one deployment cycle.

containerd publishes long term support releases, so check the project's release page when choosing the line to standardise on. Before moving from 1.x to 2.x, the older daemon reports deprecated features in use through `ctr deprecations list` (available in recent 1.x releases).

| Concern | Control |
|---|---|
| version drift | pinned packages or node image |
| config drift | rendered files plus checksum check |
| proxy access | systemd drop-in with HTTPS_PROXY and NO_PROXY |
| runtime health | service, metrics and node Ready alerts |

> [!GOTCHA] A proxy set in your shell or in `/etc/profile` does not reach containerd. The daemon reads its own service environment, so pulls fail on proxied networks until a systemd drop-in sets it, with internal registries and cluster ranges in `NO_PROXY`.
== diagram flow | Rolling a runtime upgrade
Build image :: pinned containerd, runc and config
Canary pool :: a few nodes take real workloads
Verify :: node Ready, pulls work, error rate flat
Roll pools :: drain and replace in small batches
Retire old :: previous image kept until confidence is high
== walkthrough
Record what a node runs, set the proxy the right way, and drain a node safely before maintenance.
== example Collect a fleet inventory line per node
```bash
$ kubectl get nodes -o custom-columns=NAME:.metadata.name,RUNTIME:.status.nodeInfo.containerRuntimeVersion,KUBELET:.status.nodeInfo.kubeletVersion
NAME       RUNTIME              KUBELET
node-a1    containerd://2.1.4   v1.33.4
node-a2    containerd://2.1.4   v1.33.4
node-b1    containerd://1.7.27  v1.33.4
$ sha256sum /etc/containerd/config.toml
4be1c0d2...  /etc/containerd/config.toml
```
== example Give the daemon its proxy
Create `/etc/systemd/system/containerd.service.d/http-proxy.conf`.
```ini
[Service]
Environment="HTTPS_PROXY=http://proxy.example.com:3128"
Environment="NO_PROXY=localhost,127.0.0.1,10.0.0.0/8,.svc,.cluster.local,registry.example.com"
```
```output
$ sudo systemctl daemon-reload && sudo systemctl restart containerd
$ systemctl show containerd --property=Environment
Environment=HTTPS_PROXY=http://proxy.example.com:3128 NO_PROXY=localhost,127.0.0.1,10.0.0.0/8,.svc,.cluster.local,registry.example.com
```
== example Drain, check, and return a node
```bash
$ kubectl drain node-b1 --ignore-daemonsets --delete-emptydir-data
node/node-b1 cordoned
...
node/node-b1 drained
$ kubectl uncordon node-b1
node/node-b1 uncordoned
```
== fail Drain hangs repeating "Cannot evict pod as it would violate the pod's disruption budget"
cause: A PodDisruptionBudget allows no further disruption, for instance a single replica with minAvailable 1 or replicas already unhealthy.
fix: Restore the unhealthy replicas or scale up so the budget has room. Bypassing eviction with force deletion risks an outage.
check: kubectl get pdb -A
```output
NAMESPACE   NAME   MIN AVAILABLE   MAX UNAVAILABLE   ALLOWED DISRUPTIONS   AGE
shop        cart   1               N/A               0                     90d
```
== fail Node NotReady with "PLEG is not healthy"
cause: The kubelet cannot list containers from the runtime in time, because containerd or the disk is overloaded or hung.
fix: Check I/O latency and the containerd log, drain the node if possible, restart containerd, and replace the node if the disk is faulty.
check: time sudo crictl ps -q >/dev/null
```output
real	2m3.118s
...
```
== fail Pulls fail on new nodes with i/o timeout while curl from the shell works
cause: The shell has proxy variables but the containerd service does not.
fix: Add the systemd drop-in, include internal destinations in NO_PROXY, reload systemd and restart containerd.
check: systemctl show containerd --property=Environment
```output
Environment=
```
== practice
Write a script that prints, for one node, the containerd and runc versions, the checksum of `config.toml` and every file in `certs.d`, and the service environment. Run it on two lab nodes, change one setting on one of them, and run it again. Success is that a plain `diff` of the two outputs points at exactly the change you made.
== real
Mature teams treat node images like application releases: built by a pipeline, scanned, tagged, promoted through environments and rolled by surge upgrades. They alert on version skew so a forgotten pool does not stay on an end-of-life runtime. Failures at scale tend to be correlated (an expired registry CA, a full mirror, a config change pushed everywhere at once), so changes go out in waves with an automatic stop when nodes turn NotReady.
== takeaways
- Pin containerd, runc and CNI together and replace nodes rather than editing them.
- Proxy settings belong in the containerd unit, not in a shell profile.
- Drain respects disruption budgets; a blocked drain is information.
- Detect drift by comparing versions and configuration checksums.

> [!TIP] Before any fleet-wide runtime change, write down the rollback: which node image or package version, and how to apply it to a half-upgraded pool.
== quiz
? Pulls time out on a new node although curl https to the registry works in your shell. Most likely cause?
+ The containerd service lacks the proxy environment your shell has
- The kubelet must be restarted before any image can be downloaded
- The registry blocks clients that use the CRI instead of curl
- DNS inside the k8s.io namespace differs from the host's resolver
= Services do not inherit interactive shell variables.
? A drain waits forever on a disruption budget with zero allowed disruptions. What is the right move?
+ Make the application healthy or add replicas so a disruption is allowed
- Force delete all pods with a zero grace period to finish the drain
- Restart containerd on the node so the budget is recalculated
- Remove the node object and let the pods be rescheduled by timeout
= The budget is protecting availability; fix the shortage it reports.
? Why is replacing nodes preferred over upgrading containerd in place?
+ Every node starts from the same tested image and drift does not accumulate
- In-place upgrades always delete persistent volumes attached to the node
- containerd cannot be restarted while the kubelet service is installed
- Replaced nodes keep the old image cache and so start pods faster
= Immutability makes state known and rollback simple.
? Which check detects that one node pool was never upgraded?
+ Comparing containerRuntimeVersion across all nodes
- Counting the pods running in the kube-system namespace
- Reading the size of the containerd content store
- Testing that every node answers ping within a second
= Node status reports the runtime name and version.
? Before moving a fleet from containerd 1.x to 2.x, what is a sensible preparation?
+ Review deprecation warnings and migrate the config on a canary pool
- Delete all images so the new version does not need to read them
- Switch every node to the default namespace to simplify migration
- Disable the CRI plugin until the upgrade is complete on all nodes
= Removed features and config changes surface on a small pool first.
