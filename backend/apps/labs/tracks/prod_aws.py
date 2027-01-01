"""AWS: pod identities, organisation guardrails, private connectivity, S3 data protection, cost, AI services, tracing and backup."""
from .product_kit import NAME, plab, verdict


def _irsa_check(w):
    role, sa = w["role"]["orders-s3"], w["serviceaccount"]["orders/orders-api"]
    good = role["trusted-subject"] == "system:serviceaccount:orders:orders-api" and sa["role-arn"] == role["arn"] and w["pod"]["orders-api"]["restarts"] > 0
    return verdict(good, "orders-api: ListObjectsV2 on fixitlab-orders-invoices succeeded", "orders-api: AccessDenied: Not authorized to perform sts:AssumeRoleWithWebIdentity")


def _restart(w, name, opts):
    if name not in w["pod"]:
        return False, f"deployment/{name}: not found"
    w["pod"][name]["restarts"] += 1
    return True, f"deployment.apps/{name} restarted"


plab("aws", "aws-irsa-trust-subject", "medium", "Orders API Pods Get AccessDenied From STS",
     ticket="INC-4211: after the move to namespace `orders`, the orders-api pods on fixitlab-prod can no longer read their invoice bucket.",
     symptom="The pod log shows AccessDenied on sts:AssumeRoleWithWebIdentity.", goal="The pods assume their own role again through IAM roles for service accounts.",
     world={"role": {"orders-s3": {"arn": "arn:aws:iam::123456789012:role/orders-s3", "trusted-subject": "system:serviceaccount:default:orders-api", "policy": "orders-invoices-read"}},
            "serviceaccount": {"orders/orders-api": {"role-arn": "-"}}, "pod": {"orders-api": {"namespace": "orders", "restarts": 0}}},
     verbs=[("show", "aws iam get-role", "role", {"--role-name": NAME}),
            ("set", "aws iam update-assume-role-policy", "role", {"--role-name": NAME, "--subject": "trusted-subject"}),
            ("list", "kubectl get serviceaccounts", "serviceaccount"),
            ("set", "kubectl annotate serviceaccount", "serviceaccount", {"--role-arn": "role-arn"}),
            ("do", "kubectl rollout restart deployment", _restart),
            ("run", "kubectl logs deploy/orders-api", _irsa_check)],
     tasks=[("The role trusts the service account the pods run as", ("role/orders-s3/trusted-subject", "system:serviceaccount:orders:orders-api")),
            ("The service account is annotated with the role ARN", ("serviceaccount/orders/orders-api/role-arn", "arn:aws:iam::123456789012:role/orders-s3")),
            ("The restarted pods list the bucket", lambda w: _irsa_check(w)[0])],
     keep=("The trust is not widened and the role keeps its policy", [("role/orders-s3/policy", "orders-invoices-read"), ("role/orders-s3/trusted-subject", lambda v: "*" not in v)]),
     fix=["aws iam update-assume-role-policy --role-name orders-s3 --subject system:serviceaccount:orders:orders-api",
          "kubectl annotate serviceaccount orders/orders-api --role-arn arn:aws:iam::123456789012:role/orders-s3", "kubectl rollout restart deployment orders-api"],
     damage=[["aws iam update-assume-role-policy --role-name orders-s3 --subject 'system:serviceaccount:*:*'"]],
     hints=["`kubectl logs deploy/orders-api` shows what STS refuses.", "Compare the subject in the role's trust policy with the namespace and account the pods use.",
            "Both the trust subject and the annotation are needed, and pods read the annotation only when they start."], learn=["IAM roles for service accounts", "OIDC trust conditions"])


def _podid_check(w):
    a = w["association"]
    good = w["addon"]["eks-pod-identity-agent"]["status"] == "ACTIVE" and any(x["namespace"] == "billing" and x["service-account"] == "billing-worker" and x["role"] == "billing-sqs" for x in a.values()) and w["pod"]["billing-worker"]["restarts"] > 0
    return verdict(good, "billing-worker: ReceiveMessage from billing-events succeeded", "billing-worker: NoCredentialProviders: no valid credential sources")


