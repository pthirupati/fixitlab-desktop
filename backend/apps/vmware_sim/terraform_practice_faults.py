"""Independent Terraform faults for the composed labs (see `practice_kit`). Each owns one `.tf` file and its resources.

The committed configuration matches the state, so applying one fix never changes what another fault left behind."""

from __future__ import annotations

from . import terraform_labs as tl
from .practice_kit import Fault, catalogue
from .terraform_graded import Probe

FAULTS: list[Fault] = []
OFFICE = "198.51.100.0/24"
APPLY = ("__cli__", "terraform apply -auto-approve")


def fault(key, topics, name, symptom, task, look, cause, control, target, fix, pred, keep=None, hcl="", cloud=None, files=None, world=None):
    """`hcl` is the fault's file, `files` further files; `cloud` creates objects that exist in the account but not in the
    state; `world(state)` changes the built workspace afterwards (changes by hand, other workspaces, other stacks)."""
    def setup(state, key=key, hcl=hcl, cloud=cloud):
        if hcl:
            state["_tf"]["files"][f"{key}.tf"] = hcl.lstrip()
        if cloud:
            state["_tf"]["cloud"].append(cloud)
        state["_tf"]["files"].update(files or {})
        if world:
            state["_tf"]["world"].append(world)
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

# Faults below teach one named topic each; `TOPICS` says which lab series plants which.
def cfg(p):
    from . import terraform_core as core
    return core.load_config(p.files())


def declares(p, kind, rtype):
    """The root configuration has a data source (`data`) or resource of this type."""
    c = cfg(p)
    store = c.root.data if kind == "data" else c.root.resources
    return any(b.type == rtype for b in store.values())


def both(*checks):
    for ok, why in checks:
        if not ok:
            return False, why
    return True, ""


def target(addr):
    return ("__cli__", f"terraform apply -target={addr} -auto-approve")


def by_hand(rtype, rid, **changes):
    def world(state):
        tl.cloud_of(state).mutate(rtype, rid, **changes)
    return world


# ═══ variables ═══════════════════════════════════════════════════════════════
fault("var_value", "variables", "a tfvars value overrides the log retention", "The worker log group only keeps one day of logs.",
      "Keep /prod/worker logs for 30 days by correcting the variable value, and apply.", "var_value.tf and var_value.auto.tfvars.",
      "An auto.tfvars file sets worker_log_days to 1, which overrides the default.", "Change the value in the tfvars file, plan, apply.",
      "retention_in_days 30, still set through var.worker_log_days.",
      [("__edit__", "var_value.auto.tfvars", "= 1\n", "= 30\n"), APPLY],
      lambda p: both(("var.worker_log_days" in p.files().get("var_value.tf", ""), "the retention must still come from var.worker_log_days"),
                     value("aws_cloudwatch_log_group.worker", "retention_in_days", lambda v: v == 30, "retention is not 30 days")(p)),
      same("aws_cloudwatch_log_group.worker"),
      hcl='variable "worker_log_days" {\n  type    = number\n  default = 30\n}\n\nresource "aws_cloudwatch_log_group" "worker" {\n'
          '  name              = "/prod/worker"\n  retention_in_days = var.worker_log_days\n}\n',
      files={"var_value.auto.tfvars": "worker_log_days = 1\n"})

fault("var_validation", "variables", "a variable accepts any instance size", "Someone applied the renderer with a 96 vCPU instance type.",
      "Make variable renderer_type reject anything outside the t3 family with a validation block.", "var_validation.tf.",
      "The variable has no validation block.", "Add validation { condition, error_message } using startswith or regex.",
      'A plan with -var renderer_type=m5.24xlarge fails; the normal plan stays clean.',
      [("__edit__", "var_validation.tf", '  default = "t3.small"\n', '  default = "t3.small"\n\n  validation {\n'
        '    condition     = startswith(var.renderer_type, "t3.")\n    error_message = "Only t3 instance types are allowed."\n  }\n')],
      lambda p: both((not p.plan("-var renderer_type=m5.24xlarge").ok, "a plan with -var renderer_type=m5.24xlarge is still accepted"),
                     (p.plan("-var renderer_type=t3.large").ok, "a t3 type must still be accepted"),
                     settled(p, "aws_instance.renderer")),
      same("aws_instance.renderer"),
      hcl='variable "renderer_type" {\n  type    = string\n  default = "t3.small"\n}\n' + vm("renderer", "PLACEHOLDER").replace('"PLACEHOLDER"', "var.renderer_type"))

fault("var_sensitive", "variables", "a password variable is not sensitive", "The database password variable is printed by terraform console and outputs.",
      "Mark variable billing_password as sensitive.", "var_sensitive.tf.", "The variable has no sensitive argument.",
      "Add sensitive = true to the variable block.", "variable billing_password is sensitive and the database is unchanged.",
      [("__edit__", "var_sensitive.tf", "type    = string\n", "type    = string\n  sensitive = true\n")],
      lambda p: both((getattr(cfg(p).root.variables.get("billing_password"), "sensitive", False), "variable billing_password is not sensitive"),
                     settled(p, "aws_db_instance.billing")),
      same("aws_db_instance.billing"),
      hcl='variable "billing_password" {\n  type    = string\n  default = "change-me-in-vault"\n}\n'
          + db("billing", "").replace('"change-me-in-vault"', "var.billing_password"))

