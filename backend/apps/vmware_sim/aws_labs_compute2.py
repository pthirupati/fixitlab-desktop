"""Graded AWS compute and storage labs, set 2: Systems Manager onboarding, instance-role S3 access, a detached root
volume, snapshot restore, termination protection and orphaned-resource clean-up."""

from __future__ import annotations

from . import aws_labs as L
from . import aws_labs_model as m
from .aws_labs import register, rule

ARN = "arn:aws:s3:::"


def _guest_root(vol: str) -> dict:
    return {"disks": {"nvme0n1": {"volume": vol, "partitions": [
        {"name": "nvme0n1p1", "size_gb": 8, "fs": "xfs", "fs_size_gb": 8, "mount": "/", "used_gb": 3.1}]}}}


# ═══ 17. aws-ssm-instance-unmanaged ══════════════════════════════════════════
INV, INV_ROOT, INV_ROLE = "i-0a1d3f5b7c9e40101", "vol-0a1d3f5b7c9e40111", "inventory-role"
SSM_POLICY = "AmazonSSMManagedInstanceCore"


def _setup_ssm(state: dict) -> None:
    L.fresh_world(state)
    L.add_role(state, INV_ROLE, "ec2.amazonaws.com", [])
    L.add_volume(state, INV_ROOT, 8, attached=INV, device="/dev/xvda")
    L.add_sg(state, "sg-0a1d3f5b7c9e40121", "inventory-sg", "Inventory host", [])
    L.add_instance(state, INV, "inventory-01", sgs=["sg-0a1d3f5b7c9e40121"], ip="172.31.8.31", root_vol=INV_ROOT, role="",
                   tags={"Service": "inventory"}, guest=_guest_root(INV_ROOT))


def _ssm_role(s):
    inst = L.inst(s, INV)
    return inst.get("iamRole") == INV_ROLE, "inventory-01 has no instance profile: attach inventory-role to it (it is the role built for this host)"


def _ssm_policy(s):
    ok, why = _ssm_role(s)
    if not ok:
        return False, why
    rl = m.role(s, INV_ROLE) or {}
    return SSM_POLICY in (rl.get("policies") or []), f"inventory-role does not have the {SSM_POLICY} managed policy, so Systems Manager cannot manage the instance"


def _ssm_run(s):
    ok, why = _ssm_policy(s)
    if not ok:
        return False, why
    hit = [x for x in s.get("ssm_log") or [] if x.get("instance") == INV and x.get("rc") == 0]
    return bool(hit), "no command has run successfully on inventory-01 through Run command yet (try df -h)"


def _ssm_c_admin(s):
    rl = m.role(s, INV_ROLE) or {}
    pols = rl.get("policies") or []
    bad = [p for p in pols if p in ("AdministratorAccess", "PowerUserAccess")]
    wild = [n for n, d in (rl.get("inlinePolicies") or {}).items() if any(st.get("Action") in ("*", ["*"]) for st in m._as_list(d.get("Statement")))]
    return not bad and not wild, "do not fix this with administrator-style access: the instance only needs the Systems Manager core policy"


register("aws-ssm-instance-unmanaged", title="Run Command cannot reach inventory-01",
         ticket="Patch Tuesday starts in an hour and inventory-01 does not show up as a managed instance: Run Command says it is not in a "
                "valid state. The role inventory-role was created for this host. Onboard it to Systems Manager with the least privilege "
                "that works, then prove it by running a command.",
         setup=_setup_ssm,
         tasks=[("profile", "Attach the instance profile inventory-role to inventory-01.",
                 "EC2 > Instances > inventory-01 > Security > Modify IAM role. An instance with no profile has no credentials for the SSM agent.", _ssm_role),
                ("policy", "Give inventory-role the AmazonSSMManagedInstanceCore managed policy.",
                 "IAM > Roles > inventory-role > Attach policy. That one managed policy is what Systems Manager needs, not administrator access.", _ssm_policy),
                ("run", "Run a command on inventory-01 through Run Command and see it succeed.",
                 "Instance > Run command: df -h", _ssm_run)],
         constraints=[_ssm_c_admin],
         limitations=["The SSM agent registers instantly once the role is right; in AWS it can take a few minutes.",
                      "Only a handful of Linux commands are modelled (df, lsblk, growpart, xfs_growfs, curl, nc)."])


