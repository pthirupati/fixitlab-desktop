"""Independent AWS faults for the composed labs (see `practice_kit`). Every fault owns its resources, so any two or
three of them can be planted in one account without interfering."""

from __future__ import annotations

from . import aws_labs as L
from . import aws_labs_model as m
from .practice_kit import Fault, all_of, catalogue, check

FAULTS: list[Fault] = []
OFFICE = L.OFFICE_CIDR
WORLD = "0.0.0.0/0"


def fault(key, topics, name, symptom, task, look, cause, control, target, fix, pred, keep=None, cli=()):
    def wrap(setup):
        FAULTS.append(Fault(key, tuple(topics.split()), name, symptom, task, setup, pred, keep, look, cause, control, target, tuple(fix), tuple(cli)))
        return setup
    return wrap


def rows(state, key, name, field="name"):
    return m.find(state.get(key), field, name) or {}


def res(state, service, kind, name):
    return m.find(((state.get("genericResources") or {}).get(service) or {}).get(kind), "name", name) or {}


def add_res(state, service, kind, name, **extra):
    row = {"id": f"{service}-{name}", "name": name, "region": L.REGION, "status": "Active", "created": L.NOW, **extra}
    state["genericResources"].setdefault(service, {}).setdefault(kind, []).append(row)
    return row


def empty_res(state, service, kind):
    state["genericResources"].setdefault(service, {})[kind] = []


def _rules(state, sg_id):
    return (m.sg(state, sg_id) or {}).get("inbound") or []


def _open_to_world(state, sg_id, port):
    return any(r.get("source") == WORLD and str(r.get("protocol")).lower() in ("tcp", "all", "-1")
               and int(r.get("from", 0)) <= port <= int(r.get("to", 0)) for r in _rules(state, sg_id))


def _from(state, sg_id, port, source):
    return any(r.get("source") == source and int(r.get("from", 0)) <= port <= int(r.get("to", 0)) for r in _rules(state, sg_id))


def _sg_add(group, port, source):
    return ("add_sg_rule", {"group_id": group, "direction": "inbound", "type": "Custom TCP", "protocol": "TCP",
                            "from_port": port, "to_port": port, "source": source})


def _sg_del(group, port, source):
    return ("remove_sg_rule", {"group_id": group, "direction": "inbound", "port": port, "source": source})


# ═══ EC2 and VPC ═════════════════════════════════════════════════════════════
STORE_SG = "sg-0a11storefront001"


@fault("web_https", "security-groups vpc cloudfront nlb elb-alb sg",
       "storefront refuses HTTPS", "Customers cannot open the storefront: connections to port 443 time out.",
       "Allow HTTPS (TCP 443) from the internet on storefront-sg without opening anything else.",
       "EC2 > Security Groups > storefront-sg, Inbound rules.", "storefront-sg only has a port 80 rule, so port 443 is dropped.",
       "Edit inbound rules on storefront-sg.", "Add an HTTPS (TCP 443) rule with source 0.0.0.0/0 and leave SSH closed to the internet.",
       [_sg_add(STORE_SG, 443, WORLD)],
       lambda s: check(_open_to_world(s, STORE_SG, 443), "storefront-sg still does not allow 443 from the internet"),
       lambda s: check(not _open_to_world(s, STORE_SG, 22) and not _open_to_world(s, STORE_SG, 3389),
                       "storefront-sg now exposes SSH or RDP to the internet"))
def _(state):
    L.add_sg(state, STORE_SG, "storefront-sg", "Storefront web tier", [L.rule("TCP", 80, WORLD, "HTTP")])


JUMP_SG = "sg-0a11jumphost00002"


@fault("ssh_open", "security-groups ec sg vpc guardduty config",
       "jump host SSH is open to the world", "A scanner reports SSH on the jump host reachable from any address.",
       "Restrict SSH on jumphost-sg to the office range only.",
       "EC2 > Security Groups > jumphost-sg, Inbound rules.", "jumphost-sg allows TCP 22 from 0.0.0.0/0.",
       "Delete the world rule on jumphost-sg and add a scoped one.", f"SSH (22) is allowed from {OFFICE} and from nowhere wider.",
       [_sg_del(JUMP_SG, 22, WORLD), _sg_add(JUMP_SG, 22, OFFICE)],
       lambda s: all_of((not _open_to_world(s, JUMP_SG, 22), "jumphost-sg still allows SSH from the internet"),
                        (_from(s, JUMP_SG, 22, OFFICE), f"the office range {OFFICE} can no longer SSH to the jump host")),
       lambda s: check(m.sg(s, JUMP_SG), "jumphost-sg was deleted"))
def _(state):
    L.add_sg(state, JUMP_SG, "jumphost-sg", "Administrative jump host", [L.rule("TCP", 22, WORLD, "SSH")])


LEDGER_SG, API_SG = "sg-0a11ledgerdb00003", "sg-0a11ledgerapi0004"


@fault("db_open", "rds security-groups aurora sg",
       "ledger database accepts the whole internet", "Audit finding: the ledger database port is reachable from any address.",
       "Let only ledger-api-sg reach PostgreSQL (5432) on ledger-db-sg.",
       "EC2 > Security Groups > ledger-db-sg, Inbound rules.", "ledger-db-sg allows 5432 from 0.0.0.0/0 instead of from the API tier.",
       "Replace the rule on ledger-db-sg.", "5432 is allowed from the security group ledger-api-sg and from no CIDR.",
       [_sg_del(LEDGER_SG, 5432, WORLD), _sg_add(LEDGER_SG, 5432, API_SG)],
       lambda s: all_of((_from(s, LEDGER_SG, 5432, API_SG), "ledger-api-sg cannot reach 5432"),
                        (all(str(r.get("source")) == API_SG for r in _rules(s, LEDGER_SG)), "ledger-db-sg still has a source other than ledger-api-sg")),
       lambda s: check(m.sg(s, API_SG), "ledger-api-sg was deleted"))
def _(state):
    L.add_sg(state, API_SG, "ledger-api-sg", "Ledger API tier", [])
    L.add_sg(state, LEDGER_SG, "ledger-db-sg", "Ledger PostgreSQL", [L.rule("TCP", 5432, WORLD, "temporary")])


ACL = "acl-0a11intranet00005"


@fault("nacl_deny", "vpc vpc-peering transit-gateway nlb",
       "a network ACL drops the intranet portal", "The office cannot load the intranet portal although its security group looks right.",
       "Make intranet-acl stop denying HTTPS from the office while keeping its other rules.",
       "VPC > Network ACLs > intranet-acl, Inbound rules (lowest rule number wins).",
       f"Inbound rule 80 of intranet-acl denies TCP 443 from {OFFICE} before rule 100 can allow it.",
       "Delete the deny entry from intranet-acl.", "Inbound rule 80 is gone; rule 100 and the default deny stay.",
       [("delete_nacl_entry", {"acl_id": ACL, "rule": 80})],
       lambda s: check(m.nacl_eval(rows(s, "networkAcls", ACL, "id"), "inbound", "tcp", 443, "198.51.100.20")[0],
                       "HTTPS from the office is still denied by intranet-acl"),
       lambda s: check(not m.nacl_eval(rows(s, "networkAcls", ACL, "id"), "inbound", "tcp", 3389, "203.0.113.9")[0],
                       "intranet-acl now lets the internet in on other ports"))
def _(state):
    state["networkAcls"].append({
        "id": ACL, "name": "intranet-acl", "region": L.REGION, "vpcId": L.VPC, "default": False, "associations": [],
        "inbound": [{"rule": 80, "protocol": "6", "action": "deny", "cidr": OFFICE, "from": 443, "to": 443},
                    {"rule": 100, "protocol": "6", "action": "allow", "cidr": OFFICE, "from": 443, "to": 443},
                    {"rule": 32767, "protocol": "-1", "action": "deny", "cidr": WORLD, "from": 0, "to": 65535}],
        "outbound": [{"rule": 100, "protocol": "-1", "action": "allow", "cidr": WORLD, "from": 0, "to": 65535},
                     {"rule": 32767, "protocol": "-1", "action": "deny", "cidr": WORLD, "from": 0, "to": 65535}]})
    L.move_subnet_nacl(state, L.SUBNET_B, ACL)


BATCH_RTB, NAT = "rtb-0a11batch00000006", "nat-0a11egress0000007"


@fault("nat_route", "nat-gateway vpc route transit-gateway vpc-peering",
       "the batch subnet has no way out", "Batch hosts in the private subnet cannot download anything from the internet.",
       "Give batch-private-rtb a default route through the existing NAT gateway.",
       "VPC > Route Tables > batch-private-rtb, Routes; VPC > NAT Gateways.", "batch-private-rtb has only the local route.",
       "Add a route to batch-private-rtb.", f"Destination 0.0.0.0/0, target the NAT gateway {NAT} (not the internet gateway).",
       [("create_route", {"rtb_id": BATCH_RTB, "dest": WORLD, "target": NAT})],
       lambda s: check(any(r.get("dest") == WORLD and r.get("target") == NAT for r in rows(s, "routeTables", BATCH_RTB, "id").get("routes") or []),
                       "batch-private-rtb still has no default route through the NAT gateway"),
       lambda s: check(not any(r.get("target") == L.IGW for r in rows(s, "routeTables", BATCH_RTB, "id").get("routes") or []),
                       "the private route table now routes straight to the internet gateway"))
def _(state):
    state["natGateways"].append({"id": NAT, "region": L.REGION, "vpcId": L.VPC, "subnetId": L.SUBNET_A, "state": "available",
                                 "connectivityType": "public", "publicIp": "52.20.10.7", "name": "egress-nat"})
    state["routeTables"].append({"id": BATCH_RTB, "name": "batch-private-rtb", "region": L.REGION, "vpcId": L.VPC, "main": False,
                                 "associations": [L.SUBNET_C], "routes": [{"dest": "172.31.0.0/16", "target": "local"}]})
    for rtb in state["routeTables"]:
        if rtb.get("id") == L.MAIN_RTB:
            rtb["associations"] = [x for x in rtb.get("associations") or [] if x != L.SUBNET_C]


PAY = "i-0a11payments000008"


@fault("term_protection", "ec ec2 cloudformation",
       "the payments host can be terminated by accident", "A runbook typo nearly terminated the production payments host.",
       "Turn on termination protection for payments-01.",
       "EC2 > Instances > payments-01, Actions > Instance settings.", "payments-01 has disableApiTermination set to false.",
       "Change termination protection on payments-01.", "Termination protection is enabled and the instance keeps running.",
       [("set_termination_protection", {"instance_id": PAY, "value": True})],
       lambda s: check(L.inst(s, PAY).get("disableApiTermination"), "payments-01 can still be terminated"),
       lambda s: check(L.inst(s, PAY).get("state") == "running", "payments-01 is no longer running"))
def _(state):
    L.add_instance(state, PAY, "payments-01", sgs=[L.DEFAULT_SG], ip="172.31.10.8", tags={"Environment": "production"})


REPORT = "i-0a11reportgen00009"


