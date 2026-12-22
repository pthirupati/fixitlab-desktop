"""Data-plane model for the graded AWS labs.

The console world in `aws_engine` stores resources (instances, security groups, route tables, buckets, roles...) but
never *evaluates* them. The graded labs need that evaluation to be real, so this module computes, from the stored
state only, what AWS would do:

* `connect` / `egress`  - VPC reachability: route table, internet gateway / NAT gateway, network ACL (stateless, rules
  evaluated lowest number first, first match wins, return traffic on ephemeral ports), security groups (stateful).
* `iam_decide` / `s3_decide` - IAM policy evaluation (explicit deny beats allow, no allow = implicit deny) and S3
  access evaluation (bucket policy, Block Public Access, cross-account principals).
* `target_health` - Application Load Balancer target health (SG path, listener, health-check path/matcher).
* `alarm_state` - CloudWatch alarm evaluation from the metric the alarm really watches.
* `lambda_simulate` - Lambda invoke: execution-role trust, role permissions, memory-scaled duration vs timeout.
* `guest_exec` - a tiny set of Linux commands run through SSM Run Command (lsblk, df, growpart, xfs_growfs,
  resize2fs, nc, curl).

Everything is a model for training, not a measurement of real AWS. Each lab states its simplifications.
Documented limits used here (AWS docs): NACL rule numbers 1-32766 (32767 is the fixed default deny), EBS volumes
can only grow, one modification per volume per 6 hours, gp3 1-16384 GiB, Lambda timeout 1-900 s and memory
128-10240 MB (1,769 MB buys one vCPU).
"""

from __future__ import annotations

import fnmatch
import ipaddress
import json
import re
from typing import Any

EPHEMERAL_PORT = 49152  # a typical client source port; NACL return rules must allow this
LAMBDA_MB_PER_VCPU = 1769

# ── small helpers ────────────────────────────────────────────────────────────


def _ip(value: str):
    try:
        return ipaddress.ip_address(value)
    except ValueError:
        return None


def cidr_contains(cidr: str, ip: str) -> bool:
    addr = _ip(ip)
    if addr is None:
        return False
    try:
        return addr in ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return False


def find(rows: list[dict] | None, key: str, value: Any) -> dict | None:
    return next((r for r in (rows or []) if r.get(key) == value), None)


def instance(state: dict, ident: str) -> dict | None:
    for inst in state.get("instances") or []:
        if ident in (inst.get("id"), inst.get("name"), (inst.get("tags") or {}).get("Name")):
            return inst
    return None


def sg(state: dict, ident: str) -> dict | None:
    for g in state.get("securityGroups") or []:
        if ident in (g.get("id"), g.get("name")):
            return g
    return None


def sg_id(state: dict, ident: str) -> str:
    g = sg(state, ident)
    return g["id"] if g else ident


def subnet(state: dict, ident: str) -> dict | None:
    return find(state.get("subnets"), "id", ident)


def rds(state: dict, ident: str) -> dict | None:
    rows = ((state.get("genericResources") or {}).get("rds") or {}).get("databases") or []
    return next((r for r in rows if ident in (r.get("id"), r.get("name"))), None)


def lambda_fn(state: dict, ident: str) -> dict | None:
    rows = ((state.get("genericResources") or {}).get("lambda") or {}).get("functions") or []
    return next((r for r in rows if ident in (r.get("id"), r.get("name"))), None)


def role(state: dict, name: str) -> dict | None:
    return find(state.get("iamRoles"), "name", name)


def public_ip_of(state: dict, inst: dict) -> str:
    for eip in state.get("elasticIps") or []:
        if eip.get("instanceId") == inst.get("id"):
            return eip.get("publicIp") or ""
    return inst.get("publicIp") or ""


# ── endpoints, routing, ACLs, security groups ────────────────────────────────


def endpoint_of(state: dict, ident: str) -> dict | None:
    """A network endpoint: {kind, id, name, ip, subnet, sgs}. Instances, RDS databases and load balancers."""
    inst = instance(state, ident)
    if inst:
        return {"kind": "instance", "id": inst["id"], "name": inst.get("name") or inst["id"],
                "ip": inst.get("privateIp") or "", "subnet": inst.get("subnetId"),
                "sgs": list(inst.get("securityGroups") or []), "obj": inst}
    db = rds(state, ident)
    if db:
        return {"kind": "rds", "id": db["id"], "name": db["name"], "ip": db.get("privateIp") or "",
                "subnet": db.get("subnetId"), "sgs": list(db.get("vpcSecurityGroups") or []), "obj": db}
    for lb in state.get("loadBalancers") or []:
        if ident in (lb.get("id"), lb.get("name")):
            return {"kind": "alb", "id": lb["id"], "name": lb["name"], "ip": lb.get("privateIp") or "",
                    "subnet": (lb.get("subnets") or [None])[0], "sgs": list(lb.get("securityGroups") or []),
                    "obj": lb}
    return None


def route_table_for(state: dict, subnet_id: str) -> dict | None:
    for rt in state.get("routeTables") or []:
        if subnet_id in (rt.get("associations") or []):
            return rt
    sn = subnet(state, subnet_id)
    for rt in state.get("routeTables") or []:
        if rt.get("main") and (not sn or rt.get("vpcId") == sn.get("vpcId")):
            return rt
    return None


def route_lookup(state: dict, subnet_id: str, dest_ip: str) -> tuple[dict | None, dict | None]:
    """Longest-prefix match. Returns (route, route_table)."""
    rt = route_table_for(state, subnet_id)
    if not rt:
        return None, None
    best, best_len = None, -1
    for route in rt.get("routes") or []:
        if cidr_contains(route.get("dest") or "", dest_ip):
            plen = ipaddress.ip_network(route["dest"], strict=False).prefixlen
            if plen > best_len:
                best, best_len = route, plen
    return best, rt


def has_igw_default_route(state: dict, subnet_id: str) -> bool:
    """A subnet is public when its route table sends 0.0.0.0/0 to an attached internet gateway."""
    rt = route_table_for(state, subnet_id)
    for route in (rt or {}).get("routes") or []:
        tgt = route.get("target") or ""
        if route.get("dest") == "0.0.0.0/0" and tgt.startswith("igw-"):
            igw = find(state.get("internetGateways"), "id", tgt)
            if igw and igw.get("state") == "attached":
                return True
    return False


def nacl_for(state: dict, subnet_id: str) -> dict | None:
    for acl in state.get("networkAcls") or []:
        if subnet_id in (acl.get("associations") or []):
            return acl
    sn = subnet(state, subnet_id)
    for acl in state.get("networkAcls") or []:
        if acl.get("default") and (not sn or acl.get("vpcId") == sn.get("vpcId")):
            return acl
    return None


