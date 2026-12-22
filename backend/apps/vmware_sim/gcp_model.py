"""World-model helpers for the Google Cloud Console simulator (gcp_engine.py).

Pure functions over the engine's state dict. They compute answers the way the real platform does, from the
configuration, so a lab can be graded on what the cloud would actually do rather than on a marker flag:

- VPC firewall evaluation: priority order (lower number first), DENY beats ALLOW at equal priority, target tags,
  source/destination ranges, protocols and ports, disabled rules, implied rules (ingress deny, egress allow).
  Docs: cloud.google.com/firewall/docs/firewalls
- Effective routes: most specific destination first, then lowest priority number, network tags on the route.
- Cloud NAT: private-IP VMs reach the internet only through a NAT gateway that covers their subnet.
- IAM: a role is a set of permissions; project bindings plus resource (bucket) bindings; allUsers is the public.
- Load balancer health: probes come from Google ranges and need a firewall allow, a matching port and a listener.
- SSH and IAP TCP forwarding (35.235.240.0/20 + roles/iap.tunnelResourceAccessor).
- Cloud Monitoring alert policy evaluation against recorded incidents.

What is NOT modelled (also stated in every lab's `limitations`): packet-level behaviour, quotas, billing, regional
failover, real propagation delays, OS Login / SSH key distribution, the full IAM permission catalogue (a curated
subset of real permission names is used) and Cloud NAT port allocation.
"""

from __future__ import annotations

import fnmatch
import ipaddress
from typing import Any

CORP_RANGE = "203.0.113.0/24"        # TEST-NET-3, the "office" network used by the labs
CORP_CLIENT_IP = "203.0.113.25"
INTERNET_CLIENT_IP = "198.51.100.7"  # TEST-NET-2, "somewhere on the internet"
IAP_RANGE = "35.235.240.0/20"
IAP_SOURCE_IP = "35.235.240.10"
HC_RANGES = ("35.191.0.0/16", "130.211.0.0/22")
HC_SOURCE_IPS = ("35.191.0.5", "130.211.0.5")
PYPI_IP = "151.101.0.223"

# ── IAM: curated subset of real roles and permission names ──────────────────

ROLE_PERMISSIONS: dict[str, list[str]] = {
    "roles/owner": ["*"],
    "roles/editor": ["compute.*", "storage.*", "cloudsql.*", "logging.*", "monitoring.*", "secretmanager.*",
                     "pubsub.*", "run.*", "iap.tunnelInstances.*", "resourcemanager.projects.get"],
    "roles/viewer": ["*.get", "*.list"],
    "roles/storage.objectViewer": ["storage.objects.get", "storage.objects.list"],
    "roles/storage.objectAdmin": ["storage.objects.*"],
    "roles/storage.admin": ["storage.*"],
    "roles/cloudsql.client": ["cloudsql.instances.connect", "cloudsql.instances.get"],
    "roles/logging.logWriter": ["logging.logEntries.create"],
    "roles/monitoring.metricWriter": ["monitoring.timeSeries.create"],
    "roles/iap.tunnelResourceAccessor": ["iap.tunnelInstances.accessViaIAP"],
    "roles/compute.instanceAdmin.v1": ["compute.instances.*", "compute.disks.*"],
    "roles/compute.admin": ["compute.*"],
    "roles/compute.networkAdmin": ["compute.networks.*", "compute.firewalls.*", "compute.routes.*", "compute.routers.*"],
}
PUBLIC_MEMBERS = ("allUsers", "allAuthenticatedUsers")


def role_grants(role: str, permission: str) -> bool:
    return any(fnmatch.fnmatchcase(permission, pat) for pat in ROLE_PERMISSIONS.get(role, []))


def member_can(state: dict, member: str, permission: str, bucket: str | None = None) -> bool:
    """True when `member` holds `permission` through a project binding or, for storage, a bucket binding."""
    bindings = list(state.get("iam_bindings") or [])
    if bucket:
        b = next((x for x in state.get("buckets") or [] if x.get("name") == bucket), None)
        bindings += list((b or {}).get("iam") or [])
    return any(x.get("member") == member and role_grants(x.get("role", ""), permission) for x in bindings)


