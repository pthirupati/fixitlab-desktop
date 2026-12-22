"""World-model helpers for the second wave of GCP labs: Cloud SQL, Secret Manager, Cloud Run, Cloud Functions, Pub/Sub,
GKE, Cloud Armor, Cloud Logging, VPC peering and guest access to Cloud Storage.

Same contract as `gcp_model`: pure functions over the engine state that answer the way the platform would, from the
configuration, so labs are graded on behaviour rather than on a marker flag. Everything here is a training model of the
documented behaviour (cloud.google.com/docs); it is NOT the real service: no quotas, billing, regional behaviour or
propagation delay, and the "application" behind each resource is a tiny hidden profile (`app`) that says what the workload
needs (listening port, memory, env vars, processing time) so that a wrong setting has a visible consequence.
"""

from __future__ import annotations

import ipaddress
import math
import re

from . import gcp_model as gm

COMPUTE_SA = gm.COMPUTE_SA

# Extra roles (curated subset of real roles and real permission names).
gm.ROLE_PERMISSIONS.update({
    "roles/storage.objectCreator": ["storage.objects.create"],
    "roles/secretmanager.secretAccessor": ["secretmanager.versions.access"],
    "roles/secretmanager.admin": ["secretmanager.*"],
    "roles/run.invoker": ["run.routes.invoke"],
    "roles/run.admin": ["run.*"],
    "roles/cloudfunctions.invoker": ["cloudfunctions.functions.invoke"],
    "roles/pubsub.publisher": ["pubsub.topics.publish"],
    "roles/pubsub.subscriber": ["pubsub.subscriptions.consume"],
    "roles/logging.configWriter": ["logging.sinks.*", "logging.exclusions.*"],
    "roles/container.viewer": ["container.*.get", "container.*.list"],
    "roles/container.developer": ["container.pods.*", "container.deployments.*", "container.clusters.get"],
    "roles/cloudsql.admin": ["cloudsql.*"],
})

PUBSUB_AGENT = "serviceAccount:service-2471903@gcp-sa-pubsub.iam.gserviceaccount.com"
SEVERITIES = ["DEFAULT", "DEBUG", "INFO", "NOTICE", "WARNING", "ERROR", "CRITICAL", "ALERT", "EMERGENCY"]
GOOGLE_API_IP = "142.250.80.10"   # storage.googleapis.com, an arbitrary Google front end for the model


def by_name(items: list | None, name: str | None, key: str = "name") -> dict | None:
    return next((x for x in items or [] if x.get(key) == name), None)


def has_perm(state: dict, member: str, permission: str, resource_bindings: list | None = None) -> bool:
    if gm.member_can(state, member, permission):
        return True
    return any(b.get("member") == member and gm.role_grants(b.get("role", ""), permission) for b in resource_bindings or [])


def _cidr_has(ip: str, cidrs: list[str]) -> bool:
    return any(gm._in_range(ip, c) for c in cidrs)