def _proto_num(value: Any) -> str:
    v = str(value).lower()
    return {"-1": "-1", "all": "-1", "tcp": "6", "6": "6", "udp": "17", "17": "17", "icmp": "1", "1": "1"}.get(v, v)


def nacl_eval(acl: dict | None, direction: str, proto: str, port: int, peer_ip: str) -> tuple[bool, dict | None]:
    """Stateless NACL evaluation. Lowest rule number first, first match wins, nothing matched = deny."""
    if not acl:
        return True, None
    for rule in sorted(acl.get(direction) or [], key=lambda r: int(r.get("rule", 0))):
        rp = _proto_num(rule.get("protocol", "-1"))
        if rp != "-1" and rp != _proto_num(proto):
            continue
        if rp != "-1" and not (int(rule.get("from", 0)) <= port <= int(rule.get("to", 65535))):
            continue
        if not cidr_contains(rule.get("cidr") or "0.0.0.0/0", peer_ip):
            continue
        return str(rule.get("action")).lower() == "allow", rule
    return False, None


def sg_eval(state: dict, sg_ids: list[str], direction: str, proto: str, port: int,
            peer_ip: str = "", peer_sgs: list[str] | None = None) -> tuple[bool, dict | None]:
    """Security groups are allow-lists: traffic passes if ANY rule of ANY attached group allows it."""
    peer_sgs = peer_sgs or []
    for gid in sg_ids:
        group = sg(state, gid)
        if not group:
            continue
        for rule in group.get(direction) or []:
            rp = str(rule.get("protocol", "")).lower()
            if rp not in ("all", "-1", proto.lower()):
                continue
            if rp not in ("all", "-1") and not (int(rule.get("from", 0)) <= port <= int(rule.get("to", 0))):
                continue
            src = str(rule.get("source") or "")
            if src.startswith("sg-") or src == "self":
                allowed_ids = {group["id"]} if src == "self" else {sg_id(state, src)}
                if allowed_ids & set(peer_sgs):
                    return True, {**rule, "group": group["name"]}
                continue
            if peer_ip and src and cidr_contains(src, peer_ip):
                return True, {**rule, "group": group["name"]}
    return False, None


def _hop(component: str, ident: str, ok: bool, detail: str) -> dict:
    return {"component": component, "id": ident, "ok": ok, "detail": detail}


def connect(state: dict, src: dict, dst: dict, port: int, proto: str = "tcp") -> dict:
    """Can `src` open a TCP connection to `dst`:port? `src` may be {'kind': 'internet', 'ip': '203.0.113.9'}."""
    hops: list[dict] = []
    fail = lambda why: {"ok": False, "hops": hops, "why": why}  # noqa: E731
    dst_obj = dst.get("obj") or {}
    internet = src.get("kind") == "internet"
    if dst.get("kind") == "instance" and dst_obj.get("state") != "running":
        hops.append(_hop("instance", dst["id"], False, f"{dst['name']} is {dst_obj.get('state')}, not running"))
        return fail(f"{dst['name']} is {dst_obj.get('state')}")
    if internet:
        igw = next((g for g in state.get("internetGateways") or []
                    if g.get("state") == "attached" and g.get("vpcId") == (subnet(state, dst["subnet"]) or {}).get("vpcId")), None)
        if not igw:
            hops.append(_hop("internet-gateway", "-", False, "no internet gateway is attached to the VPC"))
            return fail("no internet gateway attached to the VPC")
        hops.append(_hop("internet-gateway", igw["id"], True, "attached to the VPC"))
        if dst.get("kind") == "instance" and not public_ip_of(state, dst_obj):
            hops.append(_hop("instance", dst["id"], False, f"{dst['name']} has no public IPv4 address / Elastic IP"))
            return fail(f"{dst['name']} has no public address")
        rt = route_table_for(state, dst["subnet"])
        if not has_igw_default_route(state, dst["subnet"]):
            hops.append(_hop("route-table", (rt or {}).get("id", "-"), False,
                             "subnet route table has no 0.0.0.0/0 route to the internet gateway"))
            return fail("the subnet's route table has no route to the internet gateway")
        hops.append(_hop("route-table", rt["id"], True, "0.0.0.0/0 -> internet gateway"))
        peer_ip, peer_sgs = src["ip"], []
    else:
        peer_ip, peer_sgs = src.get("ip") or "", list(src.get("sgs") or [])
        if src.get("subnet") != dst.get("subnet"):
            ok_src, rule = nacl_eval(nacl_for(state, src["subnet"]), "outbound", proto, port, dst["ip"])
            if not ok_src:
                hops.append(_hop("network-acl", (nacl_for(state, src["subnet"]) or {}).get("id", "-"), False,
                                 f"outbound rule {rule['rule'] if rule else '*'} denies {proto}/{port}"))
                return fail("the source subnet's network ACL blocks the outbound request")
    acl_in = nacl_for(state, dst["subnet"])
    ok_in, rule_in = nacl_eval(acl_in, "inbound", proto, port, peer_ip)
    if not ok_in:
        hops.append(_hop("network-acl", (acl_in or {}).get("id", "-"), False,
                         f"inbound rule {rule_in['rule'] if rule_in else '* (implicit deny)'} denies {proto}/{port} from {peer_ip}"))
        return {"ok": False, "hops": hops, "why": f"network ACL {(acl_in or {}).get('id')} denies inbound {proto}/{port}",
                "blocked_by": {"component": "network-acl", "id": (acl_in or {}).get("id"), "rule": (rule_in or {}).get("rule")}}
    hops.append(_hop("network-acl", (acl_in or {}).get("id", "-"), True,
                     f"inbound rule {rule_in['rule'] if rule_in else '-'} allows {proto}/{port} from {peer_ip}"))
    ok_sg, rule_sg = sg_eval(state, dst["sgs"], "inbound", proto, port, peer_ip, peer_sgs)
    if not ok_sg:
        hops.append(_hop("security-group", ",".join(dst["sgs"]) or "-", False,
                         f"no inbound rule allows {proto}/{port} from {peer_ip or 'the source security group'}"))
        return {"ok": False, "hops": hops, "why": f"no security group rule allows inbound {proto}/{port} on {dst['name']}",
                "blocked_by": {"component": "security-group", "id": ",".join(dst["sgs"])}}
    hops.append(_hop("security-group", rule_sg["group"], True, f"rule {rule_sg.get('id')} allows {proto}/{port}"))
    # Return traffic: security groups are stateful, the NACL is not.
    acl_out = nacl_for(state, dst["subnet"])
    ok_out, rule_out = nacl_eval(acl_out, "outbound", proto, EPHEMERAL_PORT, peer_ip)
    if not ok_out:
        hops.append(_hop("network-acl", (acl_out or {}).get("id", "-"), False,
                         f"outbound rule {rule_out['rule'] if rule_out else '* (implicit deny)'} blocks the reply to ephemeral port {EPHEMERAL_PORT}"))
        return {"ok": False, "hops": hops, "why": f"network ACL {(acl_out or {}).get('id')} blocks the return traffic (NACLs are stateless)",
                "blocked_by": {"component": "network-acl", "id": (acl_out or {}).get("id"), "rule": (rule_out or {}).get("rule")}}
    hops.append(_hop("network-acl", (acl_out or {}).get("id", "-"), True, "outbound rules allow the reply on ephemeral ports"))
    if not internet and src.get("subnet") != dst.get("subnet"):
        acl_back = nacl_for(state, src["subnet"])
        ok_b, rule_b = nacl_eval(acl_back, "inbound", proto, EPHEMERAL_PORT, dst["ip"])
        if not ok_b:
            hops.append(_hop("network-acl", (acl_back or {}).get("id", "-"), False, "inbound rules on the source subnet block the reply"))
            return fail("the source subnet's network ACL blocks the reply")
    return {"ok": True, "hops": hops, "why": "reachable"}


