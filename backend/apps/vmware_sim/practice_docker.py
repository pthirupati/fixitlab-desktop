"""Docker academy labs composed from independent host faults (see practice_ctr_combo)."""

from __future__ import annotations

import json

from . import docker_cli as cli
from . import docker_rt as rtm
from .docker_labs import LABS, add_file, app_image, app_model, build_image, ctr, finish_setup, is_up, sh
from .practice_ctr_combo import Fault, constraints_of, tasks_of, ticket_of, title_of
from .practice_docker_plan import PLAN

REG = "registry.local:5000"


def _ok(cond, why):
    return (True, "") if cond else (False, why)


def _cfg(state, name):
    c = ctr(state, name)
    return (c, c["cfg"] if c else {})


def _up(state, name):
    c = ctr(state, name)
    return _ok(is_up(c), f"`{name}` must exist and be running" + (f" (it is {c['state']})" if c else ""))


def _http(state, port, path="/"):
    res, status, _ = rtm.probe(state, None, "localhost", port, path)
    return res == "ok" and status == 200


def _port(cfg, host):
    return next((p for p in cfg.get("ports", []) if int(p["host"]) == host), None)


def _mount(cfg, target):
    return next((m for m in cfg.get("mounts", []) if m["target"].rstrip("/") == target), None)


def _image(state, ref, dockerfile, source, **spec):
    """Build `ref` from a private Dockerfile and leave the project folder as it was."""
    files = rtm.context_files(state)
    saved = {k: files.get(k) for k in ("Dockerfile", source)}
    files["Dockerfile"] = {"content": dockerfile, "mode": "0644"}
    files[source] = {"content": f"# {ref} (modelled application)\n", "mode": "0644"}
    app_model(state, source, **spec)
    build_image(state, ref)
    for k, v in saved.items():
        if v is None:
            files.pop(k, None)
        else:
            files[k] = v


def _hostfile(state, directory, name, content, mode="0400"):
    node = {"dir": False, "mode": mode, "uid": 0, "gid": 0, "content": content, "size": len(content)}
    dirs = rtm.rt(state).setdefault("hostdirs", {})
    dirs.setdefault(directory, {"/": {"dir": True, "mode": "0755", "uid": 0, "gid": 0}})["/" + name] = dict(node)
    dirs[f"{directory}/{name}"] = {"/": dict(node)}


FAULTS: list[Fault] = []


def fault(key, title, topics, **kw):
    FAULTS.append(Fault(key=key, title=title, topics=tuple(topics.split()), **kw))


# 1
def _s_restart(s):
    sh(s, "docker run -d --name mailer redis:7-alpine")


def _c_restart(s):
    c, cfg = _cfg(s, "mailer")
    return _ok(is_up(c) and cfg.get("restart") in ("always", "unless-stopped"),
               "`mailer` must be running with a restart policy that survives a daemon restart (always or unless-stopped)")


fault("restart", "mailer will not come back after a reboot", "operate-compose observability-rootless automation-logs",
      setup=_s_restart, check=_c_restart,
      task="`mailer` restarts by itself after a crash or host reboot",
      hint="Restart policy is a runtime setting you can change in place: docker update --restart unless-stopped mailer.",
      symptom="After last week's reboot the `mailer` queue stayed down until someone started it by hand.",
      look="docker inspect -f '{{.HostConfig.RestartPolicy.Name}}' mailer",
      cause="`mailer` was started without any restart policy.",
      fix=("docker update --restart unless-stopped mailer",),
      objective="Give a long-running service a restart policy",
      learn="How Docker restart policies behave")


# 2
def _s_memcap(s):
    app_image(s, "acme/indexer:1.0", "indexer.py", 9310, mem_mb=200)
    sh(s, "docker run -d --name indexer -p 9310:9310 acme/indexer:1.0")


def _c_memcap(s):
    c, cfg = _cfg(s, "indexer")
    lim = cfg.get("memory_mb") or 0
    if not is_up(c):
        return False, "`indexer` must be running (a limit under its 200 MiB working set gets it killed)"
    return _ok(200 <= lim <= 512, f"`indexer` needs a memory limit between 200 MiB and 512 MiB (now: {lim or 'unlimited'})")


fault("memcap", "indexer has no memory limit", "integration-resource-limits observability-rootless",
      setup=_s_memcap, check=_c_memcap,
      task="`indexer` (working set 200 MiB) has a memory limit of at most 512 MiB and keeps running",
      hint="docker update --memory 384m --memory-swap 384m indexer",
      symptom="`indexer` has no memory ceiling and has twice starved the host; policy allows it at most 512 MiB and it needs about 200 MiB.",
      look="docker stats --no-stream; docker inspect -f '{{.HostConfig.Memory}}' indexer",
      cause="`indexer` runs with unlimited memory.",
      fix=("docker update --memory 384m --memory-swap 384m indexer",),
      objective="Cap the memory of a container without killing it",
      learn="Setting memory limits above the working set")


# 3
def _s_oom(s):
    app_image(s, "acme/thumbnailer:2.0", "thumbs.py", 9320, mem_mb=300)
    sh(s, "docker run -d --name thumbnailer -m 128m -p 9320:9320 acme/thumbnailer:2.0")


def _c_oom(s):
    c, cfg = _cfg(s, "thumbnailer")
    lim = cfg.get("memory_mb") or 0
    if not is_up(c):
        return False, "`thumbnailer` is not running: raise its memory limit and start it"
    return _ok(300 <= lim <= 768 and _http(s, 9320), "`thumbnailer` needs a limit of 300-768 MiB and must answer on port 9320")


fault("oom", "thumbnailer is OOM killed", "integration-resource-limits observability-rootless automation-logs",
      setup=_s_oom, check=_c_oom,
      task="`thumbnailer` runs within a 300-768 MiB limit and answers on port 9320",
      hint="docker update --memory 512m --memory-swap 512m thumbnailer, then docker start thumbnailer.",
      symptom="`thumbnailer` (port 9320) dies within seconds of starting; it needs roughly 300 MiB.",
      look="docker inspect -f '{{.State.OOMKilled}} {{.State.ExitCode}}' thumbnailer",
      cause="`thumbnailer` is limited to 128 MiB, below its working set, so the kernel kills it (exit 137).",
      fix=("docker update --memory 512m --memory-swap 512m thumbnailer", "docker start thumbnailer"),
      objective="Recognise an OOM kill and size the limit correctly",
      learn="Reading OOMKilled and exit code 137")


