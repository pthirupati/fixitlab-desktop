"""Compose labs: profiles, override files, network topology (internal networks, published ports) and health-gated startup."""

from __future__ import annotations

import yaml

from . import docker_cli as cli
from . import docker_compose as comp
from . import docker_rt as rtm
from .docker_labs import LABS, add_file, app_model, build_image, ctr, finish_setup, is_up, saw, sh


def _doc(state: dict, files: list[str] | None = None) -> dict | None:
    return comp.load(state, cli.Out(), files)


def _svc(doc: dict | None, name: str) -> dict:
    return ((doc or {}).get("services") or {}).get(name) or {}


def _as_env(svc: dict) -> dict:
    return comp._as_env_map(svc.get("environment"))


def _image(state: dict, tag: str, source: str, port: int, base: str = "python:3.12-slim", **spec) -> None:
    """Build `tag` from a throw-away context so a compose service can use it. The project files are restored afterwards."""
    files = rtm.context_files(state)
    saved = {k: files.get(k) for k in ("Dockerfile", source)}
    interp = "node" if base.startswith("node") else "python"
    files["Dockerfile"] = {"content": f"FROM {base}\nWORKDIR /srv\nCOPY {source} ./\nEXPOSE {port}\nCMD [\"{interp}\", \"{source}\"]\n", "mode": "0644"}
    files[source] = {"content": f"// {tag} (modelled application)\n", "mode": "0644"}
    rtm.rt(state).setdefault("app_models", {})[source] = dict({"name": tag.split("/")[-1].split(":")[0], "listen": [port], "health_path": "/health", "mem_mb": 40}, **spec)
    build_image(state, tag)
    for k, v in saved.items():
        if v is None:
            files.pop(k, None)
        else:
            files[k] = v
    files.pop(source, None)


# ── 1. a service that only runs under a profile ─────────────────────────────

PROFILES_YML = """services:
  db:
    image: postgres:16
    environment:
      POSTGRES_PASSWORD: ${DB_PASSWORD:-lab-only-pw}
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 2s
      retries: 10
  api:
    image: acme/jobapi:1.0
    depends_on:
      db:
        condition: service_healthy
    ports:
      - "8090:8090"
  worker:
    image: acme/jobworker:1.0
    profiles: ["jobs"]
    depends_on:
      - api
  debug-shell:
    image: alpine:3.20
    command: sleep 3600
    profiles: ["debug"]
"""


def _setup_profiles(state: dict) -> None:
    _image(state, "acme/jobapi:1.0", "api.py", 8090)
    _image(state, "acme/jobworker:1.0", "worker.py", 9000, connects=[{"host": "api", "port": 8090}])
    add_file(state, "docker-compose.yml", PROFILES_YML)
    add_file(state, ".env", "DB_PASSWORD=lab-only-pw")
    sh(state, "docker compose up -d")
    finish_setup(state)


def _pf_diag(state):
    return (True, "") if saw(state, "compose-config", "compose-ps") else (False, "compare what runs with what is defined: docker compose ps -a, docker compose config --services, docker compose config --profiles")


def _pf_worker(state):
    c = ctr(state, "app-worker-1")
    return (True, "") if is_up(c) else (False, "`worker` is not running: it has `profiles: [jobs]`, so a plain `docker compose up -d` skips it")


def _pf_persist(state):
    if not _pf_worker(state)[0]:
        return False, "start the worker first"
    doc = _doc(state)
    if doc is None:
        return False, "docker-compose.yml no longer loads"
    on = comp.enabled_services(doc, comp.active_profiles(state, [], doc), [])
    if "worker" not in on:
        return False, "the deploy script runs a plain `docker compose up -d`: make that start the worker, e.g. COMPOSE_PROFILES=jobs in .env (or drop the profile from the worker)"
    return True, ""


def _pf_debug(state):
    if not _pf_persist(state)[0]:
        return False, "make the worker part of the normal deploy first"
    doc = _doc(state)
    if "debug" not in comp._as_list(_svc(doc, "debug-shell").get("profiles")):
        return False, "`debug-shell` must stay behind its `debug` profile: it is an interactive tool, not part of production"
    if comp.enabled_services(doc, comp.active_profiles(state, [], doc), []).count("debug-shell"):
        return False, "the debug profile is enabled for every deploy (check COMPOSE_PROFILES in .env)"
    if any(c["composeService"] == "debug-shell" and c["state"] == "running" for c in state.get("containers", [])):
        return False, "`debug-shell` is running in production: docker compose rm -sf debug-shell"
    return True, ""


