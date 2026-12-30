@@ podman-containers-zero-hero-m01-oci-images-and-registries
summary: Build, tag, inspect and push OCI images with Podman, and know exactly which registry a name refers to.
minutes: 30
== overview
An OCI image is a packaged filesystem plus a small configuration (entrypoint, environment, user) in a format defined by the Open Container Initiative. Because the format and the registry protocol are standardised, an image built with Podman runs under CRI-O, containerd or Docker, and lives in any compliant registry.

That solves the "works on my machine" problem in a specific way: the thing you tested is the thing you ship, identified by a digest that changes if a single byte does.

Podman handles images without a daemon. Each command reads and writes your local image store directly, so a normal user has a private set of images separate from root's. Remember that whenever an image you just built "does not exist".

An image is the wrong place for anything that differs per environment or is secret. Configuration comes in at run time, and a password written during a build stays in a layer even if a later step deletes the file.
== how
A reference has a registry, a repository, and a tag or digest: `quay.io/acme/api:1.4`. The registry returns a manifest (or a list of manifests, one per platform) naming a config blob and layer blobs by digest. Podman downloads only the blobs it lacks and unpacks them with the storage driver, usually `overlay`.

Short names such as `nginx` are ambiguous. Podman resolves them using `registries.conf`: a table of aliases, then the `unqualified-search-registries` list. Depending on `short-name-mode` it prompts you to choose. Fully qualified names skip all of that and are what belong in files.

A Containerfile is built step by step; each instruction that changes the filesystem adds a layer, and cached layers are reused until an instruction or its input files change.

| Command | Purpose |
|---|---|
| podman build -t NAME . | build from a Containerfile |
| podman tag SRC DST | add another name |
| podman push NAME | upload to the registry in the name |
| skopeo inspect docker://NAME | read remote metadata without pulling |

> [!GOTCHA] A tag is a movable label. Two hosts that both "run version 1.4" can hold different content if someone pushed the tag again. Record and deploy digests when identity matters.
== diagram flow | From source to a running image
Containerfile :: the recipe for filesystem and metadata
podman build :: produces layers in the local store
podman push :: uploads missing blobs and the manifest
Registry :: serves the image by tag and digest
podman pull :: another host downloads and verifies it
== walkthrough
Build a tiny web image, look at what was recorded in it, and push it to a registry you are logged in to.
== example Write a Containerfile and build it
```text
FROM docker.io/library/nginx:1.27-alpine
COPY index.html /usr/share/nginx/html/index.html
EXPOSE 80
```
== example Build and inspect the result
```bash
$ podman build -t registry.example.com/team/hello:1.0 .
STEP 1/3: FROM docker.io/library/nginx:1.27-alpine
STEP 2/3: COPY index.html /usr/share/nginx/html/index.html
--> 5d0c1a2b3c4d
STEP 3/3: EXPOSE 80
COMMIT registry.example.com/team/hello:1.0
...
$ podman image inspect --format '{{.Config.Cmd}} {{.Config.ExposedPorts}}' registry.example.com/team/hello:1.0
[nginx -g daemon off;] map[80/tcp:{}]
```
== example Push and record the digest
```bash
$ podman login registry.example.com
Username: ci-bot
Password:
Login Succeeded!
$ podman push --digestfile digest.txt registry.example.com/team/hello:1.0
Getting image source signatures
Copying blob ...
Writing manifest to image destination
$ cat digest.txt
sha256:4f6c0e...
```
== fail Error: short-name "teamapp" did not resolve to an alias and no unqualified-search registries are defined
cause: The host has no alias for the name and no search list in `registries.conf`, so Podman refuses to guess a registry.
fix: Write the full name, such as `registry.example.com/team/teamapp`. Adding a search list is possible, but full names are safer in scripts.
check: grep -v '^#' /etc/containers/registries.conf | grep unqualified
```output
```
== fail unauthorized: authentication required on push
cause: You are not logged in to that registry as this user, the token expired, or the account may not write to the repository.
fix: Run `podman login` for the exact host in the image name, as the same user that pushes. `sudo podman push` does not see a login made without sudo.
check: podman login --get-login registry.example.com
```output
Error: not logged into registry.example.com
```
== fail Error: registry.example.com/team/hello:1.0: image not known
cause: The image was built as another user (often root against rootless) or under a different name, and each user has a separate store.
fix: Run the command as the user who built it, or transfer it with `podman image scp` or `podman save` and `podman load`.
check: podman images --format '{{.Repository}}:{{.Tag}}'
```output
localhost/hello:latest
```
== practice
Start a local registry (`podman run -d -p 5000:5000 docker.io/library/registry:2`), build the hello image, and push it to `localhost:5000` using `--tls-verify=false`. Remove the local copy, pull it back by digest, and run it with `-p 8080:80`. Success is `curl localhost:8080` returning your page from an image referenced only by `@sha256:`.
== real
Build pipelines push once with a unique tag such as the commit hash, capture the digest, and promote that same digest from test to production without rebuilding. Teams keep base images in their own registry to avoid rate limits and surprises, and rebuild on a schedule to pick up base fixes. The usual failures at scale are registry storage growing without retention rules, and retention rules that delete an image still referenced by a running system.
== takeaways
- OCI format makes images portable across runtimes and registries.
- Use fully qualified names; short-name resolution depends on host configuration.
- Each user, root included, has a separate image store and registry login.
- Tags move, digests do not.

> [!TIP] `skopeo inspect docker://docker.io/library/nginx:1.27-alpine` shows the digest and platforms of a remote image without downloading its layers.
== quiz
? You built an image as your user, then `sudo podman run` says it is not known. Why?
+ Root and your user have separate image stores
- Images must be pushed to a registry before any run
- sudo removes the tag from images built without root
- The build cache is only committed when you log out
= Podman has no shared daemon; storage belongs to the user.
? Which reference always yields the same content?
+ quay.io/acme/api@sha256:9a1b...
- quay.io/acme/api:latest
- quay.io/acme/api:1.4.0-release
- quay.io/acme/api with no tag
= A digest is derived from the manifest content itself.
? A password is copied into a build step and removed in the next one. What is true?
+ It remains retrievable from the earlier layer
- It is erased because later layers overwrite it
- It is encrypted with the key of the registry
- It is dropped when the image is pushed out
= Layers are immutable; deletion only hides the file in upper layers.
? What decides where `podman push team/app:1` without a registry host would go?
+ The name is incomplete, so give the registry host explicitly
- The registry that the base image was pulled from earlier
- The last registry that podman login authenticated against
- A default registry that is compiled into the OCI format
= Logins and base images do not set a push destination.
? A push fails with authentication required although you just logged in. What should you compare?
+ The user and registry host used for login and for push
- The number of layers and the registry's storage quota
- The image platform and the host's kernel release
- The tag name and the digest written to the digest file
= Credentials are stored per user and per registry host.

@@ podman-containers-zero-hero-m02-podman-rootless-containers
summary: Run containers as an unprivileged user and understand subordinate IDs, volume ownership and low ports.
minutes: 35
== overview
Rootless Podman runs containers entirely under a normal user account. There is no root daemon to talk to and no privileged socket to leak. Inside the container a process may be UID 0, yet on the host it is only your own user.

That changes the outcome of a container escape: the attacker lands with one user's rights instead of the whole machine. It also lets people run containers on shared build hosts without handing out root.

The price is that some things need the host's cooperation. Ports below 1024 cannot be bound by default, resource limits depend on cgroup delegation, and files written into mounted directories may appear to be owned by strange high numbers.

Use rootful containers where the workload truly needs host privileges, such as manipulating host networking or devices. Do not switch to root merely because a permission error is confusing; the confusion is almost always UID mapping.
== how
Rootless containers run inside a user namespace. Ranges in `/etc/subuid` and `/etc/subgid` give your account a block of extra IDs, and the setuid helpers `newuidmap` and `newgidmap` install the mapping. Container UID 0 maps to your UID; container UID 1 and upward map into your subordinate range.

So a process running as UID 999 in the container owns files on the host as `subuid_start + 998`. Images and containers are stored under `~/.local/share/containers/storage`. Networking uses `pasta` by default in Podman 5 and later, which moves packets in user space without root.

`podman unshare` runs a command inside the same user namespace, which is how you fix ownership without sudo.

