"""Graded AWS access labs: S3 public website, S3 cross-account access, IAM explicit deny, Lambda timeout + execution role."""

from __future__ import annotations

from . import aws_labs as L
from . import aws_labs_model as m
from .aws_labs import register

ANON = {"type": "anonymous", "arn": "", "account": ""}

# ═══ 7. aws-s3-public-site-denied ════════════════════════════════════════════
SITE = "acme-marketing-site-prod"
EXPORTS = "acme-customer-exports"
SITE_OBJECTS = [("index.html", 4302), ("error.html", 900), ("assets/app.css", 8112), ("assets/logo.svg", 2150), ("press/kit.pdf", 2_400_000)]


def _setup_site(state: dict) -> None:
    L.fresh_world(state)
    policy = {"Version": "2012-10-17", "Statement": [{
        "Sid": "PublicReadAssets", "Effect": "Allow", "Principal": "*", "Action": "s3:GetObject",
        "Resource": f"arn:aws:s3:::{SITE}/assets/*"}]}
    L.add_bucket(state, SITE, SITE_OBJECTS, pab=True, policy=policy, website=True)
    L.add_bucket(state, EXPORTS, [("exports/2026-09/customers.csv", 52_000_000), ("exports/2026-10/customers.csv", 54_000_000)], pab=True)


def _anon(s, action, key=None, bucket=SITE):
    return m.s3_decide(s, ANON, action, bucket, key)


def _site_pab(s):
    pab = (m.bucket(s, SITE) or {}).get("publicAccessBlock") or {}
    bad = [k for k in ("BlockPublicPolicy", "RestrictPublicBuckets") if pab.get(k)]
    return not bad, "Block Public Access still prevents a public bucket policy from working"


def _site_read(s):
    for key in ("index.html", "assets/app.css", "press/kit.pdf"):
        r = _anon(s, "s3:GetObject", key)
        if not r["allowed"]:
            return False, f"an anonymous GET of {key} is still denied"
    return True, ""


def _site_final(s):
    ok, why = _site_read(s)
    if not ok:
        return False, why
    for action, key in (("s3:ListBucket", None), ("s3:PutObject", "defaced.html"), ("s3:DeleteObject", "index.html")):
        if _anon(s, action, key)["allowed"]:
            return False, f"anonymous callers can also perform {action}: only read access to the site's objects should be public"
    if _anon(s, "s3:GetObject", "exports/2026-10/customers.csv", EXPORTS)["allowed"]:
        return False, "the customer exports bucket became publicly readable"
    return True, ""


def _site_c_exports(s):
    b = m.bucket(s, EXPORTS) or {}
    pab = b.get("publicAccessBlock") or {}
    return all(pab.get(k) for k in m.PAB_KEYS) and not m.policy_is_public(m.policy_of(b)), \
        "customer exports must keep all four Block Public Access settings on and have no public policy"


def _site_c_site(s):
    b = m.bucket(s, SITE) or {}
    return b.get("website") is True and str(b.get("encryption", "None")).lower() != "none", "the site bucket must keep static website hosting and default encryption"


register("aws-s3-public-site-denied", title="The marketing website returns 403 Forbidden",
         ticket="www.acme.example is served from the S3 static website bucket acme-marketing-site-prod and every page returns 403. "
                "A bucket policy exists. Make the site publicly readable, and nothing more: the customer exports bucket must stay private.",
         setup=_setup_site,
         tasks=[("pab", "Turn off the Block Public Access settings that stop a public bucket policy from working.",
                 "S3 > bucket > Permissions > Block public access. BlockPublicPolicy rejects saving a public policy; RestrictPublicBuckets ignores one that exists.", _site_pab),
                ("policy", "Fix the bucket policy so anonymous visitors can GET every page of the site.",
                 "The only statement covers assets/* but index.html lives at the bucket root. Resource should be arn:aws:s3:::acme-marketing-site-prod/*.", _site_read),
                ("least-privilege", "Confirm only GetObject is public: no listing, writing or deleting, and the exports bucket stays private.",
                 "Use the access tester on the Permissions tab with Anonymous as the caller.", _site_final)],
         constraints=[_site_c_exports, _site_c_site],
         limitations=["Object ACLs are not modelled (Object Ownership is 'bucket owner enforced', ACLs are disabled).",
                      "The website endpoint is HTTP only; a production site would put CloudFront in front. Requests are evaluated as TLS requests."])


