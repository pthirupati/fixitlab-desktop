"""Operations labs: restart policies, unbounded logs, resource limits, disk clean-up, volume migration, rollback,
graceful stop, DNS and published-port exposure."""

from __future__ import annotations

import copy

from . import docker_cli as cli
from . import docker_daemon as dmn
from . import docker_rt as rtm
from .docker_labs import LABS, add_file, app_image, app_model, build_image, ctr, finish_setup, is_up, saw, sh


def _df(state: dict) -> list[tuple[str, str, int]]:
    return rtm.parse_dockerfile(rtm.context_files(state).get("Dockerfile", {}).get("content", ""))


def _images(state: dict, repo: str) -> list[dict]:
    return [i for i in state.get("images", []) if i["repository"] == repo and not i.get("dangling")]


def _hostdir(state: dict, path: str, files: dict[str, dict] | None = None, uid: int = 1000) -> None:
    table = {"/": {"dir": True, "mode": "0755", "uid": uid, "gid": uid}}
    for name, node in (files or {}).items():
        table["/" + name] = node
    rtm.rt(state).setdefault("hostdirs", {})[path] = table


def _http_ok(state: dict, port: int, path: str = "/") -> bool:
    res, status, _ = rtm.probe(state, None, "localhost", port, path)
    return res == "ok" and status == 200


# ── 1. restart policies and a daemon restart ────────────────────────────────

def _setup_restart(state: dict) -> None:
    app_image(state, "acme/queue:1.0", "queue.py", 5672)
    app_image(state, "acme/batch:1.0", "batch.py", 9100, needs_env=["BATCH_MODE"], env_values={"BATCH_MODE": ["incremental", "full"]})
    sh(state, "docker run -d --name db --restart unless-stopped -e POSTGRES_PASSWORD=lab-only-pw postgres:16")
    sh(state, "docker run -d --name queue -p 5672:5672 acme/queue:1.0")
    sh(state, "docker run -d --name batch --restart always -e BATCH_MODE=nightly acme/batch:1.0")
    finish_setup(state)
    rtm.advance(state, 30)


def _rp_diag(state):
    return (True, "") if saw(state, "logs", "inspect", target="batch") else (False, "look at the loop: docker ps (Restarting), docker logs batch, docker inspect -f '{{.RestartCount}}' batch")


def _rp_queue(state):
    c = ctr(state, "queue")
    if c is None or c["cfg"].get("restart") not in ("unless-stopped", "always"):
        return False, "`queue` has restart policy `no`: after a daemon restart or reboot it stays down. docker update --restart unless-stopped queue"
    return True, ""


def _rp_batch(state):
    c = ctr(state, "batch")
    if c is None:
        return False, "`batch` was removed: recreate it with the same name"
    env = rtm.effective_env(c)
    if env.get("BATCH_MODE") not in ("incremental", "full"):
        return False, f"BATCH_MODE={env.get('BATCH_MODE')!r} is not valid (docker logs batch lists the accepted values): recreate the container with a valid one"
    pol, mx = c["cfg"].get("restart"), c["cfg"].get("restart_max", 0)
    if pol != "on-failure" or not 1 <= mx <= 5:
        return False, "a crashing job should be retried a few times and then left stopped for an alert, not restarted for ever: --restart on-failure:5 (restart policy `always` loops)"
    if not is_up(c):
        return False, f"`batch` is {c['state']}: docker logs batch"
    return True, ""


def _rp_revived(state):
    if not (_rp_queue(state)[0] and _rp_batch(state)[0]):
        return False, "fix both policies first"
    if not dmn.ensure(state).get("restart_count"):
        return False, "prove it survives: sudo systemctl restart docker, then docker ps (live-restore is off, so only containers with a restart policy come back)"
    q = ctr(state, "queue")
    if not q["rtst"].get("revived") or not is_up(q):
        return False, "`queue` did not come back by itself after the daemon restart (its policy must have been set BEFORE the restart)"
    return True, ""


def _rp_stable(state):
    if not _rp_revived(state)[0]:
        return False, "restart the daemon and check the policies work first"
    for n in ("db", "queue", "batch"):
        if not is_up(ctr(state, n)):
            if n == "batch":
                return False, "`batch` is not running: a restart policy of on-failure does not bring a container back after a daemon restart (only always/unless-stopped do). Start it: docker start batch"
            return False, f"`{n}` is not running"
    if ctr(state, "batch")["rtst"].get("restarts", 0) > 5:
        return False, "`batch` is still crash-looping"
    return True, ""


LABS.register(
    "dock-restart-policy-daemon-restart",
    title="After a Docker Restart the Queue Is Down and the Batch Job Loops Forever",
    ticket=("Last night's `systemctl restart docker` left the `queue` container stopped, and `batch` has restarted hundreds of times because "
            "its BATCH_MODE is invalid and its policy is `always`. Make `queue` come back by itself, repair `batch` (valid mode, retried at most five times "
            "on failure, never forever), then PROVE it: restart the Docker daemon and confirm queue, db and batch are up. db is healthy: leave it alone."),
    setup=_setup_restart,
    tasks=[
        ("diagnose", "Read the crash loop", "docker ps shows batch as Restarting; docker logs batch says which BATCH_MODE values are accepted.", _rp_diag),
        ("queue", "`queue` has a restart policy", "docker update --restart unless-stopped queue (a policy can be changed on a running container).", _rp_queue),
        ("batch", "`batch` has a valid mode and `--restart on-failure:5`", "An existing container's env cannot change: docker rm -f batch; docker run -d --name batch --restart on-failure:5 -e BATCH_MODE=incremental acme/batch:1.0", _rp_batch),
        ("revived", "Restart the daemon: queue comes back by itself", "sudo systemctl restart docker, then docker ps. Containers with `always`/`unless-stopped` return; those without stay stopped.", _rp_revived),
        ("stable", "db, queue and batch are all up and batch is not looping", "docker start batch (on-failure policies are not restarted by the daemon); docker ps; docker inspect -f '{{.RestartCount}}' batch stays small.", _rp_stable),
    ],
    constraints=[lambda s: (True, "") if ctr(s, "db") and ctr(s, "db")["cfg"].get("restart") == "unless-stopped" and is_up(ctr(s, "db")) else (False, "`db` must keep running with its `unless-stopped` policy: it was not part of the problem")],
    limitations=["The daemon is a model: `systemctl restart docker` stops containers (live-restore is off) and restarts those whose policy asks for it; boot order and restart back-off timing are simplified.",
                 "An application that fails at start-up is a scripted model with a list of accepted BATCH_MODE values."],
)


