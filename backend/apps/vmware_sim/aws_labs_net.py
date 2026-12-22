"""Graded AWS network labs: NACL vs security group, NAT egress, private RDS reachability, ALB target health."""

from __future__ import annotations

from . import aws_labs as L
from . import aws_labs_model as m
from .aws_labs import register, rule

# ═══ 1. aws-nacl-blocks-https ════════════════════════════════════════════════
WEB = "i-0e1a5c7d9b3f20401"
WEB_SG = "sg-0e1a5c7d9b3f20411"
WEB_ACL = "acl-0f2e4d6c8b0a10101"
OFFICE_HOST = "198.51.100.25"


def _setup_nacl(state: dict) -> None:
    L.fresh_world(state)
    L.add_volume(state, "vol-0e1a5c7d9b3f20421", 8, attached=WEB, device="/dev/xvda")
    L.add_sg(state, WEB_SG, "web-sg", "Public web tier", [
        rule("TCP", 22, L.OFFICE_CIDR, "SSH from the office"), rule("TCP", 80, "0.0.0.0/0", "HTTP"), rule("TCP", 443, "0.0.0.0/0", "HTTPS")])
    L.add_instance(state, WEB, "web-prod-01", sgs=[WEB_SG], ip="172.31.14.52", public="54.210.123.45",
                   root_vol="vol-0e1a5c7d9b3f20421", tags={"Environment": "production"})
    state["elasticIps"].append({"allocationId": "eipalloc-0e1a5c7d9b3f20431", "region": L.REGION, "publicIp": "54.210.123.45",
                                "associationId": "eipassoc-0e1a5c7d9b3f20432", "instanceId": WEB, "domain": "vpc"})

    def allow(n, proto, lo, hi, cidr, action="allow"):
        return {"rule": n, "protocol": proto, "action": action, "cidr": cidr, "from": lo, "to": hi}
    state["networkAcls"].append({
        "id": WEB_ACL, "region": L.REGION, "vpcId": L.VPC, "default": False, "name": "web-tier-hardened", "associations": [],
        "inbound": [allow(90, "6", 443, 443, "0.0.0.0/0", "deny"), allow(100, "6", 80, 80, "0.0.0.0/0"),
                    allow(110, "6", 443, 443, "0.0.0.0/0"), allow(120, "6", 22, 22, "10.0.0.0/8"),
                    allow(32767, "-1", 0, 65535, "0.0.0.0/0", "deny")],
        "outbound": [allow(100, "6", 1024, 65535, "0.0.0.0/0"), allow(110, "6", 80, 443, "0.0.0.0/0"),
                     allow(32767, "-1", 0, 65535, "0.0.0.0/0", "deny")]})
    L.move_subnet_nacl(state, L.SUBNET_A, WEB_ACL)
    state["_orig_web_sg"] = sorted(map(list, L.sg_rules_exact(state, WEB_SG)), key=str)


def _nacl_diag(s):
    ok = any(a.get("destination") in (WEB, "web-prod-01") and int(a.get("port", 0)) == 443 for a in s.get("reach_analyses") or [])
    return ok, "no Reachability Analyzer analysis of the path from the internet to web-prod-01 on TCP 443 has been run yet"


def _nacl_https(s):
    r = L.internet_to(s, WEB, 443)
    return r["ok"], "HTTPS (TCP 443) from the internet to web-prod-01 still does not get through"


def _nacl_final(s):
    ok, why = _nacl_https(s)
    if not ok:
        return False, "HTTPS from the internet to web-prod-01 still does not get through"
    office = m.connect(s, {"kind": "internet", "ip": OFFICE_HOST}, m.endpoint_of(s, WEB), 22)
    if not office["ok"]:
        return False, "the office (198.51.100.0/24) still cannot SSH to web-prod-01"
    world = m.connect(s, {"kind": "internet", "ip": L.WORLD_IP}, m.endpoint_of(s, WEB), 22)
    if world["ok"]:
        return False, "SSH is now reachable from the whole internet; the hardening intent was office-only"
    return True, ""


