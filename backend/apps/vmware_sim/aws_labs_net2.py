"""Graded AWS network labs, set 2: security-group tiers, internet gateway plumbing, stateless NACL return traffic,
subnet/route-table association, S3 gateway endpoints, bastion-only SSH and locked-down egress.

Every predicate is evaluated through `aws_labs_model` (route tables, gateways, NACLs, security groups), never a flag.
"""

from __future__ import annotations

from . import aws_labs as L
from . import aws_labs_model as m
from .aws_labs import register, rule


def _subnet(state: dict, sid: str, cidr: str, az: str, name: str, public: bool = False) -> None:
    state["subnets"].append({"id": sid, "region": L.REGION, "vpcId": L.VPC, "cidr": cidr, "az": az, "availableIps": 4091,
                             "mapPublicIp": public, "isDefault": False, "name": name})


def _rtb(state: dict, rid: str, name: str, subnets: list[str], routes: list[dict] | None = None) -> dict:
    row = {"id": rid, "region": L.REGION, "vpcId": L.VPC, "main": False, "name": name, "associations": list(subnets),
           "routes": [{"dest": "172.31.0.0/16", "target": "local"}, *(routes or [])]}
    for other in state["routeTables"]:
        other["associations"] = [x for x in other.get("associations") or [] if x not in subnets]
    state["routeTables"].append(row)
    return row


def _private_main(state: dict) -> None:
    """Make the main route table local-only so every subnet is private unless a lab says otherwise."""
    main = next(r for r in state["routeTables"] if r.get("main"))
    main["routes"] = [{"dest": "172.31.0.0/16", "target": "local"}]


def _vol(state: dict, vid: str, inst: str) -> None:
    L.add_volume(state, vid, 8, attached=inst, device="/dev/xvda")


# ═══ 10. aws-sg-three-tier-chain ═════════════════════════════════════════════
WEB3, APP3, DB3 = "i-0a1c3e5a7b9d30101", "i-0a1c3e5a7b9d30102", "i-0a1c3e5a7b9d30103"
WEB3_SG, APP3_SG, DB3_SG = "sg-0a1c3e5a7b9d30111", "sg-0a1c3e5a7b9d30112", "sg-0a1c3e5a7b9d30113"


def _setup_chain(state: dict) -> None:
    L.fresh_world(state)
    for iid, vid in ((WEB3, "vol-0a1c3e5a7b9d30121"), (APP3, "vol-0a1c3e5a7b9d30122"), (DB3, "vol-0a1c3e5a7b9d30123")):
        _vol(state, vid, iid)
    L.add_sg(state, WEB3_SG, "web-tier-sg", "Public web tier", [rule("TCP", 443, "0.0.0.0/0", "HTTPS")])
    L.add_sg(state, APP3_SG, "app-tier-sg", "Application tier", [rule("TCP", 8080, "172.31.99.0/24", "from the old web subnet")])
    L.add_sg(state, DB3_SG, "db-tier-sg", "Ledger database", [rule("TCP", 5432, "172.31.0.0/16", "PostgreSQL from the VPC")])
    L.add_instance(state, WEB3, "shop-web-01", sgs=[WEB3_SG], ip="172.31.3.10", public="54.210.40.10", root_vol="vol-0a1c3e5a7b9d30121")
    L.add_instance(state, APP3, "shop-app-01", sgs=[APP3_SG], ip="172.31.3.20", root_vol="vol-0a1c3e5a7b9d30122")
    L.add_instance(state, DB3, "ledger-db-01", sgs=[DB3_SG], ip="172.31.3.30", root_vol="vol-0a1c3e5a7b9d30123")


def _c(s, a, b, port):
    return m.connect(s, m.endpoint_of(s, a), m.endpoint_of(s, b), port)


def _chain_web_app(s):
    r = _c(s, WEB3, APP3, 8080)
    return r["ok"], "shop-web-01 still cannot reach shop-app-01 on TCP 8080"


def _chain_app_db(s):
    r = _c(s, APP3, DB3, 5432)
    if not r["ok"]:
        return False, "shop-app-01 can no longer reach ledger-db-01 on TCP 5432"
    wide = [x for x in (m.sg(s, DB3_SG) or {}).get("inbound") or []
            if x.get("from") <= 5432 <= x.get("to") and not str(x.get("source")).startswith("sg-")]
    return not wide, "db-tier-sg still allows 5432 from an address range: reference app-tier-sg instead so only the app tier can connect"


