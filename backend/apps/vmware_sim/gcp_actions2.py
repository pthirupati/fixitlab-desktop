"""Console and CLI actions for the second wave of GCP labs (Cloud SQL, Secret Manager, Cloud Run, Cloud Functions, Pub/Sub,
GKE, Cloud Armor, Logging, VPC peering, subnets, disks from snapshots).

`HANDLERS[action](state, payload) -> dict` mutates the engine state and returns `{ok, message|error, ...}`; the engine
(`gcp_actions.apply`) dispatches here. Each action refuses what the platform refuses and never clears a lab fault as a
side effect: faults are repaired only by changing configuration. Probes (connect, request, kubectl, access, test write)
record `evidence` rows so a lab can require that the learner verified the fix, and the Console shows the same rows.
"""

from __future__ import annotations

import re

from . import gcp_model as gm
from . import gcp_model2 as m2

Result = dict


def _err(msg: str) -> Result:
    return {"ok": False, "error": msg}


def _ok(msg: str, **extra) -> Result:
    return {"ok": True, "message": msg, **extra}


def _list(raw) -> list[str]:
    if isinstance(raw, str):
        return [t.strip() for t in re.split(r"[,\s]+", raw) if t.strip()]
    return [str(t).strip() for t in raw or [] if str(t).strip()]


def _int(p: dict, key: str, default: int | None = None) -> int | None:
    v = p.get(key)
    if v in (None, ""):
        return default
    try:
        return int(float(v))
    except (TypeError, ValueError):
        raise ValueError(f"{key} must be a number") from None


def _member(state: dict, p: dict) -> str:
    return p.get("as_member") or f"user:{(state.get('session') or {}).get('user') or 'admin@fixitlab.io'}"


def _bindings(res: dict, p: dict, *, allow_public: bool = True) -> Result:
    member, role, op = (p.get("member") or "").strip(), (p.get("role") or "").strip(), (p.get("op") or "add")
    if not member or role not in gm.ROLE_PERMISSIONS:
        return _err("A member and a known role are required")
    if member not in gm.PUBLIC_MEMBERS and ":" not in member:
        return _err("Member must look like user:name@example.com, serviceAccount:name@project.iam.gserviceaccount.com, group:... or allUsers")
    iam = res.setdefault("iam", [])
    if op == "remove":
        n = len(iam)
        res["iam"] = [b for b in iam if not (b["member"] == member and b["role"] == role)]
        return _ok(f"Removed {role} from {member}") if len(res["iam"]) != n else _err("Binding not found")
    if not any(b["member"] == member and b["role"] == role for b in iam):
        iam.append({"member": member, "role": role})
    return _ok(f"Granted {role} to {member}")


# ── Cloud SQL ───────────────────────────────────────────────────────────────────────────────────────────────────
def _sql(state: dict, p: dict) -> dict | None:
    return m2.by_name(state.get("cloud_sql_instances"), p.get("name") or p.get("instance"))


def sql_set_networks(state, p):
    db = _sql(state, p)
    if not db:
        return _err("Cloud SQL instance not found")
    nets = _list(p.get("networks"))
    for n in nets:
        if not m2.valid_cidr(n):
            return _err(f"'{n}' is not a valid CIDR range")
    db["authorized_networks"] = [{"name": f"net-{i + 1}", "value": n} for i, n in enumerate(nets)]
    return _ok(f"Authorized networks of {db['name']}: {', '.join(nets) or 'none'}")