| Container UID | Host UID (user 1000, range from 100000) |
|---|---|
| 0 | 1000 |
| 1 | 100000 |
| 999 | 100998 |

> [!GOTCHA] Changing `/etc/subuid` does not affect containers that already exist. Run `podman system migrate` afterwards, which stops running containers so they pick up the new mapping.
== diagram map | What a rootless container relies on | Your user account
User namespace :: makes container root equal to your UID
subuid and subgid :: extra IDs for the other container users
pasta :: user-space networking without privileges
Delegated cgroups :: allow memory and CPU limits
Home storage :: images and layers under your home directory
== walkthrough
Look at the mapping, run a web server on a high port, then work out who owns a file that a non-root container user writes to a host directory.
== example Read your ID mapping
```bash
$ id -u
1000
$ grep "^$USER:" /etc/subuid
devops:100000:65536
$ podman unshare cat /proc/self/uid_map
         0       1000          1
         1     100000      65536
```
== example Run a server and see the host-side process owner
```bash
$ podman run -d --name web -p 8080:80 docker.io/library/nginx:1.27-alpine
3c9a7e...
$ curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8080
200
$ podman top web user huser
USER        HUSER
root        1000
nginx       100100
...
```
== example Give a container user ownership of a host directory
`:Z` relabels the directory for SELinux; `podman unshare chown` uses container-side IDs.
```bash
$ mkdir data
$ podman unshare chown 999:999 data
$ ls -ldn data
drwxr-xr-x. 2 100998 100998 6 ... data
$ podman run --rm --user 999:999 -v ./data:/data:Z docker.io/library/alpine:3.20 touch /data/ok
$ podman unshare ls -ln data
-rw-r--r--. 1 999 999 0 ... ok
```
== fail Error: rootlessport cannot expose privileged port 80
cause: Unprivileged processes cannot bind ports below the kernel's `ip_unprivileged_port_start`, 1024 by default. The exact wording depends on the network backend in use.
fix: Publish a high port and put a proxy or firewall redirect in front, or have an administrator lower `net.ipv4.ip_unprivileged_port_start`.
check: sysctl net.ipv4.ip_unprivileged_port_start
```output
net.ipv4.ip_unprivileged_port_start = 1024
```
== fail ERRO cannot find UID/GID for user devops: no subuid ranges found
cause: The account has no line in `/etc/subuid` and `/etc/subgid`, common for accounts created by a directory service or by hand.
fix: As root, add a range with `usermod --add-subuids 100000-165535 --add-subgids 100000-165535 devops`, then run `podman system migrate` as that user.
check: grep devops /etc/subuid /etc/subgid
```output
```
== fail Permission denied writing to a bind-mounted directory
cause: The container process maps to a subordinate UID that does not own the host directory, or SELinux blocks access because the label is wrong.
fix: Set ownership with `podman unshare chown`, or use `--userns=keep-id` so your UID is the same inside, and add `:Z` on SELinux hosts.
check: podman unshare ls -lnd data
```output
drwxr-xr-x. 2 0 0 6 ... data
```
== practice
Run `docker.io/library/postgres:16` rootless with a password set through an environment variable and a host directory mounted at `/var/lib/postgresql/data`. Find the numeric owner of the files on the host and explain it from your subuid range. Then remove the container and delete the directory without sudo, using `podman unshare`. Success is both the arithmetic matching and the directory gone.
== real
Rootless Podman is common on developer laptops, CI runners and single-host services run by a dedicated service account per application, which isolates applications from each other by ordinary user permissions. Teams provision subuid ranges with configuration management and check them when onboarding directory users. The limits show up with NFS home directories, which cannot hold the sub-UID ownership rootless storage needs, so storage is moved to a local disk.
== takeaways
- Container root in rootless mode is your own user on the host.
- Other container UIDs come from the subuid range, which explains large file owner numbers.
- `podman unshare` lets you inspect and fix that ownership without sudo.
- Low ports and resource limits need host configuration.

> [!TIP] `--userns=keep-id` is the quickest fix for developer mounts: files created by the container stay owned by you.
== quiz
? A file written by container UID 999 shows host owner 100998. What explains it?
+ The UID was mapped into the user's subordinate ID range
- The filesystem corrupted the ownership while the file was flushed
- Podman assigns a random owner to protect files on the host
- The image declares 100998 as the user in its configuration
= Container UID 1 maps to the range start, so 999 lands at start plus 998.
? Why can rootless Podman not publish port 80 on a default system?
+ Unprivileged users may only bind ports from 1024 upwards
- Port 80 is reserved by the pasta process for management
- Images are not allowed to declare EXPOSE values below 1024
- The user namespace removes all networking from containers
= It is a kernel limit on unprivileged binds, adjustable by sysctl.
? How do you remove files owned by subordinate UIDs without sudo?
+ Run the removal inside podman unshare
- Change the files to mode 777 first as yourself
- Delete the container, which deletes bind mounts
- Run podman system prune with the force option
= Inside the user namespace you hold root over your mapped range.
? A newly created account cannot run rootless containers, reporting no subuid ranges. What is missing?
+ Entries in /etc/subuid and /etc/subgid for the account
- A Podman daemon that was started for that account
- Membership in the root group and a new login session
- A registry login stored in the account's home directory
= The ranges give the user namespace its extra IDs.
? Compared with a rootful container, what is gained if the process escapes?
+ The attacker holds only the unprivileged user's rights
- The attacker cannot reach the network from the host
- The escape becomes impossible in a user namespace
- The files of that user are protected from reading
= Rootless limits the blast radius; it does not prevent escapes or protect that user's data.

@@ podman-containers-zero-hero-m03-pods-systemd-units-and-quadlet
summary: Group containers into pods and run them as real systemd services with Quadlet files.
minutes: 40
== overview
A container started with `podman run -d` is not a service. Nothing restarts it after a reboot, orders it after its database or collects its logs in a standard place. Podman has no daemon to do this, and deliberately leaves the job to systemd.

Quadlet is the way to express that. You write a small `.container`, `.pod`, `.volume` or `.network` file, and a systemd generator turns it into a normal service. It replaces `podman generate systemd`, which is deprecated.

Pods come from Kubernetes: a set of containers sharing a network namespace, so they reach each other on `localhost` and publish ports once, at pod level. Use one when two processes are tightly coupled, such as an application and its local proxy.

Do not put unrelated services into one pod; they can no longer publish the same port or be restarted as cleanly. And if you need scheduling across several machines, that is Kubernetes, not Quadlet.
== how
Quadlet reads files from `~/.config/containers/systemd/` for rootless users and `/etc/containers/systemd/` for root. On `systemctl daemon-reload` it generates units. `web.container` becomes `web.service`; `data.volume` becomes `data-volume.service`; `app.pod` becomes `app-pod.service`. A `.container` file joins a pod with `Pod=app.pod`.

The generated files are temporary, so you never edit them. You do not `systemctl enable` them either: an `[Install]` section in the Quadlet file is applied by the generator at each reload.

For rootless services to start at boot without a login, the user needs lingering enabled with `loginctl enable-linger`.

| Quadlet key | Meaning |
|---|---|
| Image= | image to run |
| PublishPort= | host to container port |
| Volume= | named volume or host path |
| Pod= | join a .pod unit |
| AutoUpdate=registry | allow podman auto-update |

