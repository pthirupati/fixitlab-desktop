"""A `docker` command line over the container-runtime model in `docker_rt`.

`run_line(state, line)` parses one typed line and returns {"exit": int, "out": str}. It supports the commands the
labs need with their real flags and messages; anything else answers honestly that it is not available in this lab
environment instead of pretending to work. Flags that the real CLI rejects are rejected here too.
"""

from __future__ import annotations

import copy
import fnmatch
import json
import posixpath
import re
import shlex
from typing import Any

import yaml

from . import docker_rt as rtm
from .docker_tmpl import GoStruct

PROJECT_DIR = "/srv/app"
REG_HOST_DEFAULT = "registry.local:5000"
UNSUPPORTED = ("import", "secret", "config", "context", "trust", "plugin", "manifest", "scout",
               "search", "checkpoint", "sbom", "init", "debug", "model")


class Out:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.elines: set[int] = set()   # indexes of lines written to stderr (a pipe does not carry them)
        self.code = 0

    def p(self, s: str = "") -> None:
        self.lines.append(s)

    def err(self, s: str, code: int = 1) -> "Out":
        self.elines.add(len(self.lines))
        self.lines.append(s)
        self.code = code
        return self

    def result(self) -> dict:
        return {"exit": self.code, "out": "\n".join(self.lines)}


def full_id(c: dict) -> str:
    return (c["id"] + rtm._h("full", c["id"]))[:64]


def evidence(state: dict, kind: str, target: str = "") -> None:
    ev = rtm.rt(state).setdefault("evidence", [])
    ev.append({"kind": kind, "target": target, "clock": rtm.rt(state).get("clock", 0)})
    del ev[:-200]


# ── flag parsing ────────────────────────────────────────────────────────────

class Flags:
    """Declarative flag table for one docker verb: canonical `--long` names, short aliases, value or boolean."""

    def __init__(self, cmd: str, value: str = "", boolean: str = "", alias: dict | None = None, stop: bool = False,
                 repeat: bool = True) -> None:
        self.cmd = cmd
        self.value = set(value.split())
        self.boolean = set(boolean.split())
        self.alias = dict(alias or {})
        self.stop = stop

    def parse(self, args: list[str]) -> tuple[dict, list[str], str]:
        opts: dict[str, list[str]] = {}
        pos: list[str] = []
        i = 0
        while i < len(args):
            a = args[i]
            if a == "--":
                pos += args[i + 1:]
                break
            if not a.startswith("-") or a == "-":
                pos.append(a)
                if self.stop:
                    pos += args[i + 1:]
                    break
                i += 1
                continue
            if a.startswith("--"):
                key, eq, val = a.partition("=")
                key = self.alias.get(key, key)
                if key in self.boolean:
                    opts.setdefault(key, []).append(val if eq else "true")
                elif key in self.value:
                    if not eq:
                        i += 1
                        if i >= len(args):
                            return opts, pos, f"flag needs an argument: '{key}'"
                        val = args[i]
                    opts.setdefault(key, []).append(val)
                elif key == "--help":
                    opts["--help"] = ["true"]
                else:
                    return opts, pos, f"unknown flag: {key}\nSee 'docker {self.cmd} --help'."
                i += 1
                continue
            # short flags, possibly clustered (-dit) or with an attached value (-p8080:80, -m512m)
            j = 1
            while j < len(a):
                ch = "-" + a[j]
                key = self.alias.get(ch, ch)
                if key in self.boolean:
                    if a[j + 1:j + 2] == "=":
                        opts.setdefault(key, []).append(a[j + 2:])
                        break
                    opts.setdefault(key, []).append("true")
                    j += 1
                elif key in self.value:
                    val = a[j + 1:]
                    if val.startswith("="):
                        val = val[1:]
                    if not val:
                        i += 1
                        if i >= len(args):
                            return opts, pos, f"flag needs an argument: '{ch[1]}' in {ch}"
                        val = args[i]
                    opts.setdefault(key, []).append(val)
                    break
                elif ch == "-h" and key not in self.value:
                    opts["--help"] = ["true"]
                    j += 1
                else:
                    return opts, pos, f"unknown shorthand flag: '{a[j]}' in {a}\nSee 'docker {self.cmd} --help'."
            i += 1
        return opts, pos, ""


def _has(opts: dict, *names: str) -> bool:
    return any(n in opts for n in names)


RUN_FLAGS = Flags(
    "run",
    value="--name --publish --volume --mount --env --env-file --network --network-alias --memory --memory-swap --memory-reservation "
          "--cpus --cpu-shares --cpuset-cpus --cpu-period --cpu-quota --restart --user --entrypoint --workdir --health-cmd "
          "--health-interval --health-retries --health-timeout --health-start-period --health-start-interval --hostname --domainname "
          "--tmpfs --label --label-file --pull --cap-add --cap-drop --platform --log-driver --log-opt --add-host --stop-timeout "
          "--stop-signal --dns --dns-search --dns-option --security-opt --pids-limit --ulimit --oom-score-adj --shm-size --ip --ip6 "
          "--mac-address --link --volumes-from --device --group-add --sysctl --pid --ipc --uts --userns --runtime --cgroupns "
          "--annotation --cidfile --storage-opt --gpus --expose --blkio-weight --attach --detach-keys --isolation --kernel-memory "
          "--cgroup-parent --memory-swappiness --volume-driver --net-alias --cpu-rt-period --cpu-rt-runtime --cpuset-mems "
          "--device-cgroup-rule --env-from --link-local-ip --publish-all-ports --sig-proxy-x",
    boolean="--detach --interactive --tty --rm --read-only --no-healthcheck --init --privileged --publish-all --oom-kill-disable "
            "--sig-proxy --quiet --disable-content-trust --help",
    alias={"-d": "--detach", "-i": "--interactive", "-t": "--tty", "-p": "--publish", "-v": "--volume", "-e": "--env",
           "-m": "--memory", "-u": "--user", "-w": "--workdir", "-h": "--hostname", "-l": "--label", "-P": "--publish-all",
           "-c": "--cpu-shares", "-a": "--attach", "-q": "--quiet", "--net": "--network", "--network-alias": "--network-alias",
           "--net-alias": "--network-alias"},
    stop=True)
RUN_FLAGS.value.discard("--sig-proxy-x")
RUN_FLAGS.value.discard("--env-from")
RUN_FLAGS.value.discard("--publish-all-ports")


def parse_run_args(args: list[str]) -> tuple[dict, list[str], str]:
    """-> (options, [image, *cmd], error)."""
    opts, pos, err = RUN_FLAGS.parse(args)
    return opts, pos, err


def _opt(opts: dict, *names: str, default=None):
    for n in names:
        if n in opts:
            return opts[n][-1]
    return default


def _opts_all(opts: dict, *names: str) -> list[str]:
    out: list[str] = []
    for n in names:
        out += opts.get(n, [])
    return out


def parse_env_file(text: str, quotes: bool = True) -> list[str]:
    """`KEY=value` lines. Compose and `.env` strip matching quotes; `docker run --env-file` keeps them literally."""
    out = []
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        if "=" not in ln:
            out.append(ln)  # `docker run --env-file`: a bare KEY passes the host value through (dropped below if unset)
            continue
        k, _, v = ln.partition("=")
        v = v.strip()
        if quotes and len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        if k.strip().startswith("export "):
            k = k.strip()[7:]
        out.append(f"{k.strip()}={v}")
    return out


# ── image resolution / registry ─────────────────────────────────────────────

def registry(state: dict) -> dict:
    return rtm.rt(state).setdefault("registry", {"host": REG_HOST_DEFAULT, "user": "", "password": "", "repos": {},
                                                  "logged_in": False, "auth_required": True})


def registry_host_of(ref: str) -> str | None:
    first = ref.split("/", 1)[0]
    if "/" in ref and ("." in first or ":" in first or first == "localhost"):
        return first
    return None


def ensure_image(state: dict, ref: str, o: Out, auto_pull: bool = True, platform: str | None = None) -> dict | None:
    img = rtm.find_image(state, ref)
    if img and (platform is None or img.get("platform", "linux/amd64") == platform):
        return img
    repo, tag = rtm.split_ref(ref)
    host = registry_host_of(repo)
    if not auto_pull:
        o.err(f"Unable to find image '{ref}' locally", 125)
        return None
    o.p(f"Unable to find image '{ref}' locally")
    if host:
        got = pull_from_registry(state, ref, o)
        if got is None:
            evidence(state, "pull-fail", ref)
        return got
    spec = rtm.hub_lookup(repo, tag)
    if spec is None:
        if repo in rtm.HUB or repo.split("/")[-1] in rtm.HUB and repo.startswith(("library/", "docker.io/")):
            o.err(f"docker: Error response from daemon: manifest for {ref} not found: manifest unknown: manifest unknown.\nSee 'docker run --help'.", 125)
        else:
            o.err(f"docker: Error response from daemon: pull access denied for {repo}, repository does not exist or may require 'docker login': denied: requested access to the resource is denied.\nSee 'docker run --help'.", 125)
        return None
    row = rtm.image_from_hub(state, repo, tag, platform=platform)
    short = row["repository"]
    o.p(f"{tag}: Pulling from library/{short}")
    o.p("Digest: sha256:" + rtm._h("dig", repo, tag)[:64])
    o.p(f"Status: Downloaded newer image for {short}:{tag}")
    state["images"] = [i for i in state.get("images", []) if not (i["repository"] == short and i["tag"] == tag)]
    state.setdefault("images", []).append(row)
    rtm.evt(state, "image", "pull", f"{short}:{tag}")
    return rtm.find_image(state, f"{short}:{tag}")


def pull_from_registry(state: dict, ref: str, o: Out) -> dict | None:
    from . import docker_daemon as dmn
    reg = registry(state)
    repo, tag = rtm.split_ref(ref)
    host = registry_host_of(repo)
    if host != reg["host"]:
        o.err(f"Error response from daemon: Get \"https://{host}/v2/\": dial tcp: lookup {host.split(':')[0]}: no such host", 1)
        return None
    if dmn.registry_status(state, host) == "http":
        o.err(f"Error response from daemon: Get \"https://{host}/v2/\": http: server gave HTTP response to HTTPS client", 1)
        return None
    if reg["auth_required"] and not reg["logged_in"]:
        o.err(f"Error response from daemon: Head \"https://{host}/v2/{repo[len(host) + 1:]}/manifests/{tag}\": no basic auth credentials", 1)
        return None
    name = repo[len(host) + 1:]
    entry = reg["repos"].get(name, {}).get(tag)
    if not entry:
        o.err(f"Error response from daemon: manifest for {ref} not found: manifest unknown: manifest unknown" if name in reg["repos"] or True else "", 1)
        return None
    row = copy.deepcopy(entry["image"])
    row.update(repository=repo, tag=tag, repoTag=f"{repo}:{tag}", dangling=False)
    o.p(f"{tag}: Pulling from {name}")
    o.p(f"Digest: {entry['digest']}")
    o.p(f"Status: Downloaded newer image for {ref}")
    state.setdefault("images", [])
    state["images"] = [i for i in state["images"] if not (i["repository"] == repo and i["tag"] == tag)]
    state["images"].insert(0, row)
    rtm.evt(state, "image", "pull", ref)
    return row


# ── run / create ────────────────────────────────────────────────────────────

KNOWN_CAPS = {
    "AUDIT_CONTROL", "AUDIT_READ", "AUDIT_WRITE", "BLOCK_SUSPEND", "BPF", "CHECKPOINT_RESTORE", "CHOWN", "DAC_OVERRIDE",
    "DAC_READ_SEARCH", "FOWNER", "FSETID", "IPC_LOCK", "IPC_OWNER", "KILL", "LEASE", "LINUX_IMMUTABLE", "MAC_ADMIN",
    "MAC_OVERRIDE", "MKNOD", "NET_ADMIN", "NET_BIND_SERVICE", "NET_BROADCAST", "NET_RAW", "PERFMON", "SETFCAP", "SETGID",
    "SETPCAP", "SETUID", "SYSLOG", "SYS_ADMIN", "SYS_BOOT", "SYS_CHROOT", "SYS_MODULE", "SYS_NICE", "SYS_PACCT",
    "SYS_PTRACE", "SYS_RAWIO", "SYS_RESOURCE", "SYS_TIME", "SYS_TTY_CONFIG", "WAKE_ALARM"}
DEFAULT_CAPS = ("AUDIT_WRITE", "CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "MKNOD", "NET_BIND_SERVICE", "NET_RAW",
                "SETFCAP", "SETGID", "SETPCAP", "SETUID", "SYS_CHROOT")
HOST_CPUS = 2
PLATFORMS = ("linux/amd64", "linux/arm64", "linux/arm/v7", "linux/arm/v6", "linux/386", "linux/ppc64le", "linux/s390x", "windows/amd64")


def norm_cap(raw: str) -> str | None:
    n = raw.strip().upper()
    if n == "ALL":
        return "ALL"
    n = n[4:] if n.startswith("CAP_") else n
    return n if n in KNOWN_CAPS else None


def effective_caps(cfg: dict) -> set[str]:
    """What the container really holds: privileged = everything, otherwise the Docker default set after drop/add."""
    if cfg.get("privileged"):
        return set(KNOWN_CAPS)
    caps = set(DEFAULT_CAPS)
    drop = set(cfg.get("cap_drop") or [])
    add = set(cfg.get("cap_add") or [])
    if "ALL" in drop:
        caps = set()
    caps -= drop
    if "ALL" in add:
        caps = set(KNOWN_CAPS)
    return caps | (add - {"ALL"})


def _parse_publish_all(spec: str, used: set, compose: bool = False) -> tuple[list[dict], str]:
    """`[ip:]host[-end]:container[-end][/proto]` -> one dict per mapped port."""
    proto = "tcp"
    body = spec.strip()
    if "/" in body:
        body, proto = body.rsplit("/", 1)
    if proto not in ("tcp", "udp", "sctp"):
        return [], f"invalid proto: {proto}"
    parts = body.split(":")
    ip = "0.0.0.0"
    if len(parts) == 1:
        host, cont = "", parts[0]
    elif len(parts) == 2:
        host, cont = parts
    elif len(parts) == 3:
        ip, host, cont = parts
    else:
        return [], f"invalid containerPort: {spec}"

    def rng(v: str) -> tuple[int, int] | None:
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", v)
        if not m:
            return None
        a = int(m.group(1))
        b = int(m.group(2) or a)
        return (a, b) if 0 < a <= b < 65536 else None
    cr = rng(cont)
    if cr is None:
        return [], f"invalid containerPort: {cont}"
    hr = None
    if host not in ("", "0"):
        hr = rng(host)
        if hr is None:
            return [], f"invalid hostPort: {host}"
        if hr[1] - hr[0] != cr[1] - cr[0] and hr[0] != hr[1]:
            return [], f"invalid ranges specified for container and host Ports: {cont} and {host}"
    out = []
    n = cr[1] - cr[0] + 1
    taken = set(used)
    for k in range(n):
        if hr is None:
            h = 32768
            while h in taken:
                h += 1
        else:
            h = hr[0] + (k if hr[1] > hr[0] else 0)
        taken.add(h)
        out.append({"host": h, "container": cr[0] + k, "protocol": proto, "ip": ip})
    return out, ""


def _parse_publish(spec: str, used: set) -> tuple[dict | None, str]:
    rows, err = _parse_publish_all(spec, used)
    return (rows[0] if rows else None), err


def _parse_mount(state: dict, spec: str, compose: bool = False) -> tuple[dict | None, str]:
    parts = spec.split(":")
    if len(parts) == 1:
        if not parts[0].startswith("/"):
            return None, f"invalid volume specification: '{spec}'"
        return {"type": "volume", "source": f"anon-{rtm.new_id(state, 'vol')}", "target": parts[0], "ro": False, "anon": True}, ""
    src, tgt = parts[0], parts[1]
    mode = parts[2] if len(parts) > 2 else ""
    if len(parts) > 3:
        return None, f"invalid volume specification: '{spec}'"
    if not tgt.startswith("/"):
        return None, f"invalid volume specification: '{spec}': invalid mount config for type \"volume\": invalid mount path: '{tgt}' mount path must be absolute"
    opts = [x for x in mode.split(",") if x]
    bad = [x for x in opts if x not in ("ro", "rw", "z", "Z", "delegated", "cached", "consistent", "nocopy", "shared", "slave", "private", "rshared", "rslave", "rprivate")]
    if bad:
        return None, f"invalid volume specification: '{spec}': invalid mode: {bad[0]}"
    ro = "ro" in opts
    if src.startswith("/") or (compose and (src.startswith("./") or src.startswith("../") or src in (".", "~"))):
        host = rtm._norm(src, PROJECT_DIR)
        return {"type": "bind", "source": host, "target": tgt, "ro": ro}, ""
    if src.startswith(("./", "../")) or src == ".":
        return None, (f"create {src}: \"{src}\" includes invalid characters for a local volume name, only \"[a-zA-Z0-9][a-zA-Z0-9_.-]\" are allowed. "
                      "If you intended to pass a host directory, use absolute path")
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", src):
        return None, (f"create {src}: \"{src}\" includes invalid characters for a local volume name, only \"[a-zA-Z0-9][a-zA-Z0-9_.-]\" are allowed. "
                      "If you intended to pass a host directory, use absolute path")
    return {"type": "volume", "source": src, "target": tgt, "ro": ro}, ""


def _parse_mount_flag(state: dict, spec: str) -> tuple[dict | None, str]:
    kv: dict[str, str] = {}
    for p in spec.split(","):
        if "=" in p:
            k, _, v = p.partition("=")
            kv[k.strip()] = v
        elif p.strip():
            kv[p.strip()] = "true"
    typ = kv.get("type", "volume")
    if typ not in ("bind", "volume", "tmpfs"):
        return None, f"invalid argument \"{spec}\" for \"--mount\" flag: unsupported mount type: {typ}"
    tgt = kv.get("dst") or kv.get("destination") or kv.get("target")
    src = kv.get("src") or kv.get("source", "")
    if not tgt:
        return None, "docker: Error response from daemon: invalid mount config: mount path must not be empty"
    if not tgt.startswith("/"):
        return None, f"docker: Error response from daemon: invalid mount config for type \"{typ}\": invalid mount path: '{tgt}' mount path must be absolute"
    ro = kv.get("readonly", kv.get("ro", "false")) not in ("false", "0")
    if typ == "bind":
        if not src:
            return None, "docker: Error response from daemon: invalid mount config for type \"bind\": field Source must not be empty"
        host = rtm._norm(src, PROJECT_DIR)
        known = rtm.rt(state).get("hostdirs", {})
        if host not in known and host not in rtm.rt(state).get("hostpaths", []) and not _project_path_exists(state, host):
            return None, f"docker: Error response from daemon: invalid mount config for type \"bind\": bind source path does not exist: {host}"
        return {"type": "bind", "source": host, "target": tgt, "ro": ro}, ""
    if typ == "tmpfs":
        return {"type": "tmpfs", "source": "", "target": tgt, "ro": False, "id": f"tmpfs-{tgt}", "size": kv.get("tmpfs-size", "")}, ""
    return {"type": "volume", "source": src or f"anon-{rtm.new_id(state, 'vol')}", "target": tgt, "ro": ro, **({} if src else {"anon": True})}, ""


def _project_path_exists(state: dict, host: str) -> bool:
    if host == PROJECT_DIR:
        return True
    if host.startswith(PROJECT_DIR + "/"):
        key = host[len(PROJECT_DIR) + 1:]
        files = rtm.context_files(state)
        return key in files or any(k.startswith(key + "/") for k in files)
    return False


def _bad(o: Out, msg: str, code: int = 125) -> None:
    o.err(msg if msg.startswith("docker:") else f"docker: {msg}", code)


def _read_env_file(state: dict, path: str) -> tuple[list[str] | None, str]:
    from . import docker_shell
    node = rtm.context_files(state).get(docker_shell.fkey(state, path))
    if node is None:
        return None, f"open {docker_shell.abspath(state, path)}: no such file or directory"
    return parse_env_file(node.get("content", ""), quotes=False), ""


def _on(opts: dict, name: str) -> bool:
    v = opts.get(name)
    return bool(v) and v[-1] not in ("false", "0")


