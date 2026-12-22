"""Extra modules for the AWX training model's playbook runner (`awx_runner._X`): the day-to-day ones beyond packages, services,
files and users: blockinfile, replace, cron, group, sysctl, hostname, firewalld, uri, wait_for, slurp, find, raw, pause, timezone,
the facts modules, async_status, and the flow modules include_vars / add_host / group_by.

Each `m_*` function is attached to `_X` by `install()` and runs against the node model (a dict of packages, services, files, users,
cron, groups, firewall rules ...). Real modules the model does not simulate are listed in `REAL_UNSIMULATED`: they fail at run time
with a message that says so, instead of looking like a typo.
"""

from __future__ import annotations

import base64
import fnmatch
import posixpath
import re
from typing import Any
from urllib.parse import urlparse

EXT_SPECS: dict[str, dict] = {
    "blockinfile": {"args": {"path", "dest", "block", "marker", "state", "create", "insertafter", "insertbefore", "backup", "mode", "owner",
                             "group", "marker_begin", "marker_end", "validate"}, "required": set(), "choices": {"state": ["absent", "present"]}},
    "replace": {"args": {"path", "regexp", "replace", "after", "before", "backup", "mode", "owner", "group", "validate", "encoding"},
                "required": {"path", "regexp"}},
    "group": {"args": {"name", "state", "gid", "system", "local"}, "required": {"name"}, "choices": {"state": ["absent", "present"]}},
    "cron": {"args": {"name", "job", "minute", "hour", "day", "month", "weekday", "user", "state", "special_time", "cron_file", "disabled",
                      "backup", "env", "insertafter", "insertbefore"}, "required": set(), "choices": {"state": ["absent", "present"]}},
    "sysctl": {"args": {"name", "value", "state", "sysctl_file", "sysctl_set", "reload", "ignoreerrors"}, "required": {"name"},
               "choices": {"state": ["absent", "present"]}},
    "hostname": {"args": {"name", "use"}, "required": {"name"}},
    "firewalld": {"args": {"service", "port", "zone", "permanent", "immediate", "state", "offline", "rich_rule", "source", "interface", "timeout"},
                  "required": {"state"}, "choices": {"state": ["absent", "disabled", "enabled", "present"]}},
    "uri": {"args": {"url", "method", "status_code", "return_content", "body", "body_format", "headers", "validate_certs", "timeout",
                     "follow_redirects", "url_username", "url_password", "force_basic_auth", "dest", "creates", "removes", "src"},
            "required": {"url"}},
    "wait_for": {"args": {"host", "port", "path", "timeout", "delay", "state", "search_regex", "connect_timeout", "sleep", "active_connection_states",
                          "exclude_hosts", "msg"}, "required": set(), "choices": {"state": ["absent", "drained", "present", "started", "stopped"]}},
    "slurp": {"args": {"src", "path"}, "required": set()},
    "find": {"args": {"paths", "patterns", "file_type", "recurse", "contains", "age", "size", "hidden", "use_regex", "excludes"}, "required": {"paths"}},
    "raw": {"args": {"_raw_params", "executable"}, "required": set()},
    "pause": {"args": {"seconds", "minutes", "prompt", "echo"}, "required": set()},
    "timezone": {"args": {"name", "hwclock"}, "required": set()},
    "package_facts": {"args": {"manager", "strategy"}, "required": set()},
    "service_facts": {"args": set(), "required": set()},
    "async_status": {"args": {"jid", "mode"}, "required": {"jid"}},
    "getent": {"args": {"database", "key", "split", "fail_key"}, "required": {"database"}},
}
EXT_NAMES = set(EXT_SPECS)
COMMUNITY_GENERAL = {"timezone"}
COLLECTION_MODULES: dict[str, set] = {
    "ansible.posix": {"firewalld", "sysctl", "mount", "selinux", "seboolean", "authorized_key", "synchronize", "at", "acl", "patch"},
    "community.general": {"timezone", "ini_file", "ufw", "modprobe", "nmcli", "pacman", "lvol", "lvg", "parted", "filesystem", "archive",
                          "rpm_ostree_pkg", "sefcontext", "gem", "npm"},
}
REAL_UNSIMULATED = {
    "get_url", "git", "pip", "unarchive", "synchronize", "fetch", "archive", "apt_repository", "yum_repository", "rpm_key", "apt_key",
    "mount", "selinux", "seboolean", "authorized_key", "known_hosts", "lvol", "lvg", "parted", "filesystem", "expect", "script", "assemble",
    "iptables", "ufw", "docker_container", "docker_image", "k8s", "npm", "gem", "podman_container", "debconf", "ini_file", "tempfile",
    "modprobe", "nmcli", "pacman", "patch", "acl", "at", "dnf_repo", "subversion", "mysql_db", "postgresql_db", "win_command", "win_shell",
    "validate_argument_spec", "package_facts_extra", "sefcontext", "archive_extra", "systemd_info", "reboot_extra",
}
REAL_UNSIMULATED -= {"package_facts_extra", "archive_extra", "reboot_extra", "systemd_info"}
EXT_NAMES |= {"include_vars", "add_host", "group_by"}

