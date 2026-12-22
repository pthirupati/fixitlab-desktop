"""Learner-facing ticket text for the Dell EMC labs. The title names the symptom (never the cause), the symptom is
what was OBSERVED, and the objective is an outcome (never a command). Used by the scenario generator and by the
console's goal banner so the two can never disagree."""

TITLES = {
    "powermax-masking-broken": "db01 Cannot See Its Database LUN",
    "dellemc-initiator-not-logged-in": "db01 Sees No Paths to the Array",
    "dellemc-port-offline": "db01 Lost Its LUN During Maintenance",
    "dellemc-initiator-wrong-host": "db01's Initiator Is Not Recognised",
    "dellemc-new-volume-not-in-sg": "The New Finance Volume Never Appeared on db01",
    "dellemc-srp-near-full": "SRP_1 Is Almost Full and Writes Are at Risk",
    "dellemc-subscription-limit": "A 1 TB Volume Cannot Be Created",
    "dellemc-snapshot-restore-corruption": "The Database Volume Is Corrupted",
    "dellemc-snapvx-dev-clone": "Developers Need a Copy of the Production Database",
    "dellemc-snapshot-cleanup-linked": "Old Snapshots Are Eating the Pool and Will Not Go",
    "dellemc-srdf-suspended-resume": "The DR Copy Is Stale After Maintenance",
    "dellemc-srdf-link-down": "Replication to the DR Site Has Stopped",
    "dellemc-srdf-dr-failover-drill": "Run the Quarterly DR Failover Drill",
    "dellemc-host-io-limit-noisy-neighbor": "Database Latency Spiked Overnight",
    "dellemc-slo-misassigned": "The Database Is Slower Than Its 1 ms Requirement",
    "dellemc-expand-srdf-volume": "The Database Volume Needs 300 GB More but Is Replicated",
    "dellemc-rbac-least-privilege": "Two Unisphere Accounts Have Far Too Much Access",
    "dellemc-compression-capacity": "SRP_1 Is at 83% and Procurement Says No New Capacity",
    "dellemc-decommission-storage-group": "Retire the Legacy Application's Storage",
    "dellemc-single-path-redundancy": "db01 Has Only One Path to the Array",
}

SYMPTOMS = {
    "powermax-masking-broken": "db01 reports no new disk. SG_db_prod holds volume 0003, db01 is registered with its initiator and the fabric zones exist, but db01's disk list is empty.",
    "dellemc-initiator-not-logged-in": "db01's HBA shows link up but no storage. The masking view for db01 exists and its storage group holds the database volume. The array lists no logins for db01's initiator.",
    "dellemc-port-offline": "After a maintenance window db01 lost the database disk. Its masking view, zones and initiator are unchanged; the monitoring tool shows front-end port warnings.",
    "dellemc-initiator-wrong-host": "db01 sees no disk after a rebuild. The ticket gives its HBA WWPN as 10:00:00:00:c9:aa:bb:02, but the array's db01 entry shows a different initiator.",
    "dellemc-new-volume-not-in-sg": "Finance asked for the 250 GB volume 0004 on db01. The volume exists and is Ready, yet db01 has no extra disk.",
    "dellemc-srp-near-full": "Unisphere raises a capacity alarm on SRP_1. The pool is above 85% used and a test write of 50 GB to the database storage group is likely to fail.",
    "dellemc-subscription-limit": "Creating a 1000 GB volume for the finance application fails with a subscription-limit error, although the pool has plenty of unwritten space.",
    "dellemc-snapshot-restore-corruption": "The database team reports corrupted data on the database volume since early today. The nightly snapshots are listed, including one taken a few hours ago.",
    "dellemc-snapvx-dev-clone": "The development team asks for a refreshable copy of the production database that production hosts must not be able to touch. There is no copy yet.",
    "dellemc-snapshot-cleanup-linked": "SRP_1 is above 85% used. Six nightly snapshot generations hold most of the growth, and terminating the oldest is refused.",
    "dellemc-srdf-suspended-resume": "Monitoring flags SRDF group RDFG-10 as suspended since last night's maintenance. The DR copy is 180 GB behind.",
    "dellemc-srdf-link-down": "RDFG-10 is partitioned and 120 GB of changes are queued. The network team says the WAN circuit was repaired this morning.",
    "dellemc-srdf-dr-failover-drill": "It is the quarterly DR test. RDFG-10 is Consistent. The runbook says to fail over, verify the DR host sees its data, then fail back to production.",
    "dellemc-host-io-limit-noisy-neighbor": "SG_db_prod shows a response time several times its service-level target and the array is above its IOPS budget. A new batch workload started at midnight.",
    "dellemc-slo-misassigned": "The database team measures several milliseconds per I/O against a 1 ms requirement. The array reports no faults.",
    "dellemc-expand-srdf-volume": "The database team needs volume 0003 at 800 GB. An expansion attempt is refused and RDFG-10 shows as suspended.",
    "dellemc-rbac-least-privilege": "The access review lists contractor_jo and legacy_svc among the Unisphere administrators.",
    "dellemc-compression-capacity": "SRP_1 is above 80% used. Nothing may be deleted and no new capacity will be bought this quarter.",
    "dellemc-decommission-storage-group": "The legacy application is retired. SG_legacy, its volumes, its masking view and a snapshot still exist.",
    "dellemc-single-path-redundancy": "The risk review flags db01 as having a single path to the array. Losing one front-end port would cut it off.",
}