# ═══ 8. aws-s3-cross-account-denied ══════════════════════════════════════════
FEED = "acme-partner-feed"
PARTNER = "arn:aws:iam::210987654321:role/analytics-reader"
WRONG_PARTNER = "arn:aws:iam::210987654312:role/analytics-reader"  # two digits transposed


def _setup_feed(state: dict) -> None:
    L.fresh_world(state)
    policy = {"Version": "2012-10-17", "Statement": [
        {"Sid": "TlsOnly", "Effect": "Deny", "Principal": "*", "Action": "s3:*",
         "Resource": [f"arn:aws:s3:::{FEED}", f"arn:aws:s3:::{FEED}/*"], "Condition": {"Bool": {"aws:SecureTransport": "false"}}},
        {"Sid": "PartnerRead", "Effect": "Allow", "Principal": {"AWS": WRONG_PARTNER}, "Action": "s3:GetObject",
         "Resource": f"arn:aws:s3:::{FEED}/partner-feed/*"},
        {"Sid": "PartnerList", "Effect": "Allow", "Principal": {"AWS": WRONG_PARTNER}, "Action": "s3:ListBucket",
         "Resource": f"arn:aws:s3:::{FEED}/*"}]}
    L.add_bucket(state, FEED, [("partner-feed/2026-10/orders.csv", 1_200_000), ("partner-feed/2026-09/orders.csv", 1_150_000),
                               ("internal/payroll.csv", 88_000)], pab=True, policy=policy)


def _partner(s, action, key=None, secure=True):
    return m.s3_decide(s, {"type": "aws", "arn": PARTNER, "account": "210987654321"}, action, FEED, key, secure=secure)


def _feed_get(s):
    r = _partner(s, "s3:GetObject", "partner-feed/2026-10/orders.csv")
    return r["allowed"], "the partner role still cannot GetObject under partner-feed/"


def _feed_list(s):
    r = _partner(s, "s3:ListBucket")
    return r["allowed"], "the partner role still cannot ListBucket on acme-partner-feed"


def _feed_final(s):
    for pred in (_feed_get, _feed_list):
        ok, why = pred(s)
        if not ok:
            return False, why
    for action, key in (("s3:GetObject", "internal/payroll.csv"), ("s3:PutObject", "partner-feed/x.csv"), ("s3:DeleteObject", "partner-feed/2026-10/orders.csv")):
        if _partner(s, action, key)["allowed"]:
            return False, f"the partner can also {action} {key}: scope the grant to read-only on partner-feed/"
    if m.s3_decide(s, ANON, "s3:GetObject", FEED, "partner-feed/2026-10/orders.csv")["allowed"]:
        return False, "anonymous callers can read the feed"
    return True, ""


def _feed_c_pab(s):
    pab = (m.bucket(s, FEED) or {}).get("publicAccessBlock") or {}
    return all(pab.get(k) for k in m.PAB_KEYS), "Block Public Access must stay fully on: cross-account access is granted to a named principal, not by making the bucket public"


def _feed_c_tls(s):
    r = _partner(s, "s3:GetObject", "partner-feed/2026-10/orders.csv", secure=False)
    return not r["allowed"], "the TLS-only deny statement was removed or weakened: plain HTTP requests must stay refused"


