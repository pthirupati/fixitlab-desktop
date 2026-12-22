"""Docker host service labs: a daemon that will not start (daemon.json), a stopped containerd, and a private registry
the daemon refuses to talk to. The model is `docker_daemon`: dockerd validates /etc/docker/daemon.json the way the real
daemon does and applies it only when it starts or is reloaded."""

from __future__ import annotations

import json

from . import docker_cli as cli
from . import docker_daemon as dmn
from . import docker_rt as rtm
from .docker_labs import LABS, add_file, app_model, build_image, ctr, finish_setup, is_up, saw, sh

DAEMON_JSON = dmn.DAEMON_JSON


def _daemon_cfg(state: dict) -> dict | None:
    cfg, err = dmn.parse_config(state)
    return cfg if not err else None


# ── 1. dockerd will not start after a daemon.json edit ──────────────────────

BROKEN_DAEMON = """{
  "log-driver": "json-file",
  "log-opts": {"max-size": "10m", "max-file": "3"},
  "live-restore": true,
  "hosts": ["unix:///var/run/docker.sock", "tcp://0.0.0.0:2375"],
}"""


def _setup_daemon_json(state: dict) -> None:
    add_file(state, "Dockerfile", "FROM python:3.12-slim\nWORKDIR /srv\nCOPY site.py ./\nEXPOSE 8080\nCMD [\"python\", \"site.py\"]\n")
    add_file(state, "site.py", "# storefront (modelled application)\n")
    app_model(state, "site.py", name="storefront", listen=[8080], health_path="/", mem_mb=40)
    build_image(state, "acme/storefront:5.2")
    sh(state, "docker run -d --name web --restart always -p 8080:8080 acme/storefront:5.2")
    sh(state, "docker run -d --name cache --restart unless-stopped redis:7-alpine")
    finish_setup(state)
    add_file(state, DAEMON_JSON, BROKEN_DAEMON)
    # yesterday's config was applied; today's edit stopped the daemon and it has not come back since
    dmn.ensure(state)["applied"] = {"log-driver": "json-file"}
    dmn.stop_docker(state)
    errs, _ = dmn.validate(state)
    u = dmn.unit(state, "docker")
    u.update(active="failed", since=rtm.rt(state).get("clock", 0))
    dmn.ensure(state)["start_failed"] = errs[0]
    dmn._jline(state, "level=info msg=\"Starting up\"")
    dmn._jline(state, f'level=fatal msg="{errs[0]}"')
    dmn._jline(state, "docker.service: Main process exited, code=exited, status=1/FAILURE")
    dmn._jline(state, "docker.service: Failed with result 'exit-code'.")
    rtm.rt(state)["evidence"] = []
    rtm.rt(state)["history"] = []


def _dj_diag(state):
    if saw(state, "systemctl-status", "journalctl", "dockerd-validate"):
        return True, ""
    return False, "find out why dockerd is not running: systemctl status docker, journalctl -u docker or dockerd --validate"


def _dj_valid(state):
    cfg, err = dmn.parse_config(state)
    if cfg is None:
        return False, err.split(": ", 1)[-1] + " (daemon.json is not valid JSON)"
    lo = cfg.get("log-opts") or {}
    if cfg.get("log-driver") != "json-file" or lo.get("max-size") != "10m" or str(lo.get("max-file")) != "3" or cfg.get("live-restore") is not True:
        return False, "daemon.json lost the settings that were intended (json-file with max-size 10m / max-file 3, live-restore true): fix the syntax, do not delete them"
    return True, ""


def _dj_no_remote(state):
    if not _dj_valid(state)[0]:
        return False, "make daemon.json valid JSON first"
    cfg = _daemon_cfg(state) or {}
    if any("0.0.0.0" in str(h) or "2375" in str(h) for h in cfg.get("hosts", [])):
        return False, "daemon.json still opens the unauthenticated TCP API on 0.0.0.0:2375, and `hosts` conflicts with the `-H fd://` flag of docker.service (dockerd --validate shows it). Remove the hosts entry"
    errs, _ = dmn.validate(state)
    if errs:
        return False, errs[0].split(": ", 1)[-1]
    return True, ""


