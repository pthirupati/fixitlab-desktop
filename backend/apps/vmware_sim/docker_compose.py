"""`docker compose` over the container-runtime model.

Loads the project the way Compose v2 does (default file names, the automatic `*.override.yml`, several `-f` files
merged with Compose's merge rules, `.env` / `--env-file` / shell variables for interpolation, profiles) and runs the
verbs a learner types: up, down, ps, ls, logs, config, build, pull, push, run, exec, start/stop/restart/kill/pause/
unpause/rm, top, port, images, events, create, cp, wait, scale, version. Service options are translated to the same
container settings `docker run` uses, so every option behaves identically in both places.
"""

from __future__ import annotations

import copy
import json
import posixpath
import re
import shlex
from typing import Any

import yaml

from . import docker_cli as cli
from . import docker_rt as rtm
from .docker_cli import Flags, Out, _on, _opt, evidence, full_id

PROJECT_DIR = cli.PROJECT_DIR
DEFAULT_FILES = ("compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml")
OVERRIDE_FOR = {"compose.yaml": ("compose.override.yaml", "compose.override.yml"), "compose.yml": ("compose.override.yml", "compose.override.yaml"),
                "docker-compose.yml": ("docker-compose.override.yml", "docker-compose.override.yaml"),
                "docker-compose.yaml": ("docker-compose.override.yaml", "docker-compose.override.yml")}
TOP_KEYS = {"version", "name", "services", "networks", "volumes", "secrets", "configs", "include"}
SERVICE_KEYS = {
    "annotations", "attach", "build", "blkio_config", "cap_add", "cap_drop", "cgroup", "cgroup_parent", "command", "configs", "container_name", "cpu_count",
    "cpu_percent", "cpu_shares", "cpu_quota", "cpu_period", "cpu_rt_period", "cpu_rt_runtime", "cpus", "cpuset", "credential_spec", "depends_on", "deploy",
    "develop", "device_cgroup_rules", "devices", "dns", "dns_opt", "dns_search", "domainname", "entrypoint", "env_file", "environment", "expose", "extends",
    "external_links", "extra_hosts", "group_add", "healthcheck", "hostname", "image", "init", "ipc", "isolation", "labels", "links", "logging", "mac_address",
    "mem_limit", "mem_reservation", "mem_swappiness", "memswap_limit", "network_mode", "networks", "oom_kill_disable", "oom_score_adj", "pid", "pids_limit",
    "platform", "ports", "privileged", "profiles", "pull_policy", "read_only", "restart", "runtime", "scale", "secrets", "security_opt", "shm_size", "stdin_open",
    "stop_grace_period", "stop_signal", "storage_opt", "sysctls", "tmpfs", "tty", "ulimits", "user", "userns_mode", "uts", "volumes", "volumes_from", "working_dir"}
SEQ_APPEND = ("ports", "expose", "dns", "dns_search", "dns_opt", "tmpfs", "env_file", "cap_add", "cap_drop", "security_opt", "devices", "group_add", "profiles", "secrets", "configs", "external_links")
MAP_MERGE = ("environment", "labels", "sysctls", "annotations", "extra_hosts")


def shell_vars(state: dict) -> dict:
    from . import docker_shell
    r = rtm.rt(state)
    env = dict(docker_shell.shell_env(state))
    env.update(r.get("_cmd_env") or {})
    return env


def _as_env_map(v: Any) -> dict:
    if v is None:
        return {}
    if isinstance(v, dict):
        return {str(k): (None if x is None else str(x) if not isinstance(x, bool) else ("true" if x else "false")) for k, x in v.items()}
    out = {}
    for e in v:
        k, eq, val = str(e).partition("=")
        out[k] = val if eq else None
    return out


def _as_list(v: Any) -> list:
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


def dep_map(svc: dict) -> dict[str, str]:
    d = svc.get("depends_on") or {}
    if isinstance(d, list):
        return {x: "service_started" for x in d}
    return {k: ((v or {}).get("condition", "service_started") if isinstance(v, dict) else "service_started") for k, v in d.items()}


def merge_service(a: dict, b: dict) -> dict:
    out = copy.deepcopy(a)
    for k, v in b.items():
        if k in ("command", "entrypoint"):
            out[k] = copy.deepcopy(v)
        elif k in MAP_MERGE:
            if k == "extra_hosts" and not isinstance(v, dict) and not isinstance(out.get(k), dict):
                merged = {x.partition(":")[0]: x.partition(":")[2] for x in _as_list(out.get(k)) + _as_list(v)}
                out[k] = [f"{h}:{i}" for h, i in merged.items()]
            else:
                m = _as_env_map(out.get(k)) if k == "environment" else dict(out.get(k) or {}) if isinstance(out.get(k), dict) else {str(x).partition("=")[0]: str(x).partition("=")[2] for x in _as_list(out.get(k))}
                n = _as_env_map(v) if k == "environment" else dict(v) if isinstance(v, dict) else {str(x).partition("=")[0]: str(x).partition("=")[2] for x in _as_list(v)}
                m.update(n)
                out[k] = m
        elif k == "volumes":
            cur = {_vol_target(x): x for x in _as_list(out.get(k))}
            for x in _as_list(v):
                cur[_vol_target(x)] = x
            out[k] = list(cur.values())
        elif k in SEQ_APPEND:
            cur = _as_list(out.get(k))
            out[k] = cur + [x for x in _as_list(v) if x not in cur]
        elif k == "depends_on":
            m = {kk: ({"condition": vv} if isinstance(vv, str) else vv) for kk, vv in (dep_map_full(out.get(k))).items()}
            m.update(dep_map_full(v))
            out[k] = m
        elif k == "healthcheck" and isinstance(v, dict) and isinstance(out.get(k), dict):
            hc = dict(out[k])
            hc.update(copy.deepcopy(v))
            out[k] = hc
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge_service(out[k], v) if k in ("deploy", "build", "logging", "networks") else {**out[k], **copy.deepcopy(v)}
        else:
            out[k] = copy.deepcopy(v)
    return out


def dep_map_full(d: Any) -> dict:
    if not d:
        return {}
    if isinstance(d, list):
        return {x: {"condition": "service_started"} for x in d}
    return {k: (v if isinstance(v, dict) else {"condition": "service_started"}) for k, v in d.items()}


def _vol_target(v: Any) -> str:
    if isinstance(v, dict):
        return str(v.get("target"))
    parts = str(v).split(":")
    return parts[1] if len(parts) > 1 else parts[0]


