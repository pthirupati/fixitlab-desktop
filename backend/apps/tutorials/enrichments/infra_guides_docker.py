"""Docker short guides."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "docker-getting-started": Entry(
        explain="""It helps to know what happens between typing a command and seeing a process. The `docker` command is only a client. It sends your request to the **Docker daemon** over a local socket. The daemon checks whether it already has the image; if not, it pulls it from a **registry** (Docker Hub unless the name says otherwise). It then asks containerd and runc to start a process with its own view of the filesystem, network and process list, limited by Linux control groups.

That process is not a small virtual machine. It shares the host's kernel, which is why it starts almost instantly and why Docker on macOS or Windows runs a Linux virtual machine behind the scenes.

Three ideas carry you a long way. A container runs only while its main program runs, so a container that "disappears" usually means the program ended; its logs say why. Containers are disposable, so data you care about goes in a volume. And a container's network is private, so you publish a port to reach it.

As you move towards production the same commands stay useful, but you stop typing them by hand: the definition goes into a Compose file or automation, image versions are pinned, a restart policy and resource limits are set, and logs are collected somewhere that survives the container.""",
        diagram="""you -> docker CLI -> dockerd -> containerd -> runc -> your process
                        |
                        +--> registry (pull the image if it is not local)
browser -> host port 8080 -> container port 80""",
        example="""**Scenario:** your first web server, from nothing to a page, and what each result tells you.

Illustrative output (not captured from a live system):

```bash
$ docker run -d --name hello -p 8080:80 nginx:1.27
Unable to find image 'nginx:1.27' locally
1.27: Pulling from library/nginx
Status: Downloaded newer image for nginx:1.27
$ curl -sI http://localhost:8080 | head -1
HTTP/1.1 200 OK
$ docker stop hello && docker rm hello
hello
hello
```

The "Unable to find image" line is normal: it means a download is about to happen, and the next run will skip it. A `200 OK` proves three things at once: the process is running, the port is published and nginx listens inside. If the request failed you would check them in that order with `docker ps`, `docker port hello` and `docker logs hello`.""",
        commands="""docker version                 # both Client and Server must answer