def _dj_active(state):
    if not _dj_no_remote(state)[0]:
        return False, "the configuration still has errors"
    if dmn.unit(state, "docker")["active"] != "active":
        return False, "docker.service is " + dmn.unit(state, "docker")["active"] + ": sudo systemctl restart docker"
    ap = dmn.applied(state)
    if ap.get("live-restore") is not True or (ap.get("log-opts") or {}).get("max-size") != "10m":
        return False, "the daemon is running but not with the new settings: restart it after fixing the file"
    return True, ""


def _dj_workloads(state):
    if not _dj_active(state)[0]:
        return False, "bring docker back first"
    for n in ("web", "cache"):
        if not is_up(ctr(state, n)):
            return False, f"`{n}` is not running: it has a restart policy and should have come back with the daemon (docker ps -a)"
    res, status, _ = rtm.probe(state, None, "localhost", 8080, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8080 does not answer")


LABS.register(
    "dock-daemon-json-invalid",
    title="Docker Daemon Is Down After a daemon.json Edit",
    ticket=("A teammate edited /etc/docker/daemon.json to cap container log sizes and enable live-restore, restarted Docker, and went "
            "home. Since then `docker ps` answers 'Cannot connect to the Docker daemon' and the storefront (`web`) is offline. "
            "Find out why dockerd cannot start, repair the file WITHOUT dropping the intended settings (json-file with 10m x 3 files, "
            "live-restore), do not leave the Docker API open on the network, and get the host back to normal."),
    setup=_setup_daemon_json,
    tasks=[
        ("diagnose", "Find out why dockerd is not running",
         "systemctl status docker shows `failed`; journalctl -u docker (or dockerd --validate) prints the exact error from the daemon.", _dj_diag),
        ("valid", "daemon.json is valid JSON and still carries the intended settings",
         "cat /etc/docker/daemon.json. The first error is a syntax error (a trailing comma). Edit the file in the Files tab (/etc/docker/daemon.json) or with sudo tee.", _dj_valid),
        ("no-remote", "dockerd accepts the file: no `hosts` conflict, no open tcp://0.0.0.0:2375",
         "After the syntax fix the next error is a flag/file conflict: docker.service already passes -H fd://. The tcp entry also exposes an unauthenticated API: remove the `hosts` key.", _dj_no_remote),
        ("active", "docker.service is active with the new settings", "sudo systemctl restart docker, then systemctl status docker.", _dj_active),
        ("workloads", "web and cache are back and web answers on 8080",
         "Both containers have restart policies, so the daemon brings them back. docker ps shows them; curl localhost:8080 answers.", _dj_workloads),
    ],
    constraints=[lambda s: (True, "") if ctr(s, "web") and ctr(s, "cache") else (False, "web and cache must not be removed: only the daemon configuration is faulty")],
    limitations=["dockerd is a state machine: it validates syntax, unknown directives, flag/file conflicts and a few values, then applies log-driver, log-opts, live-restore, insecure-registries and bip. Nothing else in daemon.json has an effect here.",
                 "systemctl/journalctl cover docker, containerd and docker.socket only. sudo is required for start/stop/restart, as on a real host."],
)


# ── 2. containerd is stopped ─────────────────────────────────────────────────

def _setup_containerd(state: dict) -> None:
    add_file(state, "Dockerfile", "FROM python:3.12-slim\nWORKDIR /srv\nCOPY app.py ./\nEXPOSE 8081\nCMD [\"python\", \"app.py\"]\n")
    add_file(state, "app.py", "# invoices API (modelled application)\n")
    app_model(state, "app.py", name="invoices", listen=[8081], health_path="/health", mem_mb=45)
    build_image(state, "acme/invoices:3.0")
    sh(state, "docker run -d --name web --restart always -p 8080:80 nginx:1.25")
    sh(state, "docker run -d --name invoices --restart unless-stopped -p 8081:8081 acme/invoices:3.0")
    finish_setup(state)
    # the host rebooted after a kernel update: containerd never came back, so `invoices` could not be restarted
    inv = ctr(state, "invoices")
    rtm.stop_view(state, inv, 1)
    inv["rtst"]["error"] = dmn.containerd_error()
    dmn.unit(state, "containerd").update(active="failed", enabled=False, since=rtm.rt(state).get("clock", 0))
    dmn._jline(state, 'level=fatal msg="failed to load plugin io.containerd.snapshotter.v1.overlayfs: stat /var/lib/containerd: no such file or directory"', "containerd")
    dmn._jline(state, "containerd.service: Main process exited, code=exited, status=1/FAILURE", "containerd")
    dmn._jline(state, "containerd.service: Failed with result 'exit-code'.", "containerd")
    inv["cfg"]["_stopped_by_user"] = False
    rtm.rt(state)["evidence"] = []
    rtm.rt(state)["history"] = []


def _ct_diag(state):
    if saw(state, "systemctl-status", "journalctl") or saw(state, "inspect", "logs", target="invoices"):
        return True, ""
    return False, "read the failure: docker start invoices, then systemctl status containerd / journalctl -u containerd"


def _ct_active(state):
    u = dmn.unit(state, "containerd")
    if u["active"] != "active":
        return False, f"containerd is {u['active']}: sudo systemctl start containerd (it must be started with sudo)"
    return True, ""


def _ct_enabled(state):
    if not _ct_active(state)[0]:
        return False, "start containerd first"
    if not dmn.unit(state, "containerd").get("enabled"):
        return False, "containerd is running but disabled: after the next reboot it stays down again. sudo systemctl enable containerd"
    return True, ""


def _ct_running(state):
    if not _ct_enabled(state)[0]:
        return False, "make containerd run and persist first"
    if not is_up(ctr(state, "invoices")):
        return False, "`invoices` is still down: docker start invoices"
    return True, ""


def _ct_serving(state):
    if not _ct_running(state)[0]:
        return False, "start `invoices` first"
    res, status, _ = rtm.probe(state, None, "localhost", 8081, "/health")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8081/health does not answer")


LABS.register(
    "dock-containerd-stopped",
    title="Containers Will Not Start: containerd Is Down",
    ticket=("After a reboot the invoices API is offline. `docker ps` works, but `docker start invoices` fails with an error about a task "
            "and containerd.sock. Find the failing service, bring it back so that it also survives the next reboot, and restart the "
            "invoices API. The `web` container is serving customers and must not be touched."),
    setup=_setup_containerd,
    tasks=[
        ("diagnose", "Read the failure from the daemon and from the service", "docker start invoices prints the error; systemctl status containerd and journalctl -u containerd explain it.", _ct_diag),
        ("active", "containerd is active", "sudo systemctl start containerd", _ct_active),
        ("enabled", "containerd is enabled for the next boot", "sudo systemctl enable containerd (or enable --now to do both at once).", _ct_enabled),
        ("running", "`invoices` is running again", "docker start invoices (the daemon only needs containerd to create the task).", _ct_running),
        ("serving", "http://localhost:8081/health answers", "curl http://localhost:8081/health", _ct_serving),
    ],
    constraints=[lambda s: (True, "") if is_up(ctr(s, "web")) else (False, "`web` was stopped or removed: only the faulty service may be repaired")],
    limitations=["containerd is a unit with an on/off state; image snapshots, shims and runc are not modelled.",
                 "systemctl only knows docker, containerd and docker.socket."],
)


# ── 3. private registry over plain HTTP ─────────────────────────────────────

LEDGER_DF = "FROM python:3.12-slim\nWORKDIR /srv\nCOPY ledger.py ./\nEXPOSE 8082\nCMD [\"python\", \"ledger.py\"]\n"
DAEMON_BASE = """{
  "log-driver": "json-file",
  "log-opts": {"max-size": "20m"},
  "live-restore": false
}"""


def _setup_insecure(state: dict) -> None:
    add_file(state, "Dockerfile", LEDGER_DF)
    add_file(state, "ledger.py", "# ledger service (modelled application)\n")
    app_model(state, "ledger.py", name="ledger", listen=[8082], health_path="/", mem_mb=55)
    reg = cli.registry(state)
    reg["auth_required"] = False
    build_image(state, "registry.local:5000/acme/ledger:2.4")
    sh(state, "docker push registry.local:5000/acme/ledger:2.4")
    sh(state, "docker rmi registry.local:5000/acme/ledger:2.4")
    state["images"] = [i for i in state["images"] if i["repository"] != "registry.local:5000/acme/ledger"]
    sh(state, "docker run -d --name cache redis:7-alpine")   # restart policy `no`: a daemon restart would take it down
    finish_setup(state)
    add_file(state, DAEMON_JSON, DAEMON_BASE)
    dmn.ensure(state)["applied"] = json.loads(DAEMON_BASE)
    reg["http_only"] = True
    rtm.rt(state)["evidence"] = []
    rtm.rt(state)["history"] = []


def _ins_diag(state):
    return (True, "") if saw(state, "pull-fail", "info") or saw(state, "systemctl-status", "dockerd-validate") else (False, "try the pull and read the error: docker pull registry.local:5000/acme/ledger:2.4")


def _ins_cfg(state):
    cfg, err = dmn.parse_config(state)
    if cfg is None:
        return False, err.split(": ", 1)[-1]
    if "registry.local:5000" not in (cfg.get("insecure-registries") or []):
        return False, "add \"insecure-registries\": [\"registry.local:5000\"] to /etc/docker/daemon.json (this registry speaks plain HTTP)"
    lo = cfg.get("log-opts") or {}
    if cfg.get("log-driver") != "json-file" or lo.get("max-size") != "20m":
        return False, "keep the existing settings in daemon.json (log-driver json-file, log-opts max-size 20m) while adding the registry"
    errs, _ = dmn.validate(state)
    return (False, errs[0].split(": ", 1)[-1]) if errs else (True, "")


def _ins_applied(state):
    if not _ins_cfg(state)[0]:
        return False, "fix daemon.json first"
    if "registry.local:5000" not in (dmn.applied(state).get("insecure-registries") or []):
        return False, "daemon.json has the entry but dockerd has not loaded it: sudo systemctl reload docker applies it without touching containers"
    return True, ""


def _ins_pulled(state):
    if not _ins_applied(state)[0]:
        return False, "make the daemon load the setting first"
    if rtm.find_image(state, "registry.local:5000/acme/ledger:2.4") is None:
        return False, "pull the image: docker pull registry.local:5000/acme/ledger:2.4"
    return True, ""


def _ins_running(state):
    if not _ins_pulled(state)[0]:
        return False, "pull the image first"
    c = ctr(state, "ledger")
    if not is_up(c) or "registry.local:5000/acme/ledger" not in c["image"]:
        return False, "run it: docker run -d --name ledger -p 8082:8082 registry.local:5000/acme/ledger:2.4"
    res, status, _ = rtm.probe(state, None, "localhost", 8082, "/")
    return (True, "") if res == "ok" and status == 200 else (False, "http://localhost:8082 does not answer: publish port 8082")


def _ins_cache(state):
    c = ctr(state, "cache")
    if not is_up(c):
        return False, "`cache` was stopped: its restart policy is `no` and live-restore is off, so restarting dockerd killed it. insecure-registries can be loaded with `systemctl reload docker`"
    if dmn.ensure(state).get("restart_count", 0):
        return False, "dockerd was restarted: with live-restore off that stops every container that has no restart policy. Use `sudo systemctl reload docker` for this setting"
    return True, ""


LABS.register(
    "dock-registry-insecure-http",
    title="docker pull Fails: Server Gave HTTP Response to HTTPS Client",
    ticket=("The platform team runs an internal registry at registry.local:5000 that speaks plain HTTP. `docker pull registry.local:5000/acme/ledger:2.4` "
            "fails with 'http: server gave HTTP response to HTTPS client'. Configure the daemon to trust that registry, pull the image and run it "
            "as `ledger` on port 8082. The `cache` container has no restart policy and holds warm data: it must stay up the whole time."),
    setup=_setup_insecure,
    tasks=[
        ("diagnose", "Reproduce the pull failure", "docker pull registry.local:5000/acme/ledger:2.4 and read the message; docker info lists the daemon's Insecure Registries.", _ins_diag),
        ("config", "daemon.json trusts registry.local:5000 and keeps its other settings",
         "Edit /etc/docker/daemon.json (Files tab): add \"insecure-registries\": [\"registry.local:5000\"] next to the existing keys.", _ins_cfg),
        ("applied", "dockerd has loaded the setting", "A restart would stop containers (live-restore is false). `sudo systemctl reload docker` re-reads insecure-registries; docker info confirms.", _ins_applied),
        ("pulled", "The image is pulled", "docker pull registry.local:5000/acme/ledger:2.4", _ins_pulled),
        ("running", "`ledger` runs from it and answers on 8082", "docker run -d --name ledger -p 8082:8082 registry.local:5000/acme/ledger:2.4; curl localhost:8082", _ins_running),
    ],
    constraints=[_ins_cache],
    limitations=["The registry is modelled with a catalog and tag list (curl http://registry.local:5000/v2/_catalog); layers are not transferred.",
                 "Only insecure-registries, log settings, live-restore, bip and debug are applied from daemon.json; reload re-reads the reloadable subset (insecure-registries among them)."],
)
