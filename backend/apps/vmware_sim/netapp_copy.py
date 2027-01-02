"""Learner-facing ticket text for the NetApp labs: title, observed symptom, outcome objective.

Used by BOTH the scenario generator (YAML) and the console's goal banner, so the ticket the learner reads in the
lab list and the banner inside the console can never disagree.

Style rules (checked by tests/test_netapp_tasks.py):
- the title names the symptom, never the cause;
- SYMPTOMS are what was OBSERVED (client errors, monitoring, audit findings) — never a diagnosis;
- OBJECTIVES are outcomes, not commands.
"""

TITLES = {
    "na-svm-stopped-nfs": "app01 Cannot Mount vol_db_data",
    "na-nfs-export-client-denied": "Access Denied When app01 Mounts vol_db_data",
    "na-lun-initiator-mapping": "The Database Host Cannot See Its LUN",
    "na-volume-offline-recovery": "Applications Lost vol_db_data",
    "na-export-rule-order": "app01 Mounts vol_db_data but Cannot Write",
    "ontap-volume-offline": "vol_web_data Is Nearly Full",
    "na-aggr-full-resize-blocked": "vol_web_data Is Nearly Full and Will Not Grow",
    "na-aggr-full-keep-all-data": "vol_web_data Cannot Grow and Nothing May Be Deleted",
    "na-autosize-enable": "Tonight's Batch Job Will Fill vol_web_data",
    "na-quota-qtree-exceeded": "Finance Uploads Fail With 'Disk Quota Exceeded'",
    "na-user-quota-home-dirs": "bob's Home Directory Is Full",
    "na-efficiency-reclaim-space": "vol_web_data Is 95% Full and Nothing Can Be Added",
    "na-volume-move-balance": "aggr1 Is 94% Full and Cannot Be Expanded",
    "na-thin-overcommit-guard": "aggr2 Is Promised Three Times the Space It Has",
    "na-snapshot-space-reclaim": "vol_web_data Is at 95% and the Aggregate Is Full",
    "na-snapshot-autodelete": "Tonight's Job Will Run vol_web_data Out of Space",
    "na-snapshot-policy-missing": "vol_db_data Has No Scheduled Snapshots",
    "na-snapmirror-broken-resync": "The DR Copy Is 26 Hours Behind",
    "na-snapmirror-uninitialized-peer": "The New DR Relationship Never Replicated",
    "na-snapmirror-rpo-lag": "The DR Copy Misses Its 2-Hour RPO",
    "na-lif-port-down-migrate": "app01 Lost svm-prod After a Cabling Fault",
    "na-disk-failed-no-spare": "aggr1 Lost a Disk and Is Running Degraded",
    "na-node-failover-takeover": "node-01 Is Down and Its Volumes Are Unreachable",
    "na-cluster-peer-dr-build": "Replicate vol_db_data to the DR Site",
    "na-dr-failover-promote": "The Primary Site Is Gone",
    "na-cifs-share-open-to-everyone": "The Finance Share Is Open to the Whole Company",
    "na-rbac-least-privilege": "Two Accounts Have Far Too Much Access",
    "na-arp-ransomware-restore": "Ransomware Is Encrypting vol_db_data",
    "na-snaplock-wrong-retention": "A Draft Was Committed to WORM for Seven Years",
    "na-qos-noisy-neighbor": "Database Latency Spiked Overnight",
    "na-autosupport-delivery-failing": "Support Is Not Receiving AutoSupport Messages",
}