plab("aws", "aws-eks-pod-identity-missing", "medium", "Billing Worker Has No AWS Credentials",
     ticket="INC-4230: billing-worker moved to EKS Pod Identity last night and has processed nothing since.",
     symptom="The worker logs NoCredentialProviders and the queue grows.", goal="The worker receives credentials from EKS Pod Identity.",
     world={"addon": {"vpc-cni": {"status": "ACTIVE"}, "eks-pod-identity-agent": {"status": "NOT_INSTALLED"}},
            "association": {"a-ledger": {"namespace": "billing", "service-account": "ledger", "role": "ledger-rds"}},
            "pod": {"billing-worker": {"namespace": "billing", "restarts": 0}}},
     verbs=[("list", "aws eks list-addons", "addon"), ("set", "aws eks create-addon", "addon", {"--addon-name": NAME, "--status": ("status", ["ACTIVE"])}),
            ("list", "aws eks list-pod-identity-associations", "association"),
            ("add", "aws eks create-pod-identity-association", "association", {"--association-id": NAME, "--namespace": "namespace", "--service-account": "service-account", "--role": "role"}, {"namespace": "", "service-account": "", "role": ""}),
            ("del", "aws eks delete-pod-identity-association", "association", {"--association-id": NAME}),
            ("do", "kubectl rollout restart deployment", _restart), ("run", "kubectl logs deploy/billing-worker", _podid_check)],
     tasks=[("The Pod Identity agent add-on is active", ("addon/eks-pod-identity-agent/status", "ACTIVE")),
            ("billing/billing-worker is associated with the billing-sqs role", lambda w: any(x["service-account"] == "billing-worker" and x["role"] == "billing-sqs" and x["namespace"] == "billing" for x in w["association"].values())),
            ("The restarted worker reads the queue", lambda w: _podid_check(w)[0])],
     keep=("The ledger association is unchanged", [("association/a-ledger/role", "ledger-rds"), ("association/a-ledger/service-account", "ledger")]),
     fix=["aws eks create-addon --addon-name eks-pod-identity-agent --status ACTIVE",
          "aws eks create-pod-identity-association a-billing --namespace billing --service-account billing-worker --role billing-sqs", "kubectl rollout restart deployment billing-worker"],
     damage=[["aws eks delete-pod-identity-association a-ledger"]],
     hints=["List the add-ons and the associations.", "Pod Identity needs an agent on the nodes as well as an association.", "The association names a namespace, a service account and a role."],
     learn=["EKS Pod Identity", "Agent add-on and associations"])


def _scp_check(w):
    scp = w["scp"]["deny-regions"]
    good = "eu-central-1" in scp["allowed-regions"] and "workloads" in scp["targets"]
    return verdict(good, "terraform apply: 3 added in eu-central-1", "UnauthorizedOperation: explicit deny in service control policy deny-regions")


plab("aws", "aws-scp-region-deny", "hard", "Frankfurt Rollout Blocked by a Service Control Policy",
     ticket="CHG-1182: the payments team must deploy into eu-central-1; every call there is refused, even for administrators of the account.",
     symptom="Calls in eu-central-1 end in an explicit deny from a service control policy.", goal="eu-central-1 is permitted while the region guardrail stays in force.",
     world={"scp": {"deny-regions": {"allowed-regions": ["ap-south-1", "us-east-1"], "targets": ["workloads", "sandbox"], "effect": "Deny"},
                    "deny-leave-org": {"allowed-regions": [], "targets": ["root"], "effect": "Deny"}}},
     verbs=[("list", "aws organizations list-policies", "scp"), ("show", "aws organizations describe-policy", "scp", {"--policy-id": NAME}),
            ("set", "aws organizations update-policy", "scp", {"--policy-id": NAME, "--allowed-regions": "allowed-regions", "--targets": "targets"}),
            ("del", "aws organizations delete-policy", "scp", {"--policy-id": NAME}),
            ("run", "aws organizations simulate-deploy", _scp_check)],
     tasks=[("The guardrail allows eu-central-1", ("scp/deny-regions/allowed-regions", lambda v: "eu-central-1" in v)),
            ("The regions already in use stay allowed", ("scp/deny-regions/allowed-regions", lambda v: {"ap-south-1", "us-east-1", "eu-central-1"} <= set(v))),
            ("A deployment in eu-central-1 succeeds", lambda w: _scp_check(w)[0])],
     keep=("The policy stays attached to both organisational units and only the approved region is added",
           [("scp/deny-regions/targets", lambda v: set(v or []) == {"workloads", "sandbox"}), ("scp/deny-regions/allowed-regions", lambda v: v is not None and set(v) <= {"ap-south-1", "us-east-1", "eu-central-1"}),
            ("scp/deny-leave-org/effect", "Deny")]),
     fix=["aws organizations update-policy --policy-id deny-regions --allowed-regions ap-south-1,us-east-1,eu-central-1", "aws organizations simulate-deploy"],
     partial=[["aws organizations update-policy --policy-id deny-regions --allowed-regions eu-central-1"]],
     damage=[["aws organizations update-policy --policy-id deny-regions --targets sandbox"]],
     hints=["Account administrators are still limited by organisation policies.", "`aws organizations describe-policy --policy-id deny-regions`.", "Add the region to the allowed list; the list replaces the old one."],
     learn=["Service control policies", "Guardrails above IAM"])


def _ct_check(w):
    a = w["account"]["payments-dr"]
    good = a["ou"] == "Workloads" and a["enrollment"] == "Enrolled" and not w["control"]["cloudtrail-enabled"]["drifted"]
    return verdict(good, "landing zone: no drift", "landing zone: drift detected (unenrolled account or a changed mandatory control)")


