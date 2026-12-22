"""Container-runtime failures: a process that never starts, ports, volumes, networks, memory, health, compose."""

from __future__ import annotations

from . import docker_cli as cli
from . import docker_rt as rtm
from .docker_labs import (LABS, add_file, app_model, base_world, build_image, ctr, finish_setup, image_boots,  # noqa: F401
                          is_up, saw, sh, total_memory_limits)

API_PY = "# acme orders API (application source; behaviour is modelled by the lab environment)\nimport http.server\n"


def _bystander_cache(state: dict) -> None:
    """A healthy neighbour on the host that no fix may disturb."""
    sh(state, "docker run -d --name cache --restart unless-stopped redis:7-alpine")


def _cache_untouched(state: dict) -> tuple[bool, str]:
    c = ctr(state, "cache")
    if not is_up(c):
        return False, "the neighbouring `cache` container was stopped or removed - only the faulted workload may be touched"
    return True, ""


# ── 1. container never starts: entrypoint script is not executable ──────────

def _setup_entrypoint(state: dict) -> None:
    add_file(state, "Dockerfile", """
FROM python:3.12-slim
WORKDIR /app
COPY app.py start.sh ./
EXPOSE 8080
ENTRYPOINT ["/app/start.sh"]
""")
    add_file(state, "app.py", API_PY)
    add_file(state, "start.sh", "#!/bin/sh\nexec python app.py\n", mode="0644")
    app_model(state, "app.py", name="orders-api", listen=[8080], health_path="/health", mem_mb=60)
    build_image(state, "acme/api:1.0")
    _bystander_cache(state)
    sh(state, "docker run -d --name api -p 8080:8080 acme/api:1.0")
    finish_setup(state)


def _ep_diagnosed(state):
    if saw(state, "inspect", "logs", target="api"):
        return True, ""
    return False, "look at why `api` never started: docker ps -a, then docker inspect api (State.Error) or docker logs api"


def _ep_image(state):
    for img in state.get("images", []):
        if img["repository"] == "acme/api" and img["tag"] != "1.0":
            ok, why = image_boots(state, f"acme/api:{img['tag']}")
            if ok:
                return True, ""
            return False, f"acme/api:{img['tag']} still cannot start its process: {why}"
    return False, "build a fixed image under a new tag (for example acme/api:1.0.1) - the start script must be executable inside it"


def _ep_running(state):
    c = ctr(state, "api")
    if not c or c["image"] == "acme/api:1.0":
        return False, "recreate `api` from the fixed image (docker rm api, then docker run -d --name api -p 8080:8080 <fixed image>)"
    if not is_up(c):
        return False, f"`api` is {c['state']} (exit {c['exitCode']}): {c['rtst'].get('error') or 'see docker logs api'}"
    return True, ""


def _ep_serving(state):
    if not _ep_running(state)[0]:
        return False, "start `api` from the fixed image first"
    res, status, _ = rtm.probe(state, None, "localhost", 8080, "/health")
    if res == "ok" and status == 200:
        return True, ""
    return False, "curl http://localhost:8080/health does not answer yet - publish container port 8080 on host port 8080"


LABS.register(
    "dock-entrypoint-not-executable",
    title="api Container Exits Immediately After docker run",
    ticket=("Release 1.0 of the orders API was shipped and `docker run -d --name api -p 8080:8080 acme/api:1.0` prints a container "
            "id, but the API never answers. `docker ps` shows nothing running. The image is built from the project in the "
            "Files tab. Find out why the process never starts, ship a fixed image (do not run it as an override hack on "
            "the old one), and bring `api` up on host port 8080 without disturbing the `cache` container."),
    setup=_setup_entrypoint,
    tasks=[
        ("diagnose", "Find out why `api` never started",
         "docker ps -a shows `api` in Created, not Up. docker inspect api (State.Error) or docker logs api names the problem.", _ep_diagnosed),
        ("image", "Build a fixed image whose entrypoint can run",
         "The ENTRYPOINT is a shell script. Check its mode with ls -l in the Terminal. Make it executable (chmod +x start.sh, or RUN chmod +x in the Dockerfile) and docker build -t acme/api:1.0.1 .", _ep_image),
        ("container", "Run `api` from the fixed image",
         "docker rm api, then docker run -d --name api -p 8080:8080 acme/api:1.0.1", _ep_running),
        ("serving", "http://localhost:8080/health answers 200",
         "curl http://localhost:8080/health in the Terminal.", _ep_serving),
    ],
    constraints=[_cache_untouched],
    limitations=["The application is a scripted model: it listens on its declared port and reports healthy, it is not real code.",
                 "Only the exec-bit and path failure modes of an ENTRYPOINT are modelled (permission denied, not found, no such interpreter); signals and PID 1 behaviour are not."],
)


# ── 2. port already allocated, and a mapping to the wrong container port ────

SITE_PY = "# acme marketing site (modelled application)\n"


def _setup_port(state: dict) -> None:
    add_file(state, "Dockerfile", """
FROM python:3.12-slim
WORKDIR /srv
COPY site.py ./
EXPOSE 3000
CMD ["python", "site.py"]
""")
    add_file(state, "site.py", SITE_PY)
    app_model(state, "site.py", name="marketing-site", listen=[3000], port_env="PORT", health_path="/", mem_mb=40)
    build_image(state, "acme/web:2.3")
    sh(state, "docker run -d --name report-ui -p 8080:80 nginx:1.25")
    sh(state, "docker run -d --name web -p 8080:80 acme/web:2.3")  # fails: the host port is taken
    finish_setup(state)