SYMPTOMS = {
    "na-svm-stopped-nfs": "app01 hangs and then times out when it mounts vol_db_data. The cluster dashboard shows active alerts.",
    "na-nfs-export-client-denied": "The mount from app01 fails with 'access denied by server'. Other clients mount normally and the dashboard shows no storage alert.",
    "na-lun-initiator-mapping": "The database host's iSCSI login succeeds but its disk list shows no new device. The LUN /vol/vol_db_data/lun0 exists on the cluster.",
    "na-volume-offline-recovery": "Applications on app01 report that vol_db_data is missing, and the dashboard shows an alert.",
    "na-export-rule-order": "app01 mounts vol_db_data, but every write fails with 'permission denied'. Reads work.",
    "ontap-volume-offline": "In Storage > Volumes, vol_web_data shows 100 GB provisioned and 95 GB used (95%) in the red zone of the usage bar. aggr1 has plenty of free space and vol_db_data is healthy at 60%.",
    "na-aggr-full-resize-blocked": "vol_web_data is at 95% of its size and resizing it from System Manager fails with an error. The ticket lists vol_scratch as disposable.",
    "na-aggr-full-keep-all-data": "vol_web_data is at 95% and a resize attempt fails. The capacity reports show both aggregates nearly full.",
    "na-autosize-enable": "vol_web_data holds 80 of its 100 GB and the nightly job will write 60 GB more.",
    "na-quota-qtree-exceeded": "Uploads to qt_finance fail with 'disk quota exceeded' although vol_db_data has plenty of free space.",
    "na-user-quota-home-dirs": "bob gets 'disk quota exceeded' when saving to vol_home. The volume itself has plenty of space and other users are fine.",
    "na-efficiency-reclaim-space": "vol_web_data is at 95%. Resizing, moving and adding capacity are all refused; the capacity reports show no room anywhere.",
    "na-volume-move-balance": "aggr1 shows 94% used and node-01's spare disks are listed as failed. aggr2 shows plenty of free space.",
    "na-thin-overcommit-guard": "The capacity report flags aggr2 as heavily over-committed, although the volumes on it look nearly empty.",
    "na-snapshot-space-reclaim": "vol_web_data is 95% full while its active data looks smaller than that, and resizing is refused.",
    "na-snapshot-autodelete": "A trial 15 GB write to vol_web_data fails with 'no space left', although snapshots hold much of its space.",
    "na-snapshot-policy-missing": "The audit tool reports no scheduled snapshots for vol_db_data.",
    "na-snapmirror-broken-resync": "Monitoring reports the DR copy stale: svm-dr:vol_dr_copy shows a lag above 26 hours.",
    "na-snapmirror-uninitialized-peer": "The DR destination vol_db_dr is still empty a week after its relationship was created.",
    "na-snapmirror-rpo-lag": "The relationship's lag reads 30 hours and keeps growing. The business RPO is 2 hours.",
    "na-lif-port-down-migrate": "app01 can no longer reach svm-prod, although the LIF shows as up in the console.",
    "na-disk-failed-no-spare": "The dashboard raises an aggregate alert on aggr1 and latency is up. The disk list shows a failed disk.",
    "na-node-failover-takeover": "app01 cannot mount vol_db_data and the dashboard shows a node alert.",
    "na-cluster-peer-dr-build": "There is no off-site copy: the DR cluster fixitlab-dr is up, but nothing is replicated to it.",
    "na-dr-failover-promote": "Both primary nodes are down. The DR cluster is up and holds a replicated copy of vol_db_data.",
    "na-cifs-share-open-to-everyone": "The security scan flags the finance share as accessible to all authenticated users.",
    "na-rbac-least-privilege": "The access review lists contractor_jo and legacy_svc among the admin accounts.",
    "na-arp-ransomware-restore": "Files on vol_db_data are unreadable, and the anti-ransomware alert for this volume is raised.",
    "na-snaplock-wrong-retention": "The WORM file contracts/oops-draft.docx shows 61,320 hours of retention left and cannot be deleted normally.",
    "na-qos-noisy-neighbor": "vol_db_data latency is far above its 2 ms target and the dashboard flags cluster latency.",
    "na-autosupport-delivery-failing": "Test AutoSupport messages are not delivered and the message history shows failures.",
}

