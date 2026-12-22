"""Graded AWS identity labs, set 2: permission boundaries, service control policies, cross-account trust, least
privilege, leaked access keys, MFA conditions and a policy attached to the wrong group.

Decisions come from `aws_labs_model.iam_decide` (identity policy AND boundary AND SCP, explicit deny wins)."""

from __future__ import annotations

import json

from . import aws_labs as L
from . import aws_labs_model as m
from .aws_labs import register

ACCT = L.ACCOUNT
ARN_S3 = "arn:aws:s3:::"


def _user(name: str, uid: str, groups: list[str] | None = None, policies: list[str] | None = None, keys: list[dict] | None = None) -> dict:
    return {"id": uid, "name": name, "created": L.NOW, "consoleAccess": True, "groups": groups or [], "policies": policies or [],
            "accessKeys": keys or []}


def _group(name: str, gid: str, users: list[str], policies: list[str]) -> dict:
    return {"id": gid, "name": name, "created": L.NOW, "users": users, "policies": policies}


def _pol(name: str, doc: dict, desc: str = "", attached: int = 1) -> dict:
    return {"name": name, "type": "Customer managed", "attached": attached, "created": L.NOW, "description": desc, "document": doc}


def _doc(*stmts: dict) -> dict:
    return {"Version": "2012-10-17", "Statement": list(stmts)}


def _ec2(s, who, action, inst, ctx=None):
    return m.iam_decide(s, who, action, m.instance_arn(s, m.instance(s, inst)), ctx)


# ═══ 23. aws-iam-permission-boundary ═════════════════════════════════════════
INTERN = "intern-dev"
SANDBOX, PRODBOX = "i-0a2e4a6c8e0f50101", "i-0a2e4a6c8e0f50102"
BOUNDARY = "DevBoundary"


def _setup_boundary(state: dict) -> None:
    L.fresh_world(state)
    state["iamPolicies"].append(_pol(BOUNDARY, _doc(
        {"Sid": "ReadOnlyCompute", "Effect": "Allow", "Action": ["ec2:Describe*", "cloudwatch:*", "logs:*", "s3:*"], "Resource": "*"}),
        "Maximum permissions any developer-created identity may have"))
    state["iamUsers"] += [_user(INTERN, "AIDAINTERNDEV00000001", ["Developers"])]
    state["iamUsers"][0]["permissionsBoundary"] = BOUNDARY
    state["iamGroups"].append(_group("Developers", "AGPADEVELOPERS0000003", [INTERN], ["PowerUserAccess"]))
    for iid, name, env, vid in ((SANDBOX, "sandbox-dev-01", "dev", "vol-0a2e4a6c8e0f50111"), (PRODBOX, "billing-prod-01", "production", "vol-0a2e4a6c8e0f50112")):
        L.add_volume(state, vid, 8, attached=iid, device="/dev/xvda")
        L.add_instance(state, iid, name, sgs=[L.DEFAULT_SG], ip=f"172.31.9.{10 + int(iid[-1])}", state_="stopped", root_vol=vid, tags={"Environment": env})


def _pb_sim(s):
    ok = any(x.get("principal") == INTERN and str(x.get("action", "")).lower().startswith("ec2:") for x in s.get("policy_simulations") or [])
    return ok, "run the policy tester for intern-dev and ec2:StartInstances: it shows WHICH layer (identity policy or permissions boundary) refuses"


def _pb_start(s):
    for act in ("ec2:StartInstances", "ec2:StopInstances"):
        r = _ec2(s, INTERN, act, SANDBOX)
        if not r["allowed"]:
            return False, f"intern-dev is still denied {act} on sandbox-dev-01 ({r['decision']}: {r['matched'][0]['policy'] if r['matched'] else 'no allow'})"
    return True, ""


def _pb_final(s):
    ok, why = _pb_start(s)
    if not ok:
        return False, why
    user = m.find(s.get("iamUsers"), "name", INTERN) or {}
    if user.get("permissionsBoundary") != BOUNDARY:
        return False, "the DevBoundary permissions boundary was removed from intern-dev: widen it, do not drop it"
    for act, res in (("ec2:TerminateInstances", m.instance_arn(s, m.instance(s, SANDBOX))), ("iam:CreateUser", "*"), ("ec2:RunInstances", "*")):
        if m.iam_decide(s, INTERN, act, res)["allowed"]:
            return False, f"intern-dev can now also {act}: the boundary must grant only start and stop (no terminate, launch or IAM)"
    return True, ""