# ── 2. container logs that fill the disk ────────────────────────────────────

def _setup_logs(state: dict) -> None:
    app_image(state, "acme/edge:3.0", "edge.py", 8443)
    sh(state, "docker volume create edge-cache")
    sh(state, "docker run -d --name edge --restart unless-stopped -p 8443:8443 -e UPSTREAM=api.internal:8443 -v edge-cache:/var/cache/edge acme/edge:3.0")
    sh(state, "docker run -d --name metrics -p 9101:9101 --restart unless-stopped acme/edge:3.0 sleep 100000")
    finish_setup(state)
    ctr(state, "edge")["rtst"]["log_bytes"] = int(38.5 * 1024 ** 3)   # months of access logs in one unrotated json file
    rtm.rt(state)["history"], rtm.rt(state)["evidence"] = [], []


def _lg_diag(state):
    return (True, "") if saw(state, "df", "du", "system-df") else (False, "find what fills the disk: df -h, then sudo du -sh /var/lib/docker/containers/*")


def _lg_bounded(state):
    c = ctr(state, "edge")
    if c is None:
        return False, "the `edge` container is gone: recreate it with the same name, port, env and volume"
    drv, opts = c["cfg"].get("log_driver", "json-file"), c["cfg"].get("log_opts") or {}
    if drv == "local":
        return True, ""
    if drv != "json-file" or not opts.get("max-size"):
        return False, "`edge` uses the json-file driver without max-size: the log file grows without limit (docker inspect -f '{{.HostConfig.LogConfig}}' edge)"
    size = rtm.parse_size_mb(opts["max-size"]) or 0
    if size > 100 or int(opts.get("max-file", 1)) < 2:
        return False, "choose a limit that keeps rotation: max-size of at most 100m and max-file of at least 2"
    return True, ""


def _lg_kept(state):
    if not _lg_bounded(state)[0]:
        return False, "bound the logs first"
    c = ctr(state, "edge")
    env = rtm.effective_env(c)
    if env.get("UPSTREAM") != "api.internal:8443":
        return False, "the UPSTREAM environment variable was lost when the container was recreated (docker inspect shows the original value: api.internal:8443)"
    if not any(m["type"] == "volume" and m["source"] == "edge-cache" and m["target"] == "/var/cache/edge" for m in c["cfg"].get("mounts", [])):
        return False, "the edge-cache volume must stay mounted at /var/cache/edge"
    if c["cfg"].get("restart") != "unless-stopped" or not any(int(p["host"]) == 8443 for p in c["cfg"].get("ports", [])):
        return False, "keep -p 8443:8443 and --restart unless-stopped"
    return True, ""


def _lg_disk(state):
    if not _lg_kept(state)[0]:
        return False, "recreate edge with the same configuration and bounded logs first"
    u = dmn.host_usage_gb(state)
    if u["pct"] >= 75:
        return False, f"the host disk is {u['pct']}% full: the old container's {u['logs']:.0f} GB log is only freed when that container is removed"
    return True, ""


def _lg_serving(state):
    if not _lg_disk(state)[0]:
        return False, "free the disk first"
    return (True, "") if is_up(ctr(state, "edge")) and _http_ok(state, 8443) else (False, "http://localhost:8443 does not answer")


LABS.register(
    "dock-logging-unbounded-disk",
    title="The Host Disk Is 93% Full: One Container's JSON Log Has No Limit",
    ticket=("Alerts say /var is at 93%. Find what is eating the disk, make sure it cannot happen again (bounded, rotated container logs) and free the space "
            "without losing anything the `edge` proxy needs: its cache volume, its UPSTREAM setting, port 8443 and restart policy. `metrics` is healthy "
            "and not involved."),
    setup=_setup_logs,
    tasks=[
        ("diagnose", "Find where the disk went", "df -h shows 93%; sudo du -sh /var/lib/docker/containers/*/*-json.log names the 38 GB file; docker system df does not include logs.", _lg_diag),
        ("bounded", "`edge` has a bounded, rotated log configuration", "Log options are fixed when a container is created: recreate it with --log-opt max-size=50m --log-opt max-file=3 (or --log-driver local).", _lg_bounded),
        ("kept", "The new container keeps its env, volume, port and restart policy", "docker inspect edge first and repeat: -e UPSTREAM=... -v edge-cache:/var/cache/edge -p 8443:8443 --restart unless-stopped.", _lg_kept),
        ("disk", "The disk is below 75%", "The 38 GB log lived in the old container's directory: removing that container (docker rm -f edge) deletes it. df -h confirms.", _lg_disk),
        ("serving", "`edge` answers on 8443", "curl localhost:8443", _lg_serving),
    ],
    constraints=[lambda s: (True, "") if is_up(ctr(s, "metrics")) else (False, "`metrics` was stopped or removed: it is not part of this incident")],
    limitations=["Host disk usage is modelled as other files + images + volumes + container logs + build cache; log growth is a per-container figure, truncated by max-size x max-file.",
                 "docker system df does not count container logs, as on a real host; the files under /var/lib/docker/containers need sudo."],
)


# ── 3. resource limits: a noisy neighbour ───────────────────────────────────

def _setup_limits(state: dict) -> None:
    app_image(state, "acme/exporter:1.0", "exporter.py", 9200, cpu_pct=380.0, mem_mb=300)
    app_image(state, "acme/storefront:7.0", "storefront.py", 8097, cpu_pct=35.0, mem_mb=60)
    sh(state, "docker run -d --name api -p 8097:8097 --restart unless-stopped acme/storefront:7.0")
    sh(state, "docker run -d --name batch -p 9200:9200 --restart unless-stopped acme/exporter:1.0")
    finish_setup(state)