def _chain_final(s):
    for pred in (_chain_web_app, _chain_app_db):
        ok, why = pred(s)
        if not ok:
            return False, why
    if _c(s, WEB3, DB3, 5432)["ok"]:
        return False, "the web tier can reach the database directly: only the app tier may"
    for tgt in (APP3, DB3):
        if m.connect(s, {"kind": "internet", "ip": L.CUSTOMER_IP}, m.endpoint_of(s, tgt), 8080 if tgt == APP3 else 5432)["ok"]:
            return False, f"{tgt} became reachable from the internet"
    return True, ""


def _chain_c_web(s):
    r = m.connect(s, {"kind": "internet", "ip": L.CUSTOMER_IP}, m.endpoint_of(s, WEB3), 443)
    return r["ok"], "customers must still reach shop-web-01 on HTTPS 443"


register("aws-sg-three-tier-chain", title="Checkout fails between the web and app tiers",
         ticket="Checkout returns 502: shop-web-01 cannot reach shop-app-01 on 8080 since the app tier moved subnets. While you are in "
                "there, security review flagged that ledger-db-01 accepts PostgreSQL from the whole VPC. Fix the chain so each tier "
                "talks only to the next one.",
         setup=_setup_chain,
         tasks=[("web-app", "Let shop-web-01 reach shop-app-01 on TCP 8080.",
                 "app-tier-sg allows 8080 only from 172.31.99.0/24, the old web subnet. Source the rule from web-tier-sg instead of an address.", _chain_web_app),
                ("app-db", "Allow PostgreSQL into ledger-db-01 only from the app tier's security group.",
                 "Replace the 172.31.0.0/16 rule on db-tier-sg with one whose source is app-tier-sg (sg-0a1c3e5a7b9d30112).", _chain_app_db),
                ("tiers", "Confirm each tier reaches only the next: web cannot reach the database, nothing but web is public.",
                 "Use the Reachability Analyzer: shop-web-01 to ledger-db-01 on 5432 must be blocked.", _chain_final)],
         constraints=[_chain_c_web],
         limitations=["All three instances share one subnet and the default network ACL, so only security groups are in play.",
                      "Security groups are evaluated as allow-lists on the destination; outbound rules are left open (default)."])


# ═══ 11. aws-igw-route-missing ═══════════════════════════════════════════════
EDGE, EDGE_SG = "i-0b2d4f6b8c0e30201", "sg-0b2d4f6b8c0e30211"
PUB_RTB, NEW_IGW = "rtb-0b2d4f6b8c0e30221", "igw-0b2d4f6b8c0e30231"
DATA_SUBNET = L.SUBNET_C


def _setup_igw(state: dict) -> None:
    L.fresh_world(state)
    _private_main(state)
    state["internetGateways"] = [{"id": NEW_IGW, "vpcId": None, "state": "detached", "name": "acme-igw", "region": L.REGION}]
    _rtb(state, PUB_RTB, "public-web-rt", [L.SUBNET_B])
    _vol(state, "vol-0b2d4f6b8c0e30241", EDGE)
    L.add_sg(state, EDGE_SG, "edge-sg", "Marketing edge", [rule("TCP", 80, "0.0.0.0/0", "HTTP"), rule("TCP", 443, "0.0.0.0/0", "HTTPS")])
    L.add_instance(state, EDGE, "site-edge-01", subnet=L.SUBNET_B, sgs=[EDGE_SG], ip="172.31.20.15", root_vol="vol-0b2d4f6b8c0e30241",
                   tags={"Environment": "production"})
    state["elasticIps"].append({"allocationId": "eipalloc-0b2d4f6b8c0e30251", "region": L.REGION, "publicIp": "54.210.77.20",
                                "associationId": None, "instanceId": None, "domain": "vpc"})


def _igw_attached(s):
    igw = m.find(s.get("internetGateways"), "id", NEW_IGW) or {}
    return igw.get("state") == "attached" and igw.get("vpcId") == L.VPC, f"{NEW_IGW} is not attached to the VPC yet"


def _igw_route(s):
    ok, why = _igw_attached(s)
    if not ok:
        return False, why
    return m.has_igw_default_route(s, L.SUBNET_B), "public-web-rt has no 0.0.0.0/0 route to the internet gateway"


