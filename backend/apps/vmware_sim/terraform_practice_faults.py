"""Independent Terraform faults for the composed labs (see `practice_kit`). Each owns one `.tf` file and its resources.

The committed configuration matches the state, so applying one fix never changes what another fault left behind."""

from __future__ import annotations

from . import terraform_labs as tl
from .practice_kit import Fault, catalogue
from .terraform_graded import Probe

FAULTS: list[Fault] = []
OFFICE = "198.51.100.0/24"
APPLY = ("__cli__", "terraform apply -auto-approve")


def fault(key, topics, name, symptom, task, look, cause, control, target, fix, pred, keep=None, hcl="", cloud=None):
    """`hcl` is the fault's file; `cloud` creates objects that exist in the account but not in the state."""
    def setup(state, key=key, hcl=hcl, cloud=cloud):
        if hcl:
            state["_tf"]["files"][f"{key}.tf"] = hcl.lstrip()
        if cloud:
            state["_tf"]["cloud"].append(cloud)
    FAULTS.append(Fault(key, tuple(topics.split()), name, symptom, task, setup, lambda s: pred(Probe(s)),
                        (lambda s: keep(Probe(s))) if keep else None, look, cause, control, target, tuple(fix)))


def edit(key, old, new):
    return ("__edit__", f"{key}.tf", old, new)


def append(key, text):
    return ("__append__", f"{key}.tf", text)


def live(p, addr):
    r = p.res(addr)
    return (p.cloud(r["type"], r["id"]) or {}) if r else {}


def settled(p, *addrs):
    """A plan leaves these addresses alone, so the configuration agrees with the state."""
    pl = p.plan()
    if not pl.ok:
        return False, pl.why()
    pending = [a for a in pl.actions() if a in addrs]
    return (not pending), f"terraform plan still proposes changes to {', '.join(pending)}" if pending else ""


def value(addr, attr, test, why):
    def pred(p):
        cur = live(p, addr).get(attr)
        if not (cur is not None and test(cur)):
            return False, why
        return settled(p, addr)
    return pred


def same(addr, was=None):
    def keep(p):
        r = p.res(addr) or p.res(was or addr)
        if not r or r["id"] != tl.baseline_id(p.state, was or addr):
            return False, f"{was or addr} was destroyed or replaced"
        return True, ""
    return keep


def ingress(p, addr, port):
    return sorted({c for r in live(p, addr).get("ingress") or [] if r.get("from_port", 0) <= port <= r.get("to_port", 0)
                   for c in r.get("cidr_blocks") or []})


def sg(name, port, cidr):
    return f'''
resource "aws_security_group" "{name}" {{
  name        = "{name}-sg"
  description = "{name} tier"

  ingress {{
    from_port   = {port}
    to_port     = {port}
    protocol    = "tcp"
    cidr_blocks = ["{cidr}"]
  }}
}}
'''


def db(name, extra):
    return f'''
resource "aws_db_instance" "{name}" {{
  identifier          = "{name}-db"
  engine              = "postgres"
  instance_class      = "db.t3.medium"
  allocated_storage   = 50
  username            = "app"
  password            = "change-me-in-vault"
  skip_final_snapshot = true
{extra}}}
'''


def vm(name, itype, extra=""):
    return f'''
resource "aws_instance" "{name}" {{
  ami           = "ami-0c55b159cbfafe1f0"
  instance_type = "{itype}"
{extra}
  tags = {{
    Name = "{name}"
  }}
}}
'''


# ═══ security groups ═════════════════════════════════════════════════════════
fault("sg_ssh", "security-group vpc security firewall", "SSH is open to the internet", "The scanner reports port 22 of bastion-sg open to 0.0.0.0/0.",
      "Restrict SSH in aws_security_group.bastion to the office range and apply.", "sg_ssh.tf, the ingress block.",
      "The ingress rule for 22 uses 0.0.0.0/0.", "Edit cidr_blocks, then plan and apply.", f"Port 22 only from {OFFICE}.",
      [edit("sg_ssh", '["0.0.0.0/0"]', f'["{OFFICE}"]'), APPLY],
      lambda p: settled(p, "aws_security_group.bastion") if ingress(p, "aws_security_group.bastion", 22) == [OFFICE]
      else (False, "port 22 is not limited to the office range"),
      same("aws_security_group.bastion"), hcl=sg("bastion", 22, "0.0.0.0/0"))