plab("aws", "aws-control-tower-drift", "medium", "Landing Zone Reports Drift",
     ticket="SEC-77: Control Tower shows drift. A DR account was created by hand and somebody switched off a mandatory control's trail.",
     symptom="The account payments-dr is outside governance and one control is drifted.", goal="The account is governed and the landing zone has no drift.",
     world={"account": {"payments": {"ou": "Workloads", "enrollment": "Enrolled"}, "payments-dr": {"ou": "Root", "enrollment": "Not enrolled"}},
            "control": {"cloudtrail-enabled": {"guidance": "mandatory", "drifted": True}, "s3-public-read": {"guidance": "strongly-recommended", "drifted": False}}},
     verbs=[("list", "aws controltower list-accounts", "account"), ("list", "aws controltower list-controls", "control"),
            ("set", "aws organizations move-account", "account", {"--account": NAME, "--destination-ou": ("ou", ["Workloads", "Sandbox", "Root"])}),
            ("set", "aws controltower enroll-account", "account", {"--account": NAME, "--baseline": ("enrollment", ["Enrolled"])}),
            ("set", "aws controltower reset-control", "control", {"--control": NAME, "--drifted": "drifted"}),
            ("run", "aws controltower get-drift", _ct_check)],
     tasks=[("payments-dr sits in the Workloads organisational unit", ("account/payments-dr/ou", "Workloads")),
            ("payments-dr is enrolled", ("account/payments-dr/enrollment", "Enrolled")),
            ("The mandatory control is reset and no drift remains", lambda w: _ct_check(w)[0])],
     keep=("The production payments account is untouched", [("account/payments/ou", "Workloads"), ("account/payments/enrollment", "Enrolled")]),
     fix=["aws organizations move-account --account payments-dr --destination-ou Workloads", "aws controltower enroll-account --account payments-dr --baseline Enrolled",
          "aws controltower reset-control --control cloudtrail-enabled --drifted false", "aws controltower get-drift"],
     damage=[["aws organizations move-account --account payments --destination-ou Sandbox"]],
     hints=["Two different things are reported: list the accounts and the controls.", "An account is governed only after it is in a registered OU and enrolled.",
            "The drifted control is reset, not deleted."], learn=["Control Tower enrolment", "Drift"])


def _pl_check(w):
    e, sg = w["endpoint"]["vpce-pay"], w["security-group"]["sg-vpce"]
    if e["state"] != "available":
        return False, f"curl: (6) could not resolve payments.internal.fixitlab.local (endpoint {e['state']})"
    if not e["private-dns"]:
        return False, "curl: (6) could not resolve payments.internal.fixitlab.local"
    return verdict("10.20.30.0/24:443" in sg["ingress"], "HTTP/1.1 200 OK via vpce-pay", "curl: (28) connection timed out")


plab("aws", "aws-privatelink-endpoint", "hard", "Private Endpoint to the Payments Service Does Not Answer",
     ticket="INC-4255: api-prod-01 must reach the payments provider over PrivateLink. The endpoint was created this morning and calls fail.",
     symptom="The service name does not resolve from the API subnet.", goal="api-prod-01 reaches the service privately on port 443.",
     world={"endpoint": {"vpce-pay": {"service": "com.amazonaws.vpce.payments", "state": "pendingAcceptance", "private-dns": False, "security-group": "sg-vpce"}},
            "security-group": {"sg-vpce": {"ingress": ["10.20.40.0/24:443"]}}},
     verbs=[("show", "aws ec2 describe-vpc-endpoints", "endpoint", {"--vpc-endpoint-ids": NAME}),
            ("set", "aws ec2 accept-vpc-endpoint-connections", "endpoint", {"--vpc-endpoint-ids": NAME, "--state": ("state", ["available"])}),
            ("set", "aws ec2 modify-vpc-endpoint", "endpoint", {"--vpc-endpoint-id": NAME, "--private-dns-enabled": "private-dns"}),
            ("show", "aws ec2 describe-security-groups", "security-group", {"--group-ids": NAME}),
            ("set", "aws ec2 authorize-security-group-ingress", "security-group", {"--group-id": NAME, "--rules": "ingress"}),
            ("run", "curl-payments", _pl_check)],
     tasks=[("The endpoint connection is accepted", ("endpoint/vpce-pay/state", "available")), ("Private DNS is on for the endpoint", ("endpoint/vpce-pay/private-dns", True)),
            ("The API subnet gets an answer on 443", lambda w: _pl_check(w)[0])],
     keep=("The endpoint is not opened to the world", ("security-group/sg-vpce/ingress", lambda v: not any(r.startswith("0.0.0.0") for r in v))),
     fix=["aws ec2 accept-vpc-endpoint-connections --vpc-endpoint-ids vpce-pay --state available", "aws ec2 modify-vpc-endpoint --vpc-endpoint-id vpce-pay --private-dns-enabled true",
          "aws ec2 authorize-security-group-ingress --group-id sg-vpce --rules 10.20.40.0/24:443,10.20.30.0/24:443", "curl-payments"],
     damage=[["aws ec2 authorize-security-group-ingress --group-id sg-vpce --rules 0.0.0.0/0:443,10.20.30.0/24:443"]],
     hints=["`curl-payments` repeats the failing call.", "Look at the endpoint's state and private DNS, then its security group.", "api-prod-01 is in 10.20.30.0/24; the rule list given replaces the old list."],
     learn=["Interface endpoints", "PrivateLink acceptance and private DNS"])


