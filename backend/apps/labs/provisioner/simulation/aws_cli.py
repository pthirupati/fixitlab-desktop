"""`aws` in the lab terminal: the AWS CLI over the same account the AWS console shows.

Reads come from the session's AWS world (vmware_sim.aws_engine) and every change goes through the console's own
``apply_action``, so the CLI and the console can never disagree and a change made here is checked like a click there.
Output follows the real CLI: JSON by default, `--query` (JMESPath), `--output json|text|table`, and its error format.
"""
from __future__ import annotations

import json
import re
import shlex
import uuid

from .lw_core import CmdOut, ok

VERSION = "aws-cli/2.17.0 Python/3.11.9 Linux/5.14.0 exe/x86_64"


class CliError(Exception):
    def __init__(self, message: str, code: int = 254):
        super().__init__(message)
        self.code = code


def _api_error(code: str, operation: str, text: str) -> CliError:
    return CliError(f"\nAn error occurred ({code}) when calling the {operation} operation: {text}")


# --------------------------------------------------------------------------- session
class Ctx:
    def __init__(self, shell, params: dict, operation: str, region: str | None):
        self.shell, self.params, self.operation, self._region = shell, params, operation, region
        # a terminal outside a lab session (engine tools, tests) gets a private account of its own
        self.sid = getattr(shell.state, "session_id", "") or shell.__dict__.setdefault("_aws_sid", f"cli-{uuid.uuid4().hex}")
        self.slug = getattr(shell.state, "scenario_slug", "") or ""
        self._state = None

    @property
    def state(self) -> dict:
        if self._state is None:
            from apps.vmware_sim import aws_engine as engine
            from apps.vmware_sim.aws_v2_facades import ensure_v2
            entry = engine._ensure(self.sid, self.slug)  # noqa: SLF001
            ensure_v2(entry["state"])
            if engine._advance_lifecycle(entry["state"]):  # noqa: SLF001
                engine._save(self.sid, entry)  # noqa: SLF001
            self._state = entry["state"]
        return self._state

    @property
    def region(self) -> str:
        return self._region or self.state.get("region") or "us-east-1"

    @property
    def account(self) -> str:
        return str(self.state.get("account_id") or "123456789012")

    def act(self, action: str, payload: dict, code: str = "InvalidParameterValue") -> dict:
        from apps.vmware_sim import aws_engine as engine
        self.state  # noqa: B018 - make sure the session exists
        result = engine.apply_action(self.sid, action, payload)
        self._state = None
        if not result.get("ok"):
            message = str(result.get("error") or result.get("message") or "request refused")
            m = re.match(r"^([A-Z][A-Za-z]+(?:\.[A-Za-z]+)*):\s*(.*)", message, re.S)
            raise _api_error(m.group(1) if m else code, self.operation, m.group(2) if m else message)
        return result

    # -- parameters
    def one(self, name: str, required: bool = False, default=None):
        values = self.params.get(name)
        if values:
            return values[0]
        if required:
            raise CliError(f"\naws: error: the following arguments are required: --{name}", 252)
        return default

    def many(self, name: str, required: bool = False) -> list[str]:
        values = self.params.get(name) or []
        if required and not values:
            raise CliError(f"\naws: error: the following arguments are required: --{name}", 252)
        return values

    def filters(self) -> dict[str, list[str]]:
        out = {}
        for raw in self.many("filters"):
            m = re.match(r"Name=([^,]+),Values=(.*)", raw)
            if not m:
                raise CliError("\nError parsing parameter '--filters': Expected: '=', received: 'EOF'", 252)
            out[m.group(1)] = m.group(2).strip("[]").split(",")
        return out

    def rows(self, key: str, regional: bool = True) -> list[dict]:
        rows = self.state.get(key) or []
        return [r for r in rows if not regional or not r.get("region") or r.get("region") == self.region]

    def generic(self, service: str, kind: str) -> list[dict]:
        return list(((self.state.get("genericResources") or {}).get(service) or {}).get(kind) or [])

    def pick(self, rows: list[dict], wanted: list[str], key: str, code: str, label: str) -> list[dict]:
        if not wanted:
            return rows
        found = {r.get(key): r for r in rows}
        for ident in wanted:
            if ident not in found:
                raise _api_error(code, self.operation, f"The {label} '{ident}' does not exist")
        return [found[i] for i in wanted]


def _tags(mapping) -> list[dict]:
    return [{"Key": k, "Value": v} for k, v in (mapping or {}).items()]


def _tag_args(ctx: Ctx, name: str = "tags") -> dict:
    out = {}
    for raw in ctx.many(name):
        for key, value in re.findall(r"Key=([^,\]\}]+),Value=([^,\]\}]*)", raw):
            out[key] = value
    for raw in ctx.many("tag-specifications"):
        for key, value in re.findall(r"Key=([^,\]\}]+),Value=([^,\]\}]*)", raw):
            out[key] = value
    return out


def _match(row_value, wanted: list[str]) -> bool:
    return any(re.fullmatch(re.escape(w).replace(r"\*", ".*"), str(row_value or "")) for w in wanted)


def _filtered(ctx: Ctx, rows: list[dict], fields: dict) -> list[dict]:
    for name, wanted in ctx.filters().items():
        if name.startswith("tag:"):
            rows = [r for r in rows if _match((r.get("tags") or {}).get(name[4:]), wanted)]
        elif name in fields:
            rows = [r for r in rows if _match(r.get(fields[name]), wanted)]
        else:
            raise _api_error("InvalidParameterValue", ctx.operation, f"The filter '{name}' is invalid")
    return rows


# --------------------------------------------------------------------------- shapes
STATE_CODES = {"pending": 0, "running": 16, "shutting-down": 32, "terminated": 48, "stopping": 64, "stopped": 80,
               "rebooting": 16}


def _instance(i: dict, state: dict) -> dict:
    groups = {g["id"]: g["name"] for g in state.get("securityGroups") or []}
    out = {
        "InstanceId": i["id"], "ImageId": i.get("amiId"), "InstanceType": i.get("type"),
        "State": {"Code": STATE_CODES.get(i.get("state"), 16), "Name": i.get("state")},
        "Placement": {"AvailabilityZone": i.get("az"), "Tenancy": i.get("tenancy", "default")},
        "PrivateIpAddress": i.get("privateIp"), "SubnetId": i.get("subnetId"), "VpcId": i.get("vpcId"),
        "KeyName": i.get("keyName"), "LaunchTime": i.get("launchTime"), "Architecture": i.get("architecture"),
        "Monitoring": {"State": i.get("monitoring", "disabled")}, "RootDeviceName": i.get("rootDevice"),
        "SecurityGroups": [{"GroupId": g, "GroupName": groups.get(g, "")} for g in i.get("securityGroups") or []],
        "Tags": _tags(i.get("tags")),
    }
    if i.get("publicIp"):
        out["PublicIpAddress"] = i["publicIp"]
    if i.get("iamRole"):
        out["IamInstanceProfile"] = {"Arn": f"arn:aws:iam::{state.get('account_id')}:instance-profile/{i['iamRole']}"}
    return out


def _permissions(rules: list[dict]) -> list[dict]:
    out = []
    for r in rules:
        source = r.get("source") or "0.0.0.0/0"
        everything = str(r.get("protocol", "")).lower() in ("all", "-1")
        perm = {"IpProtocol": "-1" if everything else str(r.get("protocol", "tcp")).lower()}
        if not everything:
            perm.update(FromPort=r.get("from"), ToPort=r.get("to"))
        if source.startswith("sg-") or source == "self":
            perm["UserIdGroupPairs"] = [{"GroupId": source}]
        else:
            perm["IpRanges"] = [{"CidrIp": source, **({"Description": r["description"]} if r.get("description") else {})}]
        out.append(perm)
    return out


def _sg(g: dict, account: str) -> dict:
    return {"GroupId": g["id"], "GroupName": g["name"], "Description": g.get("description", ""), "VpcId": g.get("vpcId"),
            "OwnerId": account, "IpPermissions": _permissions(g.get("inbound") or []),
            "IpPermissionsEgress": _permissions(g.get("outbound") or [])}


# --------------------------------------------------------------------------- sts / configure / iam
def sts_identity(c):
    return {"UserId": "AIDAIOSFODNN7EXAMPLE", "Account": c.account, "Arn": f"arn:aws:iam::{c.account}:user/training"}


def sts_assume(c):
    arn = c.one("role-arn", True)
    result = c.act("assume_role", {"role_arn": arn, "role_name": arn.rsplit("/", 1)[-1], "external_id": c.one("external-id"),
                                   "session_name": c.one("role-session-name", True)}, "AccessDenied")
    session = c.one("role-session-name")
    return {"Credentials": {"AccessKeyId": "ASIAXXXXXXXXXXXXXXXX", "SecretAccessKey": "********", "SessionToken": "********",
                            "Expiration": "2026-01-01T00:00:00Z"},
            "AssumedRoleUser": {"Arn": f"arn:aws:sts::{c.account}:assumed-role/{arn.rsplit('/', 1)[-1]}/{session}"},
            **({"Message": result["message"]} if result.get("message") else {})}


def _user(c, u):
    return {"UserName": u["name"], "UserId": u.get("id"), "Arn": f"arn:aws:iam::{c.account}:user/{u['name']}",
            "CreateDate": u.get("created"), "Path": "/"}