def egress(state: dict, src: dict, dest_ip: str, port: int, proto: str = "tcp") -> dict:
    """Can an instance reach an internet address? Route lookup then IGW/NAT, plus SG/NACL both ways."""
    hops: list[dict] = []
    inst = src.get("obj") or {}
    ok_sg, _ = sg_eval(state, src["sgs"], "outbound", proto, port, dest_ip)
    if not ok_sg:
        hops.append(_hop("security-group", ",".join(src["sgs"]), False, f"no outbound rule allows {proto}/{port}"))
        return {"ok": False, "hops": hops, "why": "security group egress denies the request"}
    hops.append(_hop("security-group", ",".join(src["sgs"]), True, f"outbound {proto}/{port} allowed"))
    acl = nacl_for(state, src["subnet"])
    ok_o, rule_o = nacl_eval(acl, "outbound", proto, port, dest_ip)
    if not ok_o:
        hops.append(_hop("network-acl", (acl or {}).get("id", "-"), False, "outbound rule denies the request"))
        return {"ok": False, "hops": hops, "why": "network ACL outbound rule denies the request"}
    hops.append(_hop("network-acl", (acl or {}).get("id", "-"), True, "outbound allowed"))
    if dest_ip == S3_IP:
        rt_s3 = route_table_for(state, src["subnet"])
        for r_ in (rt_s3 or {}).get("routes") or []:
            tgt_ = r_.get("target") or ""
            ep_ = find(state.get("vpcEndpoints"), "id", tgt_) if tgt_.startswith("vpce-") else None
            if ep_ and str(ep_.get("serviceName", "")).endswith(".s3") and ep_.get("state") == "available":
                hops.append(_hop("route-table", rt_s3["id"], True, f"S3 prefix list -> gateway endpoint {tgt_}"))
                hops.append(_hop("vpc-endpoint", tgt_, True, "traffic to S3 stays on the AWS network"))
                return {"ok": True, "hops": hops, "why": "reachable through the S3 gateway endpoint"}
    route, rt = route_lookup(state, src["subnet"], dest_ip)
    if not route:
        hops.append(_hop("route-table", (rt or {}).get("id", "-"), False, f"no route to {dest_ip} (only the local route exists)"))
        return {"ok": False, "hops": hops, "why": "the route table has no route to the internet",
                "blocked_by": {"component": "route-table", "id": (rt or {}).get("id")}}
    target = route.get("target") or ""
    if target == "local":
        hops.append(_hop("route-table", rt["id"], False, "the only matching route is local"))
        return {"ok": False, "hops": hops, "why": "destination is outside the VPC and no default route exists"}
    if target.startswith("igw-"):
        igw = find(state.get("internetGateways"), "id", target)
        if not igw or igw.get("state") != "attached":
            hops.append(_hop("internet-gateway", target, False, "internet gateway is not attached"))
            return {"ok": False, "hops": hops, "why": "internet gateway is not attached"}
        if not public_ip_of(state, inst):
            hops.append(_hop("internet-gateway", target, False, "the instance has no public IPv4 address, so the IGW cannot translate its traffic"))
            return {"ok": False, "hops": hops, "why": "instance has no public IP for the internet gateway to use"}
        hops.append(_hop("route-table", rt["id"], True, f"0.0.0.0/0 -> {target}"))
    elif target.startswith("nat-"):
        nat = find(state.get("natGateways"), "id", target)
        if not nat or nat.get("state") != "available":
            hops.append(_hop("nat-gateway", target, False, "NAT gateway does not exist or is not available"))
            return {"ok": False, "hops": hops, "why": "NAT gateway is missing or not available (blackhole route)",
                    "blocked_by": {"component": "route-table", "id": rt["id"]}}
        if not has_igw_default_route(state, nat.get("subnetId") or ""):
            hops.append(_hop("nat-gateway", target, False,
                             f"the NAT gateway sits in {nat.get('subnetId')}, a subnet without a route to an internet gateway"))
            return {"ok": False, "hops": hops, "why": "the NAT gateway is in a private subnet, so it has no path to the internet",
                    "blocked_by": {"component": "nat-gateway", "id": target}}
        if not nat.get("publicIp") and not nat.get("allocationId"):
            hops.append(_hop("nat-gateway", target, False, "NAT gateway has no Elastic IP"))
            return {"ok": False, "hops": hops, "why": "NAT gateway has no Elastic IP"}
        hops.append(_hop("route-table", rt["id"], True, f"0.0.0.0/0 -> {target}"))
        hops.append(_hop("nat-gateway", target, True, f"in public subnet {nat.get('subnetId')} with Elastic IP {nat.get('publicIp')}"))
    else:
        hops.append(_hop("route-table", rt["id"], False, f"target {target} is not an internet path"))
        return {"ok": False, "hops": hops, "why": f"route target {target} does not reach the internet"}
    ok_i, _ = nacl_eval(acl, "inbound", proto, EPHEMERAL_PORT, dest_ip)
    if not ok_i:
        hops.append(_hop("network-acl", (acl or {}).get("id", "-"), False, "inbound rules block the reply"))
        return {"ok": False, "hops": hops, "why": "network ACL inbound rules block the reply"}
    return {"ok": True, "hops": hops, "why": "reachable"}