def _repl_check(w):
    src, dst, rule = w["bucket"]["fixitlab-invoices"], w["bucket"]["fixitlab-invoices-dr"], w["replication"]["dr-copy"]
    good = src["versioning"] == "Enabled" and dst["versioning"] == "Enabled" and rule["status"] == "Enabled" and rule["prefix"] == "-"
    return verdict(good, "head-object invoices/2026/12/INV-9912.pdf in fixitlab-invoices-dr: ReplicationStatus REPLICA", "head-object in fixitlab-invoices-dr: Not Found (404)")


plab("aws", "aws-s3-replication-stalled", "medium", "Invoices Are Not Reaching the DR Bucket",
     ticket="AUD-12: the audit found no invoices in the DR-region bucket since October.", symptom="New invoices never appear in fixitlab-invoices-dr.",
     goal="Every new invoice is replicated to the DR bucket.",
     world={"bucket": {"fixitlab-invoices": {"region": "ap-south-1", "versioning": "Enabled"}, "fixitlab-invoices-dr": {"region": "us-east-1", "versioning": "Suspended"}},
            "replication": {"dr-copy": {"destination": "fixitlab-invoices-dr", "status": "Disabled", "prefix": "archive/"}}},
     verbs=[("show", "aws s3api get-bucket-versioning", "bucket", {"--bucket": NAME}),
            ("set", "aws s3api put-bucket-versioning", "bucket", {"--bucket": NAME, "--status": ("versioning", ["Enabled", "Suspended"])}),
            ("list", "aws s3api get-bucket-replication", "replication"),
            ("set", "aws s3api put-bucket-replication", "replication", {"--rule-id": NAME, "--status": ("status", ["Enabled", "Disabled"]), "--prefix": "prefix"}),
            ("run", "aws s3api head-object-dr", _repl_check)],
     tasks=[("Versioning is enabled on the destination", ("bucket/fixitlab-invoices-dr/versioning", "Enabled")),
            ("The replication rule is enabled for all objects", [("replication/dr-copy/status", "Enabled"), ("replication/dr-copy/prefix", "-")]),
            ("A new invoice appears in the DR bucket", lambda w: _repl_check(w)[0])],
     keep=("The source bucket stays versioned and in its region", [("bucket/fixitlab-invoices/versioning", "Enabled"), ("bucket/fixitlab-invoices/region", "ap-south-1")]),
     fix=["aws s3api put-bucket-versioning --bucket fixitlab-invoices-dr --status Enabled", "aws s3api put-bucket-replication --rule-id dr-copy --status Enabled --prefix -", "aws s3api head-object-dr"],
     damage=[["aws s3api put-bucket-versioning --bucket fixitlab-invoices --status Suspended"]],
     hints=["Replication has requirements on both buckets.", "Check versioning on each bucket, then the rule's status and filter.", "A prefix of `-` means every object."],
     learn=["S3 replication prerequisites", "Replication filters"])


def _lock_check(w):
    b, lc = w["bucket"]["fixitlab-audit-logs"], w["lifecycle"]["logs"]
    good = b["lock-mode"] == "COMPLIANCE" and b["lock-days"] >= 365 and lc["status"] == "Enabled" and lc["transition-days"] == 90 and lc["expire-days"] >= 365
    return verdict(good, "audit check: 1-year immutable retention, cold after 90 days", "audit check failed: retention can be removed or the lifecycle is wrong")


plab("aws", "aws-s3-object-lock-lifecycle", "hard", "Audit Logs Expire After 30 Days and Can Be Deleted",
     ticket="SEC-91: audit logs must be kept unalterable for 365 days and moved to Glacier after 90. Today a lifecycle rule deletes them after 30.",
     symptom="Objects older than a month are gone, and an administrator can delete the rest.", goal="Logs are immutable for a year, tiered at 90 days and not expired early.",
     world={"bucket": {"fixitlab-audit-logs": {"versioning": "Enabled", "lock-mode": "GOVERNANCE", "lock-days": 30, "public-access": "blocked"}},
            "lifecycle": {"logs": {"status": "Enabled", "transition-days": 0, "transition-class": "STANDARD", "expire-days": 30}}},
     verbs=[("show", "aws s3api get-object-lock-configuration", "bucket", {"--bucket": NAME}),
            ("set", "aws s3api put-object-lock-configuration", "bucket", {"--bucket": NAME, "--mode": ("lock-mode", ["GOVERNANCE", "COMPLIANCE"]), "--days": "lock-days"}),
            ("list", "aws s3api get-bucket-lifecycle-configuration", "lifecycle"),
            ("set", "aws s3api put-bucket-lifecycle-configuration", "lifecycle", {"--rule-id": NAME, "--transition-days": "transition-days", "--storage-class": ("transition-class", ["STANDARD", "STANDARD_IA", "GLACIER", "DEEP_ARCHIVE"]), "--expire-days": "expire-days"}),
            ("set", "aws s3api put-bucket-versioning", "bucket", {"--bucket": NAME, "--status": ("versioning", ["Enabled", "Suspended"])}),
            ("run", "aws s3api audit-check", _lock_check)],
     tasks=[("Default retention is COMPLIANCE mode for at least 365 days", [("bucket/fixitlab-audit-logs/lock-mode", "COMPLIANCE"), ("bucket/fixitlab-audit-logs/lock-days", lambda v: v >= 365)]),
            ("Objects move to Glacier after 90 days", [("lifecycle/logs/transition-days", 90), ("lifecycle/logs/transition-class", lambda v: v in ("GLACIER", "DEEP_ARCHIVE"))]),
            ("Nothing expires before the retention ends", ("lifecycle/logs/expire-days", lambda v: v >= 365))],
     keep=("The bucket stays private and versioned", [("bucket/fixitlab-audit-logs/public-access", "blocked"), ("bucket/fixitlab-audit-logs/versioning", "Enabled")]),
     fix=["aws s3api put-object-lock-configuration --bucket fixitlab-audit-logs --mode COMPLIANCE --days 365",
          "aws s3api put-bucket-lifecycle-configuration --rule-id logs --transition-days 90 --storage-class GLACIER --expire-days 400", "aws s3api audit-check"],
     damage=[["aws s3api put-bucket-versioning --bucket fixitlab-audit-logs --status Suspended"]],
     hints=["Two configurations are involved: Object Lock and the lifecycle rule.", "Governance mode can be bypassed by privileged users.", "Expiry must not be shorter than the retention."],
     learn=["Object Lock modes", "Lifecycle transitions and expiry"])


