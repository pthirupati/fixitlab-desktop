"""Track lessons: AWS, Azure, GCP and Terraform.  The clouds are simulated; no account or money is involved.

A task is checked by asking the provider for the object, so it passes on the cloud's own answer.
"""
from __future__ import annotations

from .track_kit import answers, files, lesson, see, task
from .util import all_tasks, no_setup

_POLICY = ('{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"s3:GetObject",'
           '"Resource":"arn:aws:s3:::acme-reports-4821/*"}]}')

AWS_BEG = lesson(
    "aws-first-s3-bucket", "AWS", "beginner", "Store a file in S3 safely",
    "Confirm who you are, create a bucket, upload a file and turn on versioning.",
    "S3 keeps files (objects) in containers called buckets. Versioning keeps older copies when a file is overwritten.",
    "A filing cabinet that keeps the previous edition of every document.",
    "Almost every AWS system stores something in S3, and an overwrite without versioning cannot be undone.",
    ["account | your AWS space", "bucket | a container with a globally unique name", "object | a stored file and its key", "versioning | keeps every version"],
    "flowchart LR\n  you[\"aws CLI\"] --> iam[\"IAM: who are you?\"] --> s3[\"bucket\"] --> v1[\"version 1\"]\n  s3 --> v2[\"version 2\"]",
    ["credentials | identify the caller | requests are refused", "bucket | holds objects | nowhere to store", "versioning | undo for overwrites | data is lost"],
    ["AccessDenied | aws sts get-caller-identity | use the right role", "BucketAlreadyExists | names are global | choose another",
     "NoSuchKey | aws s3 ls | check the key"],
    "Real accounts also block public access and tag every bucket with an owner.",
    (see("who", "Who am I?", "Always check before changing things.", ["aws sts get-caller-identity"], how="Note the account number."),
     task('bucket', 'Create and upload', 'Create acme-reports-4821 and upload report.txt into it.',
          answers("aws", "aws s3 ls s3://acme-reports-4821", r"report\.txt"),
          ["aws s3 mb s3://acme-reports-4821",
           "aws s3 cp report.txt s3://acme-reports-4821/report.txt",
           "aws s3 ls s3://acme-reports-4821"], ['aws s3 mb, then aws s3 cp.']),
     task('version', 'Turn on versioning', 'Enable versioning on the bucket.',
          answers("aws", "aws s3api get-bucket-versioning --bucket acme-reports-4821", "Enabled"),
          ["aws s3api put-bucket-versioning --bucket acme-reports-4821 --versioning-configuration Status=Enabled",
           "aws s3api get-bucket-versioning --bucket acme-reports-4821"], ['put-bucket-versioning, then get-bucket-versioning.']),
     see("verify", "Verify", "List your buckets.", ["aws s3 ls"], how="The new bucket is listed.")),
    ("What does versioning protect against?",
     ["High bills", "Overwrite and delete mistakes", "Slow uploads", "Wrong region"], 1, "Older versions stay retrievable."),
    setup=files({"/root/report.txt": "quarterly numbers\n"}), consoles=(("aws", "aws-s3-public-site-denied"),))


AWS_ADV = lesson(
    "aws-network-and-logs", "AWS", "advanced", "Guard a web tier and keep its logs",
    "Create a security group for the web tier and set a log retention period.",
    "A security group is a firewall around a server. Logs should be kept for a set time, not forever and not for nothing.",
    "A door list for the building and a rule for how long to keep the visitor book.",
    "An open group invites attack and unlimited logs grow a bill nobody expected.",
    ["VPC | your private network", "security group | a stateful firewall on an interface", "log group | where logs of one app land", "retention | days kept"],
    "flowchart LR\n  internet --> sg[\"security group web-tier\"] --> ec2[\"web servers in VPC\"] --> logs[\"CloudWatch log group\"]",
    ["VPC | isolates networks | everything shares one", "security group | allows only what is needed | open to the world", "retention | bounds cost and satisfies policy | logs kept forever"],
    ["Connection times out | describe-security-groups | add the rule", "Group in wrong VPC | describe-vpcs | create it in the right one",
     "Logs missing | log group name and permissions | grant the instance role"],
    "These objects are normally written in Terraform; the CLI shows what the code creates.",
    (see("vpc", "Find the network", "List the VPCs.", ["aws ec2 describe-vpcs --output text"], how="Use vpc-0a1b2c3d4e5f67890."),
     task('sg', 'Create the group', 'Create the security group web-tier in that VPC.',
          answers("aws", "aws ec2 describe-security-groups", "web-tier"),
          ["aws ec2 create-security-group --group-name web-tier --description web --vpc-id vpc-0a1b2c3d4e5f67890",
           "aws ec2 describe-security-groups"], ['create-security-group --group-name --description --vpc-id']),
     task('logs', 'Keep logs 30 days', 'Create log group /acme/web with 30 day retention.',
          answers("aws", "aws logs describe-log-groups", "/acme/web", r"\b30\b"),
          ["aws logs create-log-group --log-group-name /acme/web",
           "aws logs put-retention-policy --log-group-name /acme/web --retention-in-days 30",
           "aws logs describe-log-groups"], ['create-log-group, put-retention-policy, describe-log-groups.']),
     see("check", "Review", "Read both again.", ["aws ec2 describe-security-groups", "aws logs describe-log-groups"], how="New groups allow no inbound traffic until you add rules.")),
    ("What does a new security group allow inbound?",
     ["Everything", "Nothing until you add rules", "SSH only", "HTTP only"], 1, "Inbound is denied by default."),
    setup=no_setup, consoles=(("aws", "aws-s3-public-site-denied"),))