def _igw_final(s):
    ok, why = _igw_route(s)
    if not ok:
        return False, why
    r = L.internet_to(s, EDGE, 443)
    return r["ok"], r["why"] if not r["ok"] else ""


def _igw_c_private(s):
    return (not m.has_igw_default_route(s, DATA_SUBNET) and not m.has_igw_default_route(s, L.SUBNET_A),
            "only the web subnet should be public: the other subnets must not get a route to the internet gateway")


def _igw_c_subnet(s):
    inst = L.inst(s, EDGE)
    return inst.get("subnetId") == L.SUBNET_B and inst.get("state") == "running", "site-edge-01 must stay in its subnet and keep running"


register("aws-igw-route-missing", title="The new marketing site is unreachable from the internet",
         ticket="site-edge-01 was built in the public-web subnet last week and nobody has ever reached it from outside. The security "
                "group is open on 80 and 443. Work out what is missing between the instance and the internet and fix only that, "
                "keeping every other subnet private.",
         setup=_setup_igw,
         tasks=[("attach-igw", "Attach the internet gateway acme-igw to the VPC.",
                 "VPC > Internet gateways: the gateway exists but its state is detached. Attach it to vpc-0a1b2c3d4e5f67890.", _igw_attached),
                ("route", "Send the public-web route table's default route (0.0.0.0/0) to the internet gateway.",
                 "VPC > Route tables > public-web-rt > Routes: add destination 0.0.0.0/0 with target igw-0b2d4f6b8c0e30231.", _igw_route),
                ("reachable", "Give site-edge-01 a public address and confirm customers reach it on HTTPS.",
                 "An internet gateway only translates addresses for instances that have a public IPv4 address: associate the Elastic IP 54.210.77.20 with site-edge-01.", _igw_final)],
         constraints=[_igw_c_private, _igw_c_subnet],
         limitations=["The Elastic IP is pre-allocated so you can associate it; allocating one is a separate (and billable) action in real AWS.",
                      "Internet clients are modelled as a single documentation-range address; no DNS, no CloudFront."])


# ═══ 12. aws-nacl-return-traffic-blocked ═════════════════════════════════════
API, API_SG, API_ACL = "i-0c3e5a7c9d1f30301", "sg-0c3e5a7c9d1f30311", "acl-0c3e5a7c9d1f30321"


def _allow(n, proto, lo, hi, cidr, action="allow"):
    return {"rule": n, "protocol": proto, "action": action, "cidr": cidr, "from": lo, "to": hi}


def _setup_ret(state: dict) -> None:
    L.fresh_world(state)
    _vol(state, "vol-0c3e5a7c9d1f30331", API)
    L.add_sg(state, API_SG, "api-sg", "Public API", [rule("TCP", 443, "0.0.0.0/0", "HTTPS"), rule("TCP", 22, L.OFFICE_CIDR, "SSH from the office"),
                                                      rule("TCP", 3306, "0.0.0.0/0", "MySQL (legacy)")])
    L.add_instance(state, API, "partner-api-01", sgs=[API_SG], ip="172.31.6.40", public="54.210.88.30", root_vol="vol-0c3e5a7c9d1f30331")
    state["elasticIps"].append({"allocationId": "eipalloc-0c3e5a7c9d1f30341", "region": L.REGION, "publicIp": "54.210.88.30",
                                "associationId": "eipassoc-0c3e5a7c9d1f30342", "instanceId": API, "domain": "vpc"})
    state["networkAcls"].append({
        "id": API_ACL, "region": L.REGION, "vpcId": L.VPC, "default": False, "name": "api-tier-acl", "associations": [],
        "inbound": [_allow(90, "6", 3306, 3306, "0.0.0.0/0", "deny"), _allow(100, "6", 443, 443, "0.0.0.0/0"),
                    _allow(110, "6", 22, 22, L.OFFICE_CIDR), _allow(32767, "-1", 0, 65535, "0.0.0.0/0", "deny")],
        "outbound": [_allow(100, "6", 443, 443, "0.0.0.0/0"), _allow(110, "6", 22, 22, L.OFFICE_CIDR),
                     _allow(32767, "-1", 0, 65535, "0.0.0.0/0", "deny")]})
    L.move_subnet_nacl(state, L.SUBNET_A, API_ACL)