# ── backfill of the fields the labs read, for sessions that predate them ─────────────────────────────────────────
def backfill(state: dict) -> None:
    for s in state.get("cloud_sql_instances") or []:
        s.setdefault("authorized_networks", [])
        s.setdefault("public_ip_enabled", True)
        s.setdefault("private_network", "vpc-prod" if s.get("private_ip") else "")
        s.setdefault("backups", {"enabled": True, "start": "03:00", "pitr": False, "retained": 7})
        s.setdefault("backup_runs", [])
        s.setdefault("storage_gb", 100)
        s.setdefault("storage_used_gb", 38)
        s.setdefault("auto_resize", True)
        s.setdefault("availability", "ZONAL")
    for s in state.get("secrets") or []:
        s.setdefault("iam", [])
    for s in state.get("cloud_run_services") or []:
        s.setdefault("container_port", 8080)
        s.setdefault("memory_mb", 512)
        s.setdefault("env", {})
        s.setdefault("ingress", "all")
        s.setdefault("service_account", COMPUTE_SA)
        s.setdefault("iam", [])
        s.setdefault("app", {"listens": 8080, "needs_mb": 200, "bad_images": []})
        for r in s.get("revisions") or []:
            r.setdefault("image", s.get("image"))
            r.setdefault("container_port", s["container_port"])
            r.setdefault("memory_mb", s["memory_mb"])
        s.setdefault("traffic", [{"latest": True, "percent": 100}])
    for f in state.get("cloud_functions") or []:
        f.setdefault("env", {})
        f.setdefault("memory_mb", 256)
        f.setdefault("timeout_s", 60)
        f.setdefault("vpc_connector", "")
        f.setdefault("ingress", "ALLOW_ALL")
        f.setdefault("iam", [])
        f.setdefault("app", {"needs_env": [], "needs_mb": 128, "runs_s": 5, "reaches_private": ""})
    for t in state.get("pubsub_topics") or []:
        t.setdefault("iam", [])
        for sub in t.get("subscriptions") or []:
            sub.setdefault("dead_letter", {"topic": "", "max_attempts": 5})
            sub.setdefault("app", {"processing_s": 5, "poison": False})
    for c in state.get("gke_clusters") or []:
        c.setdefault("master_authorized_networks", {"enabled": False, "cidrs": []})
        c.setdefault("workloads", [])
        for p in c.get("node_pools") or []:
            p.setdefault("version", c.get("version", ""))
            p.setdefault("autoscaling", {"enabled": False, "min": 1, "max": 3})
            p["autoscaling"].setdefault("enabled", True)
    for p in state.get("armor_policies") or []:
        p.setdefault("attached_to", [])
    state.setdefault("log_sinks", [])
    state.setdefault("log_exclusions", [])
    for net in state.get("networks") or []:
        net.setdefault("peerings", [])
        for sn in net.get("subnets") or []:
            sn.setdefault("private_google_access", False)


# ── Cloud SQL ────────────────────────────────────────────────────────────────────────────────────────────────────
def sql_connect(state: dict, name: str, *, source_ip: str = "", source_vm: str = "") -> tuple[bool, str]:
    db = by_name(state.get("cloud_sql_instances"), name)
    if not db:
        return False, f"Cloud SQL instance {name} not found"
    if db.get("state") != "RUNNABLE":
        return False, f"instance is {db.get('state')}"
    if source_vm:
        vm = by_name(state.get("instances"), source_vm)
        if not vm:
            return False, f"VM {source_vm} not found"
        if db.get("private_network") and db.get("private_network") == vm.get("network"):
            return True, f"connected over private IP {db.get('private_ip')} (same VPC {vm['network']})"
        source_ip = vm.get("external_ip") or ""
        if not source_ip:
            return False, f"{source_vm} has no external IP and the instance has no private IP in its VPC: no path to the database"
    if not db.get("public_ip_enabled"):
        return False, "the instance has no public IP; connect over its private IP"
    if _cidr_has(source_ip, [a.get("value", "") for a in db.get("authorized_networks") or []]):
        return True, f"connected over public IP {db.get('ip')} (source {source_ip} is an authorized network)"
    return False, f"connection from {source_ip} refused: not in the instance's authorized networks"


def sql_storage_state(db: dict) -> str:
    used, size = db.get("storage_used_gb", 0), db.get("storage_gb", 1)
    if used >= size:
        return "STORAGE FULL: writes fail"
    return "ok" if used < size * 0.95 else "near full"