AWS_PROD = lesson(
    "aws-least-privilege-and-encryption", "AWS", "production", "Lock down data access",
    "Encrypt a bucket, create a user that can only read it and prove what is attached.",
    "Give each identity only the actions it needs, on only the things it needs, and encrypt what you store.",
    "A library card that lets you read one shelf.",
    "Leaked keys with broad rights are how whole accounts are lost.",
    ["IAM policy | a list of allowed actions and resources", "least privilege | the minimum that works", "encryption at rest | stored data is encrypted", "ARN | the full name of a resource"],
    "flowchart LR\n  user[\"report-reader\"] --> pol[\"policy ReadReports\"] -->|s3:GetObject| bucket[\"encrypted bucket\"]",
    ["policy | bounds the identity | one key can do anything", "encryption | protects stored data | audit failure", "attachment check | proves the grant | unnoticed extra rights"],
    ["AccessDenied for the reader | policy resource ARN | include /* for objects", "Too broad | Action or Resource is * | narrow it",
     "Unknown who has access | list-attached-user-policies | review regularly"],
    "Prefer roles with temporary credentials over users with long-lived keys wherever you can.",
    (task('encrypt', 'Encrypt by default', 'Create acme-reports-4821 and set SSE-KMS default encryption.',
          answers("aws", "aws s3api get-bucket-encryption --bucket acme-reports-4821", "aws:kms"),
          ["aws s3 mb s3://acme-reports-4821",
           "aws s3api put-bucket-encryption --bucket acme-reports-4821 --server-side-encryption-configuration '{\"Rules\":[{\"ApplyServerSideEncryptionByDefault\":{\"SSEAlgorithm\":\"aws:kms\"}}]}'",
           "aws s3api get-bucket-encryption --bucket acme-reports-4821"], ['put-bucket-encryption, then get-bucket-encryption.']),
     see("user", "Create the reader", "Create the user and a read-only policy.",
         ["aws iam create-user --user-name report-reader", f"aws iam create-policy --policy-name ReadReports --policy-document '{_POLICY}'"],
         how="Read the Action and Resource you are granting."),
     task('attach', 'Grant and prove', 'Attach the policy and list what the user has.',
          answers("aws", "aws iam list-attached-user-policies --user-name report-reader", "ReadReports"),
          ["aws iam attach-user-policy --user-name report-reader --policy-arn arn:aws:iam::123456789012:policy/ReadReports",
           "aws iam list-attached-user-policies --user-name report-reader"], ['attach-user-policy, then list-attached-user-policies.'])),
    ("Which grant follows least privilege?",
     ["s3:* on *", "s3:GetObject on one bucket's objects", "AdministratorAccess", "iam:*"], 1, "One action, one resource."),
    setup=no_setup, consoles=(("aws", "aws-s3-public-site-denied"),), minutes=25)


_AZ = ("azure", "az-vm-deallocate-billing")