def _nacl_c_sg(s):
    now = sorted(map(list, L.sg_rules_exact(s, WEB_SG)), key=str)
    return now == s.get("_orig_web_sg"), "web-sg was changed: the fault is in the network ACL, the security group was already correct"


def _nacl_c_assoc(s):
    acl = m.nacl_for(s, L.SUBNET_A) or {}
    return acl.get("id") == WEB_ACL, "the web subnet was moved off its hardened ACL (re-associating the open default ACL removes the hardening)"


def _nacl_c_open(s):
    acl = next((a for a in s.get("networkAcls") or [] if a.get("id") == WEB_ACL), {})
    bad = [r for r in acl.get("inbound") or [] if r.get("action") == "allow" and str(r.get("protocol")) in ("-1", "all") and r.get("cidr") == "0.0.0.0/0"]
    return not bad, "an allow-all inbound rule was added to the hardened ACL"


register("aws-nacl-blocks-https", title="NACL hardening broke HTTPS and office SSH",
         ticket="After the security hardening change, customers time out on https://www and the office cannot SSH to web-prod-01. "
                "The security group looks right. Find the layer that blocks the traffic and fix it without opening the server to the world.",
         setup=_setup_nacl,
         tasks=[("diagnose", "Run a Reachability Analyzer analysis from the internet to web-prod-01 on TCP 443.",
                 "VPC > Reachability Analyzer: source Internet, destination web-prod-01, port 443. The explanation names the blocking component.", _nacl_diag),
                ("https", "Make web-prod-01 reachable from the internet on HTTPS (TCP 443).",
                 "Network ACL rules are evaluated lowest number first and the first match wins. A deny at rule 90 shadows the allow at rule 110.", _nacl_https),
                ("ssh-office", "Let the office (198.51.100.0/24) SSH in again while the rest of the internet stays blocked.",
                 "The ACL allows SSH only from 10.0.0.0/8. Add one allow for the office range; do not use 0.0.0.0/0.", _nacl_final)],
         constraints=[_nacl_c_sg, _nacl_c_assoc, _nacl_c_open],
         limitations=["Single VPC, one subnet, IPv4 TCP only; the Reachability Analyzer is a simplified path model, not the AWS service.",
                      "Return traffic is checked against ephemeral port 49152; real clients use 32768-65535 or 49152-65535 depending on the OS."])


# ═══ 2. aws-vpc-nat-egress ═══════════════════════════════════════════════════
PRIV_SUBNET = "subnet-0c3d5e7f9a1b20701"
PRIV_RTB = "rtb-0c3d5e7f9a1b20702"
BAD_NAT = "nat-0b2c4d6e8f0a20703"
BATCH = "i-0a8b0c2d4e6f20705"
BATCH_SG = "sg-0a8b0c2d4e6f20706"
PARTNER_IP = "203.0.113.80"