def _role(c, r):
    trust = r.get("trust_policy") or {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": r.get("trustedEntity")}, "Action": "sts:AssumeRole"}]}
    return {"RoleName": r["name"], "RoleId": r.get("id"), "Arn": f"arn:aws:iam::{c.account}:role/{r['name']}",
            "CreateDate": r.get("created"), "Path": "/", "AssumeRolePolicyDocument": trust}


def _find(c, key, name, label, field="name"):
    row = next((r for r in c.state.get(key) or [] if r.get(field) == name), None)
    if row is None:
        raise _api_error("NoSuchEntity", c.operation, f"The {label} with name {name} cannot be found.")
    return row


def _policy_arn(c, p):
    aws = p.get("type") == "AWS managed"
    return f"arn:aws:iam::{'aws' if aws else c.account}:policy/{p['name']}"


def _attached(c, names):
    """Attached policies with their real ARNs: a customer policy lives in this account, only AWS's own under `aws`."""
    mine = {p["name"]: p for p in c.state.get("iamPolicies") or []}
    return [{"PolicyName": n, "PolicyArn": _policy_arn(c, mine[n]) if n in mine else f"arn:aws:iam::aws:policy/{n}"} for n in names]


def iam_get_user(c):
    name = c.one("user-name")
    if not name:
        return {"User": {"UserName": "training", "UserId": "AIDAIOSFODNN7EXAMPLE", "Arn": f"arn:aws:iam::{c.account}:user/training"}}
    return {"User": _user(c, _find(c, "iamUsers", name, "user"))}


def iam_create_user(c):
    name = c.one("user-name", True)
    c.act("create_iam_user", {"name": name}, "EntityAlreadyExists")
    return {"User": _user(c, _find(c, "iamUsers", name, "user"))}


def iam_delete_user(c):
    name = c.one("user-name", True)
    _find(c, "iamUsers", name, "user")
    c.act("delete_iam_user", {"name": name, "api": True}, "NoSuchEntity")


def iam_detach_user_policy(c):
    name, arn = c.one("user-name", True), c.one("policy-arn", True)
    c.act("detach_user_policy", {"name": name, "policy": arn.rsplit("/", 1)[-1]}, "NoSuchEntity")


def iam_delete_login_profile(c):
    c.act("delete_login_profile", {"name": c.one("user-name", True)}, "NoSuchEntity")


def _entity_policy(action, kind):
    def run(c):
        arn = c.one("policy-arn", True)
        c.act(action, {"name": c.one(f"{kind}-name", True), "policy": arn.rsplit("/", 1)[-1]}, "NoSuchEntity")
    return run


def iam_delete_role(c):
    c.act("delete_iam_role", {"name": c.one("role-name", True)}, "NoSuchEntity")


def iam_delete_group(c):
    c.act("delete_iam_group", {"name": c.one("group-name", True)}, "NoSuchEntity")


def iam_delete_policy(c):
    c.act("delete_iam_policy", {"name": _policy_by_arn(c)["name"], "api": True}, "NoSuchEntity")


def elb_delete_balancer(c):
    arn = c.one("load-balancer-arn", True)
    if any(arn in (b.get("id"), b.get("name")) for b in c.state.get("loadBalancers") or []):
        c.act("delete_load_balancer", {"id": arn})


def elb_delete_target_group(c):
    arn = c.one("target-group-arn", True)
    row = next((t for t in c.state.get("targetGroups") or [] if arn in (t.get("id"), t.get("name"))), None)
    if row is None:
        raise _api_error("TargetGroupNotFound", c.operation, "One or more target groups not found")
    c.act("delete_target_group", {"id": row["id"]})


def asg_delete(c):
    name = c.one("auto-scaling-group-name", True)
    if not any(a.get("name") == name for a in c.state.get("autoScalingGroups") or []):
        raise _api_error("ValidationError", c.operation, "AutoScalingGroup name not found - null")
    c.act("delete_asg", {"name": name, "api": True, "force": "force-delete" in c.params})


def _db(c):
    name = c.one("db-instance-identifier", True)
    row = next((d for d in c.generic("rds", "databases") if d.get("name") == name), None)
    if row is None:
        raise _api_error("DBInstanceNotFound", c.operation, f"DBInstance {name} not found.")
    return row


def rds_modify(c):
    row = _db(c)
    patch = {}
    if "deletion-protection" in c.params:
        patch["deletionProtection"] = True
    if "no-deletion-protection" in c.params:
        patch["deletionProtection"] = False
    if c.one("db-instance-class"):
        patch["class"] = c.one("db-instance-class")
    if c.one("allocated-storage"):
        patch["storage"] = int(c.one("allocated-storage"))
    extra = set(c.params) - {"db-instance-identifier", "deletion-protection", "no-deletion-protection",
                             "db-instance-class", "allocated-storage", "apply-immediately"}
    if extra:
        raise CliError(f"\n--{sorted(extra)[0]} is not modelled in this lab", 252)
    c.act("modify_rds", {"name": row["name"], "patch": patch})
    return {"DBInstance": {"DBInstanceIdentifier": row["name"], "DeletionProtection": bool(_db(c).get("deletionProtection"))}}


def rds_delete(c):
    row = _db(c)
    snapshot = c.one("final-db-snapshot-identifier")
    if "skip-final-snapshot" in c.params and snapshot:
        raise _api_error("InvalidParameterCombination", c.operation,
                         "FinalDBSnapshotIdentifier can not be specified when SkipFinalSnapshot is enabled.")
    if "skip-final-snapshot" not in c.params:
        if snapshot:
            raise CliError("\nFinal DB snapshots are not modelled in this lab: use --skip-final-snapshot", 252)
        raise _api_error("InvalidParameterCombination", c.operation,
                         "FinalDBSnapshotIdentifier is required unless SkipFinalSnapshot is specified.")
    c.act("delete_generic_resource", {"service": "rds", "resource": "databases", "id": row["id"]})
    return {"DBInstance": {"DBInstanceIdentifier": row["name"], "DBInstanceStatus": "deleting"}}


def iam_delete_user_policy(c):
    c.act("delete_user_policy", {"name": c.one("user-name", True), "policy_name": c.one("policy-name", True)}, "NoSuchEntity")


def iam_add_user_to_group(c):
    c.act("add_user_to_group", {"name": c.one("user-name", True), "group": c.one("group-name", True)}, "NoSuchEntity")


def iam_remove_user_from_group(c):
    c.act("remove_user_from_group", {"name": c.one("user-name", True), "group": c.one("group-name", True)}, "NoSuchEntity")


def iam_list_groups_for_user(c):
    mine = _find(c, "iamUsers", c.one("user-name", True), "user").get("groups") or []
    return {"Groups": [{"GroupName": g["name"], "GroupId": g.get("id"), "Path": "/",
                        "Arn": f"arn:aws:iam::{c.account}:group/{g['name']}"}
                       for g in c.state.get("iamGroups") or [] if g["name"] in mine]}


def iam_attach_user_policy(c):
    name, arn = c.one("user-name", True), c.one("policy-arn", True)
    c.act("attach_user_policy", {"name": name, "policy": arn.rsplit("/", 1)[-1]}, "NoSuchEntity")


def iam_create_role(c):
    name = c.one("role-name", True)
    doc = _document(c, "assume-role-policy-document")
    principal = ((doc.get("Statement") or [{}])[0].get("Principal") or {})
    c.act("create_iam_role", {"name": name, "trusted_entity": principal.get("Service") or principal.get("AWS")})
    return {"Role": _role(c, _find(c, "iamRoles", name, "role"))}


def iam_create_group(c):
    name = c.one("group-name", True)
    c.act("create_iam_group", {"name": name}, "EntityAlreadyExists")
    return {"Group": {"GroupName": name, "Arn": f"arn:aws:iam::{c.account}:group/{name}", "Path": "/"}}


def _named(c, service, kind, param, code, message):
    """The one resource of a generic service that --param names, refused with AWS's code when there is none."""
    wanted = c.one(param, True)
    row = next((r for r in c.generic(service, kind) if r.get("name") == wanted), None)
    if row is None:
        raise _api_error(code, c.operation, message.format(wanted))
    return row


def dynamodb_describe_table(c):
    row = _named(c, "dynamodb", "tables", "table-name", "ResourceNotFoundException",
                 "Requested resource not found: Table: {} not found")
    return {"Table": {"TableName": row["name"], "TableStatus": str(row.get("status") or "ACTIVE").upper(),
                      "TableArn": f"arn:aws:dynamodb:{c.region}:{c.account}:table/{row['name']}"}}


def sqs_queue_url(c):
    row = _named(c, "sqs", "queues", "queue-name", "AWS.SimpleQueueService.NonExistentQueue",
                 "The specified queue does not exist.")
    return {"QueueUrl": f"https://sqs.{c.region}.amazonaws.com/{c.account}/{row['name']}"}


def lambda_get_function(c):
    row = _named(c, "lambda", "functions", "function-name", "ResourceNotFoundException", "Function not found: {}")
    return {"Configuration": {"FunctionName": row["name"], "Runtime": row.get("runtime"), "Handler": row.get("handler"),
                              "MemorySize": row.get("memory"), "Timeout": row.get("timeout"),
                              "FunctionArn": f"arn:aws:lambda:{c.region}:{c.account}:function:{row['name']}"}}


def _document(c, name):
    raw = c.one(name, True)
    if raw.startswith(("file://", "fileb://")):
        path = raw.split("//", 1)[1]
        text = c.shell.state.read_file(path)
        if text is None:
            raise CliError(f"\nError parsing parameter '--{name}': Unable to load paramfile {raw}: "
                           f"[Errno 2] No such file or directory: '{path}'", 252)
        raw = text
    try:
        return json.loads(raw)
    except ValueError:
        raise _api_error("MalformedPolicyDocument", c.operation, "Syntax errors in policy.") from None


def iam_create_policy(c):
    name = c.one("policy-name", True)
    c.act("create_iam_policy", {"name": name, "document": _document(c, "policy-document")})
    return {"Policy": {"PolicyName": name, "Arn": f"arn:aws:iam::{c.account}:policy/{name}"}}


def _policy_by_arn(c):
    return _find(c, "iamPolicies", c.one("policy-arn", True).rsplit("/", 1)[-1], "policy")


def iam_create_access_key(c):
    name = c.one("user-name", True)
    result = c.act("create_access_key", {"name": name}, "LimitExceeded")
    key = _find(c, "iamUsers", name, "user")["accessKeys"][-1]
    return {"AccessKey": {"UserName": name, "AccessKeyId": key["id"], "Status": key.get("status", "Active"),
                          "SecretAccessKey": result.get("secret") or "(shown once)", "CreateDate": key.get("created")}}


def iam_list_access_keys(c):
    name = c.one("user-name", True)
    return {"AccessKeyMetadata": [{"UserName": name, "AccessKeyId": k["id"], "Status": k.get("status"),
                                   "CreateDate": k.get("created")}
                                  for k in _find(c, "iamUsers", name, "user").get("accessKeys") or []]}


def iam_update_access_key(c):
    c.act("update_access_key", {"name": c.one("user-name", True), "access_key_id": c.one("access-key-id", True),
                                "status": c.one("status", True)}, "NoSuchEntity")


def iam_delete_access_key(c):
    c.act("delete_access_key", {"name": c.one("user-name", True), "access_key_id": c.one("access-key-id", True)},
          "NoSuchEntity")


# --------------------------------------------------------------------------- ec2 reads
def ec2_instances(c):
    rows = c.pick(c.rows("instances"), c.many("instance-ids"), "id", "InvalidInstanceID.NotFound", "instance ID")
    rows = _filtered(c, rows, {"instance-state-name": "state", "instance-id": "id", "instance-type": "type",
                               "vpc-id": "vpcId", "subnet-id": "subnetId", "availability-zone": "az",
                               "private-ip-address": "privateIp", "image-id": "amiId"})
    return {"Reservations": [{"ReservationId": "r-" + r["id"][2:], "OwnerId": c.account,
                              "Instances": [_instance(r, c.state)]} for r in rows]}


def ec2_status(c):
    rows = c.pick(c.rows("instances"), c.many("instance-ids"), "id", "InvalidInstanceID.NotFound", "instance ID")
    everything = bool(c.params.get("include-all-instances") is not None or c.params.get("instance-ids"))
    out = []
    for i in rows:
        if i.get("state") != "running" and not everything:
            continue
        health = "ok" if str(i.get("statusChecks")) == "2/2" else (
            "initializing" if i.get("statusChecks") == "initializing" else "impaired")
        if i.get("state") != "running":
            health = "not-applicable"
        out.append({"InstanceId": i["id"], "AvailabilityZone": i.get("az"),
                    "InstanceState": {"Code": STATE_CODES.get(i.get("state"), 16), "Name": i.get("state")},
                    "InstanceStatus": {"Status": health}, "SystemStatus": {"Status": health}})
    return {"InstanceStatuses": out}


def _ec2_list(key, result_key, ids_param, id_key, error, label, shape, fields):
    def run(c):
        rows = c.pick(c.rows(key), c.many(ids_param), id_key, error, label)
        return {result_key: [shape(c, r) for r in _filtered(c, rows, fields)]}
    return run


def _name_tag(r):
    return _tags({"Name": r["name"]} if r.get("name") else {})


ec2_vpcs = _ec2_list("vpcs", "Vpcs", "vpc-ids", "id", "InvalidVpcID.NotFound", "vpc ID", lambda c, v: {
    "VpcId": v["id"], "CidrBlock": v["cidr"], "State": v.get("state"), "IsDefault": v.get("isDefault", False),
    "InstanceTenancy": v.get("tenancy", "default"), "OwnerId": c.account, "Tags": _name_tag(v)},
    {"vpc-id": "id", "cidr": "cidr", "isDefault": "isDefault", "state": "state"})
ec2_subnets = _ec2_list("subnets", "Subnets", "subnet-ids", "id", "InvalidSubnetID.NotFound", "subnet ID", lambda c, s: {
    "SubnetId": s["id"], "VpcId": s["vpcId"], "CidrBlock": s["cidr"], "AvailabilityZone": s["az"],
    "AvailableIpAddressCount": s.get("availableIps"), "MapPublicIpOnLaunch": s.get("mapPublicIp"),
    "DefaultForAz": s.get("isDefault"), "State": "available", "Tags": _name_tag(s)},
    {"vpc-id": "vpcId", "subnet-id": "id", "availability-zone": "az", "cidr-block": "cidr"})
ec2_sgs = _ec2_list("securityGroups", "SecurityGroups", "group-ids", "id", "InvalidGroup.NotFound", "security group",
                    lambda c, g: _sg(g, c.account), {"vpc-id": "vpcId", "group-id": "id", "group-name": "name"})
ec2_route_tables = _ec2_list("routeTables", "RouteTables", "route-table-ids", "id", "InvalidRouteTableID.NotFound",
                             "routeTable ID", lambda c, t: {
    "RouteTableId": t["id"], "VpcId": t["vpcId"],
    "Routes": [{"DestinationCidrBlock": r["dest"], "State": r.get("state", "active"),
                ("NatGatewayId" if str(r["target"]).startswith("nat-") else
                 "VpcPeeringConnectionId" if str(r["target"]).startswith("pcx-") else "GatewayId"): r["target"]}
               for r in t.get("routes") or []],
    "Associations": ([{"Main": True, "RouteTableId": t["id"]}] if t.get("main") else []) +
                    [{"Main": False, "RouteTableId": t["id"], "SubnetId": s} for s in t.get("associations") or []]},
    {"vpc-id": "vpcId", "route-table-id": "id"})
ec2_igws = _ec2_list("internetGateways", "InternetGateways", "internet-gateway-ids", "id",
                     "InvalidInternetGatewayID.NotFound", "internetGateway ID", lambda c, g: {
    "InternetGatewayId": g["id"], "OwnerId": c.account, "Tags": _name_tag(g),
    "Attachments": [{"VpcId": g["vpcId"], "State": "available"}] if g.get("vpcId") else []}, {"internet-gateway-id": "id"})
ec2_nats = _ec2_list("natGateways", "NatGateways", "nat-gateway-ids", "id", "NatGatewayNotFound", "natGateway ID",
                     lambda c, n: {
    "NatGatewayId": n["id"], "SubnetId": n.get("subnetId"), "VpcId": n.get("vpcId"), "State": n.get("state", "available"),
    "NatGatewayAddresses": [{"PublicIp": n.get("publicIp"), "AllocationId": n.get("allocationId")}]},
    {"vpc-id": "vpcId", "subnet-id": "subnetId", "state": "state"})
ec2_volumes = _ec2_list("volumes", "Volumes", "volume-ids", "id", "InvalidVolume.NotFound", "volume", lambda c, v: {
    "VolumeId": v["id"], "Size": v["size"], "VolumeType": v.get("type"), "State": v.get("state"),
    "AvailabilityZone": v.get("az"), "Encrypted": v.get("encrypted", False), "CreateTime": v.get("created"),
    "Attachments": [{"InstanceId": v["attachedTo"], "Device": v.get("device"), "State": "attached", "VolumeId": v["id"]}]
    if v.get("attachedTo") else []}, {"status": "state", "volume-id": "id", "availability-zone": "az"})
ec2_snapshots = _ec2_list("snapshots", "Snapshots", "snapshot-ids", "id", "InvalidSnapshot.NotFound", "snapshot", lambda c, s: {
    "SnapshotId": s["id"], "VolumeId": s.get("volumeId"), "VolumeSize": s.get("size"), "State": s.get("state", "completed"),
    "Encrypted": s.get("encrypted", False), "Description": s.get("description", ""), "OwnerId": c.account},
    {"volume-id": "volumeId", "snapshot-id": "id"})
ec2_keys = _ec2_list("keyPairs", "KeyPairs", "key-names", "name", "InvalidKeyPair.NotFound", "key pair", lambda c, k: {
    "KeyPairId": k["id"], "KeyName": k["name"], "KeyType": k.get("type"), "KeyFingerprint": k.get("fingerprint")},
    {"key-name": "name"})
ec2_addresses = _ec2_list("elasticIps", "Addresses", "allocation-ids", "allocationId", "InvalidAllocationID.NotFound",
                          "allocation ID", lambda c, e: {
    "PublicIp": e["publicIp"], "AllocationId": e["allocationId"], "Domain": "vpc",
    **({"InstanceId": e["instanceId"], "AssociationId": e.get("associationId")} if e.get("instanceId") else {})},
    {"public-ip": "publicIp", "instance-id": "instanceId"})
ec2_images = _ec2_list("amis", "Images", "image-ids", "id", "InvalidAMIID.NotFound", "image id", lambda c, a: {
    "ImageId": a["id"], "Name": a["name"], "OwnerId": a.get("owner"), "Architecture": a.get("arch"),
    "State": "available", "Public": a.get("visibility") == "public", "Description": a.get("desc", ""),
    "CreationDate": a.get("created"), **({"DeprecationTime": a["deprecationTime"]} if a.get("deprecationTime") else {})},
    {"name": "name", "image-id": "id", "owner-id": "owner"})
ec2_nacls = _ec2_list("networkAcls", "NetworkAcls", "network-acl-ids", "id", "InvalidNetworkAclID.NotFound", "networkAcl ID",
                      lambda c, a: {
    "NetworkAclId": a["id"], "VpcId": a.get("vpcId"), "IsDefault": a.get("default", False),
    "Associations": [{"SubnetId": s, "NetworkAclId": a["id"]} for s in a.get("associations") or []],
    "Entries": [{"RuleNumber": e["rule"], "Protocol": e["protocol"], "RuleAction": e["action"], "CidrBlock": e["cidr"],
                 "Egress": egress, "PortRange": {"From": e.get("from"), "To": e.get("to")}}
                for egress, key in ((False, "inbound"), (True, "outbound")) for e in a.get(key) or []]},
    {"vpc-id": "vpcId", "network-acl-id": "id"})
ec2_endpoints = _ec2_list("vpcEndpoints", "VpcEndpoints", "vpc-endpoint-ids", "id", "InvalidVpcEndpointId.NotFound",
                          "VPC endpoint", lambda c, e: {
    "VpcEndpointId": e["id"], "VpcId": e.get("vpcId"), "ServiceName": e.get("service") or e.get("serviceName"),
    "VpcEndpointType": e.get("type"), "State": e.get("state", "available")}, {"vpc-id": "vpcId"})


def ec2_peering(c):
    return {"VpcPeeringConnections": [{
        "VpcPeeringConnectionId": p["id"], "Status": {"Code": p.get("status", "active")},
        "RequesterVpcInfo": {"VpcId": p.get("requesterVpcId") or p.get("vpcId")},
        "AccepterVpcInfo": {"VpcId": p.get("accepterVpcId") or p.get("peerVpcId")}}
        for p in c.rows("vpcPeeringConnections")]}


def ec2_transit(c):
    return {"TransitGateways": c.rows("transitGateways")}


def ec2_regions(c):
    return {"Regions": [{"RegionName": r, "Endpoint": f"ec2.{r}.amazonaws.com"}
                        for r in ("us-east-1", "us-east-2", "us-west-2", "eu-west-1", "ap-south-1", "ap-southeast-1")]}


def ec2_azs(c):
    return {"AvailabilityZones": [{"ZoneName": c.region + z, "State": "available", "RegionName": c.region} for z in "abc"]}


# --------------------------------------------------------------------------- ec2 changes
def _lifecycle(action, result_key):
    def run(c):
        ids = c.many("instance-ids", True)
        before = {i["id"]: i.get("state") for i in c.state.get("instances") or []}
        c.act(action, {"instance_ids": ids}, "InvalidInstanceID.NotFound")
        after = {i["id"]: i.get("state") for i in c.state.get("instances") or []}
        if result_key is None:
            return None
        return {result_key: [{"InstanceId": i,
                              "CurrentState": {"Code": STATE_CODES.get(after.get(i), 0), "Name": after.get(i)},
                              "PreviousState": {"Code": STATE_CODES.get(before.get(i), 0), "Name": before.get(i)}}
                             for i in ids]}
    return run


def ec2_run(c):
    tags = _tag_args(c)
    result = c.act("launch_instance", {
        "name": tags.get("Name", ""), "tags": tags, "ami_id": c.one("image-id", True),
        "instance_type": c.one("instance-type", default="t2.micro"), "count": int(c.one("count", default="1").split(":")[-1]),
        "subnet_id": c.one("subnet-id", default=""), "security_groups": c.many("security-group-ids") or None,
        "key_name": c.one("key-name", default="")})
    made = [i for i in c.state["instances"] if i["id"] in result.get("instance_ids", [])]
    return {"OwnerId": c.account, "Instances": [_instance(i, c.state) for i in made]}


def ec2_create_tags(c):
    tags = _tag_args(c)
    if not tags:
        raise CliError("\naws: error: the following arguments are required: --tags Key=...,Value=...", 252)
    for resource in c.many("resources", True):
        if not resource.startswith("i-"):
            raise _api_error("InvalidID", c.operation, f"Tagging {resource} is not available in this lab; tag instances")
        c.act("set_tags", {"instance_id": resource, "tags": tags}, "InvalidInstanceID.NotFound")


def _rule_args(c) -> dict:
    protocol = c.one("protocol", default="tcp")
    port = c.one("port", default="")
    low, _, high = port.partition("-")
    source = c.one("cidr") or c.one("source-group")
    if c.one("ip-permissions"):
        raw = c.one("ip-permissions")
        protocol = (re.search(r"IpProtocol=([^,\}]+)", raw) or [0, protocol])[1]
        low = (re.search(r"FromPort=(\d+)", raw) or [0, low])[1]
        high = (re.search(r"ToPort=(\d+)", raw) or [0, high])[1]
        found = re.search(r"CidrIp=([0-9./]+)", raw) or re.search(r"GroupId=(sg-[0-9a-z]+)", raw)
        source = found[1] if found else source
    if not source:
        raise CliError("\naws: error: one of --cidr, --source-group or --ip-permissions is required", 252)
    return {"group_id": c.one("group-id") or c.one("group-name", True), "protocol": protocol.upper(),
            "from_port": int(low or 0), "to_port": int(high or low or 65535), "port": int(low) if low else None,
            "source": source}


def _group(c, ident: str) -> dict:
    group = next((g for g in c.state.get("securityGroups") or [] if ident in (g["id"], g["name"])), None)
    if group is None:
        raise _api_error("InvalidGroup.NotFound", c.operation, f"The security group '{ident}' does not exist")
    return group


def ec2_authorize(c, direction="inbound"):
    rule = _rule_args(c)
    rule["group_id"] = _group(c, rule["group_id"])["id"]
    c.act("add_sg_rule", {**rule, "direction": direction}, "InvalidPermission.Duplicate")
    return {"Return": True}


def ec2_revoke(c, direction="inbound"):
    rule = _rule_args(c)
    group = _group(c, rule["group_id"])
    found = next((r for r in group.get(direction) or [] if r.get("source") == rule["source"]
                  and (rule["port"] is None or r.get("from") == rule["from_port"])), None)
    if found is None:
        raise _api_error("InvalidPermission.NotFound", c.operation,
                         "The specified rule does not exist in this security group.")
    c.act("remove_sg_rule", {"group_id": group["id"], "rule_id": found.get("id"), "port": found.get("from"),
                             "source": found.get("source"), "direction": direction})
    return {"Return": True}


def _new_row(c, key, before: set, id_key="id") -> dict:
    return next((r for r in c.state.get(key) or [] if r.get(id_key) not in before), {})


def _create(action, key, payload, result_key, out_id, id_key="id"):
    def run(c):
        before = {r.get(id_key) for r in c.state.get(key) or []}
        c.act(action, payload(c))
        row = _new_row(c, key, before, id_key)
        return {result_key: {out_id: row.get(id_key)}} if result_key else {out_id: row.get(id_key)}
    return run


def _simple(action, payload, code="InvalidParameterValue"):
    def run(c):
        c.act(action, payload(c), code)
    return run


def ec2_allocate(c):
    before = {e["allocationId"] for e in c.state.get("elasticIps") or []}
    c.act("allocate_eip", {}, "AddressLimitExceeded")
    row = _new_row(c, "elasticIps", before, "allocationId")
    return {"PublicIp": row.get("publicIp"), "AllocationId": row.get("allocationId"), "Domain": "vpc"}


def ec2_create_route(c):
    target = (c.one("gateway-id") or c.one("nat-gateway-id") or c.one("vpc-peering-connection-id")
              or c.one("instance-id") or c.one("transit-gateway-id"))
    if not target:
        raise CliError("\naws: error: a route target such as --gateway-id or --nat-gateway-id is required", 252)
    c.act("create_route", {"rtb_id": c.one("route-table-id", True), "dest": c.one("destination-cidr-block", True),
                           "target": target})
    return {"Return": True}


def ec2_modify_attribute(c):
    if "disable-api-termination" in c.params or "no-disable-api-termination" in c.params:
        c.act("set_termination_protection", {"instance_id": c.one("instance-id", True),
                                             "value": "disable-api-termination" in c.params})
        return None
    raise _api_error("InvalidParameterCombination", c.operation, "No attribute to modify was specified in this lab")


# --------------------------------------------------------------------------- s3
def _bucket(c, name: str, operation: str | None = None) -> dict:
    row = next((b for b in c.state.get("s3Buckets") or [] if b["name"] == name), None)
    if row is None:
        raise _api_error("NoSuchBucket", operation or c.operation, "The specified bucket does not exist")
    return row


def _s3_url(url: str) -> tuple[str, str]:
    bucket, _, key = url[5:].partition("/")
    return bucket, key


def s3_high(c, verb: str, words: list[str], flags: set) -> str:
    if verb == "ls":
        if not words:
            return "\n".join(f"{b['created'][:10]} {b['created'][11:19]} {b['name']}" for b in c.rows("s3Buckets", False))
        bucket, prefix = _s3_url(words[0]) if words[0].startswith("s3://") else (words[0], "")
        objects = [o for o in _bucket(c, bucket, "ListObjectsV2").get("objects") or [] if o["key"].startswith(prefix)]
        lines, folders = [], []
        for o in objects:
            rest = o["key"][prefix.rfind("/") + 1:]
            if "/" in rest and "--recursive" not in flags:
                folder = rest.split("/")[0] + "/"
                if folder not in folders:
                    folders.append(folder)
                continue
            name = o["key"] if "--recursive" in flags else rest
            lines.append(f"{o['modified'][:10]} {o['modified'][11:19]} {o['size']:>10} {name}")
        out = [f"{'PRE ':>31}{f}" for f in folders] + lines
        if "--summarize" in flags:
            out += ["", f"Total Objects: {len(objects)}", f"   Total Size: {sum(o['size'] for o in objects)}"]
        return "\n".join(out)
    if verb == "mb":
        name = _s3_url(words[0])[0] if words and words[0].startswith("s3://") else ""
        if not name:
            raise CliError("\n<S3Uri> must be of the form s3://bucket", 252)
        try:
            c.act("create_bucket", {"name": name, "region": c.region}, "BucketAlreadyExists")
        except CliError as exc:
            raise CliError(f"make_bucket failed: s3://{name} {str(exc).strip()}", 1) from None
        return f"make_bucket: {name}"
    if verb == "rb":
        name = _s3_url(words[0])[0]
        try:
            if _bucket(c, name, "DeleteBucket").get("objects") and "--force" not in flags:
                raise _api_error("BucketNotEmpty", "DeleteBucket", "The bucket you tried to delete is not empty")
            for o in list(_bucket(c, name).get("objects") or []):
                c.act("delete_object", {"bucket": name, "key": o["key"]})
            c.act("delete_bucket", {"name": name})
        except CliError as exc:
            raise CliError(f"remove_bucket failed: s3://{name} {str(exc).strip()}", 1) from None
        return f"remove_bucket: {name}"
    if verb == "rm":
        bucket, key = _s3_url(words[0])
        keys = [o["key"] for o in _bucket(c, bucket, "DeleteObject").get("objects") or []
                if (o["key"] == key or "--recursive" in flags and o["key"].startswith(key))]
        for k in keys:
            c.act("delete_object", {"bucket": bucket, "key": k})
        return "\n".join(f"delete: s3://{bucket}/{k}" for k in keys)
    if verb in ("cp", "mv", "sync"):
        if len(words) < 2:
            raise CliError(f"\naws: error: the following arguments are required: paths", 252)
        return _s3_copy(c, verb, words[0], words[1], flags)
    if verb == "presign":
        bucket, key = _s3_url(words[0])
        _bucket(c, bucket, "GetObject")
        return f"https://{bucket}.s3.{c.region}.amazonaws.com/{key}?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Expires=3600"
    raise CliError(f"\naws: error: argument subcommand: Invalid choice: '{verb}'", 252)


def _s3_copy(c, verb, src, dst, flags) -> str:
    st = c.shell.state
    storage = next((f.split("=", 1)[1] for f in flags if f.startswith("--storage-class=")), "STANDARD")
    if src.startswith("s3://") and not dst.startswith("s3://"):
        bucket, key = _s3_url(src)
        objects = _bucket(c, bucket, "HeadObject").get("objects") or []
        chosen = [o for o in objects if o["key"] == key or (("--recursive" in flags or verb == "sync")
                                                            and o["key"].startswith(key))]
        if not chosen:
            raise CliError(f"fatal error: An error occurred (404) when calling the HeadObject operation: Key \"{key}\" does not exist", 1)
        out = []
        for o in chosen:
            target = dst.rstrip("/") + "/" + o["key"].rsplit("/", 1)[-1] if (dst.endswith("/") or st.is_dir(st.resolve_path(dst))) else dst
            st.write_file(target, o.get("content", f"(contents of s3://{bucket}/{o['key']})\n"))
            out.append(f"download: s3://{bucket}/{o['key']} to {target}")
        return "\n".join(out)
    if dst.startswith("s3://"):
        bucket, key = _s3_url(dst)
        _bucket(c, bucket, "PutObject")
        if src.startswith("s3://"):
            sbucket, skey = _s3_url(src)
            found = next((o for o in _bucket(c, sbucket).get("objects") or [] if o["key"] == skey), None)
            if found is None:
                raise CliError(f"fatal error: An error occurred (404) when calling the HeadObject operation: Key \"{skey}\" does not exist", 1)
            items = [(key or skey.rsplit("/", 1)[-1], found.get("size", 0), src)]
        else:
            path = st.resolve_path(src)
            if st.is_dir(path):
                if "--recursive" not in flags and verb != "sync":
                    raise CliError(f"upload failed: {src} to {dst} [Errno 21] Is a directory", 1)
                prefix = path.rstrip("/") + "/"
                items = [(key.rstrip("/") + "/" + p[len(prefix):] if key else p[len(prefix):], len(n.get("content") or ""), p)
                         for p, n in st.vfs.items() if p.startswith(prefix) and isinstance(n, dict) and n.get("type") == "file"]
            else:
                content = st.read_file(src)
                if content is None:
                    raise CliError(f"\nThe user-provided path {src} does not exist.", 252)
                name = path.rsplit("/", 1)[-1]
                items = [((key + name if key.endswith("/") else key) or name, len(content), src)]
        out = []
        for k, size, source in items:
            c.act("put_object", {"bucket": bucket, "key": k, "size": size, "storage_class": storage})
            out.append(f"{'copy' if source.startswith('s3://') else 'upload'}: {source} to s3://{bucket}/{k}")
            if verb == "mv":
                if source.startswith("s3://"):
                    b, k2 = _s3_url(source)
                    c.act("delete_object", {"bucket": b, "key": k2})
                else:
                    node = st.vfs.pop(st.resolve_path(source), None)
                    if node is not None:
                        parent = st.vfs.get(st.resolve_path(source).rsplit("/", 1)[0] or "/")
                        if parent:
                            parent.get("entries", {}).pop(st.resolve_path(source).rsplit("/", 1)[-1], None)
        return "\n".join(out)
    raise CliError("\nusage: aws s3 cp <LocalPath> <S3Uri> or <S3Uri> <LocalPath> or <S3Uri> <S3Uri>", 252)


def s3_create_bucket(c):
    name = c.one("bucket", True)
    c.act("create_bucket", {"name": name, "region": c.region}, "BucketAlreadyExists")
    return {"Location": f"/{name}"}


def s3_objects(c):
    bucket = _bucket(c, c.one("bucket", True))
    prefix = c.one("prefix", default="")
    rows = [{"Key": o["key"], "Size": o["size"], "LastModified": o.get("modified"), "StorageClass": o.get("storageClass")}
            for o in bucket.get("objects") or [] if o["key"].startswith(prefix)]
    return {"Contents": rows, "KeyCount": len(rows)} if rows else {"KeyCount": 0}


def s3_object_versions(c):
    bucket = _bucket(c, c.one("bucket", True))
    prefix = c.one("prefix", default="")
    current = bucket.get("objects") or []
    rows = [(o, True) for o in current if o["key"].startswith(prefix)]
    live = {o["key"] for o in current}
    seen: set = set()
    for o in reversed(bucket.get("noncurrent") or []):
        if o["key"].startswith(prefix):
            rows.append((o, o["key"] not in live and o["key"] not in seen))
            seen.add(o["key"])
    out = {}
    versions = [{"Key": o["key"], "VersionId": o.get("versionId") or "null", "IsLatest": latest, "Size": o.get("size"),
                 "LastModified": o.get("modified")} for o, latest in rows if not o.get("marker")]
    markers = [{"Key": o["key"], "VersionId": o["versionId"], "IsLatest": latest, "LastModified": o.get("modified")}
               for o, latest in rows if o.get("marker")]
    if versions:
        out["Versions"] = versions
    if markers:
        out["DeleteMarkers"] = markers
    return out


def s3_delete_object(c):
    _bucket(c, c.one("bucket", True))
    c.act("delete_object", {"bucket": c.one("bucket"), "key": c.one("key", True), "version_id": c.one("version-id")}, "NoSuchVersion")


def s3_head_bucket(c):
    _bucket(c, c.one("bucket", True))


def _patch(c, patch: dict):
    name = c.one("bucket", True)
    _bucket(c, name)
    c.act("update_bucket", {"name": name, "patch": patch})


def s3_put_versioning(c):
    raw = c.one("versioning-configuration", True)
    m = re.search(r"Status\W+(Enabled|Suspended)", raw)
    if not m:
        raise _api_error("MalformedXML", c.operation, "Status must be Enabled or Suspended")
    _patch(c, {"versioning": m.group(1) == "Enabled"})


def s3_get_versioning(c):
    return {"Status": "Enabled"} if _bucket(c, c.one("bucket", True)).get("versioning") else {}


_PAB_BLOCKED = "Bucket and objects not public"


def s3_put_pab(c):
    raw = c.one("public-access-block-configuration", True)
    settings = {k: v.lower() == "true" for k, v in re.findall(r"(\w+)\"?\s*[=:]\s*(true|false)", raw, re.I)}
    blocked = all(settings.get(k) for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets"))
    if c.state.get("graded"):  # graded accounts refuse summary-field edits: use the real operation
        c.act("put_public_access_block", {"bucket": c.one("bucket", True), **settings})
        return
    _patch(c, {"publicAccess": _PAB_BLOCKED if blocked else "Objects can be public", "publicAccessBlock": settings})


def s3_get_pab(c):
    bucket = _bucket(c, c.one("bucket", True))
    settings = bucket.get("publicAccessBlock")
    if settings is None:
        value = bucket.get("publicAccess") == _PAB_BLOCKED
        settings = {k: value for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")}
    return {"PublicAccessBlockConfiguration": settings}


def s3_put_encryption(c):
    raw = c.one("server-side-encryption-configuration", True)
    _patch(c, {"encryption": "SSE-KMS" if "aws:kms" in raw else "SSE-S3"})


def s3_get_encryption(c):
    bucket = _bucket(c, c.one("bucket", True))
    if bucket.get("encryption") in (None, "None"):
        raise _api_error("ServerSideEncryptionConfigurationNotFoundError", c.operation,
                         "The server side encryption configuration was not found")
    algorithm = "aws:kms" if bucket["encryption"] == "SSE-KMS" else "AES256"
    return {"ServerSideEncryptionConfiguration": {"Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": algorithm}}]}}