def build_container_cfg(state: dict, opts: dict, o: Out, name: str | None = None, compose: bool = False) -> dict | None:
    from . import docker_daemon as dmn
    from . import docker_shell
    cfg: dict[str, Any] = {}
    used_ports = {int(p["host"]) for c in state.get("containers", []) for p in c["cfg"].get("ports", [])}
    ports: list[dict] = []
    for spec in opts.get("--publish", []):
        rows, err = _parse_publish_all(spec, used_ports | {x["host"] for x in ports})
        if err:
            _bad(o, f"Error response from daemon: {err}.")
            return None
        ports += rows
    if _on(opts, "--publish-all"):
        pass
    cfg["ports"] = ports
    mounts: list[dict] = []
    for spec in opts.get("--volume", []):
        m, err = _parse_mount(state, spec, compose=compose)
        if err:
            _bad(o, f"Error response from daemon: {err}." if err.startswith("create ") else f"{err}.\nSee 'docker run --help'.")
            return None
        mounts.append(m)
    for spec in opts.get("--mount", []):
        m, err = _parse_mount_flag(state, spec)
        if err:
            _bad(o, err if err.startswith("docker:") else f"{err}.")
            return None
        mounts.append(m)
    for spec in opts.get("--tmpfs", []):
        tp, _, topt = spec.partition(":")
        if not tp.startswith("/"):
            _bad(o, f"invalid argument \"{spec}\" for \"--tmpfs\" flag: invalid tmpfs destination: {tp}")
            return None
        mounts.append({"type": "tmpfs", "source": "", "target": tp, "ro": "ro" in topt.split(","), "id": f"tmpfs-{spec}",
                       "size": next((x[5:] for x in topt.split(",") if x.startswith("size=")), "")})
    for vf in opts.get("--volumes-from", []):
        src_name, _, vmode = vf.partition(":")
        src = rtm.find_container(state, src_name)
        if src is None:
            _bad(o, f"Error response from daemon: No such container: {src_name}.")
            return None
        for m in src["cfg"].get("mounts", []):
            mm = dict(m, ro=m.get("ro") or vmode == "ro")
            mm.pop("anon", None)
            mounts.append(mm)
    cfg["mounts"] = mounts
    env: list[str] = []
    for f in opts.get("--env-file", []):
        got, err = _read_env_file(state, f)
        if got is None:
            _bad(o, f"{err}.")
            return None
        env += got
    shenv = docker_shell.shell_env(state)
    for e in opts.get("--env", []):
        if "=" in e:
            env.append(e)
        elif e in shenv:
            env.append(f"{e}={shenv[e]}")
    cfg["env"] = env
    mem = _opt(opts, "--memory")
    if mem is not None:
        mb = rtm.parse_size_mb(mem)
        if mb is None:
            _bad(o, f"invalid argument \"{mem}\" for \"-m, --memory\" flag: invalid size: '{mem}'\nSee 'docker run --help'.")
            return None
        if mb < 6 and mb != 0:
            _bad(o, "Error response from daemon: Minimum memory limit allowed is 6MB.")
            return None
        cfg["memory_mb"] = mb
    swap = _opt(opts, "--memory-swap")
    if swap is not None:
        if mem is None:
            _bad(o, "Error response from daemon: you should always set the Memory limit when using Memoryswap limit, see usage.")
            return None
        cfg["swap_mb"] = -1 if swap == "-1" else rtm.parse_size_mb(swap)
        if cfg["swap_mb"] not in (-1, None) and cfg["swap_mb"] < cfg.get("memory_mb", 0):
            _bad(o, "Error response from daemon: Minimum memoryswap limit should be larger than memory limit, see usage.")
            return None
    res = _opt(opts, "--memory-reservation")
    if res is not None:
        rmb = rtm.parse_size_mb(res)
        if rmb is None:
            _bad(o, f"invalid argument \"{res}\" for \"--memory-reservation\" flag: invalid size: '{res}'")
            return None
        if cfg.get("memory_mb") and rmb > cfg["memory_mb"]:
            _bad(o, "Error response from daemon: Minimum memory limit can not be less than memory reservation limit, see usage")
            return None
        cfg["mem_reservation_mb"] = rmb
    cpus = _opt(opts, "--cpus")
    if cpus is not None:
        try:
            cv = float(cpus)
        except ValueError:
            _bad(o, f"invalid argument \"{cpus}\" for \"--cpus\" flag: can't parse NanoCPUs value \"{cpus}\"\nSee 'docker run --help'.")
            return None
        if cv > HOST_CPUS:
            _bad(o, f"Error response from daemon: Range of CPUs is from 0.01 to {HOST_CPUS}.00, as there are only {HOST_CPUS} CPUs available.")
            return None
        cfg["cpus"] = cpus
    for key, field in (("--cpu-shares", "cpu_shares"), ("--pids-limit", "pids_limit"), ("--oom-score-adj", "oom_score_adj"),
                       ("--blkio-weight", "blkio_weight"), ("--stop-timeout", "stop_timeout"), ("--memory-swappiness", "mem_swappiness")):
        v = _opt(opts, key)
        if v is not None:
            if not re.fullmatch(r"-?\d+", v):
                _bad(o, f"invalid argument \"{v}\" for \"{key}\" flag: strconv.ParseInt: parsing \"{v}\": invalid syntax\nSee 'docker run --help'.")
                return None
            cfg[field] = int(v)
    if "--cpuset-cpus" in opts:
        last = max((int(x) for x in re.findall(r"\d+", _opt(opts, "--cpuset-cpus"))), default=0)
        if last >= HOST_CPUS:
            _bad(o, f"Error response from daemon: Requested CPUs are not available - requested {_opt(opts, '--cpuset-cpus')}, available: 0-{HOST_CPUS - 1}.")
            return None
        cfg["cpuset_cpus"] = _opt(opts, "--cpuset-cpus")
    if _on(opts, "--oom-kill-disable"):
        cfg["oom_kill_disable"] = True
    restart = _opt(opts, "--restart")
    if restart:
        pol, _, mx = restart.partition(":")
        if pol not in ("no", "always", "unless-stopped", "on-failure"):
            _bad(o, f"Error response from daemon: invalid restart policy {pol}.")
            return None
        if mx and (pol != "on-failure" or not mx.isdigit()):
            _bad(o, f"Error response from daemon: maximum retry count cannot be used with restart policy '{pol}'." if pol != "on-failure"
                 else f"invalid argument \"{restart}\" for \"--restart\" flag: invalid restart policy: invalid maximum retry count '{mx}'")
            return None
        cfg["restart"], cfg["restart_max"] = pol, int(mx) if mx.isdigit() else 0
    if _on(opts, "--rm") and restart and cfg["restart"] != "no":
        _bad(o, "Error response from daemon: can't create 'AutoRemove' container with restart policy.")
        return None
    cfg["rm"] = _on(opts, "--rm")
    cfg["user"] = _opt(opts, "--user")
    cfg["workdir"] = _opt(opts, "--workdir", default="")
    if cfg["workdir"] and not cfg["workdir"].startswith("/"):
        _bad(o, f"Error response from daemon: the working directory '{cfg['workdir']}' is invalid, it needs to be an absolute path.")
        return None
    cfg["read_only"] = _on(opts, "--read-only")
    ep = _opt(opts, "--entrypoint")
    if ep is not None:
        cfg["entrypoint_set"] = True
        try:
            cfg["entrypoint"] = shlex.split(ep) if ep else []
        except ValueError:
            cfg["entrypoint"] = [ep]
    hc_cmd = _opt(opts, "--health-cmd")
    hflags = [f for f in ("--health-interval", "--health-retries", "--health-timeout", "--health-start-period", "--health-start-interval") if f in opts]
    if _on(opts, "--no-healthcheck"):
        if hc_cmd is not None or hflags:
            _bad(o, "Error response from daemon: --no-healthcheck conflicts with --health-* options.")
            return None
        cfg["healthcheck"] = {"test": ["NONE"]}
    elif hc_cmd is not None or hflags:
        for f in hflags:
            if f != "--health-retries" and not re.fullmatch(r"(\d+(\.\d+)?(ms|s|m|h))+", _opt(opts, f) or ""):
                _bad(o, f"invalid argument \"{_opt(opts, f)}\" for \"{f}\" flag: time: invalid duration \"{_opt(opts, f)}\"")
                return None
        retries = _opt(opts, "--health-retries")
        cfg["healthcheck"] = {"test": ["CMD-SHELL", hc_cmd] if hc_cmd else None, "interval": _opt(opts, "--health-interval"),
                              "timeout": _opt(opts, "--health-timeout"), "start_period": _opt(opts, "--health-start-period"),
                              "retries": int(retries) if str(retries or "").isdigit() else None}
    labels: dict[str, str] = {}
    for lf in opts.get("--label-file", []):
        got, err = _read_env_file(state, lf)
        if got is None:
            _bad(o, f"{err}.")
            return None
        for ln in got:
            k, _, v = ln.partition("=")
            labels[k] = v
    for l in opts.get("--label", []):
        k, _, v = l.partition("=")
        labels[k] = v
    cfg["labels"] = labels
    # security
    caps_add, caps_drop = [], []
    for key, bucket in (("--cap-add", caps_add), ("--cap-drop", caps_drop)):
        for raw in opts.get(key, []):
            n = norm_cap(raw)
            if n is None:
                _bad(o, f"Error response from daemon: unknown capability: \"CAP_{raw.upper().removeprefix('CAP_')}\".")
                return None
            bucket.append(n)
    cfg["cap_add"], cfg["cap_drop"] = caps_add, caps_drop
    cfg["privileged"] = _on(opts, "--privileged")
    sec = []
    for so in opts.get("--security-opt", []):
        key = so.split("=", 1)[0].split(":", 1)[0]
        if key not in ("no-new-privileges", "seccomp", "apparmor", "label", "systempaths", "credentialspec"):
            _bad(o, f"Error response from daemon: invalid --security-opt: \"{so}\".")
            return None
        sec.append(so)
    cfg["security_opt"] = sec
    ul = []
    for u in opts.get("--ulimit", []):
        m = re.fullmatch(r"([a-z]+)=(-?\d+)(?::(-?\d+))?", u)
        if not m or m.group(1) not in ("core", "cpu", "data", "fsize", "locks", "memlock", "msgqueue", "nice", "nofile", "nproc", "rss", "rtprio", "rttime", "sigpending", "stack"):
            _bad(o, f"invalid argument \"{u}\" for \"--ulimit\" flag: invalid ulimit argument: {u}\nSee 'docker run --help'.")
            return None
        ul.append({"Name": m.group(1), "Soft": int(m.group(2)), "Hard": int(m.group(3) or m.group(2))})
    cfg["ulimits"] = ul
    # runtime / devices / namespaces
    if "--gpus" in opts:
        _bad(o, "Error response from daemon: could not select device driver \"\" with capabilities: [[gpu]].")
        return None
    if _opt(opts, "--runtime") not in (None, "runc"):
        _bad(o, f"Error response from daemon: unknown or invalid runtime name: {_opt(opts, '--runtime')}.")
        return None
    devs = []
    for d in opts.get("--device", []):
        host_dev = d.split(":")[0]
        if host_dev not in ("/dev/null", "/dev/zero", "/dev/fuse", "/dev/net/tun", "/dev/snd", "/dev/random", "/dev/urandom", "/dev/kvm"):
            _bad(o, f"Error response from daemon: error gathering device information while adding custom device \"{host_dev}\": no such file or directory.")
            return None
        devs.append(d)
    cfg["devices"] = devs
    if "--storage-opt" in opts:
        _bad(o, "Error response from daemon: --storage-opt is supported only for overlay over xfs with 'pquota' mount option.")
        return None
    sysctls = {}
    for sc in opts.get("--sysctl", []):
        k, _, v = sc.partition("=")
        if not k.startswith(("net.", "kernel.msg", "kernel.sem", "kernel.shm", "fs.mqueue.")):
            _bad(o, f"Error response from daemon: invalid argument: sysctl '{k}' is not whitelisted.")
            return None
        sysctls[k] = v
    cfg["sysctls"] = sysctls
    for key, field in (("--pid", "pid_mode"), ("--ipc", "ipc_mode"), ("--uts", "uts_mode"), ("--userns", "userns_mode"),
                       ("--cgroupns", "cgroupns_mode"), ("--isolation", "isolation"), ("--cgroup-parent", "cgroup_parent")):
        if key in opts:
            cfg[field] = _opt(opts, key)
    cfg["init"] = _on(opts, "--init")
    cfg["tty"], cfg["interactive"] = _on(opts, "--tty"), _on(opts, "--interactive")
    cfg["hostname"] = _opt(opts, "--hostname", default="")
    cfg["domainname"] = _opt(opts, "--domainname", default="")
    cfg["dns"] = list(opts.get("--dns", []))
    cfg["dns_search"] = list(opts.get("--dns-search", []))
    cfg["dns_options"] = list(opts.get("--dns-option", []))
    eh = []
    for h in opts.get("--add-host", []):
        if not re.fullmatch(r"[^:\s]+:(\d+\.\d+\.\d+\.\d+|host-gateway|[0-9a-fA-F:]+)", h):
            _bad(o, f"invalid argument \"{h}\" for \"--add-host\" flag: bad format for add-host: \"{h}\"\nSee 'docker run --help'.")
            return None
        eh.append(h)
    cfg["extra_hosts"] = eh
    cfg["stop_signal"] = _opt(opts, "--stop-signal", default="")
    if "--shm-size" in opts:
        smb = rtm.parse_size_mb(_opt(opts, "--shm-size"))
        if smb is None:
            _bad(o, f"invalid argument \"{_opt(opts, '--shm-size')}\" for \"--shm-size\" flag: invalid size: '{_opt(opts, '--shm-size')}'")
            return None
        cfg["shm_mb"] = smb
    cfg["exposed"] = [int(p.split("/")[0]) for p in opts.get("--expose", []) if p.split("/")[0].isdigit()]
    cfg["groups"] = list(opts.get("--group-add", []))
    cfg["links"] = list(opts.get("--link", []))
    cfg["annotations"] = list(opts.get("--annotation", []))
    plat = _opt(opts, "--platform")
    if plat:
        if plat not in PLATFORMS:
            _bad(o, f"Error response from daemon: \"{plat}\": unknown operating system or architecture: invalid argument.")
            return None
        cfg["platform"] = plat
    # logging: the daemon default is resolved at create time and recorded, exactly as `docker inspect` shows it
    ddrv, dopts = dmn.default_log(state)
    drv = _opt(opts, "--log-driver", default=ddrv)
    if drv not in dmn.LOG_DRIVERS:
        _bad(o, f"Error response from daemon: logger: no log driver named '{drv}' is registered.")
        return None
    lopts = dict(dopts) if "--log-driver" not in opts else {}
    for lo in opts.get("--log-opt", []):
        k, _, v = lo.partition("=")
        if drv in ("json-file", "local") and k not in ("max-size", "max-file", "labels", "labels-regex", "env", "env-regex", "compress", "mode", "max-buffer-size"):
            _bad(o, f"Error response from daemon: logger: unknown log opt '{k}' for {drv} log driver.")
            return None
        if k == "max-size" and rtm.parse_size_mb(v) is None:
            _bad(o, f"Error response from daemon: logger: invalid size: '{v}'.")
            return None
        lopts[k] = v
    cfg["log_driver"], cfg["log_opts"] = drv, lopts
    net = _opt(opts, "--network", default="bridge")
    cfg["_network"] = net
    aliases = list(opts.get("--network-alias", []))
    cfg["_aliases"] = aliases
    if aliases and (net in rtm.DEFAULT_NETS or net.startswith("container:")):
        _bad(o, "Error response from daemon: network-scoped alias is supported only for containers in user defined networks.")
        return None
    if net.startswith("container:"):
        tgt = rtm.find_container(state, net.split(":", 1)[1])
        if tgt is None:
            _bad(o, f"Error response from daemon: No such container: {net.split(':', 1)[1]}.")
            return None
        if ports:
            _bad(o, "Error response from daemon: conflicting options: port publishing and the container type network mode.")
            return None
    elif net not in rtm.DEFAULT_NETS and not rtm.find_network(state, net):
        _bad(o, f"Error response from daemon: network {net} not found.")
        return None
    ip = _opt(opts, "--ip")
    if ip:
        if net in rtm.DEFAULT_NETS:
            _bad(o, "Error response from daemon: invalid config for network bridge: invalid endpoint settings:\nUser specified IP address is supported on user defined networks only.")
            return None
        n = rtm.find_network(state, net)
        base = (n or {}).get("subnet", "").split("/")[0].rsplit(".", 1)[0]
        if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+", ip) or (base and not ip.startswith(base + ".")):
            _bad(o, f"Error response from daemon: invalid config for network {net}: invalid endpoint settings:\nno configured subnet or ip-range contain the IP address {ip}")
            return None
        if any(d.get("nets_ip", {}).get(net) == ip for d in state.get("containers", [])):
            _bad(o, f"Error response from daemon: Address already in use")
            return None
        cfg["_ip"] = ip
    cfg["mac"] = _opt(opts, "--mac-address", default="")
    return cfg


def create_container(state: dict, name: str | None, image: dict, ref: str, cfg: dict, cmd: list[str], o: Out, extra_labels: dict | None = None) -> dict | None:
    if name:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]+", name):
            _bad(o, f"Error response from daemon: Invalid container name ({name}), only [a-zA-Z0-9][a-zA-Z0-9_.-] are allowed.")
            return None
        existing = rtm.find_container(state, name)
        if existing and existing["shortName"] == name:
            o.err(f"docker: Error response from daemon: Conflict. The container name \"/{name}\" is already in use by container \"{full_id(existing)}\". You have to remove (or rename) that container to be able to reuse that name.", 125)
            return None
    else:
        adj = ["quirky", "eager", "calm", "brave", "loving", "silly", "happy", "bold"]
        nouns = ["turing", "curie", "hopper", "knuth", "lovelace", "ritchie", "tesla", "pike"]
        k = int(rtm._h("name", rtm.rt(state).get("seq", 0), len(state.get("containers", [])))[:6], 16)
        name = f"{adj[k % 8]}_{nouns[(k // 8) % 8]}"
        while rtm.find_container(state, name):
            name += "x"
    net = cfg.pop("_network")
    aliases = cfg.pop("_aliases")
    fixed_ip = cfg.pop("_ip", None)
    cfg["cmd"] = cmd if cmd else None
    # anonymous volumes become real volumes
    for m in cfg["mounts"]:
        if m["type"] == "volume" and m.get("anon") and not rtm.find_volume(state, m["source"]):
            state.setdefault("volumes", []).append(rtm.new_volume(state, m["source"]))
    c = rtm.new_container(state, name, image, ref, cfg)
    if extra_labels:
        c["cfg"]["labels"].update(extra_labels)
    if net == "host":
        c["cfg"]["networks"]["host"] = {"aliases": []}
    elif net == "none":
        c["cfg"]["networks"]["none"] = {"aliases": []}
    elif net.startswith("container:"):
        tgt = rtm.find_container(state, net.split(":", 1)[1])
        for n2, v in rtm.nets_of(tgt).items():
            rtm.attach_network(state, c, n2, [])
        c["cfg"]["netns_of"] = tgt["shortName"]
    else:
        rtm.attach_network(state, c, net, aliases if rtm.is_user_net(net) else [])
        if fixed_ip:
            c["nets_ip"][net] = fixed_ip
    state.setdefault("containers", []).append(c)
    rtm._finish_view(state, c)
    rtm.evt(state, "container", "create", c)
    return c


def _image_platform_ok(state: dict, image: dict, want: str | None, o: Out) -> bool:
    return True


def cmd_run(state: dict, args: list[str], create_only: bool = False) -> Out:
    o = Out()
    verb = "create" if create_only else "run"
    opts, rest, err = parse_run_args(args)
    if "--help" in opts:
        return o.err(USAGE[verb], 0)
    if err:
        return o.err(f"docker: {err}" if err.startswith(("unknown", "flag needs")) else f"docker: {err}", 125)
    if not rest:
        return o.err(f"docker: \"{verb}\" requires at least 1 argument.\nSee 'docker {verb} --help'.\n\nUsage:  docker {verb} [OPTIONS] IMAGE [COMMAND] [ARG...]", 125)
    ref, cmd = rest[0], rest[1:]
    name = _opt(opts, "--name")
    cfg = build_container_cfg(state, opts, o, name)
    if cfg is None:
        return o
    if name and rtm.find_container(state, name) and rtm.find_container(state, name)["shortName"] == name:
        return o.err(f"docker: Error response from daemon: Conflict. The container name \"/{name}\" is already in use by container \"{full_id(rtm.find_container(state, name))}\". You have to remove (or rename) that container to be able to reuse that name.\nSee 'docker run --help'.", 125)
    pull = _opt(opts, "--pull", default="missing")
    if pull not in ("always", "missing", "never"):
        return o.err(f"docker: invalid pull option: '{pull}': must be one of \"always\", \"missing\", \"never\".", 125)
    plat = cfg.get("platform")
    if pull == "always" and rtm.find_image(state, ref) is not None and not registry_host_of(rtm.split_ref(ref)[0]):
        pr = cmd_pull(state, ["--platform", plat, ref] if plat else [ref])
        o.lines += pr.lines
        if pr.code:
            o.code = pr.code
            return o
    image = ensure_image(state, ref, o, auto_pull=(pull != "never"), platform=plat)
    if image is None:
        if pull == "never":
            o.lines.clear()
            o.elines.clear()
            return o.err(f"docker: Error response from daemon: No such image: {ref if ':' in ref.rsplit('/', 1)[-1] else ref + ':latest'}.\nSee 'docker run --help'.", 125)
        return o
    if plat is None:
        plat = image.get("platform") or "linux/amd64"
    elif image.get("platform") and image["platform"] != plat:
        o.p(f"WARNING: The requested image's platform ({image['platform']}) does not match the requested platform ({plat})")
    if image.get("platform", "linux/amd64") != "linux/amd64" and "--platform" not in opts:
        o.p(f"WARNING: The requested image's platform ({image['platform']}) does not match the detected host platform (linux/amd64/v3) and no specific platform was requested")
    c = create_container(state, name, image, ref, cfg, cmd, o)
    if c is None:
        return o
    for cf in opts.get("--cidfile", []):
        from . import docker_shell
        docker_shell._write_host(state, cf, full_id(c), False, True, Out())
    if create_only:
        o.p(full_id(c))
        return o
    started, msg = rtm.boot(state, c)
    if not started:
        o.err(f"docker: {msg}.\nSee 'docker run --help'." if not msg.startswith("docker:") else msg, 125 if c["exitCode"] in (128, 125) else c["exitCode"] or 126)
        return o
    detached = _on(opts, "--detach")
    if detached:
        o.p(full_id(c))
        return o
    logs = c["rtst"].get("logs", [])
    for ln in logs:
        o.p(ln)
    if (cfg.get("tty") or cfg.get("interactive")) and rtm.argv_for(state, c)[:1] in (["sh"], ["/bin/sh"], ["bash"], ["/bin/bash"], ["ash"]) and c["state"] == "exited":
        o.p("(this lab terminal is not an interactive TTY, so the shell exits at once. Run a command instead, for example: docker run --rm alpine ls /)")
    if c["state"] == "running":
        o.p("(lab terminal: the foreground process keeps running; use -d to run detached, then docker logs)")
        return o
    o.code = c["exitCode"]
    if c["cfg"].get("rm") and c["state"] == "exited":
        remove_container(state, c, force=True)
    return o


def remove_container(state: dict, c: dict, force: bool = False) -> None:
    for net in list(rtm.nets_of(c)):
        rtm.detach_network(state, c, net)
    state["containers"] = [x for x in state["containers"] if x is not c]
    for v in state.get("volumes", []):
        pass
    for m in c["cfg"].get("mounts", []):
        if m["type"] == "volume" and m.get("anon"):
            state["volumes"] = [v for v in state["volumes"] if v["name"] != m["source"]]


# ── formatting ──────────────────────────────────────────────────────────────

def table(rows: list[list[str]], header: list[str]) -> str:
    cols = [header] + rows
    widths = [max(len(r[i]) for r in cols) for i in range(len(header))]
    return "\n".join("   ".join(cell.ljust(widths[i]) for i, cell in enumerate(r)).rstrip() for r in cols)


def ports_str(c: dict, state: dict) -> str:
    parts = []
    for p in c["cfg"].get("ports", []):
        if c["state"] == "running":
            ip, proto = p.get("ip", "0.0.0.0"), p.get("protocol", "tcp")
            if ip == "0.0.0.0":
                parts.append(f"0.0.0.0:{p['host']}->{p['container']}/{proto}, :::{p['host']}->{p['container']}/{proto}")
            else:
                parts.append(f"{ip}:{p['host']}->{p['container']}/{proto}")
    img = rtm.find_image_by_id(state, c["cfg"]["image_id"]) or {"cfg": {}}
    published = {int(p["container"]) for p in c["cfg"].get("ports", [])}
    for e in img["cfg"].get("exposed", []):
        if e not in published and c["state"] == "running":
            parts.append(f"{e}/tcp")
    return ", ".join(parts)


def go_template(fmt: str, data: dict) -> str:
    def lookup(path: str):
        cur: Any = data
        for seg in [s for s in path.strip().lstrip(".").split(".") if s]:
            if isinstance(cur, dict):
                cur = cur.get(seg)
            else:
                return None
        return cur

    def sub(m: re.Match) -> str:
        expr = m.group(1).strip()
        if expr.startswith("json "):
            return json.dumps(lookup(expr[5:]), separators=(",", ":"))
        v = lookup(expr)
        if v is None:
            return "<no value>"
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (dict, list)):
            return json.dumps(v, separators=(",", ":"))
        return str(v)
    return re.sub(r"\{\{(.*?)\}\}", sub, fmt).replace("\\n", "\n").replace("\\t", "\t")


