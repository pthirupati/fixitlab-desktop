"""The Docker host's service layer: dockerd, containerd, `daemon.json`, systemctl, journalctl and host disk.

Honest scope: this is a model. `dockerd` is a state machine (active / failed / inactive) whose start validates the
JSON file the way the real daemon does (syntax, unknown directives, flag/file conflicts, bad values) and whose
applied configuration changes what the model does: the default log driver and options for NEW containers, whether
containers survive a daemon restart (live-restore), which registries speak HTTP, the default bridge subnet.
Nothing here starts a real process.
"""

from __future__ import annotations

import json
import re
from typing import Any

from . import docker_rt as rtm

DAEMON_JSON = "/etc/docker/daemon.json"
UNIT_FILE = """# /lib/systemd/system/docker.service
[Unit]
Description=Docker Application Container Engine
After=network-online.target docker.socket firewalld.service containerd.service time-set.target
Wants=network-online.target containerd.service
Requires=docker.socket

[Service]
Type=notify
ExecStart=/usr/bin/dockerd -H fd:// --containerd=/run/containerd/containerd.sock
ExecReload=/bin/kill -s HUP $MAINPID
TimeoutStartSec=0
RestartSec=2
Restart=always
LimitNPROC=infinity
LimitCORE=infinity
Delegate=yes
KillMode=process
OOMScoreAdjust=-500

[Install]
WantedBy=multi-user.target"""

KNOWN_KEYS = {
    "authorization-plugins", "bip", "bridge", "builder", "cgroup-parent", "containerd", "containerd-namespace",
    "containerd-plugins-namespace", "data-root", "debug", "default-address-pools", "default-cgroupns-mode",
    "default-gateway", "default-gateway-v6", "default-runtime", "default-shm-size", "default-ulimits", "dns",
    "dns-opts", "dns-search", "exec-opts", "exec-root", "experimental", "features", "fixed-cidr", "fixed-cidr-v6",
    "group", "hosts", "icc", "init", "init-path", "insecure-registries", "ip", "ip-forward", "ip-masq", "iptables",
    "ip6tables", "ipv6", "labels", "live-restore", "log-driver", "log-format", "log-level", "log-opts", "max-concurrent-downloads",
    "max-concurrent-uploads", "max-download-attempts", "mtu", "no-new-privileges", "node-generic-resources", "oom-score-adjust",
    "pidfile", "raw-logs", "registry-mirrors", "runtimes", "seccomp-profile", "selinux-enabled", "shutdown-timeout",
    "storage-driver", "storage-opts", "swarm-default-advertise-addr", "tls", "tlscacert", "tlscert", "tlskey", "tlsverify",
    "userland-proxy", "userland-proxy-path", "userns-remap",
}
LOG_DRIVERS = ("json-file", "local", "journald", "syslog", "fluentd", "gelf", "awslogs", "splunk", "none")
STORAGE_DRIVERS = ("overlay2", "fuse-overlayfs", "btrfs", "zfs", "vfs")

ROOT_ONLY = ("/etc/docker", "/var/lib/docker", "/etc/systemd", "/lib/systemd", "/var/log/docker")


def ensure(state: dict) -> dict:
    r = rtm.rt(state)
    d = r.get("daemon")
    if d is None:
        d = r["daemon"] = {
            "units": {"docker": {"active": "active", "enabled": True, "since": 0},
                      "containerd": {"active": "active", "enabled": True, "since": 0},
                      "docker.socket": {"active": "active", "enabled": True, "since": 0}},
            "applied": {}, "journal": [], "restart_count": 0, "start_failed": "",
        }
    return d


def unit(state: dict, name: str) -> dict:
    n = {"docker.service": "docker", "containerd.service": "containerd", "socket": "docker.socket"}.get(name, name)
    return ensure(state)["units"].setdefault(n, {"active": "inactive", "enabled": False, "since": 0})


def docker_up(state: dict) -> bool:
    return unit(state, "docker")["active"] == "active"


def containerd_up(state: dict) -> bool:
    return unit(state, "containerd")["active"] == "active"


def socket_error() -> str:
    return "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?"


def config_text(state: dict) -> str | None:
    node = rtm.context_files(state).get(DAEMON_JSON)
    return None if node is None else node.get("content", "")