_PORT_RX = [re.compile(r"(?im)^\s*listen[\s=]+(?:[\w.\[\]:*]+:)?(\d{2,5})"), re.compile(r"(?im)^\s*port\s*[= ]\s*(\d{2,5})")]


def _R():
    from . import awx_runner
    return awx_runner


def _fail(msg: str, **extra: Any):
    return _R().TaskFail(msg, **extra)


def _truthy(v: Any) -> bool:
    return _R()._truthy(v)


def _as_list(v: Any) -> list:
    return _R()._as_list(v)


def listening(node: dict) -> dict[int, str]:
    """Ports the node's RUNNING services listen on, from the config the service was started with (not the file now on disk)."""
    out: dict[int, str] = {}
    sc = _R().SERVICE_CONF
    for unit, svc in (node.get("services") or {}).items():
        if svc.get("state") != "running":
            continue
        text = svc.get("running_conf")
        if text is None:
            text = ((node.get("files") or {}).get(sc.get(unit, "")) or {}).get("content", "")
        for rx in _PORT_RX:
            for m in rx.finditer(text or ""):
                out[int(m.group(1))] = unit
        if unit == "sshd":
            out.setdefault(22, "sshd")
    return out


# ───────────────────────────── files ─────────────────────────────

def m_blockinfile(self, a):
    path = str(a.get("path") or a.get("dest") or "")
    if not path:
        raise _fail("missing required arguments: path")
    cur = self._read(path)
    state = a.get("state", "present")
    if cur is None and not _truthy(a.get("create")):
        if state == "absent":
            return {"changed": False, "msg": "Block removed"}
        raise _fail(f"Destination {path} does not exist !", rc=257)
    if not self.writable(path):
        raise _fail(f"Permission denied: '{path}'")
    marker = str(a.get("marker", "# {mark} ANSIBLE MANAGED BLOCK"))
    begin = marker.replace("{mark}", str(a.get("marker_begin", "BEGIN")))
    end = marker.replace("{mark}", str(a.get("marker_end", "END")))
    text = (cur or {"content": ""})["content"]
    lines = text.splitlines()
    block_text = str(a.get("block", ""))
    i_b = next((i for i, l in enumerate(lines) if l == begin), None)
    i_e = next((i for i, l in enumerate(lines) if l == end and (i_b is not None and i > i_b)), None)
    if state == "absent":
        if i_b is None or i_e is None:
            return {"changed": False, "msg": ""}
        new = lines[:i_b] + lines[i_e + 1:]
    else:
        body = [begin] + (block_text.splitlines() if block_text else []) + [end]
        if i_b is not None and i_e is not None:
            new = lines[:i_b] + body + lines[i_e + 1:]
        else:
            new = lines + body
    after = "\n".join(new) + "\n"
    before = text if text.endswith("\n") or not text else text + "\n"
    changed = cur is None or after != before
    diff = self._diff(path, text, after) if changed else []
    if changed and not self.check:
        self._write(path, after, a.get("mode"), a.get("owner"))
    return {"changed": changed, "msg": "Block inserted" if changed else "", "diff": diff}


