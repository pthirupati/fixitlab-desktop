"""Refusals EC2 makes in every sandbox, graded or not.

Behaviour compared with Moto's EC2 backend and the EC2 API reference (docs/SIMULATION-REFERENCES.md); no Moto code is
copied.
"""
from __future__ import annotations

from typing import Any

_VPC_OWNED = ("securityGroups", "routeTables", "networkAcls", "vpcEndpoints")


def _no(error: str) -> dict:
    return {"ok": False, "error": error}


def _one(state: dict, key: str, *idents) -> dict | None:
    wanted = [i for i in idents if i]
    return next((r for r in state.get(key) or [] if r.get("id") in wanted or r.get("name") in wanted), None)


def _live(state: dict) -> list:
    return [i for i in state.get("instances") or [] if i.get("state") != "terminated"]


def _security_group(state, payload):
    sg = _one(state, "securityGroups", payload.get("group_id"), payload.get("group_name"))
    if not sg:
        return None
    if sg.get("name") == "default":
        return _no(f'CannotDelete: the specified group: "{sg["id"]}" name: "default" cannot be deleted by a user')
    rules = [r for g in state.get("securityGroups") or [] if g is not sg for r in (g.get("inbound") or []) + (g.get("outbound") or [])]
    held = any(r.get("source") == sg["id"] for r in rules) or any(
        sg["id"] in (row.get("securityGroups") or []) for row in state.get("loadBalancers") or [])
    return _no(f"DependencyViolation: resource {sg['id']} has a dependent object") if held else None


def _subnet(state, payload):
    sid = payload.get("subnet_id")
    if any(n.get("subnetId") == sid and n.get("state") != "deleted" for n in state.get("natGateways") or []):
        return _no(f"DependencyViolation: The subnet '{sid}' has dependencies and cannot be deleted.")
    return None


def _route_table(state, payload):
    rtb = _one(state, "routeTables", payload.get("rtb_id"), payload.get("id"))
    if not rtb or rtb.get("main"):
        return None
    subnets = {s.get("id") for s in state.get("subnets") or []}
    if subnets & set(rtb.get("associations") or []):
        return _no(f"DependencyViolation: The routeTable '{rtb['id']}' has dependencies and cannot be deleted.")
    return None


def _detach_gateway(state, payload):
    igw = _one(state, "internetGateways", payload.get("igw_id"), payload.get("id"))
    if not igw:
        return None
    vpc = payload.get("vpc_id") or igw.get("vpcId")
    if not igw.get("vpcId") or igw.get("vpcId") != vpc:
        return _no(f"Gateway.NotAttached: resource {igw['id']} is not attached to network {vpc or 'unknown'}")
    if any(i.get("vpcId") == vpc and i.get("publicIp") and i.get("state") in ("pending", "running") for i in _live(state)):
        return _no(f"DependencyViolation: Network {vpc} has some mapped public address(es). "
                   "Please unmap those public address(es) before detaching the gateway.")
    return None


def _attach_gateway(state, payload):
    igw = _one(state, "internetGateways", payload.get("igw_id"), payload.get("id"))
    if igw and igw.get("vpcId") and igw["vpcId"] != payload.get("vpc_id"):
        return _no(f"Resource.AlreadyAssociated: resource {igw['id']} is already attached to network {igw['vpcId']}")
    return None


def _detach_volume(state, payload):
    vol = _one(state, "volumes", payload.get("volume_id"), payload.get("id"))
    # The console sends the detach a second time through its bridge to the lab machine, so only the API is refused.
    if payload.get("api") and vol and not vol.get("attachedTo"):
        return _no(f"IncorrectState: Volume '{vol['id']}' is in the '{vol.get('state') or 'available'}' state.")
    return None


def _attach_volume(state, payload):
    vol = _one(state, "volumes", payload.get("volume_id"), payload.get("id"))
    target = payload.get("instance_id") or payload.get("instance")
    if vol and vol.get("attachedTo") and vol["attachedTo"] != target:
        return _no(f"VolumeInUse: {vol['id']} is already attached to an instance")
    device = payload.get("device") or "/dev/sdf"
    if any(v is not vol and v.get("attachedTo") == target and v.get("device") == device for v in state.get("volumes") or []):
        return _no(f"InvalidParameterValue: Invalid value '{device}' for unixDevice. Attachment point {device} is already in use")
    return None


def _snapshot(state, payload):
    sid = payload.get("snapshot_id") or payload.get("id")
    for ami in state.get("amis") or []:
        held = list(ami.get("snapshotIds") or []) + [m.get("snapshotId") for m in ami.get("blockDeviceMappings") or []]
        if sid in held:
            return _no(f"InvalidSnapshot.InUse: The snapshot {sid} is currently in use by {ami.get('id')}")
    return None


def _release_address(state, payload):
    eip = next((e for e in state.get("elasticIps") or [] if e.get("allocationId") == payload.get("allocation_id")), None)
    if eip and eip.get("associationId"):
        return _no(f"InvalidIPAddress.InUse: Address {eip.get('publicIp')} is in use by {eip.get('instanceId')}.")
    return None