OBJECTIVES = {
    "powermax-masking-broken": "db01 sees volume 0003 over two paths and has discovered it.",
    "dellemc-initiator-not-logged-in": "db01 is logged in to every port of its port group and has discovered LUN 0003.",
    "dellemc-port-offline": "db01 sees LUN 0003 over two paths again.",
    "dellemc-initiator-wrong-host": "db01 holds its real initiator and sees LUN 0003.",
    "dellemc-new-volume-not-in-sg": "db01 has discovered volume 0004 and no other host can see it.",
    "dellemc-srp-near-full": "SRP_1 is at most 80% used, production data is untouched and a 50 GB write succeeds.",
    "dellemc-subscription-limit": "A 1000 GB volume exists in SG_finance without raising the limit past 250%.",
    "dellemc-snapshot-restore-corruption": "The database volume holds clean data and no restore session is left open.",
    "dellemc-snapvx-dev-clone": "SG_db_dev holds a linked copy of SG_db_prod that production hosts cannot see.",
    "dellemc-snapshot-cleanup-linked": "SRP_1 is at most 80% used and the two newest nightly snapshots remain.",
    "dellemc-srdf-suspended-resume": "RDFG-10 is Consistent with nothing left to copy.",
    "dellemc-srdf-link-down": "RDFG-10 is Consistent over a working link.",
    "dellemc-srdf-dr-failover-drill": "The drill is complete: dr01 saw writable data, production is back and RDFG-10 is Consistent.",
    "dellemc-host-io-limit-noisy-neighbor": "SG_db_prod meets its response-time target with the batch job still running.",
    "dellemc-slo-misassigned": "SG_db_prod responds within its 1 ms requirement.",
    "dellemc-expand-srdf-volume": "Volume 0003 and its remote copy are 800 GB with replication healthy.",
    "dellemc-rbac-least-privilege": "contractor_jo is read-only, legacy_svc cannot sign in and the console is back on admin.",
    "dellemc-compression-capacity": "SRP_1 is at most 80% used with nothing deleted.",
    "dellemc-decommission-storage-group": "SG_legacy and everything that belongs only to it is gone and production is untouched.",
    "dellemc-single-path-redundancy": "db01 has two live paths over different directors.",
}


def goal_for(slug: str) -> dict | None:
    key = (slug or "").lower()
    if key not in TITLES:
        return None
    return {"title": TITLES[key], "objective": OBJECTIVES[key]}


from . import dellemc_xt_labs as _xt  # noqa: E402

TITLES.update(_xt.TITLES)
SYMPTOMS.update(_xt.SYMPTOMS)
OBJECTIVES.update(_xt.OBJECTIVES)

from . import dellemc_platform_labs as _pl  # noqa: E402

TITLES.update(_pl.TITLES)
SYMPTOMS.update(_pl.SYMPTOMS)
OBJECTIVES.update(_pl.OBJECTIVES)