# 4
def _s_cpu(s):
    sh(s, "docker run -d --name transcoder --restart unless-stopped redis:7-alpine")


def _c_cpu(s):
    c, cfg = _cfg(s, "transcoder")
    v = float(cfg.get("cpus") or 0)
    return _ok(is_up(c) and 0 < v <= 1.5, "`transcoder` must stay running and be limited to at most 1.5 CPUs")


fault("cpu", "transcoder hogs every CPU", "integration-resource-limits",
      setup=_s_cpu, check=_c_cpu,
      task="`transcoder` is limited to 1.5 CPUs or fewer",
      hint="docker update --cpus 1 transcoder",
      symptom="`transcoder` is allowed to use every CPU on the host and other services stall when it is busy.",
      look="docker inspect -f '{{.HostConfig.NanoCpus}}' transcoder",
      cause="`transcoder` has no CPU limit.",
      fix=("docker update --cpus 1 transcoder",),
      objective="Limit the CPU share of a noisy neighbour",
      learn="CPU limits with docker update")


# 5
def _s_pids(s):
    sh(s, "docker run -d --name jobrunner redis:7-alpine")


def _c_pids(s):
    c, cfg = _cfg(s, "jobrunner")
    v = int(cfg.get("pids_limit") or 0)
    return _ok(is_up(c) and 0 < v <= 512, "`jobrunner` must be running with a PID limit of at most 512")


fault("pids", "jobrunner can fork without bound", "integration-resource-limits security-healthchecks",
      setup=_s_pids, check=_c_pids,
      task="`jobrunner` has a process limit of at most 512",
      hint="docker update --pids-limit 200 jobrunner",
      symptom="A bug in `jobrunner` can fork until the host runs out of process IDs; security wants a ceiling of 512 or lower.",
      look="docker inspect -f '{{.HostConfig.PidsLimit}}' jobrunner",
      cause="`jobrunner` has no PID limit.",
      fix=("docker update --pids-limit 200 jobrunner",),
      objective="Contain fork bombs with a PID limit",
      learn="The pids cgroup limit")


# 6
def _s_env(s):
    app_image(s, "acme/billing:1.0", "billing.py", 9330, needs_env=["LEDGER_URL", "LEDGER_REGION"])
    add_file(s, "billing.env", "LEDGER_URL=http://ledger.internal:7000\nLEDGER_REGION=eu-west")
    sh(s, "docker run -d --name billing -p 9330:9330 acme/billing:1.0")


def _c_env(s):
    c, cfg = _cfg(s, "billing")
    env = cfg.get("env", [])
    return _ok(is_up(c) and "LEDGER_URL=http://ledger.internal:7000" in env and "LEDGER_REGION=eu-west" in env and _http(s, 9330),
               "`billing` must run with both settings from billing.env and answer on port 9330")


fault("env", "billing exits for missing settings", "operate-compose automation-logs build-dockerfile",
      setup=_s_env, check=_c_env,
      task="`billing` runs with the settings from billing.env and answers on port 9330",
      hint="Remove the dead container and run it again with --env-file billing.env.",
      symptom="`billing` (image acme/billing:1.0, port 9330) exits straight after start. Its settings are kept in billing.env in the project folder.",
      look="docker logs billing; then read billing.env in the Files tab",
      cause="`billing` was run without its environment settings.",
      fix=("docker rm billing", "docker run -d --name billing -p 9330:9330 --env-file billing.env acme/billing:1.0"),
      objective="Pass configuration to a container with an env file",
      learn="Reading a startup error and supplying the environment")


# 7
def _s_logs(s):
    sh(s, "docker run -d --name chatty --restart unless-stopped redis:7-alpine")


def _c_logs(s):
    c, cfg = _cfg(s, "chatty")
    opts = cfg.get("log_opts") or {}
    size = rtm.parse_size_mb(opts.get("max-size", "")) if opts.get("max-size") else None
    files = opts.get("max-file", "1")
    return _ok(is_up(c) and cfg.get("log_driver") in ("json-file", "local") and size is not None and 0 < size <= 50
               and files.isdigit() and 1 <= int(files) <= 5 and cfg.get("restart") == "unless-stopped",
               "`chatty` needs log rotation (max-size up to 50m, max-file up to 5) and must keep its unless-stopped policy")


fault("logrotate", "chatty fills the disk with logs", "automation-logs observability-rootless",
      setup=_s_logs, check=_c_logs,
      task="`chatty` rotates its logs (max-size 50m or less, max-file 5 or less) and keeps its restart policy",
      hint="Log options are fixed at creation: docker rm -f chatty, then run it with --log-opt max-size=10m --log-opt max-file=3.",
      symptom="The log file of `chatty` (redis:7-alpine) grows without limit and is filling the disk.",
      look="docker inspect -f '{{.HostConfig.LogConfig}}' chatty",
      cause="`chatty` uses json-file logging with no rotation options.",
      fix=("docker rm -f chatty", "docker run -d --name chatty --restart unless-stopped --log-opt max-size=10m --log-opt max-file=3 redis:7-alpine"),
      objective="Configure container log rotation",
      learn="Log driver options cannot be changed in place")


# 8
def _s_priv(s):
    app_image(s, "acme/netagent:1.0", "netagent.py", 9340, needs_caps=["NET_ADMIN"])
    sh(s, "docker run -d --name netagent --privileged -p 9340:9340 acme/netagent:1.0")


def _c_priv(s):
    c, cfg = _cfg(s, "netagent")
    if not is_up(c):
        return False, "`netagent` must be running (it needs the NET_ADMIN capability)"
    return _ok(not cfg.get("privileged") and set(cfg.get("cap_add") or []) <= {"NET_ADMIN", "NET_RAW"} and _http(s, 9340),
               "`netagent` must run without --privileged, adding only the capability it needs, and answer on 9340")


