"""AWS lessons on small accounts written for them: the company's users, servers, disks, network and buckets.

Every task is judged on what the account holds afterwards, never on a typed answer."""
from __future__ import annotations

from ..lesson_consoles_depth import world
from .track_kit import engine_state, lesson, see, task

_W = "aws-world"
_REFUSED = (254,)


# The engine and lab helpers are imported when a lesson starts, so importing the lesson list stays cheap.
def _kit():
    from apps.vmware_sim import aws_labs

    return aws_labs


def _state(env):
    return engine_state(env, _W)


def _row(rows, key, value):
    return next((r for r in rows or [] if r.get(key) == value), None)


def _user(env, name):
    return _row(_state(env).get("iamUsers"), "name", name)


def _instance(env, iid):
    return _row(_state(env).get("instances"), "id", iid)


def _is(env, iid, *states):
    found = _instance(env, iid)
    return bool(found) and found.get("state") in states


_UP = ("pending", "running")
_DOWN = ("stopping", "stopped")


def _add_user(state: dict, name: str, policies=(), keys=()) -> None:
    state["iamUsers"].append({"id": f"AIDA{name.upper().replace('-', '')[:16]}", "name": name, "created": "2026-01-10T09:00:00Z",
                              "consoleAccess": False, "groups": [], "policies": list(policies),
                              "accessKeys": [{"id": k, "created": "2025-03-02T09:00:00Z", "status": "Active"} for k in keys]})


# =========================================================================== beginner 1: identities
@world("aws-new-auditor")
def _auditor_world(state):
    _kit().fresh_world(state)
    _add_user(state, "ops-admin", ["AdministratorAccess"])
    _add_user(state, "ci-deploy", ["PowerUserAccess"])


def _auditor_exists(env):
    return _user(env, "auditor-jane") is not None, "There is no user auditor-jane yet."


def _auditor_read_only(env):
    found = _user(env, "auditor-jane")
    if not found:
        return False, "There is no user auditor-jane yet."
    if set(found.get("policies") or []) != {"ReadOnlyAccess"}:
        return False, "auditor-jane should have ReadOnlyAccess and nothing else."
    return True, ""


AWS_IAM = lesson(
    "aws-iam-first-user", "AWS", "beginner", "Give an auditor read-only access",
    "Find out who you are, list the account's users, create one and attach only what the job needs.",
    "IAM is the account's list of who may do what. A new user can do nothing until a policy allows it.",
    "A visitor badge that opens the reading room and nothing else.",
    "Most cloud incidents start with an identity that could do more than it needed to.",
    ["IAM user | a named identity", "policy | rules that allow or deny actions", "ARN | the full name of a resource",
     "least privilege | only the permissions the task needs"],
    "flowchart LR\n  jane[\"auditor-jane\"] -->|ReadOnlyAccess| account[\"account resources\"]",
    ["get-caller-identity | says who the command runs as | changes land in the wrong account", "user | identity to audit | shared logins",
     "managed policy | ready-made permissions | hand-written mistakes"],
    ["AccessDenied | aws sts get-caller-identity | check which identity you use", "EntityAlreadyExists | aws iam list-users | pick up the existing user",
     "User can change things | list-attached-user-policies | remove the broad policy"],
    "Companies normally give people roles through single sign-on; IAM users remain for tools and exceptions.",
    (see("whoami", "Who are you?", "Show the identity your commands use, then the account's users.",
         ["aws sts get-caller-identity", "aws iam list-users"], how="You are the training user in this account."),
     task("create", "Create the user", "Create the IAM user auditor-jane.", _auditor_exists,
          ["aws iam create-user --user-name auditor-jane"], ["aws iam create-user --user-name NAME"]),
     task("attach", "Allow reading only", "Attach the AWS managed policy ReadOnlyAccess and list what she has.", _auditor_read_only,
          ["aws iam attach-user-policy --user-name auditor-jane --policy-arn arn:aws:iam::aws:policy/ReadOnlyAccess",
           "aws iam list-attached-user-policies --user-name auditor-jane"],
          ["Managed policy ARNs look like arn:aws:iam::aws:policy/NAME."])),
    ("What can a brand new IAM user with no policy do?",
     ["Everything", "Read everything", "Nothing", "Only log in as root"], 2, "IAM denies by default."),
    consoles=((_W, "aws-new-auditor"),), minutes=15)