def _sp_check(w):
    plans = [p for p in w["savings-plan"].values() if p["type"] == "Compute"]
    total = sum(p["commitment-cents"] for p in plans)
    return verdict(200 <= total <= 240, f"projected coverage {min(99, total // 3)}%, utilization 100%", f"projected: commitment {total} cents/h against a steady floor of 240 cents/h (utilization suffers above it, coverage below 200)")


plab("aws", "aws-savings-plan-coverage", "easy", "Compute Bill Has No Commitment Discount",
     ticket="FIN-31: on-demand compute is flat at 2.40 USD/hour or more across EC2 and Fargate. Finance approved one Compute Savings Plan sized to the floor.",
     symptom="Savings Plans coverage is 0%.", goal="Cover the steady floor with one Compute Savings Plan without over-committing.",
     world={"usage": {"last-30-days": {"min-hourly-cents": 240, "avg-hourly-cents": 330, "services": "EC2,Fargate,Lambda"}}, "savings-plan": {}},
     verbs=[("show", "aws ce get-cost-and-usage", "usage"), ("list", "aws savingsplans describe-savings-plans", "savings-plan"),
            ("add", "aws savingsplans create-savings-plan", "savings-plan", {"--plan-id": NAME, "--type": ("type", ["Compute", "EC2Instance", "SageMaker"]), "--commitment-cents": "commitment-cents", "--term-years": "term-years"}, {"type": "", "commitment-cents": 0, "term-years": 1}),
            ("del", "aws savingsplans delete-queued-savings-plan", "savings-plan", {"--plan-id": NAME}),
            ("run", "aws ce get-savings-plans-coverage", _sp_check)],
     tasks=[("A Compute Savings Plan exists (it covers EC2, Fargate and Lambda)", lambda w: any(p["type"] == "Compute" for p in w["savings-plan"].values())),
            ("Its commitment is between 2.00 and 2.40 USD per hour", lambda w: _sp_check(w)[0]),
            ("The term is one year, as approved", lambda w: bool(w["savings-plan"]) and all(p["term-years"] == 1 for p in w["savings-plan"].values()))],
     keep=("No second or oversized commitment is bought", lambda w: len(w["savings-plan"]) <= 1 and sum(p["commitment-cents"] for p in w["savings-plan"].values()) <= 240),
     fix=["aws savingsplans create-savings-plan sp-compute --type Compute --commitment-cents 230 --term-years 1", "aws ce get-savings-plans-coverage"],
     partial=[["aws savingsplans create-savings-plan sp-ec2 --type EC2Instance --commitment-cents 230 --term-years 1"]],
     damage=[["aws savingsplans create-savings-plan sp-extra --type Compute --commitment-cents 200 --term-years 3"]],
     hints=["`aws ce get-cost-and-usage` shows the floor and the services.", "Only one plan type also applies to Fargate and Lambda.", "Commit at or slightly under the minimum hourly spend, not the average."],
     learn=["Savings Plan types", "Sizing a commitment"])


def _br_check(w):
    m, p, g = w["model-access"]["anthropic.claude-haiku"], w["role-policy"]["support-bot"], w["guardrail"]["support-pii"]
    if m["status"] != "GRANTED":
        return False, "AccessDeniedException: You don't have access to the model with the specified model ID."
    if "bedrock:InvokeModel" not in p["actions"]:
        return False, "AccessDeniedException: not authorized to perform bedrock:InvokeModel"
    return verdict(g["pii-action"] in ("BLOCK", "ANONYMIZE") and g["attached"], "200 OK; card number in the reply is masked", "200 OK; WARNING: reply echoes the customer's card number")