def parse_config(state: dict) -> tuple[dict | None, str]:
    text = config_text(state)
    if text is None or not text.strip():
        return {}, ""
    try:
        cfg = json.loads(text)
    except ValueError as exc:
        return None, f"unable to configure the Docker daemon with file {DAEMON_JSON}: {_go_json_error(text, exc)}"
    if not isinstance(cfg, dict):
        return None, f"unable to configure the Docker daemon with file {DAEMON_JSON}: json: cannot unmarshal array into Go value of type map[string]interface {{}}"
    return cfg, ""


def _go_json_error(text: str, exc: ValueError) -> str:
    """Translate Python's JSON error into the message the Go decoder prints (the learner reads the real wording)."""
    msg = str(exc)
    pos = getattr(exc, "pos", 0)
    ch = text[pos] if 0 <= pos < len(text) else ""
    if "Expecting property name" in msg:
        return f"invalid character '{ch}' looking for beginning of object key string"
    if "Expecting ',' delimiter" in msg:
        return f"invalid character '{ch}' after object key:value pair" if ch else "unexpected end of JSON input"
    if "Expecting ':' delimiter" in msg:
        return f"invalid character '{ch}' after object key"
    if "Expecting value" in msg:
        return f"invalid character '{ch}' looking for beginning of value" if ch else "unexpected end of JSON input"
    if "Unterminated string" in msg or "Invalid control character" in msg:
        return "unexpected end of JSON input" if "Unterminated" in msg else f"invalid character '{ch}' in string literal"
    if "Extra data" in msg:
        return f"invalid character '{ch}' after top-level value"
    return msg


def validate(state: dict) -> tuple[list[str], dict | None]:
    """Everything `dockerd --validate` / a daemon start would complain about. -> (errors, parsed config)."""
    cfg, err = parse_config(state)
    if cfg is None:
        return [err], None
    errs: list[str] = []
    unknown = sorted(k for k in cfg if k not in KNOWN_KEYS)
    if unknown:
        errs.append(f"unable to configure the Docker daemon with file {DAEMON_JSON}: the following directives don't match any configuration option: {', '.join(unknown)}")
    if "hosts" in cfg:
        errs.append(f"unable to configure the Docker daemon with file {DAEMON_JSON}: the following directives are specified both as a flag and in the configuration file: "
                    f"hosts: (from flag: [fd://], from file: {json.dumps(cfg['hosts']).replace(',', '')})")
    ld = cfg.get("log-driver")
    if ld is not None and ld not in LOG_DRIVERS:
        errs.append(f"failed to start daemon: logger: no log driver named '{ld}' is registered")
    sd = cfg.get("storage-driver")
    if sd is not None and sd not in STORAGE_DRIVERS:
        errs.append(f"failed to start daemon: error initializing graphdriver: driver not supported: {sd}")
    for key in ("log-opts", "storage-opts"):
        if key in cfg and not isinstance(cfg[key], dict):
            errs.append(f"unable to configure the Docker daemon with file {DAEMON_JSON}: json: cannot unmarshal {type(cfg[key]).__name__} into Go struct field Config.{key} of type map[string]string")
        elif isinstance(cfg.get(key), dict) and any(not isinstance(v, str) for v in cfg[key].values()):
            errs.append(f"unable to configure the Docker daemon with file {DAEMON_JSON}: json: cannot unmarshal number into Go struct field Config.{key} of type string")
    if isinstance(cfg.get("log-opts"), dict) and (cfg.get("log-driver") or "json-file") == "json-file":
        for k, v in cfg["log-opts"].items():
            if k not in ("max-size", "max-file", "labels", "labels-regex", "env", "env-regex", "compress"):
                errs.append(f"failed to start daemon: logger: unknown log opt '{k}' for json-file log driver")
            elif k == "max-size" and rtm.parse_size_mb(v) is None:
                errs.append(f"failed to start daemon: logger: invalid size: '{v}'")
    if "bip" in cfg and not re.fullmatch(r"\d+\.\d+\.\d+\.\d+/\d+", str(cfg["bip"])):
        errs.append(f"failed to start daemon: invalid CIDR address: {cfg['bip']}")
    if "live-restore" in cfg and not isinstance(cfg["live-restore"], bool):
        errs.append(f"unable to configure the Docker daemon with file {DAEMON_JSON}: json: cannot unmarshal {type(cfg['live-restore']).__name__} into Go struct field Config.live-restore of type bool")
    for key in ("insecure-registries", "registry-mirrors", "dns"):
        if key in cfg and not isinstance(cfg[key], list):
            errs.append(f"unable to configure the Docker daemon with file {DAEMON_JSON}: json: cannot unmarshal {type(cfg[key]).__name__} into Go struct field Config.{key} of type []string")
    return errs, cfg