def s3_get_policy(c):
    bucket = _bucket(c, c.one("bucket", True))
    if not bucket.get("policy"):
        raise _api_error("NoSuchBucketPolicy", c.operation, "The bucket policy does not exist")
    return {"Policy": json.dumps(bucket["policy"])}


def s3_put_policy(c):
    if c.state.get("graded"):
        c.act("put_bucket_policy", {"bucket": c.one("bucket", True), "policy": _document(c, "policy")}, "MalformedPolicy")
        return
    _patch(c, {"policy": _document(c, "policy")})


def s3_put_lifecycle(c):
    doc = _document(c, "lifecycle-configuration")
    rules = [{"id": r.get("ID"), "status": r.get("Status"), "prefix": (r.get("Filter") or {}).get("Prefix", ""),
              "transitions": [{"days": t.get("Days"), "storageClass": t.get("StorageClass")} for t in r.get("Transitions") or []],
              "expiration": r.get("Expiration"),
              "abortIncompleteMultipartUpload": {"daysAfterInitiation": (r.get("AbortIncompleteMultipartUpload") or {}).get("DaysAfterInitiation")}
              if r.get("AbortIncompleteMultipartUpload") else None} for r in doc.get("Rules") or []]
    c.act("put_bucket_lifecycle", {"bucket": c.one("bucket", True), "rules": rules})