AZURE_INT = lesson(
    "azure-network-and-nsg", "Azure", "intermediate", "Build a subnet protected by an NSG",
    "Create a resource group, a virtual network and a network security group, then attach them.",
    "A resource group is a folder for related things. A network security group filters traffic to a subnet.",
    "A new office in its own folder, with a guard at the door of one corridor.",
    "An NSG that exists but is not attached protects nothing.",
    ["resource group | a container for lifecycle and access", "VNet | a private network", "subnet | a slice of it", "NSG | ordered allow and deny rules"],
    "flowchart LR\n  rg[\"rg-web\"] --> vnet[\"vnet-web\"] --> sub[\"subnet web\"]\n  nsg[\"nsg-frontend: allow 443\"] --> sub",
    ["resource group | groups resources | cleanup is guesswork", "NSG rule | opens only 443 | exposed or unreachable", "association | applies the rules | rules do nothing"],
    ["Cannot reach the app | effective rules | check priority and association", "Rule ignored | a lower number wins | reorder priorities",
     "Address overlap | vnet list | pick a free range"],
    "Templates create these together so no subnet is left unprotected.",
    (see("group", "Create group and network", "Create the group and a VNet with a web subnet.",
         ["az group create --name rg-web --location eastus",
          "az network vnet create -g rg-web -n vnet-web --address-prefixes 10.50.0.0/16 --subnet-name web --subnet-prefixes 10.50.1.0/24"],
         how="The subnet must be inside the VNet range."),
     task('nsg', 'Create the rules', 'Create nsg-frontend with one rule that allows HTTPS.',
          answers("azure", "az network nsg rule list -g rg-web --nsg-name nsg-frontend", "allow-https", "443"),
          ["az network nsg create -g rg-web -n nsg-frontend",
           "az network nsg rule create -g rg-web --nsg-name nsg-frontend -n allow-https --priority 100 --direction Inbound --access Allow --protocol Tcp --destination-port-ranges 443",
           "az network nsg rule list -g rg-web --nsg-name nsg-frontend"], ['nsg create, nsg rule create, nsg rule list.']),
     task('attach', 'Attach it', 'Associate nsg-frontend with the web subnet.',
          answers("azure", "az network vnet subnet show -g rg-web --vnet-name vnet-web -n web", "nsg-frontend"),
          ["az network vnet subnet update -g rg-web --vnet-name vnet-web -n web --network-security-group nsg-frontend",
           "az network vnet subnet show -g rg-web --vnet-name vnet-web -n web"], ['subnet update --network-security-group, then subnet show.'])),
    ("Two NSG rules conflict. Which wins?",
     ["The higher number", "The lower priority number", "The newer", "Deny always"], 1, "Rules are processed from the lowest number."),
    setup=no_setup, consoles=(_AZ,))


AZURE_ADV = lesson(
    "azure-storage-and-locks", "Azure", "advanced", "Protect storage from exposure and deletion",
    "Create a storage account without public blob access and lock its group against deletion.",
    "Harden the data store first, then stop anyone deleting the group by accident.",
    "A safe with no window, bolted to the floor.",
    "Public blobs leak data and a single group delete removes everything in it.",
    ["storage account | blobs, files, queues and tables", "public access | anonymous reading", "resource lock | blocks delete or change", "role assignment | who may do what, where"],
    "flowchart TB\n  lock[\"CanNotDelete lock\"] --> rg[\"rg-data\"] --> st[\"storage account: HTTPS only, no public blobs\"]\n  rbac[\"role assignments\"] --> rg",
    ["HTTPS only | encrypts in transit | plain text traffic", "no public blobs | no anonymous reading | data leak", "lock | guards against mistakes | one command deletes it all"],
    ["Name taken | storage names are global | choose another", "Delete refused | a lock exists | remove it deliberately", "403 reading blobs | role assignment | grant a data role"],
    "Locks protect the control plane; they are not a backup.",
    (task('account', 'Create it hardened', 'Create stacmedata4821 in rg-data with HTTPS only and no public blobs.',
          answers("azure", "az storage account list", "stacmedata4821"),
          ["az group create --name rg-data --location eastus",
           "az storage account create -g rg-data -n stacmedata4821 --sku Standard_LRS --https-only true --allow-blob-public-access false",
           "az storage account list"], ['group create, then storage account create with the two flags.']),
     task('lock', 'Lock the group', 'Add a CanNotDelete lock to rg-data.',
          answers("azure", "az lock list -g rg-data", "CanNotDelete"),
          ["az lock create --name keep-data --lock-type CanNotDelete -g rg-data",
           "az lock list -g rg-data"], ['az lock create --lock-type CanNotDelete, then az lock list.']),
     see("access", "Review access", "List role assignments.", ["az role assignment list"], how="Who can remove the lock matters.")),
    ("Does a CanNotDelete lock back up data?",
     ["Yes", "No, it only blocks deletion of resources", "Only blobs", "Only nightly"], 1, "Backups are separate."),
    setup=no_setup, consoles=(_AZ,))