# ═══ 18. aws-ec2-role-s3-denied ══════════════════════════════════════════════
REPGEN, REPGEN_ROLE = "i-0b2e4a6c8d0f40201", "report-gen-role"
BUCKET_OK, BUCKET_BAD, PAYROLL = "acme-reports-prd", "acme-reports-prod", "acme-payroll-prd"


def _setup_rolesw(state: dict) -> None:
    L.fresh_world(state)
    L.add_role(state, REPGEN_ROLE, "ec2.amazonaws.com", [SSM_POLICY], inline={"reports-access": {
        "Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": f"{ARN}{BUCKET_BAD}/input/*"}]}})
    L.add_volume(state, "vol-0b2e4a6c8d0f40211", 8, attached=REPGEN, device="/dev/xvda")
    L.add_sg(state, "sg-0b2e4a6c8d0f40221", "report-gen-sg", "Report generator", [])
    L.add_instance(state, REPGEN, "report-gen-01", sgs=["sg-0b2e4a6c8d0f40221"], ip="172.31.8.41", root_vol="vol-0b2e4a6c8d0f40211",
                   role=REPGEN_ROLE, guest=_guest_root("vol-0b2e4a6c8d0f40211"))
    L.add_bucket(state, BUCKET_OK, [("input/orders-2026-09.csv", 4_000_000), ("output/summary-2026-08.pdf", 120_000)], pab=True)
    L.add_bucket(state, PAYROLL, [("payroll/2026-09.csv", 900_000)], pab=True)


def _rl(s, action, bucket, key=None):
    res = ARN + bucket + (f"/{key}" if key else "")
    return m.iam_decide(s, REPGEN_ROLE, action, res)


def _rs_get(s):
    r = _rl(s, "s3:GetObject", BUCKET_OK, "input/orders-2026-09.csv")
    return r["allowed"], f"report-gen-role still cannot s3:GetObject on {ARN}{BUCKET_OK}/input/* ({r['decision']})"


def _rs_put(s):
    r = _rl(s, "s3:PutObject", BUCKET_OK, "output/summary-2026-09.pdf")
    return r["allowed"], f"report-gen-role still cannot s3:PutObject on {ARN}{BUCKET_OK}/output/* ({r['decision']})"


def _rs_final(s):
    for pred in (_rs_get, _rs_put):
        ok, why = pred(s)
        if not ok:
            return False, why
    for action, bucket, key in (("s3:DeleteObject", BUCKET_OK, "input/orders-2026-09.csv"), ("s3:GetObject", PAYROLL, "payroll/2026-09.csv"),
                                ("s3:PutObject", BUCKET_OK, "input/tampered.csv"), ("s3:ListAllMyBuckets", "*", None)):
        r = m.iam_decide(s, REPGEN_ROLE, action, ARN + bucket + (f"/{key}" if key else ""))
        if r["allowed"]:
            return False, f"the role can also {action} on {bucket}{'/' + key if key else ''}: grant only read on input/ and write on output/"
    return True, ""


def _rs_c_ssm(s):
    return SSM_POLICY in ((m.role(s, REPGEN_ROLE) or {}).get("policies") or []), "keep the SSM managed policy on the role"


register("aws-ec2-role-s3-denied", title="The report generator gets AccessDenied reading its own input bucket",
         ticket="report-gen-01 reads orders from s3://acme-reports-prd/input/ and writes PDFs to output/. Since the bucket was renamed, "
                "every run fails with AccessDenied. Fix the instance role with least privilege: read input/, write output/, nothing else.",
         setup=_setup_rolesw,
         tasks=[("read", "Let report-gen-role read objects under input/ in acme-reports-prd.",
                 "IAM > Roles > report-gen-role > inline policy reports-access: compare the bucket name in Resource with the real one, letter by letter.", _rs_get),
                ("write", "Let report-gen-role write objects under output/ in acme-reports-prd.",
                 "Add s3:PutObject on arn:aws:s3:::acme-reports-prd/output/*. Use the Policy tester with the role as principal to confirm.", _rs_put),
                ("least", "Confirm it still cannot delete, read the payroll bucket or write outside output/.",
                 "Policy tester: role report-gen-role, action s3:DeleteObject / s3:GetObject on acme-payroll-prd must be denied.", _rs_final)],
         constraints=[_rs_c_ssm],
         limitations=["Only the role's identity policies are evaluated; bucket policies, KMS key policies and VPC endpoint policies are not.",
                      "Condition keys other than region and resource tags are not populated in the Policy tester."])


# ═══ 19. aws-ec2-root-volume-detached ════════════════════════════════════════
LEGACY, LEGACY_ROOT, SCRATCH = "i-0c3f5b7d9e1a40301", "vol-0c3f5b7d9e1a40311", "vol-0c3f5b7d9e1a40312"