fault("var_extract", "variables", "a server size is hard-coded", "Each environment needs its own runner size but it is typed into the resource.",
      'Declare variable runner_type (default "t3.medium") and use it for aws_instance.runner.', "var_extract.tf.",
      "instance_type is a literal.", "Add a variable block and set instance_type = var.runner_type.",
      "The plan is clean by default and -var runner_type=t3.large resizes only the runner.",
      [("__edit__", "var_extract.tf", 'instance_type = "t3.medium"', "instance_type = var.runner_type"),
       append("var_extract", '\nvariable "runner_type" {\n  type    = string\n  default = "t3.medium"\n}\n'), APPLY],
      lambda p: both(("runner_type" in cfg(p).root.variables, "there is no variable runner_type"),
                     ("aws_instance.runner" in p.plan("-var runner_type=t3.large").actions("update"), "changing runner_type does not change the runner"),
                     settled(p, "aws_instance.runner")),
      same("aws_instance.runner"), hcl=vm("runner", "t3.medium"))

# ═══ modules ═════════════════════════════════════════════════════════════════
def module_files(path, resource):
    return {f"modules/{path}/variables.tf": 'variable "name" {\n  type = string\n}\n',
            f"modules/{path}/main.tf": resource}


_QUEUE_MOD = ('resource "aws_sqs_queue" "this" {\n  name                       = var.name\n'
              '  visibility_timeout_seconds = var.visibility\n}\n')
_QUEUE_VARS = 'variable "name" {\n  type = string\n}\n\nvariable "visibility" {\n  type    = number\n  default = 30\n}\n'


def queue_mod(path):
    return {f"modules/{path}/variables.tf": _QUEUE_VARS, f"modules/{path}/main.tf": _QUEUE_MOD}


fault("mod_input", "modules", "a module is called with the wrong input", "Report jobs are redelivered while they still run.",
      "Pass a visibility of 120 seconds to module reports and apply.", "mod_input.tf and modules/report_queue/.",
      "module reports passes visibility = 30.", "Change the module argument, not the module, then apply.",
      "module.reports.aws_sqs_queue.this has a 120 second visibility timeout.",
      [("__edit__", "mod_input.tf", "visibility = 30", "visibility = 120"), APPLY],
      value("module.reports.aws_sqs_queue.this", "visibility_timeout_seconds", lambda v: v == 120, "the reports queue does not have 120 seconds"),
      same("module.reports.aws_sqs_queue.this"),
      hcl='module "reports" {\n  source     = "./modules/report_queue"\n  name       = "report-jobs"\n  visibility = 30\n}\n',
      files=queue_mod("report_queue"))

fault("mod_output", "modules", "a module does not expose its queue ARN", "The deploy job needs the audit queue ARN, which is locked inside a module.",
      "Expose the queue ARN from module audit and publish it as root output audit_queue_arn.", "mod_output.tf and modules/audit_queue/.",
      "The child module declares no output, so the root cannot read it.",
      "Add an output in the module, an output in the root that reads module.audit.<name>, and apply.",
      "Root output audit_queue_arn equals the module's queue ARN.",
      [("__append__", "modules/audit_queue/main.tf", '\noutput "arn" {\n  value = aws_sqs_queue.this.arn\n}\n'),
       append("mod_output", '\noutput "audit_queue_arn" {\n  value = module.audit.arn\n}\n'), APPLY],
      lambda p: (live(p, "module.audit.aws_sqs_queue.this").get("arn") is not None
                 and (p.tf_state().get("outputs") or {}).get("audit_queue_arn", {}).get("value") == live(p, "module.audit.aws_sqs_queue.this").get("arn"),
                 "the root output audit_queue_arn does not hold the module's queue ARN"),
      same("module.audit.aws_sqs_queue.this"),
      hcl='module "audit" {\n  source = "./modules/audit_queue"\n  name   = "audit-events"\n}\n', files=queue_mod("audit_queue"))

fault("mod_reuse", "modules", "a second queue was never created from the module", "The exports worker has no dead letter queue.",
      'Call the module in modules/export_queue a second time, as module exports_dlq with name "exports-dlq", and apply.',
      "mod_reuse.tf.", "The module is only called once.", "Add a second module block with the same source, run terraform init, apply.",
      "module.exports_dlq manages a queue named exports-dlq; module.exports is unchanged.",
      [append("mod_reuse", '\nmodule "exports_dlq" {\n  source = "./modules/export_queue"\n  name   = "exports-dlq"\n}\n'),
       ("__cli__", "terraform init"), APPLY],
      lambda p: (live(p, "module.exports_dlq.aws_sqs_queue.this").get("name") == "exports-dlq", "module exports_dlq has not created exports-dlq"),
      same("module.exports.aws_sqs_queue.this"),
      hcl='module "exports" {\n  source = "./modules/export_queue"\n  name   = "exports"\n}\n', files=queue_mod("export_queue"))