fault("sg_https", "security-group vpc load-balancer alb", "HTTPS is not allowed in", "Clients time out on 443: edge-sg only allows port 80.",
      "Add an ingress rule for TCP 443 from 0.0.0.0/0 to aws_security_group.edge and apply.", "sg_https.tf.", "There is no 443 ingress block.",
      "Add a second ingress block.", "Ingress 443 from anywhere, port 80 kept.",
      [edit("sg_https", 'description = "edge tier"\n', 'description = "edge tier"\n\n  ingress {\n    from_port   = 443\n    to_port     = 443\n'
            '    protocol    = "tcp"\n    cidr_blocks = ["0.0.0.0/0"]\n  }\n'), APPLY],
      lambda p: settled(p, "aws_security_group.edge") if ingress(p, "aws_security_group.edge", 443) == ["0.0.0.0/0"] else (False, "443 is not allowed"),
      lambda p: (bool(ingress(p, "aws_security_group.edge", 80)), "the port 80 rule was removed"), hcl=sg("edge", 80, "0.0.0.0/0"))

# ═══ S3 ══════════════════════════════════════════════════════════════════════
_VER = '''
resource "aws_s3_bucket" "reports" {
  bucket = "fixitlab-reports-prod"
}
'''
fault("s3_versioning", "s3 storage backup", "a bucket has no versioning", "An overwritten report could not be recovered.",
      "Enable versioning on aws_s3_bucket.reports and apply.", "s3_versioning.tf.", "No aws_s3_bucket_versioning resource exists for it.",
      "Add aws_s3_bucket_versioning with a versioning_configuration block.", 'Versioning status "Enabled" for the reports bucket.',
      [append("s3_versioning", '\nresource "aws_s3_bucket_versioning" "reports" {\n  bucket = aws_s3_bucket.reports.id\n'
              '  versioning_configuration {\n    status = "Enabled"\n  }\n}\n'), APPLY],
      lambda p: (any(v.get("bucket") == "fixitlab-reports-prod" and "Enabled" in str(v.get("versioning_configuration"))
                     for v in p.cloud_all("aws_s3_bucket_versioning")), "versioning is not enabled on the reports bucket"),
      same("aws_s3_bucket.reports"), hcl=_VER)

fault("s3_public", "s3 storage security", "a bucket can be made public", "Audit: the invoices bucket has no public access block.",
      "Block all public access on aws_s3_bucket.invoices and apply.", "s3_public.tf.", "No aws_s3_bucket_public_access_block exists.",
      "Add the public access block resource.", "All four block/ignore/restrict settings true.",
      [append("s3_public", '\nresource "aws_s3_bucket_public_access_block" "invoices" {\n  bucket                  = aws_s3_bucket.invoices.id\n'
              '  block_public_acls       = true\n  block_public_policy     = true\n  ignore_public_acls      = true\n'
              '  restrict_public_buckets = true\n}\n'), APPLY],
      lambda p: (any(b.get("bucket") == "fixitlab-invoices-prod" and all(b.get(k) is True for k in (
          "block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets"))
          for b in p.cloud_all("aws_s3_bucket_public_access_block")), "public access is not fully blocked on the invoices bucket"),
      same("aws_s3_bucket.invoices"), hcl='\nresource "aws_s3_bucket" "invoices" {\n  bucket = "fixitlab-invoices-prod"\n}\n')

fault("s3_import", "s3 import state", "a hand-made bucket is unmanaged", "The bucket fixitlab-legacy-media was created by hand.",
      "Bring fixitlab-legacy-media under management as aws_s3_bucket.media with a clean plan, without recreating it.",
      "s3_import.tf is a placeholder for it.", "The bucket exists in the account but not in state or configuration.",
      "Write the resource block, then terraform import.", "aws_s3_bucket.media in state for that bucket and no planned change.",
      [append("s3_import", '\nresource "aws_s3_bucket" "media" {\n  bucket = "fixitlab-legacy-media"\n}\n'),
       ("__cli__", "terraform import aws_s3_bucket.media fixitlab-legacy-media")],
      lambda p: settled(p, "aws_s3_bucket.media") if (p.res("aws_s3_bucket.media") or {}).get("id") == "fixitlab-legacy-media"
      else (False, "aws_s3_bucket.media is not managing fixitlab-legacy-media"),
      lambda p: (p.cloud("aws_s3_bucket", "fixitlab-legacy-media") is not None, "the legacy bucket was deleted"),
      hcl="# Legacy media bucket (fixitlab-legacy-media): created by hand, not yet managed here.\n",
      cloud=("aws_s3_bucket", {"bucket": "fixitlab-legacy-media"}))

