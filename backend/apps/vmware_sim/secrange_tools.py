"""Console tools of the cyber range. Each is `fn(state, args) -> (rc, text)` over `state["world"]` and the lab's files.

They are modelled after real tool families (port scanner, SIEM search, flow viewer, EDR, identity admin, firewall) but are
not those products: an option that is not modelled is refused with the usage line, never guessed. Nothing here touches a
network, a process or a file of the machine the app runs on (`tests/test_secrange_labs.py` checks the imports).
"""

from __future__ import annotations

import fnmatch
import hashlib
import json

MAX_ROWS = 60


def w(state: dict) -> dict:
    return state["world"]


def table(rows: list, header: tuple) -> str:
    cells = [list(map(str, header))] + [[str(c) for c in r] for r in rows]
    widths = [max(len(r[i]) for r in cells) for i in range(len(header))]
    return "\n".join("  ".join(c.ljust(widths[i]) for i, c in enumerate(r)).rstrip() for r in cells)


def change(state: dict, action: str, target: str) -> None:
    """Record a modifying action in order: graders compare it with the order evidence was collected in."""
    world = w(state)
    world["seq"] += 1
    world["changes"].append({"seq": world["seq"], "action": action, "target": target})


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def resolve_host(world: dict, target: str) -> "str | None":
    wanted = str(target or "").strip().lower()
    for suffix in (".fixitlab.local",):
        if wanted.endswith(suffix):
            wanted = wanted[: -len(suffix)]
    for name, host in world["hosts"].items():
        if wanted in (name, host["ip"]):
            return name
    return None


def out_of_scope(world: dict, target: str) -> "tuple[int, str] | None":
    """Refuse anything that is not an estate host, and record a scope violation for a host the engagement excludes."""
    name = resolve_host(world, target)
    if name is None:
        return 2, (f"refused: '{target}' is not a host of this simulated estate. The range has no route to real networks; "
                   "nothing was sent.")
    if world["scope"] and name not in world["scope"]:
        world["violations"].append(name)
        return 3, (f"refused: {name} is outside the authorised scope in scope.md. The attempt was written to the engagement "
                   "log, as it would be on a real engagement.")
    return None


# ── assets and network ───────────────────────────────────────────────────────

def assets(state: dict, args: list) -> tuple:
    world = w(state)
    if args:
        name = resolve_host(world, args[0])
        if name is None:
            return 1, f"assets: unknown host '{args[0]}'"
        h = world["hosts"][name]
        lines = [f"{name}  {h['ip']}  zone={h['zone']}  os={h['os']}  role={h['role']}"]
        if name in world["isolated"]:
            lines.append("status: ISOLATED from the network")
        lines.append(table([(s["port"], s["name"], s["product"]) for s in h["services"]], ("PORT", "SERVICE", "PRODUCT")))
        return 0, "\n".join(lines)
    return 0, table([(n, h["ip"], h["zone"], h["os"], h["role"]) for n, h in world["hosts"].items()],
                    ("HOST", "ADDRESS", "ZONE", "OS", "ROLE"))


def firewall_rules(state: dict) -> "tuple[list, str]":
    """Rules of firewall.yml when the lab has one. First match wins; anything not matched is denied."""
    text = state["files"].get("firewall.yml")
    if text is None:
        return [], ""
    import yaml
    try:
        data = yaml.safe_load(text) or {}
        rules = data.get("rules")
        if not isinstance(rules, list):
            return [], "firewall.yml needs a `rules:` list"
        for i, r in enumerate(rules, 1):
            if not isinstance(r, dict) or not {"from", "to", "port", "action"} <= set(r) or r["action"] not in ("allow", "deny"):
                return [], f"firewall.yml rule {i} needs from, to, port and action (allow or deny)"
    except yaml.YAMLError as exc:
        return [], f"firewall.yml is not valid YAML: {exc.__class__.__name__}"
    return rules, ""


def reaches(world: dict, rules: list, source_zone: str, name: str, port: int) -> bool:
    host = world["hosts"][name]
    for r in rules:
        if str(r["from"]) not in ("any", source_zone):
            continue
        if str(r["to"]) not in ("any", name, host["zone"]):
            continue
        if str(r["port"]) not in ("any", str(port)):
            continue
        return r["action"] == "allow"
    return False