def _lm_diag(state):
    return (True, "") if saw(state, "stats") else (False, "see who uses the CPU: docker stats --no-stream")


def _lm_cpu(state):
    b = ctr(state, "batch")
    if b is None:
        return False, "`batch` was removed: it must keep running, just not take the whole host"
    cpus = float(b["cfg"].get("cpus") or 0)
    if not 0 < cpus <= 1.0:
        return False, f"`batch` has no CPU limit (cpus={cpus or 'none'}) and takes {b['cpuPercent']}% of a 2-CPU host: docker update --cpus 1 batch"
    return True, ""


def _lm_mem(state):
    if not _lm_cpu(state)[0]:
        return False, "limit the CPU first"
    b = ctr(state, "batch")
    lim = b["cfg"].get("memory_mb") or 0
    if not lim:
        return False, "`batch` also has no memory limit: one leak would take down the host. docker update --memory 512m --memory-swap 512m batch"
    if lim > 1024:
        return False, f"a {lim:.0f} MB limit is not much of a limit: it uses about 300 MB, choose at most 1g"
    if b["rtst"].get("oom") or not is_up(b):
        return False, "`batch` was OOM-killed: the limit is below its 300 MB working set"
    return True, ""


def _lm_host(state):
    if not _lm_mem(state)[0]:
        return False, "set both limits first"
    total = sum(c["cpuPercent"] for c in state.get("containers", []) if c["state"] == "running")
    if total > 190:
        return False, f"the host is still saturated: containers use {total:.0f}% of 200%"
    return True, ""


def _lm_cgroup(state):
    if not _lm_host(state)[0]:
        return False, "relieve the host first"
    if not saw(state, "exec", target="batch"):
        return False, "verify the limit from inside: docker exec batch cat /sys/fs/cgroup/cpu.max (expects 100000 100000)"
    return True, ""


LABS.register(
    "dock-cpu-memory-limits-noisy-neighbor",
    title="The Storefront Is Slow: batch Takes Every CPU on the Host",
    ticket=("The storefront API is slow whenever the `batch` exporter runs. `batch` must keep running (finance needs it) but may use at most one CPU "
            "and 512 MB-1 GB of memory (its working set is about 300 MB). Apply limits to the running container without recreating it, "
            "and verify them from inside the container."),
    setup=_setup_limits,
    tasks=[
        ("diagnose", "Find the noisy container", "docker stats --no-stream: batch at 200% (the whole 2-CPU host).", _lm_diag),
        ("cpu", "`batch` is limited to one CPU", "docker update --cpus 1 batch", _lm_cpu),
        ("memory", "`batch` has a memory limit above its working set and at most 1 GB", "docker update --memory 512m --memory-swap 512m batch (a limit under 300 MB would get it OOM-killed).", _lm_mem),
        ("host", "The host is no longer saturated", "docker stats --no-stream: batch 100% + api 35% is well under 200%.", _lm_host),
        ("verify", "The limits are visible from inside the container", "docker exec batch cat /sys/fs/cgroup/cpu.max (100000 100000) and /sys/fs/cgroup/memory.max (536870912).", _lm_cgroup),
    ],
    constraints=[lambda s: (True, "") if is_up(ctr(s, "api")) and is_up(ctr(s, "batch")) else (False, "both `api` and `batch` must stay running")],
    limitations=["CPU use is a modelled demand per application (batch 380%, api 35%) capped by --cpus or the host's two CPUs; there is no scheduler, so latency is inferred from saturation.",
                 "docker update on a running container applies new limits; a memory limit below the working set kills it with exit 137 (OOMKilled)."],
)


# ── 4. reclaim disk without deleting what matters ───────────────────────────

def _clone_image(state: dict, src: dict, repo: str, tag: str, size_mb: int, dangling: bool = False, seed: str = "") -> dict:
    row = copy.deepcopy(src)
    row["id"] = "sha256:" + rtm._h("clone", repo, tag, seed or tag)
    row.update(repository="<none>" if dangling else repo, tag="<none>" if dangling else tag, repoTag="<none>:<none>" if dangling else f"{repo}:{tag}",
               dangling=dangling, sizeMb=size_mb)
    row["built"] = True
    state["images"].append(row)
    return row


def _setup_prune(state: dict) -> None:
    add_file(state, "Dockerfile", "FROM python:3.12-slim\nWORKDIR /srv\nCOPY web.py ./\nEXPOSE 8098\nCMD [\"python\", \"web.py\"]\n")
    add_file(state, "web.py", "# web (modelled application)\n")
    app_model(state, "web.py", name="web", listen=[8098], health_path="/", mem_mb=40)
    cur = build_image(state, "acme/web:1.5")
    cur["sizeMb"] = 400
    sh(state, "docker run -d --name web -p 8098:8098 --restart unless-stopped acme/web:1.5")
    sh(state, "docker volume create pgdata")
    sh(state, "docker run -d --name db --restart unless-stopped -e POSTGRES_PASSWORD=lab-only-pw -v pgdata:/var/lib/postgresql/data postgres:16")
    for tag in ("1.4", "1.3", "1.2", "1.1", "1.0"):
        _clone_image(state, cur, "acme/web", tag, 400)
    for k in range(3):
        _clone_image(state, cur, "acme/web", f"dangling-{k}", 400, dangling=True, seed=f"d{k}")
    big = rtm.image_from_hub(state, "python", "3.12")
    state["images"].append(big)
    for name in ("migrate-0801", "migrate-0815", "migrate-0829", "migrate-0912"):
        sh(state, f"docker run --name {name} acme/web:1.0 true")
        c = ctr(state, name)
        if c:
            c["rtst"]["writable_mb"] = 500
    for name, mb, labels in (("ledger-archive", 6144, {"keep": "true", "owner": "finance"}), ("tmp-import-1", 3072, {}), ("tmp-import-2", 3072, {})):
        sh(state, f"docker volume create {name}")
        v = rtm.find_volume(state, name)
        v["sizeMb"], v["labels"] = mb, labels
        v["fs"]["/export.csv"] = {"dir": False, "mode": "0644", "uid": 0, "gid": 0, "content": "id,amount\n1,100\n", "size": 16}
    state["volumes"].append({**rtm.new_volume(state, "f" * 64), "sizeMb": 1024})
    state["volumes"].append({**rtm.new_volume(state, "e" * 64), "sizeMb": 1024})
    rtm.find_volume(state, "pgdata")["sizeMb"] = 2048
    finish_setup(state)
    dmn.disk(state)["build_cache_gb"] = 14.0
    dmn.disk(state)["other_used_gb"] = 8.0
    rtm.rt(state)["history"], rtm.rt(state)["evidence"] = [], []