def _key_pair(state, payload):
    # DeleteKeyPair succeeds whether or not the key pair exists.
    if not any(k.get("name") == payload.get("name") for k in state.get("keyPairs") or []):
        return {"ok": True, "message": "DeleteKeyPair succeeded"}
    return None


def _vpc(state, payload):
    """The API refuses while the VPC still owns anything but its defaults; the console deletes those itself."""
    vid = payload.get("vpc_id")
    if not payload.get("api"):
        return None
    owned = ([g for g in state.get("securityGroups") or [] if g.get("vpcId") == vid and g.get("name") != "default"]
             + [r for r in state.get("routeTables") or [] if r.get("vpcId") == vid and not r.get("main")]
             + [a for a in state.get("networkAcls") or [] if a.get("vpcId") == vid and not a.get("default")]
             + [e for e in state.get("vpcEndpoints") or [] if e.get("vpcId") == vid])
    return _no(f"DependencyViolation: The vpc '{vid}' has dependencies and cannot be deleted.") if owned else None


def _bucket(state, payload):
    bucket = _one(state, "s3Buckets", payload.get("name"))
    if bucket and not bucket.get("objects") and bucket.get("noncurrent"):
        return _no("BucketNotEmpty: The bucket you tried to delete is not empty. You must delete all versions in the bucket.")
    return None


def _target_group(state, payload):
    tg = _one(state, "targetGroups", payload.get("id"), payload.get("name"))
    if tg and any(tg.get("id") in (lb.get("targetGroups") or []) for lb in state.get("loadBalancers") or []):
        return _no(f"ResourceInUse: Target group '{tg.get('name')}' is currently in use by a listener or a rule")
    return None


def _auto_scaling_group(state, payload):
    asg = _one(state, "autoScalingGroups", payload.get("id"), payload.get("name"))
    if asg and payload.get("api") and not payload.get("force") and (asg.get("desired") or asg.get("instanceIds")):
        return _no("ResourceInUse: You cannot delete an AutoScalingGroup while there are instances or pending Spot "
                   "instance request(s) still in the group.")
    return None


def _database(state, payload):
    if (payload.get("service"), payload.get("resource")) != ("rds", "databases"):
        return None
    rows = ((state.get("genericResources") or {}).get("rds") or {}).get("databases") or []
    db = next((d for d in rows if payload.get("id") in (d.get("id"), d.get("name"))), None)
    if db and db.get("deletionProtection"):
        return _no("InvalidParameterCombination: Cannot delete protected DB Instance, please disable deletion protection "
                   "and try again.")
    return None


_REFUSALS = {
    "delete_security_group": _security_group, "delete_subnet": _subnet, "delete_route_table": _route_table,
    "detach_internet_gateway": _detach_gateway, "attach_internet_gateway": _attach_gateway,
    "detach_volume": _detach_volume, "attach_volume": _attach_volume, "delete_snapshot": _snapshot,
    "release_eip": _release_address, "delete_key_pair": _key_pair, "delete_vpc": _vpc, "delete_bucket": _bucket,
    "delete_target_group": _target_group, "delete_asg": _auto_scaling_group, "delete_generic_resource": _database,
}


def guard(state: dict, action: str, payload: dict) -> dict | None:
    """What EC2, S3, ELB, Auto Scaling and RDS refuse: dependencies, preconditions and termination protection."""
    refuse = _REFUSALS.get(action)
    if refuse:
        return refuse(state, payload)
    op = payload.get("op") or ("terminate" if action == "terminate_instance" else "")
    if action not in ("terminate_instance", "instance_action") or op != "terminate":
        return None
    single = payload.get("instance_id") or payload.get("id")
    for ident in payload.get("instance_ids") or payload.get("ids") or [single]:
        for inst in state.get("instances") or []:
            if ident and ident in (inst.get("id"), inst.get("name")) and inst.get("disableApiTermination"):
                return {"ok": False, "error": f"OperationNotPermitted: The instance '{inst['id']}' may not be terminated. "
                        "Modify its 'disableApiTermination' instance attribute and try again."}
    return None


def vpc_blockers(state: dict, vpc_id: str) -> list[Any]:
    """What keeps DeleteVpc failing besides subnets and instances: an attached internet gateway or a NAT gateway."""
    return ([g for g in state.get("internetGateways") or [] if g.get("vpcId") == vpc_id]
            + [n for n in state.get("natGateways") or [] if n.get("vpcId") == vpc_id and n.get("state") != "deleted"])


def drop_vpc_children(state: dict, vpc_id: str) -> None:
    """The console's Delete VPC also removes the security groups, route tables, ACLs and endpoints the VPC owns."""
    for key in _VPC_OWNED:
        if state.get(key):
            state[key] = [row for row in state[key] if row.get("vpcId") != vpc_id]