def _pb_c_admin(s):
    user = m.find(s.get("iamUsers"), "name", INTERN) or {}
    g = m.find(s.get("iamGroups"), "name", "Developers") or {}
    return ("AdministratorAccess" not in (user.get("policies") or []) and "AdministratorAccess" not in (g.get("policies") or [])), \
        "do not attach AdministratorAccess: the boundary would still cap it, and it is the wrong lever"


register("aws-iam-permission-boundary", title="An intern with PowerUserAccess still cannot start a dev instance",
         ticket="intern-dev belongs to Developers (PowerUserAccess) yet gets AccessDenied starting sandbox-dev-01. Security wants the "
                "permissions boundary to stay. Find which layer refuses and widen exactly what is needed: start and stop, nothing destructive.",
         setup=_setup_boundary,
         tasks=[("simulate", "Run the IAM policy tester for intern-dev and ec2:StartInstances and read which layer denies it.",
                 "IAM > Policy tester. The result names 'DevBoundary (permissions boundary)': an allow in the identity policy is not enough.", _pb_sim),
                ("widen", "Let intern-dev start and stop sandbox-dev-01 by editing the boundary policy.",
                 "IAM > Policies > DevBoundary > Edit: add ec2:StartInstances and ec2:StopInstances. Effective permissions = identity policy AND boundary.", _pb_start),
                ("limits", "Confirm the boundary is still attached and still blocks terminate, launch and IAM actions.",
                 "Policy tester: ec2:TerminateInstances, ec2:RunInstances and iam:CreateUser for intern-dev must remain denied.", _pb_final)],
         constraints=[_pb_c_admin],
         limitations=["Only same-account identity policies, permissions boundaries and SCPs are evaluated; resource policies and session policies are not.",
                      "Boundary conditions on resource tags are supported only through the generic condition operators."])


# ═══ 24. aws-iam-scp-region-lockout ══════════════════════════════════════════
ADMIN = "platform-admin"
REGION_SCP = "DenyNonApprovedRegions"
OK_REGIONS = ["us-east-1", "eu-west-1"]


def _scp_doc(regions):
    return _doc({"Sid": "DenyOutsideApprovedRegions", "Effect": "Deny", "Action": ["ec2:*", "rds:*", "lambda:*", "s3:*"], "Resource": "*",
                 "Condition": {"StringNotEquals": {"aws:RequestedRegion": regions}}})


def _setup_scp(state: dict) -> None:
    L.fresh_world(state)
    state["iamUsers"].append(_user(ADMIN, "AIDAPLATFORMADMIN00001", [], ["AdministratorAccess"]))
    state["scps"] = [
        {"name": "FullAWSAccess", "attached": True, "protected": True, "description": "AWS managed: allows every action", "document": _doc(
            {"Effect": "Allow", "Action": "*", "Resource": "*"})},
        {"name": REGION_SCP, "attached": True, "description": "Data-residency guardrail owned by the security team", "document": _scp_doc(OK_REGIONS)}]


def _scp_try(s, region):
    return m.iam_decide(s, ADMIN, "ec2:RunInstances", "*", {"aws:RequestedRegion": region})


def _scp_sim(s):
    ok = any(x.get("principal") == ADMIN and (x.get("context") or {}).get("aws:RequestedRegion") == "ap-south-1" for x in s.get("policy_simulations") or [])
    return ok, "run the policy tester for platform-admin, ec2:RunInstances, region ap-south-1 to see the SCP deny it"


def _scp_allow(s):
    r = _scp_try(s, "ap-south-1")
    return r["allowed"], f"platform-admin is still denied in ap-south-1 ({r['decision']}: {r['matched'][0]['policy'] if r['matched'] else ''})"


def _scp_final(s):
    ok, why = _scp_allow(s)
    if not ok:
        return False, why
    for region in OK_REGIONS:
        if not _scp_try(s, region)["allowed"]:
            return False, f"{region} stopped working: keep the existing approved regions"
    for region in ("us-west-1", "eu-central-1", "sa-east-1"):
        if _scp_try(s, region)["allowed"]:
            return False, f"{region} is now allowed: the approval covers ap-south-1 only"
    return True, ""