# =========================================================================== beginner 2: servers on and off
_REPORT, _WEB, _SCRATCH = "i-0aaa1111report0001", "i-0bbb2222web0000001", "i-0ccc3333scratch001"


@world("aws-monday-servers")
def _monday_world(state):
    kit = _kit()
    kit.fresh_world(state)
    kit.add_instance(state, _WEB, "shop-web", sgs=[kit.DEFAULT_SG], ip="172.31.1.10", tags={"env": "production"})
    kit.add_instance(state, _REPORT, "finance-report", sgs=[kit.DEFAULT_SG], ip="172.31.1.20", state_="stopped", tags={"env": "production"})
    kit.add_instance(state, _SCRATCH, "scratch-test", sgs=[kit.DEFAULT_SG], ip="172.31.1.30", itype="t3.large", tags={"env": "dev", "note": "delete-after-friday"})


def _report_up(env):
    return _is(env, _REPORT, *_UP), "finance-report is not starting or running."


def _report_tagged(env):
    found = _instance(env, _REPORT)
    return bool(found) and (found.get("tags") or {}).get("owner") == "finance", "finance-report has no tag owner=finance."


def _scratch_stopped(env):
    if not _is(env, _SCRATCH, *_DOWN):
        return False, "scratch-test is still running."
    if not (_is(env, _WEB, "running") and _is(env, _REPORT, *_UP)):
        return False, "A production server is not running."
    return True, ""


AWS_EC2 = lesson(
    "aws-start-stop-and-tag", "AWS", "beginner", "Monday morning: the right servers on, the right one off",
    "Read instance states, start the one that is needed, label it and stop the one that only costs money.",
    "An EC2 instance is a rented server. Stopped, it keeps its disk and stops the compute charge; terminated, it is gone.",
    "Switching a light off compared with removing the lamp.",
    "Half of daily cloud work is knowing which server is which before touching it.",
    ["instance | a virtual server", "stopped | switched off, disk kept", "terminated | deleted for good", "tag | a label such as owner=finance"],
    "stateDiagram-v2\n  stopped --> pending: start\n  pending --> running\n  running --> stopping: stop\n  stopping --> stopped",
    ["describe-instances | the facts before acting | you stop production", "tags | who owns what | orphaned servers",
     "stop | ends compute charges | paying for idle machines"],
    ["Report missing on Monday | describe-instances | start the stopped server", "Bill higher than expected | look for running test servers | stop them",
     "Unsure who owns a server | read its tags | ask before touching"],
    "Never terminate what you only meant to stop, and check termination protection on production machines.",
    (see("list", "Read the fleet", "List the instances and their states.", ["aws ec2 describe-instances"],
         how="Note each Name tag, state and env tag."),
     task("start", "Start the report server", f"Finance needs finance-report ({_REPORT}).", _report_up,
          [f"aws ec2 start-instances --instance-ids {_REPORT}"], ["aws ec2 start-instances --instance-ids ID"]),
     task("tag", "Record the owner", "Tag the report server owner=finance.", _report_tagged,
          [f"aws ec2 create-tags --resources {_REPORT} --tags Key=owner,Value=finance"], ["--tags Key=owner,Value=finance"]),
     task("stop", "Stop the idle test server", f"scratch-test ({_SCRATCH}) is a large dev machine nobody is using.", _scratch_stopped,
          [f"aws ec2 stop-instances --instance-ids {_SCRATCH}"], ["Stop, do not terminate."])),
    ("What happens to the root disk of a stopped instance?",
     ["It is deleted", "It is kept and still billed as storage", "It moves to S3", "It is encrypted"], 1, "Only compute stops."),
    consoles=((_W, "aws-monday-servers"),), minutes=15)


# =========================================================================== intermediate 1: security groups
_SHOP_SG, _SHOP = "sg-0shop000000000001", "i-0ddd4444shop000001"
_OFFICE = "203.0.113.0/24"