def _jline(state: dict, text: str, unit_name: str = "dockerd") -> None:
    d = ensure(state)
    t = rtm.iso(rtm.rt(state).get("clock", 0))
    stamp = t[5:10].replace("-", " ") + " " + t[11:19]
    mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][int(t[5:7]) - 1]
    d["journal"].append(f"{mon} {t[8:10]} {t[11:19]} lab-docker-01 {unit_name}[{912 if unit_name == 'dockerd' else 640}]: {text}")
    del d["journal"][:-120]


def start_docker(state: dict, o) -> bool:
    """Start dockerd: validate config, then apply it. Returns True when the unit is active."""
    d = ensure(state)
    u = unit(state, "docker")
    errs, cfg = validate(state)
    if not containerd_up(state) and not unit(state, "containerd").get("masked"):
        # dockerd starts containerd as a dependency (Wants=); a masked/failed one still lets the daemon come up
        unit(state, "containerd").update(active="active", since=rtm.rt(state).get("clock", 0))
    if errs:
        for e in errs:
            _jline(state, f'level=fatal msg="{e}"')
        u.update(active="failed", since=rtm.rt(state).get("clock", 0))
        d["start_failed"] = errs[0]
        o.err("Job for docker.service failed because the control process exited with error code.\nSee \"systemctl status docker.service\" and \"journalctl -xeu docker.service\" for details.", 1)
        return False
    d["applied"] = cfg or {}
    u.update(active="active", since=rtm.rt(state).get("clock", 0))
    unit(state, "docker.socket").update(active="active")
    d["start_failed"] = ""
    # containers the daemon stopped come back only if their restart policy says so (and the user did not stop them)
    for c in state.get("containers", []):
        if c["rtst"].pop("daemon_stop", False) and c["cfg"].get("restart") in ("always", "unless-stopped") and not c["cfg"].get("_stopped_by_user"):
            c["rtst"]["revived"] = True
            rtm.boot(state, c)
    _jline(state, f'level=info msg="Docker daemon" commit=311b9ff graphdriver=overlay2 version=24.0.7')
    _jline(state, 'level=info msg="API listen on /run/docker.sock"')
    return True


def stop_docker(state: dict) -> None:
    """Stopping dockerd stops its containers unless live-restore keeps them (and then they are unmanaged but alive)."""
    d = ensure(state)
    live = bool((d.get("applied") or {}).get("live-restore"))
    u = unit(state, "docker")
    if u["active"] == "active" and not live:
        for c in state.get("containers", []):
            if c["state"] in ("running", "restarting"):
                rtm.stop_view(state, c, 0)
                c["rtst"]["daemon_stop"] = True
    u.update(active="inactive", since=rtm.rt(state).get("clock", 0))
    _jline(state, 'level=info msg="Daemon shutdown complete"')


def restart_docker(state: dict, o) -> bool:
    d = ensure(state)
    was_live = bool((d.get("applied") or {}).get("live-restore"))
    stop_docker(state)
    ok = start_docker(state, o)
    if ok:
        d["restart_count"] += 1
        if was_live:
            _jline(state, 'level=info msg="Restoring existing containers (live-restore)"')
    return ok


def start_containerd(state: dict) -> None:
    unit(state, "containerd").update(active="active", since=rtm.rt(state).get("clock", 0))
    _jline(state, 'level=info msg="containerd successfully booted"', "containerd")


def stop_containerd(state: dict) -> None:
    unit(state, "containerd").update(active="inactive", since=rtm.rt(state).get("clock", 0))
    _jline(state, 'level=info msg="containerd stopped"', "containerd")


def containerd_error(c_name: str = "") -> str:
    return ("Error response from daemon: failed to create task for container: failed to create shim task: OCI runtime create failed: "
            "failed to connect to containerd: dial unix /run/containerd/containerd.sock: connect: no such file or directory: unknown")


# ── effective settings ──────────────────────────────────────────────────────

def applied(state: dict) -> dict:
    return ensure(state).get("applied") or {}


def default_log(state: dict) -> tuple[str, dict]:
    a = applied(state)
    return a.get("log-driver", "json-file"), dict(a.get("log-opts") or {})


def registry_status(state: dict, host: str) -> str:
    """'ok' | 'http' (daemon refuses plain HTTP) for a private registry the lab serves over HTTP."""
    reg = rtm.rt(state).get("registry") or {}
    if reg.get("http_only") and host == reg.get("host"):
        ins = applied(state).get("insecure-registries") or []
        if host not in ins and host.split(":")[0] not in ins:
            return "http"
    return "ok"