plab("aws", "aws-bedrock-model-access", "medium", "Support Bot Cannot Call Its Bedrock Model",
     ticket="INC-4302: the support assistant goes live today; InvokeModel fails, and security requires a guardrail that hides card numbers.",
     symptom="InvokeModel returns AccessDeniedException.", goal="The bot calls the model through least-privilege access with the PII guardrail applied.",
     world={"model-access": {"anthropic.claude-haiku": {"status": "NOT_REQUESTED"}},
            "role-policy": {"support-bot": {"actions": ["logs:PutLogEvents"]}}, "guardrail": {"support-pii": {"pii-action": "NONE", "attached": False}}},
     verbs=[("list", "aws bedrock list-model-access", "model-access"),
            ("set", "aws bedrock put-model-access", "model-access", {"--model-id": NAME, "--status": ("status", ["GRANTED"])}),
            ("show", "aws iam get-role-policy", "role-policy", {"--role-name": NAME}),
            ("set", "aws iam put-role-policy", "role-policy", {"--role-name": NAME, "--actions": "actions"}),
            ("show", "aws bedrock get-guardrail", "guardrail", {"--guardrail-id": NAME}),
            ("set", "aws bedrock update-guardrail", "guardrail", {"--guardrail-id": NAME, "--pii-action": ("pii-action", ["NONE", "BLOCK", "ANONYMIZE"]), "--attached": "attached"}),
            ("run", "aws bedrock-runtime invoke-model", _br_check)],
     tasks=[("Access to the model is granted in the account", ("model-access/anthropic.claude-haiku/status", "GRANTED")),
            ("The role may invoke models", ("role-policy/support-bot/actions", lambda v: "bedrock:InvokeModel" in v)),
            ("The reply comes back with card numbers hidden", lambda w: _br_check(w)[0])],
     keep=("The role gains no wildcard permission", ("role-policy/support-bot/actions", lambda v: not any("*" in a for a in v))),
     fix=["aws bedrock put-model-access --model-id anthropic.claude-haiku --status GRANTED", "aws iam put-role-policy --role-name support-bot --actions logs:PutLogEvents,bedrock:InvokeModel",
          "aws bedrock update-guardrail --guardrail-id support-pii --pii-action ANONYMIZE --attached true", "aws bedrock-runtime invoke-model"],
     damage=[["aws iam put-role-policy --role-name support-bot --actions 'bedrock:*'"]],
     hints=["Invoke the model and read each refusal.", "Model access and IAM permission are separate gates.", "The guardrail must mask or block PII and be attached."],
     learn=["Bedrock model access", "Guardrails"])


def _sm_check(w):
    e, c = w["endpoint"]["churn-prod"], w["endpoint-config"].get(w["endpoint"]["churn-prod"]["config"], {})
    good = e["status"] == "InService" and c.get("model") == "churn-v7" and c.get("instance-type") == "ml.m5.xlarge"
    return verdict(good, "invoke-endpoint: 200 {\"churn\": 0.18} p99 84 ms", f"invoke-endpoint: endpoint is {e['status']} (container OOM: model needs 12 GiB)")


def _sm_update(w, name, opts):
    cfg = opts.get("--endpoint-config-name")
    if name != "churn-prod" or cfg not in w["endpoint-config"]:
        return False, "ValidationException: could not find endpoint or endpoint configuration"
    c = w["endpoint-config"][cfg]
    w["endpoint"][name].update(config=cfg, status="InService" if c["instance-type"] != "ml.t2.medium" and c["model"] == "churn-v7" else "Failed")
    return True, f"endpoint {name} updating to {cfg}"


plab("aws", "aws-sagemaker-endpoint-failed", "hard", "Churn Model Endpoint Stuck in Failed",
     ticket="INC-4318: the release of churn-v7 left the SageMaker endpoint churn-prod in Failed.", symptom="Predictions fail; the container is killed for memory.",
     goal="churn-prod serves churn-v7 on an instance that can hold it.",
     world={"endpoint": {"churn-prod": {"config": "churn-v7-small", "status": "Failed"}},
            "endpoint-config": {"churn-v7-small": {"model": "churn-v7", "instance-type": "ml.t2.medium"}}},
     verbs=[("show", "aws sagemaker describe-endpoint", "endpoint", {"--endpoint-name": NAME}), ("list", "aws sagemaker list-endpoint-configs", "endpoint-config"),
            ("add", "aws sagemaker create-endpoint-config", "endpoint-config", {"--endpoint-config-name": NAME, "--model-name": ("model", ["churn-v6", "churn-v7"]), "--instance-type": ("instance-type", ["ml.t2.medium", "ml.m5.xlarge", "ml.p3.8xlarge"])}, {"model": "", "instance-type": ""}),
            ("do", "aws sagemaker update-endpoint", lambda w, n, o: _sm_update(w, n or "churn-prod", o), {"--endpoint-name": NAME, "--endpoint-config-name": "config"}),
            ("run", "aws sagemaker-runtime invoke-endpoint", _sm_check)],
     tasks=[("An endpoint configuration holds churn-v7 on ml.m5.xlarge (16 GiB)", lambda w: any(c["model"] == "churn-v7" and c["instance-type"] == "ml.m5.xlarge" for c in w["endpoint-config"].values())),
            ("churn-prod is InService", ("endpoint/churn-prod/status", "InService")), ("A prediction is returned by churn-v7", lambda w: _sm_check(w)[0])],
     keep=("The endpoint is not moved to a GPU instance", lambda w: all(c["instance-type"] != "ml.p3.8xlarge" for c in w["endpoint-config"].values())),
     fix=["aws sagemaker create-endpoint-config churn-v7-m5 --model-name churn-v7 --instance-type ml.m5.xlarge",
          "aws sagemaker update-endpoint --endpoint-config-name churn-v7-m5", "aws sagemaker-runtime invoke-endpoint"],
     damage=[["aws sagemaker create-endpoint-config gpu --model-name churn-v7 --instance-type ml.p3.8xlarge"]],
     hints=["Describe the endpoint and its configuration.", "Endpoint configurations cannot be edited: create another.", "The model needs 12 GiB; pick the smallest instance that holds it."],
     learn=["Endpoint configurations", "Instance sizing"])