@world("aws-shop-https")
def _shop_world(state):
    kit = _kit()
    kit.fresh_world(state)
    kit.add_sg(state, _SHOP_SG, "shop-web", "public web server",
               [kit.rule("TCP", 80, "0.0.0.0/0", "HTTP", rid="sgr-shop-http"), kit.rule("TCP", 22, "0.0.0.0/0", "temporary SSH", rid="sgr-shop-ssh")])
    kit.add_instance(state, _SHOP, "shop-web", sgs=[_SHOP_SG], ip="172.31.2.10", public="198.51.100.80")


def _reachable(env, port: int, source: str) -> bool:
    from apps.vmware_sim import aws_labs_model as m

    state = _state(env)
    return bool(m.connect(state, {"kind": "internet", "ip": source}, m.endpoint_of(state, _SHOP), port)["ok"])


def _https_open(env):
    if not _reachable(env, 443, "198.51.100.200"):
        return False, "A visitor on the internet still cannot open HTTPS."
    return _reachable(env, 80, "198.51.100.200"), "HTTP stopped working."


def _ssh_office(env):
    if _reachable(env, 22, "198.51.100.200"):
        return False, "SSH is still open to the whole internet."
    return _reachable(env, 22, "203.0.113.25"), "The office can no longer use SSH."


AWS_SG = lesson(
    "aws-security-group-web", "AWS", "intermediate", "HTTPS times out and SSH is open to the world",
    "Read a security group, open the port customers need and narrow the one administrators need.",
    "A security group is a list of what may reach a server. Anything not listed is dropped, so the client just waits.",
    "A doorman with a guest list: no name, no answer.",
    "An open SSH port is scanned within minutes; a missing 443 rule is an outage.",
    ["security group | allow rules on an instance", "inbound | traffic coming in", "CIDR | an address range",
     "stateful | replies to allowed traffic are allowed"],
    "flowchart LR\n  visitor -->|443| sg[\"security group\"] --> web[\"shop-web\"]\n  office -->|22| sg",
    ["port rules | which service is reachable | timeouts", "source range | who may use it | exposure", "describe | what is really set | guesswork"],
    ["Connection times out | describe-security-groups | add the port", "Refused at once | the service on the server | the group is fine",
     "SSH from anywhere | read the source | replace 0.0.0.0/0 with your range"],
    "Add the narrow rule before removing the broad one so you never lock yourself out.",
    (see("read", "Read the rules", "Show the web server's security group.", [f"aws ec2 describe-security-groups --group-ids {_SHOP_SG}"],
         how="80 is open, 443 is missing and 22 is open to 0.0.0.0/0."),
     task("https", "Open HTTPS", "Allow TCP 443 from anywhere.", _https_open,
          [f"aws ec2 authorize-security-group-ingress --group-id {_SHOP_SG} --protocol tcp --port 443 --cidr 0.0.0.0/0"],
          ["authorize-security-group-ingress --group-id --protocol --port --cidr"]),
     task("ssh", "Narrow SSH", f"Allow SSH from the office range {_OFFICE} only.", _ssh_office,
          [f"aws ec2 authorize-security-group-ingress --group-id {_SHOP_SG} --protocol tcp --port 22 --cidr {_OFFICE}",
           f"aws ec2 revoke-security-group-ingress --group-id {_SHOP_SG} --protocol tcp --port 22 --cidr 0.0.0.0/0"],
          ["Add the office rule first, then revoke the open one."])),
    ("A browser hangs connecting to a server and no error appears. What is the usual cause in AWS?",
     ["A security group drops the packets", "The disk is full", "IAM denies it", "DNS is slow"], 0, "Dropped packets give timeouts."),
    consoles=((_W, "aws-shop-https"),))


# =========================================================================== intermediate 2: more disk, safely
_DB, _DB_ROOT, _SPARE = "i-0eee5555orders0001", "vol-0orderroot00001", "vol-0spare00000001"


@world("aws-orders-disk")
def _disk_world(state):
    kit = _kit()
    kit.fresh_world(state)
    kit.add_instance(state, _DB, "orders-db", sgs=[kit.DEFAULT_SG], ip="172.31.3.10", root_vol=_DB_ROOT)
    kit.add_volume(state, _DB_ROOT, 40, attached=_DB, device="/dev/xvda")
    kit.add_volume(state, _SPARE, 20, az="us-east-1b")