def inspect_container(state: dict, c: dict) -> dict:
    cfg, st = c["cfg"], c["rtst"]
    img = rtm.find_image_by_id(state, cfg["image_id"]) or {"cfg": {}}
    mem = int((cfg.get("memory_mb") or 0) * 1048576)
    swap_mb = cfg.get("swap_mb")
    if cfg.get("memory_mb"):
        swap = -1 if swap_mb == -1 else int((swap_mb if swap_mb is not None else cfg["memory_mb"] * 2) * 1048576)
    else:
        swap = 0
    hc = rtm.health_cfg(state, c)
    health = None
    if hc and c["state"] in ("running", "exited", "restarting"):
        h = st.get("health", {})
        health = {"Status": h.get("status", "starting"), "FailingStreak": h.get("streak", 0), "Log": h.get("log", [])}
    ns = {}
    for n, v in rtm.nets_of(c).items():
        net = rtm.find_network(state, n) or {}
        ip = c.get("nets_ip", {}).get(n, "")
        ns[n] = {"IPAMConfig": None, "Links": None, "Aliases": ([c["shortName"], c["id"]] + v.get("aliases", [])) if rtm.is_user_net(n) else None,
                 "NetworkID": net.get("id", ""), "EndpointID": rtm._h("ep", c["id"], n), "Gateway": net.get("gateway", ""),
                 "IPAddress": ip, "IPPrefixLen": int((net.get("subnet") or "/16").split("/")[1] or 16), "IPv6Gateway": "", "GlobalIPv6Address": "",
                 "GlobalIPv6PrefixLen": 0, "MacAddress": cfg.get("mac") or "02:42:" + ":".join(f"{int(x):02x}" for x in (ip.split(".") if ip else ["0"] * 4))}
    ports: dict = {}
    for p in cfg.get("ports", []):
        ports.setdefault(f"{p['container']}/{p.get('protocol', 'tcp')}", []).append({"HostIp": p.get("ip", "0.0.0.0"), "HostPort": str(p["host"])})
    pb = {k: v for k, v in ports.items()}
    argv_cmd = cfg["cmd"] if cfg.get("cmd") is not None else (None if cfg.get("entrypoint_set") else img["cfg"].get("cmd"))
    ep = cfg["entrypoint"] if cfg.get("entrypoint_set") else img["cfg"].get("entrypoint")
    hcfg = None
    if hc:
        hcfg = {"Test": hc.get("test"), "Interval": int(rtm.parse_duration_s(hc.get("interval"), 30) * 1e9),
                "Timeout": int(rtm.parse_duration_s(hc.get("timeout"), 30) * 1e9),
                "StartPeriod": int(rtm.parse_duration_s(hc.get("start_period"), 0) * 1e9), "Retries": hc.get("retries") or 3}
    exposed = {f"{e}/tcp": {} for e in list(img["cfg"].get("exposed", [])) + list(cfg.get("exposed", []))}
    for p in cfg.get("ports", []):
        exposed.setdefault(f"{p['container']}/{p.get('protocol', 'tcp')}", {})
    fid = full_id(c)
    state_str = "paused" if st.get("paused") else c["state"]
    binds = [f"{m['source']}:{m['target']}" + (":ro" if m.get("ro") else "") for m in cfg.get("mounts", []) if m["type"] == "bind" or (m["type"] == "volume")]
    tmpfs = {m["target"]: m.get("size") and f"size={m['size']}" or "" for m in cfg.get("mounts", []) if m["type"] == "tmpfs"}
    caps_add = [f"CAP_{x}" if x != "ALL" else "ALL" for x in cfg.get("cap_add") or []] or None
    caps_drop = [f"CAP_{x}" if x != "ALL" else "ALL" for x in cfg.get("cap_drop") or []] or None
    return {
        "Id": fid, "Created": c["created"], "Path": (rtm.argv_for(state, c) or [""])[0], "Args": rtm.argv_for(state, c)[1:],
        "State": {"Status": state_str, "Running": c["state"] == "running" and not st.get("paused"), "Paused": bool(st.get("paused")),
                  "Restarting": c["state"] == "restarting", "OOMKilled": bool(st.get("oom")), "Dead": False,
                  "Pid": 4200 + int(c["id"][:3], 16) % 500 if c["state"] == "running" else 0, "ExitCode": c["exitCode"],
                  "Error": st.get("error", ""), "StartedAt": c.get("started") or "0001-01-01T00:00:00Z",
                  "FinishedAt": c.get("finished") or "0001-01-01T00:00:00Z", **({"Health": health} if health else {})},
        "Image": c["imageId"], "ResolvConfPath": f"/var/lib/docker/containers/{fid}/resolv.conf", "HostnamePath": f"/var/lib/docker/containers/{fid}/hostname",
        "HostsPath": f"/var/lib/docker/containers/{fid}/hosts", "LogPath": f"/var/lib/docker/containers/{fid}/{fid}-json.log" if cfg.get("log_driver", "json-file") in ("json-file", "local") else "",
        "Name": c["name"], "RestartCount": st.get("restarts", 0), "Driver": "overlay2", "Platform": "linux", "MountLabel": "", "ProcessLabel": "", "AppArmorProfile": "docker-default" if not cfg.get("privileged") else "unconfined",
        "ExecIDs": None,
        "HostConfig": {"Binds": binds or None, "ContainerIDFile": "", "LogConfig": GoStruct({"Type": cfg.get("log_driver", "json-file"), "Config": cfg.get("log_opts") or {}}),
                       "NetworkMode": ("container:" + cfg["netns_of"]) if cfg.get("netns_of") else ("default" if list(rtm.nets_of(c)) == ["bridge"] else next(iter(rtm.nets_of(c)), "none")),
                       "PortBindings": pb or {}, "RestartPolicy": GoStruct({"Name": cfg.get("restart", "no"), "MaximumRetryCount": cfg.get("restart_max", 0)}),
                       "AutoRemove": bool(cfg.get("rm")), "VolumeDriver": "", "VolumesFrom": None, "CapAdd": caps_add, "CapDrop": caps_drop, "CgroupnsMode": cfg.get("cgroupns_mode") or "private",
                       "Dns": cfg.get("dns") or [], "DnsOptions": cfg.get("dns_options") or [], "DnsSearch": cfg.get("dns_search") or [], "ExtraHosts": cfg.get("extra_hosts") or None,
                       "GroupAdd": cfg.get("groups") or None, "IpcMode": cfg.get("ipc_mode") or "private", "Cgroup": "", "Links": cfg.get("links") or None, "OomScoreAdj": cfg.get("oom_score_adj", 0),
                       "PidMode": cfg.get("pid_mode") or "", "Privileged": bool(cfg.get("privileged")), "PublishAllPorts": False, "ReadonlyRootfs": bool(cfg.get("read_only")),
                       "SecurityOpt": cfg.get("security_opt") or None, "Tmpfs": tmpfs or None, "UTSMode": cfg.get("uts_mode") or "", "UsernsMode": cfg.get("userns_mode") or "", "ShmSize": int((cfg.get("shm_mb") or 64) * 1048576),
                       "Runtime": "runc", "Isolation": "", "CpuShares": cfg.get("cpu_shares", 0), "Memory": mem, "NanoCpus": int(float(cfg.get("cpus") or 0) * 1e9), "CgroupParent": cfg.get("cgroup_parent") or "",
                       "BlkioWeight": cfg.get("blkio_weight", 0), "CpusetCpus": cfg.get("cpuset_cpus") or "", "Devices": [{"PathOnHost": d.split(":")[0], "PathInContainer": d.split(":")[0], "CgroupPermissions": "rwm"} for d in cfg.get("devices") or []],
                       "MemoryReservation": int((cfg.get("mem_reservation_mb") or 0) * 1048576), "MemorySwap": swap, "MemorySwappiness": cfg.get("mem_swappiness"),
                       "OomKillDisable": bool(cfg.get("oom_kill_disable")), "PidsLimit": cfg.get("pids_limit") or None, "Ulimits": cfg.get("ulimits") or None, "Init": True if cfg.get("init") else None,
                       "Sysctls": cfg.get("sysctls") or None, "MaskedPaths": None if cfg.get("privileged") else ["/proc/kcore", "/proc/keys", "/proc/timer_list"], "ReadonlyPaths": None if cfg.get("privileged") else ["/proc/bus", "/proc/fs", "/proc/irq", "/proc/sys"]},
        "GraphDriver": {"Data": {"MergedDir": f"/var/lib/docker/overlay2/{fid[:32]}/merged"}, "Name": "overlay2"},
        "Mounts": [{"Type": m["type"], **({"Name": m["source"]} if m["type"] == "volume" else {}), "Source": (rtm.find_volume(state, m["source"]) or {}).get("mountPoint", "") if m["type"] == "volume" else m["source"],
                    "Destination": m["target"], "Driver": "local" if m["type"] == "volume" else None, "Mode": "ro" if m.get("ro") else "", "RW": not m.get("ro"), "Propagation": "rprivate"} for m in cfg.get("mounts", []) if m["type"] != "tmpfs"],
        "Config": {"Hostname": cfg.get("hostname") or c["id"], "Domainname": cfg.get("domainname") or "", "User": cfg.get("user") or "", "AttachStdin": False, "AttachStdout": True, "AttachStderr": True,
                   "ExposedPorts": exposed or None, "Tty": bool(cfg.get("tty")), "OpenStdin": bool(cfg.get("interactive")), "StdinOnce": False, "Env": rtm.env_list(state, c), "Cmd": argv_cmd,
                   "Healthcheck": hcfg, "Image": c["image"], "Volumes": None, "WorkingDir": cfg.get("workdir") or img["cfg"].get("workdir") or "", "Entrypoint": ep, "OnBuild": None,
                   "Labels": cfg.get("labels") or {}, **({"StopSignal": cfg["stop_signal"]} if cfg.get("stop_signal") else {}), **({"StopTimeout": cfg["stop_timeout"]} if cfg.get("stop_timeout") else {})},
        "NetworkSettings": {"Bridge": "", "SandboxID": rtm._h("sb", c["id"]), "HairpinMode": False, "LinkLocalIPv6Address": "", "LinkLocalIPv6PrefixLen": 0, "Ports": pb or {},
                            "SandboxKey": f"/var/run/docker/netns/{c['id']}", "SecondaryIPAddresses": None, "SecondaryIPv6Addresses": None, "EndpointID": "", "Gateway": (rtm.find_network(state, "bridge") or {}).get("gateway", "") if "bridge" in rtm.nets_of(c) else "",
                            "GlobalIPv6Address": "", "GlobalIPv6PrefixLen": 0, "IPAddress": c.get("nets_ip", {}).get("bridge", "") if c["state"] == "running" else "", "IPPrefixLen": 16, "IPv6Gateway": "", "MacAddress": "",
                            "Networks": ns},
    }


def inspect_image(state: dict, img: dict) -> dict:
    ic = img["cfg"]
    return {"Id": img["id"], "RepoTags": [img["repoTag"]] if not img["dangling"] else [], "RepoDigests": [], "Parent": "", "Comment": "", "Created": img["created"],
            "Container": "", "DockerVersion": "24.0.7", "Author": "", "Architecture": (img.get("platform") or "linux/amd64").split("/")[1], "Os": "linux", "Size": int(img["sizeMb"] * 1048576),
            "VirtualSize": int(img["sizeMb"] * 1048576),
            "Config": {"Hostname": "", "Domainname": "", "User": ic.get("user", ""), "Env": ic.get("env", []), "Cmd": ic.get("cmd"), "Healthcheck": ic.get("healthcheck"),
                       "Image": "", "Volumes": {v: {} for v in ic.get("volumes", [])} or None, "WorkingDir": ic.get("workdir", ""), "Entrypoint": ic.get("entrypoint"),
                       "ExposedPorts": {f"{p}/tcp": {} for p in ic.get("exposed", [])} or None, "Labels": ic.get("labels") or None},
            "RootFS": {"Type": "layers", "Layers": [f"sha256:{rtm._h('layer', l.get('key', ''))}" for l in img.get("layers", [])]}, "Metadata": {"LastTagTime": img["created"]}}


# ── commands ────────────────────────────────────────────────────────────────

def _targets(state: dict, names: list[str], o: Out, what: str = "container") -> list[dict]:
    out = []
    for n in names:
        c = rtm.find_container(state, n)
        if c is None:
            o.err(f"Error response from daemon: No such container: {n}" if what == "exec" else f"Error response from daemon: No such container: {n}", 1)
        else:
            out.append(c)
    return out


