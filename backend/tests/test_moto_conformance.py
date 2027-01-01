"""RM-012: the AWS CLI of the labs compared with Moto (development only; Moto is not shipped).

Each row is one step: the command typed in the lab terminal, and the same call made with boto3 against Moto. What is
compared is what a learner acts on: whether the call is refused, and with which AWS error code. Both sides start from
names that exist in neither account's seed data, so the two states stay comparable.
"""
import os
import re
import unittest
import uuid

from django.core.cache import cache
from django.test import SimpleTestCase

from apps.labs.provisioner.simulation.rhel_shell import RHELShell
from apps.vmware_sim import aws_engine

try:
    import boto3
    from botocore.exceptions import ClientError
    from moto import mock_aws
except ImportError:  # the unit-test job installs Moto; a plain checkout does not have it
    mock_aws = None

TRUST = '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ec2.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
POLICY = '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"s3:GetObject","Resource":"*"}]}'
ARN = "arn:aws:iam::123456789012:policy/moto-p1"

# (command, service, boto3 method, arguments)
ROWS = [
    (f"aws iam create-role --role-name moto-r1 --assume-role-policy-document '{TRUST}'", "iam", "create_role",
     {"RoleName": "moto-r1", "AssumeRolePolicyDocument": TRUST}),
    (f"aws iam create-role --role-name moto-r1 --assume-role-policy-document '{TRUST}'", "iam", "create_role",
     {"RoleName": "moto-r1", "AssumeRolePolicyDocument": TRUST}),
    (f"aws iam create-policy --policy-name moto-p1 --policy-document '{POLICY}'", "iam", "create_policy",
     {"PolicyName": "moto-p1", "PolicyDocument": POLICY}),
    (f"aws iam attach-role-policy --role-name moto-r1 --policy-arn {ARN}", "iam", "attach_role_policy",
     {"RoleName": "moto-r1", "PolicyArn": ARN}),
    ("aws iam delete-role --role-name moto-r1", "iam", "delete_role", {"RoleName": "moto-r1"}),
    (f"aws iam delete-policy --policy-arn {ARN}", "iam", "delete_policy", {"PolicyArn": ARN}),
    (f"aws iam detach-role-policy --role-name moto-r1 --policy-arn {ARN}", "iam", "detach_role_policy",
     {"RoleName": "moto-r1", "PolicyArn": ARN}),
    ("aws iam delete-role --role-name moto-r1", "iam", "delete_role", {"RoleName": "moto-r1"}),
    ("aws iam delete-role --role-name moto-r1", "iam", "delete_role", {"RoleName": "moto-r1"}),
    ("aws iam get-user --user-name moto-nobody", "iam", "get_user", {"UserName": "moto-nobody"}),
    ("aws iam create-group --group-name moto-g", "iam", "create_group", {"GroupName": "moto-g"}),
    ("aws iam create-group --group-name moto-g", "iam", "create_group", {"GroupName": "moto-g"}),
    ("aws s3api create-bucket --bucket moto-conf-bucket-1", "s3", "create_bucket", {"Bucket": "moto-conf-bucket-1"}),
    ("aws s3api delete-bucket --bucket moto-no-such-bucket-9", "s3", "delete_bucket", {"Bucket": "moto-no-such-bucket-9"}),
    ("aws s3api list-objects-v2 --bucket moto-no-such-bucket-9", "s3", "list_objects_v2", {"Bucket": "moto-no-such-bucket-9"}),
    ("aws s3api delete-bucket --bucket moto-conf-bucket-1", "s3", "delete_bucket", {"Bucket": "moto-conf-bucket-1"}),
    ("aws ec2 delete-security-group --group-id sg-0123456789abcdef0", "ec2", "delete_security_group",
     {"GroupId": "sg-0123456789abcdef0"}),
    ("aws ec2 terminate-instances --instance-ids i-0123456789abcdef0", "ec2", "terminate_instances",
     {"InstanceIds": ["i-0123456789abcdef0"]}),
    ("aws ec2 delete-volume --volume-id vol-0123456789abcdef0", "ec2", "delete_volume",
     {"VolumeId": "vol-0123456789abcdef0"}),
    ("aws ec2 delete-vpc --vpc-id vpc-0123456789abcdef0", "ec2", "delete_vpc", {"VpcId": "vpc-0123456789abcdef0"}),
    ("aws dynamodb describe-table --table-name moto-none", "dynamodb", "describe_table", {"TableName": "moto-none"}),
    ("aws sqs get-queue-url --queue-name moto-none", "sqs", "get_queue_url", {"QueueName": "moto-none"}),
    ("aws lambda get-function --function-name moto-none", "lambda", "get_function", {"FunctionName": "moto-none"}),
    ("aws rds describe-db-instances --db-instance-identifier moto-none", "rds", "describe_db_instances",
     {"DBInstanceIdentifier": "moto-none"}),
]
_CODE = re.compile(r"An error occurred \(([\w.]+)\)")


@unittest.skipUnless(mock_aws, "needs Moto (development only)")
class MotoConformanceTests(SimpleTestCase):
    def test_the_same_calls_are_refused_with_the_same_codes(self):
        cache.clear()
        self.addCleanup(cache.clear)
        sid = str(uuid.uuid4())
        aws_engine.get_state(sid)
        aws_engine.apply_action(sid, "login", {})
        shell = RHELShell(hostname="rhel-app01")
        shell.state.session_id = sid
        fake = {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing", "AWS_SESSION_TOKEN": "testing",
                "AWS_DEFAULT_REGION": "us-east-1"}
        before = {k: os.environ.get(k) for k in fake}
        os.environ.update(fake)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
                                 for k, v in before.items()])
        different = []
        with mock_aws():
            for command, service, method, args in ROWS:
                try:
                    getattr(boto3.client(service, region_name="us-east-1"), method)(**args)
                    expected = ""
                except ClientError as exc:
                    expected = exc.response["Error"]["Code"]
                out = shell.run(command)
                found = _CODE.search(out)
                got = found[1] if found else ""
                if got != expected:
                    different.append(f"{command}\n    Moto: {expected or 'accepted'}   lab: {out.strip()[:200] or 'accepted'}")
        self.assertEqual(different, [], "\n" + "\n".join(different))