def _pf_stack(state):
    if not _pf_debug(state)[0]:
        return False, "keep the debug profile off first"
    for n in ("app-db-1", "app-api-1", "app-worker-1"):
        if not is_up(ctr(state, n)):
            return False, f"{n} is not running"
    res, status, _ = rtm.probe(state, None, "localhost", 8090, "/health")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8090/health does not answer")


LABS.register(
    "dock-compose-profiles-missing-worker",
    title="The Job Worker Never Starts After `docker compose up -d`",
    ticket=("Background jobs stopped after the last deploy: the `worker` service is defined in docker-compose.yml but `docker ps` does not list it. "
            "The deploy script runs a plain `docker compose up -d` and must keep doing so. Make the worker part of that deploy, but keep the "
            "interactive `debug-shell` service out of production."),
    setup=_setup_profiles,
    tasks=[
        ("diagnose", "Compare running services with defined services", "docker compose config --services lists worker; docker compose config --profiles shows `jobs` and `debug`.", _pf_diag),
        ("worker", "`worker` is running", "Services with `profiles:` start only when the profile is active: docker compose --profile jobs up -d.", _pf_worker),
        ("persist", "A plain `docker compose up -d` starts it too", "Put COMPOSE_PROFILES=jobs in the .env file (Files tab), or remove `profiles: [jobs]` from the worker. Check with docker compose config --services.", _pf_persist),
        ("debug", "`debug-shell` stays behind its profile and is not running", "Do not enable the `debug` profile globally; keep its profiles line.", _pf_debug),
        ("stack", "db, api and worker run and the API answers on 8090", "docker compose ps; curl localhost:8090/health", _pf_stack),
    ],
    constraints=[lambda s: (True, "") if is_up(ctr(s, "app-db-1")) and is_up(ctr(s, "app-api-1")) else (False, "db and api must stay up")],
    limitations=["Compose profiles, COMPOSE_PROFILES and explicit service selection are modelled as in Compose v2; --profile is a global option (before `up`).",
                 "The services are scripted models; the worker only needs the api to be reachable by name."],
)


# ── 2. a forgotten docker-compose.override.yml ──────────────────────────────

BASE_YML = """services:
  db:
    image: postgres:16
    environment:
      POSTGRES_PASSWORD: ${DB_PASSWORD:-lab-only-pw}
  api:
    image: acme/orders-api:1.9
    environment:
      DB_HOST: db
    depends_on:
      - db
    ports:
      - "8091:8091"
"""
OVERRIDE_YML = """# docker-compose.override.yml: local development tweaks (copied to the server by mistake)
services:
  db:
    ports:
      - "5432:5432"
    restart: unless-stopped
  api:
    image: acme/orders-api:dev
    environment:
      DEBUG: "1"
    volumes:
      - ./:/srv/src
    restart: unless-stopped
"""


def _setup_override(state: dict) -> None:
    _image(state, "acme/orders-api:1.9", "orders.py", 8091)
    _image(state, "acme/orders-api:dev", "orders.py", 8091)
    add_file(state, "docker-compose.yml", BASE_YML)
    add_file(state, "docker-compose.override.yml", OVERRIDE_YML)
    sh(state, "docker compose up -d")
    finish_setup(state)


def _ov_diag(state):
    return (True, "") if saw(state, "compose-config") else (False, "ask Compose what it really runs: docker compose config (it merges every file it loads)")


def _ov_merged_ok(state):
    doc = _doc(state)
    if doc is None:
        return False, "the compose files do not load"
    api, db = _svc(doc, "api"), _svc(doc, "db")
    if api.get("image") != "acme/orders-api:1.9":
        return False, f"the merged `api` image is {api.get('image')}: production runs acme/orders-api:1.9"
    if _as_env(api).get("DEBUG") not in (None, "0", "", "false"):
        return False, "DEBUG is still switched on in the merged configuration"
    if db.get("ports"):
        return False, "the database port is still published in the merged configuration (a database must not listen on the host)"
    if any(":" in str(v if not isinstance(v, dict) else v.get("source", "")) and str(v).startswith(("./", "/", ".")) for v in comp._as_list(api.get("volumes"))):
        return False, "the merged `api` still bind-mounts the source tree"
    return True, ""


