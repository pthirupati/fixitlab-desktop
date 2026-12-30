"""A Redis server and `redis-cli` for the Redis track, following Redis 6.2 (the version RHEL 9 ships) for the commands,
replies and error texts it models.  Anything else is refused by name, never silently accepted.

The running server has its own copy of the configuration (read from /etc/redis/redis.conf when the unit starts, changed by
CONFIG SET, written back by CONFIG REWRITE) and its own dataset.  What a restart loads is kept separately: the RDB snapshot
and the append-only file.  So the real trap holds: turning on `appendonly` in the file and restarting loads an empty AOF.
"""
from __future__ import annotations

import copy
import fnmatch
import hashlib
import shlex

from apps.labs.provisioner.simulation import linux_world, lw_sys
from apps.labs.provisioner.simulation.lw_core import fail, lx, node, ok
from apps.labs.provisioner.simulation.lw_fs import can

CONF = "/etc/redis/redis.conf"
LOG = "/var/log/redis/redis.log"
BASE_MEMORY = 1_000_000
UNIT = ("[Unit]\nDescription=Redis persistent key-value database\nAfter=network.target\n\n[Service]\nType=notify\nUser=redis\nGroup=redis\n"
        "ExecStart=/usr/bin/redis-server /etc/redis/redis.conf\nRestart=on-failure\n\n[Install]\nWantedBy=multi-user.target\n")

DEFAULTS = {
    "bind": "127.0.0.1", "port": "6379", "protected-mode": "yes", "daemonize": "no", "supervised": "no", "pidfile": "/run/redis/redis.pid",
    "logfile": LOG, "dir": "/var/lib/redis", "dbfilename": "dump.rdb", "save": "3600 1 300 100 60 10000", "appendonly": "no",
    "appendfsync": "everysec", "appendfilename": "appendonly.aof", "maxmemory": "0", "maxmemory-policy": "noeviction", "requirepass": "",
    "stop-writes-on-bgsave-error": "yes", "replicaof": "", "timeout": "0", "tcp-keepalive": "300", "loglevel": "notice", "databases": "16",
}
RUNTIME_SETTABLE = {"protected-mode", "dir", "dbfilename", "save", "appendonly", "appendfsync", "maxmemory", "maxmemory-policy", "requirepass",
                    "stop-writes-on-bgsave-error", "timeout", "tcp-keepalive", "loglevel"}
YESNO = {"protected-mode", "daemonize", "appendonly", "stop-writes-on-bgsave-error"}
POLICIES = ("noeviction", "allkeys-lru", "allkeys-lfu", "allkeys-random", "volatile-lru", "volatile-lfu", "volatile-random", "volatile-ttl")

READ = {"get", "exists", "ttl", "type", "keys", "scan", "dbsize", "hget", "hgetall", "lrange", "llen"}
WRITE = {"set", "del", "expire", "persist", "incr", "hset", "lpush", "rpush", "flushall", "flushdb"}
DANGEROUS = {"flushall", "flushdb", "keys", "config", "acl", "save", "bgsave", "replicaof", "slaveof", "info", "lastsave", "role"}
CONNECTION = {"ping", "auth"}
KNOWN = READ | WRITE | DANGEROUS | CONNECTION
NO_KEY = {"ping", "auth", "keys", "scan", "dbsize", "config", "acl", "save", "bgsave", "lastsave", "replicaof", "slaveof", "role",
          "info", "flushall", "flushdb"}


# --------------------------------------------------------------------------- world
def world(state) -> dict:
    return lx(state).get("redis")


def entry(value, *, ex=None, size=None) -> dict:
    kind = "hash" if isinstance(value, dict) else "list" if isinstance(value, list) else "string"
    out = {"t": kind, "v": value, "ex": ex}
    if size:
        out["size"] = size
    return out


def size_of(key: str, item: dict) -> int:
    return item.get("size") or len(key) + len(str(item["v"])) + 64


def used_memory(data: dict) -> int:
    return BASE_MEMORY + sum(size_of(k, v) for k, v in data.items())


