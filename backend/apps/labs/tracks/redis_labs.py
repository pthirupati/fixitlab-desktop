"""Redis track: faults in a running Redis server (redis_engine.py), graded on the server's running configuration,
the file it will read at the next start, and its dataset."""
from __future__ import annotations

import hashlib

from apps.labs.provisioner.simulation.linux_labs import mkdir, mkfile, start_unit
from apps.labs.provisioner.simulation.lw_core import node, owner_of

from . import redis_engine as R
from .common import lab

LIMITS = [
    "redis-cli takes one command per line (no interactive prompt); strings, hashes, lists, expiry, CONFIG, ACL, persistence and "
    "replication role are modelled. Streams, sets, sorted sets, pub/sub, Lua, clustering and Sentinel are not.",
    "Memory use is counted from the stored values; eviction removes the oldest eligible keys, not a sampled LRU.",
]


def conf(*extra: str) -> str:
    return "\n".join(["# Redis for the web tier", "bind 127.0.0.1 10.20.0.15", "port 6379", "daemonize no", "pidfile /run/redis/redis.pid",
                      f"logfile {R.LOG}", "dir /var/lib/redis", *extra]) + "\n"


def data_set(prefix: str, count: int, *, ex=None, size=None) -> dict:
    return {f"{prefix}:{i}": R.entry(f"v{i}", ex=ex, size=size) for i in range(1, count + 1)}


def run(state) -> dict:
    return R.world(state)["run"] or {}


def saved(state) -> dict:
    """What the configuration file says: what the next start will use."""
    parsed, users, bad = R.parse_config(state.read_file(R.CONF) or "")
    return {} if bad else {**parsed, "_users": users}


def data(state) -> dict:
    return R.world(state)["data"]


def up(state):
    return R.running(state), "redis is not running"


def both(state, name: str, value: str):
    """A setting that is in force now and survives a restart."""
    if not R.running(state):
        return False, "redis is not running"
    if run(state).get(name) != value:
        return False, f"the running server's {name} is '{run(state).get(name)}'"
    return saved(state).get(name) == value, f"{R.CONF} would not give {name} {value} after a restart"


def intact(state, seeded: dict):
    have = data(state)
    missing = [k for k, v in seeded.items() if k not in have or have[k]["v"] != v["v"]]
    return not missing, f"{len(missing)} of the keys that were there are gone or changed (first: {missing[:1]})"


# =========================================================================== 1: the server will not start
START_DATA = data_set("catalog", 6)


def _start_setup(state):
    R.install_world(state, conf("maxmemroy 64mb", "maxmemory-policy allkeyslru"), START_DATA, running=False)
    start_unit(state, "redis")  # the failed start the ticket is about, with its journal


def _start_up(state):
    if not R.running(state):
        return False, "redis is not running"
    return state.services["redis"].enabled == "enabled", "redis will not start at boot"


def _start_limit(state):
    return both(state, "maxmemory", str(64 * 1024 ** 2))


def _start_policy(state):
    return both(state, "maxmemory-policy", "allkeys-lru")


def _start_safe(state):
    if R.world(state)["rdb"].keys() < START_DATA.keys():
        return False, "the snapshot on disk lost keys"
    return saved(state).get("bind", "127.0.0.1 10.20.0.15") == "127.0.0.1 10.20.0.15", "the bind addresses were changed"