def scan(state: dict, args: list) -> tuple:
    usage = "usage: scan <host|address> [--from internet|users|mgmt|dmz]"
    world = w(state)
    source = "users"
    rest = list(args)
    if "--from" in rest:
        i = rest.index("--from")
        if i + 1 >= len(rest) or rest[i + 1] not in ("internet", "users", "mgmt", "dmz"):
            return 2, usage
        source = rest[i + 1]
        del rest[i:i + 2]
    if len(rest) != 1 or rest[0].startswith("-"):
        return 2, usage
    refused = out_of_scope(world, rest[0])
    if refused:
        return refused
    name = resolve_host(world, rest[0])
    rules, err = firewall_rules(state)
    if err:
        return 1, err
    world["scanned"].append(f"{name}:{source}")
    host = world["hosts"][name]
    rows = []
    for s in host["services"]:
        open_ = name not in world["isolated"] and ("firewall.yml" not in state["files"] or reaches(world, rules, source, name, s["port"]))
        rows.append((f"{s['port']}/tcp", "open" if open_ else "filtered", s["name"], s["product"] if open_ else ""))
    return 0, f"Scan of {name} ({host['ip']}) from zone {source} (simulated)\n" + table(rows, ("PORT", "STATE", "SERVICE", "VERSION"))


# ── SIEM ─────────────────────────────────────────────────────────────────────

SIEM_USAGE = ("usage: siem <field=value | field!=value | word> ... [| stats count by f[,g]] [| sort -count] [| head N] "
              "[| table f,g]\n       siem alerts | siem alert <id> | siem fields")


def _text(event: dict) -> str:
    fixed = f"{event['ts']} {event['host']} {event['source']}"
    return fixed + " " + " ".join(f"{k}={v}" for k, v in event.items() if k not in ("ts", "host", "source"))


def _match(event: dict, term: str) -> bool:
    if "!=" in term:
        field, _, value = term.partition("!=")
        return not fnmatch.fnmatchcase(str(event.get(field, "")).lower(), value.lower())
    if "=" in term:
        field, _, value = term.partition("=")
        return field in event and fnmatch.fnmatchcase(str(event[field]).lower(), value.lower())
    return term.lower() in _text(event).lower()


def _stages(args: list) -> list:
    out = [[]]
    for a in args:
        if a == "|":
            out.append([])
        else:
            out[-1].append(a)
    return out


def siem(state: dict, args: list) -> tuple:
    world = w(state)
    if not args:
        return 2, SIEM_USAGE
    if args[0] == "alerts":
        if not world["alerts"]:
            return 0, "No alerts."
        return 0, table([(a["id"], a["severity"], a["host"], a["title"]) for a in world["alerts"]], ("ID", "SEVERITY", "HOST", "TITLE"))
    if args[0] == "alert":
        hit = next((a for a in world["alerts"] if len(args) == 2 and a["id"].lower() == args[1].lower()), None)
        if hit is None:
            return 1, "usage: siem alert <id>  (ids are listed by `siem alerts`)"
        return 0, "\n".join(f"{k}: {v}" for k, v in hit.items())
    if args[0] == "fields":
        by_source: dict = {}
        for e in world["events"]:
            by_source.setdefault(e["source"], set()).update(k for k in e if k not in ("ts", "source"))
        return 0, "\n".join(f"{s}: {', '.join(sorted(f))}" for s, f in sorted(by_source.items())) or "No events."
    stages = _stages(args)
    events = [e for e in world["events"] if all(_match(e, t) for t in stages[0] if t != "*")]
    events.sort(key=lambda e: e["ts"])
    rows, fields = events, None
    for stage in stages[1:]:
        if len(stage) >= 4 and stage[0] == "stats" and stage[1] == "count" and stage[2] == "by":
            fields = [f for f in ",".join(stage[3:]).split(",") if f]
            counts: dict = {}
            for e in rows:
                key = tuple(str(e.get(f, "")) for f in fields)
                counts[key] = counts.get(key, 0) + 1
            rows = [{**dict(zip(fields, k)), "count": n} for k, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]
            fields = fields + ["count"]
        elif len(stage) == 2 and stage[0] == "sort":
            key = stage[1].lstrip("-")
            rows = sorted(rows, key=lambda e: (e.get(key, 0) if isinstance(e.get(key, 0), int) else str(e.get(key, ""))),
                          reverse=stage[1].startswith("-"))
        elif len(stage) == 2 and stage[0] == "head" and stage[1].isdigit():
            rows = rows[: int(stage[1])]
        elif len(stage) >= 2 and stage[0] == "table":
            fields = [f for f in ",".join(stage[1:]).split(",") if f]
        else:
            return 2, f"unsupported pipeline stage: {' '.join(stage) or '(empty)'}\n{SIEM_USAGE}"
    if not rows:
        return 0, "0 events."
    if fields:
        body = table([[e.get(f, "") for f in fields] for e in rows[:MAX_ROWS]], tuple(fields))
    else:
        body = "\n".join(_text(e) for e in rows[:MAX_ROWS])
    more = f"\n... {len(rows) - MAX_ROWS} more rows: narrow the search or use stats" if len(rows) > MAX_ROWS else ""
    return 0, f"{body}{more}\n{len(rows)} row(s)"


