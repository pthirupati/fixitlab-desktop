"""gcloud / gsutil / kubectl commands beyond the original compute-only surface.

Every write command here is translated into the SAME engine action the Cloud Console buttons send (`apply`), so the
console, the lab terminal and the grader share one state. Syntax follows the gcloud reference (cloud.google.com/sdk/gcloud/reference);
only the flags below exist: anything else answers like gcloud does for an unknown flag. Output is gcloud's default YAML
for `describe`, aligned tables for `list`, and `--format=json` is honoured for both.
"""

from __future__ import annotations

import json
from typing import Callable

import yaml

from . import gcp_model as gm
from . import gcp_objects
from . import gcp_model2 as m2

Apply = Callable[[str, str, dict], dict]


def _res(r: dict) -> dict:
    """Shape an engine action result like the shell results gcp_engine returns."""
    if r.get("ok") is False and "rc" not in r:
        err = r.get("error") or "failed"
        return {"ok": False, "rc": 1, "error": err, "stdout": "", "stderr": f"ERROR: (gcloud) {err}"}
    if "rc" in r:
        return r
    msg = r.get("message") or "Updated."
    return {"ok": True, "rc": 0, "stdout": msg, "stderr": "", "message": msg}


def _fail(msg: str) -> dict:
    return {"ok": False, "rc": 1, "error": msg, "stdout": "", "stderr": f"ERROR: (gcloud) {msg}"}


def _out(text: str) -> dict:
    return {"ok": True, "rc": 0, "stdout": text, "stderr": "", "message": text}


def _dump(obj, opts: dict) -> dict:
    fmt = (opts.get("format") or "").lower()
    if fmt.startswith("json"):
        return _out(json.dumps(obj, indent=2, default=str))
    return _out(yaml.safe_dump(obj, sort_keys=False, default_flow_style=False).rstrip())


