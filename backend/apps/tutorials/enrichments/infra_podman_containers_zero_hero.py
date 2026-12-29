"""Podman: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "podman-containers-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-oci-images-and-registries": Entry(
        explain="""The Open Container Initiative publishes three specifications that make tools interchangeable: the **image spec** (index, manifest, config and layers addressed by SHA-256 digest), the **distribution spec** (the registry HTTP API) and the **runtime spec** (how to run an unpacked bundle). An image built by Docker, Buildah or Podman therefore runs under any of them.

Podman is daemonless. `podman pull` runs as your own process, using the `containers/image` library, and stores the result in **your** storage: `~/.local/share/containers/storage` for a normal user, `/var/lib/containers/storage` for root. These are separate, so an image pulled without sudo is not there for a root service.

Name resolution is configured in `/etc/containers/registries.conf` (and per user under `~/.config/containers/`). `unqualified-search-registries` decides where a short name such as `nginx` is looked for; short-name aliases and the enforcing mode prompt you, or fail without a terminal, so that nobody silently pulls an impostor from an unexpected registry. Production references should be fully qualified, ideally with a digest. The same file defines mirrors, blocked registries and insecure ones.

`skopeo` completes the picture: it inspects and copies images between registries without pulling them into local storage, which is how images are promoted and mirrored. Logins are stored in an `auth.json` file; use a robot account with the narrowest scope.""",
        diagram="""registry (distribution API)
   index -> manifest -> config + layers (sha256)
      |  podman pull (no daemon)          skopeo copy --> another registry
      v
~/.local/share/containers/storage (your user)   /var/lib/containers/storage (root)""",
        example="""**Scenario:** a systemd job fails in CI with a short-name error although it works when typed by hand.

Illustrative output (not captured from a live system):

```bash
$ podman pull nginx
? Please select an image:
  > docker.io/library/nginx:latest
$ podman pull nginx < /dev/null
Error: short-name resolution enforced but cannot prompt without a TTY
$ skopeo inspect --format '{{.Digest}}' docker://docker.io/library/nginx:1.27
sha256:9b2c1f0e7a4d5c8b6e3f2a1d0c9b8a7f6e5d4c3b2a1f0e9d8c7b6a5f4e3d2c1b
```

Interactively Podman asked which registry was meant; a job has nobody to ask. Write `docker.io/library/nginx:1.27`, or better the digest that `skopeo` printed. Adding more search registries would make the error rarer and the risk of pulling the wrong image larger.""",
        commands="""podman info --format '{{.Store.GraphRoot}}'   # which storage this user uses
grep -v '^#' /etc/containers/registries.conf  # search registries and mirrors
podman login registry.example.com             # credentials go to auth.json
skopeo inspect docker://registry.example.com/shop/api:2.4      # without pulling
skopeo copy --all docker://SRC docker://DST   # promote every architecture
podman images --digests""",
        failures=(
            ("short-name resolution enforced but cannot prompt without a TTY", "The image reference used by the script or unit", "Use a fully qualified image name"),
            ("Image pulled by the user is not found by the root service", "podman images with and without sudo", "Pull as the same user that runs the container"),
            ("x509: certificate signed by unknown authority", "The registry's chain and the certs.d entry for it", "Install the internal CA for that registry rather than disabling TLS checks"),
            ("unauthorized: authentication required from a timer or unit", "Which auth.json the service user reads", "Log in as that user or point the service at an authfile"),
        ),
        real="""A central registry (Quay, Harbor, Artifactory or a cloud registry) holds approved images, and `registries.conf` on every host is written by Ansible so that only those sources are used, with public registries mirrored or blocked. CI builds with Buildah or Podman, pushes, and records digests. Scanners work on the registry. Because Docker, containerd and Kubernetes consume the same OCI images, one pipeline serves every runtime in the company.""",
        quiz=(
            ("Why can an image built with Podman run on a Kubernetes node using containerd?", "Both follow the OCI image specification", ("containerd calls Podman", "Kubernetes converts every image", "They share a daemon"), "The format is standard."),
            ("Where are a rootless user's images stored?", "In storage under that user's home directory", ("In /var/lib/docker", "In the root storage shared by all", "Only in the registry"), "Root and each user are separate."),
            ("What does skopeo add?", "Inspecting and copying images without pulling them locally", ("Running containers", "Building from Containerfiles", "Managing pods"), "It works against registries."),
        ),
    ),
    _P + "02-podman-rootless-containers": Entry(
        explain="""Rootless Podman lets an ordinary user run containers with no root daemon and no root-equivalent group. The mechanism is the **user namespace**: inside, a process can be UID 0; outside, it is your own UID. Other container UIDs map to a range of **subordinate IDs** assigned to you in `/etc/subuid` and `/etc/subgid`, set up with the privileged helpers `newuidmap` and `newgidmap`. An image that owns files as several users needs that range.

Consequences follow from that mapping. A file written by container UID 999 belongs to a high, unfamiliar UID on the host; `podman unshare` enters the namespace so you can fix ownership. `--userns=keep-id` maps your own UID to the same value inside, which suits bind-mounted project files.

Networking is done in user space (`pasta`, the default since Podman 5, or `slirp4netns`). Ports below 1024 cannot be bound unless the host lowers `net.ipv4.ip_unprivileged_port_start`. Resource limits need cgroup v2 with delegation from systemd.

