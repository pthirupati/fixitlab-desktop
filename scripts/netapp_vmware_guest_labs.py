"""One-time authoring of the guest-visible NetApp⇄VMware labs. Run with backend/.venv/bin/python.

Writes scenarios/netapp/na-vmware-guest-io-errors from the na-vmware-nfs-datastore-full file (same structure,
new content) and updates na-vmware-new-san-datastore so its last task is the guest using the disk.
"""
import copy
import pathlib

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent / "scenarios" / "netapp"
LAST_NOTE = "Press Check this task when you are done; the check reads the live cluster state."


def load(slug):
    return yaml.safe_load((ROOT / slug / "scenario.yaml").read_text(encoding="utf-8"))


def dump(slug, y):
    d = ROOT / slug
    d.mkdir(exist_ok=True)
    (d / "scenario.yaml").write_text(yaml.safe_dump(y, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
    check = d / "check.sh"
    if not check.exists():
        check.write_text((ROOT / "na-vmware-nfs-datastore-full" / "check.sh").read_text(encoding="utf-8"), encoding="utf-8")
        check.chmod(0o755)


def step(n, task, title, text, expected):
    return {"step": n, "title": title[:77] + ("…" if len(title) > 77 else ""), "instruction": f"{text} {LAST_NOTE}",
            "command": f"# task:{task}", "task": task, "expected_output": expected, "next_on": "task_check"}


# ── new lab ─────────────────────────────────────────────────────────────────
SLUG = "na-vmware-guest-io-errors"
TASKS = [
    ("volume", "vol_vmware_san is online on the array",
     "Find why the LUN under datastore-ssd-01 is unavailable and bring vol_vmware_san back online"),
    ("datastore", "datastore-ssd-01 is accessible from both hosts in vCenter",
     "Confirm in vCenter that datastore-ssd-01 is accessible from both hosts"),
    ("guest", "api-prod-01 can write to /data again",
     "Prove from inside api-prod-01 that /data works again by creating /data/recovery-check"),
]
SYMPTOM = ("The application on api-prod-01 stopped writing its nightly report. Logging in to the VM, writes to /data fail "
           "with Input/output error and dmesg shows failed block I/O on the data disk.")
OBJECTIVE = "datastore-ssd-01 is accessible again and api-prod-01 can write to /data."

y = copy.deepcopy(load("na-vmware-nfs-datastore-full"))
y.update(title="api-prod-01 Throws I/O Errors on /data", slug=SLUG, difficulty="medium", jira_priority="High",
         time_limit="1800", estimated_minutes="30", xp_reward="250",
         summary="Trace guest I/O errors from inside a VM through vCenter to a volume that was taken offline on the array, then prove the repair from the guest.",
         tags=["cross-technology", "datastore", "guest", "iscsi", "lun", "netapp", "troubleshooting", "vmware", "vmware-integration"],
         what_you_will_learn=["Reading storage failures from inside a guest (dmesg, df, failed writes)",
                              "Tracing a VM symptom through vCenter to a volume or LUN on the array",
                              "Proving a repair from the guest instead of trusting an alarm"],
         initial_state=SYMPTOM, objectives=[t[1] for t in TASKS])
y["description"] = (
    "CONTEXT: Ticket VIR-3401: the nightly export on api-prod-01 has stopped. The data lives on a 50 GB disk mounted at "
    "/data, on datastore-ssd-01, which is a VMFS datastore on an iSCSI LUN from the NetApp.\n\n"
    "IMPACT: The finance export is missing and the application logs are filling with write errors.\n\n"
    "ENVIRONMENT: The training ONTAP 9.14 cluster fixitlab-cluster (two AFF-A400 nodes, an HA pair), Storage VMs svm-prod and "
    "svm-dr, aggregates aggr1 and aggr2, volume vol_vmware_san holding the LUN /vol/vol_vmware_san/ds01 for datastore-ssd-01. "
    "The VMware console is part of the same lab: open the console of api-prod-01 and log in as root with the training password "
    "shown on screen. Changes on the array show in vCenter and inside the guest the next time they are read. Nothing here "
    "touches real storage.\n\n"
    f"SYMPTOM: {SYMPTOM}\n\nOBJECTIVE: {OBJECTIVE}\n\n"
    "TASK: Work through the checklist in order. Start in the guest: run dmesg and df -h, then follow the trail through vCenter to "
    f"the array. {LAST_NOTE} RULES: Do not delete or recreate the datastore or the LUN; the data must survive.\n"
    "LIMITATIONS: A training model of an ONTAP cluster, System Manager, a vCenter and a Linux guest, not NetApp, VMware or Linux "
    "software. Guest behaviour covers only the commands the lab needs (dmesg, df, lsblk, mount, touch, ls); real guests also "
    "remount read-only or hang depending on the kernel and filesystem. Multipathing and path failover are not modelled.")
y["hints"] = [
    {"order": 1, "cost": 10, "content": "Where to look: The guest is the first witness. In api-prod-01 run dmesg and df -h; they tell you the disk is failing, not why. "
        "The disk is a file on datastore-ssd-01, so the next place to look is the datastore in vCenter, and after that the array it comes from."},
    {"order": 2, "cost": 20, "content": "Step by step: In vCenter open datastore-ssd-01 and read why it is inaccessible; the reason names the LUN or its volume. "
        "On the NetApp check the state of vol_vmware_san. A LUN inside an offline volume is unavailable to every host. Bring the volume back, "
        "confirm vCenter shows the datastore accessible, then test from the guest."},
    {"order": 3, "cost": 40, "content": "Full solution: NetApp: Storage > Volumes > vol_vmware_san > Online (CLI: volume online -vserver svm-prod -volume vol_vmware_san). "
        "VMware: check datastore-ssd-01 is accessible on esxi-01 and esxi-02. Inside api-prod-01: touch /data/recovery-check, then ls /data."},
]
y["tasks"] = [{"id": f"task_{i}", "title": t, "description": d, "background": y["summary"],
               "validation": {"type": "custom_script", "script": "check.sh",
                              "error_message": "Follow the failure from the guest through vCenter to the array, repair it, then prove it from the guest."}}
              for i, (_, t, d) in enumerate(TASKS, 1)]
y["solution"] = {"summary": "NetApp: bring vol_vmware_san online. VMware: confirm datastore-ssd-01 is accessible on both hosts. Guest: touch /data/recovery-check.",
                 "files_changed": [], "commands_run": ["volume online -vserver svm-prod -volume vol_vmware_san", "touch /data/recovery-check"],
                 "reference_docs": "netapp-fundamentals"}
y["limitations"] = [
    "Simulation of an ONTAP cluster, System Manager, a vCenter and a Linux guest, not NetApp, VMware or Linux software. Datastore state is derived live from the simulated array; the guest sees I/O errors while the datastore is inaccessible.",
    "The guest model covers only the commands the lab needs; multipathing and path failover are not modelled.",
]
y["guided_mode"] = {"enabled": True, "authored": True,
                    "steps": [step(i, tid, d, d, t) for i, (tid, t, d) in enumerate(TASKS, 1)]}
y["lab_servers"] = [{"id": "ontap-cluster", "role": "storage", "hostname": "fixitlab-cluster", "persona": "storage", "appears_in": ["netapp"]},
                    {"id": "esxi-01", "role": "hypervisor", "hostname": "esxi-01.fixitlab.local", "persona": "vmware", "appears_in": ["vmware", "netapp"]},
                    {"id": "esxi-02", "role": "hypervisor", "hostname": "esxi-02.fixitlab.local", "persona": "vmware", "appears_in": ["vmware", "netapp"]}]
dump(SLUG, y)

# ── update the new-SAN-datastore lab: the guest must use the disk ───────────
S2 = "na-vmware-new-san-datastore"
z = load(S2)
z["objectives"].append("The new disk is formatted and mounted at /data in api-prod-01")
z["objectives"][4] = "The guest of api-prod-01 can see the new disk"
z["initial_state"] = z["initial_state"]
z["description"] = z["description"].replace(
    "OBJECTIVE: api-prod-01 uses a new 100 GB disk from a new datastore and its guest can see it.",
    "OBJECTIVE: api-prod-01 uses a new 100 GB disk from a new datastore, mounted at /data inside the guest.")
z["description"] = z["description"].replace(
    "The hot-added disk appears in the guest after a SCSI rescan; partitioning and mounting inside\n  the guest are covered by the Linux labs.",
    "The hot-added disk appears in the guest after a SCSI rescan; the guest model covers only the commands the lab needs\n  (lsblk, rescan-scsi-bus.sh, mkfs, mount, df).")
z["description"] = z["description"].replace(
    "the guest are covered by the Linux labs.", "the guest model covers only the commands the lab needs (lsblk, rescan-scsi-bus.sh, mkfs, mount, df).")
z["hints"][1]["content"] += (" Inside api-prod-01 (console, root login shown on screen): run rescan-scsi-bus.sh, then lsblk to find the new disk.")
z["hints"][2]["content"] = ("Full solution: NetApp: create /vol/vol_vmware_fin/fin01 (500 GB, vmware) and map it to ig_esxi. VMware: rescan, create a VMFS datastore "
                            "on it, add a 100 GB disk to api-prod-01 on it. CLI: lun create -path /vol/vol_vmware_fin/fin01 -size 500GB -ostype vmware; "
                            "lun map -path /vol/vol_vmware_fin/fin01 -igroup ig_esxi. Inside the guest: rescan-scsi-bus.sh; lsblk; mkfs.ext4 /dev/sdb; "
                            "mount /dev/sdb /data; df -h.")
z["tasks"].append(copy.deepcopy(z["tasks"][-1]))
z["tasks"][-1].update(id="task_6", title="The new disk is formatted and mounted at /data in api-prod-01",
                      description="Create a filesystem on the disk and mount it at /data inside the guest")
z["solution"]["summary"] = z["solution"]["summary"].replace("rescan the guest.", "then inside the guest rescan, mkfs.ext4 and mount the disk at /data.")
z["solution"]["commands_run"] = [z["solution"]["summary"]]
z["guided_mode"]["steps"].append(step(6, "use", "Create a filesystem on the disk and mount it at /data inside the guest",
                                      "Create a filesystem on the disk and mount it at /data inside the guest.",
                                      "The new disk is formatted and mounted at /data in api-prod-01"))
z["limitations"] = [l.replace("; partitioning and mounting inside the guest are covered by the Linux labs", "") for l in z["limitations"]]
dump(S2, z)
print("wrote", SLUG, "and updated", S2)