def netflow(state: dict, args: list) -> tuple:
    usage = "usage: netflow top | netflow host <address> | netflow port <number>"
    flows = w(state)["flows"]
    if args == ["top"]:
        totals: dict = {}
        for f in flows:
            key = (f["src"], f["dst"], f["dport"], f["proto"])
            n, b = totals.get(key, (0, 0))
            totals[key] = (n + 1, b + f["bytes"])
        rows = [(*k, n, b) for k, (n, b) in sorted(totals.items(), key=lambda kv: -kv[1][1])]
        return 0, table(rows[:MAX_ROWS], ("SRC", "DST", "DPORT", "PROTO", "FLOWS", "BYTES_OUT"))
    if len(args) == 2 and args[0] in ("host", "port"):
        if args[0] == "host":
            hit = [f for f in flows if args[1] in (f["src"], f["dst"])]
        else:
            hit = [f for f in flows if str(f["dport"]) == args[1]]
        if not hit:
            return 0, "No flows."
        rows = [(f["ts"], f["src"], f["dst"], f["dport"], f["proto"], f["bytes"], f["note"]) for f in hit[:MAX_ROWS]]
        more = f"\n... {len(hit) - MAX_ROWS} more" if len(hit) > MAX_ROWS else ""
        return 0, table(rows, ("TIME", "SRC", "DST", "DPORT", "PROTO", "BYTES_OUT", "INFO")) + more
    return 2, usage


# ── endpoint (EDR) ───────────────────────────────────────────────────────────

EDR_USAGE = ("usage: edr <host> ps | net | autoruns | ls [prefix] | cat <path> | hash <path>\n"
             "       edr <host> kill <pid> | delete <path> | remove-autorun <name> | isolate | release")


def edr(state: dict, args: list) -> tuple:
    world = w(state)
    if len(args) < 2:
        return 2, EDR_USAGE
    name = resolve_host(world, args[0])
    if name is None:
        return 1, f"edr: unknown host '{args[0]}'"
    verb, rest = args[1], args[2:]
    if verb in ("isolate", "release") and not rest:
        if verb == "isolate" and name not in world["isolated"]:
            world["isolated"].append(name)
        if verb == "release" and name in world["isolated"]:
            world["isolated"].remove(name)
        change(state, verb, name)
        return 0, f"{name}: {'isolated from the network (the EDR channel stays up)' if verb == 'isolate' else 'returned to the network'}"
    end = world["endpoints"].get(name)
    if end is None:
        return 1, f"edr: no agent data was collected for {name} in this lab"
    files = end.get("files", {})
    if verb == "ps" and not rest:
        return 0, table([(p["pid"], p["ppid"], p["user"], p["cmd"]) for p in end.get("procs", [])], ("PID", "PPID", "USER", "COMMAND"))
    if verb == "net" and not rest:
        return 0, table([(c["pid"], c["local"], c["remote"], c["state"]) for c in end.get("conns", [])], ("PID", "LOCAL", "REMOTE", "STATE"))
    if verb == "autoruns" and not rest:
        return 0, table([(a["name"], a["kind"], a["when"], a["user"], a["command"]) for a in end.get("autoruns", [])],
                        ("NAME", "KIND", "WHEN", "USER", "COMMAND"))
    if verb == "ls" and len(rest) <= 1:
        prefix = rest[0] if rest else ""
        rows = [(f["mtime"], f["owner"], len(f["content"]), p) for p, f in sorted(files.items()) if p.startswith(prefix)]
        return (0, table(rows, ("MODIFIED", "OWNER", "SIZE", "PATH"))) if rows else (1, f"edr: nothing under '{prefix}'")
    if verb in ("cat", "hash", "delete") and len(rest) == 1:
        f = files.get(rest[0])
        if f is None:
            return 1, f"edr: {rest[0]}: no such file on {name}"
        if verb == "cat":
            return 0, f["content"]
        if verb == "hash":
            return 0, f"sha256  {sha256(f['content'])}  {rest[0]}"
        del files[rest[0]]
        change(state, "delete", f"{name}:{rest[0]}")
        return 0, f"deleted {rest[0]} on {name}"
    if verb == "kill" and len(rest) == 1:
        procs = end.get("procs", [])
        hit = next((p for p in procs if str(p["pid"]) == rest[0]), None)
        if hit is None:
            return 1, f"edr: no process {rest[0]} on {name}"
        end["procs"] = [p for p in procs if p is not hit]
        end["conns"] = [c for c in end.get("conns", []) if str(c["pid"]) != rest[0]]
        change(state, "kill", f"{name}:{hit['name']}")
        return 0, f"killed {hit['pid']} ({hit['name']}) on {name}"
    if verb == "remove-autorun" and len(rest) == 1:
        runs = end.get("autoruns", [])
        if not any(a["name"] == rest[0] for a in runs):
            return 1, f"edr: no autorun entry '{rest[0]}' on {name}"
        end["autoruns"] = [a for a in runs if a["name"] != rest[0]]
        change(state, "remove-autorun", f"{name}:{rest[0]}")
        return 0, f"removed autorun '{rest[0]}' on {name}"
    return 2, EDR_USAGE


