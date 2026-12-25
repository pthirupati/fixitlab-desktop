"""Graded AWS labs: registry plus the helpers every lab family uses to build its world.

Same contract as `datacenter_labs.py` through the shared `graded_labs.LabSet`: a lab is a planted fault in the
console world plus a checklist of state-derived tasks and constraints. Every task is a predicate over the engine
state evaluated through `aws_labs_model` (what AWS would actually do), never a marker flag. One-click shortcuts are
refused in graded labs (`aws_lab_ops.guard`).

Family modules (imported lazily by the LabSet):
    aws_labs_net      - NACL vs security group, NAT egress, RDS reachability, ALB target health
    aws_labs_compute  - instance status checks + CloudWatch alarm, EBS resize and filesystem growth
    aws_labs_iam      - S3 public website, S3 cross-account, IAM explicit deny, Lambda timeout/role
"""

from __future__ import annotations

import json

from . import aws_labs_model as m
from . import graded_labs

LABS = graded_labs.LabSet("aws", families=("aws_labs_net", "aws_labs_compute", "aws_labs_iam", "aws_labs_practice"))
register = LABS.register

ACCOUNT = "123456789012"
REGION = "us-east-1"
VPC = "vpc-0a1b2c3d4e5f67890"
IGW = "igw-0a1b2c3d4e5f67891"
SUBNET_A = "subnet-0a1b2c3d4e5f10001"  # us-east-1a, public (main route table -> IGW)
SUBNET_B = "subnet-0a1b2c3d4e5f10002"  # us-east-1b, public
SUBNET_C = "subnet-0a1b2c3d4e5f10003"  # us-east-1c
MAIN_RTB = "rtb-0a1b2c3d4e5f67892"
DEFAULT_ACL = "acl-0a1b2c3d4e5f67893"
DEFAULT_SG = "sg-0a1b2c3default03"
OFFICE_CIDR = "198.51.100.0/24"  # documentation range: the corporate office
CUSTOMER_IP = "203.0.113.10"     # documentation range: a customer on the internet
WORLD_IP = "203.0.113.50"

NOW = "2026-10-01T09:00:00Z"


# ── world construction ───────────────────────────────────────────────────────

def fresh_world(state: dict) -> None:
    """Keep the default VPC plumbing, drop the demo resources: a graded lab shows only its own world."""
    for key in ("instances", "volumes", "snapshots", "elasticIps", "s3Buckets", "iamUsers", "iamGroups", "iamRoles",
                "iamPolicies", "cwAlarms", "cwDashboards", "loadBalancers", "targetGroups", "autoScalingGroups",
                "natGateways", "vpcEndpoints", "logGroups", "budgets", "importImageTasks", "oidcProviders"):
        state[key] = []
    state["securityGroups"] = [{
        "id": DEFAULT_SG, "region": REGION, "name": "default", "description": "default VPC security group", "vpcId": VPC,
        "inbound": [{"id": "sgr-d", "type": "All traffic", "protocol": "All", "from": 0, "to": 65535, "source": "self", "description": ""}],
        "outbound": [{"id": "sgr-od", "type": "All traffic", "protocol": "All", "from": 0, "to": 65535, "source": "0.0.0.0/0", "description": ""}]}]
    state["genericResources"] = {
        "lambda": {"functions": [], "layers": []}, "rds": {"databases": [], "snapshots": []},
        "dynamodb": {"tables": []}, "eks": {"clusters": []}, "ecs": {"clusters": [], "services": []},
    }
    state["reach_analyses"], state["ssm_log"], state["policy_simulations"], state["access_checks"] = [], [], [], []
    state["broken"] = {}
    state["events"] = []


def rule(proto: str, port: int | tuple[int, int], source: str, desc: str = "", rid: str = "") -> dict:
    lo, hi = (port, port) if isinstance(port, int) else port
    names = {22: "SSH", 80: "HTTP", 443: "HTTPS", 5432: "PostgreSQL", 3306: "MySQL/Aurora"}
    return {"id": rid or f"sgr-0{lo:05d}{hi:05d}{sum(map(ord, source)) % 10000:04d}",
            "type": names.get(lo, "Custom TCP") if proto.upper() == "TCP" else "All traffic",
            "protocol": proto, "from": lo, "to": hi, "source": source, "description": desc}


ALL_OUT = {"id": "sgr-out-all", "type": "All traffic", "protocol": "All", "from": 0, "to": 65535, "source": "0.0.0.0/0", "description": ""}


def add_sg(state: dict, sg_id: str, name: str, desc: str, inbound: list[dict], outbound: list[dict] | None = None) -> dict:
    row = {"id": sg_id, "region": REGION, "name": name, "description": desc, "vpcId": VPC, "inbound": inbound,
           "outbound": outbound if outbound is not None else [dict(ALL_OUT)], "tags": {}}
    state["securityGroups"].append(row)
    return row