fault("privileged", "netagent runs privileged", "security-healthchecks observability-rootless",
      setup=_s_priv, check=_c_priv,
      task="`netagent` runs without --privileged, with only the NET_ADMIN capability added",
      hint="docker rm -f netagent; docker run -d --name netagent --cap-add NET_ADMIN -p 9340:9340 acme/netagent:1.0",
      symptom="The audit flags `netagent` (port 9340): it runs privileged, although it only manages network interfaces.",
      look="docker inspect -f '{{.HostConfig.Privileged}} {{.HostConfig.CapAdd}}' netagent",
      cause="`netagent` was given every capability instead of NET_ADMIN alone.",
      fix=("docker rm -f netagent", "docker run -d --name netagent --cap-add NET_ADMIN -p 9340:9340 acme/netagent:1.0"),
      objective="Replace privileged mode with a single capability",
      learn="Linux capabilities in containers")


# 9
def _s_root(s):
    app_image(s, "acme/renderer:1.0", "render.py", 9350)
    sh(s, "docker run -d --name renderer -p 9350:9350 acme/renderer:1.0")


def _c_root(s):
    c, _ = _cfg(s, "renderer")
    if not is_up(c):
        return False, "`renderer` must be running"
    uid, _, err = rtm.resolve_user(s, c)
    return _ok(not err and uid != 0 and _http(s, 9350), "`renderer` must run as a non-root user and answer on port 9350")


fault("rootuser", "renderer runs as root", "security-healthchecks observability-rootless",
      setup=_s_root, check=_c_root,
      task="`renderer` runs as a non-root user and still answers on port 9350",
      hint="docker rm -f renderer; docker run -d --name renderer --user 10001:10001 -p 9350:9350 acme/renderer:1.0",
      symptom="`renderer` (port 9350) processes uploads from the internet while running as root.",
      look="docker exec renderer id",
      cause="Neither the image nor the run command sets a user, so the process is uid 0.",
      fix=("docker rm -f renderer", "docker run -d --name renderer --user 10001:10001 -p 9350:9350 acme/renderer:1.0"),
      objective="Run a service as an unprivileged user",
      learn="The --user option")


# 10
def _s_ro(s):
    app_image(s, "acme/edge:1.0", "edge.py", 9360, tmp_write="/tmp")
    sh(s, "docker run -d --name edge -p 9360:9360 acme/edge:1.0")


def _c_ro(s):
    c, cfg = _cfg(s, "edge")
    if not is_up(c):
        return False, "`edge` must be running (it writes scratch files to /tmp)"
    m = _mount(cfg, "/tmp")
    return _ok(cfg.get("read_only") and m is not None and m["type"] == "tmpfs" and _http(s, 9360),
               "`edge` needs a read-only root filesystem with a tmpfs at /tmp, answering on port 9360")


fault("readonly", "edge has a writable root filesystem", "security-healthchecks",
      setup=_s_ro, check=_c_ro,
      task="`edge` runs with a read-only root filesystem and a tmpfs at /tmp",
      hint="docker rm -f edge; docker run -d --name edge --read-only --tmpfs /tmp -p 9360:9360 acme/edge:1.0",
      symptom="Hardening policy: `edge` (port 9360) must not be able to modify its own filesystem. It does write scratch files to /tmp.",
      look="docker inspect -f '{{.HostConfig.ReadonlyRootfs}}' edge",
      cause="`edge` runs with the default writable layer.",
      fix=("docker rm -f edge", "docker run -d --name edge --read-only --tmpfs /tmp -p 9360:9360 acme/edge:1.0"),
      objective="Run with an immutable root filesystem",
      learn="--read-only together with --tmpfs")


# 11
def _s_loop(s):
    sh(s, "docker run -d --name admin-ui -p 9370:80 nginx:1.25")


def _c_loop(s):
    c, cfg = _cfg(s, "admin-ui")
    p = _port(cfg, 9370)
    return _ok(is_up(c) and p is not None and p.get("ip") == "127.0.0.1" and len(cfg.get("ports", [])) == 1 and _http(s, 9370),
               "`admin-ui` must be published only on 127.0.0.1:9370 and still answer locally")


fault("loopback", "admin-ui is exposed to the network", "production-networks security-healthchecks",
      setup=_s_loop, check=_c_loop,
      task="`admin-ui` is reachable on 127.0.0.1:9370 only",
      hint="docker rm -f admin-ui; docker run -d --name admin-ui -p 127.0.0.1:9370:80 nginx:1.25",
      symptom="The `admin-ui` console (nginx:1.25, port 9370) is reachable from the whole network; only operators on the host may use it.",
      look="docker port admin-ui",
      cause="It is published on 0.0.0.0, every interface.",
      fix=("docker rm -f admin-ui", "docker run -d --name admin-ui -p 127.0.0.1:9370:80 nginx:1.25"),
      objective="Bind a published port to the loopback address",
      learn="Host IP in the -p option")


# 12
def _s_map(s):
    app_image(s, "acme/docs:1.0", "docs.py", 3000)
    sh(s, "docker run -d --name docs -p 9380:80 acme/docs:1.0")


def _c_map(s):
    c, _ = _cfg(s, "docs")
    return _ok(is_up(c) and _http(s, 9380), "http://localhost:9380 must answer from `docs`")


fault("portmap", "docs does not answer on 9380", "production-networks build-dockerfile",
      setup=_s_map, check=_c_map,
      task="http://localhost:9380 is served by `docs`",
      hint="The application listens on 3000 inside the container: recreate with -p 9380:3000.",
      symptom="`docs` (image acme/docs:1.0) is running but http://localhost:9380 returns nothing.",
      look="docker port docs; docker inspect -f '{{.Config.ExposedPorts}}' docs",
      cause="Host port 9380 is mapped to container port 80 while the application listens on 3000.",
      fix=("docker rm -f docs", "docker run -d --name docs -p 9380:3000 acme/docs:1.0"),
      objective="Map a host port to the port the application really listens on",
      learn="Port publishing")


