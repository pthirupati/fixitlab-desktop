"""Container-runtime model behind the graded Docker labs.

The legacy `docker_engine` keeps a flat list of containers whose "fix" is clicking Start. A graded lab needs the
causes a real operator meets, so this module models them: what the process inside a container would do when it is
started, from the image (entrypoint, cmd, user, files and their modes), the run options (ports, mounts, env,
memory limit, networks, healthcheck) and the world around it (host ports, volume ownership, DNS on the network).

Honest scope: there is no kernel, no cgroup and no real application. Each image carries a small scripted
`app` model (the port it listens on, the env it requires, the directory it writes, its working-set memory, the
services it connects to). Time is a logical clock that advances a little with every command and with `sleep`.
Everything here is state the CLI and the grader both read; nothing is a flag that a button clears.
"""

from __future__ import annotations

import copy
import fnmatch
import hashlib
import json
import posixpath
import re
import shlex
from typing import Any

from apps.vmware_sim import container_pkgs

BASE_EPOCH = 1_760_000_000  # logical clock origin (2025-10-09)
DEFAULT_NETS = ("bridge", "host", "none")
ROOT_PATHS = ("/",)

# ── helpers ─────────────────────────────────────────────────────────────────


def rel(p: str) -> str:
    p = str(p)
    while p.startswith("./"):
        p = p[2:]
    return p


def _h(*parts: Any) -> str:
    m = hashlib.blake2b(digest_size=32)
    for p in parts:
        m.update(str(p).encode())
        m.update(b"\x00")
    return m.hexdigest()


def rt(state: dict) -> dict:
    return state.setdefault("rt", {})


def iso(clock: int) -> str:
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(BASE_EPOCH + int(clock)))


def new_id(state: dict, kind: str) -> str:
    r = rt(state)
    r["seq"] = int(r.get("seq") or 0) + 1
    return _h("docker-id", kind, r["seq"], r.get("seed", ""))[:12]


def human_ago(sec: int) -> str:
    sec = max(0, int(sec))
    if sec < 2:
        return "Less than a second"
    if sec < 60:
        return f"{sec} seconds"
    if sec < 3600:
        m = sec // 60
        return f"{m} minute{'s' if m != 1 else ''}"
    if sec < 86400:
        h = sec // 3600
        return f"About an hour" if h == 1 else f"{h} hours"
    return f"{sec // 86400} days"


def note(state: dict, kind: str, target: str = "") -> None:
    """A fact a lab may need later (the learner reproduced a failure) that survives deleting the evidence."""
    ev = rt(state).setdefault("evidence", [])
    ev.append({"kind": kind, "target": target, "clock": rt(state).get("clock", 0)})
    del ev[:-200]


def state_name(c: dict) -> str:
    return "paused" if c.get("rtst", {}).get("paused") else c["state"]


def evt(state: dict, kind: str, action: str, target: Any, attrs: dict | None = None) -> None:
    """Record a daemon event (what `docker events` and `docker system events` replay)."""
    r = rt(state)
    log = r.setdefault("events_log", [])
    if isinstance(target, dict):
        eid, name, image = target["id"] + _h("full", target["id"])[:52], target["shortName"], target.get("image", "")
    else:
        eid, name, image = str(target), str(target), ""
    log.append({"t": r.get("clock", 0), "type": kind, "action": action, "id": eid, "name": name, "image": image, "attrs": attrs or {}})
    del log[:-400]


def parse_size_mb(text: str) -> float | None:
    """`512m`, `1g`, `256M`, `1.5g`, `1048576` (bytes) -> MB. None when unparseable."""
    t = str(text).strip().lower()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kmgb]?)b?", t)
    if not m:
        return None
    n, unit = float(m.group(1)), m.group(2)
    return {"": n / 1048576, "b": n / 1048576, "k": n / 1024, "m": n, "g": n * 1024}[unit]


def parse_duration_s(text: Any, default: float) -> float:
    if text in (None, ""):
        return default
    if isinstance(text, (int, float)):
        return float(text)
    total, found = 0.0, False
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)(ms|s|m|h)", str(text)):
        found = True
        total += float(num) * {"ms": 0.001, "s": 1, "m": 60, "h": 3600}[unit]
    return total if found else default


# ── hub: images the lab host can pull ───────────────────────────────────────

def _fs(*entries: tuple) -> dict:
    out = {}
    for path, kind, mode, uid, gid in entries:
        out[path] = {"dir": kind == "d", "mode": mode, "uid": uid, "gid": gid}
    return out


_STD_DIRS = _fs(("/", "d", "0755", 0, 0), ("/tmp", "d", "1777", 0, 0), ("/etc", "d", "0755", 0, 0),
                ("/var", "d", "0755", 0, 0), ("/usr", "d", "0755", 0, 0), ("/bin", "d", "0755", 0, 0),
                ("/home", "d", "0755", 0, 0), ("/root", "d", "0700", 0, 0))

HUB: dict[str, dict] = {
    "nginx": {
        "tags": ["latest", "stable", "1.25", "1.27"], "size": 188,
        "cfg": {"entrypoint": ["/docker-entrypoint.sh"], "cmd": ["nginx", "-g", "daemon off;"], "user": "",
                "exposed": [80], "env": ["PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"]},
        "bins": ["nginx", "sh", "bash", "curl", "ls", "cat", "env", "id", "ps"],
        "users": {"root": 0, "nginx": 101}, "app": {"listen": [80], "health_path": "/", "mem_mb": 12, "banner": "<!DOCTYPE html><html><head><title>Welcome to nginx!</title></head></html>"},
    },
    "redis": {
        "tags": ["7", "7-alpine", "latest"], "size": 41,
        "cfg": {"entrypoint": ["docker-entrypoint.sh"], "cmd": ["redis-server"], "user": "", "exposed": [6379], "env": []},
        "bins": ["docker-entrypoint.sh", "redis-server", "redis-cli", "sh", "wget", "ls", "cat", "env", "id"],
        "users": {"root": 0, "redis": 999}, "app": {"listen": [6379], "mem_mb": 8, "ready_after": 1},
    },
    "postgres": {
        "tags": ["15", "16", "latest"], "size": 432,
        "cfg": {"entrypoint": ["docker-entrypoint.sh"], "cmd": ["postgres"], "user": "", "exposed": [5432], "env": []},
        "bins": ["docker-entrypoint.sh", "postgres", "pg_isready", "psql", "sh", "bash", "ls", "cat", "env", "id"],
        "users": {"root": 0, "postgres": 999},
        "app": {"listen": [5432], "mem_mb": 90, "ready_after": 6, "needs_env": ["POSTGRES_PASSWORD"],
                "env_msg": "Error: Database is uninitialized and superuser password is not specified.\n"
                           "       You must specify POSTGRES_PASSWORD to a non-empty value for the superuser."},
    },
    "alpine": {
        "tags": ["latest", "3.19", "3.20"], "size": 8,
        "cfg": {"entrypoint": None, "cmd": ["/bin/sh"], "user": "", "exposed": [], "env": []},
        "bins": ["sh", "ash", "wget", "nslookup", "ping", "ls", "cat", "env", "id", "ps", "touch", "mkdir", "chown",
                 "chmod", "rm", "echo", "sleep", "whoami", "hostname", "pwd", "tail", "apk"],
        "users": {"root": 0, "nobody": 65534}, "app": None,
    },
    "busybox": {
        "tags": ["latest", "1.36"], "size": 4,
        "cfg": {"entrypoint": None, "cmd": ["sh"], "user": "", "exposed": [], "env": []},
        "bins": ["sh", "wget", "nslookup", "ping", "ls", "cat", "env", "id", "ps", "touch", "mkdir", "chown", "chmod",
                 "rm", "echo", "sleep", "whoami", "hostname", "pwd", "tail"],
        "users": {"root": 0, "nobody": 65534}, "app": None,
    },
    "python": {
        "tags": ["3.12-slim", "3.12", "3.11-slim"], "size": 125,
        "cfg": {"entrypoint": None, "cmd": ["python3"], "user": "", "exposed": [], "env": []},
        "bins": ["python", "python3", "pip", "pip3", "sh", "bash", "apt-get", "ls", "cat", "env", "id", "ps", "touch",
                 "mkdir", "chown", "chmod", "rm", "echo", "sleep", "whoami", "hostname", "pwd"],
        "users": {"root": 0, "nobody": 65534}, "app": None, "apt": False,  # slim images ship without package lists
    },
    "node": {
        "tags": ["20-alpine", "20"], "size": 135,
        "cfg": {"entrypoint": ["docker-entrypoint.sh"], "cmd": ["node"], "user": "", "exposed": [], "env": []},
        "bins": ["docker-entrypoint.sh", "node", "npm", "sh", "wget", "ls", "cat", "env", "id", "touch", "mkdir", "chown", "chmod", "rm",
                 "echo", "sleep", "whoami", "pwd", "apk"],
        "users": {"root": 0, "node": 1000}, "app": None,
    },
}


_COREUTILS = ["true", "false", "sh", "ls", "cat", "env", "id", "ps", "touch", "mkdir", "rm", "cp", "mv", "chown", "chmod", "echo", "sleep", "whoami", "hostname", "pwd",
              "tail", "head", "grep", "wc", "sort", "uniq", "cut", "sed", "tr", "date", "uname", "df", "tar", "ln", "stat"]
_DEBIAN = _COREUTILS + ["bash", "apt-get", "awk", "getent"]
_ALPINE = _COREUTILS + ["ash", "apk", "wget", "nslookup", "ping", "awk"]