def _ov_restart(state):
    if not _ov_merged_ok(state)[0]:
        return False, "remove the development settings first"
    doc = _doc(state)
    for n in ("db", "api"):
        if _svc(doc, n).get("restart") != "unless-stopped":
            return False, f"`{n}` lost its restart policy (it came from the override file): production needs `restart: unless-stopped` in docker-compose.yml"
    return True, ""


def _ov_running(state):
    if not _ov_restart(state)[0]:
        return False, "make the compose configuration production-safe first"
    api, db = ctr(state, "app-api-1"), ctr(state, "app-db-1")
    if not is_up(api) or not is_up(db):
        return False, "run docker compose up -d to apply the corrected files"
    if api["image"] != "acme/orders-api:1.9":
        return False, f"the running `api` still uses {api['image']}: docker compose up -d recreates it from the corrected files"
    if any(e.startswith("DEBUG=") and e != "DEBUG=0" for e in api["cfg"].get("env", [])):
        return False, "the running `api` still has DEBUG set"
    if any(m["type"] == "bind" for m in api["cfg"].get("mounts", [])):
        return False, "the running `api` still has the source tree bind-mounted"
    if db["cfg"].get("ports"):
        return False, "the running `db` still publishes port 5432"
    return True, ""


def _ov_serving(state):
    if not _ov_running(state)[0]:
        return False, "apply the corrected configuration first"
    res, status, _ = rtm.probe(state, None, "localhost", 8091, "/health")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8091/health does not answer")


LABS.register(
    "dock-compose-override-surprise",
    title="Production Runs the Dev Image: a Forgotten docker-compose.override.yml",
    ticket=("The production host is running `acme/orders-api:dev` with DEBUG on, the source tree bind-mounted and Postgres published on port 5432, "
            "although docker-compose.yml names the 1.9 release and no ports for the database. Find where the extra settings come from and "
            "fix the configuration so a plain `docker compose up -d` is production-safe. Careful: the file you will find also carries "
            "a restart policy that production does need."),
    setup=_setup_override,
    tasks=[
        ("diagnose", "Ask Compose for the merged configuration", "docker compose config prints what Compose really uses; ls shows docker-compose.override.yml, which Compose loads automatically.", _ov_diag),
        ("merged", "The merged configuration is production-safe", "In the override file remove the api image/DEBUG/volumes and the db ports (or delete the file). Re-run docker compose config to check.", _ov_merged_ok),
        ("restart", "Both services keep `restart: unless-stopped`", "The override file was the only place with the restart policy: move it into docker-compose.yml before deleting the override.", _ov_restart),
        ("running", "The running stack matches: api 1.9, no DEBUG, no bind mount, db not published", "docker compose up -d recreates services whose configuration changed.", _ov_running),
        ("serving", "http://localhost:8091/health answers", "curl http://localhost:8091/health", _ov_serving),
    ],
    constraints=[lambda s: (True, "") if comp.load(s, cli.Out()) is not None else (False, "the compose files must still load")],
    limitations=["Compose's merge rules are modelled (maps merge, sequences like ports append, scalars are replaced, `command` is replaced); `extends`, `include` and anchors across files are not.",
                 "docker compose config prints a normalised view close to, but not byte-identical with, the real output."],
)


# ── 3. database published to the world, flat network ────────────────────────

SHOP_YML = """services:
  db:
    image: postgres:16
    environment:
      POSTGRES_PASSWORD: ${DB_PASSWORD:-lab-only-pw}
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U postgres"]
      interval: 2s
      retries: 10
    ports:
      - "5432:5432"
  api:
    image: acme/shop-api:2.0
    depends_on:
      db:
        condition: service_healthy
  web:
    image: nginx:1.25
    depends_on:
      - api
    ports:
      - "8080:80"
"""


def _setup_topology(state: dict) -> None:
    _image(state, "acme/shop-api:2.0", "shop.py", 8092, connects=[{"host": "db", "port": 5432}])
    add_file(state, "docker-compose.yml", SHOP_YML)
    sh(state, "docker compose up -d")
    finish_setup(state)


def _tp_diag(state):
    return (True, "") if saw(state, "ss", "port", "compose-config", "curl") else (False, "check exposure: ss -ltn on the host, docker compose ps, docker port app-db-1")