def _setup_nat(state: dict) -> None:
    L.fresh_world(state)
    state["subnets"].append({"id": PRIV_SUBNET, "region": L.REGION, "vpcId": L.VPC, "cidr": "172.31.48.0/20", "az": "us-east-1a",
                             "availableIps": 4091, "mapPublicIp": False, "isDefault": False, "name": "private-app"})
    state["routeTables"].append({"id": PRIV_RTB, "region": L.REGION, "vpcId": L.VPC, "main": False, "name": "private-app-rt",
                                 "associations": [PRIV_SUBNET], "routes": [{"dest": "172.31.0.0/16", "target": "local"}]})
    L.add_role(state, "batch-worker-ssm-role", "ec2.amazonaws.com", ["AmazonSSMManagedInstanceCore"])
    L.add_volume(state, "vol-0a8b0c2d4e6f20707", 8, attached=BATCH, device="/dev/xvda")
    L.add_sg(state, BATCH_SG, "batch-sg", "Batch workers: outbound HTTPS only", [], [rule("TCP", 443, "0.0.0.0/0", "HTTPS out", "sgr-out-443")])
    L.add_instance(state, BATCH, "batch-worker-01", subnet=PRIV_SUBNET, sgs=[BATCH_SG], ip="172.31.50.10", role="batch-worker-ssm-role",
                   root_vol="vol-0a8b0c2d4e6f20707", tags={"Environment": "production", "Role": "batch"})
    state["elasticIps"].append({"allocationId": "eipalloc-0b2c4d6e8f0a20704", "region": L.REGION, "publicIp": "54.210.200.10",
                                "associationId": "eipassoc-0b2c4d6e8f0a20708", "instanceId": None, "domain": "vpc"})
    state["natGateways"].append({"id": BAD_NAT, "region": L.REGION, "subnetId": PRIV_SUBNET, "vpcId": L.VPC,
                                 "allocationId": "eipalloc-0b2c4d6e8f0a20704", "publicIp": "54.210.200.10", "state": "available",
                                 "name": "nat-batch"})


def _public_nats(s):
    return [n for n in s.get("natGateways") or [] if n.get("state") == "available" and m.has_igw_default_route(s, n.get("subnetId") or "")
            and (n.get("allocationId") or n.get("publicIp"))]


def _nat_cleanup(s):
    bad = [n["id"] for n in s.get("natGateways") or [] if not m.has_igw_default_route(s, n.get("subnetId") or "")]
    return not bad, f"{', '.join(bad)} sits in a subnet with no route to an internet gateway; an idle NAT gateway still bills every hour"


def _nat_new(s):
    return bool(_public_nats(s)), "no available NAT gateway with an Elastic IP exists in a public subnet (a NAT gateway cannot be moved; create a new one)"


def _nat_route(s):
    route, rt = m.route_lookup(s, PRIV_SUBNET, PARTNER_IP)
    tgt = (route or {}).get("target") or ""
    if not tgt.startswith("nat-"):
        return False, "the private route table has no 0.0.0.0/0 route to a NAT gateway"
    if tgt not in {n["id"] for n in _public_nats(s)}:
        return False, f"the default route points at {tgt}, which is not a working NAT gateway in a public subnet"
    return True, ""


def _nat_private(s):
    b = L.inst(s, BATCH)
    has_eip = any(e.get("instanceId") == BATCH for e in s.get("elasticIps") or [])
    return (b.get("subnetId") == PRIV_SUBNET and not b.get("publicIp") and not has_eip
            and not m.has_igw_default_route(s, PRIV_SUBNET)), "batch-worker-01 must stay private: no public IP or Elastic IP, and no internet gateway route on its subnet"


def _nat_egress(s):
    ok, why = _nat_private(s)
    if not ok:
        return False, why
    r = m.egress(s, m.endpoint_of(s, BATCH), PARTNER_IP, 443)
    return r["ok"], r["why"]


register("aws-vpc-nat-egress", title="Private workers cannot reach the internet",
         ticket="batch-worker-01 sits in the private-app subnet and every call to api.partner.example times out. The team created a NAT "
                "gateway last week and assumed that was enough. Restore outbound HTTPS without giving the worker a public address.",
         setup=_setup_nat,
         tasks=[("remove-bad-nat", "Delete the NAT gateway that sits in a subnet with no internet route.",
                 "A NAT gateway must live in a PUBLIC subnet (one whose route table sends 0.0.0.0/0 to the internet gateway).", _nat_cleanup),
                ("new-nat", "Create a NAT gateway with an Elastic IP in a public subnet.",
                 "VPC > NAT gateways > Create. Pick subnet-...10001 (public) and allocate an Elastic IP.", _nat_new),
                ("route", "Point the private route table's default route (0.0.0.0/0) at that NAT gateway.",
                 "VPC > Route tables > rtb private-app-rt > Routes: destination 0.0.0.0/0, target the NAT gateway.", _nat_route),
                ("egress", "Confirm batch-worker-01 reaches api.partner.example:443 while staying private.",
                 "Run the Reachability Analyzer from batch-worker-01 to the internet on 443; or use Run command: curl -sI https://api.partner.example", _nat_egress)],
         constraints=[lambda s: _nat_private(s)],
         limitations=["The NAT gateway is created in the 'available' state at once; real NAT gateways take about a minute to become available.",
                      "Single AZ; a production design would use one NAT gateway per AZ.",
                      "SSM Run Command is assumed to work through VPC endpoints so you can test from the private instance."])