def m_replace(self, a):
    path = str(a["path"])
    cur = self._read(path)
    if cur is None:
        raise _fail(f"Path {path} does not exist !", rc=257)
    if not self.writable(path):
        raise _fail(f"Permission denied: '{path}'")
    try:
        rx = re.compile(str(a["regexp"]), re.M)
    except re.error as exc:
        raise _fail(f"Unable to compile regular expression: {exc}")
    text = cur["content"]
    new, n = rx.subn(re.sub(r"\\(\d)", r"\\\1", str(a.get("replace", ""))), text)
    changed = new != text
    diff = self._diff(path, text, new) if changed else []
    if changed and not self.check:
        self._write(path, new, a.get("mode"), a.get("owner"))
    return {"changed": changed, "msg": f"{n} replacements made" if changed else "", "diff": diff}


def m_slurp(self, a):
    path = str(a.get("src") or a.get("path") or "")
    cur = self._read(path)
    if cur is None:
        raise _fail(f"file not found: {path}")
    return {"changed": False, "content": base64.b64encode(cur["content"].encode()).decode(), "encoding": "base64", "source": path}


def m_find(self, a):
    paths = [str(p).rstrip("/") for p in _as_list(a.get("paths"))]
    pats = [str(p) for p in _as_list(a.get("patterns"))] or ["*"]
    ftype = a.get("file_type", "file")
    out = []
    for path, f in sorted((self.node.get("files") or {}).items()):
        if ftype not in ("file", "any"):
            break
        d = posixpath.dirname(path)
        base = posixpath.basename(path)
        if any(d == p or (_truthy(a.get("recurse")) and d.startswith(p + "/")) for p in paths):
            if any((re.search(p, base) if _truthy(a.get("use_regex")) else fnmatch.fnmatch(base, p)) for p in pats):
                out.append({"path": path, "mode": f.get("mode"), "size": len(f.get("content", "")), "pw_name": f.get("owner")})
    return {"changed": False, "files": out, "matched": len(out), "examined": len(out), "msg": ""}


# ───────────────────────────── accounts, cron, kernel, host ─────────────────────────────

def m_group(self, a):
    self.need_root("groupadd: Permission denied.")
    name, state = str(a["name"]), a.get("state", "present")
    groups = self.node.setdefault("groups", {})
    if state == "absent":
        ex = name in groups
        if ex and not self.check:
            del groups[name]
        return {"changed": ex, "name": name, "state": "absent"}
    want = {"gid": a.get("gid")}
    changed = name not in groups or (a.get("gid") is not None and groups[name].get("gid") != a.get("gid"))
    if changed and not self.check:
        groups[name] = {**groups.get(name, {}), **{k: v for k, v in want.items() if v is not None}}
    return {"changed": changed, "name": name}


def m_cron(self, a):
    user = str(a.get("user") or self.euser)
    if user != self.euser and not self.root:
        raise _fail(f"You must be root to edit another user's crontab: {user}")
    state = a.get("state", "present")
    name = a.get("name")
    cron = self.node.setdefault("cron", {})
    key = f"{user}:{name}"
    if state == "present":
        if not a.get("job") and not a.get("env"):
            raise _fail("You must specify 'job' to install a new cron job or variable")
        if a.get("special_time") and any(a.get(k) for k in ("minute", "hour", "day", "month", "weekday")):
            raise _fail("You must specify time and date fields or special time.")
        entry = {"job": str(a.get("job", "")), "minute": str(a.get("minute", "*")), "hour": str(a.get("hour", "*")), "day": str(a.get("day", "*")),
                 "month": str(a.get("month", "*")), "weekday": str(a.get("weekday", "*")), "special_time": a.get("special_time"),
                 "disabled": _truthy(a.get("disabled")), "user": user}
        for field, lim in (("minute", 59), ("hour", 23)):
            v = entry[field]
            if v.isdigit() and int(v) > lim:
                raise _fail(f"invalid {field} value '{v}' (must be 0-{lim})")
        changed = not name or cron.get(key) != entry
        if changed and not self.check and name:
            cron[key] = entry
        return {"changed": changed, "jobs": [name] if name else []}
    ex = key in cron
    if ex and not self.check:
        del cron[key]
    return {"changed": ex, "jobs": []}