def analyze(state: dict, source: str, destination: str, port: int, proto: str = "tcp") -> dict:
    """Reachability Analyzer: source is 'internet' (the IGW) or an instance; destination an instance/RDS/ALB."""
    if str(destination).lower() in ("internet", "igw", "internet-gateway") or str(destination).startswith("igw-"):
        src = endpoint_of(state, source)
        if not src or src["kind"] != "instance":
            return {"ok": False, "error": "An outbound analysis needs an instance as the source"}
        res = egress(state, src, HOSTS["api.partner.example"], int(port), proto)
        return {"ok": True, "reachable": res["ok"], "explanation": res["why"], "hops": res["hops"], "blocked_by": res.get("blocked_by")}
    dst = endpoint_of(state, destination)
    if not dst:
        return {"ok": False, "error": f"Destination '{destination}' was not found"}
    if source in ("internet", "igw", "internet-gateway") or str(source).startswith("igw-"):
        src = {"kind": "internet", "ip": "203.0.113.10"}
    elif _ip(source) and not cidr_contains("172.16.0.0/12", source) and not cidr_contains("10.0.0.0/8", source):
        src = {"kind": "internet", "ip": source}
    else:
        src = endpoint_of(state, source)
        if not src:
            return {"ok": False, "error": f"Source '{source}' was not found"}
    res = connect(state, src, dst, int(port), proto)
    return {"ok": True, "reachable": res["ok"], "explanation": res["why"], "hops": res["hops"],
            "blocked_by": res.get("blocked_by")}


# ── IAM ──────────────────────────────────────────────────────────────────────

MANAGED_POLICIES: dict[str, dict] = {
    "AdministratorAccess": {"Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}]},
    "PowerUserAccess": {"Statement": [{"Effect": "Allow", "NotAction": ["iam:*", "organizations:*", "account:*"], "Resource": "*"}]},
    "ReadOnlyAccess": {"Statement": [{"Effect": "Allow", "Action": ["ec2:Describe*", "s3:Get*", "s3:List*", "iam:Get*", "iam:List*",
                                                                     "rds:Describe*", "lambda:Get*", "lambda:List*", "cloudwatch:Describe*",
                                                                     "cloudwatch:Get*", "cloudwatch:List*", "logs:Describe*", "logs:Get*"],
                                      "Resource": "*"}]},
    "AmazonS3ReadOnlyAccess": {"Statement": [{"Effect": "Allow", "Action": ["s3:Get*", "s3:List*", "s3-object-lambda:Get*", "s3-object-lambda:List*"], "Resource": "*"}]},
    "AmazonSSMManagedInstanceCore": {"Statement": [{"Effect": "Allow", "Action": ["ssm:*", "ssmmessages:*", "ec2messages:*"], "Resource": "*"}]},
    "AWSLambdaBasicExecutionRole": {"Statement": [{"Effect": "Allow", "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"], "Resource": "*"}]},
    "CloudWatchAgentServerPolicy": {"Statement": [{"Effect": "Allow", "Action": ["cloudwatch:PutMetricData", "logs:*"], "Resource": "*"}]},
}


def policy_document(state: dict, name: str) -> dict | None:
    pol = find(state.get("iamPolicies"), "name", name)
    if pol and isinstance(pol.get("document"), dict):
        return pol["document"]
    return MANAGED_POLICIES.get(name)


def _as_list(v: Any) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _glob(pattern: str, value: str, *, case_sensitive: bool = True) -> bool:
    if not case_sensitive:
        pattern, value = pattern.lower(), value.lower()
    rx = "^" + re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".") + "$"
    return re.match(rx, value) is not None


def _cond_value(ctx: dict, key: str):
    for k, v in ctx.items():
        if k.lower() == key.lower():
            return v
    return None


def _cond_matches(cond: dict | None, ctx: dict) -> bool:
    """All operators must hold (AND); within one key any value may match (OR). Missing key: a positive operator
    fails, a negated operator succeeds (AWS behaviour)."""
    for op, body in (cond or {}).items():
        base = op.split(":")[-1]
        if_exists = base.endswith("IfExists")
        if if_exists:
            base = base[: -len("IfExists")]
        for key, wanted in (body or {}).items():
            actual = _cond_value(ctx, key)
            wanted_list = [str(w) for w in _as_list(wanted)]
            negated = base in ("StringNotEquals", "StringNotLike", "StringNotEqualsIgnoreCase", "NotIpAddress", "ArnNotEquals", "ArnNotLike")
            if actual is None:
                if if_exists or negated:
                    continue
                if base == "Bool" and wanted_list == ["false"]:
                    continue
                return False
            a = str(actual).lower() if isinstance(actual, bool) else str(actual)
            if base in ("StringEquals", "ArnEquals"):
                ok = a in wanted_list
            elif base in ("StringNotEquals", "ArnNotEquals"):
                ok = a not in wanted_list
            elif base in ("StringLike", "ArnLike"):
                ok = any(_glob(w, a) for w in wanted_list)
            elif base in ("StringNotLike", "ArnNotLike"):
                ok = not any(_glob(w, a) for w in wanted_list)
            elif base == "StringEqualsIgnoreCase":
                ok = a.lower() in [w.lower() for w in wanted_list]
            elif base == "Bool":
                ok = a.lower() in [w.lower() for w in wanted_list]
            elif base == "IpAddress":
                ok = any(cidr_contains(w, a) for w in wanted_list)
            elif base == "NotIpAddress":
                ok = not any(cidr_contains(w, a) for w in wanted_list)
            else:
                return False  # unknown operator fails closed
            if not ok:
                return False
    return True


def _stmt_matches(stmt: dict, action: str, resource: str, ctx: dict) -> bool:
    if "Action" in stmt:
        if not any(_glob(a, action, case_sensitive=False) for a in _as_list(stmt["Action"])):
            return False
    elif "NotAction" in stmt:
        if any(_glob(a, action, case_sensitive=False) for a in _as_list(stmt["NotAction"])):
            return False
    else:
        return False
    if "Resource" in stmt:
        if not any(_glob(r, resource) for r in _as_list(stmt["Resource"])):
            return False
    elif "NotResource" in stmt:
        if any(_glob(r, resource) for r in _as_list(stmt["NotResource"])):
            return False
    return _cond_matches(stmt.get("Condition"), ctx)