# ═══ 3. aws-rds-private-unreachable ══════════════════════════════════════════
APP = "i-0b9c1d3e5f7a20801"
APP_SG = "sg-0b9c1d3e5f7a20802"
DB_SG = "sg-0b9c1d3e5f7a20803"
BASTION_SG = "sg-0b9c1d3e5f7a20804"
DB_ID = "db-0b9c1d3e5f7a20805"
DB_HOST = "orders-db.c9akciq32xze.us-east-1.rds.amazonaws.com"


def _db(s):
    return m.rds(s, "orders-db") or {}


def _setup_rds(state: dict) -> None:
    L.fresh_world(state)
    L.add_role(state, "orders-api-ssm-role", "ec2.amazonaws.com", ["AmazonSSMManagedInstanceCore"])
    L.add_volume(state, "vol-0b9c1d3e5f7a20806", 8, attached=APP, device="/dev/xvda")
    L.add_sg(state, APP_SG, "app-sg", "Orders API servers", [rule("TCP", 443, "0.0.0.0/0", "HTTPS")])
    L.add_sg(state, BASTION_SG, "ops-bastion-sg", "Ops bastion", [rule("TCP", 22, L.OFFICE_CIDR, "SSH from the office")])
    L.add_sg(state, DB_SG, "orders-db-sg", "Orders database", [
        rule("TCP", 5432, BASTION_SG, "psql from the bastion", "sgr-db-bastion"), rule("TCP", 5432, "10.0.9.0/24", "old VPC app subnet", "sgr-db-stale")])
    L.add_instance(state, APP, "orders-api-01", sgs=[APP_SG], ip="172.31.9.21", public="54.210.77.31", role="orders-api-ssm-role",
                   root_vol="vol-0b9c1d3e5f7a20806", tags={"Environment": "production"})
    state["genericResources"]["rds"]["databases"].append({
        "id": DB_ID, "region": L.REGION, "name": "orders-db", "created": L.NOW, "tags": {"Environment": "production"},
        "engine": "PostgreSQL 15.4", "class": "db.t3.micro", "storage": 20, "multiAz": False, "status": "available",
        "endpoint": f"{DB_HOST}:5432", "privateIp": "172.31.34.77", "subnetId": L.SUBNET_C, "dbSubnetGroup": "orders-private",
        "vpcSecurityGroups": [L.DEFAULT_SG], "publiclyAccessible": False, "vpcId": L.VPC})


def _rds_sg(s):
    return DB_SG in (_db(s).get("vpcSecurityGroups") or []), "orders-db-sg is not attached to orders-db yet"


def _rds_allows(s):
    ok, _ = m.sg_eval(s, [DB_SG], "inbound", "tcp", 5432, "", [APP_SG])
    return ok, "the app's security group is not allowed into orders-db-sg on TCP 5432 yet"


def _rds_final(s):
    db = _db(s)
    if db.get("publiclyAccessible") or db.get("status") != "available":
        return False, "the database must stay private and available"
    r = m.connect(s, m.endpoint_of(s, APP), m.endpoint_of(s, "orders-db"), 5432)
    return r["ok"], r["why"]


def _rds_c_wide(s):
    return L.no_wide_rule(s, DB_SG, 5432)