@fault("tags", "ec ec2 cost-explorer organizations config",
       "a host is missing from the cost report", "Finance cannot attribute the cost of the report generator.",
       "Tag report-gen-01 with CostCenter=FIN-204 and keep its other tags.",
       "EC2 > Instances > report-gen-01, Tags.", "report-gen-01 has no CostCenter tag.",
       "Manage tags on report-gen-01.", "Key CostCenter with the value FIN-204; Owner stays as it is.",
       [("set_tags", {"instance_id": REPORT, "tags": {"CostCenter": "FIN-204"}})],
       lambda s: check((L.inst(s, REPORT).get("tags") or {}).get("CostCenter") == "FIN-204", "report-gen-01 still lacks CostCenter=FIN-204"),
       lambda s: check((L.inst(s, REPORT).get("tags") or {}).get("Owner") == "finance-data", "the Owner tag was changed or removed"))
def _(state):
    L.add_instance(state, REPORT, "report-gen-01", sgs=[L.DEFAULT_SG], ip="172.31.10.9", tags={"Owner": "finance-data"})


BASTION = "i-0a11bastion0000010"


@fault("bastion_stopped", "ec ec2 ssm-session-manager ssm",
       "the bastion is stopped", "Nobody can reach the private hosts because the bastion does not answer.",
       "Start the existing bastion-01 instance (do not launch a new one).",
       "EC2 > Instances, state column.", "bastion-01 is in the stopped state.",
       "Instance state > Start instance on bastion-01.", "bastion-01 reaches the running state.",
       [("instance_action", {"op": "start", "instance_ids": [BASTION]})],
       lambda s: check(L.inst(s, BASTION).get("state") == "running", "bastion-01 is not running"),
       lambda s: check(len([i for i in s["instances"] if i.get("name") == "bastion-01"]) == 1 and L.inst(s, BASTION), "bastion-01 was replaced"))
def _(state):
    L.add_instance(state, BASTION, "bastion-01", sgs=[L.DEFAULT_SG], ip="172.31.10.10", state_="stopped")


VPN, VPN_EIP = "i-0a11vpnnode0000011", "eipalloc-0a11vpn0000012"


@fault("eip_attach", "ec ec2 route vpc",
       "the VPN node lost its fixed address", "Partners whitelist a fixed address, and the VPN node no longer answers on it.",
       "Associate the reserved Elastic IP 52.44.19.80 with vpn-01.",
       "EC2 > Elastic IPs.", "The Elastic IP 52.44.19.80 is allocated but not associated with any instance.",
       "Associate Elastic IP address.", "52.44.19.80 is associated with vpn-01; no new address is allocated.",
       [("associate_eip", {"allocation_id": VPN_EIP, "instance_id": VPN})],
       lambda s: check(rows(s, "elasticIps", VPN_EIP, "allocationId").get("instanceId") == VPN, "52.44.19.80 is still not on vpn-01"),
       lambda s: check(rows(s, "elasticIps", VPN_EIP, "allocationId"), "the reserved Elastic IP was released"))
def _(state):
    L.add_instance(state, VPN, "vpn-01", sgs=[L.DEFAULT_SG], ip="172.31.10.11")
    state["elasticIps"].append({"allocationId": VPN_EIP, "region": L.REGION, "publicIp": "52.44.19.80", "associationId": None,
                                "instanceId": None, "domain": "vpc"})


IDLE_EIP = "eipalloc-0a11idle000013"


@fault("eip_release", "cost-explorer ec nat-gateway",
       "an idle Elastic IP is being billed", "The bill shows an hourly charge for a public address nothing uses.",
       "Release the unassociated Elastic IP 3.91.200.14.",
       "EC2 > Elastic IPs, Association column.", "3.91.200.14 is allocated and associated with nothing.",
       "Actions > Release Elastic IP address.", "The allocation for 3.91.200.14 no longer exists.",
       [("release_eip", {"allocation_id": IDLE_EIP})],
       lambda s: check(not rows(s, "elasticIps", IDLE_EIP, "allocationId"), "the idle Elastic IP is still allocated"))
def _(state):
    state["elasticIps"].append({"allocationId": IDLE_EIP, "region": L.REGION, "publicIp": "3.91.200.14", "associationId": None,
                                "instanceId": None, "domain": "vpc"})


# ═══ EBS ═════════════════════════════════════════════════════════════════════
IDX, IDX_ROOT, IDX_DATA = "i-0a11indexer000014", "vol-0a11idxroot00015", "vol-0a11idxdata00016"


def _idx_part(s):
    return L.inst(s, IDX)["guest"]["disks"]["nvme1n1"]["partitions"][0]


@fault("ebs_grow", "ebs efs ec",
       "the search index volume is full", "Indexing fails with 'No space left on device' on /data of indexer-01.",
       "Grow the /data volume of indexer-01 to at least 60 GiB, including its partition and filesystem.",
       "EC2 > Volumes, then Run Command on indexer-01 (lsblk, df -h).", "The 30 GiB data volume of indexer-01 is almost full.",
       "Modify volume, then run growpart and xfs_growfs with Run Command.",
       "Volume at 60 GiB or more, sudo growpart /dev/nvme1n1 1, then sudo xfs_growfs -d /data.",
       [("modify_volume", {"volume_id": IDX_DATA, "size": 60}),
        ("ssm_run_command", {"instance_id": IDX, "command": "sudo growpart /dev/nvme1n1 1"}),
        ("ssm_run_command", {"instance_id": IDX, "command": "sudo xfs_growfs -d /data"})],
       lambda s: all_of((int(rows(s, "volumes", IDX_DATA, "id").get("size") or 0) >= 60, "the data volume is still smaller than 60 GiB"),
                        (float(_idx_part(s)["fs_size_gb"]) >= 59.9, "the /data filesystem has not been grown")),
       lambda s: check(rows(s, "volumes", IDX_DATA, "id").get("attachedTo") == IDX, "the data volume was detached or replaced"))
def _(state):
    L.add_role(state, "indexer-ssm-role", "ec2.amazonaws.com", ["AmazonSSMManagedInstanceCore"])
    L.add_volume(state, IDX_ROOT, 8, attached=IDX, device="/dev/xvda")
    L.add_volume(state, IDX_DATA, 30, attached=IDX, device="/dev/sdf")
    L.add_instance(state, IDX, "indexer-01", sgs=[L.DEFAULT_SG], ip="172.31.10.14", role="indexer-ssm-role", root_vol=IDX_ROOT,
                   guest={"disks": {
                       "nvme0n1": {"volume": IDX_ROOT, "partitions": [{"name": "nvme0n1p1", "size_gb": 8, "fs": "xfs", "fs_size_gb": 8, "mount": "/", "used_gb": 2.9}]},
                       "nvme1n1": {"volume": IDX_DATA, "partitions": [{"name": "nvme1n1p1", "size_gb": 30, "fs": "xfs", "fs_size_gb": 30, "mount": "/data", "used_gb": 29.3}]}}})


MAIL_VOL = "vol-0a11mailstore0017"


@fault("ebs_snapshot", "ebs aws-backup backup efs",
       "the mail store has never been backed up", "The restore drill failed: there is no snapshot of the mail store volume.",
       f"Create a snapshot of the mail store volume {MAIL_VOL}.",
       "EC2 > Volumes and EC2 > Snapshots.", f"No snapshot exists for {MAIL_VOL}.",
       "Actions > Create snapshot on the volume.", f"A completed snapshot of {MAIL_VOL} exists and the volume is kept.",
       [("create_snapshot", {"volume_id": MAIL_VOL, "description": "mail store backup"})],
       lambda s: check(any(x.get("volumeId") == MAIL_VOL for x in s.get("snapshots") or []), "there is still no snapshot of the mail store volume"),
       lambda s: check(rows(s, "volumes", MAIL_VOL, "id"), "the mail store volume was deleted"))
def _(state):
    L.add_volume(state, MAIL_VOL, 200)


ORPHAN_VOL, KEEP_VOL = "vol-0a11orphan000018", "vol-0a11archive00019"


@fault("ebs_orphan", "ebs cost-explorer ec",
       "a leftover test volume is being billed", "A 500 GiB volume tagged as a finished load test still appears on the bill.",
       f"Delete the leftover load-test volume {ORPHAN_VOL} and keep the archive volume.",
       "EC2 > Volumes, filter by state available; compare the tags.",
       f"{ORPHAN_VOL} (tag Purpose=loadtest) is unattached; {KEEP_VOL} is unattached too but holds the archive.",
       "Delete volume on the load-test volume only.", f"{ORPHAN_VOL} is deleted; {KEEP_VOL} stays.",
       [("delete_volume", {"volume_id": ORPHAN_VOL})],
       lambda s: check(not rows(s, "volumes", ORPHAN_VOL, "id"), "the load-test volume still exists"),
       lambda s: check(rows(s, "volumes", KEEP_VOL, "id"), "the archive volume was deleted"))
def _(state):
    L.add_volume(state, ORPHAN_VOL, 500)["tags"] = {"Purpose": "loadtest", "Name": "loadtest-scratch"}
    L.add_volume(state, KEEP_VOL, 100)["tags"] = {"Purpose": "archive", "Name": "archive-2025"}


# ═══ RDS ═════════════════════════════════════════════════════════════════════
def add_db(state, name, **extra):
    row = {"id": f"db-{name}", "name": name, "engine": "PostgreSQL 15.4", "class": "db.t3.medium", "storage": 100, "multiAz": False,
           "status": "available", "region": L.REGION, "subnetId": L.SUBNET_C, "privateIp": "172.31.40.20",
           "vpcSecurityGroups": [L.DEFAULT_SG], "endpoint": f"{name}.abc123.us-east-1.rds.amazonaws.com:5432", **extra}
    state["genericResources"]["rds"]["databases"].append(row)
    return row


def _db(s, name):
    return res(s, "rds", "databases", name)


@fault("rds_multiaz", "rds aurora",
       "the orders database has no standby", "The availability review found the orders database runs in a single zone.",
       "Make orders-db a Multi-AZ deployment.",
       "RDS > Databases > orders-db, Configuration.", "orders-db is Single-AZ.",
       "Modify orders-db.", "Multi-AZ enabled; engine, class and storage unchanged.",
       [("modify_rds", {"id": "db-orders-db", "name": "orders-db", "patch": {"multiAz": True}})],
       lambda s: check(_db(s, "orders-db").get("multiAz") is True, "orders-db is still Single-AZ"),
       lambda s: check(int(_db(s, "orders-db").get("storage") or 0) >= 100 and _db(s, "orders-db").get("class") == "db.t3.medium",
                       "orders-db class or storage was changed"))
def _(state):
    add_db(state, "orders-db")


@fault("rds_storage", "rds aurora redshift",
       "the analytics database is out of space", "Loads into the analytics database fail: it is nearly out of allocated storage.",
       "Raise the allocated storage of analytics-db to at least 200 GiB.",
       "RDS > Databases > analytics-db.", "analytics-db has only 50 GiB allocated.",
       "Modify analytics-db and change allocated storage.", "200 GiB or more; the instance class stays db.t3.medium.",
       [("modify_rds", {"id": "db-analytics-db", "name": "analytics-db", "patch": {"storage": 200}})],
       lambda s: check(int(_db(s, "analytics-db").get("storage") or 0) >= 200, "analytics-db storage is still below 200 GiB"),
       lambda s: check(_db(s, "analytics-db").get("class") == "db.t3.medium", "analytics-db class was changed"))
def _(state):
    add_db(state, "analytics-db", storage=50)