def roles_of(state: dict, member: str, bucket: str | None = None) -> list[str]:
    bindings = list(state.get("iam_bindings") or [])
    if bucket:
        b = next((x for x in state.get("buckets") or [] if x.get("name") == bucket), None)
        bindings += list((b or {}).get("iam") or [])
    return [x["role"] for x in bindings if x.get("member") == member]


# ── firewall ─────────────────────────────────────────────────────────────────

def _in_range(ip: str, cidr: str) -> bool:
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return False


def covers(ranges: list[str], cidr: str) -> bool:
    """True if one of `ranges` contains all of `cidr`."""
    try:
        want = ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return False
    for r in ranges or []:
        try:
            if want.subnet_of(ipaddress.ip_network(r, strict=False)):
                return True
        except (ValueError, TypeError):
            continue
    return False


def protocol_matches(protocols: str, proto: str, port: int) -> bool:
    """`tcp:22`, `tcp:80,443`, `tcp:8000-8100`, `tcp`, `icmp`, `all`."""
    protocols = (protocols or "").strip().lower()
    if protocols in ("all", ""):
        return protocols == "all"
    current = ""
    for tok in protocols.replace(";", ",").split(","):
        tok = tok.strip()
        if not tok:
            continue
        if ":" in tok:
            current, ports = tok.split(":", 1)
        elif tok.isdigit() or "-" in tok:
            ports = tok
        else:
            current, ports = tok, ""
        if current != proto:
            continue
        if not ports:
            return True
        lo, _, hi = ports.partition("-")
        try:
            if int(lo) <= port <= int(hi or lo):
                return True
        except ValueError:
            continue
    return False


def firewall_verdict(state: dict, inst: dict, *, direction: str, remote_ip: str, port: int,
                     proto: str = "tcp") -> tuple[bool, dict | None]:
    """(allowed, matching_rule). `remote_ip` is the source for INGRESS and the destination for EGRESS."""
    tags = set(inst.get("tags") or [])
    rules = []
    for r in state.get("firewall_rules") or []:
        if r.get("disabled") or (r.get("direction") or "INGRESS") != direction:
            continue
        if r.get("network") and r.get("network") != inst.get("network"):
            continue
        rt = r.get("target_tags") or []
        if rt and not tags.intersection(rt):
            continue
        ranges = (r.get("source_ranges") if direction == "INGRESS" else r.get("destination_ranges")) or ["0.0.0.0/0"]
        if not any(_in_range(remote_ip, c) for c in ranges):
            continue
        if not protocol_matches(r.get("protocols", ""), proto, port):
            continue
        rules.append(r)
    rules.sort(key=lambda r: (r.get("priority", 65535), 0 if r.get("action") == "DENY" else 1))
    if rules:
        return rules[0].get("action") == "ALLOW", rules[0]
    return direction == "EGRESS", None  # implied: ingress denied, egress allowed


def world_open_rules(state: dict, port: int, proto: str = "tcp") -> list[dict]:
    """Enabled ingress ALLOW rules that open `port` to the whole internet."""
    return [r for r in state.get("firewall_rules") or []
            if not r.get("disabled") and (r.get("direction") or "INGRESS") == "INGRESS" and r.get("action") == "ALLOW"
            and covers(r.get("source_ranges") or ["0.0.0.0/0"], "0.0.0.0/0") and protocol_matches(r.get("protocols", ""), proto, port)]


# ── routes, NAT, egress ──────────────────────────────────────────────────────

def effective_route(state: dict, inst: dict, dest_ip: str) -> dict | None:
    cands = []
    tags = set(inst.get("tags") or [])
    for r in state.get("routes") or []:
        if r.get("network") and r.get("network") != inst.get("network"):
            continue
        if r.get("tags") and not tags.intersection(r["tags"]):
            continue
        if not _in_range(dest_ip, r.get("dest", "")):
            continue
        cands.append(r)
    if not cands:
        return None
    cands.sort(key=lambda r: (-ipaddress.ip_network(r["dest"], strict=False).prefixlen, r.get("priority", 1000)))
    return cands[0]