def _rds_c_default(s):
    ok, _ = m.sg_eval(s, [L.DEFAULT_SG], "inbound", "tcp", 5432, "", [APP_SG])
    return not ok, "the default security group was opened to the app; the database should use its own dedicated group"


register("aws-rds-private-unreachable", title="App cannot reach the private RDS database",
         ticket="orders-api-01 cannot connect to orders-db (PostgreSQL, private subnets): connections time out. The DB is correctly not "
                "public. Make the app reach it using security groups, keeping the database private and the rule as narrow as possible.",
         setup=_setup_rds,
         tasks=[("db-sg", "Attach orders-db-sg to the orders-db instance (it currently uses the default group).",
                 "RDS > Databases > orders-db > Modify: VPC security groups. A DB instance is protected by the groups attached to IT, not by groups that merely exist.", _rds_sg),
                ("sg-rule", "Allow PostgreSQL (5432) into orders-db-sg from the app's security group.",
                 "Use the app-sg security group as the SOURCE (not a CIDR, never 0.0.0.0/0): instances in that group may connect.", _rds_allows),
                ("connect", "Confirm orders-api-01 reaches orders-db on 5432 and the database is still private.",
                 "Instance > Run command: pg_isready -h orders-db.c9akciq32xze.us-east-1.rds.amazonaws.com -p 5432", _rds_final)],
         constraints=[_rds_c_wide, _rds_c_default],
         limitations=["The database accepts connections as soon as the network path exists; credentials and pg_hba are not modelled.",
                      "A DB subnet group is represented by the subnet the instance is placed in."])


# ═══ 4. aws-alb-targets-unhealthy ════════════════════════════════════════════
ALB_SG = "sg-0c1d3e5f7a9b20901"
WEB_TIER_SG = "sg-0c1d3e5f7a9b20902"
SHOP1 = "i-0c1d3e5f7a9b20911"
SHOP2 = "i-0c1d3e5f7a9b20912"
TG = "tg-0c1d3e5f7a9b20921"
ALB = "elb-0c1d3e5f7a9b20941"
APP_HTTP = {"8080": {"/healthz": 200, "/api/v1/ping": 200, "/": 302, "/login": 200}}


def _setup_alb(state: dict) -> None:
    L.fresh_world(state)
    L.add_role(state, "shop-web-ssm-role", "ec2.amazonaws.com", ["AmazonSSMManagedInstanceCore"])
    L.add_sg(state, ALB_SG, "alb-sg", "Public load balancer", [rule("TCP", 80, "0.0.0.0/0", "HTTP")])
    L.add_sg(state, WEB_TIER_SG, "shop-web-sg", "Shop web tier", [
        rule("TCP", 22, L.OFFICE_CIDR, "SSH from the office"), rule("TCP", 80, ALB_SG, "HTTP from the ALB (legacy port)", "sgr-web-80")])
    L.add_volume(state, "vol-0c1d3e5f7a9b20931", 8, attached=SHOP1, device="/dev/xvda")
    L.add_volume(state, "vol-0c1d3e5f7a9b20932", 8, az="us-east-1b", attached=SHOP2, device="/dev/xvda")
    L.add_instance(state, SHOP1, "shop-web-01", subnet=L.SUBNET_A, sgs=[WEB_TIER_SG], ip="172.31.9.21", root_vol="vol-0c1d3e5f7a9b20931", role="shop-web-ssm-role",
                   guest={"http": APP_HTTP}, tags={"Environment": "production", "App": "shop"})
    L.add_instance(state, SHOP2, "shop-web-02", subnet=L.SUBNET_B, sgs=[WEB_TIER_SG], ip="172.31.20.22", root_vol="vol-0c1d3e5f7a9b20932", role="shop-web-ssm-role",
                   guest={"http": APP_HTTP}, tags={"Environment": "production", "App": "shop"})
    state["loadBalancers"].append({
        "id": ALB, "name": "shop-alb", "type": "application", "scheme": "internet-facing", "state": "active",
        "dnsName": "shop-alb-1234567890.us-east-1.elb.amazonaws.com", "vpcId": L.VPC, "region": L.REGION, "targetGroups": [TG],
        "securityGroups": [ALB_SG], "subnets": [L.SUBNET_A, L.SUBNET_B], "privateIp": "172.31.9.200", "created": L.NOW})
    state["targetGroups"].append({
        "id": TG, "name": "shop-tg", "protocol": "HTTP", "port": 8080, "vpcId": L.VPC, "targetType": "instance", "region": L.REGION,
        "healthCheckPath": "/health", "healthCheckPort": "traffic-port", "matcher": "200", "created": L.NOW,
        "targets": [{"id": SHOP1, "port": 8080, "health": "unhealthy"}, {"id": SHOP2, "port": 80, "health": "unhealthy"}]})