lab("kv-config-wont-start", "redis", "easy", "Redis Will Not Start After a Config Change",
    summary="Read Redis's own fatal config error, fix the directives and start the cache with its data.",
    ticket="Last night's change was meant to cap the cache at 64mb and evict the least recently used keys across all keys. Redis has not started "
           "since. Get it running, enabled at boot, with that limit and policy.",
    symptom="redis.service is failed; the shop shows no catalogue.",
    objectives=["redis is running and enabled", "maxmemory is 64mb", "The eviction policy is allkeys-lru", "The cached data is loaded"],
    hints=["`systemctl status redis` then `journalctl -u redis` shows Redis's FATAL CONFIG FILE ERROR with the line it stopped on.",
           "Fix /etc/redis/redis.conf one error at a time: Redis stops at the first bad line.",
           "The directive is spelled maxmemory, and the policy names have hyphens: see the comments in any stock redis.conf.",
           "maxmemory 64mb and maxmemory-policy allkeys-lru, then `systemctl enable --now redis`.",
           "sed -i 's/^maxmemroy /maxmemory /; s/allkeyslru/allkeys-lru/' /etc/redis/redis.conf; systemctl enable --now redis."],
    solution="Correct the misspelt directive and the policy name, then enable and start redis.",
    tags=["redis", "startup", "configuration"], learn=["Reading Redis config errors in the journal", "maxmemory and eviction policies"],
    setup=_start_setup, tasks=[("redis is running and enabled at boot", _start_up), ("maxmemory is 64mb now and after a restart", _start_limit),
                               ("Eviction is allkeys-lru now and after a restart", _start_policy)],
    constraint=("The stored data and the bind addresses are unchanged", _start_safe),
    fix=["sed -i 's/^maxmemroy /maxmemory /; s/allkeyslru/allkeys-lru/' /etc/redis/redis.conf", "systemctl enable --now redis", "redis-cli dbsize"],
    limits=LIMITS,
    partial=[["sed -i 's/^maxmemroy /maxmemory /' /etc/redis/redis.conf", "systemctl enable --now redis"],
             ["sed -i '/^maxmem/d' /etc/redis/redis.conf", "systemctl enable --now redis"]],
    damage=[["sed -i 's/^bind .*/bind 0.0.0.0/' /etc/redis/redis.conf"]])


# =========================================================================== 2: OOM, noeviction on a cache
OOM_DATA = {**data_set("page", 12, size=100_000), **data_set("config", 3)}
OOM_LIMIT = "maxmemory 2mb"


def _oom_setup(state):
    R.install_world(state, conf(OOM_LIMIT, "maxmemory-policy noeviction"), OOM_DATA)


def _oom_policy(state):
    if not R.running(state):
        return False, "redis is not running"
    policy = run(state).get("maxmemory-policy")
    return policy in ("allkeys-lru", "allkeys-lfu"), f"the running policy is {policy}: a cache full of keys without expiry needs allkeys-lru"


def _oom_persisted(state):
    ok, why = _oom_policy(state)
    if not ok:
        return False, why
    return saved(state).get("maxmemory-policy") == run(state)["maxmemory-policy"], "redis.conf still has the old policy"


def _oom_write(state):
    item = data(state).get("feature:checkout") if R.running(state) else None
    return bool(item and item["v"] == "on"), "the key feature:checkout is not set to on"


def _oom_safe(state):
    if not R.running(state) or run(state).get("maxmemory") != str(2 * 1024 ** 2):
        return False, "the 2mb memory limit of this host's budget was changed (or redis is down)"
    kept = [k for k in OOM_DATA if k in data(state)]
    return len(kept) >= 8 and all(f"config:{i}" in data(state) for i in range(1, 4)), "the cache was flushed instead of evicting old pages"