def evaluate_docs(docs: list[tuple[str, dict]], action: str, resource: str, ctx: dict) -> dict:
    """Identity-policy evaluation over [(policy name, document)]: explicit deny > allow > implicit deny."""
    allow, deny = [], []
    for name, doc in docs:
        for i, stmt in enumerate(_as_list((doc or {}).get("Statement"))):
            if not isinstance(stmt, dict) or not _stmt_matches(stmt, action, resource, ctx):
                continue
            (deny if stmt.get("Effect") == "Deny" else allow).append({"policy": name, "statement": stmt.get("Sid") or f"#{i + 1}"})
    if deny:
        return {"decision": "explicitDeny", "matched": deny, "allowed": False}
    if allow:
        return {"decision": "allowed", "matched": allow, "allowed": True}
    return {"decision": "implicitDeny", "matched": [], "allowed": False}


def principal_docs(state: dict, name: str) -> list[tuple[str, dict]]:
    """Every identity policy that applies to a user (direct + via groups) or role (attached + inline)."""
    names: list[str] = []
    docs: list[tuple[str, dict]] = []
    user = find(state.get("iamUsers"), "name", name)
    if user:
        names += list(user.get("policies") or [])
        for pname, doc in (user.get("inlinePolicies") or {}).items():
            docs.append((f"{pname} (inline)", doc))
        for g in state.get("iamGroups") or []:
            if name in (g.get("users") or []) or g.get("name") in (user.get("groups") or []):
                names += [p for p in (g.get("policies") or []) if p not in names]
    rl = role(state, name)
    if rl:
        names += list(rl.get("policies") or [])
        for pname, doc in (rl.get("inlinePolicies") or {}).items():
            docs.append((f"{pname} (inline)", doc))
    for pname in dict.fromkeys(names):
        doc = policy_document(state, pname)
        if doc:
            docs.append((pname, doc))
    return docs


def resource_context(state: dict, action: str, resource: str) -> dict:
    """Condition-key context derived from the resource a request targets (e.g. ec2:ResourceTag/*)."""
    ctx: dict = {"aws:RequestedRegion": state.get("region", "us-east-1"), "aws:SecureTransport": True}
    m = re.search(r"instance/(i-[0-9a-z]+)$", resource)
    inst = None
    if m:
        inst = next((i for i in state.get("instances") or [] if i.get("id") == m.group(1)), None)
    if inst:
        for k, v in (inst.get("tags") or {}).items():
            ctx[f"ec2:ResourceTag/{k}"] = v
    return ctx


def scp_documents(state: dict) -> list[tuple[str, dict]]:
    """Service control policies attached to the account: [(name + ' (SCP)', document)]."""
    return [(f"{p.get('name')} (SCP)", p.get("document") or {}) for p in state.get("scps") or [] if p.get("attached", True)]


def iam_decide(state: dict, principal: str, action: str, resource: str, context: dict | None = None) -> dict:
    """Identity policies, then the principal's permissions boundary, then the account's SCPs.

    Effective permissions are the INTERSECTION: the identity policy must allow, the boundary (if set) must allow and the
    SCPs (if any are attached) must allow, and an explicit deny in any of them wins. This is the documented evaluation
    logic for same-account requests, without resource policies, session policies or conditions on principals.
    """
    ctx = {"aws:username": principal, **resource_context(state, action, resource), **(context or {})}
    res = evaluate_docs(principal_docs(state, principal), action, resource, ctx)
    ent = find(state.get("iamUsers"), "name", principal) or role(state, principal)
    boundary = (ent or {}).get("permissionsBoundary")
    if boundary:
        bdoc = policy_document(state, boundary)
        bres = evaluate_docs([(f"{boundary} (permissions boundary)", bdoc or {})], action, resource, ctx)
        if bres["decision"] == "explicitDeny":
            res = bres
        elif not bres["allowed"] and res["decision"] != "explicitDeny":
            res = {"decision": "implicitDeny", "allowed": False,
                   "matched": [{"policy": f"{boundary} (permissions boundary)", "statement": "no statement allows this action"}]}
    scps = scp_documents(state)
    if scps:
        sres = evaluate_docs(scps, action, resource, ctx)
        if sres["decision"] == "explicitDeny":
            res = sres
        elif not sres["allowed"] and res["decision"] != "explicitDeny":
            res = {"decision": "implicitDeny", "allowed": False,
                   "matched": [{"policy": "service control policies", "statement": "no SCP allows this action"}]}
    res["context"] = {k: v for k, v in ctx.items() if k.startswith("ec2:ResourceTag/") or k == "aws:RequestedRegion"}
    return res


def instance_arn(state: dict, inst: dict) -> str:
    return f"arn:aws:ec2:{state.get('region', 'us-east-1')}:{state.get('account_id', '123456789012')}:instance/{inst['id']}"


# ── S3 ───────────────────────────────────────────────────────────────────────

PAB_KEYS = ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")


def bucket(state: dict, name: str) -> dict | None:
    return find(state.get("s3Buckets"), "name", name)


def policy_of(b: dict) -> dict | None:
    pol = b.get("policy")
    if isinstance(pol, dict):
        return pol
    text = b.get("bucketPolicy")
    if isinstance(text, str) and text.strip():
        try:
            return json.loads(text)
        except ValueError:
            return None
    return None


def _principal_matches(stmt: dict, principal: dict) -> bool:
    """principal: {'type': 'anonymous'|'aws', 'arn': ..., 'account': ...}."""
    spec = stmt.get("Principal", stmt.get("NotPrincipal"))
    if "Principal" not in stmt:
        return False
    if spec == "*":
        return True
    if isinstance(spec, dict):
        aws = _as_list(spec.get("AWS"))
        if "*" in aws:
            return True
        if principal.get("type") == "anonymous":
            return False
        for p in aws:
            p = str(p)
            if p == principal.get("arn"):
                return True
            if re.fullmatch(r"\d{12}", p) and p == principal.get("account"):
                return True
            if p == f"arn:aws:iam::{principal.get('account')}:root":
                return True
    return False


def is_public_statement(stmt: dict) -> bool:
    spec = stmt.get("Principal")
    return spec == "*" or (isinstance(spec, dict) and "*" in _as_list(spec.get("AWS")))


def policy_is_public(doc: dict | None) -> bool:
    for stmt in _as_list((doc or {}).get("Statement")):
        if isinstance(stmt, dict) and stmt.get("Effect") == "Allow" and is_public_statement(stmt):
            return True
    return False


def s3_resource(bucket_name: str, key: str | None) -> str:
    return f"arn:aws:s3:::{bucket_name}" + (f"/{key}" if key else "")