def cmd_ps(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, pos, err = Flags("ps", value="--filter --format --last", boolean="--all --latest --no-trunc --quiet --size --help",
                           alias={"-a": "--all", "-f": "--filter", "-n": "--last", "-l": "--latest", "-q": "--quiet", "-s": "--size"}).parse(args)
    if "--help" in opts:
        return _out_help("ps")
    if err:
        return o.err(err, 125)
    if pos:
        return o.err(f"\"docker ps\" accepts no arguments.\nSee 'docker ps --help'.\n\nUsage:  docker ps [OPTIONS]", 1)
    rows = _ps_rows(state, opts, o)
    if rows is None:
        return o
    trunc = not _on(opts, "--no-trunc")
    clock = rtm.rt(state).get("clock", 0)
    if _on(opts, "--quiet") and not _opt(opts, "--format"):
        for c in rows:
            o.p(c["id"] if trunc else full_id(c))
        return o
    evidence(state, "ps", "all" if _on(opts, "--all") else "running")
    datas = []
    for c in rows:
        img = rtm.find_image_by_id(state, c["cfg"]["image_id"]) or {"sizeMb": 0}
        datas.append({"ID": c["id"] if trunc else full_id(c), "Image": c["image"], "Command": _cmd_str(state, c, trunc), "CreatedAt": c["created"].replace("T", " ").replace("Z", " +0000 UTC"),
                      "RunningFor": rtm.human_ago(clock - int(c["rtst"].get("created_at", 0))) + " ago", "Ports": ports_str(c, state),
                      "State": rtm.state_name(c), "Status": c["status"], "Size": f"0B (virtual {img['sizeMb']}MB)", "Names": c["shortName"],
                      "Labels": ",".join(f"{k}={v}" for k, v in sorted(c["cfg"].get("labels", {}).items())),
                      "Mounts": ",".join(m["source"] if m["type"] == "volume" else m["target"] for m in c["cfg"].get("mounts", [])),
                      "Networks": ",".join(rtm.nets_of(c)), "LocalVolumes": str(sum(1 for m in c["cfg"].get("mounts", []) if m["type"] == "volume")),
                      "Platform": c.get("platform", "linux/amd64")})
    fmt = _opt(opts, "--format")
    if fmt:
        if _on(opts, "--quiet") and fmt.startswith("table"):
            pass
        format_rows(o, fmt, datas, [("CONTAINER ID", "ID"), ("IMAGE", "Image"), ("COMMAND", "Command"), ("CREATED", "RunningFor"), ("STATUS", "Status"), ("PORTS", "Ports"), ("NAMES", "Names")], "ctr")
        return o
    size_col = _on(opts, "--size")
    table_rows = [[d["ID"], d["Image"], d["Command"], d["RunningFor"], d["Status"], d["Ports"], d["Names"]] + ([d["Size"]] if size_col else []) for d in datas]
    o.p(table(table_rows, ["CONTAINER ID", "IMAGE", "COMMAND", "CREATED", "STATUS", "PORTS", "NAMES"] + (["SIZE"] if size_col else [])))
    return o


def cmd_logs(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, pos, err = Flags("logs", value="--since --until --tail", boolean="--details --follow --timestamps --help",
                           alias={"-f": "--follow", "-t": "--timestamps", "-n": "--tail"}).parse(args)
    if "--help" in opts:
        return _out_help("logs")
    if err:
        return o.err(err, 125)
    if len(pos) != 1:
        return o.err("docker logs requires exactly 1 argument.\nSee 'docker logs --help'.\n\nUsage:  docker logs [OPTIONS] CONTAINER", 1)
    c = rtm.find_container(state, pos[0])
    if c is None:
        return o.err(f"Error response from daemon: No such container: {pos[0]}")
    evidence(state, "logs", c["shortName"])
    if c["cfg"].get("log_driver") in ("none", "syslog", "fluentd", "gelf", "awslogs", "splunk"):
        return o.err("Error response from daemon: configured logging driver does not support reading", 1)
    clock = rtm.rt(state).get("clock", 0)
    started = int(c["rtst"].get("created_at", 0))
    lines = rtm.log_lines(state, c)
    stamped = [(started + i // 2, ln) for i, ln in enumerate(lines)]
    for key, keep in (("--since", lambda t, lim: t >= lim), ("--until", lambda t, lim: t <= lim)):
        v = _opt(opts, key)
        if v is not None:
            lim = _parse_time(v, clock)
            if lim is None:
                return o.err(f"Error response from daemon: invalid value for \"{key[2:]}\": failed to parse value as time or duration: \"{v}\"", 1)
            stamped = [(t, ln) for t, ln in stamped if keep(t, lim)]
    tail = _opt(opts, "--tail", default="all")
    if tail != "all":
        if not tail.isdigit():
            return o.err(f"invalid argument \"{tail}\" for \"-n, --tail\" flag: strconv.ParseInt: parsing \"{tail}\": invalid syntax", 125)
        stamped = stamped[-int(tail):] if int(tail) else []
    for t, ln in stamped:
        o.p((rtm.iso(int(t)).replace("Z", ".000000000Z") + " " if _on(opts, "--timestamps") else "") + ln)
    return o


def cmd_inspect(state: dict, args: list[str], force_type: str | None = None) -> Out:
    o = Out()
    from . import docker_tmpl
    opts, names, err = Flags("inspect", value="--format --type", boolean="--size --help", alias={"-f": "--format", "-s": "--size"}).parse(args)
    if "--help" in opts:
        return _out_help("inspect")
    if err:
        return o.err(err, 125)
    typ = force_type or _opt(opts, "--type")
    fmt = _opt(opts, "--format")
    if typ and typ not in ("container", "image", "network", "volume", "node", "service", "task", "secret", "config", "plugin"):
        return o.err(f"docker: Error response from daemon: unknown type: {typ}", 1)
    if not names:
        return o.err("docker inspect: \"inspect\" requires at least 1 argument.\nSee 'docker inspect --help'.\n\nUsage:  docker inspect [OPTIONS] NAME|ID [NAME|ID...]", 1)
    objs = []
    for n in names:
        obj = None
        c = rtm.find_container(state, n) if typ in (None, "container") else None
        if c:
            obj = inspect_container(state, c)
            if _on(opts, "--size"):
                img = rtm.find_image_by_id(state, c["cfg"]["image_id"]) or {"sizeMb": 0}
                obj["SizeRw"] = len(c.get("cow") or {}) * 1024
                obj["SizeRootFs"] = int(img["sizeMb"] * 1048576)
            evidence(state, "inspect", c["shortName"])
        elif typ in (None, "image") and rtm.find_image(state, n):
            obj = inspect_image(state, rtm.find_image(state, n))
            evidence(state, "inspect-image", n)
        elif typ in (None, "network") and rtm.find_network(state, n):
            net = rtm.find_network(state, n)
            obj = inspect_network(state, net)
            evidence(state, "inspect-network", net["name"])
        elif typ in (None, "volume") and rtm.find_volume(state, n):
            v = rtm.find_volume(state, n)
            obj = {"CreatedAt": v["created"], "Driver": v.get("driver", "local"), "Labels": v.get("labels") or None, "Mountpoint": v["mountPoint"],
                   "Name": v["name"], "Options": v.get("options") or None, "Scope": "local"}
            evidence(state, "inspect-volume", v["name"])
        if obj is None:
            o.err(f"Error: No such {typ or 'object'}: {n}" if fmt is None or typ else f"Error: No such object: {n}")
            o.code = 1
        else:
            objs.append(obj)
    if fmt:
        for obj in objs:
            try:
                o.p(docker_tmpl.render(fmt, obj))
            except docker_tmpl.TemplateError as exc:
                o.err(f"template: :1: executing \"\" at <{fmt.strip('{} ')[:40]}>: {exc}", 1)
    else:
        o.lines.append(json.dumps(objs, indent=4)) if objs else o.lines.append("[]")
        if objs and o.elines:
            # real docker prints the JSON array after the per-name errors
            pass
    return o


def cmd_exec(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, rest, err = Flags("exec", value="--env --env-file --user --workdir --detach-keys", boolean="--detach --interactive --tty --privileged --help",
                            alias={"-d": "--detach", "-i": "--interactive", "-t": "--tty", "-e": "--env", "-u": "--user", "-w": "--workdir"}, stop=True).parse(args)
    if "--help" in opts:
        return _out_help("exec")
    if err:
        return o.err(err, 125)
    if len(rest) < 2:
        return o.err("docker exec requires at least 2 arguments\nSee 'docker exec --help'.\n\nUsage:  docker exec [OPTIONS] CONTAINER COMMAND [ARG...]", 1)
    c = rtm.find_container(state, rest[0])
    if c is None:
        return o.err(f"Error response from daemon: No such container: {rest[0]}")
    if c["state"] != "running":
        if c["state"] == "restarting":
            return o.err(f"Error response from daemon: Container {full_id(c)} is restarting, wait until the container is running", 1)
        return o.err(f"Error response from daemon: container {full_id(c)} is not running", 1)
    if c["rtst"].get("paused"):
        return o.err(f"Error response from daemon: Container {full_id(c)} is paused, unpause the container before exec", 1)
    user, workdir = _opt(opts, "--user"), _opt(opts, "--workdir")
    env = list(opts.get("--env", []))
    for f in opts.get("--env-file", []):
        got, e2 = _read_env_file(state, f)
        if got is None:
            return o.err(f"docker: {e2}.", 125)
        env += [x for x in got if "=" in x]
    evidence(state, "exec", c["shortName"])
    probe_c = _exec_target(state, c, user, env, workdir)
    uid, gid, uerr = rtm.resolve_user(state, probe_c)
    if uerr:
        return o.err(f"Error response from daemon: unable to find user {user}: no matching entries in passwd file", 126)
    cwd = workdir or c["cfg"].get("workdir") or (rtm.find_image_by_id(state, c["cfg"]["image_id"]) or {"cfg": {}})["cfg"].get("workdir") or "/"
    argv = rest[1:]
    if argv[0] in ("sh", "bash", "ash", "/bin/sh", "/bin/bash", "/bin/ash") and len(argv) == 1 and not _on(opts, "--detach"):
        o.p("(this lab terminal is not an interactive TTY, so the shell would exit at once. Run the command directly, for example: docker exec " + rest[0] + " ls /)")
        return o
    code, out = rtm.exec_command(state, probe_c, argv, uid, gid, cwd)
    if _on(opts, "--detach"):
        return o
    if out:
        o.p(out)
    o.code = code
    return o


def start_container(state: dict, c: dict, o: Out) -> bool:
    if c["state"] == "running":
        return True
    ok, msg = rtm.boot(state, c)
    if not ok:
        o.err(f"Error response from daemon: {msg.replace('Error response from daemon: ', '')}\nError: failed to start containers: {c['shortName']}", 1)
        return False
    return True


def cmd_start(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, names, err = Flags("start", value="--detach-keys", boolean="--attach --interactive --help", alias={"-a": "--attach", "-i": "--interactive"}).parse(args)
    if "--help" in opts:
        return _out_help("start")
    if err:
        return o.err(err, 125)
    if not names:
        return o.err("\"docker start\" requires at least 1 argument.\nSee 'docker start --help'.\n\nUsage:  docker start [OPTIONS] CONTAINER [CONTAINER...]", 1)
    for c in _targets(state, names, o):
        if c["state"] == "running":
            if not _on(opts, "--attach"):
                o.p(c["shortName"])
            continue
        if start_container(state, c, o):
            if _on(opts, "--attach"):
                for ln in c["rtst"].get("logs", [])[-20:]:
                    o.p(ln)
            else:
                o.p(c["shortName"])
    if o.elines and len(names) > 1:
        o.err("Error: failed to start containers: " + ", ".join(n for n in names if rtm.find_container(state, n) is None or rtm.find_container(state, n)["state"] != "running"), 1)
    return o


def cmd_stop(state: dict, args: list[str], kill: bool = False) -> Out:
    o = Out()
    verb = "kill" if kill else "stop"
    opts, names, err = Flags(verb, value="--time --signal", boolean="--help", alias={"-t": "--time", "-s": "--signal"}).parse(args)
    if "--help" in opts:
        return _out_help(verb)
    if err:
        return o.err(err, 125)
    if not names:
        return o.err(f"\"docker {verb}\" requires at least 1 argument.\nSee 'docker {verb} --help'.\n\nUsage:  docker {verb} [OPTIONS] CONTAINER [CONTAINER...]", 1)
    sig = (_opt(opts, "--signal", default="KILL") if kill else _opt(opts, "--signal", default="")).upper().removeprefix("SIG")
    timeout = _opt(opts, "--time")
    if timeout is not None and not re.fullmatch(r"-?\d+", timeout):
        return o.err(f"invalid argument \"{timeout}\" for \"-t, --time\" flag: strconv.ParseInt: parsing \"{timeout}\": invalid syntax", 125)
    for c in _targets(state, names, o):
        if c["state"] in ("running", "restarting"):
            if kill and sig not in ("KILL", "9", "TERM", "15", "INT", "2", "QUIT", "3", "HUP", "1", "USR1", "10", "USR2", "12", "STOP", "CONT"):
                o.err(f"Error response from daemon: Invalid signal: {sig}", 1)
                continue
            rtm.deliver_signal(state, c, sig or "TERM", kill=kill, timeout=int(timeout) if timeout is not None else None)
            c["cfg"]["_stopped_by_user"] = True
        elif kill:
            o.err(f"Error response from daemon: cannot kill container: {c['shortName']}: Container {full_id(c)} is not running", 1)
            continue
        o.p(c["shortName"])
    return o


def cmd_restart(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, names, err = Flags("restart", value="--time --signal", boolean="--help", alias={"-t": "--time", "-s": "--signal"}).parse(args)
    if "--help" in opts:
        return _out_help("restart")
    if err:
        return o.err(err, 125)
    if not names:
        return o.err("\"docker restart\" requires at least 1 argument.\nSee 'docker restart --help'.\n\nUsage:  docker restart [OPTIONS] CONTAINER [CONTAINER...]", 1)
    for c in _targets(state, names, o):
        if c["state"] in ("running", "restarting"):
            rtm.deliver_signal(state, c, "TERM", kill=False, timeout=int(_opt(opts, "--time")) if _opt(opts, "--time", default="").lstrip("-").isdigit() else None)
        c["rtst"]["restarts"] = 0
        c["cfg"].pop("_stopped_by_user", None)
        if start_container(state, c, o):
            o.p(c["shortName"])
    return o


def cmd_rm(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, names, err = Flags("rm", boolean="--force --volumes --link --help", alias={"-f": "--force", "-v": "--volumes", "-l": "--link"}).parse(args)
    if "--help" in opts:
        return _out_help("rm")
    if err:
        return o.err(err, 125)
    force = _on(opts, "--force")
    if not names:
        return o.err("\"docker rm\" requires at least 1 argument.\nSee 'docker rm --help'.\n\nUsage:  docker rm [OPTIONS] CONTAINER [CONTAINER...]", 1)
    for n in names:
        c = rtm.find_container(state, n)
        if c is None:
            if not force:
                o.err(f"Error response from daemon: No such container: {n}", 1)
            continue
        if c["state"] in ("running", "restarting") and not force:
            o.err(f"Error response from daemon: cannot remove container \"/{c['shortName']}\": container is {'running' if c['state'] == 'running' else 'restarting'}: stop the container before removing or force remove", 1)
            continue
        if c["state"] in ("running", "restarting"):
            rtm.deliver_signal(state, c, "KILL", kill=True)
        rtm.evt(state, "container", "destroy", c)
        remove_container(state, c, force)
        if _on(opts, "--volumes"):
            for m in c["cfg"].get("mounts", []):
                if m["type"] == "volume" and m.get("anon"):
                    state["volumes"] = [v for v in state.get("volumes", []) if v["name"] != m["source"]]
        o.p(c["shortName"] if not n.startswith("/") else n)
    return o


def cmd_update(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, names, err = UPDATE_FLAGS.parse(args)
    if "--help" in opts:
        return _out_help("update")
    if err:
        return o.err(err, 125)
    kv = {k: v[-1] for k, v in opts.items()}
    if not names:
        return o.err("\"docker update\" requires at least 1 argument.\nSee 'docker update --help'.\n\nUsage:  docker update [OPTIONS] CONTAINER [CONTAINER...]", 125)
    if not kv:
        return o.err("You must provide one or more flags when using this command.\n\nSee 'docker update --help'.", 1)
    for c in _targets(state, names, o):
        cfg = c["cfg"]
        if cfg.get("rm") and "--restart" in kv:
            o.err("Error response from daemon: Restart policy cannot be updated because AutoRemove is enabled for the container", 1)
            continue
        new_mem = cfg.get("memory_mb")
        new_swap = cfg.get("swap_mb")
        if "--memory" in kv:
            new_mem = rtm.parse_size_mb(kv["--memory"]) if kv["--memory"] != "0" else 0
            if new_mem is None or (new_mem and new_mem < 6):
                o.err("Error response from daemon: Minimum memory limit allowed is 6MB", 1)
                continue
        if "--memory-swap" in kv:
            new_swap = -1 if kv["--memory-swap"] == "-1" else rtm.parse_size_mb(kv["--memory-swap"])
            if new_swap not in (-1, None) and new_mem and new_swap < new_mem:
                o.err("Error response from daemon: Minimum memoryswap limit should be larger than memory limit, see usage", 1)
                continue
        elif "--memory" in kv and cfg.get("memory_mb") and new_mem:
            cur_swap_total = cfg.get("swap_mb") if cfg.get("swap_mb") is not None else cfg["memory_mb"] * 2
            if cur_swap_total != -1 and new_mem > cur_swap_total:
                o.err("Error response from daemon: Memory limit should be smaller than already set memoryswap limit, update the memoryswap at the same time", 1)
                continue
        if "--memory-reservation" in kv:
            rmb = rtm.parse_size_mb(kv["--memory-reservation"])
            if rmb is None or (new_mem and rmb > new_mem):
                o.err("Error response from daemon: Minimum memory limit can not be less than memory reservation limit, see usage", 1)
                continue
            cfg["mem_reservation_mb"] = rmb
        if "--cpus" in kv:
            try:
                cv = float(kv["--cpus"])
            except ValueError:
                o.err(f"invalid argument \"{kv['--cpus']}\" for \"--cpus\" flag: can't parse NanoCPUs value \"{kv['--cpus']}\"", 125)
                continue
            if cv > HOST_CPUS:
                o.err(f"Error response from daemon: Range of CPUs is from 0.01 to {HOST_CPUS}.00, as there are only {HOST_CPUS} CPUs available.", 1)
                continue
            cfg["cpus"] = kv["--cpus"] if cv else 0
        for key, field in (("--cpu-shares", "cpu_shares"), ("--pids-limit", "pids_limit"), ("--blkio-weight", "blkio_weight")):
            if key in kv:
                if not re.fullmatch(r"-?\d+", kv[key]):
                    o.err(f"invalid argument \"{kv[key]}\" for \"{key}\" flag: strconv.ParseInt: parsing \"{kv[key]}\": invalid syntax", 125)
                    break
                cfg[field] = int(kv[key])
        if "--cpuset-cpus" in kv:
            cfg["cpuset_cpus"] = kv["--cpuset-cpus"]
        cfg["memory_mb"], cfg["swap_mb"] = new_mem or 0, new_swap
        spec_mem = float((c["rtst"].get("app") or {}).get("mem_mb", 0))
        if c["state"] == "running" and new_mem and spec_mem > new_mem:
            # the kernel kills a process whose working set no longer fits the new limit
            rtm.stop_view(state, c, 137)
            c["rtst"]["oom"] = True
            rtm.evt(state, "container", "oom", c)
            rtm.evt(state, "container", "die", c, {"exitCode": "137"})
        if "--restart" in kv:
            pol, _, mx = kv["--restart"].partition(":")
            if pol not in ("no", "always", "unless-stopped", "on-failure"):
                o.err(f"Error response from daemon: invalid restart policy {pol}", 1)
                continue
            cfg["restart"], cfg["restart_max"] = pol, int(mx) if mx.isdigit() else 0
            if pol in ("no",) and c["state"] == "restarting":
                rtm.stop_view(state, c, c["exitCode"])
        rtm._finish_view(state, c)
        rtm.evt(state, "container", "update", c)
        o.p(c["shortName"])
    return o


def cmd_pull(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, refs, err = Flags("pull", value="--platform", boolean="--all-tags --disable-content-trust --quiet --help", alias={"-a": "--all-tags", "-q": "--quiet"}).parse(args)
    if "--help" in opts:
        return _out_help("pull")
    if err:
        return o.err(err, 125)
    if len(refs) != 1:
        return o.err("\"docker pull\" requires exactly 1 argument.\nSee 'docker pull --help'.\n\nUsage:  docker pull [OPTIONS] NAME[:TAG|@DIGEST]", 1)
    ref = refs[0]
    plat = _opt(opts, "--platform")
    if plat and plat not in PLATFORMS:
        return o.err(f"Error response from daemon: \"{plat}\": unknown operating system or architecture: invalid argument", 1)
    ok, why = valid_ref(ref)
    if not ok:
        return o.err(f"invalid reference format{': repository name must be lowercase' if 'lowercase' in why else ''}", 1)
    repo, tag = rtm.split_ref(ref)
    if registry_host_of(repo):
        if pull_from_registry(state, ref, o) is None:
            evidence(state, "pull-fail", ref)
        return o
    if "@" in ref:
        return o.err("pulling by digest is not modelled in this lab environment")
    spec = rtm.hub_lookup(repo, tag)
    if spec is None:
        if repo in rtm.HUB:
            return o.err(f"Error response from daemon: manifest for {repo}:{tag} not found: manifest unknown: manifest unknown", 1)
        return o.err(f"Error response from daemon: pull access denied for {repo}, repository does not exist or may require 'docker login': denied: requested access to the resource is denied", 1)
    short = repo[len("docker.io/"):] if repo.startswith("docker.io/") else repo
    short = short[len("library/"):] if short.startswith("library/") else short
    existing = rtm.find_image(state, f"{short}:{tag}")
    want = plat or "linux/amd64"
    if not _on(opts, "--quiet"):
        o.p(f"{tag}: Pulling from library/{short}")
    o.p("Digest: sha256:" + rtm._h("dig", repo, tag)[:64])
    if existing and existing.get("platform", "linux/amd64") == want:
        o.p(f"Status: Image is up to date for {short}:{tag}")
    else:
        o.p(f"Status: Downloaded newer image for {short}:{tag}")
        state["images"] = [i for i in state.get("images", []) if not (i["repository"] == short and i["tag"] == tag)]
        state.setdefault("images", []).append(rtm.image_from_hub(state, short, tag, platform=want))
        rtm.evt(state, "image", "pull", f"{short}:{tag}")
    o.p(f"docker.io/library/{short}:{tag}")
    return o


def cmd_images(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, pos, err = Flags("images", value="--filter --format", boolean="--all --digests --no-trunc --quiet --help",
                           alias={"-a": "--all", "-q": "--quiet", "-f": "--filter"}).parse(args)
    if "--help" in opts:
        return _out_help("images")
    if err:
        return o.err(err, 125)
    all_ = _on(opts, "--all")
    rows = [i for i in state.get("images", []) if all_ or not i.get("dangling")]
    for f in opts.get("--filter", []):
        k, v, neg = _split_filter(f)
        if k == "dangling":
            rows = [i for i in state.get("images", []) if bool(i.get("dangling")) == (v == "true")]
        elif k == "reference":
            rows = [i for i in rows if fnmatch.fnmatch(i["repoTag"], v) or fnmatch.fnmatch(i["repository"], v)]
        elif k == "label":
            rows = [i for i in rows if _lbl_match(i["cfg"].get("labels") or {}, v, neg)]
        elif k in ("before", "since"):
            ref = rtm.find_image(state, v)
            if ref is None:
                return o.err(f"Error response from daemon: No such image: {v}", 1)
            idx = {id(i): n for n, i in enumerate(state["images"])}
            rows = [i for i in rows if (idx[id(i)] > idx[id(ref)] if k == "before" else idx[id(i)] < idx[id(ref)])]
        else:
            return o.err(f"Error response from daemon: Invalid filter '{k}'", 1)
    if pos:
        rr, tt = rtm.split_ref(pos[0]) if ":" in pos[0].rsplit("/", 1)[-1] else (pos[0], None)
        rows = [i for i in rows if i["repository"] == rr and (tt is None or i["tag"] == tt)]
    trunc = not _on(opts, "--no-trunc")
    evidence(state, "images", "")
    if _on(opts, "--quiet") and not _opt(opts, "--format"):
        for i in rows:
            o.p(i["id"].replace("sha256:", "")[:12] if trunc else i["id"])
        return o
    datas = [{"Repository": i["repository"], "Tag": i["tag"], "ID": i["id"].replace("sha256:", "")[:12] if trunc else i["id"], "Digest": "sha256:" + rtm._h("dig", i["id"])[:64],
              "CreatedSince": _image_age(state, i), "CreatedAt": i["created"].replace("T", " ").replace("Z", " +0000 UTC"), "Size": f"{i['sizeMb']}MB" if i["sizeMb"] < 1000 else f"{i['sizeMb'] / 1000:.3g}GB",
              "Containers": str(sum(1 for c in state.get("containers", []) if c["cfg"]["image_id"] == i["id"]))} for i in rows]
    fmt = _opt(opts, "--format")
    if fmt:
        format_rows(o, fmt, datas, [("REPOSITORY", "Repository"), ("TAG", "Tag"), ("IMAGE ID", "ID"), ("CREATED", "CreatedSince"), ("SIZE", "Size")])
        return o
    cols = ["REPOSITORY", "TAG"] + (["DIGEST"] if _on(opts, "--digests") else []) + ["IMAGE ID", "CREATED", "SIZE"]
    o.p(table([[d["Repository"], d["Tag"]] + ([d["Digest"]] if _on(opts, "--digests") else []) + [d["ID"], d["CreatedSince"], d["Size"]] for d in datas], cols))
    return o


def cmd_rmi(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, names, err = Flags("rmi", boolean="--force --no-prune --help", alias={"-f": "--force"}).parse(args)
    if "--help" in opts:
        return _out_help("rmi")
    if err:
        return o.err(err, 125)
    if not names:
        return o.err("\"docker rmi\" requires at least 1 argument.\nSee 'docker rmi --help'.\n\nUsage:  docker rmi [OPTIONS] IMAGE [IMAGE...]", 1)
    force = _on(opts, "--force")
    for n in names:
        img = rtm.find_image(state, n)
        if not img:
            o.err(f"Error response from daemon: No such image: {n}")
            continue
        by_id = n.replace("sha256:", "") == img["id"].replace("sha256:", "")[:len(n.replace("sha256:", ""))] and ":" not in n and "/" not in n
        siblings = [i for i in state["images"] if i["id"] == img["id"]]
        users = [c for c in state.get("containers", []) if c["cfg"]["image_id"] == img["id"]]
        if by_id and len(siblings) > 1 and not force:
            o.err(f"Error response from daemon: conflict: unable to delete {img['id'].replace('sha256:', '')[:12]} (must be forced) - image is referenced in multiple repositories")
            continue
        if users and not force and (len(siblings) == 1 or by_id):
            o.err(f"Error response from daemon: conflict: unable to remove repository reference \"{n}\" (must force) - container {users[0]['id']} is using its referenced image {img['id'].replace('sha256:', '')[:12]}")
            continue
        targets = siblings if by_id else [img]
        for t in targets:
            state["images"] = [i for i in state["images"] if i is not t]
            if t.get("repoTag") and t["repoTag"] != "<none>:<none>":
                o.p(f"Untagged: {t['repoTag']}")
                rtm.evt(state, "image", "untag", t["repoTag"])
        if not any(i["id"] == img["id"] for i in state["images"]):
            if users:
                # the container keeps its layers; the image id stays addressable as a dangling row
                dang = copy.deepcopy(img)
                dang.update(repository="<none>", tag="<none>", repoTag="<none>:<none>", dangling=True)
                state["images"].append(dang)
            else:
                o.p(f"Deleted: {img['id']}")
                rtm.evt(state, "image", "delete", img["id"])
    return o


def cmd_tag(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, pos, err = Flags("tag", boolean="--help").parse(args)
    if "--help" in opts:
        return _out_help("tag")
    if len(pos) != 2:
        return o.err("\"docker tag\" requires exactly 2 arguments.\nSee 'docker tag --help'.\n\nUsage:  docker tag SOURCE_IMAGE[:TAG] TARGET_IMAGE[:TAG]", 1)
    src = rtm.find_image(state, pos[0])
    if not src:
        return o.err(f"Error response from daemon: No such image: {pos[0]}")
    ok, why = valid_ref(pos[1])
    if not ok:
        return o.err(f"Error parsing reference: \"{pos[1]}\" is not a valid repository/tag: {why.replace('invalid reference format: ', 'invalid reference format: ')}", 1)
    repo, tag = rtm.split_ref(pos[1])
    state["images"] = [i for i in state["images"] if not (i["repository"] == repo and i["tag"] == tag)]
    row = copy.deepcopy(src)
    row.update(repository=repo, tag=tag, repoTag=f"{repo}:{tag}", dangling=False)
    state["images"].insert(0, row)
    rtm.evt(state, "image", "tag", f"{repo}:{tag}")
    return o


def cmd_login(state: dict, args: list[str]) -> Out:
    from . import docker_daemon as dmn
    o = Out()
    opts, pos, err = Flags("login", value="--username --password", boolean="--password-stdin --help", alias={"-u": "--username", "-p": "--password"}).parse(args)
    if "--help" in opts:
        return _out_help("login")
    if err:
        return o.err(err, 125)
    user, pw = _opt(opts, "--username"), _opt(opts, "--password")
    stdin_pw = _on(opts, "--password-stdin")
    if pw is not None and stdin_pw:
        return o.err("--password and --password-stdin are mutually exclusive", 1)
    if stdin_pw:
        if user is None:
            return o.err("Must provide --username with --password-stdin", 1)
        lines = rtm.rt(state).get("_stdin") or []
        pw = lines[0].rstrip("\r\n") if lines else ""
        if not pw:
            return o.err("Error: Cannot perform an interactive login from a non TTY device", 1)
    reg = registry(state)
    host = pos[0] if pos else "docker.io"
    if host != reg["host"]:
        return o.err(f"Error response from daemon: Get \"https://{host}/v2/\": dial tcp: lookup {host.split(':')[0]} on 127.0.0.11:53: no such host", 1)
    if dmn.registry_status(state, host) == "http":
        return o.err(f"Error response from daemon: Get \"https://{host}/v2/\": http: server gave HTTP response to HTTPS client", 1)
    if user is None or pw is None:
        return o.err("Error: Cannot perform an interactive login from a non TTY device. Use -u USER -p PASSWORD (or --password-stdin) in this lab terminal.", 1)
    if user != reg["user"] or pw != reg["password"]:
        return o.err("Error response from daemon: Get \"https://%s/v2/\": unauthorized: incorrect username or password" % host, 1)
    reg["logged_in"] = True
    evidence(state, "login", host)
    if _opt(opts, "--password") is not None:
        o.p("WARNING! Using --password via the CLI is insecure. Use --password-stdin.")
    o.p("WARNING! Your password will be stored unencrypted in /home/labuser/.docker/config.json.\nConfigure a credential helper to remove this warning. See\nhttps://docs.docker.com/engine/reference/commandline/login/#credentials-store\n")
    o.p("Login Succeeded")
    return o


def cmd_push(state: dict, args: list[str]) -> Out:
    from . import docker_daemon as dmn
    o = Out()
    opts, refs, err = Flags("push", boolean="--all-tags --disable-content-trust --quiet --help", alias={"-a": "--all-tags", "-q": "--quiet"}).parse(args)
    if "--help" in opts:
        return _out_help("push")
    if err:
        return o.err(err, 125)
    if len(refs) != 1:
        return o.err("\"docker push\" requires exactly 1 argument.\nSee 'docker push --help'.\n\nUsage:  docker push [OPTIONS] NAME[:TAG]", 1)
    ref = refs[0]
    ok, why = valid_ref(ref)
    if not ok:
        return o.err(f"invalid reference format{': repository name must be lowercase' if 'lowercase' in why else ''}", 1)
    repo, tag = rtm.split_ref(ref)
    if _on(opts, "--all-tags"):
        tags = [i for i in state.get("images", []) if i["repository"] == repo and not i.get("dangling")]
        if not tags:
            return o.err(f"An image does not exist locally with the tag: {repo}", 1)
        res = Out()
        for t in tags:
            sub = cmd_push(state, [f"{repo}:{t['tag']}"])
            res.lines += sub.lines
            if sub.code:
                res.code = sub.code
        return res
    img = rtm.find_image(state, f"{repo}:{tag}")
    if img is None:
        return o.err(f"tag does not exist: {repo}:{tag}" if tag != "latest" or any(i["repository"] == repo for i in state["images"]) else f"An image does not exist locally with the tag: {repo}", 1)
    host = registry_host_of(repo)
    reg = registry(state)
    if host is None or host != reg["host"]:
        o.p(f"The push refers to repository [{'docker.io/' + repo if host is None else repo}]")
        return o.err("denied: requested access to the resource is denied" if host is None else
                     f"Get \"https://{host}/v2/\": dial tcp: lookup {host.split(':')[0]}: no such host", 1)
    if dmn.registry_status(state, host) == "http":
        o.p(f"The push refers to repository [{repo}]")
        return o.err(f"Get \"https://{host}/v2/\": http: server gave HTTP response to HTTPS client", 1)
    if reg["auth_required"] and not reg["logged_in"]:
        o.p(f"The push refers to repository [{repo}]")
        return o.err("no basic auth credentials", 1)
    name = repo[len(host) + 1:]
    digest = "sha256:" + rtm._h("manifest", img["id"], tag)[:64]
    snap = copy.deepcopy(img)
    reg["repos"].setdefault(name, {})[tag] = {"digest": digest, "image_id": img["id"], "image": snap, "pushed": rtm.rt(state).get("clock", 0)}
    o.p(f"The push refers to repository [{repo}]")
    for l in img.get("layers", [])[:4]:
        o.p(f"{rtm._h('layer', l.get('key', ''))[:12]}: Pushed")
    o.p(f"{tag}: digest: {digest} size: 1573")
    evidence(state, "push", f"{name}:{tag}")
    rtm.evt(state, "image", "push", f"{repo}:{tag}")
    return o


def cmd_history(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, names, err = Flags("history", value="--format", boolean="--human --no-trunc --quiet --help", alias={"-H": "--human", "-q": "--quiet"}).parse(args)
    if "--help" in opts:
        return _out_help("history")
    if err:
        return o.err(err, 125)
    if len(names) != 1:
        return o.err("\"docker history\" requires exactly 1 argument.\nSee 'docker history --help'.\n\nUsage:  docker history [OPTIONS] IMAGE", 1)
    img = rtm.find_image(state, names[0])
    if not img:
        return o.err(f"Error response from daemon: No such image: {names[0]}")
    evidence(state, "history", names[0])
    layers = list(reversed(img.get("layers", [])))
    trunc = not _on(opts, "--no-trunc")
    human = _opt(opts, "--human", default="true") != "false"
    datas = []
    for k, l in enumerate(layers):
        by = l["instr"]
        if trunc and len(by) > 45:
            by = by[:44] + "…"
        by = "/bin/sh -c #(nop)  " + by if l["instr"].split(" ", 1)[0] in ("CMD", "ENTRYPOINT", "EXPOSE", "ENV", "WORKDIR", "USER", "LABEL", "HEALTHCHECK", "VOLUME", "ARG") and trunc else by
        sz = l.get("size_mb")
        if sz is None:
            sz = 0 if l.get("cached") and not l["instr"].startswith("FROM") else (img["sizeMb"] if l["instr"].startswith("FROM") and len(layers) == 1 else 0)
        datas.append({"ID": img["id"].replace("sha256:", "")[:12] if k == 0 else "<missing>", "CreatedSince": "2 days ago", "CreatedAt": img["created"], "CreatedBy": by,
                      "Size": (_size_h(sz) if human else str(int(sz * 1048576))), "Comment": ""})
    if _on(opts, "--quiet"):
        for d in datas:
            o.p(d["ID"])
        return o
    fmt = _opt(opts, "--format")
    if fmt:
        format_rows(o, fmt, datas, [("IMAGE", "ID"), ("CREATED", "CreatedSince"), ("CREATED BY", "CreatedBy"), ("SIZE", "Size"), ("COMMENT", "Comment")])
        return o
    o.p(table([[d["ID"], d["CreatedSince"], d["CreatedBy"], d["Size"], d["Comment"]] for d in datas], ["IMAGE", "CREATED", "CREATED BY", "SIZE", "COMMENT"]))
    return o


def cmd_build(state: dict, args: list[str], buildx: bool = False) -> Out:
    from . import docker_shell
    o = Out()
    opts, pos, err = BUILD_FLAGS.parse(args)
    if "--help" in opts:
        return _out_help("build")
    if err:
        return o.err(err, 125)
    if not pos:
        return o.err("ERROR: \"docker buildx build\" requires exactly 1 argument.\nSee 'docker buildx build --help'.\n\nUsage:  docker buildx build [OPTIONS] PATH | URL | -", 1)
    if len(pos) > 1:
        return o.err("ERROR: \"docker buildx build\" requires exactly 1 argument.\nSee 'docker buildx build --help'.\n\nUsage:  docker buildx build [OPTIONS] PATH | URL | -", 1)
    ctx = pos[0]
    tags = list(opts.get("--tag", []))
    for t in tags:
        ok, why = valid_ref(t)
        if not ok:
            return o.err(f"ERROR: invalid tag \"{t}\": {why}", 1)
    bargs: dict[str, str] = {}
    shenv = docker_shell.shell_env(state)
    for ba in opts.get("--build-arg", []):
        k, eq, v = ba.partition("=")
        if not eq:
            if k not in shenv:
                continue
            v = shenv[k]
        bargs[k] = v
    abs_ctx = docker_shell.abspath(state, ctx)
    files = rtm.context_files(state)
    ctx_prefix = ""
    if abs_ctx != PROJECT_DIR:
        if abs_ctx.startswith(PROJECT_DIR + "/") and any(k.startswith(abs_ctx[len(PROJECT_DIR) + 1:] + "/") for k in files):
            ctx_prefix = abs_ctx[len(PROJECT_DIR) + 1:] + "/"
        elif ctx.startswith(("http://", "https://", "git@", "github.com")):
            return o.err(f"ERROR: failed to solve: failed to fetch remote {ctx}: dial tcp: lookup {ctx.split('/')[2] if '//' in ctx else ctx}: no such host", 1)
        else:
            return o.err(f"ERROR: unable to prepare context: path \"{ctx}\" not found", 1)
    fname = _opt(opts, "--file", default="Dockerfile")
    fkey = docker_shell.fkey(state, fname) if "/" in fname or fname.startswith(".") else fname
    df = files.get(ctx_prefix + fkey) or files.get(fkey)
    if df is None:
        return o.err(f"ERROR: failed to solve: failed to read dockerfile: open {fname}: no such file or directory", 1)
    plat = _opt(opts, "--platform")
    if plat:
        for p in plat.split(","):
            if p not in PLATFORMS:
                return o.err(f"ERROR: failed to solve: failed to parse platform {p}: \"{p}\" is an invalid component of \"{p}\": platform specifier component must match \"^[A-Za-z0-9_-]+$\": invalid argument", 1)
    for sec in opts.get("--secret", []):
        kv = dict(x.split("=", 1) for x in sec.split(",") if "=" in x)
        if "src" in kv and docker_shell.fkey(state, kv["src"]) not in files:
            return o.err(f"ERROR: failed to solve: failed to read secret source {kv['src']}: no such file or directory", 1)
    labels = {}
    for l in opts.get("--label", []):
        k, _, v = l.partition("=")
        labels[k] = v
    res = rtm.build(state, df.get("content", ""), tags, bargs, _on(opts, "--no-cache"), target=_opt(opts, "--target"), platform=plat,
                    labels=labels, ctx_prefix=ctx_prefix, pull=_on(opts, "--pull"), dockerfile_name=fname)
    quiet = _on(opts, "--quiet")
    if not quiet:
        for ln in res["log"]:
            o.p(ln)
    if not res["ok"]:
        o.err("ERROR: " + res["error"], 1)
        rtm.rt(state).setdefault("evidence", []).append({"kind": "build-fail", "target": res.get("failed_step", ""), "clock": rtm.rt(state).get("clock", 0)})
        rtm.rt(state).setdefault("build_errors", []).append(res["error"])
        return o
    rtm.add_image(state, res["image"], tags or ["<none>:<none>"] if tags else [])
    if not tags:
        img = copy.deepcopy(res["image"])
        img.update(repository="<none>", tag="<none>", repoTag="<none>:<none>", dangling=True)
        state["images"].insert(0, img)
    if _opt(opts, "--iidfile"):
        docker_shell._write_host(state, _opt(opts, "--iidfile"), res["image"]["id"], False, True, Out())
    if quiet:
        o.p(res["image"]["id"])
    if _on(opts, "--push"):
        for t in tags:
            sub = cmd_push(state, [t])
            o.lines += sub.lines
            if sub.code:
                o.code = sub.code
                return o
    rtm.advance(state, int(res["seconds"]))
    evidence(state, "build", ",".join(tags))
    rtm.evt(state, "image", "build", ",".join(tags) or res["image"]["id"])
    return o


def cmd_network(state: dict, args: list[str]) -> Out:
    o = Out()
    if not args or args[0] in ("--help", "-h"):
        return _out_help("network")
    sub, rest = args[0], args[1:]
    if sub in ("ls", "list"):
        opts, pos, err = Flags("network ls", value="--filter --format", boolean="--no-trunc --quiet --help", alias={"-f": "--filter", "-q": "--quiet"}).parse(rest)
        if err:
            return o.err(err, 125)
        rows = list(state.get("networks", []))
        for f in opts.get("--filter", []):
            k, v, neg = _split_filter(f)
            if k == "driver":
                rows = [n for n in rows if n["driver"] == v]
            elif k == "name":
                rows = [n for n in rows if v in n["name"]]
            elif k == "id":
                rows = [n for n in rows if n["id"].startswith(v)]
            elif k == "label":
                rows = [n for n in rows if _lbl_match(n.get("labels") or {}, v, neg)]
            elif k == "type":
                rows = [n for n in rows if (n["name"] in rtm.DEFAULT_NETS) == (v == "builtin")]
            elif k == "scope":
                rows = [n for n in rows if v == "local"]
            else:
                return o.err(f"Error response from daemon: Invalid filter '{k}'", 1)
        if _on(opts, "--quiet") and not _opt(opts, "--format"):
            for n in rows:
                o.p(n["id"][:12])
            return o
        datas = [{"ID": n["id"][:12], "Name": n["name"], "Driver": n["driver"], "Scope": n.get("scope", "local"), "IPv6": "false", "Internal": "true" if n["internal"] else "false",
                  "Labels": ",".join(f"{k}={v}" for k, v in (n.get("labels") or {}).items()), "CreatedAt": n["created"]} for n in rows]
        if _opt(opts, "--format"):
            format_rows(o, _opt(opts, "--format"), datas, [("NETWORK ID", "ID"), ("NAME", "Name"), ("DRIVER", "Driver"), ("SCOPE", "Scope")])
            return o
        o.p(table([[d["ID"], d["Name"], d["Driver"], d["Scope"]] for d in datas], ["NETWORK ID", "NAME", "DRIVER", "SCOPE"]))
    elif sub == "create":
        opts, pos, err = Flags("network create", value="--driver --subnet --gateway --ip-range --label --opt --aux-address --config-from --scope --ipam-driver --ipam-opt --ipv6-x",
                               boolean="--internal --attachable --ipv6 --ingress --config-only --help", alias={"-d": "--driver", "-o": "--opt"}).parse(rest)
        if err:
            return o.err(err, 125)
        if len(pos) != 1:
            return o.err("\"docker network create\" requires exactly 1 argument.\nSee 'docker network create --help'.\n\nUsage:  docker network create [OPTIONS] NETWORK", 1)
        name = pos[0]
        driver, subnet = _opt(opts, "--driver", default="bridge"), _opt(opts, "--subnet", default="")
        if rtm.find_network(state, name) and rtm.find_network(state, name)["name"] == name:
            return o.err(f"Error response from daemon: network with name {name} already exists", 1)
        if driver not in ("bridge", "overlay", "macvlan", "ipvlan"):
            return o.err(f"Error response from daemon: plugin \"{driver}\" not found", 1)
        if driver == "overlay" and not rtm.rt(state).get("swarm"):
            return o.err("Error response from daemon: This node is not a swarm manager. Use \"docker swarm init\" or \"docker swarm join\" to connect this node to swarm and try again.", 1)
        if subnet:
            if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+/\d+", subnet) or int(subnet.split("/")[1]) > 30:
                return o.err(f"Error response from daemon: invalid CIDR address: {subnet}" if not re.fullmatch(r"\d+\.\d+\.\d+\.\d+/\d+", subnet)
                             else f"Error response from daemon: invalid pool request: subnet {subnet} is too small", 1)
            clash = _subnet_clash(state, subnet)
            if clash:
                return o.err(f"Error response from daemon: invalid pool request: Pool overlaps with other one on this address space", 1)
        elif _opt(opts, "--gateway") or _opt(opts, "--ip-range"):
            return o.err("Error response from daemon: invalid config for network: --gateway/--ip-range require --subnet", 1)
        gw = _opt(opts, "--gateway")
        if gw and subnet and gw.rsplit(".", 1)[0] != subnet.split("/")[0].rsplit(".", 1)[0]:
            return o.err(f"Error response from daemon: no matching subnet for gateway {gw}", 1)
        net = rtm.new_network(state, name, driver, subnet, _on(opts, "--internal"))
        if gw:
            net["gateway"] = gw
        net["attachable"] = _on(opts, "--attachable")
        if driver == "overlay":
            net["scope"] = "swarm"
        net["labels"] = dict(x.partition("=")[::2] for x in opts.get("--label", []))
        net["options"] = dict(x.partition("=")[::2] for x in opts.get("--opt", []))
        if _opt(opts, "--ip-range"):
            net["ip_range"] = _opt(opts, "--ip-range")
        state.setdefault("networks", []).append(net)
        rtm.evt(state, "network", "create", net["name"], {"driver": driver})
        o.p(net["id"])
    elif sub in ("connect", "disconnect"):
        opts, pos, err = Flags(f"network {sub}", value="--alias --ip --ip6 --link --driver-opt", boolean="--force --help", alias={"-f": "--force"}).parse(rest)
        if err:
            return o.err(err, 125)
        if len(pos) != 2:
            return o.err(f"\"docker network {sub}\" requires exactly 2 arguments.\nSee 'docker network {sub} --help'.\n\nUsage:  docker network {sub} [OPTIONS] NETWORK CONTAINER", 1)
        net, c = rtm.find_network(state, pos[0]), rtm.find_container(state, pos[1])
        if net is None:
            return o.err(f"Error response from daemon: network {pos[0]} not found")
        if c is None:
            return o.err(f"Error response from daemon: No such container: {pos[1]}")
        if sub == "connect":
            if net["name"] in rtm.nets_of(c):
                return o.err(f"Error response from daemon: endpoint with name {c['shortName']} already exists in network {net['name']}")
            if net["name"] == "host" or net["name"] == "none" or "host" in rtm.nets_of(c) or "none" in rtm.nets_of(c):
                return o.err(f"Error response from daemon: container cannot be connected to multiple networks with one of the networks in {'host' if 'host' in (net['name'], *rtm.nets_of(c)) else 'none'} mode", 1)
            aliases = opts.get("--alias", [])
            if aliases and not rtm.is_user_net(net["name"]):
                return o.err("Error response from daemon: network-scoped alias is supported only for containers in user defined networks", 1)
            ip = _opt(opts, "--ip")
            if ip and not rtm.is_user_net(net["name"]):
                return o.err("Error response from daemon: invalid config for network bridge: invalid endpoint settings:\nUser specified IP address is supported on user defined networks only", 1)
            if net.get("internal") is None:
                pass
            rtm.attach_network(state, c, net["name"], aliases if rtm.is_user_net(net["name"]) else [])
            if ip:
                if any(d.get("nets_ip", {}).get(net["name"]) == ip for d in state.get("containers", []) if d is not c):
                    rtm.detach_network(state, c, net["name"])
                    return o.err("Error response from daemon: Address already in use", 1)
                c["nets_ip"][net["name"]] = ip
            rtm.evt(state, "network", "connect", net["name"], {"container": c["id"]})
        else:
            if net["name"] not in rtm.nets_of(c):
                return o.err(f"Error response from daemon: container {full_id(c)} is not connected to network {net['name']}")
            rtm.detach_network(state, c, net["name"])
            rtm.evt(state, "network", "disconnect", net["name"], {"container": c["id"]})
        rtm._finish_view(state, c)
    elif sub == "inspect":
        return cmd_inspect(state, rest, force_type="network")
    elif sub in ("rm", "remove"):
        opts, pos, err = Flags("network rm", boolean="--force --help", alias={"-f": "--force"}).parse(rest)
        if not pos:
            return o.err("\"docker network rm\" requires at least 1 argument.\nSee 'docker network rm --help'.\n\nUsage:  docker network rm NETWORK [NETWORK...]", 1)
        for n in pos:
            net = rtm.find_network(state, n)
            if net is None:
                if not _on(opts, "--force"):
                    o.err(f"Error response from daemon: network {n} not found")
            elif net["name"] in rtm.DEFAULT_NETS:
                o.err(f"Error response from daemon: {net['name']} is a pre-defined network and cannot be removed")
            elif net["containers"]:
                o.err(f"Error response from daemon: error while removing network: network {net['name']} id {net['id']} has active endpoints")
            else:
                state["networks"] = [x for x in state["networks"] if x is not net]
                rtm.evt(state, "network", "destroy", net["name"])
                o.p(n)
    elif sub == "prune":
        opts, pos, err = Flags("network prune", value="--filter", boolean="--force --help", alias={"-f": "--force"}).parse(rest)
        if err:
            return o.err(err, 125)
        if not _on(opts, "--force") and not rtm.rt(state).get("_stdin"):
            o.p("WARNING! This will remove all custom networks not used by at least one container.\nAre you sure you want to continue? [y/N] ")
            return o.err("(lab terminal: no TTY to answer the prompt; re-run with -f)", 1)
        used = {n for c in state.get("containers", []) for n in rtm.nets_of(c)}
        gone = [n for n in state.get("networks", []) if n["name"] not in used and n["name"] not in rtm.DEFAULT_NETS
                and _label_filters_ok(n.get("labels") or {}, opts.get("--filter", []))]
        state["networks"] = [n for n in state["networks"] if n not in gone]
        o.p("Deleted Networks:")
        for n in gone:
            o.p(n["name"])
        if not gone:
            o.lines.pop()
    else:
        return o.err(f"docker: 'network {sub}' is not a docker command.\nSee 'docker network --help'", 1)
    return o


def cmd_volume(state: dict, args: list[str]) -> Out:
    o = Out()
    if not args or args[0] in ("--help", "-h"):
        return _out_help("volume")
    sub, rest = args[0], args[1:]
    if sub in ("ls", "list"):
        opts, pos, err = Flags("volume ls", value="--filter --format", boolean="--quiet --cluster --help", alias={"-f": "--filter", "-q": "--quiet"}).parse(rest)
        if err:
            return o.err(err, 125)
        rows = list(state.get("volumes", []))
        used = {m["source"] for c in state.get("containers", []) for m in c["cfg"].get("mounts", []) if m["type"] == "volume"}
        for f in opts.get("--filter", []):
            k, v, neg = _split_filter(f)
            if k == "dangling":
                rows = [x for x in rows if (x["name"] not in used) == (v in ("true", "1"))]
            elif k == "name":
                rows = [x for x in rows if v in x["name"]]
            elif k == "label":
                rows = [x for x in rows if _lbl_match(x.get("labels") or {}, v, neg)]
            elif k == "driver":
                rows = [x for x in rows if x.get("driver", "local") == v]
            else:
                return o.err(f"Error response from daemon: Invalid filter '{k}'", 1)
        if _on(opts, "--quiet") and not _opt(opts, "--format"):
            for x in rows:
                o.p(x["name"])
            return o
        datas = [{"Name": x["name"], "Driver": x.get("driver", "local"), "Mountpoint": x["mountPoint"], "Scope": "local", "Labels": ",".join(f"{k}={v}" for k, v in (x.get("labels") or {}).items()),
                  "Links": "N/A", "Size": "N/A"} for x in rows]
        if _opt(opts, "--format"):
            format_rows(o, _opt(opts, "--format"), datas, [("DRIVER", "Driver"), ("VOLUME NAME", "Name")])
            return o
        o.p(table([[d["Driver"], d["Name"]] for d in datas], ["DRIVER", "VOLUME NAME"]))
    elif sub == "create":
        opts, pos, err = Flags("volume create", value="--driver --label --name --opt", boolean="--help", alias={"-d": "--driver", "-o": "--opt"}).parse(rest)
        if err:
            return o.err(err, 125)
        if len(pos) > 1:
            return o.err("\"docker volume create\" requires at most 1 argument.\nSee 'docker volume create --help'.\n\nUsage:  docker volume create [OPTIONS] [VOLUME]", 1)
        name = pos[0] if pos else _opt(opts, "--name") or rtm._h("anon", rtm.new_id(state, "vol"))
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", name) and len(name) < 64 or (len(name) >= 64 and not re.fullmatch(r"[a-f0-9]{64}", name)):
            return o.err(f"Error response from daemon: create {name}: \"{name}\" includes invalid characters for a local volume name, only \"[a-zA-Z0-9][a-zA-Z0-9_.-]\" are allowed. If you intended to pass a host directory, use absolute path", 1)
        drv = _opt(opts, "--driver", default="local")
        if drv != "local":
            return o.err(f"Error response from daemon: error looking up volume plugin {drv}: plugin \"{drv}\" not found", 1)
        existing = rtm.find_volume(state, name)
        if existing is None:
            v = rtm.new_volume(state, name)
            v["labels"] = dict(x.partition("=")[::2] for x in opts.get("--label", []))
            vo = dict(x.partition("=")[::2] for x in opts.get("--opt", []))
            v["options"] = vo
            if vo.get("type") == "none" and vo.get("o") == "bind":
                dev = vo.get("device", "")
                if dev not in rtm.rt(state).get("hostdirs", {}) and not _project_path_exists(state, dev):
                    return o.err(f"Error response from daemon: error while mounting volume '/var/lib/docker/volumes/{name}/_data': failed to mount local volume: mount {dev}:/var/lib/docker/volumes/{name}/_data, flags: 0x1000: no such file or directory", 1)
                v["bind_source"] = dev
            state.setdefault("volumes", []).append(v)
            rtm.evt(state, "volume", "create", name, {"driver": "local"})
        elif opts.get("--opt") or opts.get("--label"):
            return o.err(f"Error response from daemon: create {name}: volume name \"{name}\" already exists with different driver or options", 1)
        o.p(name)
    elif sub == "inspect":
        return cmd_inspect(state, rest, force_type="volume")
    elif sub in ("rm", "remove"):
        opts, pos, err = Flags("volume rm", boolean="--force --help", alias={"-f": "--force"}).parse(rest)
        if not pos:
            return o.err("\"docker volume rm\" requires at least 1 argument.\nSee 'docker volume rm --help'.\n\nUsage:  docker volume rm [OPTIONS] VOLUME [VOLUME...]", 1)
        for n in pos:
            v = rtm.find_volume(state, n)
            if v is None:
                if not _on(opts, "--force"):
                    o.err(f"Error response from daemon: get {n}: no such volume")
                continue
            users = [c for c in state.get("containers", []) if any(m["type"] == "volume" and m["source"] == n for m in c["cfg"].get("mounts", []))]
            if users:
                o.err(f"Error response from daemon: remove {n}: volume is in use - [{full_id(users[0])}]")
                continue
            state["volumes"] = [x for x in state["volumes"] if x is not v]
            rtm.evt(state, "volume", "destroy", n)
            o.p(n)
    elif sub == "prune":
        opts, pos, err = Flags("volume prune", value="--filter", boolean="--all --force --help", alias={"-a": "--all", "-f": "--force"}).parse(rest)
        if err:
            return o.err(err, 125)
        if not _on(opts, "--force"):
            o.p("WARNING! This will remove anonymous local volumes not used by at least one container.\nAre you sure you want to continue? [y/N] ")
            return o.err("(lab terminal: no TTY to answer the prompt; re-run with -f)", 1)
        used = {m["source"] for c in state.get("containers", []) for m in c["cfg"].get("mounts", []) if m["type"] == "volume"}
        gone = []
        for v in state.get("volumes", []):
            if v["name"] in used:
                continue
            anon = bool(re.fullmatch(r"[a-f0-9]{64}", v["name"])) or v["name"].startswith("anon-")
            if not anon and not _on(opts, "--all"):
                continue
            if not _label_filters_ok(v.get("labels") or {}, opts.get("--filter", [])):
                continue
            gone.append(v)
        reclaimed = sum(v.get("sizeMb", 0) for v in gone)
        state["volumes"] = [v for v in state["volumes"] if v not in gone]
        o.p("Deleted Volumes:")
        for g in gone:
            o.p(g["name"])
            rtm.evt(state, "volume", "destroy", g["name"])
        o.p(f"\nTotal reclaimed space: {_size_h(reclaimed)}")
    else:
        return o.err(f"docker: 'volume {sub}' is not a docker command.\nSee 'docker volume --help'", 1)
    return o


def cmd_system(state: dict, args: list[str]) -> Out:
    from . import docker_daemon as dmn
    o = Out()
    if not args or args[0] in ("--help", "-h"):
        return _out_help("system")
    sub, rest = args[0], args[1:]
    if sub == "df":
        opts, pos, err = Flags("system df", value="--format", boolean="--verbose --help", alias={"-v": "--verbose"}).parse(rest)
        if err:
            return o.err(err, 125)
        n = _df_numbers(state)

        def row(k: str) -> list[str]:
            tot, act, size, recl = n[k]
            pct = f" ({round(recl / size * 100)}%)" if size else ""
            return [str(tot), str(act), _sz(size), _sz(recl) + (pct if size else "")]
        evidence(state, "system-df", "")
        if _on(opts, "--verbose"):
            o.p("Images space usage:\n")
            o.p(table([[i["repository"], i["tag"], i["id"].replace("sha256:", "")[:12], "2 days ago", f"{i['sizeMb']}MB", "0B", f"{i['sizeMb']}MB",
                        str(sum(1 for c in state.get("containers", []) if c["cfg"]["image_id"] == i["id"]))] for i in state.get("images", [])],
                      ["REPOSITORY", "TAG", "IMAGE ID", "CREATED", "SIZE", "SHARED SIZE", "UNIQUE SIZE", "CONTAINERS"]))
            o.p("\nContainers space usage:\n")
            o.p(table([[c["id"], c["image"], '"' + " ".join(rtm.argv_for(state, c))[:18] + '"', "0", "0B", "2 days ago", c["status"], c["shortName"]] for c in state.get("containers", [])],
                      ["CONTAINER ID", "IMAGE", "COMMAND", "LOCAL VOLUMES", "SIZE", "CREATED", "STATUS", "NAMES"]))
            o.p("\nLocal Volumes space usage:\n")
            o.p(table([[v["name"], str(sum(1 for c in state.get("containers", []) if any(m["type"] == "volume" and m["source"] == v["name"] for m in c["cfg"].get("mounts", [])))), _sz(v.get("sizeMb", 0))] for v in state.get("volumes", [])],
                      ["VOLUME NAME", "LINKS", "SIZE"]))
            o.p("\nBuild cache usage: " + _sz(n["cache"][2]) + "\n")
            return o
        if _opt(opts, "--format"):
            datas = [{"Type": t, "TotalCount": str(n[k][0]), "Active": str(n[k][1]), "Size": _sz(n[k][2]), "Reclaimable": _sz(n[k][3])}
                     for t, k in (("Images", "img"), ("Containers", "ctr"), ("Local Volumes", "vol"), ("Build Cache", "cache"))]
            format_rows(o, _opt(opts, "--format"), datas, [("TYPE", "Type"), ("TOTAL", "TotalCount"), ("ACTIVE", "Active"), ("SIZE", "Size"), ("RECLAIMABLE", "Reclaimable")])
            return o
        o.p(table([["Images"] + row("img"), ["Containers"] + row("ctr"), ["Local Volumes"] + row("vol"), ["Build Cache"] + row("cache")], ["TYPE", "TOTAL", "ACTIVE", "SIZE", "RECLAIMABLE"]))
    elif sub == "prune":
        opts, pos, err = Flags("system prune", value="--filter", boolean="--all --force --volumes --help", alias={"-a": "--all", "-f": "--force"}).parse(rest)
        if err:
            return o.err(err, 125)
        if not _on(opts, "--force"):
            o.p("WARNING! This will remove:\n  - all stopped containers\n  - all networks not used by at least one container\n  - all dangling images\n  - unused build cache\n\nAre you sure you want to continue? [y/N] ")
            return o.err("(lab terminal: no TTY to answer the prompt; re-run with -f)", 1)
        before = _df_numbers(state)
        stopped = [c for c in state.get("containers", []) if c["state"] in ("exited", "created")]
        for c in stopped:
            remove_container(state, c)
            rtm.evt(state, "container", "destroy", c)
        used_nets = {n for c in state.get("containers", []) for n in rtm.nets_of(c)}
        gone_nets = [n["name"] for n in state.get("networks", []) if n["name"] not in used_nets and n["name"] not in rtm.DEFAULT_NETS]
        state["networks"] = [n for n in state["networks"] if n["name"] not in gone_nets]
        o.p("Deleted Containers:")
        for c in stopped:
            o.p(full_id(c))
        o.p("\nDeleted Networks:")
        for n in gone_nets:
            o.p(n)
        used_imgs = {c["cfg"]["image_id"] for c in state.get("containers", [])}
        if _on(opts, "--all"):
            gone_imgs = [i for i in state.get("images", []) if i["id"] not in used_imgs]
        else:
            gone_imgs = [i for i in state.get("images", []) if i.get("dangling") and i["id"] not in used_imgs]
        state["images"] = [i for i in state.get("images", []) if i not in gone_imgs]
        o.p("\nDeleted Images:")
        for i in gone_imgs:
            o.p(("untagged: " + i["repoTag"] + "\n" if not i.get("dangling") else "") + "deleted: " + i["id"])
        if _on(opts, "--volumes"):
            used = {m["source"] for c in state.get("containers", []) for m in c["cfg"].get("mounts", []) if m["type"] == "volume"}
            gone = [v["name"] for v in state.get("volumes", []) if v["name"] not in used]
            state["volumes"] = [v for v in state["volumes"] if v["name"] in used]
            o.p("\nDeleted Volumes:")
            for g in gone:
                o.p(g)
        cache_gb = dmn.disk(state).get("build_cache_gb", 0.0)
        dmn.disk(state)["build_cache_gb"] = 0.0
        after = _df_numbers(state)
        reclaimed = (before["img"][2] - after["img"][2]) + (before["vol"][2] - after["vol"][2]) + cache_gb * 1024
        o.p(f"\nTotal reclaimed space: {_sz(reclaimed)}")
        evidence(state, "system-prune", "volumes" if _on(opts, "--volumes") else "")
    elif sub == "info":
        return cmd_info(state, rest)
    elif sub == "events":
        return cmd_events(state, rest)
    else:
        return o.err(f"docker: 'system {sub}' is not a docker command.\nSee 'docker system --help'", 1)
    return o


def cmd_stats(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, names, err = Flags("stats", value="--format", boolean="--all --no-stream --no-trunc --help", alias={"-a": "--all"}).parse(args)
    if "--help" in opts:
        return _out_help("stats")
    if err:
        return o.err(err, 125)
    if names:
        cs = []
        for n in names:
            c = rtm.find_container(state, n)
            if c is None:
                return o.err(f"Error response from daemon: No such container: {n}", 1)
            cs.append(c)
    else:
        cs = [c for c in state.get("containers", []) if c["state"] == "running" or (_on(opts, "--all"))]
    datas, rows = [], []
    for c in cs:
        if c["state"] != "running":
            if names or _on(opts, "--all"):
                datas.append({"Container": c["id"], "ID": c["id"], "Name": c["shortName"], "CPUPerc": "0.00%", "MemUsage": "0B / 0B", "MemPerc": "0.00%", "NetIO": "0B / 0B", "BlockIO": "0B / 0B", "PIDs": "0"})
            continue
        lim = f"{c['memLimitMb']:.0f}MiB" if c["memLimitMb"] else "7.77GiB"
        datas.append({"Container": c["id"], "ID": c["id"], "Name": c["shortName"], "CPUPerc": f"{c['cpuPercent']:.2f}%", "MemUsage": f"{c['memUsageMb']:.1f}MiB / {lim}",
                      "MemPerc": f"{c['memPercent']:.2f}%", "NetIO": "1.2kB / 0B", "BlockIO": "0B / 0B", "PIDs": "4"})
    evidence(state, "stats", ",".join(names))
    fmt = _opt(opts, "--format")
    if fmt:
        format_rows(o, fmt, datas, [("CONTAINER ID", "ID"), ("NAME", "Name"), ("CPU %", "CPUPerc"), ("MEM USAGE / LIMIT", "MemUsage"), ("MEM %", "MemPerc"), ("NET I/O", "NetIO"), ("BLOCK I/O", "BlockIO"), ("PIDS", "PIDs")])
        return o
    rows = [[d["ID"], d["Name"], d["CPUPerc"], d["MemUsage"], d["MemPerc"], d["NetIO"], d["BlockIO"], d["PIDs"]] for d in datas]
    o.p(table(rows, ["CONTAINER ID", "NAME", "CPU %", "MEM USAGE / LIMIT", "MEM %", "NET I/O", "BLOCK I/O", "PIDS"]))
    if not _on(opts, "--no-stream") and cs:
        pass
    return o


def cmd_port(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, pos, err = Flags("port", boolean="--help").parse(args)
    if "--help" in opts:
        return _out_help("port")
    if not pos:
        return o.err("\"docker port\" requires at least 1 argument.\nSee 'docker port --help'.\n\nUsage:  docker port CONTAINER [PRIVATE_PORT[/PROTO]]", 1)
    c = rtm.find_container(state, pos[0])
    if c is None:
        return o.err(f"Error response from daemon: No such container: {pos[0]}", 1)
    evidence(state, "port", c["shortName"])
    want = pos[1].split("/")[0] if len(pos) > 1 else None
    found = False
    for p in c["cfg"].get("ports", []):
        if want is None or str(p["container"]) == want:
            o.p((f"{p['container']}/{p.get('protocol', 'tcp')} -> " if want is None else "") + f"{p.get('ip', '0.0.0.0')}:{p['host']}")
            found = True
    if want is not None and not found:
        return o.err(f"Error: No public port '{pos[1] if '/' in pos[1] else want + '/tcp'}' published for {c['shortName']}", 1)
    return o


USAGE = {
    "run": "Usage:  docker run [OPTIONS] IMAGE [COMMAND] [ARG...]\n\nCreate and run a new container from an image\n\nCommon options:\n  -d, --detach                  Run container in background and print container ID\n  -e, --env list                Set environment variables\n      --env-file list           Read in a file of environment variables\n      --name string             Assign a name to the container\n  -p, --publish list            Publish a container's port(s) to the host\n  -v, --volume list             Bind mount a volume\n      --mount mount             Attach a filesystem mount to the container\n      --network network         Connect a container to a network\n      --restart string          Restart policy to apply when a container exits\n  -u, --user string             Username or UID (format: <name|uid>[:<group|gid>])\n  -m, --memory bytes            Memory limit\n      --cpus decimal            Number of CPUs\n      --read-only               Mount the container's root filesystem as read only\n      --cap-add list            Add Linux capabilities\n      --cap-drop list           Drop Linux capabilities\n      --security-opt list       Security Options\n      --log-driver string       Logging driver for the container\n      --log-opt list            Log driver options\n      --health-cmd string       Command to run to check health\n      --rm                      Automatically remove the container when it exits",
    "create": "Usage:  docker create [OPTIONS] IMAGE [COMMAND] [ARG...]\n\nCreate a new container (same options as docker run)",
    "ps": "Usage:  docker ps [OPTIONS]\n\nList containers\n\nOptions:\n  -a, --all             Show all containers (default shows just running)\n  -f, --filter filter   Filter output based on conditions provided\n      --format string   Format output using a custom template\n  -n, --last int        Show n last created containers (includes all states)\n  -l, --latest          Show the latest created container\n      --no-trunc        Don't truncate output\n  -q, --quiet           Only display container IDs\n  -s, --size            Display total file sizes",
    "logs": "Usage:  docker logs [OPTIONS] CONTAINER\n\nFetch the logs of a container\n\nOptions:\n      --details        Show extra details provided to logs\n  -f, --follow         Follow log output\n      --since string   Show logs since timestamp (e.g. 2013-01-02T13:23:37Z) or relative (e.g. 42m for 42 minutes)\n  -n, --tail string    Number of lines to show from the end of the logs (default \"all\")\n  -t, --timestamps     Show timestamps\n      --until string   Show logs before a timestamp or relative",
    "inspect": "Usage:  docker inspect [OPTIONS] NAME|ID [NAME|ID...]\n\nReturn low-level information on Docker objects\n\nOptions:\n  -f, --format string   Format output using a custom template\n  -s, --size            Display total file sizes if the type is container\n      --type string     Return JSON for specified type",
    "exec": "Usage:  docker exec [OPTIONS] CONTAINER COMMAND [ARG...]\n\nExecute a command in a running container\n\nOptions:\n  -d, --detach            Detached mode: run command in the background\n  -e, --env list          Set environment variables\n  -i, --interactive       Keep STDIN open even if not attached\n  -t, --tty               Allocate a pseudo-TTY\n  -u, --user string       Username or UID (format: <name|uid>[:<group|gid>])\n  -w, --workdir string    Working directory inside the container",
    "build": "Usage:  docker build [OPTIONS] PATH | URL | -\n\nBuild an image from a Dockerfile\n\nOptions:\n      --build-arg list     Set build-time variables\n  -f, --file string        Name of the Dockerfile (default \"PATH/Dockerfile\")\n      --no-cache           Do not use cache when building the image\n      --platform string    Set platform if server is multi-platform capable\n      --pull               Always attempt to pull a newer version of the image\n  -q, --quiet              Suppress the build output and print image ID on success\n  -t, --tag list           Name and optionally a tag in the format name:tag\n      --target string      Set the target build stage to build",
    "compose": "Usage:  docker compose [OPTIONS] COMMAND\n\nDefine and run multi-container applications with Docker\n\nCommands:\n  build, config, cp, create, down, events, exec, images, kill, logs, ls, pause, port, ps, pull, push, restart, rm, run, scale, start, stop, top, unpause, up, version, wait\n\nOptions:\n  -f, --file stringArray        Compose configuration files\n      --env-file stringArray    Specify an alternate environment file\n  -p, --project-name string     Project name\n      --profile stringArray     Specify a profile to enable",
    "network": "Usage:  docker network COMMAND\n\nManage networks\n\nCommands:\n  connect, create, disconnect, inspect, ls, prune, rm",
    "volume": "Usage:  docker volume COMMAND\n\nManage volumes\n\nCommands:\n  create, inspect, ls, prune, rm",
    "system": "Usage:  docker system COMMAND\n\nManage Docker\n\nCommands:\n  df, events, info, prune",
    "image": "Usage:  docker image COMMAND\n\nManage images\n\nCommands:\n  build, history, import, inspect, load, ls, prune, pull, push, rm, save, tag",
    "container": "Usage:  docker container COMMAND\n\nManage containers\n\nCommands:\n  attach, commit, cp, create, diff, exec, export, inspect, kill, logs, ls, pause, port, prune, rename, restart, rm, run, start, stats, stop, top, unpause, update, wait",
}
for _v in ("start", "stop", "restart", "kill", "rm", "pause", "unpause", "rename", "wait", "update", "stats", "top", "port", "cp", "diff",
           "commit", "attach", "events", "images", "rmi", "tag", "history", "push", "pull", "login", "logout", "version", "info",
           "export", "save", "load", "builder", "buildx"):
    USAGE.setdefault(_v, f"Usage:  docker {_v} [OPTIONS] ...\n\nRun 'docker {_v} --help' on a real host for the full option list; this lab terminal accepts the common options.")


def _out_help(cmd: str) -> Out:
    return Out().err(USAGE.get(cmd, f"Usage:  docker {cmd} [OPTIONS]"), 0)


def format_rows(o: Out, fmt: str, rows: list[dict], headers: list[tuple[str, str]], quiet_key: str | None = None) -> None:
    """Render rows through a --format template (`table ...` adds a header, `json` prints one object per line)."""
    from . import docker_tmpl
    if fmt.strip() == "json":
        for r in rows:
            o.p(json.dumps(r, separators=(",", ":")))
        return
    table_mode = fmt.startswith("table")
    body = fmt[5:].strip() if table_mode else fmt
    if table_mode and not body:
        body = "".join("{{." + k + "}}\t" for _, k in headers).rstrip("\t")
    cells_out: list[list[str]] = []
    try:
        for r in rows:
            txt = docker_tmpl.render(body, r)
            cells_out.append(txt.split("\t") if table_mode else [txt])
    except docker_tmpl.TemplateError as exc:
        o.err(f"template parsing error: template: :1: {exc}", 1)
        return
    if table_mode:
        names = re.findall(r"\{\{\s*\.(\w+)", body)
        head = [n.upper() if n not in ("ID",) else "CONTAINER ID" if quiet_key == "ctr" else "ID" for n in names] or [h for h, _ in headers]
        lines = [head] + cells_out
        w = [max(len(r[i]) if i < len(r) else 0 for r in lines) for i in range(len(head))]
        for r in lines:
            o.p("   ".join((r[i] if i < len(r) else "").ljust(w[i]) for i in range(len(head))).rstrip())
    else:
        for c in cells_out:
            o.p(c[0])


def _duration_s(text: str) -> float | None:
    m = re.fullmatch(r"((?:\d+(?:\.\d+)?(?:ms|s|m|h|d))+)", text or "")
    if not m:
        return None
    total = 0.0
    for num, unit_ in re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h|d)", text):
        total += float(num) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400}[unit_]
    return total


def _ps_rows(state: dict, opts: dict, o: Out) -> list[dict] | None:
    all_ = _on(opts, "--all")
    flt: list[tuple[str, str]] = []
    for f in opts.get("--filter", []):
        k, _, v = f.partition("=")
        if k not in ("id", "name", "label", "exited", "status", "ancestor", "before", "since", "volume", "network", "publish", "expose", "health", "is-task"):
            o.err(f"Error response from daemon: Invalid filter '{k}'", 1)
            return None
        if k == "status" and v not in ("created", "restarting", "running", "removing", "paused", "exited", "dead"):
            o.err(f"Error response from daemon: invalid filter 'status={v}'", 1)
            return None
        flt.append((k, v))
    if any(k in ("status", "exited") for k, _ in flt):
        all_ = True
    cs = list(state.get("containers", []))
    order = {id(c): i for i, c in enumerate(cs)}
    sel = []
    for c in cs:
        if not all_ and c["state"] not in ("running", "restarting"):
            continue
        ok = True
        for k, v in flt:
            st = rtm.state_name(c)
            if k == "name":
                ok &= bool(re.search(v, c["shortName"]))
            elif k == "id":
                ok &= c["id"].startswith(v) or full_id(c).startswith(v)
            elif k == "label":
                lk, _, lv = v.partition("=")
                ok &= lk in c["cfg"].get("labels", {}) and (not lv or c["cfg"]["labels"][lk] == lv)
            elif k == "status":
                ok &= st == v
            elif k == "exited":
                ok &= c["state"] == "exited" and str(c["exitCode"]) == v
            elif k == "health":
                ok &= (c["rtst"].get("health", {}).get("status") if rtm.health_cfg(state, c) else "none") == v if c["state"] == "running" else v == "none" and not rtm.health_cfg(state, c)
            elif k == "ancestor":
                ok &= c["image"] == v or c["image"].startswith(v + ":") or c["imageId"].replace("sha256:", "").startswith(v)
            elif k == "volume":
                ok &= any(m.get("source") == v or m["target"] == v for m in c["cfg"].get("mounts", []))
            elif k == "network":
                ok &= v in rtm.nets_of(c) or any((rtm.find_network(state, n) or {}).get("id", "").startswith(v) for n in rtm.nets_of(c))
            elif k == "publish":
                ok &= any(str(p["container"]) == v.split("/")[0] for p in c["cfg"].get("ports", []))
            elif k == "expose":
                ok &= v.split("/")[0] in {str(e) for e in (rtm.find_image_by_id(state, c["cfg"]["image_id"]) or {"cfg": {}})["cfg"].get("exposed", [])} | {str(p["container"]) for p in c["cfg"].get("ports", [])}
            elif k in ("before", "since"):
                ref = rtm.find_container(state, v)
                if ref is None:
                    o.err(f"Error response from daemon: No such container: {v}", 1)
                    return None
                ok &= (order[id(c)] < order[id(ref)]) if k == "before" else (order[id(c)] > order[id(ref)])
        if ok:
            sel.append(c)
    last = _opt(opts, "--last")
    if _on(opts, "--latest"):
        last = "1"
    if last is not None and last != "-1":
        if not last.lstrip("-").isdigit():
            o.err(f"invalid argument \"{last}\" for \"-n, --last\" flag: strconv.ParseInt: parsing \"{last}\": invalid syntax", 125)
            return None
        sel = sorted(cs, key=lambda c: -order[id(c)])[:int(last)] if not flt else list(reversed(sel))[:int(last)]
    return sel


def _cmd_str(state: dict, c: dict, trunc: bool) -> str:
    full = " ".join(rtm.argv_for(state, c))
    if not trunc or len(full) <= 20:
        return f'"{full}"'
    return '"' + full[:19] + '…"'


def _parse_time(text: str, now_clock: int) -> float | None:
    """A relative duration (`10m`) or an RFC3339 / unix timestamp -> logical-clock seconds."""
    d = _duration_s(text)
    if d is not None:
        return now_clock - d
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return float(text) - rtm.BASE_EPOCH
    m = re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)(?:T(\d\d):(\d\d):(\d\d)(?:\.\d+)?Z?)?", text)
    if m:
        import calendar
        parts = [int(x) if x else 0 for x in m.groups()]
        return calendar.timegm((parts[0], parts[1], parts[2], parts[3], parts[4], parts[5])) - rtm.BASE_EPOCH
    return None


def inspect_network(state: dict, net: dict) -> dict:
    cs = [d for d in state.get("containers", []) if net["name"] in rtm.nets_of(d)]
    return {"Name": net["name"], "Id": net["id"], "Created": net["created"], "Scope": "local", "Driver": net["driver"], "EnableIPv6": False,
            "IPAM": {"Driver": "default", "Options": None, "Config": [{"Subnet": net["subnet"], "Gateway": net["gateway"]}] if net.get("subnet") else []},
            "Internal": net["internal"], "Attachable": bool(net.get("attachable")), "Ingress": False, "ConfigFrom": {"Network": ""}, "ConfigOnly": False,
            "Containers": {full_id(d): {"Name": d["shortName"], "EndpointID": rtm._h("ep", d["id"], net["name"]), "MacAddress": "02:42:ac:11:00:02",
                                        "IPv4Address": d.get("nets_ip", {}).get(net["name"], "") + "/" + (net.get("subnet", "/16").split("/")[1] or "16"), "IPv6Address": ""} for d in cs},
            "Options": net.get("options") or {}, "Labels": net.get("labels") or {}}


def _exec_target(state: dict, c: dict, user, env, workdir):
    probe_c = c
    if user is not None or env:
        probe_c = copy.copy(c)
        probe_c["cfg"] = dict(c["cfg"], user=user if user is not None else c["cfg"].get("user"), env=c["cfg"].get("env", []) + env)
    return probe_c


UPDATE_FLAGS = Flags("update", value="--blkio-weight --cpu-period --cpu-quota --cpu-rt-period --cpu-rt-runtime --cpu-shares --cpus --cpuset-cpus --cpuset-mems --memory --memory-reservation --memory-swap --pids-limit --restart",
                     boolean="--help", alias={"-c": "--cpu-shares", "-m": "--memory"})


def cmd_pause(state: dict, args: list[str], unpause: bool = False) -> Out:
    o = Out()
    verb = "unpause" if unpause else "pause"
    opts, names, err = Flags(verb, boolean="--help").parse(args)
    if "--help" in opts:
        return _out_help(verb)
    if err:
        return o.err(err, 125)
    if not names:
        return o.err(f"\"docker {verb}\" requires at least 1 argument.\nSee 'docker {verb} --help'.\n\nUsage:  docker {verb} CONTAINER [CONTAINER...]", 1)
    for c in _targets(state, names, o):
        paused = bool(c["rtst"].get("paused"))
        if c["state"] != "running":
            o.err(f"Error response from daemon: Container {full_id(c)} is not {'paused' if unpause else 'running'}" if unpause else f"Error response from daemon: Container {full_id(c)} is not running", 1)
        elif unpause and not paused:
            o.err(f"Error response from daemon: Container {full_id(c)} is not paused", 1)
        elif not unpause and paused:
            o.err(f"Error response from daemon: Container {full_id(c)} is already paused", 1)
        else:
            c["rtst"]["paused"] = not unpause
            rtm._finish_view(state, c)
            rtm.evt(state, "container", verb, c)
            o.p(c["shortName"])
    return o


def cmd_rename(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, pos, err = Flags("rename", boolean="--help").parse(args)
    if "--help" in opts:
        return _out_help("rename")
    if err:
        return o.err(err, 125)
    if len(pos) != 2:
        return o.err("\"docker rename\" requires exactly 2 arguments.\nSee 'docker rename --help'.\n\nUsage:  docker rename CONTAINER NEW_NAME", 1)
    c = rtm.find_container(state, pos[0])
    if c is None:
        return o.err(f"Error response from daemon: No such container: {pos[0]}", 1)
    new = pos[1]
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]+", new):
        return o.err(f"Error response from daemon: Invalid container name ({new}), only [a-zA-Z0-9][a-zA-Z0-9_.-] are allowed", 1)
    other = rtm.find_container(state, new)
    if other is not None and other["shortName"] == new:
        return o.err(f"Error response from daemon: Error when allocating new name: Conflict. The container name \"/{new}\" is already in use by container \"{full_id(other)}\". You have to remove (or rename) that container to be able to reuse that name.", 1)
    old = c["shortName"]
    for net in state.get("networks", []):
        net["containers"] = [new if x == old else x for x in net.get("containers", [])]
    c["shortName"], c["name"] = new, "/" + new
    rtm._finish_view(state, c)
    rtm.evt(state, "container", "rename", c, {"oldName": "/" + old})
    return o


def cmd_wait(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, names, err = Flags("wait", boolean="--help").parse(args)
    if "--help" in opts:
        return _out_help("wait")
    if not names:
        return o.err("\"docker wait\" requires at least 1 argument.\nSee 'docker wait --help'.\n\nUsage:  docker wait CONTAINER [CONTAINER...]", 1)
    for c in _targets(state, names, o):
        if c["state"] in ("running", "restarting"):
            o.err(f"(lab terminal: {c['shortName']} is still running; docker wait would block until it exits. Stop it or press Ctrl-C.)", 130)
        else:
            o.p(str(c["exitCode"]))
    return o


def cmd_top(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, pos, err = Flags("top", boolean="--help").parse(args)
    if "--help" in opts:
        return _out_help("top")
    if not pos:
        return o.err("\"docker top\" requires at least 1 argument.\nSee 'docker top --help'.\n\nUsage:  docker top CONTAINER [ps OPTIONS]", 1)
    c = rtm.find_container(state, pos[0])
    if c is None:
        return o.err(f"Error response from daemon: No such container: {pos[0]}", 1)
    if c["state"] != "running":
        return o.err(f"Error response from daemon: Container {full_id(c)} is not running", 1)
    uid, _, _ = rtm.resolve_user(state, c)
    user = "root" if uid == 0 else next((n for n, u in ((rtm.find_image_by_id(state, c["cfg"]["image_id"]) or {}).get("users") or {}).items() if u == uid), str(uid))
    pid = 4200 + int(c["id"][:3], 16) % 500
    argv = " ".join(rtm.argv_for(state, c))
    rows = [[user, str(pid), str(pid - 20), "0", "12:00", "?", "00:00:00", argv]]
    if "nginx" in argv:
        rows = [["root", str(pid), str(pid - 20), "0", "12:00", "?", "00:00:00", "nginx: master process nginx -g daemon off;"],
                ["101", str(pid + 30), str(pid), "0", "12:00", "?", "00:00:00", "nginx: worker process"]]
    o.p(table(rows, ["UID", "PID", "PPID", "C", "STIME", "TTY", "TIME", "CMD"]))
    evidence(state, "top", c["shortName"])
    return o


# Directories every Linux image has, though the modelled filesystem only lists files.
_BASE_DIRS = ("/", "/etc", "/home", "/opt", "/root", "/srv", "/tmp", "/usr", "/var")


def _cp_tree(state: dict, c: dict, path: str) -> dict:
    """{relative path: node} of everything below `path` in the container: image, writable layer and mounts."""
    base = rtm._norm(path, c["cfg"].get("workdir") or "/").rstrip("/")
    node, table_, rel_, mnt = rtm.fs_get(state, c, base or "/", "/")
    if mnt:
        prefix = rel_.rstrip("/") + "/"
        entries = {k[len(prefix):]: v for k, v in table_.items() if k.startswith(prefix) and k != prefix}
    else:
        img = rtm.find_image_by_id(state, c["cfg"]["image_id"]) or {"fs": {}}
        merged = {**img["fs"], **(c.get("cow") or {})}
        entries = {k[len(base) + 1:]: v for k, v in merged.items() if k.startswith(base + "/")}
    return {k: v for k, v in entries.items() if k and v is not None}


def _cp_host_file(state: dict, full: str) -> bool:
    from . import docker_shell
    return docker_shell.fkey(state, full) in rtm.context_files(state)


def _cp_host_dir(state: dict, full: str) -> bool:
    from . import docker_shell
    key = docker_shell.fkey(state, full)
    return key == "" or full in (rtm.rt(state).get("hostdirs") or {}) or any(
        k.startswith(key.rstrip("/") + "/") for k in rtm.context_files(state))


def _cp_host_mkdir(state: dict, full: str) -> None:
    rtm.rt(state).setdefault("hostdirs", {}).setdefault(full, {"/": {"dir": True, "mode": "0755", "uid": 1000, "gid": 1000}})


def _cp_dir_in(state: dict, c: dict, cname: str, src: str, cpath: str, archive: bool, o: Out) -> Out:
    """`docker cp DIR CONTAINER:PATH`."""
    from . import docker_shell
    workdir = c["cfg"].get("workdir") or "/"
    source = docker_shell.abspath(state, src)
    dest = rtm._norm(cpath, workdir)
    dest_node, _, _, mnt = rtm.fs_get(state, c, dest, "/")
    exists = dest in _BASE_DIRS or dest_node is not None or bool(_cp_tree(state, c, dest))
    if dest_node is not None and not dest_node.get("dir"):
        return o.err("Error response from daemon: cannot copy a directory to a file", 1)
    if not exists:
        parent = posixpath.dirname(dest)
        if parent not in _BASE_DIRS and rtm.fs_get(state, c, parent, "/")[0] is None and not _cp_tree(state, c, parent):
            return o.err(f"Error response from daemon: Could not find the file {parent} in container {cname}", 1)
    elif not src.endswith("/."):
        dest = posixpath.join(dest, posixpath.basename(source))
    key = docker_shell.fkey(state, source)
    prefix = key.rstrip("/") + "/" if key else ""
    files = {k[len(prefix):]: v for k, v in rtm.context_files(state).items()
             if (k.startswith(prefix) if prefix else not k.startswith("/"))}
    mnt = rtm.fs_get(state, c, dest, "/")[3]
    if mnt and mnt.get("ro"):
        return o.err("Error response from daemon: mounted volume is marked read-only", 1)
    if c["cfg"].get("read_only") and mnt is None:
        return o.err("Error response from daemon: container rootfs is marked read-only", 1)
    uid = 1000 if archive else 0

    def put(path: str, node: dict) -> None:
        _, table_, rel_, _ = rtm.fs_get(state, c, path, "/")
        table_[rel_] = node

    dirs = {""}
    for rel in files:
        while "/" in rel:
            rel = posixpath.dirname(rel)
            dirs.add(rel)
    for rel in sorted(dirs):
        put(posixpath.join(dest, rel).rstrip("/") or "/", {"dir": True, "mode": "0755", "uid": uid, "gid": uid})
    for rel, entry in files.items():
        put(posixpath.join(dest, rel), {"dir": False, "mode": entry.get("mode", "0644"), "uid": uid, "gid": uid,
                                        "content": entry.get("content", ""), "size": len(entry.get("content", ""))})
    evidence(state, "cp", f"{cname}:{dest}")
    return o


def cmd_cp(state: dict, args: list[str]) -> Out:
    from . import docker_shell
    o = Out()
    opts, pos, err = Flags("cp", boolean="--archive --follow-link --quiet --help", alias={"-a": "--archive", "-L": "--follow-link", "-q": "--quiet"}).parse(args)
    if "--help" in opts:
        return _out_help("cp")
    if err:
        return o.err(err, 125)
    if len(pos) != 2:
        return o.err("\"docker cp\" requires exactly 2 arguments.\nSee 'docker cp --help'.\n\nUsage:  docker cp [OPTIONS] CONTAINER:SRC_PATH DEST_PATH|-\n\tdocker cp [OPTIONS] SRC_PATH|- CONTAINER:DEST_PATH", 1)
    src, dst = pos
    s_c = ":" in src and not src.startswith(("/", "./", "../", "."))
    d_c = ":" in dst and not dst.startswith(("/", "./", "../", "."))
    if s_c == d_c:
        return o.err("Error response from daemon: must specify at least one container source" if not s_c else "Error: copying between containers is not supported", 1)
    root = rtm.rt(state).get("_root", False)
    if s_c:
        cname, _, cpath = src.partition(":")
        c = rtm.find_container(state, cname)
        if c is None:
            return o.err(f"Error response from daemon: No such container:path: {cname}:{cpath}", 1)
        node, table_, rel_, mnt = rtm.fs_get(state, c, cpath, c["cfg"].get("workdir") or "/")
        vf = rtm.virtual_file(state, c, cpath)
        if node is None and vf is None and not _cp_tree(state, c, cpath):
            return o.err(f"Error response from daemon: Could not find the file {cpath} in container {cname}", 1)
        below = _cp_tree(state, c, cpath)
        if (node is not None and node.get("dir")) or (node is None and vf is None and below):
            if dst == "-":
                return o.err("(lab terminal: docker cp cannot stream a directory as a tar archive)", 1)
            a = docker_shell.abspath(state, dst)
            if docker_shell._root_only(a) and not root:
                return o.err(f"open {dst}: permission denied", 1)
            if _cp_host_file(state, a):
                return o.err("Error response from daemon: cannot copy a directory to a file", 1)
            # `SRC/.` copies the contents; otherwise an existing destination directory receives SRC itself.
            if not cpath.endswith("/.") and _cp_host_dir(state, a):
                a = posixpath.join(a, posixpath.basename(rtm._norm(cpath, c["cfg"].get("workdir") or "/")))
            _cp_host_mkdir(state, a)
            for rel, entry in sorted(below.items()):
                full = posixpath.join(a, rel)
                if entry.get("dir"):
                    _cp_host_mkdir(state, full)
                else:
                    rtm.rt(state).setdefault("files", {})[docker_shell.fkey(state, full)] = {
                        "content": entry.get("content", ""), "mode": entry.get("mode", "0644")}
            evidence(state, "cp", f"{cname}:{cpath}")
            return o
        content = vf if vf is not None else node.get("content", "")
        key = docker_shell.fkey(state, dst)
        if dst == "-":
            o.p(content.rstrip("\n"))
            return o
        if key == "" or docker_shell._is_projdir(state, dst) or dst.endswith("/"):
            key = posixpath.join(key, posixpath.basename(cpath))
        a = docker_shell.abspath(state, dst)
        if docker_shell._root_only(a) and not root:
            return o.err(f"open {dst}: permission denied", 1)
        rtm.context_files(state)[key] = {"content": content if content.endswith("\n") or not content else content + "\n", "mode": (node or {}).get("mode", "0644")}
        evidence(state, "cp", f"{cname}:{cpath}")
        return o
    cname, _, cpath = dst.partition(":")
    c = rtm.find_container(state, cname)
    if c is None:
        return o.err(f"Error response from daemon: No such container:path: {cname}:{cpath}", 1)
    node = rtm.context_files(state).get(docker_shell.fkey(state, src))
    if node is None and _cp_host_dir(state, docker_shell.abspath(state, src)):
        return _cp_dir_in(state, c, cname, src, cpath or "/", _on(opts, "--archive"), o)
    if node is None:
        return o.err(f"lstat {docker_shell.abspath(state, src)}: no such file or directory", 1)
    cpath = cpath or "/"
    dest_node, table_, rel_, mnt = rtm.fs_get(state, c, cpath, c["cfg"].get("workdir") or "/")
    target = cpath
    if (dest_node is not None and dest_node.get("dir")) or cpath.endswith("/"):
        target = posixpath.join(cpath, posixpath.basename(src))
        dest_node, table_, rel_, mnt = rtm.fs_get(state, c, target, "/")
    else:
        parent, _, _, _ = rtm.fs_get(state, c, posixpath.dirname(rtm._norm(cpath, "/")) or "/", "/")
        if parent is None:
            return o.err(f"Error response from daemon: Could not find the file {posixpath.dirname(cpath)} in container {cname}", 1)
    if mnt and mnt.get("ro"):
        return o.err("Error response from daemon: mounted volume is marked read-only", 1)
    if c["cfg"].get("read_only") and mnt is None:
        return o.err("Error response from daemon: container rootfs is marked read-only", 1)
    uid = 1000 if _on(opts, "--archive") else 0
    table_[rel_] = {"dir": False, "mode": node.get("mode", "0644"), "uid": uid, "gid": uid, "content": node["content"], "size": len(node["content"])}
    evidence(state, "cp", f"{cname}:{target}")
    return o


def cmd_diff(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, pos, err = Flags("diff", boolean="--help").parse(args)
    if "--help" in opts:
        return _out_help("diff")
    if len(pos) != 1:
        return o.err("\"docker diff\" requires exactly 1 argument.\nSee 'docker diff --help'.\n\nUsage:  docker diff CONTAINER", 1)
    c = rtm.find_container(state, pos[0])
    if c is None:
        return o.err(f"Error response from daemon: No such container: {pos[0]}", 1)
    img = rtm.find_image_by_id(state, c["cfg"]["image_id"]) or {"fs": {}}
    changes: dict[str, str] = {}
    for p, node in (c.get("cow") or {}).items():
        changes[p] = "C" if p in img["fs"] else "A"
        parent = posixpath.dirname(p)
        while parent and parent != "/":
            changes.setdefault(parent, "C")
            parent = posixpath.dirname(parent)
    for p in sorted(changes):
        o.p(f"{changes[p]} {p}")
    return o


def cmd_commit(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, pos, err = Flags("commit", value="--author --change --message", boolean="--pause --help", alias={"-a": "--author", "-c": "--change", "-m": "--message", "-p": "--pause"}).parse(args)
    if "--help" in opts:
        return _out_help("commit")
    if err:
        return o.err(err, 125)
    if not pos or len(pos) > 2:
        return o.err("\"docker commit\" requires at least 1 and at most 2 arguments.\nSee 'docker commit --help'.\n\nUsage:  docker commit [OPTIONS] CONTAINER [REPOSITORY[:TAG]]", 1)
    c = rtm.find_container(state, pos[0])
    if c is None:
        return o.err(f"Error response from daemon: No such container: {pos[0]}", 1)
    base = rtm.find_image_by_id(state, c["cfg"]["image_id"])
    if base is None:
        return o.err("Error response from daemon: image of the container no longer exists", 1)
    row = copy.deepcopy(base)
    row["fs"].update(copy.deepcopy(c.get("cow") or {}))
    row["cfg"]["env"] = rtm.env_list(state, c)
    if c["cfg"].get("cmd") is not None:
        row["cfg"]["cmd"] = c["cfg"]["cmd"]
    row["layers"] = list(row.get("layers", [])) + [{"instr": f"COMMIT {_opt(opts, '--message', default='')}".strip(), "cached": False, "key": rtm._h("commit", c["id"], rtm.rt(state).get("clock", 0)), "seconds": 0}]
    row["sizeMb"] = base["sizeMb"] + max(1, len(c.get("cow") or {}) // 4)
    row["id"] = "sha256:" + rtm._h("commit", c["id"], len(row["fs"]), rtm.rt(state).get("clock", 0))
    repo, tag = rtm.split_ref(pos[1]) if len(pos) == 2 else ("<none>", "<none>")
    row.update(repository=repo, tag=tag, repoTag=f"{repo}:{tag}", dangling=len(pos) == 1, created=rtm.iso(rtm.rt(state).get("clock", 0)))
    state["images"] = [i for i in state["images"] if not (i["repository"] == repo and i["tag"] == tag and not row["dangling"])]
    state["images"].insert(0, row)
    rtm.evt(state, "container", "commit", c)
    o.p(row["id"])
    return o


def cmd_attach(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, pos, err = Flags("attach", value="--detach-keys", boolean="--no-stdin --sig-proxy --help").parse(args)
    if "--help" in opts:
        return _out_help("attach")
    if len(pos) != 1:
        return o.err("\"docker attach\" requires exactly 1 argument.\nSee 'docker attach --help'.\n\nUsage:  docker attach [OPTIONS] CONTAINER", 1)
    c = rtm.find_container(state, pos[0])
    if c is None:
        return o.err(f"Error response from daemon: No such container: {pos[0]}", 1)
    if c["state"] != "running":
        return o.err("You cannot attach to a stopped container, start it first", 1)
    for ln in c["rtst"].get("logs", [])[-10:]:
        o.p(ln)
    o.err("(lab terminal: attach is not interactive here; the container keeps running. Use docker logs -f to read its output.)", 0)
    return o


def cmd_events(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, pos, err = Flags("events", value="--filter --format --since --until", boolean="--help", alias={"-f": "--filter"}).parse(args)
    if "--help" in opts:
        return _out_help("events")
    if err:
        return o.err(err, 125)
    clock = rtm.rt(state).get("clock", 0)
    since = _parse_time(_opt(opts, "--since"), clock) if _opt(opts, "--since") else None
    until = _parse_time(_opt(opts, "--until"), clock) if _opt(opts, "--until") else None
    for k, v in (("since", since), ("until", until)):
        if _opt(opts, f"--{k}") and v is None:
            return o.err(f"Error response from daemon: failed to parse {k}: \"{_opt(opts, '--' + k)}\"", 1)
    flt: dict[str, list[str]] = {}
    for f in opts.get("--filter", []):
        k, _, v = f.partition("=")
        flt.setdefault(k, []).append(v)
    evs = rtm.rt(state).get("events_log", [])
    shown = 0
    for e in evs:
        if since is not None and e["t"] < since:
            continue
        if since is None and until is None:
            continue
        if until is not None and e["t"] > until:
            continue
        if "type" in flt and e["type"] not in flt["type"]:
            continue
        if "event" in flt and e["action"] not in flt["event"]:
            continue
        if "container" in flt and e["name"] not in flt["container"] and e["id"][:12] not in flt["container"]:
            continue
        if "image" in flt and e.get("image") not in flt["image"]:
            continue
        attrs = ", ".join(f"{k}={v}" for k, v in sorted({"image": e.get("image", ""), "name": e["name"], **(e.get("attrs") or {})}.items()) if v != "" and (e["type"] == "container" or k != "image"))
        fmt = _opt(opts, "--format")
        if fmt:
            from . import docker_tmpl
            data = {"Type": e["type"], "Action": e["action"], "Status": e["action"], "ID": e["id"], "From": e.get("image", ""), "Time": str(rtm.BASE_EPOCH + int(e["t"])),
                    "Actor": {"ID": e["id"], "Attributes": {"name": e["name"], "image": e.get("image", "")}}}
            try:
                o.p(docker_tmpl.render(fmt, data))
            except docker_tmpl.TemplateError as exc:
                return o.err(f"template parsing error: {exc}", 1)
        else:
            o.p(f"{rtm.iso(int(e['t'])).replace('Z', '.000000000Z')} {e['type']} {e['action']} {e['id']} ({attrs})")
        shown += 1
    if since is None and until is None:
        o.err("(lab terminal: docker events streams until Ctrl-C and shows nothing new yet. Read recent events with: docker events --since 10m --until 0s)", 0)
    evidence(state, "events", "")
    return o


def cmd_export_save(state: dict, args: list[str], verb: str) -> Out:
    from . import docker_shell
    o = Out()
    opts, pos, err = Flags(verb, value="--output", boolean="--help", alias={"-o": "--output"}).parse(args)
    if "--help" in opts:
        return _out_help(verb)
    if err:
        return o.err(err, 125)
    if not pos:
        return o.err(f"\"docker {verb}\" requires at least 1 argument.\nSee 'docker {verb} --help'.", 1)
    imgs = []
    for p in pos:
        if verb == "save":
            im = rtm.find_image(state, p)
            if im is None:
                return o.err(f"Error response from daemon: reference does not exist", 1)
            imgs.append(copy.deepcopy(im))
        else:
            c = rtm.find_container(state, p)
            if c is None:
                return o.err(f"Error response from daemon: No such container: {p}", 1)
            imgs.append({"container": c["shortName"], "fs": copy.deepcopy(c.get("cow") or {})})
    blob = "FIXITLAB-ARCHIVE " + verb + "\n" + json.dumps(imgs, separators=(",", ":"), default=str)
    out = _opt(opts, "--output")
    if out:
        docker_shell._write_host(state, out, blob, False, True, Out())
    elif rtm.rt(state).get("_redirected"):
        o.lines.append(blob)
    else:
        o.lines.append(blob[:200] + "…")
        o.err("cowardly refusing to save to a terminal. Use the -o flag or redirect.", 1)
        o.lines[:] = ["cowardly refusing to save to a terminal. Use the -o flag or redirect."]
        o.elines = {0}
    evidence(state, verb, ",".join(pos))
    return o


def cmd_load(state: dict, args: list[str]) -> Out:
    from . import docker_shell
    o = Out()
    opts, pos, err = Flags("load", value="--input", boolean="--quiet --help", alias={"-i": "--input", "-q": "--quiet"}).parse(args)
    if "--help" in opts:
        return _out_help("load")
    src = _opt(opts, "--input")
    if src:
        node = rtm.context_files(state).get(docker_shell.fkey(state, src))
        if node is None:
            return o.err(f"open {src}: no such file or directory", 1)
        text = node["content"]
    else:
        text = "\n".join(rtm.rt(state).get("_stdin") or [])
        if not text:
            return o.err("requested load from stdin, but stdin is empty", 1)
    if not text.startswith("FIXITLAB-ARCHIVE save"):
        return o.err("Error response from daemon: invalid tar header", 1)
    try:
        imgs = json.loads(text.split("\n", 1)[1])
    except ValueError:
        return o.err("Error response from daemon: unexpected EOF", 1)
    for im in imgs:
        state["images"] = [i for i in state["images"] if not (i["repository"] == im["repository"] and i["tag"] == im["tag"])]
        state["images"].insert(0, im)
        o.p(f"Loaded image: {im['repoTag']}")
    return o


REF_RE = re.compile(r"^(?:[a-zA-Z0-9.-]+(?::\d+)?/)?[a-z0-9]+(?:(?:[._]|__|[-]+)[a-z0-9]+)*(?:/[a-z0-9]+(?:(?:[._]|__|[-]+)[a-z0-9]+)*)*(?::[\w][\w.-]{0,127})?(?:@sha256:[a-f0-9]{6,64})?$")


def valid_ref(ref: str) -> tuple[bool, str]:
    name = ref.split("@", 1)[0]
    last = name.rsplit("/", 1)[-1]
    if ":" in last:
        name = name.rsplit(":", 1)[0]
    host = registry_host_of(name)
    path = name[len(host) + 1:] if host else name
    if path != path.lower():
        return False, "invalid reference format: repository name must be lowercase"
    if not REF_RE.match(ref):
        return False, "invalid reference format"
    return True, ""


def _image_age(state: dict, img: dict) -> str:
    import calendar
    clock = rtm.rt(state).get("clock", 0)
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)", img.get("created", ""))
    cclock = (calendar.timegm(tuple(int(x) for x in m.groups())) - rtm.BASE_EPOCH) if m else 0
    if img.get("hub"):
        return "2 weeks ago"
    if cclock <= 0 and not img.get("built"):
        return "2 days ago"
    return rtm.human_ago(clock - cclock) + " ago"


def cmd_logout(state: dict, args: list[str]) -> Out:
    o = Out()
    reg = registry(state)
    host = next((a for a in args if not a.startswith("-")), "https://index.docker.io/v1/")
    if host == reg["host"]:
        if not reg["logged_in"]:
            return o.err(f"Not logged in to {host}", 0)
        reg["logged_in"] = False
    return o.err(f"Removing login credentials for {host}", 0)


def _size_h(mb: float) -> str:
    if mb <= 0:
        return "0B"
    if mb < 1:
        return f"{int(mb * 1024)}kB"
    return f"{mb:.0f}MB" if mb < 1000 else f"{mb / 1000:.3g}GB"


BUILD_FLAGS = Flags(
    "build",
    value="--tag --file --build-arg --target --platform --label --secret --ssh --cache-from --cache-to --network --output --iidfile --memory --add-host "
          "--shm-size --ulimit --progress --isolation --cpu-shares --cpuset-cpus --cpu-period --cpu-quota --memory-swap --cgroup-parent --security-opt "
          "--builder --annotation --provenance --sbom --attest --metadata-file --allow --call --check-x",
    boolean="--no-cache --pull --quiet --rm --force-rm --squash --load --push --compress --disable-content-trust --help --no-cache-filter-x --debug",
    alias={"-t": "--tag", "-f": "--file", "-q": "--quiet", "-o": "--output", "-m": "--memory", "-c": "--cpu-shares"})


def _split_filter(f: str) -> tuple[str, str, bool]:
    """`name=value` / `label!=key=value` -> (name, value, negated)."""
    m = re.fullmatch(r"(\w[\w-]*)(!?)=(.*)", f, re.S)
    if not m:
        return f, "", False
    return m.group(1), m.group(3), bool(m.group(2))


def _lbl_match(labels: dict, spec: str, neg: bool = False) -> bool:
    """`key` or `key=value`, optionally negated (`label!=key`)."""
    k, _, v = spec.partition("=")
    has = k in (labels or {}) and (not v or labels[k] == v)
    return (not has) if neg else has


def _label_filters_ok(labels: dict, filters: list[str]) -> bool:
    """All `--filter label=...` / `label!=...` clauses hold for these labels."""
    for f in filters:
        m = re.fullmatch(r"label(!?)=(.+)", f)
        if not m:
            continue
        spec = m.group(2)
        k, _, v = spec.partition("=")
        has = k in (labels or {}) and (not v or labels[k] == v)
        if has == bool(m.group(1)):
            return False
    return True


def _subnet_clash(state: dict, subnet: str) -> bool:
    import ipaddress
    try:
        new = ipaddress.ip_network(subnet, strict=False)
    except ValueError:
        return False
    for n in state.get("networks", []):
        if n.get("subnet"):
            try:
                if ipaddress.ip_network(n["subnet"], strict=False).overlaps(new):
                    return True
            except ValueError:
                continue
    for r_ in rtm.rt(state).get("host_routes", []):
        cidr = r_.split()[0]
        try:
            if "/" in cidr and ipaddress.ip_network(cidr, strict=False).overlaps(new):
                return True
        except ValueError:
            continue
    return False


def _df_numbers(state: dict) -> dict:
    from . import docker_daemon as dmn
    imgs = [i for i in state.get("images", [])]
    used_ids = {c["cfg"]["image_id"] for c in state.get("containers", [])}
    uniq: dict[str, dict] = {}
    for i in imgs:
        uniq.setdefault(i["id"], i)
    img_size = sum(i["sizeMb"] for i in uniq.values())
    img_recl = sum(i["sizeMb"] for k, i in uniq.items() if k not in used_ids)
    running = [c for c in state.get("containers", []) if c["state"] == "running"]
    c_size = sum(c["rtst"].get("writable_mb", 0) + len(c.get("cow") or {}) * 0.001 for c in state.get("containers", []))
    c_recl = sum(c["rtst"].get("writable_mb", 0) for c in state.get("containers", []) if c["state"] != "running")
    used_vols = {m["source"] for c in state.get("containers", []) for m in c["cfg"].get("mounts", []) if m["type"] == "volume"}
    v_size = sum(v.get("sizeMb", 0) for v in state.get("volumes", []))
    v_recl = sum(v.get("sizeMb", 0) for v in state.get("volumes", []) if v["name"] not in used_vols)
    cache_mb = dmn.disk(state).get("build_cache_gb", 0.0) * 1024
    return {"img": (len(uniq), len({i for i in used_ids if i in uniq}), img_size, img_recl), "ctr": (len(state.get("containers", [])), len(running), c_size, c_recl),
            "vol": (len(state.get("volumes", [])), len([v for v in state.get("volumes", []) if v["name"] in used_vols]), v_size, v_recl),
            "cache": (int(cache_mb // 200) if cache_mb else 0, 0, cache_mb, cache_mb)}


def _sz(mb: float) -> str:
    if mb <= 0.0005:
        return "0B"
    if mb < 1:
        return f"{mb * 1024:.0f}kB"
    return f"{mb:.0f}MB" if mb < 1000 else f"{mb / 1000:.3g}GB"


def cmd_info(state: dict, args: list[str]) -> Out:
    from . import docker_daemon as dmn
    o = Out()
    opts, pos, err = Flags("info", value="--format", boolean="--help", alias={"-f": "--format"}).parse(args)
    if "--help" in opts:
        return _out_help("info")
    fmt = _opt(opts, "--format")
    if fmt:
        from . import docker_tmpl
        a = dmn.applied(state)
        ld, lo = dmn.default_log(state)
        data = {"ServerVersion": "24.0.7", "Containers": len(state.get("containers", [])), "ContainersRunning": sum(1 for c in state.get("containers", []) if c["state"] == "running"),
                "Images": len(state.get("images", [])), "Driver": a.get("storage-driver", "overlay2"), "LoggingDriver": ld, "CgroupDriver": "systemd" if "native.cgroupdriver=systemd" in (a.get("exec-opts") or []) else "cgroupfs",
                "CgroupVersion": "2", "DockerRootDir": a.get("data-root", "/var/lib/docker"), "LiveRestoreEnabled": bool(a.get("live-restore")), "NCPU": HOST_CPUS, "MemTotal": 8342429696,
                "Name": "lab-docker-01", "OperatingSystem": "Debian GNU/Linux 12 (bookworm)", "OSType": "linux", "Architecture": "x86_64", "KernelVersion": "6.1.0-21-amd64",
                "RegistryConfig": {"InsecureRegistryCIDRs": ["127.0.0.0/8"], "IndexConfigs": {}, "Mirrors": a.get("registry-mirrors") or []}, "SecurityOptions": ["name=seccomp,profile=builtin", "name=cgroupns"],
                "Swarm": {"LocalNodeState": "active" if rtm.rt(state).get("swarm") else "inactive"}, "Debug": bool(a.get("debug"))}
        try:
            o.p(docker_tmpl.render(fmt, data))
        except docker_tmpl.TemplateError as exc:
            return o.err(f"template parsing error: {exc}", 1)
        return o
    for ln in dmn.info_lines(state):
        o.p(ln)
    evidence(state, "info", "")
    return o


def cmd_prune_kind(state: dict, kind: str, args: list[str]) -> Out:
    """docker container|image|builder prune"""
    o = Out()
    opts, pos, err = Flags(f"{kind} prune", value="--filter --keep-storage", boolean="--all --force --help", alias={"-a": "--all", "-f": "--force"}).parse(args)
    if "--help" in opts:
        return _out_help(kind)
    if err:
        return o.err(err, 125)
    if not _on(opts, "--force"):
        msg = {"container": "WARNING! This will remove all stopped containers.", "image": "WARNING! This will remove all dangling images." if not _on(opts, "--all") else "WARNING! This will remove all images without at least one container associated to them.",
               "builder": "WARNING! This will remove any dangling build cache."}[kind]
        o.p(msg + "\nAre you sure you want to continue? [y/N] ")
        return o.err("(lab terminal: no TTY to answer the prompt; re-run with -f)", 1)
    until = next((f.split("=", 1)[1] for f in opts.get("--filter", []) if f.startswith("until=")), None)
    if kind == "container":
        stopped = [c for c in state.get("containers", []) if c["state"] in ("exited", "created")
                   and _label_filters_ok(c["cfg"].get("labels", {}), opts.get("--filter", []))]
        for c in stopped:
            remove_container(state, c)
            rtm.evt(state, "container", "destroy", c)
        o.p("Deleted Containers:")
        for c in stopped:
            o.p(full_id(c))
        o.p("\nTotal reclaimed space: 0B")
    elif kind == "image":
        used_imgs = {c["cfg"]["image_id"] for c in state.get("containers", [])}
        if _on(opts, "--all"):
            gone = [i for i in state.get("images", []) if i["id"] not in used_imgs]
        else:
            gone = [i for i in state.get("images", []) if i.get("dangling") and i["id"] not in used_imgs]
        if until:
            secs = _duration_s(until)
            if secs is not None and secs > rtm.rt(state).get("clock", 0):
                gone = [i for i in gone if i.get("built")]
        if any(f.startswith("label") for f in opts.get("--filter", [])):
            gone = [i for i in gone if _label_filters_ok(i["cfg"].get("labels") or {}, opts.get("--filter", []))]
        reclaimed = sum(i["sizeMb"] for i in {i["id"]: i for i in gone}.values())
        state["images"] = [i for i in state["images"] if i not in gone]
        o.p("Deleted Images:")
        for i in gone:
            if not i.get("dangling"):
                o.p(f"untagged: {i['repoTag']}")
            if not any(x["id"] == i["id"] for x in state["images"]):
                o.p(f"deleted: {i['id']}")
        o.p(f"\nTotal reclaimed space: {_sz(reclaimed)}")
        evidence(state, "image-prune", "all" if _on(opts, "--all") else "")
    else:
        from . import docker_daemon as dmn
        cache_gb = dmn.disk(state).get("build_cache_gb", 0.0)
        dmn.disk(state)["build_cache_gb"] = 0.0
        rtm.rt(state)["build_cache"] = {}
        o.p(f"Total:\t{_sz(cache_gb * 1024)}")
        evidence(state, "builder-prune", "")
    return o


def cmd_buildx(state: dict, args: list[str]) -> Out:
    o = Out()
    if not args:
        return o.err("Usage:  docker buildx COMMAND\n\nExtended build capabilities with BuildKit\n\nCommands:\n  bake, build, du, imagetools, inspect, ls, prune, rm, use", 0)
    sub, rest = args[0], args[1:]
    if sub in ("build", "b"):
        return cmd_build(state, rest, buildx=True)
    if sub == "ls":
        o.p("NAME/NODE     DRIVER/ENDPOINT   STATUS    BUILDKIT   PLATFORMS\ndefault *      docker\n default       default           running   v0.12.3    linux/amd64, linux/amd64/v2, linux/amd64/v3, linux/386")
        return o
    if sub == "prune":
        return cmd_prune_kind(state, "builder", rest)
    if sub == "du":
        from . import docker_daemon as dmn
        gb = dmn.disk(state).get("build_cache_gb", 0.0)
        o.p("ID                          RECLAIMABLE   SIZE        LAST ACCESSED\nTotal:\t" + _sz(gb * 1024))
        return o
    if sub in ("version", "inspect"):
        o.p("github.com/docker/buildx v0.11.2")
        return o
    return o.err(f"docker: 'buildx {sub}' is not available in this lab terminal (supported: build, ls, du, prune)", 1)


def cmd_version(state: dict, args: list[str]) -> Out:
    o = Out()
    opts, pos, err = Flags("version", value="--format", boolean="--help", alias={"-f": "--format"}).parse(args)
    fmt = _opt(opts, "--format")
    if fmt:
        from . import docker_tmpl
        data = {"Client": {"Version": "24.0.7", "ApiVersion": "1.43", "GoVersion": "go1.20.10", "Os": "linux", "Arch": "amd64"},
                "Server": {"Version": "24.0.7", "ApiVersion": "1.43", "MinAPIVersion": "1.12", "Os": "linux", "Arch": "amd64", "GoVersion": "go1.20.10"}}
        try:
            o.p(docker_tmpl.render(fmt, data))
        except docker_tmpl.TemplateError as exc:
            return o.err(f"template parsing error: {exc}", 1)
        return o
    o.p("Client: Docker Engine - Community\n Version:           24.0.7\n API version:       1.43\n Go version:        go1.20.10\n Git commit:        afdd53b\n OS/Arch:           linux/amd64\n Context:           default\n\n"
        "Server: Docker Engine - Community\n Engine:\n  Version:          24.0.7\n  API version:      1.43 (minimum version 1.12)\n  Go version:       go1.20.10\n  Git commit:       311b9ff\n  OS/Arch:          linux/amd64\n containerd:\n  Version:          1.6.26\n runc:\n  Version:          1.1.10")
    return o


CONTAINER_VERBS = ("attach", "commit", "cp", "create", "diff", "exec", "export", "kill", "logs", "pause", "port", "ps", "rename", "restart", "rm",
                   "run", "start", "stats", "stop", "top", "unpause", "update", "wait")


# ── compose ─────────────────────────────────────────────────────────────────

def compose_load(state: dict, o: Out, fname: str | None = None) -> dict | None:
    from . import docker_compose
    return docker_compose.load(state, o, [fname] if fname else None)


def _dep_map(svc: dict) -> dict[str, str]:
    from . import docker_compose
    return docker_compose.dep_map(svc)


def cmd_compose(state: dict, args: list[str]) -> Out:
    from . import docker_compose
    return docker_compose.cmd_compose(state, args)


def host_ss(state: dict) -> str:
    rows = []
    for port, hs in sorted(rtm.rt(state).get("host_ports", {}).items(), key=lambda kv: int(kv[0])):
        rows.append(["LISTEN", "0", "128", f"0.0.0.0:{port}", "0.0.0.0:*", f'users:(("{hs["process"]}",pid={hs.get("pid", 900)},fd=3))'])
    for c in state.get("containers", []):
        if c["state"] not in ("running", "restarting"):
            continue
        for p in c["cfg"].get("ports", []):
            rows.append(["LISTEN", "0", "4096", f"{p.get('ip', '0.0.0.0')}:{p['host']}", "0.0.0.0:*", f'users:(("docker-proxy",pid={3000 + int(c["id"][:3], 16) % 900},fd=4))'])
    rows.sort(key=lambda r: int(r[3].split(":")[1]))
    return table(rows, ["State", "Recv-Q", "Send-Q", "Local Address:Port", "Peer Address:Port", "Process"])


def host_curl(state: dict, args: list[str], o: Out) -> None:
    """The host's curl: published container ports, host listeners and the private registry's HTTP API."""
    silent = any(a.startswith("-") and not a.startswith("--") and "s" in a for a in args) or "--silent" in args
    fail = any(a in ("-f", "--fail") or (a.startswith("-") and not a.startswith("--") and "f" in a) for a in args)
    head_only = any(a in ("-I", "--head") or (a.startswith("-") and not a.startswith("--") and "I" in a) for a in args)
    userpw = None
    for k, a in enumerate(args):
        if a in ("-u", "--user") and k + 1 < len(args):
            userpw = args[k + 1]
    url = rtm.curl_url(args)
    m = re.match(r"^(?:(https?)://)?([^/:]+)(?::(\d+))?(/.*)?$", url)
    if not m:
        o.err("curl: no URL specified", 2)
        return
    scheme, host, port, path = m.group(1) or "http", m.group(2), int(m.group(3) or (443 if m.group(1) == "https" else 80)), m.group(4) or "/"
    evidence(state, "curl", f"{host}:{port}")
    reg = registry(state)
    if f"{host}:{port}" == reg["host"] or (host == reg["host"].split(":")[0] and port == int(reg["host"].split(":")[1] if ":" in reg["host"] else 80)):
        body, code = registry_http(state, scheme, path, userpw)
        if code == 0:
            o.err("curl: (35) error:0A00010B:SSL routines::wrong version number" if scheme == "https" else f"curl: (7) Failed to connect to {host} port {port}", 35 if scheme == "https" else 7)
        elif code >= 400 and fail:
            o.err(f"curl: (22) The requested URL returned error: {code}", 22)
        else:
            if head_only:
                o.p(f"HTTP/1.1 {code} {'OK' if code < 300 else 'Unauthorized' if code == 401 else 'Not Found'}")
            else:
                o.p(body)
        return
    res, status, body = rtm.probe(state, None, host, port, path)
    if res == "dns":
        o.err(f"curl: (6) Could not resolve host: {host}", 6)
    elif res == "refused":
        o.err(f"curl: (7) Failed to connect to {host} port {port} after 0 ms: Couldn't connect to server", 7)
    elif res == "empty":
        o.err("curl: (52) Empty reply from server", 52)
    elif status >= 400 and fail:
        o.err(f"curl: (22) The requested URL returned error: {status}", 22)
    elif head_only:
        o.p(f"HTTP/1.1 {status} {'OK' if status < 300 else 'Not Found'}")
    else:
        w_fmt = next((args[k + 1] for k, a in enumerate(args) if a in ("-w", "--write-out") and k + 1 < len(args)), None)
        if w_fmt and "-o" in args and "/dev/null" in args:
            o.lines.append(w_fmt.replace("%{http_code}", str(status)))
        else:
            o.p(body)


def registry_http(state: dict, scheme: str, path: str, userpw: str | None) -> tuple[str, int]:
    """(body, status) from the lab's private registry HTTP API; status 0 = connection failed."""
    from . import docker_daemon as dmn
    reg = registry(state)
    if reg.get("http_only") and scheme == "https":
        return "", 0
    if reg.get("auth_required"):
        user, _, pw = (userpw or "").partition(":")
        if user != reg["user"] or pw != reg["password"]:
            return '{"errors":[{"code":"UNAUTHORIZED","message":"authentication required"}]}', 401
    if path in ("/v2/", "/v2"):
        return "{}", 200
    if path.startswith("/v2/_catalog"):
        return json.dumps({"repositories": sorted(reg["repos"])}), 200
    m = re.match(r"^/v2/(.+)/tags/list", path)
    if m:
        name = m.group(1)
        if name not in reg["repos"]:
            return '{"errors":[{"code":"NAME_UNKNOWN","message":"repository name not known to registry"}]}', 404
        evidence(state, "registry-tags", name)
        return json.dumps({"name": name, "tags": sorted(reg["repos"][name])}), 200
    return "404 page not found", 404


# ── entry point ─────────────────────────────────────────────────────────────

def run_line(state: dict, line: str) -> dict:
    from . import docker_shell
    return docker_shell.run_line(state, line)


def dispatch_top(state: dict, sub: str, args: list[str]) -> Out:
    """`docker <sub> ...` behind the daemon gate: every verb that talks to dockerd needs it running."""
    from . import docker_daemon as dmn
    if sub in ("", "help", "--help", "-h") or (args and args[-1] == "--help" and sub in USAGE):
        return _dispatch(state, sub, args)
    if sub in ("version", "info") and not dmn.docker_up(state) and dmn.unit(state, "docker.socket")["active"] != "active":
        o = Out()
        if sub == "version":
            o.p("Client: Docker Engine - Community\n Version:           24.0.7\n API version:       1.43\n Go version:        go1.20.10\n")
        o.err(dmn.socket_error(), 1)
        return o
    if not dmn.docker_up(state):
        # socket activation: a client call wakes a stopped dockerd while docker.socket is still listening
        if dmn.unit(state, "docker.socket")["active"] == "active" and dmn.unit(state, "docker")["active"] == "inactive":
            dmn.start_docker(state, Out())
        if not dmn.docker_up(state):
            return Out().err(dmn.socket_error(), 1)
    return _dispatch(state, sub, args)


def _dispatch(state: dict, sub: str, args: list[str]) -> Out:
    from . import docker_swarm
    o = Out()
    if docker_swarm.swarm(state):
        docker_swarm.reconcile(state)   # the orchestrator replaces what stopped since the last command
    if sub in docker_swarm.COMMANDS:
        return docker_swarm.COMMANDS[sub](state, args)
    if sub in ("", "help", "--help", "-h"):
        return o.err("Usage:  docker [OPTIONS] COMMAND\n\nA self-sufficient runtime for containers\n\nCommands available in this lab terminal:\n  run create start stop restart kill rm ps logs inspect exec stats top port update pause unpause rename wait cp diff commit attach events\n"
                     "  pull push tag images rmi history build login logout save load export\n  network volume system image container builder buildx compose swarm node service stack version info\n\nRun 'docker COMMAND --help' for more information on a command.", 0)
    if args and args[-1] in ("--help",) and sub in USAGE and sub not in ("run", "create", "ps", "logs", "inspect", "exec", "build", "update"):
        return _out_help(sub)
    if sub in ("run", "create"):
        return cmd_run(state, args, create_only=(sub == "create"))
    if sub == "stop":
        return cmd_stop(state, args)
    if sub == "kill":
        return cmd_stop(state, args, kill=True)
    if sub in ("container", "image"):
        if not args or args[0] in ("--help", "-h"):
            return _out_help(sub)
        verb, rest = args[0], args[1:]
        if verb == "prune":
            return cmd_prune_kind(state, sub, rest)
        if sub == "container":
            verb = {"ls": "ps", "list": "ps", "remove": "rm"}.get(verb, verb)
            if verb == "inspect":
                return cmd_inspect(state, rest, force_type="container")
            if verb not in CONTAINER_VERBS:
                return o.err(f"docker: 'container {verb}' is not a docker command.\nSee 'docker container --help'", 1)
            return _dispatch(state, verb, rest)
        verb = {"ls": "images", "list": "images", "rm": "rmi", "remove": "rmi", "history": "history"}.get(verb, verb)
        if verb == "inspect":
            return cmd_inspect(state, rest, force_type="image")
        if verb not in ("images", "rmi", "history", "pull", "push", "tag", "build", "save", "load", "import"):
            return o.err(f"docker: 'image {verb}' is not a docker command.\nSee 'docker image --help'", 1)
        return _dispatch(state, verb, rest)
    if sub == "builder":
        if args and args[0] == "prune":
            return cmd_prune_kind(state, "builder", args[1:])
        if args and args[0] == "build":
            return cmd_build(state, args[1:])
        return o.err("Usage:  docker builder COMMAND\n\nManage builds\n\nCommands:\n  build, prune", 0)
    table_ = {"ps": cmd_ps, "logs": cmd_logs, "inspect": cmd_inspect, "exec": cmd_exec, "start": cmd_start,
              "restart": cmd_restart, "rm": cmd_rm, "update": cmd_update, "pull": cmd_pull, "images": cmd_images,
              "rmi": cmd_rmi, "tag": cmd_tag, "login": cmd_login, "push": cmd_push, "history": cmd_history,
              "build": cmd_build, "network": cmd_network, "volume": cmd_volume, "system": cmd_system,
              "stats": cmd_stats, "port": cmd_port, "compose": cmd_compose, "top": cmd_top, "cp": cmd_cp, "diff": cmd_diff,
              "pause": cmd_pause, "rename": cmd_rename, "wait": cmd_wait, "commit": cmd_commit, "attach": cmd_attach,
              "events": cmd_events, "load": cmd_load, "buildx": cmd_buildx, "version": cmd_version, "info": cmd_info,
              "logout": cmd_logout}
    if sub == "unpause":
        return cmd_pause(state, args, unpause=True)
    if sub in ("save", "export"):
        return cmd_export_save(state, args, sub)
    if sub in table_:
        return table_[sub](state, args)
    if sub in UNSUPPORTED:
        return o.err(f"docker {sub}: not available in this lab environment (secrets, configs, plugins and trust are not modelled)", 1)
    return o.err(f"docker: '{sub}' is not a docker command.\nSee 'docker --help'", 1)