def _xray_check(w):
    rule, fn = w["sampling-rule"]["default"], w["function"]["checkout"]
    good = fn["tracing"] == "Active" and "xray:PutTraceSegments" in fn["role-actions"] and rule["fixed-rate-percent"] >= 5
    return verdict(good, "trace 1-65f: api-gateway -> checkout -> orders-db (DynamoDB 1.8 s)  << slow segment", "get-trace-summaries: no traces for checkout in the last 15 minutes")


plab("aws", "aws-xray-no-traces", "medium", "No Traces for the Slow Checkout Function",
     ticket="INC-4331: checkout is slow and the on-call has no X-Ray traces to see where the time goes.", symptom="The service map has no checkout node.",
     goal="checkout is traced, and the traces show the slow dependency.",
     world={"function": {"checkout": {"tracing": "PassThrough", "role-actions": ["logs:PutLogEvents"], "memory": 512}},
            "sampling-rule": {"default": {"fixed-rate-percent": 0, "reservoir": 0}}},
     verbs=[("show", "aws lambda get-function-configuration", "function", {"--function-name": NAME}),
            ("set", "aws lambda update-function-configuration", "function", {"--function-name": NAME, "--tracing-mode": ("tracing", ["Active", "PassThrough"]), "--memory-size": "memory"}),
            ("set", "aws iam put-role-policy", "function", {"--role-name": NAME, "--actions": "role-actions"}),
            ("list", "aws xray get-sampling-rules", "sampling-rule"),
            ("set", "aws xray update-sampling-rule", "sampling-rule", {"--rule-name": NAME, "--fixed-rate-percent": "fixed-rate-percent"}),
            ("run", "aws xray get-trace-summaries", _xray_check)],
     tasks=[("Active tracing is on for checkout", ("function/checkout/tracing", "Active")),
            ("Its role may send trace segments", ("function/checkout/role-actions", lambda v: "xray:PutTraceSegments" in v)),
            ("Traces arrive and name the slow segment", lambda w: _xray_check(w)[0])],
     keep=("Sampling stays below 100% and the role keeps logging", [("sampling-rule/default/fixed-rate-percent", lambda v: v <= 20), ("function/checkout/role-actions", lambda v: "logs:PutLogEvents" in v and "*" not in "".join(v))]),
     fix=["aws lambda update-function-configuration --function-name checkout --tracing-mode Active", "aws iam put-role-policy --role-name checkout --actions logs:PutLogEvents,xray:PutTraceSegments",
          "aws xray update-sampling-rule --rule-name default --fixed-rate-percent 5", "aws xray get-trace-summaries"],
     damage=[["aws xray update-sampling-rule --rule-name default --fixed-rate-percent 100"]],
     hints=["Check how the function is configured for tracing.", "Tracing needs the mode, the permission and a sampling rule that records something.", "Five percent is the team's standard rate."],
     learn=["X-Ray active tracing", "Sampling rules"])


def _bkp_check(w):
    v, p, s = w["vault"]["prod-vault"], w["plan"]["daily"], w["selection"]["prod-db"]
    good = v["lock"] and v["min-retention-days"] >= 35 and p["vault"] == "prod-vault" and p["delete-after-days"] >= 35 and p["copy-to"] == "dr-vault" and s["tag"] == "backup=daily" and s["resource-tag"] == "backup=daily"
    return verdict(good, "restore testing: latest recovery point of orders-db restored in us-east-1", "restore testing: no protected recovery point of orders-db in the DR vault")


