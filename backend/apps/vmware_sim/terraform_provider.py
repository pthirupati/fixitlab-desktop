"""A small, honest model of the AWS provider for the Terraform lab engine.

`SCHEMAS` says, per resource type, which arguments exist, which are required, which force a replacement when they change
(`ForceNew` in the real provider), which are computed by the cloud and which are sensitive. The "cloud" is a dict of
real objects held in the session (`tfw["cloud"]`): Terraform reads it on refresh, writes it on apply, and a lab can change
it out-of-band to model drift. Only the resource types below exist; anything else is rejected the way the real provider
rejects an unknown type, so a lab cannot pass with a resource the simulator cannot model.

Semantics follow the AWS provider documentation (registry.terraform.io/providers/hashicorp/aws). Where a detail is
simplified it is listed in `PROVIDER_LIMITATIONS`.
"""

from __future__ import annotations

import hashlib
from typing import Any

from . import terraform_providers_more as more

PROVIDER_VERSIONS = ["4.67.0", "5.31.0", "5.82.0", "5.100.0"]
PROVIDER_SOURCE = "registry.terraform.io/hashicorp/aws"
ACCOUNT_ID = "123456789012"
DEFAULT_REGION = "us-east-1"

PROVIDER_LIMITATIONS = [
    "Only a subset of AWS resource types and arguments is modelled; anything else is rejected like an unsupported type.",
    "The cloud is an in-session model, not AWS: IDs, ARNs and timings are generated, and no API rate limits or eventual consistency exist.",
]


def A(t: str = "string", flags: str = "o", default: Any = None) -> dict:
    """Attribute spec. flags: r required, o optional, c computed, f force-new (replace), s sensitive."""
    return {"t": t, "f": flags, "d": default}


def _tags() -> dict:
    return A("map(string)", "o")


_SG_RULE = {"attrs": {"from_port": A("number", "r"), "to_port": A("number", "r"), "protocol": A("string", "r"),
                      "cidr_blocks": A("list(string)", "o"), "description": A("string", "o", ""),
                      "security_groups": A("list(string)", "o")}, "max": None, "computed": True}