# --------------------------------------------------------------------------- monitoring, scaling, load balancing
def cw_alarms(c):
    rows = c.pick(c.rows("cwAlarms"), [], "name", "ResourceNotFound", "alarm")
    wanted = c.many("alarm-names")
    state = c.one("state-value")
    return {"MetricAlarms": [{"AlarmName": a["name"], "MetricName": a.get("metric"), "Namespace": a.get("namespace"),
                              "StateValue": a.get("state"), "Threshold": a.get("threshold")}
                             for a in rows if (not wanted or a["name"] in wanted) and (not state or a.get("state") == state)]}


def cw_metrics(c):
    namespace = c.one("namespace")
    rows = [{"Namespace": "AWS/EC2", "MetricName": m, "Dimensions": [{"Name": "InstanceId", "Value": i["id"]}]}
            for i in c.rows("instances") for m in ("CPUUtilization", "NetworkIn", "NetworkOut", "StatusCheckFailed")]
    return {"Metrics": [r for r in rows if not namespace or r["Namespace"] == namespace]}


def logs_groups(c):
    prefix = c.one("log-group-name-prefix", default="")
    return {"logGroups": [{"logGroupName": g["name"], "retentionInDays": g.get("retentionDays"),
                           "arn": f"arn:aws:logs:{c.region}:{c.account}:log-group:{g['name']}:*"}
                          for g in c.rows("logGroups") if g["name"].startswith(prefix)]}