def m_sysctl(self, a):
    self.need_root("sysctl: permission denied")
    name = str(a["name"])
    state = a.get("state", "present")
    sfile = str(a.get("sysctl_file") or "/etc/sysctl.conf")
    live = self.node.setdefault("sysctl", {})
    cur = self._read(sfile)
    lines = ((cur or {}).get("content", "")).splitlines()
    line_rx = re.compile(r"^\s*" + re.escape(name) + r"\s*=")
    if state == "absent":
        new = [l for l in lines if not line_rx.match(l)]
        changed = new != lines
    else:
        if a.get("value") is None:
            raise _fail("value cannot be None for state=present")
        value = str(a["value"])
        want = f"{name}={value}"
        idx = [i for i, l in enumerate(lines) if line_rx.match(l)]
        new = list(lines)
        if idx:
            if new[idx[0]] != want:
                new[idx[0]] = want
        else:
            new.append(want)
        changed = new != lines
        if _truthy(a.get("reload", True)) and live.get(name) != value:
            changed = True
    if changed and not self.check:
        self._write(sfile, "\n".join(new) + "\n", None, None)
        if state != "absent" and _truthy(a.get("reload", True)):
            live[name] = str(a["value"])
    return {"changed": changed}


def m_hostname(self, a):
    self.need_root("hostnamectl: Interactive authentication required.")
    name = str(a["name"])
    facts = self.node.setdefault("facts", {})
    changed = facts.get("hostname") != name
    if changed and not self.check:
        facts["hostname"] = name
        self._write("/etc/hostname", name + "\n", None, None)
    return {"changed": changed, "name": name}


def m_timezone(self, a):
    self.need_root("timedatectl: Interactive authentication required.")
    name = a.get("name")
    if not name:
        raise _fail("name is required")
    facts = self.node.setdefault("facts", {})
    changed = facts.get("timezone", "UTC") != name
    if changed and not self.check:
        facts["timezone"] = str(name)
    return {"changed": changed, "diff": {"before": {"name": facts.get("timezone", "UTC")}, "after": {"name": str(name)}}}


def m_firewalld(self, a):
    self.need_root("firewall-cmd: authorization failed")
    svcs = self.node.get("services") or {}
    if (svcs.get("firewalld") or {}).get("state") != "running" and not _truthy(a.get("offline")):
        raise _fail("firewalld is not running; start it or use offline=true")
    if not a.get("service") and not a.get("port") and not a.get("rich_rule"):
        raise _fail("missing required arguments: one of service, port, rich_rule")
    zone = str(a.get("zone") or "public")
    permanent = _truthy(a.get("permanent"))
    immediate = _truthy(a.get("immediate"))
    if not permanent and not immediate:
        immediate = True            # without permanent, the change applies to the runtime configuration only
    state = a.get("state")
    on = state in ("enabled", "present")
    fw = self.node.setdefault("firewalld", {"runtime": {}, "permanent": {}})
    changed = False
    item = ("services", str(a["service"])) if a.get("service") else (("ports", str(a["port"])) if a.get("port") else ("rich", str(a.get("rich_rule"))))
    for scope, active in (("permanent", permanent), ("runtime", immediate)):
        if not active:
            continue
        z = fw.setdefault(scope, {}).setdefault(zone, {"services": [], "ports": [], "rich": []})
        lst = z[item[0]]
        if on and item[1] not in lst:
            changed = True
            if not self.check:
                lst.append(item[1])
        elif not on and item[1] in lst:
            changed = True
            if not self.check:
                lst.remove(item[1])
    return {"changed": changed, "msg": ("Permanent and Non-Permanent(immediate) operation" if permanent and immediate
                                         else "Permanent operation" if permanent else "Non-permanent operation")}


# ───────────────────────────── network-ish ─────────────────────────────

def _target_node(self, host: str):
    if host in ("", "localhost", "127.0.0.1", "::1"):
        return self.node
    return self.run_.find_node(host)