SCHEMAS: dict[str, dict] = {
    "aws_instance": {
        "attrs": {"ami": A("string", "rf"), "instance_type": A("string", "r"), "subnet_id": A("string", "oc"),
                  "availability_zone": A("string", "ocf"), "vpc_security_group_ids": A("list(string)", "oc"),
                  "key_name": A("string", "oc"), "user_data": A("string", "o"), "monitoring": A("bool", "oc", False),
                  "associate_public_ip_address": A("bool", "oc"), "tags": _tags(), "iam_instance_profile": A("string", "o"),
                  "id": A("string", "c"), "arn": A("string", "c"), "public_ip": A("string", "c"),
                  "private_ip": A("string", "c"), "instance_state": A("string", "c")},
        "blocks": {},
    },
    "aws_s3_bucket": {
        "attrs": {"bucket": A("string", "ocf"), "force_destroy": A("bool", "o", False), "tags": _tags(),
                  "id": A("string", "c"), "arn": A("string", "c"), "bucket_domain_name": A("string", "c"),
                  "region": A("string", "c")},
        "blocks": {},
    },
    "aws_s3_bucket_versioning": {
        "attrs": {"bucket": A("string", "rf"), "id": A("string", "c")},
        "blocks": {"versioning_configuration": {"attrs": {"status": A("string", "r")}, "max": 1, "min": 1}},
    },
    "aws_s3_bucket_public_access_block": {
        "attrs": {"bucket": A("string", "rf"), "block_public_acls": A("bool", "o", False),
                  "block_public_policy": A("bool", "o", False), "ignore_public_acls": A("bool", "o", False),
                  "restrict_public_buckets": A("bool", "o", False), "id": A("string", "c")},
        "blocks": {},
    },
    "aws_security_group": {
        "attrs": {"name": A("string", "ocf"), "name_prefix": A("string", "ocf"), "description": A("string", "of", "Managed by Terraform"),
                  "vpc_id": A("string", "ocf"), "tags": _tags(), "id": A("string", "c"), "arn": A("string", "c"),
                  "owner_id": A("string", "c")},
        "blocks": {"ingress": _SG_RULE, "egress": _SG_RULE},
    },
    "aws_security_group_rule": {
        "attrs": {"type": A("string", "rf"), "from_port": A("number", "rf"), "to_port": A("number", "rf"), "protocol": A("string", "rf"),
                  "security_group_id": A("string", "rf"), "cidr_blocks": A("list(string)", "of"),
                  "source_security_group_id": A("string", "ocf"), "description": A("string", "o"), "id": A("string", "c")},
        "blocks": {},
    },
    "aws_internet_gateway": {
        "attrs": {"vpc_id": A("string", "o"), "tags": _tags(), "id": A("string", "c"), "arn": A("string", "c")},
        "blocks": {},
    },
    "aws_eip": {
        "attrs": {"domain": A("string", "of", "vpc"), "tags": _tags(), "id": A("string", "c"), "allocation_id": A("string", "c"),
                  "public_ip": A("string", "c")},
        "blocks": {},
    },
    "aws_nat_gateway": {
        "attrs": {"allocation_id": A("string", "rf"), "subnet_id": A("string", "rf"), "tags": _tags(), "id": A("string", "c"),
                  "public_ip": A("string", "c")},
        "blocks": {},
    },
    "aws_route_table": {
        "attrs": {"vpc_id": A("string", "rf"), "tags": _tags(), "id": A("string", "c"), "arn": A("string", "c")},
        "blocks": {},
    },
    "aws_route": {
        "attrs": {"route_table_id": A("string", "rf"), "destination_cidr_block": A("string", "rf"), "gateway_id": A("string", "o"),
                  "nat_gateway_id": A("string", "o"), "id": A("string", "c")},
        "blocks": {},
    },
    "aws_route_table_association": {
        "attrs": {"subnet_id": A("string", "rf"), "route_table_id": A("string", "r"), "id": A("string", "c")},
        "blocks": {},
    },
    "aws_vpc": {
        "attrs": {"cidr_block": A("string", "rf"), "enable_dns_support": A("bool", "o", True),
                  "enable_dns_hostnames": A("bool", "o", False), "tags": _tags(), "id": A("string", "c"),
                  "arn": A("string", "c")},
        "blocks": {},
    },
    "aws_subnet": {
        "attrs": {"vpc_id": A("string", "rf"), "cidr_block": A("string", "rf"), "availability_zone": A("string", "ocf"),
                  "map_public_ip_on_launch": A("bool", "o", False), "tags": _tags(), "id": A("string", "c"),
                  "arn": A("string", "c")},
        "blocks": {},
    },
    "aws_db_instance": {
        "attrs": {"identifier": A("string", "ocf"), "engine": A("string", "oc"), "engine_version": A("string", "oc"),
                  "instance_class": A("string", "r"), "allocated_storage": A("number", "oc"),
                  "username": A("string", "oc"), "password": A("string", "os"), "db_name": A("string", "ocf"),
                  "skip_final_snapshot": A("bool", "o", False), "backup_retention_period": A("number", "oc"),
                  "storage_encrypted": A("bool", "ocf"), "deletion_protection": A("bool", "o", False),
                  "publicly_accessible": A("bool", "o", False), "multi_az": A("bool", "oc"), "tags": _tags(),
                  "id": A("string", "c"), "arn": A("string", "c"), "endpoint": A("string", "c"), "address": A("string", "c"),
                  "port": A("number", "oc")},
        "blocks": {},
    },
    "aws_kms_key": {
        "attrs": {"description": A("string", "o"), "policy": A("string", "oc"), "deletion_window_in_days": A("number", "o"),
                  "enable_key_rotation": A("bool", "o", False), "tags": _tags(), "id": A("string", "c"),
                  "arn": A("string", "c"), "key_id": A("string", "c")},
        "blocks": {},
    },
    "aws_kms_alias": {
        "attrs": {"name": A("string", "rf"), "target_key_id": A("string", "r"), "id": A("string", "c"),
                  "arn": A("string", "c")},
        "blocks": {},
    },
    "aws_iam_role": {
        "attrs": {"name": A("string", "ocf"), "assume_role_policy": A("string", "r"), "tags": _tags(),
                  "id": A("string", "c"), "arn": A("string", "c")},
        "blocks": {},
    },
    "aws_cloudwatch_log_group": {
        "attrs": {"name": A("string", "ocf"), "retention_in_days": A("number", "o", 0), "tags": _tags(),
                  "id": A("string", "c"), "arn": A("string", "c")},
        "blocks": {},
    },
    "aws_sqs_queue": {
        "attrs": {"name": A("string", "ocf"), "visibility_timeout_seconds": A("number", "o", 30),
                  "message_retention_seconds": A("number", "o", 345600), "tags": _tags(), "id": A("string", "c"),
                  "arn": A("string", "c")},
        "blocks": {},
    },
}