def sql_update(state, p):
    db = _sql(state, p)
    if not db:
        return _err("Cloud SQL instance not found")
    try:
        if "backup_enabled" in p:
            db["backups"]["enabled"] = bool(p["backup_enabled"])
            if not db["backups"]["enabled"]:
                db["backups"]["pitr"] = False
        if "pitr" in p:
            if p["pitr"] and not db["backups"]["enabled"]:
                return _err("Point-in-time recovery requires automated backups to be enabled")
            db["backups"]["pitr"] = bool(p["pitr"])
        if _int(p, "retained_backups") is not None:
            n = _int(p, "retained_backups")
            if not 1 <= n <= 365:
                return _err("Retained backups must be between 1 and 365")
            db["backups"]["retained"] = n
        if _int(p, "storage_gb") is not None:
            n = _int(p, "storage_gb")
            if n < db["storage_gb"]:
                return _err(f"Storage can only grow: {n} GB is below the current {db['storage_gb']} GB (disks cannot be shrunk)")
            db["storage_gb"] = n
        if "auto_resize" in p:
            db["auto_resize"] = bool(p["auto_resize"])
        if p.get("availability"):
            if p["availability"] not in ("ZONAL", "REGIONAL"):
                return _err("availability must be ZONAL or REGIONAL")
            db["availability"] = p["availability"]
        if "public_ip_enabled" in p:
            if not p["public_ip_enabled"] and not db.get("private_network"):
                return _err("Cannot disable the public IP: the instance has no private IP")
            db["public_ip_enabled"] = bool(p["public_ip_enabled"])
    except ValueError as exc:
        return _err(str(exc))
    if db["auto_resize"] and db["storage_used_gb"] >= db["storage_gb"] * 0.95 and db["storage_gb"] > db["storage_used_gb"]:
        db["storage_gb"] += 50   # the storage auto-increase kicks in when the disk is nearly full
    return _ok(f"Updated Cloud SQL instance {db['name']}")


def sql_backup(state, p):
    db = _sql(state, p)
    if not db:
        return _err("Cloud SQL instance not found")
    run = {"id": f"{1700000000 + gm.tick(state)}", "type": "ON_DEMAND", "status": "SUCCESSFUL", "instance": db["name"]}
    db["backup_runs"].append(run)
    return _ok(f"Backup {run['id']} of {db['name']} completed", backup=run)


def sql_probe(state, p):
    ok, why = m2.sql_connect(state, p.get("name") or p.get("instance") or "", source_ip=(p.get("source_ip") or "").strip(),
                             source_vm=(p.get("source_vm") or "").strip())
    src = p.get("source_vm") or p.get("source_ip") or ""
    db = _sql(state, p) or {}
    writable = bool(ok) and db.get("storage_used_gb", 0) < db.get("storage_gb", 1)
    if ok and not writable:
        why += "; BUT the disk is full: reads work, every write fails ('could not extend file: No space left on device')"
    gm.evidence(state, "sql_connect", instance=p.get("name") or p.get("instance"), source=src, ok=ok, writable=writable, why=why)
    return _ok(("CONNECTED: " if ok else "FAILED: ") + why, verdict="CONNECTED" if ok else "FAILED", why=why, writable=writable)


# ── Secret Manager ──────────────────────────────────────────────────────────────────────────────────────────────
def secret_iam(state, p):
    sec = m2.by_name(state.get("secrets"), p.get("secret") or p.get("name"))
    return _bindings(sec, p) if sec else _err("Secret not found")


def secret_version(state, p):
    sec = m2.by_name(state.get("secrets"), p.get("secret") or p.get("name"))
    if not sec:
        return _err("Secret not found")
    v = next((x for x in sec["versions"] if x["version"] == str(p.get("version"))), None)
    if not v:
        return _err("Version not found")
    op = p.get("op")
    if v["state"] == "DESTROYED":
        return _err("A destroyed version cannot be changed")
    if op == "enable":
        v["state"] = "ENABLED"
    elif op == "disable":
        v["state"] = "DISABLED"
    elif op == "destroy":
        v["state"] = "DESTROYED"
    else:
        return _err("op must be enable, disable or destroy")
    return _ok(f"Version {v['version']} of {sec['name']} is now {v['state']}")


def secret_access(state, p):
    member = _member(state, p)
    ok, why, ver = m2.secret_access(state, p.get("secret") or p.get("name") or "", member, str(p.get("version") or "latest"))
    gm.evidence(state, "secret_access", secret=p.get("secret") or p.get("name"), requested=str(p.get("version") or "latest"),
                version=ver, member=member, ok=ok, why=why)
    return _ok(("OK version " + ver) if ok else "ERROR: " + why, granted=ok, why=why, version=ver)


# ── Cloud Run ───────────────────────────────────────────────────────────────────────────────────────────────────
def _svc(state: dict, p: dict) -> dict | None:
    return m2.by_name(state.get("cloud_run_services"), p.get("name") or p.get("service"))