fault("mod_variable", "modules", "a module hard-codes its log retention", "Payment service logs vanish after a day.",
      "Make retention an input of modules/service_logs, pass 30 from module payments and apply.", "mod_variable.tf and modules/service_logs/.",
      "The module sets retention_in_days = 1 itself.", "Add a variable to the module, use it, and pass it from the module block.",
      "module.payments keeps 30 days, through a module variable.",
      [("__edit__", "modules/service_logs/main.tf", "retention_in_days = 1", "retention_in_days = var.retention_days"),
       ("__append__", "modules/service_logs/variables.tf", '\nvariable "retention_days" {\n  type = number\n}\n'),
       ("__edit__", "mod_variable.tf", 'name   = "/prod/payments"\n', 'name   = "/prod/payments"\n  retention_days = 30\n'), APPLY],
      lambda p: both((len(getattr(cfg(p).modules.get("modules/service_logs"), "variables", {})) >= 2, "the module has no retention input"),
                     ("30" in p.files().get("mod_variable.tf", ""), "the value must be passed by the caller"),
                     value("module.payments.aws_cloudwatch_log_group.this", "retention_in_days", lambda v: v == 30, "retention is not 30 days")(p)),
      same("module.payments.aws_cloudwatch_log_group.this"),
      hcl='module "payments" {\n  source = "./modules/service_logs"\n  name   = "/prod/payments"\n}\n',
      files=module_files("service_logs", 'resource "aws_cloudwatch_log_group" "this" {\n  name              = var.name\n  retention_in_days = 1\n}\n'))

# ═══ data sources ════════════════════════════════════════════════════════════
def _golden(state):
    state["tfw"]["ami_registry"] = tl.ami_registry(True)


fault("ds_ami", "data-sources", "a server pins an old image ID", "The web server still boots last month's golden image.",
      "Look the newest self-owned app-golden-* image up with a data source, use it for aws_instance.golden and apply.", "ds_ami.tf.",
      "The ami argument is a literal old ID.", 'Add data "aws_ami" with most_recent, owners and a name filter; reference its id.',
      "The server runs the newest golden image, found by the data source.",
      [("__edit__", "ds_ami.tf", f'"{tl.OLD_AMI}"', "data.aws_ami.golden.id"),
       append("ds_ami", '\ndata "aws_ami" "golden" {\n  most_recent = true\n  owners      = ["self"]\n\n  filter {\n'
              '    name   = "name"\n    values = ["app-golden-*"]\n  }\n}\n'), APPLY],
      lambda p: both((declares(p, "data", "aws_ami"), "no aws_ami data source is declared"),
                     ("data.aws_ami" in p.files().get("ds_ami.tf", ""), "the server does not use the data source"),
                     value("aws_instance.golden", "ami", lambda v: v == tl.NEW_AMI, "the server is not on the newest golden image")(p)),
      hcl=vm("golden", "t3.micro").replace('"ami-0c55b159cbfafe1f0"', f'"{tl.OLD_AMI}"'), world=_golden)

fault("ds_vpc", "data-sources", "a security group ignores the shared VPC", "internal-sg was created in the default network, not the shared one.",
      'Find the existing VPC tagged Name "shared-services" with a data source and put aws_security_group.internal in it.', "ds_vpc.tf.",
      "The group has no vpc_id; the VPC belongs to another team, so it must be read, not managed.",
      'Add data "aws_vpc" filtered by tags, set vpc_id from it, apply.', "internal-sg is in the shared-services VPC.",
      [("__edit__", "ds_vpc.tf", 'description = "internal tier"\n', 'description = "internal tier"\n  vpc_id      = data.aws_vpc.shared.id\n'),
       append("ds_vpc", '\ndata "aws_vpc" "shared" {\n  tags = {\n    Name = "shared-services"\n  }\n}\n'), APPLY],
      lambda p: both((declares(p, "data", "aws_vpc"), "no aws_vpc data source is declared"),
                     (live(p, "aws_security_group.internal").get("vpc_id") in
                      [v["id"] for v in p.cloud_all("aws_vpc") if (v.get("tags") or {}).get("Name") == "shared-services"],
                      "internal-sg is not in the shared-services VPC"), settled(p, "aws_security_group.internal")),
      lambda p: (any((v.get("tags") or {}).get("Name") == "shared-services" for v in p.cloud_all("aws_vpc")), "the shared VPC was destroyed"),
      hcl=sg("internal", 8080, "10.0.0.0/8"), cloud=("aws_vpc", {"cidr_block": "10.99.0.0/16", "tags": {"Name": "shared-services"}}))

_ACCT = "123456789012"
fault("ds_identity", "data-sources", "a bucket name carries a placeholder account ID", "The access log bucket is named after account 000000000000.",
      "Read the account ID with data aws_caller_identity and name the bucket fixitlab-access-<account id>.", "ds_identity.tf.",
      "The account ID is typed in by hand and wrong.", 'Add data "aws_caller_identity" and interpolate its account_id.',
      "The bucket name ends in this account's ID.",
      [("__edit__", "ds_identity.tf", "000000000000", "${data.aws_caller_identity.current.account_id}"),
       append("ds_identity", '\ndata "aws_caller_identity" "current" {}\n'), APPLY],
      lambda p: both((declares(p, "data", "aws_caller_identity"), "no aws_caller_identity data source is declared"),
                     (live(p, "aws_s3_bucket.access").get("bucket") == f"fixitlab-access-{_ACCT}", "the bucket name does not carry the account ID"),
                     settled(p, "aws_s3_bucket.access")),
      hcl='resource "aws_s3_bucket" "access" {\n  bucket = "fixitlab-access-000000000000"\n}\n')