def memory(text: str) -> int:
    """'100mb' -> bytes, as redis.conf reads it (k/kb, m/mb, g/gb); ValueError when it is not a memory value."""
    low = str(text).strip().lower()
    for suffix, factor in (("kb", 1024), ("mb", 1024 ** 2), ("gb", 1024 ** 3), ("k", 1000), ("m", 1000 ** 2), ("g", 1000 ** 3), ("b", 1)):
        if low.endswith(suffix) and low[:-len(suffix)].isdigit():
            return int(low[:-len(suffix)]) * factor
    return int(low)


def _valid(name: str, values: list) -> str | None:
    """The normalised value of a directive, or None when Redis would refuse it."""
    if name == "save":
        words = " ".join(values).split()
        if len(words) % 2 or not all(w.isdigit() for w in words):
            return None
        return " ".join(words)
    if name == "bind":
        return " ".join(values) if values else None
    if name == "replicaof":
        return " ".join(values) if len(values) == 2 and values[1].isdigit() else None
    if len(values) != 1:
        return None
    value = values[0]
    if name in YESNO:
        return value.lower() if value.lower() in ("yes", "no") else None
    if name == "maxmemory-policy":
        return value.lower() if value.lower() in POLICIES else None
    if name == "appendfsync":
        return value if value in ("always", "everysec", "no") else None
    if name in ("maxmemory",):
        try:
            return str(memory(value))
        except ValueError:
            return None
    if name in ("port", "timeout", "tcp-keepalive", "databases"):
        return value if value.isdigit() else None
    return value


def parse_config(text: str):
    """({directive: value}, [(user, rules)], None) or (None, None, (line number, line))."""
    conf, users, saves = dict(DEFAULTS), [], []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            words = shlex.split(line)
        except ValueError:
            return None, None, (number, line)
        name, values = words[0].lower(), words[1:]
        if name == "user" and values:
            users.append((values[0], values[1:]))
            continue
        if name == "slaveof":
            name = "replicaof"
        if name not in DEFAULTS:
            return None, None, (number, line)
        if name == "save":
            saves = [] if values == [""] or not values else saves + values
            conf["save"] = " ".join(saves)
            continue
        value = _valid(name, values)
        if value is None:
            return None, None, (number, line)
        conf[name] = value
    return conf, users, None


def log(state, line: str) -> None:
    state.write_file(LOG, (state.read_file(LOG) or "") + line + "\n")


# --------------------------------------------------------------------------- ACL
def new_user() -> dict:
    return {"on": False, "nopass": False, "passwords": [], "keys": [], "commands": ["-@all"]}


