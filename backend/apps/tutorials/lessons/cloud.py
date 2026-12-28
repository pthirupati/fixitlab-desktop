"""AWS, Azure and Google Cloud from their command lines, against the modelled accounts of the graded labs."""
from __future__ import annotations

import json

from .base import Lesson, quiz, run, task
from .util import engine_task, no_setup

# =========================================================================== AWS: public website bucket
_SITE = "acme-marketing-site-prod"
_PAB = "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=false,RestrictPublicBuckets=false"
_POLICY = json.dumps({"Version": "2012-10-17", "Statement": [{"Sid": "PublicReadSite", "Effect": "Allow", "Principal": "*",
                      "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{_SITE}/*"}]})

AWS_S3 = Lesson(
    slug="aws-s3-website-403", tech="AWS", title="A static website answers 403", level="intermediate", minutes=20,
    summary="Check Block Public Access and the bucket policy, then allow public reads and nothing more.",
    simple="S3 stores files in buckets. Anyone may read a file only if the bucket policy allows it and Block Public Access does not override it.",
    analogy="A shop window: the blind must be up, and the sign must say the goods are on display, not for taking.",
    why="Public buckets are both a common outage (403) and a common data leak. The fix must be exact.",
    words=(("bucket", "a container of objects"), ("bucket policy", "JSON rules on who may do what"),
           ("Block Public Access", "a safety switch above the policy"), ("principal", "who the rule is about")),
    diagram="flowchart LR\n  visitor[\"anonymous visitor\"] --> bpa[\"Block Public Access\"]\n  bpa --> pol[\"bucket policy\"]\n  pol --> obj[\"objects\"]",
    parts=(("Block Public Access", "stops accidental exposure", "a mistake in a policy becomes a leak"),
           ("bucket policy", "grants the reads", "everything is private"),
           ("resource ARN", "says which objects", "only part of the site is served")),
    failures=(("403 on every page", "get-public-access-block, get-bucket-policy", "relax only the two policy switches, then fix the policy"),
              ("403 on some pages", "compare the Resource with the object keys", "cover every key the site serves"),
              ("MalformedPolicyDocument", "read the JSON", "fix quotes and commas")),
    real_world="Production sites usually sit behind a CDN so that the bucket itself can stay private.",
    setup=no_setup, consoles=(("aws", "aws-s3-public-site-denied"),),
    steps=(
        run("look", "Read the current settings", "Show the public access block and the policy of the website bucket.",
            [f"aws s3api get-public-access-block --bucket {_SITE}", f"aws s3api get-bucket-policy --bucket {_SITE}"],
            [r"aws\s+s3api\s+get-public-access-block", r"aws\s+s3api\s+get-bucket-policy"],
            how="All four switches are on, and the policy covers only assets/*."),
        task("pab", "Allow a public policy", "Turn off only BlockPublicPolicy and RestrictPublicBuckets on the website bucket.",
             engine_task("aws", "pab"), [f"aws s3api put-public-access-block --bucket {_SITE} --public-access-block-configuration {_PAB}"],
             ["The value is Name=true or Name=false, separated by commas.", "Keep the two ACL switches on."]),
        task("policy", "Fix the policy", f"Write policy.json allowing anyone s3:GetObject on every object of {_SITE}, and apply it.",
             engine_task("aws", "policy", "least-privilege"),
             [f"echo '{_POLICY}' > policy.json", f"aws s3api put-bucket-policy --bucket {_SITE} --policy file:///root/policy.json"],
             ["Resource ends in /* to cover all objects.", "Allow GetObject only, then put-bucket-policy --policy file:///root/policy.json."]),
        quiz("quiz", "Check your understanding", "Which permission does a public read-only website need?",
             ["s3:*", "s3:GetObject on the objects", "s3:ListBucket and s3:PutObject", "iam:PassRole"], 1,
             "Visitors only fetch objects; anything more is exposure."),
    ),
)