Services have one more trap: a user's systemd instance, and its containers, end at logout unless **lingering** is enabled with `loginctl enable-linger`.

Rootless reduces the damage of an escape; it does not make a hostile image safe. The kernel is still shared and everything your user can read, a container you mount it into can read.""",
        diagram="""container UID 0    -> host UID 1001      (the user who ran podman)
container UID 1..  -> host UID 100000+   (range from /etc/subuid)
rootless: podman -> conmon -> runtime (crun/runc) -> process      no daemon, no root""",
        example="""**Scenario:** a new service account cannot pull a database image.

Illustrative output (not captured from a live system):

```bash
$ podman pull docker.io/library/postgres:16
Error: ... potentially insufficient UIDs or GIDs available in user namespace (requested 0:42 for /etc/gshadow)
$ grep svcapp /etc/subuid || echo none
none
$ sudo usermod --add-subuids 200000-265535 --add-subgids 200000-265535 svcapp
$ podman system migrate
$ podman unshare cat /proc/self/uid_map
         0       1002          1
         1     200000      65536
```

The account had no subordinate range, so only one UID could be mapped. After adding one, `podman system migrate` makes Podman pick it up. The range must not overlap another user's, or two accounts could read each other's files. For a service account also run `loginctl enable-linger svcapp`.""",
        commands="""grep "$USER" /etc/subuid /etc/subgid          # a range of 65536 is typical