def _env(raw) -> dict:
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items()}
    out = {}
    for part in re.split(r"[,\n]", raw or ""):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def run_update(state, p):
    svc = _svc(state, p)
    if not svc:
        return _err("Cloud Run service not found")
    try:
        port, mem = _int(p, "container_port"), _int(p, "memory_mb")
    except ValueError as exc:
        return _err(str(exc))
    if port is not None and not 1 <= port <= 65535:
        return _err("Container port must be between 1 and 65535")
    if mem is not None and not 128 <= mem <= 32768:
        return _err("Memory must be between 128 MiB and 32 GiB")
    if p.get("ingress") and p["ingress"] not in ("all", "internal", "internal-and-cloud-load-balancing"):
        return _err("ingress must be all, internal or internal-and-cloud-load-balancing")
    prev = svc["revisions"][-1] if svc["revisions"] else {}
    rev = {"name": f"{svc['name']}-{len(svc['revisions']) + 1:05d}-{gm.tick(state):03x}", "traffic_pct": 0, "active": True,
           "image": p.get("image") or prev.get("image") or svc.get("image"),
           "container_port": port if port is not None else prev.get("container_port", svc["container_port"]),
           "memory_mb": mem if mem is not None else prev.get("memory_mb", svc["memory_mb"])}
    svc["container_port"], svc["memory_mb"], svc["image"] = rev["container_port"], rev["memory_mb"], rev["image"]
    if p.get("ingress"):
        svc["ingress"] = p["ingress"]
    if p.get("env"):
        svc["env"] = {**svc.get("env", {}), **_env(p["env"])}
    svc["revisions"].append(rev)
    _refresh_pct(svc)
    return _ok(f"Deployed revision {rev['name']} of {svc['name']}", revision=rev)


def _refresh_pct(svc: dict) -> None:
    for r in svc["revisions"]:
        r["traffic_pct"] = 0
    for t in svc["traffic"]:
        rev = svc["revisions"][-1] if t.get("latest") else m2.by_name(svc["revisions"], t.get("revision"))
        if rev:
            rev["traffic_pct"] += int(t["percent"])


def run_set_traffic(state, p):
    svc = _svc(state, p)
    if not svc:
        return _err("Cloud Run service not found")
    spec = p.get("traffic")
    if isinstance(spec, str):
        spec = [{"revision": a.split("=")[0].strip(), "percent": a.split("=")[1].strip()} for a in spec.split(",") if "=" in a]
    traffic = []
    for t in spec or []:
        name, pct = t.get("revision") or ("LATEST" if t.get("latest") else ""), int(t.get("percent") or 0)
        if name in ("LATEST", "latest"):
            traffic.append({"latest": True, "percent": pct})
        elif m2.by_name(svc["revisions"], name):
            traffic.append({"revision": name, "percent": pct})
        else:
            return _err(f"Revision {name} not found")
    if sum(t["percent"] for t in traffic) != 100:
        return _err("Traffic percentages must add up to 100")
    svc["traffic"] = [t for t in traffic if t["percent"] > 0]
    _refresh_pct(svc)
    return _ok(f"Traffic of {svc['name']}: " + ", ".join(f"{t.get('revision', 'LATEST')}={t['percent']}%" for t in svc["traffic"]))


def run_iam(state, p):
    svc = _svc(state, p)
    return _bindings(svc, p) if svc else _err("Cloud Run service not found")


def run_probe(state, p):
    member = (p.get("as_member") or "anonymous")
    res = m2.run_request(state, p.get("name") or p.get("service") or "", member)
    gm.evidence(state, "run_request", service=p.get("name") or p.get("service"), caller=member, status=res["status"], why=res["why"],
                failing_pct=res.get("failing_pct", 0))
    return _ok(f"HTTP {res['status']}: {res['why']}", status=res["status"], why=res["why"])


# ── Cloud Functions ─────────────────────────────────────────────────────────────────────────────────────────────
def _fn(state: dict, p: dict) -> dict | None:
    return m2.by_name(state.get("cloud_functions"), p.get("name") or p.get("function"))