def s3_decide(state: dict, principal: dict, action: str, bucket_name: str, key: str | None = None,
              *, secure: bool = True, context: dict | None = None) -> dict:
    """Decision for one S3 request, with the reasons an operator would read in the policy simulator."""
    b = bucket(state, bucket_name)
    if not b:
        return {"allowed": False, "decision": "NoSuchBucket", "reasons": [f"bucket {bucket_name} does not exist"]}
    pab = b.get("publicAccessBlock") or {}
    doc = policy_of(b)
    resource = s3_resource(bucket_name, key if not action.endswith("ListBucket") else None)
    ctx = {"aws:SecureTransport": secure, "aws:PrincipalArn": principal.get("arn", ""),
           "aws:PrincipalAccount": principal.get("account", ""), "aws:PrincipalType": principal.get("type", ""),
           **(context or {})}
    reasons: list[str] = []
    allow_hit = False
    for i, stmt in enumerate(_as_list((doc or {}).get("Statement"))):
        if not isinstance(stmt, dict):
            continue
        label = stmt.get("Sid") or f"statement #{i + 1}"
        if not _principal_matches(stmt, principal) or not _stmt_matches(stmt, action, resource, ctx):
            continue
        if stmt.get("Effect") == "Deny":
            return {"allowed": False, "decision": "explicitDeny", "reasons": [f"bucket policy {label} explicitly denies {action}"]}
        if (is_public_statement(stmt) and pab.get("RestrictPublicBuckets")
                and principal.get("type") == "anonymous"):
            reasons.append(f"bucket policy {label} would allow this, but Block Public Access (RestrictPublicBuckets) ignores public policies")
            continue
        if is_public_statement(stmt) and pab.get("RestrictPublicBuckets") and principal.get("account") != state.get("account_id"):
            reasons.append(f"bucket policy {label} is public and RestrictPublicBuckets limits it to this account")
            continue
        allow_hit = True
        reasons.append(f"bucket policy {label} allows {action} on {resource}")
    if allow_hit:
        return {"allowed": True, "decision": "allowed", "reasons": reasons}
    if not reasons:
        reasons.append("no bucket policy statement allows this principal, action and resource" if doc else "the bucket has no bucket policy")
    return {"allowed": False, "decision": "implicitDeny", "reasons": reasons}


# ── ALB target health ────────────────────────────────────────────────────────


def target_health(state: dict, tg: dict, target: dict) -> dict:
    inst = instance(state, target.get("id") or "")
    if not inst:
        return {"state": "unused", "reason": "Target.NotRegistered", "description": "Target is not a known instance"}
    if inst.get("state") != "running":
        return {"state": "unhealthy", "reason": "Target.InvalidState", "description": f"Target is in the {inst.get('state')} state"}
    port = int(target.get("port") or tg.get("port") or 80)
    dst = endpoint_of(state, inst["id"])
    lb = next((x for x in state.get("loadBalancers") or [] if tg.get("id") in (x.get("targetGroups") or [])), None)
    if not lb:
        return {"state": "unused", "reason": "Target.NotInUse", "description": "Target group is not used by any load balancer"}
    src = endpoint_of(state, lb["id"])
    res = connect(state, src, dst, int(tg.get("healthCheckPort") or port) if str(tg.get("healthCheckPort") or "traffic-port") != "traffic-port" else port)
    if not res["ok"]:
        return {"state": "unhealthy", "reason": "Target.Timeout", "description": "Request timed out"}
    listeners = ((inst.get("guest") or {}).get("http") or {})
    paths = listeners.get(str(port if str(tg.get("healthCheckPort") or "traffic-port") == "traffic-port" else tg["healthCheckPort"]))
    if paths is None:
        return {"state": "unhealthy", "reason": "Target.FailedHealthChecks", "description": "Health checks failed (connection refused)"}
    path = tg.get("healthCheckPath") or "/"
    code = int(paths.get(path, 404))
    wanted = str(tg.get("matcher") or "200")
    ok_codes = set()
    for part in wanted.split(","):
        if "-" in part:
            lo, hi = part.split("-", 1)
            ok_codes.update(range(int(lo), int(hi) + 1))
        elif part.strip().isdigit():
            ok_codes.add(int(part))
    if code not in ok_codes:
        return {"state": "unhealthy", "reason": "Target.ResponseCodeMismatch",
                "description": f"Health checks failed with these codes: [{code}]"}
    return {"state": "healthy", "reason": "", "description": ""}


# ── CloudWatch ───────────────────────────────────────────────────────────────


def metric_value(state: dict, namespace: str, metric: str, dims: dict) -> float | None:
    """Current value of a metric for a dimension set, or None when no resource publishes it."""
    if namespace == "AWS/EC2":
        inst = next((i for i in state.get("instances") or [] if i.get("id") == (dims or {}).get("InstanceId")), None)
        if not inst or inst.get("state") != "running":
            return None
        if metric == "StatusCheckFailed_System":
            return 1.0 if inst.get("impairment") == "system" else 0.0
        if metric == "StatusCheckFailed_Instance":
            return 1.0 if inst.get("impairment") == "instance" else 0.0
        if metric == "StatusCheckFailed":
            return 1.0 if inst.get("impairment") else 0.0
        if metric == "CPUUtilization":
            return float((inst.get("guest") or {}).get("cpu", 12.0))
    return None


def alarm_breaches(alarm: dict, value: float) -> bool:
    thr = float(alarm.get("thresholdValue", 0))
    op = alarm.get("comparison") or "GreaterThanOrEqualToThreshold"
    return {"GreaterThanThreshold": value > thr, "GreaterThanOrEqualToThreshold": value >= thr,
            "LessThanThreshold": value < thr, "LessThanOrEqualToThreshold": value <= thr}.get(op, False)


def alarm_state(state: dict, alarm: dict) -> str:
    if "thresholdValue" not in alarm:
        return alarm.get("state") or "OK"
    val = metric_value(state, alarm.get("namespace") or "", alarm.get("metric") or "", alarm.get("dimensions") or {})
    if val is None:
        return "OK" if alarm.get("treatMissingData") == "notBreaching" else "INSUFFICIENT_DATA"
    return "ALARM" if alarm_breaches(alarm, val) else "OK"


def alarm_can_fire(alarm: dict) -> bool:
    """A StatusCheckFailed metric is 0 or 1; a threshold the metric can never cross means the alarm cannot fire."""
    if (alarm.get("metric") or "").startswith("StatusCheckFailed"):
        return alarm_breaches(alarm, 1.0) and not alarm_breaches(alarm, 0.0)
    return True


# ── Lambda ───────────────────────────────────────────────────────────────────


def lambda_duration_ms(fn: dict) -> int:
    sim = fn.get("sim") or {}
    mem = max(128, int(fn.get("memory") or 128))
    return int(float(sim.get("cpuSeconds", 0.5)) * 1000 * max(1.0, LAMBDA_MB_PER_VCPU / mem))


