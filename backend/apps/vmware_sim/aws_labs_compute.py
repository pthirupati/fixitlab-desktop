"""Graded AWS compute labs: instance status checks with a CloudWatch recovery alarm, EBS resize with filesystem growth."""

from __future__ import annotations

from . import aws_labs as L
from . import aws_labs_model as m
from .aws_labs import register, rule

# ═══ 5. aws-ec2-status-check-impaired ════════════════════════════════════════
ORD = "i-0c5d7e9f1a3b20402"
WRK = "i-0c5d7e9f1a3b20403"
OLD_ORD = "i-0c5d7e9f1a3b20499"  # the instance this alarm was created for, replaced months ago
ORD_SG = "sg-0c5d7e9f1a3b20411"
ORIG_HOST = "h-0a1b2c3d4e5f"
ALARM = "orders-api-01-system-check"
RECOVER = "arn:aws:automate:us-east-1:ec2:recover"


def _setup_status(state: dict) -> None:
    L.fresh_world(state)
    L.add_volume(state, "vol-0c5d7e9f1a3b20421", 20, attached=ORD, device="/dev/xvda")
    L.add_volume(state, "vol-0c5d7e9f1a3b20422", 20, attached=WRK, device="/dev/xvda")
    L.add_sg(state, ORD_SG, "orders-sg", "Orders API", [rule("TCP", 443, "0.0.0.0/0", "HTTPS")])
    o = L.add_instance(state, ORD, "orders-api-01", sgs=[ORD_SG], ip="172.31.9.40", public="54.210.123.46", itype="t3.medium",
                       root_vol="vol-0c5d7e9f1a3b20421", tags={"Environment": "production", "Service": "orders"}, host=ORIG_HOST, protect=True)
    o["impairment"] = "system"
    o["statusChecks"] = "1/2"
    o["checks"] = {"system": "impaired", "instance": "passed", "reachability": "impaired", "summary": "1/2"}
    L.add_instance(state, WRK, "orders-worker-01", sgs=[ORD_SG], ip="172.31.9.41", itype="t3.medium",
                   root_vol="vol-0c5d7e9f1a3b20422", tags={"Environment": "production", "Service": "orders"})
    state["elasticIps"].append({"allocationId": "eipalloc-0c5d7e9f1a3b20431", "region": L.REGION, "publicIp": "54.210.123.46",
                                "associationId": "eipassoc-0c5d7e9f1a3b20432", "instanceId": ORD, "domain": "vpc"})
    L.add_alarm(state, name=ALARM, metric="StatusCheckFailed_System", namespace="AWS/EC2", dimensions={"InstanceId": OLD_ORD},
                comparison="GreaterThanThreshold", thresholdValue=1.0, period=60, evaluationPeriods=2, statistic="Maximum",
                treatMissingData="missing", alarmActions=[], description="Auto-recover orders-api-01 when the underlying host fails")


def _alarm(s):
    return m.find(s.get("cwAlarms"), "name", ALARM) or {}


def _st_recovered(s):
    o = L.inst(s, ORD)
    if o.get("state") != "running":
        return False, f"orders-api-01 is {o.get('state')}; bring it back to running"
    if o.get("impairment") or o.get("statusChecks") != "2/2":
        return False, "orders-api-01 still reports 1/2 status checks"
    if o.get("hostId") == ORIG_HOST:
        return False, "orders-api-01 is still on the original host"
    return True, ""


def _st_alarm_target(s):
    a = _alarm(s)
    ok = (a.get("namespace") == "AWS/EC2" and a.get("metric") == "StatusCheckFailed_System"
          and (a.get("dimensions") or {}).get("InstanceId") == ORD)
    return ok, "the alarm is not yet watching StatusCheckFailed_System for orders-api-01"


def _st_alarm_action(s):
    a = _alarm(s)
    if not m.alarm_can_fire(a):
        return False, "the alarm's condition can still never be met, so it cannot fire"
    if RECOVER not in (a.get("alarmActions") or []):
        return False, "the alarm has no EC2 recover action yet"
    return True, ""


def _st_final(s):
    for pred in (_st_recovered, _st_alarm_target, _st_alarm_action):
        ok, why = pred(s)
        if not ok:
            return False, why
    state = m.alarm_state(s, _alarm(s))
    return state == "OK", f"the alarm is {state}; it should read OK once the instance is healthy and the alarm is correct"


def _st_c_instance(s):
    o = L.inst(s, ORD)
    return bool(o) and o.get("state") != "terminated" and o.get("disableApiTermination") is True and any(
        e.get("instanceId") == ORD for e in s.get("elasticIps") or []), \
        "orders-api-01 must keep its identity: same instance, termination protection on, Elastic IP 54.210.123.46 still associated"


def _st_c_worker(s):
    return L.inst(s, WRK).get("state") == "running", "orders-worker-01 was disturbed; only orders-api-01 is affected"