fault("ds_queue", "data-sources", "an output hard-codes another team's queue ARN", "Publishers get AccessDenied: the events ARN output names the wrong account.",
      "Make output events_queue_arn read the ARN of the existing queue platform-events through a data source (do not manage the queue).",
      "ds_queue.tf.", "The ARN is a typed string.", 'Add data "aws_sqs_queue" by name and use its arn.',
      "Output events_queue_arn is the real queue's ARN and the queue is not in this state.",
      [("__edit__", "ds_queue.tf", '"arn:aws:sqs:us-east-1:000000000000:platform-events"', "data.aws_sqs_queue.events.arn"),
       append("ds_queue", '\ndata "aws_sqs_queue" "events" {\n  name = "platform-events"\n}\n'), APPLY],
      lambda p: both((declares(p, "data", "aws_sqs_queue"), "no aws_sqs_queue data source is declared"),
                     ((p.tf_state().get("outputs") or {}).get("events_queue_arn", {}).get("value")
                      == (p.cloud("aws_sqs_queue", "platform-events") or {}).get("arn", "?"), "the output is not the real queue ARN")),
      lambda p: (p.cloud("aws_sqs_queue", "platform-events") is not None, "the platform-events queue was destroyed"),
      hcl='output "events_queue_arn" {\n  value = "arn:aws:sqs:us-east-1:000000000000:platform-events"\n}\n',
      cloud=("aws_sqs_queue", {"name": "platform-events"}))

# ═══ remote backend ══════════════════════════════════════════════════════════
STATE_BUCKET = "fixitlab-tfstate-prod"


def _state_store(state):
    remote = state["tfw"]["remote"]
    remote["buckets"].setdefault(STATE_BUCKET, {"objects": {}})
    remote["tables"]["terraform-locks"] = {"for": STATE_BUCKET}


def _in_s3(p):
    b = p.backend()
    return both((b.get("type") == "s3" and b.get("bucket") == STATE_BUCKET, f"state is not in the S3 bucket {STATE_BUCKET}"),
                (b.get("encrypt") is True, "the backend does not encrypt the state"),
                (b.get("dynamodb_table") == "terraform-locks", "the backend does not lock with table terraform-locks"),
                (bool(p.addrs()), "the state was not migrated: the new backend is empty"))


fault("be_migrate", "remote-backend", "state sits on one laptop", "Two engineers overwrote each other: the state file is local.",
      f"Move the state to the S3 bucket {STATE_BUCKET} (encrypted, locked with DynamoDB table terraform-locks) without losing it.",
      "be_migrate.tf.", "No backend is configured, so state is a local file.",
      'Add terraform { backend "s3" {...} } and run terraform init -migrate-state.',
      f'bucket {STATE_BUCKET}, key app/terraform.tfstate, region us-east-1, encrypt true, dynamodb_table terraform-locks.',
      [append("be_migrate", '\nterraform {\n  backend "s3" {\n    bucket         = "' + STATE_BUCKET + '"\n    key            = "app/terraform.tfstate"\n'
              '    region         = "us-east-1"\n    encrypt        = true\n    dynamodb_table = "terraform-locks"\n  }\n}\n'),
       ("__cli__", "terraform init -migrate-state")],
      _in_s3, lambda p: (bool(p.addrs()), "the state was lost"),
      hcl=f"# State backend: still local. The bucket {STATE_BUCKET} and lock table terraform-locks already exist.\n", world=_state_store)

fault("be_versioning", "remote-backend", "the state history bucket is not versioned", "A broken state file could not be rolled back.",
      "Enable versioning on aws_s3_bucket.state_history (the bucket that stores state backups) and apply.", "be_versioning.tf.",
      "The bucket has no aws_s3_bucket_versioning resource.", "Add the versioning resource with status Enabled.",
      "Versioning is Enabled on fixitlab-tfstate-history.",
      [append("be_versioning", '\nresource "aws_s3_bucket_versioning" "state_history" {\n  bucket = aws_s3_bucket.state_history.id\n'
              '  versioning_configuration {\n    status = "Enabled"\n  }\n}\n'), APPLY],
      lambda p: (any(v.get("bucket") == "fixitlab-tfstate-history" and "Enabled" in str(v.get("versioning_configuration"))
                     for v in p.cloud_all("aws_s3_bucket_versioning")), "versioning is not enabled on the state history bucket"),
      same("aws_s3_bucket.state_history"), hcl='resource "aws_s3_bucket" "state_history" {\n  bucket = "fixitlab-tfstate-history"\n}\n')

