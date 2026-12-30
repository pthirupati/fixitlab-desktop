"""Engine actions that only the graded AWS labs need, plus the guards that keep graded labs honest.

`aws_engine.apply_action` calls `guard()` first (refuses one-click shortcuts and rejects requests AWS would reject,
for graded labs only) and `apply()` before it falls back to the generic actions. `decorate()` fills the computed
fields the console shows (status checks, target health, alarm state) from the data-plane model.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any

from . import aws_labs_model as m

GRADED_REFUSAL = ("This lab is graded on the real state of the AWS account. One-click fix and training shortcuts are "
                  "disabled here: change the resources yourself, the way you would in production.")

# Actions that repair or force a state without the underlying work. Refused in graded labs.
SHORTCUTS = frozenset({
    "tighten_policy", "fix_asg_scaling_policy", "trigger_budget_kill_switch", "budget_kill_switch",
    "migrate_user_to_irsa", "invalidate_key", "transition_generic_resource", "list_image_drift",
})

NEW_ACTIONS = frozenset({
    "modify_volume", "ssm_run_command", "analyze_reachability", "delete_nacl_entry", "put_public_access_block",
    "put_bucket_policy", "delete_bucket_policy", "simulate_s3_access", "simulate_principal_policy",
    "update_assume_role_policy", "attach_role_policy", "detach_role_policy", "attach_group_policy",
    "detach_group_policy", "detach_user_policy", "put_role_policy", "modify_target_group", "put_metric_alarm",
    "update_lambda_config", "invoke_lambda_sim",
    # wave 2
    "put_permissions_boundary", "delete_permissions_boundary", "put_scp", "put_bucket_cors", "put_bucket_versioning",
    "put_bucket_encryption", "put_bucket_lifecycle_rules", "create_gateway_endpoint", "restore_snapshot", "set_log_retention",
    "put_user_policy",
})

EBS_MAX_GIB = {"gp2": 16384, "gp3": 16384, "io1": 16384, "io2": 65536, "st1": 16384, "sc1": 16384, "standard": 1024}
LOG_RETENTION_DAYS = (1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1096, 1827, 2192, 2557, 2922, 3288, 3653)
EBS_MODIFY_COOLDOWN_S = 6 * 3600  # AWS: wait at least 6 hours between modifications of one volume
ALARM_COMPARISONS = ("GreaterThanThreshold", "GreaterThanOrEqualToThreshold", "LessThanThreshold", "LessThanOrEqualToThreshold")
ALARM_ACTION_RE = re.compile(r"^arn:aws:(automate:[a-z0-9-]+:ec2:(recover|stop|terminate|reboot)|sns:[a-z0-9-]+:\d{12}:[A-Za-z0-9_-]+)$")


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _event(state: dict, message: str, severity: str = "info") -> None:
    state.setdefault("events", []).insert(0, {"time": _now_iso(), "message": message, "severity": severity})


def _err(msg: str) -> dict:
    return {"ok": False, "error": msg}


def _parse_policy(raw: Any) -> tuple[dict | None, str]:
    """A policy document as dict or JSON text -> (document, error)."""
    if isinstance(raw, dict):
        doc = raw
    else:
        try:
            doc = json.loads(raw or "")
        except (TypeError, ValueError):
            return None, "MalformedPolicy: the policy document is not valid JSON"
    if not isinstance(doc, dict):
        return None, "MalformedPolicy: the policy document must be a JSON object"
    if len(json.dumps(doc)) > 20480:  # S3 bucket policies are limited to 20 KB (IAM inline policies are smaller)
        return None, "MalformedPolicy: the policy document exceeds the 20 KB size limit"
    stmts = doc.get("Statement")
    if isinstance(stmts, dict):
        stmts = [stmts]
        doc = {**doc, "Statement": stmts}
    if not isinstance(stmts, list) or not stmts:
        return None, "MalformedPolicy: Statement is required and must contain at least one statement"
    for s in stmts:
        if not isinstance(s, dict) or s.get("Effect") not in ("Allow", "Deny"):
            return None, "MalformedPolicy: every statement needs Effect = Allow or Deny"
        if not ("Action" in s or "NotAction" in s):
            return None, "MalformedPolicy: every statement needs Action or NotAction"
    return doc, ""


# ── guard: runs before every action in a graded lab ──────────────────────────

def guard(state: dict, action: str, payload: dict) -> dict | None:
    if not state.get("graded"):
        return None
    if action in SHORTCUTS:
        return _err(GRADED_REFUSAL)
    if action == "attach_volume":
        vol = m.find(state.get("volumes"), "id", payload.get("volume_id") or payload.get("id"))
        inst = m.instance(state, payload.get("instance_id") or payload.get("instance") or "")
        if vol is None:
            return _err(f"InvalidVolume.NotFound: The volume '{payload.get('volume_id')}' does not exist.")
        if inst is None or inst.get("state") in ("terminated", "shutting-down"):
            return _err(f"InvalidInstanceID.NotFound: The instance '{payload.get('instance_id')}' does not exist or is terminated.")
        if vol.get("state") != "available":
            return _err(f"VolumeInUse: {vol['id']} is already attached to an instance")
        if vol.get("az") != inst.get("az"):
            return _err(f"InvalidVolume.ZoneMismatch: The volume '{vol['id']}' is not in the same availability zone as instance '{inst['id']}'")
        device = payload.get("device") or "/dev/sdf"
        if any(v.get("attachedTo") == inst["id"] and v.get("device") == device for v in state.get("volumes") or []):
            return _err(f"InvalidParameterValue: Invalid value '{device}' for unixDevice. Attachment point {device} is already in use")
    if action in ("start_instance", "instance_action") and (payload.get("op") or ("start" if action == "start_instance" else "")) == "start":
        for ident in payload.get("instance_ids") or [payload.get("instance_id") or payload.get("id")]:
            inst = m.instance(state, ident or "")
            # StartInstances on a pending or running instance succeeds and changes nothing, as in EC2.
            if inst and inst.get("state") not in ("stopped", "pending", "running"):
                return _err(f"IncorrectInstanceState: The instance '{inst['id']}' is not in a state from which it can be started.")
    if action == "start_instance" or (action == "instance_action" and payload.get("op") == "start"):
        for ident in payload.get("instance_ids") or [payload.get("instance_id") or payload.get("id")]:
            inst = m.instance(state, ident or "")
            root = inst and next((v for v in state.get("volumes") or [] if v.get("id") == inst.get("rootVolume")), None)
            if inst and inst.get("rootVolume") and (not root or root.get("attachedTo") != inst["id"]):
                return _err(f"Client.InvalidVolume.NotAttached: {inst['id']} cannot start because its root volume "
                            f"{inst.get('rootVolume')} is not attached as {inst.get('rootDevice') or '/dev/xvda'}")
    if action in ("terminate_instance", "instance_action") and (payload.get("op") == "terminate" or action == "terminate_instance"):
        for ident in payload.get("instance_ids") or [payload.get("instance_id") or payload.get("id")]:
            inst = m.instance(state, ident or "")
            if inst and inst.get("disableApiTermination"):
                return _err(f"OperationNotPermitted: The instance '{inst['id']}' may not be terminated. Modify its "
                            "'disableApiTermination' instance attribute and try again.")
    if action == "update_bucket":
        bad = [k for k in (payload.get("patch") or {}) if k in ("publicAccess", "bucketPolicy")]
        if bad:
            return _err("Use the bucket's Permissions settings: Block public access and the bucket policy are edited "
                        "with PutPublicAccessBlock / PutBucketPolicy, not by overwriting a summary field.")
    if action == "create_route":
        target = payload.get("target") or ""
        known = target == "local" or any(
            x.get("id") == target for coll in ("internetGateways", "natGateways", "vpcEndpoints", "vpcPeeringConnections", "transitGateways") for x in state.get(coll) or [])
        if not known:
            return _err(f"InvalidParameterValue: route target '{target}' does not exist")
        dest = payload.get("dest") or ""
        try:
            import ipaddress
            ipaddress.ip_network(dest, strict=False)
        except ValueError:
            return _err(f"InvalidParameterValue: Value ({dest}) for parameter destinationCidrBlock is invalid.")
    if action == "create_nacl_entry":
        rule = int(payload.get("rule") or payload.get("rule_number") or 100)
        if not 1 <= rule <= 32766:
            return _err("InvalidParameterValue: Network ACL rule numbers must be between 1 and 32766 (32767 is the fixed default deny)")
    if action == "update_generic_resource":
        svc = payload.get("service")
        patch = payload.get("patch") or {}
        allowed = {"lambda": {"timeout", "memory", "handler", "description", "role"}, "rds": set()}.get(svc)
        if allowed is not None:
            bad = [k for k in patch if k not in allowed]
            if bad:
                return _err(f"This lab does not allow editing {', '.join(sorted(bad))} directly; use the service's own settings.")
    if action == "modify_rds":
        patch = payload.get("patch") if isinstance(payload.get("patch"), dict) else {}
        bad = [k for k in patch if k in ("status", "endpoint", "id", "name", "privateIp", "subnetId", "engine")]
        if bad:
            return _err(f"InvalidParameterCombination: {', '.join(sorted(bad))} cannot be modified on a DB instance")
        for gid in patch.get("vpcSecurityGroups") or []:
            if not m.sg(state, gid):
                return _err(f"InvalidParameterValue: security group {gid} does not exist")
    if action == "update_iam_policy" and "document" in (payload.get("patch") or {}):
        doc, why = _parse_policy(payload["patch"]["document"])
        if doc is None:
            return _err(why.replace("MalformedPolicy", "MalformedPolicyDocument"))
        payload["patch"]["document"] = doc
    if action == "register_target":
        if not m.instance(state, payload.get("instance_id") or ""):
            return _err(f"InvalidTarget: instance {payload.get('instance_id')} does not exist")
    return None


# ── new actions ──────────────────────────────────────────────────────────────

def _principal_from(state: dict, who: str) -> dict:
    who = (who or "anonymous").strip()
    if who.lower() in ("anonymous", "anon", "public", "*"):
        return {"type": "anonymous", "arn": "", "account": ""}
    mt = re.match(r"^arn:aws:(?:iam|sts)::(\d{12}):(.+)$", who)
    if mt:
        return {"type": "aws", "arn": who, "account": mt.group(1)}
    if re.fullmatch(r"\d{12}", who):
        return {"type": "aws", "arn": f"arn:aws:iam::{who}:root", "account": who}
    account = state.get("account_id") or "123456789012"
    kind = "role" if m.role(state, who) else "user"
    return {"type": "aws", "arn": f"arn:aws:iam::{account}:{kind}/{who}", "account": account}


def apply(state: dict, action: str, payload: dict) -> dict | None:  # noqa: C901 - one dispatch table
    if action not in NEW_ACTIONS:
        return None

    if action == "modify_volume":
        vol = m.find(state.get("volumes"), "id", payload.get("volume_id") or payload.get("id"))
        if not vol:
            return _err(f"InvalidVolume.NotFound: The volume '{payload.get('volume_id')}' does not exist.")
        vtype = payload.get("type") or payload.get("volume_type") or vol.get("type") or "gp3"
        if vtype not in EBS_MAX_GIB:
            return _err(f"InvalidParameterValue: Value ({vtype}) for parameter volumeType is invalid.")
        try:
            size = int(payload.get("size") or vol.get("size"))
        except (TypeError, ValueError):
            return _err("InvalidParameterValue: size must be a whole number of GiB")
        if size < int(vol.get("size") or 0):
            return _err(f"InvalidParameterValue: New size cannot be smaller than existing size. New: {size} GiB Existing: {vol['size']} GiB")
        if size > EBS_MAX_GIB[vtype]:
            return _err(f"InvalidParameterValue: Volume of type {vtype} cannot be larger than {EBS_MAX_GIB[vtype]} GiB")
        if size == int(vol.get("size") or 0) and vtype == vol.get("type"):
            return _err("InvalidParameterCombination: No modifications were requested")
        last = float(vol.get("modifiedEpoch") or 0)
        if last and time.time() - last < EBS_MODIFY_COOLDOWN_S:
            return _err("VolumeModificationRateExceeded: You've reached the maximum modification rate per volume limit. "
                        "Wait at least 6 hours between modifications per EBS volume.")
        vol.update({"originalSize": vol.get("size"), "size": size, "type": vtype, "modificationState": "optimizing",
                    "modifiedAt": _now_iso(), "modifiedEpoch": time.time()})
        _event(state, f"ModifyVolume {vol['id']}: {vol['originalSize']} GiB -> {size} GiB ({vtype})", "success")
        return {"ok": True, "message": "ModifyVolume succeeded: the volume is optimizing; extend the partition and filesystem on the instance",
                "volume_id": vol["id"], "size": size}

    if action == "ssm_run_command":
        inst = m.instance(state, payload.get("instance_id") or "")
        command = str(payload.get("command") or "").strip()
        if not inst:
            return _err(f"InvalidInstanceId: Instances not in a valid state for account: {payload.get('instance_id')}")
        if not command:
            return _err("ValidationException: a command is required")
        if len(command) > 2000:
            return _err("ValidationException: the command is too long (2000 characters at most)")
        role = m.role(state, inst.get("iamRole") or "")
        if inst.get("state") != "running":
            return _err(f"InvalidInstanceId: {inst['id']} is {inst.get('state')}; SSM can only reach running instances")
        if not role or "AmazonSSMManagedInstanceCore" not in (role.get("policies") or []):
            return _err(f"InvalidInstanceId: {inst['id']} is not managed by Systems Manager "
                        "(its instance profile needs AmazonSSMManagedInstanceCore)")
        out, rc = m.guest_exec(state, inst, command)
        log = state.setdefault("ssm_log", [])
        log.append({"instance": inst["id"], "command": command, "rc": rc, "output": out[:600]})
        del log[:-100]
        return {"ok": True, "message": "Command finished", "instance_id": inst["id"], "status": "Success" if rc == 0 else "Failed",
                "responseCode": rc, "output": out}

    if action == "analyze_reachability":
        port = int(payload.get("port") or 443)
        res = m.analyze(state, str(payload.get("source") or "internet"), str(payload.get("destination") or ""), port,
                        str(payload.get("protocol") or "tcp"))
        if not res.get("ok"):
            return res
        rows = state.setdefault("reach_analyses", [])
        row = {"id": f"nia-{len(rows) + 1:04d}", "source": payload.get("source") or "internet", "destination": payload.get("destination"),
               "port": port, "protocol": payload.get("protocol") or "tcp", "reachable": res["reachable"],
               "explanation": res["explanation"], "hops": res["hops"], "blockedBy": res.get("blocked_by"), "at": _now_iso()}
        rows.append(row)
        del rows[:-50]
        return {"ok": True, "message": "Analysis complete", "analysis": row}

    if action == "delete_nacl_entry":
        acl = m.find(state.get("networkAcls"), "id", payload.get("acl_id"))
        if not acl:
            return _err(f"The networkAcl ID '{payload.get('acl_id')}' does not exist")
        direction = "outbound" if payload.get("egress") else "inbound"
        rule = int(payload.get("rule") or payload.get("rule_number") or 0)
        if rule == 32767:
            return _err("InvalidParameterValue: the default deny rule (32767) cannot be deleted")
        before = len(acl.get(direction) or [])
        acl[direction] = [r for r in acl.get(direction) or [] if int(r.get("rule", 0)) != rule]
        if len(acl[direction]) == before:
            return _err(f"InvalidNetworkAclEntry.NotFound: no {direction} entry with rule number {rule}")
        _event(state, f"NACL {acl['id']}: deleted {direction} rule {rule}", "success")
        return {"ok": True, "message": "DeleteNetworkAclEntry succeeded"}

    if action in ("put_public_access_block", "put_bucket_policy", "delete_bucket_policy"):
        b = m.bucket(state, payload.get("bucket") or payload.get("name") or "")
        if not b:
            return _err(f"NoSuchBucket: The specified bucket '{payload.get('bucket')}' does not exist")
        if action == "put_public_access_block":
            pab = {k: bool(payload.get(k, (b.get("publicAccessBlock") or {}).get(k, False))) for k in m.PAB_KEYS}
            b["publicAccessBlock"] = pab
            b["publicAccess"] = ("Bucket and objects not public" if all(pab.values())
                                 else "Objects can be public" if not any(pab.values()) else "Only some public access is blocked")
            _event(state, f"PutPublicAccessBlock {b['name']}: {json.dumps(pab)}", "success")
            return {"ok": True, "message": "PutPublicAccessBlock succeeded", "publicAccessBlock": pab}
        if action == "delete_bucket_policy":
            b["policy"] = None
            b["bucketPolicy"] = ""
            _event(state, f"DeleteBucketPolicy {b['name']}", "info")
            return {"ok": True, "message": "DeleteBucketPolicy succeeded"}
        doc, why = _parse_policy(payload.get("policy"))
        if doc is None:
            return _err(why)
        for stmt in doc["Statement"]:
            if "Principal" not in stmt and "NotPrincipal" not in stmt:
                return _err("MalformedPolicy: Missing required field Principal (a bucket policy statement needs a Principal)")
            for res in m._as_list(stmt.get("Resource")):
                if not str(res).startswith(f"arn:aws:s3:::{b['name']}"):
                    return _err(f"MalformedPolicy: Resource {res} must be this bucket's ARN or an object ARN under it (arn:aws:s3:::{b['name']}...)")
        if (b.get("publicAccessBlock") or {}).get("BlockPublicPolicy") and m.policy_is_public(doc):
            return _err("AccessDenied: User is not authorized to perform s3:PutBucketPolicy because public policies are blocked "
                        "by the BlockPublicPolicy block public access setting.")
        b["policy"] = doc
        b["bucketPolicy"] = json.dumps(doc, indent=2)
        _event(state, f"PutBucketPolicy {b['name']}", "success")
        return {"ok": True, "message": "PutBucketPolicy succeeded"}

    if action == "simulate_s3_access":
        principal = _principal_from(state, payload.get("principal") or "anonymous")
        act = payload.get("action") or "s3:GetObject"
        if not act.startswith("s3:"):
            act = "s3:" + act
        res = m.s3_decide(state, principal, act, payload.get("bucket") or "", payload.get("key") or None)
        log = state.setdefault("access_checks", [])
        log.append({"principal": payload.get("principal") or "anonymous", "bucket": payload.get("bucket"), "action": act,
                    "key": payload.get("key"), "decision": res["decision"]})
        del log[:-100]
        return {"ok": True, "message": "Access evaluated", "result": res}

    if action == "simulate_principal_policy":
        who = str(payload.get("principal") or "")
        if not (m.find(state.get("iamUsers"), "name", who) or m.role(state, who)):
            return _err(f"NoSuchEntity: The user or role '{who}' cannot be found")
        resource = str(payload.get("resource") or "*")
        inst = m.instance(state, resource)
        if inst:
            resource = m.instance_arn(state, inst)
        ctx = payload.get("context") if isinstance(payload.get("context"), dict) else None
        res = m.iam_decide(state, who, payload.get("action") or "", resource, ctx)
        log = state.setdefault("policy_simulations", [])
        log.append({"principal": who, "action": payload.get("action"), "resource": resource, "decision": res["decision"],
                    "matched": res["matched"], "context": dict(ctx or {})})
        del log[:-100]
        return {"ok": True, "message": "Simulation complete", "result": res, "resource": resource}

    if action == "update_assume_role_policy":
        rl = m.role(state, payload.get("role") or "")
        if not rl:
            return _err(f"NoSuchEntity: The role with name {payload.get('role')} cannot be found.")
        doc, why = _parse_policy(payload.get("policy"))
        if doc is None:
            return _err(why.replace("MalformedPolicy", "MalformedPolicyDocument"))
        for stmt in doc["Statement"]:
            if "Principal" not in stmt:
                return _err("MalformedPolicyDocument: Missing required field Principal")
        rl["trust_policy"] = doc
        first = (doc["Statement"][0].get("Principal") or {})
        rl["trustedEntity"] = (m._as_list(first.get("Service")) or m._as_list(first.get("AWS")) or [rl.get("trustedEntity")])[0]
        _event(state, f"UpdateAssumeRolePolicy {rl['name']}", "success")
        return {"ok": True, "message": "UpdateAssumeRolePolicy succeeded"}

    if action in ("attach_role_policy", "detach_role_policy", "attach_group_policy", "detach_group_policy", "detach_user_policy"):
        kind = action.split("_")[1]
        coll = {"role": "iamRoles", "group": "iamGroups", "user": "iamUsers"}[kind]
        who = payload.get("name") or payload.get(kind) or payload.get("role") or payload.get("group")
        ent = m.find(state.get(coll), "name", who)
        if not ent:
            return _err(f"NoSuchEntity: The {kind} with name {who} cannot be found.")
        pol = payload.get("policy") or ""
        if action.startswith("attach"):
            if m.policy_document(state, pol) is None:
                return _err(f"NoSuchEntity: Policy {pol} does not exist or is not attachable.")
            if pol not in ent.setdefault("policies", []):
                ent["policies"].append(pol)
            _event(state, f"Attached {pol} to {kind} {who}", "success")
            return {"ok": True, "message": f"Attach{kind.title()}Policy succeeded"}
        if pol not in (ent.get("policies") or []):
            return _err(f"NoSuchEntity: Policy {pol} was not found on {kind} {who}.")
        ent["policies"] = [p for p in ent["policies"] if p != pol]
        _event(state, f"Detached {pol} from {kind} {who}", "success")
        return {"ok": True, "message": f"Detach{kind.title()}Policy succeeded"}

    if action == "put_role_policy":
        rl = m.role(state, payload.get("role") or "")
        if not rl:
            return _err(f"NoSuchEntity: The role with name {payload.get('role')} cannot be found.")
        name = str(payload.get("name") or "").strip()
        if not name:
            return _err("ValidationError: an inline policy name is required")
        doc, why = _parse_policy(payload.get("document"))
        if doc is None:
            return _err(why.replace("MalformedPolicy", "MalformedPolicyDocument"))
        rl.setdefault("inlinePolicies", {})[name] = doc
        _event(state, f"PutRolePolicy {rl['name']}/{name}", "success")
        return {"ok": True, "message": "PutRolePolicy succeeded"}

    if action == "modify_target_group":
        tg = next((t for t in state.get("targetGroups") or [] if payload.get("id") in (t.get("id"), t.get("name"))), None)
        if not tg:
            return _err(f"TargetGroupNotFound: target group {payload.get('id')} does not exist")
        path = payload.get("healthCheckPath")
        if path is not None:
            if not str(path).startswith("/"):
                return _err("ValidationError: the health check path must start with /")
            tg["healthCheckPath"] = path
        if "healthCheckPort" in payload:
            port = payload["healthCheckPort"]
            if str(port) != "traffic-port" and not (str(port).isdigit() and 1 <= int(port) <= 65535):
                return _err("ValidationError: the health check port must be traffic-port or 1-65535")
            tg["healthCheckPort"] = str(port)
        if "matcher" in payload:
            if not re.fullmatch(r"\d{3}(-\d{3})?(,\d{3}(-\d{3})?)*", str(payload["matcher"])):
                return _err("ValidationError: the success codes must look like 200 or 200-299 or 200,202")
            tg["matcher"] = str(payload["matcher"])
        _event(state, f"ModifyTargetGroup {tg['name']}", "success")
        return {"ok": True, "message": "ModifyTargetGroup succeeded", "targetGroup": tg}

    if action == "put_metric_alarm":
        name = str(payload.get("name") or "").strip()
        if not name:
            return _err("ValidationError: an alarm name is required")
        cmp_ = payload.get("comparison")
        if cmp_ is not None and cmp_ not in ALARM_COMPARISONS:
            return _err(f"ValidationError: comparison must be one of {', '.join(ALARM_COMPARISONS)}")
        for a in payload.get("alarmActions") or []:
            if not ALARM_ACTION_RE.match(str(a)):
                return _err(f"ValidationError: '{a}' is not a valid alarm action ARN")
        alarms = state.setdefault("cwAlarms", [])
        al = m.find(alarms, "name", name)
        if al is None:
            al = {"name": name, "region": state.get("region", "us-east-1"), "state": "INSUFFICIENT_DATA"}
            alarms.append(al)
        for k in ("metric", "namespace", "comparison", "statistic", "treatMissingData", "description"):
            if k in payload:
                al[k] = payload[k]
        if "dimensions" in payload:
            if not isinstance(payload["dimensions"], dict):
                return _err("ValidationError: dimensions must be a name/value map")
            al["dimensions"] = payload["dimensions"]
        if "thresholdValue" in payload:
            try:
                al["thresholdValue"] = float(payload["thresholdValue"])
            except (TypeError, ValueError):
                return _err("ValidationError: the threshold must be a number")
        for k in ("period", "evaluationPeriods"):
            if k in payload:
                try:
                    al[k] = int(payload[k])
                except (TypeError, ValueError):
                    return _err(f"ValidationError: {k} must be a whole number")
        if "alarmActions" in payload:
            al["alarmActions"] = list(payload["alarmActions"] or [])
        al["threshold"] = (f"{al.get('metric', '')} {al.get('comparison', '')} {al.get('thresholdValue', '')} "
                           f"for {al.get('evaluationPeriods', 1)} x {al.get('period', 60)}s")
        _event(state, f"PutMetricAlarm {name}", "success")
        return {"ok": True, "message": "PutMetricAlarm succeeded", "alarm": al}

    if action == "update_lambda_config":
        fn = m.lambda_fn(state, payload.get("name") or payload.get("id") or "")
        if not fn:
            return _err(f"ResourceNotFoundException: Function not found: {payload.get('name')}")
        if "timeout" in payload:
            try:
                t = int(payload["timeout"])
            except (TypeError, ValueError):
                return _err("InvalidParameterValueException: Timeout must be a whole number of seconds")
            if not 1 <= t <= 900:
                return _err("InvalidParameterValueException: Timeout must be between 1 and 900 seconds")
            fn["timeout"] = t
        if "memory" in payload:
            try:
                mem = int(payload["memory"])
            except (TypeError, ValueError):
                return _err("InvalidParameterValueException: MemorySize must be a whole number of MB")
            if not 128 <= mem <= 10240:
                return _err("InvalidParameterValueException: MemorySize must be between 128 and 10240 MB")
            fn["memory"] = mem
        if "role" in payload:
            name = str(payload["role"]).split("/")[-1]
            if not m.role(state, name):
                return _err(f"InvalidParameterValueException: The role defined for the function cannot be found ({name})")
            fn["role"] = name
        if "handler" in payload:
            fn["handler"] = str(payload["handler"])
        fn["last_modified"] = _now_iso()
        _event(state, f"UpdateFunctionConfiguration {fn['name']}", "success")
        return {"ok": True, "message": "UpdateFunctionConfiguration succeeded", "function": fn}

    if action in ("put_permissions_boundary", "delete_permissions_boundary"):
        who = str(payload.get("name") or payload.get("user") or payload.get("role") or "")
        ent = m.find(state.get("iamUsers"), "name", who) or m.role(state, who)
        if not ent:
            return _err(f"NoSuchEntity: The user or role with name {who} cannot be found.")
        if action == "delete_permissions_boundary":
            ent.pop("permissionsBoundary", None)
            _event(state, f"DeletePermissionsBoundary {who}", "success")
            return {"ok": True, "message": "DeletePermissionsBoundary succeeded"}
        pol = str(payload.get("policy") or "").split("/")[-1]
        if m.policy_document(state, pol) is None:
            return _err(f"NoSuchEntity: Policy {pol} does not exist or is not attachable.")
        ent["permissionsBoundary"] = pol
        _event(state, f"PutPermissionsBoundary {who} -> {pol}", "success")
        return {"ok": True, "message": "PutUserPermissionsBoundary succeeded"}

    if action == "put_scp":
        name = str(payload.get("name") or "").strip()
        scp = m.find(state.get("scps"), "name", name)
        if not scp:
            return _err(f"PolicyNotFoundException: The SCP {name} does not exist in this organization")
        if "document" in payload:
            doc, why = _parse_policy(payload["document"])
            if doc is None:
                return _err(why.replace("MalformedPolicy", "MalformedPolicyDocumentException"))
            scp["document"] = doc
        if "attached" in payload:
            if scp.get("protected") and not payload["attached"]:
                return _err("ConstraintViolationException: FullAWSAccess is the required default and cannot be detached "
                            "while it is the only SCP that allows actions")
            scp["attached"] = bool(payload["attached"])
        _event(state, f"UpdatePolicy {name}", "success")
        return {"ok": True, "message": "UpdatePolicy succeeded", "scp": scp}

    if action in ("put_bucket_cors", "put_bucket_versioning", "put_bucket_encryption", "put_bucket_lifecycle_rules"):
        b = m.bucket(state, payload.get("bucket") or payload.get("name") or "")
        if not b:
            return _err(f"NoSuchBucket: The specified bucket '{payload.get('bucket')}' does not exist")
        if action == "put_bucket_versioning":
            b["versioning"] = str(payload.get("status") or payload.get("versioning")).lower() in ("enabled", "true", "1")
            _event(state, f"PutBucketVersioning {b['name']} -> {b['versioning']}", "success")
            return {"ok": True, "message": "PutBucketVersioning succeeded"}
        if action == "put_bucket_encryption":
            algo = str(payload.get("algorithm") or payload.get("encryption") or "SSE-S3")
            if algo not in ("SSE-S3", "SSE-KMS", "DSSE-KMS", "Disabled"):
                return _err("MalformedXML: the encryption algorithm must be SSE-S3, SSE-KMS or DSSE-KMS")
            if algo == "Disabled":
                return _err("InvalidArgument: S3 always encrypts new objects (since January 2023): default encryption cannot be disabled")
            b["encryption"] = algo
            if payload.get("kms_key") is not None:
                b["kmsKey"] = str(payload["kms_key"])
            _event(state, f"PutBucketEncryption {b['name']} -> {algo}", "success")
            return {"ok": True, "message": "PutBucketEncryption succeeded"}
        if action == "put_bucket_cors":
            raw = payload.get("cors")
            try:
                rules = json.loads(raw) if isinstance(raw, str) else raw
            except ValueError:
                return _err("MalformedXML: the CORS configuration must be valid JSON in this console")
            rules = rules.get("CORSRules") if isinstance(rules, dict) else rules
            if not isinstance(rules, list) or not rules:
                return _err("MalformedXML: the CORS configuration needs a non-empty CORSRules list")
            for r in rules:
                if not isinstance(r, dict) or not r.get("AllowedMethods") or not r.get("AllowedOrigins"):
                    return _err("MalformedXML: every CORS rule needs AllowedMethods and AllowedOrigins")
            b["corsRules"] = rules
            b["cors"] = json.dumps({"CORSRules": rules}, indent=2)
            _event(state, f"PutBucketCors {b['name']}", "success")
            return {"ok": True, "message": "PutBucketCors succeeded"}
        rules = payload.get("rules")
        if not isinstance(rules, list):
            return _err("MalformedXML: lifecycle rules must be a list")
        clean = []
        for r in rules:
            if not isinstance(r, dict) or not str(r.get("id") or "").strip():
                return _err("InvalidArgument: every lifecycle rule needs an ID")
            for key in ("transitionDays", "noncurrentExpirationDays", "expirationDays", "abortMultipartDays"):
                if r.get(key) not in (None, "") and (not str(r[key]).isdigit() or int(r[key]) < 1):
                    return _err(f"InvalidArgument: {key} must be a positive whole number of days")
            if r.get("transitionDays") not in (None, "") and int(r["transitionDays"]) < 30 and r.get("transitionClass") in ("STANDARD_IA", "ONEZONE_IA"):
                return _err("InvalidArgument: 'Days' in the Transition action must be 30 or more for STANDARD_IA / ONEZONE_IA")
            clean.append({**r, "status": "Enabled" if str(r.get("status", "Enabled")).lower() == "enabled" else "Disabled"})
        b["lifecycleRules"] = clean
        _event(state, f"PutBucketLifecycleConfiguration {b['name']} ({len(clean)} rules)", "success")
        return {"ok": True, "message": "PutBucketLifecycleConfiguration succeeded"}

    if action == "create_gateway_endpoint":
        svc = str(payload.get("service") or "com.amazonaws.us-east-1.s3")
        if not svc.endswith((".s3", ".dynamodb")):
            return _err("InvalidServiceName: a gateway endpoint exists only for S3 and DynamoDB (use an interface endpoint for other services)")
        vpc_id = payload.get("vpc_id") or ((state.get("vpcs") or [{}])[0].get("id"))
        rtbs = [r for r in payload.get("route_table_ids") or []]
        if not rtbs:
            return _err("InvalidParameterCombination: a gateway endpoint needs at least one route table to be added to")
        rows = [m.find(state.get("routeTables"), "id", r) for r in rtbs]
        if any(r is None for r in rows):
            return _err("InvalidRouteTableID.NotFound: one of the route tables does not exist")
        ep = {"id": f"vpce-{uuid.uuid4().hex[:17]}", "region": state.get("region", "us-east-1"), "vpcId": vpc_id, "serviceName": svc,
              "vpcEndpointType": "Gateway", "state": "available", "routeTableIds": rtbs, "created": _now_iso()}
        state.setdefault("vpcEndpoints", []).append(ep)
        for rt in rows:
            rt.setdefault("routes", []).append({"dest": f"pl-{svc.rsplit('.', 1)[-1]} ({svc})", "target": ep["id"]})
        _event(state, f"CreateVpcEndpoint {ep['id']} ({svc}) for {', '.join(rtbs)}", "success")
        return {"ok": True, "message": "CreateVpcEndpoint succeeded", "endpoint": ep}

    if action == "restore_snapshot":
        snap = m.find(state.get("snapshots"), "id", payload.get("snapshot_id") or "")
        if not snap:
            return _err(f"InvalidSnapshot.NotFound: The snapshot '{payload.get('snapshot_id')}' does not exist.")
        az = str(payload.get("az") or f"{state.get('region', 'us-east-1')}a")
        vol = {"id": payload.get("volume_id") or f"vol-{uuid.uuid4().hex[:17]}", "region": state.get("region", "us-east-1"),
               "size": max(int(payload.get("size") or 0), int(snap.get("size") or 8)), "type": payload.get("type") or "gp3",
               "state": "available", "az": az, "encrypted": bool(snap.get("encrypted")), "attachedTo": None, "device": None,
               "created": _now_iso(), "snapshotId": snap["id"]}
        state.setdefault("volumes", []).append(vol)
        _event(state, f"CreateVolume {vol['id']} from {snap['id']}", "success")
        return {"ok": True, "message": "CreateVolume succeeded", "volume_id": vol["id"]}

    if action == "set_log_retention":
        g = m.find(state.get("logGroups"), "name", payload.get("group") or payload.get("name") or "")
        if not g:
            return _err(f"ResourceNotFoundException: The specified log group does not exist: {payload.get('group')}")
        days = payload.get("days")
        if days in (None, "", 0, "never"):
            g["retentionDays"] = None
        else:
            if int(days) not in LOG_RETENTION_DAYS:
                return _err(f"InvalidParameterException: Invalid retention value {days}. Allowed: {', '.join(map(str, LOG_RETENTION_DAYS))}")
            g["retentionDays"] = int(days)
        if payload.get("logLevel"):
            g["logLevel"] = str(payload["logLevel"])
        _event(state, f"PutRetentionPolicy {g['name']} -> {g['retentionDays']}", "success")
        return {"ok": True, "message": "PutRetentionPolicy succeeded"}

    if action == "put_user_policy":
        who = str(payload.get("user") or payload.get("name") or "")
        user = m.find(state.get("iamUsers"), "name", who)
        if not user:
            return _err(f"NoSuchEntity: The user with name {who} cannot be found.")
        pname = str(payload.get("policy_name") or "").strip()
        if not pname:
            return _err("ValidationError: an inline policy name is required")
        doc, why = _parse_policy(payload.get("document"))
        if doc is None:
            return _err(why.replace("MalformedPolicy", "MalformedPolicyDocument"))
        user.setdefault("inlinePolicies", {})[pname] = doc
        _event(state, f"PutUserPolicy {who}/{pname}", "success")
        return {"ok": True, "message": "PutUserPolicy succeeded"}

    if action == "invoke_lambda_sim":
        fn = m.lambda_fn(state, payload.get("name") or payload.get("id") or "")
        if not fn:
            return _err(f"ResourceNotFoundException: Function not found: {payload.get('name')}")
        res = m.lambda_simulate(state, fn)
        fn["invocations_24h"] = int(fn.get("invocations_24h") or 0) + 1
        fn.setdefault("invocationHistory", []).insert(0, {
            "at": _now_iso(), "statusCode": res.get("statusCode", 500), "durationMs": res.get("durationMs", 0),
            "billedMs": res.get("durationMs", 0), "memoryUsed": 0, "error": res.get("message") if res["status"] != "ok" else ""})
        del fn["invocationHistory"][20:]
        return {"ok": True, "message": "Invoked", "result": res}
    return None


def invoke_lambda_graded(state: dict, payload: dict) -> dict | None:
    """`invoke_lambda` (the console's Test button) in a graded lab runs the honest simulation."""
    fn = m.lambda_fn(state, payload.get("name") or payload.get("id") or "")
    if fn is None or "sim" not in fn:
        return None
    return apply(state, "invoke_lambda_sim", payload)


# ── lifecycle hook ───────────────────────────────────────────────────────────

def after_transition(inst: dict, op: str | None, target_state: str) -> None:
    """A stop/start moves the instance to a new physical host (clears a system impairment); a reboot does not."""
    if target_state != "running":
        return
    imp = inst.get("impairment")
    if op == "start":
        inst["hostId"] = f"h-{uuid.uuid4().hex[:12]}"
        if imp == "system":
            inst["impairment"] = None
            inst["statusChecks"] = "2/2"
    elif op == "reboot":
        if imp == "instance":
            inst["impairment"] = None
            inst["statusChecks"] = "2/2"
        elif imp == "system":
            inst["statusChecks"] = "1/2"
    if inst.get("impairment") == "system":
        inst["statusChecks"] = "1/2"


# ── computed console fields ──────────────────────────────────────────────────

def decorate(state: dict) -> None:
    """Fill display fields computed from the model. Only for graded labs (the caller guards)."""
    for inst in state.get("instances") or []:
        sc = inst.get("statusChecks")
        if inst.get("state") == "running" and sc in ("2/2", "1/2"):
            imp = inst.get("impairment")
            inst["checks"] = {"system": "impaired" if imp == "system" else "passed",
                              "instance": "impaired" if imp == "instance" else "passed",
                              "reachability": "impaired" if imp else "passed",
                              "summary": "1/2" if imp else "2/2"}
            inst["statusChecks"] = inst["checks"]["summary"]
        if inst.get("state") == "running" and inst.get("hostId"):
            inst["placement"] = {"hostId": inst["hostId"], "az": inst.get("az")}
    for tg in state.get("targetGroups") or []:
        tg.setdefault("healthCheckPort", "traffic-port")
        tg.setdefault("matcher", "200")
        for t in tg.get("targets") or []:
            h = m.target_health(state, tg, t)
            t["health"], t["healthReason"], t["healthDescription"] = h["state"], h["reason"], h["description"]
    for al in state.get("cwAlarms") or []:
        if "thresholdValue" in al:
            al["state"] = m.alarm_state(state, al)
    for vol in state.get("volumes") or []:
        if vol.get("modificationState") == "optimizing" and time.time() - float(vol.get("modifiedEpoch") or 0) > 45:
            vol["modificationState"] = "completed"