register("aws-s3-cross-account-denied", title="Partner account gets AccessDenied on the data feed",
         ticket="The partner's analytics-reader role (account 210987654321) gets AccessDenied reading and listing acme-partner-feed. "
                "Fix our bucket policy so they can read their prefix, and nothing else, without making the bucket public.",
         setup=_setup_feed,
         tasks=[("get", "Let the partner role GetObject under partner-feed/.",
                 "Compare the Principal ARN in the PartnerRead statement with the partner's real role ARN, character by character.", _feed_get),
                ("list", "Let the partner role ListBucket on the bucket.",
                 "s3:ListBucket is a bucket-level action: its Resource must be arn:aws:s3:::acme-partner-feed, not .../*.", _feed_list),
                ("scoped", "Confirm the grant is read-only and limited to partner-feed/ (internal/ stays hidden).",
                 "Use the access tester with the partner role ARN as the caller on internal/payroll.csv and on PutObject.", _feed_final)],
         constraints=[_feed_c_pab, _feed_c_tls],
         limitations=["Cross-account access needs an allow on BOTH sides; the partner's own IAM policy is assumed to allow s3:GetObject and s3:ListBucket.",
                      "The s3:prefix condition key for ListBucket is not modelled, so listing is all-or-nothing.",
                      "KMS key policies for SSE-KMS buckets are not modelled."])


# ═══ 9. aws-iam-explicit-deny ════════════════════════════════════════════════
DEV_USER = "developer-user"
DEV_INST = "i-0f7a9b1c3d5e20601"
PROD_INST = "i-0f7a9b1c3d5e20602"


def _setup_iam(state: dict) -> None:
    L.fresh_world(state)
    state["iamPolicies"].append({
        "name": "DevGuardrails", "type": "Customer managed", "attached": 1, "created": L.NOW,
        "description": "Team guardrails: protect production instances, keep work in approved regions",
        "document": {"Version": "2012-10-17", "Statement": [
            {"Sid": "DenyInstanceStateChanges", "Effect": "Deny",
             "Action": ["ec2:StartInstances", "ec2:StopInstances", "ec2:RebootInstances", "ec2:TerminateInstances"], "Resource": "*"},
            {"Sid": "DenyOutsideApprovedRegions", "Effect": "Deny", "Action": "ec2:*", "Resource": "*",
             "Condition": {"StringNotEquals": {"aws:RequestedRegion": ["us-east-1", "us-west-2"]}}}]}})
    state["iamUsers"] += [
        {"id": "AIDADEVUSER0000000001", "name": DEV_USER, "created": L.NOW, "consoleAccess": True, "groups": ["Developers"], "policies": [], "accessKeys": []},
        {"id": "AIDAADMINUSER000000002", "name": "admin-user", "created": L.NOW, "consoleAccess": True, "groups": ["Administrators"], "policies": [], "accessKeys": []}]
    state["iamGroups"] += [
        {"id": "AGPADEVELOPERS0000001", "name": "Developers", "created": L.NOW, "users": [DEV_USER], "policies": ["PowerUserAccess", "DevGuardrails"]},
        {"id": "AGPAADMINISTRATORS0002", "name": "Administrators", "created": L.NOW, "users": ["admin-user"], "policies": ["AdministratorAccess"]}]
    L.add_volume(state, "vol-0f7a9b1c3d5e20611", 8, attached=DEV_INST, device="/dev/xvda")
    L.add_volume(state, "vol-0f7a9b1c3d5e20612", 8, attached=PROD_INST, device="/dev/xvda")
    L.add_instance(state, DEV_INST, "batch-dev-01", sgs=[L.DEFAULT_SG], ip="172.31.9.71", state_="stopped", root_vol="vol-0f7a9b1c3d5e20611",
                   tags={"Environment": "dev"})
    L.add_instance(state, PROD_INST, "billing-prod-01", sgs=[L.DEFAULT_SG], ip="172.31.9.72", state_="stopped", root_vol="vol-0f7a9b1c3d5e20612",
                   tags={"Environment": "production"})


def _iam(s, action, inst_id, ctx=None):
    inst = m.instance(s, inst_id)
    return m.iam_decide(s, DEV_USER, action, m.instance_arn(s, inst), ctx)