AZURE_PROD = lesson(
    "azure-snapshot-before-change", "Azure", "production", "Make a change reversible",
    "Snapshot a production server's disk before a change and lock the group that holds the copy.",
    "Before changing a production machine, take a copy of its disk that cannot be deleted by accident.",
    "Saving the game before the boss fight, on a card nobody can wipe.",
    "A change without a way back turns a mistake into an outage.",
    ["managed disk | a VM's disk", "snapshot | a point-in-time copy of a disk", "change window | the agreed time", "rollback | return to the copy"],
    "flowchart LR\n  vm[\"vm-web01\"] --> disk[\"OS disk\"] --> snap[\"snapshot\"]\n  lock[\"lock\"] --> rg[\"rg-fixitlab-prod\"]\n  rg --- vm\n  rg --- snap",
    ["disk list | finds the right disk | snapshotting the wrong one", "snapshot | way back | rebuild from scratch", "lock | keeps the copy | removed by a cleanup job"],
    ["Snapshot fails | disk name | list disks first", "Rollback slow | practise it | create a disk from the snapshot and swap", "Old snapshots cost money | review dates | expire after the change"],
    "The change record names the snapshot and when it will be removed.",
    (see("vms", "Find the server", "List the virtual machines.", ["az vm list"], how="vm-web01 is the one being changed."),
     see("disk", "Find the disk", "List disks.", ["az disk list"], how="The OS disk of vm-web01 is vm-web01_OsDisk."),
     task('snap', 'Snapshot it', 'Create the snapshot snap-pre-change of the OS disk.',
          answers("azure", "az snapshot list -g rg-fixitlab-prod", "snap-pre-change"),
          ["az snapshot create -g rg-fixitlab-prod -n snap-pre-change --source vm-web01_OsDisk",
           "az snapshot list -g rg-fixitlab-prod"], ['az snapshot create --source DISK']),
     task('lock', 'Protect the copy', 'Lock rg-fixitlab-prod against deletion.',
          answers("azure", "az lock list -g rg-fixitlab-prod", "CanNotDelete"),
          ["az lock create --name keep-rollback --lock-type CanNotDelete -g rg-fixitlab-prod",
           "az lock list -g rg-fixitlab-prod"], ['The same lock command as before.'])),
    ("When do you remove the snapshot?",
     ["Immediately", "After the change is verified and the agreed period passes", "Never", "Before the change"], 1, "It is the way back until then."),
    setup=no_setup, consoles=(_AZ,))


_GCP = ("gcp", "gcp-pga-private-vm-storage")

GCP_BEG = lesson(
    "gcp-disks-and-snapshots", "GCP", "beginner", "Create a disk and back up a server's disk",
    "List instances and disks, add a data disk and snapshot an existing one.",
    "Compute Engine servers use persistent disks that live on their own. A snapshot copies one.",
    "A removable drive and a photocopy of it.",
    "Knowing which disk belongs to which server prevents deleting the wrong one.",
    ["project | the container for resources and billing", "zone | where an instance runs", "persistent disk | storage independent of the VM", "snapshot | incremental copy"],
    "flowchart LR\n  vm[\"web01\"] --> boot[\"disk web01\"] --> snap[\"snapshot\"]\n  data[\"disk data-1\"]",
    ["instance | runs the workload | nothing serves", "disk | holds data | data goes with the VM", "snapshot | restore point | loss is permanent"],
    ["Disk not found | wrong zone | pass --zone", "Unattached disks | gcloud compute disks list | delete after checking", "Quota | project limits | request more"],
    "Schedules create these snapshots automatically in production.",
    (see("look", "Look around", "List instances and disks.", ["gcloud compute instances list", "gcloud compute disks list"],
         how="ATTACHED_TO shows the owner."),
     task('disk', 'Add a data disk', 'Create data-1, 10GB, in us-central1-a.',
          answers("gcp", "gcloud compute disks list", "data-1"),
          ["gcloud compute disks create data-1 --size=10GB --zone=us-central1-a",
           "gcloud compute disks list"], ['gcloud compute disks create NAME --size= --zone=']),
     task('snap', 'Snapshot web01', "Create the snapshot web01-before of web01's disk.",
          answers("gcp", "gcloud compute snapshots list", "web01-before"),
          ["gcloud compute disks snapshot web01 --snapshot-names=web01-before --zone=us-central1-a",
           "gcloud compute snapshots list"], ['gcloud compute disks snapshot DISK --snapshot-names='])),
    ("Is a persistent disk deleted when you stop a VM?",
     ["Yes", "No", "Only boot disks", "Only on weekends"], 1, "Stopping keeps disks, and they are still billed."),
    setup=no_setup, consoles=(_GCP,))