def _tp_unpublished(state):
    doc = _doc(state)
    if doc is None:
        return False, "docker-compose.yml no longer loads"
    if _svc(doc, "db").get("ports"):
        return False, "`db` still publishes 5432 in docker-compose.yml: other containers reach it by name over the network, nothing on the host needs it"
    return True, ""


def _net_decl(doc: dict, name: str) -> dict:
    return (doc.get("networks") or {}).get(name) or {}


def _tp_networks(state):
    if not _tp_unpublished(state)[0]:
        return False, "remove the published port first"
    doc = _doc(state)
    names = lambda svc: set(svc.get("networks") if isinstance(svc.get("networks"), (list, dict)) and svc.get("networks") else ["default"])
    db_nets, web_nets, api_nets = names(_svc(doc, "db")), names(_svc(doc, "web")), names(_svc(doc, "api"))
    if "default" in db_nets or not db_nets:
        return False, "`db` must not sit on the default network: give it a private backend network"
    if not all(_net_decl(doc, n).get("internal") for n in db_nets):
        return False, "the database network should be `internal: true` so nothing on it can reach the outside world either"
    if db_nets & web_nets:
        return False, "web and db share a network: the web tier must not be able to reach the database"
    if not (db_nets & api_nets):
        return False, "api must share the backend network with db"
    if not (api_nets & web_nets):
        return False, "api must share a frontend network with web"
    return True, ""


def _tp_up(state):
    if not _tp_networks(state)[0]:
        return False, "define the networks first"
    for n in ("app-db-1", "app-api-1", "app-web-1"):
        if not is_up(ctr(state, n)):
            return False, f"{n} is not running: docker compose up -d applies the new topology"
    db = ctr(state, "app-db-1")
    if db["cfg"].get("ports"):
        return False, "the running `db` still publishes a port: recreate it (docker compose up -d)"
    return True, ""


def _tp_isolation(state):
    if not _tp_up(state)[0]:
        return False, "bring the stack up first"
    web, api, db = ctr(state, "app-web-1"), ctr(state, "app-api-1"), ctr(state, "app-db-1")
    if rtm.resolve_host(state, web, "db") is not None:
        return False, "web can still resolve and reach `db`"
    if rtm.probe(state, api, "db", 5432)[0] != "ok":
        return False, "api cannot reach db:5432 any more"
    if rtm.probe(state, None, "localhost", 5432)[0] != "refused":
        return False, "port 5432 still answers on the host"
    return True, ""