def _ret_diag(s):
    ok = any(a.get("destination") in (API, "partner-api-01") and int(a.get("port", 0)) == 443 and not a.get("reachable")
             for a in s.get("reach_analyses") or [])
    return ok, "no Reachability Analyzer analysis of internet to partner-api-01 on 443 has been run yet (run it before you change anything)"


def _ret_https(s):
    r = L.internet_to(s, API, 443)
    return r["ok"], r["why"] if not r["ok"] else ""


def _ret_final(s):
    ok, why = _ret_https(s)
    if not ok:
        return False, why
    if not m.connect(s, {"kind": "internet", "ip": "198.51.100.25"}, m.endpoint_of(s, API), 22)["ok"]:
        return False, "the office can no longer SSH to partner-api-01"
    if m.connect(s, {"kind": "internet", "ip": L.WORLD_IP}, m.endpoint_of(s, API), 3306)["ok"]:
        return False, "MySQL (3306) is reachable from the internet: the ACL's inbound deny for 3306 must stay in place"
    return True, ""


def _ret_c_open(s):
    acl = next((a for a in s.get("networkAcls") or [] if a.get("id") == API_ACL), {})
    for direction in ("inbound", "outbound"):
        for r in acl.get(direction) or []:
            if r.get("action") == "allow" and str(r.get("protocol")) in ("-1", "all") and r.get("cidr") == "0.0.0.0/0":
                return False, f"an allow-all {direction} rule was added to the ACL"
    return True, ""


def _ret_c_assoc(s):
    return (m.nacl_for(s, L.SUBNET_A) or {}).get("id") == API_ACL, "the subnet must keep its api-tier-acl"


register("aws-nacl-return-traffic-blocked", title="Partners connect, then hang: the API never answers",
         ticket="partner-api-01 accepts TCP connections from the internet but no response ever arrives. The security group is fine and "
                "the ACL 'allows 443 both ways'. Use the Reachability Analyzer, then fix the ACL without opening MySQL or removing "
                "the hardening.",
         setup=_setup_ret,
         tasks=[("diagnose", "Run the Reachability Analyzer from the internet to partner-api-01 on TCP 443 and read which hop fails.",
                 "VPC > Reachability Analyzer. The inbound path passes; look at the hop about the reply.", _ret_diag),
                ("return", "Make HTTPS work end to end by allowing the reply traffic.",
                 "Network ACLs are stateless: the response leaves from port 443 to the client's ephemeral port. Outbound needs an allow for TCP 1024-65535.", _ret_https),
                ("verify", "Confirm the office still has SSH and MySQL (3306) is still blocked from the internet.",
                 "api-sg even allows 3306 from anywhere; the ACL's inbound deny (rule 90) is the control that protects it.", _ret_final)],
         constraints=[_ret_c_open, _ret_c_assoc],
         limitations=["The reply is checked against ephemeral port 49152; real clients use 32768-65535 or 49152-65535 depending on the OS.",
                      "Only TCP is modelled."])


# ═══ 13. aws-subnet-wrong-route-table ════════════════════════════════════════
WORKER, WORKER_SG = "i-0d4f6b8d0e2a30401", "sg-0d4f6b8d0e2a30411"
PRIV_RT4, PUB_RT4 = "rtb-0d4f6b8d0e2a30421", "rtb-0d4f6b8d0e2a30422"
JOB_SUBNET, PUB_SUBNET4, NAT4 = "subnet-0d4f6b8d0e2a30431", L.SUBNET_A, "nat-0d4f6b8d0e2a30441"