def role_trusts(state: dict, role_name: str, service: str) -> bool:
    rl = role(state, role_name)
    if not rl:
        return False
    trust = rl.get("trust_policy")
    if isinstance(trust, dict):
        for stmt in _as_list(trust.get("Statement")):
            if stmt.get("Effect") != "Allow":
                continue
            if "sts:AssumeRole" not in [str(a) for a in _as_list(stmt.get("Action"))] and "sts:*" not in _as_list(stmt.get("Action")):
                continue
            if service in [str(s) for s in _as_list((stmt.get("Principal") or {}).get("Service"))]:
                return True
        return False
    return rl.get("trustedEntity") == service


def lambda_simulate(state: dict, fn: dict) -> dict:
    sim = fn.get("sim") or {}
    role_name = (fn.get("role") or "").split("/")[-1]
    if not role(state, role_name):
        return {"status": "error", "errorType": "InvalidParameterValueException",
                "message": f"The role defined for the function does not exist ({role_name or 'none'})"}
    if not role_trusts(state, role_name, "lambda.amazonaws.com"):
        return {"status": "error", "errorType": "AccessDeniedException",
                "message": f"The role defined for the function cannot be assumed by Lambda ({role_name} does not trust lambda.amazonaws.com)"}
    for need in sim.get("requires") or []:
        res = iam_decide(state, role_name, need["action"], need["resource"])
        if not res["allowed"]:
            kind = "explicit deny" if res["decision"] == "explicitDeny" else "no identity-based policy allows it"
            return {"status": "error", "errorType": "ClientError",
                    "message": f"AccessDenied: {role_name} is not authorized to perform {need['action']} on {need['resource']} ({kind})"}
    handlers = sim.get("handlers")
    if handlers and (fn.get("handler") or "") not in handlers:
        mod = str(fn.get("handler") or "").split(".")[0]
        return {"status": "error", "errorType": "Runtime.HandlerNotFound",
                "message": f"Handler '{fn.get('handler')}' missing on module '{mod}': the deployment package defines {', '.join(handlers)}"}
    if sim.get("memoryMb") and int(fn.get("memory") or 128) < int(sim["memoryMb"]):
        return {"status": "error", "errorType": "Runtime.OutOfMemory",
                "message": f"Runtime exited with error: signal: killed (Max Memory Used: {int(fn.get('memory') or 128)} MB; the workload needs about {sim['memoryMb']} MB)"}
    vpc = fn.get("vpcConfig") or {}
    if sim.get("callsHost") and vpc.get("subnetIds"):
        host = sim["callsHost"]
        src = {"kind": "function", "subnet": vpc["subnetIds"][0], "sgs": list(vpc.get("securityGroupIds") or []), "obj": {}}
        r = egress(state, src, HOSTS[host], int(sim.get("callsPort", 443)))
        if not r["ok"]:
            return {"status": "error", "errorType": "Sandbox.Timedout",
                    "message": f"Task timed out calling {host}: {r['why']} (a function in a VPC has no internet access by itself)",
                    "durationMs": int(fn.get("timeout") or 3) * 1000}
    duration = lambda_duration_ms(fn)
    timeout_ms = int(fn.get("timeout") or 3) * 1000
    if duration > timeout_ms:
        return {"status": "error", "errorType": "Sandbox.Timedout",
                "message": f"Task timed out after {timeout_ms / 1000:.2f} seconds", "durationMs": timeout_ms}
    return {"status": "ok", "statusCode": 200, "durationMs": duration, "message": "export written"}


# ── guest commands over SSM Run Command ──────────────────────────────────────

S3_IP = "52.216.10.10"
HOSTS = {"api.partner.example": "203.0.113.80", "repo.vendor.example": "198.51.100.20",
         "s3.us-east-1.amazonaws.com": S3_IP}


def _disk_size(state: dict, guest_disk: dict, inst_id: str) -> float | None:
    vol = find(state.get("volumes"), "id", guest_disk.get("volume"))
    if not vol or vol.get("attachedTo") != inst_id or vol.get("state") != "in-use":
        return None
    return float(vol.get("size") or 0)


def _fmt_gb(v: float) -> str:
    return f"{int(v)}G" if abs(v - int(v)) < 0.05 else f"{v:.1f}G"


def _lsblk(state: dict, inst: dict) -> str:
    rows = ["NAME          MAJ:MIN RM SIZE RO TYPE MOUNTPOINT"]
    n = 0
    for dname, d in (inst.get("guest") or {}).get("disks", {}).items():
        size = _disk_size(state, d, inst["id"])
        if size is None:
            continue
        rows.append(f"{dname:<13} 259:{n}    0 {_fmt_gb(size):>4}  0 disk")
        for p in d.get("partitions", []):
            rows.append(f"└─{p['name']:<11} 259:{n + 1}    0 {_fmt_gb(p['size_gb']):>4}  0 part {p.get('mount', '')}")
        n += 2
    return "\n".join(rows)


def _df(state: dict, inst: dict, with_type: bool) -> str:
    head = "Filesystem      " + ("Type " if with_type else "") + "Size  Used Avail Use% Mounted on"
    rows = [head]
    for d in (inst.get("guest") or {}).get("disks", {}).values():
        if _disk_size(state, d, inst["id"]) is None:
            continue
        for p in d.get("partitions", []):
            size = float(p.get("fs_size_gb", p["size_gb"]))
            used = float(p.get("used_gb", 0))
            pct = int(round(100 * used / size)) if size else 0
            rows.append(f"/dev/{p['name']:<10} " + (f"{p.get('fs', 'xfs'):<4} " if with_type else "")
                        + f"{_fmt_gb(size):>4} {_fmt_gb(used):>5} {_fmt_gb(max(size - used, 0)):>5} {pct:>3}% {p.get('mount', '')}")
    return "\n".join(rows)


def _find_part(inst: dict, dev: str):
    dev = dev.replace("/dev/", "")
    for dname, d in (inst.get("guest") or {}).get("disks", {}).items():
        for p in d.get("partitions", []):
            if p["name"] == dev:
                return dname, d, p
    return None, None, None