def _tp_serving(state):
    if not _tp_isolation(state)[0]:
        return False, "finish the isolation first"
    res, status, _ = rtm.probe(state, None, "localhost", 8080, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8080 does not answer")


LABS.register(
    "dock-compose-db-exposed-internal",
    title="Pen Test: Postgres Is Reachable From the Internet and From the Web Tier",
    ticket=("The penetration test reached Postgres on port 5432 from outside, and a compromised `web` container could talk to it directly. "
            "Rework the Compose file: publish nothing for `db`, put it on a private internal backend network shared only with `api`, and keep `web` "
            "on a frontend network with `api`. Apply it and prove web cannot reach db while api still can."),
    setup=_setup_topology,
    tasks=[
        ("diagnose", "Confirm the exposure", "ss -ltn on the host shows 5432; docker compose ps lists 0.0.0.0:5432->5432.", _tp_diag),
        ("unpublish", "`db` publishes no port", "Delete the ports: entry of db in docker-compose.yml.", _tp_unpublished),
        ("networks", "db sits on an internal backend network shared only with api; web is on a frontend network with api",
         "Add top-level networks: frontend: {} and backend: {internal: true}; db -> [backend], api -> [frontend, backend], web -> [frontend].", _tp_networks),
        ("up", "The stack runs with the new topology", "docker compose up -d recreates what changed.", _tp_up),
        ("isolation", "api reaches db, web does not, the host does not", "docker exec app-api-1 curl db:5432 answers; docker exec app-web-1 curl db fails to resolve; curl localhost:5432 is refused.", _tp_isolation),
        ("serving", "http://localhost:8080 answers", "curl http://localhost:8080", _tp_serving),
    ],
    constraints=[],
    limitations=["Networks are modelled as membership: names resolve and ports are reachable only between containers that share a network; `internal: true` cuts outbound access and host publishing. Firewalls and iptables are not modelled.",
                 "The api is a scripted model that must reach db:5432 to start."],
)


# ── 4. health-gated startup with a wrong port and no start period ───────────

PAY_YML = """services:
  api:
    image: acme/payments-api:1.0
    healthcheck:
      test: ["CMD", "wget", "-qO-", "http://localhost:8081/health"]
      interval: 5s
      timeout: 3s
      retries: 3
    ports:
      - "8093:8093"
  web:
    image: nginx:1.25
    depends_on:
      api:
        condition: service_healthy
    ports:
      - "8080:80"
"""


def _setup_hc(state: dict) -> None:
    _image(state, "acme/payments-api:1.0", "server.js", 8093, base="node:20-alpine", ready_after=25)
    add_file(state, "docker-compose.yml", PAY_YML)
    sh(state, "docker compose up -d")
    finish_setup(state)


def _hc_diag(state):
    return (True, "") if saw(state, "inspect", "compose-ps", "compose-logs", "logs") else (False, "read the failure: docker compose ps, docker inspect -f '{{json .State.Health}}' app-api-1")


def _hc_port(state):
    doc = _doc(state)
    test = " ".join(str(x) for x in comp._as_list(_svc(doc, "api").get("healthcheck", {}).get("test")))
    if "8093" not in test:
        return False, "the health check probes the wrong port: the service listens on 8093 (EXPOSE and ports say so)"
    return True, ""


def _hc_start(state):
    if not _hc_port(state)[0]:
        return False, "fix the health check port first"
    hc = _svc(_doc(state), "api").get("healthcheck", {})
    if rtm.parse_duration_s(hc.get("start_period"), 0) < 25:
        return False, "the service needs about 25 seconds to start but the health check starts counting failures at once (interval 5s x 3 retries): add start_period: 30s"
    return True, ""


def _hc_up(state):
    if not _hc_start(state)[0]:
        return False, "fix the health check first"
    api, web = ctr(state, "app-api-1"), ctr(state, "app-web-1")
    if not is_up(api):
        return False, "run docker compose up -d: Compose recreates api with the new health check"
    st = api["rtst"].get("health", {}).get("status")
    if st != "healthy":
        return False, f"`api` is {st}: wait for the start period (docker compose ps) or re-run docker compose up -d"
    if not is_up(web):
        return False, "`web` has not started: it waits for api to be healthy. docker compose up -d"
    return True, ""


def _hc_serving(state):
    if not _hc_up(state)[0]:
        return False, "bring the stack up first"
    doc = _doc(state)
    dep = comp.dep_map(_svc(doc, "web")).get("api")
    if dep != "service_healthy":
        return False, "web must keep `depends_on: api: condition: service_healthy`: the point is that it waits for a healthy api"
    res, status, _ = rtm.probe(state, None, "localhost", 8080, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8080 does not answer")


LABS.register(
    "dock-compose-healthcheck-wrong-port",
    title="`docker compose up` Fails: 'dependency failed to start: api is unhealthy'",
    ticket=("`docker compose up -d` stops with 'dependency failed to start: container app-api-1 is unhealthy', so `web` never starts. The payments API "
            "does listen on 8093, takes about 25 seconds to boot, and web must keep waiting for a healthy api (do not remove the dependency or the "
            "health check). Repair the health check and bring the stack up."),
    setup=_setup_hc,
    tasks=[
        ("diagnose", "Read the health check and its failures", "docker inspect -f '{{json .State.Health}}' app-api-1 shows the failing command and its output.", _hc_diag),
        ("port", "The health check probes the port the service listens on", "In docker-compose.yml the test hits 8081; the service listens on 8093.", _hc_port),
        ("start-period", "The check allows for the 25 second start-up", "Add start_period: 30s under healthcheck: failures during the start period do not count towards retries.", _hc_start),
        ("up", "api is healthy and web is running", "docker compose up -d (it recreates api because its configuration changed).", _hc_up),
        ("serving", "web answers on 8080 and still depends on a healthy api", "curl http://localhost:8080; docker compose config shows condition: service_healthy.", _hc_serving),
    ],
    constraints=[lambda s: (True, "") if _svc(_doc(s), "api").get("healthcheck") and not _svc(_doc(s), "api")["healthcheck"].get("disable") else (False, "the health check must stay: removing or disabling it hides the problem")],
    limitations=["Health checks run as `docker exec` inside the model: the wget/curl probe reaches the scripted application, which listens only after its start-up delay.",
                 "Interval, timeout, retries and start_period follow the Docker rules; the logical clock advances while `docker compose up` waits."],
)
