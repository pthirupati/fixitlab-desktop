"""NetApp ONTAP: an NFS outage, a full volume and a noisy neighbour, from the clustershell."""
from __future__ import annotations

from .base import Lesson, quiz, run, task
from .util import engine_task, no_setup

# =========================================================================== 1: NFS outage
NFS = Lesson(
    slug="netapp-nfs-outage", tech="NetApp", title="An NFS client cannot mount", level="beginner", minutes=15,
    summary="Test the mount, check the storage VM and its protocols, fix both and prove it.",
    simple="A storage VM (SVM) is a virtual storage server inside the cluster. Clients reach volumes through it, using protocols it allows.",
    analogy="A shop inside a mall: it has to be open, and it has to accept the way you want to pay.",
    why="\"The share is down\" can be the SVM, the protocol, the export rule or the volume. Check in that order.",
    words=(("SVM", "storage virtual machine, the server clients talk to"), ("volume", "a container of files"),
           ("export policy", "which clients may mount"), ("clustershell", "the ONTAP command line")),
    diagram="flowchart LR\n  app[\"app01\"] -->|NFS| svm[\"SVM svm-prod\"]\n  svm --> pol[\"export policy\"]\n  pol --> vol[\"vol_db_data\"]",
    parts=(("SVM", "serves the data", "every client loses access"), ("protocol", "NFS, CIFS or iSCSI", "the SVM ignores that client type"),
           ("export policy", "limits clients", "access denied")),
    failures=(("No response", "vserver show", "start the SVM"), ("Protocol not allowed", "vserver show", "enable NFS on the SVM"),
              ("Access denied", "vserver export-policy rule show", "add a rule for the client only")),
    real_world="Always prove a fix from the client's side, not only from the storage array.",
    setup=no_setup, consoles=(("netapp", "na-svm-stopped-nfs"),),
    steps=(
        run("look", "Inspect the storage VM", "See the SVMs and their state.", ["vserver show"], [r"vserver\s+show"],
            how="Look at State and Allowed Protocols for svm-prod."),
        task("diagnose", "Reproduce the problem", "Test a mount of vol_db_data from app01.", engine_task("netapp", "diagnose"),
             ["mount-test -host app01 -volume vol_db_data"],
             ["mount-test is a training command that mounts from the client.", "It takes -host and -volume."]),
        task("start", "Start the SVM", "Start svm-prod.", engine_task("netapp", "start"), ["vserver start -vserver svm-prod"],
             ["vserver start -vserver NAME"]),
        task("nfs", "Allow NFS", "Enable NFS on svm-prod.", engine_task("netapp", "nfs"), ["vserver nfs create -vserver svm-prod"],
             ["vserver nfs create -vserver NAME"]),
        task("proof", "Prove it", "Mount again from app01.", engine_task("netapp", "proof"), ["mount-test -host app01 -volume vol_db_data"],
             ["Run the same test as before."]),
        quiz("quiz", "Check your understanding", "The SVM is running but NFS clients still fail. What do you check next?",
             ["The cluster name", "Allowed protocols and the export policy", "The snapshot schedule", "The serial number"], 1,
             "A running SVM still refuses protocols it was not given and clients no rule covers."),
    ),
)

