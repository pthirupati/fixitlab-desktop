"""The Docker, Kubernetes, Linux and RHEL incident lessons' own scenarios, and the state checks that grade them.

These lessons once ran on the graded labs' broken machines, so reading a lesson gave a lab away.  Each now has its own
services, images, namespaces, ports, files and fault, built on the same engines as the labs.  A world is registered with
`@world("resc-...")` and its check with `@check("resc-...")`; a check reads the engine state and returns (done, why).
Docker and Kubernetes worlds receive the engine state, Linux and RHEL worlds the lesson environment.
"""
from __future__ import annotations

import re

from .lesson_consoles_depth import WORLDS, world

CHECKS: dict = {}

OK = (True, "")


def check(key: str):
    def register(fn):
        CHECKS[key] = fn
        return fn
    return register


def _need(*pairs) -> tuple[bool, str]:
    """The first (condition, why) that does not hold.  Conditions are callables, so later ones may rely on earlier ones."""
    for cond, why in pairs:
        if not cond():
            return False, why
    return OK


# =========================================================================== Docker
def _docker():
    from apps.vmware_sim import docker_daemon, docker_labs, docker_rt

    return docker_labs, docker_rt, docker_daemon


def _up(state: dict, name: str):
    lab, _, _ = _docker()
    c = lab.ctr(state, name)
    return c if lab.is_up(c) else None


def _answers(state: dict, port: int, path: str = "/") -> bool:
    _, rtm, _ = _docker()
    res, status, _ = rtm.probe(state, None, "localhost", port, path)
    return res == "ok" and status == 200


def _publishes(c, host: int, container: int | None = None) -> bool:
    return bool(c) and any(int(p["host"]) == host and (container is None or int(p["container"]) == container)
                           for p in c["cfg"].get("ports", []))


def _mounted(c, source: str, target: str) -> bool:
    return any(m["type"] == "volume" and m["source"] == source and m["target"] == target for m in c["cfg"].get("mounts", []))


@world("resc-docker-port")
def _port_world(state: dict) -> None:
    lab, _, _ = _docker()
    lab.app_image(state, "northwind/catalog:5.1", "catalog.py", 4000, health_path="/")
    lab.sh(state, "docker run -d --name billing-ui -p 9090:80 nginx:1.25")
    lab.sh(state, "docker run -d --name catalog -p 9090:80 northwind/catalog:5.1")  # fails: the host port is taken
    lab.finish_setup(state)


@check("resc-docker-port")
def _port_check(state: dict):
    c = _up(state, "catalog")
    if c is None:
        return False, "`catalog` is not running: remove the failed container and run it on a free host port."
    if not any(int(p["host"]) != 9090 and int(p["container"]) == 4000 and _answers(state, int(p["host"])) for p in c["cfg"].get("ports", [])):
        return False, "`catalog` must answer on a free host port mapped to container port 4000."
    ui = _up(state, "billing-ui")
    return _need((lambda: _publishes(ui, 9090) and _answers(state, 9090), "`billing-ui` must keep serving on host port 9090."))


@world("resc-docker-network")
def _network_world(state: dict) -> None:
    lab, _, _ = _docker()
    lab.app_image(state, "northwind/billing:2.0", "billing.py", 7000, connects=[{"host": "ledger-db", "port": 5432}])
    lab.sh(state, "docker run -d --name ledger-db -e POSTGRES_PASSWORD=lesson-only-pw postgres:16")
    lab.sh(state, "docker run -d --name billing northwind/billing:2.0")
    lab.sh(state, "docker run -d --name gateway nginx:1.25")
    lab.finish_setup(state)


@check("resc-docker-network")
def _network_check(state: dict):
    lab, rtm, _ = _docker()
    web, api, db = (_up(state, n) for n in ("gateway", "billing", "ledger-db"))
    if not (web and api and db):
        return False, "gateway, billing and ledger-db must all be running."
    if db["cfg"].get("ports"):
        return False, "`ledger-db` must not be published on a host port."
    res, status, _ = rtm.probe(state, web, "billing", 7000, "/health")
    if res != "ok" or status != 200:
        return False, "`gateway` must reach http://billing:7000/health by name."
    if rtm.probe(state, api, "ledger-db", 5432)[0] != "ok":
        return False, "`billing` cannot reach ledger-db:5432."
    return _need((lambda: not rtm.shared_net(web, db), "`gateway` and `ledger-db` still share a network."))


LEDGER_SEED = "ledger: 981 entries"


@world("resc-docker-volume")
def _volume_world(state: dict) -> None:
    lab, rtm, _ = _docker()
    lab.add_file(state, "Dockerfile", """
FROM python:3.12-slim
RUN adduser --uid 10002 --disabled-password ledger
WORKDIR /srv
COPY ledger.py ./
USER ledger
EXPOSE 6200
CMD ["python", "ledger.py"]
""")
    lab.add_file(state, "ledger.py", "# ledger service (modelled application)\n")
    lab.app_model(state, "ledger.py", name="ledger", listen=[6200], writes=["/data/ledger"], write_file="ledger.db",
                  append_on_boot=True, health_path="/", mem_mb=60)
    lab.build_image(state, "northwind/ledger:3.0")
    lab.sh(state, "docker volume create ledger-store")
    volume = rtm.find_volume(state, "ledger-store")
    volume["populated"] = True
    volume["fs"]["/ledger.db"] = {"dir": False, "mode": "0644", "uid": 0, "gid": 0, "content": LEDGER_SEED, "size": len(LEDGER_SEED)}
    lab.sh(state, "docker run -d --name ledger -p 6200:6200 -v ledger-store:/data/ledger northwind/ledger:3.0")
    lab.finish_setup(state)


@check("resc-docker-volume")
def _volume_check(state: dict):
    _, rtm, _ = _docker()
    volume = rtm.find_volume(state, "ledger-store")
    if volume is None:
        return False, "The volume ledger-store is gone: the entries lived in it."
    if any(node["uid"] != 10002 for node in volume["fs"].values()):
        return False, "The files in ledger-store do not belong to uid 10002 yet."
    c = _up(state, "ledger")
    if c is None:
        return False, "`ledger` is not running."
    uid, _, err = rtm.resolve_user(state, c)
    if err or uid == 0 or not _mounted(c, "ledger-store", "/data/ledger"):
        return False, "`ledger` must run as its own user with ledger-store mounted at /data/ledger."
    content = (volume["fs"].get("/ledger.db") or {}).get("content", "")
    return _need((lambda: content.startswith(LEDGER_SEED) and "boot at" in content, "The original entries are missing or not written to again."))


@world("resc-docker-oom")
def _oom_world(state: dict) -> None:
    lab, _, _ = _docker()
    lab.app_image(state, "northwind/etl:1.8", "etl.py", 9300, mem_mb=420)
    lab.sh(state, "docker run -d --name search -m 768m redis:7-alpine")
    lab.sh(state, "docker run -d --name broker -m 512m redis:7-alpine")
    lab.sh(state, "docker run -d --name etl -m 192m --restart on-failure -p 9300:9300 northwind/etl:1.8")
    lab.finish_setup(state)


@check("resc-docker-oom")
def _oom_check(state: dict):
    _, rtm, _ = _docker()
    for name, mb in (("search", 768), ("broker", 512)):
        c = _up(state, name)
        if c is None or c["cfg"].get("memory_mb") != mb:
            return False, f"`{name}` must keep running with its {mb} MB limit."
    c = _up(state, "etl")
    if c is None or c["rtst"].get("oom"):
        return False, "`etl` is not staying up."
    limit = c["cfg"].get("memory_mb") or 0
    if not 500 <= limit <= 768:
        return False, "Give `etl` a limit between 500 and 768 MB: room for its working set, inside the 2 GB budget."
    return _need((lambda: rtm.rt(state)["clock"] - c["rtst"].get("started_at", 0) >= 10, "It started a moment ago: wait and look again."))


@world("resc-docker-containerd")
def _containerd_world(state: dict) -> None:
    lab, rtm, dmn = _docker()
    lab.app_image(state, "northwind/quotes:1.4", "quotes.py", 8095)
    lab.sh(state, "docker run -d --name portal --restart always -p 8090:80 nginx:1.25")
    lab.sh(state, "docker run -d --name quotes --restart unless-stopped -p 8095:8095 northwind/quotes:1.4")
    lab.finish_setup(state)
    # hardening left containerd masked; the quotes container has not started since
    quotes = lab.ctr(state, "quotes")
    rtm.stop_view(state, quotes, 1)
    quotes["rtst"]["error"] = dmn.containerd_error()
    quotes["cfg"]["_stopped_by_user"] = False
    dmn.unit(state, "containerd").update(active="inactive", enabled=False, masked=True, since=rtm.rt(state).get("clock", 0))
    dmn._jline(state, "containerd.service: Deactivated successfully.", "containerd")  # noqa: SLF001
    rtm.rt(state)["evidence"], rtm.rt(state)["history"] = [], []


@check("resc-docker-containerd")
def _containerd_check(state: dict):
    _, _, dmn = _docker()
    unit = dmn.unit(state, "containerd")
    return _need((lambda: unit["active"] == "active", "containerd is not active."),
                 (lambda: bool(unit.get("enabled")), "containerd is not enabled, so it stays down after the next reboot."),
                 (lambda: _up(state, "quotes") is not None and _answers(state, 8095, "/health"), "`quotes` is not answering on 8095."),
                 (lambda: _up(state, "portal") is not None, "`portal` must keep running."))