def _table(headers: list[str], rows: list[list]) -> dict:
    widths = [len(h) for h in headers]
    for r in rows:
        for i, c in enumerate(r):
            widths[i] = max(widths[i], len(str(c)))
    lines = ["  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)).rstrip()]
    lines += ["  ".join(str(c).ljust(widths[i]) for i, c in enumerate(r)).rstrip() for r in rows]
    return _out("\n".join(lines))


def _truthy(opts: dict, key: str) -> bool | None:
    """gcloud booleans: --flag / --no-flag (stored as no_flag)."""
    if key in opts:
        return str(opts[key]).lower() != "false"
    if f"no_{key}" in opts:
        return False
    return None


def _strip(uri: str) -> str:
    return uri[len("gs://"):].rstrip("/") if uri.startswith("gs://") else uri.rstrip("/")


def _by(items, name, key="name"):
    return m2.by_name(items, name, key)


def _iam_cmd(state, sid, apply, action, args, opts, verb, **payload):
    member, role = opts.get("member") or "", opts.get("role") or ""
    if verb == "get-iam-policy":
        return None
    if not member or not role:
        return _fail("arguments --member and --role: Must be specified.")
    return _res(apply(sid, action, {**payload, "member": member, "role": role, "op": "remove" if verb.startswith("remove") else "add"}))


def _mem(opts: dict, key: str, default: str = "") -> int | None:
    raw = (opts.get(key) or default or "").upper().rstrip("B")
    if not raw:
        return None
    mult = 1
    if raw.endswith("G") or raw.endswith("GI"):
        mult, raw = 1024, raw.rstrip("I").rstrip("G")
    elif raw.endswith("M") or raw.endswith("MI"):
        raw = raw.rstrip("I").rstrip("M")
    return int(float(raw) * mult)


def _secs(raw: str | None) -> int | None:
    if not raw:
        return None
    return int(float(raw.rstrip("sS"))) if not raw.endswith(("m", "M")) else int(float(raw[:-1]) * 60)


# ── compute ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _compute(state, sid, apply, args, opts):
    sub, rest = args[0], args[1:]
    verb = rest[0] if rest else ""
    name = (rest[1] if len(rest) > 1 else "") or opts.get("name", "")
    if sub == "firewall-rules" and verb in ("update", "describe"):
        rule = _by(state.get("firewall_rules"), name)
        if not rule:
            return _fail(f"The resource 'projects/{state['project']['id']}/global/firewalls/{name}' was not found")
        if verb == "describe":
            return _dump({k: v for k, v in rule.items() if k != "id"}, opts)
        p = {"name": name}
        if opts.get("priority"):
            p["priority"] = opts["priority"]
        for flag, key in (("source_ranges", "source_ranges"), ("target_tags", "target_tags"), ("destination_ranges", "destination_ranges")):
            if flag in opts:
                p[key] = opts[flag]
        if opts.get("allow"):
            p["protocols"], p["action"] = opts["allow"], "ALLOW"
        if opts.get("rules"):
            p["protocols"] = opts["rules"]
        if opts.get("action"):
            p["action"] = opts["action"]
        dis = _truthy(opts, "disabled")
        if dis is not None:
            p["disabled"] = dis
        return _res(apply(sid, "update_firewall_rule", p))
    if sub == "instances" and verb in ("add-tags", "remove-tags"):
        vm = _by(state.get("instances"), name)
        if not vm:
            return _fail(f"The resource 'instances/{name}' was not found")
        tags = [t for t in (opts.get("tags") or "").split(",") if t]
        cur = list(vm.get("tags") or [])
        new = sorted(set(cur) | set(tags)) if verb == "add-tags" else [t for t in cur if t not in tags]
        return _res(apply(sid, "set_network_tags", {"instance_name": name, "tags": new}))
    if sub == "instances" and verb == "set-service-account":
        p = {"instance_name": name}
        if opts.get("service_account"):
            p["service_account"] = opts["service_account"]
        if "scopes" in opts:
            p["scopes"] = opts["scopes"]
        if opts.get("no_scopes"):
            p["scopes"] = []
        return _res(apply(sid, "set_service_account", p))
    if sub == "instances" and verb == "set-scheduling":
        p = {"instance_name": name}
        if opts.get("provisioning_model"):
            p["provisioning_model"] = opts["provisioning_model"]
        if _truthy(opts, "restart_on_failure") is not None:
            p["automatic_restart"] = _truthy(opts, "restart_on_failure")
        if opts.get("maintenance_policy"):
            p["on_host_maintenance"] = opts["maintenance_policy"]
        return _res(apply(sid, "set_scheduling", p))
    if sub == "ssh":
        vm = rest[0] if rest else ""
        if opts.get("command") == "true":  # the flag was given without its value
            return _fail("argument --command: expected one argument")
        r = apply(sid, "ssh_exec", {"instance_name": vm, "command": opts.get("command", ""), "via_iap": bool(opts.get("tunnel_through_iap"))})
        if r.get("ok"):
            return {"ok": r.get("rc", 0) == 0, "rc": r.get("rc", 0), "stdout": r.get("stdout", ""), "stderr": "" if r.get("rc", 0) == 0 else r.get("stdout", "")}
        return {"ok": False, "rc": 255, "error": r.get("error", ""), "stdout": "", "stderr": f"ssh: {r.get('error', 'connection failed')}"}
    if sub == "disks" and verb == "resize":
        size = (opts.get("size") or "").upper().rstrip("GB")
        return _res(apply(sid, "resize_disk", {"disk_name": name, "size_gb": size or 0}))
    if sub == "disks" and verb == "create" and opts.get("source_snapshot"):
        p = {"name": name, "snapshot": opts["source_snapshot"]}
        if opts.get("size"):
            p["size_gb"] = opts["size"].upper().rstrip("GB")
        if opts.get("type"):
            p["type"] = opts["type"]
        return _res(apply(sid, "create_disk_from_snapshot", p))
    if sub == "routes":
        if verb == "list":
            return _table(["NAME", "NETWORK", "DEST_RANGE", "NEXT_HOP", "PRIORITY"], [[r["name"], r.get("network", ""), r["dest"], r["next_hop"], r.get("priority", "")] for r in state.get("routes") or []])
        if verb == "create":
            return _res(apply(sid, "create_route", {"name": name, "network": opts.get("network"), "dest": opts.get("destination_range"),
                                                   "priority": opts.get("priority"), "tags": opts.get("tags"),
                                                   "next_hop": opts.get("next_hop_gateway") or opts.get("next_hop_instance") or opts.get("next_hop_vpn_tunnel")}))
        if verb == "delete":
            return _res(apply(sid, "delete_route", {"name": name}))
    if sub == "routers":
        if verb == "list":
            return _table(["NAME", "REGION", "NETWORK"], [[r["name"], r["region"], r["network"]] for r in state.get("routers") or []])
        if verb == "create":
            return _res(apply(sid, "create_router", {"name": name, "network": opts.get("network"), "region": opts.get("region")}))
        if verb == "nats" and len(rest) > 2 and rest[1] == "create":
            return _res(apply(sid, "create_nat", {"name": rest[2], "router": opts.get("router"),
                                                  "subnets": opts.get("nat_custom_subnet_ip_ranges", "")}))
    if sub == "networks" and rest and rest[0] == "peerings":
        verb2 = rest[1] if len(rest) > 1 else ""
        if verb2 == "list":
            rows = [[p["name"], n["name"], p["peer"], "ACTIVE" if m2.peering_active(state, n["name"], p["peer"]) else "INACTIVE"]
                    for n in state.get("networks") or [] for p in n.get("peerings") or []]
            return _table(["NAME", "NETWORK", "PEER_NETWORK", "STATE"], rows)
        if verb2 == "create":
            return _res(apply(sid, "create_peering", {"name": rest[2] if len(rest) > 2 else "", "network": opts.get("network"), "peer": opts.get("peer_network")}))
        if verb2 == "delete":
            return _res(apply(sid, "delete_peering", {"name": rest[2] if len(rest) > 2 else "", "network": opts.get("network")}))
    if sub == "networks" and rest and rest[0] == "subnets" and len(rest) > 2 and rest[1] == "update":
        net = next((n["name"] for n in state.get("networks") or [] if any(s["name"] == rest[2] for s in n.get("subnets") or [])), "")
        flag = _truthy(opts, "enable_private_ip_google_access")
        if flag is None:
            return _fail("Nothing to update: pass --enable-private-ip-google-access or --no-enable-private-ip-google-access")
        return _res(apply(sid, "update_subnet", {"network": net, "subnet": rest[2], "private_google_access": flag}))
    if sub == "networks" and rest and rest[0] == "vpc-access" and len(rest) > 3 and rest[1] == "connectors" and rest[2] == "create":
        return _res(apply(sid, "create_vpc_connector", {"name": rest[3], "network": opts.get("network"), "ip_range": opts.get("range"), "region": opts.get("region")}))
    if sub == "health-checks" and verb == "update" and len(rest) > 2:
        return _res(apply(sid, "update_health_check", {"name": rest[2], "port": opts.get("port"), "path": opts.get("request_path")}))
    if sub == "security-policies" and verb == "rules" or (sub == "security-policies" and verb in ("list", "describe")):
        return _armor(state, sid, apply, rest, opts)
    return None


def _armor(state, sid, apply, rest, opts):
    if rest and rest[0] == "list":
        return _table(["NAME", "RULES", "ATTACHED"], [[p["name"], len(p["rules"]), ",".join(p.get("attached_to") or [])] for p in state.get("armor_policies") or []])
    if rest and rest[0] == "describe":
        pol = _by(state.get("armor_policies"), rest[1] if len(rest) > 1 else "")
        return _dump({k: v for k, v in pol.items() if k != "id"}, opts) if pol else _fail("Security policy not found")
    verb = rest[1] if len(rest) > 1 else ""
    pr = rest[2] if len(rest) > 2 else ""
    pol = opts.get("security_policy") or ""
    if verb == "list":
        p = _by(state.get("armor_policies"), pol)
        return _table(["PRIORITY", "ACTION", "MATCH"], [[r["priority"], r["action"], r["match"]] for r in p["rules"]]) if p else _fail("Security policy not found")
    if verb == "describe":
        p = _by(state.get("armor_policies"), pol)
        rule = next((r for r in (p or {}).get("rules", []) if str(r["priority"]) == str(pr)), None)
        if rule is None:
            return _fail("Security policy rule not found" if pr else "argument PRIORITY: Must be specified.")
        return _dump(rule, opts)
    if verb == "create":
        return _res(apply(sid, "armor_add_rule", {"policy": pol, "priority": pr, "action": opts.get("action") or "deny(403)",
                                                  "src_ranges": opts.get("src_ip_ranges"), "description": opts.get("description")}))
    if verb == "update":
        return _res(apply(sid, "armor_update_rule", {"policy": pol, "priority": pr, "action": opts.get("action"), "src_ranges": opts.get("src_ip_ranges"),
                                                     "new_priority": opts.get("new_priority")}))
    if verb == "delete":
        return _res(apply(sid, "armor_delete_rule", {"policy": pol, "priority": pr}))
    return _fail(f"Invalid choice: '{verb}'.")


# ── IAM / storage ────────────────────────────────────────────────────────────────────────────────────────────────
def _iam(state, sid, apply, args, opts):
    if args[:2] == ["service-accounts", "list"]:
        return _table(["DISPLAY NAME", "EMAIL"], [[s.get("display", ""), s["email"]] for s in state.get("service_accounts") or []])
    return None


def _storage(state, sid, apply, args, opts):
    """`gcloud storage ...` (the modern replacement of gsutil)."""
    # A boolean flag written before the URL swallows it: give the URL back.
    for key, value in list(opts.items()):
        if str(value).startswith("gs://"):
            opts[key] = "true"
            args = [*args, value]
    if args[:1] in (["cp"], ["rm"]):
        urls = [a for a in args[1:] if not a.startswith("-")]
        precondition = opts.get("if_generation_match")
        if args[0] == "cp":
            if len(urls) != 2:
                return _fail("(gcloud.storage.cp) argument SOURCE DESTINATION: Must be specified.")
            return _res(apply(sid, "copy_object", {"source": urls[0], "destination": urls[1], "if_generation_match": precondition}))
        if not urls:
            return _fail("(gcloud.storage.rm) argument URLS: Must be specified.")
        bucket, _, key = _strip(urls[0]).partition("/")
        recursive = "recursive" in opts or "-r" in args or "-R" in args
        if not key:
            if not recursive:
                return _fail("(gcloud.storage.rm) Deleting a bucket needs --recursive.")
            return _res(apply(sid, "delete_bucket", {"name": bucket}))
        key, _, gen = key.partition("#")
        return _res(apply(sid, "delete_object", {"bucket": bucket, "name": key, "generation": gen,
                                                 "if_generation_match": precondition,
                                                 "all_versions": "all_versions" in opts or "-a" in args}))
    if args[:1] == ["ls"]:
        every = "all_versions" in opts or "-a" in args
        urls = [a for a in args[1:] if not a.startswith("-")]
        if urls:
            b = _by(state.get("buckets"), _strip(urls[0]))
            return _out(gcp_objects.listing(state, b, every)) if b else _fail(f"gs://{_strip(urls[0])} not found: 404")
        return _out("\n".join(f"gs://{b['name']}/" for b in state.get("buckets") or []))
    if args[:2] == ["buckets", "list"]:
        return _table(["NAME", "LOCATION", "UNIFORM", "PAP"], [[b["name"], b.get("location", ""), b.get("uniform_access"), b.get("public_access_prevention")] for b in state.get("buckets") or []])
    if len(args) == 2 and args[0] == "buckets" and args[1] in ("add-iam-policy-binding", "remove-iam-policy-binding", "describe", "update",
                                                              "get-iam-policy"):
        return _fail(f"(gcloud.storage.buckets.{args[1]}) argument URL: Must be specified.")
    if len(args) >= 3 and args[0] == "buckets":
        verb, bucket = args[1], _strip(args[2])
        b = _by(state.get("buckets"), bucket)
        if not b:
            return _fail(f"gs://{bucket} bucket does not exist.")
        if verb == "get-iam-policy":
            return _dump({"bindings": [{"members": [x["member"]], "role": x["role"]} for x in b.get("iam") or []]}, opts)
        if verb in ("add-iam-policy-binding", "remove-iam-policy-binding"):
            return _iam_cmd(state, sid, apply, "remove_bucket_iam" if verb.startswith("remove") else "add_bucket_iam", args, opts, verb, bucket=bucket)
        if verb == "describe":
            return _dump({"name": bucket, "uniform_bucket_level_access": b.get("uniform_access"), "public_access_prevention": b.get("public_access_prevention"),
                          "versioning_enabled": bool(b.get("versioning")), "iam": b.get("iam") or [], "public_via": m2_exposure(b)}, opts)
        if verb == "update":
            msgs = []
            versioning = _truthy(opts, "versioning")
            if versioning is not None:
                msgs.append(apply(sid, "set_bucket_versioning", {"bucket": bucket, "enabled": versioning}))
            u = _truthy(opts, "uniform_bucket_level_access")
            if u is not None:
                msgs.append(apply(sid, "set_bucket_uniform_access", {"bucket": bucket, "enabled": u}))
            # gcloud's flag is a boolean (--[no-]public-access-prevention)
            pap = _truthy(opts, "public_access_prevention")
            if pap is not None:
                value = opts.get("public_access_prevention")
                if value not in ("enforced", "inherited"):
                    value = "enforced" if pap else "inherited"
                msgs.append(apply(sid, "set_bucket_public_access_prevention", {"bucket": bucket, "value": value}))
            if not msgs:
                return _fail("Nothing to update.")
            bad = next((m for m in msgs if m.get("ok") is False), None)
            return _res(bad or msgs[-1])
    return None


def m2_exposure(b: dict) -> list[str]:
    return gm.bucket_exposure(b)


# ── secrets ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _secrets(state, sid, apply, args, opts):
    verb = args[0] if args else ""
    if verb == "list":
        return _table(["NAME", "VERSIONS"], [[s["name"], len(s["versions"])] for s in state.get("secrets") or []])
    if verb == "create" and len(args) > 1:
        return _res(apply(sid, "create_secret", {"name": args[1]}))
    if verb == "describe" and len(args) > 1:
        s = _by(state.get("secrets"), args[1])
        return _dump({"name": f"projects/{state['project']['id']}/secrets/{s['name']}", "replication": {"automatic": {}}}, opts) if s else _fail("Secret not found")
    if verb in ("get-iam-policy", "add-iam-policy-binding", "remove-iam-policy-binding") and len(args) > 1:
        s = _by(state.get("secrets"), args[1])
        if not s:
            return _fail("Secret not found")
        if verb == "get-iam-policy":
            return _dump({"bindings": [{"members": [x["member"]], "role": x["role"]} for x in s.get("iam") or []]}, opts)
        return _iam_cmd(state, sid, apply, "secret_iam", args, opts, verb, secret=args[1])
    if verb == "versions" and len(args) > 1:
        sub = args[1]
        sec = opts.get("secret") or (args[2] if len(args) > 2 and sub in ("list", "add") else "")
        if sub == "list":
            s = _by(state.get("secrets"), sec)
            return _table(["NAME", "STATE", "CREATED"], [[v["version"], v["state"], v.get("created", "")] for v in s["versions"]]) if s else _fail("Secret not found")
        if sub == "add":
            return _res(apply(sid, "add_secret_version", {"name": sec}))
        if sub == "access":
            who = opts.get("impersonate_service_account")
            r = apply(sid, "secret_access", {"secret": sec, "version": args[2] if len(args) > 2 else "latest",
                                             **({"as_member": f"serviceAccount:{who}"} if who and who != "true" else {})})
            return _out("s3cr3t-value (payload hidden in the lab)") if r.get("granted") else _fail(r.get("why", r.get("error", "failed")))
        if sub in ("enable", "disable", "destroy"):
            return _res(apply(sid, "secret_version", {"secret": sec, "version": args[2] if len(args) > 2 else "", "op": sub}))
    return None


# ── Cloud SQL ────────────────────────────────────────────────────────────────────────────────────────────────────
def _sql(state, sid, apply, args, opts):
    verb = args[1] if len(args) > 1 and args[0] == "instances" else (args[0] if args else "")
    if args[:2] == ["instances", "list"]:
        return _table(["NAME", "DATABASE_VERSION", "REGION", "TIER", "PRIMARY_ADDRESS", "STATUS"], [[d["name"], d["database_version"], d["region"], d["tier"], d.get("ip", ""), d["state"]] for d in state.get("cloud_sql_instances") or []])
    if args[:2] == ["instances", "describe"] and len(args) > 2:
        d = _by(state.get("cloud_sql_instances"), args[2])
        if not d:
            return _fail("The Cloud SQL instance does not exist.")
        return _dump({"name": d["name"], "state": d["state"], "databaseVersion": d["database_version"], "availabilityType": d["availability"],
                      "ipAddresses": [{"type": "PRIMARY", "ipAddress": d.get("ip")}] if d["public_ip_enabled"] else [],
                      "settings": {"authorizedNetworks": [a["value"] for a in d["authorized_networks"]], "backupConfiguration": {
                          "enabled": d["backups"]["enabled"], "pointInTimeRecoveryEnabled": d["backups"]["pitr"],
                          "backupRetentionSettings": {"retainedBackups": d["backups"]["retained"]}},
                          "dataDiskSizeGb": d["storage_gb"], "storageAutoResize": d["auto_resize"]},
                      "storageUsedGb": d["storage_used_gb"]}, opts)
    if args[:2] == ["instances", "patch"] and len(args) > 2:
        p = {"name": args[2]}
        if "authorized_networks" in opts:
            r = apply(sid, "sql_set_networks", {"name": args[2], "networks": "" if opts["authorized_networks"] in ("", "true") else opts["authorized_networks"]})
            if r.get("ok") is False:
                return _res(r)
        if _truthy(opts, "backup") is not None:
            p["backup_enabled"] = _truthy(opts, "backup")
        if opts.get("backup_start_time"):
            p["backup_enabled"] = True
        if _truthy(opts, "enable_point_in_time_recovery") is not None:
            p["pitr"] = _truthy(opts, "enable_point_in_time_recovery")
        if opts.get("retained_backups_count"):
            p["retained_backups"] = opts["retained_backups_count"]
        if _truthy(opts, "storage_auto_increase") is not None:
            p["auto_resize"] = _truthy(opts, "storage_auto_increase")
        if opts.get("storage_size"):
            p["storage_gb"] = opts["storage_size"].upper().rstrip("GB")
        if opts.get("availability_type"):
            p["availability"] = opts["availability_type"].upper()
        if _truthy(opts, "assign_ip") is not None:
            p["public_ip_enabled"] = _truthy(opts, "assign_ip")
        return _res(apply(sid, "sql_update", p))
    if args[:2] == ["backups", "create"]:
        return _res(apply(sid, "sql_backup", {"name": opts.get("instance") or opts.get("i")}))
    if args[:2] == ["backups", "list"]:
        d = _by(state.get("cloud_sql_instances"), opts.get("instance"))
        return _table(["ID", "TYPE", "STATUS"], [[b["id"], b["type"], b["status"]] for b in (d or {}).get("backup_runs", [])]) if d else _fail("instance not found")
    if verb == "connect" and len(args) > 1:
        r = apply(sid, "sql_probe", {"name": args[1], "source_ip": state.get("client_ip") or gm.CORP_CLIENT_IP})
        return _out(r["message"]) if r.get("verdict") == "CONNECTED" else _fail(r.get("why", "connection failed"))
    return None


# ── Cloud Run / Functions ────────────────────────────────────────────────────────────────────────────────────────
def _run(state, sid, apply, args, opts):
    if args[:2] == ["services", "list"]:
        return _table(["SERVICE", "REGION", "URL", "LAST DEPLOYED"], [[s["name"], s["region"], s["url"], s["revisions"][-1]["name"]] for s in state.get("cloud_run_services") or []])
    if args[:1] == ["revisions"] and args[1:2] == ["list"]:
        s = _by(state.get("cloud_run_services"), opts.get("service"))
        return _table(["REVISION", "TRAFFIC", "PORT", "MEMORY", "IMAGE"], [[r["name"], f"{r.get('traffic_pct', 0)}%", r.get("container_port"), f"{r.get('memory_mb')}Mi", r.get("image")] for r in s["revisions"]]) if s else _fail("service not found")
    if len(args) >= 3 and args[0] == "services":
        verb, name = args[1], args[2]
        s = _by(state.get("cloud_run_services"), name)
        if not s:
            return _fail(f"Cannot find service [{name}]")
        if verb == "describe":
            return _dump({"name": name, "url": s["url"], "ingress": s["ingress"], "traffic": s["traffic"],
                          "template": {"containers": [{"image": s["image"], "ports": [{"containerPort": s["container_port"]}], "resources": {"limits": {"memory": f"{s['memory_mb']}Mi"}},
                                                       "env": [{"name": k, "value": v} for k, v in s["env"].items()]}]}, "latestRevision": s["revisions"][-1]["name"]}, opts)
        if verb == "update":
            p = {"name": name}
            if opts.get("port"):
                p["container_port"] = opts["port"]
            if opts.get("memory"):
                p["memory_mb"] = _mem(opts, "memory")
            if opts.get("set_env_vars"):
                p["env"] = opts["set_env_vars"]
            if opts.get("ingress"):
                p["ingress"] = opts["ingress"]
            if opts.get("image"):
                p["image"] = opts["image"]
            return _res(apply(sid, "run_update", p))
        if verb == "update-traffic":
            if opts.get("to_latest"):
                return _res(apply(sid, "run_set_traffic", {"name": name, "traffic": [{"latest": True, "percent": 100}]}))
            spec = opts.get("to_revisions") or ""
            return _res(apply(sid, "run_set_traffic", {"name": name, "traffic": [{"revision": a.split("=")[0], "percent": a.split("=")[1] if "=" in a else 100} for a in spec.split(",") if a]}))
        if verb in ("add-iam-policy-binding", "remove-iam-policy-binding", "get-iam-policy"):
            if verb == "get-iam-policy":
                return _dump({"bindings": [{"members": [x["member"]], "role": x["role"]} for x in s.get("iam") or []]}, opts)
            return _iam_cmd(state, sid, apply, "run_iam", args, opts, verb, name=name)
    return None


def _functions(state, sid, apply, args, opts):
    if args[:1] == ["list"]:
        return _table(["NAME", "STATE", "TRIGGER", "REGION", "RUNTIME"], [[f["name"], f["status"], f["trigger"], f["region"], f["runtime"]] for f in state.get("cloud_functions") or []])
    verb, name = (args + ["", ""])[:2]
    f = _by(state.get("cloud_functions"), name)
    if verb == "describe":
        return _dump({"name": name, "runtime": f["runtime"], "environmentVariables": f["env"], "availableMemoryMb": f["memory_mb"], "timeout": f"{f['timeout_s']}s",
                      "vpcConnector": f["vpc_connector"] or None, "url": f["url"]}, opts) if f else _fail("function not found")
    if verb == "deploy":
        if not f:
            return _fail(f"Function {name} does not exist: create it in the console or with create flags (only redeploying existing functions is modelled).")
        p = {"name": name, "env": opts.get("set_env_vars") or opts.get("update_env_vars"), "vpc_connector": opts.get("vpc_connector"), "runtime": opts.get("runtime")}
        if opts.get("memory"):
            p["memory_mb"] = _mem(opts, "memory")
        if opts.get("timeout"):
            p["timeout_s"] = _secs(opts["timeout"])
        return _res(apply(sid, "function_update", p))
    if verb == "call":
        r = apply(sid, "function_probe", {"name": name, "as_member": "user:" + (state.get("session") or {}).get("user", "admin@fixitlab.io")})
        return _out(r["message"]) if r.get("status") == 200 else _fail(r.get("message", "failed"))
    if verb in ("add-iam-policy-binding", "remove-iam-policy-binding"):
        return _iam_cmd(state, sid, apply, "function_iam", args, opts, verb, name=name)
    return None


# ── Pub/Sub, GKE, Logging ────────────────────────────────────────────────────────────────────────────────────────
def _pubsub(state, sid, apply, args, opts):
    if args[:2] == ["topics", "list"]:
        return _table(["NAME"], [[t["name"]] for t in state.get("pubsub_topics") or []])
    if args[:2] == ["subscriptions", "list"]:
        return _table(["NAME", "TOPIC", "ACK_DEADLINE", "DEAD_LETTER"], [[s["name"], t["name"], s["ack_deadline_s"], (s.get("dead_letter") or {}).get("topic", "")] for t in state.get("pubsub_topics") or [] for s in t.get("subscriptions") or []])
    if len(args) >= 3 and args[0] == "subscriptions":
        verb, name = args[1], args[2]
        t = next((x for x in state.get("pubsub_topics") or [] if _by(x.get("subscriptions"), name)), None)
        if not t:
            return _fail(f"Resource not found (resource=subscriptions/{name}).")
        s = _by(t["subscriptions"], name)
        if verb == "describe":
            return _dump({"name": name, "topic": t["name"], "ackDeadlineSeconds": s["ack_deadline_s"],
                          "deadLetterPolicy": {"deadLetterTopic": s["dead_letter"]["topic"], "maxDeliveryAttempts": s["dead_letter"]["max_attempts"]} if s["dead_letter"]["topic"] else None}, opts)
        if verb == "update":
            return _res(apply(sid, "pubsub_update_sub", {"topic": t["name"], "subscription": name, "ack_deadline_s": opts.get("ack_deadline"),
                                                         "dead_letter_topic": opts.get("dead_letter_topic"), "max_attempts": opts.get("max_delivery_attempts")}))
        if verb in ("add-iam-policy-binding", "remove-iam-policy-binding"):
            return _iam_cmd(state, sid, apply, "pubsub_iam", args, opts, verb, topic=t["name"], subscription=name, scope="subscription")
    if len(args) >= 3 and args[0] == "topics" and args[1] in ("add-iam-policy-binding", "remove-iam-policy-binding", "get-iam-policy"):
        t = _by(state.get("pubsub_topics"), args[2])
        if not t:
            return _fail("topic not found")
        if args[1] == "get-iam-policy":
            return _dump({"bindings": [{"members": [x["member"]], "role": x["role"]} for x in t.get("iam") or []]}, opts)
        return _iam_cmd(state, sid, apply, "pubsub_iam", args, opts, args[1], topic=args[2], scope="topic")
    return None


def _container(state, sid, apply, args, opts):
    if args[:2] == ["clusters", "list"]:
        return _table(["NAME", "LOCATION", "MASTER_VERSION", "MASTER_IP", "NUM_NODES", "STATUS"], [[c["name"], c["location"], c["version"], c["endpoint"], m2.gke_schedule(c)["nodes"], c["status"]] for c in state.get("gke_clusters") or []])
    if len(args) >= 3 and args[0] == "clusters":
        verb, name = args[1], args[2]
        c = _by(state.get("gke_clusters"), name)
        if not c:
            return _fail(f"cluster {name} not found")
        if verb == "describe":
            return _dump({"name": name, "currentMasterVersion": c["version"], "endpoint": c["endpoint"], "masterAuthorizedNetworksConfig": {"enabled": c["master_authorized_networks"]["enabled"], "cidrBlocks": [{"cidrBlock": x} for x in c["master_authorized_networks"]["cidrs"]]},
                          "nodePools": [{"name": p["name"], "machineType": p["machine_type"], "initialNodeCount": p["node_count"], "version": p["version"], "autoscaling": {"enabled": p["autoscaling"]["enabled"], "minNodeCount": p["autoscaling"]["min"], "maxNodeCount": p["autoscaling"]["max"]}} for p in c["node_pools"]]}, opts)
        if verb == "update":
            en = _truthy(opts, "enable_master_authorized_networks")
            if en is None and "master_authorized_networks" not in opts:
                return _fail("Nothing to update.")
            cidrs = opts.get("master_authorized_networks", ",".join(c["master_authorized_networks"]["cidrs"]))
            return _res(apply(sid, "gke_master_networks", {"cluster": name, "enabled": True if en is None else en, "cidrs": "" if cidrs == "true" else cidrs}))
        if verb == "resize":
            return _res(apply(sid, "gke_update_pool", {"cluster": name, "pool": opts.get("node_pool") or "default-pool", "node_count": opts.get("num_nodes")}))
        if verb == "upgrade":
            return _res(apply(sid, "gke_update_pool", {"cluster": name, "pool": opts.get("node_pool") or "default-pool", "version": opts.get("cluster_version") or c["version"]}))
        if verb == "get-credentials":
            r = apply(sid, "gke_kubectl", {"cluster": name, "command": "cluster-info"})
            return _out(f"Fetching cluster endpoint and auth data.\nkubeconfig entry generated for {name}.") if r.get("ok") else _fail(r.get("error", ""))
    if len(args) >= 3 and args[0] == "node-pools" and args[1] == "update":
        return _res(apply(sid, "gke_update_pool", {k: v for k, v in {"cluster": opts.get("cluster"), "pool": args[2], "autoscale": _truthy(opts, "enable_autoscaling"),
                                                                     "min": opts.get("min_nodes"), "max": opts.get("max_nodes")}.items() if v is not None}))
    return None


def kubectl(state, sid, apply, tokens, opts):
    """`kubectl get pods|nodes`, `kubectl cluster-info` against the project's GKE cluster (the console client IP is the source)."""
    clusters = state.get("gke_clusters") or []
    c = _by(clusters, opts.get("context") or opts.get("cluster")) or (clusters[0] if clusters else None)
    if not c:
        return _fail("The connection to the server was refused: no cluster")
    cmd = " ".join(tokens)
    if not cmd.startswith(("get pods", "get nodes", "cluster-info")):
        return _fail("error: this lab supports kubectl get pods, kubectl get nodes and kubectl cluster-info")
    r = apply(sid, "gke_kubectl", {"cluster": c["name"], "command": cmd})
    return _out(r["message"]) if r.get("ok") else {"ok": False, "rc": 1, "error": r.get("error", ""), "stdout": "", "stderr": r.get("error", "")}


def _logging(state, sid, apply, args, opts):
    verb = args[0] if args else ""
    if args[:2] == ["sinks", "list"]:
        return _table(["NAME", "DESTINATION", "FILTER"], [["_Default", "logging.googleapis.com/projects/_/buckets/_Default", ""]] + [[s["name"], s["destination"], s["filter"]] for s in state.get("log_sinks") or []])
    if args[:2] == ["sinks", "describe"] and len(args) > 2:
        if args[2] == "_Default":
            return _dump({"name": "_Default", "destination": "logging.googleapis.com/projects/_/buckets/_Default", "exclusions": [{"name": e["name"], "filter": e["filter"], "disabled": e["disabled"]} for e in state.get("log_exclusions") or []]}, opts)
        s = _by(state.get("log_sinks"), args[2])
        return _dump({k: v for k, v in s.items()}, opts) if s else _fail("sink not found")
    if args[:2] == ["sinks", "create"] and len(args) > 3:
        return _res(apply(sid, "log_sink_update", {"create": True, "name": args[2], "destination": args[3], "filter": opts.get("log_filter", "")}))
    if args[:2] == ["sinks", "update"] and len(args) > 2:
        name = args[2]
        if name == "_Default":
            out = None
            if opts.get("remove_exclusions"):
                for n in opts["remove_exclusions"].split(","):
                    out = apply(sid, "log_exclusion_update", {"name": n, "delete": True})
            for key in ("add_exclusion", "update_exclusion"):
                if opts.get(key):
                    kv = dict(x.split("=", 1) for x in opts[key].split(",") if "=" in x)
                    p = {"name": kv.get("name", ""), "filter": kv.get("filter", "")}
                    if kv.get("disabled"):
                        p["disabled"] = kv["disabled"].lower() == "true"
                    out = apply(sid, "log_exclusion_update", p)
            return _res(out) if out else _fail("Nothing to update: use --add-exclusion, --update-exclusion or --remove-exclusions")
        p = {"name": name}
        if "log_filter" in opts:
            p["filter"] = opts["log_filter"]
        if _truthy(opts, "disabled") is not None:
            p["disabled"] = _truthy(opts, "disabled")
        return _res(apply(sid, "log_sink_update", p))
    if verb == "write" and len(args) > 2:
        r = apply(sid, "log_write_test", {"severity": opts.get("severity", "DEFAULT"), "message": args[2]})
        return _res(r)
    if verb == "read":
        rows = state.get("log_entries") or []
        return _out("\n".join(f"{e['severity']:<8} {e.get('instance', '')}: {e['message']}" for e in rows[:20]) or "(no entries)")
    return None


def _kms(state, sid, apply, args, opts):
    """`gcloud kms ...`: one engine action, so a change is saved like any other."""
    return _res(apply(sid, "kms_cli", {"args": args, "opts": opts}))


GROUPS = {"kms": _kms, "compute": _compute, "iam": _iam, "storage": _storage, "secrets": _secrets, "sql": _sql, "run": _run, "functions": _functions,
          "pubsub": _pubsub, "container": _container, "logging": _logging}


def run(state: dict, sid: str, positionals: list[str], opts: dict, apply: Apply) -> dict | None:
    group, args = positionals[0], positionals[1:]
    fn = GROUPS.get(group)
    if not fn or not args:
        return None
    try:
        return fn(state, sid, apply, args, opts)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        return _fail(f"Invalid arguments: {exc}")