def _pr_diag(state):
    return (True, "") if saw(state, "system-df") else (False, "measure first: docker system df (and df -h)")


def _pr_garbage(state):
    stopped = [c["shortName"] for c in state.get("containers", []) if c["state"] in ("exited", "created")]
    dangling = [i for i in state.get("images", []) if i.get("dangling")]
    if stopped:
        return False, "stopped containers still hold their writable layers: " + ", ".join(stopped) + " (docker container prune)"
    if dangling:
        return False, f"{len(dangling)} dangling images remain (docker image prune)"
    return True, ""


def _pr_cache(state):
    if not _pr_garbage(state)[0]:
        return False, "remove stopped containers and dangling images first"
    if dmn.disk(state).get("build_cache_gb", 0) > 0.5:
        return False, "the build cache still holds about 14 GB (docker builder prune)"
    return True, ""


def _pr_volumes(state):
    if not _pr_cache(state)[0]:
        return False, "prune the build cache first"
    names = {v["name"] for v in state.get("volumes", [])}
    junk = [n for n in names if n.startswith("tmp-import") or (len(n) == 64 and set(n) <= set("0123456789abcdef"))]
    if junk:
        return False, "unused volumes remain: " + ", ".join(sorted(x[:12] for x in junk))
    return True, ""


def _pr_disk(state):
    if not _pr_volumes(state)[0]:
        return False, "remove the unused volumes first"
    u = dmn.host_usage_gb(state)
    if u["pct"] >= 60:
        return False, f"the disk is still {u['pct']}% full: unused images (docker image ls) can go too, except the release kept for rollback"
    return True, ""


def _pr_protected(state):
    if rtm.find_volume(state, "ledger-archive") is None:
        return False, "the `ledger-archive` volume is gone: it is labelled keep=true (finance's data) and must survive clean-ups"
    if "/export.csv" not in rtm.find_volume(state, "ledger-archive")["fs"]:
        return False, "ledger-archive lost its data"
    if rtm.find_image(state, "acme/web:1.4") is None:
        return False, "acme/web:1.4 is the rollback release and was removed: keep it"
    for n in ("web", "db"):
        if not is_up(ctr(state, n)):
            return False, f"`{n}` is not running"
    if rtm.find_volume(state, "pgdata") is None:
        return False, "the database volume pgdata is gone"
    return True, ""


LABS.register(
    "dock-prune-reclaim-disk",
    title="Disk at 89%: Reclaim Space Without Deleting Finance's Archive",
    ticket=("The Docker host is at 89% disk. Reclaim space until it is under 60%, safely: stopped migration containers, dangling images, build cache, "
            "unused volumes and old images may all go. Two things must survive: the volume `ledger-archive` (not mounted by any container but labelled "
            "keep=true, finance's data) and the image `acme/web:1.4`, the rollback release. A blanket `docker system prune -a --volumes` would delete both."),
    setup=_setup_prune,
    tasks=[
        ("diagnose", "Measure what is reclaimable", "docker system df shows images, containers, volumes and build cache with RECLAIMABLE; docker system df -v lists each volume.", _pr_diag),
        ("garbage", "No stopped containers and no dangling images", "docker container prune -f; docker image prune -f", _pr_garbage),
        ("cache", "The build cache is empty", "docker builder prune -f", _pr_cache),
        ("volumes", "The unused scratch volumes (tmp-import-*, anonymous) are gone, ledger-archive stays",
         "docker volume prune -f removes anonymous volumes only. Named ones: docker volume rm tmp-import-1 tmp-import-2, or docker volume prune -a -f --filter 'label!=keep'.", _pr_volumes),
        ("disk", "The disk is under 60%", "Old unused releases can go: docker rmi acme/web:1.0 ... but keep 1.4 and the running 1.5. df -h confirms.", _pr_disk),
    ],
    constraints=[_pr_protected],
    limitations=["Disk use is modelled (other files + images + volumes + writable layers + build cache); reclaimed space is what the removed objects occupied.",
                 "docker volume prune removes anonymous volumes unless -a is given; --filter label=/label!= is supported for volumes, images and containers."],
)


# ── 5. volume migration through a tar backup ────────────────────────────────

def _setup_backup(state: dict) -> None:
    sh(state, "docker volume create pgdata")
    v = rtm.find_volume(state, "pgdata")
    v["populated"] = True
    for path, content in (("/PG_VERSION", "16"), ("/base/1/1259", "pg_class page"), ("/base/1/2619", "pg_statistic page"), ("/pg_wal/000000010000000000000001", "wal segment"),
                          ("/postgresql.conf", "listen_addresses = '*'")):
        parent = path.rsplit("/", 1)[0]
        cur = ""
        for seg in [s for s in parent.split("/") if s]:
            cur += "/" + seg
            v["fs"].setdefault(cur, {"dir": True, "mode": "0700", "uid": 999, "gid": 999})
        v["fs"][path] = {"dir": False, "mode": "0600", "uid": 999, "gid": 999, "content": content, "size": len(content)}
    v["fs"]["/"] = {"dir": True, "mode": "0700", "uid": 999, "gid": 999}
    v["sizeMb"] = 512
    sh(state, "docker run -d --name db --restart unless-stopped -p 5432:5432 -e POSTGRES_PASSWORD=lab-only-pw -v pgdata:/var/lib/postgresql/data postgres:16")
    _hostdir(state, "/srv/backups")
    finish_setup(state)