# ═══ SQS and CloudWatch ══════════════════════════════════════════════════════
fault("sqs_import", "sqs import state", "a hand-made queue is unmanaged", "The queue billing-events was created in the console.",
      "Manage billing-events as aws_sqs_queue.billing with a clean plan, without recreating it.",
      "sqs_import.tf is a placeholder for it.", "The queue is in the account but not in state.",
      "Write the resource block, then terraform import.", "aws_sqs_queue.billing in state for billing-events, nothing planned.",
      [append("sqs_import", '\nresource "aws_sqs_queue" "billing" {\n  name = "billing-events"\n}\n'),
       ("__cli__", "terraform import aws_sqs_queue.billing billing-events")],
      lambda p: settled(p, "aws_sqs_queue.billing") if (p.res("aws_sqs_queue.billing") or {}).get("id") == "billing-events"
      else (False, "aws_sqs_queue.billing is not managing billing-events"),
      lambda p: (p.cloud("aws_sqs_queue", "billing-events") is not None, "the billing queue was deleted"),
      hcl="# billing-events queue: created in the console, not yet managed here.\n", cloud=("aws_sqs_queue", {"name": "billing-events"}))

fault("sqs_visibility", "sqs monitoring", "messages are processed twice", "Jobs that take 4 minutes are redelivered after 30 seconds.",
      "Set the visibility timeout of aws_sqs_queue.jobs to 300 seconds and apply.", "sqs_visibility.tf.", "visibility_timeout_seconds is 30.",
      "Change the argument, plan, apply.", "visibility_timeout_seconds 300.",
      [edit("sqs_visibility", "= 30\n", "= 300\n"), APPLY],
      value("aws_sqs_queue.jobs", "visibility_timeout_seconds", lambda v: v == 300, "the visibility timeout is not 300"),
      same("aws_sqs_queue.jobs"), hcl='\nresource "aws_sqs_queue" "jobs" {\n  name                       = "render-jobs"\n  visibility_timeout_seconds = 30\n}\n')

fault("sqs_rename", "sqs moved refactor module", "a resource has a meaningless name", "The code calls the orders queue aws_sqs_queue.q1.",
      "Rename it to aws_sqs_queue.orders without destroying the queue (use a moved block), and apply.", "sqs_rename.tf and terraform plan.",
      "The resource label is q1.", "Rename the block and add moved { from, to }.", "State address aws_sqs_queue.orders, same queue.",
      [edit("sqs_rename", '"aws_sqs_queue" "q1"', '"aws_sqs_queue" "orders"'),
       append("sqs_rename", "\nmoved {\n  from = aws_sqs_queue.q1\n  to   = aws_sqs_queue.orders\n}\n"), APPLY],
      lambda p: settled(p, "aws_sqs_queue.orders", "aws_sqs_queue.q1") if p.res("aws_sqs_queue.orders") and not p.res("aws_sqs_queue.q1")
      else (False, "the queue is not tracked as aws_sqs_queue.orders"),
      same("aws_sqs_queue.orders", "aws_sqs_queue.q1"), hcl='\nresource "aws_sqs_queue" "q1" {\n  name = "orders-intake"\n}\n')

fault("sqs_handover", "sqs state removed", "a queue moves to another team", "The partner team now owns the queue partner-feed.",
      "Stop managing aws_sqs_queue.partner without deleting the queue: remove it from state and from the configuration.",
      "sqs_handover.tf and terraform state list.", "This workspace still manages the queue.", "terraform state rm, then delete the block.",
      "Not in state, not in code, queue still in the account.",
      [("__cli__", "terraform state rm aws_sqs_queue.partner"), edit("sqs_handover", 'resource "aws_sqs_queue" "partner" {\n  name = "partner-feed"\n}\n',
                                                                     "# partner-feed is now owned by the partner team.\n")],
      lambda p: (p.res("aws_sqs_queue.partner") is None and '"partner"' not in p.files().get("sqs_handover.tf", ""),
                 "aws_sqs_queue.partner is still managed or declared here"),
      lambda p: (p.cloud("aws_sqs_queue", "partner-feed") is not None, "the queue partner-feed was destroyed"),
      hcl='\nresource "aws_sqs_queue" "partner" {\n  name = "partner-feed"\n}\n')