def add_instance(state: dict, iid: str, name: str, *, subnet: str = SUBNET_A, sgs: list[str], ip: str,
                 public: str = "", role: str = "", itype: str = "t3.small", tags: dict | None = None,
                 root_vol: str = "", state_: str = "running", guest: dict | None = None, host: str = "",
                 protect: bool = False, key: str = "ops-key") -> dict:
    sn = m.subnet(state, subnet)
    az = (sn or {}).get("az") or f"{REGION}a"
    inst = {
        "id": iid, "region": REGION, "name": name, "state": state_, "amiId": "ami-0c02fb55956c7d316", "os": "amazon-linux-2023",
        "type": itype, "az": az, "subnetId": subnet, "vpcId": VPC, "publicIp": public, "privateIp": ip, "keyName": key,
        "securityGroups": sgs, "iamRole": role, "monitoring": "enabled", "rootDevice": "/dev/xvda", "rootVolume": root_vol,
        "launchTime": NOW, "statusChecks": "2/2" if state_ == "running" else "-", "tenancy": "default", "architecture": "x86_64",
        "disableApiTermination": protect, "tags": {"Name": name, **(tags or {})},
        "checks": {"system": "passed", "instance": "passed", "reachability": "passed", "summary": "2/2"} if state_ == "running"
        else {"system": "-", "instance": "-", "reachability": "-", "summary": "-"},
        "hostId": host or f"h-{iid[-12:]}", "impairment": None,
    }
    if guest is not None:
        inst["guest"] = guest
    state["instances"].append(inst)
    return inst


def add_volume(state: dict, vid: str, size: int, *, az: str = f"{REGION}a", attached: str | None = None,
               device: str | None = None, vtype: str = "gp3", encrypted: bool = True) -> dict:
    vol = {"id": vid, "region": REGION, "size": size, "type": vtype, "state": "in-use" if attached else "available", "az": az,
           "encrypted": encrypted, "attachedTo": attached, "device": device, "created": NOW}
    state["volumes"].append(vol)
    return vol


def add_role(state: dict, name: str, service: str, policies: list[str] | None = None, inline: dict | None = None) -> dict:
    row = {"id": f"AROA{abs(sum(map(ord, name))) % 10**8:08d}EXAMPLE0", "name": name, "created": NOW, "trustedEntity": service,
           "policies": list(policies or []),
           "trust_policy": {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": service}, "Action": "sts:AssumeRole"}]}}
    if inline:
        row["inlinePolicies"] = inline
    state["iamRoles"].append(row)
    return row


def add_bucket(state: dict, name: str, objects: list[tuple[str, int]], *, pab: bool | dict = True, policy: dict | None = None,
               website: bool = False) -> dict:
    pab_d = ({k: True for k in m.PAB_KEYS} if pab is True else {k: False for k in m.PAB_KEYS} if pab is False else dict(pab))
    b = {"name": name, "region": REGION, "created": NOW, "versioning": True,
         "publicAccess": "Bucket and objects not public" if all(pab_d.values()) else "Objects can be public",
         "encryption": "SSE-S3", "website": website, "objectOwnership": "Bucket owner enforced", "acl": "Private",
         "publicAccessBlock": pab_d, "policy": policy, "bucketPolicy": json.dumps(policy, indent=2) if policy else "",
         "cors": "", "lifecycleRules": [], "logging": False,
         "objects": [{"key": k, "size": s, "modified": NOW, "storageClass": "STANDARD"} for k, s in objects]}
    state["s3Buckets"].append(b)
    return b


def add_alarm(state: dict, **kw) -> dict:
    al = {"region": REGION, "state": "INSUFFICIENT_DATA", **kw}
    al["threshold"] = (f"{al.get('metric')} {al.get('comparison')} {al.get('thresholdValue')} "
                       f"for {al.get('evaluationPeriods', 1)} x {al.get('period', 60)}s")
    state["cwAlarms"].append(al)
    return al


def move_subnet_nacl(state: dict, subnet_id: str, acl_id: str) -> None:
    for acl in state["networkAcls"]:
        acl["associations"] = [s for s in acl.get("associations") or [] if s != subnet_id]
    next(a for a in state["networkAcls"] if a["id"] == acl_id)["associations"].append(subnet_id)


# ── predicate helpers shared by the family modules ───────────────────────────

def inst(state: dict, ident: str) -> dict:
    return m.instance(state, ident) or {}


def internet_to(state: dict, ident: str, port: int, src_ip: str = CUSTOMER_IP) -> dict:
    dst = m.endpoint_of(state, ident)
    if not dst:
        return {"ok": False, "why": f"{ident} not found", "hops": []}
    return m.connect(state, {"kind": "internet", "ip": src_ip}, dst, port)


def sg_rules_exact(state: dict, sg_ident: str, direction: str = "inbound") -> set[tuple]:
    g = m.sg(state, sg_ident) or {}
    return {(str(r.get("protocol")).lower(), int(r.get("from", 0)), int(r.get("to", 0)), r.get("source")) for r in g.get(direction) or []}


def no_wide_rule(state: dict, sg_ident: str, port: int, *, max_prefix_ok: int = 24) -> tuple[bool, str]:
    """No inbound rule on `port` from 0.0.0.0/0 or from a CIDR broader than /max_prefix_ok."""
    import ipaddress
    g = m.sg(state, sg_ident) or {}
    for r in g.get("inbound") or []:
        if str(r.get("protocol")).lower() not in ("tcp", "all", "-1") or not (int(r.get("from", 0)) <= port <= int(r.get("to", 0))):
            continue
        src = str(r.get("source") or "")
        if src.startswith("sg-") or src == "self":
            continue
        try:
            if ipaddress.ip_network(src, strict=False).prefixlen < max_prefix_ok:
                return False, f"{g.get('name')} allows port {port} from {src}, which is far wider than needed"
        except ValueError:
            continue
    return True, ""
