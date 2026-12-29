"""Containers: lifecycle, diagnosing a crash and managing images."""
from __future__ import annotations

from .base import Lesson, quiz, run, task
from .track_kit import after
from .util import text_of


def _containers(env) -> dict:
    return {c["name"]: c for c in env.engine.docker.containers}


def _images(env) -> list[str]:
    return [i["repository"] for i in env.engine.docker.images]


# =========================================================================== 1: lifecycle
def _life_setup(env):
    env.engine.docker.containers = []


def _web_running(env):
    c = _containers(env).get("web")
    if not c or c["state"] != "running":
        return False, "No running container is named web."
    if not c["image"].startswith("nginx"):
        return False, "web is not running the nginx image."
    return "8080->80" in c["ports"], "Port 8080 of the host is not published to port 80 of web."


def _web_removed(env):
    if not any(h["code"] == 0 and h["cmd"].startswith(("docker run", "sudo docker run")) and "web" in h["cmd"] for h in env.history):
        return False, "Start the container web first, then clean it up."
    return "web" not in _containers(env), "The container web still exists."


LIFECYCLE = Lesson(
    slug="docker-container-lifecycle", tech="Docker", title="Run, inspect, stop and remove a container", level="beginner", minutes=15,
    summary="Start a web server from an image, publish its port, read its logs and clean up.",
    simple="An image is a packaged program with everything it needs. A container is one running copy of it.",
    analogy="The image is the recipe; containers are the dishes cooked from it.",
    why="Most services you operate today arrive as images.",
    words=(("image", "read-only package"), ("container", "a running or stopped instance of an image"),
           ("publish", "connect a host port to a container port"), ("detached", "runs in the background")),
    diagram="flowchart LR\n  img[\"image nginx\"] -->|docker run| c[\"container web\"]\n  client -->|host port 8080| c\n  c -->|port 80| nginx[\"nginx process\"]",
    parts=(("image", "what to run", "nothing to start"), ("container", "isolated process", "no service"),
           ("published port", "the way in from outside", "the service runs but nobody can reach it")),
    failures=(("port is already allocated", "docker ps", "stop the other container or choose another host port"),
              ("name is already in use", "docker ps -a", "remove the old container or pick another name"),
              ("Container exits at once", "docker logs NAME", "fix what the program reports")),
    real_world="The same four verbs (run, ps, logs, rm) are the first minutes of most container incidents.",
    setup=_life_setup,
    steps=(
        run("look", "What is there?", "List the local images and all containers, including stopped ones.",
            ["docker images", "docker ps -a"], [r"docker\s+images", r"docker\s+ps\s+(?:-a|--all)"],
            how="Several images are available and no container exists yet."),
        task("run", "Start a web server", "Run nginx in the background, named web, with host port 8080 published to container port 80.",
             _web_running, ["docker run -d --name web -p 8080:80 nginx:latest"],
             ["-d detaches, --name names it.", "-p HOST:CONTAINER publishes a port."]),
        run("check", "Verify and read the logs", "Confirm it is up and read what it printed.", ["docker ps", "docker logs web"],
            [r"docker\s+ps\b", r"docker\s+logs\s+web"], how="STATUS Up, and the PORTS column shows the mapping."),
        task("clean", "Clean up", "Stop web and remove it.", _web_removed, ["docker stop web", "docker rm web"],
             ["A running container cannot be removed without first stopping it.", "docker stop, then docker rm."]),
        quiz("quiz", "Check your understanding", "What is the difference between docker stop and docker rm?",
             ["None", "stop ends the process; rm deletes the container", "rm ends the process; stop deletes it", "stop deletes the image"], 1,
             "A stopped container still exists, with its filesystem and logs, until removed."),
    ),
)

# =========================================================================== 2: crashed containers


def _crash_setup(env):
    d = env.engine.docker
    api = d._container("api", "nginx:latest", state="exited", exit_code=1, ports="0.0.0.0:8000->80/tcp", age=600, restart_count=3)
    cache = d._container("cache", "redis:7.2-alpine", state="exited", exit_code=137, ports="6379/tcp", age=660)
    web = d._container("web", "nginx:latest", state="running", ports="0.0.0.0:80->80/tcp", age=7200)
    d.containers = [web, api, cache]


def _cause_named(env):
    return (text_of(env, "/root/diagnosis.txt") or "").strip() == "cache", "/root/diagnosis.txt does not name the container that was killed for memory."


def _both_up(env):
    c = _containers(env)
    down = [n for n in ("cache", "api") if n not in c or c[n]["state"] != "running"]
    return not down, f"{down[0] if down else ''} is not running."