fault("log_retention", "cloudwatch logs monitoring cost", "logs are kept forever", "The API log group never expires and the bill grows.",
      "Set a 90 day retention on aws_cloudwatch_log_group.api and apply.", "log_retention.tf.", "retention_in_days is 0 (never expire).",
      "Change retention_in_days and apply.", "retention_in_days 90.",
      [edit("log_retention", "retention_in_days = 0", "retention_in_days = 90"), APPLY],
      value("aws_cloudwatch_log_group.api", "retention_in_days", lambda v: v == 90, "retention is not 90 days"),
      same("aws_cloudwatch_log_group.api"), hcl='\nresource "aws_cloudwatch_log_group" "api" {\n  name              = "/prod/api"\n  retention_in_days = 0\n}\n')

fault("log_foreach", "cloudwatch moved refactor loop count", "count-indexed resources must become keyed", "Removing a name from the count list would shift indexes.",
      'Convert aws_cloudwatch_log_group.svc from count to for_each keyed "auth" and "cart" without recreating anything, and apply.',
      "log_foreach.tf and terraform plan.", "The groups are addressed svc[0] and svc[1].", "Use for_each = toset([...]) and two moved blocks.",
      'State addresses svc["auth"] and svc["cart"], same log groups.',
      [edit("log_foreach", 'count = 2\n  name  = "/svc/${["auth", "cart"][count.index]}"', 'for_each = toset(["auth", "cart"])\n  name     = "/svc/${each.key}"'),
       append("log_foreach", '\nmoved {\n  from = aws_cloudwatch_log_group.svc[0]\n  to   = aws_cloudwatch_log_group.svc["auth"]\n}\n\n'
              'moved {\n  from = aws_cloudwatch_log_group.svc[1]\n  to   = aws_cloudwatch_log_group.svc["cart"]\n}\n'), APPLY],
      lambda p: settled(p, 'aws_cloudwatch_log_group.svc["auth"]', 'aws_cloudwatch_log_group.svc["cart"]')
      if all(p.res(f'aws_cloudwatch_log_group.svc["{k}"]') for k in ("auth", "cart")) else (False, "the log groups are not keyed by name"),
      lambda p: (all(p.cloud("aws_cloudwatch_log_group", f"/svc/{k}") is not None for k in ("auth", "cart")), "a service log group was destroyed"),
      hcl='\nresource "aws_cloudwatch_log_group" "svc" {\n  count = 2\n  name  = "/svc/${["auth", "cart"][count.index]}"\n}\n')

# ═══ RDS ═════════════════════════════════════════════════════════════════════
fault("db_protect", "rds database prevent-destroy lifecycle", "a database can be destroyed by a plan", "A colleague nearly ran destroy against the ledger database.",
      "Make Terraform refuse to destroy aws_db_instance.ledger (lifecycle prevent_destroy).", "db_protect.tf.",
      "The resource has no lifecycle protection.", "Add a lifecycle block.", "A destroy plan for the ledger database fails.",
      [edit("db_protect", "skip_final_snapshot = true\n", "skip_final_snapshot = true\n\n  lifecycle {\n    prevent_destroy = true\n  }\n")],
      lambda p: (lambda pl: (pl.rc != 0 and "prevent_destroy" in pl.out and bool(p.res("aws_db_instance.ledger")),
                             "a destroy plan for the ledger database is still accepted"))(p.plan("-destroy -target=aws_db_instance.ledger")),
      same("aws_db_instance.ledger"), hcl=db("ledger", ""))

fault("db_public", "rds database security", "a database is publicly accessible", "crm-db resolves to a public address.",
      "Make aws_db_instance.crm private and apply.", "db_public.tf.", "publicly_accessible is true.", "Change the argument and apply.",
      "publicly_accessible false, database not replaced.",
      [edit("db_public", "publicly_accessible = true", "publicly_accessible = false"), APPLY],
      value("aws_db_instance.crm", "publicly_accessible", lambda v: v is False, "crm-db is still publicly accessible"),
      same("aws_db_instance.crm"), hcl=db("crm", "  publicly_accessible = true\n"))