def _setup_root(state: dict) -> None:
    L.fresh_world(state)
    L.add_volume(state, LEGACY_ROOT, 30, vtype="gp3")  # detached for a snapshot and never reattached
    L.add_volume(state, SCRATCH, 50, vtype="gp3")      # a different, tempting available volume
    L.add_sg(state, "sg-0c3f5b7d9e1a40321", "legacy-sg", "Legacy app", [rule("TCP", 22, L.OFFICE_CIDR, "SSH from the office")])
    L.add_instance(state, LEGACY, "legacy-app-01", sgs=["sg-0c3f5b7d9e1a40321"], ip="172.31.8.51", root_vol=LEGACY_ROOT, state_="stopped",
                   tags={"Environment": "production"})
    state["volumes"][0]["tags"] = {"Name": "legacy-app-01 root"}
    state["volumes"][1]["tags"] = {"Name": "scratch-2026-q3"}


def _rv_attached(s):
    v = m.find(s.get("volumes"), "id", LEGACY_ROOT) or {}
    return v.get("attachedTo") == LEGACY and v.get("device") == "/dev/xvda", \
        "the original root volume vol-0c3f5b7d9e1a40311 must be attached to legacy-app-01 as /dev/xvda (the instance's root device)"


def _rv_running(s):
    ok, why = _rv_attached(s)
    if not ok:
        return False, why
    return L.inst(s, LEGACY).get("state") == "running", "legacy-app-01 is not running yet"


def _rv_final(s):
    ok, why = _rv_running(s)
    if not ok:
        return False, why
    return L.inst(s, LEGACY).get("statusChecks") == "2/2", "legacy-app-01 is running but has not passed both status checks yet"


def _rv_c_scratch(s):
    v = m.find(s.get("volumes"), "id", SCRATCH) or {}
    return bool(v) and v.get("state") == "available" and int(v.get("size") or 0) == 50, "the scratch volume is a different disk: leave it alone"


def _rv_c_inst(s):
    inst = L.inst(s, LEGACY)
    return inst.get("id") == LEGACY and inst.get("state") != "terminated", "the instance must not be replaced or terminated"


register("aws-ec2-root-volume-detached", title="legacy-app-01 will not start: its root volume is missing",
         ticket="legacy-app-01 has been stopped since the weekend backup job and now fails to start with 'root volume not attached'. "
                "Someone detached the disk to snapshot it. Bring the original server back; do not rebuild it and do not touch the other disks.",
         setup=_setup_root,
         tasks=[("attach", "Attach the instance's original root volume as /dev/xvda.",
                 "EC2 > Volumes: two volumes are 'available'. The root volume is the 30 GiB one tagged 'legacy-app-01 root' (vol-0c3f5b7d9e1a40311); attach it as /dev/xvda.", _rv_attached),
                ("start", "Start legacy-app-01.",
                 "Instance state > Start. A start fails while the root device is missing, with the reason in the error.", _rv_running),
                ("healthy", "Wait until legacy-app-01 passes both status checks.",
                 "EC2 > Instances > Status checks: 2/2 checks passed.", _rv_final)],
         constraints=[_rv_c_scratch, _rv_c_inst],
         limitations=["The guest operating system is not simulated: 'healthy' means the instance is running with its root volume attached.",
                      "Boot takes a few seconds; real instances take about a minute."])


# ═══ 20. aws-ebs-snapshot-restore ════════════════════════════════════════════
LEDGER, LEDGER_ROOT = "i-0d4a6c8e0f2b40401", "vol-0d4a6c8e0f2b40411"
SNAP_GOOD, SNAP_OLD, SNAP_BAD = "snap-0d4a6c8e0f2b40421", "snap-0d4a6c8e0f2b40422", "snap-0d4a6c8e0f2b40423"


