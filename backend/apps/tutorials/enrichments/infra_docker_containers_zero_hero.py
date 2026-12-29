"""Docker: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "docker-containers-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-images-layers-and-registries": Entry(
        explain="""An image is how you ship a program together with the files it needs, so that the thing tested in CI is byte for byte the thing that runs in production. It is not one big file. An image is a small JSON **config** (environment, entrypoint, user, the list of layer digests), a set of compressed **layers** (tar archives of filesystem changes) and a **manifest** that lists the config and layers by their SHA-256 digests. A multi-platform image adds an **index** that points to one manifest per CPU architecture.

Every object is addressed by the hash of its content. That gives three properties for free: identical layers are stored and transferred once, a download can be verified, and a digest reference such as `name@sha256:...` can never silently change. A **tag** is different: it is a movable pointer kept by the registry. Pushing `shop/web:1.4` twice moves the tag to the new manifest.

When a container starts, the storage driver (usually overlay2) stacks the read-only layers and adds one writable layer on top. Changing a file from a lower layer copies it up first. Deleting a file only writes a marker, so a secret or a large download added in one layer and removed in the next is still inside the image.

A **registry** is an HTTP API (the OCI distribution spec) for pushing and pulling those objects. In production you choose a registry close to the hosts, require authentication, make release tags immutable where the product supports it, scan on push, and set a retention policy, because every build leaves layers behind. If the registry is down, hosts that do not already hold an image cannot start it.""",
        diagram="""docker build                registry                         host
  Dockerfile  ->  layers --push--> index (amd64, arm64)
                                     -> manifest -> config         docker pull
                                                 -> layer A  --->  fetch only missing
                                                 -> layer B        layers, verify digest
tag "1.4" ---- movable pointer ----> manifest digest               overlay: A + B + writable""",
        example="""**Scenario:** web01 and web02 both run `shop/web:1.4`, but only web02 shows a bug fixed last week. The tag was rebuilt and pushed a second time: web01 pulled before the second push and never pulled again, because a tag that already exists locally is not re-checked by `docker run`.

Compare digests, not tags.

Illustrative output (not captured from a live system):

```bash
$ docker image ls --digests registry.example.com/shop/web
REPOSITORY                      TAG   DIGEST                                                                    IMAGE ID       SIZE
registry.example.com/shop/web   1.4   sha256:9b2c1f0e7a4d5c8b6e3f2a1d0c9b8a7f6e5d4c3b2a1f0e9d8c7b6a5f4e3d2c1b   4f1a2b3c4d5e   182MB
```

web02 prints a different digest for the same tag, which settles the question. The fix is not "pull again everywhere" but to stop depending on a moving name: CI records the digest returned by the push, and the deploy file references `registry.example.com/shop/web@sha256:...`. Release tags are made immutable in the registry, and every build gets its own tag (the Git commit is convenient), so two different builds can never share a name.""",
        commands="""docker history --no-trunc IMAGE        # which instruction created each layer and how big it is