def _iam_sim(s):
    ok = any(x.get("principal") == DEV_USER and str(x.get("action", "")).lower().startswith("ec2:") for x in s.get("policy_simulations") or [])
    return ok, "run the policy tester for developer-user and ec2:StartInstances to see which statement denies it"


def _iam_dev(s):
    r = _iam(s, "ec2:StartInstances", DEV_INST)
    return r["allowed"], "developer-user is still denied ec2:StartInstances on batch-dev-01"


def _iam_final(s):
    ok, why = _iam_dev(s)
    if not ok:
        return False, why
    for action in ("ec2:StartInstances", "ec2:StopInstances"):
        if _iam(s, action, PROD_INST)["allowed"]:
            return False, f"developer-user can now {action} on the PRODUCTION instance: the guardrail must keep protecting it"
    if _iam(s, "ec2:StartInstances", DEV_INST, {"aws:RequestedRegion": "eu-west-1"})["allowed"]:
        return False, "the approved-region guardrail no longer applies"
    return True, ""


def _iam_c_attach(s):
    g = m.find(s.get("iamGroups"), "name", "Developers") or {}
    u = m.find(s.get("iamUsers"), "name", DEV_USER) or {}
    pols = list(g.get("policies") or []) + list(u.get("policies") or [])
    if "AdministratorAccess" in pols:
        return False, "developer-user must not be given AdministratorAccess to get around the deny"
    return "PowerUserAccess" in pols and "DevGuardrails" in (g.get("policies") or []), \
        "Developers must keep PowerUserAccess and the DevGuardrails policy (the guardrail is edited, not detached)"


register("aws-iam-explicit-deny", title="Developers get AccessDenied starting their own dev instances",
         ticket="developer-user (group Developers: PowerUserAccess + DevGuardrails) gets 'explicit deny' starting batch-dev-01, a dev instance. "
                "The guardrail was meant to protect PRODUCTION instances only. Fix the policy so dev work flows and production stays protected.",
         setup=_setup_iam,
         tasks=[("simulate", "Run the IAM policy tester for developer-user and ec2:StartInstances.",
                 "IAM > Policy tester: pick developer-user, action ec2:StartInstances, resource batch-dev-01. It lists the statement that decides.", _iam_sim),
                ("dev-start", "Let developer-user start the dev instance batch-dev-01.",
                 "An explicit Deny always beats any Allow, so adding permissions cannot fix it. Edit the Deny statement in DevGuardrails.", _iam_dev),
                ("prod-protected", "Keep production protected: developer-user must still be denied on billing-prod-01 and outside approved regions.",
                 "Scope the Deny with a Condition on the resource tag: StringEquals ec2:ResourceTag/Environment = production.", _iam_final)],
         constraints=[_iam_c_attach],
         limitations=["Policy evaluation covers identity policies only (no SCPs, permission boundaries, session policies or resource policies).",
                      "AWS managed policies are approximations of the real documents."])


# ═══ 10. aws-lambda-timeout-permission ═══════════════════════════════════════
FN = "invoice-exporter"
FN_ROLE = "invoice-exporter-role"
ARCHIVE = "acme-invoices-archive"
TARGET_KEY = f"arn:aws:s3:::{ARCHIVE}/exports/2026-10.csv"