@world("resc-docker-logs")
def _logs_world(state: dict) -> None:
    lab, rtm, _ = _docker()
    lab.app_image(state, "northwind/relay:4.2", "relay.py", 9443)
    lab.sh(state, "docker volume create relay-spool")
    lab.sh(state, "docker run -d --name relay --restart always -p 9443:9443 -e TARGET=collector.internal:9443 "
                  "-v relay-spool:/var/spool/relay northwind/relay:4.2")
    lab.sh(state, "docker run -d --name statsd --restart unless-stopped northwind/relay:4.2 sleep 100000")
    lab.finish_setup(state)
    lab.ctr(state, "relay")["rtst"]["log_bytes"] = int(38.5 * 1024 ** 3)
    rtm.rt(state)["history"], rtm.rt(state)["evidence"] = [], []


@check("resc-docker-logs")
def _logs_check(state: dict):
    lab, rtm, dmn = _docker()
    c = _up(state, "relay")
    if c is None:
        return False, "`relay` is not running."
    driver, opts = c["cfg"].get("log_driver", "json-file"), c["cfg"].get("log_opts") or {}
    if driver != "local":
        size = rtm.parse_size_mb(opts.get("max-size") or "") or 0
        if driver != "json-file" or not 0 < size <= 100 or int(opts.get("max-file", 1)) < 2:
            return False, "`relay` still has no bounded, rotated log."
    return _need((lambda: rtm.effective_env(c).get("TARGET") == "collector.internal:9443", "The TARGET setting was lost."),
                 (lambda: _mounted(c, "relay-spool", "/var/spool/relay"), "The relay-spool volume is not mounted."),
                 (lambda: c["cfg"].get("restart") == "always" and _publishes(c, 9443), "Keep the port and the restart policy."),
                 (lambda: dmn.host_usage_gb(state)["pct"] < 75, "The host disk is still nearly full."),
                 (lambda: _answers(state, 9443), "http://localhost:9443 does not answer."),
                 (lambda: _up(state, "statsd") is not None, "`statsd` must keep running."))


SETTLEMENTS = "settlement 1\nsettlement 2\nsettlement 3"


@world("resc-docker-rollback")
def _rollback_world(state: dict) -> None:
    lab, rtm, _ = _docker()
    lab.app_image(state, "northwind/billing:7.3", "billing.py", 8120, connects=[{"host": "billing-db", "port": 5432}])
    lab.app_image(state, "northwind/billing:7.4", "billing.py", 8120, needs_env=["PAYMENT_KEY_ID"],
                  env_msg="FATAL: PAYMENT_KEY_ID is required by release 7.4")
    lab.sh(state, "docker network create payments-net")
    lab.sh(state, "docker volume create billing-data")
    lab.sh(state, "docker run -d --name billing-db --network payments-net --restart unless-stopped -e POSTGRES_PASSWORD=lesson-only-pw postgres:16")
    lab.sh(state, "docker run -d --name billing --network payments-net -p 8120:8120 -e DB_HOST=billing-db -e CURRENCY=EUR "
                  "-v billing-data:/var/lib/billing --restart always --memory 384m -l team=billing northwind/billing:7.4")
    volume = rtm.find_volume(state, "billing-data")
    volume["fs"]["/settlements.log"] = {"dir": False, "mode": "0644", "uid": 0, "gid": 0, "content": SETTLEMENTS, "size": len(SETTLEMENTS)}
    lab.finish_setup(state)


@check("resc-docker-rollback")
def _rollback_check(state: dict):
    _, rtm, _ = _docker()
    c = _up(state, "billing")
    if c is None or c["image"] != "northwind/billing:7.3":
        return False, "`billing` must run northwind/billing:7.3."
    cfg, env = c["cfg"], rtm.effective_env(c)
    volume = rtm.find_volume(state, "billing-data")
    return _need((lambda: env.get("DB_HOST") == "billing-db" and env.get("CURRENCY") == "EUR", "An environment variable is missing."),
                 (lambda: "payments-net" in rtm.nets_of(c), "`billing` is not on payments-net."),
                 (lambda: _mounted(c, "billing-data", "/var/lib/billing"), "The billing-data volume is not mounted."),
                 (lambda: _publishes(c, 8120), "Publish port 8120 as before."),
                 (lambda: cfg.get("restart") == "always" and cfg.get("memory_mb") == 384 and cfg.get("labels", {}).get("team") == "billing",
                  "The restart policy, memory limit and label of the old container must be repeated."),
                 (lambda: (volume or {}).get("fs", {}).get("/settlements.log", {}).get("content") == SETTLEMENTS, "The data was changed."),
                 (lambda: _answers(state, 8120, "/health"), "http://localhost:8120/health does not answer."),
                 (lambda: _up(state, "billing-db") is not None, "`billing-db` must keep running."))


@world("resc-docker-restart")
def _restart_world(state: dict) -> None:
    lab, rtm, _ = _docker()
    lab.app_image(state, "northwind/mq:1.0", "mq.py", 6001)
    lab.app_image(state, "northwind/sync:1.0", "sync.py", 9400, needs_env=["SYNC_WINDOW"], env_values={"SYNC_WINDOW": ["hourly", "daily"]})
    lab.sh(state, "docker run -d --name store --restart unless-stopped -e POSTGRES_PASSWORD=lesson-only-pw postgres:16")
    lab.sh(state, "docker run -d --name mq -p 6001:6001 northwind/mq:1.0")
    lab.sh(state, "docker run -d --name sync --restart always -e SYNC_WINDOW=weekly northwind/sync:1.0")
    lab.finish_setup(state)
    rtm.advance(state, 30)


@check("resc-docker-restart")
def _restart_check(state: dict):
    lab, rtm, dmn = _docker()
    mq, sync = lab.ctr(state, "mq"), lab.ctr(state, "sync")
    if mq is None or mq["cfg"].get("restart") not in ("unless-stopped", "always"):
        return False, "`mq` has no policy that brings it back after a daemon restart."
    if sync is None or rtm.effective_env(sync).get("SYNC_WINDOW") not in ("hourly", "daily"):
        return False, "`sync` needs a SYNC_WINDOW it accepts."
    if sync["cfg"].get("restart") != "on-failure" or not 1 <= sync["cfg"].get("restart_max", 0) <= 3:
        return False, "`sync` should be retried at most three times after a failure."
    return _need((lambda: bool(dmn.ensure(state).get("restart_count")), "Prove it: restart the Docker daemon."),
                 (lambda: bool(mq["rtst"].get("revived")) and _up(state, "mq") is not None, "`mq` did not come back by itself."),
                 (lambda: all(_up(state, n) for n in ("store", "sync")), "`store` and `sync` must be running."))


# =========================================================================== Kubernetes
REG = "registry.fixitlab.local"


def _kube():
    from apps.vmware_sim import k8s_labs, k8s_model, k8s_world

    return k8s_labs, k8s_model, k8s_world


def _image(state: dict, repo: str, tags: tuple, port: int, **spec) -> None:
    _, _, W = _kube()
    name = repo.rsplit("/", 1)[-1]
    spec.setdefault("endpoints", {"/": 200, "/healthz": 200})
    W.add_image(state, f"{REG}/{repo}:{tags[0]}",
                W.imgdef(port, entrypoint=[f"/app/{name}"], binaries=list(W.PUBLIC_BINARIES) + [f"/app/{name}", "curl"], **spec),
                tags=tags, private=False)


def _deployment(ns: str, name: str, image: str, port: int, replicas: int = 1, container: str = "", pod_extra: str = "",
                labels: str = "") -> str:
    return f"""---
apiVersion: apps/v1
kind: Deployment
metadata: {{name: {name}, namespace: {ns}, labels: {{app: {name}}}}}
spec:
  replicas: {replicas}
  selector: {{matchLabels: {{app: {name}}}}}
  template:
    metadata: {{labels: {{app: {name}{labels}}}}}
    spec:
      containers:
      - name: {name}
        image: {image}
        ports: [{{name: web, containerPort: {port}}}]
{container}{pod_extra}"""


def _service(ns: str, name: str, port: int, target, selector: str = "") -> str:
    return f"""---
apiVersion: v1
kind: Service
metadata: {{name: {name}, namespace: {ns}}}
spec:
  selector: {{app: {selector or name}}}
  ports: [{{name: web, port: {port}, targetPort: {target}}}]
"""


@world("resc-kube-config")
def _config_world(state: dict) -> None:
    lab, _, W = _kube()
    lab.shop_world(state, "billing")
    _image(state, "billing/invoicer", ("3.1",), 8400, env_required=["SMTP_HOST", "SMTP_TOKEN"], env_service={"SMTP_HOST": 2525},
           mem_mb=80, log_start="invoicer listening on :8400")
    _image(state, "billing/mailrelay", ("1.0",), 2525, mem_mb=30, log_start="mailrelay ready")
    env = """        env:
        - name: SMTP_HOST
          valueFrom: {configMapKeyRef: {name: invoicer-settings, key: SMTP_HOST}}
        - name: SMTP_TOKEN
          valueFrom: {secretKeyRef: {name: invoicer-smtp, key: token}}
"""
    W.apply_yaml(state, """
apiVersion: v1
kind: ConfigMap
metadata: {name: invoicer-settings, namespace: billing}
data: {SMTP_HOST: smtp.billing.internal, CURRENCY: EUR}
""" + _deployment("billing", "mailrelay", f"{REG}/billing/mailrelay:1.0", 2525) + _service("billing", "mailrelay", 2525, 2525)
                 + _deployment("billing", "invoicer", f"{REG}/billing/invoicer:3.1", 8400, 2, container=env))