DATA_SCHEMAS: dict[str, dict] = {
    "aws_ami": {"attrs": {"most_recent": A("bool", "o"), "owners": A("list(string)", "o"), "id": A("string", "c"),
                          "name": A("string", "c"), "creation_date": A("string", "c"), "architecture": A("string", "c")},
                "blocks": {"filter": {"attrs": {"name": A("string", "r"), "values": A("list(string)", "r")}, "max": None, "min": 0}}},
    "aws_caller_identity": {"attrs": {"account_id": A("string", "c"), "arn": A("string", "c"), "id": A("string", "c"),
                                      "user_id": A("string", "c")}, "blocks": {}},
    "aws_region": {"attrs": {"name": A("string", "oc"), "id": A("string", "c")}, "blocks": {}},
    "aws_vpc": {"attrs": {"id": A("string", "oc"), "cidr_block": A("string", "oc"), "tags": A("map(string)", "o"), "arn": A("string", "c")},
                "blocks": {"filter": {"attrs": {"name": A("string", "r"), "values": A("list(string)", "r")}, "max": None, "min": 0}}},
    "aws_sqs_queue": {"attrs": {"name": A("string", "r"), "id": A("string", "c"), "arn": A("string", "c"), "url": A("string", "c")}, "blocks": {}},
    "aws_s3_bucket": {"attrs": {"bucket": A("string", "r"), "id": A("string", "c"), "arn": A("string", "c"), "region": A("string", "c")}, "blocks": {}},
    "terraform_remote_state": {"attrs": {"backend": A("string", "r"), "config": A("map(string)", "o"), "outputs": A("map(string)", "c")}, "blocks": {}},
}

# data sources that look up one object of the in-session account, and where a data argument differs from the resource's
DATA_LOOKUPS = {"aws_vpc": "aws_vpc", "aws_sqs_queue": "aws_sqs_queue", "aws_s3_bucket": "aws_s3_bucket"}
DATA_KEYS: dict[tuple[str, str], str] = {}

# resources whose cloud id is a natural key rather than a generated one
NATURAL_ID = {"aws_s3_bucket": "bucket", "aws_db_instance": "identifier", "aws_cloudwatch_log_group": "name",
              "aws_iam_role": "name", "aws_sqs_queue": "name"}
UNIQUE_BY = {
    "aws_s3_bucket": ("bucket", "BucketAlreadyOwnedByYou",
                      "creating S3 Bucket ({v}): BucketAlreadyOwnedByYou: Your previous request to create the named bucket succeeded and you already own it."),
    "aws_iam_role": ("name", "EntityAlreadyExists", "creating IAM Role ({v}): EntityAlreadyExists: Role with name {v} already exists."),
    "aws_db_instance": ("identifier", "DBInstanceAlreadyExists", "creating RDS DB Instance ({v}): DBInstanceAlreadyExists: DB instance already exists"),
    "aws_cloudwatch_log_group": ("name", "ResourceAlreadyExistsException",
                                 "creating CloudWatch Logs Log Group ({v}): ResourceAlreadyExistsException: The specified log group already exists"),
    "aws_sqs_queue": ("name", "QueueNameExists", "creating SQS Queue ({v}): QueueAlreadyExists: A queue already exists with the same name and a different value for attribute(s)"),
}

SCHEMAS.update(more.SCHEMAS)
DATA_SCHEMAS.update(more.DATA_SCHEMAS)
VERSIONS = {"aws": PROVIDER_VERSIONS, **more.VERSIONS}
PROVIDER_LIMITATIONS += more.LIMITATIONS


def provider_of(rtype: str) -> str:
    return str(rtype).split("_")[0]