# =========================================================================== Azure: stopped is not deallocated
AZURE_COST = Lesson(
    slug="azure-vm-deallocate", tech="Azure", title="Stopped VMs that still cost money", level="beginner", minutes=15,
    summary="Tell stopped from deallocated and release the compute of two idle VMs.",
    simple="A virtual machine can be off but still hold its hardware. Azure keeps charging for compute until the VM is deallocated.",
    analogy="An empty hotel room you have not checked out of is still on your bill.",
    why="Cost reviews often find machines that were shut down from inside the operating system and are still billed.",
    words=(("stopped", "OS is off, hardware still reserved"), ("deallocated", "hardware released, compute not billed"),
           ("managed disk", "storage that is billed either way")),
    diagram="flowchart LR\n  running -->|shutdown in the OS| stopped[\"stopped (billed)\"]\n  running -->|az vm deallocate| dealloc[\"deallocated (compute free)\"]\n  stopped --> dealloc",
    parts=(("compute", "CPU and memory", "the VM cannot run"), ("disk", "keeps the data", "data is lost"),
           ("public IP", "address from outside", "clients cannot connect")),
    failures=(("Bill unchanged after shutdown", "az vm list", "deallocate instead of only shutting down"),
              ("Address changed after start", "check IP allocation", "use a static public IP where it matters"),
              ("Deallocated the wrong VM", "check tags before acting", "start it again and confirm the service")),
    real_world="Confirm owners and tags first: an idle-looking production standby is not waste.",
    setup=no_setup, consoles=(("azure", "az-vm-deallocate-billing"),),
    steps=(
        run("list", "What is running?", "List the virtual machines and their power state.", ["az vm list"], [r"az\s+vm\s+list"],
            how="vm-batch01 is stopped, not deallocated. vm-test02 is running and idle. vm-web01 is production."),
        task("batch", "Release the stopped VM", "Deallocate vm-batch01.", engine_task("azure", "batch"),
             ["az vm deallocate --name vm-batch01"], ["az vm deallocate --name NAME"]),
        task("test", "Release the idle VM", "Deallocate vm-test02 and leave production running.", engine_task("azure", "test", "spend"),
             ["az vm deallocate --name vm-test02"], ["Do not touch vm-web01."]),
        quiz("quiz", "Check your understanding", "Which state stops compute charges?",
             ["Stopped", "Deallocated", "Restarting", "Idle"], 1, "Only deallocation releases the hardware."),
    ),
)

# =========================================================================== GCP: private VM, Google APIs
_LS = "gcloud compute ssh report01 --tunnel-through-iap --command 'gsutil ls gs://fixitlab-prod-assets'"

GCP_PGA = Lesson(
    slug="gcp-private-google-access", tech="GCP", title="A private VM cannot reach Cloud Storage", level="intermediate", minutes=20,
    summary="Reproduce from inside the VM, enable Private Google Access on the subnet and prove it.",
    simple="A VM without a public address cannot reach the internet. Private Google Access lets it still call Google APIs.",
    analogy="An office with no street door can still use the internal passage to the post room.",
    why="Keeping servers private is normal. They still need storage, logging and other APIs.",
    words=(("subnet", "a range of addresses in a VPC network"), ("IAP", "a Google tunnel for SSH without a public address"),
           ("Private Google Access", "subnet setting that reaches Google APIs privately")),
    diagram="flowchart LR\n  you -->|IAP tunnel| vm[\"report01 (no external IP)\"]\n  vm -->|Private Google Access| gcs[\"Cloud Storage\"]",
    parts=(("subnet setting", "opens a path to Google APIs", "API calls time out"),
           ("service account", "identifies the VM", "access denied"), ("IAP rule", "allows SSH from Google's range", "cannot log in")),
    failures=(("Command hangs", "check the subnet's privateIpGoogleAccess", "enable it"),
              ("403 AccessDenied", "check the service account's roles", "grant the narrowest role"),
              ("Someone adds an external IP", "review the change", "remove it; it was never needed")),
    real_world="An external address or a NAT gateway also works, and both give more internet access than the task needs.",
    setup=no_setup, consoles=(("gcp", "gcp-pga-private-vm-storage"),),
    steps=(
        run("list", "Find the VM", "List the instances.", ["gcloud compute instances list"], [r"gcloud\s+compute\s+instances\s+list"],
            how="report01 has no external IP, which is deliberate."),
        task("repro", "Reproduce from inside", "Run gsutil ls on the assets bucket from report01 through IAP.", engine_task("gcp", "reproduce"),
             [_LS], ["gcloud compute ssh NAME --tunnel-through-iap --command '...'", "The command inside is gsutil ls gs://BUCKET."]),
        task("pga", "Open the private path", "Enable Private Google Access on subnet-private.", engine_task("gcp", "pga"),
             ["gcloud compute networks subnets update subnet-private --region=us-central1 --enable-private-ip-google-access"],
             ["gcloud compute networks subnets update NAME --region=REGION --enable-private-ip-google-access"]),
        task("verify", "Prove it", "Run the same listing again.", engine_task("gcp", "verify"), [_LS], ["Same command as before."]),
        quiz("quiz", "Check your understanding", "What does Private Google Access give a VM without an external IP?",
             ["Access to the whole internet", "Access to Google APIs only", "A public address", "SSH from anywhere"], 1,
             "It is a path to Google's APIs and services, nothing else."),
    ),
)