def _setup_wrongrt(state: dict) -> None:
    L.fresh_world(state)
    _private_main(state)
    _subnet(state, JOB_SUBNET, "172.31.64.0/20", "us-east-1a", "jobs-private")
    state["internetGateways"][0]["state"] = "attached"
    _rtb(state, PUB_RT4, "public-rt", [PUB_SUBNET4, JOB_SUBNET], [{"dest": "0.0.0.0/0", "target": L.IGW}])
    _rtb(state, PRIV_RT4, "private-rt", [], [{"dest": "0.0.0.0/0", "target": NAT4}])
    state["elasticIps"].append({"allocationId": "eipalloc-0d4f6b8d0e2a30451", "region": L.REGION, "publicIp": "54.210.99.40",
                                "associationId": None, "instanceId": None, "domain": "vpc"})
    state["natGateways"].append({"id": NAT4, "region": L.REGION, "subnetId": PUB_SUBNET4, "vpcId": L.VPC,
                                 "allocationId": "eipalloc-0d4f6b8d0e2a30451", "publicIp": "54.210.99.40", "state": "available", "name": "nat-public-a"})
    L.add_role(state, "jobs-ssm-role", "ec2.amazonaws.com", ["AmazonSSMManagedInstanceCore"])
    _vol(state, "vol-0d4f6b8d0e2a30461", WORKER)
    L.add_sg(state, WORKER_SG, "jobs-sg", "Report jobs: outbound HTTPS", [], [rule("TCP", 443, "0.0.0.0/0", "HTTPS out", "sgr-out-443")])
    L.add_instance(state, WORKER, "report-worker-01", subnet=JOB_SUBNET, sgs=[WORKER_SG], ip="172.31.70.12", role="jobs-ssm-role",
                   root_vol="vol-0d4f6b8d0e2a30461", tags={"Role": "jobs"})


def _wr_diag(s):
    ok = any(a.get("source") in (WORKER, "report-worker-01") and not a.get("reachable") for a in s.get("reach_analyses") or [])
    return ok, "no Reachability Analyzer analysis from report-worker-01 to the internet has been run yet"


def _wr_assoc(s):
    rt = m.route_table_for(s, JOB_SUBNET) or {}
    return rt.get("id") == PRIV_RT4, f"the jobs-private subnet is associated with {rt.get('name') or rt.get('id')}, not private-rt"


def _wr_egress(s):
    ok, why = _wr_assoc(s)
    if not ok:
        return False, why
    r = m.egress(s, m.endpoint_of(s, WORKER), m.HOSTS["api.partner.example"], 443)
    return r["ok"], r["why"] if not r["ok"] else ""


def _wr_c_private(s):
    inst = L.inst(s, WORKER)
    has_eip = any(e.get("instanceId") == WORKER for e in s.get("elasticIps") or [])
    return (not inst.get("publicIp") and not has_eip and not m.has_igw_default_route(s, JOB_SUBNET)), \
        "report-worker-01 must stay private: no public IP, no Elastic IP and no internet gateway route on its subnet"


def _wr_c_public(s):
    return m.has_igw_default_route(s, PUB_SUBNET4), "the public subnet (where the NAT gateway lives) must keep its route to the internet gateway"


register("aws-subnet-wrong-route-table", title="The private jobs subnet was wired to the public route table",
         ticket="report-worker-01 cannot call api.partner.example. It lives in the jobs-private subnet which should reach the internet only "
                "through the NAT gateway, but when the subnet was created it was associated with the wrong route table. Fix the "
                "association; do not give the worker a public address.",
         setup=_setup_wrongrt,
         tasks=[("diagnose", "Run the Reachability Analyzer from report-worker-01 to the Internet on TCP 443.",
                 "The failing hop names the route table and says the instance has no public address for the internet gateway to use.", _wr_diag),
                ("associate", "Associate the jobs-private subnet with private-rt (default route to the NAT gateway).",
                 "VPC > Route tables > private-rt > Subnet associations. A subnet follows exactly one route table.", _wr_assoc),
                ("egress", "Confirm report-worker-01 reaches api.partner.example:443 while staying private.",
                 "Reachability Analyzer again, or Run command: curl -sI https://api.partner.example", _wr_egress)],
         constraints=[_wr_c_private, _wr_c_public],
         limitations=["Associating a route table takes effect immediately (it does within seconds in AWS).",
                      "One NAT gateway in one AZ; a production design would add one per AZ."])


# ═══ 14. aws-s3-gateway-endpoint-private ═════════════════════════════════════
INGEST, INGEST_SG = "i-0e5a7c9e1f3b30501", "sg-0e5a7c9e1f3b30511"
INGEST_SUBNET, INGEST_RTB = "subnet-0e5a7c9e1f3b30521", "rtb-0e5a7c9e1f3b30522"