> [!GOTCHA] A syntax error or unknown key means no unit is generated at all, and `systemctl` only says the service is not found. Run the generator in dry-run mode to see the reason.
== diagram flow | From a file to a running service
.container file :: your declaration in the systemd directory
daemon-reload :: the Quadlet generator reads it
Generated unit :: an ordinary .service with podman run inside
systemctl start :: systemd pulls, runs and supervises
journalctl :: container output lands in the journal
== walkthrough
Declare a pod with a web server and a named volume, start it as a user service, and make it survive logout.
== example The three Quadlet files
Put them in `~/.config/containers/systemd/`; the separators show file names.
```ini
# app.pod
[Pod]
PublishPort=8080:80

# web.container
[Container]
Image=docker.io/library/nginx:1.27-alpine
Pod=app.pod
Volume=html.volume:/usr/share/nginx/html

[Service]
Restart=always

[Install]
WantedBy=default.target

# html.volume
[Volume]
```
== example Generate, start and verify
```bash
$ systemctl --user daemon-reload
$ systemctl --user start web.service
$ systemctl --user is-active web.service app-pod.service
active
active
$ podman ps --format '{{.Names}} {{.PodName}}'
systemd-app-infra systemd-app
systemd-web systemd-app
$ loginctl enable-linger $USER
```
== example See exactly what Quadlet produced
```bash
$ /usr/libexec/podman/quadlet -dryrun -user 2>&1 | grep -E '^---|^ExecStart=' | head -4
---web.service---
ExecStart=/usr/bin/podman run --name systemd-%N ... --pod systemd-app ...
...
```
== fail Failed to start web.service: Unit web.service not found.
cause: The generator produced nothing: the file is in the wrong directory, `daemon-reload` was not run, or a key is invalid.
fix: Check the path, reload, and run the dry run to see the parser message.
check: /usr/libexec/podman/quadlet -dryrun -user
```output
quadlet-generator[...]: converting "web.container": unsupported key 'PublishPorts' in group 'Container' in ...
```
== fail Service stops when you log out of SSH
cause: The user's systemd instance ends with the last session because lingering is off.
fix: `loginctl enable-linger USER`, then start the service again.
check: loginctl show-user $USER --property=Linger
```output
Linger=no
```
== fail Unit times out while starting on first boot
cause: The image is pulled during service start and takes longer than systemd's default start timeout.
fix: Set `TimeoutStartSec=300` in `[Service]`, or pre-pull the image.
check: journalctl --user -u web.service -n 5 --no-pager
```output
... web.service: start operation timed out. Terminating.
```
== practice
Add a second container to the pod, an Alpine loop that requests `http://localhost/` every few seconds, as its own `.container` file with `Exec=`. Verify its successful requests in `journalctl --user`. Then kill the nginx container with `podman kill systemd-web` and confirm systemd starts it again. Success is a new container ID and uninterrupted log entries after a brief gap.
== real
Quadlet suits appliances, edge boxes and internal tools where one host is enough: the files live in Git, are copied by configuration management, and operators use the same `systemctl` and `journalctl` as for any service. With `AutoUpdate=registry` and the `podman-auto-update.timer`, hosts pull new images for a moving tag and roll back if the unit fails to start; teams that need controlled releases pin digests instead and change the file.
== takeaways
- Systemd, not a Podman daemon, supervises long-running containers.
- Quadlet files are the source; generated units are never edited or enabled by hand.
- Containers in a pod share localhost and publish ports on the pod.
- Rootless services need lingering to start at boot.

> [!TIP] Keep each application's Quadlet files in one subdirectory of `containers/systemd/`; the generator searches subdirectories, and removal is then a single folder.
== quiz
? Where should a published port be declared for containers in a pod?
+ On the pod, since its containers share one network namespace
- On every container that listens inside the shared pod
- On the first container listed in the systemd unit order
- In the volume unit that the web container depends on
= Networking belongs to the pod's infra container.
? After editing web.container, what makes the change take effect?
+ systemctl daemon-reload followed by a restart of the service
- systemctl enable on the service so the generator reruns
- podman generate systemd to rewrite the unit from scratch
- Editing the generated unit under the runtime directory too
= The generator runs on reload; the restart creates a new container.
? systemctl says a Quadlet service does not exist. What is the most useful check?
+ Run the Quadlet generator in dry-run mode to read its errors
- Inspect the registry to see that the image tag is published
- Restart the podman socket so it can register the new unit
- Raise the start timeout of the service to five minutes
= An invalid file yields no unit; the dry run explains why.
? A rootless service is gone after reboot until the user logs in. What is missing?
+ Lingering for that user
- A PublishPort entry
- A named volume unit
- The --replace option
= Without lingering no user manager starts at boot.
? What is the unit name generated from data.volume?
+ data-volume.service
- data.volume.service
- volume-data.service
- systemd-data.volume
= Quadlet appends the type to the file's base name.

@@ podman-containers-zero-hero-m04-containerd-architecture
summary: Compare containerd's daemon design with Podman's fork and exec model and learn what each means on a host that has both.
minutes: 30
== overview
Sooner or later you log in to a machine that runs containers and `podman ps` shows nothing. It is probably a Kubernetes node or a Docker host, where containerd is in charge. Knowing how containerd differs from Podman tells you which tool can see what.

containerd is a long-running daemon with a gRPC API. Clients ask it to pull images and run containers, and it keeps the state. Podman is a program you execute: it does the work itself, starts a small monitor per container and exits. Both end at an OCI runtime such as `runc` or `crun`, using the same image format.

Choose containerd where another system needs a stable runtime API, above all the kubelet. Choose Podman for people and systemd working on one host. Do not expect them to manage each other's containers: they have separate storage and separate state, even when the images are identical.
== how
In containerd, the daemon holds a content store, snapshots and a metadata database under `/var/lib/containerd`. For each pod or container it starts a `containerd-shim-runc-v2`, which parents the process. Objects are divided into namespaces, `k8s.io` for Kubernetes.

In Podman, the command opens its own database and `containers/storage` under `/var/lib/containers` (root) or the user's home. It launches `conmon` for each container. `conmon` calls the OCI runtime, keeps the terminal and logs, and records the exit code after `podman` has gone.

Podman can offer an API through `podman.socket`, activated on demand, for tools that expect a Docker-style endpoint. That socket does not implement CRI.

| Aspect | containerd | Podman |
|---|---|---|
| long-running daemon | yes | no |
| per-container monitor | shim | conmon |
| speaks CRI | yes | no |
| typical client | kubelet, nerdctl, Docker | shell, systemd |

> [!GOTCHA] An image pulled with Podman is not available to containerd on the same host, and the reverse. Each keeps its own copy, so disk usage doubles and "it is already pulled" may be true for only one of them.
== diagram layers | Two stacks over one kernel
Client :: kubelet or nerdctl on one side, a shell or systemd on the other
Engine :: containerd daemon, or the podman process itself
Monitor :: containerd shim, or conmon
OCI runtime :: runc or crun creates the container
Linux kernel :: namespaces and cgroups shared by both
== walkthrough
On a host with both installed, identify which engine owns a process and move an image from one store to the other.
== example Ask each engine what it runs
```bash
$ sudo podman ps --format '{{.Names}}'
cache
$ sudo ctr -n k8s.io tasks ls | head -3
TASK                  PID     STATUS
7b1e9c0d4a2f...       2210    RUNNING
9a3f5e7c1b8d...       2388    RUNNING
```
== example Identify the owner of a process from its parent
```bash
$ ps -eo pid,ppid,comm | egrep 'conmon|containerd-shim|redis-server|etcd'
   1904       1 conmon
   1906    1904 redis-server
   2101       1 containerd-shim
   2210    2101 etcd
```
== example Copy an image between the stores
Save an archive with Podman and import it into containerd.
```bash
$ sudo podman save -o redis.tar docker.io/library/redis:7-alpine
$ sudo ctr -n k8s.io images import redis.tar
docker.io/library/redis:7-alpine    saved
...
$ sudo crictl images | grep redis
docker.io/library/redis    7-alpine    1f2e3d4c5b6a7    15.3MB
```
== fail podman ps is empty on a Kubernetes node
cause: The pods are managed by containerd (or CRI-O) through CRI; Podman has its own database and knows nothing about them.
fix: Use `crictl pods` and `crictl ps` for Kubernetes workloads.
check: kubectl get node "$(hostname)" -o jsonpath='{.status.nodeInfo.containerRuntimeVersion}'
```output
containerd://2.1.4
```
== fail Error: unable to connect to Podman socket
cause: A remote-style client (`podman --remote`, or a Docker-compatible tool) expects the API socket, which is not running because Podman does not start one by default.
fix: Enable it with `systemctl --user enable --now podman.socket` and point the client at that socket.
check: systemctl --user is-active podman.socket
```output
inactive
```
== fail Image pulled with Podman is pulled again by the pod
cause: The kubelet asks containerd, whose store does not contain Podman's images.
fix: Push the image to a registry the node can reach, or import the saved archive into `k8s.io` and use a pull policy that does not force a download.
check: sudo crictl images | grep -c redis
```output
0
```
== practice
Install both engines on a lab VM. Start one nginx with Podman and one with `ctr`. Using only `ps`, `/proc/PID/cgroup` and the engines' list commands, write down for each nginx its parent process, its storage directory and the command that stops it. Then restart containerd and note that neither container stops, and explain why for each.
== real
Mixed estates are normal: Kubernetes nodes on containerd, build hosts and standalone services on Podman. Operations teams standardise on images and registries, which travel between both, and keep separate runbooks for runtime commands. A common mistake is installing Podman or Docker on a cluster node for debugging and running workloads the scheduler cannot see, which quietly consume the memory it believes is free.
== takeaways
- containerd is a service with an API; Podman is a command that leaves conmon behind.
- Each has its own storage and container state.
- Only containerd (not Podman) serves the kubelet's CRI calls.
- The parent process name tells you which engine owns a container.