# ── Secret Manager ───────────────────────────────────────────────────────────────────────────────────────────────
def secret_access(state: dict, name: str, member: str, version: str = "latest") -> tuple[bool, str, str]:
    """(ok, why, payload_version). Mirrors `gcloud secrets versions access`."""
    sec = by_name(state.get("secrets"), name)
    if not sec:
        return False, f"NOT_FOUND: secret {name}", ""
    vers = [v for v in sec.get("versions") or [] if v.get("state") != "DESTROYED"]
    if version == "latest":
        if not vers:
            return False, "FAILED_PRECONDITION: no usable version", ""
        v = max(vers, key=lambda x: int(x["version"]))
    else:
        v = next((x for x in vers if x["version"] == str(version)), None)
        if not v:
            return False, f"NOT_FOUND: version {version} of {name}", ""
    if not has_perm(state, member, "secretmanager.versions.access", sec.get("iam")):
        return False, f"PERMISSION_DENIED: {member} lacks secretmanager.versions.access on {name}", ""
    if v.get("state") != "ENABLED":
        return False, f"FAILED_PRECONDITION: version {v['version']} of {name} is {v.get('state')}", ""
    return True, "payload returned", v["version"]


# ── Cloud Run ────────────────────────────────────────────────────────────────────────────────────────────────────
def revision_health(svc: dict, rev: dict) -> tuple[bool, str]:
    app = svc.get("app") or {}
    if rev.get("image") in (app.get("bad_images") or []):
        return False, f"container {rev['image']} crashes on startup (HTTP 500 on every request: NullPointerException in handler)"
    if rev.get("container_port") != app.get("listens"):
        return False, (f"the container failed to start and listen on the port defined by PORT={rev.get('container_port')}: "
                       f"the application listens on {app.get('listens')}")
    if rev.get("memory_mb", 0) < app.get("needs_mb", 0):
        return False, f"container instance exceeded its {rev.get('memory_mb')} MiB memory limit (needs about {app['needs_mb']} MiB) and was killed"
    return True, "revision serving"


def run_split(svc: dict) -> list[tuple[dict, int]]:
    revs = svc.get("revisions") or []
    out: list[tuple[dict, int]] = []
    for t in svc.get("traffic") or []:
        rev = revs[-1] if t.get("latest") else by_name(revs, t.get("revision"))
        if rev and t.get("percent"):
            out.append((rev, int(t["percent"])))
    return out


def run_request(state: dict, name: str, caller: str = "anonymous") -> dict:
    svc = by_name(state.get("cloud_run_services"), name)
    if not svc:
        return {"status": 404, "why": f"service {name} not found"}
    if caller == "anonymous" and svc.get("ingress") == "internal":
        return {"status": 404, "why": "ingress is internal: requests from the internet are not routed to the service"}
    allowed = False
    if caller == "anonymous":
        allowed = any(b.get("member") in gm.PUBLIC_MEMBERS and b.get("role") == "roles/run.invoker" for b in svc.get("iam") or [])
    else:
        allowed = has_perm(state, caller, "run.routes.invoke", svc.get("iam")) or any(
            b.get("member") in gm.PUBLIC_MEMBERS and b.get("role") == "roles/run.invoker" for b in svc.get("iam") or [])
    if not allowed:
        return {"status": 403, "why": "Forbidden: the caller does not have roles/run.invoker on this service"}
    bad = [(r, p, revision_health(svc, r)[1]) for r, p in run_split(svc) if not revision_health(svc, r)[0]]
    if bad:
        pct = sum(p for _, p, _ in bad)
        r, _, why = bad[0]
        return {"status": 503 if "listen" in why else 500, "why": f"{pct}% of traffic goes to revision {r['name']}: {why}", "failing_pct": pct}
    return {"status": 200, "why": "OK", "failing_pct": 0}