def logs_create(c):
    c.act("create_log_group", {"name": c.one("log-group-name", True)})


def logs_retention(c):
    name = c.one("log-group-name", True)
    if not any(g["name"] == name for g in c.rows("logGroups")):
        raise _api_error("ResourceNotFoundException", c.operation, "The specified log group does not exist.")
    c.act("put_log_group", {"name": name, "retention_days": int(c.one("retention-in-days", True))})


def asg_groups(c):
    wanted = c.many("auto-scaling-group-names")
    return {"AutoScalingGroups": [{
        "AutoScalingGroupName": g["name"], "MinSize": g.get("min"), "MaxSize": g.get("max"),
        "DesiredCapacity": g.get("desired"), "LaunchTemplate": {"LaunchTemplateName": g.get("launchTemplate")},
        "Instances": [{"InstanceId": i, "LifecycleState": "InService", "HealthStatus": "Healthy"} for i in g.get("instanceIds") or []]}
        for g in c.rows("autoScalingGroups") if not wanted or g["name"] in wanted]}


def asg_update(c):
    name = c.one("auto-scaling-group-name", True)
    group = next((g for g in c.rows("autoScalingGroups") if g["name"] == name), None)
    if group is None:
        raise _api_error("ValidationError", c.operation, "AutoScalingGroup name not found")
    payload = {"id": group["id"], "name": name}
    for flag, key in (("min-size", "min"), ("max-size", "max"), ("desired-capacity", "desired")):
        value = c.one(flag)
        if value is not None:
            payload[key] = int(value)
    c.act("scale_asg", payload, "ValidationError")


def _lb_arn(c, lb):
    return lb["id"] if str(lb["id"]).startswith("arn:") else f"arn:aws:elasticloadbalancing:{c.region}:{c.account}:loadbalancer/app/{lb['name']}/{lb['id']}"


def elb_balancers(c):
    wanted = c.many("names")
    return {"LoadBalancers": [{"LoadBalancerName": lb["name"], "LoadBalancerArn": _lb_arn(c, lb), "DNSName": lb.get("dnsName"),
                               "Scheme": lb.get("scheme"), "Type": lb.get("type"), "VpcId": lb.get("vpcId"),
                               "State": {"Code": lb.get("state")}}
                              for lb in c.rows("loadBalancers") if not wanted or lb["name"] in wanted]}


def _tg_arn(c, t):
    return f"arn:aws:elasticloadbalancing:{c.region}:{c.account}:targetgroup/{t['name']}/{t['id']}"


def elb_target_groups(c):
    return {"TargetGroups": [{"TargetGroupName": t["name"], "TargetGroupArn": _tg_arn(c, t), "Protocol": t.get("protocol"),
                              "Port": t.get("port"), "VpcId": t.get("vpcId"), "HealthCheckPath": t.get("healthCheckPath")}
                             for t in c.rows("targetGroups")]}


def elb_health(c):
    arn = c.one("target-group-arn", True)
    group = next((t for t in c.rows("targetGroups") if arn in (_tg_arn(c, t), t["id"], t["name"])), None)
    if group is None:
        raise _api_error("TargetGroupNotFound", c.operation, "One or more target groups not found")
    states = {i["id"]: i.get("state") for i in c.state.get("instances") or []}
    return {"TargetHealthDescriptions": [
        {"Target": {"Id": t, "Port": group.get("port")},
         "TargetHealth": {"State": "healthy"} if states.get(t) == "running" else
         {"State": "unused", "Reason": "Target.InvalidState"}} for t in group.get("targets") or []]}


# --------------------------------------------------------------------------- services listed from the account inventory
def _listing(result_key, rows, shape):
    def run(c):
        return {result_key: [shape(c, r) for r in rows(c)]}
    return run


def _generic(service, kind):
    return lambda c: c.generic(service, kind)


def _names(result_key, service, kind):
    return lambda c: {result_key: [r["name"] for r in c.generic(service, kind)]}


def lambda_invoke(c):
    result = c.act("invoke_lambda", {"name": c.one("function-name", True)}, "ResourceNotFoundException")
    return {"StatusCode": 200, "ExecutedVersion": "$LATEST", **({"Message": result["message"]} if result.get("message") else {})}


def _empty(result_key):
    def run(c):
        c.state  # noqa: B018
        return {result_key: c.rows(result_key)}
    return run