def _scp_c_guard(s):
    scp = m.find(s.get("scps"), "name", REGION_SCP) or {}
    denies = [st for st in m._as_list((scp.get("document") or {}).get("Statement")) if st.get("Effect") == "Deny"]
    full = m.find(s.get("scps"), "name", "FullAWSAccess") or {}
    return bool(scp.get("attached")) and bool(denies) and bool(full.get("attached")), \
        "keep the DenyNonApprovedRegions SCP attached with its deny statement, and FullAWSAccess attached (do not delete the guardrail)"


register("aws-iam-scp-region-lockout", title="A newly approved region is blocked by an organisation SCP",
         ticket="Compliance approved ap-south-1 (Mumbai) for the India launch, but even platform-admin (AdministratorAccess) gets "
                "AccessDenied there. Update the organisation's guardrail so exactly that region works and every other region stays blocked.",
         setup=_setup_scp,
         tasks=[("simulate", "Run the policy tester as platform-admin for ec2:RunInstances in region ap-south-1.",
                 "IAM > Policy tester: pick region ap-south-1. The decision is an explicit deny from an SCP, not from an IAM policy.", _scp_sim),
                ("allow", "Edit the DenyNonApprovedRegions SCP so ap-south-1 is an approved region.",
                 "Organizations > Policies > DenyNonApprovedRegions: add ap-south-1 to the aws:RequestedRegion list in the StringNotEquals condition.", _scp_allow),
                ("guardrail", "Confirm us-east-1 and eu-west-1 still work, other regions stay blocked, and the SCP is still attached.",
                 "Policy tester for us-west-1 and eu-central-1: both must still be denied.", _scp_final)],
         constraints=[_scp_c_guard],
         limitations=["SCPs are modelled as one flat set attached to the account; real SCPs inherit down an OU tree and never apply to the management account.",
                      "Only the listed condition operators are supported, and an SCP never grants permissions by itself."])


# ═══ 25. aws-iam-cross-account-trust ═════════════════════════════════════════
AUDIT_ROLE = "audit-readonly"
PARTNER_ACCT, PARTNER_ROLE = "444455556666", "arn:aws:iam::444455556666:role/security-audit"
EXTERNAL_ID = "acme-audit-2026"


def _setup_trust(state: dict) -> None:
    L.fresh_world(state)
    r = L.add_role(state, AUDIT_ROLE, "444455556661", ["ReadOnlyAccess"])
    r["trust_policy"] = _doc({"Effect": "Allow", "Principal": {"AWS": "arn:aws:iam::444455556661:role/security-audit"}, "Action": "sts:AssumeRole"})
    r["trustedEntity"] = "444455556661"


def can_assume(state: dict, role_name: str, principal_arn: str, external_id: str | None) -> bool:
    rl = m.role(state, role_name) or {}
    for stmt in m._as_list((rl.get("trust_policy") or {}).get("Statement")):
        if stmt.get("Effect") != "Allow" or "sts:AssumeRole" not in [str(a) for a in m._as_list(stmt.get("Action"))]:
            continue
        aws = [str(x) for x in m._as_list((stmt.get("Principal") or {}).get("AWS"))]
        acct = principal_arn.split(":")[4]
        if not (principal_arn in aws or acct in aws or f"arn:aws:iam::{acct}:root" in aws or "*" in aws):
            continue
        ctx = {} if external_id is None else {"sts:ExternalId": external_id}
        if m._cond_matches(stmt.get("Condition"), ctx):
            return True
    return False


def _tr_principal(s):
    return can_assume(s, AUDIT_ROLE, PARTNER_ROLE, EXTERNAL_ID), "the partner's security-audit role (account 444455556666) still cannot assume audit-readonly"


def _tr_extid(s):
    ok, why = _tr_principal(s)
    if not ok:
        return False, why
    if can_assume(s, AUDIT_ROLE, PARTNER_ROLE, None) or can_assume(s, AUDIT_ROLE, PARTNER_ROLE, "guess"):
        return False, "the trust policy does not require the external ID: the partner could be tricked into assuming the role for someone else (confused deputy)"
    return True, ""