# ── Cloud Functions ──────────────────────────────────────────────────────────────────────────────────────────────
def function_invoke(state: dict, name: str, caller: str = "anonymous") -> dict:
    fn = by_name(state.get("cloud_functions"), name)
    if not fn:
        return {"status": 404, "why": f"function {name} not found"}
    anon = caller == "anonymous"
    public = any(b.get("member") in gm.PUBLIC_MEMBERS and b.get("role") in ("roles/cloudfunctions.invoker", "roles/run.invoker") for b in fn.get("iam") or [])
    if not public and (anon or not has_perm(state, caller, "cloudfunctions.functions.invoke", fn.get("iam"))):
        return {"status": 403, "why": "Forbidden: caller lacks roles/cloudfunctions.invoker"}
    app = fn.get("app") or {}
    missing = [k for k in app.get("needs_env") or [] if k not in (fn.get("env") or {})]
    if missing:
        return {"status": 500, "why": f"KeyError: '{missing[0]}': the function reads this environment variable and it is not set"}
    if fn.get("memory_mb", 0) < app.get("needs_mb", 0):
        return {"status": 500, "why": f"Memory limit of {fn['memory_mb']} MiB exceeded (the function needs about {app['needs_mb']} MiB)"}
    if fn.get("timeout_s", 0) < app.get("runs_s", 0):
        return {"status": 504, "why": f"Function execution took {app['runs_s']}s, longer than the {fn['timeout_s']}s timeout"}
    target = app.get("reaches_private")
    if target and not fn.get("vpc_connector"):
        return {"status": 500, "why": f"connection to {target} timed out: Cloud Functions have no route to private IPs without a Serverless VPC Access connector"}
    return {"status": 200, "why": "OK"}


# ── Pub/Sub ──────────────────────────────────────────────────────────────────────────────────────────────────────
def pubsub_health(state: dict, topic: dict, sub: dict) -> dict:
    app = sub.get("app") or {}
    redeliver = sub.get("ack_deadline_s", 10) < app.get("processing_s", 0)
    issues = []
    if redeliver:
        issues.append(f"the consumer needs about {app['processing_s']}s per message but the ack deadline is {sub['ack_deadline_s']}s: every message is delivered again before it is acknowledged (duplicates)")
    dl = sub.get("dead_letter") or {}
    if app.get("poison"):
        if not dl.get("topic"):
            issues.append("a poison message fails on every attempt and there is no dead-letter topic: it is redelivered forever and blocks the backlog")
        else:
            dtopic = by_name(state.get("pubsub_topics"), dl["topic"])
            if not dtopic:
                issues.append(f"dead-letter topic {dl['topic']} does not exist")
            elif not any(b.get("member") == PUBSUB_AGENT and b.get("role") == "roles/pubsub.publisher" for b in dtopic.get("iam") or []):
                issues.append(f"dead-lettering fails: the Pub/Sub service agent cannot publish to {dl['topic']} (needs roles/pubsub.publisher)")
            elif not any(b.get("member") == PUBSUB_AGENT and b.get("role") == "roles/pubsub.subscriber" for b in sub.get("iam") or []):
                issues.append(f"dead-lettering fails: the Pub/Sub service agent cannot acknowledge messages on {sub['name']} (needs roles/pubsub.subscriber)")
    return {"healthy": not issues, "issues": issues}


# ── GKE ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def pool_vcpus(pool: dict) -> int:
    from .gcp_engine import MACHINE_TYPES
    return int((MACHINE_TYPES.get(pool.get("machine_type", ""), {}) or {}).get("vcpus", 2))


def _fit(pods: list[int], node_caps: list[int]) -> int:
    """First-fit-decreasing of pod CPU requests (millicores) onto nodes; returns how many pods fit."""
    free = list(node_caps)
    placed = 0
    for cpu in sorted(pods, reverse=True):
        for i, f in enumerate(free):
            if f >= cpu:
                free[i] -= cpu
                placed += 1
                break
    return placed