def nat_for(state: dict, inst: dict) -> dict | None:
    sub = inst.get("subnet")
    region = (inst.get("zone") or "")[:-2]
    for router in state.get("routers") or []:
        if router.get("network") != inst.get("network") or router.get("region") != region:
            continue
        for nat in router.get("nats") or []:
            if nat.get("source_subnet_ip_ranges_to_nat") == "ALL_SUBNETWORKS_ALL_IP_RANGES" or sub in (nat.get("subnets") or []):
                return nat
    return None


def egress_check(state: dict, inst: dict, dest_ip: str, port: int) -> tuple[bool, list[str]]:
    """Walk a packet from the instance to an internet address. Returns (reachable, trace lines)."""
    trace = []
    ok, rule = firewall_verdict(state, inst, direction="EGRESS", remote_ip=dest_ip, port=port)
    trace.append(f"Egress firewall: {'ALLOW' if ok else 'DENY'}" + (f" by rule {rule['name']}" if rule else " (implied allow all egress)"))
    if not ok:
        return False, trace
    route = effective_route(state, inst, dest_ip)
    if not route:
        trace.append("Route: no route matches the destination")
        return False, trace
    trace.append(f"Route: {route['name']} ({route['dest']}, priority {route.get('priority')}) next hop {route['next_hop']}")
    hop = route["next_hop"]
    if hop.startswith("vpn-tunnel"):
        tun = next((t for t in state.get("vpn_tunnels") or [] if t.get("name") == hop), {})
        if tun.get("status") != "ESTABLISHED":
            trace.append(f"Next hop {hop} is {tun.get('status', 'DOWN')}: packets are dropped")
        else:
            trace.append(f"Next hop {hop} leads to the on-premises network, not the internet")
        return False, trace
    if hop != "default-internet-gateway":
        trace.append(f"Next hop {hop} is not the internet gateway")
        return False, trace
    if inst.get("external_ip"):
        trace.append(f"Source NAT: external IP {inst['external_ip']} on the instance")
        return True, trace
    nat = nat_for(state, inst)
    if nat:
        trace.append(f"Source NAT: Cloud NAT gateway {nat['name']}")
        return True, trace
    trace.append("Instance has no external IP and no Cloud NAT gateway covers its subnet: packets cannot leave the VPC")
    return False, trace


# ── SSH, IAP ─────────────────────────────────────────────────────────────────

def ssh_check(state: dict, inst: dict, *, source_ip: str, via_iap: bool, member: str) -> tuple[bool, str]:
    if inst.get("status") != "RUNNING":
        return False, f"{inst['name']} is {inst.get('status')}, not RUNNING"
    if via_iap:
        if not member_can(state, member, "iap.tunnelInstances.accessViaIAP"):
            return False, (f"Error 403: {member} lacks permission iap.tunnelInstances.accessViaIAP "
                           "(grant roles/iap.tunnelResourceAccessor)")
        source_ip = IAP_SOURCE_IP
    elif not inst.get("external_ip"):
        return False, f"{inst['name']} has no external IP; connect with --tunnel-through-iap"
    ok, rule = firewall_verdict(state, inst, direction="INGRESS", remote_ip=source_ip, port=22)
    if not ok:
        why = f"denied by rule {rule['name']}" if rule else "no ingress rule allows it (implied deny)"
        return False, f"Connection timed out: tcp:22 from {source_ip} to {inst['name']} {why}"
    return True, f"connected via {rule['name']}"


# ── load balancer health ─────────────────────────────────────────────────────

def backend_health(state: dict, lb: dict) -> list[dict]:
    hc = next((h for h in state.get("health_checks") or [] if h.get("name") == lb.get("health_check")), None)
    group = next((g for g in state.get("instance_groups") or [] if g.get("name") == ((lb.get("backends") or [{}])[0]).get("instance_group")), None)
    out = []
    for name in (group or {}).get("members") or []:
        inst = next((i for i in state.get("instances") or [] if i.get("name") == name), None)
        if not inst or not hc:
            out.append({"instance": name, "healthy": False, "reason": "instance or health check missing"})
            continue
        port = int(hc.get("port") or 80)
        if inst.get("status") != "RUNNING":
            out.append({"instance": name, "healthy": False, "reason": f"instance is {inst.get('status')}"})
        elif port not in (inst.get("listens") or []):
            out.append({"instance": name, "healthy": False, "reason": f"nothing listens on port {port} (health check probes {port})"})
        else:
            blocked = None
            for src in HC_SOURCE_IPS:
                ok, rule = firewall_verdict(state, inst, direction="INGRESS", remote_ip=src, port=port)
                if not ok:
                    blocked = src
                    break
            if blocked:
                out.append({"instance": name, "healthy": False, "reason": f"health check probe from {blocked} is blocked by the VPC firewall"})
            else:
                out.append({"instance": name, "healthy": True, "reason": "probe succeeded"})
    return out