def bridge_subnet(state: dict) -> str:
    return str(applied(state).get("bip") or "172.17.0.1/16")


# ── systemctl / journalctl ──────────────────────────────────────────────────

_ALIASES = {"docker": "docker", "docker.service": "docker", "containerd": "containerd", "containerd.service": "containerd",
            "docker.socket": "docker.socket"}


def _uptime_text(state: dict, since: int) -> str:
    return rtm.iso(since).replace("T", " ").replace("Z", " UTC")


def status_text(state: dict, name: str) -> str:
    u = unit(state, name)
    d = ensure(state)
    svc = "docker.socket" if name == "docker.socket" else f"{name}.service"
    desc = {"docker": "Docker Application Container Engine", "containerd": "containerd container runtime",
            "docker.socket": "Docker Socket for the API"}[name]
    act = u["active"]
    if act == "active":
        head = "active (running)" if name != "docker.socket" else "active (running)"
        when = f"since {_uptime_text(state, u.get('since', 0))}"
    elif act == "failed":
        head = "failed (Result: exit-code)"
        when = f"since {_uptime_text(state, u.get('since', 0))}"
    else:
        head = "inactive (dead)"
        when = f"since {_uptime_text(state, u.get('since', 0))}"
    lines = [f"{'●' if act == 'active' else '×' if act == 'failed' else '○'} {svc} - {desc}",
             f"     Loaded: masked (Reason: Unit {svc} is masked.)" if u.get("masked") else
             f"     Loaded: loaded (/lib/systemd/system/{svc}; {'enabled' if u.get('enabled') else 'disabled'}; preset: enabled)",
             f"     Active: {head} {when}"]
    if name == "docker":
        lines.append("TriggeredBy: ● docker.socket")
        lines.append(" Main PID: 912 (dockerd)" if act == "active" else " Main PID: 912 (code=exited, status=1/FAILURE)" if act == "failed" else "")
    tail = [ln for ln in d["journal"] if (name == "containerd") == ("containerd[" in ln)][-6:]
    if tail:
        lines.append("")
        lines += tail
    return "\n".join(x for x in lines if x is not None)