> [!TIP] On an unfamiliar host, `ps -ef --forest` is the fastest answer to "what is running these containers": look for conmon or containerd-shim above the workload.
== quiz
? Which process remains as the parent of a Podman container after podman run -d returns?
+ conmon
- podmand
- containerd-shim-runc-v2
- The OCI runtime itself
= Podman has no daemon; conmon monitors each container.
? A kubelet needs a runtime on a new node. Why is Podman not an option?
+ It does not implement the CRI gRPC service
- It cannot run images that are built to OCI
- It requires a user to stay logged in always
- It lacks support for runc on Linux hosts
= The kubelet talks CRI; containerd and CRI-O provide it.
? Both engines hold the same image on one host. What is true about disk?
+ Each stores its own copy
- They share one layer cache
- The second copy is a symlink
- Only the manifest is doubled
= Their storage directories and databases are independent.
? How do you move an image from Podman to containerd without a registry?
+ podman save to an archive, then ctr images import
- Copy the overlay directories between the two roots
- podman tag it with the k8s.io prefix to expose it
- Restart containerd so it scans Podman's storage
= The archive is the portable interchange format.
? Why is running Podman workloads on a Kubernetes worker a problem?
+ The scheduler does not account for their resource use
- The kubelet deletes every image Podman has stored
- conmon and the shim cannot exist on one kernel
- Pod IP addresses are reassigned to those containers
= Kubernetes only knows about pods it manages.

@@ podman-containers-zero-hero-m05-cri-and-kubernetes-runtime
summary: Move a workload between Podman and Kubernetes with kube YAML and see where CRI-O fits as the cluster runtime.
minutes: 35
== overview
Podman is not a Kubernetes runtime. The kubelet needs a CRI implementation, and the one that grew from the same family of libraries as Podman is CRI-O, a runtime built only to serve Kubernetes. It shares image and storage code with Podman, plus `conmon` as the monitor.

What Podman offers Kubernetes users is a shared description. `podman kube generate` writes YAML from running containers and pods, and `podman kube play` runs such YAML locally. A developer can test a pod definition on a laptop without a cluster, and an operator can take a service prototyped with `podman run` into a manifest.

The match is partial. Podman runs a single host with no scheduler, service discovery across nodes or controllers that keep replicas alive. Treat generated YAML as a first draft to be reviewed, and do not use local success as proof that the manifest is correct for a cluster with admission policies.
== how
CRI-O listens on `/var/run/crio/crio.sock`, reads `/etc/crio/crio.conf` and files in `crio.conf.d/`, and follows the Kubernetes minor version: CRI-O 1.33 is meant for Kubernetes 1.33.

`podman kube play` creates one Podman pod for each Pod (or Deployment) in the file. ConfigMaps and PersistentVolumeClaims given in the YAML become files and named volumes. Services and Ingresses are not implemented; publish ports with `hostPort` in the spec or `--publish` on the command line.

`podman kube down` removes what the same file created. Named volumes are kept unless `--force` is given.

| Task | Command |
|---|---|
| containers to YAML | podman kube generate |
| run YAML locally | podman kube play |
| remove it | podman kube down |
| inspect a CRI-O node | crictl ps |

> [!GOTCHA] Generated YAML carries details of your machine, such as host paths and host ports. Applied to a cluster unchanged, a hostPath points at a directory that does not exist on the node.
== diagram map | Shared pieces | containers libraries
Podman :: developer and single-host engine
CRI-O :: CRI runtime for Kubernetes nodes
Buildah :: image building library and tool
Skopeo :: copies and inspects images in registries
conmon :: per-container monitor used by Podman and CRI-O
== walkthrough
Start a pod by hand, export it, tidy the manifest and replay it.
== example Build a pod and export it
```bash
$ podman pod create --name shop -p 8080:80
8d4f...
$ podman run -d --pod shop --name web docker.io/library/nginx:1.27-alpine
51ab...
$ podman kube generate shop -f shop.yaml
$ grep -E 'kind:|name:|hostPort' shop.yaml
kind: Pod
  name: shop
    name: web
    - containerPort: 80
      hostPort: 8080
```
== example Replay the manifest
```bash
$ podman pod rm -f shop
8d4f...
$ podman kube play shop.yaml
Pod:
c2e8...
Container:
a90d...
$ curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8080
200
```
== example Add resource limits and a probe before sending it to a cluster
```yaml
apiVersion: v1
kind: Pod
metadata:
  name: shop
spec:
  containers:
    - name: web
      image: docker.io/library/nginx:1.27-alpine
      ports:
        - containerPort: 80
      resources:
        requests: {cpu: 100m, memory: 64Mi}
        limits: {memory: 128Mi}
      readinessProbe:
        httpGet: {path: /, port: 80}
```
```output
$ kubectl apply --dry-run=server -f shop.yaml
pod/shop created (server dry run)
```
== fail Error: adding pod to state: name "shop" is in use: pod already exists
cause: `kube play` was run again while the pod from the previous run still exists.
fix: Run `podman kube down shop.yaml` first, or use `podman kube play --replace shop.yaml`.
check: podman pod ls --format '{{.Name}} {{.Status}}'
```output
shop Running
```
== fail Image pulls fail in the cluster for localhost/shop-web:latest
cause: The manifest references an image that exists only in your local Podman store.
fix: Push the image to a registry the nodes can reach and change the `image` field, preferably to a digest.
check: grep 'image:' shop.yaml
```output
      image: localhost/shop-web:latest
```
== fail CRI-O node stays NotReady after a Kubernetes upgrade
cause: The kubelet was upgraded but CRI-O was left on an older minor version, or the service failed to start with its old configuration.
fix: Install the CRI-O minor version matching the kubelet and read the service log.
check: crictl version
```output
Version:  0.1.0
RuntimeName:  cri-o
RuntimeVersion:  1.31.4
RuntimeApiVersion:  v1
```
== practice
Create a pod with an nginx container and a named volume, generate YAML that includes the claim, remove everything, and replay it. Confirm a file you wrote into the volume is still there after `podman kube down` (without `--force`) and a second `kube play`. Then remove the `hostPort` and check the manifest with `kubectl apply --dry-run=client -f`.
== real
Developers use `kube play` to run multi-container stacks locally in the same shape as production, and some teams run `.kube` Quadlet units on edge devices so that one manifest format covers both edge and cluster. The reviewed manifest in Git is the source of truth; regenerating it from a laptop would overwrite probes, limits and security settings that were added by hand.
== takeaways
- CRI-O is the Kubernetes runtime of this family; Podman is not a CRI runtime.
- kube generate gives a draft, not a production manifest.
- kube play covers pods, deployments, volumes and ConfigMaps, not cluster networking objects.
- Match CRI-O's minor version to the cluster's.

> [!TIP] `podman kube play --replace` makes the local edit and retry loop one command.
== quiz
? Which component lets a kubelet use the same image and storage libraries as Podman?
+ CRI-O
- Buildah
- Skopeo
- conmon
= CRI-O is the CRI implementation; the others build, copy and monitor.
? A generated manifest works with kube play but not in the cluster, with a missing directory error. Why?
+ It contains a hostPath from your machine
- Clusters cannot run pods made by Podman
- The API server ignores the volumes field
- kube play uses a newer image tag format
= Host paths are local to where the manifest was generated.
? What happens to named volumes on podman kube down without --force?
+ They are kept
- They are erased
- They are renamed
- They are exported
= Data removal requires the explicit force option.
? Which object in a manifest has no effect under kube play?
+ Service
- Pod
- ConfigMap
- PersistentVolumeClaim
= Podman does not implement cluster service networking.
? What should you do before applying generated YAML to production?
+ Add limits, probes and a registry image reference
- Rename the pod to begin with the systemd prefix
- Convert the file to the Containerfile format first
- Copy the local overlay store to every worker node
= Generated output lacks operational settings and may reference local images.