def _digest(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def apply_rules(user: dict, rules: list) -> str | None:
    """Apply ACL SETUSER rules; the offending rule when one is not valid."""
    for rule in rules:
        low = rule.lower()
        if low == "on":
            user["on"] = True
        elif low == "off":
            user["on"] = False
        elif low == "nopass":
            user["nopass"], user["passwords"] = True, []
        elif low == "resetpass":
            user["nopass"], user["passwords"] = False, []
        elif low == "reset":
            user.update(new_user())
        elif low == "allkeys":
            user["keys"] = ["*"]
        elif low == "resetkeys":
            user["keys"] = []
        elif low == "allcommands":
            user["commands"] = ["+@all"]
        elif low == "nocommands":
            user["commands"] = ["-@all"]
        elif rule.startswith(">"):
            user["nopass"] = False
            user["passwords"].append(_digest(rule[1:]))
        elif rule.startswith("#") and len(rule) == 65:
            user["passwords"].append(rule[1:])
        elif rule.startswith("~"):
            user["keys"].append(rule[1:])
        elif low in ("+@all", "-@all"):
            user["commands"] = [low]
        elif low[:1] in "+-" and (low[1:] in KNOWN or low[1:] in ("@read", "@write", "@dangerous", "@connection")):
            user["commands"].append(low)
        elif low.startswith("&") or low in ("allchannels", "resetchannels"):
            continue
        else:
            return rule
    return None


def allowed(user: dict, command: str) -> bool:
    groups = {"@read": READ, "@write": WRITE, "@dangerous": DANGEROUS, "@connection": CONNECTION, "@all": KNOWN}
    result = False
    for rule in user["commands"]:
        sign, name = rule[0], rule[1:]
        if name == command or command in groups.get(name, ()):
            result = sign == "+"
    return result


def describe(name: str, user: dict) -> str:
    words = ["on" if user["on"] else "off"]
    words += ["nopass"] if user["nopass"] else [f"#{h}" for h in user["passwords"]]
    words += [f"~{p}" for p in user["keys"]] + ["&*"] + user["commands"]
    return f"user {name} " + " ".join(words)


def users_from(conf: dict, lines: list) -> dict:
    users = {"default": {"on": True, "nopass": True, "passwords": [], "keys": ["*"], "commands": ["+@all"]}}
    if conf["requirepass"]:
        users["default"].update(nopass=False, passwords=[_digest(conf["requirepass"])])
    for name, rules in lines:
        user = users.get(name) if name == "default" else new_user()
        apply_rules(user, rules)
        users[name] = user
    return users


# --------------------------------------------------------------------------- the unit
def _save_rdb(state, w: dict) -> bool:
    run = w["run"]
    writable = node(state, run["dir"]) is not None and can(state, "redis", run["dir"], "w")
    if not writable:
        log(state, f"# Failed opening the RDB file {run['dbfilename']} (in server root dir {run['dir']}) for saving: Permission denied")
        w["bgsave_ok"] = False
        return False
    w["rdb"] = copy.deepcopy(w["data"])
    w["bgsave_ok"] = True
    log(state, "* DB saved on disk")
    return True


def start_hook(state, shell):
    w = world(state)
    if w is None:
        return None
    if w.get("run") and w["run"].get("save"):  # the process being replaced saves on SIGTERM when save points are set
        _save_rdb(state, w)
    conf, users, bad = parse_config(state.read_file(CONF) or "")
    if bad:
        journal = ["*** FATAL CONFIG FILE ERROR (Redis 6.2.7) ***", f"Reading the configuration file, at line {bad[0]}", f">>> '{bad[1]}'",
                   "Bad directive or wrong number of arguments"]
        for line in journal:
            log(state, line)
        w["run"] = None
        return {"status": "1/FAILURE", "journal": journal, "ident": "redis-server"}
    w["run"], w["users"] = conf, users_from(conf, users)
    w["bgsave_ok"] = True
    source = w["aof"] if conf["appendonly"] == "yes" else w["rdb"]
    w["data"] = copy.deepcopy(source)
    log(state, f"* DB loaded from {'append only file' if conf['appendonly'] == 'yes' else 'disk'}: {len(w['data'])} keys")
    return None


def install_world(state, config: str, data: dict, *, running: bool = True, aof: dict | None = None) -> None:
    """Put a Redis server with `data` on the host: unit, user, directories, configuration and (usually) a running process."""
    from apps.labs.provisioner.simulation.linux_labs import add_unit, add_user, mkdir, mkfile, start_unit
    add_user(state, "redis", system=True)
    for folder in ("/etc/redis", "/var/lib/redis", "/var/log/redis"):
        mkdir(state, folder, "750", "redis")
    mkfile(state, "/usr/bin/redis-server", "#!/bin/sh\n", "755")
    mkfile(state, "/usr/bin/redis-cli", "#!/bin/sh\n", "755")
    mkfile(state, CONF, config, "640", "redis")
    mkfile(state, LOG, "", "640", "redis")
    lx(state)["redis"] = {"run": None, "users": {}, "data": {}, "rdb": copy.deepcopy(data), "aof": copy.deepcopy(aof or {}),
                          "bgsave_ok": True}
    add_unit(state, "redis", UNIT, enabled="enabled" if running else "disabled")
    if running:
        start_unit(state, "redis")


def running(state) -> bool:
    w, svc = world(state), state.services.get("redis")
    return bool(w and w.get("run") and svc is not None and svc.active == "active")


# --------------------------------------------------------------------------- redis-cli
class Reply:
    def __init__(self, kind: str, value=None):
        self.kind, self.value = kind, value


def status(text):
    return Reply("status", text)


def error(text):
    return Reply("error", text)


def render(reply: Reply, raw: bool) -> str:
    kind, value = reply.kind, reply.value
    if kind == "status":
        return value
    if kind == "error":
        return value if raw else f"(error) {value}"
    if kind == "int":
        return str(value) if raw else f"(integer) {value}"
    if kind == "bulk":
        if value is None:
            return "" if raw else "(nil)"
        return value if raw else '"' + str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    if kind == "text":
        return value
    if not value:
        return "" if raw else "(empty array)"
    if raw:
        return "\n".join(str(v) for v in value)
    width = len(str(len(value)))
    return "\n".join(f'{i:>{width}}) "{v}"' for i, v in enumerate(value, 1))


def _denied_for_memory(state, w) -> Reply | None:
    run, data = w["run"], w["data"]
    if run["save"] and run["stop-writes-on-bgsave-error"] == "yes" and not w["bgsave_ok"]:
        return error("MISCONF Redis is configured to save RDB snapshots, but it is currently not able to persist on disk. Commands that "
                     "may modify the data set are disabled, because this instance is configured to report errors during writes if RDB "
                     "snapshotting fails (stop-writes-on-bgsave-error option). Please check the Redis logs for details about the RDB error.")
    limit = int(run["maxmemory"])
    if not limit or used_memory(data) <= limit:
        return None
    policy = run["maxmemory-policy"]
    if policy != "noeviction":
        for key in list(data):
            if used_memory(data) <= limit:
                break
            if policy.startswith("allkeys") or data[key]["ex"] is not None:
                del data[key]
                w["evicted"] = w.get("evicted", 0) + 1
    if used_memory(data) <= limit:
        return None
    return error("OOM command not allowed when used memory > 'maxmemory'.")


def _config(state, w, args) -> Reply:
    run = w["run"]
    if not args:
        return error("ERR wrong number of arguments for 'config' command")
    verb = args[0].lower()
    if verb == "get" and len(args) == 2:
        pairs = []
        for name in sorted(run):
            if fnmatch.fnmatch(name, args[1].lower()):
                pairs += [name, run[name]]
        return Reply("array", pairs)
    if verb == "set" and len(args) == 3:
        name = args[1].lower()
        if name not in RUNTIME_SETTABLE:
            return error(f"ERR Unsupported CONFIG parameter: {name}")
        value = _valid(name, [args[2]])
        if value is None:
            return error(f"ERR Invalid argument '{args[2]}' for CONFIG SET '{name}'")
        if name == "appendonly" and value == "yes" and run[name] != "yes":
            w["aof"] = copy.deepcopy(w["data"])  # enabling AOF on a live server writes the current dataset into it
        run[name] = value
        if name == "requirepass":
            w["users"]["default"].update(nopass=not value, passwords=[_digest(value)] if value else [])
        if name == "save" and not value:
            w["bgsave_ok"] = True
        return status("OK")
    if verb == "rewrite" and len(args) == 1:
        if not can(state, "redis", CONF, "w"):
            return error("ERR Rewriting config file: Permission denied")
        _rewrite(state, w)
        return status("OK")
    return error(f"ERR Unknown subcommand or wrong number of arguments for '{args[0]}'. Try CONFIG HELP.")


def _rewrite(state, w) -> None:
    """Change the lines of directives that differ, keep the rest, append what was not in the file (as Redis does)."""
    run, written, out = w["run"], set(), []
    for raw in (state.read_file(CONF) or "").splitlines():
        words = raw.split()
        name = words[0].lower() if words else ""
        name = "replicaof" if name == "slaveof" else name
        if name == "user":
            continue
        if name in DEFAULTS:
            if name in written:
                continue
            written.add(name)
            if name == "replicaof" and not run[name]:
                continue
            out.append(f'{name} ""' if run[name] == "" else f"{name} {run[name]}")
        else:
            out.append(raw)
    extra = [f"{k} {v}" for k, v in run.items() if k not in written and v != DEFAULTS[k] and v != ""]
    extra += [describe(name, user) for name, user in w["users"].items() if name != "default" or user["commands"] != ["+@all"]]
    state.write_file(CONF, "\n".join(out + extra) + "\n")


def _acl(w, me: str, args) -> Reply:
    users = w["users"]
    verb = args[0].lower() if args else ""
    if verb == "whoami":
        return Reply("bulk", me)
    if verb == "list":
        return Reply("array", [describe(n, u) for n, u in users.items()])
    if verb == "setuser" and len(args) >= 2:
        user = copy.deepcopy(users.get(args[1]) or new_user())
        bad = apply_rules(user, args[2:])
        if bad is not None:
            return error(f"ERR Error in ACL SETUSER modifier '{bad}': Syntax error")
        users[args[1]] = user
        return status("OK")
    if verb == "getuser" and len(args) == 2:
        user = users.get(args[1])
        return Reply("bulk", None) if user is None else Reply("text", describe(args[1], user))
    if verb == "deluser" and len(args) >= 2:
        if "default" in args[1:]:
            return error("ERR The 'default' user cannot be removed")
        return Reply("int", sum(1 for n in args[1:] if users.pop(n, None)))
    return error(f"ERR Unknown subcommand or wrong number of arguments for '{args[0] if args else ''}'. Try ACL HELP.")


def _info(state, w, section: str) -> Reply:
    run, data = w["run"], w["data"]
    role = "slave" if run["replicaof"] else "master"
    sections = {
        "server": ["redis_version:6.2.7", f"tcp_port:{run['port']}", f"config_file:{CONF}"],
        "memory": [f"used_memory:{used_memory(data)}", f"maxmemory:{run['maxmemory']}", f"maxmemory_policy:{run['maxmemory-policy']}"],
        "persistence": [f"rdb_last_bgsave_status:{'ok' if w['bgsave_ok'] else 'err'}", f"aof_enabled:{1 if run['appendonly'] == 'yes' else 0}"],
        "stats": [f"evicted_keys:{w.get('evicted', 0)}"],
        "replication": [f"role:{role}"] + ([f"master_host:{run['replicaof'].split()[0]}", f"master_port:{run['replicaof'].split()[1]}",
                                            "master_link_status:down"] if role == "slave" else ["connected_slaves:0"]),
        "keyspace": [f"db0:keys={len(data)},expires={sum(1 for v in data.values() if v['ex'] is not None)}"] if data else [],
    }
    if section and section not in sections:
        return Reply("text", "")
    picked = [section] if section else list(sections)
    return Reply("text", "\n\n".join(f"# {name.title()}\n" + "\n".join(sections[name]) for name in picked))


def execute(state, w, me: str, command: str, args: list) -> Reply:
    data = w["data"]
    arity = {"get": 1, "ttl": 1, "type": 1, "persist": 1, "incr": 1, "expire": 2, "hget": 2, "hgetall": 1, "lrange": 3, "llen": 1,
             "keys": 1, "dbsize": 0, "save": 0, "bgsave": 0, "lastsave": 0, "role": 0}
    if command in arity and len(args) != arity[command]:
        return error(f"ERR wrong number of arguments for '{command}' command")
    if command in ("set", "del", "exists", "hset", "lpush", "rpush") and len(args) < (2 if command in ("set", "hset", "lpush", "rpush") else 1):
        return error(f"ERR wrong number of arguments for '{command}' command")
    if command in WRITE:
        if w["run"]["replicaof"]:
            return error("READONLY You can't write against a read only replica.")
        if command in ("set", "incr", "hset", "lpush", "rpush"):
            refused = _denied_for_memory(state, w)
            if refused:
                return refused
    key = args[0] if args else ""
    item = data.get(key)
    if command in ("get", "incr") and item and item["t"] != "string" or command in ("hget", "hgetall", "hset") and item and item["t"] != "hash" \
            or command in ("lrange", "llen", "lpush", "rpush") and item and item["t"] != "list":
        return error("WRONGTYPE Operation against a key holding the wrong kind of value")
    reply = _run(state, w, me, command, args, key, item)
    if command in WRITE and reply.kind != "error" and w["run"]["appendonly"] == "yes":
        w["aof"] = copy.deepcopy(data)
    return reply


def _run(state, w, me, command, args, key, item) -> Reply:
    data = w["data"]
    if command == "get":
        return Reply("bulk", item["v"] if item else None)
    if command == "set":
        options, ex, i = [a.lower() for a in args[2:]], None, 0
        keep = nx = xx = False
        while i < len(options):
            if options[i] in ("ex", "px") and i + 1 < len(options) and options[i + 1].isdigit() and int(options[i + 1]) > 0:
                ex = int(options[i + 1]) // (1000 if options[i] == "px" else 1)
                i += 2
                continue
            if options[i] not in ("nx", "xx", "keepttl"):
                return error("ERR syntax error")
            nx, xx, keep = nx or options[i] == "nx", xx or options[i] == "xx", keep or options[i] == "keepttl"
            i += 1
        if (nx and item) or (xx and not item):
            return Reply("bulk", None)
        data.pop(key, None)
        data[key] = entry(args[1], ex=item["ex"] if keep and item else ex)
        return status("OK")
    if command == "del":
        return Reply("int", sum(1 for k in args if data.pop(k, None) is not None))
    if command == "exists":
        return Reply("int", sum(1 for k in args if k in data))
    if command == "ttl":
        return Reply("int", -2 if item is None else -1 if item["ex"] is None else item["ex"])
    if command == "expire":
        if not args[1].lstrip("-").isdigit():
            return error("ERR value is not an integer or out of range")
        if item is None:
            return Reply("int", 0)
        if int(args[1]) <= 0:
            del data[key]
        else:
            item["ex"] = int(args[1])
        return Reply("int", 1)
    if command == "persist":
        had = bool(item and item["ex"] is not None)
        if had:
            item["ex"] = None
        return Reply("int", int(had))
    if command == "type":
        return status(item["t"] if item else "none")
    if command == "incr":
        text = item["v"] if item else "0"
        if not str(text).lstrip("-").isdigit():
            return error("ERR value is not an integer or out of range")
        data[key] = entry(str(int(text) + 1), ex=item["ex"] if item else None)
        return Reply("int", int(text) + 1)
    if command == "hset":
        if len(args) % 2 != 1:
            return error("ERR wrong number of arguments for 'hset' command")
        fields = dict(item["v"]) if item else {}
        added = sum(1 for f in args[1::2] if f not in fields)
        fields.update(zip(args[1::2], args[2::2]))
        data[key] = entry(fields, ex=item["ex"] if item else None)
        return Reply("int", added)
    if command == "hget":
        return Reply("bulk", item["v"].get(args[1]) if item else None)
    if command == "hgetall":
        return Reply("array", [x for pair in (item["v"].items() if item else []) for x in pair])
    if command in ("lpush", "rpush"):
        values = list(item["v"]) if item else []
        for value in args[1:]:
            values.insert(0, value) if command == "lpush" else values.append(value)
        data[key] = entry(values, ex=item["ex"] if item else None)
        return Reply("int", len(values))
    if command == "llen":
        return Reply("int", len(item["v"]) if item else 0)
    if command == "lrange":
        try:
            start, stop = int(args[1]), int(args[2])
        except ValueError:
            return error("ERR value is not an integer or out of range")
        values = item["v"] if item else []
        return Reply("array", values[start if start >= 0 else max(len(values) + start, 0): (stop + 1) or None])
    if command == "keys":
        return Reply("array", [k for k in data if fnmatch.fnmatchcase(k, args[0])])
    if command == "scan":
        if not args or args[0] != "0":
            return error("ERR invalid cursor")
        pattern = args[[a.lower() for a in args].index("match") + 1] if "match" in [a.lower() for a in args] else "*"
        return Reply("text", "\n".join(['1) "0"', "2) " + render(Reply("array", [k for k in data if fnmatch.fnmatchcase(k, pattern)]), False)]))
    if command == "dbsize":
        return Reply("int", len(data))
    if command in ("flushall", "flushdb"):
        data.clear()
        return status("OK")
    if command == "save":
        return status("OK") if _save_rdb(state, w) else error("ERR")
    if command == "bgsave":
        _save_rdb(state, w)
        return status("Background saving started")
    if command == "lastsave":
        return Reply("int", 1793000000)
    if command in ("replicaof", "slaveof"):
        if len(args) != 2:
            return error(f"ERR wrong number of arguments for '{command}' command")
        if [a.lower() for a in args] == ["no", "one"]:
            w["run"]["replicaof"] = ""
        elif args[1].isdigit():
            w["run"]["replicaof"] = f"{args[0]} {args[1]}"
        else:
            return error("ERR value is not an integer or out of range")
        return status("OK")
    if command == "role":
        return Reply("array", ["slave", *w["run"]["replicaof"].split(), "connect"] if w["run"]["replicaof"] else ["master", 0])
    if command == "info":
        return _info(state, w, args[0].lower() if args else "")
    if command == "config":
        return _config(state, w, args)
    if command == "acl":
        return _acl(w, me, args)
    return error(f"ERR '{command}' is not modelled in this lab")


def cmd_redis_cli(shell, argv):
    state = shell.state
    w = world(state)
    if w is None:
        return None
    host, port, user, password, raw, i = "127.0.0.1", "6379", "default", None, False, 0
    while i < len(argv) and argv[i].startswith("-"):
        flag = argv[i]
        if flag in ("-h", "-p", "-a", "--pass", "--user", "-n") and i + 1 < len(argv):
            value = argv[i + 1]
            host, port = (value if flag == "-h" else host), (value if flag == "-p" else port)
            user = value if flag == "--user" else user
            password = value if flag in ("-a", "--pass") else password
            i += 2
            continue
        if flag == "--raw":
            raw = True
        elif flag not in ("--no-raw", "--no-auth-warning"):
            return fail(f"Unrecognized option or bad number of args for: '{flag}'", 1)
        i += 1
    words = argv[i:]
    local = ["127.0.0.1", "localhost"] + (w["run"]["bind"].split() if w.get("run") else [])
    if not running(state) or host not in local or port != w["run"]["port"]:
        return fail(f"Could not connect to Redis at {host}:{port}: Connection refused", 1)
    if not words:
        return fail("The interactive redis-cli prompt is not available here: give the command on the redis-cli line.", 1)
    command, args = words[0].lower(), words[1:]
    users = w["users"]
    identity = None
    if password is not None:
        account = users.get(user)
        if account and account["on"] and (account["nopass"] or _digest(password) in account["passwords"]):
            identity = user
    elif users["default"]["on"] and users["default"]["nopass"]:
        identity = "default"
    notes = []
    if password is not None and identity is None:
        notes.append("Warning: AUTH failed" if raw else "AUTH failed: WRONGPASS invalid username-password pair or user is disabled.")
    if command == "auth":
        name, secret = (args[0], args[1]) if len(args) == 2 else ("default", args[0] if args else "")
        account = users.get(name)
        good = bool(account and account["on"] and (_digest(secret) in account["passwords"]))
        reply = status("OK") if good else error("WRONGPASS invalid username-password pair or user is disabled.")
    elif command not in KNOWN:
        reply = error(f"ERR unknown command `{words[0]}`, with args beginning with: " + "".join(f"`{a}`, " for a in args))
    elif identity is None:
        reply = error("NOAUTH Authentication required.")
    elif not allowed(users[identity], command):
        reply = error(f"NOPERM this user has no permissions to run the '{command}' command or its subcommand")
    elif command not in NO_KEY and args and not all(
            any(fnmatch.fnmatchcase(k, p) for p in users[identity]["keys"])
            for k in (args if command in ("del", "exists") else args[:1])):
        reply = error("NOPERM this user has no permissions to access one of the keys used as arguments")
    elif command == "ping":
        reply = status(args[0] if args else "PONG")
    else:
        reply = execute(state, w, identity, command, args)
    out = "\n".join([*notes, render(reply, raw)])
    return ok(out)  # redis-cli exits 0 after an error reply; only a failed connection exits 1


def _cmd_redis_server(shell, argv):
    if world(shell.state) is None:
        return None
    if argv in (["--version"], ["-v"]):
        return ok("Redis server v=6.2.7 sha=00000000:0 malloc=jemalloc-5.1.0 bits=64")
    return fail("redis-server is started by systemd here: use systemctl (start, restart, status).", 1)


def _chain(name, fn):
    old = linux_world.HANDLERS.get(name)

    def handler(shell, args):
        out = fn(shell, args)
        return old(shell, args) if out is None and old is not None else out

    linux_world.HANDLERS[name] = handler


_chain("redis-cli", cmd_redis_cli)
_chain("redis-server", _cmd_redis_server)
_old_start = lw_sys.START_HOOKS.get("redis")
lw_sys.START_HOOKS["redis"] = lambda state, shell: (start_hook(state, shell) if world(state) is not None
                                                    else _old_start(state, shell) if _old_start else None)