@fault("rds_snapshot", "rds aws-backup backup aurora",
       "no restore point before the CRM upgrade", "The CRM database is upgraded tonight and has no manual snapshot.",
       "Create a manual RDS snapshot named crm-db-pre-upgrade.",
       "RDS > Snapshots.", "There is no snapshot called crm-db-pre-upgrade.",
       "Create snapshot under RDS > Snapshots.", "A snapshot named exactly crm-db-pre-upgrade exists.",
       [("create_rds_snapshot", {"service": "rds", "resource": "snapshots", "name": "crm-db-pre-upgrade"})],
       lambda s: check(res(s, "rds", "snapshots", "crm-db-pre-upgrade"), "there is no snapshot named crm-db-pre-upgrade"),
       lambda s: check(_db(s, "crm-db"), "crm-db was deleted"))
def _(state):
    add_db(state, "crm-db")


# ═══ S3 ══════════════════════════════════════════════════════════════════════
PAYROLL = "fixitlab-payroll-exports"


@fault("s3_pab", "s s3 config guardduty",
       "the payroll bucket allows public access", "Block Public Access is off on the bucket holding payroll exports.",
       f"Turn on all four Block Public Access settings on {PAYROLL}.",
       f"S3 > {PAYROLL} > Permissions.", f"All Block Public Access settings of {PAYROLL} are off.",
       "Edit Block public access.", "Block all public access: all four settings on.",
       [("put_public_access_block", {"bucket": PAYROLL, **{k: True for k in m.PAB_KEYS}})],
       lambda s: check(all((rows(s, "s3Buckets", PAYROLL).get("publicAccessBlock") or {}).get(k) for k in m.PAB_KEYS),
                       f"{PAYROLL} does not block all public access yet"),
       lambda s: check(len(rows(s, "s3Buckets", PAYROLL).get("objects") or []) == 2, "payroll objects were removed"))
def _(state):
    L.add_bucket(state, PAYROLL, [("2026/09/pay.csv", 9000), ("2026/10/pay.csv", 9100)], pab=False)


INVOICES = "fixitlab-invoice-archive"


@fault("s3_policy", "s s3 iam",
       "invoices are readable by anyone", "A customer found invoices downloadable without signing in.",
       f"Remove the public read access from the bucket policy of {INVOICES}.",
       f"S3 > {INVOICES} > Permissions > Bucket policy.", f"A statement in the {INVOICES} policy allows s3:GetObject to Principal '*'.",
       "Delete (or rewrite) the bucket policy.", "No statement allows a public principal; the objects stay.",
       [("delete_bucket_policy", {"bucket": INVOICES})],
       lambda s: check(not m.policy_is_public(m.policy_of(rows(s, "s3Buckets", INVOICES))), f"the {INVOICES} policy is still public"),
       lambda s: check(len(rows(s, "s3Buckets", INVOICES).get("objects") or []) == 1, "invoices were deleted"))
def _(state):
    L.add_bucket(state, INVOICES, [("inv/8812.pdf", 4000)], pab=False, policy={"Version": "2012-10-17", "Statement": [
        {"Sid": "Open", "Effect": "Allow", "Principal": "*", "Action": "s3:GetObject", "Resource": f"arn:aws:s3:::{INVOICES}/*"}]})


def _bucket_flag(key, name, topics, title_, symptom, task, look, cause, control, target, field, broken, good, pred):
    @fault(key, topics, title_, symptom, task, look, cause, control, target,
           [("update_bucket", {"name": name, "patch": {field: good}})], pred,
           lambda s: check(rows(s, "s3Buckets", name).get("objects"), f"objects of {name} were deleted"))
    def _(state):
        L.add_bucket(state, name, [("data/current.bin", 100)])[field] = broken


_bucket_flag("s3_versioning", "fixitlab-contract-store", "s s3 aws-backup backup", "signed contracts can be overwritten",
             "A contract was overwritten and the previous copy was gone.", "Enable versioning on fixitlab-contract-store.",
             "S3 > fixitlab-contract-store > Properties.", "Versioning is off on fixitlab-contract-store.", "Edit Bucket Versioning.",
             "Versioning: Enabled.", "versioning", False, True,
             lambda s: check(rows(s, "s3Buckets", "fixitlab-contract-store").get("versioning"), "versioning is still disabled"))
_bucket_flag("s3_encryption", "fixitlab-health-records", "s s3 kms", "records bucket is not using KMS encryption",
             "Compliance requires KMS keys for health records; the bucket uses the S3 managed key.",
             "Set default encryption of fixitlab-health-records to SSE-KMS.", "S3 > fixitlab-health-records > Properties > Default encryption.",
             "Default encryption of fixitlab-health-records is SSE-S3.", "Edit default encryption.", "Encryption type SSE-KMS.",
             "encryption", "SSE-S3", "SSE-KMS",
             lambda s: check(rows(s, "s3Buckets", "fixitlab-health-records").get("encryption") == "SSE-KMS", "default encryption is not SSE-KMS"))
_bucket_flag("s3_logging", "fixitlab-board-papers", "s s3 cloudtrail", "board papers access is not logged",
             "An investigation cannot tell who downloaded board papers: access logging is off.",
             "Enable server access logging on fixitlab-board-papers.", "S3 > fixitlab-board-papers > Properties.",
             "Server access logging is disabled on fixitlab-board-papers.", "Edit server access logging.", "Server access logging: enabled.",
             "logging", False, True,
             lambda s: check(rows(s, "s3Buckets", "fixitlab-board-papers").get("logging"), "access logging is still off"))


# ═══ load balancing and scaling ══════════════════════════════════════════════
def _tg(s, tg_id):
    return rows(s, "targetGroups", tg_id, "id")


def add_tg(state, tg_id, name, port, path, targets):
    state["targetGroups"].append({"id": tg_id, "name": name, "protocol": "HTTP", "port": port, "vpcId": L.VPC, "targetType": "instance",
                                  "region": L.REGION, "healthCheckPath": path, "healthCheckPort": "traffic-port", "matcher": "200",
                                  "created": L.NOW, "targets": targets})


@fault("tg_path", "elb-alb nlb elb alb",
       "the portal target group probes a dead path", "The load balancer marks every portal server unhealthy although the app answers on /ready.",
       "Point the health check of portal-tg at /ready.",
       "EC2 > Target Groups > portal-tg, Health checks.", "portal-tg probes /old-status, which the app no longer serves.",
       "Edit health check settings of portal-tg.", "Health check path /ready.",
       [("modify_target_group", {"id": "tg-0a11portal", "healthCheckPath": "/ready"})],
       lambda s: check(_tg(s, "tg-0a11portal").get("healthCheckPath") == "/ready", "portal-tg still probes the wrong path"),
       lambda s: check(_tg(s, "tg-0a11portal").get("matcher") == "200", "the success codes were widened"))
def _(state):
    add_tg(state, "tg-0a11portal", "portal-tg", 8080, "/old-status", [])


@fault("tg_register", "elb-alb nlb elb alb",
       "a new checkout server takes no traffic", "checkout-02 was built for the sale but the load balancer never sends it requests.",
       "Register checkout-02 in checkout-tg on port 8080.",
       "EC2 > Target Groups > checkout-tg, Targets.", "checkout-02 (i-0a11checkout00022) is not registered in checkout-tg.",
       "Register targets on checkout-tg.", "checkout-02 registered on port 8080 next to checkout-01.",
       [("register_target", {"target_group_id": "tg-0a11checkout", "instance_id": "i-0a11checkout00022", "port": 8080})],
       lambda s: check(any(t.get("id") == "i-0a11checkout00022" and int(t.get("port") or 0) == 8080 for t in _tg(s, "tg-0a11checkout").get("targets") or []),
                       "checkout-02 is not registered on port 8080"),
       lambda s: check(any(t.get("id") == "i-0a11checkout00021" for t in _tg(s, "tg-0a11checkout").get("targets") or []),
                       "checkout-01 was deregistered"))
def _(state):
    for n, iid in ((1, "i-0a11checkout00021"), (2, "i-0a11checkout00022")):
        L.add_instance(state, iid, f"checkout-0{n}", sgs=[L.DEFAULT_SG], ip=f"172.31.11.{n}")
    add_tg(state, "tg-0a11checkout", "checkout-tg", 8080, "/", [{"id": "i-0a11checkout00021", "port": 8080, "health": "healthy"}])


@fault("asg_capacity", "autoscaling ec",
       "the API scaling group cannot scale out", "api-asg is capped at one instance and the API queues requests at peak.",
       "Give api-asg a minimum of 2, desired 2 and maximum 6.",
       "EC2 > Auto Scaling Groups > api-asg.", "api-asg has min, desired and max all set to 1.",
       "Edit the group size of api-asg.", "Minimum 2, desired capacity 2, maximum 6.",
       [("scale_asg", {"name": "api-asg", "id": "asg-0a11api", "min": 2, "desired": 2, "max": 6})],
       lambda s: check(all(rows(s, "autoScalingGroups", "api-asg").get(k) == v for k, v in (("min", 2), ("desired", 2), ("max", 6))),
                       "api-asg is not at min 2 / desired 2 / max 6"),
       lambda s: check(rows(s, "autoScalingGroups", "api-asg"), "api-asg was deleted"))
def _(state):
    state["autoScalingGroups"].append({"id": "asg-0a11api", "name": "api-asg", "region": L.REGION, "min": 1, "desired": 1, "max": 1,
                                       "instanceIds": [], "launchTemplate": "api-lt", "vpcId": L.VPC, "status": "active", "created": L.NOW})


# ═══ Lambda ══════════════════════════════════════════════════════════════════
def add_fn(state, name, **extra):
    row = {"id": f"fn-{name}", "name": name, "runtime": "Python 3.12", "handler": "lambda_function.lambda_handler", "memory": 512,
           "timeout": 60, "env": {}, "region": L.REGION, "status": "Active", "role": "", "code": "", **extra}
    state["genericResources"]["lambda"]["functions"].append(row)
    return row


def _fn(s, name):
    return res(s, "lambda", "functions", name)


@fault("lambda_timeout", "lambda step-functions states",
       "the thumbnail function times out", "make-thumbnails stops after 3 seconds; large images need up to 40 seconds.",
       "Raise the timeout of make-thumbnails to between 45 and 300 seconds.",
       "Lambda > make-thumbnails > Configuration.", "make-thumbnails has a 3 second timeout.",
       "Edit the general configuration.", "Timeout between 45 and 300 seconds; memory unchanged.",
       [("update_lambda_config", {"name": "make-thumbnails", "timeout": 60})],
       lambda s: check(45 <= int(_fn(s, "make-thumbnails").get("timeout") or 0) <= 300, "the timeout is not between 45 and 300 seconds"),
       lambda s: check(int(_fn(s, "make-thumbnails").get("memory") or 0) == 512, "the memory size was changed"))
def _(state):
    add_fn(state, "make-thumbnails", timeout=3)


@fault("lambda_env", "lambda dynamodb ssm-parameter-store secrets-manager",
       "the signup function writes to the old table", "New signups vanish: signup-handler still writes to users-old.",
       "Set TABLE_NAME of signup-handler to users-v2 and keep LOG_LEVEL.",
       "Lambda > signup-handler > Configuration > Environment variables.", "TABLE_NAME is users-old.",
       "Edit the environment variables.", "TABLE_NAME=users-v2 and LOG_LEVEL=INFO.",
       [("update_lambda_env", {"name": "signup-handler", "env": {"TABLE_NAME": "users-v2", "LOG_LEVEL": "INFO"}})],
       lambda s: check((_fn(s, "signup-handler").get("env") or {}).get("TABLE_NAME") == "users-v2", "TABLE_NAME does not point at users-v2"),
       lambda s: check((_fn(s, "signup-handler").get("env") or {}).get("LOG_LEVEL") == "INFO", "LOG_LEVEL was lost"))