fault("db_backup", "rds database backup", "a database has no backups", "stock-db cannot be restored: backup retention is 0.",
      "Keep automated backups of aws_db_instance.stock for 7 days and apply.", "db_backup.tf.", "backup_retention_period is 0.",
      "Change the retention and apply.", "backup_retention_period 7.",
      [edit("db_backup", "backup_retention_period = 0", "backup_retention_period = 7"), APPLY],
      value("aws_db_instance.stock", "backup_retention_period", lambda v: v == 7, "backup retention is not 7 days"),
      same("aws_db_instance.stock"), hcl=db("stock", "  backup_retention_period = 0\n"))

# ═══ compute ═════════════════════════════════════════════════════════════════
fault("vm_size", "ec2 instance compute autoscaling", "a server is undersized", "The batch server runs out of memory on a t3.micro.",
      "Change aws_instance.batch to t3.large in place and apply.", "vm_size.tf.", 'instance_type is "t3.micro".',
      "Change instance_type, read the plan, apply.", "t3.large on the same instance.",
      [edit("vm_size", '"t3.micro"', '"t3.large"'), APPLY],
      value("aws_instance.batch", "instance_type", lambda v: v == "t3.large", "the batch server is not a t3.large"),
      same("aws_instance.batch"), hcl=vm("batch", "t3.micro"))

fault("vm_monitoring", "ec2 instance monitoring cloudwatch", "a server has basic monitoring only", "The gateway server has 5 minute metrics.",
      "Enable detailed monitoring on aws_instance.gateway and apply.", "vm_monitoring.tf.", "monitoring is false.", "Set monitoring = true.",
      "monitoring true on the same instance.",
      [edit("vm_monitoring", "monitoring = false", "monitoring = true"), APPLY],
      value("aws_instance.gateway", "monitoring", lambda v: v is True, "detailed monitoring is off"),
      same("aws_instance.gateway"), hcl=vm("gateway", "t3.small", "  monitoring = false\n"))

fault("vm_tags", "tags ec2 cost tagging locals", "a server has no cost tag", "Finance cannot allocate the cost of the mailer server.",
      'Add the tag CostCenter = "platform" to aws_instance.mailer (keep Name) and apply.', "vm_tags.tf, the tags map.",
      "There is no CostCenter tag.", "Add the key to tags and apply.", 'CostCenter "platform" and Name "mailer".',
      [edit("vm_tags", 'Name = "mailer"', 'Name = "mailer"\n    CostCenter = "platform"'), APPLY],
      value("aws_instance.mailer", "tags", lambda v: v.get("CostCenter") == "platform" and v.get("Name") == "mailer", "the tags are not as requested"),
      same("aws_instance.mailer"), hcl=vm("mailer", "t3.nano"))

# ═══ KMS ═════════════════════════════════════════════════════════════════════
_KMS = '\nresource "aws_kms_key" "{n}" {{\n  description         = "{n} encryption key"\n  enable_key_rotation = {r}\n}}\n'
fault("kms_rotation", "kms encryption security", "a key is never rotated", "Audit: the payroll KMS key has rotation off.",
      "Enable key rotation on aws_kms_key.payroll and apply.", "kms_rotation.tf.", "enable_key_rotation is false.", "Set it to true.",
      "enable_key_rotation true on the same key.",
      [edit("kms_rotation", "= false", "= true"), APPLY],
      value("aws_kms_key.payroll", "enable_key_rotation", lambda v: v is True, "key rotation is off"),
      same("aws_kms_key.payroll"), hcl=_KMS.format(n="payroll", r="false"))

fault("kms_alias", "kms encryption", "a key has no alias", "Applications look up alias/exports and it does not exist.",
      "Give aws_kms_key.exports the alias alias/exports and apply.", "kms_alias.tf.", "No aws_kms_alias exists.", "Add aws_kms_alias.",
      "alias/exports pointing at the exports key.",
      [append("kms_alias", '\nresource "aws_kms_alias" "exports" {\n  name          = "alias/exports"\n  target_key_id = aws_kms_key.exports.id\n}\n'), APPLY],
      lambda p: (any(a.get("name") == "alias/exports" and a.get("target_key_id") == (p.res("aws_kms_key.exports") or {}).get("id")
                     for a in p.cloud_all("aws_kms_alias")), "alias/exports does not point at the exports key"),
      same("aws_kms_key.exports"), hcl=_KMS.format(n="exports", r="true"))

