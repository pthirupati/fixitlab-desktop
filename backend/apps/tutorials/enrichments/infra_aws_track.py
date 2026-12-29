"""AWS track lessons: depth beyond the walkthrough."""
from __future__ import annotations

from .entry import Entry

ENTRIES: dict[str, Entry] = {
    "track-aws-first-s3-bucket": Entry(
        explain="""The lab creates a bucket, uploads one file and enables versioning. Production asks what happens next: who else can read it, how a mistake is undone, and what it costs after a year.

#### What a bucket name commits you to
In the ordinary general purpose namespace a name is unique across all AWS accounts, so predictable names can be taken by someone else, and a deleted name may be claimed again while old configuration still points at it. Include something organisation-specific, and pass `--expected-bucket-owner` in scripts that must never write to a stranger's bucket. A bucket lives in one region.

#### What versioning does and does not do
Once enabled it can only be suspended, never removed. Objects uploaded before it have the version ID `null`. Every overwrite stores a full new copy, not a difference. Versioning does not stop a principal with `s3:DeleteObjectVersion` from destroying history; **Object Lock**, MFA delete or a copy in another account does. Pair versioning with a lifecycle rule that expires noncurrent versions.

#### Uploads and integrity
The CLI switches to **multipart upload** for large files. Interrupted uploads leave parts that are billed but invisible in normal listings, so add a rule that aborts incomplete multipart uploads. S3 stores checksums so a transfer can be verified end to end. Since new buckets block public access by default, sharing is done with roles or short-lived pre-signed URLs rather than public objects.""",
        diagram="""PUT report.txt      -> version A (current)
PUT report.txt      -> version B (current), A kept
DELETE report.txt   -> delete marker (current), B and A kept
delete the marker   -> B is current again
lifecycle: noncurrent versions older than 30 days -> expire""",
        example="""**Recovering an overwritten report.** A script uploaded an empty file over `report.txt`. Versioning was on, so nothing is lost. Find the previous version and copy it over the key, which creates a third, current version and keeps the evidence.

Illustrative output (not captured from a live system):

```bash
$ aws s3api list-object-versions --bucket acme-reports-4821 --prefix report.txt \\
    --query 'Versions[].[VersionId,IsLatest,Size]' --output text
kQ3x9example    True     0
p7Lm2example    False    18
$ aws s3api copy-object --bucket acme-reports-4821 --key report.txt \\
    --copy-source "acme-reports-4821/report.txt?versionId=p7Lm2example"
```

**Cost check.** A 1 GB file overwritten hourly for 30 days holds about 720 GB of old versions. A lifecycle rule keeping noncurrent versions for 7 days reduces that to about 168 GB while still covering a week of mistakes.""",
        commands="""aws s3api list-object-versions --bucket acme-reports-4821      # versions and delete markers
aws s3api get-public-access-block --bucket acme-reports-4821   # expect all four true
aws s3api put-bucket-tagging --bucket acme-reports-4821 --tagging 'TagSet=[{Key=owner,Value=finance}]'
aws s3api put-bucket-lifecycle-configuration --bucket acme-reports-4821 --lifecycle-configuration file://lifecycle.json
aws s3api list-multipart-uploads --bucket acme-reports-4821    # abandoned uploads still billed
aws s3 sync ./reports s3://acme-reports-4821/reports --dryrun  # preview before transferring""",
        machine="aws-first-s3-bucket",
        run=("aws sts get-caller-identity", "aws s3 ls"),
        failures=(
            ("AccessDenied although the upload worked yesterday", "Caller identity, profile and any new bucket or organisation policy", "Switch back to the intended role or remove the deny that now applies"),
            ("Storage bill grows while the visible files stay small", "Noncurrent versions and incomplete multipart uploads", "Add lifecycle rules for old versions and abandoned multipart uploads"),
            ("A deleted file cannot be found in the console list", "List object versions for a delete marker", "Delete the delete marker to make the previous version current"),
            ("BucketNotEmpty when removing a bucket", "Remaining versions and delete markers", "Delete every object version and marker before deleting the bucket"),
        ),
        real="""Nobody creates production buckets by hand. A Terraform module sets name prefix, owner tag, encryption, TLS-only policy, versioning and lifecycle, and CI applies it after review. CloudTrail records bucket changes, AWS Config flags drift such as public access being relaxed, and Storage Lens shows growth. Applications write with a role that can put and get but not delete versions, and AWS Backup or replication keeps a copy in a separate account. CloudFront, Athena, Lambda triggers and log delivery all build on buckets, so an owner and a retention answer are required before one exists.""",
        quiz=(
            ("Can versioning be removed from a bucket once enabled?", "No, it can only be suspended", ("Yes, at any time", "Only by the root user each month", "Only after deleting the policy"), "Existing versions remain."),
            ("A versioned object is overwritten ten times. What is stored?", "Ten additional full copies", ("Only the differences", "One copy", "Nothing extra"), "Each version is billed in full."),
            ("What keeps history safe from a role that is compromised?", "A copy or lock the role cannot delete", ("A longer bucket name", "A bigger instance", "Turning off encryption"), "Versioning alone can be purged by a privileged caller."),
        ),
    ),
    "track-aws-network-and-logs": Entry(
        explain="""The lab makes a security group and a log group with retention. A new security group admits nothing inbound and allows all outbound, and a new log group keeps data forever unless you set retention. Both defaults deserve a decision.

#### Rules that stay correct
For a web tier behind a load balancer, the group should allow the application port **from the load balancer's security group**, not from the internet. Database groups then allow only the web group. References follow instances as they come and go, so no address lists need editing. Rules are allow-only and are combined across all groups on an interface; to block one address you need a network ACL or AWS WAF.

Security groups are **stateful** and changes take effect immediately for new connections; removing a rule does not necessarily cut connections that are already tracked.

#### Getting logs there
A log group is a container; **log streams** are per source. An EC2 instance needs the CloudWatch agent and an instance role allowing `logs:CreateLogStream` and `logs:PutLogEvents`. Lambda and containers need the equivalent on their execution or task role. Private subnets also need a path to the CloudWatch Logs endpoint, by NAT or an interface endpoint. Encrypt sensitive log groups with a KMS key and never log secrets, because everyone with read access to the group sees them.""",
        diagram="""internet --443--> SG alb --8080 (source: SG alb)--> SG web-tier --5432--> SG db
                                                    |
                                      agent + instance role
                                                    v
                         log group /acme/web (retention 30d) -> metric filter -> alarm""",
        example="""**Turning logs into a signal.** Retention keeps the data; an alarm makes someone look. Create a metric filter that counts lines containing `ERROR` and alarm when there are more than 10 in five minutes.

Illustrative output (not captured from a live system):

```bash
$ aws logs put-metric-filter --log-group-name /acme/web --filter-name errors --filter-pattern ERROR \\
    --metric-transformations metricName=WebErrors,metricNamespace=Acme,metricValue=1,defaultValue=0
$ aws logs filter-log-events --log-group-name /acme/web --filter-pattern ERROR \\
    --query 'events[0].message' --output text
ERROR upstream timed out connecting to 10.20.21.40:5432
```

The message points at the database path, so the next check is the database group's ingress from `web-tier`.

**Retention maths.** 5 GB a day with indefinite retention passes 1.8 TB in a year. With 30 days the store stays near 150 GB of raw data; export older logs to S3 if audit needs them.""",
        commands="""aws ec2 authorize-security-group-ingress --group-id "$WEB_SG" --protocol tcp --port 8080 --source-group "$ALB_SG"
aws ec2 describe-security-group-rules --filters Name=group-id,Values="$WEB_SG"
aws ec2 describe-network-interfaces --filters Name=group-id,Values="$WEB_SG"   # what uses the group
aws logs describe-log-groups --query 'logGroups[?retentionInDays==null].logGroupName'   # never expire
aws logs describe-log-streams --log-group-name /acme/web --order-by LastEventTime --descending --max-items 3
aws logs tail /acme/web --follow""",
        machine="aws-network-and-logs",
        run=("aws ec2 describe-vpcs --output text", "aws ec2 describe-security-groups"),
        failures=(
            ("DependencyViolation when deleting a security group", "Network interfaces and rules that reference the group", "Detach it from interfaces and remove referencing rules before deleting it"),
            ("Log group stays empty after deploying the agent", "Agent log on the instance and the instance role", "Grant the role permission to create streams and put log events"),
            ("InvalidPermission.Duplicate when adding a rule", "Existing rules of the group", "Keep the existing rule and make the automation idempotent"),
            ("Logs from private instances never arrive", "Route to the CloudWatch Logs endpoint", "Add a NAT route or a CloudWatch Logs interface endpoint"),
        ),
        real="""Security groups are declared in Terraform next to the service that needs them, so a reviewer sees each opening with its reason; a CI policy check or AWS Config rejects management ports open to the world. Operators use SSM Session Manager and need no inbound rule. Central logging subscribes log groups to a stream that feeds a SIEM in the security account, and VPC flow logs show what the rules actually rejected. Retention is set by policy per data class. When an incident starts, responders go from the alarm to the log group to the flow log, which only works if time, names and tags are consistent.""",
        quiz=(
            ("What should the source of a web tier's ingress rule be?", "The load balancer's security group", ("0.0.0.0/0", "The developer's home address", "The database group"), "Only the balancer needs to reach it."),
            ("What is the default retention of a new log group?", "Never expire", ("7 days", "30 days", "24 hours"), "Set retention to control cost."),
            ("Can a security group deny one specific address?", "No, it only has allow rules", ("Yes, with priority 1", "Yes, on egress only", "Only for UDP"), "Use a network ACL or WAF."),
        ),
    ),
    "track-aws-least-privilege-and-encryption": Entry(
        explain="""The lab encrypts a bucket with SSE-KMS and attaches a read-only policy to a user. Two things remain before it is truly least privilege and truly usable.

#### The key is a second lock
With SSE-KMS, `s3:GetObject` alone is not enough: the reader also needs `kms:Decrypt` on the key, and writers need `kms:GenerateDataKey`. With the AWS managed key (`aws/s3`) you cannot edit the key policy, so it cannot be used for cross-account access. Use a **customer managed key** when you need to control, share, audit or disable it. Default encryption applies to new objects only; existing ones keep their old encryption until copied again.

#### Prefer roles to users
An IAM user has long-lived access keys that end up in files and repositories. A **role** issues temporary credentials to an application (instance profile, Lambda role, EKS Pod Identity) or to a person through IAM Identity Center. Scope the policy by action and resource, then add conditions such as the source VPC endpoint or an organisation ID.

#### Proving it
Test what must work and what must fail. A policy that grants too much passes every positive test, so least privilege is only shown by denied requests. IAM Access Analyzer can validate policies and generate one from CloudTrail activity.""",
        diagram="""role report-reader --s3:GetObject--> arn:aws:s3:::acme-reports-4821/*
          \\--kms:Decrypt--> customer managed key <-- key policy must allow
 bucket policy: deny if aws:SecureTransport = false
 negative tests: PutObject, DeleteObject, other bucket -> AccessDenied""",
        example="""**Verifying both directions.** Use the simulator of the policy engine before anyone depends on the grant.

Illustrative output (not captured from a live system):

```bash
$ aws iam simulate-principal-policy --policy-source-arn arn:aws:iam::123456789012:user/report-reader \\
    --action-names s3:GetObject s3:PutObject \\
    --resource-arns arn:aws:s3:::acme-reports-4821/report.txt \\
    --query 'EvaluationResults[].[EvalActionName,EvalDecision]' --output text
s3:GetObject    allowed
s3:PutObject    implicitDeny
```

That is the intended result for S3, but a real download would still fail with a customer managed key until `kms:Decrypt` is granted. Also note that a policy you create yourself has your account number in its ARN (`arn:aws:iam::123456789012:policy/ReadReports`); `arn:aws:iam::aws:policy/...` refers to AWS managed policies. Copy the ARN that `create-policy` returns.""",
        commands="""aws kms create-key --description "reports"                      # customer managed key
aws kms get-key-policy --key-id "$KEY_ID" --policy-name default --output text
aws accessanalyzer validate-policy --policy-type IDENTITY_POLICY --policy-document file://read.json
aws iam list-access-keys --user-name report-reader              # long-lived keys that exist
aws iam get-access-key-last-used --access-key-id "$KEY"         # unused keys to remove
aws s3api head-object --bucket acme-reports-4821 --key report.txt   # which encryption an object really has""",
        failures=(
            ("NoSuchEntity when attaching the policy", "The ARN returned by create-policy against the one used", "Use the customer managed policy ARN that contains your account number"),
            ("Reader gets AccessDenied only on encrypted objects", "CloudTrail for the denied kms:Decrypt call", "Grant kms:Decrypt on that key to the reader in the key and identity policies"),
            ("Old objects are still not encrypted with the new key", "head-object on an object uploaded before the change", "Copy existing objects over themselves or use a batch job to re-encrypt"),
            ("KMS key is pending deletion and data cannot be read", "Key state in describe-key", "Cancel the key deletion and enable the key before the waiting period ends"),
        ),
        real="""Keys and policies are managed in Terraform, with key administrators separated from key users so no single role can both change access and read data. CloudTrail shows every decrypt, which auditors value, and alerts fire on `ScheduleKeyDeletion` or `DisableKey`, since losing a key loses the data. SCPs deny unencrypted or non-TLS access and block new IAM users in workload accounts. People authenticate through the corporate identity provider, workloads through roles, and quarterly reviews remove permissions unused according to last-accessed data.""",
        quiz=(
            ("What besides s3:GetObject does a reader of SSE-KMS data need?", "kms:Decrypt", ("kms:CreateKey", "s3:DeleteObject", "iam:PassRole"), "S3 must decrypt the data key on the caller's behalf."),
            ("Why is a role better than a user for an application?", "Its credentials are temporary", ("It has no policies", "It cannot be audited", "It ignores SCPs"), "Nothing long-lived can leak."),
            ("How do you show a policy is not too broad?", "Test actions that must be denied", ("Test only reads that work", "Count the policy's lines", "Check the bucket name"), "Over-permission is invisible to positive tests."),
        ),
    ),
}