def _(state):
    add_fn(state, "signup-handler", env={"TABLE_NAME": "users-old", "LOG_LEVEL": "INFO"})


# ═══ CloudWatch ══════════════════════════════════════════════════════════════
WEB = "i-0a11webfront000030"


def _alarm(s, name):
    return rows(s, "cwAlarms", name)


@fault("alarm_create", "cloudwatch ec",
       "nobody is paged when the web host saturates", "web-front-01 ran at 100% CPU for an hour and no alarm exists for it.",
       "Create the alarm web-front-cpu-high on web-front-01 CPUUtilization above 80 that notifies the ops SNS topic.",
       "CloudWatch > Alarms (none covers web-front-01).", "There is no alarm on web-front-01.",
       "Create alarm.",
       "Name web-front-cpu-high, namespace AWS/EC2, metric CPUUtilization, InstanceId i-0a11webfront000030, GreaterThanThreshold 80, "
       "action arn:aws:sns:us-east-1:123456789012:ops.",
       [("put_metric_alarm", {"name": "web-front-cpu-high", "namespace": "AWS/EC2", "metric": "CPUUtilization",
                              "dimensions": {"InstanceId": WEB}, "comparison": "GreaterThanThreshold", "thresholdValue": 80,
                              "alarmActions": ["arn:aws:sns:us-east-1:123456789012:ops"]})],
       lambda s: all_of((_alarm(s, "web-front-cpu-high").get("metric") == "CPUUtilization"
                         and (_alarm(s, "web-front-cpu-high").get("dimensions") or {}).get("InstanceId") == WEB,
                         "web-front-cpu-high does not watch CPUUtilization of web-front-01"),
                        (float(_alarm(s, "web-front-cpu-high").get("thresholdValue") or 0) == 80
                         and str(_alarm(s, "web-front-cpu-high").get("comparison")).startswith("GreaterThan"), "the threshold is not above 80"),
                        ("arn:aws:sns:us-east-1:123456789012:ops" in (_alarm(s, "web-front-cpu-high").get("alarmActions") or []),
                         "the alarm does not notify the ops topic")),
       lambda s: check(L.inst(s, WEB).get("state") == "running", "web-front-01 was stopped"))
def _(state):
    L.add_instance(state, WEB, "web-front-01", sgs=[L.DEFAULT_SG], ip="172.31.12.30")


@fault("alarm_tune", "cloudwatch sns",
       "the queue backlog alarm can never fire in time", "The backlog alarm waits for 100000 messages for 24 periods and tells nobody.",
       "Make queue-backlog fire above 500 messages after at most 3 periods and notify the ops topic.",
       "CloudWatch > Alarms > queue-backlog.", "Threshold 100000, 24 evaluation periods and no action.",
       "Edit the alarm queue-backlog.", "Threshold 500, 3 or fewer evaluation periods, action arn:aws:sns:us-east-1:123456789012:ops.",
       [("put_metric_alarm", {"name": "queue-backlog", "thresholdValue": 500, "evaluationPeriods": 3,
                              "alarmActions": ["arn:aws:sns:us-east-1:123456789012:ops"]})],
       lambda s: all_of((float(_alarm(s, "queue-backlog").get("thresholdValue") or 0) == 500, "the threshold is not 500"),
                        (1 <= int(_alarm(s, "queue-backlog").get("evaluationPeriods") or 0) <= 3, "it still waits more than 3 periods"),
                        (_alarm(s, "queue-backlog").get("alarmActions"), "the alarm still notifies nobody")),
       lambda s: check(_alarm(s, "queue-backlog").get("metric") == "ApproximateNumberOfMessagesVisible", "the alarm watches a different metric"))
def _(state):
    L.add_alarm(state, name="queue-backlog", metric="ApproximateNumberOfMessagesVisible", namespace="AWS/SQS",
                dimensions={"QueueName": "orders"}, comparison="GreaterThanThreshold", thresholdValue=100000.0, period=300,
                evaluationPeriods=24, statistic="Maximum", alarmActions=[])


# ═══ IAM ═════════════════════════════════════════════════════════════════════
UPLOAD_ARN = "arn:aws:s3:::fixitlab-media-uploads/incoming/photo.jpg"


def _decide(s, who, action, resource="*"):
    return m.iam_decide(s, who, action, resource).get("decision") == "allowed"


def _policy(state, name, statements):
    state["iamPolicies"].append({"name": name, "arn": f"arn:aws:iam::{L.ACCOUNT}:policy/{name}", "type": "Customer managed",
                                 "description": "", "attached": 1, "document": {"Version": "2012-10-17", "Statement": statements}})


@fault("iam_wildcard", "iam organizations config guardduty",
       "the deploy role can do anything", "Security review: ci-deploy-role is an account administrator.",
       "Narrow CiDeployPolicy so the role can still update Lambda code but cannot manage IAM or delete buckets.",
       "IAM > Policies > CiDeployPolicy, JSON.", "CiDeployPolicy allows Action * on Resource *.",
       "Edit the policy document of CiDeployPolicy.", "Allow only lambda:UpdateFunctionCode (and similar lambda actions); no '*' action.",
       [("update_iam_policy", {"name": "CiDeployPolicy", "patch": {"document": {"Version": "2012-10-17", "Statement": [
           {"Effect": "Allow", "Action": ["lambda:UpdateFunctionCode", "lambda:GetFunction"], "Resource": "*"}]}}})],
       lambda s: all_of((_decide(s, "ci-deploy-role", "lambda:UpdateFunctionCode"), "the role can no longer deploy Lambda code"),
                        (not _decide(s, "ci-deploy-role", "iam:CreateUser"), "the role can still manage IAM"),
                        (not _decide(s, "ci-deploy-role", "s3:DeleteBucket"), "the role can still delete buckets")),
       lambda s: check(m.role(s, "ci-deploy-role"), "ci-deploy-role was deleted"))
def _(state):
    state.setdefault("iamPolicies", [])
    _policy(state, "CiDeployPolicy", [{"Effect": "Allow", "Action": "*", "Resource": "*"}])
    L.add_role(state, "ci-deploy-role", "codebuild.amazonaws.com", ["CiDeployPolicy"])


@fault("iam_trust", "iam sts-assume-role sts ecs-fargate eks",
       "the task role cannot be assumed", "The nightly ECS task fails with 'unable to assume role'.",
       "Let ECS tasks assume nightly-task-role.",
       "IAM > Roles > nightly-task-role > Trust relationships.", "The trust policy of nightly-task-role names ec2.amazonaws.com.",
       "Edit trust policy.", "Principal Service ecs-tasks.amazonaws.com with sts:AssumeRole, and no wildcard principal.",
       [("update_assume_role_policy", {"role": "nightly-task-role", "policy": {"Version": "2012-10-17", "Statement": [
           {"Effect": "Allow", "Principal": {"Service": "ecs-tasks.amazonaws.com"}, "Action": "sts:AssumeRole"}]}})],
       lambda s: check(m.role_trusts(s, "nightly-task-role", "ecs-tasks.amazonaws.com"), "ECS tasks still cannot assume the role"),
       lambda s: check("*" not in str((m.role(s, "nightly-task-role") or {}).get("trust_policy")), "the role can be assumed by anyone"))
def _(state):
    L.add_role(state, "nightly-task-role", "ec2.amazonaws.com", [])


@fault("iam_missing", "iam s s3 sts-assume-role",
       "uploads fail with AccessDenied", "The media service gets AccessDenied when it uploads a photo.",
       "Allow media-upload-role to put objects under fixitlab-media-uploads/incoming/ and nothing broader.",
       "IAM > Roles > media-upload-role > Permissions.", "media-upload-role has no policy that allows s3:PutObject.",
       "Add an inline policy to media-upload-role.", "Allow s3:PutObject on arn:aws:s3:::fixitlab-media-uploads/incoming/*.",
       [("put_role_policy", {"role": "media-upload-role", "name": "put-incoming", "document": {"Version": "2012-10-17", "Statement": [
           {"Effect": "Allow", "Action": "s3:PutObject", "Resource": "arn:aws:s3:::fixitlab-media-uploads/incoming/*"}]}})],
       lambda s: check(_decide(s, "media-upload-role", "s3:PutObject", UPLOAD_ARN), "the role still cannot upload to incoming/"),
       lambda s: check(not _decide(s, "media-upload-role", "s3:DeleteObject", UPLOAD_ARN)
                       and not _decide(s, "media-upload-role", "s3:PutObject", "arn:aws:s3:::fixitlab-payroll-exports/x"),
                       "the role now has far broader S3 rights than the upload needs"))
def _(state):
    L.add_role(state, "media-upload-role", "ec2.amazonaws.com", [])


# ═══ services managed through the generic console pages ══════════════════════
def _disabled(key, topics, service, kind, rname, title_, symptom, task, console, what):
    @fault(key, topics, title_, symptom, task, f"{console}, Status column.", f"{what} {rname} is Disabled.",
           f"Open {rname} and use Enable.", f"{rname} shows the status Active.",
           [("update_generic_resource", {"service": service, "resource": kind, "id": f"{service}-{rname}", "patch": {"status": "Active"}})],
           lambda s: check(str(res(s, service, kind, rname).get("status")).lower() in ("active", "enabled", "available", "deployed"),
                           f"{rname} is still disabled"),
           lambda s: check(res(s, service, kind, rname), f"{rname} was deleted"))
    def _(state):
        empty_res(state, service, kind)
        add_res(state, service, kind, rname, status="Disabled")


_disabled("trail_off", "cloudtrail guardduty", "cloudtrail", "trails", "org-audit-trail", "the audit trail is switched off",
          "No API activity has been recorded since last week.", "Re-enable the CloudTrail trail org-audit-trail.", "CloudTrail > Trails", "The trail")
_disabled("rule_off", "eventbridge", "eventbridge", "rules", "nightly-export", "the nightly export rule is disabled",
          "The nightly export has not run for three days.", "Enable the EventBridge rule nightly-export.", "EventBridge > Rules", "The rule")
_disabled("kms_off", "kms secrets-manager", "kms", "keys", "payments-data-key", "a KMS key is disabled",
          "Services fail to decrypt payment data with KMS DisabledException.", "Enable the KMS key payments-data-key.", "KMS > Customer managed keys", "The key")
_disabled("config_off", "config", "config", "rules", "encrypted-volumes", "a compliance rule is not evaluating",
          "Unencrypted volumes are no longer reported.", "Enable the AWS Config rule encrypted-volumes.", "AWS Config > Rules", "The rule")
_disabled("waf_off", "waf cloudfront api-gateway", "waf", "web-acls", "edge-web-acl", "the web ACL is disabled",
          "Injection probes reach the application again.", "Enable the WAF web ACL edge-web-acl.", "WAF > Web ACLs", "The web ACL")
_disabled("pool_off", "cognito", "cognito", "user-pools", "customer-pool", "customer sign-in is disabled",
          "Every customer sign-in fails.", "Enable the Cognito user pool customer-pool.", "Cognito > User pools", "The user pool")