docker run --rm hello-world    # proves pull and start work end to end
docker ps -a                   # STATUS says Up or Exited with a code
docker logs -f NAME            # what the program printed
docker exec -it NAME sh        # a shell inside, if the image has one
docker rm -f NAME              # stop and delete; volumes remain""",
        failures=(
            ("Cannot connect to the Docker daemon", "docker version shows a client but no server", "Start Docker Desktop or the docker service"),
            ("permission denied while trying to connect to the Docker daemon socket", "Your user's groups and the socket's permissions", "Run with sudo, or add trusted users to the docker group knowing it is root-equivalent"),
            ("port is already allocated", "docker ps for another container on that host port", "Use a different host port such as 8081:80"),
            ("The container exits immediately after starting", "docker ps -a for the exit code and docker logs", "Run a long-lived foreground process as the container's command"),
        ),
        real="""In a company, developers use exactly these commands on their laptops, while servers receive images built by CI from a Git repository and pushed to a private registry. Automation such as Ansible starts them, a reverse proxy handles TLS, Prometheus watches health and restarts, and logs go to a central store. When there are many hosts, Kubernetes takes over scheduling and runs the same images. Learning the single-host basics well is what makes those later layers understandable.""",
        quiz=(
            ("What is the docker command line tool?", "A client that sends requests to the Docker daemon", ("The process that runs inside containers", "A registry for images", "A virtual machine manager"), "The daemon does the work."),
            ("Why does a container start so much faster than a virtual machine?", "It shares the host kernel instead of booting its own", ("It is compressed", "It skips networking", "It preloads every image"), "It is a restricted process."),
            ("What happens to a container when its main program ends?", "It stops, but still exists until removed", ("It is deleted at once", "It restarts automatically in every case", "Its image is removed"), "docker ps -a shows it."),
        ),
    ),
    "docker-images-and-dockerfiles": Entry(
        explain="""Beyond the first Dockerfile, three topics decide whether an image is safe to ship.

**Entrypoint and command.** `ENTRYPOINT` fixes the program; `CMD` supplies default arguments that `docker run IMAGE args` replaces. Use the exec form (a JSON array). The shell form wraps the program in `/bin/sh -c`, which can swallow the stop signal and turns every shutdown into a forced kill.

**Build-time versus run-time.** `ARG` exists only during the build; `ENV` persists into the running container. Neither is a safe place for secrets, because both can be read back from image metadata. BuildKit secret mounts expose a file for one `RUN` step and store nothing.

**Stages.** A multi-stage build compiles in a large image and copies only the result into a small one. This removes compilers and package caches from what you ship, which shortens downloads and leaves less to patch.

Finally, an image is a snapshot. The base you pinned gathers known vulnerabilities as time passes, even though nothing in your repository changed. Production teams rebuild on a schedule, scan the result and move the pin deliberately, and they tag each build uniquely so that any running container can be traced back to one commit.""",
        diagram="""build stage: full toolchain + source -> compiled artefact
                                             |  COPY --from=build
final stage: slim base + artefact + USER 10001 -> push -> scan -> deploy by digest""",
        example="""**Scenario:** a Go service built in one stage produces an image of several hundred megabytes, almost all of it the compiler.

```dockerfile
FROM golang:1.23 AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 go build -o /out/app .

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /out/app /app
ENTRYPOINT ["/app"]
```

Illustrative output (not captured from a live system):

```bash
$ docker images shop/api
REPOSITORY   TAG       IMAGE ID       SIZE
shop/api     multi     7d1e0a9c2b34   18MB
shop/api     single    a90f3c1e5d22   870MB
```

`CGO_ENABLED=0` produces a static binary that needs no C library, which is what allows the tiny base. The cost is that there is no shell for `docker exec`; debug by attaching a tools container to the same process and network namespaces.""",
        commands="""docker build -t app:$(git rev-parse --short HEAD) .   # one tag per commit
docker history app:TAG                   # which instruction is responsible for size
docker image inspect app:TAG -f '{{json .Config.Entrypoint}} {{json .Config.Cmd}} {{.Config.User}}'
docker build --pull -t app:TAG .         # fetch a newer base under the same tag
docker build --target build -t app:dev . # stop at a named stage for debugging""",
        failures=(
            ("exec /app: no such file or directory although the file is there", "Whether the binary is dynamically linked and the base has its loader", "Build a static binary or use a base that contains the required C library"),
            ("COPY failed or checksum of ref not found", "The path relative to the build context and .dockerignore", "Put the file in the context and remove the ignore rule"),
            ("Arguments passed to docker run are ignored", "Whether ENTRYPOINT is written in shell form", "Write ENTRYPOINT as a JSON array so arguments are appended"),
            ("The image is huge although files were deleted", "docker history for the layer that added them", "Delete in the same RUN that created the files, or use a multi-stage build"),
        ),
        real="""A platform team usually owns a small set of approved base images. Application repositories build FROM them in CI, which lints the Dockerfile, scans the image, signs it and records an SBOM. The registry enforces immutable release tags, and Kubernetes or Compose deploys by digest. When a serious CVE appears, the inventory of base image to service tells the company what to rebuild.""",
        quiz=(
            ("What does docker run IMAGE --verbose do when ENTRYPOINT is in exec form?", "Appends --verbose to the entrypoint, replacing CMD", ("Replaces the entrypoint", "Is ignored", "Rebuilds the image"), "CMD holds the default arguments."),
            ("Why is ENV API_KEY=... unsafe in a Dockerfile?", "Anyone with the image can read the value", ("ENV values are lost at runtime", "It breaks the cache", "It is limited to short strings"), "Supply secrets at run time."),
            ("What is the main benefit of a multi-stage build?", "Build tools are left out of the shipped image", ("The build needs no base image", "Layers become writable", "Tags never change"), "Only copied artefacts reach the final stage."),
        ),
    ),
    "docker-containers-volumes-networks": Entry(
        explain="""Containers, volumes and networks have separate lifetimes, and good operations depends on keeping them separate. A **container** is the disposable part. A **volume** holds state and should survive every replacement of the container. A **network** is the stable meeting place where names are resolved.

That separation is what makes an upgrade routine: stop the old container, start a new one from the new image with the same volume, on the same network, under the same name. Clients still find it by name and it still finds its data. If any of the three was created implicitly (an anonymous volume, the default bridge, a random name), the replacement does not line up.

Beware of **anonymous volumes**. Some images declare `VOLUME`, so Docker creates an unnamed volume if you give none. The data is kept after `docker rm`, but a new container gets a new empty one, and the old one sits under a long random name.

State still needs protection. A volume on one disk is not replicated and not backed up. Plan backups with the application's own tools, test restores, and think about which user ID owns the files. On the network side, publish only the entry point; everything else talks over a private user-defined network.""",
        diagram="""             published :443
client ------> [web] --- appnet (DNS by name) --- [app] --- appnet --- [db]
                                                                        |
                                    replaceable containers         volume pgdata (kept)""",
        example="""**Scenario:** upgrade a Redis container from one minor release to the next and keep its data.

Illustrative output (not captured from a live system):

```bash
$ docker inspect cache -f '{{range .Mounts}}{{.Name}} {{.Destination}}{{end}}'
redis-data /data
$ docker stop cache && docker rm cache
cache
cache
$ docker run -d --name cache --network appnet -v redis-data:/data redis:7.4
9f2c4b7a1d3e
$ docker exec cache redis-cli dbsize
(integer) 1842
```

The first command confirms the data is in a named volume before anything is removed. If it had printed a long random name, you would reuse that exact name, or copy the data to a properly named volume first. The final check queries the data itself. Redis only has data on disk if persistence (snapshots or the append-only file) is enabled, so confirm that too before relying on it.""",
        commands="""docker volume ls                         # long hex names are anonymous volumes
docker volume inspect redis-data         # where it lives
docker network inspect appnet            # members and their addresses
docker inspect NAME -f '{{json .Mounts}}'    # before removing any container
docker system prune                      # does not remove volumes unless --volumes is given
docker run --rm -v redis-data:/d:ro -v "$PWD":/b alpine tar czf /b/redis.tgz -C /d .   # backup with writer stopped""",
        failures=(
            ("Data is missing after recreating a container", "docker volume ls for an orphaned anonymous volume", "Mount the data with an explicit volume name"),
            ("Containers cannot find each other by name", "Whether they are on the default bridge", "Create a user-defined network and attach both"),
            ("volume is in use when removing it", "docker ps -a filtered by that volume", "Remove the containers that reference it, after confirming the data is safe"),
            ("Permission denied on the data directory after switching images", "Numeric ownership against the new image's user", "Change ownership once with the service stopped, or keep the same UID"),
        ),
        real="""These objects are declared in Compose files or Ansible tasks and reviewed like code. Backups are scheduled and restore-tested, disk usage of volumes is monitored, and removing a volume is treated as a destructive change needing approval. In Kubernetes the same trio becomes Pods, PersistentVolumeClaims and Services, so the habit of separating disposable compute from durable data transfers directly.""",
        quiz=(
            ("Which of these should survive an application upgrade?", "The volume", ("The writable layer", "The old container", "The container IP"), "State lives in volumes."),
            ("What is an anonymous volume?", "A volume with a generated name that new containers do not reuse automatically", ("A volume with no files", "A tmpfs mount", "A volume readable by every user"), "Name your volumes."),
            ("Does docker system prune remove volumes by default?", "No, volumes need an explicit option", ("Yes, all volumes", "Yes, volumes older than a day", "Only named volumes"), "This protects data."),
        ),
    ),
}