fault("be_public", "remote-backend", "a state bucket can be made public", "Audit: the bucket holding shared state has no public access block.",
      "Block all public access on aws_s3_bucket.shared_state and apply.", "be_public.tf.", "State holds secrets and nothing stops a public ACL or policy.",
      "Add aws_s3_bucket_public_access_block.", "All four settings true for fixitlab-tfstate-shared.",
      [append("be_public", '\nresource "aws_s3_bucket_public_access_block" "shared_state" {\n  bucket                  = aws_s3_bucket.shared_state.id\n'
              '  block_public_acls       = true\n  block_public_policy     = true\n  ignore_public_acls      = true\n'
              '  restrict_public_buckets = true\n}\n'), APPLY],
      lambda p: (any(b.get("bucket") == "fixitlab-tfstate-shared" and all(b.get(k) is True for k in (
          "block_public_acls", "block_public_policy", "ignore_public_acls", "restrict_public_buckets"))
          for b in p.cloud_all("aws_s3_bucket_public_access_block")), "public access is not fully blocked on the shared state bucket"),
      same("aws_s3_bucket.shared_state"), hcl='resource "aws_s3_bucket" "shared_state" {\n  bucket = "fixitlab-tfstate-shared"\n}\n')

_NET_BUCKET, _NET_KEY = "fixitlab-tfstate-network", "network/terraform.tfstate"


def _network_stack(state):
    sid, _ = tl.cloud_of(state).create("aws_subnet", {"vpc_id": "vpc-0network", "cidr_block": "10.80.1.0/24"}, "network.app")
    obj = dict(cli_state(), serial=4, outputs={"app_subnet_id": {"value": sid, "type": "string"}})
    state["tfw"]["remote"]["buckets"][_NET_BUCKET] = {"objects": {_NET_KEY: obj}}


def cli_state():
    from . import terraform_cli
    return terraform_cli.empty_state()


fault("be_remote_state", "remote-backend", "a server uses a stale subnet ID", "The reporter server sits in a retired subnet.",
      f"Read app_subnet_id from the network stack's remote state (s3://{_NET_BUCKET}/{_NET_KEY}) and place aws_instance.reporter there.",
      "be_remote_state.tf.", "subnet_id is a copied literal; the network team publishes the current one as a state output.",
      'Add data "terraform_remote_state" with backend s3 and use its outputs.', "The reporter runs in the subnet the network stack outputs.",
      [("__edit__", "be_remote_state.tf", '"subnet-0retired"', "data.terraform_remote_state.network.outputs.app_subnet_id"),
       append("be_remote_state", '\ndata "terraform_remote_state" "network" {\n  backend = "s3"\n  config = {\n    bucket = "' + _NET_BUCKET +
              '"\n    key    = "' + _NET_KEY + '"\n    region = "us-east-1"\n  }\n}\n'), APPLY],
      lambda p: both((declares(p, "data", "terraform_remote_state"), "the network stack's state is not read"),
                     (live(p, "aws_instance.reporter").get("subnet_id") in [s["id"] for s in p.cloud_all("aws_subnet") if s.get("cidr_block") == "10.80.1.0/24"],
                      "the reporter is not in the network stack's app subnet"), settled(p, "aws_instance.reporter")),
      hcl=vm("reporter", "t3.micro", '  subnet_id     = "subnet-0retired"\n'), world=_network_stack)

# ═══ workspaces ══════════════════════════════════════════════════════════════
def _queue_in(name, label, prefix):
    return f'resource "aws_sqs_queue" "{label}" {{\n  name = "{prefix}-${{terraform.workspace}}"\n}}\n'


fault("ws_new", "workspaces", "there is no staging copy of the jobs queue", "QA needs a staging queue that does not share state with this one.",
      "Create workspace staging and deploy only aws_sqs_queue.ws_jobs in it; then select default again.", "ws_new.tf and terraform workspace list.",
      "Only the default workspace exists.", "terraform workspace new staging, apply with -target, then workspace select default.",
      "State of workspace staging holds queue jobs-staging; jobs-default is unchanged.",
      [("__cli__", "terraform workspace new staging"), target("aws_sqs_queue.ws_jobs"), ("__cli__", "terraform workspace select default")],
      lambda p: both(((p.res("aws_sqs_queue.ws_jobs", "staging") or {}).get("id") == "jobs-staging", "workspace staging does not hold jobs-staging"),
                     (p.tfw["workspace"] == "default", "select the default workspace again")),
      lambda p: (p.cloud("aws_sqs_queue", "jobs-default") is not None, "the default queue was destroyed"),
      hcl=_queue_in("jobs", "ws_jobs", "jobs"))


def _preview(state):
    from . import terraform_cli
    for cmd in ("terraform workspace new preview", "terraform apply -target=aws_sqs_queue.ws_cache -auto-approve", "terraform workspace select default"):
        rc, out = terraform_cli.run(state, cmd)
        if rc:
            raise RuntimeError(f"{cmd}: {out}")
    state["tfw"]["audit"] = terraform_cli.fresh_world()["audit"]
    state["tfw"]["history"] = []