OPERATIONS: dict[tuple[str, str], object] = {
    ("sts", "get-caller-identity"): sts_identity, ("sts", "assume-role"): sts_assume,
    ("iam", "list-users"): _listing("Users", lambda c: c.state.get("iamUsers") or [], _user),
    ("iam", "get-user"): iam_get_user, ("iam", "create-user"): iam_create_user, ("iam", "delete-user"): iam_delete_user,
    ("iam", "list-roles"): _listing("Roles", lambda c: c.state.get("iamRoles") or [], _role),
    ("iam", "get-role"): lambda c: {"Role": _role(c, _find(c, "iamRoles", c.one("role-name", True), "role"))},
    ("iam", "create-role"): iam_create_role, ("iam", "create-group"): iam_create_group,
    ("dynamodb", "describe-table"): dynamodb_describe_table, ("sqs", "get-queue-url"): sqs_queue_url,
    ("lambda", "get-function"): lambda_get_function,
    ("iam", "list-groups"): _listing("Groups", lambda c: c.state.get("iamGroups") or [], lambda c, g: {
        "GroupName": g["name"], "GroupId": g.get("id"), "Arn": f"arn:aws:iam::{c.account}:group/{g['name']}"}),
    ("iam", "list-policies"): _listing("Policies", lambda c: c.state.get("iamPolicies") or [], lambda c, p: {
        "PolicyName": p["name"], "Arn": _policy_arn(c, p), "AttachmentCount": p.get("attached", 0), "DefaultVersionId": "v1"}),
    ("iam", "get-policy"): lambda c: (lambda p: {"Policy": {"PolicyName": p["name"], "Arn": _policy_arn(c, p),
                                                            "DefaultVersionId": "v1", "Description": p.get("description", "")}})(_policy_by_arn(c)),
    ("iam", "get-policy-version"): lambda c: {"PolicyVersion": {"Document": _policy_by_arn(c).get("document"), "VersionId": "v1", "IsDefaultVersion": True}},
    ("iam", "create-policy"): iam_create_policy,
    ("iam", "attach-user-policy"): iam_attach_user_policy, ("iam", "detach-user-policy"): iam_detach_user_policy,
    ("iam", "add-user-to-group"): iam_add_user_to_group, ("iam", "remove-user-from-group"): iam_remove_user_from_group,
    ("iam", "list-groups-for-user"): iam_list_groups_for_user,
    ("iam", "delete-user-policy"): iam_delete_user_policy,
    ("iam", "delete-login-profile"): iam_delete_login_profile,
    ("iam", "delete-role"): iam_delete_role, ("iam", "delete-group"): iam_delete_group,
    ("iam", "delete-policy"): iam_delete_policy,
    ("iam", "attach-role-policy"): _entity_policy("attach_role_policy", "role"),
    ("iam", "detach-role-policy"): _entity_policy("detach_role_policy", "role"),
    ("iam", "attach-group-policy"): _entity_policy("attach_group_policy", "group"),
    ("iam", "detach-group-policy"): _entity_policy("detach_group_policy", "group"),
    ("iam", "list-attached-group-policies"): lambda c: {"AttachedPolicies": _attached(
        c, _find(c, "iamGroups", c.one("group-name", True), "group").get("policies") or [])},
    ("elbv2", "delete-load-balancer"): elb_delete_balancer, ("elbv2", "delete-target-group"): elb_delete_target_group,
    ("autoscaling", "delete-auto-scaling-group"): asg_delete,
    ("rds", "modify-db-instance"): rds_modify, ("rds", "delete-db-instance"): rds_delete,
    ("iam", "list-attached-user-policies"): lambda c: {"AttachedPolicies": _attached(
        c, _find(c, "iamUsers", c.one("user-name", True), "user").get("policies") or [])},
    ("iam", "list-attached-role-policies"): lambda c: {"AttachedPolicies": _attached(
        c, _find(c, "iamRoles", c.one("role-name", True), "role").get("policies") or [])},
    ("iam", "create-access-key"): iam_create_access_key, ("iam", "list-access-keys"): iam_list_access_keys,
    ("iam", "update-access-key"): iam_update_access_key, ("iam", "delete-access-key"): iam_delete_access_key,

    ("ec2", "describe-instances"): ec2_instances, ("ec2", "describe-instance-status"): ec2_status,
    ("ec2", "describe-vpcs"): ec2_vpcs, ("ec2", "describe-subnets"): ec2_subnets,
    ("ec2", "describe-security-groups"): ec2_sgs, ("ec2", "describe-route-tables"): ec2_route_tables,
    ("ec2", "describe-internet-gateways"): ec2_igws, ("ec2", "describe-nat-gateways"): ec2_nats,
    ("ec2", "describe-volumes"): ec2_volumes, ("ec2", "describe-snapshots"): ec2_snapshots,
    ("ec2", "describe-key-pairs"): ec2_keys, ("ec2", "describe-addresses"): ec2_addresses,
    ("ec2", "describe-images"): ec2_images, ("ec2", "describe-network-acls"): ec2_nacls,
    ("ec2", "describe-vpc-endpoints"): ec2_endpoints, ("ec2", "describe-vpc-peering-connections"): ec2_peering,
    ("ec2", "describe-transit-gateways"): ec2_transit, ("ec2", "describe-regions"): ec2_regions,
    ("ec2", "describe-availability-zones"): ec2_azs,
    ("ec2", "start-instances"): _lifecycle("start_instance", "StartingInstances"),
    ("ec2", "stop-instances"): _lifecycle("stop_instance", "StoppingInstances"),
    ("ec2", "reboot-instances"): _lifecycle("reboot_instance", None),
    ("ec2", "terminate-instances"): _lifecycle("terminate_instance", "TerminatingInstances"),
    ("ec2", "run-instances"): ec2_run, ("ec2", "create-tags"): ec2_create_tags,
    ("ec2", "modify-instance-attribute"): ec2_modify_attribute,
    ("ec2", "authorize-security-group-ingress"): ec2_authorize, ("ec2", "revoke-security-group-ingress"): ec2_revoke,
    ("ec2", "authorize-security-group-egress"): lambda c: ec2_authorize(c, "outbound"),
    ("ec2", "revoke-security-group-egress"): lambda c: ec2_revoke(c, "outbound"),
    ("ec2", "create-security-group"): _create("create_security_group", "securityGroups", lambda c: {
        "name": c.one("group-name", True), "description": c.one("description", True), "vpc_id": c.one("vpc-id")}, None, "GroupId"),
    ("ec2", "delete-security-group"): _simple("delete_security_group", lambda c: {"group_id": c.one("group-id") or c.one("group-name", True)}, "DependencyViolation"),
    ("ec2", "create-vpc"): _create("create_vpc", "vpcs", lambda c: {"cidr": c.one("cidr-block", True), "name": _tag_args(c).get("Name")}, "Vpc", "VpcId"),
    ("ec2", "delete-vpc"): _simple("delete_vpc", lambda c: {"vpc_id": c.one("vpc-id", True), "api": True}, "DependencyViolation"),
    ("ec2", "create-subnet"): _create("create_subnet", "subnets", lambda c: {"vpc_id": c.one("vpc-id", True), "cidr": c.one("cidr-block", True), "az": c.one("availability-zone")}, "Subnet", "SubnetId"),
    ("ec2", "delete-subnet"): _simple("delete_subnet", lambda c: {"subnet_id": c.one("subnet-id", True)}, "DependencyViolation"),
    ("ec2", "create-volume"): _create("create_volume", "volumes", lambda c: {"az": c.one("availability-zone", True), "size": c.one("size", default="" if c.one("snapshot-id") else "8"), "volume_type": c.one("volume-type"), "encrypted": "encrypted" in c.params, "snapshot_id": c.one("snapshot-id")}, None, "VolumeId"),
    ("ec2", "attach-volume"): _simple("attach_volume", lambda c: {"volume_id": c.one("volume-id", True), "instance_id": c.one("instance-id", True), "device": c.one("device", True)}),
    ("ec2", "detach-volume"): _simple("detach_volume", lambda c: {"volume_id": c.one("volume-id", True), "api": True}),
    ("ec2", "delete-volume"): _simple("delete_volume", lambda c: {"volume_id": c.one("volume-id", True)}, "VolumeInUse"),
    ("ec2", "create-snapshot"): _create("create_snapshot", "snapshots", lambda c: {"volume_id": c.one("volume-id", True), "description": c.one("description")}, None, "SnapshotId"),
    ("ec2", "delete-snapshot"): _simple("delete_snapshot", lambda c: {"snapshot_id": c.one("snapshot-id", True)}, "InvalidSnapshot.InUse"),
    ("ec2", "allocate-address"): ec2_allocate,
    ("ec2", "associate-address"): _simple("associate_eip", lambda c: {"allocation_id": c.one("allocation-id", True), "instance_id": c.one("instance-id", True)}),
    ("ec2", "disassociate-address"): _simple("disassociate_eip", lambda c: {"allocation_id": c.one("allocation-id") or next((e["allocationId"] for e in c.state.get("elasticIps") or [] if e.get("associationId") == c.one("association-id", True)), "")}),
    ("ec2", "release-address"): _simple("release_eip", lambda c: {"allocation_id": c.one("allocation-id", True)}),
    ("ec2", "create-internet-gateway"): _create("create_internet_gateway", "internetGateways", lambda c: {"name": _tag_args(c).get("Name")}, "InternetGateway", "InternetGatewayId"),
    ("ec2", "attach-internet-gateway"): _simple("attach_internet_gateway", lambda c: {"igw_id": c.one("internet-gateway-id", True), "vpc_id": c.one("vpc-id", True)}),
    ("ec2", "detach-internet-gateway"): _simple("detach_internet_gateway", lambda c: {"igw_id": c.one("internet-gateway-id", True), "vpc_id": c.one("vpc-id", True)}),
    ("ec2", "delete-internet-gateway"): _simple("delete_internet_gateway", lambda c: {"igw_id": c.one("internet-gateway-id", True)}, "DependencyViolation"),
    ("ec2", "create-route-table"): _create("create_route_table", "routeTables", lambda c: {"vpc_id": c.one("vpc-id", True)}, "RouteTable", "RouteTableId"),
    ("ec2", "create-route"): ec2_create_route,
    ("ec2", "associate-route-table"): _simple("associate_route_table", lambda c: {"rtb_id": c.one("route-table-id", True), "subnet_id": c.one("subnet-id", True)}),
    ("ec2", "delete-route-table"): _simple("delete_route_table", lambda c: {"rtb_id": c.one("route-table-id", True)}, "DependencyViolation"),
    ("ec2", "create-nat-gateway"): _create("create_nat_gateway", "natGateways", lambda c: {"subnet_id": c.one("subnet-id", True), "allocation_id": c.one("allocation-id")}, "NatGateway", "NatGatewayId"),
    ("ec2", "delete-nat-gateway"): _simple("delete_nat_gateway", lambda c: {"nat_id": c.one("nat-gateway-id", True)}, "NatGatewayNotFound"),
    ("ec2", "create-vpc-endpoint"): _create("create_vpc_endpoint", "vpcEndpoints", lambda c: {"vpc_id": c.one("vpc-id", True), "service": c.one("service-name", True), "type": c.one("vpc-endpoint-type", default="Gateway")}, "VpcEndpoint", "VpcEndpointId"),
    ("ec2", "create-key-pair"): _create("create_key_pair", "keyPairs", lambda c: {"name": c.one("key-name", True), "type": c.one("key-type", default="rsa")}, None, "KeyPairId"),
    ("ec2", "delete-key-pair"): _simple("delete_key_pair", lambda c: {"name": c.one("key-name", True)}),
    ("ec2", "create-image"): _create("create_image", "amis", lambda c: {"instance_id": c.one("instance-id", True), "name": c.one("name", True)}, None, "ImageId"),
    ("ec2", "deregister-image"): _simple("deregister_image", lambda c: {"ami_id": c.one("image-id", True)}, "InvalidAMIID.NotFound"),

    ("s3api", "list-buckets"): lambda c: {"Buckets": [{"Name": b["name"], "CreationDate": b["created"]} for b in c.rows("s3Buckets", False)], "Owner": {"ID": c.account}},
    ("s3api", "create-bucket"): s3_create_bucket, ("s3api", "head-bucket"): s3_head_bucket,
    ("s3api", "list-object-versions"): s3_object_versions, ("s3api", "delete-object"): s3_delete_object,
    ("s3api", "list-objects-v2"): s3_objects, ("s3api", "list-objects"): s3_objects,
    ("s3api", "delete-bucket"): lambda c: (_bucket(c, c.one("bucket", True)), c.act("delete_bucket", {"name": c.one("bucket")}, "BucketNotEmpty"))[0] and None,
    ("s3api", "put-bucket-versioning"): s3_put_versioning, ("s3api", "get-bucket-versioning"): s3_get_versioning,
    ("s3api", "put-public-access-block"): s3_put_pab, ("s3api", "get-public-access-block"): s3_get_pab,
    ("s3api", "put-bucket-encryption"): s3_put_encryption, ("s3api", "get-bucket-encryption"): s3_get_encryption,
    ("s3api", "get-bucket-policy"): s3_get_policy, ("s3api", "put-bucket-policy"): s3_put_policy,
    ("s3api", "delete-bucket-policy"): lambda c: _patch(c, {"policy": None}),
    ("s3api", "put-bucket-lifecycle-configuration"): s3_put_lifecycle,
    ("s3api", "get-bucket-lifecycle-configuration"): lambda c: {"Rules": _bucket(c, c.one("bucket", True)).get("lifecycleRules") or []},

    ("cloudwatch", "describe-alarms"): cw_alarms, ("cloudwatch", "list-metrics"): cw_metrics,
    ("cloudwatch", "list-dashboards"): lambda c: {"DashboardEntries": c.rows("cwDashboards")},
    ("logs", "describe-log-groups"): logs_groups, ("logs", "create-log-group"): logs_create,
    ("logs", "put-retention-policy"): logs_retention,
    ("autoscaling", "describe-auto-scaling-groups"): asg_groups, ("autoscaling", "update-auto-scaling-group"): asg_update,
    ("autoscaling", "set-desired-capacity"): asg_update, ("autoscaling", "describe-policies"): _empty("scalingPolicies"),
    ("elbv2", "describe-load-balancers"): elb_balancers, ("elbv2", "describe-target-groups"): elb_target_groups,
    ("elbv2", "describe-target-health"): elb_health,
    ("lambda", "list-functions"): _listing("Functions", _generic("lambda", "functions"), lambda c, f: {
        "FunctionName": f["name"], "Runtime": f.get("runtime"), "Handler": f.get("handler"), "MemorySize": f.get("memory"),
        "Timeout": f.get("timeout"), "State": f.get("status"), "FunctionArn": f"arn:aws:lambda:{c.region}:{c.account}:function:{f['name']}"}),
    ("lambda", "invoke"): lambda_invoke, ("lambda", "list-event-source-mappings"): _empty("EventSourceMappings"),
    ("rds", "describe-db-instances"): _listing("DBInstances", lambda c: c.pick(
        c.generic("rds", "databases"), c.many("db-instance-identifier"), "name", "DBInstanceNotFound", "DB instance"),
        lambda c, d: {
        "DBInstanceIdentifier": d["name"], "Engine": str(d.get("engine", "")).split()[0].lower(),
        "DBInstanceClass": d.get("class"), "DBInstanceStatus": d.get("status"), "AllocatedStorage": d.get("storage"),
        "Endpoint": {"Address": str(d.get("endpoint", "")).split(":")[0], "Port": int(str(d.get("endpoint", ":5432")).split(":")[-1] or 5432)}}),
    ("rds", "reboot-db-instance"): _simple("reboot_rds", lambda c: {"name": c.one("db-instance-identifier", True)}, "DBInstanceNotFound"),
    ("rds", "describe-db-snapshots"): _empty("DBSnapshots"), ("rds", "describe-db-clusters"): _empty("DBClusters"),
    ("rds", "describe-db-cluster-snapshots"): _empty("DBClusterSnapshots"),
    ("dynamodb", "list-tables"): _names("TableNames", "dynamodb", "tables"),
    ("eks", "list-clusters"): _names("clusters", "eks", "clusters"),
    ("eks", "describe-cluster"): lambda c: {"cluster": next(({"name": k["name"], "version": k.get("version"), "status": str(k.get("status", "")).upper()}
                                                            for k in c.generic("eks", "clusters") if k["name"] == c.one("name", True)), None) or _raise(c, "ResourceNotFoundException", f"No cluster found for name: {c.one('name')}.")},
    ("ecs", "list-clusters"): lambda c: {"clusterArns": [f"arn:aws:ecs:{c.region}:{c.account}:cluster/{k['name']}" for k in c.generic("ecs", "clusters")]},
}