# =========================================================================== GCP: restore from snapshot
GCP_RESTORE = Lesson(
    slug="gcp-snapshot-restore", tech="GCP", title="Restore a corrupted disk from the right snapshot", level="production", minutes=25,
    summary="Pick the newest snapshot from before the damage, swap disks and keep the evidence.",
    simple="A snapshot is a copy of a disk at one moment. Restoring makes a new disk from it; the damaged disk stays for investigation.",
    analogy="Going back to yesterday's saved document while keeping the broken file to see what happened.",
    why="Restoring the newest snapshot blindly can restore the damage too.",
    words=(("snapshot", "point in time copy of a disk"), ("device name", "the name the OS sees"), ("RPO", "how much recent data you can afford to lose")),
    diagram="flowchart LR\n  snap[\"good snapshot\"] --> new[\"restored disk\"]\n  new -->|data1| vm[\"web01\"]\n  bad[\"corrupt disk\"] -.kept.-> evidence",
    parts=(("incident time", "separates good from bad copies", "damaged data is restored"),
           ("new disk", "holds the restored data", "nothing to mount"), ("old disk", "evidence", "the cause cannot be found")),
    failures=(("Corruption returns", "compare snapshot time with the first error", "restore an older snapshot"),
              ("Application cannot find the disk", "lsblk on the VM", "attach with the same device name"),
              ("Old disk deleted", "none", "detach, never delete, until the review is done")),
    real_world="Record the chosen snapshot, its time and the data lost since, and tell the data owner.",
    setup=no_setup, consoles=(("gcp", "gcp-snapshot-restore-corrupt-disk"),),
    steps=(
        run("look", "Choose the copy", "List the snapshots. Errors on app-data began 2026-10-25 01:40.", ["gcloud compute snapshots list"],
            [r"gcloud\s+compute\s+snapshots\s+list"], how="The newest one taken before 01:40 on the 25th is the one from the 24th."),
        task("restore", "Make a disk from it", "Create app-data-restored from that snapshot.", engine_task("gcp", "restore"),
             ["gcloud compute disks create app-data-restored --source-snapshot=app-data-nightly-1024"],
             ["gcloud compute disks create NAME --source-snapshot=SNAPSHOT"]),
        task("swap", "Swap the disks", "Detach app-data from web01 and attach the restored disk as device data1.", engine_task("gcp", "swap"),
             ["gcloud compute instances detach-disk web01 --disk=app-data",
              "gcloud compute instances attach-disk web01 --disk=app-data-restored --device-name=data1"],
             ["Detach first.", "attach-disk needs --device-name=data1."]),
        task("verify", "Look from inside", "Run lsblk on web01.", engine_task("gcp", "verify"),
             ["gcloud compute ssh web01 --command lsblk"], ["gcloud compute ssh NAME --command lsblk"]),
        quiz("quiz", "Check your understanding", "Why keep the corrupted disk?",
             ["To save money", "To investigate the cause", "GCP requires it", "For more IOPS"], 1,
             "It is the only copy of the failure itself."),
    ),
)

LESSONS = (AWS_S3, AZURE_COST, GCP_PGA, GCP_RESTORE)