# 13
def _s_dns(s):
    sh(s, "docker run -d --name ledger-cache redis:7-alpine")
    app_image(s, "acme/portal:1.0", "portal.py", 9390, connects=[{"host": "ledger-cache", "port": 6379}])
    sh(s, "docker run -d --name portal -p 9390:9390 acme/portal:1.0")


def _c_dns(s):
    c, _ = _cfg(s, "portal")
    if not is_up(c):
        return False, "`portal` is not running: it must resolve `ledger-cache` by name"
    res, _, _ = rtm.probe(s, c, "ledger-cache", 6379)
    return _ok(res == "ok" and _http(s, 9390), "`portal` must reach ledger-cache:6379 and answer on port 9390")


fault("dns", "portal cannot resolve its cache", "production-networks troubleshoot-volumes operate-compose",
      setup=_s_dns, check=_c_dns,
      task="`portal` reaches `ledger-cache` by name and answers on port 9390",
      hint="Create a user-defined network, connect ledger-cache to it, and recreate portal with --network.",
      symptom="`portal` (port 9390) exits with a name resolution error although `ledger-cache` is running.",
      look="docker logs portal; docker network ls",
      cause="Both containers are on the default bridge, which has no DNS for container names.",
      fix=("docker network create finance", "docker network connect finance ledger-cache", "docker rm portal",
           "docker run -d --name portal --network finance -p 9390:9390 acme/portal:1.0"),
      objective="Use a user-defined network for name resolution",
      learn="Embedded DNS on user-defined networks")


# 14
def _s_dbpub(s):
    sh(s, "docker volume create vault-data")
    sh(s, "docker run -d --name vault-db -p 5433:5432 -e POSTGRES_PASSWORD=lab-only-pw -v vault-data:/var/lib/postgresql/data postgres:16")


def _c_dbpub(s):
    c, cfg = _cfg(s, "vault-db")
    m = _mount(cfg, "/var/lib/postgresql/data")
    return _ok(is_up(c) and not cfg.get("ports") and m is not None and m["source"] == "vault-data",
               "`vault-db` must run with volume vault-data and no published port")


fault("dbpublished", "the database is published to the network", "production-networks security-healthchecks",
      setup=_s_dbpub, check=_c_dbpub,
      task="`vault-db` runs on volume vault-data with no published port",
      hint="docker rm -f vault-db, then run it again with the same -e and -v options and no -p.",
      symptom="The scanner found Postgres (`vault-db`) listening on host port 5433. Only containers may talk to it.",
      look="docker port vault-db; docker inspect vault-db (note its volume and environment before removing it)",
      cause="`vault-db` publishes 5432 on the host.",
      fix=("docker rm -f vault-db", "docker run -d --name vault-db -e POSTGRES_PASSWORD=lab-only-pw -v vault-data:/var/lib/postgresql/data postgres:16"),
      objective="Unpublish a database without losing its data",
      learn="Containers on one network need no published ports",
      keep=(lambda s: _ok(rtm.find_volume(s, "vault-data") is not None, "volume vault-data was removed: it holds the database"),))


# 15
def _s_own(s):
    _image(s, "acme/ledger:1.0", "FROM python:3.12-slim\nRUN adduser --uid 10002 --disabled-password app\nWORKDIR /srv\nCOPY ledger.py ./\nUSER app\nCMD [\"python\", \"ledger.py\"]\n",
           "ledger.py", name="ledger", listen=[9400], writes=["/var/lib/ledger"], write_file="ledger.db", append_on_boot=True, health_path="/", mem_mb=40)
    sh(s, "docker volume create ledger-data")
    v = rtm.find_volume(s, "ledger-data")
    v["populated"] = True
    v["fs"]["/ledger.db"] = {"dir": False, "mode": "0644", "uid": 0, "gid": 0, "content": "entries: 884", "size": 12}
    sh(s, "docker run -d --name ledger -v ledger-data:/var/lib/ledger acme/ledger:1.0")


def _c_own(s):
    c, cfg = _cfg(s, "ledger")
    if not is_up(c):
        return False, "`ledger` is not running: the volume contents must belong to uid 10002"
    uid, _, _ = rtm.resolve_user(s, c)
    m = _mount(cfg, "/var/lib/ledger")
    return _ok(uid != 0 and m is not None and m["source"] == "ledger-data", "`ledger` must run as its own user on volume ledger-data")


def _k_own(s):
    v = rtm.find_volume(s, "ledger-data")
    node = (v or {"fs": {}})["fs"].get("/ledger.db")
    return _ok(node is not None and node["content"].startswith("entries: 884"), "the existing ledger.db data was lost")


fault("volowner", "ledger cannot write its volume", "troubleshoot-volumes automation-logs security-healthchecks",
      setup=_s_own, check=_c_own,
      task="`ledger` runs as its non-root user on volume ledger-data",
      hint="Fix ownership from a throw-away container: docker run --rm -v ledger-data:/data alpine chown -R 10002:10002 /data, then docker start ledger.",
      symptom="`ledger` (runs as uid 10002) exits with a permission error. Its records are in volume `ledger-data` and must be kept.",
      look="docker logs ledger; docker run --rm -v ledger-data:/data alpine ls -ln /data",
      cause="The files in the volume belong to root, and the application user cannot write them.",
      fix=("docker run --rm -v ledger-data:/data alpine chown -R 10002:10002 /data", "docker start ledger"),
      objective="Fix volume ownership without running the service as root",
      learn="Volume files keep their numeric owner", keep=(_k_own,))


# 16
def _s_persist(s):
    _image(s, "acme/notes:1.0", "FROM python:3.12-slim\nRUN mkdir -p /var/lib/notes\nWORKDIR /srv\nCOPY notes.py ./\nCMD [\"python\", \"notes.py\"]\n",
           "notes.py", name="notes", listen=[9410], writes=["/var/lib/notes"], write_file="notes.db", append_on_boot=True, health_path="/", mem_mb=30)
    sh(s, "docker run -d --name notes -p 9410:9410 acme/notes:1.0")


def _c_persist(s):
    c, cfg = _cfg(s, "notes")
    m = _mount(cfg, "/var/lib/notes")
    return _ok(is_up(c) and m is not None and m["type"] == "volume" and m["source"] == "notes-data" and _http(s, 9410),
               "`notes` must run with the named volume notes-data at /var/lib/notes")