# --------------------------------------------------------------------------- route53 / sns / sqs / secrets
def _named(c, service, kind, wanted, code, label):
    """One generic resource by name, id, ARN or URL. A miss is an error: nothing is created implicitly."""
    text = str(wanted or "")
    tail = text.rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    row = next((r for r in c.generic(service, kind) if text in (r.get("name"), r.get("id")) or tail in (r.get("name"), r.get("id"))), None)
    if row is None:
        raise _api_error(code, c.operation, f"The {label} '{text}' does not exist")
    return row


def _zone(c):
    wanted = str(c.one("hosted-zone-id", True)).rsplit("/", 1)[-1]
    return _named(c, "route53", "hosted-zones", wanted, "NoSuchHostedZone", "hosted zone")


def route53_create_zone(c):
    name = c.one("name", True).rstrip(".")
    c.act("create_hosted_zone", {"name": name}, "HostedZoneAlreadyExists")
    row = _named(c, "route53", "hosted-zones", name, "NoSuchHostedZone", "hosted zone")
    return {"HostedZone": {"Id": f"/hostedzone/{row['id']}", "Name": f"{name}."}}


def route53_records(c):
    zone = _zone(c)
    return {"ResourceRecordSets": [
        {"Name": f"{r['name']}.{zone['name']}.", "Type": r.get("type"), "TTL": r.get("ttl"),
         "ResourceRecords": [{"Value": r.get("value")}]} for r in zone.get("recordSets") or []]}


def route53_change(c):
    zone = _zone(c)
    try:
        changes = json.loads(c.one("change-batch", True))["Changes"]
        parsed = []
        for change in changes:
            record = change["ResourceRecordSet"]
            verb = change["Action"].upper()
            if verb not in ("CREATE", "UPSERT", "DELETE"):
                raise ValueError(verb)
            values = record.get("ResourceRecords") or [{}]
            parsed.append((verb, {"zone_id": zone["id"], "record_name": record["Name"], "type": record["Type"],
                                  "value": values[0].get("Value"), "ttl": record.get("TTL")}))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise CliError("\nError parsing parameter '--change-batch': expected {\"Changes\":[{\"Action\",\"ResourceRecordSet\"}]}", 252) from None
    for verb, payload in parsed:
        c.act("delete_route53_record" if verb == "DELETE" else "upsert_route53_record", payload, "InvalidChangeBatch")
    return {"ChangeInfo": {"Id": f"/change/{zone['id']}", "Status": "INSYNC"}}


def sns_create_topic(c):
    name = c.one("name", True)
    if not any(t.get("name") == name for t in c.generic("sns", "topics")):
        c.act("create_sns_topic", {"name": name})
    return {"TopicArn": f"arn:aws:sns:{c.region}:{c.account}:{name}"}


def sns_publish(c):
    topic = _named(c, "sns", "topics", c.one("topic-arn", True), "NotFound", "topic")
    c.one("message", True)
    c.act("publish_sns", {"id": topic.get("id"), "name": topic["name"], "message": c.one("message")})
    return {"MessageId": f"{topic.get('id')}-{int(topic.get('published') or 0) + 1}"}


def _queue_url(c, name):
    return f"https://sqs.{c.region}.amazonaws.com/{c.account}/{name}"


def sqs_create_queue(c):
    name = c.one("queue-name", True)
    if not any(q.get("name") == name for q in c.generic("sqs", "queues")):
        c.act("create_sqs_queue", {"name": name})
    return {"QueueUrl": _queue_url(c, name)}


def _queue(c):
    return _named(c, "sqs", "queues", c.one("queue-url", True), "AWS.SimpleQueueService.NonExistentQueue", "queue")


def sqs_send(c):
    queue = _queue(c)
    c.one("message-body", True)
    c.act("send_sqs", {"id": queue.get("id"), "name": queue["name"]})
    return {"MessageId": f"{queue.get('id')}-{int(queue.get('messages') or 0) + 1}"}


def sqs_receive(c):
    queue = _queue(c)
    result = c.act("receive_sqs", {"id": queue.get("id"), "name": queue["name"], "max": c.one("max-number-of-messages", default=1)})
    # The simulation counts messages; it does not keep their bodies.
    return {"Messages": [{"MessageId": f"{queue.get('id')}-{n + 1}"} for n in range(int(result.get("count") or 0))]}


def sqs_purge(c):
    queue = _queue(c)
    c.act("purge_sqs", {"id": queue.get("id"), "name": queue["name"]})


def secrets_get(c):
    secret = _named(c, "secretsmanager", "secrets", c.one("secret-id", True), "ResourceNotFoundException", "secret")
    result = c.act("get_secret_value", {"id": secret.get("id"), "name": secret["name"]})
    return {"Name": secret["name"], "SecretString": result.get("value")}


def secrets_create(c):
    name = c.one("name", True)
    c.act("create_secret", {"name": name, "description": c.one("description")}, "ResourceExistsException")
    return {"Name": name, "ARN": f"arn:aws:secretsmanager:{c.region}:{c.account}:secret:{name}"}