def systemctl(state: dict, args: list[str], o, sudo: bool) -> None:
    flags = [a for a in args if a.startswith("-")]
    pos = [a for a in args if not a.startswith("-")]
    if not pos:
        o.err("systemctl: missing command", 1)
        return
    verb, targets = pos[0], [t for t in pos[1:]]
    if verb == "daemon-reload":
        if not sudo:
            o.err("Failed to reload daemon: Interactive authentication required.", 1)
        return
    if verb == "list-units" or verb == "list-unit-files":
        o.p("UNIT                 LOAD   ACTIVE SUB     DESCRIPTION")
        for n, desc in (("containerd.service", "containerd container runtime"), ("docker.service", "Docker Application Container Engine"),
                        ("docker.socket", "Docker Socket for the API")):
            u = unit(state, n.replace(".service", ""))
            o.p(f"{n:<20} {'masked' if u.get('masked') else 'loaded'} {u['active']:<6} {'running' if u['active'] == 'active' else 'dead':<7} {desc}")
        return
    if not targets:
        o.err(f"systemctl: {verb} requires a unit name", 1)
        return
    for t in targets:
        name = _ALIASES.get(t)
        if name is None:
            if verb in ("is-active", "is-enabled", "status"):
                o.err("inactive" if verb == "is-active" else f"Unit {t} could not be found." if verb == "status" else "disabled", 3 if verb != "is-enabled" else 1)
            else:
                o.err(f"Failed to {verb} {t}: Unit {t} not found.", 5)
            continue
        u = unit(state, name)
        if verb == "status":
            o.p(status_text(state, name))
            o.code = 0 if u["active"] == "active" else 3
        elif verb == "is-active":
            o.p(u["active"])
            o.code = 0 if u["active"] == "active" else 3
        elif verb == "is-enabled":
            o.p("masked" if u.get("masked") else "enabled" if u.get("enabled") else "disabled")
            o.code = 0 if u.get("enabled") and not u.get("masked") else 1
        elif verb == "cat":
            o.p(UNIT_FILE if name == "docker" else f"# /lib/systemd/system/{t}\n[Service]\nExecStart=/usr/bin/{name}")
        elif verb in ("start", "stop", "restart", "reload", "enable", "disable", "reset-failed", "try-restart", "mask", "unmask"):
            if not sudo:
                o.err(f"Failed to {verb} {t}: Interactive authentication required.\nSee system logs and 'systemctl status {t}' for details.", 1)
                continue
            link = f"/etc/systemd/system/{name if name == 'docker.socket' else name + '.service'}"
            if verb == "mask":
                # a running unit keeps running; --now stops it as well
                if not u.get("masked"):
                    u["masked"] = True
                    o.p(f"Created symlink {link} → /dev/null.")
                if "--now" in flags:
                    if name == "docker":
                        stop_docker(state)
                    elif name == "containerd":
                        stop_containerd(state)
                    else:
                        u["active"] = "inactive"
            elif verb == "unmask":
                if u.pop("masked", False):
                    o.p(f'Removed "{link}".')
            elif u.get("masked") and verb in ("start", "restart", "reload"):
                o.err(f"Failed to {verb} {link.rsplit('/', 1)[1]}: Unit {link.rsplit('/', 1)[1]} is masked.", 1)
            elif u.get("masked") and verb == "enable":
                o.err(f"Failed to enable unit: Unit file {link} is masked.", 1)
            elif verb == "enable":
                u["enabled"] = True
                if "--now" in flags and u["active"] != "active":
                    if name == "docker":
                        start_docker(state, o)
                    elif name == "containerd":
                        start_containerd(state)
                    else:
                        u["active"] = "active"
            elif verb == "disable":
                u["enabled"] = False
                if "--now" in flags and name == "containerd":
                    stop_containerd(state)
            elif verb == "reset-failed":
                if u["active"] == "failed":
                    u["active"] = "inactive"
            elif name == "docker":
                if verb == "enable" and "--now" in flags:
                    pass
                if verb == "stop":
                    stop_docker(state)
                    unit(state, "docker.socket")["active"] = "active"  # the socket unit re-activates the service on use
                elif verb == "reload":
                    if u["active"] != "active":
                        o.err("Failed to reload docker.service: Unit docker.service is not active.", 1)
                    else:
                        errs, cfg = validate(state)
                        if errs:
                            _jline(state, f'level=error msg="{errs[0]}"')
                        else:
                            ap = dict(ensure(state)["applied"])
                            for k in ("debug", "labels", "live-restore", "max-concurrent-downloads", "max-concurrent-uploads", "shutdown-timeout", "insecure-registries", "registry-mirrors"):
                                if k in (cfg or {}):
                                    ap[k] = cfg[k]
                                else:
                                    ap.pop(k, None)
                            ensure(state)["applied"] = ap
                            _jline(state, 'level=info msg="Got signal to reload configuration, reloading from: /etc/docker/daemon.json"')
                elif verb in ("restart", "try-restart"):
                    restart_docker(state, o)
                elif verb == "start":
                    if u["active"] != "active":
                        start_docker(state, o)
            elif name == "containerd":
                if verb == "stop":
                    stop_containerd(state)
                elif verb in ("start", "restart", "reload"):
                    if verb == "restart" and u["active"] == "active":
                        stop_containerd(state)
                    start_containerd(state)
            elif name == "docker.socket":
                if verb in ("start", "restart"):
                    u["active"] = "active"
                elif verb == "stop":
                    u["active"] = "inactive"
        else:
            o.err(f"Unknown command verb {verb}.", 1)


def journalctl(state: dict, args: list[str], o, sudo: bool) -> None:
    unit_name = None
    n = 50
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-u", "--unit") and i + 1 < len(args):
            unit_name = args[i + 1].replace(".service", "")
            i += 1
        elif a.startswith("--unit="):
            unit_name = a.split("=", 1)[1].replace(".service", "")
        elif a in ("-n", "--lines") and i + 1 < len(args) and args[i + 1].isdigit():
            n = int(args[i + 1])
            i += 1
        elif a.startswith("-n") and a[2:].isdigit():
            n = int(a[2:])
        i += 1
    lines = ensure(state)["journal"]
    if unit_name:
        lines = [ln for ln in lines if (unit_name == "containerd") == ("containerd[" in ln)]
    if not lines:
        o.p("-- No entries --")
        return
    o.p("-- Logs begin at Thu 2025-10-09 11:50:00 UTC. --")
    for ln in lines[-n:]:
        o.p(ln)