fault("persist", "notes loses data on redeploy", "troubleshoot-volumes backup-registry",
      setup=_s_persist, check=_c_persist,
      task="`notes` stores /var/lib/notes on the named volume notes-data",
      hint="docker rm -f notes; docker run -d --name notes -p 9410:9410 -v notes-data:/var/lib/notes acme/notes:1.0",
      symptom="Every redeploy of `notes` (port 9410) wipes the notes. They must live in a volume called `notes-data`.",
      look="docker inspect -f '{{.Mounts}}' notes",
      cause="The data directory is inside the container's writable layer.",
      fix=("docker rm -f notes", "docker run -d --name notes -p 9410:9410 -v notes-data:/var/lib/notes acme/notes:1.0"),
      objective="Keep state in a named volume",
      learn="Writable layer versus volumes")


# 17
def _s_backup(s):
    sh(s, "docker volume create wiki-data")
    v = rtm.find_volume(s, "wiki-data")
    v["populated"] = True
    for path, content in (("/index.md", "# Team wiki"), ("/runbook.md", "restart order: db, api, web")):
        v["fs"][path] = {"dir": False, "mode": "0644", "uid": 0, "gid": 0, "content": content, "size": len(content)}
    rtm.rt(s).setdefault("hostdirs", {})["/srv/wiki-backups"] = {"/": {"dir": True, "mode": "0755", "uid": 0, "gid": 0}}


def _c_backup(s):
    node = (rtm.rt(s).get("hostdirs", {}).get("/srv/wiki-backups") or {}).get("/wiki.tgz")
    if not node or not str(node.get("content", "")).startswith("FIXITLAB-TAR"):
        return False, "there is no tar archive /srv/wiki-backups/wiki.tgz yet"
    members = json.loads(node["content"].split("\n", 1)[1])
    return _ok("index.md" in members and "runbook.md" in members, "the archive does not hold the wiki files (use -C /data .)")


fault("backup", "the wiki volume has no backup", "backup-registry troubleshoot-volumes",
      setup=_s_backup, check=_c_backup,
      task="/srv/wiki-backups/wiki.tgz holds the files of volume wiki-data",
      hint="docker run --rm -v wiki-data:/data:ro -v /srv/wiki-backups:/backup alpine tar czf /backup/wiki.tgz -C /data .",
      symptom="Volume `wiki-data` has never been backed up. Put a gzip tar of its contents at /srv/wiki-backups/wiki.tgz on the host.",
      look="docker volume ls; docker run --rm -v wiki-data:/data alpine ls /data",
      cause="No archive of the volume exists.",
      fix=("docker run --rm -v wiki-data:/data:ro -v /srv/wiki-backups:/backup alpine tar czf /backup/wiki.tgz -C /data .",),
      objective="Back up a named volume from a helper container",
      learn="Archiving volumes with tar",
      keep=(lambda s: _ok(len((rtm.find_volume(s, "wiki-data") or {"fs": {}})["fs"]) >= 3, "volume wiki-data was emptied or removed"),))


# 18
def _s_health(s):
    sh(s, "docker run -d --name gateway -p 9420:80 nginx:1.25")


def _c_health(s):
    c, _ = _cfg(s, "gateway")
    if not is_up(c):
        return False, "`gateway` must be running"
    hc = rtm.health_cfg(s, c)
    if not hc or "http://localhost" not in " ".join(hc.get("test") or []):
        return False, "`gateway` needs a health check that requests the page over HTTP on localhost"
    code, out = rtm.health_probe(s, c)
    return _ok(code == 0 and _http(s, 9420), f"the health command fails inside the container: {out}")


fault("healthcheck", "gateway has no health check", "security-healthchecks automation-logs",
      setup=_s_health, check=_c_health,
      task="`gateway` has a passing HTTP health check and serves port 9420",
      hint="docker rm -f gateway; run it with --health-cmd \"curl -f http://localhost/ || exit 1\" --health-interval 5s",
      symptom="The load balancer cannot tell whether `gateway` (nginx:1.25, port 9420) is healthy: the container reports no health status.",
      look="docker inspect -f '{{.State.Health}}' gateway",
      cause="No HEALTHCHECK is defined for `gateway`.",
      fix=("docker rm -f gateway", "docker run -d --name gateway -p 9420:80 --health-cmd \"curl -f http://localhost/ || exit 1\" --health-interval 5s nginx:1.25"),
      objective="Define a health check that exercises the service",
      learn="--health-cmd options")


# 19
def _s_push(s):
    app_image(s, "acme/exporter:1.0", "exporter.py", 9430)
    add_file(s, "registry-credentials.txt", f"registry: {REG}\nuser: deploy\ntoken: lab-push-token-7f3a")


def _c_push(s):
    img = rtm.find_image(s, "acme/exporter:1.0")
    ent = cli.registry(s)["repos"].get("acme/exporter", {}).get("1.4.0")
    return _ok(img is not None and ent is not None and ent["image_id"] == img["id"],
               f"{REG}/acme/exporter:1.4.0 is not in the registry (or is a different image)")


fault("push", "the exporter release is not in the registry", "backup-registry images-layers build-dockerfile",
      setup=_s_push, check=_c_push,
      task="The local image acme/exporter:1.0 is published as registry.local:5000/acme/exporter:1.4.0",
      hint="docker login, then docker tag acme/exporter:1.0 registry.local:5000/acme/exporter:1.4.0 and docker push it.",
      symptom="Release 1.4.0 of the exporter exists only locally as acme/exporter:1.0; deployments pull from registry.local:5000. Credentials are in registry-credentials.txt.",
      look="docker images acme/exporter; cat registry-credentials.txt",
      cause="The image was never tagged for and pushed to the private registry.",
      fix=(f"docker login -u deploy -p lab-push-token-7f3a {REG}", f"docker tag acme/exporter:1.0 {REG}/acme/exporter:1.4.0", f"docker push {REG}/acme/exporter:1.4.0"),
      objective="Publish a versioned image to a private registry",
      learn="Registry references, login, tag and push")