def guest_exec(state: dict, inst: dict, cmdline: str) -> tuple[str, int]:
    """Run one supported command inside the instance. Returns (stdout+stderr, exit code)."""
    parts = cmdline.strip().split()
    while parts and parts[0] == "sudo":
        parts = parts[1:]
    if not parts:
        return "", 0
    cmd, args = parts[0], parts[1:]
    if cmd == "hostname":
        return (inst.get("name") or inst["id"]) + "\n", 0
    if cmd == "lsblk":
        return _lsblk(state, inst) + "\n", 0
    if cmd == "df":
        return _df(state, inst, "-hT" in args or "-T" in args) + "\n", 0
    if cmd == "growpart":
        if len(args) != 2 or not args[1].isdigit():
            return "Usage: growpart disk partition-number\n", 2
        dname = args[0].replace("/dev/", "")
        d = (inst.get("guest") or {}).get("disks", {}).get(dname)
        if d is None or _disk_size(state, d, inst["id"]) is None:
            return f"growpart: {args[0]}: No such file or directory\n", 2
        part = next((p for p in d["partitions"] if p["name"].endswith(args[1])), None)
        if part is None:
            return f"FAILED: partition {args[1]} does not exist on {args[0]}\n", 2
        disk = _disk_size(state, d, inst["id"])
        if part["size_gb"] >= disk - 0.01:
            return f"NOCHANGE: partition {args[1]} could not be grown\n", 1
        old = part["size_gb"]
        part["size_gb"] = disk
        return f"CHANGED: partition={args[1]} start=2048 old: size={int(old * 2097152)} end={int(old * 2097152 + 2048)} new: size={int(disk * 2097152)} end={int(disk * 2097152 + 2048)}\n", 0
    if cmd == "xfs_growfs":
        target = next((a for a in args if a.startswith("/")), "")
        for d in (inst.get("guest") or {}).get("disks", {}).values():
            for p in d.get("partitions", []):
                if p.get("mount") == target:
                    if p.get("fs") != "xfs":
                        return f"xfs_growfs: {target} is not a mounted XFS filesystem\n", 1
                    old = float(p.get("fs_size_gb", p["size_gb"]))
                    if old >= p["size_gb"] - 0.01:
                        return f"data blocks changed from {int(old * 262144)} to {int(old * 262144)}\n", 0
                    p["fs_size_gb"] = p["size_gb"]
                    return (f"meta-data=/dev/{p['name']} isize=512 agcount=4\ndata blocks changed from {int(old * 262144)} "
                            f"to {int(p['size_gb'] * 262144)}\n"), 0
        return f"xfs_growfs: {target or '(none)'} is not a mounted XFS filesystem\n", 1
    if cmd == "resize2fs":
        dev = next((a for a in args if a.startswith("/dev/")), "")
        _, _, p = _find_part(inst, dev)
        if p is None:
            return f"resize2fs: No such file or directory while trying to open {dev}\n", 1
        if p.get("fs") != "ext4":
            return f"resize2fs: Bad magic number in super-block while trying to open {dev}\nCouldn't find valid filesystem superblock.\n", 1
        old = float(p.get("fs_size_gb", p["size_gb"]))
        if old >= p["size_gb"] - 0.01:
            return f"The filesystem is already {int(old * 262144)} (4k) blocks long.  Nothing to do!\n", 0
        p["fs_size_gb"] = p["size_gb"]
        return f"Resizing the filesystem on {dev} to {int(p['size_gb'] * 262144)} (4k) blocks.\n", 0
    if cmd in ("nc", "ncat") or cmd == "pg_isready" or cmd == "curl":
        return _net_command(state, inst, cmd, args)
    return f"bash: {cmd}: command not found\n", 127


def _resolve(state: dict, name: str) -> str:
    if name == "localhost":
        return "127.0.0.1"
    if _ip(name):
        return name
    if name in HOSTS:
        return HOSTS[name]
    for db in ((state.get("genericResources") or {}).get("rds") or {}).get("databases") or []:
        if str(db.get("endpoint") or "").split(":")[0] == name:
            return db.get("privateIp") or ""
    for lb in state.get("loadBalancers") or []:
        if lb.get("dnsName") == name:
            return lb.get("privateIp") or ""
    return ""


def _net_command(state: dict, inst: dict, cmd: str, args: list[str]) -> tuple[str, int]:
    src = endpoint_of(state, inst["id"])
    if cmd == "curl":
        url = next((a for a in args if "://" in a), "")
        m = re.match(r"^(https?)://([^/:]+)(?::(\d+))?(/.*)?$", url)
        if not m:
            return "curl: (3) URL rejected: Bad hostname\n", 3
        scheme, host, port, path = m.group(1), m.group(2), int(m.group(3) or (443 if m.group(1) == "https" else 80)), m.group(4) or "/"
        ip = _resolve(state, host)
        if not ip:
            return f"curl: (6) Could not resolve host: {host}\n", 6
        loopback = ip in ("127.0.0.1", inst.get("privateIp"))
        dst = src if loopback else next((endpoint_of(state, x["id"]) for x in state.get("instances") or [] if x.get("privateIp") == ip), None)
        if loopback:
            res = {"ok": True}
        elif dst:
            res = connect(state, src, dst, port)
        else:
            res = egress(state, src, ip, port)
        if not res["ok"]:
            return "curl: (28) Connection timed out after 5001 milliseconds\n", 28
        if dst:
            listeners = (dst["obj"].get("guest") or {}).get("http") or {}
            if str(port) not in listeners:
                return f"curl: (7) Failed to connect to {host} port {port}: Connection refused\n", 7
            code = int(listeners[str(port)].get(path, 404))
        else:
            code = 200
        return (f"HTTP/1.1 {code} {'OK' if code == 200 else 'Error'}\n" if "-I" in " ".join(args) or "-sI" in args else f"{code}\n"), 0
    # nc / pg_isready
    if cmd == "pg_isready":
        host = next((args[i + 1] for i, a in enumerate(args) if a in ("-h", "--host") and i + 1 < len(args)), "")
        port = next((int(args[i + 1]) for i, a in enumerate(args) if a in ("-p", "--port") and i + 1 < len(args)), 5432)
    else:
        pos = [a for a in args if not a.startswith("-")]
        if len(pos) < 2 or not pos[1].isdigit():
            return "Ncat: usage: nc [-zv] host port\n", 2
        host, port = pos[0], int(pos[1])
    ip = _resolve(state, host)
    if not ip:
        return f"Ncat: Could not resolve hostname \"{host}\": Name or service not known.\n", 1
    dst = next((endpoint_of(state, x["id"]) for x in state.get("instances") or [] if x.get("privateIp") == ip), None)
    if dst is None:
        for db in ((state.get("genericResources") or {}).get("rds") or {}).get("databases") or []:
            if db.get("privateIp") == ip:
                dst = endpoint_of(state, db["id"])
    if dst is None:
        res = egress(state, src, ip, port)
    else:
        res = connect(state, src, dst, port)
    if not res["ok"]:
        if cmd == "pg_isready":
            return f"{host}:{port} - no response\n", 2
        return f"Ncat: Connection timed out.\n", 1
    if cmd == "pg_isready":
        return f"{host}:{port} - accepting connections\n", 0
    return f"Ncat: Connected to {ip}:{port}.\n", 0