def _root_snapshot(env):
    return (any(s.get("volumeId") == _DB_ROOT for s in _state(env).get("snapshots") or []),
            "There is no snapshot of the database server's volume.")


def _data_volume(env):
    for vol in _state(env).get("volumes") or []:
        if vol.get("attachedTo") == _DB and vol.get("id") != _DB_ROOT:
            if int(vol.get("size") or 0) < 100 or not vol.get("encrypted"):
                return False, "The data volume must be at least 100 GiB and encrypted."
            return True, ""
    return False, "No data volume is attached to orders-db."


_NEW_VOLUME = "$(aws ec2 describe-volumes --filters Name=status,Values=available Name=availability-zone,Values=us-east-1a --query 'Volumes[0].VolumeId' --output text)"

AWS_EBS = lesson(
    "aws-add-a-data-disk", "AWS", "intermediate", "Add disk space to a database server",
    "Snapshot first, learn why a disk from another zone will not attach, then create and attach the right one.",
    "An EBS volume is a network disk that lives in one availability zone. It can only attach to a server in the same zone.",
    "A bookcase delivered to the wrong building cannot be used upstairs in yours.",
    "Running out of space is common; losing data while fixing it is avoidable.",
    ["volume | a virtual disk", "snapshot | a point in time copy", "availability zone | one data centre group in a region",
     "device name | how the server sees the disk"],
    "flowchart LR\n  db[\"orders-db (1a)\"] --- root[\"root volume (1a)\"]\n  db --- data[\"data volume (1a)\"]\n  spare[\"spare (1b)\"] -.cannot attach.- db",
    ["snapshot | way back | no recovery", "zone | must match | attach fails", "encryption | protects data at rest | audit finding"],
    ["InvalidVolume.ZoneMismatch | describe-volumes and describe-instances | create in the instance's zone",
     "Disk attached but no space | the filesystem | format and mount it in the operating system",
     "Volume stuck in use | describe-volumes | detach from the other instance"],
    "After attaching, the operating system still needs a filesystem and a mount point, plus an fstab entry.",
    (see("look", "Read the server and disks", "Find the server's zone and the free volumes.",
         ["aws ec2 describe-instances", "aws ec2 describe-volumes"], how="The server is in us-east-1a; the spare volume is in us-east-1b."),
     task("snapshot", "Snapshot before the change", f"Snapshot the server's volume {_DB_ROOT}.", _root_snapshot,
          [f"aws ec2 create-snapshot --volume-id {_DB_ROOT} --description before-data-disk"], ["create-snapshot --volume-id"]),
     see("mismatch", "Try the spare", "Try to attach the spare volume and read the error.",
         [f"aws ec2 attach-volume --volume-id {_SPARE} --instance-id {_DB} --device /dev/sdf"],
         how="ZoneMismatch: a volume never crosses zones.", ok_codes=_REFUSED),
     task("data", "Create it in the right zone", "Create an encrypted 100 GiB volume in us-east-1a and attach it as /dev/sdf.", _data_volume,
          ["aws ec2 create-volume --availability-zone us-east-1a --size 100 --volume-type gp3 --encrypted",
           f"aws ec2 attach-volume --volume-id {_NEW_VOLUME} --instance-id {_DB} --device /dev/sdf"],
          ["Create with --availability-zone us-east-1a, then attach the new volume id."],
          how="On a real account, attach the VolumeId that create-volume printed. Picking the first available volume in the zone, "
              "as the shortcut command here does, can attach an old disk that holds someone else's data.")),
    ("Why did the spare volume not attach?",
     ["It was too small", "It is in a different availability zone", "It was not encrypted", "The name was taken"], 1,
     "EBS volumes are bound to a zone."),
    consoles=((_W, "aws-orders-disk"),))


# =========================================================================== advanced 1: rotate a key
_OLD_KEY = "AKIA" + "OLDCIKEY00000001"


@world("aws-rotate-ci-key")
def _rotate_world(state):
    _kit().fresh_world(state)
    _add_user(state, "ci-deploy", ["PowerUserAccess"], [_OLD_KEY])