def function_update(state, p):
    fn = _fn(state, p)
    if not fn:
        return _err("Function not found")
    try:
        mem, to = _int(p, "memory_mb"), _int(p, "timeout_s")
    except ValueError as exc:
        return _err(str(exc))
    if mem is not None and mem not in (128, 256, 512, 1024, 2048, 4096, 8192):
        return _err("Memory must be one of 128, 256, 512, 1024, 2048, 4096, 8192 MiB")
    if to is not None and not 1 <= to <= 540:
        return _err("Timeout must be between 1 and 540 seconds for an HTTP function")
    if p.get("vpc_connector") not in (None, ""):
        if not m2.by_name(state.get("vpc_connectors"), p["vpc_connector"]):
            return _err(f"Serverless VPC Access connector {p['vpc_connector']} not found: create it in the function's region first")
        fn["vpc_connector"] = p["vpc_connector"]
    if p.get("clear_vpc_connector"):
        fn["vpc_connector"] = ""
    if mem is not None:
        fn["memory_mb"] = mem
    if to is not None:
        fn["timeout_s"] = to
    if p.get("env"):
        fn["env"] = {**fn.get("env", {}), **_env(p["env"])}
    for k in p.get("remove_env") or []:
        fn["env"].pop(k, None)
    if p.get("runtime"):
        fn["runtime"] = p["runtime"]
    return _ok(f"Deployed a new version of function {fn['name']}")


def function_iam(state, p):
    fn = _fn(state, p)
    return _bindings(fn, p) if fn else _err("Function not found")


def function_probe(state, p):
    member = p.get("as_member") or _member(state, p)
    res = m2.function_invoke(state, p.get("name") or p.get("function") or "", member)
    gm.evidence(state, "function_invoke", function=p.get("name") or p.get("function"), caller=member, status=res["status"], why=res["why"])
    return _ok(f"HTTP {res['status']}: {res['why']}", status=res["status"], why=res["why"])


def create_vpc_connector(state, p):
    name = (p.get("name") or "").strip()
    net = p.get("network") or "vpc-prod"
    if not name or m2.by_name(state.setdefault("vpc_connectors", []), name):
        return _err("A new connector name is required")
    if not m2.by_name(state.get("networks"), net):
        return _err(f"VPC network {net} not found")
    rng = (p.get("ip_range") or "10.8.0.0/28").strip()
    if not m2.valid_cidr(rng) or not rng.endswith("/28"):
        return _err("A Serverless VPC Access connector needs an unused /28 range, e.g. 10.8.0.0/28")
    state["vpc_connectors"].append({"name": name, "region": p.get("region") or "us-central1", "network": net, "ip_range": rng, "state": "READY"})
    return _ok(f"Created connector {name} on {net} ({rng})")


# ── Pub/Sub ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _sub(state: dict, p: dict) -> tuple[dict | None, dict | None]:
    topic = m2.by_name(state.get("pubsub_topics"), p.get("topic"))
    sub = m2.by_name((topic or {}).get("subscriptions"), p.get("subscription") or p.get("sub"))
    return topic, sub


def pubsub_update_sub(state, p):
    topic, sub = _sub(state, p)
    if not sub:
        return _err("Subscription not found")
    try:
        ack, att = _int(p, "ack_deadline_s"), _int(p, "max_attempts")
    except ValueError as exc:
        return _err(str(exc))
    if ack is not None:
        if not 10 <= ack <= 600:
            return _err("Ack deadline must be between 10 and 600 seconds")
        sub["ack_deadline_s"] = ack
    if p.get("dead_letter_topic") is not None:
        dl = p["dead_letter_topic"]
        if dl and not m2.by_name(state.get("pubsub_topics"), dl):
            return _err(f"Dead-letter topic {dl} not found")
        if dl == topic["name"]:
            return _err("The dead-letter topic cannot be the subscription's own topic")
        sub["dead_letter"] = {"topic": dl, "max_attempts": att or sub["dead_letter"].get("max_attempts", 5)}
    if att is not None:
        if not 5 <= att <= 100:
            return _err("Maximum delivery attempts must be between 5 and 100")
        sub["dead_letter"]["max_attempts"] = att
    return _ok(f"Updated subscription {sub['name']}")


def pubsub_iam(state, p):
    topic, sub = _sub(state, p)
    target = sub if (p.get("scope") == "subscription" and sub) else topic
    if not target:
        return _err("Topic or subscription not found")
    return _bindings(target, p)