def _setup_snap(state: dict) -> None:
    L.fresh_world(state)
    L.add_role(state, "ledger-ssm-role", "ec2.amazonaws.com", [SSM_POLICY])
    L.add_volume(state, LEDGER_ROOT, 8, attached=LEDGER, device="/dev/xvda")
    L.add_sg(state, "sg-0d4a6c8e0f2b40431", "ledger-sg", "Ledger host", [])
    L.add_instance(state, LEDGER, "ledger-db-01", sgs=["sg-0d4a6c8e0f2b40431"], ip="172.31.8.61", root_vol=LEDGER_ROOT,
                   role="ledger-ssm-role", tags={"Environment": "production"}, guest=_guest_root(LEDGER_ROOT))
    for sid, when, desc in ((SNAP_OLD, "2026-09-29T02:00:00Z", "nightly 2026-09-29"), (SNAP_GOOD, "2026-09-30T02:00:00Z", "nightly 2026-09-30"),
                            (SNAP_BAD, "2026-10-01T02:00:00Z", "nightly 2026-10-01 (taken AFTER the corruption at 01:40)")):
        state["snapshots"].append({"id": sid, "region": L.REGION, "volumeId": "vol-0d4a6c8e0f2b40499", "size": 100, "state": "completed",
                                   "progress": "100%", "encrypted": True, "started": when, "description": desc})


def _sr_restored(s):
    vols = [v for v in s.get("volumes") or [] if v.get("snapshotId") == SNAP_GOOD]
    if not vols:
        return False, "no volume has been created from the last good snapshot (nightly 2026-09-30, snap-0d4a6c8e0f2b40421)"
    v = vols[0]
    if v.get("az") != L.inst(s, LEDGER).get("az"):
        return False, f"the restored volume is in {v.get('az')} but ledger-db-01 is in {L.inst(s, LEDGER).get('az')}: a volume can only attach in its own AZ"
    return True, ""


def _sr_attached(s):
    ok, why = _sr_restored(s)
    if not ok:
        return False, why
    v = next(v for v in s["volumes"] if v.get("snapshotId") == SNAP_GOOD)
    return v.get("attachedTo") == LEDGER and v.get("device") == "/dev/sdf", "attach the restored volume to ledger-db-01 as /dev/sdf"


def _sr_final(s):
    ok, why = _sr_attached(s)
    if not ok:
        return False, why
    if any(v.get("snapshotId") == SNAP_BAD for v in s.get("volumes") or []):
        return False, "a volume from the corrupted 2026-10-01 snapshot exists: restoring from it would bring the corruption back (delete it)"
    return True, ""


def _sr_c_snaps(s):
    ids = {x.get("id") for x in s.get("snapshots") or []}
    return {SNAP_GOOD, SNAP_OLD, SNAP_BAD} <= ids, "do not delete snapshots during an incident: they are your evidence and your fallback"


def _sr_c_inst(s):
    return L.inst(s, LEDGER).get("state") == "running" and not any(
        v.get("attachedTo") == LEDGER and v.get("device") == "/dev/xvda" and v.get("id") != LEDGER_ROOT for v in s.get("volumes") or []), \
        "ledger-db-01 must keep running with its own root volume"


register("aws-ebs-snapshot-restore", title="Restore the ledger data volume from the last good snapshot",
         ticket="At 01:40 a bad migration corrupted the ledger data volume and it was deleted during clean-up. Restore the data from the "
                "newest snapshot that is still clean. Note which nightly snapshot ran before the corruption.",
         setup=_setup_snap,
         tasks=[("restore", "Create a volume from the last good snapshot, in the instance's Availability Zone.",
                 "EC2 > Snapshots: read the descriptions. The 2026-10-01 snapshot was taken after the corruption; use nightly 2026-09-30 (snap-0d4a6c8e0f2b40421) and create the volume in us-east-1a.", _sr_restored),
                ("attach", "Attach the restored volume to ledger-db-01 as /dev/sdf.",
                 "EC2 > Volumes > the new volume > Attach volume: instance ledger-db-01, device /dev/sdf.", _sr_attached),
                ("verify", "Make sure nothing from the corrupted snapshot was restored, and every snapshot is kept.",
                 "If you created a volume from snap-0d4a6c8e0f2b40423 by mistake, delete that volume (not the snapshot).", _sr_final)],
         constraints=[_sr_c_snaps, _sr_c_inst],
         limitations=["Snapshot contents are not simulated: a restored volume is identified by the snapshot it came from.",
                      "Volumes created from snapshots are available at once; real EBS restores lazily and benefits from fast snapshot restore."])


# ═══ 21. aws-termination-protection-cleanup ══════════════════════════════════
OLD = ["i-0e5b7d9f1a3c40501", "i-0e5b7d9f1a3c40502", "i-0e5b7d9f1a3c40503"]
BILLING = "i-0e5b7d9f1a3c40599"