# ── bucket exposure ──────────────────────────────────────────────────────────

def bucket_exposure(bucket: dict) -> list[str]:
    """Ways an anonymous internet user can read objects. Empty list means not public."""
    if bucket.get("public_access_prevention") == "enforced":
        return []
    ways = []
    for b in bucket.get("iam") or []:
        if b.get("member") in PUBLIC_MEMBERS and role_grants(b.get("role", ""), "storage.objects.get"):
            ways.append(f"IAM: {b['member']} has {b['role']}")
    if not bucket.get("uniform_access") and bucket.get("acl_public_objects"):
        ways.append(f"ACL: {len(bucket['acl_public_objects'])} object(s) readable by allUsers")
    return ways


# ── monitoring ───────────────────────────────────────────────────────────────

def alert_fires(state: dict, policy: dict, incident: dict) -> tuple[bool, str]:
    if not policy.get("enabled"):
        return False, "policy is disabled"
    if policy.get("metric") != incident.get("metric"):
        return False, "policy watches a different metric"
    if not (incident.get("peak", 0) > policy.get("threshold", 1)):
        return False, f"peak {incident['peak']:.0%} never exceeds the threshold {policy.get('threshold', 1):.0%}"
    if incident.get("sustained_s", 0) < policy.get("duration_s", 0):
        return False, f"the breach lasted {incident['sustained_s'] // 60} min, shorter than the {policy['duration_s'] // 60} min duration"
    chans = [c for c in state.get("notification_channels") or []
             if c.get("name") in (policy.get("channels") or []) and c.get("enabled", True)]
    if not chans:
        return False, "the policy would fire but has no enabled notification channel, so nobody is paged"
    return True, "pages " + ", ".join(c["name"] for c in chans)


# ── guest model (what ssh --command prints) ──────────────────────────────────

def guest_exec(state: dict, inst: dict, command: str) -> tuple[int, str]:
    from . import gcp_engine as ge
    cmd = " ".join((command or "").split())
    mt = ge.MACHINE_TYPES.get(inst.get("machine_type", ""), {"vcpus": 2, "ram_gb": 4})
    attached = [d for d in state.get("disks") or [] if d.get("attached_to") == inst["name"] and not d.get("boot")]
    if cmd == "hostname":
        return 0, inst["name"]
    if cmd == "nproc":
        return 0, str(mt["vcpus"])
    if cmd in ("free -m", "free"):
        total = int(mt["ram_gb"] * 1024 * 0.97)
        return 0, f"              total        used        free\nMem:          {total:>5}         {total // 5:>5}       {total - total // 5:>5}"
    if cmd == "lsblk":
        lines = ["NAME   SIZE TYPE MOUNTPOINT", f"sda     {next((d['size_gb'] for d in state.get('disks') or [] if d['name'] == inst.get('boot_disk')), 20)}G disk /"]
        for n, d in enumerate(attached):
            lines.append(f"sd{chr(98 + n)}    {d['size_gb']}G disk /mnt/{d.get('device_name') or d['name']}   (google-{d.get('device_name') or d['name']})")
        return 0, "\n".join(lines)
    if cmd in ("df -h", "df"):
        lines = ["Filesystem      Size  Used Avail Use% Mounted on", "/dev/sda1        20G  4.1G   15G  22% /"]
        for n, d in enumerate(attached):
            fs = d.get("fs_size_gb") or d["size_gb"]
            used = d.get("used_gb", 0)
            lines.append(f"/dev/sd{chr(98 + n)}   {fs:>6}G {used:>4}G {max(fs - used, 0):>4}G {int(used * 100 / fs):>3}% /mnt/{d.get('device_name') or d['name']}")
        return 0, "\n".join(lines)
    if cmd.startswith("sudo resize2fs"):
        dev = cmd.split()[-1]
        for n, d in enumerate(attached):
            if dev in (f"/dev/sd{chr(98 + n)}", f"/dev/disk/by-id/google-{d.get('device_name') or d['name']}"):
                before = d.get("fs_size_gb") or d["size_gb"]
                d["fs_size_gb"] = d["size_gb"]
                return 0, f"resize2fs 1.47.0\nThe filesystem on {dev} is now {d['size_gb']}G (was {before}G)."
        return 1, f"resize2fs: No such file or directory while trying to open {dev}"
    if cmd.startswith("gsutil ls gs://"):
        from . import gcp_model2
        return gcp_model2.guest_gsutil_ls(state, inst, cmd.split("gs://", 1)[1].split("/")[0])
    return 127, f"bash: {cmd.split(' ')[0] if cmd else ''}: command not found (supported: hostname, nproc, free -m, lsblk, df -h, sudo resize2fs <device>, gsutil ls gs://BUCKET)"


