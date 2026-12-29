"""Refusals EC2 makes in every sandbox, graded or not.

Behaviour compared with Moto's EC2 backend and the EC2 API reference (docs/SIMULATION-REFERENCES.md); no Moto code is
copied.
"""
from __future__ import annotations

from typing import Any

_VPC_OWNED = ("securityGroups", "routeTables", "networkAcls", "vpcEndpoints")


def guard(state: dict, action: str, payload: dict) -> dict | None:
    """Termination protection: TerminateInstances fails until disableApiTermination is cleared."""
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