def _keys(env, name="ci-deploy"):
    return (_user(env, name) or {}).get("accessKeys") or []


def _second_key(env):
    fresh = [k for k in _keys(env) if k["id"] != _OLD_KEY and k.get("status") == "Active"]
    return bool(fresh), "ci-deploy has no new active key."


def _old_off(env):
    old = _row(_keys(env), "id", _OLD_KEY)
    if old and old.get("status") != "Inactive":
        return False, "The old key is still active."
    return _second_key(env)


def _old_gone(env):
    if _row(_keys(env), "id", _OLD_KEY):
        return False, "The old key still exists."
    return _second_key(env)


AWS_ROTATE = lesson(
    "aws-rotate-access-key", "AWS", "advanced", "Rotate a pipeline's access key without breaking it",
    "Create the second key, move the pipeline, deactivate the old key and delete it only afterwards.",
    "An access key is a password for programs. A user may hold two, so the new one can be in place before the old one goes.",
    "Cutting a new office key and checking it opens the door before you melt the old one.",
    "Old keys are a standing risk, and deleting one too early stops every deployment.",
    ["access key | key id and secret for programs", "inactive | disabled but not deleted", "rotation | replacing a secret on a schedule",
     "roll back | reactivate the old key"],
    "sequenceDiagram\n  participant O as operator\n  participant I as IAM\n  participant P as pipeline\n  O->>I: create second key\n  O->>P: store new key\n  O->>I: deactivate old\n  O->>I: delete old",
    ["two key slots | overlap without downtime | hard cut-over", "inactive step | reversible test | unrecoverable mistake",
     "delete | ends the exposure | forgotten live keys"],
    ["LimitExceeded | list-access-keys | remove an unused key first", "Pipeline fails after deactivation | reactivate the old key | find where it is still stored",
     "Unknown key age | list-access-keys | check CreateDate"],
    "Better still, give pipelines short-lived role credentials so there is no long-lived key to rotate.",
    (see("list", "Look at the keys", "List ci-deploy's keys.", ["aws iam list-access-keys --user-name ci-deploy"], how="One old, active key."),
     task("new", "Create the second key", "Create a new key for ci-deploy.", _second_key,
          ["aws iam create-access-key --user-name ci-deploy"], ["The secret is shown once."]),
     task("off", "Deactivate the old key", "With the pipeline on the new key, switch the old one off.", _old_off,
          [f"aws iam update-access-key --user-name ci-deploy --access-key-id {_OLD_KEY} --status Inactive"], ["update-access-key --status Inactive"]),
     task("delete", "Delete the old key", "Nothing broke. Remove the old key.", _old_gone,
          [f"aws iam delete-access-key --user-name ci-deploy --access-key-id {_OLD_KEY}"], ["delete-access-key"])),
    ("Why deactivate before deleting?", ["It is faster", "It can be undone if something still uses the key", "AWS requires a day", "To save money"], 1,
     "An inactive key can be reactivated; a deleted one cannot."),
    consoles=((_W, "aws-rotate-ci-key"),))


# =========================================================================== advanced 2: private subnet with no way out
_PRIVATE_RT, _EIP, _BATCH = "rtb-0private00000001", "eipalloc-0nat000000001", "i-0fff6666batch00001"


@world("aws-private-egress")
def _egress_world(state):
    kit = _kit()
    kit.fresh_world(state)
    for table in state["routeTables"]:
        table["associations"] = [s for s in table.get("associations") or [] if s != kit.SUBNET_C]
    state["routeTables"].append({"id": _PRIVATE_RT, "region": kit.REGION, "vpcId": kit.VPC, "main": False, "associations": [kit.SUBNET_C],
                                 "routes": [{"dest": "172.31.0.0/16", "target": "local"}]})
    state["elasticIps"] = [{"allocationId": _EIP, "region": kit.REGION, "publicIp": "198.51.100.90", "associationId": None,
                            "instanceId": None, "domain": "vpc"}]
    kit.add_instance(state, _BATCH, "batch-worker", subnet=kit.SUBNET_C, sgs=[kit.DEFAULT_SG], ip="172.31.40.10")