def _tr_final(s):
    ok, why = _tr_extid(s)
    if not ok:
        return False, why
    for other in ("arn:aws:iam::444455556661:role/security-audit", "arn:aws:iam::999988887777:role/anyone"):
        if can_assume(s, AUDIT_ROLE, other, EXTERNAL_ID):
            return False, f"{other} can also assume the role: trust exactly the partner's role, not a whole account or '*'"
    return True, ""


def _tr_c_perm(s):
    rl = m.role(s, AUDIT_ROLE) or {}
    return (rl.get("policies") or []) == ["ReadOnlyAccess"] and not rl.get("inlinePolicies"), \
        "audit-readonly must keep exactly ReadOnlyAccess: the problem is the trust policy, not the permissions"


register("aws-iam-cross-account-trust", title="The partner auditor cannot assume our audit role",
         ticket="The external security auditor (account 444455556666, role security-audit) gets AccessDenied assuming audit-readonly. "
                "Our contract requires the external ID acme-audit-2026. Repair the trust policy exactly: right principal, external ID required, "
                "no wildcards.",
         setup=_setup_trust,
         tasks=[("principal", "Make the trust policy name the partner's real role.",
                 "IAM > Roles > audit-readonly > Trust relationships: the account number in the Principal is 444455556661; the partner is 444455556666.", _tr_principal),
                ("external-id", "Require the external ID acme-audit-2026 on sts:AssumeRole.",
                 "Add Condition {StringEquals: {sts:ExternalId: acme-audit-2026}} to the statement. Without it the role is exposed to confused-deputy requests.", _tr_extid),
                ("tight", "Confirm no other account or role can assume it.",
                 "Principal must be the single role ARN arn:aws:iam::444455556666:role/security-audit, not :root and not *.", _tr_final)],
         constraints=[_tr_c_perm],
         limitations=["AssumeRole is evaluated against the trust policy only; the caller's own sts:AssumeRole permission is assumed to exist.",
                      "Session tags, MFA and source-identity conditions are not modelled."])


# ═══ 26. aws-iam-least-privilege-deploy-bot ══════════════════════════════════
BOT = "deploy-bot"
ARTIFACTS = "acme-artifacts-prod"
FN_ARN = f"arn:aws:lambda:us-east-1:{ACCT}:function:release-notifier"
WIDE = "OverpoweredDeployPolicy"


def _setup_bot(state: dict) -> None:
    L.fresh_world(state)
    state["iamPolicies"].append(_pol(WIDE, _doc({"Effect": "Allow", "Action": "*", "Resource": "*"}), "Deploy bot: Action=* (flagged by the audit)"))
    state["iamUsers"].append(_user(BOT, "AIDADEPLOYBOT0000001", [], [WIDE]))
    L.add_bucket(state, ARTIFACTS, [("releases/v1.4.2/app.tar.gz", 52_000_000)], pab=True)


def _bot(s, action, resource):
    return m.iam_decide(s, BOT, action, resource)


def _bot_detached(s):
    user = m.find(s.get("iamUsers"), "name", BOT) or {}
    return WIDE not in (user.get("policies") or []), "deploy-bot still has the Action=* policy OverpoweredDeployPolicy attached"


def _bot_scoped(s):
    ok, why = _bot_detached(s)
    if not ok:
        return False, why
    for act, res in (("s3:PutObject", f"{ARN_S3}{ARTIFACTS}/releases/v1.5.0/app.tar.gz"), ("s3:GetObject", f"{ARN_S3}{ARTIFACTS}/releases/v1.4.2/app.tar.gz"),
                     ("lambda:UpdateFunctionCode", FN_ARN)):
        if not _bot(s, act, res)["allowed"]:
            return False, f"deploy-bot cannot {act} on {res.split(':::')[-1] if 's3' in res else 'release-notifier'}: the deploy would fail"
    return True, ""


def _bot_final(s):
    ok, why = _bot_scoped(s)
    if not ok:
        return False, why
    for act, res in (("iam:CreateAccessKey", f"arn:aws:iam::{ACCT}:user/{BOT}"), ("s3:DeleteBucket", f"{ARN_S3}{ARTIFACTS}"),
                     ("ec2:TerminateInstances", "*"), ("s3:PutObject", f"{ARN_S3}{ARTIFACTS}/config/prod.env"),
                     ("lambda:DeleteFunction", FN_ARN)):
        if _bot(s, act, res)["allowed"]:
            return False, f"deploy-bot can still {act} ({res.split(':::')[-1]}): it should only publish under releases/ and update the one function"
    return True, ""