def m_wait_for(self, a):
    timeout = a.get("timeout", 300)
    state = a.get("state", "started")
    if a.get("path"):
        exists = self._read(str(a["path"])) is not None or str(a["path"]) in (self.node.get("dirs") or [])
        ok = exists if state in ("started", "present") else (not exists)
        if not ok:
            raise _fail(a.get("msg") or f"Timeout when waiting for {'file ' if state != 'absent' else 'file to be removed: '}{a['path']}", elapsed=int(timeout))
        return {"changed": False, "elapsed": 0, "path": a["path"], "state": state}
    if a.get("port") is None:
        return {"changed": False, "elapsed": int(a.get("delay", 0) or 0)}
    host = str(a.get("host") or "127.0.0.1")
    node = _target_node(self, host)
    try:
        port = int(a["port"])
    except (TypeError, ValueError):
        raise _fail(f"'{a['port']}' is not a valid port")
    up = bool(node) and port in listening(node)
    want_up = state in ("started", "present")
    if state in ("started", "stopped", "present", "absent", "drained") and up != want_up:
        raise _fail(a.get("msg") or (f"Timeout when waiting for {host}:{port}" if want_up else f"Timeout when waiting for {host}:{port} to stop."),
                    elapsed=int(timeout))
    return {"changed": False, "elapsed": 0, "port": port, "state": state}


def m_uri(self, a):
    url = str(a["url"])
    pu = urlparse(url)
    if pu.scheme not in ("http", "https") or not pu.hostname:
        raise _fail(f"Status code was -1 and not [200]: unknown url type: {url}", status=-1, url=url)
    port = pu.port or (443 if pu.scheme == "https" else 80)
    node = _target_node(self, pu.hostname)
    wanted = [int(x) for x in _as_list(a.get("status_code") or [200])]
    if node is None:
        raise _fail(f"Status code was -1 and not {wanted}: Request failed: <urlopen error [Errno -2] Name or service not known>", status=-1, url=url)
    unit = listening(node).get(port)
    if unit is None:
        raise _fail(f"Status code was -1 and not {wanted}: Request failed: <urlopen error [Errno 111] Connection refused>", status=-1, url=url)
    svc = (node.get("services") or {}).get(unit) or {}
    status = int(svc.get("health", 200))
    running = svc.get("running_conf") or ""
    for rule in svc.get("health_rules") or []:
        if str(rule.get("contains")) in running:
            status = int(rule.get("status", 503))
    res = {"changed": False, "status": status, "url": url, "msg": "OK (unknown bytes)" if status == 200 else "Service Unavailable",
           "content_type": "text/plain", "redirected": False}
    if _truthy(a.get("return_content")):
        res["content"] = "OK\n" if status == 200 else "unhealthy\n"
    if status not in wanted:
        res.update(failed=True, msg=f"Status code was {status} and not {wanted}: HTTP Error {status}: {res['msg']}")
    return res


def m_raw(self, a):
    return self._cmd({"_raw_params": a.get("_raw_params")}, shell=True)


def m_pause(self, a):
    secs = int(a.get("seconds") or 0) + int(float(a.get("minutes") or 0) * 60)
    return {"changed": False, "delta": secs, "stdout": f"Paused for {secs} seconds", "start": "", "stop": "", "user_input": ""}


def m_getent(self, a):
    db = str(a["database"])
    key = a.get("key")
    if db == "passwd":
        rows = {u: ["x", str(1000 + i), str(1000 + i), "", f"/home/{u}", d.get("shell", "/bin/bash")] for i, (u, d) in enumerate(sorted((self.node.get("users") or {}).items()))}
        rows.setdefault("root", ["x", "0", "0", "root", "/root", "/bin/bash"])
    elif db == "group":
        rows = {g: ["x", str(d.get("gid") or 2000 + i), ""] for i, (g, d) in enumerate(sorted((self.node.get("groups") or {}).items()))}
    else:
        rows = {}
    if key is not None:
        if str(key) not in rows:
            if _truthy(a.get("fail_key", True)):
                raise _fail("One or more supplied key could not be found in the database.", rc=2)
            rows = {}
        else:
            rows = {str(key): rows[str(key)]}
    return {"changed": False, "ansible_facts": {"getent_" + db: rows}}


# ───────────────────────────── facts ─────────────────────────────

def m_package_facts(self, a):
    pk = {n: [{"name": n, "version": v, "release": "1.el9", "epoch": None, "arch": "x86_64", "source": "rpm"}]
          for n, v in sorted((self.node.get("packages") or {}).items())}
    return {"changed": False, "ansible_facts": {"packages": pk}}