def _nat_public(env):
    state = _state(env)
    public = {_kit().SUBNET_A, _kit().SUBNET_B}
    nats = state.get("natGateways") or []
    if not nats:
        return False, "There is no NAT gateway."
    return all(n.get("subnetId") in public for n in nats), "A NAT gateway must sit in a public subnet."


def _private_route(env):
    state = _state(env)
    nats = {n.get("id") for n in state.get("natGateways") or []}
    table = _row(state.get("routeTables"), "id", _PRIVATE_RT) or {}
    ok = any(r.get("dest") == "0.0.0.0/0" and r.get("target") in nats for r in table.get("routes") or [])
    if not ok:
        return False, "The private route table has no default route to the NAT gateway."
    return _nat_public(env)


AWS_NAT = lesson(
    "aws-private-subnet-egress", "AWS", "advanced", "A private server that cannot download updates",
    "Read the route tables, put a NAT gateway in a public subnet and route the private subnet through it.",
    "A private subnet has no path from the internet. A NAT gateway lets its servers start connections outwards only.",
    "A post room that sends your letters and passes back replies, but lets no stranger walk in.",
    "Servers stay unreachable from outside and can still patch themselves.",
    ["route table | where a subnet sends traffic", "NAT gateway | outbound only translation", "public subnet | routes to an internet gateway",
     "Elastic IP | a fixed public address"],
    "flowchart LR\n  batch[\"batch-worker (private)\"] --> nat[\"NAT gateway (public subnet)\"] --> igw[\"internet gateway\"] --> internet",
    ["private route | sends traffic to NAT | no downloads", "NAT placement | needs the internet itself | NAT cannot reach out",
     "Elastic IP | the address the world sees | creation fails"],
    ["Downloads time out | describe-route-tables | add 0.0.0.0/0 to NAT", "NAT exists but no traffic | which subnet it is in | it must be public",
     "NAT bill high | traffic to S3 | use a gateway VPC endpoint"],
    "NAT gateways are billed per hour and per gigabyte, and one per availability zone avoids a single point of failure.",
    (see("routes", "Read the routes", "Show the route tables and any NAT gateways.",
         ["aws ec2 describe-route-tables", "aws ec2 describe-nat-gateways"], how="The private table only has the local route."),
     task("nat", "Create the NAT gateway", f"Put it in public subnet subnet-0a1b2c3d4e5f10001 with the address {_EIP}.", _nat_public,
          [f"aws ec2 create-nat-gateway --subnet-id subnet-0a1b2c3d4e5f10001 --allocation-id {_EIP}"],
          ["create-nat-gateway --subnet-id --allocation-id"]),
     task("route", "Route the private subnet", f"Add a default route in {_PRIVATE_RT} to the NAT gateway.", _private_route,
          [f"aws ec2 create-route --route-table-id {_PRIVATE_RT} --destination-cidr-block 0.0.0.0/0 --nat-gateway-id "
           "$(aws ec2 describe-nat-gateways --query 'NatGateways[0].NatGatewayId' --output text)"],
          ["create-route --route-table-id --destination-cidr-block 0.0.0.0/0 --nat-gateway-id"])),
    ("Where must a public NAT gateway be placed?",
     ["In the private subnet", "In a public subnet", "Outside the VPC", "On the instance"], 1, "It needs the internet gateway itself."),
    consoles=((_W, "aws-private-egress"),), minutes=25)


# =========================================================================== production 1: recover objects
_REPORTS = "fixitlab-finance-reports"
_MARKER, _BAD_VERSION = "dm0000000000000000000000000deleted1", "v000000000000000000000000000broken2"


@world("aws-recover-objects")
def _objects_world(state):
    kit = _kit()
    kit.fresh_world(state)
    bucket = kit.add_bucket(state, _REPORTS, [("config/rates.json", 12), ("2026/q3-summary.pdf", 48211)])
    bucket["objects"][0]["versionId"] = _BAD_VERSION
    bucket["noncurrent"] = [
        {"key": "config/rates.json", "size": 2318, "modified": "2026-09-01T09:00:00Z", "versionId": "v000000000000000000000000000good001"},
        {"key": "2026/q2-summary.pdf", "size": 51002, "modified": "2026-07-03T09:00:00Z", "versionId": "v000000000000000000000000000good002"},
        {"key": "2026/q2-summary.pdf", "versionId": _MARKER, "marker": True, "modified": "2026-10-01T08:55:00Z"},
    ]