# ═══ networking ══════════════════════════════════════════════════════════════
fault("vpc_dns", "vpc dns network", "instances get no DNS names", "Service discovery fails in the data VPC.",
      "Enable DNS hostnames on aws_vpc.data and apply.", "vpc_dns.tf.", "enable_dns_hostnames is false.", "Set it to true.",
      "enable_dns_hostnames true on the same VPC.",
      [edit("vpc_dns", "enable_dns_hostnames = false", "enable_dns_hostnames = true"), APPLY],
      value("aws_vpc.data", "enable_dns_hostnames", lambda v: v is True, "DNS hostnames are off"),
      same("aws_vpc.data"), hcl='\nresource "aws_vpc" "data" {\n  cidr_block           = "10.40.0.0/16"\n  enable_dns_hostnames = false\n}\n')

fault("subnet_public", "subnet vpc network security", "a private subnet hands out public IPs", "Instances in the app subnet received public addresses.",
      "Stop aws_subnet.app from mapping public IPs on launch and apply.", "subnet_public.tf.", "map_public_ip_on_launch is true.",
      "Set it to false.", "map_public_ip_on_launch false on the same subnet.",
      [edit("subnet_public", "= true", "= false"), APPLY],
      value("aws_subnet.app", "map_public_ip_on_launch", lambda v: v is False, "the subnet still maps public IPs"),
      same("aws_subnet.app"), hcl='''
resource "aws_vpc" "apps" {
  cidr_block = "10.41.0.0/16"
}

resource "aws_subnet" "app" {
  vpc_id                  = aws_vpc.apps.id
  cidr_block              = "10.41.1.0/24"
  map_public_ip_on_launch = true
}
''')

fault("route_default", "route vpc network internet", "a public route table has no default route", "The web VPC has a gateway but nothing is routed to it.",
      "Add a 0.0.0.0/0 route via aws_internet_gateway.web to aws_route_table.public and apply.", "route_default.tf.",
      "No aws_route exists.", "Add aws_route.", "Default route in the public route table through the internet gateway.",
      [append("route_default", '\nresource "aws_route" "default" {\n  route_table_id         = aws_route_table.public.id\n'
              '  destination_cidr_block = "0.0.0.0/0"\n  gateway_id             = aws_internet_gateway.web.id\n}\n'), APPLY],
      lambda p: (any(r.get("destination_cidr_block") == "0.0.0.0/0" and r.get("route_table_id") == (p.res("aws_route_table.public") or {}).get("id")
                     and r.get("gateway_id") == (p.res("aws_internet_gateway.web") or {}).get("id") for r in p.cloud_all("aws_route")),
                 "there is no default route via the internet gateway"),
      same("aws_route_table.public"), hcl='''
resource "aws_vpc" "web" {
  cidr_block = "10.42.0.0/16"
}

resource "aws_internet_gateway" "web" {
  vpc_id = aws_vpc.web.id
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.web.id
}
''')

# ═══ outputs ═════════════════════════════════════════════════════════════════
fault("output_add", "output module variables", "a consumer needs an output", "The deploy job reads the output uploads_arn, which does not exist.",
      "Add an output uploads_arn with the ARN of aws_sqs_queue.uploads and apply.", "output_add.tf.", "No output is declared.",
      "Add an output block, apply.", "Output uploads_arn equals the queue ARN.",
      [append("output_add", '\noutput "uploads_arn" {\n  value = aws_sqs_queue.uploads.arn\n}\n'), APPLY],
      lambda p: ((p.tf_state().get("outputs") or {}).get("uploads_arn", {}).get("value") == live(p, "aws_sqs_queue.uploads").get("arn", "?"),
                 "the output uploads_arn does not hold the queue ARN"),
      same("aws_sqs_queue.uploads"), hcl='\nresource "aws_sqs_queue" "uploads" {\n  name = "upload-events"\n}\n')

fault("output_secret", "output sensitive secret security", "an output prints a secret in the clear", "CI logs show the value of the output api_token.",
      "Mark the output api_token as sensitive and apply.", "output_secret.tf.", "The output is not marked sensitive.",
      "Add sensitive = true to the output.", "Output api_token is sensitive and keeps its value.",
      [edit("output_secret", 'value = "tok-9f31c0"\n', 'value     = "tok-9f31c0"\n  sensitive = true\n'), APPLY],
      lambda p: ((p.tf_state().get("outputs") or {}).get("api_token", {}).get("sensitive") is True
                 and p.tf_state()["outputs"]["api_token"].get("value") == "tok-9f31c0", "api_token is not a sensitive output"),
      hcl='\noutput "api_token" {\n  value = "tok-9f31c0"\n}\n')

BY_KEY = catalogue(FAULTS)