SENSITIVE_ATTRS = {t: sorted(k for k, s in sc["attrs"].items() if "s" in s["f"]) for t, sc in SCHEMAS.items()}


def schema_for(rtype: str, mode: str = "managed") -> dict | None:
    return (SCHEMAS if mode == "managed" else DATA_SCHEMAS).get(rtype)


def force_new_attrs(rtype: str) -> set[str]:
    sc = SCHEMAS.get(rtype) or {}
    return {k for k, s in sc.get("attrs", {}).items() if "f" in s["f"]}


def computed_attrs(rtype: str, mode: str = "managed") -> set[str]:
    sc = schema_for(rtype, mode) or {}
    return {k for k, s in sc.get("attrs", {}).items() if "c" in s["f"]}


def required_attrs(rtype: str, mode: str = "managed") -> list[str]:
    sc = schema_for(rtype, mode) or {}
    return [k for k, s in sc.get("attrs", {}).items() if "r" in s["f"]]


def _h(*parts: Any, n: int = 17) -> str:
    return hashlib.blake2b("|".join(str(p) for p in parts).encode(), digest_size=16).hexdigest()[:n]


class Cloud:
    """The account the provider talks to. `store` is `tfw["cloud"]`: {id_key: {"type", "attrs"}} with id_key=type/id."""

    def __init__(self, tfw: dict):
        self.tfw = tfw
        self.store: dict = tfw.setdefault("cloud", {})

    @staticmethod
    def key(rtype: str, rid: str) -> str:
        return f"{rtype}/{rid}"

    def next_gen(self) -> int:
        self.tfw["gen"] = int(self.tfw.get("gen") or 0) + 1
        return self.tfw["gen"]

    def new_id(self, rtype: str, attrs: dict, label: str) -> str:
        if provider_of(rtype) != "aws":
            return more.new_id(rtype, attrs, _h(rtype, label, self.next_gen(), n=32))
        nat = NATURAL_ID.get(rtype)
        if nat and attrs.get(nat):
            return str(attrs[nat])
        g = self.next_gen()
        h = _h(rtype, label, g)
        prefix = {"aws_instance": "i-0", "aws_vpc": "vpc-0", "aws_subnet": "subnet-0", "aws_security_group": "sg-0",
                  "aws_kms_key": "", "aws_kms_alias": "alias/", "aws_s3_bucket_versioning": "", "aws_security_group_rule": "sgrule-", "aws_internet_gateway": "igw-0", "aws_nat_gateway": "nat-0", "aws_route_table": "rtb-0", "aws_eip": "eipalloc-0", "aws_route_table_association": "rtbassoc-0", "aws_route": "r-",
                  "aws_s3_bucket_public_access_block": ""}.get(rtype, f"{rtype.replace('aws_', '')}-")
        if rtype == "aws_kms_key":
            return f"{h[:8]}-{h[8:12]}-{h[12:16]}-4a1b-9c7d-{_h(rtype, label, g, 'k', n=12)}"
        if rtype == "aws_kms_alias":
            return str(attrs.get("name"))
        if rtype in ("aws_s3_bucket_versioning", "aws_s3_bucket_public_access_block"):
            return str(attrs.get("bucket"))
        return f"{prefix}{h}"

    def exists(self, rtype: str, rid: str) -> bool:
        return self.key(rtype, rid) in self.store

    def read(self, rtype: str, rid: str) -> dict | None:
        row = self.store.get(self.key(rtype, rid))
        return None if row is None else dict(row["attrs"])

    def create(self, rtype: str, attrs: dict, label: str) -> tuple[str, dict]:
        """Create an object; raises ValueError("Code: message") like a failing API call."""
        taken = more.unique_error(rtype, attrs, _h(rtype, label), self.exists)
        if taken:
            raise ValueError(taken)
        uniq = UNIQUE_BY.get(rtype)
        if uniq and attrs.get(uniq[0]) is not None and self.exists(rtype, str(attrs[uniq[0]])):
            raise ValueError(uniq[2].format(v=attrs[uniq[0]]))
        if rtype == "aws_security_group":
            name = attrs.get("name") or f"{attrs.get('name_prefix') or 'terraform-'}{_h(label, self.next_gen(), n=20)}"
            attrs = dict(attrs, name=name)
            for row in self.store.values():
                if row["type"] == rtype and row["attrs"].get("name") == name and row["attrs"].get("vpc_id") == attrs.get("vpc_id"):
                    raise ValueError(f"creating Security Group ({name}): InvalidGroup.Duplicate: The security group '{name}' already exists for VPC '{attrs.get('vpc_id')}'")
        full = self._fill(rtype, attrs, label)
        rid = self.new_id(rtype, full, label)
        full["id"] = rid
        if provider_of(rtype) == "aws":
            self._computed(rtype, rid, full)
        else:
            more.computed(rtype, full, _h(rtype, rid, n=32), self.store)
        self.tfw["row_seq"] = int(self.tfw.get("row_seq") or 0) + 1
        self.store[self.key(rtype, rid)] = {"type": rtype, "attrs": full, "gen": self.tfw["row_seq"]}   # gen tells a re-created object from the original
        return rid, dict(full)

    def update(self, rtype: str, rid: str, attrs: dict) -> dict:
        row = self.store.get(self.key(rtype, rid))
        if row is None:
            raise ValueError(f"updating {rtype} ({rid}): NotFound: the object no longer exists")
        sc = (SCHEMAS.get(rtype) or {}).get("attrs", {})
        pure = {k for k, spec in sc.items() if "c" in spec["f"] and "o" not in spec["f"]}
        keep = {k: v for k, v in row["attrs"].items() if k in pure}
        # an optional+computed argument the config does not set keeps its current value
        for k, spec in sc.items():
            if "c" in spec["f"] and "o" in spec["f"] and k not in attrs and k in row["attrs"]:
                keep[k] = row["attrs"][k]
        extra = {k: v for k, v in row["attrs"].items() if k not in sc}   # attributes the provider schema does not own (e.g. console-only metadata)
        row["attrs"] = {**extra, **attrs, **keep, "id": rid}
        if provider_of(rtype) != "aws":
            more.computed(rtype, row["attrs"], _h(rtype, rid, n=32), self.store)
        return dict(row["attrs"])

    def delete(self, rtype: str, rid: str) -> None:
        """Delete an object; raises ValueError like the API when something still depends on it."""
        if rtype == "aws_security_group":
            for row in self.store.values():
                if row["type"] == "aws_instance" and rid in (row["attrs"].get("vpc_security_group_ids") or []):
                    raise ValueError(f"deleting Security Group ({rid}): DependencyViolation: resource {rid} has a dependent object")
        if rtype == "aws_subnet":
            for row in self.store.values():
                if row["type"] in ("aws_instance", "aws_nat_gateway") and row["attrs"].get("subnet_id") == rid:
                    raise ValueError(f"deleting EC2 Subnet ({rid}): DependencyViolation: The subnet '{rid}' has dependencies and cannot be deleted.")
        if rtype == "aws_eip":
            for row in self.store.values():
                if row["type"] == "aws_nat_gateway" and row["attrs"].get("allocation_id") == rid:
                    raise ValueError(f"releasing EC2 EIP ({rid}): AuthFailure: You do not have permission to access the specified resource (the address is in use by a NAT gateway).")
        if rtype == "aws_vpc":
            for row in self.store.values():
                if row["type"] in ("aws_subnet", "aws_security_group", "aws_internet_gateway", "aws_route_table") and row["attrs"].get("vpc_id") == rid:
                    raise ValueError(f"deleting EC2 VPC ({rid}): DependencyViolation: The vpc '{rid}' has dependencies and cannot be deleted")
        self.store.pop(self.key(rtype, rid), None)

    def mutate(self, rtype: str, rid: str, **changes: Any) -> None:
        """Out-of-band change (a console edit): used by lab setup to model drift."""
        row = self.store[self.key(rtype, rid)]
        row["attrs"].update(changes)

    def find(self, rtype: str, **match: Any) -> list[tuple[str, dict]]:
        return [(row["attrs"]["id"], row["attrs"]) for row in self.store.values()
                if row["type"] == rtype and all(row["attrs"].get(k) == v for k, v in match.items())]

    # -- internals ------------------------------------------------------------
    def _fill(self, rtype: str, attrs: dict, label: str) -> dict:
        out = dict(attrs)
        for k, spec in (SCHEMAS.get(rtype) or {}).get("attrs", {}).items():
            if k not in out and spec["d"] is not None and "c" not in spec["f"]:
                out[k] = spec["d"]
        defaults = {
            "aws_instance": {"availability_zone": f"{DEFAULT_REGION}a", "vpc_security_group_ids": [],
                             "monitoring": False, "associate_public_ip_address": False},
            "aws_db_instance": {"engine": "postgres", "engine_version": "15.4", "allocated_storage": 20,
                                "backup_retention_period": 0, "storage_encrypted": False, "multi_az": False, "port": 5432,
                                "username": "admin"},
            "aws_security_group": {"ingress": [], "egress": []},
            "aws_subnet": {"availability_zone": f"{DEFAULT_REGION}a"},
        }.get(rtype, {})
        for k, v in defaults.items():
            out.setdefault(k, v)
        if rtype in ("aws_instance", "aws_s3_bucket", "aws_security_group", "aws_vpc", "aws_subnet", "aws_db_instance",
                     "aws_kms_key", "aws_iam_role", "aws_cloudwatch_log_group", "aws_sqs_queue"):
            out.setdefault("tags", {})
        return out

    @staticmethod
    def _computed(rtype: str, rid: str, a: dict) -> None:
        arn_tpl = {
            "aws_instance": f"arn:aws:ec2:{DEFAULT_REGION}:{ACCOUNT_ID}:instance/{rid}",
            "aws_s3_bucket": f"arn:aws:s3:::{rid}",
            "aws_security_group": f"arn:aws:ec2:{DEFAULT_REGION}:{ACCOUNT_ID}:security-group/{rid}",
            "aws_vpc": f"arn:aws:ec2:{DEFAULT_REGION}:{ACCOUNT_ID}:vpc/{rid}",
            "aws_subnet": f"arn:aws:ec2:{DEFAULT_REGION}:{ACCOUNT_ID}:subnet/{rid}",
            "aws_db_instance": f"arn:aws:rds:{DEFAULT_REGION}:{ACCOUNT_ID}:db:{rid}",
            "aws_kms_key": f"arn:aws:kms:{DEFAULT_REGION}:{ACCOUNT_ID}:key/{rid}",
            "aws_kms_alias": f"arn:aws:kms:{DEFAULT_REGION}:{ACCOUNT_ID}:{rid}",
            "aws_iam_role": f"arn:aws:iam::{ACCOUNT_ID}:role/{rid}",
            "aws_cloudwatch_log_group": f"arn:aws:logs:{DEFAULT_REGION}:{ACCOUNT_ID}:log-group:{rid}",
            "aws_sqs_queue": f"arn:aws:sqs:{DEFAULT_REGION}:{ACCOUNT_ID}:{rid}",
        }
        if rtype in arn_tpl:
            a["arn"] = arn_tpl[rtype]
        if rtype == "aws_instance":
            h = _h(rid, n=8)
            a["public_ip"] = f"54.{int(h[:2], 16) % 200 + 20}.{int(h[2:4], 16)}.{int(h[4:6], 16) % 250 + 1}"
            a["private_ip"] = f"10.0.1.{int(h[6:8], 16) % 240 + 10}"
            a["instance_state"] = "running"
        if rtype == "aws_s3_bucket":
            a["bucket_domain_name"] = f"{rid}.s3.amazonaws.com"
            a["region"] = DEFAULT_REGION
        if rtype == "aws_security_group":
            a["owner_id"] = ACCOUNT_ID
        if rtype == "aws_eip":
            a["allocation_id"] = rid
            h = _h(rid, n=8)
            a["public_ip"] = f"3.{int(h[:2], 16) % 200 + 20}.{int(h[2:4], 16)}.{int(h[4:6], 16) % 250 + 1}"
        if rtype == "aws_nat_gateway":
            eip = (a.get("allocation_id") or "")
            a["public_ip"] = eip and f"3.{int(_h(eip, n=4)[:2], 16) % 200 + 20}.{int(_h(eip, n=4)[2:4], 16)}.7"
        if rtype == "aws_kms_key":
            a["key_id"] = rid
        if rtype == "aws_db_instance":
            a["address"] = f"{rid}.c9fixitlab.{DEFAULT_REGION}.rds.amazonaws.com"
            a["endpoint"] = f"{a['address']}:{a.get('port', 5432)}"