def merge_docs(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if k == "services":
            svcs = out.setdefault("services", {})
            for name, sv in (v or {}).items():
                svcs[name] = merge_service(svcs[name], sv or {}) if name in svcs else copy.deepcopy(sv or {})
        elif k in ("networks", "volumes", "secrets", "configs"):
            cur = out.setdefault(k, {})
            for name, spec in (v or {}).items():
                cur[name] = {**(cur.get(name) or {}), **(spec or {})} if isinstance(spec, dict) or spec is None else spec
        else:
            out[k] = copy.deepcopy(v)
    return out


def interp(value: Any, env: dict, warned: set, out: Out) -> Any:
    if isinstance(value, str):
        def sub(m: re.Match) -> str:
            if m.group(0) == "$$":
                return "$"
            name, op, dflt = m.group(1) or m.group(4), m.group(2), m.group(3)
            val = env.get(name)
            if op in (":-", "-"):
                if val is None or (op == ":-" and val == ""):
                    return dflt or ""
                return val
            if op in (":+", "+"):
                return (dflt or "") if (val not in (None, "") if op == ":+" else val is not None) else ""
            if op in (":?", "?"):
                if val is None or (op == ":?" and val == ""):
                    raise ValueError(f"required variable {name} is missing a value: {dflt}")
                return val
            if val is None:
                if name not in warned:
                    warned.add(name)
                    out.err(f"WARN[0000] The \"{name}\" variable is not set. Defaulting to a blank string.", 0)
                return ""
            return val
        return re.sub(r"\$\$|\$\{(\w+)(?:(:?[-?+])([^}]*))?\}|\$(\w+)", sub, value) if "$" in value else value
    if isinstance(value, list):
        return [interp(v, env, warned, out) for v in value]
    if isinstance(value, dict):
        return {k: interp(v, env, warned, out) for k, v in value.items()}
    return value


def _project_file(state: dict, name: str) -> dict | None:
    return rtm.context_files(state).get(name)


def load(state: dict, o: Out, files: list[str] | None = None, env_files: list[str] | None = None, profiles: list[str] | None = None,
         interpolate: bool = True, strict: bool = True) -> dict | None:
    from . import docker_shell
    names: list[str] = []
    pf = rtm.context_files(state)
    if files:
        for f in files:
            key = docker_shell.fkey(state, f)
            if key not in pf:
                o.err(f"open {docker_shell.abspath(state, f)}: no such file or directory", 1)
                return None
            names.append(key)
    else:
        base = next((n for n in DEFAULT_FILES if n in pf), None)
        if base is None:
            o.err("no configuration file provided: not found", 1)
            return None
        names.append(base)
        ov = next((x for x in OVERRIDE_FOR[base] if x in pf), None)
        if ov:
            names.append(ov)
    env: dict[str, str] = {}
    if env_files:
        for f in env_files:
            key = docker_shell.fkey(state, f)
            if key not in pf:
                o.err(f"Couldn't find env file: {docker_shell.abspath(state, f)}", 1)
                return None
            for e in cli.parse_env_file(pf[key]["content"]):
                k, _, v = e.partition("=")
                env[k] = v
    elif ".env" in pf:
        for e in cli.parse_env_file(pf[".env"]["content"]):
            k, _, v = e.partition("=")
            env[k] = v
    env.update({k: v for k, v in shell_vars(state).items() if k not in ("PWD", "HOME", "USER", "LOGNAME", "HOSTNAME", "SHELL", "LANG", "PATH", "TERM") or k in env})
    doc: dict = {}
    warned: set = set()
    for n in names:
        try:
            raw = yaml.safe_load(pf[n]["content"]) or {}
        except yaml.YAMLError as exc:
            msg = str(exc).splitlines()
            line = re.search(r"line (\d+)", str(exc))
            o.err(f"yaml: {'line ' + line.group(1) + ': ' if line else ''}{(msg[0] if msg else 'invalid YAML').replace('while parsing a block mapping', 'did not find expected key')}", 1)
            return None
        if not isinstance(raw, dict):
            o.err(f"validating {PROJECT_DIR}/{n}: top-level must be a mapping", 1)
            return None
        for k in raw:
            if k not in TOP_KEYS and not str(k).startswith("x-"):
                o.err(f"validating {PROJECT_DIR}/{n}: Additional property {k} is not allowed", 1)
                return None
        if "version" in raw:
            o.err(f"WARN[0000] {PROJECT_DIR}/{n}: `version` is obsolete", 0)
        for sname, sv in (raw.get("services") or {}).items():
            if not isinstance(sv, dict):
                o.err(f"validating {PROJECT_DIR}/{n}: services.{sname} must be a mapping", 1)
                return None
            for k in sv:
                if k not in SERVICE_KEYS and not str(k).startswith("x-"):
                    o.err(f"validating {PROJECT_DIR}/{n}: services.{sname} Additional property {k} is not allowed", 1)
                    return None
        doc = merge_docs(doc, raw)
    if not isinstance(doc.get("services"), dict) or not doc["services"]:
        o.err("no service selected" if "services" in doc else "services must be a mapping", 1)
        return None
    if interpolate:
        try:
            doc = interp(doc, env, warned, o)
        except ValueError as exc:
            o.err(str(exc), 1)
            return None
    doc["_file"] = names[0]
    doc["_files"] = names
    doc["_env"] = env
    return doc


def active_profiles(state: dict, flags: list[str], doc: dict) -> set[str]:
    act = set(flags)
    cp = doc["_env"].get("COMPOSE_PROFILES", "")
    act |= {p.strip() for p in cp.split(",") if p.strip()}
    return act


def enabled_services(doc: dict, active: set[str], targets: list[str]) -> list[str]:
    out = []
    for n, sv in doc["services"].items():
        pr = _as_list(sv.get("profiles"))
        if not pr or "*" in active or active & set(pr) or n in targets:
            out.append(n)
    return out


def project_name(state: dict, doc: dict | None, explicit: str | None) -> str:
    name = explicit or (doc or {}).get("name") or (doc or {}).get("_env", {}).get("COMPOSE_PROJECT_NAME") or rtm.rt(state).get("project", "app")
    return re.sub(r"[^a-z0-9_-]", "", str(name).lower())


def _topo(services: dict, names: list[str], o: Out, relaxed: bool = False) -> list[str] | None:
    order: list[str] = []
    seen: dict[str, int] = {}

    def visit(n: str) -> bool:
        if seen.get(n) == 2:
            return True
        if seen.get(n) == 1:
            o.err("dependency cycle detected", 1)
            return False
        seen[n] = 1
        for dep in dep_map(services[n]):
            if dep not in services or dep not in names:
                req = dep_map_full(services[n].get("depends_on")).get(dep, {}).get("required", True)
                if req is False or (relaxed and dep in services):
                    continue
                o.err(f"service \"{n}\" depends on undefined service \"{dep}\": invalid compose project", 1)
                return False
            if not visit(dep):
                return False
        seen[n] = 2
        order.append(n)
        return True
    for n in names:
        if not visit(n):
            return None
    return order


def _cmd_list(v: Any) -> list[str] | None:
    if v is None:
        return None
    if isinstance(v, list):
        return [str(x) for x in v]
    try:
        return shlex.split(str(v))
    except ValueError:
        return [str(v)]


def _dur(v: Any) -> str | None:
    return None if v is None else str(v)


def service_cfg(state: dict, proj: str, name: str, svc: dict, doc: dict, o: Out):
    """Compose service -> container cfg + command, through the same validation `docker run` uses."""
    from . import docker_shell
    files = rtm.context_files(state)
    env_map: dict[str, str | None] = {}
    for ef in _as_list(svc.get("env_file")):
        path = ef.get("path") if isinstance(ef, dict) else ef
        required = ef.get("required", True) if isinstance(ef, dict) else True
        node = files.get(docker_shell.fkey(state, str(path)))
        if node is None:
            if required is False:
                continue
            return None, f"env file {docker_shell.abspath(state, str(path))} not found: stat {docker_shell.abspath(state, str(path))}: no such file or directory"
        for e in cli.parse_env_file(node.get("content", "")):
            k, _, val = e.partition("=")
            env_map[k] = val
    env_map.update(_as_env_map(svc.get("environment")))
    sh_env = doc["_env"]
    env_list = []
    for k, v in env_map.items():
        if v is None:
            if k in sh_env:
                env_list.append(f"{k}={sh_env[k]}")
            continue
        env_list.append(f"{k}={v}")
    opts: dict[str, list[str]] = {"--env": env_list, "--network": ["bridge"]}
    ports = []
    for p in _as_list(svc.get("ports")):
        if isinstance(p, dict):
            pub = p.get("published", "")
            ip = p.get("host_ip")
            ports.append(f"{ip + ':' if ip else ''}{pub}:{p.get('target')}/{p.get('protocol', 'tcp')}" if pub != "" else f"{p.get('target')}/{p.get('protocol', 'tcp')}")
        else:
            ports.append(str(p))
    opts["--publish"] = ports
    vols, tmpfs = [], list(_as_list(svc.get("tmpfs")))
    for v in _as_list(svc.get("volumes")):
        if isinstance(v, dict):
            t = v.get("type", "volume")
            if t == "tmpfs":
                tmpfs.append(v["target"])
                continue
            src = v.get("source", "")
            vols.append(f"{src}:{v['target']}" + (":ro" if v.get("read_only") else "") if src else v["target"])
        else:
            vols.append(str(v))
    opts["--volume"] = vols
    opts["--tmpfs"] = tmpfs
    for k_c, flag in (("mem_limit", "--memory"), ("memswap_limit", "--memory-swap"), ("mem_reservation", "--memory-reservation"), ("cpus", "--cpus"),
                      ("cpu_shares", "--cpu-shares"), ("pids_limit", "--pids-limit"), ("user", "--user"), ("working_dir", "--workdir"),
                      ("hostname", "--hostname"), ("domainname", "--domainname"), ("stop_signal", "--stop-signal"), ("platform", "--platform"),
                      ("shm_size", "--shm-size"), ("pid", "--pid"), ("ipc", "--ipc"), ("mac_address", "--mac-address"), ("oom_score_adj", "--oom-score-adj")):
        if svc.get(k_c) is not None:
            opts[flag] = [str(svc[k_c])]
    lim = ((svc.get("deploy") or {}).get("resources") or {}).get("limits") or {}
    res = ((svc.get("deploy") or {}).get("resources") or {}).get("reservations") or {}
    if lim.get("memory") is not None:
        opts["--memory"] = [str(lim["memory"])]
    if lim.get("cpus") is not None:
        opts["--cpus"] = [str(lim["cpus"])]
    if lim.get("pids") is not None:
        opts["--pids-limit"] = [str(lim["pids"])]
    if res.get("memory") is not None:
        opts["--memory-reservation"] = [str(res["memory"])]
    if svc.get("restart") or (svc.get("deploy") or {}).get("restart_policy"):
        pol = svc.get("restart")
        if not pol:
            rp = (svc.get("deploy") or {}).get("restart_policy") or {}
            pol = {"any": "always", "on-failure": "on-failure", "none": "no"}.get(rp.get("condition", "any"), "always")
        opts["--restart"] = [str(pol)]
    if svc.get("stop_grace_period"):
        secs = rtm.parse_duration_s(svc["stop_grace_period"], 10)
        opts["--stop-timeout"] = [str(int(secs))]
    opts["--cap-add"] = [str(x) for x in _as_list(svc.get("cap_add"))]
    opts["--cap-drop"] = [str(x) for x in _as_list(svc.get("cap_drop"))]
    opts["--security-opt"] = [str(x) for x in _as_list(svc.get("security_opt"))]
    opts["--dns"] = [str(x) for x in _as_list(svc.get("dns"))]
    opts["--dns-search"] = [str(x) for x in _as_list(svc.get("dns_search"))]
    opts["--group-add"] = [str(x) for x in _as_list(svc.get("group_add"))]
    opts["--device"] = [str(x) for x in _as_list(svc.get("devices"))]
    opts["--expose"] = [str(x) for x in _as_list(svc.get("expose"))]
    eh = svc.get("extra_hosts")
    opts["--add-host"] = [f"{h}:{i}" for h, i in eh.items()] if isinstance(eh, dict) else [str(x).replace("=", ":", 1) if ":" not in str(x) else str(x) for x in _as_list(eh)]
    syc = svc.get("sysctls")
    opts["--sysctl"] = [f"{k}={v}" for k, v in syc.items()] if isinstance(syc, dict) else [str(x) for x in _as_list(syc)]
    ul = svc.get("ulimits") or {}
    opts["--ulimit"] = [f"{k}={v}" if not isinstance(v, dict) else f"{k}={v.get('soft')}:{v.get('hard')}" for k, v in ul.items()]
    lg = svc.get("logging") or {}
    if lg.get("driver"):
        opts["--log-driver"] = [str(lg["driver"])]
    opts["--log-opt"] = [f"{k}={v}" for k, v in (lg.get("options") or {}).items()]
    if svc.get("privileged"):
        opts["--privileged"] = ["true"]
    if svc.get("read_only"):
        opts["--read-only"] = ["true"]
    if svc.get("init"):
        opts["--init"] = ["true"]
    if svc.get("tty"):
        opts["--tty"] = ["true"]
    if svc.get("stdin_open"):
        opts["--interactive"] = ["true"]
    opts = {k: v for k, v in opts.items() if v}
    sink = Out()
    cfg = cli.build_container_cfg(state, opts, sink, name=None, compose=True)
    if cfg is None:
        msg = sink.lines[-1] if sink.lines else "invalid service configuration"
        return None, msg.replace("docker: Error response from daemon: ", "").replace("docker: ", "").rstrip(".")
    if svc.get("entrypoint") is not None:
        cfg["entrypoint_set"], cfg["entrypoint"] = True, _cmd_list(svc["entrypoint"]) or []
    cmd = _cmd_list(svc.get("command"))
    hc = svc.get("healthcheck")
    if hc:
        if hc.get("disable") or hc.get("test") in (["NONE"], "NONE"):
            cfg["healthcheck"] = {"test": ["NONE"]}
        else:
            t = hc.get("test")
            test = ["CMD-SHELL", t] if isinstance(t, str) else [str(x) for x in (t or [])]
            cfg["healthcheck"] = {"test": test, "interval": _dur(hc.get("interval")), "timeout": _dur(hc.get("timeout")),
                                  "start_period": _dur(hc.get("start_period")), "retries": hc.get("retries")}
    # named volumes belong to the project unless declared external / with an explicit name
    top_vols = doc.get("volumes") or {}
    for m in cfg["mounts"]:
        if m["type"] == "volume" and not m.get("anon"):
            decl = top_vols.get(m["source"])
            if m["source"] not in top_vols:
                return None, f"service \"{name}\" refers to undefined volume {m['source']}: invalid compose project"
            decl = decl or {}
            if decl.get("external"):
                if not rtm.find_volume(state, decl.get("name") or m["source"]):
                    return None, f"external volume \"{decl.get('name') or m['source']}\" not found"
                m["source"] = decl.get("name") or m["source"]
            else:
                m["source"] = decl.get("name") or f"{proj}_{m['source']}"
    # secrets: a read-only file at /run/secrets/<name>
    top_secrets = doc.get("secrets") or {}
    files = rtm.context_files(state)
    for sref in _as_list(svc.get("secrets")):
        sname = sref.get("source") if isinstance(sref, dict) else sref
        tgt = (sref.get("target") if isinstance(sref, dict) else None) or sname
        spec = top_secrets.get(sname)
        if spec is None:
            return None, f"service \"{name}\" refers to undefined secret {sname}: invalid compose project"
        content = None
        if spec.get("file"):
            node = files.get(docker_shell.fkey(state, str(spec["file"])))
            if node is None:
                return None, f"secret \"{sname}\": file {docker_shell.abspath(state, str(spec['file']))} not found"
            content = node["content"].rstrip("\n")
        elif spec.get("environment"):
            content = doc["_env"].get(spec["environment"], "")
        cfg["mounts"].append({"type": "secret", "source": sname, "target": tgt if tgt.startswith("/") else f"/run/secrets/{tgt}", "ro": True, "content": content or ""})
    labels = {"com.docker.compose.project": proj, "com.docker.compose.service": name, "com.docker.compose.oneoff": "False", "com.docker.compose.version": "2.23.0",
              "com.docker.compose.project.working_dir": PROJECT_DIR, "com.docker.compose.project.config_files": ",".join(f"{PROJECT_DIR}/{n}" for n in doc["_files"])}
    lab = svc.get("labels")
    if isinstance(lab, list):
        lab = dict(str(x).partition("=")[::2] for x in lab)
    labels.update({str(k): str(v) for k, v in (lab or {}).items()})
    cfg["labels"] = labels
    # networks
    net_mode = svc.get("network_mode")
    top_nets = doc.get("networks") or {}
    attach: dict[str, dict] = {}
    if net_mode:
        cfg["_net_mode"] = str(net_mode)
    else:
        nets = svc.get("networks")
        names = list(nets) if isinstance(nets, (list, dict)) and nets else ["default"]
        for n in names:
            conf = (nets.get(n) if isinstance(nets, dict) else None) or {}
            decl = top_nets.get(n) or {}
            if n != "default" and n not in top_nets:
                return None, f"service \"{name}\" refers to undefined network {n}: invalid compose project"
            real = decl.get("name") or (f"{proj}_default" if n == "default" else (n if decl.get("external") else f"{proj}_{n}"))
            attach[real] = {"aliases": [name] + [str(a) for a in (conf.get("aliases") or [])], "ip": conf.get("ipv4_address"), "decl": decl, "key": n}
    cfg["_attach"] = attach
    return (cfg, cmd), ""


def _ensure_networks(state: dict, proj: str, attach: dict, o: Out) -> bool:
    for real, spec in attach.items():
        if rtm.find_network(state, real):
            continue
        decl = spec["decl"] or {}
        if decl.get("external"):
            o.err(f"network {real} declared as external, but could not be found", 1)
            return False
        subnet = ""
        cfgs = ((decl.get("ipam") or {}).get("config")) or []
        if cfgs and isinstance(cfgs[0], dict):
            subnet = str(cfgs[0].get("subnet", ""))
        if subnet and cli._subnet_clash(state, subnet):
            o.err("failed to create network " + real + ": Error response from daemon: invalid pool request: Pool overlaps with other one on this address space", 1)
            return False
        net = rtm.new_network(state, real, decl.get("driver", "bridge"), subnet, bool(decl.get("internal")))
        net["labels"] = {"com.docker.compose.project": proj, "com.docker.compose.network": spec["key"]}
        net["attachable"] = bool(decl.get("attachable"))
        state.setdefault("networks", []).append(net)
        o.p(f" ✔ Network {real}  Created")
    return True


def container_name(proj: str, name: str, svc: dict, n: int = 1) -> str:
    return svc.get("container_name") or f"{proj}-{name}-{n}"


def _build_service_image(state: dict, proj: str, name: str, svc: dict, o: Out, force: bool, no_cache: bool = False, pull: bool = False, extra_args: dict | None = None) -> str | None:
    bconf = svc.get("build")
    ctx = bconf if isinstance(bconf, str) else (bconf or {}).get("context", ".")
    dockerfile = "Dockerfile" if isinstance(bconf, str) else (bconf or {}).get("dockerfile", "Dockerfile")
    target = None if isinstance(bconf, str) else (bconf or {}).get("target")
    bargs = {} if isinstance(bconf, str) else {k: ("" if v is None else str(v)) for k, v in _as_env_map((bconf or {}).get("args")).items() if v is not None}
    bargs.update(extra_args or {})
    tag = svc.get("image") or f"{proj}-{name}:latest"
    if not force and rtm.find_image(state, tag) is not None:
        return tag
    files = rtm.context_files(state)
    prefix = ""
    if ctx not in (".", "./", PROJECT_DIR):
        c2 = ctx.strip("./")
        if any(k.startswith(c2 + "/") for k in files):
            prefix = c2 + "/"
        else:
            o.err(f"failed to solve: build context \"{ctx}\" not found", 1)
            return None
    df = files.get(prefix + dockerfile) or files.get(dockerfile)
    if df is None:
        o.err(f"failed to solve: failed to read dockerfile: open {dockerfile}: no such file or directory", 1)
        return None
    plat = None if isinstance(bconf, str) else (bconf or {}).get("platform")
    r = rtm.build(state, df["content"], [tag], bargs, no_cache, target=target, platform=plat or svc.get("platform"), ctx_prefix=prefix, pull=pull, dockerfile_name=dockerfile)
    if not r["ok"]:
        o.p(f" ✘ Service {name}  Failed to build")
        for ln in r["log"]:
            o.p(ln)
        o.err("failed to solve: " + r["error"].replace("failed to solve: ", ""), 1)
        rtm.rt(state).setdefault("evidence", []).append({"kind": "build-fail", "target": r.get("failed_step", ""), "clock": rtm.rt(state).get("clock", 0)})
        return None
    rtm.add_image(state, r["image"], [tag])
    rtm.advance(state, int(r["seconds"]))
    o.p(f" ✔ Service {name}  Built")
    return tag


def _wait_healthy(state: dict, c: dict, timeout: int = 120) -> tuple[bool, str]:
    hc = rtm.health_cfg(state, c)
    if not hc:
        return False, f"container {c['shortName']} has no healthcheck configured"
    for _ in range(timeout):
        rtm.refresh_health(state, c)
        h = c["rtst"].get("health", {}).get("status")
        if c["state"] != "running":
            return False, f"container {c['shortName']} exited ({c['exitCode']})"
        if h == "healthy":
            return True, ""
        if h == "unhealthy":
            return False, f"container {c['shortName']} is unhealthy"
        rtm.advance(state, 1)
    return False, f"container {c['shortName']} is unhealthy"


def up_service(state: dict, proj: str, name: str, svc: dict, doc: dict, o: Out, opts: dict, replicas: int = 1) -> bool:
    res, err = service_cfg(state, proj, name, svc, doc, o)
    if res is None:
        o.err(err, 1)
        return False
    cfg0, cmd = res
    attach = cfg0.pop("_attach")
    net_mode = cfg0.pop("_net_mode", None)
    if not _ensure_networks(state, proj, attach, o):
        return False
    image_ref = svc.get("image")
    build_flag = _on(opts, "--build")
    if svc.get("build") is not None or image_ref is None:
        if not isinstance(svc.get("build"), (str, dict)):
            o.err(f"service \"{name}\" has neither an image nor a build context specified: invalid compose project", 1)
            return False
        if _on(opts, "--no-build") and rtm.find_image(state, svc.get("image") or f"{proj}-{name}:latest") is None:
            o.err(f"service \"{name}\" is missing the image and --no-build was set", 1)
            return False
        tag = _build_service_image(state, proj, name, svc, o, build_flag and not _on(opts, "--no-build"))
        if tag is None:
            return False
        image_ref = tag
    pull_pol = _opt(opts, "--pull", default=svc.get("pull_policy") or "missing")
    sink = Out()
    image = cli.ensure_image(state, image_ref, sink, auto_pull=pull_pol != "never", platform=svc.get("platform") if svc.get("platform") in cli.PLATFORMS else None)
    if image is None:
        msg = sink.lines[-1] if sink.lines else f"pull access denied for {image_ref}"
        o.err(f"Error response from daemon: {msg.split('Error response from daemon: ')[-1].replace('docker: ', '')}".replace(".\nSee 'docker run --help'.", "").rstrip("."), 1)
        return False
    for ln in sink.lines:
        if ln.startswith(("Unable to find", "Status", "Digest")) or ": Pulling" in ln:
            pass
    chash = rtm._h(json.dumps({"s": svc, "img": image["id"], "env": doc["_env"].get("COMPOSE_CFG", "")}, sort_keys=True, default=str))
    results = []
    for n in range(1, replicas + 1):
        cname = container_name(proj, name, svc, n)
        existing = rtm.find_container(state, cname)
        if existing is not None and existing["shortName"] != cname:
            existing = None
        cfg = copy.deepcopy(cfg0)
        cfg["labels"]["com.docker.compose.container-number"] = str(n)
        cfg["labels"]["com.docker.compose.config-hash"] = chash
        keep = _on(opts, "--no-recreate")
        if existing and not _on(opts, "--force-recreate") and (existing["cfg"].get("labels", {}).get("com.docker.compose.config-hash") == chash or keep):
            if existing["state"] not in ("running", "restarting"):
                ok, msg = rtm.boot(state, existing)
                o.p(f" ✔ Container {cname}  Started" if ok else f" ✘ Container {cname}  Error")
                if not ok:
                    o.err(msg.replace("Error response from daemon: ", ""), 1)
                    return False
            else:
                o.p(f" ✔ Container {cname}  Running")
            results.append(existing)
            continue
        recreated = False
        if existing:
            recreated = True
            if existing["state"] in ("running", "restarting"):
                rtm.stop_view(state, existing, 0)
            cli.remove_container(state, existing, True)
            rtm.evt(state, "container", "destroy", existing)
        net = next(iter(attach)) if attach else (net_mode or "bridge")
        cfg["_network"] = net if not net_mode else (net_mode if net_mode in ("host", "none") else net_mode.replace("service:", "container:"))
        cfg["_aliases"] = attach[net]["aliases"][:] if attach else []
        if net_mode and net_mode.startswith("service:"):
            tgt = container_name(proj, net_mode.split(":", 1)[1], (doc["services"].get(net_mode.split(":", 1)[1]) or {}), 1)
            cfg["_network"] = f"container:{tgt}"
        if attach and attach[net].get("ip"):
            cfg["_ip"] = attach[net]["ip"]
        if cfg["ports"] and replicas > 1:
            for p in cfg["ports"]:
                if n > 1 and p["host"]:
                    p["host"] = p["host"] + n - 1
        c = cli.create_container(state, cname, image, image_ref, cfg, cmd or [], o)
        if c is None:
            return False
        first = next(iter(attach)) if attach else None
        if first:
            c["cfg"]["networks"][first]["aliases"] = attach[first]["aliases"]
            for real, spec in list(attach.items())[1:]:
                rtm.attach_network(state, c, real, spec["aliases"])
                if spec.get("ip"):
                    c["nets_ip"][real] = spec["ip"]
        c["composeProject"], c["composeService"] = proj, name
        if _on(opts, "--no-start"):
            o.p(f" ✔ Container {cname}  Created")
            results.append(c)
            continue
        ok, msg = rtm.boot(state, c)
        rtm.evt(state, "container", "create", c)
        if not ok:
            o.p(f" ✘ Container {cname}  Error")
            o.err(msg.replace("Error response from daemon: ", ""), 1)
            return False
        o.p(f" ✔ Container {cname}  {'Recreated' if recreated else 'Started'}")
        results.append(c)
    return True


def _service_containers(state: dict, proj: str, names: list[str] | None = None) -> list[dict]:
    return [c for c in state.get("containers", []) if c.get("composeProject") == proj and (not names or c["composeService"] in names)]


def _ctx(state: dict, o: Out, flags: dict, need_doc: bool = True):
    files = list(flags.get("--file", []))
    envf = list(flags.get("--env-file", []))
    doc = load(state, o, files or None, envf or None)
    return doc


GLOBAL_FLAGS = Flags("compose", value="--file --env-file --project-name --profile --project-directory --ansi --progress --parallel", boolean="--compatibility --dry-run --verbose --help --version --all-resources",
                     alias={"-f": "--file", "-p": "--project-name", "-v": "--version"}, stop=True)


def cmd_compose(state: dict, args: list[str]) -> Out:
    o = Out()
    gopts, rest, err = GLOBAL_FLAGS.parse(args)
    if "--version" in gopts:
        return o.err("Docker Compose version v2.23.0", 0)
    if "--help" in gopts and not rest:
        return cli._out_help("compose")
    if err:
        return o.err(err, 125)
    if not rest:
        return cli._out_help("compose")
    sub, sargs = rest[0], rest[1:]
    if sub in ("-h", "--help"):
        return cli._out_help("compose")
    if sub == "version":
        o.p("Docker Compose version v2.23.0")
        return o
    verbs = ("up", "down", "ps", "ls", "logs", "config", "convert", "build", "pull", "push", "run", "exec", "start", "stop", "restart", "kill", "pause", "unpause",
             "rm", "top", "port", "images", "events", "create", "cp", "wait", "scale", "watch", "version")
    if sub not in verbs:
        return o.err(f"docker: 'compose {sub}' is not a docker command.\nSee 'docker compose --help'", 1)
    if sub == "watch":
        return o.err("docker compose watch: the `develop.watch` file sync needs a live file system and is not available in this lab terminal", 1)
    if sub == "ls":
        projs: dict[str, list[dict]] = {}
        for c in state.get("containers", []):
            if c.get("composeProject"):
                projs.setdefault(c["composeProject"], []).append(c)
        allf = "--all" in sargs or "-a" in sargs
        rows = []
        for pn, cs in sorted(projs.items()):
            run = sum(1 for c in cs if c["state"] == "running")
            ex = sum(1 for c in cs if c["state"] == "exited")
            if not run and not allf:
                continue
            status = ", ".join(x for x in ([f"running({run})"] if run else []) + ([f"exited({ex})"] if ex else []))
            rows.append([pn, status, cs[0]["cfg"]["labels"].get("com.docker.compose.project.config_files", "")])
        o.p(cli.table(rows, ["NAME", "STATUS", "CONFIG FILES"]))
        return o
    doc = load(state, o, list(gopts.get("--file", [])) or None, list(gopts.get("--env-file", [])) or None, interpolate=(sub != "config" or "--no-interpolate" not in sargs))
    if doc is None:
        return o
    proj = project_name(state, doc, _opt(gopts, "--project-name"))
    profiles = active_profiles(state, list(gopts.get("--profile", [])), doc)
    services = doc["services"]
    handler = {"up": _up, "down": _down, "ps": _ps, "logs": _logs, "config": _config, "convert": _config, "build": _build, "pull": _pull, "push": _push, "run": _run, "exec": _exec,
               "start": _lifecycle, "stop": _lifecycle, "restart": _lifecycle, "kill": _lifecycle, "pause": _lifecycle, "unpause": _lifecycle, "rm": _rm, "top": _top, "port": _port,
               "images": _images, "events": _events, "create": _up, "cp": _cp, "wait": _wait, "scale": _scale}[sub]
    res = handler(state, o, sub, sargs, doc, proj, profiles)
    return res if res is not None else o


def _parse(sub: str, sargs: list[str], value: str = "", boolean: str = "", alias: dict | None = None, stop: bool = False):
    return Flags(f"compose {sub}", value=value, boolean=boolean + " --help", alias=alias, stop=stop).parse(sargs)


def _selected(doc: dict, profiles: set[str], targets: list[str], o: Out) -> list[str] | None:
    for t in targets:
        if t not in doc["services"]:
            o.err(f"no such service: {t}", 1)
            return None
    return enabled_services(doc, profiles, targets)


def _up(state, o, sub, sargs, doc, proj, profiles):
    opts, pos, err = _parse(sub, sargs, value="--scale --pull --wait-timeout --timeout --attach --no-attach --exit-code-from",
                            boolean="--detach --build --no-build --force-recreate --no-recreate --no-deps --remove-orphans --wait --abort-on-container-exit --abort-on-container-failure "
                                    "--renew-anon-volumes --no-start --quiet-pull --no-color --no-log-prefix --menu --watch --always-recreate-deps --yes --attach-dependencies",
                            alias={"-d": "--detach", "-V": "--renew-anon-volumes", "-t": "--timeout"})
    if err:
        return o.err(err, 125)
    if "--help" in opts:
        return cli._out_help("compose")
    services = doc["services"]
    enabled = _selected(doc, profiles, pos, o)
    if enabled is None:
        return o
    wanted = set(enabled)
    if pos:
        wanted = set()
        stack = list(pos)
        while stack and not _on(opts, "--no-deps") or stack and not wanted:
            n = stack.pop()
            if n in wanted:
                continue
            wanted.add(n)
            if not _on(opts, "--no-deps"):
                for dep in dep_map(services[n]):
                    if dep in services and dep not in enabled and dep not in pos:
                        o.err(f"service \"{n}\" depends on undefined service \"{dep}\": invalid compose project", 1)
                        return o
                    stack.append(dep)
            if _on(opts, "--no-deps"):
                break
        if _on(opts, "--no-deps"):
            wanted = set(pos)
    order = _topo(services, [n for n in services if n in wanted], o, relaxed=_on(opts, "--no-deps"))
    if order is None:
        return o
    scale = {}
    for sc in opts.get("--scale", []):
        k, _, v = sc.partition("=")
        if k not in services or not v.isdigit():
            return o.err(f"invalid scale {sc}: no such service" if k not in services else f"invalid scale {sc}", 1)
        scale[k] = int(v)
    for volname, spec in (doc.get("volumes") or {}).items():
        spec = spec or {}
        if spec.get("external"):
            continue
        real = spec.get("name") or f"{proj}_{volname}"
        if not rtm.find_volume(state, real):
            v = rtm.new_volume(state, real)
            v["labels"] = {"com.docker.compose.project": proj, "com.docker.compose.volume": volname}
            vo = spec.get("driver_opts") or {}
            if vo:
                v["options"] = {str(k): str(x) for k, x in vo.items()}
            state.setdefault("volumes", []).append(v)
            o.p(f" ✔ Volume {real}  Created")
    if _on(opts, "--remove-orphans"):
        for c in _service_containers(state, proj):
            if c["composeService"] not in services:
                if c["state"] in ("running", "restarting"):
                    rtm.stop_view(state, c, 0)
                cli.remove_container(state, c, True)
                o.p(f" ✔ Container {c['shortName']}  Removed")
    for n in order:
        for dep, cond in dep_map(services[n]).items():
            if dep not in wanted:
                continue
            dc = rtm.find_container(state, container_name(proj, dep, services[dep], 1))
            if dc is None:
                continue
            if cond == "service_healthy":
                ok, why = _wait_healthy(state, dc, int(_opt(opts, "--wait-timeout", default="120")) if _opt(opts, "--wait-timeout", default="120").isdigit() else 120)
                if not ok:
                    o.p(f" ✘ Container {dc['shortName']}  Error")
                    o.err(f"dependency failed to start: {why}", 1)
                    return o
                o.p(f" ✔ Container {dc['shortName']}  Healthy")
            elif cond == "service_completed_successfully":
                rtm.advance(state, 2)
                if dc["state"] != "exited" or dc["exitCode"] != 0:
                    o.err(f"dependency failed to start: container {dc['shortName']} exited ({dc['exitCode']})" if dc["state"] == "exited" else f"dependency failed to start: container {dc['shortName']} is not completed", 1)
                    return o
        reps = scale.get(n) or int(services[n].get("scale") or ((services[n].get("deploy") or {}).get("replicas") or 1))
        if not up_service(state, proj, n, services[n], doc, o, opts, replicas=reps):
            return o
    if _on(opts, "--wait") and not _on(opts, "--no-start"):
        rtm.advance(state, 3)
        for n in order:
            for c in _service_containers(state, proj, [n]):
                if c["state"] != "running":
                    o.err(f"container {c['shortName']} exited ({c['exitCode']})" if c["state"] == "exited" else f"container {c['shortName']} is {c['state']}", 1)
                    return o
                if rtm.health_cfg(state, c):
                    ok, why = _wait_healthy(state, c)
                    if not ok:
                        o.err(f"container {c['shortName']} is unhealthy" if "unhealthy" in why else why, 1)
                        return o
    if not _on(opts, "--detach") and not _on(opts, "--no-start") and sub == "up":
        for n in order:
            for c in _service_containers(state, proj, [n]):
                for ln in c["rtst"].get("logs", [])[-10:]:
                    o.p(f"{c['shortName']}  | {ln}")
        o.err("(lab terminal: docker compose up without -d stays attached until Ctrl-C; the containers keep running here. Use -d next time.)", 0)
    evidence(state, "compose-up", proj)
    return None


def _scale(state, o, sub, sargs, doc, proj, profiles):
    pairs = [a for a in sargs if "=" in a]
    if not pairs:
        return o.err("docker compose scale requires SERVICE=NUM", 1)
    return _up(state, o, "up", ["-d"] + sum([["--scale", p] for p in pairs], []) + [p.split("=")[0] for p in pairs], doc, proj, profiles)


def _down(state, o, sub, sargs, doc, proj, profiles):
    opts, pos, err = _parse(sub, sargs, value="--rmi --timeout", boolean="--volumes --remove-orphans", alias={"-v": "--volumes", "-t": "--timeout"})
    if err:
        return o.err(err, 125)
    cs = _service_containers(state, proj, pos or None)
    for c in reversed(cs):
        if c["state"] in ("running", "restarting"):
            rtm.deliver_signal(state, c, "TERM", timeout=int(_opt(opts, "--timeout")) if (_opt(opts, "--timeout") or "").isdigit() else None)
            o.p(f" ✔ Container {c['shortName']}  Stopped")
        cli.remove_container(state, c, True)
        rtm.evt(state, "container", "destroy", c)
        o.p(f" ✔ Container {c['shortName']}  Removed")
    if not pos:
        for n in [n for n in state.get("networks", []) if (n.get("labels") or {}).get("com.docker.compose.project") == proj and not n["containers"]]:
            state["networks"] = [x for x in state["networks"] if x is not n]
            o.p(f" ✔ Network {n['name']}  Removed")
        for n in [n for n in state.get("networks", []) if n["name"] == f"{proj}_default" and not n["containers"]]:
            state["networks"] = [x for x in state["networks"] if x is not n]
            o.p(f" ✔ Network {n['name']}  Removed")
    if _on(opts, "--volumes") and not pos:
        used = {m["source"] for c in state.get("containers", []) for m in c["cfg"].get("mounts", []) if m["type"] == "volume"}
        for v in [v for v in state.get("volumes", []) if (v.get("labels") or {}).get("com.docker.compose.project") == proj and v["name"] not in used]:
            state["volumes"] = [x for x in state["volumes"] if x is not v]
            o.p(f" ✔ Volume {v['name']}  Removed")
    if _opt(opts, "--rmi") in ("all", "local"):
        used = {c["cfg"]["image_id"] for c in state.get("containers", [])}
        for n, sv in doc["services"].items():
            tag = sv.get("image") or f"{proj}-{n}:latest"
            if _opt(opts, "--rmi") == "local" and sv.get("image") and sv.get("build") is None:
                continue
            img = rtm.find_image(state, tag)
            if img and img["id"] not in used:
                state["images"] = [i for i in state["images"] if i is not img]
                o.p(f" ✔ Image {tag}  Removed")
    return None


def _fmt_ports(state: dict, c: dict) -> str:
    return cli.ports_str(c, state)


def _ps(state, o, sub, sargs, doc, proj, profiles):
    opts, pos, err = _parse(sub, sargs, value="--format --filter --status", boolean="--all --quiet --services --no-trunc --orphans", alias={"-a": "--all", "-q": "--quiet"})
    if err:
        return o.err(err, 125)
    cs = _service_containers(state, proj, pos or None)
    if _opt(opts, "--status"):
        cs = [c for c in cs if rtm.state_name(c) == _opt(opts, "--status")]
    elif not _on(opts, "--all"):
        cs = [c for c in cs if c["state"] in ("running", "restarting", "paused")]
    if _on(opts, "--services"):
        for n in dict.fromkeys(c["composeService"] for c in cs):
            o.p(n)
        return o
    if _on(opts, "--quiet"):
        for c in cs:
            o.p(c["id"])
        return o
    fmt = _opt(opts, "--format")
    if fmt == "json":
        o.p(json.dumps([{"ID": c["id"], "Name": c["shortName"], "Image": c["image"], "Service": c["composeService"], "State": rtm.state_name(c), "Status": c["status"],
                         "Health": c["rtst"].get("health", {}).get("status", "") if rtm.health_cfg(state, c) else "", "ExitCode": c["exitCode"]} for c in cs]))
        return o
    rows = [[c["shortName"], c["image"], '"' + " ".join(rtm.argv_for(state, c))[:18] + '"', c["composeService"], rtm.human_ago(rtm.rt(state).get("clock", 0) - int(c["rtst"].get("created_at", 0))) + " ago", c["status"], _fmt_ports(state, c)] for c in cs]
    o.p(cli.table(rows, ["NAME", "IMAGE", "COMMAND", "SERVICE", "CREATED", "STATUS", "PORTS"]))
    evidence(state, "compose-ps", proj)
    return None


def _logs(state, o, sub, sargs, doc, proj, profiles):
    opts, pos, err = _parse(sub, sargs, value="--tail --since --until --index", boolean="--follow --timestamps --no-color --no-log-prefix --dry-run", alias={"-f": "--follow", "-t": "--timestamps", "-n": "--tail"})
    if err:
        return o.err(err, 125)
    for t in pos:
        if t not in doc["services"]:
            return o.err(f"no such service: {t}", 1)
    tail = _opt(opts, "--tail", default="all")
    for c in _service_containers(state, proj, pos or None):
        lines = rtm.log_lines(state, c)
        if tail != "all" and tail.isdigit():
            lines = lines[-int(tail):] if int(tail) else []
        for ln in lines:
            o.p(("" if _on(opts, "--no-log-prefix") else f"{c['shortName']}  | ") + ln)
    evidence(state, "compose-logs", ",".join(pos) or proj)
    return None


def _normalize_for_config(doc: dict, proj: str) -> dict:
    out = {"name": proj, "services": {}}
    for n, sv in doc["services"].items():
        s = copy.deepcopy(sv)
        if "environment" in s:
            s["environment"] = {k: ("" if v is None else v) for k, v in _as_env_map(s["environment"]).items()}
        if "ports" in s:
            pl = []
            for p in _as_list(s["ports"]):
                if isinstance(p, dict):
                    pl.append(p)
                    continue
                rows, _ = cli._parse_publish_all(str(p), set())
                for r in rows:
                    pl.append({"mode": "ingress", **({"host_ip": r["ip"]} if r["ip"] != "0.0.0.0" else {}), "target": r["container"], "published": str(r["host"]) if "::" not in str(p) and str(p).count(":") else "", "protocol": r["protocol"]})
            s["ports"] = pl
        if "depends_on" in s:
            s["depends_on"] = {k: {"condition": v.get("condition", "service_started"), "required": v.get("required", True)} for k, v in dep_map_full(s["depends_on"]).items()}
        if isinstance(s.get("build"), str):
            s["build"] = {"context": PROJECT_DIR + ("" if s["build"] in (".", "./") else "/" + s["build"].strip("./"))}
        elif isinstance(s.get("build"), dict):
            s["build"] = {**s["build"], "context": PROJECT_DIR + ("" if s["build"].get("context", ".") in (".", "./") else "/" + str(s["build"]["context"]).strip("./"))}
        if "networks" not in s:
            s["networks"] = {"default": None}
        elif isinstance(s["networks"], list):
            s["networks"] = {k: None for k in s["networks"]}
        if "volumes" in s:
            vl = []
            for v in _as_list(s["volumes"]):
                if isinstance(v, dict):
                    vl.append(v)
                    continue
                parts = str(v).split(":")
                if len(parts) >= 2:
                    src = parts[0]
                    bind = src.startswith(("/", ".", "~"))
                    vl.append({"type": "bind" if bind else "volume", "source": (posixpath.normpath(posixpath.join(PROJECT_DIR, src)) if bind else src), "target": parts[1], **({"read_only": True} if "ro" in parts[2:] else {}),
                               **({"bind": {"create_host_path": True}} if bind else {})})
                else:
                    vl.append({"type": "volume", "target": parts[0]})
            s["volumes"] = vl
        if s.get("restart") is None:
            s.pop("restart", None)
        out["services"][n] = {k: s[k] for k in sorted(s)}
    nets = {"default": {"name": f"{proj}_default"}}
    for n, spec in (doc.get("networks") or {}).items():
        spec = dict(spec or {})
        spec.setdefault("name", spec.get("name") or (n if spec.get("external") else f"{proj}_{n}"))
        nets[n] = spec
    used = {k for sv in out["services"].values() for k in (sv.get("networks") or {})}
    out["networks"] = {k: v for k, v in nets.items() if k in used or k != "default"}
    if doc.get("volumes"):
        out["volumes"] = {n: {**(spec or {}), "name": (spec or {}).get("name") or (n if (spec or {}).get("external") else f"{proj}_{n}")} for n, spec in doc["volumes"].items()}
    for k in ("secrets", "configs"):
        if doc.get(k):
            out[k] = doc[k]
    return out


def _config(state, o, sub, sargs, doc, proj, profiles):
    opts, pos, err = _parse(sub, sargs, value="--format --output --profile --hash", boolean="--quiet --services --volumes --images --profiles --no-interpolate --resolve-image-digests --no-normalize --no-consistency --environment --no-path-resolution", alias={"-q": "--quiet", "-o": "--output"})
    if err:
        return o.err(err, 125)
    services = doc["services"]
    en = enabled_services(doc, profiles, pos)
    evidence(state, "compose-config", proj)
    if _on(opts, "--quiet"):
        return o
    if _on(opts, "--services"):
        for n in en:
            o.p(n)
        return o
    if _on(opts, "--profiles"):
        for p in sorted({p for sv in services.values() for p in _as_list(sv.get("profiles"))}):
            o.p(p)
        return o
    if _on(opts, "--volumes"):
        for n in (doc.get("volumes") or {}):
            o.p(n)
        return o
    if _on(opts, "--images"):
        for n in en:
            o.p(services[n].get("image") or f"{proj}-{n}")
        return o
    norm = _normalize_for_config({**doc, "services": {n: services[n] for n in en}}, proj)
    if _opt(opts, "--format") == "json":
        o.p(json.dumps(norm, indent=2, default=str))
    else:
        o.p(yaml.safe_dump(norm, sort_keys=False, default_flow_style=False).rstrip())
    evidence(state, "compose-config", proj)
    return None


def _build(state, o, sub, sargs, doc, proj, profiles):
    opts, pos, err = _parse(sub, sargs, value="--build-arg --progress --ssh --memory", boolean="--no-cache --pull --quiet --push --with-dependencies", alias={"-q": "--quiet", "-m": "--memory"})
    if err:
        return o.err(err, 125)
    en = _selected(doc, profiles, pos, o)
    if en is None:
        return o
    bargs = dict(a.partition("=")[::2] for a in opts.get("--build-arg", []))
    built = False
    for n in en:
        if pos and n not in pos:
            continue
        svc = doc["services"][n]
        if svc.get("build") is None:
            continue
        sink = Out()
        tag = _build_service_image(state, proj, n, svc, sink, True, _on(opts, "--no-cache"), _on(opts, "--pull"), bargs)
        o.lines += sink.lines
        o.elines |= {len(o.lines) - len(sink.lines) + k for k in sink.elines}
        if tag is None:
            o.code = 1
            return o
        built = True
    if not built:
        o.err("no service selected to build" if pos else "", 0)
    return None


def _pull(state, o, sub, sargs, doc, proj, profiles):
    opts, pos, err = _parse(sub, sargs, value="--policy", boolean="--quiet --ignore-pull-failures --include-deps --ignore-buildable", alias={"-q": "--quiet"})
    if err:
        return o.err(err, 125)
    en = _selected(doc, profiles, pos, o)
    if en is None:
        return o
    for n in en:
        if pos and n not in pos:
            continue
        svc = doc["services"][n]
        ref = svc.get("image")
        if not ref:
            continue
        sink = Out()
        repo, tag = rtm.split_ref(ref)
        if cli.registry_host_of(repo):
            row = cli.pull_from_registry(state, ref, sink)
        else:
            spec = rtm.hub_lookup(repo, tag)
            row = None
            if spec is None:
                sink.err(f"pull access denied for {repo}, repository does not exist or may require 'docker login'", 1)
            else:
                short = repo.split("/")[-1] if repo.startswith(("docker.io/", "library/")) else repo
                state["images"] = [i for i in state.get("images", []) if not (i["repository"] == short and i["tag"] == tag)]
                state["images"].append(rtm.image_from_hub(state, short, tag))
                row = True
        if row:
            o.p(f" ✔ Image {ref}  Pulled")
        else:
            msg = (sink.lines[-1] if sink.lines else "pull failed").replace("Error response from daemon: ", "")
            o.p(f" ✘ Image {ref}  Error")
            if not _on(opts, "--ignore-pull-failures"):
                o.err(f"Error response from daemon: {msg}", 1)
                return o
    return None


def _push(state, o, sub, sargs, doc, proj, profiles):
    opts, pos, err = _parse(sub, sargs, boolean="--quiet --ignore-push-failures --include-deps", alias={"-q": "--quiet"})
    for n in doc["services"]:
        if pos and n not in pos:
            continue
        ref = doc["services"][n].get("image")
        if not ref:
            continue
        res = cli.cmd_push(state, [ref])
        o.lines += res.lines
        o.elines |= {len(o.lines) - len(res.lines) + k for k in res.elines}
        if res.code:
            o.code = res.code
            return o
    return None


def _run(state, o, sub, sargs, doc, proj, profiles):
    opts, rest, err = _parse(sub, sargs, value="--entrypoint --env --user --workdir --publish --name --volume --label --use-aliases-x", boolean="--rm --detach --no-deps --service-ports --build --interactive --tty --no-TTY --quiet-pull --remove-orphans --use-aliases",
                             alias={"-e": "--env", "-u": "--user", "-w": "--workdir", "-p": "--publish", "-v": "--volume", "-d": "--detach", "-T": "--no-TTY", "-i": "--interactive", "-t": "--tty", "-l": "--label"}, stop=True)
    if err:
        return o.err(err, 125)
    if not rest:
        return o.err("\"docker compose run\" requires at least 1 argument.", 1)
    svc_name, cmd = rest[0], rest[1:]
    if svc_name not in doc["services"]:
        return o.err(f"no such service: {svc_name}", 1)
    services = doc["services"]
    svc = copy.deepcopy(services[svc_name])
    if not _on(opts, "--no-deps"):
        order = _topo(services, list(services), Out()) or []
        deps = []
        stack = list(dep_map(svc))
        while stack:
            d = stack.pop()
            if d in deps:
                continue
            deps.append(d)
            stack += list(dep_map(services.get(d, {})))
        for n in [x for x in order if x in deps]:
            if not up_service(state, proj, n, services[n], doc, o, {"--detach": ["true"]}):
                return o
            c = rtm.find_container(state, container_name(proj, n, services[n], 1))
            if c is not None and dep_map(svc).get(n) == "service_healthy":
                ok, why = _wait_healthy(state, c)
                if not ok:
                    o.err(f"dependency failed to start: {why}", 1)
                    return o
    if opts.get("--env"):
        svc["environment"] = {**_as_env_map(svc.get("environment")), **_as_env_map(opts["--env"])}
    if _opt(opts, "--user"):
        svc["user"] = _opt(opts, "--user")
    if _opt(opts, "--workdir"):
        svc["working_dir"] = _opt(opts, "--workdir")
    if _opt(opts, "--entrypoint") is not None:
        svc["entrypoint"] = _opt(opts, "--entrypoint")
    if cmd:
        svc["command"] = cmd
    if not _on(opts, "--service-ports") and not opts.get("--publish"):
        svc["ports"] = []
    else:
        svc["ports"] = list(_as_list(svc.get("ports"))) + list(opts.get("--publish", []))
    if opts.get("--volume"):
        svc["volumes"] = list(_as_list(svc.get("volumes"))) + list(opts["--volume"])
    run_id = rtm._h("run", rtm.rt(state).get("seq", 0), svc_name)[:12]
    oneoff = f"{proj}-{svc_name}-run-{run_id}"
    svc["container_name"] = _opt(opts, "--name") or oneoff
    sink = Out()
    res, e = service_cfg(state, proj, svc_name, svc, doc, sink)
    if res is None:
        return o.err(e, 1)
    cfg, command = res
    attach = cfg.pop("_attach")
    cfg.pop("_net_mode", None)
    if not _ensure_networks(state, proj, attach, o):
        return o
    cfg["labels"]["com.docker.compose.oneoff"] = "True"
    image_ref = svc.get("image") or f"{proj}-{svc_name}:latest"
    if svc.get("build") is not None and (_on(opts, "--build") or rtm.find_image(state, image_ref) is None):
        if _build_service_image(state, proj, svc_name, svc, o, True) is None:
            return o
    image = cli.ensure_image(state, image_ref, Out())
    if image is None:
        return o.err(f"pull access denied for {image_ref}, repository does not exist or may require 'docker login'", 1)
    net = next(iter(attach))
    cfg["_network"], cfg["_aliases"] = net, []
    cfg["rm"] = _on(opts, "--rm")
    c = cli.create_container(state, svc["container_name"], image, image_ref, cfg, command or [], o)
    if c is None:
        return o
    for real, spec in list(attach.items())[1:]:
        rtm.attach_network(state, c, real, [])
    c["composeProject"], c["composeService"] = proj, svc_name
    ok, msg = rtm.boot(state, c)
    if not ok:
        return o.err(msg.replace("Error response from daemon: ", ""), 1)
    if _on(opts, "--detach"):
        o.p(c["shortName"])
        return None
    for ln in c["rtst"].get("logs", []):
        o.p(ln)
    if c["state"] == "running":
        o.err("(lab terminal: the one-off container keeps running in the foreground; stop it with docker stop " + c["shortName"] + ")", 0)
        return None
    o.code = c["exitCode"]
    if _on(opts, "--rm") and c["state"] == "exited":
        cli.remove_container(state, c, True)
    return None


def _exec(state, o, sub, sargs, doc, proj, profiles):
    opts, rest, err = _parse(sub, sargs, value="--env --user --workdir --index", boolean="--detach --no-TTY --privileged --interactive --tty", alias={"-e": "--env", "-u": "--user", "-w": "--workdir", "-d": "--detach", "-T": "--no-TTY", "-i": "--interactive", "-t": "--tty"}, stop=True)
    if err:
        return o.err(err, 125)
    if len(rest) < 2:
        return o.err("\"docker compose exec\" requires at least 2 arguments.", 1)
    cs = _service_containers(state, proj, [rest[0]])
    if rest[0] not in doc["services"]:
        return o.err(f"no such service: {rest[0]}", 1)
    idx = int(_opt(opts, "--index", default="1"))
    c = next((c for c in cs if c["labels"].get("com.docker.compose.container-number", "1") == str(idx) or True), None)
    running = [c for c in cs if c["state"] == "running"]
    if not running:
        return o.err(f"service \"{rest[0]}\" is not running", 1)
    c = running[min(idx, len(running)) - 1]
    argv = []
    for k in ("--user", "--workdir"):
        if _opt(opts, k):
            argv += [k, _opt(opts, k)]
    for e in opts.get("--env", []):
        argv += ["--env", e]
    if _on(opts, "--detach"):
        argv.append("--detach")
    return cli.cmd_exec(state, argv + [c["shortName"]] + rest[1:])


def _lifecycle(state, o, sub, sargs, doc, proj, profiles):
    opts, pos, err = _parse(sub, sargs, value="--timeout --signal", boolean="--wait", alias={"-t": "--timeout", "-s": "--signal"})
    if err:
        return o.err(err, 125)
    for t in pos:
        if t not in doc["services"]:
            return o.err(f"no such service: {t}", 1)
    cs = _service_containers(state, proj, pos or None)
    verb_map = {"stop": "Stopped", "start": "Started", "restart": "Restarted", "kill": "Killed", "pause": "Paused", "unpause": "Unpaused"}
    for c in cs:
        if sub in ("stop", "restart", "kill") and c["state"] in ("running", "restarting"):
            rtm.deliver_signal(state, c, _opt(opts, "--signal", default="KILL" if sub == "kill" else "TERM"), kill=sub == "kill", timeout=int(_opt(opts, "--timeout")) if (_opt(opts, "--timeout") or "").isdigit() else None)
            if sub != "restart":
                c["cfg"]["_stopped_by_user"] = True
        if sub in ("start", "restart"):
            c["rtst"]["restarts"] = 0
            c["cfg"].pop("_stopped_by_user", None)
            if not cli.start_container(state, c, o):
                return o
        if sub in ("pause", "unpause"):
            sub_o = cli.cmd_pause(state, [c["shortName"]], unpause=sub == "unpause")
            if sub_o.code:
                o.lines += sub_o.lines
                o.code = 1
                return o
        o.p(f" ✔ Container {c['shortName']}  {verb_map[sub]}")
    return None


def _rm(state, o, sub, sargs, doc, proj, profiles):
    opts, pos, err = _parse(sub, sargs, boolean="--force --stop --volumes", alias={"-f": "--force", "-s": "--stop", "-v": "--volumes"})
    if err:
        return o.err(err, 125)
    cs = [c for c in _service_containers(state, proj, pos or None) if c["state"] != "running" or _on(opts, "--stop")]
    if not cs:
        return o.err("No stopped containers", 0)
    if not _on(opts, "--force"):
        o.p("Going to remove " + ", ".join(c["shortName"] for c in cs) + "\nAre you sure? [yN] ")
        return o.err("(lab terminal: no TTY to answer the prompt; re-run with -f)", 1)
    for c in cs:
        if c["state"] == "running":
            rtm.stop_view(state, c, 0)
        cli.remove_container(state, c, True)
        o.p(f" ✔ Container {c['shortName']}  Removed")
    return None


def _top(state, o, sub, sargs, doc, proj, profiles):
    for c in _service_containers(state, proj, [a for a in sargs if not a.startswith("-")] or None):
        if c["state"] == "running":
            o.p(c["shortName"])
            sub_o = cli.cmd_top(state, [c["shortName"]])
            o.lines += sub_o.lines
            o.p("")
    return None


def _port(state, o, sub, sargs, doc, proj, profiles):
    pos = [a for a in sargs if not a.startswith("-")]
    if len(pos) != 2:
        return o.err("\"docker compose port\" requires exactly 2 arguments: SERVICE PRIVATE_PORT", 1)
    cs = _service_containers(state, proj, [pos[0]])
    if not cs:
        return o.err(f"no container found for service \"{pos[0]}\"", 1)
    for p in cs[0]["cfg"].get("ports", []):
        if str(p["container"]) == pos[1].split("/")[0]:
            o.p(f"{p.get('ip', '0.0.0.0')}:{p['host']}")
            return None
    return o.err("0.0.0.0:0", 1)


def _images(state, o, sub, sargs, doc, proj, profiles):
    rows = []
    for c in _service_containers(state, proj, [a for a in sargs if not a.startswith("-")] or None):
        img = rtm.find_image_by_id(state, c["cfg"]["image_id"]) or {"sizeMb": 0}
        repo, tag = rtm.split_ref(c["image"])
        rows.append([c["shortName"], repo, tag, c["imageId"].replace("sha256:", "")[:12], f"{img['sizeMb']}MB"])
    o.p(cli.table(rows, ["CONTAINER", "REPOSITORY", "TAG", "IMAGE ID", "SIZE"]))
    return None


def _events(state, o, sub, sargs, doc, proj, profiles):
    evs = [e for e in rtm.rt(state).get("events_log", []) if any(e["name"] == c["shortName"] for c in _service_containers(state, proj))]
    for e in evs[-20:]:
        o.p(f"{rtm.iso(int(e['t']))} container {e['action']} {e['id']} (name={e['name']})")
    return None


def _cp(state, o, sub, sargs, doc, proj, profiles):
    pos = [a for a in sargs if not a.startswith("-")]
    if len(pos) != 2:
        return o.err("\"docker compose cp\" requires exactly 2 arguments", 1)
    conv = []
    for p in pos:
        if ":" in p and not p.startswith(("/", ".")):
            svc, _, path = p.partition(":")
            cs = _service_containers(state, proj, [svc])
            if not cs:
                return o.err(f"no container found for service \"{svc}\"", 1)
            conv.append(f"{cs[0]['shortName']}:{path}")
        else:
            conv.append(p)
    res = cli.cmd_cp(state, conv)
    o.lines += res.lines
    o.elines |= res.elines
    o.code = res.code
    return None


def _wait(state, o, sub, sargs, doc, proj, profiles):
    for c in _service_containers(state, proj, [a for a in sargs if not a.startswith("-")] or None):
        if c["state"] == "exited":
            o.p(str(c["exitCode"]))
    return None