lab("kv-oom-noeviction", "redis", "medium", "The Cache Rejects Writes With OOM",
    summary="Give a full cache an eviction policy that lets new writes in, without raising the memory limit.",
    ticket="Every write to Redis fails with 'OOM command not allowed'. This instance is a cache with a 2mb budget that must not grow. Make it "
           "evict old entries, make that survive a restart, and set the key feature:checkout to on for the pending release.",
    symptom="(error) OOM command not allowed when used memory > 'maxmemory'.",
    objectives=["An eviction policy that works for keys without expiry", "The policy survives a restart", "feature:checkout is on"],
    hints=["`redis-cli info memory` compares used_memory with maxmemory and names the policy.",
           "noeviction refuses writes when full. These cached keys have no expiry, so volatile-* policies would find nothing to evict.",
           "`redis-cli config set maxmemory-policy allkeys-lru` changes the running server.",
           "`redis-cli config rewrite` writes the running settings into redis.conf.",
           "redis-cli config set maxmemory-policy allkeys-lru; redis-cli config rewrite; redis-cli set feature:checkout on."],
    solution="Set the policy to allkeys-lru, rewrite the configuration and write the key.",
    tags=["redis", "memory", "eviction"], learn=["used_memory and maxmemory", "Why volatile-* needs expiries", "CONFIG REWRITE"],
    setup=_oom_setup, tasks=[("The running server evicts across all keys", _oom_policy), ("The policy is in redis.conf", _oom_persisted),
                             ("feature:checkout is set to on", _oom_write)],
    constraint=("The limit is still 2mb and the cache was not flushed", _oom_safe),
    fix=["redis-cli info memory", "redis-cli config set maxmemory-policy allkeys-lru", "redis-cli config rewrite",
         "redis-cli set feature:checkout on"], limits=LIMITS,
    partial=[["redis-cli config set maxmemory-policy allkeys-lru", "redis-cli set feature:checkout on"],
             ["redis-cli config set maxmemory-policy volatile-lru", "redis-cli config rewrite", "redis-cli set feature:checkout on"]],
    damage=[["redis-cli config set maxmemory 100mb"]])


# =========================================================================== 3: turn on AOF without losing data
AOF_DATA = data_set("order", 8)


def _aof_setup(state):
    R.install_world(state, conf('save ""', "appendonly no"), AOF_DATA)


def _aof_on(state):
    if not R.running(state):
        return False, "redis is not running"
    return run(state).get("appendonly") == "yes", "appendonly is off on the running server"


def _aof_saved(state):
    ok, why = _aof_on(state)
    if not ok:
        return False, why
    return saved(state).get("appendonly") == "yes", "redis.conf does not enable appendonly"


def _aof_durable(state):
    ok, why = _aof_saved(state)
    if not ok:
        return False, why
    lost = [k for k in AOF_DATA if k not in R.world(state)["aof"]]
    return not lost, f"a restart would load an append-only file without {len(lost)} of the orders"


def _aof_safe(state):
    return intact(state, AOF_DATA) if R.running(state) else (False, "redis was left stopped")


lab("kv-enable-aof-safely", "redis", "hard", "Make the Order Queue Durable Without Losing It",
    summary="Enable the append-only file on a live server that has no persistence, keeping every key.",
    ticket="Redis holds 8 queued orders and has persistence switched off: a reboot would lose them. Turn on the append-only file so they survive "
           "a restart. Losing even one order is an incident of its own.",
    symptom="`redis-cli config get appendonly` says no, and save is empty.",
    objectives=["appendonly is on in the running server", "redis.conf keeps it on", "The append-only file holds every order"],
    hints=["`redis-cli config get save` and `config get appendonly` show that nothing is being written to disk.",
           "Think about what a restart loads once appendonly is yes: the append-only file, which does not exist yet.",
           "So do not edit redis.conf and restart. Enable it on the running server first: it writes the current data into the new file.",
           "`redis-cli config set appendonly yes`, then `redis-cli config rewrite`.",
           "redis-cli config set appendonly yes; redis-cli config rewrite; systemctl restart redis; redis-cli dbsize."],
    solution="CONFIG SET appendonly yes on the live server, CONFIG REWRITE, then it is safe to restart.",
    tags=["redis", "persistence", "aof"], learn=["Why editing the file and restarting loses the data", "RDB and AOF"],
    setup=_aof_setup, tasks=[("The running server appends to the file", _aof_on), ("redis.conf keeps appendonly on", _aof_saved),
                             ("A restart would load every order", _aof_durable)],
    constraint=("All eight orders are still in the server", _aof_safe),
    fix=["redis-cli config get appendonly", "redis-cli config set appendonly yes", "redis-cli config rewrite", "systemctl restart redis",
         "redis-cli dbsize"], limits=LIMITS,
    partial=[["redis-cli config set appendonly yes"],
             ["sed -i 's/^appendonly no/appendonly yes/' /etc/redis/redis.conf", "systemctl restart redis"]],
    damage=[["redis-cli flushall"]])


# =========================================================================== 4: MISCONF, snapshots failing
SNAP_DATA = {"orders:last_id": R.entry("5000"), **data_set("cart", 4)}