_disabled("sm_off", "step-functions states", "states", "state-machines", "order-fulfilment", "the order workflow is disabled",
          "Orders are accepted but never fulfilled.", "Enable the Step Functions state machine order-fulfilment.",
          "Step Functions > State machines", "The state machine")


def _create(key, topics, service, kind, rname, action, fields, title_, symptom, task, console, cause, target):
    """A resource the workload needs does not exist yet; every listed field is checked."""
    def pred(s):
        row = res(s, service, kind, rname)
        if not row:
            return False, f"{rname} does not exist yet"
        for k, v in fields.items():
            if str(row.get(k)) != str(v):
                return False, f"{rname} has {k}={row.get(k)!r}, the ticket needs {v!r}"
        return True, ""

    @fault(key, topics, title_, symptom, task, f"{console}.", cause, f"Create it from {console}.", target,
           [(action, {"service": service, "resource": kind, "name": rname, **fields})], pred)
    def _(state):
        empty_res(state, service, kind)


_create("sns_sub", "sns ses", "sns", "subscriptions", "oncall@fixitlab.example", "create_sns_subscription", {"protocol": "Email"},
        "alerts reach no inbox", "Alarms publish to SNS but the on-call inbox receives nothing.",
        "Subscribe oncall@fixitlab.example to alerts by Email.", "SNS > Subscriptions", "No subscription exists for the on-call address.",
        "Endpoint oncall@fixitlab.example, protocol Email.")
_create("sqs_dlq", "sqs sns", "sqs", "queues", "orders-dlq.fifo", "create_sqs_queue", {"type": "FIFO"},
        "failed orders have nowhere to go", "The orders pipeline needs a FIFO dead-letter queue that was never created.",
        "Create the FIFO queue orders-dlq.fifo.", "SQS > Queues", "There is no dead-letter queue.", "Name orders-dlq.fifo, type FIFO.")
_create("ddb_table", "dynamodb", "dynamodb", "tables", "session-store", "create_dynamodb_table",
        {"partitionKey": "session_id", "billingMode": "On-demand"},
        "the session table is missing", "The web tier errors with ResourceNotFoundException for session-store.",
        "Create the DynamoDB table session-store with partition key session_id and on-demand capacity.", "DynamoDB > Tables",
        "The table session-store does not exist.", "Partition key session_id, billing mode On-demand.")
_create("ecr_repo", "ecr eks ecs-fargate", "ecr", "repositories", "billing-api", "create_ecr_repository",
        {"tagMutability": "Immutable", "scanOnPush": "Enabled", "visibility": "Private"},
        "the billing image has no hardened repository", "The release policy needs a private, immutable, scanned repository for billing-api.",
        "Create the ECR repository billing-api: private, immutable tags, scan on push.", "ECR > Repositories",
        "No repository named billing-api exists.", "Visibility Private, tag immutability Immutable, scan on push Enabled.")
_create("apigw_stage", "api-gateway", "apigateway", "apis", "partner-api", "create_api", {"type": "REST", "stage": "v1"},
        "the partner API was never published", "Partners get 404 because the REST API has not been created.",
        "Create the REST API partner-api with stage v1.", "API Gateway > APIs", "There is no API called partner-api.",
        "Type REST, stage v1.")
_create("cache_cluster", "elasticache", "elasticache", "clusters", "catalog-cache", "create_elasticache_cluster",
        {"engine": "Redis OSS", "nodeType": "cache.t3.medium", "nodes": 2},
        "the catalogue has no cache", "Every catalogue page hits the database; the planned cache was never built.",
        "Create the ElastiCache cluster catalog-cache (Redis OSS, 2 x cache.t3.medium).", "ElastiCache > Clusters",
        "No cache cluster exists.", "Engine Redis OSS, node type cache.t3.medium, 2 nodes.")
_create("stream_shards", "kinesis", "kinesis", "streams", "clickstream", "create_kinesis_stream", {"mode": "Provisioned", "shards": 4},
        "click events have no stream", "The collector drops events because the stream it writes to does not exist.",
        "Create the Kinesis stream clickstream in provisioned mode with 4 shards.", "Kinesis > Data streams",
        "There is no stream named clickstream.", "Capacity mode Provisioned, 4 shards.")
_create("warehouse", "redshift athena glue", "redshift", "clusters", "finance-dw", "create_redshift_cluster",
        {"nodeType": "ra3.xlplus", "nodes": 2},
        "the finance warehouse is missing", "Month-end queries have no warehouse to run on.",
        "Create the Redshift cluster finance-dw with 2 ra3.xlplus nodes.", "Redshift > Clusters", "No cluster called finance-dw exists.",
        "Node type ra3.xlplus, 2 nodes.")
_create("athena_wg", "athena glue", "athena", "workgroups", "analyst-queries", "create_athena_workgroup", {},
        "analysts share the default workgroup", "Analyst query costs cannot be separated from production queries.",
        "Create the Athena workgroup analyst-queries.", "Athena > Workgroups", "No workgroup analyst-queries exists.", "Name analyst-queries.")
_create("glue_db", "glue athena", "glue", "databases", "sales_catalog", "create_glue_database", {},
        "the data catalogue lacks the sales database", "The ETL job fails with EntityNotFoundException for sales_catalog.",
        "Create the Glue database sales_catalog.", "Glue > Databases", "The Glue database sales_catalog does not exist.", "Name sales_catalog.")
_create("stack", "cloudformation", "cloudformation", "stacks", "network-baseline", "create_cfn_stack", {},
        "the network baseline stack is missing", "The account was opened without the standard network baseline stack.",
        "Create the CloudFormation stack network-baseline.", "CloudFormation > Stacks", "No stack named network-baseline exists.",
        "Stack name network-baseline.")
_create("cdn", "cloudfront acm", "cloudfront", "distributions", "static-assets", "create_cloudfront_distribution",
        {"priceClass": "Use only North America and Europe"},
        "static assets are served without a CDN", "Images are slow for European users and no distribution exists.",
        "Create the CloudFront distribution static-assets limited to North America and Europe.", "CloudFront > Distributions",
        "There is no distribution for static assets.", "Price class: Use only North America and Europe.")
_create("org_account", "organizations", "organizations", "accounts", "sandbox-research", "create_org_account", {},
        "research has no isolated account", "Research experiments run in the production account.",
        "Create the member account sandbox-research.", "Organizations > Accounts", "The account sandbox-research does not exist.",
        "Account name sandbox-research.")
_create("certificate", "acm route", "acm", "certificates", "api.fixitlab.example", "request_certificate", {},
        "the API has no certificate", "The new API hostname serves a certificate error.",
        "Request an ACM certificate for api.fixitlab.example.", "Certificate Manager > Certificates",
        "No certificate exists for api.fixitlab.example.", "Domain name api.fixitlab.example.")


@fault("ecs_down", "ecs-fargate ecs",
       "the worker service runs no tasks", "Jobs pile up: the ECS service worker-svc runs zero tasks.",
       "Scale worker-svc to 3 tasks.",
       "ECS > Services > worker-svc.", "worker-svc has a desired count of 0.",
       "Update the desired count.", "Desired count 3 (running 3).",
       [("scale_ecs", {"name": "worker-svc", "id": "ecs-worker-svc", "desired": 3})],
       lambda s: check(res(s, "ecs", "services", "worker-svc").get("desired") == 3, "worker-svc does not have 3 desired tasks"),
       lambda s: check(res(s, "ecs", "services", "worker-svc"), "worker-svc was deleted"))
def _(state):
    empty_res(state, "ecs", "services")
    add_res(state, "ecs", "services", "worker-svc", desired=0, running=0, launchType="FARGATE")


@fault("eks_nodes", "eks",
       "pods stay pending for lack of nodes", "The cluster's node group has a single node and pods cannot be scheduled.",
       "Scale the node group general-ng to 4 nodes.",
       "EKS > Node groups > general-ng.", "general-ng has a desired size of 1.",
       "Change the desired size of the node group.", "Desired size 4.",
       [("scale_eks", {"name": "general-ng", "id": "eks-general-ng", "desired": 4})],
       lambda s: check(res(s, "eks", "node-groups", "general-ng").get("desired") == 4, "general-ng does not have a desired size of 4"),
       lambda s: check(res(s, "eks", "node-groups", "general-ng"), "the node group was deleted"))
def _(state):
    empty_res(state, "eks", "node-groups")
    add_res(state, "eks", "node-groups", "general-ng", desired=1, instanceType="t3.large")


@fault("secret_rotate", "secrets-manager kms",
       "a database password has not rotated", "The audit found the billing database secret was never rotated.",
       "Rotate the secret billing/db-password.",
       "Secrets Manager > Secrets > billing/db-password.", "Rotation is disabled and the secret is still version 1.",
       "Use Rotate secret.", "Rotation enabled and a new secret version.",
       [("rotate_secret", {"id": "secretsmanager-billing/db-password", "name": "billing/db-password"})],
       lambda s: check(int(res(s, "secretsmanager", "secrets", "billing/db-password").get("versions") or 1) > 1, "the secret was not rotated"),
       lambda s: check(res(s, "secretsmanager", "secrets", "billing/db-password"), "the secret was deleted"))
def _(state):
    empty_res(state, "secretsmanager", "secrets")
    add_res(state, "secretsmanager", "secrets", "billing/db-password", rotation="Disabled", versions=1)


@fault("poison_queue", "sqs ses",
       "a queue is blocked by poison messages", "The invoice mailer loops on thousands of malformed messages from a bad release.",
       "Purge the queue invoice-mail without deleting it.",
       "SQS > Queues > invoice-mail.", "invoice-mail holds 4182 messages that can never be processed.",
       "Purge the queue.", "0 available messages; the queue still exists.",
       [("purge_sqs", {"name": "invoice-mail", "id": "sqs-invoice-mail"})],
       lambda s: check(res(s, "sqs", "queues", "invoice-mail") and not res(s, "sqs", "queues", "invoice-mail").get("messages"),
                       "invoice-mail still holds the poison messages"),
       lambda s: check(res(s, "sqs", "queues", "invoice-mail"), "the queue was deleted instead of purged"))
def _(state):
    state["genericResources"].setdefault("sqs", {}).setdefault("queues", [])
    add_res(state, "sqs", "queues", "invoice-mail", messages=4182, type="Standard")


# ═══ Route 53 ════════════════════════════════════════════════════════════════
ZONE_ID, ZONE = "Z0FIXITLAB01", "fixitlab.internal"


def zone(state):
    zones = state["genericResources"].setdefault("route53", {}).setdefault("hosted-zones", [])
    found = next((z for z in zones if z.get("id") == ZONE_ID), None)
    if not found:
        found = {"id": ZONE_ID, "name": ZONE, "type": "Private", "records": 0, "status": "available", "region": L.REGION,
                 "created": L.NOW, "recordSets": []}
        zones.append(found)
    return found


def add_record(state, name, rtype, value, ttl=300):
    z = zone(state)
    z["recordSets"].append({"name": name, "type": rtype, "value": value, "ttl": ttl})
    z["records"] = len(z["recordSets"])


def record(state, name, rtype):
    zones = ((state.get("genericResources") or {}).get("route53") or {}).get("hosted-zones") or []
    z = next((z for z in zones if z.get("id") == ZONE_ID), None) or {}
    return next((r for r in z.get("recordSets") or [] if r.get("name") == name and r.get("type") == rtype), None)