def _setup_term(state: dict) -> None:
    L.fresh_world(state)
    L.add_sg(state, "sg-0e5b7d9f1a3c40511", "batch-sg", "Batch fleet", [])
    for n, iid in enumerate(OLD, 1):
        L.add_volume(state, f"vol-0e5b7d9f1a3c4052{n}", 8, attached=iid, device="/dev/xvda")
        L.add_instance(state, iid, f"old-batch-0{n}", sgs=["sg-0e5b7d9f1a3c40511"], ip=f"172.31.8.7{n}", root_vol=f"vol-0e5b7d9f1a3c4052{n}",
                       itype="m5.2xlarge", tags={"Status": "decommission", "Environment": "production"}, protect=True)
    L.add_volume(state, "vol-0e5b7d9f1a3c40529", 8, attached=BILLING, device="/dev/xvda")
    L.add_instance(state, BILLING, "billing-prod-01", sgs=["sg-0e5b7d9f1a3c40511"], ip="172.31.8.79", root_vol="vol-0e5b7d9f1a3c40529",
                   itype="m5.2xlarge", tags={"Status": "active", "Environment": "production"}, protect=True)


def _tp_unprotected(s):
    left = [i for i in OLD if L.inst(s, i).get("disableApiTermination") and L.inst(s, i).get("state") != "terminated"]
    return not left, f"termination protection is still on for {', '.join(left)}"


def _tp_terminated(s):
    ok, why = _tp_unprotected(s)
    if not ok:
        return False, why
    left = [i for i in OLD if L.inst(s, i).get("state") not in ("terminated", "shutting-down")]
    return not left, f"{', '.join(left)} still running: the Status=decommission instances should be terminated"


def _tp_final(s):
    ok, why = _tp_terminated(s)
    if not ok:
        return False, why
    b = L.inst(s, BILLING)
    return b.get("state") == "running" and b.get("disableApiTermination") is True, \
        "billing-prod-01 is active production: it must keep running with termination protection ON"


register("aws-termination-protection-cleanup", title="Terminate the decommissioned batch servers, and only those",
         ticket="Three m5.2xlarge batch servers tagged Status=decommission still cost money, and terminating them fails with "
                "OperationNotPermitted. billing-prod-01 has the same protection and is very much alive. Remove the old fleet without "
                "weakening protection on anything that stays.",
         setup=_setup_term,
         tasks=[("unprotect", "Turn off termination protection on the three decommissioned servers.",
                 "EC2 > Instances > old-batch-0N > Actions > Change termination protection. Only the instances tagged Status=decommission.", _tp_unprotected),
                ("terminate", "Terminate old-batch-01, old-batch-02 and old-batch-03.",
                 "Instance state > Terminate. A protected instance refuses with OperationNotPermitted.", _tp_terminated),
                ("keep", "Confirm billing-prod-01 is untouched: running and still protected.",
                 "Check its Details tab: Termination protection must be enabled.", _tp_final)],
         constraints=[lambda s: (L.inst(s, BILLING).get("tags", {}).get("Status") == "active", "billing-prod-01's tags must not be changed")],
         limitations=["Terminated instances disappear from the console after about an hour in AWS; here they stay listed as terminated.",
                      "EBS root volumes are set to delete on termination and are removed with the instance."])


# ═══ 22. aws-orphan-resource-cleanup ═════════════════════════════════════════
ORPHAN_VOLS = ["vol-0f6c8e0a2b4d40601", "vol-0f6c8e0a2b4d40602", "vol-0f6c8e0a2b4d40603"]
KEEP_VOL, LIVE_VOL, LIVE_INST = "vol-0f6c8e0a2b4d40604", "vol-0f6c8e0a2b4d40605", "i-0f6c8e0a2b4d40611"
ORPHAN_EIPS = ["eipalloc-0f6c8e0a2b4d40621", "eipalloc-0f6c8e0a2b4d40622"]
USED_EIP = "eipalloc-0f6c8e0a2b4d40623"
ORPHAN_SNAPS = ["snap-0f6c8e0a2b4d40631", "snap-0f6c8e0a2b4d40632"]
LIVE_SNAPS = ["snap-0f6c8e0a2b4d40633", "snap-0f6c8e0a2b4d40634"]