def _port_diag(state):
    if saw(state, "ss", "ps", "port"):
        return True, ""
    return False, "find out what already holds host port 8080: ss -ltn, docker ps or docker port report-ui"


def _port_web_up(state):
    c = ctr(state, "web")
    if not is_up(c):
        return False, "`web` is not running" + (f": {c['rtst'].get('error')}" if c and c["rtst"].get("error") else " - create it again with a free host port")
    return True, ""


def _port_mapped(state):
    c = ctr(state, "web")
    if not is_up(c):
        return False, "start `web` first"
    for p in c["cfg"].get("ports", []):
        if int(p["host"]) != 8080 and int(p["container"]) == 3000:
            res, status, _ = rtm.probe(state, None, "localhost", int(p["host"]), "/")
            if res == "ok" and status == 200:
                return True, ""
    mapped = ", ".join(f"{p['host']}->{p['container']}" for p in c["cfg"].get("ports", [])) or "no ports"
    return False, f"`web` is published as {mapped}; it must answer on a free host port (not 8080) and the app listens on container port 3000"


def _port_report(state):
    return _port_prod(state)


def _port_both(state):
    if not _port_mapped(state)[0]:
        return False, "get `web` answering on its own free host port first"
    return _port_prod(state)


def _port_prod(state):
    c = ctr(state, "report-ui")
    if not is_up(c) or not any(int(p["host"]) == 8080 for p in c["cfg"].get("ports", [])):
        return False, "the production `report-ui` must keep serving on host port 8080 - do not stop or move it"
    res, status, _ = rtm.probe(state, None, "localhost", 8080, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8080 stopped answering")


LABS.register(
    "dock-port-already-allocated",
    title="Deploying web Fails: Host Port 8080 Is Already Allocated",
    ticket=("The new marketing site image `acme/web:2.3` will not start: `docker run -d --name web -p 8080:80 acme/web:2.3` "
            "fails. Port 8080 is serving the production report UI and cannot move. Get `web` running on a free host port "
            "and make sure it really answers; check which port the application listens on inside the container."),
    setup=_setup_port,
    tasks=[
        ("diagnose", "Find what already holds host port 8080",
         "ss -ltn lists host listeners (docker-proxy marks published container ports). docker ps and docker port report-ui show the same.", _port_diag),
        ("running", "`web` is running",
         "docker rm web, then run it again with a different host port, for example -p 8081:...", _port_web_up),
        ("mapped", "`web` answers on a free host port",
         "The app listens on container port 3000 (docker inspect acme/web:2.3 shows ExposedPorts). Map host:3000, for example -p 8081:3000, then curl localhost:8081.", _port_mapped),
        ("prod", "The production report UI still answers on 8080",
         "Do not touch report-ui. curl localhost:8080 must still work.", _port_both),
    ],
    constraints=[_port_report],
    limitations=["Host ports are modelled for TCP only, with a fixed set of host listeners (sshd, node_exporter); there is no iptables or userland-proxy behaviour.",
                 "A host-port clash on 127.0.0.1-only publishes is not distinguished from 0.0.0.0."],
)


# ── 3. named volume owned by root; the app runs as uid 10001 ────────────────

ORDERS_SEED = "orders: 2314 rows"


def _setup_volume(state: dict) -> None:
    add_file(state, "Dockerfile", """
FROM python:3.12-slim
RUN adduser --uid 10001 --disabled-password app
WORKDIR /srv
COPY orders.py ./
USER app
EXPOSE 5000
CMD ["python", "orders.py"]
""")
    add_file(state, "orders.py", "# orders service (modelled application)\n")
    app_model(state, "orders.py", name="orders", listen=[5000], writes=["/var/lib/orders"], write_file="orders.db",
              append_on_boot=True, health_path="/", mem_mb=70)
    build_image(state, "acme/orders:4.1")
    sh(state, "docker volume create orders-data")
    v = rtm.find_volume(state, "orders-data")
    v["populated"] = True
    v["fs"]["/orders.db"] = {"dir": False, "mode": "0644", "uid": 0, "gid": 0, "content": ORDERS_SEED, "size": 17}
    sh(state, "docker run -d --name orders -p 5000:5000 -v orders-data:/var/lib/orders acme/orders:4.1")
    finish_setup(state)


def _vol_diag(state):
    return (True, "") if saw(state, "logs", "inspect", target="orders") else (False, "read why `orders` exits: docker logs orders")


def _vol_owner(state):
    v = rtm.find_volume(state, "orders-data")
    if v is None:
        return False, "volume orders-data is gone - the order history lives in it"
    img = rtm.find_image(state, "acme/orders:4.1")
    uid = (img or {"users": {"app": 10001}})["users"].get("app", 10001)
    bad = [k for k, n in v["fs"].items() if n["uid"] != uid]
    if bad:
        return False, f"the volume contents are still owned by root (not by uid {uid}): {', '.join(sorted(bad))}"
    return True, ""


def _vol_running(state):
    c = ctr(state, "orders")
    if not is_up(c):
        return False, "`orders` is not running" + (f" (exit {c['exitCode']})" if c else "")
    uid, _, err = rtm.resolve_user(state, c)
    if err or uid == 0:
        return False, "`orders` runs as root: the fix must give the volume to the application user, not run the app as root"
    if not any(m["type"] == "volume" and m["source"] == "orders-data" and m["target"] == "/var/lib/orders" for m in c["cfg"]["mounts"]):
        return False, "`orders` must keep using volume orders-data at /var/lib/orders"
    return True, ""


def _vol_data(state):
    v = rtm.find_volume(state, "orders-data")
    node = (v or {"fs": {}})["fs"].get("/orders.db")
    if not node or not node["content"].startswith(ORDERS_SEED):
        return False, "the original order data in orders.db was lost - never delete or recreate the volume"
    if "boot at" not in node["content"]:
        return False, "the app has not written to orders.db since the fix (start it and check)"
    return True, ""


LABS.register(
    "dock-volume-permission-denied",
    title="orders Container Crashes: Permission Denied on Its Data Volume",
    ticket=("`orders` (image acme/orders:4.1, runs as the non-root user `app`, uid 10001) exits as soon as it starts. It "
            "stores 2,314 orders in the named volume `orders-data`. That data must survive: no deleting or recreating the "
            "volume, and no running the service as root. Find the cause, fix the ownership, and prove the service "
            "writes to its data again."),
    setup=_setup_volume,
    tasks=[
        ("diagnose", "Read why `orders` exits",
         "docker logs orders shows a PermissionError under /var/lib/orders.", _vol_diag),
        ("owner", "The volume contents belong to the application user (uid 10001)",
         "Volumes are created root-owned. Fix it from a throwaway container that mounts the same volume: docker run --rm -v orders-data:/var/lib/orders alpine chown -R 10001:10001 /var/lib/orders. Check with ls -ln.", _vol_owner),
        ("running", "`orders` runs as non-root with volume orders-data attached",
         "docker start orders (or restart it). Do not use -u root.", _vol_running),
        ("persisted", "The original data is intact and the app has written to it again",
         "docker run --rm -v orders-data:/var/lib/orders alpine cat /var/lib/orders/orders.db shows the seed line and a `boot at` line.", _vol_data),
    ],
    constraints=[_vol_data],
    limitations=["Volume ownership is modelled as uid/gid and mode on a small file table; ACLs, SELinux labels and user namespaces are not.",
                 "Named volumes are copied from the image only on first mount, as documented; bind-mount creation by the daemon is modelled as a root-owned directory."],
)


# ── 4. DNS on the default bridge, and network isolation ─────────────────────

def _setup_network(state: dict) -> None:
    add_file(state, "Dockerfile", """
FROM python:3.12-slim
WORKDIR /srv
COPY api.py ./
EXPOSE 8080
CMD ["python", "api.py"]
""")
    add_file(state, "api.py", "# orders api (modelled application)\n")
    app_model(state, "api.py", name="api", listen=[8080], health_path="/health", mem_mb=60,
              connects=[{"host": "db", "port": 5432}])
    build_image(state, "acme/api:1.0")
    sh(state, "docker run -d --name db -e POSTGRES_PASSWORD=lab-only-pw postgres:16")
    sh(state, "docker run -d --name api acme/api:1.0")
    sh(state, "docker run -d --name web nginx:1.25")
    finish_setup(state)


def _net_diag(state):
    return (True, "") if saw(state, "logs", target="api") else (False, "read why `api` exits: docker logs api")


def _net_dns(state):
    web, api = ctr(state, "web"), ctr(state, "api")
    if not web or not api:
        return False, "`web` and `api` must both exist"
    if rtm.resolve_name(state, web, "api") is None:
        return False, "`web` cannot resolve `api` by name: the default bridge has no DNS; use a user-defined network both containers join"
    return True, ""


def _net_backend(state):
    api = ctr(state, "api")
    if not is_up(api):
        return False, "`api` is not running" + (f" (exit {api['exitCode']}: {(api['rtst'].get('logs') or [''])[-1]})" if api else "")
    res, _, _ = rtm.probe(state, api, "db", 5432)
    return (True, "") if res == "ok" else (False, f"`api` cannot reach `db:5432` ({res})")


def _net_isolated(state):
    web, db, api = ctr(state, "web"), ctr(state, "db"), ctr(state, "api")
    if not (web and db and api):
        return False, "web, api and db must all exist"
    if not _net_backend(state)[0]:
        return False, "get `api` talking to `db` first"
    res, status, _ = rtm.probe(state, web, "api", 8080, "/health")
    if res != "ok" or status != 200:
        return False, "`web` must reach http://api:8080/health by name"
    if rtm.shared_net(web, db):
        shared = [n for n in rtm.nets_of(web) if n in rtm.nets_of(db)]
        return False, f"`web` and `db` still share network {', '.join(shared)}: the web tier must not be able to reach the database"
    return True, ""


def _net_db_private(state):
    db = ctr(state, "db")
    if not is_up(db) or db["cfg"].get("ports"):
        return False, "`db` must stay running and must not be published on a host port"
    web = ctr(state, "web")
    return (True, "") if is_up(web) else (False, "`web` must stay running")


LABS.register(
    "dock-network-dns-isolation",
    title="api Cannot Find db by Name; web Must Not Reach the Database",
    ticket=("Three containers were started separately on the default bridge: `web` (nginx), `api` and `db` (Postgres). "
            "`api` exits because it cannot resolve `db`, and `web` cannot call `api` by name either. Design the "
            "networking: web talks to api, api talks to db, and web has no path to db at all (security review "
            "requirement). Nothing may be published on host ports for db."),
    setup=_setup_network,
    tasks=[
        ("diagnose", "Read why `api` exits", "docker logs api: it cannot translate the host name `db`.", _net_diag),
        ("dns", "`web` resolves `api` by name",
         "Names only resolve on user-defined networks. docker network create frontend, then connect web and api to it (docker network connect).", _net_dns),
        ("backend", "`api` runs and reaches `db:5432`",
         "Create a second network for api and db, connect both, then docker start api.", _net_backend),
        ("isolated", "`web` reaches `api` but has no network in common with `db`",
         "Containers on the default bridge can reach each other by IP, so also docker network disconnect bridge from web and db. Verify: docker exec web curl -s http://api:8080/health.", _net_isolated),
    ],
    constraints=[_net_db_private],
    limitations=["Only bridge-style networks are modelled (no overlay, macvlan, IPv6 or published-port NAT between containers).",
                 "Reachability is derived from shared-network membership and listening ports; firewall rules inside containers are not modelled."],
)


# ── 5. OOM kill from a memory limit below the working set ───────────────────

def _setup_oom(state: dict) -> None:
    add_file(state, "Dockerfile", """
FROM python:3.12-slim
WORKDIR /srv
COPY reports.py ./
EXPOSE 9000
CMD ["python", "reports.py"]
""")
    add_file(state, "reports.py", "# nightly reports service (modelled application)\n")
    app_model(state, "reports.py", name="reports", listen=[9000], health_path="/", mem_mb=300)
    build_image(state, "acme/reports:3.2")
    sh(state, "docker run -d --name search-index -m 1024m redis:7-alpine")
    sh(state, "docker run -d --name queue -m 256m redis:7-alpine")
    sh(state, "docker run -d --name reports -m 128m --restart on-failure -p 9000:9000 acme/reports:3.2")
    finish_setup(state)


_OOM_NEIGHBOURS = {"search-index": 1024, "queue": 256}
HOST_MEM_MB = 2048


def _oom_diag(state):
    if saw(state, "inspect", "logs", "stats", target="reports"):
        return True, ""
    return False, "confirm the cause: docker inspect -f '{{.State.OOMKilled}}' reports (or docker ps / docker logs reports)"


def _oom_limit(state):
    c = ctr(state, "reports")
    if not c:
        return False, "`reports` is gone"
    lim = c["cfg"].get("memory_mb") or 0
    if lim == 0:
        return False, "the memory limit was removed; the host budget requires a limit on every container"
    if lim < 360:
        return False, f"{lim:.0f} MB is below the ~300 MB working set plus headroom (aim for at least 360 MB)"
    free = HOST_MEM_MB - total_memory_limits(state, exclude="reports")
    if lim > free:
        return False, f"{lim:.0f} MB does not fit the 2 GB host once `search-index` and `queue` are counted (at most {free:.0f} MB)"
    return True, ""


def _oom_stable(state):
    if not _oom_limit(state)[0]:
        return False, "set a workable memory limit first"
    c = ctr(state, "reports")
    if c["state"] != "running" or c["rtst"].get("oom"):
        return False, f"`reports` is {c['state']} (exit {c['exitCode']}{', OOMKilled' if c['rtst'].get('oom') else ''})"
    if rtm.rt(state)["clock"] - c["rtst"].get("started_at", 0) < 10:
        return False, "it started a moment ago: wait (sleep 15) and confirm it keeps running"
    return True, ""


def _oom_budget(state):
    for name, mb in _OOM_NEIGHBOURS.items():
        c = ctr(state, name)
        if not is_up(c) or c["cfg"].get("memory_mb") != mb:
            return False, f"`{name}` must keep running with its {mb} MB limit - do not take memory from neighbours"
    return True, ""


LABS.register(
    "dock-oom-killed-memory-limit",
    title="reports Container Is OOM-Killed and Keeps Restarting",
    ticket=("`reports` restarts every few seconds (`docker ps` shows Restarting). It was started with `-m 128m` and "
            "`--restart on-failure`. The host has 2 GB for containers and `search-index` (1024 MB) and `queue` "
            "(256 MB) already use theirs. Confirm the cause, give `reports` a limit that fits its working set without "
            "removing the limit or starving the neighbours, and show it stays up."),
    setup=_setup_oom,
    tasks=[
        ("diagnose", "Confirm what is killing `reports`",
         "docker inspect -f '{{.State.OOMKilled}}' reports prints true; exit code 137 means SIGKILL from the kernel OOM killer.", _oom_diag),
        ("limit", "`reports` has a memory limit that fits (360-768 MB)",
         "docker update -m 512m reports. If the daemon rejects it (memory above the old swap limit), set the swap at the same time: docker update -m 512m --memory-swap 1g reports.", _oom_limit),
        ("stable", "`reports` runs without being killed for 10+ seconds",
         "The restart policy brings it back with the new limit. sleep 15, then docker ps shows Up 15 seconds.", _oom_stable),
        ("budget", "Neighbours untouched and the host budget respected",
         "Do not shrink search-index or queue; 768 MB is the most reports can take.", lambda s: _oom_budget(s) if _oom_stable(s)[0] else (False, "fix `reports` first")),
    ],
    constraints=[_oom_budget, _oom_limit],
    limitations=["Memory is a single working-set number per application; page cache, swap thrashing and cgroup v1/v2 differences are not modelled.",
                 "An OOM kill is evaluated when the process starts, not when a real heap would grow."],
)


# ── 6. health check that cannot succeed: missing tool, wrong port ───────────

def _setup_health(state: dict) -> None:
    add_file(state, "Dockerfile", """
FROM python:3.12-slim
WORKDIR /srv
COPY shop.py ./
EXPOSE 3000
HEALTHCHECK --interval=10s --timeout=3s --retries=2 CMD curl -f http://localhost:8080/health || exit 1
CMD ["python", "shop.py"]
""")
    add_file(state, "shop.py", "# shop front end (modelled application)\n")
    app_model(state, "shop.py", name="shop", listen=[3000], port_env="PORT", health_path="/health", mem_mb=50)
    build_image(state, "acme/shop:1.4")
    sh(state, "docker run -d --name shop -p 3000:3000 acme/shop:1.4")
    finish_setup(state)


def _health_cmd_tool(test: list | None) -> str:
    if not test:
        return ""
    line = test[1] if test[0] == "CMD-SHELL" else " ".join(test[1:])
    return (line.split() or [""])[0]


def _h_diag(state):
    return (True, "") if saw(state, "inspect", target="shop") else (False, "read the health log: docker inspect shop (State.Health.Log)")


def _h_tool(state):
    for img in state.get("images", []):
        if img["repository"] == "acme/shop" and img["tag"] != "1.4":
            hc = img["cfg"].get("healthcheck") or {}
            tool = _health_cmd_tool(hc.get("test"))
            if hc.get("test") and tool in img.get("bins", []):
                return True, ""
            return False, f"acme/shop:{img['tag']} runs `{tool or 'no check'}` for its health check but that program is not installed in the image"
    return False, "build a new acme/shop tag in which the health-check program exists (the base image has no curl)"


def _h_probe(state):
    c = ctr(state, "shop")
    if not is_up(c):
        return False, "`shop` is not running"
    if c["cfg"]["image_id"] == (rtm.find_image(state, "acme/shop:1.4") or {}).get("id"):
        return False, "`shop` still runs the old image: recreate it from the fixed one"
    code, out = rtm.health_probe(state, c)
    if code != 0:
        first = (out or "the check command fails").splitlines()[0]
        return False, f"the health check still fails (exit {code}): {first}"
    return True, ""


def _h_healthy(state):
    if not _h_probe(state)[0]:
        return False, "make the health check succeed first"
    c = ctr(state, "shop")
    if rtm.rt(state)["clock"] - c["rtst"].get("started_at", 0) < 10:
        return False, "wait one health interval (sleep 12), then docker ps should show (healthy)"
    return True, ""


def _h_kept(state):
    c = ctr(state, "shop")
    if c and not rtm.health_cfg(state, c):
        return False, "the health check was disabled: fix it, do not remove it"
    return True, ""


LABS.register(
    "dock-healthcheck-unhealthy",
    title="shop Container Shows (unhealthy) Although the App Is Fine",
    ticket=("`shop` is up but `docker ps` reports it unhealthy and the orchestrator keeps pulling it from rotation. The "
            "image's HEALTHCHECK is `curl -f http://localhost:8080/health`. Work out everything that is wrong with the "
            "check, ship a fixed image, and run `shop` from it so it reports healthy. Disabling the health check is not "
            "an acceptable fix."),
    setup=_setup_health,
    tasks=[
        ("diagnose", "Read the health-check log",
         "docker inspect shop: State.Health.Log shows the exit code and output of the last probes.", _h_diag),
        ("tool", "A new image has the health-check program installed",
         "The log says curl is not found. Add RUN apt-get update && apt-get install -y curl to the Dockerfile (apt-get update first, or the install cannot find the package), then docker build -t acme/shop:1.4.1 .", _h_tool),
        ("probe", "The check command succeeds against the running container",
         "After installing curl the check still fails: the app listens on 3000, not 8080. Fix the URL in the Dockerfile, rebuild, docker rm -f shop and docker run -d --name shop -p 3000:3000 acme/shop:1.4.1.", _h_probe),
        ("healthy", "`docker ps` reports (healthy)",
         "Health is evaluated every 10 s. sleep 12, then docker ps.", _h_healthy),
    ],
    constraints=[_h_kept],
    limitations=["The health command is evaluated for curl, wget, pg_isready, redis-cli, test and shell builtins; other programs report as not modelled.",
                 "Timeouts are not simulated; a probe either answers or is refused. Intervals use the lab's logical clock (sleep advances it)."],
)


# ── 7. compose: api starts before db is ready ───────────────────────────────

COMPOSE_BROKEN = """
services:
  db:
    image: postgres:16
    environment:
      POSTGRES_PASSWORD: lab-only-pw
  api:
    image: acme/api:1.0
    depends_on:
      - db
    ports:
      - "8080:8080"
"""


def _compose_doc(state: dict) -> dict | None:
    return cli.compose_load(state, cli.Out())


def _last_edit_clock(state: dict, name: str) -> int:
    return max([e["clock"] for e in rtm.rt(state).get("evidence", []) if e["kind"] in ("edit-file", "write") and e["target"] == name] or [-1])


def _api_image(state: dict, dockerfile_name: str = "api.py") -> None:
    add_file(state, "Dockerfile", f"FROM python:3.12-slim\nWORKDIR /srv\nCOPY {dockerfile_name} ./\nEXPOSE 8080\nCMD [\"python\", \"{dockerfile_name}\"]\n")
    add_file(state, dockerfile_name, "# api (modelled application)\n")


def _setup_compose_order(state: dict) -> None:
    _api_image(state)
    app_model(state, "api.py", name="api", listen=[8080], health_path="/health", mem_mb=60, connects=[{"host": "db", "port": 5432}])
    build_image(state, "acme/api:1.0")
    del rtm.rt(state)["files"]["Dockerfile"], rtm.rt(state)["files"]["api.py"]
    rtm.rt(state)["project"] = "shop"
    add_file(state, "docker-compose.yml", COMPOSE_BROKEN)
    sh(state, "docker compose up -d")
    finish_setup(state)


def _co_diag(state):
    return (True, "") if saw(state, "logs", "compose-logs", "inspect", target="api") or saw(state, "compose-logs") else (False, "read why api exited: docker compose logs api")


def _co_health(state):
    doc = _compose_doc(state)
    db = ((doc or {}).get("services") or {}).get("db") or {}
    if not (db.get("healthcheck") or {}).get("test"):
        return False, "give the db service a healthcheck (for example pg_isready -U postgres) so Compose can tell when Postgres is ready"
    return True, ""


def _co_condition(state):
    doc = _compose_doc(state)
    api = ((doc or {}).get("services") or {}).get("api") or {}
    if cli._dep_map(api).get("db") != "service_healthy":
        return False, "api only waits for db to START; use the long depends_on form with condition: service_healthy"
    return True, ""


def _co_running(state):
    if not (_co_health(state)[0] and _co_condition(state)[0]):
        return False, "fix the compose file first (db healthcheck, api depends_on condition)"
    api, db = ctr(state, "shop-api-1"), ctr(state, "shop-db-1")
    if not (is_up(api) and is_up(db)):
        return False, "run docker compose up -d so both containers are recreated from the fixed file"
    edit = _last_edit_clock(state, "docker-compose.yml")
    if db["rtst"].get("started_at", 0) < edit:
        return False, "the db container predates your compose edit: docker compose up -d must recreate it"
    if api["rtst"].get("started_at", 0) < db["rtst"].get("ready_at", 0):
        return False, "api started before db was ready"
    if api["rtst"].get("restarts", 0) != 0:
        return False, "api crashed and was restarted by its policy: ordering is still wrong"
    return True, ""


def _co_serving(state):
    if not _co_running(state)[0]:
        return False, "bring the stack up cleanly first"
    res, status, _ = rtm.probe(state, None, "localhost", 8080, "/health")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8080/health does not answer")


def _co_intact(state):
    doc = _compose_doc(state) or {}
    svcs = doc.get("services") or {}
    api = svcs.get("api") or {}
    if set(svcs) != {"db", "api"} or "8080:8080" not in [str(p) for p in api.get("ports", [])]:
        return False, "the stack must still be the same two services with api published on 8080"
    return True, ""


LABS.register(
    "dock-compose-depends-on-ordering",
    title="Compose Stack: api Crashes Because db Is Not Ready Yet",
    ticket=("After `docker compose up -d` on a cold host the `api` service exits with a database connection error, while "
            "`db` is fine and running. Re-running `up` sometimes makes it work, which is not good enough for a cold "
            "start. Fix the compose file so the ordering is guaranteed (not hidden behind a restart policy), then "
            "bring the stack up from the edited file."),
    setup=_setup_compose_order,
    tasks=[
        ("diagnose", "Read why `api` exits", "docker compose logs api shows connection refused to db:5432.", _co_diag),
        ("healthcheck", "db declares a healthcheck",
         "Open docker-compose.yml in the Files tab. Under db add: healthcheck: {test: [\"CMD-SHELL\", \"pg_isready -U postgres\"], interval: 2s, retries: 15}", _co_health),
        ("condition", "api waits for db to be healthy",
         "Short `depends_on: [db]` only orders start. Use: depends_on: {db: {condition: service_healthy}}", _co_condition),
        ("running", "A fresh `docker compose up -d` brings both up, api without a restart",
         "docker compose up -d recreates changed services; Compose waits for db to become healthy before creating api.", _co_running),
        ("serving", "http://localhost:8080/health answers", "curl -s localhost:8080/health", _co_serving),
    ],
    constraints=[_co_intact],
    limitations=["Compose is a subset: services, image/build (context .), ports, environment/env_file, volumes, networks, depends_on conditions, healthcheck, restart, mem_limit, user, command/entrypoint. No profiles, extends, secrets or configs.",
                 "Postgres readiness is a fixed 6 logical seconds; real start-up depends on recovery and data size."],
)


# ── 8. compose: variable interpolation and environment mistakes ─────────────

COMPOSE_ENV = """
services:
  db:
    image: postgres:16
    environment:
      POSTGRES_PASSWORD: ${DB_PASSWORD}
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 2s
      retries: 10
  api:
    image: acme/envapi:1.0
    depends_on:
      db:
        condition: service_healthy
    environment:
      DB_HOSTNAME: db
      LOG_LEVEL: verbose
    ports:
      - "8080:8080"
"""
DB_PW = "s3cret-lab-only-9d41"


def _setup_compose_env(state: dict) -> None:
    _api_image(state, "envapi.py")
    app_model(state, "envapi.py", name="envapi", listen=[8080], health_path="/health", mem_mb=60, needs_env=["DB_HOST", "LOG_LEVEL"],
              env_values={"LOG_LEVEL": ["debug", "info", "warning", "error"]}, connects=[{"host": "db", "port": 5432, "env": "DB_HOST"}])
    build_image(state, "acme/envapi:1.0")
    del rtm.rt(state)["files"]["Dockerfile"], rtm.rt(state)["files"]["envapi.py"]
    rtm.rt(state)["project"] = "shop"
    add_file(state, "docker-compose.yml", COMPOSE_ENV)
    add_file(state, ".env", f"DB_PASWORD={DB_PW}")
    sh(state, "docker compose up -d")
    finish_setup(state)


def _ce_interp(state):
    o = cli.Out()
    doc = cli.compose_load(state, o)
    if doc is None:
        return False, o.lines[-1] if o.lines else "the compose file does not parse"
    warns = [ln for ln in o.lines if ln.startswith("WARN")]
    if warns:
        return False, warns[0].replace("WARN[0000] ", "")
    return True, ""


def _ce_db(state):
    if not _ce_interp(state)[0]:
        return False, "resolve the unset compose variable first"
    db = ctr(state, "shop-db-1")
    if not is_up(db):
        return False, "run docker compose up -d: `db` is not running"
    if not rtm.effective_env(db).get("POSTGRES_PASSWORD"):
        return False, "`db` was created with an empty POSTGRES_PASSWORD"
    return True, ""


def _ce_api(state):
    api = ctr(state, "shop-api-1")
    if not _ce_db(state)[0]:
        return False, "get `db` running with its password first"
    if not api:
        return False, "`api` has not been created yet: docker compose up -d"
    if not is_up(api):
        return False, f"`api` exited ({api['exitCode']}): {(api['rtst'].get('logs') or [''])[-1]}"
    return True, ""


def _ce_final(state):
    if not _ce_api(state)[0]:
        return False, "get both services running first"
    res, status, _ = rtm.probe(state, None, "localhost", 8080, "/health")
    if not (res == "ok" and status == 200):
        return False, "http://localhost:8080/health does not answer"
    return True, ""


def _ce_secret_kept_out(state):
    compose = rtm.context_files(state).get("docker-compose.yml", {}).get("content", "")
    if DB_PW in compose:
        return False, "the password is hard-coded in docker-compose.yml: keep it in .env and reference ${DB_PASSWORD}"
    envf = rtm.context_files(state).get(".env", {}).get("content", "")
    if "DB_PASSWORD=" not in envf:
        return False, "the password must live in .env as DB_PASSWORD"
    return True, ""


LABS.register(
    "dock-compose-env-interpolation",
    title="Compose Stack Fails: Unset Variable and Wrong Environment Names",
    ticket=("`docker compose up -d` warns about a variable, `db` exits at once and `api` is never created. The "
            "application team says `api` reads DB_HOST and LOG_LEVEL (one of debug, info, warning, error). Fix the "
            "configuration so both services run. The database password belongs in `.env`, never hard-coded in the "
            "compose file."),
    setup=_setup_compose_env,
    tasks=[
        ("interpolation", "`docker compose config` resolves every variable",
         "docker compose config prints WARN The \"DB_PASSWORD\" variable is not set. Compare the name in .env (Files tab) with the one in the compose file.", _ce_interp),
        ("db", "`db` runs with a non-empty password",
         "Fix the variable name in .env, then docker compose up -d. docker compose logs db explains the earlier exit.", _ce_db),
        ("api", "`api` runs with a valid environment",
         "docker compose logs api names the missing/invalid variable. Rename DB_HOSTNAME to DB_HOST and use a valid LOG_LEVEL, then docker compose up -d.", _ce_api),
        ("serving", "http://localhost:8080/health answers", "curl -s localhost:8080/health", _ce_final),
    ],
    constraints=[_ce_secret_kept_out],
    limitations=["Compose interpolation covers ${VAR}, ${VAR:-default} and ${VAR:?error} with values from .env; shell-environment overrides and --env-file flags on compose are not modelled.",
                 "The credential is a lab fixture and grants access to nothing."],
)


# ── 9. registry: tag, login, push, deploy by registry reference ─────────────

def _setup_registry(state: dict) -> None:
    add_file(state, "Dockerfile", "FROM python:3.12-slim\nWORKDIR /srv\nCOPY api.py ./\nEXPOSE 8080\nCMD [\"python\", \"api.py\"]\n")
    add_file(state, "api.py", "# api v1.9 (modelled application)\n")
    app_model(state, "api.py", name="api", listen=[8080], health_path="/health", mem_mb=60)
    build_image(state, "acme/api:1.9")
    reg = cli.registry(state)
    reg["logged_in"] = True
    sh(state, "docker tag acme/api:1.9 registry.local:5000/acme/api:1.9")
    sh(state, "docker push registry.local:5000/acme/api:1.9")
    reg["logged_in"] = False
    sh(state, "docker rmi registry.local:5000/acme/api:1.9")
    sh(state, "docker rmi acme/api:1.9")
    add_file(state, "api.py", "# api v2.0 (modelled application) - adds the /v2/orders endpoint\n")
    build_image(state, "acme/api:2.0")
    finish_setup(state)
    rtm.rt(state)["registry_190"] = reg["repos"]["acme/api"]["1.9"]["digest"]


REG = "registry.local:5000"


def _rg_tag(state):
    local, tagged = rtm.find_image(state, "acme/api:2.0"), rtm.find_image(state, f"{REG}/acme/api:2.0")
    if not tagged or not local or tagged["id"] != local["id"]:
        return False, f"tag the 2.0 image for the private registry: docker tag acme/api:2.0 {REG}/acme/api:2.0"
    return True, ""


def _rg_login(state):
    return (True, "") if cli.registry(state)["logged_in"] else (False, f"the registry needs credentials: docker login {REG} -u deploy -p <token from the ticket>")


def _rg_push(state):
    ent = cli.registry(state)["repos"].get("acme/api", {}).get("2.0")
    local = rtm.find_image(state, "acme/api:2.0")
    if not ent or not local or ent["image_id"] != local["id"]:
        return False, f"{REG}/acme/api:2.0 is not in the registry yet: docker push {REG}/acme/api:2.0"
    return True, ""


def _rg_deploy(state):
    if not _rg_push(state)[0]:
        return False, "push the image first"
    for c in state.get("containers", []):
        if c["image"] == f"{REG}/acme/api:2.0" and is_up(c):
            return True, ""
    return False, f"run the release from the registry reference: docker run -d --name api-2 {REG}/acme/api:2.0"


def _rg_pinned(state):
    ent = cli.registry(state)["repos"].get("acme/api", {}).get("1.9")
    if not ent or ent["digest"] != rtm.rt(state).get("registry_190"):
        return False, "the production tag acme/api:1.9 in the registry was overwritten - it must stay unchanged"
    return True, ""


LABS.register(
    "dock-registry-tag-push",
    title="Release 2.0 Will Not Push: Denied, Then No Credentials",
    ticket=("Release 2.0 is built locally as `acme/api:2.0`. `docker push acme/api:2.0` is denied. The release must live "
            f"in the team's private registry at {REG} (user `deploy`, token `lab-push-token-7f3a`: a lab fixture) and be "
            "started from its registry reference. Production still pins `acme/api:1.9` in that registry; it must not change."),
    setup=_setup_registry,
    tasks=[
        ("tag", "The image carries the registry's repository name",
         "A push goes to the registry named in the tag's prefix. docker tag acme/api:2.0 registry.local:5000/acme/api:2.0", _rg_tag),
        ("login", "Signed in to the private registry",
         "docker push without credentials says `no basic auth credentials`. docker login registry.local:5000 -u deploy -p <token>", _rg_login),
        ("push", "The 2.0 tag exists in the registry with your image",
         "docker push registry.local:5000/acme/api:2.0", _rg_push),
        ("deploy", "A container runs from the registry reference",
         "docker run -d --name api-2 registry.local:5000/acme/api:2.0 and confirm with docker ps.", _rg_deploy),
    ],
    constraints=[_rg_pinned],
    limitations=["One private registry host with basic auth and a single user; token services, TLS, content trust and layer-level push progress are not modelled.",
                 "docker.io pushes are always denied here (no Docker Hub account exists in the lab)."],
)


# ── 12. a bind mount that hides the image's code ────────────────────────────

def _setup_bind(state: dict) -> None:
    add_file(state, "Dockerfile", """
FROM python:3.12-slim
WORKDIR /app
COPY server.py ./
EXPOSE 8000
CMD ["python", "server.py"]
""")
    add_file(state, "server.py", "# site server (modelled application)\n")
    app_model(state, "server.py", name="site", listen=[8000], health_path="/", mem_mb=45, reads=["/etc/site/site.conf"])
    build_image(state, "acme/site:1")
    r = rtm.rt(state)
    r["hostdirs"]["/srv/site-code"] = {"/": {"dir": True, "mode": "0755", "uid": 1000, "gid": 1000}}
    r["hostdirs"]["/srv/site-conf"] = {"/": {"dir": True, "mode": "0755", "uid": 0, "gid": 0},
                                       "/site.conf": {"dir": False, "mode": "0644", "uid": 0, "gid": 0, "content": "title = Acme\n"}}
    sh(state, "docker run -d --name site -p 8000:8000 -v /srv/site-code:/app -v /srv/site-conf:/etc/site:ro acme/site:1")
    finish_setup(state)


def _bd_diag(state):
    return (True, "") if saw(state, "logs", target="site") else (False, "read why `site` exits: docker logs site")


def _bd_visible(state):
    c = ctr(state, "site")
    if not c:
        return False, "`site` is gone"
    node = rtm.fs_get(state, c, "/app/server.py")[0]
    if node is None:
        shadow = [m["source"] for m in c["cfg"]["mounts"] if m["target"].rstrip("/") == "/app"]
        return False, f"/app/server.py is not visible in the container: {shadow[0] + ' is mounted over /app and hides the image content' if shadow else 'it is missing'}"
    return True, ""


def _bd_running(state):
    if not _bd_visible(state)[0]:
        return False, "make the image's code visible first"
    c = ctr(state, "site")
    return (True, "") if is_up(c) else (False, f"`site` is {c['state']} (exit {c['exitCode']}): docker logs site")


def _bd_serving(state):
    if not _bd_running(state)[0]:
        return False, "start `site` first"
    res, status, _ = rtm.probe(state, None, "localhost", 8000, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8000 does not answer: publish container port 8000 on host port 8000")


def _bd_conf(state):
    c = ctr(state, "site")
    if not c or not any(m["target"] == "/etc/site" and m["source"] == "/srv/site-conf" and m.get("ro") for m in c["cfg"]["mounts"]):
        return False, "the read-only configuration mount /srv/site-conf -> /etc/site must stay in place"
    return True, ""


LABS.register(
    "dock-bind-mount-shadows-code",
    title="site Container Cannot Find Its Own Code After Adding a Bind Mount",
    ticket=("A developer added `-v /srv/site-code:/app` to `docker run` for hot reload on a workstation. On this server "
            "that directory is empty and `site` now exits with `can't open file '/app/server.py'`. The site config "
            "mount (`/srv/site-conf` read-only at /etc/site) is legitimate and must stay. Get `site` serving on port 8000."),
    setup=_setup_bind,
    tasks=[
        ("diagnose", "Read why `site` exits", "docker logs site: python cannot open /app/server.py.", _bd_diag),
        ("visible", "The image's /app content is visible in the container",
         "A bind mount hides whatever the image has at its target. Recreate site without the /srv/site-code mount (a named volume would be populated from the image instead). Check: docker exec site ls /app.", _bd_visible),
        ("running", "`site` is running", "docker rm -f site, then docker run -d --name site -p 8000:8000 -v /srv/site-conf:/etc/site:ro acme/site:1", _bd_running),
        ("serving", "http://localhost:8000 answers and the config mount is intact", "curl -s localhost:8000", lambda s: _bd_serving(s) if _bd_conf(s)[0] else _bd_conf(s)),
    ],
    constraints=[_bd_conf],
    limitations=["Bind mounts are modelled as host directories with a file table (ownership and mode); inotify, hot reload and macOS/Windows file-sharing behaviour are not.",
                 "Mounting a bind source that does not exist on the host creates a root-owned empty directory (the -v behaviour); --mount refuses, as documented."],
)