def upsert(name, rtype, value, ttl=300):
    return ("upsert_route53_record", {"zone_id": ZONE_ID, "zone": ZONE, "record_name": name, "type": rtype, "value": value, "ttl": ttl})


def resolves(name, rtype, value, why):
    return lambda s: check(str((record(s, name, rtype) or {}).get("value", "")).rstrip(".") == value, why)


def kept(name, rtype):
    return lambda s: check(record(s, name, rtype), f"the {rtype} record {name} was deleted")


@fault("r53_missing", "route53",
       "a service has no DNS record", "Callers of orders-api.fixitlab.internal get NXDOMAIN.",
       "Create the A record orders-api in zone fixitlab.internal pointing at 10.0.4.25.",
       "Route 53 > Hosted zones > fixitlab.internal, Records.", "There is no record named orders-api.",
       "Create record: name orders-api, type A.", "orders-api A 10.0.4.25.",
       [upsert("orders-api", "A", "10.0.4.25")],
       resolves("orders-api", "A", "10.0.4.25", "orders-api does not resolve to 10.0.4.25"))
def _(state):
    zone(state)


@fault("r53_stale", "route53",
       "a record still points at the old database", "Reports read yesterday's data: db.fixitlab.internal still resolves to the retired server.",
       "Point the A record db at the new server 10.0.7.40.", "Route 53 > fixitlab.internal > db.", "db resolves to 10.0.7.9, the retired host.",
       "Edit the record value.", "db A 10.0.7.40.",
       [upsert("db", "A", "10.0.7.40")],
       resolves("db", "A", "10.0.7.40", "db does not resolve to 10.0.7.40"), kept("db", "A"))
def _(state):
    add_record(state, "db", "A", "10.0.7.9")


@fault("r53_cname", "route53",
       "an alias name targets a deleted load balancer", "shop.fixitlab.internal fails: its CNAME names a load balancer that no longer exists.",
       "Point the CNAME shop at shop-alb-v2.us-east-1.elb.amazonaws.com.", "Route 53 > fixitlab.internal > shop.",
       "shop is a CNAME to shop-alb-v1, which was deleted.", "Edit the record value.", "shop CNAME shop-alb-v2.us-east-1.elb.amazonaws.com.",
       [upsert("shop", "CNAME", "shop-alb-v2.us-east-1.elb.amazonaws.com")],
       resolves("shop", "CNAME", "shop-alb-v2.us-east-1.elb.amazonaws.com", "shop does not point at shop-alb-v2"), kept("shop", "CNAME"))
def _(state):
    add_record(state, "shop", "CNAME", "shop-alb-v1.us-east-1.elb.amazonaws.com")


@fault("r53_ttl", "route53",
       "a day-long TTL would stall the cutover", "payments moves tonight, but clients would cache its record for 24 hours.",
       "Lower the TTL of the A record payments to 60 seconds, keeping its address.", "Route 53 > fixitlab.internal > payments.",
       "TTL is 86400.", "Edit the record TTL.", "payments A 10.0.9.12 with TTL 60.",
       [upsert("payments", "A", "10.0.9.12", 60)],
       lambda s: check((record(s, "payments", "A") or {}).get("ttl") == 60 and (record(s, "payments", "A") or {}).get("value") == "10.0.9.12",
                       "payments does not have TTL 60 with address 10.0.9.12"), kept("payments", "A"))
def _(state):
    add_record(state, "payments", "A", "10.0.9.12", 86400)


@fault("r53_dangling", "route53",
       "a dangling record can be taken over", "Security scan: promo.fixitlab.internal is a CNAME to a released S3 website anyone can claim.",
       "Delete the dangling CNAME record promo and keep the other records.", "Route 53 > fixitlab.internal > promo.",
       "Its target bucket was deleted, so the name is open to takeover.", "Delete the record.", "No promo record; status stays.",
       [("delete_route53_record", {"zone_id": ZONE_ID, "zone": ZONE, "record_name": "promo", "type": "CNAME"})],
       lambda s: check(not record(s, "promo", "CNAME"), "the dangling promo record still exists"), kept("status", "A"))
def _(state):
    add_record(state, "promo", "CNAME", "old-promo.s3-website-us-east-1.amazonaws.com")
    add_record(state, "status", "A", "10.0.1.80")


# ═══ Auto Scaling ════════════════════════════════════════════════════════════
def add_asg(state, name, lo, desired, hi):
    state["autoScalingGroups"].append({"id": f"asg-{name}", "name": name, "region": L.REGION, "min": lo, "desired": desired, "max": hi,
                                       "instanceIds": [], "launchTemplate": f"{name}-lt", "vpcId": L.VPC, "status": "active", "created": L.NOW})


def scale(name, lo, desired, hi):
    return ("scale_asg", {"name": name, "id": f"asg-{name}", "min": lo, "desired": desired, "max": hi})


def sized(name, test, why):
    return lambda s: check(rows(s, "autoScalingGroups", name) and test(rows(s, "autoScalingGroups", name)), why)


def asg_kept(name):
    return lambda s: check(rows(s, "autoScalingGroups", name), f"{name} was deleted")


@fault("asg_ha", "autoscaling",
       "the web group can shrink to one instance", "A single instance failure takes web-frontend-asg offline.",
       "Keep at least 2 instances in web-frontend-asg.", "EC2 > Auto Scaling Groups > web-frontend-asg.", "Its minimum capacity is 1.",
       "Edit the group size.", "Minimum 2 or more, desired at least the minimum.",
       [scale("web-frontend-asg", 2, 2, 4)],
       sized("web-frontend-asg", lambda g: g["min"] >= 2 and g["desired"] >= g["min"], "web-frontend-asg can still shrink below 2"),
       asg_kept("web-frontend-asg"))
def _(state):
    add_asg(state, "web-frontend-asg", 1, 1, 4)


@fault("asg_ceiling", "autoscaling",
       "the worker group is capped too low", "The queue backs up every evening: worker-asg cannot grow past 2.",
       "Raise the maximum of worker-asg to 8, keeping desired at 2.", "EC2 > Auto Scaling Groups > worker-asg.", "Maximum capacity is 2.",
       "Edit the group size.", "Maximum 8, desired 2.",
       [scale("worker-asg", 1, 2, 8)],
       sized("worker-asg", lambda g: g["max"] == 8 and g["desired"] == 2, "worker-asg is not at maximum 8 with desired 2"),
       asg_kept("worker-asg"))
def _(state):
    add_asg(state, "worker-asg", 1, 2, 2)


@fault("asg_create", "autoscaling",
       "the batch tier has no scaling group", "The batch jobs run on a hand-started server that nobody replaces when it fails.",
       "Create Auto Scaling group batch-asg with minimum 1, desired 1 and maximum 3.", "EC2 > Auto Scaling Groups.",
       "There is no group batch-asg.", "Create Auto Scaling group.", "batch-asg: min 1, desired 1, max 3.",
       [("create_asg", {"name": "batch-asg", "min": 1, "desired": 1, "max": 3, "launchTemplate": "batch-lt"})],
       sized("batch-asg", lambda g: (g["min"], g["desired"], g["max"]) == (1, 1, 3), "batch-asg with 1/1/3 does not exist"))
def _(state):
    pass


@fault("asg_stale", "autoscaling",
       "a finished blue group still runs servers", "The blue/green release finished last week but blue-asg still keeps 3 instances.",
       "Delete blue-asg and keep green-asg.", "EC2 > Auto Scaling Groups.", "blue-asg serves no traffic.", "Delete the group.",
       "blue-asg gone; green-asg unchanged.",
       [("delete_asg", {"name": "blue-asg", "id": "asg-blue-asg"})],
       lambda s: check(not rows(s, "autoScalingGroups", "blue-asg"), "blue-asg still exists"),
       sized("green-asg", lambda g: g["desired"] == 3, "green-asg was changed or deleted"))
def _(state):
    add_asg(state, "blue-asg", 3, 3, 3)
    add_asg(state, "green-asg", 3, 3, 6)


# ═══ EFS ═════════════════════════════════════════════════════════════════════
MEDIA_APP_SG, MEDIA_EFS_SG = "sg-0a11mediaapp00030", "sg-0a11mediaefs00031"


@fault("efs_mount", "efs",
       "the media hosts cannot mount their EFS file system", "Mounting the media EFS file system on the app hosts times out.",
       "Allow NFS (TCP 2049) from media-app-sg on the mount target group media-efs-sg.",
       "EC2 > Security Groups > media-efs-sg (the EFS mount targets use it), Inbound rules.",
       "media-efs-sg has no rule for NFS, so the mount targets drop TCP 2049.",
       "Edit inbound rules on media-efs-sg.", "TCP 2049 is allowed from the security group media-app-sg and from no CIDR range.",
       [_sg_add(MEDIA_EFS_SG, 2049, MEDIA_APP_SG)],
       lambda s: check(_from(s, MEDIA_EFS_SG, 2049, MEDIA_APP_SG), "media-app-sg cannot reach the mount targets on 2049"),
       lambda s: check(not _open_to_world(s, MEDIA_EFS_SG, 2049), "the EFS mount targets are now open to the internet"))
def _(state):
    L.add_sg(state, MEDIA_APP_SG, "media-app-sg", "Media application hosts", [])
    L.add_sg(state, MEDIA_EFS_SG, "media-efs-sg", "EFS mount targets for the media share", [])


HR_APP_SG, HR_EFS_SG = "sg-0a11hrapp000032", "sg-0a11hrefs000033"


@fault("efs_open", "efs",
       "the HR EFS mount targets accept NFS from anywhere", "A scan reports the HR file system's mount targets reachable on NFS from any address.",
       "Let only hr-app-sg use NFS (TCP 2049) on hr-efs-sg.",
       "EC2 > Security Groups > hr-efs-sg (the EFS mount targets use it), Inbound rules.", "hr-efs-sg allows TCP 2049 from 0.0.0.0/0.",
       "Replace the rule on hr-efs-sg.", "TCP 2049 is allowed from the security group hr-app-sg and from no CIDR range.",
       [_sg_del(HR_EFS_SG, 2049, WORLD), _sg_add(HR_EFS_SG, 2049, HR_APP_SG)],
       lambda s: all_of((_from(s, HR_EFS_SG, 2049, HR_APP_SG), "hr-app-sg cannot reach the mount targets on 2049"),
                        (all(str(r.get("source")) == HR_APP_SG for r in _rules(s, HR_EFS_SG)), "hr-efs-sg still has a source other than hr-app-sg")),
       lambda s: check(m.sg(s, HR_APP_SG), "hr-app-sg was deleted"))
def _(state):
    L.add_sg(state, HR_APP_SG, "hr-app-sg", "HR application hosts", [])
    L.add_sg(state, HR_EFS_SG, "hr-efs-sg", "EFS mount targets for the HR share", [L.rule("TCP", 2049, WORLD, "temporary")])


# ═══ Network Load Balancer ═══════════════════════════════════════════════════
def add_nlb_tg(state, tg_id, name, port, targets, health_port="traffic-port"):
    add_tg(state, tg_id, name, port, "/", targets)
    state["targetGroups"][-1].update(protocol="TCP", healthCheckPort=health_port)