def gke_schedule(cluster: dict) -> dict:
    """Pods are packed first-fit onto nodes (94% of vCPU allocatable). An autoscaling pool adds nodes, one at a time up to its
    max, while pods are Pending, like the cluster autoscaler does."""
    pods = [w.get("cpu_m", 0) for w in cluster.get("workloads") or [] for _ in range(w.get("replicas", 0))]
    pools = cluster.get("node_pools") or []
    counts = [int(p.get("node_count", 0)) for p in pools]
    caps = lambda: [pool_vcpus(p) * 940 for p, n in zip(pools, counts) for _ in range(n)]  # noqa: E731
    for i, p in enumerate(pools):
        a = p.get("autoscaling") or {}
        if a.get("enabled"):
            counts[i] = min(max(counts[i], a.get("min", 1)), a.get("max", counts[i]))
            while counts[i] < a.get("max", counts[i]) and _fit(pods, caps()) < len(pods):
                counts[i] += 1
    placed = _fit(pods, caps())
    return {"nodes": sum(counts), "node_counts": {p["name"]: n for p, n in zip(pools, counts)}, "alloc_m": sum(caps()), "demand_m": sum(pods),
            "pods": len(pods), "pending": len(pods) - placed, "running": placed}


def gke_reach(cluster: dict, source_ip: str) -> tuple[bool, str]:
    m = cluster.get("master_authorized_networks") or {}
    if m.get("enabled") and not _cidr_has(source_ip, m.get("cidrs") or []):
        return False, f"Unable to connect to the server: dial tcp {cluster.get('endpoint')}:443: i/o timeout ({source_ip} is not in the master authorized networks)"
    return True, f"Kubernetes control plane is running at https://{cluster.get('endpoint')}"


# ── Cloud Armor ──────────────────────────────────────────────────────────────────────────────────────────────────
def armor_rule_matches(rule: dict, ip: str, attack: bool = False) -> bool:
    m = rule.get("match", "")
    if m.startswith("expr:"):
        return attack and "sqli" in m
    if m.startswith("srcIpRanges="):
        ranges = [r for r in m.split("=", 1)[1].split(",") if r]
        return "*" in ranges or _cidr_has(ip, ranges)
    return False


def armor_decide(policy: dict, ip: str, attack: bool = False) -> tuple[bool, dict]:
    for rule in sorted(policy.get("rules") or [], key=lambda r: r.get("priority", 0)):
        if armor_rule_matches(rule, ip, attack):
            return rule.get("action", "allow").startswith("allow"), rule
    return True, {"priority": 2147483647, "action": "allow", "match": "default"}


# ── Cloud Logging ────────────────────────────────────────────────────────────────────────────────────────────────
_SEV = re.compile(r"severity\s*(>=|<=|>|<|=)\s*([A-Z]+)")


def filter_matches(flt: str, severity: str) -> bool:
    """Tiny filter grammar: `severity>=ERROR [AND severity<CRITICAL]`; an empty filter matches everything."""
    flt = (flt or "").strip()
    if not flt:
        return True
    idx = SEVERITIES.index(severity) if severity in SEVERITIES else 0
    found = False
    for op, name in _SEV.findall(flt):
        if name not in SEVERITIES:
            return False
        found = True
        n = SEVERITIES.index(name)
        ok = {">=": idx >= n, "<=": idx <= n, ">": idx > n, "<": idx < n, "=": idx == n}[op]
        if not ok:
            return False
    return found


def valid_filter(flt: str) -> bool:
    flt = (flt or "").strip()
    return not flt or bool(_SEV.search(flt))


def sink_delivery(state: dict, sink: dict, severity: str) -> tuple[bool, str]:
    if sink.get("disabled"):
        return False, "sink is disabled"
    if not filter_matches(sink.get("filter", ""), severity):
        return False, "the entry does not match the sink filter"
    dest = sink.get("destination", "")
    if dest.startswith("storage.googleapis.com/"):
        bucket = dest.split("/", 1)[1]
        b = by_name(state.get("buckets"), bucket)
        if not b:
            return False, f"destination bucket {bucket} does not exist"
        writer = sink.get("writer_identity", "")
        if not has_perm(state, writer, "storage.objects.create", b.get("iam")):
            return False, f"the sink's writer identity {writer.split(':', 1)[-1]} cannot create objects in gs://{bucket} (needs roles/storage.objectCreator)"
        return True, f"exported to gs://{bucket}"
    return True, f"exported to {dest}"