def _tg(s):
    return next((t for t in s.get("targetGroups") or [] if t.get("id") == TG), {})


def _alb_sg(s):
    ok, _ = m.sg_eval(s, [WEB_TIER_SG], "inbound", "tcp", 8080, "", [ALB_SG])
    return ok, "the load balancer still cannot reach the web servers on TCP 8080"


def _matcher_is_2xx(tg: dict) -> bool:
    """The success codes may be 200 or a 2xx range; anything wider is hiding a failure."""
    codes = str(tg.get("matcher") or "200")
    return all(p.strip().startswith("2") for p in codes.replace("-", ",").split(",") if p.strip())


def _alb_path(s):
    t = _tg(s)
    served = APP_HTTP["8080"]
    path = t.get("healthCheckPath") or "/"
    code = served.get(path, 404)
    return (code == 200 and _matcher_is_2xx(t)), "the target group health check does not yet request a path the app answers with 200"


def _alb_final(s):
    t = _tg(s)
    targets = t.get("targets") or []
    if len(targets) < 2:
        return False, "both web servers must stay registered in the target group"
    bad = []
    for tg in targets:
        h = m.target_health(s, t, tg)
        if h["state"] != "healthy":
            bad.append(f"{(L.inst(s, tg['id']).get('name') or tg['id'])}: {h['reason'] or h['state']}")
    return not bad, "; ".join(bad)


def _alb_c_wide(s):
    return L.no_wide_rule(s, WEB_TIER_SG, 8080, max_prefix_ok=16)


def _alb_c_matcher(s):
    return _matcher_is_2xx(_tg(s)), "the success codes were widened to hide the failure; the health check should expect a 2xx from a real health endpoint"


register("aws-alb-targets-unhealthy", title="Every ALB target is unhealthy and the shop returns 503",
         ticket="shop-alb returns 503 because both targets in shop-tg are unhealthy. The servers are up and the app runs. Work out why "
                "the health checks fail and fix the causes at the right layer, without widening access or weakening the check.",
         setup=_setup_alb,
         tasks=[("sg", "Let the load balancer reach the app port: allow TCP 8080 into shop-web-sg from alb-sg.",
                 "Target health says Target.Timeout while the SG blocks the health check. Use the ALB's security group as the source.", _alb_sg),
                ("health-path", "Point the target group's health check at a path the app answers with 200.",
                 "After the network works, the reason changes to Target.ResponseCodeMismatch. Test candidate paths with Run command: curl -sI http://localhost:8080/healthz (run it on shop-web-01)", _alb_path),
                ("healthy", "Get every registered target healthy (two targets).",
                 "One target is registered on port 80 but the app listens on 8080: deregister it and register it again on 8080.", _alb_final)],
         constraints=[_alb_c_wide, _alb_c_matcher],
         limitations=["Target health is recomputed from the model on every read; real ALBs need several consecutive checks to flip state.",
                      "The ALB is represented by one node in its first subnet and one security group; listeners and rules are not modelled."])