@fault("nlb_register", "nlb",
       "a second MQTT broker takes no connections", "mqtt-02 was added for capacity but the Network Load Balancer never sends it a connection.",
       "Register mqtt-02 in the NLB target group mqtt-nlb-tg on port 1883.",
       "EC2 > Target Groups > mqtt-nlb-tg, Targets.", "mqtt-02 (i-0a11mqtt0000000042) is not registered in mqtt-nlb-tg.",
       "Register targets on mqtt-nlb-tg.", "mqtt-02 registered on port 1883 next to mqtt-01.",
       [("register_target", {"target_group_id": "tg-0a11mqtt", "instance_id": "i-0a11mqtt0000000042", "port": 1883})],
       lambda s: check(any(t.get("id") == "i-0a11mqtt0000000042" and int(t.get("port") or 0) == 1883 for t in _tg(s, "tg-0a11mqtt").get("targets") or []),
                       "mqtt-02 is not registered on port 1883"),
       lambda s: check(any(t.get("id") == "i-0a11mqtt0000000041" for t in _tg(s, "tg-0a11mqtt").get("targets") or []),
                       "mqtt-01 was deregistered"))
def _(state):
    for n in (1, 2):
        L.add_instance(state, f"i-0a11mqtt000000004{n}", f"mqtt-0{n}", sgs=[L.DEFAULT_SG], ip=f"172.31.12.{n}")
    add_nlb_tg(state, "tg-0a11mqtt", "mqtt-nlb-tg", 1883, [{"id": "i-0a11mqtt0000000041", "port": 1883, "health": "healthy"}])


@fault("nlb_health", "nlb",
       "the NLB health check probes a port nothing listens on", "The Network Load Balancer marks every game server unhealthy although players could connect on 7777 before the change.",
       "Make game-nlb-tg run its health check on the traffic port.",
       "EC2 > Target Groups > game-nlb-tg, Health checks.", "game-nlb-tg probes port 9999; the servers listen only on the traffic port.",
       "Edit health check settings of game-nlb-tg.", "Health check port traffic-port.",
       [("modify_target_group", {"id": "tg-0a11game", "healthCheckPort": "traffic-port"})],
       lambda s: check(_tg(s, "tg-0a11game").get("healthCheckPort") == "traffic-port", "game-nlb-tg still probes the wrong port"),
       lambda s: check(int(_tg(s, "tg-0a11game").get("port") or 0) == 7777 and _tg(s, "tg-0a11game").get("targets"),
                       "the listener port or the targets of game-nlb-tg were changed"))
def _(state):
    L.add_instance(state, "i-0a11game0000000043", "game-01", sgs=[L.DEFAULT_SG], ip="172.31.12.3")
    add_nlb_tg(state, "tg-0a11game", "game-nlb-tg", 7777, [{"id": "i-0a11game0000000043", "port": 7777, "health": "unhealthy"}], "9999")


# ═══ GuardDuty findings ══════════════════════════════════════════════════════
MINER, BEACON, BEACON_SG = "i-0a11etlworker000044", "i-0a11formsweb0000045", "sg-0a11formsweb00045"


@fault("gd_mining", "guardduty",
       "GuardDuty reports cryptocurrency mining on a worker", "GuardDuty finding CryptoCurrency:EC2/BitcoinTool.B!DNS: etl-worker-07 is querying a mining pool.",
       "Contain the finding: stop etl-worker-07 and keep the instance for forensics.",
       "The GuardDuty finding names the instance; act on it under EC2 > Instances > etl-worker-07.", "etl-worker-07 is running a miner.",
       "Instance state > Stop instance on etl-worker-07.", "etl-worker-07 is stopped, not terminated.",
       [("instance_action", {"op": "stop", "instance_ids": [MINER]})],
       lambda s: check(L.inst(s, MINER).get("state") == "stopped", "etl-worker-07 is not stopped"),
       lambda s: check(L.inst(s, MINER).get("state") != "terminated" and L.inst(s, MINER), "etl-worker-07 was destroyed: the evidence is gone"))
def _(state):
    L.add_instance(state, MINER, "etl-worker-07", sgs=[L.DEFAULT_SG], ip="172.31.13.7")


@fault("gd_c2", "guardduty",
       "GuardDuty reports a host calling a command server", "GuardDuty finding Backdoor:EC2/C&CActivity.B: forms-web-01 is talking to a known command-and-control address.",
       "Cut forms-web-01 off from the internet: remove the outbound rule of forms-web-sg and leave the host running.",
       "The finding names forms-web-01; look at EC2 > Security Groups > forms-web-sg, Outbound rules.",
       "forms-web-sg lets the host open any connection to 0.0.0.0/0.",
       "Delete the outbound rule of forms-web-sg.", "forms-web-sg has no outbound rule to 0.0.0.0/0 and forms-web-01 is still running (its memory is evidence).",
       [("remove_sg_rule", {"group_id": BEACON_SG, "direction": "outbound", "port": 0, "source": WORLD})],
       lambda s: check(not any(r.get("source") == WORLD for r in (m.sg(s, BEACON_SG) or {}).get("outbound") or []),
                       "forms-web-sg still lets the host reach the internet"),
       lambda s: check(L.inst(s, BEACON).get("state") == "running" and m.sg(s, BEACON_SG), "forms-web-01 was stopped or its group deleted"))
def _(state):
    L.add_sg(state, BEACON_SG, "forms-web-sg", "Public forms web server", [L.rule("TCP", 443, WORLD, "HTTPS")])
    L.add_instance(state, BEACON, "forms-web-01", sgs=[BEACON_SG], ip="172.31.13.8")


# ═══ SSM Parameter Store and Session Manager ═════════════════════════════════
def params(state):
    return state["genericResources"].setdefault("systemsmanager", {}).setdefault("parameters", [])


@fault("ssm_param_create", "ssm-parameter-store",
       "a configuration parameter was never created", "The payments service fails at start with ParameterNotFound for /payments/db-host.",
       "Create the parameter /payments/db-host in Parameter Store.",
       "Systems Manager > Parameter Store.", "There is no parameter named /payments/db-host.",
       "Create parameter.", "A parameter named exactly /payments/db-host exists; /payments/db-port is kept.",
       [("create_parameter", {"service": "systemsmanager", "resource": "parameters", "name": "/payments/db-host"})],
       lambda s: check(res(s, "systemsmanager", "parameters", "/payments/db-host"), "/payments/db-host does not exist"),
       lambda s: check(res(s, "systemsmanager", "parameters", "/payments/db-port"), "/payments/db-port was deleted"))
def _(state):
    params(state)
    add_res(state, "systemsmanager", "parameters", "/payments/db-port", type="String", tier="Standard")


@fault("ssm_param_stale", "ssm-parameter-store",
       "a retired password is still stored in plain text", "Audit finding: Parameter Store still holds the old FTP password as a plain String parameter.",
       "Delete the parameter /legacy/ftp-password and keep /legacy/ftp-host.",
       "Systems Manager > Parameter Store, names and types.", "/legacy/ftp-password is a String parameter for a service that was switched off.",
       "Delete that parameter.", "/legacy/ftp-password is gone; /legacy/ftp-host stays.",
       [("delete_generic_resource", {"service": "systemsmanager", "resource": "parameters", "id": "systemsmanager-/legacy/ftp-password"})],
       lambda s: check(not res(s, "systemsmanager", "parameters", "/legacy/ftp-password"), "/legacy/ftp-password still exists"),
       lambda s: check(res(s, "systemsmanager", "parameters", "/legacy/ftp-host"), "/legacy/ftp-host was deleted"))
def _(state):
    params(state)
    add_res(state, "systemsmanager", "parameters", "/legacy/ftp-password", type="String", tier="Standard")
    add_res(state, "systemsmanager", "parameters", "/legacy/ftp-host", type="String", tier="Standard")


SHELL_SG, SHELL_HOST = "sg-0a11opsshell00046", "i-0a11opsshell000046"


@fault("ssm_ssh", "ssm-session-manager",
       "SSH is still open on a host managed with Session Manager", "Access to ops-shell-01 moved to Session Manager, but its SSH port was never closed.",
       "Remove the SSH (22) rule from ops-shell-sg; Session Manager needs no inbound port.",
       "EC2 > Security Groups > ops-shell-sg, Inbound rules.", "ops-shell-sg still allows TCP 22 from the office range.",
       "Delete the SSH rule.", "ops-shell-sg has no inbound rule for port 22 and ops-shell-01 keeps running.",
       [_sg_del(SHELL_SG, 22, OFFICE)],
       lambda s: check(not any(int(r.get("from", 0)) <= 22 <= int(r.get("to", 0)) for r in _rules(s, SHELL_SG)),
                       "ops-shell-sg still allows SSH"),
       lambda s: check(L.inst(s, SHELL_HOST).get("state") == "running" and m.sg(s, SHELL_SG), "ops-shell-01 was stopped or its group deleted"))
def _(state):
    L.add_sg(state, SHELL_SG, "ops-shell-sg", "Operations shell host", [L.rule("TCP", 22, OFFICE, "SSH")])
    L.add_instance(state, SHELL_HOST, "ops-shell-01", sgs=[SHELL_SG], ip="172.31.14.6", role="AmazonSSMManagedInstanceCore")


TAGGED = "i-0a11reportshell0047"


@fault("ssm_tag", "ssm-session-manager",
       "the session policy refuses a report host", "Engineers get AccessDenied from Session Manager on report-shell-01: the policy allows only hosts tagged SessionAccess=allowed.",
       "Tag report-shell-01 with SessionAccess=allowed and keep its Owner tag.",
       "EC2 > Instances > report-shell-01, Tags.", "report-shell-01 has no SessionAccess tag, and the ssm:StartSession policy requires it.",
       "Manage tags on report-shell-01.", "Key SessionAccess with the value allowed; Owner stays as it is.",
       [("set_tags", {"instance_id": TAGGED, "tags": {"SessionAccess": "allowed"}})],
       lambda s: check((L.inst(s, TAGGED).get("tags") or {}).get("SessionAccess") == "allowed", "report-shell-01 lacks SessionAccess=allowed"),
       lambda s: check((L.inst(s, TAGGED).get("tags") or {}).get("Owner") == "reporting", "the Owner tag was changed or removed"))
def _(state):
    L.add_instance(state, TAGGED, "report-shell-01", sgs=[L.DEFAULT_SG], ip="172.31.14.7", role="AmazonSSMManagedInstanceCore",
                   tags={"Owner": "reporting"})


# ═══ Aurora ══════════════════════════════════════════════════════════════════
@fault("aurora_create", "aurora",
       "the catalogue has no Aurora database", "The new catalogue service has no database; the design calls for Aurora PostgreSQL.",
       "Create the Aurora PostgreSQL database catalog-aurora on db.r5.large.",
       "RDS > Databases.", "There is no database named catalog-aurora.",
       "Create database.", "catalog-aurora, engine Aurora PostgreSQL, class db.r5.large.",
       [("create_rds", {"name": "catalog-aurora", "engine": "Aurora PostgreSQL", "class": "db.r5.large"})],
       lambda s: all_of((str(_db(s, "catalog-aurora").get("engine", "")).startswith("Aurora PostgreSQL"), "catalog-aurora is not an Aurora PostgreSQL database"),
                        (_db(s, "catalog-aurora").get("class") == "db.r5.large", "catalog-aurora is not db.r5.large")))
def _(state):
    pass