@@ podman-containers-zero-hero-m06-networking-and-volumes
summary: Connect containers by name, publish only what you mean to, and keep data in volumes with correct SELinux labels.
minutes: 35
== overview
A container gets its own network namespace and a throwaway filesystem. Networking decides who can reach it; volumes decide what outlives it. Most single-host incidents with containers are one of these two: a service that cannot resolve its database, or data that vanished with a recreated container.

Podman offers user-defined networks with built-in name resolution, and named volumes it manages for you, alongside bind mounts of host directories. Use named volumes for data the container owns, and bind mounts for files you edit or back up from the host.

Publishing a port is opening a door. `-p 5432:5432` listens on all addresses, which is rarely what you want for a database; bind to `127.0.0.1` or publish nothing and let the application reach it over a shared network. These features stop at one host: there is no multi-node overlay network here.
== how
Rootful Podman uses `netavark` to create bridges and firewall rules, with `aardvark-dns` answering container names on user-defined networks. The default network named `podman` has DNS disabled, so containers on it cannot find each other by name.

A rootless container without a named network uses `pasta`, which connects it to the host's network in user space. With `--network mynet`, rootless containers get a bridge with DNS inside the user's own network namespace.

A named volume is a directory under the storage root (`volumes/NAME/_data`). When an empty volume is first mounted, the image's files at that path are copied into it. Bind mounts copy nothing and hide whatever the image had there.

| Mount option | Effect |
|---|---|
| :Z | private SELinux label for one container |
| :z | shared label for several containers |
| :ro | read only |
| :U | chown the source to the container user |

> [!GOTCHA] `:Z` relabels the host directory recursively. Using it on a home directory or a system path such as `/etc` can lock other services and your own login out of those files.
== diagram flow | A request reaching a database through an application
Client :: connects to the published host port
web container :: listens on the shared network
DNS :: aardvark-dns resolves the name db
db container :: reachable on the network, not published
Named volume :: holds the database files
== walkthrough
Create a network, run a database that publishes nothing, reach it by name, and then recreate it without losing data.
== example Put two containers on one network
```bash
$ podman network create backend
backend
$ podman run -d --name db --network backend -e POSTGRES_PASSWORD=labonly -v pgdata:/var/lib/postgresql/data docker.io/library/postgres:16
7aa1...
$ podman run --rm --network backend docker.io/library/postgres:16 pg_isready -h db
db:5432 - accepting connections
```
== example Data survives recreating the container
```bash
$ podman exec db psql -U postgres -c 'create table t(id int); insert into t values (1);'
CREATE TABLE
INSERT 0 1
$ podman rm -f db
db
$ podman run -d --name db --network backend -e POSTGRES_PASSWORD=labonly -v pgdata:/var/lib/postgresql/data docker.io/library/postgres:16
c4d9...
$ podman exec db psql -U postgres -tAc 'select count(*) from t'
1
```
== example Publish on loopback only and inspect the volume
```bash
$ podman run -d --name web -p 127.0.0.1:8080:80 docker.io/library/nginx:1.27-alpine
9f0e...
$ podman port web
80/tcp -> 127.0.0.1:8080
$ podman volume inspect pgdata --format '{{.Mountpoint}}'
/home/devops/.local/share/containers/storage/volumes/pgdata/_data
```
== fail could not translate host name "db" to address
cause: Both containers are on the default network, which has no name resolution, or they are on different networks.
fix: Create a network and start both containers with `--network` naming it, or connect an existing one with `podman network connect`.
check: podman inspect db --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}'
```output
podman
```
== fail Permission denied reading a mounted directory although file modes allow it
cause: SELinux denies the container's domain access to files labelled for the host.
fix: Add `:Z` (or `:z` for shared content) to a dedicated directory. Do not disable SELinux.
check: ls -dZ ./site
```output
unconfined_u:object_r:user_home_t:s0 ./site
```
== fail Error: rootlessport listen tcp 0.0.0.0:8080: bind: address already in use
cause: Another process or container already listens on that host port.
fix: Stop it or publish a different host port.
check: ss -ltnp 'sport = :8080'
```output
State  Recv-Q Send-Q Local Address:Port ... Process
LISTEN 0      4096         *:8080           users:(("rootlessport",pid=8123,fd=10))
```
== practice
Back up `pgdata` with `podman volume export pgdata -o pgdata.tar` while the database is stopped, delete the volume, create it again, import the archive with `podman volume import`, and start the database. Success is your table returning the same row count. Then try the same with the database running and write down why that archive cannot be trusted.
== real
On single hosts, teams declare networks and volumes as Quadlet files next to the containers, publish only the reverse proxy and keep databases unpublished. Volumes are backed up with the database's own dump tools, not by copying live files, and restores are rehearsed. `podman system prune --volumes` is treated with care on such hosts, since it removes unused volumes, including the one belonging to a service that happens to be stopped and removed.
== takeaways
- Name resolution needs a user-defined network; the default one has none.
- Publish on a specific address, or not at all.
- Named volumes persist and are seeded from the image when empty; bind mounts hide image content.
- Use :Z or :z for SELinux, on dedicated directories only.

> [!TIP] `podman run --rm --network backend docker.io/library/alpine:3.20 nslookup db` separates a DNS problem from a database problem in one command.
== quiz
? Two containers on the default network cannot reach each other by name. Why?
+ The default network has no DNS
- Rootless mode blocks all local traffic
- Names resolve only for published ports
- Postgres refuses connections by name
= A user-defined network provides aardvark-dns resolution.
? You want a database reachable by the app but not from the LAN. What is the best option?
+ Share a network and publish no port
- Publish the port and rely on the password
- Use host networking for both containers
- Mount the database socket with option :ro
= Containers on one network talk without any published port.
? What happens when an empty named volume is mounted over a directory with image files?
+ The image files are copied into the volume
- The files are hidden until the volume fills
- The mount fails until the volume is formatted
- The files are moved out and lost on restart
= First use of an empty volume seeds it; bind mounts do not.
? Which option suits a directory read by two containers on an SELinux host?
+ :z
- :Z
- :U
- :ro
= Lowercase z applies a shared label; uppercase Z is private to one.
? Why is copying a running database's volume a poor backup?
+ Files may be captured in an inconsistent state
- Volume files are encrypted while in use
- The copy loses the SELinux context only
- Podman locks the volume and returns zeros
= Use the database's dump or stop it before copying.

@@ podman-containers-zero-hero-m07-security-profiles-and-seccomp
summary: Tighten a Podman container with capabilities, seccomp, SELinux and a read-only filesystem, and diagnose what each one blocks.
minutes: 35
== overview
Podman starts containers with a reduced set of privileges: a short list of capabilities, a default seccomp filter, and on SELinux systems a confined process label. Unlike a Kubernetes pod with no settings, you get the seccomp filter without asking.

The defaults are written to suit most images, so most services can be tightened much further. A web server needs no capabilities beyond binding its port and dropping to its user, and no writable root filesystem beyond a few temporary paths.

Each restriction removes a tool from an attacker who gains code execution inside. None of them turns the shared kernel into a hard boundary between hostile tenants.

Avoid `--privileged`. It grants all capabilities, disables seccomp and label confinement and exposes host devices. When an application fails, find the single permission it needs; the wrong habit is discovering that privileged "fixes it" and leaving it there.
== how
The defaults come from `containers.conf`, and the seccomp profile from `/usr/share/containers/seccomp.json`. You override per container: `--cap-drop`, `--cap-add`, `--security-opt seccomp=FILE`, `--security-opt no-new-privileges`, `--read-only`.

The kernel checks layers independently, so a call must pass seccomp, then the capability check, then SELinux. Failures look similar; the audit log separates them, since SELinux records `AVC` entries.

`--read-only` mounts the image filesystem read only; Podman by default still provides writable tmpfs at `/run`, `/tmp` and `/var/tmp` (`--read-only-tmpfs`).

| Option | Removes |
|---|---|
| --cap-drop=all | privileged kernel operations |
| seccomp profile | unneeded system calls |
| no-new-privileges | privilege gain through setuid files |
| --read-only | changes to the image filesystem |
| --pids-limit | fork bombs |