@check("resc-kube-config")
def _config_check(state: dict):
    lab, M, _ = _kube()
    secret = lab.obj(state, "Secret", "billing", "invoicer-smtp")
    if secret is None or not M.unb64((secret.get("data") or {}).get("token", "")):
        return False, "The Secret invoicer-smtp with the key token does not exist in billing."
    env = {e["name"]: e for e in lab.container(state, "billing", "invoicer").get("env") or []}
    if "secretKeyRef" not in (env.get("SMTP_TOKEN", {}).get("valueFrom") or {}):
        return False, "SMTP_TOKEN must keep coming from the Secret."
    host = (lab.obj(state, "ConfigMap", "billing", "invoicer-settings") or {}).get("data", {}).get("SMTP_HOST", "")
    if "mailrelay" not in host:
        return False, "SMTP_HOST in invoicer-settings does not name the mailrelay Service."
    return lab.dep_healthy(state, "billing", "invoicer", 2)


@world("resc-kube-service")
def _service_world(state: dict) -> None:
    lab, _, W = _kube()
    lab.shop_world(state, "shipping")
    _image(state, "shipping/tracking", ("2.6",), 9200, endpoints={"/": 200, "/healthz": 200, "/parcels": 200},
           bodies={"/parcels": '[{"parcel":"NW-1001"}]'}, mem_mb=40, log_start="tracking listening on :9200")
    W.apply_yaml(state, _deployment("shipping", "tracking", f"{REG}/shipping/tracking:2.6", 9200, 2, labels=", tier: api")
                 + _service("shipping", "tracking", 8080, 80, selector="tracker"))


@check("resc-kube-service")
def _service_check(state: dict):
    lab, _, _ = _kube()
    svc = lab.obj(state, "Service", "shipping", "tracking")
    if svc is None or svc["spec"]["ports"][0].get("port") != 8080:
        return False, "The tracking Service must exist and keep port 8080."
    labels = lab.obj(state, "Deployment", "shipping", "tracking")["spec"]["template"]["metadata"]["labels"]
    if labels != {"app": "tracking", "tier": "api"}:
        return False, "Fix the Service, not the pod labels."
    done, why = lab.dep_healthy(state, "shipping", "tracking", 2)
    if not done:
        return done, why
    return lab.reach(state, "shipping", "http://tracking.shipping:8080/parcels", 200, "NW-1001")


MEDIA_QUOTA = {"requests.memory": "2Gi", "limits.memory": "3Gi", "pods": "12"}


@world("resc-kube-memory")
def _memory_world(state: dict) -> None:
    lab, M, W = _kube()
    lab.shop_world(state, "media")
    _image(state, "media/transcoder", ("1.3",), 8600, endpoints={"/": 200, "/healthz": 200, "/render": 200},
           bodies={"/render": "rendered"}, mem_mb=420, log_start="transcoder ready")
    W.apply_yaml(state, """
apiVersion: v1
kind: ResourceQuota
metadata: {name: media-budget, namespace: media}
spec:
  hard: {requests.memory: 2Gi, limits.memory: 3Gi, pods: "12"}
""" + _deployment("media", "transcoder", f"{REG}/media/transcoder:1.3", 8600, 3,
                  container="        resources: {requests: {cpu: 100m, memory: 160Mi}, limits: {memory: 192Mi}}\n")
                 + _service("media", "transcoder", 80, 8600))
    toolbox = M.get(state, "Deployment", "media", "toolbox")
    toolbox["spec"]["template"]["spec"]["containers"][0]["resources"]["limits"] = {"memory": "64Mi"}


@check("resc-kube-memory")
def _memory_check(state: dict):
    lab, M, _ = _kube()
    quota = lab.obj(state, "ResourceQuota", "media", "media-budget")
    if quota is None or quota["spec"]["hard"] != MEDIA_QUOTA:
        return False, "Leave the ResourceQuota as it is."
    res = lab.container(state, "media", "transcoder").get("resources") or {}
    limit = M.parse_mem((res.get("limits") or {}).get("memory"))
    if limit < 420 * 1024 * 1024 or M.parse_mem((res.get("requests") or {}).get("memory")) < 64 * 1024 * 1024:
        return False, "Set a memory request and a limit above the 420Mi the service needs."
    done, why = lab.dep_healthy(state, "media", "transcoder", 3)
    if not done:
        return done, why
    return lab.reach(state, "media", "http://transcoder.media/render", 200, "rendered")


def _search(tag: str) -> str:
    probes = """        readinessProbe: {httpGet: {path: /ready, port: web}, periodSeconds: 5}
        livenessProbe: {httpGet: {path: /healthz, port: web}, initialDelaySeconds: 10}
"""
    return f"""---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: search-api
  namespace: search
  labels: {{app: search-api}}
  annotations: {{kubernetes.io/change-cause: "release search-api {tag}"}}
spec:
  replicas: 3
  strategy:
    type: RollingUpdate
    rollingUpdate: {{maxSurge: 1, maxUnavailable: 0}}
  selector: {{matchLabels: {{app: search-api}}}}
  template:
    metadata: {{labels: {{app: search-api}}}}
    spec:
      containers:
      - name: search-api
        image: {REG}/search/search-api:{tag}
        ports: [{{name: web, containerPort: 8700}}]
{probes}"""


@world("resc-kube-rollout")
def _rollout_world(state: dict) -> None:
    from apps.vmware_sim import k8s_ctl

    lab, _, W = _kube()
    lab.shop_world(state, "search")
    _image(state, "search/search-api", ("1.4.0", "2.0.0", "2.1.0"), 8700, endpoints={"/": 200, "/healthz": 200, "/ready": 200, "/q": 200},
           bodies={"/q": "results from 1.4.0"}, mem_mb=60, log_start="search-api listening on :8700")
    for tag in ("2.0.0", "2.1.0"):
        state["registry"][REG]["repos"]["search/search-api"]["tags"][tag] = {
            "endpoints": {"/": 200, "/status/live": 200, "/status/ready": 200, "/q": 200},
            "bodies": {"/q": f"results from {tag}"},
            "log_start": f"search-api {tag} listening on :8700 (health endpoints moved to /status/live and /status/ready)"}
    W.apply_yaml(state, _search("1.4.0") + _service("search", "search-api", 80, "web"))
    k8s_ctl.reconcile(state)
    for tag in ("2.0.0", "2.1.0"):
        W.apply_yaml(state, _search(tag))
        k8s_ctl.reconcile(state)


@check("resc-kube-rollout")
def _rollout_check(state: dict):
    lab, _, _ = _kube()
    if lab.container(state, "search", "search-api")["image"] != f"{REG}/search/search-api:1.4.0":
        return False, "The template is not back on the last release that worked (1.4.0)."
    done, why = lab.dep_healthy(state, "search", "search-api", 3)
    if not done:
        return done, why
    return lab.reach(state, "search", "http://search-api.search/q", 200, "results from 1.4.0")


@world("resc-kube-storage")
def _storage_world(state: dict) -> None:
    lab, _, W = _kube()
    lab.shop_world(state, "wiki")
    _image(state, "wiki/wiki", ("5.2",), 8800, endpoints={"/": 200, "/healthz": 200, "/pages": 200},
           bodies={"/pages": "pages: 42"}, mem_mb=60, log_start="wiki ready")
    W.apply_yaml(state, """
apiVersion: v1
kind: PersistentVolume
metadata: {name: wiki-2025-backup}
spec:
  capacity: {storage: 30Gi}
  accessModes: [ReadWriteOnce]
  persistentVolumeReclaimPolicy: Retain
  storageClassName: fast-ssd
  claimRef: {kind: PersistentVolumeClaim, namespace: wiki, name: wiki-old, uid: 0000-old}
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata: {name: wiki-pages, namespace: wiki}
spec:
  accessModes: [ReadWriteMany]
  storageClassName: nfs-shared
  resources: {requests: {storage: 5Gi}}
""" + _deployment("wiki", "wiki", f"{REG}/wiki/wiki:5.2", 8800, 2,
                  container="        volumeMounts: [{name: pages, mountPath: /srv/pages}]\n",
                  pod_extra="      volumes: [{name: pages, persistentVolumeClaim: {claimName: wiki-pages}}]\n")
                 + _service("wiki", "wiki", 80, 8800))
    lab.obj(state, "PersistentVolume", "", "wiki-2025-backup")["status"] = {"phase": "Released"}