def pubsub_probe(state, p):
    topic, sub = _sub(state, p)
    if not sub:
        return _err("Subscription not found")
    h = m2.pubsub_health(state, topic, sub)
    gm.evidence(state, "pubsub_probe", topic=topic["name"], subscription=sub["name"], healthy=h["healthy"], issues=h["issues"])
    return _ok("Healthy: messages are acknowledged once and poison messages are routed away" if h["healthy"] else "Problems: " + " | ".join(h["issues"]),
               healthy=h["healthy"], issues=h["issues"])


# ── GKE ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _cluster(state: dict, p: dict) -> dict | None:
    return m2.by_name(state.get("gke_clusters"), p.get("cluster") or p.get("name"))


def gke_update_pool(state, p):
    c = _cluster(state, p)
    if not c:
        return _err("Cluster not found")
    if c.get("mode") == "Autopilot":
        return _err("Autopilot clusters manage their node pools: they cannot be resized, upgraded or autoscaled by hand")
    pool = m2.by_name(c["node_pools"], p.get("pool") or "default-pool")
    if not pool:
        return _err("Node pool not found")
    try:
        n, mn, mx = _int(p, "node_count"), _int(p, "min"), _int(p, "max")
    except ValueError as exc:
        return _err(str(exc))
    if p.get("machine_type"):
        from .gcp_engine import MACHINE_TYPES
        if p["machine_type"] not in MACHINE_TYPES:
            return _err(f"Unknown machine type {p['machine_type']}")
        pool["machine_type"] = p["machine_type"]
    if "autoscale" in p:
        pool["autoscaling"]["enabled"] = bool(p["autoscale"])
    if mn is not None:
        pool["autoscaling"]["min"] = mn
    if mx is not None:
        pool["autoscaling"]["max"] = mx
    if pool["autoscaling"]["min"] > pool["autoscaling"]["max"]:
        return _err("Minimum nodes cannot exceed maximum nodes")
    if n is not None:
        if not 0 <= n <= 50:
            return _err("Node count must be between 0 and 50")
        pool["node_count"] = n
    if p.get("version"):
        cur = tuple(int(x) for x in re.findall(r"\d+", pool["version"])[:2])
        new = tuple(int(x) for x in re.findall(r"\d+", p["version"])[:2])
        ctl = tuple(int(x) for x in re.findall(r"\d+", c["version"])[:2])
        if new < cur:
            return _err("Node pools cannot be downgraded")
        if new > ctl:
            return _err(f"Node version {p['version']} cannot be newer than the control plane ({c['version']})")
        pool["version"] = p["version"]
    return _ok(f"Updated node pool {pool['name']} of {c['name']}")


def gke_master_networks(state, p):
    c = _cluster(state, p)
    if not c:
        return _err("Cluster not found")
    cidrs = _list(p.get("cidrs"))
    for x in cidrs:
        if not m2.valid_cidr(x):
            return _err(f"'{x}' is not a valid CIDR range")
    enabled = bool(p.get("enabled", True))
    if enabled and not cidrs:
        return _err("Enabling master authorized networks with an empty list would lock everyone out: add at least one CIDR")
    c["master_authorized_networks"] = {"enabled": enabled, "cidrs": cidrs}
    return _ok(f"Master authorized networks of {c['name']}: {'disabled' if not enabled else ', '.join(cidrs)}")


def gke_kubectl(state, p):
    c = _cluster(state, p)
    if not c:
        return _err("Cluster not found")
    src = (p.get("source_ip") or state.get("client_ip") or gm.CORP_CLIENT_IP).strip()
    ok, why = m2.gke_reach(c, src)
    cmd = " ".join((p.get("command") or "cluster-info").split())
    out = why
    if ok and cmd.startswith("get pods"):
        s = m2.gke_schedule(c)
        rows = ["NAME                   STATUS"]
        left = s["running"]
        for w in c["workloads"]:
            for i in range(w["replicas"]):
                rows.append(f"{w['name']}-{i:<14}" + (" Running" if left > 0 else " Pending"))
                left -= 1
        out = "\n".join(rows) + f"\n({s['pending']} Pending: Insufficient cpu)" if s["pending"] else "\n".join(rows)
    elif ok and cmd.startswith("get nodes"):
        sched = m2.gke_schedule(c)
        out = "NAME                         STATUS   VERSION\n" + "\n".join(
            f"gke-{c['name']}-{pl['name']}-{i:04x}   Ready    v{pl['version']}" for pl in c["node_pools"] for i in range(sched["node_counts"][pl["name"]]))
    gm.evidence(state, "kubectl", cluster=c["name"], source=src, command=cmd, ok=ok, output=out,
                pending=m2.gke_schedule(c)["pending"] if ok else None)
    return _ok(out, connected=ok) if ok else {"ok": False, "error": out}