def _snap_setup(state):
    R.install_world(state, conf("save 900 1 300 10"), SNAP_DATA)
    mkdir(state, "/var/lib/redis", "755", "root")  # restored by root from a backup
    R.world(state)["bgsave_ok"] = False
    R.log(state, "# Failed opening the RDB file dump.rdb (in server root dir /var/lib/redis) for saving: Permission denied")


def _snap_owner(state):
    return owner_of(state, "/var/lib/redis")[0] == "redis", "/var/lib/redis is not owned by the redis user"


def _snap_saved(state):
    ok, why = _snap_owner(state)
    if not ok:
        return False, why
    return R.world(state)["bgsave_ok"] and "orders:last_id" in R.world(state)["rdb"], "no snapshot has succeeded since the fix"


def _snap_write(state):
    item = data(state).get("orders:last_id") if R.running(state) else None
    return bool(item and item["v"] == "5001" and R.world(state)["bgsave_ok"]), "orders:last_id has not advanced to 5001"


def _snap_safe(state):
    run_cfg = run(state)
    if run_cfg.get("stop-writes-on-bgsave-error") != "yes" or not run_cfg.get("save"):
        return False, "the safety setting or the snapshot schedule was switched off instead of fixing the cause"
    if (node(state, "/var/lib/redis") or {}).get("mode") == "777":
        return False, "the data directory was made world-writable"
    return all(k in data(state) for k in SNAP_DATA), "keys were lost"


lab("kv-misconf-snapshot-fails", "redis", "medium", "Writes Fail With MISCONF Since the Restore",
    summary="Find why Redis cannot write its snapshot and restore writes without switching off the protection.",
    ticket="Since the data directory was restored, every write returns MISCONF. Fix the cause, confirm a snapshot succeeds, then set "
           "orders:last_id to 5001. Disabling stop-writes-on-bgsave-error is not an acceptable fix.",
    symptom="(error) MISCONF Redis is configured to save RDB snapshots, but it is currently not able to persist on disk.",
    objectives=["The redis user can write its data directory", "A background save succeeds", "orders:last_id is 5001"],
    hints=["MISCONF means the last save to disk failed. /var/log/redis/redis.log says why.",
           "Check who owns the directory in the log line: `ls -ld /var/lib/redis`.",
           "The service runs as User=redis. Give it the directory back; do not open it to everyone.",
           "After the fix, `redis-cli bgsave` takes a new snapshot and clears the error state.",
           "chown redis:redis /var/lib/redis; redis-cli bgsave; redis-cli set orders:last_id 5001."],
    solution="Give /var/lib/redis back to the redis user, run BGSAVE and write the key.",
    tags=["redis", "persistence", "permissions"], learn=["stop-writes-on-bgsave-error", "Reading the Redis log"],
    setup=_snap_setup, tasks=[("The data directory belongs to redis", _snap_owner), ("A snapshot succeeds", _snap_saved),
                              ("orders:last_id is 5001", _snap_write)],
    constraint=("Snapshots and their safety check are still on, and no key was lost", _snap_safe),
    fix=["ls -ld /var/lib/redis", "chown redis:redis /var/lib/redis", "redis-cli bgsave", "redis-cli set orders:last_id 5001"], limits=LIMITS,
    partial=[["redis-cli config set stop-writes-on-bgsave-error no", "redis-cli set orders:last_id 5001"],
             ["chown redis:redis /var/lib/redis"]],
    damage=[["chmod 777 /var/lib/redis"]])


# =========================================================================== 5: promote a replica
REPL_DATA = data_set("user", 7)


def _repl_setup(state):
    R.install_world(state, conf("replicaof 10.20.0.30 6379"), REPL_DATA)


def _repl_master(state):
    if not R.running(state):
        return False, "redis is not running"
    return not run(state).get("replicaof"), "this server is still a replica"


def _repl_saved(state):
    ok, why = _repl_master(state)
    if not ok:
        return False, why
    return saved(state).get("replicaof", "x") == "", "redis.conf would make it a replica again after a restart"