def m_service_facts(self, a):
    out = {}
    for unit, s in sorted((self.node.get("services") or {}).items()):
        out[f"{unit}.service"] = {"name": f"{unit}.service", "state": "running" if s.get("state") == "running" else "stopped",
                                  "status": "enabled" if s.get("enabled") else "disabled", "source": "systemd"}
    return {"changed": False, "ansible_facts": {"services": out}}


def m_setup(self, a):
    facts = self.run_.facts_for(self.host, self.node, self.vars)
    self.run_.gathered[self.host] = facts
    flat = {k: v for k, v in facts.items() if k != "ansible_facts"}
    filt = a.get("filter")
    if filt:
        pats = [str(p) for p in _as_list(filt)]
        flat = {k: v for k, v in flat.items() if any(fnmatch.fnmatch(k, p) or fnmatch.fnmatch(k, "ansible_" + p) for p in pats)}
    return {"changed": False, "ansible_facts": flat}


def m_async_status(self, a):
    job = self.run_.async_jobs.get(str(a["jid"]))
    if job is None:
        raise _fail(f"could not find job {a['jid']}", ansible_job_id=a["jid"], started=1, finished=1)
    return {**job, "changed": False, "finished": 1}


# ───────────────────────────── flow modules (no node effect) ─────────────────────────────

def _refresh_groups(run) -> None:
    run.members = _R().group_members(run.inv)
    run.depths = _R().group_depths(run.inv)


def flow_include_vars(run, host: str, args: dict, vars_: dict) -> dict:
    target = args.get("file") or args.get("_raw_params") or args.get("dir")
    if not target:
        raise _fail("include_vars needs file or dir")
    target = str(target)
    found: dict = {}
    if args.get("dir"):
        names = sorted(p for p in run.files if p.startswith(target.rstrip("/") + "/") and p.endswith((".yml", ".yaml")))
        if not names:
            raise _fail(f"Could not find or access '{target}'\nSearched in:\n\t/runner/project/vars/{target}\n\t/runner/project/{target}")
        for n in names:
            found.update(run._file_vars(n))
    else:
        name = next((c for c in (f"vars/{target}", target) if c in run.files), None)
        if name is None:
            raise _fail(f"Could not find or access '{target}'\nSearched in:\n\t/runner/project/vars/{target}\n\t/runner/project/{target}")
        found = run._file_vars(name)
    if args.get("name"):
        found = {str(args["name"]): found}
    run.runtime.setdefault(host, {}).update(found)
    return {"changed": False, "ansible_facts": found}


def flow_add_host(run, host: str, args: dict, vars_: dict) -> dict:
    name = str(args.get("name") or args.get("hostname") or "").strip()
    if not name:
        raise _fail("add_host needs a name")
    groups = args.get("groups") or args.get("groupname") or []
    groups = [g.strip() for g in groups.split(",")] if isinstance(groups, str) else [str(g) for g in groups]
    extra = {k: v for k, v in args.items() if k not in ("name", "hostname", "groups", "groupname")}
    entry = run.inv["hosts"].setdefault(name, {"vars": {}, "groups": [], "enabled": True})
    entry["vars"].update(extra)
    changed = False
    for g in groups:
        run.inv["groups"].setdefault(g, {"vars": {}, "children": []})
        if g not in entry["groups"]:
            entry["groups"].append(g)
            changed = True
    _refresh_groups(run)
    return {"changed": changed, "add_host": {"host_name": name, "groups": groups, "host_vars": extra}}


def flow_group_by(run, host: str, args: dict, vars_: dict) -> dict:
    key = str(args.get("key") or "").replace(" ", "-")
    if not key:
        raise _fail("group_by needs a key")
    run.inv["groups"].setdefault(key, {"vars": {}, "children": []})
    entry = run.inv["hosts"][host]
    changed = key not in entry["groups"]
    if changed:
        entry["groups"].append(key)
    _refresh_groups(run)
    return {"changed": changed, "add_group": key, "parent_groups": ["all"]}


def install(X, specs: dict) -> None:
    specs.update(EXT_SPECS)
    for name, fn in list(globals().items()):
        if name.startswith("m_") and callable(fn):
            setattr(X, name, fn)