def _bk_diag(state):
    return (True, "") if saw(state, "inspect", "inspect-volume") else (False, "know what you are moving: docker volume inspect pgdata, docker inspect db")


def _bk_archive(state):
    node = (rtm.rt(state).get("hostdirs", {}).get("/srv/backups") or {}).get("/pgdata.tgz")
    if node is None:
        return False, "no backup archive yet. Stop the database, then: docker run --rm -v pgdata:/data:ro -v /srv/backups:/backup alpine tar czf /backup/pgdata.tgz -C /data ."
    if not str(node.get("content", "")).startswith("FIXITLAB-TAR"):
        return False, "/srv/backups/pgdata.tgz is not a tar archive"
    import json
    members = json.loads(node["content"].split("\n", 1)[1])
    if "PG_VERSION" not in members or not any(k.startswith("base/") for k in members):
        return False, "the archive is missing database files (PG_VERSION, base/...): was it created with -C /data . ?"
    return True, ""


def _bk_restored(state):
    if not _bk_archive(state)[0]:
        return False, "create the backup archive first"
    v = rtm.find_volume(state, "pgdata-v2")
    if v is None:
        return False, "create and fill the new volume: docker run --rm -v pgdata-v2:/data -v /srv/backups:/backup alpine tar xzf /backup/pgdata.tgz -C /data"
    old = rtm.find_volume(state, "pgdata")
    missing = [k for k in (old or {"fs": {}})["fs"] if k not in v["fs"]]
    if missing:
        return False, "pgdata-v2 is missing files from pgdata: " + ", ".join(sorted(missing)[:3])
    wrong = [k for k, n in v["fs"].items() if k != "/" and n["uid"] != 999]
    if wrong:
        return False, f"files in pgdata-v2 are owned by root, not by postgres (uid 999): {wrong[0]}. Extract as root with tar xzf (owners are kept) and do not chown to another user"
    return True, ""


def _bk_running(state):
    if not _bk_restored(state)[0]:
        return False, "restore the data into pgdata-v2 first"
    c = ctr(state, "db")
    if not is_up(c):
        return False, "`db` is not running: docker rm -f db; docker run -d --name db ... -v pgdata-v2:/var/lib/postgresql/data postgres:16"
    srcs = [m["source"] for m in c["cfg"].get("mounts", []) if m["target"] == "/var/lib/postgresql/data"]
    if srcs != ["pgdata-v2"]:
        return False, f"`db` mounts {srcs or 'nothing'} at the data directory: it must use pgdata-v2"
    if not any(int(p["host"]) == 5432 for p in c["cfg"].get("ports", [])) or "POSTGRES_PASSWORD=lab-only-pw" not in c["cfg"].get("env", []):
        return False, "keep -p 5432:5432 and the POSTGRES_PASSWORD from the original command"
    return True, ""


def _bk_old(state):
    if not _bk_running(state)[0]:
        return False, "run db on the new volume first"
    old = rtm.find_volume(state, "pgdata")
    if old is None or "/PG_VERSION" not in old["fs"]:
        return False, "the old volume `pgdata` must stay until the migration is verified (rollback): it was removed or emptied"
    return True, ""


def _bk_visible(state):
    if not _bk_old(state)[0]:
        return False, "keep the old volume until you have verified the new one"
    c = ctr(state, "db")
    node, _, _, _ = rtm.fs_get(state, c, "/var/lib/postgresql/data/PG_VERSION", "/")
    if node is None or node.get("content") != "16":
        return False, "db cannot read PG_VERSION through its data directory"
    return True, ""


LABS.register(
    "dock-volume-backup-restore",
    title="Move the Database to a New Volume With a Tar Backup, Losing Nothing",
    ticket=("The naming standard changed: the database volume must be `pgdata-v2`. Migrate it: stop `db`, back the data up to /srv/backups/pgdata.tgz "
            "with a throw-away helper container, restore it into the new volume with ownership intact (postgres is uid 999), run `db` from the new "
            "volume with its original port and password, and leave the old `pgdata` volume in place until the migration is verified."),
    setup=_setup_backup,
    tasks=[
        ("diagnose", "Inspect what you are moving", "docker volume inspect pgdata; docker inspect -f '{{json .Mounts}}' db.", _bk_diag),
        ("archive", "A tar archive of the data exists in /srv/backups", "docker stop db; docker run --rm -v pgdata:/data:ro -v /srv/backups:/backup alpine tar czf /backup/pgdata.tgz -C /data .", _bk_archive),
        ("restored", "pgdata-v2 holds every file with its original owner", "docker run --rm -v pgdata-v2:/data -v /srv/backups:/backup alpine tar xzf /backup/pgdata.tgz -C /data (as root, tar keeps uid 999).", _bk_restored),
        ("running", "`db` runs from pgdata-v2 with its original port and password", "docker rm -f db; docker run -d --name db --restart unless-stopped -p 5432:5432 -e POSTGRES_PASSWORD=lab-only-pw -v pgdata-v2:/var/lib/postgresql/data postgres:16", _bk_running),
        ("old-kept", "The old pgdata volume is untouched", "Do not docker volume rm pgdata yet: it is your rollback.", _bk_old),
        ("visible", "db sees its data in the new volume", "docker exec db ls /var/lib/postgresql/data lists PG_VERSION, base, pg_wal.", _bk_visible),
    ],
    constraints=[],
    limitations=["tar inside the helper container is modelled for create/extract/list with -C and ownership preserved when run as root; compression is notional.",
                 "The database is a scripted model: consistency of a hot copy is not simulated, so stopping db first is a practice point, not a graded one."],
)


# ── 6. roll back a bad release, same runtime configuration ──────────────────