# ── Cloud Armor ─────────────────────────────────────────────────────────────────────────────────────────────────
def _armor(state: dict, p: dict) -> dict | None:
    return m2.by_name(state.get("armor_policies"), p.get("policy") or p.get("name"))


def armor_add_rule(state, p):
    pol = _armor(state, p)
    if not pol:
        return _err("Armor policy not found")
    try:
        pr = _int(p, "priority")
    except ValueError as exc:
        return _err(str(exc))
    if pr is None or not 0 <= pr <= 2147483646:
        return _err("Priority must be between 0 and 2147483646")
    if any(r["priority"] == pr for r in pol["rules"]):
        return _err(f"A rule with priority {pr} already exists in {pol['name']}")
    action = p.get("action") or "deny(403)"
    if not re.fullmatch(r"allow|deny\((403|404|502)\)|throttle", action):
        return _err("action must be allow, deny(403), deny(404), deny(502) or throttle")
    ranges = _list(p.get("src_ranges"))
    if not ranges or not all(m2.valid_cidr(x) or x == "*" for x in ranges):
        return _err("Provide valid source IP ranges")
    pol["rules"].append({"priority": pr, "action": action, "match": "srcIpRanges=" + ",".join(ranges), "description": p.get("description") or ""})
    pol["rules"].sort(key=lambda r: r["priority"])
    return _ok(f"Added rule {pr} ({action}) to {pol['name']}")


def armor_update_rule(state, p):
    pol = _armor(state, p)
    if not pol:
        return _err("Armor policy not found")
    rule = next((r for r in pol["rules"] if r["priority"] == _int(p, "priority")), None)
    if not rule:
        return _err("Rule not found")
    if rule["priority"] == 2147483647:
        return _err("The default rule cannot be changed except for its action")
    try:
        new = _int(p, "new_priority")
    except ValueError as exc:
        return _err(str(exc))
    if new is not None and new != rule["priority"]:
        if any(r["priority"] == new for r in pol["rules"]):
            return _err(f"A rule with priority {new} already exists")
        rule["priority"] = new
    if p.get("action"):
        if not re.fullmatch(r"allow|deny\((403|404|502)\)|throttle", p["action"]):
            return _err("action must be allow, deny(403), deny(404), deny(502) or throttle")
        rule["action"] = p["action"]
    if p.get("src_ranges"):
        ranges = _list(p["src_ranges"])
        if not all(m2.valid_cidr(x) or x == "*" for x in ranges):
            return _err("Provide valid source IP ranges")
        rule["match"] = "srcIpRanges=" + ",".join(ranges)
    pol["rules"].sort(key=lambda r: r["priority"])
    return _ok(f"Updated rule in {pol['name']}")


def armor_delete_rule(state, p):
    pol = _armor(state, p)
    if not pol:
        return _err("Armor policy not found")
    pr = _int(p, "priority")
    if pr == 2147483647:
        return _err("The default rule cannot be deleted")
    n = len(pol["rules"])
    pol["rules"] = [r for r in pol["rules"] if r["priority"] != pr]
    return _ok(f"Deleted rule {pr} from {pol['name']}") if len(pol["rules"]) != n else _err("Rule not found")


def armor_attach(state, p):
    pol = _armor(state, p)
    lb = m2.by_name(state.get("http_load_balancers"), p.get("lb"))
    if not pol or not lb:
        return _err("Policy or load balancer not found")
    if p.get("detach"):
        pol["attached_to"] = [x for x in pol["attached_to"] if x != lb["name"]]
    elif lb["name"] not in pol["attached_to"]:
        pol["attached_to"].append(lb["name"])
    return _ok(f"{pol['name']} {'detached from' if p.get('detach') else 'attached to'} {lb['name']}")