@check("resc-kube-storage")
def _storage_check(state: dict):
    lab, M, _ = _kube()
    old = lab.obj(state, "PersistentVolume", "", "wiki-2025-backup")
    if old is None or (old.get("status") or {}).get("phase") != "Released":
        return False, "Leave the retained volume wiki-2025-backup alone."
    claim = lab.obj(state, "PersistentVolumeClaim", "wiki", "wiki-pages")
    if claim is None or (claim.get("status") or {}).get("phase") != "Bound":
        return False, "The claim wiki-pages is not Bound."
    if "ReadWriteMany" not in claim["spec"].get("accessModes", []) or M.parse_mem(claim["spec"]["resources"]["requests"].get("storage")) < 5 * 1024 ** 3:
        return False, "Both replicas share the pages: keep ReadWriteMany and at least 5Gi."
    volumes = lab.tpl_spec(state, "wiki", "wiki").get("volumes") or []
    if not any((v.get("persistentVolumeClaim") or {}).get("claimName") == "wiki-pages" for v in volumes):
        return False, "The wiki must keep its pages on the claim."
    done, why = lab.dep_healthy(state, "wiki", "wiki", 2)
    if not done:
        return done, why
    return lab.reach(state, "wiki", "http://wiki.wiki/pages", 200, "pages: 42")


@world("resc-kube-hpa")
def _hpa_world(state: dict) -> None:
    lab, _, W = _kube()
    lab.shop_world(state, "events")
    W.add_metrics_server(state)
    _image(state, "events/ticketing", ("4.0",), 8300, endpoints={"/": 200, "/healthz": 200}, bodies={"/": "ticketing open"},
           mem_mb=60, log_start="ticketing ready")
    W.apply_yaml(state, _deployment("events", "ticketing", f"{REG}/events/ticketing:4.0", 8300, 2,
                                    container="        resources: {limits: {memory: 128Mi}}\n")
                 + """---
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata: {name: ticketing, namespace: events}
spec:
  scaleTargetRef: {apiVersion: apps/v1, kind: Deployment, name: ticketing}
  minReplicas: 2
  maxReplicas: 4
  metrics:
  - type: Resource
    resource: {name: cpu, target: {type: Utilization, averageUtilization: 60}}
""" + _service("events", "ticketing", 80, 8300))
    W.set_load(state, "events", "Deployment", "ticketing", 1400)


@check("resc-kube-hpa")
def _hpa_check(state: dict):
    lab, M, _ = _kube()
    hpa = lab.obj(state, "HorizontalPodAutoscaler", "events", "ticketing")
    if hpa is None:
        return False, "Repair the autoscaler; do not delete it."
    target = hpa["spec"]["metrics"][0]["resource"]["target"].get("averageUtilization")
    if target != 60 or int(hpa["spec"].get("minReplicas", 1)) < 2:
        return False, "Keep the 60 percent target and at least 2 replicas."
    cpu = M.parse_cpu(((lab.container(state, "events", "ticketing").get("resources") or {}).get("requests") or {}).get("cpu"))
    if not 100 <= cpu <= 1000:
        return False, "The pods need a sensible CPU request."
    status = hpa.get("status") or {}
    conditions = {c["type"]: c for c in status.get("conditions") or []}
    if conditions.get("ScalingActive", {}).get("status") != "True" or conditions.get("ScalingLimited", {}).get("status") != "False":
        return False, "The autoscaler cannot scale freely yet (kubectl describe hpa ticketing -n events)."
    done, why = lab.dep_healthy(state, "events", "ticketing", int(status.get("desiredReplicas", 0)))
    if not done:
        return done, why
    return lab.reach(state, "events", "http://ticketing.events/", 200, "ticketing open")


@world("resc-kube-node")
def _node_world(state: dict) -> None:
    from apps.vmware_sim import k8s_ctl

    lab, M, W = _kube()
    lab.shop_world(state, "payments")
    _image(state, "payments/gateway", ("2.0",), 8443, bodies={"/": "gateway up"}, mem_mb=50, log_start="gateway ready")
    W.apply_yaml(state, _deployment("payments", "gateway", f"{REG}/payments/gateway:2.0", 8443, 3,
                                    container="        resources: {requests: {cpu: 200m, memory: 128Mi}}\n")
                 + _service("payments", "gateway", 80, 8443) + f"""---
apiVersion: apps/v1
kind: DaemonSet
metadata: {{name: log-agent, namespace: kube-system, labels: {{app: log-agent}}}}
spec:
  selector: {{matchLabels: {{app: log-agent}}}}
  template:
    metadata: {{labels: {{app: log-agent}}}}
    spec:
      tolerations: [{{operator: Exists}}]
      containers:
      - {{name: agent, image: "{REG}/payments/gateway:2.0"}}
""")
    k8s_ctl.reconcile(state)
    sock = "/run/containerd/containerd.sock"
    M.get(state, "Node", "", "worker-1")["_host"] = {
        "units": {"containerd": {"active": False, "state": "failed (Result: exit-code)",
                                 "process": "ExecStart=/usr/bin/containerd (code=exited, status=1/FAILURE)"},
                  "kubelet": {"active": False, "state": "failed (Result: exit-code)",
                              "process": "ExecStart=/usr/bin/kubelet (code=exited, status=1/FAILURE)"}},
        "blockers": {"kubelet": {"needs": "containerd"}},
        "journal": {"containerd": {"inactive": ["containerd[701]: level=error msg=\"failed to create state directory\" error=\"read-only file system\"",
                                                "systemd[1]: containerd.service: Failed with result 'exit-code'."],
                                   "active": ["systemd[1]: Started containerd container runtime."]},
                    "kubelet": {"inactive": [f"kubelet[1033]: \"command failed\" err=\"failed to run Kubelet: dial unix {sock}: connect: no such file or directory\"",
                                             "systemd[1]: kubelet.service: Failed with result 'exit-code'."],
                                "active": ["systemd[1]: Started kubelet: The Kubernetes Node Agent."]}},
    }
    k8s_ctl.reconcile(state)


@check("resc-kube-node")
def _node_check(state: dict):
    from apps.vmware_sim import k8s_api, k8s_ctl

    lab, M, _ = _kube()
    node = lab.obj(state, "Node", "", "worker-1")
    if node is None or not k8s_api.node_ready(node) or node["spec"].get("unschedulable"):
        return False, "worker-1 is not Ready and schedulable."
    if any(k8s_ctl.is_terminating(p) for p in M.objs(state, "Pod").values()):
        return False, "Pods are still stuck Terminating."
    done, why = lab.dep_healthy(state, "payments", "gateway", 3)
    if not done:
        return done, why
    return lab.reach(state, "payments", "http://gateway.payments/", 200, "gateway up")


@world("resc-kube-drain")
def _drain_world(state: dict) -> None:
    from apps.vmware_sim import k8s_ctl

    lab, M, W = _kube()
    lab.shop_world(state, "store")
    W.ensure_namespace(state, "monitoring")
    _image(state, "store/app", ("1.0",), 8900, bodies={"/": "ok"}, mem_mb=40)
    for name in ("worker-1", "worker-2"):
        M.get(state, "Node", "", name)["spec"]["unschedulable"] = True
    k8s_ctl.reconcile(state)
    image = f"{REG}/store/app:1.0"
    size = "        resources: {requests: {cpu: 200m, memory: 128Mi}}\n"
    W.apply_yaml(state, _deployment("store", "frontend", image, 8900, 2, container=size)
                 + _deployment("store", "sessions", image, 8900, 3, container=size)
                 + _deployment("store", "reports", image, 8900, 2,
                               container=size + "        volumeMounts: [{name: scratch, mountPath: /scratch}]\n",
                               pod_extra="      volumes: [{name: scratch, emptyDir: {}}]\n")
                 + _service("store", "frontend", 80, 8900) + _service("store", "sessions", 80, 8900) + f"""---
apiVersion: policy/v1
kind: PodDisruptionBudget
metadata: {{name: sessions-pdb, namespace: store}}
spec:
  minAvailable: 3
  selector: {{matchLabels: {{app: sessions}}}}
---
apiVersion: apps/v1
kind: DaemonSet
metadata: {{name: log-agent, namespace: monitoring, labels: {{app: log-agent}}}}
spec:
  selector: {{matchLabels: {{app: log-agent}}}}
  template:
    metadata: {{labels: {{app: log-agent}}}}
    spec:
      tolerations: [{{operator: Exists}}]
      containers:
      - {{name: agent, image: "{image}"}}
""")
    k8s_ctl.reconcile(state)
    for name in ("worker-1", "worker-2"):
        M.get(state, "Node", "", name)["spec"].pop("unschedulable", None)


@check("resc-kube-drain")
def _drain_check(state: dict):
    from apps.vmware_sim import k8s_ctl

    lab, M, _ = _kube()
    budget = lab.obj(state, "PodDisruptionBudget", "store", "sessions-pdb")
    if budget is None or budget["spec"].get("minAvailable") != 3:
        return False, "Leave the PodDisruptionBudget as it was."
    node = lab.obj(state, "Node", "", "worker-3")
    if node is None or node["spec"].get("unschedulable"):
        return False, "worker-3 must be back in service (uncordoned) after the maintenance."
    if not lab.audit_has(state, ("patch",), "Node", "worker-3"):
        return False, "worker-3 was never drained."
    if any(p["spec"].get("nodeName") == "worker-3" and (k8s_ctl.owner_ref(p) or {}).get("kind") != "DaemonSet"
           and M.ns_of(p) == "store" for p in M.objs(state, "Pod").values()):
        return False, "worker-3 has not been emptied of the store's pods."
    if state.get("lowwater", {}).get("store/sessions", 3) < 3:
        return False, "sessions dropped below its budget during the work."
    for name in ("frontend", "sessions", "reports"):
        done, why = lab.dep_healthy(state, "store", name)
        if not done:
            return done, why
    return OK