> [!GOTCHA] `--security-opt label=disable` silences SELinux denials for the container, so a volume that "needed" it really needed `:Z`. The option removes protection from everything else the container touches.
== diagram layers | Checks on a privileged operation
seccomp :: is this system call allowed
Capability :: does the process hold the needed right
SELinux :: may this label touch that object
File permissions :: ordinary owner and mode bits
== walkthrough
Read the default capability set, strip an nginx down to what it needs, and write a seccomp rule that blocks one call to see how it looks from inside.
== example Look at the defaults
```bash
$ podman run --rm docker.io/library/alpine:3.20 grep -E 'CapEff|Seccomp:' /proc/self/status
CapEff:	00000000800405fb
Seccomp:	2
$ podman inspect --format '{{.EffectiveCaps}}' web
[CAP_CHOWN CAP_DAC_OVERRIDE CAP_FOWNER CAP_FSETID CAP_KILL CAP_NET_BIND_SERVICE CAP_SETFCAP CAP_SETGID CAP_SETPCAP CAP_SETUID CAP_SYS_CHROOT]
```
== example Run nginx with only what it needs
```bash
$ podman run -d --name hard -p 8080:80 --read-only --tmpfs /var/cache/nginx \
    --cap-drop=all --cap-add=CHOWN,SETUID,SETGID,NET_BIND_SERVICE \
    --security-opt no-new-privileges --pids-limit=100 docker.io/library/nginx:1.27-alpine
b7c2...
$ curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8080
200
$ podman exec hard touch /etc/x
touch: /etc/x: Read-only file system
```
== example Block one system call
Start from a copy of the default profile in real use; this minimal file only shows the syntax.
```json
{
  "defaultAction": "SCMP_ACT_ALLOW",
  "syscalls": [
    { "names": ["mkdir", "mkdirat"], "action": "SCMP_ACT_ERRNO" }
  ]
}
```
```output
$ podman run --rm --security-opt seccomp=nomkdir.json docker.io/library/alpine:3.20 mkdir /tmp/a
mkdir: can't create directory '/tmp/a': Operation not permitted
```
== fail nginx exits with chown("/var/cache/nginx/client_temp", 101) failed (1: Operation not permitted)
cause: All capabilities were dropped, including CHOWN, which the image's start-up needs.
fix: Add back the specific capability, or use an unprivileged image variant that needs none.
check: podman logs hard | grep -m1 'Operation not permitted'
```output
nginx: [emerg] chown("/var/cache/nginx/client_temp", 101) failed (1: Operation not permitted)
```
== fail Application fails with Read-only file system
cause: It writes to a path that is neither a volume nor one of the tmpfs mounts.
fix: Mount a tmpfs or volume at exactly that path instead of removing `--read-only`.
check: podman logs app | grep -i 'read-only'
== fail Permission denied that no file mode explains
cause: SELinux is denying the access; the denial is recorded in the host audit log.
fix: Correct the label on the mounted content with `:Z` or `:z`.
check: sudo ausearch -m avc -ts recent
```output
type=AVC msg=audit(...): avc:  denied  { read } for  pid=4411 comm="nginx" name="index.html" ... scontext=system_u:system_r:container_t:s0:c12,c88 tcontext=unconfined_u:object_r:user_home_t:s0 tclass=file permissive=0
```
== practice
Take an image of your choice and run it with `--cap-drop=all --read-only`. Read each failure and add one capability or tmpfs at a time until it serves requests. Record the final command and, next to each added item, the error it cured. Success is a working container where removing any single addition breaks it again.
== real
Teams encode the hardened options in Quadlet files (`DropCapability=`, `AddCapability=`, `ReadOnly=`, `NoNewPrivileges=`), so review happens in Git. Custom seccomp profiles are generated by tracing a test run, then maintained with the application, because a new library version can start using a call the profile denies. The return is greatest from dropping capabilities and running as a non-root user; hand-tuned syscall lists come last.
== takeaways
- Podman applies a seccomp filter and limited capabilities by default.
- Drop everything, then add back what a specific error demands.
- Read-only root plus targeted tmpfs keeps an intruder from altering the image.
- AVC records identify SELinux as the blocker.

> [!TIP] Add `--user` with a non-zero UID before tuning capabilities; a non-root process in the container starts with no effective capabilities at all.
== quiz
? A container fails with Operation not permitted on chown after --cap-drop=all. What is the right response?
+ Add back the CHOWN capability only
- Add --privileged until it starts
- Disable the default seccomp profile
- Turn SELinux to permissive mode
= The error names a specific right; grant only that.
? Which evidence shows that SELinux, not file modes, denied an access?
+ An AVC record in the audit log
- A non-zero exit code of the app
- A missing entry in /etc/subuid
- An empty list from podman ps
= SELinux denials are audited as AVC messages.
? What does no-new-privileges prevent?
+ Gaining rights by executing setuid programs
- Creating files anywhere in the container
- Opening any connection to the network
- Starting further child processes at all
= It blocks privilege increase across execve.
? Why keep --read-only and add a tmpfs instead of removing it?
+ Only the paths that must change become writable
- A tmpfs is stored in the image for next time
- Read-only containers refuse all volume mounts
- tmpfs data is backed up by Podman by default
= Narrow writable paths preserve the protection elsewhere.
? What does --privileged do to the seccomp filter?
+ It removes it
- It tightens it
- It logs only
- It copies it
= Privileged disables seccomp along with other confinement.

@@ podman-containers-zero-hero-m08-image-signing-and-sbom
summary: Sign images, require signatures on pull, and attach a software bill of materials you can search when a flaw is announced.
minutes: 40
== overview
A digest proves that the bytes did not change after you chose them. It does not say who built them. A signature does: it binds a digest to a key or identity, so a host can refuse images your pipeline did not produce.

A software bill of materials (SBOM) answers a different question, "what is inside?". It lists packages and versions in a standard format such as SPDX or CycloneDX. When a library flaw is announced, you search stored SBOMs instead of opening every image.

Neither makes an image safe. A signed image can be full of vulnerabilities, and an SBOM only reports what its generator detected. The value comes from enforcement and use: a policy that rejects unsigned images, and a process that queries the lists. Without those, signing is ceremony, and key handling becomes one more thing that can leak.
== how
Podman can sign with sigstore keys at push time (`--sign-by-sigstore-private-key`). The signature is stored in the registry next to the image, which requires `use-sigstore-attachments: true` for that registry in a file under `/etc/containers/registries.d/`, on both the pushing and pulling side.

Verification is configured in `/etc/containers/policy.json`. Each scope (a registry or repository) states a requirement; `sigstoreSigned` with a `keyPath` demands a valid signature. The common default `insecureAcceptAnything` accepts everything.

SBOMs are produced by tools such as Syft. `cosign attest` signs an SBOM and attaches it to the digest, so its origin can be checked too.