register("aws-iam-least-privilege-deploy-bot", title="Replace the Action=* policy on the deploy bot",
         ticket="The audit flagged deploy-bot: it has AdministratorAccess-equivalent rights (Action *, Resource *). It only publishes build "
                "artifacts under releases/ in acme-artifacts-prod and updates the release-notifier Lambda. Replace the wildcard with a policy "
                "that allows exactly that and keeps the pipeline green.",
         setup=_setup_bot,
         tasks=[("detach", "Detach OverpoweredDeployPolicy from deploy-bot.",
                 "IAM > Users > deploy-bot > Permissions: detach the customer managed policy with Action *.", _bot_detached),
                ("grant", "Grant s3:PutObject and s3:GetObject on acme-artifacts-prod/releases/* and lambda:UpdateFunctionCode on release-notifier.",
                 "Add an inline policy on the user (or create and attach a managed policy). Resource ARNs: arn:aws:s3:::acme-artifacts-prod/releases/* and the function ARN.", _bot_scoped),
                ("verify", "Confirm the bot cannot delete the bucket, create keys, write outside releases/ or touch EC2.",
                 "IAM > Policy tester with principal deploy-bot: iam:CreateAccessKey and s3:DeleteBucket must be denied.", _bot_final)],
         constraints=[lambda s: (m.find(s.get("iamUsers"), "name", BOT) is not None, "deploy-bot must still exist (the pipeline uses it)")],
         limitations=["Resource-level support differs per service in real IAM; here every listed action accepts a resource ARN.",
                      "Access Analyzer's generated-policy feature is not modelled: you write the policy by hand."])


# ═══ 27. aws-iam-leaked-access-key ═══════════════════════════════════════════
PUB = "ci-publisher"
LEAKED = "AKIAEXAMPLELEAKED01"


def _setup_key(state: dict) -> None:
    L.fresh_world(state)
    state["iamPolicies"].append(_pol("PublishArtifacts", _doc({"Effect": "Allow", "Action": ["s3:PutObject"], "Resource": f"{ARN_S3}acme-artifacts-prod/*"})))
    state["iamUsers"].append(_user(PUB, "AIDACIPUBLISHER000001", [], ["PublishArtifacts"],
                                   [{"id": LEAKED, "created": "2025-03-02T10:00:00Z", "status": "Active",
                                     "lastUsed": "2026-10-01 from 203.0.113.99 (not a CI address)"}]))


def _keys(s):
    return (m.find(s.get("iamUsers"), "name", PUB) or {}).get("accessKeys") or []


def _k_new(s):
    new = [k for k in _keys(s) if k["id"] != LEAKED and k.get("status") == "Active"]
    return bool(new), "no replacement access key exists: create a new key first so the CI pipeline keeps working during rotation"


def _k_off(s):
    ok, why = _k_new(s)
    if not ok:
        return False, why
    leaked = next((k for k in _keys(s) if k["id"] == LEAKED), None)
    return leaked is None or leaked.get("status") != "Active", f"the leaked key {LEAKED} is still Active"


def _k_gone(s):
    ok, why = _k_off(s)
    if not ok:
        return False, why
    return not any(k["id"] == LEAKED for k in _keys(s)), f"the leaked key {LEAKED} is deactivated but still exists: delete it so it can never be re-enabled"


def _k_c_user(s):
    user = m.find(s.get("iamUsers"), "name", PUB)
    return bool(user) and user.get("policies") == ["PublishArtifacts"], "ci-publisher must remain, with its PublishArtifacts policy unchanged (deleting the user breaks the pipeline)"


def _k_c_active(s):
    return sum(1 for k in _keys(s) if k.get("status") == "Active") <= 1, "leave exactly one active key for ci-publisher"