# =========================================================================== 2: snapshots
SNAPSHOTS = Lesson(
    slug="netapp-snapshot-space", tech="NetApp", title="A volume is filling up with snapshots", level="intermediate", minutes=15,
    summary="Find what uses the space and remove old snapshots while keeping the newest.",
    simple="A snapshot keeps the blocks a volume had at one moment. Deleted or changed data stays on disk while a snapshot refers to it.",
    analogy="Photographs of a whiteboard: wiping the board does not empty the photo album.",
    why="Deleting files does not free space that snapshots still hold.",
    words=(("snapshot", "a point in time copy"), ("retention", "how long copies are kept"), ("used percent", "space taken in the volume")),
    diagram="flowchart LR\n  vol[\"vol_web_data\"] --> live[\"live data\"]\n  vol --> old[\"old snapshots\"]\n  vol --> new[\"newest snapshot\"]",
    parts=(("live data", "what clients see", "nothing to serve"), ("old snapshots", "history", "less ability to go back"),
           ("newest snapshot", "most recent restore point", "recent recovery is lost")),
    failures=(("Volume full after deleting files", "snapshot show", "delete or expire old snapshots"),
              ("Deleted the wrong snapshot", "there is no undo", "read names and dates before deleting"),
              ("Fills again next week", "check the snapshot policy", "fix the schedule and retention")),
    real_world="Agree with the data owner which restore points may go before deleting any.",
    setup=no_setup, consoles=(("netapp", "na-snapshot-space-reclaim"),),
    steps=(
        run("look", "Measure", "Show the volume and its snapshots.", ["volume show -volume vol_web_data", "snapshot show"],
            [r"volume\s+show", r"snapshot\s+show"], how="Note Used% and which snapshots are oldest and largest."),
        task("oldest", "Delete the oldest", "Delete vol_web_data.daily.20261019.", engine_task("netapp", "older"),
             ["snapshot delete -volume vol_web_data -snapshot vol_web_data.daily.20261019"],
             ["snapshot delete -volume VOLUME -snapshot NAME"]),
        task("target", "Reach the target", "Free enough space while keeping the newest snapshot.", engine_task("netapp", "target"),
             ["snapshot delete -volume vol_web_data -snapshot vol_web_data.daily.20261020"],
             ["One more old snapshot has to go.", "Keep vol_web_data.daily.20261021."]),
        quiz("quiz", "Check your understanding", "Why can deleting a large file leave the used space unchanged?",
             ["ONTAP is slow", "A snapshot still references the blocks", "NFS caches it", "The volume is offline"], 1,
             "Blocks are freed only when nothing refers to them."),
    ),
)

# =========================================================================== 3: QoS
QOS = Lesson(
    slug="netapp-qos-ceiling", tech="NetApp", title="A batch job slows the database", level="production", minutes=20,
    summary="Measure the workloads, cap the noisy one with a QoS policy and keep both useful.",
    simple="Volumes share the same disks. A quality of service (QoS) policy caps how much one workload may take.",
    analogy="A speed limit for the lorry so that the ambulance can pass.",
    why="The database is slow, but the cause is a different volume. Capping the cause beats tuning the victim.",
    words=(("IOPS", "input and output operations per second"), ("latency", "time one operation takes"), ("policy group", "a named limit")),
    diagram="flowchart LR\n  batch[\"vol_batch\"] --> aggr[\"shared aggregate\"]\n  db[\"vol_db_data\"] --> aggr\n  qos[\"max throughput\"] --> batch",
    parts=(("policy group", "holds the ceiling", "nothing limits the workload"), ("assignment", "applies it to a volume", "the policy exists but does nothing"),
           ("floor of usefulness", "keeps the batch running", "the batch never finishes")),
    failures=(("Latency high on one volume", "qos statistics volume performance show", "find the busiest workload on the same disks"),
              ("Policy made, nothing changed", "volume show", "assign the policy group to the volume"),
              ("Batch now misses its window", "compare IOPS with the need", "raise the ceiling, do not remove it")),
    real_world="Set ceilings from measured need, write them down and review them after the next batch run.",
    setup=no_setup, consoles=(("netapp", "na-qos-noisy-neighbor"),),
    steps=(
        run("measure", "Who is busy?", "Show performance per volume.", ["qos statistics volume performance show"],
            [r"qos\s+statistics\s+volume\s+performance"], how="Compare IOPS with latency: the busiest volume is not the slow one that matters."),
        task("policy", "Create a ceiling", "Create a policy group pol_batch with a maximum of 10000 IOPS.", engine_task("netapp", "policy"),
             ["qos policy-group create -policy-group pol_batch -vserver svm-prod -max-throughput 10000iops"],
             ["qos policy-group create -policy-group NAME -vserver SVM -max-throughput Niops"]),
        task("assign", "Apply it and check both workloads",
             "Assign it to vol_batch. The database latency must drop below 2 ms while the batch job stays useful.",
             engine_task("netapp", "assign", "useful", "latency"), ["volume modify -volume vol_batch -qos-policy-group pol_batch"],
             ["volume modify -volume NAME -qos-policy-group GROUP"]),
        quiz("quiz", "Check your understanding", "Which workload should carry the ceiling?",
             ["The slow database", "The noisy batch volume", "Both equally", "The root volume"], 1,
             "The limit goes on the cause, so the victim gets the capacity back."),
    ),
)

LESSONS = (NFS, SNAPSHOTS, QOS)