OPERATIONS.update({
    ("route53", "create-hosted-zone"): route53_create_zone,
    ("route53", "list-resource-record-sets"): route53_records,
    ("route53", "change-resource-record-sets"): route53_change,
    ("sns", "create-topic"): sns_create_topic, ("sns", "publish"): sns_publish,
    ("sqs", "create-queue"): sqs_create_queue, ("sqs", "send-message"): sqs_send,
    ("sqs", "receive-message"): sqs_receive, ("sqs", "purge-queue"): sqs_purge,
    ("secretsmanager", "create-secret"): secrets_create, ("secretsmanager", "get-secret-value"): secrets_get,
})

# Services the account can hold but this lab's world starts empty: real (empty) answers, never an invented resource.
for _service, _op, _service_key, _kind, _result in (
    ("route53", "list-hosted-zones", "route53", "hosted-zones", "HostedZones"),
    ("route53", "list-health-checks", "route53", "health-checks", "HealthChecks"),
    ("cloudfront", "list-distributions", "cloudfront", "distributions", "Items"),
    ("cloudtrail", "describe-trails", "cloudtrail", "trails", "trailList"),
    ("kms", "list-keys", "kms", "keys", "Keys"), ("kms", "list-aliases", "kms", "aliases", "Aliases"),
    ("acm", "list-certificates", "acm", "certificates", "CertificateSummaryList"),
    ("sqs", "list-queues", "sqs", "queues", "QueueUrls"), ("sns", "list-topics", "sns", "topics", "Topics"),
    ("secretsmanager", "list-secrets", "secretsmanager", "secrets", "SecretList"),
    ("wafv2", "list-web-acls", "waf", "web-acls", "WebACLs"),
    ("ssm", "describe-parameters", "systemsmanager", "parameters", "Parameters"),
    ("redshift", "describe-clusters", "redshift", "clusters", "Clusters"),
    ("guardduty", "list-detectors", "guardduty", "detectors", "DetectorIds"),
    ("glue", "get-jobs", "glue", "jobs", "Jobs"), ("glue", "get-databases", "glue", "databases", "DatabaseList"),
    ("elasticache", "describe-cache-clusters", "elasticache", "clusters", "CacheClusters"),
    ("efs", "describe-file-systems", "efs", "filesystems", "FileSystems"),
    ("ecr", "describe-repositories", "ecr", "repositories", "repositories"),
    ("cloudformation", "describe-stacks", "cloudformation", "stacks", "Stacks"),
):
    OPERATIONS[(_service, _op)] = (lambda s, k, r: lambda c: {r: [
        {"Name": row.get("name"), "Id": row.get("id"), "Status": row.get("status")} for row in c.generic(s, k)]})(
        _service_key, _kind, _result)


def ssm_instances(c):
    return {"InstanceInformationList": [{"InstanceId": i["id"], "PingStatus": "Online", "PlatformType": "Linux"}
                                        for i in c.rows("instances") if i.get("state") == "running" and i.get("iamRole")]}


def cloudtrail_events(c):
    return {"Events": [{"EventTime": e.get("time") or e.get("timestamp"), "EventName": e.get("message") or e.get("text")}
                       for e in (c.state.get("events") or [])[:20]]}


OPERATIONS[("ssm", "describe-instance-information")] = ssm_instances
OPERATIONS[("cloudtrail", "lookup-events")] = cloudtrail_events

_S3_VERBS = ("ls", "cp", "mv", "rm", "mb", "rb", "sync", "presign")


def _raise(c, code, message):
    raise _api_error(code, c.operation, message)


# --------------------------------------------------------------------------- command line
def _parse(args: list[str]) -> tuple[list[str], dict[str, list[str]]]:
    words, params, i = [], {}, 0
    while i < len(args):
        a = args[i]
        if a.startswith("--"):
            name, eq, value = a[2:].partition("=")
            values = [value] if eq else []
            i += 1
            while not eq and i < len(args) and not args[i].startswith("--"):
                values.append(args[i])
                i += 1
            params.setdefault(name, []).extend(values)
        else:
            words.append(a)
            i += 1
    return words, params


def _scalar(value) -> str:
    return "None" if value is None else ("True" if value is True else "False" if value is False else str(value))


def _text(value, label: str = "") -> list[str]:
    if isinstance(value, dict):
        flat = [_scalar(v) for _, v in sorted(value.items()) if not isinstance(v, (dict, list))]
        lines = ["\t".join(([label.upper()] if label else []) + flat)] if flat else []
        for key, v in sorted(value.items()):
            if isinstance(v, (dict, list)):
                lines += _text(v, key)
        return lines
    if isinstance(value, list):
        if all(not isinstance(v, (dict, list)) for v in value):
            return ["\t".join(([label.upper()] if label else []) + [_scalar(v) for v in value])] if value else []
        lines = []
        for v in value:
            lines += _text(v, label)
        return lines
    return [_scalar(value)]


def _table(value, title: str) -> str:
    rows = value
    if isinstance(rows, dict):
        lists = [v for v in rows.values() if isinstance(v, list)]
        rows = lists[0] if len(lists) == 1 else [rows]
    if not isinstance(rows, list):
        rows = [rows]
    flat = []
    for row in rows:
        if isinstance(row, list) and row and all(isinstance(x, list) for x in row):
            flat += row
        else:
            flat.append(row)
    header, body = [], []
    if flat and all(isinstance(r, dict) for r in flat):
        header = [k for k, v in flat[0].items() if not isinstance(v, (dict, list))]
        body = [[_scalar(r.get(k)) for k in header] for r in flat]
    else:
        body = [[_scalar(x) for x in r] if isinstance(r, list) else [_scalar(r)] for r in flat]
    columns = max([len(header)] + [len(r) for r in body] + [1])
    body = [r + [""] * (columns - len(r)) for r in body]
    widths = [max([len(header[i]) if i < len(header) else 0] + [len(r[i]) for r in body]) for i in range(columns)]
    inner = max(sum(widths) + 5 * columns - 1, len(title) + 4)
    widths[-1] += inner - (sum(widths) + 5 * columns - 1)
    rule = "-" * (inner + 2)
    line = "+" + "+".join("-" * (w + 4) for w in widths) + "+"
    out = [rule, f"|{title.center(inner)}|", line]
    if header:
        out += ["|" + "|".join(f"  {h.ljust(w)}  " for h, w in zip(header, widths)) + "|", line]
    out += ["|" + "|".join(f"  {c.ljust(w)}  " for c, w in zip(r, widths)) + "|" for r in body]
    if body:
        out.append(line)
    return "\n".join(out)


def _render(shell, data, operation: str, query: str | None, fmt: str) -> str:
    if query:
        try:
            import jmespath
            data = jmespath.search(query, data)
        except ImportError:
            raise CliError("\n--query is not available in this build", 255) from None
        except Exception as exc:  # noqa: BLE001 - jmespath raises its own parse errors
            raise CliError(f"\nBad value for --query {query}: {str(exc).splitlines()[0]}", 252) from None
    if data is None:
        return "" if not query else ("None" if fmt == "text" else "null")
    if fmt == "text":
        return "\n".join(_text(data))
    if fmt == "table":
        return _table(data, operation)
    return json.dumps(data, indent=4, default=str)


def _help(service: str = "") -> str:
    if not service:
        services = sorted({s for s, _ in OPERATIONS} | {"s3", "configure"})
        return "usage: aws [options] <command> <subcommand> [parameters]\n\nAvailable services in this lab:\n  " + "\n  ".join(services)
    ops = sorted(o for s, o in OPERATIONS if s == service) or (list(_S3_VERBS) if service == "s3" else [])
    if not ops:
        return ""
    return f"usage: aws {service} <subcommand> [parameters]\n\nAvailable commands:\n  " + "\n  ".join(ops)


def run(shell, parts: list[str]) -> CmdOut:
    args = list(parts[1:])
    try:
        return CmdOut(_run(shell, args), 0)
    except CliError as exc:
        return CmdOut(str(exc), exc.code)


def _run(shell, args: list[str]) -> str:
    if args[:1] == ["--version"]:
        return VERSION
    # global options may sit anywhere
    globals_: dict[str, str] = {}
    rest, i = [], 0
    while i < len(args):
        a = args[i]
        name, eq, value = a.partition("=")
        if name in ("--region", "--output", "--query", "--profile", "--endpoint-url"):
            if not eq:
                value = args[i + 1] if i + 1 < len(args) else ""
                i += 1
            globals_[name[2:]] = value
        elif a not in ("--no-cli-pager", "--no-paginate", "--debug", "--no-verify-ssl"):
            rest.append(a)
        i += 1
    if not rest:
        raise CliError("usage: aws [options] <command> <subcommand> [<subcommand> ...] [parameters]\n"
                       "aws: error: the following arguments are required: command", 252)
    service = rest[0]
    if service == "help":
        return _help()
    fmt = globals_.get("output") or "json"
    if fmt not in ("json", "text", "table", "yaml"):
        raise CliError(f"\nUnknown output type: {fmt}", 255)
    if service == "configure":
        return _configure(shell, rest[1:])
    op = rest[1] if len(rest) > 1 else ""
    if op == "help":
        return _help(service)
    if not any(s == service for s, _ in OPERATIONS) and service != "s3":
        raise CliError(f"\naws: error: argument command: Invalid choice: '{service}' (run: aws help)", 252)
    if service == "s3":
        words = [w for w in rest[2:] if not w.startswith("-")]
        flags = {w for w in rest[2:] if w.startswith("-")}
        for flag in ("--storage-class", "--exclude", "--include"):
            if flag in rest[2:]:
                k = rest.index(flag)
                value = rest[k + 1] if k + 1 < len(rest) else ""
                words = [w for w in words if w != value]
                flags.add(f"{flag}={value}")
        if not op:
            raise CliError("\naws: error: the following arguments are required: subcommand", 252)
        return s3_high(Ctx(shell, {}, "ListBuckets", globals_.get("region")), op, words, flags)
    handler = OPERATIONS.get((service, op))
    if handler is None:
        raise CliError(f"\naws: error: argument operation: Invalid choice: '{op}' (run: aws {service} help)" if op else
                       "\naws: error: the following arguments are required: operation", 252)
    words, params = _parse(rest[2:])
    operation = "".join(w.capitalize() for w in op.split("-"))
    ctx = Ctx(shell, params, operation, globals_.get("region"))
    data = handler(ctx)
    return _render(shell, data, operation, globals_.get("query"), fmt)


def _configure(shell, rest: list[str]) -> str:
    state = shell.state
    region = state.env.get("AWS_DEFAULT_REGION") or "us-east-1"
    if rest[:1] == ["list"]:
        return ("      Name                    Value             Type    Location\n"
                "      ----                    -----             ----    --------\n"
                "   profile                <not set>             None    None\n"
                "access_key     ****************MPLE shared-credentials-file\n"
                "secret_key     ****************EKEY shared-credentials-file\n"
                f"    region                {region:>9}      config-file    ~/.aws/config")
    if rest[:2] == ["get", "region"]:
        return region
    if rest[:2] == ["set", "region"] and len(rest) > 2:
        state.env["AWS_DEFAULT_REGION"] = rest[2]
        return ""
    raise CliError("\nIn this lab the credentials are already configured; see `aws configure list`.", 252)


def split(line: str) -> list[str]:
    return shlex.split(line)