def _object(env, key):
    return _row((_row(_state(env).get("s3Buckets"), "name", _REPORTS) or {}).get("objects"), "key", key)


def _report_back(env):
    found = _object(env, "2026/q2-summary.pdf")
    return bool(found) and found.get("size") == 51002, "2026/q2-summary.pdf is not back."


def _rates_back(env):
    found = _object(env, "config/rates.json")
    return bool(found) and found.get("size") == 2318, "config/rates.json is still not the good version."


AWS_VERSIONS = lesson(
    "aws-recover-from-versioning", "AWS", "production", "Recover a deleted report and an overwritten file",
    "Use S3 versions to undo a delete and a bad overwrite without losing anything else.",
    "A versioned bucket keeps old copies. Deleting only puts a marker on top; removing the marker brings the file back.",
    "A crossing-out in pencil that you can rub away.",
    "Restores are asked for under pressure; versioning turns them into two commands, if you know which version is which.",
    ["version id | names one copy", "delete marker | hides an object", "noncurrent | an older copy", "latest | what a plain read returns"],
    "flowchart TB\n  marker[\"delete marker (latest)\"] --> old[\"q2 summary, older version\"]\n  bad[\"rates.json broken (latest)\"] --> good[\"rates.json good version\"]",
    ["list-object-versions | shows the history | you assume it is lost", "version-id delete | removes exactly one layer | wrong layer removed",
     "versioning | keeps copies | no way back"],
    ["File gone from listing | list-object-versions | delete the delete marker", "File present but wrong | compare sizes and dates | delete the bad version",
     "No versions listed | get-bucket-versioning | restore from a backup instead"],
    "Deleting with a version id is permanent: copy the bad version aside first if anyone needs to investigate it.",
    (see("missing", "See what is there", "List the bucket and check versioning.",
         [f"aws s3api list-objects-v2 --bucket {_REPORTS}", f"aws s3api get-bucket-versioning --bucket {_REPORTS}"],
         how="The Q2 summary is missing and rates.json is only a few bytes. Versioning is on."),
     see("history", "Read the history", "List every version and delete marker.", [f"aws s3api list-object-versions --bucket {_REPORTS}"],
         how="Find the delete marker on q2-summary and the latest, tiny version of rates.json."),
     task("undelete", "Bring back the report", "Remove the delete marker.", _report_back,
          [f"aws s3api delete-object --bucket {_REPORTS} --key 2026/q2-summary.pdf --version-id {_MARKER}"],
          ["delete-object --key --version-id the marker's id"]),
     task("rollback", "Undo the overwrite", "Remove only the broken version of config/rates.json.", _rates_back,
          [f"aws s3api delete-object --bucket {_REPORTS} --key config/rates.json --version-id {_BAD_VERSION}"],
          ["Delete the latest version id, not the older one."])),
    ("What does deleting an object without a version id do in a versioned bucket?",
     ["Erases all versions", "Adds a delete marker", "Nothing", "Deletes the newest version for good"], 1, "Older versions remain."),
    consoles=((_W, "aws-recover-objects"),), minutes=25)


# =========================================================================== production 2: a leaked key
_LEAKED = "AKIA" + "LEAKEDKEY0000001"
_ROGUE_KEY = "AKIA" + "ROGUEKEY00000001"
_MINER, _LIVE = "i-0999miner000000001", "i-0888api00000000001"