podman unshare cat /proc/self/uid_map         # the mapping in effect
podman unshare chown -R 999:999 ./data        # ownership as seen inside the container
loginctl enable-linger "$USER"                # keep services after logout
sysctl net.ipv4.ip_unprivileged_port_start    # lowest port a normal user can bind
podman info --format '{{.Host.Security.Rootless}} {{.Host.CgroupsVersion}}'""",
        failures=(
            ("potentially insufficient UIDs or GIDs available in user namespace", "/etc/subuid and /etc/subgid for the user", "Add non-overlapping ranges and run podman system migrate"),
            ("rootlessport cannot expose privileged port 80", "The unprivileged port start sysctl", "Publish a high port behind a proxy or lower the sysctl deliberately"),
            ("Containers stop when the user logs out", "loginctl show-user for Linger", "Enable lingering for that account"),
            ("Permission denied on a bind mount", "Host ownership against the mapped UID and the SELinux label", "Use podman unshare chown or keep-id, and add :Z on SELinux hosts"),
        ),
        real="""Each application gets its own unprivileged service account, created by Ansible with its subordinate ID range, lingering and Quadlet files. That gives isolation between applications without handing anyone root. Central management of those ranges matters when accounts come from a directory service, because LDAP users need entries too. Monitoring must be told to look per user: a root agent does not see another user's containers by default.""",
        quiz=(
            ("In rootless mode, what is UID 0 inside the container on the host?", "The UID of the user running Podman", ("Root", "nobody in every case", "The first UID in /etc/subuid"), "Other container UIDs use the subordinate range."),
            ("What is lingering for?", "Keeping a user's services running without a login session", ("Delaying container stop", "Caching images", "Retrying failed pulls"), "Otherwise the user manager exits."),
            ("Which command lets you fix ownership using container UIDs?", "podman unshare chown", ("sudo podman chown", "podman system prune", "podman network reload"), "It runs inside the user namespace."),
        ),
    ),
    _P + "03-pods-systemd-units-and-quadlet": Entry(
        explain="""A **pod** is a group of containers that share namespaces, most importantly the network: they reach each other on `localhost` and ports are published on the pod, not on individual containers. An **infra** container holds those namespaces. It is the same idea as a Kubernetes pod, but on one host, with no scheduler and no replicas.

Without a daemon, something else must start containers at boot and restart them after failure. That something is **systemd**. **Quadlet** (Podman 4.4 and later) is the current method: you write a short declarative file such as `web.container`, `data.volume` or `app.network`; a generator turns it into a service unit at `daemon-reload`. Rootful files go in `/etc/containers/systemd/`, rootless ones in `~/.config/containers/systemd/`. `podman generate systemd` is deprecated.

Because the units are generated, you do not `systemctl enable` them; the `[Install]` section in the Quadlet file does that job. Then everything is ordinary systemd: dependencies with `After=` and `Requires=`, `Restart=`, journald logs, resource controls.

`podman kube play` runs a Kubernetes-style YAML locally, and Quadlet has a `.kube` type for it, which is handy for keeping one definition close to both worlds. `AutoUpdate=registry` with `podman auto-update` pulls newer images and rolls back a unit that fails to restart.""",
        diagram="""web.container --daemon-reload--> generator --> web.service --> systemd starts podman
pod "shop": [infra] holds network ns
              |-- web   :8080  (published on the pod)
              |-- app   -> localhost:5432
              |-- db""",
        example="""**Scenario:** run a web container as a user service that survives reboots.

```ini
# ~/.config/containers/systemd/web.container
[Container]
Image=docker.io/library/nginx:1.27
PublishPort=8080:80
Volume=web-data:/usr/share/nginx/html

[Service]
Restart=always

[Install]
WantedBy=default.target
```

Illustrative output (not captured from a live system):

```bash
$ systemctl --user daemon-reload
$ systemctl --user start web
$ systemctl --user is-active web
active
$ podman ps --format '{{.Names}} {{.Ports}}'
systemd-web 0.0.0.0:8080->80/tcp
```

The container is named `systemd-web` unless `ContainerName=` says otherwise. Add `loginctl enable-linger` or it stops at logout and does not start at boot. If `systemctl --user start web` says the unit is not found, the generator rejected the file.""",
        commands="""systemctl --user daemon-reload                # regenerate units after editing Quadlet files
/usr/lib/systemd/system-generators/podman-system-generator --user --dryrun   # see errors and output
journalctl --user -u web -n 50                # container and unit logs
podman pod create --name shop -p 8080:80      # ports belong to the pod
podman run -d --pod shop --name web docker.io/library/nginx:1.27
podman kube generate shop > shop.yaml         # Kubernetes-style YAML from a pod
podman auto-update --dry-run""",
        failures=(
            ("Unit web.service not found after adding a Quadlet file", "Run the generator with --dryrun to see the parse error", "Fix the file and run systemctl daemon-reload for the right scope"),
            ("Failed to enable unit: unit is transient or generated", "Whether systemctl enable was used on a Quadlet service", "Add an Install section to the Quadlet file instead"),
            ("Unit fails with a start timeout on first run", "journalctl for a slow image pull", "Pre-pull the image or raise TimeoutStartSec in the Service section"),
            ("cannot publish port on a container in a pod", "The flags on the run command that joins the pod", "Publish the port when the pod is created"),
        ),
        real="""This is how Podman is run on servers: Quadlet files in Git, placed by Ansible (there is a podman collection and a RHEL system role), started and watched by systemd, with journald forwarded to the log platform and node exporter's systemd collector alerting on failed units. Auto-update is used only where unplanned version changes are acceptable; regulated estates pin digests and change them through review.""",
        quiz=(
            ("What do containers in one pod share that lets them use localhost?", "The network namespace", ("One root filesystem", "The same image", "A single process"), "The infra container holds it."),
            ("Where does a rootless Quadlet file belong?", "~/.config/containers/systemd/", ("/var/lib/containers/", "/etc/docker/", "~/.local/share/applications/"), "daemon-reload then generates the unit."),
            ("How is a Quadlet service made to start at boot?", "Through the [Install] section of the Quadlet file", ("With systemctl enable on the generated unit", "With podman run --restart", "With a cron entry"), "Generated units cannot be enabled."),
        ),
    ),
    _P + "04-containerd-architecture": Entry(
        explain="""Podman and containerd solve overlapping problems with different shapes, and Linux hosts often carry one or the other, so know both.

**containerd** is a long-running daemon with a gRPC API. Clients (the kubelet through CRI, Docker, `ctr`, `nerdctl`) ask it to pull and run. It keeps a content store, snapshotters and metadata, and starts a **shim** per container which calls `runc`.

**Podman** has no central daemon. The `podman` command itself uses libraries for images and storage, then starts **conmon**, a small monitor per container that plays the role of the shim: it holds the process's terminal and records the exit code. conmon invokes an OCI runtime, **crun** or `runc`. Podman's optional API service exists for tools that expect a socket; it is not required to run containers.

The trade-off follows. A daemon gives one point of control, events and reconciliation, and one point of failure with root privileges. The daemonless model fits systemd and unprivileged users naturally, but restart and boot behaviour must come from systemd.

They do not share storage. An image in Podman is invisible to containerd on the same host and the reverse; move it with a registry or an archive. Kubernetes uses containerd or CRI-O, not Podman.""",
        diagram="""Docker / kubelet / ctr --> containerd (daemon) --> shim --> runc --> process
podman CLI (no daemon) ---------------------------> conmon --> crun/runc --> process
storage: /var/lib/containerd            |  /var/lib/containers or ~/.local/share/containers""",
        example="""**Scenario:** a host has both a Kubernetes agent and Podman used for a support tool. An engineer cannot find "the running containers".

Illustrative output (not captured from a live system):

```bash
$ sudo podman ps --format '{{.Names}}'
support-tool
$ sudo crictl ps --output table | wc -l
14
$ ps -o pid,cmd -C conmon,containerd-shim-runc-v2 | head -3
    PID CMD
   1410 /usr/bin/conmon --api-version 1 -c 9f2c... -n support-tool
   2301 /usr/bin/containerd-shim-runc-v2 -namespace k8s.io -id 4be9...
```

Two independent engines: conmon processes belong to Podman, shims to containerd. Neither lists the other's work. The process tree is the quickest way to learn which engine owns a given PID, and therefore which tool and which logs to use.""",
        commands="""podman info --format '{{.Host.OCIRuntime.Name}} {{.Host.Conmon.Path}}'   # runtime and monitor in use
ps -ef | grep -E 'conmon|containerd-shim'     # which engine owns each container
sudo ctr namespaces ls                        # containerd only
podman save -o img.tar IMAGE                  # move an image out of Podman storage
sudo ctr -n k8s.io images import img.tar      # and into containerd
systemctl --user status podman.socket         # optional API service""",
        failures=(
            ("Image built with Podman is not available to Kubernetes", "crictl images on the node", "Push it to a registry the cluster can pull from"),
            ("Containers do not return after reboot", "Whether any systemd unit starts them", "Create Quadlet units since there is no daemon to restart them"),
            ("A tool cannot connect to the Docker socket on a Podman host", "Whether the Podman API socket is enabled", "Enable podman.socket and set DOCKER_HOST to it"),
            ("Disk fills although one engine's cleanup was run", "Usage of both storage directories", "Prune each engine separately"),
        ),
        real="""Organisations usually standardise by role: containerd or CRI-O on cluster nodes, Podman on RHEL-family standalone hosts and developer workstations, Docker where existing tooling requires it. The common ground is the OCI image in a shared registry and the same CI pipeline. Documenting which engine a host class runs saves real time in incidents, and configuration management should remove the engine that is not meant to be there.""",
        quiz=(
            ("Which process plays a shim-like monitoring role in Podman?", "conmon", ("dockerd", "containerd", "kubelet"), "One conmon per container."),
            ("Do Podman and containerd on one host share images?", "No, their storage is separate", ("Yes, always", "Only for root", "Only through the k8s.io namespace"), "Use a registry or archive."),
            ("What follows from Podman having no daemon?", "Boot and restart behaviour is delegated to systemd", ("Containers cannot run in the background", "Images cannot be cached", "Root is always required"), "Quadlet provides the units."),
        ),
    ),
    _P + "05-cri-and-kubernetes-runtime": Entry(
        explain="""Kubernetes runs containers through the **Container Runtime Interface**, a gRPC API the kubelet calls to create pod sandboxes, containers and pull images. **containerd** and **CRI-O** implement it. **Podman does not**: it is a tool for people and for systemd on a single host, and it cannot be a cluster node's runtime.

CRI-O is Podman's relative. It is built from the same `containers` libraries for images and storage, uses conmon and crun or runc, and follows Kubernetes version numbers. It is the runtime of OpenShift. So the knowledge transfers: `registries.conf`, signature policy, storage layout and SELinux behaviour are familiar.

Where Podman meets Kubernetes is the definition format. `podman kube generate` writes Pod (and optionally Service) YAML from a running container or pod, and `podman kube play` runs such YAML locally. It is a helpful starting point, not a finished manifest: it lacks probes and resource requests you have not set, and may carry host paths, fixed host ports or SELinux options that make no sense in a cluster. `kube play` also supports only part of the Kubernetes API, so passing locally does not prove it will behave the same on a cluster.

Use Podman to develop and rehearse, a registry to ship the image, and Kubernetes tooling (kubectl, Helm, GitOps) to deploy.""",
        diagram="""developer host: podman build / run / kube play
        |  push image                    |  podman kube generate -> YAML (draft)
        v                                v
     registry <---- pull ---- node: kubelet --CRI--> CRI-O or containerd --> crun/runc""",
        example="""**Scenario:** turn a local two-container pod into something a cluster will accept.

Illustrative output (not captured from a live system):

```bash
$ podman kube generate shop --service -f shop.yaml
$ grep -E 'kind:|hostPort|path:' shop.yaml
kind: Service
kind: Pod
      hostPort: 8080
      path: /home/dev/shop/data
```

Two things will not survive the move. `hostPort` ties the pod to one port per node, so remove it and expose the pod through the Service. The host path points into a developer's home directory, so replace it with a PersistentVolumeClaim. Then change the bare Pod into a Deployment, add readiness and liveness probes and resource requests, and reference the pushed image by digest instead of `localhost/shop:dev`.""",
        commands="""podman kube generate NAME --service -f app.yaml   # draft manifest
podman kube play app.yaml                        # rehearse locally
podman kube down app.yaml                        # remove what it created
podman push localhost/shop:dev registry.example.com/shop:1.0
kubectl apply --dry-run=server -f app.yaml       # validate against the real API
sudo crictl info                                 # on a node: which runtime answers""",
        failures=(
            ("ErrImagePull for localhost/shop:dev in the cluster", "The image reference in the YAML", "Push the image to a registry and reference that name"),
            ("Pod stays Pending with a hostPort conflict", "Scheduler events and hostPort fields", "Remove hostPort and use a Service"),
            ("Works with kube play but fails on the cluster with permission errors", "User ID and volume ownership under the cluster's policy", "Set a numeric non-root user and fsGroup in the manifest"),
            ("kube play ignores or rejects a field", "The supported list in the podman kube play documentation", "Test that feature on a real cluster instead of relying on the local run"),
        ),
        real="""Developers on RHEL or with Podman Desktop use pods locally; the pipeline builds the image with Buildah and pushes to the registry; a GitOps repository holds reviewed manifests with Kustomize or Helm that Argo CD applies. OpenShift adds its security context constraints, which refuse root containers by default, so testing rootless locally catches that early. Node runtime upgrades belong to the platform team, not to application developers.""",
        quiz=(
            ("Can Podman serve as the kubelet's container runtime?", "No, it does not implement CRI", ("Yes, on every distribution", "Only rootless", "Only with Quadlet"), "Use CRI-O or containerd."),
            ("Which CRI runtime shares libraries with Podman?", "CRI-O", ("containerd", "dockershim", "kube-proxy"), "Both use the containers libraries."),
            ("How should the YAML from podman kube generate be treated?", "As a draft to review and complete", ("As production ready", "As a Compose file", "As an image manifest"), "It lacks cluster concerns."),
        ),
    ),
    _P + "06-networking-and-volumes": Entry(
        explain="""(The key concepts above about Services and Ingress belong to Kubernetes; on a Podman host the building blocks are networks, published ports and volumes.)

**Rootful** Podman uses **Netavark** to build bridge networks and firewall rules, with **aardvark-dns** for name resolution. The default `podman` network has DNS disabled, so containers find each other by name only on a network you create.

**Rootless** containers cannot create host interfaces. By default they use a user-space path (`pasta` in Podman 5, `slirp4netns` earlier) that forwards published ports. Custom rootless networks are built inside the user's namespace and also support DNS, but the container addresses are not reachable directly from the host; use published ports. How the client source address appears differs between these modes.

**Volumes** are named directories under the user's storage, or bind mounts of host paths. Two things matter beyond Docker habits. SELinux, enforcing by default on RHEL-family systems, blocks access to unlabelled host paths until you add `:z` (shared) or `:Z` (private). Never use `:Z` on a system directory or your home directory: it relabels the content and can break the host. And rootless UID mapping decides who owns files; the `:U` mount option changes ownership to match the container user, recursively, so use it only on data meant for that container.""",
        diagram="""rootful : container -> bridge (netavark) + DNS (aardvark) -> NAT -> host NIC
rootless: container -> user namespace network -> pasta -> host socket (published port)
volume  : ~/.local/share/containers/storage/volumes/NAME/_data""",
        example="""**Scenario:** a web app cannot read its bind-mounted configuration on RHEL although file permissions look right.

Illustrative output (not captured from a live system):

```bash
$ podman run --rm -v ./conf:/etc/app docker.io/library/alpine ls /etc/app
ls: can't open '/etc/app': Permission denied
$ ls -Zd conf
unconfined_u:object_r:user_home_t:s0 conf
$ podman run --rm -v ./conf:/etc/app:Z docker.io/library/alpine ls /etc/app
app.yaml
```

The directory carries a home label that containers may not read. `:Z` relabels it for this container only. The wrong fixes are turning SELinux off or `--security-opt label=disable`, both of which remove protection for everything. If two containers must share the directory, use lowercase `:z`.""",
        commands="""podman network create appnet               # DNS by container name
podman network inspect appnet              # dns_enabled and subnet
podman run -d --network appnet --name web docker.io/library/nginx:1.27   # reachable as web
podman volume inspect NAME                 # Mountpoint
podman port NAME                           # published mappings
ls -Z /srv/app                             # SELinux labels on a bind source
sudo ausearch -m avc -ts recent            # what SELinux denied""",
        failures=(
            ("Containers cannot resolve each other by name", "podman network inspect for dns_enabled", "Create a user-defined network and attach both"),
            ("Permission denied on a bind mount with correct mode bits", "ls -Z and recent AVC denials", "Add the :z or :Z mount option on a dedicated directory"),
            ("Host cannot reach a rootless container's IP address", "Whether the port is published", "Publish a port and connect through the host address"),
            ("Published port unreachable from other machines", "firewalld rules and the address bound", "Open the port in firewalld for the service"),
        ),
        real="""On RHEL estates, networks and volumes are declared as Quadlet `.network` and `.volume` files and managed by Ansible, which also sets firewalld rules and SELinux contexts on persistent paths with `semanage fcontext`. Backups use the application's dump tools or `podman volume export` with the service stopped. SELinux denials reach the SIEM, and the team fixes labels rather than disabling enforcement.""",
        quiz=(
            ("What does the :Z volume option do?", "Relabels the content for exclusive use by that container", ("Compresses the volume", "Mounts it read-only", "Encrypts it"), ":z is the shared form."),
            ("Why might two containers on the default podman network fail to resolve names?", "DNS is not enabled on that network", ("Podman has no DNS at all", "Rootless forbids DNS", "Names require a pod"), "Create a network."),
            ("How is a rootless container normally reached from the host?", "Through a published port", ("By its container IP", "Through the Docker socket", "By its PID"), "Its addresses are inside the user namespace."),
        ),
    ),
    _P + "07-security-profiles-and-seccomp": Entry(
        explain="""Podman layers the same kernel controls as other engines, and it helps to know which one is refusing you.

**User namespaces** (rootless, or `--userns=auto` for rootful containers) make container root unprivileged on the host. **Capabilities** are a reduced default set; `--cap-drop=all` with selective `--cap-add` is stricter. **seccomp** filters system calls using a default profile installed with the containers packages (`/usr/share/containers/seccomp.json`); `--security-opt seccomp=profile.json` replaces it. **SELinux** on RHEL-family hosts confines the process to the container type and separates containers with per-container categories. **no-new-privileges** and `--read-only` complete the set. `--privileged` switches most of this off; rootless privileged is still limited to what your user could do, which is less harmful but not harmless.

The errors look alike (`Permission denied`, `Operation not permitted`), so diagnose by layer: SELinux denials appear as AVC records in the audit log; seccomp blocks can be logged with a profile that uses `SCMP_ACT_LOG`; missing capabilities show in `CapEff`.

The goal is a profile per service that grants only what it does. Start from the default, tighten one setting at a time and test. Do not copy an allow-everything profile to make an error disappear. For custom SELinux rules, `udica` generates a policy from a container's inspect output.""",
        diagram="""system call from the process
   -> seccomp filter   (allowed call?)
   -> capability check (privilege held in this user namespace?)
   -> DAC mode bits    (UID allowed?)
   -> SELinux          (container_t may access that label?)""",
        example="""**Scenario:** a hardened run fails and you need to know which control refused.

Illustrative output (not captured from a live system):

```bash
$ podman run --rm --cap-drop=all docker.io/library/alpine chown 1000 /etc/hostname
chown: /etc/hostname: Operation not permitted
$ sudo ausearch -m avc -ts recent
<no matches>
$ podman run --rm --cap-drop=all --cap-add=CHOWN docker.io/library/alpine chown 1000 /etc/hostname
$ podman inspect --format '{{.EffectiveCaps}}' web
[CAP_NET_BIND_SERVICE]
```

No AVC record rules SELinux out, and adding only `CHOWN` cures it, so a capability was missing. The service itself needs just `NET_BIND_SERVICE`, so that is all it keeps.""",
        commands="""podman inspect --format '{{.EffectiveCaps}} {{.HostConfig.SecurityOpt}}' NAME
podman exec NAME grep -E 'Seccomp|CapEff|NoNewPrivs' /proc/1/status   # Seccomp 2 means filtering
podman run --cap-drop=all --security-opt no-new-privileges --read-only IMAGE
podman run --security-opt seccomp=/etc/containers/app-seccomp.json IMAGE
getenforce                                   # Enforcing expected
sudo ausearch -m avc -ts recent              # SELinux refusals
podman top NAME user huser capeff label      # container and host view""",
        failures=(
            ("Operation not permitted with no SELinux denial", "CapEff and a logging seccomp profile", "Grant the one capability or system call that the action requires"),
            ("AVC denied for container_t on a host path", "ausearch output and ls -Z", "Label the path for containers with a mount option or semanage"),
            ("Container cannot start with a custom seccomp profile", "The error at create time and the JSON validity", "Base the profile on the default and change it incrementally"),
            ("Writes fail under --read-only", "Which path the program writes", "Mount a tmpfs or volume at that path only"),
        ),
        real="""Security teams publish approved run settings in Quadlet templates (`DropCapability=all`, `AddCapability=`, `NoNewPrivileges=true`, `ReadOnly=true`, `SeccompProfile=`), and Ansible deploys the profile files with them. Compliance scans check for privileged containers and disabled SELinux. Denials go to the SIEM. The same thinking carries into Kubernetes securityContext and OpenShift security context constraints.""",
        quiz=(
            ("Where do SELinux refusals appear?", "As AVC records in the audit log", ("In the image history", "In registries.conf", "Only in container stdout"), "Use ausearch."),
            ("What does a Seccomp value of 2 in /proc/1/status mean?", "A system call filter is active", ("seccomp is disabled", "Two profiles failed", "The process is privileged"), "0 means none."),
            ("Why is rootless --privileged less dangerous than rootful?", "It cannot exceed the permissions of the user", ("It keeps every restriction", "It runs in a virtual machine", "It has no mounts"), "The user namespace still bounds it."),
        ),
    ),
    _P + "08-image-signing-and-sbom": Entry(
        explain="""Pulling by digest guarantees you get particular bytes. It does not tell you who made them. A **signature** does: the producer signs the digest with a private key (or with a short-lived identity certificate, as in Sigstore keyless signing), and the consumer verifies it against a trusted key or identity before running.

Podman verifies according to `/etc/containers/policy.json`. The default commonly accepts anything; a strict policy rejects by default and, per registry, requires a signature (`sigstoreSigned` or GPG `signedBy`). Sigstore signatures stored in the registry also need `use-sigstore-attachments: true` in a `registries.d` file. **cosign** is the usual signing tool.

A **software bill of materials** (SBOM) lists the components in an image, in SPDX or CycloneDX format, generated by tools such as Syft. It does not say whether they are safe. Its value is answering "which images contain this library?" minutes after an advisory. Attach it to the image as a signed **attestation**, together with provenance describing how the build ran, so it cannot be swapped.

The hard parts are operational: protecting and rotating keys (use a KMS or keyless identity, never a key in the repository), signing only after tests and scans pass, enforcing verification where images are run, and having an emergency path when signing fails.""",
        diagram="""CI: build -> scan -> SBOM -> push -> sign digest + attest SBOM
host: podman pull -> policy.json -> fetch signature -> verify key/identity
                       reject if missing or wrong          run if valid""",
        example="""**Scenario:** require that everything from the company repository is signed.

Illustrative output (not captured from a live system):

```bash
$ cosign sign --key cosign.key registry.example.com/shop/api@sha256:9b2c1f0e...
$ cosign verify --key cosign.pub registry.example.com/shop/api@sha256:9b2c1f0e...
Verification for registry.example.com/shop/api@sha256:9b2c1f0e... --
The following checks were performed on each of these signatures:
$ podman pull registry.example.com/shop/unsigned:1.0
Error: ... Source image rejected: A signature was required, but no signature exists
```

The last command is the proof that enforcement works: a signature that is created but never required protects nothing. Keep a test image that is deliberately unsigned and pull it after each policy change. Roll the policy out to a canary host first, because a mistake blocks every pull.""",
        commands="""cat /etc/containers/policy.json          # default and per-registry requirements
ls /etc/containers/registries.d/          # use-sigstore-attachments settings
syft registry.example.com/shop/api:2.4 -o spdx-json > sbom.json
cosign attest --key cosign.key --type spdxjson --predicate sbom.json REPO@sha256:<digest>
cosign verify-attestation --key cosign.pub --type spdxjson REPO@sha256:<digest>
podman image trust show                   # the policy in readable form""",
        failures=(
            ("Source image rejected: A signature was required, but no signature exists", "Whether the pipeline signed this digest and attachments are enabled", "Sign the exact digest and enable reading sigstore attachments for the registry"),
            ("Unsigned images are still accepted", "The default and scope entries in policy.json", "Set the default to reject and list the allowed scopes"),
            ("Verification fails after copying an image to another registry", "Whether signatures and attestations were copied", "Copy them too, or sign again at the destination"),
            ("Signing fails in CI after key rotation", "Which key the job and the hosts use", "Trust both keys during the changeover and then retire the old one"),
        ),
        real="""The pipeline signs with a key held in a KMS or with its OIDC identity. Ansible distributes `policy.json` and public keys; in Kubernetes the same check is done at admission (Sigstore policy controller or Kyverno). SBOMs are indexed in a vulnerability management platform, so a new advisory becomes a query and a set of tickets to owning teams. Auditors ask for exactly this chain: what ran, what was in it and who approved it.""",
        quiz=(
            ("What does a signature add that a digest does not?", "Evidence of who produced or approved the content", ("A smaller download", "Protection from all vulnerabilities", "A readable version number"), "A digest only identifies bytes."),
            ("What is an SBOM mainly for?", "Knowing which components are in which images", ("Encrypting layers", "Blocking pulls by itself", "Replacing scanning"), "It enables quick impact analysis."),
            ("Which file tells Podman to require signatures?", "/etc/containers/policy.json", ("/etc/containers/storage.conf", "/etc/subuid", "/etc/docker/daemon.json"), "It sets trust requirements."),
        ),
    ),
    _P + "09-migration-from-docker": Entry(
        explain="""Much carries over: the CLI is largely compatible, Dockerfiles build unchanged, and images are OCI. The migration effort is in what Docker's daemon did for you.

**Start at boot and restart.** There is no daemon watching restart policies. Turn services into Quadlet units. (`podman-restart.service` can restart containers marked `always` after a reboot, but units are the maintainable route.)

**Short names.** Docker assumes Docker Hub; Podman asks or fails. Qualify every image.

**Privilege and ports.** Rootless containers cannot bind low ports by default and map UIDs differently, so volume ownership often needs attention. **SELinux** labels may be required on bind mounts.

**Tooling.** Anything that talks to `/var/run/docker.sock` needs Podman's API socket and `DOCKER_HOST`. The `podman-docker` package provides a `docker` command. Compose files work through `podman compose`, which calls an external compose provider; test them, since not every feature behaves identically. Swarm has no equivalent.

**Data.** Storage is not shared, so images and volumes must be transferred explicitly.

Migrate service by service: inventory what runs and how, convert, run side by side on another port, verify, cut over, and keep Docker's data untouched until you are confident. Remove Docker afterwards so two engines do not fight over ports and disk.""",
        diagram="""inventory (docker inspect) -> qualify image names -> copy volumes -> write Quadlet
   -> start on test port -> verify -> stop Docker service -> start Podman unit
rollback: stop unit, start the Docker container again (its data untouched)""",
        example="""**Scenario:** move a container with a named volume to a rootless service.

Illustrative output (not captured from a live system):

```bash
$ docker inspect -f '{{.Config.Image}} {{.HostConfig.RestartPolicy.Name}} {{range .Mounts}}{{.Name}}:{{.Destination}}{{end}}' wiki
acme/wiki:5.2 unless-stopped wiki-data:/var/lib/wiki
$ docker stop wiki
wiki
$ docker run --rm -v wiki-data:/d:ro alpine tar cf - -C /d . > wiki.tar
$ podman volume create wiki-data
wiki-data
$ podman volume import wiki-data wiki.tar
```

The image is then pulled with its full registry name, and the Quadlet file records the port, volume and `Restart=always`. Check ownership inside the new container before trusting it, because rootless mapping changes host-side UIDs. Docker's volume is left in place as the way back until the service has run correctly for some days.""",
        commands="""docker ps --format '{{.Names}} {{.Image}} {{.Ports}}'   # inventory
podman pull docker.io/library/nginx:1.27                # always fully qualified
docker save IMAGE | podman load                          # move a local-only image
systemctl --user enable --now podman.socket              # API for Docker-API clients
export DOCKER_HOST=unix://$XDG_RUNTIME_DIR/podman/podman.sock
podman compose up -d                                     # test each compose file""",
        failures=(
            ("Services do not come back after a reboot", "Whether systemd units exist and lingering is on", "Create Quadlet units with an Install section and enable lingering"),
            ("short-name resolution fails in scripts", "Image references in scripts and Containerfiles", "Add the registry host to every image name"),
            ("A CI or monitoring tool cannot reach docker.sock", "Which socket path the tool uses", "Enable the Podman socket and point the tool at it"),
            ("Application cannot write its migrated volume", "Numeric ownership inside the container", "Fix ownership with podman unshare chown to the service UID"),
        ),
        real="""Companies migrate for licensing, security (no root daemon) or because RHEL ships Podman. The work is planned like any platform change: an inventory, a pilot with low-risk services, automation that writes Quadlet files, updated monitoring (per-user containers and systemd units, not a daemon), revised backups and runbooks, then decommissioning of Docker. Developers need guidance on short names and rootless ports, or they will file the same tickets repeatedly.""",
        quiz=(
            ("What replaces Docker's restart policies for reliable boot start?", "systemd units generated by Quadlet", ("A Podman daemon", "The registry", "Cron running podman ps"), "systemd supervises the service."),
            ("Why do existing images need no rebuild?", "Both tools use OCI images", ("Podman runs dockerd", "Images are converted at boot", "Docker storage is shared"), "Only storage is separate."),
            ("Why keep the Docker volume until after verification?", "It is the rollback path", ("Podman reads it live", "Deleting it removes the image", "Quadlet requires it"), "The copy is not yet proven."),
        ),
    ),
    _P + "10-enterprise-container-hosts": Entry(
        explain="""A fleet of Podman hosts suits workloads that need containers but not a cluster: edge sites, appliances, legacy applications packaged in containers, a handful of services per server. The design goal is that any host can be rebuilt from code.

The building blocks: a standard OS (often RHEL or a derivative, sometimes image-based with bootc), a pinned Podman version from the distribution, `registries.conf` and `policy.json` restricting sources, one service account per application with subordinate ID ranges, Quadlet units for everything that runs, SELinux enforcing, and logs and metrics shipped centrally.

Versions follow the distribution, so upgrading Podman means upgrading packages; a major version can change defaults (network stack, database backend), so test on a canary and read the release notes. Storage deserves its own filesystem, sized and pruned.

Availability is your responsibility. There is no scheduler: if a host dies, its containers are down until it is repaired or another takes over. Where that matters, run two hosts behind a load balancer for stateless services, replicate databases with their own tools, or move to Kubernetes or OpenShift. Know the recovery time of a rebuild by practising it, including restoring volumes, rather than estimating it.""",
        diagram="""Git -> Ansible/image build -> host
   /etc/containers/{registries.conf,policy.json}
   service user A: Quadlet units    service user B: Quadlet units
load balancer -> host1 | host2      journald + node exporter -> central""",
        example="""**Scenario:** audit 30 hosts for services that would not survive a reboot.

Illustrative output (not captured from a live system):

```bash
$ sudo -u svcapp XDG_RUNTIME_DIR=/run/user/1002 podman ps --format '{{.Names}} {{.Labels.PODMAN_SYSTEMD_UNIT}}'
systemd-api api.service
debug-shell <no value>
$ loginctl show-user svcapp -p Linger
Linger=no
```

Two findings. `debug-shell` has no systemd unit label, so it was started by hand and will not return, and probably should not exist. Lingering is off, so even `api` will not start at boot until someone logs in. Running this across the fleet with an Ansible play turns a surprise during a power cut into a planned fix.""",
        commands="""podman version; podman info --format '{{.Host.NetworkBackend}} {{.Host.CgroupsVersion}}'
systemctl --user list-units --state=failed       # per service account
loginctl show-user svcapp -p Linger
podman system df                                 # storage per user
podman image prune -a --filter until=168h        # scheduled cleanup with an age guard
journalctl _SYSTEMD_USER_UNIT=api.service        # logs from a privileged session""",
        failures=(
            ("Services missing after a host reboot", "Lingering and Quadlet units for the account", "Enable lingering and define every service as a unit"),
            ("Disk full under a service user's home", "podman system df run as that user", "Schedule pruning per user and give storage its own filesystem"),
            ("Behaviour changes after a distribution upgrade", "Podman release notes and podman info differences", "Test upgrades on canary hosts and pin versions until validated"),
            ("Monitoring shows no containers although apps run", "Which user the agent queries", "Collect per service user or watch the systemd units and endpoints"),
        ),
        real="""Terraform or the virtualisation platform creates hosts, Ansible (with RHEL system roles for Podman) configures them, Satellite or a mirror controls packages, the identity provider controls who may log in, and the load balancer health-checks the applications. CI publishes signed images; hosts pull only from the internal registry. Change control treats a new digest in a Quadlet file as a release, with the previous digest as rollback.""",
        quiz=(
            ("What happens to containers if a standalone Podman host fails?", "They stay down until that host or a replacement runs them", ("Another host picks them up automatically", "They move into the registry", "systemd migrates them"), "There is no scheduler."),
            ("Why give each application its own service account?", "It separates their privileges, storage and files", ("Podman allows one container per user", "It makes images smaller", "It removes the need for units"), "Rootless isolation follows users."),
            ("What shows a host can really be recovered?", "A practised rebuild from code including data restore", ("A list of running containers", "A recent podman version", "A large disk"), "Untested recovery is a guess."),
        ),
    ),
}