register("aws-iam-leaked-access-key", title="Rotate a CI access key that was committed to a public repository",
         ticket="GitHub secret scanning reports that ci-publisher's access key AKIAEXAMPLELEAKED01 is in a public repo and was used from an "
                "unknown address. Rotate it without breaking the pipeline: new key first, then retire the leaked one.",
         setup=_setup_key,
         tasks=[("create", "Create a replacement access key for ci-publisher.",
                 "IAM > Users > ci-publisher > Security credentials > Create access key. A user can hold two keys; that is what makes zero-downtime rotation possible.", _k_new),
                ("deactivate", "Deactivate the leaked key AKIAEXAMPLELEAKED01.",
                 "Make it Inactive first: reversible, and you can confirm nothing important was using it.", _k_off),
                ("delete", "Delete the leaked key.",
                 "Once it is inactive and nothing broke, delete it. An inactive key can be re-activated by anyone with iam:UpdateAccessKey.", _k_gone)],
         constraints=[_k_c_user, _k_c_active],
         limitations=["The new secret access key is shown once in the console; here only the key ID is stored.",
                      "CloudTrail and Access Analyzer reports are not modelled: you are told which key leaked."])


# ═══ 28. aws-iam-mfa-condition-lockout ═══════════════════════════════════════
ALICE, RUNNER = "alice", "ci-runner"
MFA_POL = "RequireMFAForS3"


def _setup_mfa(state: dict) -> None:
    L.fresh_world(state)
    state["iamPolicies"] += [
        _pol("EngineersS3Access", _doc({"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject"], "Resource": f"{ARN_S3}acme-artifacts-prod/*"})),
        _pol(MFA_POL, _doc({"Sid": "DenyS3WithoutMFA", "Effect": "Deny", "Action": "s3:*", "Resource": "*",
                            "Condition": {"BoolIfExists": {"aws:MultiFactorAuthPresent": "false"}}}), "Engineers must use MFA for S3")]
    state["iamUsers"] += [_user(ALICE, "AIDAALICE000000000001", ["Engineers"]), _user(RUNNER, "AIDACIRUNNER00000001", ["Engineers"])]
    state["iamGroups"].append(_group("Engineers", "AGPAENGINEERS00000001", [ALICE, RUNNER], ["EngineersS3Access", MFA_POL]))
    L.add_bucket(state, "acme-artifacts-prod", [("releases/v1.4.2/app.tar.gz", 52_000_000)], pab=True)


def _mf(s, who, mfa=None):
    ctx = {} if mfa is None else {"aws:MultiFactorAuthPresent": mfa}
    return m.iam_decide(s, who, "s3:GetObject", f"{ARN_S3}acme-artifacts-prod/releases/v1.4.2/app.tar.gz", ctx)


def _mfa_sim(s):
    ok = any(x.get("principal") == RUNNER for x in s.get("policy_simulations") or [])
    return ok, "run the policy tester for ci-runner and s3:GetObject to see the deny"


def _mfa_runner(s):
    r = _mf(s, RUNNER)
    return r["allowed"], f"ci-runner (programmatic, no MFA) is still denied s3:GetObject ({r['decision']}: {r['matched'][0]['policy'] if r['matched'] else ''})"


def _mfa_final(s):
    ok, why = _mfa_runner(s)
    if not ok:
        return False, why
    if _mf(s, ALICE)["allowed"]:
        return False, "alice can use S3 without MFA: the MFA requirement for people must stay"
    if not _mf(s, ALICE, True)["allowed"]:
        return False, "alice cannot use S3 even WITH MFA"
    return True, ""


def _mfa_c(s):
    g = m.find(s.get("iamGroups"), "name", "Engineers") or {}
    return {"EngineersS3Access", MFA_POL} <= set(g.get("policies") or []), "keep both policies attached to Engineers: fix the MFA policy itself"


register("aws-iam-mfa-condition-lockout", title="The MFA guardrail locked the CI runner out of S3",
         ticket="Engineers need MFA for S3, so security attached a deny-without-MFA policy to the group. Since then the CI runner (an IAM "
                "user used by scripts, which cannot do MFA) fails every S3 call. Keep the rule for people; exempt the automation user by name pattern.",
         setup=_setup_mfa,
         tasks=[("simulate", "Run the policy tester for ci-runner and s3:GetObject and read the explicit deny.",
                 "IAM > Policy tester: principal ci-runner, action s3:GetObject. The matching statement is DenyS3WithoutMFA in RequireMFAForS3.", _mfa_sim),
                ("exempt", "Edit RequireMFAForS3 so ci-runner is no longer denied.",
                 "Add a second condition to the deny: StringNotLike on aws:username with the value ci-*. All conditions in a statement must match for the deny to apply.", _mfa_runner),
                ("people", "Confirm alice is still denied without MFA and allowed with it.",
                 "Policy tester: principal alice, with and without 'MFA present' set. Without MFA must be denied.", _mfa_final)],
         constraints=[_mfa_c],
         limitations=["The Policy tester lets you set whether MFA is present; real requests carry that from the session.",
                      "aws:username is set for IAM users; roles use aws:userid or tags in real policies."])