def _setup_endpoint(state: dict) -> None:
    L.fresh_world(state)
    _private_main(state)
    _subnet(state, INGEST_SUBNET, "172.31.80.0/20", "us-east-1a", "ingest-private")
    _rtb(state, INGEST_RTB, "ingest-private-rt", [INGEST_SUBNET])
    L.add_role(state, "ingest-ssm-role", "ec2.amazonaws.com", ["AmazonSSMManagedInstanceCore"])
    _vol(state, "vol-0e5a7c9e1f3b30531", INGEST)
    L.add_sg(state, INGEST_SG, "ingest-sg", "Ingest workers: outbound HTTPS only", [], [rule("TCP", 443, "0.0.0.0/0", "HTTPS out", "sgr-out-443")])
    L.add_instance(state, INGEST, "ingest-worker-01", subnet=INGEST_SUBNET, sgs=[INGEST_SG], ip="172.31.90.20", role="ingest-ssm-role",
                   root_vol="vol-0e5a7c9e1f3b30531", tags={"Role": "ingest"})
    L.add_bucket(state, "acme-ingest-landing", [("landing/2026-10-01/batch-001.parquet", 85_000_000)], pab=True)


def _ep_created(s):
    eps = [e for e in s.get("vpcEndpoints") or [] if str(e.get("serviceName", "")).endswith(".s3") and e.get("vpcEndpointType", "Gateway") == "Gateway"
           and e.get("state") == "available"]
    return bool(eps), "no available S3 gateway endpoint exists in the VPC"


def _ep_rtb(s):
    ok, why = _ep_created(s)
    if not ok:
        return False, why
    rt = m.find(s.get("routeTables"), "id", INGEST_RTB) or {}
    ok = any(str(r.get("target", "")).startswith("vpce-") for r in rt.get("routes") or [])
    return ok, "the endpoint is not associated with ingest-private-rt (a gateway endpoint works through a route in the route table)"


def _ep_s3(s):
    ok, why = _ep_rtb(s)
    if not ok:
        return False, why
    r = m.egress(s, m.endpoint_of(s, INGEST), m.S3_IP, 443)
    return r["ok"], r["why"] if not r["ok"] else ""


def _ep_c_private(s):
    internet = m.egress(s, m.endpoint_of(s, INGEST), m.HOSTS["api.partner.example"], 443)
    nats = [n for n in s.get("natGateways") or []]
    return (not internet["ok"] and not nats and not m.has_igw_default_route(s, INGEST_SUBNET)), \
        "the worker must reach S3 only: do not add a NAT gateway or an internet route (a gateway endpoint is free, NAT is not)"


register("aws-s3-gateway-endpoint-private", title="Ingest uploads to S3 fail after the NAT gateway was removed",
         ticket="To cut costs the NAT gateway for the ingest subnet was deleted. Now ingest-worker-01 cannot upload to the S3 landing "
                "bucket. The worker must NOT get general internet access. Restore S3 access the way AWS intends for private subnets.",
         setup=_setup_endpoint,
         tasks=[("endpoint", "Create a gateway VPC endpoint for Amazon S3 in the VPC.",
                 "VPC > Endpoints > Create endpoint: service com.amazonaws.us-east-1.s3, type Gateway.", _ep_created),
                ("route-table", "Associate the endpoint with ingest-private-rt.",
                 "A gateway endpoint adds a prefix-list route to the route tables you pick; choose rtb-0e5a7c9e1f3b30522.", _ep_rtb),
                ("verify", "Confirm ingest-worker-01 reaches S3 while the internet stays unreachable.",
                 "Run command: curl -sI https://s3.us-east-1.amazonaws.com and curl -sI https://api.partner.example (this one must keep failing).", _ep_s3)],
         constraints=[_ep_c_private],
         limitations=["Only the gateway endpoint type for S3 is modelled; interface endpoints (PrivateLink) and endpoint policies are not.",
                      "The S3 address is a single modelled IP; a bucket policy using aws:SourceVpce is not evaluated."])


# ═══ 15. aws-bastion-ssh-only ════════════════════════════════════════════════
BASTION, BASTION_SG = "i-0f6b8d0f2a4c30601", "sg-0f6b8d0f2a4c30611"
ADMIN, ADMIN_SG = "i-0f6b8d0f2a4c30602", "sg-0f6b8d0f2a4c30612"