docker image inspect IMAGE --format '{{json .RepoDigests}}'   # the digest you should deploy
docker buildx imagetools inspect IMAGE  # platforms in the index; check your CPU is listed
docker pull IMAGE@sha256:<digest>      # fetch exactly one build, whatever tags say
docker system df -v                    # which images and layers use the disk
docker login registry.example.com      # use a credential helper, not a plain config.json""",
        failures=(
            ("manifest unknown: manifest unknown", "List the repository's tags in the registry; check retention rules did not delete it", "Deploy a tag or digest that exists and exempt released images from retention"),
            ("denied: requested access to the resource is denied", "Which registry host and repository the name resolves to, and which account is logged in", "Log in to the right registry with an account that has push or pull rights on that repository"),
            ("exec format error when the container starts", "docker image inspect for Architecture against uname -m on the host", "Build and push a multi-platform image with docker buildx for every CPU you run"),
            ("toomanyrequests: You have reached your pull rate limit", "Whether hosts pull anonymously and directly from Docker Hub", "Authenticate pulls and route them through a pull-through cache"),
        ),
        real="""CI is the only thing that pushes to the production repositories; people have read access. The pipeline builds, scans, signs, pushes to Harbor, Artifactory, ECR or a similar registry, and writes the digest into the deployment repository that Ansible, Compose or a GitOps tool reads. Terraform creates the repositories, their retention rules and the robot accounts. Single sign-on through the identity provider controls who can see them, and Prometheus watches registry availability and storage.

The problems at scale are dull and predictable: storage that grows without retention, a base image that hundreds of services copied and nobody rebuilds after a CVE, and every node pulling a multi-gigabyte image at once during a rollout. Keeping base layers common across services and caching near the hosts fixes most of the last one.""",
        quiz=(
            ("Why does deleting a file in a later Dockerfile instruction not shrink the image?", "The earlier layer still contains it; the later layer only hides it", ("Docker compresses deleted files instead", "Deletion happens only after a push", "The writable layer keeps a backup copy"), "Layers are immutable once created."),
            ("What is the difference between a tag and a digest?", "A tag can be moved to another image; a digest identifies one exact content", ("A tag is local only and a digest is remote only", "A digest is a shorter alias for a tag", "A tag names a layer and a digest names a repository"), "Deploy by digest when you need repeatability."),
            ("Two images share the same base image on one host. How is the base stored?", "Once, because layers are addressed by their content", ("Twice, one copy per image", "Once per running container", "Only in the registry"), "Content addressing deduplicates layers."),
        ),
    ),
    _P + "02-running-containers-and-port-mapping": Entry(
        explain="""A container is an ordinary Linux process with a restricted view. `docker run` asks the daemon (dockerd) to prepare an image's filesystem, then containerd and runc create the process inside new **namespaces** (its own PIDs, network interfaces, mounts, hostname) and inside a **cgroup** that accounts for and limits CPU and memory. There is no guest kernel, which is why containers start in moments and why a kernel flaw affects them all.

The container lives exactly as long as its first process, PID 1. A program that forks into the background and returns makes the container exit. PID 1 also receives `docker stop`: Docker sends SIGTERM, waits (10 seconds by default) and then sends SIGKILL. A shell-form `CMD` can leave a shell as PID 1 that does not pass the signal on, so use the exec form `["nginx", "-g", "daemon off;"]` or run with `--init`.

On the default **bridge** network a container gets a private address that other machines cannot reach. `-p HOST:CONTAINER` publishes a port: Docker adds NAT rules (and may run a `docker-proxy` process) that forward the host port to the container's address. Three facts cause most trouble. `-p 8080:80` listens on all host addresses, not only localhost. Docker writes its own iptables rules, so a published port can be reachable even though ufw appears to block it. And the application must listen on `0.0.0.0` inside the container; a server bound to `127.0.0.1` is unreachable through the mapping. `EXPOSE` in a Dockerfile is documentation and publishes nothing.""",
        diagram="""client --> host 10.0.0.5:8080
               | NAT rule installed by dockerd (-p 8080:80)
               v
        docker0 bridge 172.17.0.1
               | veth pair
               v
        container eth0 172.17.0.2:80  <- process must listen on 0.0.0.0""",
        example="""**Scenario:** an API container is "Up", `-p 8000:8000` is set, yet `curl localhost:8000` on the host answers `curl: (52) Empty reply from server`. Work from the inside out: is the process listening, and on which address?

Illustrative output (not captured from a live system):

```bash
$ docker port api
8000/tcp -> 0.0.0.0:8000
$ docker logs --tail 2 api
INFO:     Started server process [1]
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
```

The mapping is correct and the program is healthy, but it only accepts connections from its own loopback interface. Traffic from the host arrives on the container's `eth0`. The fix is in the start command (`--host 0.0.0.0`), not in Docker. If only this machine should reach the API, restrict it on the host side instead: `-p 127.0.0.1:8000:8000`. Because a container's ports are fixed when it is created, any change to `-p` means removing and recreating the container.""",
        commands="""docker run -d --name web -p 127.0.0.1:8080:80 nginx:1.27   # published to this host only
docker ps --format 'table {{.Names}}\\t{{.Status}}\\t{{.Ports}}'  # 0.0.0.0 means every interface
docker port web                      # the live mappings
sudo ss -ltnp | grep 8080            # who really owns the host port
docker top web                       # processes; PID 1 should be the server, not a shell
docker stop -t 30 web                # allow 30 s for a clean shutdown before SIGKILL
docker inspect -f '{{.State.ExitCode}}' web   # 0 clean, 137 SIGKILL, 143 SIGTERM""",
        failures=(
            ("Bind for 0.0.0.0:8080 failed: port is already allocated", "docker ps for another publisher, then ss -ltnp on the host", "Choose a free host port or stop the process that holds this one"),
            ("Empty reply from server or connection reset on a published port", "Read the listen address in the logs and the container port in the mapping", "Make the application listen on 0.0.0.0 on the port that is mapped"),
            ("docker stop takes the full timeout and the exit code is 137", "docker top to see whether a shell is PID 1", "Use exec-form CMD or ENTRYPOINT, or add --init, so SIGTERM reaches the program"),
            ("A port blocked by ufw is still reachable from outside", "iptables -L DOCKER -n and test from another host", "Publish on 127.0.0.1 behind a reverse proxy or filter in the DOCKER-USER chain"),
        ),
        real="""Few companies expose containers directly. A reverse proxy or load balancer (nginx, HAProxy, Traefik or a cloud load balancer built by Terraform) takes the public traffic and TLS, and containers publish only to localhost or to a private interface. Hosts run containers from a Compose file or a systemd unit managed by Ansible, so no one relies on a command typed from memory.

Monitoring watches container state and restarts (cAdvisor or the daemon's metrics into Prometheus), and logs go to a central store because `docker rm` destroys the local ones. The recurring incidents are two teams claiming the same host port, a database accidentally published to the internet by `-p 5432:5432`, and deployments that drop requests because the application ignores SIGTERM. The last one matters even more once the same image moves to Kubernetes, which stops pods the same way.""",
        quiz=(
            ("What decides how long a container keeps running?", "The lifetime of its first process, PID 1", ("The size of its writable layer", "Whether a port is published", "How long the client stays connected"), "When PID 1 exits, the container stops."),
            ("Which flag makes a service reachable only from the Docker host itself?", "-p 127.0.0.1:8080:80", ("-p 8080:80", "--expose 80", "-P"), "An address before the host port restricts where it listens."),
            ("What does EXPOSE 80 in a Dockerfile do to the host?", "Nothing by itself; it only documents the port", ("Publishes port 80 automatically", "Opens the host firewall", "Makes the process listen on port 80"), "Publishing requires -p or -P at run time."),
        ),
    ),
    _P + "03-volumes-and-bind-mounts": Entry(
        explain="""A container's writable layer is private to that container and disappears when it is removed. Anything that must outlive a release, such as database files or uploads, has to live outside it. Docker offers three kinds of mount.

A **named volume** is a directory that Docker creates and manages (under `/var/lib/docker/volumes` with the local driver). It is addressed by name, so a new container can attach the same data. When an empty named volume is first mounted over a directory that has content in the image, Docker copies that content and its ownership into the volume. A **bind mount** maps a path you choose on the host into the container. It is ideal for configuration files and development, but it ties the container to that host layout, nothing is copied from the image, and the host directory hides whatever the image had there. A **tmpfs** mount lives in memory and is for scratch data or secrets that must not touch disk.

The kernel checks numeric user IDs, not names. A process running as UID 10001 cannot write a directory owned by root just because a user called `app` exists somewhere. On SELinux hosts a bind mount also needs a label: `:z` shares it between containers and `:Z` makes it private to one.

A volume is not a backup and the local driver is tied to one disk on one host. Highly available data needs replication inside the application (a database replica) or network storage through a volume driver, plus backups that are restored as a test. For databases, back up with the database's own tool; copying live files can capture an inconsistent state.""",
        diagram="""container filesystem
  /usr, /app          image layers (read-only) + writable layer (lost on docker rm)
  /var/lib/postgresql/data  <--- named volume "pgdata"  (/var/lib/docker/volumes/...)
  /etc/app/app.conf (ro)    <--- bind mount /srv/app/app.conf from the host
  /run/secrets-scratch      <--- tmpfs (RAM only)""",
        example="""**Scenario:** after an upgrade the database starts empty. The old run command used `-v pgdata:/var/lib/postgresql/data`; the new Compose file declares a volume also called `pgdata`. Compose prefixes volume names with the project name, so it created `shop_pgdata`, a brand new empty volume. The data was never lost.

Illustrative output (not captured from a live system):

```bash
$ docker volume ls
DRIVER    VOLUME NAME
local     pgdata
local     shop_pgdata
$ docker run --rm -v pgdata:/d:ro alpine ls /d
PG_VERSION
base
global
pg_wal
```

The old volume holds a PostgreSQL cluster; the new one was just initialised. Point Compose at the existing volume by declaring it `external: true` with `name: pgdata`, and stop before running `docker compose down -v` or `docker volume prune -a`, either of which can destroy data. Before changing anything, take a dump from a container that mounts the old volume.""",
        commands="""docker volume ls                              # watch for project prefixes such as shop_
docker volume inspect pgdata                  # Mountpoint and driver
docker inspect db --format '{{json .Mounts}}' # what is really mounted where, and whether RW
docker run --rm -v pgdata:/d:ro -v "$PWD":/b alpine tar czf /b/pgdata.tgz -C /d .   # cold backup, stop the writer first
docker run -d --mount type=bind,src=/srv/app/app.conf,dst=/etc/app/app.conf,readonly IMAGE  # fails if src is missing
docker volume prune                           # read the list before confirming""",
        failures=(
            ("Permission denied writing to a mounted directory", "id inside the container against ls -ln on the data", "Give the volume to the numeric UID the process runs as"),
            ("Application starts with empty data after a redeploy", "docker inspect the Mounts and docker volume ls for a second, prefixed volume", "Attach the original volume by its exact name, declared external in Compose"),
            ("Files the image shipped have vanished from a directory", "Whether a bind mount covers that path", "Mount a single file or a different path, or use a named volume that is initialised from the image"),
            ("A missing host path becomes an empty directory and the program fails to read its config", "ls -ld on the host path used with -v", "Use --mount type=bind, which refuses to start when the source does not exist"),
        ),
        real="""Stateless services hold no volumes at all: uploads go to object storage and state to a managed or replicated database. Where a host does keep data, Terraform provisions the disk, Ansible mounts it and places the volume or bind path on it, and the backup system runs the database's dump on a schedule and restores it into a scratch container to prove it works. Node exporter alerts on filesystem usage long before the volume disk fills.

Change control treats any command containing `down -v` or `volume prune` as destructive. When the service later moves to Kubernetes, named volumes become PersistentVolumeClaims and the same questions return: who owns the files (fsGroup and runAsUser), which storage class, and how the backup is restored.""",
        quiz=(
            ("What happens when an empty named volume is mounted over a directory that has files in the image?", "The files and their ownership are copied into the volume", ("The image files are deleted", "The volume stays empty and hides them", "The container refuses to start"), "Bind mounts do not copy; empty named volumes do."),
            ("Why can copying a live database's files give a broken backup?", "Files change while being read, so the copy is not one consistent point in time", ("Volumes are encrypted while in use", "Docker locks the files against reading", "tar cannot read files owned by another UID"), "Use the database's dump or snapshot tooling, or stop it."),
            ("On an SELinux host, what does the :Z mount suffix do?", "Relabels the content so only this container may use it", ("Mounts it read-only", "Compresses the data", "Copies it into a named volume"), "Lowercase z shares the label between containers."),
        ),
    ),
    _P + "04-dockerfile-best-practices": Entry(
        explain="""A Dockerfile is a build program, and BuildKit runs it as a graph of steps with a cache. For each step it checks whether the instruction and its inputs (for `COPY`, the checksums of the copied files) are unchanged; the first miss invalidates every step that depends on it. Order therefore matters: copy the dependency manifest, install, then copy source, so that editing one line of code does not reinstall every library.

**Multi-stage builds** separate building from running. A first stage holds compilers and dev headers; the final stage starts from a small base and copies only the artefacts with `COPY --from=`. The result is smaller, downloads faster and contains fewer packages for a scanner to flag. Small is not automatically better: Alpine uses musl rather than glibc, which can break or slow some compiled dependencies, while distroless images have no shell to debug with.

Reproducibility needs pinned base versions (ideally by digest) and lock files for language packages. Pinning has a cost: someone or something has to move the pin when fixes arrive.

Security rules are few and firm. Never pass a password with `ARG` or `ENV`; both remain visible in the image metadata. Use `RUN --mount=type=secret`, which exposes the file only for that step. Set a numeric `USER`. Add a `.dockerignore` so `.git`, `.env` and local caches never enter the build context. Use exec-form `ENTRYPOINT`/`CMD` so signals reach the application. Run `apt-get update` in the same `RUN` as the install, or a cached index will one day request packages that no longer exist.""",
        diagram="""stage "build": base + toolchain -> COPY lockfile -> install deps -> COPY src -> compile
                                                                          |
                                                              COPY --from=build
                                                                          v
stage final:   slim base --------------------------------------> app only, USER 10001""",
        example="""**Scenario:** a Python service image is 1.4 GB and every commit takes eight minutes to build. `docker history` shows one layer with compilers and another with `COPY . .` placed before `pip install`. The rewrite:

```dockerfile
# syntax=docker/dockerfile:1
FROM python:3.12-slim AS build
WORKDIR /app
RUN python -m venv /venv
COPY requirements.txt .
RUN /venv/bin/pip install --no-cache-dir -r requirements.txt

FROM python:3.12-slim
RUN useradd --system --uid 10001 app
COPY --from=build /venv /venv
WORKDIR /app
COPY . .
USER 10001
CMD ["/venv/bin/python", "-m", "shop"]
```

Illustrative output (not captured from a live system):

```bash
$ docker build -t shop:new .
 => CACHED [build 4/5] COPY requirements.txt .
 => CACHED [build 5/5] RUN /venv/bin/pip install --no-cache-dir -r requirements.txt
 => [stage-1 5/5] COPY . .
```

The dependency layers are now reused unless `requirements.txt` changes, and the toolchain stage is not shipped.""",
        commands="""docker build --progress=plain -t app:dev .      # which steps say CACHED and which rerun
docker build --check .                          # built-in lint of the Dockerfile (recent Docker)
docker history app:dev                          # large layers and the instruction that made them
docker build --secret id=npmrc,src="$HOME/.npmrc" .   # pair with RUN --mount=type=secret,id=npmrc
docker image inspect app:dev -f '{{.Config.User}}'    # empty means root
docker build --pull --no-cache .                # periodic clean rebuild to pick up base fixes""",
        failures=(
            ("Dependencies reinstall on every code change", "Position of COPY . . relative to the install step", "Copy only the manifest and lock file, install, then copy the source"),
            ("failed to compute cache key: \"/config.yml\": not found", "Build context directory and the .dockerignore rules", "Put the file inside the build context and stop ignoring it"),
            ("A token is visible in docker history or docker inspect", "docker history --no-trunc and the Env in inspect", "Revoke the token and use a BuildKit secret mount instead of ARG or ENV"),
            ("E: Unable to locate package during a cached build", "Whether apt-get update is in a separate RUN", "Run apt-get update and install in one instruction"),
        ),
        real="""Platform teams publish a few hardened base images, rebuilt on a schedule, and application Dockerfiles start FROM them. A bot such as Renovate or Dependabot raises a pull request when a base digest or package moves. CI runs a Dockerfile linter, builds with a registry cache so fresh runners are still fast, scans, and refuses images that run as root; an admission policy in the cluster enforces the same rule a second time.

At scale the pain is drift: hundreds of services with their own copy-pasted Dockerfile and an unpatched base. A shared template, base images owned by one team and an inventory of which image uses which base turn a critical CVE from a week of hunting into one rebuild campaign.""",
        quiz=(
            ("Why is ARG DB_PASSWORD an unsafe way to pass a build secret?", "The value can be read back from the image history", ("ARG values are printed only on Windows", "ARG is ignored by BuildKit", "It makes the layer uncacheable"), "Use a secret mount, which leaves no trace in layers."),
            ("What does a multi-stage build remove from the final image?", "Anything from earlier stages that is not copied across", ("All environment variables", "The base image layers", "Files listed in .gitignore"), "Only the last stage becomes the image."),
            ("A cached RUN apt-get update layer is reused for months. What is the risk?", "Later installs use a stale index and fail or get old packages", ("The layer expires and the build stops", "Docker downloads the index twice", "The image can no longer be pushed"), "Keep update and install together."),
        ),
    ),
    _P + "05-compose-multi-service-stacks": Entry(
        explain="""Real applications are several containers that must agree on names, networks, storage and configuration. Docker Compose describes that set in one YAML file and reconciles the engine to it. `docker compose up -d` compares the file with what is running and creates, recreates or leaves alone each container.

The unit is a **project**, named after the directory unless you set `name:` or `-p`. It prefixes networks, volumes and containers, so two copies of a stack can run side by side. Every project gets a default network with DNS, so `api` reaches the database simply as `db:5432`, using the container port, not any published one.

Start order is the classic trap. Plain `depends_on` only waits for a container to start, not for the service inside to accept connections. Give the dependency a `healthcheck` and use `condition: service_healthy`, and still make the application retry, because the database can restart at any time later.

Configuration has two layers that are easy to confuse: `.env` next to the file substitutes `${VAR}` into the YAML, while `environment:` and `env_file:` set variables inside containers. Environment variables show up in `docker inspect`, so mount sensitive values as `secrets:` files where the application can read them. Override files or `profiles` cover the differences between development and production.

Compose manages one host. It restarts containers according to `restart:` but does not move them to another machine when the host dies. When you need that, you need a cluster scheduler.""",
        diagram="""project "shop"
  proxy (ports 443) --frontend net--> api --backend net--> db (volume shop_dbdata)
                                       |                    ^ healthcheck: pg_isready
                                       +--> redis           |
                        api depends_on db: condition: service_healthy""",
        example="""**Scenario:** on a cold start the API exits with `connection refused` to the database about half the time. The database takes several seconds to initialise and `depends_on` did not wait for readiness.

```yaml
services:
  api:
    image: registry.example.com/shop/api:2.3
    depends_on:
      db:
        condition: service_healthy
    restart: unless-stopped
  db:
    image: postgres:16
    environment:
      POSTGRES_PASSWORD_FILE: /run/secrets/dbpw
    secrets: [dbpw]
    volumes: ["dbdata:/var/lib/postgresql/data"]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres -h 127.0.0.1"]
      interval: 5s
      retries: 10
secrets:
  dbpw: {file: ./secrets/dbpw}
volumes:
  dbdata:
```

Illustrative output (not captured from a live system):

```bash
$ docker compose up -d
 ✔ Container shop-db-1   Healthy
 ✔ Container shop-api-1  Started
```""",
        commands="""docker compose config                 # the file after substitution; catches indentation and unset variables
docker compose up -d --wait           # return only when services are running or healthy
docker compose ps                     # State and health per service
docker compose logs -f --tail 50 api  # one service's output
docker compose pull && docker compose up -d   # release: recreates only what changed
docker compose down                   # removes containers and networks; -v also deletes volumes""",
        failures=(
            ("Application cannot connect to db on a cold start", "docker compose ps health column and the timing in both logs", "Add a healthcheck with condition service_healthy and retry in the application"),
            ("WARN The variable is not set. Defaulting to a blank string", "docker compose config and the .env file in the project directory", "Define the variable or use the ${VAR:?message} form so the run fails loudly"),
            ("Connection refused to localhost from one service to another", "The connection string inside the calling container", "Use the service name and the container port instead of localhost"),
            ("A changed environment value has no effect after docker compose restart", "docker inspect the running container's Env", "Run docker compose up -d so the container is recreated with the new configuration"),
        ),
        real="""Compose is common for developer machines, CI integration tests and small single-host production systems. The file lives in Git beside the application; production uses the same file plus an override, with image digests supplied by the pipeline. Ansible copies the files and secrets to the host and runs `docker compose up -d --wait`, and a failed wait fails the deployment. Secrets come from a vault at deploy time, never from the repository.

Monitoring treats each service's health and restart count as a signal, and the host itself is the single point of failure: keep backups off the machine and be able to rebuild it from Terraform and Ansible. Teams that outgrow this usually translate the file into Kubernetes Deployments, Services and claims rather than lifting it across unchanged.""",
        quiz=(
            ("What does depends_on without a condition guarantee?", "The dependency container was started before this one", ("The dependency is ready to accept connections", "Both containers restart together", "The dependency passed its healthcheck"), "Readiness needs service_healthy."),
            ("api must reach a database published as 15432:5432. Which address does it use?", "db:5432", ("db:15432", "localhost:15432", "localhost:5432"), "Containers on the same network use the service name and container port."),
            ("Which command shows the YAML after variables are substituted?", "docker compose config", ("docker compose ps", "docker compose top", "docker compose events"), "Run it in CI to catch mistakes."),
        ),
    ),
    _P + "06-networking-and-service-discovery": Entry(
        explain="""Each container normally gets its own network namespace. Docker connects it to a **network** through a driver. `bridge` builds a virtual switch on the host and NATs outbound traffic; `host` removes the isolation so the process uses the host's interfaces; `none` leaves only loopback; `overlay` spans several hosts in Swarm; `macvlan` puts the container directly on the physical LAN with its own MAC address.

The important split is between the **default bridge** and **user-defined bridges**. On a user-defined network Docker runs an embedded DNS server, reachable at `127.0.0.11` inside the container, that resolves container names, Compose service names and aliases to current addresses. The default bridge offers no name resolution. Addresses change on every recreation, so configuration should hold names, never IPs.

Networks are also the isolation boundary: containers on different bridge networks cannot talk unless one is attached to both. A sensible layout has a frontend network for the proxy and API, and a backend network, optionally `internal: true` to cut external access, for the API and database. The database publishes no port at all.

Watch two production hazards. Docker picks subnets from its default pools and can collide with a corporate VPN or office range, which makes part of the company unreachable from that host; set `default-address-pools` in `daemon.json`. And an MTU larger than the underlying network (VPNs, overlays, some clouds) produces the confusing symptom where small requests work and large ones hang.""",
        diagram="""          host eth0
              | NAT / published 443
   frontend bridge: [proxy] ---- [api]
                                   |        DNS 127.0.0.11 answers "db", "api"
   backend bridge (internal):    [api] ---- [db]      no published ports""",
        example="""**Scenario:** `api` logs `could not translate host name "db" to address`. Both containers were started with plain `docker run`, so both sit on the default bridge, which has no DNS for container names. They can ping each other by IP, which hides the cause.

Illustrative output (not captured from a live system):

```bash
$ docker network create backend
7c1a4e0f9b2d
$ docker network connect backend db
$ docker network connect backend api
$ docker exec api getent hosts db
172.19.0.2      db
```

The name now resolves. Connecting is live, but make it permanent in the Compose file or the next recreation loses it. Then remove the old `-p 5432:5432`: the database never needed to be reachable from outside the backend network, and verify from another machine that the port is closed.""",
        commands="""docker network ls                                  # which networks and drivers exist
docker network inspect backend                     # subnet and the containers attached
docker exec api getent hosts db                    # does the name resolve, and to what
docker run --rm --network container:api nicolaka/netshoot ss -ltn   # debug a shell-less image from a tools container
sudo iptables -t nat -L DOCKER -n                  # the published-port rules Docker installed
docker network create --subnet 10.201.0.0/24 --internal backend     # no route out""",
        failures=(
            ("could not translate host name: Name or service not known", "docker inspect both containers for a shared user-defined network", "Attach both to the same user-defined network and use the name"),
            ("Host loses access to an office or VPN subnet after Docker starts", "ip route for a docker bridge overlapping that range", "Set default-address-pools in daemon.json and recreate the networks"),
            ("Small requests work but large transfers hang", "Compare the interface MTU on host and container; test with ping and don't-fragment sizes", "Set the network MTU to match the underlying path"),
            ("A container cannot resolve any external name", "cat /etc/resolv.conf inside, and the host resolver configuration", "Configure reachable DNS servers for the daemon with the dns key in daemon.json"),
        ),
        real="""Network design is agreed with the people who own the corporate address plan before hosts are built, and `daemon.json` with its address pools is laid down by Ansible from the first boot. The firewall team sees traffic leaving with the host's address, because bridge networking NATs it, so per-container rules are not possible upstream.

Across several hosts, bridge networks stop helping: teams either put a load balancer and DNS (or a service registry such as Consul) in front of published ports, or move to Kubernetes, where every pod gets an address, Services and CoreDNS replace Docker's embedded DNS and NetworkPolicy replaces "different networks". Knowing that mapping makes the migration much less surprising.""",
        quiz=(
            ("Which containers can resolve each other by name without extra configuration?", "Those on the same user-defined network", ("Any two containers on one host", "Those on the default bridge", "Those that publish ports"), "The embedded DNS serves user-defined networks."),
            ("What does --network host change?", "The container shares the host's network stack, so -p is not used", ("The container gets a public IP", "Ports are published automatically to a new address", "DNS for container names is added"), "There is no separate namespace to map into."),
            ("Why avoid putting a container IP address in configuration?", "It can change whenever the container is recreated", ("Docker encrypts traffic to IPs", "IPs work only from the host", "The DNS server blocks direct IPs"), "Names are stable; addresses are not."),
        ),
    ),
    _P + "07-resource-limits-and-health-checks": Entry(
        explain="""By default a container may use all the CPU and memory of its host, so one leaking process can starve everything else. Limits are enforced by Linux **cgroups**.

**Memory** is a hard ceiling (`--memory`). Going over it makes the kernel OOM killer end a process in that container, usually visible as exit code 137 and `State.OOMKilled=true`. `--memory-swap` is memory plus swap in total; setting it equal to `--memory` disables swap for the container. **CPU** behaves differently: `--cpus=1.5` sets a quota per scheduling period, and a process that uses it up is throttled, not killed, which shows as latency. `--cpu-shares` is only a relative weight under contention. `--pids-limit` stops fork bombs.

Runtimes read these limits differently. Recent JVMs size the heap from the cgroup limit; some libraries still count host CPUs and start far too many threads. Leave headroom: the limit covers heap, native memory, thread stacks and page cache charged to the group.

A **health check** is a command Docker runs inside the container on an interval. After `retries` consecutive failures the state becomes `unhealthy`; `start-period` gives slow starters grace. On a plain engine an unhealthy container is **not** restarted: restart policies react to process exit only. Swarm replaces unhealthy tasks, Compose can order startup on health, and Kubernetes ignores the Dockerfile `HEALTHCHECK` entirely in favour of its own probes.

A good check is cheap and tests this service, not its whole dependency chain, or one database hiccup marks every container sick at once.""",
        diagram="""cgroup (memory.max, cpu.max, pids.max)
  process exceeds memory -> OOM kill -> exit 137 -> restart policy may restart it
  process exceeds CPU    -> throttled until next period -> slow, still running
HEALTHCHECK: starting -> healthy <-> unhealthy   (reported only; no restart on a plain engine)""",
        example="""**Scenario:** `reports` restarts every few hours. The limit is 300 MB and the host has plenty free, so host graphs look fine.

Illustrative output (not captured from a live system):

```bash
$ docker inspect -f '{{.State.OOMKilled}} {{.State.ExitCode}} {{.RestartCount}}' reports
true 137 6
$ docker stats --no-stream --format '{{.Name}} {{.MemUsage}} {{.PIDs}}' reports
reports 271MiB / 300MiB 24
```

It is the container's own limit, not host pressure. The options are to raise the limit, reduce concurrency (each worker holds a report in memory) or stream the report instead of building it whole. Watching memory over several hours distinguishes a plateau near the limit, which needs a bigger limit, from a steady climb, which is a leak that a bigger limit only postpones. Here it plateaued at about 420 MB after a test with 768 MB, so the limit was set to 640 MB and a health check added to catch hangs, with an external monitor acting on it.""",
        commands="""docker run -d --memory 512m --memory-swap 512m --cpus 1 --pids-limit 200 IMAGE   # bounded container
docker stats --no-stream                       # MEM USAGE / LIMIT and PIDS per container
docker update --memory 768m --memory-swap 768m NAME     # change a running container
docker inspect -f '{{json .State.Health}}' NAME         # last health probe outputs and exit codes
cat /sys/fs/cgroup/memory.events               # inside the container on cgroup v2: oom_kill count
docker events --filter event=health_status     # transitions as they happen""",
        failures=(
            ("Container exits with code 137 and OOMKilled true", "docker inspect State and docker stats history against the limit", "Raise the limit within host capacity or reduce the application's memory use"),
            ("Latency spikes while CPU usage looks modest", "cpu.stat in the cgroup for nr_throttled and throttled_usec", "Raise the CPU quota or reduce the thread pool to match it"),
            ("Status stays unhealthy although the service answers from outside", "The Health log in docker inspect, often showing curl: not found", "Use a check command that actually exists in the image"),
            ("A container is unhealthy for days and nothing happens", "docker ps shows unhealthy with a long uptime", "Alert on health state or have an orchestrator act, since restart policies ignore it"),
        ),
        real="""Limits are set from measurements, not guesses: run a load test, take the observed peak plus headroom, and review against Prometheus data from cAdvisor after a few weeks. Alerts fire on memory near the limit, on OOM kills, on CPU throttling and on rising restart counts, each pointing to a runbook. The sum of memory limits on a host is kept below physical memory with room for the operating system.

The same numbers carry into Kubernetes as `requests` and `limits`, where requests additionally drive scheduling. Teams that never set limits on Docker hosts usually discover sizing problems all at once during that migration, so it pays to start early and keep the values in the Compose file or Ansible role under review.""",
        quiz=(
            ("A container reaches its --cpus quota. What happens?", "It is throttled until the next period", ("It is killed with exit code 137", "It is restarted by the daemon", "Its memory limit is lowered"), "CPU is compressible; memory is not."),
            ("On a single Docker engine, what happens to a container that turns unhealthy?", "Its status changes, but it keeps running", ("It is restarted by restart=always", "It is removed and recreated", "Its ports are unpublished"), "Restart policies react to exits, not health."),
            ("What does setting --memory-swap equal to --memory do?", "Prevents the container from using swap", ("Doubles the usable memory", "Removes the memory limit", "Reserves swap before start"), "The value is the total of memory and swap."),
        ),
    ),
    _P + "08-security-scanning-and-rootless-mode": Entry(
        explain="""Container security has three separate questions: what is inside the image, what the process may do, and what the daemon itself can do.

A **scanner** (Trivy, Grype, Docker Scout) lists the operating-system packages and language libraries in an image and matches their versions against vulnerability databases. It finds known problems only, and results change without any change to the image as new advisories are published, so images in production must be rescanned, not just at build. Prioritise by whether a fix exists, whether the flaw is exploited and whether the component is reachable.

At **run time**, shrink privileges: a non-root `USER`, `--cap-drop ALL` plus the one capability needed, `--security-opt no-new-privileges`, `--read-only` with a tmpfs for scratch space, and the default seccomp and AppArmor or SELinux profiles left on. `--privileged` removes nearly all of this, and mounting `/var/run/docker.sock` hands the container control of the host.

The **daemon** normally runs as root, so membership of the `docker` group is effectively root. **Rootless mode** runs dockerd and containers as an ordinary user inside a user namespace: root in the container maps to that user on the host, limiting what an escape can reach. It has trade-offs: ports below 1024 need extra host configuration, some storage and network features are restricted, and resource limits need cgroup v2 with delegation. `userns-remap` is a different, weaker measure that keeps a root daemon but maps container users to unprivileged host IDs.""",
        diagram="""build -> scan (fail on fixable CRITICAL) -> sign -> registry -> rescan daily
run:   USER 10001 | cap-drop ALL | no-new-privileges | read-only | seccomp | AppArmor/SELinux
daemon: rootful  dockerd(root)      -> container root == host root if it escapes
        rootless dockerd(user 1000) -> container root == user 1000 on the host""",
        example="""**Scenario:** the pipeline gate blocks a release with a critical finding. Blindly ignoring it or blindly blocking both fail. Read what it is.

Illustrative output (not captured from a live system):

```bash
$ trivy image --severity CRITICAL --ignore-unfixed --exit-code 1 shop/api:2.4
shop/api:2.4 (debian 12)
Total: 1 (CRITICAL: 1)
| Library  | Vulnerability  | Installed Version | Fixed Version   |
| libssl3  | CVE-XXXX-NNNNN | 3.0.x-old         | 3.0.x-patched   |
```

A fixed version exists, so the package comes from a stale base layer. Rebuild with `docker build --pull --no-cache`, rescan, and release the rebuilt image. If no fix existed, the decision would be recorded as a time-limited exception in an ignore file with an owner and an expiry date, after checking whether the vulnerable code is even used. Removing packages the application does not need (curl, shells, build tools) reduces how often this happens.""",
        commands="""trivy image --severity HIGH,CRITICAL --ignore-unfixed IMAGE   # actionable findings only
docker run --rm --cap-drop ALL --security-opt no-new-privileges --read-only --tmpfs /tmp IMAGE   # hardened run
docker inspect -f '{{.HostConfig.Privileged}} {{.Config.User}}' NAME    # true or an empty user are findings
docker ps -q | xargs docker inspect -f '{{.Name}} {{range .Mounts}}{{.Source}} {{end}}' | grep docker.sock   # socket exposure
dockerd-rootless-setuptool.sh install        # set up rootless mode for the current user
docker info -f '{{.SecurityOptions}}'        # look for rootless, seccomp, apparmor or selinux""",
        failures=(
            ("Operation not permitted after dropping all capabilities", "Which system call or action failed in the log", "Add back only the single capability that action needs"),
            ("Read-only file system errors after enabling --read-only", "The path named in the error", "Mount a tmpfs or volume at exactly the directories the program writes"),
            ("Rootless Docker cannot expose privileged port 80", "sysctl net.ipv4.ip_unprivileged_port_start", "Publish a high port behind a proxy or lower the unprivileged port start deliberately"),
            ("Pipeline suddenly fails on an image that did not change", "Date of the advisory against the image build date", "Rebuild on the patched base and record a dated exception only if no fix exists"),
        ),
        real="""Security and platform teams agree a written policy: which severity blocks a build, how long each severity may stay unfixed, and who can approve an exception. CI scans and generates an SBOM, the registry rescans stored images, and findings open tickets for the owning team, found through image labels. The SIEM receives daemon audit events, and hosts follow a benchmark such as the CIS Docker Benchmark, applied by Ansible.

The hard part at scale is noise. A single old base image can produce thousands of findings across services, so fixing the base clears most of them. The runtime settings above translate directly into a Kubernetes securityContext and the Pod Security Standards, which an admission controller enforces.""",
        quiz=(
            ("Why is adding a user to the docker group a serious grant?", "They can start a container that controls the host as root", ("They can only read other users' logs", "They gain access to the registry password", "They can change the host kernel version"), "Access to the daemon socket is equivalent to root."),
            ("Why rescan images that are already deployed?", "New advisories apply to unchanged images", ("Layers decay over time", "The scanner removes old packages", "Digests change every week"), "The database changes even when the image does not."),
            ("In rootless mode, what is container root on the host?", "The unprivileged user that runs the daemon", ("Host root", "The nobody account only", "The docker group"), "A user namespace provides the mapping."),
        ),
    ),
    _P + "09-ci-cd-image-pipelines": Entry(
        explain="""A pipeline turns a commit into an image that can be traced, verified and promoted. The central rule is **build once, promote the same digest**: test, staging and production run identical bytes, and only configuration differs. Rebuilding per environment means production runs something nobody tested.

The stages are: lint and unit test; build with BuildKit (`docker buildx`); run the image and test it; scan and produce an SBOM; push; sign the digest; then update the deployment definition to that digest. Tag with something unique such as the commit SHA, and add a human version tag on release.

CI runners are usually fresh machines with empty caches, so export the cache with `--cache-to` and import it with `--cache-from` (to a registry or the CI cache), or every build starts from nothing. Multi-platform images need `--platform linux/amd64,linux/arm64`; emulated cross-builds are slow, native runners or cross-compilation are faster.

The build job is a high-value target. Mounting the host's Docker socket into a job gives it root on the runner; Docker-in-Docker needs a privileged container; daemonless or rootless builders reduce that. Use short-lived credentials (OIDC federation to the registry) instead of a stored password, never expose push credentials to builds from untrusted forks, and pass build secrets with secret mounts.

Deployment should be able to go back as easily as forward: the previous digest is recorded in Git, so rollback is a revert.""",
        diagram="""commit -> CI: test -> buildx build (cache) -> scan + SBOM -> push :<sha> -> sign digest
                                                                  |
                 deploy repo: image@sha256:... (staging) --approve--> same digest (prod)
                 rollback = revert that line""",
        example="""**Scenario:** builds take 14 minutes on hosted runners although only application code changes. The log shows every dependency step running each time because the runner has no local cache.

Illustrative output (not captured from a live system):

```bash
$ docker buildx build --push -t registry.example.com/shop/api:8f3a2c1 \\
    --cache-from type=registry,ref=registry.example.com/shop/api:cache \\
    --cache-to type=registry,ref=registry.example.com/shop/api:cache,mode=max .
 => importing cache manifest from registry.example.com/shop/api:cache
 => CACHED [build 3/4] RUN pip install -r requirements.txt
 => pushing manifest for registry.example.com/shop/api:8f3a2c1
```

`mode=max` also caches intermediate stages of a multi-stage build, which matters here because the expensive install is in the build stage. This needs a builder that supports cache export (for example the docker-container driver). The job then reads the pushed digest from `--metadata-file` and commits it to the deployment repository, so the thing that is deployed is exactly the thing that was scanned.""",
        commands="""docker buildx create --use --name ci                    # builder with cache export and multi-platform
docker buildx build --platform linux/amd64,linux/arm64 -t REPO:SHA --push .
docker buildx build --metadata-file meta.json -t REPO:SHA --push .    # meta.json holds the pushed digest
docker buildx build --sbom=true --provenance=true -t REPO:SHA --push . # attach attestations
docker buildx imagetools create -t REPO:1.4.0 REPO@sha256:<digest>    # promote by retagging, no rebuild
cosign sign REPO@sha256:<digest>                        # sign the digest, not a tag""",
        failures=(
            ("Every CI build reinstalls all dependencies", "Build log for CACHED lines and a cache import step", "Export and import the BuildKit cache through a registry or the CI cache"),
            ("Cannot connect to the Docker daemon at unix:///var/run/docker.sock", "Whether the job has a daemon or builder available", "Give the job a builder service designed for CI instead of assuming a local daemon"),
            ("unauthorized: authentication required on push", "Token scope and lifetime, and which job step logged in", "Log in within the job using a short-lived credential with push rights on that repository"),
            ("Production behaves differently from staging with the same version tag", "Compare the digests running in each environment", "Promote one digest through environments instead of rebuilding"),
        ),
        real="""The pipeline (GitHub Actions, GitLab CI or Jenkins) is the only path to production. Branch protection and required reviews are the change control, the image signature is verified at admission, and the deployment repository gives the audit trail: who approved which digest and when. Terraform creates the registry, the OIDC trust and the runner pool. Deployment events are sent to Grafana as annotations so an error spike can be lined up with a release.

What goes wrong at scale: runner disks filling with layers, shared mutable caches letting one project poison another, registry storage growing without cleanup of cache and untagged images, and teams copying pipeline YAML that drifts. A shared reusable workflow owned by the platform team fixes the last one.""",
        quiz=(
            ("What does build once, promote the same digest protect against?", "Production running bytes that were never tested", ("The registry running out of space", "Developers reading the source", "Slow image pulls on new hosts"), "A rebuild can pick up different packages."),
            ("Why do fresh CI runners need an exported build cache?", "They start with no local layer cache", ("BuildKit disables caching in CI", "Caches are tied to branch names", "Registries reject cached layers"), "Import it with --cache-from."),
            ("What is the risk of mounting the host Docker socket into a build job?", "The job can take control of the runner host", ("Builds become single-platform", "Images cannot be pushed", "The layer cache is lost"), "The socket is a root-equivalent API."),
        ),
    ),
    _P + "10-production-orchestration-handoff-to-kube": Entry(
        explain="""Docker and Compose manage containers on one machine. Production usually needs more: replacing failed containers on another host, running several replicas behind one address, rolling out without downtime, scheduling by available resources and storing configuration centrally. That is orchestration, and Kubernetes is the common choice.

The good news is that the artefact does not change. Images built with Docker are OCI images and run on containerd or CRI-O. Kubernetes removed its dockershim adapter in version 1.24, so nodes no longer need the Docker engine, but images and Dockerfiles are unaffected.

What changes is the description around the image. A Compose service becomes a **Deployment** (replicas and rolling updates) plus a **Service** (stable name and virtual IP). Published ports become a Service or Ingress/Gateway. Named volumes become **PersistentVolumeClaims**. Environment files become **ConfigMaps** and **Secrets**. `depends_on` has no equivalent: each program must retry, with init containers only for special cases. The Dockerfile `ENTRYPOINT` maps to `command` and `CMD` to `args`; `HEALTHCHECK` is ignored, replaced by liveness, readiness and startup probes.

So the handoff is mostly about application behaviour. It must log to stdout, stop cleanly on SIGTERM, tolerate being restarted anywhere, keep no local state, run as a non-root numeric user, and state how much CPU and memory it needs. An image that already does these things moves easily; one that writes to its own filesystem or assumes a fixed IP does not.""",
        diagram="""Compose (one host)                 Kubernetes (cluster)
  service api          ->  Deployment api (3 replicas) + Service api
  ports 443:8000       ->  Ingress or Gateway -> Service
  volume dbdata        ->  PersistentVolumeClaim
  env_file             ->  ConfigMap + Secret
  healthcheck          ->  startup / readiness / liveness probes
  restart: unless-stopped -> controller keeps desired replica count""",
        example="""**Scenario:** the API team hands its Compose service to the platform team. The first deployment loops: `kubectl get pods` shows `CreateContainerConfigError`, then, once fixed, requests fail during every rollout.

Illustrative output (not captured from a live system):

```bash
$ kubectl get pods
NAME                   READY   STATUS                       RESTARTS   AGE
api-6d9f7c5b8d-2xkqp   0/1     CreateContainerConfigError   0          40s
$ kubectl describe pod api-6d9f7c5b8d-2xkqp | tail -1
  Warning  Failed  ...  Error: secret "api-db" not found
```

The `.env` file never existed in the cluster; create the Secret from the company's secret store. The rollout errors had a different cause: no readiness probe, so new pods received traffic before they were listening. Adding a probe on `/ready` and handling SIGTERM to finish in-flight requests removed them. Generate a first draft with `docker compose config` and write the manifests deliberately; automatic converters do not know your probes or resource needs.""",
        commands="""docker image inspect IMAGE -f '{{.Config.User}} {{json .Config.Entrypoint}} {{json .Config.Cmd}}'   # what Kubernetes will run
docker stop -t 30 NAME; docker inspect -f '{{.State.ExitCode}}' NAME   # 137 means SIGTERM was ignored
docker run --read-only --tmpfs /tmp --user 10001 IMAGE                 # rehearse a restricted pod
kubectl create deployment api --image=REPO@sha256:<digest> --dry-run=client -o yaml   # skeleton manifest
kubectl rollout status deployment/api                                  # watch the release
kubectl describe pod POD                                               # events explain scheduling and config errors""",
        failures=(
            ("ImagePullBackOff although docker pull works on a laptop", "kubectl describe pod events for the registry error", "Give the pod an imagePullSecret or node identity with pull access"),
            ("CreateContainerConfigError", "Events naming the missing ConfigMap or Secret", "Create the referenced object in the same namespace before deploying"),
            ("Requests fail during every rolling update", "Readiness probe and the application's SIGTERM handling", "Add a readiness probe and drain in-flight work on SIGTERM"),
            ("container has runAsNonRoot and image has non-numeric user", "Config.User of the image", "Set a numeric USER in the Dockerfile or runAsUser in the pod spec"),
        ),
        real="""The handoff works best as a checklist owned jointly: image scanned and signed, numeric non-root user, probes, resource requests from real measurements, logs on stdout, Prometheus metrics endpoint, and a runbook. Terraform creates the cluster, Helm or Kustomize describes the application, Argo CD or Flux applies it from Git, secrets come from an external secret manager, and the identity provider controls who may touch each namespace.

Not everything should move. A single-host internal tool with a nightly backup can be simpler and safer on Compose than on a cluster nobody is staffed to operate. Databases move last, and only with an operator or managed service that handles backup and failover.""",
        quiz=(
            ("Does removing dockershim mean Docker-built images no longer run on Kubernetes?", "No, they are OCI images and run on containerd or CRI-O", ("Yes, they must be rebuilt", "Only images under one layer run", "Only if Docker stays on each node"), "Only the node runtime adapter was removed."),
            ("What does Kubernetes do with a Dockerfile HEALTHCHECK?", "Ignores it; probes are defined in the pod spec", ("Converts it into a liveness probe", "Runs it as a readiness probe", "Rejects the image"), "Write probes explicitly."),
            ("Which Compose feature has no direct Kubernetes equivalent?", "depends_on start ordering", ("Environment variables", "Persistent storage", "Replica count"), "Applications must retry their dependencies."),
        ),
    ),
}