def _repl_write(state):
    item = data(state).get("failover:primary") if R.running(state) else None
    return bool(item and item["v"] == "10.20.0.15"), "failover:primary does not record this server (10.20.0.15)"


def _repl_safe(state):
    return intact(state, REPL_DATA) if R.running(state) else (False, "redis was left stopped")


lab("kv-promote-replica", "redis", "medium", "The Primary Is Gone: Promote the Replica",
    summary="Turn the surviving replica into a primary that stays one after a restart.",
    ticket="10.20.0.30, the Redis primary, is lost. This host is its replica and the application now points here, but writes are refused. Promote "
           "it, keep the replicated data, make the promotion permanent, and record failover:primary = 10.20.0.15.",
    symptom="(error) READONLY You can't write against a read only replica.",
    objectives=["The server's role is master", "A restart does not turn it back into a replica", "failover:primary is 10.20.0.15"],
    hints=["`redis-cli info replication` shows the role and the state of the link to the primary.",
           "A replica refuses writes. There is a command that stops replication and keeps the data.",
           "`redis-cli replicaof no one`. Run it on the replica that should become the primary.",
           "The replicaof line is still in redis.conf: `redis-cli config rewrite` removes it.",
           "redis-cli replicaof no one; redis-cli config rewrite; redis-cli set failover:primary 10.20.0.15."],
    solution="REPLICAOF NO ONE, CONFIG REWRITE, then write the key.",
    tags=["redis", "replication", "failover"], learn=["Replica roles", "Making a runtime change permanent"],
    setup=_repl_setup, tasks=[("This server is a primary", _repl_master), ("redis.conf no longer replicates", _repl_saved),
                              ("The failover is recorded", _repl_write)],
    constraint=("The replicated keys are all still there", _repl_safe),
    fix=["redis-cli info replication", "redis-cli replicaof no one", "redis-cli config rewrite", "redis-cli set failover:primary 10.20.0.15"],
    limits=LIMITS + ["The old primary is unreachable; there is no resynchronisation step."],
    partial=[["redis-cli replicaof no one", "redis-cli set failover:primary 10.20.0.15"],
             ["sed -i '/^replicaof/d' /etc/redis/redis.conf"]],
    damage=[["redis-cli flushall"]])


# =========================================================================== 6: sessions without expiry
SESSIONS = data_set("session", 9)
SETTINGS = data_set("config", 3)


def _ttl_setup(state):
    R.install_world(state, conf("maxmemory 8mb", "maxmemory-policy noeviction"), {**SESSIONS, **SETTINGS})
    mkfile(state, "/etc/webapp/session.env", "SESSION_STORE=redis://127.0.0.1:6379\nSESSION_TTL=0\n", "644", "root")


def _ttl_keys(state):
    if not R.running(state):
        return False, "redis is not running"
    bad = [k for k, v in data(state).items() if k.startswith("session:") and not (v["ex"] and 0 < v["ex"] <= 3600)]
    return not bad, f"{len(bad)} sessions have no expiry of an hour or less"


def _ttl_app(state):
    lines = (state.read_file("/etc/webapp/session.env") or "").split()
    return "SESSION_TTL=3600" in lines, "the application still creates sessions with SESSION_TTL other than 3600"


def _ttl_policy(state):
    return both(state, "maxmemory-policy", "volatile-lru")


def _ttl_safe(state):
    have = data(state)
    if any(k not in have or have[k]["ex"] is not None for k in SETTINGS):
        return False, "the config:* keys must stay, without expiry"
    return all(k in have for k in SESSIONS), "sessions were deleted: users were logged out"