SNAPSHOT = "/var/backups/etcd/before-sandbox.db"


@world("resc-kube-etcd")
def _etcd_world(state: dict) -> None:
    from apps.vmware_sim import k8s_ctl

    _, _, W = _kube()
    state["kubeadm"] = True
    for ns in ("billing", "sandbox"):
        W.ensure_namespace(state, ns)
    nginx = "docker.io/library/nginx:1.25"
    W.apply_yaml(state, _deployment("billing", "ledger", nginx, 80, 2) + _deployment("sandbox", "prototype", nginx, 80, 1)
                 + "---\napiVersion: v1\nkind: ConfigMap\nmetadata: {name: prototype-notes, namespace: sandbox}\ndata: {owner: research}\n")
    k8s_ctl.reconcile(state)


@check("resc-kube-etcd")
def _etcd_check(state: dict):
    from apps.vmware_sim import k8s_kubeadm

    lab, M, _ = _kube()
    snaps = (k8s_kubeadm.control_plane(state) or {}).get("_host", {}).get("snapshots") or {}
    snap = snaps.get(SNAPSHOT)
    if not snap or M.key("Namespace", "", "sandbox") not in snap["objs"].get("Namespace", {}):
        return False, f"There is no snapshot at {SNAPSHOT} that still holds the sandbox namespace."
    if not lab.audit_has(state, ("etcd-status",)):
        return False, "Check the snapshot with etcdutl snapshot status."
    if lab.obj(state, "Namespace", "", "sandbox") is not None:
        return False, "The sandbox namespace still exists."
    return lab.dep_healthy(state, "billing", "ledger", 2)


@world("resc-kube-helm")
def _helm_world(state: dict) -> None:
    from apps.vmware_sim import k8s_ctl, k8s_helm, k8s_kubectl

    lab, _, W = _kube()
    lab.shop_world(state, "retail")
    W.add_image(state, f"{REG}/retail/storefront:4.9.0",
                W.imgdef(80, entrypoint=["/docker-entrypoint.sh", "nginx"],
                         binaries=list(W.PUBLIC_BINARIES) + ["/docker-entrypoint.sh", "nginx", "curl"],
                         endpoints={"/": 200}, bodies={"/": "storefront open"}, mem_mb=40, log_start="storefront ready"),
                tags=("4.9.0", "5.0.0"), private=False)
    state["helm"] = {"repos": {"fixitlab": k8s_helm.REPO_URL}}
    for line in (f"helm install storefront fixitlab/webapp -n retail --set replicaCount=2 --set image.repository={REG}/retail/storefront "
                 "--set image.tag=4.9.0",
                 "helm upgrade storefront fixitlab/webapp -n retail --reuse-values --set image.tag=5.0.0",
                 "helm upgrade storefront fixitlab/webapp -n retail --reuse-values --set image.tag=5.1.0-beta2 --set replicaCount=3"):
        text, code = k8s_kubectl.run_line(state, line)
        if code:
            raise RuntimeError(f"lesson setup command failed: {line}: {text}")
        k8s_ctl.reconcile(state)


@check("resc-kube-helm")
def _helm_check(state: dict):
    from apps.vmware_sim import k8s_helm

    lab, _, _ = _kube()
    revisions = k8s_helm.revisions(state, "storefront", "retail")
    if len(revisions) < 4 or revisions[0]["version"] != 1:
        return False, "Keep the release and its history: recover it with a rollback."
    release = revisions[-1]
    values = k8s_helm.merge(k8s_helm.CHARTS["fixitlab/webapp"]["values"], release["config"])
    if release["status"] != "deployed" or str(values["image"]["tag"]) != "5.0.0" or int(values["replicaCount"]) != 2:
        return False, "The release is not back on the revision that ran 5.0.0 with 2 replicas."
    if lab.container(state, "retail", "storefront")["image"] != f"{REG}/retail/storefront:5.0.0":
        return False, "The live Deployment does not match the release: repair it through Helm."
    done, why = lab.dep_healthy(state, "retail", "storefront", 2)
    if not done:
        return done, why
    return lab.reach(state, "retail", "http://storefront.retail/", 200, "storefront open")


# =========================================================================== Linux and RHEL
def _linux():
    from apps.labs.provisioner.simulation import linux_labs, lw_sys
    from apps.labs.provisioner.simulation.lw_core import lx

    return linux_labs, lw_sys, lx


def _live(env) -> None:
    """From here on journal entries are the learner's own actions, as on a lab machine."""
    _, _, lx = _linux()
    lx(env.state)["live"] = True


def _active(state, name: str) -> bool:
    svc = state.services.get(name)
    return bool(svc and svc.active == "active")


@world("resc-linux-inodes")
def _inodes_world(env) -> None:
    lab, _, lx = _linux()
    state = env.state
    lab.set_fs(state, "/var", "/dev/mapper/rhel-var", 20 * 1024 * 1024, 1_400_000, inodes=600_000, base_inodes=12_000)
    lab.add_user(state, "mailgate", system=True)
    for folder in ("bounces", "outbound"):
        lab.mkdir(state, f"/var/spool/mailgate/{folder}", "755", "mailgate", "mailgate")
    for i in range(25):
        lab.mkfile(state, f"/var/spool/mailgate/outbound/msg-{i:03d}.eml", "Subject: queued\n", "640", "mailgate", "mailgate", age=0.1)
    lx(state)["bulk"]["/var/spool/mailgate/bounces"] = [
        {"count": 437_000, "bytes": 96, "age_days": 60, "prefix": "bnc_a"},
        {"count": 148_000, "bytes": 96, "age_days": 3, "prefix": "bnc_b"}]
    lab.mkdir(state, "/etc/cron.d", "755", "root")
    _live(env)


@check("resc-linux-inodes")
def _inodes_check(state):
    from apps.labs.provisioner.simulation import lw_fs, lw_sec

    _, _, lx = _linux()
    spool = "/var/spool/mailgate/bounces"
    if sum(g["count"] for g in lx(state)["bulk"].get(spool, []) if g["age_days"] <= 7) < 148_000:
        return False, "Recent bounce reports that are still needed were deleted."
    if sum(1 for path in state.vfs if path.startswith("/var/spool/mailgate/outbound/msg-")) < 25:
        return False, "Messages waiting to be sent were deleted."
    usage = lw_fs.fs_usage(state, "/var")
    if usage[4] * 100 / usage[3] >= 90:
        return False, "/var is still nearly out of inodes."
    for job in lw_sec.cron_entries(state):
        age = re.search(r"-mtime\s+\+(\d+)", job["cmd"])
        fields = job["sched"].split()
        daily = job["sched"] in ("@daily", "@midnight", "@hourly") or (len(fields) == 5 and fields[2:] == ["*", "*", "*"])
        if (spool in job["cmd"] and "-type f" in job["cmd"] and "-delete" in job["cmd"] and age and 7 <= int(age.group(1)) < 60
                and daily and lw_sec.cron_job_runs(state, job)[0]):
            return OK
    return False, "No daily job that would run purges old bounce files by age."


@world("resc-linux-unit")
def _unit_world(env) -> None:
    lab, _, _ = _linux()
    state = env.state
    lab.mkdir(state, "/opt/thumbgen/bin", "755", "root")
    lab.mkfile(state, "/usr/bin/memcached", "ELF memcached 1.6\n", "755", "root")
    lab.mkfile(state, "/opt/thumbgen/bin/thumbgen", "#!/bin/bash\nexec sleep infinity\n", "755", "root")
    lab.add_unit(state, "memcached-thumbs", "[Unit]\nDescription=Thumbnail cache\n\n[Service]\nType=simple\nExecStart=/usr/bin/memcached -p 11311\n\n"
                                            "[Install]\nWantedBy=multi-user.target\n", masked=True)
    lab.add_unit(state, "thumbgen", "[Unit]\nDescription=Thumbnail generator\nRequires=memcached-thumbs.service\nAfter=memcached-thumbs.service\n\n"
                                    "[Service]\nType=simple\nUser=svc-thumbs\nExecStart=/opt/thumbgen/bin/thumbgen\nRestart=on-failure\n\n"
                                    "[Install]\nWantedBy=multi-user.target\n")
    lab.start_unit(state, "thumbgen")
    _live(env)


@check("resc-linux-unit")
def _unit_check(state):
    _, lw_sys, _ = _linux()
    cache, main, user = state.services.get("memcached-thumbs"), state.services.get("thumbgen"), state.users.get("svc-thumbs")
    if cache is None or cache.loaded == "masked":
        return False, "memcached-thumbs is still masked."
    if user is None or user.uid == 0 or user.uid >= 1000 or not str(user.shell).endswith("nologin"):
        return False, "svc-thumbs must exist as a system account that nobody logs in with."
    props = lw_sys.props_of(state, "thumbgen", use_loaded=False)
    if props.get("User") != "svc-thumbs" or "memcached-thumbs" not in props.get("Requires", ""):
        return False, "Keep the unit's User= and Requires= as they were."
    if not (_active(state, "thumbgen") and _active(state, "memcached-thumbs")):
        return False, "Both units must be running."
    return _need((lambda: main.enabled == "enabled", "thumbgen is not enabled at boot."))