HUB.update({
    "ubuntu": {"tags": ["22.04", "24.04", "latest"], "size": 77, "cfg": {"entrypoint": None, "cmd": ["bash"], "user": "", "exposed": [], "env": []},
               "bins": _DEBIAN, "users": {"root": 0, "nobody": 65534}, "app": None, "apt": False},
    "debian": {"tags": ["12", "12-slim", "bookworm-slim"], "size": 117, "variants": {"12-slim": {"size": 75}, "bookworm-slim": {"size": 75}},
               "cfg": {"entrypoint": None, "cmd": ["bash"], "user": "", "exposed": [], "env": []}, "bins": _DEBIAN,
               "users": {"root": 0, "nobody": 65534}, "app": None, "apt": False},
    "golang": {"tags": ["1.21", "1.22", "1.22-alpine"], "size": 840, "variants": {"1.22-alpine": {"size": 250, "bins_remove": ["bash", "apt-get", "getent"], "bins_add": ["apk", "wget"]}},
               "cfg": {"entrypoint": None, "cmd": ["bash"], "user": "", "exposed": [], "env": ["PATH=/go/bin:/usr/local/go/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "GOPATH=/go"]},
               "bins": _DEBIAN + ["go", "gofmt", "curl", "git", "make", "gcc"], "users": {"root": 0, "nobody": 65534}, "app": None, "apt": False},
    "httpd": {"tags": ["2.4", "2.4-alpine", "latest"], "size": 148, "variants": {"2.4-alpine": {"size": 58}},
              "cfg": {"entrypoint": None, "cmd": ["httpd-foreground"], "user": "", "exposed": [80], "env": []}, "bins": _DEBIAN + ["httpd-foreground", "httpd"],
              "users": {"root": 0, "www-data": 33}, "app": {"listen": [80], "health_path": "/", "mem_mb": 20, "banner": "<html><body><h1>It works!</h1></body></html>"}},
    "mysql": {"tags": ["8", "8.0", "latest"], "size": 590, "cfg": {"entrypoint": ["docker-entrypoint.sh"], "cmd": ["mysqld"], "user": "", "exposed": [3306, 33060], "env": []},
              "bins": _DEBIAN + ["mysqld", "mysql", "mysqladmin", "docker-entrypoint.sh"], "users": {"root": 0, "mysql": 999},
              "app": {"listen": [3306], "mem_mb": 380, "ready_after": 8, "needs_env": ["MYSQL_ROOT_PASSWORD"],
                      "env_msg": "[Entrypoint] MySQL Docker Image 8.0.36-1.el8\n[ERROR] [Entrypoint]: Database is uninitialized and password option is not specified\n    You need to specify one of the following as an environment variable:\n    - MYSQL_ROOT_PASSWORD\n    - MYSQL_ALLOW_EMPTY_PASSWORD\n    - MYSQL_RANDOM_ROOT_PASSWORD"}},
    "mariadb": {"tags": ["11", "10.11", "latest"], "size": 400, "cfg": {"entrypoint": ["docker-entrypoint.sh"], "cmd": ["mariadbd"], "user": "", "exposed": [3306], "env": []},
                "bins": _DEBIAN + ["mariadbd", "mariadb", "docker-entrypoint.sh"], "users": {"root": 0, "mysql": 999},
                "app": {"listen": [3306], "mem_mb": 160, "ready_after": 5, "needs_env": ["MARIADB_ROOT_PASSWORD"],
                        "env_msg": "[ERROR] [Entrypoint]: Database is uninitialized and password option is not specified\n    You need to specify one of MARIADB_ROOT_PASSWORD, MARIADB_ALLOW_EMPTY_ROOT_PASSWORD and MARIADB_RANDOM_ROOT_PASSWORD"}},
    "mongo": {"tags": ["7", "latest"], "size": 760, "cfg": {"entrypoint": ["docker-entrypoint.sh"], "cmd": ["mongod"], "user": "", "exposed": [27017], "env": []},
              "bins": _DEBIAN + ["mongod", "mongosh", "docker-entrypoint.sh"], "users": {"root": 0, "mongodb": 999}, "app": {"listen": [27017], "mem_mb": 210, "ready_after": 4}},
})
for _k in ("nginx", "redis", "postgres"):
    HUB[_k]["users"] = {**HUB[_k]["users"], "nobody": 65534}
HUB["alpine"]["bins"] = _ALPINE + ["apk"]
HUB["busybox"]["bins"] = _ALPINE
HUB["python"].update({"tags": ["3.11", "3.11-slim", "3.12", "3.12-slim", "3.12-alpine"], "bins": _DEBIAN + ["python", "python3", "pip", "pip3"],
                      "variants": {"3.12": {"size": 1010}, "3.11": {"size": 1000}, "3.12-alpine": {"size": 52, "bins_remove": ["bash", "apt-get", "getent"], "bins_add": ["apk", "wget"]}}})
HUB["node"].update({"tags": ["20", "20-slim", "20-alpine", "22-alpine"], "bins": _DEBIAN + ["node", "npm", "npx", "docker-entrypoint.sh"],
                    "variants": {"20": {"size": 1100}, "20-slim": {"size": 240}, "20-alpine": {"size": 135, "bins_remove": ["bash", "apt-get", "getent"], "bins_add": ["apk", "wget"]},
                                 "22-alpine": {"size": 150, "bins_remove": ["bash", "apt-get", "getent"], "bins_add": ["apk", "wget"]}}})
HUB["nginx"].update({"tags": ["latest", "stable", "1.25", "1.27", "1.25-alpine", "alpine"], "bins": _DEBIAN + ["nginx", "curl", "docker-entrypoint.sh"],
                     "variants": {"1.25-alpine": {"size": 48, "bins_remove": ["bash", "apt-get", "getent"], "bins_add": ["apk", "wget"]}, "alpine": {"size": 48, "bins_remove": ["bash", "apt-get", "getent"], "bins_add": ["apk", "wget"]}}})
HUB["redis"].update({"tags": ["7", "7-alpine", "latest"], "bins": _DEBIAN + ["redis-server", "redis-cli", "docker-entrypoint.sh"],
                     "variants": {"7": {"size": 117}, "latest": {"size": 117}, "7-alpine": {"size": 41, "bins_remove": ["bash", "apt-get", "getent"], "bins_add": ["apk", "wget"]}}})
HUB["postgres"].update({"tags": ["15", "16", "16-alpine", "latest"], "bins": _DEBIAN + ["postgres", "pg_isready", "psql", "docker-entrypoint.sh"],
                        "variants": {"16-alpine": {"size": 240, "bins_remove": ["bash", "apt-get", "getent"], "bins_add": ["apk", "wget"]}}})



def hub_lookup(repo: str, tag: str) -> dict | None:
    r = repo[len("docker.io/"):] if repo.startswith("docker.io/") else repo
    r = r[len("library/"):] if r.startswith("library/") else r
    spec = HUB.get(r)
    if spec and tag in spec["tags"]:
        return spec
    return None


def split_ref(ref: str) -> tuple[str, str]:
    """`repo[:tag]` with a possible `host:port/` registry prefix -> (repo, tag)."""
    last = ref.rsplit("/", 1)[-1]
    if ":" in last and "@" not in ref:
        repo, tag = ref.rsplit(":", 1)
        return repo, tag
    return ref, "latest"


def make_image(state: dict, repo: str, tag: str, *, cfg: dict, fs: dict, bins: list, users: dict, app: dict | None,
               size_mb: float, layers: list | None = None, apt: bool = False, image_id: str | None = None,
               platform: str = "linux/amd64", hub: bool = False, built: bool = False) -> dict:
    iid = image_id or "sha256:" + _h("img", repo, tag, json.dumps(cfg, sort_keys=True), len(fs))
    return {
        "id": iid, "repository": repo, "tag": tag, "repoTag": f"{repo}:{tag}", "sizeMb": int(round(size_mb)),
        "created": iso(rt(state).get("clock", 0)), "dangling": False,
        "cfg": cfg, "fs": fs, "bins": list(bins), "users": dict(users), "app": app, "layers": layers or [],
        "apt_lists": apt, "platform": platform, "hub": hub, "built": built,
    }


def image_from_hub(state: dict, repo: str, tag: str, platform: str | None = None) -> dict | None:
    spec = hub_lookup(repo, tag)
    if not spec:
        return None
    short = repo.split("/")[-1] if repo.startswith(("docker.io/", "library/")) else repo
    var = (spec.get("variants") or {}).get(tag, {})
    size = var.get("size", spec["size"])
    bins = [b for b in spec["bins"] if b not in var.get("bins_remove", [])] + list(var.get("bins_add", []))
    plat = platform or "linux/amd64"
    img = make_image(state, short, tag, cfg=copy.deepcopy(spec["cfg"]), fs=copy.deepcopy(_STD_DIRS),
                     bins=bins, users=spec["users"], app=copy.deepcopy(spec["app"]), size_mb=size,
                     layers=[{"instr": f"FROM {short}:{tag}", "cached": True, "key": _h("hub", short, tag, plat), "size_mb": size}],
                     apt=bool(spec.get("apt")), image_id="sha256:" + _h("hub-image", short, tag, plat),
                     platform=plat, hub=True)
    if var.get("musl") or tag.endswith("alpine") or tag in ("alpine",) or short in ("alpine", "busybox"):
        img["musl"] = True
    return img


# ── lookup ──────────────────────────────────────────────────────────────────

def find_image(state: dict, ref: str) -> dict | None:
    ref = ref.strip()
    if ref.startswith("docker.io/library/"):
        ref = ref[len("docker.io/library/"):]
    elif ref.startswith("library/"):
        ref = ref[len("library/"):]
    repo, tag = split_ref(ref)
    for img in state.get("images", []):
        if img.get("repository") == repo and img.get("tag") == tag:
            return img
    for img in state.get("images", []):
        if ref and len(ref) >= 4 and img.get("id", "").replace("sha256:", "").startswith(ref.replace("sha256:", "")):
            return img
    return None


def find_container(state: dict, name: str) -> dict | None:
    n = name.lstrip("/")
    for c in state.get("containers", []):
        if c["shortName"] == n:
            return c
    for c in state.get("containers", []):
        if len(n) >= 3 and c["id"].startswith(n):
            return c
    return None


def find_network(state: dict, name: str) -> dict | None:
    for n in state.get("networks", []):
        if n["name"] == name:
            return n
    for n in state.get("networks", []):
        if len(name) >= 4 and n["id"].startswith(name):
            return n
    return None


def find_volume(state: dict, name: str) -> dict | None:
    for v in state.get("volumes", []):
        if v["name"] == name:
            return v
    return None


# ── filesystem with mount overlay ───────────────────────────────────────────

def _norm(path: str, cwd: str = "/") -> str:
    p = path if path.startswith("/") else posixpath.join(cwd, path)
    return posixpath.normpath(p) or "/"


def _mount_for(c: dict, path: str):
    best = None
    for m in c["cfg"].get("mounts", []):
        t = m["target"]
        if path == t or path.startswith(t.rstrip("/") + "/"):
            if best is None or len(t) > len(best["target"]):
                best = m
    return best


def _mount_fs(state: dict, m: dict) -> dict:
    """The mutable file table behind a mount ({relative path -> node})."""
    if m["type"] == "volume":
        v = find_volume(state, m["source"])
        return v.setdefault("fs", {"/": {"dir": True, "mode": "0755", "uid": 0, "gid": 0}}) if v else {}
    if m["type"] == "secret":
        return {"/": {"dir": False, "mode": "0444", "uid": 0, "gid": 0, "content": m.get("content", "") + "\n", "size": len(m.get("content", "")) + 1}}
    if m["type"] == "tmpfs":
        return rt(state).setdefault("tmpfs", {}).setdefault(m.get("id") or m["target"], {"/": {"dir": True, "mode": "1777", "uid": 0, "gid": 0}})
    src = m["source"]
    if src == "/srv/app" or src.startswith("/srv/app/"):
        # a bind of the project folder (or one file in it): a live view of the learner's files
        files = rt(state).get("files", {})
        base = src[len("/srv/app"):].lstrip("/")
        table: dict = {"/": {"dir": True, "mode": "0755", "uid": 1000, "gid": 1000}}
        if base in files:
            node = files[base]
            node.setdefault("uid", 1000), node.setdefault("gid", 1000), node.setdefault("dir", False)
            table["/"] = node
            return table
        for k, node in files.items():
            if k.startswith("/"):
                continue
            if base and not k.startswith(base + "/"):
                continue
            node.setdefault("uid", 1000), node.setdefault("gid", 1000), node.setdefault("dir", False)
            table["/" + (k[len(base) + 1:] if base else k)] = node
        return table
    hd = rt(state).setdefault("hostdirs", {})
    return hd.setdefault(m["source"], {"/": {"dir": True, "mode": "0755", "uid": 0, "gid": 0}})


def fs_get(state: dict, c: dict, path: str, cwd: str = "/"):
    """(node, table, key, mount) for a path inside the container, honouring mounts that shadow the image."""
    p = _norm(path, cwd)
    m = _mount_for(c, p)
    if m:
        table = _mount_fs(state, m)
        rel = p[len(m["target"].rstrip("/")):] or "/"
        rel = rel if rel.startswith("/") else "/" + rel
        return table.get(rel), table, rel, m
    img = find_image_by_id(state, c["cfg"]["image_id"]) or {"fs": {}}
    table = c.setdefault("cow", {})
    if p in table:
        return table[p], table, p, None
    return img["fs"].get(p), table, p, None


def find_image_by_id(state: dict, iid: str) -> dict | None:
    for img in state.get("images", []):
        if img["id"] == iid:
            return img
    return None


def can_access(node: dict, uid: int, gid: int, want: str) -> bool:
    """want: 'r', 'w' or 'x' against the node's mode and owner."""
    if uid == 0:
        return want != "x" or node.get("dir") or int(node["mode"][-3:], 8) & 0o111 != 0
    mode = int(node["mode"][-3:], 8)
    bit = {"r": 4, "w": 2, "x": 1}[want]
    if node["uid"] == uid:
        return bool(mode & (bit << 6))
    if node["gid"] == gid:
        return bool(mode & (bit << 3))
    return bool(mode & bit)


def resolve_user(state: dict, c: dict) -> tuple[int, int, str | None]:
    """(uid, gid, error). `USER app` must exist in the image's passwd, exactly as the daemon checks at start."""
    spec = (c["cfg"].get("user") or "").strip()
    if not spec:
        return 0, 0, None
    name, _, grp = spec.partition(":")
    img = find_image_by_id(state, c["cfg"]["image_id"]) or {"users": {"root": 0}}
    users = img.get("users") or {}
    if name.isdigit():
        uid = int(name)
    elif name in users:
        uid = users[name]
    else:
        return 0, 0, f"unable to find user {name}: no matching entries in passwd file"
    gid = int(grp) if grp.isdigit() else users.get(grp, uid) if grp else uid
    return uid, gid, None


def effective_env(c: dict) -> dict:
    out = {}
    for e in c["cfg"].get("env", []):
        k, _, v = e.partition("=")
        out[k] = v
    return out


def env_list(state: dict, c: dict) -> list[str]:
    img = find_image_by_id(state, c["cfg"]["image_id"]) or {"cfg": {"env": []}}
    base = {e.split("=", 1)[0]: e for e in img["cfg"].get("env", [])}
    for e in c["cfg"].get("env", []):
        base[e.split("=", 1)[0]] = e
    return list(base.values())


# ── networks / DNS / reachability ───────────────────────────────────────────

def nets_of(c: dict) -> dict:
    return c["cfg"].get("networks") or {}


def is_user_net(name: str) -> bool:
    return name not in DEFAULT_NETS


def resolve_host(state: dict, src: dict, host: str):
    """What a name or address means from inside `src`: ('container', dst) | ('external', ip, spec) | None.
    Order follows the resolver: loopback, embedded DNS (user-defined networks), --link, /etc/hosts (--add-host), the
    DNS servers the container really uses (--dns, else the host's), then literal IPs."""
    if host in ("localhost", "127.0.0.1"):
        return ("container", src)
    d = resolve_name(state, src, host)
    if d is not None:
        return ("container", d)
    for ln in src["cfg"].get("links") or []:
        tgt, _, alias = ln.partition(":")
        if host in (alias or tgt):
            t = find_container(state, tgt)
            if t is not None:
                return ("container", t)
    ip = None
    for eh in src["cfg"].get("extra_hosts") or []:
        hn, _, addr = eh.partition(":")
        if hn == host:
            ip = addr
    r = rt(state)
    if ip is None:
        servers = list(src["cfg"].get("dns") or []) or list(r.get("daemon", {}).get("applied", {}).get("dns", []) or []) or [r.get("host_dns", "10.116.0.3")]
        zones = r.get("dns_zones", {})
        for srv in servers:
            if host in (zones.get(srv) or {}):
                ip = zones[srv][host]
                break
    if ip is None and re.fullmatch(r"\d+\.\d+\.\d+\.\d+", host):
        ip = host
    if ip is None:
        return None
    for d in state.get("containers", []):
        if d.get("nets_ip") and ip in d["nets_ip"].values() and shared_net(src, d):
            return ("container", d)
    spec = (r.get("external_hosts") or {}).get(ip)
    if spec is not None:
        return ("external", ip, spec)
    return ("external", ip, None)


def resolve_name(state: dict, src: dict, name: str) -> dict | None:
    """The container a name resolves to from `src`, or None. User-defined networks give name+alias DNS between
    members; the default bridge does not (docs.docker.com/engine/network/drivers/bridge)."""
    for net in nets_of(src):
        if not is_user_net(net):
            continue
        for d in state.get("containers", []):
            if net in nets_of(d) and (d["shortName"] == name or name in (nets_of(d)[net].get("aliases") or [])):
                return d
    return None


def shared_net(a: dict, b: dict) -> bool:
    for net in nets_of(a):
        if net in nets_of(b):
            return True
    return False


def listen_ports(state: dict, c: dict) -> list[int]:
    return list(c.get("rtst", {}).get("listen") or [])


def is_ready(state: dict, c: dict) -> bool:
    return c["state"] == "running" and rt(state).get("clock", 0) >= c["rtst"].get("ready_at", 0)


def http_get(state: dict, dst: dict, port: int, path: str) -> tuple[int, str]:
    spec = c_app(state, dst) or {}
    hp = spec.get("health_path", "/")
    if path in (hp, "/", "") or path.rstrip("/") == hp.rstrip("/"):
        return 200, spec.get("banner") or '{"status":"ok"}'
    return 404, "404 page not found"


def c_app(state: dict, c: dict) -> dict | None:
    return c.get("rtst", {}).get("app")


def probe(state: dict, src: dict | None, host: str, port: int, path: str = "/") -> tuple[str, int, str]:
    """('ok'|'dns'|'refused'|'empty', http status, body). src None means the host itself (localhost / published)."""
    if src is None:
        external = host in ("10.116.0.2", "lab-docker-01")
        if host not in ("localhost", "127.0.0.1", "0.0.0.0") and not external:
            return "dns", 0, ""
        for c in state.get("containers", []):
            if c["state"] != "running":
                continue
            for p in c["cfg"].get("ports", []):
                if int(p["host"]) == port:
                    if external and p.get("ip", "0.0.0.0") not in ("0.0.0.0", "10.116.0.2"):
                        return "refused", 0, ""
                    nets = list(nets_of(c))
                    if nets and all((find_network(state, n) or {}).get("internal") for n in nets):
                        return "refused", 0, ""
                    if c["rtst"].get("paused"):
                        return "timeout", 0, ""
                    if not is_ready(state, c) or int(p["container"]) not in listen_ports(state, c):
                        return "empty", 0, ""
                    st, body = http_get(state, c, int(p["container"]), path)
                    return "ok", st, body
        hs = rt(state).get("host_ports", {}).get(str(port))
        if hs and (not external or hs.get("external", True)):
            return "ok", 200, hs.get("banner", "")
        return "refused", 0, ""
    if ("none" in nets_of(src) or src["cfg"].get("networks") == {}) and host not in ("localhost", "127.0.0.1"):
        return "dns", 0, ""
    res = resolve_host(state, src, host)
    if res is None:
        return "dns", 0, ""
    if res[0] == "external":
        spec = res[2]
        if all((find_network(state, n) or {}).get("internal") for n in nets_of(src)) and nets_of(src):
            return "timeout", 0, ""
        if spec is None:
            return "timeout", 0, ""
        sports = spec.get("ports") or {}
        if str(port) not in {str(k) for k in sports}:
            return "refused", 0, ""
        banner = (sports.get(str(port)) or sports.get(port) or {}) if isinstance(sports, dict) else {}
        return "ok", 200, (banner.get("banner") if isinstance(banner, dict) else "") or spec.get("banner", "ok")
    dst = res[1]
    if dst is not src and not shared_net(src, dst) and dst["cfg"].get("netns_of") != src["shortName"]:
        # reachable only through a published port on the host gateway; the model keeps containers on separate networks apart
        return "timeout", 0, ""
    if dst["rtst"].get("paused"):
        return "timeout", 0, ""
    if not is_ready(state, dst) or port not in listen_ports(state, dst):
        return "refused", 0, ""
    st, body = http_get(state, dst, port, path)
    return "ok", st, body


def assign_ip(state: dict, net_name: str) -> str:
    net = find_network(state, net_name)
    base = (net or {}).get("subnet", "172.17.0.0/16").split("/")[0].rsplit(".", 2)[0]
    used = {d.get("nets_ip", {}).get(net_name) for d in state.get("containers", [])}
    for i in range(2, 250):
        ip = f"{base}.0.{i}" if base.count(".") == 1 else f"{base}.{i}"
        if ip not in used:
            return ip
    return f"{base}.250"


# ── host ports ──────────────────────────────────────────────────────────────

def host_port_owner(state: dict, port: int, proto: str = "tcp", ignore: str = "") -> str | None:
    for c in state.get("containers", []):
        if c["shortName"] == ignore or c["state"] not in ("running", "restarting"):
            continue
        for p in c["cfg"].get("ports", []):
            if int(p["host"]) == port and p.get("protocol", "tcp") == proto:
                return f"container {c['shortName']}"
    hs = rt(state).get("host_ports", {}).get(str(port))
    if hs:
        return f"host process {hs['process']}"
    return None


# ── process model: what happens when a container starts ─────────────────────

def argv_for(state: dict, c: dict) -> list[str]:
    cfg = c["cfg"]
    img = find_image_by_id(state, cfg["image_id"]) or {"cfg": {}}
    ic = img.get("cfg", {})
    ep = cfg["entrypoint"] if cfg.get("entrypoint_set") else ic.get("entrypoint")
    if cfg.get("cmd") is not None:
        cmd = cfg["cmd"]
    elif cfg.get("entrypoint_set"):
        cmd = []  # --entrypoint resets the image CMD
    else:
        cmd = ic.get("cmd")
    shell_ep = ic.get("entrypoint_shell") and not cfg.get("entrypoint_set")
    shell_cmd = ic.get("cmd_shell") and cfg.get("cmd") is None and not cfg.get("entrypoint_set")
    if shell_ep and ep:
        return ["/bin/sh", "-c", " ".join(ep)]
    if shell_cmd and cmd and not ep:
        return ["/bin/sh", "-c", " ".join(cmd)]
    return list(ep or []) + list(cmd or [])


def _which(img: dict, c: dict, name: str) -> bool:
    bins = [*(img.get("bins") or []), *c["cfg"].get("extra_bins", [])]
    return name in bins or (name in ("apt", "dpkg") and "apt-get" in bins)  # they come as one on Debian images


def _script_program(state: dict, c: dict, node: dict, cwd: str) -> list[str] | None:
    """A shell script's real command is its last `exec ...` / interpreter line."""
    body = (node.get("content") or "").splitlines()
    for line in reversed([ln.strip() for ln in body if ln.strip() and not ln.strip().startswith("#")]):
        line = re.sub(r"^exec\s+", "", line)
        try:
            return shlex.split(line)
        except ValueError:
            return None
    return None


def run_program(state: dict, c: dict, argv: list[str], depth: int = 0) -> dict:
    """Decide the process outcome. Returns {kind: running|exit, code, log, app, listen, oom}."""
    img = find_image_by_id(state, c["cfg"]["image_id"]) or {"bins": [], "fs": {}}
    cwd = c["cfg"].get("workdir") or (img.get("cfg") or {}).get("workdir") or "/"
    uid, gid, uerr = resolve_user(state, c)
    if uerr:
        return {"kind": "exit", "code": 126, "log": [], "error": uerr, "stage": "create"}
    if not argv:
        return {"kind": "exit", "code": 0, "log": [], "app": None}
    prog = argv[0]
    if (img.get("platform") or "linux/amd64") != "linux/amd64":
        return {"kind": "exit", "code": 255, "log": [f"exec {prog if '/' in prog else '/usr/local/bin/' + prog}: exec format error"], "app": None}
    # 1. resolve the executable
    if prog.rsplit("/", 1)[-1] == "docker-entrypoint.sh" and img.get("app"):
        rest = argv[1:]
        defaults = {(img.get("cfg", {}).get("cmd") or [""])[0], "nginx", "redis-server", "postgres", "mysqld", "mariadbd", "mongod", "httpd-foreground", "node", "python"}
        if rest and rest[0] not in defaults and not rest[0].startswith("-"):
            return run_program(state, c, rest, depth + 1)  # the official entrypoints end with exec "$@"
        return _app_outcome(state, c, img.get("app"), uid, gid, cwd)  # the official images' own entrypoint script
    if prog.rsplit("/", 1)[-1] == "docker-entrypoint.sh" and not img.get("app") and len(argv) > 1 and depth < 4:
        return run_program(state, c, argv[1:], depth + 1)  # exec "$@"
    if prog.startswith(("/bin/", "/usr/bin/", "/usr/local/bin/", "/sbin/", "/usr/sbin/")) and fs_get(state, c, prog, cwd)[0] is None \
            and _which(img, c, posixpath.basename(prog)):
        prog = posixpath.basename(prog)
        argv = [prog] + list(argv[1:])
    if "/" in prog:
        node, _, _, _ = fs_get(state, c, prog, cwd)
        if node is None:
            return {"kind": "exit", "code": 127, "log": [], "stage": "create",
                    "error": f'exec: "{prog}": stat {_norm(prog, cwd)}: no such file or directory'}
        if node.get("dir") or not can_access(node, uid, gid, "x"):
            return {"kind": "exit", "code": 126, "log": [], "stage": "create",
                    "error": f'exec: "{prog}": permission denied'}
        if prog.endswith(".sh") or node.get("content", "").startswith("#!"):
            if depth < 3:
                inner = _script_program(state, c, node, cwd)
                if inner:
                    return run_program(state, c, inner, depth + 1)
            return {"kind": "exit", "code": 0, "log": [], "app": None}
        if node.get("dynamic") and img.get("musl"):
            return {"kind": "exit", "code": 255, "log": [f"exec {prog}: no such file or directory"], "app": None}
        spec = node.get("app") or img.get("app")
        return _app_outcome(state, c, spec, uid, gid, cwd)
    if not _which(img, c, prog):
        return {"kind": "exit", "code": 127, "log": [], "stage": "create",
                "error": f'exec: "{prog}": executable file not found in $PATH'}
    # 2. interpreters with a script
    if prog in ("python", "python3", "node"):
        script = next((a for a in argv[1:] if not a.startswith("-")), None)
        if script is None:
            return {"kind": "exit", "code": 0, "log": [], "app": None}
        node, _, _, _ = fs_get(state, c, script, cwd)
        if node is None or node.get("dir"):
            full = _norm(script, cwd)
            msg = (f"python: can't open file '{full}': [Errno 2] No such file or directory" if prog != "node" else
                   f"node:internal/modules/cjs/loader:1228\n  Error: Cannot find module '{full}'")
            return {"kind": "exit", "code": 2 if prog != "node" else 1, "log": [msg]}
        spec = node.get("app") or img.get("app")
        return _app_outcome(state, c, spec, uid, gid, cwd)
    if prog in ("sh", "bash", "ash"):
        if len(argv) >= 3 and argv[1] == "-c":
            return _shell_outcome(state, c, argv[2], uid, gid, cwd)
        return {"kind": "exit", "code": 0, "log": [], "app": None}
    if prog == "sleep":
        n = float(argv[1]) if len(argv) > 1 and re.fullmatch(r"\d+(\.\d+)?", argv[1]) else 0
        return {"kind": "running" if n >= 300 else "exit", "code": 0, "log": [], "app": None, "listen": []}
    if prog == "tail" and "-f" in argv:
        return {"kind": "running", "code": 0, "log": [], "app": None, "listen": []}
    if prog in ("nginx", "redis-server", "postgres", "docker-entrypoint.sh") or img.get("app"):
        return _app_outcome(state, c, img.get("app"), uid, gid, cwd)
    # one-shot commands: run them for real in the exec model
    code, out = exec_command(state, c, argv, uid, gid, cwd)
    return {"kind": "exit", "code": code, "log": out.splitlines() if out else [], "app": None}


def _shell_outcome(state: dict, c: dict, script: str, uid: int, gid: int, cwd: str) -> dict:
    parts = [p.strip() for p in re.split(r"&&|;", script) if p.strip()]
    log: list[str] = []
    for i, part in enumerate(parts):
        words = shlex.split(part) if part else []
        if not words:
            continue
        if words[0] == "exec":
            words = words[1:]
        if words and (words[0] == "sleep" or (words[0] == "tail" and "-f" in words)):
            return run_program(state, c, words)
        if i == len(parts) - 1 and words and words[0] in ("python", "python3", "node", "nginx"):
            return run_program(state, c, words)
        code, out = exec_command(state, c, words, uid, gid, cwd)
        if out:
            log.extend(out.splitlines())
        if code != 0:
            return {"kind": "exit", "code": code, "log": log, "app": None}
    return {"kind": "exit", "code": 0, "log": log, "app": None}


def _app_outcome(state: dict, c: dict, spec: dict | None, uid: int, gid: int, cwd: str) -> dict:
    if not spec:
        return {"kind": "running", "code": 0, "log": ["started"], "app": None, "listen": []}
    env = effective_env(c)
    img = find_image_by_id(state, c["cfg"]["image_id"]) or {"cfg": {"env": []}}
    for e in img.get("cfg", {}).get("env", []):
        k, _, v = e.partition("=")
        env.setdefault(k, v)
    log: list[str] = [f"{spec.get('name', 'app')} starting (uid={uid})"]
    for k in spec.get("needs_env", []):
        if not env.get(k):
            msg = spec.get("env_msg") or f"FATAL: required environment variable {k} is not set"
            return {"kind": "exit", "code": 1, "log": log + msg.splitlines(), "app": spec}
    for cap in spec.get("needs_caps") or []:
        if cap not in effective_caps_of(c):
            return {"kind": "exit", "code": 2, "app": spec, "log": log + [spec.get("caps_msg") or f"RTNETLINK answers: Operation not permitted (this operation needs CAP_{cap})"]}
    any_env = spec.get("any_env") or []
    if any_env and not any(env.get(k) for k in any_env):
        return {"kind": "exit", "code": 1, "app": spec, "log": log + [f"FATAL: none of {', '.join(any_env)} is set: the service cannot find its credential"]}
    for fk in spec.get("file_env") or []:
        if env.get(fk):
            node, _, _, _ = fs_get(state, c, env[fk], cwd)
            if node is None or (node.get("dir") and "content" not in node):
                return {"kind": "exit", "code": 1, "app": spec, "log": log + [f"FATAL: {fk}={env[fk]} but the file cannot be read: no such file or directory"]}
    for k, allowed in (spec.get("env_values") or {}).items():
        if k in env and env[k] not in allowed:
            return {"kind": "exit", "code": 1, "app": spec,
                    "log": log + [f"FATAL: {k}={env[k]!r} is not valid (expected one of {', '.join(allowed)})"]}
    for path in spec.get("reads", []):
        node, _, _, _ = fs_get(state, c, path, cwd)
        if node is None:
            return {"kind": "exit", "code": 1, "app": spec, "log": log + [f"FATAL: cannot open {path}: no such file or directory"]}
    for wdir in spec.get("writes", []):
        node, table, rel, m = fs_get(state, c, wdir, cwd)
        if (m and m.get("ro")) or (c["cfg"].get("read_only") and not m):
            note(state, "ro-fail", c["shortName"])
            return {"kind": "exit", "code": 1, "app": spec,
                    "log": log + [f"OSError: [Errno 30] Read-only file system: '{wdir}/{spec.get('write_file', 'app.db')}'"]}
        if node is None:
            # the directory must exist; the first named-volume mount is populated from the image, a bind creates it
            return {"kind": "exit", "code": 1, "app": spec,
                    "log": log + [f"FileNotFoundError: [Errno 2] No such file or directory: '{wdir}'"]}
        if not can_access(node, uid, gid, "w"):
            return {"kind": "exit", "code": 1, "app": spec,
                    "log": log + [f"PermissionError: [Errno 13] Permission denied: '{wdir}/{spec.get('write_file', 'app.db')}'"]}
        wf = spec.get("write_file")
        if wf:
            path = posixpath.join(wdir, wf)
            fnode, ftable, frel, _ = fs_get(state, c, path, cwd)
            if fnode is not None and not can_access(fnode, uid, gid, "w"):
                return {"kind": "exit", "code": 1, "app": spec,
                        "log": log + [f"PermissionError: [Errno 13] Permission denied: '{path}'"]}
            if fnode is None:
                ftable[frel] = fnode = {"dir": False, "mode": "0644", "uid": uid, "gid": gid, "content": ""}
            if spec.get("append_on_boot"):
                fnode["content"] = (fnode.get("content") or "") + f"\nboot at t={rt(state).get('clock', 0)}"
                fnode["size"] = len(fnode["content"])
    for tw in ([spec["tmp_write"]] if spec.get("tmp_write") else []) + list(spec.get("tmp_writes") or []):
        if c["cfg"].get("read_only"):
            node_, table_, rel_, mnt_ = fs_get(state, c, tw, cwd)
            if mnt_ is None or mnt_.get("ro"):
                note(state, "ro-fail", c["shortName"])
                return {"kind": "exit", "code": 1, "app": spec,
                        "log": log + [f"OSError: [Errno 30] Read-only file system: '{tw}'"]}
    for dep in spec.get("connects", []):
        host = env.get(dep.get("env", ""), dep["host"]) if dep.get("env") else dep["host"]
        res, _, _ = probe(state, c, host, int(dep["port"]))
        if res == "timeout":
            return {"kind": "exit", "code": 1, "app": spec,
                    "log": log + [f"ERROR: connection to \"{host}\":{dep['port']} timed out (no route between this container's network and the target)"]}
        if res == "dns":
            return {"kind": "exit", "code": 1, "app": spec,
                    "log": log + [f"ERROR: could not translate host name \"{host}\" to address: Name or service not known"]}
        if res == "refused":
            return {"kind": "exit", "code": 1, "app": spec,
                    "log": log + [f"ERROR: connection to server at \"{host}\", port {dep['port']} failed: Connection refused",
                                  "       Is the server running and accepting TCP/IP connections?"]}
    limit = c["cfg"].get("memory_mb") or 0
    if limit and limit < spec.get("mem_mb", 0):
        return {"kind": "exit", "code": 137, "oom": True, "app": spec,
                "log": log + [f"loading working set ({spec['mem_mb']} MiB)..."]}
    port = spec.get("listen") or []
    if spec.get("port_env"):
        pv = env.get(spec["port_env"])
        port = [int(pv)] if pv and pv.isdigit() else port
    log.append("listening on " + ", ".join(f":{p}" for p in port) if port else "ready")
    return {"kind": "running", "code": 0, "log": log, "app": spec, "listen": [int(p) for p in port]}


# ── exec model: the commands a learner can run inside a container ───────────

def _mode_apply(node: dict, spec: str) -> bool:
    cur = int(node["mode"][-3:], 8)
    if re.fullmatch(r"[0-7]{3,4}", spec):
        node["mode"] = f"{int(spec, 8):04o}"
        return True
    m = re.fullmatch(r"([ugoa]*)([+-])([rwx]+)", spec)
    if not m:
        return False
    who, op, perms = m.groups()
    who = who or "a"
    bits = 0
    for p in perms:
        v = {"r": 4, "w": 2, "x": 1}[p]
        for w in "ugo" if "a" in who else who:
            bits |= v << {"u": 6, "g": 3, "o": 0}[w]
    cur = cur | bits if op == "+" else cur & ~bits
    node["mode"] = f"{cur:04o}"
    return True


def _lookup_owner(state: dict, c: dict, spec: str):
    img = find_image_by_id(state, c["cfg"]["image_id"]) or {"users": {}}
    users = img.get("users") or {}
    u, _, g = spec.partition(":")
    def conv(x):
        if x == "":
            return None
        if x.isdigit():
            return int(x)
        return users.get(x)
    uid, gid = conv(u), conv(g) if g else None
    if (u and uid is None) or (g and gid is None):
        return None
    return uid, gid


def _ls_line(name: str, node: dict, numeric: bool) -> str:
    mode = int(node["mode"][-3:], 8)
    rwx = "".join(("r" if mode & b else "-") + ("w" if mode & (b >> 1) else "-") + ("x" if mode & (b >> 2) else "-")
                  for b in (0o400, 0o040, 0o004))
    owner = f"{node['uid']} {node['gid']}" if numeric else f"{'root' if node['uid'] == 0 else node['uid']} {'root' if node['gid'] == 0 else node['gid']}"
    return f"{'d' if node.get('dir') else '-'}{rwx}    1 {owner}   {node.get('size', 4096 if node.get('dir') else 0):>6} Oct  9 12:00 {name}"


def _children(table: dict, rel: str) -> list[str]:
    pref = rel.rstrip("/") + "/"
    return sorted({p[len(pref):].split("/")[0] for p in table if p.startswith(pref) and p != rel and p[len(pref):]})


def exec_command(state: dict, c: dict, argv: list[str], uid: int, gid: int, cwd: str) -> tuple[int, str]:
    """Run one command inside the container. Unknown commands fail the way a missing binary does."""
    if not argv:
        return 0, ""
    img = find_image_by_id(state, c["cfg"]["image_id"]) or {"bins": [], "fs": {}}
    prog, args = argv[0], argv[1:]
    if prog.startswith("/") and posixpath.basename(prog) in list(img.get("bins") or []) + list(c["cfg"].get("extra_bins", [])):
        prog = posixpath.basename(prog)
    elif prog.startswith(("/", "./")) or "/" in prog:
        node, _, _, _ = fs_get(state, c, prog, cwd)
        if node is None:
            return 127, f'OCI runtime exec failed: exec failed: unable to start container process: exec: "{prog}": stat {_norm(prog, cwd)}: no such file or directory: unknown'
        if node.get("dir") or not can_access(node, uid, gid, "x"):
            return 126, f'OCI runtime exec failed: exec failed: unable to start container process: exec: "{prog}": permission denied: unknown'
        if img.get("platform", "linux/amd64") != "linux/amd64" and not (node.get("content") or "").startswith("#!"):
            return 255, f"exec {prog}: exec format error"
        return 0, ""
    if prog in ("sh", "bash", "ash") and len(args) >= 2 and args[0] == "-c":
        if not _which(img, c, prog):
            return 127, f'OCI runtime exec failed: exec failed: unable to start container process: exec: "{prog}": executable file not found in $PATH: unknown'
        return _exec_script(state, c, args[1], uid, gid, cwd)
    if not _which(img, c, prog):
        return 127, f'OCI runtime exec failed: exec failed: unable to start container process: exec: "{prog}": executable file not found in $PATH: unknown'
    if img.get("platform", "linux/amd64") != "linux/amd64":
        return 255, f"exec /bin/{prog}: exec format error"
    env = _container_env(state, c, uid)
    users = img.get("users") or {}
    uname = "root" if uid == 0 else next((n for n, u in users.items() if u == uid), "unknown")
    if prog in ("env", "printenv"):
        names = [a for a in args if not a.startswith("-")]
        if prog == "printenv" and names:
            return (0, env[names[0]]) if names[0] in env else (1, "")
        return 0, "\n".join(env_list(state, c) + [f"HOSTNAME={env['HOSTNAME']}", f"HOME={env['HOME']}"])
    if prog == "id":
        if "-u" in args:
            return 0, str(uid)
        if "-g" in args:
            return 0, str(gid)
        if "-un" in args or "-nu" in args:
            return 0, uname
        return 0, f"uid={uid}({uname}) gid={gid}({uname if uid else 'root'})" + (" groups=0(root)" if uid == 0 else "")
    if prog == "whoami":
        return 0, uname
    if prog == "pwd":
        return 0, cwd
    if prog == "hostname":
        return 0, env["HOSTNAME"]
    if prog == "sleep":
        return 0, ""
    if prog in ("true", "false"):
        return (0 if prog == "true" else 1), ""
    if prog == "echo":
        return 0, " ".join(a for a in args if a not in ("-n", "-e"))
    if prog == "date":
        t = BASE_EPOCH + rt(state).get("clock", 0)
        import time
        return 0, time.strftime("%a %b %d %H:%M:%S UTC %Y", time.gmtime(t))
    if prog == "uname":
        return 0, "Linux" if "-a" not in args else f"Linux {env['HOSTNAME']} 6.1.0-21-amd64 #1 SMP PREEMPT_DYNAMIC x86_64 GNU/Linux"
    if prog == "ps":
        run = c["state"] == "running"
        return 0, "PID   USER     TIME  COMMAND\n    1 " + ("root" if uid == 0 else str(uid)) + "      0:00 " + " ".join(argv_for(state, c)) if run else "PID   USER     TIME  COMMAND"
    if prog == "df":
        return 0, "Filesystem                Size      Used Available Use% Mounted on\noverlay                  49.0G      9.8G     39.2G  20% /"
    if prog == "ulimit":
        return _script_stage_ret(_script_stage(state, c, "ulimit " + " ".join(args), uid, gid, cwd, env, None))
    if prog in ("nc", "ncat", "telnet"):
        hp = [a for a in args if not a.startswith("-")]
        if len(hp) < 2:
            return 1, "nc: missing host or port"
        res, _, _ = probe(state, c, hp[0], int(hp[1]) if hp[1].isdigit() else 0)
        if res == "dns":
            return 1, f"nc: bad address '{hp[0]}'"
        return (0, f"{hp[0]} ({hp[0]}:{hp[1]}) open") if res == "ok" else (1, f"nc: {hp[0]} ({hp[0]}:{hp[1]}): Connection {'timed out' if res == 'timeout' else 'refused'}")
    from . import docker_shell as _sh
    if prog in ("grep", "egrep", "head", "tail", "wc", "sort", "uniq", "cut", "awk", "sed", "tr", "tee") and prog in _sh.FILTERS:
        text, code = _run_filter(state, c, prog, args, [], uid, gid, cwd)
        return code, text
    if prog in ("cat", "ls", "touch", "mkdir", "rm", "chown", "chmod", "cp", "mv", "tar", "stat", "ln"):
        for a in args:
            if not a.startswith("-") and prog in ("cat", "head", "tail"):
                vf = container_file_text(state, c, a, uid, gid)
                if vf is not None and fs_get(state, c, a, cwd)[0] is None:
                    if prog == "cat":
                        return 0, vf.rstrip("\n")
                    lines = vf.rstrip("\n").splitlines()
                    return 0, "\n".join(lines[:10] if prog == "head" else lines[-10:])
        return _file_cmd(state, c, prog, args, uid, gid, cwd)
    if prog in ("curl", "wget"):
        return _http_cmd(state, c, prog, args)
    if prog in ("nslookup", "getent", "dig", "host"):
        names = [a for a in args if not a.startswith("-") and a not in ("hosts", "ahosts", "ahostsv4")]
        if not names:
            return 1, f"{prog}: missing host"
        res = resolve_host(state, c, names[0]) if names[0] != c["shortName"] else ("container", c)
        if res is None:
            if prog == "nslookup":
                return 1, f"Server:\t\t127.0.0.11\nAddress:\t127.0.0.11:53\n\n** server can't find {names[0]}: NXDOMAIN"
            return (2, "") if prog == "getent" else (1, f"{prog}: couldn't resolve {names[0]}")
        ip = _ip_in_shared(c, res[1]) if res[0] == "container" else res[1]
        if prog == "nslookup":
            return 0, f"Server:\t\t127.0.0.11\nAddress:\t127.0.0.11:53\n\nNon-authoritative answer:\nName:\t{names[0]}\nAddress: {ip}"
        return 0, f"{ip}  {names[0]}" if prog == "getent" else ip
    if prog == "ping":
        names = [a for a in args if not a.startswith("-") and not a.isdigit()]
        if not names:
            return 1, "ping: usage error: Destination address required"
        res = resolve_host(state, c, names[0])
        if res is None:
            return 1, f"ping: bad address '{names[0]}'"
        if res[0] == "container":
            d = res[1]
            if d["state"] != "running" or d["rtst"].get("paused") or (d is not c and not shared_net(c, d)):
                return 1, f"PING {names[0]} ({_ip_in_shared(c, d)}): 56 data bytes\n\n--- {names[0]} ping statistics ---\n1 packets transmitted, 0 packets received, 100% packet loss"
            return 0, f"PING {names[0]} ({_ip_in_shared(c, d)}): 56 data bytes\n64 bytes from {_ip_in_shared(c, d)}: seq=0 ttl=64 time=0.1 ms"
        spec = res[2]
        if spec is None:
            return 1, f"PING {names[0]} ({res[1]}): 56 data bytes\n\n--- {names[0]} ping statistics ---\n1 packets transmitted, 0 packets received, 100% packet loss"
        return 0, f"PING {names[0]} ({res[1]}): 56 data bytes\n64 bytes from {res[1]}: seq=0 ttl=63 time=1.2 ms"
    if prog in container_pkgs.PROGRAMS:
        layer = c["cfg"].setdefault("pkgs", {"lists": bool(img.get("apt_lists"))})  # this container's writable layer
        code, text, new, gone = container_pkgs.run(layer, prog, args, root=uid == 0, readonly=_ro_rootfs(c, None))
        bins = c["cfg"].setdefault("extra_bins", [])
        bins += [b for b in new if b not in bins]
        bins[:] = [b for b in bins if b not in gone]
        return code, text
    if prog in ("redis-cli", "pg_isready", "psql", "npm", "python", "python3", "node",
                "nginx", "postgres", "redis-server"):
        if prog == "redis-cli":
            ok = c["state"] == "running" and 6379 in listen_ports(state, c)
            return (0, "PONG") if ok and (not args or args[0].lower() == "ping") else (1, "Could not connect to Redis at 127.0.0.1:6379: Connection refused")
        if prog == "pg_isready":
            ok = c["state"] == "running" and 5432 in listen_ports(state, c) and is_ready(state, c)
            return (0, "/var/run/postgresql:5432 - accepting connections") if ok else (2, "/var/run/postgresql:5432 - no response")
        return 1, f"{prog}: this lab environment does not run {prog} inside containers"
    return 1, f"{prog}: command is not modelled in this lab environment"


CAP_BITS = {"CHOWN": 0, "DAC_OVERRIDE": 1, "DAC_READ_SEARCH": 2, "FOWNER": 3, "FSETID": 4, "KILL": 5, "SETGID": 6, "SETUID": 7, "SETPCAP": 8,
            "LINUX_IMMUTABLE": 9, "NET_BIND_SERVICE": 10, "NET_BROADCAST": 11, "NET_ADMIN": 12, "NET_RAW": 13, "IPC_LOCK": 14, "IPC_OWNER": 15,
            "SYS_MODULE": 16, "SYS_RAWIO": 17, "SYS_CHROOT": 18, "SYS_PTRACE": 19, "SYS_PACCT": 20, "SYS_ADMIN": 21, "SYS_BOOT": 22, "SYS_NICE": 23,
            "SYS_RESOURCE": 24, "SYS_TIME": 25, "SYS_TTY_CONFIG": 26, "MKNOD": 27, "LEASE": 28, "AUDIT_WRITE": 29, "AUDIT_CONTROL": 30, "SETFCAP": 31,
            "MAC_OVERRIDE": 32, "MAC_ADMIN": 33, "SYSLOG": 34, "WAKE_ALARM": 35, "BLOCK_SUSPEND": 36, "AUDIT_READ": 37, "PERFMON": 38, "BPF": 39,
            "CHECKPOINT_RESTORE": 40}


def effective_caps_of(c: dict) -> set[str]:
    cfg = c["cfg"]
    if cfg.get("privileged"):
        return set(CAP_BITS)
    caps = {"CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "SETGID", "SETPCAP", "SETUID", "NET_BIND_SERVICE", "NET_RAW", "SYS_CHROOT", "MKNOD", "AUDIT_WRITE", "SETFCAP"}
    drop, add = set(cfg.get("cap_drop") or []), set(cfg.get("cap_add") or [])
    if "ALL" in drop:
        caps = set()
    caps -= drop
    if "ALL" in add:
        return set(CAP_BITS)
    return caps | add


def proc_status(state: dict, c: dict, uid: int, gid: int) -> str:
    caps = effective_caps_of(c)
    mask = 0
    for n in caps:
        mask |= 1 << CAP_BITS[n]
    full = 0
    for b in CAP_BITS.values():
        full |= 1 << b
    nnp = any(x.startswith("no-new-privileges") and not x.endswith("=false") and not x.endswith(":false") for x in (c["cfg"].get("security_opt") or []))
    return (f"Name:\t{(argv_for(state, c) or ['init'])[0].rsplit('/', 1)[-1][:15]}\nState:\tS (sleeping)\nPid:\t1\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\nGid:\t{gid}\t{gid}\t{gid}\t{gid}\n"
            f"CapInh:\t{mask:016x}\nCapPrm:\t{mask:016x}\nCapEff:\t{mask:016x}\nCapBnd:\t{mask:016x}\nCapAmb:\t0000000000000000\n"
            f"NoNewPrivs:\t{1 if nnp else 0}\nSeccomp:\t{0 if c['cfg'].get('privileged') or any('seccomp=unconfined' in x for x in c['cfg'].get('security_opt') or []) else 2}\n")


def cgroup_file(state: dict, c: dict, path: str) -> str | None:
    cfg = c["cfg"]
    if path == "/sys/fs/cgroup/memory.max":
        return str(int(cfg["memory_mb"] * 1048576)) + "\n" if cfg.get("memory_mb") else "max\n"
    if path == "/sys/fs/cgroup/memory.swap.max":
        if not cfg.get("memory_mb"):
            return "max\n"
        sw = cfg.get("swap_mb")
        total = cfg["memory_mb"] * 2 if sw is None else (None if sw == -1 else sw)
        return "max\n" if total is None else str(int((total - cfg["memory_mb"]) * 1048576)) + "\n"
    if path == "/sys/fs/cgroup/memory.current":
        return str(int(float((c["rtst"].get("app") or {}).get("mem_mb", 10)) * 1048576)) + "\n"
    if path == "/sys/fs/cgroup/cpu.max":
        cp = float(cfg.get("cpus") or 0)
        return f"{int(cp * 100000)} 100000\n" if cp else "max 100000\n"
    if path == "/sys/fs/cgroup/pids.max":
        return str(cfg["pids_limit"]) + "\n" if cfg.get("pids_limit") else "max\n"
    if path == "/sys/fs/cgroup/cpu.stat":
        thr = 12 if c["rtst"].get("cpu_throttled") else 0
        return f"usage_usec 1840211\nnr_periods 1200\nnr_throttled {thr * 40}\nthrottled_usec {thr * 40000}\n"
    return None


def container_file_text(state: dict, c: dict, path: str, uid: int, gid: int) -> str | None:
    p = _norm(path, "/")
    if p == "/proc/1/status" or p == "/proc/self/status":
        return proc_status(state, c, uid, gid)
    if p == "/proc/1/cmdline":
        return "\x00".join(argv_for(state, c)) + "\n"
    cg = cgroup_file(state, c, p)
    if cg is not None:
        return cg
    return virtual_file(state, c, p)


def _ro_rootfs(c: dict, mnt: Any) -> bool:
    return bool(c["cfg"].get("read_only")) and mnt is None


_SH_BUILTINS = ("echo", "true", "false", "exit", "cd", "export", "test", "[", "ulimit", "umask", "set", "unset", "type", "command", ":", "printf")


def _container_env(state: dict, c: dict, uid: int) -> dict:
    env = {e.split("=", 1)[0]: e.split("=", 1)[1] if "=" in e else "" for e in env_list(state, c)}
    env.setdefault("HOSTNAME", c["cfg"].get("hostname") or c["id"])
    env.setdefault("HOME", "/root" if uid == 0 else "/")
    return env


def _script_stage(state: dict, c: dict, stage: str, uid: int, gid: int, cwd: str, env: dict, stdin: list[str] | None) -> tuple[int, str]:
    from . import docker_shell as sh
    img = find_image_by_id(state, c["cfg"]["image_id"]) or {"bins": [], "fs": {}}

    def sub(m: re.Match) -> str:
        name = m.group(1) or m.group(2)
        return env.get(name, "")
    if "'" not in stage:
        stage = re.sub(r"\$\{(\w+)\}|\$(\w+)", sub, stage)
    else:
        parts = re.split(r"('[^']*')", stage)
        stage = "".join(p if p.startswith("'") else re.sub(r"\$\{(\w+)\}|\$(\w+)", sub, p) for p in parts)
    try:
        toks = sh._tokenize(stage)
    except ValueError:
        return 2, "sh: 1: Syntax error: Unterminated quoted string"
    words: list[str] = []
    redirect = None
    drop_err = False
    i = 0
    while i < len(toks):
        t, q = toks[i]
        if not q and sh._REDIR.match(t):
            tgt = toks[i + 1][0] if i + 1 < len(toks) else ""
            if t.startswith("2>&") or re.match(r"^\d*>&\d+$", t):
                i += 1
                continue
            if t.startswith("2>"):
                drop_err = tgt == "/dev/null"
            elif t != "<":
                redirect = (tgt, ">>" in t)
            i += 2
            continue
        words.append(t)
        i += 1
    if not words:
        return 0, ""
    # `VAR=value cmd`
    while words and re.fullmatch(r"[A-Za-z_]\w*=.*", words[0]):
        k, _, v = words.pop(0).partition("=")
        env[k] = v
    if not words:
        return 0, ""
    prog, args = words[0], words[1:]
    if prog == "exec":
        words = words[1:]
        prog, args = (words[0], words[1:]) if words else ("true", [])
    code, text = 0, ""
    if prog in ("true", ":"):
        pass
    elif prog == "false":
        code = 1
    elif prog == "exit":
        code = int(args[0]) if args and args[0].isdigit() else 0
    elif prog in ("cd", "export", "set", "umask", "unset"):
        for a in args:
            if prog == "export" and "=" in a:
                k, _, v = a.partition("=")
                env[k] = v
    elif prog == "echo":
        text = " ".join(a for a in args if a not in ("-n", "-e"))
    elif prog == "ulimit":
        ul = {u["Name"]: u for u in c["cfg"].get("ulimits") or []}
        flag = args[0] if args else "-f"
        name = {"-n": "nofile", "-u": "nproc", "-c": "core", "-s": "stack"}.get(flag)
        if name and name in ul:
            text = str(ul[name]["Hard"] if "-H" in args else ul[name]["Soft"])
        else:
            text = {"nofile": "1048576", "nproc": "unlimited", "core": "unlimited", "stack": "8192"}.get(name or "", "unlimited")
    elif prog in ("test", "["):
        a = [x for x in args if x != "]"]
        ok = False
        if len(a) == 2 and a[0] in ("-f", "-e", "-d", "-x", "-s"):
            node, _, _, _ = fs_get(state, c, a[1], cwd)
            if a[0] == "-x":
                ok = bool(node) and not node.get("dir") and int(node["mode"][-3:], 8) & 0o111 != 0
            elif a[0] == "-d":
                ok = bool(node) and bool(node.get("dir"))
            else:
                ok = node is not None or container_file_text(state, c, a[1], uid, gid) is not None
        elif len(a) == 3 and a[1] in ("=", "=="):
            ok = a[0] == a[2]
        elif len(a) == 3 and a[1] == "!=":
            ok = a[0] != a[2]
        elif len(a) == 2 and a[0] == "-z":
            ok = a[1] == ""
        elif len(a) == 2 and a[0] == "-n":
            ok = a[1] != ""
        code = 0 if ok else 1
    elif prog in sh.FILTERS and _which(img, c, prog.replace("egrep", "grep")):
        text, code = _run_filter(state, c, prog, args, stdin, uid, gid, cwd)
    elif prog in ("sh", "bash", "ash") and len(args) >= 2 and args[0] == "-c" and _which(img, c, prog):
        code, text = _exec_script(state, c, args[1], uid, gid, cwd)
    else:
        code, text = exec_command(state, c, [prog] + args, uid, gid, cwd)
        if code == 127 and text.startswith("OCI runtime exec failed"):
            text = f"sh: 1: {prog}: not found"
    if drop_err and code != 0:
        text = ""
    if redirect is not None:
        path, append = redirect
        if path == "/dev/null":
            return code, ""
        node, table, rel_, mnt = fs_get(state, c, path, cwd)
        parent, _, _, pm = fs_get(state, c, posixpath.dirname(_norm(path, cwd)) or "/", cwd)
        if _ro_rootfs(c, mnt) or (mnt and mnt.get("ro")):
            return 1, f"sh: 1: cannot create {path}: Read-only file system"
        tgt = node or parent
        if tgt is None:
            return 1, f"sh: 1: cannot create {path}: Directory nonexistent"
        if not can_access(tgt, uid, gid, "w"):
            return 1, f"sh: 1: cannot create {path}: Permission denied"
        if node is None:
            table[rel_] = {"dir": False, "mode": "0644", "uid": uid, "gid": gid, "content": ""}
            node = table[rel_]
        body = text + "\n" if text else ""
        node["content"] = (node.get("content", "") + body) if append else body
        node["size"] = len(node["content"])
        if table is c.get("cow"):
            c["rtst"]["writable_mb"] = c["rtst"].get("writable_mb", 0) + len(body) / 1048576
        return code, ""
    return code, text


def _run_filter(state: dict, c: dict, prog: str, args: list[str], stdin: list[str] | None, uid: int, gid: int, cwd: str) -> tuple[str, int]:
    from . import docker_shell as sh
    from .docker_cli import Out
    shadow = {"rt": {"files": {}, "cwd": cwd, "shell_env": {}}}
    sfiles = shadow["rt"]["files"]
    new_args = []
    for a in args:
        if not a.startswith("-"):
            node, _, _, _ = fs_get(state, c, a, cwd)
            vf = container_file_text(state, c, a, uid, gid)
            if (node is not None and not node.get("dir")) or vf is not None:
                if node is not None and not can_access(node, uid, gid, "r"):
                    return f"{prog}: {a}: Permission denied", 2 if prog == "grep" else 1
                sfiles[sh.fkey(shadow, a)] = {"content": vf if vf is not None else node.get("content", ""), "mode": "0644"}
        new_args.append(a)
    o = Out()
    sh.FILTERS[prog](shadow, new_args, stdin, o, False)
    return "\n".join(o.lines), o.code


def _script_stage_ret(r: tuple[int, str]) -> tuple[int, str]:
    return r


def _ip_in_shared(a: dict, b: dict) -> str:
    for net in nets_of(a):
        if net in nets_of(b):
            return b.get("nets_ip", {}).get(net) or b.get("ipAddress") or "172.17.0.2"
    return b.get("ipAddress") or "172.17.0.2"


def _exec_script(state: dict, c: dict, script: str, uid: int, gid: int, cwd: str) -> tuple[int, str]:
    """`sh -c '...'` inside a container: `&&` `||` `;`, pipes into the standard filters, `$VAR`, redirects."""
    from . import docker_shell as sh
    out: list[str] = []
    code = 0
    env = _container_env(state, c, uid)
    for op, seg in sh._split(script, ("&&", "||", ";")):
        if op == "&&" and code != 0:
            continue
        if op == "||" and code == 0:
            continue
        stages = [s for _, s in sh._split(seg, ("|",))]
        carry: list[str] | None = None
        text = ""
        for idx, st in enumerate(stages):
            code, text = _script_stage(state, c, st, uid, gid, cwd, env, carry)
            carry = text.split("\n") if text else []
        if code == 126 and text.startswith("OCI"):
            pass
        if text:
            out.append(text)
        if code == 127 and text.startswith("sh: "):
            return code, "\n".join(out)
    return code, "\n".join(out)


def _file_cmd(state: dict, c: dict, prog: str, args: list[str], uid: int, gid: int, cwd: str) -> tuple[int, str]:
    flags = [a for a in args if a.startswith("-") and len(a) > 1 and not a[1:].isdigit()]
    rest = [a for a in args if a not in flags]
    recursive = any("R" in f or "r" in f for f in flags) and prog in ("chown", "chmod", "rm")
    if prog == "ls":
        target = rest[0] if rest else cwd
        node, table, rel, m = fs_get(state, c, target, cwd)
        if node is None:
            return 1, f"ls: {target}: No such file or directory"
        if node.get("dir") and not can_access(node, uid, gid, "r"):
            return 1, f"ls: {target}: Permission denied"
        long = any("l" in f for f in flags)
        numeric = any("n" in f for f in flags)
        if not node.get("dir"):
            return 0, _ls_line(target, node, numeric) if long else target
        if m:
            names = _children(table, rel)
        else:
            imgfs = (find_image_by_id(state, c["cfg"]["image_id"]) or {"fs": {}})["fs"]
            names = sorted(set(_children(imgfs, rel)) | set(_children(table, rel)))
        base_abs = _norm(target, cwd)
        if not any("a" in f for f in flags):
            names = [n for n in names if not n.startswith(".")]
        if long:
            lines = [f"total {len(names)}"]
            if any("a" in f for f in flags):
                lines.append(_ls_line(".", node, numeric))
            lines += [_ls_line(n, fs_get(state, c, posixpath.join(base_abs, n), cwd)[0] or node, numeric) for n in names]
            return 0, "\n".join(lines)
        return 0, "  ".join(names)
    if prog == "cat":
        if not rest:
            return 0, ""
        out = []
        for p in rest:
            node, _, _, _ = fs_get(state, c, p, cwd)
            if node is None:
                return 1, f"cat: can't open '{p}': No such file or directory"
            if node.get("dir"):
                return 1, f"cat: read error: Is a directory"
            if not can_access(node, uid, gid, "r"):
                return 1, f"cat: can't open '{p}': Permission denied"
            out.append((node.get("content") or "").rstrip("\n"))
        return 0, "\n".join(out)
    if prog == "tail":
        return 0, ""
    if prog in ("cp", "mv", "ln", "stat", "tar", "head"):
        return _file_cmd2(state, c, prog, args, uid, gid, cwd)
    if prog in ("touch", "mkdir"):
        for p in rest:
            full = _norm(p, cwd)
            node, table, rel, mnt = fs_get(state, c, full, cwd)
            if (mnt and mnt.get("ro")) or _ro_rootfs(c, mnt):
                return 1, f"{prog}: {p}: Read-only file system"
            if node is not None and prog == "mkdir" and "-p" not in flags:
                return 1, f"mkdir: can't create directory '{p}': File exists"
            if node is not None:
                continue
            parent, ptable, prel, _ = fs_get(state, c, posixpath.dirname(full) or "/", cwd)
            if parent is None and "-p" in flags and prog == "mkdir":
                cur = ""
                for seg in [s for s in full.split("/") if s]:
                    cur += "/" + seg
                    n2, t2, r2, _ = fs_get(state, c, cur, cwd)
                    if n2 is None:
                        t2[r2] = {"dir": True, "mode": "0755", "uid": uid, "gid": gid}
                continue
            if parent is None:
                return 1, f"{prog}: {p}: No such file or directory"
            if not can_access(parent, uid, gid, "w"):
                return 1, f"{prog}: can't create {'file' if prog == 'touch' else 'directory'} '{p}': Permission denied"
            table[rel] = {"dir": prog == "mkdir", "mode": "0755" if prog == "mkdir" else "0644", "uid": uid, "gid": gid, "content": ""}
        return 0, ""
    if prog == "rm":
        for p in rest:
            node, table, rel, mnt = fs_get(state, c, p, cwd)
            if node is None:
                if any("f" in f for f in flags):
                    continue
                return 1, f"rm: can't remove '{p}': No such file or directory"
            if (mnt and mnt.get("ro")) or _ro_rootfs(c, mnt):
                return 1, f"rm: can't remove '{p}': Read-only file system"
            if table is not c.get("cow") and not recursive and node.get("dir"):
                return 1, f"rm: '{p}' is a directory"
            for k in [k for k in table if k == rel or k.startswith(rel.rstrip("/") + "/")]:
                del table[k]
        return 0, ""
    if prog in ("chown", "chmod"):
        if len(rest) < 2:
            return 1, f"{prog}: missing operand"
        spec, paths = rest[0], rest[1:]
        if uid != 0:
            return 1, f"{prog}: {paths[0]}: Operation not permitted"
        owner = _lookup_owner(state, c, spec) if prog == "chown" else None
        if prog == "chown" and owner is None:
            return 1, f"chown: {spec}: invalid user"
        for p in paths:
            node, table, rel, mnt = fs_get(state, c, p, cwd)
            if node is None:
                return 1, f"{prog}: {p}: No such file or directory"
            if (mnt and mnt.get("ro")) or _ro_rootfs(c, mnt):
                return 1, f"{prog}: {p}: Read-only file system"
            keys = [rel] + ([k for k in table if k.startswith(rel.rstrip("/") + "/")] if recursive else [])
            for k in keys:
                n = table[k]
                if prog == "chown":
                    if owner[0] is not None:
                        n["uid"] = owner[0]
                    if owner[1] is not None:
                        n["gid"] = owner[1]
                elif not _mode_apply(n, spec):
                    return 1, f"chmod: invalid mode '{spec}'"
            if table is c.get("cow") and keys:
                pass
        return 0, ""
    return 1, f"{prog}: not modelled"


def _file_cmd2(state: dict, c: dict, prog: str, args: list[str], uid: int, gid: int, cwd: str) -> tuple[int, str]:
    flags = [a for a in args if a.startswith("-") and len(a) > 1 and not a[1:].isdigit()]
    rest = [a for a in args if a not in flags]
    if prog == "head":
        n = 10
        paths = []
        skip = False
        for k, a in enumerate(args):
            if skip:
                skip = False
                continue
            if a == "-n" and k + 1 < len(args) and args[k + 1].isdigit():
                n = int(args[k + 1])
                skip = True
            elif re.fullmatch(r"-n\d+|-\d+", a):
                n = int(a.lstrip("-n"))
            elif not a.startswith("-"):
                paths.append(a)
        out = []
        for p in paths:
            node, _, _, _ = fs_get(state, c, p, cwd)
            if node is None:
                return 1, f"head: can't open '{p}': No such file or directory"
            out += (node.get("content") or "").splitlines()[:n]
        return 0, "\n".join(out)
    if prog == "stat":
        out = []
        for p in rest:
            node, _, _, _ = fs_get(state, c, p, cwd)
            if node is None:
                return 1, f"stat: can't stat '{p}': No such file or directory"
            out.append(f"  File: {p}\n  Size: {node.get('size', len(node.get('content', '')))}\tAccess: ({node['mode'][-4:]}/{'d' if node.get('dir') else '-'})  Uid: ({node['uid']})   Gid: ({node['gid']})")
        return 0, "\n".join(out)
    if prog == "ln":
        return 0, ""
    recursive = any(("r" in f or "R" in f or "a" in f) and not f.startswith("--") for f in flags)
    if prog in ("cp", "mv"):
        if len(rest) < 2:
            return 1, f"{prog}: missing destination file operand"
        dst = rest[-1]
        for src in rest[:-1]:
            node, stable, srel, smnt = fs_get(state, c, src, cwd)
            if node is None:
                return 1, f"{prog}: can't stat '{src}': No such file or directory"
            if node.get("dir") and not recursive:
                return 1, f"{prog}: omitting directory '{src}'"
            if not can_access(node, uid, gid, "r"):
                return 1, f"{prog}: can't open '{src}': Permission denied"
            target = _norm(dst, cwd)
            dnode, dtable, drel, dmnt = fs_get(state, c, target, cwd)
            if dnode is not None and dnode.get("dir"):
                target = posixpath.join(target, posixpath.basename(_norm(src, cwd)))
                dnode, dtable, drel, dmnt = fs_get(state, c, target, cwd)
            parent, _, _, _ = fs_get(state, c, posixpath.dirname(target) or "/", cwd)
            if parent is None:
                return 1, f"{prog}: can't create '{dst}': No such file or directory"
            if (dmnt and dmnt.get("ro")) or _ro_rootfs(c, dmnt):
                return 1, f"{prog}: can't create '{dst}': Read-only file system"
            if not can_access(parent, uid, gid, "w"):
                return 1, f"{prog}: can't create '{dst}': Permission denied"
            keep_owner = prog == "cp" and any("a" in f for f in flags) or prog == "mv"
            dtable[drel] = {**copy.deepcopy(node), "uid": node["uid"] if keep_owner else uid, "gid": node["gid"] if keep_owner else gid}
            if node.get("dir"):
                sp = _norm(src, cwd).rstrip("/") + "/"
                for k_, n2 in list(stable.items()):
                    full = (smnt["target"].rstrip("/") + k_) if smnt else k_
                    if full.startswith(sp):
                        sub = full[len(sp):]
                        dtable[(drel.rstrip("/") + "/" + sub)] = {**copy.deepcopy(n2), "uid": n2["uid"] if keep_owner else uid}
            if prog == "mv":
                for k_ in [k_ for k_ in stable if k_ == srel or k_.startswith(srel.rstrip("/") + "/")]:
                    del stable[k_]
        return 0, ""
    if prog == "tar":
        mode = None
        archive = None
        chdir = None
        verbose = False
        i = 0
        paths: list[str] = []
        while i < len(args):
            a = args[i]
            if a == "-C" and i + 1 < len(args):
                chdir = args[i + 1]
                i += 1
            elif a.startswith("-C") and len(a) > 2:
                chdir = a[2:]
            elif a in ("-f", "--file") and i + 1 < len(args):
                archive = args[i + 1]
                i += 1
            elif a.startswith("-") or (i == 0 and re.fullmatch(r"[cxtzvfjp]+", a)):
                letters = a.lstrip("-")
                for ch in letters:
                    if ch in "cxt":
                        mode = ch
                    elif ch == "v":
                        verbose = True
                if "f" in letters and not a.startswith("--") and archive is None and i + 1 < len(args):
                    archive = args[i + 1]
                    i += 1
            else:
                paths.append(a)
            i += 1
        if mode is None or archive is None:
            return 1, "tar: You must specify one of the '-c', '-x', or '-t' options"
        base = _norm(chdir, cwd) if chdir else cwd
        if mode == "c":
            members: dict[str, dict] = {}
            for p in paths or ["."]:
                root_abs = _norm(p, base)
                rnode, rtable, rrel, rmnt = fs_get(state, c, root_abs, base)
                if rnode is None:
                    return 1, f"tar: {p}: Cannot stat: No such file or directory"
                if not can_access(rnode, uid, gid, "r"):
                    return 2, f"tar: {p}: Cannot open: Permission denied"
                if rnode.get("dir"):
                    prefix = root_abs.rstrip("/") + "/"
                    for k_, n2 in list(rtable.items()):
                        full = (rmnt["target"].rstrip("/") + k_) if rmnt else k_
                        if full.startswith(prefix):
                            if not n2.get("dir") and not can_access(n2, uid, gid, "r"):
                                return 2, f"tar: {full}: Cannot open: Permission denied"
                            members[full[len(base.rstrip('/')) + 1:]] = copy.deepcopy(n2)
                else:
                    members[posixpath.basename(root_abs)] = copy.deepcopy(rnode)
            anode, atable, arel, amnt = fs_get(state, c, archive, cwd)
            aparent, _, _, _ = fs_get(state, c, posixpath.dirname(_norm(archive, cwd)) or "/", cwd)
            if aparent is None:
                return 2, f"tar: {archive}: Cannot open: No such file or directory"
            if (amnt and amnt.get("ro")) or _ro_rootfs(c, amnt):
                return 2, f"tar: {archive}: Cannot open: Read-only file system"
            if not can_access(aparent, uid, gid, "w"):
                return 2, f"tar: {archive}: Cannot open: Permission denied"
            blob = "FIXITLAB-TAR\n" + json.dumps(members, separators=(",", ":"))
            atable[arel] = {"dir": False, "mode": "0644", "uid": uid, "gid": gid, "content": blob, "size": len(blob), "mb": max(0.01, sum(_node_mb(n2) for n2 in members.values()) * 0.4)}
            return 0, "\n".join(sorted(members)) if verbose else ""
        anode, _, _, _ = fs_get(state, c, archive, cwd)
        if anode is None or not str(anode.get("content", "")).startswith("FIXITLAB-TAR"):
            return 2, f"tar: {archive}: Cannot open: No such file or directory" if anode is None else "tar: This does not look like a tar archive"
        members = json.loads(anode["content"].split("\n", 1)[1])
        if mode == "t":
            return 0, "\n".join(sorted(members))
        written = []
        for rel_p, n2 in sorted(members.items()):
            target = _norm(rel_p, base)
            tnode, ttable, trel, tmnt = fs_get(state, c, target, base)
            parent, _, _, _ = fs_get(state, c, posixpath.dirname(target) or "/", base)
            if (tmnt and tmnt.get("ro")) or _ro_rootfs(c, tmnt):
                return 2, f"tar: {rel_p}: Cannot open: Read-only file system"
            if parent is None:
                # create missing parents like tar does
                cur = ""
                for seg in [x for x in posixpath.dirname(target).split("/") if x]:
                    cur += "/" + seg
                    pn, pt, pr, _ = fs_get(state, c, cur, base)
                    if pn is None:
                        pt[pr] = {"dir": True, "mode": "0755", "uid": uid, "gid": gid}
                parent, _, _, _ = fs_get(state, c, posixpath.dirname(target) or "/", base)
            if parent is not None and not can_access(parent, uid, gid, "w"):
                return 2, f"tar: {rel_p}: Cannot open: Permission denied"
            ttable[trel] = copy.deepcopy(n2)
            if uid != 0:
                ttable[trel]["uid"], ttable[trel]["gid"] = uid, gid
            written.append(rel_p)
        return 0, "\n".join(written) if verbose else ""
    return 1, f"{prog}: not modelled"


_CURL_VALUE_FLAGS = ("-m", "--max-time", "--connect-timeout", "-o", "-H", "--header", "-X", "--request", "-u", "--user",
                     "-d", "--data", "-O", "-T", "--retry", "-w", "-P", "--timeout", "-T", "-U", "-Y")


def curl_url(args: list[str]) -> str:
    skip = False
    for a in args:
        if skip:
            skip = False
            continue
        if a in _CURL_VALUE_FLAGS:
            skip = True
            continue
        if a.startswith("-") and a != "-":
            continue
        return a
    return ""


def _http_cmd(state: dict, c: dict, prog: str, args: list[str]) -> tuple[int, str]:
    fail_http = prog == "curl" and any(a in ("-f", "--fail", "-fsS", "-sf", "-fs", "-sSf") for a in args)
    url = curl_url(args)
    m = re.match(r"^(?:https?://)?([^/:]+)(?::(\d+))?(/.*)?$", url or "")
    if not m:
        return (3 if prog == "curl" else 1), f"{prog}: no URL specified"
    host, port, path = m.group(1), int(m.group(2) or 80), m.group(3) or "/"
    res, status, body = probe(state, c, host, port, path)
    if res == "timeout":
        advance(state, 5)
        return (28, f"curl: (28) Connection timed out after 5001 milliseconds") if prog == "curl" else (1, "wget: download timed out")
    if res == "dns":
        return (6, f"curl: (6) Could not resolve host: {host}") if prog == "curl" else (1, f"wget: bad address '{host}'")
    if res in ("refused", "empty"):
        return (7, f"curl: (7) Failed to connect to {host} port {port} after 0 ms: Couldn't connect to server") if prog == "curl" else (1, f"wget: can't connect to remote host: Connection refused")
    if status >= 400:
        if prog == "curl":
            return (22, f"curl: (22) The requested URL returned error: {status}") if fail_http else (0, body)
        return 1, f"wget: server returned error: HTTP/1.1 {status} Not Found"
    return 0, body


def log_lines(state: dict, c: dict) -> list[str]:
    """What `docker logs` prints: the boot output plus the request lines a chatty application has written since."""
    lines = list(c["rtst"].get("logs", []))
    app = c["rtst"].get("app") or {}
    nbytes = int(c["rtst"].get("log_bytes", 0))
    if app.get("log_line") and nbytes > 0:
        clock = rt(state).get("clock", 0)
        n = min(60, max(1, nbytes // 160))
        for i in range(n):
            t = max(0, clock - (n - i))
            lines.append(f"{iso(t)} {app['log_line'].format(ms=3 + (t * 7) % 40, n=t)}")
    return lines


def deliver_signal(state: dict, c: dict, sig: str, kill: bool = False, timeout: int | None = None) -> None:
    """`docker stop` (SIGTERM, then SIGKILL after the timeout) and `docker kill -s SIG`. A process that is PID 1 only
    sees signals it installs a handler for: a shell wrapper (`/bin/sh -c ...`) does not forward SIGTERM, so a stop waits
    out the whole timeout and ends in 137, unless the container has an init (`--init`)."""
    sig = str(sig or "TERM").upper().removeprefix("SIG")
    num = {"HUP": 1, "INT": 2, "QUIT": 3, "KILL": 9, "USR1": 10, "USR2": 12, "TERM": 15, "STOP": 19, "CONT": 18}.get(sig, int(sig) if sig.isdigit() else 15)
    if c["state"] == "restarting":
        stop_view(state, c, c["exitCode"])
        evt(state, "container", "stop", c)
        return
    app = c["rtst"].get("app") or {}
    argv = argv_for(state, c)
    wrapper = argv[:2] == ["/bin/sh", "-c"] or bool(app.get("ignores_sigterm"))
    has_init = bool(c["cfg"].get("init"))
    if num == 9:
        stop_view(state, c, 137)
        evt(state, "container", "kill", c, {"signal": "9"})
        evt(state, "container", "die", c, {"exitCode": "137"})
        return
    if num in (1, 10, 12, 18, 19):
        evt(state, "container", "kill", c, {"signal": str(num)})
        return
    if kill:
        evt(state, "container", "kill", c, {"signal": str(num)})
        if wrapper and not has_init:
            return
        stop_view(state, c, 0)
        evt(state, "container", "die", c, {"exitCode": "0"})
        return
    evt(state, "container", "kill", c, {"signal": "15"})
    if wrapper and not has_init:
        wait = timeout if timeout is not None else (c["cfg"].get("stop_timeout") or 10)
        advance(state, max(wait, 0))
        stop_view(state, c, 137)
        c["rtst"]["last_stop"] = {"code": 137, "waited": wait, "clock": rt(state).get("clock", 0)}
    else:
        stop_view(state, c, 0)
        c["rtst"]["last_stop"] = {"code": 0, "waited": 0, "clock": rt(state).get("clock", 0)}
    evt(state, "container", "stop", c)
    evt(state, "container", "die", c, {"exitCode": str(c["exitCode"])})


def virtual_file(state: dict, c: dict, path: str) -> str | None:
    """Files the daemon writes into every container (hosts, resolv.conf, hostname) and /etc/passwd from the image."""
    p = _norm(path, "/")
    cfg = c["cfg"]
    r = rt(state)
    if p == "/etc/hostname":
        return (cfg.get("hostname") or c["id"]) + "\n"
    if p == "/etc/hosts":
        ip = next(iter((c.get("nets_ip") or {}).values()), "")
        lines = ["127.0.0.1\tlocalhost", "::1\tlocalhost ip6-localhost ip6-loopback"]
        for eh in cfg.get("extra_hosts") or []:
            hn, _, addr = eh.partition(":")
            lines.append(f"{addr if addr != 'host-gateway' else '172.17.0.1'}\t{hn}")
        if ip:
            lines.append(f"{ip}\t{cfg.get('hostname') or c['id']}")
        return "\n".join(lines) + "\n"
    if p == "/etc/resolv.conf":
        user_net = any(is_user_net(n) for n in nets_of(c))
        servers = list(cfg.get("dns") or []) or list((r.get("daemon", {}).get("applied") or {}).get("dns") or [])
        out = []
        if user_net and not (cfg.get("dns") and False):
            out.append("nameserver 127.0.0.11")
            out.append("options ndots:0")
            if servers:
                out.insert(0, "# ExtServers: [" + " ".join(servers) + "]")
        else:
            out += [f"nameserver {s}" for s in servers] or [f"nameserver {r.get('host_dns', '10.116.0.3')}"]
        if cfg.get("dns_search"):
            out.append("search " + " ".join(cfg["dns_search"]))
        for opt in cfg.get("dns_options") or []:
            out.append(f"options {opt}")
        return "\n".join(out) + "\n"
    if p == "/etc/passwd":
        img = find_image_by_id(state, cfg["image_id"]) or {"users": {}}
        return "".join(f"{n}:x:{u}:{u}::/home/{n}:/bin/sh\n" for n, u in sorted((img.get("users") or {}).items(), key=lambda kv: kv[1]))
    if p.startswith("/run/secrets/"):
        sec = (r.get("secrets") or {}).get(p.rsplit("/", 1)[-1])
        for m in cfg.get("mounts", []):
            if m.get("type") == "secret" and m["target"] == p:
                return (m.get("content") or "") + "\n"
        return None
    return None


# ── start / boot ────────────────────────────────────────────────────────────

def _restart_wanted(c: dict, code: int) -> bool:
    pol = c["cfg"].get("restart", "no")
    if pol in ("always", "unless-stopped"):
        return True
    if pol == "on-failure" and code != 0:
        mx = c["cfg"].get("restart_max", 0)
        return not mx or c["rtst"].get("restarts", 0) < mx
    return False


def boot(state: dict, c: dict, *, fresh: bool = True) -> tuple[bool, str]:
    """Start the container's process. Returns (started, daemon error). A start can fail before the process exists
    (port already allocated, missing executable) or after it (the process exits)."""
    r = rt(state)
    clock = r.get("clock", 0)
    c["rtst"] = {**c.get("rtst", {}), "started_at": clock, "health": {"status": "starting", "streak": 0, "log": []},
                 "oom": False, "error": ""}
    # daemon-side failures first
    from . import docker_daemon as dmn
    if not dmn.containerd_up(state):
        msg = dmn.containerd_error()
        c.update(state="created", exitCode=128)
        c["rtst"].update(error=msg, listen=[], app=None)
        _finish_view(state, c)
        return False, msg
    c["rtst"]["paused"] = False
    c["rtst"]["log_bytes"] = 0
    for p in c["cfg"].get("ports", []):
        owner = host_port_owner(state, int(p["host"]), p.get("protocol", "tcp"), ignore=c["shortName"])
        if owner:
            msg = (f"Error response from daemon: driver failed programming external connectivity on endpoint "
                   f"{c['shortName']} ({c['id']}): Bind for 0.0.0.0:{p['host']} failed: port is already allocated")
            if owner.startswith("host process"):
                msg = (f"Error response from daemon: failed to set up container networking: driver failed programming "
                       f"external connectivity on endpoint {c['shortName']} ({c['id']}): listen tcp4 0.0.0.0:{p['host']}: "
                       f"bind: address already in use")
            c.update(state="created", exitCode=128)
            c["rtst"].update(error=msg, listen=[], app=None)
            _finish_view(state, c)
            return False, msg
    for m in c["cfg"].get("mounts", []):
        if m["type"] == "volume" and not find_volume(state, m["source"]):
            state.setdefault("volumes", []).append(new_volume(state, m["source"]))
        if m["type"] == "volume":
            _populate_volume(state, c, m)
        if m["type"] == "bind":
            r.setdefault("hostdirs", {}).setdefault(m["source"], {"/": {"dir": True, "mode": "0755", "uid": 0, "gid": 0}})
    out = run_program(state, c, argv_for(state, c))
    c["rtst"]["app"] = out.get("app")
    if out.get("error") and out.get("stage") == "create":
        msg = f"Error response from daemon: failed to create task for container: failed to create shim task: OCI runtime create failed: runc create failed: unable to start container process: {out['error']}: unknown"
        if "unable to find user" in out["error"]:
            msg = f"Error response from daemon: unable to find user: {out['error'].split(': ', 1)[-1]}"
        c.update(state="created", exitCode=out["code"])
        c["rtst"].update(error=msg, listen=[], exit_log=[], app=None)
        c["rtst"]["restarts"] = c["rtst"].get("restarts", 0)
        _finish_view(state, c)
        return False, msg
    c["rtst"]["logs"] = (c["rtst"].get("logs") or []) + out.get("log", [])
    evt(state, "container", "start", c)
    if out["kind"] == "running":
        c.update(state="running", exitCode=0)
        c["rtst"].update(listen=out.get("listen", []), ready_at=clock + int((out.get("app") or {}).get("ready_after", 0)))
        c["rtst"]["finished_at"] = None
    else:
        c.update(state="exited", exitCode=out["code"])
        c["rtst"].update(listen=[], oom=bool(out.get("oom")), finished_at=clock)
        if out.get("oom"):
            evt(state, "container", "oom", c)
        evt(state, "container", "die", c, {"exitCode": str(out["code"])})
        if _restart_wanted(c, out["code"]):
            c["state"] = "restarting"
            c["rtst"]["restarts"] = c["rtst"].get("restarts", 0) + 1
    _finish_view(state, c)
    return True, ""


def _populate_volume(state: dict, c: dict, m: dict) -> None:
    """First mount of a new volume copies the image's content (and ownership) at the target, per the Docker docs."""
    v = find_volume(state, m["source"])
    if not v or v.get("populated"):
        return
    v["populated"] = True
    img = find_image_by_id(state, c["cfg"]["image_id"])
    if not img:
        return
    tgt = m["target"].rstrip("/")
    table = v.setdefault("fs", {"/": {"dir": True, "mode": "0755", "uid": 0, "gid": 0}})
    root = img["fs"].get(tgt)
    if root and root.get("dir"):
        table["/"] = dict(root)
        for p, node in img["fs"].items():
            if p.startswith(tgt + "/"):
                table[p[len(tgt):]] = dict(node)


def new_volume(state: dict, name: str) -> dict:
    return {"name": name, "driver": "local", "mountPoint": f"/var/lib/docker/volumes/{name}/_data", "sizeMb": 0,
            "dangling": False, "created": iso(rt(state).get("clock", 0)), "labels": {},
            "fs": {"/": {"dir": True, "mode": "0755", "uid": 0, "gid": 0}}, "populated": False}


def stop_view(state: dict, c: dict, code: int = 0) -> None:
    c.update(state="exited", exitCode=code)
    c["rtst"].update(listen=[], finished_at=rt(state).get("clock", 0))
    _finish_view(state, c)


# ── health + time ───────────────────────────────────────────────────────────

def health_cfg(state: dict, c: dict) -> dict | None:
    hc = c["cfg"].get("healthcheck")
    if hc is None:
        img = find_image_by_id(state, c["cfg"]["image_id"]) or {"cfg": {}}
        hc = img["cfg"].get("healthcheck")
    if not hc or hc.get("test") in (None, ["NONE"]):
        return None
    return hc


def health_probe(state: dict, c: dict) -> tuple[int, str]:
    hc = health_cfg(state, c) or {}
    test = hc.get("test") or []
    if not test:
        return 0, ""
    cmdline = test[1] if test[0] == "CMD-SHELL" else " ".join(test[1:]) if test[0] == "CMD" else " ".join(test)
    cmdline = re.sub(r"\s*\|\|\s*exit\s+\d+\s*$", "", cmdline)
    try:
        words = shlex.split(cmdline)
    except ValueError:
        return 2, "sh: syntax error"
    uid, gid, _ = resolve_user(state, c)
    code, out = exec_command(state, c, words, uid, gid, c["cfg"].get("workdir") or "/")
    return (0 if code == 0 else 1 if code not in (126, 127) else code), out


def refresh_health(state: dict, c: dict) -> None:
    if c["state"] != "running":
        return
    hc = health_cfg(state, c)
    h = c["rtst"].setdefault("health", {"status": "starting", "streak": 0, "log": []})
    prev_status = h.get("status")
    if not hc:
        h["status"] = "none"
        return
    clock = rt(state).get("clock", 0)
    interval = parse_duration_s(hc.get("interval"), 30)
    retries = int(hc.get("retries") or 3)
    start_period = parse_duration_s(hc.get("start_period"), 0)
    age = clock - c["rtst"].get("started_at", 0)
    code, out = health_probe(state, c)
    runs = int(age // max(interval, 1))
    if runs <= 0:
        h.update(status="starting", streak=0)
    elif code == 0:
        h.update(status="healthy", streak=0)
    else:
        counted = runs if age >= start_period else 0
        h["streak"] = counted
        h["status"] = "unhealthy" if counted >= retries else "starting"
    h["log"] = ([{"ExitCode": code, "Output": out, "End": iso(clock)}] if runs > 0 else [])
    if h["status"] != prev_status and h["status"] in ("healthy", "unhealthy"):
        evt(state, "container", f"health_status: {h['status']}", c)


def advance(state: dict, seconds: int) -> None:
    """Move the logical clock; restart-policy containers retry, health refreshes."""
    r = rt(state)
    for _ in range(max(1, int(seconds))):
        r["clock"] = r.get("clock", 0) + 1
        for c in list(state.get("containers", [])):
            if c["state"] == "restarting" and r["clock"] % 3 == 0:
                if c["rtst"].get("restarts", 0) < 40:
                    prev = c["rtst"].get("restarts", 0)
                    boot(state, c)
                    if c["state"] == "restarting":
                        c["rtst"]["restarts"] = prev + 1
                    elif c["state"] == "exited":
                        c["rtst"]["restarts"] = prev + 1
    from . import docker_daemon as dmn
    dmn.update_logs(state, max(1, int(seconds)))
    for c in state.get("containers", []):
        refresh_health(state, c)
        _finish_view(state, c)


def _finish_view(state: dict, c: dict) -> None:
    """Keep the legacy console columns in step with the model."""
    clock = rt(state).get("clock", 0)
    st = c["rtst"]
    cfg = c["cfg"]
    c["restartCount"] = st.get("restarts", 0)
    c["restartPolicy"] = cfg.get("restart", "no")
    c["memLimitMb"] = cfg.get("memory_mb") or 0
    c["ports"] = [{"host": p["host"], "container": p["container"], "protocol": p.get("protocol", "tcp")} for p in cfg.get("ports", [])]
    c["volumes"] = [{"host": m["source"], "container": m["target"], "mode": "ro" if m.get("ro") else "rw"} for m in cfg.get("mounts", [])]
    c["env"] = env_list(state, c)
    c["network"] = c["networkMode"] = next(iter(nets_of(c)), "none")
    c["started"] = iso(st.get("started_at", 0)) if c["state"] in ("running", "restarting") else c.get("started")
    c["finished"] = iso(st["finished_at"]) if st.get("finished_at") is not None else None
    run = c["state"] == "running"
    spec = st.get("app") or {}
    if run:
        demand = float(spec.get("cpu_pct", 1.0))
        cap = float(cfg.get("cpus") or 0) * 100 or 200.0
        c["cpuPercent"] = round(min(demand, cap), 2)
        st["cpu_throttled"] = demand > cap and bool(cfg.get("cpus"))
    else:
        c["cpuPercent"] = 0.0
    mem = float(spec.get("mem_mb", 10)) if run else 0.0
    c["memUsageMb"] = mem
    c["memPercent"] = round(mem / (c["memLimitMb"] or 7957.0) * 100, 2) if run else 0.0
    h = st.get("health", {}).get("status")
    hs = (f" ({h})" if h in ("healthy", "unhealthy") else " (health: starting)" if h == "starting" else "") if run else ""
    if c["state"] == "running" and st.get("paused"):
        c["status"] = f"Up {human_ago(clock - st.get('started_at', 0))} (Paused)"
        c["uptime"] = human_ago(clock - st.get("started_at", 0))
    elif c["state"] == "running":
        c["status"] = f"Up {human_ago(clock - st.get('started_at', 0))}{hs}"
        c["uptime"] = human_ago(clock - st.get("started_at", 0))
    elif c["state"] == "restarting":
        c["status"] = f"Restarting ({c['exitCode']}) {human_ago(clock - (st.get('finished_at') or clock))} ago"
        c["uptime"] = None
    elif c["state"] == "created":
        c["status"] = "Created"
        c["uptime"] = None
    else:
        c["status"] = f"Exited ({c['exitCode']}) {human_ago(clock - (st.get('finished_at') or clock))} ago"
        c["uptime"] = None
    if not run:
        c["ipAddress"] = None
    else:
        c["ipAddress"] = next(iter((c.get("nets_ip") or {}).values()), None)
    c["labels"] = dict(cfg.get("labels") or {})
    c["labels"].pop("oom_killed", None)
    if st.get("oom"):
        c["labels"]["oom_killed"] = "true"


# ── container construction ──────────────────────────────────────────────────

def new_container(state: dict, name: str, image: dict, ref: str, cfg_over: dict) -> dict:
    clock = rt(state).get("clock", 0)
    cfg = {"image_id": image["id"], "entrypoint": None, "entrypoint_set": False, "cmd": None, "user": None,
           "env": [], "ports": [], "mounts": [], "networks": {}, "memory_mb": 0, "cpus": 0, "restart": "no",
           "restart_max": 0, "healthcheck": None, "read_only": False, "workdir": "", "labels": {}, "rm": False,
           "extra_bins": [], "cap_add": [], "cap_drop": [], "privileged": False, "security_opt": [], "log_driver": "json-file",
           "log_opts": {}, "platform": image.get("platform") or "linux/amd64"}
    cfg.update(cfg_over)
    if cfg["user"] is None:
        cfg["user"] = image["cfg"].get("user") or ""
    cid = new_id(state, "ctr")
    c = {
        "id": cid, "name": f"/{name}", "shortName": name, "image": ref, "imageId": image["id"], "status": "Created",
        "state": "created", "exitCode": 0, "created": iso(clock), "started": None, "finished": None, "uptime": None,
        "ports": [], "volumes": [], "env": [], "network": "bridge", "networkMode": "bridge", "ipAddress": None,
        "cpuPercent": 0.0, "memUsageMb": 0.0, "memLimitMb": 0, "memPercent": 0.0, "restartPolicy": "no",
        "restartCount": 0, "composeService": "", "composeProject": "", "labels": {}, "platform": "linux/amd64",
        "secretMounts": [], "cfg": cfg, "rtst": {"restarts": 0, "listen": [], "logs": [], "created_at": clock}, "nets_ip": {}, "cow": {},
    }
    return c


def attach_network(state: dict, c: dict, net_name: str, aliases: list[str] | None = None) -> None:
    c["cfg"]["networks"][net_name] = {"aliases": list(aliases or [])}
    ip = assign_ip(state, net_name)
    c.setdefault("nets_ip", {})[net_name] = ip
    net = find_network(state, net_name)
    if net is not None:
        if c["shortName"] not in net.setdefault("containers", []):
            net["containers"].append(c["shortName"])


def detach_network(state: dict, c: dict, net_name: str) -> None:
    c["cfg"]["networks"].pop(net_name, None)
    c.get("nets_ip", {}).pop(net_name, None)
    net = find_network(state, net_name)
    if net is not None:
        net["containers"] = [x for x in net.get("containers", []) if x != c["shortName"]]


def new_network(state: dict, name: str, driver: str = "bridge", subnet: str = "", internal: bool = False) -> dict:
    used = {n.get("subnet") for n in state.get("networks", [])}
    if not subnet:
        for i in range(18, 60):
            cand = f"172.{i}.0.0/16"
            if cand not in used:
                subnet = cand
                break
    gw = subnet.split("/")[0].rsplit(".", 1)[0] + ".1"
    return {"id": new_id(state, "net") + new_id(state, "net"), "name": name, "driver": driver, "scope": "local",
            "subnet": subnet, "gateway": gw, "internal": internal, "containers": [],
            "created": iso(rt(state).get("clock", 0))}


# ── build ───────────────────────────────────────────────────────────────────

def _ignored(path: str, patterns: list[str]) -> bool:
    res = False
    for pat in patterns:
        neg = pat.startswith("!")
        p = pat[1:] if neg else pat
        p = p.strip().rstrip("/")
        if not p:
            continue
        hit = (fnmatch.fnmatch(path, p) or path == p or path.startswith(p + "/")
               or (p.startswith("**/") and (fnmatch.fnmatch(path, p[3:]) or fnmatch.fnmatch(posixpath.basename(path), p[3:]))))
        if hit:
            res = not neg
    return res


def context_files(state: dict) -> dict[str, dict]:
    return rt(state).get("files", {})


def _subst(text: str, env: dict) -> str:
    return re.sub(r"\$\{(\w+)\}|\$(\w+)", lambda m: env.get(m.group(1) or m.group(2), ""), text)


_RUN_COST = {"pip": 38, "pip3": 38, "npm": 31, "apt-get": 17, "apk": 6, "go": 22, "mvn": 40}


_PKG_BINS = {"curl": ["curl"], "wget": ["wget"], "bash": ["bash"], "netcat-openbsd": ["nc"], "procps": ["ps"], "ca-certificates": [],
             "iputils-ping": ["ping"], "dnsutils": ["nslookup", "dig"], "git": ["git"], "vim": ["vim"], "jq": ["jq"], "postgresql-client": ["psql"]}


def _run_step(state: dict, st: dict, cmdline: str) -> tuple[bool, str, int, float]:
    """Execute one RUN line against the build stage. Returns (ok, output, seconds, size delta in MB).
    Sizes follow what the commands really leave behind: apt lists and pip/npm caches stay in the layer unless the
    same RUN removes them."""
    fs, users, cwd = st["fs"], st["users"], st["workdir"]
    seconds, mb = 0, 0.0
    apt_added = 0.0
    for part in [p.strip() for p in re.split(r"&&|;", cmdline) if p.strip()]:
        redirect = None
        m_r = re.match(r"^(.*?)\s*(>>|>)\s*(\S+)\s*$", part)
        op = ""
        if m_r and part.lstrip().startswith(("echo", "printf")):
            part, op, redirect = m_r.group(1), m_r.group(2), m_r.group(3)
        try:
            w = shlex.split(part)
        except ValueError:
            return False, "/bin/sh: syntax error", seconds, mb
        if not w:
            continue
        while w and re.fullmatch(r"[A-Z_][A-Z0-9_]*=.*", w[0]):
            k, _, v = w.pop(0).partition("=")
            st.setdefault("run_env", {})[k] = v
        if not w:
            continue
        prog, args = w[0], w[1:]
        if prog not in ("cd", "true", "echo", "export", "mkdir", "touch", "rm", "chmod", "chown", "ln", "sleep", "adduser", "useradd", "addgroup", "groupadd", "cp", "mv", "set", "test", "[", "printf") \
                and prog not in st["bins"] and prog not in ("pip", "pip3", "npm", "apt-get", "apk", "go", "python", "python3", "node"):
            return False, f"/bin/sh: 1: {prog}: not found", seconds, mb
        seconds += _RUN_COST.get(prog, 0)
        if prog in ("pip", "pip3") and args[:1] == ["install"]:
            if "pip" not in st["bins"] and "pip3" not in st["bins"]:
                return False, f"/bin/sh: 1: {prog}: not found", seconds, mb
            if "-r" in args:
                req = args[args.index("-r") + 1] if args.index("-r") + 1 < len(args) else ""
                if _norm(req, cwd) not in fs:
                    return False, f"ERROR: Could not open requirements file: [Errno 2] No such file or directory: '{req}'", seconds, mb
                mb += 48
            else:
                mb += 12
            if "--no-cache-dir" not in args and not st.get("run_env", {}).get("PIP_NO_CACHE_DIR"):
                mb += 24
            continue
        if prog == "npm":
            if "npm" not in st["bins"]:
                return False, "/bin/sh: 1: npm: not found", seconds, mb
            if args[:1] in (["ci"], ["install"], ["i"]):
                if _norm("package.json", cwd) not in fs:
                    return False, f"npm ERR! code ENOENT\nnpm ERR! enoent Could not read package.json: Error: ENOENT: no such file or directory, open '{_norm('package.json', cwd)}'", seconds, mb
                prod = any(a in ("--omit=dev", "--production", "--only=production") for a in args)
                mb += 42 if prod else 185
                st["node_modules"] = not prod
                if "--no-cache" not in args:
                    mb += 28
                continue
            if args[:2] == ["run", "build"]:
                if _norm("package.json", cwd) not in fs:
                    return False, f"npm ERR! code ENOENT\nnpm ERR! enoent Could not read package.json", seconds, mb
                fs[_norm("dist/index.html", cwd)] = {"dir": False, "mode": "0644", "uid": 0, "gid": 0, "content": "<html>built</html>", "mb": 2.0}
                fs.setdefault(_norm("dist", cwd), {"dir": True, "mode": "0755", "uid": 0, "gid": 0})
                mb += 2
                seconds += 25
                continue
            if args[:2] == ["cache", "clean"] or args[:1] in (["prune"],):
                mb -= min(mb, 28) if args[:1] != ["prune"] else 0
                continue
            continue
        if prog == "go":
            if "go" not in st["bins"]:
                return False, "/bin/sh: 1: go: not found", seconds, mb
            if args[:1] == ["build"]:
                out = None
                for k, a in enumerate(args):
                    if a == "-o" and k + 1 < len(args):
                        out = args[k + 1]
                gofiles = [p for p in fs if p.endswith(".go") and posixpath.dirname(p) == cwd.rstrip("/")]
                if not gofiles and not any(p.endswith(".go") for p in fs):
                    return False, "no Go files in " + cwd, seconds, mb
                spec = next((fs[p].get("app") for p in (gofiles or [p for p in fs if p.endswith(".go")]) if fs[p].get("app")), None)
                out = _norm(out or posixpath.basename(cwd.rstrip("/")) or "app", cwd)
                cgo_off = (st.get("run_env", {}).get("CGO_ENABLED") or st["env"].get("CGO_ENABLED")) == "0"
                fs[out] = {"dir": False, "mode": "0755", "uid": 0, "gid": 0, "content": "ELF", "mb": 14.0, "dynamic": not cgo_off, "app": copy.deepcopy(spec) if spec else None}
                parent = posixpath.dirname(out)
                cur = ""
                for seg in [s for s in parent.split("/") if s]:
                    cur += "/" + seg
                    fs.setdefault(cur, {"dir": True, "mode": "0755", "uid": 0, "gid": 0})
                mb += 14
                seconds += 18
            continue
        if prog == "apt-get":
            if args[:1] == ["update"]:
                st["apt"] = True
                st["apt_lists_mb"] = 35.0
                apt_added += 35.0
                mb += 35.0
            elif args[:1] in (["install"], ["upgrade"]):
                pk = [a for a in args[1:] if not a.startswith("-")]
                if not st["apt"]:
                    return False, f"Reading package lists...\nE: Unable to locate package {pk[0] if pk else ''}", seconds, mb
                recs = "--no-install-recommends" in args
                for p in pk:
                    st["bins"].extend(_PKG_BINS.get(p, [p]))
                    mb += _PKG_MB.get(p, 20) * (0.7 if recs else 1.0)
            continue
        if prog == "apk" and args[:1] == ["add"]:
            for p in [a for a in args[1:] if not a.startswith("-")]:
                st["bins"].extend(_PKG_BINS.get(p, [p]))
                mb += _PKG_MB.get(p, 6) * 0.4
            continue
        if prog in ("adduser", "useradd", "addgroup", "groupadd"):
            name = next((a for a in reversed(args) if not a.startswith("-") and not a.isdigit()), "")
            uid = None
            for flag in ("-u", "--uid"):
                if flag in args and args.index(flag) + 1 < len(args) and args[args.index(flag) + 1].isdigit():
                    uid = int(args[args.index(flag) + 1])
            if name and prog in ("adduser", "useradd"):
                users[name] = uid if uid is not None else 1000 + len([u for u in users if users[u] >= 1000])
                if "-m" in args or "--create-home" in args or prog == "adduser":
                    fs.setdefault(f"/home/{name}", {"dir": True, "mode": "0755", "uid": users[name], "gid": users[name]})
            elif name:
                users.setdefault(name, uid if uid is not None else 1000 + len(users))
            continue
        if prog == "mkdir":
            for p in [a for a in args if not a.startswith("-")]:
                cur = ""
                for seg in [s for s in _norm(p, cwd).split("/") if s]:
                    cur += "/" + seg
                    fs.setdefault(cur, {"dir": True, "mode": "0755", "uid": 0, "gid": 0})
            continue
        if prog == "touch":
            for p in args:
                fs.setdefault(_norm(p, cwd), {"dir": False, "mode": "0644", "uid": 0, "gid": 0, "content": ""})
            continue
        if prog == "rm":
            for p in [a for a in args if not a.startswith("-")]:
                full = _norm(p, cwd)
                if full == "/var/lib/apt/lists" or p.rstrip("/*") == "/var/lib/apt/lists":
                    if apt_added:
                        mb -= apt_added
                        apt_added = 0.0
                    st["apt"] = st["apt"]
                    continue
                if "*" in p:
                    base = posixpath.dirname(full)
                    for k in [k for k in fs if posixpath.dirname(k) == base and fnmatch.fnmatch(posixpath.basename(k), posixpath.basename(full))]:
                        del fs[k]
                    continue
                for k in [k for k in fs if k == full or k.startswith(full + "/")]:
                    del fs[k]
            continue
        if prog in ("cp", "mv"):
            pos = [a for a in args if not a.startswith("-")]
            if len(pos) >= 2:
                src, dst = _norm(pos[0], cwd), _norm(pos[-1], cwd)
                if src not in fs:
                    return False, f"{prog}: cannot stat '{pos[0]}': No such file or directory", seconds, mb
                node = copy.deepcopy(fs[src])
                if fs.get(dst, {}).get("dir"):
                    dst = posixpath.join(dst, posixpath.basename(src))
                fs[dst] = node
                if prog == "mv":
                    del fs[src]
            continue
        if prog in ("chmod", "chown"):
            rec = any(a.startswith("-") and "R" in a for a in args)
            pos = [a for a in args if not a.startswith("-")]
            if len(pos) < 2:
                return False, f"{prog}: missing operand", seconds, mb
            for p in pos[1:]:
                full = _norm(p, cwd)
                if full not in fs:
                    return False, f"{prog}: cannot access '{p}': No such file or directory", seconds, mb
                keys = [full] + ([k for k in fs if k.startswith(full + "/")] if rec else [])
                for k in keys:
                    if prog == "chmod":
                        if not _mode_apply(fs[k], pos[0]):
                            return False, f"chmod: invalid mode: '{pos[0]}'", seconds, mb
                    else:
                        u, _, g = pos[0].partition(":")
                        for val, key in ((u, "uid"), (g, "gid")):
                            if val:
                                num = int(val) if val.isdigit() else users.get(val)
                                if num is None:
                                    return False, f"chown: invalid user: '{pos[0]}'", seconds, mb
                                fs[k][key] = num
            continue
        if prog in ("echo", "printf"):
            if redirect:
                path = _norm(redirect, cwd)
                text = " ".join(a for a in args if a not in ("-n", "-e")).replace("\\n", "\n")
                parent = posixpath.dirname(path)
                cur = ""
                for seg in [s for s in parent.split("/") if s]:
                    cur += "/" + seg
                    fs.setdefault(cur, {"dir": True, "mode": "0755", "uid": 0, "gid": 0})
                prev = fs.get(path, {}).get("content", "") if op == ">>" else ""
                fs[path] = {"dir": False, "mode": "0644", "uid": 0, "gid": 0, "content": prev + text + "\n"}
            continue
        if prog in ("cd", "true", "ln", "sleep", "export", "set", "test", "["):
            if prog == "cd" and args:
                st["workdir"] = cwd = _norm(args[0], cwd)
            continue
        if prog in ("python", "python3", "node"):
            continue
        return False, f"/bin/sh: 1: {prog}: this lab environment does not execute '{prog}' during a build", seconds, mb
    return True, "", seconds, mb


def _parse_healthcheck(rest: str) -> dict | None:
    opts: dict = {}
    tokens = rest.split()
    i = 0
    while i < len(tokens) and tokens[i].startswith("--"):
        k, _, v = tokens[i][2:].partition("=")
        opts[k.replace("-", "_")] = v
        i += 1
    body = " ".join(tokens[i:])
    if body.upper() == "NONE":
        return {"test": ["NONE"]}
    if not body.upper().startswith("CMD"):
        return None
    cmd = body[3:].strip()
    if cmd.startswith("["):
        try:
            test = ["CMD"] + [str(x) for x in json.loads(cmd)]
        except ValueError:
            return None
    else:
        test = ["CMD-SHELL", cmd]
    return {"test": test, "interval": opts.get("interval"), "timeout": opts.get("timeout"),
            "start_period": opts.get("start_period"), "retries": int(opts["retries"]) if opts.get("retries", "").isdigit() else None}


def _exec_or_shell(rest: str) -> tuple[list[str], bool]:
    rest = rest.strip()
    if rest.startswith("["):
        try:
            return [str(x) for x in json.loads(rest)], False
        except ValueError:
            pass
    return [rest], True


def parse_dockerfile(text: str) -> list[tuple[str, str, int]]:
    """[(INSTRUCTION, rest, line_no)] with continuation lines joined and comments dropped."""
    out, buf, start = [], "", 0
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        if not buf and (not line.strip() or line.strip().startswith("#")):
            continue
        if not buf:
            start = no
        if line.endswith("\\"):
            buf += line[:-1] + " "
            continue
        buf += line
        word, _, rest = buf.strip().partition(" ")
        out.append((word.upper(), rest.strip(), start))
        buf = ""
    return out


def build(state: dict, dockerfile: str, tags: list[str], build_args: dict | None = None, no_cache: bool = False, *,
          target: str | None = None, platform: str | None = None, labels: dict | None = None, ctx_prefix: str = "",
          pull: bool = False, dockerfile_name: str = "Dockerfile") -> dict:
    """BuildKit-flavoured build with multi-stage support. Cache keys chain through the layers; COPY depends on the
    checksums of the files it copies (and on the source stage for `COPY --from`). The image is the LAST stage (or the
    `--target` stage), so build tools left in earlier stages never reach it. Returns {ok, log, image, error}."""
    r = rt(state)
    cache = r.setdefault("build_cache", {})
    visible = _ctx_files(state, ctx_prefix, dockerfile_name)
    instrs = parse_dockerfile(dockerfile)
    log: list[str] = ["#1 [internal] load build definition from " + dockerfile_name, "#1 DONE 0.0s"]
    if not instrs or instrs[0][0] not in ("FROM", "ARG"):
        return {"ok": False, "log": log, "error": "dockerfile parse error: file with no instructions or the first instruction is not FROM"}
    stages_ix = [i for i, (w, _, _) in enumerate(instrs) if w == "FROM"]
    if not stages_ix:
        return {"ok": False, "log": log, "error": "dockerfile parse error: no FROM"}
    names: dict[str, int] = {}
    for si, ix in enumerate(stages_ix):
        m = re.search(r"\s+as\s+([\w.-]+)\s*$", instrs[ix][1], re.I)
        if m:
            if m.group(1).lower() in names:
                return {"ok": False, "log": log, "error": f"dockerfile parse error on line {instrs[ix][2]}: duplicate name {m.group(1)}: stage names must be unique"}
            names[m.group(1).lower()] = si
    if target and target.lower() not in names:
        return {"ok": False, "log": log, "error": f"failed to solve: target stage \"{target}\" could not be found"}
    g_args: dict[str, str] = {}
    for w, rest, ln in instrs[:stages_ix[0]]:
        if w != "ARG":
            return {"ok": False, "log": log, "error": f"dockerfile parse error on line {ln}: {w} before FROM: no build stage in current context"}
        k, _, d = rest.partition("=")
        g_args[k.strip()] = (build_args or {}).get(k.strip(), d.strip().strip('"'))
    total = len(instrs) - stages_ix[0] + 0
    n = 1
    done: list[dict] = []
    build_plat = platform.split(",")[0] if platform else None
    final = None
    stage_end = stages_ix[1:] + [len(instrs)]
    secs_all = 0.0
    for si, ix in enumerate(stages_ix):
        end = stage_end[si]
        from_rest = instrs[ix][1]
        line_no = instrs[ix][2]
        toks = from_rest.split()
        fplat = None
        while toks and toks[0].startswith("--platform"):
            t0 = toks.pop(0)
            fplat = _subst(t0.split("=", 1)[1], g_args) if "=" in t0 else None
        ref = _subst(toks[0], g_args)
        stage_name = next((k for k, v in names.items() if v == si), None)
        st = {"fs": {}, "users": {"root": 0}, "bins": [], "workdir": "/", "env": {}, "args": {}, "apt": False,
              "cfg": {"entrypoint": None, "cmd": None, "user": "", "exposed": [], "env": [], "healthcheck": None, "volumes": [], "workdir": "", "labels": {}},
              "app": None, "size": 0.0, "layers": [], "key": "", "platform": fplat or build_plat or "linux/amd64", "seconds": 0.0}
        n += 1
        if ref.lower() == "scratch":
            st["key"] = _h("scratch")
            st["layers"].append({"instr": "FROM scratch", "cached": True, "key": st["key"], "size_mb": 0})
            log += [f"#{n} [{si + 1}/{len(stages_ix)}] FROM scratch", f"#{n} DONE 0.0s"]
            st["musl"] = True
        elif ref.lower() in names and names[ref.lower()] < si:
            prev = done[names[ref.lower()]]
            st["fs"], st["users"], st["bins"] = copy.deepcopy(prev["fs"]), dict(prev["users"]), list(prev["bins"])
            st["cfg"] = copy.deepcopy(prev["cfg"])
            st["env"] = dict(prev["env"])
            st["apt"], st["app"], st["workdir"] = prev["apt"], copy.deepcopy(prev["app"]), prev["workdir"]
            st["key"], st["size"], st["platform"] = prev["key"], prev["size"], prev["platform"]
            st["musl"] = prev.get("musl", False)
            st["layers"] = [dict(x) for x in prev["layers"]]
            log += [f"#{n} [{si + 1}/{len(stages_ix)}] FROM {ref}", f"#{n} DONE 0.0s"]
        else:
            base = find_image(state, ref)
            if base is not None and base.get("hub") and (pull or base.get("platform", "linux/amd64") != st["platform"]):
                base = None
            if base is None:
                repo, tag = split_ref(ref)
                base = image_from_hub(state, repo, tag, platform=st["platform"])
                if base is None:
                    log.append(f"#{n} ERROR: {ref}: not found")
                    return {"ok": False, "log": log, "error": f"failed to solve: {ref}: failed to resolve source metadata for docker.io/library/{ref}: docker.io/library/{ref}: not found"}
                existing = find_image(state, f"{base['repository']}:{base['tag']}")
                if existing is None:
                    state.setdefault("images", []).append(base)
            st["fs"], st["users"], st["bins"] = copy.deepcopy(base["fs"]), dict(base["users"]), list(base["bins"])
            st["cfg"] = copy.deepcopy(base["cfg"])
            st["cfg"].setdefault("workdir", "")
            st["cfg"].setdefault("labels", {})
            st["env"] = {e.split("=", 1)[0]: e.split("=", 1)[1] for e in st["cfg"].get("env", []) if "=" in e}
            st["apt"], st["app"] = bool(base.get("apt_lists")), copy.deepcopy(base.get("app"))
            st["workdir"] = st["cfg"].get("workdir") or "/"
            st["key"] = base["id"]
            st["size"] = float(base["sizeMb"])
            st["platform"] = base.get("platform", "linux/amd64")
            st["musl"] = bool(base.get("musl"))
            log += [f"#{n} [{si + 1}/{len(stages_ix)}] FROM docker.io/library/{ref}", f"#{n} DONE 0.0s"]
            st["layers"].append({"instr": f"FROM {ref}", "cached": True, "key": st["key"], "size_mb": float(base["sizeMb"])})
        for idx, (ins, rest, line_no) in enumerate(instrs[ix + 1:end], 1):
            n += 1
            label = f"#{n} [{si + 1}/{len(stages_ix)}] {ins} {rest}".rstrip()
            env_all = {**st["args"], **st["env"]}
            if ins == "ARG":
                k, _, d = rest.partition("=")
                k = k.strip()
                st["args"][k] = (build_args or {}).get(k, d.strip().strip('"') if "=" in rest else g_args.get(k, ""))
                log.append(f"#{n} [{si + 1}/{len(stages_ix)}] ARG {rest}")
                continue
            cached, seconds, ckey_extra, delta = False, 0.0, "", 0.0
            if ins in ("COPY", "ADD"):
                try:
                    toks = shlex.split(rest)
                except ValueError:
                    return {"ok": False, "log": log, "error": f"dockerfile parse error on line {line_no}: unterminated quote"}
                chown = chmod = from_ref = None
                while toks and toks[0].startswith("--"):
                    opt = toks.pop(0)
                    if opt.startswith("--chown="):
                        chown = opt.split("=", 1)[1]
                    elif opt.startswith("--chmod="):
                        chmod = opt.split("=", 1)[1]
                    elif opt.startswith("--from="):
                        from_ref = opt.split("=", 1)[1]
                if len(toks) < 2:
                    return {"ok": False, "log": log, "error": f"dockerfile parse error on line {line_no}: {ins} requires at least two arguments"}
                srcs, dest = [_subst(t, env_all) for t in toks[:-1]], _subst(toks[-1], env_all)
                picked: dict[str, dict] = {}
                targets: dict[str, str] = {}
                dest_abs = _norm(dest, st["workdir"])
                multi = len(srcs) > 1
                if from_ref is not None:
                    src_fs = None
                    fr = from_ref.lower()
                    if fr.isdigit() and int(fr) < si:
                        src_fs, src_key = done[int(fr)]["fs"], done[int(fr)]["key"]
                    elif fr in names and names[fr] < si:
                        src_fs, src_key = done[names[fr]]["fs"], done[names[fr]]["key"]
                    elif fr in names or fr.isdigit():
                        return {"ok": False, "log": log, "error": f"failed to solve: invalid from flag value {from_ref}: stage {from_ref} must be defined before this COPY"}
                    else:
                        img_src = find_image(state, from_ref)
                        if img_src is None:
                            repo_, tag_ = split_ref(from_ref)
                            img_src = image_from_hub(state, repo_, tag_)
                        if img_src is None:
                            return {"ok": False, "log": log, "error": f"failed to solve: {from_ref}: not found"}
                        src_fs, src_key = img_src["fs"], img_src["id"]
                    for s_ in srcs:
                        sp = _norm(s_, "/")
                        as_dir = dest.endswith("/") or multi or bool(st["fs"].get(dest_abs, {}).get("dir"))
                        matches = {p: nd for p, nd in src_fs.items() if p == sp or fnmatch.fnmatch(p, sp)}
                        tree = {p: nd for p, nd in src_fs.items() if p.startswith(sp.rstrip("/") + "/")}
                        if not matches and not tree:
                            log += [f"#{n} ERROR: failed to compute cache key: \"{s_}\": not found"]
                            return {"ok": False, "log": log, "error": f"failed to solve: failed to compute cache key: failed to calculate checksum of ref: \"{s_}\": not found", "failed_step": label}
                        for p, nd in matches.items():
                            if nd.get("dir"):
                                continue
                            picked[p] = nd
                            targets[p] = posixpath.join(dest_abs, posixpath.basename(p)) if as_dir else dest_abs
                        for p, nd in tree.items():
                            if nd.get("dir"):
                                continue
                            picked[p] = nd
                            targets[p] = posixpath.join(dest_abs, p[len(sp.rstrip("/")) + 1:])
                    sums = ",".join(f"{p}:{_h(nd.get('content', ''), nd.get('mode', '0644'), nd.get('mb', 0))[:12]}>{targets[p]}" for p, nd in sorted(picked.items()))
                    ckey_extra = _h(sums, chown, chmod, src_key)
                    node_src = picked
                else:
                    for s_ in srcs:
                        s_ = rel(s_) if s_ not in (".", "./") else "."
                        as_dir = dest.endswith("/") or multi or s_ == "." or dest in (".", "./") or bool(st["fs"].get(dest_abs, {}).get("dir"))
                        if s_ == ".":
                            for p, f in visible.items():
                                picked[p], targets[p] = f, posixpath.join(dest_abs, p)
                            continue
                        matched = {p: f for p, f in visible.items() if fnmatch.fnmatch(p, s_) or p == s_ or p.startswith(s_.rstrip("/") + "/")}
                        if not matched:
                            log += [f"#{n} ERROR: failed to compute cache key: \"/{s_}\": not found"]
                            return {"ok": False, "log": log, "error": f"failed to solve: failed to compute cache key: failed to calculate checksum of ref: \"/{s_}\": not found", "failed_step": label}
                        for p, f in matched.items():
                            picked[p] = f
                            if p.startswith(s_.rstrip("/") + "/"):
                                targets[p] = posixpath.join(dest_abs, p[len(s_.rstrip("/")) + 1:])
                            else:
                                targets[p] = posixpath.join(dest_abs, posixpath.basename(p)) if as_dir else dest_abs
                    sums = ",".join(f"{p}:{_h(f.get('content', ''), f.get('mode', '0644'))[:12]}>{targets[p]}" for p, f in sorted(picked.items()))
                    ckey_extra = _h(sums, chown, chmod)
                    node_src = picked
                for p, f in node_src.items():
                    target = targets[p]
                    parent = posixpath.dirname(target)
                    cur = ""
                    for seg in [s_ for s_ in parent.split("/") if s_]:
                        cur += "/" + seg
                        st["fs"].setdefault(cur, {"dir": True, "mode": "0755", "uid": 0, "gid": 0})
                    mode = f.get("mode", "0644")
                    if chmod:
                        tmp = {"mode": mode}
                        _mode_apply(tmp, chmod)
                        mode = tmp["mode"]
                    uid = f.get("uid", 0) if from_ref is not None and not chown else 0
                    gid = f.get("gid", 0) if from_ref is not None and not chown else 0
                    if chown:
                        u, _, g = chown.partition(":")
                        uid = int(u) if u.isdigit() else st["users"].get(u, 0)
                        gid = int(g) if g.isdigit() else st["users"].get(g, uid) if g else uid
                    node = {"dir": False, "mode": mode, "uid": uid, "gid": gid, "content": f.get("content", ""), "size": len(f.get("content", ""))}
                    for extra in ("mb", "dynamic", "app"):
                        if f.get(extra) is not None:
                            node[extra] = copy.deepcopy(f[extra])
                    spec = (r.get("app_models") or {}).get(posixpath.basename(p)) if from_ref is None else None
                    if spec:
                        node["app"] = copy.deepcopy(spec)
                    st["fs"][target] = node
                    delta += _node_mb(f)
            elif ins == "RUN":
                flags_re = re.match(r"^((?:--[\w-]+=\S+\s+)+)(.*)$", rest)
                rflags = flags_re.group(1).split() if flags_re else []
                body = flags_re.group(2) if flags_re else rest
                cmdline = _subst(body, env_all) if not body.startswith("[") else " ".join(json.loads(body))
                ckey_extra = _h(" ".join(rflags))
            elif ins in ("WORKDIR", "USER", "ENV", "EXPOSE", "ENTRYPOINT", "CMD", "HEALTHCHECK", "LABEL", "VOLUME", "STOPSIGNAL", "SHELL", "ONBUILD", "MAINTAINER"):
                pass
            elif ins == "FROM":
                continue
            else:
                return {"ok": False, "log": log, "error": f"dockerfile parse error on line {line_no}: unknown instruction: {ins}"}
            st["key"] = _h(st["key"], ins, rest, ckey_extra, st["platform"])
            hit = (not no_cache) and st["key"] in cache
            if hit:
                cached = True
                delta = cache[st["key"]].get("delta", delta)
                if ins == "RUN":
                    # replay the file-system effects so later COPY --from / go build see the same tree
                    ok2, _, _, _ = _run_step(state, st, cmdline)
            else:
                if ins == "RUN":
                    ok, out, secs, delta = _run_step(state, st, cmdline)
                    if not ok:
                        log += [label, f"#{n} 0.4 {out.splitlines()[0] if out else ''}"] + [f"#{n} 0.4 {ln}" for ln in out.splitlines()[1:]]
                        log.append(f"#{n} ERROR: process \"/bin/sh -c {body}\" did not complete successfully: exit code: {127 if 'not found' in out else 1}")
                        return {"ok": False, "log": log, "error": f"failed to solve: process \"/bin/sh -c {body}\" did not complete successfully: exit code: {127 if 'not found' in out else 1}", "failed_step": label, "output": out}
                    seconds = float(secs)
                cache[st["key"]] = {"instr": f"{ins} {rest}"[:200], "delta": delta}
            # state-only instructions
            if ins == "WORKDIR":
                st["workdir"] = _norm(_subst(rest, env_all), st["workdir"])
                st["cfg"]["workdir"] = st["workdir"]
                st["fs"].setdefault(st["workdir"], {"dir": True, "mode": "0755", "uid": 0, "gid": 0})
            elif ins == "USER":
                st["cfg"]["user"] = _subst(rest, env_all).strip()
            elif ins == "ENV":
                try:
                    tk = shlex.split(rest)
                except ValueError:
                    tk = rest.split()
                pairs = [t.split("=", 1) for t in tk if "=" in t] if tk and "=" in tk[0] else [[tk[0], " ".join(tk[1:])]]
                for k, v in pairs:
                    st["env"][k] = _subst(v, env_all)
                st["cfg"]["env"] = [f"{k}={v}" for k, v in st["env"].items()]
            elif ins == "LABEL":
                try:
                    for t in shlex.split(rest):
                        if "=" in t:
                            k, _, v = t.partition("=")
                            st["cfg"].setdefault("labels", {})[k] = v
                except ValueError:
                    pass
            elif ins == "EXPOSE":
                for tkn in rest.split():
                    num = tkn.split("/")[0]
                    if num.isdigit() and int(num) not in st["cfg"]["exposed"]:
                        st["cfg"]["exposed"].append(int(num))
            elif ins == "ENTRYPOINT":
                v, shell = _exec_or_shell(rest)
                st["cfg"]["entrypoint"], st["cfg"]["entrypoint_shell"] = v, shell
                st["cfg"]["cmd"] = None if not st["cfg"].get("cmd_locked") else st["cfg"]["cmd"]
            elif ins == "CMD":
                v, shell = _exec_or_shell(rest)
                st["cfg"]["cmd"], st["cfg"]["cmd_shell"], st["cfg"]["cmd_locked"] = v, shell, True
            elif ins == "STOPSIGNAL":
                st["cfg"]["stop_signal"] = rest.strip()
            elif ins == "HEALTHCHECK":
                hc = _parse_healthcheck(rest)
                if hc is None:
                    return {"ok": False, "log": log, "error": f"dockerfile parse error on line {line_no}: HEALTHCHECK requires CMD or NONE"}
                st["cfg"]["healthcheck"] = hc
            elif ins == "VOLUME":
                st["cfg"]["volumes"].append(rest)
            st["size"] += delta
            st["seconds"] += seconds
            log.append(label)
            log.append(f"#{n} CACHED" if cached else f"#{n} DONE {seconds + 0.1:.1f}s")
            st["layers"].append({"instr": f"{ins} {rest}"[:120], "cached": cached, "key": st["key"], "seconds": round(seconds, 1), "size_mb": round(delta, 2)})
        st["name"] = stage_name
        done.append(st)
        secs_all += st["seconds"] if (target is None or si <= names.get(target.lower(), 99)) else 0
        if target and stage_name == target.lower():
            final = st
            break
    final = final or done[-1]
    cfg = final["cfg"]
    cfg.pop("cmd_locked", None)
    if labels:
        cfg.setdefault("labels", {}).update(labels)
    first_tag = tags[0] if tags else "<none>:<none>"
    repo, tag = split_ref(first_tag) if tags else ("<none>", "<none>")
    image = make_image(state, repo, tag, cfg=cfg, fs=final["fs"], bins=sorted(set(final["bins"])), users=final["users"], app=final["app"],
                       size_mb=final["size"], layers=final["layers"], apt=final["apt"], image_id="sha256:" + final["key"], platform=final["platform"], built=True)
    image["musl"] = bool(final.get("musl"))
    image["last_build_seconds"] = round(secs_all, 1)
    log.append(f"#{n + 1} exporting to image")
    log.append(f"#{n + 1} naming to docker.io/library/{first_tag} done")
    r.setdefault("builds", []).append({"tag": first_tag, "image_id": image["id"], "layers": [dict(x) for x in final["layers"]],
                                       "seconds": round(secs_all, 1), "clock": r.get("clock", 0), "stages": len(done), "size_mb": round(final["size"], 1)})
    del r["builds"][:-20]
    return {"ok": True, "log": log, "image": image, "seconds": secs_all}


def add_image(state: dict, image: dict, tags: list[str]) -> None:
    """Install a built image under its tags. Rebuilding identical content only re-tags; a changed image leaves the
    old one dangling, as the daemon does."""
    imgs = state.setdefault("images", [])
    for i, t in enumerate(tags):
        repo, tag = split_ref(t)
        for old in imgs:
            if old["repository"] == repo and old["tag"] == tag and old["id"] != image["id"]:
                old["repository"] = old["tag"] = "<none>"
                old["repoTag"] = "<none>:<none>"
                old["dangling"] = True
        existing = next((x for x in imgs if x["id"] == image["id"] and x["repository"] == repo and x["tag"] == tag), None)
        if existing:
            continue
        if i == 0 and not any(x["id"] == image["id"] and x["repository"] == "<none>" for x in imgs):
            row = copy.deepcopy(image)
        else:
            row = copy.deepcopy(image)
        row.update(repository=repo, tag=tag, repoTag=f"{repo}:{tag}", dangling=False)
        imgs.insert(0, row)
    # drop a dangling duplicate of the same id once it is tagged
    ids_tagged = {x["id"] for x in imgs if not x["dangling"]}
    state["images"] = [x for x in imgs if not (x["dangling"] and x["id"] in ids_tagged)]


_PKG_MB = {"curl": 12, "build-essential": 180, "gcc": 90, "git": 55, "python3": 60, "vim": 40, "procps": 3, "ca-certificates": 1, "jq": 2, "iputils-ping": 1, "dnsutils": 9}


def _ctx_files(state: dict, ctx_prefix: str, dockerfile_name: str) -> dict[str, dict]:
    files = context_files(state)
    ignore_text = (files.get(ctx_prefix + ".dockerignore") or {}).get("content", "")
    patterns = [ln.strip() for ln in ignore_text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    out = {}
    for p, f in files.items():
        if ctx_prefix and not p.startswith(ctx_prefix):
            continue
        rel_p = p[len(ctx_prefix):]
        if p.startswith("/") or rel_p in (".dockerignore",) or rel_p == dockerfile_name or rel_p == "Dockerfile":
            continue
        if _ignored(rel_p, patterns):
            continue
        out[rel_p] = f
    return out


def _node_mb(node: dict) -> float:
    return float(node.get("mb") or max(0.001, len(node.get("content", "")) / 1048576))