def _setup_bastion(state: dict) -> None:
    L.fresh_world(state)
    _vol(state, "vol-0f6b8d0f2a4c30621", BASTION)
    _vol(state, "vol-0f6b8d0f2a4c30622", ADMIN)
    L.add_sg(state, BASTION_SG, "bastion-sg", "Bastion host", [rule("TCP", 22, L.OFFICE_CIDR, "SSH from the office")])
    L.add_sg(state, ADMIN_SG, "db-admin-sg", "Database admin host",
             [rule("TCP", 22, "0.0.0.0/0", "SSH (temporary)"), rule("TCP", 5432, "172.31.0.0/16", "psql from the VPC")])
    L.add_instance(state, BASTION, "bastion-01", sgs=[BASTION_SG], ip="172.31.4.11", public="54.210.55.11", root_vol="vol-0f6b8d0f2a4c30621")
    L.add_instance(state, ADMIN, "db-admin-01", sgs=[ADMIN_SG], ip="172.31.4.12", public="54.210.55.12", root_vol="vol-0f6b8d0f2a4c30622")


def _bs_closed(s):
    r = m.connect(s, {"kind": "internet", "ip": L.WORLD_IP}, m.endpoint_of(s, ADMIN), 22)
    return not r["ok"], "SSH to db-admin-01 is still open to the whole internet"


def _bs_hop(s):
    ok, why = _bs_closed(s)
    if not ok:
        return False, why
    r = m.connect(s, m.endpoint_of(s, BASTION), m.endpoint_of(s, ADMIN), 22)
    return r["ok"], "bastion-01 cannot SSH to db-admin-01: allow port 22 from bastion-sg (a security group reference, not an address)"


def _bs_final(s):
    ok, why = _bs_hop(s)
    if not ok:
        return False, why
    if m.connect(s, {"kind": "internet", "ip": "198.51.100.25"}, m.endpoint_of(s, ADMIN), 22)["ok"]:
        return False, "the office can SSH to db-admin-01 directly: all SSH to it should go through the bastion"
    if not m.connect(s, {"kind": "internet", "ip": "198.51.100.25"}, m.endpoint_of(s, BASTION), 22)["ok"]:
        return False, "the office can no longer SSH to the bastion"
    return True, ""


def _bs_c_psql(s):
    r = m.connect(s, m.endpoint_of(s, BASTION), m.endpoint_of(s, ADMIN), 5432)
    return r["ok"], "the existing PostgreSQL rule (5432 from the VPC) on db-admin-sg must stay"


def _bs_c_bastion(s):
    return L.sg_rules_exact(s, BASTION_SG) == {("tcp", 22, 22, L.OFFICE_CIDR)}, "bastion-sg must stay exactly as it is: SSH from the office only"


register("aws-bastion-ssh-only", title="Security review: SSH to db-admin-01 is open to the internet",
         ticket="A scan found db-admin-01 accepting SSH from 0.0.0.0/0 ('temporary', since March). Admins must reach it through bastion-01, "
                "which only the office can SSH to. Close the hole without breaking the admins' path or PostgreSQL access.",
         setup=_setup_bastion,
         tasks=[("close", "Remove SSH access to db-admin-01 from the internet.",
                 "EC2 > Security groups > db-admin-sg > Inbound rules: the 22 rule from 0.0.0.0/0.", _bs_closed),
                ("bastion-hop", "Allow SSH to db-admin-01 from bastion-sg only.",
                 "Add an inbound rule: type SSH, source = the bastion's security group (sg-0f6b8d0f2a4c30611).", _bs_hop),
                ("verify", "Confirm the office reaches the bastion but not db-admin-01 directly.",
                 "Reachability Analyzer: source 198.51.100.25, destination db-admin-01, port 22 must be blocked.", _bs_final)],
         constraints=[_bs_c_psql, _bs_c_bastion],
         limitations=["SSH key management and Session Manager (the keyless alternative to a bastion) are out of scope.",
                      "The office is modelled as 198.51.100.25."])


# ═══ 16. aws-sg-egress-locked ════════════════════════════════════════════════
FETCH, FETCH_SG = "i-0a7c9e1a3b5d30701", "sg-0a7c9e1a3b5d30711"
FETCH_SUBNET, FETCH_RTB, FETCH_NAT = "subnet-0a7c9e1a3b5d30721", "rtb-0a7c9e1a3b5d30722", "nat-0a7c9e1a3b5d30723"