def _setup_lambda(state: dict) -> None:
    L.fresh_world(state)
    r = L.add_role(state, FN_ROLE, "ec2.amazonaws.com", ["AWSLambdaBasicExecutionRole"])
    r["trust_policy"]["Statement"][0]["Principal"] = {"Service": "ec2.amazonaws.com"}
    state["iamPolicies"].append({"name": "InvoiceArchiveReadOnly", "type": "Customer managed", "attached": 0, "created": L.NOW,
                                 "description": "Read invoices from the archive bucket",
                                 "document": {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": ["s3:GetObject", "s3:ListBucket"],
                                                                                          "Resource": [f"arn:aws:s3:::{ARCHIVE}", f"arn:aws:s3:::{ARCHIVE}/*"]}]}})
    L.add_bucket(state, ARCHIVE, [("exports/2026-09.csv", 3_200_000)], pab=True)
    state["genericResources"]["lambda"]["functions"].append({
        "id": "fn-0a1b2c3d4e5f6071", "region": L.REGION, "name": FN, "created": L.NOW, "tags": {"Environment": "production"},
        "runtime": "Python 3.12", "memory": 128, "timeout": 3, "status": "Active", "handler": "app.handler", "role": FN_ROLE,
        "code": "def handler(event, context):\n    rows = build_month_export(event['month'])   # CPU-heavy\n    s3.put_object(Bucket='acme-invoices-archive', Key='exports/2026-10.csv', Body=rows)\n    return {'statusCode': 200}\n",
        "env": {"ARCHIVE_BUCKET": ARCHIVE}, "triggers": [{"type": "EventBridge", "detail": "monthly-invoice-export (cron)"}],
        "invocationHistory": [], "invocations_24h": 0,
        "sim": {"cpuSeconds": 0.52, "requires": [{"action": "s3:PutObject", "resource": TARGET_KEY}]}})


def _fn(s):
    return m.lambda_fn(s, FN) or {}


def _lm_trust(s):
    return m.role_trusts(s, FN_ROLE, "lambda.amazonaws.com"), "Lambda still cannot assume invoice-exporter-role"


def _lm_perm(s):
    r = m.iam_decide(s, FN_ROLE, "s3:PutObject", TARGET_KEY)
    return r["allowed"], "invoice-exporter-role still cannot s3:PutObject into the archive exports/ prefix"


def _lm_final(s):
    for pred in (_lm_trust, _lm_perm):
        ok, why = pred(s)
        if not ok:
            return False, why
    r = m.lambda_simulate(s, _fn(s))
    if r["status"] != "ok":
        return False, f"a test invocation still fails: {r['message']}"
    return True, ""


def _lm_c_least(s):
    for action, res in (("s3:DeleteObject", TARGET_KEY), ("s3:PutObject", "arn:aws:s3:::some-other-bucket/x"), ("iam:CreateUser", "*")):
        if m.iam_decide(s, FN_ROLE, action, res)["allowed"]:
            return False, f"the execution role is over-privileged: it can also {action} on {res}; grant only s3:PutObject on the archive exports/ prefix"
    return True, ""


def _lm_c_fn(s):
    f = _fn(s)
    return bool(f) and 1 <= int(f.get("timeout") or 0) <= 900 and f.get("role") == FN_ROLE, "the function must keep its name and execution role (timeout 1-900 s)"


register("aws-lambda-timeout-permission", title="Monthly invoice export Lambda fails three different ways",
         ticket="The monthly invoice-exporter Lambda has never completed. Testing it shows a different error after every fix. "
                "Work through it: make the role usable by Lambda, give it exactly the S3 access it needs, and make the function finish in time.",
         setup=_setup_lambda,
         tasks=[("trust", "Make the execution role assumable by Lambda.",
                 "IAM > Roles > invoice-exporter-role > Trust relationships: the Principal service must be lambda.amazonaws.com.", _lm_trust),
                ("permission", "Allow the role to PutObject into acme-invoices-archive under exports/ only.",
                 "Add an inline or customer policy: s3:PutObject on arn:aws:s3:::acme-invoices-archive/exports/*. InvoiceArchiveReadOnly is read-only and too broad on resource.", _lm_perm),
                ("invoke", "Test-invoke the function successfully.",
                 "'Task timed out after 3.00 seconds': raise the timeout (max 900 s) or the memory (CPU scales with memory; 1,769 MB is one vCPU).", _lm_final)],
         constraints=[_lm_c_least, _lm_c_fn],
         limitations=["Duration is modelled as CPU work divided by the vCPU share memory buys; real durations vary run to run.",
                      "The function body is not executed: its S3 write and CPU cost are declared by the lab.",
                      "Only the S3 call the function makes is checked against the role's identity policies."])