@fault("aurora_ha", "aurora",
       "the ledger Aurora database has no standby", "A zone failure would take the ledger offline: its Aurora database runs in one zone.",
       "Make ledger-aurora a Multi-AZ deployment.",
       "RDS > Databases > ledger-aurora, Configuration.", "ledger-aurora is Single-AZ.",
       "Modify ledger-aurora.", "Multi-AZ enabled; the engine stays Aurora MySQL.",
       [("modify_rds", {"id": "db-ledger-aurora", "name": "ledger-aurora", "patch": {"multiAz": True}})],
       lambda s: check(_db(s, "ledger-aurora").get("multiAz") is True, "ledger-aurora is still Single-AZ"),
       lambda s: check(str(_db(s, "ledger-aurora").get("engine", "")).startswith("Aurora MySQL"), "the engine of ledger-aurora was changed"))
def _(state):
    add_db(state, "ledger-aurora", engine="Aurora MySQL 8.0", **{"class": "db.r5.large"})


@fault("aurora_snapshot", "aurora",
       "no restore point before an Aurora migration", "billing-aurora is migrated tonight and has no manual snapshot.",
       "Create a manual snapshot named billing-aurora-pre-migration.",
       "RDS > Snapshots.", "There is no snapshot called billing-aurora-pre-migration.",
       "Create snapshot under RDS > Snapshots.", "A snapshot named exactly billing-aurora-pre-migration exists.",
       [("create_rds_snapshot", {"service": "rds", "resource": "snapshots", "name": "billing-aurora-pre-migration"})],
       lambda s: check(res(s, "rds", "snapshots", "billing-aurora-pre-migration"), "there is no snapshot named billing-aurora-pre-migration"),
       lambda s: check(_db(s, "billing-aurora"), "billing-aurora was deleted"))
def _(state):
    add_db(state, "billing-aurora", engine="Aurora PostgreSQL 15.4")


# ═══ VPC peering and Transit Gateway ═════════════════════════════════════════
def add_rtb(state, rtb_id, name):
    state["routeTables"].append({"id": rtb_id, "name": name, "region": L.REGION, "vpcId": L.VPC, "main": False,
                                 "associations": [], "routes": [{"dest": "172.31.0.0/16", "target": "local"}]})


def _routed(state, rtb_id, dest, target):
    return any(r.get("dest") == dest and r.get("target") == target for r in rows(state, "routeTables", rtb_id, "id").get("routes") or [])


def _no_igw_route(rtb_id, name):
    return lambda s: check(not any(r.get("target") == L.IGW for r in rows(s, "routeTables", rtb_id, "id").get("routes") or []),
                           f"{name} now routes to the internet gateway")


PCX, PEER_RTB, PEER_CIDR = "pcx-0a11analytics00050", "rtb-0a11reporting00050", "10.60.0.0/16"


@fault("peer_route", "vpc-peering",
       "nothing is routed over an active VPC peering", "Reporting cannot reach the analytics VPC although the peering connection is active.",
       f"Route {PEER_CIDR} from reporting-rtb to the peering connection {PCX}.",
       "VPC > Peering connections, then VPC > Route tables > reporting-rtb.", "reporting-rtb has no route to the analytics VPC.",
       "Add the route from the lab terminal with aws ec2 create-route (--vpc-peering-connection-id).",
       f"Destination {PEER_CIDR}, target {PCX}.",
       [("create_route", {"rtb_id": PEER_RTB, "dest": PEER_CIDR, "target": PCX})],
       lambda s: check(_routed(s, PEER_RTB, PEER_CIDR, PCX), f"reporting-rtb does not route {PEER_CIDR} to the peering"),
       _no_igw_route(PEER_RTB, "reporting-rtb"),
       cli=(f"aws ec2 create-route --route-table-id {PEER_RTB} --destination-cidr-block {PEER_CIDR} --vpc-peering-connection-id {PCX}",))
def _(state):
    state.setdefault("vpcPeeringConnections", []).append(
        {"id": PCX, "region": L.REGION, "status": "active", "requesterVpcId": L.VPC, "accepterVpcId": "vpc-0a11analytics00050"})
    add_rtb(state, PEER_RTB, "reporting-rtb")


WAREHOUSE_SG, ETL_CIDR = "sg-0a11warehouse00051", "10.61.0.0/16"


@fault("peer_sg", "vpc-peering",
       "the peered ETL network is refused by the warehouse", "Jobs in the peered VPC (10.61.0.0/16) time out connecting to the warehouse database.",
       f"Allow PostgreSQL (5432) from the peered range {ETL_CIDR} on warehouse-db-sg.",
       "EC2 > Security Groups > warehouse-db-sg, Inbound rules.", "warehouse-db-sg has no rule for the peered VPC's range.",
       "Edit inbound rules on warehouse-db-sg.", f"5432 is allowed from {ETL_CIDR} and not from the internet.",
       [_sg_add(WAREHOUSE_SG, 5432, ETL_CIDR)],
       lambda s: check(_from(s, WAREHOUSE_SG, 5432, ETL_CIDR), f"{ETL_CIDR} cannot reach 5432"),
       lambda s: check(not _open_to_world(s, WAREHOUSE_SG, 5432), "the warehouse database is now open to the internet"))
def _(state):
    L.add_sg(state, WAREHOUSE_SG, "warehouse-db-sg", "Warehouse PostgreSQL", [])


TGW, TGW_RTB, SHARED_CIDR = "tgw-0a11corehub000052", "rtb-0a11shared0000052", "10.80.0.0/16"


@fault("tgw_route", "transit-gateway",
       "the shared services network is not routed to the transit gateway", "Hosts cannot reach the shared services VPC: the attachment exists but no route uses it.",
       f"Route {SHARED_CIDR} from shared-access-rtb to the transit gateway {TGW}.",
       "VPC > Transit gateways, then VPC > Route tables > shared-access-rtb.", "shared-access-rtb has no route to the shared services range.",
       "Add the route from the lab terminal with aws ec2 create-route (--transit-gateway-id).",
       f"Destination {SHARED_CIDR}, target {TGW}.",
       [("create_route", {"rtb_id": TGW_RTB, "dest": SHARED_CIDR, "target": TGW})],
       lambda s: check(_routed(s, TGW_RTB, SHARED_CIDR, TGW), f"shared-access-rtb does not route {SHARED_CIDR} to the transit gateway"),
       _no_igw_route(TGW_RTB, "shared-access-rtb"),
       cli=(f"aws ec2 create-route --route-table-id {TGW_RTB} --destination-cidr-block {SHARED_CIDR} --transit-gateway-id {TGW}",))
def _(state):
    state.setdefault("transitGateways", []).append({"id": TGW, "region": L.REGION, "state": "available", "name": "core-hub"})
    add_rtb(state, TGW_RTB, "shared-access-rtb")


METRICS_SG, SPOKE_CIDR = "sg-0a11exporters00053", "10.81.0.0/16"


@fault("tgw_sg", "transit-gateway",
       "monitoring across the transit gateway is blocked", "The central Prometheus in another spoke (10.81.0.0/16) cannot scrape the node exporters.",
       f"Allow TCP 9100 from the spoke range {SPOKE_CIDR} on exporters-sg.",
       "EC2 > Security Groups > exporters-sg, Inbound rules.", "exporters-sg has no rule for the range that arrives over the transit gateway.",
       "Edit inbound rules on exporters-sg.", f"9100 is allowed from {SPOKE_CIDR} and not from the internet.",
       [_sg_add(METRICS_SG, 9100, SPOKE_CIDR)],
       lambda s: check(_from(s, METRICS_SG, 9100, SPOKE_CIDR), f"{SPOKE_CIDR} cannot reach 9100"),
       lambda s: check(not _open_to_world(s, METRICS_SG, 9100), "the exporters are now open to the internet"))
def _(state):
    L.add_sg(state, METRICS_SG, "exporters-sg", "Node exporters", [])


# ═══ EKS, ECS and Organizations ══════════════════════════════════════════════
def _named(key, topics, service, kind, rname, action, title_, symptom, task, console, cause, control):
    """A resource the workload needs that does not exist yet and is identified by its name alone. It empties nothing, so it
    composes with the other faults of the same service."""
    @fault(key, topics, title_, symptom, task, f"{console}.", cause, control, f"A {kind.rstrip('s')} named exactly {rname} exists.",
           [(action, {"service": service, "resource": kind, "name": rname})],
           lambda s: check(res(s, service, kind, rname), f"{rname} does not exist yet"))
    def _(state):
        state["genericResources"].setdefault(service, {}).setdefault(kind, [])


_named("eks_nodegroup", "eks", "eks", "node-groups", "batch-ng", "create_eks_node_group",
       "the batch jobs have no node group", "Batch pods must run on their own EKS node group, and it was never created.",
       "Create the EKS node group batch-ng.", "EKS > Node groups", "There is no node group named batch-ng.", "Create node group.")
_named("eks_cluster", "eks", "eks", "clusters", "analytics-eks", "create_eks_cluster",
       "the analytics team has no EKS cluster", "The analytics platform is due this week and its EKS cluster does not exist.",
       "Create the EKS cluster analytics-eks.", "EKS > Clusters", "There is no cluster named analytics-eks.", "Create cluster.")
_named("ecs_cluster", "ecs-fargate", "ecs", "clusters", "reporting-cluster", "create_ecs_cluster",
       "the reporting services have no ECS cluster", "The Fargate reporting services cannot be deployed: their ECS cluster is missing.",
       "Create the ECS cluster reporting-cluster.", "ECS > Clusters", "There is no cluster named reporting-cluster.", "Create cluster.")
_named("ecs_task", "ecs-fargate", "ecs", "tasks", "db-migrate", "create_ecs_task",
       "the one-off migration task never ran", "The release is blocked: the database migration Fargate task was not started.",
       "Run the Fargate task db-migrate.", "ECS > Tasks", "No task named db-migrate is running.", "Run a task with launch type FARGATE.")
_named("org_audit", "organizations", "organizations", "accounts", "security-audit", "create_org_account",
       "there is no account for audit logs", "The landing zone requires a separate member account for security audit data.",
       "Create the member account security-audit.", "Organizations > Accounts", "The account security-audit does not exist.", "Create account.")


BY_KEY = catalogue(FAULTS)

# lab series (the word in the slug) -> the faults that teach it; a lab of the series gets two of them
TOPICS = {
    "route53": ("r53_missing", "r53_stale", "r53_cname", "r53_ttl", "r53_dangling"),
    "autoscaling": ("asg_capacity", "asg_ha", "asg_ceiling", "asg_create", "asg_stale"),
    "vpc": ("nacl_deny", "nat_route", "eip_attach"),
    "ebs": ("ebs_grow", "ebs_snapshot", "ebs_orphan"),
    "efs": ("efs_mount", "efs_open"),
    "nlb": ("nlb_register", "nlb_health"),
    "guardduty": ("gd_mining", "gd_c2"),
    "ssm-parameter-store": ("ssm_param_create", "ssm_param_stale"),
    "ssm-session-manager": ("ssm_ssh", "ssm_tag"),
    "aurora": ("aurora_create", "aurora_ha", "aurora_snapshot"),
    "vpc-peering": ("peer_route", "peer_sg"),
    "transit-gateway": ("tgw_route", "tgw_sg"),
    "eks": ("eks_nodes", "eks_nodegroup", "eks_cluster"),
    "organizations": ("org_account", "org_audit"),
    "ecs-fargate": ("ecs_down", "ecs_cluster", "ecs_task"),
}