fault("ws_cleanup", "workspaces", "a finished preview workspace still runs", "The preview environment ended last week and still costs money.",
      "Destroy what workspace preview manages, then delete the workspace; keep the default one.", "terraform workspace list, ws_cleanup.tf.",
      "Workspace preview still holds cache-preview.", "Select preview, destroy its queue, select default, workspace delete preview.",
      "No preview workspace and no cache-preview queue; cache-default remains.",
      [("__cli__", "terraform workspace select preview"), ("__cli__", "terraform destroy -target=aws_sqs_queue.ws_cache -auto-approve"),
       ("__cli__", "terraform workspace select default"), ("__cli__", "terraform workspace delete preview")],
      lambda p: both((p.cloud("aws_sqs_queue", "cache-preview") is None, "the preview queue still exists"),
                     ("preview" not in p.tfw["workspaces"] and not any(k.startswith("env:/preview/") for b in p.tfw["remote"]["buckets"].values()
                                                                      for k, v in b["objects"].items() if v.get("resources")),
                      "workspace preview still exists")),
      lambda p: (p.cloud("aws_sqs_queue", "cache-default") is not None, "the default workspace's queue was destroyed"),
      hcl=_queue_in("cache", "ws_cache", "cache"), world=_preview)

fault("ws_tag", "workspaces", "the environment tag is hard-coded", "Resources from every workspace are tagged Environment=dev.",
      "Tag aws_instance.tagged with the current workspace name instead of a literal, and apply.", "ws_tag.tf.",
      'Environment is the literal "dev".', "Use terraform.workspace in the tags map.", "Environment tag follows terraform.workspace.",
      [("__edit__", "ws_tag.tf", 'Environment = "dev"', "Environment = terraform.workspace"), APPLY],
      lambda p: both(("terraform.workspace" in p.files().get("ws_tag.tf", ""), "the tag does not come from terraform.workspace"),
                     value("aws_instance.tagged", "tags", lambda v: v.get("Environment") == "default", "the Environment tag is not the workspace name")(p)),
      same("aws_instance.tagged"), hcl=vm("tagged", "t3.nano").replace('Name = "tagged"', 'Name = "tagged"\n    Environment = "dev"'))

fault("ws_size", "workspaces", "the default workspace falls back to the smallest size", "The indexer is throttled: it runs as t3.micro.",
      "Give the default workspace t3.medium in the per-workspace size map and apply.", "ws_size.tf.",
      "local.indexer_sizes has no entry for default, so lookup() returns its fallback.", "Add default to the map; keep the lookup by terraform.workspace.",
      "The indexer is a t3.medium chosen by workspace.",
      [("__edit__", "ws_size.tf", '    prod = "t3.large"\n', '    prod    = "t3.large"\n    default = "t3.medium"\n'), APPLY],
      lambda p: both(("terraform.workspace" in p.files().get("ws_size.tf", ""), "the size must still depend on the workspace"),
                     value("aws_instance.indexer", "instance_type", lambda v: v == "t3.medium", "the indexer is not a t3.medium")(p)),
      same("aws_instance.indexer"),
      hcl='locals {\n  indexer_sizes = {\n    prod = "t3.large"\n  }\n}\n'
          + vm("indexer", "PLACEHOLDER").replace('"PLACEHOLDER"', 'lookup(local.indexer_sizes, terraform.workspace, "t3.micro")'))

# ═══ drift ═══════════════════════════════════════════════════════════════════
# Each reference fix applies with -target, so undoing one change made by hand does not silently undo another.
_OPS_RULES = [{"from_port": 22, "to_port": 22, "protocol": "tcp", "cidr_blocks": [OFFICE], "description": "", "security_groups": []},
              {"from_port": 3389, "to_port": 3389, "protocol": "tcp", "cidr_blocks": ["0.0.0.0/0"], "description": "", "security_groups": []}]


def _open_rdp(state):
    cloud = tl.cloud_of(state)
    for sgid, _attrs in cloud.find("aws_security_group", name="ops-sg"):
        cloud.mutate("aws_security_group", sgid, ingress=_OPS_RULES)


fault("drift_sg", "drift", "a port was opened by hand", "Someone added RDP from anywhere to ops-sg in the console.",
      "Bring aws_security_group.ops back to what the code declares.", "terraform plan, at aws_security_group.ops.", "The live group has a rule the code does not.",
      "Read the plan, then apply it for the group.", "No 3389 rule; port 22 from the office stays.",
      [target("aws_security_group.ops")],
      lambda p: both((not ingress(p, "aws_security_group.ops", 3389), "port 3389 is still open"), settled(p, "aws_security_group.ops")),
      lambda p: (ingress(p, "aws_security_group.ops", 22) == [OFFICE], "the office SSH rule was lost"),
      hcl=sg("ops", 22, OFFICE), world=_open_rdp)