CRASH = Lesson(
    slug="docker-crashed-containers", tech="Docker", title="Diagnose containers that exited", level="intermediate", minutes=15,
    summary="Use exit codes and logs to find which failure came first.",
    simple="When a container stops it keeps its exit code and logs. Together they usually say why.",
    analogy="The black box of a plane: read it before restarting anything.",
    why="Restarting the loudest container first often fails, because it depends on a quieter one.",
    words=(("exit code", "0 is normal; anything else is a failure"), ("137", "killed by SIGKILL (128 + 9), often for memory"),
           ("dependency", "a service another service needs")),
    diagram="flowchart LR\n  client --> web\n  web --> api[\"api (exit 1)\"]\n  api --> cache[\"cache (exit 137)\"]",
    parts=(("ps -a", "shows stopped containers and exit codes", "they look as if they never existed"),
           ("logs", "the program's own explanation", "you guess"), ("inspect", "exact state in detail", "you miss how it ended")),
    failures=(("Exit 137", "docker inspect; check memory limits and host memory", "give it more memory or reduce its use, then start it"),
              ("Exit 1 with connection refused", "check the service it connects to", "start the dependency first"),
              ("Restarting in a loop", "docker logs", "a restart policy is retrying a permanent error")),
    real_world="In production add memory limits and health checks, so the dependency is restarted before callers fail.",
    setup=_crash_setup,
    steps=(
        run("list", "See what stopped", "List every container.", ["docker ps -a"], [r"docker\s+ps\s+(?:-a|--all)"],
            how="Look at STATUS: api exited with 1, cache with 137."),
        run("logs", "Ask each one why", "Read the logs of both stopped containers.", ["docker logs api", "docker logs cache"],
            [r"docker\s+logs\s+api", r"docker\s+logs\s+cache"], how="api says connection refused; cache says it ran out of memory."),
        run("inspect", "Confirm the details", "Inspect the cache container.", ["docker inspect cache"], [r"docker\s+inspect\s+cache"],
            how="State shows Running false and ExitCode 137."),
        task("name", "Record the root cause", "Write the name of the container that was killed for memory into /root/diagnosis.txt.",
             after(_cause_named, (r"docker\s+(?:logs|inspect)\s+cache", "docker logs or docker inspect on the stopped containers")),
             ["echo cache > /root/diagnosis.txt"], ["Which log mentioned memory?"]),
        task("recover", "Recover in the right order", "Start the dependency, then the service that needs it.", _both_up,
             ["docker start cache", "docker start api"], ["docker start NAME", "cache before api."]),
        quiz("quiz", "Check your understanding", "What does exit code 137 usually mean?",
             ["The program finished normally", "It was killed with SIGKILL, often by the memory limit", "The image is missing", "The port is taken"], 1,
             "137 is 128 plus signal 9."),
    ),
)

# =========================================================================== 3: images


def _images_setup(env):
    d = env.engine.docker
    d.containers = [d._container("web", "nginx:latest", state="running", ports="0.0.0.0:80->80/tcp", age=7200),
                    d._container("cache", "redis:7.2-alpine", state="running", ports="6379/tcp", age=7200)]


def _pulled(env):
    return any(i["repository"] == "alpine" and i["tag"] == "3.20" for i in env.engine.docker.images), "alpine:3.20 is not on this host."


def _unused_removed(env):
    have = _images(env)
    if "nginx" not in have or "redis" not in have:
        return False, "An image that a running container needs was removed."
    left = [n for n in ("postgres", "busybox") if n in have]
    return not left, f"The unused image {left[0] if left else ''} is still there."


IMAGES = Lesson(
    slug="docker-images", tech="Docker", title="Manage images: pull by tag and free space", level="beginner", minutes=10,
    summary="Pull a specific version, see why an image in use is protected, and remove what nothing uses.",
    simple="Images are stored on the host and reused. A tag names a version. Unused ones still take disk space.",
    analogy="A shelf of installers: keep the ones in use, clear out the rest.",
    why="Full disks on container hosts are very often old images.",
    words=(("tag", "version label after the colon"), ("latest", "just a default tag, not necessarily the newest"),
           ("registry", "the server images are pulled from")),
    diagram="flowchart LR\n  reg[\"registry\"] -->|docker pull| host[\"local images\"]\n  host -->|run| c[\"containers\"]\n  host -->|docker rmi| freed[\"disk space\"]",
    parts=(("registry", "stores images", "nothing to pull"), ("local image", "cached copy", "every start needs a download"),
           ("tag", "selects the version", "deployments are not repeatable")),
    failures=(("manifest unknown or pull denied", "check the name and tag", "use a tag that exists; log in for private images"),
              ("cannot remove image in use", "docker ps -a", "remove the containers first, or keep the image"),
              ("Disk filling up", "docker images", "remove unused images")),
    real_world="Pin versions in production so that a restart does not silently change what runs.",
    setup=_images_setup,
    steps=(
        run("list", "Take stock", "List images with their sizes.", ["docker images"], [r"docker\s+images"], how="The SIZE column shows where the space is."),
        task("pull", "Pull a specific version", "Pull version 3.20 of alpine.", _pulled, ["docker pull alpine:3.20"], ["docker pull NAME:TAG"]),
        run("inuse", "Try to remove an image in use", "Try to remove nginx. It is supposed to be refused.", ["docker rmi nginx"],
            [r"docker\s+rmi\s+nginx"], ok_codes=(1,), how="The daemon protects an image while a container uses it."),
        task("clean", "Remove what nothing uses", "Remove the postgres and busybox images and keep the ones in use.", _unused_removed,
             ["docker rmi postgres:15", "docker rmi busybox"], ["docker rmi NAME:TAG", "docker ps shows which images are in use."]),
        quiz("quiz", "Check your understanding", "Why pin an image tag such as alpine:3.20 instead of latest?",
             ["It is smaller", "So every deployment runs the same version", "latest is not allowed", "It starts faster"], 1,
             "latest can point to something else tomorrow."),
    ),
)

LESSONS = (LIFECYCLE, CRASH, IMAGES)