OBJECTIVES = {
    "na-svm-stopped-nfs": "app01 mounts vol_db_data read-write.",
    "na-nfs-export-client-denied": "app01 mounts vol_db_data, and no export rule is open to the world.",
    "na-lun-initiator-mapping": "The LUN is visible to the database host and to no other initiator.",
    "na-volume-offline-recovery": "app01 can use vol_db_data again.",
    "na-export-rule-order": "app01 can mount vol_db_data read-write, with every export rule still scoped.",
    "ontap-volume-offline": "vol_web_data is out of the red zone with a larger provisioned size.",
    "na-aggr-full-resize-blocked": "vol_web_data is at most 80% used and nothing live was deleted.",
    "na-aggr-full-keep-all-data": "vol_web_data is at most 80% used and no volume was deleted or moved.",
    "na-autosize-enable": "The nightly 60 GB write succeeds and the volume grew by itself.",
    "na-quota-qtree-exceeded": "The 10 GB upload to qt_finance succeeds with quotas still enforced.",
    "na-user-quota-home-dirs": "bob can save his 3 GB while every other user keeps the 5 GB default.",
    "na-efficiency-reclaim-space": "vol_web_data is at most 80% used at its original 100 GB size.",
    "na-volume-move-balance": "aggr1 is at most 90% used and app01 still mounts vol_db_data.",
    "na-thin-overcommit-guard": "aggr2 is at most 120% committed with all thin volumes intact.",
    "na-snapshot-space-reclaim": "vol_web_data is at most 80% used with its newest snapshot intact.",
    "na-snapshot-autodelete": "The 15 GB nightly write succeeds and the SnapMirror base snapshot survives.",
    "na-snapshot-policy-missing": "vol_db_data keeps seven policy-created daily snapshots.",
    "na-snapmirror-broken-resync": "svm-dr:vol_dr_copy is replicating again through the existing relationship.",
    "na-snapmirror-uninitialized-peer": "vol_db_dr holds a baseline copy through the existing relationship.",
    "na-snapmirror-rpo-lag": "Replication keeps sm1's lag within 1 hour on its own.",
    "na-lif-port-down-migrate": "app01 mounts vol_db_data again.",
    "na-disk-failed-no-spare": "aggr1 is fully redundant again.",
    "na-node-failover-takeover": "app01 can mount vol_db_data using the HA partner.",
    "na-cluster-peer-dr-build": "vol_db_data replicates to svm-remote:vol_remote_dp with the baseline complete.",
    "na-dr-failover-promote": "app-dr runs from the promoted DR copy.",
    "na-cifs-share-open-to-everyone": "Only LAB\\finance-users can use the finance share, with Change access.",
    "na-rbac-least-privilege": "contractor_jo is read-only, legacy_svc is locked, and the session is back to admin.",
    "na-arp-ransomware-restore": "vol_db_data holds clean data and the attack is on record.",
    "na-snaplock-wrong-retention": "Only the mistaken file is gone and privileged delete is off again.",
    "na-qos-noisy-neighbor": "vol_db_data latency is under 2 ms with the batch job still running.",
    "na-autosupport-delivery-failing": "A test message is delivered over SMTP to storage-team@lab.local.",
}


def goal_for(slug: str) -> dict | None:
    """The console's goal banner: ticket title + the outcome, with no diagnosis and no fix steps."""
    key = (slug or "").lower()
    if key not in TITLES:
        return None
    return {"title": TITLES[key], "objective": OBJECTIVES[key]}


TITLES["na-flexclone-test-copy"] = "Developers Need a Copy of the 2 TB Database Volume Today"
SYMPTOMS["na-flexclone-test-copy"] = ("app01, the test team's host, needs yesterday's production database as a writable volume vol_db_test. "
                                      "aggr1 has 200 GB free and vol_db_data holds 1750 GB, so a full copy cannot fit.")
OBJECTIVES["na-flexclone-test-copy"] = "app01 mounts a writable vol_db_test holding the production data, and vol_db_data is untouched."

TITLES.update({
    "na-lif-revert-after-reboot": "svm-prod-data Stayed on node-02 After the Patch Reboot",
    "na-giveback-after-patch": "node-02 Is Back From Patching but HA Is Still Degraded",
})
SYMPTOMS.update({
    "na-lif-revert-after-reboot": "node-01 was rebooted for patching two hours ago. svm-prod-data is still on node-02 and node-02 carries all client traffic.",
    "na-giveback-after-patch": "node-02 booted after patching an hour ago and waits for giveback; node-01 carries both nodes' LIFs and aggregates.",
})
OBJECTIVES.update({
    "na-lif-revert-after-reboot": "svm-prod-data is on its home node and returns there by itself after a reboot of node-01.",
    "na-giveback-after-patch": "Both nodes are up with their own LIFs and aggregates, and node-01 was never rebooted.",
})

from .netapp_xt_labs import XT_OBJECTIVES, XT_SYMPTOMS, XT_TITLES  # noqa: E402

TITLES.update(XT_TITLES)
SYMPTOMS.update(XT_SYMPTOMS)
OBJECTIVES.update(XT_OBJECTIVES)
