"""Docker track: production depth beyond each interactive lesson."""
from __future__ import annotations

from .entry import Entry

_P = "track-docker-"

ENTRIES: dict[str, Entry] = {
    _P + "container-lifecycle": Entry(
        explain="""The lesson shows run, logs, stop and remove. Underneath, a container moves through states: **created**, **running**, **paused**, **restarting**, **exited** and **dead**. `docker run` is really `create` followed by `start`, which explains two surprises. Options such as ports, mounts and environment are written into the container at create time, so `docker start` can never change them. And an exited container still holds its name, writable layer, logs and configuration until removed.

Three programs cooperate. The CLI calls the dockerd API; dockerd asks **containerd**; containerd starts a small **shim** process per container, which calls **runc** to set up namespaces and cgroups and then stays as the parent. The shim is why, with `live-restore` enabled, containers can keep running while dockerd is restarted for an upgrade.

In production treat containers as replaceable. You do not patch a running one: `docker exec` edits are lost on the next deploy and nobody else knows about them. Change the image or the configuration, recreate, and keep state in volumes. Give every container a meaningful name, a restart policy, limits, log rotation and labels for owner and version, because these are far easier to set at creation than to reconstruct during an incident. `--rm` suits one-off tools but destroys the evidence when a service fails.""",
        diagram="""create --> created --start--> running <--pause/unpause--> paused
                                 | process exits / stop / OOM
                                 v
                              exited --start--> running      exited --rm--> gone
CLI -> dockerd -> containerd -> containerd-shim-runc-v2 -> runc -> your process (PID 1)""",
        example="""**Scenario:** someone fixed an nginx setting inside the running container last week. Today the host was redeployed and the fix vanished. Before recreating any container that people may have touched, ask Docker what differs from the image.

Illustrative output (not captured from a live system):

```bash
$ docker diff web
C /etc/nginx/conf.d
C /etc/nginx/conf.d/default.conf
C /var/cache/nginx
A /tmp/debug.sh
$ docker cp web:/etc/nginx/conf.d/default.conf ./default.conf
Successfully copied 2.05kB to /home/ops/default.conf
```

`C` is changed and `A` is added. The configuration file is a real hand edit; the cache directory is ordinary runtime noise. Copy the file out, compare it with the version in Git, commit the intended change, and mount it read-only or build it into the image. After that the next redeploy keeps the fix, and `docker diff` showing only caches is a useful health sign.""",
        commands="""docker create --name job IMAGE && docker start -a job   # the two halves of docker run
docker ps -a --filter status=exited            # leftovers that still hold names and disk
docker diff NAME                               # files changed since the image
docker inspect -f '{{.State.Status}} {{.State.StartedAt}} {{.State.FinishedAt}}' NAME
docker events --since 1h --filter container=NAME   # who stopped or restarted it, and when
docker container prune --filter until=168h     # remove containers stopped for over a week, after review""",
        failures=(
            ("docker: Error response from daemon: Conflict. The container name is already in use", "docker ps -a to see the old container and why it stopped", "Read its logs if needed, then remove or rename the old container"),
            ("Cannot connect to the Docker daemon. Is the docker daemon running?", "systemctl status docker and the DOCKER_HOST variable", "Start the daemon or point the client at the right socket"),
            ("permission denied while trying to connect to the Docker daemon socket", "ls -l /var/run/docker.sock and the groups of your user", "Use sudo, or grant docker group access only to people trusted with root"),
            ("A fix made with docker exec disappears after deployment", "docker diff on the running container before replacing it", "Move the change into the image or a mounted configuration file"),
        ),
        real="""Operators rarely type long `docker run` lines on servers. The definition lives in a Compose file or an Ansible task under version control, so recreation is exact and reviewed. Interactive `exec` in production is logged or restricted, and used to observe rather than repair. Monitoring records restarts and exits, and logs are shipped off the host so removing a container does not erase history. The same discipline is mandatory in Kubernetes, where pods are replaced without asking.""",
        quiz=(
            ("Why can docker start not add a new published port to a stopped container?", "Ports are fixed in the container's configuration at creation", ("Ports can change only while running", "The image forbids changes", "start ignores all containers that exited"), "Recreate the container to change them."),
            ("What does docker diff show?", "Files added, changed or deleted compared with the image", ("Differences between two images", "Changes to the Compose file", "Memory usage over time"), "It reveals hand edits and runtime writes."),
            ("What stays as the parent of a running container if dockerd restarts with live-restore?", "The containerd shim", ("The docker CLI", "systemd-logind", "The registry"), "It decouples containers from the daemon."),
        ),
    ),
    _P + "images": Entry(
        explain="""Pulling and removing images looks simple until a disk fills. An image reference has a registry, a repository and a tag or digest: `alpine:3.20` really means `docker.io/library/alpine:3.20`. Removing a reference only **untags**; layers are deleted when nothing references them, and layers shared with another image stay. So the sizes in `docker images` cannot simply be added up.

Rebuilding under the same tag leaves the previous image **dangling**, listed as `<none>`. `docker image prune` removes only dangling images. `docker image prune -a` removes every image no container uses, including the previous release you would need for a rollback, so filter by age or label.

Images are often not the whole story. `docker system df` splits usage into images, container writable layers, volumes and build cache. On build hosts the BuildKit cache is commonly the largest, removed with `docker builder prune`.

Production discipline: deploy pinned versions or digests, keep at least the previous release locally, clean up on a schedule with an age filter, and alert on disk use well before it reaches the point where pulls fail halfway. Do not delete files under `/var/lib/docker` by hand; the daemon's metadata will no longer match and the repair is far worse than the full disk.""",
        diagram="""alpine:3.20 --tag--> image ID --> layer 1 (shared) + layer 2
myapp:1.0   --tag--> image ID --> layer 1 (shared) + layer 3
docker rmi myapp:1.0 : removes tag, image, layer 3 ; layer 1 stays for alpine
disk = images + container layers + volumes + build cache""",
        example="""**Scenario:** a CI host reports 92 percent disk. Removing a few tags frees almost nothing, because they shared layers. Ask where the space is before deleting.

Illustrative output (not captured from a live system):

```bash
$ docker system df
TYPE            TOTAL     ACTIVE    SIZE      RECLAIMABLE
Images          41        3         9.8GB     8.1GB (82%)
Containers      12        2         350MB     340MB (97%)
Local Volumes   6         3         2.1GB     400MB (19%)
Build Cache     214       0         31.4GB    31.4GB
```

Build cache dwarfs everything. `docker builder prune --filter until=72h` keeps recent entries so today's builds stay fast. Then `docker image prune -a --filter until=168h` removes images older than a week that nothing uses. Volumes are left alone: "reclaimable" volumes are merely unattached, and one may be a database waiting for its container to be recreated.""",
        commands="""docker system df -v                      # per image shared and unique size
docker image ls -f dangling=true         # untagged leftovers from rebuilds
docker image prune -a --filter until=168h   # unused for containers and created over a week ago
docker builder prune --filter until=72h  # old build cache only
docker save -o rollback.tar app:1.3      # keep a copy when the registry may expire it
docker info -f '{{.DockerRootDir}}'      # which filesystem to watch""",
        failures=(
            ("no space left on device during docker pull", "docker system df and df on the Docker root directory", "Prune build cache and unused images by age, or give Docker a larger filesystem"),
            ("Removing tags frees almost no space", "SHARED SIZE against UNIQUE SIZE in docker system df -v", "Target the images and cache with large unique size instead"),
            ("Rollback image is gone after a cleanup", "docker image ls for the previous release", "Exclude recent releases from cleanup with an age or label filter"),
            ("manifest for name:tag not found: manifest unknown", "The repository's tag list and the spelling of the reference", "Use an existing tag or the digest recorded at build time"),
        ),
        real="""Cleanup is a systemd timer or a cron job deployed by Ansible, with conservative filters, and node exporter disk alerts sit in front of it. The registry has its own retention policy, coordinated with the hosts so a released image is never expired while something still runs it. Kubernetes nodes do this automatically through kubelet image garbage collection when disk use crosses its thresholds, which is why images must remain pullable.""",
        quiz=(
            ("What does docker image prune without -a remove?", "Dangling images only", ("Every unused image", "All stopped containers", "Unused volumes"), "-a widens it to any image no container uses."),
            ("Why might docker rmi free no disk space?", "Its layers are shared with another image", ("The daemon delays all deletion by a day", "Tags are stored in the registry", "Images are kept in memory"), "Only unreferenced layers are deleted."),
            ("Why keep the previous release image on the host?", "Rollback works even if the registry is unavailable", ("Docker requires two versions", "It reduces memory use", "Logs are stored inside it"), "It shortens recovery."),
        ),
    ),
    _P + "publish-ports": Entry(
        explain="""The lesson finds a free host port and the right container port. In a real environment there is a layer above that: how clients reach the host, and what else filters the traffic.

`-p [hostIP:]hostPort:containerPort[/protocol]` is the full form. Without a host IP Docker listens on all IPv4 addresses and, where IPv6 is configured, on IPv6 too. UDP must be asked for with `/udp`. `-P` publishes every `EXPOSE`d port to random high host ports, which is handy for tests and awkward for firewalls.

Docker implements publishing with its own iptables chains. Traffic to a published port is forwarded rather than delivered to a local process, so host firewall front ends such as ufw, which filter the input path, do not block it. Filter in the `DOCKER-USER` chain, bind to a specific address, or publish nothing and put a proxy on the same Docker network.

At scale, hand-assigned host ports become a registry of their own and collide. The usual design publishes only the reverse proxy on 80 and 443; the proxy reaches applications by container name on a shared network. That also gives one place for TLS, access logs and draining during deployments. Running two copies of an application behind it is how you release without a gap, something a single fixed host port cannot do.""",
        diagram="""internet --> :443 [proxy container] ---- "edge" network ----> report-ui:80
                                                        \\---> web:3000     (no -p)
                                                        \\---> web-canary:3000
only the proxy publishes a host port""",
        example="""**Scenario:** a security scan reports Redis open to the network although ufw shows no rule allowing 6379.

Illustrative output (not captured from a live system):

```bash
$ docker ps --format 'table {{.Names}}\\t{{.Ports}}'
NAMES     PORTS
cache     0.0.0.0:6379->6379/tcp
$ sudo ufw status | grep -c 6379
0
```

The port was published on all addresses and Docker's rules bypass ufw. The application that uses the cache runs on the same host in another container, so no published port is needed at all. Recreate `cache` without `-p`, put both on one user-defined network, and verify from a different machine that the connection is now refused. If an operator needs `redis-cli` from the host, `-p 127.0.0.1:6379:6379` is enough. Also set a password: network placement is one control, not the only one.""",
        commands="""docker ps --format 'table {{.Names}}\\t{{.Ports}}'     # every 0.0.0.0 entry is exposed
docker run -d -p 127.0.0.1:8081:3000 acme/web:2.3     # local proxy access only
docker run -d -p 514:514/udp IMAGE                    # UDP needs the suffix
sudo iptables -L DOCKER-USER -n -v                    # your own filter rules for published traffic
sudo ss -ltnup                                        # listeners for TCP and UDP
curl -v http://HOST:8081/   # run from another machine to test real reachability""",
        failures=(
            ("A scanner finds a database or cache port open despite the host firewall", "docker ps for 0.0.0.0 mappings", "Remove the mapping or bind it to 127.0.0.1"),
            ("UDP packets never arrive", "PORTS column shows /tcp only", "Publish the port with the /udp suffix"),
            ("Two releases cannot run side by side", "Both want the same fixed host port", "Put a proxy in front and publish only the proxy"),
            ("Clients all appear to come from the bridge gateway address", "Access logs and whether traffic passes through docker-proxy or another proxy", "Pass the client address in a forwarded header from the front proxy"),
        ),
        real="""The network team sees the host address, the security team scans it, and both expect a short list of published ports documented with the service. Terraform security groups or cloud firewalls sit outside the host and remain effective whatever Docker does to iptables, so they are the second line of defence. The proxy exports request rates and errors to Prometheus, which is usually a better health signal than the container state.""",
        quiz=(
            ("Why can a ufw deny rule fail to block a published port?", "Docker forwards the traffic with its own iptables rules", ("ufw cannot filter TCP", "Containers bypass the kernel", "Published ports use UDP internally"), "Use DOCKER-USER or bind to a specific address."),
            ("How do you publish a UDP port?", "-p 514:514/udp", ("-p udp:514", "--expose 514", "-P udp"), "TCP is the default protocol."),
            ("What lets two versions of a web app serve on port 443 at once?", "A reverse proxy that routes to both over a Docker network", ("Publishing both on 443", "Using -P on both", "Setting restart=always"), "Only one process can own a host port."),
        ),
    ),
    _P + "network-isolation": Entry(
        explain="""The lesson splits web, api and database across two networks. The reason it works is worth knowing. Each user-defined bridge is a separate Linux bridge with its own subnet, and Docker installs firewall rules that drop traffic between bridges. A container attached to two networks gets two interfaces, but it does not route between them for others. Name lookups are answered by the embedded DNS server at `127.0.0.11`, which only returns containers that share a network with the asker.

That makes network membership a simple, readable access policy: if two services have no network in common, they cannot connect. It is coarse, though. It works per network, not per port; anything on `backend` can reach every port of the database. It also does nothing against a process on the host, which can reach all bridges.

Stronger designs add an `--internal` network with no route to the outside, so a compromised database cannot download tools or send data out, and keep database authentication and TLS in place regardless.

Declare networks in the Compose file rather than with `docker network connect`. Manual connections are lost when a container is recreated, which is exactly when an outage caused by a forgotten one appears, often weeks after the manual fix.""",
        diagram="""frontend (172.20.0.0/16)        backend (172.21.0.0/16, internal)
  web ------------ api ============= api ------------ db
  web cannot resolve or reach db; db has no route off the backend network""",
        example="""**Scenario:** audit asks for proof that the web tier cannot reach the database, and that the database has no internet access. Show both with tests, not a diagram.

Illustrative output (not captured from a live system):

```bash
$ docker network inspect backend -f '{{.Internal}} {{range .Containers}}{{.Name}} {{end}}'
true api db
$ docker exec web getent hosts db || echo "no resolution"
no resolution
$ docker run --rm --network backend alpine wget -T 3 -qO- http://example.com
wget: bad address 'example.com'
```

The inspect line lists exactly who shares the network, the second command proves `web` cannot even resolve `db`, and the third proves a container on `backend` cannot reach outside. Run these after each deployment as a test; a policy that is never checked drifts the first time someone attaches a debugging container and forgets it.""",
        commands="""docker network create --internal backend        # no external connectivity
docker network inspect backend -f '{{range .Containers}}{{.Name}} {{end}}'   # who is on it
docker inspect api -f '{{json .NetworkSettings.Networks}}'   # every network and IP of one container
docker run --rm --network container:api nicolaka/netshoot nc -zv db 5432    # test from api's point of view
docker network connect --alias database backend db   # extra DNS name
docker network prune      # removes networks no container uses""",
        failures=(
            ("Name resolves but the connection is refused", "Whether the service listens on 0.0.0.0 and on the expected port inside its container", "Fix the listen address or connect to the container port"),
            ("Connectivity disappears after a redeploy", "Whether networks were attached by hand with network connect", "Declare every network in the Compose file or run command"),
            ("api cannot reach an external payment service", "Whether all of its networks are internal", "Attach the service that needs egress to a non-internal network too"),
            ("Pool overlaps with other one on this address space", "Existing docker network subnets and host routes", "Choose a subnet that no network or route already uses"),
        ),
        real="""Network layout is reviewed like a firewall rule set, because that is what it is. Compose files or Ansible define it, CI runs the connectivity tests, and perimeter firewalls still protect the host. Teams moving to Kubernetes should note that pods can all reach each other by default, so this isolation must be recreated with NetworkPolicy objects and a network plugin that enforces them.""",
        quiz=(
            ("What does an internal Docker network prevent?", "Traffic between its containers and the outside world", ("Name resolution inside it", "Traffic between its own members", "The host from starting containers"), "Members still talk to each other."),
            ("A container is on frontend and backend. Can frontend containers reach backend ones through it?", "Not automatically; it does not route for them", ("Yes, all traffic is forwarded", "Only UDP traffic", "Only if DNS is enabled"), "An application would have to proxy deliberately."),
            ("Why is docker network connect a poor permanent fix?", "The attachment is lost when the container is recreated", ("It restarts the daemon", "It removes other networks", "It works only for one minute"), "Put it in the declared configuration."),
        ),
    ),
    _P + "volume-ownership": Entry(
        explain="""The lesson repairs ownership with a throw-away container. The underlying rule is that Linux permissions compare **numbers**. Container and host share one kernel, so a file written by UID 10001 in a container is owned by UID 10001 on the host, whatever name, if any, is attached to it in either place.

A new, empty named volume takes content and ownership from the image directory it covers. So the clean design is in the Dockerfile: create the directory, `chown` it to the numeric runtime user, then set `USER`. New volumes are then correct on first start. An existing volume keeps its old ownership, which is why problems appear when an image changes its UID or moves from root to non-root. That needs a one-time, deliberate `chown` while the writer is stopped.

Alternatives matter in other setups. A supplementary group (`--group-add`) lets several services share files without world-writable modes. Rootless Docker and `userns-remap` shift UIDs, so the host-side number differs from the one inside. Network filesystems may refuse `chown` altogether (root squash on NFS), in which case ownership must be set on the server. `chmod 777` appears to fix everything and removes the protection the non-root user was meant to give.""",
        diagram="""image: /var/lib/orders owned 10001:10001, USER 10001
  first mount of EMPTY volume --> copies ownership --> writable
existing volume owned 0:0     --> unchanged         --> PermissionError
host view: same numbers (rootful); shifted numbers (rootless / userns-remap)""",
        example="""**Scenario:** release 4.2 of an image changes its user from 10001 to 20001 and the service fails to start on every host with existing data. New hosts work, so testing on a fresh volume missed it.

Illustrative output (not captured from a live system):

```bash
$ docker run --rm --entrypoint id acme/orders:4.2
uid=20001(app) gid=20001(app) groups=20001(app)
$ docker run --rm -v orders-data:/d alpine ls -ln /d
-rw-r-----    1 10001    10001       524288 Jan  4 10:12 orders.db
```

The data belongs to the old UID. The better fix is to change the image back to 10001, because a UID is part of the image's contract with its data. If the change must stay, the release plan stops the service, backs up the volume, runs `chown -R 20001:20001`, and records that rolling back requires reversing it. Add an upgrade test that starts the new image on a volume created by the old one.""",
        commands="""docker run --rm --entrypoint id IMAGE        # the UID and GID the service runs as
docker run --rm -v VOL:/d alpine ls -ln /d   # numeric owners on the data
docker run --rm -v VOL:/d alpine chown -R 10001:10001 /d   # one-off repair, writer stopped
docker run --user 10001:10001 --group-add 2000 IMAGE       # shared access through a group
docker info -f '{{.SecurityOptions}}'        # rootless or userns shifts host-side IDs""",
        failures=(
            ("PermissionError Errno 13 only on hosts upgraded from an older release", "Compare the image UID with the volume's numeric owner", "Keep the UID stable between releases or plan a stopped-service chown"),
            ("chown: changing ownership: Operation not permitted", "Whether the mount is NFS with root squash or the container lacks the capability", "Set ownership on the storage server or run the repair with the needed privilege"),
            ("Bind-mounted files appear owned by nobody inside the container", "Whether user namespaces remap IDs", "Own the host files with the mapped UID range"),
            ("Writable only after chmod 777", "ls -ln and the process groups", "Restore tight modes and grant access with the correct owner or a shared group"),
        ),
        real="""Organisations reserve a UID range for container services and record it, so images and storage agree and backups restore with sensible owners. Ansible creates bind-mount directories with explicit numeric owners; restore procedures preserve them. In Kubernetes the same concern is expressed as `runAsUser` and `fsGroup` in the securityContext, and admission policy refusing root makes teams face it early.""",
        quiz=(
            ("How does the kernel decide whether a container process may write a file?", "By comparing numeric user and group IDs and mode bits", ("By matching user names", "By the image tag", "By the volume name"), "Names are only labels from /etc/passwd."),
            ("Why did a fresh test host not reveal a UID change problem?", "An empty volume took the new ownership from the image", ("Fresh hosts run as root", "Volumes are ignored in tests", "The kernel was newer"), "Test upgrades against existing data."),
            ("Which is the safest way to let two non-root services share files?", "A common supplementary group with group permissions", ("chmod 777 on the volume", "Running both as root", "Copying files with docker cp on a timer"), "It grants only what is needed."),
        ),
    ),
    _P + "memory-limits": Entry(
        explain="""The lesson raises a limit after an out-of-memory kill. Choosing the number well needs a little more. A memory limit is a cgroup setting; the kernel charges anonymous memory, kernel memory and page cache for that group against it. Cache can be reclaimed under pressure, so a usage figure near the limit is not alarming by itself. Anonymous memory cannot, and when it will not fit the OOM killer acts.

Which process dies matters. If the victim is PID 1 the container exits with 137 and `OOMKilled` is true. If it is a worker child, the parent may carry on and the container looks healthy while requests fail; the evidence is only in the kernel log and the cgroup's `memory.events`.

Without any limit, the host OOM killer picks a victim using its own scoring, which may be an unrelated and more important service. Limits keep failure local.

The application must also know its budget. A runtime that sizes caches or workers from host memory will exceed a container limit however generous. Set heap or worker counts relative to the limit and leave room for native allocations. `docker update` changes a live container, but the next recreation uses the declared configuration, so change that too.""",
        diagram="""host memory
 |- cgroup reports (limit 512m): anon (cannot reclaim) + page cache (can reclaim)
 |      anon grows past limit -> OOM kill inside this cgroup only
 |- cgroup queue (limit 256m)
 |- unlimited container -> can exhaust the host; host OOM killer picks a victim""",
        example="""**Scenario:** a web service returns occasional 502 errors, yet `docker ps` shows it up for nine days. The kernel log tells a different story.

Illustrative output (not captured from a live system):

```bash
$ sudo dmesg -T | grep -i 'killed process' | tail -1
[Tue Jan  5 09:12:40 2027] Memory cgroup out of memory: Killed process 20411 (python) total-vm:912344kB, anon-rss:498200kB
$ docker exec api cat /sys/fs/cgroup/memory.events | grep oom_kill
oom_kill 14
```

Worker processes are being killed and respawned by their master, so the container never exits. Four workers at about 130 MB each cannot fit in 512 MB with the master. Either run three workers or raise the limit to 768 MB; the choice depends on whether the request rate needs four. Then alert on the increase of the OOM counter, since exit codes would never have revealed this.""",
        commands="""docker stats --no-stream                       # current usage against limits
sudo dmesg -T | grep -i 'out of memory'        # cgroup and host OOM kills
docker exec NAME cat /sys/fs/cgroup/memory.events   # cgroup v2 counters, oom_kill
docker exec NAME cat /sys/fs/cgroup/memory.max      # the limit the kernel enforces
docker run -d --memory 768m --memory-reservation 512m IMAGE   # hard limit and soft floor
free -m                                        # what the host has left for all limits""",
        failures=(
            ("Intermittent errors with no container restart", "dmesg and memory.events for killed child processes", "Reduce worker count or raise the limit so all workers fit"),
            ("Exit 137 with OOMKilled false", "docker events for a stop or kill, and the host kernel log", "Trace who sent SIGKILL, such as a stop timeout or host-wide memory pressure"),
            ("Java process killed although the heap is under the limit", "Heap settings plus native memory and threads against the limit", "Size the heap as a fraction of the limit and leave headroom"),
            ("Limit reverts to the old value after a deploy", "The Compose file or deployment task", "Update the declared configuration, not only docker update"),
        ),
        real="""Sizing is a recurring task: Prometheus records working-set memory per container through cAdvisor, a quarterly review compares peaks with limits, and load tests set the first value for new services. Alerts on OOM kills go to the owning team with the dashboard link. The same measurements become Kubernetes memory requests and limits, where exceeding the limit also ends in an OOMKilled status.""",
        quiz=(
            ("Why can a container stay up while being OOM killed repeatedly?", "Only child processes are killed and the parent restarts them", ("Docker hides exit code 137", "The limit applies only at start", "The cgroup is ignored"), "Check the kernel log and memory.events."),
            ("Why set limits even on a host with plenty of memory?", "A leak then fails inside its own container instead of harming others", ("Containers cannot start without them", "Limits increase available memory", "They reduce image size"), "Limits contain the blast radius."),
            ("Which usage counted against the limit can usually be reclaimed?", "Page cache", ("Heap allocations", "Thread stacks in use", "Kernel stack of running tasks"), "Anonymous memory cannot simply be dropped."),
        ),
    ),
    _P + "least-privilege": Entry(
        explain="""The lesson swaps `--privileged` for one capability. What `--privileged` actually does explains why it is so dangerous: it grants all capabilities, gives access to the host's devices, and turns off the default seccomp and AppArmor restrictions. A process with that can mount the host disk. It is close to running directly on the host as root.

Linux divides root's powers into capabilities. Docker gives a container a modest default set that includes things like `CHOWN`, `NET_BIND_SERVICE` and `NET_RAW`. Most services need none of them, so the safe pattern is `--cap-drop ALL` and then add back what the program proves it needs.

Capabilities are one layer. A numeric non-root `--user` removes root inside the container; `no-new-privileges` stops setuid programs raising it again; `--read-only` stops an attacker writing tools into the filesystem; seccomp filters system calls. Note the interaction: a capability added with `--cap-add` is not automatically usable by a non-root process, so test the combination.

Also review what you mount and join. `--pid host`, `--network host` and the Docker socket each undo isolation in their own way, and none of them shows up in a list of capabilities.""",
        diagram="""--privileged: all caps + all devices + no seccomp/AppArmor  == host root
hardened:     --user 10001
              --cap-drop ALL --cap-add NET_ADMIN
              --security-opt no-new-privileges
              --read-only --tmpfs /tmp
              default seccomp profile + AppArmor/SELinux""",
        example="""**Scenario:** find the capability a program needs instead of guessing. Start with none and read the failure.

Illustrative output (not captured from a live system):

```bash
$ docker run --rm --cap-drop ALL alpine ip link set lo down
ip: SIOCSIFFLAGS: Operation not permitted
$ docker run --rm --cap-drop ALL --cap-add NET_ADMIN alpine ip link set lo down
$ echo $?
0
```

Changing interface settings needs `NET_ADMIN`, so that is added and nothing else. Binding a port below 1024 would call for `NET_BIND_SERVICE`; raw sockets for `NET_RAW`; `SYS_ADMIN` is so broad that needing it is a reason to question the design. Record each added capability and why next to the service definition, so a later review can challenge it rather than copy it forward.""",
        commands="""docker inspect -f '{{.HostConfig.Privileged}} {{.HostConfig.CapAdd}} {{.HostConfig.CapDrop}}' NAME
docker ps -q | xargs docker inspect -f '{{.Name}} privileged={{.HostConfig.Privileged}} user={{.Config.User}}'
docker exec NAME grep CapEff /proc/1/status      # effective capability mask of PID 1
capsh --decode=<mask>                            # turn the mask into names (on the host)
docker run --cap-drop ALL --security-opt no-new-privileges --read-only --tmpfs /tmp IMAGE""",
        failures=(
            ("Operation not permitted after cap-drop ALL", "The failing action in the logs", "Add only the specific capability for that action"),
            ("Capability added but a non-root process is still refused", "CapEff of the process in /proc", "Use a file capability in the image or avoid needing the privilege"),
            ("sudo fails inside the container after hardening", "The no-new-privileges option in inspect", "Remove the dependency on privilege elevation instead of removing the option"),
            ("A container can control other containers", "Mounts for /var/run/docker.sock", "Remove the socket mount or put a restricted API proxy in front of it"),
        ),
        real="""Privileged containers are inventoried and each needs a named owner and an expiry. A scheduled job or policy engine reports new ones, CI rejects Compose files that add them, and daemon events flow to the SIEM. Monitoring agents are the usual exceptions, and are reviewed hardest. In Kubernetes the Restricted Pod Security Standard encodes nearly this same list, so hardening on Docker is preparation for it.""",
        quiz=(
            ("Besides all capabilities, what does --privileged change?", "It exposes host devices and removes seccomp and AppArmor confinement", ("It only raises CPU priority", "It publishes all ports", "It mounts every volume"), "That is why it is close to host root."),
            ("What does no-new-privileges do?", "Stops processes gaining more privileges through setuid programs", ("Blocks new containers", "Prevents docker exec", "Removes all capabilities"), "It closes an escalation path."),
            ("Which grant gives control over the whole engine without any capability?", "Mounting the Docker socket", ("Adding NET_BIND_SERVICE", "A read-only root filesystem", "Publishing port 80"), "The API can start a privileged container."),
        ),
    ),
    _P + "runtime-architecture": Entry(
        explain="""The lesson repairs a stopped containerd. The wider picture: a container request passes through a chain, and each link has its own logs and failure messages. The CLI speaks HTTP to **dockerd** over a socket. dockerd handles images, networks and volumes and asks **containerd** over gRPC to run things. containerd launches a **shim** per container, and the shim runs **runc**, which creates namespaces and cgroups, starts the process and exits.

Read errors from the right: the deepest component named is usually the one that failed. "Cannot connect to the Docker daemon" is the first link. "failed to connect to containerd" is the second. "OCI runtime create failed" means runc could not set up the process, for example because the executable does not exist or a mount is invalid, so restarting services will not help.

`docker ps` can succeed while nothing starts, because listing uses dockerd's own state. A health check for a container host must therefore start something, or at least check both units.

Settings live apart: `/etc/docker/daemon.json` for dockerd, `/etc/containerd/config.toml` for containerd. An invalid `daemon.json` stops dockerd from starting. Upgrades touch both packages, so test them together and drain the host first unless `live-restore` is enabled and the upgrade path supports it.""",
        diagram="""docker CLI --HTTP--> /var/run/docker.sock
   dockerd (images, networks, volumes)
      --gRPC--> /run/containerd/containerd.sock
         containerd --> containerd-shim-runc-v2 --> runc --> process
units: docker.service, docker.socket, containerd.service""",
        example="""**Scenario:** after a configuration change, `docker` commands all fail. The unit status says only that it exited; the journal and the validator give the reason.

Illustrative output (not captured from a live system):

```bash
$ journalctl -u docker -n 2 --no-pager
... unable to configure the Docker daemon with file /etc/docker/daemon.json: invalid character '}' looking for beginning of object key string
... docker.service: Failed with result 'exit-code'.
$ sudo dockerd --validate --config-file /etc/docker/daemon.json
unable to configure the Docker daemon with file /etc/docker/daemon.json: invalid character '}' looking for beginning of object key string
```

A trailing comma was added. Fix it, validate again until it reports the configuration is OK, then `systemctl restart docker`. In the automation that writes the file, run the validation before restarting (Ansible's `template` module has a `validate` parameter for exactly this), so one typo cannot stop a whole fleet.""",
        commands="""systemctl status docker containerd           # both units, not only docker
journalctl -u docker -u containerd --since -15min   # the deepest error in the chain
docker info                                  # server version, storage driver, cgroup driver
sudo ctr namespaces ls                       # containerd answers; Docker uses the moby namespace
sudo dockerd --validate --config-file /etc/docker/daemon.json   # check before restart
docker run --rm hello-world                  # end-to-end proof that containers can start""",
        failures=(
            ("unable to configure the Docker daemon with file /etc/docker/daemon.json", "dockerd --validate and the journal", "Correct the JSON and validate before restarting"),
            ("OCI runtime create failed: exec: executable file not found in $PATH", "The command and entrypoint of that image", "Fix the command or use an image that contains it"),
            ("Commands list containers but every start fails", "systemctl status containerd", "Restore containerd and enable it at boot"),
            ("Containers all stop when the daemon is upgraded", "live-restore in daemon.json and docker info", "Enable live-restore or drain the host during a maintenance window"),
        ),
        real="""Engine and containerd versions are pinned in the package manager and upgraded through a canary ring, with a synthetic check that actually starts a container. Ansible owns daemon.json, Prometheus watches both units through node exporter's systemd collector, and the runbook lists which log to read for each error prefix. Kubernetes nodes remove the dockerd link entirely: the kubelet talks to containerd through CRI, and crictl replaces docker for inspection.""",
        quiz=(
            ("Why can docker ps work while docker start fails?", "Listing needs only dockerd, starting also needs containerd and runc", ("ps uses a cached image", "start needs the registry", "ps runs without any daemon"), "Check every link in the chain."),
            ("What does OCI runtime create failed indicate?", "The low-level runtime could not set up or execute the container", ("The CLI cannot reach the daemon", "The registry refused the pull", "The disk is read by another host"), "Look at the command, mounts and limits."),
            ("Which component stays running alongside each container?", "A containerd shim", ("A dockerd child per container", "runc", "The docker CLI"), "runc exits after creating the process."),
        ),
    ),
    _P + "log-rotation": Entry(
        explain="""The lesson recreates one service with rotation. The host-wide picture: Docker captures a container's stdout and stderr through a **logging driver**. The default, `json-file`, writes one file per container under `/var/lib/docker/containers/<id>/` and does not rotate unless told to. The `local` driver rotates by default and is more compact. Others send logs away: `journald`, `syslog`, `fluentd`, `gelf` and cloud drivers.

Set a default in `daemon.json` so nobody has to remember flags, and note two things: it needs a daemon restart, and it applies only to containers **created afterwards**. Existing ones must be recreated.

Rotation protects the disk but discards history, so it is not retention. Ship logs to a central system with an agent that follows the files or journal, and keep local rotation as a buffer for when the pipeline is down. Delivery mode matters too: blocking delivery can stall the application when the log destination is slow; `mode=non-blocking` buffers in memory and may drop lines instead. Choose deliberately.

Finally, reduce the source. A debug level left on, or an error logged inside a tight retry loop, can produce gigabytes per hour that rotation merely keeps overwriting, pushing the useful first error out of the window.""",
        diagram="""app stdout/stderr -> dockerd logging driver
     json-file: /var/lib/docker/containers/<id>/<id>-json.log  [50m x 3 files]
                        |
              log agent --> central store (retention, search, alerts)""",
        example="""**Scenario:** set rotation as the default on a host and find which containers still lack it.

Illustrative output (not captured from a live system):

```bash
$ cat /etc/docker/daemon.json
{ "log-driver": "json-file", "log-opts": { "max-size": "50m", "max-file": "3" } }
$ docker ps -q | xargs docker inspect -f '{{.Name}} {{json .HostConfig.LogConfig.Config}}'
/edge {"max-file":"3","max-size":"50m"}
/api {}
/worker {}
```

`api` and `worker` were created before the default existed. Recreate them in a planned change. The budget is easy to state: 50 MB times 3 files is 150 MB per container, so forty containers need at most about 6 GB, which is a number you can size a disk against. If an unrotated file must be freed urgently, truncate it (`truncate -s 0`) rather than delete it, because the daemon still holds it open and deleting would not release the space.""",
        commands="""docker inspect -f '{{.HostConfig.LogConfig.Type}} {{.LogPath}}' NAME   # driver and file
sudo sh -c 'du -h /var/lib/docker/containers/*/*-json.log | sort -h | tail -5'   # largest logs
sudo truncate -s 0 <logpath>                 # emergency space recovery
docker run --log-opt max-size=50m --log-opt max-file=3 IMAGE          # per container
docker logs --since 10m --tail 100 NAME      # read without dumping gigabytes
docker info -f '{{.LoggingDriver}}'          # host default""",
        failures=(
            ("Default rotation is set but one container's log still grows", "Its LogConfig in docker inspect", "Recreate the container so it takes the new default"),
            ("Deleted the log file but disk space did not return", "lsof for deleted files held by dockerd", "Truncate the file instead, or recreate the container"),
            ("Application stalls when the log server is unreachable", "Driver and mode options of the container", "Use non-blocking delivery or log locally and ship with an agent"),
            ("The first error of an incident has already rotated away", "Log volume per minute and the level configured", "Ship logs centrally and stop the noisy loop or debug level"),
        ),
        real="""Logging is a platform standard: daemon.json from Ansible, an agent such as Fluent Bit or the OpenTelemetry Collector forwarding to Loki or Elasticsearch, and Grafana for search. Disk alerts from node exporter and an alert on log ingestion rate catch the runaway service. Compliance sets retention in the central store, not on hosts, and applications must keep secrets and personal data out of stdout. On Kubernetes the kubelet rotates container logs instead.""",
        quiz=(
            ("When does a new log-opts default in daemon.json take effect?", "For containers created after the daemon restarts", ("Immediately for all containers", "Only after a host reboot for old ones", "When each container is restarted"), "Log configuration is fixed at creation."),
            ("Why truncate rather than delete a huge live log file?", "The daemon keeps the deleted file open, so space is not freed", ("Deleting is forbidden by the kernel", "Truncating also rotates it", "Docker recreates it at double size"), "An open deleted file still uses blocks."),
            ("What is the trade-off of non-blocking log delivery?", "Lines can be dropped when the buffer fills", ("The application blocks more often", "Logs are never rotated", "Only errors are sent"), "It protects latency at the cost of completeness."),
        ),
    ),
    _P + "volume-migration": Entry(
        explain="""The lesson archives a stopped database's volume and restores it into a new one. Knowing when that is the right tool is the production skill. A **file-level copy** of a stopped database is fast to reason about and exact, but it works only between the same major version and CPU architecture, and the service is down for the whole copy.

A **logical dump** (`pg_dump`, `pg_dumpall`, `mysqldump`) works across versions and platforms and can be taken while running, but restoring large data takes far longer and the dump must include roles and other globals. PostgreSQL major upgrades need a dump and restore or `pg_upgrade`; mounting old files under a newer major version fails to start.

For near-zero downtime, build a replica on the new storage, let it catch up and switch over.

Whatever the method, plan the same safeguards: know the size and time it takes from a rehearsal; check free space for the archive and the new copy; preserve numeric ownership and permissions; verify by querying data, not by seeing files; and keep the original volume untouched until the new one has survived real traffic. Once the application writes to the new volume, going back means losing those writes, so decide the point of no return in advance.""",
        diagram="""stop writer -> [pgdata] --tar (ro)--> /srv/backups/pgdata.tgz --> [pgdata-v2]
                  |  kept, untouched                                   |
                  +--------------- rollback path <--- verify queries --+
major version change: dump/restore or pg_upgrade, not a file copy""",
        example="""**Scenario:** move 40 GB to a new volume in a 30-minute window. Rehearse on a copy and verify with counts taken before the stop.

Illustrative output (not captured from a live system):

```bash
$ docker exec db psql -U postgres -d shop -Atc 'select count(*), max(id) from orders'
184223|184911
$ sha256sum /srv/backups/pgdata.tgz > /srv/backups/pgdata.tgz.sha256
$ tar -tzf /srv/backups/pgdata.tgz | grep -c .
21477
```

The count and highest id are written into the change record and compared after the switch. The checksum protects the archive if it is copied to another host, and listing it proves it is readable. In the rehearsal compression was the slow step; skipping gzip made the archive larger but cut the time enough to fit the window with room to roll back. Always time the restore, not only the backup.""",
        commands="""docker system df -v                                   # size of the volume to move
docker exec db pg_dumpall -U postgres > all.sql       # logical backup including roles
docker run --rm -v pgdata:/d:ro alpine du -sh /d      # size on disk
docker run --rm -v pgdata:/src:ro -v pgdata-v2:/dst alpine cp -a /src/. /dst/   # direct copy, writer stopped
docker inspect db -f '{{json .Mounts}}'               # confirm which volume is live
docker exec db pg_isready -U postgres                 # then run data checks, not only this""",
        failures=(
            ("database files are incompatible with server", "PG_VERSION in the data directory against the image tag", "Run the same major version or migrate with dump and restore"),
            ("Database reports corruption or needs recovery after copy", "Whether the writer was stopped during the copy", "Stop the database cleanly and copy again from the original volume"),
            ("Restore fails with no space left on device", "Free space for both the archive and the unpacked data", "Free or add space, or copy directly between volumes"),
            ("Application errors about missing roles after a logical restore", "Whether only one database was dumped", "Restore globals too, for example from pg_dumpall"),
        ),
        real="""A data move is a change request with a rehearsal result, a timed plan, a rollback decision point and named people. The backup system, not an ad hoc tar file, holds a second copy. Monitoring is silenced for the window and then watched closely for errors and latency. Terraform provisions the new disk, Ansible mounts it, and the old volume is deleted days later by a separate reviewed step.""",
        quiz=(
            ("Can PostgreSQL 16 start directly on a PostgreSQL 15 data directory?", "No, a dump and restore or pg_upgrade is required", ("Yes, always", "Only with a read-only mount", "Only inside Compose"), "The on-disk format belongs to a major version."),
            ("Why is the old volume kept after the switch?", "It is the rollback path until the new copy is proven", ("Docker needs it to start", "It holds the container logs", "The new volume is a link to it"), "Delete it later, deliberately."),
            ("What is the best proof a restore succeeded?", "Queries return the data recorded before the move", ("The files exist", "The container is Up", "The archive is large"), "Running is not the same as correct."),
        ),
    ),
    _P + "rollback-release": Entry(
        explain="""The lesson rebuilds the old container from what inspect shows. That works, and it also shows what was missing: if the configuration exists only inside a running container, every rollback is archaeology. In a healthy setup the whole definition (image digest, environment, ports, volumes, networks, limits, restart policy, labels) is in Git, and rolling back is deploying the previous commit.

Three things make rollback hard. **Data changes**: if the new release migrated the database, the old code may not understand the new schema. The expand and contract pattern avoids this by first adding new structures, releasing code that works with both, and removing old structures only after rollback is no longer needed. **Mutable tags**: "the previous version" must be a digest or an immutable tag, or you may pull something else. **Configuration drift**: a setting the new release required, or removed, has to move with it in the right direction.

You can reduce the outage itself. Instead of removing the old container, stop and rename it, or run the new one beside it behind a proxy and move traffic only after a health check passes. Then rollback is switching traffic back, which takes seconds and needs no image pull. Decide before the release what signal triggers rollback and who may make the call.""",
        diagram="""proxy --> orders-blue  (2.0)   <- live
      \\-> orders-green (2.1)   <- start, health check, then switch
bad release: switch back to blue; green is kept for diagnosis
database: expand (old+new work) ... later contract""",
        example="""**Scenario:** keep the evidence and the escape route during a release instead of deleting the old container first.

Illustrative output (not captured from a live system):

```bash
$ docker inspect -f '{{.Image}}' orders
sha256:3c9a1f0b7d2e4a6c8e0f2b4d6a8c0e2f4b6d8a0c2e4f6b8d0a2c4e6f8b0d2a4c
$ docker stop orders && docker rename orders orders-prev
orders
$ docker compose up -d --wait orders
dependency failed to start: container shop-orders-1 is unhealthy
$ docker rm -f shop-orders-1 && docker rename orders-prev orders && docker start orders
```

The health gate failed, so the previous container, with its exact settings, is started again in seconds. Save the failed container's logs before removing it, since they are the only record of why 2.1 did not come up. The image ID is noted first so there is no doubt what was running.""",
        commands="""docker inspect -f '{{.Config.Image}} {{.Image}}' NAME    # reference used and actual image ID
docker inspect NAME > NAME-before.json                   # full record; it may contain secrets
docker logs NAME > NAME-failed.log 2>&1                  # keep evidence before removing
docker rename NAME NAME-prev                             # keep the old container for fast return
docker compose up -d --wait                              # fail the release if health fails
docker compose config --images                           # exactly which references will run""",
        failures=(
            ("Old release crashes after rollback with a database column error", "Which migrations the new release applied", "Use backward-compatible migrations or run the prepared down migration"),
            ("Rolled back tag still runs the new code", "Image ID against the release record", "Deploy by digest and make release tags immutable"),
            ("Image not found when rolling back", "Registry retention and the local image list", "Keep previous releases in the registry and on hosts"),
            ("Old release starts but behaves differently", "Compare environment and mounts with the saved inspect output", "Restore configuration from version control together with the image"),
        ),
        real="""Release records link a change ticket, a Git commit, an image digest and a dashboard. The pipeline has a rollback job that is exercised regularly, because an untested rollback fails at the worst moment. Prometheus error-rate and latency alerts after deployment define the trigger, and database changes are reviewed for backward compatibility. Kubernetes keeps ReplicaSet history and offers `kubectl rollout undo`, with exactly the same database caveat.""",
        quiz=(
            ("What most often makes an application rollback unsafe?", "A database migration the old code cannot read", ("A larger image", "A new container name", "Rotated logs"), "Plan schema changes to be backward compatible."),
            ("Why roll back to a digest rather than a tag?", "A tag may now point to different content", ("Digests pull faster", "Tags cannot be pulled twice", "Digests skip health checks"), "Only a digest is exact."),
            ("What makes a blue and green switch a fast rollback?", "The old version is still running and only traffic moves back", ("Images are rebuilt quicker", "The database is restored automatically", "Containers share one filesystem"), "No pull or recreation is needed."),
        ),
    ),
    _P + "restart-policies": Entry(
        explain="""The lesson sets policies and fixes a loop. The exact behaviour matters in design. `no` never restarts. `on-failure[:N]` restarts after a non-zero exit, optionally up to N times, and does not bring the container back when the daemon restarts. `always` restarts after any exit and also starts a manually stopped container again when the daemon restarts. `unless-stopped` is the same except that a container you stopped stays stopped.

Docker delays successive restarts with an increasing back-off, and a policy takes effect only after the container has started successfully (stayed up for about 10 seconds), which prevents a container that never starts from spinning.

Policies react to **process exit** only. A hung or unhealthy process is left alone. They act on one host; if the host dies nothing moves elsewhere. They do not order startup, so after a reboot an API may start before its database and must retry.

Batch jobs differ from services: a job that finishes successfully must not use `always`. And a restart loop is a symptom to alert on, not a form of resilience: each restart can hide the error, hammer a dependency and fill the log.""",
        diagram="""exit code   no      on-failure     always     unless-stopped
  0          -           -          restart      restart
  != 0       -       restart(<=N)   restart      restart
daemon restart after manual stop: always -> starts again; unless-stopped -> stays down""",
        example="""**Scenario:** after a reboot a service is down although "we set a restart policy". Check what is really configured and whether Docker itself starts at boot.

Illustrative output (not captured from a live system):

```bash
$ docker inspect -f '{{.HostConfig.RestartPolicy.Name}} {{.State.ExitCode}} {{.RestartCount}}' report
on-failure 0 0
$ systemctl is-enabled docker
enabled
```

`on-failure` does not restart containers when the daemon comes back, so a clean shutdown left this service stopped. A long-running service should use `unless-stopped` (`docker update --restart unless-stopped report`, and change the Compose file too). The check for `docker.service` being enabled is the other half: with it disabled, no policy matters. Then test by actually rebooting a non-production host and listing what returns.""",
        commands="""docker inspect -f '{{.Name}} {{.HostConfig.RestartPolicy.Name}}' $(docker ps -aq)   # audit every container
docker update --restart unless-stopped NAME        # change without recreating
docker events --filter event=die --since 1h        # which containers keep exiting and when
docker inspect -f '{{.RestartCount}}' NAME         # loop indicator
docker logs --tail 50 NAME                         # the reason, usually repeated
systemctl is-enabled docker containerd             # needed for anything to return after boot""",
        failures=(
            ("Service stays down after a reboot with on-failure", "Restart policy and last exit code", "Use unless-stopped for long-running services"),
            ("A container stopped on purpose comes back after a daemon restart", "Whether its policy is always", "Use unless-stopped so manual stops are respected"),
            ("A finished batch job runs again and again", "Policy and exit code 0 in events", "Use no or on-failure for jobs that are meant to end"),
            ("Containers return in the wrong order and the API fails once", "Start times and connection errors in its logs", "Make the application retry its dependencies with back-off"),
        ),
        real="""Policy is set in the Compose file or Ansible role, never by hand alone, and a periodic reboot test during patching proves it. Prometheus alerts on restart counts rising, which catches loops that otherwise look like a running service. Where one host's failure is unacceptable, the team moves to an orchestrator: Kubernetes restarts containers with back-off (CrashLoopBackOff) and also reschedules pods to other nodes.""",
        quiz=(
            ("Which policy leaves a manually stopped container stopped after a daemon restart?", "unless-stopped", ("always", "Both always and unless-stopped start it", "Any policy with a retry count"), "always would start it again."),
            ("Does a restart policy act on a container that is hung but still running?", "No, only process exit triggers it", ("Yes, after three failed health checks", "Yes, after 10 seconds", "Only with always"), "Hang detection needs monitoring or an orchestrator."),
            ("Which policy suits a one-off job that should retry a few failures?", "on-failure with a maximum", ("always", "unless-stopped", "always with a delay"), "A successful exit is then left alone."),
        ),
    ),
}