def _setup_rollback(state: dict) -> None:
    app_image(state, "acme/orders:2.0", "orders.py", 8094, connects=[{"host": "db", "port": 5432}])
    app_image(state, "acme/orders:2.1", "orders.py", 8094, needs_env=["FEATURE_FLAGS_URL"], env_msg="FATAL: FEATURE_FLAGS_URL is required by release 2.1 (new feature-flag client)")
    sh(state, "docker network create backend")
    sh(state, "docker volume create orders-data")
    sh(state, "docker run -d --name db --network backend --restart unless-stopped -e POSTGRES_PASSWORD=lab-only-pw postgres:16")
    sh(state, "docker run -d --name orders --network backend -p 8094:8094 -e DB_HOST=db -e LOG_LEVEL=info -v orders-data:/var/lib/orders "
              "--restart unless-stopped --memory 256m -l tier=app acme/orders:2.1")
    v = rtm.find_volume(state, "orders-data")
    v["fs"]["/orders.log"] = {"dir": False, "mode": "0644", "uid": 0, "gid": 0, "content": "order 1\norder 2\norder 3", "size": 21}
    finish_setup(state)


def _rb_diag(state):
    return (True, "") if saw(state, "logs", "inspect", target="orders") else (False, "read why 2.1 fails and record the configuration to repeat: docker logs orders, docker inspect orders")


def _rb_image(state):
    c = ctr(state, "orders")
    if c is None or c["image"] != "acme/orders:2.0":
        return False, "roll back to the previous release: `orders` must run acme/orders:2.0"
    if not is_up(c):
        return False, f"`orders` is {c['state']}: docker logs orders"
    return True, ""


def _rb_config(state):
    if not _rb_image(state)[0]:
        return False, "run release 2.0 first"
    c = ctr(state, "orders")
    cfg = c["cfg"]
    env = rtm.effective_env(c)
    if env.get("DB_HOST") != "db" or env.get("LOG_LEVEL") != "info":
        return False, "the environment of release 2.1 was not repeated (DB_HOST=db, LOG_LEVEL=info): docker inspect -f '{{.Config.Env}}' shows the originals if you kept a copy"
    if "backend" not in rtm.nets_of(c):
        return False, "`orders` must be on the `backend` network (it reaches the database by name)"
    if not any(m["source"] == "orders-data" and m["target"] == "/var/lib/orders" for m in cfg.get("mounts", [])):
        return False, "the orders-data volume must stay mounted at /var/lib/orders"
    if not any(int(p["host"]) == 8094 for p in cfg.get("ports", [])):
        return False, "publish 8094:8094 as before"
    if cfg.get("restart") != "unless-stopped" or cfg.get("memory_mb") != 256 or cfg.get("labels", {}).get("tier") != "app":
        return False, "restart policy (unless-stopped), memory limit (256m) and label tier=app were part of the original container: repeat them"
    return True, ""


def _rb_data(state):
    if not _rb_config(state)[0]:
        return False, "repeat the original configuration first"
    v = rtm.find_volume(state, "orders-data")
    if v is None or v["fs"].get("/orders.log", {}).get("content") != "order 1\norder 2\norder 3":
        return False, "the orders data in the volume was lost or changed"
    return True, ""


def _rb_serving(state):
    if not _rb_data(state)[0]:
        return False, "keep the data intact first"
    return (True, "") if _http_ok(state, 8094, "/health") else (False, "http://localhost:8094/health does not answer")


LABS.register(
    "dock-rollback-bad-release",
    title="Release 2.1 Crash-Loops: Roll Back to 2.0 With the Exact Same Runtime Settings",
    ticket=("`acme/orders:2.1` was rolled out and the container exits at start (a new mandatory setting). Roll back to `acme/orders:2.0` NOW. A container's "
            "image cannot be changed in place, so it must be recreated: carry over every runtime setting of the current container (environment, network, "
            "volume, published port, restart policy, memory limit, label), keep the orders data, and bring it up on 8094."),
    setup=_setup_rollback,
    tasks=[
        ("diagnose", "Read the failure and record the configuration", "docker logs orders shows the missing FEATURE_FLAGS_URL; docker inspect orders lists env, mounts, ports, network, restart policy and memory.", _rb_diag),
        ("image", "`orders` runs acme/orders:2.0", "docker rm -f orders, then docker run again with the same options but acme/orders:2.0.", _rb_image),
        ("config", "Every runtime setting of the old container is repeated", "-e DB_HOST=db -e LOG_LEVEL=info --network backend -p 8094:8094 -v orders-data:/var/lib/orders --restart unless-stopped --memory 256m -l tier=app", _rb_config),
        ("data", "The orders data is intact", "Reuse the named volume orders-data: never docker volume rm it.", _rb_data),
        ("serving", "http://localhost:8094/health answers", "curl http://localhost:8094/health", _rb_serving),
    ],
    constraints=[lambda s: (True, "") if is_up(ctr(s, "db")) else (False, "the `db` container must keep running")],
    limitations=["There is no `docker rollout`: rollback is recreate-with-the-same-options, which is what orchestrators automate.",
                 "The applications are scripted models: 2.1 requires FEATURE_FLAGS_URL, 2.0 only needs the database reachable by name."],
)


# ── 7. graceful stop: shell-form CMD swallows SIGTERM ───────────────────────

SHELL_DF = """FROM python:3.12-slim
WORKDIR /srv
COPY worker.py ./
EXPOSE 8099
CMD python worker.py
"""


def _setup_stop(state: dict) -> None:
    add_file(state, "Dockerfile", SHELL_DF)
    add_file(state, "worker.py", "# job worker (modelled application)\n")
    app_model(state, "worker.py", name="worker", listen=[8099], health_path="/", mem_mb=30)
    build_image(state, "acme/worker:1.0")
    sh(state, "docker run -d --name worker -p 8099:8099 acme/worker:1.0")
    finish_setup(state)


def _st_diag(state):
    c = ctr(state, "worker")
    if (c and c["rtst"].get("last_stop", {}).get("code") == 137) or saw(state, "history", "inspect", target="worker") or saw(state, "inspect-image"):
        return True, ""
    return False, "measure it: time docker stop worker (10 seconds), docker inspect -f '{{.State.ExitCode}}' worker is 137; docker inspect -f '{{.Path}} {{.Args}}' worker shows /bin/sh -c"


def _st_dockerfile(state):
    for w, r, _ in _df(state):
        if w in ("CMD", "ENTRYPOINT") and not r.lstrip().startswith("["):
            return False, f"{w} {r} is in shell form: Docker runs it as /bin/sh -c, and the shell does not forward SIGTERM to python. Use the exec form: {w} [\"python\", \"worker.py\"]"
    return True, ""