# 20
def _s_rollback(s):
    app_image(s, "acme/checkout:2.0", "checkout.py", 9440)
    app_image(s, "acme/checkout:2.1", "checkout_next.py", 9440, needs_env=["CHECKOUT_V2_KEY"])
    sh(s, "docker run -d --name checkout --restart unless-stopped -p 9440:9440 acme/checkout:2.1")


def _c_rollback(s):
    c, cfg = _cfg(s, "checkout")
    return _ok(is_up(c) and c["image"] == "acme/checkout:2.0" and cfg.get("restart") == "unless-stopped" and _http(s, 9440),
               "`checkout` must run image acme/checkout:2.0 with --restart unless-stopped and answer on 9440")


fault("rollback", "checkout is broken by release 2.1", "operate-compose images-layers backup-registry",
      setup=_s_rollback, check=_c_rollback,
      task="`checkout` is rolled back to acme/checkout:2.0 and answers on port 9440",
      hint="docker rm -f checkout, then run acme/checkout:2.0 with the same port and restart policy.",
      symptom="Since release 2.1 `checkout` (port 9440) keeps restarting. Roll back to the last good version and keep it restarting unless stopped.",
      look="docker ps -a; docker logs checkout; docker images acme/checkout",
      cause="Image 2.1 requires a setting that was never provisioned.",
      fix=("docker rm -f checkout", "docker run -d --name checkout --restart unless-stopped -p 9440:9440 acme/checkout:2.0"),
      objective="Roll a service back to a known good image tag",
      learn="Why immutable version tags matter")


# 21
SMTP = "lab-smtp-4cf1a9"


def _s_secret(s):
    app_image(s, "acme/notify:1.0", "notify.py", 9450, any_env=["SMTP_PASSWORD", "SMTP_PASSWORD_FILE"], file_env=["SMTP_PASSWORD_FILE"])
    _hostfile(s, "/srv/smtp", "smtp_password", SMTP)
    sh(s, f"docker run -d --name notify -p 9450:9450 -e SMTP_PASSWORD={SMTP} acme/notify:1.0")


def _c_secret(s):
    c, cfg = _cfg(s, "notify")
    if not is_up(c):
        return False, "`notify` must be running"
    if any(SMTP in e for e in rtm.env_list(s, c)):
        return False, "the password is still visible in `docker inspect notify`"
    m = _mount(cfg, "/run/secrets/smtp_password")
    return _ok(m is not None and m.get("ro") and m["source"] == "/srv/smtp/smtp_password"
               and "SMTP_PASSWORD_FILE=/run/secrets/smtp_password" in cfg.get("env", []) and _http(s, 9450),
               "mount /srv/smtp/smtp_password read-only at /run/secrets/smtp_password and set SMTP_PASSWORD_FILE to that path")


fault("secret", "notify leaks its SMTP password", "security-healthchecks",
      setup=_s_secret, check=_c_secret,
      task="`notify` reads its password from a read-only mounted file, not from the environment",
      hint="Recreate with -v /srv/smtp/smtp_password:/run/secrets/smtp_password:ro -e SMTP_PASSWORD_FILE=/run/secrets/smtp_password.",
      symptom="`docker inspect notify` (port 9450) shows the SMTP password. The secret also exists on the host as /srv/smtp/smtp_password, and the service accepts SMTP_PASSWORD_FILE.",
      look="docker inspect -f '{{.Config.Env}}' notify",
      cause="The secret was passed with -e.",
      fix=("docker rm -f notify", "docker run -d --name notify -p 9450:9450 -v /srv/smtp/smtp_password:/run/secrets/smtp_password:ro -e SMTP_PASSWORD_FILE=/run/secrets/smtp_password acme/notify:1.0"),
      objective="Deliver a secret as a mounted file",
      learn="Environment variables are visible to anyone with Docker access")


# 22
def _s_float(s):
    sh(s, "docker run -d --name proxy -p 9460:80 nginx:latest")


def _c_float(s):
    c, _ = _cfg(s, "proxy")
    return _ok(is_up(c) and c["image"] == "nginx:1.25" and _http(s, 9460), "`proxy` must run image nginx:1.25 (a pinned tag) on port 9460")


fault("floating", "proxy runs a floating tag", "images-layers build-dockerfile",
      setup=_s_float, check=_c_float,
      task="`proxy` runs the pinned image nginx:1.25 on port 9460",
      hint="docker pull nginx:1.25, then recreate proxy from it.",
      symptom="`proxy` (port 9460) was deployed from nginx:latest, so nobody can say which version runs. The approved release is 1.25.",
      look="docker ps --format '{{.Names}} {{.Image}}'",
      cause="The container uses the mutable `latest` tag.",
      fix=("docker pull nginx:1.25", "docker rm -f proxy", "docker run -d --name proxy -p 9460:80 nginx:1.25"),
      objective="Pin a deployment to a specific tag",
      learn="latest is only a default tag name")


# 23
def _s_rw(s):
    rtm.rt(s).setdefault("hostdirs", {})["/srv/appcfg"] = {"/": {"dir": True, "mode": "0755", "uid": 0, "gid": 0},
                                                          "/app.conf": {"dir": False, "mode": "0644", "uid": 0, "gid": 0, "content": "mode=live", "size": 9}}
    sh(s, "docker run -d --name collector -v /srv/appcfg:/etc/appcfg redis:7-alpine")


def _c_rw(s):
    c, cfg = _cfg(s, "collector")
    m = _mount(cfg, "/etc/appcfg")
    return _ok(is_up(c) and m is not None and m["type"] == "bind" and m["source"] == "/srv/appcfg" and bool(m.get("ro")),
               "`collector` must mount /srv/appcfg at /etc/appcfg read-only")