DB_PIDS = (1310, 1322, 1335)


@world("resc-linux-cpu")
def _cpu_world(env) -> None:
    from apps.labs.provisioner.simulation.rhel_os import SimProcess

    lab, lw_sys, lx = _linux()
    state = env.state
    lab.add_user(state, "search", system=True)
    lab.add_user(state, "mysql", uid=27, system=True)
    lab.mkdir(state, "/opt/search/bin", "755", "root")
    lab.mkfile(state, "/opt/search/bin/reindex", "#!/bin/bash\nwhile :; do :; done\n", "755", "root")
    lab.mkfile(state, "/opt/search/bin/search-api", "#!/bin/bash\nexec sleep infinity\n", "755", "root")
    lx(state).setdefault("proc_profile", {}).update({"indexerd": {"cpu": 96.1, "mem": 7.3}, "search-api": {"cpu": 9.4, "mem": 1.9}})
    for name, description, start in (("indexerd", "Search index rebuilder", "/opt/search/bin/reindex --shard 3"),
                                     ("search-api", "Search API", "/opt/search/bin/search-api")):
        lab.add_unit(state, name, f"[Unit]\nDescription={description}\n\n[Service]\nType=simple\nUser=search\nExecStart={start}\nRestart=always\n\n"
                                  "[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
        lab.start_unit(state, name)
    for pid, command in zip(DB_PIDS, ("/usr/libexec/mariadbd --basedir=/usr", "mariadbd: flush thread", "mariadbd: purge thread")):
        state.processes.append(SimProcess(pid, "mysql", 0.6, 2.4, command))
        lx(state)["proc"][str(pid)] = {"ppid": 1 if pid == DB_PIDS[0] else DB_PIDS[0], "stat": "Ss", "cpu_base": 0.6}
    lab.remember(state, "api_pid", lw_sys.sd(state)["pids"]["search-api"][0])
    _live(env)


@check("resc-linux-cpu")
def _cpu_check(state):
    lab, lw_sys, _ = _linux()
    alive = {p.pid for p in state.processes}
    if any(pid not in alive for pid in DB_PIDS) or lab.recall(state, "api_pid") not in alive:
        return False, "MariaDB or search-api was killed or restarted: only the index job is the problem."
    for loaded in (False, True):
        quota = lw_sys.props_of(state, "indexerd", use_loaded=loaded).get("CPUQuota", "")
        if not re.fullmatch(r"\d+%", quota) or int(quota[:-1]) > 45:
            return False, "indexerd needs a saved CPUQuota of 45 percent or less that systemd has applied."
    return _need((lambda: _active(state, "indexerd") and lw_sys.sd(state)["pids"].get("indexerd"), "indexerd must keep running."),
                 (lambda: max(lw_sys.effective_cpu(state, p) for p in state.processes) <= 80, "A process still takes most of the CPU."))


KEY_PIPE = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIReleasePipeLessonKeyCCCCCCCCCCCCCCCCCCCCCCCC"
KEY_WORKSTATION = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIReleaseWorkstationLessonKey000000000000"
PIPE_KEY = "/root/pipeline/id_ed25519"
RELEASE_KEYS = "/home/release/.ssh/authorized_keys"
_PRIVATE = "-----BEGIN OPENSSH " + "PRIVATE KEY-----\n(lesson key)\n-----END OPENSSH " + "PRIVATE KEY-----\n"


@world("resc-linux-sshkey")
def _sshkey_world(env) -> None:
    from apps.labs.provisioner.simulation.linux_labs_rhel import _sshd_world

    lab, _, _ = _linux()
    state = env.state
    lab.add_user(state, "release")
    _sshd_world(state)
    lab.mkdir(state, "/root/pipeline", "700", "root")
    lab.mkfile(state, PIPE_KEY, _PRIVATE, "600", "root")
    lab.mkfile(state, PIPE_KEY + ".pub", KEY_PIPE + " release@buildbox\n", "644", "root")
    kind, blob = KEY_PIPE.split()
    lab.mkdir(state, "/home/release/.ssh", "775", "release", "release")
    lab.mkfile(state, RELEASE_KEYS, f"{KEY_WORKSTATION} release@workstation\n{kind} {blob[:40]}\n{blob[40:]} release@buildbox\n",
               "666", "root", "root", label="user_tmp_t")
    state.vfs["/home/release"].update({"mode": "770", "owner": "release", "group": "release"})
    lab.remember(state, "sshd_cfg", lab.sha(state, "/etc/ssh/sshd_config"))
    _live(env)


@check("resc-linux-sshkey")
def _sshkey_check(state):
    from apps.labs.provisioner.simulation import lw_rhel, lw_sec
    from apps.labs.provisioner.simulation.lw_core import mode_of, owner_of

    lab, _, _ = _linux()
    if lab.sha(state, "/etc/ssh/sshd_config") != lab.recall(state, "sshd_cfg"):
        return False, "Do not change sshd_config: the fault is in the files."
    for path in ("/home/release", "/home/release/.ssh", RELEASE_KEYS):
        if owner_of(state, path)[0] != "release" or int(mode_of(state, path)[-3:], 8) & 0o022:
            return False, f"{path} must belong to release and not be writable by others."
    keys = [line.split() for line in (state.read_file(RELEASE_KEYS) or "").splitlines() if line.strip()]
    if any(len(k) < 2 or k[0] != "ssh-ed25519" for k in keys):
        return False, "A broken line remains in authorized_keys."
    for wanted in (KEY_PIPE, KEY_WORKSTATION):
        if not any(k[1] == wanted.split()[1] for k in keys):
            return False, "authorized_keys needs both the workstation key and the whole pipeline key."
    if lw_sec.actual_type(state, RELEASE_KEYS) != "ssh_home_t":
        return False, "authorized_keys still has the wrong SELinux type."
    done, why = lw_rhel.ssh_login_check(state, "release", PIPE_KEY)
    return (True, "") if done else (False, why)


SYSOP_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAISysopLessonKey000000000000000000000000000 sysop@jumphost"


@world("resc-linux-sshd")
def _sshd_lesson_world(env) -> None:
    from apps.labs.provisioner.simulation.linux_labs_rhel import _sshd_world

    lab, _, _ = _linux()
    state = env.state
    lab.add_group(state, "remoteadmins")
    lab.add_user(state, "sysop", groups=("remoteadmins",))
    lab.mkdir(state, "/home/sysop/.ssh", "700", "sysop", "sysop")
    lab.mkfile(state, "/home/sysop/.ssh/authorized_keys", SYSOP_KEY + "\n", "600", "sysop", "sysop")
    lab.mkfile(state, "/home/sysop/.ssh/id_ed25519", _PRIVATE, "600", "sysop", "sysop")
    lab.mkfile(state, "/home/sysop/.ssh/id_ed25519.pub", SYSOP_KEY + "\n", "644", "sysop", "sysop")
    base = ("Include /etc/ssh/sshd_config.d/*.conf\n\n#Port 22\nHostKey /etc/ssh/ssh_host_ed25519_key\nSyslogFacility AUTHPRIV\n"
            "{typo}AuthorizedKeysFile .ssh/authorized_keys\nUsePAM yes\nSubsystem sftp /usr/libexec/openssh/sftp-server\n")
    _sshd_world(state, dropins={"05-vendor-image.conf": "PermitRootLogin yes\nPasswordAuthentication yes\nMaxAuthTries 8\n",
                                "40-desktop.conf": "X11Forwarding yes\nPrintMotd no\n"}, config=base.format(typo=""))
    state.write_file("/etc/ssh/sshd_config", base.format(typo="MaxSession 4\n"))
    lab.mkfile(state, "/root/SSH-BASELINE.txt", "sshd baseline: no root login, keys only (no passwords), MaxAuthTries 3 or less, no X11 forwarding, "
               "ClientAliveInterval 240, MaxSessions 4, logins only for group remoteadmins (sysop is a member).\n", "644")
    _live(env)


@check("resc-linux-sshd")
def _sshd_check(state):
    from apps.labs.provisioner.simulation import lw_rhel

    effective, errors = lw_rhel.sshd_parse(state)
    if effective is None or errors:
        return False, errors[0] if errors else "sshd_config is missing."
    if not _active(state, "sshd"):
        return False, "sshd is not running."
    for label, settings in (("configuration", effective), ("running daemon", lw_rhel.rh(state)["sshd"].get("applied") or {})):
        wanted = (("permitrootlogin", "no"), ("passwordauthentication", "no"), ("x11forwarding", "no"), ("clientaliveinterval", "240"),
                  ("maxsessions", "4"))
        for key, value in wanted:
            if settings.get(key) != value:
                return False, f"The {label} does not have {key} {value} in effect."
        if int(settings.get("maxauthtries", "6")) > 3 or "remoteadmins" not in settings.get("allowgroups", "").split():
            return False, f"The {label} does not limit tries and groups as the baseline asks."
    done, why = lw_rhel.ssh_login_check(state, "sysop", "/home/sysop/.ssh/id_ed25519")
    return (True, "") if done else (False, "sysop can no longer log in: " + why)


WGET = "#!/bin/sh\n# wget (stand-in for the packaged binary)\nexec /usr/libexec/wget-real \"$@\"\n"
KEY_ADMIN = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAdminJumpLessonKey0000000000000000000000 admin@jumphost"
KEY_ROGUE = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIRogueRelayLessonKey0000000000000000000000 svc@metrics-relay"
PACKAGED_SUID = ("/usr/bin/passwd", "/usr/bin/sudo", "/usr/bin/su")
HELPER = "/usr/local/sbin/.cache-helper"


@world("resc-linux-intrusion")
def _intrusion_world(env) -> None:
    from apps.labs.provisioner.simulation import lw_rhel

    lab, _, _ = _linux()
    state = env.state
    packaged = {"/usr/bin/wget": ("wget", "wget-1.21.1-7.el9.x86_64", "755", WGET),
                "/usr/bin/passwd": ("passwd", "passwd-0.80-12.el9.x86_64", "4755", "(passwd)\n"),
                "/usr/bin/sudo": ("sudo", "sudo-1.9.5p2-10.el9_3.x86_64", "4111", "(sudo)\n"),
                "/usr/bin/su": ("util-linux", "util-linux-2.37.4-11.el9.x86_64", "4755", "(su)\n")}
    r = lw_rhel.rh(state)
    r["rpm_files"], r["rpm_orig"] = {}, {}
    for path, (package, nvra, mode, original) in packaged.items():
        lab.mkdir(state, path.rsplit("/", 1)[0], "755", "root")
        lab.mkfile(state, path, original, mode, "root")
        r["rpm_files"][path] = {"pkg": package, "nvra": nvra, "mode": mode, "config": False}
        r["rpm_orig"][path] = original
    state.write_file("/usr/bin/wget", WGET + f"( {HELPER} >/dev/null 2>&1 & )\n")
    lab.mkdir(state, "/usr/local/sbin", "755", "root")
    lab.mkfile(state, HELPER, "#!/bin/bash\n# intruder stub\nexec /usr/bin/bash\n", "4755", "root")
    lab.mkdir(state, "/etc/cron.d", "755", "root")
    lab.mkfile(state, "/etc/cron.d/logsync", f"*/15 * * * * root {HELPER}\n", "644", "root")
    lab.mkdir(state, "/root/.ssh", "700", "root")
    lab.mkfile(state, "/root/.ssh/authorized_keys", KEY_ADMIN + "\n" + KEY_ROGUE + "\n", "600", "root")
    lab.mkfile(state, "/var/log/secure", "Oct 24 01:40:12 rhel-prod-01 sshd[1502]: Accepted publickey for root from 203.0.113.66 port 40022 "
               "ssh2: ED25519 SHA256:metricsRelay\n", "600", "root")
    lab.remember(state, "secure", state.read_file("/var/log/secure"))
    _live(env)


@check("resc-linux-intrusion")
def _intrusion_check(state):
    from apps.labs.provisioner.simulation import lw_sec
    from apps.labs.provisioner.simulation.lw_core import mode_of, node

    lab, _, _ = _linux()
    if not (state.read_file("/var/log/secure") or "").startswith(lab.recall(state, "secure")):
        return False, "The log that is your evidence was changed."
    for path in PACKAGED_SUID:
        if node(state, path) is None or not int(mode_of(state, path).zfill(4)[0]) & 4:
            return False, f"{path} belongs to a package and must stay setuid."
    keys = state.read_file("/root/.ssh/authorized_keys") or ""
    if KEY_ADMIN.split()[1] not in keys:
        return False, "The administrator's key was removed."
    return _need((lambda: state.read_file("/usr/bin/wget") == WGET, "wget still differs from its package."),
                 (lambda: node(state, HELPER) is None or not int(mode_of(state, HELPER).zfill(4)[0]) & 6, "The hidden setuid file remains."),
                 (lambda: not any(".cache-helper" in job["cmd"] for job in lw_sec.cron_entries(state)), "A cron job still starts it."),
                 (lambda: KEY_ROGUE.split()[1] not in keys, "The unknown key can still log in."))


ROOT_CA = ("-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIUNorthwindLessonRoot0123456789ABCDEFMAoGCCqG\n"
           "Subject: CN=Northwind Issuing Root, O=Northwind\n-----END CERTIFICATE-----\n")
CA_FILE = "/root/northwind-root-ca.crt"


@world("resc-linux-ca")
def _ca_world(env) -> None:
    from apps.labs.provisioner.simulation import lw_net

    lab, _, _ = _linux()
    state = env.state
    net = lw_net.net(state)
    net["nm"] = {"eth0": {"connection.interface-name": "eth0", "ipv4.method": "manual", "ipv4.addresses": "10.20.0.15/24",
                          "ipv4.gateway": "10.20.0.1", "ipv4.dns": "10.20.0.53", "ipv4.ignore-auto-dns": "yes"}}
    net["active"] = "eth0"
    net["dns"] = {"10.20.0.53": {"up": True, "records": {"artifacts.northwind.test": "10.20.60.44"}}}
    net["hosts"] = {"10.20.60.44": {"ports": {443: "northwind artifact store\n"},
                                    "tls": {"issuer": "Northwind Issuing Root", "expired": False, "san": ["artifacts.northwind.test"]}}}
    lab.mkfile(state, "/etc/resolv.conf", "# Generated by NetworkManager\nnameserver 10.20.0.53\n", "644")
    lab.mkdir(state, "/etc/pki/ca-trust/source/anchors", "755", "root")
    lab.mkdir(state, "/etc/pki/ca-trust/extracted/pem", "755", "root")
    lab.mkfile(state, CA_FILE, ROOT_CA, "644")
    _live(env)


@check("resc-linux-ca")
def _ca_check(state):
    from apps.labs.provisioner.simulation import lw_host

    for path in ("/root/.curlrc", "/etc/curlrc"):
        if re.search(r"^\s*(-k|insecure)", state.read_file(path) or "", re.M):
            return False, f"{path} switches certificate checking off."
    names = [lw_host.ca_cn(state.read_file(f"{lw_host.ANCHOR_DIR}/{n}") or "") for n in lw_host.children(state, lw_host.ANCHOR_DIR)]
    if names != ["Northwind Issuing Root"]:
        return False, "The anchors directory must hold the Northwind root and nothing else."
    return _need((lambda: "Northwind Issuing Root" in lw_host.trusted_cas(state), "The trust bundle has not been rebuilt."))


TIME_SERVERS = ("time-a.northwind.test", "time-b.northwind.test")


@world("resc-rhel-time")
def _time_world(env) -> None:
    from apps.labs.provisioner.simulation import lw_rhel

    lab, _, _ = _linux()
    state = env.state
    lab.mkfile(state, lw_rhel.CHRONY_CONF, "pool 2.centos.pool.ntp.org iburst\ndriftfile /var/lib/chrony/drift\nrtcsync\n"
                                           "keyfile /etc/chrony.keys\nlogdir /var/log/chrony\n", "644", "root")
    lab.mkfile(state, "/etc/chrony.keys", "# (no keys)\n", "640", "root", "chrony")
    lab.mkfile(state, "/var/lib/chrony/drift", "  -1.902113           0.087410\n", "644", "root")
    lab.add_unit(state, "chronyd", "[Unit]\nDescription=NTP client/server\n\n[Service]\nType=simple\nExecStart=/usr/sbin/chronyd -n\n\n"
                                   "[Install]\nWantedBy=multi-user.target\n", enabled="disabled", path="/usr/lib/systemd/system/chronyd.service")
    lw_rhel.rh(state)["chrony"] = {"reach": list(TIME_SERVERS), "offset": 655.0, "applied": None}
    lab.mkfile(state, "/root/TIME-NOTES.txt", f"Time sources for this site: {TIME_SERVERS[0]} and {TIME_SERVERS[1]}. "
               "Public pools are blocked at the firewall.\n", "644")
    _live(env)


@check("resc-rhel-time")
def _time_check(state):
    from apps.labs.provisioner.simulation import lw_rhel

    config, errors = lw_rhel.chrony_parse(state)
    if errors or config is None:
        return False, errors[0] if errors else "chrony.conf is missing."
    hosts = [s["host"] for s in config["servers"]]
    if any("pool.ntp.org" in h for h in hosts) or any(s not in hosts for s in TIME_SERVERS):
        return False, "chrony.conf must use the two site servers and no public pool."
    if config["allow"] or not config["has_drift"]:
        return False, "Keep the drift file line and do not serve time to others."
    svc = state.services.get("chronyd")
    return _need((lambda: _active(state, "chronyd") and svc.enabled == "enabled", "chronyd must be running and enabled."),
                 (lambda: str(lw_rhel.chrony_selected(state)).endswith(".northwind.test"), "No site server is selected."),
                 (lambda: abs(lw_rhel.rh(state)["chrony"]["offset"]) < 1.0, "The clock is still far off."))


UPLOADS, METRICS = "vg_data/lv_uploads", "vg_data/lv_metrics"


@world("resc-rhel-lvm")
def _lvm_world(env) -> None:
    from apps.labs.provisioner.simulation import lw_pkg

    lab, _, _ = _linux()
    state, gib = env.state, 1024 ** 3
    lvm = lw_pkg.lvm(state)
    lvm["disks"] = {"/dev/sda": 21 * gib, "/dev/sdb": 26 * gib}
    lvm["pvs"] = {"/dev/sda2": {"vg": "rhel", "size": 20 * gib}, "/dev/sdb": {"vg": "vg_data", "size": 26 * gib}}
    lvm["vgs"] = {"rhel": {}, "vg_data": {}}
    lvm["lvs"] = {"rhel/root": {"size": 17 * gib, "mount": "/", "fstype": "xfs", "fs_size": 17 * gib},
                  "rhel/swap": {"size": 2 * gib, "mount": "[SWAP]", "fstype": "swap", "fs_size": 2 * gib},
                  UPLOADS: {"size": 6 * gib, "mount": "/srv/uploads", "fstype": "ext4", "fs_size": 6 * gib},
                  METRICS: {"size": 9 * gib, "mount": "/srv/metrics", "fstype": "xfs", "fs_size": 9 * gib}}
    lab.set_fs(state, "/srv/uploads", "/dev/mapper/vg_data-lv_uploads", 6 * 1024 * 1024, 0, fstype="ext4", inodes=393_216,
               base_inodes=300, lv=UPLOADS)
    lab.set_fs(state, "/srv/metrics", "/dev/mapper/vg_data-lv_metrics", 9 * 1024 * 1024, 0, inodes=4_718_592, base_inodes=300, lv=METRICS)
    for folder in ("/srv/uploads", "/srv/metrics"):
        lab.mkdir(state, folder, "755", "root")
    lab.mkfile(state, "/srv/uploads/scans.tar", "(data)", "640", "root", size=int(5.4 * gib))
    lab.mkfile(state, "/srv/metrics/blocks.tsdb", "(data)", "640", "root", size=int(8.0 * gib))
    lab.mkfile(state, "/etc/fstab", "/dev/mapper/vg_data-lv_uploads /srv/uploads ext4 defaults 0 0\n"
                                    "/dev/mapper/vg_data-lv_metrics /srv/metrics xfs defaults 0 0\n", "644")
    lab.remember(state, "fstab", lab.sha(state, "/etc/fstab"))
    _live(env)


@check("resc-rhel-lvm")
def _lvm_check(state):
    from apps.labs.provisioner.simulation import lw_fs, lw_pkg
    from apps.labs.provisioner.simulation.lw_core import node

    lab, _, _ = _linux()
    gib, volumes = 1024 ** 3, lw_pkg.lvm(state)["lvs"]
    for key, path in ((UPLOADS, "/srv/uploads/scans.tar"), (METRICS, "/srv/metrics/blocks.tsdb")):
        if volumes.get(key, {}).get("wiped") or node(state, path) is None:
            return False, f"The data on {key} was lost."
    if lab.sha(state, "/etc/fstab") != lab.recall(state, "fstab"):
        return False, "/etc/fstab does not need to change."
    for key, size in ((UPLOADS, 10), (METRICS, 15)):
        if volumes[key]["size"] < size * gib or volumes[key]["fs_size"] < size * gib:
            return False, f"{key.split('/')[1]} and its filesystem must both be at least {size} GiB."
    for mount in ("/srv/uploads", "/srv/metrics"):
        usage = lw_fs.fs_usage(state, mount)
        if usage[1] * 100 / usage[0] >= 75:
            return False, f"{mount} is still too full."
    return OK


@world("resc-rhel-sshport")
def _sshport_world(env) -> None:
    from apps.labs.provisioner.simulation.linux_labs_rhel import _fw_world, _sshd_world

    lab, _, _ = _linux()
    state = env.state
    _sshd_world(state)
    _fw_world(state, ["ssh", "dhcpv6-client", "cockpit"])
    lab.mkfile(state, "/root/SSH-PORT.txt", "This site runs sshd on 2022/tcp. Port 22 is to be closed. SELinux stays enforcing.\n", "644")
    _live(env)


@check("resc-rhel-sshport")
def _sshport_check(state):
    from apps.labs.provisioner.simulation import lw_net, lw_rhel, lw_sec

    effective, errors = lw_rhel.sshd_parse(state)
    if errors or (effective.get("port") or "22").split() != ["2022"]:
        return False, "sshd_config must set exactly Port 2022 and pass sshd -t."
    if state.selinux_mode != "Enforcing" or lw_sec.port_type(state, 2022) != "ssh_port_t":
        return False, "SELinux must stay enforcing and label 2022/tcp as ssh_port_t."
    svc = state.services.get("sshd")
    applied = (lw_rhel.rh(state)["sshd"].get("applied") or {}).get("port", "22")
    if not (_active(state, "sshd") and svc.enabled == "enabled" and applied.split() == ["2022"]):
        return False, "The running sshd is not listening on 2022."
    firewall = lw_net.fw(state)
    for scope in ("perm", "run"):
        public = firewall[scope]["public"]
        if not firewall["running"] or "2022/tcp" not in public["ports"] or "ssh" in public["services"]:
            return False, "The firewall must allow 2022/tcp and not ssh, both now and permanently."
    return OK


RENDER_OLD, RENDER_NEW = "libxml2-2.9.13-4.el9.x86_64", "libxml2-2.9.13-6.el9_4.x86_64"
XML_ADVISORY = {"id": "RHSA-2026:2207", "cve": "CVE-2026-33015", "severity": "Important", "pkg": "libxml2", "fixed": RENDER_NEW,
                "title": "libxml2 security update (document parsing)", "restart": "invoice-render"}
JAVA_PIN = "java-17-openjdk-17.0.9.0.9-2.el9.x86_64"


@world("resc-rhel-patch")
def _patch_world(env) -> None:
    from apps.labs.provisioner.simulation import lw_vuln

    lab, _, _ = _linux()
    state = env.state
    state.installed_packages.update({"libxml2": RENDER_OLD, "java-17-openjdk": JAVA_PIN})
    lw_vuln.seed(state, [XML_ADVISORY], {"java-17-openjdk": "java-17-openjdk-17.0.11.0.9-2.el9.x86_64"})
    lab.mkfile(state, "/usr/local/bin/invoice-render", "#!/bin/bash\nexec sleep infinity\n", "755", "root")
    lab.add_unit(state, "invoice-render", "[Unit]\nDescription=Invoice renderer\n\n[Service]\nType=simple\nExecStart=/usr/local/bin/invoice-render\n\n"
                                          "[Install]\nWantedBy=multi-user.target\n", enabled="enabled")
    lab.start_unit(state, "invoice-render")
    lab.mkfile(state, "/root/PATCH-NOTES.txt", "Save the advisory list to /root/audit/advisories.txt before patching. Apply security errata only; "
               "the Java runtime is pinned for invoice-render.\n", "644")
    _live(env)


@check("resc-rhel-patch")
def _patch_check(state):
    from apps.labs.provisioner.simulation import lw_vuln

    report = state.read_file("/root/audit/advisories.txt") or ""
    if not any(name in report for name in (XML_ADVISORY["id"], XML_ADVISORY["cve"])):
        return False, "/root/audit/advisories.txt does not record the advisory."
    if state.installed_packages.get("libxml2") != RENDER_NEW:
        return False, "libxml2 is not patched."
    if state.installed_packages.get("java-17-openjdk") != JAVA_PIN:
        return False, "The pinned Java runtime was upgraded: apply security errata only."
    return _need((lambda: _active(state, "invoice-render"), "invoice-render is not running."),
                 (lambda: not lw_vuln.is_stale(state, "invoice-render"), "invoice-render still has the old library loaded."))


ADMIN_NET = "172.16.40.0/24"


@world("resc-rhel-zones")
def _zones_world(env) -> None:
    from apps.labs.provisioner.simulation import lw_net
    from apps.labs.provisioner.simulation.linux_labs_rhel import _fw_world

    lab, _, _ = _linux()
    state = env.state
    _fw_world(state)
    firewall = lw_net.fw(state)
    for scope in ("perm", "run"):
        firewall[scope]["public"]["services"] = ["ssh", "dhcpv6-client", "cockpit", "https"]
        firewall[scope]["work"]["services"] = ["ssh", "dhcpv6-client", "cockpit"]
    lab.mkfile(state, "/root/FIREWALL-NOTES.txt", f"ssh and cockpit only from the administrators' network {ADMIN_NET}. http and https for everyone.\n", "644")
    _live(env)


@check("resc-rhel-zones")
def _zones_check(state):
    from apps.labs.provisioner.simulation import lw_net
    from apps.labs.provisioner.simulation.linux_labs_rhel import fw_allows

    firewall = lw_net.fw(state)
    if not firewall["running"] or firewall["default_zone"] != "public" or firewall["ifaces_run"].get("eth0") != "public":
        return False, "firewalld must run with eth0 in the public default zone."
    for scope, ifaces, label in (("run", "ifaces_run", "runtime"), ("perm", "ifaces_perm", "permanent")):
        store, where = firewall[scope], firewall[ifaces]
        if store["trusted"]["sources"] or store["public"].get("masquerade"):
            return False, "Do not use the trusted zone or masquerading."
        if ADMIN_NET not in store["work"]["sources"]:
            return False, f"{ADMIN_NET} is not a {label} source of the work zone."
        for port in (22, 9090):
            if not fw_allows(store, where, port, "tcp", "172.16.40.12") or fw_allows(store, where, port, "tcp", "203.0.113.9"):
                return False, f"In the {label} configuration port {port} must be open to the administrators only."
        if not all(fw_allows(store, where, port, "tcp", "203.0.113.9") for port in (80, 443)):
            return False, f"In the {label} configuration http and https must be open to everyone."
    return OK


__all__ = ["CHECKS", "WORLDS"]