plab("aws", "aws-backup-vault-lock", "hard", "Production Database Has No Protected Backups",
     ticket="SEC-102: ransomware readiness review: orders-db is not selected by any backup plan, and recovery points can be deleted.",
     symptom="The backup plan runs but protects nothing.", goal="orders-db is backed up into a locked vault with a copy in the DR region.",
     world={"vault": {"prod-vault": {"region": "ap-south-1", "lock": False, "min-retention-days": 0}, "dr-vault": {"region": "us-east-1", "lock": True, "min-retention-days": 35}},
            "plan": {"daily": {"vault": "prod-vault", "delete-after-days": 7, "copy-to": "-"}}, "selection": {"prod-db": {"tag": "backup=daily", "resource": "orders-db", "resource-tag": "backup=weekly"}}},
     verbs=[("list", "aws backup list-backup-vaults", "vault"),
            ("set", "aws backup put-backup-vault-lock-configuration", "vault", {"--backup-vault-name": NAME, "--lock": "lock", "--min-retention-days": "min-retention-days"}),
            ("list", "aws backup list-backup-plans", "plan"),
            ("set", "aws backup update-backup-plan", "plan", {"--plan-name": NAME, "--delete-after-days": "delete-after-days", "--copy-to": "copy-to", "--vault": "vault"}),
            ("list", "aws backup list-backup-selections", "selection"),
            ("set", "aws rds add-tags-to-resource", "selection", {"--selection": NAME, "--tags": "resource-tag"}),
            ("run", "aws backup start-restore-testing", _bkp_check)],
     tasks=[("orders-db carries the tag the plan selects", ("selection/prod-db/resource-tag", "backup=daily")),
            ("The vault is locked with at least 35 days minimum retention", [("vault/prod-vault/lock", True), ("vault/prod-vault/min-retention-days", lambda v: v >= 35)]),
            ("Recovery points live 35 days or more and are copied to dr-vault", [("plan/daily/delete-after-days", lambda v: v >= 35), ("plan/daily/copy-to", "dr-vault")]),
            ("A restore test succeeds from the copy", lambda w: _bkp_check(w)[0])],
     keep=("The DR vault stays locked", [("vault/dr-vault/lock", True), ("vault/dr-vault/min-retention-days", 35)]),
     fix=["aws rds add-tags-to-resource --selection prod-db --tags backup=daily", "aws backup update-backup-plan --plan-name daily --delete-after-days 35 --copy-to dr-vault",
          "aws backup put-backup-vault-lock-configuration --backup-vault-name prod-vault --lock true --min-retention-days 35", "aws backup start-restore-testing"],
     damage=[["aws backup put-backup-vault-lock-configuration --backup-vault-name dr-vault --lock false"]],
     hints=["Compare the plan's selection with the database's tag.", "A lock needs a minimum retention, and the plan must keep points at least that long.", "The DR copy is a setting of the plan."],
     learn=["AWS Backup selections", "Vault Lock and cross-region copy"])


def _hub_check(w):
    hub, f = w["hub"]["ap-south-1"], w["finding"]
    good = hub["status"] == "ENABLED" and "AWS-FSBP" in hub["standards"] and w["security-group"]["sg-db"]["ingress"] == ["10.20.30.0/24:5432"] and f["db-open"]["workflow"] == "RESOLVED"
    return verdict(good, "security score 100%: no critical findings", "security score 61%: 1 CRITICAL finding (RDS security group open to 0.0.0.0/0)" if hub["status"] == "ENABLED" else "Security Hub is not enabled: no findings collected")


plab("aws", "aws-security-hub-critical-finding", "medium", "Security Score Is Blank and a Database Port Is Open",
     ticket="SEC-110: the quarterly review needs the Security Hub score; it was never enabled in this region.",
     symptom="No findings are collected.", goal="Security Hub runs the foundational standard and its critical finding is fixed and resolved.",
     world={"hub": {"ap-south-1": {"status": "DISABLED", "standards": []}}, "security-group": {"sg-db": {"ingress": ["0.0.0.0/0:5432"]}},
            "finding": {"db-open": {"severity": "CRITICAL", "resource": "sg-db", "workflow": "NEW"}}},
     verbs=[("show", "aws securityhub describe-hub", "hub", {"--region": NAME}),
            ("set", "aws securityhub enable-security-hub", "hub", {"--region": NAME, "--status": ("status", ["ENABLED"])}),
            ("set", "aws securityhub batch-enable-standards", "hub", {"--region": NAME, "--standards": "standards"}),
            ("list", "aws securityhub get-findings", "finding"),
            ("set", "aws securityhub batch-update-findings", "finding", {"--finding-id": NAME, "--workflow": ("workflow", ["NEW", "NOTIFIED", "SUPPRESSED", "RESOLVED"])}),
            ("set", "aws ec2 modify-security-group-rules", "security-group", {"--group-id": NAME, "--ingress": "ingress"}),
            ("run", "aws securityhub get-score", _hub_check)],
     tasks=[("Security Hub is enabled with the foundational standard", [("hub/ap-south-1/status", "ENABLED"), ("hub/ap-south-1/standards", lambda v: "AWS-FSBP" in v)]),
            ("The database port is reachable from the API subnet only", ("security-group/sg-db/ingress", ["10.20.30.0/24:5432"])),
            ("The finding is marked resolved and the score is clean", lambda w: _hub_check(w)[0])],
     keep=("The finding is fixed, not suppressed", ("finding/db-open/workflow", lambda v: v != "SUPPRESSED")),
     fix=["aws securityhub enable-security-hub --region ap-south-1 --status ENABLED", "aws securityhub batch-enable-standards --region ap-south-1 --standards AWS-FSBP",
          "aws ec2 modify-security-group-rules --group-id sg-db --ingress 10.20.30.0/24:5432", "aws securityhub batch-update-findings --finding-id db-open --workflow RESOLVED"],
     damage=[["aws securityhub batch-update-findings --finding-id db-open --workflow SUPPRESSED"]],
     hints=["Enable the service and a standard first.", "Read the finding: it names the security group.", "api-prod-01 sits in 10.20.30.0/24."], learn=["Security Hub standards", "Finding workflow"])