fault("drift_size", "drift", "an emergency resize is not in the code", "An on-call engineer resized the queue worker to t3.large; the next apply would shrink it.",
      "Make the code match the live size of aws_instance.consumer without resizing it.", "terraform plan, at aws_instance.consumer.",
      "The live server is t3.large and drift_size.tf still says t3.small.", "Change instance_type in code; the plan should then be empty.",
      "Code and server both t3.large.",
      [("__edit__", "drift_size.tf", '"t3.small"', '"t3.large"')],
      (lambda p: both((all(i.get("instance_type") == "t3.large" for i in p.cloud_all("aws_instance") if (i.get("tags") or {}).get("Name") == "consumer"),
                                     "the live consumer was shrunk again"), settled(p, "aws_instance.consumer"))),
      same("aws_instance.consumer"), hcl=vm("consumer", "t3.small"),
      world=lambda s: [tl.cloud_of(s).mutate("aws_instance", i, instance_type="t3.large")
                       for i, a in tl.cloud_of(s).find("aws_instance") if (a.get("tags") or {}).get("Name") == "consumer"])

fault("drift_deleted", "drift", "a managed queue was deleted by hand", "Publishing to billing-retries fails: the queue no longer exists.",
      "Restore the queue aws_sqs_queue.retries from code.", "terraform plan, at aws_sqs_queue.retries.", "State still lists it, the account does not.",
      "Plan shows it must be created; apply it.", "billing-retries exists again and the plan is clean.",
      [target("aws_sqs_queue.retries")],
      lambda p: both((p.cloud("aws_sqs_queue", "billing-retries") is not None, "billing-retries does not exist"), settled(p, "aws_sqs_queue.retries")),
      hcl='resource "aws_sqs_queue" "retries" {\n  name = "billing-retries"\n}\n',
      world=lambda s: tl.cloud_of(s).delete("aws_sqs_queue", "billing-retries"))

fault("drift_retention", "drift", "log retention was lowered by hand", "The security log group now keeps one day instead of 90.",
      "Restore the retention declared for aws_cloudwatch_log_group.security.", "terraform plan, at aws_cloudwatch_log_group.security.", "The setting was changed in the console.",
      "Read the plan, apply it for the log group.", "retention_in_days 90.",
      [target("aws_cloudwatch_log_group.security")],
      value("aws_cloudwatch_log_group.security", "retention_in_days", lambda v: v == 90, "retention is not 90 days"),
      same("aws_cloudwatch_log_group.security"),
      hcl='resource "aws_cloudwatch_log_group" "security" {\n  name              = "/prod/security"\n  retention_in_days = 90\n}\n',
      world=by_hand("aws_cloudwatch_log_group", "/prod/security", retention_in_days=1))

# ═══ providers ═══════════════════════════════════════════════════════════════
def _regional(key, alias, region, rtype, label, name_attr, name, what, symptom, task):
    block = f'\nprovider "aws" {{\n  alias  = "{alias}"\n  region = "{region}"\n}}\n\nresource "{rtype}" "{label}" {{\n' \
            f'  provider = aws.{alias}\n  {name_attr} = "{name}"\n}}\n'
    fault(key, "providers", what, symptom, task, f"{key}.tf.",
          "Only the us-east-1 provider is configured.", f'Add a provider "aws" block with alias "{alias}" and set provider = aws.{alias} on the resource.',
          f"{name} exists in {region}.", [append(key, block), APPLY],
          lambda p: (any(o.get(name_attr) == name and o.get("region") == region for o in p.cloud_all(rtype)), f"{name} does not exist in {region}"),
          hcl=f"# {task}\n")


_regional("prov_west", "west", "us-west-2", "aws_s3_bucket", "replica", "bucket", "fixitlab-dr-replica", "the DR bucket is missing from the second region",
          "Disaster recovery has no bucket in us-west-2.", "Create bucket fixitlab-dr-replica in us-west-2 (aws_s3_bucket.replica) with a provider alias.")
_regional("prov_eu", "eu", "eu-west-1", "aws_cloudwatch_log_group", "eu_api", "name", "/eu/api", "European logs have nowhere to go",
          "EU traffic must be logged in eu-west-1.", "Create log group /eu/api in eu-west-1 (aws_cloudwatch_log_group.eu_api) with a provider alias.")


def _locked(p):
    text = p.files().get(".terraform.lock.hcl", "")
    return both(('version     = "5.82.0"' in text or 'version = "5.82.0"' in text, "the dependency lock file does not select 5.82.0"),
                ("5.82.0" in p.files().get("main.tf", ""), "required_providers does not pin 5.82.0"))


fault("prov_pin", "providers", "the AWS provider version floats", "CI picked a newer provider than the one that was reviewed.",
      "Pin the AWS provider to exactly 5.82.0 and update the dependency lock file.", "main.tf required_providers, .terraform.lock.hcl.",
      '"~> 5.0" allows any 5.x release.', 'Set version = "5.82.0" and run terraform init -upgrade.', "Lock file and constraint both say 5.82.0.",
      [("__edit__", "main.tf", '"~> 5.0"', '"5.82.0"'), ("__cli__", "terraform init -upgrade")],
      _locked, lambda p: (bool(p.addrs()), "the state was lost"), hcl="# Provider versions are declared in main.tf.\n")