fault("rwmount", "collector can overwrite host configuration", "troubleshoot-volumes security-healthchecks",
      setup=_s_rw, check=_c_rw,
      task="`collector` mounts the host configuration directory read-only",
      hint="docker rm -f collector; docker run -d --name collector -v /srv/appcfg:/etc/appcfg:ro redis:7-alpine",
      symptom="`collector` (redis:7-alpine) has write access to the host directory /srv/appcfg, mounted at /etc/appcfg. It only reads it.",
      look="docker inspect -f '{{.Mounts}}' collector",
      cause="The bind mount was made without :ro.",
      fix=("docker rm -f collector", "docker run -d --name collector -v /srv/appcfg:/etc/appcfg:ro redis:7-alpine"),
      objective="Mount host configuration read-only",
      learn="The ro mount flag")


# 24
def _s_pause(s):
    sh(s, "docker run -d --name reporting --restart unless-stopped -p 9470:80 nginx:1.25")
    sh(s, "docker pause reporting")


def _c_pause(s):
    c, _ = _cfg(s, "reporting")
    return _ok(is_up(c) and not c["rtst"].get("paused") and _http(s, 9470), "`reporting` must be running (not paused) and answer on 9470")


fault("paused", "reporting is frozen", "observability-rootless automation-logs operate-compose",
      setup=_s_pause, check=_c_pause,
      task="`reporting` answers on port 9470 again",
      hint="docker unpause reporting",
      symptom="`reporting` (port 9470) shows as up, yet every request hangs.",
      look="docker ps (read the STATUS column)",
      cause="The container was left paused after a maintenance window.",
      fix=("docker unpause reporting",),
      objective="Tell a paused container from a running one",
      learn="pause and unpause")


# 25
def _s_prune(s):
    for i in (1, 2, 3):
        sh(s, f"docker run --name ci-job-{i} --label purpose=ci-job alpine true")
    sh(s, "docker run --name migration-2024 --label purpose=audit alpine true")


def _c_prune(s):
    left = [c["shortName"] for c in s.get("containers", []) if c["cfg"].get("labels", {}).get("purpose") == "ci-job"]
    return _ok(not left, "finished CI job containers are still there: " + ", ".join(left))


fault("prune", "finished CI containers pile up", "automation-logs images-layers backup-registry",
      setup=_s_prune, check=_c_prune,
      task="All stopped containers labelled purpose=ci-job are removed; the audit container stays",
      hint="docker container prune -f --filter label=purpose=ci-job",
      symptom="Dozens of finished CI containers (label purpose=ci-job) clutter the host. `migration-2024` is also stopped but must be kept as audit evidence.",
      look="docker ps -a --filter label=purpose=ci-job",
      cause="CI jobs were run without --rm.",
      fix=("docker container prune -f --filter label=purpose=ci-job",),
      objective="Prune by label without collateral damage",
      learn="Filtered prune",
      keep=(lambda s: _ok(ctr(s, "migration-2024") is not None, "`migration-2024` was removed: it is audit evidence"),))

# Dockerfile faults (the project has one Dockerfile, so these exclude each other)
SITE_DF = "FROM python:3.12-slim\nWORKDIR /app\nCOPY . .\nEXPOSE 9480\nCMD [\"python\", \"site.py\"]\n"


def _s_ctxleak(s):
    add_file(s, "Dockerfile", SITE_DF)
    add_file(s, "site.py", "# site (modelled application)\n")
    add_file(s, ".env", "DEPLOY_TOKEN=lab-fixture-do-not-ship")
    app_model(s, "site.py", name="site", listen=[9480], health_path="/", mem_mb=30)
    build_image(s, "acme/site:1.0")


def _c_ctxleak(s):
    img = rtm.find_image(s, "acme/site:1.1")
    if img is None:
        return False, "build the clean image as acme/site:1.1"
    patterns = [ln.strip() for ln in rtm.context_files(s).get(".dockerignore", {}).get("content", "").splitlines() if ln.strip()]
    return _ok("/app/.env" not in img["fs"] and "/app/site.py" in img["fs"] and rtm._ignored(".env", patterns),
               "acme/site:1.1 must contain site.py but not .env, and .dockerignore must exclude .env")


fault("contextleak", "the site image ships a secret file", "images-layers build-dockerfile security-healthchecks",
      setup=_s_ctxleak, check=_c_ctxleak,
      task="acme/site:1.1 is built from the project without the .env file",
      hint="Create .dockerignore containing .env (Files tab), then docker build -t acme/site:1.1 .",
      symptom="The image acme/site:1.0 built from the project folder contains /app/.env with a deploy token.",
      look="docker history acme/site:1.0; docker run --rm acme/site:1.0 ls -a /app",
      cause="COPY . . copies the whole build context and there is no .dockerignore.",
      fix=(("edit", ".dockerignore", ".env\n"), "docker build -t acme/site:1.1 ."),
      objective="Keep secrets out of the build context",
      learn=".dockerignore", slots=("dockerfile",))


def _s_imguser(s):
    add_file(s, "Dockerfile", "FROM python:3.12-slim\nWORKDIR /srv\nCOPY worker.py ./\nCMD [\"python\", \"worker.py\"]\n")
    add_file(s, "worker.py", "# worker (modelled application)\n")
    app_model(s, "worker.py", name="worker", listen=[], mem_mb=30)
    build_image(s, "acme/worker:1.0")


def _c_imguser(s):
    img = rtm.find_image(s, "acme/worker:1.1")
    user = (img or {}).get("cfg", {}).get("user", "")
    return _ok(img is not None and str(user).split(":")[0] not in ("", "root", "0"),
               "build acme/worker:1.1 whose image config declares a non-root USER")


fault("imageuser", "the worker image defaults to root", "build-dockerfile security-healthchecks images-layers",
      setup=_s_imguser, check=_c_imguser,
      task="acme/worker:1.1 declares a non-root default user",
      hint="Add `USER 10001` to the Dockerfile before CMD and build acme/worker:1.1.",
      symptom="The worker image acme/worker:1.0 (built from the project Dockerfile) starts as root unless the operator remembers --user.",
      look="docker inspect -f '{{.Config.User}}' acme/worker:1.0",
      cause="The Dockerfile has no USER instruction.",
      fix=(("edit", "Dockerfile", "FROM python:3.12-slim\nWORKDIR /srv\nCOPY worker.py ./\nUSER 10001\nCMD [\"python\", \"worker.py\"]\n"), "docker build -t acme/worker:1.1 ."),
      objective="Set a safe default user in the image",
      learn="The USER instruction", slots=("dockerfile",))