def _st_image(state):
    if not _st_dockerfile(state)[0]:
        return False, "switch the Dockerfile to exec form first"
    for i in _images(state, "acme/worker"):
        if i["tag"] != "1.0" and not i["cfg"].get("cmd_shell") and not i["cfg"].get("entrypoint_shell"):
            return True, ""
    return False, "rebuild: docker build -t acme/worker:1.1 ."


def _st_running(state):
    if not _st_image(state)[0]:
        return False, "build the corrected image first"
    c = ctr(state, "worker")
    if c is None or c["image"] == "acme/worker:1.0":
        return False, "recreate the container from the new image: docker rm -f worker; docker run -d --name worker -p 8099:8099 acme/worker:1.1"
    argv = rtm.argv_for(state, c)
    if argv[:2] == ["/bin/sh", "-c"]:
        return False, "the container still starts through /bin/sh -c"
    return (True, "") if is_up(c) else (False, "`worker` is not running")


def _st_graceful(state):
    if not _st_running(state)[0]:
        return False, "run the corrected image first"
    c = ctr(state, "worker")
    ls = c["rtst"].get("last_stop")
    if not ls:
        return False, "prove it: docker stop worker should return at once and docker inspect -f '{{.State.ExitCode}}' worker should say 0; then docker start worker"
    if ls["code"] != 0 or ls["waited"] > 1:
        return False, f"the last stop ended with exit {ls['code']} after {ls['waited']} s: it is still ignoring SIGTERM"
    return True, ""


def _st_back(state):
    if not _st_graceful(state)[0]:
        return False, "stop it gracefully first"
    if not is_up(ctr(state, "worker")):
        return False, "start the worker again: docker start worker"
    return (True, "") if _http_ok(state, 8099) else (False, "http://localhost:8099 does not answer")


LABS.register(
    "dock-stop-sigterm-shell-form",
    title="docker stop Takes 10 Seconds and Ends With Exit Code 137",
    ticket=("Rolling deploys of `worker` are slow: `docker stop worker` hangs for ten seconds and the container exits with 137 (killed), losing in-flight jobs. "
            "Find out why the process never sees SIGTERM, fix the image, replace the container, and prove that a stop is now immediate and clean "
            "(exit code 0). Leave the worker running when you are done."),
    setup=_setup_stop,
    tasks=[
        ("diagnose", "Confirm the symptom and find the shell wrapper", "docker stop worker (10 s, exit 137); docker inspect -f '{{.Path}} {{.Args}}' worker shows /bin/sh -c python worker.py.", _st_diag),
        ("dockerfile", "CMD is in exec form", "CMD [\"python\", \"worker.py\"] instead of CMD python worker.py.", _st_dockerfile),
        ("image", "A rebuilt image has no shell wrapper", "docker build -t acme/worker:1.1 .", _st_image),
        ("running", "`worker` runs from it", "docker rm -f worker; docker run -d --name worker -p 8099:8099 acme/worker:1.1", _st_running),
        ("graceful", "A stop is immediate and exits 0", "docker stop worker returns at once; docker inspect -f '{{.State.ExitCode}}' worker prints 0.", _st_graceful),
        ("back", "The worker is started again and answers", "docker start worker; curl localhost:8099", _st_back),
    ],
    constraints=[],
    limitations=["Signal delivery is modelled for PID 1: a /bin/sh -c wrapper (or an application marked as ignoring SIGTERM) does not forward it, so `docker stop` waits the stop timeout and ends with 137; exec form (or --init) stops cleanly.",
                 "Application-level graceful shutdown (draining connections) is not simulated."],
)


# ── 8. an internal hostname that only the corporate DNS knows ───────────────

def _setup_dns(state: dict) -> None:
    r = rtm.rt(state)
    r["dns_zones"] = {"10.0.0.2": {"ledger.corp.internal": "10.20.30.40"}}
    r["external_hosts"] = {"10.20.30.40": {"ports": {"8443": {"banner": "ledger ok"}}}}
    app_image(state, "acme/reports:2.2", "reports.py", 8095, connects=[{"host": "ledger.corp.internal", "port": 8443}])
    sh(state, "docker network create backend")
    sh(state, "docker run -d --name reports --network backend -p 8095:8095 -e REPORT_TZ=Europe/Berlin acme/reports:2.2")
    finish_setup(state)


def _dn_diag(state):
    return (True, "") if saw(state, "logs", "inspect", target="reports") or saw(state, "exec", target="reports") else (False, "read the failure: docker logs reports; compare the host's name resolution with the container's (cat /etc/resolv.conf inside it)")


def _dn_cfg(state):
    c = ctr(state, "reports")
    if c is None or "10.0.0.2" not in (c["cfg"].get("dns") or []):
        return False, "the corporate DNS server 10.0.0.2 knows *.corp.internal: give the container --dns 10.0.0.2"
    if any(h.startswith("ledger.corp.internal:") for h in c["cfg"].get("extra_hosts") or []):
        return False, "a hard-coded --add-host breaks the day the address changes: use the DNS server (--dns 10.0.0.2) as the ticket asks"
    return True, ""


def _dn_running(state):
    if not _dn_cfg(state)[0]:
        return False, "point the container at the corporate DNS first"
    c = ctr(state, "reports")
    if not is_up(c):
        return False, f"`reports` is {c['state']}: docker logs reports"
    return True, ""


def _dn_kept(state):
    if not _dn_running(state)[0]:
        return False, "run it first"
    c = ctr(state, "reports")
    if "backend" not in rtm.nets_of(c) or "REPORT_TZ=Europe/Berlin" not in c["cfg"].get("env", []) or not any(int(p["host"]) == 8095 for p in c["cfg"].get("ports", [])):
        return False, "keep the original network (backend), REPORT_TZ=Europe/Berlin and -p 8095:8095"
    return True, ""