def armor_probe(state, p):
    pol = _armor(state, p)
    if not pol:
        return _err("Armor policy not found")
    ip = (p.get("ip") or state.get("client_ip") or gm.CORP_CLIENT_IP).strip()
    allowed, rule = m2.armor_decide(pol, ip, bool(p.get("attack")))
    gm.evidence(state, "armor_probe", policy=pol["name"], ip=ip, attack=bool(p.get("attack")), allowed=allowed, rule=rule["priority"], action=rule["action"])
    return _ok(f"{'200 OK' if allowed else '403 Forbidden'}: request from {ip} matched rule {rule['priority']} ({rule['action']})", allowed=allowed)


# ── Cloud Logging ───────────────────────────────────────────────────────────────────────────────────────────────
def log_sink_update(state, p):
    name = (p.get("name") or "").strip()
    sink = m2.by_name(state.get("log_sinks"), name)
    if p.get("create"):
        if sink or not name:
            return _err("A new sink name is required")
        dest = (p.get("destination") or "").strip()
        if not dest.startswith(("storage.googleapis.com/", "pubsub.googleapis.com/", "bigquery.googleapis.com/")):
            return _err("destination must start with storage.googleapis.com/, pubsub.googleapis.com/ or bigquery.googleapis.com/")
        sink = {"name": name, "destination": dest, "filter": p.get("filter") or "", "disabled": False,
                "writer_identity": f"serviceAccount:o2471903-{len(state['log_sinks']) + 1:04d}@gcp-sa-logging.iam.gserviceaccount.com"}
        state["log_sinks"].append(sink)
        return _ok(f"Created sink {name}; writer identity {sink['writer_identity'].split(':', 1)[1]}", sink=sink)
    if not sink:
        return _err("Sink not found")
    if p.get("filter") is not None:
        if not m2.valid_filter(p["filter"]):
            return _err("Invalid filter: use severity>=ERROR style expressions")
        sink["filter"] = p["filter"]
    if "disabled" in p:
        sink["disabled"] = bool(p["disabled"])
    return _ok(f"Updated sink {name}")


def log_exclusion_update(state, p):
    name = (p.get("name") or "").strip()
    ex = m2.by_name(state.get("log_exclusions"), name)
    if p.get("delete"):
        if not ex:
            return _err("Exclusion not found")
        state["log_exclusions"] = [e for e in state["log_exclusions"] if e["name"] != name]
        return _ok(f"Deleted exclusion {name}")
    if not ex:
        if not name:
            return _err("An exclusion name is required")
        ex = {"name": name, "filter": "", "disabled": False}
        state["log_exclusions"].append(ex)
    if p.get("filter") is not None:
        if not m2.valid_filter(p["filter"]) or not p["filter"].strip():
            return _err("Invalid filter: use severity>=ERROR style expressions")
        ex["filter"] = p["filter"]
    if "disabled" in p:
        ex["disabled"] = bool(p["disabled"])
    return _ok(f"Saved exclusion {name}")


def log_write_test(state, p):
    sev = (p.get("severity") or "ERROR").upper()
    if sev not in m2.SEVERITIES:
        return _err("Unknown severity")
    kept, why = m2.default_sink_keeps(state, sev)
    sinks = []
    for s in state.get("log_sinks") or []:
        ok, w = m2.sink_delivery(state, s, sev)
        sinks.append({"sink": s["name"], "ok": ok, "why": w})
    seq = gm.tick(state)
    if kept:
        state.setdefault("log_entries", []).insert(0, {"seq": seq, "instance": p.get("source") or "console-test", "log": "test", "severity": sev,
                                                      "message": p.get("message") or f"test {sev} entry"})
        del state["log_entries"][100:]
    gm.evidence(state, "log_write", severity=sev, stored=kept, stored_why=why, sinks=sinks)
    lines = [f"_Default: {'stored' if kept else 'DROPPED'} ({why})"] + [f"{x['sink']}: {'delivered' if x['ok'] else 'NOT delivered'} ({x['why']})" for x in sinks]
    return _ok("\n".join(lines), stored=kept, sinks=sinks)