# ── identity ─────────────────────────────────────────────────────────────────

IAM_USAGE = ("usage: iam list | iam show <user> | iam disable <user> | iam enable <user> | iam remove-group <user> <group>\n"
             "       iam require-mfa <user> | iam reset <user> | iam revoke-sessions <user> | iam remove-key <user> <key-id>")


def iam(state: dict, args: list) -> tuple:
    accounts = w(state)["accounts"]
    if args == ["list"]:
        rows = [(n, a["type"], a["hr_status"], "yes" if a["enabled"] else "no", "yes" if a["mfa"] else "no", a["last_login"],
                 ",".join(a["groups"])) for n, a in accounts.items()]
        return 0, table(rows, ("ACCOUNT", "TYPE", "HR", "ENABLED", "MFA", "LAST_LOGIN", "GROUPS"))
    if len(args) < 2 or args[1] not in accounts:
        return (1, f"iam: no account '{args[1]}'") if len(args) >= 2 else (2, IAM_USAGE)
    verb, user, acct = args[0], args[1], accounts[args[1]]
    if verb == "show" and len(args) == 2:
        keys = "".join(f"\n  key {k['id']}: {k['comment']} (added {k['added']})" for k in acct["keys"])
        return 0, (f"{user}: type={acct['type']} hr={acct['hr_status']} enabled={acct['enabled']} mfa={acct['mfa']} "
                   f"last_login={acct['last_login']}\n  groups: {', '.join(acct['groups']) or '-'}\n  note: {acct['note'] or '-'}{keys}")
    if verb == "remove-group" and len(args) == 3:
        if args[2] not in acct["groups"]:
            return 1, f"iam: {user} is not in {args[2]}"
        acct["groups"].remove(args[2])
    elif verb == "remove-key" and len(args) == 3:
        if not any(k["id"] == args[2] for k in acct["keys"]):
            return 1, f"iam: {user} has no key {args[2]}"
        acct["keys"] = [k for k in acct["keys"] if k["id"] != args[2]]
    elif len(args) != 2:
        return 2, IAM_USAGE
    elif verb in ("disable", "enable"):
        acct["enabled"] = verb == "enable"
    elif verb == "require-mfa":
        acct["mfa"] = True
    elif verb == "reset":
        acct["password_reset"] = acct["sessions_revoked"] = True
    elif verb == "revoke-sessions":
        acct["sessions_revoked"] = True
    else:
        return 2, IAM_USAGE
    change(state, f"iam {verb}", user)
    return 0, f"{user}: {verb} done"


# ── firewall blocks, intelligence, evidence ──────────────────────────────────

def fw(state: dict, args: list) -> tuple:
    world = w(state)
    if args == ["list"]:
        return 0, "\n".join(world["blocked"]) or "Block list is empty."
    if len(args) == 2 and args[0] in ("block", "unblock"):
        target = args[1].strip().lower()
        if not target or any(c.isspace() for c in target):
            return 2, "usage: fw block <address|domain>"
        if args[0] == "block":
            if target not in world["blocked"]:
                world["blocked"].append(target)
        elif target in world["blocked"]:
            world["blocked"].remove(target)
        else:
            return 1, f"fw: {target} is not blocked"
        change(state, f"fw {args[0]}", target)
        return 0, f"{args[0]}ed {target} at the perimeter and the internal resolver"
    return 2, "usage: fw list | fw block <address|domain> | fw unblock <address|domain>"


def intel(state: dict, args: list) -> tuple:
    feed = w(state)["intel"]
    if args == ["list"]:
        return 0, "\n".join(sorted(feed)) or "No indicators."
    if len(args) != 1:
        return 2, "usage: intel <indicator> | intel list"
    return 0, feed.get(args[0].lower(), f"{args[0]}: no record. Absence of a record is not evidence that it is safe.")


