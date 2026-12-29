"""AWS cloud: zero to hero (ten course modules)."""
from __future__ import annotations

from .entry import Entry

_P = "aws-cloud-zero-hero-m"

ENTRIES: dict[str, Entry] = {
    _P + "01-iam-accounts-and-organizations": Entry(
        explain="""Every AWS API call is signed by a principal and checked before it runs. A **principal** is a root user, an IAM user, a role session or an AWS service. An **account** is the hard boundary for resources, quotas and billing; **AWS Organizations** groups accounts into organisational units (OUs) under one management account.

#### How a request is decided
1. The default is deny.
2. Any explicit `Deny` that applies, in any policy, ends the matter.
3. Organisation guardrails must permit the action: service control policies (SCPs) limit principals in member accounts, and resource control policies (RCPs) limit what can be done to resources. Neither grants anything.
4. Something must allow it: an identity-based policy, or a resource-based policy such as a bucket or key policy. Across accounts you normally need both sides.
5. Permissions boundaries and session policies can only narrow the result.

A **role** has two policies that people confuse: the trust policy says who may assume it, and the permissions policy says what the session can do. `sts:AssumeRole` returns temporary keys that expire, which is why roles replace long-lived access keys for people (through IAM Identity Center), EC2 instances, Lambda functions and CI pipelines (through OIDC federation).

#### Design
Use one account per environment or workload, plus dedicated log archive and security accounts. SCPs do not restrict the management account, so run nothing there. Protect each root user with MFA and do not create root access keys. Keep a tested break-glass role for the day the identity provider is down.""",
        diagram="""                    Organization (management account: billing, SCPs only)
                                   |
          +------------------------+-------------------------+
       OU Security              OU Prod                   OU NonProd
     log-archive, audit     app-prod  data-prod        app-dev  sandbox
                                   ^
 person -> identity provider -> IAM Identity Center -> permission set -> role session
 CI job -> OIDC token -> sts:AssumeRoleWithWebIdentity -> role session""",
        example="""**A pipeline needs to deploy to production.** The tempting answer is an IAM user with `AdministratorAccess` whose keys are stored in the CI system. Those keys never expire and work from anywhere. Instead, create a role in `app-prod` whose trust policy accepts the CI provider's OIDC token only for one repository and branch, and attach a policy scoped to the stacks it deploys. Add an SCP on the Prod OU that denies disabling CloudTrail, so even a mistake in that role cannot blind the audit trail.

**Debugging a denial.** Read the whole message: recent services say which kind of policy refused.

Illustrative output (not captured from a live system):

```bash
$ aws sts get-caller-identity --query Arn --output text
arn:aws:sts::111122223333:assumed-role/deploy/ci-run-814
$ aws ec2 terminate-instances --instance-ids i-0abc123def4567890
An error occurred (UnauthorizedOperation) when calling the TerminateInstances
operation: You are not authorized to perform this operation. ... with an explicit
deny in a service control policy. Encoded authorization failure message: ...
```

Adding permissions to the role would change nothing here: an SCP deny wins. The fix is in the organisation, or the action should not happen from this pipeline.""",
        commands="""aws sts get-caller-identity                         # which account and role you really are
aws iam simulate-principal-policy --policy-source-arn arn:aws:iam::111122223333:role/deploy --action-names s3:PutObject   # allowed, implicitDeny or explicitDeny
aws sts decode-authorization-message --encoded-message "$MSG"   # the statement behind an EC2 denial (needs permission)
aws iam get-role --role-name deploy --query Role.AssumeRolePolicyDocument   # who may assume it
aws organizations list-policies-for-target --target-id 111122223333 --filter SERVICE_CONTROL_POLICY   # SCPs attached directly
aws iam generate-credential-report                  # then get-credential-report: old keys and users without MFA""",
        failures=(
            ("AccessDenied: ... with an explicit deny in a service control policy", "Read the message, then list the SCPs attached to the account, its OUs and the root", "Change the SCP or move the workload, because granting more IAM permissions cannot override a deny"),
            ("User or role is not authorized to perform: sts:AssumeRole", "Compare the caller's policy with the target role's trust policy and its conditions", "Add the caller to the role's trust policy and allow sts:AssumeRole on the caller side"),
            ("ExpiredToken: The security token included in the request is expired", "aws configure list shows where the credentials come from", "Get a new session with SSO login or assume the role again instead of reusing old keys"),
            ("Cross-account read fails although the bucket policy allows it", "Check the caller account's identity policy and the KMS key policy", "Grant the action in the caller's identity policy as well as in the resource policy"),
        ),
        real="""A platform team creates accounts from a template (Control Tower or Terraform), which enrols CloudTrail, Config and GuardDuty before a developer logs in. People sign in through the corporate identity provider (Microsoft Entra ID or Okta) into IAM Identity Center, so disabling a leaver in one place removes AWS access. Terraform owns roles and SCPs, changes go through pull request review, and IAM Access Analyzer flags resources shared outside the organisation. CloudTrail events flow to a log archive account and on to the SIEM; alerts fire on root sign-in, a new access key or a disabled trail. At scale the problems are permission creep and roles nobody dares delete, so teams review last-accessed data each quarter. SCPs are tested on one OU first, because a wrong deny can stop every deployment at once.""",
        quiz=(
            ("An IAM policy allows s3:DeleteObject, and an SCP on the account denies it. What happens?", "The delete is denied", ("The delete succeeds because identity policy is closer", "It succeeds only for the role that created the object", "AWS asks for MFA and then allows it"), "An explicit deny always wins."),
            ("What does a role's trust policy control?", "Which principals may assume the role", ("Which API actions the session may call", "How much the role's resources may cost", "Which regions the session can see"), "Permissions come from a separate policy."),
            ("Why should workloads not run in the management account?", "SCPs do not restrict it", ("It cannot create VPCs", "It has no CloudTrail", "Its quotas are zero"), "Guardrails do not apply to the management account."),
        ),
    ),
    _P + "02-vpc-design-and-security-groups": Entry(
        explain="""A **VPC** is a private address range in one region, cut into **subnets** that each live in one Availability Zone. AWS reserves five addresses in every subnet. Whether a subnet is public is decided only by its route table: a `0.0.0.0/0` route to an internet gateway makes it public, and an instance there still needs a public address to be reachable.

#### The layers a packet passes
- **Route table**: where the packet goes. The `local` route covers the whole VPC; the most specific match wins.
- **Network ACL**: stateless, per subnet, numbered allow and deny rules. Return traffic needs its own rule, usually for ephemeral ports.
- **Security group**: stateful, per network interface, allow rules only. Replies are permitted automatically, and a rule can name another security group instead of a CIDR.

Outbound access from private subnets goes through a **NAT gateway**, which lives in one AZ, so production uses one per AZ to avoid a cross-AZ dependency and cross-AZ charges. **Gateway endpoints** for S3 and DynamoDB add a route that keeps that traffic off NAT at no extra charge; **interface endpoints** (PrivateLink) put an address for a service inside your subnet.

#### Design
Pick CIDRs that never overlap with other VPCs or the office, because peering and Transit Gateway cannot route overlapping ranges. Size private subnets generously: load balancers, Lambda and EKS pods all consume addresses.""",
        diagram="""internet -> IGW
             |
      public subnet (AZ a)          public subnet (AZ b)     route 0.0.0.0/0 -> IGW
        ALB, NAT-a                    ALB, NAT-b             SG alb: 443 from anywhere
             |                             |
      private app subnet            private app subnet       route 0.0.0.0/0 -> NAT
        SG app: 8080 from SG alb                             S3 prefix list -> gateway endpoint
             |                             |
      data subnet                   data subnet              no default route
        SG db: 5432 from SG app""",
        example="""**The app cannot reach the database after a move to a new subnet.** A timeout means packets are dropped; `connection refused` would mean they arrived and nothing listened. Check the path in order: the app's egress rule, the database security group's ingress (is the source a security group or an old CIDR?), both NACLs, then routes. Flow logs settle it.

Illustrative output (not captured from a live system):

```bash
$ aws logs tail /vpc/flowlogs --since 10m --filter-pattern REJECT
2 111122223333 eni-0a1b 10.20.11.15 10.20.21.40 49822 5432 6 3 180 1767000000 1767000060 REJECT OK
```

The record reads source `10.20.11.15`, destination `10.20.21.40`, destination port 5432, protocol 6 (TCP), rejected. The database group still allowed the old app CIDR. Replacing that CIDR with a reference to the app security group fixes it and survives the next subnet move.

**Sizing.** A /24 subnet gives 251 usable addresses. An EKS node group of 10 nodes running 30 pods each needs about 300 pod addresses, so it cannot fit in one /24.""",
        commands="""aws ec2 describe-route-tables --filters Name=association.subnet-id,Values=subnet-0abc   # empty result: the subnet uses the main route table
aws ec2 describe-security-group-rules --filters Name=group-id,Values=sg-0db   # ingress sources, CIDR or group
aws ec2 describe-network-acls --filters Name=association.subnet-id,Values=subnet-0abc   # both directions
aws ec2 create-flow-logs --resource-type VPC --resource-ids vpc-0abc --traffic-type REJECT --log-destination-type cloud-watch-logs --log-group-name /vpc/flowlogs --deliver-logs-permission-arn "$ROLE"
aws ec2 describe-subnets --query 'Subnets[].[SubnetId,CidrBlock,AvailableIpAddressCount]' --output table
aws ec2 describe-vpc-endpoints   # which services stay private""",
        machine="aws-network-and-logs",
        run=("aws ec2 describe-vpcs --output text",),
        failures=(
            ("Connection times out from the app tier to the database", "Flow logs for REJECT and the database security group ingress", "Allow the database port with the application security group as the source"),
            ("Private instances cannot reach the internet", "Route table of the private subnet and the NAT gateway state and subnet", "Point the private default route at a NAT gateway that sits in a public subnet"),
            ("Request arrives but the reply never returns", "Network ACL outbound rules on the server subnet", "Add a network ACL rule that allows the ephemeral port range for return traffic"),
            ("InsufficientFreeAddressesInSubnet when scaling", "AvailableIpAddressCount for the subnets in use", "Add larger subnets, from a secondary CIDR if needed, and move the workload to them"),
        ),
        real="""Network teams hand out CIDRs from an address manager (VPC IPAM or a spreadsheet that someone owns) so VPCs can later join a Transit Gateway shared with on-premises through Direct Connect or VPN. Terraform modules create the VPC, endpoints and flow logs; application teams only add security groups. Flow logs go to S3 for Athena queries, and AWS Config or a policy check in CI rejects SSH open to `0.0.0.0/0`. Operators reach instances through SSM Session Manager, so there is no bastion and no port 22 at all. Route 53 private zones provide names, and ACM certificates sit on the load balancer. The usual bill surprise is NAT data processing caused by image pulls and S3 traffic that should have used endpoints; the usual outage is one NAT gateway serving every AZ.""",
        quiz=(
            ("What makes a subnet public?", "A route to an internet gateway", ("A security group open to 0.0.0.0/0", "Having a NAT gateway in front of it", "Its name and tags"), "Routing decides it."),
            ("Why does a network ACL often need an ephemeral port rule when a security group does not?", "ACLs are stateless", ("ACLs apply to interfaces", "ACLs only allow deny rules", "Security groups ignore TCP"), "Return traffic is checked separately."),
            ("Which change keeps S3 traffic from private subnets off the NAT gateway?", "Add an S3 gateway endpoint to their route tables", ("Open port 443 in the security group", "Give the instances public addresses", "Peer the VPC with itself"), "The endpoint adds a route for the S3 prefix list."),
        ),
    ),
    _P + "03-ec2-amis-and-launch-templates": Entry(
        explain="""An **EC2 instance** is a virtual machine assembled from a few choices: an **AMI** (the disk image and boot settings), an **instance type** (CPU, memory, network), a subnet, security groups, an IAM **instance profile**, storage and **user data**. A **launch template** records those choices as numbered versions so a machine can be recreated exactly.

#### Boot, step by step
EC2 places the instance on a host, creates EBS volumes from the AMI's snapshots, attaches the network interface and boots. cloud-init then reads metadata and runs user data, by default only on the first boot. Two status checks report on the host system and on the instance itself; neither knows whether your application works.

The instance reads temporary role credentials from the metadata service at `169.254.169.254`. Require **IMDSv2** (a session token obtained with a PUT) so a server-side request forgery bug cannot simply fetch those credentials.

#### Baked or bootstrapped
A **golden AMI** built by a pipeline boots fast and identically but must be rebuilt for every patch. A plain AMI plus user data stays current but boots slowly and can fail when a package mirror is down. Most teams bake the OS, agents and runtime, and deliver application configuration at launch.

AMIs are regional; copy them to other regions, and to share an encrypted AMI across accounts use a customer managed KMS key. EBS volumes live in one AZ and move only through snapshots.""",
        diagram="""image pipeline: base AMI -> patch and harden -> test -> new AMI id
                                                          |
                                     launch template vN (AMI, type, SG, profile, IMDSv2)
                                                          |
                              Auto Scaling group -> instance -> cloud-init -> app
                                                          |
                                             EBS volumes (from AMI snapshots, one AZ)""",
        example="""**Rolling out a patched image.** The group references launch template version 4. The pipeline publishes a new AMI and creates version 5 from version 4 with only the image changed. Start an instance refresh with a minimum healthy percentage of 90; with 10 instances the group replaces one at a time and waits for each to pass its health check. If errors rise, cancel and roll back to version 4. Pin a number instead of `$Latest`, so an unreviewed template edit cannot reach production during the next scale-out.

Illustrative output (not captured from a live system):

```bash
$ aws ec2 get-console-output --instance-id i-0abc --latest --output text
...
cloud-init: E: Unable to locate package nginx
cloud-init: Failed to run module scripts-user
$ aws ec2 describe-instance-status --instance-ids i-0abc --query 'InstanceStatuses[0].InstanceStatus.Status' --output text
ok
```

Status checks pass while the service never installed: the script ran `apt-get install` without `apt-get update`. Only an application health check would have caught this.""",
        commands="""aws ssm get-parameters --names /aws/service/ami-amazon-linux-latest/al2023-ami-kernel-default-x86_64   # current Amazon Linux AMI id
aws ec2 describe-launch-template-versions --launch-template-name web --query 'LaunchTemplateVersions[].[VersionNumber,LaunchTemplateData.ImageId]'
aws ec2 describe-instances --instance-ids i-0abc --query 'Reservations[].Instances[].[State.Name,StateReason.Message,MetadataOptions.HttpTokens]'
aws ec2 get-console-output --instance-id i-0abc --latest --output text   # boot and cloud-init messages
aws ssm start-session --target i-0abc          # shell without SSH; then: sudo cat /var/log/cloud-init-output.log
aws autoscaling describe-instance-refreshes --auto-scaling-group-name web   # progress and failure reason""",
        failures=(
            ("InsufficientInstanceCapacity when launching", "Error text names the type and Availability Zone", "Retry in another zone or allow several instance types in the group"),
            ("Instance goes from pending to terminated immediately", "describe-instances StateReason, often a KMS or volume limit error", "Correct the KMS key permissions or the volume quota named in the state reason"),
            ("Instance is running but the application never started", "Console output and /var/log/cloud-init-output.log", "Fix the user data script and launch a replacement, since it does not rerun on reboot"),
            ("Application gets no credentials from inside a container after enforcing IMDSv2", "MetadataOptions hop limit on the instance", "Raise the metadata response hop limit to 2 or give the container its own role"),
        ),
        real="""An image pipeline (EC2 Image Builder or Packer with Ansible roles) produces a signed, scanned AMI weekly and publishes its ID to SSM Parameter Store. Terraform points the launch template at it and a change ticket covers the refresh. Instances are disposable: nobody patches them by hand, and SSM Patch Manager is kept for the few long-lived machines. The CloudWatch agent ships memory, disk and logs; Amazon Inspector reports vulnerable packages. At scale, teams deregister old AMIs and delete their snapshots, or storage costs grow quietly. The connection to security is direct: the instance profile is what an attacker gets if the application is compromised, so each service has its own narrow role.""",
        quiz=(
            ("When does user data run by default?", "On the first boot only", ("On every boot", "Every hour", "When the AMI is created"), "cloud-init runs the script once per instance unless configured otherwise."),
            ("Why require IMDSv2?", "Credential theft through simple forged requests becomes much harder", ("It makes instances boot faster", "It encrypts EBS volumes", "It replaces security groups"), "A session token must be requested with PUT first."),
            ("Both EC2 status checks pass. What does that prove?", "The host and operating system respond, not that the app works", ("The application is serving requests", "The latest AMI is in use", "The IAM role is correct"), "Use an application health check for that."),
        ),
    ),
    _P + "04-s3-iam-policies-and-encryption": Entry(
        explain="""S3 stores **objects** (data plus metadata) under **keys** in **buckets**. There are no real folders; a slash is just part of the key. Reads after writes are strongly consistent, and objects are stored redundantly across zones for most storage classes.

#### Who can read an object
Access is the combination of identity policies, the bucket policy, organisation guardrails and, for encrypted objects, the KMS key policy. **Block Public Access** is a separate brake that overrides public policies and ACLs; new buckets have it on, and ACLs are disabled by default. Bucket actions such as `s3:ListBucket` apply to `arn:aws:s3:::name`, while object actions such as `s3:GetObject` apply to `arn:aws:s3:::name/*`. Mixing those up is the most common policy error.

#### Encryption
New objects are encrypted with SSE-S3 by default. **SSE-KMS** uses a KMS key, so reading also needs `kms:Decrypt` and each use is logged in CloudTrail; an S3 Bucket Key reduces the number of KMS requests. In transit, deny requests where `aws:SecureTransport` is false.

#### Protection and cost
**Versioning** keeps older copies and turns a delete into a delete marker. **Object Lock** adds write-once retention against deletion, including by ransomware using valid credentials. **Lifecycle rules** move data to cheaper classes and expire old versions. **Replication** copies to another region or account.""",
        diagram="""caller (role) --request over TLS--> S3
                                     | 1. any explicit deny? (SCP, bucket policy)
                                     | 2. Block Public Access
                                     | 3. allow from identity or bucket policy
                                     v
                                 object key -> data key <- KMS key (kms:Decrypt)
 lifecycle: STANDARD -> STANDARD_IA -> GLACIER classes -> expire""",
        example="""**A reporting role gets AccessDenied on one object although it has `s3:GetObject`.** The object was uploaded by another team with SSE-KMS under their key. S3 authorised the read, then KMS refused the decryption. The role needs `kms:Decrypt` in its own policy and the key policy in the owning account must allow it.

Illustrative output (not captured from a live system):

```bash
$ aws s3api head-object --bucket acme-data --key finance/q4.csv \\
    --query '[ServerSideEncryption,SSEKMSKeyId]' --output text
aws:kms arn:aws:kms:eu-west-1:444455556666:key/1a2b3c4d-0000-0000-0000-000000000000
$ aws s3 cp s3://acme-data/finance/q4.csv .
fatal error: An error occurred (AccessDenied) when calling the GetObject operation: ...
```

**Cost decision.** Logs are read heavily for a week and almost never after 90 days. A lifecycle rule moving them to an archive class at 90 days and expiring at 400 helps only if objects are large: transitions are charged per object, so millions of tiny files can cost more to move than they save. Aggregate first.""",
        commands="""aws s3api get-public-access-block --bucket acme-data       # four switches; also check the account level
aws s3api get-bucket-policy --bucket acme-data --query Policy --output text
aws s3api get-bucket-encryption --bucket acme-data         # SSE algorithm, key and Bucket Key
aws s3api get-bucket-versioning --bucket acme-data         # empty output means never enabled
aws s3api list-object-versions --bucket acme-data --prefix finance/q4.csv   # look for a DeleteMarker to remove
aws s3 presign s3://acme-data/report.pdf --expires-in 900  # time-limited link with your own permissions
aws s3api get-bucket-lifecycle-configuration --bucket acme-data""",
        failures=(
            ("AccessDenied on GetObject for an object encrypted with SSE-KMS", "head-object shows the key id; CloudTrail shows the denied kms:Decrypt", "Allow kms:Decrypt for the reader in both its policy and the key policy"),
            ("A file was overwritten or deleted by mistake", "list-object-versions for older versions and delete markers", "Remove the delete marker or copy the earlier version back over the key"),
            ("MalformedPolicy or a policy that allows listing but not reading", "Compare each action with the bucket ARN or the object ARN it needs", "Put object actions on the ARN ending in /* and bucket actions on the bucket ARN"),
            ("503 SlowDown under heavy request load", "Request metrics and whether all keys share one prefix", "Retry with backoff and spread requests across more key prefixes"),
        ),
        real="""A central team turns on account-level Block Public Access and enforces it with an SCP; public content goes through CloudFront with origin access control, never a public bucket. Terraform creates buckets from a module that sets versioning, encryption, TLS-only policy, tags and lifecycle. CloudTrail data events are enabled for sensitive buckets, Amazon Macie scans for personal data, and AWS Backup or cross-account replication keeps a copy that the workload account cannot delete. Applications receive access through roles (EC2, Lambda, EKS), and partners get pre-signed URLs or a dedicated access point. At scale the pain is bucket policies that grow past their size limit and forgotten old versions, which Storage Lens reveals.""",
        quiz=(
            ("What does deleting an object in a versioned bucket do by default?", "It adds a delete marker and keeps old versions", ("It erases every version", "It moves the object to Glacier", "It fails until versioning is off"), "Remove the marker to bring the object back."),
            ("Which resource ARN does s3:ListBucket use?", "The bucket ARN without /*", ("The ARN ending in /*", "The KMS key ARN", "The account ARN"), "Listing is a bucket action."),
            ("Why can S3 allow a read that still fails with AccessDenied?", "The KMS key does not allow the caller to decrypt", ("Reads are eventually consistent", "Encryption disables IAM", "The object is in STANDARD"), "SSE-KMS adds a second permission check."),
        ),
    ),
    _P + "05-rds-backups-and-multi-az": Entry(
        explain="""Amazon RDS runs a database engine for you: provisioning, patching, backups and failover. You still own schema, queries, parameters, connections and capacity.

#### Availability and reads are different features
- A **Multi-AZ DB instance** deployment keeps a synchronous standby in another zone. The standby serves no traffic. On failure RDS promotes it and repoints the endpoint's DNS name, typically within one to two minutes.
- A **Multi-AZ DB cluster** (MySQL and PostgreSQL) has a writer and two readable standbys with faster failover.
- A **read replica** is asynchronous, scales reads, can be in another region and can be promoted by hand. It can lag.

#### Recovery
Automated backups take a daily snapshot and ship transaction logs, so **point-in-time recovery** can restore to any moment in the retention window (up to 35 days), usually to within about five minutes of now. A restore always creates a **new instance** with a new endpoint; it never rewinds the existing one. Automated backups can disappear when the instance is deleted, while manual snapshots stay until you remove them.

Multi-AZ does not protect against a bad `DELETE`: the standby applies it too. Only backups do. State the recovery point objective (data you may lose) and recovery time objective (time you may be down), then measure a restore to see whether you meet them.""",
        diagram="""app -> endpoint (DNS name) -> primary (AZ a) ==synchronous==> standby (AZ b)
                                  |  \\
                                  |   ==asynchronous==> read replica (reads, may lag)
                                  |
                   daily snapshot + transaction logs -> point-in-time restore
                                                        = a NEW instance, new endpoint""",
        example="""**A bad migration dropped a column at 14:05.** Failover would not help, because the standby has the same change. Restore to 14:04 into a new instance, verify the data, then either point the application at it or copy just the lost column back so writes made after 14:05 are kept. For a large database the restore takes much longer than a failover, and the first queries are slow while blocks load from snapshot storage.

Illustrative output (not captured from a live system):

```bash
$ aws rds describe-db-instances --db-instance-identifier orders \\
    --query 'DBInstances[0].[MultiAZ,BackupRetentionPeriod,LatestRestorableTime]' --output text
True    14    2026-12-29T14:12:31+00:00
$ aws rds restore-db-instance-to-point-in-time --source-db-instance-identifier orders \\
    --target-db-instance-identifier orders-1404 --restore-time 2026-12-29T14:04:00Z
```

Give the new instance the right subnet group, security groups and parameter group in the same command; a restore does not necessarily copy the ones you expect.""",
        commands="""aws rds describe-db-instances --query 'DBInstances[].[DBInstanceIdentifier,DBInstanceStatus,MultiAZ,BackupRetentionPeriod]' --output table
aws rds describe-db-snapshots --db-instance-identifier orders   # automated and manual
aws rds describe-events --source-identifier orders --source-type db-instance --duration 1440   # failovers, storage, restarts
aws rds reboot-db-instance --db-instance-identifier orders --force-failover   # rehearse failover in a test window
aws cloudwatch get-metric-statistics --namespace AWS/RDS --metric-name FreeStorageSpace --dimensions Name=DBInstanceIdentifier,Value=orders --start-time 2026-12-29T00:00:00Z --end-time 2026-12-29T23:00:00Z --period 3600 --statistics Minimum
aws rds modify-db-instance --db-instance-identifier orders --deletion-protection --apply-immediately""",
        failures=(
            ("Application keeps failing after a Multi-AZ failover completed", "Compare the address the application resolved with the endpoint's current DNS answer", "Shorten client DNS caching and reconnect with retries so the new primary is found"),
            ("Instance status is storage-full and writes fail", "FreeStorageSpace metric and RDS events", "Increase allocated storage and turn on storage autoscaling with a maximum"),
            ("FATAL: remaining connection slots are reserved, or Too many connections", "DatabaseConnections metric and pool settings of each application instance", "Cap client pools or put RDS Proxy in front to share connections"),
            ("Read replica lag keeps growing", "ReplicaLag metric and long-running queries on the replica", "Shorten replica queries and size the replica at least as large as the primary"),
        ),
        real="""Production databases are defined in Terraform with deletion protection, Multi-AZ and a retention agreed with the business. Credentials live in Secrets Manager with rotation, or applications use IAM database authentication. The instance sits in data subnets reachable only from the application security group, encrypted with a KMS key. CloudWatch alarms watch CPU, freeable memory, free storage, connections and replica lag; Performance Insights style tooling shows which statements wait. Engine upgrades go through blue/green deployments or a tested window. AWS Backup copies snapshots to another account and region so a compromised account cannot destroy them. Teams that have never timed a restore usually discover their recovery objective is fiction during the incident.""",
        quiz=(
            ("A table was deleted by mistake. Which feature recovers it?", "Point-in-time restore to a new instance", ("Multi-AZ failover", "Reading from the standby", "Rebooting the primary"), "The standby replicates the delete too."),
            ("What is the standby in a Multi-AZ DB instance deployment used for?", "Failover only", ("Serving read queries", "Running reports", "Holding old versions of rows"), "Use read replicas or a DB cluster for reads."),
            ("Why must applications handle DNS well with RDS?", "Failover repoints the endpoint name to another address", ("The endpoint changes every hour", "RDS has no DNS names", "Security groups use DNS"), "Cached addresses keep pointing at the old primary."),
        ),
    ),
    _P + "06-elb-auto-scaling-and-health-checks": Entry(
        explain="""A load balancer spreads requests over healthy servers; an **Auto Scaling group** keeps the right number of servers in existence. Health checks join the two.

#### The parts
An **Application Load Balancer** works at HTTP level: a listener receives requests, rules choose a **target group** by host or path, and the group sends health probes to each target. A **Network Load Balancer** works at TCP/UDP level with static addresses per zone. The Auto Scaling group has a launch template, subnets in several zones, and minimum, desired and maximum sizes.

#### Two different health opinions
By default the group only uses **EC2 status checks**, so a server whose application has crashed is removed from the load balancer's rotation but never replaced. Set the health check type to **ELB** to replace it. The **health check grace period** stops the group killing instances that are still booting.

#### Scaling and draining
**Target tracking** holds a metric such as CPU or requests per target near a value; scheduled scaling handles known peaks; **warm pools** shorten slow boots. When a target is removed, **deregistration delay** (300 seconds by default) lets in-flight requests finish. Make health endpoints cheap and local: if every instance checks the database, one database hiccup marks the whole fleet unhealthy and triggers a replacement storm.""",
        diagram="""client -> ALB listener :443 (ACM cert) -> rule /api -> target group api
                                              |               | GET /healthz every N seconds
                                              v               v
                                   AZ a: i-1  i-2       AZ b: i-3  i-4
                                              ^               ^
                        Auto Scaling group: min 4, desired 4, max 12, health type ELB
                        CloudWatch metric -> target tracking policy -> change desired""",
        example="""**New instances are launched and killed in a loop.** The application needs about 240 seconds to warm up, the grace period is 60 and the health type is ELB. Each instance is declared unhealthy before it can answer, replaced, and the cycle repeats.

Illustrative output (not captured from a live system):

```bash
$ aws elbv2 describe-target-health --target-group-arn "$TG" \\
    --query 'TargetHealthDescriptions[].[Target.Id,TargetHealth.State,TargetHealth.Reason]' --output text
i-0aaa  unhealthy  Target.Timeout
i-0bbb  initial    Elb.RegistrationInProgress
$ aws autoscaling describe-scaling-activities --auto-scaling-group-name web --max-items 1 \\
    --query 'Activities[0].Cause' --output text
... an instance was taken out of service in response to an ELB system health check failure.
```

Raise the grace period above the measured start time, for example 300 seconds, then shorten the start itself. **Capacity:** with 4 instances across 2 zones at 40 percent CPU, losing a zone puts the other 2 at about 80 percent. If that is too hot, run a higher minimum.""",
        commands="""aws elbv2 describe-target-health --target-group-arn "$TG"   # State, Reason and Description per target
aws elbv2 describe-target-groups --query 'TargetGroups[].[TargetGroupName,HealthCheckPath,Matcher.HttpCode,Port]' --output table
aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names web   # HealthCheckType, grace period, AZs
aws autoscaling describe-scaling-activities --auto-scaling-group-name web     # why instances were added or removed
aws autoscaling set-instance-health --instance-id i-0abc --health-status Unhealthy   # force a replacement
curl -sv http://10.20.11.15:8080/healthz      # from inside the VPC, exactly what the probe sees""",
        failures=(
            ("ALB returns 503 Service Temporarily Unavailable", "describe-target-health shows no registered or no healthy targets", "Register healthy targets by attaching the target group to the Auto Scaling group"),
            ("ALB returns 502 Bad Gateway", "Access logs and whether the app closes idle connections early or sends malformed responses", "Set the application keep-alive timeout longer than the load balancer idle timeout"),
            ("Target.Timeout on every health check", "Security groups between the load balancer and the targets", "Allow the health check port from the load balancer's security group"),
            ("Instances are replaced continuously during startup", "Scaling activity cause and measured application start time", "Lengthen the health check grace period beyond the application start time"),
        ),
        real="""Terraform builds the ALB, target groups and group together, with ACM certificates, AWS WAF in front and access logs to S3. CI produces an AMI and triggers an instance refresh, or shifts weight between two target groups for blue/green releases with CodeDeploy. Alarms watch `HTTPCode_ELB_5XX_Count`, `HTTPCode_Target_5XX_Count`, `TargetResponseTime` and `UnHealthyHostCount`; the split between ELB and target errors says whether to look at the balancer or the code. Load tests set the scaling target, and quotas are raised before sales events. Sessions live in ElastiCache or a signed cookie so any instance can be terminated.""",
        quiz=(
            ("An app crashes but the instance stays. What setting is likely?", "Auto Scaling health check type is EC2 only", ("Deregistration delay is too short", "The ALB has too many zones", "Desired capacity equals maximum"), "EC2 checks do not test the application."),
            ("What does deregistration delay do?", "Lets in-flight requests finish before a target is removed", ("Delays health checks at startup", "Slows scale-out", "Caches responses"), "It is connection draining."),
            ("Why should a health endpoint avoid deep database checks?", "One database fault would mark every instance unhealthy", ("Databases block HTTP", "The ALB cannot read JSON", "It raises the TLS cost"), "Replacing healthy servers does not fix a database."),
        ),
    ),
    _P + "07-cloudwatch-metrics-and-alarms": Entry(
        explain="""CloudWatch collects **metrics** (numbers over time), **logs** and alarm state. A metric is identified by namespace, name and **dimensions**; a different set of dimensions is a different metric. You read it with a **period** and a **statistic** such as Sum, Average, Maximum or a percentile.

#### What you get and what you do not
AWS services publish metrics automatically. For EC2 that means CPU, network and status checks, every five minutes unless detailed monitoring is on. **Memory and filesystem usage are not included**: the CloudWatch agent must publish them. Applications send custom metrics through the API or the embedded metric format in logs.

#### How an alarm decides
An alarm evaluates a threshold over N periods and can require M of them to breach, which filters short spikes. It is in `OK`, `ALARM` or `INSUFFICIENT_DATA`. **Treat missing data** matters: a dead server sends nothing, so choose `breaching` for heartbeats and `notBreaching` for error counters that only exist when errors happen. Actions notify SNS, scale a group or recover an instance. **Composite alarms** combine others to reduce noise.

Alert on symptoms users feel (error rate, latency percentile, queue age) and keep cause metrics on dashboards. Each unique dimension value creates another billed custom metric, so never use a request ID or user ID as a dimension.""",
        diagram="""AWS services ----------------+
CloudWatch agent (mem, disk) +--> metrics --> alarm (M of N) --> SNS --> pager / chat
app (embedded metric format) +                   |
                                                 +--> scaling policy / EC2 action
logs --> log groups (retention) --> metric filter --> metric
                        \\--> Logs Insights queries""",
        example="""**An alarm that never fired.** A disk filled and the database on EC2 stopped. The alarm existed on `disk_used_percent`, but it showed `INSUFFICIENT_DATA` for weeks: its dimensions did not match what the agent publishes (the agent adds `path`, `device` and `fstype` unless configured otherwise), and missing data was not treated as a problem.

Illustrative output (not captured from a live system):

```bash
$ aws cloudwatch list-metrics --namespace CWAgent --metric-name disk_used_percent \\
    --query 'Metrics[0].Dimensions[].Name' --output text
path    InstanceId    device    fstype
$ aws cloudwatch describe-alarms --alarm-names db-disk \\
    --query 'MetricAlarms[0].[StateValue,TreatMissingData]' --output text
INSUFFICIENT_DATA    missing
```

Recreate the alarm with all four dimensions, require 3 of 5 one-minute points above 80 percent, and treat missing data as breaching. Then test the notification path with `set-alarm-state`: an alarm nobody receives is the same as none.""",
        commands="""aws cloudwatch list-metrics --namespace AWS/ApplicationELB        # exact names and dimensions
aws cloudwatch describe-alarms --state-value INSUFFICIENT_DATA     # alarms watching nothing
aws cloudwatch set-alarm-state --alarm-name db-disk --state-value ALARM --state-reason "paging test"
aws cloudwatch describe-alarm-history --alarm-name db-disk --max-records 10
aws logs put-retention-policy --log-group-name /app/api --retention-in-days 30   # default is never expire
aws logs tail /app/api --since 15m --filter-pattern ERROR
aws logs start-query --log-group-name /app/api --start-time 1767000000 --end-time 1767003600 --query-string 'filter @message like /timeout/ | stats count() by bin(5m)'""",
        failures=(
            ("Alarm stays in INSUFFICIENT_DATA", "Compare its namespace and dimensions with list-metrics output", "Recreate the alarm with exactly the dimensions the metric is published with"),
            ("Memory metric does not exist for an instance", "Agent status and the instance role permissions", "Install the CloudWatch agent with a role that allows it to publish metrics"),
            ("Alarm flaps between OK and ALARM all night", "Alarm history and the raw metric at a short period", "Require several breaching datapoints out of a longer evaluation window"),
            ("Alarm is in ALARM but nobody was told", "Alarm actions and SNS subscription confirmation status", "Confirm the SNS subscription and point the action at the on-call integration"),
        ),
        real="""Alarms are code: the Terraform module that creates a service also creates its alarms, dashboard and log retention, so nothing ships unmonitored. SNS feeds PagerDuty or Opsgenie for pages and a chat channel for warnings; each page links to a runbook, and alarms that never lead to action are deleted. A central monitoring account reads metrics across accounts. Many companies also run Prometheus and Grafana for Kubernetes and send long-term logs to a SIEM, so CloudWatch is one source among several. Deployment tools watch an alarm during rollout and roll back automatically. The bill grows from verbose debug logs, never-expiring log groups and high-cardinality custom metrics.""",
        quiz=(
            ("Why is there no memory metric for a new EC2 instance?", "The hypervisor cannot see it; an agent inside must publish it", ("Memory is only measured hourly", "It needs a load balancer", "It is under AWS/EBS"), "Install the CloudWatch agent."),
            ("A heartbeat metric stops arriving. Which missing data setting raises the alarm?", "breaching", ("notBreaching", "ignore", "missing"), "Silence is the failure being detected."),
            ("Why avoid a user ID as a metric dimension?", "Each value becomes a separate billed metric", ("Dimensions cannot hold text", "Alarms reject numbers", "It disables percentiles"), "High cardinality is costly and unusable."),
        ),
    ),
    _P + "08-lambda-and-event-driven-patterns": Entry(
        explain="""Lambda runs a function in response to an event and charges for requests and duration. AWS creates an **execution environment**, loads your code (a **cold start**), then reuses that environment for later events. One environment handles one event at a time by default, so **concurrency** equals requests per second multiplied by average duration.

#### Three invocation styles, three failure behaviours
- **Synchronous** (API Gateway, ALB): the caller gets the error and decides whether to retry.
- **Asynchronous** (S3, SNS, EventBridge): Lambda queues the event, retries twice by default, then drops it unless a dead-letter queue or on-failure destination is set.
- **Poll based** (SQS, Kinesis, DynamoDB Streams): an event source mapping reads batches. A failed batch is redelivered; with streams it blocks the shard.

Delivery is **at least once**, so handlers must be **idempotent**: record a business key with a conditional write and skip duplicates. For SQS, set the visibility timeout well above the function timeout (AWS advises at least six times) and report partial batch failures.

#### Limits that shape design
A function runs at most 15 minutes; memory is configurable and CPU scales with it; the default timeout is 3 seconds. Concurrency is a per-region account quota shared by all functions, so **reserved concurrency** both guarantees and caps one. Inside a VPC a function needs NAT or endpoints to reach anything outside it.""",
        diagram="""S3 upload -> EventBridge / S3 notification -> SQS queue -> Lambda (batch of 10)
                                                |              |  idempotency key
                                                |              v
                                  after N receives         DynamoDB / RDS Proxy
                                                v
                                        dead-letter queue -> alarm -> replay after fix""",
        example="""**Thumbnail service that overwhelmed a database.** An import dropped 50,000 files into S3. Lambda scaled to hundreds of environments, each opened a database connection and the database refused new ones. Put SQS between S3 and Lambda and set maximum concurrency on the event source to 20: the backlog drains steadily instead of stampeding.

Arithmetic: at 20 concurrent and 2 seconds per file, throughput is 10 files per second, so 50,000 files take about 83 minutes. If that is too slow, raise the cap only as far as the database allows.

Illustrative output (not captured from a live system):

```bash
$ aws logs tail /aws/lambda/thumbs --since 5m
REPORT RequestId: 3f2a... Duration: 3000.00 ms Billed Duration: 3000 ms Memory Size: 128 MB Max Memory Used: 128 MB
Task timed out after 3.00 seconds
```

The default timeout and memory were never changed. Raising memory also raises CPU, which may make the function both faster and no more expensive; measure rather than guess.""",
        commands="""aws lambda get-function-configuration --function-name thumbs   # Timeout, MemorySize, Role, VpcConfig
aws lambda list-event-source-mappings --function-name thumbs   # State, BatchSize, ScalingConfig
aws lambda get-account-settings                                # regional concurrency limit and unreserved amount
aws lambda put-function-concurrency --function-name thumbs --reserved-concurrent-executions 20
aws sqs get-queue-attributes --queue-url "$Q" --attribute-names ApproximateNumberOfMessages VisibilityTimeout RedrivePolicy
aws logs tail /aws/lambda/thumbs --since 15m --filter-pattern '?ERROR ?"Task timed out"'""",
        failures=(
            ("Task timed out after 3.00 seconds", "REPORT line for duration and whether a network call hangs", "Raise the timeout above measured duration and set shorter timeouts on outbound calls"),
            ("Rate Exceeded or TooManyRequestsException throttles", "Throttles and ConcurrentExecutions metrics against the account quota", "Reserve concurrency for critical functions and buffer bursts through a queue"),
            ("The same order is processed twice", "Logs showing one message id or key handled again after an error", "Make the handler idempotent with a conditional write on a business key"),
            ("A function in a VPC times out calling a public API", "Route table of its subnets", "Run the function in private subnets whose default route goes to a NAT gateway"),
        ),
        real="""Teams deploy functions with SAM, CDK or Terraform from CI, using versions and aliases to shift a small share of traffic first and roll back on an alarm. Each function has its own role limited to the exact table, queue and key it uses; secrets come from Secrets Manager. Alarms watch errors, throttles, duration near the timeout, iterator age for streams and any message in a dead-letter queue. Tracing with X-Ray or OpenTelemetry follows an event across API Gateway, queue, function and database. At scale the recurring problems are recursion (a function writing to the bucket that triggers it), shared concurrency starvation and nobody owning the dead-letter queue.""",
        quiz=(
            ("About how much concurrency do 100 requests per second of 500 ms each need?", "50", ("100", "500", "5"), "Rate times duration."),
            ("What happens to a failed asynchronous event with default settings?", "It is retried twice and then discarded", ("It is retried forever", "It returns to the caller as an error", "It goes to CloudTrail"), "Configure a destination or dead-letter queue."),
            ("Why must an SQS consumer be idempotent?", "Messages can be delivered more than once", ("SQS encrypts messages twice", "Lambda runs every handler twice", "Queues reorder the code"), "Delivery is at least once."),
        ),
    ),
    _P + "09-eks-and-container-workloads": Entry(
        explain="""Amazon EKS runs the Kubernetes **control plane** (API server, etcd, scheduler, controllers) across zones for you. You choose how **data plane** capacity is provided: **managed node groups**, self-managed nodes, **Fargate** for pods without nodes to manage, or EKS Auto Mode and Karpenter, which pick instances to fit pending pods.

#### AWS integration points
- **Networking**: the Amazon VPC CNI gives every pod an address from your subnets, so pods are first-class in the VPC and can exhaust it. Prefix delegation raises pod density.
- **Human access**: IAM authenticates, Kubernetes authorises. **Access entries** map IAM principals to permissions and replace editing the `aws-auth` ConfigMap.
- **Pod permissions**: **EKS Pod Identity** or IRSA gives a service account its own IAM role, so pods do not inherit the node role.
- **Traffic**: the AWS Load Balancer Controller turns Ingress objects into ALBs and Services into NLBs. EBS and EFS need their CSI drivers.

#### Upgrades
Versions expire. Upgrade the control plane one minor version at a time, then add-ons and nodes. Check removed APIs first, and set PodDisruptionBudgets so node replacement keeps the service up. Amazon Linux 2 node images are not published for newer versions; use Amazon Linux 2023 or Bottlerocket.""",
        diagram="""kubectl -> IAM auth -> EKS API (AWS-managed control plane, multi-AZ)
                                 |
            +--------------------+---------------------+
       node group AZ a       node group AZ b        Fargate profile
       pods (VPC IPs)        pods (VPC IPs)
            |  service account -> Pod Identity -> IAM role -> S3 / DynamoDB
 Ingress -> AWS Load Balancer Controller -> ALB -> pod IPs""",
        example="""**Pods stuck in ContainerCreating after a scale-up.** The nodes are Ready, so scheduling worked. The event says the CNI could not assign an address.

Illustrative output (not captured from a live system):

```bash
$ kubectl describe pod api-7c9f -n shop | tail -2
  Warning  FailedCreatePodSandBox  kubelet  ... plugin type="aws-cni" ... failed to assign an IP address to container
$ aws ec2 describe-subnets --subnet-ids subnet-0a subnet-0b \\
    --query 'Subnets[].[SubnetId,AvailableIpAddressCount]' --output text
subnet-0a    3
subnet-0b    7
```

The /24 node subnets are nearly empty. More nodes would make it worse, because each node also reserves warm addresses. The durable answer is larger pod subnets from a secondary CIDR with custom networking, or new node groups in bigger subnets. Prefix delegation helps density but needs contiguous free blocks, so it does not rescue an exhausted subnet.""",
        commands="""aws eks update-kubeconfig --name prod --region eu-west-1
aws eks describe-cluster --name prod --query 'cluster.[version,status,resourcesVpcConfig.endpointPublicAccess]'
aws eks list-access-entries --cluster-name prod            # IAM principals with cluster access
aws eks list-insights --cluster-name prod                  # upgrade blockers such as deprecated API use
kubectl get nodes -o wide                                  # versions, zones, Ready state
kubectl get events -A --field-selector type=Warning --sort-by=.lastTimestamp
kubectl -n kube-system logs ds/aws-node -c aws-node --tail=20   # VPC CNI problems
kubectl get pdb -A                                         # budgets that can block a node drain""",
        failures=(
            ("error: You must be logged in to the server (Unauthorized)", "Which IAM identity the CLI uses and whether it has an access entry", "Create an access entry and access policy for that IAM role"),
            ("failed to assign an IP address to container", "Free addresses in the node subnets and aws-node logs", "Give pods larger subnets from a secondary VPC range"),
            ("Nodes never join the cluster", "Node console log, node role policies and route to the API endpoint", "Fix the node role and allow nodes to reach the cluster endpoint and registry"),
            ("Node group upgrade fails with PodEvictionFailure", "kubectl get pdb for zero allowed disruptions", "Add replicas so the disruption budget permits at least one eviction"),
        ),
        real="""Terraform builds the cluster, node groups, add-ons and access entries; Argo CD or Flux deploys applications from Git, so CI only builds and pushes images to ECR with scanning on. Prometheus and Grafana (or their managed versions) watch cluster and app metrics, Fluent Bit ships logs, and admission policies (Kyverno or Gatekeeper) block privileged pods. The identity provider feeds IAM Identity Center, which maps to access entries. Upgrades are scheduled twice or three times a year, rehearsed on a staging cluster, because an unsupported version costs more in extended support and eventually gets upgraded for you. The failures that hurt are IP exhaustion, an over-permissive node role and a single replica nobody noticed until a drain.""",
        quiz=(
            ("How should a pod obtain permission to read one S3 bucket?", "A service account bound to its own IAM role", ("Widen the node instance role", "Store access keys in the image", "Run the pod as root"), "Pod Identity or IRSA scopes access per workload."),
            ("Why can EKS run out of VPC addresses quickly?", "The VPC CNI gives each pod a subnet address", ("Each container gets a public address", "The control plane uses your subnets for etcd", "Services consume one subnet each"), "Pods are addressed from the VPC."),
            ("What is the safe upgrade order?", "Control plane one minor version, then add-ons and nodes", ("Nodes two versions ahead first", "Everything at once", "Add-ons only"), "Nodes must not be newer than the control plane."),
        ),
    ),
    _P + "10-well-architected-review-and-cost-ops": Entry(
        explain="""The **AWS Well-Architected Framework** is a structured set of questions about a workload across six pillars: operational excellence, security, reliability, performance efficiency, cost optimisation and sustainability. A review is a working conversation with the team that runs the system, using evidence, and it produces a ranked list of risks. The Well-Architected Tool records answers, flags high-risk issues and keeps milestones to compare later.

#### Running a useful review
Scope one workload. State its availability target, recovery objectives and budget first, because "good enough" depends on them. For each answer ask for proof: the last restore test, the alarm that pages, the policy that denies. Give every accepted risk an owner and date.

#### Cost as an engineering signal
1. **Allocate**: tags and separate accounts so each cost has an owner.
2. **See**: Cost Explorer, Data Exports to S3 queried with Athena, Budgets and anomaly detection.
3. **Remove waste**: unattached volumes, idle load balancers, old snapshots, unused public IPv4 addresses.
4. **Right-size** from real utilisation (Compute Optimizer).
5. **Then commit**: Savings Plans or Reserved Instances for the steady base, **Spot** (two-minute interruption notice) for interruptible work.

Committing before right-sizing locks in waste. Track unit cost, such as cost per thousand orders, so growth and inefficiency can be told apart.""",
        diagram="""workload -> review (6 pillars, evidence) -> risks ranked -> backlog with owners
                                                                    |
                                                          fix -> new milestone
cost loop: tag -> report -> remove waste -> right-size -> commit -> track unit cost""",
        example="""**A monthly bill rose 35 percent with flat traffic.** Group by service, then by usage type; a total tells you nothing. NAT gateway data processing and public IPv4 charges account for most of the rise.

Illustrative output (not captured from a live system):

```bash
$ aws ce get-cost-and-usage --time-period Start=2026-11-01,End=2026-12-01 --granularity MONTHLY \\
    --metrics UnblendedCost --group-by Type=DIMENSION,Key=SERVICE \\
    --query 'ResultsByTime[0].Groups[].[Keys[0],Metrics.UnblendedCost.Amount]' --output text
Amazon Elastic Compute Cloud - Compute    8120.44
EC2 - Other                               5310.02
Amazon Relational Database Service        2904.10
$ aws ec2 describe-volumes --filters Name=status,Values=available --query 'length(Volumes)'
47
```

`EC2 - Other` hides NAT and EBS. A new job pulls container images through NAT every few minutes; an ECR interface endpoint and an S3 gateway endpoint remove most of it. The 47 unattached volumes are snapshotted, held for two weeks, then deleted. Only after this is a Savings Plan sized.""",
        commands="""aws ce get-cost-and-usage --time-period Start=2026-12-01,End=2026-12-29 --granularity DAILY --metrics UnblendedCost --group-by Type=DIMENSION,Key=USAGE_TYPE   # what changed, by day
aws ec2 describe-volumes --filters Name=status,Values=available   # unattached volumes still billed
aws ec2 describe-addresses --query 'Addresses[?AssociationId==null].PublicIp'   # idle Elastic IPs
aws compute-optimizer get-ec2-instance-recommendations           # needs opt-in and utilisation history
aws budgets describe-budgets --account-id 111122223333           # limits and alert thresholds
aws wellarchitected list-workloads                               # reviews already recorded""",
        failures=(
            ("Cost reports show a large untagged amount", "Cost Explorer grouped by the owner tag, and tag activation in billing", "Activate cost allocation tags and require them in infrastructure code and tag policies"),
            ("A Savings Plan is underused after a migration", "Savings Plans utilisation report", "Right-size first and commit only to the baseline that will persist"),
            ("A budget alert arrived after the money was spent", "Budget thresholds and whether forecast alerts exist", "Alert on forecasted spend and enable cost anomaly detection"),
            ("Review findings are still open a year later", "Risk register for owners and dates", "Turn each high risk into an owned backlog item and recheck it at a milestone"),
        ),
        real="""A FinOps function publishes per-team dashboards from the billing export, while engineers own the fixes. Terraform applies default tags, CI runs a cost estimate on pull requests, and SCPs deny unused regions and very large instance types in sandbox accounts. Non-production is scheduled off at night with EventBridge Scheduler or SSM. Reviews happen before launch and yearly, joined with security tooling (Security Hub), reliability evidence (game days, restore tests) and the change process. Cost and reliability trade against each other: removing a second AZ or cutting retention is a business decision that should be written down, not a quiet optimisation.""",
        quiz=(
            ("What should come before buying a commitment?", "Removing waste and right-sizing", ("Turning off monitoring", "Moving to one Availability Zone", "Deleting tags"), "Otherwise you commit to paying for waste."),
            ("Which workload suits Spot capacity?", "A batch job that can checkpoint and restart", ("A single primary database", "A stateful licence server", "The only bastion host"), "Spot can be reclaimed with two minutes notice."),
            ("What makes a Well-Architected answer credible?", "Evidence such as a tested restore or a firing alarm", ("A confident team lead", "A diagram alone", "The absence of incidents"), "Reviews check what is proven."),
        ),
    ),
}