# ── VPC: peering, subnets, disks ───────────────────────────────────────────────────────────────────────────────
def create_peering(state, p):
    a, b = p.get("network"), p.get("peer")
    na, nb = m2.by_name(state.get("networks"), a), m2.by_name(state.get("networks"), b)
    if not na or not nb:
        return _err("Both VPC networks must exist")
    if a == b:
        return _err("A network cannot be peered with itself")
    if any(x.get("peer") == b for x in na["peerings"]):
        return _err(f"A peering from {a} to {b} already exists")
    for ra in m2.subnet_ranges(state, a):
        for rb in m2.subnet_ranges(state, b):
            import ipaddress
            if ipaddress.ip_network(ra).overlaps(ipaddress.ip_network(rb)):
                return _err(f"Subnet ranges overlap ({ra} and {rb}): peered VPCs must not use overlapping IP ranges")
    na["peerings"].append({"name": p.get("name") or f"peer-{a}-to-{b}", "peer": b})
    state_txt = "ACTIVE" if m2.peering_active(state, a, b) else "INACTIVE (waiting for the other side)"
    return _ok(f"Created peering {a} -> {b}: {state_txt}")


def delete_peering(state, p):
    na = m2.by_name(state.get("networks"), p.get("network"))
    if not na:
        return _err("Network not found")
    n = len(na["peerings"])
    na["peerings"] = [x for x in na["peerings"] if x["name"] != p.get("name")]
    return _ok(f"Deleted peering {p.get('name')}") if len(na["peerings"]) != n else _err("Peering not found")


def update_subnet(state, p):
    net = m2.by_name(state.get("networks"), p.get("network"))
    sn = m2.by_name((net or {}).get("subnets"), p.get("subnet") or p.get("name"))
    if not sn:
        return _err("Subnet not found")
    if "private_google_access" in p:
        sn["private_google_access"] = bool(p["private_google_access"])
    return _ok(f"Updated subnet {sn['name']}: Private Google Access {'on' if sn['private_google_access'] else 'off'}")


def create_disk_from_snapshot(state, p):
    snap = m2.by_name(state.get("snapshots"), p.get("snapshot"))
    if not snap:
        return _err("Snapshot not found")
    name = (p.get("name") or "").strip()
    if not name or m2.by_name(state.get("disks"), name):
        return _err("A new disk name is required")
    size = _int(p, "size_gb") or snap.get("size_gb") or 10
    if size < (snap.get("size_gb") or 0):
        return _err(f"A disk restored from this snapshot must be at least {snap['size_gb']} GB")
    src = m2.by_name(state.get("disks"), snap.get("source_disk"))
    disk = {"id": f"disk-{gm.tick(state):06x}", "name": name, "zone": p.get("zone") or (src or {}).get("zone") or "us-central1-a", "size_gb": size,
            "type": p.get("type") or (src or {}).get("type") or "pd-balanced", "state": "READY", "attached_to": None, "boot": False,
            "mode": "rw", "device_name": name, "restored_from": snap["name"], "content": dict(snap.get("content") or {})}
    state["disks"].append(disk)
    return _ok(f"Created disk {name} from snapshot {snap['name']}", disk=disk)


HANDLERS = {
    "sql_set_networks": sql_set_networks, "sql_update": sql_update, "sql_backup": sql_backup, "sql_probe": sql_probe,
    "secret_iam": secret_iam, "secret_version": secret_version, "secret_access": secret_access,
    "run_update": run_update, "run_set_traffic": run_set_traffic, "run_iam": run_iam, "run_probe": run_probe,
    "function_update": function_update, "function_iam": function_iam, "function_probe": function_probe,
    "create_vpc_connector": create_vpc_connector,
    "pubsub_update_sub": pubsub_update_sub, "pubsub_iam": pubsub_iam, "pubsub_probe": pubsub_probe,
    "gke_update_pool": gke_update_pool, "gke_master_networks": gke_master_networks, "gke_kubectl": gke_kubectl,
    "armor_add_rule": armor_add_rule, "armor_update_rule": armor_update_rule, "armor_delete_rule": armor_delete_rule,
    "armor_attach": armor_attach, "armor_probe": armor_probe,
    "log_sink_update": log_sink_update, "log_exclusion_update": log_exclusion_update, "log_write_test": log_write_test,
    "create_peering": create_peering, "delete_peering": delete_peering, "update_subnet": update_subnet,
    "create_disk_from_snapshot": create_disk_from_snapshot,
}

PROBES = {"sql_probe", "secret_access", "run_probe", "function_probe", "pubsub_probe", "gke_kubectl", "armor_probe", "log_write_test"}