def _s_imghc(s):
    add_file(s, "Dockerfile", "FROM nginx:1.25\nEXPOSE 80\n")
    build_image(s, "acme/status:1.0")


def _c_imghc(s):
    img = rtm.find_image(s, "acme/status:1.1")
    hc = (img or {}).get("cfg", {}).get("healthcheck") or {}
    return _ok(img is not None and "http://localhost" in " ".join(hc.get("test") or []),
               "build acme/status:1.1 with a HEALTHCHECK that requests http://localhost/")


fault("imagehealth", "the status image has no built-in health check", "build-dockerfile security-healthchecks",
      setup=_s_imghc, check=_c_imghc,
      task="acme/status:1.1 carries its own HTTP HEALTHCHECK",
      hint="Add `HEALTHCHECK --interval=10s CMD curl -f http://localhost/ || exit 1` to the Dockerfile and build acme/status:1.1.",
      symptom="Every team that runs acme/status:1.0 forgets the health check; it belongs in the image built from the project Dockerfile.",
      look="docker inspect -f '{{.Config.Healthcheck}}' acme/status:1.0",
      cause="The Dockerfile has no HEALTHCHECK instruction.",
      fix=(("edit", "Dockerfile", "FROM nginx:1.25\nEXPOSE 80\nHEALTHCHECK --interval=10s CMD curl -f http://localhost/ || exit 1\n"), "docker build -t acme/status:1.1 ."),
      objective="Bake a health check into an image",
      learn="The HEALTHCHECK instruction", slots=("dockerfile",))

# Compose faults (one compose file per project)
STACK = "services:\n  queue:\n    image: redis:7-alpine\n{extra}  front:\n    image: nginx:1.25\n    ports:\n      - \"{port}:80\"\n"


def _s_cport(s):
    add_file(s, "docker-compose.yml", STACK.format(extra="", port="9491"))
    sh(s, "docker compose up -d")


def _c_cport(s):
    c, cfg = _cfg(s, "app-front-1")
    return _ok(is_up(c) and _port(cfg, 9490) is not None and _http(s, 9490) and is_up(ctr(s, "app-queue-1")),
               "the compose stack must serve `front` on port 9490 with `queue` still running")


fault("composeport", "the compose front end is on the wrong port", "operate-compose",
      setup=_s_cport, check=_c_cport,
      task="`docker compose` serves the front service on port 9490",
      hint="Change the published port in docker-compose.yml to 9490:80 and run docker compose up -d.",
      symptom="The compose stack in the project publishes its front end on the wrong port: the agreed address is http://localhost:9490.",
      look="docker compose ps; read docker-compose.yml",
      cause="docker-compose.yml publishes 9491 instead of 9490.",
      fix=(("edit", "docker-compose.yml", STACK.format(extra="", port="9490")), "docker compose up -d"),
      objective="Change a compose service and apply it",
      learn="compose up recreates only what changed", slots=("compose",))


def _s_crestart(s):
    add_file(s, "docker-compose.yml", STACK.format(extra="", port="9492"))
    sh(s, "docker compose up -d")


def _c_crestart(s):
    good = all(is_up(c) and cfg.get("restart") in ("always", "unless-stopped")
               for c, cfg in (_cfg(s, "app-front-1"), _cfg(s, "app-queue-1")))
    return _ok(good, "both compose services must be running with a restart policy of always or unless-stopped")


fault("composerestart", "the compose services do not restart", "operate-compose integration-resource-limits",
      setup=_s_crestart, check=_c_crestart,
      task="Both compose services are running with a restart policy, set in docker-compose.yml",
      hint="Add `restart: unless-stopped` under each service and run docker compose up -d.",
      symptom="Neither service of the compose stack (`queue`, `front`) comes back after a reboot.",
      look="docker compose ps; read docker-compose.yml",
      cause="The compose file sets no restart policy.",
      fix=(("edit", "docker-compose.yml", "services:\n  queue:\n    image: redis:7-alpine\n    restart: unless-stopped\n  front:\n    image: nginx:1.25\n    restart: unless-stopped\n    ports:\n      - \"9492:80\"\n"), "docker compose up -d"),
      objective="Declare restart behaviour in the compose file",
      learn="Compose service options", slots=("compose",))

BY_KEY = {f.key: f for f in FAULTS}


def _neighbour(s):
    c = ctr(s, "cache")
    return _ok(is_up(c), "the neighbouring `cache` container was stopped or removed: only the reported problems may be touched")


def chosen(slug):
    return [BY_KEY[k] for k in PLAN[slug]]


LIMITATIONS = ["A model of a Docker host, not a real daemon: applications are scripted behaviours and time is a logical clock."]


def _register(slug):
    faults = chosen(slug)

    def setup(state):
        sh(state, "docker run -d --name cache --restart unless-stopped redis:7-alpine")
        for f in faults:
            f.setup(state)
        finish_setup(state)

    LABS.register(slug, title=title_of("Docker", faults),
                  ticket=ticket_of(faults, "This Docker host needs attention."),
                  setup=setup, tasks=tasks_of(faults),
                  constraints=[_neighbour, *constraints_of(faults)], limitations=LIMITATIONS)


for _slug in PLAN:
    _register(_slug)


# academy series -> the faults that teach the topic in its name
TOPICS = {
    'images-layers': ('floating', 'contextleak', 'push'),
    'dockerfile': ('imageuser', 'imagehealth', 'contextleak', 'floating'),
    'compose': ('composeport', 'composerestart', 'env'),
    'volumes': ('persist', 'volowner', 'rwmount', 'backup'),
    'networks': ('dns', 'loopback', 'portmap', 'dbpublished'),
    'security': ('privileged', 'rootuser', 'readonly', 'secret'),
    'healthchecks': ('healthcheck', 'imagehealth'),
    'logs': ('logrotate',),
    'rootless': ('rootuser', 'imageuser', 'privileged'),
    'backup': ('backup', 'persist'),
    'registry': ('push', 'rollback'),
    'resource-limits': ('memcap', 'oom', 'cpu', 'pids'),
}