# ═══ policy ══════════════════════════════════════════════════════════════════
fault("pol_precondition", "policy", "nothing stops a public warehouse database", "Policy: the warehouse database must never be public, but a variable can make it so.",
      "Add a lifecycle precondition to aws_db_instance.warehouse that rejects var.warehouse_public = true.", "pol_precondition.tf.",
      "The variable is passed straight to publicly_accessible.", "Add lifecycle { precondition { condition, error_message } }.",
      "A plan with -var warehouse_public=true fails.",
      [("__edit__", "pol_precondition.tf", "publicly_accessible = var.warehouse_public\n", "publicly_accessible = var.warehouse_public\n\n  lifecycle {\n"
        '    precondition {\n      condition     = !var.warehouse_public\n      error_message = "The warehouse must stay private."\n    }\n  }\n')],
      lambda p: both((not p.plan("-var warehouse_public=true").ok, "a public warehouse is still accepted"), settled(p, "aws_db_instance.warehouse")),
      same("aws_db_instance.warehouse"),
      hcl='variable "warehouse_public" {\n  type    = bool\n  default = false\n}\n' + db("warehouse", "  publicly_accessible = var.warehouse_public\n"))

fault("pol_destroy", "policy", "the records bucket can be destroyed", "Retention policy: the records bucket must survive any terraform run.",
      "Protect aws_s3_bucket.records with lifecycle prevent_destroy.", "pol_destroy.tf.", "Nothing blocks a destroy.",
      "Add lifecycle { prevent_destroy = true }.", "A destroy plan for the bucket fails.",
      [("__edit__", "pol_destroy.tf", 'bucket = "fixitlab-records-prod"\n', 'bucket = "fixitlab-records-prod"\n\n  lifecycle {\n    prevent_destroy = true\n  }\n')],
      lambda p: (lambda pl: (pl.rc != 0 and "prevent_destroy" in pl.out, "a destroy plan for the records bucket is still accepted"))(
          p.plan("-destroy -target=aws_s3_bucket.records")),
      same("aws_s3_bucket.records"), hcl='resource "aws_s3_bucket" "records" {\n  bucket = "fixitlab-records-prod"\n}\n')

fault("pol_tags", "policy", "a bucket breaks the tagging policy", "Policy check: every data bucket needs Owner and DataClass tags.",
      'Tag aws_s3_bucket.exports_data with Owner = "data" and DataClass = "internal" and apply.', "pol_tags.tf.", "The bucket has no tags.",
      "Add a tags map.", "Both tags on the same bucket.",
      [("__edit__", "pol_tags.tf", 'bucket = "fixitlab-exports-data"\n', 'bucket = "fixitlab-exports-data"\n  tags = {\n    Owner     = "data"\n    DataClass = "internal"\n  }\n'), APPLY],
      value("aws_s3_bucket.exports_data", "tags", lambda v: v.get("Owner") == "data" and v.get("DataClass") == "internal", "the policy tags are missing"),
      same("aws_s3_bucket.exports_data"), hcl='resource "aws_s3_bucket" "exports_data" {\n  bucket = "fixitlab-exports-data"\n}\n')

# ═══ import ══════════════════════════════════════════════════════════════════
fault("log_import", "import", "a hand-made log group is unmanaged", "The log group /legacy/app was created by hand.",
      "Adopt /legacy/app as aws_cloudwatch_log_group.legacy with an import block, without recreating it.", "log_import.tf.",
      "The group exists in the account only.", "Write the resource and an import { to, id } block, then apply.",
      "aws_cloudwatch_log_group.legacy manages /legacy/app.",
      [append("log_import", '\nimport {\n  to = aws_cloudwatch_log_group.legacy\n  id = "/legacy/app"\n}\n\nresource "aws_cloudwatch_log_group" "legacy" {\n'
              '  name = "/legacy/app"\n}\n'), APPLY],
      lambda p: settled(p, "aws_cloudwatch_log_group.legacy") if (p.res("aws_cloudwatch_log_group.legacy") or {}).get("id") == "/legacy/app"
      else (False, "aws_cloudwatch_log_group.legacy is not managing /legacy/app"),
      lambda p: (p.cloud("aws_cloudwatch_log_group", "/legacy/app") is not None, "the legacy log group was deleted"),
      hcl="# /legacy/app: created by hand, not yet managed here.\n", cloud=("aws_cloudwatch_log_group", {"name": "/legacy/app"}))

BY_KEY = catalogue(FAULTS)

# lab series (the word in the slug) -> the faults that teach it; a lab of the series gets two of them
TOPICS = {
    "variables": ("var_value", "var_validation", "var_sensitive", "var_extract"),
    "modules": ("mod_input", "mod_output", "mod_reuse", "mod_variable"),
    "data-sources": ("ds_ami", "ds_vpc", "ds_identity", "ds_queue"),
    "remote-backend": ("be_migrate", "be_remote_state", "be_versioning", "be_public"),
    "workspaces": ("ws_new", "ws_cleanup", "ws_tag", "ws_size"),
    "drift": ("drift_sg", "drift_size", "drift_deleted", "drift_retention"),
    "providers": ("prov_west", "prov_eu", "prov_pin"),
    "policy": ("pol_precondition", "pol_destroy", "pol_tags", "db_protect"),
    "import": ("s3_import", "sqs_import", "log_import"),
    "state": ("sqs_rename", "sqs_handover", "s3_import", "sqs_import"),
}