def default_sink_keeps(state: dict, severity: str) -> tuple[bool, str]:
    for ex in state.get("log_exclusions") or []:
        if not ex.get("disabled") and filter_matches(ex.get("filter", ""), severity):
            return False, f"dropped by exclusion filter {ex['name']} ({ex.get('filter')}) on the _Default sink"
    return True, "stored in _Default"


# ── VPC peering ──────────────────────────────────────────────────────────────────────────────────────────────────
def peering_active(state: dict, a: str, b: str) -> bool:
    na, nb = by_name(state.get("networks"), a), by_name(state.get("networks"), b)
    if not na or not nb:
        return False
    return (any(p.get("peer") == b for p in na.get("peerings") or [])
            and any(p.get("peer") == a for p in nb.get("peerings") or []))


def subnet_ranges(state: dict, net: str) -> list[str]:
    n = by_name(state.get("networks"), net)
    return [s["range"] for s in (n or {}).get("subnets") or []]


def peered_reach(state: dict, vm: dict, dest_ip: str) -> tuple[bool, str] | None:
    """Route a packet from `vm` to a private address in another VPC. None when dest is not in a peered/other VPC."""
    for net in state.get("networks") or []:
        if net["name"] == vm.get("network"):
            continue
        if _cidr_has(dest_ip, subnet_ranges(state, net["name"])):
            if not peering_active(state, vm["network"], net["name"]):
                have = by_name(state.get("networks"), vm["network"]) or {}
                half = any(p.get("peer") == net["name"] for p in have.get("peerings") or [])
                return False, (f"no route to {dest_ip}: peering {vm['network']} -> {net['name']} is INACTIVE (the other VPC has not created its side)"
                               if half else f"no route to {dest_ip} in {net['name']}: the VPCs are not peered")
            return True, f"route via VPC peering {vm['network']} <-> {net['name']}"
    return None


def valid_cidr(c: str) -> bool:
    try:
        ipaddress.ip_network(c, strict=False)
        return True
    except ValueError:
        return False


# ── guest access to Cloud Storage (what `gsutil ls gs://bucket` does from inside a VM) ─────────────────────────
def guest_gsutil_ls(state: dict, inst: dict, bucket_name: str) -> tuple[int, str]:
    b = by_name(state.get("buckets"), bucket_name)
    if not b:
        return 1, f"BucketNotFoundException: 404 gs://{bucket_name} bucket does not exist."
    ok, rule = gm.firewall_verdict(state, inst, direction="EGRESS", remote_ip=GOOGLE_API_IP, port=443)
    if not ok:
        return 1, f"ServiceException: connection to storage.googleapis.com:443 blocked by egress firewall rule {rule['name']}"
    route = gm.effective_route(state, inst, GOOGLE_API_IP)
    if not route or route.get("next_hop") != "default-internet-gateway":
        return 1, "ServiceException: no route to storage.googleapis.com"
    sn = next((s for n in state.get("networks") or [] if n["name"] == inst.get("network") for s in n.get("subnets") or []
               if s["name"] == inst.get("subnet")), {})
    if not (inst.get("external_ip") or gm.nat_for(state, inst) or sn.get("private_google_access")):
        return 1, ("ServiceException: timed out connecting to storage.googleapis.com: the VM has no external IP, no Cloud NAT and the subnet "
                   "does not have Private Google Access")
    sa = inst.get("service_account") or ""
    scopes = inst.get("scopes") or []
    if not any(s in scopes for s in ("devstorage.read_only", "devstorage.read_write", "devstorage.full_control", "cloud-platform")):
        return 1, "AccessDeniedException: 403 Request had insufficient authentication scopes."
    if not has_perm(state, f"serviceAccount:{sa}", "storage.objects.list", b.get("iam")):
        return 1, f"AccessDeniedException: 403 {sa} does not have storage.objects.list access to the Google Cloud Storage bucket."
    return 0, "\n".join(f"gs://{bucket_name}/{o['name']}" for o in b.get("objects") or []) or "(empty bucket)"