def _dn_resolves(state):
    if not _dn_kept(state)[0]:
        return False, "restore the original settings first"
    c = ctr(state, "reports")
    res = rtm.resolve_host(state, c, "ledger.corp.internal")
    if res is None:
        return False, "ledger.corp.internal still does not resolve inside the container"
    return (True, "") if _http_ok(state, 8095) else (False, "http://localhost:8095 does not answer")


LABS.register(
    "dock-dns-internal-hostname",
    title="reports Cannot Resolve ledger.corp.internal From Inside the Container",
    ticket=("The reports service exits at start: it cannot resolve `ledger.corp.internal`, an internal name the corporate DNS (10.0.0.2) serves. "
            "The same name resolves on the host. Make the container use the corporate DNS (a DNS server, not a hard-coded hosts entry, because the address changes), "
            "keeping its network, timezone setting and port."),
    setup=_setup_dns,
    tasks=[
        ("diagnose", "Compare name resolution on the host and in the container", "docker logs reports; docker exec reports cat /etc/resolv.conf shows the embedded DNS 127.0.0.11 forwarding to the host's resolver, which does not know corp.internal.", _dn_diag),
        ("dns", "The container is given --dns 10.0.0.2 (no --add-host)", "docker rm -f reports; docker run -d --name reports --dns 10.0.0.2 ...", _dn_cfg),
        ("running", "`reports` is running", "docker ps; docker logs reports no longer shows the translate error.", _dn_running),
        ("kept", "Network, timezone and port are as before", "--network backend -e REPORT_TZ=Europe/Berlin -p 8095:8095", _dn_kept),
        ("resolves", "The name resolves inside the container and the service answers", "docker exec reports getent hosts ledger.corp.internal; curl localhost:8095", _dn_resolves),
    ],
    constraints=[],
    limitations=["Name resolution is modelled in the order the resolver uses: loopback, embedded DNS for container names on user-defined networks, --link, /etc/hosts (--add-host), then the DNS servers (--dns or the host's).",
                 "The corporate DNS is a fixed table of names; TCP/UDP details, search domains and caching are not modelled."],
)


# ── 9. published on loopback only ───────────────────────────────────────────

def _setup_loopback(state: dict) -> None:
    app_image(state, "acme/reports-ui:4.0", "ui.py", 80)
    sh(state, "docker run -d --name reports --restart unless-stopped -e REPORT_TZ=UTC -p 127.0.0.1:8096:80 acme/reports-ui:4.0")
    sh(state, "docker run -d --name admin-ui --restart unless-stopped -p 127.0.0.1:9001:80 acme/reports-ui:4.0")
    finish_setup(state)


def _lo_diag(state):
    return (True, "") if saw(state, "ss", "port") else (False, "see how each port is bound: ss -ltn, docker port reports")


def _lo_reports(state):
    c = ctr(state, "reports")
    if c is None or not is_up(c):
        return False, "`reports` must be running"
    p = next((p for p in c["cfg"].get("ports", []) if int(p["host"]) == 8096), None)
    if p is None or p.get("ip", "0.0.0.0") not in ("0.0.0.0", "10.116.0.2"):
        return False, "`reports` publishes 127.0.0.1:8096: only the host itself can reach it. Publish it on all interfaces: -p 8096:80"
    return True, ""


def _lo_remote(state):
    if not _lo_reports(state)[0]:
        return False, "publish reports on a routable address first"
    res, status, _ = rtm.probe(state, None, "10.116.0.2", 8096, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://10.116.0.2:8096 (the host's network address, what the monitoring server calls) does not answer")


def _lo_admin(state):
    if not _lo_remote(state)[0]:
        return False, "finish reports first"
    a = ctr(state, "admin-ui")
    if not is_up(a):
        return False, "`admin-ui` was stopped: it must keep running"
    if rtm.probe(state, None, "10.116.0.2", 9001, "/")[0] == "ok":
        return False, "`admin-ui` is now reachable from the network: it must stay on 127.0.0.1 only"
    return (True, "") if rtm.probe(state, None, "localhost", 9001, "/")[0] == "ok" else (False, "admin-ui no longer answers locally on 9001")


def _lo_kept(state):
    if not _lo_admin(state)[0]:
        return False, "keep admin-ui loopback-only first"
    c = ctr(state, "reports")
    if "REPORT_TZ=UTC" not in c["cfg"].get("env", []) or c["cfg"].get("restart") != "unless-stopped":
        return False, "keep -e REPORT_TZ=UTC and --restart unless-stopped on the recreated container"
    return True, ""


LABS.register(
    "dock-port-published-loopback-only",
    title="The Monitoring Server Cannot Reach reports: It Is Bound to 127.0.0.1",
    ticket=("The monitoring server scrapes http://10.116.0.2:8096 and gets connection refused although `docker ps` shows the port published. Make `reports` "
            "reachable from the network. `admin-ui` is deliberately bound to 127.0.0.1:9001 (admin only, through an SSH tunnel) and must stay that way."),
    setup=_setup_loopback,
    tasks=[
        ("diagnose", "See how each port is bound", "ss -ltn shows 127.0.0.1:8096 and 127.0.0.1:9001; docker ps shows 127.0.0.1:8096->80/tcp.", _lo_diag),
        ("reports", "`reports` is published on all interfaces", "docker rm -f reports; docker run -d --name reports ... -p 8096:80 ... (no 127.0.0.1: prefix).", _lo_reports),
        ("remote", "http://10.116.0.2:8096 answers", "curl http://10.116.0.2:8096 stands for the monitoring server using the host's network address.", _lo_remote),
        ("admin", "`admin-ui` is still loopback-only and still works locally", "Do not touch admin-ui: curl http://10.116.0.2:9001 must keep failing while curl localhost:9001 works.", _lo_admin),
        ("kept", "`reports` keeps its environment and restart policy", "-e REPORT_TZ=UTC --restart unless-stopped", _lo_kept),
    ],
    constraints=[],
    limitations=["The host has one routable address (10.116.0.2) and loopback; a published port is reachable on the address it is bound to. Firewalls, iptables and ufw are not modelled.",
                 "curl http://10.116.0.2:PORT from this terminal stands in for a request from another machine."],
)