GCP_ADV = lesson(
    "gcp-guardrails", "GCP", "advanced", "Put guardrails around production",
    "Restrict SSH to Google's IAP range, protect a server from deletion and take a database backup.",
    "Small settings stop the large accidents: who can reach SSH, what cannot be deleted, what can be restored.",
    "Seat belts and a spare tyre.",
    "Open SSH and unprotected databases are frequent causes of serious incidents.",
    ["firewall rule | allow or deny traffic in a VPC", "IAP | identity-aware tunnel, source 35.235.240.0/20", "deletion protection | refuses delete", "backup | restorable database copy"],
    "flowchart LR\n  admin --> iap[\"IAP 35.235.240.0/20\"] --> fw[\"firewall\"] --> vm[\"web01: protected\"]\n  sql[\"sql-prod\"] --> bk[\"backup\"]",
    ["source range | limits who reaches SSH | the internet tries passwords", "deletion protection | blocks mistakes | one command removes prod", "backup | recovery | permanent loss"],
    ["SSH fails through IAP | rule and IAM role | allow the range and grant tunnel access", "Delete refused | protection is on | disable deliberately",
     "Backup missing | gcloud sql backups list | schedule automated backups"],
    "Organisation policies enforce these across projects.",
    (task('fw', 'SSH only via IAP', 'Create rule ssh-iap-only on vpc-prod.',
          answers("gcp", "gcloud compute firewall-rules list", "ssh-iap-only"),
          ["gcloud compute firewall-rules create ssh-iap-only --network=vpc-prod --allow=tcp:22 --source-ranges=35.235.240.0/20",
           "gcloud compute firewall-rules list"], ['--source-ranges=35.235.240.0/20']),
     task('protect', 'Protect web01', 'Enable deletion protection on web01.',
          answers("gcp", "gcloud compute instances describe web01", r"(?i)deletion.?protection\W+true"),
          ["gcloud compute instances update web01 --deletion-protection",
           "gcloud compute instances describe web01"], ['instances update --deletion-protection, then describe.']),
     see("backup", "Back up the database", "Take an on-demand backup of sql-prod.", ["gcloud sql instances list", "gcloud sql backups create --instance=sql-prod"],
         how="Do this before any schema change.")),
    ("What is 35.235.240.0/20 used for?",
     ["DNS", "IAP TCP forwarding to your instances", "Public web", "Cloud Storage"], 1, "Allow SSH from it instead of from everywhere."),
    setup=no_setup, consoles=(_GCP,))


TF_PROD = lesson(
    "terraform-hand-off-ownership", "Terraform", "production", "Hand a resource to another team without destroying it",
    "Stop managing a queue in this state while leaving the real queue running.",
    "Removing a resource from state makes Terraform forget it. The real object stays.",
    "Taking a name off your inventory because another department now owns the chair.",
    "Deleting the code alone would plan a destroy of a live queue.",
    ["state rm | forget without destroying", "plan | proof nothing will be destroyed", "ownership | exactly one state manages a resource"],
    "flowchart LR\n  code[\"config without the queue\"] --> tf\n  state[\"state\"] -->|state rm| forgotten[\"no longer tracked\"]\n  queue[\"real queue\"] --- other[\"other team's state\"]",
    ["state | what this code manages | two owners fight", "state rm | releases it | a destroy is planned", "plan review | last safety check | production queue deleted"],
    ["Plan shows destroy | the address is still in state | state rm it", "Removed the wrong address | state list first | import it back",
     "Other team's plan creates a duplicate | they must import | give them the ID"],
    "On Terraform 1.7 and later a removed block with destroy = false records the same hand-off in code.",
    (see("list", "See what is managed", "List the state and plan.", ["terraform state list", "terraform plan"],
         how="The plan wants to destroy the queue that moved away."),
     task("forget", "Release the queue", "Remove aws_sqs_queue.billing_events from state only.", all_tasks("terraform"),
          ["terraform state rm aws_sqs_queue.billing_events", "terraform plan"], ["terraform state rm ADDRESS"]),
     see("confirm", "Confirm", "The state no longer lists it.", ["terraform state list"], how="No destroy is planned.")),
    ("What does terraform state rm do to the real queue?",
     ["Deletes it", "Nothing", "Renames it", "Stops it"], 1, "Only Terraform's record changes."),
    setup=no_setup, cwd="/root/infra", consoles=(("terraform", "tf-state-rm-handoff"),))


LESSONS = (AWS_BEG, AWS_ADV, AWS_PROD, AZURE_INT, AZURE_ADV, AZURE_PROD, GCP_BEG, GCP_ADV, TF_PROD)