def info_lines(state: dict) -> list[str]:
    a = applied(state)
    ld, lo = default_log(state)
    reg = rtm.rt(state).get("registry") or {}
    ins = ["127.0.0.0/8"] + list(a.get("insecure-registries") or [])
    nets = sorted({"bridge", "host", "ipvlan", "macvlan", "null", "overlay"})
    return [
        "Client: Docker Engine - Community", " Version:    24.0.7", " Context:    default", "",
        "Server:", f" Containers: {len(state.get('containers', []))}",
        f"  Running: {sum(1 for c in state.get('containers', []) if c['state'] == 'running')}",
        f"  Paused: 0", f"  Stopped: {sum(1 for c in state.get('containers', []) if c['state'] in ('exited', 'created'))}",
        f" Images: {len([i for i in state.get('images', []) if not i.get('dangling')])}",
        " Server Version: 24.0.7", f" Storage Driver: {a.get('storage-driver', 'overlay2')}",
        "  Backing Filesystem: extfs", f" Logging Driver: {ld}",
        f" Cgroup Driver: {'systemd' if 'native.cgroupdriver=systemd' in (a.get('exec-opts') or []) else 'cgroupfs'}", " Cgroup Version: 2",
        " Plugins:", "  Volume: local", f"  Network: {' '.join(nets)}", "  Log: awslogs fluentd gcplogs gelf journald json-file local logentries splunk syslog",
        f" Swarm: {'active' if rtm.rt(state).get('swarm') else 'inactive'}", " Runtimes: io.containerd.runc.v2 runc", " Default Runtime: runc",
        " Kernel Version: 6.1.0-21-amd64", " Operating System: Debian GNU/Linux 12 (bookworm)", " OSType: linux", " Architecture: x86_64",
        " CPUs: 2", " Total Memory: 7.77GiB", " Name: lab-docker-01", f" Docker Root Dir: {a.get('data-root', '/var/lib/docker')}",
        f" Debug Mode: {'true' if a.get('debug') else 'false'}",
        " Experimental: false", " Insecure Registries:", *[f"  {x}" for x in ins],
        *([" Registry Mirrors:"] + [f"  {m}/" for m in a.get("registry-mirrors", [])] if a.get("registry-mirrors") else []),
        f" Live Restore Enabled: {'true' if a.get('live-restore') else 'false'}",
    ]


# ── host disk model ─────────────────────────────────────────────────────────

def disk(state: dict) -> dict:
    return rtm.rt(state).setdefault("disk", {"total_gb": 50.0, "other_used_gb": 8.0})


def log_bytes(c: dict) -> int:
    return int(c.get("rtst", {}).get("log_bytes", 0))


def log_cap_bytes(c: dict) -> int | None:
    """None = unbounded. json-file honours max-size x max-file; the `local` driver caps at 100m by default."""
    cfg = c["cfg"]
    drv = cfg.get("log_driver") or "json-file"
    opts = cfg.get("log_opts") or {}
    if drv == "none":
        return 0
    if drv == "local":
        size = rtm.parse_size_mb(opts.get("max-size", "20m")) or 20
        return int(size * 1048576 * int(opts.get("max-file", 5)))
    if drv == "json-file" and opts.get("max-size"):
        size = rtm.parse_size_mb(opts["max-size"]) or 0
        return int(size * 1048576 * int(opts.get("max-file", 1)))
    return None


def update_logs(state: dict, seconds: int) -> None:
    for c in state.get("containers", []):
        if c["state"] != "running":
            continue
        rate = int((c["rtst"].get("app") or {}).get("log_rate", 0))
        if not rate:
            continue
        cap = log_cap_bytes(c)
        size = log_bytes(c) + rate * seconds
        c["rtst"]["log_bytes"] = size if cap is None else min(size, cap)


def host_usage_gb(state: dict) -> dict:
    d = disk(state)
    images = sum(i.get("sizeMb", 0) for i in state.get("images", [])) / 1024
    vols = sum(v.get("sizeMb", 0) for v in state.get("volumes", [])) / 1024
    logs = sum(log_bytes(c) for c in state.get("containers", [])) / 1073741824
    cont = sum(c.get("rtst", {}).get("writable_mb", 0) for c in state.get("containers", [])) / 1024
    cache = float(d.get("build_cache_gb", 0.0))
    used = d["other_used_gb"] + images + vols + logs + cont + cache
    return {"images": images, "volumes": vols, "logs": logs, "containers": cont, "cache": cache, "used": used,
            "total": d["total_gb"], "pct": round(used / d["total_gb"] * 100)}