@world("aws-leaked-key")
def _leak_world(state):
    kit = _kit()
    kit.fresh_world(state)
    _add_user(state, "backup-svc", ["AdministratorAccess"], [_LEAKED])
    _add_user(state, "support-temp", ["AdministratorAccess"], [_ROGUE_KEY])
    _add_user(state, "ci-deploy", ["PowerUserAccess"])
    kit.add_instance(state, _LIVE, "orders-api", sgs=[kit.DEFAULT_SG], ip="172.31.5.10")
    kit.add_instance(state, _MINER, "x", sgs=[kit.DEFAULT_SG], ip="172.31.5.99", itype="c5.4xlarge")
    state["events"] = [{"time": f"2026-10-01T03:{minute}:00Z", "severity": "info", "message": text} for minute, text in (
        ("19", f"RunInstances {_MINER} c5.4xlarge by support-temp from 198.51.100.66"),
        ("15", "CreateAccessKey for support-temp by backup-svc from 198.51.100.66"),
        ("14", "AttachUserPolicy AdministratorAccess to support-temp by backup-svc from 198.51.100.66"),
        ("13", "CreateUser support-temp by backup-svc from 198.51.100.66"),
        ("11", f"GetCallerIdentity with {_LEAKED} (backup-svc) from 198.51.100.66"),
    )]


def _leak_off(env):
    key = _row(_keys(env, "backup-svc"), "id", _LEAKED)
    return not key or key.get("status") == "Inactive", "The leaked key still works."


def _rogue_gone(env):
    if _user(env, "support-temp"):
        return False, "The attacker's user support-temp still exists."
    return _user(env, "ci-deploy") is not None, "A legitimate user was removed."


def _miner_gone(env):
    if not _is(env, _MINER, "shutting-down", "terminated"):
        return False, "The unknown instance is still there."
    return _is(env, _LIVE, "running"), "The production API server is not running."


AWS_LEAK = lesson(
    "aws-leaked-access-key", "AWS", "production", "Respond to a leaked access key",
    "Stop the key, follow what it did, and remove the attacker's user and server while production keeps running.",
    "If a key leaks, whoever has it is that user. Disable it first, then look for everything it created.",
    "Cancel the stolen card first, then check the statement.",
    "Attackers create their own users and servers so that they stay after the first key is gone.",
    ["CloudTrail | the record of API calls", "persistence | the attacker's way back in", "containment | stop the damage first",
     "evidence | what you record before removing"],
    "flowchart LR\n  leak[\"leaked key\"] --> user[\"new admin user\"] --> miner[\"mining server\"]",
    ["event history | what happened | something stays behind", "deactivate | immediate stop | attacker continues", "clean up | removes persistence | they return"],
    ["Unknown admin user | cloudtrail lookup-events | remove its keys and the user", "DeleteConflict | list-access-keys | delete the keys first",
     "Unknown large instances | describe-instances | terminate after noting them"],
    "Also tell the security team, check other regions, rotate any secret the key could read and record the timeline.",
    (see("events", "Read what happened", "Read the recent API events.", ["aws cloudtrail lookup-events"],
         how="backup-svc's key was used from an unknown address to create support-temp, which started a server."),
     task("contain", "Disable the leaked key", "Deactivate backup-svc's key. Keep it for the investigation.", _leak_off,
          [f"aws iam update-access-key --user-name backup-svc --access-key-id {_LEAKED} --status Inactive"],
          ["list-access-keys shows the id."]),
     task("user", "Remove the attacker's user", "Delete support-temp and its key.", _rogue_gone,
          ["aws iam list-access-keys --user-name support-temp",
           f"aws iam delete-access-key --user-name support-temp --access-key-id {_ROGUE_KEY}",
           "aws iam detach-user-policy --user-name support-temp --policy-arn arn:aws:iam::aws:policy/AdministratorAccess",
           "aws iam delete-user --user-name support-temp"],
          ["A user cannot be deleted while it has access keys."]),
     task("server", "Remove the attacker's server", "Find the instance the events name and terminate it, and only it.", _miner_gone,
          ["aws ec2 describe-instances", f"aws ec2 terminate-instances --instance-ids {_MINER}"], ["Check the id against the events."])),
    ("What is the first action when a key is known to be leaked?",
     ["Write the report", "Deactivate the key", "Delete the account", "Restart the servers"], 1, "Containment comes first."),
    consoles=((_W, "aws-leaked-key"),), minutes=30)


LESSONS = (AWS_IAM, AWS_EC2, AWS_SG, AWS_EBS, AWS_ROTATE, AWS_NAT, AWS_VERSIONS, AWS_LEAK)