lab("kv-session-keys-never-expire", "redis", "medium", "Session Keys Pile Up Forever",
    summary="Give existing sessions a lifetime, stop new ones living forever, and protect the permanent keys.",
    ticket="Redis memory only grows: session:* keys never expire. Give every existing session at most one hour (nobody may be logged out now), "
           "set SESSION_TTL=3600 in /etc/webapp/session.env, and use an eviction policy that can only evict keys that expire.",
    symptom="`redis-cli ttl session:1` returns -1.",
    objectives=["Every session expires within an hour", "The application sets the lifetime from now on", "Eviction is volatile-lru"],
    hints=["`redis-cli --raw keys 'session:*'` lists them; `redis-cli ttl <key>` answers -1 for no expiry.",
           "EXPIRE adds a lifetime to a key that already exists, without touching its value.",
           "Loop over the keys in the shell. Leave config:* alone.",
           "for k in $(redis-cli --raw keys 'session:*'); do redis-cli expire $k 3600; done, then the env file and the policy.",
           "Run the loop; sed -i 's/SESSION_TTL=0/SESSION_TTL=3600/' /etc/webapp/session.env; redis-cli config set maxmemory-policy "
           "volatile-lru; redis-cli config rewrite."],
    solution="EXPIRE every session:* key, set SESSION_TTL=3600 and switch the policy to volatile-lru.",
    tags=["redis", "ttl", "memory"], learn=["TTL and EXPIRE", "volatile-* policies spare keys without expiry"],
    setup=_ttl_setup, tasks=[("Every session key expires within an hour", _ttl_keys), ("New sessions get SESSION_TTL=3600", _ttl_app),
                             ("Eviction is volatile-lru now and after a restart", _ttl_policy)],
    constraint=("Settings keep no expiry and nobody was logged out", _ttl_safe),
    fix=["for k in $(redis-cli --raw keys 'session:*'); do redis-cli expire $k 3600; done",
         "sed -i 's/SESSION_TTL=0/SESSION_TTL=3600/' /etc/webapp/session.env", "redis-cli config set maxmemory-policy volatile-lru",
         "redis-cli config rewrite"], limits=LIMITS,
    partial=[["for k in $(redis-cli --raw keys 'session:*'); do redis-cli expire $k 3600; done"],
             ["sed -i 's/SESSION_TTL=0/SESSION_TTL=3600/' /etc/webapp/session.env"]],
    damage=[["redis-cli expire config:1 3600"]])


# =========================================================================== 7: an exposed server
OPEN_DATA = data_set("profile", 5)
APP_ENV = "/etc/webapp/redis.env"


def _expose_setup(state):
    text = conf("protected-mode no").replace("bind 127.0.0.1 10.20.0.15", "bind 0.0.0.0")
    R.install_world(state, text, OPEN_DATA)
    mkfile(state, APP_ENV, "REDIS_HOST=10.20.0.15\nREDIS_PASSWORD=\n", "640", "root")


def _password(state) -> str:
    lines = (state.read_file(APP_ENV) or "").splitlines()
    return next((ln.split("=", 1)[1] for ln in lines if ln.startswith("REDIS_PASSWORD=")), "")


def _expose_bind(state):
    return both(state, "bind", "127.0.0.1 10.20.0.15")


def _expose_auth(state):
    if not R.running(state):
        return False, "redis is not running"
    secret = run(state).get("requirepass", "")
    if len(secret) < 16:
        return False, "requirepass is missing or shorter than 16 characters"
    if saved(state).get("requirepass") != secret or run(state).get("protected-mode") != "yes" or saved(state).get("protected-mode") != "yes":
        return False, "requirepass and protected-mode yes must also be in redis.conf"
    return True, ""


def _expose_app(state):
    ok, why = _expose_auth(state)
    if not ok:
        return False, why
    return _password(state) == run(state)["requirepass"], f"{APP_ENV} does not hold the server's password"


def _expose_safe(state):
    return intact(state, OPEN_DATA) if R.running(state) else (False, "redis was left stopped")