register("aws-ec2-status-check-impaired", title="Orders API fails its system status check and nobody was paged",
         ticket="orders-api-01 shows 1/2 status checks and customers see errors. The CloudWatch alarm that should have auto-recovered it never "
                "fired. Recover the instance without replacing it, then repair the alarm so the next host failure recovers itself.",
         setup=_setup_status,
         tasks=[("recover", "Recover orders-api-01 so it passes both status checks, keeping the same instance.",
                 "A SYSTEM status check failure is the AWS host. Reboot keeps the same host; stop then start moves the instance to a new host.", _st_recovered),
                ("alarm-target", "Make the alarm watch orders-api-01's StatusCheckFailed_System metric.",
                 "CloudWatch > Alarms > orders-api-01-system-check > Edit: the InstanceId dimension points at a retired instance.", _st_alarm_target),
                ("alarm-action", "Make the alarm able to fire and give it the EC2 recover action.",
                 "The metric is 0 or 1, so a threshold of > 1 never fires. Add the action arn:aws:automate:us-east-1:ec2:recover.", _st_alarm_action),
                ("alarm-ok", "Confirm the alarm now evaluates to OK for the healthy instance.",
                 "The alarm state is computed from the metric of the instance it watches.", _st_final)],
         constraints=[_st_c_instance, _st_c_worker],
         limitations=["Stop and start completes in a few seconds and always lands on a healthy host; real capacity can delay a start.",
                      "Only a system impairment is modelled here; an instance-level impairment (OS fault) would be fixed from inside the guest.",
                      "Alarm evaluation is instantaneous (no evaluation periods or datapoint history)."])


# ═══ 6. aws-ebs-grow-data-volume ═════════════════════════════════════════════
REP = "i-0d6e8f0a2b4c20503"
ROOT_VOL = "vol-0e7f9a1b3c5d20501"
DATA_VOL = "vol-0e7f9a1b3c5d20502"
OTHER_VOL = "vol-0e7f9a1b3c5d20503"


def _setup_ebs(state: dict) -> None:
    L.fresh_world(state)
    L.add_role(state, "reports-ssm-role", "ec2.amazonaws.com", ["AmazonSSMManagedInstanceCore"])
    L.add_volume(state, ROOT_VOL, 8, attached=REP, device="/dev/xvda")
    L.add_volume(state, DATA_VOL, 20, attached=REP, device="/dev/sdf")
    L.add_volume(state, OTHER_VOL, 100, az="us-east-1b")  # an unattached archive volume in another AZ: a tempting wrong answer
    L.add_sg(state, "sg-0d6e8f0a2b4c20511", "reports-sg", "Reports host", [rule("TCP", 22, L.OFFICE_CIDR, "SSH from the office")])
    L.add_instance(state, REP, "reports-01", sgs=["sg-0d6e8f0a2b4c20511"], ip="172.31.9.60", itype="t3.large", role="reports-ssm-role",
                   root_vol=ROOT_VOL, tags={"Environment": "production", "Service": "reporting"},
                   guest={"disks": {
                       "nvme0n1": {"volume": ROOT_VOL, "partitions": [{"name": "nvme0n1p1", "size_gb": 8, "fs": "xfs", "fs_size_gb": 8, "mount": "/", "used_gb": 3.2}]},
                       "nvme1n1": {"volume": DATA_VOL, "partitions": [{"name": "nvme1n1p1", "size_gb": 20, "fs": "xfs", "fs_size_gb": 20, "mount": "/data", "used_gb": 19.4}]}}})


def _ebs_part(s):
    return L.inst(s, REP)["guest"]["disks"]["nvme1n1"]["partitions"][0]


def _ebs_vol(s):
    return m.find(s.get("volumes"), "id", DATA_VOL) or {}


def _ebs_grown(s):
    size = int(_ebs_vol(s).get("size") or 0)
    return size >= 40, f"the data volume is still {size} GiB"


def _ebs_partition(s):
    ok, why = _ebs_grown(s)
    if not ok:
        return False, why
    p, disk = _ebs_part(s), float(_ebs_vol(s).get("size") or 0)
    return p["size_gb"] >= disk - 0.01, "the partition on the data disk is still smaller than the disk"


def _ebs_fs(s):
    ok, why = _ebs_partition(s)
    if not ok:
        return False, why
    p = _ebs_part(s)
    return float(p["fs_size_gb"]) >= float(p["size_gb"]) - 0.01, "the filesystem mounted on /data is still smaller than its partition"


def _ebs_c_same(s):
    v = _ebs_vol(s)
    return v.get("attachedTo") == REP and v.get("device") == "/dev/sdf" and v.get("state") == "in-use", \
        "the original data volume must stay attached to reports-01 at /dev/sdf (growing it in place keeps the data)"


def _ebs_c_root(s):
    r = m.find(s.get("volumes"), "id", ROOT_VOL) or {}
    return int(r.get("size") or 0) == 8 and L.inst(s, REP).get("state") == "running", "the root volume and the running instance must be left alone"


register("aws-ebs-grow-data-volume", title="/data is 100% full: grow the EBS volume and the filesystem",
         ticket="The reporting jobs on reports-01 fail with 'No space left on device': /data (a 20 GiB EBS volume) is 97% full and growing. "
                "Grow it to at least 40 GiB in place, without detaching, replacing or stopping anything.",
         setup=_setup_ebs,
         tasks=[("volume", "Increase the EBS data volume to at least 40 GiB.",
                 "EC2 > Volumes > select the data volume > Modify volume. Sizes can only go up, and a volume can be modified once every 6 hours: choose the final size.", _ebs_grown),
                ("partition", "Grow the partition on the instance to use the new space.",
                 "Instance > Run command: lsblk shows the disk is bigger than the partition. growpart /dev/nvme1n1 1 extends partition 1.", _ebs_partition),
                ("filesystem", "Grow the XFS filesystem mounted on /data.",
                 "xfs_growfs -d /data (ext4 would use resize2fs on the device). Then df -h /data should show the larger size.", _ebs_fs)],
         constraints=[_ebs_c_same, _ebs_c_root],
         limitations=["The guest is a four-command model (lsblk, df, growpart, xfs_growfs, resize2fs), not a real Linux shell.",
                      "EBS reports the modification as 'optimizing' for 45 seconds and then 'completed'; the volume is usable throughout.",
                      "The new size is visible to the guest immediately after ModifyVolume, as on Nitro instances."])