| File or tool | Role |
|---|---|
| policy.json | what must be true to pull |
| registries.d/*.yaml | where signatures are kept |
| skopeo generate-sigstore-key | create a key pair |
| syft | list packages in an image |

> [!GOTCHA] The policy is enforced by the tool that pulls, on that host. Signing in CI protects nothing until every consumer has a policy that requires the signature.
== diagram flow | Trust from build to run
Build :: the pipeline produces one digest
Sign :: private key signs that digest at push
SBOM :: package list generated and attested
Pull policy :: host checks the signature with the public key
Run :: only verified content starts
== walkthrough
Create a key, sign on push, require that signature, and produce a searchable package list.
== example Create a key and sign while pushing
```bash
$ skopeo generate-sigstore-key --output-prefix team
Passphrase for key team.private:
Key written to "team.private" and "team.pub"
$ printf 'docker:\n  registry.example.com:\n    use-sigstore-attachments: true\n' | sudo tee /etc/containers/registries.d/team.yaml >/dev/null
$ podman push --sign-by-sigstore-private-key ./team.private registry.example.com/team/api:1.4
...
Writing manifest to image destination
```
== example Require the signature when pulling
Put this in `/etc/containers/policy.json` on consuming hosts.
```json
{
  "default": [{ "type": "insecureAcceptAnything" }],
  "transports": {
    "docker": {
      "registry.example.com/team": [
        { "type": "sigstoreSigned", "keyPath": "/etc/pki/containers/team.pub" }
      ]
    }
  }
}
```
```output
$ podman pull registry.example.com/team/unsigned:1.0
Error: ... Source image rejected: A signature was required, but no signature exists
```
== example Generate an SBOM and search it
```bash
$ podman save -o api.tar registry.example.com/team/api:1.4
$ syft docker-archive:api.tar -o spdx-json=api.spdx.json
...
$ jq -r '.packages[] | select(.name=="openssl") | "\(.name) \(.versionInfo)"' api.spdx.json
openssl 3.3.2-r0
```
== fail Source image rejected: A signature was required, but no signature exists
cause: The image was never signed, or the host does not look for sigstore attachments because the `registries.d` entry is missing there.
fix: Confirm the push was signed and that `use-sigstore-attachments: true` covers this registry on the pulling host.
check: cat /etc/containers/registries.d/team.yaml
```output
cat: /etc/containers/registries.d/team.yaml: No such file or directory
```
== fail Source image rejected with a signature verification error
cause: The image was signed with a different key than the public key in the policy, for example after a key rotation that reached the pipeline but not the hosts.
fix: Distribute the new public key before switching the signing key; `keyPaths` can list both during the change.
check: grep -A2 sigstoreSigned /etc/containers/policy.json
== fail SBOM does not list a library you know is in the image
cause: The file was compiled from source or copied without package metadata, so the generator had nothing to identify it by.
fix: Install through a package manager or lockfile, or record the component in the build. Treat the SBOM as evidence of what was detected.
check: jq '.packages | length' api.spdx.json
```output
21
```
== practice
Run a local registry, sign one image and push a second unsigned one. Write a policy that requires your key for that repository only. Success is the signed image pulling, the unsigned one being rejected, and an unrelated public image still pulling. Then rotate: add a second key to the policy before using it to sign.
== real
Pipelines sign with keys held in a key management service, or use keyless signing tied to the CI identity, so no private key file sits on a runner. SBOMs are generated at build time for every release and loaded into a searchable store. The hard part in practice is rollout: policies start as audit of which images are unsigned, third-party images are mirrored and signed internally, and an emergency procedure exists for a lost key.
== takeaways
- Digests give integrity; signatures add origin.
- Enforcement lives in policy.json on each consumer.
- sigstore attachments must be enabled for the registry on both sides.
- An SBOM is useful when it is stored and queried, and limited to what was detected.

> [!TIP] Publish the new public key to all hosts first and switch the signing key afterwards; rotating in the other order blocks every new release.
== quiz
? What does a signature add that a digest does not?
+ Evidence of who approved the content
- Protection against vulnerable libraries
- Smaller downloads from the registry
- Encryption of the image layers
= A digest identifies bytes; a signature ties them to a key holder.
? CI signs images but hosts accept unsigned ones. What is missing?
+ A policy.json requirement on the hosts
- A second signature from the registry
- A larger key for the signing step
- An SBOM attached to every image
= Without a policy requiring signatures nothing is checked.
? A correctly signed image is rejected as having no signature. What should you check on the host?
+ The use-sigstore-attachments setting for that registry
- The number of layers recorded in the image manifest
- The subuid range of the user running the pull
- The tag immutability rule of the source repository
= Without it the client never fetches the attached signature.
? A new OpenSSL flaw is announced. How do SBOMs help?
+ They let you find which images contain the affected version
- They patch the library inside images already deployed
- They revoke the signatures of affected images automatically
- They block the registry from serving any vulnerable layer
= An SBOM is an inventory to search.
? What should happen first in a signing key rotation?
+ Distribute the new public key to verifying hosts
- Delete the old private key from the pipeline
- Re-push every existing tag without signatures
- Remove the policy until new images are signed
= Verifiers must trust the new key before anything is signed with it.

@@ podman-containers-zero-hero-m09-migration-from-docker
summary: Move scripts, Compose projects and services from Docker to Podman and handle the differences that actually break.
minutes: 35
== overview
Podman accepts most Docker commands with the same flags, and the images are the same. That makes migration look like an alias, and for interactive use it nearly is.

What differs is the architecture. There is no daemon, so nothing restarts containers after a reboot unless systemd does. The default user mode is rootless, so ownership, low ports and host paths behave differently. Short image names are not assumed to mean Docker Hub. Tools that talk to `/var/run/docker.sock` need Podman's API socket.

Migrate when you want to remove a root daemon, or follow a distribution that ships Podman. Do not migrate only for the command line if your tooling depends heavily on Docker-specific features such as Swarm, which Podman does not provide. Inventory those first; the failures that hurt are in automation, not in `run`.
== how
The `podman-docker` package provides a `docker` command that calls Podman. For API clients, `systemctl --user enable --now podman.socket` serves a Docker-compatible API at `$XDG_RUNTIME_DIR/podman/podman.sock`; set `DOCKER_HOST` to it. `podman compose` is a wrapper that runs an external provider such as `docker-compose` or `podman-compose` against Podman.

Data does not move by itself. Images can be pulled again or copied with `podman pull docker-daemon:NAME:TAG`. Volumes must be exported from Docker and imported into Podman. Running containers are recreated, preferably as Quadlet units in place of `restart: always`.

| Docker habit | Podman equivalent |
|---|---|
| restart policy kept by dockerd | Quadlet unit with Restart= |
| /var/run/docker.sock | podman.socket |
| docker group | rootless per user |
| Swarm | not provided |

> [!GOTCHA] `--restart=always` on a rootless container does not by itself bring it back after a reboot. Use a Quadlet unit and enable lingering, or `podman-restart.service` for containers with that policy.
== diagram flow | A migration in safe steps
Inventory :: containers, volumes, socket users and scripts
Images :: pull or copy what is needed
Data :: export Docker volumes and import them
Services :: rewrite as Quadlet units
Cut over :: stop Docker, verify, keep a rollback
== walkthrough
Copy an image and a volume from a Docker host, then point a socket-based tool at Podman.
== example Copy an image straight from the Docker daemon
Run with rights to read the Docker socket, here as root.
```bash
$ sudo podman pull docker-daemon:myapp:2.3
Getting image source signatures
Copying blob ...
Writing manifest to image destination
...
$ sudo podman images --format '{{.Repository}}:{{.Tag}}' | grep myapp
docker.io/library/myapp:2.3
```
== example Move a named volume
```bash
$ sudo docker run --rm -v appdata:/src -v "$PWD":/backup docker.io/library/alpine:3.20 tar -C /src -cf /backup/appdata.tar .
$ sudo podman volume create appdata
appdata
$ sudo podman volume import appdata appdata.tar
$ sudo podman run --rm -v appdata:/d docker.io/library/alpine:3.20 ls /d
config.yml
uploads
```
== example Serve the Docker API from Podman
```bash
$ systemctl --user enable --now podman.socket
...
$ export DOCKER_HOST=unix://$XDG_RUNTIME_DIR/podman/podman.sock
$ curl -s --unix-socket $XDG_RUNTIME_DIR/podman/podman.sock http://d/_ping
OK
```
== fail Cannot connect to the Docker daemon at unix:///var/run/docker.sock
cause: A tool still looks for Docker's socket after Docker was removed.
fix: Enable `podman.socket` and set `DOCKER_HOST`, or install the package that provides the compatibility symlink for rootful use.
check: echo "$DOCKER_HOST"
```output
```
== fail Containers are missing after a reboot
cause: There is no daemon to replay restart policies.
fix: Define each service as a Quadlet unit with an `[Install]` section and enable lingering for rootless users.
check: podman ps -a --format '{{.Names}} {{.Status}}'
```output
myapp Exited (0) 2 hours ago
```
== fail Compose file builds or pulls fail on an image written as "redis"
cause: Podman does not assume Docker Hub for short names, and a non-interactive run cannot prompt for a registry.
fix: Write `docker.io/library/redis:7-alpine` in the Compose file and `FROM` lines.
check: grep -E '^\s*image:' compose.yaml
```output
    image: redis
```
== practice
Take a two-service Compose project with a named volume. Run it with `podman compose up -d`, note anything that fails, then convert it to two `.container` files, one `.network` and one `.volume`. Success is the application answering after a host reboot with its data intact and Docker not installed.
== real
Successful migrations go by workload, not by host: CI build jobs first, since they are disposable, then stateless services, then those with data. Teams search repositories for `docker.sock`, short image names and `--privileged` before starting. Agents that monitor or log through the Docker socket are often the last blocker and need their vendor's Podman support checked, not assumed.
== takeaways
- The commands match closely; supervision, sockets and rootless behaviour do not.
- Images copy easily, volumes need export and import, containers are recreated.
- Replace restart policies with Quadlet units.
- Use fully qualified image names everywhere.

> [!TIP] Keep the Docker volume untouched until the Podman service has run through a reboot and a backup; it is your rollback.
== quiz
? Which Docker feature has no Podman equivalent to plan around?
+ Swarm orchestration
- Named volumes
- Image tagging
- Port publishing
= Podman has no Swarm mode.
? A monitoring agent cannot find the engine after migration. What is the usual fix?
+ Enable podman.socket and point the agent at it
- Run the agent's container with the :Z volume flag
- Add the agent's user to a docker group on the host
- Create a symlink from conmon to the dockerd binary
= The agent needs an API endpoint; the socket provides a compatible one.
? Why do containers not return after a reboot?
+ No daemon reapplies their restart policy
- Rootless images are deleted at shutdown
- Volumes must be imported after each boot
- Compose files expire when a host restarts
= Supervision belongs to systemd.
? How are Docker volumes brought over?
+ Export their contents and import into Podman volumes
- They appear in Podman after the daemon is stopped
- podman pull docker-daemon copies volumes with images
- Rename Docker's volume directory to the container name
= Data must be copied explicitly; image transfer does not include it.
? What makes a short image name risky in automation?
+ Resolution depends on host configuration and may need a prompt
- Short names always resolve to a private registry first
- Podman rejects any image name that contains no digest
- Short names disable signature verification for the pull
= Fully qualified references behave the same on every host.

@@ podman-containers-zero-hero-m10-enterprise-container-hosts
summary: Operate a fleet of Podman hosts with central registry configuration, declarative services, controlled updates and disk hygiene.
minutes: 40
== overview
One Podman host is easy. Fifty of them raise different questions: where may they pull from, how do services get updated and rolled back, who can run what, and how do you notice that one is full or out of date.

The answers are files. Registry rules, trust policy and Quadlet units are all plain configuration that can be rendered from version control and applied by configuration management, or baked into an image-based operating system. Hosts then differ only where you intended.

This fits workloads pinned to particular machines: branch sites, factory floors, edge gateways, appliances. When services must move between machines on failure, scale by replica count or share a service network, stop building it yourself with scripts and use a Kubernetes distribution, or a small one such as MicroShift on constrained devices.
== how
System-wide settings live in `/etc/containers/`: `registries.conf` (and drop-ins) can redirect a prefix to a mirror or block a registry; `policy.json` sets trust; `containers.conf` sets engine defaults. Quadlet units under `/etc/containers/systemd/` define rootful services, and per-user directories define rootless ones.

Updates come in two styles. Pinned: the unit names a digest and a change to the file is the release. Automatic: `AutoUpdate=registry` lets `podman auto-update` pull a newer image for the same tag, restart the unit, and roll back if the restart fails.

| Need | Mechanism |
|---|---|
| mirror and block registries | registries.conf |
| require signatures | policy.json |
| run services | Quadlet |
| update | pinned digest or auto-update |
| reclaim disk | podman system prune |

> [!GOTCHA] Auto-update rollback reacts to the unit failing to start. A new version that starts and then returns errors is not detected unless the container reports readiness or a health check makes the failure visible to systemd.
== diagram map | What defines a managed host | Version control
registries.conf :: allowed sources and mirrors
policy.json :: which signatures are required
Quadlet units :: services and their images
containers.conf :: engine defaults
Monitoring :: unit state, disk and image age
== walkthrough
Redirect pulls to an internal mirror, enable health-aware automatic updates for one service, and measure what can be reclaimed.
== example Mirror Docker Hub and block another registry
Save as `/etc/containers/registries.conf.d/50-corp.conf`.
```toml
[[registry]]
prefix = "docker.io"
location = "mirror.example.com/dockerhub"

[[registry]]
location = "untrusted.example.net"
blocked = true
```
```output
$ podman pull untrusted.example.net/x/y:1
Error: ... registry untrusted.example.net is blocked in ...
```
== example A service with health check and auto-update
`Notify=healthy` makes systemd wait for a passing check, so a bad update is rolled back.
```ini
[Container]
Image=registry.example.com/team/api:stable
AutoUpdate=registry
HealthCmd=curl -fsS http://localhost:8080/health
HealthInterval=10s
Notify=healthy

[Service]
Restart=always

[Install]
WantedBy=multi-user.target
```
== example Preview updates and check reclaimable space
```bash
$ sudo podman auto-update --dry-run
UNIT         CONTAINER            IMAGE                                   POLICY     UPDATED
api.service  2f0c (systemd-api)   registry.example.com/team/api:stable    registry   pending
$ sudo podman system df
TYPE           TOTAL       ACTIVE      SIZE        RECLAIMABLE
Images         14          3           4.812GB     3.9GB (81%)
Containers     3           3           12.4MB      0B (0%)
Local Volumes  2           2           1.2GB       0B (0%)
```
== fail podman auto-update reports nothing for a service
cause: The unit lacks `AutoUpdate=registry`, names the image by digest or short name, or the container was started outside systemd.
fix: Add the key with a fully qualified tag, run `daemon-reload` and restart the unit.
check: sudo podman inspect systemd-api --format '{{index .Config.Labels "io.containers.autoupdate"}}'
```output
```
== fail write ... no space left on device on a long-running host
cause: Superseded images accumulate after every update, and logs or volumes share the same filesystem.
fix: Schedule `podman image prune -a` with an age filter, and give container storage its own volume.
check: df -h /var/lib/containers
```output
Filesystem      Size  Used Avail Use% Mounted on
/dev/sda4        20G   20G   90M 100% /var
```
== fail A rootless service on one host cannot pull while others can
cause: A user-level `~/.config/containers/registries.conf` overrides the system settings on that host.
fix: Remove or manage the per-user file through the same configuration management.
check: ls ~/.config/containers/
```output
registries.conf  systemd
```
== practice
Manage two lab hosts from one directory of files: a registry drop-in, a policy and one Quadlet unit, copied with a script or your configuration tool. Release a new image under `stable`, run `podman auto-update`, then release a deliberately broken one. Success is the first updating both hosts and the second being rolled back, shown by the `UPDATED` column and the journal.
== real
Edge fleets often use image-based operating systems, where the host, Podman and unit files ship as one bootable image and an update is atomic and reversible. Automatic tag following is convenient but means two hosts can differ for hours, so regulated environments pin digests and promote them by commit. Central visibility is the usual gap: ship journal logs and export unit state, since no control plane collects them for you.
== takeaways
- Fleet behaviour is defined by files under /etc/containers and Quadlet units.
- Choose pinned digests or auto-update deliberately for each service.
- Health plus Notify=healthy gives rollback something to react to.
- Prune old images and watch the storage filesystem.

> [!TIP] Run `podman auto-update --dry-run` in your monitoring: a host that shows `pending` for days has stopped updating.
== quiz
? Which setting keeps every host from pulling from an unapproved registry?
+ blocked = true in registries.conf
- AutoUpdate=registry in the unit
- A label added to each container
- A larger default_capabilities list
= The registry table can block a location.
? An auto-updated service starts but serves errors and is not rolled back. Why?
+ systemd had no health signal to mark the start as failed
- Rollback works only for containers that run without root
- The registry removes the previous image after each push
- podman auto-update never restarts a unit on new images
= Readiness tied to a health check makes a bad version fail the unit.
? When is pinning digests preferable to auto-update?
+ When every change must be reviewed and identical across hosts
- When hosts have too little disk to hold two image versions
- When the images are signed with a sigstore key pair
- When services run under systemd as rootless users
= A digest change in version control is an auditable release.
? A long-running host fills its disk after months of updates. What is the usual cause?
+ Old images are kept until pruned
- Quadlet copies units at each boot
- conmon writes a new image per restart
- The mirror stores layers on each host
= Updates add images; nothing removes superseded ones automatically.
? When should you stop extending Podman scripts and adopt Kubernetes?
+ When workloads must fail over and scale across machines
- When more than one container runs on a single host
- When images must come from an internal mirror
- When services need to start again after a reboot
= Scheduling across nodes is what Podman does not provide.