# ═══ 29. aws-iam-group-policy-misattached ════════════════════════════════════
MARIA, OMAR = "maria-dev", "omar-fin"
ANALYTICS = "acme-analytics-lake"
READ_POL = "AnalyticsLakeRead"


def _setup_group(state: dict) -> None:
    L.fresh_world(state)
    state["iamPolicies"].append(_pol(READ_POL, _doc({"Effect": "Allow", "Action": ["s3:GetObject", "s3:ListBucket"],
                                                     "Resource": [f"{ARN_S3}{ANALYTICS}", f"{ARN_S3}{ANALYTICS}/*"]})))
    state["iamUsers"] += [_user(MARIA, "AIDAMARIA0000000001", ["Analysts"]), _user(OMAR, "AIDAOMAR0000000001", ["Finance"])]
    state["iamGroups"] += [_group("Analysts", "AGPAANALYSTS000000001", [MARIA], []), _group("Analytics", "AGPAANALYTICS00000001", [], [READ_POL]),
                           _group("Finance", "AGPAFINANCE0000000001", [OMAR], [])]
    L.add_bucket(state, ANALYTICS, [("curated/sales.parquet", 9_000_000)], pab=True)


def _gp_maria(s):
    r = m.iam_decide(s, MARIA, "s3:GetObject", f"{ARN_S3}{ANALYTICS}/curated/sales.parquet")
    return r["allowed"], "maria-dev still cannot read the analytics lake"


def _gp_clean(s):
    ok, why = _gp_maria(s)
    if not ok:
        return False, why
    g = m.find(s.get("iamGroups"), "name", "Analytics") or {}
    return READ_POL not in (g.get("policies") or []), "the policy is still attached to the empty 'Analytics' group (a typo for 'Analysts')"


def _gp_final(s):
    ok, why = _gp_clean(s)
    if not ok:
        return False, why
    if m.iam_decide(s, MARIA, "s3:PutObject", f"{ARN_S3}{ANALYTICS}/curated/x")["allowed"]:
        return False, "maria-dev can write to the lake: analysts get read-only access"
    if m.iam_decide(s, OMAR, "s3:GetObject", f"{ARN_S3}{ANALYTICS}/curated/sales.parquet")["allowed"]:
        return False, "omar-fin (Finance) can read the analytics lake: only Analysts should"
    return True, ""


register("aws-iam-group-policy-misattached", title="A new analyst cannot read the data lake",
         ticket="maria-dev joined the Analysts group today and gets AccessDenied on the analytics lake. The read policy exists; check where "
                "it is attached. Fix it so analysts can read, Finance still cannot, and the stray group is cleaned up.",
         setup=_setup_group,
         tasks=[("attach", "Attach AnalyticsLakeRead to the Analysts group.",
                 "IAM > User groups: there is 'Analysts' (where maria is) and 'Analytics' (empty). The policy sits on the wrong one.", _gp_maria),
                ("clean", "Remove the policy from the empty Analytics group.",
                 "IAM > User groups > Analytics > Permissions: detach AnalyticsLakeRead.", _gp_clean),
                ("verify", "Confirm analysts are read-only and Finance has no access.",
                 "Policy tester: maria-dev s3:PutObject must be denied; omar-fin s3:GetObject must be denied.", _gp_final)],
         constraints=[lambda s: (bool(m.find(s.get("iamPolicies"), "name", READ_POL)) and
                                 json.dumps(m.policy_document(s, READ_POL), sort_keys=True).count("s3:PutObject") == 0,
                                 "the AnalyticsLakeRead policy must not be edited to add write access")],
         limitations=["Group membership cannot be edited in this lab: users are already in the right groups.",
                      "Only identity policies are evaluated; the bucket itself has no bucket policy."])