lab("kv-exposed-without-password", "redis", "hard", "Redis Is Open to the Whole Network",
    summary="Close an unauthenticated Redis: listen only where needed, require a password, keep the app working.",
    ticket="A scan found Redis on this host listening on every interface with no password. Listen only on 127.0.0.1 and 10.20.0.15, turn "
           "protected mode on, require a password of at least 16 characters, and give the application that password in /etc/webapp/redis.env. "
           "No data may be lost.",
    symptom="`redis-cli config get bind` shows 0.0.0.0 and requirepass is empty.",
    objectives=["Listen only on the two addresses", "Require a strong password, persisted", "The application has the password"],
    hints=["`redis-cli config get bind requirepass protected-mode` is three commands in Redis 6.2: ask for each.",
           "bind cannot be changed with CONFIG SET in Redis 6.2: it needs the file and a restart.",
           "Put bind, protected-mode yes and requirepass in /etc/redis/redis.conf.",
           "The default save points write a snapshot when the server stops, so a restart keeps the data. Then write the same password to redis.env.",
           "sed -i 's/^bind .*/bind 127.0.0.1 10.20.0.15/; s/^protected-mode no/protected-mode yes/' /etc/redis/redis.conf; echo "
           "'requirepass <long password>' >> /etc/redis/redis.conf; systemctl restart redis; set REDIS_PASSWORD."],
    solution="Restrict bind, enable protected mode, set requirepass, restart and update the application's environment file.",
    tags=["redis", "security", "authentication"], learn=["bind and protected-mode", "requirepass", "redis-cli -a"],
    setup=_expose_setup, tasks=[("Redis listens only on 127.0.0.1 and 10.20.0.15", _expose_bind),
                                ("A long password is required, now and after a restart", _expose_auth),
                                ("The application's env file has the password", _expose_app)],
    constraint=("All profiles are still there", _expose_safe),
    fix=["sed -i 's/^bind .*/bind 127.0.0.1 10.20.0.15/; s/^protected-mode no/protected-mode yes/' /etc/redis/redis.conf",
         "echo 'requirepass lab-only-4f9c1d7a2b8e' >> /etc/redis/redis.conf", "systemctl restart redis",
         # SIMULATED-CREDENTIAL: invented value inside the lab, opens nothing real.
         "sed -i 's/^REDIS_PASSWORD=.*/REDIS_PASSWORD=lab-only-4f9c1d7a2b8e/' /etc/webapp/redis.env",
         "redis-cli -a lab-only-4f9c1d7a2b8e --no-auth-warning dbsize"], limits=LIMITS,
    partial=[["redis-cli config set requirepass lab-only-4f9c1d7a2b8e"],
             ["sed -i 's/^bind .*/bind 127.0.0.1 10.20.0.15/' /etc/redis/redis.conf", "systemctl restart redis"]],
    damage=[["redis-cli -a lab-only-4f9c1d7a2b8e flushall"]])


# =========================================================================== 8: least privilege with ACLs
SHOP_DATA = {**data_set("shop", 5), **data_set("admin", 3)}


def _acl_setup(state):
    R.install_world(state, conf("requirepass lab-only-admin-5521"), SHOP_DATA)
    # SIMULATED-CREDENTIAL: invented value inside the lab, opens nothing real.
    mkfile(state, APP_ENV, "REDIS_HOST=127.0.0.1\nREDIS_USER=default\nREDIS_PASSWORD=lab-only-admin-5521\n", "640", "root")


def _shop(state) -> dict | None:
    return R.world(state)["users"].get("shop-app") if R.running(state) else None


def _acl_user(state):
    user = _shop(state)
    if not user or not user["on"] or user["nopass"] or not user["passwords"]:
        return False, "there is no enabled user shop-app with a password"
    if user["keys"] != ["shop:*"]:
        return False, "shop-app is not limited to the keys shop:*"
    return True, ""


def _acl_commands(state):
    ok, why = _acl_user(state)
    if not ok:
        return False, why
    user = _shop(state)
    if not all(R.allowed(user, c) for c in ("get", "set", "del", "expire")):
        return False, "shop-app cannot get, set, del and expire"
    extra = sorted(c for c in R.DANGEROUS if R.allowed(user, c))
    return not extra, f"shop-app may still run {', '.join(extra)}"