# ── bookkeeping ──────────────────────────────────────────────────────────────

def tick(state: dict) -> int:
    state["seq"] = int(state.get("seq") or 0) + 1
    return state["seq"]


def evidence(state: dict, kind: str, **fields: Any) -> dict:
    rec = {"seq": tick(state), "kind": kind, **fields}
    ev = state.setdefault("evidence", [])
    ev.append(rec)
    del ev[:-200]
    return rec


def evidence_of(state: dict, kind: str, **match: Any) -> list[dict]:
    return [e for e in state.get("evidence") or [] if e.get("kind") == kind and all(e.get(k) == v for k, v in match.items())]


def on_running(state: dict, inst: dict) -> None:
    """An instance finished booting: its agent writes logs/metrics if its service account, scopes and IAM allow it."""
    sa = inst.get("service_account")
    scopes = inst.get("scopes") or []
    if not sa:
        return
    can_log = (member_can(state, f"serviceAccount:{sa}", "logging.logEntries.create")
               and any(s in scopes for s in ("cloud-platform", "logging.write")))
    if can_log:
        state.setdefault("log_entries", []).insert(0, {
            "seq": tick(state), "instance": inst["name"], "log": "syslog", "severity": "INFO",
            "message": f"{inst['name']}: ops-agent started"})
        del state["log_entries"][100:]


DEFAULT_SCOPES = ["devstorage.read_only", "logging.write", "monitoring.write", "servicecontrol",
                  "service.management.readonly", "trace.append"]
COMPUTE_SA = "compute@fixitlab-prod-247319.iam.gserviceaccount.com"


def normalize(state: dict) -> None:
    """Backfill the fields this module reads, so sessions created before they existed keep working."""
    for key, default in (("service_accounts", [{"email": COMPUTE_SA, "display": "Compute Engine default service account"}]),
                         ("health_checks", []), ("routers", []), ("vpn_tunnels", []), ("notification_channels", []),
                         ("alert_policies", []), ("incidents", []), ("log_entries", []), ("evidence", [])):
        state.setdefault(key, default)
    state.setdefault("client_ip", CORP_CLIENT_IP)
    for inst in state.get("instances") or []:
        inst.setdefault("service_account", COMPUTE_SA)
        inst.setdefault("scopes", list(DEFAULT_SCOPES))
        inst.setdefault("scheduling", {"provisioning_model": "STANDARD", "automatic_restart": True, "on_host_maintenance": "MIGRATE"})
        inst.setdefault("listens", [80, 22])
    for disk in state.get("disks") or []:
        disk.setdefault("mode", "rw")
        disk.setdefault("device_name", None if disk.get("boot") else disk.get("name"))
    for b in state.get("buckets") or []:
        b.setdefault("uniform_access", True)
        b.setdefault("public_access_prevention", "inherited")
        b.setdefault("iam", [])
        b.setdefault("acl_public_objects", [])
    for fw in state.get("firewall_rules") or []:
        fw.setdefault("disabled", False)
    from . import gcp_model2
    gcp_model2.backfill(state)