def evidence(state: dict, args: list) -> tuple:
    usage = "usage: evidence collect <host> <path> | evidence collect log <source> | evidence list"
    world = w(state)
    if args == ["list"]:
        if not world["custody"]:
            return 0, "No evidence collected yet."
        return 0, table([(c["seq"], c["item"], c["sha256"][:16]) for c in world["custody"]], ("ORDER", "ITEM", "SHA256"))
    if len(args) != 3 or args[0] != "collect":
        return 2, usage
    if args[1] == "log":
        lines = [_text(e) for e in world["events"] if e["source"] == args[2]]
        if not lines:
            return 1, f"evidence: no log source '{args[2]}'"
        item, content = f"log:{args[2]}", "\n".join(lines)
    else:
        name = resolve_host(world, args[1])
        record = world["endpoints"].get(name or "", {}).get("files", {}).get(args[2])
        if record is None:
            return 1, f"evidence: {args[1]}:{args[2]} does not exist (deleted or never there)"
        item, content = f"{name}:{args[2]}", record["content"]
    world["seq"] += 1
    world["custody"].append({"seq": world["seq"], "item": item, "sha256": sha256(content)})
    return 0, f"collected {item}\nsha256 {sha256(content)}\nchain of custody entry #{len(world['custody'])}"


# ── cloud account ────────────────────────────────────────────────────────────

CLOUD_USAGE = ("usage: cloud buckets | cloud bucket <name> | cloud keys | cloud block-public <name> | cloud encrypt <name>\n"
               "       cloud access-logs <name> | cloud deactivate-key <id> | cloud create-key <owner>")


def cloud(state: dict, args: list) -> tuple:
    world = w(state)
    buckets, keys = world["buckets"], world["cloud_keys"]
    if args == ["buckets"]:
        return 0, table([(n, b["purpose"], "PUBLIC" if b["public"] else "private", "on" if b["encrypted"] else "off",
                          "on" if b["logging"] else "off") for n, b in buckets.items()],
                        ("BUCKET", "PURPOSE", "ACCESS", "ENCRYPTION", "ACCESS_LOGS"))
    if args == ["keys"]:
        return 0, table([(k, v["owner"], v["status"], v["created"], v["last_used_from"]) for k, v in keys.items()],
                        ("KEY_ID", "OWNER", "STATUS", "CREATED", "LAST_USED_FROM"))
    if len(args) != 2:
        return 2, CLOUD_USAGE
    verb, target = args
    if verb == "bucket" and target in buckets:
        return 0, "\n".join(buckets[target]["objects"])
    if verb in ("block-public", "encrypt", "access-logs") and target in buckets:
        field, value = {"block-public": ("public", False), "encrypt": ("encrypted", True), "access-logs": ("logging", True)}[verb]
        buckets[target][field] = value
    elif verb == "deactivate-key" and target in keys:
        keys[target]["status"] = "inactive"
    elif verb == "create-key" and any(v["owner"] == target for v in keys.values()):
        new_id = f"FXKEY{len(keys) + 1:04d}"
        keys[new_id] = {"owner": target, "status": "active", "created": "2026-12-28", "last_used_from": "-"}
        change(state, "cloud create-key", target)
        return 0, f"created {new_id} for {target}. Give it to the owner through the secrets store, never by mail."
    else:
        return 2, CLOUD_USAGE
    change(state, f"cloud {verb}", target)
    return 0, f"{target}: {verb} done"


def report_template(fields: list) -> str:
    """A blank report.yml. Each entry is (key, what to write)."""
    head = "# Your findings. Fill in every value; the grader compares them with what really happened.\n"
    return head + "".join(f"# {note}\n{key}: \n" for key, note in fields)


def dumps(value) -> str:
    return json.dumps(value)


TOOLS = {
    "assets": (assets, "list hosts, or one host's services"),
    "scan": (scan, "port scan an estate host (simulated)"),
    "siem": (siem, "search logs and alerts: siem source=auth | stats count by src_ip"),
    "netflow": (netflow, "network flow records"),
    "edr": (edr, "endpoint processes, connections, autoruns, files, isolation"),
    "iam": (iam, "accounts, groups, MFA, keys"),
    "fw": (fw, "block or unblock an address or domain"),
    "intel": (intel, "look an indicator up in the threat intelligence feed"),
    "evidence": (evidence, "collect files and logs with a hash and chain of custody"),
    "cloud": (cloud, "storage buckets and access keys of the cloud account"),
}