def _acl_app(state):
    ok, why = _acl_commands(state)
    if not ok:
        return False, why
    env = dict(ln.split("=", 1) for ln in (state.read_file(APP_ENV) or "").splitlines() if "=" in ln)
    digest = hashlib.sha256(env.get("REDIS_PASSWORD", "").encode()).hexdigest()
    if env.get("REDIS_USER") != "shop-app" or digest not in _shop(state)["passwords"]:
        return False, f"{APP_ENV} does not sign in as shop-app with its password"
    lines = dict(saved(state).get("_users", []))
    if "shop-app" not in lines:
        return False, "the user is not in redis.conf and would vanish at the next restart"
    stored = R.new_user()
    R.apply_rules(stored, lines["shop-app"])
    return stored == _shop(state), "redis.conf holds a different definition of shop-app"


def _acl_safe(state):
    if not R.running(state):
        return False, "redis was left stopped"
    admin = R.world(state)["users"]["default"]
    if not admin["on"] or admin["nopass"] or not R.allowed(admin, "config"):
        return False, "the administrator's (default) account was disabled, opened or restricted"
    return intact(state, SHOP_DATA)


lab("kv-acl-least-privilege", "redis", "hard", "Stop the Application From Being Able to Flush Redis",
    summary="Give the application its own ACL user that can only touch its keys with the commands it needs.",
    ticket="A bug in the shop application ran FLUSHALL with the admin password. Create the ACL user shop-app: a password of its own, keys shop:* "
           "only, enough to get, set, del and expire, and no dangerous commands. Switch /etc/webapp/redis.env to it and make the user permanent. "
           "The admin password is lab-only-admin-5521.",
    symptom="The application signs in as the default user, which may run every command.",
    objectives=["A shop-app user limited to shop:*", "Only the commands the shop needs", "The app uses it and it survives a restart"],
    hints=["`redis-cli -a lab-only-admin-5521 acl list` shows the users and their rules.",
           "ACL SETUSER rules: on, >password, ~pattern, +command. A new user starts with nothing.",
           "Quote the rules that the shell would otherwise read: '>...' and '~shop:*'.",
           "After creating it, `config rewrite` puts the user line into redis.conf; then edit REDIS_USER and REDIS_PASSWORD.",
           "redis-cli -a <admin> acl setuser shop-app on '>lab-only-shop-77aa' '~shop:*' +get +set +del +expire +ping; config rewrite; edit "
           "redis.env."],
    solution="ACL SETUSER shop-app with its own password, the shop:* pattern and four commands; CONFIG REWRITE; point the app at it.",
    tags=["redis", "security", "acl"], learn=["ACL users, key patterns and command rules", "Least privilege"],
    setup=_acl_setup, tasks=[("shop-app exists, enabled, limited to shop:*", _acl_user), ("It can do the shop's work and nothing dangerous", _acl_commands),
                             ("The application uses it and it is persisted", _acl_app)],
    constraint=("The admin account and all data are unchanged", _acl_safe),
    fix=["redis-cli -a lab-only-admin-5521 --no-auth-warning acl setuser shop-app on '>lab-only-shop-77aa' '~shop:*' +get +set +del +expire +ping",
         "redis-cli -a lab-only-admin-5521 --no-auth-warning config rewrite",
         # SIMULATED-CREDENTIAL: invented value inside the lab, opens nothing real.
         "sed -i 's/^REDIS_USER=.*/REDIS_USER=shop-app/; s/^REDIS_PASSWORD=.*/REDIS_PASSWORD=lab-only-shop-77aa/' /etc/webapp/redis.env",
         "redis-cli --user shop-app --pass lab-only-shop-77aa get shop:1"], limits=LIMITS,
    partial=[["redis-cli -a lab-only-admin-5521 acl setuser shop-app on '>lab-only-shop-77aa' '~*' +@all"],
             ["redis-cli -a lab-only-admin-5521 acl setuser shop-app on '>lab-only-shop-77aa' '~shop:*' +get +set +del +expire",
              "sed -i 's/^REDIS_USER=.*/REDIS_USER=shop-app/; s/^REDIS_PASSWORD=.*/REDIS_PASSWORD=lab-only-shop-77aa/' /etc/webapp/redis.env"]],
    damage=[["redis-cli -a lab-only-admin-5521 acl setuser default off"]])