def _setup_egress(state: dict) -> None:
    L.fresh_world(state)
    _private_main(state)
    _subnet(state, FETCH_SUBNET, "172.31.96.0/20", "us-east-1a", "fetch-private")
    _rtb(state, FETCH_RTB, "fetch-private-rt", [FETCH_SUBNET], [{"dest": "0.0.0.0/0", "target": FETCH_NAT}])
    _rtb(state, "rtb-0a7c9e1a3b5d30724", "public-rt", [L.SUBNET_A], [{"dest": "0.0.0.0/0", "target": L.IGW}])
    state["elasticIps"].append({"allocationId": "eipalloc-0a7c9e1a3b5d30725", "region": L.REGION, "publicIp": "54.210.111.50",
                                "associationId": None, "instanceId": None, "domain": "vpc"})
    state["natGateways"].append({"id": FETCH_NAT, "region": L.REGION, "subnetId": L.SUBNET_A, "vpcId": L.VPC,
                                 "allocationId": "eipalloc-0a7c9e1a3b5d30725", "publicIp": "54.210.111.50", "state": "available", "name": "nat-fetch"})
    L.add_role(state, "fetch-ssm-role", "ec2.amazonaws.com", ["AmazonSSMManagedInstanceCore"])
    _vol(state, "vol-0a7c9e1a3b5d30731", FETCH)
    L.add_sg(state, FETCH_SG, "fetcher-sg", "Fetcher: hardened egress", [],
             [rule("TCP", 443, "10.0.0.0/8", "HTTPS to internal services", "sgr-out-int")])
    L.add_instance(state, FETCH, "fetcher-01", subnet=FETCH_SUBNET, sgs=[FETCH_SG], ip="172.31.100.9", role="fetch-ssm-role",
                   root_vol="vol-0a7c9e1a3b5d30731", tags={"Role": "fetcher"})


def _eg(s, host, port=443):
    return m.egress(s, m.endpoint_of(s, FETCH), m.HOSTS.get(host, host), port)


def _eg_partner(s):
    r = _eg(s, "api.partner.example")
    return r["ok"], "fetcher-01 still cannot reach api.partner.example (203.0.113.80) on 443"


def _eg_repo(s):
    r = _eg(s, "repo.vendor.example")
    return r["ok"], "fetcher-01 still cannot reach repo.vendor.example (198.51.100.20) on 443"


def _eg_final(s):
    for pred in (_eg_partner, _eg_repo):
        ok, why = pred(s)
        if not ok:
            return False, why
    g = m.sg(s, FETCH_SG) or {}
    for r in g.get("outbound") or []:
        if str(r.get("protocol")).lower() in ("all", "-1"):
            return False, "fetcher-sg allows all outbound traffic: only HTTPS (443) to the two vendors is needed"
    for port in (25, 22):
        if _eg(s, "203.0.113.200", port)["ok"]:
            return False, f"outbound TCP {port} to the internet is allowed: the hardening intent was HTTPS only"
    return True, ""


def _eg_c_internal(s):
    ok, _ = m.sg_eval(s, [FETCH_SG], "outbound", "tcp", 443, "10.20.30.40")
    return ok, "the existing rule for HTTPS to internal services (10.0.0.0/8) must stay"


register("aws-sg-egress-locked", title="Hardened fetcher cannot reach its two vendors",
         ticket="After the egress hardening, fetcher-01 fails every call to api.partner.example and repo.vendor.example. The NAT gateway and "
                "routes are fine. Allow exactly what the job needs, nothing wider.",
         setup=_setup_egress,
         tasks=[("partner", "Allow fetcher-01 to reach api.partner.example (203.0.113.80) on TCP 443.",
                 "Security groups filter outbound traffic too: fetcher-sg only allows 443 to 10.0.0.0/8. Add an outbound rule for 203.0.113.80/32.", _eg_partner),
                ("vendor", "Allow fetcher-01 to reach repo.vendor.example (198.51.100.20) on TCP 443.",
                 "Add a second outbound rule, 443 to 198.51.100.20/32. Two /32 rules are tighter than 0.0.0.0/0.", _eg_repo),
                ("least", "Confirm nothing else leaves: no all-traffic rule, and ports 22 and 25 stay blocked.",
                 "Reachability Analyzer / Run command: nc -zv 203.0.113.200 25 should fail.", _eg_final)],
         constraints=[_eg_c_internal],
         limitations=["Hostnames resolve through a fixed table of two vendors; DNS and prefix lists are not modelled.",
                      "Security group outbound rules are matched by destination address and port; return traffic is implicit (stateful)."])