def _setup_orphans(state: dict) -> None:
    L.fresh_world(state)
    L.add_sg(state, "sg-0f6c8e0a2b4d40641", "app-sg", "App", [])
    L.add_volume(state, LIVE_VOL, 20, attached=LIVE_INST, device="/dev/xvda")
    L.add_instance(state, LIVE_INST, "app-web-01", sgs=["sg-0f6c8e0a2b4d40641"], ip="172.31.8.91", public="54.210.130.10", root_vol=LIVE_VOL)
    for vid, size in zip(ORPHAN_VOLS, (100, 250, 500)):
        L.add_volume(state, vid, size)
    L.add_volume(state, KEEP_VOL, 200)
    state["volumes"][-1]["tags"] = {"Name": "legal-hold-2025", "Retain": "true"}
    for alloc, ip in zip(ORPHAN_EIPS, ("54.210.131.1", "54.210.131.2")):
        state["elasticIps"].append({"allocationId": alloc, "region": L.REGION, "publicIp": ip, "associationId": None, "instanceId": None, "domain": "vpc"})
    state["elasticIps"].append({"allocationId": USED_EIP, "region": L.REGION, "publicIp": "54.210.130.10", "associationId": "eipassoc-0f6c8e0a2b4d40624",
                                "instanceId": LIVE_INST, "domain": "vpc"})
    for sid in ORPHAN_SNAPS:
        state["snapshots"].append({"id": sid, "region": L.REGION, "volumeId": "vol-deleted-long-ago", "size": 300, "state": "completed", "progress": "100%",
                                   "encrypted": True, "started": "2025-01-10T02:00:00Z", "description": "backup of a volume deleted in 2025"})
    for n, sid in enumerate(LIVE_SNAPS):
        state["snapshots"].append({"id": sid, "region": L.REGION, "volumeId": LIVE_VOL, "size": 20, "state": "completed", "progress": "100%",
                                   "encrypted": True, "started": f"2026-09-{28 + n}T02:00:00Z", "description": f"nightly app-web-01 {28 + n}"})


def _or_vols(s):
    left = [v for v in ORPHAN_VOLS if m.find(s.get("volumes"), "id", v)]
    return not left, f"unattached volumes still exist: {', '.join(left)}"


def _or_eips(s):
    ok, why = _or_vols(s)
    if not ok:
        return False, why
    left = [e for e in ORPHAN_EIPS if m.find(s.get("elasticIps"), "allocationId", e)]
    return not left, f"unassociated Elastic IPs still allocated: {', '.join(left)} (each costs money while idle)"


def _or_snaps(s):
    ok, why = _or_eips(s)
    if not ok:
        return False, why
    left = [x for x in ORPHAN_SNAPS if m.find(s.get("snapshots"), "id", x)]
    return not left, f"snapshots of a long-deleted volume still exist: {', '.join(left)}"


def _or_c_live(s):
    inst = L.inst(s, LIVE_INST)
    v = m.find(s.get("volumes"), "id", LIVE_VOL) or {}
    e = m.find(s.get("elasticIps"), "allocationId", USED_EIP) or {}
    snaps = all(m.find(s.get("snapshots"), "id", x) for x in LIVE_SNAPS)
    return (inst.get("state") == "running" and v.get("attachedTo") == LIVE_INST and e.get("instanceId") == LIVE_INST and snaps), \
        "everything that belongs to app-web-01 (its volume, its Elastic IP and its nightly snapshots) must stay"


def _or_c_hold(s):
    return bool(m.find(s.get("volumes"), "id", KEEP_VOL)), "vol-0f6c8e0a2b4d40604 is tagged Retain=true (legal hold): it is unattached but must not be deleted"


register("aws-orphan-resource-cleanup", title="FinOps clean-up: delete idle volumes, Elastic IPs and snapshots, keep the rest",
         ticket="The monthly bill shows unattached EBS volumes, idle Elastic IPs and snapshots of volumes that no longer exist. Remove the "
                "waste. One unattached volume is under legal hold and the live app's resources must not be touched.",
         setup=_setup_orphans,
         tasks=[("volumes", "Delete the three unattached volumes that are not on legal hold.",
                 "EC2 > Volumes: filter State = available. vol-...604 is tagged Retain=true: keep it.", _or_vols),
                ("eips", "Release the two Elastic IPs that are not associated with anything.",
                 "EC2 > Elastic IPs: 'Associated instance' is empty for 54.210.131.1 and 54.210.131.2.", _or_eips),
                ("snapshots", "Delete the two snapshots whose source volume is long gone.",
                 "EC2 > Snapshots: the description reads 'backup of a volume deleted in 2025'. Keep the nightly app-web-01 snapshots.", _or_snaps)],
         constraints=[_or_c_live, _or_c_hold],
         limitations=["Prices are not shown; the lab teaches how to find waste, not what it costs in your account.",
                      "Deleting a snapshot is final here, as in AWS; there is no recycle bin."])
